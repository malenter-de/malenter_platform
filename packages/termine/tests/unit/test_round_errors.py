"""Unit tests for round lock contention and per-step failure exit codes."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.sandbox import SandboxUnavailableError
from termine import cli
from termine.config import FetchSettings, FtpsSettings
from termine.ics_verify import IcsVerificationError
from termine.round import (
    EXIT_LOCK,
    STEP_EXIT_CODES,
    RoundLockError,
    RoundStepError,
    acquire_round_lock,
    run_round,
)

from .._http_test_server import LocalHttpServer, MockResponse, create_test_certs
from .._round_fixtures import (
    SECRET_PW,
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


def test_round_lock_prevents_concurrent_rounds_with_exit_code_2(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Req 7: a lock keeps two rounds apart and returns exit code 2."""
    inst = write_round_instance(
        tmp_path,
        parish_url="https://127.0.0.1:9/parish.ics",
        portal_site="https://kalender.neubach.example",
    )
    state_dir = tmp_path / "state"
    db = make_termine_db()

    with acquire_round_lock(state_dir / "round.lock"):
        with pytest.raises(RoundLockError):
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=state_dir,
                originals_dir=tmp_path / "orig",
                dry_run=True,
            )

        class _Ctx:
            def __enter__(self) -> Any:
                return db

            def __exit__(self, *_: object) -> None:
                return None

        monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://u:p@127.0.0.1/t")
        monkeypatch.setattr(cli.psycopg, "connect", lambda *_a, **_k: _Ctx())
        rc = cli.main(
            [
                "round",
                "--instance",
                str(inst),
                "--state-dir",
                str(state_dir),
                "--originals-dir",
                str(tmp_path / "orig"),
                "--dry-run",
            ]
        )
        assert rc == EXIT_LOCK
        assert "[lock]" in capsys.readouterr().err


@pytest.mark.parametrize(
    "failing_step",
    ["fetch", "read", "load", "match", "release", "publish", "upload"],
)
def test_every_failed_step_stops_immediately_with_its_own_exit_code(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    failing_step: str,
) -> None:
    """Req 7: every step has its own exit code and halts the round so nothing after it runs."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("Testtermin")

    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as src_srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{src_srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        db = make_termine_db()
        fake_store = FakeReleaseStore("https://kalender.neubach.example")
        executed: list[str] = []

        import termine.round as round_mod

        orig_fetch = round_mod.fetch_sources
        orig_read = round_mod.read_fetched_folder
        orig_load = round_mod.load_reading
        orig_match = round_mod.match_instance

        def spy_fetch(*a: Any, **kw: Any) -> Any:
            executed.append("fetch")
            if failing_step == "fetch":
                raise RuntimeError("boom fetch")
            return orig_fetch(*a, **kw)

        def spy_read(*a: Any, **kw: Any) -> Any:
            executed.append("read")
            if failing_step == "read":
                raise SandboxUnavailableError("bwrap missing")
            return orig_read(*a, **kw)

        def spy_load(*a: Any, **kw: Any) -> Any:
            executed.append("load")
            if failing_step == "load":
                raise RuntimeError("boom load")
            return orig_load(*a, **kw)

        def spy_match(*a: Any, **kw: Any) -> Any:
            executed.append("match")
            if failing_step == "match":
                raise RuntimeError("boom match")
            return orig_match(*a, **kw)

        def spy_release(*a: Any, **kw: Any) -> Any:
            executed.append("release")
            if failing_step == "release":
                raise RuntimeError("boom release")
            return fake_store.do_release(*a, **kw)

        def spy_publish(*a: Any, **kw: Any) -> Any:
            executed.append("publish")
            if failing_step == "publish":
                raise IcsVerificationError("ics mismatch")
            return round_mod.build_published_files(*a, **kw)

        def spy_ftps_loader() -> FtpsSettings:
            return FtpsSettings(host="localhost", user="u", password=SECRET_PW, port=1)

        def spy_uploader_factory(_cfg: FtpsSettings) -> Any:
            executed.append("upload")
            if failing_step == "upload":
                raise RuntimeError(f"cannot connect with {SECRET_PW}")
            raise AssertionError("unexpected upload")

        monkeypatch.setattr(round_mod, "fetch_sources", spy_fetch)
        monkeypatch.setattr(round_mod, "read_fetched_folder", spy_read)
        monkeypatch.setattr(round_mod, "load_reading", spy_load)
        monkeypatch.setattr(round_mod, "match_instance", spy_match)

        with pytest.raises(RoundStepError) as exc_info:
            run_round(
                db,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                as_of=datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
                fetch_verify=src_srv.client_ssl_context(),
                fetch_settings_override=FetchSettings(
                    user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
                ),
                ftps_settings_loader=spy_ftps_loader,
                uploader_factory=spy_uploader_factory,
                release_fn=spy_release,
                latest_release_loader=fake_store.load_latest,
                publish_builder=spy_publish,
            )

        assert exc_info.value.step == failing_step
        assert exc_info.value.exit_code == STEP_EXIT_CODES[failing_step]
        steps_order = ["fetch", "read", "load", "match", "release", "publish", "upload"]
        expected_ran = steps_order[: steps_order.index(failing_step) + 1]
        assert executed == expected_ran
        assert SECRET_PW not in str(exc_info.value)


def test_round_cli_stops_naming_termine_instance_when_env_is_empty(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When deploy/compose.yml passes TERMINE_INSTANCE empty, `termine round` stops naming TERMINE_INSTANCE."""
    from termine.cli import main

    monkeypatch.setenv("TERMINE_INSTANCE", "")
    rc = main(["round", "--dry-run"])
    err = capsys.readouterr().err
    assert rc != 0
    assert "TERMINE_INSTANCE" in err
