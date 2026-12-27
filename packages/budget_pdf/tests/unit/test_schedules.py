"""Unit tests for the pure state-profile-driven statutory schedule reader."""

from __future__ import annotations

from decimal import Decimal

import pytest

from budget_pdf.holdings import read_holdings_pages
from budget_pdf.schedules import parse_nr17_schedule_page, read_schedules_pages
from budget_pdf.text import Line, Page, Word
from haushaltsrecht import get_state_profile

pytestmark = pytest.mark.unit


def _w(x0: float, text: str, y0: float, *, width: float | None = None, height: float = 9.0) -> Word:
    w = width if width is not None else max(6.0, len(text) * 4.5)
    return Word(text=text, x0=x0, x1=x0 + w, y0=y0, y1=y0 + height)


def _line(words: list[Word]) -> Line:
    return Line(words=words)


def test_loans_nr2_parses_rollforward_and_catches_failed_sum() -> None:
    """§ 6 Abs. 1 Nr. 2 parses numbered columns, scales TEUR/EUR/Ew., and proves roll-forward."""
    profile = get_state_profile("SH")
    page = Page(
        number=10,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 2 GemHVO", 740)]),
            _line(
                [_w(50, "Übersicht über die Entwicklung der Verbindlichkeiten aus Krediten", 720)]
            ),
            _line(
                [
                    _w(160, "TEUR", 680),
                    _w(220, "TEUR", 680),
                    _w(280, "TEUR", 680),
                    _w(340, "TEUR", 680),
                    _w(400, "EUR / Ew.", 680),
                    _w(470, "TEUR", 680),
                ]
            ),
            _line(
                [
                    _w(70, "1", 660),
                    _w(165, "2", 660),
                    _w(225, "3", 660),
                    _w(285, "4", 660),
                    _w(345, "5", 660),
                    _w(410, "6", 660),
                    _w(475, "7", 660),
                ]
            ),
            _line(
                [
                    _w(50, "Ist - 2023", 640),
                    _w(160, "10.000", 640),
                    _w(220, "2.500", 640),
                    _w(280, "1.000", 640),
                    _w(340, "11.500", 640),
                    _w(405, "1.150,00", 640),
                    _w(470, "500", 640),
                ]
            ),
            _line(
                [
                    _w(50, "Soll - 2024", 620),
                    _w(160, "11.500", 620),
                    _w(220, "3.000", 620),
                    _w(280, "1.200", 620),
                    _w(340, "14.000", 620),  # deliberate +700 TEUR error
                    _w(405, "1.400,00", 620),
                    _w(470, "-", 620),
                ]
            ),
            _line(
                [_w(50, "1) Restkreditermächtigung, die in das Folgejahr übertragen wird.", 580)]
            ),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="budget_plan", document_year=2025, profile=profile
    )
    assert len(reading.tables) == 1
    tbl = reading.tables[0]
    assert tbl.schedule == "loans_nr2"
    assert tbl.unit_eur == 1000
    assert tbl.check_status == "failed"
    assert "1" in tbl.footnotes
    by_year = {(r.fiscal_year, r.column_meaning): r for r in tbl.rows}
    assert by_year[(2023, "opening_stock")].amount == Decimal("10000000")
    assert by_year[(2023, "closing_stock")].amount == Decimal("11500000")
    assert by_year[(2023, "per_resident_printed")].amount == Decimal("1150.00")
    assert by_year[(2023, "per_resident_printed")].unit == "EUR_per_resident"
    assert by_year[(2023, "closing_stock")].basis == "actual"
    assert by_year[(2024, "closing_stock")].basis == "plan"

    checks_by_yr = {c.fiscal_year: c for c in tbl.checks}
    assert checks_by_yr[2023].status == "exact"
    assert checks_by_yr[2024].status == "failed"
    assert checks_by_yr[2024].computed_value == Decimal("13300000")
    assert checks_by_yr[2024].printed_value == Decimal("14000000")


def test_nr17_single_reader_serves_both_schedules_and_holdings() -> None:
    """Transposed Nr. 17 is read once via budget_pdf.schedules and reused by budget_pdf.holdings."""
    profile = get_state_profile("SH")
    page = Page(
        number=20,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 740)]),
            _line([_w(50, "Übersicht über die Gesamtverschuldung der Gemeinde", 720)]),
            _line(
                [
                    _w(50, "Haushaltsjahre", 690),
                    _w(300, "2023", 690),
                    _w(360, "2024", 690),
                    _w(420, "2025", 690),
                ]
            ),
            _line(
                [
                    _w(50, "Kredite nach § 95g GO", 660),
                    _w(210, "1", 660),
                    _w(230, "Mio.", 660),
                    _w(255, "EUR", 660),
                    _w(300, "16,02", 660),
                    _w(360, "18,16", 660),
                    _w(420, "21,00", 660),
                ]
            ),
            _line(
                [
                    _w(50, "Kassenkredite", 640),
                    _w(210, "2", 640),
                    _w(230, "Mio.", 640),
                    _w(255, "EUR", 640),
                    _w(300, "0,00", 640),
                    _w(360, "1,50", 640),
                    _w(420, "0,00", 640),
                ]
            ),
            _line(
                [
                    _w(50, "Eigenbetriebe", 620),
                    _w(210, "3", 620),
                    _w(230, "Mio.", 620),
                    _w(255, "EUR", 620),
                    _w(300, "1,20", 620),
                    _w(360, "1,10", 620),
                    _w(420, "1,00", 620),
                ]
            ),
            _line(
                [
                    _w(50, "Gesamt I", 600),
                    _w(210, "8", 600),
                    _w(230, "Mio.", 600),
                    _w(255, "EUR", 600),
                    _w(300, "17,22", 600),
                    _w(360, "20,76", 600),
                    _w(420, "22,00", 600),
                ]
            ),
            _line(
                [
                    _w(50, "Gesamt I EUR/Ew.", 580),
                    _w(210, "9", 580),
                    _w(230, "EUR/Ew.", 580),
                    _w(300, "1.570", 580),
                    _w(360, "1.890", 580),
                    _w(420, "2.000", 580),
                ]
            ),
            _line(
                [
                    _w(50, "Gesamt II", 560),
                    _w(210, "13", 560),
                    _w(230, "Mio.", 560),
                    _w(255, "EUR", 560),
                    _w(300, "17,22", 560),
                    _w(360, "20,76", 560),
                    _w(420, "22,00", 560),
                ]
            ),
        ],
    )
    sched_form = profile.schedule_form("total_debt_nr17")
    rows, checks, scale, _ = parse_nr17_schedule_page(
        page, start_idx=0, document_year=2025, form=sched_form
    )
    assert scale == 1_000_000
    assert any(r.row_key == "municipal_enterprises" and r.fiscal_year == 2024 for r in rows)
    per_res = [
        r
        for r in rows
        if r.row_key == "total_debt_i_per_resident_printed" and r.fiscal_year == 2024
    ]
    assert (
        len(per_res) == 1
        and per_res[0].amount == Decimal("1890")
        and per_res[0].unit == "EUR_per_resident"
    )
    assert all(c.status == "exact" for c in checks)

    # Holdings reader delegates to the same parser and gets identical core/cash/I/II facts & checks
    h_reading = read_holdings_pages(
        [page], document_kind="budget_plan", document_year=2025, profile=profile
    )
    by_metric = {(f.fiscal_year, f.metric): f.value for f in h_reading.facts}
    assert by_metric[(2024, "total_debt_core")] == Decimal("1.816E+7")
    assert by_metric[(2024, "total_debt_i")] == Decimal("2.076E+7")
    assert len(h_reading.sum_checks) == len(checks)


def test_liabilities_maturity_detects_printed_sum_error() -> None:
    """Anlage 4.2 proves horizontal & vertical sums and flags a 30 EUR printed misprint."""
    profile = get_state_profile("SH")
    page = Page(
        number=33,
        lines=[
            _line([_w(50, "4.2 Verbindlichkeitenspiegel (§ 51 Abs. 3 Nr. 3 GemHVO)", 740)]),
            _line(
                [
                    _w(80, "1", 680),
                    _w(110, "2", 680),
                    _w(210, "3", 680),
                    _w(290, "4", 680),
                    _w(370, "5", 680),
                    _w(450, "6", 680),
                    _w(530, "7", 680),
                ]
            ),
            _line(
                [
                    _w(75, "32", 650),
                    _w(100, "4.2 Verbindlichkeiten aus Krediten", 650),
                    _w(200, "10.000,00", 650),
                    _w(280, "1.000,00", 650),
                    _w(360, "3.000,00", 650),
                    _w(440, "6.000,00", 650),
                    _w(520, "9.500,00", 650),
                ]
            ),
            _line(
                [
                    _w(75, "321", 630),
                    _w(100, "4.2.2 vom öffentlichen Bereich", 630),
                    _w(200, "4.000,00", 630),
                    _w(280, "400,00", 630),
                    _w(360, "1.000,00", 630),
                    _w(440, "2.600,00", 630),
                    _w(520, "3.500,00", 630),
                ]
            ),
            _line(
                [
                    _w(75, "321", 610),
                    _w(100, "4.2.3 vom privaten Kreditmarkt", 610),
                    _w(200, "6.000,00", 610),
                    _w(280, "600,00", 610),
                    _w(360, "2.000,00", 610),
                    _w(440, "3.400,00", 610),
                    _w(520, "6.000,00", 610),
                ]
            ),
            _line(
                [
                    _w(75, "35", 590),
                    _w(100, "4.5 Lieferungen und Leistungen", 590),
                    _w(200, "500,00", 590),
                    _w(280, "500,00", 590),
                    _w(360, "0,00", 590),
                    _w(440, "0,00", 590),
                    _w(520, "400,00", 590),
                ]
            ),
            # Misprint in col 6: 5.970,00 instead of 6.000,00 (-30 EUR)
            _line(
                [
                    _w(100, "Summe", 560),
                    _w(200, "10.500,00", 560),
                    _w(280, "1.500,00", 560),
                    _w(360, "3.000,00", 560),
                    _w(440, "5.970,00", 560),
                    _w(520, "9.900,00", 560),
                ]
            ),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="annual_accounts", document_year=2025, profile=profile
    )
    tbl = next(t for t in reading.tables if t.schedule == "liabilities_maturity")
    assert tbl.check_status == "failed"
    failed = {c.subject: c for c in tbl.checks if c.status == "failed"}
    assert "total_liabilities:horizontal" in failed
    assert "total_liabilities:maturity_gt_5y" in failed
    assert failed["total_liabilities:maturity_gt_5y"].computed_value == Decimal("6000.00")
    assert failed["total_liabilities:maturity_gt_5y"].printed_value == Decimal("5970.00")


def test_reserves_nr4_empty_notice_and_duplicate_code_label_match() -> None:
    """Nr. 4 records Fehlanzeige empty notices and resolves duplicate printed codes by label."""
    profile = get_state_profile("SH")
    empty_page = Page(
        number=14,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 4 GemHVO", 740)]),
            _line(
                [
                    _w(
                        50,
                        "Übersicht über den Stand der Sonderrücklage, der Sonderposten und Rückstellungen",
                        720,
                    )
                ]
            ),
            _line([_w(50, "Fehlanzeige, keine Eröffnungsbilanz vorhanden.", 680)]),
        ],
    )
    r_empty = read_schedules_pages(
        [empty_page], document_kind="budget_plan", document_year=2020, profile=profile
    )
    assert len(r_empty.tables) == 1
    assert r_empty.tables[0].is_empty_notice is True
    assert r_empty.tables[0].check_status == "empty_notice"

    # Populated table with duplicate printed code `3.11` on `Zwischensumme zu 3` and a -4 TEUR rollforward error
    table_page = Page(
        number=15,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 4 GemHVO", 740)]),
            _line(
                [_w(50, "Stand der Sonderrücklage, der Sonderposten und der Rückstellungen", 720)]
            ),
            _line([_w(240, "in TEUR", 690)]),
            _line(
                [
                    _w(60, "1", 670),
                    _w(90, "2", 670),
                    _w(240, "3", 670),
                    _w(290, "4", 670),
                    _w(340, "5", 670),
                    _w(390, "6", 670),
                    _w(440, "7", 670),
                    _w(490, "8", 670),
                ]
            ),
            _line(
                [
                    _w(60, "3.7", 640),
                    _w(90, "Verfahrensrückstellungen", 640),
                    _w(240, "88", 640),
                    _w(290, "88", 640),
                    _w(340, "88", 640),
                    _w(390, "0", 640),
                    _w(440, "0", 640),
                    _w(490, "84", 640),
                ]
            ),
            _line(
                [
                    _w(60, "3.11", 620),
                    _w(90, "Sonstige Rückstellungen", 620),
                    _w(240, "10", 620),
                    _w(290, "10", 620),
                    _w(340, "10", 620),
                    _w(390, "5", 620),
                    _w(440, "0", 620),
                    _w(490, "15", 620),
                ]
            ),
            _line(
                [
                    _w(60, "3.11", 600),
                    _w(90, "Zwischensumme zu 3", 600),
                    _w(240, "98", 600),
                    _w(290, "98", 600),
                    _w(340, "98", 600),
                    _w(390, "5", 600),
                    _w(440, "0", 600),
                    _w(490, "99", 600),
                ]
            ),
        ],
    )
    r_tbl = read_schedules_pages(
        [table_page], document_kind="budget_plan", document_year=2026, profile=profile
    )
    tbl = r_tbl.tables[0]
    row_keys = {r.row_key for r in tbl.rows}
    assert {"provisions_litigation", "provisions_other", "provisions_total"} <= row_keys
    failed = {c.subject: c for c in tbl.checks if c.status == "failed"}
    assert "provisions_litigation:rollforward" in failed
    assert failed["provisions_litigation:rollforward"].printed_value == Decimal("84000")
    assert failed["provisions_litigation:rollforward"].computed_value == Decimal("88000")


