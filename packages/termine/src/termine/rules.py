"""Pure cross-source matching, leader-order and likely-duplicate rules for ``termine``.

Zero database imports: every rule from items 4, 6, 7, 8, 9 and 10 is expressed
over immutable event/occurrence snapshots and tested directly with unit tests.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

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
    """Existing joins that are cleared to ``NULL``."""
    likely_duplicates: tuple[LikelyDuplicate, ...]
    """Likely duplicate pairs among shown events, not stored in the database."""


def is_council_meeting_event(event: MatchEvent) -> bool:
    """Return whether ``event`` originates from a council meeting system."""
    return event.council_meeting is not None or extract_council_meeting(event.event_key) is not None


def _present_slot(occ: MatchOccurrence, tz: ZoneInfo) -> tuple[date, time | None]:
    if occ.starts_at is None:
        return (occ.starts_on, None)
    local = occ.starts_at.astimezone(tz)
    return (occ.starts_on, local.time().replace(tzinfo=None))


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
        slots.add(_present_slot(occ, tz))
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

    cand_coming = _coming_occurrences(candidate, as_of=as_of, zone=zone)
    if not cand_coming:
        return False

    norm_cand_title = normalize_title(candidate.title)
    norm_lead_title = normalize_title(leader.title)
    if not norm_cand_title or norm_cand_title != norm_lead_title:
        return False
    if not is_same_place(candidate, leader):
        return False

    tz = ZoneInfo(zone)
    leader_slots = _leader_slot_set(leader, tz)
    return all(_present_slot(occ, tz) in leader_slots for occ in cand_coming)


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


def _classify_likely_pair(
    first: MatchEvent,
    second: MatchEvent,
    *,
    first_coming: Sequence[MatchOccurrence],
    second_coming: Sequence[MatchOccurrence],
    tz: ZoneInfo,
) -> LikelyDuplicate | None:
    """Classify an unordered pair ``(first, second)`` of shown events under item 7."""
    if first.source_id == second.source_id:
        return None
    if is_council_meeting_event(first) and is_council_meeting_event(second):
        return None
    if not first_coming or not second_coming:
        return None

    first_days = {occ.starts_on for occ in first_coming}
    second_days = {occ.starts_on for occ in second_coming}
    shared_days = sorted(first_days & second_days)
    if not shared_days:
        return None

    same_title = bool(normalize_title(first.title)) and (
        normalize_title(first.title) == normalize_title(second.title)
    )
    same_place = is_same_place(first, second)
    place_missing_one = has_place(first) != has_place(second)

    first_all_slots = _leader_slot_set(first, tz)
    second_coming_slots = [_present_slot(occ, tz) for occ in second_coming]

    def _starts_on_day_for_first(day: date) -> set[time | None]:
        return {slot_time for slot_day, slot_time in first_all_slots if slot_day == day}

    def _starts_on_day_for_second(day: date) -> set[time | None]:
        return {slot_time for slot_day, slot_time in second_coming_slots if slot_day == day}

    # Branch 3: everything as in item 6 except the second event has a coming date the leader lacks.
    if same_title and same_place:
        lacked = [slot for slot in second_coming_slots if slot not in first_all_slots]
        matching_days = [
            day
            for day in shared_days
            if _starts_on_day_for_first(day) & _starts_on_day_for_second(day)
        ]
        if matching_days and lacked:
            missing_days_str = ", ".join(sorted({d.isoformat() for d, _ in lacked}))
            return LikelyDuplicate(
                leader_event_id=first.event_id,
                leader_public_id=first.public_id,
                leader_source_id=first.source_id,
                leader_title=first.title,
                other_event_id=second.event_id,
                other_public_id=second.public_id,
                other_source_id=second.source_id,
                other_title=second.title,
                day=matching_days[0],
                differs=("extra_coming_date",),
                detail=f"other event has coming date(s) leader lacks ({missing_days_str})",
            )

    # Branch 1: same place and the start or the title differs on a shared coming day.
    if same_place:
        for day in shared_days:
            same_start = bool(_starts_on_day_for_first(day) & _starts_on_day_for_second(day))
            if not same_title and not same_start:
                return LikelyDuplicate(
                    leader_event_id=first.event_id,
                    leader_public_id=first.public_id,
                    leader_source_id=first.source_id,
                    leader_title=first.title,
                    other_event_id=second.event_id,
                    other_public_id=second.public_id,
                    other_source_id=second.source_id,
                    other_title=second.title,
                    day=day,
                    differs=("title", "start"),
                    detail="same place, title and start differ",
                )
            if not same_title:
                return LikelyDuplicate(
                    leader_event_id=first.event_id,
                    leader_public_id=first.public_id,
                    leader_source_id=first.source_id,
                    leader_title=first.title,
                    other_event_id=second.event_id,
                    other_public_id=second.public_id,
                    other_source_id=second.source_id,
                    other_title=second.title,
                    day=day,
                    differs=("title",),
                    detail="same place, title differs",
                )
            if not same_start:
                return LikelyDuplicate(
                    leader_event_id=first.event_id,
                    leader_public_id=first.public_id,
                    leader_source_id=first.source_id,
                    leader_title=first.title,
                    other_event_id=second.event_id,
                    other_public_id=second.public_id,
                    other_source_id=second.source_id,
                    other_title=second.title,
                    day=day,
                    differs=("start",),
                    detail="same place, start differs",
                )

    # Branch 2: same title and start on a shared coming day, and place is missing on one side.
    if same_title and place_missing_one:
        for day in shared_days:
            if _starts_on_day_for_first(day) & _starts_on_day_for_second(day):
                missing_side = second.source_id if has_place(first) else first.source_id
                return LikelyDuplicate(
                    leader_event_id=first.event_id,
                    leader_public_id=first.public_id,
                    leader_source_id=first.source_id,
                    leader_title=first.title,
                    other_event_id=second.event_id,
                    other_public_id=second.public_id,
                    other_source_id=second.source_id,
                    other_title=second.title,
                    day=day,
                    differs=("place_missing",),
                    detail=f"same title and start, place missing on {missing_side}",
                )

    return None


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
    coming_by_id: dict[int, tuple[MatchOccurrence, ...]] = {
        e.event_id: _coming_occurrences(e, as_of=as_of, zone=zone) for e in events
    }

    desired_joins: dict[int, int] = {}
    frozen_past_ids: set[int] = set()
    past_with_coming_leader: list[MatchEvent] = []

    # Item 9: a join whose events have no coming date any more stays as it is.
    for ev in events:
        target_id = ev.current_joined_into
        if target_id is None or coming_by_id[ev.event_id]:
            continue
        target = by_id.get(target_id)
        if (
            target is None
            or target.event_id == ev.event_id
            or target.current_joined_into is not None
        ):
            continue
        if not coming_by_id[target.event_id]:
            desired_joins[ev.event_id] = target.event_id
            frozen_past_ids.add(ev.event_id)
        else:
            past_with_coming_leader.append(ev)

    active_events = [
        ev
        for ev in events
        if ev.event_id not in frozen_past_ids and ev not in past_with_coming_leader
    ]
    ordered = sorted(
        active_events,
        key=lambda e: (
            _all_coming_withdrawn(coming_by_id[e.event_id]),
            e.source_rank,
            e.source_id,
            e.event_key,
        ),
    )

    leaders: list[MatchEvent] = []
    for candidate in ordered:
        if coming_by_id[candidate.event_id]:
            matched_leader: MatchEvent | None = None
            for leader in leaders:
                if is_certain_match(candidate, leader, as_of=as_of, zone=zone):
                    matched_leader = leader
                    break
            if matched_leader is not None:
                desired_joins[candidate.event_id] = matched_leader.event_id
                continue
        leaders.append(candidate)

    leader_ids = {ldr.event_id for ldr in leaders}

    # Preserve an existing past-child join into a still-active leader only while
    # the target still leads and non-date fields still satisfy item 6.
    for ev in past_with_coming_leader:
        target_id = ev.current_joined_into
        assert target_id is not None
        target = by_id.get(target_id)
        if (
            target is not None
            and target.event_id in leader_ids
            and ev.source_id != target.source_id
            and not (is_council_meeting_event(ev) and is_council_meeting_event(target))
            and bool(normalize_title(ev.title))
            and normalize_title(ev.title) == normalize_title(target.title)
            and is_same_place(ev, target)
        ):
            desired_joins[ev.event_id] = target.event_id

    validate_join_map(desired_joins)

    unjoined: list[UnjoinEvent] = []
    for ev in sorted(events, key=lambda e: (e.source_id, e.event_key)):
        prev_leader_id = ev.current_joined_into
        if prev_leader_id is not None and ev.event_id not in desired_joins:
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

    # Item 7: likely duplicates among shown events with coming dates.
    shown_with_coming = [ldr for ldr in leaders if coming_by_id[ldr.event_id]]
    likely: list[LikelyDuplicate] = []
    for idx, first in enumerate(shown_with_coming):
        for second in shown_with_coming[idx + 1 :]:
            pair = _classify_likely_pair(
                first,
                second,
                first_coming=coming_by_id[first.event_id],
                second_coming=coming_by_id[second.event_id],
                tz=tz,
            )
            if pair is not None:
                likely.append(pair)

    likely.sort(
        key=lambda item: (
            item.day,
            item.leader_source_id,
            str(item.leader_public_id),
            item.other_source_id,
            str(item.other_public_id),
        )
    )

    return MatchDecision(
        joins=desired_joins,
        unjoined=tuple(unjoined),
        likely_duplicates=tuple(likely),
    )
