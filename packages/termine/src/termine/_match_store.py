"""Database queries, place sync and checked join helpers for :mod:`termine.match`."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from malenter.areas import build_local_key, find_area
from malenter.instance import InstanceConfig, field_error
from malenter.load import ensure_instance_areas
from termine.catalog import PlacesCatalog, resolve_area_lookup_key
from termine.normalize import normalize_place
from termine.rules import JoinInvariantError
from termine.sources import CalendarSource


@dataclass(frozen=True, slots=True)
class JoinedEventRef:
    """One joined event returned for a shown event (for ``te-publish``)."""

    event_id: int
    public_id: uuid.UUID
    source_id: str
    address: str | None


@dataclass(slots=True)
class DbSourceRecord:
    """Snapshot of one ``termine.source_record`` linked to an event."""

    id: int
    source_id: str
    key: str
    location_text: str | None
    starts: dict[str, Any]
    categories_text: tuple[str, ...]
    leads: bool


@dataclass(slots=True)
class DbOccurrence:
    """Snapshot of one ``termine.occurrence`` row."""

    id: int
    event_id: int
    original_starts_on: date
    original_start_time: time | None
    starts_on: date
    starts_at: datetime | None
    place_id: int | None
    status: str


@dataclass(slots=True)
class DbEvent:
    """Snapshot of one ``termine.event`` row."""

    id: int
    public_id: uuid.UUID
    title: str
    category: str
    place_id: int | None
    council_meeting: str | None
    corrected: frozenset[str]
    joined_into: int | None
    updated_at: datetime


def _decode_starts_slot(raw: Any, tz: ZoneInfo) -> tuple[date, time | None] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            return (date.fromisoformat(raw), None)
        except ValueError:
            return None
    if isinstance(raw, Mapping) and isinstance(raw.get("at"), str):
        try:
            dt = datetime.fromisoformat(raw["at"])
        except ValueError:
            return None
        local = dt.astimezone(tz) if dt.tzinfo is not None else dt
        return (local.date(), local.time().replace(tzinfo=None))
    return None


def occurrence_location_texts(
    records: list[DbSourceRecord],
    occurrences: list[DbOccurrence],
    *,
    tz: ZoneInfo,
) -> dict[int, str | None]:
    """Map each occurrence id of an event to the printed ``location_text`` of its source record."""
    if not records:
        return {occ.id: None for occ in occurrences}
    leading = next((r for r in records if r.leads), records[0])
    if len(records) == 1:
        return {occ.id: leading.location_text for occ in occurrences}

    override_by_slot: dict[tuple[date, time | None], str | None] = {}
    single_by_slot: dict[tuple[date, time | None], str | None] = {}
    for rec in records:
        rec_id_slot = _decode_starts_slot(rec.starts.get("recurrence_id"), tz)
        if rec_id_slot is not None:
            override_by_slot[rec_id_slot] = rec.location_text
            continue
        if rec.starts.get("rule") is None and not rec.starts.get("dates"):
            start_slot = _decode_starts_slot(rec.starts.get("start"), tz)
            if start_slot is not None:
                single_by_slot[start_slot] = rec.location_text

    result: dict[int, str | None] = {}
    for occ in occurrences:
        orig_slot = (occ.original_starts_on, occ.original_start_time)
        curr_time = (
            occ.starts_at.astimezone(tz).time().replace(tzinfo=None)
            if occ.starts_at is not None
            else None
        )
        curr_slot = (occ.starts_on, curr_time)
        if orig_slot in override_by_slot:
            result[occ.id] = override_by_slot[orig_slot]
        elif orig_slot in single_by_slot:
            result[occ.id] = single_by_slot[orig_slot]
        elif curr_slot in single_by_slot:
            result[occ.id] = single_by_slot[curr_slot]
        else:
            result[occ.id] = leading.location_text
    return result


def event_key_from_records(records: list[DbSourceRecord]) -> str:
    """Derive a stable ``event_key`` for an event from its linked source records."""
    leading = next((r for r in records if r.leads), records[0])
    if len(records) > 1 and "#" in leading.key:
        prefix = leading.key.split("#", 1)[0]
        if all(r.key == prefix or r.key.startswith(f"{prefix}#") for r in records):
            return prefix
    return leading.key


def load_place_lookup(cur: psycopg.Cursor[Any]) -> dict[str, int]:
    """Load normalised spelling -> ``place.id`` lookup from ``termine.place``."""
    rows = cur.execute("SELECT id, name, aliases FROM termine.place ORDER BY id").fetchall()
    lookup: dict[str, int] = {}
    for row in rows:
        pid = int(row[0])
        spellings = (str(row[1]), *(str(a) for a in (row[2] or ())))
        for sp in spellings:
            norm = normalize_place(sp)
            if norm:
                lookup[norm] = pid
    return lookup


def sync_places(
    cur: psycopg.Cursor[Any],
    *,
    instance: InstanceConfig,
    places_catalog: PlacesCatalog | None,
    dry_run: bool,
) -> tuple[dict[str, int], dict[int, str], set[int], int]:
    """Validate areas against ``core.area`` and upsert ``termine.place`` rows.

    Returns ``(spelling_to_place_id, place_id_to_slug, visibly_changed_place_ids, places_changed)``.
    """
    existing_rows = cur.execute(
        "SELECT id, slug, name, aliases, address, area_id, outside FROM termine.place ORDER BY id"
    ).fetchall()
    existing_by_slug: dict[str, tuple[int, str, tuple[str, ...], str | None, int | None, bool]] = {
        str(row[1]): (
            int(row[0]),
            str(row[2]),
            tuple(str(a) for a in (row[3] or ())),
            str(row[4]) if row[4] is not None else None,
            int(row[5]) if row[5] is not None else None,
            bool(row[6]),
        )
        for row in existing_rows
    }

    if places_catalog is None:
        lookup: dict[str, int] = {}
        id_to_slug: dict[int, str] = {}
        for slug, (pid, name, aliases, *_rest) in existing_by_slug.items():
            id_to_slug[pid] = slug
            for sp in (name, *aliases):
                norm = normalize_place(sp)
                if norm:
                    lookup[norm] = pid
        return (lookup, id_to_slug, set(), 0)

    if not dry_run and instance.localities:
        ensure_instance_areas(cur, instance)

    declared_local_keys = {
        build_local_key(instance.area.ars, loc.slug) for loc in instance.localities
    }
    resolved_area_ids: dict[str, int | None] = {}
    next_dry_area_id = -1000
    for place in places_catalog.places:
        if place.area is None:
            resolved_area_ids[place.slug] = None
            continue
        key_scheme, core_key = resolve_area_lookup_key(place.area, instance.area.ars)
        area_row = find_area(cur, key_scheme=key_scheme, key=core_key)
        if area_row is None:
            if dry_run and (
                (key_scheme == "local" and core_key in declared_local_keys)
                or (key_scheme == "ars" and core_key == instance.area.ars)
            ):
                resolved_area_ids[place.slug] = next_dry_area_id
                next_dry_area_id -= 1
                continue
            raise field_error(
                places_catalog.path,
                f"place ({place.slug!r}).area",
                f"references area {place.area!r} ({key_scheme}={core_key!r}) not found in core.area",
            )
        resolved_area_ids[place.slug] = area_row.id

    lookup = {}
    id_to_slug = {}
    visibly_changed_pids: set[int] = set()
    places_changed = 0
    next_dry_id = -1

    for place in places_catalog.places:
        area_id = resolved_area_ids[place.slug]
        existing = existing_by_slug.get(place.slug)
        if existing is None:
            places_changed += 1
            if dry_run:
                pid = next_dry_id
                next_dry_id -= 1
            else:
                row = cur.execute(
                    """
                    INSERT INTO termine.place (slug, name, aliases, address, area_id, outside)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        place.slug,
                        place.name,
                        list(place.aliases),
                        place.address,
                        area_id,
                        place.outside,
                    ),
                ).fetchone()
                if row is None:
                    msg = "INSERT INTO termine.place did not return an id"
                    raise RuntimeError(msg)
                pid = int(row[0])
        else:
            pid, cur_name, cur_aliases, cur_addr, cur_area_id, cur_outside = existing
            visible_diff = (cur_name, cur_addr, cur_area_id, cur_outside) != (
                place.name,
                place.address,
                area_id,
                place.outside,
            )
            any_diff = visible_diff or cur_aliases != place.aliases
            if any_diff:
                places_changed += 1
                if visible_diff:
                    visibly_changed_pids.add(pid)
                if not dry_run:
                    cur.execute(
                        """
                        UPDATE termine.place
                        SET name = %s, aliases = %s, address = %s, area_id = %s, outside = %s
                        WHERE id = %s
                        """,
                        (
                            place.name,
                            list(place.aliases),
                            place.address,
                            area_id,
                            place.outside,
                            pid,
                        ),
                    )
        id_to_slug[pid] = place.slug
        for sp in place.all_spellings:
            norm = normalize_place(sp)
            if norm:
                lookup[norm] = pid

    return (lookup, id_to_slug, visibly_changed_pids, places_changed)


