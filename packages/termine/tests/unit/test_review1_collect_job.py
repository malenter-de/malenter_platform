"""Regression tests for review_1 findings on collect_job (M2, L1, L3)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from termine import cli
from termine.collect_job import DEFAULT_RELEASE_TAG, run_read_job, run_store_job
from termine.fetch_state import load_fetch_state

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import enable_worker_without_bwrap_if_needed
from .test_collect_job import MARKER, _make_marker_ics, _write_collect_instance, _write_fake_gh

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
            scheduled=True,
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
            scheduled=True,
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


def test_l1_state_survives_failed_read_step(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L1: when servers refuse (429) and termine read exits non-zero, fetch-state pause is still stored."""
    certs = create_test_certs(tmp_path / "certs")
    release_dir = tmp_path / "releases"
    gh_bin, _ = _write_fake_gh(tmp_path / "bin", release_dir)

    with LocalHttpServer(lambda _req: MockResponse(429, b"rate limited"), certs=certs) as srv:
        inst = _write_collect_instance(
            tmp_path,
            council_a_url=f"https://localhost:{srv.port}/a.ics",
            council_b_url=f"https://127.0.0.1:{srv.port}/b.ics",
            parish_url="https://parish.neubach.example/p.ics",
        )
        fetch_runner, _ = _make_cli_runners(monkeypatch, verify=srv.client_ssl_context())

        def broken_read(_args: list[str]) -> int:
            return 1

        t1 = datetime(2026, 12, 28, 7, 23, tzinfo=UTC)
        handover = tmp_path / "handover"
        read_res = run_read_job(
            instance_dir=inst,
            work_dir=tmp_path / "work",
            handover_dir=handover,
            gh_bin=str(gh_bin),
            as_of=t1,
            fetch_runner=fetch_runner,
            read_runner=broken_read,
        )
        assert (handover / "fetch-state.json").is_file()
        assert not any(p.name.endswith(".ics") for p in handover.rglob("*") if p.is_file())
        assert {r.source_id: r.state for r in read_res.rows} == {
            "council_a": "refused",
            "council_b": "refused",
        }

        store_res = run_store_job(
            instance_dir=inst,
            handover_dir=handover,
            gh_bin=str(gh_bin),
            summary_path=tmp_path / "summary.md",
        )
        assert store_res.ok is False
        assert store_res.uploaded_assets == ("fetch-state.json",)
        stored = load_fetch_state(release_dir / DEFAULT_RELEASE_TAG / "assets" / "fetch-state.json")
        assert stored.hosts["localhost"].pause_seconds == 3600
        assert stored.hosts["127.0.0.1"].pause_seconds == 3600


def test_l1_state_and_good_sibling_survive_one_rejected_reading(tmp_path: Path) -> None:
    """L1: one rejected reading in store still uploads fetch-state.json and valid sibling, then ends red."""
    inst = _write_collect_instance(
        tmp_path,
        council_a_url="https://a.neubach.example/a.ics",
        council_b_url="https://b.neubach.example/b.ics",
        parish_url="https://parish.neubach.example/p.ics",
    )
    release_dir = tmp_path / "releases"
    gh_bin, _ = _write_fake_gh(tmp_path / "bin", release_dir)

    t = "2026-12-28T07:23:00+00:00"
    h = tmp_path / "handover"
    (h / "readings").mkdir(parents=True)
    (h / "fetch-state.json").write_text(
        json.dumps(
            {
                "version": 1,
                "sources": {},
                "hosts": {
                    "b.neubach.example": {
                        "pause_seconds": 3600,
                        "backoff_until": "2026-12-28T08:23:00+00:00",
                        "consecutive_refusals": 1,
                        "last_refusal_at": t,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    (h / "report.json").write_text(
        json.dumps(
            {
                "version": 1,
                "run_at": t,
                "sources": [
                    {"source_id": "council_a", "state": "ok", "count": 0, "time": t},
                    {"source_id": "council_b", "state": "ok", "count": 0, "time": t},
                ],
            }
        ),
        encoding="utf-8",
    )
    (h / "readings" / "council_a.json").write_text(
        json.dumps(
            {
                "fetched_at": t,
                "address": "https://a.neubach.example/a.ics",
                "sha256": "a" * 64,
                "state": "ok",
                "complete": True,
                "records": [],
                "notes": [],
            }
        ),
        encoding="utf-8",
    )
    (h / "readings" / "council_b.json").write_text("{damaged json", encoding="utf-8")

    summary = tmp_path / "summary.md"
    res = run_store_job(
        instance_dir=inst,
        handover_dir=h,
        gh_bin=str(gh_bin),
        summary_path=summary,
    )
    assert res.ok is False
    assert "fetch-state.json" in res.uploaded_assets
    assert "council_a.json" in res.uploaded_assets
    assert "council_b.json" not in res.uploaded_assets
    stored = load_fetch_state(release_dir / DEFAULT_RELEASE_TAG / "assets" / "fetch-state.json")
    assert stored.hosts["b.neubach.example"].pause_seconds == 3600
    assert (release_dir / DEFAULT_RELEASE_TAG / "assets" / "council_a.json").is_file()
    assert not (release_dir / DEFAULT_RELEASE_TAG / "assets" / "council_b.json").exists()
    assert "`council_b` | `unreadable`" in summary.read_text("utf-8")


def test_l3_real_read_cli_prints_no_marker_on_good_and_broken_calendar(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """L3: real termine read CLI emits no marker word on either a valid or a broken ICS."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    inst = _write_collect_instance(
        tmp_path,
        council_a_url="https://a.neubach.example/a.ics",
        council_b_url="https://b.neubach.example/b.ics",
        parish_url="https://parish.neubach.example/p.ics",
    )
    fetched = tmp_path / "fetched"
    readings = tmp_path / "readings"
    fetched.mkdir()

    good_ics = _make_marker_ics("ALLRIS-1", "Gemeinderat")
    broken_ics = f"BEGIN:VCALENDAR\r\nPRODID:-//{MARKER}//Broken\r\nBEGIN:VEVENT\r\nDESCRIPTION:{MARKER}\r\n".encode()
    (fetched / "council_a.ics").write_bytes(good_ics)
    (fetched / "council_b.ics").write_bytes(broken_ics)

    import hashlib

    for sid, url, raw in (
        ("council_a", "https://a.neubach.example/a.ics", good_ics),
        ("council_b", "https://b.neubach.example/b.ics", broken_ics),
    ):
        (fetched / f"{sid}.fetch.json").write_text(
            json.dumps(
                {
                    "source_id": sid,
                    "fetched_at": "2026-12-28T07:23:00+00:00",
                    "address": url,
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "state": "ok",
                    "http_status": 200,
                    "etag": None,
                    "last_modified": None,
                    "file": f"{sid}.ics",
                }
            ),
            encoding="utf-8",
        )

    rc = cli.main(
        ["read", "--instance", str(inst), "--fetched", str(fetched), "--out", str(readings)]
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert "read council_a: state=ok" in captured.out
    assert "read council_b: state=" in captured.out
    assert MARKER not in captured.out
    assert MARKER not in captured.err
    for out_file in readings.glob("*.json"):
        assert MARKER not in out_file.read_text("utf-8")
