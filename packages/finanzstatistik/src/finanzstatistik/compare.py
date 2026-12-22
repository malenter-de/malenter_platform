"""Cross-source comparison checks for indicators measuring the same concept.

When two independent official sources publish the same municipal measure
(core-budget debt per resident; property tax B revenue per resident; the three
tax rates), both stay separate series in the dataset and read API. This module
compares each pair year by year: euro figures may differ by whole-euro
rounding, tax rates not at all.
Knows no municipality.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from finanzstatistik.answers import IndicatorRow

DEFAULT_ROUNDING_TOLERANCE: Final[Decimal] = Decimal("0.50")
EXACT_RATE_TOLERANCE: Final[Decimal] = Decimal("0")


@dataclass(frozen=True)
class CrossSourcePair:
    """One pair of indicators measuring the same concept from two sources."""

    name: str
    left_indicator: str
    right_indicator: str
    unit: str
    rounding_tolerance: Decimal = DEFAULT_ROUNDING_TOLERANCE


TAX_RATE_CROSS_SOURCE_PAIRS: Final[tuple[CrossSourcePair, ...]] = (
    CrossSourcePair(
        name="property_tax_a_rate",
        left_indicator="bylaw_property_tax_a_rate",
        right_indicator="property_tax_a_rate",
        unit="percent",
        rounding_tolerance=EXACT_RATE_TOLERANCE,
    ),
    CrossSourcePair(
        name="property_tax_b_rate",
        left_indicator="bylaw_property_tax_b_rate",
        right_indicator="property_tax_b_rate",
        unit="percent",
        rounding_tolerance=EXACT_RATE_TOLERANCE,
    ),
    CrossSourcePair(
        name="trade_tax_rate",
        left_indicator="bylaw_trade_tax_rate",
        right_indicator="trade_tax_rate",
        unit="percent",
        rounding_tolerance=EXACT_RATE_TOLERANCE,
    ),
)

CROSS_SOURCE_PAIRS: Final[tuple[CrossSourcePair, ...]] = (
    CrossSourcePair(
        name="debt_per_resident",
        left_indicator="debt_core_per_resident",
        right_indicator="wegweiser_debt_core_per_resident",
        unit="EUR_per_resident",
        rounding_tolerance=DEFAULT_ROUNDING_TOLERANCE,
    ),
    CrossSourcePair(
        name="property_tax_b_per_resident",
        left_indicator="property_tax_b_per_resident",
        right_indicator="grundsteuer_b_per_resident",
        unit="EUR_per_resident",
        rounding_tolerance=DEFAULT_ROUNDING_TOLERANCE,
    ),
    *TAX_RATE_CROSS_SOURCE_PAIRS,
)


@dataclass(frozen=True)
class YearComparison:
    """Comparison of one overlapping fiscal year between two series."""

    pair_name: str
    fiscal_year: int
    left_indicator: str
    left_value: Decimal
    right_indicator: str
    right_value: Decimal
    difference: Decimal
    abs_difference: Decimal
    exceeds_rounding: bool


@dataclass(frozen=True)
class PairComparisonReport:
    """Comparison result for one cross-source pair across all overlapping years."""

    pair: CrossSourcePair
    comparisons: tuple[YearComparison, ...]

    @property
    def overlapping_years(self) -> tuple[int, ...]:
        """Fiscal years present in both series, ascending."""
        return tuple(item.fiscal_year for item in self.comparisons)

    @property
    def differences_above_rounding(self) -> tuple[YearComparison, ...]:
        """Years where ``abs(left - right) > pair.rounding_tolerance``."""
        return tuple(item for item in self.comparisons if item.exceeds_rounding)


def compare_series(
    pair: CrossSourcePair,
    left: Mapping[int, Decimal],
    right: Mapping[int, Decimal],
) -> PairComparisonReport:
    """Compare two year-keyed series for every overlapping fiscal year."""
    overlapping = sorted(set(left) & set(right))
    items: list[YearComparison] = []
    for year in overlapping:
        left_val = left[year]
        right_val = right[year]
        diff = left_val - right_val
        abs_diff = abs(diff)
        items.append(
            YearComparison(
                pair_name=pair.name,
                fiscal_year=year,
                left_indicator=pair.left_indicator,
                left_value=left_val,
                right_indicator=pair.right_indicator,
                right_value=right_val,
                difference=diff,
                abs_difference=abs_diff,
                exceeds_rounding=abs_diff > pair.rounding_tolerance,
            )
        )
    return PairComparisonReport(pair=pair, comparisons=tuple(items))


def compare_observations(
    by_indicator: Mapping[str, Mapping[int, Decimal]],
    pairs: Sequence[CrossSourcePair] = CROSS_SOURCE_PAIRS,
) -> tuple[PairComparisonReport, ...]:
    """Compare every configured cross-source pair from an ``{indicator: {year: value}}`` map."""
    return tuple(
        compare_series(
            pair,
            by_indicator.get(pair.left_indicator, {}),
            by_indicator.get(pair.right_indicator, {}),
        )
        for pair in pairs
    )


def compare_indicator_rows(
    rows: Sequence[IndicatorRow],
    *,
    ars: str | None = None,
    pairs: Sequence[CrossSourcePair] = CROSS_SOURCE_PAIRS,
) -> tuple[PairComparisonReport, ...]:
    """Compare every configured cross-source pair across released :class:`IndicatorRow` items."""
    selected = [row for row in rows if ars is None or row.ars == ars]
    distinct_areas = {row.ars for row in selected}
    if len(distinct_areas) > 1:
        msg = (
            f"compare_indicator_rows received multiple areas {sorted(distinct_areas)}; "
            "pass 'ars' to select one area"
        )
        raise ValueError(msg)

    by_indicator: dict[str, dict[int, Decimal]] = defaultdict(dict)
    for row in selected:
        by_indicator[row.indicator][row.fiscal_year] = row.value

    return compare_observations(by_indicator, pairs=pairs)


def verify_tax_rate_agreement(
    by_indicator: Mapping[str, Mapping[int, Decimal]],
) -> tuple[PairComparisonReport, ...]:
    """Verify exact agreement between budget-bylaw and Realsteuer tax rates on every overlapping year.

    Raises:
        ValueError: If any overlapping fiscal year differs between a bylaw rate
            and the corresponding statistical-office real-tax rate.
    """
    reports = compare_observations(by_indicator, pairs=TAX_RATE_CROSS_SOURCE_PAIRS)
    mismatches: list[str] = []
    for report in reports:
        for item in report.differences_above_rounding:
            mismatches.append(
                f"{item.pair_name} {item.fiscal_year}: "
                f"{item.left_indicator}={item.left_value} vs "
                f"{item.right_indicator}={item.right_value}"
            )
    if mismatches:
        msg = (
            "Budget bylaw tax rates disagree with Realsteuervergleich on overlapping year(s): "
            + ("; ".join(mismatches))
        )
        raise ValueError(msg)
    return reports


def format_comparison_report(reports: Sequence[PairComparisonReport]) -> str:
    """Format a human-readable summary of all cross-source pair comparisons."""
    lines: list[str] = []
    for report in reports:
        pair = report.pair
        above = report.differences_above_rounding
        lines.append(
            f"{pair.name} ({pair.left_indicator} vs {pair.right_indicator}, "
            f"tolerance <= {pair.rounding_tolerance} {pair.unit}): "
            f"{len(report.comparisons)} overlapping year(s), "
            f"{len(above)} difference(s) above rounding"
        )
        for item in above:
            sign = "+" if item.difference > 0 else ""
            lines.append(
                f"  {item.fiscal_year}: left={item.left_value} right={item.right_value} "
                f"diff={sign}{item.difference}"
            )
    return "\n".join(lines)
