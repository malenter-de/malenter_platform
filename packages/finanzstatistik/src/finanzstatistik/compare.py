"""Cross-source comparison checks for indicators measuring the same concept.

When two independent official sources publish the same municipal measure
(core-budget debt per resident; property tax B revenue per resident), both
stay separate series in the dataset and read API. This module compares each
pair year by year and reports differences exceeding whole-euro rounding.
Knows no municipality.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final, Literal

from finanzstatistik.answers import IndicatorRow, PublishedFinanceStatsRelease

DEFAULT_ROUNDING_TOLERANCE: Final[Decimal] = Decimal("0.50")


@dataclass(frozen=True)
class CrossSourcePair:
    """One pair of indicators measuring the same concept from two sources."""

    name: str
    left_indicator: str
    right_indicator: str
    unit: str
    rounding_tolerance: Decimal = DEFAULT_ROUNDING_TOLERANCE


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


_DE_NUM = r"(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?"
_DE_UNIT = r"(?:Tsd\.\s*(?:Euro|EUR|€)|Mio\.\s*(?:Euro|EUR|€)|Euro|EUR|€)"
_DE_AMOUNT_RE = re.compile(
    rf"(?P<p1>{_DE_NUM})\s+von\s+(?:insgesamt\s+)?(?P<p2>{_DE_NUM})\s*(?P<pu>{_DE_UNIT})"
    rf"|(?P<s1>{_DE_NUM})\s*(?P<su>{_DE_UNIT})",
    re.IGNORECASE,
)

_EN_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_EN_UNIT = r"(?:thousand\s+(?:EUR|euros?)|million\s+(?:EUR|euros?)|EUR|euros?|€)"
_EN_AMOUNT_RE = re.compile(
    rf"(?P<p1>{_EN_NUM})\s+of\s+(?:the\s+)?(?P<p2>{_EN_NUM})\s*(?P<pu>{_EN_UNIT})"
    rf"|(?P<s1>{_EN_NUM})\s*(?P<su>{_EN_UNIT})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class BreakAmountMismatch:
    """One discrepancy between an amount typed in a ``[[breaks]]`` text and released figures."""

    source_key: str
    fiscal_year: int
    amount: Decimal | None
    reason: str


def _parse_amount(number_text: str, unit_text: str, lang: Literal["de", "en"]) -> Decimal:
    normalised = (
        number_text.replace(".", "").replace(",", ".")
        if lang == "de"
        else number_text.replace(",", "")
    )
    value = Decimal(normalised)
    unit_lower = unit_text.lower()
    if unit_lower.startswith(("tsd.", "thousand")):
        value *= Decimal(1000)
    elif unit_lower.startswith(("mio.", "million")):
        value *= Decimal(1_000_000)
    return value


def extract_break_amounts(text: str, lang: Literal["de", "en"]) -> tuple[Decimal, ...]:
    """Extract currency amounts typed in a German or English ``[[breaks]]`` sentence.

    Recognises plain euro amounts (``185 von 492 Euro``, ``185 of the 492 EUR``)
    and scaled amounts (``2.000 Tsd. Euro``, ``2,000 of the 5,335 thousand EUR``,
    ``1,5 Mio. Euro``), scaled to whole euros / EUR per resident. Calendar years
    without a currency unit are ignored.
    """
    pattern = _DE_AMOUNT_RE if lang == "de" else _EN_AMOUNT_RE
    found: list[Decimal] = []
    for match in pattern.finditer(text):
        if match.group("p1") is not None:
            unit = match.group("pu")
            found.append(_parse_amount(match.group("p1"), unit, lang))
            found.append(_parse_amount(match.group("p2"), unit, lang))
        else:
            found.append(_parse_amount(match.group("s1"), match.group("su"), lang))
    return tuple(found)


def check_break_text_amounts(
    breaks: Sequence[tuple[str, int, str, str]],
    values_by_source_year: Mapping[tuple[str, int], Collection[Decimal]],
) -> tuple[BreakAmountMismatch, ...]:
    """Verify every currency amount typed in ``[[breaks]]`` texts against released values.

    Args:
        breaks: Sequence of ``(source_key, fiscal_year, text_de, text_en)`` tuples.
        values_by_source_year: Released indicator values keyed by
            ``(source_key, fiscal_year)``.

    Returns:
        Empty tuple when every DE/EN break text agrees and every typed amount
        matches a released value for that source and year; otherwise every
        mismatch found.
    """
    seen: set[tuple[str, int, str, str]] = set()
    mismatches: list[BreakAmountMismatch] = []
    for entry in breaks:
        if entry in seen:
            continue
        seen.add(entry)
        source_key, fiscal_year, text_de, text_en = entry
        de_amounts = extract_break_amounts(text_de, "de")
        en_amounts = extract_break_amounts(text_en, "en")
        de_norm = sorted(a.normalize() for a in de_amounts)
        en_norm = sorted(a.normalize() for a in en_amounts)
        if de_norm != en_norm:
            mismatches.append(
                BreakAmountMismatch(
                    source_key=source_key,
                    fiscal_year=fiscal_year,
                    amount=None,
                    reason=(
                        f"DE and EN break texts state different amounts: "
                        f"de={de_amounts!r} vs en={en_amounts!r}"
                    ),
                )
            )
        if not de_amounts:
            continue
        released = values_by_source_year.get((source_key, fiscal_year), ())
        released_norm = {val.normalize() for val in released}
        for amount in de_amounts:
            if amount.normalize() not in released_norm:
                mismatches.append(
                    BreakAmountMismatch(
                        source_key=source_key,
                        fiscal_year=fiscal_year,
                        amount=amount,
                        reason=(
                            f"typed amount {amount} not found among released values "
                            f"{sorted(released)} for ({source_key!r}, {fiscal_year})"
                        ),
                    )
                )
    return tuple(mismatches)


def check_release_break_amounts(
    release: PublishedFinanceStatsRelease,
) -> tuple[BreakAmountMismatch, ...]:
    """Check every currency amount typed in a released dataset's breaks against its rows."""
    values_by_source_year: dict[tuple[str, int], list[Decimal]] = defaultdict(list)
    for row in release.rows:
        values_by_source_year[(row.source_key, row.fiscal_year)].append(row.value)
    breaks = tuple(
        (brk.source_key, brk.fiscal_year, brk.text_de, brk.text_en) for brk in release.breaks
    )
    return check_break_text_amounts(breaks, values_by_source_year)
