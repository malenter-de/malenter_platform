"""Command-line interface for the ``bevoelkerung`` application package.

Usage::

    python -m bevoelkerung load --instance <dir> --source <id> \\
        --fetched-at <ISO date or time> <file>...
    python -m bevoelkerung release --instance <dir> --out <dir> \\
        --released-by <name> [--note <text>]
    python -m bevoelkerung freeze --release <label|latest> --out <dir> \\
        [--spec <path>] [--instance <dir> --source <id>]

Reads the database connection URL from :mod:`malenter.config`
(``MALENTER_DATABASE_URL``) and nowhere else. Exits ``0`` on success and ``1``
on any error, printing the reason to ``stderr``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import psycopg

from bevoelkerung.answers import MissingSourceMetadataError
from bevoelkerung.freeze import (
    DEFAULT_SPEC_PATH,
    freeze_release,
    load_contract_validator,
    resolve_spec_path,
)
from bevoelkerung.instance import InstanceConfigError, load_instance, load_source
from bevoelkerung.load import (
    LoadError,
    PopulationLoadResult,
    load_prepared,
    parse_fetched_at,
    prepare_files,
)
from bevoelkerung.reader import WorkbookError
from bevoelkerung.release import (
    DATASET_ID,
    PopulationReleaseResult,
    SourceInfo,
    format_release_summary,
    release,
)
from malenter import config, db
from malenter.freeze import YAML_ERROR, ContractValidationError, ProblemError
from malenter.release import ReleaseError, validate_released_by


def format_summary(result: PopulationLoadResult) -> str:
    """Render one summary line for a loaded population file."""
    return (
        f"{result.reference_date.isoformat()}: {result.action} "
        f"({result.residents} residents, {result.basis}, document {result.document_id})"
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m bevoelkerung",
        description="Load official municipal population statistics into the open data platform database.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    load_parser = subparsers.add_parser(
        "load",
        help="Read one or more population workbooks and load them into the database.",
    )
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
    load_parser.add_argument(
        "files",
        nargs="+",
        type=Path,
        metavar="file",
        help="One or more official population .xlsx workbooks to read and load.",
    )

    release_parser = subparsers.add_parser(
        "release",
        help="Release loaded population figures into published and write the dataset files.",
    )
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
        help="Output root directory; dataset files are written into <out>/bevoelkerung/<label>/.",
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

    freeze_parser = subparsers.add_parser(
        "freeze",
        help="Write frozen population read-API answers as validated UTF-8 JSON files.",
    )
    freeze_parser.add_argument(
        "--release",
        required=True,
        help='Release label (for example "2026-12-17.1") or "latest".',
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
        help=f"Path to the OpenAPI contract (default: {DEFAULT_SPEC_PATH}).",
    )
    freeze_parser.add_argument(
        "--instance",
        type=Path,
        default=None,
        help="Optional instance directory when freezing outside a release folder.",
    )
    freeze_parser.add_argument(
        "--source",
        default=None,
        help="Optional source id under <instance>/sources/ (paired with --instance).",
    )
    return parser


def _run_load(args: argparse.Namespace) -> tuple[PopulationLoadResult, ...]:
    fetched_at = parse_fetched_at(args.fetched_at)
    file_paths: list[Path] = list(args.files)
    for file_path in file_paths:
        if not file_path.is_file():
            msg = f"Population file not found: {file_path}"
            raise LoadError(msg)

    instance = load_instance(args.instance)
    source = load_source(args.instance, args.source)

    url = config.database_url()
    conninfo = db.psycopg_url(url)

    # Read and validate every workbook before opening a database connection.
    prepared = prepare_files(file_paths, instance=instance, source=source)

    with psycopg.connect(conninfo) as conn:
        return load_prepared(
            conn,
            prepared,
            instance=instance,
            source=source,
            fetched_at=fetched_at,
        )


def _run_release(args: argparse.Namespace) -> PopulationReleaseResult:
    actor = validate_released_by(args.released_by)
    instance = load_instance(args.instance)
    url = config.database_url()
    conninfo = db.psycopg_url(url)
    with psycopg.connect(conninfo) as conn:
        return release(
            conn,
            instance,
            out_dir=args.out,
            released_by=actor,
            note=args.note,
        )


def _run_freeze(args: argparse.Namespace) -> list[Path]:
    spec_path = resolve_spec_path(args.spec)
    # Validate the OpenAPI contract before opening a database connection.
    load_contract_validator(spec_path)

    source_info: SourceInfo | None = None
    if (args.instance is None) != (args.source is None):
        msg = "--instance and --source must be provided together"
        raise ValueError(msg)
    if args.instance is not None and args.source is not None:
        instance = load_instance(args.instance)
        src = load_source(args.instance, args.source)
        dataset_licence = next(
            (ds.licence for ds in instance.datasets if ds.id == DATASET_ID),
            None,
        )
        licence = src.licence or dataset_licence
        if not licence:
            msg = f"{src.toml_path}: no licence declared on source or [datasets.{DATASET_ID}]"
            raise InstanceConfigError(msg)
        source_info = SourceInfo(
            title=src.title,
            publisher=src.publisher,
            address=src.address,
            licence=licence,
        )

    url = config.database_url()
    conninfo = db.psycopg_url(url)
    with psycopg.connect(conninfo) as conn:
        return freeze_release(
            conn,
            args.out,
            release=args.release,
            spec_path=spec_path,
            source_info=source_info,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m bevoelkerung`` CLI.

    Args:
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success, ``1`` on any runtime or configuration error.
    """
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "load":
            results = _run_load(args)
            for result in results:
                print(format_summary(result))
        elif args.command == "release":
            rel_result = _run_release(args)
            print(format_release_summary(rel_result))
        elif args.command == "freeze":
            written = _run_freeze(args)
            print(f"wrote {len(written)} files to {args.out}")
    except (
        config.ConfigError,
        InstanceConfigError,
        WorkbookError,
        LoadError,
        ReleaseError,
        ProblemError,
        ContractValidationError,
        MissingSourceMetadataError,
        psycopg.Error,
        OSError,
        ValueError,
        YAML_ERROR,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
