"""destination.one REST API JSON reader."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from event_feeds.models import EventRecord, EventTime, LocalDateTime, Note, Quirks, State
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
    parse_int_count,
)
from event_feeds.text_clean import clean_event_text
from event_feeds.times import event_time_sort_iso, parse_iso_event_time

_FREQ_MAP: dict[str, str] = {
    "daily": "DAILY",
    "weekly": "WEEKLY",
    "monthly": "MONTHLY",
    "yearly": "YEARLY",
}

_WEEKDAY_MAP: dict[str, str] = {
    "monday": "MO",
    "mo": "MO",
    "tuesday": "TU",
    "tu": "TU",
    "wednesday": "WE",
    "we": "WE",
    "thursday": "TH",
    "th": "TH",
    "friday": "FR",
    "fr": "FR",
    "saturday": "SA",
    "sa": "SA",
    "sunday": "SU",
    "su": "SU",
}


def _extract_location(
    item: Mapping[str, Any], *, record_idx: int, notes: list[Note], country: str
) -> str | None:
    parts: list[str] = []
    for field in ("name", "street"):
        val = item.get(field)
        if isinstance(val, str):
            cleaned = collapse_whitespace(val)
            if cleaned:
                parts.append(cleaned)
    zip_val = item.get("zip")
    city_val = item.get("city")
    zip_s = collapse_whitespace(zip_val) if isinstance(zip_val, str) else None
    city_s = collapse_whitespace(city_val) if isinstance(city_val, str) else None
    city_line = collapse_whitespace(" ".join(p for p in (zip_s, city_s) if p))
    if city_line:
        parts.append(city_line)
    if not parts:
        return None
    return clean_location_parts(parts, record_idx=record_idx, notes=notes, country=country)


def _extract_licence(
    item: Mapping[str, Any], *, record_idx: int, notes: list[Note], country: str
) -> str | None:
    direct = item.get("license")
    if isinstance(direct, str):
        cleaned = clean_text_field(
            direct, record_idx=record_idx, field="licence", notes=notes, country=country
        )
        if cleaned:
            return cleaned
    attrs = item.get("attributes")
    if isinstance(attrs, list):
        for attr in attrs:
            if not isinstance(attr, Mapping):
                continue
            key = attr.get("key")
            val = attr.get("value")
            if isinstance(key, str) and key.strip().lower() == "license" and isinstance(val, str):
                cleaned = clean_text_field(
                    val, record_idx=record_idx, field="licence", notes=notes, country=country
                )
                if cleaned:
                    return cleaned
    return None


def _extract_text(
    item: Mapping[str, Any], *, record_idx: int, notes: list[Note], country: str
) -> str | None:
    """Pick description from destination.one ``texts``: details plain > teaser plain > html."""
    raw_texts = item.get("texts")
    if not isinstance(raw_texts, list):
        return None
    buckets: dict[tuple[str, str], list[str]] = {
        ("details", "plain"): [],
        ("teaser", "plain"): [],
        ("details", "html"): [],
        ("teaser", "html"): [],
    }
    for entry in raw_texts:
        if not isinstance(entry, Mapping):
            continue
        raw_val = entry.get("value")
        if not isinstance(raw_val, str) or not raw_val.strip():
            continue
        raw_rel = entry.get("rel")
        rel = raw_rel.strip().lower() if isinstance(raw_rel, str) else ""
        if rel not in ("details", "teaser"):
            continue
        raw_type = entry.get("type")
        mime = raw_type.split(";", 1)[0].strip().lower() if isinstance(raw_type, str) else ""
        if mime in ("text/plain", ""):
            buckets[(rel, "plain")].append(raw_val)
        elif mime == "text/html":
            buckets[(rel, "html")].append(raw_val)
    for key in (
        ("details", "plain"),
        ("teaser", "plain"),
        ("details", "html"),
        ("teaser", "html"),
    ):
        for candidate in buckets[key]:
            cand_notes: list[Note] = []
            cleaned = clean_event_text(
                candidate,
                record_idx=record_idx,
                notes=cand_notes,
                country=country,
                is_html=(key[1] == "html"),
            )
            if cleaned is not None:
                notes.extend(cand_notes)
                return cleaned
    return None


def _extract_categories(
    raw_cats: object, *, record_idx: int, notes: list[Note], country: str
) -> tuple[str, ...]:
    if not isinstance(raw_cats, list):
        return ()
    values = [c for c in raw_cats if isinstance(c, str)]
    return clean_categories(values, record_idx=record_idx, notes=notes, country=country)


def _format_rrule_until(
    raw_until: object,
    *,
    start: EventTime,
    named_zone: str | None,
    target_zone: ZoneInfo,
    utc_is_local: bool,
    record_idx: int,
    notes: list[Note],
) -> str | None:
    if not isinstance(raw_until, str) or not raw_until.strip():
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None
    temp_notes: list[Note] = []
    parsed = parse_iso_event_time(
        raw_until,
        named_zone=named_zone,
        target_zone=target_zone,
        utc_is_local=utc_is_local,
        record_idx=record_idx,
        field="rule",
        notes=temp_notes,
        invalid_code="invalid_start",
    )
    if parsed is None:
        if any(n.code == "unknown_timezone" for n in temp_notes):
            notes.append(Note(code="unknown_timezone", record=record_idx, field="rule"))
        else:
            notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None
    try:
        if isinstance(parsed, LocalDateTime):
            utc_dt = parsed.at.astimezone(UTC)
            return utc_dt.strftime("%Y%m%dT%H%M%SZ")
        if isinstance(start, date) and not isinstance(start, datetime):
            return parsed.strftime("%Y%m%d")
        tz = ZoneInfo(start.zone) if isinstance(start, LocalDateTime) else target_zone
        end_of_day = datetime(parsed.year, parsed.month, parsed.day, 23, 59, 59, tzinfo=tz)
        return end_of_day.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    except OverflowError, ValueError:
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None


def _build_rrule(
    ti: Mapping[str, Any],
    *,
    start: EventTime,
    named_zone: str | None,
    target_zone: ZoneInfo,
    utc_is_local: bool,
    record_idx: int,
    notes: list[Note],
) -> str | None:
    raw_freq = ti.get("freq")
    if raw_freq is None or (isinstance(raw_freq, str) and not raw_freq.strip()):
        return None
    if not isinstance(raw_freq, str):
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None
    freq = _FREQ_MAP.get(raw_freq.strip().lower())
    if freq is None:
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None

    parts: list[str] = [f"FREQ={freq}"]

    raw_interval = ti.get("interval")
    if raw_interval is not None:
        if not isinstance(raw_interval, int) or isinstance(raw_interval, bool) or raw_interval < 1:
            notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
            return None
        parts.append(f"INTERVAL={raw_interval}")

    raw_weekdays = ti.get("weekdays")
    if raw_weekdays is not None:
        if not isinstance(raw_weekdays, list):
            notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
            return None
        byday: list[str] = []
        for wd in raw_weekdays:
            if not isinstance(wd, str):
                notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
                return None
            mapped = _WEEKDAY_MAP.get(wd.strip().lower())
            if mapped is None:
                notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
                return None
            if mapped not in byday:
                byday.append(mapped)
        if byday:
            if freq in ("MONTHLY", "YEARLY"):
                notes.append(Note(code="unsupported_rule", record=record_idx, field="rule"))
                return None
            parts.append(f"BYDAY={','.join(byday)}")

    raw_until = ti.get("repeatUntil")
    if raw_until is not None and not (isinstance(raw_until, str) and not raw_until.strip()):
        until_str = _format_rrule_until(
            raw_until,
            start=start,
            named_zone=named_zone,
            target_zone=target_zone,
            utc_is_local=utc_is_local,
            record_idx=record_idx,
            notes=notes,
        )
        if until_str is None:
            return None
        parts.append(f"UNTIL={until_str}")

    return ";".join(parts)


def _extract_exceptions(
    item: Mapping[str, Any],
    *,
    target_zone: ZoneInfo,
    utc_is_local: bool,
    record_idx: int,
    notes: list[Note],
) -> tuple[EventTime, ...]:
    raw_ex = item.get("timeIntervalExceptions")
    if raw_ex is None:
        return ()
    if not isinstance(raw_ex, list):
        notes.append(Note(code="invalid_exdate", record=record_idx, field="exdates"))
        return ()
    if not raw_ex:
        return ()
    out: list[EventTime] = []
    for entry in raw_ex:
        raw_start: object
        tz_name: str | None = None
        if isinstance(entry, str):
            raw_start = entry
        elif isinstance(entry, Mapping):
            raw_start = entry.get("start") or entry.get("date")
            raw_tz = entry.get("tz")
            tz_name = raw_tz.strip() if isinstance(raw_tz, str) and raw_tz.strip() else None
        else:
            notes.append(Note(code="invalid_exdate", record=record_idx, field="exdates"))
            continue
        if not isinstance(raw_start, str):
            notes.append(Note(code="invalid_exdate", record=record_idx, field="exdates"))
            continue
        parsed = parse_iso_event_time(
            raw_start,
            named_zone=tz_name,
            target_zone=target_zone,
            utc_is_local=utc_is_local,
            record_idx=record_idx,
            field="exdates",
            notes=notes,
            invalid_code="invalid_exdate",
        )
        if parsed is not None:
            out.append(parsed)
    return tuple(out)


def _is_complete(payload: Mapping[str, Any], delivered_count: int) -> bool:
    overall = parse_int_count(payload.get("overallcount"))
    if overall is None:
        return True
    if overall > delivered_count:
        return False
    count = parse_int_count(payload.get("count"))
    return not (count is not None and overall > count)


def _parse_d1_item(
    item: object,
    *,
    idx: int,
    target_zone: ZoneInfo,
    quirks: Quirks,
    notes: list[Note],
    country: str = "DE",
) -> tuple[list[EventRecord], bool]:
    if not isinstance(item, Mapping):
        notes.append(Note(code="event_skipped_invalid", record=idx, field="event"))
        return [], False

    raw_title = item.get("title")
    title_str = raw_title if isinstance(raw_title, str) else None
    title, final_status, skipped = apply_title_quirks(
        title_str,
        status="unstated",
        quirks=quirks,
        record_idx=idx,
        notes=notes,
        country=country,
    )
    if skipped:
        return [], True
    if title is None:
        return [], False

    intervals = item.get("timeIntervals")
    if not isinstance(intervals, list) or not intervals:
        notes.append(Note(code="missing_start", record=idx, field="start"))
        return [], False

    location_text = _extract_location(item, record_idx=idx, notes=notes, country=country)
    raw_web = item.get("web")
    url = (
        clean_url(raw_web, record_idx=idx, notes=notes, country=country)
        if isinstance(raw_web, str)
        else (
            notes.append(Note(code="invalid_url", record=idx, field="url")) or None
            if raw_web is not None
            else None
        )
    )
    categories = _extract_categories(
        item.get("categories"), record_idx=idx, notes=notes, country=country
    )
    licence = _extract_licence(item, record_idx=idx, notes=notes, country=country)
    text = _extract_text(item, record_idx=idx, notes=notes, country=country)
    item_exdates = _extract_exceptions(
        item,
        target_zone=target_zone,
        utc_is_local=quirks.utc_is_local,
        record_idx=idx,
        notes=notes,
    )

    raw_gid = item.get("global_id")
    raw_id = item.get("id")
    base_id: str | None = None
    if isinstance(raw_gid, str) and raw_gid.strip():
        base_id = clean_source_key(
            raw_gid, allow_uid_at_host=False, record_idx=idx, notes=notes, country=country
        )
    elif isinstance(raw_id, int) and not isinstance(raw_id, bool):
        base_id = str(raw_id)
    elif isinstance(raw_id, str) and raw_id.strip():
        base_id = clean_source_key(
            raw_id, allow_uid_at_host=False, record_idx=idx, notes=notes, country=country
        )

    multi = len(intervals) > 1
    out: list[EventRecord] = []
    placed_exdates = False

    for ti in intervals:
        if not isinstance(ti, Mapping):
            notes.append(Note(code="event_skipped_invalid", record=idx, field="event"))
            continue
        raw_tz = ti.get("tz")
        named_zone = raw_tz.strip() if isinstance(raw_tz, str) and raw_tz.strip() else None

        raw_start = ti.get("start")
        if raw_start is None or (isinstance(raw_start, str) and not raw_start.strip()):
            notes.append(Note(code="missing_start", record=idx, field="start"))
            continue
        if not isinstance(raw_start, str):
            notes.append(Note(code="invalid_start", record=idx, field="start"))
            continue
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
            continue

        end: EventTime | None = None
        hide_end = bool(ti.get("hideEnd"))
        if not quirks.ignore_end and not hide_end:
            raw_end = ti.get("end")
            if raw_end is not None and not (isinstance(raw_end, str) and not raw_end.strip()):
                if isinstance(raw_end, str):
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

        rule = _build_rrule(
            ti,
            start=start,
            named_zone=named_zone,
            target_zone=target_zone,
            utc_is_local=quirks.utc_is_local,
            record_idx=idx,
            notes=notes,
        )

        # F8: event_key is always the source id; key is always <id>#<start> (1 or many intervals).
        if base_id is not None:
            event_key = base_id
            key = f"{base_id}#{event_time_sort_iso(start)}"
        else:
            fallback = make_fallback_key(title, start)
            event_key = fallback
            key = fallback

        exdates: tuple[EventTime, ...] = ()
        if item_exdates and (rule is not None or not multi):
            exdates = item_exdates
            placed_exdates = True

        out.append(
            EventRecord(
                key=key,
                event_key=event_key,
                title=title,
                start=start,
                end=end,
                location_text=location_text,
                url=url,
                categories_text=categories,
                rule=rule,
                dates=(),
                exdates=exdates,
                recurrence_id=None,
                status=final_status,
                licence=licence,
                text=text,
            )
        )

    if item_exdates and not placed_exdates:
        notes.append(Note(code="invalid_exdate", record=idx, field="exdates"))

    return out, False


def parse_destination_one(
    data: bytes,
    *,
    target_zone: ZoneInfo,
    quirks: Quirks,
    country: str = "DE",
) -> tuple[State, bool, tuple[EventRecord, ...], tuple[Note, ...]]:
    """Parse destination.one JSON bytes into ``(state, complete, records, notes)``."""
    try:
        payload = json.loads(data.decode("utf-8-sig"))
    except UnicodeDecodeError, ValueError, RecursionError:
        return "not_a_calendar", True, (), ()

    if not isinstance(payload, Mapping):
        return "not_a_calendar", True, (), ()
    items_raw = payload.get("items")
    if not isinstance(items_raw, list):
        return "not_a_calendar", True, (), ()

    complete = _is_complete(payload, len(items_raw))
    indexed_records: list[tuple[int, EventRecord]] = []
    notes: list[Note] = []
    skipped_by_quirk = 0

    for idx, item in enumerate(items_raw):
        try:
            item_records, skipped = _parse_d1_item(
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
        else:
            for rec in item_records:
                indexed_records.append((idx, rec))

    final_records, final_notes = finalize_records(indexed_records, notes)
    state = compute_calendar_state(
        final_records,
        raw_event_count=len(items_raw),
        skipped_by_quirk_count=skipped_by_quirk,
    )
    return state, complete, final_records, final_notes
