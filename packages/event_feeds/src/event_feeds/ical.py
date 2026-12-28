"""iCalendar (.ics) reader built on ``icalendar``."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import icalendar
from icalendar.prop import vBroken, vCategory, vDDDLists, vDDDTypes, vDuration

from event_feeds.errors import ReadingValidationError
from event_feeds.ical_helpers import (
    extract_rrule,
    has_complete_vevent_structure,
    parse_single_raw_vevent,
    split_raw_vevents,
)
from event_feeds.models import (
    EventRecord,
    EventTime,
    LocalDateTime,
    Note,
    NoteField,
    Quirks,
    State,
    Status,
)
from event_feeds.normalize import (
    apply_title_quirks,
    clean_categories,
    clean_source_key,
    clean_text_field,
    clean_url,
    collapse_whitespace,
    compute_calendar_state,
    decode_for_scan,
    finalize_records,
    make_fallback_key,
)
from event_feeds.text_clean import clean_event_text
from event_feeds.times import (
    InvalidTimeCode,
    anchor_wall_time,
    convert_datetime,
    event_time_sort_iso,
)

_ICAL_STATUS_MAP: dict[str, Status] = {
    "CONFIRMED": "confirmed",
    "CANCELLED": "cancelled",
    "TENTATIVE": "tentative",
}


def _first_prop(
    ev: Any,
    prop_name: str,
    *,
    record_idx: int,
    field: NoteField,
    notes: list[Note],
) -> Any:
    """Return a single iCalendar property, recording ``duplicate_property`` if repeated (L1)."""
    raw = ev.get(prop_name)
    if isinstance(raw, list):
        if len(raw) > 1:
            notes.append(Note(code="duplicate_property", record=record_idx, field=field))
        return raw[0] if raw else None
    return raw


def _extract_tzid(prop: Any) -> str | None:
    params = getattr(prop, "params", None)
    if params is None:
        return None
    tzid = params.get("TZID")
    if isinstance(tzid, str) and tzid.strip():
        return tzid.strip()
    return None


def _convert_ical_dt_prop(
    prop: Any,
    *,
    parent_tzid: str | None,
    cal_tzid: str | None,
    target_zone: ZoneInfo,
    utc_is_local: bool,
    record_idx: int,
    field: NoteField,
    invalid_code: InvalidTimeCode,
    notes: list[Note],
) -> EventTime | None:
    if isinstance(prop, vBroken):
        notes.append(Note(code=invalid_code, record=record_idx, field=field))
        return None
    dt_val = getattr(prop, "dt", None)
    if isinstance(dt_val, datetime):
        tzid = _extract_tzid(prop) or parent_tzid
        if tzid is None and (dt_val.tzinfo is None or dt_val.utcoffset() is None):
            tzid = cal_tzid
        return convert_datetime(
            dt_val,
            named_zone=tzid,
            target_zone=target_zone,
            utc_is_local=utc_is_local,
            record_idx=record_idx,
            field=field,
            notes=notes,
        )
    if isinstance(dt_val, date):
        return dt_val
    notes.append(Note(code=invalid_code, record=record_idx, field=field))
    return None


def _extract_dt_list(
    raw_prop: Any,
    *,
    cal_tzid: str | None,
    target_zone: ZoneInfo,
    utc_is_local: bool,
    record_idx: int,
    field: NoteField,
    invalid_code: InvalidTimeCode,
    notes: list[Note],
) -> tuple[EventTime, ...]:
    if raw_prop is None:
        return ()
    items = raw_prop if isinstance(raw_prop, list) else [raw_prop]
    result: list[EventTime] = []
    for entry in items:
        if isinstance(entry, vBroken):
            raw_text = str(entry)
            if "," not in raw_text:
                notes.append(Note(code=invalid_code, record=record_idx, field=field))
                continue
            parent_tzid = _extract_tzid(entry)
            for token in raw_text.split(","):
                part = token.strip()
                if not part:
                    notes.append(Note(code=invalid_code, record=record_idx, field=field))
                    continue
                try:
                    parsed = vDDDTypes.from_ical(part)
                except Exception:
                    notes.append(Note(code=invalid_code, record=record_idx, field=field))
                    continue
                if isinstance(parsed, datetime):
                    tzid = parent_tzid
                    if tzid is None and (parsed.tzinfo is None or parsed.utcoffset() is None):
                        tzid = cal_tzid
                    converted = convert_datetime(
                        parsed,
                        named_zone=tzid,
                        target_zone=target_zone,
                        utc_is_local=utc_is_local,
                        record_idx=record_idx,
                        field=field,
                        notes=notes,
                    )
                    if converted is not None:
                        result.append(converted)
                elif isinstance(parsed, date):
                    result.append(parsed)
                else:
                    notes.append(Note(code=invalid_code, record=record_idx, field=field))
            continue
        if isinstance(entry, vDDDLists):
            parent_tzid = _extract_tzid(entry)
            for dt_item in entry.dts:
                converted = _convert_ical_dt_prop(
                    dt_item,
                    parent_tzid=parent_tzid,
                    cal_tzid=cal_tzid,
                    target_zone=target_zone,
                    utc_is_local=utc_is_local,
                    record_idx=record_idx,
                    field=field,
                    invalid_code=invalid_code,
                    notes=notes,
                )
                if converted is not None:
                    result.append(converted)
            continue
        if isinstance(entry, vDDDTypes):
            converted = _convert_ical_dt_prop(
                entry,
                parent_tzid=None,
                cal_tzid=cal_tzid,
                target_zone=target_zone,
                utc_is_local=utc_is_local,
                record_idx=record_idx,
                field=field,
                invalid_code=invalid_code,
                notes=notes,
            )
            if converted is not None:
                result.append(converted)
            continue
        notes.append(Note(code=invalid_code, record=record_idx, field=field))
    return tuple(result)


def _extract_categories(
    raw_cat: Any, *, record_idx: int, notes: list[Note], country: str
) -> tuple[str, ...]:
    if raw_cat is None:
        return ()
    entries = raw_cat if isinstance(raw_cat, list) else [raw_cat]
    values: list[str] = []
    for entry in entries:
        if isinstance(entry, vBroken):
            continue
        if isinstance(entry, vCategory):
            values.extend(str(c) for c in entry.cats)
        else:
            values.append(str(entry))
    return clean_categories(values, record_idx=record_idx, notes=notes, country=country)


def _extract_status(raw_status: Any, *, record_idx: int, notes: list[Note]) -> Status:
    if raw_status is None:
        return "unstated"
    if isinstance(raw_status, vBroken):
        notes.append(Note(code="invalid_status", record=record_idx, field="status"))
        return "unstated"
    cleaned = collapse_whitespace(str(raw_status))
    if cleaned is None:
        return "unstated"
    mapped = _ICAL_STATUS_MAP.get(cleaned.upper())
    if mapped is None:
        notes.append(Note(code="invalid_status", record=record_idx, field="status"))
        return "unstated"
    return mapped


def _compute_end_from_duration(
    start: EventTime,
    duration_prop: Any,
    *,
    record_idx: int,
    notes: list[Note],
) -> EventTime | None:
    """Add an iCalendar ``DURATION``: calendar days in local zone, sub-day in UTC (RFC 5545)."""
    if isinstance(duration_prop, vBroken):
        return None
    delta = (
        duration_prop.dt
        if isinstance(duration_prop, vDuration)
        else getattr(duration_prop, "dt", None)
    )
    if not isinstance(delta, timedelta) or delta < timedelta(0):
        return None
    try:
        if isinstance(start, LocalDateTime):
            tz = ZoneInfo(start.zone)
            days = delta.days
            subday = timedelta(seconds=delta.seconds, microseconds=delta.microseconds)
            base = start
            if days:
                shifted_naive = start.at.replace(tzinfo=None) + timedelta(days=days)
                anchored = anchor_wall_time(
                    shifted_naive, tz, record_idx=record_idx, field="end", notes=notes
                )
                if anchored is None:
                    return None
                base = anchored
            if subday:
                end_dt = (base.at.astimezone(UTC) + subday).astimezone(tz)
                return LocalDateTime(at=end_dt, zone=start.zone)
            return base
        return start + delta
    except OverflowError, ValueError, ReadingValidationError:
        return None


def _to_inclusive_date_end(start: EventTime, end: EventTime | None) -> EventTime | None:
    """Convert iCalendar's exclusive whole-day DTEND to inclusive last day (L9)."""
    if (
        end is not None
        and isinstance(start, date)
        and not isinstance(start, datetime)
        and isinstance(end, date)
        and not isinstance(end, datetime)
        and end > start
    ):
        return end - timedelta(days=1)
    return end


