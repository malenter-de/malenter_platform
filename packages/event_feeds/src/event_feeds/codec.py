"""Lossless JSON serialization and strict schema validation for ``Reading``."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from event_feeds.errors import ReadingValidationError
from event_feeds.models import (
    VALID_NOTE_CODES,
    VALID_NOTE_FIELDS,
    VALID_STATES,
    VALID_STATUSES,
    EventRecord,
    EventTime,
    LocalDateTime,
    Note,
    NoteCode,
    NoteField,
    Reading,
    State,
    Status,
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_REQUIRED_RECORD_KEYS: frozenset[str] = frozenset(
    {
        "key",
        "event_key",
        "title",
        "start",
        "end",
        "location_text",
        "url",
        "categories_text",
        "rule",
        "dates",
        "exdates",
        "recurrence_id",
        "status",
        "licence",
    }
)
_RECORD_KEYS: frozenset[str] = _REQUIRED_RECORD_KEYS | frozenset({"text"})
_NOTE_KEYS: frozenset[str] = frozenset({"code", "record", "field"})
_READING_KEYS: frozenset[str] = frozenset(
    {"fetched_at", "address", "sha256", "state", "complete", "records", "notes"}
)


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_str(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise ReadingValidationError(f"{name} must be a string")
    return value


def _optional_str(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ReadingValidationError(f"{name} must be a string or null")
    return value


def _encode_event_time(value: EventTime) -> str | dict[str, str]:
    if isinstance(value, LocalDateTime):
        return {"at": value.at.isoformat(), "zone": value.zone}
    return value.isoformat()


def _decode_event_time(raw: object, name: str) -> EventTime:
    if isinstance(raw, str):
        if _DATE_RE.fullmatch(raw) is None:
            raise ReadingValidationError(f"{name} date string must be YYYY-MM-DD")
        try:
            return date.fromisoformat(raw)
        except ValueError:
            raise ReadingValidationError(f"{name} is not a valid calendar date") from None
    if isinstance(raw, Mapping):
        if set(raw.keys()) != {"at", "zone"}:
            raise ReadingValidationError(f"{name} object must have exactly 'at' and 'zone'")
        at_raw = raw["at"]
        zone_raw = raw["zone"]
        if not isinstance(at_raw, str) or not isinstance(zone_raw, str) or not zone_raw:
            raise ReadingValidationError(f"{name} 'at' and 'zone' must be non-empty strings")
        try:
            tz = ZoneInfo(zone_raw)
        except ZoneInfoNotFoundError, ValueError, OSError:
            raise ReadingValidationError(f"{name} zone is not a valid IANA zone") from None
        try:
            parsed = datetime.fromisoformat(at_raw)
        except ValueError:
            raise ReadingValidationError(f"{name} 'at' is not a valid ISO 8601 datetime") from None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ReadingValidationError(f"{name} 'at' must include a UTC offset")
        try:
            anchored = parsed.astimezone(tz)
        except OverflowError, ValueError:
            raise ReadingValidationError(f"{name} 'at' is out of range") from None
        if (
            anchored.replace(tzinfo=None) != parsed.replace(tzinfo=None)
            or anchored.utcoffset() != parsed.utcoffset()
        ):
            raise ReadingValidationError(f"{name} offset does not match zone")
        return LocalDateTime(at=anchored, zone=tz.key)
    raise ReadingValidationError(f"{name} must be a date string or zoned datetime object")


def _encode_record(record: EventRecord) -> dict[str, Any]:
    return {
        "key": record.key,
        "event_key": record.event_key,
        "title": record.title,
        "start": _encode_event_time(record.start),
        "end": _encode_event_time(record.end) if record.end is not None else None,
        "location_text": record.location_text,
        "url": record.url,
        "categories_text": list(record.categories_text),
        "rule": record.rule,
        "dates": [_encode_event_time(item) for item in record.dates],
        "exdates": [_encode_event_time(item) for item in record.exdates],
        "recurrence_id": (
            _encode_event_time(record.recurrence_id) if record.recurrence_id is not None else None
        ),
        "status": record.status,
        "licence": record.licence,
        "text": record.text,
    }


def _decode_record(raw: object) -> EventRecord:
    if not isinstance(raw, Mapping):
        raise ReadingValidationError("record must be a JSON object")
    raw_keys = set(raw.keys())
    if not (_REQUIRED_RECORD_KEYS <= raw_keys <= _RECORD_KEYS):
        raise ReadingValidationError("record has missing or unexpected fields")
    categories_raw = raw["categories_text"]
    if not isinstance(categories_raw, list) or not all(isinstance(c, str) for c in categories_raw):
        raise ReadingValidationError("record.categories_text must be a list of strings")
    dates_raw = raw["dates"]
    if not isinstance(dates_raw, list):
        raise ReadingValidationError("record.dates must be a list")
    exdates_raw = raw["exdates"]
    if not isinstance(exdates_raw, list):
        raise ReadingValidationError("record.exdates must be a list")
    status_raw = raw["status"]
    if not isinstance(status_raw, str) or status_raw not in VALID_STATUSES:
        raise ReadingValidationError("record.status is invalid")
    event_key = _require_str(raw["event_key"], "record.event_key")
    if not event_key:
        raise ReadingValidationError("record.event_key must be a non-empty string")
    return EventRecord(
        key=_require_str(raw["key"], "record.key"),
        event_key=event_key,
        title=_require_str(raw["title"], "record.title"),
        start=_decode_event_time(raw["start"], "record.start"),
        end=_decode_event_time(raw["end"], "record.end") if raw["end"] is not None else None,
        location_text=_optional_str(raw["location_text"], "record.location_text"),
        url=_optional_str(raw["url"], "record.url"),
        categories_text=tuple(categories_raw),
        rule=_optional_str(raw["rule"], "record.rule"),
        dates=tuple(_decode_event_time(item, "record.dates[]") for item in dates_raw),
        exdates=tuple(_decode_event_time(item, "record.exdates[]") for item in exdates_raw),
        recurrence_id=(
            _decode_event_time(raw["recurrence_id"], "record.recurrence_id")
            if raw["recurrence_id"] is not None
            else None
        ),
        status=cast(Status, status_raw),
        licence=_optional_str(raw["licence"], "record.licence"),
        text=_optional_str(raw.get("text"), "record.text"),
    )


def _encode_note(note: Note) -> dict[str, Any]:
    return {"code": note.code, "record": note.record, "field": note.field}


def _decode_note(raw: object) -> Note:
    if not isinstance(raw, Mapping) or set(raw.keys()) != _NOTE_KEYS:
        raise ReadingValidationError("note must be an object with code, record, and field")
    code = raw["code"]
    field = raw["field"]
    rec = raw["record"]
    if not isinstance(code, str) or code not in VALID_NOTE_CODES:
        raise ReadingValidationError("note.code is invalid")
    if not isinstance(field, str) or field not in VALID_NOTE_FIELDS:
        raise ReadingValidationError("note.field is invalid")
    if rec is not None and not _is_strict_int(rec):
        raise ReadingValidationError("note.record must be an integer or null")
    return Note(code=cast(NoteCode, code), record=rec, field=cast(NoteField, field))


def reading_to_dict(reading: Reading) -> dict[str, Any]:
    """Convert a ``Reading`` into a plain JSON-serialisable dictionary."""
    return {
        "fetched_at": reading.fetched_at.isoformat(),
        "address": reading.address,
        "sha256": reading.sha256,
        "state": reading.state,
        "complete": reading.complete,
        "records": [_encode_record(rec) for rec in reading.records],
        "notes": [_encode_note(note) for note in reading.notes],
    }


def reading_to_json(reading: Reading, *, indent: int | None = None) -> str:
    """Serialize a ``Reading`` to lossless UTF-8 JSON."""
    return json.dumps(reading_to_dict(reading), ensure_ascii=False, indent=indent)


def reading_from_dict(data: object) -> Reading:
    """Validate and construct a ``Reading`` from a decoded JSON object."""
    if not isinstance(data, Mapping) or set(data.keys()) != _READING_KEYS:
        raise ReadingValidationError("reading must be a JSON object with the exact contract keys")
    fetched_raw = _require_str(data["fetched_at"], "reading.fetched_at")
    try:
        fetched_at = datetime.fromisoformat(fetched_raw)
    except ValueError:
        raise ReadingValidationError("reading.fetched_at is not valid ISO 8601") from None
    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        raise ReadingValidationError("reading.fetched_at must include a UTC offset")
    address = _require_str(data["address"], "reading.address")
    sha256 = _optional_str(data["sha256"], "reading.sha256")
    state_raw = _require_str(data["state"], "reading.state")
    if state_raw not in VALID_STATES:
        raise ReadingValidationError("reading.state is invalid")
    complete = data["complete"]
    if not isinstance(complete, bool):
        raise ReadingValidationError("reading.complete must be a boolean")
    records_raw = data["records"]
    if not isinstance(records_raw, list):
        raise ReadingValidationError("reading.records must be a list")
    notes_raw = data["notes"]
    if not isinstance(notes_raw, list):
        raise ReadingValidationError("reading.notes must be a list")
    return Reading(
        fetched_at=fetched_at,
        address=address,
        sha256=sha256,
        state=cast(State, state_raw),
        complete=complete,
        records=tuple(_decode_record(item) for item in records_raw),
        notes=tuple(_decode_note(item) for item in notes_raw),
    )


def reading_from_json(raw: str | bytes) -> Reading:
    """Parse JSON and validate it strictly against the ``Reading`` schema."""
    try:
        parsed = json.loads(raw)
    except ValueError, TypeError, RecursionError:
        raise ReadingValidationError("invalid JSON payload for Reading") from None
    return reading_from_dict(parsed)