def load_db_state(
    cur: psycopg.Cursor[Any],
) -> tuple[
    list[DbEvent],
    dict[int, list[DbSourceRecord]],
    dict[int, list[DbOccurrence]],
]:
    """Load all events, linked source records and occurrences from ``termine``."""
    ev_rows = cur.execute(
        """
        SELECT id, public_id, title, category, place_id, council_meeting,
               corrected, joined_into, updated_at
        FROM termine.event
        ORDER BY id ASC
        """
    ).fetchall()
    events = [
        DbEvent(
            id=int(r[0]),
            public_id=r[1] if isinstance(r[1], uuid.UUID) else uuid.UUID(str(r[1])),
            title=str(r[2]),
            category=str(r[3]),
            place_id=int(r[4]) if r[4] is not None else None,
            council_meeting=str(r[5]) if r[5] is not None else None,
            corrected=frozenset(str(c) for c in (r[6] or ())),
            joined_into=int(r[7]) if r[7] is not None else None,
            updated_at=r[8],
        )
        for r in ev_rows
    ]

    rec_rows = cur.execute(
        """
        SELECT er.event_id, sr.id, sr.source_id, sr.key, sr.location_text,
               sr.starts, sr.categories_text, er.leads
        FROM termine.event_record er
        JOIN termine.source_record sr ON sr.id = er.record_id
        ORDER BY er.event_id ASC, er.leads DESC, sr.id ASC
        """
    ).fetchall()
    records_by_event: dict[int, list[DbSourceRecord]] = defaultdict(list)
    for r in rec_rows:
        records_by_event[int(r[0])].append(
            DbSourceRecord(
                id=int(r[1]),
                source_id=str(r[2]),
                key=str(r[3]),
                location_text=str(r[4]) if r[4] is not None else None,
                starts=dict(r[5]) if isinstance(r[5], Mapping) else {},
                categories_text=tuple(str(c) for c in (r[6] or ())),
                leads=bool(r[7]),
            )
        )

    occ_rows = cur.execute(
        """
        SELECT id, event_id, original_starts_on, original_start_time,
               starts_on, starts_at, place_id, status
        FROM termine.occurrence
        ORDER BY event_id ASC, id ASC
        """
    ).fetchall()
    occs_by_event: dict[int, list[DbOccurrence]] = defaultdict(list)
    for r in occ_rows:
        occs_by_event[int(r[1])].append(
            DbOccurrence(
                id=int(r[0]),
                event_id=int(r[1]),
                original_starts_on=r[2],
                original_start_time=r[3],
                starts_on=r[4],
                starts_at=r[5],
                place_id=int(r[6]) if r[6] is not None else None,
                status=str(r[7]),
            )
        )

    return (events, records_by_event, occs_by_event)


