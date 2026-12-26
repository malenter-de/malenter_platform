"""Regression tests for review_1 findings M1, M4, M5, L2, L3 and M7 round mutants."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from event_feeds import reading_to_json
from termine._round_helpers import sanitize_error_detail
from termine.config import FtpsSettings
from termine.ics_verify import IcsVerificationError
from termine.round import RoundStepError, run_round

from .._ftps_test_server import LocalFtpsServer
from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import (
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


def test_m1_readings_change_older_than_release_survives_release_failure(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M1: a --readings update with fetched_at < last release must still release after retry."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("Kirchtermin", uid="p-1", day="20270501")

    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        ext_dir = tmp_path / "ext"
        ext_dir.mkdir()

        t_old = datetime(2026, 12, 26, 9, 0, tzinfo=UTC)
        t_rel = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
        t_change = datetime(2026, 12, 26, 9, 30, tzinfo=UTC)

        def write_council(title: str, ts: datetime) -> None:
            r = termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "ALLRIS-1",
                        title,
                        termine_helpers.berlin_dt(2027, 5, 10, 18, 0),
                        location_text="Gemeindehaus",
                    )
                ],
                fetched_at=ts,
                address="https://council.neubach.example/cal.ics",
                sha256=hashlib.sha256(title.encode()).hexdigest(),
            )
            (ext_dir / "council.json").write_text(reading_to_json(r), encoding="utf-8")

        # Round 1 (10:00): loads council (09:00, "Alter Titel"), releases at 10:00.
        write_council("Alter Titel", t_old)
        run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            readings_dir=ext_dir,
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=t_rel,
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )

        # Round 2 (10:30): council updated with fetched_at=09:30 (< 10:00), release fails once!
        write_council("Neuer Titel", t_change)
        with pytest.raises(RoundStepError) as exc_info:
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                readings_dir=ext_dir,
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=datetime(2026, 12, 26, 10, 30, tzinfo=UTC),
                fetch_verify=srv.client_ssl_context(),
                release_fn=lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("release boom")),
                latest_release_loader=store.load_latest,
            )
        assert exc_info.value.step == "release"

        # Round 3 (11:00): no new readings -> MUST still create Release 2 with "Neuer Titel"!
        rep3 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=datetime(2026, 12, 26, 11, 0, tzinfo=UTC),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep3.release_created is not None
        assert any(d.title == "Neuer Titel" for d in store.releases[-1].dates)


def test_m4_instance_config_changes_trigger_new_release(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M4: changes to feed titles, source metadata, terms/licence, portal site or feeds trigger release."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("Kirchtermin", uid="m4-1", day="20270501")
    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)

    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")

        def run_at(minutes: int) -> Any:
            return run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=t0 + timedelta(minutes=minutes),
                fetch_verify=srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )

        assert run_at(0).release_created is not None

        # 1. Feed title change
        feeds_path = inst / "calendar" / "feeds.toml"
        feeds_path.write_text(
            feeds_path.read_text(encoding="utf-8").replace("Alles in Neubach", "Alle Termine Neu"),
            encoding="utf-8",
        )
        assert run_at(10).release_created is not None, "feed title change not detected"

        # 2. Source name change
        parish_path = inst / "calendar" / "sources" / "parish.toml"
        parish_path.write_text(
            parish_path.read_text(encoding="utf-8").replace(
                "Kirchengemeinde Neubach", "Ev. Kirchengemeinde Neubach"
            ),
            encoding="utf-8",
        )
        assert run_at(20).release_created is not None, "source name change not detected"

        # 3. Source terms change
        parish_path.write_text(
            parish_path.read_text(encoding="utf-8").replace(
                'note_de = "Öffentlich."', 'note_de = "Frei zugänglich."'
            ),
            encoding="utf-8",
        )
        assert run_at(30).release_created is not None, "source terms change not detected"

        # 4. Source feeds list change
        parish_path.write_text(
            parish_path.read_text(encoding="utf-8").replace(
                'feeds = ["alles", "kirche"]', 'feeds = ["kirche"]'
            ),
            encoding="utf-8",
        )
        assert run_at(40).release_created is not None, "source feeds list change not detected"

        # 5. Portal site change
        inst_toml = inst / "instance.toml"
        inst_toml.write_text(
            inst_toml.read_text(encoding="utf-8").replace(
                "https://kalender.neubach.example", "https://termine.neubach.example"
            ),
            encoding="utf-8",
        )
        assert run_at(50).release_created is not None, "portal site change not detected"


def test_m5_second_dry_run_into_new_folder_writes_files(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M5: a second --dry-run targeting a different --out folder must populate that folder."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("Trockenlauf", uid="m5-1", day="20270501")
    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)

    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        dir_a = tmp_path / "dry_a"
        dir_b = tmp_path / "dry_b"

        rep1 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=dir_a,
            as_of=t0,
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert not rep1.upload_skipped
        assert (dir_a / "abo/alles.ics").is_file()

        # Second dry-run into a brand-new folder dir_b (same release id, no changes).
        rep2 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=dir_b,
            as_of=t0 + timedelta(minutes=15),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert not rep2.upload_skipped
        assert (dir_b / "abo/alles.ics").is_file()
        assert (dir_b / "api/v1/dates.json").is_file()


def test_l2_sanitize_error_detail_strips_row_data_titles_and_addresses() -> None:
    """L2: PostgreSQL DETAIL row dumps, ICS verification payloads and unknown messages never leak titles."""
    pg_err = psycopg.errors.CheckViolation(
        'new row for relation "event" violates check constraint "ck_title"\n'
        f"DETAIL:  Failing row contains (1, {SECRET_TITLE}, {SECRET_STREET}, {SECRET_PERSON})."
    )
    pg_detail = sanitize_error_detail(pg_err)
    for forbidden in (SECRET_TITLE, SECRET_STREET, SECRET_PERSON):
        assert forbidden not in pg_detail

    ics_err = IcsVerificationError(
        "abo/alles.ics: icalendar published-row mismatch on UID='u-1': "
        f"actual=_RowExpectedEvent(summary={SECRET_TITLE!r}, location={SECRET_STREET!r}) != expected=..."
    )
    ics_detail = sanitize_error_detail(ics_err)
    assert "abo/alles.ics" in ics_detail
    assert SECRET_TITLE not in ics_detail
    assert SECRET_STREET not in ics_detail

    foreign_err = RuntimeError(f"failed on {SECRET_TITLE} at {SECRET_STREET} ({SECRET_PW})")
    foreign_detail = sanitize_error_detail(foreign_err, secrets_to_scrub=(SECRET_PW,))
    for forbidden in (SECRET_TITLE, SECRET_STREET, SECRET_PW):
        assert forbidden not in foreign_detail


def test_l3_first_upload_refused_after_first_live_upload(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L3: --first-upload is accepted only before the first live upload, never on a second upload."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    ics_box = {"body": make_ics_body("Termin 1", uid="l3-1", day="20270501")}
    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)

    with (
        LocalHttpServer(lambda _r: MockResponse(200, ics_box["body"]), certs=certs) as srv,
        LocalFtpsServer(tmp_path / "remote", certs=certs, password=SECRET_PW) as ftps_srv,
    ):
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        ftps_cfg = FtpsSettings(
            host="localhost",
            user=ftps_srv.user,
            password=SECRET_PW,
            port=ftps_srv.port,
            ca_file=certs.ca_pem,
        )

        # Very first upload: --first-upload allowed.
        rep1 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            first_upload=True,
            as_of=t0,
            ftps_settings_loader=lambda: ftps_cfg,
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep1.first_upload_skipped_check is True

        # Second upload (+7h, new event): --first-upload MUST be refused!
        ics_box["body"] = make_ics_body("Termin 2", uid="l3-2", day="20270502")
        with pytest.raises(RoundStepError) as exc_info:
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                first_upload=True,
                as_of=t0 + timedelta(hours=7),
                ftps_settings_loader=lambda: ftps_cfg,
                fetch_verify=srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
        assert exc_info.value.step == "upload"


def test_m7_failed_upload_retry_stale_flip_and_manual_db_edit(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M7: kill round mutants for failed upload retry, stale flip (>48h), and manual event.updated_at."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    srv_mode = {"status": 200}
    body = make_ics_body("Ausgangstermin", uid="m7-1", day="20270501")
    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics" and srv_mode["status"] == 200:
            return MockResponse(200, body)
        return MockResponse(503)

    with (
        LocalHttpServer(route, certs=certs) as srv,
        LocalFtpsServer(tmp_path / "remote", certs=certs, password=SECRET_PW) as ftps_srv,
    ):
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        ftps_cfg = FtpsSettings(
            host="localhost",
            user=ftps_srv.user,
            password=SECRET_PW,
            port=ftps_srv.port,
            ca_file=certs.ca_pem,
        )

        # 1. Round 1 creates Release 1, but upload fails (exit 16).
        with pytest.raises(RoundStepError) as exc_info:
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                first_upload=True,
                as_of=t0,
                ftps_settings_loader=lambda: ftps_cfg,
                uploader_factory=lambda _c: (_ for _ in ()).throw(RuntimeError("ftps down")),
                fetch_verify=srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
        assert exc_info.value.step == "upload"
        assert len(store.releases) == 1

        # Round 2 (+1h, nothing new): MUST retry uploading Release 1 without creating Release 2!
        rep2 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            first_upload=True,
            as_of=t0 + timedelta(hours=1),
            ftps_settings_loader=lambda: ftps_cfg,
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep2.release_skipped is True
        assert rep2.upload_skipped is False
        assert len(store.releases) == 1
        assert (tmp_path / "remote" / "abo/alles.ics").is_file()

        # 2. Stale flip: source fails for >48h -> Round 3 at +49h creates Release 2!
        srv_mode["status"] = 503
        rep3 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "dry1",
            as_of=t0 + timedelta(hours=49),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep3.release_created is not None
        assert len(store.releases) == 2

        # 3. Manual DB edit (event.updated_at > last release): Round 4 at +50h creates Release 3!
        t_edit = t0 + timedelta(hours=50)
        db.execute(
            "UPDATE termine.event SET title = %s, updated_at = %s",
            ("Manuell korrigiert", t_edit),
        )
        rep4 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "dry2",
            as_of=t_edit + timedelta(minutes=5),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep4.release_created is not None
        assert len(store.releases) == 3
        assert any(d.title == "Manuell korrigiert" for d in store.releases[-1].dates)
