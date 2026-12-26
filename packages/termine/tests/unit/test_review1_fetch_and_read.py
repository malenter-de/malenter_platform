"""Regression tests for review_1 findings M2, M3, L5, L6 and M7 fetch mutants."""

from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from event_feeds import Quirks, reading_from_json
from malenter.instance import AreaConfig, InstanceConfig, InstanceConfigError
from termine import fetch as fetch_mod
from termine.config import FetchSettings, load_fetch_settings
from termine.fetch import fetch_sources
from termine.fetch_state import FetchRecord, load_fetch_state, write_fetch_record
from termine.read import read_fetched_folder
from termine.sources import CalendarSource

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import enable_worker_without_bwrap_if_needed

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

SAMPLE_ICS = (
    b"BEGIN:VCALENDAR\r\n"
    b"VERSION:2.0\r\n"
    b"BEGIN:VEVENT\r\n"
    b"UID:evt-ok\r\n"
    b"DTSTART;TZID=Europe/Berlin:20270501T180000\r\n"
    b"SUMMARY:Treffen\r\n"
    b"END:VEVENT\r\n"
    b"END:VCALENDAR\r\n"
)


def _source_at(
    termine_helpers: Any,
    source_id: str,
    address: str,
    *,
    every: str = "6h",
) -> CalendarSource:
    src = termine_helpers.make_source(source_id, fmt="ical")
    return replace(src, address=address, every=every)


def test_m2_malformed_redirect_location_marks_source_unreachable_and_continues(
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """M2: malformed redirect Location must mark only that source unreachable and save its state."""
    certs = create_test_certs(tmp_path / "certs")

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/bad-bracket":
            return MockResponse(status=302, headers={"Location": "https://[bad/x"})
        if req.path == "/bad-port":
            return MockResponse(status=302, headers={"Location": "https://127.0.0.1:99999/x"})
        if req.path == "/healthy":
            return MockResponse(status=200, body=SAMPLE_ICS)
        return MockResponse(status=404)

    settings = FetchSettings(
        user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
        delay_seconds=0.0,
    )
    state_path = tmp_path / "fetch-state.json"
    t0 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

    with LocalHttpServer(route, certs=certs) as srv:
        sources = {
            "a_bracket": _source_at(termine_helpers, "a_bracket", f"{srv.base_url}/bad-bracket"),
            "b_port": _source_at(termine_helpers, "b_port", f"{srv.base_url}/bad-port"),
            "c_healthy": _source_at(termine_helpers, "c_healthy", f"{srv.base_url}/healthy"),
        }
        res = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "out",
            state_path=state_path,
            as_of=t0,
            verify=srv.client_ssl_context(),
        )
        by_id = {o.source_id: o for o in res.outcomes}
        assert by_id["a_bracket"].state == "unreachable"
        assert by_id["b_port"].state == "unreachable"
        assert by_id["c_healthy"].state == "ok"

        saved = load_fetch_state(state_path)
        assert saved.sources["a_bracket"].last_attempt_at == t0
        assert saved.sources["b_port"].last_attempt_at == t0
        assert saved.sources["c_healthy"].state == "ok"


def test_m3_total_request_timeout_aborts_trickle_response(
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """M3: timeout_seconds must bound total wall-clock time even when bytes trickle in."""
    certs = create_test_certs(tmp_path / "certs")

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/trickle":
            # 60 bytes * 0.05s = 3.0s total, but every individual read is only 0.05s (< 0.3s).
            return MockResponse(status=200, body=b"X" * 60, trickle_chunk_delay=0.05)
        return MockResponse(status=404)

    settings = FetchSettings(
        user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
        timeout_seconds=0.3,
        delay_seconds=0.0,
    )
    with LocalHttpServer(route, certs=certs) as srv:
        sources = {"slow": _source_at(termine_helpers, "slow", f"{srv.base_url}/trickle")}
        t_start = time.monotonic()
        res = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "out",
            state_path=tmp_path / "state.json",
            as_of=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
            verify=srv.client_ssl_context(),
        )
        elapsed = time.monotonic() - t_start
        assert res.outcomes[0].state == "unreachable"
        assert elapsed < 1.2, f"trickle request was not bounded by total timeout ({elapsed:.2f}s)"


def test_l5_ical_source_with_empty_page_text_classifies_html_empty_notice(
    tmp_path: Path,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L5: empty_page_text lets an HTML empty notice reach event_feeds as 'empty' via safe intake."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="990550028028", name="Neubach", level="municipality"),
    )
    fetched_dir = tmp_path / "fetched"
    fetched_dir.mkdir()
    html_notice = (
        b"<!DOCTYPE html><html><head><title>Termine</title></head>"
        b"<body><p>Zurzeit sind keine Termine eingetragen.</p></body></html>"
    )
    binary_junk = b"\x00\x01\x02\x03not html or ical"
    t0 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

    for sid, payload in (
        ("with_marker", html_notice),
        ("without_marker", html_notice),
        ("with_marker_binary", binary_junk),
    ):
        (fetched_dir / f"{sid}.ics").write_bytes(payload)
        write_fetch_record(
            fetched_dir,
            FetchRecord(
                source_id=sid,
                fetched_at=t0,
                address=f"https://{sid}.neubach.example/cal.ics",
                sha256=hashlib.sha256(payload).hexdigest(),
                state="ok",
                http_status=200,
                etag=None,
                last_modified=None,
                file=f"{sid}.ics",
            ),
        )

    sources = {
        "with_marker": replace(
            termine_helpers.make_source("with_marker", fmt="ical"),
            quirks=Quirks(empty_page_text="Zurzeit sind keine Termine eingetragen."),
        ),
        "without_marker": termine_helpers.make_source("without_marker", fmt="ical"),
        "with_marker_binary": replace(
            termine_helpers.make_source("with_marker_binary", fmt="ical"),
            quirks=Quirks(empty_page_text="Zurzeit sind keine Termine eingetragen."),
        ),
    }

    readings_dir = tmp_path / "readings"
    res = read_fetched_folder(fetched_dir, readings_dir, instance=inst, sources=sources)
    by_id = {o.source_id: o for o in res.outcomes}
    assert by_id["with_marker"].state == "empty"
    assert (
        reading_from_json((readings_dir / "with_marker.json").read_text("utf-8")).state == "empty"
    )
    assert by_id["without_marker"].state == "unreadable"
    assert by_id["with_marker_binary"].state == "unreadable"


