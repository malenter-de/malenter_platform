"""Pure place-view answer builders (``listPlaces`` and ``getPlace``) for ``wahlen``."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from election_files import ElectionKind
from malenter.freeze import ProblemError, area_dict
from malenter.instance import AreaConfig
from wahlen._glance_rules import (
    build_code_texts,
    latest_contest_availability_from_slices,
    latest_election_by_contest,
    reference_latest_contest_availability,
)
from wahlen.answers_series import (
    SeriesElectionSlice,
    build_party_series,
    build_series_contest_entries,
    build_turnout_series,
)
from wahlen.contest_continuations import contest_map_for_election
from wahlen.findings import compute_series_findings
from wahlen.math_rules import REASON_COUNTED_WITH_OTHER
from wahlen.model import Basis, BilingualText
from wahlen.places import PlaceDef, place_break_between
from wahlen.prepare import AggContest, PreparedElection, PreparedPlace, PreparedWahlenData
from wahlen.references_compare import build_reference_series, collect_reference_areas


def place_membership(data: PreparedWahlenData, place: PlaceDef) -> list[dict[str, Any]]:
    """Build ``PlaceMembership[]`` for ``place``, oldest election first."""
    last_by_kind: dict[ElectionKind, tuple[PreparedElection, PreparedPlace]] = {}
    membership: list[dict[str, Any]] = []
    for pe in data.elections:
        matched = next((p for p in pe.places if p.place.slug == place.slug), None)
        if matched is None:
            continue
        prev_pair = last_by_kind.get(pe.election.kind)
        if matched.extra_refusal is not None:
            comparable = False
            break_reason: BilingualText | None = matched.extra_refusal
        elif matched.counted_with_other:
            comparable = False
            break_reason = REASON_COUNTED_WITH_OTHER
        elif prev_pair is not None:
            prev_pe, prev_for_kind = prev_pair
            p_break = place_break_between(
                place,
                prev_for_kind.period_index,
                matched.period_index,
                prev_period=prev_for_kind.period,
                curr_period=matched.period,
                prev_date=prev_pe.election.election_date,
                curr_date=pe.election.election_date,
            )
            if p_break is not None:
                comparable = False
                break_reason = p_break
            elif prev_for_kind.extra_refusal is not None:
                comparable = False
                break_reason = prev_for_kind.extra_refusal
            elif prev_for_kind.counted_with_other:
                comparable = False
                break_reason = REASON_COUNTED_WITH_OTHER
            else:
                comparable = True
                break_reason = None
        else:
            comparable = True
            break_reason = None

        membership.append(
            {
                "election": pe.election.slug,
                "unit_numbers": list(matched.unit_numbers),
                "comparable": comparable,
                "break_reason": None if break_reason is None else break_reason.to_dict(),
                "evidence": matched.evidence.to_dict(),
            }
        )
        last_by_kind[pe.election.kind] = (pe, matched)
    return membership


def build_list_places(
    data: PreparedWahlenData,
    area: AreaConfig,
) -> dict[str, Any]:
    """Build ``listPlaces`` (``/v1/elections/{ars}/places``)."""
    places_out: list[dict[str, Any]] = []
    for place in data.places_config.places:
        membership = place_membership(data, place)
        if not membership:
            continue
        entitled_val: int | None = None
        entitled_in: str | None = None
        for pe in reversed(data.elections):
            matched = next((p for p in pe.places if p.place.slug == place.slug), None)
            if matched is None:
                continue
            lead = next((c for c in matched.contests if c.leads), None)
            if lead is not None and isinstance(lead.turnout.get("entitled"), int):
                entitled_val = lead.turnout["entitled"]
                entitled_in = pe.election.slug
                break
        if entitled_val is None or entitled_in is None:
            continue
        places_out.append(
            {
                "slug": place.slug,
                "name": place.name,
                "entitled": entitled_val,
                "entitled_in": entitled_in,
                "membership": membership,
            }
        )

    unresolved_out = [
        {"election": pe.election.slug, "reason": pe.resolution.unresolved_reason.to_dict()}
        for pe in data.elections
        if pe.resolution.unresolved_reason is not None
    ]
    return {
        "release": data.release.to_dict(),
        "area": area_dict(area.ars, area.name),
        "places": places_out,
        "unresolved": unresolved_out,
    }


def build_get_place(
    data: PreparedWahlenData,
    area: AreaConfig,
    place_slug: str,
    *,
    kind_order: Mapping[str, int],
    to_slice: Callable[..., SeriesElectionSlice],
    dedup_sources: Callable[[Sequence[PreparedElection]], list[dict[str, Any]]],
) -> dict[str, Any]:
    """Build ``getPlace`` (``/v1/elections/{ars}/places/{place}``)."""
    place = data.places_config.place_by_slug().get(place_slug)
    if place is None:
        raise ProblemError(
            code="unknown_place",
            title="Unknown place",
            detail=f"No place {place_slug!r} exists in this release.",
            allowed=tuple(p.slug for p in data.places_config.places),
        )

    membership = place_membership(data, place)
    kinds_present = sorted(
        {
            pe.election.kind
            for pe in data.elections
            if any(p.place.slug == place_slug for p in pe.places)
        },
        key=lambda k: (kind_order.get(k, 99), k),
    )

    kinds_out: list[dict[str, Any]] = []
    contributing: list[PreparedElection] = []

    for kind in kinds_present:
        of_kind = [pe for pe in data.elections if pe.election.kind == kind]
        all_dates = [pe.election.election_date for pe in of_kind]
        unresolved_dates = [
            (pe.election.election_date, pe.resolution.unresolved_reason)
            for pe in of_kind
            if pe.resolution.unresolved_reason is not None
        ]
        kind_gaps = [g for g in data.gaps if g.kind == kind]
        cmaps_by_slug = {
            pe.election.slug: contest_map_for_election(
                kind, pe.election.slug, data.active_continuations
            )
            for pe in of_kind
        }
        brks = data.ballot_breaks.get(kind, ())

        place_slices: list[SeriesElectionSlice] = []
        muni_slices: list[SeriesElectionSlice] = []
        period_by_slug: dict[str, tuple[int, PreparedPlace, PreparedElection]] = {}

        for pe in of_kind:
            matched = next((p for p in pe.places if p.place.slug == place_slug), None)
            if matched is None:
                continue
            contributing.append(pe)
            period_by_slug[pe.election.slug] = (matched.period_index, matched, pe)
            pe_cmap = cmaps_by_slug[pe.election.slug]
            place_slices.append(
                to_slice(
                    pe,
                    matched.contests,
                    basis=matched.basis,
                    place_period_index=matched.period_index,
                    counted_with_other=matched.counted_with_other,
                    joint_postal=(matched.basis != "ballot_box" and pe.anomalies.has_joint_postal),
                    extra_refusal=matched.extra_refusal,
                    turnout_extra_refusal=matched.turnout_extra_refusal,
                    contest_map=pe_cmap,
                )
            )
            muni_contests: Sequence[AggContest]
            if matched.basis == "ballot_box" and pe.ballot_box_contests:
                muni_contests = pe.ballot_box_contests
                muni_basis: Basis = "ballot_box"
                muni_extra_refusal = pe.anomalies.ballot_box_extra_refusal()
            else:
                muni_contests = pe.result_contests
                muni_basis = muni_contests[0].basis if muni_contests else "unknown"
                muni_extra_refusal = pe.anomalies.municipality_extra_refusal()
            muni_slices.append(
                to_slice(
                    pe,
                    muni_contests,
                    basis=muni_basis,
                    counted_with_other=pe.anomalies.counted_with_other_global,
                    joint_postal=(muni_basis != "ballot_box" and pe.anomalies.has_joint_postal),
                    extra_refusal=muni_extra_refusal,
                    contest_map=pe_cmap,
                )
            )

        break_lookup: dict[tuple[str, str], BilingualText | None] = {}
        slugs = [sl.slug for sl in place_slices]
        for i in range(len(slugs)):
            for j in range(i + 1, len(slugs)):
                p_idx_i, pp_i, pe_i = period_by_slug[slugs[i]]
                p_idx_j, pp_j, pe_j = period_by_slug[slugs[j]]
                break_lookup[(slugs[i], slugs[j])] = place_break_between(
                    place,
                    p_idx_i,
                    p_idx_j,
                    prev_period=pp_i.period,
                    curr_period=pp_j.period,
                    prev_date=pe_i.election.election_date,
                    curr_date=pe_j.election.election_date,
                )

        kind_muni_slices = [
            to_slice(
                pe,
                pe.result_contests,
                basis=pe.result_contests[0].basis,
                counted_with_other=pe.anomalies.counted_with_other_global,
                joint_postal=pe.anomalies.has_joint_postal,
                extra_refusal=pe.anomalies.municipality_extra_refusal(),
                contest_map=cmaps_by_slug[pe.election.slug],
            )
            for pe in of_kind
            if pe.result_contests
        ]
        latest_by_contest = latest_election_by_contest(kind_muni_slices)
        place_availability = latest_contest_availability_from_slices(
            place_slices, latest_by_contest
        )
        muni_availability = latest_contest_availability_from_slices(
            kind_muni_slices, latest_by_contest
        )

        place_series = build_party_series(
            place_slices,
            parties_by_key=data.party_registry.parties_by_key,
            all_dates_of_kind=all_dates,
            gaps=kind_gaps,
            unresolved_dates=unresolved_dates,
            place_break_lookup=break_lookup,
            area_name=area.name,
            place_level=True,
            include_comparison=True,
            latest_election_by_contest=latest_by_contest,
            latest_availability_by_contest=place_availability,
            ballot_breaks=brks,
        )
        allowed_pairs = frozenset((s["party"]["key"], s["contest"]) for s in place_series)
        allowed_points = frozenset(
            (s["party"]["key"], s["contest"], p["election"])
            for s in place_series
            for p in s["points"]
        )
        own_break_reasons = {
            (s["party"]["key"], s["contest"], p["election"]): p["break_reason"]
            for s in place_series
            for p in s["points"]
        }
        matched_pairs = [
            (pe, matched)
            for pe in of_kind
            if (matched := next((p for p in pe.places if p.place.slug == place_slug), None))
            is not None
        ]
        ref_areas = collect_reference_areas([pe.references for pe, _ in matched_pairs])
        ref_series_out = [
            build_reference_series(
                [
                    (
                        pe.election.slug,
                        pe.election.kind,
                        pe.election.election_date,
                        tuple((c.contest.kind, matched.basis) for c in matched.contests),
                        next((r for r in pe.references if r.area.key == ref_area.key), None),
                    )
                    for pe, matched in matched_pairs
                ],
                area=ref_area,
                party_registry=data.party_registry,
                all_dates_of_kind=all_dates,
                allowed_party_contests=allowed_pairs,
                allowed_points=allowed_points,
                own_break_reasons=own_break_reasons,
                latest_election_by_contest=latest_by_contest,
                latest_availability_by_contest=reference_latest_contest_availability(
                    {
                        pe.election.slug: next(
                            (r for r in pe.references if r.area.key == ref_area.key), None
                        )
                        for pe in of_kind
                    },
                    latest_by_contest,
                    contest_map_by_slug=cmaps_by_slug,
                ),
                gaps=kind_gaps,
                unresolved_dates=unresolved_dates,
                place_level=True,
                contest_map_by_slug=cmaps_by_slug,
                ballot_breaks=brks,
            )
            for ref_area in ref_areas
        ]

        tr = data.active_continuations.get(kind)
        kind_has_continuation = tr is not None and any(
            sl.source_contest_by_contest for sl in place_slices
        )
        place_slug_set = {sl.slug for sl in place_slices}
        matching_breaks = [b for b in brks if b.note_slugs & place_slug_set]
        kind_entry: dict[str, Any] = {
            "kind": kind,
            "series": place_series,
            "findings": compute_series_findings(
                place_series,
                contest_entries=build_series_contest_entries(
                    place_slices, data.party_registry.parties_by_key
                ),
            ),
            "municipality_series": build_party_series(
                muni_slices,
                parties_by_key=data.party_registry.parties_by_key,
                all_dates_of_kind=all_dates,
                gaps=kind_gaps,
                unresolved_dates=unresolved_dates,
                area_name=area.name,
                place_level=True,
                latest_election_by_contest=latest_by_contest,
                latest_availability_by_contest=muni_availability,
                ballot_breaks=brks,
            ),
            "reference_series": ref_series_out,
            "turnout": build_turnout_series(
                kind,
                place_slices,
                all_dates_of_kind=all_dates,
                gaps=kind_gaps,
                unresolved_dates=unresolved_dates,
                place_break_lookup=break_lookup,
                place_level=True,
            ),
        }
        kind_notes: list[dict[str, str]] = []
        if kind_has_continuation and tr is not None:
            kind_notes.append(tr.reader_note().to_dict())
        for b in matching_breaks:
            note_d = b.reader_note().to_dict()
            if note_d not in kind_notes:
                kind_notes.append(note_d)
        if kind_notes:
            kind_entry["notes"] = kind_notes
        kinds_out.append(kind_entry)

    return {
        "release": data.release.to_dict(),
        "area": area_dict(area.ars, area.name),
        "slug": place.slug,
        "name": place.name,
        "membership": membership,
        "kinds": kinds_out,
        "code_texts": build_code_texts(),
        "sources": dedup_sources(contributing),
    }
