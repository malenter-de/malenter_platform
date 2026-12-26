"""Unit tests for the pure statutory holdings overview PDF reader."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import fields, replace
from decimal import Decimal
from pathlib import Path

import pytest

from budget_pdf import text as budget_pdf_text
from budget_pdf.holdings import read_holdings_overviews, read_holdings_pages
from budget_pdf.text import Line, Page, Word
from haushaltsrecht import SCHLESWIG_HOLSTEIN, HoldingsOverviewForm

pytestmark = pytest.mark.unit


def _w(x0: float, text: str, y: float, *, width: float | None = None, height: float = 9.0) -> Word:
    w = width if width is not None else max(4.0, 4.5 * len(text))
    return Word(text, x0, x0 + w, y, y + height)


def _line(words: list[Word]) -> Line:
    return Line(words)


def test_nr13_and_annex44_wrapped_names_superscript_and_share_check() -> None:
    """Annex 4.4 reads capital, share, payments, actual result, skips superscript footnote."""
    lines = [
        _line([_w(72, "4.4", 720), _w(90, "Übersicht über die Sondervermögen", 720)]),
        _line([_w(74, "Name", 650), _w(210, "Stammkapital", 650), _w(435, "Jahresergebnis1", 650)]),
        _line([_w(324, "2022", 635), _w(361, "2023", 635), _w(397, "2024", 635)]),
        _line([_w(434, "Jahr", 629), _w(461, "in", 629), _w(474, "TEUR", 629)]),
        _line(
            [
                _w(138, "1", 611),
                _w(223, "2", 611),
                _w(259, "3", 611),
                _w(295, "4", 611),
                _w(331, "5", 611),
                _w(367, "6", 611),
                _w(403, "7", 611),
                _w(476, "8", 611),
            ]
        ),
        _line([_w(74, "I.", 598), _w(84, "Sondervermögen", 598)]),
        # Dissolved enterprise with superscript `2` footnote in col 7 (must NOT become 2000 EUR!)
        _line(
            [
                _w(74, "1)", 585),
                _w(84, "Badebetrieb", 585),
                _w(238, "-", 585),
                _w(275, "-", 585),
                _w(311, "-", 585),
                _w(334, "-306", 585),
                _w(370, "-135", 585),
                Word("2", 419.0, 422.0, 589.5, 595.5),  # superscript footnote!
                _w(440, "2023", 585),
                _w(478, "-134", 585),
            ]
        ),
        _line([_w(74, "III.", 550), _w(90, "Gesellschaften", 550)]),
        _line([_w(74, "1)", 534), _w(84, "Nordsee-Wohnungs-", 534)]),
        _line(
            [
                _w(222, "2.500", 528),
                _w(263, "1.000", 528),
                _w(292, "40,00%", 528),
                _w(335, "12,5", 528),
                _w(371, "15,0", 528),
                _w(407, "18,0", 528),
                _w(440, "2023", 528),
                _w(475, "420", 528),
            ]
        ),
        _line([_w(74, "gesellschaft", 522), _w(135, "mbH", 522)]),
    ]
    reading = read_holdings_pages(
        [Page(number=38, lines=lines)],
        document_kind="annual_accounts",
        document_year=2024,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert reading.pages == 1
    assert reading.skipped == ()
    by_key = {(f.printed_name, f.fiscal_year, f.metric, f.basis): f.value for f in reading.facts}
    # Superscript footnote `2` was skipped, so no 2024 holder_payment for Badebetrieb
    assert ("Badebetrieb", 2024, "holder_payment", "actual") not in by_key
    assert by_key[("Badebetrieb", 2023, "holder_payment", "actual")] == Decimal("-135000")
    assert by_key[("Badebetrieb", 2023, "result", "actual")] == Decimal("-134000")
    # Hyphenated wrapped name joined properly
    org = "Nordsee-Wohnungsgesellschaft mbH"
    assert by_key[(org, 2024, "capital", "actual")] == Decimal("2500000")
    assert by_key[(org, 2024, "holder_capital", "actual")] == Decimal("1000000")
    assert by_key[(org, 2024, "share_pct", "actual")] == Decimal("40")
    assert by_key[(org, 2023, "result", "actual")] == Decimal("420000")
    assert len(reading.sum_checks) == 1
    assert reading.sum_checks[0].check_kind == "share_capital"
    assert reading.sum_checks[0].status == "exact"


def test_nr14_matrix_handles_adjacent_headers_and_result_signs() -> None:
    """Nr. 14 matrix splits adjacent columns, negates positive deficits, keeps signed surplus."""
    lines = [
        _line(
            [
                _w(50, "§", 760),
                _w(60, "6", 760),
                _w(70, "Abs.", 760),
                _w(90, "1", 760),
                _w(100, "Nr.", 760),
                _w(115, "14", 760),
                _w(130, "GemHVO", 760),
            ]
        ),
        _line([_w(140, "Übersicht über die Finanzlage", 730)]),
        _line([_w(270, "in", 715), _w(285, "TEUR", 715)]),
        _line(
            [
                Word("Stadtwerke", 369.0, 429.0, 700.0, 709.0),
                Word("Stadtwerke", 430.0, 490.0, 700.0, 709.0),
            ]
        ),
        _line(
            [
                _w(60, "lfd-Nr", 694),
                Word("Badebetrieb", 313.0, 364.0, 694.0, 703.0),
                Word("Tourismus", 494.0, 522.0, 694.0, 703.0),
                Word("GmbH", 525.0, 545.0, 694.0, 703.0),
            ]
        ),
        _line(
            [
                Word("AöR", 389.0, 406.0, 688.0, 697.0),
                Word("GmbH", 447.0, 471.0, 688.0, 697.0),
            ]
        ),
        _line(
            [
                _w(70, "2.", 660),
                _w(100, "einen Jahresüberschuss 2025", 660),
                Word("110", 412, 426, 660, 669),
                Word("-38", 525, 541, 660, 669),
            ]
        ),
        _line(
            [
                _w(70, "3.", 640),
                _w(100, "einen Jahresfehlbetrag 2025 (Plan)", 640),
                Word("374*", 347, 366, 640, 649),
                Word("0", 477, 487, 640, 649),
            ]
        ),
        _line(
            [
                _w(70, "4.", 620),
                _w(100, "Eigenkapital Ende 2023", 620),
                Word("907", 351, 365, 620, 629),
                Word("2.175", 407, 426, 620, 629),
                Word("66", 477, 487, 620, 629),
            ]
        ),
        _line(
            [
                _w(70, "8.", 600),
                _w(100, "eine Verschuldung Anfang 2025", 600),
                Word("467", 351, 365, 600, 609),
                Word("4.811", 407, 426, 600, 609),
            ]
        ),
    ]
    reading = read_holdings_pages(
        [Page(number=50, lines=lines)],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    by_key = {(f.printed_name, f.fiscal_year, f.metric, f.basis): f.value for f in reading.facts}
    assert by_key[("Stadtwerke AöR", 2025, "result", "plan")] == Decimal("110000")
    assert by_key[("Tourismus GmbH", 2025, "result", "plan")] == Decimal("-38000")
    assert by_key[("Badebetrieb", 2025, "result", "plan")] == Decimal("-374000")
    assert by_key[("Badebetrieb", 2023, "equity", "actual")] == Decimal("907000")
    assert by_key[("Stadtwerke GmbH", 2023, "equity", "actual")] == Decimal("66000")
    # Opening 2025 debt maps to fiscal_year 2024 (end of previous year)
    assert by_key[("Stadtwerke AöR", 2024, "loans", "plan")] == Decimal("4811000")


def test_nr15_rollforward_subtable_exact_and_failed_check() -> None:
    """Nr. 15 Layout 1 recomputes opening + borrowing - repayment == closing."""
    lines = [
        _line([_w(80, "§ 6 Abs. 1 Nr. 15 GemHVO", 738)]),
        _line([_w(80, "1.) Stadtwerke AöR", 711)]),
        _line([_w(120, "Übersicht über die Entwicklung der Verbindlichkeiten aus Krediten", 683)]),
        _line(
            [
                _w(112, "1", 571),
                _w(184, "2", 571),
                _w(257, "3", 571),
                _w(330, "4", 571),
                _w(403, "5", 571),
                _w(475, "7", 571),
            ]
        ),
        # Exact: 1000 + 250 - 100 = 1150
        _line(
            [
                _w(80, "Ist", 554),
                _w(95, "-", 554),
                _w(105, "2022", 554),
                _w(184, "1.000", 554),
                _w(257, "250", 554),
                _w(330, "100", 554),
                _w(403, "1.150", 554),
            ]
        ),
        # Broken printed closing: 1150 + 0 - 100 = 1050, printed 1200 -> failed!
        _line(
            [
                _w(80, "Soll", 537),
                _w(95, "-", 537),
                _w(105, "2023", 537),
                _w(184, "1.150", 537),
                _w(257, "0", 537),
                _w(330, "100", 537),
                _w(403, "1.200", 537),
            ]
        ),
    ]
    reading = read_holdings_pages(
        [Page(number=64, lines=lines)],
        document_kind="budget_plan",
        document_year=2023,
        profile=SCHLESWIG_HOLSTEIN,
    )
    checks_by_year = {c.fiscal_year: c for c in reading.sum_checks}
    assert checks_by_year[2022].status == "exact"
    assert checks_by_year[2023].status == "failed"
    assert checks_by_year[2023].printed_value == Decimal("1200000")
    assert checks_by_year[2023].computed_value == Decimal("1050000")


def test_nr17_transposed_and_raster_skipped_page() -> None:
    """Nr. 17 transposed checks Gesamt I/II sums and raster-only adjacent pages are recorded skipped."""
    nr17_lines = [
        _line([_w(52, "§ 6 Abs. 1 Nr. 17 GemHVO", 515)]),
        _line([_w(140, "Übersicht über die Gesamtverschuldung der Gemeinde", 489)]),
        _line(
            [
                _w(77, "Haushaltsjahre", 456),
                _w(317, "2024", 456),
                _w(365, "2025", 456),
                _w(412, "2026", 456),
            ]
        ),
        _line(
            [
                _w(61, "Kredite nach § 85 GO", 442),
                _w(250, "1", 442),
                _w(263, "Mio.", 442),
                _w(283, "EUR", 442),
                _w(317, "10,00", 442),
                _w(365, "12,00", 442),
                _w(412, "14,00", 442),
            ]
        ),
        _line(
            [
                _w(61, "Kassenkredite nach § 87 GO", 429),
                _w(250, "2", 429),
                _w(263, "Mio.", 429),
                _w(283, "EUR", 429),
                _w(317, "1,00", 429),
                _w(365, "0,50", 429),
                _w(412, "0,00", 429),
            ]
        ),
        _line(
            [
                _w(61, "Kommunalunternehmen (>50%)", 402),
                _w(250, "4", 402),
                _w(263, "Mio.", 402),
                _w(283, "EUR", 402),
                _w(317, "2,00", 402),
                _w(365, "2,50", 402),
                _w(412, "3,00", 402),
            ]
        ),
        # 2024 exact (13.00), 2025 rounding (15.01 vs 15.00), 2026 failed (19.00 vs 17.00)
        _line(
            [
                _w(250, "8", 345),
                _w(263, "Mio.", 345),
                _w(283, "EUR", 345),
                _w(317, "13,00", 345),
                _w(365, "15,01", 345),
                _w(412, "19,00", 345),
            ]
        ),
        _line(
            [
                _w(61, "Gesamt II", 277),
                _w(247, "13", 277),
                _w(263, "Mio.", 277),
                _w(283, "EUR", 277),
                _w(317, "13,00", 277),
                _w(365, "15,01", 277),
                _w(412, "17,00", 277),
            ]
        ),
    ]
    toc_page = Page(
        number=2,
        lines=[
            _line([_w(70, "Inhaltsverzeichnis", 720)]),
            _line([_w(70, "§ 6 Abs. 1 Nr. 13 GemHVO ......... 70", 690)]),
        ],
    )
    raster_page = Page(number=73, lines=[_line([_w(265, "Vorbericht", 8), _w(318, "66", 8)])])
    nr17_page = Page(number=74, lines=nr17_lines)

    reading = read_holdings_pages(
        [toc_page, raster_page, nr17_page],
        document_kind="budget_plan",
        document_year=2026,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert reading.skipped == (
        (73, "holdings overview page has no readable text layer (raster scan)"),
    )
    checks_i = {c.fiscal_year: c for c in reading.sum_checks if c.check_kind == "total_debt_i"}
    assert checks_i[2024].status == "exact"
    assert checks_i[2025].status == "rounding"
    assert checks_i[2026].status == "failed"
    # Municipality total facts carry is_municipality_total=True and printed_name=""
    assert all(f.is_municipality_total and f.printed_name == "" for f in reading.facts)


def test_reader_uses_handed_state_form_tokens() -> None:
    """A custom state profile's HoldingsOverviewForm drives heading and basis detection."""
    assert SCHLESWIG_HOLSTEIN.holdings_overview_form is not None
    custom_form = replace(
        SCHLESWIG_HOLSTEIN.holdings_overview_form,
        nr15_heading_tokens=("anlage b-15",),
        actual_tokens=frozenset({"abschluss"}),
        plan_tokens=frozenset({"ansatz"}),
    )
    other_state = replace(SCHLESWIG_HOLSTEIN, code="BY", holdings_overview_form=custom_form)
    lines = [
        _line([_w(50, "§ 12 Anlage B-15 GemHVO", 530)]),
        _line([_w(220, "Abschluss", 465), _w(295, "Ansatz", 465)]),
        _line([_w(220, "2023", 452), _w(295, "2024", 452)]),
        _line(
            [
                _w(84, "1", 394),
                _w(227, "2", 394),
                _w(299, "3", 394),
                _w(371, "4", 394),
                _w(442, "5", 394),
            ]
        ),
        _line([_w(50, "III.", 370), _w(70, "Gesellschaften", 370)]),
        _line([_w(50, "Musterwerke GmbH", 345), _w(227, "500", 345), _w(299, "600", 345)]),
    ]
    reading = read_holdings_pages(
        [Page(number=10, lines=lines)],
        document_kind="budget_plan",
        document_year=2024,
        profile=other_state,
    )
    by_key = {(f.printed_name, f.fiscal_year, f.metric, f.basis): f.value for f in reading.facts}
    assert by_key == {
        ("Musterwerke GmbH", 2023, "loans", "actual"): Decimal("500000"),
        ("Musterwerke GmbH", 2024, "loans", "plan"): Decimal("600000"),
    }


