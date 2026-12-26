"""Unit tests for the older 2020 and 2022 budget plan layouts."""

from __future__ import annotations

import pytest

from budget_pdf.plans import read_tables, units
from budget_pdf.text import Line, Page, Word
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.reading import OVERALL_UNIT, Unit
from malenter.statement_checks import check

pytestmark = pytest.mark.unit


def _cent_result_rows(overall: bool = False) -> dict[int, list[int]]:
    """Return 5-column cent amounts with negative expenses whose totals hold."""
    if overall:
        rows: dict[int, list[int]] = {
            1: [100_000, 110_000, 120_000, 130_000, 140_000],
            2: [50_000, 55_000, 60_000, 65_000, 70_000],
            3: [0] * 5,
            4: [10_000] * 5,
            5: [5_000] * 5,
            6: [2_000] * 5,
            7: [3_000] * 5,
            8: [0] * 5,
            9: [0] * 5,
            11: [-80_000, -85_000, -90_000, -95_000, -100_000],
            12: [-10_000] * 5,
            13: [-25_000] * 5,
            14: [-15_000] * 5,
            15: [-30_000] * 5,
            16: [-20_000] * 5,
            19: [5_000] * 5,
            20: [-12_000] * 5,
        }
        rows[10] = [sum(rows[n][c] for n in range(1, 10)) for c in range(5)]
        rows[17] = [sum(rows[n][c] for n in range(11, 17)) for c in range(5)]
        rows[18] = [rows[10][c] + rows[17][c] for c in range(5)]
        rows[21] = [rows[19][c] + rows[20][c] for c in range(5)]
        rows[22] = [rows[18][c] + rows[21][c] for c in range(5)]
        return dict(sorted(rows.items()))

    rows = {
        1: [0] * 5,
        2: [4_110_000] * 5,
        3: [0] * 5,
        4: [40_000, 20_000, 10_000, 10_000, 10_000],
        5: [0] * 5,
        6: [470_000, 50_000, 51_500, 53_000, 55_000],
        7: [0, 5_167_000, 3_200_000, 3_200_000, 3_200_000],
        8: [0] * 5,
        9: [0] * 5,
        11: [-55_760_000, -74_670_000, -82_270_000, -83_500_000, -84_840_000],
        12: [-18_330_000, -3_300_000, -3_360_000, -3_400_000, -3_460_000],
        13: [-11_850_000, -14_908_000, -15_181_500, -15_353_000, -15_635_000],
        14: [0, -6_670_000, -6_670_000, -6_670_000, -6_670_000],
        15: [-2_670_000, -3_370_000, -3_430_000, -3_470_000, -3_530_000],
        16: [-34_870_000, -55_390_000, -54_320_000, -55_050_000, -56_010_000],
        17: [0] * 5,
        20: [0] * 5,
        21: [-500_000] * 5,
        24: [3_720_000, 3_220_000, 0, 0, 0],
        25: [-3_340_000, -1_540_000, 0, 0, 0],
    }
    rows[10] = [sum(rows[n][c] for n in range(1, 10)) for c in range(5)]
    rows[18] = [sum(rows[n][c] for n in range(11, 17)) for c in range(5)]
    rows[19] = [rows[10][c] + rows[18][c] for c in range(5)]
    rows[22] = [rows[20][c] + rows[21][c] for c in range(5)]
    rows[23] = [rows[19][c] + rows[22][c] for c in range(5)]
    rows[26] = [rows[23][c] + rows[24][c] + rows[25][c] for c in range(5)]
    return dict(sorted(rows.items()))


def _cent_financial_rows() -> dict[int, list[int | None]]:
    """Return 6-column (5, 6, VE=7, 8, 9, 10) cent financial rows with negative outflows."""
    rows: dict[int, list[int | None]] = {}
    for n in range(1, 9):
        rows[n] = [100_000 if n == 2 else 0, 100_000 if n == 2 else 0, None, 0, 0, 0]
    rows[9] = [100_000, 100_000, None, 0, 0, 0]
    for n in range(10, 16):
        v = -50_000 if n == 10 else 0
        rows[n] = [v, v, None, v, v, v]
    rows[16] = [-50_000, -50_000, None, -50_000, -50_000, -50_000]
    rows[17] = [50_000, 50_000, None, -50_000, -50_000, -50_000]
    for n in range(18, 26):
        rows[n] = [0, 0, None, 0, 0, 0]
    rows[26] = [0, 0, None, 0, 0, 0]
    for n in range(27, 34):
        if n == 31:
            rows[n] = [-100_000, -200_000, -300_000, -50_000, 0, 0]
        else:
            rows[n] = [0, 0, None, 0, 0, 0]
    rows[34] = [-100_000, -200_000, -300_000, -50_000, 0, 0]
    rows[35] = [-100_000, -200_000, -300_000, -50_000, 0, 0]
    rows[36] = [-50_000, -150_000, -300_000, -100_000, -50_000, -50_000]
    # Financing rows with empty 38, 39, 41, 42 and row 44
    rows[37] = [200_000, 250_000, None, 100_000, 0, 0]
    rows[38] = [None] * 6
    rows[39] = [None] * 6
    rows[40] = [-40_000, -50_000, None, -20_000, -10_000, -10_000]
    rows[41] = [None] * 6
    rows[42] = [None] * 6
    rows[43] = [160_000, 200_000, 0, 80_000, -10_000, -10_000]
    rows[44] = [110_000, 50_000, -300_000, -20_000, -60_000, -60_000]
    return rows