def test_l6_load_fetch_settings_rejects_municipality_or_project_name_in_user_agent(
    tmp_path: Path,
) -> None:
    """L6: user_agent must not name the instance's municipality, project or portal."""
    inst = tmp_path / "neubach"
    (inst / "calendar").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        """
state = "SH"

[area]
ars = "990550028028"
name = "Neubach"
level = "municipality"

[project]
name = "neubacher.example"

[portals.termine]
site = "https://kalender.neubacher.example"
project_name = "Neubacher"
""",
        encoding="utf-8",
    )
    fetch_toml = inst / "calendar" / "fetch.toml"

    # Neutral UA passes.
    fetch_toml.write_text(
        'user_agent = "Mozilla/5.0 (compatible; source-watcher/1.0)"\n', encoding="utf-8"
    )
    assert load_fetch_settings(inst).user_agent.startswith("Mozilla/5.0")

    for bad_ua in (
        "CalendarBot-Neubach/1.0",
        "Mozilla/5.0 (neubacher.example watcher)",
        "Neubacher-Fetcher/2.0",
        "kalender.neubacher.example/1.0",
    ):
        fetch_toml.write_text(f'user_agent = "{bad_ua}"\n', encoding="utf-8")
        with pytest.raises(InstanceConfigError, match="user_agent"):
            load_fetch_settings(inst)


def test_m7_fetch_mutants_503_retry_after_pause_and_ipv4_binding(
    tmp_path: Path,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M7: kill fetch mutants for 503+Retry-After, Retry-After value/cap, host delay, and IPv4 bind."""
    certs = create_test_certs(tmp_path / "certs")
    mode = {"case": "503_retry_after"}

    def route(req: RecordedRequest) -> MockResponse:
        if mode["case"] == "503_retry_after":
            return MockResponse(status=503, headers={"Retry-After": "10800"})
        if mode["case"] == "503_huge_retry_after":
            return MockResponse(status=503, headers={"Retry-After": "200000"})
        return MockResponse(status=200, body=SAMPLE_ICS)

    # 1. Verify _build_ipv4_client explicitly binds HTTPTransport to IPv4 ("0.0.0.0").
    captured_transport_kwargs: list[dict[str, Any]] = []
    orig_transport = httpx.HTTPTransport

    def spy_transport(*args: Any, **kwargs: Any) -> httpx.HTTPTransport:
        captured_transport_kwargs.append(dict(kwargs))
        return orig_transport(*args, **kwargs)

    monkeypatch.setattr(fetch_mod.httpx, "HTTPTransport", spy_transport)

    t0 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    with LocalHttpServer(route, certs=certs) as srv:
        sources = {
            "a_first": _source_at(termine_helpers, "a_first", f"{srv.base_url}/a.ics", every="1h"),
            "b_second": _source_at(
                termine_helpers, "b_second", f"{srv.base_url}/b.ics", every="1h"
            ),
        }

        # 2. HTTP 503 with Retry-After=10800 (> initial 3600): treated as refusal, stops host, pauses 10800s.
        state1 = tmp_path / "state1.json"
        res1 = fetch_sources(
            sources,
            settings=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
                delay_seconds=0.0,
                initial_backoff_seconds=3600,
                max_backoff_seconds=86400,
            ),
            out_dir=tmp_path / "out1",
            state_path=state1,
            as_of=t0,
            verify=srv.client_ssl_context(),
        )
        assert captured_transport_kwargs[-1].get("local_address") == "0.0.0.0"
        by_id1 = {o.source_id: o for o in res1.outcomes}
        assert by_id1["a_first"].state == "refused"
        assert by_id1["b_second"].action == "host_refused"
        assert len(srv.requests) == 1
        st1 = load_fetch_state(state1)
        assert st1.hosts["127.0.0.1"].pause_seconds == 10800

        # 3. Retry-After > 86400 is capped at 86400s (1 day).
        mode["case"] = "503_huge_retry_after"
        state2 = tmp_path / "state2.json"
        fetch_sources(
            {"a_first": sources["a_first"]},
            settings=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
                delay_seconds=0.0,
            ),
            out_dir=tmp_path / "out2",
            state_path=state2,
            as_of=t0,
            verify=srv.client_ssl_context(),
        )
        assert load_fetch_state(state2).hosts["127.0.0.1"].pause_seconds == 86400

        # 4. Same-host sequential requests sleep delay_seconds between requests.
        mode["case"] = "ok"
        sleeps: list[float] = []
        res3 = fetch_sources(
            sources,
            settings=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
                delay_seconds=1.25,
            ),
            out_dir=tmp_path / "out3",
            state_path=tmp_path / "state3.json",
            as_of=t0,
            verify=srv.client_ssl_context(),
            sleep_fn=sleeps.append,
        )
        assert all(o.state == "ok" for o in res3.outcomes)
        assert sleeps == [1.25]
