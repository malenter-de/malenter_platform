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
            # Kreisfreie Stadt (synthetic key)
            (
                "99100000",
                "Musterstadt, Kreisfreie Stadt",
                80000,
                22446688,
                -8.456,
                280.5836,
                22446688,
                -8.456,
                280.5836,
                22446688,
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
                "99500100",
                "Kreisverwaltung Musterkreis",
                150000,
                19876543,
                -4.25,
                132.51,
                19476543,
                -4.1,
                129.84,
                19476543,
                "–",
                400000,
                "–",
            ),
            # Amtsverwaltung ([3:6] == 999 -> skipped)
            (
                "99599991",
                "Amtsverwaltung Musteramt",
                7500,
                312450,
                -3.5,
                41.66,
                312450,
                -3.5,
                41.66,
                312450,
                "–",
                "–",
                "–",
            ),
            # Kreisangehörige Gemeinde with both non-public and public debt
            (
                "99502849",
                "Beispielgemeinde",
                10000,
                12400000,
                15.254,
                1240.004,
                11400000,
                16.0,
                1140.0,
                10200000,
                1200000,
                1000000,
                "–",
            ),
            # Debt-free municipality (dashes and '×')
            ("99502949", "Schuldenfrei", 1000, "–", "×", "–", "–", "×", "–", "–", "–", "–", "–"),
        ],
    )

    result = read_debt_workbook(wb_path)
    assert result.reference_date == date(2024, 12, 31)
    assert result.fiscal_year == 2024
    assert result.key_kind == "gem_gv"
    assert result.unit_multiplier == 1
    assert len(result.records) == 3

    assert result.records[0].key == "99100000"
    assert result.records[0].total_eur == Decimal("22446688")
    assert result.records[0].per_resident_eur == Decimal("280.58")
    assert result.records[0].yoy_change_pct == Decimal("-8.46")
    assert result.records[0].cash_credits_eur == Decimal("0")
    assert result.records[0].public_sector_total_eur == Decimal("0")

    assert result.records[1] == MunicipalityDebt(
        key="99502849",
        name="Beispielgemeinde",
        total_eur=Decimal("12400000"),
        per_resident_eur=Decimal("1240.00"),
        yoy_change_pct=Decimal("15.25"),
        non_public_total_eur=Decimal("11400000"),
        investment_credits_eur=Decimal("10200000"),
        cash_credits_eur=Decimal("1200000"),
        public_sector_total_eur=Decimal("1000000"),
        public_cash_credits_eur=Decimal("0"),
        total_cash_credits_eur=Decimal("1200000"),
    )
    assert dict(result.records[1].to_indicator_values()) == {
        "debt_core_total": Decimal("12400000"),
        "debt_core_per_resident": Decimal("1240.00"),
        "debt_core_yoy_pct": Decimal("15.25"),
        "debt_non_public_total": Decimal("11400000"),
        "debt_investment_credits": Decimal("10200000"),
        "debt_cash_credits": Decimal("1200000"),
        "debt_cash_credits_total": Decimal("1200000"),
        "debt_public_sector_total": Decimal("1000000"),
    }

    assert result.records[2].key == "99502949"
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
            # 8200 + 1350 = 9550, total 9551 (+1 T€ independent rounding diff)
            (
                "99502849",
                "Beispielgemeinde",
                12000,
                9551,
                9.5,
                796,
                8200,
                8.5,
                683,
                6900,
                1300,
                1350,
                "–",
            ),
            # String '0' for small positive amount (< 500 EUR in thousands table)
            ("99502949", "Kleindorf", 620, "0", "×", "0", "0", "×", "–", "0", "–", "–", "–"),
        ],
    )

    result = read_debt_workbook(wb_path)
    assert result.reference_date == date(2022, 12, 31)
    assert result.unit_multiplier == 1000
    assert result.records[0].total_eur == Decimal("9551000")
    assert result.records[0].per_resident_eur == Decimal("796.00")
    assert result.records[0].non_public_total_eur == Decimal("8200000")
    assert result.records[0].investment_credits_eur == Decimal("6900000")
    assert result.records[0].cash_credits_eur == Decimal("1300000")
    assert result.records[0].public_sector_total_eur == Decimal("1350000")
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
                "99502849",
                "Beispielgemeinde",
                10000,
                12400000,
                10.0,
                1240.0,
                11400000,
                10.0,
                1140.0,
                10200000,
                1200001,  # off by 1 EUR in whole-euro file
                1000000,
                "–",
            ),
        ],
    )
    with pytest.raises(DebtWorkbookError, match=r"99502849.*10200000.*1200001.*11400000"):
        read_debt_workbook(bad_exact)

    bad_thousands = build_debt_workbook(
        tmp_path / "bad_thousands.xlsx",
        year=2022,
        unit_label="1 000 Euro",
        per_resident_label="pro Kopf\nin Euro",
        rows=[
            (
                "99502849",
                "Beispielgemeinde",
                12000,
                9554,  # 8200 + 1350 = 9550 -> off by 4000 EUR > 1000 EUR
                9.5,
                796,
                8200,
                8.5,
                683,
                6900,
                1300,
                1350,
                "–",
            ),
        ],
    )
    with pytest.raises(DebtWorkbookError, match=r"99502849.*8200000.*1350000.*9554000"):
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
            ("99502849", "Beispielgemeinde", 10000, 1000, 0, 0.1, 1000, 0, 0.1, 1000, "–", "–", "–")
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
                "99995028",
                "Musterstadt",
                10000,
                7700000,
                5.0,
                770.0,
                7700000,
                5.0,
                770.0,
                6600000,
                1100000,
                "–",
                "–",
            ),
        ],
    )
    result = read_debt_workbook(wb_path)
    assert result.key_kind == "ags"
    assert len(result.records) == 1
    assert result.records[0].key == "99995028"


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
                520000,
                4.0,
                43.33,
                520000,
                4.0,
                43.33,
                None,
                520000,
                "–",
                "–",
            ),
        ],
    )
    with pytest.raises(DebtWorkbookError, match=r"row \d+.*99502849.*Investitions|blank|empty"):
        read_debt_workbook(blank_inv)


