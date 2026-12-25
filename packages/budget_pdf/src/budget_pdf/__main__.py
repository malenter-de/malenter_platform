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
import hashlib
import sys
from collections import Counter
from pathlib import Path

from budget_pdf.checks import check
from budget_pdf.export import write
from budget_pdf.plans import read_tables
from budget_pdf.text import read_pages
from haushaltsrecht import UnknownStateError, get_state_profile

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
        profile = get_state_profile(args.state)
    except UnknownStateError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    attention = False
    for pdf in args.pdfs:
        reading = read_tables(read_pages(pdf), profile=profile)
        verdicts = [check(table, profile=profile) for table in reading.tables]
        tables_path, _, _ = write(
            args.out, pdf.stem, sha256(pdf), reading.tables, verdicts, reading.outlined
        )
        counts = Counter(v.status for v in verdicts)
        summary = ", ".join(
            f"{counts[s]} {s}" for s in ("exact", "rounding", "failed", "incomplete")
        )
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
        sys.stdout.write(
            f"{pdf.name}: {doc_tag}{reading.pages} pages, {len(reading.tables)} tables ({summary}); "
            f"{reading.repaired} characters repaired, {reading.unknown} unknown, {outlined} "
            f"-> {tables_path}\n"
        )
        if reading.dropped_shapes:
            conflicts = ", ".join("/".join(group) for group in reading.dropped_shapes)
            sys.stdout.write(
                f"  dropped {len(reading.dropped_shapes)} conflicting outline shape(s): "
                f"{conflicts}\n"
            )
        for table, verdict in zip(reading.tables, verdicts, strict=True):
            unit = (
                "overall"
                if table.overall
                else " ".join(filter(None, (table.unit.level, table.unit.key, table.unit.code)))
            )
            supp = f" supplement {table.supplement}" if table.supplement is not None else ""
            if table.notes:
                sys.stdout.write(
                    f"  note: {table.statement}{supp} {unit}, pages {table.pages}: "
                    f"{'; '.join(table.notes)}\n"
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
            sys.stdout.write(
                f"  {verdict.status}: {table.statement}{supp} {unit}, pages {table.pages}: "
                f"{'; '.join(reasons[:4])}\n"
            )
        for number, reason in reading.skipped:
            attention = True
            sys.stdout.write(f"  skipped page {number}: {reason}\n")
    return 1 if attention else 0


if __name__ == "__main__":
    raise SystemExit(main())
