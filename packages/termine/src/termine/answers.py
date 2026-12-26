"""Read-only calendar API answers reading exclusively from ``published.*``.

Compatible with the ``malenter_api`` PostgreSQL role (which has ``SELECT`` on
``published.*`` and zero access to ``termine.*`` or ``core.*``). Knows no
municipality.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

import psycopg

from malenter.freeze import ProblemError, ReleaseRow, format_iso_utc, load_published_release_row
from termine._release_db import (
    DATASET_ID,
    SELECT_PUBLISHED_DATE_BY_START_SQL,
    SELECT_PUBLISHED_FEED_SQL,
    SELECT_PUBLISHED_REDIRECT_SQL,
    SELECT_PUBLISHED_SOURCE_SQL,
    SELECT_PUBLISHED_TOMBSTONE_SQL,
)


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


@dataclass(frozen=True)
class PublishedTermineRelease:
    """Complete published calendar snapshot loaded strictly from ``published.*``."""

    release: ReleaseRow
    dates: tuple[PublishedDateRow, ...]
    feeds: tuple[PublishedFeedRow, ...]
    sources: tuple[PublishedSourceRow, ...]
    redirects: tuple[PublishedRedirectRow, ...]
    tombstones: tuple[PublishedTombstoneRow, ...]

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


def _parse_time_str(raw: Any) -> time | None:
    if raw is None:
        return None
    if isinstance(raw, time):
        return raw
    return time.fromisoformat(str(raw))


def _parse_json(raw: Any) -> Any:
    if raw is None:
        return None
    if isinstance(raw, str):
        return json.loads(raw)
    return raw


def _load_release_row_for_ars(
    cur: psycopg.Cursor[Any],
    release: str,
    ars: str,
) -> ReleaseRow:
    if release == "latest":
        row = cur.execute(
            "SELECT release_id, dataset_id, label, released_at, licence, ars, area_name, note "
            "FROM published.release WHERE dataset_id = %s AND ars = %s "
            "ORDER BY released_at DESC, release_id DESC LIMIT 1",
            (DATASET_ID, ars),
        ).fetchone()
    else:
        row = cur.execute(
            "SELECT release_id, dataset_id, label, released_at, licence, ars, area_name, note "
            "FROM published.release WHERE dataset_id = %s AND ars = %s AND label = %s",
            (DATASET_ID, ars, release),
        ).fetchone()
    if row is None:
        avail = cur.execute(
            "SELECT label FROM published.release WHERE dataset_id = %s AND ars = %s "
            "ORDER BY released_at DESC, release_id DESC",
            (DATASET_ID, ars),
        ).fetchall()
        allowed = tuple(str(r[0]) for r in avail)
        detail = (
            f"No release is available for dataset {DATASET_ID!r} (ars={ars})."
            if release == "latest"
            else f"No release {release!r} exists for dataset {DATASET_ID!r} (ars={ars})."
        )
        raise ProblemError(
            code="unknown_release",
            title="Unknown release",
            detail=detail,
            allowed=allowed,
        )
    return ReleaseRow(
        release_id=int(row[0]),
        dataset_id=str(row[1]),
        label=str(row[2]),
        released_at=row[3],
        licence=str(row[4]),
        ars=str(row[5]).strip(),
        area_name=str(row[6]),
        note=None if row[7] is None else str(row[7]),
    )


def load_release(
    connection: psycopg.Connection[Any],
    release: str = "latest",
    *,
    ars: str | None = None,
) -> PublishedTermineRelease:
    """Load one published calendar release reading exclusively from ``published.*``."""
    with connection.cursor() as cur:
        rel_row = (
            _load_release_row_for_ars(cur, release, ars)
            if ars is not None
            else load_published_release_row(cur, DATASET_ID, release)
        )

        raw_dates = cur.execute(
            SELECT_PUBLISHED_DATE_BY_START_SQL,
            (rel_row.release_id,),
        ).fetchall()
        dates = tuple(
            PublishedDateRow(
                ars=str(r[0]).strip(),
                event_public_id=str(r[1]),
                slot_key=str(r[2]),
                original_starts_on=r[3],
                original_start_time=_parse_time_str(r[4]),
                title=str(r[5]),
                summary=None if r[6] is None else str(r[6]),
                starts_on=r[7],
                starts_at=r[8],
                ends_at=r[9],
                ends_on=r[10],
                series=bool(r[11]),
                status=str(r[12]),
                place_name=None if r[13] is None else str(r[13]),
                place_address=None if r[14] is None else str(r[14]),
                place_village=None if r[15] is None else str(r[15]),
                place_outside=None if r[16] is None else bool(r[16]),
                place_lat=None if r[17] is None else Decimal(str(r[17])),
                place_lon=None if r[18] is None else Decimal(str(r[18])),
                category=str(r[19]),
                organiser=None if r[20] is None else str(r[20]),
                feeds=tuple(str(f) for f in (r[21] or ())),
                source_id=str(r[22]),
                source_name=str(r[23]),
                source_url=str(r[24]),
                further_sources=tuple(_parse_json(r[25]) or ()),
                change=_parse_json(r[26]),
                corrected=tuple(str(c) for c in (r[27] or ())),
                read_by_model=bool(r[28]),
                licence=None if r[29] is None else str(r[29]),
                council_meeting_source=None if r[30] is None else str(r[30]),
                council_meeting_number=None if r[31] is None else str(r[31]),
                sequence=int(r[32]),
                updated_at=r[33],
            )
            for r in raw_dates
        )

        raw_feeds = cur.execute(
            SELECT_PUBLISHED_FEED_SQL,
            (rel_row.release_id,),
        ).fetchall()
        feeds = tuple(
            PublishedFeedRow(
                ars=str(r[0]).strip(),
                position=int(r[1]),
                slug=str(r[2]),
                title_de=str(r[3]),
                title_en=str(r[4]),
                description_de=str(r[5]),
                description_en=str(r[6]),
                feed_group=str(r[7]),
                ics_url=str(r[8]),
                rss_url=str(r[9]),
                ahead=int(r[10]),
            )
            for r in raw_feeds
        )

        raw_sources = cur.execute(
            SELECT_PUBLISHED_SOURCE_SQL,
            (rel_row.release_id,),
        ).fetchall()
        sources = tuple(
            PublishedSourceRow(
                ars=str(r[0]).strip(),
                source_id=str(r[1]),
                name=str(r[2]),
                homepage=str(r[3]),
                kind=str(r[4]),
                licence=None if r[5] is None else str(r[5]),
                terms_de=str(r[6]),
                terms_en=str(r[7]),
                last_good_reading=r[8],
                stale=bool(r[9]),
                ahead=int(r[10]),
            )
            for r in raw_sources
        )

        raw_redirects = cur.execute(
            SELECT_PUBLISHED_REDIRECT_SQL,
            (rel_row.release_id,),
        ).fetchall()
        redirects = tuple(
            PublishedRedirectRow(
                ars=str(r[0]).strip(),
                joined_public_id=str(r[1]),
                shown_public_id=str(r[2]),
                source_id=str(r[3]),
            )
            for r in raw_redirects
        )

        raw_tombstones = cur.execute(
            SELECT_PUBLISHED_TOMBSTONE_SQL,
            (rel_row.release_id,),
        ).fetchall()
        tombstones = tuple(
            PublishedTombstoneRow(
                ars=str(r[0]).strip(),
                feed_slug=str(r[1]),
                event_public_id=str(r[2]),
                slot_key=str(r[3]),
                original_starts_on=r[4],
                original_start_time=_parse_time_str(r[5]),
                starts_on=r[6],
                starts_at=r[7],
                ends_at=r[8],
                ends_on=r[9],
                series=bool(r[10]),
                title=str(r[11]),
                shown_public_id=str(r[12]),
                source_id=str(r[13]),
                source_name=str(r[14]),
                source_url=str(r[15]),
                sequence=int(r[16]),
                updated_at=r[17],
            )
            for r in raw_tombstones
        )

    return PublishedTermineRelease(
        release=rel_row,
        dates=dates,
        feeds=feeds,
        sources=sources,
        redirects=redirects,
        tombstones=tombstones,
    )


def load_previously_published_paths(
    connection: psycopg.Connection[Any],
    *,
    ars: str,
    current_release_id: int,
) -> frozenset[str]:
    """Return contract-owned paths produced by the immediately preceding release of ``ars``.

    Reads exclusively from ``published.release`` and ``published.termine_*`` under
    ``malenter_api`` rights so ``termine publish`` can delete retracted events and
    removed feeds without a local state file, while keeping the deletion probe set
    bounded to one prior release rather than every historical release ever made.
    """
    with connection.cursor() as cur:
        prev_row = cur.execute(
            "SELECT release_id FROM published.release "
            "WHERE dataset_id = %s AND ars = %s AND release_id <> %s "
            "ORDER BY released_at DESC, release_id DESC LIMIT 1",
            (DATASET_ID, ars, current_release_id),
        ).fetchone()
        if prev_row is None:
            return frozenset()
        prev_release_id = int(prev_row[0])

        paths: set[str] = set()
        for (slug,) in cur.execute(
            "SELECT DISTINCT slug FROM published.termine_feed WHERE release_id = %s",
            (prev_release_id,),
        ).fetchall():
            paths.add(f"abo/{slug}.ics")
            paths.add(f"abo/{slug}.xml")
        for (pub_id,) in cur.execute(
            "SELECT DISTINCT event_public_id FROM published.termine_date WHERE release_id = %s",
            (prev_release_id,),
        ).fetchall():
            paths.add(f"termin/{pub_id}.ics")
        for (joined_id,) in cur.execute(
            "SELECT DISTINCT joined_public_id FROM published.termine_redirect "
            "WHERE release_id = %s",
            (prev_release_id,),
        ).fetchall():
            paths.add(f"termin/{joined_id}.ics")
    return frozenset(paths)


def _date_sort_key(d: PublishedDateRow) -> tuple[date, int, datetime, str, str]:
    return (
        d.starts_on,
        0 if d.starts_at is None else 1,
        d.starts_at.astimezone(UTC)
        if d.starts_at is not None
        else datetime.min.replace(tzinfo=UTC),
        d.event_public_id,
        d.slot_key,
    )


def list_dates(data: PublishedTermineRelease) -> dict[str, Any]:
    """Build the ``/api/v1/dates.json`` (``DateList``) payload from ``data``."""
    ordered = sorted(data.dates, key=_date_sort_key)
    entries: list[dict[str, Any]] = []
    for row in ordered:
        place: dict[str, Any] | None = None
        if row.place_name is not None:
            place = {
                "name": row.place_name,
                "address": row.place_address,
                "village": row.place_village,
                "outside": bool(row.place_outside),
                "lat": float(row.place_lat) if row.place_lat is not None else None,
                "lon": float(row.place_lon) if row.place_lon is not None else None,
            }
        council: dict[str, str] | None = None
        if row.council_meeting_source is not None and row.council_meeting_number is not None:
            council = {
                "source": row.council_meeting_source,
                "number": row.council_meeting_number,
            }
        entries.append(
            {
                "event": row.event_public_id,
                "title": row.title,
                "summary": row.summary,
                "starts_on": row.starts_on.isoformat(),
                "starts_at": format_iso_utc(row.starts_at) if row.starts_at is not None else None,
                "ends_at": format_iso_utc(row.ends_at) if row.ends_at is not None else None,
                "ends_on": row.ends_on.isoformat() if row.ends_on is not None else None,
                "series": row.series,
                "status": row.status,
                "place": place,
                "category": row.category,
                "organiser": row.organiser,
                "feeds": list(row.feeds),
                "source": {
                    "id": row.source_id,
                    "name": row.source_name,
                    "url": row.source_url,
                },
                "further_sources": [
                    {"id": fs["id"], "name": fs["name"], "url": fs["url"]}
                    for fs in row.further_sources
                ],
                "change": row.change,
                "corrected": list(row.corrected),
                "read_by_model": row.read_by_model,
                "licence": row.licence,
                "council_meeting": council,
                "updated_at": format_iso_utc(row.updated_at),
            }
        )

    payload: dict[str, Any] = {
        "written_at": format_iso_utc(data.release.released_at),
        "licence": data.release.licence,
        "dates": entries,
    }
    if data.redirects:
        payload["redirects"] = [
            {"from": red.joined_public_id, "to": red.shown_public_id}
            for red in sorted(data.redirects, key=lambda item: item.joined_public_id)
        ]
    return payload


def list_feeds(data: PublishedTermineRelease) -> dict[str, Any]:
    """Build the ``/api/v1/feeds.json`` (``FeedList``) payload from ``data``."""
    ordered = sorted(data.feeds, key=lambda f: (f.position, f.slug))
    return {
        "written_at": format_iso_utc(data.release.released_at),
        "feeds": [
            {
                "slug": feed.slug,
                "title": {"de": feed.title_de, "en": feed.title_en},
                "description": {"de": feed.description_de, "en": feed.description_en},
                "group": feed.feed_group,
                "ics": feed.ics_url,
                "rss": feed.rss_url,
                "ahead": feed.ahead,
            }
            for feed in ordered
        ],
    }


def list_sources(data: PublishedTermineRelease) -> dict[str, Any]:
    """Build the ``/api/v1/sources.json`` (``SourceList``) payload from ``data``."""
    ordered = sorted(data.sources, key=lambda s: s.source_id)
    return {
        "written_at": format_iso_utc(data.release.released_at),
        "sources": [
            {
                "id": src.source_id,
                "name": src.name,
                "homepage": src.homepage,
                "kind": src.kind,
                "licence": src.licence,
                "terms": {"de": src.terms_de, "en": src.terms_en},
                "last_good_reading": (
                    format_iso_utc(src.last_good_reading)
                    if src.last_good_reading is not None
                    else None
                ),
                "stale": src.stale,
                "ahead": src.ahead,
            }
            for src in ordered
        ],
    }
