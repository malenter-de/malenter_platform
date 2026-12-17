"""Integration tests: synthetic PDF -> budget_pdf reader -> haushalt mapping."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from budget_pdf.export import amount_lines
from haushalt.instance import load_instance, load_source
from haushalt.load import map_reading, read_pdf

pytestmark = pytest.mark.integration


def test_synthetic_budget_pdf_parses_and_maps_without_loss(
    tmp_path: Path,
    musterstadt_dir: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
) -> None:
    """Build a multi-page synthetic PDF, parse it with budget_pdf and verify full mapping."""
    res_rows = table_rows("result", base=100)
    page1 = (
        sheet(
            "result",
            year=2026,
            units=(
                ("Budgetgruppe", "1203", "Bauen"),
                ("Produktgruppe", "551", "5.5.1", "Gruenflaechen"),
            ),
        )
        .rows(res_rows)
        .page(1)
    )

    # Detailed table for the same unit with breakdown items under row 1 and an extra item under row 26.
    s2 = sheet(
        "result",
        year=2026,
        units=(
            ("Budgetgruppe", "1203", "Bauen"),
            ("Produktgruppe", "551", "5.5.1", "Gruenflaechen"),
        ),
    )
    for number, values in res_rows.items():
        s2.row(number, f"Zeile {number}", list(values))
        if number == 1:
            part_a = [v // 2 for v in values]
            part_b = [v - a for v, a in zip(values, part_a, strict=True)]
            s2.item("4012000", "Ertrag A", list(part_a))
            s2.item("4013000", "Ertrag B", list(part_b))
        if number == 26:
            s2.item("3161000", "Kreditaufnahme", [None, None, 5000, None, None, None])
    page2 = s2.page(2)

    # Second unit sharing level + key below a different parent, as a financial statement.
    fin_rows = table_rows("financial", base=80)
    page3 = (
        sheet(
            "financial",
            year=2026,
            units=(
                ("Budgetgruppe", "1204", "Schulen"),
                ("Produktgruppe", "551", "5.5.1", "Gruenflaechen"),
            ),
        )
        .rows(fin_rows)
        .page(3)
    )

    # Incomplete financial table (missing total row 36).
    incomplete_rows = dict(table_rows("financial", base=50))
    del incomplete_rows[36]
    page4 = (
        sheet(
            "financial",
            year=2026,
            units=(("Produktbudget", "120101", "1.1.1.20", "Hauptamt"),),
        )
        .rows(incomplete_rows)
        .page(4)
    )

    pdf_path = plan_pdf(tmp_path / "Haushaltsplan_2026.pdf", [page1, page2, page3, page4], "plain")

    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "budget_documents")
    state_doc = source.find_document(pdf_path.name)
    assert instance.area.ars == "999990000000"
    assert state_doc.kind == "budget_plan"

    reading, digest, file_bytes = read_pdf(pdf_path)
    assert len(digest) == 64
    assert file_bytes == pdf_path.stat().st_size
    assert reading.pages == 4
    assert len(reading.tables) == 4

    mapped = map_reading(reading)
    slugs = {unit.slug for unit in mapped.units}
    assert slugs == {
        "budgetgruppe-1203",
        "1203-produktgruppe-551",
        "budgetgruppe-1204",
        "1204-produktgruppe-551",
        "produktbudget-120101",
    }
    assert mapped.status_counts == {"exact": 3, "rounding": 0, "failed": 0, "incomplete": 1}
    assert [t.part for t in mapped.tables[:2]] == [1, 2]
    assert mapped.tables[1].detailed is True

    reader_amount_count = sum(
        len(amount_lines(idx, tbl)) for idx, tbl in enumerate(reading.tables, start=1)
    )
    assert mapped.amount_count == reader_amount_count
