"""Low-level SQL queries and row upserts for :mod:`termine.load`."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from event_feeds import EventRecord
from termine.checks import is_coming_occurrence
from termine.identity import build_starts_payload, compute_content_sha256


@dataclass(slots=True)
class ExistingRecord:
    """In-memory snapshot of an existing ``termine.source_record`` row."""

    id: int
    key: str
    title: str
    location_text: str | None
    content_sha256: str
    last_seen_run_id: int
    last_seen_fetched_at: datetime | None
    missing_since: datetime | None


@dataclass(slots=True)
class ExistingOccurrence:
    """In-memory snapshot of an existing ``termine.occurrence`` row."""

    id: int
    event_id: int
    original_starts_on: date
    original_start_time: time | None
    starts_on: date
    starts_at: datetime | None
    ends_at: datetime | None
    ends_on: date | None
    status: str
    changed_at: datetime | None
    changed_from: dict[str, Any] | None


@dataclass(slots=True)
class LoadCounters:
    """Mutable counters accumulated during one transactional reading load."""

    events_created: int = 0
    events_updated: int = 0
    occurrences_created: int = 0
    occurrences_updated: int = 0
    occurrences_withdrawn: int = 0


def insert_run(
    cur: psycopg.Cursor[Any],
    *,
    source_id: str,
    fetched_at: datetime,
    state: str,
    http_status: int | None,
    records: int,
    ahead: int,
    held: bool,
    held_reason: str | None,
    raw_sha256: str | None,
) -> int:
    """Insert one row into ``termine.run`` and return its generated ``id``."""
    row = cur.execute(
        """
        INSERT INTO termine.run (
            source_id, fetched_at, state, http_status, records,
            ahead, held, held_reason, raw_sha256
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            source_id,
            fetched_at,
            state,
            http_status,
            records,
            ahead,
            held,
            held_reason,
            raw_sha256,
        ),
    ).fetchone()
    if row is None:
        msg = "INSERT INTO termine.run did not return an id"
        raise RuntimeError(msg)
    return int(row[0])


def load_existing_records(cur: psycopg.Cursor[Any], source_id: str) -> dict[str, ExistingRecord]:
    """Fetch all existing ``termine.source_record`` rows for ``source_id`` keyed by ``key``."""
    rows = cur.execute(
        """
        SELECT
            sr.id,
            sr.key,
            sr.title,
            sr.location_text,
            sr.content_sha256,
            sr.last_seen_run_id,
            r.fetched_at,
            sr.missing_since
        FROM termine.source_record sr
        LEFT JOIN termine.run r ON r.id = sr.last_seen_run_id
        WHERE sr.source_id = %s
        """,
        (source_id,),
    ).fetchall()
    return {
        str(row[1]): ExistingRecord(
            id=int(row[0]),
            key=str(row[1]),
            title=str(row[2]),
            location_text=str(row[3]) if row[3] is not None else None,
            content_sha256=str(row[4]),
            last_seen_run_id=int(row[5]),
            last_seen_fetched_at=row[6],
            missing_since=row[7],
        )
        for row in rows
    }


def count_missing_coming(
    cur: psycopg.Cursor[Any],
    *,
    source_id: str,
    as_of: datetime,
    zone: str,
    present_slots_by_public_id: Mapping[uuid.UUID, set[tuple[date, time | None]]],
    present_single_public_ids: set[uuid.UUID],
) -> tuple[int, int]:
    """Return ``(missing_coming, previous_coming)`` for active coming dates of ``source_id``."""
    rows = cur.execute(
        """
        SELECT DISTINCT
            o.id,
            e.public_id,
            o.original_starts_on,
            o.original_start_time,
            o.starts_on,
            o.starts_at
        FROM termine.occurrence o
        JOIN termine.event e ON e.id = o.event_id
        JOIN termine.event_record er ON er.event_id = e.id
        JOIN termine.source_record sr ON sr.id = er.record_id
        WHERE sr.source_id = %s
          AND o.status IN ('confirmed', 'tentative')
        """,
        (source_id,),
    ).fetchall()
    previous_coming = 0
    missing_coming = 0
    for row in rows:
        public_id = row[1] if isinstance(row[1], uuid.UUID) else uuid.UUID(str(row[1]))
        orig_on: date = row[2]
        orig_time: time | None = row[3]
        starts_on: date = row[4]
        starts_at: datetime | None = row[5]
        if not is_coming_occurrence(starts_on, starts_at, as_of=as_of, zone=zone):
            continue
        previous_coming += 1
        if (orig_on, orig_time) in present_slots_by_public_id.get(public_id, ()):
            continue
        if public_id in present_single_public_ids:
            continue
        missing_coming += 1
    return (missing_coming, previous_coming)