def test_third_party_funds_memo_parses_trailing_minus_and_proves_rollforward() -> None:
    """§ 14 third-party funds parses trailing minus outflows and verifies opening + in - out == closing."""
    profile = get_state_profile("SH")
    page = Page(
        number=89,
        lines=[
            _line([_w(50, "Finanzrechnung 2025", 750)]),
            _line(
                [_w(50, "Fremde Finanzmittel nach § 14 GemHVO-Doppik", 700), _w(300, "in EUR", 700)]
            ),
            _line([_w(50, "Bestand Vorjahr", 660), _w(300, "1.000,50", 660)]),
            _line([_w(50, "+ Einzahlungen", 640), _w(300, "500,25", 640)]),
            _line([_w(50, "- Auszahlungen", 620), _w(300, "300,75-", 620)]),
            _line([_w(50, "= Bestand Haushaltsjahr", 600), _w(300, "1.200,00", 600)]),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="annual_accounts", document_year=2025, profile=profile
    )
    tbl = next(t for t in reading.tables if t.schedule == "third_party_funds_memo")
    assert tbl.check_status == "exact"
    by_key = {r.row_key: r.amount for r in tbl.rows}
    assert by_key["third_party_opening"] == Decimal("1000.5")
    assert by_key["third_party_inflows"] == Decimal("500.25")
    assert by_key["third_party_outflows"] == Decimal("300.75")
    assert by_key["third_party_closing"] == Decimal("1200")


def test_unreadable_pages_reported_for_coded_fonts_and_heading_without_table() -> None:
    """Undecodable coded-font JA pages and heading-only VE pages are reported in unreadable."""
    profile = get_state_profile("SH")
    # 1. VE heading without table text
    ve_blank = Page(
        number=78,
        lines=[_line([_w(50, "§ 1 Abs. 2 Nr. 4 GemHVO-Doppik", 700)])],
    )
    r_plan = read_schedules_pages(
        [ve_blank], document_kind="budget_plan", document_year=2022, profile=profile
    )
    assert any(u.schedule == "ve_maturities" and u.page == 78 for u in r_plan.unreadable)

    # 2. Coded-font JA pages (unknown >= 20, repaired == 0)
    coded = Page(number=33, lines=[_line([_w(50, "" * 40, 700)])], repaired=0, unknown=1500)
    r_ja = read_schedules_pages(
        [coded], document_kind="annual_accounts", document_year=2021, profile=profile
    )
    unreadable_keys = {u.schedule for u in r_ja.unreadable}
    assert {
        "liabilities_maturity",
        "equity_reserves_5yr",
        "debt_overview_report",
    } <= unreadable_keys


def test_cash_flow_memo_six_column_header_keeps_distinct_years_under_title() -> None:
    """Finding 1: page title year above 6-column memo header must not hijack adjacent column's year."""
    profile = get_state_profile("SH")
    page = Page(
        number=95,
        lines=[
            _line([_w(303.7, "Finanzplan", 780), _w(341.5, "2022", 780)]),
            _line(
                [
                    _w(269.3, "Ergebnis", 740),
                    _w(317.8, "Ansatz", 740),
                    _w(363.0, "Ansatz", 740),
                    _w(409.0, "Ansatz", 740),
                    _w(454.6, "Ansatz", 740),
                    _w(500.2, "Ansatz", 740),
                ]
            ),
            _line(
                [
                    _w(274.6, "2020", 725),
                    _w(320.2, "2021", 725),
                    _w(365.8, "2022", 725),
                    _w(411.4, "2023", 725),
                    _w(457.0, "2024", 725),
                    _w(502.6, "2025", 725),
                ]
            ),
            _line(
                [
                    _w(82.2, "1", 710),
                    _w(105.4, "2", 710),
                    _w(191.5, "3", 710),
                    _w(280.1, "4", 710),
                    _w(325.7, "5", 710),
                    _w(371.3, "6", 710),
                    _w(416.9, "7", 710),
                    _w(462.5, "8", 710),
                    _w(508.1, "9", 710),
                ]
            ),
            _line([_w(128.8, "Nachrichtlich:", 690)]),
            _line(
                [
                    _w(
                        128.8,
                        "Einzahlungen aus der Veräußerung von Finanzanlagen und Tilgung von Krediten für Investitionen",
                        675,
                    )
                ]
            ),
            _line(
                [
                    _w(73.8, "784", 650),
                    _w(128.8, "Auszahlungen aus dem Erwerb von Finanzanlagen", 650),
                    _w(280.1, "0", 650),
                    _w(325.7, "0", 650),
                    _w(371.3, "1.500.000", 650),
                    _w(416.9, "0", 650),
                    _w(462.5, "0", 650),
                    _w(508.1, "0", 650),
                ]
            ),
            _line(
                [
                    _w(73.8, "792..5", 630),
                    _w(128.8, "Ordentliche Tilgung", 630),
                    _w(280.1, "1.050.000", 630),
                    _w(325.7, "1.100.000", 630),
                    _w(371.3, "1.528.900", 630),
                    _w(416.9, "1.600.000", 630),
                    _w(462.5, "1.700.000", 630),
                    _w(508.1, "1.800.000", 630),
                ]
            ),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="budget_plan", document_year=2022, profile=profile
    )
    memo = next(t for t in reading.tables if t.schedule == "cash_flow_memo")
    reg_cells = [c for c in memo.rows if c.row_key == "redemption_regular"]
    by_year = {(c.fiscal_year, c.basis): c.amount for c in reg_cells}
    assert len(reg_cells) == 6
    assert len(by_year) == 6
    assert by_year[(2020, "actual")] == Decimal("1050000")
    assert by_year[(2021, "plan")] == Decimal("1100000")
    assert by_year[(2022, "plan")] == Decimal("1528900")
    assert by_year[(2023, "plan")] == Decimal("1600000")
    buy_cells = {
        (c.fiscal_year, c.basis): c.amount
        for c in memo.rows
        if c.row_key == "financial_assets_bought"
    }
    assert buy_cells[(2022, "plan")] == Decimal("1500000")


def test_liabilities_maturity_memo_row_4_4_reference_does_not_collide_with_row_4_4() -> None:
    """Finding 7: 'soweit nicht in der Bilanzposition 4.4 enthalten.' must not hijack the next memo row."""
    profile = get_state_profile("SH")
    page = Page(
        number=33,
        lines=[
            _line([_w(50, "4.2 Verbindlichkeitenspiegel (§ 51 Abs. 3 Nr. 3 GemHVO)", 740)]),
            _line([_w(260, "in EUR", 720)]),
            _line(
                [
                    _w(50, "1", 700),
                    _w(80, "2", 700),
                    _w(260, "3", 700),
                    _w(330, "4", 700),
                    _w(400, "5", 700),
                    _w(470, "6", 700),
                    _w(540, "7", 700),
                ]
            ),
            _line(
                [
                    _w(50, "34", 660),
                    _w(80, "4.4 Verbindlichkeiten aus Vorgängen", 660),
                    _w(260, "0,00", 660),
                    _w(330, "0,00", 660),
                    _w(400, "0,00", 660),
                    _w(470, "0,00", 660),
                    _w(540, "0,00", 660),
                ]
            ),
            _line(
                [
                    _w(80, "Summe", 640),
                    _w(260, "0,00", 640),
                    _w(330, "0,00", 640),
                    _w(400, "0,00", 640),
                    _w(470, "0,00", 640),
                    _w(540, "0,00", 640),
                ]
            ),
            _line([_w(80, "Nachrichtlich:", 620)]),
            _line(
                [
                    _w(80, "Schulden aus Vorgän-", 600),
                    _w(260, "0,00", 600),
                    _w(330, "0,00", 600),
                    _w(400, "0,00", 600),
                    _w(470, "0,00", 600),
                    _w(540, "0,00", 600),
                ]
            ),
            _line([_w(80, "gen, die Kreditaufnah-", 585)]),
            _line([_w(80, "nicht in der Bilanzposi-", 570)]),
            _line([_w(80, "tion 4.4 enthalten.", 555)]),
            _line(
                [
                    _w(80, "Schulden der Sonder-", 535),
                    _w(260, "0,00", 535),
                    _w(330, "0,00", 535),
                    _w(400, "0,00", 535),
                    _w(470, "0,00", 535),
                    _w(540, "0,00", 535),
                ]
            ),
            _line([_w(80, "vermögen* mit Sonder-", 520)]),
            _line(
                [
                    _w(80, "- aus Krediten", 500),
                    _w(260, "0,00", 500),
                    _w(330, "0,00", 500),
                    _w(400, "0,00", 500),
                    _w(470, "0,00", 500),
                    _w(540, "0,00", 500),
                ]
            ),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="annual_accounts", document_year=2025, profile=profile
    )
    tbl = next(t for t in reading.tables if t.schedule == "liabilities_maturity")
    credit_like_cells = [r for r in tbl.rows if r.row_key == "credit_like"]
    assert len(credit_like_cells) == 5
    keys = {r.row_key for r in tbl.rows}
    assert "memo_credit_like_off_balance" in keys
    assert "memo_special_funds" in keys
    assert "memo_special_funds_loans" in keys
    # Every (row_key, column_meaning, fiscal_year) must be unique
    cell_keys = [(r.row_key, r.column_meaning, r.fiscal_year) for r in tbl.rows]
    assert len(cell_keys) == len(set(cell_keys))


def test_coded_font_annual_accounts_pinpoints_schedule_blocks_in_german() -> None:
    """Finding 5: coded-font schedules must point to their section block (not cover page 1) in German."""
    profile = get_state_profile("SH")
    pages = [
        Page(number=1, lines=[_line([_w(50, "\ufffd" * 30, 700)])], repaired=0, unknown=150),
        Page(number=2, lines=[_line([_w(50, "\ufffd" * 30, 700)])], repaired=0, unknown=545),
        Page(number=5, lines=[_line([_w(50, "Schlussbilanz 2021 AKTIVA", 750)])]),
        Page(number=8, lines=[_line([_w(50, "Schlussbilanz 2021 PASSIVA", 750)])]),
        *[
            Page(number=n, lines=[_line([_w(50, "\ufffd" * 40, 700)])], repaired=0, unknown=1500)
            for n in range(9, 21)
        ],
        Page(number=21, lines=[_line([_w(50, "Anlagenspiegel zur Schlussbilanz 2021", 750)])]),
        *[
            Page(number=n, lines=[_line([_w(50, "\ufffd" * 40, 700)])], repaired=0, unknown=1600)
            for n in range(23, 36)
        ],
        Page(number=36, lines=[_line([_w(50, "Ergebnisrechnung 2021", 750)])]),
    ]
    reading = read_schedules_pages(
        pages, document_kind="annual_accounts", document_year=2021, profile=profile
    )
    by_sched = {u.schedule: u for u in reading.unreadable}
    assert by_sched["liabilities_maturity"].page == 9
    assert by_sched["equity_reserves_5yr"].page == 23
    assert by_sched["debt_overview_report"].page == 23
    for u in reading.unreadable:
        assert "nicht lesbar" in u.reason.lower(), u.reason
        assert "not readable" not in u.reason.lower(), u.reason


def test_cash_flow_memo_blank_page_emits_empty_notice_table() -> None:
    """Finding 5 (related): JA 2025 p. 90 prints cash-flow memo heading with no rows -> empty notice."""
    profile = get_state_profile("SH")
    page = Page(
        number=90,
        lines=[
            _line([_w(50, "Finanzrechnung 2025", 780)]),
            _line([_w(50, "Nachrichtlich:", 740)]),
            _line(
                [
                    _w(
                        50,
                        "an das Land abzuführender Beitrag nach § 21 Abs. 2 AG-KHG, Einzahlungen aus der Veräußerung von Finanzanlagen und Tilgung von Krediten für Investitionen",
                        720,
                    )
                ]
            ),
            _line([_w(260, "in EUR", 690), _w(340, "in EUR", 690), _w(420, "in EUR", 690)]),
            _line([_w(50, "1 Bei Ämtern sind zusätzlich die Zeilen 35 d auszuweisen.", 620)]),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="annual_accounts", document_year=2025, profile=profile
    )
    memo = next((t for t in reading.tables if t.schedule == "cash_flow_memo"), None)
    assert memo is not None
    assert memo.is_empty_notice is False
    assert memo.empty_notice_text is None
    assert memo.pages == (90,)
    assert memo.check_status == "unchecked"
    assert memo.notes


def test_read_tables_does_not_buffer_all_non_schedule_pages() -> None:
    """Finding 9: read_tables streams pages and retains only schedule/landmark/coded candidates."""
    import gc
    import weakref

    from budget_pdf.plans import read_tables

    profile = get_state_profile("SH")
    refs: list[weakref.ref[Page]] = []
    max_live_ordinary = 0

    def _page_stream():
        nonlocal max_live_ordinary
        for n in range(1, 61):
            pg = Page(number=n, lines=[_line([_w(50, f"Unrelated narrative page {n}", 700)])])
            refs.append(weakref.ref(pg))
            yield pg
            del pg
            if n == 60:
                gc.collect()
            live = sum(1 for r in refs if r() is not None)
            max_live_ordinary = max(max_live_ordinary, live)

    reading = read_tables(
        _page_stream(),
        profile=profile,
        document_kind="budget_plan",
        document_year=2026,
    )
    assert reading.pages == 60
    # Streaming read_tables must not retain all 60 unrelated pages in memory at once.
    assert max_live_ordinary < 15, f"read_tables retained {max_live_ordinary} unrelated pages"


def test_nr17_standalone_preceding_footnote_marks_plan_2021_style() -> None:
    """Finding 8: Plan 2021 Nr. 17 prints '1)' on its own line above 2017 and 2018 rows."""
    profile = get_state_profile("SH")
    cols_x = [60 + i * 32 for i in range(21)]
    page = Page(
        number=53,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO-Doppik", 760)]),
            _line(
                [
                    _w(
                        50,
                        "Übersicht über die Gesamtverschuldung der Gemeinde jeweils zum 31. Dezember",
                        740,
                    )
                ]
            ),
            _line([_w(cols_x[1], "Mio.€", 715), _w(cols_x[9], "€/Ew.", 715)]),
            _line([_w(cols_x[i], str(i + 1), 700) for i in range(21)]),
            _line([_w(50, "1)", 685)]),
            _line(
                [
                    _w(cols_x[0], "2017", 675),
                    _w(cols_x[1], "7,08", 675),
                    _w(cols_x[2], "1,00", 675),
                    _w(cols_x[8], "8,08", 675),
                    _w(cols_x[9], "1.254", 675),
                    _w(cols_x[13], "8,08", 675),
                ]
            ),
            _line([_w(50, "1)", 660)]),
            _line(
                [
                    _w(cols_x[0], "2018", 650),
                    _w(cols_x[1], "7,67", 650),
                    _w(cols_x[2], "1,00", 650),
                    _w(cols_x[8], "8,67", 650),
                    _w(cols_x[9], "1.343", 650),
                    _w(cols_x[13], "8,67", 650),
                ]
            ),
            _line(
                [
                    _w(cols_x[0], "2019", 630),
                    _w(cols_x[1], "9,09", 630),
                    _w(cols_x[2], "2,50", 630),
                    _w(cols_x[8], "11,59", 630),
                    _w(cols_x[9], "1.784", 630),
                    _w(cols_x[13], "11,59", 630),
                ]
            ),
            _line([_w(50, "1)", 590)]),
            _line([_w(50, "Zahlen gem. kameralistischem Haushalt", 575)]),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="budget_plan", document_year=2021, profile=profile
    )
    tbl = next(t for t in reading.tables if t.schedule == "total_debt_nr17")
    assert tbl.footnotes == {"1": "Zahlen gem. kameralistischem Haushalt"}
    marks_2017 = {r.footnote_marks for r in tbl.rows if r.fiscal_year == 2017}
    marks_2018 = {r.footnote_marks for r in tbl.rows if r.fiscal_year == 2018}
    marks_2019 = {r.footnote_marks for r in tbl.rows if r.fiscal_year == 2019}
    assert marks_2017 == {("1",)}
    assert marks_2018 == {("1",)}
    assert marks_2019 == {()}


def test_ve_maturities_parses_matrix_open_ended_bucket_and_memo_borrowing() -> None:
    """Finding 6: unit coverage for ve_maturities (§ 1 Abs. 2 Nr. 4) matrix layout."""
    profile = get_state_profile("SH")
    page = Page(
        number=11,
        lines=[
            _line([_w(50, "§ 1 Abs. 2 Nr. 4 GemHVO-Doppik", 760)]),
            _line(
                [
                    _w(
                        50,
                        "Übersicht über die aus Verpflichtungsermächtigungen voraussichtlich fällig werdenden Auszahlungen",
                        740,
                    )
                ]
            ),
            _line([_w(260, "in TEUR", 720)]),
            _line(
                [
                    _w(260, "2027", 700),
                    _w(330, "2028", 700),
                    _w(400, "2029ff", 700),
                ]
            ),
            _line(
                [
                    _w(50, "1", 685),
                    _w(260, "2", 685),
                    _w(330, "3", 685),
                    _w(400, "4", 685),
                ]
            ),
            _line(
                [
                    _w(50, "Haushaltsplan 2026", 670),
                    _w(260, "5.000", 670),
                    _w(330, "2.000", 670),
                    _w(400, "500", 670),
                ]
            ),
            _line(
                [
                    _w(50, "Haushaltsplan 2025", 650),
                    _w(260, "1.000", 650),
                    _w(330, "0", 650),
                    _w(400, "5", 650),
                ]
            ),
            _line(
                [
                    _w(50, "Summe", 630),
                    _w(260, "6.000", 630),
                    _w(330, "2.000", 630),
                    _w(400, "505", 630),
                ]
            ),
            _line([_w(50, "Nachrichtlich:", 600)]),
            _line(
                [
                    _w(50, "In der mittelfristigen Finanzplanung vorgesehene Kreditaufnahmen", 580),
                    _w(260, "8.000", 580),
                    _w(330, "15.000", 580),
                    _w(400, "9.000", 580),
                ]
            ),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="budget_plan", document_year=2026, profile=profile
    )
    tbl = next(t for t in reading.tables if t.schedule == "ve_maturities")
    assert tbl.check_status == "exact"
    totals = {
        (r.maturity_year, r.maturity_open_ended): r.amount
        for r in tbl.rows
        if r.row_key == "ve_total"
    }
    assert totals == {
        (2027, False): Decimal("6000000"),
        (2028, False): Decimal("2000000"),
        (2029, True): Decimal("505000"),
    }
    memo_rows = [r for r in tbl.rows if r.row_key == "memo_planned_borrowing"]
    assert len(memo_rows) == 3


def test_credit_like_nr9_parses_entries_sum_check_and_empty_notice() -> None:
    """Finding 6: unit coverage for credit_like_nr9 (§ 6 Abs. 1 Nr. 9) populated and Fehlanzeige."""
    profile = get_state_profile("SH")
    empty_pg = Page(
        number=40,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 9 GemHVO-Doppik", 760)]),
            _line(
                [
                    _w(
                        50,
                        "Übersicht über die Verpflichtungen aus kreditähnlichen Rechtsgeschäften",
                        740,
                    )
                ]
            ),
            _line([_w(50, "Fehlanzeige", 700)]),
        ],
    )
    r_empty = read_schedules_pages(
        [empty_pg], document_kind="budget_plan", document_year=2025, profile=profile
    )
    assert len(r_empty.tables) == 1
    assert r_empty.tables[0].is_empty_notice is True

    pop_pg = Page(
        number=41,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 9 GemHVO-Doppik", 760)]),
            _line(
                [
                    _w(
                        50,
                        "Übersicht über die Verpflichtungen aus kreditähnlichen Rechtsgeschäften",
                        740,
                    )
                ]
            ),
            _line([_w(260, "in EUR", 720)]),
            _line([_w(260, "2025", 700), _w(330, "2026", 700), _w(400, "2027", 700)]),
            _line([_w(50, "Bezeichnung", 685), _w(160, "Beginn", 685), _w(210, "Ende", 685)]),
            _line(
                [
                    _w(50, "Leasing Bauhof", 660),
                    _w(260, "12.000,00", 660),
                    _w(330, "12.000,00", 660),
                    _w(400, "6.000,00", 660),
                ]
            ),
            _line(
                [
                    _w(50, "Mietkauf Fahrzeug", 640),
                    _w(260, "8.000,00", 640),
                    _w(330, "8.000,00", 640),
                    _w(400, "4.000,00", 640),
                ]
            ),
            _line(
                [
                    _w(50, "Summe", 620),
                    _w(260, "20.000,00", 620),
                    _w(330, "20.000,00", 620),
                    _w(400, "10.000,00", 620),
                ]
            ),
        ],
    )
    r_pop = read_schedules_pages(
        [pop_pg], document_kind="budget_plan", document_year=2026, profile=profile
    )
    tbl = next(t for t in r_pop.tables if t.schedule == "credit_like_nr9")
    assert tbl.check_status == "exact"
    totals = {r.fiscal_year: r.amount for r in tbl.rows if r.is_total}
    assert totals == {2025: Decimal("20000"), 2026: Decimal("20000"), 2027: Decimal("10000")}


def test_equity_reserves_5yr_parses_five_years_vertical_sum_and_yoy_change() -> None:
    """Finding 6: unit coverage for equity_reserves_5yr (Lagebericht Rücklagenentwicklung)."""
    profile = get_state_profile("SH")
    page = Page(
        number=45,
        lines=[
            _line([_w(50, "Rücklagenentwicklung", 760)]),
            _line([_w(240, "in EUR", 740)]),
            _line(
                [
                    _w(220, "31.12.2021", 720),
                    _w(285, "31.12.2022", 720),
                    _w(350, "31.12.2023", 720),
                    _w(415, "31.12.2024", 720),
                    _w(480, "31.12.2025", 720),
                    _w(545, "Veränderung", 720),
                ]
            ),
            _line(
                [
                    _w(50, "Allgemeine Rücklage", 690),
                    _w(220, "4.000.000,00", 690),
                    _w(285, "4.500.000,00", 690),
                    _w(350, "5.000.000,00", 690),
                    _w(415, "4.000.000,00", 690),
                    _w(480, "5.000.000,00", 690),
                    _w(545, "1.000.000,00", 690),
                ]
            ),
            _line(
                [
                    _w(50, "Ergebnisrücklage", 670),
                    _w(220, "896.509,00", 670),
                    _w(285, "1.920.099,25", 670),
                    _w(350, "1.767.994,20", 670),
                    _w(415, "766.823,77", 670),
                    _w(480, "2.299.543,40", 670),
                    _w(545, "1.532.719,63", 670),
                ]
            ),
            _line(
                [
                    _w(50, "Summe Eigenkapital", 650),
                    _w(220, "4.896.509,00", 650),
                    _w(285, "6.420.099,25", 650),
                    _w(350, "6.767.994,20", 650),
                    _w(415, "4.766.823,77", 650),
                    _w(480, "7.299.543,40", 650),
                    _w(545, "2.532.719,63", 650),
                ]
            ),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="annual_accounts", document_year=2025, profile=profile
    )
    tbl = next(t for t in reading.tables if t.schedule == "equity_reserves_5yr")
    assert tbl.check_status == "exact"
    eq_stocks = {
        r.fiscal_year: r.amount
        for r in tbl.rows
        if r.row_key == "equity_total" and r.column_meaning == "stock_at_date"
    }
    assert eq_stocks[2021] == Decimal("4896509")
    assert eq_stocks[2025] == Decimal("7299543.4")
    eq_chg = next(
        r for r in tbl.rows if r.row_key == "equity_total" and r.column_meaning == "change"
    )
    assert eq_chg.amount == Decimal("2532719.63")


def test_debt_overview_report_parses_two_years_change_pct_and_vertical_sum() -> None:
    """Finding 6: unit coverage for debt_overview_report (Lagebericht Schuldenübersicht)."""
    profile = get_state_profile("SH")
    page = Page(
        number=54,
        lines=[
            _line([_w(50, "Schuldenübersicht", 760)]),
            _line(
                [
                    _w(50, "Bilanzposition", 740),
                    _w(250, "31.12.2024", 740),
                    _w(340, "31.12.2025", 740),
                    _w(430, "Veränderung", 740),
                    _w(520, "in %", 740),
                ]
            ),
            _line(
                [
                    _w(50, "Verbindlichkeiten gesamt", 710),
                    _w(250, "21.065.761,60", 710),
                    _w(340, "18.559.316,36", 710),
                    _w(430, "-2.506.445,24", 710),
                    _w(520, "-13,51", 710),
                ]
            ),
            _line(
                [
                    _w(50, "Krediten für Investitionen", 690),
                    _w(250, "18.159.196,29", 690),
                    _w(340, "17.906.828,92", 690),
                    _w(430, "-252.367,37", 690),
                    _w(520, "-1,41", 690),
                ]
            ),
            _line(
                [
                    _w(50, "Kassenkrediten", 670),
                    _w(250, "1.500.000,00", 670),
                    _w(340, "0,00", 670),
                    _w(430, "-1.500.000,00", 670),
                    _w(520, "-100,00", 670),
                ]
            ),
            _line(
                [
                    _w(50, "Andere Verbindlichkeiten", 650),
                    _w(250, "1.406.565,31", 650),
                    _w(340, "652.487,44", 650),
                    _w(430, "-754.077,87", 650),
                    _w(520, "-53,61", 650),
                ]
            ),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="annual_accounts", document_year=2025, profile=profile
    )
    tbl = next(t for t in reading.tables if t.schedule == "debt_overview_report")
    assert tbl.check_status == "exact"
    tot_2025 = next(
        r
        for r in tbl.rows
        if r.row_key == "total_liabilities"
        and r.column_meaning == "stock_at_date"
        and r.fiscal_year == 2025
    )
    assert tot_2025.amount == Decimal("18559316.36")
    pct_row = next(
        r for r in tbl.rows if r.row_key == "total_liabilities" and r.column_meaning == "change_pct"
    )
    assert pct_row.amount == Decimal("-13.51")


def test_cash_flow_memo_parses_wrapped_redemption_code_and_non_exhaustive_684() -> None:
    """Finding 6: wrapped 792.. + digit on next line and non-exhaustive 684/6842 subset."""
    profile = get_state_profile("SH")
    page = Page(
        number=101,
        lines=[
            _line([_w(280, "Ansatz", 750), _w(360, "Ansatz", 750)]),
            _line([_w(280, "2025", 735), _w(360, "2026", 735)]),
            _line(
                [
                    _w(70, "1", 720),
                    _w(100, "2", 720),
                    _w(160, "3", 720),
                    _w(280, "4", 720),
                    _w(360, "5", 720),
                ]
            ),
            _line([_w(120, "Nachrichtlich:", 700)]),
            _line([_w(120, "Tilgung von Krediten für Investitionen", 685)]),
            _line(
                [
                    _w(70, "684", 665),
                    _w(120, "Einzahlungen aus der Veräußerung von Finanzanlagen", 665),
                    _w(280, "500.000", 665),
                    _w(360, "100.000", 665),
                ]
            ),
            _line(
                [
                    _w(70, "6842", 650),
                    _w(120, "Börsennotierte Aktien", 650),
                    _w(280, "0", 650),
                    _w(360, "0", 650),
                ]
            ),
            _line(
                [
                    _w(70, "792..", 630),
                    _w(120, "Umschuldung", 630),
                    _w(280, "0", 630),
                    _w(360, "200.000", 630),
                ]
            ),
            _line([_w(70, "4", 620)]),
            _line(
                [
                    _w(70, "792..", 600),
                    _w(120, "Ordentliche Tilgung", 600),
                    _w(280, "1.200.000", 600),
                    _w(360, "1.300.000", 600),
                ]
            ),
            _line([_w(70, "5", 590)]),
            _line(
                [
                    _w(70, "792..", 570),
                    _w(120, "Außerordentliche Tilgung", 570),
                    _w(280, "0", 570),
                    _w(360, "50.000", 570),
                ]
            ),
            _line([_w(70, "6", 560)]),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="budget_plan", document_year=2026, profile=profile
    )
    tbl = next(t for t in reading.tables if t.schedule == "cash_flow_memo")
    assert tbl.checks == ()
    assert tbl.check_status == "unchecked"
    by_key_2026 = {r.row_key: r.amount for r in tbl.rows if r.fiscal_year == 2026}
    assert by_key_2026["financial_assets_sold"] == Decimal("100000")
    assert by_key_2026["redemption_rescheduled"] == Decimal("200000")
    assert by_key_2026["redemption_regular"] == Decimal("1300000")
    assert by_key_2026["redemption_extra"] == Decimal("50000")


def test_credit_like_nr9_keeps_split_labels_and_month_year_dates_aligned() -> None:
    """Finding 2: Nr. 9 keeps lease labels aligned when amounts sit above/between label lines."""
    profile = get_state_profile("SH")

    # Plan 2021 style: Beginn/Ende month-year columns on the numeric line above each lease name.
    p21 = Page(
        number=46,
        lines=[
            _line([_w(51, "§ 6 Abs. 1 Nr. 9 GemHVO-Doppik", 713.7)]),
            _line([_w(165, "Übersicht über die kreditähnlichen Rechtsgeschäfte", 673.0)]),
            _line(
                [
                    _w(199, "Beginn", 630.4),
                    _w(256, "Ende", 630.4),
                    _w(310, "2020", 630.4),
                    _w(362, "2021", 630.4),
                    _w(415, "2022", 630.4),
                ]
            ),
            _line([_w(51, "Grund", 626.0)]),
            _line(
                [
                    _w(195, "Mai", 609.7),
                    _w(213, "2017", 609.7),
                    _w(248, "Apr", 609.7),
                    _w(265, "2021", 609.7),
                    _w(301, "1699,32", 609.7),
                    _w(360, "566,44", 609.7),
                    _w(423, "0,00", 609.7),
                ]
            ),
            _line([_w(51, "Leasing KFZ Skoda Octavia", 605.2)]),
            _line(
                [
                    _w(195, "Mai", 588.9),
                    _w(213, "2018", 588.9),
                    _w(248, "Apr", 588.9),
                    _w(265, "2022", 588.9),
                    _w(301, "1556,52", 588.9),
                    _w(354, "1556,52", 588.9),
                    _w(412, "518,84", 588.9),
                ]
            ),
            _line([_w(51, "Leasing KFZ Polo Trendline", 584.5)]),
            _line([_w(51, "weitere Leasing-Verträge liegen nicht vor", 559.3)]),
        ],
    )
    r21 = read_schedules_pages(
        [p21], document_kind="budget_plan", document_year=2021, profile=profile
    )
    t21 = next(t for t in r21.tables if t.schedule == "credit_like_nr9")
    labels_21 = list(dict.fromkeys(r.printed_label for r in t21.rows))
    assert labels_21 == ["Leasing KFZ Skoda Octavia", "Leasing KFZ Polo Trendline"]
    by_lbl_2020 = {r.printed_label: r.amount for r in t21.rows if r.fiscal_year == 2020}
    assert by_lbl_2020["Leasing KFZ Skoda Octavia"] == Decimal("1699.32")
    assert by_lbl_2020["Leasing KFZ Polo Trendline"] == Decimal("1556.52")

    # Plan 2022 style: numbers centered vertically between two-line lease names.
    p22 = Page(
        number=70,
        lines=[
            _line([_w(52, "§ 6 Abs. 1 Nr. 9 GemHVO-Doppik", 757.3)]),
            _line([_w(170, "Übersicht über die kreditähnlichen Rechtsgeschäfte", 716.1)]),
            _line([_w(229, "2021", 671.6), _w(301, "2022", 671.6)]),
            _line([_w(52, "Grund", 666.8)]),
            _line([_w(52, "Leasing KFZ", 650.6)]),
            _line([_w(234, "849,66", 643.8), _w(267, "€", 643.8)]),
            _line([_w(52, "Skoda Octavia OH-GM49", 639.1)]),
            _line([_w(52, "Leasing KFZ", 618.6)]),
            _line(
                [
                    _w(225, "1.021,02", 611.8),
                    _w(267, "€", 611.8),
                    _w(297, "2.042,04", 611.8),
                    _w(339, "€", 611.8),
                ]
            ),
            _line([_w(52, "Skoda Octavia OH-GM210", 607.2)]),
            _line([_w(52, "Leasing KFZ", 586.6)]),
            _line(
                [
                    _w(225, "1.556,52", 579.8),
                    _w(267, "€", 579.8),
                    _w(305, "778,26", 579.8),
                    _w(339, "€", 579.8),
                ]
            ),
            _line([_w(52, "Polo Trendline OH-GM41", 575.1)]),
            _line([_w(86, "weitere Leasing-Verträge liegen nicht vor", 544.1)]),
        ],
    )
    r22 = read_schedules_pages(
        [p22], document_kind="budget_plan", document_year=2022, profile=profile
    )
    t22 = next(t for t in r22.tables if t.schedule == "credit_like_nr9")
    labels_22 = list(dict.fromkeys(r.printed_label for r in t22.rows))
    assert labels_22 == [
        "Leasing KFZ Skoda Octavia OH-GM49",
        "Leasing KFZ Skoda Octavia OH-GM210",
        "Leasing KFZ Polo Trendline OH-GM41",
    ]
    by_lbl_2021 = {r.printed_label: r.amount for r in t22.rows if r.fiscal_year == 2021}
    assert by_lbl_2021["Leasing KFZ Skoda Octavia OH-GM49"] == Decimal("849.66")
    assert by_lbl_2021["Leasing KFZ Skoda Octavia OH-GM210"] == Decimal("1021.02")
    assert by_lbl_2021["Leasing KFZ Polo Trendline OH-GM41"] == Decimal("1556.52")


def test_debt_overview_without_unit_header_infers_thousand_eur_and_reads_abweichung() -> None:
    """Finding 4: unlabelled T€ debt overview rescales via same-document explicit annex and reads Abweichung."""
    profile = get_state_profile("SH")
    annex_pg = Page(
        number=52,
        lines=[
            _line([_w(50, "4.2 Verbindlichkeitenspiegel", 760)]),
            _line([_w(240, "in EUR", 745)]),
            _line(
                [
                    _w(50, "1", 725),
                    _w(80, "2", 725),
                    _w(240, "3", 725),
                    _w(300, "4", 725),
                    _w(360, "5", 725),
                    _w(420, "6", 725),
                    _w(480, "7", 725),
                ]
            ),
            _line(
                [
                    _w(50, "4.2 Verbindlichkeiten aus Krediten für Investitionen", 700),
                    _w(240, "17.056.693,87", 700),
                    _w(300, "1.000.000,00", 700),
                    _w(360, "4.000.000,00", 700),
                    _w(420, "12.056.693,87", 700),
                    _w(480, "12.044.294,84", 700),
                ]
            ),
            _line(
                [
                    _w(50, "4.3 Verbindlichkeiten aus Krediten zur Liquiditätssicherung", 685),
                    _w(240, "1.500.000,00", 685),
                    _w(300, "1.500.000,00", 685),
                    _w(360, "0,00", 685),
                    _w(420, "0,00", 685),
                    _w(480, "4.500.000,00", 685),
                ]
            ),
            _line(
                [
                    _w(50, "4.7 Sonstige Verbindlichkeiten", 670),
                    _w(240, "2.416.973,21", 670),
                    _w(300, "2.416.973,21", 670),
                    _w(360, "0,00", 670),
                    _w(420, "0,00", 670),
                    _w(480, "2.012.927,51", 670),
                ]
            ),
            _line(
                [
                    _w(50, "Summe Verbindlichkeiten", 650),
                    _w(240, "20.973.667,08", 650),
                    _w(300, "4.916.973,21", 650),
                    _w(360, "4.000.000,00", 650),
                    _w(420, "12.056.693,87", 650),
                    _w(480, "18.557.222,35", 650),
                ]
            ),
        ],
    )
    report_pg = Page(
        number=75,
        lines=[
            _line(
                [
                    _w(
                        72,
                        "Der folgenden Schuldenübersicht sind die Veränderungen zu entnehmen:",
                        723.8,
                    )
                ]
            ),
            _line(
                [
                    _w(246, "Buchwert", 695.5),
                    _w(310, "Buchwert", 695.5),
                    _w(368, "Abweichung", 695.5),
                    _w(431, "Veränderung", 695.5),
                ]
            ),
            _line([_w(123, "Bilanzposition", 689.7)]),
            _line(
                [
                    _w(243, "31.12.2021", 683.9),
                    _w(307, "31.12.2022", 683.9),
                    _w(385, "2022", 683.9),
                    _w(444, "2022", 683.9),
                    _w(469, "%", 683.9),
                ]
            ),
            _line(
                [
                    _w(74, "Verbindlichkeiten gesamt", 664.5),
                    _w(267, "18.557", 664.5),
                    _w(332, "20.974", 664.5),
                    _w(402, "2.416", 664.5),
                    _w(466, "13,02", 664.5),
                ]
            ),
            _line(
                [
                    _w(74, "davon aus Krediten für Investitionen", 650.0),
                    _w(267, "12.044", 650.0),
                    _w(332, "17.057", 650.0),
                    _w(402, "5.012", 650.0),
                    _w(466, "41,61", 650.0),
                ]
            ),
            _line(
                [
                    _w(74, "davon aus Kassenkrediten", 635.5),
                    _w(273, "4.500", 635.5),
                    _w(337, "1.500", 635.5),
                    _w(399, "-3.000", 635.5),
                    _w(463, "-66,67", 635.5),
                ]
            ),
            _line(
                [
                    _w(74, "davon andere Verbindlichkeiten", 620.9),
                    _w(273, "2.013", 620.9),
                    _w(337, "2.417", 620.9),
                    _w(410, "404", 620.9),
                    _w(466, "20,07", 620.9),
                ]
            ),
        ],
    )
    reading = read_schedules_pages(
        [annex_pg, report_pg],
        document_kind="annual_accounts",
        document_year=2022,
        profile=profile,
    )
    tbl = next(t for t in reading.tables if t.schedule == "debt_overview_report")
    assert tbl.unit_eur == 1000
    assert tbl.check_status in {"exact", "rounding"}
    tot_2022 = next(
        r
        for r in tbl.rows
        if r.row_key == "total_liabilities"
        and r.column_meaning == "stock_at_date"
        and r.as_of_date == "2022-12-31"
    )
    assert tot_2022.amount == Decimal("20974000")
    assert tot_2022.precision_eur == 1000
    chg_2022 = next(
        r for r in tbl.rows if r.row_key == "total_liabilities" and r.column_meaning == "change"
    )
    assert chg_2022.amount == Decimal("2416000")


def test_printed_labels_and_blank_memo_title_come_from_page_not_form_tokens() -> None:
    """Finding 7: Nr. 17 horizontal, Nr. 2, and blank cash_flow_memo use printed page text."""
    profile = get_state_profile("SH")

    # 1. Nr. 17 horizontal: printed column header instead of lower-case form token 'gesamt i'
    cols_x = [60 + i * 32 for i in range(21)]
    nr17_pg = Page(
        number=53,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO-Doppik", 760)]),
            _line(
                [
                    _w(
                        50,
                        "Übersicht über die Gesamtverschuldung der Gemeinde jeweils zum 31. Dezember",
                        740,
                    )
                ]
            ),
            _line(
                [
                    _w(cols_x[1], "Kredite", 725),
                    _w(cols_x[8], "Gesamt", 725),
                    _w(cols_x[8] + 20, "I", 725),
                ]
            ),
            _line(
                [
                    _w(cols_x[1], "§ 95 g GO", 715),
                    _w(cols_x[8], "(Summe Sp. 2-8)", 715),
                ]
            ),
            _line([_w(cols_x[1], "Mio.€", 705), _w(cols_x[9], "€/Ew.", 705)]),
            _line([_w(cols_x[i], str(i + 1), 695) for i in range(21)]),
            _line(
                [
                    _w(cols_x[0], "2020", 675),
                    _w(cols_x[1], "10,00", 675),
                    _w(cols_x[8], "10,00", 675),
                ]
            ),
        ],
    )
    r17 = read_schedules_pages(
        [nr17_pg], document_kind="budget_plan", document_year=2021, profile=profile
    )
    t17 = next(t for t in r17.tables if t.schedule == "total_debt_nr17")
    tot17 = next(r for r in t17.rows if r.row_key == "total_debt_i")
    assert tot17.printed_label != "gesamt i"
    assert "Gesamt" in tot17.printed_label

    # 2. Nr. 2 loans: printed column header instead of year row label ('Ist - 2022')
    nr2_pg = Page(
        number=18,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 2 GemHVO — Verbindlichkeiten aus Krediten", 760)]),
            _line([_w(250, "in T€", 745)]),
            _line(
                [
                    _w(160, "Stand am 01.01.", 730),
                    _w(250, "Zugang", 730),
                    _w(330, "Abgang", 730),
                    _w(410, "Stand am 31.12.", 730),
                ]
            ),
            _line(
                [
                    _w(60, "1", 715),
                    _w(160, "2", 715),
                    _w(250, "3", 715),
                    _w(330, "4", 715),
                    _w(410, "5", 715),
                ]
            ),
            _line(
                [
                    _w(60, "Ist - 2022", 690),
                    _w(160, "12.044", 690),
                    _w(250, "6.000", 690),
                    _w(330, "987", 690),
                    _w(410, "17.057", 690),
                ]
            ),
        ],
    )
    r2 = read_schedules_pages(
        [nr2_pg], document_kind="budget_plan", document_year=2024, profile=profile
    )
    t2 = next(t for t in r2.tables if t.schedule == "loans_nr2")
    closing = next(r for r in t2.rows if r.row_key == "loans_closing")
    assert closing.printed_label == "Stand am 31.12."

    # 3. Blank cash_flow_memo (JA 2025 p. 90 style): printed title from page, no fabricated verbatim notice
    blank_pg = Page(
        number=90,
        lines=[
            _line([_w(57, "Finanzrechnung 2025", 724.3)]),
            _line([_w(274, "Ergebnis", 661.9), _w(393, "Ist-Ergebnis", 661.9)]),
            _line([_w(57, "Nachrichtlich:", 656.4)]),
            _line([_w(277, "in EUR", 615.2), _w(387, "in EUR", 615.2)]),
            _line([_w(57, "Finanzanlagen und Tilgung von Krediten für Investitionen", 598.8)]),
        ],
    )
    r_blank = read_schedules_pages(
        [blank_pg], document_kind="annual_accounts", document_year=2025, profile=profile
    )
    memo = next(t for t in r_blank.tables if t.schedule == "cash_flow_memo")
    assert memo.is_empty_notice is False
    assert memo.check_status == "unchecked"
    assert memo.title == "Finanzrechnung 2025"
    assert memo.empty_notice_text is None
    assert memo.notes


def test_unlabelled_rows_emit_unstated_basis_without_guessing_actual() -> None:
    """Every schedule emits basis='unstated' for unlabelled non-accounts years (never guessed actual)."""
    profile = get_state_profile("SH")
    nr2_pg = Page(
        number=18,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 2 GemHVO — Verbindlichkeiten aus Krediten", 760)]),
            _line([_w(250, "in T€", 745)]),
            _line(
                [
                    _w(160, "Stand am 01.01.", 730),
                    _w(250, "Zugang", 730),
                    _w(330, "Abgang", 730),
                    _w(410, "Stand am 31.12.", 730),
                ]
            ),
            _line(
                [
                    _w(60, "1", 715),
                    _w(160, "2", 715),
                    _w(250, "3", 715),
                    _w(330, "4", 715),
                    _w(410, "5", 715),
                ]
            ),
            _line(
                [
                    _w(60, "2020", 690),
                    _w(160, "12.044", 690),
                    _w(250, "6.000", 690),
                    _w(330, "987", 690),
                    _w(410, "17.057", 690),
                ]
            ),
        ],
    )
    reading = read_schedules_pages(
        [nr2_pg], document_kind="budget_plan", document_year=2025, profile=profile
    )
    t2 = next(t for t in reading.tables if t.schedule == "loans_nr2")
    assert t2.rows
    assert {r.basis for r in t2.rows} == {"unstated"}
    assert all(r.basis_inferred is False for r in t2.rows)


def test_date_cols_table_reads_wrapped_labels_and_marks_missing_total_incomplete() -> None:
    """Finding 2: wrapped labels around numeric lines are read whole; missing required/total rows yield incomplete."""
    profile = get_state_profile("SH")
    wrapped_pg = Page(
        number=66,
        lines=[
            _line([_w(72, "Rücklagenentwicklung", 529)]),
            _line([_w(190, "Buchwert", 507), _w(259, "Buchwert", 507)]),
            _line([_w(111, "in", 501), _w(121, "EUR", 501), _w(484, "+/-", 501)]),
            _line([_w(187, "31.12.2021", 495), _w(256, "31.12.2022", 495)]),
            _line(
                [
                    _w(74, "Allgemeine", 484),
                    _w(127, "Rücklage", 484),
                    _w(187, "6.439.245,00", 484),
                    _w(256, "6.858.536,72", 484),
                    _w(472, "419.291,72", 484),
                ]
            ),
            _line(
                [
                    _w(74, "Ergebnisrücklage", 472),
                    _w(187, "0,00", 472),
                    _w(256, "73.992,66", 472),
                    _w(472, "73.992,66", 472),
                ]
            ),
            _line([_w(74, "vorgetragener", 461)]),
            _line(
                [
                    _w(187, "-183.676,00", 455),
                    _w(256, "-1.499.007,77", 455),
                    _w(472, "-1.315.331,77", 455),
                ]
            ),
            _line([_w(74, "Jahresfehlbetrag", 449)]),
            _line([_w(74, "Jahresüberschuss", 434), _w(160, "/", 434)]),
            _line(
                [
                    _w(187, "-1.359.060,00", 430),
                    _w(256, "986.577,64", 430),
                    _w(472, "2.345.637,64", 430),
                ]
            ),
            _line([_w(74, "Jahresfehlbetrag", 422)]),
            _line(
                [
                    _w(74, "Summe", 411),
                    _w(112, "Eigenkapital", 411),
                    _w(187, "4.896.509,00", 411),
                    _w(256, "6.420.099,25", 411),
                    _w(472, "1.523.590,25", 411),
                ]
            ),
        ],
    )
    r_full = read_schedules_pages(
        [wrapped_pg], document_kind="annual_accounts", document_year=2022, profile=profile
    )
    eq_full = next(t for t in r_full.tables if t.schedule == "equity_reserves_5yr")
    assert {r.row_key for r in eq_full.rows} == {
        "general_reserve",
        "result_reserve",
        "carried_forward_deficit",
        "annual_result",
        "equity_total",
    }
    assert eq_full.check_status == "exact"
    assert any(c.check_kind == "vertical_sum" for c in eq_full.checks)

    # Dropping the declared total row must mark the table `incomplete` with page and key, never `exact`
    missing_total_pg = Page(number=66, lines=wrapped_pg.lines[:-1])
    r_inc = read_schedules_pages(
        [missing_total_pg], document_kind="annual_accounts", document_year=2022, profile=profile
    )
    eq_inc = next(t for t in r_inc.tables if t.schedule == "equity_reserves_5yr")
    assert eq_inc.check_status == "incomplete"
    assert any("equity_total" in p and "66" in p for p in eq_inc.problems)


def test_printed_labels_on_real_geometry_nr2_nr17_and_annex42_and_null_fallback() -> None:
    """Finding 3: clean printed labels on Nr. 2, Nr. 17, annex 4.2; null when header is unsafe."""
    profile = get_state_profile("SH")

    # 1. Nr. 2 with separate title line, subtitle, spanning `Stand am 31.12.`, and `EUR / Ew.` unit row
    nr2_pg = Page(
        number=31,
        lines=[
            _line([_w(97, "§ 6 Abs. 1 Nr. 2 GemHVO", 729)]),
            _line(
                [
                    _w(134, "Übersicht", 700),
                    _w(187, "über", 700),
                    _w(213, "die", 700),
                    _w(231, "Entwicklung", 700),
                    _w(298, "der", 700),
                    _w(318, "Verbindlichkeiten", 700),
                    _w(410, "aus", 700),
                    _w(431, "Krediten", 700),
                ]
            ),
            _line([_w(251, "(ohne", 687), _w(283, "Umschuldung)", 687)]),
            _line([_w(456, "nachrichtl:", 665)]),
            _line(
                [
                    _w(182, "Stand", 659),
                    _w(207, "am", 659),
                    _w(238, "+", 659),
                    _w(245, "Kredit-", 659),
                ]
            ),
            _line(
                [
                    _w(103, "Haushaltsjahre", 653),
                    _w(290, "-", 653),
                    _w(296, "Tilgung", 653),
                    _w(353, "Stand", 653),
                    _w(379, "am", 653),
                    _w(394, "31.12.", 653),
                    _w(455, "Restkredit-", 653),
                ]
            ),
            _line([_w(188, "01.01.", 648), _w(231, "aufnahmen", 648)]),
            _line([_w(446, "ermächtigung", 641)]),
            _line(
                [
                    _w(189, "TEUR", 624),
                    _w(242, "TEUR", 624),
                    _w(295, "TEUR", 624),
                    _w(347, "TEUR", 624),
                    _w(392, "EUR", 624),
                    _w(413, "/", 624),
                    _w(418, "Ew.", 624),
                    _w(464, "TEUR", 624),
                ]
            ),
            _line(
                [
                    _w(133, "1", 612),
                    _w(199, "2", 612),
                    _w(252, "3", 612),
                    _w(304, "4", 612),
                    _w(357, "5", 612),
                    _w(410, "6", 612),
                    _w(474, "7", 612),
                ]
            ),
            _line(
                [
                    _w(97, "Ist - 2024", 598),
                    _w(188, "16.022", 598),
                    _w(246, "3.245", 598),
                    _w(299, "1.108", 598),
                    _w(346, "18.159", 598),
                    _w(404, "1.654", 598),
                    _w(480, "2.567", 598),
                ]
            ),
        ],
    )
    r2 = read_schedules_pages(
        [nr2_pg], document_kind="budget_plan", document_year=2026, profile=profile
    )
    t2 = next(t for t in r2.tables if t.schedule == "loans_nr2")
    l2 = {r.row_key: r.printed_label for r in t2.rows}
    assert l2["loans_closing"] is not None
    assert "Stand am" in l2["loans_closing"] and "31.12." in l2["loans_closing"]
    for lbl in l2.values():
        assert lbl is not None
        assert "TEUR" not in lbl
        assert "Entwicklung" not in lbl and "Verbindlichkeiten" not in lbl

    # 2. Nr. 17 transposed with centered Gesamt I and wrapped Gesamt II across rows 13/14
    nr17_tr = Page(
        number=74,
        lines=[
            _line([_w(87, "§ 6 Abs. 1 Nr. 17 GemHVO", 503)]),
            _line(
                [
                    _w(95, "Haushaltsjahre", 446),
                    _w(348, "2023", 446),
                    _w(395, "2024", 446),
                    _w(441, "2025", 446),
                ]
            ),
            _line(
                [
                    _w(97, "Kredite nach § 85 GO", 432),
                    _w(282, "1", 432),
                    _w(295, "Mio.", 432),
                    _w(314, "EUR", 432),
                    _w(347, "16,02", 432),
                    _w(394, "18,16", 432),
                    _w(441, "21,73", 432),
                ]
            ),
            _line(
                [
                    _w(282, "8", 338),
                    _w(295, "Mio.", 338),
                    _w(314, "EUR", 338),
                    _w(347, "16,02", 338),
                    _w(394, "18,16", 338),
                    _w(441, "21,73", 338),
                ]
            ),
            _line([_w(97, "Gesamt I (Summe Zeilen 1 bis 7)", 332)]),
            _line(
                [
                    _w(282, "9", 324),
                    _w(297, "EUR/Ew", 324),
                    _w(347, "1.460", 324),
                    _w(394, "1.654", 324),
                    _w(441, "1.980", 324),
                ]
            ),
            _line(
                [
                    _w(97, "Gesamt II (Summe Zeilen 1 bis 7", 272),
                    _w(279, "13", 272),
                    _w(295, "Mio.", 272),
                    _w(314, "EUR", 272),
                    _w(347, "16,02", 272),
                    _w(394, "18,16", 272),
                    _w(441, "21,73", 272),
                ]
            ),
            _line(
                [
                    _w(97, "und 10 bis 12)", 258),
                    _w(279, "14", 258),
                    _w(297, "EUR/Ew", 258),
                    _w(347, "1.460", 258),
                    _w(394, "1.654", 258),
                    _w(441, "1.980", 258),
                ]
            ),
        ],
    )
    r17 = read_schedules_pages(
        [nr17_tr], document_kind="budget_plan", document_year=2026, profile=profile
    )
    t17 = next(t for t in r17.tables if t.schedule == "total_debt_nr17")
    l17 = {r.row_key: r.printed_label for r in t17.rows}
    assert l17["total_debt_i"] == "Gesamt I (Summe Zeilen 1 bis 7)"
    assert l17["total_debt_ii"] == "Gesamt II (Summe Zeilen 1 bis 7 und 10 bis 12)"
    assert l17["total_debt_i_per_resident_printed"] is None
    assert l17["total_debt_ii_per_resident_printed"] is None

    # 3. Nr. 17 horizontal with no column header text -> printed_label is None (never raw row_key)
    cols_x = [40 + i * 32 for i in range(16)]
    nr17_no_hdr = Page(
        number=53,
        lines=[
            _line([_w(30, "§ 6 Abs. 1 Nr. 17 GemHVO", 520)]),
            _line([_w(cols_x[1], "Mio.€", 470)]),
            _line([_w(cols_x[i], str(i + 1), 450) for i in range(16)]),
            _line(
                [
                    _w(cols_x[0], "2020", 420),
                    _w(cols_x[1], "10,00", 420),
                    _w(cols_x[8], "10,00", 420),
                    _w(cols_x[13], "10,00", 420),
                    _w(cols_x[15], "0,00", 420),
                ]
            ),
        ],
    )
    r17h = read_schedules_pages(
        [nr17_no_hdr], document_kind="budget_plan", document_year=2021, profile=profile
    )
    t17h = next(t for t in r17h.tables if t.schedule == "total_debt_nr17")
    assert all(r.printed_label is None for r in t17h.rows)

    # 4. Annex 4.2 where label wraps below the numeric line (JA 2025 p. 33 style)
    annex_pg = Page(
        number=33,
        lines=[
            _line([_w(72, "4.2 Verbindlichkeitenspiegel (§ 51 Abs. 3 Nr. 3 GemHVO)", 724)]),
            _line(
                [
                    _w(83, "1", 649),
                    _w(143, "2", 649),
                    _w(224, "3", 649),
                    _w(289, "4", 649),
                    _w(354, "5", 649),
                    _w(420, "6", 649),
                    _w(489, "7", 649),
                ]
            ),
            _line(
                [
                    _w(78, "32", 623),
                    _w(103, "4.2", 623),
                    _w(126, "Verbindlichkeiten", 623),
                    _w(204, "10.000,00", 623),
                    _w(271, "1.000,00", 623),
                    _w(337, "3.000,00", 623),
                    _w(400, "6.000,00", 623),
                    _w(469, "9.500,00", 623),
                ]
            ),
            _line(
                [
                    _w(103, "aus", 612),
                    _w(118, "Krediten", 612),
                    _w(150, "für", 612),
                    _w(161, "Investi-", 612),
                ]
            ),
            _line([_w(103, "tionen", 601)]),
            _line(
                [
                    _w(103, "Summe", 580),
                    _w(204, "10.000,00", 580),
                    _w(271, "1.000,00", 580),
                    _w(337, "3.000,00", 580),
                    _w(400, "6.000,00", 580),
                    _w(469, "9.500,00", 580),
                ]
            ),
        ],
    )
    r_ax = read_schedules_pages(
        [annex_pg], document_kind="annual_accounts", document_year=2025, profile=profile
    )
    t_ax = next(t for t in r_ax.tables if t.schedule == "liabilities_maturity")
    inv_row = next(r for r in t_ax.rows if r.row_key == "investment_loans")
    assert inv_row.printed_label is not None
    assert "Verbindlichkeiten aus Krediten für Investitionen" in inv_row.printed_label


def test_unreadable_coded_block_reports_page_span_with_page_end() -> None:
    """Finding 9: multi-page coded-font blocks expose both page and page_end on ScheduleUnreadable."""
    profile = get_state_profile("SH")
    pages = [
        Page(number=8, lines=[_line([_w(50, "Schlussbilanz 2019", 720)])]),
        Page(number=9, lines=[], unknown=50, repaired=0),
        Page(number=10, lines=[], unknown=50, repaired=0),
        Page(number=11, lines=[], unknown=50, repaired=0),
        Page(number=12, lines=[_line([_w(50, "Anlagenspiegel", 720)])]),
    ]
    reading = read_schedules_pages(
        pages, document_kind="annual_accounts", document_year=2019, profile=profile
    )
    liab_u = next(u for u in reading.unreadable if u.schedule == "liabilities_maturity")
    assert liab_u.page == 9
    assert liab_u.page_end == 11
    assert "im Seitenbereich 9–11" in liab_u.reason
    assert "genaue Seite aus der Textschicht nicht bestimmbar" in liab_u.reason
    assert "auf den Seiten 9–11" not in liab_u.reason


def test_read_tables_isolates_refused_schedule_page_and_keeps_statements_and_other_schedules() -> (
    None
):
    """Review 5 Finding 4: refused schedule page does not abort read_tables; direct call stays strict."""
    from budget_pdf.plans import read_tables

    profile = get_state_profile("SH")
    bad_nr17 = Page(
        number=74,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 760)]),
            _line(
                [
                    _w(60, "Haushaltsjahre", 740),
                    _w(270, "2024", 740),
                    _w(330, "2025", 740),
                    _w(390, "2026", 740),
                ]
            ),
            _line(
                [
                    _w(50, "Kredite nach § 85 GO", 720),
                    _w(190, "in", 720),
                    _w(205, "T", 720),
                    _w(220, "EUR", 720),
                    _w(270, "9.000", 720),
                    _w(330, "10.000", 720),
                    _w(390, "12.000", 720),
                ]
            ),
        ],
    )
    ok_nr4 = Page(
        number=75,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 4 GemHVO", 780)]),
            _line([_w(50, "Übersicht über Rücklagen, Sonderposten und Rückstellungen", 760)]),
            _line([_w(50, "Fehlanzeige", 720)]),
        ],
    )

    with pytest.raises(ValueError, match=r"unit|Tsd"):
        read_schedules_pages(
            [bad_nr17, ok_nr4],
            document_kind="budget_plan",
            document_year=2026,
            profile=profile,
        )

    reading = read_tables(
        [bad_nr17, ok_nr4],
        profile=profile,
        document_kind="budget_plan",
        document_year=2026,
    )
    assert any(t.schedule == "reserves_provisions_nr4" for t in reading.schedules)
    refused = [u for u in reading.schedules_unreadable if u.schedule == "total_debt_nr17"]
    assert len(refused) == 1
    assert refused[0].page == 74
    # Review 1 L10: German reason must not leak raw English exception prose
    assert "unbekannte Geldeinheit" in refused[0].reason
    assert "unknown monetary unit" not in refused[0].reason.lower()
    assert "table on page" not in refused[0].reason.lower()


