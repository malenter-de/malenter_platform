"""Reading outlined budget PDFs: curves to words, per-document alphabet learning, checks."""

from __future__ import annotations

import csv

import pytest

from budget_pdf.__main__ import main
from budget_pdf.plans import read_tables
from budget_pdf.text import Line, Page, Word, read_pages
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.statement_checks import check

pytestmark = pytest.mark.integration

# Synthetic model-form row labels using the same vocabulary of letters that
# real model-form rows carry (without copying any real document's figures).
RESULT_LABELS = {
    1: "Steuern und ähnliche Abgaben",
    2: "Zuwendungen und allgemeine Umlagen",
    3: "sonstige Transfererträge",
    4: "öffentlich-rechtliche Leistungsentgelte",
    5: "privatrechtliche Leistungsentgelte",
    6: "Kostenerstattungen und Kostenumlagen",
    7: "sonstige Erträge",
    8: "aktivierte Eigenleistungen",
    9: "Bestandsveränderungen",
    10: "Erträge",
    11: "Personalaufwendungen",
    12: "Versorgungsaufwendungen",
    13: "Aufwendungen für Sach- u. Dienstleistungen",
    14: "bilanzielle Abschreibungen",
    15: "Transferaufwendungen",
    16: "sonstige Aufwendungen",
    17: "davon Verfügungsmittel",
    18: "Globale Minderaufwendungen",
    19: "Aufwendungen",
    20: "Ergebnis der laufenden Verwaltungstätigkeit",
    21: "Finanzerträge",
    22: "Zinsen und sonstige Finanzaufwendungen",
    23: "Finanzergebnis",
    24: "Ergebnis vor Berücksichtigung",
    25: "Erträge aus internen Leistungsbeziehungen",
    26: "Aufwendungen aus internen Leistungsbeziehungen",
    27: "Ergebnis",
}


def _labelled_four_column(sheet_cls, rows, *, overall: bool, page_no: int, units=None) -> Page:
    plan = sheet_cls("result", 2026, overall=overall, units=units)
    for number, values in rows.items():
        plan.row(number, RESULT_LABELS.get(number, f"Zeile {number}"), list(values))
    plan.line(
        plan.words(74, "= Nettoabschreibungsaufwand", 0) + plan.amounts([0, None, None, 0], 0)
    )
    return plan.page(page_no)


