"""Read-only dataclasses for published calendar snapshots in :mod:`termine.answers`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from malenter.freeze import ReleaseRow


@dataclass(frozen=True, slots=True)
class PublishedDateRow:
    """One row read from ``published.termine_date``."""

    ars: str
    event_public_id: str
    slot_key: str
    original_starts_on: date
    original_start_time: time | None
    title: str
    summary: str | None
    starts_on: date
    starts_at: datetime | None
    ends_at: datetime | None
    ends_on: date | None
    series: bool
    status: str
    place_name: str | None
    place_address: str | None
    place_village: str | None
    place_outside: bool | None
    place_lat: Decimal | None
    place_lon: Decimal | None
    category: str
    organiser: str | None
    feeds: tuple[str, ...]
    source_id: str
    source_name: str
    source_url: str
    further_sources: tuple[dict[str, str], ...]
    change: dict[str, Any] | None
    corrected: tuple[str, ...]
    read_by_model: bool
    licence: str | None
    council_meeting_source: str | None
    council_meeting_number: str | None
    sequence: int
    updated_at: datetime
    text_updated_at: datetime | None = None
    tags: tuple[str, ...] = ()
    regular: bool | None = None


@dataclass(frozen=True, slots=True)
class PublishedFeedRow:
    """One row read from ``published.termine_feed``."""

    ars: str
    position: int
    slug: str
    title_de: str
    title_en: str
    description_de: str
    description_en: str
    feed_group: str
    ics_url: str
    rss_url: str
    ahead: int


@dataclass(frozen=True, slots=True)
class PublishedSourceRow:
    """One row read from ``published.termine_source``."""

    ars: str
    source_id: str
    name: str
    homepage: str
    kind: str
    licence: str | None
    terms_de: str
    terms_en: str
    last_good_reading: datetime | None
    stale: bool
    ahead: int


@dataclass(frozen=True, slots=True)
class PublishedRedirectRow:
    """One row read from ``published.termine_redirect``."""

    ars: str
    joined_public_id: str
    shown_public_id: str
    source_id: str


@dataclass(frozen=True, slots=True)
class PublishedTombstoneRow:
    """One row read from ``published.termine_feed_tombstone``."""

    ars: str
    feed_slug: str
    event_public_id: str
    slot_key: str
    original_starts_on: date
    original_start_time: time | None
    starts_on: date
    starts_at: datetime | None
    ends_at: datetime | None
    ends_on: date | None
    series: bool
    title: str
    shown_public_id: str
    source_id: str
    source_name: str
    source_url: str
    sequence: int
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class PublishedTextRow:
    """One row read from ``published.termine_text``."""

    ars: str
    event_public_id: str
    text: str
    source_id: str
    source_name: str
    source_url: str
    licence: str | None


@dataclass(frozen=True, slots=True)
class PublishedTagRow:
    """One row read from ``published.termine_tag``."""

    ars: str
    position: int
    slug: str
    name_de: str
    name_en: str


@dataclass(frozen=True)
class PublishedTermineRelease:
    """Complete published calendar snapshot loaded strictly from ``published.*``."""

    release: ReleaseRow
    dates: tuple[PublishedDateRow, ...]
    feeds: tuple[PublishedFeedRow, ...]
    sources: tuple[PublishedSourceRow, ...]
    redirects: tuple[PublishedRedirectRow, ...]
    tombstones: tuple[PublishedTombstoneRow, ...]
    texts: tuple[PublishedTextRow, ...] = ()
    tags: tuple[PublishedTagRow, ...] = ()

    @property
    def portal_site(self) -> str:
        """Return portal origin derived from ``published.termine_feed.ics_url``."""
        for feed in self.feeds:
            parts = urlsplit(feed.ics_url)
            if parts.scheme and parts.netloc:
                return f"{parts.scheme}://{parts.netloc}"
        msg = "Cannot derive portal_site: release contains no feed with a valid ics_url"
        raise ValueError(msg)

    @property
    def portal_domain(self) -> str:
        """Return portal hostname derived from ``portal_site``."""
        host = urlsplit(self.portal_site).hostname
        if not host:
            msg = f"Portal site {self.portal_site!r} has no hostname"
            raise ValueError(msg)
        return host.lower()