def test_nr17_glued_footnote_mark_preserves_table_primitives_precision() -> None:
    """Review 1 M2: Nr. 17 cell '9,09*' under Mio.€ has precision_eur == 10_000 (not 1_000)."""
    from budget_pdf.holdings import read_holdings_pages

    profile = get_state_profile("SH")
    nr17_page = Page(
        number=74,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 780)]),
            _line([_w(50, "Darstellung der gesamten Verschuldung", 760)]),
            _line(
                [
                    _w(50, "Bezeichnung", 740),
                    _w(260, "2024", 740),
                    _w(330, "2025", 740),
                    _w(400, "2026", 740),
                ]
            ),
            _line(
                [
                    _w(50, "Kredite nach § 85 GO", 720),
                    _w(170, "1", 720),
                    _w(190, "in", 720),
                    _w(205, "Mio.€", 720),
                    _w(260, "9,09*", 720),
                    _w(330, "10,00", 720),
                    _w(400, "11,00", 720),
                ]
            ),
            _line(
                [
                    _w(50, "Summe (Gesamtverschuldung I)", 700),
                    _w(170, "6", 700),
                    _w(190, "in", 700),
                    _w(205, "Mio.€", 700),
                    _w(260, "9,09", 700),
                    _w(330, "10,00", 700),
                    _w(400, "11,00", 700),
                ]
            ),
            _line([_w(50, "* vorläufiger Wert", 660)]),
        ],
    )
    h_reading = read_holdings_pages(
        [nr17_page],
        document_kind="budget_plan",
        document_year=2026,
        profile=profile,
    )
    marked_facts = [
        f for f in h_reading.facts if f.fiscal_year == 2024 and f.footnote == "vorläufiger Wert"
    ]
    assert marked_facts, h_reading.facts
    assert marked_facts[0].precision_eur == 10_000

    s_reading = read_schedules_pages(
        [nr17_page],
        document_kind="budget_plan",
        document_year=2026,
        profile=profile,
    )
    core_rows = [
        r
        for t in s_reading.tables
        for r in t.rows
        if r.row_key == "core_loans" and r.fiscal_year == 2024
    ]
    assert core_rows
    assert core_rows[0].precision_eur == 10_000


