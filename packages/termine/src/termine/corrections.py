"""Editorial corrections on ``termine.event`` that survive subsequent source readings.

What a source says lives in ``termine.source_record`` and is never edited by
hand. A correction updates ``termine.event``, records the corrected field name
in ``termine.event.corrected`` and updates ``termine.event.updated_at`` so later
readings from the source leave corrected fields intact.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg

CORRECTABLE_EVENT_FIELDS: frozenset[str] = frozenset(
    {"title", "summary", "category", "organiser_id", "place_id", "licence"}
)


class _UnsetType:
    """Sentinel distinguishing an omitted argument from an explicit ``None``."""


_UNSET = _UnsetType()


class CorrectionError(ValueError):
    """Raised when an event correction cannot be applied."""


@dataclass(frozen=True, slots=True)
class CorrectedEvent:
    """Snapshot of a ``termine.event`` row after applying or clearing a correction."""

    id: int
    public_id: uuid.UUID
    title: str
    summary: str | None
    category: str
    organiser_id: int | None
    place_id: int | None
    licence: str | None
    corrected: tuple[str, ...]
    updated_at: datetime


def _ensure_aware(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None or value.utcoffset() is None:
        msg = "corrected_at / updated_at must be a timezone-aware datetime"
        raise CorrectionError(msg)
    return value


def correct_event(
    conn: psycopg.Connection[Any],
    public_id: uuid.UUID | str,
    *,
    corrected_at: datetime | None = None,
    title: str | _UnsetType = _UNSET,
    summary: str | _UnsetType | None = _UNSET,
    category: str | _UnsetType = _UNSET,
    organiser_id: int | _UnsetType | None = _UNSET,
    place_id: int | _UnsetType | None = _UNSET,
    licence: str | _UnsetType | None = _UNSET,
) -> CorrectedEvent:
    """Set one or more fields of ``termine.event`` against its leading source.

    ``termine.source_record`` is never touched. Each updated field name is
    recorded in ``termine.event.corrected`` so subsequent readings from the
    source preserve the correction.
    """
    event_uuid = uuid.UUID(public_id) if isinstance(public_id, str) else public_id
    when = _ensure_aware(corrected_at)

    updates: dict[str, Any] = {}
    if not isinstance(title, _UnsetType):
        if not isinstance(title, str) or not title.strip():
            msg = "corrected title must be a non-empty string"
            raise CorrectionError(msg)
        updates["title"] = title.strip()
    if not isinstance(summary, _UnsetType):
        if summary is not None and (not isinstance(summary, str) or not summary.strip()):
            msg = "corrected summary must be None or a non-empty string"
            raise CorrectionError(msg)
        updates["summary"] = summary.strip() if isinstance(summary, str) else None
    if not isinstance(category, _UnsetType):
        if not isinstance(category, str) or not category.strip():
            msg = "corrected category must be a non-empty string"
            raise CorrectionError(msg)
        updates["category"] = category.strip()
    if not isinstance(organiser_id, _UnsetType):
        updates["organiser_id"] = organiser_id
    if not isinstance(place_id, _UnsetType):
        updates["place_id"] = place_id
    if not isinstance(licence, _UnsetType):
        if licence is not None and (not isinstance(licence, str) or not licence.strip()):
            msg = "corrected licence must be None or a non-empty string"
            raise CorrectionError(msg)
        updates["licence"] = licence.strip() if isinstance(licence, str) else None

    if not updates:
        msg = "at least one field must be supplied to correct_event"
        raise CorrectionError(msg)

    with conn.transaction(), conn.cursor() as cur:
        row = cur.execute(
            """
            SELECT id, title, summary, category, organiser_id, place_id, licence, corrected
            FROM termine.event
            WHERE public_id = %s
            """,
            (event_uuid,),
        ).fetchone()
        if row is None:
            msg = f"Event not found for public_id {event_uuid}"
            raise CorrectionError(msg)

        event_id = int(row[0])
        new_title = updates.get("title", row[1])
        new_summary = updates.get("summary", row[2])
        new_category = updates.get("category", row[3])
        new_organiser_id = updates.get("organiser_id", row[4])
        new_place_id = updates.get("place_id", row[5])
        new_licence = updates.get("licence", row[6])
        existing_corrected = set(row[7] or ())
        new_corrected = sorted(existing_corrected | set(updates))

        cur.execute(
            """
            UPDATE termine.event
            SET title = %s,
                summary = %s,
                category = %s,
                organiser_id = %s,
                place_id = %s,
                licence = %s,
                corrected = %s,
                updated_at = %s
            WHERE id = %s
            """,
            (
                new_title,
                new_summary,
                new_category,
                new_organiser_id,
                new_place_id,
                new_licence,
                new_corrected,
                when,
                event_id,
            ),
        )

    return CorrectedEvent(
        id=event_id,
        public_id=event_uuid,
        title=str(new_title),
        summary=str(new_summary) if new_summary is not None else None,
        category=str(new_category),
        organiser_id=int(new_organiser_id) if new_organiser_id is not None else None,
        place_id=int(new_place_id) if new_place_id is not None else None,
        licence=str(new_licence) if new_licence is not None else None,
        corrected=tuple(new_corrected),
        updated_at=when,
    )


def clear_event_correction(
    conn: psycopg.Connection[Any],
    public_id: uuid.UUID | str,
    fields: Iterable[str],
    *,
    updated_at: datetime | None = None,
) -> tuple[str, ...]:
    """Remove ``fields`` from ``termine.event.corrected`` so future readings may update them."""
    field_set = set(fields)
    unknown = sorted(field_set - CORRECTABLE_EVENT_FIELDS)
    if unknown:
        allowed = ", ".join(sorted(CORRECTABLE_EVENT_FIELDS))
        msg = f"unknown correctable field {unknown[0]!r} (allowed: {allowed})"
        raise CorrectionError(msg)
    event_uuid = uuid.UUID(public_id) if isinstance(public_id, str) else public_id
    when = _ensure_aware(updated_at)

    with conn.transaction(), conn.cursor() as cur:
        row = cur.execute(
            "SELECT id, corrected FROM termine.event WHERE public_id = %s",
            (event_uuid,),
        ).fetchone()
        if row is None:
            msg = f"Event not found for public_id {event_uuid}"
            raise CorrectionError(msg)
        event_id = int(row[0])
        remaining = sorted(set(row[1] or ()) - field_set)
        cur.execute(
            "UPDATE termine.event SET corrected = %s, updated_at = %s WHERE id = %s",
            (remaining, when, event_id),
        )
    return tuple(remaining)
