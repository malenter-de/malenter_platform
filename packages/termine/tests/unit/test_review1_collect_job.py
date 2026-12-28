"""Regression tests for review_1 findings on collect_job (M2, L1, L3)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from termine import cli
from termine.collect_job import run_read_job, run_store_job

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import enable_worker_without_bwrap_if_needed
from .test_collect_job import _make_marker_ics, _write_collect_instance, _write_fake_gh

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


def _make_cli_runners(monkeypatch: pytest.MonkeyPatch, *, verify: Any) -> tuple[Any, Any]:
    """Run real ``termine.cli.main`` for fetch and read, overriding only TLS verify for local HTTPS."""
    orig_fetch = cli.fetch_sources

    def patched_fetch(*args: Any, **kwargs: Any) -> Any:
        kwargs["verify"] = verify
        return orig_fetch(*args, **kwargs)

    monkeypatch.setattr(cli, "fetch_sources", patched_fetch)
    return (cli.main, cli.main)


def test_m2_two_three_hour_runs_with_runner_drift_both_ask_and_manual_run_skips(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M2: Run 1 delayed 15 min (07:38) -> manual run at 08:38 asks nobody -> Run 2 at 10:23 asks source."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    hits: list[str] = []

    def route(req: RecordedRequest) -> MockResponse:
        hits.append(req.path)
        return MockResponse(200, _make_marker_ics("ALLRIS-1", "Gemeinderat"))

    release_dir = tmp_path / "releases"
    gh_bin, _ = _write_fake_gh(tmp_path / "bin", release_dir)

    with LocalHttpServer(route, certs=certs) as srv:
        inst = _write_collect_instance(
            tmp_path,
            council_a_url=f"https://localhost:{srv.port}/a.ics",
            council_b_url=f"https://127.0.0.1:{srv.port}/b.ics",
            parish_url="https://parish.neubach.example/p.ics",
        )
        fetch_runner, read_runner = _make_cli_runners(monkeypatch, verify=srv.client_ssl_context())

        # Run 1: scheduled 07:23, starts 15 min late at 07:38 -> asks both sources.
        t1 = datetime(2026, 12, 28, 7, 38, tzinfo=UTC)
        run_read_job(
            instance_dir=inst,
            work_dir=tmp_path / "w1",
            handover_dir=tmp_path / "h1",
            gh_bin=str(gh_bin),
            as_of=t1,
            fetch_runner=fetch_runner,
            read_runner=read_runner,
        )
        s1 = run_store_job(instance_dir=inst, handover_dir=tmp_path / "h1", gh_bin=str(gh_bin))
        assert s1.ok is True
        assert hits == ["/a.ics", "/b.ics"]

        # Manual run 1 hour later (08:38): asks nobody!
        hits.clear()
        t_manual = datetime(2026, 12, 28, 8, 38, tzinfo=UTC)
        run_read_job(
            instance_dir=inst,
            work_dir=tmp_path / "w_man",
            handover_dir=tmp_path / "h_man",
            gh_bin=str(gh_bin),
            as_of=t_manual,
            fetch_runner=fetch_runner,
            read_runner=read_runner,
        )
        s_man = run_store_job(
            instance_dir=inst, handover_dir=tmp_path / "h_man", gh_bin=str(gh_bin)
        )
        assert s_man.ok is True
        assert hits == []
        assert {r.source_id: r.state for r in s_man.rows} == {
            "council_a": "not_due",
            "council_b": "not_due",
        }

        # Run 2: next 3h slot on time at 10:23 (2h 45m after delayed Run 1) -> MUST ask both sources!
        hits.clear()
        t2 = datetime(2026, 12, 28, 10, 23, tzinfo=UTC)
        run_read_job(
            instance_dir=inst,
            work_dir=tmp_path / "w2",
            handover_dir=tmp_path / "h2",
            gh_bin=str(gh_bin),
            as_of=t2,
            fetch_runner=fetch_runner,
            read_runner=read_runner,
        )
        s2 = run_store_job(instance_dir=inst, handover_dir=tmp_path / "h2", gh_bin=str(gh_bin))
        assert s2.ok is True
        assert hits == ["/a.ics", "/b.ics"]
        assert {r.source_id: r.state for r in s2.rows} == {
            "council_a": "ok",
            "council_b": "ok",
        }
