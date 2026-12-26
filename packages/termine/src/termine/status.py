"""Query and format the current ingestion and matching status of declared calendar sources."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from termine._match_store import (
    load_db_state,
    load_place_lookup,
    occurrence_location_texts,
    resolve_occurrence_place,
)
from termine.normalize import normalize_place
from termine.sources import CalendarSource
from termine.unfold import is_coming_occurrence

STALE_AFTER_HOURS = 48


@dataclass(frozen=True, slots=True)
class SourceStatus:
    """Observed database state for one declared calendar source."""

    source_id: str
    name: str
    format: str
    lane: str
    last_run_at: datetime | None
    last_state: str | None
    last_held: bool | None
    last_held_reason: str | None
    last_good_at: datetime | None
    stale: bool
    records: int
    ahead: int
    withdrawn: int
    cancelled: int
    shown_events: int = 0
    joined_events: int = 0
    places_not_found: int = 0


@dataclass(frozen=True, slots=True)
class CalendarStatusSummary:
    """Overall shown/joined event counts and unmatched-place count across the calendar."""

    shown_events: int
    joined_events: int
    places_not_found: int


def _collect_unmatched_places(
    cur: psycopg.Cursor[Any],
    *,
    ref_time: datetime,
    zone: str,
) -> tuple[dict[str, set[str]], set[str]]:
    """Collect unmatched normalised place spellings per source and calendar-wide in one pass."""
    tz = ZoneInfo(zone)
    place_lookup = load_place_lookup(cur)
    db_events, records_by_event, occs_by_event = load_db_state(cur)

    per_source: dict[str, set[str]] = defaultdict(set)
    all_missing: set[str] = set()
    for ev in db_events:
        if ev.joined_into is not None:
            continue
        recs = records_by_event.get(ev.id, [])
        if not recs:
            continue
        leading_rec = next((r for r in recs if r.leads), recs[0])
        occs = occs_by_event.get(ev.id, [])
        loc_map = occurrence_location_texts(recs, occs, tz=tz)
        place_corrected = "place_id" in ev.corrected
        for occ in occs:
            if occ.status == "withdrawn":
                continue
            if not is_coming_occurrence(occ.starts_on, occ.starts_at, as_of=ref_time, zone=zone):
                continue
            printed = loc_map.get(occ.id)
            norm = normalize_place(printed or "")
            if not norm:
                continue
            _, is_missing = resolve_occurrence_place(
                printed_text=printed,
                event_place_id=ev.place_id,
                event_printed_text=leading_rec.location_text,
                event_place_corrected=place_corrected,
                place_lookup=place_lookup,
            )
            if is_missing:
                per_source[leading_rec.source_id].add(norm)
                all_missing.add(norm)
    return (per_source, all_missing)


def get_calendar_summary(
    conn: psycopg.Connection[Any],
    *,
    as_of: datetime | None = None,
    zone: str = "Europe/Berlin",
) -> CalendarStatusSummary:
    """Return total shown events, joined events and distinct places not found."""
    ref_time = as_of if as_of is not None else datetime.now(UTC)
    with conn.cursor() as cur:
        shown_row = cur.execute(
            "SELECT count(*) FROM termine.event WHERE joined_into IS NULL"
        ).fetchone()
        joined_row = cur.execute(
            "SELECT count(*) FROM termine.event WHERE joined_into IS NOT NULL"
        ).fetchone()
        _, all_missing = _collect_unmatched_places(cur, ref_time=ref_time, zone=zone)
    return CalendarStatusSummary(
        shown_events=int(shown_row[0]) if shown_row is not None else 0,
        joined_events=int(joined_row[0]) if joined_row is not None else 0,
        places_not_found=len(all_missing),
    )


def get_sources_status(
    conn: psycopg.Connection[Any],
    sources: Mapping[str, CalendarSource],
    *,
    as_of: datetime | None = None,
    zone: str = "Europe/Berlin",
) -> tuple[SourceStatus, ...]:
    """Read the latest run, last good run, coming-date and match counts for each source."""
    ref_time = as_of if as_of is not None else datetime.now(UTC)
    stale_limit = timedelta(hours=STALE_AFTER_HOURS)
    results: list[SourceStatus] = []

    with conn.cursor() as cur:
        unmatched_by_source, _ = _collect_unmatched_places(cur, ref_time=ref_time, zone=zone)
        for source_id in sorted(sources):
            src = sources[source_id]
            last_run = cur.execute(
                """
                SELECT fetched_at, state, held, held_reason
                FROM termine.run
                WHERE source_id = %s
                ORDER BY fetched_at DESC, id DESC
                LIMIT 1
                """,
                (source_id,),
            ).fetchone()

            last_good = cur.execute(
                """
                SELECT fetched_at
                FROM termine.run
                WHERE source_id = %s AND state = 'ok' AND held = false
                ORDER BY fetched_at DESC, id DESC
                LIMIT 1
                """,
                (source_id,),
            ).fetchone()

            rec_count_row = cur.execute(
                "SELECT count(*) FROM termine.source_record WHERE source_id = %s",
                (source_id,),
            ).fetchone()
            records = int(rec_count_row[0]) if rec_count_row is not None else 0

            ev_rows = cur.execute(
                """
                SELECT DISTINCT e.id, e.joined_into
                FROM termine.event e
                JOIN termine.event_record er ON er.event_id = e.id
                JOIN termine.source_record sr ON sr.id = er.record_id
                WHERE sr.source_id = %s
                """,
                (source_id,),
            ).fetchall()
            shown_events = sum(1 for row in ev_rows if row[1] is None)
            joined_events = sum(1 for row in ev_rows if row[1] is not None)
            places_not_found = len(unmatched_by_source.get(source_id, ()))

            occ_rows = cur.execute(
                """
                SELECT DISTINCT o.id, o.starts_on, o.starts_at, o.status
                FROM termine.occurrence o
                JOIN termine.event_record er ON er.event_id = o.event_id
                JOIN termine.source_record sr ON sr.id = er.record_id
                WHERE sr.source_id = %s
                """,
                (source_id,),
            ).fetchall()

            ahead = 0
            withdrawn = 0
            cancelled = 0
            for occ_row in occ_rows:
                starts_on, starts_at, occ_status = occ_row[1], occ_row[2], str(occ_row[3])
                if not is_coming_occurrence(starts_on, starts_at, as_of=ref_time, zone=zone):
                    continue
                if occ_status in ("confirmed", "tentative"):
                    ahead += 1
                elif occ_status == "withdrawn":
                    withdrawn += 1
                elif occ_status == "cancelled":
                    cancelled += 1

            last_good_at: datetime | None = last_good[0] if last_good is not None else None
            stale = last_good_at is None or (ref_time - last_good_at) > stale_limit

            results.append(
                SourceStatus(
                    source_id=source_id,
                    name=src.name,
                    format=src.format,
                    lane=src.lane,
                    last_run_at=last_run[0] if last_run is not None else None,
                    last_state=str(last_run[1]) if last_run is not None else None,
                    last_held=bool(last_run[2]) if last_run is not None else None,
                    last_held_reason=(
                        str(last_run[3])
                        if last_run is not None and last_run[3] is not None
                        else None
                    ),
                    last_good_at=last_good_at,
                    stale=stale,
                    records=records,
                    ahead=ahead,
                    withdrawn=withdrawn,
                    cancelled=cancelled,
                    shown_events=shown_events,
                    joined_events=joined_events,
                    places_not_found=places_not_found,
                )
            )
    return tuple(results)


def format_sources_status(
    statuses: Sequence[SourceStatus],
    *,
    summary: CalendarStatusSummary | None = None,
) -> str:
    """Render ``statuses`` (and optional calendar totals) as an operator-readable table."""
    lines = [
        f"{'SOURCE':<26} {'STATE':<15} {'HELD':<5} {'STALE':<5} "
        f"{'RECS':>5} {'AHEAD':>5} {'WITHDR':>6} {'SHOWN':>5} {'JOINED':>6} {'LAST GOOD'}"
    ]
    for st in statuses:
        state_str = st.last_state or "never"
        held_str = "yes" if st.last_held else ("no" if st.last_held is False else "-")
        stale_str = "yes" if st.stale else "no"
        good_str = st.last_good_at.isoformat() if st.last_good_at is not None else "-"
        suffix = f" ({st.last_held_reason})" if st.last_held and st.last_held_reason else ""
        lines.append(
            f"{st.source_id:<26} {state_str:<15} {held_str:<5} {stale_str:<5} "
            f"{st.records:>5} {st.ahead:>5} {st.withdrawn:>6} "
            f"{st.shown_events:>5} {st.joined_events:>6} {good_str}{suffix}"
        )
    if summary is not None:
        lines.append(
            f"total: shown={summary.shown_events} joined={summary.joined_events} "
            f"places_not_found={summary.places_not_found}"
        )
    else:
        shown_total = sum(st.shown_events for st in statuses)
        joined_total = sum(st.joined_events for st in statuses)
        lines.append(f"total: shown={shown_total} joined={joined_total}")
    return "\n".join(lines)


def statuses_to_json(
    statuses: Sequence[SourceStatus],
    *,
    summary: CalendarStatusSummary | None = None,
) -> str:
    """Serialize ``statuses`` (and optional deduplicated ``summary``) as formatted UTF-8 JSON."""
    payload = [
        {
            "source_id": st.source_id,
            "name": st.name,
            "format": st.format,
            "lane": st.lane,
            "last_run_at": st.last_run_at.isoformat() if st.last_run_at is not None else None,
            "last_state": st.last_state,
            "last_held": st.last_held,
            "last_held_reason": st.last_held_reason,
            "last_good_at": st.last_good_at.isoformat() if st.last_good_at is not None else None,
            "stale": st.stale,
            "records": st.records,
            "ahead": st.ahead,
            "withdrawn": st.withdrawn,
            "cancelled": st.cancelled,
            "shown_events": st.shown_events,
            "joined_events": st.joined_events,
            "places_not_found": st.places_not_found,
        }
        for st in statuses
    ]
    if summary is not None:
        return json.dumps(
            {
                "sources": payload,
                "total": {
                    "shown_events": summary.shown_events,
                    "joined_events": summary.joined_events,
                    "places_not_found": summary.places_not_found,
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    return json.dumps(payload, ensure_ascii=False, indent=2)
