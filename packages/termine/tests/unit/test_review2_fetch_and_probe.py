"""Regression tests for review_2 findings M2, M3, M5 and L3 fetch/probe mutants."""

from __future__ import annotations

import socket
import ssl
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from event_feeds import Quirks, has_refusal_marker
from termine.config import FetchSettings
from termine.fetch import fetch_sources
from termine.fetch_state import load_fetch_state
from termine.probe import PortalCheckError, check_portal_ready
from termine.upload import LocalFolderUploader

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
UA = "Mozilla/5.0 (compatible; source-watcher/1.0)"
SAMPLE_ICS = (
    b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:e-1\r\n"
    b"DTSTART;TZID=Europe/Berlin:20270501T180000\r\nSUMMARY:Treffen\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
)


@pytest.mark.parametrize("status", [403, 429])
def test_m2_refusal_status_with_slow_body_stops_host_and_pauses(
    tmp_path: Path,
    termine_helpers: Any,
    status: int,
) -> None:
    """M2: refusal status decides before body read, stopping the host and setting pause."""
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(
        lambda _r: MockResponse(status, b"X" * 40, trickle_chunk_delay=0.05), certs=certs
    ) as srv:
        srcs = {
            sid: replace(
                termine_helpers.make_source(sid, fmt="ical"), address=f"{srv.base_url}/{sid}.ics"
            )
            for sid in ("a", "b")
        }
        state_path = tmp_path / "s.json"
        res = fetch_sources(
            srcs,
            settings=FetchSettings(user_agent=UA, timeout_seconds=0.4, delay_seconds=0.0),
            out_dir=tmp_path / "o",
            state_path=state_path,
            as_of=T0,
            verify=srv.client_ssl_context(),
        )
        by_id = {o.source_id: o for o in res.outcomes}
        assert by_id["a"].state == "refused"
        assert by_id["a"].http_status == status
        assert by_id["b"].action == "host_refused"
        assert [r.path for r in srv.requests] == ["/a.ics"]
        assert load_fetch_state(state_path).hosts["127.0.0.1"].pause_seconds > 0


@pytest.mark.parametrize("status", [200, 500])
def test_m2_non_refusal_slow_body_preserves_http_status_in_outcome(
    tmp_path: Path,
    termine_helpers: Any,
    status: int,
) -> None:
    """M2: a non-refusal response whose body times out keeps its HTTP status in the outcome."""
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(
        lambda _r: MockResponse(status, b"X" * 40, trickle_chunk_delay=0.05), certs=certs
    ) as srv:
        src = replace(termine_helpers.make_source("a", fmt="ical"), address=f"{srv.base_url}/a.ics")
        res = fetch_sources(
            {"a": src},
            settings=FetchSettings(user_agent=UA, timeout_seconds=0.3, delay_seconds=0.0),
            out_dir=tmp_path / "o",
            state_path=tmp_path / "s.json",
            as_of=T0,
            verify=srv.client_ssl_context(),
        )
        assert res.outcomes[0].state == "unreachable"
        assert res.outcomes[0].http_status == status


@pytest.mark.parametrize(
    "page",
    [
        b"<html><body><p>Zu viele Zugriffe\n   aus Ihrem Netzwerk</p></body></html>",
        b"<html><body><p>Zu viele&nbsp;Zugriffe aus Ihrem Netzwerk</p></body></html>",
    ],
)
def test_m3_refusal_text_matches_wrapped_whitespace_and_html_entities(
    tmp_path: Path,
    termine_helpers: Any,
    page: bytes,
) -> None:
    """M3: fetch uses event_feeds refusal matching (whitespace collapse + HTML entities)."""
    quirks = Quirks(refusal_texts=("Zu viele Zugriffe aus Ihrem Netzwerk",))
    assert has_refusal_marker(page.decode("utf-8"), quirks)
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(lambda _r: MockResponse(200, page), certs=certs) as srv:
        srcs = {
            sid: replace(
                termine_helpers.make_source(sid, fmt="ical"),
                address=f"{srv.base_url}/{sid}.ics",
                quirks=quirks,
            )
            for sid in ("a", "b")
        }
        state_path = tmp_path / "s.json"
        res = fetch_sources(
            srcs,
            settings=FetchSettings(user_agent=UA, delay_seconds=0.0),
            out_dir=tmp_path / "o",
            state_path=state_path,
            as_of=T0,
            verify=srv.client_ssl_context(),
        )
        by_id = {o.source_id: o for o in res.outcomes}
        assert by_id["a"].state == "refused"
        assert [r.path for r in srv.requests] == ["/a.ics"]
        assert load_fetch_state(state_path).hosts["127.0.0.1"].pause_seconds > 0


