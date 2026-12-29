"""Data models and pure value helpers for :mod:`termine._release_compute`."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any

_COORD_QUANT = Decimal("0.000001")


@dataclass(frozen=True, slots=True)
class RawPlaceInfo:
    """Declared place row joined with optional locality slug and coordinates."""

    id: int
    name: str
    address: str | None
    village: str | None
    outside: bool
    lat: Decimal | None
    lon: Decimal | None


@dataclass(frozen=True, slots=True)
class RawEventRow:
    """Internal ``termine.event`` row with its leading source metadata."""

    id: int
    public_id: uuid.UUID
    title: str
    summary: str | None
    category: str
    organiser: str | None
    origin: str
    read_by_model: bool
    council_meeting: str | None
    corrected: tuple[str, ...]
    licence: str | None
    updated_at: datetime
    joined_into: int | None
    source_id: str
    source_url: str | None
    text: str | None = None
    text_updated_at: datetime | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RawOccurrenceRow:
    """Internal ``termine.occurrence`` row."""

    id: int
    event_id: int
    original_starts_on: date
    original_start_time: time | None
    starts_on: date
    starts_at: datetime | None
    ends_at: datetime | None
    ends_on: date | None
    status: str
    changed_at: datetime | None
    changed_from: Mapping[str, Any] | None


@dataclass(frozen=True, slots=True)
class PriorDateState:
    """Snapshot of a previously published occurrence for monotonic ``SEQUENCE`` and tombstones."""

    event_public_id: str
    slot_key: str
    feeds: tuple[str, ...]
    sequence: int
    fingerprint: tuple[Any, ...]
    updated_at: datetime | None = None
    text_updated_at: datetime | None = None
    regular: bool | None = None


@dataclass(frozen=True, slots=True)
class PriorTombstoneState:
    """Snapshot of a previously published feed tombstone."""

    feed_slug: str
    event_public_id: str
    slot_key: str
    shown_public_id: str
    sequence: int
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class PriorTextState:
    """Snapshot of a previously published event text for ``LAST-MODIFIED`` change detection."""

    event_public_id: str
    text: str
    source_id: str
    source_url: str
    licence: str | None


@dataclass(frozen=True, slots=True)
class PriorReleaseState:
    """Prior published snapshot state loaded for ``SEQUENCE``, feed re-entry and tombstones."""

    dates: Mapping[tuple[str, str], PriorDateState]
    tombstones: Mapping[tuple[str, str, str], PriorTombstoneState]
    max_sequence: Mapping[tuple[str, str], int]
    feeds_history: Mapping[tuple[str, str], frozenset[str]]
    texts: Mapping[str, PriorTextState]
    release_feeds: frozenset[str] | None = None
    all_feeds: Mapping[tuple[str, str], frozenset[str]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ComputedReleaseRows:
    """Computed rows for every ``published.termine_*`` table."""

    dates: tuple[tuple[Any, ...], ...]
    feeds: tuple[tuple[Any, ...], ...]
    sources: tuple[tuple[Any, ...], ...]
    redirects: tuple[tuple[Any, ...], ...]
    tombstones: tuple[tuple[Any, ...], ...]
    texts: tuple[tuple[Any, ...], ...] = ()
    tags: tuple[tuple[Any, ...], ...] = ()
    regular_events: int = 0
    regular_dates: int = 0


def make_slot_key(original_starts_on: date, original_start_time: time | None) -> str:
    """Format the non-null slot key ``YYYY-MM-DD`` or ``YYYY-MM-DDTHH:MM:SS``."""
    if original_start_time is None:
        return original_starts_on.isoformat()
    return f"{original_starts_on.isoformat()}T{original_start_time.strftime('%H:%M:%S')}"


def quantize_coord(value: float | Decimal | None) -> Decimal | None:
    """Round a WGS84 coordinate to 6 decimal places for ``numeric(9,6)``."""
    if value is None:
        return None
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(_COORD_QUANT)


def source_kind_for_format(fmt: str) -> str:
    """Map a calendar source's ``format`` to the OpenAPI ``Source.kind`` enum."""
    if fmt == "page":
        return "page"
    return "calendar"


def date_fingerprint(
    *,
    title: str,
    summary: str | None,
    starts_on: date,
    starts_at: datetime | None,
    ends_at: datetime | None,
    ends_on: date | None,
    status: str,
    place_name: str | None,
    place_address: str | None,
    place_village: str | None,
    place_outside: bool | None,
    place_lat: Decimal | None,
    place_lon: Decimal | None,
    category: str,
    organiser: str | None,
    source_url: str,
    licence: str | None,
    further_sources: Sequence[Mapping[str, str]] = (),
) -> tuple[Any, ...]:
    """Compute a comparable tuple of reader-visible fields that bump ``SEQUENCE`` on change."""
    further_key = tuple(
        (str(fs.get("id", "")), str(fs.get("name", "")), str(fs.get("url", "")))
        for fs in further_sources
    )
    return (
        title,
        summary,
        starts_on,
        starts_at.astimezone(UTC) if starts_at is not None else None,
        ends_at.astimezone(UTC) if ends_at is not None else None,
        ends_on,
        status,
        place_name,
        place_address,
        place_village,
        place_outside,
        place_lat,
        place_lon,
        category,
        organiser,
        source_url,
        licence,
        further_key,
    )