def test_schedule_reader_reads_default_unit_year_offset_and_implicit_unit_candidates_from_form() -> (
    None
):
    """Review 1 L3: schedules.py must take default unit, unlabelled Ist year offset, and implicit T€ candidates from the form."""
    from dataclasses import replace

    sh = get_state_profile("SH")
    nr4_eur = replace(sh.schedule_form("reserves_provisions_nr4"), default_unit_eur=1)
    memo_off1 = replace(sh.schedule_form("cash_flow_memo"), unlabelled_actual_year_offset=-1)
    debt_no_infer = replace(
        sh.schedule_form("debt_overview_report"),
        implicit_unit_candidates_eur=(),
    )
    custom_forms = dict(sh.schedule_forms)
    custom_forms["reserves_provisions_nr4"] = nr4_eur
    custom_forms["cash_flow_memo"] = memo_off1
    custom_forms["debt_overview_report"] = debt_no_infer
    custom_profile = replace(sh, schedule_forms=custom_forms)

    # 1. Nr. 4 without explicit unit header obeys form.default_unit_eur == 1 (not hardcoded 1000)
    nr4_page = Page(
        number=40,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 4 GemHVO", 780)]),
            _line([_w(50, "Übersicht über Rücklagen, Sonderposten und Rückstellungen", 760)]),
            _line(
                [
                    _w(50, "1", 720),
                    _w(110, "2", 720),
                    _w(190, "3", 720),
                    _w(250, "4", 720),
                    _w(310, "5", 720),
                    _w(370, "6", 720),
                ]
            ),
            _line(
                [
                    _w(50, "1.1", 700),
                    _w(90, "Allgemeine Rücklage", 700),
                    _w(190, "500", 700),
                    _w(250, "100", 700),
                    _w(310, "50", 700),
                    _w(370, "550", 700),
                ]
            ),
        ],
    )
    r_nr4 = read_schedules_pages(
        [nr4_page],
        document_kind="budget_plan",
        document_year=2026,
        profile=custom_profile,
    )
    assert r_nr4.tables and r_nr4.tables[0].unit_eur == 1
    assert any(r.amount == Decimal("500") for r in r_nr4.tables[0].rows)

    # 2. Cash-flow memo unlabelled 'Ist' column obeys form.unlabelled_actual_year_offset == -1
    memo_page = Page(
        number=50,
        lines=[
            _line([_w(260, "Ist", 800), _w(340, "Plan", 800)]),
            _line(
                [
                    _w(50, "1", 785),
                    _w(110, "2", 785),
                    _w(180, "3", 785),
                    _w(260, "4", 785),
                    _w(340, "5", 785),
                ]
            ),
            _line([_w(50, "Nachrichtlich: Tilgung von Krediten", 760)]),
            _line(
                [
                    _w(50, "792..5", 720),
                    _w(110, "Ordentliche Tilgung", 720),
                    _w(260, "100", 720),
                    _w(340, "200", 720),
                ]
            ),
        ],
    )
    r_memo = read_schedules_pages(
        [memo_page],
        document_kind="budget_plan",
        document_year=2026,
        profile=custom_profile,
    )
    ist_rows = [r for t in r_memo.tables for r in t.rows if r.basis == "actual"]
    assert ist_rows and ist_rows[0].fiscal_year == 2025

    # 3. Debt overview without explicit unit does NOT rescale by 1000 when implicit_unit_candidates_eur == ()
    annex_page = Page(
        number=30,
        lines=[
            _line([_w(50, "Verbindlichkeitenspiegel zum 31.12.2022", 780)]),
            _line([_w(50, "in EUR", 765)]),
            _line(
                [
                    _w(50, "Art", 740),
                    _w(210, "31.12.2022", 740),
                    _w(290, "bis 1 Jahr", 740),
                    _w(360, "1 bis 5 Jahre", 740),
                    _w(430, "über 5 Jahre", 740),
                ]
            ),
            _line(
                [
                    _w(50, "2. Verbindlichkeiten aus Krediten für Investitionen", 720),
                    _w(210, "18.000.000,00", 720),
                    _w(290, "1.000.000,00", 720),
                    _w(360, "5.000.000,00", 720),
                    _w(430, "12.000.000,00", 720),
                ]
            ),
        ],
    )
    debt_page = Page(
        number=75,
        lines=[
            _line([_w(50, "Schuldenübersicht", 780)]),
            _line(
                [
                    _w(50, "Bilanzposition", 740),
                    _w(210, "31.12.2021", 740),
                    _w(290, "31.12.2022", 740),
                ]
            ),
            _line(
                [
                    _w(50, "Kredite für Investitionen", 720),
                    _w(210, "17.000", 720),
                    _w(290, "18.000", 720),
                ]
            ),
            _line(
                [
                    _w(50, "Verbindlichkeiten gesamt", 700),
                    _w(210, "17.000", 700),
                    _w(290, "18.000", 700),
                ]
            ),
        ],
    )
    r_both = read_schedules_pages(
        [annex_page, debt_page],
        document_kind="annual_accounts",
        document_year=2022,
        profile=custom_profile,
    )
    debt_tbl = next(t for t in r_both.tables if t.schedule == "debt_overview_report")
    assert debt_tbl.unit_eur == 1
    assert any(r.amount == Decimal("18000") for r in debt_tbl.rows)


