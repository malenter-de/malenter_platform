"""Unit tests for one-round lifecycle, --readings merge, no-change skip, dry-run and privacy."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from event_feeds import reading_to_json
from termine.config import FtpsSettings
from termine.round import format_round_report, run_round

from .._ftps_test_server import LocalFtpsServer
from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import (
    SECRET_EMAIL,
    SECRET_PERSON,
    SECRET_PW,
    SECRET_STREET,
    SECRET_TITLE,
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


def test_round_full_lifecycle_readings_merge_noop_skip_dry_run_and_privacy(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Req 3, 6, 7, 8: full round, --readings merge, --first-upload, no-change skip, --dry-run, redacted report."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    ics_state = {"body": make_ics_body(SECRET_TITLE, uid="p-1", day="20270501")}

    def source_route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            return MockResponse(status=200, body=ics_state["body"])
        return MockResponse(status=404)

    remote_root = tmp_path / "ftps_root"
    state_dir = tmp_path / "state"
    originals_dir = tmp_path / "originals"
    ext_readings = tmp_path / "ext_readings"
    ext_readings.mkdir()

    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    council_reading = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "ALLRIS-Sitzung-77",
                "Bauausschuss Neubach",
                termine_helpers.berlin_dt(2027, 5, 10, 18, 0),
                location_text="Gemeindehaus",
            )
        ],
        fetched_at=t0,
        address="https://council.neubach.example/cal.ics",
        sha256=hashlib.sha256(b"council").hexdigest(),
    )
    (ext_readings / "council.json").write_text(reading_to_json(council_reading), encoding="utf-8")

    db = make_termine_db()

    with (
        LocalHttpServer(source_route, certs=certs) as src_srv,
        LocalFtpsServer(remote_root, certs=certs, password=SECRET_PW) as ftps_srv,
    ):
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{src_srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        fake_store = FakeReleaseStore("https://kalender.neubach.example")
        ftps_cfg = FtpsSettings(
            host="localhost",
            user=ftps_srv.user,
            password=SECRET_PW,
            port=ftps_srv.port,
            ca_file=certs.ca_pem,
        )

        # Round 1: --first-upload skips portal check, merges --readings, creates Release 1, uploads via FTPS.
        rep1 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=state_dir,
            originals_dir=originals_dir,
            readings_dir=ext_readings,
            first_upload=True,
            as_of=t0,
            ftps_settings_loader=lambda: ftps_cfg,
            fetch_verify=src_srv.client_ssl_context(),
            release_fn=fake_store.do_release,
            latest_release_loader=fake_store.load_latest,
        )
        assert rep1.release_created is not None
        assert rep1.release_created.release_id == 1
        assert rep1.first_upload_skipped_check is True
        assert rep1.upload_report is not None and len(rep1.upload_report.uploaded) > 0
        assert ftps_srv.connection_count == 1
        assert (remote_root / "abo/alles.ics").is_file()
        assert (remote_root / "api/v1/dates.json").is_file()

        # Check report privacy and completeness (Req 3 & 8).
        text1 = format_round_report(rep1)
        assert "source parish:" in text1
        assert "source council:" in text1 and "left_out=original.public is true" in text1
        assert "source draft:" in text1 and "left_out=no [release]" in text1
        assert "source webpage:" in text1 and "left_out=format is page" in text1
        assert "release: created" in text1
        assert "upload: uploaded=" in text1 and "(first-upload check skipped)" in text1
        for forbidden in (
            SECRET_TITLE,
            "Bauausschuss Neubach",
            SECRET_PERSON,
            SECRET_STREET,
            SECRET_EMAIL,
            SECRET_PW,
            "https://",
            "localhost",
        ):
            assert forbidden not in text1, f"Sensitive value {forbidden!r} leaked into round report"

        # Round 2 (1 hour later, no changes): NO new release and NO upload!
        rep2 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=state_dir,
            originals_dir=originals_dir,
            as_of=t0 + timedelta(hours=1),
            ftps_settings_loader=lambda: ftps_cfg,
            fetch_verify=src_srv.client_ssl_context(),
            release_fn=fake_store.do_release,
            latest_release_loader=fake_store.load_latest,
        )
        assert rep2.release_skipped is True
        assert rep2.upload_skipped is True
        assert len(fake_store.releases) == 1
        assert ftps_srv.connection_count == 1
        text2 = format_round_report(rep2)
        assert "release: skipped (no changes)" in text2
        assert "upload: skipped (no changes)" in text2

        # Round 3 (7 hours later, new event, WITHOUT --first-upload): portal check runs and passes!
        ics_state["body"] = make_ics_body("Zweiter Termin", uid="p-2", day="20270515")

        def portal_https_route(_req: RecordedRequest) -> MockResponse:
            return MockResponse(
                status=200,
                body=b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n",
                headers={"Content-Type": "text/calendar; charset=utf-8"},
            )

        with (
            LocalHttpServer(portal_https_route, certs=certs) as portal_https,
            LocalHttpServer(
                lambda r: MockResponse(
                    status=301, headers={"Location": f"{portal_https.base_url}{r.path}"}
                )
            ) as portal_http,
        ):
            rep3 = run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=state_dir,
                originals_dir=originals_dir,
                as_of=t0 + timedelta(hours=7),
                ftps_settings_loader=lambda: ftps_cfg,
                fetch_verify=src_srv.client_ssl_context(),
                probe_verify=portal_https.client_ssl_context(),
                probe_http_base_override=portal_http.base_url,
                probe_portal_site_override=portal_https.base_url,
                release_fn=fake_store.do_release,
                latest_release_loader=fake_store.load_latest,
            )
            assert rep3.release_created is not None and rep3.release_created.release_id == 2
            assert rep3.first_upload_skipped_check is False
            assert len(portal_http.requests) == 1
            assert len(portal_https.requests) == 1

        # Round 4 (--dry-run): writes verified bundle to local folder, never calls FTPS loader.
        dry_out = tmp_path / "dry_out"
        ftps_called = False

        def forbid_ftps() -> FtpsSettings:
            nonlocal ftps_called
            ftps_called = True
            return ftps_cfg

        rep_dry = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=state_dir,
            originals_dir=originals_dir,
            dry_run=True,
            dry_run_out=dry_out,
            as_of=t0 + timedelta(hours=8),
            ftps_settings_loader=forbid_ftps,
            fetch_verify=src_srv.client_ssl_context(),
            release_fn=fake_store.do_release,
            latest_release_loader=fake_store.load_latest,
        )
        assert ftps_called is False
        assert rep_dry.dry_run is True
        assert (dry_out / "abo/alles.ics").is_file()
        assert (dry_out / "api/v1/dates.json").is_file()
