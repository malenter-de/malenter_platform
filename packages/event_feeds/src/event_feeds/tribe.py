"""The Events Calendar (WordPress Tribe REST API) JSON reader."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

from event_feeds.models import EventRecord, EventTime, Note, Quirks, State, Status
from event_feeds.normalize import (
    apply_title_quirks,
    clean_categories,
    clean_location_parts,
    clean_source_key,
    clean_url,
    collapse_whitespace,
    compute_calendar_state,
    finalize_records,
    make_fallback_key,
    parse_int_count,
)
from event_feeds.text_clean import clean_event_text
from event_feeds.times import parse_iso_event_time

_TRIBE_STATUS_MAP: dict[str, Status] = {
    "canceled": "cancelled",
    "cancelled": "cancelled",
    "postponed": "tentative",
    "tentative": "tentative",
    "confirmed": "confirmed",
    "scheduled": "confirmed",
}


def _raw_str(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return collapse_whitespace(value)


def _extract_venue(
    venue: object, *, record_idx: int, notes: list[Note], country: str
) -> str | None:
    if not isinstance(venue, Mapping):
        return None
    parts: list[str] = []
    name = _raw_str(venue.get("venue"))
    if name:
        parts.append(name)
    address = _raw_str(venue.get("address"))
    if address:
        parts.append(address)
    zip_code = _raw_str(venue.get("zip"))
    city = _raw_str(venue.get("city"))
    city_line = collapse_whitespace(" ".join(p for p in (zip_code, city) if p))
    if city_line:
        parts.append(city_line)
    if not parts:
        return None
    return clean_location_parts(parts, record_idx=record_idx, notes=notes, country=country)


def _extract_categories(
    raw_cats: object, *, record_idx: int, notes: list[Note], country: str
) -> tuple[str, ...]:
    if not isinstance(raw_cats, list):
        return ()
    names: list[str] = []
    for item in raw_cats:
        if isinstance(item, Mapping):
            name = _raw_str(item.get("name"))
            if name:
                names.append(name)
        elif isinstance(item, str):
            name = _raw_str(item)
            if name:
                names.append(name)
    return clean_categories(names, record_idx=record_idx, notes=notes, country=country)


def _extract_status(item: Mapping[str, Any], *, record_idx: int, notes: list[Note]) -> Status:
    raw = item.get("event_status")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return "unstated"
    if not isinstance(raw, str):
        notes.append(Note(code="invalid_status", record=record_idx, field="status"))
        return "unstated"
    mapped = _TRIBE_STATUS_MAP.get(raw.strip().lower())
    if mapped is None:
        notes.append(Note(code="invalid_status", record=record_idx, field="status"))
        return "unstated"
    return mapped


def _parse_date_only_prefix(raw: object) -> date | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if len(cleaned) < 10:
        return None
    try:
        return date.fromisoformat(cleaned[:10])
    except ValueError:
        return None


def _is_complete(payload: Mapping[str, Any], delivered_count: int) -> bool:
    total_pages = parse_int_count(payload.get("total_pages"))
    if total_pages is not None and total_pages > 1:
        return False
    total = parse_int_count(payload.get("total"))
    if total is not None and total > delivered_count:
        return False
    next_url = payload.get("next_rest_url")
    return not (isinstance(next_url, str) and bool(next_url.strip()))


def _parse_tribe_event(
    item: object,
    *,
    idx: int,
    target_zone: ZoneInfo,
    quirks: Quirks,
    notes: list[Note],
    country: str = "DE",
) -> tuple[EventRecord | None, bool]:
    if not isinstance(item, Mapping):
        notes.append(Note(code="event_skipped_invalid", record=idx, field="event"))
        return None, False

    raw_title = _raw_str(item.get("title"))
    status = _extract_status(item, record_idx=idx, notes=notes)
    title, final_status, skipped = apply_title_quirks(
        raw_title,
        status=status,
        quirks=quirks,
        record_idx=idx,
        notes=notes,
        country=country,
    )
    if skipped:
        return None, True
    if title is None:
        return None, False

    raw_tz = item.get("timezone")
    named_zone = raw_tz.strip() if isinstance(raw_tz, str) and raw_tz.strip() else None
    all_day = bool(item.get("all_day"))

    raw_start = item.get("start_date")
    if raw_start is None or (isinstance(raw_start, str) and not raw_start.strip()):
        notes.append(Note(code="missing_start", record=idx, field="start"))
        return None, False

    start: EventTime | None
    if all_day:
        start = _parse_date_only_prefix(raw_start)
        if start is None:
            notes.append(Note(code="invalid_start", record=idx, field="start"))
            return None, False
    else:
        if not isinstance(raw_start, str):
            notes.append(Note(code="invalid_start", record=idx, field="start"))
            return None, False
        start = parse_iso_event_time(
            raw_start,
            named_zone=named_zone,
            target_zone=target_zone,
            utc_is_local=quirks.utc_is_local,
            record_idx=idx,
            field="start",
            notes=notes,
            invalid_code="invalid_start",
        )
        if start is None:
            return None, False

    end: EventTime | None = None
    if not quirks.ignore_end:
        raw_end = item.get("end_date")
        if raw_end is not None and not (isinstance(raw_end, str) and not raw_end.strip()):
            if all_day:
                end = _parse_date_only_prefix(raw_end)
                if end is None:
                    notes.append(Note(code="invalid_end", record=idx, field="end"))
            elif isinstance(raw_end, str):
                end = parse_iso_event_time(
                    raw_end,
                    named_zone=named_zone,
                    target_zone=target_zone,
                    utc_is_local=quirks.utc_is_local,
                    record_idx=idx,
                    field="end",
                    notes=notes,
                    invalid_code="invalid_end",
                )
            else:
                notes.append(Note(code="invalid_end", record=idx, field="end"))

    raw_gid = item.get("global_id")
    raw_id = item.get("id")
    source_key: str | None = None
    if isinstance(raw_gid, str) and raw_gid.strip():
        source_key = clean_source_key(
            raw_gid, allow_uid_at_host=False, record_idx=idx, notes=notes, country=country
        )
    elif isinstance(raw_id, int) and not isinstance(raw_id, bool):
        source_key = str(raw_id)
    elif isinstance(raw_id, str) and raw_id.strip():
        source_key = clean_source_key(
            raw_id, allow_uid_at_host=False, record_idx=idx, notes=notes, country=country
        )
    key = source_key if source_key is not None else make_fallback_key(title, start)

    raw_url = item.get("url")
    url = (
        clean_url(raw_url, record_idx=idx, notes=notes, country=country)
        if isinstance(raw_url, str)
        else (
            notes.append(Note(code="invalid_url", record=idx, field="url")) or None
            if raw_url is not None
            else None
        )
    )
    location_text = _extract_venue(item.get("venue"), record_idx=idx, notes=notes, country=country)
    categories = _extract_categories(
        item.get("categories"), record_idx=idx, notes=notes, country=country
    )
    raw_desc = item.get("description")
    text = (
        clean_event_text(raw_desc, record_idx=idx, notes=notes, country=country, is_html=True)
        if isinstance(raw_desc, str)
        else None
    )

    return (
        EventRecord(
            key=key,
            event_key=key,
            title=title,
            start=start,
            end=end,
            location_text=location_text,
            url=url,
            categories_text=categories,
            rule=None,
            dates=(),
            exdates=(),
            recurrence_id=None,
            status=final_status,
            licence=None,
            text=text,
        ),
        False,
    )


def parse_tribe(
    data: bytes,
    *,
    target_zone: ZoneInfo,
    quirks: Quirks,
    country: str = "DE",
) -> tuple[State, bool, tuple[EventRecord, ...], tuple[Note, ...]]:
    """Parse Tribe REST API JSON bytes into ``(state, complete, records, notes)``."""
    try:
        payload = json.loads(data.decode("utf-8-sig"))
    except UnicodeDecodeError, ValueError, RecursionError:
        return "not_a_calendar", True, (), ()

    if not isinstance(payload, Mapping):
        return "not_a_calendar", True, (), ()
    events_raw = payload.get("events")
    if not isinstance(events_raw, list):
        return "not_a_calendar", True, (), ()

    complete = _is_complete(payload, len(events_raw))
    indexed_records: list[tuple[int, EventRecord]] = []
    notes: list[Note] = []
    skipped_by_quirk = 0

    for idx, item in enumerate(events_raw):
        try:
            record, skipped = _parse_tribe_event(
                item,
                idx=idx,
                target_zone=target_zone,
                quirks=quirks,
                notes=notes,
                country=country,
            )
        except Exception:
            notes.append(Note(code="event_skipped_invalid", record=idx, field="event"))
            continue
        if skipped:
            skipped_by_quirk += 1
        elif record is not None:
            indexed_records.append((idx, record))

    final_records, final_notes = finalize_records(indexed_records, notes)
    state = compute_calendar_state(
        final_records,
        raw_event_count=len(events_raw),
        skipped_by_quirk_count=skipped_by_quirk,
    )
    return state, complete, final_records, final_notes
