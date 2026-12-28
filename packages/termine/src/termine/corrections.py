"""Editorial corrections on ``termine.event`` that survive subsequent source readings.

What a source says lives in ``termine.source_record`` and is never edited by
hand. A correction updates ``termine.event``, records the corrected field name
in ``termine.event.corrected`` and updates ``termine.event.updated_at`` so later
readings from the source leave corrected fields intact.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg

from termine.tags import TagsCatalog

_TAG_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

CORRECTABLE_EVENT_FIELDS: frozenset[str] = frozenset(
    {"title", "summary", "category", "organiser_id", "place_id", "licence", "tags"}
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
    tags: tuple[str, ...] = ()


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
    tags: Sequence[str] | _UnsetType = _UNSET,
    tags_catalog: TagsCatalog | None = None,
) -> CorrectedEvent:
    """Set one or more fields of ``termine.event`` against its leading source.

    ``termine.source_record`` is never touched. Each updated field name is
    recorded in ``termine.event.corrected`` so subsequent readings from the
    source preserve the correction. Changing only ``tags`` leaves
    ``termine.event.updated_at`` untouched so subscriber ``LAST-MODIFIED`` and
    ``SEQUENCE`` stay unchanged.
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
    if not isinstance(tags, _UnsetType):
        if isinstance(tags, (str, bytes)) or not isinstance(tags, Sequence):
            msg = "corrected tags must be a sequence of tag slugs"
            raise CorrectionError(msg)
        cleaned_tags: list[str] = []
        for raw_slug in tags:
            if not isinstance(raw_slug, str) or _TAG_SLUG_RE.fullmatch(raw_slug.strip()) is None:
                msg = f"corrected tag must be a valid slug, got {raw_slug!r}"
                raise CorrectionError(msg)
            cleaned_tags.append(raw_slug.strip())
        if tags_catalog is not None:
            undeclared = [s for s in cleaned_tags if s not in tags_catalog.slugs]
            if undeclared:
                allowed = ", ".join(sorted(tags_catalog.slugs))
                msg = (
                    f"corrected tag {undeclared[0]!r} is not declared in "
                    f"{tags_catalog.path} (declared: {allowed})"
                )
                raise CorrectionError(msg)
            updates["tags"] = list(tags_catalog.order_slugs(cleaned_tags))
        else:
            updates["tags"] = list(dict.fromkeys(cleaned_tags))

    if not updates:
        msg = "at least one field must be supplied to correct_event"
        raise CorrectionError(msg)

    non_tag_update = any(key != "tags" for key in updates)

    with conn.transaction(), conn.cursor() as cur:
        row = cur.execute(
            """
            SELECT id, title, summary, category, organiser_id, place_id, licence,
                   corrected, updated_at, tags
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
        existing_updated_at: datetime = row[8]
        existing_tags = [str(t) for t in (row[9] or ())]
        new_tags = updates.get("tags", existing_tags)
        effective_updated_at = when if non_tag_update else existing_updated_at

        cur.execute(
            """
            UPDATE termine.event
            SET title = %s,
                summary = %s,
                category = %s,
                organiser_id = %s,
                place_id = %s,
                licence = %s,
                tags = %s,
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
                new_tags,
                new_corrected,
                effective_updated_at,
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
        updated_at=effective_updated_at,
        tags=tuple(str(t) for t in new_tags),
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
    non_tag_clear = any(f != "tags" for f in field_set)

    with conn.transaction(), conn.cursor() as cur:
        row = cur.execute(
            "SELECT id, corrected, updated_at FROM termine.event WHERE public_id = %s",
            (event_uuid,),
        ).fetchone()
        if row is None:
            msg = f"Event not found for public_id {event_uuid}"
            raise CorrectionError(msg)
        event_id = int(row[0])
        remaining = sorted(set(row[1] or ()) - field_set)
        effective_updated_at = when if non_tag_clear else row[2]
        cur.execute(
            "UPDATE termine.event SET corrected = %s, updated_at = %s WHERE id = %s",
            (remaining, effective_updated_at, event_id),
        )
    return tuple(remaining)
