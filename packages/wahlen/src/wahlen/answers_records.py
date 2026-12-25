"""Answer builders for ``getComingElections`` and ``getCouncil``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

from malenter.freeze import ProblemError, area_dict
from wahlen.council import ELSEWHERE_LEVEL_ORDER
from wahlen.model import ReleaseMeta
from wahlen.prepare import PreparedWahlenData
from wahlen.records import (
    ComingConfig,
    ComingElection,
    is_coming_due_by,
    latest_possible_day,
)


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

    ordered_changes = [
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
    ordered_earlier = [
        item
        for _, item in sorted(
            enumerate(council.earlier),
            key=lambda pair: (-pair[1].election_date.toordinal(), pair[0]),
        )
    ]
    ordered_elsewhere = sorted(
        council.elsewhere,
        key=lambda item: (ELSEWHERE_LEVEL_ORDER.get(item.level, 99), item.level),
    )

    return {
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
