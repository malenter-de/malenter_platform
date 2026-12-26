"""Unit tests for standalone calendar fetching, refusal backoff, cadence and eligibility."""

from __future__ import annotations

import ast
import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from event_feeds import Quirks
from malenter.instance import InstanceConfigError
from termine.config import FetchSettings, load_fetch_settings
from termine.fetch import fetch_sources
from termine.fetch_state import load_fetch_state, read_fetch_record
from termine.sources import CalendarSource

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs

pytestmark = [pytest.mark.unit, pytest.mark.timeout(30)]

SAMPLE_ICS = (
    b"BEGIN:VCALENDAR\r\n"
    b"VERSION:2.0\r\n"
    b"BEGIN:VEVENT\r\n"
    b"UID:evt-1\r\n"
    b"DTSTART;TZID=Europe/Berlin:20270401T180000\r\n"
    b"SUMMARY:Treffen\r\n"
    b"END:VEVENT\r\n"
    b"END:VCALENDAR\r\n"
)


def _source_at(
    termine_helpers: Any,
    source_id: str,
    address: str,
    *,
    fmt: str = "ical",
    every: str = "6h",
    released: bool = True,
    public_original: bool = False,
    refusal_texts: tuple[str, ...] = (),
) -> CalendarSource:
    src = termine_helpers.make_source(
        source_id,
        fmt=fmt,
        public_original=public_original,
    )
    return replace(
        src,
        address=address,
        every=every,
        release=src.release if released else None,
        quirks=Quirks(refusal_texts=refusal_texts),
    )


def test_fetch_module_never_imports_database_or_upload_credentials() -> None:
    """Req 1: fetch is a standalone step opening no database and holding no upload login."""
    fetch_src = (Path(__file__).resolve().parents[2] / "src" / "termine" / "fetch.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(fetch_src)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert "psycopg" not in imported
    assert "termine.ftps" not in imported
    assert "ftplib" not in imported


def test_load_fetch_settings_validates_neutral_user_agent(tmp_path: Path) -> None:
    inst = tmp_path / "neubach"
    (inst / "calendar").mkdir(parents=True)
    fetch_toml = inst / "calendar" / "fetch.toml"
    fetch_toml.write_text(
        'user_agent = "Mozilla/5.0 (compatible; source-watcher/1.0)"\ntimeout_seconds = 15.0\n',
        encoding="utf-8",
    )
    settings = load_fetch_settings(inst)
    assert settings.user_agent == "Mozilla/5.0 (compatible; source-watcher/1.0)"
    assert settings.timeout_seconds == 15.0

    # Rejects URLs or email addresses in user_agent.
    fetch_toml.write_text('user_agent = "bot (+https://neubach.example)"\n', encoding="utf-8")
    with pytest.raises(InstanceConfigError, match="user_agent"):
        load_fetch_settings(inst)

    fetch_toml.write_text('user_agent = "bot admin@neubach.example"\n', encoding="utf-8")
    with pytest.raises(InstanceConfigError, match="user_agent"):
        load_fetch_settings(inst)

    # Rejects unknown keys.
    fetch_toml.write_text(
        'user_agent = "Mozilla/5.0 (compatible; source-watcher/1.0)"\nsecret = "x"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match="secret"):
        load_fetch_settings(inst)


def test_fetch_ipv4_neutral_ua_conditional_get_and_every_cadence(
    tmp_path: Path, termine_helpers: Any
) -> None:
    """Req 1 & 2: IPv4 fetch, neutral UA, ETag/If-Modified-Since -> 304, and 'every' respected."""
    certs = create_test_certs(tmp_path / "certs")
    etag = '"v1-abc"'
    last_mod = "Sat, 26 Dec 2026 10:00:00 GMT"

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/cal.ics":
            if (
                req.headers.get("if-none-match") == etag
                and req.headers.get("if-modified-since") == last_mod
            ):
                return MockResponse(status=304, headers={"ETag": etag, "Last-Modified": last_mod})
            return MockResponse(
                status=200,
                body=SAMPLE_ICS,
                headers={"ETag": etag, "Last-Modified": last_mod},
            )
        return MockResponse(status=404)

    settings = FetchSettings(
        user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
        delay_seconds=0.0,
    )
    state_path = tmp_path / "fetch-state.json"

    with LocalHttpServer(route, certs=certs) as srv:
        sources = {
            "parish": _source_at(termine_helpers, "parish", f"{srv.base_url}/cal.ics", every="6h")
        }
        t0 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

        # First round: fetches 200 and writes payload + .fetch.json.
        res1 = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "run1",
            state_path=state_path,
            as_of=t0,
            verify=srv.client_ssl_context(),
        )
        assert len(srv.requests) == 1
        assert srv.requests[0].client_ip == "127.0.0.1"
        assert srv.requests[0].headers["user-agent"] == settings.user_agent
        assert res1.outcomes[0].state == "ok"
        assert (tmp_path / "run1" / "parish.ics").read_bytes() == SAMPLE_ICS
        rec1 = read_fetch_record(tmp_path / "run1" / "parish.fetch.json")
        assert rec1.sha256 == hashlib.sha256(SAMPLE_ICS).hexdigest()
        assert rec1.etag == etag
        assert rec1.last_modified == last_mod
        assert rec1.file == "parish.ics"

        # 2 hours later (< 6h every): source is NOT due and MUST NOT be asked.
        res2 = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "run2",
            state_path=state_path,
            as_of=t0 + timedelta(hours=2),
            verify=srv.client_ssl_context(),
        )
        assert len(srv.requests) == 1
        assert res2.outcomes[0].action == "not_due"

        # 6 hours later: due again; sends If-None-Match & If-Modified-Since and gets 304.
        res3 = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "run3",
            state_path=state_path,
            as_of=t0 + timedelta(hours=6),
            verify=srv.client_ssl_context(),
        )
        assert len(srv.requests) == 2
        assert srv.requests[1].headers["if-none-match"] == etag
        assert srv.requests[1].headers["if-modified-since"] == last_mod
        assert res3.outcomes[0].state == "not_modified"
        assert res3.outcomes[0].http_status == 304


