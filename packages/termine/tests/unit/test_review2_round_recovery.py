"""Regression tests for review_2 findings H1, M1, M4, L1, L2 and L3 round mutants."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from event_feeds import reading_to_json
from termine import cli
from termine import round as round_mod
from termine.config import FtpsSettings
from termine.round import RoundStepError, format_round_report, run_round

from .._ftps_test_server import LocalFtpsServer
from .._http_test_server import LocalHttpServer, MockResponse, create_test_certs
from .._round_fixtures import (
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
ICS = make_ics_body("Treffen")


class _RoundEnv:
    def __init__(
        self,
        tmp_path: Path,
        make_db: Any,
        monkeypatch: pytest.MonkeyPatch,
        srv: LocalHttpServer,
    ) -> None:
        enable_worker_without_bwrap_if_needed(monkeypatch)
        self.tmp = tmp_path
        self.srv = srv
        self.inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        self.db = make_db()
        self.store = FakeReleaseStore("https://kalender.neubach.example")

    def run(self, hours: float = 0, **kw: Any) -> Any:
        base: dict[str, Any] = {
            "instance_dir": self.inst,
            "state_dir": self.tmp / "state",
            "originals_dir": self.tmp / "orig",
            "as_of": T0 + timedelta(hours=hours),
            "fetch_verify": self.srv.client_ssl_context(),
            "release_fn": self.store.do_release,
            "latest_release_loader": self.store.load_latest,
        }
        base.update(kw)
        return run_round(self.db, **base)


def _ftps_cfg(ftps: LocalFtpsServer, ca_pem: Path, password: str | None = None) -> FtpsSettings:
    return FtpsSettings(
        host="localhost",
        user=ftps.user,
        password=password if password is not None else ftps.password,
        port=ftps.port,
        ca_file=ca_pem,
    )


@pytest.mark.parametrize("failure_mode", ["wrong_password", "LOGIN", "STOR_MID"])
def test_h1_first_upload_can_be_retried_after_failed_attempt(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    failure_mode: str,
) -> None:
    """H1: --first-upload may be repeated until one live upload completes."""
    certs = create_test_certs(tmp_path / "certs")
    with (
        LocalHttpServer(lambda _r: MockResponse(200, ICS), certs=certs) as srv,
        LocalFtpsServer(tmp_path / "remote", certs=certs) as ftps,
    ):
        env = _RoundEnv(tmp_path, make_termine_db, monkeypatch, srv)
        if failure_mode != "wrong_password":
            ftps.set_break_once(failure_mode)
        bad_pw = "typo-password" if failure_mode == "wrong_password" else None
        with pytest.raises(RoundStepError) as exc_info:
            env.run(
                first_upload=True,
                ftps_settings_loader=lambda: _ftps_cfg(ftps, certs.ca_pem, bad_pw),
            )
        assert exc_info.value.step == "upload"
        assert not (tmp_path / "remote" / "abo" / "alles.ics").exists()

        rep = env.run(
            1,
            first_upload=True,
            ftps_settings_loader=lambda: _ftps_cfg(ftps, certs.ca_pem),
        )
        assert rep.first_upload_skipped_check is True
        assert rep.upload_report is not None
        assert (tmp_path / "remote" / "abo" / "alles.ics").is_file()


def test_h1_first_upload_allowed_after_dry_runs_with_prior_releases(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H1: releases created only by --dry-run must not block the very first --first-upload."""
    certs = create_test_certs(tmp_path / "certs")
    body_box = {"b": make_ics_body("Eins", uid="g-1")}
    with (
        LocalHttpServer(lambda _r: MockResponse(200, body_box["b"]), certs=certs) as srv,
        LocalFtpsServer(tmp_path / "remote", certs=certs) as ftps,
    ):
        env = _RoundEnv(tmp_path, make_termine_db, monkeypatch, srv)
        monkeypatch.setattr(
            round_mod,
            "try_load_latest_release",
            lambda c, *, ars: env.store.load_latest(c, ars),
        )

        def prior(_c: Any, *, ars: str, current_release_id: int) -> frozenset[str]:
            del ars
            return frozenset(
                p
                for r in env.store.releases
                if r.release.release_id != current_release_id
                for f in r.feeds
                for p in (f"abo/{f.slug}.ics", f"abo/{f.slug}.xml")
            )

        monkeypatch.setattr(round_mod, "load_previously_published_paths", prior)
        dry = {"dry_run": True, "dry_run_out": tmp_path / "out", "latest_release_loader": None}
        env.run(0, **dry)
        body_box["b"] = make_ics_body("Zwei", uid="g-2")
        env.run(7, **dry)
        assert len(env.store.releases) == 2
        assert ftps.connection_count == 0

        rep = env.run(
            8,
            first_upload=True,
            latest_release_loader=None,
            ftps_settings_loader=lambda: _ftps_cfg(ftps, certs.ca_pem),
        )
        assert rep.first_upload_skipped_check is True
        assert (tmp_path / "remote" / "abo" / "alles.ics").is_file()


