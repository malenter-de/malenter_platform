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

from election_files import ContestKind, ElectionKind, OptionKind
from wahlen._anomaly_texts import intervening_sum_reason_for_missing_option
from wahlen._answers_series_cmp import classify_line_break as _classify_line_break
from wahlen._answers_series_cmp import series_point_comparison as _series_point_comparison
from wahlen._glance_rules import (
    PARTY_SERIES_CONTESTS,
    party_stood_in_latest,
    standing_parties_in_latest,
)
from wahlen._glance_rules import latest_election_by_contest as derive_latest_election_by_contest
from wahlen.findings import compute_series_findings, turnout_of_100
from wahlen.math_rules import is_series_folded
from wahlen.model import Basis, BilingualText, GapDef
from wahlen.parties import PartyIdentity, effective_option_kind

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
    option_kind: OptionKind = "list"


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
    all_options_by_contest: Mapping[ContestKind, tuple[dict[str, Any], ...]] = field(
        default_factory=dict
    )
    declared_party_keys_by_contest: Mapping[ContestKind, frozenset[str]] = field(
        default_factory=dict
    )
    group_options_by_contest: Mapping[ContestKind, tuple[str, ...]] = field(default_factory=dict)
    source_contest_by_contest: Mapping[ContestKind, ContestKind] = field(default_factory=dict)
    place_period_index: int | None = None
    place_break_from_prev: BilingualText | None = None
    counted_with_other: bool = False
    joint_postal: bool = False
    extra_refusal: BilingualText | None = None
    turnout_extra_refusal: BilingualText | None = None

    def contest_basis(self, contest: ContestKind) -> Basis:
        """Return the counting basis of ``contest``, falling back to ``self.basis``."""
        return self.basis_by_contest.get(contest, self.basis)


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
    latest_election_by_contest: Mapping[ContestKind, str] | None = None,
    standing_in_latest_by_contest: Mapping[ContestKind, frozenset[str]] | None = None,
) -> list[dict[str, Any]]:
    """Build ``PartySeries[]`` ordered by contest precedence, peak share desc, party key asc."""
    ordered = sorted(slices, key=lambda s: (s.election_date, s.slug))
    pair_set: set[tuple[str, ContestKind]] = set()
    contest_dates_map: dict[ContestKind, set[date]] = {}
    effective_latest = (
        latest_election_by_contest
        if latest_election_by_contest is not None
        else derive_latest_election_by_contest(ordered)
    )
    effective_standing = (
        standing_in_latest_by_contest
        if standing_in_latest_by_contest is not None
        else standing_parties_in_latest(ordered, effective_latest)
    )
    for sl in ordered:
        for c_kind, opt_map in sl.options_by_contest.items():
            if c_kind not in PARTY_SERIES_CONTESTS:
                continue
            if opt_map or sl.all_options_by_contest.get(c_kind):
                contest_dates_map.setdefault(c_kind, set()).add(sl.election_date)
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
        c_dates = frozenset(contest_dates_map.get(c_kind, ()))
        for slice_idx, sl in enumerate(ordered):
            opt_map = sl.options_by_contest.get(c_kind)
            if opt_map is None or p_key not in opt_map:
                continue
            entry = opt_map[p_key]
            if prev_slice is None:
                joined = False
                break_reason: BilingualText | None = None
                break_code: str | None = None
                break_text: BilingualText | None = None
            else:
                p_break = (
                    place_break_lookup.get((prev_slice.slug, sl.slug))
                    if place_break_lookup is not None
                    else sl.place_break_from_prev
                )
                mid_slices = [
                    mid
                    for mid in ordered
                    if prev_slice.election_date < mid.election_date < sl.election_date
                ]
                declared_between = any(
                    p_key in mid.declared_party_keys_by_contest.get(c_kind, frozenset())
                    for mid in mid_slices
                )
                pooled_reason: BilingualText | None = None
                for mid in mid_slices:
                    if p_key in mid.declared_party_keys_by_contest.get(c_kind, frozenset()):
                        continue
                    found_sum = intervening_sum_reason_for_missing_option(
                        mid.group_options_by_contest.get(c_kind, ()),
                        party_kind=party.kind,
                        option_kind=entry.option_kind,
                    )
                    if found_sum is not None:
                        pooled_reason = found_sum
                        break
                joined, break_reason, break_code, break_text = _classify_line_break(
                    prev=prev_slice,
                    curr=sl,
                    prev_basis=prev_slice.contest_basis(c_kind),
                    curr_basis=sl.contest_basis(c_kind),
                    all_dates_of_kind=all_dates_of_kind,
                    gaps=gaps,
                    unresolved_dates=unresolved_dates,
                    place_break=p_break,
                    place_level=place_level,
                    contest=c_kind,
                    contest_dates=c_dates,
                    declared_between=declared_between,
                    pooled_reason=pooled_reason,
                    area_name=area_name,
                )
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
            src_ck = sl.source_contest_by_contest.get(c_kind)
            if src_ck is not None and src_ck != c_kind:
                pt["source_contest"] = src_ck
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
                    party_kind=party.kind,
                )
            pt["joined"] = joined
            if break_code is not None:
                pt["break_code"] = break_code
                if break_text is not None:
                    pt["break_text"] = break_text.to_dict()
            pt["break_reason"] = None if break_reason is None else break_reason.to_dict()
            points.append(pt)
            prev_slice = sl

        if not points:
            continue
        peak = max((sh for sh in shares if sh is not None), default=-1.0)
        latest_slug = effective_latest.get(c_kind)
        standing_set = effective_standing.get(c_kind)
        series_dict: dict[str, Any] = {
            "party": party.to_dict(),
            "contest": c_kind,
            "folded": is_series_folded(shares),
            "stood_in_latest": party_stood_in_latest(
                points, latest_slug, party_key=p_key, standing_in_latest=standing_set
            ),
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
            break_code: str | None = None
            break_text: BilingualText | None = None
        else:
            p_break = (
                place_break_lookup.get((prev_slice.slug, sl.slug))
                if place_break_lookup is not None
                else sl.place_break_from_prev
            )
            prev_lead = prev_slice.leading_contest
            joined, break_reason, break_code, break_text = _classify_line_break(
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
                for_turnout=True,
            )
        t_pt: dict[str, Any] = {
            "election": sl.slug,
            "date": sl.election_date.isoformat(),
            "turnout": turnout,
            "turnout_of_100": turnout_of_100(turnout),
            "joined": joined,
            "break_reason": None if break_reason is None else break_reason.to_dict(),
        }
        if break_code is not None:
            t_pt["break_code"] = break_code
            if break_text is not None:
                t_pt["break_text"] = break_text.to_dict()
        points.append(t_pt)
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
    turnout_extra_refusal: BilingualText | None = None,
    contest_map: Mapping[ContestKind, ContestKind] | None = None,
) -> SeriesElectionSlice:
    """Build a :class:`SeriesElectionSlice` from one election's contests."""
    raw_kinds = {c.contest.kind for c in contests}

    def _canon(ck: ContestKind) -> ContestKind:
        if not contest_map:
            return ck
        mapped = contest_map.get(ck)
        if mapped is not None and mapped not in raw_kinds:
            return mapped
        return ck

    leading_raw = next((c.contest.kind for c in contests if c.leads), None)
    leading = None if leading_raw is None else _canon(leading_raw)
    return SeriesElectionSlice(
        slug=pe.election.slug,
        kind=pe.election.kind,
        election_date=pe.election.election_date,
        basis=basis,
        leading_contest=leading,
        turnout_by_contest={_canon(c.contest.kind): c.turnout for c in contests},
        options_by_contest={
            _canon(c.contest.kind): {
                opt.party_key: SeriesOptionEntry(
                    party_key=opt.party_key,
                    votes=opt.votes,
                    share_percent=opt.share_percent,
                    printed_name=opt.option.printed_name,
                    option_kind=effective_option_kind(opt.option.kind, opt.option.printed_name),
                )
                for opt in c.options
                if opt.party_key is not None
            }
            for c in contests
        },
        basis_by_contest={_canon(c.contest.kind): c.basis for c in contests},
        all_options_by_contest={
            _canon(c.contest.kind): tuple(
                {
                    "party_key": opt.party_key,
                    "printed_name": opt.option.printed_name,
                    "votes": opt.votes,
                    "share_percent": opt.share_percent,
                }
                for opt in c.options
                if effective_option_kind(opt.option.kind, opt.option.printed_name) != "group"
            )
            for c in contests
        },
        declared_party_keys_by_contest={
            _canon(c.contest.kind): c.declared_party_keys for c in contests
        },
        group_options_by_contest={
            _canon(c.contest.kind): tuple(
                opt.option.printed_name
                for opt in c.options
                if effective_option_kind(opt.option.kind, opt.option.printed_name) == "group"
                and (
                    (opt.votes is not None and opt.votes > 0)
                    or (opt.share_percent is not None and opt.share_percent > 0)
                )
            )
            for c in contests
        },
        source_contest_by_contest={
            _canon(c.contest.kind): c.contest.kind
            for c in contests
            if _canon(c.contest.kind) != c.contest.kind
        },
        place_period_index=place_period_index,
        counted_with_other=counted_with_other,
        joint_postal=joint_postal,
        extra_refusal=extra_refusal,
        turnout_extra_refusal=turnout_extra_refusal,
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


def build_series_contest_entries(
    slices: Sequence[SeriesElectionSlice],
    parties_by_key: Mapping[str, PartyIdentity],
) -> list[dict[str, Any]]:
    """Build full non-group per-election option snapshots for ``compute_series_findings``."""
    out: list[dict[str, Any]] = []
    for sl in slices:
        iso = sl.election_date.isoformat()
        for c_kind, raw_opts in sl.all_options_by_contest.items():
            opts: list[dict[str, Any]] = []
            for o in raw_opts:
                pk = o["party_key"]
                pa = parties_by_key.get(pk) if pk is not None else None
                pname = o["printed_name"]
                if (
                    pa is not None
                    and isinstance(pname, str)
                    and pname.strip().casefold()
                    in (pa.short_name.strip().casefold(), pa.name.strip().casefold())
                ):
                    pname = None
                opts.append(
                    {
                        "party": None if pa is None else pa.to_dict(),
                        "printed_name": pname,
                        "votes": o["votes"],
                        "share_percent": o["share_percent"],
                    }
                )
            out.append(
                {
                    "contest": c_kind,
                    "election": sl.slug,
                    "date": iso,
                    "basis": sl.contest_basis(c_kind),
                    "options": opts,
                }
            )
    return out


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
    contest_map: Mapping[ContestKind, ContestKind] | None = None,
    notes: Sequence[BilingualText] = (),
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
    own_break_codes = {
        (s["party"]["key"], s["contest"], p["election"]): p.get("break_code")
        for s in main_series
        for p in s["points"]
    }
    own_break_texts = {
        (s["party"]["key"], s["contest"], p["election"]): p.get("break_text")
        for s in main_series
        for p in s["points"]
    }
    latest_by_contest = derive_latest_election_by_contest(slices)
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
            own_break_codes=own_break_codes,
            own_break_texts=own_break_texts,
            latest_election_by_contest=latest_by_contest,
            gaps=kind_gaps,
            contest_map=contest_map,
        )
        for ref_area in ref_areas
    ]
    payload: dict[str, Any] = {
        "release": release_dict,
        "area": area_dict_val,
        "kind": kind,
        "series": main_series,
        "findings": compute_series_findings(
            main_series,
            contest_entries=build_series_contest_entries(slices, parties_by_key),
        ),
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
    if notes:
        payload["notes"] = [n.to_dict() for n in notes]
    return payload