def test_fetch_redirects_size_limit_and_timeout(tmp_path: Path, termine_helpers: Any) -> None:
    """Req 1: redirects allowed only within https + declared host; size and timeout enforced."""
    certs = create_test_certs(tmp_path / "certs")
    other_certs = create_test_certs(tmp_path / "other_certs", prefix="other")

    with (
        LocalHttpServer(lambda _r: MockResponse(status=200, body=SAMPLE_ICS)) as plain_http,
        LocalHttpServer(
            lambda _r: MockResponse(status=200, body=SAMPLE_ICS), certs=other_certs
        ) as other_https,
    ):

        def route(req: RecordedRequest) -> MockResponse:
            if req.path == "/same-host-redir":
                return MockResponse(status=302, headers={"Location": "/target.ics"})
            if req.path == "/target.ics":
                return MockResponse(status=200, body=SAMPLE_ICS)
            if req.path == "/downgrade":
                return MockResponse(
                    status=301, headers={"Location": f"{plain_http.base_url}/cal.ics"}
                )
            if req.path == "/other-host":
                return MockResponse(
                    status=302, headers={"Location": f"{other_https.base_url}/cal.ics"}
                )
            if req.path == "/huge":
                return MockResponse(status=200, body=b"A" * 5000)
            if req.path == "/slow":
                return MockResponse(status=200, body=SAMPLE_ICS, delay_seconds=0.4)
            return MockResponse(status=404)

        settings = FetchSettings(
            user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
            timeout_seconds=0.15,
            max_bytes=1024,
            delay_seconds=0.0,
        )

        with LocalHttpServer(route, certs=certs) as srv:
            sources = {
                "a_good": _source_at(termine_helpers, "a_good", f"{srv.base_url}/same-host-redir"),
                "b_downgrade": _source_at(
                    termine_helpers, "b_downgrade", f"{srv.base_url}/downgrade"
                ),
                "c_other": _source_at(termine_helpers, "c_other", f"{srv.base_url}/other-host"),
                "d_huge": _source_at(termine_helpers, "d_huge", f"{srv.base_url}/huge"),
                "e_slow": _source_at(termine_helpers, "e_slow", f"{srv.base_url}/slow"),
            }
            res = fetch_sources(
                sources,
                settings=settings,
                out_dir=tmp_path / "out",
                state_path=tmp_path / "state.json",
                as_of=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
                verify=srv.client_ssl_context(),
            )
            by_id = {o.source_id: o for o in res.outcomes}
            assert by_id["a_good"].state == "ok"
            assert by_id["b_downgrade"].state == "unreachable"
            assert by_id["c_other"].state == "unreachable"
            assert by_id["d_huge"].state == "unreadable"
            assert by_id["e_slow"].state == "unreachable"
            # Neither plain HTTP nor the other HTTPS server was ever contacted.
            assert plain_http.requests == []
            assert other_https.requests == []