@pytest.mark.parametrize("change_kind", ["removed", "left_out"])
def test_m1_pending_record_of_removed_or_left_out_source_is_dropped_and_reported(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    change_kind: str,
) -> None:
    """M1: pending records of removed or newly left-out sources are dropped and reported in one line."""
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(lambda _r: MockResponse(200, ICS), certs=certs) as srv:
        env = _RoundEnv(tmp_path, make_termine_db, monkeypatch, srv)
        kw = {"dry_run": True, "dry_run_out": tmp_path / "out"}
        orig = round_mod.load_reading
        monkeypatch.setattr(
            round_mod, "load_reading", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db"))
        )
        with pytest.raises(RoundStepError) as exc_info:
            env.run(**kw)
        assert exc_info.value.step == "load"
        monkeypatch.setattr(round_mod, "load_reading", orig)

        parish_toml = env.inst / "calendar" / "sources" / "parish.toml"
        if change_kind == "removed":
            parish_toml.unlink()
        else:
            parish_toml.write_text(
                parish_toml.read_text(encoding="utf-8")
                + "\n[original]\npublic = true\nchecked_by_hand_on = 2026-12-25\n",
                encoding="utf-8",
            )

        rep1 = env.run(1, **kw)
        text1 = format_round_report(rep1)
        dropped_lines = [line for line in text1.splitlines() if "dropped" in line.lower()]
        assert len(dropped_lines) == 1
        assert "parish" in dropped_lines[0]
        assert str(tmp_path) not in dropped_lines[0]
        # Later rounds keep working cleanly with the pending record gone.
        for hours in (24, 48):
            env.run(hours, **kw)