def _parse_vevent(
    ev: Any,
    *,
    idx: int,
    cal_tzid: str | None,
    target_zone: ZoneInfo,
    quirks: Quirks,
    notes: list[Note],
    country: str = "DE",
) -> tuple[EventRecord | None, bool]:
    raw_summary = _first_prop(ev, "SUMMARY", record_idx=idx, field="title", notes=notes)
    summary_str = (
        None if raw_summary is None or isinstance(raw_summary, vBroken) else str(raw_summary)
    )
    raw_status = _first_prop(ev, "STATUS", record_idx=idx, field="status", notes=notes)
    status = _extract_status(raw_status, record_idx=idx, notes=notes)
    title, final_status, skipped = apply_title_quirks(
        summary_str,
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

    raw_start = _first_prop(ev, "DTSTART", record_idx=idx, field="start", notes=notes)
    if raw_start is None:
        notes.append(Note(code="missing_start", record=idx, field="start"))
        return None, False
    start = _convert_ical_dt_prop(
        raw_start,
        parent_tzid=None,
        cal_tzid=cal_tzid,
        target_zone=target_zone,
        utc_is_local=quirks.utc_is_local,
        record_idx=idx,
        field="start",
        invalid_code="invalid_start",
        notes=notes,
    )
    if start is None:
        return None, False

    end: EventTime | None = None
    if not quirks.ignore_end:
        raw_end = _first_prop(ev, "DTEND", record_idx=idx, field="end", notes=notes)
        if raw_end is not None:
            end = _convert_ical_dt_prop(
                raw_end,
                parent_tzid=None,
                cal_tzid=cal_tzid,
                target_zone=target_zone,
                utc_is_local=quirks.utc_is_local,
                record_idx=idx,
                field="end",
                invalid_code="invalid_end",
                notes=notes,
            )
            end = _to_inclusive_date_end(start, end)
        else:
            raw_dur = _first_prop(ev, "DURATION", record_idx=idx, field="end", notes=notes)
            if raw_dur is not None:
                end = _compute_end_from_duration(start, raw_dur, record_idx=idx, notes=notes)
                if end is None:
                    notes.append(Note(code="invalid_end", record=idx, field="end"))
                else:
                    end = _to_inclusive_date_end(start, end)

    # A start converted from UTC shows another clock time than the file, and near midnight
    # another day; a named zone and `utc_is_local` keep the clock time as written.
    day_shift = 0
    clock_shifted = False
    raw_dt = getattr(raw_start, "dt", None)
    if (
        not quirks.utc_is_local
        and isinstance(start, LocalDateTime)
        and isinstance(raw_dt, datetime)
    ):
        day_shift = (start.at.date() - raw_dt.date()).days
        clock_shifted = start.at.replace(tzinfo=None) != raw_dt.replace(tzinfo=None)

    rule = extract_rrule(
        ev,
        start=start,
        target_zone=target_zone,
        utc_is_local=quirks.utc_is_local,
        record_idx=idx,
        notes=notes,
        country=country,
        day_shift=day_shift,
        clock_shifted=clock_shifted,
    )
    if ev.get("EXRULE") is not None:
        notes.append(Note(code="unsupported_exrule", record=idx, field="rule"))

    dates = _extract_dt_list(
        ev.get("RDATE"),
        cal_tzid=cal_tzid,
        target_zone=target_zone,
        utc_is_local=quirks.utc_is_local,
        record_idx=idx,
        field="dates",
        invalid_code="invalid_date",
        notes=notes,
    )
    exdates = _extract_dt_list(
        ev.get("EXDATE"),
        cal_tzid=cal_tzid,
        target_zone=target_zone,
        utc_is_local=quirks.utc_is_local,
        record_idx=idx,
        field="exdates",
        invalid_code="invalid_exdate",
        notes=notes,
    )
    raw_rec_id = _first_prop(
        ev, "RECURRENCE-ID", record_idx=idx, field="recurrence_id", notes=notes
    )
    if raw_rec_id is not None:
        rec_params = getattr(raw_rec_id, "params", None)
        if rec_params is not None and rec_params.get("RANGE"):
            notes.append(
                Note(code="unsupported_recurrence_range", record=idx, field="recurrence_id")
            )
    recurrence_id = (
        _convert_ical_dt_prop(
            raw_rec_id,
            parent_tzid=None,
            cal_tzid=cal_tzid,
            target_zone=target_zone,
            utc_is_local=quirks.utc_is_local,
            record_idx=idx,
            field="recurrence_id",
            invalid_code="invalid_recurrence_id",
            notes=notes,
        )
        if raw_rec_id is not None
        else None
    )

    raw_loc = _first_prop(ev, "LOCATION", record_idx=idx, field="location_text", notes=notes)
    location_text = (
        None
        if raw_loc is None or isinstance(raw_loc, vBroken)
        else clean_text_field(
            str(raw_loc), record_idx=idx, field="location_text", notes=notes, country=country
        )
    )
    raw_url = _first_prop(ev, "URL", record_idx=idx, field="url", notes=notes)
    url = (
        None
        if raw_url is None or isinstance(raw_url, vBroken)
        else clean_url(str(raw_url), record_idx=idx, notes=notes, country=country)
    )
    categories_text = _extract_categories(
        ev.get("CATEGORIES"), record_idx=idx, notes=notes, country=country
    )

    raw_desc = _first_prop(ev, "DESCRIPTION", record_idx=idx, field="text", notes=notes)
    text = (
        None
        if raw_desc is None or isinstance(raw_desc, vBroken)
        else clean_event_text(
            str(raw_desc), record_idx=idx, notes=notes, country=country, is_html=False
        )
    )
    raw_uid = _first_prop(ev, "UID", record_idx=idx, field="key", notes=notes)
    uid = (
        None
        if raw_uid is None or isinstance(raw_uid, vBroken)
        else clean_source_key(
            str(raw_uid),
            allow_uid_at_host=True,
            record_idx=idx,
            notes=notes,
            country=country,
        )
    )
    base_key = uid if uid is not None else make_fallback_key(title, start)
    event_key = base_key
    key = (
        f"{base_key}#{event_time_sort_iso(recurrence_id)}"
        if recurrence_id is not None
        else base_key
    )

    return (
        EventRecord(
            key=key,
            event_key=event_key,
            title=title,
            start=start,
            end=end,
            location_text=location_text,
            url=url,
            categories_text=categories_text,
            rule=rule,
            dates=dates,
            exdates=exdates,
            recurrence_id=recurrence_id,
            status=final_status,
            licence=None,
            text=text,
        ),
        False,
    )


def parse_ical(
    data: bytes,
    *,
    target_zone: ZoneInfo,
    quirks: Quirks,
    country: str = "DE",
) -> tuple[State, bool, tuple[EventRecord, ...], tuple[Note, ...]]:
    """Parse iCalendar bytes into ``(state, complete, records, notes)``."""
    notes: list[Note] = []
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError:
        notes.append(Note(code="encoding_replaced", record=None, field="file"))

    text_view = decode_for_scan(data)
    if not has_complete_vevent_structure(text_view):
        return "not_a_calendar", True, (), ()

    cal_tzid: str | None = None
    event_slots: list[Any | None] = []

    try:
        cal = icalendar.Calendar.from_ical(data)
    except Exception:
        cal = None

    if cal is not None and getattr(cal, "name", None) == "VCALENDAR":
        raw_cal_tz = cal.get("X-WR-TIMEZONE")
        if isinstance(raw_cal_tz, list):
            raw_cal_tz = raw_cal_tz[0] if raw_cal_tz else None
        cal_tzid = (
            collapse_whitespace(str(raw_cal_tz))
            if raw_cal_tz is not None and not isinstance(raw_cal_tz, vBroken)
            else None
        )
        event_slots = list(cal.walk("VEVENT"))
    else:
        complete_struct, cal_tzid, raw_blocks = split_raw_vevents(text_view)
        if not complete_struct:
            return "not_a_calendar", True, (), ()
        event_slots = [parse_single_raw_vevent(block) for block in raw_blocks]

    indexed_records: list[tuple[int, EventRecord]] = []
    skipped_by_quirk = 0

    for idx, ev in enumerate(event_slots):
        if ev is None:
            notes.append(Note(code="event_skipped_invalid", record=idx, field="event"))
            continue
        try:
            record, skipped = _parse_vevent(
                ev,
                idx=idx,
                cal_tzid=cal_tzid,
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
        raw_event_count=len(event_slots),
        skipped_by_quirk_count=skipped_by_quirk,
    )
    return state, True, final_records, final_notes
