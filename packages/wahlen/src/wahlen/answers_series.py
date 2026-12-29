"""Pure time-series builders for ``wahlen.answers``.

Builds ``PartySeries`` and ``TurnoutSeries`` for municipality histories
(``getHistory``, ``getTurnoutHistory``) and place histories (``getPlace``),
enforcing every comparability rule (basis, kind, place breaks, gaps, and
source anomaly notes).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from election_files import ContestKind, ElectionKind
from wahlen.findings import compute_series_findings, turnout_of_100
from wahlen.math_rules import (
    REASON_FIRST_ELECTION,
    REASON_MISSING_CONTEST,
    REASON_MISSING_ELECTION_BETWEEN,
    REASON_MISSING_VOTES,
    REASON_NOT_ON_BALLOT,
    REASON_PLACE_MISSING_PREV,
    comparison_refusal_reason,
    gap_between,
    is_series_folded,
    reason_zero_or_not_on_ballot,
    round_diff_percent,
)
from wahlen.model import Basis, BilingualText, GapDef
from wahlen.parties import PartyIdentity

_CONTEST_ORDER: Mapping[str, int] = {
    "second_vote": 0,
    "single": 1,
    "first_vote": 2,
    "question": 3,
}


@dataclass(frozen=True)
class SeriesOptionEntry:
    """One party's aggregated result in one election and contest."""

    party_key: str
    votes: int | None
    share_percent: float | None
    printed_name: str | None = None


@dataclass(frozen=True)
class SeriesElectionSlice:
    """One election's slice for building party and turnout time series."""

    slug: str
    kind: ElectionKind
    election_date: date
    basis: Basis
    leading_contest: ContestKind | None
    turnout_by_contest: Mapping[ContestKind, dict[str, Any]]
    options_by_contest: Mapping[ContestKind, Mapping[str, SeriesOptionEntry]]
    basis_by_contest: Mapping[ContestKind, Basis] = field(default_factory=dict)
    declared_party_keys_by_contest: Mapping[ContestKind, frozenset[str]] = field(
        default_factory=dict
    )
    place_period_index: int | None = None
    place_break_from_prev: BilingualText | None = None
    counted_with_other: bool = False
    joint_postal: bool = False
    extra_refusal: BilingualText | None = None

    def contest_basis(self, contest: ContestKind) -> Basis:
        """Return the counting basis of ``contest``, falling back to ``self.basis``."""
        return self.basis_by_contest.get(contest, self.basis)


def _unresolved_between(
    unresolved_dates: Sequence[tuple[date, BilingualText]],
    prev_date: date,
    curr_date: date,
) -> BilingualText | None:
    for unres_date, reason in unresolved_dates:
        if prev_date < unres_date < curr_date:
            return reason
    return None


def _join_decision(
    *,
    prev: SeriesElectionSlice,
    curr: SeriesElectionSlice,
    prev_basis: Basis,
    curr_basis: Basis,
    all_dates_of_kind: Sequence[date],
    gaps: Sequence[GapDef],
    unresolved_dates: Sequence[tuple[date, BilingualText]],
    place_break: BilingualText | None,
    place_level: bool = False,
) -> tuple[bool, BilingualText | None]:
    refusal = comparison_refusal_reason(
        prev_kind=prev.kind,
        curr_kind=curr.kind,
        prev_basis=prev_basis,
        curr_basis=curr_basis,
        place_break=place_break,
        prev_counted_with_other=prev.counted_with_other,
        curr_counted_with_other=curr.counted_with_other,
        prev_joint_postal=prev.joint_postal,
        curr_joint_postal=curr.joint_postal,
        prev_extra_refusal=prev.extra_refusal,
        curr_extra_refusal=curr.extra_refusal,
    )
    if refusal is not None:
        return False, refusal

    unres_reason = _unresolved_between(unresolved_dates, prev.election_date, curr.election_date)
    if unres_reason is not None:
        return False, unres_reason

    gap = gap_between(
        gaps, curr.kind, prev.election_date, curr.election_date, place_level=place_level
    )
    if gap is not None:
        return False, gap.note

    if any(prev.election_date < d < curr.election_date for d in all_dates_of_kind):
        return False, REASON_MISSING_ELECTION_BETWEEN

    return True, None


def _series_no_comparison(reason: BilingualText) -> dict[str, Any]:
    return {"with": None, "points": None, "votes": None, "reason": reason.to_dict()}


