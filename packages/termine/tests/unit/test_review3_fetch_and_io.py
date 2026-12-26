"""Regression tests for review_3 findings M1, M2, L2, L3 and L4 fetch/read/FTPS/probe gaps."""

from __future__ import annotations

import hashlib
import json
import socket
import ssl
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from event_feeds import Quirks, reading_from_json
from malenter.instance import AreaConfig, InstanceConfig
from termine import fetch as fetch_mod
from termine.config import FetchSettings, FtpsSettings
from termine.fetch import fetch_sources
from termine.fetch_state import FetchRecord, SourceFetchState, is_source_due, write_fetch_record
from termine.ftps import FtpsUploader, FtpsUploadError
from termine.probe import PortalCheckError, check_portal_ready
from termine.read import read_fetched_folder
from termine.round import run_round
from termine.upload import sync_published_files

from .._ftps_test_server import LocalFtpsServer
from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import (
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
UA = "Mozilla/5.0 (compatible; source-watcher/1.0)"
ICS_OLD = make_ics_body("Alter Termin", uid="old-1", day="20270501")
ICS_NEW = make_ics_body("Neuer Termin", uid="new-1", day="20270502")


def _serve_raw_headers(
    certs: Any,
    header_line: bytes,
    body: bytes,
    *,
    request_count: int = 3,
) -> tuple[int, threading.Thread, threading.Event]:
    """Serve raw TLS HTTP responses with arbitrary non-ASCII header bytes."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certs.server_pem, certs.server_key_pem)
    ls = socket.create_server(("127.0.0.1", 0))
    port = ls.getsockname()[1]
    stop = threading.Event()
    ls.settimeout(0.2)

    def serve() -> None:
        served = 0
        try:
            while not stop.is_set() and served < request_count:
                try:
                    conn, _ = ls.accept()
                except TimeoutError:
                    continue
                served += 1
                try:
                    with ctx.wrap_socket(conn, server_side=True) as tls_conn:
                        tls_conn.recv(4096)
                        raw = (
                            b"HTTP/1.1 200 OK\r\n"
                            + header_line
                            + b"\r\nContent-Length: "
                            + str(len(body)).encode("ascii")
                            + b"\r\nConnection: close\r\n\r\n"
                            + body
                        )
                        tls_conn.sendall(raw)
                except OSError:
                    continue
        finally:
            ls.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return (port, thread, stop)


@pytest.mark.parametrize(
    "header_line",
    [
        'ETag: "März"'.encode("latin-1"),
        "Last-Modified: März 2026".encode("latin-1"),
    ],
)
def test_m1_non_ascii_validator_header_does_not_break_next_round(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    header_line: bytes,
) -> None:
    """M1: non-ASCII ETag or Last-Modified from a server must never poison subsequent rounds."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    port, thread, stop = _serve_raw_headers(certs, header_line, ICS_OLD, request_count=4)
    try:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"https://127.0.0.1:{port}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        ctx = ssl.create_default_context(cafile=str(certs.ca_pem))

        for hours in (0, 7, 14):
            rep = run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=T0 + timedelta(hours=hours),
                fetch_verify=ctx,
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
            assert rep.sources
        assert db.execute("SELECT count(*) FROM termine.event").fetchone()[0] == 1
    finally:
        stop.set()
        thread.join(timeout=2.0)


def test_m1_non_ascii_retry_after_header_does_not_crash_fetch(
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """M1: Retry-After with non-ASCII digit (e.g. '²') must not crash fetch or stop sibling sources."""
    certs = create_test_certs(tmp_path / "certs")
    port, thread, stop = _serve_raw_headers(
        certs, "Retry-After: ²".encode("latin-1"), ICS_OLD, request_count=2
    )
    try:
        with LocalHttpServer(lambda _r: MockResponse(200, ICS_NEW), certs=certs) as healthy:
            sources = {
                "a_weird_ra": replace(
                    termine_helpers.make_source("a_weird_ra", fmt="ical"),
                    address=f"https://127.0.0.1:{port}/a.ics",
                ),
                "b_healthy": replace(
                    termine_helpers.make_source("b_healthy", fmt="ical"),
                    address=f"{healthy.base_url}/b.ics",
                ),
            }
            res = fetch_sources(
                sources,
                settings=FetchSettings(user_agent=UA, delay_seconds=0.0),
                out_dir=tmp_path / "o",
                state_path=tmp_path / "s.json",
                as_of=T0,
                verify=ssl.create_default_context(cafile=str(certs.ca_pem)),
            )
            by_id = {o.source_id: o for o in res.outcomes}
            assert by_id["a_weird_ra"].state == "ok"
            assert by_id["b_healthy"].state == "ok"
    finally:
        stop.set()
        thread.join(timeout=2.0)


def test_m2_address_change_drops_old_validators_and_loads_new_calendar(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M2: after changing a source's address, old validators must not yield 304 and replay old bytes."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    old_lm = "Sat, 26 Dec 2026 10:00:00 GMT"

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/old.ics":
            if req.headers.get("if-modified-since") == old_lm:
                return MockResponse(304, headers={"Last-Modified": old_lm})
            return MockResponse(200, ICS_OLD, headers={"Last-Modified": old_lm})
        if req.path == "/new.ics":
            # Static file older than old.ics: would answer 304 if old If-Modified-Since were sent!
            if req.headers.get("if-modified-since") == old_lm:
                return MockResponse(304, headers={"Last-Modified": "Fri, 25 Dec 2026 10:00:00 GMT"})
            return MockResponse(
                200, ICS_NEW, headers={"Last-Modified": "Fri, 25 Dec 2026 10:00:00 GMT"}
            )
        return MockResponse(404)

    with LocalHttpServer(route, certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/old.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")

        run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0,
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert db.execute("SELECT title FROM termine.event").fetchall() == [("Alter Termin",)]

        # Move parish to /new.ics; next due round must NOT send old If-Modified-Since!
        parish_toml = inst / "calendar" / "sources" / "parish.toml"
        parish_toml.write_text(
            parish_toml.read_text(encoding="utf-8").replace("/old.ics", "/new.ics"),
            encoding="utf-8",
        )
        rep2 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0 + timedelta(hours=7),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert "if-modified-since" not in srv.requests[-1].headers
        titles = {r[0] for r in db.execute("SELECT title FROM termine.event").fetchall()}
        assert "Neuer Termin" in titles
        assert rep2.release_created is not None


def test_l2_timer_starting_a_few_seconds_early_still_fetches_due_source() -> None:
    """L2: a timer firing a few seconds before exact 'every' still considers the source due."""
    st = SourceFetchState(last_attempt_at=datetime(2026, 12, 26, 10, 0, 4, tzinfo=UTC))
    # 5h 59m 57s later (3 seconds early on a 6h cadence): due!
    assert is_source_due(st, "6h", now=datetime(2026, 12, 26, 16, 0, 1, tzinfo=UTC)) is True
    # 2h later: still not due!
    assert is_source_due(st, "6h", now=datetime(2026, 12, 26, 12, 0, 4, tzinfo=UTC)) is False


def test_l3_round_interrupted_mid_fetch_recovers_earlier_source_on_next_round(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L3: if fetch aborts after source A succeeded, source A's pending record is already persisted."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(lambda _r: MockResponse(200, ICS_OLD), certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        # Add a second eligible source sorted after 'parish' ('z_second').
        (inst / "calendar" / "sources" / "z_second.toml").write_text(
            (inst / "calendar" / "sources" / "parish.toml")
            .read_text(encoding="utf-8")
            .replace('id = "parish"', 'id = "z_second"')
            .replace("/parish.ics", "/z_second.ics"),
            encoding="utf-8",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")

        # Simulate process kill during fetch of z_second right after parish succeeded.
        orig_fetch_one = fetch_mod._fetch_one_url

        def crash_on_second(client: Any, box: Any, url: str, **kw: Any) -> Any:
            if url.endswith("/z_second.ics"):
                raise SystemExit("simulated kill mid-fetch")
            return orig_fetch_one(client, box, url, **kw)

        monkeypatch.setattr(fetch_mod, "_fetch_one_url", crash_on_second)
        with pytest.raises(SystemExit):
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=T0,
                fetch_verify=srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
        # parish's pending record must already be in round-state.json!
        saved_state = json.loads((tmp_path / "state" / "round-state.json").read_text("utf-8"))
        assert "parish" in saved_state.get("pending_fetch_records", {})

        # Next round 1 hour later (parish is not_due!): must still recover and load parish!
        monkeypatch.setattr(fetch_mod, "_fetch_one_url", orig_fetch_one)
        rep2 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0 + timedelta(hours=1),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert db.execute("SELECT count(*) FROM termine.event").fetchone()[0] >= 1
        assert rep2.release_created is not None


def test_l4_read_forwards_utc_is_local_and_skip_titles_quirks(
    tmp_path: Path,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L4: kills read.py mutants dropping quirks.utc_is_local and quirks.skip_titles."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    inst = InstanceConfig(
        root=tmp_path, area=AreaConfig(ars="990550028028", name="Neubach", level="municipality")
    )
    fetched = tmp_path / "fetched"
    fetched.mkdir()
    ics = (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        b"BEGIN:VEVENT\r\nUID:u-keep\r\nDTSTART:20270510T180000Z\r\nSUMMARY:Oeffentlich\r\nEND:VEVENT\r\n"
        b"BEGIN:VEVENT\r\nUID:u-skip\r\nDTSTART:20270511T180000Z\r\nSUMMARY:Interner Termin\r\nEND:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    (fetched / "club.ics").write_bytes(ics)
    write_fetch_record(
        fetched,
        FetchRecord(
            source_id="club",
            fetched_at=T0,
            address="https://club.neubach.example/cal.ics",
            sha256=hashlib.sha256(ics).hexdigest(),
            state="ok",
            http_status=200,
            etag=None,
            last_modified=None,
            file="club.ics",
        ),
    )
    src = replace(
        termine_helpers.make_source("club", fmt="ical"),
        quirks=Quirks(utc_is_local=True, skip_titles=("Interner Termin",)),
    )
    out = tmp_path / "readings"
    read_fetched_folder(fetched, out, instance=inst, sources={"club": src})
    reading = reading_from_json((out / "club.json").read_text(encoding="utf-8"))
    assert [r.title for r in reading.records] == ["Oeffentlich"]
    # With utc_is_local=True, 18:00Z is kept as 18:00 Europe/Berlin (not shifted to 20:00 CEST).
    assert reading.records[0].start.at is not None
    assert reading.records[0].start.at.hour == 18


def test_l4_ftps_remote_dir_and_non_550_retr_error_and_probe_308(tmp_path: Path) -> None:
    """L4: kills FTPS remote_dir, non-550 RETR error, and probe HTTP 308 mutants."""
    certs = create_test_certs(tmp_path / "certs")
    remote_root = tmp_path / "remote"
    (remote_root / "sub" / "portal").mkdir(parents=True)

    # 1. TERMINE_FTPS_DIR (remote_dir="sub/portal") writes into sub/portal/, not root.
    with LocalFtpsServer(remote_root, certs=certs) as srv:
        cfg = FtpsSettings(
            host="localhost",
            user=srv.user,
            password=srv.password,
            port=srv.port,
            remote_dir="sub/portal",
            ca_file=certs.ca_pem,
        )
        with FtpsUploader(cfg) as up:
            sync_published_files(
                {"abo/alles.ics": ICS_OLD}, up, state_path=tmp_path / "up-state.json"
            )
        assert (remote_root / "sub" / "portal" / "abo" / "alles.ics").read_bytes() == ICS_OLD
        assert not (remote_root / "abo" / "alles.ics").exists()

    # 2. Non-550 permission error (e.g. 553) on RETR raises FtpsUploadError instead of returning None.
    with LocalFtpsServer(
        tmp_path / "remote2", certs=certs, retr_error_reply="553 Permission denied"
    ) as srv2:
        cfg2 = FtpsSettings(
            host="localhost",
            user=srv2.user,
            password=srv2.password,
            port=srv2.port,
            ca_file=certs.ca_pem,
        )
        with FtpsUploader(cfg2) as up2, pytest.raises(FtpsUploadError):
            up2.read("abo/alles.ics")

    # 3. Probe rejects HTTP 308 Permanent Redirect (only 301 is accepted).
    with (
        LocalHttpServer(
            lambda _r: MockResponse(200, ICS_OLD, headers={"Content-Type": "text/calendar"}),
            certs=certs,
        ) as https_srv,
        LocalHttpServer(
            lambda req: MockResponse(308, headers={"Location": f"{https_srv.base_url}{req.path}"})
        ) as http_srv,
        pytest.raises(PortalCheckError, match="308"),
    ):
        check_portal_ready(
            https_srv.base_url,
            probe_path="/abo/alles.ics",
            http_base_override=http_srv.base_url,
            verify=https_srv.client_ssl_context(),
        )