def test_m4_partial_load_failure_keeps_release_pending_for_readings(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M4: if load commits one --readings update then fails on a later source, release stays pending."""
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(lambda _r: MockResponse(200, ICS), certs=certs) as srv:
        env = _RoundEnv(tmp_path, make_termine_db, monkeypatch, srv)
        ext = tmp_path / "ext"
        ext.mkdir()

        def write_council(title: str, ts: datetime) -> None:
            reading = termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "A-1",
                        title,
                        termine_helpers.berlin_dt(2027, 5, 10, 18, 0),
                    )
                ],
                fetched_at=ts,
                address="https://council.neubach.example/cal.ics",
                sha256=hashlib.sha256(title.encode()).hexdigest(),
            )
            (ext / "council.json").write_text(reading_to_json(reading), encoding="utf-8")

        kw = {"dry_run": True, "dry_run_out": tmp_path / "out", "readings_dir": ext}
        write_council("Alt", T0 - timedelta(hours=1))
        env.run(0, **kw)

        write_council("Neu", T0 - timedelta(minutes=30))
        orig = round_mod.load_reading

        def flaky(conn: Any, reading: Any, *, source: Any, **k: Any) -> Any:
            if source.id == "parish":
                raise RuntimeError("db went away")
            return orig(conn, reading, source=source, **k)

        monkeypatch.setattr(round_mod, "load_reading", flaky)
        with pytest.raises(RoundStepError) as exc_info:
            env.run(7, **kw)
        assert exc_info.value.step == "load"
        monkeypatch.setattr(round_mod, "load_reading", orig)

        rep_recover = env.run(8, **kw)
        assert rep_recover.release_created is not None
        assert (
            env.db.execute("SELECT count(*) FROM termine.event WHERE title='Neu'").fetchone()[0]
            == 1
        )
        assert any(d.title == "Neu" for d in env.store.releases[-1].dates)

        # Clean subsequent round with no changes must still make no spurious release.
        count_before = len(env.store.releases)
        rep_clean = env.run(15, **kw)
        assert rep_clean.release_skipped is True
        assert len(env.store.releases) == count_before


def test_l1_round_out_without_dry_run_is_rejected_before_opening_db_or_lock(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """L1: round --out without --dry-run is an argument error before DB or lock is touched."""
    inst = write_round_instance(
        tmp_path,
        parish_url="https://127.0.0.1:9/parish.ics",
        portal_site="https://kalender.neubach.example",
    )
    called_db = False

    def fail_db() -> str:
        nonlocal called_db
        called_db = True
        raise AssertionError("database_url must not be called")

    monkeypatch.setattr(cli.config, "database_url", fail_db)
    rc = cli.main(
        [
            "round",
            "--instance",
            str(inst),
            "--state-dir",
            str(tmp_path / "state"),
            "--out",
            str(tmp_path / "out"),
        ]
    )
    assert rc == 1
    assert not called_db
    assert not (tmp_path / "state" / "round.lock").exists()
    assert "--dry-run" in capsys.readouterr().err

    db = make_termine_db()
    with pytest.raises(ValueError, match="dry_run"):
        run_round(
            db,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state2",
            originals_dir=tmp_path / "orig",
            dry_run=False,
            dry_run_out=tmp_path / "out",
        )
    assert not (tmp_path / "state2" / "round.lock").exists()


def test_l2_unreachable_database_error_hides_server_address(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """L2: an unreachable database reports an error without printing the server's address or port."""
    inst = write_round_instance(
        tmp_path,
        parish_url="https://127.0.0.1:9/parish.ics",
        portal_site="https://kalender.neubach.example",
    )
    monkeypatch.setattr(
        cli.config,
        "database_url",
        lambda: "postgresql://u:secret-db-pw@198.51.100.77:54321/malenter",
    )

    def fail_connect(_conninfo: str) -> Any:
        raise psycopg.OperationalError(
            'connection failed: connection to server at "198.51.100.77", port 54321 failed: '
            "Connection refused"
        )

    monkeypatch.setattr(cli.psycopg, "connect", fail_connect)
    rc = cli.main(
        [
            "round",
            "--instance",
            str(inst),
            "--state-dir",
            str(tmp_path / "state"),
            "--originals-dir",
            str(tmp_path / "orig"),
            "--dry-run",
        ]
    )
    err = capsys.readouterr().err
    assert rc == 1
    assert "error:" in err
    for forbidden in ("198.51.100.77", "54321", "secret-db-pw"):
        assert forbidden not in err


def test_l3_live_upload_without_upload_state_deletes_prior_release_paths(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L3: kills round.effective_prior off — deletes obsolete prior-release files without state file."""
    certs = create_test_certs(tmp_path / "certs")
    remote_root = tmp_path / "remote"
    retired = remote_root / "abo" / "retired.ics"
    retired.parent.mkdir(parents=True)
    retired.write_bytes(b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")

    with (
        LocalHttpServer(lambda _r: MockResponse(200, ICS), certs=certs) as srv,
        LocalFtpsServer(remote_root, certs=certs) as ftps,
    ):
        env = _RoundEnv(tmp_path, make_termine_db, monkeypatch, srv)
        monkeypatch.setattr(
            round_mod,
            "try_load_latest_release",
            lambda c, *, ars: env.store.load_latest(c, ars),
        )
        monkeypatch.setattr(
            round_mod,
            "load_previously_published_paths",
            lambda _c, *, ars, current_release_id: frozenset({"abo/retired.ics"}),
        )
        rep = env.run(
            0,
            first_upload=True,
            latest_release_loader=None,
            ftps_settings_loader=lambda: _ftps_cfg(ftps, certs.ca_pem),
        )
        assert rep.upload_report is not None
        assert "abo/retired.ics" in rep.upload_report.deleted
        assert not retired.exists()


def test_l3_match_mutation_survives_release_failure_via_pending_marker(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L3: kills round.match pending not saved — match mutation persists across failed release."""
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(lambda _r: MockResponse(200, ICS), certs=certs) as srv:
        env = _RoundEnv(tmp_path, make_termine_db, monkeypatch, srv)
        kw = {"dry_run": True, "dry_run_out": tmp_path / "out"}
        env.run(0, **kw)
        assert len(env.store.releases) == 1

        # Add an unused place so match_instance reports places_changed=1 without touching event.updated_at.
        places_toml = env.inst / "calendar" / "places.toml"
        places_toml.write_text(
            places_toml.read_text(encoding="utf-8")
            + '\n[[place]]\nslug = "sportplatz"\nname = "Sportplatz"\narea = "altbach"\n',
            encoding="utf-8",
        )
        with pytest.raises(RoundStepError) as exc_info:
            env.run(
                1,
                **kw,
                release_fn=lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("release boom")),
            )
        assert exc_info.value.step == "release"

        # Next round has 0 load changes, 0 match changes, and event.updated_at <= release 1.
        rep_next = env.run(2, **kw)
        assert rep_next.release_created is not None
        assert len(env.store.releases) == 2
