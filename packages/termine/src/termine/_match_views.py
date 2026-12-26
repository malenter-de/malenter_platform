"""Read-only publishing queries over matched calendar events and occurrence places."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from termine._match_store import (
    load_db_state,
    load_place_lookup,
    occurrence_location_texts,
    resolve_occurrence_place,
)
from termine.sources import CalendarSource


@dataclass(frozen=True, slots=True)
class JoinedEventRef:
    """One joined event returned for a shown event (for ``te-publish``)."""

    event_id: int
    public_id: uuid.UUID
    source_id: str
    address: str | None


@dataclass(frozen=True, slots=True)
class OccurrencePlace:
    """Resolved venue or printed fallback for one occurrence, for ``te-publish``."""

    occurrence_id: int
    event_id: int
    place_id: int | None
    printed_text: str | None
    not_found: bool


def get_joined_events(
    conn: psycopg.Connection[Any],
    *,
    sources: Mapping[str, CalendarSource] | None = None,
) -> dict[uuid.UUID, tuple[JoinedEventRef, ...]]:
    """Return every shown event's ``public_id`` mapped to its joined events, for ``te-publish``."""
    with conn.cursor() as cur:
        shown_rows = cur.execute(
            """
            SELECT id, public_id
            FROM termine.event
            WHERE joined_into IS NULL
            ORDER BY public_id ASC
            """
        ).fetchall()
        shown_by_id: dict[int, uuid.UUID] = {
            int(r[0]): (r[1] if isinstance(r[1], uuid.UUID) else uuid.UUID(str(r[1])))
            for r in shown_rows
        }
        grouped: dict[uuid.UUID, list[JoinedEventRef]] = {pub: [] for pub in shown_by_id.values()}

        joined_rows = cur.execute(
            """
            SELECT e.id, e.public_id, e.joined_into, sr.source_id, sr.url, er.leads
            FROM termine.event e
            JOIN termine.event_record er ON er.event_id = e.id
            JOIN termine.source_record sr ON sr.id = er.record_id
            WHERE e.joined_into IS NOT NULL
            ORDER BY e.id ASC, er.leads DESC, sr.id ASC
            """
        ).fetchall()

        seen_joined: set[int] = set()
        for r in joined_rows:
            ev_id = int(r[0])
            if ev_id in seen_joined:
                continue
            seen_joined.add(ev_id)
            pub_id = r[1] if isinstance(r[1], uuid.UUID) else uuid.UUID(str(r[1]))
            leader_pub = shown_by_id.get(int(r[2]))
            if leader_pub is None:
                continue
            src_id = str(r[3])
            url = str(r[4]) if r[4] is not None else None
            if url is None and sources is not None and src_id in sources:
                url = sources[src_id].homepage
            grouped[leader_pub].append(
                JoinedEventRef(
                    event_id=ev_id,
                    public_id=pub_id,
                    source_id=src_id,
                    address=url,
                )
            )

    return {
        pub: tuple(sorted(items, key=lambda ref: (ref.source_id, str(ref.public_id))))
        for pub, items in grouped.items()
    }


def get_occurrence_places(
    conn: psycopg.Connection[Any],
    *,
    zone: str = "Europe/Berlin",
) -> dict[int, OccurrencePlace]:
    """Return resolved venue or printed fallback for every occurrence, for ``te-publish``.

    Distinguishes an occurrence inheriting its event's venue from a single
    occurrence whose printed place is not found in ``termine.place`` (which
    keeps ``place_id=None``, its ``printed_text``, and ``not_found=True``).
    """
    tz = ZoneInfo(zone)
    with conn.cursor() as cur:
        place_lookup = load_place_lookup(cur)
        db_events, records_by_event, occs_by_event = load_db_state(cur)

    result: dict[int, OccurrencePlace] = {}
    for ev in db_events:
        recs = records_by_event.get(ev.id, [])
        occs = occs_by_event.get(ev.id, [])
        loc_map = occurrence_location_texts(recs, occs, tz=tz)
        leading_rec = next((r for r in recs if r.leads), recs[0]) if recs else None
        leading_text = leading_rec.location_text if leading_rec is not None else None
        place_corrected = "place_id" in ev.corrected

        for occ in occs:
            printed = loc_map.get(occ.id)
            pid, not_found = resolve_occurrence_place(
                printed_text=printed,
                event_place_id=ev.place_id,
                event_printed_text=leading_text,
                event_place_corrected=place_corrected,
                place_lookup=place_lookup,
            )
            result[occ.id] = OccurrencePlace(
                occurrence_id=occ.id,
                event_id=ev.id,
                place_id=pid,
                printed_text=printed,
                not_found=not_found,
            )
    return result