def test_m5_slow_response_headers_are_bounded_by_total_timeout(
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """M5: total request deadline covers response headers too, without leaving threads behind."""
    certs = create_test_certs(tmp_path / "certs")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certs.server_pem, certs.server_key_pem)
    ls = socket.create_server(("127.0.0.1", 0))
    port = ls.getsockname()[1]
    stop = threading.Event()

    def serve() -> None:
        try:
            conn, _ = ls.accept()
            with ctx.wrap_socket(conn, server_side=True) as tls_conn:
                tls_conn.recv(4096)
                tls_conn.sendall(b"HTTP/1.1 200 OK\r\nX-Slow: ")
                for _ in range(80):
                    if stop.is_set():
                        break
                    tls_conn.sendall(b"a")
                    time.sleep(0.05)
                tls_conn.sendall(b"\r\nContent-Length: 0\r\n\r\n")
        except OSError:
            pass
        finally:
            ls.close()

    srv_thread = threading.Thread(target=serve, daemon=True)
    srv_thread.start()
    threads_before = {t.ident for t in threading.enumerate()}
    src = replace(
        termine_helpers.make_source("a", fmt="ical"), address=f"https://127.0.0.1:{port}/a.ics"
    )
    t_start = time.monotonic()
    res = fetch_sources(
        {"a": src},
        settings=FetchSettings(user_agent=UA, timeout_seconds=0.3, delay_seconds=0.0),
        out_dir=tmp_path / "o",
        state_path=tmp_path / "s.json",
        as_of=T0,
        verify=ssl.create_default_context(cafile=str(certs.ca_pem)),
    )
    elapsed = time.monotonic() - t_start
    stop.set()
    srv_thread.join(timeout=2.0)

    assert res.outcomes[0].state == "unreachable"
    assert elapsed < 1.2, f"slow headers were not bounded ({elapsed:.2f}s)"
    lingering = [t for t in threading.enumerate() if t.ident not in threads_before]
    assert lingering == []


@pytest.mark.parametrize("status", [401, 403, 451])
def test_l3_refusal_statuses_401_403_and_451_stop_host_and_pause(
    tmp_path: Path,
    termine_helpers: Any,
    status: int,
) -> None:
    """L3: kills fetch.401 not refusal — 401, 403 and 451 all refuse, stop host and set pause."""
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(lambda _r: MockResponse(status, b"denied"), certs=certs) as srv:
        srcs = {
            sid: replace(
                termine_helpers.make_source(sid, fmt="ical"), address=f"{srv.base_url}/{sid}.ics"
            )
            for sid in ("a", "b")
        }
        state_path = tmp_path / "s.json"
        res = fetch_sources(
            srcs,
            settings=FetchSettings(user_agent=UA, delay_seconds=0.0),
            out_dir=tmp_path / "o",
            state_path=state_path,
            as_of=T0,
            verify=srv.client_ssl_context(),
        )
        by_id = {o.source_id: o for o in res.outcomes}
        assert by_id["a"].state == "refused"
        assert by_id["b"].action == "host_refused"
        assert [r.path for r in srv.requests] == ["/a.ics"]
        assert load_fetch_state(state_path).hosts["127.0.0.1"].pause_seconds > 0