@pytest.mark.unit
def test_read_debt_workbook_reads_public_cash_credits_and_sums_total_cash_credits(
    tmp_path: Path,
    build_debt_workbook: Any,
) -> None:
    """Full workbooks read public-sector cash credits (col 13) and emit total cash credits (M1/M2)."""
    wb_path = build_debt_workbook(
        tmp_path / "debt_2023_public_cash.xlsx",
        year=2023,
        unit_label="1 000 Euro",
        per_resident_label="pro Kopf\nin Euro",
        rows=[
            # Non-public cash is '–' (0), public cash is 1350 (<= public total 1800).
            (
                "99502849",
                "Musterstadt",
                10000,
                8130,
                5.0,
                813,
                6330,
                4.0,
                633,
                6330,
                "–",
                1800,
                1350,
            ),
        ],
    )
    result = read_debt_workbook(wb_path)
    rec = result.records[0]
    assert rec.cash_credits_eur == Decimal("0")
    assert getattr(rec, "public_cash_credits_eur", None) == Decimal("1350000")
    assert getattr(rec, "total_cash_credits_eur", None) == Decimal("1350000")
    ind_map = dict(rec.to_indicator_values())
    assert ind_map["debt_cash_credits"] == Decimal("0")
    assert ind_map["debt_cash_credits_total"] == Decimal("1350000")

    bad_pub_cash = build_debt_workbook(
        tmp_path / "debt_2023_bad_public_cash.xlsx",
        year=2023,
        unit_label="1 000 Euro",
        per_resident_label="pro Kopf\nin Euro",
        rows=[
            # Public cash (2500) exceeds public total (1800).
            (
                "99502849",
                "Musterstadt",
                10000,
                8130,
                5.0,
                813,
                6330,
                4.0,
                633,
                6330,
                "–",
                1800,
                2500,
            ),
        ],
    )
    with pytest.raises(DebtWorkbookError, match=r"public.*cash|Kassen"):
        read_debt_workbook(bad_pub_cash)
