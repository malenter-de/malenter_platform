"""Unit tests for the § 6 (1) no. 1 GemHVO preliminary-report tax overview reader."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from budget_pdf.plans import read_tables
from budget_pdf.tax_overview import (
    _page_has_tax_overview_heading,
    parse_tax_overview_page,
    read_tax_overviews,
)
from budget_pdf.text import Line, Page, Word
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.state_forms import CATALOGUE_BY_CODE, match_line_label
from malenter.statement_checks import check_tax_overview

pytestmark = pytest.mark.unit


def _word(x0: float, text: str, y: float) -> Word:
    return Word(text, x0, x0 + 3.8 * len(text), y, y + 8.0)


def _line(words: list[Word]) -> Line:
    return Line(words)


def _col_centres() -> list[float]:
    return [295.0, 349.0, 403.0, 457.0, 511.0]


def _make_tax_page(
    *,
    page_no: int = 12,
    years: list[int] | None = None,
    heads: list[str | None] | None = None,
    unit_token: str = "TEUR",
    col_numbers: list[str] | None = None,
    year_footnotes: dict[int, str] | None = None,
    footnotes_below: list[str] | None = None,
    extra_body: list[tuple[str, list[str | None]]] | None = None,
    override_totals: dict[str, list[int]] | None = None,
    split_digit_cell: bool = False,
) -> Page:
    """Build a synthetic § 6 (1) no. 1 GemHVO table page with exact arithmetic by default."""
    yrs = years or [2022, 2023, 2024, 2025, 2026]
    centres = _col_centres()[: len(yrs)]
    lines: list[Line] = []
    y = 720.0

    lines.append(_line([_word(100.0, "§ 6 Abs. 1 Nr. 1 GemHVO", y)]))
    y -= 28.0
    lines.append(
        _line(
            [
                _word(
                    104.0,
                    "Übersicht über die Steuereinnahmen und wichtigsten Finanzzuweisungen sowie",
                    y,
                )
            ]
        )
    )
    y -= 14.0
    lines.append(_line([_word(280.0, "die Umlagen", y)]))
    y -= 20.0

    if heads is not None:
        head_words = [
            _word(c - 15.0, head, y)
            for c, head in zip(centres, heads, strict=True)
            if head is not None
        ]
        if head_words:
            lines.append(_line(head_words))
            y -= 14.0

    yr_words: list[Word] = [_word(100.0, "Bezeichnung", y)]
    fn_marks = year_footnotes or {}
    for c, yr in zip(centres, yrs, strict=True):
        w = _word(c - 10.0, str(yr), y)
        yr_words.append(w)
        if yr in fn_marks:
            yr_words.append(Word(fn_marks[yr], w.x1 + 2.0, w.x1 + 10.0, y + 1.0, y + 9.0))
    lines.append(_line(yr_words))
    y -= 16.0

    unit_words: list[Word] = []
    for c in centres:
        unit_words.append(_word(c - 18.0, "in", y))
        unit_words.append(_word(c - 6.0, unit_token, y))
    lines.append(_line(unit_words))
    y -= 14.0

    cnums = col_numbers or ["1", *[str(i) for i in range(2, len(yrs) + 2)]]
    col_num_words = [_word(175.0, cnums[0], y)] + [
        _word(c - 2.0, tok, y) for c, tok in zip(centres, cnums[1:], strict=True)
    ]
    lines.append(_line(col_num_words))
    y -= 18.0

    def fmt(val: int) -> str:
        return f"{val:,}".replace(",", ".")

    def add_row(label: str, vals: Sequence[int | None]) -> None:
        nonlocal y
        words: list[Word] = []
        x = 100.0
        for part in label.split():
            words.append(_word(x, part, y))
            x += 3.8 * (len(part) + 1)
        for c, val in zip(centres, vals, strict=True):
            if val is None:
                continue
            txt = fmt(val)
            words.append(Word(txt, c + 12.0 - 4.5 * len(txt), c + 12.0, y, y + 8.0))
        lines.append(_line(words))
        y -= 18.0

    def add_wrapped_3line(
        top: str, bottom: str, vals: Sequence[int | None], split_first: bool = False
    ) -> None:
        nonlocal y
        x = 100.0
        top_words: list[Word] = []
        for part in top.split():
            top_words.append(_word(x, part, y))
            x += 3.8 * (len(part) + 1)
        lines.append(_line(top_words))
        y -= 5.8
        vwords: list[Word] = []
        for idx, (c, val) in enumerate(zip(centres, vals, strict=True)):
            if val is None:
                continue
            txt = fmt(val)
            if split_first and idx == 0 and len(txt) >= 2:
                # Simulate kerning split `4` + `.758` with 0.2pt gap.
                right = c + 12.0
                tail = txt[1:]
                tail_w = 4.5 * len(tail)
                vwords.append(Word(txt[0], right - tail_w - 4.7, right - tail_w - 0.2, y, y + 8.0))
                vwords.append(Word(tail, right - tail_w, right, y, y + 8.0))
            else:
                vwords.append(Word(txt, c + 12.0 - 4.5 * len(txt), c + 12.0, y, y + 8.0))
        lines.append(_line(vwords))
        y -= 5.8
        x = 100.0
        bot_words: list[Word] = []
        for part in bottom.split():
            bot_words.append(_word(x, part, y))
            x += 3.8 * (len(part) + 1)
        lines.append(_line(bot_words))
        y -= 16.0

    n = len(yrs)
    gr_a = [80 + i for i in range(n)]
    gr_b = [1800 + 50 * i for i in range(n)]
    gew = [2000 + 100 * i for i in range(n)]
    est = [4700 + 200 * i for i in range(n)]
    ust = [500 + 10 * i for i in range(n)]
    vergn = [120 + i for i in range(n)]
    hunde = [110 + i for i in range(n)]
    zweit = [300 + 20 * i for i in range(n)]
    schl = [5000 + 100 * i for i in range(n)]
    fag15 = [240 + 5 * i for i in range(n)]
    fag32 = [500 + 15 * i for i in range(n)]
    sonst = [100 + 10 * i for i in range(n)]

    rev_sum = (
        override_totals["summe_allgemeine_deckungsmittel"]
        if override_totals and "summe_allgemeine_deckungsmittel" in override_totals
        else [
            sum(
                row[i]
                for row in (
                    gr_a,
                    gr_b,
                    gew,
                    est,
                    ust,
                    vergn,
                    hunde,
                    zweit,
                    schl,
                    fag15,
                    fag32,
                    sonst,
                )
            )
            for i in range(n)
        ]
    )

    gew_uml = [200 + 5 * i for i in range(n)]
    kreis = [4400 + 80 * i for i in range(n)]
    levy_sum = (
        override_totals["summe_umlagen"]
        if override_totals and "summe_umlagen" in override_totals
        else [gew_uml[i] + kreis[i] for i in range(n)]
    )
    diff = (
        override_totals["differenz"]
        if override_totals and "differenz" in override_totals
        else [rev_sum[i] - levy_sum[i] for i in range(n)]
    )

    add_row("Grundsteuer A", gr_a)
    add_row("Grundsteuer B", gr_b)
    add_row("Grundsteuer C", [None] * n)
    add_row("Gewerbesteuer", gew)
    add_wrapped_3line("Gemeindeanteil an der", "Einkommensteuer", est, split_first=split_digit_cell)
    add_row("Gemeindeanteil an der Umsatzsteuer", ust)
    add_row("Vergnügungssteuern", vergn)
    add_row("Hundesteuer", hunde)
    add_row("Zweitwohnungssteuer", zweit)
    add_row("andere Steuern", [None] * n)
    add_wrapped_3line("Schlüsselzuweisungen nach §§ 6 - 14", "FAG", schl)
    add_row("Schlüsselzuweisungen nach § 15 FAG", fag15)
    add_row("Zuweisungen nach § 32 FAG", fag32)
    add_wrapped_3line("sonstige allgemeine", "Finanzzuweisungen", sonst)
    if extra_body:
        for lbl, raw_vals in extra_body:
            words = [_word(100.0, lbl, y)]
            for c, txt in zip(centres, raw_vals, strict=True):
                if txt is not None:
                    words.append(Word(txt, c + 12.0 - 5.0 * len(txt), c + 12.0, y, y + 8.0))
            lines.append(_line(words))
            y -= 18.0
    add_wrapped_3line("Summe der allgemeinen", "Deckungsmittel", rev_sum)
    # Percentage row explicitly recognised and skipped.
    pct_words = [_word(100.0, "Veränderungen Vorjahr (in %)", y)] + [
        _word(c, "5%", y) for c in centres[1:]
    ]
    lines.append(_line(pct_words))
    y -= 18.0
    add_row("Gewerbesteuerumlage", gew_uml)
    add_row("Kreisumlage", kreis)
    add_row("Amtsumlage", [None] * n)
    add_row("Summe der Umlagen", levy_sum)
    add_row("Differenz", diff)

    for fn in footnotes_below or []:
        parts = fn.split()
        x = 100.0
        fwords: list[Word] = []
        for p in parts:
            fwords.append(_word(x, p, y))
            x += 5.0 * (len(p) + 1)
        lines.append(_line(fwords))
        y -= 12.0

    return Page(number=page_no, lines=lines)


def test_reads_wrapped_labels_misprinted_col_numbers_and_split_digits_exact() -> None:
    page = _make_tax_page(
        heads=["Ergebnis", "Ergebnis", "Ergebnis", "Plan", "Plan"],
        col_numbers=["1", "3", "4", "5", "6", "6"],
        split_digit_cell=True,
    )
    table = parse_tax_overview_page(page, profile=SCHLESWIG_HOLSTEIN)
    assert table is not None
    verdict = check_tax_overview(table, profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "exact"
    assert table.problems == []
    assert any("non-sequential column numbers" in n for n in table.notes)
    assert [(c.fiscal_year, c.printed_kind) for c in table.columns] == [
        (2022, "result"),
        (2023, "result"),
        (2024, "result"),
        (2025, "plan"),
        (2026, "plan"),
    ]
    by_code = {line.code: line for line in table.lines}
    assert by_code["einkommensteuer_anteil"].label == "Gemeindeanteil an der Einkommensteuer"
    assert by_code["einkommensteuer_anteil"].amounts_teur[1] == 4700
    assert by_code["schluesselzuweisungen"].label == "Schlüsselzuweisungen nach §§ 6 - 14 FAG"
    assert by_code["sonstige_finanzzuweisungen"].label == "sonstige allgemeine Finanzzuweisungen"
    assert (
        by_code["summe_allgemeine_deckungsmittel"].label == "Summe der allgemeinen Deckungsmittel"
    )


def test_captures_column_footnotes_and_cameral_note() -> None:
    page = _make_tax_page(
        years=[2016, 2017, 2018, 2019, 2020],
        heads=None,
        year_footnotes={2016: "1)", 2017: "1)", 2018: "1)"},
        footnotes_below=["1) Zahlen gem. kameralistischem Haushalt"],
    )
    table = parse_tax_overview_page(page, profile=SCHLESWIG_HOLSTEIN)
    assert table is not None
    verdict = check_tax_overview(table, profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "exact"
    assert [c.footnote_marks for c in table.columns] == [("1)",), ("1)",), ("1)",), (), ()]
    assert [c.printed_kind for c in table.columns] == [None, None, None, None, None]
    assert table.footnotes == {"1)": "Zahlen gem. kameralistischem Haushalt"}


def test_unknown_column_head_is_an_error_not_a_guess() -> None:
    page = _make_tax_page(
        heads=["Ergebnis", "Ergebinis", "Ergebnis", "Plan", "Plan"],
    )
    table = parse_tax_overview_page(page, profile=SCHLESWIG_HOLSTEIN)
    assert table is not None
    verdict = check_tax_overview(table, profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "incomplete"
    assert table.columns[1].raw_kind == "Ergebinis"
    assert table.columns[1].printed_kind is None
    assert any("unknown column head 'Ergebinis'" in p for p in table.problems)


def test_unknown_line_label_is_an_error_not_a_guess() -> None:
    page = _make_tax_page(
        heads=["Ergebnis", "Ergebnis", "Ergebnis", "Plan", "Plan"],
        extra_body=[("Unbekannte Sonderabgabe", ["10", "10", "10", "10", "10"])],
    )
    table = parse_tax_overview_page(page, profile=SCHLESWIG_HOLSTEIN)
    assert table is not None
    verdict = check_tax_overview(table, profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "incomplete"
    assert any("unknown line label 'Unbekannte Sonderabgabe'" in p for p in table.problems)


def test_unknown_unit_header_is_an_error() -> None:
    page = _make_tax_page(
        heads=["Ergebnis", "Ergebnis", "Ergebnis", "Plan", "Plan"],
        unit_token="EUR",
    )
    table = parse_tax_overview_page(page, profile=SCHLESWIG_HOLSTEIN)
    assert table is not None
    verdict = check_tax_overview(table, profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "incomplete"
    assert any("unknown unit header" in p for p in table.problems)


def test_rounding_within_1000_per_line_passes_as_rounding_and_beyond_fails() -> None:
    # 12 non-blank revenue lines -> rounding tolerance is 12 TEUR; diff of +3 TEUR -> rounding.
    page_rounding = _make_tax_page(
        heads=["Ergebnis", "Ergebnis", "Ergebnis", "Plan", "Plan"],
    )
    base_table = parse_tax_overview_page(page_rounding, profile=SCHLESWIG_HOLSTEIN)
    assert base_table is not None
    base_rev = [
        line.amounts_teur[i]
        for line in base_table.lines
        if line.code == "summe_allgemeine_deckungsmittel"
        for i in range(1, 6)
    ]
    base_lev = [
        line.amounts_teur[i]
        for line in base_table.lines
        if line.code == "summe_umlagen"
        for i in range(1, 6)
    ]

    rev_plus_3 = [base_rev[0] + 3, *base_rev[1:]]
    diff_plus_3 = [r - lv for r, lv in zip(rev_plus_3, base_lev, strict=True)]
    t_round = parse_tax_overview_page(
        _make_tax_page(
            heads=["Ergebnis", "Ergebnis", "Ergebnis", "Plan", "Plan"],
            override_totals={
                "summe_allgemeine_deckungsmittel": rev_plus_3,
                "differenz": diff_plus_3,
            },
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert t_round is not None
    v_round = check_tax_overview(t_round, profile=SCHLESWIG_HOLSTEIN)
    assert v_round.status == "rounding"
    assert len(v_round.findings) == 1
    assert v_round.findings[0].rounding is True

    # Diff of +50 TEUR exceeds 12 TEUR tolerance -> failed.
    rev_plus_50 = [base_rev[0] + 50, *base_rev[1:]]
    diff_plus_50 = [r - lv for r, lv in zip(rev_plus_50, base_lev, strict=True)]
    t_fail = parse_tax_overview_page(
        _make_tax_page(
            heads=["Ergebnis", "Ergebnis", "Ergebnis", "Plan", "Plan"],
            override_totals={
                "summe_allgemeine_deckungsmittel": rev_plus_50,
                "differenz": diff_plus_50,
            },
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert t_fail is not None
    v_fail = check_tax_overview(t_fail, profile=SCHLESWIG_HOLSTEIN)
    assert v_fail.status == "failed"
    assert v_fail.findings[0].rounding is False


def test_scan_only_section_heading_page_is_reported_unreadable() -> None:
    scan_page = Page(
        number=15,
        lines=[
            _line([_word(50.0, "Tabellarische Übersichten nach § 6 GemHVO-Doppik", 720.0)]),
            _line([_word(50.0, "§ 6 Abs. 1 Nr. 1 GemHVO-Doppik", 700.0)]),
            _line([_word(280.0, "Vorbericht 9", 20.0)]),
        ],
    )
    reading = read_tax_overviews([scan_page], profile=SCHLESWIG_HOLSTEIN)
    assert reading.tables == []
    assert len(reading.unreadable_pages) == 1
    assert reading.unreadable_pages[0][0] == 15

    # Also captured in read_tables single-pass Reading.
    full = read_tables([scan_page], profile=SCHLESWIG_HOLSTEIN)
    assert full.tax_overviews == []
    assert len(full.tax_overview_unreadable) == 1
    assert full.tax_overview_unreadable[0][0] == 15


def test_label_normalisation_and_catalogue_lookup() -> None:
    assert (
        match_line_label("Schlüsselzuweisungen nach §§ 6 - 14 FAG")
        is CATALOGUE_BY_CODE["schluesselzuweisungen"]
    )
    assert (
        match_line_label("Ausgleichsleistungen nach dem Familienleistungsausgleich (§ 31 a FAG)")
        is CATALOGUE_BY_CODE["familienleistungsausgleich"]
    )
    assert (
        match_line_label("Zuweisungen nach § 25 FAG")
        is CATALOGUE_BY_CODE["familienleistungsausgleich"]
    )
    assert (
        match_line_label("Zuweisungen nach § 32 FAG")
        is CATALOGUE_BY_CODE["familienleistungsausgleich"]
    )
    assert match_line_label("Völlig unbekannte Zeile") is None


def test_tax_overview_heading_uses_handed_state_profile() -> None:
    """L4: tax overview heading citation and title words come from StateProfile, not tax_overview.py."""
    import re
    from dataclasses import replace

    sh_heading_page = Page(
        number=15,
        lines=[
            _line([_word(50.0, "§ 6 Abs. 1 Nr. 1 GemHVO-Doppik", 700.0)]),
        ],
    )
    other_heading_page = Page(
        number=16,
        lines=[
            _line([_word(50.0, "§ 99 Abs. 2 GemHVO-Test", 700.0)]),
        ],
    )
    custom_form = replace(
        SCHLESWIG_HOLSTEIN.tax_overview_form,
        heading_section_pattern=re.compile(r"§\s*99\s*Abs\.\s*2\s*GemHVO-Test", re.IGNORECASE),
        heading_title_prefix="steuerübersicht musterland",
        heading_required_words=("zuweisungen", "abgaben"),
    )
    custom_profile = replace(SCHLESWIG_HOLSTEIN, tax_overview_form=custom_form)

    # Custom profile recognises its own statutory citation and ignores SH's § 6 Abs. 1 Nr. 1 GemHVO.
    custom_reading = read_tax_overviews(
        [sh_heading_page, other_heading_page], profile=custom_profile
    )
    assert [p for p, _ in custom_reading.unreadable_pages] == [16]

    # SH profile recognises SH's citation and ignores the custom state's citation.
    sh_reading = read_tax_overviews(
        [sh_heading_page, other_heading_page], profile=SCHLESWIG_HOLSTEIN
    )
    assert [p for p, _ in sh_reading.unreadable_pages] == [15]


def test_tax_overview_heading_pins_all_three_title_wrappings() -> None:
    """L3: pin single-line and both two-line title wrappings on the Schleswig-Holstein profile."""
    # 1. Single-line title carrying both required words.
    p_single = Page(
        number=10,
        lines=[
            _line(
                [
                    _word(
                        50.0,
                        "Übersicht über die Steuereinnahmen, Finanzzuweisungen und Umlagen",
                        720.0,
                    )
                ]
            )
        ],
    )
    assert _page_has_tax_overview_heading(p_single, profile=SCHLESWIG_HOLSTEIN) == (True, 0)

    # 2. Wrapped title with `Finanzzuweisungen` on line 1 and `Umlagen` on line 2.
    p_wrap_umlagen = Page(
        number=11,
        lines=[
            _line(
                [
                    _word(
                        50.0,
                        "Übersicht über die Steuereinnahmen und wichtigsten Finanzzuweisungen",
                        720.0,
                    )
                ]
            ),
            _line([_word(50.0, "sowie die Umlagen", 706.0)]),
        ],
    )
    assert _page_has_tax_overview_heading(p_wrap_umlagen, profile=SCHLESWIG_HOLSTEIN) == (True, 1)

    # 3. Wrapped title with `Umlagen` on line 1 and `Finanzzuweisungen` on line 2.
    p_wrap_finanz = Page(
        number=12,
        lines=[
            _line([_word(50.0, "Übersicht über die Steuereinnahmen und Umlagen", 720.0)]),
            _line([_word(50.0, "sowie die wichtigsten Finanzzuweisungen", 706.0)]),
        ],
    )
    assert _page_has_tax_overview_heading(p_wrap_finanz, profile=SCHLESWIG_HOLSTEIN) == (True, 1)

    # Non-matching title lacking a required word on both lines stays False.
    p_non_match = Page(
        number=13,
        lines=[
            _line([_word(50.0, "Übersicht über die Steuereinnahmen", 720.0)]),
            _line([_word(50.0, "im Haushaltsjahr 2026", 706.0)]),
        ],
    )
    assert _page_has_tax_overview_heading(p_non_match, profile=SCHLESWIG_HOLSTEIN) == (False, None)