def test_l3_tampered_cached_payload_disables_conditional_request(
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """L3: kills fetch.cached sha not verified — corrupted cached file omits If-None-Match."""
    certs = create_test_certs(tmp_path / "certs")
    etag = '"v1-sha"'

    def route(req: RecordedRequest) -> MockResponse:
        if req.headers.get("if-none-match") == etag:
            return MockResponse(304, headers={"ETag": etag})
        return MockResponse(200, SAMPLE_ICS, headers={"ETag": etag})

    with LocalHttpServer(route, certs=certs) as srv:
        src = replace(
            termine_helpers.make_source("a", fmt="ical"),
            address=f"{srv.base_url}/a.ics",
            every="6h",
        )
        state_path = tmp_path / "s.json"
        settings = FetchSettings(user_agent=UA, delay_seconds=0.0)
        fetch_sources(
            {"a": src},
            settings=settings,
            out_dir=tmp_path / "run1",
            state_path=state_path,
            as_of=T0,
            verify=srv.client_ssl_context(),
        )
        # Tamper with the cached file on disk so its SHA-256 no longer matches state.
        (tmp_path / "run1" / "a.ics").write_bytes(b"TAMPERED")

        res2 = fetch_sources(
            {"a": src},
            settings=settings,
            out_dir=tmp_path / "run2",
            state_path=state_path,
            as_of=T0 + timedelta(hours=7),
            verify=srv.client_ssl_context(),
        )
        assert "if-none-match" not in srv.requests[1].headers
        assert res2.outcomes[0].state == "ok"
        assert (tmp_path / "run2" / "a.ics").read_bytes() == SAMPLE_ICS


def test_l3_size_limit_enforced_with_content_length_and_without_header(
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """L3: kills both fetch.header size limit off and fetch.streamed size limit off."""
    certs = create_test_certs(tmp_path / "certs")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certs.server_pem, certs.server_key_pem)
    ls = socket.create_server(("127.0.0.1", 0))
    port = ls.getsockname()[1]

    def serve_two() -> None:
        try:
            for _ in range(2):
                conn, _ = ls.accept()
                with ctx.wrap_socket(conn, server_side=True) as tls_conn:
                    req = tls_conn.recv(4096)
                    if b"GET /cl-only " in req:
                        # Content-Length exceeds max_bytes, body is tiny (only header check catches it).
                        tls_conn.sendall(
                            b"HTTP/1.1 200 OK\r\nContent-Length: 99999\r\nConnection: close\r\n\r\nhi"
                        )
                    else:
                        # No Content-Length header at all (only streaming byte counter catches it).
                        tls_conn.sendall(
                            b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + (b"B" * 2048)
                        )
        except OSError:
            pass
        finally:
            ls.close()

    srv_thread = threading.Thread(target=serve_two, daemon=True)
    srv_thread.start()
    sources = {
        "a_header": replace(
            termine_helpers.make_source("a_header", fmt="ical"),
            address=f"https://127.0.0.1:{port}/cl-only",
        ),
        "b_streamed": replace(
            termine_helpers.make_source("b_streamed", fmt="ical"),
            address=f"https://127.0.0.1:{port}/streamed",
        ),
    }
    res = fetch_sources(
        sources,
        settings=FetchSettings(user_agent=UA, max_bytes=1024, delay_seconds=0.0),
        out_dir=tmp_path / "o",
        state_path=tmp_path / "s.json",
        as_of=T0,
        verify=ssl.create_default_context(cafile=str(certs.ca_pem)),
    )
    srv_thread.join(timeout=2.0)
    by_id = {o.source_id: o for o in res.outcomes}
    assert by_id["a_header"].state == "unreadable"
    assert by_id["b_streamed"].state == "unreadable"


def test_l3_temp_probe_file_with_wrong_media_type_is_refused_and_deleted(tmp_path: Path) -> None:
    """L3: kills probe.temp media check off — wrong media type on temporary probe fails and cleans up."""
    certs = create_test_certs(tmp_path / "certs")
    webroot = tmp_path / "webroot"
    uploader = LocalFolderUploader(webroot)

    def https_route(req: RecordedRequest) -> MockResponse:
        target = webroot / req.path.lstrip("/")
        if target.is_file():
            return MockResponse(
                status=200,
                body=target.read_bytes(),
                headers={"Content-Type": "text/plain; charset=utf-8"},
            )
        return MockResponse(status=404)

    with (
        LocalHttpServer(https_route, certs=certs) as https_srv,
        LocalHttpServer(
            lambda req: MockResponse(
                status=301, headers={"Location": f"{https_srv.base_url}{req.path}"}
            )
        ) as http_srv,
    ):
        with pytest.raises(PortalCheckError, match="text/calendar"):
            check_portal_ready(
                https_srv.base_url,
                probe_path="/abo/alles.ics",
                uploader=uploader,
                http_base_override=http_srv.base_url,
                verify=https_srv.client_ssl_context(),
            )
        assert list((webroot / "abo").glob("*probe*.ics")) == []
