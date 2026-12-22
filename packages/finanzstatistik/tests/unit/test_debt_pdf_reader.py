"""Unit tests for the core-budget debt PDF reader (``debt_pdf_reader``)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from finanzstatistik.debt_pdf_reader import DebtPdfError, read_debt_pdf

pytestmark = pytest.mark.unit


def _two_year_2009_2010_page(
    rows: list[tuple[str, str, str, str, str, str, str, str]],
) -> list[tuple[float, float, str]]:
    """Build a synthetic combined 2009/2010 PDF page (no public/non-public split)."""
    items: list[tuple[float, float, str]] = [
        (40.5, 560.5, "Schulden der kommunalen Kernhaushalte in Musterland"),
        (40.5, 520.5, "Schlüssel"),
        (40.5, 510.5, "für Gem./Gv."),
        (110.5, 520.5, "Gebietskörperschaft"),
        (280.5, 535.5, "Schulden am 31.12.2010"),
        (260.5, 515.5, "insgesamt"),
        (260.5, 505.5, "1 000 Euro"),
        (335.5, 515.5, "darunter"),
        (335.5, 505.5, "Kassenkredite"),
        (335.5, 495.5, "1 000 Euro"),
        (415.5, 515.5, "je Einwohner"),
        (415.5, 505.5, "Euro"),
        (520.5, 535.5, "Schulden am 31.12.2009"),
        (505.5, 515.5, "insgesamt"),
        (505.5, 505.5, "1 000 Euro"),
        (585.5, 515.5, "je Einwohner"),
        (585.5, 505.5, "Euro"),
    ]
    y = 470.5
    for key, name, tot10, cash10, pr10, tot09, pr09, _extra in rows:
        items.extend(
            [
                (40.5, y, f"{key} {name}"),
                (260.5, y, tot10),
                (335.5, y, cash10),
                (415.5, y, pr10),
                (505.5, y, tot09),
                (585.5, y, pr09),
            ]
        )
        y -= 14.0
    return items


def _single_year_split_page(
    *,
    year: int,
    rows: list[tuple[str, str, str, str, str, str, str, str, str]],
    swapped_order: bool = False,
    unit_label: str = "1 000 Euro",
    key_header: str = "Schlüssel für Gem./Gv.",
    extra_unknown_head: str | None = None,
) -> list[tuple[float, float, str]]:
    """Build a synthetic 2012-2020 style single-year PDF page with public/non-public split."""
    items: list[tuple[float, float, str]] = [
        (40.5, 560.5, f"Schulden am 31. Dezember {year}"),
        (40.5, 520.5, key_header),
        (140.5, 520.5, "Gebietskörperschaft"),
        (250.5, 520.5, "Bevölkerung"),
        (320.5, 520.5, "insgesamt"),
        (320.5, 505.5, unit_label),
        (390.5, 520.5, "Veränd."),
        (390.5, 510.5, "gegenüber"),
        (390.5, 500.5, "Vorjahr in %"),
    ]
    if swapped_order:
        items.extend(
            [
                (470.5, 530.5, "davon beim"),
                (470.5, 520.5, "nicht-öffentlichen"),
                (470.5, 510.5, "Bereich"),
                (470.5, 500.5, unit_label),
                (560.5, 530.5, "davon beim"),
                (560.5, 520.5, "öffentlichen"),
                (560.5, 510.5, "Bereich"),
                (560.5, 500.5, unit_label),
                (640.5, 520.5, "darunter"),
                (640.5, 510.5, "Kassenkredite"),
                (640.5, 500.5, unit_label),
                (720.5, 520.5, "pro Kopf"),
                (720.5, 510.5, "in Euro"),
            ]
        )
    else:
        items.extend(
            [
                (470.5, 520.5, "darunter"),
                (470.5, 510.5, "Kassenkredite"),
                (470.5, 500.5, unit_label),
                (560.5, 530.5, "davon beim"),
                (560.5, 520.5, "nicht-öffentlichen"),
                (560.5, 510.5, "Bereich"),
                (560.5, 500.5, unit_label),
                (640.5, 530.5, "davon beim"),
                (640.5, 520.5, "öffentlichen"),
                (640.5, 510.5, "Bereich"),
                (640.5, 500.5, unit_label),
                (720.5, 520.5, "pro Kopf"),
                (720.5, 510.5, "in Euro"),
            ]
        )
    if extra_unknown_head is not None:
        items.append((780.5, 520.5, extra_unknown_head))

    y = 470.5
    for key, name, pop, tot, yoy, c470, c560, c640, pr in rows:
        items.extend(
            [
                (40.5, y, f"{key} {name}"),
                (250.5, y, pop),
                (320.5, y, tot),
                (390.5, y, yoy),
                (470.5, y, c470),
                (560.5, y, c560),
                (640.5, y, c640),
                (720.5, y, pr),
            ]
        )
        y -= 14.0
    return items


def test_read_debt_pdf_parses_combined_two_year_table_and_scales_to_eur(
    tmp_path: Path,
    build_text_pdf: Any,
) -> None:
    pdf = build_text_pdf(
        tmp_path / "debt_2009_2010.pdf",
        pages=[
            _two_year_2009_2010_page(
                [
                    (
                        "99500100",
                        "Kreisverwaltung Musterkreis",
                        "25 000",
                        "-",
                        "999",
                        "24 000",
                        "998",
                        "",
                    ),
                    ("99502849", "Musterstadt", "4 300", "1 300", "430", "2 300", "230", ""),
                ]
            )
        ],
    )
    workbooks = read_debt_pdf(pdf)
    assert [wb.fiscal_year for wb in workbooks] == [2009, 2010]
    wb_09, wb_10 = workbooks
    assert wb_09.reference_date == date(2009, 12, 31)
    assert wb_10.reference_date == date(2010, 12, 31)
    assert wb_09.unit_multiplier == 1000
    assert wb_10.unit_multiplier == 1000

    # Non-municipality Kreisverwaltung row (ending in 00) is skipped.
    assert [r.key for r in wb_09.records] == ["99502849"]
    assert [r.key for r in wb_10.records] == ["99502849"]

    r09 = wb_09.records[0]
    assert r09.total_eur == Decimal("2300000")
    assert r09.per_resident_eur == Decimal("230.00")
    assert r09.cash_credits_eur is None
    assert r09.total_cash_credits_eur is None

    r10 = wb_10.records[0]
    assert r10.total_eur == Decimal("4300000")
    assert r10.cash_credits_eur is None
    assert r10.total_cash_credits_eur == Decimal("1300000")
    assert r10.per_resident_eur == Decimal("430.00")


def test_read_debt_pdf_locates_columns_by_header_when_davon_and_darunter_swap(
    tmp_path: Path,
    build_text_pdf: Any,
) -> None:
    pdf_classic = build_text_pdf(
        tmp_path / "debt_2015.pdf",
        pages=[
            _single_year_split_page(
                year=2015,
                swapped_order=False,
                rows=[
                    (
                        "99502849",
                        "Musterstadt",
                        "10 000",
                        "7 500",
                        "12,5",
                        "820",
                        "6 300",
                        "1 200",
                        "750",
                    ),
                ],
            )
        ],
    )
    pdf_swapped = build_text_pdf(
        tmp_path / "debt_2019.pdf",
        pages=[
            _single_year_split_page(
                year=2019,
                swapped_order=True,
                rows=[
                    (
                        "99502849",
                        "Musterstadt",
                        "10 000",
                        "7 500",
                        "1.234,5",
                        "6 300",
                        "1 200",
                        "820",
                        "750",
                    ),
                ],
            )
        ],
    )

    wb_15 = read_debt_pdf(pdf_classic)[0]
    wb_19 = read_debt_pdf(pdf_swapped)[0]
    r15 = wb_15.records[0]
    r19 = wb_19.records[0]

    assert r15.total_eur == Decimal("7500000")
    assert r15.cash_credits_eur is None
    assert r15.total_cash_credits_eur == Decimal("820000")
    assert r15.non_public_total_eur == Decimal("6300000")
    assert r15.public_sector_total_eur == Decimal("1200000")
    assert r15.yoy_change_pct == Decimal("12.50")

    assert r19.total_eur == Decimal("7500000")
    assert r19.cash_credits_eur is None
    assert r19.total_cash_credits_eur == Decimal("820000")
    assert r19.non_public_total_eur == Decimal("6300000")
    assert r19.public_sector_total_eur == Decimal("1200000")
    assert r19.yoy_change_pct == Decimal("1234.50")


def test_read_debt_pdf_refuses_unknown_header_and_internal_sum_mismatch(
    tmp_path: Path,
    build_text_pdf: Any,
) -> None:
    bad_head = build_text_pdf(
        tmp_path / "bad_head.pdf",
        pages=[
            _single_year_split_page(
                year=2018,
                swapped_order=True,
                extra_unknown_head="Unbekannte Spalte",
                rows=[
                    (
                        "99502849",
                        "Musterstadt",
                        "10 000",
                        "7 500",
                        "5,0",
                        "6 300",
                        "1 200",
                        "500",
                        "750",
                    ),
                ],
            )
        ],
    )
    with pytest.raises(DebtPdfError, match=r"unknown|Unbekannte Spalte"):
        read_debt_pdf(bad_head)

    bad_sum = build_text_pdf(
        tmp_path / "bad_sum.pdf",
        pages=[
            _single_year_split_page(
                year=2018,
                swapped_order=True,
                rows=[
                    # non_public (6 300) + public (1 200) = 7 500 != total (9 850)
                    (
                        "99502849",
                        "Musterstadt",
                        "10 000",
                        "9 850",
                        "5,0",
                        "6 300",
                        "1 200",
                        "500",
                        "985",
                    ),
                ],
            )
        ],
    )
    with pytest.raises(DebtPdfError, match=r"non-public.*public|total"):
        read_debt_pdf(bad_sum)

    # Cash credits exceeding total debt must be refused (L4).
    bad_cash = build_text_pdf(
        tmp_path / "bad_cash.pdf",
        pages=[
            _two_year_2009_2010_page(
                [("99502849", "Musterstadt", "4 300", "4 500", "430", "2 300", "230", "")]
            )
        ],
    )
    with pytest.raises(DebtPdfError, match=r"cash credits.*exceed|total"):
        read_debt_pdf(bad_cash)


def test_read_debt_pdf_refuses_missing_file(tmp_path: Path) -> None:
    with pytest.raises(DebtPdfError, match=r"not found"):
        read_debt_pdf(tmp_path / "missing.pdf")


def test_read_debt_pdf_refuses_missing_creditor_split_part_and_records_blank_cash_column(
    tmp_path: Path,
    build_text_pdf: Any,
) -> None:
    """Missing one half of the printed creditor split raises DebtPdfError; blank cash cell is recorded (L4)."""
    # Build a split page where public_total (x=560.5) is completely omitted on the data row.
    split_items = [
        item
        for item in _single_year_split_page(
            year=2018,
            swapped_order=True,
            rows=[
                (
                    "99502849",
                    "Musterstadt",
                    "10 000",
                    "9 850",
                    "5,0",
                    "6 300",
                    "1 200",
                    "500",
                    "985",
                ),
            ],
        )
        if not (item[0] == 560.5 and item[1] == 470.5)
    ]
    missing_public_pdf = build_text_pdf(tmp_path / "missing_public.pdf", pages=[split_items])
    with pytest.raises(DebtPdfError, match=r"public|creditor split|missing"):
        read_debt_pdf(missing_public_pdf)

    # Build a 2009/2010 page where the 2010 cash-credits cell (x=335.5) is blank (as in Itzehoe 2010).
    blank_cash_items = [
        item
        for item in _two_year_2009_2010_page(
            [("99502849", "Musterstadt", "4 300", "1 300", "430", "2 300", "230", "")]
        )
        if not (item[0] == 335.5 and item[1] == 470.5)
    ]
    blank_cash_pdf = build_text_pdf(tmp_path / "blank_cash.pdf", pages=[blank_cash_items])
    workbooks = read_debt_pdf(blank_cash_pdf)
    wb_10 = workbooks[1]
    assert wb_10.records[0].total_cash_credits_eur is None
    assert getattr(wb_10.records[0], "missing_columns", ()) == ("cash_credits",)


@pytest.mark.parametrize(
    ("spurious_head", "stacked_lines"),
    [
        ("Kassenbestand 1 000 Euro", ("Kassenbestand", "1 000 Euro")),
        (
            "Bürgschaften beim öffentlichen Bereich 1 000 Euro",
            ("Bürgschaften", "beim", "öffentlichen", "Bereich", "1 000 Euro"),
        ),
        (
            "Schulden der Eigenbetriebe insgesamt 1 000 Euro",
            ("Schulden der", "Eigenbetriebe", "insgesamt", "1 000 Euro"),
        ),
    ],
)
def test_read_debt_pdf_refuses_unknown_head_containing_known_keyword(
    tmp_path: Path,
    build_text_pdf: Any,
    spurious_head: str,
    stacked_lines: tuple[str, ...],
) -> None:
    """Unknown heads that merely contain a known keyword must be refused as unknown (L2)."""
    from finanzstatistik.debt_pdf_reader import _classify_column

    with pytest.raises(DebtPdfError, match=r"unknown column header"):
        _classify_column(
            spurious_head,
            has_parent_insgesamt=False,
            path=Path("synthetic.pdf"),
            page_no=1,
        )

    # Also verify end-to-end without a duplicate column masking the misclassification:
    # replace the 2010 cash-credits header with the stacked spurious header.
    base_items = [
        item
        for item in _two_year_2009_2010_page(
            [("99502849", "Musterstadt", "4 300", "1 300", "430", "2 300", "230", "")]
        )
        if not (item[0] == 335.5 and item[1] in {515.5, 505.5, 495.5})
    ]
    for idx, line in enumerate(stacked_lines):
        base_items.append((335.5, 525.5 - idx * 8.0, line))
    pdf = build_text_pdf(tmp_path / "spurious_head.pdf", pages=[base_items])
    with pytest.raises(DebtPdfError, match=r"unknown column header"):
        read_debt_pdf(pdf)
