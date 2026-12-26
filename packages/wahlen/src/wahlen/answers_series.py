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
from wahlen.math_rules import (
    REASON_MISSING_ELECTION_BETWEEN,
    comparison_refusal_reason,
    gap_between,
    is_series_folded,
    reason_zero_or_not_on_ballot,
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
        for sl in ordered:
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
            points.append(
                {
                    "election": sl.slug,
                    "date": sl.election_date.isoformat(),
                    "basis": sl.contest_basis(c_kind),
                    "votes": entry.votes,
                    "share_percent": entry.share_percent,
                    "printed_name": point_printed_name,
                    "joined": joined,
                    "break_reason": None if break_reason is None else break_reason.to_dict(),
                }
            )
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
                "joined": joined,
                "break_reason": None if break_reason is None else break_reason.to_dict(),
            }
        )
        prev_slice = sl

    return {
        "kind": kind,
        "points": points,
    }
