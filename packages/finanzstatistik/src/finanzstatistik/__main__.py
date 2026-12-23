"""Command-line interface for the ``finanzstatistik`` application package.

Usage::

    python -m finanzstatistik load --instance <dir> --source <id> \\
        --fetched-at <ISO date or time> <file>...
    python -m finanzstatistik release --instance <dir> --out <dir> \\
        --released-by <name> [--note <text>]
    python -m finanzstatistik freeze --release <label|latest> --out <dir> \\
        [--spec <path>]
    python -m finanzstatistik compare [--release <label|latest>] [--ars <ars>]

Delegates ``load``, ``release`` and ``freeze`` mechanics to :mod:`malenter.cli`
(reading ``MALENTER_DATABASE_URL`` through :mod:`malenter.config` and nowhere
else) and adds the finance-statistics-specific ``compare`` subcommand. Exits
``0`` on success and ``1`` on any error, printing the reason to ``stderr``.
"""

from __future__ import annotations

import argparse

import psycopg

from finanzstatistik.answers import load_release
from finanzstatistik.bylaw_reader import BylawTaxRatesError
from finanzstatistik.compare import (
    compare_indicator_rows,
    format_comparison_report,
)
from finanzstatistik.debt_reader import DebtWorkbookError
from finanzstatistik.freeze import DEFAULT_SPEC_PATH, freeze_release
from finanzstatistik.indicators import UnknownIndicatorError
from finanzstatistik.instance import load_source
from finanzstatistik.load import FileLoadResult, load_prepared, prepare_files
from finanzstatistik.realsteuer_reader import RealTaxError
from finanzstatistik.release import DATASET_ID, format_release_summary, release
from finanzstatistik.wegweiser_reader import WegweiserError
from malenter import config, db
from malenter.cli import DatasetCliSpec, ExtraCommand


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


def _configure_compare_parser(compare_parser: argparse.ArgumentParser) -> None:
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


def _run_compare_command(args: argparse.Namespace) -> str:
    url = config.database_url()
    conninfo = db.psycopg_url(url)
    with psycopg.connect(conninfo) as conn:
        data = load_release(conn, release=args.release)
    reports = compare_indicator_rows(data.rows, ars=args.ars)
    return format_comparison_report(reports)


_CLI_SPEC = DatasetCliSpec(
    prog="python -m finanzstatistik",
    description=(
        "Load, release and freeze official municipal finance statistics for the open data platform."
    ),
    dataset_id=DATASET_ID,
    default_spec_path=DEFAULT_SPEC_PATH,
    load_help="Read one or more finance-statistics files and load them into the database.",
    load_files_help=(
        "One or more official finance-statistics files (.pdf, .xlsx or .csv) to read and load."
    ),
    missing_file_label="Finance-statistics file",
    release_help=(
        "Release loaded finance-statistics rows into published and write the dataset files."
    ),
    freeze_help="Write frozen finance-statistics read-API answers as validated UTF-8 JSON files.",
    freeze_release_example="2026-12-18.1",
    load_source=load_source,
    prepare_files=prepare_files,
    load_prepared=load_prepared,
    format_load_summary=format_summary,
    release_fn=release,
    format_release_summary=format_release_summary,
    freeze_release_fn=freeze_release,
    extra_commands={
        "compare": ExtraCommand(
            help="Compare overlapping cross-source indicator pairs in a released snapshot.",
            configure=_configure_compare_parser,
            run=_run_compare_command,
        )
    },
    caught_exceptions=(
        BylawTaxRatesError,
        DebtWorkbookError,
        RealTaxError,
        WegweiserError,
        UnknownIndicatorError,
    ),
)


main = _CLI_SPEC.main


if __name__ == "__main__":
    raise SystemExit(main())