def _series_point_comparison(
    *,
    p_key: str,
    c_kind: ContestKind,
    entry: SeriesOptionEntry,
    sl: SeriesElectionSlice,
    slice_idx: int,
    ordered: Sequence[SeriesElectionSlice],
    all_dates_of_kind: Sequence[date],
    gaps: Sequence[GapDef],
    unresolved_dates: Sequence[tuple[date, BilingualText]],
    place_break_lookup: Mapping[tuple[str, str], BilingualText | None] | None,
    area_name: str | None,
    place_level: bool,
) -> dict[str, Any]:
    earlier_dates = [d for d in all_dates_of_kind if d < sl.election_date]
    if not earlier_dates:
        return _series_no_comparison(REASON_FIRST_ELECTION)

    imm_prev = ordered[slice_idx - 1] if slice_idx > 0 else None
    latest_earlier = max(earlier_dates)
    if imm_prev is None or imm_prev.election_date < latest_earlier:
        for unres_date, reason in unresolved_dates:
            if unres_date == latest_earlier:
                return _series_no_comparison(reason)
        if imm_prev is not None:
            gap = gap_between(
                gaps,
                sl.kind,
                imm_prev.election_date,
                sl.election_date,
                place_level=place_level,
            )
            if gap is not None:
                return _series_no_comparison(gap.note)
        return _series_no_comparison(
            REASON_PLACE_MISSING_PREV if place_level else REASON_MISSING_ELECTION_BETWEEN
        )

    if c_kind not in imm_prev.options_by_contest:
        return _series_no_comparison(REASON_MISSING_CONTEST)

    p_break = (
        place_break_lookup.get((imm_prev.slug, sl.slug))
        if place_break_lookup is not None
        else sl.place_break_from_prev
    )
    ok, refusal = _join_decision(
        prev=imm_prev,
        curr=sl,
        prev_basis=imm_prev.contest_basis(c_kind),
        curr_basis=sl.contest_basis(c_kind),
        all_dates_of_kind=all_dates_of_kind,
        gaps=gaps,
        unresolved_dates=unresolved_dates,
        place_break=p_break,
        place_level=place_level,
    )
    if not ok:
        assert refusal is not None
        return _series_no_comparison(refusal)

    prev_entry = imm_prev.options_by_contest[c_kind].get(p_key)
    if prev_entry is None:
        if area_name is not None and p_key in imm_prev.declared_party_keys_by_contest.get(
            c_kind, frozenset()
        ):
            return _series_no_comparison(reason_zero_or_not_on_ballot(area_name))
        return _series_no_comparison(REASON_NOT_ON_BALLOT)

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
        return _series_no_comparison(REASON_MISSING_VOTES)

    return {
        "with": imm_prev.slug,
        "points": round_diff_percent(entry.votes, curr_valid, prev_entry.votes, prev_valid),
        "votes": entry.votes - prev_entry.votes,
        "reason": None,
    }


def build_party_series(
    slices: Sequence[SeriesElectionSlice],
    *,
    parties_by_key: Mapping[str, PartyIdentity],
    all_dates_of_kind: Sequence[date],
    gaps: Sequence[GapDef] = (),
    unresolved_dates: Sequence[tuple[date, BilingualText]] = (),
    place_break_lookup: Mapping[tuple[str, str], BilingualText | None] | None = None,
    allowed_party_contests: frozenset[tuple[str, ContestKind]] | None = None,
    area_name: str | None = None,
    place_level: bool = False,
    omit_null_printed_name: bool = False,
    include_comparison: bool = False,
) -> list[dict[str, Any]]:
    """Build ``PartySeries[]`` ordered by contest precedence, peak share desc, party key asc."""
    ordered = sorted(slices, key=lambda s: (s.election_date, s.slug))
    pair_set: set[tuple[str, ContestKind]] = set()
    for sl in ordered:
        for c_kind, opt_map in sl.options_by_contest.items():
            if c_kind not in ("first_vote", "second_vote", "single"):
                continue
            for p_key in opt_map:
                if p_key in parties_by_key:
                    pair_set.add((p_key, c_kind))

    if allowed_party_contests is not None:
        pair_set = {pair for pair in pair_set if pair in allowed_party_contests}

    built: list[tuple[int, float, str, dict[str, Any]]] = []
    for p_key, c_kind in sorted(pair_set):
        party = parties_by_key[p_key]
        points: list[dict[str, Any]] = []
        shares: list[float | None] = []
        prev_slice: SeriesElectionSlice | None = None
        for slice_idx, sl in enumerate(ordered):
            opt_map = sl.options_by_contest.get(c_kind)
            if opt_map is None or p_key not in opt_map:
                continue
            entry = opt_map[p_key]
            if prev_slice is None:
                joined = False
                break_reason: BilingualText | None = None
            else:
                p_break = (
                    place_break_lookup.get((prev_slice.slug, sl.slug))
                    if place_break_lookup is not None
                    else sl.place_break_from_prev
                )
                joined, break_reason = _join_decision(
                    prev=prev_slice,
                    curr=sl,
                    prev_basis=prev_slice.contest_basis(c_kind),
                    curr_basis=sl.contest_basis(c_kind),
                    all_dates_of_kind=all_dates_of_kind,
                    gaps=gaps,
                    unresolved_dates=unresolved_dates,
                    place_break=p_break,
                    place_level=place_level,
                )
                if break_reason == REASON_MISSING_ELECTION_BETWEEN and area_name is not None:
                    declared_between = any(
                        p_key in mid.declared_party_keys_by_contest.get(c_kind, frozenset())
                        for mid in ordered
                        if prev_slice.election_date < mid.election_date < sl.election_date
                    )
                    if declared_between:
                        break_reason = reason_zero_or_not_on_ballot(area_name)
            shares.append(entry.share_percent)
            raw_printed = entry.printed_name
            if raw_printed is None or raw_printed.strip().casefold() in (
                party.short_name.strip().casefold(),
                party.name.strip().casefold(),
            ):
                point_printed_name: str | None = None
            else:
                point_printed_name = raw_printed
            pt: dict[str, Any] = {
                "election": sl.slug,
                "date": sl.election_date.isoformat(),
                "basis": sl.contest_basis(c_kind),
                "votes": entry.votes,
                "share_percent": entry.share_percent,
            }
            if point_printed_name is not None or not omit_null_printed_name:
                pt["printed_name"] = point_printed_name
            if include_comparison:
                pt["comparison"] = _series_point_comparison(
                    p_key=p_key,
                    c_kind=c_kind,
                    entry=entry,
                    sl=sl,
                    slice_idx=slice_idx,
                    ordered=ordered,
                    all_dates_of_kind=all_dates_of_kind,
                    gaps=gaps,
                    unresolved_dates=unresolved_dates,
                    place_break_lookup=place_break_lookup,
                    area_name=area_name,
                    place_level=place_level,
                )
            pt["joined"] = joined
            pt["break_reason"] = None if break_reason is None else break_reason.to_dict()
            points.append(pt)
            prev_slice = sl

        if not points:
            continue
        peak = max((sh for sh in shares if sh is not None), default=-1.0)
        series_dict: dict[str, Any] = {
            "party": party.to_dict(),
            "contest": c_kind,
            "folded": is_series_folded(shares),
            "points": points,
        }
        built.append((_CONTEST_ORDER.get(c_kind, 99), -peak, p_key, series_dict))

    built.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in built]


