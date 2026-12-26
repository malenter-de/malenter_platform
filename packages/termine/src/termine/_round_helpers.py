"""Locking, persisted round state, change detection and privacy-safe reporting for ``termine.round``."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.pq import TransactionStatus

from malenter.config import ConfigError
from malenter.freeze import FreezeError, ProblemError
from malenter.instance import InstanceConfig, InstanceConfigError
from malenter.load import LoadError
from malenter.release import ReleaseError
from malenter.sandbox import SandboxUnavailableError
from termine._release_compute import source_kind_for_format
from termine.answers import PublishedTermineRelease, load_release
from termine.feeds import (
    FeedsCatalog,
    load_feeds,
    load_termine_portal_site,
    match_occurrence_feeds,
)
from termine.fetch import FetchError, FetchRoundResult
from termine.fetch_state import FetchStateError, write_bytes_atomic
from termine.ftps import FtpsUploadError
from termine.ics_verify import IcsVerificationError
from termine.licences import format_bilingual_terms
from termine.load import LoadReport
from termine.match import MatchReport
from termine.probe import PortalCheckError
from termine.read import ReadRoundResult, ReadStepError
from termine.release import TermineReleaseResult
from termine.sources import CalendarSource
from termine.status import SourceStatus
from termine.upload import UploadReport

EXIT_LOCK = 3  # not 2: argparse ends with 2 on a wrong option
STEP_EXIT_CODES: Mapping[str, int] = {
    "fetch": 10,
    "read": 11,
    "load": 12,
    "match": 13,
    "release": 14,
    "publish": 15,
    "upload": 16,
}


class RoundLockError(RuntimeError):
    """Raised when another round already holds the exclusive round lock."""


class RoundStepError(RuntimeError):
    """Raised when one of the seven round steps fails."""

    def __init__(self, step: str, detail: str) -> None:
        self.step = step
        self.exit_code = STEP_EXIT_CODES[step]
        self.detail = detail
        super().__init__(f"step '{step}' failed: {detail}")


@dataclass(frozen=True, slots=True)
class RoundState:
    """Persisted round-level upload, recovery and portal-verification markers."""

    last_uploaded_release_id: int | None = None
    last_dry_run_by_dir: dict[str, int] = field(default_factory=dict)
    portal_verified: bool = False
    pending_fetch_records: dict[str, str] = field(default_factory=dict)
    release_pending: bool = False
    last_released_config_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class SourceRoundReport:
    """Privacy-safe per-source summary line for the end-of-round report."""

    source_id: str
    state: str
    ahead: int
    last_good_at: datetime | None
    left_out_reason: str | None = None


@dataclass(frozen=True, slots=True)
class RoundReport:
    """Complete result of one calendar round."""

    as_of: datetime
    dry_run: bool
    first_upload_skipped_check: bool
    sources: tuple[SourceRoundReport, ...]
    release_created: TermineReleaseResult | None
    upload_report: UploadReport | None
    release_skipped: bool
    upload_skipped: bool
    dropped_pending_sources: tuple[str, ...] = ()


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
    rel_pending = bool(raw.get("release_pending", False))
    cfg_sha = raw.get("last_released_config_sha256")
    return RoundState(
        last_uploaded_release_id=(
            int(last_up) if isinstance(last_up, int) and not isinstance(last_up, bool) else None
        ),
        last_dry_run_by_dir=dry_by_dir,
        portal_verified=verified,
        pending_fetch_records=pending,
        release_pending=rel_pending,
        last_released_config_sha256=cfg_sha if isinstance(cfg_sha, str) else None,
    )


def save_round_state(path: Path, state: RoundState) -> None:
    """Atomically write round-state JSON to ``path``."""
    payload = {
        "version": 2,
        "last_uploaded_release_id": state.last_uploaded_release_id,
        "last_dry_run_by_dir": dict(sorted(state.last_dry_run_by_dir.items())),
        "portal_verified": state.portal_verified,
        "pending_fetch_records": dict(sorted(state.pending_fetch_records.items())),
        "release_pending": state.release_pending,
        "last_released_config_sha256": state.last_released_config_sha256,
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
    """Return True when ``match_instance`` updated places, events or joins."""
    return (
        match_report.places_changed > 0
        or match_report.events_updated > 0
        or match_report.joins_created > 0
        or match_report.joins_undone > 0
    )


def compute_release_config_sha256(
    portal_site: str,
    feeds_catalog: FeedsCatalog,
    sources: Mapping[str, CalendarSource],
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
            }
            for src in released.values()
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


def _max_event_updated_at(conn: psycopg.Connection[Any]) -> datetime | None:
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
) -> bool:
    """Return True when a new ``published.termine_*`` release is needed."""
    if latest_release is None or release_pending:
        return True

    if load_mutated_db(load_reports) or match_mutated_db(match_report):
        return True

    feeds_catalog = load_feeds(instance.root)
    portal_site, _ = load_termine_portal_site(instance.root)
    base_site = portal_site.rstrip("/")

    if (
        last_released_config_sha256 is not None
        and compute_release_config_sha256(portal_site, feeds_catalog, sources)
        != last_released_config_sha256
    ):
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

    max_ev_ts = _max_event_updated_at(conn)
    rel_at = latest_release.release.released_at
    if max_ev_ts is not None and isinstance(rel_at, datetime):
        rel_utc = rel_at.astimezone(UTC) if rel_at.tzinfo else rel_at.replace(tzinfo=UTC)
        if max_ev_ts > rel_utc:
            return True

    return False


_SAFE_OPERATIONAL_ERRORS = (
    ConfigError,
    FtpsUploadError,
    PortalCheckError,
    FetchError,
    FetchStateError,
    ReadStepError,
    SandboxUnavailableError,
    InstanceConfigError,
    ReleaseError,
    ProblemError,
    FreezeError,
    LoadError,
    RoundLockError,
)
_PG_STRIP_RE = re.compile(
    r"(?is)(?:\bDETAIL\s*:|\bCONTEXT\s*:|\bHINT\s*:|\bQUERY\s*:|\bLINE\s+\d+\s*:|"
    r"Failing row contains\b|Key\s*\([^)]*\)\s*=).*$"
)
_ICS_ACTUAL_RE = re.compile(r"(?is):\s*actual=.*$")


def sanitize_error_detail(exc: BaseException, *, secrets_to_scrub: tuple[str, ...] = ()) -> str:
    """Format a compact privacy-safe error description without row data, titles or secrets."""
    name = type(exc).__name__
    if isinstance(exc, IcsVerificationError):
        raw = _ICS_ACTUAL_RE.sub("", str(exc))
        text = f"{name}: {raw}"
    elif isinstance(exc, _SAFE_OPERATIONAL_ERRORS):
        raw = _PG_STRIP_RE.sub("", _ICS_ACTUAL_RE.sub("", str(exc)))
        text = f"{name}: {raw}"
    elif isinstance(exc, psycopg.Error):
        diag = getattr(exc, "diag", None)
        primary = getattr(diag, "message_primary", None) if diag is not None else None
        raw = str(primary) if primary else str(exc)
        raw = _PG_STRIP_RE.sub("", raw).strip()
        text = f"{name}: {raw}" if raw else name
    elif isinstance(exc, OSError):
        text = f"{name}: {exc.strerror}" if exc.strerror else name
    else:
        # Never forward arbitrary foreign exception text that may embed event titles or addresses.
        text = name

    for secret in secrets_to_scrub:
        if secret:
            text = text.replace(secret, "[redacted]")
    return " ".join(text.splitlines()).strip()[:300]


def build_source_reports(
    sources: Mapping[str, CalendarSource],
    fetch_res: FetchRoundResult,
    read_res: ReadRoundResult,
    load_reports: list[LoadReport],
    statuses: tuple[SourceStatus, ...],
) -> tuple[SourceRoundReport, ...]:
    """Assemble per-source privacy-safe report rows from fetch, read, load and status."""
    fetch_by_id = {o.source_id: o for o in fetch_res.outcomes}
    read_by_id = {o.source_id: o for o in read_res.outcomes}
    load_by_id: dict[str, LoadReport] = {rep.source_id: rep for rep in load_reports}
    status_by_id = {st.source_id: st for st in statuses}

    rows: list[SourceRoundReport] = []
    for sid in sorted(sources):
        fo = fetch_by_id.get(sid)
        ro = read_by_id.get(sid)
        lr = load_by_id.get(sid)
        st = status_by_id.get(sid)

        left_out = fo.reason if fo is not None and fo.action == "left_out" else None
        if lr is not None:
            state = f"{lr.state}(held)" if lr.held else lr.state
        elif ro is not None:
            state = ro.state
        elif fo is not None:
            state = fo.state
        elif st is not None and st.last_state is not None:
            state = st.last_state
        else:
            state = "never"

        rows.append(
            SourceRoundReport(
                source_id=sid,
                state=state,
                ahead=st.ahead if st is not None else 0,
                last_good_at=st.last_good_at if st is not None else None,
                left_out_reason=left_out,
            )
        )
    return tuple(rows)


def format_round_report(report: RoundReport) -> str:
    """Format the end-of-round report without titles, persons, addresses or secrets."""
    lines: list[str] = []
    for dropped_sid in report.dropped_pending_sources:
        lines.append(f"dropped pending record: {dropped_sid}")
    for src in report.sources:
        good = src.last_good_at.astimezone(UTC).isoformat() if src.last_good_at else "-"
        extra = f" left_out={src.left_out_reason}" if src.left_out_reason else ""
        lines.append(
            f"source {src.source_id}: state={src.state} ahead={src.ahead} last_good={good}{extra}"
        )

    if report.release_created is not None:
        rel = report.release_created
        lines.append(
            f"release: created {rel.label} id={rel.release_id} "
            f"dates={rel.dates} feeds={rel.feeds} sources={rel.sources}"
        )
    else:
        lines.append("release: skipped (no changes)")

    if report.upload_skipped or report.upload_report is None:
        mode = "dry-run " if report.dry_run else ""
        lines.append(f"upload: {mode}skipped (no changes)")
    else:
        up = report.upload_report
        mode = "dry-run " if report.dry_run else ""
        note = " (first-upload check skipped)" if report.first_upload_skipped_check else ""
        lines.append(
            f"upload: {mode}uploaded={len(up.uploaded)} skipped={len(up.skipped)} "
            f"deleted={len(up.deleted)}{note}"
        )
    return "\n".join(lines)


def register_round_subparsers(subparsers: argparse._SubParsersAction[Any]) -> None:
    """Attach the ``fetch``, ``read`` and ``round`` subcommands to ``termine.cli``."""
    fetch_p = subparsers.add_parser(
        "fetch", help="Fetch eligible due calendar sources over IPv4 without opening a database."
    )
    fetch_p.add_argument("--instance", type=Path, required=True, help="Instance directory.")
    fetch_p.add_argument("--out", type=Path, required=True, help="Folder for fetched payloads.")
    fetch_p.add_argument("--state", type=Path, required=True, help="Persistent fetch-state JSON.")
    fetch_p.add_argument("--as-of", default=None, help="Optional ISO 8601 timestamp.")

    read_p = subparsers.add_parser(
        "read", help="Read fetched files through malenter.intake and malenter.sandbox."
    )
    read_p.add_argument("--instance", type=Path, required=True, help="Instance directory.")
    read_p.add_argument("--fetched", type=Path, required=True, help="Folder written by fetch.")
    read_p.add_argument("--out", type=Path, required=True, help="Folder for reading JSON files.")
    read_p.add_argument("--zone", default="Europe/Berlin", help="Local IANA timezone.")
    read_p.add_argument("--country", default="DE", help="ISO country code for contact checks.")

    round_p = subparsers.add_parser(
        "round", help="Run one locked round: fetch, read, load, match, release, publish, upload."
    )
    round_p.add_argument("--instance", type=Path, default=None, help="Instance directory.")
    round_p.add_argument("--state-dir", type=Path, default=None, help="State directory.")
    round_p.add_argument("--originals-dir", type=Path, default=None, help="Originals directory.")
    round_p.add_argument("--readings", type=Path, default=None, help="Pre-built readings folder.")
    round_p.add_argument("--dry-run", action="store_true", help="Write verified files to --out.")
    round_p.add_argument("--out", type=Path, default=None, help="Output folder for --dry-run.")
    round_p.add_argument(
        "--first-upload", action="store_true", help="Skip first-upload portal readiness check."
    )
    round_p.add_argument("--released-by", default=None, help="Release actor identifier.")
    round_p.add_argument("--zone", default="Europe/Berlin", help="Local IANA timezone.")
    round_p.add_argument("--country", default="DE", help="ISO country code for contact checks.")
    round_p.add_argument("--as-of", default=None, help="Optional ISO 8601 timestamp.")
    round_p.add_argument("--spec", type=Path, default=None, help="Optional OpenAPI spec path.")
