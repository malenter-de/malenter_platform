"""Locking, persisted round state, change detection and privacy-safe reporting for ``termine.round``."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.pq import TransactionStatus

from malenter.freeze import FreezeError, ProblemError
from malenter.instance import InstanceConfig
from malenter.load import parse_fetched_at
from termine._release_compute import source_kind_for_format
from termine._release_fields import EventTagRow, resolve_event_tags, split_shown_and_joined
from termine._round_report import (
    EXIT_LOCK,
    STEP_EXIT_CODES,
    RoundLockError,
    RoundReport,
    RoundStepError,
    SourceRoundReport,
    build_source_reports,
    format_round_report,
    register_round_subparsers,
    sanitize_error_detail,
)
from termine.answers import PublishedTermineRelease, load_release
from termine.feeds import (
    FeedsCatalog,
    load_feeds,
    load_termine_portal_site,
    match_occurrence_feeds,
)
from termine.fetch_state import write_bytes_atomic
from termine.licences import format_bilingual_terms
from termine.load import LoadReport
from termine.match import MatchReport
from termine.sources import CalendarSource
from termine.status import SourceStatus
from termine.tags import TagsCatalog, load_optional_tags

__all__ = [
    "EXIT_LOCK",
    "STEP_EXIT_CODES",
    "RoundLockError",
    "RoundReport",
    "RoundState",
    "RoundStepError",
    "SourceRoundReport",
    "acquire_db_round_lock",
    "acquire_round_lock",
    "build_source_reports",
    "compute_release_config_sha256",
    "detect_changes_for_release",
    "ensure_idle_connection",
    "format_round_report",
    "load_mutated_db",
    "load_round_state",
    "match_mutated_db",
    "max_event_updated_at",
    "register_round_subparsers",
    "sanitize_error_detail",
    "save_round_state",
    "try_load_latest_release",
]


@dataclass(frozen=True, slots=True)
class RoundState:
    """Persisted round-level upload, recovery and portal-verification markers."""

    last_uploaded_release_id: int | None = None
    last_dry_run_by_dir: dict[str, int] = field(default_factory=dict)
    portal_verified: bool = False
    pending_fetch_records: dict[str, str] = field(default_factory=dict)
    pending_collected_readings: dict[str, str] = field(default_factory=dict)
    release_pending: bool = False
    last_released_config_sha256: str | None = None
    last_released_max_event_updated_at: datetime | None = None


@contextlib.contextmanager
def acquire_round_lock(lock_path: Path) -> Generator[None]:
    """Acquire an exclusive non-blocking ``flock`` on ``lock_path``."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            msg = "another calendar round is already running"
            raise RoundLockError(msg) from exc
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


def load_round_state(path: Path) -> RoundState:
    """Load persisted round-state JSON (defaults if absent)."""
    if not path.is_file():
        return RoundState()
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return RoundState()
    last_up = raw.get("last_uploaded_release_id")
    verified = bool(raw.get("portal_verified", False))
    raw_dry_map = raw.get("last_dry_run_by_dir")
    dry_by_dir: dict[str, int] = {}
    if isinstance(raw_dry_map, dict):
        for k, v in raw_dry_map.items():
            if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool):
                dry_by_dir[k] = v
    raw_pending = raw.get("pending_fetch_records")
    pending: dict[str, str] = {}
    if isinstance(raw_pending, dict):
        for k, v in raw_pending.items():
            if isinstance(k, str) and isinstance(v, str):
                pending[k] = v
    raw_pending_collected = raw.get("pending_collected_readings")
    pending_collected: dict[str, str] = {}
    if isinstance(raw_pending_collected, dict):
        for k, v in raw_pending_collected.items():
            if isinstance(k, str) and isinstance(v, str):
                pending_collected[k] = v
    rel_pending = bool(raw.get("release_pending", False))
    cfg_sha = raw.get("last_released_config_sha256")
    raw_max_ev = raw.get("last_released_max_event_updated_at")
    max_ev_dt: datetime | None = None
    if isinstance(raw_max_ev, str):
        with contextlib.suppress(ValueError):
            max_ev_dt = parse_fetched_at(raw_max_ev).astimezone(UTC)
    return RoundState(
        last_uploaded_release_id=(
            int(last_up) if isinstance(last_up, int) and not isinstance(last_up, bool) else None
        ),
        last_dry_run_by_dir=dry_by_dir,
        portal_verified=verified,
        pending_fetch_records=pending,
        pending_collected_readings=pending_collected,
        release_pending=rel_pending,
        last_released_config_sha256=cfg_sha if isinstance(cfg_sha, str) else None,
        last_released_max_event_updated_at=max_ev_dt,
    )