def apply_checked_join(cur: psycopg.Cursor[Any], event_id: int, target_id: int) -> None:
    """Validate join invariants against live rows before writing ``joined_into``."""
    if event_id == target_id:
        msg = f"Event {event_id} cannot be joined into itself"
        raise JoinInvariantError(msg)
    target_row = cur.execute(
        "SELECT joined_into FROM termine.event WHERE id = %s",
        (target_id,),
    ).fetchone()
    if target_row is None:
        msg = f"Target event {target_id} does not exist"
        raise JoinInvariantError(msg)
    if target_row[0] is not None:
        msg = (
            f"Event {event_id} cannot be joined into event {target_id}, "
            f"which is already joined into {int(target_row[0])}"
        )
        raise JoinInvariantError(msg)
    has_dependents = cur.execute(
        "SELECT id FROM termine.event WHERE joined_into = %s LIMIT 1",
        (event_id,),
    ).fetchone()
    if has_dependents is not None:
        msg = (
            f"Event {event_id} cannot be joined into {target_id} while event "
            f"{int(has_dependents[0])} is joined into it"
        )
        raise JoinInvariantError(msg)
    cur.execute(
        "UPDATE termine.event SET joined_into = %s WHERE id = %s",
        (target_id, event_id),
    )


def set_event_join(
    conn: psycopg.Connection[Any],
    event_id: int,
    target_event_id: int | None,
    *,
    updated_at: datetime | None = None,
) -> None:
    """Set or clear ``termine.event.joined_into`` with full invariant enforcement."""
    when = updated_at if updated_at is not None else datetime.now(UTC)
    if when.tzinfo is None or when.utcoffset() is None:
        msg = "updated_at must be a timezone-aware datetime"
        raise ValueError(msg)
    with conn.transaction(), conn.cursor() as cur:
        row = cur.execute(
            "SELECT joined_into FROM termine.event WHERE id = %s",
            (event_id,),
        ).fetchone()
        if row is None:
            msg = f"Event {event_id} does not exist"
            raise JoinInvariantError(msg)
        old_target: int | None = int(row[0]) if row[0] is not None else None
        if old_target == target_event_id:
            return
        if target_event_id is None:
            cur.execute(
                "UPDATE termine.event SET joined_into = NULL, updated_at = %s WHERE id = %s",
                (when, event_id),
            )
            if old_target is not None:
                cur.execute(
                    "UPDATE termine.event SET updated_at = %s WHERE id = %s",
                    (when, old_target),
                )
            return

        apply_checked_join(cur, event_id, target_event_id)
        touched = {event_id, target_event_id}
        if old_target is not None:
            touched.add(old_target)
        for touched_id in sorted(touched):
            cur.execute(
                "UPDATE termine.event SET updated_at = %s WHERE id = %s",
                (when, touched_id),
            )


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
