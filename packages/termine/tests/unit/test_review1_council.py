"""Regression tests for review_1 findings on te-council."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from termine import round as round_mod
from termine.config import FetchSettings
from termine.round import RoundStepError, format_round_report, run_round

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import (
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
COUNCIL_ADDR = "https://council.neubach.example/cal.ics"


def _raw_reading_json(
    *,
    fetched_at: str = "2026-12-26T10:00:00+00:00",
    title: str = "Sitzung",
    key: str = "ALLRIS-Sitzung-1",
    address: str = COUNCIL_ADDR,
) -> str:
    return json.dumps(
        {
            "fetched_at": fetched_at,
            "address": address,
            "sha256": "a" * 64,
            "state": "ok",
            "complete": True,
            "records": [
                {
                    "key": key,
                    "event_key": key,
                    "title": title,
                    "start": {"at": "2027-05-10T18:00:00+02:00", "zone": "Europe/Berlin"},
                    "end": None,
                    "location_text": "Gemeindehaus",
                    "url": None,
                    "categories_text": [],
                    "rule": None,
                    "dates": [],
                    "exdates": [],
                    "recurrence_id": None,
                    "status": "confirmed",
                    "licence": None,
                }
            ],
            "notes": [],
        },
        ensure_ascii=True,
    )


@pytest.mark.parametrize(
    ("case_name", "payload"),
    [
        ("overflow_min", _raw_reading_json(fetched_at="0001-01-01T00:00:00+05:00")),
        ("overflow_max", _raw_reading_json(fetched_at="9999-12-31T23:59:59-05:00")),
        ("lone_surrogate_title", _raw_reading_json(title="Sitzung \ud800 Eins")),
        ("lone_surrogate_key", _raw_reading_json(key="ALLRIS-\ud800-1")),
        ("nul_byte_title", _raw_reading_json(title="Sitzung \x00 Eins")),
    ],
)
@pytest.mark.parametrize("via", ["readings_dir", "collected"])
def test_h1_codec_passing_damaged_reading_holds_only_its_source(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    case_name: str,
    payload: str,
    via: str,
) -> None:
    """H1: overflow fetched_at, lone surrogates, and NUL bytes hold only council and round exits 0."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    parish_ics = make_ics_body("Kirchtermin", uid="p-1", day="20270501")

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            return MockResponse(200, parish_ics)
        if req.path == "/readings/council.json":
            return MockResponse(200, payload.encode("utf-8"))
        return MockResponse(404)

    with LocalHttpServer(route, certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        ext_dir: Path | None = None
        readings_addr: str | None = None
        if via == "readings_dir":
            ext_dir = tmp_path / "ext"
            ext_dir.mkdir()
            (ext_dir / "council.json").write_text(payload, encoding="utf-8")
        else:
            readings_addr = f"{srv.base_url}/readings/"

        rep = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            readings_dir=ext_dir,
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0,
            fetch_verify=srv.client_ssl_context(),
            fetch_settings_override=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
                delay_seconds=0.0,
                readings_address=readings_addr,
            ),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep.release_created is not None, (case_name, via)
        assert [d.source_id for d in store.releases[-1].dates] == ["parish"], (case_name, via)
        assert any(f.source_id == "council" and f.kind == "damaged" for f in rep.bad_readings)
        text = format_round_report(rep)
        assert "bad reading council: kind=damaged" in text
        assert "source council: state=damaged(held)" in text
        assert "source parish: state=ok" in text