def save_round_state(path: Path, state: RoundState) -> None:
    """Atomically write round-state JSON to ``path``."""
    payload = {
        "version": 2,
        "last_uploaded_release_id": state.last_uploaded_release_id,
        "last_dry_run_by_dir": dict(sorted(state.last_dry_run_by_dir.items())),
        "portal_verified": state.portal_verified,
        "pending_fetch_records": dict(sorted(state.pending_fetch_records.items())),
        "pending_collected_readings": dict(sorted(state.pending_collected_readings.items())),
        "release_pending": state.release_pending,
        "last_released_config_sha256": state.last_released_config_sha256,
        "last_released_max_event_updated_at": (
            state.last_released_max_event_updated_at.astimezone(UTC).isoformat()
            if state.last_released_max_event_updated_at is not None
            else None
        ),
    }
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    write_bytes_atomic(path, raw)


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


def ensure_idle_connection(conn: psycopg.Connection[Any]) -> None:
    """Close any open read-only psycopg transaction so the connection is IDLE."""
    conn_info = getattr(conn, "info", None)
    if conn_info is not None and conn_info.transaction_status != TransactionStatus.IDLE:
        conn.rollback()


def _advisory_lock_key(ars: str) -> int:
    digest = hashlib.blake2b(f"termine-round:{ars}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=True)


@contextlib.contextmanager
def acquire_db_round_lock(conn: psycopg.Connection[Any], ars: str) -> Generator[None]:
    """Acquire a session-level PostgreSQL advisory lock keyed by municipality ``ars``."""
    key = _advisory_lock_key(ars)
    with conn.cursor() as cur:
        row = cur.execute("SELECT pg_try_advisory_lock(%s)", (key,)).fetchone()
    ensure_idle_connection(conn)
    acquired = bool(row[0]) if row is not None else True
    if not acquired:
        msg = "another calendar round already holds the database lock"
        raise RoundLockError(msg)
    try:
        yield
    finally:
        with contextlib.suppress(Exception):
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", (key,))
            ensure_idle_connection(conn)


def try_load_latest_release(
    conn: psycopg.Connection[Any],
    *,
    ars: str,
) -> PublishedTermineRelease | None:
    """Return the latest published ``termine`` release for ``ars``, or ``None`` if none exists."""
    try:
        return load_release(conn, "latest", ars=ars)
    except ProblemError as exc:
        if exc.code == "unknown_release":
            return None
        raise
    except FreezeError:
        return None
    finally:
        ensure_idle_connection(conn)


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
        src = released_sources.get(pub_date.source_id)
        if src is None:
            return True
        expected_feeds = match_occurrence_feeds(
            feeds_catalog,
            category=pub_date.category,
            village=pub_date.place_village,
            source_id=pub_date.source_id,
            source_feeds=src.feeds,
        )
        if expected_feeds != pub_date.feeds:
            return True

    # Detect editorial tag corrections even when updated_at stayed unchanged.
    # Resolved exactly as the release does, or a round that changed nothing never settles.
    published_tags_by_pub = {
        pub_date.event_public_id: pub_date.tags for pub_date in latest_release.dates
    }
    if published_tags_by_pub:
        shown, _joined, children = split_shown_and_joined(
            load_event_tag_rows(conn), released_sources
        )
        for ev in shown:
            published = published_tags_by_pub.get(ev.public_id)
            if published is not None and published != resolve_event_tags(
                ev, joined_children=children.get(ev.id, ()), tags_catalog=tags_catalog
            ):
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
