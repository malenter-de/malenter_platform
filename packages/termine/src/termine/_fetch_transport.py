"""Bounded IPv4 HTTPS transport helpers for :mod:`termine.fetch` and collected readings."""

from __future__ import annotations

import ssl
import time
from datetime import datetime
from urllib.parse import urljoin, urlsplit

import httpx

from termine._fetch_http import (
    DeadlineBox,
    attach_deadline_backend,
    parse_retry_after,
)
from termine.config import FetchSettings

REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})
REFUSAL_STATUSES: frozenset[int] = frozenset({401, 403, 429, 451})


def effective_port(scheme: str, port: int | None) -> int:
    """Return the explicit port or default port for ``https`` (443) / ``http`` (80)."""
    if port is not None:
        return port
    return 443 if scheme == "https" else 80


def build_ipv4_client(
    settings: FetchSettings,
    *,
    verify: bool | ssl.SSLContext = True,
) -> tuple[httpx.Client, DeadlineBox]:
    """Create a strict IPv4 ``httpx.Client`` with a wall-clock ``DeadlineBox``."""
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


def fetch_one_url(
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
    allow_cross_host_redirects: bool = False,
) -> tuple[str, int | None, bytes | None, httpx.Headers, str | None]:
    """Perform one bounded GET with strict https redirects and total wall-clock deadline."""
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
            if not allow_cross_host_redirects and (
                parsed.hostname.lower() != declared_host
                or effective_port("https", parsed_port) != declared_port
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

            req_headers = headers
            if allow_cross_host_redirects and (
                parsed.hostname.lower() != declared_host
                or effective_port("https", parsed_port) != declared_port
            ):
                req_headers = {}

            received_status: int | None = None
            received_headers = httpx.Headers()
            try:
                with client.stream(
                    "GET", current_url, headers=req_headers, timeout=httpx.Timeout(remaining)
                ) as resp:
                    status = resp.status_code
                    resp_headers = resp.headers
                    received_status = status
                    received_headers = resp_headers

                    if status in REDIRECT_STATUSES:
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
                        if not allow_cross_host_redirects and (
                            next_parsed.hostname.lower() != declared_host
                            or effective_port("https", next_port) != declared_port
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
                    if status in REFUSAL_STATUSES or (status == 503 and retry_after is not None):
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
