"""Deterministic event identity, council meeting keys and content hashes.

Implements the calendar identity contract: ``event.public_id`` is a version 5
UUID derived solely from ``(source_id, record.event_key)`` so rebuilding an
empty database from the same readings reproduces every identifier identically.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date
from typing import Any

from event_feeds import EventRecord, EventTime, LocalDateTime

# Fixed RFC 4122 namespace UUID dedicated to calendar event public identifiers.
EVENT_PUBLIC_ID_NAMESPACE = uuid.UUID("7f3b6a4e-8d1c-4e2a-9b5f-2c1a8e4d6b30")

_ALLRIS_MEETING_RE = re.compile(r"^ALLRIS-Sitzung-(\d+)$")


def compute_public_id(source_id: str, event_key: str) -> uuid.UUID:
    """Compute the deterministic UUID v5 for an event founded by ``(source_id, event_key)``.

    Args:
        source_id: Stable calendar source identifier.
        event_key: ``record.event_key`` of the founding record.

    Returns:
        A version 5 UUID that survives database rebuilds and date moves.

    Raises:
        ValueError: If either argument is empty.
    """
    if not source_id or not source_id.strip():
        msg = "source_id must be a non-empty string"
        raise ValueError(msg)
    if not event_key or not event_key.strip():
        msg = "event_key must be a non-empty string"
        raise ValueError(msg)
    return uuid.uuid5(EVENT_PUBLIC_ID_NAMESPACE, f"{source_id}\x1f{event_key}")


def extract_council_meeting(event_key: str) -> str | None:
    """Return the numeric council meeting id from ``ALLRIS-Sitzung-<n>``, else ``None``."""
    match = _ALLRIS_MEETING_RE.fullmatch(event_key)
    return match.group(1) if match is not None else None


def encode_event_time(value: EventTime) -> str | dict[str, str]:
    """Encode a ``LocalDateTime`` or plain ``date`` into lossless JSON form."""
    if isinstance(value, LocalDateTime):
        return {"at": value.at.isoformat(), "zone": value.zone}
    if isinstance(value, date):
        return value.isoformat()
    msg = f"Unsupported event time value: {value!r}"
    raise TypeError(msg)


def build_starts_payload(record: EventRecord) -> dict[str, Any]:
    """Build the lossless JSONB payload stored in ``termine.source_record.starts``."""
    zone = record.start.zone if isinstance(record.start, LocalDateTime) else None
    return {
        "start": encode_event_time(record.start),
        "end": encode_event_time(record.end) if record.end is not None else None,
        "zone": zone,
        "rule": record.rule,
        "dates": [encode_event_time(item) for item in record.dates],
        "exdates": [encode_event_time(item) for item in record.exdates],
        "recurrence_id": (
            encode_event_time(record.recurrence_id) if record.recurrence_id is not None else None
        ),
    }


def compute_content_sha256(
    record: EventRecord,
    *,
    include_text: bool = False,
    text: str | None = None,
) -> str:
    """Compute a deterministic SHA-256 hex digest over the compared fields of ``record``.

    Excludes transport/fetch metadata such as ``DTSTAMP`` that changes on every
    export. When ``include_text`` is ``False`` (``texts = false`` on the source),
    the record's text never enters the hash.
    """
    canonical_payload: dict[str, Any] = {
        "title": record.title,
        "location_text": record.location_text,
        "url": record.url,
        "starts": build_starts_payload(record),
        "categories_text": list(record.categories_text),
        "status": record.status,
        "licence": record.licence,
    }
    if include_text and text is not None:
        canonical_payload["text"] = text
    encoded = json.dumps(
        canonical_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
