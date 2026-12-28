"""schema.org Event JSON-LD in HTML reader using ``beautifulsoup4``."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from event_feeds.models import EventRecord, EventTime, Note, Quirks, State, Status
from event_feeds.normalize import (
    apply_title_quirks,
    clean_categories,
    clean_location_parts,
    clean_source_key,
    clean_text_field,
    clean_url,
    collapse_whitespace,
    compute_calendar_state,
    finalize_records,
    make_fallback_key,
)
from event_feeds.text_clean import clean_event_text
from event_feeds.times import parse_iso_event_time

_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "Event",
        "BusinessEvent",
        "ChildrensEvent",
        "ComedyEvent",
        "DanceEvent",
        "DeliveryEvent",
        "EducationEvent",
        "EventSeries",
        "ExhibitionEvent",
        "Festival",
        "FoodEvent",
        "Hackathon",
        "LiteraryEvent",
        "MusicEvent",
        "PublicationEvent",
        "SaleEvent",
        "ScreeningEvent",
        "SocialEvent",
        "SportsEvent",
        "TheaterEvent",
        "VisualArtsEvent",
    }
)

_SCHEMA_STATUS_MAP: dict[str, Status] = {
    "eventscheduled": "confirmed",
    "eventcancelled": "cancelled",
    "eventpostponed": "tentative",
    "eventrescheduled": "tentative",
    "eventmovedonline": "confirmed",
}


def _strip_schema_prefix(value: str) -> str:
    cleaned = value.strip()
    for prefix in ("https://schema.org/", "http://schema.org/", "schema:"):
        if cleaned.lower().startswith(prefix):
            return cleaned[len(prefix) :]
    return cleaned


def _is_event_object(obj: Mapping[str, Any]) -> bool:
    raw_type = obj.get("@type")
    if isinstance(raw_type, str):
        return _strip_schema_prefix(raw_type) in _EVENT_TYPES
    if isinstance(raw_type, list):
        return any(isinstance(t, str) and _strip_schema_prefix(t) in _EVENT_TYPES for t in raw_type)
    return False


def _collect_events(root: object, out: list[Mapping[str, Any]]) -> None:
    """Iteratively walk JSON-LD structures without risking ``RecursionError``."""
    stack: list[object] = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            for item in reversed(node):
                stack.append(item)
            continue
        if not isinstance(node, Mapping):
            continue
        if _is_event_object(node):
            out.append(node)
            continue
        graph = node.get("@graph")
        if graph is not None:
            stack.append(graph)
            continue
        item = node.get("item")
        if isinstance(item, Mapping):
            stack.append(item)
        for container_key in ("events", "event", "mainEntity", "itemListElement"):
            nested = node.get(container_key)
            if nested is not None:
                stack.append(nested)


def _format_postal_address(addr: object) -> str | None:
    if isinstance(addr, str):
        return collapse_whitespace(addr)
    if not isinstance(addr, Mapping):
        return None
    parts: list[str] = []
    street = addr.get("streetAddress")
    if isinstance(street, str):
        cleaned = collapse_whitespace(street)
        if cleaned:
            parts.append(cleaned)
    postal = addr.get("postalCode")
    locality = addr.get("addressLocality")
    postal_s = collapse_whitespace(postal) if isinstance(postal, str) else None
    locality_s = collapse_whitespace(locality) if isinstance(locality, str) else None
    city_line = collapse_whitespace(" ".join(p for p in (postal_s, locality_s) if p))
    if city_line:
        parts.append(city_line)
    return ", ".join(parts) if parts else None


def _extract_raw_location_parts(raw_loc: object) -> list[str]:
    if isinstance(raw_loc, list):
        for candidate in raw_loc:
            extracted = _extract_raw_location_parts(candidate)
            if extracted:
                return extracted
        return []
    if isinstance(raw_loc, str):
        cleaned = collapse_whitespace(raw_loc)
        return [cleaned] if cleaned else []
    if not isinstance(raw_loc, Mapping):
        return []
    parts: list[str] = []
    name = raw_loc.get("name")
    if isinstance(name, str):
        cleaned = collapse_whitespace(name)
        if cleaned:
            parts.append(cleaned)
    addr = _format_postal_address(raw_loc.get("address"))
    if addr and addr not in parts:
        parts.append(addr)
    return parts


def _extract_status(raw_status: object, *, record_idx: int, notes: list[Note]) -> Status:
    if raw_status is None or (isinstance(raw_status, str) and not raw_status.strip()):
        return "unstated"
    if not isinstance(raw_status, str):
        notes.append(Note(code="invalid_status", record=record_idx, field="status"))
        return "unstated"
    token = _strip_schema_prefix(raw_status).lower()
    mapped = _SCHEMA_STATUS_MAP.get(token)
    if mapped is None:
        notes.append(Note(code="invalid_status", record=record_idx, field="status"))
        return "unstated"
    return mapped


def _extract_categories(
    obj: Mapping[str, Any], *, record_idx: int, notes: list[Note], country: str
) -> tuple[str, ...]:
    raw_kw = obj.get("keywords")
    if isinstance(raw_kw, str):
        return clean_categories(
            [part for part in raw_kw.split(",") if part.strip()],
            record_idx=record_idx,
            notes=notes,
            country=country,
        )
    if isinstance(raw_kw, list):
        return clean_categories(
            [item for item in raw_kw if isinstance(item, str)],
            record_idx=record_idx,
            notes=notes,
            country=country,
        )
    return ()


def _parse_jsonld_event(
    obj: Mapping[str, Any],
    *,
    idx: int,
    target_zone: ZoneInfo,
    quirks: Quirks,
    notes: list[Note],
    country: str = "DE",
) -> tuple[EventRecord | None, bool]:
    raw_name = obj.get("name")
    title_str = raw_name if isinstance(raw_name, str) else None
    status = _extract_status(obj.get("eventStatus"), record_idx=idx, notes=notes)
    title, final_status, skipped = apply_title_quirks(
        title_str,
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

    raw_start = obj.get("startDate")
    if raw_start is None or (isinstance(raw_start, str) and not raw_start.strip()):
        notes.append(Note(code="missing_start", record=idx, field="start"))
        return None, False
    if not isinstance(raw_start, str):
        notes.append(Note(code="invalid_start", record=idx, field="start"))
        return None, False
    start = parse_iso_event_time(
        raw_start,
        named_zone=None,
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
        raw_end = obj.get("endDate")
        if raw_end is not None and not (isinstance(raw_end, str) and not raw_end.strip()):
            if isinstance(raw_end, str):
                end = parse_iso_event_time(
                    raw_end,
                    named_zone=None,
                    target_zone=target_zone,
                    utc_is_local=quirks.utc_is_local,
                    record_idx=idx,
                    field="end",
                    notes=notes,
                    invalid_code="invalid_end",
                )
            else:
                notes.append(Note(code="invalid_end", record=idx, field="end"))

    raw_id = obj.get("@id")
    raw_ident = obj.get("identifier")
    source_key: str | None = None
    if isinstance(raw_id, str) and raw_id.strip():
        source_key = clean_source_key(
            raw_id, allow_uid_at_host=False, record_idx=idx, notes=notes, country=country
        )
    elif isinstance(raw_ident, str) and raw_ident.strip():
        source_key = clean_source_key(
            raw_ident, allow_uid_at_host=False, record_idx=idx, notes=notes, country=country
        )
    elif isinstance(raw_ident, int) and not isinstance(raw_ident, bool):
        source_key = str(raw_ident)
    key = source_key if source_key is not None else make_fallback_key(title, start)

    raw_url = obj.get("url")
    url = (
        clean_url(raw_url, record_idx=idx, notes=notes, country=country)
        if isinstance(raw_url, str)
        else (
            notes.append(Note(code="invalid_url", record=idx, field="url")) or None
            if raw_url is not None
            else None
        )
    )
    raw_loc_parts = _extract_raw_location_parts(obj.get("location"))
    location_text = clean_location_parts(
        raw_loc_parts, record_idx=idx, notes=notes, country=country
    )
    categories = _extract_categories(obj, record_idx=idx, notes=notes, country=country)
    raw_lic = obj.get("license")
    licence = (
        clean_text_field(raw_lic, record_idx=idx, field="licence", notes=notes, country=country)
        if isinstance(raw_lic, str)
        else None
    )
    raw_desc = obj.get("description")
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
            licence=licence,
            text=text,
        ),
        False,
    )


def parse_jsonld(
    data: bytes,
    *,
    target_zone: ZoneInfo,
    quirks: Quirks,
    country: str = "DE",
) -> tuple[State, bool, tuple[EventRecord, ...], tuple[Note, ...]]:
    """Parse HTML containing ``schema.org`` ``Event`` JSON-LD blocks."""
    notes: list[Note] = []
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        notes.append(Note(code="encoding_replaced", record=None, field="file"))
        text = data.decode("latin-1", errors="replace")

    try:
        soup = BeautifulSoup(text, "html.parser")
    except RecursionError:
        return "not_a_calendar", True, (), ()

    events_raw: list[Mapping[str, Any]] = []

    for script in soup.find_all("script"):
        script_type = script.get("type")
        if not isinstance(script_type, str):
            continue
        mime = script_type.split(";", 1)[0].strip().lower()
        if mime != "application/ld+json":
            continue
        raw_json = script.string if script.string is not None else script.get_text()
        if not raw_json or not raw_json.strip():
            continue
        try:
            parsed = json.loads(raw_json)
        except ValueError, RecursionError:
            notes.append(Note(code="invalid_jsonld_block", record=None, field="file"))
            continue
        _collect_events(parsed, events_raw)

    if not events_raw:
        return "not_a_calendar", True, (), tuple(notes)

    indexed_records: list[tuple[int, EventRecord]] = []
    skipped_by_quirk = 0

    for idx, obj in enumerate(events_raw):
        try:
            record, skipped = _parse_jsonld_event(
                obj,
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
    return state, True, final_records, final_notes
