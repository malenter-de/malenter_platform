"""Small rests of a calendar round: unasked 304, lost good file, exit codes, what an error prints."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

import termine.round as round_module
from termine import cli
from termine._round_helpers import sanitize_error_detail
from termine.config import FetchSettings
from termine.fetch import fetch_sources
from termine.ics_verify import IcsVerificationError, parse_with_wire_parser
from termine.round import RoundStepError, run_round

from .._http_test_server import LocalHttpServer, MockResponse, create_test_certs
from .._round_fixtures import (
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
AGENT = "Mozilla/5.0 (compatible; source-watcher/1.0)"


def test_304_nobody_asked_for_is_unreachable_and_never_serves_the_old_address(
    tmp_path: Path, termine_helpers: Any
) -> None:
    certs = create_test_certs(tmp_path / "certs")
    old = make_ics_body("Alt", uid="old")
    with LocalHttpServer(
        lambda r: MockResponse(200, old) if r.path == "/old.ics" else MockResponse(304),
        certs=certs,
    ) as srv:
        src = replace(
            termine_helpers.make_source("club", fmt="ical"), address=f"{srv.base_url}/old.ics"
        )
        moved = replace(src, address=f"{srv.base_url}/new.ics")
        settings = FetchSettings(user_agent=AGENT, delay_seconds=0.0)
        outcomes = []
        for n, source in enumerate((src, moved)):
            outcomes.append(
                fetch_sources(
                    {"club": source},
                    settings=settings,
                    out_dir=tmp_path / f"o{n}",
                    state_path=tmp_path / "state.json",
                    as_of=T0 + timedelta(days=2 * n),
                    verify=srv.client_ssl_context(),
                ).outcomes[0]
            )
    assert outcomes[0].state == "ok"
    assert outcomes[1].state == "unreachable"
    assert not (tmp_path / "o1" / "club.ics").exists()


@pytest.mark.parametrize("second_status", [403, 500])
def test_good_file_that_was_never_loaded_survives_a_failed_second_request(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    second_status: int,
) -> None:
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    answer = {"now": MockResponse(200, make_ics_body("Treffen"))}
    site = "https://kalender.neubach.example"
    with LocalHttpServer(lambda _r: answer["now"], certs=certs) as srv:
        inst = write_round_instance(
            tmp_path, parish_url=f"{srv.base_url}/parish.ics", portal_site=site
        )
        conn = make_termine_db()
        store = FakeReleaseStore(site)

        def one_round(hours: int) -> None:
            run_round(
                conn,
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "originals",
                as_of=T0 + timedelta(hours=hours),
                fetch_verify=srv.client_ssl_context(),
                release_fn=store.do_release,
                latest_release_loader=store.load_latest,
                dry_run=True,
                dry_run_out=tmp_path / "out",
            )

        def broken_load(*_a: object, **_k: object) -> None:
            raise RuntimeError("database gone")

        with monkeypatch.context() as patch:
            patch.setattr(round_module, "load_reading", broken_load)
            with pytest.raises(RoundStepError):
                one_round(0)
        answer["now"] = MockResponse(second_status, b"no")
        one_round(7)
        assert conn.execute("SELECT count(*) FROM termine.event").fetchone()[0] == 1


def test_wrong_option_does_not_look_like_a_running_round() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["round", "--dry-rum"])
    assert exc.value.code == 2
    assert cli.EXIT_LOCK not in (0, 1, 2)


@pytest.mark.parametrize("line", ["Dr. Erika Mustermann liest", "SUMMARY;Erika Mustermann:x"])
def test_verifier_message_never_quotes_a_calendar_line(line: str) -> None:
    broken = f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n{line}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    with pytest.raises(ValueError, match="Malformed") as exc:
        parse_with_wire_parser(broken.encode())
    assert "Mustermann" not in sanitize_error_detail(IcsVerificationError(str(exc.value)))


@pytest.mark.parametrize(
    ("error", "unreachable"),
    [
        (psycopg.errors.QueryCanceled("canceling statement due to statement timeout"), False),
        (psycopg.OperationalError("connection to 192.0.2.7 failed: refused"), True),
    ],
)
def test_only_a_failed_connection_is_called_unreachable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: psycopg.OperationalError,
    unreachable: bool,
) -> None:
    inst = write_round_instance(
        tmp_path,
        parish_url="https://parish.neubach.example/cal.ics",
        portal_site="https://kalender.neubach.example",
    )

    def fail(*_a: object, **_k: object) -> None:
        raise error

    monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://u:p@127.0.0.1/t")
    monkeypatch.setattr(cli.psycopg, "connect", fail)
    assert cli.main(["status", "--instance", str(inst)]) == 1
    err = capsys.readouterr().err
    assert ("unreachable" in err) is unreachable
    assert "192.0.2.7" not in err
    assert ("statement timeout" in err) is not unreachable
