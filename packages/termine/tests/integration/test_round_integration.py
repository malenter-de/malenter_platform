"""Integration tests for Malente fetch settings, docs hygiene and multi-format sandboxed round."""

from __future__ import annotations

import tomllib
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter import sandbox
from malenter.instance import load_instance
from termine.config import load_fetch_settings
from termine.fetch import fetch_sources
from termine.load import load_readings_folder
from termine.match import match_instance
from termine.read import read_fetched_folder

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"
EVENT_FEEDS_FIXTURES = REPO_ROOT / "packages" / "event_feeds" / "tests" / "integration" / "fixtures"


def test_malente_calendar_fetch_settings_match_neutral_platform_user_agent() -> None:
    """Req 1: Malente's calendar fetch.toml matches instances/malente/sources/*.toml neutral UA."""
    cal_settings = load_fetch_settings(MALENTE_INSTANCE)
    source_uas: set[str] = set()
    for src_toml in sorted((MALENTE_INSTANCE / "sources").glob("*.toml")):
        raw = tomllib.loads(src_toml.read_text(encoding="utf-8"))
        if "user_agent" in raw:
            source_uas.add(str(raw["user_agent"]))
    assert source_uas == {cal_settings.user_agent}
    low = cal_settings.user_agent.lower()
    assert "malente" not in low
    assert "http" not in low
    assert "@" not in low

    inst_raw = tomllib.loads((MALENTE_INSTANCE / "instance.toml").read_text(encoding="utf-8"))
    source_code = str(inst_raw["portal"]["source_code"]).rstrip("/")
    assert cal_settings.readings_address == f"{source_code}/releases/download/termine-readings/"


def test_calendar_round_doc_names_exit_codes_settings_and_no_machine_or_login() -> None:
    """Req 9: docs/development/calendar-round.md covers usage, codes, paths, settings without hostnames or logins."""
    doc = (REPO_ROOT / "docs" / "development" / "calendar-round.md").read_text(encoding="utf-8")
    assert "just termine-round" in doc
    for var in (
        "MALENTER_DATABASE_URL",
        "TERMINE_FTPS_HOST",
        "TERMINE_FTPS_USER",
        "TERMINE_FTPS_PASSWORD",
        "TERMINE_STATE_DIR",
        "TERMINE_ORIGINALS_DIR",
    ):
        assert var in doc
    for code in ("`0`", "`2`", "`10`", "`11`", "`12`", "`13`", "`14`", "`15`", "`16`"):
        assert code in doc
    # Never names a deployment host/machine or login.
    low = doc.lower()
    for forbidden in ("sapling", "all-inkl", "thinkpad", "tailscale", "kyell"):
        assert forbidden not in low


def test_fetch_read_load_match_real_event_feeds_fixtures_through_sandbox(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Integration: real parish.ics, tourism.json and association.rss flow through HTTPS -> intake+sandbox -> DB."""
    ok_bwrap, _ = sandbox.bwrap_available()
    if not ok_bwrap:
        monkeypatch.setattr(sandbox, "_find_bwrap", lambda: "fake-bwrap")
        monkeypatch.setattr(
            sandbox,
            "build_bwrap_command",
            lambda input_path, inner_command, **_kw: (list(inner_command), str(input_path)),
        )

    certs = create_test_certs(tmp_path / "certs")
    payloads = {
        "/parish.ics": (EVENT_FEEDS_FIXTURES / "parish.ics").read_bytes(),
        "/tourism.json": (EVENT_FEEDS_FIXTURES / "tourism.json").read_bytes(),
        "/association.rss": (EVENT_FEEDS_FIXTURES / "association.rss").read_bytes(),
    }

    def route(req: RecordedRequest) -> MockResponse:
        if req.path in payloads:
            return MockResponse(status=200, body=payloads[req.path])
        return MockResponse(status=404)

    inst = tmp_path / "neubach"
    (inst / "calendar" / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    inst_cfg = load_instance(inst)
    settings = load_fetch_settings(MALENTE_INSTANCE)
    settings = replace(settings, delay_seconds=0.0)

    with LocalHttpServer(route, certs=certs) as srv:
        sources = {
            "parish": replace(
                termine_helpers.make_source("parish", fmt="ical", default_category="kirche"),
                address=f"{srv.base_url}/parish.ics",
            ),
            "tourism": replace(
                termine_helpers.make_source(
                    "tourism", fmt="destination_one", default_category="veranstaltungen"
                ),
                address=f"{srv.base_url}/tourism.json",
            ),
            "assoc": replace(
                termine_helpers.make_source("assoc", fmt="rss", default_category="vereine"),
                address=f"{srv.base_url}/association.rss",
            ),
        }

        fetched_dir = tmp_path / "fetched"
        readings_dir = tmp_path / "readings"
        t0 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

        fetch_res = fetch_sources(
            sources,
            settings=settings,
            out_dir=fetched_dir,
            state_path=tmp_path / "fetch-state.json",
            as_of=t0,
            verify=srv.client_ssl_context(),
        )
        assert all(o.state == "ok" for o in fetch_res.outcomes)

        read_res = read_fetched_folder(
            fetched_dir, readings_dir, instance=inst_cfg, sources=sources
        )
        assert all(o.state == "ok" for o in read_res.outcomes)

        db = make_termine_db()
        loaded = load_readings_folder(db, readings_dir, sources=sources)
        assert len(loaded) == 3
        assert all(not r.held for r in loaded)
        match_rep = match_instance(db, instance=inst_cfg, sources=sources, as_of=t0)
        assert match_rep.shown_events > 0
