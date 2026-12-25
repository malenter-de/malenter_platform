"""Occurrence pairing and change-history helpers for :mod:`termine._reconcile`."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from termine._store import ExistingOccurrence
from termine.checks import UnfoldedOccurrence, is_change_recent, is_coming_occurrence

_MAX_SERIES_SHIFT_DAYS = 14


def same_instant(a: datetime | None, b: datetime | None) -> bool:
    """Compare two aware datetimes by UTC instant, avoiding PEP 495 fold inequality."""
    if a is None or b is None:
        return a is b
    return a.astimezone(UTC) == b.astimezone(UTC)


def current_slot_key(occ: ExistingOccurrence, tz: ZoneInfo) -> tuple[date, time | None]:
    """Return an occurrence's current ``(starts_on, local start time)`` slot."""
    if occ.starts_at is None:
        return (occ.starts_on, None)
    local = occ.starts_at.astimezone(tz)
    return (occ.starts_on, local.time().replace(tzinfo=None))


def build_changed_from(
    existing: ExistingOccurrence,
    incoming: UnfoldedOccurrence,
    *,
    tz: ZoneInfo,
    fetched_at: datetime,
    old_place: str | None,
    place_changed: bool,
    old_title: str | None,
    title_changed: bool,
) -> dict[str, Any] | None:
    """Build ``changed_from`` when time, place or title changed, preserving recent prior changes."""
    day_changed = existing.starts_on != incoming.starts_on
    time_changed = not same_instant(existing.starts_at, incoming.starts_at)
    ends_at_changed = not same_instant(existing.ends_at, incoming.ends_at)
    ends_on_changed = existing.ends_on != incoming.ends_on

    if not (
        day_changed
        or time_changed
        or ends_at_changed
        or ends_on_changed
        or place_changed
        or title_changed
    ):
        return None

    prior = (
        existing.changed_from
        if (
            isinstance(existing.changed_from, dict)
            and is_change_recent(existing.changed_at, as_of=fetched_at)
        )
        else {}
    )

    payload: dict[str, Any] = {
        "starts_on": (existing.starts_on.isoformat() if day_changed else prior.get("starts_on")),
        "starts_at": (
            (
                existing.starts_at.astimezone(tz).isoformat()
                if existing.starts_at is not None
                else None
            )
            if time_changed
            else prior.get("starts_at")
        ),
        "place": old_place if place_changed else prior.get("place"),
    }

    if ends_at_changed:
        payload["ends_at"] = (
            existing.ends_at.astimezone(tz).isoformat() if existing.ends_at is not None else None
        )
    elif "ends_at" in prior and prior["ends_at"] is not None:
        payload["ends_at"] = prior["ends_at"]

    if ends_on_changed:
        payload["ends_on"] = existing.ends_on.isoformat() if existing.ends_on is not None else None
    elif "ends_on" in prior and prior["ends_on"] is not None:
        payload["ends_on"] = prior["ends_on"]

    if title_changed:
        payload["title"] = old_title
    elif "title" in prior and prior["title"] is not None:
        payload["title"] = prior["title"]

    return payload


