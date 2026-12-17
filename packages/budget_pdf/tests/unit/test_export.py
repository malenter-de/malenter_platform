"""The CSV files of a document: one line per table, one line per amount."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from budget_pdf.checks import check
from budget_pdf.export import write
from budget_pdf.plans import read_tables

pytestmark = pytest.mark.unit


def read(path: Path) -> list[dict[str, str]]:
    """Return a CSV file's lines as dictionaries."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_tables_and_amounts_are_written_with_their_source(tmp_path, sheet, table_rows) -> None:
    rows = table_rows("result")
    plan = sheet("result", 2026)
    for number, values in rows.items():
        plan.row(number, f"Zeile {number}", list(values))
        if number == 1:
            plan.item("4011000", "Grundsteuer A", list(values))
    plan.line(plan.words(74, "6927000 Kreditaufnahme", 0) + plan.amounts([1] * 6, 0))
    reading = read_tables([plan.page(584)])
    verdicts = [check(t) for t in reading.tables]

    tables_path, amounts_path, _ = write(tmp_path, "plan", "ab" * 32, reading.tables, verdicts)

    [line] = read(tables_path)
    assert line["document_sha256"] == "ab" * 32
    assert (line["statement"], line["year"], line["key"], line["code"]) == (
        "result",
        "2026",
        "120101",
        "1.1.1.20",
    )
    assert (line["pages"], line["status"], line["problems"]) == ("584", "exact", "")
    amounts = read(amounts_path)
    assert len(amounts) == 6 * (len(rows) + 2)
    first = amounts[0]
    assert (first["row"], first["item"], first["column"], first["kind"], first["year"]) == (
        "1",
        "",
        "4",
        "result",
        "2024",
    )
    assert int(first["amount"]) == rows[1][0]
    item = amounts[6]
    assert (item["row"], item["item"], item["breakdown"], item["label"]) == (
        "1",
        "4011000",
        "yes",
        "Grundsteuer A",
    )
    extra = amounts[-1]
    assert (extra["row"], extra["item"], extra["breakdown"]) == ("26", "6927000", "no")


def test_outlined_pages_are_written_to_their_own_file(tmp_path) -> None:
    tables_path, amounts_path, outlined_path = write(
        tmp_path, "plan", "ab" * 32, [], [], outlined=[33, 34, 137]
    )

    assert tables_path.is_file()
    assert amounts_path.is_file()
    assert read(outlined_path) == [
        {"document_sha256": "ab" * 32, "page": "33"},
        {"document_sha256": "ab" * 32, "page": "34"},
        {"document_sha256": "ab" * 32, "page": "137"},
    ]
