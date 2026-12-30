"""Comparison and join-decision helpers for ``wahlen.answers_series``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from election_files import ContestKind
from wahlen._anomaly_texts import printed_sum_reason_for_missing_option
from wahlen._glance_rules import (
    REASON_NO_VOTES_OR_ABSENT_BETWEEN,
    REASON_PARTY_DID_NOT_STAND_BETWEEN,
    LineBreakCode,
    previous_share_percent,
)
from wahlen.math_rules import (
    REASON_FIRST_ELECTION,
    REASON_MISSING_CONTEST,
    REASON_MISSING_ELECTION_BETWEEN,
    REASON_MISSING_VOTES,
    REASON_NOT_ON_BALLOT,
    REASON_PLACE_MISSING_PREV,
    comparison_refusal_with_code,
    gap_between,
    gap_covering,
    reason_zero_or_not_on_ballot,
    round_diff_percent,
)
from wahlen.model import Basis, BilingualText, GapDef


def _unresolved_between(
    unresolved_dates: Sequence[tuple[date, BilingualText]],
    prev_date: date,
    curr_date: date,
) -> BilingualText | None:
    for unres_date, reason in unresolved_dates:
        if prev_date < unres_date < curr_date:
            return reason
    return None


def classify_line_break(
    *,
    prev: Any,
    curr: Any,
    prev_basis: Basis,
    curr_basis: Basis,
    all_dates_of_kind: Sequence[date],
    gaps: Sequence[GapDef],
    unresolved_dates: Sequence[tuple[date, BilingualText]],
    place_break: BilingualText | None,
    place_level: bool = False,
    contest: ContestKind | None = None,
    for_turnout: bool = False,
    contest_dates: frozenset[date] | None = None,
    declared_between: bool = False,
    pooled_reason: BilingualText | None = None,
    area_name: str | None = None,
) -> tuple[bool, BilingualText | None, LineBreakCode | None, BilingualText | None]:
    """Decide whether two consecutive points join and classify any line interruption.

    Returns ``(joined, break_reason, break_code, break_text)`` where ``break_reason``
    preserves the legacy contract text unchanged, while ``break_code`` and bilingual
    ``break_text`` are always paired and semantically aligned whenever ``joined`` is
    ``False`` (and both ``None`` when ``joined`` is ``True``).
    """
    prev_extra = (
        (prev.turnout_extra_refusal or prev.extra_refusal) if for_turnout else prev.extra_refusal
    )
    curr_extra = (
        (curr.turnout_extra_refusal or curr.extra_refusal) if for_turnout else curr.extra_refusal
    )
    refusal = comparison_refusal_with_code(
        prev_kind=prev.kind,
        curr_kind=curr.kind,
        prev_basis=prev_basis,
        curr_basis=curr_basis,
        place_break=place_break,
        prev_counted_with_other=prev.counted_with_other,
        curr_counted_with_other=curr.counted_with_other,
        prev_joint_postal=prev.joint_postal,
        curr_joint_postal=curr.joint_postal,
        prev_extra_refusal=prev_extra,
        curr_extra_refusal=curr_extra,
        gaps=gaps,
        prev_date=prev.election_date,
        curr_date=curr.election_date,
        place_level=place_level,
        contest=contest,
    )
    if refusal is not None:
        reason, code = refusal
        return False, reason, code, reason

    unres_reason = _unresolved_between(unresolved_dates, prev.election_date, curr.election_date)
    if unres_reason is not None:
        return False, unres_reason, "missing_election", unres_reason

    intervening = [d for d in all_dates_of_kind if prev.election_date < d < curr.election_date]
    if intervening:
        zero_reason = (
            reason_zero_or_not_on_ballot(area_name)
            if declared_between and area_name is not None
            else None
        )
        break_reason = zero_reason if zero_reason is not None else REASON_MISSING_ELECTION_BETWEEN
        if for_turnout or contest_dates is None or not all(d in contest_dates for d in intervening):
            return False, break_reason, "missing_election", break_reason
        if pooled_reason is not None:
            return False, break_reason, "pooled_in_group", pooled_reason
        if declared_between:
            text = zero_reason if zero_reason is not None else REASON_NO_VOTES_OR_ABSENT_BETWEEN
            return False, break_reason, "no_votes_or_absent", text
        return False, break_reason, "party_did_not_stand", REASON_PARTY_DID_NOT_STAND_BETWEEN

    return True, None, None, None


def join_decision(
    *,
    prev: Any,
    curr: Any,
    prev_basis: Basis,
    curr_basis: Basis,
    all_dates_of_kind: Sequence[date],
    gaps: Sequence[GapDef],
    unresolved_dates: Sequence[tuple[date, BilingualText]],
    place_break: BilingualText | None,
    place_level: bool = False,
    contest: ContestKind | None = None,
    for_turnout: bool = False,
) -> tuple[bool, BilingualText | None]:
    """Decide whether two consecutive series points may be joined with a line."""
    joined, break_reason, _, _ = classify_line_break(
        prev=prev,
        curr=curr,
        prev_basis=prev_basis,
        curr_basis=curr_basis,
        all_dates_of_kind=all_dates_of_kind,
        gaps=gaps,
        unresolved_dates=unresolved_dates,
        place_break=place_break,
        place_level=place_level,
        contest=contest,
        for_turnout=for_turnout,
    )
    return joined, break_reason


_OWN_PROPAGATED_CODES: frozenset[LineBreakCode] = frozenset(
    {"different_basis", "figure_withheld", "place_break", "missing_election"}
)


def reconcile_reference_breaks(
    series: Sequence[dict[str, Any]],
    *,
    available_dates: Mapping[tuple[str, ContestKind], set[date]],
    own_break_reasons: Mapping[tuple[str, ContestKind, str], dict[str, str] | None] | None,
    own_break_codes: Mapping[tuple[str, ContestKind, str], LineBreakCode | None] | None,
    fallback_reason: BilingualText,
    own_break_texts: Mapping[tuple[str, ContestKind, str], dict[str, str] | None] | None = None,
) -> None:
    """Align generic missing-entry breaks in ``ReferenceSeries`` with reference and own area state."""
    missing_dict = REASON_MISSING_ELECTION_BETWEEN.to_dict()
    fallback_dict = fallback_reason.to_dict()
    for s in series:
        p_key = str(s["party"]["key"])
        c_kind = s["contest"]
        pair_dates = available_dates.get((p_key, c_kind), set())
        prev_dt: date | None = None
        for pt in s["points"]:
            curr_dt = date.fromisoformat(str(pt["date"]))
            if prev_dt is not None and pt["break_reason"] == missing_dict:
                slug = str(pt["election"])
                own_reason = (
                    own_break_reasons.get((p_key, c_kind, slug))
                    if own_break_reasons is not None
                    else None
                )
                own_code = (
                    own_break_codes.get((p_key, c_kind, slug))
                    if own_break_codes is not None
                    else None
                )
                own_text = (
                    own_break_texts.get((p_key, c_kind, slug))
                    if own_break_texts is not None
                    else None
                )
                ref_has_votes_between = any(prev_dt < d < curr_dt for d in pair_dates)
                # Preserve legacy break_reason identically; classify break_code/break_text truthfully.
                if own_reason is not None and own_reason != missing_dict:
                    pt["break_reason"] = own_reason
                elif ref_has_votes_between:
                    pt["break_reason"] = fallback_dict

                if ref_has_votes_between:
                    pt["break_code"] = "omitted_to_match_area"
                    pt["break_text"] = fallback_dict
                elif (
                    own_reason is not None
                    and own_reason != missing_dict
                    and own_code in _OWN_PROPAGATED_CODES
                ):
                    pt["break_code"] = own_code
                    pt["break_text"] = own_text if own_text is not None else own_reason
            prev_dt = curr_dt


def _no_comparison(reason: BilingualText) -> dict[str, Any]:
    return {"with": None, "points": None, "votes": None, "reason": reason.to_dict()}


def series_point_comparison(
    *,
    p_key: str,
    c_kind: ContestKind,
    entry: Any,
    sl: Any,
    slice_idx: int,
    ordered: Sequence[Any],
    all_dates_of_kind: Sequence[date],
    gaps: Sequence[GapDef],
    unresolved_dates: Sequence[tuple[date, BilingualText]],
    place_break_lookup: Mapping[tuple[str, str], BilingualText | None] | None,
    area_name: str | None,
    place_level: bool,
    party_kind: str | None = None,
) -> dict[str, Any]:
    """Build ``SeriesPoint.comparison`` for one party in one election slice."""
    earlier_dates = [d for d in all_dates_of_kind if d < sl.election_date]
    if not earlier_dates:
        return _no_comparison(REASON_FIRST_ELECTION)

    imm_prev = ordered[slice_idx - 1] if slice_idx > 0 else None
    latest_earlier = max(earlier_dates)
    if imm_prev is None or imm_prev.election_date < latest_earlier:
        for unres_date, reason in unresolved_dates:
            if unres_date == latest_earlier:
                return _no_comparison(reason)
        if place_level:
            return _no_comparison(REASON_PLACE_MISSING_PREV)
        if imm_prev is not None:
            gap = gap_between(
                gaps,
                sl.kind,
                imm_prev.election_date,
                sl.election_date,
                place_level=False,
                contest=c_kind,
            )
            if gap is not None:
                return _no_comparison(gap.note)
        return _no_comparison(REASON_MISSING_ELECTION_BETWEEN)

    if c_kind not in imm_prev.options_by_contest:
        gap = gap_covering(
            gaps,
            sl.kind,
            imm_prev.election_date,
            place_level=place_level,
            contest=c_kind,
        )
        return _no_comparison(gap.note if gap is not None else REASON_MISSING_CONTEST)

    p_break = (
        place_break_lookup.get((imm_prev.slug, sl.slug))
        if place_break_lookup is not None
        else sl.place_break_from_prev
    )
    ok, refusal = join_decision(
        prev=imm_prev,
        curr=sl,
        prev_basis=imm_prev.contest_basis(c_kind),
        curr_basis=sl.contest_basis(c_kind),
        all_dates_of_kind=all_dates_of_kind,
        gaps=gaps,
        unresolved_dates=unresolved_dates,
        place_break=p_break,
        place_level=place_level,
        contest=c_kind,
    )
    if not ok:
        assert refusal is not None
        return _no_comparison(refusal)

    prev_entry = imm_prev.options_by_contest[c_kind].get(p_key)
    if prev_entry is None:
        if area_name is not None and p_key in imm_prev.declared_party_keys_by_contest.get(
            c_kind, frozenset()
        ):
            return _no_comparison(reason_zero_or_not_on_ballot(area_name))
        sum_reason = printed_sum_reason_for_missing_option(
            imm_prev.group_options_by_contest.get(c_kind, ()),
            party_kind=party_kind,
            option_kind=entry.option_kind,
        )
        if sum_reason is not None:
            return _no_comparison(sum_reason)
        return _no_comparison(REASON_NOT_ON_BALLOT)

    curr_valid = sl.turnout_by_contest.get(c_kind, {}).get("valid")
    prev_valid = imm_prev.turnout_by_contest.get(c_kind, {}).get("valid")
    if (
        entry.votes is None
        or prev_entry.votes is None
        or not isinstance(curr_valid, int)
        or not isinstance(prev_valid, int)
        or curr_valid <= 0
        or prev_valid <= 0
    ):
        return _no_comparison(REASON_MISSING_VOTES)

    pts = round_diff_percent(entry.votes, curr_valid, prev_entry.votes, prev_valid)
    prev_share = previous_share_percent(prev_entry.votes, prev_valid)
    out: dict[str, Any] = {
        "with": imm_prev.slug,
        "points": pts,
        "votes": entry.votes - prev_entry.votes,
        "reason": None,
    }
    if pts is not None and prev_share is not None:
        out["previous_share_percent"] = prev_share
    return out
