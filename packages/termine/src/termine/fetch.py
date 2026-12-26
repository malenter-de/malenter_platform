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
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from termine.config import FetchSettings
from termine.fetch_state import (
    FetchRecord,
    FetchStateStore,
    SourceFetchState,
    clear_host_backoff,
    is_host_paused,
    is_source_due,
    load_fetch_state,
    record_host_refusal,
    save_fetch_state,
    write_bytes_atomic,
    write_fetch_record,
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


@dataclass(frozen=True, slots=True)
class FetchSourceOutcome:
    """Outcome of evaluating or fetching one declared source in a round."""

    source_id: str
    action: str
    state: str
    reason: str | None = None
    http_status: int | None = None
    record_path: Path | None = None
    payload_path: Path | None = None


@dataclass(frozen=True, slots=True)
class FetchRoundResult:
    """Summary of one standalone fetch run."""

    fetched_at: datetime
    out_dir: Path
    state_path: Path
    outcomes: tuple[FetchSourceOutcome, ...]

    @property
    def left_out(self) -> tuple[FetchSourceOutcome, ...]:
        """Sources intentionally not fetched by this round, with their reasons."""
        return tuple(o for o in self.outcomes if o.action == "left_out")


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


def _parse_retry_after(header_val: str | None, *, now: datetime) -> int | None:
    if not header_val:
        return None
    cleaned = header_val.strip()
    if cleaned.isdigit():
        val = int(cleaned)
        return val if val > 0 else None
    try:
        target = parsedate_to_datetime(cleaned)
    except ValueError, TypeError, OverflowError:
        return None
    if target.tzinfo is None:
        target = target.replace(tzinfo=UTC)
    delta = int((target.astimezone(UTC) - now.astimezone(UTC)).total_seconds())
    return delta if delta > 0 else None


def _body_matches_refusal(data: bytes, refusal_texts: tuple[str, ...]) -> bool:
    if not refusal_texts or not data:
        return False
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    folded = text.casefold()
    return any(marker.casefold() in folded for marker in refusal_texts if marker)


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
) -> httpx.Client:
    transport = httpx.HTTPTransport(local_address="0.0.0.0", verify=verify)
    timeout = httpx.Timeout(settings.timeout_seconds)
    return httpx.Client(
        transport=transport,
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": settings.user_agent},
    )


def _fetch_one_url(
    client: httpx.Client,
    url: str,
    *,
    declared_host: str,
    declared_port: int,
    etag: str | None,
    last_modified: str | None,
    max_bytes: int,
    max_redirects: int,
    timeout_seconds: float,
) -> tuple[str, int | None, bytes | None, httpx.Headers, str | None]:
    """Perform one bounded GET with strict https + declared-host redirects and total deadline."""
    current_url = url
    headers: dict[str, str] = {}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    deadline = time.monotonic() + timeout_seconds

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
            return ("unreachable", None, None, httpx.Headers(), "redirect outside declared host")

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return ("unreachable", None, None, httpx.Headers(), "request timed out")

        try:
            with client.stream(
                "GET", current_url, headers=headers, timeout=httpx.Timeout(remaining)
            ) as resp:
                status = resp.status_code
                resp_headers = resp.headers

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
                        return ("unreachable", status, None, resp_headers, "too many redirects")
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
                        return ("unreachable", status, None, resp_headers, "redirect outside https")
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
                        return ("unreachable", None, None, httpx.Headers(), "request timed out")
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
            return ("unreachable", None, None, httpx.Headers(), "request timed out")
        except httpx.HTTPError:
            return ("unreachable", None, None, httpx.Headers(), "network or TLS error")

    return ("unreachable", None, None, httpx.Headers(), "too many redirects")


