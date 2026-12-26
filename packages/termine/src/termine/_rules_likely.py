"""Precomputed event index and item 7 likely-duplicate detection for :mod:`termine.rules`."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from termine.identity import extract_council_meeting
from termine.normalize import normalize_place, normalize_title

if TYPE_CHECKING:
    from termine.rules import LikelyDuplicate, MatchEvent, MatchOccurrence


@dataclass(frozen=True, slots=True)
class EventIndex:
    """Precomputed normalized keys and occurrence slots for one event."""

    event: MatchEvent
    norm_title: str
    place_key: tuple[str, int | str] | None
    is_council: bool
    coming: tuple[MatchOccurrence, ...]
    coming_days_sorted: tuple[date, ...]
    coming_days_set: frozenset[date]
    coming_slots: tuple[tuple[date, time | None], ...]
    coming_starts_by_day: Mapping[date, frozenset[time | None]]
    all_slots: frozenset[tuple[date, time | None]]
    all_starts_by_day: Mapping[date, frozenset[time | None]]


def present_slot(occ: MatchOccurrence, tz: ZoneInfo) -> tuple[date, time | None]:
    """Return ``(starts_on, local_time_or_None)`` for one occurrence."""
    if occ.starts_at is None:
        return (occ.starts_on, None)
    local = occ.starts_at if occ.starts_at.tzinfo is tz else occ.starts_at.astimezone(tz)
    return (occ.starts_on, time(local.hour, local.minute, local.second, local.microsecond))


def place_key(event: MatchEvent) -> tuple[str, int | str] | None:
    """Return canonical comparable place key (``place_id`` or normalized text), or ``None``."""
    if event.place_id is not None:
        return ("id", event.place_id)
    norm = normalize_place(event.location_text or "")
    return ("text", norm) if norm else None


def build_event_index(
    event: MatchEvent,
    *,
    as_of: datetime,
    tz: ZoneInfo,
) -> EventIndex:
    """Precompute normalized title, place key and slot indices once per event."""
    as_of_local_day = as_of.astimezone(tz).date()
    coming_list: list[MatchOccurrence] = []
    coming_slots_list: list[tuple[date, time | None]] = []
    coming_by_day_mut: dict[date, set[time | None]] = defaultdict(set)
    all_slots_mut: set[tuple[date, time | None]] = set()
    all_by_day_mut: dict[date, set[time | None]] = defaultdict(set)

    for occ in event.occurrences:
        present = present_slot(occ, tz)
        orig = (occ.original_starts_on, occ.original_start_time)
        all_slots_mut.add(present)
        all_slots_mut.add(orig)
        all_by_day_mut[present[0]].add(present[1])
        all_by_day_mut[orig[0]].add(orig[1])

        is_coming = (
            occ.starts_on >= as_of_local_day if occ.starts_at is None else occ.starts_at >= as_of
        )
        if is_coming:
            coming_list.append(occ)
            coming_slots_list.append(present)
            coming_by_day_mut[present[0]].add(present[1])

    coming_days = tuple(sorted(coming_by_day_mut))
    is_council = (
        event.council_meeting is not None or extract_council_meeting(event.event_key) is not None
    )
    return EventIndex(
        event=event,
        norm_title=normalize_title(event.title),
        place_key=place_key(event),
        is_council=is_council,
        coming=tuple(coming_list),
        coming_days_sorted=coming_days,
        coming_days_set=frozenset(coming_days),
        coming_slots=tuple(coming_slots_list),
        coming_starts_by_day={d: frozenset(ts) for d, ts in coming_by_day_mut.items()},
        all_slots=frozenset(all_slots_mut),
        all_starts_by_day={d: frozenset(ts) for d, ts in all_by_day_mut.items()},
    )


def collect_likely_duplicates(
    leaders: Sequence[MatchEvent],
    idx_by_id: Mapping[int, EventIndex],
    *,
    likely_cls: type[LikelyDuplicate],
) -> tuple[LikelyDuplicate, ...]:
    """Find all item 7 likely duplicate pairs among shown events with coming dates."""
    shown_with_coming = [
        idx_by_id[ldr.event_id] for ldr in leaders if idx_by_id[ldr.event_id].coming
    ]
    by_place: dict[tuple[str, int | str], list[int]] = defaultdict(list)
    by_title_with_place: dict[str, list[int]] = defaultdict(list)
    by_title_resolved: dict[str, list[int]] = defaultdict(list)
    by_title_unresolved: dict[str, list[int]] = defaultdict(list)
    by_title_no_place: dict[str, list[int]] = defaultdict(list)
    for pos, ldr_idx in enumerate(shown_with_coming):
        if ldr_idx.place_key is not None:
            by_place[ldr_idx.place_key].append(pos)
            if ldr_idx.norm_title:
                by_title_with_place[ldr_idx.norm_title].append(pos)
                if ldr_idx.event.place_id is not None:
                    by_title_resolved[ldr_idx.norm_title].append(pos)
                else:
                    by_title_unresolved[ldr_idx.norm_title].append(pos)
        elif ldr_idx.norm_title:
            by_title_no_place[ldr_idx.norm_title].append(pos)

    likely: list[LikelyDuplicate] = []

    # Branches 1 & 3: pairs sharing a known place.
    for positions in by_place.values():
        for i, pos_a in enumerate(positions):
            first_idx = shown_with_coming[pos_a]
            first = first_idx.event
            first_src = first.source_id
            first_council = first_idx.is_council
            first_days = first_idx.coming_days_sorted
            first_days_set = first_idx.coming_days_set
            first_all_by_day = first_idx.all_starts_by_day
            first_title = first_idx.norm_title
            first_all_slots = first_idx.all_slots
            first_eid = first.event_id
            first_pub = first.public_id
            first_raw_title = first.title

            for pos_b in positions[i + 1 :]:
                second_idx = shown_with_coming[pos_b]
                second = second_idx.event
                if first_src == second.source_id:
                    continue
                if first_council and second_idx.is_council:
                    continue
                second_days_set = second_idx.coming_days_set
                if first_days_set.isdisjoint(second_days_set):
                    continue

                second_coming_by_day = second_idx.coming_starts_by_day
                same_title = bool(first_title) and first_title == second_idx.norm_title

                if same_title:
                    lacked = [s for s in second_idx.coming_slots if s not in first_all_slots]
                    if lacked:
                        found_b3 = False
                        for day in first_days:
                            if day in second_days_set and not first_all_by_day[day].isdisjoint(
                                second_coming_by_day[day]
                            ):
                                missing_str = ", ".join(sorted({d.isoformat() for d, _ in lacked}))
                                likely.append(
                                    likely_cls(
                                        leader_event_id=first_eid,
                                        leader_public_id=first_pub,
                                        leader_source_id=first_src,
                                        leader_title=first_raw_title,
                                        other_event_id=second.event_id,
                                        other_public_id=second.public_id,
                                        other_source_id=second.source_id,
                                        other_title=second.title,
                                        day=day,
                                        differs=("extra_coming_date",),
                                        detail=(
                                            "other event has coming date(s) leader lacks "
                                            f"({missing_str})"
                                        ),
                                    )
                                )
                                found_b3 = True
                                break
                        if found_b3:
                            continue

                for day in first_days:
                    if day not in second_days_set:
                        continue
                    same_start = not first_all_by_day[day].isdisjoint(second_coming_by_day[day])
                    if not same_title:
                        differs: tuple[str, ...] = ("title",) if same_start else ("title", "start")
                        detail = (
                            "same place, title differs"
                            if same_start
                            else "same place, title and start differ"
                        )
                        likely.append(
                            likely_cls(
                                leader_event_id=first_eid,
                                leader_public_id=first_pub,
                                leader_source_id=first_src,
                                leader_title=first_raw_title,
                                other_event_id=second.event_id,
                                other_public_id=second.public_id,
                                other_source_id=second.source_id,
                                other_title=second.title,
                                day=day,
                                differs=differs,
                                detail=detail,
                            )
                        )
                        break
                    if not same_start:
                        likely.append(
                            likely_cls(
                                leader_event_id=first_eid,
                                leader_public_id=first_pub,
                                leader_source_id=first_src,
                                leader_title=first_raw_title,
                                other_event_id=second.event_id,
                                other_public_id=second.public_id,
                                other_source_id=second.source_id,
                                other_title=second.title,
                                day=day,
                                differs=("start",),
                                detail="same place, start differs",
                            )
                        )
                        break

    # Branch 2: same title and start on a shared coming day, place missing or unresolved on one side.
    def _add_branch2_pairs(
        left_by_title: Mapping[str, list[int]],
        right_by_title: Mapping[str, list[int]],
        *,
        differs: tuple[str, ...],
        label: str,
        side_has_place: str,
    ) -> None:
        for norm_title, right_positions in right_by_title.items():
            left_positions = left_by_title.get(norm_title)
            if not left_positions:
                continue
            for pos_a in left_positions:
                for pos_b in right_positions:
                    p1, p2 = (pos_a, pos_b) if pos_a < pos_b else (pos_b, pos_a)
                    first_idx = shown_with_coming[p1]
                    second_idx = shown_with_coming[p2]
                    first = first_idx.event
                    second = second_idx.event
                    if first.source_id == second.source_id:
                        continue
                    if first_idx.is_council and second_idx.is_council:
                        continue
                    second_days_set = second_idx.coming_days_set
                    if first_idx.coming_days_set.isdisjoint(second_days_set):
                        continue
                    first_all_by_day = first_idx.all_starts_by_day
                    second_coming_by_day = second_idx.coming_starts_by_day
                    for day in first_idx.coming_days_sorted:
                        if day in second_days_set and not first_all_by_day[day].isdisjoint(
                            second_coming_by_day[day]
                        ):
                            first_has = (
                                first_idx.place_key is not None
                                if side_has_place == "any"
                                else first.place_id is not None
                            )
                            missing_side = second.source_id if first_has else first.source_id
                            likely.append(
                                likely_cls(
                                    leader_event_id=first.event_id,
                                    leader_public_id=first.public_id,
                                    leader_source_id=first.source_id,
                                    leader_title=first.title,
                                    other_event_id=second.event_id,
                                    other_public_id=second.public_id,
                                    other_source_id=second.source_id,
                                    other_title=second.title,
                                    day=day,
                                    differs=differs,
                                    detail=f"same title and start, {label} on {missing_side}",
                                )
                            )
                            break

    _add_branch2_pairs(
        by_title_with_place,
        by_title_no_place,
        differs=("place_missing",),
        label="place missing",
        side_has_place="any",
    )
    _add_branch2_pairs(
        by_title_resolved,
        by_title_unresolved,
        differs=("place_unresolved",),
        label="place unresolved",
        side_has_place="resolved",
    )

    likely.sort(
        key=lambda item: (
            item.day,
            item.leader_source_id,
            item.leader_public_id.int,
            item.other_source_id,
            item.other_public_id.int,
        )
    )
    return tuple(likely)
