"""Cross-source comparison checks for indicators measuring the same concept.

When two independent official sources publish the same municipal measure
(core-budget debt per resident; property tax B revenue per resident; the three
tax rates), both stay separate series in the dataset and read API. This module
compares each pair year by year: euro figures may differ by whole-euro
rounding, tax rates not at all.
Knows no municipality.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from finanzstatistik.answers import IndicatorRow, PublishedFinanceStatsRelease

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


_DE_NUM = r"(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?"
_DE_UNIT = (
    r"(?:(?:Tsd\.?|Tausend)\s*(?:Euro|EUR|€)"
    r"|TEUR|T€"
    r"|(?:Mio\.?|Millionen?)\s*(?:Euro|EUR|€)"
    r"|MEUR|M€"
    r"|Euro|EUR|€)"
)
_DE_AMOUNT_RE = re.compile(
    rf"(?P<q1>{_DE_NUM})\s*(?P<qu1>{_DE_UNIT})\s+der\s+insgesamt\s+(?P<q2>{_DE_NUM})\s*(?P<qu2>{_DE_UNIT})"
    rf"|(?P<p1>{_DE_NUM})\s+von\s+(?:insgesamt\s+)?(?P<p2>{_DE_NUM})\s*(?P<pu>{_DE_UNIT})"
    rf"|(?P<s1>{_DE_NUM})\s*(?P<su>{_DE_UNIT})"
    rf"|(?P<pre_cur>EUR|€)\s*(?P<pre_num>{_DE_NUM})(?P<pre_suf>k|m|\s+Tsd\.?|\s+Tausend|\s+Mio\.?|\s+Millionen?)?(?![A-Za-z])",
    re.IGNORECASE,
)

_EN_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_EN_UNIT = (
    r"(?:thousand\s+(?:EUR|euros?|€)"
    r"|k\s*(?:EUR|euros?|€)"
    r"|TEUR|T€"
    r"|million\s+(?:EUR|euros?|€)"
    r"|m\s*(?:EUR|euros?|€)"
    r"|EUR|euros?|€)"
)
_EN_AMOUNT_RE = re.compile(
    rf"(?P<q1>{_EN_NUM})\s*(?P<qu1>{_EN_UNIT})\s+of\s+(?:the\s+)?(?P<q2>{_EN_NUM})\s*(?P<qu2>{_EN_UNIT})"
    rf"|(?P<p1>{_EN_NUM})\s+of\s+(?:the\s+)?(?P<p2>{_EN_NUM})\s*(?P<pu>{_EN_UNIT})"
    rf"|(?P<s1>{_EN_NUM})\s*(?P<su>{_EN_UNIT})"
    rf"|(?P<pre_cur>EUR|€)\s*(?P<pre_num>{_EN_NUM})(?P<pre_suf>k|m|\s+thousand|\s+million)?(?![A-Za-z])",
    re.IGNORECASE,
)

_DE_RATE_CHANGE_RE = re.compile(rf"von\s+({_DE_NUM})\s+auf\s+({_DE_NUM})\s*(?:Prozent|%)")
_EN_RATE_CHANGE_RE = re.compile(rf"from\s+({_EN_NUM})\s+to\s+({_EN_NUM})\s*(?:percent|%)")

_NUMBER_TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)*")
_MIN_CALENDAR_YEAR = 1800
_MAX_CALENDAR_YEAR = 2199

type BreakTextEntry = tuple[str, int, str, str] | tuple[str, int, str, str, Collection[str]]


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
    unit_lower = unit_text.strip().lower()
    if unit_lower.startswith(("tsd", "tausend", "teur", "t€", "thousand", "k")):
        value *= Decimal(1000)
    elif unit_lower.startswith(("mio", "million", "meur", "m€")) or unit_lower == "m":
        value *= Decimal(1_000_000)
    return value


def extract_break_amounts(text: str, lang: Literal["de", "en"]) -> tuple[Decimal, ...]:
    """Extract currency amounts typed in a German or English ``[[breaks]]`` sentence.

    Recognises plain euro amounts (``185 von 492 Euro``, ``185 of the 492 EUR``)
    and scaled amounts (``2.000 Tsd. Euro``, ``5.335 TEUR``, ``5.335 T€``,
    ``5.335 Tausend Euro``, ``5,3 Millionen Euro``, ``EUR 1,234k``,
    ``2,000 of the 5,335 thousand EUR``, ``1,5 Mio. Euro``), scaled to whole
    euros / EUR per resident. Calendar years without a currency unit are ignored.
    """
    pattern = _DE_AMOUNT_RE if lang == "de" else _EN_AMOUNT_RE
    found: list[Decimal] = []
    for match in pattern.finditer(text):
        if match.group("q1") is not None:
            found.append(_parse_amount(match.group("q1"), match.group("qu1"), lang))
            found.append(_parse_amount(match.group("q2"), match.group("qu2"), lang))
        elif match.group("p1") is not None:
            unit = match.group("pu")
            found.append(_parse_amount(match.group("p1"), unit, lang))
            found.append(_parse_amount(match.group("p2"), unit, lang))
        elif match.group("pre_num") is not None:
            unit = match.group("pre_suf") or match.group("pre_cur")
            found.append(_parse_amount(match.group("pre_num"), unit, lang))
        else:
            found.append(_parse_amount(match.group("s1"), match.group("su"), lang))
    return tuple(found)


def extract_break_rate_changes(
    text: str, lang: Literal["de", "en"]
) -> tuple[tuple[Decimal, Decimal], ...]:
    """Extract ``(before, after)`` percentages of a changed rate (``von 380 auf 540 Prozent``)."""
    pattern = _DE_RATE_CHANGE_RE if lang == "de" else _EN_RATE_CHANGE_RE
    return tuple(
        (_parse_amount(m.group(1), "", lang), _parse_amount(m.group(2), "", lang))
        for m in pattern.finditer(text)
    )


def find_unrecognised_break_numbers(text: str, lang: Literal["de", "en"]) -> tuple[str, ...]:
    """Return any non-year number in ``text`` that is no currency amount and no changed rate."""
    amounts, rates = (
        (_DE_AMOUNT_RE, _DE_RATE_CHANGE_RE) if lang == "de" else (_EN_AMOUNT_RE, _EN_RATE_CHANGE_RE)
    )
    remainder = rates.sub(" ", amounts.sub(" ", text))
    unrecognised: list[str] = []
    for match in _NUMBER_TOKEN_RE.finditer(remainder):
        token = match.group(0)
        if (
            len(token) == 4
            and token.isdigit()
            and _MIN_CALENDAR_YEAR <= int(token) <= _MAX_CALENDAR_YEAR
        ):
            continue
        unrecognised.append(token)
    return tuple(unrecognised)


def extract_break_amount_pairs(
    text: str, lang: Literal["de", "en"]
) -> tuple[tuple[Decimal, Decimal], ...]:
    """Extract ``(part, total)`` currency pairs from a ``[[breaks]]`` sentence."""
    pattern = _DE_AMOUNT_RE if lang == "de" else _EN_AMOUNT_RE
    pairs: list[tuple[Decimal, Decimal]] = []
    for match in pattern.finditer(text):
        if match.group("q1") is not None:
            pairs.append(
                (
                    _parse_amount(match.group("q1"), match.group("qu1"), lang),
                    _parse_amount(match.group("q2"), match.group("qu2"), lang),
                )
            )
        elif match.group("p1") is not None:
            unit = match.group("pu")
            pairs.append(
                (
                    _parse_amount(match.group("p1"), unit, lang),
                    _parse_amount(match.group("p2"), unit, lang),
                )
            )
    return tuple(pairs)


def check_break_text_amounts(
    breaks: Sequence[BreakTextEntry],
    values_by_source_year: Mapping[tuple[str, int], Mapping[str, Decimal] | Collection[Decimal]],
) -> tuple[BreakAmountMismatch, ...]:
    """Verify every currency amount typed in ``[[breaks]]`` texts against released values.

    Args:
        breaks: Sequence of ``(source_key, fiscal_year, text_de, text_en)`` or
            ``(source_key, fiscal_year, text_de, text_en, indicators)`` tuples.
        values_by_source_year: Released indicator values keyed by
            ``(source_key, fiscal_year)`` — either a plain collection of values
            or an ``{indicator: value}`` mapping. When both ``indicators`` and
            an indicator mapping are supplied, pair totals (or standalone
            amounts) must match one of the break's declared indicators and pair
            parts must match a distinct indicator of the same source and year.

    Returns:
        Empty tuple when every DE/EN break text agrees in amount and order,
        every ``(part, total)`` pair has ``part <= total``, and every typed
        amount matches the released figures; otherwise every mismatch found.
    """
    grouped: dict[tuple[str, int, str, str], set[str]] = {}
    for entry in breaks:
        key = (entry[0], entry[1], entry[2], entry[3])
        inds = grouped.setdefault(key, set())
        if len(entry) == 5:
            inds.update(entry[4])

    mismatches: list[BreakAmountMismatch] = []
    for (source_key, fiscal_year, text_de, text_en), indicators in grouped.items():
        for lang_code, text in (("de", text_de), ("en", text_en)):
            unrecognised = find_unrecognised_break_numbers(text, lang_code)
            if unrecognised:
                mismatches.append(
                    BreakAmountMismatch(
                        source_key=source_key,
                        fiscal_year=fiscal_year,
                        amount=None,
                        reason=(
                            f"unrecognised non-year number(s) in {lang_code.upper()} break text: "
                            f"{unrecognised!r}"
                        ),
                    )
                )
        de_amounts = extract_break_amounts(text_de, "de")
        en_amounts = extract_break_amounts(text_en, "en")
        de_norm = [a.normalize() for a in de_amounts]
        en_norm = [a.normalize() for a in en_amounts]
        if de_norm != en_norm:
            mismatches.append(
                BreakAmountMismatch(
                    source_key=source_key,
                    fiscal_year=fiscal_year,
                    amount=None,
                    reason=(
                        f"DE and EN break texts state different amounts or order: "
                        f"de={de_amounts!r} vs en={en_amounts!r}"
                    ),
                )
            )
        de_rates = extract_break_rate_changes(text_de, "de")
        en_rates = extract_break_rate_changes(text_en, "en")
        if de_rates != en_rates:
            mismatches.append(
                BreakAmountMismatch(
                    source_key=source_key,
                    fiscal_year=fiscal_year,
                    amount=None,
                    reason=(
                        f"DE and EN break texts state different rate changes or order: "
                        f"de={de_rates!r} vs en={en_rates!r}"
                    ),
                )
            )
        de_pairs = extract_break_amount_pairs(text_de, "de")
        en_pairs = extract_break_amount_pairs(text_en, "en")
        pairs_to_check = de_pairs or en_pairs
        for part, total in pairs_to_check:
            if part > total:
                mismatches.append(
                    BreakAmountMismatch(
                        source_key=source_key,
                        fiscal_year=fiscal_year,
                        amount=part,
                        reason=(
                            f"part amount {part} exceeds total {total} in break text "
                            f"for ({source_key!r}, {fiscal_year})"
                        ),
                    )
                )
        if not de_amounts:
            continue
        released_raw = values_by_source_year.get((source_key, fiscal_year), ())
        if isinstance(released_raw, Mapping):
            indicator_map: dict[str, Decimal] = {
                k: v
                for k, v in released_raw.items()
                if isinstance(k, str) and isinstance(v, Decimal)
            }
            released_vals = list(indicator_map.values())
        else:
            indicator_map = {}
            released_vals = list(released_raw)
        released_norm = {val.normalize() for val in released_vals}
        for amount in de_amounts:
            if amount.normalize() not in released_norm:
                mismatches.append(
                    BreakAmountMismatch(
                        source_key=source_key,
                        fiscal_year=fiscal_year,
                        amount=amount,
                        reason=(
                            f"typed amount {amount} not found among released values "
                            f"{sorted(released_vals)} for ({source_key!r}, {fiscal_year})"
                        ),
                    )
                )
        if indicator_map and indicators:
            own_codes = {
                code: indicator_map[code].normalize()
                for code in indicators
                if code in indicator_map
            }
            if pairs_to_check:
                for part, total in pairs_to_check:
                    matching_total_codes = {
                        code for code, val in own_codes.items() if val == total.normalize()
                    }
                    if not matching_total_codes:
                        mismatches.append(
                            BreakAmountMismatch(
                                source_key=source_key,
                                fiscal_year=fiscal_year,
                                amount=total,
                                reason=(
                                    f"pair total {total} does not match any declared break "
                                    f"indicator {sorted(indicators)} for ({source_key!r}, {fiscal_year})"
                                ),
                            )
                        )
                        continue
                    part_norm = part.normalize()
                    has_distinct_part = any(
                        val.normalize() == part_norm
                        and any(code != t_code for t_code in matching_total_codes)
                        for code, val in indicator_map.items()
                    )
                    if not has_distinct_part:
                        mismatches.append(
                            BreakAmountMismatch(
                                source_key=source_key,
                                fiscal_year=fiscal_year,
                                amount=part,
                                reason=(
                                    f"pair part {part} does not match an indicator distinct from "
                                    f"total {total} for ({source_key!r}, {fiscal_year})"
                                ),
                            )
                        )
            else:
                own_values = set(own_codes.values())
                if not any(a.normalize() in own_values for a in de_amounts):
                    mismatches.append(
                        BreakAmountMismatch(
                            source_key=source_key,
                            fiscal_year=fiscal_year,
                            amount=de_amounts[0],
                            reason=(
                                f"typed amounts {de_amounts!r} do not match any declared break "
                                f"indicator {sorted(indicators)} for ({source_key!r}, {fiscal_year})"
                            ),
                        )
                    )
    return tuple(mismatches)


def _check_rate_changes(
    release: PublishedFinanceStatsRelease,
    values_by_source_year: Mapping[tuple[str, int], Mapping[str, Decimal]],
) -> list[BreakAmountMismatch]:
    """Compare the rate changes a text names with its indicators' values before and after."""
    indicators: dict[tuple[str, int, str], set[str]] = defaultdict(set)
    for brk in release.breaks:
        indicators[(brk.source_key, brk.fiscal_year, brk.text_de)].add(brk.indicator)
    mismatches: list[BreakAmountMismatch] = []
    for (source_key, fiscal_year, text_de), codes in indicators.items():
        typed = extract_break_rate_changes(text_de, "de")
        if not typed:
            continue
        before = values_by_source_year.get((source_key, fiscal_year - 1), {})
        after = values_by_source_year.get((source_key, fiscal_year), {})
        released = sorted((before[c], after[c]) for c in codes if c in before and c in after)
        if sorted(typed) != released:
            mismatches.append(
                BreakAmountMismatch(
                    source_key=source_key,
                    fiscal_year=fiscal_year,
                    amount=None,
                    reason=(
                        f"typed rate changes {typed!r} differ from the released changes of "
                        f"{sorted(codes)}: {released!r}"
                    ),
                )
            )
    return mismatches


def check_release_break_amounts(
    release: PublishedFinanceStatsRelease,
) -> tuple[BreakAmountMismatch, ...]:
    """Check every amount and rate change typed in a release's breaks against its rows."""
    values_by_source_year: dict[tuple[str, int], dict[str, Decimal]] = defaultdict(dict)
    for row in release.rows:
        values_by_source_year[(row.source_key, row.fiscal_year)][row.indicator] = row.value
    breaks: tuple[BreakTextEntry, ...] = tuple(
        (brk.source_key, brk.fiscal_year, brk.text_de, brk.text_en, (brk.indicator,))
        for brk in release.breaks
    )
    return (
        *check_break_text_amounts(breaks, values_by_source_year),
        *_check_rate_changes(release, values_by_source_year),
    )
