"""Unit tests for cross-source comparison checks (``finanzstatistik.compare``)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from finanzstatistik.answers import IndicatorRow
from finanzstatistik.compare import (
    CROSS_SOURCE_PAIRS,
    compare_indicator_rows,
    compare_observations,
    format_comparison_report,
)

pytestmark = pytest.mark.unit


def _row(ars: str, year: int, indicator: str, value: str, source_key: str) -> IndicatorRow:
    return IndicatorRow(
        ars=ars,
        area_name="Musterstadt",
        fiscal_year=year,
        indicator=indicator,
        value=Decimal(value),
        unit="EUR_per_resident",
        source_key=source_key,
        source_title="Source",
        publisher="Publisher",
        licence="DL-DE-BY-2.0",
        official_url="https://example.invalid/file",
        sha256="a" * 64,
    )


def test_compare_observations_separates_rounding_from_real_differences() -> None:
    reports = compare_observations(
        {
            "debt_core_per_resident": {
                2020: Decimal("900.00"),
                2022: Decimal("1450.00"),
                2024: Decimal("1640.40"),
            },
            "wegweiser_debt_core_per_resident": {
                2020: Decimal("900"),
                2022: Decimal("1465"),
                2024: Decimal("1640"),
            },
            "property_tax_b_per_resident": {
                2022: Decimal("210.45"),
                2023: Decimal("215.90"),
            },
            "grundsteuer_b_per_resident": {
                2022: Decimal("210"),
                2023: Decimal("214"),
            },
        }
    )
    assert [r.pair.name for r in reports] == [p.name for p in CROSS_SOURCE_PAIRS]

    debt_rep, gb_rep = reports
    assert debt_rep.overlapping_years == (2020, 2022, 2024)
    # 2020 exact, 2024 within <= 0.50 rounding; only 2022 exceeds rounding.
    assert [c.fiscal_year for c in debt_rep.differences_above_rounding] == [2022]
    assert debt_rep.differences_above_rounding[0].difference == Decimal("-15.00")

    assert gb_rep.overlapping_years == (2022, 2023)
    assert [c.fiscal_year for c in gb_rep.differences_above_rounding] == [2023]
    assert gb_rep.differences_above_rounding[0].difference == Decimal("1.90")

    text = format_comparison_report(reports)
    assert "debt_per_resident" in text
    assert "2022: left=1450.00 right=1465 diff=-15.00" in text
    assert "2023: left=215.90 right=214 diff=+1.90" in text


def test_compare_indicator_rows_refuses_ambiguous_multi_area_without_ars() -> None:
    rows = (
        _row("999950028028", 2024, "debt_core_per_resident", "1640.00", "debt"),
        _row("999950028028", 2024, "wegweiser_debt_core_per_resident", "1640.00", "ww"),
        _row("999950001001", 2024, "debt_core_per_resident", "500.00", "debt"),
    )
    with pytest.raises(ValueError, match=r"multiple areas"):
        compare_indicator_rows(rows)

    selected = compare_indicator_rows(rows, ars="999950028028")
    assert selected[0].overlapping_years == (2024,)
    assert selected[0].differences_above_rounding == ()
