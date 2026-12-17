"""Reading PDF files written here: the glyph repair, and a plan from file to CSV."""

from __future__ import annotations

import csv

import pytest

from budget_pdf.__main__ import main
from budget_pdf.checks import check
from budget_pdf.plans import read_tables
from budget_pdf.text import read_pages

pytestmark = pytest.mark.integration


def test_a_font_without_unicode_map_is_repaired(tmp_path, pdf) -> None:
    path = pdf(
        tmp_path / "glyphs.pdf",
        [
            [(74, 700, "Grundsteuer B für Ärzte", "glyphs"), (300, 700, "1.852.882", "glyphs")],
            [(74, 700, "Seite 2 von 2", "plain")],
        ],
    )

    first, second = read_pages(path)

    assert [line.text for line in first.lines] == ["Grundsteuer B für Ärzte 1.852.882"]
    # Every glyph is repaired, the spaces too: the font has no map for any of them.
    assert (first.repaired, first.unknown) == (len("Grundsteuer B für Ärzte1.852.882"), 0)
    assert [line.text for line in second.lines] == ["Seite 2 von 2"]
    assert (second.repaired, second.unknown) == (0, 0)


def test_only_the_pages_asked_for_are_read(tmp_path, pdf) -> None:
    runs = [[(74, 700, f"Seite {n}", "plain")] for n in range(1, 4)]
    path = pdf(tmp_path / "three.pdf", runs)

    assert [(p.number, p.lines[0].text) for p in read_pages(path, [3, 2])] == [
        (2, "Seite 2"),
        (3, "Seite 3"),
    ]


def test_a_plan_is_read_from_its_pdf(tmp_path, sheet, table_rows, plan_pdf) -> None:
    rows = table_rows("financial")
    plan = sheet("financial", 2026)
    first = plan.rows({n: v for n, v in rows.items() if n <= 20}).page(1)
    second = plan.rows({n: v for n, v in rows.items() if n > 20}, groups=False).page(2)
    path = plan_pdf(tmp_path / "plan.pdf", [first, second])

    reading = read_tables(read_pages(path))

    assert reading.skipped == []
    [table] = reading.tables
    assert table.pages == [1, 2]
    assert table.unit.code == "1.1.1.20"
    assert {n: [r.amounts[c] for c in range(4, 11)] for n, r in table.rows.items()} == rows
    assert table.rows[5].groups == ["441", "442", "446"]
    assert check(table).status == "exact"


def test_the_command_writes_both_files_and_says_all_is_well(
    tmp_path, sheet, table_rows, plan_pdf, capsys
) -> None:
    pages = [sheet("result").rows(table_rows("result")).page(1)]
    path = plan_pdf(tmp_path / "Haushaltsplan_2026.pdf", pages)

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 0
    report = capsys.readouterr().out
    assert "1 tables (1 exact, 0 rounding, 0 failed, 0 incomplete)" in report
    with (tmp_path / "out" / "Haushaltsplan_2026.amounts.csv").open(encoding="utf-8") as handle:
        assert len(list(csv.DictReader(handle))) == 26 * 6


def test_the_command_names_a_table_whose_totals_do_not_hold(
    tmp_path, sheet, table_rows, plan_pdf, capsys
) -> None:
    rows = table_rows("result")
    rows[18][1] += 1000
    path = plan_pdf(tmp_path / "plan.pdf", [sheet("result").rows(rows).page()])

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 1
    report = capsys.readouterr().out
    assert "failed: result Produktbudget 120101 1.1.1.20, pages [1]" in report
    assert "row 18 column 5" in report


def test_outlined_pages_in_a_pdf_are_reported_and_exported(tmp_path, pdf, capsys) -> None:
    path = pdf(
        tmp_path / "outlined.pdf",
        [
            [(74, 700, "Inhaltsverzeichnis", "plain")],
            [(292, 6, "2", "plain")],
            [(292, 6, "3", "plain")],
        ],
        curves=[0, 150, 200],
    )

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 0
    report = capsys.readouterr().out
    assert "2 outlined (pages 2-3)" in report
    with (tmp_path / "out" / "outlined.outlined.csv").open(encoding="utf-8") as handle:
        assert [row["page"] for row in csv.DictReader(handle)] == ["2", "3"]


def test_the_command_reports_supplement_in_its_summary(
    tmp_path, four_column_sheet, four_column_rows, plan_pdf, capsys
) -> None:
    page = (
        four_column_sheet("result", 2026, overall=True)
        .rows(four_column_rows("result", overall=True, variant=25))
        .page(26)
    )
    path = plan_pdf(tmp_path / "Nachtrag_2026.pdf", [page], "plain")

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 0
    report = capsys.readouterr().out
    assert "1 tables (1 exact, 0 rounding, 0 failed, 0 incomplete; supplement 1)" in report


def test_a_three_line_supplementary_plan_is_read_from_its_pdf(
    tmp_path, three_line_sheet, three_line_rows, plan_pdf, capsys
) -> None:
    rows = three_line_rows(omit_unchanged=True)
    plan = three_line_sheet(2025)
    pages = [
        plan.rows({n: v for n, v in rows.items() if n <= 17}).page(1),
        plan.rows({n: v for n, v in rows.items() if n > 17}).page(2),
    ]
    path = plan_pdf(tmp_path / "Nachtrag_2025.pdf", pages, "plain")

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 0
    report = capsys.readouterr().out
    assert "1 tables (1 exact, 0 rounding, 0 failed, 0 incomplete; supplement 1)" in report
    with (tmp_path / "out" / "Nachtrag_2025.amounts.csv").open(encoding="utf-8") as handle:
        amounts = list(csv.DictReader(handle))
    row29_col5 = [a for a in amounts if a["row"] == "29" and a["column"] == "5"]
    assert len(row29_col5) == 1
    assert (row29_col5[0]["amount"], row29_col5[0]["part"], row29_col5[0]["kind"]) == (
        "-600",
        "change",
        "plan",
    )
