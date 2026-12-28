"""Persistent fetch state, refusal backoff and per-source fetch metadata files."""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

from malenter.load import parse_fetched_at

FetchRecordState = Literal["ok", "not_modified", "refused", "unreachable", "unreadable"]
VALID_FETCH_RECORD_STATES: frozenset[str] = frozenset(
    {"ok", "not_modified", "refused", "unreachable", "unreadable"}
)

_EVERY_RE = re.compile(r"^([1-9]\d*)([mhd])$")
MAX_BACKOFF_SECONDS = 86400


class FetchStateError(ValueError):
    """Raised when a persistent fetch-state JSON file is damaged or invalid."""


@dataclass(slots=True)
class SourceFetchState:
    """Persisted conditional-request and cadence state for one source."""

    last_attempt_at: datetime | None = None
    last_ok_at: datetime | None = None
    etag: str | None = None
    last_modified: str | None = None
    sha256: str | None = None
    state: str | None = None
    payload_path: str | None = None
    address: str | None = None


@dataclass(slots=True)
class HostBackoffState:
    """Persisted refusal pause state for one host (outlives a single round)."""

    pause_seconds: int = 0
    backoff_until: datetime | None = None
    consecutive_refusals: int = 0
    last_refusal_at: datetime | None = None


@dataclass(slots=True)
class FetchStateStore:
    """Whole fetch state persisted between rounds."""

    sources: dict[str, SourceFetchState] = field(default_factory=dict)
    hosts: dict[str, HostBackoffState] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FetchRecord:
    """Per-source fetch metadata written beside the downloaded file as ``<id>.fetch.json``."""

    source_id: str
    fetched_at: datetime
    address: str
    sha256: str | None
    state: FetchRecordState
    http_status: int | None
    etag: str | None
    last_modified: str | None
    file: str | None


def parse_every(every: str) -> timedelta:
    """Parse a source's ``every`` duration string (for example ``'3h'``, ``'6h'``, ``'1d'``)."""
    match = _EVERY_RE.fullmatch(every.strip())
    if match is None:
        msg = f"Invalid source cadence 'every': {every!r}"
        raise ValueError(msg)
    amount = int(match.group(1))
    unit = match.group(2)
    if unit == "m":
        return timedelta(minutes=amount)
    if unit == "h":
        return timedelta(hours=amount)
    return timedelta(days=amount)


def is_source_due(
    source_state: SourceFetchState | None,
    every: str,
    *,
    now: datetime,
    grace_seconds: int | None = None,
) -> bool:
    """Return True when the source has never been tried or its ``every`` interval elapsed.

    By default allows a small timer-jitter grace window (up to 60 seconds,
    capped at 10% of the interval). Callers running on a coarser scheduler
    (such as GitHub Actions cron) may pass ``grace_seconds`` (capped at 25% of
    the interval) so runner start drift does not skip the following slot.
    """
    if source_state is None or source_state.last_attempt_at is None:
        return True
    interval = parse_every(every)
    if grace_seconds is None:
        tolerance = min(timedelta(seconds=60), interval / 10)
    else:
        tolerance = min(timedelta(seconds=max(0, grace_seconds)), interval / 4)
    return now + tolerance >= source_state.last_attempt_at + interval


def is_host_paused(
    host_state: HostBackoffState | None,
    *,
    now: datetime,
) -> bool:
    """Return True while a host's refusal backoff pause has not yet expired."""
    if host_state is None or host_state.backoff_until is None:
        return False
    return now < host_state.backoff_until


def record_host_refusal(
    store: FetchStateStore,
    host: str,
    *,
    now: datetime,
    initial_pause_seconds: int,
    max_pause_seconds: int = MAX_BACKOFF_SECONDS,
    retry_after_seconds: int | None = None,
) -> HostBackoffState:
    """Double a host's refusal pause (capped at ``max_pause_seconds``, max 1 day)."""
    key = host.lower()
    prev = store.hosts.get(key)
    cap = min(max_pause_seconds, MAX_BACKOFF_SECONDS)
    if prev is not None and prev.pause_seconds > 0:
        next_pause = min(cap, prev.pause_seconds * 2)
        consecutive = prev.consecutive_refusals + 1
    else:
        next_pause = min(cap, initial_pause_seconds)
        consecutive = 1
    if retry_after_seconds is not None and retry_after_seconds > 0:
        next_pause = min(cap, max(next_pause, retry_after_seconds))
    updated = HostBackoffState(
        pause_seconds=next_pause,
        backoff_until=now + timedelta(seconds=next_pause),
        consecutive_refusals=consecutive,
        last_refusal_at=now,
    )
    store.hosts[key] = updated
    return updated


