"""Unit tests for readings_address config and fetch --collected-only."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from malenter.instance import InstanceConfigError
from termine._fetch_transport import build_ipv4_client, fetch_one_url
from termine.config import FetchSettings, load_fetch_settings
from termine.fetch import fetch_sources
from termine.sources import load_all_calendar_sources

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


def _write_sources_instance(
    tmp_path: Path,
    *,
    council_a_url: str,
    council_b_url: str,
    parish_url: str,
) -> Path:
    inst = tmp_path / "neubach"
    src_dir = inst / "calendar" / "sources"
    src_dir.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    for sid, url, public, released in (
        ("council_a", council_a_url, True, True),
        ("council_b", council_b_url, True, True),
        ("parish", parish_url, False, True),
        ("draft_council", "https://draft.neubach.example/cal.ics", True, False),
    ):
        release_block = '[release]\nby = "Tester"\non = 2026-12-25\n' if released else ""
        orig_block = (
            "[original]\npublic = true\nchecked_by_hand_on = 2026-12-25\n"
            if public
            else "[original]\npublic = false\n"
        )
        (src_dir / f"{sid}.toml").write_text(
            f"""
id = "{sid}"
name = "Quelle {sid}"
homepage = "https://{sid}.neubach.example/"
format = "ical"
address = "{url}"
lane = "direct"
every = "3h"
rank = 2
feeds = ["alles"]
default_category = "rathaus"

[terms]
licence = "none stated"
read_on = 2026-12-25
note = "Public."
note_de = "Öffentlich."
note_en = "Public."

{release_block}
{orig_block}
""",
            encoding="utf-8",
        )
    return inst


def test_fetch_toml_readings_address_validation(tmp_path: Path) -> None:
    """Req 7: readings_address is optional and strictly validated as an https folder URL."""
    inst = tmp_path / "neubach"
    (inst / "calendar").mkdir(parents=True)
    fetch_toml = inst / "calendar" / "fetch.toml"

    fetch_toml.write_text(
        'user_agent = "Mozilla/5.0 (compatible; watcher/1.0)"\n', encoding="utf-8"
    )
    assert load_fetch_settings(inst).readings_address is None

    url = "https://github.com/example-org/example-repo/releases/download/termine-readings/"
    fetch_toml.write_text(
        f'user_agent = "Mozilla/5.0 (compatible; watcher/1.0)"\nreadings_address = "{url}"\n',
        encoding="utf-8",
    )
    assert load_fetch_settings(inst).readings_address == url

    for bad in (
        "http://example.org/readings/",
        "https://example.org/readings",
        "https://user:pass@example.org/readings/",
        "https://example.org/readings/?a=1",
        "https://example.org/readings/#frag",
        "https://example.org/read ings/",
    ):
        fetch_toml.write_text(
            f'user_agent = "Mozilla/5.0 (compatible; watcher/1.0)"\nreadings_address = "{bad}"\n',
            encoding="utf-8",
        )
        with pytest.raises(InstanceConfigError, match="readings_address"):
            load_fetch_settings(inst)


def test_fetch_collected_only_selects_only_released_public_sources(tmp_path: Path) -> None:
    """Req 2: --collected-only fetches only released original.public=true sources; default unchanged."""
    certs = create_test_certs(tmp_path / "certs")
    hits: list[str] = []
    sample = (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        b"BEGIN:VEVENT\r\nUID:ALLRIS-1\r\nDTSTART;TZID=Europe/Berlin:20270510T180000\r\n"
        b"SUMMARY:Sitzung\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )

    def route(req: RecordedRequest) -> MockResponse:
        hits.append(req.path)
        return MockResponse(200, sample)

    with LocalHttpServer(route, certs=certs) as srv:
        inst = _write_sources_instance(
            tmp_path,
            council_a_url=f"{srv.base_url}/a.ics",
            council_b_url=f"{srv.base_url}/b.ics",
            parish_url=f"{srv.base_url}/parish.ics",
        )
        sources = load_all_calendar_sources(inst)
        settings = FetchSettings(
            user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
        )

        res_default = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "out_default",
            state_path=tmp_path / "state_default.json",
            verify=srv.client_ssl_context(),
        )
        assert hits == ["/parish.ics"]
        left_default = {o.source_id: o.reason for o in res_default.left_out}
        assert left_default["council_a"] == "original.public is true"
        assert left_default["council_b"] == "original.public is true"
        assert left_default["draft_council"] == "no [release]"

        hits.clear()
        res_col = fetch_sources(
            sources,
            settings=settings,
            out_dir=tmp_path / "out_col",
            state_path=tmp_path / "state_col.json",
            verify=srv.client_ssl_context(),
            collected_only=True,
        )
        assert hits == ["/a.ics", "/b.ics"]
        left_col = {o.source_id: o.reason for o in res_col.left_out}
        assert left_col["parish"] == "original.public is false"
        assert left_col["draft_council"] == "no [release]"


def test_cross_host_redirect_strips_conditional_headers(tmp_path: Path) -> None:
    """Cross-host https redirects drop origin-scoped If-None-Match / If-Modified-Since headers."""
    certs = create_test_certs(tmp_path / "certs")
    origin_headers: list[dict[str, str]] = []
    cdn_headers: list[dict[str, str]] = []

    def cdn_route(req: RecordedRequest) -> MockResponse:
        cdn_headers.append(dict(req.headers))
        return MockResponse(200, b"{}")

    with (
        LocalHttpServer(cdn_route, certs=certs) as cdn_srv,
        LocalHttpServer(
            lambda req: (
                origin_headers.append(dict(req.headers))
                or MockResponse(302, headers={"Location": f"https://127.0.0.1:{cdn_srv.port}/a"})
            ),
            certs=certs,
        ) as origin_srv,
    ):
        settings = FetchSettings(
            user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
        )
        client, box = build_ipv4_client(settings, verify=origin_srv.client_ssl_context())
        with client:
            kind, status, body, _hdrs, _detail = fetch_one_url(
                client,
                box,
                f"https://localhost:{origin_srv.port}/start",
                declared_host="localhost",
                declared_port=origin_srv.port,
                etag='"v1"',
                last_modified="Mon, 28 Dec 2026 07:00:00 GMT",
                max_bytes=1024,
                max_redirects=2,
                timeout_seconds=10.0,
                now=datetime(2026, 12, 28, 7, 23, tzinfo=UTC),
                allow_cross_host_redirects=True,
            )
        assert kind == "ok" and status == 200 and body == b"{}"
        assert origin_headers[0].get("if-none-match") == '"v1"'
        assert "if-none-match" not in cdn_headers[0]
        assert "if-modified-since" not in cdn_headers[0]