def pair_occurrences(
    existing_occs: list[ExistingOccurrence],
    unfolded: list[UnfoldedOccurrence],
    *,
    tz: ZoneInfo,
    fetched_at: datetime,
    zone: str,
    excluded_slots: set[tuple[date, time | None]],
    is_single_date_event: bool,
    has_series_rule: bool,
) -> tuple[list[tuple[ExistingOccurrence | None, UnfoldedOccurrence]], set[int]]:
    """Pair incoming unfolded occurrences against stored occurrences without duplicating moves."""
    paired: list[tuple[ExistingOccurrence | None, UnfoldedOccurrence]] = []
    used_ex_ids: set[int] = set()
    used_inc_indices: set[int] = set()

    by_orig_slot = {(occ.original_starts_on, occ.original_start_time): occ for occ in existing_occs}

    # Pass 1: exact match on the slot, the date the source lists the occurrence under.
    for idx, inc in enumerate(unfolded):
        ex = by_orig_slot.get(inc.slot_key)
        if ex is not None and ex.id not in used_ex_ids:
            paired.append((ex, inc))
            used_ex_ids.add(ex.id)
            used_inc_indices.add(idx)

    # Pass 2: match on current (starts_on, local start time) so moved dates stay idempotent.
    by_curr_slot: dict[tuple[date, time | None], ExistingOccurrence] = {}
    for ex in existing_occs:
        if ex.id not in used_ex_ids:
            by_curr_slot.setdefault(current_slot_key(ex, tz), ex)
    for idx, inc in enumerate(unfolded):
        if idx in used_inc_indices:
            continue
        ex = by_curr_slot.get(inc.slot_key)
        if ex is not None and ex.id not in used_ex_ids:
            paired.append((ex, inc))
            used_ex_ids.add(ex.id)
            used_inc_indices.add(idx)

    rem_inc = [(idx, inc) for idx, inc in enumerate(unfolded) if idx not in used_inc_indices]
    rem_ex = [ex for ex in existing_occs if ex.id not in used_ex_ids]

    # Pass 3a: single non-recurring event moved to a new day/time. A stored date that is past is
    # history: a coming day under the same identity is next year's event, not that one moved.
    if is_single_date_event and len(rem_inc) == 1:
        idx, inc = rem_inc[0]
        candidates = rem_ex
        if is_coming_occurrence(inc.starts_on, inc.starts_at, as_of=fetched_at, zone=zone):
            candidates = [
                ex
                for ex in rem_ex
                if is_coming_occurrence(ex.starts_on, ex.starts_at, as_of=fetched_at, zone=zone)
            ]
        if len(candidates) == 1:
            ex = candidates[0]
            paired.append((ex, inc))
            used_ex_ids.add(ex.id)
            used_inc_indices.add(idx)
            rem_inc = []
            rem_ex = []

    # Pass 3b: moved coming occurrences of a series or multi-interval event
    # (pair same-day first, then nearby day/weekday shift within 14 days).
    if rem_inc and rem_ex:
        movable_ex = sorted(
            [
                ex
                for ex in rem_ex
                if (ex.original_starts_on, ex.original_start_time) not in excluded_slots
                and current_slot_key(ex, tz) not in excluded_slots
                and ex.status in ("confirmed", "tentative")
                and is_coming_occurrence(ex.starts_on, ex.starts_at, as_of=fetched_at, zone=zone)
            ],
            key=lambda e: (e.starts_on, e.starts_at or datetime.min.replace(tzinfo=UTC), e.id),
        )
        movable_inc = sorted(
            [
                pair
                for pair in rem_inc
                if is_coming_occurrence(
                    pair[1].starts_on, pair[1].starts_at, as_of=fetched_at, zone=zone
                )
            ],
            key=lambda pair: (
                pair[1].starts_on,
                pair[1].starts_at or datetime.min.replace(tzinfo=UTC),
                pair[0],
            ),
        )

        # Same-day time change (e.g. 18:00 -> 19:00 on the same dates).
        for idx, inc in list(movable_inc):
            same_day = next(
                (
                    ex
                    for ex in movable_ex
                    if ex.id not in used_ex_ids and ex.starts_on == inc.starts_on
                ),
                None,
            )
            if same_day is not None:
                paired.append((same_day, inc))
                used_ex_ids.add(same_day.id)
                used_inc_indices.add(idx)

        # Nearby day/weekday shift (e.g. Thursday -> Friday, <= 14 days apart).
        left_ex = [ex for ex in movable_ex if ex.id not in used_ex_ids]
        left_inc = [(idx, inc) for idx, inc in movable_inc if idx not in used_inc_indices]
        ex_cursor = 0
        for idx, inc in left_inc:
            best_pos: int | None = None
            best_dist = _MAX_SERIES_SHIFT_DAYS + 1
            for pos in range(ex_cursor, len(left_ex)):
                dist = abs((inc.starts_on - left_ex[pos].starts_on).days)
                if dist <= _MAX_SERIES_SHIFT_DAYS and dist < best_dist:
                    best_dist = dist
                    best_pos = pos
                elif left_ex[pos].starts_on > inc.starts_on and dist > _MAX_SERIES_SHIFT_DAYS:
                    break
            if best_pos is not None:
                ex = left_ex[best_pos]
                paired.append((ex, inc))
                used_ex_ids.add(ex.id)
                used_inc_indices.add(idx)
                ex_cursor = best_pos + 1

    # Any remaining incoming occurrences are genuinely new — except past dates unfolded from
    # a shifted rule of an already-stored series, which must not duplicate historical rows.
    for idx, inc in enumerate(unfolded):
        if idx in used_inc_indices:
            continue
        if (
            has_series_rule
            and existing_occs
            and not is_coming_occurrence(inc.starts_on, inc.starts_at, as_of=fetched_at, zone=zone)
        ):
            continue
        paired.append((None, inc))

    return (paired, used_ex_ids)
