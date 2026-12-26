"""Regression tests for review_1 findings H1 and H2 (recovery after failure and 304 handling)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from termine import read as read_mod
from termine import round as round_mod
from termine.round import RoundStepError, format_round_report, run_round
from termine.sources import load_all_calendar_sources
from termine.status import get_sources_status

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import (
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


def _two_events_ics() -> bytes:
    return (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        b"BEGIN:VEVENT\r\nUID:evt-keep\r\nDTSTART;TZID=Europe/Berlin:20270501T180000\r\n"
        b"SUMMARY:Bleibt\r\nLOCATION:Gemeindehaus\r\nEND:VEVENT\r\n"
        b"BEGIN:VEVENT\r\nUID:evt-gone\r\nDTSTART;TZID=Europe/Berlin:20270502T180000\r\n"
        b"SUMMARY:Entfaellt\r\nLOCATION:Gemeindehaus\r\nEND:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )


def _one_event_ics() -> bytes:
    return (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        b"BEGIN:VEVENT\r\nUID:evt-keep\r\nDTSTART;TZID=Europe/Berlin:20270501T180000\r\n"
        b"SUMMARY:Bleibt\r\nLOCATION:Gemeindehaus\r\nEND:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )


def test_h1_round_recovers_fetched_payload_after_load_failure(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H1: a round failing in load must recover fetched payloads on +1h (not_due) and +7h (304)."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("Verlorener Termin", uid="h1-1", day="20270501")
    etag = '"h1-v1"'

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            if req.headers.get("if-none-match") == etag:
                return MockResponse(304, headers={"ETag": etag})
            return MockResponse(200, body, headers={"ETag": etag})
        return MockResponse(404)

    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    orig_load = round_mod.load_reading

    with LocalHttpServer(route, certs=certs) as srv:
        for label, delta_hours in (("not_due", 1), ("not_modified", 7)):
            sub = tmp_path / label
            inst = write_round_instance(
                sub,
                parish_url=f"{srv.base_url}/parish.ics",
                portal_site="https://kalender.neubach.example",
            )
            db = make_termine_db()
            store = FakeReleaseStore("https://kalender.neubach.example")
            fail_once = {"fail": True}

            def flaky_load(
                *args: Any,
                _state: dict[str, bool] = fail_once,
                **kwargs: Any,
            ) -> Any:
                if _state["fail"]:
                    _state["fail"] = False
                    raise RuntimeError("db unavailable")
                return orig_load(*args, **kwargs)

            monkeypatch.setattr(round_mod, "load_reading", flaky_load)
            with pytest.raises(RoundStepError) as exc_info:
                run_round(
                    db,  # type: ignore[arg-type]
                    instance_dir=inst,
                    state_dir=sub / "state",
                    originals_dir=sub / "orig",
                    dry_run=True,
                    dry_run_out=sub / "out",
                    as_of=t0,
                    fetch_verify=srv.client_ssl_context(),
                    release_fn=store.do_release,
                    latest_release_loader=store.load_latest,
                )
            assert exc_info.value.step == "load"
            assert db.execute("SELECT count(*) FROM termine.event").fetchone()[0] == 0

            rep2 = run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=sub / "state",
                originals_dir=sub / "orig",
                dry_run=True,
                dry_run_out=sub / "out",
                as_of=t0 + timedelta(hours=delta_hours),
                fetch_verify=srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
            assert db.execute("SELECT count(*) FROM termine.event").fetchone()[0] == 1, label
            assert rep2.release_created is not None, label


def test_h1_unreadable_file_is_reread_on_304_and_recovers_after_fix(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H1: a file that failed to read is re-read on 304, reported unreadable while broken, and recovers."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("Geretteter Termin", uid="h1-fix", day="20270503")
    etag = '"v-same"'

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            if req.headers.get("if-none-match") == etag:
                return MockResponse(304, headers={"ETag": etag})
            return MockResponse(200, body, headers={"ETag": etag})
        return MockResponse(404)

    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    inst = write_round_instance(
        tmp_path,
        parish_url="https://placeholder.example/parish.ics",
        portal_site="https://kalender.neubach.example",
    )

    orig_sandbox = read_mod.run_reader_in_sandbox
    broken = {"reader_broken": True}

    def toggle_sandbox(*args: Any, **kwargs: Any) -> Any:
        if broken["reader_broken"]:
            from event_feeds import EventFeedsError

            raise EventFeedsError("parser bug")
        return orig_sandbox(*args, **kwargs)

    monkeypatch.setattr(read_mod, "run_reader_in_sandbox", toggle_sandbox)

    with LocalHttpServer(route, certs=certs) as srv:
        parish_toml = inst / "calendar" / "sources" / "parish.toml"
        parish_toml.write_text(
            parish_toml.read_text(encoding="utf-8").replace(
                "https://placeholder.example/parish.ics", f"{srv.base_url}/parish.ics"
            ),
            encoding="utf-8",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")

        # Round 1: 200 -> reader bug -> unreadable(held)
        rep1 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=t0,
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert "source parish: state=unreadable(held)" in format_round_report(rep1)

        # Round 2 (+7h, 304, reader still broken): must still report unreadable(held), not not_modified.
        rep2 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=t0 + timedelta(hours=7),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert "source parish: state=unreadable(held)" in format_round_report(rep2)

        # Round 3 (+14h, 304, reader fixed): must re-read cached payload and store the event.
        broken["reader_broken"] = False
        rep3 = run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=t0 + timedelta(hours=14),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        assert db.execute("SELECT count(*) FROM termine.event").fetchone()[0] == 1
        assert rep3.release_created is not None


def test_h2_304_keeps_source_fresh_and_withdraws_deleted_date(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H2: 304 counts as a good reading (not stale after 60h) and completes 6h withdrawal."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    state_box = {"body": _two_events_ics(), "etag": '"v1"'}

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            if req.headers.get("if-none-match") == state_box["etag"]:
                return MockResponse(304, headers={"ETag": state_box["etag"]})
            return MockResponse(200, state_box["body"], headers={"ETag": state_box["etag"]})
        return MockResponse(404)

    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)

    with LocalHttpServer(route, certs=certs) as srv:
        # Part A: 60 hours of 304s -> source stays fresh (stale=False), no spurious release.
        sub_a = tmp_path / "fresh"
        inst_a = write_round_instance(
            sub_a,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db_a = make_termine_db()
        store_a = FakeReleaseStore("https://kalender.neubach.example")
        for step in range(11):  # 0h, 6h, 12h, ..., 60h
            run_round(
                db_a,  # type: ignore[arg-type]
                instance_dir=inst_a,
                state_dir=sub_a / "state",
                originals_dir=sub_a / "orig",
                dry_run=True,
                dry_run_out=sub_a / "out",
                as_of=t0 + timedelta(hours=6 * step),
                fetch_verify=srv.client_ssl_context(),
                release_fn=store_a.do_release,
                latest_release_loader=store_a.load_latest,
            )
        sources_a = load_all_calendar_sources(inst_a)
        parish_st = next(
            s
            for s in get_sources_status(db_a, sources_a, as_of=t0 + timedelta(hours=60))
            if s.source_id == "parish"
        )
        assert parish_st.stale is False
        assert parish_st.last_good_at == t0 + timedelta(hours=60)
        assert len(store_a.releases) == 1

        # Part B: delete evt-gone at +6h (200), then 304 at +12h -> must withdraw evt-gone!
        sub_b = tmp_path / "withdraw"
        inst_b = write_round_instance(
            sub_b,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db_b = make_termine_db()
        store_b = FakeReleaseStore("https://kalender.neubach.example")
        run_round(
            db_b,  # type: ignore[arg-type]
            instance_dir=inst_b,
            state_dir=sub_b / "state",
            originals_dir=sub_b / "orig",
            dry_run=True,
            dry_run_out=sub_b / "out",
            as_of=t0,
            fetch_verify=srv.client_ssl_context(),
            release_fn=store_b.do_release,
            latest_release_loader=store_b.load_latest,
        )
        state_box["body"] = _one_event_ics()
        state_box["etag"] = '"v2"'
        run_round(
            db_b,  # type: ignore[arg-type]
            instance_dir=inst_b,
            state_dir=sub_b / "state",
            originals_dir=sub_b / "orig",
            dry_run=True,
            dry_run_out=sub_b / "out",
            as_of=t0 + timedelta(hours=6),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store_b.do_release,
            latest_release_loader=store_b.load_latest,
        )
        # +12h: publisher returns 304 -> second reading >= 6h later must withdraw evt-gone.
        rep_withdraw = run_round(
            db_b,  # type: ignore[arg-type]
            instance_dir=inst_b,
            state_dir=sub_b / "state",
            originals_dir=sub_b / "orig",
            dry_run=True,
            dry_run_out=sub_b / "out",
            as_of=t0 + timedelta(hours=12),
            fetch_verify=srv.client_ssl_context(),
            release_fn=store_b.do_release,
            latest_release_loader=store_b.load_latest,
        )
        statuses = dict(
            db_b.execute(
                "SELECT e.title, o.status FROM termine.event e "
                "JOIN termine.occurrence o ON o.event_id = e.id"
            ).fetchall()
        )
        assert statuses["Entfaellt"] == "withdrawn"
        assert rep_withdraw.release_created is not None
