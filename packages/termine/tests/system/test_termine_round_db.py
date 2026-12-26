"""PostgreSQL system test for one full calendar round over local HTTPS and FTPS."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import psycopg
import pytest

from malenter import db
from malenter.register import register_datasets
from termine.config import FtpsSettings
from termine.round import format_round_report, run_round

pytestmark = pytest.mark.system

_TESTS_DIR = Path(__file__).resolve().parents[1]


def _load_helper(name: str) -> ModuleType:
    path = _TESTS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_termine_test_{name}", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_http_mod = _load_helper("_http_test_server")
_ftps_mod = _load_helper("_ftps_test_server")
LocalHttpServer = _http_mod.LocalHttpServer
MockResponse = _http_mod.MockResponse
RecordedRequest = _http_mod.RecordedRequest
create_test_certs = _http_mod.create_test_certs
LocalFtpsServer = _ftps_mod.LocalFtpsServer


def _write_instance(tmp_path: Path, *, source_url: str, portal_site: str) -> Path:
    inst = tmp_path / "neubach"
    src_dir = inst / "calendar" / "sources"
    src_dir.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f"""
state = "SH"

[area]
ars = "990550028028"
name = "Neubach"
level = "municipality"

[[area.localities]]
slug = "altbach"
name = "Altbach"

[portals.termine]
site = "{portal_site}"

[datasets.termine]
title = "Termine Neubach"
description = "Öffentliche Termine in Neubach."
licence = "CC-BY-4.0"
cadence = "daily"
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "fetch.toml").write_text(
        'user_agent = "Mozilla/5.0 (compatible; source-watcher/1.0)"\ndelay_seconds = 0.0\n',
        encoding="utf-8",
    )
    (inst / "calendar" / "feeds.toml").write_text(
        """
[[feed]]
slug = "alles"
group = "all"
title = { de = "Alles in Neubach", en = "All in Neubach" }
description = { de = "Alle Termine.", en = "All dates." }

[[feed]]
slug = "kirche"
group = "topic"
title = { de = "Kirche", en = "Church" }
description = { de = "Kirche.", en = "Church." }
categories = ["kirche"]
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "categories.toml").write_text(
        """
[[category]]
slug = "kirche"
name = { de = "Kirche", en = "Church" }
""",
        encoding="utf-8",
    )
    (src_dir / "parish.toml").write_text(
        f"""
id = "parish"
name = "Kirchengemeinde Neubach"
homepage = "https://parish.neubach.example/"
format = "ical"
address = "{source_url}"
lane = "direct"
every = "6h"
rank = 1
feeds = ["alles", "kirche"]
default_category = "kirche"

[terms]
licence = "none stated"
read_on = 2026-12-25
note = "Public."
note_de = "Öffentlich."
note_en = "Public."

[release]
by = "Tester"
on = 2026-12-25
""",
        encoding="utf-8",
    )
    return inst


@pytest.mark.timeout(60)
def test_termine_round_end_to_end_on_postgres(database_url: str, tmp_path: Path) -> None:
    """Full PostgreSQL round: fetch -> sandbox read -> load -> match -> release -> publish -> FTPS."""
    db.upgrade(database_url, "head")
    certs = create_test_certs(tmp_path / "certs")
    ics_v1 = (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        b"BEGIN:VEVENT\r\nUID:pg-1\r\nDTSTART;TZID=Europe/Berlin:20270601T180000\r\n"
        b"SUMMARY:Sommerkonzert\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    ics_v2 = (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        b"BEGIN:VEVENT\r\nUID:pg-1\r\nDTSTART;TZID=Europe/Berlin:20270601T190000\r\n"
        b"SUMMARY:Sommerkonzert\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    state = {"body": ics_v1}

    def src_route(req: RecordedRequest) -> MockResponse:
        if req.path == "/cal.ics":
            return MockResponse(status=200, body=state["body"])
        return MockResponse(status=404)

    remote_root = tmp_path / "ftps_root"
    state_dir = tmp_path / "state"
    originals_dir = tmp_path / "originals"

    with (
        LocalHttpServer(src_route, certs=certs) as src_srv,
        LocalFtpsServer(remote_root, certs=certs) as ftps_srv,
    ):
        inst = _write_instance(
            tmp_path,
            source_url=f"{src_srv.base_url}/cal.ics",
            portal_site="https://kalender.neubach.example",
        )
        ftps_cfg = FtpsSettings(
            host="localhost",
            user=ftps_srv.user,
            password=ftps_srv.password,
            port=ftps_srv.port,
            ca_file=certs.ca_pem,
        )
        t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)

        with psycopg.connect(database_url) as conn:
            register_datasets(conn, inst)

            # Round 1 (--first-upload): creates release 1 and uploads over FTPS.
            r1 = run_round(
                conn,
                instance_dir=inst,
                state_dir=state_dir,
                originals_dir=originals_dir,
                first_upload=True,
                as_of=t0,
                ftps_settings_loader=lambda: ftps_cfg,
                fetch_verify=src_srv.client_ssl_context(),
            )
            assert r1.release_created is not None
            assert (remote_root / "abo/alles.ics").is_file()
            assert "Sommerkonzert" not in format_round_report(r1)

            # Round 2 (no changes): skips release and upload.
            r2 = run_round(
                conn,
                instance_dir=inst,
                state_dir=state_dir,
                originals_dir=originals_dir,
                as_of=t0 + timedelta(hours=1),
                ftps_settings_loader=lambda: ftps_cfg,
                fetch_verify=src_srv.client_ssl_context(),
            )
            assert r2.release_skipped is True
            assert r2.upload_skipped is True
            assert ftps_srv.connection_count == 1

            # Round 3 (time changed after 7h, WITHOUT --first-upload): portal check passes,
            # creates release 2 and updates remote .ics.
            state["body"] = ics_v2

            def portal_https_route(_req: object) -> MockResponse:
                return MockResponse(
                    status=200,
                    body=b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n",
                    headers={"Content-Type": "text/calendar; charset=utf-8"},
                )

            with (
                LocalHttpServer(portal_https_route, certs=certs) as portal_https,
                LocalHttpServer(
                    lambda req: MockResponse(
                        status=301, headers={"Location": f"{portal_https.base_url}{req.path}"}
                    )
                ) as portal_http,
            ):
                r3 = run_round(
                    conn,
                    instance_dir=inst,
                    state_dir=state_dir,
                    originals_dir=originals_dir,
                    as_of=t0 + timedelta(hours=7),
                    ftps_settings_loader=lambda: ftps_cfg,
                    fetch_verify=src_srv.client_ssl_context(),
                    probe_verify=portal_https.client_ssl_context(),
                    probe_http_base_override=portal_http.base_url,
                    probe_portal_site_override=portal_https.base_url,
                )
            assert r3.release_created is not None
            assert r3.release_created.release_id != r1.release_created.release_id
            assert r3.first_upload_skipped_check is False
            assert b"20270601T190000" in (remote_root / "abo/alles.ics").read_bytes()