def test_ve_matrix_supplement_classifies_columns_from_form_tokens_and_separates_change_meaning() -> (
    None
):
    """Review 2 M2: VE supplement columns use form header tokens and separate change meaning."""
    from dataclasses import replace
    from types import MappingProxyType

    profile = get_state_profile("SH")
    # 1. Real SH 1. Nachtrag 2025 layout: year column (pre-supplement) + Nachtrag +/- (change)
    sh_supp_page = Page(
        number=9,
        lines=[
            _line([_w(52, "§ 1 Abs. 2 Nr. 4 GemHVO", 525)]),
            _line([_w(221, "Übersicht über die aus Verpflichtungsermächtigungen", 489)]),
            _line([_w(241, "voraussichtlich fällig werdenden Auszahlungen", 474)]),
            _line([_w(474, "in TEUR", 433)]),
            _line([_w(288, "Nachtrag", 409), _w(393, "Nachtrag", 409)]),
            _line([_w(247, "2026", 403), _w(351, "2027", 403)]),
            _line([_w(304, "+/-", 396), _w(409, "+/-", 396)]),
            _line(
                [
                    _w(139, "1", 379),
                    _w(255, "2", 379),
                    _w(307, "3", 379),
                    _w(360, "4", 379),
                    _w(412, "5", 379),
                ]
            ),
            _line(
                [
                    _w(52, "Haushaltsjahr 2025", 265),
                    _w(253, "7.635", 265),
                    _w(314, "406", 265),
                    _w(358, "4.367", 265),
                    _w(419, "693", 265),
                ]
            ),
            _line(
                [
                    _w(52, "Summe:", 236),
                    _w(253, "7.635", 236),
                    _w(314, "406", 236),
                    _w(358, "4.367", 236),
                    _w(419, "693", 236),
                ]
            ),
        ],
    )
    r_sh = read_schedules_pages(
        [sh_supp_page],
        document_kind="supplementary_budget",
        document_year=2025,
        profile=profile,
    )
    ve_tbl = next(t for t in r_sh.tables if t.schedule == "ve_maturities")
    assert ve_tbl.check_status == "exact"

    prev_2026 = [
        r
        for r in ve_tbl.rows
        if r.row_key == "ve_total" and r.maturity_year == 2026 and r.basis == "supplement_previous"
    ]
    chg_2026 = [
        r
        for r in ve_tbl.rows
        if r.row_key == "ve_total" and r.maturity_year == 2026 and r.basis == "supplement_change"
    ]
    assert len(prev_2026) == 1
    assert prev_2026[0].amount == Decimal("7635000")
    assert prev_2026[0].column_meaning == "maturity_year"
    assert len(chg_2026) == 1
    assert chg_2026[0].amount == Decimal("406000")
    assert chg_2026[0].column_meaning == "change"

    # 2. Custom 3-column supplement form (bisher / delta / geändert) classified purely by form tokens
    sh_ve = profile.schedule_form("ve_maturities")
    custom_ve = replace(
        sh_ve,
        supplement_heading_tokens=("änderung",),
        supplement_previous_tokens=("alt",),
        supplement_change_tokens=("delta",),
        supplement_new_tokens=("geändert",),
    )
    custom_profile = replace(
        profile,
        schedule_forms=MappingProxyType({"ve_maturities": custom_ve}),
    )
    custom_page = Page(
        number=4,
        lines=[
            _line([_w(52, "§ 1 Abs. 2 Nr. 4 GemHVO", 525)]),
            _line([_w(400, "in TEUR", 450)]),
            _line([_w(240, "2026", 420), _w(420, "2027", 420)]),
            _line(
                [
                    _w(220, "Alt", 405),
                    _w(280, "Delta", 405),
                    _w(340, "Geändert", 405),
                    _w(400, "Alt", 405),
                    _w(460, "Delta", 405),
                    _w(520, "Geändert", 405),
                ]
            ),
            _line(
                [
                    _w(100, "1", 385),
                    _w(225, "2", 385),
                    _w(285, "3", 385),
                    _w(345, "4", 385),
                    _w(405, "5", 385),
                    _w(465, "6", 385),
                    _w(525, "7", 385),
                ]
            ),
            _line(
                [
                    _w(52, "Summe:", 340),
                    _w(220, "100", 340),
                    _w(280, "25", 340),
                    _w(340, "125", 340),
                    _w(400, "200", 340),
                    _w(460, "50", 340),
                    _w(520, "250", 340),
                ]
            ),
        ],
    )
    r_custom = read_schedules_pages(
        [custom_page],
        document_kind="supplementary_budget",
        document_year=2025,
        profile=custom_profile,
    )
    c_tbl = next(t for t in r_custom.tables if t.schedule == "ve_maturities")
    by_basis = {
        (r.maturity_year, r.basis): (r.column_meaning, r.amount)
        for r in c_tbl.rows
        if r.row_key == "ve_total"
    }
    assert by_basis[(2026, "supplement_previous")] == ("maturity_year", Decimal("100000"))
    assert by_basis[(2026, "supplement_change")] == ("change", Decimal("25000"))
    assert by_basis[(2026, "supplement_new")] == ("maturity_year", Decimal("125000"))
    assert by_basis[(2027, "supplement_previous")] == ("maturity_year", Decimal("200000"))
    assert by_basis[(2027, "supplement_change")] == ("change", Decimal("50000"))
    assert by_basis[(2027, "supplement_new")] == ("maturity_year", Decimal("250000"))


