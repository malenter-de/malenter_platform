"""Unit tests for collected readings in run_round and per-source bad-file isolation."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from event_feeds import reading_to_json
from termine.config import FetchSettings
from termine.round import format_round_report, run_round

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import (
    SECRET_EMAIL,
    SECRET_PERSON,
    SECRET_STREET,
    SECRET_TITLE,
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
COUNCIL_ADDR = "https://council.neubach.example/cal.ics"


def _make_council_json(
    termine_helpers: Any,
    *,
    title: str = "Bauausschuss Neubach",
    fetched_at: datetime = T0,
    address: str = COUNCIL_ADDR,
) -> bytes:
    reading = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "ALLRIS-Sitzung-77",
                title,
                termine_helpers.berlin_dt(2027, 5, 10, 18, 0),
                location_text="Gemeindehaus",
            )
        ],
        fetched_at=fetched_at,
        address=address,
        sha256=hashlib.sha256(title.encode()).hexdigest(),
    )
    return (reading_to_json(reading) + "\n").encode("utf-8")


def test_bad_files_in_readings_dir_hold_only_their_source_and_round_succeeds(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Req 9: damaged, oversized, foreign, missing or future files in --readings hold one source; round exits 0."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("Kirchtermin", uid="p-1", day="20270501")

    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as srv:
        for case, setup_fn, expected_id, expected_kind in (
            (
                "damaged",
                lambda d: (d / "council.json").write_text("{damaged json", encoding="utf-8"),
                "council",
                "damaged",
            ),
            (
                "oversized",
                lambda d: (d / "council.json").write_bytes(b"x" * 2048),
                "council",
                "oversized",
            ),
            (
                "foreign_addr",
                lambda d: (d / "council.json").write_bytes(
                    _make_council_json(
                        termine_helpers, address="https://other.neubach.example/evil.ics"
                    )
                ),
                "council",
                "foreign",
            ),
            (
                "future",
                lambda d: (d / "council.json").write_bytes(
                    _make_council_json(termine_helpers, fetched_at=T0 + timedelta(minutes=6))
                ),
                "council",
                "future",
            ),
            (
                "missing_symlink",
                lambda d: (d / "council.json").symlink_to(d / "gone.json"),
                "council",
                "missing",
            ),
            (
                "undeclared_slug",
                lambda d: (d / "stranger.json").write_bytes(_make_council_json(termine_helpers)),
                "stranger",
                "foreign",
            ),
            (
                "unsafe_filename",
                lambda d: (d / f"{SECRET_PERSON}.json").write_text("{}", encoding="utf-8"),
                "<invalid-name>",
                "foreign",
            ),
        ):
            case_dir = tmp_path / case
            ext = case_dir / "ext"
            ext.mkdir(parents=True)
            setup_fn(ext)
            inst = write_round_instance(
                case_dir,
                parish_url=f"{srv.base_url}/parish.ics",
                portal_site="https://kalender.neubach.example",
            )
            db = make_termine_db()
            store = FakeReleaseStore("https://kalender.neubach.example")
            rep = run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=case_dir / "state",
                originals_dir=case_dir / "orig",
                readings_dir=ext,
                dry_run=True,
                dry_run_out=case_dir / "out",
                as_of=T0,
                fetch_verify=srv.client_ssl_context(),
                fetch_settings_override=FetchSettings(
                    user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)",
                    delay_seconds=0.0,
                    max_bytes=1024,
                ),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
            assert rep.release_created is not None, case
            assert [d.source_id for d in store.releases[-1].dates] == ["parish"], case
            assert any(
                f.source_id == expected_id and f.kind == expected_kind for f in rep.bad_readings
            ), (case, rep.bad_readings)
            text = format_round_report(rep)
            assert f"bad reading {expected_id}: kind={expected_kind}" in text
            assert "source parish: state=ok" in text and "via=fetched" in text
            assert SECRET_PERSON not in text


def test_collected_cross_host_https_redirect_cadence_freshness_and_report_mode(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Req 7, 8, 10: cross-host HTTPS redirect, every cadence, +5m grace, not_newer, via=collected vs via=fetched."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    parish_ics = make_ics_body(SECRET_TITLE, uid="p-1", day="20270501")
    asset_state = {
        "body": _make_council_json(
            termine_helpers, title="Bauausschuss", fetched_at=T0 + timedelta(minutes=4)
        )
    }
    redirect_uas: list[str] = []
    cdn_uas: list[str] = []

    def cdn_route(req: RecordedRequest) -> MockResponse:
        cdn_uas.append(req.headers.get("user-agent", ""))
        if req.path == "/cdn/council.json":
            return MockResponse(200, asset_state["body"])
        return MockResponse(404)

    with (
        LocalHttpServer(cdn_route, certs=certs) as cdn_srv,
        LocalHttpServer(
            lambda req: (
                redirect_uas.append(req.headers.get("user-agent", ""))
                or (
                    MockResponse(200, parish_ics)
                    if req.path == "/parish.ics"
                    else MockResponse(
                        302,
                        headers={"Location": f"https://127.0.0.1:{cdn_srv.port}/cdn/council.json"},
                    )
                    if req.path == "/releases/download/termine-readings/council.json"
                    else MockResponse(404)
                )
            ),
            certs=certs,
        ) as gh_srv,
    ):
        inst = write_round_instance(
            tmp_path,
            parish_url=f"https://localhost:{gh_srv.port}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        readings_addr = f"https://localhost:{gh_srv.port}/releases/download/termine-readings/"
        (inst / "calendar" / "fetch.toml").write_text(
            'user_agent = "Mozilla/5.0 (compatible; source-watcher/1.0)"\n'
            "delay_seconds = 0.0\n"
            f'readings_address = "{readings_addr}"\n',
            encoding="utf-8",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")

        def run_at(dt: datetime) -> Any:
            return run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=dt,
                fetch_verify=gh_srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )

        # Round 1 (T0): fetched_at = T0 + 4m (within 5m grace) via cross-host HTTPS redirect -> loaded!
        rep1 = run_at(T0)
        assert rep1.release_created is not None
        assert {d.source_id for d in store.releases[-1].dates} == {"parish", "council"}
        assert cdn_uas == ["Mozilla/5.0 (compatible; source-watcher/1.0)"]
        assert all(ua == "Mozilla/5.0 (compatible; source-watcher/1.0)" for ua in redirect_uas)

        text1 = format_round_report(rep1)
        assert "source parish: state=ok" in text1 and "via=fetched" in text1
        assert "source council: state=ok" in text1 and "via=collected" in text1
        assert "left_out=original.public is true" not in text1
        assert "source draft:" in text1 and "left_out=no [release]" in text1
        for secret in (SECRET_TITLE, "Bauausschuss", SECRET_PERSON, SECRET_STREET, SECRET_EMAIL):
            assert secret not in text1

        # Round 2 (T0 + 1h): within 3h cadence -> CDN NOT asked again, no new release!
        cdn_uas.clear()
        rep2 = run_at(T0 + timedelta(hours=1))
        assert cdn_uas == []
        assert rep2.release_skipped is True
        assert "source council: state=not_due" in format_round_report(rep2)

        # Round 3 (T0 + 4h): due, CDN returns the SAME reading (equal fetched_at) -> not_newer, no new run or release!
        runs_before = db.execute(
            "SELECT count(*) FROM termine.run WHERE source_id = 'council'"
        ).fetchone()[0]
        rep3 = run_at(T0 + timedelta(hours=4))
        assert len(cdn_uas) == 1
        assert rep3.release_skipped is True
        runs_after = db.execute(
            "SELECT count(*) FROM termine.run WHERE source_id = 'council'"
        ).fetchone()[0]
        assert runs_after == runs_before
        assert "source council: state=not_newer" in format_round_report(rep3)

        # Round 4 (T0 + 8h): CDN returns an OLDER reading -> still not_newer, changes nothing!
        asset_state["body"] = _make_council_json(
            termine_helpers, title="Alter Stand", fetched_at=T0 - timedelta(hours=1)
        )
        rep4 = run_at(T0 + timedelta(hours=8))
        assert rep4.release_skipped is True
        assert "source council: state=not_newer" in format_round_report(rep4)

        # Round 5 (T0 + 12h): CDN returns a NEWER reading -> loaded and creates Release 2!
        asset_state["body"] = _make_council_json(
            termine_helpers, title="Neuer Ausschuss", fetched_at=T0 + timedelta(hours=11)
        )
        rep5 = run_at(T0 + timedelta(hours=12))
        assert rep5.release_created is not None
        assert any(d.title == "Neuer Ausschuss" for d in store.releases[-1].dates)


@pytest.mark.parametrize(
    ("mode", "expected_state"),
    [
        ("http_downgrade", "unreachable"),
        ("too_many_redirects", "unreachable"),
        ("missing_404", "missing(held)"),
        ("oversized", "oversized(held)"),
        ("damaged_json", "damaged(held)"),
        ("foreign_address", "foreign(held)"),
    ],
)
def test_collected_failure_modes_hold_only_collected_source_and_round_exits_zero(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    expected_state: str,
) -> None:
    """Req 7 & 9: http downgrade, redirect loop, 404, oversized, damaged or foreign collected file holds only council."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    parish_ics = make_ics_body("Kirchtermin", uid="p-1", day="20270501")

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/parish.ics":
            return MockResponse(200, parish_ics)
        if mode == "http_downgrade":
            return MockResponse(302, headers={"Location": "http://127.0.0.1/downgrade.json"})
        if mode == "too_many_redirects":
            return MockResponse(302, headers={"Location": "/readings/council.json"})
        if mode == "missing_404":
            return MockResponse(404, b"not found")
        if mode == "oversized":
            return MockResponse(200, b"x" * 2048)
        if mode == "damaged_json":
            return MockResponse(200, b"{not valid json")
        return MockResponse(
            200,
            _make_council_json(termine_helpers, address="https://foreign.example/other.ics"),
        )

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
            max_bytes=1024,
            max_redirects=2,
            readings_address=f"{srv.base_url}/readings/",
        )
        rep = run_round(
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
        assert rep.release_created is not None
        assert [d.source_id for d in store.releases[-1].dates] == ["parish"]
        text = format_round_report(rep)
        assert f"source council: state={expected_state}" in text
        assert "via=collected" in text
        assert "source parish: state=ok" in text and "via=fetched" in text
        # Confirm replace works cleanly too for omitting readings_address.
        assert replace(cfg, readings_address=None).readings_address is None
