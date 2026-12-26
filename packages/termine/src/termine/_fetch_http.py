"""Per-request wall-clock deadline wrapper for ``httpx.HTTPTransport``.

``httpx.Timeout`` resets its timer on every individual socket read, so a server
that trickles response headers or body bytes one at a time holds a connection
(and the round's file and database locks) far beyond ``timeout_seconds``.
Wrapping the transport's synchronous network backend clamps every ``connect``,
TLS handshake, ``write`` and ``read`` call to one shared monotonic wall-clock
deadline and closes the socket immediately when the deadline expires, without
spawning extra threads or leaking sockets.
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

from termine.fetch_state import (
    FetchRecord,
    FetchRecordState,
    FetchStateStore,
    SourceFetchState,
    save_fetch_state,
    write_fetch_record,
)


@dataclass(slots=True)
class DeadlineBox:
    """Shared mutable monotonic deadline for the currently active request."""

    deadline: float | None = None

    def clamp(self, requested: float | None, *, on_connect: bool = False) -> float | None:
        """Return remaining seconds until ``deadline``, or raise an ``httpx`` timeout."""
        if self.deadline is None:
            return requested
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            msg = "request deadline exceeded"
            if on_connect:
                raise httpx.ConnectTimeout(msg)
            raise httpx.ReadTimeout(msg)
        if requested is None:
            return remaining
        return min(requested, remaining)


class _DeadlineStream:
    """NetworkStream proxy clamping every I/O operation to ``DeadlineBox``."""

    def __init__(self, inner: Any, box: DeadlineBox) -> None:
        self._inner = inner
        self._box = box

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        try:
            eff = self._box.clamp(timeout)
        except httpx.TimeoutException:
            with contextlib.suppress(Exception):
                self._inner.close()
            raise
        return self._inner.read(max_bytes, timeout=eff)  # type: ignore[no-any-return]

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        try:
            eff = self._box.clamp(timeout)
        except httpx.TimeoutException:
            with contextlib.suppress(Exception):
                self._inner.close()
            raise
        self._inner.write(buffer, timeout=eff)

    def close(self) -> None:
        self._inner.close()

    def start_tls(
        self,
        ssl_context: Any,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> _DeadlineStream:
        try:
            eff = self._box.clamp(timeout, on_connect=True)
        except httpx.TimeoutException:
            with contextlib.suppress(Exception):
                self._inner.close()
            raise
        tls_stream = self._inner.start_tls(
            ssl_context,
            server_hostname=server_hostname,
            timeout=eff,
        )
        return _DeadlineStream(tls_stream, self._box)

    def get_extra_info(self, info: str) -> Any:
        return self._inner.get_extra_info(info)


class _DeadlineBackend:
    """NetworkBackend proxy wrapping every connected stream in ``_DeadlineStream``."""

    def __init__(self, inner: Any, box: DeadlineBox) -> None:
        self._inner = inner
        self._box = box

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> _DeadlineStream:
        eff = self._box.clamp(timeout, on_connect=True)
        stream = self._inner.connect_tcp(
            host,
            port,
            timeout=eff,
            local_address=local_address,
            socket_options=socket_options,
        )
        return _DeadlineStream(stream, self._box)

    def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Any = None,
    ) -> _DeadlineStream:
        eff = self._box.clamp(timeout, on_connect=True)
        stream = self._inner.connect_unix_socket(
            path,
            timeout=eff,
            socket_options=socket_options,
        )
        return _DeadlineStream(stream, self._box)

    def sleep(self, seconds: float) -> None:
        self._inner.sleep(seconds)


def attach_deadline_backend(transport: httpx.HTTPTransport) -> DeadlineBox:
    """Attach a shared wall-clock ``DeadlineBox`` to ``transport``'s connection pool."""
    box = DeadlineBox()
    pool = getattr(transport, "_pool", None)
    inner_backend = getattr(pool, "_network_backend", None)
    if pool is not None and inner_backend is not None:
        pool._network_backend = _DeadlineBackend(inner_backend, box)
    return box


def sanitize_header_validator(value: str | None) -> str | None:
    """Keep only single-line ASCII validator headers (``ETag`` / ``Last-Modified``)."""
    if not value:
        return None
    cleaned = value.strip()
    if not cleaned or not cleaned.isascii() or any(ch in cleaned for ch in ("\r", "\n", "\x00")):
        return None
    return cleaned


def parse_retry_after(header_val: str | None, *, now: datetime) -> int | None:
    """Parse an HTTP ``Retry-After`` header (seconds or HTTP-date) into positive seconds."""
    if not header_val:
        return None
    cleaned = header_val.strip()
    if cleaned.isascii() and cleaned.isdecimal():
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


def keep_prev_state(
    prev_source: SourceFetchState | None,
    *,
    now: datetime,
    state: str,
) -> SourceFetchState:
    """Preserve validators and cached payload while recording a non-ok attempt."""
    return SourceFetchState(
        last_attempt_at=now,
        last_ok_at=prev_source.last_ok_at if prev_source else None,
        etag=prev_source.etag if prev_source else None,
        last_modified=prev_source.last_modified if prev_source else None,
        sha256=prev_source.sha256 if prev_source else None,
        state=state,
        payload_path=prev_source.payload_path if prev_source else None,
        address=prev_source.address if prev_source else None,
    )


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


def persist_fetched_outcome(
    store: FetchStateStore,
    *,
    state_path: Path,
    out_dir: Path,
    source_id: str,
    address: str,
    now: datetime,
    state: FetchRecordState,
    http_status: int | None,
    source_state: SourceFetchState,
    record_sha256: str | None,
    record_etag: str | None,
    record_last_modified: str | None,
    payload_path: Path | None = None,
    reason: str | None = None,
) -> FetchSourceOutcome:
    """Update ``store``, write ``<source_id>.fetch.json``, save ``state_path`` and return outcome."""
    store.sources[source_id] = source_state
    record = FetchRecord(
        source_id=source_id,
        fetched_at=now,
        address=address,
        sha256=record_sha256,
        state=state,
        http_status=http_status,
        etag=record_etag,
        last_modified=record_last_modified,
        file=payload_path.name if payload_path is not None else None,
    )
    rec_path = write_fetch_record(out_dir, record)
    save_fetch_state(state_path, store)
    return FetchSourceOutcome(
        source_id=source_id,
        action="fetched",
        state=state,
        reason=reason,
        http_status=http_status,
        record_path=rec_path,
        payload_path=payload_path,
    )
