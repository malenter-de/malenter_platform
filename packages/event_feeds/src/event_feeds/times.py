"""Time and time-zone normalisation helpers for calendar readers.

Rules (spec/readings/event_feeds.md):
- A valid IANA zone named in the file is kept; Windows zone names are resolved
  via the CLDR table shipped by ``icalendar``.
- UTC is converted to the target zone passed in, unless ``utc_is_local`` is on
  (including when UTC stands beside a named zone).
- A date without a time stays a ``datetime.date``.
- Non-existent local wall times (spring DST gap) are moved forward per RFC 5545
  with a ``nonexistent_local_time`` note.
- Unknown zones produce an ``unknown_timezone`` note and are never guessed.
- Overflowing timestamps produce an invalid-time note, never an uncaught error.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from icalendar.timezone.windows_to_olson import WINDOWS_TO_OLSON

from event_feeds.models import EventTime, LocalDateTime, Note, NoteField

type InvalidTimeCode = Literal[
    "invalid_start",
    "invalid_end",
    "invalid_date",
    "invalid_exdate",
    "invalid_recurrence_id",
]

UTC_ZONE_NAMES: frozenset[str] = frozenset(
    {"UTC", "ETC/UTC", "ETC/GMT", "GMT", "Z", "ETC/GMT+0", "ETC/GMT-0"}
)

_MAX_ZONE_NAME_LEN = 128
_ISO_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_COMPACT_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_NAIVE_SPACE_DT_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?$")


def resolve_zone(zone_name: str) -> ZoneInfo | None:
    """Resolve an IANA zone name or CLDR Windows zone name, or return ``None``."""
    cleaned = zone_name.strip()
    if not cleaned or len(cleaned) > _MAX_ZONE_NAME_LEN or "\x00" in cleaned or ".." in cleaned:
        return None
    mapped = WINDOWS_TO_OLSON.get(cleaned, cleaned)
    try:
        return ZoneInfo(mapped)
    except ZoneInfoNotFoundError, ValueError, OSError:
        return None


def is_utc_zone_name(zone_name: str) -> bool:
    """Return True if ``zone_name`` denotes UTC/GMT."""
    return zone_name.strip().upper() in UTC_ZONE_NAMES


def _invalid_code_for_field(field: NoteField) -> InvalidTimeCode:
    if field == "end":
        return "invalid_end"
    if field == "dates":
        return "invalid_date"
    if field == "exdates":
        return "invalid_exdate"
    if field == "recurrence_id":
        return "invalid_recurrence_id"
    return "invalid_start"


def anchor_wall_time(
    naive_dt: datetime,
    tz: ZoneInfo,
    *,
    record_idx: int,
    field: NoteField,
    notes: list[Note],
) -> LocalDateTime | None:
    """Anchor a naive local wall time to ``tz``, moving spring DST gaps per RFC 5545."""
    wall = naive_dt.replace(tzinfo=None)
    try:
        candidate = wall.replace(tzinfo=tz, fold=0)
        roundtripped = candidate.astimezone(UTC).astimezone(tz)
    except OverflowError, ValueError:
        notes.append(Note(code=_invalid_code_for_field(field), record=record_idx, field=field))
        return None
    if roundtripped.replace(tzinfo=None) != wall:
        notes.append(Note(code="nonexistent_local_time", record=record_idx, field=field))
        return LocalDateTime(at=roundtripped, zone=tz.key)
    return LocalDateTime(at=candidate, zone=tz.key)


def _convert_aware_to_zone(
    dt: datetime,
    tz: ZoneInfo,
    *,
    record_idx: int,
    field: NoteField,
    notes: list[Note],
) -> LocalDateTime | None:
    try:
        converted = dt.astimezone(UTC).astimezone(tz)
    except OverflowError, ValueError:
        notes.append(Note(code=_invalid_code_for_field(field), record=record_idx, field=field))
        return None
    if (
        isinstance(dt.tzinfo, ZoneInfo)
        and dt.tzinfo.key == tz.key
        and converted.replace(tzinfo=None) != dt.replace(tzinfo=None)
    ):
        notes.append(Note(code="nonexistent_local_time", record=record_idx, field=field))
    return LocalDateTime(at=converted, zone=tz.key)


def convert_datetime(
    dt: datetime,
    *,
    named_zone: str | None,
    target_zone: ZoneInfo,
    utc_is_local: bool,
    record_idx: int,
    field: NoteField,
    notes: list[Note],
) -> LocalDateTime | None:
    """Convert a parsed ``datetime`` into a ``LocalDateTime`` or record a note."""
    is_aware = dt.tzinfo is not None and dt.utcoffset() is not None
    is_utc_offset = is_aware and dt.utcoffset() == timedelta(0)

    if named_zone is not None and named_zone.strip():
        cleaned = named_zone.strip()
        if is_utc_zone_name(cleaned):
            if utc_is_local:
                return anchor_wall_time(
                    dt, target_zone, record_idx=record_idx, field=field, notes=notes
                )
            try:
                utc_dt = dt.replace(tzinfo=UTC) if not is_aware else dt.astimezone(UTC)
            except OverflowError, ValueError:
                notes.append(
                    Note(code=_invalid_code_for_field(field), record=record_idx, field=field)
                )
                return None
            return _convert_aware_to_zone(
                utc_dt, target_zone, record_idx=record_idx, field=field, notes=notes
            )

        tz = resolve_zone(cleaned)
        if tz is None:
            notes.append(Note(code="unknown_timezone", record=record_idx, field=field))
            return None
        if not is_aware or (utc_is_local and is_utc_offset):
            return anchor_wall_time(dt, tz, record_idx=record_idx, field=field, notes=notes)
        return _convert_aware_to_zone(dt, tz, record_idx=record_idx, field=field, notes=notes)

    if not is_aware:
        return anchor_wall_time(dt, target_zone, record_idx=record_idx, field=field, notes=notes)

    if isinstance(dt.tzinfo, ZoneInfo):
        if is_utc_zone_name(dt.tzinfo.key):
            if utc_is_local:
                return anchor_wall_time(
                    dt, target_zone, record_idx=record_idx, field=field, notes=notes
                )
            return _convert_aware_to_zone(
                dt, target_zone, record_idx=record_idx, field=field, notes=notes
            )
        # Validate that an existing ZoneInfo datetime is not in a spring gap
        try:
            roundtripped = dt.astimezone(UTC).astimezone(dt.tzinfo)
        except OverflowError, ValueError:
            notes.append(Note(code=_invalid_code_for_field(field), record=record_idx, field=field))
            return None
        if roundtripped.replace(tzinfo=None) != dt.replace(tzinfo=None):
            notes.append(Note(code="nonexistent_local_time", record=record_idx, field=field))
            return LocalDateTime(at=roundtripped, zone=dt.tzinfo.key)
        return LocalDateTime(at=dt, zone=dt.tzinfo.key)

    if is_utc_offset and utc_is_local:
        return anchor_wall_time(dt, target_zone, record_idx=record_idx, field=field, notes=notes)

    return _convert_aware_to_zone(dt, target_zone, record_idx=record_idx, field=field, notes=notes)


def parse_iso_event_time(
    raw: str,
    *,
    named_zone: str | None,
    target_zone: ZoneInfo,
    utc_is_local: bool,
    record_idx: int,
    field: NoteField,
    notes: list[Note],
    invalid_code: InvalidTimeCode = "invalid_start",
) -> EventTime | None:
    """Parse an ISO-like date or datetime string into ``EventTime``."""
    text = raw.strip()
    if not text:
        notes.append(Note(code=invalid_code, record=record_idx, field=field))
        return None

    if _ISO_DATE_ONLY_RE.fullmatch(text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            notes.append(Note(code=invalid_code, record=record_idx, field=field))
            return None

    compact = _COMPACT_DATE_RE.fullmatch(text)
    if compact:
        try:
            return date(int(compact.group(1)), int(compact.group(2)), int(compact.group(3)))
        except ValueError:
            notes.append(Note(code=invalid_code, record=record_idx, field=field))
            return None

    is_explicit_z = text.endswith(("Z", "z"))
    candidate = text[:-1] + "+00:00" if is_explicit_z else text
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError:
        m = _NAIVE_SPACE_DT_RE.fullmatch(text)
        if m is None:
            notes.append(Note(code=invalid_code, record=record_idx, field=field))
            return None
        try:
            dt = datetime(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
                int(m.group(4)),
                int(m.group(5)),
                int(m.group(6) or 0),
            )
        except ValueError:
            notes.append(Note(code=invalid_code, record=record_idx, field=field))
            return None

    effective_zone = named_zone
    if is_explicit_z and effective_zone is None:
        effective_zone = "UTC"

    return convert_datetime(
        dt,
        named_zone=effective_zone,
        target_zone=target_zone,
        utc_is_local=utc_is_local,
        record_idx=record_idx,
        field=field,
        notes=notes,
    )


def event_time_date_iso(value: EventTime) -> str:
    """Return the ``YYYY-MM-DD`` calendar date of an ``EventTime``."""
    if isinstance(value, LocalDateTime):
        return value.at.date().isoformat()
    return value.isoformat()


def event_time_sort_iso(value: EventTime) -> str:
    """Return a canonical ISO string for an ``EventTime`` (used in composite keys)."""
    if isinstance(value, LocalDateTime):
        return value.at.isoformat()
    return value.isoformat()
