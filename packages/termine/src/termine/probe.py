"""First-upload portal readiness probe for ``termine``.

Refuses the first upload while ``http://`` of the portal does not answer with
HTTP 301 to the exact same path on ``https://``, or while a probe ``.ics`` is
not served with media type ``text/calendar``.
"""

from __future__ import annotations

import contextlib
import ssl
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from termine.upload import FileUploader

_PROBE_TEMP_REL_PATH = "abo/probe-check.ics"
_PROBE_ICS_BYTES = (
    b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//malenter-probe//EN\r\nEND:VCALENDAR\r\n"
)


class PortalCheckError(RuntimeError):
    """Raised when the portal fails the first-upload HTTP-301 or text/calendar check."""


@dataclass(frozen=True, slots=True)
class PortalCheckResult:
    """Result of the first-upload portal readiness check."""

    skipped: bool
    probe_path: str
    http_status: int | None = None
    ics_content_type: str | None = None


def _normalize_probe_path(probe_path: str) -> str:
    return probe_path if probe_path.startswith("/") else f"/{probe_path}"


def _media_type(content_type: str | None) -> str:
    if not content_type:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def _check_http_301(
    client: httpx.Client,
    *,
    http_url: str,
    expected_https_url: str,
) -> int:
    try:
        resp = client.get(http_url)
    except httpx.HTTPError as exc:
        msg = f"First-upload check failed: HTTP probe could not connect ({type(exc).__name__})"
        raise PortalCheckError(msg) from None

    if resp.status_code != 301:
        msg = (
            f"First-upload check refused: http:// answered with HTTP {resp.status_code} "
            "instead of 301 to https://"
        )
        raise PortalCheckError(msg)

    raw_loc = resp.headers.get("location", "").strip()
    if not raw_loc:
        msg = "First-upload check refused: HTTP 301 response has no Location header"
        raise PortalCheckError(msg)

    resolved_loc = urljoin(http_url, raw_loc)
    if resolved_loc != expected_https_url:
        msg = (
            "First-upload check refused: HTTP 301 Location does not point to the same path "
            "on https://"
        )
        raise PortalCheckError(msg)
    return resp.status_code


def _check_https_ics_content_type(
    client: httpx.Client,
    *,
    https_url: str,
) -> tuple[int, str]:
    try:
        resp = client.get(https_url)
    except httpx.HTTPError as exc:
        msg = f"First-upload check failed: HTTPS probe could not connect ({type(exc).__name__})"
        raise PortalCheckError(msg) from None
    return (resp.status_code, _media_type(resp.headers.get("content-type")))


def check_portal_ready(
    portal_site: str,
    *,
    probe_path: str = "/abo/alles.ics",
    uploader: FileUploader | None = None,
    http_base_override: str | None = None,
    verify: bool | ssl.SSLContext = True,
    timeout_seconds: float = 15.0,
) -> PortalCheckResult:
    """Verify HTTP 301->HTTPS redirect and ``text/calendar`` serving of a probe ``.ics``.

    Runs the HTTP 301 check first without touching ``uploader``. If the target
    ``.ics`` path returns 404 (fresh webspace before the first feed upload) and
    ``uploader`` is supplied, uploads a temporary probe ``.ics`` at the fixed
    owned path ``abo/probe-check.ics``, verifies its ``Content-Type`` over
    HTTPS, and always deletes the temporary probe file afterwards.
    """
    site = portal_site.rstrip("/")
    parsed_site = urlsplit(site)
    if parsed_site.scheme.lower() != "https" or not parsed_site.hostname:
        msg = f"Portal site must be an https:// origin, got {portal_site!r}"
        raise PortalCheckError(msg)

    norm_path = _normalize_probe_path(probe_path)
    https_url = f"{site}{norm_path}"
    if http_base_override is not None:
        http_base = http_base_override.rstrip("/")
    else:
        http_base = f"http://{parsed_site.hostname}"
    http_url = f"{http_base}{norm_path}"

    transport = httpx.HTTPTransport(local_address="0.0.0.0", verify=verify)
    timeout = httpx.Timeout(timeout_seconds)
    with httpx.Client(
        transport=transport,
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        http_status = _check_http_301(
            client,
            http_url=http_url,
            expected_https_url=https_url,
        )

        ics_status, media = _check_https_ics_content_type(client, https_url=https_url)
        if ics_status == 200:
            if uploader is not None:
                with contextlib.suppress(Exception):
                    uploader.delete(_PROBE_TEMP_REL_PATH)
            if media != "text/calendar":
                msg = (
                    f"First-upload check refused: probe .ics served as {media or 'unknown'!r} "
                    "instead of 'text/calendar'"
                )
                raise PortalCheckError(msg)
            return PortalCheckResult(
                skipped=False,
                probe_path=norm_path,
                http_status=http_status,
                ics_content_type=media,
            )

        if ics_status == 404 and uploader is not None:
            temp_rel = _PROBE_TEMP_REL_PATH
            temp_path = f"/{temp_rel}"
            temp_https_url = f"{site}{temp_path}"
            temp_http_url = f"{http_base}{temp_path}"
            uploader.put_atomic(temp_rel, _PROBE_ICS_BYTES)
            try:
                _check_http_301(
                    client,
                    http_url=temp_http_url,
                    expected_https_url=temp_https_url,
                )
                p_status, p_media = _check_https_ics_content_type(client, https_url=temp_https_url)
            finally:
                with contextlib.suppress(Exception):
                    uploader.delete(temp_rel)
            if p_status != 200 or p_media != "text/calendar":
                msg = (
                    f"First-upload check refused: probe .ics returned HTTP {p_status} "
                    f"with Content-Type {p_media or 'unknown'!r} (expected 200 text/calendar)"
                )
                raise PortalCheckError(msg)
            return PortalCheckResult(
                skipped=False,
                probe_path=temp_path,
                http_status=http_status,
                ics_content_type=p_media,
            )

        msg = (
            f"First-upload check refused: probe .ics returned HTTP {ics_status} "
            "(expected 200 with Content-Type text/calendar)"
        )
        raise PortalCheckError(msg)
