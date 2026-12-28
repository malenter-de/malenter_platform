"""Event, occurrence and missing-record reconciliation helpers for :mod:`termine.load`."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from event_feeds import EventRecord
from termine._pair import build_changed_from, current_slot_key, pair_occurrences
from termine._store import (
    ExistingOccurrence,
    ExistingRecord,
    LoadCounters,
    load_event_occurrences,
    monotonic_updated_at,
    touch_event_updated_at,
    upsert_source_record,
)
from termine.checks import WITHDRAW_AFTER_HOURS, UnfoldedOccurrence, is_coming_occurrence
from termine.identity import compute_public_id, extract_council_meeting
from termine.sources import CalendarSource


def _mark_or_withdraw_missing_occurrences(
    cur: psycopg.Cursor[Any],
    *,
    missing_occs: list[ExistingOccurrence],
    fetched_at: datetime,
    zone: str,
    counters: LoadCounters,
) -> tuple[bool, bool]:
    """Track per-occurrence ``missing_since`` and withdraw coming dates missing >= 6 hours.

    Returns:
        ``(saw_coming_missing, withdrew_any)``.
    """
    withdraw_delta = timedelta(hours=WITHDRAW_AFTER_HOURS)
    saw_coming_missing = False
    withdrew_any = False

    for occ in missing_occs:
        if occ.status not in ("confirmed", "tentative"):
            continue
        if not is_coming_occurrence(occ.starts_on, occ.starts_at, as_of=fetched_at, zone=zone):
            continue
        saw_coming_missing = True
        if occ.missing_since is None:
            cur.execute(
                "UPDATE termine.occurrence SET missing_since = %s WHERE id = %s",
                (fetched_at, occ.id),
            )
        elif fetched_at - occ.missing_since >= withdraw_delta:
            cur.execute(
                "UPDATE termine.occurrence SET status = 'withdrawn' WHERE id = %s",
                (occ.id,),
            )
            counters.occurrences_withdrawn += 1
            withdrew_any = True

    return (saw_coming_missing, withdrew_any)


def _follow_slot(
    cur: psycopg.Cursor[Any],
    occ: ExistingOccurrence,
    slot: tuple[date, time | None],
    held_slots: set[tuple[date, time | None]],
) -> None:
    """Store the slot the source lists ``occ`` under now, unless another row holds it.

    When a whole series shifts, its dates are listed under new slots. A row that
    kept the old one could not be found again as soon as it is moved on its own.
    """
    old = (occ.original_starts_on, occ.original_start_time)
    if slot == old or slot in held_slots:
        return
    cur.execute(
        """
        UPDATE termine.occurrence
        SET original_starts_on = %s, original_start_time = %s
        WHERE id = %s
        """,
        (*slot, occ.id),
    )
    held_slots.discard(old)
    held_slots.add(slot)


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
    lists_dropped_dates: bool,
    counters: LoadCounters,
    effective_texts: Mapping[str, str | None] = {},
) -> tuple[int | None, bool]:
    """Persist one ``event_key`` group across source_record, event, event_record and occurrence."""
    tz = ZoneInfo(zone)
    public_id = compute_public_id(source.id, event_key)
    event_row = cur.execute(
        """
        SELECT id, title, licence, council_meeting, corrected, updated_at, text, text_updated_at
        FROM termine.event
        WHERE public_id = %s
        """,
        (public_id,),
    ).fetchone()

    if event_row is None and not unfolded:
        return (None, False)

    # Blank-title records fail single-date checks and must never seed or overwrite event titles.
    valid_records = [rec for rec in records if rec.title.strip()]
    lead_rec: EventRecord | None = (
        next((r for r in valid_records if r.recurrence_id is None), valid_records[0])
        if valid_records
        else None
    )
    if event_row is None and lead_rec is None:
        return (None, False)

    lead_existing = existing_records.get(lead_rec.key) if lead_rec is not None else None
    master_prev_loc = lead_existing.location_text if lead_existing is not None else None

    rec_ids: list[int] = []
    prev_place_by_key: dict[str, tuple[bool, str | None]] = {}
    for rec in valid_records:
        prev = existing_records.get(rec.key)
        rec_id, _changed, _prev_title, prev_loc = upsert_source_record(
            cur,
            source_id=source.id,
            rec=rec,
            run_id=run_id,
            fetched_at=fetched_at,
            existing=prev,
            include_text=source.texts,
            effective_text=effective_texts.get(rec.key),
        )
        rec_ids.append(rec_id)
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
    cur_updated_at: datetime | None = None

    lead_text = (
        effective_texts.get(lead_rec.key) if (lead_rec is not None and source.texts) else None
    )

    if event_row is None:
        assert lead_rec is not None
        created = cur.execute(
            """
            INSERT INTO termine.event (
                public_id, title, summary, text, text_updated_at, category, organiser_id, place_id,
                origin, read_by_model, released_by, council_meeting,
                corrected, licence, updated_at
            ) VALUES (%s, %s, NULL, %s, %s, %s, NULL, NULL, %s, false, 'source', %s, %s, %s, %s)
            RETURNING id
            """,
            (
                public_id,
                lead_rec.title,
                lead_text,
                fetched_at if lead_text is not None else None,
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
        cur_updated_at: datetime | None = (
            event_row[5] if isinstance(event_row[5], datetime) else None
        )
        cur_text = str(event_row[6]) if event_row[6] is not None else None
        cur_text_updated_at: datetime | None = (
            event_row[7] if len(event_row) > 7 and isinstance(event_row[7], datetime) else None
        )

        if lead_rec is not None:
            new_title = cur_title if "title" in corrected else lead_rec.title
            new_licence = cur_licence if "licence" in corrected else lead_rec.licence
            new_text = cur_text if "text" in corrected else lead_text
        else:
            new_title = cur_title
            new_licence = cur_licence
            new_text = cur_text
        new_council = council_meeting if council_meeting is not None else cur_council

        meta_changed = False
        text_changed = new_text != cur_text
        if new_title != cur_title:
            event_title_changed = True
            old_event_title = cur_title
            meta_changed = True
        if new_licence != cur_licence or new_council != cur_council:
            meta_changed = True
        event_changed = meta_changed or text_changed

        if event_changed:
            if meta_changed:
                cur_updated_at = monotonic_updated_at(cur_updated_at, fetched_at)
            if text_changed:
                cur_text_updated_at = monotonic_updated_at(
                    cur_text_updated_at or cur_updated_at, fetched_at
                )
            cur.execute(
                """
                UPDATE termine.event
                SET title = %s, licence = %s, council_meeting = %s,
                    text = %s, text_updated_at = %s, updated_at = %s
                WHERE id = %s
                """,
                (
                    new_title,
                    new_licence,
                    new_council,
                    new_text,
                    cur_text_updated_at,
                    cur_updated_at,
                    event_id,
                ),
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
        len(valid_records) == 1
        and valid_records[0].rule is None
        and not valid_records[0].dates
        and valid_records[0].recurrence_id is None
        and len(unfolded) == 1
    )
    has_series_rule = any(r.rule is not None or bool(r.dates) for r in valid_records)

    paired, matched_ex_ids = pair_occurrences(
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
    held_slots = set(by_slot)
    for existing_occ, occ in paired:
        if existing_occ is not None:
            _follow_slot(cur, existing_occ, occ.slot_key, held_slots)
        if existing_occ is None:
            cur.execute(
                """
                INSERT INTO termine.occurrence (
                    event_id, original_starts_on, original_start_time,
                    starts_on, starts_at, ends_at, ends_on,
                    place_id, status, changed_at, changed_from, missing_since
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, %s, NULL, NULL, NULL)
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
            occ_mutated = True
            continue

        place_changed, old_place = prev_place_by_key.get(occ.record_key, (False, None))
        is_coming = is_coming_occurrence(occ.starts_on, occ.starts_at, as_of=fetched_at, zone=zone)
        apply_meta_change = is_coming or is_single_date_event

        changed_from = build_changed_from(
            existing_occ,
            occ,
            tz=tz,
            fetched_at=fetched_at,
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
                    changed_from = %s,
                    missing_since = NULL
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
        elif existing_occ.missing_since is not None:
            cur.execute(
                "UPDATE termine.occurrence SET missing_since = NULL WHERE id = %s",
                (existing_occ.id,),
            )

    # A row that stands for a listed date is never the excluded one, even on the same day.
    unlisted = [occ for occ in existing_occs if occ.id not in matched_ex_ids]
    unlisted_by_slot = {(o.original_starts_on, o.original_start_time): o for o in unlisted}
    unlisted_by_curr_slot = {current_slot_key(o, tz): o for o in unlisted}
    excluded_occ_ids: set[int] = set()
    for slot in sorted(excluded_slots, key=lambda s: (s[0], s[1] or time.min, s[1] is None)):
        ex_occ = unlisted_by_slot.get(slot) or unlisted_by_curr_slot.get(slot)
        if ex_occ is None and slot[1] is None:
            ex_occ = next((o for o in unlisted if o.starts_on == slot[0]), None)
        if ex_occ is None or ex_occ.id in excluded_occ_ids:
            continue
        excluded_occ_ids.add(ex_occ.id)
        _follow_slot(cur, ex_occ, slot, held_slots)
        if ex_occ.status == "cancelled":
            continue
        if is_coming_occurrence(ex_occ.starts_on, ex_occ.starts_at, as_of=fetched_at, zone=zone):
            cur.execute(
                "UPDATE termine.occurrence SET status = 'cancelled', missing_since = NULL WHERE id = %s",
                (ex_occ.id,),
            )
            counters.occurrences_updated += 1
            occ_mutated = True

    # Two-reading / 6-hour withdrawal tracked per occurrence for any uncovered coming dates
    # (shortened rule, dropped rule, or vanished sibling record of a multi-interval event).
    # A date that is listed but failed a check is reported and stays as it was.
    saw_uncovered_coming = False
    if complete and event_row is not None and not lists_dropped_dates:
        uncovered = [
            ex
            for ex in unlisted
            if ex.id not in excluded_occ_ids
            and (ex.original_starts_on, ex.original_start_time) not in excluded_slots
        ]
        saw_uncovered_coming, withdrew_any = _mark_or_withdraw_missing_occurrences(
            cur,
            missing_occs=uncovered,
            fetched_at=fetched_at,
            zone=zone,
            counters=counters,
        )
        if withdrew_any:
            occ_mutated = True

    if event_row is not None and (event_changed or occ_mutated):
        if not event_changed:
            touch_event_updated_at(cur, event_id, fetched_at, existing=cur_updated_at)
        counters.events_updated += 1

    return (event_id, saw_uncovered_coming)


def handle_missing_records(
    cur: psycopg.Cursor[Any],
    *,
    existing_records: Mapping[str, ExistingRecord],
    present_keys: set[str],
    reconciled_events: Mapping[int, bool],
    fetched_at: datetime,
    zone: str,
    counters: LoadCounters,
) -> None:
    """Mark absent ``source_record`` rows and withdraw occurrences of wholly missing events."""
    missing_event_has_coming: dict[int, bool] = {}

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

        if event_id in reconciled_events:
            has_coming_missing = reconciled_events[event_id]
        else:
            if event_id not in missing_event_has_coming:
                event_occs = load_event_occurrences(cur, event_id)
                saw_missing, withdrew_any = _mark_or_withdraw_missing_occurrences(
                    cur,
                    missing_occs=event_occs,
                    fetched_at=fetched_at,
                    zone=zone,
                    counters=counters,
                )
                missing_event_has_coming[event_id] = saw_missing
                if withdrew_any:
                    touch_event_updated_at(cur, event_id, fetched_at)
                    counters.events_updated += 1
            has_coming_missing = missing_event_has_coming[event_id]

        if has_coming_missing and rec.missing_since is None:
            cur.execute(
                "UPDATE termine.source_record SET missing_since = %s WHERE id = %s",
                (fetched_at, rec.id),
            )
