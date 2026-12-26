"""Locking, persisted round state, change detection and privacy-safe reporting for ``termine.round``."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from collections.abc import Generator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.pq import TransactionStatus

from malenter.freeze import FreezeError, ProblemError
from malenter.instance import InstanceConfig
from termine.answers import PublishedTermineRelease, load_release
from termine.feeds import load_feeds
from termine.fetch import FetchRoundResult
from termine.fetch_state import write_bytes_atomic
from termine.load import LoadReport
from termine.match import MatchReport
from termine.read import ReadRoundResult
from termine.release import TermineReleaseResult
from termine.sources import CalendarSource
from termine.status import SourceStatus
from termine.upload import UploadReport

EXIT_LOCK = 2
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
    """Persisted round-level upload and portal-verification markers."""

    last_uploaded_release_id: int | None = None
    last_dry_run_release_id: int | None = None
    portal_verified: bool = False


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
    last_dry = raw.get("last_dry_run_release_id")
    verified = bool(raw.get("portal_verified", False))
    return RoundState(
        last_uploaded_release_id=int(last_up) if isinstance(last_up, int) else None,
        last_dry_run_release_id=int(last_dry) if isinstance(last_dry, int) else None,
        portal_verified=verified,
    )


def save_round_state(path: Path, state: RoundState) -> None:
    """Atomically write round-state JSON to ``path``."""
    payload = {
        "version": 1,
        "last_uploaded_release_id": state.last_uploaded_release_id,
        "last_dry_run_release_id": state.last_dry_run_release_id,
        "portal_verified": state.portal_verified,
    }
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    write_bytes_atomic(path, raw)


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
) -> bool:
    """Return True when a new ``published.termine_*`` release is needed."""
    if latest_release is None:
        return True

    if any(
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
    ):
        return True

    if (
        match_report.places_changed > 0
        or match_report.events_updated > 0
        or match_report.joins_created > 0
        or match_report.joins_undone > 0
    ):
        return True

    released_ids = {sid for sid, src in sources.items() if src.release is not None}
    published_ids = {src.source_id for src in latest_release.sources}
    if released_ids != published_ids:
        return True

    feeds_catalog = load_feeds(instance.root)
    if [f.slug for f in feeds_catalog.feeds] != [f.slug for f in latest_release.feeds]:
        return True

    status_by_id = {st.source_id: st for st in statuses}
    for pub_src in latest_release.sources:
        cur_st = status_by_id.get(pub_src.source_id)
        if cur_st is not None and cur_st.stale != pub_src.stale:
            return True

    max_ev_ts = _max_event_updated_at(conn)
    rel_at = latest_release.release.released_at
    if max_ev_ts is not None and isinstance(rel_at, datetime):
        rel_utc = rel_at.astimezone(UTC) if rel_at.tzinfo else rel_at.replace(tzinfo=UTC)
        if max_ev_ts > rel_utc:
            return True

    return False


def sanitize_error_detail(exc: BaseException, *, secrets_to_scrub: tuple[str, ...] = ()) -> str:
    """Format a compact single-line error description with secrets redacted."""
    text = f"{type(exc).__name__}: {exc}"
    for secret in secrets_to_scrub:
        if secret:
            text = text.replace(secret, "[redacted]")
    return " ".join(text.splitlines())[:300]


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
