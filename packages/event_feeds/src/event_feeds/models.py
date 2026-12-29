"""Frozen dataclasses for the reading contract (spec/readings/event_feeds.md)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import phonenumbers

from event_feeds.errors import OptionsError, ReadingValidationError

type State = Literal["ok", "empty", "unreadable", "not_a_calendar", "refused", "unreachable"]
type FetchState = Literal["ok", "refused", "unreachable"]
type Status = Literal["confirmed", "cancelled", "tentative", "unstated"]
type FormatName = Literal["ical", "rss", "tribe", "destination_one", "jsonld"]

type NoteCode = Literal[
    "unknown_timezone",
    "cancelled_prefix_stripped",
    "contact_removed",
    "text_truncated",
    "surrogate_replaced",
    "encoding_replaced",
    "nonexistent_local_time",
    "extra_rule_ignored",
    "unsupported_recurrence_range",
    "unsupported_exrule",
    "unsupported_rule",
    "duplicate_property",
    "invalid_jsonld_block",
    "duplicate_key",
    "event_skipped_invalid",
    "invalid_start",
    "invalid_end",
    "invalid_date",
    "invalid_exdate",
    "invalid_recurrence_id",
    "invalid_rule",
    "missing_title",
    "missing_start",
    "invalid_url",
    "invalid_status",
    "date_pattern_no_match",
]

type NoteField = Literal[
    "file",
    "event",
    "key",
    "title",
    "start",
    "end",
    "dates",
    "exdates",
    "recurrence_id",
    "rule",
    "status",
    "location_text",
    "url",
    "categories_text",
    "licence",
    "text",
]

VALID_STATES: frozenset[str] = frozenset(
    {"ok", "empty", "unreadable", "not_a_calendar", "refused", "unreachable"}
)
VALID_FETCH_STATES: frozenset[str] = frozenset({"ok", "refused", "unreachable"})
VALID_STATUSES: frozenset[str] = frozenset({"confirmed", "cancelled", "tentative", "unstated"})
VALID_FORMATS: frozenset[str] = frozenset({"ical", "rss", "tribe", "destination_one", "jsonld"})
VALID_NOTE_CODES: frozenset[str] = frozenset(
    {
        "unknown_timezone",
        "cancelled_prefix_stripped",
        "contact_removed",
        "text_truncated",
        "surrogate_replaced",
        "encoding_replaced",
        "nonexistent_local_time",
        "extra_rule_ignored",
        "unsupported_recurrence_range",
        "unsupported_exrule",
        "unsupported_rule",
        "duplicate_property",
        "invalid_jsonld_block",
        "duplicate_key",
        "event_skipped_invalid",
        "invalid_start",
        "invalid_end",
        "invalid_date",
        "invalid_exdate",
        "invalid_recurrence_id",
        "invalid_rule",
        "missing_title",
        "missing_start",
        "invalid_url",
        "invalid_status",
        "date_pattern_no_match",
    }
)
VALID_NOTE_FIELDS: frozenset[str] = frozenset(
    {
        "file",
        "event",
        "key",
        "title",
        "start",
        "end",
        "dates",
        "exdates",
        "recurrence_id",
        "rule",
        "status",
        "location_text",
        "url",
        "categories_text",
        "licence",
        "text",
    }
)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

DEFAULT_MAX_BYTES = 10 * 1024 * 1024


def _is_plain_date(value: object) -> bool:
    return isinstance(value, date) and not isinstance(value, datetime)


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_sha256(value: str | None) -> None:
    if value is None:
        return
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise ReadingValidationError("sha256 must be null or a 64-character lowercase hex string")


@dataclass(frozen=True, slots=True)
class LocalDateTime:
    """A real local date and time anchored to a named IANA time zone."""

    at: datetime
    zone: str

    def __post_init__(self) -> None:
        if not isinstance(self.at, datetime):
            raise ReadingValidationError("LocalDateTime.at must be a datetime")
        if self.at.tzinfo is None or self.at.utcoffset() is None:
            raise ReadingValidationError("LocalDateTime.at must be timezone-aware")
        if not isinstance(self.zone, str) or not self.zone:
            raise ReadingValidationError("LocalDateTime.zone must be a non-empty IANA zone name")
        try:
            tz = ZoneInfo(self.zone)
        except ZoneInfoNotFoundError, ValueError, OSError:
            raise ReadingValidationError("LocalDateTime.zone is not a valid IANA zone") from None
        if not isinstance(self.at.tzinfo, ZoneInfo) or self.at.tzinfo.key != tz.key:
            raise ReadingValidationError("LocalDateTime.at tzinfo must match LocalDateTime.zone")
        try:
            roundtripped = self.at.astimezone(UTC).astimezone(tz)
        except OverflowError, ValueError:
            raise ReadingValidationError("LocalDateTime.at is out of range") from None
        if roundtripped.replace(tzinfo=None) != self.at.replace(tzinfo=None):
            raise ReadingValidationError("LocalDateTime.at does not exist in LocalDateTime.zone")


type EventTime = LocalDateTime | date


def _validate_event_time(value: object, name: str) -> None:
    if not isinstance(value, LocalDateTime) and not _is_plain_date(value):
        raise ReadingValidationError(f"{name} must be a LocalDateTime or date")


@dataclass(frozen=True, slots=True)
class Note:
    """A structured diagnostic note that never quotes the input file."""

    code: NoteCode
    record: int | None = None
    field: NoteField = "event"

    def __post_init__(self) -> None:
        if self.code not in VALID_NOTE_CODES:
            raise ReadingValidationError("note code is not in the fixed list")
        if self.record is not None and (not _is_strict_int(self.record) or self.record < 0):
            raise ReadingValidationError("note record must be null or a non-negative integer")
        if self.field not in VALID_NOTE_FIELDS:
            raise ReadingValidationError("note field is not in the fixed list")


@dataclass(frozen=True, slots=True)
class EventRecord:
    """One event (or interval) extracted from a source."""

    key: str
    title: str
    start: EventTime
    end: EventTime | None = None
    location_text: str | None = None
    url: str | None = None
    categories_text: tuple[str, ...] = ()
    rule: str | None = None
    dates: tuple[EventTime, ...] = ()
    exdates: tuple[EventTime, ...] = ()
    recurrence_id: EventTime | None = None
    status: Status = "unstated"
    licence: str | None = None
    event_key: str = ""
    text: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key:
            raise ReadingValidationError("record.key must be a non-empty string")
        if not isinstance(self.event_key, str):
            raise ReadingValidationError("record.event_key must be a string")
        if not self.event_key:
            object.__setattr__(self, "event_key", self.key)
        if not isinstance(self.title, str) or not self.title:
            raise ReadingValidationError("record.title must be a non-empty string")
        _validate_event_time(self.start, "record.start")
        if self.end is not None:
            _validate_event_time(self.end, "record.end")
        if self.location_text is not None and not isinstance(self.location_text, str):
            raise ReadingValidationError("record.location_text must be a string or null")
        if self.url is not None and not isinstance(self.url, str):
            raise ReadingValidationError("record.url must be a string or null")
        if not isinstance(self.categories_text, tuple) or not all(
            isinstance(cat, str) and bool(cat) for cat in self.categories_text
        ):
            raise ReadingValidationError("record.categories_text must be a tuple of strings")
        if self.rule is not None and (not isinstance(self.rule, str) or not self.rule):
            raise ReadingValidationError("record.rule must be a non-empty string or null")
        if not isinstance(self.dates, tuple):
            raise ReadingValidationError("record.dates must be a tuple")
        for item in self.dates:
            _validate_event_time(item, "record.dates[]")
        if not isinstance(self.exdates, tuple):
            raise ReadingValidationError("record.exdates must be a tuple")
        for item in self.exdates:
            _validate_event_time(item, "record.exdates[]")
        if self.recurrence_id is not None:
            _validate_event_time(self.recurrence_id, "record.recurrence_id")
        if self.status not in VALID_STATUSES:
            raise ReadingValidationError("record.status is not valid")
        if self.licence is not None and not isinstance(self.licence, str):
            raise ReadingValidationError("record.licence must be a string or null")
        if self.text is not None and (not isinstance(self.text, str) or not self.text.strip()):
            raise ReadingValidationError("record.text must be a non-empty string or null")


@dataclass(frozen=True, slots=True)
class Reading:
    """The result of reading one fetched calendar file."""

    fetched_at: datetime
    address: str
    sha256: str | None
    state: State
    complete: bool = True
    records: tuple[EventRecord, ...] = ()
    notes: tuple[Note, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.fetched_at, datetime) or self.fetched_at.utcoffset() is None:
            raise ReadingValidationError("reading.fetched_at must be a timezone-aware datetime")
        if not isinstance(self.address, str):
            raise ReadingValidationError("reading.address must be a string")
        _validate_sha256(self.sha256)
        if self.state not in VALID_STATES:
            raise ReadingValidationError("reading.state is not valid")
        if not isinstance(self.complete, bool):
            raise ReadingValidationError("reading.complete must be a boolean")
        if not isinstance(self.records, tuple) or not all(
            isinstance(rec, EventRecord) for rec in self.records
        ):
            raise ReadingValidationError("reading.records must be a tuple of EventRecord")
        if not isinstance(self.notes, tuple) or not all(
            isinstance(note, Note) for note in self.notes
        ):
            raise ReadingValidationError("reading.notes must be a tuple of Note")


@dataclass(frozen=True, slots=True)
class FetchMeta:
    """Fetch metadata passed into the reader alongside a file."""

    fetched_at: datetime
    address: str
    sha256: str | None = None
    fetch_state: FetchState = "ok"

    def __post_init__(self) -> None:
        if not isinstance(self.fetched_at, datetime) or self.fetched_at.utcoffset() is None:
            raise OptionsError("fetch.fetched_at must be a timezone-aware datetime")
        if not isinstance(self.address, str):
            raise OptionsError("fetch.address must be a string")
        if self.sha256 is not None and not isinstance(self.sha256, str):
            raise OptionsError("fetch.sha256 must be a string or null")
        if self.fetch_state not in VALID_FETCH_STATES:
            raise OptionsError("fetch.state must be ok, refused, or unreachable")


@dataclass(frozen=True, slots=True)
class Quirks:
    """Per-source reader quirks, supplied by caller configuration."""

    utc_is_local: bool = False
    ignore_end: bool = False
    midnight_is_untimed: bool = False
    empty_page_text: str = ""
    refusal_texts: tuple[str, ...] = ()
    skip_titles: tuple[str, ...] = ()
    cancelled_prefixes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.utc_is_local, bool):
            raise OptionsError("quirks.utc_is_local must be a boolean")
        if not isinstance(self.ignore_end, bool):
            raise OptionsError("quirks.ignore_end must be a boolean")
        if not isinstance(self.midnight_is_untimed, bool):
            raise OptionsError("quirks.midnight_is_untimed must be a boolean")
        if not isinstance(self.empty_page_text, str):
            raise OptionsError("quirks.empty_page_text must be a string")
        for field_name, items in (
            ("refusal_texts", self.refusal_texts),
            ("skip_titles", self.skip_titles),
            ("cancelled_prefixes", self.cancelled_prefixes),
        ):
            if not isinstance(items, tuple) or not all(isinstance(x, str) for x in items):
                raise OptionsError(f"quirks.{field_name} must be a tuple of strings")


@dataclass(frozen=True, slots=True)
class ReadOptions:
    """Caller options passed to ``read_file`` or ``read_bytes``."""

    zone: str = "Europe/Berlin"
    country: str = "DE"
    quirks: Quirks = Quirks()
    rss_title_pattern: str | None = None
    max_bytes: int = DEFAULT_MAX_BYTES

    def __post_init__(self) -> None:
        if not isinstance(self.zone, str) or not self.zone:
            raise OptionsError("options.zone must be a non-empty IANA zone name")
        try:
            ZoneInfo(self.zone)
        except ZoneInfoNotFoundError, ValueError, OSError:
            raise OptionsError("options.zone is not a valid IANA zone") from None
        if not isinstance(self.country, str) or self.country not in phonenumbers.SUPPORTED_REGIONS:
            raise OptionsError("options.country must be a supported ISO 3166-1 alpha-2 code")
        if not isinstance(self.quirks, Quirks):
            raise OptionsError("options.quirks must be a Quirks instance")
        if self.rss_title_pattern is not None and not isinstance(self.rss_title_pattern, str):
            raise OptionsError("options.rss_title_pattern must be a string or null")
        if not _is_strict_int(self.max_bytes) or self.max_bytes < 0:
            raise OptionsError("options.max_bytes must be a non-negative integer")


from event_feeds.codec import (  # noqa: E402
    reading_from_dict,
    reading_from_json,
    reading_to_dict,
    reading_to_json,
)

__all__ = [
    "DEFAULT_MAX_BYTES",
    "VALID_FETCH_STATES",
    "VALID_FORMATS",
    "VALID_NOTE_CODES",
    "VALID_NOTE_FIELDS",
    "VALID_STATES",
    "VALID_STATUSES",
    "EventRecord",
    "EventTime",
    "FetchMeta",
    "FetchState",
    "FormatName",
    "LocalDateTime",
    "Note",
    "NoteCode",
    "NoteField",
    "Quirks",
    "ReadOptions",
    "Reading",
    "State",
    "Status",
    "reading_from_dict",
    "reading_from_json",
    "reading_to_dict",
    "reading_to_json",
]
