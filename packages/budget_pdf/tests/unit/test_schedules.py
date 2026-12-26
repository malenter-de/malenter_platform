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
    assert memo.is_empty_notice is True
    assert memo.pages == (90,)
    assert memo.check_status == "empty_notice"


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
