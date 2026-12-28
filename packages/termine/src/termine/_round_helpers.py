"""Locking, persisted round state, change detection and privacy-safe reporting for ``termine.round``."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
from collections.abc import Generator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.pq import TransactionStatus

from malenter.freeze import FreezeError, ProblemError
from malenter.load import parse_fetched_at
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
from termine.fetch_state import write_bytes_atomic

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
    "load_event_tag_rows",
    "load_mutated_db",
    "load_occurrence_date_rows",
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


# Re-export release change-detection helpers after ensure_idle_connection is defined.
from termine._round_changes import (  # noqa: E402
    compute_release_config_sha256,
    detect_changes_for_release,
    load_event_tag_rows,
    load_mutated_db,
    load_occurrence_date_rows,
    match_mutated_db,
    max_event_updated_at,
)
