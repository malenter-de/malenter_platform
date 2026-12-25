"""Pure history analytics, series summaries, and release-time checks for ``finanzstatistik``.

Derives primary series selections, source transitions, combined tax rates,
exact fixed-point decimal and euro-cent values, comparability spans, unbroken
tails, and ``published.finanzstatistik_history_check`` rows strictly from
:data:`finanzstatistik.indicators.INDICATORS` declarations and released rows.
Knows no municipality.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from finanzstatistik.indicators import (
    INDICATORS,
    MAIN_TAX_SUBJECTS,
    TAX_RATE_SUBJECTS,
    IndicatorSourceRole,
    require_indicator,
)

_TWO_DP = Decimal("0.01")
_CATALOGUE_ORDER: dict[str, int] = {ind.code: idx for idx, ind in enumerate(INDICATORS)}
_TAX_SUBJECT_ORDER: dict[str, int] = {subj: idx for idx, subj in enumerate(MAIN_TAX_SUBJECTS)}


@dataclass(frozen=True)
class HistoryCheckRow:
    """One row of ``published.finanzstatistik_history_check``."""

    ars: str
    status: Literal["ok", "empty"]
    indicator_count: int
    primary_debt_per_resident_code: str | None
    primary_debt_total_code: str | None
    tax_rate_series_count: int
    tax_rate_overlap_years: tuple[int, ...]
    tax_rate_transition_year: int | None
    break_count: int
    non_public_only_years: tuple[int, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialise for the read-API ``FinanceStatsHistoryCheck`` schema."""
        return {
            "status": self.status,
            "indicator_count": self.indicator_count,
            "primary_debt_per_resident_code": self.primary_debt_per_resident_code,
            "primary_debt_total_code": self.primary_debt_total_code,
            "tax_rate_series_count": self.tax_rate_series_count,
            "tax_rate_overlap_years": list(self.tax_rate_overlap_years),
            "tax_rate_transition_year": self.tax_rate_transition_year,
            "break_count": self.break_count,
            "non_public_only_years": list(self.non_public_only_years),
        }


@dataclass(frozen=True)
class SeriesPointInput:
    """Minimal point tuple fed into series-summary and comparability calculations."""

    fiscal_year: int
    value: Decimal
    source_key: str
    source_role: IndicatorSourceRole
    page: int | None = None
    official_url: str | None = None
    sha256: str | None = None


def is_money_unit(unit: str) -> bool:
    """Return True when ``unit`` represents a euro amount (``EUR`` or ``EUR_per_resident``)."""
    return unit in ("EUR", "EUR_per_resident")


def format_exact_decimal(value: Decimal) -> str:
    """Format ``value`` as exact fixed-point ``numeric(18,2)`` without negative zero."""
    quantized = value.quantize(_TWO_DP)
    if quantized == 0:
        return "0.00"
    return f"{quantized:.2f}"


def decimal_to_cents(value: Decimal) -> int:
    """Convert a ``numeric(18,2)`` euro amount to exact integer cents."""
    quantized = value.quantize(_TWO_DP)
    return int((quantized * 100).to_integral_exact())


def decimal_to_json_number(value: Decimal) -> float:
    """Legacy float representation kept for deprecated ``value`` fields."""
    return 0.0 if value == 0 else float(value)


def _point_ref_dict(pt: SeriesPointInput, unit: str) -> dict[str, Any]:
    ref: dict[str, Any] = {
        "fiscal_year": pt.fiscal_year,
        "value_exact": format_exact_decimal(pt.value),
        "source_key": pt.source_key,
        "source_role": pt.source_role,
    }
    if is_money_unit(unit):
        ref["value_cents"] = decimal_to_cents(pt.value)
    if pt.page is not None:
        ref["page"] = pt.page
    return ref


