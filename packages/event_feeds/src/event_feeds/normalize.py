"""Shared normalisation, contact stripping, quirk application, and key helpers."""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import replace
from datetime import UTC
from urllib.parse import urlsplit

from event_feeds.contacts import key_has_contact, strip_contacts, url_has_contact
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
from event_feeds.times import event_time_date_iso

_WS_RE = re.compile(r"\s+")
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")
_XML10_FORBIDDEN_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")
_JSON_UNICODE_ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})")
_MAX_INT_DIGITS = 18
MAX_TEXT_LENGTH = 2000
MAX_URL_LENGTH = 2000


def sanitize_surrogates(
    text: str,
    *,
    record_idx: int | None,
    field: NoteField,
    notes: list[Note],
) -> str:
    """Replace lone UTF-16 surrogates with U+FFFD and record a note."""
    if _SURROGATE_RE.search(text) is None:
        return text
    notes.append(Note(code="surrogate_replaced", record=record_idx, field=field))
    return _SURROGATE_RE.sub("\ufffd", text)


def collapse_whitespace(text: str | None) -> str | None:
    """Strip XML 1.0 forbidden characters, collapse internal whitespace, and strip ends."""
    if text is None:
        return None
    cleaned = _WS_RE.sub(" ", _XML10_FORBIDDEN_RE.sub("", text)).strip()
    return cleaned or None


def _truncate_text(
    text: str,
    *,
    record_idx: int,
    field: NoteField,
    notes: list[Note],
) -> tuple[str, bool]:
    if len(text) <= MAX_TEXT_LENGTH:
        return text, False
    notes.append(Note(code="text_truncated", record=record_idx, field=field))
    return text[:MAX_TEXT_LENGTH].rstrip(), True


def clean_text_field(
    raw: str | None,
    *,
    record_idx: int,
    field: NoteField,
    notes: list[Note],
    strip_contact: bool = True,
    country: str = "DE",
) -> str | None:
    """Sanitise surrogates, decode entities once, truncate, and strip contacts."""
    if raw is None:
        return None
    safe = sanitize_surrogates(raw, record_idx=record_idx, field=field, notes=notes)
    if field in ("title", "location_text", "categories_text"):
        safe = html.unescape(safe)
    collapsed = collapse_whitespace(safe)
    if collapsed is None:
        return None
    bounded, _ = _truncate_text(collapsed, record_idx=record_idx, field=field, notes=notes)
    if not bounded:
        return None
    if not strip_contact:
        return bounded
    cleaned, removed = strip_contacts(bounded, country=country)
    if removed:
        notes.append(Note(code="contact_removed", record=record_idx, field=field))
    return cleaned


def clean_location_parts(
    raw_parts: list[str],
    *,
    record_idx: int,
    notes: list[Note],
    strip_contact: bool = True,
    country: str = "DE",
) -> str | None:
    """Sanitise, decode entities once, truncate, and strip contacts from location parts."""
    cleaned_parts: list[str] = []
    any_contact = False
    any_truncated = False
    for raw in raw_parts:
        safe = sanitize_surrogates(raw, record_idx=record_idx, field="location_text", notes=notes)
        decoded = html.unescape(safe)
        collapsed = collapse_whitespace(decoded)
        if not collapsed:
            continue
        if len(collapsed) > MAX_TEXT_LENGTH:
            collapsed = collapsed[:MAX_TEXT_LENGTH].rstrip()
            any_truncated = True
        if not collapsed:
            continue
        if strip_contact:
            part, removed = strip_contacts(collapsed, country=country)
            if removed:
                any_contact = True
        else:
            part = collapsed
        if part and part not in cleaned_parts:
            cleaned_parts.append(part)
    joined = ", ".join(cleaned_parts) if cleaned_parts else None
    if joined is not None and len(joined) > MAX_TEXT_LENGTH:
        joined = joined[:MAX_TEXT_LENGTH].rstrip() or None
        any_truncated = True
    if any_truncated:
        notes.append(Note(code="text_truncated", record=record_idx, field="location_text"))
    if any_contact:
        notes.append(Note(code="contact_removed", record=record_idx, field="location_text"))
    return joined


