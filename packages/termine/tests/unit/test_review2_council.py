"""Second review of the council calendars: what a bad file, a redirect or a run by hand may not do."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from termine import collect_job
from termine._collected import CollectRoundResult, collect_readings
from termine.config import FetchSettings
from termine.fetch_state import SourceFetchState, is_source_due, load_fetch_state
from termine.round import RoundReport, format_round_report, run_round
from termine.sources import load_all_calendar_sources

from .._http_test_server import LocalHttpServer, MockResponse, create_test_certs
from .._round_fixtures import (
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)
from .test_round_collected import T0, _make_council_json

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

SITE = "https://kalender.neubach.example"
SETTINGS = FetchSettings(
    user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
)


def _collect(tmp_path: Path, srv: LocalHttpServer, **settings: Any) -> CollectRoundResult:
    instance = write_round_instance(
        tmp_path, parish_url=f"{srv.base_url}/parish.ics", portal_site=SITE
    )
    return collect_readings(
        load_all_calendar_sources(instance),
        settings=replace(SETTINGS, readings_address=f"{srv.base_url}/r/", **settings),
        out_dir=tmp_path / "collected",
        state_path=tmp_path / "fetch-state.json",
        as_of=T0,
        verify=srv.client_ssl_context(),
    )


@contextmanager
def _plain_http_server(body: bytes, hits: list[str]) -> Iterator[int]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()


def test_redirect_to_plain_http_is_never_asked(tmp_path: Path, termine_helpers: Any) -> None:
    hits: list[str] = []
    certs = create_test_certs(tmp_path / "certs")
    with _plain_http_server(_make_council_json(termine_helpers), hits) as port:
        location = {"Location": f"http://127.0.0.1:{port}/x.json"}
        with LocalHttpServer(lambda _r: MockResponse(302, headers=location), certs=certs) as srv:
            res = _collect(tmp_path, srv)
    assert hits == []
    assert res.outcomes[0].state == "unreachable"


def test_redirects_stop_at_the_limit(tmp_path: Path) -> None:
    hits: list[str] = []

    def route(request: Any) -> MockResponse:
        hits.append(request.path)
        return MockResponse(302, headers={"Location": "/r/council.json"})

    with LocalHttpServer(route, certs=create_test_certs(tmp_path / "certs")) as srv:
        _collect(tmp_path, srv, max_redirects=2)
    assert len(hits) == 3


def test_refused_collected_request_pauses_the_host(tmp_path: Path) -> None:
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(lambda _r: MockResponse(429, b""), certs=certs) as srv:
        res = _collect(tmp_path, srv)
    assert res.outcomes[0].state == "refused"
    hosts = load_fetch_state(tmp_path / "fetch-state.json").hosts
    assert [host.pause_seconds for host in hosts.values()] == [3600]


@pytest.fixture
def rounds(
    tmp_path: Path, make_termine_db: Any, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Any, FakeReleaseStore, Path, Callable[..., RoundReport]]]:
    """A parish calendar that is always read well, a readings folder, and one round per call."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    body = make_ics_body("Kirchtermin", uid="p-1", day="20270501")
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as srv:
        instance = write_round_instance(
            tmp_path, parish_url=f"{srv.base_url}/parish.ics", portal_site=SITE
        )
        readings = tmp_path / "readings"
        readings.mkdir()
        db = make_termine_db()
        store = FakeReleaseStore(SITE)

        def go(at: datetime, release_fn: Callable[..., Any] = store.do_release) -> RoundReport:
            return run_round(
                db,
                instance_dir=instance,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "originals",
                readings_dir=readings,
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=at,
                fetch_verify=srv.client_ssl_context(),
                release_fn=release_fn,
                latest_release_loader=store.load_latest,
            )

        yield db, store, readings, go


@pytest.mark.parametrize("name", ["parish.json", "parish.txt"])
def test_fetched_reading_is_loaded_beside_a_bad_file(name: str, rounds: Any) -> None:
    """A bad file is reported; what the round has just read of that source is not thrown away."""
    db, store, readings, go = rounds
    (readings / name).write_text("{damaged")
    text = format_round_report(go(T0))
    loaded = db.execute("SELECT count(*) FROM termine.run WHERE source_id = 'parish'").fetchone()[0]
    assert loaded == 1
    assert [d.title for d in store.releases[-1].dates] == ["Kirchtermin"]
    assert ("bad reading parish: kind=damaged" in text) is (name == "parish.json")


def test_correction_made_during_a_release_comes_with_the_next_round(rounds: Any) -> None:
    db, store, _readings, go = rounds

    def release_and_correct(conn: Any, *args: Any, **kwargs: Any) -> Any:
        out = store.do_release(conn, *args, **kwargs)
        if len(store.releases) == 1:
            db.execute(
                "UPDATE termine.event SET title = %s, updated_at = %s",
                ("Korrigiert", T0 + timedelta(seconds=20)),
            )
        return out

    go(T0, release_and_correct)
    go(T0 + timedelta(hours=1), release_and_correct)
    assert [d.title for d in store.releases[-1].dates] == ["Korrigiert"]


@pytest.mark.parametrize(("scheduled", "due"), [(False, False), (True, True)])
def test_only_the_schedule_may_ask_a_little_early(
    scheduled: bool, due: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2 h 45 min after the last request: a late schedule goes on, a run by hand asks nobody."""
    calls: list[list[str]] = []

    def fetch(args: list[str]) -> int:
        calls.append(args)
        return 1

    monkeypatch.setattr(collect_job, "download_previous_fetch_state", lambda *_a, **_k: None)
    instance = write_round_instance(
        tmp_path, parish_url="https://pfarre.example/parish.ics", portal_site=SITE
    )
    with pytest.raises(collect_job.CollectJobError):
        collect_job.run_read_job(
            instance_dir=instance,
            work_dir=tmp_path / "work",
            handover_dir=tmp_path / "handover",
            fetch_runner=fetch,
            scheduled=scheduled,
        )
    args = calls[0]
    grace = int(args[args.index("--grace-seconds") + 1]) if "--grace-seconds" in args else None
    asked = datetime(2026, 12, 28, 7, 23, tzinfo=UTC)
    now = asked + timedelta(hours=2, minutes=45)
    state = SourceFetchState(last_attempt_at=asked)
    assert is_source_due(state, "3h", now=now, grace_seconds=grace) is due