def build_turnout_series(
    kind: ElectionKind,
    slices: Sequence[SeriesElectionSlice],
    *,
    all_dates_of_kind: Sequence[date],
    gaps: Sequence[GapDef] = (),
    unresolved_dates: Sequence[tuple[date, BilingualText]] = (),
    place_break_lookup: Mapping[tuple[str, str], BilingualText | None] | None = None,
    place_level: bool = False,
) -> dict[str, Any]:
    """Build ``TurnoutSeries`` for one election kind, oldest first."""
    ordered = sorted(slices, key=lambda s: (s.election_date, s.slug))
    points: list[dict[str, Any]] = []
    prev_slice: SeriesElectionSlice | None = None

    for sl in ordered:
        if sl.leading_contest is None:
            continue
        turnout = sl.turnout_by_contest.get(sl.leading_contest)
        if turnout is None:
            continue
        if prev_slice is None:
            joined = False
            break_reason: BilingualText | None = None
        else:
            p_break = (
                place_break_lookup.get((prev_slice.slug, sl.slug))
                if place_break_lookup is not None
                else sl.place_break_from_prev
            )
            prev_lead = prev_slice.leading_contest
            joined, break_reason = _join_decision(
                prev=prev_slice,
                curr=sl,
                prev_basis=(
                    prev_slice.contest_basis(prev_lead)
                    if prev_lead is not None
                    else prev_slice.basis
                ),
                curr_basis=sl.contest_basis(sl.leading_contest),
                all_dates_of_kind=all_dates_of_kind,
                gaps=gaps,
                unresolved_dates=unresolved_dates,
                place_break=p_break,
                place_level=place_level,
            )
        points.append(
            {
                "election": sl.slug,
                "date": sl.election_date.isoformat(),
                "turnout": turnout,
                "turnout_of_100": turnout_of_100(turnout),
                "joined": joined,
                "break_reason": None if break_reason is None else break_reason.to_dict(),
            }
        )
        prev_slice = sl

    return {
        "kind": kind,
        "points": points,
    }


