"""Pure read-API answer builders matching ``spec/api/wahlen.openapi.yaml``.

Implements all ten frozen operations without touching a database:
- ``list_election_areas`` (``listElectionAreas``)
- ``get_elections`` (``getElections``)
- ``get_election`` (``getElection``)
- ``get_history`` (``getHistory``)
- ``get_turnout_history`` (``getTurnoutHistory``)
- ``list_places`` (``listPlaces``)
- ``get_place`` (``getPlace``)
- ``get_coming_elections`` (``getComingElections``)
- ``get_council`` (``getCouncil``)
- ``get_direct_votes`` (``getDirectVotes``)
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from election_files import ContestKind, ElectionKind
from malenter.freeze import ProblemError, area_dict
from wahlen._answers_contest import serialize_contest as _serialize_contest
from wahlen.answers_places import build_get_place, build_list_places
from wahlen.answers_records import build_coming_elections, build_council, build_direct_votes
from wahlen.answers_series import (
    build_history_payload,
    build_turnout_history_payload,
    to_series_slice,
)
from wahlen.contest_continuations import (
    ballot_break_reason,
    chronological_transition_notes,
    contest_map_for_election,
    resolve_prev_contest,
)
from wahlen.findings import compute_places_findings
from wahlen.math_rules import (
    REASON_COUNTED_WITH_OTHER,
    REASON_FIRST_ELECTION,
    REASON_PLACE_MISSING_PREV,
    REASON_UNIT_NOT_COMPARED,
    comparison_refusal_reason,
    gap_covering,
)
from wahlen.model import SourceMeta
from wahlen.parties import is_person_election
from wahlen.places import place_break_between
from wahlen.prepare import (
    AggContest,
    PreparedElection,
    PreparedWahlenData,
    prepare_wahlen_data,
)
from wahlen.references_compare import (
    build_reference_series,
    collect_reference_areas,
)
from wahlen.votes import DirectVotesConfig

_ELECTION_KIND_ORDER: Mapping[str, int] = {
    "federal": 0,
    "european": 1,
    "state": 2,
    "district_council": 3,
    "municipal_council": 4,
    "mayor": 5,
    "district_administrator": 6,
    "state_referendum": 7,
    "municipal_referendum": 8,
}


def _election_ref(pe: PreparedElection) -> dict[str, Any]:
    el = pe.election
    return {
        "slug": el.slug,
        "kind": el.kind,
        "date": el.election_date.isoformat(),
        "round": el.round,
        "title": el.title.to_dict(),
        "result_status": pe.result_status,
        "coverage": pe.coverage,
    }


def _dedup_sources(elections: Sequence[PreparedElection]) -> list[dict[str, Any]]:
    by_id: dict[str, SourceMeta] = {}
    for pe in elections:
        for src in pe.election.sources:
            by_id[src.id] = src
    return [by_id[sid].to_dict() for sid in sorted(by_id)]


def _elections_of_kind(data: PreparedWahlenData, kind: ElectionKind) -> list[PreparedElection]:
    return [pe for pe in data.elections if pe.election.kind == kind]


def _neighbors_same_kind(
    data: PreparedWahlenData,
    pe: PreparedElection,
) -> tuple[PreparedElection | None, PreparedElection | None]:
    same = _elections_of_kind(data, pe.election.kind)
    idx = next(i for i, item in enumerate(same) if item.election.slug == pe.election.slug)
    return (same[idx - 1] if idx > 0 else None, same[idx + 1] if idx + 1 < len(same) else None)


def list_election_areas(data: PreparedWahlenData) -> dict[str, Any]:
    """Build ``listElectionAreas`` (``/v1/elections``)."""
    return {
        "release": data.release.to_dict(),
        "areas": [area_dict(data.area.ars, data.area.name)],
    }


def get_elections(data: PreparedWahlenData, ars: str) -> dict[str, Any]:
    """Build ``getElections`` (``/v1/elections/{ars}``), newest election first."""
    area = data.require_area(ars)
    return {
        "release": data.release.to_dict(),
        "area": area_dict(area.ars, area.name),
        "elections": [_election_ref(pe) for pe in reversed(data.elections)],
        "parties": [party.to_dict() for party in data.parties_used],
        "gaps": [gap.to_dict() for gap in data.gaps],
    }


def get_election(data: PreparedWahlenData, ars: str, slug: str) -> dict[str, Any]:
    """Build ``getElection`` (``/v1/elections/{ars}/elections/{election}``)."""
    area = data.require_area(ars)
    pe = data.elections_by_slug.get(slug)
    if pe is None:
        raise ProblemError(
            code="unknown_election",
            title="Unknown election",
            detail=f"No election {slug!r} exists in this release.",
            allowed=tuple(e.election.slug for e in data.elections),
        )

    prev_el, next_el = _neighbors_same_kind(data, pe)
    prev_slug = None if prev_el is None else prev_el.election.slug
    prev_res = {c.contest.kind: c for c in prev_el.result_contests} if prev_el else {}
    prev_bb = {c.contest.kind: c for c in prev_el.ballot_box_contests} if prev_el else {}
    prev_places = {p.place.slug: p for p in prev_el.places} if prev_el else {}
    curr_res_by_kind = {c.contest.kind: c for c in pe.result_contests}
    curr_bb_by_kind = {c.contest.kind: c for c in pe.ballot_box_contests}
    muni_own_refusal = pe.anomalies.municipality_extra_refusal() or (
        REASON_COUNTED_WITH_OTHER if pe.anomalies.counted_with_other_global else None
    )
    bb_own_refusal = pe.anomalies.ballot_box_extra_refusal() or (
        REASON_COUNTED_WITH_OTHER if pe.anomalies.counted_with_other_global else None
    )
    names_persons = is_person_election(pe.election.kind)

    def _prev_res_for(ck: ContestKind) -> AggContest | None:
        return resolve_prev_contest(
            prev_res,
            ck,
            pe.election.kind,
            data.active_continuations,
            prev_slug=prev_slug,
            curr_slug=pe.election.slug,
            ballot_breaks=data.ballot_breaks,
        )

    def _prev_bb_for(ck: ContestKind) -> AggContest | None:
        return resolve_prev_contest(
            prev_bb,
            ck,
            pe.election.kind,
            data.active_continuations,
            prev_slug=prev_slug,
            curr_slug=pe.election.slug,
            ballot_breaks=data.ballot_breaks,
        )

    def _missing_prev_refusal(ck: ContestKind, *, place_level: bool) -> Any:
        if prev_el is None:
            return None
        g = gap_covering(
            data.gaps,
            pe.election.kind,
            prev_el.election.election_date,
            place_level=place_level,
            contest=ck,
        )
        if g is not None:
            return g.note
        return ballot_break_reason(
            pe.election.kind, prev_el.election.slug, pe.election.slug, ck, data.ballot_breaks
        )

    result_out = [
        _serialize_contest(
            agg,
            area_name=area.name,
            prev_slug=prev_slug,
            prev_contest=(prev_c := _prev_res_for(agg.contest.kind)),
            refusal=(
                comparison_refusal_reason(
                    prev_kind=prev_el.election.kind,
                    curr_kind=pe.election.kind,
                    prev_basis=prev_c.basis,
                    curr_basis=agg.basis,
                    prev_counted_with_other=prev_el.anomalies.counted_with_other_global,
                    curr_counted_with_other=pe.anomalies.counted_with_other_global,
                    prev_joint_postal=prev_el.anomalies.has_joint_postal,
                    curr_joint_postal=pe.anomalies.has_joint_postal,
                    prev_extra_refusal=prev_el.anomalies.municipality_extra_refusal(),
                    curr_extra_refusal=pe.anomalies.municipality_extra_refusal(),
                    gaps=data.gaps,
                    prev_date=prev_el.election.election_date,
                    curr_date=pe.election.election_date,
                    place_level=False,
                    contest=agg.contest.kind,
                )
                if prev_el is not None and prev_c is not None
                else _missing_prev_refusal(agg.contest.kind, place_level=False)
            ),
            missing_prev_reason=REASON_FIRST_ELECTION,
            include_against=True,
            references=pe.references,
            own_against_refusal=muni_own_refusal,
            names_persons=names_persons,
            parties_by_key=data.party_registry.parties_by_key,
        )
        for agg in pe.result_contests
    ]

    bb_out = [
        _serialize_contest(
            agg,
            area_name=area.name,
            prev_slug=prev_slug,
            prev_contest=(prev_bb_c := _prev_bb_for(agg.contest.kind)),
            refusal=(
                comparison_refusal_reason(
                    prev_kind=prev_el.election.kind,
                    curr_kind=pe.election.kind,
                    prev_basis=prev_basis_c.basis,
                    curr_basis=agg.basis,
                    prev_counted_with_other=prev_el.anomalies.counted_with_other_global,
                    curr_counted_with_other=pe.anomalies.counted_with_other_global,
                    prev_extra_refusal=prev_el.anomalies.ballot_box_extra_refusal(),
                    curr_extra_refusal=pe.anomalies.ballot_box_extra_refusal(),
                    gaps=data.gaps,
                    prev_date=prev_el.election.election_date,
                    curr_date=pe.election.election_date,
                    place_level=True,
                    contest=agg.contest.kind,
                )
                if prev_el is not None
                and (
                    prev_basis_c := (
                        prev_bb_c if prev_bb_c is not None else _prev_res_for(agg.contest.kind)
                    )
                )
                is not None
                else _missing_prev_refusal(agg.contest.kind, place_level=True)
            ),
            missing_prev_reason=REASON_FIRST_ELECTION,
            include_against=True,
            references=pe.references,
            own_against_refusal=bb_own_refusal,
            names_persons=names_persons,
            parties_by_key=data.party_registry.parties_by_key,
        )
        for agg in pe.ballot_box_contests
    ]

    places_out: list[dict[str, Any]] = []
    for pp in pe.places:
        prev_pp = prev_places.get(pp.place.slug)
        prev_pp_c = {c.contest.kind: c for c in prev_pp.contests} if prev_pp else {}
        p_break = (
            place_break_between(
                pp.place,
                prev_pp.period_index,
                pp.period_index,
                prev_period=prev_pp.period,
                curr_period=pp.period,
                prev_date=prev_el.election.election_date,
                curr_date=pe.election.election_date,
            )
            if prev_pp is not None and prev_el is not None
            else None
        )
        if prev_el is None:
            missing_reason = REASON_FIRST_ELECTION
            eff_prev_slug: str | None = None
        elif prev_pp is None:
            missing_reason = prev_el.resolution.unresolved_reason or REASON_PLACE_MISSING_PREV
            eff_prev_slug = None
        else:
            missing_reason = REASON_FIRST_ELECTION
            eff_prev_slug = prev_slug

        places_out.append(
            {
                "slug": pp.place.slug,
                "name": pp.place.name,
                "basis": pp.basis,
                "unit_numbers": list(pp.unit_numbers),
                "contests": [
                    _serialize_contest(
                        agg,
                        area_name=area.name,
                        prev_slug=eff_prev_slug,
                        prev_contest=(
                            prev_p_c := resolve_prev_contest(
                                prev_pp_c,
                                agg.contest.kind,
                                pe.election.kind,
                                data.active_continuations,
                                prev_slug=eff_prev_slug,
                                curr_slug=pe.election.slug,
                                ballot_breaks=data.ballot_breaks,
                            )
                        ),
                        refusal=(
                            comparison_refusal_reason(
                                prev_kind=prev_el.election.kind,
                                curr_kind=pe.election.kind,
                                prev_basis=prev_p_c.basis,
                                curr_basis=agg.basis,
                                place_break=p_break,
                                prev_counted_with_other=prev_pp.counted_with_other,
                                curr_counted_with_other=pp.counted_with_other,
                                prev_joint_postal=(
                                    prev_p_c.basis != "ballot_box"
                                    and prev_el.anomalies.has_joint_postal
                                ),
                                curr_joint_postal=(
                                    agg.basis != "ballot_box" and pe.anomalies.has_joint_postal
                                ),
                                prev_extra_refusal=prev_pp.extra_refusal,
                                curr_extra_refusal=pp.extra_refusal,
                                gaps=data.gaps,
                                prev_date=prev_el.election.election_date,
                                curr_date=pe.election.election_date,
                                place_level=True,
                                contest=agg.contest.kind,
                            )
                            if prev_el is not None and prev_pp is not None and prev_p_c is not None
                            else (
                                _missing_prev_refusal(agg.contest.kind, place_level=True)
                                if prev_el is not None and prev_pp is not None
                                else None
                            )
                        ),
                        missing_prev_reason=missing_reason,
                        include_against=True,
                        references=pe.references,
                        municipality_ars=area.ars,
                        municipality_contest=(
                            curr_bb_by_kind.get(agg.contest.kind)
                            or curr_res_by_kind.get(agg.contest.kind)
                            if agg.basis == "ballot_box"
                            else curr_res_by_kind.get(agg.contest.kind)
                        ),
                        own_against_refusal=(
                            pp.extra_refusal
                            or (REASON_COUNTED_WITH_OTHER if pp.counted_with_other else None)
                        ),
                        municipality_against_refusal=(
                            bb_own_refusal if agg.basis == "ballot_box" else muni_own_refusal
                        ),
                        names_persons=names_persons,
                        parties_by_key=data.party_registry.parties_by_key,
                    )
                    for agg in pp.contests
                ],
            }
        )

    units_out = [
        {
            "number": unit.number,
            "printed_name": unit.printed_name,
            "basis": ub,
            "contests": [
                _serialize_contest(
                    agg,
                    area_name=area.name,
                    prev_slug=None,
                    prev_contest=None,
                    refusal=None,
                    missing_prev_reason=REASON_UNIT_NOT_COMPARED,
                    fixed_refusal=REASON_UNIT_NOT_COMPARED,
                )
                for agg in u_contests
            ],
        }
        for unit, ub, u_contests in pe.units
    ]

    payload: dict[str, Any] = {
        "release": data.release.to_dict(),
        "area": area_dict(area.ars, area.name),
        "election": _election_ref(pe),
        "previous": prev_slug,
        "next": None if next_el is None else next_el.election.slug,
        "result": result_out,
        "ballot_box_result": bb_out,
        "references": [ref.to_dict() for ref in pe.references],
        "references_reason": (
            None if pe.references_reason is None else pe.references_reason.to_dict()
        ),
        "places": places_out,
        "units": units_out,
        "seats": None if pe.seats is None else pe.seats.to_dict(),
        "checks": [chk.to_dict() for chk in pe.checks],
        "sources": _dedup_sources([pe]),
    }
    place_refusals = {
        pp.place.slug: refusal
        for pp in pe.places
        if (
            refusal := pp.extra_refusal
            or (REASON_COUNTED_WITH_OTHER if pp.counted_with_other else None)
        )
        is not None
    }
    payload["places_findings"] = compute_places_findings(
        payload,
        place_refusals=place_refusals or None,
    )
    if pe.reader_notes:
        payload["notes"] = [note.to_dict() for note in pe.reader_notes]
    return payload


def get_history(data: PreparedWahlenData, ars: str, kind: ElectionKind) -> dict[str, Any]:
    """Build ``getHistory`` (``/v1/elections/{ars}/history/{kind}``)."""
    area = data.require_area(ars)
    of_kind = _elections_of_kind(data, kind)
    all_dates = [pe.election.election_date for pe in of_kind]
    cmaps_by_slug = {
        pe.election.slug: contest_map_for_election(
            kind, pe.election.slug, data.active_continuations
        )
        for pe in of_kind
    }
    slices = [
        to_series_slice(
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
    kind_gaps = [g for g in data.gaps if g.kind == kind]
    tr = data.active_continuations.get(kind)
    brks = data.ballot_breaks.get(kind, ())
    hist_notes = chronological_transition_notes(tr, brks)
    return build_history_payload(
        release_dict=data.release.to_dict(),
        area_dict_val=area_dict(area.ars, area.name),
        kind=kind,
        of_kind=of_kind,
        slices=slices,
        parties_by_key=data.party_registry.parties_by_key,
        all_dates=all_dates,
        kind_gaps=kind_gaps,
        area_name=area.name,
        sources=_dedup_sources(of_kind),
        build_ref_series=build_reference_series,
        collect_ref_areas=collect_reference_areas,
        party_registry=data.party_registry,
        contest_map_by_slug=cmaps_by_slug,
        notes=hist_notes,
        ballot_breaks=brks,
    )


def get_turnout_history(data: PreparedWahlenData, ars: str) -> dict[str, Any]:
    """Build ``getTurnoutHistory`` (``/v1/elections/{ars}/turnout``)."""
    area = data.require_area(ars)
    return build_turnout_history_payload(
        release_dict=data.release.to_dict(),
        area_dict_val=area_dict(area.ars, area.name),
        elections=data.elections,
        kind_order=_ELECTION_KIND_ORDER,
        to_slice=to_series_slice,
        gaps=data.gaps,
        sources=_dedup_sources(data.elections),
    )


def list_places(data: PreparedWahlenData, ars: str) -> dict[str, Any]:
    """Build ``listPlaces`` (``/v1/elections/{ars}/places``)."""
    area = data.require_area(ars)
    return build_list_places(data, area)


def get_place(data: PreparedWahlenData, ars: str, place_slug: str) -> dict[str, Any]:
    """Build ``getPlace`` (``/v1/elections/{ars}/places/{place}``)."""
    area = data.require_area(ars)
    return build_get_place(
        data,
        area,
        place_slug,
        kind_order=_ELECTION_KIND_ORDER,
        to_slice=to_series_slice,
        dedup_sources=_dedup_sources,
    )


def get_coming_elections(data: PreparedWahlenData, ars: str) -> dict[str, Any]:
    """Build ``getComingElections`` (``/v1/elections/{ars}/coming``)."""
    return build_coming_elections(data, ars, kind_order=_ELECTION_KIND_ORDER)


def get_council(data: PreparedWahlenData, ars: str) -> dict[str, Any]:
    """Build ``getCouncil`` (``/v1/elections/{ars}/council``)."""
    return build_council(data, ars)


def get_direct_votes(
    data: PreparedWahlenData,
    ars: str,
    votes: DirectVotesConfig | None = None,
) -> dict[str, Any]:
    """Build ``getDirectVotes`` (``/v1/elections/{ars}/direct-votes``)."""
    return build_direct_votes(data, ars, votes)


DEFAULT_SPEC_PATH = Path("spec/api/wahlen.openapi.yaml")
PRUNE_SUBDIR = Path("v1/elections")


def build_frozen_answers(
    data: PreparedWahlenData,
    *,
    votes: DirectVotesConfig | None = None,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Build every frozen answer tuple ``(operation_id, address, payload)``."""
    ars = data.area.ars
    place_list = list_places(data, ars)
    answers: list[tuple[str, str, dict[str, Any]]] = [
        ("listElectionAreas", "/v1/elections", list_election_areas(data)),
        ("getElections", f"/v1/elections/{ars}", get_elections(data, ars)),
        ("getTurnoutHistory", f"/v1/elections/{ars}/turnout", get_turnout_history(data, ars)),
        ("listPlaces", f"/v1/elections/{ars}/places", place_list),
    ]

    for pe in data.elections:
        slug = pe.election.slug
        answers.append(
            (
                "getElection",
                f"/v1/elections/{ars}/elections/{slug}",
                get_election(data, ars, slug),
            )
        )

    kinds_present = sorted({pe.election.kind for pe in data.elections})
    for kind in kinds_present:
        answers.append(
            (
                "getHistory",
                f"/v1/elections/{ars}/history/{kind}",
                get_history(data, ars, kind),
            )
        )

    for place_entry in place_list["places"]:
        p_slug = str(place_entry["slug"])
        answers.append(
            (
                "getPlace",
                f"/v1/elections/{ars}/places/{p_slug}",
                get_place(data, ars, p_slug),
            )
        )

    if data.coming is not None:
        answers.append(
            (
                "getComingElections",
                f"/v1/elections/{ars}/coming",
                get_coming_elections(data, ars),
            )
        )

    if data.council is not None:
        answers.append(
            (
                "getCouncil",
                f"/v1/elections/{ars}/council",
                get_council(data, ars),
            )
        )

    if votes is not None:
        answers.append(
            (
                "getDirectVotes",
                f"/v1/elections/{ars}/direct-votes",
                get_direct_votes(data, ars, votes),
            )
        )

    return answers


__all__ = [
    "DEFAULT_SPEC_PATH",
    "PRUNE_SUBDIR",
    "PreparedWahlenData",
    "build_frozen_answers",
    "get_coming_elections",
    "get_council",
    "get_direct_votes",
    "get_election",
    "get_elections",
    "get_history",
    "get_place",
    "get_turnout_history",
    "list_election_areas",
    "list_places",
    "prepare_wahlen_data",
]
