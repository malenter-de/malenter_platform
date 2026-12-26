"""Regression tests for review_2 M3: memo pages and Teilfinanzplan B in Reading.skipped."""

from __future__ import annotations

import pytest

from budget_pdf.plans import read_tables
from budget_pdf.text import Line, Page, Word
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit


def _make_page(number: int, lines_text: list[str]) -> Page:
    lines: list[Line] = []
    for idx, text in enumerate(lines_text):
        y = 750.0 - idx * 14.0
        words: list[Word] = []
        x = 50.0
        for tok in text.split():
            w = Word(tok, x, x + len(tok) * 6.0, y, y + 10.0)
            words.append(w)
            x += len(tok) * 6.0 + 8.0
        lines.append(Line(words=words))
    return Page(number=number, lines=lines)


def test_m3_memo_pages_go_to_reading_skipped(sheet, table_rows) -> None:
    """M3: memo pages (accounts & overall plans) must be listed in Reading.skipped with a reason."""
    # 1. Accounts memo page without column-number line (like JA 2024 p. 92: Fremde Finanzmittel)
    acc_memo_no_grid = _make_page(
        92,
        [
            "Finanzrechnung 2024",
            "Monate: 1 bis 13",
            "nachrichtlich davon:",
            "Fremde Finanzmittel nach § 14 GemHVO-Doppik in EUR",
            "Bestand Vorjahr 1.892.915,97",
        ],
    )
    # 2. Overall plan memo page with column-number line whose body opens with "Nachrichtlich:" (Plan 2022 p. 95)
    ov_memo = sheet("financial", 2022, units=()).rows(table_rows("financial")).page(95)
    ov_memo.lines[0].words[0].text = "Finanzplan"
    # Replace body lines after column-number line with a Nachrichtlich memo block.
    col_line_idx = next(
        i for i, ln in enumerate(ov_memo.lines) if [w.text for w in ln.words[:3]] == ["1", "2", "3"]
    )
    ov_memo.lines = [
        *ov_memo.lines[: col_line_idx + 1],
        Line(words=[Word("Nachrichtlich:", 150.0, 230.0, 500.0, 510.0)]),
        Line(
            words=[
                Word("an", 150.0, 165.0, 486.0, 496.0),
                Word("das", 170.0, 190.0, 486.0, 496.0),
            ]
        ),
    ]

    reading = read_tables([acc_memo_no_grid, ov_memo], profile=SCHLESWIG_HOLSTEIN)
    skipped_by_page = dict(reading.skipped)
    assert 92 in skipped_by_page, f"accounts memo page 92 missing from skipped: {reading.skipped}"
    assert "memo" in skipped_by_page[92].lower() or "nachrichtlich" in skipped_by_page[92].lower()
    assert 95 in skipped_by_page, f"overall memo page 95 missing from skipped: {reading.skipped}"
    assert "memo" in skipped_by_page[95].lower() or "nachrichtlich" in skipped_by_page[95].lower()


def test_m3_teilfinanzplan_b_pages_go_to_reading_skipped() -> None:
    """M3: all statutory Teilfinanzplan B variants must be listed in Reading.skipped."""
    pages = [
        _make_page(111, ["Teilfinanzplan B Investtionsmaßnahmen", "Maßnahme 1001 50.000"]),
        _make_page(
            119,
            [
                "Teilfinanzplan 1 - Investitionsmaßnahmen Gemeinde Malente",
                "Teilfinanzplan 2025, B. Investitionsmaßnahmen",
                "Budgetgruppe 1201",
            ],
        ),
        _make_page(134, ["Teilfinanzplan 2026, B. Investitionsmaßnahmen", "Produktbudget 120101"]),
        _make_page(
            139,
            ["Teilfinanzplan - B. Planung einzelner Investitionsmaßnahmen", "Produkt 120101"],
        ),
    ]
    reading = read_tables(pages, profile=SCHLESWIG_HOLSTEIN)
    skipped_by_page = dict(reading.skipped)
    for pg in (111, 119, 134, 139):
        assert pg in skipped_by_page, (
            f"Teilfinanzplan B page {pg} missing from skipped: {reading.skipped}"
        )
        assert "teilfinanzplan b" in skipped_by_page[pg].lower()


def test_l2_teilfinanzplan_b_continuation_pages_counted_and_divider_ends_list(
    sheet, table_rows
) -> None:
    """L2: untitled continuation pages of Teilfinanzplan B are counted, while dividers stop it."""
    opening = _make_page(
        245,
        [
            "Teilfinanzplan B Investtionsmaßnahmen",
            "Budgetgruppe 4101 5.3.8. Abwasserbeseitigung",
            "Investitionsmaßnahme 2022 2023 2024 2025 2026 2027",
        ],
    )
    cont_accounts = _make_page(
        246,
        [
            "Zuweisungen und Zuschüsse für",
            "Investitionen und",
            "- Investitionsförderungsmaßnahmen 781*",
            "- Baumaßnahmen 785* 223.200 0 750.000",
        ],
    )
    cont_measure = _make_page(
        247,
        [
            "Maßnahme Nr. 4031",
            "Einleitstelle Timmdorf",
            "Einzahlungen aus Invetitionstätigkeit",
            "+ Einzahlungen aus Investitionszuwend 681*",
        ],
    )
    cont_threshold = _make_page(
        251,
        [
            "Investitionsmaßnahmen",
            "unterhalb der festgesetzten",
            "Wertgrenze",
            "Summe der investiven",
            "Auszahlungen 0 0 0 0 0 0",
        ],
    )
    cont_2023_grid = _make_page(
        299,
        [
            "Ergebnis Ansatz Ansatz Planung Planung Planung bisher",
            "Investitionsmaßnahme 2021 2022 2023 2024 2025 2026",
            "1 2 3 4 5 6 7 8",
            "Maßname Nr. 4013",
        ],
    )
    divider = _make_page(
        288,
        [
            "Teilpläne",
            "Budget 5",
            "Gemeindeorgane",
            "286",
        ],
    )
    next_stmt = (
        sheet("result", 2024, units=(("Budgetgruppe", "4102", "5.4.1", "Gemeindestraßen"),))
        .rows(table_rows("result"))
        .page(252)
    )

    reading = read_tables(
        [opening, cont_accounts, cont_measure, cont_threshold, cont_2023_grid, divider, next_stmt],
        profile=SCHLESWIG_HOLSTEIN,
    )
    skipped_by_page = dict(reading.skipped)
    for pg in (245, 246, 247, 251, 299):
        assert pg in skipped_by_page, (
            f"Teilfinanzplan B page {pg} missing from skipped: {reading.skipped}"
        )
        assert "teilfinanzplan b" in skipped_by_page[pg].lower()
    assert 288 not in skipped_by_page, "section divider must end Teilfinanzplan B continuation"
    assert len(reading.tables) == 1
    assert reading.tables[0].pages == [252]