def to_series_slice(
    pe: Any,
    contests: Sequence[Any],
    *,
    basis: Basis,
    place_period_index: int | None = None,
    counted_with_other: bool = False,
    joint_postal: bool = False,
    extra_refusal: BilingualText | None = None,
) -> SeriesElectionSlice:
    """Build a :class:`SeriesElectionSlice` from one election's contests."""
    leading = next((c.contest.kind for c in contests if c.leads), None)
    return SeriesElectionSlice(
        slug=pe.election.slug,
        kind=pe.election.kind,
        election_date=pe.election.election_date,
        basis=basis,
        leading_contest=leading,
        turnout_by_contest={c.contest.kind: c.turnout for c in contests},
        options_by_contest={
            c.contest.kind: {
                opt.party_key: SeriesOptionEntry(
                    party_key=opt.party_key,
                    votes=opt.votes,
                    share_percent=opt.share_percent,
                    printed_name=opt.option.printed_name,
                )
                for opt in c.options
                if opt.party_key is not None
            }
            for c in contests
        },
        basis_by_contest={c.contest.kind: c.basis for c in contests},
        declared_party_keys_by_contest={c.contest.kind: c.declared_party_keys for c in contests},
        place_period_index=place_period_index,
        counted_with_other=counted_with_other,
        joint_postal=joint_postal,
        extra_refusal=extra_refusal,
    )


def build_turnout_history_payload(
    *,
    release_dict: dict[str, Any],
    area_dict_val: dict[str, Any],
    elections: Sequence[Any],
    kind_order: Mapping[str, int],
    to_slice: Any,
    gaps: Sequence[GapDef],
    sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble ``getTurnoutHistory`` across all election kinds."""
    kinds = sorted(
        {pe.election.kind for pe in elections},
        key=lambda k: (kind_order.get(k, 99), k),
    )
    series_list: list[dict[str, Any]] = []
    for kind in kinds:
        of_kind = [pe for pe in elections if pe.election.kind == kind]
        all_dates = [pe.election.election_date for pe in of_kind]
        slices = [
            to_slice(
                pe,
                pe.result_contests,
                basis=pe.result_contests[0].basis,
                counted_with_other=pe.anomalies.counted_with_other_global,
                joint_postal=pe.anomalies.has_joint_postal,
                extra_refusal=pe.anomalies.municipality_extra_refusal(),
            )
            for pe in of_kind
            if pe.result_contests
        ]
        kind_gaps = [g for g in gaps if g.kind == kind]
        series_list.append(
            build_turnout_series(kind, slices, all_dates_of_kind=all_dates, gaps=kind_gaps)
        )
    return {
        "release": release_dict,
        "area": area_dict_val,
        "series": series_list,
        "sources": sources,
    }


def build_history_payload(
    *,
    release_dict: dict[str, Any],
    area_dict_val: dict[str, Any],
    kind: ElectionKind,
    of_kind: Sequence[Any],
    slices: Sequence[SeriesElectionSlice],
    parties_by_key: Mapping[str, PartyIdentity],
    all_dates: Sequence[date],
    kind_gaps: Sequence[GapDef],
    area_name: str,
    sources: list[dict[str, Any]],
    build_ref_series: Any,
    collect_ref_areas: Any,
    party_registry: Any,
) -> dict[str, Any]:
    """Assemble ``getHistory`` including ``reference_series``."""
    main_series = build_party_series(
        slices,
        parties_by_key=parties_by_key,
        all_dates_of_kind=all_dates,
        gaps=kind_gaps,
        area_name=area_name,
        include_comparison=True,
    )
    allowed_pairs = frozenset((s["party"]["key"], s["contest"]) for s in main_series)
    allowed_points = frozenset(
        (s["party"]["key"], s["contest"], p["election"]) for s in main_series for p in s["points"]
    )
    own_break_reasons = {
        (s["party"]["key"], s["contest"], p["election"]): p["break_reason"]
        for s in main_series
        for p in s["points"]
    }
    ref_areas = collect_ref_areas([pe.references for pe in of_kind if pe.result_contests])
    ref_series_out = [
        build_ref_series(
            [
                (
                    pe.election.slug,
                    pe.election.kind,
                    pe.election.election_date,
                    tuple((c.contest.kind, c.basis) for c in pe.result_contests),
                    next((r for r in pe.references if r.area.key == ref_area.key), None),
                )
                for pe in of_kind
                if pe.result_contests
            ],
            area=ref_area,
            party_registry=party_registry,
            all_dates_of_kind=all_dates,
            allowed_party_contests=allowed_pairs,
            allowed_points=allowed_points,
            own_break_reasons=own_break_reasons,
            gaps=kind_gaps,
        )
        for ref_area in ref_areas
    ]
    return {
        "release": release_dict,
        "area": area_dict_val,
        "kind": kind,
        "series": main_series,
        "findings": compute_series_findings(main_series),
        "reference_series": ref_series_out,
        "turnout": build_turnout_series(kind, slices, all_dates_of_kind=all_dates, gaps=kind_gaps),
        "seats": [
            {"election": pe.election.slug, "seats": pe.seats.to_dict()}
            for pe in of_kind
            if pe.seats is not None
        ],
        "gaps": [g.to_dict() for g in kind_gaps],
        "sources": sources,
    }
