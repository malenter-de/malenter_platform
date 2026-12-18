"""Command-line interface for the ``finanzstatistik`` application package.

Usage::

    python -m finanzstatistik load --instance <dir> --source <id> \\
        --fetched-at <ISO date or time> <file>...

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

from finanzstatistik.debt_reader import DebtWorkbookError
from finanzstatistik.indicators import UnknownIndicatorError
from finanzstatistik.instance import InstanceConfigError, load_instance, load_source
from finanzstatistik.load import (
    FileLoadResult,
    LoadError,
    load_prepared,
    parse_fetched_at,
    prepare_files,
)
from finanzstatistik.wegweiser_reader import WegweiserError
from malenter import config, db


def format_summary(result: FileLoadResult) -> str:
    """Render one summary line for a loaded finance-statistics file."""
    years = [yr.fiscal_year for yr in result.years]
    year_label = str(years[0]) if len(years) == 1 else f"{min(years)}-{max(years)}"
    actions = {yr.action for yr in result.years}
    action_label = next(iter(actions)) if len(actions) == 1 else "mixed"
    total_rows = sum(yr.rows_written for yr in result.years)
    return (
        f"{result.source_id} ({year_label}): {action_label} "
        f"({total_rows} rows across {len(result.years)} year(s), document {result.document_id})"
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m finanzstatistik",
        description=(
            "Load official municipal finance statistics into the open data platform database."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    load_parser = subparsers.add_parser(
        "load",
        help="Read one or more finance-statistics files and load them into the database.",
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
        help="One or more official finance-statistics files (.xlsx or .csv) to read and load.",
    )
    return parser


def _run_load(args: argparse.Namespace) -> tuple[FileLoadResult, ...]:
    fetched_at = parse_fetched_at(args.fetched_at)
    file_paths: list[Path] = list(args.files)
    for file_path in file_paths:
        if not file_path.is_file():
            msg = f"Finance-statistics file not found: {file_path}"
            raise LoadError(msg)

    instance = load_instance(args.instance)
    source = load_source(args.instance, args.source)

    url = config.database_url()
    conninfo = db.psycopg_url(url)

    # Read and validate every file before opening a database connection.
    prepared = prepare_files(file_paths, instance=instance, source=source)

    with psycopg.connect(conninfo) as conn:
        return load_prepared(
            conn,
            prepared,
            instance=instance,
            source=source,
            fetched_at=fetched_at,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m finanzstatistik`` CLI.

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
    except (
        config.ConfigError,
        InstanceConfigError,
        DebtWorkbookError,
        WegweiserError,
        UnknownIndicatorError,
        LoadError,
        psycopg.Error,
        OSError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
