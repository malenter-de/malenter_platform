"""Unit tests for the pure statutory holdings overview PDF reader."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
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
        _line([_w(74, "1", 108)]),
        _line([_w(80, "Jahresergebnis des letzten Geschäftsjahres", 104)]),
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
    assert by_key[("Badebetrieb", 2023, "equity", "unstated")] == Decimal("907000")
    assert by_key[("Stadtwerke GmbH", 2023, "equity", "unstated")] == Decimal("66000")
    # Opening 2025 debt maps to fiscal_year 2024 (end of previous year)
    assert by_key[("Stadtwerke AöR", 2024, "loans", "unstated")] == Decimal("4811000")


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


def test_l1_custom_form_controls_statute_heading_and_toc_markers() -> None:
    """LOW-1 & LOW-2: statute heading and ToC markers come from the form; unlabelled years stay unstated."""
    assert SCHLESWIG_HOLSTEIN.holdings_overview_form is not None
    assert not hasattr(SCHLESWIG_HOLSTEIN.holdings_overview_form, "unlabelled_actual_lag_years")
    custom_form = replace(
        SCHLESWIG_HOLSTEIN.holdings_overview_form,
        nr13_heading_tokens=("muster 13",),
        statute_heading_tokens=("art. 88",),
        toc_markers=("contents",),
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
    assert pay_bases == {2023: "unstated", 2024: "unstated", 2025: "unstated"}
    assert all(f.basis_inferred is False for f in reading.facts if f.metric == "holder_payment")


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
    assert minimal_form.section_wrap_hints == ()
    assert not hasattr(minimal_form, "unlabelled_actual_lag_years")
    assert minimal_form.nr17_horizontal_metrics == ()
    assert minimal_form.nr17_transposed_metrics == ()
    assert minimal_form.nr17_horizontal_total_i_col is None
    assert minimal_form.nr17_transposed_total_i_row is None
    assert minimal_form.col_number_prefix == ()
    assert minimal_form.nr13_capital_col is None
    assert minimal_form.nr13_holder_capital_col is None
    assert minimal_form.nr13_share_pct_col is None
    assert minimal_form.nr15_subtable_cols == ()
    assert minimal_form.nr16_subtable_cols == ()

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


def test_r3_l3c_custom_form_drives_footer_section_wrap_and_default_scales() -> None:
    """R3 LOW-3 & LOW-7: custom HoldingsOverviewForm fields drive reader behaviour directly."""
    assert SCHLESWIG_HOLSTEIN.holdings_overview_form is not None
    custom_form = replace(
        SCHLESWIG_HOLSTEIN.holdings_overview_form,
        statute_heading_tokens=("art. 99",),
        nr13_heading_tokens=("schedule 13",),
        section_prefixes=("A.",),
        section_wrap_hints=("public law",),
        empty_markers=frozenset({"none", "n/a"}),
        footer_line_patterns=(r"^printed\s+page\s+\d+$",),
        default_table_scale_eur=1,
    )
    other_state = replace(SCHLESWIG_HOLSTEIN, code="XX", holdings_overview_form=custom_form)
    page = Page(
        number=5,
        lines=[
            _line([_w(72, "Art. 99 Schedule 13", 720)]),
            _line([_w(324, "2024", 635), _w(361, "2025", 635)]),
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
            _line([_w(74, "A.", 598), _w(90, "Institutions", 598)]),
            _line([_w(74, "under public law", 588)]),
            _line(
                [
                    _w(74, "North Water Board", 570),
                    _w(222, "500", 570),
                    _w(263, "500", 570),
                    _w(292, "100%", 570),
                    _w(335, "n/a", 570),
                    _w(371, "25", 570),
                ]
            ),
            _line([_w(74, "Printed page 5", 40)]),
        ],
    )
    reading = read_holdings_pages(
        [page], document_kind="budget_plan", document_year=2025, profile=other_state
    )
    by_metric = {f.metric: f for f in reading.facts}
    assert by_metric["capital"].value == Decimal("500")
    assert by_metric["capital"].section == "A. Institutions under public law"
    assert by_metric["holder_payment"].fiscal_year == 2025
    assert by_metric["holder_payment"].value == Decimal("25")
    assert by_metric["holder_payment"].basis == "unstated"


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
    assert pay_2023.basis == "unstated"
    assert pay_2023.basis_inferred is False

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
    """R4 LOW-6 & LOW-7: read_holdings_overviews scans PDFs via scan_pages_matching_tokens."""
    assert not hasattr(budget_pdf_text, "find_pages_matching_tokens")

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


def test_rv1_low6_profile_drives_nr13_nr15_nr16_column_order_for_invented_orgs() -> None:
    """LOW-6 & LOW-7: StateProfile form drives Nr. 13/15/16 column mapping for any enterprise name."""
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


def test_bt_overviews_footnotes_attach_to_cell_row_and_column() -> None:
    """Req 1: footnotes on cells, rows and columns attach their verbatim text to matching facts."""
    # 1. Nr. 14 matrix: cell footnote (*), row footnote (1)), and column footnotes (1), 2) incl. wrapped 2))
    nr14_page = Page(
        number=71,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 14 GemHVO", 760)]),
            _line([_w(140, "Übersicht über die Finanzlage von den Beteiligungen", 740)]),
            _line([_w(270, "in", 725), _w(285, "TEUR", 725)]),
            _line(
                [
                    Word("Nord-", 305.0, 336.0, 705.0, 714.0),
                    Word("Stadt-", 353.0, 385.0, 705.0, 714.0),
                    Word("Stadt-", 415.0, 447.0, 705.0, 714.0),
                ]
            ),
            _line(
                [
                    _w(60, "lfd-Nr", 694),
                    Word("werke GmbH", 412.0, 460.0, 694.0, 703.0),
                    Word("Tourismus GmbH", 480.0, 540.0, 694.0, 703.0),
                ]
            ),
            _line(
                [
                    Word("betrieb", 306.0, 336.0, 684.0, 693.0),
                    Word("1)", 337.0, 342.0, 688.0, 693.0),
                    Word("werke AÖR", 353.0, 398.0, 684.0, 693.0),
                    Word("2)", 400.0, 405.0, 688.0, 693.0),
                ]
            ),
            _line([Word("2)", 432.0, 437.0, 678.0, 683.0)]),
            _line(
                [
                    _w(70, "3.", 650),
                    _w(100, "einen Jahresfehlbetrag 2026 (Plan)", 650),
                    Word("332*", 318.0, 342.0, 650.0, 659.0),
                ]
            ),
            _line(
                [
                    _w(70, "4.", 620),
                    _w(100, "Eigenkapital Ende 2021 3)", 620),
                    Word("-784", 318.0, 342.0, 620.0, 629.0),
                    Word("1.300", 376.0, 400.0, 620.0, 629.0),
                    Word("25", 435.0, 450.0, 620.0, 629.0),
                    Word("192", 500.0, 520.0, 620.0, 629.0),
                ]
            ),
            _line([_w(80, "* Ausgleich über die Gemeinde", 380)]),
            _line(
                [
                    Word("1)", 80.0, 86.0, 365.0, 370.0),
                    _w(90, "Auflösung zum 31.12.2023.", 362),
                ]
            ),
            _line(
                [
                    Word("2)", 80.0, 86.0, 348.0, 353.0),
                    _w(90, "Die Wirtschaftspläne 2026 lagen nicht vor; die Werte", 345),
                ]
            ),
            _line([_w(90, "wurden dem Wirtschaftsplan 2025 entnommen.", 332)]),
            _line(
                [
                    Word("3)", 80.0, 86.0, 318.0, 323.0),
                    _w(90, "Es handelt sich um vorläufige Werte", 315),
                ]
            ),
        ],
    )
    nr14_reading = read_holdings_pages(
        [nr14_page], document_kind="budget_plan", document_year=2026, profile=SCHLESWIG_HOLSTEIN
    )
    by_nr14 = {(f.printed_name, f.fiscal_year, f.metric): f for f in nr14_reading.facts}
    # Cell (*) + column (1)) on Nordbetrieb deficit
    f_res = by_nr14[("Nordbetrieb", 2026, "result")]
    assert f_res.footnote is not None
    assert "Ausgleich über die Gemeinde" in f_res.footnote
    assert "Auflösung zum 31.12.2023." in f_res.footnote
    # Row (3)) + column (2)) on Stadtwerke AÖR and Stadtwerke GmbH (wrapped 2))
    for org in ("Stadtwerke AÖR", "Stadtwerke GmbH"):
        f_eq = by_nr14[(org, 2021, "equity")]
        assert f_eq.footnote is not None
        assert "vorläufige Werte" in f_eq.footnote
        assert "dem Wirtschaftsplan 2025 entnommen" in f_eq.footnote
    # Tourismus GmbH has only the row footnote (3)), not column footnote (2))
    f_tour = by_nr14[("Tourismus GmbH", 2021, "equity")]
    assert f_tour.footnote == "Es handelt sich um vorläufige Werte"

    # 2. Nr. 13 column footnote above 2018 + Nr. 15 row footnote (**)
    nr13_page = Page(
        number=58,
        lines=[
            _line([_w(72, "§ 6 Abs. 1 Nr. 13 GemHVO", 720)]),
            _line([Word("1)", 417.0, 422.0, 608.0, 613.0)]),
            _line([_w(407, "2018", 595), _w(462, "2019", 595)]),
            _line([_w(215, "in", 585), _w(228, "TEUR", 585)]),
            _line(
                [
                    _w(138, "1", 575),
                    _w(223, "2", 575),
                    _w(259, "3", 575),
                    _w(295, "4", 575),
                    _w(415, "5", 575),
                    _w(470, "6", 575),
                ]
            ),
            _line([_w(74, "III.", 560), _w(90, "Gesellschaften", 560)]),
            _line(
                [
                    _w(74, "1)", 540),
                    _w(84, "Musterwerke GmbH**", 540),
                    _w(222, "100", 540),
                    _w(260, "100", 540),
                    _w(292, "100%", 540),
                    _w(410, "10", 540),
                    _w(465, "20", 540),
                ]
            ),
            _line([_w(74, "1) Zahlen gem. kameralistischem Haushalt", 180)]),
            _line([_w(74, "** gemäß des Wirtschaftsplans 2025", 165)]),
        ],
    )
    nr13_reading = read_holdings_pages(
        [nr13_page], document_kind="budget_plan", document_year=2020, profile=SCHLESWIG_HOLSTEIN
    )
    by_nr13 = {(f.metric, f.fiscal_year): f for f in nr13_reading.facts}
    assert by_nr13[("capital", 2020)].footnote == "gemäß des Wirtschaftsplans 2025"
    pay_2018 = by_nr13[("holder_payment", 2018)]
    assert pay_2018.footnote is not None
    assert "Zahlen gem. kameralistischem Haushalt" in pay_2018.footnote
    assert "gemäß des Wirtschaftsplans 2025" in pay_2018.footnote
    pay_2019 = by_nr13[("holder_payment", 2019)]
    assert pay_2019.footnote == "gemäß des Wirtschaftsplans 2025"


def test_bt_overviews_low4_five_silent_losses_and_unknown_unit() -> None:
    """LOW-4: all five silent losses end in a fact, a skipped entry or a refusal; unknown unit raises."""
    # 1. Unparseable cell token such as '500-' raises ValueError instead of silently dropping the cell
    bad_cell_page = Page(
        number=15,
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
            _line([_w(50, "Musterwerke GmbH", 345), _w(227, "500-", 345), _w(299, "600", 345)]),
        ],
    )
    with pytest.raises(ValueError, match=r"500-.*page 15|page 15.*500-"):
        read_holdings_pages(
            [bad_cell_page],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 2. Continuation page found by its title that yields zero facts lands in skipped
    cont_empty_page = Page(
        number=61,
        lines=[
            _line([_w(50, "2.) Musterwerke AöR", 730)]),
            _line([_w(50, "Übersicht über die Finanzlage", 710)]),
            _line([_w(50, "Unbekanntes Tabellenlayout ohne Zeilennummern", 680)]),
        ],
    )
    cont_reading = read_holdings_pages(
        [cont_empty_page],
        document_kind="budget_plan",
        document_year=2020,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert cont_reading.facts == ()
    assert [pno for pno, _reason in cont_reading.skipped] == [61]

    # 3. Second sub-table in Nr. 15 and Nr. 16 whose heading lacks ')' still extracts facts
    nr15_two_subs = Page(
        number=64,
        lines=[
            _line([_w(80, "§ 6 Abs. 1 Nr. 15 GemHVO", 760)]),
            _line([_w(80, "1.) Erstbetrieb", 740)]),
            _line(
                [_w(80, "Übersicht über die Entwicklung der Verbindlichkeiten aus Krediten", 725)]
            ),
            _line([_w(184, "TEUR", 710)]),
            _line(
                [
                    _w(112, "1", 695),
                    _w(184, "2", 695),
                    _w(257, "3", 695),
                    _w(330, "4", 695),
                    _w(403, "5", 695),
                ]
            ),
            _line(
                [
                    _w(80, "Ist", 675),
                    _w(105, "2023", 675),
                    _w(184, "100", 675),
                    _w(257, "20", 675),
                    _w(330, "10", 675),
                    _w(403, "110", 675),
                ]
            ),
            _line([_w(80, "2. Zweitbetrieb GmbH", 620)]),
            _line(
                [_w(80, "Übersicht über die Entwicklung der Verbindlichkeiten aus Krediten", 605)]
            ),
            _line([_w(184, "TEUR", 590)]),
            _line(
                [
                    _w(112, "1", 575),
                    _w(184, "2", 575),
                    _w(257, "3", 575),
                    _w(330, "4", 575),
                    _w(403, "5", 575),
                ]
            ),
            _line(
                [
                    _w(80, "Soll", 555),
                    _w(105, "2024", 555),
                    _w(184, "200", 555),
                    _w(257, "50", 555),
                    _w(330, "25", 555),
                    _w(403, "225", 555),
                ]
            ),
        ],
    )
    nr15_sub_reading = read_holdings_pages(
        [nr15_two_subs],
        document_kind="budget_plan",
        document_year=2024,
        profile=SCHLESWIG_HOLSTEIN,
    )
    orgs_15 = {f.printed_name for f in nr15_sub_reading.facts}
    assert orgs_15 == {"Erstbetrieb", "Zweitbetrieb GmbH"}

    nr16_two_subs = Page(
        number=66,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 16 GemHVO", 760)]),
            _line([_w(50, "1.) Erstbetrieb", 740)]),
            _line([_w(50, "Übersicht über die Auszahlungen für Investitionen", 725)]),
            _line([_w(160, "Planansatz", 710), _w(260, "Ist", 710)]),
            _line([_w(160, "in TEUR", 698)]),
            _line(
                [
                    _w(60, "1", 685),
                    _w(160, "2", 685),
                    _w(260, "3", 685),
                    _w(360, "4", 685),
                    _w(460, "5", 685),
                    _w(560, "6", 685),
                ]
            ),
            _line([_w(60, "2024", 665), _w(160, "100", 665), _w(260, "90", 665)]),
            _line([_w(50, "Zweitbetrieb GmbH", 620)]),
            _line([_w(50, "Übersicht über die Auszahlungen für Investitionen", 605)]),
            _line([_w(160, "Planansatz", 590), _w(260, "Ist", 590)]),
            _line([_w(160, "in TEUR", 578)]),
            _line(
                [
                    _w(60, "1", 565),
                    _w(160, "2", 565),
                    _w(260, "3", 565),
                    _w(360, "4", 565),
                    _w(460, "5", 565),
                    _w(560, "6", 565),
                ]
            ),
            _line([_w(60, "2024", 545), _w(160, "250", 545), _w(260, "240", 545)]),
        ],
    )
    nr16_sub_reading = read_holdings_pages(
        [nr16_two_subs],
        document_kind="budget_plan",
        document_year=2024,
        profile=SCHLESWIG_HOLSTEIN,
    )
    orgs_16 = {f.printed_name for f in nr16_sub_reading.facts}
    assert orgs_16 == {"Erstbetrieb", "Zweitbetrieb GmbH"}

    # 4. Raster page sitting right behind the last matched overview lands in skipped
    nr15_ok = Page(
        number=73,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 530)]),
            _line([_w(220, "Ist", 465)]),
            _line([_w(220, "2023", 452)]),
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
            _line([_w(50, "Musterwerke GmbH", 345), _w(227, "500", 345)]),
        ],
    )
    raster_after_last = Page(
        number=74,
        lines=[_line([_w(50, "Vorbericht 74", 20)])],
    )
    after_reading = read_holdings_pages(
        [nr15_ok, raster_after_last],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert [pno for pno, _reason in after_reading.skipped] == [74]

    # 5. Unknown unit 'in Tsd. EUR' is refused rather than silently matching bare 'eur' (scale 1)
    unknown_unit_page = Page(
        number=19,
        lines=[
            _line([_w(72, "§ 6 Abs. 1 Nr. 13 GemHVO", 720)]),
            _line([_w(324, "2024", 635), _w(361, "2025", 635)]),
            _line([_w(215, "in", 625), _w(228, "Tsd.", 625), _w(250, "EUR", 625)]),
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
            _line([_w(74, "Musterwerke GmbH", 580), _w(222, "500", 580), _w(335, "10", 580)]),
        ],
    )
    with pytest.raises(ValueError, match=r"page 19.*unit|unknown.*unit|tsd"):
        read_holdings_pages(
            [unknown_unit_page],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_bt_overviews_low5_basis_inferred_in_nr14_and_nr16() -> None:
    """LOW-5: basis_inferred is True wherever no basis is printed in Nr. 14 and Nr. 16."""
    # Nr. 14: row 2 prints 'Jahresüberschuss 2020' WITHOUT '(Plan)' -> basis_inferred=True;
    # row 3 prints 'Jahresfehlbetrag 2020 (Plan)' WITH '(Plan)' -> basis_inferred=False.
    nr14_page = Page(
        number=61,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 14 GemHVO", 760)]),
            _line([_w(50, "2.) Musterwerke AöR", 740)]),
            _line([_w(50, "Übersicht über die Finanzlage", 720)]),
            _line([_w(60, "lfd-Nr", 700), _w(430, "in", 700), _w(445, "TEUR", 700)]),
            _line(
                [
                    _w(70, "2.", 660),
                    _w(100, "einen Jahresüberschuss 2020", 660),
                    _w(435, "133", 660),
                ]
            ),
            _line(
                [
                    _w(70, "3.", 640),
                    _w(100, "einen Jahresfehlbetrag 2020 (Plan)", 640),
                    _w(435, "-", 640),
                ]
            ),
        ],
    )
    nr14_r = read_holdings_pages(
        [nr14_page], document_kind="budget_plan", document_year=2020, profile=SCHLESWIG_HOLSTEIN
    )
    assert len(nr14_r.facts) == 1
    assert nr14_r.facts[0].basis == "plan"
    assert nr14_r.facts[0].basis_inferred is True

    # With explicit '(Plan)' on row 2, basis_inferred is False
    nr14_labelled = Page(
        number=61,
        lines=[
            *nr14_page.lines[:4],
            _line(
                [
                    _w(70, "2.", 660),
                    _w(100, "einen Jahresüberschuss 2020 (Plan)", 660),
                    _w(435, "133", 660),
                ]
            ),
        ],
    )
    nr14_labelled_r = read_holdings_pages(
        [nr14_labelled], document_kind="budget_plan", document_year=2020, profile=SCHLESWIG_HOLSTEIN
    )
    assert nr14_labelled_r.facts[0].basis == "plan"
    assert nr14_labelled_r.facts[0].basis_inferred is False

    # Nr. 16 subtable WITHOUT printed Planansatz/Ist headers -> basis_inferred=True
    nr16_unlabelled = Page(
        number=66,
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
            _line([_w(60, "2020", 640), _w(160, "300", 640), _w(260, "280", 640)]),
        ],
    )
    nr16_unlabelled_r = read_holdings_pages(
        [nr16_unlabelled],
        document_kind="budget_plan",
        document_year=2020,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(nr16_unlabelled_r.facts) == 2
    assert all(f.basis_inferred is True for f in nr16_unlabelled_r.facts)

    # Nr. 16 subtable WITH printed Planansatz / Ist column headers -> basis_inferred=False
    nr16_labelled = Page(
        number=66,
        lines=[
            *nr16_unlabelled.lines[:2],
            _line([_w(150, "Planansatz", 690), _w(255, "Ist", 690)]),
            *nr16_unlabelled.lines[2:],
        ],
    )
    nr16_labelled_r = read_holdings_pages(
        [nr16_labelled], document_kind="budget_plan", document_year=2020, profile=SCHLESWIG_HOLSTEIN
    )
    assert len(nr16_labelled_r.facts) == 2
    assert all(f.basis_inferred is False for f in nr16_labelled_r.facts)


@pytest.mark.parametrize(
    "unit_tokens",
    [
        ("in", "1.000", "EUR"),
        ("in", "1000", "€"),
        ("in", "Tausend", "€"),
        ("in", "Tsd.", "€"),
        ("in", "T-EUR"),
        ("in", "Tsd.-EUR"),
        ("in", "TDM"),
        ("Tsd.€",),
        ("(in", "tausend", "Euro)"),
        ("in", "TSD", "EUR"),
        ("in", "Euro"),
    ],
)
def test_rv1_med1_unknown_qualified_units_refused(unit_tokens: tuple[str, ...]) -> None:
    """MED-1: qualified/undeclared currency headers must be refused rather than read at scale 1."""
    x = 200.0
    unit_words: list[Word] = []
    for tok in unit_tokens:
        unit_words.append(_w(x, tok, 500))
        x += 5.0 * len(tok) + 6.0
    page = Page(
        number=15,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 530)]),
            _line(unit_words),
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
    with pytest.raises(ValueError, match=r"page 15.*unit|unknown.*unit"):
        read_holdings_pages(
            [page], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
        )


def test_rv1_med1_plain_eur_below_year_line_still_scales_at_one() -> None:
    """MED-1 guard: bare 'EUR' on a line below a year header is not confused with a numeric scale."""
    page = Page(
        number=15,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 530)]),
            _line([_w(220, "Ist", 465), _w(295, "Plan", 465)]),
            _line([_w(220, "2023", 452), _w(295, "2025", 452)]),
            _line([_w(220, "EUR", 435), _w(295, "EUR", 435)]),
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
    reading = read_holdings_pages(
        [page], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    vals = {f.fiscal_year: f.value for f in reading.facts}
    assert vals == {2023: Decimal("500"), 2025: Decimal("600")}


def test_rv1_med2_enterprise_continuation_titles_and_colon_labels_preserved() -> None:
    """MED-2: enterprise titles containing 'Gemeindewerke', colon basis labels, and short Nr. 16 titles still read."""
    # 1. Nr. 14 continuation titles naming Gemeindewerke/Gemeindebetriebe read; municipality overview stays out.
    for title in (
        "Übersicht über die Finanzlage der Gemeindewerke AöR",
        "Übersicht über die Finanzlage der Gemeindebetriebe",
    ):
        page = Page(
            number=61,
            lines=[
                _line([_w(50, "2.) Musterwerke AöR", 740)]),
                _line([_w(50, title, 720)]),
                _line([_w(60, "lfd-Nr", 700), _w(430, "in", 700), _w(445, "TEUR", 700)]),
                _line(
                    [
                        _w(70, "2.", 660),
                        _w(100, "einen Jahresüberschuss 2025 (Plan)", 660),
                        _w(435, "133", 660),
                    ]
                ),
            ],
        )
        r = read_holdings_pages(
            [page], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
        )
        assert len(r.facts) == 1, f"expected 1 fact for {title!r}, got {r.facts}"
        assert r.facts[0].value == Decimal("133000")

    for muni_title in (
        "Übersicht über die Finanzlage der Gemeinde Musterstadt",
        "Übersicht über die Finanzlage der Gemeinde",
    ):
        muni_page = Page(
            number=5,
            lines=[
                _line([_w(50, muni_title, 720)]),
                _line([_w(50, "Einleitender Text im Vorbericht.", 680)]),
            ],
        )
        mr = read_holdings_pages(
            [muni_page], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
        )
        assert mr.facts == ()
        assert mr.skipped == ()

    # 2. Nr. 15 subtable rows labelled 'Ist:' / 'Soll:' are read, not treated as bottom legend lines.
    nr15_colon = Page(
        number=64,
        lines=[
            _line([_w(80, "§ 6 Abs. 1 Nr. 15 GemHVO", 760)]),
            _line([_w(80, "1.) Erstbetrieb", 740)]),
            _line([_w(184, "TEUR", 710)]),
            _line(
                [
                    _w(112, "1", 695),
                    _w(184, "2", 695),
                    _w(257, "3", 695),
                    _w(330, "4", 695),
                    _w(403, "5", 695),
                ]
            ),
            _line(
                [
                    _w(80, "Plan", 675),
                    _w(110, "2022", 675),
                    _w(184, "100", 675),
                    _w(257, "20", 675),
                    _w(330, "10", 675),
                    _w(403, "110", 675),
                ]
            ),
            _line(
                [
                    _w(80, "Ist:", 655),
                    _w(110, "2023", 655),
                    _w(184, "110", 655),
                    _w(257, "20", 655),
                    _w(330, "10", 655),
                    _w(403, "120", 655),
                ]
            ),
            _line(
                [
                    _w(80, "Soll:", 635),
                    _w(110, "2024", 635),
                    _w(184, "120", 635),
                    _w(257, "20", 635),
                    _w(330, "10", 635),
                    _w(403, "130", 635),
                ]
            ),
            _line([_w(80, "IST: Restschulden", 150)]),
            _line([_w(80, "SOLL: zzgl. geplante Kreditaufnahme", 135)]),
        ],
    )
    r15 = read_holdings_pages(
        [nr15_colon], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    assert sorted({f.fiscal_year for f in r15.facts}) == [2022, 2023, 2024]
    by_yr = {f.fiscal_year: f.basis for f in r15.facts if f.metric == "loans"}
    assert by_yr == {2022: "plan", 2023: "actual", 2024: "plan"}

    # 3. Nr. 16 continuation title 'Auszahlungen für Investitionen' (without 'Übersicht über die') reads.
    nr16_short = Page(
        number=66,
        lines=[
            _line([_w(50, "Auszahlungen für Investitionen", 760)]),
            _line([_w(50, "1.) Erstbetrieb", 740)]),
            _line([_w(160, "Planansatz", 710), _w(260, "Ist", 710)]),
            _line([_w(160, "in", 698), _w(175, "TEUR", 698)]),
            _line(
                [
                    _w(60, "1", 685),
                    _w(160, "2", 685),
                    _w(260, "3", 685),
                    _w(360, "4", 685),
                    _w(460, "5", 685),
                    _w(560, "6", 685),
                ]
            ),
            _line([_w(60, "2024", 665), _w(160, "100", 665), _w(260, "90", 665)]),
        ],
    )
    r16 = read_holdings_pages(
        [nr16_short], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    assert len(r16.facts) == 2


@pytest.mark.parametrize(
    "bad_cell",
    ["1201)", "500-", "-3321)", "1.3001)", "12O", "500,-", "(500)", "k.A.", "500.-"],
)
def test_rv1_med3_ambiguous_or_malformed_cells_refused_never_silently_dropped(
    bad_cell: str,
) -> None:
    """MED-3: glued numeric footnote markers like '1201)' and malformed tokens raise ValueError."""
    page = Page(
        number=15,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 530)]),
            _line([_w(200, "in", 500), _w(215, "TEUR", 500)]),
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
            _line([_w(50, "Musterwerke GmbH", 345), _w(227, bad_cell, 345), _w(299, "600", 345)]),
            _line([_w(50, "1) gemäß des Wirtschaftsplans 2024", 100)]),
        ],
    )
    with pytest.raises(ValueError, match=r"page 15"):
        read_holdings_pages(
            [page], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
        )


def test_rv1_med3_starred_years_and_column_footnotes_across_nr13_nr15_nr16_nr17() -> None:
    """MED-3: glued/separate '*' on years and column headers attach footnotes in Nr. 13, 15, 16, 17."""
    # 1. Nr. 13 year column header with glued star '2019*'
    nr13_star = Page(
        number=58,
        lines=[
            _line([_w(72, "§ 6 Abs. 1 Nr. 13 GemHVO", 720)]),
            _line([_w(407, "2018", 595), _w(462, "2019*", 595)]),
            _line([_w(215, "in", 585), _w(228, "TEUR", 585)]),
            _line(
                [
                    _w(138, "1", 575),
                    _w(223, "2", 575),
                    _w(259, "3", 575),
                    _w(295, "4", 575),
                    _w(415, "5", 575),
                    _w(470, "6", 575),
                ]
            ),
            _line([_w(74, "III.", 560), _w(90, "Gesellschaften", 560)]),
            _line(
                [
                    _w(74, "Musterwerke GmbH", 540),
                    _w(222, "100", 540),
                    _w(260, "100", 540),
                    _w(292, "100%", 540),
                    _w(410, "10", 540),
                    _w(465, "20", 540),
                ]
            ),
            _line([_w(74, "* gemäß des Wirtschaftsplans 2025", 165)]),
        ],
    )
    r13 = read_holdings_pages(
        [nr13_star], document_kind="budget_plan", document_year=2020, profile=SCHLESWIG_HOLSTEIN
    )
    pay_by_yr = {
        f.fiscal_year: (f.value, f.footnote) for f in r13.facts if f.metric == "holder_payment"
    }
    assert pay_by_yr[2019] == (Decimal("20000"), "gemäß des Wirtschaftsplans 2025")
    assert pay_by_yr[2018] == (Decimal("10000"), None)

    # 2. Nr. 15 subtable column header footnote on closing column ('Endbestand *')
    nr15_col_fn = Page(
        number=64,
        lines=[
            _line([_w(80, "§ 6 Abs. 1 Nr. 15 GemHVO", 760)]),
            _line([_w(80, "1.) Erstbetrieb", 740)]),
            _line(
                [
                    _w(170, "Stand", 720),
                    _w(245, "Aufnahme", 720),
                    _w(320, "Tilgung", 720),
                    _w(390, "Endbestand", 720),
                    _w(438, "*", 720),
                ]
            ),
            _line([_w(184, "TEUR", 710)]),
            _line(
                [
                    _w(112, "1", 695),
                    _w(184, "2", 695),
                    _w(257, "3", 695),
                    _w(330, "4", 695),
                    _w(403, "5", 695),
                ]
            ),
            _line(
                [
                    _w(80, "Ist", 675),
                    _w(105, "2023", 675),
                    _w(184, "100", 675),
                    _w(257, "20", 675),
                    _w(330, "10", 675),
                    _w(403, "110", 675),
                ]
            ),
            _line([_w(80, "* vorläufiger Endbestand", 120)]),
        ],
    )
    r15 = read_holdings_pages(
        [nr15_col_fn], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    by_m15 = {f.metric: f.footnote for f in r15.facts}
    assert by_m15["loans"] == "vorläufiger Endbestand"
    assert by_m15["loans_opening"] is None

    # 3. Nr. 16 subtable: starred row label '2024*' AND column header footnote 'Ist *'
    nr16_fn = Page(
        number=66,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 16 GemHVO", 760)]),
            _line([_w(50, "1.) Erstbetrieb", 740)]),
            _line([_w(160, "Planansatz", 710), _w(260, "Ist", 710), _w(276, "*", 710)]),
            _line([_w(160, "TEUR", 698)]),
            _line(
                [
                    _w(60, "1", 685),
                    _w(160, "2", 685),
                    _w(260, "3", 685),
                    _w(360, "4", 685),
                    _w(460, "5", 685),
                    _w(560, "6", 685),
                ]
            ),
            _line([_w(60, "2023", 665), _w(160, "100", 665), _w(260, "90", 665)]),
            _line([_w(60, "2024**", 645), _w(160, "200", 645), _w(260, "190", 645)]),
            _line([_w(60, "* vorläufiges Ist", 115)]),
            _line([_w(60, "** gemäß Wirtschaftsplan", 100)]),
        ],
    )
    r16 = read_holdings_pages(
        [nr16_fn], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    by_16 = {(f.fiscal_year, f.basis): f.footnote for f in r16.facts}
    assert by_16[(2023, "plan")] is None
    assert by_16[(2023, "actual")] == "vorläufiges Ist"
    assert by_16[(2024, "plan")] == "gemäß Wirtschaftsplan"
    assert by_16[(2024, "actual")] is not None
    assert "vorläufiges Ist" in by_16[(2024, "actual")]
    assert "gemäß Wirtschaftsplan" in by_16[(2024, "actual")]

    # 4. Transposed Nr. 17: glued '2025*' AND separate '2025' + '*' both extract 2025 with footnote
    for yr_words in (
        [_w(270, "2022", 740), _w(330, "2023", 740), _w(390, "2024", 740), _w(450, "2025*", 740)],
        [
            _w(270, "2022", 740),
            _w(330, "2023", 740),
            _w(390, "2024", 740),
            _w(450, "2025", 740),
            Word("*", 469.0, 473.0, 740.0, 749.0),
        ],
    ):
        nr17_tr = Page(
            number=68,
            lines=[
                _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 760)]),
                _line([_w(60, "Haushaltsjahre", 740), *yr_words]),
                _line(
                    [
                        _w(60, "Kredite", 720),
                        _w(200, "1", 720),
                        _w(212, "Mio.", 720),
                        _w(233, "€", 720),
                        _w(270, "8,41", 720),
                        _w(330, "8,41", 720),
                        _w(390, "8,41", 720),
                        _w(450, "8,41", 720),
                    ]
                ),
                _line(
                    [
                        _w(60, "Kassenkredite", 700),
                        _w(200, "2", 700),
                        _w(212, "Mio.", 700),
                        _w(233, "€", 700),
                        _w(270, "4,00", 700),
                        _w(330, "4,00", 700),
                        _w(390, "4,00", 700),
                        _w(450, "4,00", 700),
                    ]
                ),
                _line(
                    [
                        _w(60, "Gesamt I", 680),
                        _w(200, "8", 680),
                        _w(212, "Mio.", 680),
                        _w(233, "€", 680),
                        _w(270, "12,41", 680),
                        _w(330, "12,41", 680),
                        _w(390, "12,41", 680),
                        _w(450, "12,41", 680),
                    ]
                ),
                _line([_w(50, "* Es handelt sich um vorläufige Zahlen", 100)]),
            ],
        )
        r17 = read_holdings_pages(
            [nr17_tr], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
        )
        core_fn = {f.fiscal_year: f.footnote for f in r17.facts if f.metric == "total_debt_core"}
        assert core_fn[2025] == "Es handelt sich um vorläufige Zahlen"
        assert core_fn[2024] is None

    # 5. Horizontal Nr. 17 column header footnote ('Kredite *' on col 2)
    col_xs = [40 + i * 32 for i in range(14)]
    nr17_horiz = Page(
        number=68,
        lines=[
            _line([_w(30, "§ 6 Abs. 1 Nr. 17 GemHVO", 520)]),
            _line([_w(col_xs[1], "Kredite", 480), _w(col_xs[1] + 22, "*", 480)]),
            _line([_w(col_xs[1], "Mio.€", 465)]),
            _line([_w(col_xs[i], str(i + 1), 450) for i in range(14)]),
            _line(
                [
                    _w(col_xs[0], "2024", 420),
                    _w(col_xs[1], "8,00", 420),
                    _w(col_xs[2], "2,00", 420),
                    _w(col_xs[8], "10,00", 420),
                    _w(col_xs[13], "10,00", 420),
                ]
            ),
            _line([_w(30, "* einschließlich Investitionskredite", 100)]),
        ],
    )
    r17h = read_holdings_pages(
        [nr17_horiz], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    by_m17 = {f.metric: f.footnote for f in r17h.facts}
    assert by_m17["total_debt_core"] == "einschließlich Investitionskredite"
    assert by_m17["total_debt_cash"] is None


def test_rv1_low2_unclaimed_tokens_yearless_rows_and_orphan_values_raise() -> None:
    """LOW-2: stray numeric tokens, yearless sub-table data rows, and unmatched transposed rows raise."""
    # 1. Numeric token between/outside columns raises instead of being dropped silently
    stray_token_page = Page(
        number=15,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 530)]),
            _line([_w(200, "in", 500), _w(215, "TEUR", 500)]),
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
            _line(
                [
                    _w(50, "Musterwerke GmbH", 345),
                    _w(227, "500", 345),
                    _w(299, "600", 345),
                    _w(560, "777", 345),
                ]
            ),
        ],
    )
    with pytest.raises(ValueError, match=r"777.*page 15|page 15.*777"):
        read_holdings_pages(
            [stray_token_page],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 2. Nr. 15 subtable row with numbers but only 2-digit year '24' raises instead of dropping row
    nr15_no_year = Page(
        number=64,
        lines=[
            _line([_w(80, "§ 6 Abs. 1 Nr. 15 GemHVO", 760)]),
            _line([_w(80, "1.) Erstbetrieb", 740)]),
            _line([_w(184, "TEUR", 710)]),
            _line(
                [
                    _w(112, "1", 695),
                    _w(184, "2", 695),
                    _w(257, "3", 695),
                    _w(330, "4", 695),
                    _w(403, "5", 695),
                ]
            ),
            _line(
                [
                    _w(80, "Ist", 675),
                    _w(105, "2023", 675),
                    _w(184, "100", 675),
                    _w(257, "20", 675),
                    _w(330, "10", 675),
                    _w(403, "110", 675),
                ]
            ),
            _line(
                [
                    _w(80, "Soll", 655),
                    _w(105, "24", 655),
                    _w(184, "110", 655),
                    _w(257, "20", 655),
                    _w(330, "10", 655),
                    _w(403, "120", 655),
                ]
            ),
        ],
    )
    with pytest.raises(ValueError, match=r"page 64"):
        read_holdings_pages(
            [nr15_no_year],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 3. Nr. 16 subtable row with numbers and non-year label '24' raises
    nr16_no_year = Page(
        number=66,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 16 GemHVO", 760)]),
            _line([_w(50, "1.) Erstbetrieb", 740)]),
            _line([_w(160, "Planansatz", 710), _w(260, "Ist", 710)]),
            _line([_w(160, "TEUR", 698)]),
            _line(
                [
                    _w(60, "1", 685),
                    _w(160, "2", 685),
                    _w(260, "3", 685),
                    _w(360, "4", 685),
                    _w(460, "5", 685),
                    _w(560, "6", 685),
                ]
            ),
            _line([_w(60, "24", 665), _w(160, "100", 665), _w(260, "90", 665)]),
        ],
    )
    with pytest.raises(ValueError, match=r"page 66"):
        read_holdings_pages(
            [nr16_no_year],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 4. Transposed Nr. 17 orphan numeric value line far from any numbered row raises
    nr17_orphan = Page(
        number=68,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 760)]),
            _line(
                [
                    _w(60, "Haushaltsjahre", 740),
                    _w(270, "2022", 740),
                    _w(330, "2023", 740),
                    _w(390, "2024", 740),
                ]
            ),
            _line(
                [
                    _w(60, "Kredite", 720),
                    _w(200, "1", 720),
                    _w(212, "Mio.", 720),
                    _w(233, "€", 720),
                    _w(270, "8,41", 720),
                    _w(330, "8,41", 720),
                    _w(390, "8,41", 720),
                ]
            ),
            _line([_w(270, "9,99", 600), _w(330, "9,99", 600), _w(390, "9,99", 600)]),
        ],
    )
    with pytest.raises(ValueError, match=r"page 68"):
        read_holdings_pages(
            [nr17_orphan],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_rv1_low3_annual_accounts_outside_annex44_and_complete_annex44_no_trailing_raster() -> None:
    """LOW-3 & RV2 LOW-2: annual_accounts fixes basis='actual' on Nr. 17 and reports no trailing raster after complete Annex 4.4."""
    nr17_acc = Page(
        number=68,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 760)]),
            _line(
                [
                    _w(60, "Haushaltsjahre", 740),
                    _w(270, "2022", 740),
                    _w(330, "2023", 740),
                    _w(390, "2024", 740),
                    _w(450, "2025", 740),
                ]
            ),
            _line(
                [
                    _w(60, "Kredite", 720),
                    _w(200, "1", 720),
                    _w(212, "Mio.", 720),
                    _w(233, "€", 720),
                    _w(270, "8,41", 720),
                    _w(330, "8,41", 720),
                    _w(390, "8,41", 720),
                    _w(450, "8,41", 720),
                ]
            ),
        ],
    )
    r_acc = read_holdings_pages(
        [nr17_acc], document_kind="annual_accounts", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    assert len(r_acc.facts) == 4
    assert {f.basis for f in r_acc.facts} == {"actual"}
    assert all(f.basis_inferred is False for f in r_acc.facts)

    annex44 = Page(
        number=35,
        lines=[
            _line(
                [
                    _w(
                        72,
                        "4.4 Übersicht über die Sondervermögen, Zweckverbände, Gesellschaften",
                        720,
                    )
                ]
            ),
            _line([_w(324, "2022", 635), _w(360, "2023", 635), _w(396, "2024", 635)]),
            _line([_w(210, "in", 629), _w(222, "TEUR", 629), _w(430, "Jahr", 629)]),
            _line(
                [
                    _w(137, "1", 611),
                    _w(223, "2", 611),
                    _w(259, "3", 611),
                    _w(295, "4", 611),
                    _w(331, "5", 611),
                    _w(367, "6", 611),
                    _w(403, "7", 611),
                    _w(475, "8", 611),
                ]
            ),
            _line([_w(74, "III.", 598), _w(90, "Gesellschaften", 598)]),
            _line(
                [
                    _w(74, "Musterwerke GmbH", 580),
                    _w(222, "500", 580),
                    _w(259, "500", 580),
                    _w(290, "100%", 580),
                    _w(331, "1", 580),
                    _w(367, "2", 580),
                    _w(403, "3", 580),
                    _w(436, "2023", 580),
                    _w(475, "9", 580),
                ]
            ),
        ],
    )
    raster_after = Page(number=36, lines=[_line([_w(300, "36", 20)])])
    r_raster = read_holdings_pages(
        [annex44, raster_after],
        document_kind="annual_accounts",
        document_year=2024,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(r_raster.facts) > 0
    assert r_raster.skipped == ()


@pytest.mark.parametrize(
    "fn_text",
    [
        "vorläufige Werte",
        "Es handelt sich um vorläufige Werte",
        "dem Plan 2025 entnommen",
        "geschätzt",
        "Stand 30.06.2025",
    ],
)
def test_rv2_med1_numbered_footnote_decided_by_marker_not_word_list(fn_text: str) -> None:
    """RV2 MED-1: numbered footnote lines are recognised by marker, not by a word list."""
    assert not hasattr(HoldingsOverviewForm, "footnote_hints")

    nr14_page = Page(
        number=55,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 14 GemHVO", 790)]),
            _line([_w(140, "Übersicht über die Finanzlage von den Beteiligungen", 765)]),
            _line([_w(260, "in", 750), _w(275, "TEUR", 750)]),
            _line([_w(55, "lfd-Nr", 720), _w(300, "Musterwerke GmbH", 720)]),
            _line(
                [
                    _w(60, "1.", 690),
                    _w(90, "Eigenkapital", 690),
                    _w(150, "Ende", 690),
                    _w(180, "2023", 690),
                    _w(210, "1)", 690),
                    _w(320, "2.500", 690),
                ]
            ),
            _line([_w(75, "1)", 350), _w(95, fn_text, 350)]),
        ],
    )
    reading = read_holdings_pages(
        [nr14_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(reading.facts) == 1
    assert reading.facts[0].footnote == fn_text
    assert reading.skipped == ()

    nr13_page = Page(
        number=54,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 13 GemHVO", 790)]),
            _line([_w(210, "in", 750), _w(225, "TEUR", 750)]),
            _line([_w(325, "2023", 730), _w(360, "2024", 730)]),
            _line(
                [
                    _w(120, "1", 700),
                    _w(220, "2", 700),
                    _w(260, "3", 700),
                    _w(295, "4", 700),
                    _w(330, "5", 700),
                    _w(365, "6", 700),
                ]
            ),
            _line([_w(70, "III.", 680), _w(90, "Gesellschaften", 680)]),
            _line(
                [
                    _w(70, "1)", 660),
                    _w(85, "Musterwerke GmbH 1)", 660),
                    _w(220, "500", 660),
                    _w(260, "500", 660),
                    _w(295, "100%", 660),
                    _w(330, "10", 660),
                ]
            ),
            _line([_w(70, "1)", 320), _w(90, fn_text, 320)]),
        ],
    )
    r13 = read_holdings_pages(
        [nr13_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(r13.facts) == 4
    assert all(f.footnote == fn_text for f in r13.facts)
    assert r13.skipped == ()


def test_rv2_med1_page_foot_footnote_serves_all_subtables() -> None:
    """RV2 MED-1: a footnote at the page foot serves every Nr. 15 and Nr. 16 sub-table on that page."""
    nr15_page = Page(
        number=64,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 790)]),
            _line([_w(70, "1)", 760), _w(90, "Alpha GmbH", 760)]),
            _line([_w(200, "in", 745), _w(215, "TEUR", 745)]),
            _line(
                [
                    _w(100, "1", 730),
                    _w(200, "2", 730),
                    _w(270, "3", 730),
                    _w(340, "4", 730),
                    _w(410, "5", 730),
                ]
            ),
            _line(
                [
                    _w(80, "Ist", 710),
                    _w(105, "2023*", 710),
                    _w(200, "100", 710),
                    _w(270, "20", 710),
                    _w(340, "10", 710),
                    _w(410, "110", 710),
                ]
            ),
            _line([_w(70, "2)", 650), _w(90, "Beta GmbH", 650)]),
            _line([_w(200, "in", 635), _w(215, "TEUR", 635)]),
            _line(
                [
                    _w(100, "1", 620),
                    _w(200, "2", 620),
                    _w(270, "3", 620),
                    _w(340, "4", 620),
                    _w(410, "5", 620),
                ]
            ),
            _line(
                [
                    _w(80, "Ist", 600),
                    _w(105, "2023*", 600),
                    _w(200, "200", 600),
                    _w(270, "0", 600),
                    _w(340, "50", 600),
                    _w(410, "150", 600),
                ]
            ),
            _line([_w(70, "*", 120), _w(85, "vorläufige Werte", 120)]),
        ],
    )
    r15 = read_holdings_pages(
        [nr15_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    alpha_facts = [f for f in r15.facts if f.printed_name == "Alpha GmbH"]
    beta_facts = [f for f in r15.facts if f.printed_name == "Beta GmbH"]
    assert len(alpha_facts) == 4
    assert len(beta_facts) == 4
    assert all(f.footnote == "vorläufige Werte" for f in alpha_facts)
    assert all(f.footnote == "vorläufige Werte" for f in beta_facts)

    nr16_page = Page(
        number=65,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 16 GemHVO", 790)]),
            _line([_w(70, "1)", 760), _w(90, "Alpha GmbH", 760)]),
            _line([_w(195, "Plan", 745), _w(265, "Ist", 745)]),
            _line(
                [
                    _w(100, "1", 730),
                    _w(200, "2", 730),
                    _w(270, "3", 730),
                    _w(340, "4", 730),
                    _w(410, "5", 730),
                    _w(480, "6", 730),
                ]
            ),
            _line([_w(95, "2023*", 710), _w(200, "50", 710), _w(270, "45", 710)]),
            _line([_w(70, "2)", 650), _w(90, "Beta GmbH", 650)]),
            _line([_w(195, "Plan", 635), _w(265, "Ist", 635)]),
            _line(
                [
                    _w(100, "1", 620),
                    _w(200, "2", 620),
                    _w(270, "3", 620),
                    _w(340, "4", 620),
                    _w(410, "5", 620),
                    _w(480, "6", 620),
                ]
            ),
            _line([_w(95, "2023*", 600), _w(200, "80", 600), _w(270, "75", 600)]),
            _line([_w(70, "*", 120), _w(85, "vorläufige Werte", 120)]),
        ],
    )
    r16 = read_holdings_pages(
        [nr16_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(r16.facts) == 4
    assert all(f.footnote == "vorläufige Werte" for f in r16.facts)


def test_rv2_med1_unresolved_footnote_marker_leaves_skipped_entry() -> None:
    """RV2 MED-1: a marker used in the table without a footnote text on the page leaves a skipped entry."""
    nr13_page = Page(
        number=54,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 13 GemHVO", 790)]),
            _line([_w(210, "in", 750), _w(225, "TEUR", 750)]),
            _line([_w(325, "2023", 730), _w(360, "2024", 730)]),
            _line(
                [
                    _w(120, "1", 700),
                    _w(220, "2", 700),
                    _w(260, "3", 700),
                    _w(295, "4", 700),
                    _w(330, "5", 700),
                    _w(365, "6", 700),
                ]
            ),
            _line([_w(70, "III.", 680), _w(90, "Gesellschaften", 680)]),
            _line(
                [
                    _w(70, "1)", 660),
                    _w(85, "Musterwerke GmbH 2)", 660),
                    _w(220, "500", 660),
                    _w(260, "500", 660),
                    _w(295, "100%", 660),
                    _w(330, "10", 660),
                ]
            ),
        ],
    )
    reading = read_holdings_pages(
        [nr13_page],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(reading.facts) == 4
    assert any(p == 54 and "2" in reason for p, reason in reading.skipped)


@pytest.mark.parametrize("unit_header", ["in Tsd.", "in TSD", "in Tausend", "in T.", "in Mrd."])
def test_rv2_med2_unknown_unit_without_currency_refused_in_horizontal_and_nr13(
    unit_header: str,
) -> None:
    """RV2 MED-2: unknown unit words without a currency word are refused in Nr. 17 and Nr. 13."""
    nr17_horiz = Page(
        number=68,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 790)]),
            _line([_w(200, unit_header, 760)]),
            _line([_w(60 + i * 32, str(i + 1), 730) for i in range(14)]),
            _line([_w(60, "2024", 700), _w(92, "8000", 700)]),
        ],
    )
    with pytest.raises(ValueError, match="unknown monetary unit"):
        read_holdings_pages(
            [nr17_horiz],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )

    nr13_page = Page(
        number=54,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 13 GemHVO", 790)]),
            _line([_w(210, unit_header, 750)]),
            _line([_w(325, "2023", 730), _w(360, "2024", 730)]),
            _line(
                [
                    _w(120, "1", 700),
                    _w(220, "2", 700),
                    _w(260, "3", 700),
                    _w(295, "4", 700),
                    _w(330, "5", 700),
                    _w(365, "6", 700),
                ]
            ),
            _line([_w(70, "III.", 680), _w(90, "Gesellschaften", 680)]),
            _line(
                [
                    _w(70, "Musterwerke GmbH", 660),
                    _w(220, "500", 660),
                    _w(260, "500", 660),
                    _w(295, "100%", 660),
                    _w(330, "10", 660),
                ]
            ),
        ],
    )
    with pytest.raises(ValueError, match="unknown monetary unit"):
        read_holdings_pages(
            [nr13_page],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )


@pytest.mark.parametrize("unit_tok", ["Tsd.", "Tausend"])
def test_rv2_med2_transposed_nr17_unknown_unit_without_currency_refused(unit_tok: str) -> None:
    """RV2 MED-2: transposed Nr. 17 row with unknown unit without currency word is refused."""
    nr17_transp = Page(
        number=69,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 760)]),
            _line(
                [
                    _w(60, "Haushaltsjahre", 740),
                    _w(270, "2023", 740),
                    _w(330, "2024", 740),
                    _w(390, "2025", 740),
                ]
            ),
            _line(
                [
                    _w(60, "Kredite", 720),
                    _w(200, "1", 720),
                    _w(215, unit_tok, 720),
                    _w(270, "8000", 720),
                    _w(330, "8100", 720),
                    _w(390, "8200", 720),
                ]
            ),
        ],
    )
    with pytest.raises(ValueError, match="unknown monetary unit"):
        read_holdings_pages(
            [nr17_transp],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_rv2_low1_five_sibling_silent_losses_refused_or_reported() -> None:
    """RV2 LOW-1: all five sibling silent-loss cases end in skipped or ValueError."""
    # 1. Two consecutive raster pages behind the last overview are both reported in skipped.
    nr13_ok = Page(
        number=70,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 13 GemHVO", 790)]),
            _line([_w(210, "in", 750), _w(225, "TEUR", 750)]),
            _line([_w(325, "2023", 730), _w(360, "2024", 730)]),
            _line(
                [
                    _w(120, "1", 700),
                    _w(220, "2", 700),
                    _w(260, "3", 700),
                    _w(295, "4", 700),
                    _w(330, "5", 700),
                    _w(365, "6", 700),
                ]
            ),
            _line([_w(70, "III.", 680), _w(90, "Gesellschaften", 680)]),
            _line(
                [
                    _w(70, "Musterwerke GmbH", 660),
                    _w(220, "500", 660),
                    _w(260, "500", 660),
                    _w(295, "100%", 660),
                    _w(330, "10", 660),
                ]
            ),
        ],
    )
    raster_1 = Page(number=71, lines=[_line([_w(300, "71", 20)])])
    raster_2 = Page(number=72, lines=[_line([_w(300, "72", 20)])])
    r_rasters = read_holdings_pages(
        [nr13_ok, raster_1, raster_2],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert [p for p, _reason in r_rasters.skipped] == [71, 72]

    # 2. Nr. 14 row with a known label and numeric values but no 4-digit year is refused.
    nr14_no_year = Page(
        number=55,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 14 GemHVO", 790)]),
            _line([_w(260, "in", 750), _w(275, "TEUR", 750)]),
            _line([_w(55, "lfd-Nr", 720), _w(300, "Musterwerke GmbH", 720)]),
            _line([_w(60, "1.", 690), _w(90, "Eigenkapital Ende", 690), _w(320, "500", 690)]),
        ],
    )
    with pytest.raises(ValueError, match="no 4-digit fiscal year"):
        read_holdings_pages(
            [nr14_no_year],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 3. Nr. 14 value line more than 13 pt below the previous row with no row number is refused.
    nr14_far_vals = Page(
        number=56,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 14 GemHVO", 790)]),
            _line([_w(260, "in", 750), _w(275, "TEUR", 750)]),
            _line([_w(55, "lfd-Nr", 720), _w(300, "Musterwerke GmbH", 720)]),
            _line([_w(60, "1.", 690), _w(90, "Eigenkapital Ende 2023", 690), _w(320, "500", 690)]),
            _line([_w(90, "Eigenkapital Ende 2024", 665), _w(320, "600", 665)]),
        ],
    )
    with pytest.raises(ValueError, match="no row number"):
        read_holdings_pages(
            [nr14_far_vals],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 4. Transposed Nr. 17 row with label and values but no row number is refused.
    nr17_no_rno = Page(
        number=69,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 760)]),
            _line(
                [
                    _w(60, "Haushaltsjahre", 740),
                    _w(270, "2023", 740),
                    _w(330, "2024", 740),
                    _w(390, "2025", 740),
                ]
            ),
            _line(
                [
                    _w(60, "Kredite Kernhaushalt", 720),
                    _w(270, "8,41", 720),
                    _w(330, "8,50", 720),
                    _w(390, "8,60", 720),
                ]
            ),
        ],
    )
    with pytest.raises(ValueError, match="row number"):
        read_holdings_pages(
            [nr17_no_rno],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 5. A line starting with a section prefix and carrying numeric values is refused.
    nr13_sec_vals = Page(
        number=57,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 13 GemHVO", 790)]),
            _line([_w(210, "in", 750), _w(225, "TEUR", 750)]),
            _line([_w(325, "2023", 730), _w(360, "2024", 730)]),
            _line(
                [
                    _w(120, "1", 700),
                    _w(220, "2", 700),
                    _w(260, "3", 700),
                    _w(295, "4", 700),
                    _w(330, "5", 700),
                    _w(365, "6", 700),
                ]
            ),
            _line([_w(70, "V.", 680), _w(90, "Musterwerke GmbH", 680), _w(220, "500", 680)]),
        ],
    )
    with pytest.raises(ValueError, match="section heading"):
        read_holdings_pages(
            [nr13_sec_vals],
            document_kind="budget_plan",
            document_year=2025,
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_rv2_low4_annual_accounts_nr16_subtable_is_actual_not_inferred() -> None:
    """RV2 LOW-4: annual_accounts fixes basis='actual' with basis_inferred=False in Nr. 16 sub-tables."""
    nr16_acc = Page(
        number=66,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 16 GemHVO", 790)]),
            _line([_w(70, "1)", 760), _w(90, "Musterwerke GmbH", 760)]),
            _line([_w(200, "in", 745), _w(215, "TEUR", 745)]),
            _line(
                [
                    _w(100, "1", 730),
                    _w(200, "2", 730),
                    _w(270, "3", 730),
                    _w(340, "4", 730),
                    _w(410, "5", 730),
                    _w(480, "6", 730),
                ]
            ),
            _line([_w(95, "2024", 710), _w(270, "120", 710)]),
        ],
    )
    reading = read_holdings_pages(
        [nr16_acc],
        document_kind="annual_accounts",
        document_year=2024,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(reading.facts) == 1
    assert reading.facts[0].basis == "actual"
    assert reading.facts[0].basis_inferred is False


def _w_sup(x0: float, text: str, y0: float) -> Word:
    """Create a small raised superscript footnote word beside a body line at ``y0``."""
    return Word(text=text, x0=x0, x1=x0 + max(4.0, len(text) * 4.0), y0=y0 + 4.0, y1=y0 + 9.0)


@pytest.mark.parametrize("mark,raised", [("*", False), ("**", False), ("1)", False), ("1)", True)])
def test_rv3_med1_and_low3_cell_mark_beside_figure_across_all_overviews(
    mark: str,
    raised: bool,
) -> None:
    """RV3 MED-1 & LOW-3: standalone and raised cell marks carry footnote text in every overview."""
    mk_word = _w_sup if raised else _w
    foot_line = _line([_w(70, mark, 120), _w(90, "vorläufige Werte", 120)])

    # 1. Nr. 13
    nr13 = Page(
        number=5,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 13 GemHVO", 790)]),
            _line([_w(210, "in", 750), _w(225, "TEUR", 750)]),
            _line([_w(325, "2023", 730), _w(365, "2024", 730)]),
            _line(
                [
                    _w(120, "1", 700),
                    _w(220, "2", 700),
                    _w(260, "3", 700),
                    _w(295, "4", 700),
                    _w(330, "5", 700),
                    _w(370, "6", 700),
                ]
            ),
            _line([_w(70, "III.", 680), _w(90, "Gesellschaften", 680)]),
            _line(
                [
                    _w(70, "Musterwerke GmbH", 660),
                    _w(220, "500", 660),
                    _w(260, "500", 660),
                    _w(290, "100%", 660),
                    _w(327, "10", 660),
                    mk_word(341, mark, 660),
                ]
            ),
            foot_line,
        ],
    )
    r13 = read_holdings_pages(
        [nr13], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    pay_2023 = [f for f in r13.facts if f.metric == "holder_payment" and f.fiscal_year == 2023]
    assert len(pay_2023) == 1 and pay_2023[0].footnote == "vorläufige Werte"

    # 2. Nr. 14
    nr14 = Page(
        number=6,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 14 GemHVO", 790)]),
            _line([_w(260, "in", 750), _w(275, "TEUR", 750)]),
            _line([_w(55, "lfd-Nr", 720), _w(300, "Musterwerke GmbH", 720)]),
            _line(
                [
                    _w(60, "1.", 690),
                    _w(90, "Eigenkapital Ende 2023", 690),
                    _w(320, "2.500", 690),
                    mk_word(348, mark, 690),
                ]
            ),
            foot_line,
        ],
    )
    r14 = read_holdings_pages(
        [nr14], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    assert len(r14.facts) == 1 and r14.facts[0].footnote == "vorläufige Werte"

    # 3. Nr. 15 matrix
    nr15m = Page(
        number=7,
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
            _line(
                [
                    _w(50, "Musterwerke GmbH", 345),
                    _w(222, "500", 345),
                    mk_word(240, mark, 345),
                    _w(295, "600", 345),
                ]
            ),
            foot_line,
        ],
    )
    r15m = read_holdings_pages(
        [nr15m], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    loans_2023 = [f for f in r15m.facts if f.fiscal_year == 2023]
    loans_2025 = [f for f in r15m.facts if f.fiscal_year == 2025]
    assert len(loans_2023) == 1 and loans_2023[0].footnote == "vorläufige Werte"
    assert len(loans_2025) == 1 and loans_2025[0].footnote is None

    # 4. Nr. 15 sub-table
    nr15s = Page(
        number=8,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 15 GemHVO", 790)]),
            _line([_w(70, "1)", 760), _w(90, "Alpha GmbH", 760)]),
            _line([_w(200, "in", 745), _w(215, "TEUR", 745)]),
            _line(
                [
                    _w(100, "1", 730),
                    _w(200, "2", 730),
                    _w(270, "3", 730),
                    _w(340, "4", 730),
                    _w(410, "5", 730),
                ]
            ),
            _line(
                [
                    _w(80, "Ist", 710),
                    _w(105, "2023", 710),
                    _w(200, "100", 710),
                    _w(270, "20", 710),
                    _w(340, "10", 710),
                    _w(410, "110", 710),
                    mk_word(428, mark, 710),
                ]
            ),
            foot_line,
        ],
    )
    r15s = read_holdings_pages(
        [nr15s], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    closing = [f for f in r15s.facts if f.metric == "loans"]
    opening = [f for f in r15s.facts if f.metric == "loans_opening"]
    assert len(closing) == 1 and closing[0].footnote == "vorläufige Werte"
    assert len(opening) == 1 and opening[0].footnote is None

    # 5. Nr. 16 sub-table
    nr16s = Page(
        number=9,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 16 GemHVO", 790)]),
            _line([_w(70, "1)", 760), _w(90, "Alpha GmbH", 760)]),
            _line([_w(195, "Plan", 745), _w(265, "Ist", 745)]),
            _line(
                [
                    _w(100, "1", 730),
                    _w(200, "2", 730),
                    _w(270, "3", 730),
                    _w(340, "4", 730),
                    _w(410, "5", 730),
                    _w(480, "6", 730),
                ]
            ),
            _line(
                [
                    _w(95, "2023", 710),
                    _w(200, "50", 710),
                    _w(270, "45", 710),
                    mk_word(284, mark, 710),
                ]
            ),
            foot_line,
        ],
    )
    r16s = read_holdings_pages(
        [nr16s], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    inv_act = [f for f in r16s.facts if f.basis == "actual"]
    inv_plan = [f for f in r16s.facts if f.basis == "plan"]
    assert len(inv_act) == 1 and inv_act[0].footnote == "vorläufige Werte"
    assert len(inv_plan) == 1 and inv_plan[0].footnote is None

    # 6. Nr. 17 horizontal
    nr17h = Page(
        number=10,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 790)]),
            _line([_w(200, "Mio.", 760), _w(224, "EUR", 760)]),
            _line([_w(60 + i * 36, str(i + 1), 730) for i in range(14)]),
            _line(
                [
                    _w(50, "2024", 700),
                    _w(94, "8,00", 700),
                    mk_word(115, mark, 700),
                    _w(130, "1,00", 700),
                    _w(60 + 36 * 8 - 2, "9,00", 700),
                ]
            ),
            foot_line,
        ],
    )
    r17h = read_holdings_pages(
        [nr17h], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    core_h = [f for f in r17h.facts if f.metric == "total_debt_core"]
    cash_h = [f for f in r17h.facts if f.metric == "total_debt_cash"]
    assert len(core_h) == 1 and core_h[0].footnote == "vorläufige Werte"
    assert len(cash_h) == 1 and cash_h[0].footnote is None

    # 7. Nr. 17 transposed
    nr17t = Page(
        number=11,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 760)]),
            _line(
                [
                    _w(60, "Haushaltsjahre", 740),
                    _w(270, "2023", 740),
                    _w(330, "2024", 740),
                    _w(390, "2025", 740),
                ]
            ),
            _line(
                [
                    _w(60, "Kredite", 720),
                    _w(200, "1", 720),
                    _w(210, "Mio.", 720),
                    _w(232, "EUR", 720),
                    _w(270, "8,00", 720),
                    mk_word(292, mark, 720),
                    _w(330, "8,10", 720),
                    _w(390, "8,20", 720),
                ]
            ),
            foot_line,
        ],
    )
    r17t = read_holdings_pages(
        [nr17t], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    d23 = [f for f in r17t.facts if f.fiscal_year == 2023]
    d24 = [f for f in r17t.facts if f.fiscal_year == 2024]
    assert len(d23) == 1 and d23[0].footnote == "vorläufige Werte"
    assert len(d24) == 1 and d24[0].footnote is None


def test_rv3_med1_cell_mark_without_footnote_text_leaves_skipped() -> None:
    """RV3 MED-1: a standalone mark beside a figure with no footnote text on page leaves a skipped entry."""
    nr14 = Page(
        number=6,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 14 GemHVO", 790)]),
            _line([_w(260, "in", 750), _w(275, "TEUR", 750)]),
            _line([_w(55, "lfd-Nr", 720), _w(300, "Musterwerke GmbH", 720)]),
            _line(
                [
                    _w(60, "1.", 690),
                    _w(90, "Eigenkapital Ende 2023", 690),
                    _w(320, "2.500", 690),
                    _w(350, "1)", 690),
                ]
            ),
        ],
    )
    reading = read_holdings_pages(
        [nr14], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )
    assert len(reading.facts) == 1
    assert any(p == 6 and "'1'" in reason for p, reason in reading.skipped)


def test_rv3_low1_annual_accounts_nr16_plan_column_stays_plan() -> None:
    """RV3 LOW-1: in annual_accounts, Nr. 16 column 2 stays plan (not actual) even with unknown label."""
    nr16_acc = Page(
        number=66,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 16 GemHVO", 790)]),
            _line([_w(70, "1)", 760), _w(90, "Musterwerke GmbH", 760)]),
            _line([_w(180, "Haushaltsansatz", 745), _w(265, "Ist", 745)]),
            _line([_w(200, "in", 738), _w(215, "TEUR", 738)]),
            _line(
                [
                    _w(100, "1", 730),
                    _w(200, "2", 730),
                    _w(270, "3", 730),
                    _w(340, "4", 730),
                    _w(410, "5", 730),
                    _w(480, "6", 730),
                ]
            ),
            _line([_w(95, "2024", 710), _w(200, "300", 710), _w(270, "120", 710)]),
        ],
    )
    reading = read_holdings_pages(
        [nr16_acc],
        document_kind="annual_accounts",
        document_year=2024,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert [(f.basis, f.value, f.basis_inferred) for f in reading.facts] == [
        ("plan", Decimal("300000"), True),
        ("actual", Decimal("120000"), False),
    ]


def test_rv3_low2_rows_behind_mid_table_star_footnote_not_lost_or_polluted() -> None:
    """RV3 LOW-2: a star footnote between rows neither drops later rows nor absorbs their text."""
    nr15_mid_star = Page(
        number=7,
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
            _line([_w(50, "Erstwerke GmbH*", 350), _w(222, "500", 350)]),
            _line([_w(50, "*", 338), _w(60, "vorläufige Werte", 338)]),
            _line([_w(50, "Zweitwerke GmbH", 320), _w(222, "500", 320), _w(295, "600", 320)]),
        ],
    )
    reading = read_holdings_pages(
        [nr15_mid_star],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    by_name = {f.printed_name: f for f in reading.facts}
    assert set(by_name) == {"Erstwerke GmbH", "Zweitwerke GmbH"}
    assert by_name["Erstwerke GmbH"].footnote == "vorläufige Werte"
    assert all(f.footnote is None for f in reading.facts if f.printed_name == "Zweitwerke GmbH")


def test_rv3_low3_wrapped_column_header_parenthesis_not_treated_as_marker() -> None:
    """RV3 LOW-3: wrapped '(Summe Spalte 2 bis / 8)' in Nr. 17 header is not an unresolved marker."""
    nr17_wrapped = Page(
        number=53,
        lines=[
            _line([_w(50, "§ 6 Abs. 1 Nr. 17 GemHVO", 527)]),
            _line(
                [
                    _w(348, "(Summe", 449),
                    _w(379, "Spalte", 449),
                    _w(404, "2", 449),
                    _w(410, "bis", 449),
                ]
            ),
            _line([_w(364, "8)", 438)]),
            _line([_w(75, "Mio.€", 379)]),
            _line([_w(44 + i * 40, str(i + 1), 360) for i in range(14)]),
            _line(
                [
                    _w(44, "2024", 339),
                    _w(84, "8,00", 339),
                    _w(124, "1,00", 339),
                    _w(44 + 8 * 40, "9,00", 339),
                ]
            ),
        ],
    )
    reading = read_holdings_pages(
        [nr17_wrapped],
        document_kind="budget_plan",
        document_year=2025,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(reading.facts) == 3
    assert reading.skipped == ()