def fetch_sources(
    sources: Mapping[str, CalendarSource],
    *,
    settings: FetchSettings,
    out_dir: Path,
    state_path: Path,
    as_of: datetime | None = None,
    verify: bool | ssl.SSLContext = True,
    sleep_fn: Callable[[float], None] = time.sleep,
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

    with _build_ipv4_client(settings, verify=verify) as client:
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
            use_validators = prev_source is not None and cached_bytes is not None

            kind, http_status, body, resp_headers, detail = _fetch_one_url(
                client,
                src.address,
                declared_host=host,
                declared_port=declared_port,
                etag=prev_source.etag if use_validators and prev_source is not None else None,
                last_modified=(
                    prev_source.last_modified
                    if use_validators and prev_source is not None
                    else None
                ),
                max_bytes=settings.max_bytes,
                max_redirects=settings.max_redirects,
                timeout_seconds=settings.timeout_seconds,
            )

            resp_etag = resp_headers.get("etag") or (prev_source.etag if prev_source else None)
            resp_lm = resp_headers.get("last-modified") or (
                prev_source.last_modified if prev_source else None
            )
            retry_after = _parse_retry_after(resp_headers.get("retry-after"), now=now)

            is_status_refusal = http_status in _REFUSAL_STATUSES or (
                http_status == 503 and retry_after is not None
            )
            is_body_refusal = body is not None and _body_matches_refusal(
                body, src.quirks.refusal_texts
            )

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
                sha = hashlib.sha256(body).hexdigest() if body else None
                store.sources[source_id] = SourceFetchState(
                    last_attempt_at=now,
                    last_ok_at=prev_source.last_ok_at if prev_source else None,
                    etag=prev_source.etag if prev_source else None,
                    last_modified=prev_source.last_modified if prev_source else None,
                    sha256=prev_source.sha256 if prev_source else None,
                    state="refused",
                    payload_path=prev_source.payload_path if prev_source else None,
                )
                record = FetchRecord(
                    source_id=source_id,
                    fetched_at=now,
                    address=src.address,
                    sha256=sha,
                    state="refused",
                    http_status=http_status,
                    etag=resp_headers.get("etag"),
                    last_modified=resp_headers.get("last-modified"),
                    file=None,
                )
                rec_path = write_fetch_record(out_dir, record)
                save_fetch_state(state_path, store)
                outcomes.append(
                    FetchSourceOutcome(
                        source_id=source_id,
                        action="fetched",
                        state="refused",
                        reason=f"refused (pause {updated_backoff.pause_seconds}s)",
                        http_status=http_status,
                        record_path=rec_path,
                    )
                )
                continue

            if kind == "not_modified":
                clear_host_backoff(store, host)
                payload_name_304: str | None = None
                payload_path_304: Path | None = None
                if cached_bytes is not None:
                    ext = SOURCE_FORMAT_EXTENSIONS[src.format]
                    payload_name_304 = f"{source_id}{ext}"
                    payload_path_304 = out_dir / payload_name_304
                    write_bytes_atomic(payload_path_304, cached_bytes)
                store.sources[source_id] = SourceFetchState(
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
                )
                record = FetchRecord(
                    source_id=source_id,
                    fetched_at=now,
                    address=src.address,
                    sha256=prev_source.sha256 if prev_source else None,
                    state="not_modified",
                    http_status=304,
                    etag=resp_etag,
                    last_modified=resp_lm,
                    file=payload_name_304,
                )
                rec_path = write_fetch_record(out_dir, record)
                save_fetch_state(state_path, store)
                outcomes.append(
                    FetchSourceOutcome(
                        source_id=source_id,
                        action="fetched",
                        state="not_modified",
                        http_status=304,
                        record_path=rec_path,
                        payload_path=payload_path_304,
                    )
                )
                continue

            if kind == "ok" and body is not None:
                clear_host_backoff(store, host)
                ext = SOURCE_FORMAT_EXTENSIONS[src.format]
                payload_name = f"{source_id}{ext}"
                payload_path = out_dir / payload_name
                write_bytes_atomic(payload_path, body)
                sha = hashlib.sha256(body).hexdigest()
                store.sources[source_id] = SourceFetchState(
                    last_attempt_at=now,
                    last_ok_at=now,
                    etag=resp_headers.get("etag"),
                    last_modified=resp_headers.get("last-modified"),
                    sha256=sha,
                    state="ok",
                    payload_path=str(payload_path.resolve()),
                )
                record = FetchRecord(
                    source_id=source_id,
                    fetched_at=now,
                    address=src.address,
                    sha256=sha,
                    state="ok",
                    http_status=http_status,
                    etag=resp_headers.get("etag"),
                    last_modified=resp_headers.get("last-modified"),
                    file=payload_name,
                )
                rec_path = write_fetch_record(out_dir, record)
                save_fetch_state(state_path, store)
                outcomes.append(
                    FetchSourceOutcome(
                        source_id=source_id,
                        action="fetched",
                        state="ok",
                        http_status=http_status,
                        record_path=rec_path,
                        payload_path=payload_path,
                    )
                )
                continue

            fail_state = "unreadable" if kind == "size_exceeded" else "unreachable"
            store.sources[source_id] = SourceFetchState(
                last_attempt_at=now,
                last_ok_at=prev_source.last_ok_at if prev_source else None,
                etag=prev_source.etag if prev_source else None,
                last_modified=prev_source.last_modified if prev_source else None,
                sha256=prev_source.sha256 if prev_source else None,
                state=fail_state,
                payload_path=prev_source.payload_path if prev_source else None,
            )
            record = FetchRecord(
                source_id=source_id,
                fetched_at=now,
                address=src.address,
                sha256=None,
                state=fail_state,
                http_status=http_status,
                etag=None,
                last_modified=None,
                file=None,
            )
            rec_path = write_fetch_record(out_dir, record)
            save_fetch_state(state_path, store)
            outcomes.append(
                FetchSourceOutcome(
                    source_id=source_id,
                    action="fetched",
                    state=fail_state,
                    reason=detail,
                    http_status=http_status,
                    record_path=rec_path,
                )
            )

    save_fetch_state(state_path, store)
    return FetchRoundResult(
        fetched_at=now,
        out_dir=out_dir,
        state_path=state_path,
        outcomes=tuple(outcomes),
    )
