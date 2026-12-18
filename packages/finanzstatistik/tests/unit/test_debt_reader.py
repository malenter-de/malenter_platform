"""Unit tests for the core-budget debt XLSX workbook reader."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from finanzstatistik.debt_reader import (
    DebtWorkbookError,
    MunicipalityDebt,
    read_debt_workbook,
)


@pytest.mark.unit
def test_read_debt_workbook_whole_euros_parses_all_figures_and_skips_districts_and_aemter(
    tmp_path: Path,
    build_debt_workbook: Any,
) -> None:
    """Whole-euro workbook parses total, per-resident, YoY, non-public/public split and skips non-municipalities."""
    wb_path = build_debt_workbook(
        tmp_path / "debt_2024.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            # Kreisfreie Stadt
            (
                "00100000",
                "Musterstadt, Kreisfreie Stadt",
                90000,
                28472783,
                -11.361294,
                316.364255,
                28472783,
                -11.361294,
                316.364255,
                28472783,
                "–",
                "–",
                "–",
            ),
            # District header (no key)
            (
                "",
                "Kreis Musterkreis",
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            ),
            # Kreisverwaltung (ends in 00, not kreisfreie Stadt -> skipped)
            (
                "05500100",
                "Kreisverwaltung Musterkreis",
                200000,
                27508843,
                -6.01,
                137.54,
                27228663,
                -5.99,
                136.14,
                27228663,
                "–",
                280180,
                "–",
            ),
            # Amtsverwaltung ([3:6] == 999 -> skipped)
            (
                "05599991",
                "Amtsverwaltung Musteramt",
                8500,
                398198,
                -4.6,
                46.85,
                398198,
                -4.6,
                46.85,
                398198,
                "–",
                "–",
                "–",
            ),
            # Kreisangehörige Gemeinde with both non-public and public debt
            (
                "05502849",
                "Beispielgemeinde",
                10000,
                12500000,
                15.254,
                1250.004,
                11500000,
                16.0,
                1150.0,
                10000000,
                1500000,
                1000000,
                "–",
            ),
            # Debt-free municipality (dashes and '×')
            ("05502949", "Schuldenfrei", 1000, "–", "×", "–", "–", "×", "–", "–", "–", "–", "–"),
        ],
    )

    result = read_debt_workbook(wb_path)
    assert result.reference_date == date(2024, 12, 31)
    assert result.fiscal_year == 2024
    assert result.key_kind == "gem_gv"
    assert result.unit_multiplier == 1
    assert len(result.records) == 3

    assert result.records[0].key == "00100000"
    assert result.records[0].total_eur == Decimal("28472783")
    assert result.records[0].per_resident_eur == Decimal("316.36")
    assert result.records[0].yoy_change_pct == Decimal("-11.36")
    assert result.records[0].cash_credits_eur == Decimal("0")
    assert result.records[0].public_sector_total_eur == Decimal("0")

    assert result.records[1] == MunicipalityDebt(
        key="05502849",
        name="Beispielgemeinde",
        total_eur=Decimal("12500000"),
        per_resident_eur=Decimal("1250.00"),
        yoy_change_pct=Decimal("15.25"),
        non_public_total_eur=Decimal("11500000"),
        investment_credits_eur=Decimal("10000000"),
        cash_credits_eur=Decimal("1500000"),
        public_sector_total_eur=Decimal("1000000"),
    )
    assert dict(result.records[1].to_indicator_values()) == {
        "debt_core_total": Decimal("12500000"),
        "debt_core_per_resident": Decimal("1250.00"),
        "debt_core_yoy_pct": Decimal("15.25"),
        "debt_non_public_total": Decimal("11500000"),
        "debt_investment_credits": Decimal("10000000"),
        "debt_cash_credits": Decimal("1500000"),
        "debt_public_sector_total": Decimal("1000000"),
    }

    assert result.records[2].key == "05502949"
    assert result.records[2].total_eur == Decimal("0")
    assert result.records[2].yoy_change_pct is None
    assert "debt_core_yoy_pct" not in dict(result.records[2].to_indicator_values())


@pytest.mark.unit
def test_read_debt_workbook_thousands_scales_to_euros_and_allows_independent_rounding_of_one_unit(
    tmp_path: Path,
    build_debt_workbook: Any,
) -> None:
    """A ``1 000 Euro`` table multiplies EUR totals by 1000 and allows <= 1000 EUR rounding diff."""
    wb_path = build_debt_workbook(
        tmp_path / "debt_2022.xlsx",
        year=2022,
        unit_label="1 000 Euro",
        per_resident_label="pro Kopf\nin Euro",
        sheet_name="Tabelle_Schulden",
        include_cover=False,
        header_row_offset=3,
        col_offset=2,
        rows=[
            # 17377 + 1179 = 18556, total 18557 (+1 T€ independent rounding diff)
            (
                "05502849",
                "Beispielgemeinde",
                10921,
                18557,
                12.2,
                1699,
                17377,
                11,
                1591,
                15877,
                1500,
                1179,
                "–",
            ),
            # String '0' for small positive amount (< 500 EUR in thousands table)
            ("05502949", "Kleindorf", 500, "0", "×", "0", "0", "×", "–", "0", "–", "–", "–"),
        ],
    )

    result = read_debt_workbook(wb_path)
    assert result.reference_date == date(2022, 12, 31)
    assert result.unit_multiplier == 1000
    assert result.records[0].total_eur == Decimal("18557000")
    assert result.records[0].per_resident_eur == Decimal("1699.00")
    assert result.records[0].non_public_total_eur == Decimal("17377000")
    assert result.records[0].investment_credits_eur == Decimal("15877000")
    assert result.records[0].cash_credits_eur == Decimal("1500000")
    assert result.records[0].public_sector_total_eur == Decimal("1179000")
    assert result.records[1].total_eur == Decimal("0")


@pytest.mark.unit
def test_read_debt_workbook_non_public_only_yields_matching_indicators_without_overall_total(
    tmp_path: Path,
    build_debt_workbook: Any,
) -> None:
    """A non-public-only workbook (like 2021) loads matching non-public indicators only (M2)."""
    wb_path = build_debt_workbook(
        tmp_path / "debt_2021_nonpublic.xlsx",
        year=2021,
        unit_label="1 000 Euro",
        non_public_only=True,
        title_text="Schulden der kommunalen Kernhaushalte beim nicht-öffentlichen Bereich in Musterland 2021",
        rows=[
            ("99502849", "Beispielgemeinde", 12000, 8400, 12.5, 6100, 2300, 700),
            ("99502949", "Schuldenfrei", 2500, "-", "x", "-", "-", "-"),
        ],
    )

    result = read_debt_workbook(wb_path)
    assert result.reference_date == date(2021, 12, 31)
    assert result.fiscal_year == 2021
    assert result.unit_multiplier == 1000
    assert len(result.records) == 2

    rec = result.records[0]
    assert rec.total_eur is None
    assert rec.per_resident_eur is None
    assert rec.yoy_change_pct is None
    assert rec.public_sector_total_eur is None
    assert rec.non_public_total_eur == Decimal("8400000")
    assert rec.investment_credits_eur == Decimal("6100000")
    assert rec.cash_credits_eur == Decimal("2300000")
    assert dict(rec.to_indicator_values()) == {
        "debt_non_public_total": Decimal("8400000"),
        "debt_investment_credits": Decimal("6100000"),
        "debt_cash_credits": Decimal("2300000"),
    }
    assert result.records[1].non_public_total_eur == Decimal("0")

    bad_nonpub = build_debt_workbook(
        tmp_path / "debt_2021_bad_sum.xlsx",
        year=2021,
        unit_label="1 000 Euro",
        non_public_only=True,
        title_text="Schulden der kommunalen Kernhaushalte beim nicht-öffentlichen Bereich in Musterland 2021",
        rows=[("99502849", "Beispielgemeinde", 12000, 8400, 12.5, 6100, 2305, 700)],
    )
    with pytest.raises(DebtWorkbookError, match=r"99502849.*6100000.*2305000.*8400000"):
        read_debt_workbook(bad_nonpub)


@pytest.mark.unit
def test_read_debt_workbook_refuses_sum_mismatches(
    tmp_path: Path,
    build_debt_workbook: Any,
) -> None:
    """Whole-euro workbooks refuse any sum mismatch; thousands workbooks refuse > 1000 EUR."""
    bad_exact = build_debt_workbook(
        tmp_path / "bad_exact.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            (
                "05502849",
                "Beispielgemeinde",
                10000,
                12500000,
                10.0,
                1250.0,
                11500000,
                10.0,
                1150.0,
                10000000,
                1500001,  # off by 1 EUR in whole-euro file
                1000000,
                "–",
            ),
        ],
    )
    with pytest.raises(DebtWorkbookError, match=r"05502849.*10000000.*1500001.*11500000"):
        read_debt_workbook(bad_exact)

    bad_thousands = build_debt_workbook(
        tmp_path / "bad_thousands.xlsx",
        year=2022,
        unit_label="1 000 Euro",
        per_resident_label="pro Kopf\nin Euro",
        rows=[
            (
                "05502849",
                "Beispielgemeinde",
                10000,
                18559,  # 17377 + 1179 = 18556 -> off by 3000 EUR > 1000 EUR
                12.2,
                1856,
                17377,
                11.0,
                1738,
                15877,
                1500,
                1179,
                "–",
            ),
        ],
    )
    with pytest.raises(DebtWorkbookError, match=r"05502849.*17377000.*1179000.*18559000"):
        read_debt_workbook(bad_thousands)


@pytest.mark.unit
def test_read_debt_workbook_refuses_missing_table_missing_date_or_missing_file(
    tmp_path: Path,
    build_debt_workbook: Any,
) -> None:
    """Missing table headers, missing reference dates and missing files raise DebtWorkbookError."""
    no_table = tmp_path / "no_table.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Hinweise"
    ws.cell(row=1, column=1, value="Stand am 31.12.2024")
    wb.save(no_table)
    wb.close()
    with pytest.raises(DebtWorkbookError, match=r"Schlüssel|Gebietskörperschaft|Insgesamt"):
        read_debt_workbook(no_table)

    no_date = build_debt_workbook(
        tmp_path / "no_date.xlsx",
        year=2024,
        include_cover=False,
        title_text="Schulden der kommunalen Kernhaushalte – Gemeindetabelle",
        rows=[
            ("05502849", "Beispielgemeinde", 10000, 1000, 0, 0.1, 1000, 0, 0.1, 1000, "–", "–", "–")
        ],
    )
    with pytest.raises(DebtWorkbookError, match=r"reference date|31\.12\."):
        read_debt_workbook(no_date)

    with pytest.raises(DebtWorkbookError, match=r"not found"):
        read_debt_workbook(tmp_path / "missing.xlsx")


@pytest.mark.unit
def test_read_debt_workbook_supports_ags_key_column(
    tmp_path: Path,
    build_debt_workbook: Any,
) -> None:
    """A workbook declaring an ``AGS`` key column sets ``key_kind == 'ags'`` and keeps all 8-digit keys."""
    wb_path = build_debt_workbook(
        tmp_path / "debt_ags_2024.xlsx",
        year=2024,
        key_header="AGS",
        rows=[
            (
                "99055028",
                "Musterstadt",
                10000,
                5000000,
                5.0,
                500.0,
                5000000,
                5.0,
                500.0,
                4000000,
                1000000,
                "–",
                "–",
            ),
        ],
    )
    result = read_debt_workbook(wb_path)
    assert result.key_kind == "ags"
    assert len(result.records) == 1
    assert result.records[0].key == "99055028"


@pytest.mark.unit
def test_read_debt_workbook_refuses_blank_amount_cells(
    tmp_path: Path,
    build_debt_workbook: Any,
) -> None:
    """Blank (None) amount cells are not documented as zero and must raise DebtWorkbookError (L3)."""
    blank_total = build_debt_workbook(
        tmp_path / "blank_total.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            (
                "99502849",
                "Musterstadt",
                12000,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            ),
        ],
    )
    with pytest.raises(DebtWorkbookError, match=r"row \d+.*99502849.*Insgesamt|blank|empty"):
        read_debt_workbook(blank_total)

    blank_inv = build_debt_workbook(
        tmp_path / "blank_inv.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            (
                "99502849",
                "Musterstadt",
                12000,
                500000,
                4.0,
                41.67,
                500000,
                4.0,
                41.67,
                None,
                500000,
                "–",
                "–",
            ),
        ],
    )
    with pytest.raises(DebtWorkbookError, match=r"row \d+.*99502849.*Investitions|blank|empty"):
        read_debt_workbook(blank_inv)
