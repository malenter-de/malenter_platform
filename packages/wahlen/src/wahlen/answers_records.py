"""Answer builders for ``getComingElections``, ``getCouncil`` and ``getDirectVotes``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

from malenter.freeze import ProblemError, area_dict
from wahlen.council import ELSEWHERE_LEVEL_ORDER, EarlierCouncil
from wahlen.findings import annotate_council_seat_changes, round_whole_percent
from wahlen.math_rules import round_percent
from wahlen.model import ReleaseMeta
from wahlen.prepare import PreparedElection, PreparedWahlenData
from wahlen.records import (
    ComingConfig,
    ComingElection,
    is_coming_due_by,
    latest_possible_day,
)
from wahlen.seats import _find_printed_seat_allocation
from wahlen.votes import DirectVote, DirectVotesConfig, validate_votes_against_gaps


def release_date_from_meta(release: ReleaseMeta) -> date:
    """Extract the calendar release date from ``release.released_at``."""
    return datetime.fromisoformat(release.released_at).date()


def _coming_sort_key(
    entry: ComingElection,
    kind_order: Mapping[str, int],
) -> tuple[date, int, date, int, str]:
    if entry.from_date is not None and entry.to_date is not None:
        return (
            entry.from_date,
            0,
            entry.to_date,
            kind_order.get(entry.kind, 99),
            entry.title.de,
        )
    year_end = date(entry.year, 12, 31)
    return (
        year_end,
        1,
        year_end,
        kind_order.get(entry.kind, 99),
        entry.title.de,
    )


def split_coming_elections(
    coming: ComingConfig,
    as_of: date,
    *,
    kind_order: Mapping[str, int],
) -> tuple[tuple[ComingElection, ...], tuple[ComingElection, ...]]:
    """Split coming elections into ``(active_sorted, omitted_past)`` for ``as_of``."""
    active: list[ComingElection] = []
    omitted: list[ComingElection] = []
    for entry in coming.entries:
        if is_coming_due_by(entry, as_of):
            omitted.append(entry)
        else:
            active.append(entry)
    active.sort(key=lambda item: _coming_sort_key(item, kind_order))
    omitted.sort(key=lambda item: _coming_sort_key(item, kind_order))
    return tuple(active), tuple(omitted)


def format_omitted_coming_notice(
    omitted: Sequence[ComingElection],
    as_of: date,
) -> str:
    """Format a single-line freeze notice for coming elections dropped because they are past."""
    items = ", ".join(
        f"{entry.kind} ({latest_possible_day(entry).isoformat()})" for entry in omitted
    )
    return (
        f"wahlen note: omitted {len(omitted)} past coming election(s) "
        f"due by {as_of.isoformat()}: {items}"
    )


def build_coming_elections(
    data: PreparedWahlenData,
    ars: str,
    *,
    kind_order: Mapping[str, int],
) -> dict[str, Any]:
    """Build ``getComingElections`` (``/v1/elections/{ars}/coming``)."""
    area = data.require_area(ars)
    if data.coming is None:
        raise ProblemError(
            code="no_coming_elections",
            title="No coming elections",
            detail=f"No coming.toml record exists for area {ars!r}.",
        )
    as_of = release_date_from_meta(data.release)
    active, _ = split_coming_elections(data.coming, as_of, kind_order=kind_order)
    return {
        "release": data.release.to_dict(),
        "area": area_dict(area.ars, area.name),
        "coming": [
            {
                "kind": item.kind,
                "title": item.title.to_dict(),
                "certainty": item.certainty,
                "year": item.year,
                "when": item.when.to_dict(),
                "from": None if item.from_date is None else item.from_date.isoformat(),
                "to": None if item.to_date is None else item.to_date.isoformat(),
                "note": None if item.note is None else item.note.to_dict(),
                "source_url": item.source_url,
                "checked_on": item.checked_on.isoformat(),
            }
            for item in active
        ],
    }


def _seat_source_url(pe: PreparedElection) -> str:
    if _find_printed_seat_allocation(pe.election) is not None:
        return pe.election.sources[0].official_url
    for sec in pe.election.second_sources:
        if _find_printed_seat_allocation(sec) is not None and sec.sources:
            return sec.sources[0].official_url
    return pe.election.sources[0].official_url


def ordered_council_changes(council: Any) -> list[Any]:
    """Return ``council.changes`` newest first with undated entries last."""
    return [
        item
        for _, item in sorted(
            enumerate(council.changes),
            key=lambda pair: (
                (0, -pair[1].change_date.toordinal(), pair[0])
                if pair[1].change_date is not None
                else (1, 0, pair[0])
            ),
        )
    ]


def ordered_council_earlier(data: PreparedWahlenData) -> list[EarlierCouncil]:
    """Return all earlier councils merged from ``council.toml`` and loaded elections, newest first."""
    if data.council is None:
        return []
    council = data.council
    current_pe = data.elections_by_slug.get(council.election)
    current_date = None if current_pe is None else current_pe.election.election_date
    earlier_by_slug: dict[str, EarlierCouncil] = {item.election: item for item in council.earlier}
    for pe in data.elections:
        if pe.election.kind != "municipal_council" or pe.seats is None:
            continue
        if pe.election.slug == council.election or pe.election.slug in earlier_by_slug:
            continue
        if current_date is not None and pe.election.election_date >= current_date:
            continue
        earlier_by_slug[pe.election.slug] = EarlierCouncil(
            election=pe.election.slug,
            election_date=pe.election.election_date,
            source_url=_seat_source_url(pe),
            seats=pe.seats,
        )
    return sorted(
        earlier_by_slug.values(),
        key=lambda item: (-item.election_date.toordinal(), item.election),
    )


def ordered_council_elsewhere(council: Any) -> list[Any]:
    """Return ``council.elsewhere`` in display level order."""
    return sorted(
        council.elsewhere,
        key=lambda item: (ELSEWHERE_LEVEL_ORDER.get(item.level, 99), item.level),
    )


def build_council(data: PreparedWahlenData, ars: str) -> dict[str, Any]:
    """Build ``getCouncil`` (``/v1/elections/{ars}/council``)."""
    area = data.require_area(ars)
    if data.council is None:
        raise ProblemError(
            code="no_council",
            title="No council record",
            detail=f"No council.toml record exists for area {ars!r}.",
        )
    council = data.council
    ordered_changes = ordered_council_changes(council)
    ordered_earlier = ordered_council_earlier(data)
    ordered_elsewhere = ordered_council_elsewhere(council)

    payload: dict[str, Any] = {
        "release": data.release.to_dict(),
        "area": area_dict(area.ars, area.name),
        "election": council.election,
        "as_of": council.as_of.isoformat(),
        "source_url": council.source_url,
        "seats": council.seats.to_dict(),
        "members": [
            {
                "name": m.name,
                "group": m.group,
                "role": None if m.role is None else m.role.to_dict(),
                "since": None if m.since is None else m.since.isoformat(),
                "since_url": m.since_url,
                "profile_url": m.profile_url,
            }
            for m in council.members
        ],
        "changes": [
            {
                "date": None if c.change_date is None else c.change_date.isoformat(),
                "group": c.group,
                "source_url": c.source_url,
                "note": None if c.note is None else c.note.to_dict(),
            }
            for c in ordered_changes
        ],
        "earlier": [
            {
                "election": e.election,
                "date": e.election_date.isoformat(),
                "source_url": e.source_url,
                "seats": e.seats.to_dict(),
            }
            for e in ordered_earlier
        ],
        "elsewhere": [
            {
                "level": link.level,
                "title": link.title.to_dict(),
                "url": link.url,
            }
            for link in ordered_elsewhere
        ],
    }
    return annotate_council_seat_changes(payload)


def _serialize_direct_vote(vote: DirectVote) -> dict[str, Any]:
    results_out: list[dict[str, Any]] = []
    for res in vote.results:
        option_results: list[dict[str, Any]] = []
        for idx, opt in enumerate(vote.options):
            opt_votes = None if res.votes is None else res.votes[idx]
            option_results.append(
                {
                    "name": opt.name.to_dict(),
                    "votes": opt_votes,
                    "share_percent": round_percent(opt_votes, res.valid),
                    "of_entitled_percent": round_percent(opt_votes, res.entitled),
                }
            )
        results_out.append(
            {
                "area_name": res.area_name.to_dict(),
                "area_level": res.area_level,
                "entitled": res.entitled,
                "voters": res.voters,
                "turnout_percent": round_percent(res.voters, res.entitled),
                "turnout_of_100": round_whole_percent(res.voters, res.entitled),
                "invalid": res.invalid,
                "valid": res.valid,
                "options": option_results,
                "source_url": res.source_url,
                "source_title": res.source_title.to_dict(),
                "source_ref": res.source_ref,
            }
        )
    return {
        "kind": vote.kind,
        "date": vote.vote_date.isoformat(),
        "title": vote.title.to_dict(),
        "question_note": vote.question_note.to_dict(),
        "scope": vote.scope,
        "outcome": vote.outcome,
        "note": None if vote.note is None else vote.note.to_dict(),
        "checked_on": vote.checked_on.isoformat(),
        "source_url": vote.source_url,
        "source_title": None if vote.source_title is None else vote.source_title.to_dict(),
        "options": [
            {"name": opt.name.to_dict(), "text": opt.text.to_dict()} for opt in vote.options
        ],
        "results": results_out,
    }


def ordered_direct_votes(votes: DirectVotesConfig) -> list[DirectVote]:
    """Return ``votes.votes`` newest first, matching ``getDirectVotes``."""
    return [
        item
        for _, item in sorted(
            enumerate(votes.votes),
            key=lambda pair: (-pair[1].vote_date.toordinal(), pair[1].kind, pair[0]),
        )
    ]


def ordered_direct_vote_petitions(votes: DirectVotesConfig) -> list[Any]:
    """Return ``votes.petitions`` newest first, matching ``getDirectVotes``."""
    return [
        item
        for _, item in sorted(
            enumerate(votes.petitions),
            key=lambda pair: (
                -pair[1].year,
                0 if pair[1].petition_date is not None else 1,
                -(pair[1].petition_date.toordinal() if pair[1].petition_date is not None else 0),
                pair[0],
            ),
        )
    ]


def build_direct_votes(
    data: PreparedWahlenData,
    ars: str,
    votes: DirectVotesConfig | None = None,
) -> dict[str, Any]:
    """Build ``getDirectVotes`` (``/v1/elections/{ars}/direct-votes``)."""
    area = data.require_area(ars)
    if votes is None:
        raise ProblemError(
            code="no_direct_votes",
            title="No direct votes record",
            detail=f"No votes.toml record exists for area {ars!r}.",
        )
    validate_votes_against_gaps(votes, data.gaps)

    ordered_votes = ordered_direct_votes(votes)
    ordered_petitions = ordered_direct_vote_petitions(votes)

    return {
        "release": data.release.to_dict(),
        "area": area_dict(area.ars, area.name),
        "votes": [_serialize_direct_vote(v) for v in ordered_votes],
        "petitions": [
            {
                "year": p.year,
                "date": None if p.petition_date is None else p.petition_date.isoformat(),
                "title": p.title.to_dict(),
                "note": p.note.to_dict(),
                "source_url": p.source_url,
                "source_title": p.source_title.to_dict(),
                "checked_on": None if p.checked_on is None else p.checked_on.isoformat(),
            }
            for p in ordered_petitions
        ],
        "rules": [
            {
                "level": r.level,
                "title": r.title.to_dict(),
                "steps": [step.to_dict() for step in r.steps],
                "source_url": r.source_url,
                "source_title": r.source_title.to_dict(),
                "as_of": r.as_of.isoformat(),
                "checked_on": r.checked_on.isoformat(),
            }
            for r in votes.rules
        ],
    }
