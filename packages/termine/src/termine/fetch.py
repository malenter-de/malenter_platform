"""Standalone calendar source fetcher for ``termine``.

Opens no database and holds no upload login. Fetches eligible sources over
IPv4 with the instance's neutral user agent, one request per host at a time,
sending ``If-None-Match`` and ``If-Modified-Since``, enforcing time and size
limits, restricting redirects to ``https`` on the declared host, honouring
each source's ``every`` cadence, and stopping all further requests to a host
on refusal while doubling its persistent pause up to one day.
"""

from __future__ import annotations

import hashlib
import json
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from event_feeds import decode_for_scan, has_refusal_marker
from malenter.load import parse_fetched_at
from termine._fetch_http import (
    FetchRoundResult,
    FetchSourceOutcome,
    keep_prev_state,
    parse_retry_after,
    persist_fetched_outcome,
    sanitize_header_validator,
)
from termine._fetch_transport import (
    REDIRECT_STATUSES as _REDIRECT_STATUSES,
)
from termine._fetch_transport import (
    REFUSAL_STATUSES as _REFUSAL_STATUSES,
)
from termine._fetch_transport import (
    build_ipv4_client as _build_ipv4_client,
)
from termine._fetch_transport import (
    effective_port as _effective_port,
)
from termine._fetch_transport import (
    fetch_one_url as _fetch_one_url,
)
from termine.config import FetchSettings
from termine.fetch_state import (
    FetchRecordState,
    FetchStateStore,
    SourceFetchState,
    clear_host_backoff,
    is_host_paused,
    is_source_due,
    load_fetch_state,
    record_host_refusal,
    save_fetch_state,
    write_bytes_atomic,
)
from termine.sources import CalendarSource

SOURCE_FORMAT_EXTENSIONS: Mapping[str, str] = {
    "ical": ".ics",
    "rss": ".rss",
    "tribe": ".json",
    "destination_one": ".json",
    "jsonld": ".html",
}

__all__ = [
    "SOURCE_FORMAT_EXTENSIONS",
    "_REDIRECT_STATUSES",
    "_REFUSAL_STATUSES",
    "FetchError",
    "FetchReportEntry",
    "FetchRoundResult",
    "FetchSourceOutcome",
    "_build_ipv4_client",
    "_effective_port",
    "_fetch_one_url",
    "fetch_sources",
    "left_out_reason",
    "read_fetch_report",
    "write_fetch_report",
]


@dataclass(frozen=True, slots=True)
class FetchReportEntry:
    """One privacy-safe per-source outcome entry in a fetch report JSON."""

    source_id: str
    action: str
    state: str
    http_status: int | None


class FetchError(RuntimeError):
    """Raised on an unrecoverable setup or I/O error in the fetch step."""


def left_out_reason(source: CalendarSource, *, collected_only: bool = False) -> str | None:
    """Return why a source is left out of fetching, or ``None`` if eligible."""
    if source.release is None:
        return "no [release]"
    if source.format == "page":
        return "format is page"
    if collected_only:
        if not source.original.public:
            return "original.public is false"
        return None
    if source.original.public:
        return "original.public is true"
    return None


def write_fetch_report(path: Path, result: FetchRoundResult) -> None:
    """Write a privacy-safe JSON summary of ``result`` (ids, actions, states, statuses)."""
    payload = {
        "version": 1,
        "fetched_at": result.fetched_at.astimezone(UTC).isoformat(),
        "outcomes": [
            {
                "source_id": o.source_id,
                "action": o.action,
                "state": o.state,
                "http_status": o.http_status,
            }
            for o in result.outcomes
        ],
    }
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    write_bytes_atomic(path, raw)