def upsert_source_record(
    cur: psycopg.Cursor[Any],
    *,
    source_id: str,
    rec: EventRecord,
    run_id: int,
    fetched_at: datetime,
    existing: ExistingRecord | None,
) -> tuple[int, bool, str | None, str | None]:
    """Insert or update ``termine.source_record``; leaves identical re-loads untouched."""
    content_hash = compute_content_sha256(rec)
    starts_payload = build_starts_payload(rec)
    cats = list(rec.categories_text) if rec.categories_text else None

    if existing is None:
        row = cur.execute(
            """
            INSERT INTO termine.source_record (
                source_id, key, title, location_text, url, starts,
                categories_text, status, licence, content_sha256,
                first_seen_run_id, last_seen_run_id, missing_since
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL)
            RETURNING id
            """,
            (
                source_id,
                rec.key,
                rec.title,
                rec.location_text,
                rec.url,
                Jsonb(starts_payload),
                cats,
                rec.status,
                rec.licence,
                content_hash,
                run_id,
                run_id,
            ),
        ).fetchone()
        if row is None:
            msg = "INSERT INTO termine.source_record did not return an id"
            raise RuntimeError(msg)
        return (int(row[0]), True, None, None)

    content_changed = existing.content_sha256 != content_hash
    was_missing = existing.missing_since is not None
    is_newer_run = (
        existing.last_seen_fetched_at is None or fetched_at > existing.last_seen_fetched_at
    )

    if content_changed:
        cur.execute(
            """
            UPDATE termine.source_record
            SET title = %s,
                location_text = %s,
                url = %s,
                starts = %s,
                categories_text = %s,
                status = %s,
                licence = %s,
                content_sha256 = %s,
                last_seen_run_id = %s,
                missing_since = NULL
            WHERE id = %s
            """,
            (
                rec.title,
                rec.location_text,
                rec.url,
                Jsonb(starts_payload),
                cats,
                rec.status,
                rec.licence,
                content_hash,
                run_id,
                existing.id,
            ),
        )
    elif was_missing or is_newer_run:
        cur.execute(
            """
            UPDATE termine.source_record
            SET last_seen_run_id = %s,
                missing_since = NULL
            WHERE id = %s
            """,
            (run_id, existing.id),
        )
    return (existing.id, content_changed, existing.title, existing.location_text)


def load_event_occurrences(cur: psycopg.Cursor[Any], event_id: int) -> list[ExistingOccurrence]:
    """Fetch every ``termine.occurrence`` row belonging to ``event_id``."""
    rows = cur.execute(
        """
        SELECT
            id, event_id, original_starts_on, original_start_time,
            starts_on, starts_at, ends_at, ends_on,
            status, changed_at, changed_from
        FROM termine.occurrence
        WHERE event_id = %s
        ORDER BY id ASC
        """,
        (event_id,),
    ).fetchall()
    return [
        ExistingOccurrence(
            id=int(row[0]),
            event_id=int(row[1]),
            original_starts_on=row[2],
            original_start_time=row[3],
            starts_on=row[4],
            starts_at=row[5],
            ends_at=row[6],
            ends_on=row[7],
            status=str(row[8]),
            changed_at=row[9],
            changed_from=row[10],
        )
        for row in rows
    ]
