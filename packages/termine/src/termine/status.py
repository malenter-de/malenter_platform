"""Query and format the current ingestion status of all declared calendar sources."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg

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


def get_sources_status(
    conn: psycopg.Connection[Any],
    sources: Mapping[str, CalendarSource],
    *,
    as_of: datetime | None = None,
    zone: str = "Europe/Berlin",
) -> tuple[SourceStatus, ...]:
    """Read the latest run, last good run and coming-date counts for each source."""
    ref_time = as_of if as_of is not None else datetime.now(UTC)
    stale_limit = timedelta(hours=STALE_AFTER_HOURS)
    results: list[SourceStatus] = []

    with conn.cursor() as cur:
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
                )
            )
    return tuple(results)


def format_sources_status(statuses: Sequence[SourceStatus]) -> str:
    """Render ``statuses`` as a concise operator-readable table."""
    lines = [
        f"{'SOURCE':<26} {'STATE':<15} {'HELD':<5} {'STALE':<5} "
        f"{'RECS':>5} {'AHEAD':>5} {'WITHDR':>6} {'LAST GOOD'}"
    ]
    for st in statuses:
        state_str = st.last_state or "never"
        held_str = "yes" if st.last_held else ("no" if st.last_held is False else "-")
        stale_str = "yes" if st.stale else "no"
        good_str = st.last_good_at.isoformat() if st.last_good_at is not None else "-"
        suffix = f" ({st.last_held_reason})" if st.last_held and st.last_held_reason else ""
        lines.append(
            f"{st.source_id:<26} {state_str:<15} {held_str:<5} {stale_str:<5} "
            f"{st.records:>5} {st.ahead:>5} {st.withdrawn:>6} {good_str}{suffix}"
        )
    return "\n".join(lines)


def statuses_to_json(statuses: Sequence[SourceStatus]) -> str:
    """Serialize ``statuses`` as formatted UTF-8 JSON."""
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
        }
        for st in statuses
    ]
    return json.dumps(payload, ensure_ascii=False, indent=2)
