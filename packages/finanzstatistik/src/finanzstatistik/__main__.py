"""Command-line interface for the ``finanzstatistik`` application package.

Usage::

    python -m finanzstatistik load --instance <dir> --source <id> \\
        --fetched-at <ISO date or time> <file>...
    python -m finanzstatistik release --instance <dir> --out <dir> \\
        --released-by <name> [--note <text>]
    python -m finanzstatistik freeze --release <label|latest> --out <dir> \\
        [--spec <path>]
    python -m finanzstatistik compare [--release <label|latest>] [--ars <ars>]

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

from finanzstatistik.answers import load_release
from finanzstatistik.bylaw_reader import BylawTaxRatesError
from finanzstatistik.compare import (
    PairComparisonReport,
    compare_indicator_rows,
    format_comparison_report,
)
from finanzstatistik.debt_reader import DebtWorkbookError
from finanzstatistik.freeze import (
    DEFAULT_SPEC_PATH,
    freeze_release,
    load_contract_validator,
    resolve_spec_path,
)
from finanzstatistik.indicators import UnknownIndicatorError
from finanzstatistik.instance import InstanceConfigError, load_instance, load_source
from finanzstatistik.load import (
    FileLoadResult,
    LoadError,
    load_prepared,
    parse_fetched_at,
    prepare_files,
)
from finanzstatistik.realsteuer_reader import RealTaxError
from finanzstatistik.release import (
    FinanceStatsReleaseResult,
    format_release_summary,
    release,
)
from finanzstatistik.wegweiser_reader import WegweiserError
from malenter import config, db
from malenter.freeze import YAML_ERROR, ContractValidationError, ProblemError
from malenter.release import ReleaseError, validate_released_by


def format_summary(result: FileLoadResult) -> str:
    """Render one summary line for a loaded finance-statistics file."""
    years = [yr.fiscal_year for yr in result.years]
    year_label = str(years[0]) if len(years) == 1 else f"{min(years)}-{max(years)}"
    actions = {yr.action for yr in result.years}
    action_label = next(iter(actions)) if len(actions) == 1 else "mixed"
    total_rows = sum(yr.rows_written for yr in result.years)
    missing_notes = [
        f"{yr.fiscal_year}: {', '.join(yr.missing_columns)}"
        for yr in result.years
        if yr.missing_columns
    ]
    missing_suffix = (
        f"; blank printed column(s): {'; '.join(missing_notes)}" if missing_notes else ""
    )
    overlap_notes = [msg for yr in result.years for msg in yr.overlap_warnings]
    overlap_suffix = (
        f"; overlap warning(s): {'; '.join(overlap_notes)} (release will refuse until resolved)"
        if overlap_notes
        else ""
    )
    return (
        f"{result.source_id} ({year_label}): {action_label} "
        f"({total_rows} rows across {len(result.years)} year(s), "
        f"document {result.document_id}{missing_suffix}{overlap_suffix})"
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m finanzstatistik",
        description=(
            "Load, release and freeze official municipal finance statistics for the open data platform."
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
        help="One or more official finance-statistics files (.pdf, .xlsx or .csv) to read and load.",
    )

    release_parser = subparsers.add_parser(
        "release",
        help="Release loaded finance-statistics rows into published and write the dataset files.",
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
        help="Output root directory; dataset files are written into <out>/finanzstatistik/<label>/.",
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
        help="Write frozen finance-statistics read-API answers as validated UTF-8 JSON files.",
    )
    freeze_parser.add_argument(
        "--release",
        required=True,
        help='Release label (for example "2026-12-18.1") or "latest".',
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

    compare_parser = subparsers.add_parser(
        "compare",
        help="Compare overlapping cross-source indicator pairs in a released snapshot.",
    )
    compare_parser.add_argument(
        "--release",
        default="latest",
        help='Release label (for example "2026-12-22.1") or "latest" (default: latest).',
    )
    compare_parser.add_argument(
        "--ars",
        default=None,
        help="Optional 12-digit regional key when a release contains multiple areas.",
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


def _run_release(args: argparse.Namespace) -> FinanceStatsReleaseResult:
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

    url = config.database_url()
    conninfo = db.psycopg_url(url)
    with psycopg.connect(conninfo) as conn:
        return freeze_release(
            conn,
            args.out,
            release=args.release,
            spec_path=spec_path,
        )


def _run_compare(args: argparse.Namespace) -> tuple[PairComparisonReport, ...]:
    url = config.database_url()
    conninfo = db.psycopg_url(url)
    with psycopg.connect(conninfo) as conn:
        data = load_release(conn, release=args.release)
    return compare_indicator_rows(data.rows, ars=args.ars)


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
        elif args.command == "release":
            rel_result = _run_release(args)
            print(format_release_summary(rel_result))
        elif args.command == "freeze":
            written = _run_freeze(args)
            print(f"wrote {len(written)} files to {args.out}")
        elif args.command == "compare":
            reports = _run_compare(args)
            print(format_comparison_report(reports))
    except (
        config.ConfigError,
        InstanceConfigError,
        BylawTaxRatesError,
        DebtWorkbookError,
        RealTaxError,
        WegweiserError,
        UnknownIndicatorError,
        LoadError,
        ReleaseError,
        ProblemError,
        ContractValidationError,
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