def test_nr17_does_not_hardcode_million_default_when_form_omits_default_unit() -> None:
    """Review 2 L3: Nr. 17 reader must not default to 1_000_000 when form.default_unit_eur is None."""
    from dataclasses import replace

    sh_nr17 = get_state_profile("SH").schedule_form("total_debt_nr17")
    form_no_default = replace(sh_nr17, default_unit_eur=None)

    # Horizontal layout (columns 1..14) with no printed monetary unit header
    col_xs = [60 + i * 32 for i in range(14)]
    horizontal_page = Page(
        number=70,
        lines=[
            _line([_w(50, "Nr. 17 Übersicht über die Gesamtverschuldung", 760)]),
            _line([_w(col_xs[i], str(i + 1), 720) for i in range(14)]),
            _line(
                [
                    _w(col_xs[0], "2024", 690),
                    _w(col_xs[1], "15", 690),
                    _w(col_xs[8], "15", 690),
                    _w(col_xs[13], "15", 690),
                ]
            ),
        ],
    )
    rows, _checks, unit_eur, _footnotes = parse_nr17_schedule_page(
        horizontal_page,
        start_idx=0,
        document_kind="budget_plan",
        document_year=2024,
        form=form_no_default,
    )
    assert unit_eur == 1
    core_2024 = next(r for r in rows if r.row_key == "core_loans" and r.fiscal_year == 2024)
    assert core_2024.amount == Decimal("15")


