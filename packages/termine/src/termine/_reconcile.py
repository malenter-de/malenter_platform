"""Event, occurrence and missing-record reconciliation helpers for :mod:`termine.load`."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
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
    upsert_source_record,
)
from termine.checks import WITHDRAW_AFTER_HOURS, UnfoldedOccurrence, is_coming_occurrence
from termine.identity import compute_public_id, extract_council_meeting
from termine.sources import CalendarSource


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

    rec_ids: list[int] = []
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
        prev_place_by_key[rec.key] = (prev is not None and prev_loc != rec.location_text, prev_loc)

    lead_rec = next((r for r in records if r.recurrence_id is None), records[0])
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

    occ_mutated = False
    present_slots: set[tuple[date, time | None]] = set()
    for occ in unfolded:
        existing_occ = by_slot.get(occ.slot_key)
        if existing_occ is None and is_single_date_event:
            existing_occ = existing_occs[0]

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