def clean_source_key(
    raw: str | None,
    *,
    allow_uid_at_host: bool,
    record_idx: int,
    notes: list[Note],
    country: str = "DE",
) -> str | None:
    """Sanitise a source identifier without searching inside it for contacts.

    Refuses only ``mailto:``, ``tel:``, a value that is as a whole a mail
    address (outside an iCalendar ``UID``), or a value that is as a whole a
    phone number written with ``+`` or separators other than ``-``.
    """
    if raw is None:
        return None
    safe = sanitize_surrogates(raw, record_idx=record_idx, field="key", notes=notes)
    cleaned = collapse_whitespace(safe)
    if cleaned is None:
        return None
    if key_has_contact(cleaned, allow_uid_at_host=allow_uid_at_host, country=country):
        notes.append(Note(code="contact_removed", record=record_idx, field="key"))
        return None
    return cleaned


def normalize_for_key(title: str) -> str:
    """Normalise a title for fallback key derivation and title matching."""
    nfkc = unicodedata.normalize("NFKC", title)
    return _WS_RE.sub(" ", nfkc).strip().casefold()


def make_fallback_key(title: str, start: EventTime) -> str:
    """Build a deterministic fallback key from normalised title and start date."""
    return f"{normalize_for_key(title)}|{event_time_date_iso(start)}"


def clean_categories(
    raw_values: list[str],
    *,
    record_idx: int,
    notes: list[Note],
    country: str = "DE",
) -> tuple[str, ...]:
    """Sanitise surrogates, decode entities once, truncate, strip contacts, and deduplicate."""
    seen: set[str] = set()
    result: list[str] = []
    any_contact = False
    any_truncated = False
    for item in raw_values:
        safe = sanitize_surrogates(
            item, record_idx=record_idx, field="categories_text", notes=notes
        )
        decoded = html.unescape(safe)
        collapsed = collapse_whitespace(decoded)
        if not collapsed:
            continue
        if len(collapsed) > MAX_TEXT_LENGTH:
            collapsed = collapsed[:MAX_TEXT_LENGTH].rstrip()
            any_truncated = True
        if not collapsed:
            continue
        cleaned, removed = strip_contacts(collapsed, country=country)
        if removed:
            any_contact = True
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    if any_truncated:
        notes.append(Note(code="text_truncated", record=record_idx, field="categories_text"))
    if any_contact:
        notes.append(Note(code="contact_removed", record=record_idx, field="categories_text"))
    return tuple(result)


def clean_url(
    raw: str | None,
    *,
    record_idx: int,
    notes: list[Note],
    country: str = "DE",
) -> str | None:
    """Accept only valid ``http``/``https`` URLs free of contacts/credentials."""
    if raw is None:
        return None
    safe = sanitize_surrogates(raw, record_idx=record_idx, field="url", notes=notes)
    cleaned = collapse_whitespace(safe)
    if cleaned is None:
        return None
    if len(cleaned) > MAX_URL_LENGTH:
        notes.append(Note(code="invalid_url", record=record_idx, field="url"))
        return None
    try:
        parts = urlsplit(cleaned)
        scheme = parts.scheme.lower()
        hostname = parts.hostname
        _ = parts.port
        username = parts.username
    except ValueError:
        notes.append(Note(code="invalid_url", record=record_idx, field="url"))
        return None

    if scheme in {"mailto", "tel"}:
        notes.append(Note(code="contact_removed", record=record_idx, field="url"))
        return None

    if scheme not in {"http", "https"} or not parts.netloc or not hostname or username is not None:
        notes.append(Note(code="invalid_url", record=record_idx, field="url"))
        return None

    if url_has_contact(cleaned, country=country):
        notes.append(Note(code="contact_removed", record=record_idx, field="url"))
        return None

    return cleaned


