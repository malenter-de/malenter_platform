"""Pure cross-source matching, leader-order and likely-duplicate rules for ``termine``.

Zero database imports: every rule from items 4, 6, 7, 8, 9 and 10 is expressed
over immutable event/occurrence snapshots and tested directly with unit tests.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from termine._rules_likely import (
    EventIndex,
    build_event_index,
    collect_likely_duplicates,
    present_slot,
)
from termine.checks import is_coming_occurrence
from termine.identity import extract_council_meeting
from termine.normalize import normalize_place, normalize_title


class JoinInvariantError(ValueError):
    """Raised when a ``joined_into`` assignment would self-join or chain through a joined event."""


@dataclass(frozen=True, slots=True)
class MatchOccurrence:
    """Immutable occurrence snapshot for pure matching decisions."""

    id: int
    original_starts_on: date
    original_start_time: time | None
    starts_on: date
    starts_at: datetime | None
    status: str


@dataclass(frozen=True, slots=True)
class MatchEvent:
    """Immutable event snapshot for pure matching decisions."""

    event_id: int
    public_id: uuid.UUID
    source_id: str
    source_rank: int
    event_key: str
    title: str
    place_id: int | None
    location_text: str | None
    council_meeting: str | None
    current_joined_into: int | None
    occurrences: tuple[MatchOccurrence, ...]


@dataclass(frozen=True, slots=True)
class LikelyDuplicate:
    """One likely duplicate pair reported for human inspection and left apart."""

    leader_event_id: int
    leader_public_id: uuid.UUID
    leader_source_id: str
    leader_title: str
    other_event_id: int
    other_public_id: uuid.UUID
    other_source_id: str
    other_title: str
    day: date
    differs: tuple[str, ...]
    detail: str


@dataclass(frozen=True, slots=True)
class UnjoinEvent:
    """Record of an existing join that no longer meets the certain-join rule and is undone."""

    event_id: int
    public_id: uuid.UUID
    source_id: str
    title: str
    previous_leader_id: int
    previous_leader_public_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class MatchDecision:
    """Pure result of evaluating cross-source joins, unjoins and likely duplicates."""

    joins: Mapping[int, int]
    """Final ``event_id -> leader_event_id`` mapping for every joined event."""
    unjoined: tuple[UnjoinEvent, ...]
    """Existing joins that are cleared or replaced by another leader."""
    likely_duplicates: tuple[LikelyDuplicate, ...]
    """Likely duplicate pairs among shown events, not stored in the database."""


def is_council_meeting_event(event: MatchEvent) -> bool:
    """Return whether ``event`` originates from a council meeting system."""
    return event.council_meeting is not None or extract_council_meeting(event.event_key) is not None


def _coming_occurrences(
    event: MatchEvent,
    *,
    as_of: datetime,
    zone: str,
) -> tuple[MatchOccurrence, ...]:
    return tuple(
        occ
        for occ in event.occurrences
        if is_coming_occurrence(occ.starts_on, occ.starts_at, as_of=as_of, zone=zone)
    )


def _all_coming_withdrawn(coming: Sequence[MatchOccurrence]) -> bool:
    return bool(coming) and all(occ.status == "withdrawn" for occ in coming)


def leader_sort_key(
    event: MatchEvent,
    *,
    as_of: datetime,
    zone: str = "Europe/Berlin",
) -> tuple[bool, int, str, str]:
    """Total ordering for leadership: non-withdrawn first, then rank, source_id, event_key.

    An event whose coming dates are all ``withdrawn`` sorts after events that
    can lead; an event whose coming dates are ``cancelled`` by its source still
    leads according to its rank.
    """
    coming = _coming_occurrences(event, as_of=as_of, zone=zone)
    return (
        _all_coming_withdrawn(coming),
        event.source_rank,
        event.source_id,
        event.event_key,
    )


def has_place(event: MatchEvent) -> bool:
    """Return whether ``event`` carries either a resolved ``place_id`` or non-empty printed place."""
    if event.place_id is not None:
        return True
    return bool(event.location_text and normalize_place(event.location_text))


def is_same_place(first: MatchEvent, second: MatchEvent) -> bool:
    """Return whether two events have the same place under item 6."""
    if first.place_id is not None and second.place_id is not None:
        return first.place_id == second.place_id
    if first.place_id is None and second.place_id is None:
        norm_a = normalize_place(first.location_text or "")
        norm_b = normalize_place(second.location_text or "")
        return bool(norm_a) and norm_a == norm_b
    return False


def _leader_slot_set(leader: MatchEvent, tz: ZoneInfo) -> set[tuple[date, time | None]]:
    """All ``(day, start_time)`` slots of ``leader``, both present and ``original_*``."""
    slots: set[tuple[date, time | None]] = set()
    for occ in leader.occurrences:
        slots.add(present_slot(occ, tz))
        slots.add((occ.original_starts_on, occ.original_start_time))
    return slots


def is_certain_match(
    candidate: MatchEvent,
    leader: MatchEvent,
    *,
    as_of: datetime,
    zone: str = "Europe/Berlin",
) -> bool:
    """Return whether ``candidate`` certainly matches ``leader`` under items 6 and 10."""
    if candidate.event_id == leader.event_id:
        return False
    if candidate.source_id == leader.source_id:
        return False
    if is_council_meeting_event(candidate) and is_council_meeting_event(leader):
        return False

    norm_cand_title = normalize_title(candidate.title)
    norm_lead_title = normalize_title(leader.title)
    if not norm_cand_title or norm_cand_title != norm_lead_title:
        return False
    if not is_same_place(candidate, leader):
        return False

    cand_coming = _coming_occurrences(candidate, as_of=as_of, zone=zone)
    if not cand_coming:
        return False

    tz = ZoneInfo(zone)
    leader_slots = _leader_slot_set(leader, tz)
    return all(present_slot(occ, tz) in leader_slots for occ in cand_coming)


def validate_join_map(join_map: Mapping[int, int]) -> None:
    """Enforce item 4 invariants: no self-join and no join pointing into a joined event."""
    for event_id, target_id in join_map.items():
        if event_id == target_id:
            msg = f"Event {event_id} cannot be joined into itself"
            raise JoinInvariantError(msg)
        if target_id in join_map:
            msg = (
                f"Event {event_id} cannot be joined into event {target_id}, "
                f"which is itself joined into {join_map[target_id]}"
            )
            raise JoinInvariantError(msg)


def decide_matches(
    events: Sequence[MatchEvent],
    *,
    as_of: datetime,
    zone: str = "Europe/Berlin",
) -> MatchDecision:
    """Compute final joins, undone joins and likely duplicates for ``events``.

    Deterministic and completely independent of input/loading order.
    """
    tz = ZoneInfo(zone)
    by_id: dict[int, MatchEvent] = {e.event_id: e for e in events}
    idx_by_id: dict[int, EventIndex] = {
        e.event_id: build_event_index(e, as_of=as_of, tz=tz) for e in events
    }

    frozen_past_joins: dict[int, int] = {}
    frozen_past_ids: set[int] = set()
    candidate_past_children: list[MatchEvent] = []

    # Item 9: a join whose events have no coming date any more stays as it is.
    # For a past child under a coming leader, decide upfront whether it can still
    # stay (matching title/place/source/council); undone past children enter
    # active_events so they can lead other events on the first run (F2).
    for ev in events:
        target_id = ev.current_joined_into
        if target_id is None or idx_by_id[ev.event_id].coming:
            continue
        target = by_id.get(target_id)
        if (
            target is None
            or target.event_id == ev.event_id
            or target.current_joined_into is not None
        ):
            continue
        if not idx_by_id[target.event_id].coming:
            frozen_past_joins[ev.event_id] = target.event_id
            frozen_past_ids.add(ev.event_id)
            continue
        ev_idx = idx_by_id[ev.event_id]
        target_idx = idx_by_id[target.event_id]
        if (
            ev.source_id != target.source_id
            and not (ev_idx.is_council and target_idx.is_council)
            and bool(ev_idx.norm_title)
            and ev_idx.norm_title == target_idx.norm_title
            and ev_idx.place_key is not None
            and ev_idx.place_key == target_idx.place_key
        ):
            candidate_past_children.append(ev)

    remaining_past_children = sorted(
        candidate_past_children,
        key=lambda e: (e.source_rank, e.source_id, e.event_key),
    )
    remaining_past_ids = {ev.event_id for ev in remaining_past_children}
    active_events = [
        ev
        for ev in events
        if ev.event_id not in frozen_past_ids and ev.event_id not in remaining_past_ids
    ]

    while True:
        desired_joins = dict(frozen_past_joins)
        ordered = sorted(
            active_events,
            key=lambda e: (
                _all_coming_withdrawn(idx_by_id[e.event_id].coming),
                e.source_rank,
                e.source_id,
                e.event_key,
            ),
        )

        leaders: list[MatchEvent] = []
        leaders_by_title_place: dict[tuple[str, tuple[str, int | str]], list[EventIndex]] = (
            defaultdict(list)
        )
        # Track leaders that already represent or contain a council meeting (item 10, F6).
        leader_council_ids: set[int] = set()
        council_refused_pairs: list[tuple[MatchEvent, MatchEvent, date]] = []

        for candidate in ordered:
            cand_idx = idx_by_id[candidate.event_id]
            if cand_idx.coming and cand_idx.norm_title and cand_idx.place_key is not None:
                matched_leader: MatchEvent | None = None
                refused_for_cand: list[MatchEvent] = []
                bucket = leaders_by_title_place.get((cand_idx.norm_title, cand_idx.place_key), ())
                for leader_idx in bucket:
                    leader = leader_idx.event
                    if candidate.source_id == leader.source_id:
                        continue
                    if not all(slot in leader_idx.all_slots for slot in cand_idx.coming_slots):
                        continue
                    if cand_idx.is_council and leader.event_id in leader_council_ids:
                        if not leader_idx.is_council and leader_idx.coming:
                            refused_for_cand.append(leader)
                        continue
                    matched_leader = leader
                    break
                if matched_leader is not None:
                    desired_joins[candidate.event_id] = matched_leader.event_id
                    if cand_idx.is_council:
                        leader_council_ids.add(matched_leader.event_id)
                    continue
                for refused_leader in refused_for_cand:
                    council_refused_pairs.append(
                        (refused_leader, candidate, cand_idx.coming_days_sorted[0])
                    )
            leaders.append(candidate)
            if cand_idx.norm_title and cand_idx.place_key is not None:
                leaders_by_title_place[(cand_idx.norm_title, cand_idx.place_key)].append(cand_idx)
            if cand_idx.is_council:
                leader_council_ids.add(candidate.event_id)

        leader_ids = {ldr.event_id for ldr in leaders}

        # Item 9 (F7): preserve an existing past-child join into a still-active leader, or follow
        # that leader if it joined a better source that also covers the child's dates.
        rejected_past: list[MatchEvent] = []
        for ev in remaining_past_children:
            target_id = ev.current_joined_into
            assert target_id is not None
            final_target_id = desired_joins.get(target_id, target_id)
            final_target = by_id.get(final_target_id)
            if final_target is None or final_target.event_id not in leader_ids:
                rejected_past.append(ev)
                continue
            ev_idx = idx_by_id[ev.event_id]
            target_idx = idx_by_id[final_target.event_id]
            if (
                ev.source_id == final_target.source_id
                or (ev_idx.is_council and final_target.event_id in leader_council_ids)
                or not ev_idx.norm_title
                or ev_idx.norm_title != target_idx.norm_title
                or ev_idx.place_key is None
                or ev_idx.place_key != target_idx.place_key
            ):
                rejected_past.append(ev)
                continue
            if final_target_id != target_id and (
                not ev.occurrences
                or not all(present_slot(occ, tz) in target_idx.all_slots for occ in ev.occurrences)
            ):
                rejected_past.append(ev)
                continue
            desired_joins[ev.event_id] = final_target.event_id
            if ev_idx.is_council:
                leader_council_ids.add(final_target.event_id)

        if not rejected_past:
            break
        rejected_ids = {ev.event_id for ev in rejected_past}
        remaining_past_children = [
            ev for ev in remaining_past_children if ev.event_id not in rejected_ids
        ]
        active_events.extend(rejected_past)

    validate_join_map(desired_joins)

    # Item 9 (F8): report every previous join that was cleared or replaced by another leader.
    unjoined: list[UnjoinEvent] = []
    for ev in sorted(events, key=lambda e: (e.source_id, e.event_key)):
        prev_leader_id = ev.current_joined_into
        if prev_leader_id is not None and desired_joins.get(ev.event_id) != prev_leader_id:
            prev_leader = by_id.get(prev_leader_id)
            unjoined.append(
                UnjoinEvent(
                    event_id=ev.event_id,
                    public_id=ev.public_id,
                    source_id=ev.source_id,
                    title=ev.title,
                    previous_leader_id=prev_leader_id,
                    previous_leader_public_id=(
                        prev_leader.public_id if prev_leader is not None else None
                    ),
                )
            )

    likely = collect_likely_duplicates(leaders, idx_by_id, likely_cls=LikelyDuplicate)
    if council_refused_pairs:
        extra = [
            LikelyDuplicate(
                leader_event_id=leader.event_id,
                leader_public_id=leader.public_id,
                leader_source_id=leader.source_id,
                leader_title=leader.title,
                other_event_id=other.event_id,
                other_public_id=other.public_id,
                other_source_id=other.source_id,
                other_title=other.title,
                day=day,
                differs=("council_conflict",),
                detail="would join, but leader already holds another council meeting",
            )
            for leader, other, day in council_refused_pairs
        ]
        likely = tuple(
            sorted(
                (*likely, *extra),
                key=lambda item: (
                    item.day,
                    item.leader_source_id,
                    item.leader_public_id.int,
                    item.other_source_id,
                    item.other_public_id.int,
                ),
            )
        )

    return MatchDecision(
        joins=desired_joins,
        unjoined=tuple(unjoined),
        likely_duplicates=likely,
    )
