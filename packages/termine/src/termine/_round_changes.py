"""Release change-detection helpers for :mod:`termine.round`.

Private helper module keeping :mod:`termine._round_helpers` focused on locking
and persisted round-state I/O. Knows no municipality.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import psycopg

from malenter.instance import InstanceConfig
from termine._release_compute import source_kind_for_format
from termine._release_fields import (
    EventTagRow,
    OccurrenceDateRow,
    is_regular_event,
    resolve_event_tags,
    split_shown_and_joined,
)
from termine._round_helpers import ensure_idle_connection
from termine.answers import PublishedTermineRelease
from termine.feeds import (
    FeedsCatalog,
    load_feeds,
    load_termine_portal_site,
    match_occurrence_feeds,
)
from termine.licences import format_bilingual_terms
from termine.load import LoadReport
from termine.match import MatchReport
from termine.sources import CalendarSource
from termine.status import SourceStatus
from termine.tags import TagsCatalog, load_optional_tags

__all__ = [
    "compute_release_config_sha256",
    "detect_changes_for_release",
    "load_event_tag_rows",
    "load_mutated_db",
    "load_occurrence_date_rows",
    "match_mutated_db",
    "max_event_updated_at",
]


def load_mutated_db(load_reports: list[LoadReport]) -> bool:
    """Return True when any unheld ``LoadReport`` created, updated or withdrew rows."""
    return any(
        (
            not rep.held
            and (
                rep.events_created > 0
                or rep.events_updated > 0
                or rep.occurrences_created > 0
                or rep.occurrences_updated > 0
                or rep.occurrences_withdrawn > 0
            )
        )
        for rep in load_reports
    )


def match_mutated_db(match_report: MatchReport) -> bool:
    """Return True when ``match_instance`` updated places, events, joins or tags."""
    return (
        match_report.places_changed > 0
        or match_report.events_updated > 0
        or match_report.joins_created > 0
        or match_report.joins_undone > 0
        or match_report.tags_changed > 0
    )


def compute_release_config_sha256(
    portal_site: str,
    feeds_catalog: FeedsCatalog,
    sources: Mapping[str, CalendarSource],
    tags_catalog: TagsCatalog | None = None,
) -> str:
    """Compute a deterministic fingerprint over all release-relevant instance config."""
    released = {sid: src for sid, src in sorted(sources.items()) if src.release is not None}
    payload = {
        "portal_site": portal_site.rstrip("/"),
        "feeds": [
            {
                "position": f.position,
                "slug": f.slug,
                "group": f.group,
                "title_de": f.title_de,
                "title_en": f.title_en,
                "description_de": f.description_de,
                "description_en": f.description_en,
                "categories": list(f.categories),
                "areas": list(f.areas),
                "sources": list(f.sources),
                "exclude_feeds": list(f.exclude_feeds),
                "regular": f.regular,
            }
            for f in feeds_catalog.feeds
        ],
        "sources": [
            {
                "id": src.id,
                "name": src.name,
                "homepage": src.homepage,
                "format": src.format,
                "licence": src.licence,
                "terms": list(format_bilingual_terms(src)),
                "feeds": list(src.feeds),
                "default_category": src.default_category,
                "texts": src.texts,
            }
            for src in released.values()
        ],
        "tags": [
            {
                "position": tag.position,
                "slug": tag.slug,
                "name_de": tag.name_de,
                "name_en": tag.name_en,
                "source_categories": list(tag.source_categories),
                "title_words": list(tag.title_words),
                "title_parts": list(tag.title_parts),
                "categories": list(tag.categories),
                "not_title": list(tag.not_title),
            }
            for tag in (tags_catalog.tags if tags_catalog is not None else ())
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def max_event_updated_at(conn: psycopg.Connection[Any]) -> datetime | None:
    """Return the newest ``termine.event.updated_at`` in UTC, or ``None`` if empty."""
    try:
        with conn.cursor() as cur:
            row = cur.execute("SELECT max(updated_at) FROM termine.event").fetchone()
    finally:
        ensure_idle_connection(conn)
    if row is None or row[0] is None:
        return None
    val = row[0]
    if isinstance(val, datetime):
        return val.astimezone(UTC) if val.tzinfo else val.replace(tzinfo=UTC)
    return datetime.fromisoformat(str(val)).astimezone(UTC)


def load_event_tag_rows(conn: psycopg.Connection[Any]) -> list[EventTagRow]:
    """Read what decides about each event's tags, with its leading record's source."""
    try:
        with conn.cursor() as cur:
            rows = cur.execute(
                "SELECT e.id, e.public_id, e.title, sr.source_id, e.joined_into, e.corrected, e.tags "
                "FROM termine.event e "
                "JOIN termine.event_record er ON er.event_id = e.id "
                "JOIN termine.source_record sr ON sr.id = er.record_id "
                "ORDER BY e.id ASC, er.leads DESC, sr.id ASC"
            ).fetchall()
    finally:
        ensure_idle_connection(conn)
    by_id: dict[int, EventTagRow] = {}
    for r in rows:
        by_id.setdefault(
            int(r[0]),
            EventTagRow(
                id=int(r[0]),
                public_id=str(r[1]),
                title=str(r[2]),
                source_id=str(r[3]),
                joined_into=None if r[4] is None else int(r[4]),
                corrected=tuple(str(c) for c in (r[5] or ())),
                tags=tuple(str(t) for t in (r[6] or ())),
            ),
        )
    return list(by_id.values())


def load_occurrence_date_rows(conn: psycopg.Connection[Any]) -> dict[int, list[OccurrenceDateRow]]:
    """Read ``(event_id, starts_on, status)`` of every occurrence for regular-event detection."""
    try:
        with conn.cursor() as cur:
            rows = cur.execute(
                "SELECT event_id, starts_on, status "
                "FROM termine.occurrence "
                "ORDER BY event_id ASC, id ASC"
            ).fetchall()
    finally:
        ensure_idle_connection(conn)
    by_event: dict[int, list[OccurrenceDateRow]] = defaultdict(list)
    for r in rows:
        ev_id = int(r[0])
        by_event[ev_id].append(OccurrenceDateRow(event_id=ev_id, starts_on=r[1], status=str(r[2])))
    return dict(by_event)


def detect_changes_for_release(
    conn: psycopg.Connection[Any],
    *,
    instance: InstanceConfig,
    sources: Mapping[str, CalendarSource],
    load_reports: list[LoadReport],
    match_report: MatchReport,
    statuses: tuple[SourceStatus, ...],
    latest_release: PublishedTermineRelease | None,
    release_pending: bool = False,
    last_released_config_sha256: str | None = None,
    last_released_max_event_updated_at: datetime | None = None,
) -> bool:
    """Return True when a new ``published.termine_*`` release is needed."""
    if latest_release is None or release_pending:
        return True

    if load_mutated_db(load_reports) or match_mutated_db(match_report):
        return True

    feeds_catalog = load_feeds(instance.root)
    tags_catalog = load_optional_tags(instance.root)
    portal_site, _ = load_termine_portal_site(instance.root)
    base_site = portal_site.rstrip("/")

    if (
        last_released_config_sha256 is not None
        and compute_release_config_sha256(portal_site, feeds_catalog, sources, tags_catalog)
        != last_released_config_sha256
    ):
        return True

    desired_tags = [
        (tag.position, tag.slug, tag.name_de, tag.name_en)
        for tag in (tags_catalog.tags if tags_catalog is not None else ())
    ]
    published_tags = [
        (tag.position, tag.slug, tag.name_de, tag.name_en) for tag in latest_release.tags
    ]
    if desired_tags != published_tags:
        return True

    desired_feeds = [
        (
            f.position,
            f.slug,
            f.title_de,
            f.title_en,
            f.description_de,
            f.description_en,
            f.group,
            f"{base_site}/abo/{f.slug}.ics",
            f"{base_site}/abo/{f.slug}.xml",
        )
        for f in feeds_catalog.feeds
    ]
    published_feeds = [
        (
            f.position,
            f.slug,
            f.title_de,
            f.title_en,
            f.description_de,
            f.description_en,
            f.feed_group,
            f.ics_url,
            f.rss_url,
        )
        for f in latest_release.feeds
    ]
    if desired_feeds != published_feeds:
        return True

    released_sources = {sid: src for sid, src in sources.items() if src.release is not None}
    published_sources_by_id = {src.source_id: src for src in latest_release.sources}
    if set(released_sources) != set(published_sources_by_id):
        return True

    status_by_id = {st.source_id: st for st in statuses}
    for sid, src in released_sources.items():
        pub_src = published_sources_by_id[sid]
        terms_de, terms_en = format_bilingual_terms(src)
        cur_st = status_by_id.get(sid)
        if (
            pub_src.name != src.name
            or pub_src.homepage != src.homepage
            or pub_src.kind != source_kind_for_format(src.format)
            or pub_src.licence != src.licence
            or pub_src.terms_de != terms_de
            or pub_src.terms_en != terms_en
            or (cur_st is not None and cur_st.stale != pub_src.stale)
        ):
            return True

    for pub_date in latest_release.dates:
        if pub_date.regular is None:
            # Stored rows from before the regular flag existed trigger one release.
            return True
        src = released_sources.get(pub_date.source_id)
        if src is None:
            return True
        expected_feeds = match_occurrence_feeds(
            feeds_catalog,
            category=pub_date.category,
            village=pub_date.place_village,
            source_id=pub_date.source_id,
            source_feeds=src.feeds,
            regular=pub_date.regular,
        )
        if expected_feeds != pub_date.feeds:
            return True

    # Detect tag and regular-flag changes even when updated_at stayed unchanged.
    # Resolved through the exact same functions as the release, or a round that
    # changed nothing never settles.
    published_tags_by_pub = {
        pub_date.event_public_id: pub_date.tags for pub_date in latest_release.dates
    }
    published_regular_by_pub: dict[str, bool | None] = {}
    for pub_date in latest_release.dates:
        prev_reg = published_regular_by_pub.get(pub_date.event_public_id)
        if prev_reg is not None and prev_reg != pub_date.regular:
            return True
        published_regular_by_pub[pub_date.event_public_id] = pub_date.regular
    if published_tags_by_pub:
        shown, _joined, children = split_shown_and_joined(
            load_event_tag_rows(conn), released_sources
        )
        occs_by_event = load_occurrence_date_rows(conn)
        for ev in shown:
            published_tags = published_tags_by_pub.get(ev.public_id)
            if published_tags is not None and published_tags != resolve_event_tags(
                ev, joined_children=children.get(ev.id, ()), tags_catalog=tags_catalog
            ):
                return True
            if ev.public_id in published_regular_by_pub:
                expected_regular = is_regular_event(occs_by_event.get(ev.id, ()))
                if published_regular_by_pub[ev.public_id] != expected_regular:
                    return True

    max_ev_ts = max_event_updated_at(conn)
    rel_at = latest_release.release.released_at
    if max_ev_ts is not None and isinstance(rel_at, datetime):
        rel_utc = rel_at.astimezone(UTC) if rel_at.tzinfo else rel_at.replace(tzinfo=UTC)
        watermark = (
            max(rel_utc, last_released_max_event_updated_at.astimezone(UTC))
            if last_released_max_event_updated_at is not None
            else rel_utc
        )
        if max_ev_ts > watermark:
            return True

    return False