def apply_title_quirks(
    raw_title: str | None,
    *,
    status: Status,
    quirks: Quirks,
    record_idx: int,
    notes: list[Note],
    country: str = "DE",
) -> tuple[str | None, Status, bool]:
    """Sanitise title, decode entities once, apply quirks, truncate, and strip contacts.

    Returns:
        ``(cleaned_title, final_status, skipped_by_quirk)``.
    """
    if raw_title is None:
        notes.append(Note(code="missing_title", record=record_idx, field="title"))
        return None, status, False

    safe = sanitize_surrogates(raw_title, record_idx=record_idx, field="title", notes=notes)
    decoded = html.unescape(safe)
    title = collapse_whitespace(decoded)
    if title is None:
        notes.append(Note(code="missing_title", record=record_idx, field="title"))
        return None, status, False

    skip_set = {normalize_for_key(item) for item in quirks.skip_titles if item.strip()}
    if skip_set and normalize_for_key(title) in skip_set:
        return None, status, True

    final_status = status
    title_cf = title.casefold()
    for prefix in quirks.cancelled_prefixes:
        if not prefix:
            continue
        if title_cf.startswith(prefix.casefold()):
            stripped = collapse_whitespace(title[len(prefix) :])
            notes.append(Note(code="cancelled_prefix_stripped", record=record_idx, field="title"))
            final_status = "cancelled"
            if stripped is None:
                notes.append(Note(code="missing_title", record=record_idx, field="title"))
                return None, final_status, False
            title = stripped
            break

    title, _ = _truncate_text(title, record_idx=record_idx, field="title", notes=notes)
    if not title:
        notes.append(Note(code="missing_title", record=record_idx, field="title"))
        return None, final_status, False

    cleaned_title, contact_removed = strip_contacts(title, country=country)
    if contact_removed:
        notes.append(Note(code="contact_removed", record=record_idx, field="title"))
    if cleaned_title is None:
        notes.append(Note(code="missing_title", record=record_idx, field="title"))
        return None, final_status, False

    if skip_set and normalize_for_key(cleaned_title) in skip_set:
        return None, final_status, True

    return cleaned_title, final_status, False


def _ends_before_start(record: EventRecord) -> bool:
    start, end = record.start, record.end
    if end is None:
        return False
    if isinstance(start, LocalDateTime) and isinstance(end, LocalDateTime):
        return end.at.astimezone(UTC) < start.at.astimezone(UTC)
    return event_time_date_iso(end) < event_time_date_iso(start)


def finalize_records(
    indexed_records: list[tuple[int, EventRecord]],
    notes: list[Note],
) -> tuple[tuple[EventRecord, ...], tuple[Note, ...]]:
    """Drop ends before their start and detect duplicate keys, keeping every record."""
    seen: set[str] = set()
    out: list[EventRecord] = []
    for source_idx, rec in indexed_records:
        if rec.key in seen:
            notes.append(Note(code="duplicate_key", record=source_idx, field="key"))
        else:
            seen.add(rec.key)
        if _ends_before_start(rec):
            notes.append(Note(code="invalid_end", record=source_idx, field="end"))
            rec = replace(rec, end=None)
        out.append(rec)
    return tuple(out), tuple(notes)


def compute_calendar_state(
    records: tuple[EventRecord, ...],
    *,
    raw_event_count: int,
    skipped_by_quirk_count: int,
) -> State:
    """Return ``ok``, ``empty``, or ``unreadable`` for a valid calendar container."""
    if records:
        return "ok"
    if raw_event_count == 0 or raw_event_count == skipped_by_quirk_count:
        return "empty"
    return "unreadable"


def parse_int_count(value: object) -> int | None:
    """Parse a non-negative integer count from an int or ASCII decimal string (L4, L7)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str):
        cleaned = value.strip()
        if (
            cleaned
            and len(cleaned) <= _MAX_INT_DIGITS
            and cleaned.isascii()
            and cleaned.isdecimal()
        ):
            return int(cleaned)
    return None


def _decode_json_unicode_escapes(text: str) -> str:
    if "\\u" not in text:
        return text

    def _replace(match: re.Match[str]) -> str:
        code = int(match.group(1), 16)
        if 0xD800 <= code <= 0xDFFF:
            return match.group(0)
        return chr(code)

    return _JSON_UNICODE_ESCAPE_RE.sub(_replace, text)


def _marker_views(text: str) -> tuple[str, ...]:
    views = [text]
    if "&" in text:
        unescaped = html.unescape(text)
        if unescaped != text:
            views.append(unescaped)
    if "\\u" in text:
        decoded_json = _decode_json_unicode_escapes(text)
        if decoded_json != text:
            views.append(decoded_json)
    return tuple(_WS_RE.sub(" ", view) for view in views)


def has_refusal_marker(text: str, quirks: Quirks) -> bool:
    """Return True if any non-empty refusal marker appears in ``text`` (L6)."""
    if not quirks.refusal_texts:
        return False
    views = _marker_views(text)
    markers = [collapse_whitespace(marker) for marker in quirks.refusal_texts]
    return any(marker and any(marker in view for view in views) for marker in markers)


def has_empty_marker(text: str, quirks: Quirks) -> bool:
    """Return True if a configured ``empty_page_text`` appears in ``text`` (L6)."""
    marker = collapse_whitespace(quirks.empty_page_text)
    return marker is not None and any(marker in view for view in _marker_views(text))


def decode_for_scan(data: bytes) -> str:
    """Decode bytes lossily for refusal/empty marker scanning without raising."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")