def test_refusal_reasons_use_typed_schedule_refusal_error_without_english_string_matching() -> None:
    """Review 2 L6: parser refusals carry typed reason_code and German detail_de."""
    from budget_pdf.schedules import _format_refusal_reason_de
    from malenter.schedule_reading import ScheduleRefusalError

    profile = get_state_profile("SH")
    nr17_form = profile.schedule_form("total_debt_nr17")

    # 1. Unknown unit raises ScheduleRefusalError with reason_code='unknown_unit'
    bad_unit_page = Page(
        number=12,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 2 GemHVO", 760)]),
            _line([_w(50, "in Mrd. EUR", 740)]),
            _line(
                [
                    _w(50, "1", 710),
                    _w(150, "2", 710),
                    _w(220, "3", 710),
                    _w(290, "4", 710),
                    _w(360, "5", 710),
                ]
            ),
        ],
    )
    with pytest.raises(ScheduleRefusalError) as exc_unit:
        read_schedules_pages(
            [bad_unit_page],
            document_kind="budget_plan",
            document_year=2025,
            profile=profile,
            tolerant=False,
        )
    assert exc_unit.value.reason_code == "unknown_unit"
    assert "mrd. eur" in exc_unit.value.detail_de.lower()

    # 2. Conflicting units raises ScheduleRefusalError with reason_code='conflicting_units'
    mixed_unit_page = Page(
        number=13,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 2 GemHVO", 760)]),
            _line([_w(50, "in TEUR", 740), _w(200, "in Mio. EUR", 740)]),
            _line(
                [
                    _w(50, "1", 710),
                    _w(150, "2", 710),
                    _w(220, "3", 710),
                    _w(290, "4", 710),
                    _w(360, "5", 710),
                ]
            ),
        ],
    )
    with pytest.raises(ScheduleRefusalError) as exc_mix:
        read_schedules_pages(
            [mixed_unit_page],
            document_kind="budget_plan",
            document_year=2025,
            profile=profile,
            tolerant=False,
        )
    assert exc_mix.value.reason_code == "conflicting_units"
    assert "widersprüchliche Geldeinheiten" in exc_mix.value.detail_de

    # 3. Transposed Nr. 17 numeric row without row number/unit raises ScheduleRefusalError
    bad_row_page = Page(
        number=71,
        lines=[
            _line([_w(50, "Nr. 17 Übersicht über die Gesamtverschuldung", 760)]),
            _line([_w(240, "2022", 720), _w(300, "2023", 720), _w(360, "2024", 720)]),
            _line(
                [
                    _w(50, "Unbekannte Zeile ohne Nummer", 690),
                    _w(240, "1,20", 690),
                    _w(300, "1,40", 690),
                    _w(360, "1,50", 690),
                ]
            ),
        ],
    )
    with pytest.raises(ScheduleRefusalError) as exc_row:
        parse_nr17_schedule_page(
            bad_row_page,
            start_idx=0,
            document_kind="budget_plan",
            document_year=2024,
            form=nr17_form,
        )
    assert exc_row.value.reason_code == "missing_row_unit"
    assert "Datenzeile ohne Zeilennummer" in exc_row.value.detail_de

    # 4. Formatter reads detail_de directly and does NOT parse English prose from plain ValueError
    typed_exc = ScheduleRefusalError(
        "opaque internal text",
        reason_code="custom_refusal",
        detail_de="benutzerdefinierte deutsche Begründung.",
    )
    assert (
        _format_refusal_reason_de("§ 6 Abs. 1 Nr. 2 GemHVO SH", 9, typed_exc)
        == "§ 6 Abs. 1 Nr. 2 GemHVO SH auf Seite 9 nicht lesbar: benutzerdefinierte deutsche Begründung."
    )
    plain_exc = ValueError("unknown monetary unit 'X' with duplicate stray cells")
    plain_msg = _format_refusal_reason_de("§ 6 Abs. 1 Nr. 2 GemHVO SH", 9, plain_exc)
    assert "unbekannte Geldeinheit" not in plain_msg
    assert "Tabellenstruktur konnte nicht eindeutig geprüft werden." in plain_msg


def test_non_nr17_layouts_refuse_garbled_stray_or_duplicate_cells_and_flag_missing_rollforward() -> (
    None
):
    """Review 3 M1: non-Nr.17 layouts must not silently drop numeric tokens or unchecked rollforwards."""
    from malenter.schedule_reading import ScheduleRefusalError

    profile = get_state_profile("SH")
    nr2_header = [
        _line([_w(50, "§ 6 Abs. 1 Nr. 2 GemHVO", 760)]),
        _line([_w(50, "in TEUR", 740)]),
        _line(
            [
                _w(50, "1", 710),
                _w(160, "2", 710),
                _w(230, "3", 710),
                _w(300, "4", 710),
                _w(370, "5", 710),
                _w(440, "6", 710),
                _w(510, "7", 710),
            ]
        ),
        _line(
            [
                _w(50, "Ist 2023", 680),
                _w(160, "10.000", 680),
                _w(230, "2.000", 680),
                _w(300, "1.000", 680),
                _w(370, "11.000", 680),
            ]
        ),
    ]

    # 1. Garbled numeric cell (`14.0O0`) raises ScheduleRefusalError(unparseable_cell)
    garbled_page = Page(
        number=31,
        lines=[
            *nr2_header,
            _line(
                [
                    _w(50, "Soll 2024", 660),
                    _w(160, "11.000", 660),
                    _w(230, "4.000", 660),
                    _w(300, "1.000", 660),
                    _w(370, "14.0O0", 660),
                ]
            ),
        ],
    )
    with pytest.raises(ScheduleRefusalError) as exc_garb:
        read_schedules_pages(
            [garbled_page],
            document_kind="budget_plan",
            document_year=2024,
            profile=profile,
            tolerant=False,
        )
    assert exc_garb.value.reason_code == "unparseable_cell"

    # 2. Duplicate numeric token in one column (`1` and `251,8` split across gap) refuses
    dup_page = Page(
        number=31,
        lines=[
            *nr2_header,
            _line(
                [
                    _w(50, "Soll 2024", 660),
                    _w(160, "11.000", 660),
                    _w(230, "4.000", 660),
                    _w(300, "1.000", 660),
                    _w(370, "14.000", 660),
                    _w(498, "1", 660, width=5.0),
                    _w(512, "251,8", 660, width=22.0),
                ]
            ),
        ],
    )
    with pytest.raises(ScheduleRefusalError) as exc_dup:
        read_schedules_pages(
            [dup_page],
            document_kind="budget_plan",
            document_year=2024,
            profile=profile,
            tolerant=False,
        )
    assert exc_dup.value.reason_code == "duplicate_cell"

    # 3. Stray numeric token outside every column anchor refuses
    stray_page = Page(
        number=31,
        lines=[
            *nr2_header,
            _line(
                [
                    _w(50, "Soll 2024", 660),
                    _w(160, "11.000", 660),
                    _w(230, "4.000", 660),
                    _w(300, "1.000", 660),
                    _w(370, "14.000", 660),
                    _w(620, "999", 660),
                ]
            ),
        ],
    )
    with pytest.raises(ScheduleRefusalError) as exc_stray:
        read_schedules_pages(
            [stray_page],
            document_kind="budget_plan",
            document_year=2024,
            profile=profile,
            tolerant=False,
        )
    assert exc_stray.value.reason_code == "stray_cell"

    # 4. Populated year row missing its closing_stock cell marks the table incomplete (never exact)
    missing_cell_page = Page(
        number=31,
        lines=[
            *nr2_header,
            _line(
                [
                    _w(50, "Soll 2024", 660),
                    _w(160, "11.000", 660),
                    _w(230, "4.000", 660),
                    _w(300, "1.000", 660),
                ]
            ),
        ],
    )
    r_missing = read_schedules_pages(
        [missing_cell_page],
        document_kind="budget_plan",
        document_year=2024,
        profile=profile,
        tolerant=False,
    )
    tbl_missing = next(t for t in r_missing.tables if t.schedule == "loans_nr2")
    assert tbl_missing.check_status == "incomplete"
    assert tbl_missing.problems