def test_2020_partial_result_plan_reads_cents_units_and_normalizes_negative_expenses(
    cent_plan_sheet,
) -> None:
    rows = _cent_result_rows(overall=False)
    plan = cent_plan_sheet(
        "result",
        2020,
        units=(
            "1 Sachbereich Hauptamt",
            "5.1. Räumliche Planung und Entwicklung",
            "5.1.1. Räumliche Planungs- und Entwicklungsmaßnahmen",
        ),
    )
    for n, vals in rows.items():
        if n == 5:
            plan.row(
                n, "Privatrechtliche Leistungsentgelte", list(vals), groups=("441", "442", "444")
            )
        elif n == 13:
            plan.row(
                n,
                "Dienstleistungen",
                list(vals),
                groups=("52",),
                above_label="Aufwendungen für Sach- und",
            )
        elif n == 11:
            plan.row(n, "Personalaufwendungen", list(vals), groups=("50",))
            plan.item("5011000", "Beamtenbezüge", list(vals), wrap_line="und Zulagen")
        else:
            op = "=" if n in {10, 18, 19, 22, 23, 26} else ("-" if n in {21, 25} else "+")
            plan.row(n, f"Zeile {n}", list(vals), operator=op)
    # Add a Nachrichtlich footer block that must be ignored.
    plan.line(plan.words(66.0, "Nachrichtlich: Nettoabschreibungsaufwand", 0), gap=20.0)
    plan.line(plan.words(110.0, "= Nettoabschreibungsaufwand", 0) + plan.amounts([-100] * 5, 0))

    reading = read_tables([plan.page(97)], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.overall, table.cents) == (
        "result",
        2020,
        False,
        True,
    )
    assert table.parents == [
        Unit("Sachbereich", "1", None, "Hauptamt"),
        Unit("Produktbereich", "51", "5.1", "Räumliche Planung und Entwicklung"),
    ]
    assert table.unit == Unit(
        "Produktgruppe",
        "511",
        "5.1.1",
        "Räumliche Planungs- und Entwicklungsmaßnahmen",
    )
    assert [(c.number, c.kind, c.year) for c in table.columns] == [
        (5, "plan", 2019),
        (6, "plan", 2020),
        (7, "plan", 2021),
        (8, "plan", 2022),
        (9, "plan", 2023),
    ]
    assert table.rows[5].groups == ["441", "442", "444"]
    assert table.rows[13].label == "Aufwendungen für Sach- und Dienstleistungen"
    # Expenses and their items are normalized to positive per SH model form rules.
    assert table.rows[11].amounts[6] == 74_670_000
    assert table.rows[18].amounts[6] == 158_308_000
    assert table.rows[19].amounts[6] == -148_961_000
    assert table.rows[21].amounts[6] == 500_000
    assert table.rows[25].amounts[6] == 1_540_000
    [item] = table.rows[11].items
    assert item.number == "5011000"
    assert item.label == "Beamtenbezüge und Zulagen"
    assert item.amounts[6] == 74_670_000
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_2020_partial_financial_plan_reads_across_pages_with_financing_and_ve(
    cent_plan_sheet,
) -> None:
    rows = _cent_financial_rows()
    p1_sheet = cent_plan_sheet("financial", 2020, section="laufende Verwaltungstätigkeit")
    for n in range(1, 18):
        p1_sheet.row(n, f"Zeile {n}", rows[n], operator="=" if n in {9, 16, 17} else "+")
    p2_sheet = cent_plan_sheet("financial", 2020, section="Investitionstätigkeit")
    for n in range(18, 37):
        p2_sheet.row(n, f"Zeile {n}", rows[n], operator="=" if n in {26, 34, 35, 36} else "+")
    p3_sheet = cent_plan_sheet("financial", 2020)
    for n in range(37, 45):
        op = "=" if n in {43, 44} else ("-" if n in {40, 41, 42} else "+")
        p3_sheet.row(n, f"Zeile {n}", rows[n], operator=op)

    reading = read_tables(
        [p1_sheet.page(102), p2_sheet.page(103), p3_sheet.page(104)], profile=SCHLESWIG_HOLSTEIN
    )

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.pages, table.cents) == (
        "financial",
        2020,
        [102, 103, 104],
        True,
    )
    assert [(c.number, c.kind, c.year) for c in table.columns] == [
        (5, "plan", 2019),
        (6, "plan", 2020),
        (7, "commitment", None),
        (8, "plan", 2021),
        (9, "plan", 2022),
        (10, "plan", 2023),
    ]
    assert table.rows[31].amounts[7] == 300_000
    assert table.rows[35].amounts[7] == -300_000
    assert table.rows[40].amounts[6] == 50_000
    assert table.rows[44].amounts[6] == 50_000
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_2020_overall_result_plan_is_read_and_divider_page_is_passed_over(
    cent_plan_sheet,
) -> None:
    rows = _cent_result_rows(overall=True)
    plan = cent_plan_sheet("result", 2020, overall=True)
    for n, vals in rows.items():
        op = "=" if n in {10, 17, 18, 21, 22} else ("-" if n == 20 else "+")
        plan.row(n, f"Zeile {n}", list(vals), operator=op)
    divider = Page(
        number=1,
        lines=[Line(plan.words(100.0, "Ergebnisplan", 700.0)), Line(plan.words(280.0, "80", 20.0))],
    )

    reading = read_tables([divider, plan.page(92)], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.overall, table.cents) == ("result", 2020, True, True)
    assert table.unit == OVERALL_UNIT
    assert table.parents == []
    assert table.rows[10].amounts[6] == 185_000
    assert table.rows[17].amounts[6] == 185_000
    assert table.rows[18].amounts[6] == 0
    assert table.rows[22].amounts[6] == -7_000
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_2022_partial_result_plan_places_unnumbered_totals_and_handles_empty_rows(
    pivot_plan_sheet,
) -> None:
    plan = pivot_plan_sheet(
        "result",
        2022,
        units=(
            "1 Sachbereich Hauptamt",
            "2.1.-2.4. Schulträgeraufgaben",
            "2.1.1 Grundschulen",
        ),
    )
    # Mix empty rows (all None), active rows, negative expenses, and unnumbered totals.
    plan.row(1, "Steuern u. ähnliche Abgaben", [None] * 6, group="40")
    plan.row(2, "Zuwendungen u. allgemeine Umlagen", [21_000, 21_000, 21_000, 0, 0, 0], group="41")
    plan.row(3, "Sonstige Transfererträge", [None] * 6, group="42")
    plan.row(4, "Öffentlich-rechtliche Leistungsentgelte", [10_000] * 6, group="43")
    plan.row(5, "privatrechtliche Leistungsentgelte", [0] * 6, group="446")
    plan.row(6, "Kostenerstattungen", [0] * 6, group="448")
    plan.row(7, "Sonstige ordentliche Erträge", [5_000] * 6, group="45")
    plan.row(8, "aktivierte Eigenleistungen", [None] * 6, group="471")
    plan.row(9, "Bestandsveränderungen", [None] * 6, group="472")
    plan.row(None, "= Erträge", [36_000, 36_000, 36_000, 15_000, 15_000, 15_000])
    plan.row(11, "Personalaufwendungen", [-20_000] * 6, group="50")
    plan.row(12, "Versorgungsaufwendungen", [-5_000] * 6, group="51")
    plan.row(13, "Dienstleistungen", [-10_000] * 6, group="52")
    plan.row(14, "Bilanzielle Abschreibungen", [0] * 6, group="57")
    plan.row(15, "Transferaufwendungen", [None] * 6, group="53")
    plan.row(16, "sonstige Aufwendungen", [-5_000] * 6, group="54")
    plan.row(17, "davon Verfügungsmittel", [None] * 6)
    plan.row(None, "= Aufwendungen", [-40_000] * 6)
    plan.row(
        None,
        "= Ergebnis der laufenden Verwaltungstätigkeit",
        [-4_000, -4_000, -4_000, -25_000, -25_000, -25_000],
    )
    plan.row(20, "Finanzerträge", [None] * 6, group="46")
    plan.row(21, "Zinsen und sonstige Finanzaufwendungen", [None] * 6, group="55")
    plan.row(None, "= Finanzergebnis", [0] * 6)
    plan.row(
        None,
        "= Ergebnis vor Berücksichtigung der internen",
        [-4_000, -4_000, -4_000, -25_000, -25_000, -25_000],
        wrap_after="Leistungsbeziehungen",
    )
    plan.row(
        24, "Erträge aus internen Leistungsbeziehungen", [0, 2_000, 2_000, 0, 0, 0], group="48"
    )
    plan.row(
        25,
        "Aufwendungen aus internen Leistungsbeziehungen",
        [0, -1_000, -1_000, 0, 0, 0],
        group="58",
    )
    plan.row(None, "= Ergebnis", [-4_000, -3_000, -3_000, -25_000, -25_000, -25_000])
    # Nachrichtlich box with its own 1..9 line must stop reading cleanly.
    plan.line(plan.words(110.0, "Nachrichtlich: Nettoabschreibungsaufwand", 0), gap=20.0)
    plan.line([plan.word(117.5 + 30 * i, str(i + 1), 0) for i in range(9)])
    plan.line(plan.words(110.0, "= Nettoabschreibungsaufwand", 0) + plan.amounts([0] * 6, 0))

    reading = read_tables([plan.page(102)], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.overall, table.cents) == (
        "result",
        2022,
        False,
        False,
    )
    assert table.parents == [
        Unit("Sachbereich", "1", None, "Hauptamt"),
        Unit("Produktbereich", "21-24", "2.1-2.4", "Schulträgeraufgaben"),
    ]
    assert table.unit == Unit("Produktgruppe", "211", "2.1.1", "Grundschulen")
    assert [(c.number, c.kind, c.year) for c in table.columns] == [
        (4, "result", 2020),
        (5, "plan", 2021),
        (6, "plan", 2022),
        (7, "plan", 2023),
        (8, "plan", 2024),
        (9, "plan", 2025),
    ]
    assert set(table.rows) == set(range(1, 27))
    assert table.rows[18].amounts[6] == 40_000
    assert table.rows[25].amounts[6] == 1_000
    assert table.rows[23].label == "Ergebnis vor Berücksichtigung der internen Leistungsbeziehungen"
    assert len(table.notes) == 6
    assert all("placed by label" in note for note in table.notes)
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_2022_partial_row_missing_single_column_is_still_incomplete(pivot_plan_sheet) -> None:
    plan = pivot_plan_sheet("result", 2022, units=("1 Sachbereich Hauptamt",))
    plan.row(1, "Steuern", [100, None, 100, 100, 100, 100], group="40")
    for n in range(2, 10):
        plan.row(n, f"Zeile {n}", [None] * 6)
    plan.row(None, "= Erträge", [100] * 6)

    [table] = read_tables([plan.page(99)], profile=SCHLESWIG_HOLSTEIN).tables

    assert "row 1: no amount in column [5]" in table.problems
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_2022_partial_financial_plan_inserts_unnumbered_commitment_column(
    pivot_plan_sheet,
) -> None:
    p1 = pivot_plan_sheet(
        "financial",
        2022,
        section="laufende Verwaltungstätigkeit",
        units=("5 Budget Gemeindeorgane",),
    )
    p1.row(1, "Steuern", [None] * 7, group="60")
    p1.row(2, "Zuwendungen", [500, 600, 700, None, 800, 800, 800], group="61")
    for n in range(3, 9):
        p1.row(n, f"Zeile {n}", [None] * 7)
    p1.row(
        None,
        "= Einzahlungen aus lfd. Verwaltungstätigkeit",
        [500, 600, 700, None, 800, 800, 800],
    )
    p1.row(10, "Personalauszahlungen", [-200, -300, -400, None, -400, -400, -400], group="70")
    for n in range(11, 16):
        p1.row(n, f"Zeile {n}", [None] * 7)
    p1.row(
        None,
        "= Auszahlungen aus lfd. Verwaltungstätigkeit",
        [-200, -300, -400, None, -400, -400, -400],
    )
    p1.row(
        None,
        "= Saldo aus laufender Verwaltungstätigkeit",
        [300, 300, 300, None, 400, 400, 400],
    )

    p2 = pivot_plan_sheet(
        "financial",
        2022,
        section="Investitionstätigkeit",
        units=("5 Budget Gemeindeorgane",),
    )
    for n in range(18, 26):
        p2.row(n, f"Zeile {n}", [0] * 7 if n == 18 else [None] * 7)
    p2.row(None, "= Summe der investiven Einzahlungen", [0] * 7)
    for n in range(27, 34):
        if n == 31:
            p2.row(n, "Baumaßnahmen", [-100, -100, -200, -500, -100, 0, 0], group="785")
        else:
            p2.row(n, f"Zeile {n}", [None] * 7)
    p2.row(None, "= Summe der investiven Auszahlungen", [-100, -100, -200, -500, -100, 0, 0])
    p2.row(None, "= Saldo aus Investitionstätigkeit", [-100, -100, -200, -500, -100, 0, 0])
    p2.row(
        None,
        "= Finanzmittelüberschuss / -fehlbetrag",
        [200, 200, 100, -500, 300, 400, 400],
    )

    reading = read_tables([p1.page(100), p2.page(101)], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.pages) == ("financial", 2022, [100, 101])
    assert table.unit == Unit("Budget", "5", None, "Gemeindeorgane")
    assert table.parents == []
    assert [(c.number, c.kind, c.year) for c in table.columns] == [
        (4, "result", 2020),
        (5, "plan", 2021),
        (6, "plan", 2022),
        (7, "commitment", None),
        (8, "plan", 2023),
        (9, "plan", 2024),
        (10, "plan", 2025),
    ]
    assert table.rows[31].amounts[7] == 500
    assert table.rows[36].amounts[7] == -500
    assert table.rows[36].amounts[6] == 100
    assert len(table.notes) == 7
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_2022_dated_overall_plans_are_read_when_document_has_bare_partial_plans(
    sheet, pivot_plan_sheet
) -> None:
    # Build a dated overall Ergebnisplan 2022 (Muster 1, rows 1..22) plus a blank overflow page
    # and a dated overall Finanzplan 2022 with split `1 2 3` / `4..9` and subrows 35a..35c.
    ov_res = sheet("result", 2022, units=())
    ov_res.row(1, "Steuern", [1000, 1100, 1200, 1300, 1400, 1500], ("40",))
    for n in range(2, 10):
        ov_res.row(n, f"Zeile {n}", [0] * 6)
    ov_res.row(10, "Erträge", [1000, 1100, 1200, 1300, 1400, 1500])
    ov_res.row(11, "Personalaufwendungen", [600] * 6, ("50",))
    for n in range(12, 17):
        ov_res.row(n, f"Zeile {n}", [0] * 6)
    ov_res.row(17, "Aufwendungen", [600] * 6)
    ov_res.row(18, "Ergebnis lfd.", [400, 500, 600, 700, 800, 900])
    ov_res.row(19, "Finanzerträge", [10] * 6)
    ov_res.row(20, "Zinsen", [60] * 6)
    ov_res.row(21, "Finanzergebnis", [-50] * 6)
    ov_res.row(22, "Jahresergebnis", [350, 450, 550, 650, 750, 850])
    ov_res_page = ov_res.page(91)
    ov_res_page.lines[0].words[0].text = "Ergebnisplan"

    blank_overflow = Page(number=92, lines=[ov_res_page.lines[0]])

    # Also include a bare-title partial plan in the same document.
    part = pivot_plan_sheet("result", 2022, units=("1 Sachbereich Hauptamt",))
    part.row(1, "Steuern", [100] * 6, group="40")
    for n in range(2, 10):
        part.row(n, f"Zeile {n}", [None] * 6)
    part.row(None, "= Erträge", [100] * 6)
    part.row(11, "Personal", [-40] * 6, group="50")
    for n in range(12, 18):
        part.row(n, f"Zeile {n}", [None] * 6)
    part.row(None, "= Aufwendungen", [-40] * 6)
    part.row(None, "= Ergebnis der laufenden Verwaltungstätigkeit", [60] * 6)
    part.row(20, "Finanzerträge", [None] * 6, group="46")
    part.row(21, "Zinsen", [None] * 6, group="55")
    part.row(None, "= Finanzergebnis", [0] * 6)
    part.row(None, "= Ergebnis vor Berücksichtigung der internen Leistungsbeziehungen", [60] * 6)
    part.row(24, "Erträge intern", [None] * 6, group="48")
    part.row(25, "Aufwendungen intern", [None] * 6, group="58")
    part.row(None, "= Ergebnis", [60] * 6)

    reading = read_tables([ov_res_page, blank_overflow, part.page(99)], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    assert len(reading.tables) == 2
    ov_table, part_table = reading.tables
    assert (ov_table.statement, ov_table.year, ov_table.overall, ov_table.unit) == (
        "result",
        2022,
        True,
        OVERALL_UNIT,
    )
    assert ov_table.rows[10].amounts[6] == 1200
    assert ov_table.rows[22].amounts[6] == 550
    assert check(ov_table, profile=SCHLESWIG_HOLSTEIN).status == "exact"
    assert (part_table.overall, check(part_table, profile=SCHLESWIG_HOLSTEIN).status) == (
        False,
        "exact",
    )


def test_2020_overall_financial_keeps_positive_commitment_column_and_single_digit_group(
    cent_plan_sheet,
) -> None:
    """Single-digit account class in col 1 is kept as a group, and a positive VE column is not inverted."""
    rows = _cent_financial_rows()
    # In the 2020 overall Finanzplan, col 7 (VE) prints outflows positive alongside a positive row 35.
    rows[31][2] = 300_000
    rows[34][2] = 300_000
    rows[35][2] = 300_000
    rows[36][2] = 300_000
    rows[44][2] = 300_000
    rows[45] = [10_000, 10_000, None, 10_000, 10_000, 10_000]
    rows[46] = [0, 0, None, 0, 0, 0]
    rows[47] = [0, 0, None, 0, 0, 0]
    rows[48] = [
        rows[44][i] + 10_000 if i != 2 else 300_000  # type: ignore[operator]
        for i in range(6)
    ]

    plan = cent_plan_sheet("financial", 2020, overall=True)
    for n in range(1, 49):
        if n not in rows:
            continue
        groups = ("7",) if n == 26 else ()
        op = "=" if n in {9, 16, 17, 26, 34, 35, 36, 43, 44, 48} else "+"
        plan.row(n, f"Zeile {n}", list(rows[n]), groups=groups, operator=op)

    [table] = read_tables([plan.page(93)], profile=SCHLESWIG_HOLSTEIN).tables
    assert table.rows[26].groups == ["7"]
    # Positive VE values stay positive instead of being inverted to negative.
    assert table.rows[31].amounts[7] == 300_000
    assert table.rows[34].amounts[7] == 300_000
    # Regular outflow columns are still normalized to positive.
    assert table.rows[31].amounts[6] == 200_000
    # And the sign inconsistency on row 35 col 7 (printed +3000.00 vs 0 - 3000.00 = -3000.00) is reported.
    verdict = check(table, profile=SCHLESWIG_HOLSTEIN)
    assert verdict.status == "failed"
    assert [(f.row, f.column, f.printed, f.computed) for f in verdict.findings] == [
        (35, 7, 300_000, -300_000)
    ]


def test_2022_vertically_centered_amounts_above_row_5_and_blank_zero_subtotal(
    pivot_plan_sheet,
) -> None:
    """Amounts vertically centered on a wrapped group line attach to row 5; blank zero subtotals check."""
    plan = pivot_plan_sheet("financial", 2022, section="laufende Verwaltungstätigkeit")
    for n in range(1, 5):
        plan.row(n, f"Zeile {n}", [None] * 7)
    # Row 5: wrapped group `642,` carries vertically centered amounts closely above row 5.
    plan.line(
        [plan.word(112.6, "642,", 0), *plan.amounts([100, 100, 100, None, 100, 100, 100], 0)],
        gap=12.0,
    )
    plan.line(
        [
            plan.word(84.2, "5", 0),
            plan.word(112.6, "646", 0),
            *plan.words(135.0, "privatrechtliche Leistungsentgelte", 0),
        ],
        gap=8.0,
    )
    for n in range(6, 9):
        plan.row(n, f"Zeile {n}", [None] * 7)
    plan.row(
        None,
        "= Einzahlungen aus lfd. Verwaltungstätigkeit",
        [100, 100, 100, None, 100, 100, 100],
    )
    for n in range(10, 16):
        plan.row(n, f"Zeile {n}", [None] * 7)
    # All-blank zero subtotal row (`= Auszahlungen ...`) counts as zero when every term is blank.
    plan.row(None, "= Auszahlungen aus lfd. Verwaltungstätigkeit", [None] * 7)
    plan.row(
        None,
        "= Saldo aus laufender Verwaltungstätigkeit",
        [100, 100, 100, None, 100, 100, 100],
    )
    p2 = pivot_plan_sheet("financial", 2022, section="Investitionstätigkeit")
    for n in range(18, 26):
        p2.row(n, f"Zeile {n}", [None] * 7)
    p2.row(None, "= Summe der investiven Einzahlungen", [None] * 7)
    for n in range(27, 34):
        p2.row(n, f"Zeile {n}", [None] * 7)
    p2.row(None, "= Summe der investiven Auszahlungen", [None] * 7)
    p2.row(None, "= Saldo aus Investitionstätigkeit", [None] * 7)
    p2.row(
        None,
        "= Finanzmittelüberschuss / -fehlbetrag",
        [100, 100, 100, None, 100, 100, 100],
    )

    [table] = read_tables([plan.page(100), p2.page(101)], profile=SCHLESWIG_HOLSTEIN).tables
    assert table.rows[5].groups == ["642", "646"]
    assert table.rows[5].amounts[6] == 100
    assert table.rows[16].amounts == {}
    assert table.rows[26].amounts == {}
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"

    # If a component row is non-zero while the subtotal is left blank, the check must still fail.
    for cno in (4, 5, 6, 8, 9, 10):
        table.rows[10].amounts[cno] = 50
    verdict = check(table, profile=SCHLESWIG_HOLSTEIN)
    assert verdict.status == "failed"
    assert any(
        f.row == 16 and f.column == 6 and f.printed == 0 and f.computed == 50
        for f in verdict.findings
    )


def test_bare_plan_wrapped_group_line_with_amounts_attaches_to_row_below_blank_row(
    pivot_plan_sheet,
) -> None:
    """A wrapped account-group line carrying amounts belongs to the row below, not a blank row above."""
    plan = pivot_plan_sheet("financial", 2022, section="laufende Verwaltungstätigkeit")
    for n in range(1, 5):
        plan.row(n, f"Zeile {n}", [None] * 7, group="63" if n == 4 else None)
    # Tight vertical spacing right below blank row 4: wrapped groups `641,` and `642,`
    # with vertically centred amounts, followed by row 5 and `646` (as in plan 2022).
    plan.line([plan.word(112.6, "641,", 0)], gap=9.0)
    plan.line(
        [
            plan.word(112.6, "642,", 0),
            *plan.amounts([0, 1_198_650, 1_112_700, None, 782_000, 802_300, 785_600], 0),
        ],
        gap=9.0,
    )
    plan.line(
        [
            plan.word(84.2, "5", 0),
            *plan.words(135.0, "privatrechtliche Leistungsentgelte", 0),
        ],
        gap=4.0,
    )
    plan.line([plan.word(112.6, "646", 0)], gap=3.0)
    plan.row(6, "Kostenerstattungen", [0, 2_300, 2_300, None, 2_300, 2_300, 2_300])
    for n in range(7, 9):
        plan.row(n, f"Zeile {n}", [None] * 7)
    plan.row(
        None,
        "= Einzahlungen aus lfd. Verwaltungstätigkeit",
        [0, 1_200_950, 1_115_000, None, 784_300, 804_600, 787_900],
    )
    for n in range(10, 16):
        plan.row(n, f"Zeile {n}", [None] * 7)
    plan.row(None, "= Auszahlungen aus lfd. Verwaltungstätigkeit", [None] * 7)
    plan.row(
        None,
        "= Saldo aus laufender Verwaltungstätigkeit",
        [0, 1_200_950, 1_115_000, None, 784_300, 804_600, 787_900],
    )
    p2 = pivot_plan_sheet("financial", 2022, section="Investitionstätigkeit")
    for n in range(18, 26):
        p2.row(n, f"Zeile {n}", [None] * 7)
    p2.row(None, "= Summe der investiven Einzahlungen", [None] * 7)
    for n in range(27, 34):
        p2.row(n, f"Zeile {n}", [None] * 7)
    p2.row(None, "= Summe der investiven Auszahlungen", [None] * 7)
    p2.row(None, "= Saldo aus Investitionstätigkeit", [None] * 7)
    p2.row(
        None,
        "= Finanzmittelüberschuss / -fehlbetrag",
        [0, 1_200_950, 1_115_000, None, 784_300, 804_600, 787_900],
    )

    [table] = read_tables([plan.page(246), p2.page(247)], profile=SCHLESWIG_HOLSTEIN).tables
    assert table.rows[4].amounts == {}
    assert table.rows[4].groups == ["63"]
    assert table.rows[5].groups == ["641", "642", "646"]
    assert table.rows[5].amounts == {
        4: 0,
        5: 1_198_650,
        6: 1_112_700,
        8: 782_000,
        9: 802_300,
        10: 785_600,
    }
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_2022_overall_financial_split_column_numbers_and_subrows_35a_to_35c(
    sheet, pivot_plan_sheet
) -> None:
    """Split `1 2 3` / `4..10` column header and `35a`-`35c` subrows feed row 36 on Finanzplan 2022."""
    ov = sheet("financial", 2022, units=())
    # Minimal complete overall financial rows 1..48 + 35a/35b/35c.
    for n in range(1, 36):
        vals = [100] * 7 if n in (1, 9, 17) else [0] * 7
        ov.row(n, f"Zeile {n}", vals)
    ov.line([ov.word(47.0, "35a", 0), ov.word(70.0, "Einzahlungen", 0), *ov.amounts([40] * 7, 0)])
    ov.line([ov.word(47.0, "35b", 0), ov.word(70.0, "Auszahlungen", 0), *ov.amounts([10] * 7, 0)])
    ov.line([ov.word(47.0, "35c", 0), ov.word(70.0, "Saldo", 0), *ov.amounts([30] * 7, 0)])
    # Row 36 = row 17 (100) + row 35 (0) + 35c (30) = 130.
    ov.row(36, "Finanzmittelüberschuss", [130] * 7)
    for n in range(37, 44):
        ov.row(n, f"Zeile {n}", [0] * 7)
    ov.row(44, "Änderung Finanzmittelbestand", [130] * 7)
    ov.row(45, "Anfangsbestand", [20] * 7)
    ov.row(46, "Schlussbestand", [0] * 7)
    ov.row(47, "Liquide Mittel", [0] * 7)
    ov.row(48, "Endbestand", [150] * 7)

    ov_page = ov.page(93)
    # Change title to overall `Finanzplan 2022` and split the column-number line into `1 2 3` and `4..10`.
    ov_page.lines[0].words[0].text = "Finanzplan"
    col_idx = next(i for i, ln in enumerate(ov_page.lines) if ln.text.startswith("1 2 3 4"))
    col_line = ov_page.lines[col_idx]
    left_nums = [w for w in col_line.words if w.text in ("1", "2", "3")]
    right_nums = [w for w in col_line.words if w.text not in ("1", "2", "3")]
    for w in right_nums:
        w.y0 -= 8.0
        w.y1 -= 8.0
    ov_page.lines[col_idx : col_idx + 1] = [Line(left_nums), Line(right_nums)]

    # Needs a bare-title partial plan in the same document so dated overall plans are emitted.
    part = pivot_plan_sheet("result", 2022, units=("1 Sachbereich Hauptamt",))
    for n in range(1, 10):
        part.row(n, f"Zeile {n}", [None] * 6)
    part.row(None, "= Erträge", [None] * 6)

    reading = read_tables([ov_page, part.page(99)], profile=SCHLESWIG_HOLSTEIN)
    assert reading.skipped == []
    ov_table = reading.tables[0]
    assert (ov_table.statement, ov_table.year, ov_table.overall) == ("financial", 2022, True)
    assert set(ov_table.subrows) == {"35a", "35b", "35c"}
    assert check(ov_table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_duplicate_bare_result_table_is_flagged_as_problem(pivot_plan_sheet) -> None:
    """Two bare-title summary result tables for the same unit flag the repeat as incomplete."""
    units_a = (
        "1 Sachbereich Hauptamt",
        "1.1 Innere Verwaltung",
        "1.1.1 Verwaltungssteuerung und -service",
    )
    units_b = (
        "1 Sachbereich Hauptamt",
        "1.2 Sicherheit und Ordnung",
        "1.2.2 Ordnungsangelegenheiten",
    )

    def _result_page(page_no: int, units_hdr: tuple[str, ...], amount: int) -> Page:
        sheet = pivot_plan_sheet("result", 2022, units=units_hdr)
        sheet.row(1, "Steuern", [amount] * 6, group="40")
        for n in range(2, 10):
            sheet.row(n, f"Zeile {n}", [None] * 6)
        sheet.row(None, "= Erträge", [amount] * 6)
        for n in range(11, 18):
            sheet.row(n, f"Zeile {n}", [None] * 6)
        sheet.row(None, "= Aufwendungen", [None] * 6)
        sheet.row(None, "= Ergebnis der laufenden Verwaltungstätigkeit", [amount] * 6)
        sheet.row(20, "Finanzerträge", [None] * 6, group="46")
        sheet.row(21, "Zinsen", [None] * 6, group="55")
        sheet.row(None, "= Finanzergebnis", [None] * 6)
        sheet.row(
            None,
            "= Ergebnis vor Berücksichtigung der internen Leistungsbeziehungen",
            [amount] * 6,
        )
        sheet.row(24, "Erträge intern", [None] * 6, group="48")
        sheet.row(25, "Aufwendungen intern", [None] * 6, group="58")
        sheet.row(None, "= Ergebnis", [amount] * 6)
        return sheet.page(page_no)

    fin_p1 = pivot_plan_sheet(
        "financial", 2022, section="laufende Verwaltungstätigkeit", units=units_b
    )
    for n in range(1, 9):
        fin_p1.row(n, f"Zeile {n}", [None] * 7)
    fin_p1.row(None, "= Einzahlungen aus lfd. Verwaltungstätigkeit", [None] * 7)
    for n in range(10, 16):
        fin_p1.row(n, f"Zeile {n}", [None] * 7)
    fin_p1.row(None, "= Auszahlungen aus lfd. Verwaltungstätigkeit", [None] * 7)
    fin_p1.row(None, "= Saldo aus laufender Verwaltungstätigkeit", [None] * 7)

    p1 = _result_page(102, units_a, 100)
    p2 = fin_p1.page(103)
    p3 = _result_page(105, units_a, 200)

    reading = read_tables([p1, p2, p3], profile=SCHLESWIG_HOLSTEIN)
    result_tables = [t for t in reading.tables if t.statement == "result"]
    assert len(result_tables) == 2
    first, repeat = result_tables
    assert check(first, profile=SCHLESWIG_HOLSTEIN).status == "exact"
    assert first.problems == []
    assert any("duplicate" in problem and "102" in problem for problem in repeat.problems)
    assert check(repeat, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_parenthesised_filter_lines_are_skipped_in_bare_units() -> None:
    """Standalone parenthesised filter lines like `(Alle)` and `(Mehrere Elemente)` are skipped."""

    def _line(y: float, *texts: str) -> Line:
        x = 100.0
        words = []
        for text in texts:
            words.append(Word(text, x, x + 6.0 * len(text), y, y + 8.0))
            x += 6.0 * len(text) + 4.0
        return Line(words)

    for filter_words in (("(Alle)",), ("(Mehrere", "Elemente)"), ("(All)",)):
        lines = [
            _line(700.0, "1", "Sachbereich", "Hauptamt"),
            _line(690.0, *filter_words),
            _line(670.0, "Ansatz", "des"),
        ]
        assert units(lines, bare=True, profile=SCHLESWIG_HOLSTEIN) == [
            Unit("Sachbereich", "1", None, "Hauptamt")
        ], filter_words


def test_bare_plan_without_haushaltsjahr_heading_is_skipped_not_guessed(
    pivot_plan_sheet,
) -> None:
    """A bare-title plan without a `Haushaltsjahr` column heading is skipped, not guessed."""
    plan = pivot_plan_sheet("result", 2022, units=("1 Sachbereich Hauptamt",))
    plan.row(1, "Steuern", [100] * 6, group="40")
    page = plan.page(99)
    for line in page.lines:
        for word in line.words:
            if word.text == "Haushalts-jahr":
                word.text = "Planung"

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)
    assert reading.tables == []
    assert reading.skipped == [(99, "no plan year")]


def test_product_group_shares_level_and_key_across_standard_and_older_layouts(
    sheet, cent_plan_sheet, pivot_plan_sheet, table_rows
) -> None:
    """The same product group yields the same (level, key) across 2021, 2020 and 2022 layouts."""
    std_page = (
        sheet(
            "result",
            year=2021,
            units=[
                ("Sachbereichs- / Sonderbudget", "1", "Hauptamt"),
                ("Produktgruppe", "111", "Verwaltungssteuerung und -service"),
            ],
        )
        .rows(table_rows("result"))
        .page(101)
    )
    cent_plan = cent_plan_sheet(
        "result",
        2020,
        units=(
            "1 Sachbereich Hauptamt",
            "1.1. Innere Verwaltung",
            "1.1.1. Verwaltungssteuerung und -service",
        ),
    )
    cent_plan.row(1, "Steuern", [0] * 5, groups=("40",))
    pivot_plan = pivot_plan_sheet(
        "result",
        2022,
        units=(
            "1 Sachbereich Hauptamt",
            "1.1 Innere Verwaltung",
            "1.1.1 Verwaltungssteuerung und -service",
        ),
    )
    pivot_plan.row(1, "Steuern", [None] * 6, group="40")

    [std_table] = read_tables([std_page], profile=SCHLESWIG_HOLSTEIN).tables
    [cent_table] = read_tables([cent_plan.page(101)], profile=SCHLESWIG_HOLSTEIN).tables
    [pivot_table] = read_tables([pivot_plan.page(102)], profile=SCHLESWIG_HOLSTEIN).tables

    assert (std_table.unit.level, std_table.unit.key) == ("Produktgruppe", "111")
    assert (cent_table.unit.level, cent_table.unit.key) == (
        std_table.unit.level,
        std_table.unit.key,
    )
    assert (pivot_table.unit.level, pivot_table.unit.key) == (
        std_table.unit.level,
        std_table.unit.key,
    )
    assert cent_table.unit.code == "1.1.1"
    assert pivot_table.unit.code == "1.1.1"
    assert cent_table.parents[-1] == Unit("Produktbereich", "11", "1.1", "Innere Verwaltung")
    assert pivot_table.parents[-1] == Unit("Produktbereich", "11", "1.1", "Innere Verwaltung")


def test_overflow_row_marker_fills_single_gap_and_is_noted(pivot_plan_sheet) -> None:
    """An Excel `####` marker in the row-number column fills a unique 1-row gap and is noted."""
    plan = pivot_plan_sheet(
        "result",
        2022,
        units=(
            "3 Sachbereich Bürgerservice",
            "5.5 Natur- und Landschaftspflege",
            "5.5.3 Friedhofs- und Bestattungswesen",
        ),
    )
    plan.row(1, "Steuern u. ähnliche Abgaben", [None] * 6, group="40")
    plan.row(
        2,
        "Zuwendungen u. allgemeine Umlagen",
        [7_475, 7_400, 7_400, 7_400, 7_400, 7_400],
        group="41",
    )
    for n in range(3, 10):
        plan.row(n, f"Zeile {n}", [None] * 6)
    plan.row(None, "= Erträge", [7_475, 7_400, 7_400, 7_400, 7_400, 7_400])
    plan.row(11, "Personalaufwendungen", [None] * 6, group="50")
    plan.row(12, "Versorgungsaufwendungen", [None] * 6, group="51")
    # Row 13 prints `####` in column 1 (row-number column) and `52` in column 2 (account group).
    plan.line(
        [
            Word("####", 110.8, 124.3, 0, 8),
            Word("52", 137.6, 144.3, 0, 8),
            Word("Dienstleistungen", 154.1, 199.0, 0, 8),
            *plan.amounts([-1_566, -2_500, -2_500, -2_500, -2_500, -2_500], 0),
        ]
    )
    plan.row(14, "Bilanzielle Abschreibungen", [None] * 6, group="57")
    plan.row(15, "Transferaufwendungen", [-3_179, 0, 0, 0, 0, 0], group="53")
    plan.row(16, "sonstige Aufwendungen", [None] * 6, group="54")
    plan.row(17, "davon Verfügungsmittel", [None] * 6)
    plan.row(None, "= Aufwendungen", [-4_746, -2_500, -2_500, -2_500, -2_500, -2_500])
    plan.row(
        None,
        "= Ergebnis der laufenden Verwaltungstätigkeit",
        [2_729, 4_900, 4_900, 4_900, 4_900, 4_900],
    )
    plan.row(20, "Finanzerträge", [None] * 6, group="46")
    plan.row(21, "Zinsen und sonstige Finanzaufwendungen", [None] * 6, group="55")
    plan.row(None, "= Finanzergebnis", [0, 0, 0, 0, 0, 0])
    plan.row(
        None,
        "= Ergebnis vor Berücksichtigung der internen Leistungsbeziehungen",
        [2_729, 4_900, 4_900, 4_900, 4_900, 4_900],
    )
    plan.row(24, "Erträge aus internen Leistungsbeziehungen", [None] * 6, group="48")
    plan.row(
        25,
        "Aufwendungen aus internen Leistungsbeziehungen",
        [0, -10_000, -10_000, -10_000, -10_000, -10_000],
        group="58",
    )
    plan.row(None, "= Ergebnis", [2_729, -5_100, -5_100, -5_100, -5_100, -5_100])

    [table] = read_tables([plan.page(233)], profile=SCHLESWIG_HOLSTEIN).tables
    assert 13 in table.rows
    assert table.rows[12].amounts == {}
    assert table.rows[13].groups == ["52"]
    assert table.rows[13].amounts == {4: 1_566, 5: 2_500, 6: 2_500, 7: 2_500, 8: 2_500, 9: 2_500}
    assert "page 233: row 13 printed as ####" in table.notes
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "rounding"


def test_overflow_row_marker_without_unique_gap_is_reported_as_problem(pivot_plan_sheet) -> None:
    """Two consecutive `####` row markers leave no unique row number and stay incomplete."""
    plan = pivot_plan_sheet(
        "result",
        2022,
        units=(
            "3 Sachbereich Bürgerservice",
            "5.5 Natur- und Landschaftspflege",
            "5.5.3 Friedhofs- und Bestattungswesen",
        ),
    )
    plan.row(11, "Personalaufwendungen", [None] * 6, group="50")
    plan.row(12, "Versorgungsaufwendungen", [None] * 6, group="51")
    plan.line(
        [
            Word("####", 110.8, 124.3, 0, 8),
            Word("52", 137.6, 144.3, 0, 8),
            Word("Dienstleistungen", 154.1, 199.0, 0, 8),
            *plan.amounts([-1_000] * 6, 0),
        ]
    )
    plan.line(
        [
            Word("####", 110.8, 124.3, 0, 8),
            Word("57", 137.6, 144.3, 0, 8),
            Word("Abschreibungen", 154.1, 199.0, 0, 8),
            *plan.amounts([-500] * 6, 0),
        ]
    )
    plan.row(15, "Transferaufwendungen", [None] * 6, group="53")

    [table] = read_tables([plan.page(233)], profile=SCHLESWIG_HOLSTEIN).tables
    assert any("####" in prob for prob in table.problems)
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_supplementary_overall_plan_reads_past_nachrichtlich_line(four_column_sheet) -> None:
    """A Nachtrag overall plan is not cut off by a line opening with `Nachrichtlich` (review L3)."""
    s = four_column_sheet("result", year=2026, supplement=1, overall=True)
    s.row(1, "Steuern", [100, 10, None, 110])
    s.line(s.words(120, "Nachrichtlich: Hinweis", 0))
    s.row(2, "Zuwendungen", [50, None, None, 50])

    [table] = read_tables([s.page(10)], profile=SCHLESWIG_HOLSTEIN).tables
    assert 1 in table.rows
    assert 2 in table.rows


def test_bare_27_row_partial_result_plan_flips_negative_expenses_via_row_19(
    pivot_plan_sheet,
) -> None:
    """L3: a bare 27-row partial result table uses row 19 as total expenses and flips negative rows."""
    plan = pivot_plan_sheet(
        "result",
        2022,
        units=(
            "1 Sachbereich Hauptamt",
            "1.1 Innere Verwaltung",
            "1.1.1 Verwaltungssteuerung",
        ),
    )
    # Income rows 1..9 and total row 10 (+1,000 in every column).
    plan.row(1, "Steuern und ähnliche Abgaben", [1_000] * 6, group="40")
    for n in range(2, 10):
        plan.row(n, f"Ertrag {n}", [0] * 6)
    plan.row(10, "= Erträge", [1_000] * 6)

    # Expense rows 11..18 (including row 18 Globale Minderaufwendungen) printed negative,
    # total expenses in row 19 (-400).
    plan.row(11, "Personalaufwendungen", [-400] * 6, group="50")
    for n in range(12, 18):
        plan.row(n, f"Aufwand {n}", [0] * 6)
    plan.row(18, "Globale Minderaufwendungen", [0] * 6)
    plan.row(19, "= Aufwendungen", [-400] * 6)

    # 27-row partial result closing: 20 = 10 - 19 = 600, 21..23 financial = 0,
    # 24 = 20 + 23 = 600, 25..26 internal = 0, 27 = 24 + 25 - 26 = 600.
    plan.row(20, "= Ergebnis der laufenden Verwaltungstätigkeit", [600] * 6)
    plan.row(21, "Finanzerträge", [0] * 6)
    plan.row(22, "Zinsen und sonstige Finanzaufwendungen", [0] * 6)
    plan.row(23, "= Finanzergebnis", [0] * 6)
    plan.row(24, "= Teilergebnis", [600] * 6)
    plan.row(25, "Erträge aus internen Leistungsbeziehungen", [0] * 6)
    plan.row(26, "Aufwendungen aus internen Leistungsbeziehungen", [0] * 6)
    plan.row(27, "= Teilergebnis nach internen Leistungsbeziehungen", [600] * 6)

    [table] = read_tables([plan.page(50)], profile=SCHLESWIG_HOLSTEIN).tables
    assert table.bare_plan is True
    assert 27 in table.rows
    # Expense row 11 and total row 19 were flipped from -400 to +400.
    assert table.rows[11].amounts[6] == 400
    assert table.rows[19].amounts[6] == 400
    assert table.rows[20].amounts[6] == 600
    assert table.rows[27].amounts[6] == 600
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_low3_budget_pdf_sets_explicit_item_kind_on_every_item(sheet) -> None:
    """LOW-3: budget_pdf classifies every Item via StateProfile instead of leaving item_kind None."""
    plan = sheet("result", year=2026)
    plan.row(1, "Steuern und ähnliche Abgaben", [300, 300, 300, 300, 300, 300], groups=("40",))
    plan.item("4012000", "Grundsteuer B", [200, 200, 200, 200, 200, 200])
    plan.item("11120", "Produkt Anteil", [100, 100, 100, 100, 100, 100])
    plan.row(10, "Ordentliche Erträge", [300, 300, 300, 300, 300, 300])

    [table] = read_tables([plan.page(12)], profile=SCHLESWIG_HOLSTEIN).tables
    items_by_no = {item.number: item for item in table.rows[1].items}
    assert items_by_no["4012000"].item_kind == "account"
    assert items_by_no["4012000"].account == "4012000"
    assert items_by_no["4012000"].product is None
    assert items_by_no["11120"].item_kind == "product"
    assert items_by_no["11120"].account is None
    assert items_by_no["11120"].product == "11120"
