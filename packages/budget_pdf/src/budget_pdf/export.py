"""A document's plans as three CSV files: tables, amounts, and outlined pages.

`<stem>.tables.csv` has one line per table: what it is, where it stands,
what the check found, and what the reader placed where the page misprints
it (`notes`). `<stem>.amounts.csv` has one line per amount, in long
form, joined to its table by `table`: a row's amount has an empty `item`,
an item's amount names the item and the row it is listed under.
`<stem>.outlined.csv` has one line per outlined page whose text is drawn as
vector curves without a usable character layer. Amounts are whole euros, as
printed. Nothing here decides what is published; the document's SHA-256 and
each amount's page say where every number came from.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path

from malenter.reading import SUBROW, Item, Row, SubRow, Table
from malenter.statement_checks import Verdict

TABLE_FIELDS = [
    "table",
    "document_sha256",
    "statement",
    "year",
    "level",
    "key",
    "code",
    "name",
    "parents",
    "pages",
    "status",
    "differences",
    "problems",
    "supplement",
    "overall",
    "notes",
    "kind",
]
AMOUNT_FIELDS = [
    "table",
    "row",
    "item",
    "breakdown",
    "groups",
    "label",
    "column",
    "kind",
    "year",
    "amount",
    "page",
    "part",
]
OUTLINED_FIELDS = ["document_sha256", "page"]


def _format_amount(value: int, *, cents: bool) -> int | str:
    """Format an amount for CSV: whole euros as int, or cents as decimal EUR string."""
    if not cents:
        return value
    euros, rem = divmod(abs(value), 100)
    sign = "-" if value < 0 else ""
    return f"{sign}{euros}.{rem:02d}"


def table_line(index: int, sha256: str, table: Table, verdict: Verdict) -> dict[str, object]:
    """Return one line of the tables file."""
    differences = [
        f"row {f.row} column {f.column}: printed {f.printed}, computed {f.computed} ({f.source})"
        for f in verdict.findings
    ]
    return {
        "table": index,
        "document_sha256": sha256,
        "statement": table.statement,
        "year": table.year,
        "level": table.unit.level,
        "key": table.unit.key or "",
        "code": table.unit.code or "",
        "name": table.unit.name,
        "parents": " > ".join(
            " ".join(filter(None, (u.level, u.key, u.code, u.name))) for u in table.parents
        ),
        "pages": " ".join(str(p) for p in table.pages),
        "status": verdict.status,
        "differences": "; ".join(differences),
        "problems": "; ".join(table.problems + verdict.missing),
        "supplement": "" if table.supplement is None else table.supplement,
        "overall": "yes" if table.overall else "no",
        "notes": "; ".join(table.notes),
        "kind": table.document_kind,
    }


def amount_lines(index: int, table: Table) -> list[dict[str, object]]:
    """Return the amounts of one table, rows first, each followed by its items and sub-rows."""
    lines: list[dict[str, object]] = []

    def add(entry: Row | Item | SubRow, row: int | str | None, item: str, breakdown: str) -> None:
        for column in table.columns:
            if column.number not in entry.amounts:
                continue
            lines.append(
                {
                    "table": index,
                    "row": "" if row is None else row,
                    "item": item,
                    "breakdown": breakdown,
                    "groups": " ".join(entry.groups),
                    "label": entry.label,
                    "column": column.number,
                    "kind": column.kind or "",
                    "year": column.year or "",
                    "amount": _format_amount(entry.amounts[column.number], cents=table.cents),
                    "page": entry.page,
                    "part": column.part or "",
                }
            )

    subrows_by_row: dict[int, list[SubRow]] = {}
    for code in sorted(table.subrows):
        subrow = table.subrows[code]
        match = SUBROW.fullmatch(code)
        parent_no = int(match.group(1)) if match else 0
        subrows_by_row.setdefault(parent_no, []).append(subrow)

    for row in table.rows.values():
        for parent_no in sorted(k for k in subrows_by_row if k < row.number):
            for subrow in subrows_by_row.pop(parent_no):
                add(subrow, subrow.code, "", "")
        add(row, row.number, "", "")
        for item in row.items:
            add(item, row.number, item.number, "yes")
        for subrow in subrows_by_row.pop(row.number, ()):
            add(subrow, subrow.code, "", "")
    for parent_no in sorted(subrows_by_row):
        for subrow in subrows_by_row[parent_no]:
            add(subrow, subrow.code, "", "")
    for item in table.extra:
        add(item, item.row, item.number, "no")
    return lines


def write(
    out: Path,
    stem: str,
    sha256: str,
    tables: list[Table],
    verdicts: list[Verdict],
    outlined: Sequence[int] = (),
) -> tuple[Path, Path, Path]:
    """Write the CSV files of one document (tables, amounts, outlined) and return their paths."""
    out.mkdir(parents=True, exist_ok=True)
    tables_path = out / f"{stem}.tables.csv"
    amounts_path = out / f"{stem}.amounts.csv"
    outlined_path = out / f"{stem}.outlined.csv"
    with tables_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, TABLE_FIELDS)
        writer.writeheader()
        for index, (table, verdict) in enumerate(zip(tables, verdicts, strict=True), 1):
            writer.writerow(table_line(index, sha256, table, verdict))
    with amounts_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, AMOUNT_FIELDS)
        writer.writeheader()
        for index, table in enumerate(tables, 1):
            writer.writerows(amount_lines(index, table))
    with outlined_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, OUTLINED_FIELDS)
        writer.writeheader()
        for page in outlined:
            writer.writerow({"document_sha256": sha256, "page": page})
    return tables_path, amounts_path, outlined_path
