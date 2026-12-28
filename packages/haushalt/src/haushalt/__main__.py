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
import csv
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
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
    read_document,
)
from haushaltsrecht import UnknownStateError, get_state_profile
from malenter import config, db
from malenter.intake import IntakeError, IntakeException
from malenter.sandbox import SandboxError, run_reader_in_sandbox


@dataclass(frozen=True)
class BudgetPdfInspection:
    """Typed inspection payload returned by ``budget_pdf.__main__:inspect_document``."""

    sha256: str
    table_fields: tuple[str, ...]
    table_rows: tuple[dict[str, str | int | None], ...]
    amount_fields: tuple[str, ...]
    amount_rows: tuple[dict[str, str | int | None], ...]
    outlined_fields: tuple[str, ...]
    outlined_rows: tuple[dict[str, str | int | None], ...]
    header_prefix: str
    detail_lines: tuple[str, ...]
    attention: bool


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
    if result.schedules_unreadable:
        sched_desc = ", ".join(
            (
                f"{u.get('schedule', 'unknown')} "
                + (
                    f"page {u['page']}{'-' + str(u['page_end']) if u.get('page_end') is not None else ''}"
                    if u.get("page") is not None
                    else "no page"
                )
                + f" ({u.get('reason', '')})"
            )
            for u in result.schedules_unreadable
        )
        diagnostics.append(f"unreadable schedules: {sched_desc}")
    if result.skipped_pages:
        if len(result.skipped_pages) <= 5:
            skipped_desc = ", ".join(f"page {p} ({reason})" for p, reason in result.skipped_pages)
            diagnostics.append(f"skipped statement pages: {skipped_desc}")
        else:
            by_reason = Counter(reason for _, reason in result.skipped_pages)
            grouped = ", ".join(f"{count}× {reason}" for reason, count in by_reason.most_common())
            diagnostics.append(f"{len(result.skipped_pages)} skipped statement pages ({grouped})")
    if result.outlined_pages:
        diagnostics.append(f"{len(result.outlined_pages)} outlined page(s)")
    if result.other_plan_years:
        other_desc = ", ".join(str(y) for y in result.other_plan_years)
        diagnostics.append(
            f"other plan year(s) in document not loaded: {other_desc} (run again with --plan-year)"
        )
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
        help="Read a budget document with the source's configured reader and load it into the database.",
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

    read_parser = subparsers.add_parser(
        "read",
        help="Read budget PDFs inside the safe-intake sandbox and write CSV exports.",
    )
    read_parser.add_argument("pdfs", nargs="+", type=Path, help="Budget PDF files to inspect.")
    read_parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Directory for the tables, amounts and outlined CSV files.",
    )
    read_parser.add_argument(
        "--state",
        default="SH",
        help="Federal state code whose budget-law profile to use (default: SH).",
    )
    read_parser.add_argument(
        "--instance",
        type=Path,
        default=None,
        help="Optional instance directory for reviewed [[intake.exceptions]] entries.",
    )
    return parser


def _run_load(args: argparse.Namespace) -> LoadResult:
    if args.plan_year <= 0:
        msg = f"--plan-year must be a positive integer, got {args.plan_year}"
        raise LoadError(msg)
    fetched_at = parse_fetched_at(args.fetched_at)
    if not args.pdf.is_file():
        msg = f"Document file not found: {args.pdf}"
        raise LoadError(msg)

    instance = load_instance(args.instance)
    source = load_source(args.instance, args.source)
    # Verify the file is known in the source state before spending time parsing.
    declared = source.find_document(
        args.pdf.name, file_bytes=args.pdf.stat().st_size, path=args.pdf
    )

    url = config.database_url()
    conninfo = db.psycopg_url(url)

    reading, digest, file_bytes, parser_name, parser_version = read_document(
        args.pdf,
        reader=source.reader,
        profile=instance.profile,
        intake_exceptions=instance.intake_exceptions,
        declared=declared,
    )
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
            parser=parser_name,
            parser_version=parser_version,
            declared=declared,
        )


def _write_csv(
    out_path: Path,
    fieldnames: Sequence[str],
    rows: Sequence[dict[str, str | int | None]],
) -> None:
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _run_read(args: argparse.Namespace) -> int:
    try:
        get_state_profile(args.state)
    except UnknownStateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    intake_exceptions: tuple[IntakeException, ...] = ()
    if args.instance is not None:
        intake_exceptions = load_instance(args.instance).intake_exceptions

    attention = False
    for pdf in args.pdfs:
        if not pdf.is_file():
            msg = f"PDF file not found: {pdf}"
            raise LoadError(msg)
        inspection = run_reader_in_sandbox(
            pdf,
            "budget_pdf.__main__:inspect_document",
            BudgetPdfInspection,
            kind="pdf",
            kwargs={"state": args.state},
            exceptions=intake_exceptions,
            error_types=(UnknownStateError,),
        )
        args.out.mkdir(parents=True, exist_ok=True)
        tables_path = args.out / f"{pdf.stem}.tables.csv"
        amounts_path = args.out / f"{pdf.stem}.amounts.csv"
        outlined_path = args.out / f"{pdf.stem}.outlined.csv"
        _write_csv(tables_path, inspection.table_fields, inspection.table_rows)
        _write_csv(amounts_path, inspection.amount_fields, inspection.amount_rows)
        _write_csv(outlined_path, inspection.outlined_fields, inspection.outlined_rows)
        sys.stdout.write(f"{inspection.header_prefix} -> {tables_path}\n")
        for line in inspection.detail_lines:
            sys.stdout.write(f"{line}\n")
        if inspection.attention:
            attention = True
    return 1 if attention else 0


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
            return 0
        if args.command == "read":
            return _run_read(args)
    except (
        config.ConfigError,
        InstanceConfigError,
        DocumentNotInStateError,
        IntakeError,
        SandboxError,
        LoadError,
        UnknownStateError,
        psycopg.Error,
        OSError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