def test_l1_custom_form_controls_statute_heading_and_unlabelled_actual_lag() -> None:
    """LOW-1: statute heading markers, ToC markers and unlabelled actual lag come from the form."""
    assert SCHLESWIG_HOLSTEIN.holdings_overview_form is not None
    custom_form = replace(
        SCHLESWIG_HOLSTEIN.holdings_overview_form,
        nr13_heading_tokens=("muster 13",),
        statute_heading_tokens=("art. 88",),
        toc_markers=("contents",),
        unlabelled_actual_lag_years=1,
    )
    other_state = replace(SCHLESWIG_HOLSTEIN, code="BY", holdings_overview_form=custom_form)

    toc_page = Page(
        number=1,
        lines=[
            _line([_w(70, "Contents", 720)]),
            _line([_w(70, "Art. 88 Muster 13", 690)]),
        ],
    )
    data_page = Page(
        number=12,
        lines=[
            _line([_w(72, "Art. 88 Muster 13", 720)]),
            _line([_w(74, "Name", 650), _w(210, "Stammkapital", 650)]),
            _line([_w(324, "2023", 635), _w(361, "2024", 635), _w(397, "2025", 635)]),
            _line(
                [
                    _w(138, "1", 611),
                    _w(223, "2", 611),
                    _w(259, "3", 611),
                    _w(295, "4", 611),
                    _w(331, "5", 611),
                    _w(367, "6", 611),
                    _w(403, "7", 611),
                ]
            ),
            _line([_w(74, "III.", 598), _w(90, "Gesellschaften", 598)]),
            _line(
                [
                    _w(74, "Musterwerke GmbH", 580),
                    _w(222, "500", 580),
                    _w(263, "500", 580),
                    _w(292, "100,00%", 580),
                    _w(335, "10", 580),
                    _w(371, "20", 580),
                    _w(407, "30", 580),
                ]
            ),
        ],
    )
    reading = read_holdings_pages(
        [toc_page, data_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=other_state,
    )
    pay_bases = {f.fiscal_year: f.basis for f in reading.facts if f.metric == "holder_payment"}
    # With unlabelled_actual_lag_years=1 on a 2025 plan, 2023 and 2024 are actual, 2025 is plan.
    assert pay_bases == {2023: "actual", 2024: "actual", 2025: "plan"}

    # With unlabelled_actual_lag_years=None, unlabelled years stay plan.
    no_lag_state = replace(
        other_state,
        holdings_overview_form=replace(custom_form, unlabelled_actual_lag_years=None),
    )
    reading_no_lag = read_holdings_pages(
        [data_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=no_lag_state,
    )
    pay_bases_no_lag = {
        f.fiscal_year: f.basis for f in reading_no_lag.facts if f.metric == "holder_payment"
    }
    assert pay_bases_no_lag == {2023: "plan", 2024: "plan", 2025: "plan"}


def test_l2_precision_eur_reflects_printed_decimal_places() -> None:
    """LOW-2: printed decimal precision in TEUR / Mio. EUR tables sets precision_eur accurately."""
    lines = [
        _line([_w(72, "4.4", 720), _w(90, "Übersicht über die Sondervermögen", 720)]),
        _line([_w(74, "Name", 650), _w(210, "Stammkapital", 650), _w(435, "Jahresergebnis1", 650)]),
        _line([_w(324, "2022", 635), _w(361, "2023", 635), _w(397, "2024", 635)]),
        _line([_w(434, "Jahr", 629), _w(461, "in", 629), _w(474, "TEUR", 629)]),
        _line(
            [
                _w(138, "1", 611),
                _w(223, "2", 611),
                _w(259, "3", 611),
                _w(295, "4", 611),
                _w(331, "5", 611),
                _w(367, "6", 611),
                _w(403, "7", 611),
                _w(476, "8", 611),
            ]
        ),
        _line([_w(74, "III.", 598), _w(90, "Gesellschaften", 598)]),
        _line(
            [
                _w(74, "Musterwerke GmbH", 580),
                _w(222, "350", 580),
                _w(263, "15,4", 580),
                _w(292, "4,40%", 580),
                _w(335, "9,88", 580),
                _w(371, "0,025", 580),
                _w(407, "12", 580),
                _w(440, "2023", 580),
                _w(475, "1,5", 580),
            ]
        ),
    ]
    reading = read_holdings_pages(
        [Page(number=10, lines=lines)],
        document_kind="annual_accounts",
        document_year=2024,
        profile=SCHLESWIG_HOLSTEIN,
    )
    by_metric_year = {(f.metric, f.fiscal_year): f for f in reading.facts if f.unit == "EUR"}
    assert by_metric_year[("capital", 2024)].precision_eur == 1000
    assert by_metric_year[("holder_capital", 2024)].precision_eur == 100
    assert by_metric_year[("holder_payment", 2022)].precision_eur == 10
    assert by_metric_year[("holder_payment", 2023)].precision_eur == 1
    assert by_metric_year[("holder_payment", 2024)].precision_eur == 1000
    assert by_metric_year[("result", 2023)].precision_eur == 100
    for f in by_metric_year.values():
        assert f.precision_eur is not None
        assert int(f.value) % f.precision_eur == 0


def test_l4_reader_refuses_state_profile_without_holdings_overview_form() -> None:
    """LOW-4: reading holdings with a state profile lacking holdings_overview_form raises ValueError."""
    bare_profile = replace(SCHLESWIG_HOLSTEIN, code="XX", holdings_overview_form=None)
    with pytest.raises(ValueError, match="holdings_overview_form"):
        read_holdings_pages(
            [Page(number=1, lines=[])],
            document_kind="budget_plan",
            document_year=2025,
            profile=bare_profile,
        )


def test_r2_l6_minimal_holdings_overview_form_inherits_no_sh_defaults() -> None:
    """R2 LOW-6: HoldingsOverviewForm constructed from required fields alone carries no SH defaults."""
    minimal_form = HoldingsOverviewForm(
        legal_reference="Example State Municipal Budget Code",
        nr13_heading_tokens=("schedule a",),
        nr14_heading_tokens=("schedule b",),
        nr15_heading_tokens=("schedule c",),
        nr16_heading_tokens=("schedule d",),
        nr17_heading_tokens=("schedule e",),
        annex44_heading_tokens=("annex e",),
        section_prefixes=("I.",),
        empty_markers=frozenset({"-"}),
        actual_tokens=frozenset({"actual"}),
        plan_tokens=frozenset({"plan"}),
        nr14_row_rules=(),
    )
    assert minimal_form.statute_heading_tokens == ()
    assert minimal_form.toc_markers == ()
    assert minimal_form.memo_prefixes == ()
    assert minimal_form.footnote_hints == ()
    assert minimal_form.section_wrap_hints == ()
    assert minimal_form.unlabelled_actual_lag_years is None
    assert minimal_form.nr17_horizontal_metrics == ()
    assert minimal_form.nr17_transposed_metrics == ()
    assert minimal_form.nr17_horizontal_total_i_col is None
    assert minimal_form.nr17_transposed_total_i_row is None

    other_state = replace(SCHLESWIG_HOLSTEIN, code="XX", holdings_overview_form=minimal_form)
    # Feeding an SH Nr. 17 page with a minimal form must read zero Nr. 17 facts and checks
    nr17_lines = [
        _line([_w(52, "§ 6 Abs. 1 Nr. 17 GemHVO", 515)]),
        _line([_w(140, "Übersicht über die Gesamtverschuldung der Gemeinde", 489)]),
        _line(
            [
                _w(77, "Haushaltsjahre", 456),
                _w(317, "2024", 456),
                _w(365, "2025", 456),
                _w(412, "2026", 456),
            ]
        ),
        _line(
            [
                _w(61, "Kredite nach § 85 GO", 442),
                _w(250, "1", 442),
                _w(263, "Mio.", 442),
                _w(317, "10,00", 442),
            ]
        ),
        _line([_w(250, "8", 345), _w(263, "Mio.", 345), _w(317, "10,00", 345)]),
    ]
    reading = read_holdings_pages(
        [Page(number=10, lines=nr17_lines)],
        document_kind="budget_plan",
        document_year=2026,
        profile=other_state,
    )
    assert reading.facts == ()
    assert reading.sum_checks == ()


def test_r2_l7_scan_only_document_reports_unreadable_pages_in_skipped() -> None:
    """R2 LOW-7: a document with zero matched overviews still reports raster/undecodable pages in skipped."""
    pages = [
        Page(number=1, lines=[_line([_w(70, "Jahresabschluss 2021", 720)])]),
        Page(number=99, lines=[_line([_w(70, "\ufffd\ufffd\ufffd", 700)])], unknown=25),
        Page(number=100, lines=[]),
    ]
    reading = read_holdings_pages(
        pages,
        document_kind="annual_accounts",
        document_year=2021,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert reading.facts == ()
    skipped_pages = [pno for pno, _reason in reading.skipped]
    assert 99 in skipped_pages
    assert 100 in skipped_pages


def test_r3_l3a_reader_detects_printed_eur_scale_instead_of_hardcoding_teur() -> None:
    """R3 LOW-3: reader detects printed 'in EUR' scale on the page rather than hardcoding TEUR."""
    nr13_eur_lines = [
        _line([_w(72, "§ 6 Abs. 1 Nr. 13 GemHVO", 720)]),
        _line([_w(74, "Name", 650), _w(210, "Stammkapital", 650)]),
        _line([_w(324, "2023", 635), _w(361, "2024", 635), _w(397, "2025", 635)]),
        _line([_w(215, "in", 625), _w(228, "EUR", 625), _w(255, "in", 625), _w(268, "EUR", 625)]),
        _line(
            [
                _w(138, "1", 611),
                _w(223, "2", 611),
                _w(259, "3", 611),
                _w(295, "4", 611),
                _w(331, "5", 611),
                _w(367, "6", 611),
                _w(403, "7", 611),
            ]
        ),
        _line([_w(74, "I.", 598), _w(84, "Sondervermögen", 598)]),
        _line(
            [
                _w(74, "1)", 585),
                _w(84, "Badebetrieb", 585),
                _w(218, "350.000", 585),
                _w(256, "350.000", 585),
                _w(295, "100%", 585),
                _w(328, "-135.000", 585),
            ]
        ),
    ]
    reading = read_holdings_pages(
        [Page(number=10, lines=nr13_eur_lines)],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    by_metric = {f.metric: f for f in reading.facts}
    assert by_metric["capital"].value == Decimal("350000")
    assert by_metric["capital"].precision_eur == 1
    assert by_metric["holder_payment"].value == Decimal("-135000")
    assert by_metric["holder_payment"].precision_eur == 1


def test_r3_l3b_custom_form_drives_nr14_annex44_and_unit_tokens_without_sh_words() -> None:
    """R3 LOW-3: Nr. 14, Annex 4.4 and unit tokens come from HoldingsOverviewForm, not SH literals."""
    assert SCHLESWIG_HOLSTEIN.holdings_overview_form is not None
    custom_form = replace(
        SCHLESWIG_HOLSTEIN.holdings_overview_form,
        statute_heading_tokens=("art. 90",),
        nr14_heading_tokens=("schedule 14",),
        nr14_title_tokens=("financial position summary",),
        nr14_row_index_tokens=("row-no",),
        nr14_header_skip_tokens=("municipal holdings",),
        nr14_row_rules=(("equity end", "equity", 1, "explicit_year"),),
        annex44_heading_tokens=("annex 9 holdings overview",),
        annex44_year_header_tokens=("fy",),
        unit_scale_tokens=(("keur", 1_000), ("eur", 1)),
        footnote_number_prefixes=("netincome",),
    )
    other_state = replace(SCHLESWIG_HOLSTEIN, code="XX", holdings_overview_form=custom_form)

    nr14_page = Page(
        number=20,
        lines=[
            _line([_w(50, "Art. 90 Schedule 14", 760)]),
            _line([_w(50, "Municipal Holdings", 745)]),
            _line([_w(50, "North Energy Ltd", 730)]),
            _line([_w(140, "Financial Position Summary", 715)]),
            _line([_w(60, "Row-No", 695), _w(430, "in", 695), _w(445, "kEUR", 695)]),
            _line([_w(70, "1.", 660), _w(100, "Equity end 2024", 660), _w(435, "907", 660)]),
        ],
    )
    annex_page = Page(
        number=21,
        lines=[
            _line([_w(72, "Annex 9 Holdings Overview", 720)]),
            _line([_w(324, "2023", 635), _w(361, "2024", 635)]),
            _line([_w(434, "FY", 629), _w(461, "in", 629), _w(474, "kEUR", 629)]),
            _line(
                [
                    _w(138, "1", 611),
                    _w(223, "2", 611),
                    _w(259, "3", 611),
                    _w(295, "4", 611),
                    _w(331, "5", 611),
                    _w(367, "6", 611),
                    _w(403, "7", 611),
                    _w(476, "8", 611),
                ]
            ),
            _line([_w(74, "III.", 598), _w(90, "Companies", 598)]),
            _line(
                [
                    _w(74, "North Energy Ltd", 580),
                    _w(222, "500", 580),
                    _w(263, "500", 580),
                    _w(292, "100%", 580),
                    _w(335, "10", 580),
                    _w(371, "20", 580),
                    _w(436, "2023", 580),
                    _w(475, "85", 580),
                ]
            ),
            _line([_w(74, "1 netincome note", 540)]),
        ],
    )
    reading = read_holdings_pages(
        [nr14_page, annex_page],
        document_kind="annual_accounts",
        document_year=2024,
        profile=other_state,
    )
    by_key = {(f.printed_name, f.fiscal_year, f.metric): f.value for f in reading.facts}
    assert by_key[("North Energy Ltd", 2024, "equity")] == Decimal("907000")
    assert by_key[("North Energy Ltd", 2023, "result")] == Decimal("85000")


def test_r3_l3c_every_holdings_overview_form_field_is_consumed_by_reader() -> None:
    """R3 LOW-3: HoldingsOverviewForm carries no dead fields unread by budget_pdf.holdings."""
    holdings_src = (
        Path(__file__).resolve().parents[2] / "src" / "budget_pdf" / "holdings.py"
    ).read_text(encoding="utf-8")
    unread = [f.name for f in fields(HoldingsOverviewForm) if f"form.{f.name}" not in holdings_src]
    assert unread == [], f"Unused HoldingsOverviewForm fields: {unread}"


def test_r4_m2_value_row_above_name_line_attaches_name_and_nameless_row_raises() -> None:
    """R4 MED-2: value line slightly above its '1) Name' line attaches the name; truly nameless row raises."""
    # Part A: mirrors JA 2025 p. 35 where superscript '2' pushes the value line 0.6pt above '1) Kurverwaltung'
    lines = [
        _line([_w(72, "4.4", 720), _w(90, "Übersicht über die Sondervermögen", 720)]),
        _line([_w(336, "2022", 621), _w(374, "2023", 621), _w(412, "2024", 621)]),
        _line([_w(451, "Jahr", 616), _w(479, "in", 616), _w(487, "TEUR", 616)]),
        _line(
            [
                _w(140, "1", 603),
                _w(230, "2", 603),
                _w(268, "3", 603),
                _w(305, "4", 603),
                _w(343, "5", 603),
                _w(381, "6", 603),
                _w(419, "7", 603),
                _w(494, "8", 603),
            ]
        ),
        _line([_w(74, "I.", 593), _w(80, "Sondervermögen", 593)]),
        _line(
            [
                Word("2", 132.8, 136.0, 586.2, 590.7),  # raised footnote digit
                _w(246, "-", 582.9, height=6.9),
                _w(284, "-", 582.9, height=6.9),
                _w(322, "-", 582.9, height=6.9),
                _w(346, "-306", 582.9, height=6.9),
                _w(384, "-135", 582.9, height=6.9),
                _w(435, "-", 582.9, height=6.9),
                _w(458, "2023", 582.9, height=6.9),
                _w(497, "-134", 582.9, height=6.9),
            ]
        ),
        _line([_w(74, "1)", 582.3, height=6.9), _w(83, "Badebetrieb", 582.3, height=6.9)]),
    ]
    reading = read_holdings_pages(
        [Page(number=35, lines=lines)],
        document_kind="annual_accounts",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    by_key = {(f.printed_name, f.fiscal_year, f.metric): f.value for f in reading.facts}
    assert by_key[("Badebetrieb", 2022, "holder_payment")] == Decimal("-306000")
    assert by_key[("Badebetrieb", 2023, "holder_payment")] == Decimal("-135000")
    assert by_key[("Badebetrieb", 2023, "result")] == Decimal("-134000")

    # Part B: a value row with no name anywhere near it raises ValueError naming the page
    nameless_lines = lines[:-1]
    with pytest.raises(ValueError, match=r"page 35"):
        read_holdings_pages(
            [Page(number=35, lines=nameless_lines)],
            document_kind="annual_accounts",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_r4_l3a_unparsed_overview_heading_lands_in_skipped() -> None:
    """R4 LOW-3: a recognised overview heading whose table yields nothing is recorded in skipped."""
    unknown_layout_page = Page(
        number=42,
        lines=[
            _line([_w(72, "§ 6 Abs. 1 Nr. 13 GemHVO", 720)]),
            _line([_w(72, "Unbekanntes Tabellenlayout ohne Spaltennummern", 680)]),
        ],
    )
    reading = read_holdings_pages(
        [unknown_layout_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert reading.facts == ()
    assert any(pno == 42 for pno, _reason in reading.skipped)


def test_r4_l3b_mixed_units_in_table_header_raises() -> None:
    """R4 LOW-3: a table header mixing 'in EUR' and 'in TEUR' is refused with a sentence naming the page."""
    mixed_unit_lines = [
        _line([_w(72, "§ 6 Abs. 1 Nr. 13 GemHVO", 720)]),
        _line([_w(324, "2023", 635), _w(361, "2024", 635), _w(397, "2025", 635)]),
        _line([_w(215, "in", 625), _w(228, "EUR", 625), _w(330, "in", 625), _w(343, "TEUR", 625)]),
        _line(
            [
                _w(138, "1", 611),
                _w(223, "2", 611),
                _w(259, "3", 611),
                _w(295, "4", 611),
                _w(331, "5", 611),
                _w(367, "6", 611),
                _w(403, "7", 611),
            ]
        ),
        _line([_w(74, "III.", 598), _w(90, "Gesellschaften", 598)]),
        _line([_w(74, "Musterwerke GmbH", 580), _w(222, "25.000", 580), _w(335, "10", 580)]),
    ]
    with pytest.raises(ValueError, match=r"page 14.*unit|mixed|conflicting"):
        read_holdings_pages(
            [Page(number=14, lines=mixed_unit_lines)],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_r4_l3c_nr14_printed_zero_result_is_emitted_as_fact() -> None:
    """R4 LOW-3: a printed 0 result in Nr. 14 is emitted as a fact; 0 beside non-zero opposite row is not duplicated."""
    lines = [
        _line([_w(50, "§ 6 Abs. 1 Nr. 14 GemHVO", 760)]),
        _line([_w(140, "Übersicht über die Finanzlage", 730)]),
        _line([_w(270, "in", 715), _w(285, "TEUR", 715)]),
        _line(
            [
                _w(60, "lfd-Nr", 694),
                Word("Alpha GmbH", 320.0, 370.0, 694.0, 703.0),
                Word("Beta GmbH", 410.0, 460.0, 694.0, 703.0),
            ]
        ),
        _line(
            [
                _w(70, "2.", 660),
                _w(100, "einen Jahresüberschuss 2023 (Plan)", 660),
                Word("0", 355, 365, 660, 669),
                Word("95", 445, 460, 660, 669),
            ]
        ),
        _line(
            [
                _w(70, "3.", 640),
                _w(100, "einen Jahresfehlbetrag 2023 (Plan)", 640),
                Word("-", 355, 365, 640, 649),
                Word("0", 445, 460, 640, 649),
            ]
        ),
    ]
    reading = read_holdings_pages(
        [Page(number=66, lines=lines)],
        document_kind="budget_plan",
        document_year=2023,
        profile=SCHLESWIG_HOLSTEIN,
    )
    results = [
        (f.printed_name, f.fiscal_year, f.value) for f in reading.facts if f.metric == "result"
    ]
    assert ("Alpha GmbH", 2023, Decimal("0")) in results
    assert results.count(("Beta GmbH", 2023, Decimal("95000"))) == 1
    assert ("Beta GmbH", 2023, Decimal("0")) not in results


def test_r4_l4_unlabelled_year_column_marks_basis_inferred() -> None:
    """R4 LOW-4: unlabelled budget-plan year columns set basis_inferred=True; labelled/accounts set False."""
    nr13_plan_page = Page(
        number=10,
        lines=[
            _line([_w(72, "§ 6 Abs. 1 Nr. 13 GemHVO", 720)]),
            _line([_w(324, "2023", 635), _w(361, "2024", 635), _w(397, "2025", 635)]),
            _line([_w(215, "in", 625), _w(228, "TEUR", 625)]),
            _line(
                [
                    _w(138, "1", 611),
                    _w(223, "2", 611),
                    _w(259, "3", 611),
                    _w(295, "4", 611),
                    _w(331, "5", 611),
                    _w(367, "6", 611),
                    _w(403, "7", 611),
                ]
            ),
            _line([_w(74, "III.", 598), _w(90, "Gesellschaften", 598)]),
            _line(
                [
                    _w(74, "Musterwerke GmbH", 580),
                    _w(222, "500", 580),
                    _w(263, "500", 580),
                    _w(292, "100%", 580),
                    _w(335, "10", 580),
                    _w(371, "20", 580),
                    _w(407, "30", 580),
                ]
            ),
        ],
    )
    plan_reading = read_holdings_pages(
        [nr13_plan_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    pay_2023 = next(
        f for f in plan_reading.facts if f.metric == "holder_payment" and f.fiscal_year == 2023
    )
    assert pay_2023.basis == "actual"
    assert pay_2023.basis_inferred is True

    # Explicitly labelled Nr. 15 columns carry basis_inferred=False
    nr15_labelled_page = Page(
        number=11,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 530)]),
            _line([_w(220, "Ist", 465), _w(295, "Plan", 465)]),
            _line([_w(220, "2023", 452), _w(295, "2025", 452)]),
            _line(
                [
                    _w(84, "1", 394),
                    _w(227, "2", 394),
                    _w(299, "3", 394),
                    _w(371, "4", 394),
                    _w(442, "5", 394),
                ]
            ),
            _line([_w(50, "III.", 370), _w(70, "Gesellschaften", 370)]),
            _line([_w(50, "Musterwerke GmbH", 345), _w(227, "500", 345), _w(299, "600", 345)]),
        ],
    )
    nr15_reading = read_holdings_pages(
        [nr15_labelled_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert all(f.basis_inferred is False for f in nr15_reading.facts)


def test_r4_l6_entry_point_read_holdings_overviews_and_no_dead_find_pages(
    tmp_path: Path,
    plan_pdf: Callable[[Path, list[Page], str], Path],
) -> None:
    """R4 LOW-6 & LOW-7: read_holdings_overviews runs in unit tier; find_pages_matching_tokens is removed."""
    assert not hasattr(budget_pdf_text, "find_pages_matching_tokens")
    text_src = (Path(__file__).resolve().parents[2] / "src" / "budget_pdf" / "text.py").read_text(
        encoding="utf-8"
    )
    assert "holdings overview" not in text_src.lower()

    page = Page(
        number=1,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 530)]),
            _line([_w(220, "Ist", 465), _w(295, "Plan", 465)]),
            _line([_w(220, "2023", 452), _w(295, "2025", 452)]),
            _line(
                [
                    _w(84, "1", 394),
                    _w(227, "2", 394),
                    _w(299, "3", 394),
                    _w(371, "4", 394),
                    _w(442, "5", 394),
                ]
            ),
            _line([_w(50, "III.", 370), _w(70, "Gesellschaften", 370)]),
            _line([_w(50, "Musterwerke GmbH", 345), _w(227, "500", 345), _w(299, "600", 345)]),
        ],
    )
    pdf_path = plan_pdf(tmp_path / "holdings_sample.pdf", [page], "unicode")
    reading = read_holdings_overviews(
        pdf_path, document_kind="budget_plan", document_year=2025, state="SH"
    )
    assert reading.pages == 1
    assert len(reading.facts) == 2


def test_rv1_med2_nr17_horizontal_recovers_adjacent_year_line_and_refuses_orphan_row() -> None:
    """MED-2: Nr. 17 horizontal pairs year on adjacent line (footnoted year) and refuses yearless numeric rows."""
    header_lines = [
        _line([_w(30, "§ 6 Abs. 1 Nr. 17 GemHVO-Doppik", 510)]),
        _line([_w(70, "Mio.€", 376)]),
        _line(
            [
                _w(42, "1", 358),
                _w(76, "2", 358),
                _w(114, "3", 358),
                _w(151, "4", 358),
                _w(189, "5", 358),
                _w(226, "6", 358),
                _w(263, "7", 358),
                _w(301, "8", 358),
                _w(337, "9", 358),
                _w(371, "10", 358),
                _w(407, "11", 358),
                _w(445, "12", 358),
                _w(482, "13", 358),
                _w(517, "14", 358),
            ]
        ),
    ]
    # Mirrors Plan 2020 p. 68: raised footnote '1)' puts value row 0.71pt above year '2018'.
    paired_rows = [
        _line(
            [
                Word("1)", 50.6, 55.0, 283.3, 288.2),
                _w(81, "7,67", 279.92, height=7.3),
                _w(118, "1,00", 279.92, height=7.3),
                _w(156, "0,62", 279.92, height=7.3),
                _w(193, "2,46", 279.92, height=7.3),
                _w(305, "2,55", 279.92, height=7.3),
                _w(337, "14,30", 279.92, height=7.3),
                _w(372, "1.343", 279.92, height=7.3),
                _w(518, "14,30", 279.92, height=7.3),
            ]
        ),
        _line([_w(33, "2018", 279.21, height=7.3)]),
        _line(
            [
                _w(35, "2019", 250.76, height=7.3),
                _w(81, "9,09", 250.76, height=7.3),
                _w(118, "2,50", 250.76, height=7.3),
                _w(156, "0,54", 250.76, height=7.3),
                _w(193, "3,52", 250.76, height=7.3),
                _w(305, "3,61", 250.76, height=7.3),
                _w(337, "19,26", 250.76, height=7.3),
                _w(518, "19,26", 250.76, height=7.3),
            ]
        ),
    ]
    reading = read_holdings_pages(
        [Page(number=68, lines=[*header_lines, *paired_rows])],
        document_kind="budget_plan",
        document_year=2020,
        profile=SCHLESWIG_HOLSTEIN,
    )
    by_ym = {(f.fiscal_year, f.metric): f.value for f in reading.facts}
    assert by_ym[(2018, "total_debt_core")] == Decimal("7670000")
    assert by_ym[(2018, "total_debt_i")] == Decimal("14300000")
    assert by_ym[(2018, "total_debt_ii")] == Decimal("14300000")
    assert by_ym[(2019, "total_debt_i")] == Decimal("19260000")
    chk_2018 = next(
        c for c in reading.sum_checks if c.check_kind == "total_debt_i" and c.fiscal_year == 2018
    )
    assert chk_2018.status == "exact"

    # A numeric row with no year on the same or adjacent line must raise, never silently skip.
    orphan_rows = [paired_rows[0], paired_rows[2]]
    with pytest.raises(ValueError, match=r"page 68"):
        read_holdings_pages(
            [Page(number=68, lines=[*header_lines, *orphan_rows])],
            document_kind="budget_plan",
            document_year=2020,
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_rv1_low4_nr13_plan_capital_and_share_mark_basis_inferred() -> None:
    """LOW-4: Nr. 13 capital/share in a budget plan have no printed year/basis -> basis_inferred=True."""
    nr13_lines = [
        _line([_w(72, "§ 6 Abs. 1 Nr. 13 GemHVO", 720)]),
        _line([_w(324, "2024", 635), _w(361, "2025", 635), _w(397, "2026", 635)]),
        _line([_w(215, "in", 625), _w(228, "TEUR", 625)]),
        _line(
            [
                _w(138, "1", 611),
                _w(223, "2", 611),
                _w(259, "3", 611),
                _w(295, "4", 611),
                _w(331, "5", 611),
                _w(367, "6", 611),
                _w(403, "7", 611),
            ]
        ),
        _line([_w(74, "III.", 598), _w(90, "Gesellschaften", 598)]),
        _line(
            [
                _w(74, "Musterwerke GmbH", 580),
                _w(222, "500", 580),
                _w(263, "500", 580),
                _w(292, "100%", 580),
                _w(335, "10", 580),
            ]
        ),
    ]
    plan_reading = read_holdings_pages(
        [Page(number=70, lines=nr13_lines)],
        document_kind="budget_plan",
        document_year=2026,
        profile=SCHLESWIG_HOLSTEIN,
    )
    cap_facts = [
        f for f in plan_reading.facts if f.metric in ("capital", "holder_capital", "share_pct")
    ]
    assert len(cap_facts) == 3
    assert all(f.basis == "plan" and f.basis_inferred is True for f in cap_facts)

    # Annual accounts (Annex 4.4) fix actual basis by statutory closing statement -> basis_inferred=False.
    annex44_lines = [
        _line([_w(72, "4.4 Übersicht über die Sondervermögen", 720)]),
        *nr13_lines[1:],
    ]
    acc_reading = read_holdings_pages(
        [Page(number=35, lines=annex44_lines)],
        document_kind="annual_accounts",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    acc_cap = [
        f for f in acc_reading.facts if f.metric in ("capital", "holder_capital", "share_pct")
    ]
    assert len(acc_cap) == 3
    assert all(f.basis == "actual" and f.basis_inferred is False for f in acc_cap)


def test_rv1_low5_raster_page_with_2024_footer_is_reported_in_skipped() -> None:
    """LOW-5: a raster-only overview page with a 2024-2026 footer is still reported in skipped."""
    matched_page_1 = Page(
        number=61,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 530)]),
            _line([_w(220, "Ist", 465), _w(295, "Plan", 465)]),
            _line([_w(220, "2023", 452), _w(295, "2025", 452)]),
            _line(
                [
                    _w(84, "1", 394),
                    _w(227, "2", 394),
                    _w(299, "3", 394),
                    _w(371, "4", 394),
                    _w(442, "5", 394),
                ]
            ),
            _line([_w(50, "III.", 370), _w(70, "Gesellschaften", 370)]),
            _line([_w(50, "Musterwerke GmbH", 345), _w(227, "500", 345), _w(299, "600", 345)]),
        ],
    )
    raster_page_2024 = Page(
        number=62,
        lines=[_line([_w(50, "erstellt am 20.11.2024 10:15 Seite 62 von 419", 30)])],
    )
    matched_page_3 = Page(number=63, lines=matched_page_1.lines)

    reading = read_holdings_pages(
        [matched_page_1, raster_page_2024, matched_page_3],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert [pno for pno, _reason in reading.skipped] == [62]


def test_rv1_low6_profile_drives_nr13_nr15_nr16_column_order_and_no_instance_name_in_code() -> None:
    """LOW-6: StateProfile form drives Nr. 13/15/16 column mapping; holdings.py names no instance enterprise."""
    holdings_src = (
        Path(__file__).resolve().parents[2] / "src" / "budget_pdf" / "holdings.py"
    ).read_text(encoding="utf-8")
    for forbidden in ("kurverwaltung", "malente", "gemeindewerke", "wankendorfer", "volksbank"):
        assert not re.search(rf"\b{forbidden}\b", holdings_src, re.IGNORECASE), (
            f"holdings.py must not name instance enterprise/municipality {forbidden!r}"
        )

    assert SCHLESWIG_HOLSTEIN.holdings_overview_form is not None
    swapped_form = replace(
        SCHLESWIG_HOLSTEIN.holdings_overview_form,
        nr16_subtable_cols=((2, "actual"), (3, "plan")),
        nr15_subtable_cols=((2, "closing"), (3, "repayment"), (4, "borrowing"), (5, "opening")),
        nr13_capital_col=4,
        nr13_holder_capital_col=2,
        nr13_share_pct_col=3,
    )
    swapped_profile = replace(
        SCHLESWIG_HOLSTEIN,
        code="XX",
        holdings_overview_form=swapped_form,
    )

    # 1. Nr. 16 subtable with swapped columns (col 2 = actual, col 3 = plan)
    nr16_page = Page(
        number=52,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 16 GemHVO", 740)]),
            _line([_w(50, "1) Musterbetrieb", 700)]),
            _line([_w(200, "in", 680), _w(215, "TEUR", 680)]),
            _line(
                [
                    _w(60, "1", 660),
                    _w(160, "2", 660),
                    _w(260, "3", 660),
                    _w(360, "4", 660),
                    _w(460, "5", 660),
                    _w(560, "6", 660),
                ]
            ),
            _line([_w(60, "2024", 640), _w(160, "120", 640), _w(260, "250", 640)]),
        ],
    )
    nr16_reading = read_holdings_pages(
        [nr16_page], document_kind="budget_plan", document_year=2025, profile=swapped_profile
    )
    inv_by_basis = {f.basis: f.value for f in nr16_reading.facts}
    assert inv_by_basis == {"actual": Decimal("120000"), "plan": Decimal("250000")}

    # 2. Nr. 15 subtable with reversed column order (col 2 = closing, ..., col 5 = opening)
    nr15_page = Page(
        number=51,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 740)]),
            _line([_w(50, "1) Musterbetrieb", 700)]),
            _line([_w(200, "in", 680), _w(215, "TEUR", 680)]),
            _line(
                [
                    _w(60, "1", 660),
                    _w(160, "2", 660),
                    _w(260, "3", 660),
                    _w(360, "4", 660),
                    _w(460, "5", 660),
                ]
            ),
            _line(
                [
                    _w(60, "Ist", 640),
                    _w(85, "2024", 640),
                    _w(160, "115", 640),  # closing
                    _w(260, "5", 640),  # repayment
                    _w(360, "20", 640),  # borrowing
                    _w(460, "100", 640),  # opening
                ]
            ),
        ],
    )
    nr15_reading = read_holdings_pages(
        [nr15_page], document_kind="budget_plan", document_year=2025, profile=swapped_profile
    )
    loans_by_metric = {f.metric: f.value for f in nr15_reading.facts}
    assert loans_by_metric == {
        "loans_opening": Decimal("100000"),
        "loans_borrowing": Decimal("20000"),
        "loans_repayment": Decimal("5000"),
        "loans": Decimal("115000"),
    }
    assert nr15_reading.sum_checks[0].status == "exact"

    # 3. Nr. 13 with reordered columns (col 2 = holder_capital, col 3 = share_pct, col 4 = capital)
    nr13_page = Page(
        number=50,
        lines=[
            _line([_w(72, "§ 6 Abs. 1 Nr. 13 GemHVO", 720)]),
            _line([_w(215, "in", 625), _w(228, "TEUR", 625)]),
            _line(
                [
                    _w(138, "1", 611),
                    _w(223, "2", 611),
                    _w(259, "3", 611),
                    _w(295, "4", 611),
                    _w(331, "5", 611),
                    _w(367, "6", 611),
                ]
            ),
            _line([_w(74, "III.", 598), _w(90, "Gesellschaften", 598)]),
            _line(
                [
                    _w(74, "Musterwerke GmbH", 580),
                    _w(222, "250", 580),  # holder_capital
                    _w(259, "50%", 580),  # share_pct
                    _w(295, "500", 580),  # capital
                ]
            ),
        ],
    )
    nr13_reading = read_holdings_pages(
        [nr13_page], document_kind="budget_plan", document_year=2025, profile=swapped_profile
    )
    nr13_by_metric = {f.metric: f.value for f in nr13_reading.facts}
    assert nr13_by_metric == {
        "capital": Decimal("500000"),
        "holder_capital": Decimal("250000"),
        "share_pct": Decimal("50"),
    }
    assert nr13_reading.sum_checks[0].status == "exact"