def test_refusal_by_status_and_refusal_texts_stops_host_and_doubles_backoff_to_one_day(
    tmp_path: Path, termine_helpers: Any
) -> None:
    """Req 2: refusal stops all remaining requests to that host and doubles pause up to 86400s."""
    certs = create_test_certs(tmp_path / "certs")
    mode = {"response": "status_429"}

    def route(req: RecordedRequest) -> MockResponse:
        if mode["response"] == "status_429":
            return MockResponse(status=429, body=b"Too Many Requests")
        if mode["response"] == "body_refusal":
            return MockResponse(
                status=200,
                body=b"<html><body>Zu viele Zugriffe aus Ihrem Netzwerk</body></html>",
            )
        return MockResponse(status=200, body=SAMPLE_ICS)

    settings = FetchSettings(
        user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
        delay_seconds=0.0,
        initial_backoff_seconds=3600,
        max_backoff_seconds=86400,
    )
    state_path = tmp_path / "fetch-state.json"

    with LocalHttpServer(route, certs=certs) as srv:
        # Two sources on the SAME host; first refusal must prevent asking the second.
        sources = {
            "a_first": _source_at(
                termine_helpers,
                "a_first",
                f"{srv.base_url}/a.ics",
                every="1h",
                refusal_texts=("Zu viele Zugriffe aus Ihrem Netzwerk",),
            ),
            "b_second": _source_at(
                termine_helpers,
                "b_second",
                f"{srv.base_url}/b.ics",
                every="1h",
                refusal_texts=("Zu viele Zugriffe aus Ihrem Netzwerk",),
            ),
        }
        t = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

        # Round 1: HTTP 429 on a_first -> b_second is NOT requested; pause = 3600s (1h).
        r1 = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "r1",
            state_path=state_path,
            as_of=t,
            verify=srv.client_ssl_context(),
        )
        assert [req.path for req in srv.requests] == ["/a.ics"]
        assert {o.source_id: o.action for o in r1.outcomes} == {
            "a_first": "fetched",
            "b_second": "host_refused",
        }
        assert load_fetch_state(state_path).hosts["127.0.0.1"].pause_seconds == 3600

        # 30 minutes later: host is still paused (outlives the round) -> 0 requests.
        r_paused = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "r_paused",
            state_path=state_path,
            as_of=t + timedelta(minutes=30),
            verify=srv.client_ssl_context(),
        )
        assert len(srv.requests) == 1
        assert all(o.action == "backoff" for o in r_paused.outcomes)

        # Repeated refusals (including HTTP 200 body refusal_texts) double pause: 2h, 4h, 8h, 16h, 24h, 24h.
        mode["response"] = "body_refusal"
        expected_pauses = [7200, 14400, 28800, 57600, 86400, 86400]
        cur_t = t + timedelta(seconds=3600)
        for idx, want_pause in enumerate(expected_pauses):
            fetch_sources(
                sources,
                settings=settings,
                out_dir=tmp_path / f"ref_{idx}",
                state_path=state_path,
                as_of=cur_t,
                verify=srv.client_ssl_context(),
            )
            host_st = load_fetch_state(state_path).hosts["127.0.0.1"]
            assert host_st.pause_seconds == want_pause
            cur_t = cur_t + timedelta(seconds=want_pause)

        # Clean response clears the host backoff.
        mode["response"] = "ok"
        r_ok = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "r_ok",
            state_path=state_path,
            as_of=cur_t,
            verify=srv.client_ssl_context(),
        )
        assert all(o.state == "ok" for o in r_ok.outcomes)
        assert load_fetch_state(state_path).hosts["127.0.0.1"].pause_seconds == 0


def test_left_out_sources_are_never_fetched_and_reasons_are_reported(
    tmp_path: Path, termine_helpers: Any
) -> None:
    """Req 3: sources without [release], format=page, or original.public=true are left out."""
    certs = create_test_certs(tmp_path / "certs")

    with LocalHttpServer(lambda _r: MockResponse(status=200, body=SAMPLE_ICS), certs=certs) as srv:
        sources = {
            "unreleased": _source_at(
                termine_helpers, "unreleased", f"{srv.base_url}/u.ics", released=False
            ),
            "page_src": _source_at(
                termine_helpers, "page_src", f"{srv.base_url}/p.html", fmt="page", released=True
            ),
            "council_pub": _source_at(
                termine_helpers,
                "council_pub",
                f"{srv.base_url}/c.ics",
                released=True,
                public_original=True,
            ),
            "ok_src": _source_at(
                termine_helpers, "ok_src", f"{srv.base_url}/ok.ics", released=True
            ),
        }
        res = fetch_sources(
            sources,
            settings=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
            ),
            out_dir=tmp_path / "out",
            state_path=tmp_path / "state.json",
            as_of=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
            verify=srv.client_ssl_context(),
        )
        assert [r.path for r in srv.requests] == ["/ok.ics"]
        left = {o.source_id: o.reason for o in res.left_out}
        assert left == {
            "unreleased": "no [release]",
            "page_src": "format is page",
            "council_pub": "original.public is true",
        }
