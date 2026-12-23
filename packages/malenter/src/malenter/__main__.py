"""Command-line interface for the core ``malenter`` package.

Usage::

    python -m malenter db upgrade [revision]
    python -m malenter db current [--verbose]
    python -m malenter pipeline --instance <dir> [--plan] [--released-by <name>] ...
    python -m malenter test-archive [--instance <dir>] [-- <pytest args>...]
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from malenter import config, db, pipeline


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m malenter",
        description="Core operations for the open data platform.",
    )
    subparsers = parser.add_subparsers(dest="group", required=True)

    db_parser = subparsers.add_parser("db", help="Manage database migrations.")
    db_sub = db_parser.add_subparsers(dest="db_command", required=True)

    upgrade_parser = db_sub.add_parser("upgrade", help="Migrate the database forward.")
    upgrade_parser.add_argument(
        "revision",
        nargs="?",
        default="head",
        help="Target revision (default: head).",
    )

    current_parser = db_sub.add_parser("current", help="Print the current database revision.")
    current_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show detailed revision information.",
    )

    pipe_parser = subparsers.add_parser(
        "pipeline",
        help="Rebuild database, releases, proof and frozen API answers from archived originals.",
    )
    pipe_parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml and sources/).",
    )
    pipe_parser.add_argument(
        "--out",
        type=Path,
        default=Path("_workspace/release"),
        help="Output root for releases and frozen answers (default: _workspace/release).",
    )
    pipe_parser.add_argument(
        "--released-by",
        default=None,
        help="Name of the person cutting the releases (required unless --plan is set).",
    )
    pipe_parser.add_argument(
        "--note",
        default=None,
        help="Optional release note passed to every *-release command.",
    )
    pipe_parser.add_argument(
        "--archive-root",
        type=Path,
        default=None,
        help="Override the datasets root (rebases default [archives] paths under it).",
    )
    pipe_parser.add_argument(
        "--archive",
        action="append",
        default=[],
        metavar="KEY=PATH",
        help="Override one archive folder from instance.toml [archives] (repeatable).",
    )
    pipe_parser.add_argument(
        "--compare",
        action="append",
        default=[],
        metavar="FOLDER",
        help=(
            "Compare released CSV files byte by byte against an earlier release folder "
            "(release root or dataset=folder; repeatable)."
        ),
    )
    pipe_parser.add_argument(
        "--plan",
        action="store_true",
        help="Print every step in order and change nothing.",
    )

    archive_parser = subparsers.add_parser(
        "test-archive",
        help="Set archive variables from an instance's defaults and run the real-archive tests.",
    )
    archive_parser.add_argument(
        "--instance",
        type=Path,
        default=None,
        help="Instance directory (defaults to the single instance under instances/ with [archives]).",
    )
    archive_parser.add_argument(
        "pytest_args",
        nargs=argparse.REMAINDER,
        help="Extra arguments forwarded to pytest.",
    )

    return parser


def _run_pipeline_cli(args: argparse.Namespace) -> int:
    try:
        overrides = pipeline.parse_archive_overrides(args.archive)
        if not args.plan:
            config.database_url()
        result = pipeline.run_pipeline(
            args.instance,
            out_dir=args.out,
            released_by=args.released_by,
            note=args.note,
            archive_root=args.archive_root,
            archive_overrides=overrides or None,
            compare_items=args.compare,
            plan_only=args.plan,
        )
    except config.ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (
        pipeline.InstanceConfigError,
        pipeline.ArchiveError,
        pipeline.CompareError,
        pipeline.PipelineFailure,
        OSError,
        ValueError,
        RuntimeError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not result.comparisons_passed:
        return 1
    return 0


def _run_test_archive_cli(args: argparse.Namespace) -> int:
    try:
        instance_dir = args.instance or pipeline.discover_archive_instance(Path("instances"))
        extra = [arg for arg in args.pytest_args if arg != "--"]
        return pipeline.run_test_archive(
            instance_dir,
            environ=os.environ,
            extra_pytest_args=extra,
        )
    except (pipeline.InstanceConfigError, pipeline.ArchiveError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m malenter`` CLI.

    Args:
        argv: Argument vector without the program name; defaults to ``sys.argv[1:]``.

    Returns:
        Process exit status (``0`` on success, ``1`` on runtime error, ``2`` on configuration error).
    """
    args = _build_parser().parse_args(argv)

    if args.group == "pipeline":
        return _run_pipeline_cli(args)
    if args.group == "test-archive":
        return _run_test_archive_cli(args)

    try:
        url = config.database_url()
    except config.ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.group == "db":
        if args.db_command == "upgrade":
            db.upgrade(url, args.revision)
        elif args.db_command == "current":
            db.current(url, verbose=args.verbose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
