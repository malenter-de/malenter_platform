"""Regression tests for review_3 findings M3, L1 and L4 round mutants."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from malenter.config import ConfigError
from termine import cli
from termine._round_helpers import sanitize_error_detail
from termine.config import FtpsSettings, load_ftps_settings, load_round_env_settings
from termine.round import RoundStepError, run_round
from termine.upload import LocalFolderUploader

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import (
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)


def test_m3_state_and_originals_dirs_have_no_workspace_default_and_are_required(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """M3: state and originals folders must not default into wipeable _workspace/."""
    env_cfg = load_round_env_settings({})
    assert env_cfg.state_dir is None
    assert env_cfg.originals_dir is None

    inst = write_round_instance(
        tmp_path,
        parish_url="https://127.0.0.1:9/parish.ics",
        portal_site="https://kalender.neubach.example",
    )
    monkeypatch.delenv("TERMINE_STATE_DIR", raising=False)
    monkeypatch.delenv("TERMINE_ORIGINALS_DIR", raising=False)
    monkeypatch.setattr(
        cli.config,
        "database_url",
        lambda: (_ for _ in ()).throw(AssertionError("DB must not be opened")),
    )

    rc_no_state = cli.main(["round", "--instance", str(inst), "--dry-run"])
    err_no_state = capsys.readouterr().err
    assert rc_no_state == 1
    assert "TERMINE_STATE_DIR" in err_no_state

    rc_no_orig = cli.main(
        [
            "round",
            "--instance",
            str(inst),
            "--state-dir",
            str(tmp_path / "state"),
            "--dry-run",
        ]
    )
    err_no_orig = capsys.readouterr().err
    assert rc_no_orig == 1
    assert "TERMINE_ORIGINALS_DIR" in err_no_orig


def test_l1_missing_ftps_setting_fails_before_release_and_names_variable(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L1: missing FTPS env var names the variable, fails before release, and bad fetch-state names file."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    assert "TERMINE_FTPS_HOST" in sanitize_error_detail(ConfigError("TERMINE_FTPS_HOST is not set"))

    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(lambda _r: MockResponse(200, make_ics_body("Termin")), certs=certs) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")

        with pytest.raises(ConfigError, match="TERMINE_FTPS_HOST"):
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                dry_run=False,
                as_of=T0,
                ftps_settings_loader=lambda: load_ftps_settings({}),
                fetch_verify=srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
        assert len(store.releases) == 0

        # Damaged fetch-state.json fails Step 1 naming fetch-state.json (not bare ValueError).
        state_dir = tmp_path / "bad_state"
        state_dir.mkdir()
        (state_dir / "fetch-state.json").write_text("{damaged", encoding="utf-8")
        with pytest.raises(RoundStepError) as exc_info:
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=state_dir,
                originals_dir=tmp_path / "orig2",
                dry_run=True,
                dry_run_out=tmp_path / "out",
                as_of=T0,
                fetch_verify=srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )
        assert exc_info.value.step == "fetch"
        assert "fetch-state.json" in exc_info.value.detail


class _ClosingUploader(LocalFolderUploader):
    def __init__(self, root: Path, *, fail_put: bool = False) -> None:
        super().__init__(root)
        self.closed = False
        self._fail_put = fail_put

    def put_atomic(self, rel_path: str, data: bytes) -> None:
        if self._fail_put:
            raise RuntimeError("write error")
        super().put_atomic(rel_path, data)

    def close(self) -> None:
        self.closed = True


def test_l4_portal_verified_persists_and_uploader_is_closed(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L4: kills portal_verified persistence and uploader.close() mutants."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    ics_box = {"body": make_ics_body("Eins", uid="l4-1", day="20270501")}
    remote_root = tmp_path / "remote"
    uploaders: list[_ClosingUploader] = []
    fail_mode = {"fail": False}

    def make_up(_cfg: FtpsSettings) -> _ClosingUploader:
        up = _ClosingUploader(remote_root, fail_put=fail_mode["fail"])
        uploaders.append(up)
        return up

    def https_portal_route(_req: RecordedRequest) -> MockResponse:
        return MockResponse(
            200,
            b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n",
            headers={"Content-Type": "text/calendar; charset=utf-8"},
        )

    with (
        LocalHttpServer(lambda _r: MockResponse(200, ics_box["body"]), certs=certs) as src_srv,
        LocalHttpServer(https_portal_route, certs=certs) as portal_https,
        LocalHttpServer(
            lambda req: MockResponse(
                301, headers={"Location": f"{portal_https.base_url}{req.path}"}
            )
        ) as portal_http,
    ):
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{src_srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        dummy_ftps = FtpsSettings(host="localhost", user="u", password="p", port=21)

        def run_live(hours: int) -> Any:
            return run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                as_of=T0 + timedelta(hours=hours),
                ftps_settings_loader=lambda: dummy_ftps,
                uploader_factory=make_up,
                fetch_verify=src_srv.client_ssl_context(),
                probe_verify=portal_https.client_ssl_context(),
                probe_http_base_override=portal_http.base_url,
                probe_portal_site_override=portal_https.base_url,
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
            )

        # Round 1: portal check runs once, uploader is closed.
        run_live(0)
        assert len(portal_http.requests) == 1
        assert uploaders[-1].closed is True

        # Round 2 (+7h, new event): portal_verified was persisted -> 0 new probe requests!
        ics_box["body"] = make_ics_body("Zwei", uid="l4-2", day="20270502")
        run_live(7)
        assert len(portal_http.requests) == 1
        assert uploaders[-1].closed is True

        # Round 3 (+14h, new event, upload fails): uploader is STILL closed!
        ics_box["body"] = make_ics_body("Drei", uid="l4-3", day="20270503")
        fail_mode["fail"] = True
        with pytest.raises(RoundStepError) as exc_info:
            run_live(14)
        assert exc_info.value.step == "upload"
        assert uploaders[-1].closed is True


def test_l4_last_released_config_sha256_triggers_release_on_unused_feed_selector_change(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L4: kills last_released_config_sha256 persistence mutant."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    with LocalHttpServer(
        lambda _r: MockResponse(200, make_ics_body("Kirchtermin", uid="cfg-1")), certs=certs
    ) as srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        store = FakeReleaseStore("https://kalender.neubach.example")
        kw: dict[str, Any] = {
            "instance_dir": inst,
            "state_dir": tmp_path / "state",
            "originals_dir": tmp_path / "orig",
            "dry_run": True,
            "dry_run_out": tmp_path / "out",
            "fetch_verify": srv.client_ssl_context(),
            "release_fn": store.do_release,
            "latest_release_loader": store.load_latest,
        }

        rep1 = run_round(db, as_of=T0, **kw)  # type: ignore[arg-type]
        assert rep1.release_created is not None

        # Change rathaus selector (0 rathaus dates exist in DB, so only config_sha256 sees it!).
        feeds_toml = inst / "calendar" / "feeds.toml"
        feeds_toml.write_text(
            feeds_toml.read_text(encoding="utf-8").replace(
                'categories = ["rathaus"]',
                'categories = ["rathaus"]\nareas = ["altbach"]',
            ),
            encoding="utf-8",
        )
        rep2 = run_round(db, as_of=T0 + timedelta(minutes=15), **kw)  # type: ignore[arg-type]
        assert rep2.release_created is not None
        assert len(store.releases) == 2
