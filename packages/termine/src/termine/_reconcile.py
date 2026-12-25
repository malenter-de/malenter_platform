"""Event, occurrence and missing-record reconciliation helpers for :mod:`termine.load`."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from event_feeds import EventRecord
from termine._store import (
    ExistingOccurrence,
    ExistingRecord,
    LoadCounters,
    load_event_occurrences,
    update_record_missing_slots,
    upsert_source_record,
)
from termine.checks import WITHDRAW_AFTER_HOURS, UnfoldedOccurrence, is_coming_occurrence
from termine.identity import build_starts_payload, compute_public_id, extract_council_meeting
from termine.sources import CalendarSource

_MAX_SERIES_SHIFT_DAYS = 14


def _slot_token(orig_date: date, orig_time: time | None) -> str:
    if orig_time is None:
        return orig_date.isoformat()
    return f"{orig_date.isoformat()}T{orig_time.isoformat()}"


def _current_slot_key(occ: ExistingOccurrence, tz: ZoneInfo) -> tuple[date, time | None]:
    if occ.starts_at is None:
        return (occ.starts_on, None)
    local = occ.starts_at.astimezone(tz)
    return (occ.starts_on, local.time().replace(tzinfo=None))


def build_changed_from(
    existing: ExistingOccurrence,
    incoming: UnfoldedOccurrence,
    *,
    tz: ZoneInfo,
    old_place: str | None,
    place_changed: bool,
    old_title: str | None,
    title_changed: bool,
) -> dict[str, Any] | None:
    """Build the ``changed_from`` JSONB payload when time, place or title changed."""
    day_changed = existing.starts_on != incoming.starts_on
    time_changed = existing.starts_at != incoming.starts_at
    ends_at_changed = existing.ends_at != incoming.ends_at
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

    payload: dict[str, Any] = {
        "starts_on": existing.starts_on.isoformat() if day_changed else None,
        "starts_at": (
            existing.starts_at.astimezone(tz).isoformat()
            if (time_changed and existing.starts_at is not None)
            else None
        ),
        "place": old_place if place_changed else None,
    }
    if ends_at_changed:
        payload["ends_at"] = (
            existing.ends_at.astimezone(tz).isoformat() if existing.ends_at is not None else None
        )
    if ends_on_changed:
        payload["ends_on"] = existing.ends_on.isoformat() if existing.ends_on is not None else None
    if title_changed:
        payload["title"] = old_title
    return payload


def _pair_occurrences(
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
    """Pair incoming unfolded occurrences against stored occurrences without duplicating series moves."""
    paired: list[tuple[ExistingOccurrence | None, UnfoldedOccurrence]] = []
    used_ex_ids: set[int] = set()
    used_inc_indices: set[int] = set()

    by_orig_slot = {(occ.original_starts_on, occ.original_start_time): occ for occ in existing_occs}

    # Pass 1: exact match on immutable (original_starts_on, original_start_time).
    for idx, inc in enumerate(unfolded):
        ex = by_orig_slot.get(inc.slot_key)
        if ex is not None and ex.id not in used_ex_ids:
            paired.append((ex, inc))
            used_ex_ids.add(ex.id)
            used_inc_indices.add(idx)

    # Pass 2: match on current (starts_on, local start time) so moved series stay idempotent.
    by_curr_slot: dict[tuple[date, time | None], ExistingOccurrence] = {}
    for ex in existing_occs:
        if ex.id not in used_ex_ids:
            by_curr_slot.setdefault(_current_slot_key(ex, tz), ex)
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

    # Pass 3a: single non-recurring event moved to a new day/time.
    if is_single_date_event and len(rem_inc) == 1 and len(rem_ex) == 1:
        idx, inc = rem_inc[0]
        ex = rem_ex[0]
        paired.append((ex, inc))
        used_ex_ids.add(ex.id)
        used_inc_indices.add(idx)
        rem_inc = []
        rem_ex = []

    # Pass 3b: series rule time or weekday shift (pair same-day first, then within 14 days).
    if has_series_rule and rem_inc and rem_ex:
        movable_ex = sorted(
            [
                ex
                for ex in rem_ex
                if (ex.original_starts_on, ex.original_start_time) not in excluded_slots
                and ex.status in ("confirmed", "tentative")
                and is_coming_occurrence(ex.starts_on, ex.starts_at, as_of=fetched_at, zone=zone)
            ],
            key=lambda e: (e.starts_on, e.starts_at or datetime.min.replace(tzinfo=UTC), e.id),
        )
        movable_inc = sorted(
            rem_inc,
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

    # Any remaining incoming occurrences are genuinely new.
    for idx, inc in enumerate(unfolded):
        if idx not in used_inc_indices:
            paired.append((None, inc))

    return (paired, used_ex_ids)


def reconcile_event_group(
    cur: psycopg.Cursor[Any],
    *,
    source: CalendarSource,
    event_key: str,
    records: list[EventRecord],
    unfolded: list[UnfoldedOccurrence],
    excluded_slots: set[tuple[date, time | None]],
    existing_records: Mapping[str, ExistingRecord],
    run_id: int,
    fetched_at: datetime,
    zone: str,
    complete: bool,
    counters: LoadCounters,
) -> tuple[int | None, set[tuple[date, time | None]]]:
    """Persist one ``event_key`` group across source_record, event, event_record and occurrence."""
    tz = ZoneInfo(zone)
    public_id = compute_public_id(source.id, event_key)
    event_row = cur.execute(
        """
        SELECT id, title, licence, council_meeting, corrected
        FROM termine.event
        WHERE public_id = %s
        """,
        (public_id,),
    ).fetchone()

    if event_row is None and not unfolded:
        return (None, set())

    lead_rec = next((r for r in records if r.recurrence_id is None), records[0])
    lead_existing = existing_records.get(lead_rec.key)
    master_prev_loc = lead_existing.location_text if lead_existing is not None else None

    rec_ids: list[int] = []
    rec_id_by_key: dict[str, int] = {}
    prev_place_by_key: dict[str, tuple[bool, str | None]] = {}
    for rec in records:
        prev = existing_records.get(rec.key)
        rec_id, _changed, _prev_title, prev_loc = upsert_source_record(
            cur,
            source_id=source.id,
            rec=rec,
            run_id=run_id,
            fetched_at=fetched_at,
            existing=prev,
        )
        rec_ids.append(rec_id)
        rec_id_by_key[rec.key] = rec_id
        if prev is not None:
            prev_place_by_key[rec.key] = (prev_loc != rec.location_text, prev_loc)
        elif rec.recurrence_id is not None and lead_existing is not None:
            # New RECURRENCE-ID override inherits the master record's previous place for comparison.
            prev_place_by_key[rec.key] = (master_prev_loc != rec.location_text, master_prev_loc)
        else:
            prev_place_by_key[rec.key] = (False, None)

    council_meeting = extract_council_meeting(event_key)
    origin = "page" if source.format == "page" else "feed"

    event_changed = False
    event_title_changed = False
    old_event_title: str | None = None

    if event_row is None:
        created = cur.execute(
            """
            INSERT INTO termine.event (
                public_id, title, summary, category, organiser_id, place_id,
                origin, read_by_model, released_by, council_meeting,
                corrected, licence, updated_at
            ) VALUES (%s, %s, NULL, %s, NULL, NULL, %s, false, 'source', %s, %s, %s, %s)
            RETURNING id
            """,
            (
                public_id,
                lead_rec.title,
                source.default_category,
                origin,
                council_meeting,
                [],
                lead_rec.licence,
                fetched_at,
            ),
        ).fetchone()
        if created is None:
            msg = "INSERT INTO termine.event did not return an id"
            raise RuntimeError(msg)
        event_id = int(created[0])
        counters.events_created += 1
    else:
        event_id = int(event_row[0])
        cur_title = str(event_row[1])
        cur_licence = str(event_row[2]) if event_row[2] is not None else None
        cur_council = str(event_row[3]) if event_row[3] is not None else None
        corrected = set(event_row[4] or ())

        new_title = cur_title if "title" in corrected else lead_rec.title
        new_licence = cur_licence if "licence" in corrected else lead_rec.licence
        new_council = council_meeting if council_meeting is not None else cur_council

        if new_title != cur_title:
            event_title_changed = True
            old_event_title = cur_title
            event_changed = True
        if new_licence != cur_licence or new_council != cur_council:
            event_changed = True

        if event_changed:
            cur.execute(
                """
                UPDATE termine.event
                SET title = %s, licence = %s, council_meeting = %s, updated_at = %s
                WHERE id = %s
                """,
                (new_title, new_licence, new_council, fetched_at, event_id),
            )

    has_leader = (
        cur.execute(
            "SELECT 1 FROM termine.event_record WHERE event_id = %s AND leads = true LIMIT 1",
            (event_id,),
        ).fetchone()
        is not None
    )
    for idx, rec_id in enumerate(rec_ids):
        linked = cur.execute(
            "SELECT 1 FROM termine.event_record WHERE record_id = %s",
            (rec_id,),
        ).fetchone()
        if linked is None:
            is_leader = (not has_leader) and idx == 0
            cur.execute(
                """
                INSERT INTO termine.event_record (event_id, record_id, leads, matched_by)
                VALUES (%s, %s, %s, 'founder')
                """,
                (event_id, rec_id, is_leader),
            )
            if is_leader:
                has_leader = True

    existing_occs = load_event_occurrences(cur, event_id)
    by_slot = {(occ.original_starts_on, occ.original_start_time): occ for occ in existing_occs}
    is_single_date_event = (
        len(records) == 1
        and records[0].rule is None
        and not records[0].dates
        and records[0].recurrence_id is None
        and len(unfolded) == 1
        and len(existing_occs) == 1
    )
    has_series_rule = any(r.rule is not None or bool(r.dates) for r in records)

    paired, matched_ex_ids = _pair_occurrences(
        existing_occs,
        unfolded,
        tz=tz,
        fetched_at=fetched_at,
        zone=zone,
        excluded_slots=excluded_slots,
        is_single_date_event=is_single_date_event,
        has_series_rule=has_series_rule,
    )

    occ_mutated = False
    present_slots: set[tuple[date, time | None]] = set()
    for existing_occ, occ in paired:
        if existing_occ is None:
            cur.execute(
                """
                INSERT INTO termine.occurrence (
                    event_id, original_starts_on, original_start_time,
                    starts_on, starts_at, ends_at, ends_on,
                    place_id, status, changed_at, changed_from
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, %s, NULL, NULL)
                """,
                (
                    event_id,
                    occ.original_starts_on,
                    occ.original_start_time,
                    occ.starts_on,
                    occ.starts_at,
                    occ.ends_at,
                    occ.ends_on,
                    occ.status,
                ),
            )
            counters.occurrences_created += 1
            present_slots.add(occ.slot_key)
            occ_mutated = True
            continue

        present_slots.add((existing_occ.original_starts_on, existing_occ.original_start_time))
        place_changed, old_place = prev_place_by_key.get(occ.record_key, (False, None))
        is_coming = is_coming_occurrence(occ.starts_on, occ.starts_at, as_of=fetched_at, zone=zone)
        apply_meta_change = is_coming or is_single_date_event

        changed_from = build_changed_from(
            existing_occ,
            occ,
            tz=tz,
            old_place=old_place,
            place_changed=place_changed and apply_meta_change,
            old_title=old_event_title,
            title_changed=event_title_changed and apply_meta_change,
        )
        status_changed = existing_occ.status != occ.status

        if changed_from is not None or status_changed:
            new_changed_at = fetched_at if changed_from is not None else existing_occ.changed_at
            new_changed_from = (
                Jsonb(changed_from)
                if changed_from is not None
                else (
                    Jsonb(existing_occ.changed_from)
                    if existing_occ.changed_from is not None
                    else None
                )
            )
            cur.execute(
                """
                UPDATE termine.occurrence
                SET starts_on = %s,
                    starts_at = %s,
                    ends_at = %s,
                    ends_on = %s,
                    status = %s,
                    changed_at = %s,
                    changed_from = %s
                WHERE id = %s
                """,
                (
                    occ.starts_on,
                    occ.starts_at,
                    occ.ends_at,
                    occ.ends_on,
                    occ.status,
                    new_changed_at,
                    new_changed_from,
                    existing_occ.id,
                ),
            )
            counters.occurrences_updated += 1
            occ_mutated = True

    for slot in excluded_slots:
        ex_occ = by_slot.get(slot)
        if ex_occ is None or ex_occ.status == "cancelled":
            continue
        if is_coming_occurrence(ex_occ.starts_on, ex_occ.starts_at, as_of=fetched_at, zone=zone):
            cur.execute(
                "UPDATE termine.occurrence SET status = 'cancelled' WHERE id = %s",
                (ex_occ.id,),
            )
            counters.occurrences_updated += 1
            occ_mutated = True

    # Two-reading / 6-hour withdrawal for coming dates dropped when a series rule shrinks.
    if complete and event_row is not None and has_series_rule:
        withdraw_delta = timedelta(hours=WITHDRAW_AFTER_HOURS)
        raw_prev_missing = lead_existing.starts.get("_missing_slots") if lead_existing else None
        prev_missing_slots: dict[str, str] = (
            {str(k): str(v) for k, v in raw_prev_missing.items()}
            if isinstance(raw_prev_missing, Mapping)
            else {}
        )
        next_missing_slots: dict[str, str] = {}

        for ex in existing_occs:
            slot = (ex.original_starts_on, ex.original_start_time)
            if ex.id in matched_ex_ids or slot in excluded_slots:
                continue
            if ex.status not in ("confirmed", "tentative"):
                continue
            if not is_coming_occurrence(ex.starts_on, ex.starts_at, as_of=fetched_at, zone=zone):
                continue

            token = _slot_token(ex.original_starts_on, ex.original_start_time)
            first_missing_iso = prev_missing_slots.get(token)
            if first_missing_iso is None:
                next_missing_slots[token] = fetched_at.isoformat()
            elif fetched_at - datetime.fromisoformat(first_missing_iso) >= withdraw_delta:
                cur.execute(
                    "UPDATE termine.occurrence SET status = 'withdrawn' WHERE id = %s",
                    (ex.id,),
                )
                counters.occurrences_withdrawn += 1
                occ_mutated = True
            else:
                next_missing_slots[token] = first_missing_iso

        if next_missing_slots != prev_missing_slots:
            update_record_missing_slots(
                cur,
                record_id=rec_id_by_key[lead_rec.key],
                base_starts=build_starts_payload(lead_rec),
                missing_slots=next_missing_slots,
            )

    if event_row is not None and (event_changed or occ_mutated):
        if not event_changed:
            cur.execute(
                "UPDATE termine.event SET updated_at = %s WHERE id = %s",
                (fetched_at, event_id),
            )
        counters.events_updated += 1

    return (event_id, present_slots)


def handle_missing_records(
    cur: psycopg.Cursor[Any],
    *,
    existing_records: Mapping[str, ExistingRecord],
    present_keys: set[str],
    present_slots_by_event: Mapping[int, set[tuple[date, time | None]]],
    fetched_at: datetime,
    zone: str,
    counters: LoadCounters,
) -> None:
    """Apply the two-reading / 6-hour withdrawal rule to records absent from a complete reading."""
    withdraw_delta = timedelta(hours=WITHDRAW_AFTER_HOURS)

    for key, rec in sorted(existing_records.items()):
        if key in present_keys:
            continue
        link = cur.execute(
            "SELECT event_id FROM termine.event_record WHERE record_id = %s",
            (rec.id,),
        ).fetchone()
        if link is None:
            continue
        event_id = int(link[0])
        covered_slots = present_slots_by_event.get(event_id, set())

        event_occs = load_event_occurrences(cur, event_id)
        coming_active = [
            occ
            for occ in event_occs
            if (occ.original_starts_on, occ.original_start_time) not in covered_slots
            and occ.status in ("confirmed", "tentative")
            and is_coming_occurrence(occ.starts_on, occ.starts_at, as_of=fetched_at, zone=zone)
        ]
        if not coming_active:
            continue

        if rec.missing_since is None:
            cur.execute(
                "UPDATE termine.source_record SET missing_since = %s WHERE id = %s",
                (fetched_at, rec.id),
            )
            continue

        if fetched_at - rec.missing_since >= withdraw_delta:
            for occ in coming_active:
                cur.execute(
                    "UPDATE termine.occurrence SET status = 'withdrawn' WHERE id = %s",
                    (occ.id,),
                )
                counters.occurrences_withdrawn += 1
            cur.execute(
                "UPDATE termine.event SET updated_at = %s WHERE id = %s",
                (fetched_at, event_id),
            )
            counters.events_updated += 1