def read_fetch_report(path: Path) -> tuple[datetime, dict[str, FetchReportEntry]]:
    """Read a privacy-safe fetch report written by :func:`write_fetch_report`."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"{path.name}: could not parse fetch report JSON: {exc}"
        raise FetchError(msg) from exc
    if not isinstance(raw, dict):
        msg = f"{path.name}: fetch report must be a JSON object"
        raise FetchError(msg)
    fetched_raw = raw.get("fetched_at")
    outcomes_raw = raw.get("outcomes")
    if not isinstance(fetched_raw, str) or not isinstance(outcomes_raw, list):
        msg = f"{path.name}: fetch report missing 'fetched_at' or 'outcomes'"
        raise FetchError(msg)
    try:
        fetched_at = parse_fetched_at(fetched_raw).astimezone(UTC)
    except ValueError as exc:
        msg = f"{path.name}: invalid fetched_at: {exc}"
        raise FetchError(msg) from exc
    entries: dict[str, FetchReportEntry] = {}
    for item in outcomes_raw:
        if not isinstance(item, dict):
            msg = f"{path.name}: outcome entry must be an object"
            raise FetchError(msg)
        sid = item.get("source_id")
        action = item.get("action")
        state = item.get("state")
        http_status = item.get("http_status")
        if not isinstance(sid, str) or not isinstance(action, str) or not isinstance(state, str):
            msg = f"{path.name}: outcome entry missing string source_id/action/state"
            raise FetchError(msg)
        if http_status is not None and (
            isinstance(http_status, bool) or not isinstance(http_status, int)
        ):
            msg = f"{path.name}: outcome http_status must be an integer or null"
            raise FetchError(msg)
        entries[sid] = FetchReportEntry(
            source_id=sid,
            action=action,
            state=state,
            http_status=http_status,
        )
    return (fetched_at, entries)


def _cached_payload_bytes(prev_source: SourceFetchState | None) -> bytes | None:
    if prev_source is None or not prev_source.payload_path:
        return None
    cached = Path(prev_source.payload_path)
    if not cached.is_file():
        return None
    try:
        with cached.open("rb") as handle:
            data = handle.read()
    except OSError:
        return None
    if prev_source.sha256 and hashlib.sha256(data).hexdigest() != prev_source.sha256:
        return None
    return data


def fetch_sources(
    sources: Mapping[str, CalendarSource],
    *,
    settings: FetchSettings,
    out_dir: Path,
    state_path: Path,
    as_of: datetime | None = None,
    verify: bool | ssl.SSLContext = True,
    sleep_fn: Callable[[float], None] = time.sleep,
    on_record_written: Callable[[str, Path], None] | None = None,
    collected_only: bool = False,
    grace_seconds: int | None = None,
) -> FetchRoundResult:
    """Fetch all eligible, due calendar sources into ``out_dir`` and update ``state_path``.

    Opens no database and uses no upload credentials.
    """
    now = (as_of if as_of is not None else datetime.now(UTC)).astimezone(UTC)
    out_dir.mkdir(parents=True, exist_ok=True)
    store: FetchStateStore = load_fetch_state(state_path)

    outcomes: list[FetchSourceOutcome] = []
    refused_hosts_in_round: set[str] = set()
    requested_hosts_in_round: set[str] = set()

    client, deadline_box = _build_ipv4_client(settings, verify=verify)
    with client:
        for source_id in sorted(sources):
            src = sources[source_id]
            skip_why = left_out_reason(src, collected_only=collected_only)
            if skip_why is not None:
                outcomes.append(
                    FetchSourceOutcome(
                        source_id=source_id,
                        action="left_out",
                        state="left_out",
                        reason=skip_why,
                    )
                )
                continue

            parsed = urlsplit(src.address)
            host = (parsed.hostname or "").lower()
            declared_port = _effective_port(parsed.scheme.lower(), parsed.port)

            if host in refused_hosts_in_round:
                outcomes.append(
                    FetchSourceOutcome(
                        source_id=source_id,
                        action="host_refused",
                        state="refused",
                        reason="host refused earlier in round",
                    )
                )
                continue

            host_state = store.hosts.get(host)
            if is_host_paused(host_state, now=now):
                assert host_state is not None and host_state.backoff_until is not None
                outcomes.append(
                    FetchSourceOutcome(
                        source_id=source_id,
                        action="backoff",
                        state="refused",
                        reason=f"host paused until {host_state.backoff_until.isoformat()}",
                    )
                )
                continue

            prev_source = store.sources.get(source_id)
            if not is_source_due(prev_source, src.every, now=now, grace_seconds=grace_seconds):
                outcomes.append(
                    FetchSourceOutcome(
                        source_id=source_id,
                        action="not_due",
                        state="not_due",
                        reason=f"not due (every {src.every})",
                    )
                )
                continue

            if host in requested_hosts_in_round and settings.delay_seconds > 0:
                sleep_fn(settings.delay_seconds)
            requested_hosts_in_round.add(host)

            cached_bytes = _cached_payload_bytes(prev_source)
            same_address = prev_source is not None and prev_source.address == src.address
            use_validators = same_address and cached_bytes is not None
            send_etag = (
                sanitize_header_validator(prev_source.etag)
                if use_validators and prev_source is not None
                else None
            )
            send_lm = (
                sanitize_header_validator(prev_source.last_modified)
                if use_validators and prev_source is not None
                else None
            )

            try:
                kind, http_status, body, resp_headers, detail = _fetch_one_url(
                    client,
                    deadline_box,
                    src.address,
                    declared_host=host,
                    declared_port=declared_port,
                    etag=send_etag,
                    last_modified=send_lm,
                    max_bytes=settings.max_bytes,
                    max_redirects=settings.max_redirects,
                    timeout_seconds=settings.timeout_seconds,
                    now=now,
                )
            except Exception:
                kind, http_status, body, resp_headers, detail = (
                    "unreachable",
                    None,
                    None,
                    httpx.Headers(),
                    "unexpected fetch error",
                )

            if kind == "not_modified" and send_etag is None and send_lm is None:
                # Nothing was asked conditionally: the stored file may be another address's.
                kind, detail = "unreachable", "HTTP 304 to an unconditional request"

            header_etag = sanitize_header_validator(resp_headers.get("etag"))
            header_lm = sanitize_header_validator(resp_headers.get("last-modified"))
            resp_etag = header_etag or (
                sanitize_header_validator(prev_source.etag)
                if same_address and prev_source
                else None
            )
            resp_lm = header_lm or (
                sanitize_header_validator(prev_source.last_modified)
                if same_address and prev_source
                else None
            )
            retry_after = parse_retry_after(resp_headers.get("retry-after"), now=now)

            is_status_refusal = (
                kind == "refused_status"
                or http_status in _REFUSAL_STATUSES
                or (http_status == 503 and retry_after is not None)
            )
            is_body_refusal = body is not None and has_refusal_marker(
                decode_for_scan(body), src.quirks
            )

            def _record_and_notify(outcome: FetchSourceOutcome, _sid: str = source_id) -> None:
                outcomes.append(outcome)
                if on_record_written is not None and outcome.record_path is not None:
                    on_record_written(_sid, outcome.record_path)

            if is_status_refusal or is_body_refusal:
                refused_hosts_in_round.add(host)
                updated_backoff = record_host_refusal(
                    store,
                    host,
                    now=now,
                    initial_pause_seconds=settings.initial_backoff_seconds,
                    max_pause_seconds=settings.max_backoff_seconds,
                    retry_after_seconds=retry_after,
                )
                _record_and_notify(
                    persist_fetched_outcome(
                        store,
                        state_path=state_path,
                        out_dir=out_dir,
                        source_id=source_id,
                        address=src.address,
                        now=now,
                        state="refused",
                        http_status=http_status,
                        source_state=keep_prev_state(prev_source, now=now, state="refused"),
                        record_sha256=hashlib.sha256(body).hexdigest() if body else None,
                        record_etag=header_etag,
                        record_last_modified=header_lm,
                        reason=f"refused (pause {updated_backoff.pause_seconds}s)",
                    )
                )
                continue

            if kind == "not_modified":
                clear_host_backoff(store, host)
                payload_path_304: Path | None = None
                if cached_bytes is not None:
                    payload_path_304 = (
                        out_dir / f"{source_id}{SOURCE_FORMAT_EXTENSIONS[src.format]}"
                    )
                    write_bytes_atomic(payload_path_304, cached_bytes)
                _record_and_notify(
                    persist_fetched_outcome(
                        store,
                        state_path=state_path,
                        out_dir=out_dir,
                        source_id=source_id,
                        address=src.address,
                        now=now,
                        state="not_modified",
                        http_status=304,
                        source_state=SourceFetchState(
                            last_attempt_at=now,
                            last_ok_at=now,
                            etag=resp_etag,
                            last_modified=resp_lm,
                            sha256=prev_source.sha256 if prev_source else None,
                            state="not_modified",
                            payload_path=(
                                str(payload_path_304.resolve())
                                if payload_path_304 is not None
                                else (prev_source.payload_path if prev_source else None)
                            ),
                            address=src.address,
                        ),
                        record_sha256=prev_source.sha256 if prev_source else None,
                        record_etag=resp_etag,
                        record_last_modified=resp_lm,
                        payload_path=payload_path_304,
                    )
                )
                continue

            if kind == "ok" and body is not None:
                clear_host_backoff(store, host)
                payload_path = out_dir / f"{source_id}{SOURCE_FORMAT_EXTENSIONS[src.format]}"
                write_bytes_atomic(payload_path, body)
                sha = hashlib.sha256(body).hexdigest()
                _record_and_notify(
                    persist_fetched_outcome(
                        store,
                        state_path=state_path,
                        out_dir=out_dir,
                        source_id=source_id,
                        address=src.address,
                        now=now,
                        state="ok",
                        http_status=http_status,
                        source_state=SourceFetchState(
                            last_attempt_at=now,
                            last_ok_at=now,
                            etag=header_etag,
                            last_modified=header_lm,
                            sha256=sha,
                            state="ok",
                            payload_path=str(payload_path.resolve()),
                            address=src.address,
                        ),
                        record_sha256=sha,
                        record_etag=header_etag,
                        record_last_modified=header_lm,
                        payload_path=payload_path,
                    )
                )
                continue

            fail_state: FetchRecordState = (
                "unreadable" if kind == "size_exceeded" else "unreachable"
            )
            _record_and_notify(
                persist_fetched_outcome(
                    store,
                    state_path=state_path,
                    out_dir=out_dir,
                    source_id=source_id,
                    address=src.address,
                    now=now,
                    state=fail_state,
                    http_status=http_status,
                    source_state=keep_prev_state(prev_source, now=now, state=fail_state),
                    record_sha256=None,
                    record_etag=None,
                    record_last_modified=None,
                    reason=detail,
                )
            )

    save_fetch_state(state_path, store)
    return FetchRoundResult(
        fetched_at=now,
        out_dir=out_dir,
        state_path=state_path,
        outcomes=tuple(outcomes),
    )