def _year_change_dict(
    *,
    from_pt: SeriesPointInput,
    to_pt: SeriesPointInput,
    unit: str,
    blocking_breaks: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    comparable = len(blocking_breaks) == 0
    out: dict[str, Any] = {
        "from_year": from_pt.fiscal_year,
        "to_year": to_pt.fiscal_year,
        "comparable": comparable,
        "diff_exact": format_exact_decimal(to_pt.value - from_pt.value) if comparable else None,
        "blocking_breaks": [dict(b) for b in blocking_breaks],
    }
    if is_money_unit(unit):
        out["diff_cents"] = decimal_to_cents(to_pt.value - from_pt.value) if comparable else None
    return out


def compare_series_years(
    points: Sequence[SeriesPointInput],
    breaks: Sequence[Mapping[str, Any]],
    unit: str,
    from_year: int,
    to_year: int,
) -> dict[str, Any]:
    """Compare two reported fiscal years of a series, respecting documented breaks."""
    by_year = {pt.fiscal_year: pt for pt in points}
    if from_year not in by_year:
        msg = f"Fiscal year {from_year} not present in series"
        raise KeyError(msg)
    if to_year not in by_year:
        msg = f"Fiscal year {to_year} not present in series"
        raise KeyError(msg)
    lo, hi = (from_year, to_year) if from_year <= to_year else (to_year, from_year)
    blocking = [
        dict(b)
        for b in sorted(breaks, key=lambda item: (int(item["fiscal_year"]), str(item["kind"])))
        if lo < int(b["fiscal_year"]) <= hi
    ]
    return _year_change_dict(
        from_pt=by_year[from_year],
        to_pt=by_year[to_year],
        unit=unit,
        blocking_breaks=blocking,
    )


def build_series_points_and_summary(
    points: Sequence[SeriesPointInput],
    breaks: Sequence[Mapping[str, Any]],
    unit: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build enriched ``FiscalYearValue`` dicts and the ``SeriesSummary`` for one series."""
    ordered = sorted(points, key=lambda p: p.fiscal_year)
    if not ordered:
        msg = "Cannot build series summary for an empty series"
        raise ValueError(msg)

    first_year = ordered[0].fiscal_year
    last_year = ordered[-1].fiscal_year
    sorted_breaks = sorted(
        (dict(b) for b in breaks if first_year < int(b["fiscal_year"]) <= last_year),
        key=lambda item: (int(item["fiscal_year"]), str(item["kind"])),
    )
    break_years = {int(b["fiscal_year"]) for b in sorted_breaks}

    enriched_points: list[dict[str, Any]] = []
    spans_points: list[list[SeriesPointInput]] = [[ordered[0]]]
    spans_preceding_breaks: list[list[dict[str, Any]]] = [[]]
    current_span = 0

    for idx, pt in enumerate(ordered):
        if idx == 0:
            comparable_to_prev = False
            change_from_prev: dict[str, Any] | None = None
        else:
            prev_pt = ordered[idx - 1]
            blocking = [
                b
                for b in sorted_breaks
                if prev_pt.fiscal_year < int(b["fiscal_year"]) <= pt.fiscal_year
            ]
            if blocking:
                current_span += 1
                spans_points.append([pt])
                spans_preceding_breaks.append(blocking)
            else:
                spans_points[current_span].append(pt)
            comparable_to_prev = len(blocking) == 0
            change_from_prev = _year_change_dict(
                from_pt=prev_pt,
                to_pt=pt,
                unit=unit,
                blocking_breaks=blocking,
            )

        entry: dict[str, Any] = {
            "fiscal_year": pt.fiscal_year,
            "value": decimal_to_json_number(pt.value),
            "value_exact": format_exact_decimal(pt.value),
            "span_index": current_span,
            "comparable_to_previous": comparable_to_prev,
            "yoy_blocked_by_break": pt.fiscal_year in break_years,
            "change_from_previous": change_from_prev,
        }
        if is_money_unit(unit):
            entry["value_cents"] = decimal_to_cents(pt.value)
        if pt.official_url is not None:
            entry["official_url"] = pt.official_url
        if pt.sha256 is not None:
            entry["sha256"] = pt.sha256
        if pt.page is not None:
            entry["page"] = pt.page
        enriched_points.append(entry)

    comparable_spans: list[dict[str, Any]] = []
    for span_idx, (span_pts, prec_breaks) in enumerate(
        zip(spans_points, spans_preceding_breaks, strict=True)
    ):
        s_from = span_pts[0]
        s_to = span_pts[-1]
        has_span = s_from.fiscal_year < s_to.fiscal_year
        span_dict: dict[str, Any] = {
            "span_index": span_idx,
            "first_year": s_from.fiscal_year,
            "last_year": s_to.fiscal_year,
            "from": _point_ref_dict(s_from, unit),
            "to": _point_ref_dict(s_to, unit),
            "has_span": has_span,
            "diff_exact": format_exact_decimal(s_to.value - s_from.value) if has_span else None,
        }
        if is_money_unit(unit):
            span_dict["diff_cents"] = (
                decimal_to_cents(s_to.value - s_from.value) if has_span else None
            )
        if prec_breaks:
            span_dict["preceding_breaks"] = prec_breaks
        comparable_spans.append(span_dict)

    present_years = {pt.fiscal_year for pt in ordered}
    gap_years = [yr for yr in range(first_year + 1, last_year) if yr not in present_years]

    highest_pt = max(ordered, key=lambda p: (p.value, -p.fiscal_year))
    lowest_pt = min(ordered, key=lambda p: (p.value, p.fiscal_year))

    last_break_year = max(break_years) if break_years else None
    tail_pts = (
        [pt for pt in ordered if pt.fiscal_year >= last_break_year]
        if last_break_year is not None
        else list(ordered)
    )
    if not tail_pts:
        tail_pts = [ordered[-1]]
    tail_from = tail_pts[0]
    tail_to = tail_pts[-1]
    tail_has_span = tail_from.fiscal_year < tail_to.fiscal_year

    break_text_de: str | None = None
    break_text_en: str | None = None
    if last_break_year is not None:
        at_break = [b for b in sorted_breaks if int(b["fiscal_year"]) == last_break_year]
        if at_break:
            break_text_de = " ".join(str(b["text_de"]).strip() for b in at_break)
            break_text_en = " ".join(str(b["text_en"]).strip() for b in at_break)

    last_step_change: dict[str, Any] | None = None
    for idx in range(len(tail_pts) - 1, 0, -1):
        prev_t = tail_pts[idx - 1]
        curr_t = tail_pts[idx]
        if curr_t.value != prev_t.value:
            diff = curr_t.value - prev_t.value
            last_step_change = {
                "change_year": curr_t.fiscal_year,
                "from_year": prev_t.fiscal_year,
                "from_value_exact": format_exact_decimal(prev_t.value),
                "to_value_exact": format_exact_decimal(curr_t.value),
                "diff_exact": format_exact_decimal(diff),
                "direction": "up" if diff > 0 else "down",
            }
            break

    unbroken_tail: dict[str, Any] = {
        "from": _point_ref_dict(tail_from, unit),
        "to": _point_ref_dict(tail_to, unit),
        "break_year": last_break_year,
        "break_text_de": break_text_de,
        "break_text_en": break_text_en,
        "has_span": tail_has_span,
        "comparable": tail_has_span,
        "diff_exact": (
            format_exact_decimal(tail_to.value - tail_from.value) if tail_has_span else None
        ),
        "last_step_change": last_step_change,
    }
    if is_money_unit(unit):
        unbroken_tail["diff_cents"] = (
            decimal_to_cents(tail_to.value - tail_from.value) if tail_has_span else None
        )

    overall_change: dict[str, Any] | None = None
    if len(ordered) >= 2:
        overall_change = _year_change_dict(
            from_pt=ordered[0],
            to_pt=ordered[-1],
            unit=unit,
            blocking_breaks=sorted_breaks,
        )

    summary: dict[str, Any] = {
        "first": _point_ref_dict(ordered[0], unit),
        "newest": _point_ref_dict(ordered[-1], unit),
        "highest": _point_ref_dict(highest_pt, unit),
        "lowest": _point_ref_dict(lowest_pt, unit),
        "gap_years": gap_years,
        "comparable_spans": comparable_spans,
        "unbroken_tail": unbroken_tail,
        "overall_change": overall_change,
    }
    return enriched_points, summary


def build_source_files_by_key(
    rows: Sequence[Any],
) -> dict[str, list[dict[str, Any]]]:
    """Group distinct publisher file addresses (``official_url``) per ``source_key``.

    Sorted by newest covered fiscal year descending, then ``official_url``
    ascending, matching the former CSV-based order.
    """
    by_source: dict[str, dict[str, tuple[set[int], str]]] = defaultdict(dict)
    for row in rows:
        skey = str(row.source_key).strip()
        url = str(row.official_url).strip()
        sha = str(row.sha256).strip()
        fy = int(row.fiscal_year)
        if not skey or not url:
            continue
        existing = by_source[skey].get(url)
        if existing is None:
            by_source[skey][url] = ({fy}, sha)
        else:
            years_set, existing_sha = existing
            if fy > max(years_set):
                existing_sha = sha
            years_set.add(fy)
            by_source[skey][url] = (years_set, existing_sha)

    result: dict[str, list[dict[str, Any]]] = {}
    for skey, url_map in by_source.items():
        entries: list[dict[str, Any]] = [
            {
                "official_url": url,
                "sha256": sha,
                "years": sorted(years_set),
            }
            for url, (years_set, sha) in url_map.items()
        ]
        entries.sort(key=lambda item: (-max(item["years"]), str(item["official_url"])))
        result[skey] = entries
    return result


@dataclass(frozen=True)
class PreparedSeriesInfo:
    """Internal prepared representation of one ``(indicator, source_key)`` series."""

    code: str
    source_key: str
    unit: str
    subject: str | None
    side: str
    primary_rank: int | None
    source_role: IndicatorSourceRole
    is_change: bool
    key_indicator_order: int | None
    label_de: str
    label_en: str
    points: tuple[SeriesPointInput, ...]
    breaks: tuple[dict[str, Any], ...]
    summary: dict[str, Any]


def _pick_subject_series(
    series_list: Sequence[PreparedSeriesInfo],
    subject: str,
    *,
    source_role: IndicatorSourceRole | None = None,
) -> list[PreparedSeriesInfo]:
    matches = [
        s
        for s in series_list
        if s.subject == subject and (source_role is None or s.source_role == source_role)
    ]
    matches.sort(
        key=lambda s: (
            s.primary_rank if s.primary_rank is not None else 999,
            s.points[0].fiscal_year,
            _CATALOGUE_ORDER.get(s.code, len(INDICATORS)),
            s.source_key,
        )
    )
    return matches


def _build_combined_tax_rates(
    series_list: Sequence[PreparedSeriesInfo],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], tuple[int, ...]]:
    """Build combined statistics + bylaw tax-rate series and any source transition."""
    # Prefer rank-1 official tax-rate statistics (Realsteuervergleich) when any subject
    # carries them; otherwise fall back to rank-2 statistics (Wegweiser).
    has_rank1_stats = any(
        s.subject in TAX_RATE_SUBJECTS and s.source_role == "statistics" and s.primary_rank == 1
        for s in series_list
    )
    has_rank2_stats = any(
        s.subject in TAX_RATE_SUBJECTS and s.source_role == "statistics" and s.primary_rank == 2
        for s in series_list
    )
    preferred_stat_rank = 1 if has_rank1_stats else 2

    pairs: list[tuple[str, PreparedSeriesInfo | None, PreparedSeriesInfo | None]] = []
    for subj in TAX_RATE_SUBJECTS:
        stat_candidates = _pick_subject_series(series_list, subj, source_role="statistics")
        stat_s = next((s for s in stat_candidates if s.primary_rank == preferred_stat_rank), None)
        if stat_s is None and not has_rank1_stats and stat_candidates:
            stat_s = stat_candidates[0]
        if not has_rank1_stats and has_rank2_stats and stat_s is None:
            # In rank-2 (Wegweiser) fallback mode, do not pull orphan bylaw-only
            # subjects that have no corresponding rank-2 statistics series.
            continue
        bylaw_candidates = _pick_subject_series(series_list, subj, source_role="bylaw")
        bylaw_s = bylaw_candidates[0] if bylaw_candidates else None
        if stat_s is None and bylaw_s is None:
            continue
        pairs.append((subj, stat_s, bylaw_s))

    if not pairs:
        return None, [], ()

    all_years_set: set[int] = set()
    for _, stat_s, bylaw_s in pairs:
        if stat_s is not None:
            all_years_set.update(pt.fiscal_year for pt in stat_s.points)
        if bylaw_s is not None:
            all_years_set.update(pt.fiscal_year for pt in bylaw_s.points)
    if not all_years_set:
        return None, [], ()

    first_year = min(all_years_set)
    last_year = max(all_years_set)
    years_asc = list(range(first_year, last_year + 1))

    overlap_years: set[int] = set()
    stat_last_year: int | None = None
    bylaw_first_cont_year: int | None = None
    stat_source_key: str | None = None
    bylaw_source_key: str | None = None

    combined_series_out: list[dict[str, Any]] = []
    all_breaks_dedup: list[dict[str, Any]] = []
    seen_all_breaks: set[tuple[int, str, str, str]] = set()
    latest_rates: list[dict[str, Any]] = []
    latest_source_kind: IndicatorSourceRole = "statistics"
    latest_source_key = ""

    for subj, stat_s, bylaw_s in pairs:
        primary = stat_s if stat_s is not None else bylaw_s
        assert primary is not None
        if stat_s is not None and stat_source_key is None:
            stat_source_key = stat_s.source_key
        if bylaw_s is not None and bylaw_source_key is None:
            bylaw_source_key = bylaw_s.source_key

        stat_by_year = {pt.fiscal_year: pt for pt in (stat_s.points if stat_s is not None else ())}
        bylaw_by_year = {
            pt.fiscal_year: pt for pt in (bylaw_s.points if bylaw_s is not None else ())
        }

        for yr, s_pt in stat_by_year.items():
            if stat_last_year is None or yr > stat_last_year:
                stat_last_year = yr
            b_pt = bylaw_by_year.get(yr)
            if b_pt is not None:
                if s_pt.value != b_pt.value:
                    msg = (
                        f"Tax rate mismatch for {subj!r} in {yr}: "
                        f"statistics={s_pt.value}, bylaw={b_pt.value}"
                    )
                    raise ValueError(msg)
                overlap_years.add(yr)

        merged_points: list[SeriesPointInput] = []
        for yr in sorted(set(stat_by_year) | set(bylaw_by_year)):
            if yr in stat_by_year:
                merged_points.append(stat_by_year[yr])
            else:
                b_pt = bylaw_by_year[yr]
                if bylaw_first_cont_year is None or yr < bylaw_first_cont_year:
                    bylaw_first_cont_year = yr
                merged_points.append(b_pt)

        pair_breaks: list[dict[str, Any]] = []
        seen_pair_breaks: set[tuple[int, str, str, str]] = set()
        for src_series in (stat_s, bylaw_s):
            if src_series is None:
                continue
            for brk in src_series.breaks:
                fy = int(brk["fiscal_year"])
                if not (first_year < fy <= last_year):
                    continue
                b_key = (fy, str(brk["kind"]), str(brk["text_de"]), str(brk["text_en"]))
                if b_key not in seen_pair_breaks:
                    seen_pair_breaks.add(b_key)
                    pair_breaks.append(dict(brk))
                if b_key not in seen_all_breaks:
                    seen_all_breaks.add(b_key)
                    all_breaks_dedup.append(dict(brk))
        pair_breaks.sort(key=lambda item: (int(item["fiscal_year"]), str(item["kind"])))

        enriched_pts, summary = build_series_points_and_summary(
            merged_points, pair_breaks, "percent"
        )
        combined_pts_out: list[dict[str, Any]] = []
        for raw_pt, enr in zip(merged_points, enriched_pts, strict=True):
            pt_out: dict[str, Any] = {
                "fiscal_year": raw_pt.fiscal_year,
                "value": enr["value"],
                "value_exact": enr["value_exact"],
                "source_kind": raw_pt.source_role,
                "source_key": raw_pt.source_key,
                "page": raw_pt.page,
                "span_index": enr["span_index"],
                "comparable_to_previous": enr["comparable_to_previous"],
            }
            combined_pts_out.append(pt_out)
            if raw_pt.fiscal_year == last_year:
                latest_rates.append(
                    {
                        "subject": subj,
                        "code": primary.code,
                        "label_de": primary.label_de,
                        "label_en": primary.label_en,
                        "value_exact": enr["value_exact"],
                    }
                )
                latest_source_kind = raw_pt.source_role
                latest_source_key = raw_pt.source_key

        combined_series_out.append(
            {
                "subject": subj,
                "primary_code": primary.code,
                "continuation_code": bylaw_s.code
                if (stat_s is not None and bylaw_s is not None)
                else None,
                "label_de": primary.label_de,
                "label_en": primary.label_en,
                "unit": "percent",
                "points": combined_pts_out,
                "breaks": pair_breaks,
                "summary": summary,
            }
        )

    all_breaks_dedup.sort(key=lambda item: (int(item["fiscal_year"]), str(item["kind"])))
    lead_break = all_breaks_dedup[-1] if all_breaks_dedup else None

    source_transition: dict[str, Any] | None = None
    transitions: list[dict[str, Any]] = []
    if (
        stat_last_year is not None
        and bylaw_first_cont_year is not None
        and bylaw_first_cont_year > stat_last_year
        and stat_source_key is not None
        and bylaw_source_key is not None
    ):
        source_transition = {
            "subject": "tax_rates",
            "from_source_key": stat_source_key,
            "to_source_key": bylaw_source_key,
            "from_last_year": stat_last_year,
            "to_first_year": bylaw_first_cont_year,
            "overlap_years": sorted(overlap_years),
            "verified_exact": True,
        }
        transitions.append(source_transition)

    series_subjects = {item["subject"] for item in combined_series_out}
    primary_prop_subj: str | None = (
        "property_tax_b_rate"
        if "property_tax_b_rate" in series_subjects
        else "property_tax_a_rate"
        if "property_tax_a_rate" in series_subjects
        else None
    )
    latest_obj: dict[str, Any] | None = (
        {
            "fiscal_year": last_year,
            "source_kind": latest_source_kind,
            "source_key": latest_source_key,
            "primary_property_tax_subject": primary_prop_subj,
            "rates": latest_rates,
        }
        if latest_rates
        else None
    )

    tax_rates_out = {
        "first_year": first_year,
        "last_year": last_year,
        "years": years_asc,
        "source_transition": source_transition,
        "lead_break": lead_break,
        "breaks": all_breaks_dedup,
        "series": combined_series_out,
        "latest": latest_obj,
    }
    return tax_rates_out, transitions, tuple(sorted(overlap_years))


def build_area_history(
    ars: str,
    series_list: Sequence[PreparedSeriesInfo],
) -> tuple[dict[str, Any], dict[tuple[str, str], bool], HistoryCheckRow]:
    """Compute area-level ``history``, per-series ``is_primary`` flags, and ``HistoryCheckRow``."""
    # Determine primary series per declared subject strictly from indicator declarations.
    is_primary_map: dict[tuple[str, str], bool] = {}
    subjects = sorted({s.subject for s in series_list if s.subject is not None})
    for subj in subjects:
        ordered_candidates = _pick_subject_series(series_list, subj)
        for idx, candidate in enumerate(ordered_candidates):
            is_primary_map[(candidate.code, candidate.source_key)] = idx == 0

    all_years = sorted({pt.fiscal_year for s in series_list for pt in s.points})
    if all_years:
        first_y, last_y = all_years[0], all_years[-1]
        year_span = {
            "first_year": first_y,
            "last_year": last_y,
            "years": list(range(first_y, last_y + 1)),
        }
    else:
        year_span = {"first_year": 0, "last_year": 0, "years": []}

    # Key featured per-resident indicators ordered by indicator declaration.
    key_ind_series = sorted(
        (s for s in series_list if s.key_indicator_order is not None),
        key=lambda s: (
            s.key_indicator_order if s.key_indicator_order is not None else 999,
            s.code,
            s.source_key,
        ),
    )
    key_indicators = [s.code for s in key_ind_series]

    # --- Debt selections & comparisons ---
    debt_total_list = _pick_subject_series(series_list, "debt_total")
    debt_total = debt_total_list[0] if debt_total_list else None
    debt_pr_list = _pick_subject_series(series_list, "debt_per_resident")
    debt_pr = debt_pr_list[0] if debt_pr_list else None
    debt_pr_alt = debt_pr_list[1] if len(debt_pr_list) >= 2 else None
    debt_np_list = _pick_subject_series(series_list, "debt_non_public")
    debt_np = debt_np_list[0] if debt_np_list else None
    debt_yoy_list = _pick_subject_series(series_list, "debt_yoy")
    debt_yoy = debt_yoy_list[0] if debt_yoy_list else None

    total_years = {pt.fiscal_year for pt in debt_total.points} if debt_total is not None else set()
    non_public_only_years = (
        sorted({pt.fiscal_year for pt in debt_np.points if pt.fiscal_year not in total_years})
        if debt_np is not None
        else []
    )
    yoy_blocked_years = sorted(
        {
            int(b["fiscal_year"])
            for s in (debt_total, debt_np, debt_yoy)
            if s is not None
            for b in s.breaks
        }
    )

    shared_year_diff: dict[str, Any] | None = None
    if debt_pr is not None and debt_pr_alt is not None:
        map_a = {pt.fiscal_year: pt.value for pt in debt_pr.points}
        map_b = {pt.fiscal_year: pt.value for pt in debt_pr_alt.points}
        shared_years = sorted(set(map_a) & set(map_b), reverse=True)
        if shared_years:
            yr = shared_years[0]
            val_a = map_a[yr]
            val_b = map_b[yr]
            diff = val_a - val_b
            abs_diff = abs(diff)
            shared_year_diff = {
                "fiscal_year": yr,
                "unit": debt_pr.unit,
                "series_a_code": debt_pr.code,
                "series_a_source_key": debt_pr.source_key,
                "value_a_exact": format_exact_decimal(val_a),
                "value_a_cents": decimal_to_cents(val_a),
                "series_b_code": debt_pr_alt.code,
                "series_b_source_key": debt_pr_alt.source_key,
                "value_b_exact": format_exact_decimal(val_b),
                "value_b_cents": decimal_to_cents(val_b),
                "diff_exact": format_exact_decimal(diff),
                "diff_cents": decimal_to_cents(diff),
                "abs_diff_exact": format_exact_decimal(abs_diff),
                "abs_diff_cents": decimal_to_cents(abs_diff),
            }

    debt_highlight: dict[str, Any] | None = None
    if debt_pr is not None:
        newest_pr = debt_pr.points[-1]
        total_match = (
            next((pt for pt in debt_total.points if pt.fiscal_year == newest_pr.fiscal_year), None)
            if debt_total is not None
            else None
        )
        debt_highlight = {
            "fiscal_year": newest_pr.fiscal_year,
            "code": debt_pr.code,
            "source_key": debt_pr.source_key,
            "value_exact": format_exact_decimal(newest_pr.value),
            "value_cents": decimal_to_cents(newest_pr.value),
            "total_code": debt_total.code
            if (debt_total is not None and total_match is not None)
            else None,
            "total_source_key": (
                debt_total.source_key
                if (debt_total is not None and total_match is not None)
                else None
            ),
            "total_value_exact": format_exact_decimal(total_match.value)
            if total_match is not None
            else None,
            "total_value_cents": decimal_to_cents(total_match.value)
            if total_match is not None
            else None,
        }

    sentence_series = debt_total if debt_total is not None else debt_pr
    sentence_pr_pt: SeriesPointInput | None = None
    if sentence_series is not None and sentence_series is debt_total and debt_pr is not None:
        tail_to_year = int(sentence_series.summary["unbroken_tail"]["to"]["fiscal_year"])
        sentence_pr_pt = next((pt for pt in debt_pr.points if pt.fiscal_year == tail_to_year), None)

    total_source_key = (
        debt_total.source_key
        if debt_total is not None
        else (debt_np.source_key if debt_np is not None else None)
    )
    if debt_pr_alt is not None and (
        total_source_key is None or debt_pr_alt.source_key == total_source_key
    ):
        pr_total_source = debt_pr_alt
    elif (
        debt_pr is not None
        and total_source_key is not None
        and debt_pr.source_key == total_source_key
    ):
        pr_total_source = debt_pr
    else:
        pr_total_source = debt_pr_alt
    pr_other_source = debt_pr if (debt_pr is not None and debt_pr is not pr_total_source) else None

    debt_meta: dict[str, Any] = {
        "total_code": debt_total.code if debt_total is not None else None,
        "per_resident_code": debt_pr.code if debt_pr is not None else None,
        "per_resident_alt_code": debt_pr_alt.code if debt_pr_alt is not None else None,
        "per_resident_total_source_code": (
            pr_total_source.code if pr_total_source is not None else None
        ),
        "per_resident_other_source_code": (
            pr_other_source.code if pr_other_source is not None else None
        ),
        "non_public_code": debt_np.code if debt_np is not None else None,
        "yoy_code": debt_yoy.code if debt_yoy is not None else None,
        "sentence_series_code": sentence_series.code if sentence_series is not None else None,
        "sentence_per_resident_exact": (
            format_exact_decimal(sentence_pr_pt.value) if sentence_pr_pt is not None else None
        ),
        "sentence_per_resident_cents": (
            decimal_to_cents(sentence_pr_pt.value) if sentence_pr_pt is not None else None
        ),
        "non_public_only_years": non_public_only_years,
        "yoy_blocked_years": yoy_blocked_years,
        "shared_year_diff": shared_year_diff,
        "highlight": debt_highlight,
    }

    # --- Taxes ---
    tax_series_picked: list[tuple[str, PreparedSeriesInfo]] = []
    for subj in MAIN_TAX_SUBJECTS:
        cands = _pick_subject_series(series_list, subj)
        if cands:
            tax_series_picked.append((subj, cands[0]))

    shared_taxes_cands = _pick_subject_series(series_list, "shared_taxes")
    shared_taxes_s = shared_taxes_cands[0] if shared_taxes_cands else None

    split_years = [
        pt.fiscal_year
        for subj, s in tax_series_picked
        if subj in ("income_tax", "turnover_tax")
        for pt in s.points
    ]
    split_year = min(split_years) if split_years else None
    shared_taxes_pre_split: dict[str, Any] | None = None
    if shared_taxes_s is not None:
        pre_years = sorted(
            pt.fiscal_year
            for pt in shared_taxes_s.points
            if split_year is None or pt.fiscal_year < split_year
        )
        if pre_years:
            shared_taxes_pre_split = {
                "code": shared_taxes_s.code,
                "first_year": pre_years[0],
                "last_year": pre_years[-1],
                "split_year": split_year,
                "years": pre_years,
            }

    all_tax_years = [pt.fiscal_year for _, s in tax_series_picked for pt in s.points]
    newest_tax_ranking: dict[str, Any] | None = None
    if all_tax_years:
        newest_tax_yr = max(all_tax_years)
        ranked_items: list[tuple[Decimal, int, dict[str, Any]]] = []
        for subj, s in tax_series_picked:
            pt = next((p for p in s.points if p.fiscal_year == newest_tax_yr), None)
            if pt is not None:
                ranked_items.append(
                    (
                        pt.value,
                        _TAX_SUBJECT_ORDER.get(subj, 99),
                        {
                            "subject": subj,
                            "code": s.code,
                            "value_exact": format_exact_decimal(pt.value),
                            "value_cents": decimal_to_cents(pt.value),
                        },
                    )
                )
        ranked_items.sort(key=lambda item: (-item[0], item[1]))
        if ranked_items:
            newest_tax_ranking = {
                "fiscal_year": newest_tax_yr,
                "items": [item[2] for item in ranked_items],
            }

    taxes_meta: dict[str, Any] = {
        "series": [
            {"subject": subj, "code": s.code, "source_key": s.source_key}
            for subj, s in tax_series_picked
        ],
        "shared_taxes_code": shared_taxes_s.code if shared_taxes_s is not None else None,
        "shared_taxes_pre_split": shared_taxes_pre_split,
        "newest_year_ranking": newest_tax_ranking,
    }

    # --- Combined tax rates ---
    tax_rates_meta, transitions, verified_rate_overlap = _build_combined_tax_rates(series_list)

    # --- District & state ---
    kg_pr_list = _pick_subject_series(series_list, "key_grants_per_resident")
    levy_pr_list = _pick_subject_series(series_list, "municipal_association_levy_per_resident")
    district_state_meta = {
        "key_grants_per_resident_code": kg_pr_list[0].code if kg_pr_list else None,
        "levy_per_resident_code": levy_pr_list[0].code if levy_pr_list else None,
    }

    # --- Release-time check row ---
    total_break_count = sum(len(s.breaks) for s in series_list)
    rate_transition = tax_rates_meta["source_transition"] if tax_rates_meta is not None else None
    check_row = HistoryCheckRow(
        ars=ars,
        status="ok" if series_list else "empty",
        indicator_count=len(series_list),
        primary_debt_per_resident_code=debt_pr.code if debt_pr is not None else None,
        primary_debt_total_code=debt_total.code if debt_total is not None else None,
        tax_rate_series_count=len(tax_rates_meta["series"]) if tax_rates_meta is not None else 0,
        tax_rate_overlap_years=verified_rate_overlap,
        tax_rate_transition_year=(
            int(rate_transition["to_first_year"]) if rate_transition is not None else None
        ),
        break_count=total_break_count,
        non_public_only_years=tuple(non_public_only_years),
    )

    history_dict: dict[str, Any] = {
        "year_span": year_span,
        "key_indicators": key_indicators,
        "debt": debt_meta,
        "taxes": taxes_meta,
        "tax_rates": tax_rates_meta,
        "district_state": district_state_meta,
        "source_transitions": transitions,
        "check": check_row.to_dict(),
    }
    return history_dict, is_primary_map, check_row


def compute_history_checks_from_raw(
    loaded_rows: Sequence[Sequence[Any]],
    break_rows: Sequence[Sequence[Any]],
) -> tuple[HistoryCheckRow, ...]:
    """Compute ``HistoryCheckRow`` per area directly from release-stage tuples.

    ``loaded_rows`` follow ``_SELECT_LOADED_SQL``:
    ``(ars, area_name, fiscal_year, indicator, value, unit, source_key, ..., official_url, sha256, ..., page)``.
    ``break_rows`` follow ``_collect_release_breaks``:
    ``(release_id, ars, indicator, source_key, fiscal_year, kind, text_de, text_en)``.
    """
    by_area_series: dict[str, dict[tuple[str, str], list[SeriesPointInput]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in loaded_rows:
        ars = str(row[0]).strip()
        fy = int(row[2])
        code = str(row[3])
        val = row[4] if isinstance(row[4], Decimal) else Decimal(str(row[4]))
        skey = str(row[6]).strip()
        official_url = str(row[10])
        sha256 = str(row[11]).strip()
        page = None if len(row) <= 13 or row[13] is None else int(row[13])
        meta = require_indicator(code)
        by_area_series[ars][(code, skey)].append(
            SeriesPointInput(
                fiscal_year=fy,
                value=val,
                source_key=skey,
                source_role=meta.source_role,
                page=page,
                official_url=official_url,
                sha256=sha256,
            )
        )

    by_area_breaks: dict[str, dict[tuple[str, str], list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for brk in break_rows:
        ars = str(brk[1]).strip()
        code = str(brk[2])
        skey = str(brk[3]).strip()
        by_area_breaks[ars][(code, skey)].append(
            {
                "fiscal_year": int(brk[4]),
                "kind": str(brk[5]),
                "text_de": str(brk[6]),
                "text_en": str(brk[7]),
            }
        )

    checks: list[HistoryCheckRow] = []
    for ars in sorted(by_area_series):
        prepared: list[PreparedSeriesInfo] = []
        ordered_keys = sorted(
            by_area_series[ars],
            key=lambda pair: (_CATALOGUE_ORDER.get(pair[0], len(INDICATORS)), pair[0], pair[1]),
        )
        for code, skey in ordered_keys:
            meta = require_indicator(code)
            pts = tuple(sorted(by_area_series[ars][(code, skey)], key=lambda p: p.fiscal_year))
            s_breaks = sorted(
                by_area_breaks[ars].get((code, skey), ()),
                key=lambda b: (int(b["fiscal_year"]), str(b["kind"])),
            )
            _, summary = build_series_points_and_summary(pts, s_breaks, meta.unit)
            prepared.append(
                PreparedSeriesInfo(
                    code=meta.code,
                    source_key=skey,
                    unit=meta.unit,
                    subject=meta.subject,
                    side=meta.side,
                    primary_rank=meta.primary_rank,
                    source_role=meta.source_role,
                    is_change=meta.is_change,
                    key_indicator_order=meta.key_indicator_order,
                    label_de=meta.label_de,
                    label_en=meta.label_en,
                    points=pts,
                    breaks=tuple(s_breaks),
                    summary=summary,
                )
            )
        _, _, check_row = build_area_history(ars, prepared)
        checks.append(check_row)
    return tuple(checks)
