"""Shared command-line runner for dataset application packages.

Builds the standard ``load`` / ``release`` / ``freeze`` subcommands (plus any
dataset-specific extra subcommands) from a :class:`DatasetCliSpec` so every
dataset package exposes identical flags, error handling and exit codes without
copying CLI boilerplate. Knows no municipality.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg

from malenter import config, db
from malenter.freeze import (
    YAML_ERROR,
    ContractValidationError,
    ProblemError,
    load_contract_validator,
    resolve_default_spec,
)
from malenter.instance import InstanceConfig, InstanceConfigError, load_instance
from malenter.intake import IntakeError
from malenter.load import LoadError, parse_fetched_at
from malenter.release import ReleaseError, validate_released_by
from malenter.sandbox import SandboxError


@dataclass(frozen=True)
class ExtraCommand:
    """One dataset-specific subcommand added alongside ``load``, ``release`` and ``freeze``."""

    help: str
    configure: Callable[[argparse.ArgumentParser], None]
    run: Callable[[argparse.Namespace], str]


@dataclass(frozen=True)
class DatasetCliSpec:
    """Declarative description of a dataset package's ``python -m <pkg>`` CLI."""

    prog: str
    description: str
    dataset_id: str
    default_spec_path: Path
    load_help: str
    load_files_help: str
    missing_file_label: str
    release_help: str
    freeze_help: str
    freeze_release_example: str
    load_source: Callable[[Path, str], Any]
    prepare_files: Callable[..., Any]
    load_prepared: Callable[..., Sequence[Any]]
    format_load_summary: Callable[[Any], str]
    release_fn: Callable[..., Any]
    format_release_summary: Callable[[Any], str]
    freeze_release_fn: Callable[..., list[Path]]
    configure_load_parser: Callable[[argparse.ArgumentParser], None] | None = None
    prepare_file_kwargs: Callable[[argparse.Namespace], Mapping[str, Any]] | None = None
    prepare_load_kwargs: Callable[[argparse.Namespace], Mapping[str, Any]] | None = None
    extra_commands: Mapping[str, ExtraCommand] = field(default_factory=dict)
    caught_exceptions: tuple[type[BaseException], ...] = ()

    def main(self, argv: Sequence[str] | None = None) -> int:
        """Run the CLI described by this specification."""
        return run_dataset_cli(self, argv)


def build_dataset_parser(spec: DatasetCliSpec) -> argparse.ArgumentParser:
    """Build the ``argparse.ArgumentParser`` for a dataset package CLI."""
    parser = argparse.ArgumentParser(
        prog=spec.prog,
        description=spec.description,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    load_parser = subparsers.add_parser("load", help=spec.load_help)
    load_parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml and sources/).",
    )
    load_parser.add_argument(
        "--source",
        required=True,
        help="Source id (stem or declared id under <instance>/sources/).",
    )
    load_parser.add_argument(
        "--fetched-at",
        required=True,
        help="ISO 8601 date or timestamp when the files were fetched.",
    )
    if spec.configure_load_parser is not None:
        spec.configure_load_parser(load_parser)
    load_parser.add_argument(
        "files",
        nargs="+",
        type=Path,
        metavar="file",
        help=spec.load_files_help,
    )

    release_parser = subparsers.add_parser("release", help=spec.release_help)
    release_parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml).",
    )
    release_parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help=(
            "Output root directory; dataset files are written into "
            f"<out>/{spec.dataset_id}/<label>/."
        ),
    )
    release_parser.add_argument(
        "--released-by",
        required=True,
        help="Name of the person releasing this version (recorded in core.release).",
    )
    release_parser.add_argument(
        "--note",
        default=None,
        help="Optional release note describing what changed since the previous release.",
    )

    freeze_parser = subparsers.add_parser("freeze", help=spec.freeze_help)
    freeze_parser.add_argument(
        "--release",
        required=True,
        help=f'Release label (for example "{spec.freeze_release_example}") or "latest".',
    )
    freeze_parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output directory for the frozen JSON files.",
    )
    freeze_parser.add_argument(
        "--spec",
        type=Path,
        default=None,
        help=f"Path to the OpenAPI contract (default: {spec.default_spec_path}).",
    )

    for cmd_name, extra in spec.extra_commands.items():
        extra_parser = subparsers.add_parser(cmd_name, help=extra.help)
        extra.configure(extra_parser)

    return parser


def _run_load_command(spec: DatasetCliSpec, args: argparse.Namespace) -> Sequence[Any]:
    fetched_at: datetime = parse_fetched_at(args.fetched_at)
    file_paths: list[Path] = list(args.files)
    for file_path in file_paths:
        if not file_path.is_file():
            msg = f"{spec.missing_file_label} not found: {file_path}"
            raise LoadError(msg)

    instance: InstanceConfig = load_instance(args.instance)
    source = spec.load_source(args.instance, args.source)

    url = config.database_url()
    conninfo = db.psycopg_url(url)

    # Read and validate every file before opening a database connection.
    file_kwargs = spec.prepare_file_kwargs(args) if spec.prepare_file_kwargs is not None else {}
    prepared = spec.prepare_files(file_paths, instance=instance, source=source, **file_kwargs)
    extra_kwargs = spec.prepare_load_kwargs(args) if spec.prepare_load_kwargs is not None else {}

    with psycopg.connect(conninfo) as conn:
        return spec.load_prepared(
            conn,
            prepared,
            instance=instance,
            source=source,
            fetched_at=fetched_at,
            **extra_kwargs,
        )


def _run_release_command(spec: DatasetCliSpec, args: argparse.Namespace) -> Any:
    actor = validate_released_by(args.released_by)
    instance = load_instance(args.instance)
    url = config.database_url()
    conninfo = db.psycopg_url(url)
    with psycopg.connect(conninfo) as conn:
        return spec.release_fn(
            conn,
            instance,
            out_dir=args.out,
            released_by=actor,
            note=args.note,
        )


def _run_freeze_command(spec: DatasetCliSpec, args: argparse.Namespace) -> list[Path]:
    spec_path = resolve_default_spec(args.spec, spec.default_spec_path)
    # Validate the OpenAPI contract before opening a database connection.
    load_contract_validator(spec_path)

    url = config.database_url()
    conninfo = db.psycopg_url(url)
    with psycopg.connect(conninfo) as conn:
        return spec.freeze_release_fn(
            conn,
            args.out,
            release=args.release,
            spec_path=spec_path,
        )


def run_dataset_cli(spec: DatasetCliSpec, argv: Sequence[str] | None = None) -> int:
    """Parse arguments and execute the dataset package CLI described by ``spec``.

    Args:
        spec: Dataset CLI specification.
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success, ``1`` on any runtime or configuration error.
    """
    args = build_dataset_parser(spec).parse_args(argv)
    caught: tuple[type[BaseException], ...] = (
        config.ConfigError,
        InstanceConfigError,
        IntakeError,
        SandboxError,
        LoadError,
        ReleaseError,
        ProblemError,
        ContractValidationError,
        psycopg.Error,
        OSError,
        ValueError,
        YAML_ERROR,
        *spec.caught_exceptions,
    )
    try:
        if args.command == "load":
            results = _run_load_command(spec, args)
            for result in results:
                print(spec.format_load_summary(result))
        elif args.command == "release":
            rel_result = _run_release_command(spec, args)
            print(spec.format_release_summary(rel_result))
        elif args.command == "freeze":
            written = _run_freeze_command(spec, args)
            print(f"wrote {len(written)} files to {args.out}")
        elif args.command in spec.extra_commands:
            output = spec.extra_commands[args.command].run(args)
            print(output)
    except caught as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