def clear_host_backoff(store: FetchStateStore, host: str) -> None:
    """Clear a host's refusal pause after a clean non-refusal response."""
    key = host.lower()
    if key in store.hosts:
        store.hosts[key] = HostBackoffState()


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write ``data`` to a hidden temporary sibling file and atomically replace ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.tmp-{secrets.token_hex(8)}"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
        tmp_path.replace(path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _parse_opt_dt(raw: Any, path: Path, field_name: str) -> datetime | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        msg = f"{path}: field {field_name!r} must be an ISO 8601 string or null"
        raise ValueError(msg)
    return parse_fetched_at(raw).astimezone(UTC)


def _parse_opt_str(raw: Any, path: Path, field_name: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        msg = f"{path}: field {field_name!r} must be a string or null"
        raise ValueError(msg)
    return raw


def load_fetch_state(path: Path) -> FetchStateStore:
    """Read the persistent fetch state JSON from ``path`` (empty store if absent)."""
    if not path.is_file():
        return FetchStateStore()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"{path.name}: could not parse fetch state JSON: {exc}"
        raise FetchStateError(msg) from exc
    if not isinstance(raw, dict):
        msg = f"{path.name}: fetch state must be a JSON object"
        raise FetchStateError(msg)

    sources_raw = raw.get("sources", {})
    hosts_raw = raw.get("hosts", {})
    if not isinstance(sources_raw, dict) or not isinstance(hosts_raw, dict):
        msg = f"{path.name}: fetch state 'sources' and 'hosts' must be objects"
        raise FetchStateError(msg)

    sources: dict[str, SourceFetchState] = {}
    try:
        for sid, entry in sources_raw.items():
            if not isinstance(entry, dict):
                msg = f"{path.name}: sources[{sid!r}] must be an object"
                raise FetchStateError(msg)
            sources[str(sid)] = SourceFetchState(
                last_attempt_at=_parse_opt_dt(
                    entry.get("last_attempt_at"), path, "last_attempt_at"
                ),
                last_ok_at=_parse_opt_dt(entry.get("last_ok_at"), path, "last_ok_at"),
                etag=_parse_opt_str(entry.get("etag"), path, "etag"),
                last_modified=_parse_opt_str(entry.get("last_modified"), path, "last_modified"),
                sha256=_parse_opt_str(entry.get("sha256"), path, "sha256"),
                state=_parse_opt_str(entry.get("state"), path, "state"),
                payload_path=_parse_opt_str(entry.get("payload_path"), path, "payload_path"),
                address=_parse_opt_str(entry.get("address"), path, "address"),
            )

        hosts: dict[str, HostBackoffState] = {}
        for host, entry in hosts_raw.items():
            if not isinstance(entry, dict):
                msg = f"{path.name}: hosts[{host!r}] must be an object"
                raise FetchStateError(msg)
            pause = entry.get("pause_seconds", 0)
            consec = entry.get("consecutive_refusals", 0)
            if isinstance(pause, bool) or not isinstance(pause, int) or pause < 0:
                msg = f"{path.name}: hosts[{host!r}].pause_seconds must be a non-negative integer"
                raise FetchStateError(msg)
            if isinstance(consec, bool) or not isinstance(consec, int) or consec < 0:
                msg = (
                    f"{path.name}: hosts[{host!r}].consecutive_refusals must be a non-negative "
                    "integer"
                )
                raise FetchStateError(msg)
            hosts[str(host).lower()] = HostBackoffState(
                pause_seconds=pause,
                backoff_until=_parse_opt_dt(entry.get("backoff_until"), path, "backoff_until"),
                consecutive_refusals=consec,
                last_refusal_at=_parse_opt_dt(
                    entry.get("last_refusal_at"), path, "last_refusal_at"
                ),
            )
    except FetchStateError:
        raise
    except ValueError as exc:
        msg = f"{path.name}: invalid fetch state: {exc}"
        raise FetchStateError(msg) from exc

    return FetchStateStore(sources=sources, hosts=hosts)


def save_fetch_state(path: Path, store: FetchStateStore) -> None:
    """Atomically write ``store`` to ``path`` as formatted UTF-8 JSON."""
    payload = {
        "version": 1,
        "sources": {
            sid: {
                "last_attempt_at": (
                    st.last_attempt_at.astimezone(UTC).isoformat()
                    if st.last_attempt_at is not None
                    else None
                ),
                "last_ok_at": (
                    st.last_ok_at.astimezone(UTC).isoformat() if st.last_ok_at is not None else None
                ),
                "etag": st.etag,
                "last_modified": st.last_modified,
                "sha256": st.sha256,
                "state": st.state,
                "payload_path": st.payload_path,
                "address": st.address,
            }
            for sid, st in sorted(store.sources.items())
        },
        "hosts": {
            host: {
                "pause_seconds": hst.pause_seconds,
                "backoff_until": (
                    hst.backoff_until.astimezone(UTC).isoformat()
                    if hst.backoff_until is not None
                    else None
                ),
                "consecutive_refusals": hst.consecutive_refusals,
                "last_refusal_at": (
                    hst.last_refusal_at.astimezone(UTC).isoformat()
                    if hst.last_refusal_at is not None
                    else None
                ),
            }
            for host, hst in sorted(store.hosts.items())
        },
    }
    raw = (json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    write_bytes_atomic(path, raw)


def write_fetch_record(out_dir: Path, record: FetchRecord) -> Path:
    """Atomically write ``<out_dir>/<source_id>.fetch.json``."""
    payload = {
        "source_id": record.source_id,
        "fetched_at": record.fetched_at.astimezone(UTC).isoformat(),
        "address": record.address,
        "sha256": record.sha256,
        "state": record.state,
        "http_status": record.http_status,
        "etag": record.etag,
        "last_modified": record.last_modified,
        "file": record.file,
    }
    target = out_dir / f"{record.source_id}.fetch.json"
    raw = (json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    write_bytes_atomic(target, raw)
    return target


def read_fetch_record(path: Path) -> FetchRecord:
    """Read and validate one ``<source_id>.fetch.json`` metadata file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        msg = f"{path}: fetch metadata must be a JSON object"
        raise ValueError(msg)
    source_id = raw.get("source_id")
    if not isinstance(source_id, str) or not source_id.strip():
        msg = f"{path}: missing or invalid 'source_id'"
        raise ValueError(msg)
    fetched_at_raw = raw.get("fetched_at")
    if not isinstance(fetched_at_raw, str):
        msg = f"{path}: missing or invalid 'fetched_at'"
        raise ValueError(msg)
    address = raw.get("address")
    if not isinstance(address, str) or not address.strip():
        msg = f"{path}: missing or invalid 'address'"
        raise ValueError(msg)
    state_raw = raw.get("state")
    if not isinstance(state_raw, str) or state_raw not in VALID_FETCH_RECORD_STATES:
        msg = f"{path}: invalid fetch state {state_raw!r}"
        raise ValueError(msg)
    http_status = raw.get("http_status")
    if http_status is not None and (
        isinstance(http_status, bool) or not isinstance(http_status, int)
    ):
        msg = f"{path}: 'http_status' must be an integer or null"
        raise ValueError(msg)
    return FetchRecord(
        source_id=source_id,
        fetched_at=parse_fetched_at(fetched_at_raw).astimezone(UTC),
        address=address,
        sha256=_parse_opt_str(raw.get("sha256"), path, "sha256"),
        state=cast(FetchRecordState, state_raw),
        http_status=http_status,
        etag=_parse_opt_str(raw.get("etag"), path, "etag"),
        last_modified=_parse_opt_str(raw.get("last_modified"), path, "last_modified"),
        file=_parse_opt_str(raw.get("file"), path, "file"),
    )
