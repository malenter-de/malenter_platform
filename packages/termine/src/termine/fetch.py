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
import ssl
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from event_feeds import decode_for_scan, has_refusal_marker
from termine._fetch_http import (
    DeadlineBox,
    FetchRoundResult,
    FetchSourceOutcome,
    attach_deadline_backend,
    keep_prev_state,
    parse_retry_after,
    persist_fetched_outcome,
    sanitize_header_validator,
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

_REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})
_REFUSAL_STATUSES: frozenset[int] = frozenset({401, 403, 429, 451})


class FetchError(RuntimeError):
    """Raised on an unrecoverable setup or I/O error in the fetch step."""


def left_out_reason(source: CalendarSource) -> str | None:
    """Return why a source is left out of local fetching, or ``None`` if eligible."""
    if source.release is None:
        return "no [release]"
    if source.format == "page":
        return "format is page"
    if source.original.public:
        return "original.public is true"
    return None


def _effective_port(scheme: str, port: int | None) -> int:
    if port is not None:
        return port
    return 443 if scheme == "https" else 80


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


def _build_ipv4_client(
    settings: FetchSettings,
    *,
    verify: bool | ssl.SSLContext = True,
) -> tuple[httpx.Client, DeadlineBox]:
    transport = httpx.HTTPTransport(local_address="0.0.0.0", verify=verify)
    deadline_box = attach_deadline_backend(transport)
    timeout = httpx.Timeout(settings.timeout_seconds)
    client = httpx.Client(
        transport=transport,
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": settings.user_agent},
    )
    return (client, deadline_box)


def _fetch_one_url(
    client: httpx.Client,
    deadline_box: DeadlineBox,
    url: str,
    *,
    declared_host: str,
    declared_port: int,
    etag: str | None,
    last_modified: str | None,
    max_bytes: int,
    max_redirects: int,
    timeout_seconds: float,
    now: datetime,
) -> tuple[str, int | None, bytes | None, httpx.Headers, str | None]:
    """Perform one bounded GET with strict https + declared-host redirects and total deadline."""
    current_url = url
    headers: dict[str, str] = {}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    # Per-read httpx.Timeout resets on every chunk/header byte; DeadlineBox clamps every
    # connect, TLS handshake, header read, redirect hop and body read to one wall-clock deadline.
    deadline = time.monotonic() + timeout_seconds
    deadline_box.deadline = deadline
    try:
        for hop in range(max_redirects + 1):
            try:
                parsed = urlsplit(current_url)
                parsed_port = parsed.port
            except ValueError:
                return ("unreachable", None, None, httpx.Headers(), "malformed address")
            if parsed.scheme.lower() != "https" or not parsed.hostname:
                return ("unreachable", None, None, httpx.Headers(), "address is not https")
            if (
                parsed.hostname.lower() != declared_host
                or _effective_port("https", parsed_port) != declared_port
            ):
                return (
                    "unreachable",
                    None,
                    None,
                    httpx.Headers(),
                    "redirect outside declared host",
                )

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return ("unreachable", None, None, httpx.Headers(), "request timed out")

            received_status: int | None = None
            received_headers = httpx.Headers()
            try:
                with client.stream(
                    "GET", current_url, headers=headers, timeout=httpx.Timeout(remaining)
                ) as resp:
                    status = resp.status_code
                    resp_headers = resp.headers
                    received_status = status
                    received_headers = resp_headers

                    if status in _REDIRECT_STATUSES:
                        location = resp_headers.get("location")
                        if not location:
                            return (
                                "unreachable",
                                status,
                                None,
                                resp_headers,
                                "redirect missing Location header",
                            )
                        if hop >= max_redirects:
                            return (
                                "unreachable",
                                status,
                                None,
                                resp_headers,
                                "too many redirects",
                            )
                        try:
                            next_url = urljoin(current_url, location.strip())
                            next_parsed = urlsplit(next_url)
                            next_port = next_parsed.port
                        except ValueError:
                            return (
                                "unreachable",
                                status,
                                None,
                                resp_headers,
                                "malformed redirect Location",
                            )
                        if next_parsed.scheme.lower() != "https" or not next_parsed.hostname:
                            return (
                                "unreachable",
                                status,
                                None,
                                resp_headers,
                                "redirect outside https",
                            )
                        if (
                            next_parsed.hostname.lower() != declared_host
                            or _effective_port("https", next_port) != declared_port
                        ):
                            return (
                                "unreachable",
                                status,
                                None,
                                resp_headers,
                                "redirect outside declared host",
                            )
                        current_url = next_url
                        continue

                    if status == 304:
                        return ("not_modified", 304, None, resp_headers, None)

                    # Status decides refusal before reading the body so a slow/broken refusal
                    # body still ends requests to this host and persists its backoff pause.
                    retry_after = parse_retry_after(resp_headers.get("retry-after"), now=now)
                    if status in _REFUSAL_STATUSES or (status == 503 and retry_after is not None):
                        return ("refused_status", status, None, resp_headers, f"HTTP {status}")

                    raw_cl = resp_headers.get("content-length")
                    if raw_cl is not None and raw_cl.strip().isdigit() and int(raw_cl) > max_bytes:
                        return (
                            "size_exceeded",
                            status,
                            None,
                            resp_headers,
                            f"response exceeds size limit ({max_bytes} bytes)",
                        )

                    buf = bytearray()
                    for chunk in resp.iter_bytes():
                        if time.monotonic() > deadline:
                            return (
                                "unreachable",
                                status,
                                None,
                                resp_headers,
                                "request timed out",
                            )
                        buf.extend(chunk)
                        if len(buf) > max_bytes:
                            return (
                                "size_exceeded",
                                status,
                                None,
                                resp_headers,
                                f"response exceeds size limit ({max_bytes} bytes)",
                            )
                    body = bytes(buf)
                    if 200 <= status < 300:
                        return ("ok", status, body, resp_headers, None)
                    return ("http_error", status, body, resp_headers, f"HTTP {status}")
            except httpx.TimeoutException:
                return ("unreachable", received_status, None, received_headers, "request timed out")
            except httpx.HTTPError:
                return (
                    "unreachable",
                    received_status,
                    None,
                    received_headers,
                    "network or TLS error",
                )

        return ("unreachable", None, None, httpx.Headers(), "too many redirects")
    finally:
        deadline_box.deadline = None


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
            skip_why = left_out_reason(src)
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
            if not is_source_due(prev_source, src.every, now=now):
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