def test_outlined_four_column_partial_plan_is_read_and_checked(
    tmp_path, four_column_sheet, four_column_rows, outlined_pdf
) -> None:
    overall_rows = four_column_rows("result", overall=True, variant=25, base=1000)
    partial_rows = four_column_rows("result", overall=False, variant=27, base=100)
    written_overall = _labelled_four_column(
        four_column_sheet, overall_rows, overall=True, page_no=1
    )
    drawn_partial = _labelled_four_column(
        four_column_sheet,
        partial_rows,
        overall=False,
        page_no=2,
        units=(("Produkt", "11179", "Gebäude Plan"),),
    )
    path = outlined_pdf(
        tmp_path / "supplement.pdf",
        [(written_overall, False), (drawn_partial, True)],
        jitter=0.03,
        borders=True,
    )

    reading = read_tables(read_pages(path), profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    assert reading.outlined == []
    assert len(reading.tables) == 2
    _, partial = reading.tables
    assert (partial.statement, partial.year, partial.supplement, partial.overall) == (
        "result",
        2026,
        1,
        False,
    )
    assert partial.unit.key == "11179"
    assert partial.unit.name == "Gebäude Plan"
    assert partial.pages == [2]
    assert partial.problems == []
    assert check(partial, profile=SCHLESWIG_HOLSTEIN).status == "exact"
    for row_no, expected in partial_rows.items():
        got = partial.rows[row_no].amounts
        assert got[4] == expected[0]
        assert got[7] == expected[3]
        if expected[1] is not None:
            assert got[5] == expected[1]
        if expected[2] is not None:
            assert got[6] == expected[2]


def test_alphabet_is_learned_per_document_and_not_reused(
    tmp_path, four_column_sheet, four_column_rows, outlined_pdf
) -> None:
    overall_rows = four_column_rows("result", overall=True, variant=25, base=500)
    partial_rows = four_column_rows("result", overall=False, variant=27, base=120)
    written = _labelled_four_column(four_column_sheet, overall_rows, overall=True, page_no=1)
    drawn = _labelled_four_column(
        four_column_sheet,
        partial_rows,
        overall=False,
        page_no=2,
        units=(("Produkt", "11100", "Plan"),),
    )

    first_pdf = outlined_pdf(tmp_path / "doc_a.pdf", [(written, False), (drawn, True)], seed=1)
    second_pdf = outlined_pdf(tmp_path / "doc_b.pdf", [(written, False), (drawn, True)], seed=2)

    for path in (first_pdf, second_pdf):
        reading = read_tables(read_pages(path), profile=SCHLESWIG_HOLSTEIN)
        assert len(reading.tables) == 2
        assert check(reading.tables[1], profile=SCHLESWIG_HOLSTEIN).status == "exact"
        assert reading.tables[1].rows[1].amounts[4] == partial_rows[1][0]


def test_a_conflicting_shape_is_dropped_and_reported(
    tmp_path, four_column_sheet, four_column_rows, outlined_pdf
) -> None:
    overall_rows = four_column_rows("result", overall=True, variant=25, base=500)
    partial_rows = four_column_rows("result", overall=False, variant=27, base=100)
    written = _labelled_four_column(four_column_sheet, overall_rows, overall=True, page_no=1)
    drawn = _labelled_four_column(
        four_column_sheet,
        partial_rows,
        overall=False,
        page_no=2,
        units=(("Produkt", "11100", "Plan"),),
    )
    # Force digit '8' to draw the exact same shape as digit '9': conflict must
    # drop both from the alphabet, report them, and leave the table incomplete.
    path = outlined_pdf(
        tmp_path / "conflict.pdf",
        [(written, False), (drawn, True)],
        overrides={"8": "9"},
    )

    reading = read_tables(read_pages(path), profile=SCHLESWIG_HOLSTEIN)

    assert any({"8", "9"} <= set(group) for group in reading.dropped_shapes)
    assert len(reading.tables) == 2
    assert check(reading.tables[1], profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_unknown_shape_in_outlined_amount_makes_table_incomplete(
    tmp_path, four_column_sheet, four_column_rows, outlined_pdf
) -> None:
    overall_rows = four_column_rows("result", overall=True, variant=25, base=500)
    partial_rows = four_column_rows("result", overall=False, variant=27, base=100)
    written = _labelled_four_column(four_column_sheet, overall_rows, overall=True, page_no=1)
    drawn = _labelled_four_column(
        four_column_sheet,
        partial_rows,
        overall=False,
        page_no=2,
        units=(("Produkt", "11100", "Plan"),),
    )
    # Replace one character in row 3's empty optional `more` cell with an unknown glyph 'Q'
    row3 = next(line for line in drawn.lines if line.words and line.words[0].text == "3")
    row3.words.insert(-1, Word("1Q0", 360.0, 380.0, row3.y0, row3.y1))

    path = outlined_pdf(
        tmp_path / "unknown_amt.pdf",
        [(written, False), (drawn, True)],
        unknown_marker="Q",
    )

    reading = read_tables(read_pages(path), profile=SCHLESWIG_HOLSTEIN)

    assert len(reading.tables) == 2
    verdict = check(reading.tables[1], profile=SCHLESWIG_HOLSTEIN)
    assert verdict.status == "incomplete"
    assert any("row 3" in p and "unknown shape" in p for p in reading.tables[1].problems)


def test_non_table_outlined_page_with_longer_footer_stays_reported_as_outlined(
    tmp_path, outlined_pdf, capsys
) -> None:
    # A drawn annex page with 150+ curves and a 9-character footer ("Seite 7 186")
    # must still be detected as outlined and exported to outlined.csv.
    annex_lines = [
        Line([Word("Erfolgsplan", 60.0, 120.0, 700.0 - 15.0 * i, 706.0 - 15.0 * i)])
        for i in range(18)
    ]
    annex = Page(number=1, lines=annex_lines)
    path = outlined_pdf(
        tmp_path / "annex.pdf",
        [(annex, True)],
        footers=["Seite 7 186"],
        borders=False,
    )

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 0
    report = capsys.readouterr().out
    assert "1 outlined (pages 1)" in report
    with (tmp_path / "out" / "annex.outlined.csv").open(encoding="utf-8") as handle:
        assert [row["page"] for row in csv.DictReader(handle)] == ["1"]


def test_outlined_six_column_partial_financial_plan_is_read_and_checked(
    tmp_path, four_column_sheet, six_column_sheet, four_column_rows, six_column_rows, outlined_pdf
) -> None:
    financial_labels = {
        1: "Steuern und ähnliche Abgaben",
        2: "Zuwendungen und allgemeine Umlagen",
        3: "Sonstige Transfereinzahlungen",
        4: "öffentlich-rechtliche Leistungsentgelte",
        5: "privatrechtliche Leistungsentgelte",
        6: "Kostenerstattungen und Kostenumlagen",
        7: "sonstige Einzahlungen",
        8: "Zinsen und sonstige Finanzeinzahlungen",
        9: "Einzahlungen laufende Verwaltung",
        10: "Personalauszahlungen",
        11: "Versorgungsauszahlungen",
        12: "Auszahlungen Sach- u. Dienste",
        13: "Zinsen u. sonstige Auszahlungen",
        14: "Transferauszahlungen",
        15: "sonstige Auszahlungen",
        16: "Auszahlungen laufende Verwaltung",
        17: "Saldo aus laufender Verwaltung",
        18: "Einzahlungen aus Zuweisungen",
        19: "Einzahlungen aus Veräußerung",
        20: "Einzahlungen bewegliches Gut",
        21: "Einzahlungen aus Finanzanlagen",
        22: "Einzahlungen aus Baumaßnahmen",
        23: "Einzahlungen Rückflüsse Dritter",
        24: "Beiträge u. ä. Nutzungsentgelte",
        25: "sonstige Investitionseinzahlungen",
        26: "Summe der investiven Einzahlungen",
        27: "Auszahlungen von Zuweisungen",
        28: "Auszahlungen für Grunderwerb",
        29: "Auszahlungen bewegliches Gut",
        30: "Auszahlungen für Finanzanlagen",
        31: "Auszahlungen für Baumaßnahmen",
        32: "Auszahlungen für Ausleihungen",
        33: "sonstige Investitionsauszahlungen",
        34: "Summe der investiven Auszahlungen",
        35: "Saldo aus Investitionstätigkeit",
        36: "Finanzmittelüberschuss/-fehlbetrag",
    }
    overall_rows = four_column_rows("financial", overall=True, base=1000)
    overall = four_column_sheet("financial", 2026, overall=True)
    for row_no, values in overall_rows.items():
        overall.row(row_no, financial_labels.get(row_no, f"Finanzzeile {row_no}"), list(values))
    written_overall = overall.page(1)

    partial_rows = six_column_rows(base=1000)
    sheet = six_column_sheet(2026, units=(("Produkt", "11179", "Plan"),))
    for row_no in range(1, 23):
        sheet.row(row_no, financial_labels[row_no], list(partial_rows[row_no]))
    drawn_page1 = sheet.page(2)
    for row_no in range(23, 37):
        sheet.row(row_no, financial_labels[row_no], list(partial_rows[row_no]))
    drawn_page2 = sheet.page(3)

    path = outlined_pdf(
        tmp_path / "supplement_fin.pdf",
        [(written_overall, False), (drawn_page1, True), (drawn_page2, True)],
        jitter=0.02,
        borders=True,
    )

    reading = read_tables(read_pages(path), profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    assert reading.outlined == []
    assert len(reading.tables) == 2
    _, partial = reading.tables
    assert (partial.statement, partial.year, partial.supplement, partial.overall) == (
        "financial",
        2026,
        1,
        False,
    )
    assert partial.pages == [2, 3]
    assert partial.problems == []
    assert check(partial, profile=SCHLESWIG_HOLSTEIN).status == "exact"
    assert [col.part for col in partial.columns] == [
        "previous",
        "change",
        "new",
        "previous",
        "change",
        "new",
    ]
    assert partial.rows[1].amounts[4] == partial_rows[1][0]
    assert partial.rows[36].amounts[6] == partial_rows[36][2]


def test_reading_a_single_drawn_page_learns_only_from_requested_pages(
    tmp_path, four_column_sheet, four_column_rows, outlined_pdf
) -> None:
    overall_rows = four_column_rows("result", overall=True, variant=25, base=1000)
    partial_rows = four_column_rows("result", overall=False, variant=27, base=100)
    written_overall = _labelled_four_column(
        four_column_sheet, overall_rows, overall=True, page_no=1
    )
    drawn_partial = _labelled_four_column(
        four_column_sheet,
        partial_rows,
        overall=False,
        page_no=2,
        units=(("Produkt", "11179", "Gebäude Plan"),),
    )
    path = outlined_pdf(
        tmp_path / "subset.pdf",
        [(written_overall, False), (drawn_partial, True)],
        jitter=0.02,
        borders=True,
    )

    full_pages = list(read_pages(path))
    subset_pages = list(read_pages(path, numbers=[2]))

    assert [p.number for p in subset_pages] == [2]
    [subset_page] = subset_pages
    assert subset_page.decoded
    assert subset_page.alphabet_size < full_pages[1].alphabet_size
    assert subset_page.unknown > 0
    assert any(line.text == "1 2 3 4 5 6 7" for line in subset_page.lines)
    assert any(
        "bisheriger Ansatz mehr weniger neuer Gesamtansatz" in ln.text for ln in subset_page.lines
    )


def test_outlined_pdf_learns_unit_glyphs_from_non_table_written_page_and_notes_unlearnable(
    tmp_path, four_column_sheet, four_column_rows, outlined_pdf
) -> None:
    """End-to-end PDF: learn missing shapes from a written report page, note unlearnable ones."""
    # Page 1 is a non-table written page carrying 'Wohnungslose' (teaches 'W') and
    # 'Asylunterkünfte' (teaches 'y'); neither 'W' nor 'y' appears in RESULT_LABELS.
    report_page = Page(
        number=1,
        lines=[
            Line(
                [
                    Word("Vorbericht", 40.0, 90.0, 740.0, 748.0),
                    Word("Wohnungslose", 100.0, 160.0, 740.0, 748.0),
                    Word("Asylunterkünfte", 170.0, 240.0, 740.0, 748.0),
                ]
            )
        ],
    )
    overall_rows = four_column_rows("result", overall=True, variant=25, base=1000)
    partial_a_rows = four_column_rows("result", overall=False, variant=27, base=100)
    partial_b_rows = four_column_rows("result", overall=False, variant=27, base=200)
    written_overall = _labelled_four_column(
        four_column_sheet, overall_rows, overall=True, page_no=2
    )
    drawn_a = _labelled_four_column(
        four_column_sheet,
        partial_a_rows,
        overall=False,
        page_no=3,
        units=(("Produkt", "11181", "Asylunterkünfte Wohnungslose"),),
    )
    # Page 4 uses 'W' (learned via 'Wohnungslose') and 'Q' (unknown_marker, absent from text layer).
    drawn_b = _labelled_four_column(
        four_column_sheet,
        partial_b_rows,
        overall=False,
        page_no=4,
        units=(("Produkt", "53300", "Wasser Qrdnung"),),
    )
    path = outlined_pdf(
        tmp_path / "text_layer_learning.pdf",
        [(report_page, False), (written_overall, False), (drawn_a, True), (drawn_b, True)],
        jitter=0.02,
        borders=True,
        unknown_marker="Q",
    )

    reading = read_tables(read_pages(path), profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    assert reading.outlined == []
    assert len(reading.tables) == 3
    _, table_a, table_b = reading.tables
    assert table_a.unit.name == "Asylunterkünfte Wohnungslose"
    assert table_a.problems == []
    assert table_a.notes == []
    assert check(table_a, profile=SCHLESWIG_HOLSTEIN).status == "exact"

    assert table_b.unit.name == "Wasser \ufffdrdnung"
    assert table_b.problems == []
    assert table_b.notes == ["page 4: unknown shape in unit (Wasser \ufffdrdnung)"]
    assert check(table_b, profile=SCHLESWIG_HOLSTEIN).status == "exact"