def test_glyph_repaired_page_without_sum_proof_is_listed_unreadable() -> None:
    """Review 3 M2: glyph-repaired/decoded pages are accepted only when recomputed sums prove them."""
    profile = get_state_profile("SH")

    # 1. Repaired cash_flow_memo page with no recomputed sums -> unreadable, NOT accepted table
    repaired_memo = Page(
        number=101,
        repaired=2454,
        lines=[
            _line([_w(280, "Ansatz", 750), _w(360, "Ansatz", 750)]),
            _line([_w(280, "2025", 735), _w(360, "2026", 735)]),
            _line(
                [
                    _w(70, "1", 720),
                    _w(100, "2", 720),
                    _w(160, "3", 720),
                    _w(280, "4", 720),
                    _w(360, "5", 720),
                ]
            ),
            _line([_w(120, "Nachrichtlich:", 700)]),
            _line([_w(120, "Tilgung von Krediten für Investitionen", 685)]),
            _line(
                [
                    _w(70, "792..5", 665),
                    _w(120, "Tilgung von Krediten für Investitionen", 665),
                    _w(280, "0", 665),
                    _w(360, "0", 665),
                ]
            ),
        ],
    )
    r_memo = read_schedules_pages(
        [repaired_memo],
        document_kind="budget_plan",
        document_year=2026,
        profile=profile,
    )
    assert not [t for t in r_memo.tables if t.schedule == "cash_flow_memo"]
    assert any(u.schedule == "cash_flow_memo" and u.page == 101 for u in r_memo.unreadable)

    # 2. Repaired Nr. 2 page WITH exact roll-forward sums IS accepted
    repaired_nr2 = Page(
        number=31,
        repaired=120,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 2 GemHVO", 760)]),
            _line([_w(50, "in TEUR", 740)]),
            _line(
                [
                    _w(50, "1", 710),
                    _w(160, "2", 710),
                    _w(230, "3", 710),
                    _w(300, "4", 710),
                    _w(370, "5", 710),
                ]
            ),
            _line(
                [
                    _w(50, "Ist 2024", 680),
                    _w(160, "10.000", 680),
                    _w(230, "2.000", 680),
                    _w(300, "1.000", 680),
                    _w(370, "11.000", 680),
                ]
            ),
        ],
    )
    r_nr2 = read_schedules_pages(
        [repaired_nr2],
        document_kind="budget_plan",
        document_year=2026,
        profile=profile,
    )
    nr2_tbl = next(t for t in r_nr2.tables if t.schedule == "loans_nr2")
    assert nr2_tbl.check_status == "exact"


def test_nr4_row_2_4_matches_own_key_and_3_10_keeps_full_wrapped_label() -> None:
    """Review 3 L1 + L7: Nr. 4 row 2.4 maps to special_items_non_amortisable; 3.10 keeps full wrapped label."""
    profile = get_state_profile("SH")
    page = Page(
        number=32,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 4 GemHVO", 760)]),
            _line(
                [_w(50, "Stand der Sonderrücklage, der Sonderposten und der Rückstellungen", 740)]
            ),
            _line([_w(250, "in TEUR", 720)]),
            _line(
                [
                    _w(50, "1", 700),
                    _w(120, "2", 700),
                    _w(250, "3", 700),
                    _w(300, "4", 700),
                    _w(350, "5", 700),
                    _w(400, "6", 700),
                    _w(450, "7", 700),
                    _w(500, "8", 700),
                ]
            ),
            _line(
                [
                    _w(50, "2.3", 660),
                    _w(80, "aufzulösende Beiträge", 660),
                    _w(250, "100", 660),
                    _w(300, "100", 660),
                    _w(350, "100", 660),
                    _w(400, "0", 660),
                    _w(450, "10", 660),
                    _w(500, "90", 660),
                ]
            ),
            _line(
                [
                    _w(50, "2.4", 640),
                    _w(80, "nicht aufzulösende Beiträge", 640),
                    _w(250, "50", 640),
                    _w(300, "50", 640),
                    _w(350, "50", 640),
                    _w(400, "5", 640),
                    _w(450, "0", 640),
                    _w(500, "55", 640),
                ]
            ),
            _line([_w(80, "Rückstellungen für", 590)]),
            _line([_w(80, "Verbindlichkeiten für im", 579)]),
            _line([_w(80, "Haushaltsjahr empfangene", 568)]),
            _line(
                [
                    _w(50, "3.10", 557),
                    _w(80, "Lieferungen und Leistungen, für", 557),
                    _w(250, "100", 557),
                    _w(300, "218", 557),
                    _w(350, "0", 557),
                    _w(400, "0", 557),
                    _w(450, "0", 557),
                    _w(500, "0", 557),
                ]
            ),
            _line([_w(80, "die keine Rechnung vorliegt und", 546)]),
            _line([_w(80, "der Rechnungsbetrag nicht", 535)]),
            _line([_w(80, "bekannt ist", 524)]),
            _line(
                [
                    _w(50, "3.11", 511),
                    _w(80, "Sonstige Rückstellungen", 511),
                    _w(250, "0", 511),
                    _w(300, "0", 511),
                    _w(350, "0", 511),
                    _w(400, "0", 511),
                    _w(450, "0", 511),
                    _w(500, "0", 511),
                ]
            ),
        ],
    )
    reading = read_schedules_pages(
        [page], document_kind="budget_plan", document_year=2026, profile=profile
    )
    nr4 = next(t for t in reading.tables if t.schedule == "reserves_provisions_nr4")
    keys = {r.row_key for r in nr4.rows}
    assert "special_items_contributions" in keys
    assert "special_items_contributions_non_dissolving" in keys
    row_310 = next(r for r in nr4.rows if r.row_key == "provisions_outstanding_invoices")
    assert row_310.printed_label is not None
    assert "Rückstellungen für" in row_310.printed_label
    assert "bekannt ist" in row_310.printed_label


def test_tolerant_propagates_non_refusal_value_error_ve_memo_and_nr2_labels_and_basis_inferred(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 3 L2, L7, L11: tolerant catches only ScheduleRefusalError; VE/Nr.2 labels; basis_inferred."""
    import budget_pdf.schedules as sched_mod

    profile = get_state_profile("SH")

    # Annual accounts print no 'Ist': their figures are actual by the kind of document, not inferred
    nr17_form = profile.schedule_form("total_debt_nr17")
    basis, inferred = sched_mod._infer_basis(
        "2025", 2025, 2025, nr17_form, document_kind="annual_accounts"
    )
    assert basis == "actual"
    assert inferred is False

    # L7: Nr. 2 col 6 per-resident column distinguishes itself from col 5 ('EUR / Ew.')
    nr2_page = Page(
        number=31,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 2 GemHVO", 760)]),
            _line(
                [
                    _w(181, "Stand", 658),
                    _w(207, "am", 658),
                    _w(237, "+", 658),
                    _w(245, "Kredit-", 658),
                ]
            ),
            _line(
                [
                    _w(102, "Haushaltsjahre", 652),
                    _w(290, "-", 652),
                    _w(295, "Tilgung", 652),
                    _w(352, "Stand", 652),
                    _w(378, "am", 652),
                    _w(393, "31.12.", 652),
                ]
            ),
            _line(
                [
                    _w(188, "TEUR", 623),
                    _w(241, "TEUR", 623),
                    _w(294, "TEUR", 623),
                    _w(347, "TEUR", 623),
                    _w(391, "EUR", 623),
                    _w(412, "/", 623),
                    _w(417, "Ew.", 623),
                ]
            ),
            _line(
                [
                    _w(132, "1", 612),
                    _w(198, "2", 612),
                    _w(251, "3", 612),
                    _w(304, "4", 612),
                    _w(357, "5", 612),
                    _w(410, "6", 612),
                ]
            ),
            _line(
                [
                    _w(102, "Ist 2024", 590),
                    _w(190, "10.000", 590),
                    _w(245, "2.000", 590),
                    _w(298, "1.000", 590),
                    _w(350, "11.000", 590),
                    _w(402, "1.050", 590),
                ]
            ),
        ],
    )
    r_nr2 = read_schedules_pages(
        [nr2_page], document_kind="budget_plan", document_year=2026, profile=profile
    )
    nr2_tbl = next(t for t in r_nr2.tables if t.schedule == "loans_nr2")
    per_res_row = next(r for r in nr2_tbl.rows if r.row_key == "loans_per_resident_printed")
    assert per_res_row.printed_label is not None
    assert "EUR / Ew." in per_res_row.printed_label

    # L7: VE memo row appends trailing continuation line ('Kreditaufnahmen (ohne Umschuldungskredite)')
    ve_page = Page(
        number=11,
        lines=[
            _line([_w(50, "§ 1 Abs. 2 Nr. 4 GemHVO", 723)]),
            _line([_w(400, "in TEUR", 639)]),
            _line([_w(250, "2027", 615), _w(350, "2028", 615)]),
            _line([_w(100, "1", 597), _w(255, "2", 597), _w(355, "3", 597)]),
            _line([_w(50, "Summe:", 466), _w(250, "7.729", 466), _w(350, "100", 466)]),
            _line([_w(50, "Nachrichtlich:", 445)]),
            _line(
                [
                    _w(50, "In der mittelfristigen Finanzplanung vorgesehene", 435),
                    _w(250, "7.520", 435),
                    _w(350, "17.301", 435),
                ]
            ),
            _line([_w(50, "Kreditaufnahmen (ohne Umschuldungskredite)", 426)]),
        ],
    )
    r_ve = read_schedules_pages(
        [ve_page], document_kind="supplementary_budget", document_year=2026, profile=profile
    )
    ve_tbl = next(t for t in r_ve.tables if t.schedule == "ve_maturities")
    memo_row = next(r for r in ve_tbl.rows if r.row_key == "memo_planned_borrowing")
    assert memo_row.printed_label is not None
    assert "Kreditaufnahmen (ohne Umschuldungskredite)" in memo_row.printed_label

    # L2b: VE change-only supplement page with memo row must not raise KeyError on col_meta[ckey]
    ve_chg_only = Page(
        number=12,
        lines=[
            _line([_w(50, "§ 1 Abs. 2 Nr. 4 GemHVO", 723)]),
            _line([_w(400, "in TEUR", 639)]),
            _line([_w(250, "2027", 615), _w(350, "2028", 615)]),
            _line([_w(250, "Nachtrag +/-", 605), _w(350, "Nachtrag +/-", 605)]),
            _line([_w(100, "1", 590), _w(255, "2", 590), _w(355, "3", 590)]),
            _line([_w(50, "Summe:", 466), _w(250, "406", 466), _w(350, "693", 466)]),
            _line([_w(50, "Nachrichtlich:", 445)]),
            _line([_w(50, "Kreditaufnahmen", 435), _w(250, "7.520", 435), _w(350, "17.301", 435)]),
        ],
    )
    r_ve_chg = read_schedules_pages(
        [ve_chg_only], document_kind="supplementary_budget", document_year=2026, profile=profile
    )
    assert any(t.schedule == "ve_maturities" for t in r_ve_chg.tables)

    # L2a: tolerant=True catches ScheduleRefusalError ONLY; a programming ValueError propagates!
    def _boom(*_a: object, **_kw: object) -> object:
        raise ValueError("internal bug: unexpected parse failure")

    monkeypatch.setattr(sched_mod, "_parse_year_rows_numbered_cols", _boom)
    with pytest.raises(ValueError, match="internal bug"):
        read_schedules_pages(
            [nr2_page],
            document_kind="budget_plan",
            document_year=2026,
            profile=profile,
            tolerant=True,
        )
