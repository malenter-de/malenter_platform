"""Read budget PDFs, check every plan table, write tables, amounts and outlined pages as CSV.

Run as `python -m budget_pdf <pdf>... --out <dir>`. For each document it
prints how many tables were read (with any supplement number), how their check
fared, repaired and unknown character counts and any outlined pages, then the
notes of every table where the reader placed a misprinted row, every table that
failed its check or could not be read whole, with the reason and its pages, and
any skipped plan page.

Exit status: 0 when every table was read and every printed total holds (to
the euro or within rounding) and no plan page was skipped, 1 when a table
needs a person or a plan page was skipped, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from budget_pdf.export import (
    AMOUNT_FIELDS,
    OUTLINED_FIELDS,
    TABLE_FIELDS,
    amount_lines,
    table_line,
)
from budget_pdf.plans import INTENTIONAL_SKIP_REASONS, read_tables
from budget_pdf.text import read_pages
from haushaltsrecht import UnknownStateError, get_state_profile
from malenter.statement_checks import check

NEEDS_A_PERSON = {"failed", "incomplete"}


def sha256(path: Path) -> str:
    """Return a file's SHA-256 as hex."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def format_pages(pages: list[int]) -> str:
    """Format sorted page numbers as compact ranges, e.g. `33-137, 182-187`."""
    if not pages:
        return ""
    ranges: list[str] = []
    start = end = pages[0]
    for page in pages[1:]:
        if page == end + 1:
            end = page
        else:
            ranges.append(f"{start}-{end}" if start != end else str(start))
            start = end = page
    ranges.append(f"{start}-{end}" if start != end else str(start))
    return ", ".join(ranges)


def inspect_document(path: Path, *, state: str = "SH") -> dict[str, Any]:
    """Read one budget PDF, check every table and return a JSON-serializable inspection payload.

    Designed to execute inside ``malenter.sandbox`` (read-only input, no output
    files written inside the sandbox) as well as from the standalone
    ``python -m budget_pdf`` developer CLI.
    """
    profile = get_state_profile(state)
    reading = read_tables(read_pages(path), profile=profile)
    verdicts = [check(table, profile=profile) for table in reading.tables]
    digest = sha256(path)

    table_rows = [
        table_line(index, digest, table, verdict)
        for index, (table, verdict) in enumerate(zip(reading.tables, verdicts, strict=True), 1)
    ]
    amount_rows = [
        row for index, table in enumerate(reading.tables, 1) for row in amount_lines(index, table)
    ]
    outlined_rows = [{"document_sha256": digest, "page": page} for page in reading.outlined]

    counts = Counter(v.status for v in verdicts)
    summary = ", ".join(f"{counts[s]} {s}" for s in ("exact", "rounding", "failed", "incomplete"))
    supplements = sorted({t.supplement for t in reading.tables if t.supplement is not None})
    if supplements:
        summary += f"; supplement {', '.join(str(n) for n in supplements)}"
    doc_tag = ""
    if reading.document_kind is not None:
        year_part = f" {reading.year}" if reading.year is not None else ""
        doc_tag = f"[{reading.document_kind}{year_part}] "
    outlined = (
        f"{len(reading.outlined)} outlined (pages {format_pages(reading.outlined)})"
        if reading.outlined
        else "0 outlined"
    )
    header_prefix = (
        f"{path.name}: {doc_tag}{reading.pages} pages, {len(reading.tables)} tables ({summary}); "
        f"{reading.repaired} characters repaired, {reading.unknown} unknown, {outlined}"
    )

    detail_lines: list[str] = []
    if reading.dropped_shapes:
        conflicts = ", ".join("/".join(group) for group in reading.dropped_shapes)
        detail_lines.append(
            f"  dropped {len(reading.dropped_shapes)} conflicting outline shape(s): {conflicts}"
        )

    attention = False
    for table, verdict in zip(reading.tables, verdicts, strict=True):
        unit = (
            "overall"
            if table.overall
            else " ".join(filter(None, (table.unit.level, table.unit.key, table.unit.code)))
        )
        supp = f" supplement {table.supplement}" if table.supplement is not None else ""
        if table.notes:
            detail_lines.append(
                f"  note: {table.statement}{supp} {unit}, pages {table.pages}: "
                f"{'; '.join(table.notes)}"
            )
        if verdict.status not in NEEDS_A_PERSON:
            continue
        attention = True
        reasons = table.problems + verdict.missing
        reasons += [
            f"row {f.row} column {f.column}: printed {f.printed}, computed {f.computed}"
            for f in verdict.findings
            if not f.rounding
        ]
        detail_lines.append(
            f"  {verdict.status}: {table.statement}{supp} {unit}, pages {table.pages}: "
            f"{'; '.join(reasons[:4])}"
        )
    intentional_by_reason: dict[str, list[int]] = {}
    for number, reason in reading.skipped:
        if reason in INTENTIONAL_SKIP_REASONS:
            intentional_by_reason.setdefault(reason, []).append(number)
        else:
            attention = True
            detail_lines.append(f"  skipped page {number}: {reason}")
    for reason, nums in intentional_by_reason.items():
        detail_lines.append(f"  not read ({len(nums)} page(s), {format_pages(nums)}): {reason}")

    return {
        "sha256": digest,
        "table_fields": list(TABLE_FIELDS),
        "table_rows": table_rows,
        "amount_fields": list(AMOUNT_FIELDS),
        "amount_rows": amount_rows,
        "outlined_fields": list(OUTLINED_FIELDS),
        "outlined_rows": outlined_rows,
        "header_prefix": header_prefix,
        "detail_lines": detail_lines,
        "attention": attention,
    }


def _write_csv(out_path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    """Read every document given and report it; see the module docstring."""
    parser = argparse.ArgumentParser(
        prog="python -m budget_pdf",
        description="Read the partial plans of budget PDFs and check their printed totals.",
    )
    parser.add_argument("pdfs", nargs="+", type=Path, help="budget PDFs")
    parser.add_argument("--out", type=Path, required=True, help="directory for the CSV files")
    parser.add_argument(
        "--state",
        default="SH",
        help="federal state code whose budget-law profile to use (default: SH)",
    )
    args = parser.parse_args(argv)

    try:
        get_state_profile(args.state)
    except UnknownStateError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    attention = False
    for pdf in args.pdfs:
        inspection = inspect_document(pdf, state=args.state)
        args.out.mkdir(parents=True, exist_ok=True)
        tables_path = args.out / f"{pdf.stem}.tables.csv"
        amounts_path = args.out / f"{pdf.stem}.amounts.csv"
        outlined_path = args.out / f"{pdf.stem}.outlined.csv"
        _write_csv(tables_path, inspection["table_fields"], inspection["table_rows"])
        _write_csv(amounts_path, inspection["amount_fields"], inspection["amount_rows"])
        _write_csv(outlined_path, inspection["outlined_fields"], inspection["outlined_rows"])
        sys.stdout.write(f"{inspection['header_prefix']} -> {tables_path}\n")
        for line in inspection["detail_lines"]:
            sys.stdout.write(f"{line}\n")
        if inspection["attention"]:
            attention = True
    return 1 if attention else 0


if __name__ == "__main__":
    raise SystemExit(main())
