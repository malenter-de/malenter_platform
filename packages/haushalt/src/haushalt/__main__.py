"""Command-line interface for the ``haushalt`` application package.

Usage::

    python -m haushalt load --instance <dir> --source <id> \\
        --plan-year <year> --fetched-at <ISO date or time> <pdf>

Reads the database connection URL from :mod:`malenter.config`
(``MALENTER_DATABASE_URL``) and nowhere else. Exits ``0`` when the reading is
loaded and ``1`` on any error, printing the reason to ``stderr``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import psycopg

from haushalt.instance import (
    DocumentNotInStateError,
    InstanceConfigError,
    load_instance,
    load_source,
)
from haushalt.load import (
    CHECK_STATUSES,
    LoadError,
    LoadResult,
    load_reading,
    parse_fetched_at,
    read_pdf,
)
from malenter import config, db


def format_summary(result: LoadResult) -> str:
    """Render the one-line summary printed after a successful load."""
    statuses = ", ".join(f"{result.statuses.get(status, 0)} {status}" for status in CHECK_STATUSES)
    supp_part = (
        f" (supplement {result.supplement} of load {result.amends_load_id})"
        if result.supplement is not None
        else ""
    )
    diagnostics: list[str] = []
    if result.tax_overview_tables:
        diagnostics.append(f"{result.tax_overview_tables} tax overview table(s)")
    if result.tax_overview_unreadable:
        pages_desc = ", ".join(
            f"page {p} ({reason})" for p, reason in result.tax_overview_unreadable
        )
        diagnostics.append(f"unreadable tax overview: {pages_desc}")
    if result.skipped_pages:
        skipped_desc = ", ".join(f"page {p} ({reason})" for p, reason in result.skipped_pages)
        diagnostics.append(f"skipped statement pages: {skipped_desc}")
    if result.outlined_pages:
        diagnostics.append(f"{len(result.outlined_pages)} outlined page(s)")
    diag_suffix = f"; {'; '.join(diagnostics)}" if diagnostics else ""
    return (
        f"load {result.load_id}{supp_part}: {result.units} units, {result.tables} tables "
        f"({statuses}), {result.lines} lines, {result.amounts} amounts{diag_suffix}"
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m haushalt",
        description="Load parsed municipal budget plans into the open data platform database.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    load_parser = subparsers.add_parser(
        "load",
        help="Read a budget PDF with budget_pdf and load it into the database.",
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
        "--plan-year",
        "--fiscal-year",
        dest="plan_year",
        type=int,
        required=True,
        help="Fiscal year the document plans (budget plan) or closes (annual accounts).",
    )
    load_parser.add_argument(
        "--fetched-at",
        required=True,
        help="ISO 8601 date or timestamp when the document was fetched.",
    )
    load_parser.add_argument(
        "pdf",
        type=Path,
        help="Path to the budget PDF file to read and load.",
    )
    return parser


def _run_load(args: argparse.Namespace) -> LoadResult:
    if args.plan_year <= 0:
        msg = f"--plan-year must be a positive integer, got {args.plan_year}"
        raise LoadError(msg)
    fetched_at = parse_fetched_at(args.fetched_at)
    if not args.pdf.is_file():
        msg = f"PDF file not found: {args.pdf}"
        raise LoadError(msg)

    instance = load_instance(args.instance)
    source = load_source(args.instance, args.source)
    # Verify the file is known in the source state before spending time parsing the PDF.
    source.find_document(args.pdf.name, file_bytes=args.pdf.stat().st_size)

    url = config.database_url()
    conninfo = db.psycopg_url(url)

    reading, digest, file_bytes = read_pdf(args.pdf, profile=instance.profile)
    with psycopg.connect(conninfo) as conn:
        return load_reading(
            conn,
            reading,
            instance=instance,
            source=source,
            plan_year=args.plan_year,
            filename=args.pdf.name,
            sha256=digest,
            file_bytes=file_bytes,
            fetched_at=fetched_at,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m haushalt`` CLI.

    Args:
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success, ``1`` on any runtime or configuration error.
    """
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "load":
            result = _run_load(args)
            print(format_summary(result))
    except (
        config.ConfigError,
        InstanceConfigError,
        DocumentNotInStateError,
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