def test_h1_load_data_error_on_collected_source_isolated_and_does_not_block_later_rounds(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H1: a DataError in load_reading for council holds only council and clears pending so later rounds succeed."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    parish_ics = make_ics_body("Kirchtermin", uid="p-1", day="20270501")
    council_json = _raw_reading_json().encode("utf-8")

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            return MockResponse(200, parish_ics)
        if req.path == "/readings/council.json":
            return MockResponse(200, council_json)
        return MockResponse(404)

    orig_load = round_mod.load_reading

    def fail_council_data_error(conn: Any, reading: Any, *, source: Any, **kw: Any) -> Any:
        if source.id == "council":
            raise psycopg.DataError("PostgreSQL text fields cannot contain NUL")
        return orig_load(conn, reading, source=source, **kw)

    monkeypatch.setattr(round_mod, "load_reading", fail_council_data_error)

    with LocalHttpServer(route, certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        cfg = FetchSettings(
            user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
            delay_seconds=0.0,
            readings_address=f"{srv.base_url}/readings/",
        )

        # Round at +0h, +1h (not due), and +4h (due again) must all succeed with parish intact.
        for offset_h in (0, 1, 4):
            rep = run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=T0 + timedelta(hours=offset_h),
                fetch_verify=srv.client_ssl_context(),
                fetch_settings_override=cfg,
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
            if offset_h in (0, 4):
                assert any(
                    f.source_id == "council" and f.kind == "damaged" for f in rep.bad_readings
                )
            else:
                assert rep.bad_readings == ()
        assert len(store.releases) >= 1
        assert [d.source_id for d in store.releases[-1].dates] == ["parish"]

        # A lost DB connection (OperationalError) MUST still fail step 'load' with exit 12.
        def fail_db_down(conn: Any, reading: Any, *, source: Any, **kw: Any) -> Any:
            if source.id == "council":
                raise psycopg.OperationalError("connection lost")
            return orig_load(conn, reading, source=source, **kw)

        monkeypatch.setattr(round_mod, "load_reading", fail_db_down)
        with pytest.raises(RoundStepError) as exc_info:
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=T0 + timedelta(hours=8),
                fetch_verify=srv.client_ssl_context(),
                fetch_settings_override=cfg,
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
        assert exc_info.value.step == "load"
        assert exc_info.value.exit_code == 12


def test_m1_handmade_readings_file_applies_after_failed_fetch(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M1: a valid --readings file made at 09:30 still loads after an unreachable fetch at 10:00."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    parish_mode = {"status": 503}

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            return MockResponse(parish_mode["status"], b"unavailable")
        return MockResponse(404)

    with LocalHttpServer(route, certs=certs) as srv:
        parish_url = f"{srv.base_url}/parish.ics"
        inst = write_round_instance(
            tmp_path,
            parish_url=parish_url,
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")

        # Round 1 at 10:00: parish server fails -> records unreachable run at 10:00.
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
        assert (
            db.execute(
                "SELECT state FROM termine.run WHERE source_id = 'parish' ORDER BY id DESC LIMIT 1"
            ).fetchone()[0]
            == "unreachable"
        )

        # Round 2 at 10:30: operator hands in a good reading made at 09:30 via --readings.
        ext_dir = tmp_path / "ext"
        ext_dir.mkdir()
        (ext_dir / "parish.json").write_text(
            _raw_reading_json(
                fetched_at="2026-12-26T09:30:00+00:00",
                title="Gottesdienst",
                key="parish-1",
                address=parish_url,
            ),
            encoding="utf-8",
        )
        rep2 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            readings_dir=ext_dir,
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0 + timedelta(minutes=30),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep2.release_created is not None
        assert any(d.title == "Gottesdienst" for d in store.releases[-1].dates)
        assert "source parish: state=ok" in format_round_report(rep2)


def test_l2_empty_subfolder_and_stray_note_in_readings_do_not_hold_source(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L2: empty <readings>/<id>/ or non-.json note inside it must not hold a fetched source."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    parish_ics = make_ics_body("Kirchtermin", uid="p-1", day="20270501")

    with LocalHttpServer(lambda _r: MockResponse(200, parish_ics), certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        for case_name, setup_fn in (
            ("empty_dir", lambda d: (d / "parish").mkdir()),
            (
                "stray_note",
                lambda d: ((d / "parish").mkdir(), (d / "parish" / "README.txt").write_text("hi")),
            ),
        ):
            ext = tmp_path / case_name / "ext"
            ext.mkdir(parents=True)
            setup_fn(ext)
            db = make_termine_db()
            store = FakeReleaseStore("https://kalender.neubach.example")
            rep = run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / case_name / "state",
                originals_dir=tmp_path / case_name / "orig",
                readings_dir=ext,
                dry_run=True,
                dry_run_out=tmp_path / case_name / "out",
                as_of=T0,
                fetch_verify=srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
            assert rep.bad_readings == (), case_name
            assert rep.release_created is not None, case_name
            assert [d.source_id for d in store.releases[-1].dates] == ["parish"], case_name


def test_l2_transient_404_keeps_pending_good_collected_reading(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L2: a good collected reading pending from an interrupted round survives a transient 404."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    parish_ics = make_ics_body("Kirchtermin", uid="p-1", day="20270501")
    council_payload = _raw_reading_json(title="Hauptausschuss").encode("utf-8")
    council_status = {"code": 200}

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            return MockResponse(200, parish_ics)
        if req.path == "/readings/council.json":
            if council_status["code"] == 200:
                return MockResponse(200, council_payload)
            return MockResponse(404, b"not found")
        return MockResponse(404)

    with LocalHttpServer(route, certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        cfg = FetchSettings(
            user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
            delay_seconds=0.0,
            readings_address=f"{srv.base_url}/readings/",
        )

        # Round 1: fetches council.json cleanly into pending_collected_readings, then fails in read step.
        orig_read = round_mod.read_fetched_folder
        monkeypatch.setattr(
            round_mod,
            "read_fetched_folder",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("read interrupted")),
        )
        with pytest.raises(RoundStepError) as exc_info:
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=T0,
                fetch_verify=srv.client_ssl_context(),
                fetch_settings_override=cfg,
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
        assert exc_info.value.step == "read"
        monkeypatch.setattr(round_mod, "read_fetched_folder", orig_read)

        # Round 2 (+4h, due again): release asset transiently returns 404 during --clobber.
        # The pending good council.json from Round 1 MUST still load!
        council_status["code"] = 404
        rep2 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0 + timedelta(hours=4),
            fetch_verify=srv.client_ssl_context(),
            fetch_settings_override=cfg,
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep2.release_created is not None
        assert {d.source_id for d in store.releases[-1].dates} == {"parish", "council"}
        assert any(d.title == "Hauptausschuss" for d in store.releases[-1].dates)


def test_l4_release_watermark_prevents_spurious_release_after_future_grace_reading(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L4: a reading +4m ahead of as_of records last_released_max_event_updated_at and skips idle releases."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    parish_ics = make_ics_body("Kirchtermin", uid="p-1", day="20270501")
    ahead_ts = T0 + timedelta(minutes=4)
    council_json = _raw_reading_json(fetched_at=ahead_ts.isoformat(), title="Ausschuss").encode()

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            return MockResponse(200, parish_ics)
        if req.path == "/readings/council.json":
            return MockResponse(200, council_json)
        return MockResponse(404)

    with LocalHttpServer(route, certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        state_dir = tmp_path / "state"
        cfg = FetchSettings(
            user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
            delay_seconds=0.0,
            readings_address=f"{srv.base_url}/readings/",
        )

        # Round 1 (T0): reading fetched_at is T0+4m -> Release 1 records watermark = T0+4m.
        rep1 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=state_dir,
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0,
            fetch_verify=srv.client_ssl_context(),
            fetch_settings_override=cfg,
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep1.release_created is not None
        raw_state = json.loads((state_dir / "round-state.json").read_text("utf-8"))
        assert datetime.fromisoformat(raw_state["last_released_max_event_updated_at"]) == ahead_ts

        # Round 2 (T0+2m) and Round 3 (T0+1h): idle -> MUST skip release and upload.
        for delta in (timedelta(minutes=2), timedelta(hours=1)):
            rep_idle = run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=state_dir,
                originals_dir=tmp_path / "orig",
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=T0 + delta,
                fetch_verify=srv.client_ssl_context(),
                fetch_settings_override=cfg,
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
            assert rep_idle.release_skipped is True
            assert rep_idle.upload_skipped is True
        assert len(store.releases) == 1

        # A manual DB edit newer than the watermark (T0+10m > T0+4m) DOES trigger Release 2.
        db.execute(
            "UPDATE termine.event SET updated_at = %s WHERE title = %s",
            (T0 + timedelta(minutes=10), "Ausschuss"),
        )
        rep_edit = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=state_dir,
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0 + timedelta(hours=1, minutes=5),
            fetch_verify=srv.client_ssl_context(),
            fetch_settings_override=cfg,
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert rep_edit.release_created is not None
        assert len(store.releases) == 2
