"""Unit tests for the two-job council calendar collection pipeline (termine.collect_job)."""

from __future__ import annotations

import json
import stat
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
from termine import cli, collect_job
from termine.collect_job import (
    DEFAULT_RELEASE_TAG,
    CollectJobError,
    run_read_job,
    run_store_job,
)
from termine.config import load_fetch_settings
from termine.fetch import fetch_sources, write_fetch_report
from termine.fetch_state import load_fetch_state
from termine.read import read_fetched_folder
from termine.sources import load_all_calendar_sources

from .._http_test_server import LocalHttpServer, MockResponse, RecordedRequest, create_test_certs
from .._round_fixtures import enable_worker_without_bwrap_if_needed

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

MARKER = "MARKER_NEVER_LEAVES_RUNNER_991"


def _write_fake_gh(bin_dir: Path, release_dir: Path) -> tuple[Path, Path]:
    """Create a stand-in ``gh`` script storing releases and assets in ``release_dir``."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    log_path = bin_dir / "gh-calls.jsonl"
    gh_path = bin_dir / "gh"
    script = f"""#!{sys.executable}
import json, shutil, sys
from pathlib import Path

RELEASE_DIR = Path({str(release_dir)!r})
LOG_PATH = Path({str(log_path)!r})
args = sys.argv[1:]
with LOG_PATH.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

sub, tag = args[1], args[2]
tag_dir = RELEASE_DIR / tag
meta_path = tag_dir / "_meta.json"
assets_dir = tag_dir / "assets"

if sub == "view":
    if not meta_path.is_file():
        print("release not found", file=sys.stderr)
        sys.exit(1)
    assets = sorted(p.name for p in assets_dir.iterdir() if p.is_file()) if assets_dir.is_dir() else []
    print(json.dumps({{"tagName": tag, "assets": [{{"name": name}} for name in assets]}}))
    sys.exit(0)
if sub == "create":
    tag_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps({{
        "tag": tag, "prerelease": "--prerelease" in args, "latest_false": "--latest=false" in args,
    }}), encoding="utf-8")
    sys.exit(0)
if sub == "upload":
    assets_dir.mkdir(parents=True, exist_ok=True)
    for file_str in [a for a in args[3:] if not a.startswith("-")]:
        shutil.copy2(Path(file_str), assets_dir / Path(file_str).name)
    sys.exit(0)
if sub == "download":
    pat = args[args.index("--pattern") + 1]
    out = Path(args[args.index("--output") + 1])
    src = assets_dir / pat
    if not src.is_file():
        print("asset not found", file=sys.stderr)
        sys.exit(1)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, out)
    sys.exit(0)
sys.exit(2)
"""
    gh_path.write_text(script, encoding="utf-8")
    gh_path.chmod(gh_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return (gh_path, log_path)


def _write_collect_instance(
    tmp_path: Path,
    *,
    council_a_url: str,
    council_b_url: str,
    parish_url: str,
) -> Path:
    inst = tmp_path / "neubach"
    src_dir = inst / "calendar" / "sources"
    src_dir.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "calendar" / "fetch.toml").write_text(
        'user_agent = "Mozilla/5.0 (compatible; source-watcher/1.0)"\n'
        "delay_seconds = 0.0\n"
        "initial_backoff_seconds = 3600\n"
        "max_backoff_seconds = 86400\n",
        encoding="utf-8",
    )
    for sid, url, public, released in (
        ("council_a", council_a_url, True, True),
        ("council_b", council_b_url, True, True),
        ("parish", parish_url, False, True),
    ):
        rel = '[release]\nby = "Tester"\non = 2026-12-25\n' if released else ""
        orig = (
            "[original]\npublic = true\nchecked_by_hand_on = 2026-12-25\n"
            if public
            else "[original]\npublic = false\n"
        )
        (src_dir / f"{sid}.toml").write_text(
            f'id = "{sid}"\nname = "Quelle {sid}"\nhomepage = "https://{sid}.neubach.example/"\n'
            f'format = "ical"\naddress = "{url}"\nlane = "direct"\nevery = "3h"\nrank = 2\n'
            f'feeds = ["alles"]\ndefault_category = "rathaus"\n\n'
            f'[terms]\nlicence = "none stated"\nread_on = 2026-12-25\nnote = "Public."\n'
            f'note_de = "Öffentlich."\nnote_en = "Public."\n\n{rel}{orig}',
            encoding="utf-8",
        )
    return inst


def _make_marker_ics(uid: str, summary: str, day: str = "20270510") -> bytes:
    """Build an ICS placing ``MARKER`` in every field the reading must NOT carry over."""
    return (
        f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//{MARKER}//HeadTest//DE\r\n"
        f"X-WR-CALNAME:{MARKER} Calendar\r\nX-WR-CALDESC:{MARKER} Header Desc\r\n"
        f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART;TZID=Europe/Berlin:{day}T180000\r\n"
        f"SUMMARY:{summary}\r\nLOCATION:Rathaus\r\n"
        f"DESCRIPTION:Internal note {MARKER} details\r\n"
        f"ORGANIZER;CN={MARKER}:mailto:org@neubach.example\r\n"
        f"ATTENDEE;CN={MARKER}:mailto:att@neubach.example\r\n"
        f"CONTACT:{MARKER}\r\nCOMMENT:{MARKER}\r\nX-ALLRIS-EXTRA:{MARKER}\r\n"
        f"END:VEVENT\r\nEND:VCALENDAR\r\n"
    ).encode()


def _make_in_process_runners(*, verify: Any) -> tuple[Any, Any]:
    def fetch_runner(args: list[str]) -> int:
        parsed = cli.build_parser().parse_args(args)
        assert parsed.command == "fetch" and parsed.collected_only is True
        sources = load_all_calendar_sources(parsed.instance)
        settings = load_fetch_settings(parsed.instance)
        as_of = datetime.fromisoformat(parsed.as_of) if parsed.as_of else None
        res = fetch_sources(
            sources,
            settings=settings,
            out_dir=parsed.out,
            state_path=parsed.state,
            as_of=as_of,
            verify=verify,
            collected_only=True,
        )
        if parsed.report is not None:
            write_fetch_report(parsed.report, res)
        return 0

    def read_runner(args: list[str]) -> int:
        parsed = cli.build_parser().parse_args(args)
        read_fetched_folder(
            parsed.fetched,
            parsed.out,
            instance=load_instance(parsed.instance),
            sources=load_all_calendar_sources(parsed.instance),
            zone=parsed.zone,
            country=parsed.country,
        )
        return 0

    return (fetch_runner, read_runner)


def test_collect_job_no_original_marker_leaks_anywhere(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Req 3: marker words in DESCRIPTION, ORGANIZER, X-*, file head never leave the runner."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    ics_a = _make_marker_ics("ALLRIS-Sitzung-10", "Hauptausschuss")
    ics_b = (
        f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//{MARKER}//Empty//DE\r\n"
        f"X-WR-CALDESC:{MARKER}\r\nEND:VCALENDAR\r\n"
    ).encode()

    def route(req: RecordedRequest) -> MockResponse:
        if req.path == "/a.ics":
            return MockResponse(200, ics_a)
        if req.path == "/b.ics":
            return MockResponse(200, ics_b)
        return MockResponse(404)

    release_dir = tmp_path / "fake_releases"
    gh_bin, gh_log = _write_fake_gh(tmp_path / "bin", release_dir)

    with LocalHttpServer(route, certs=certs) as srv:
        inst = _write_collect_instance(
            tmp_path,
            council_a_url=f"{srv.base_url}/a.ics",
            council_b_url=f"{srv.base_url}/b.ics",
            parish_url=f"{srv.base_url}/parish.ics",
        )
        fetch_runner, read_runner = _make_in_process_runners(verify=srv.client_ssl_context())
        t0 = datetime(2026, 12, 28, 7, 23, tzinfo=UTC)
        handover = tmp_path / "handover"
        summary = tmp_path / "summary.md"

        read_res = run_read_job(
            instance_dir=inst,
            work_dir=tmp_path / "work",
            handover_dir=handover,
            gh_bin=str(gh_bin),
            as_of=t0,
            fetch_runner=fetch_runner,
            read_runner=read_runner,
        )
        assert set(read_res.packaged_readings) == {"council_a", "council_b"}
        assert MARKER in (tmp_path / "work" / "fetched" / "council_a.ics").read_text("utf-8")

        store_res = run_store_job(
            instance_dir=inst,
            handover_dir=handover,
            gh_bin=str(gh_bin),
            summary_path=summary,
        )
        assert store_res.ok is True and store_res.release_created is True
        assert set(store_res.uploaded_assets) == {
            "fetch-state.json",
            "council_a.json",
            "council_b.json",
        }
        meta = json.loads((release_dir / DEFAULT_RELEASE_TAG / "_meta.json").read_text("utf-8"))
        assert meta["prerelease"] is True and meta["latest_false"] is True

        captured = capsys.readouterr()
        for text in (
            captured.out,
            captured.err,
            summary.read_text("utf-8"),
            gh_log.read_text("utf-8"),
        ):
            assert MARKER not in text
        for root in (handover, release_dir):
            for path in root.rglob("*"):
                if path.is_file():
                    assert MARKER.encode() not in path.read_bytes(), f"Marker leaked into {path}"
                    assert not path.name.endswith(".ics"), f"Original ICS leaked into {path}"

        stored_state = load_fetch_state(
            release_dir / DEFAULT_RELEASE_TAG / "assets" / "fetch-state.json"
        )
        for st in stored_state.sources.values():
            assert st.payload_path is None and st.etag is None and st.last_modified is None


def test_collect_job_refusal_persists_state_doubles_pause_and_skips_within_3h(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Req 4 & 5: refusal stores fetch-state, keeps old asset, exits red; manual run <3h asks nobody and exits green."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    mode = {"a": 200, "b": 200}
    hits_a: list[str] = []
    hits_b: list[str] = []

    def route_a(req: RecordedRequest) -> MockResponse:
        hits_a.append(req.path)
        return MockResponse(mode["a"], _make_marker_ics("ALLRIS-1", "Gemeinderat"))

    def route_b(req: RecordedRequest) -> MockResponse:
        hits_b.append(req.path)
        if mode["b"] == 429:
            return MockResponse(429, b"rate limited")
        return MockResponse(mode["b"], _make_marker_ics("ALLRIS-2", "Kreistag"))

    release_dir = tmp_path / "fake_releases"
    gh_bin, _ = _write_fake_gh(tmp_path / "bin", release_dir)

    with (
        LocalHttpServer(route_a, certs=certs) as srv_a,
        LocalHttpServer(route_b, certs=certs) as srv_b,
    ):
        # Distinct hostnames (localhost vs 127.0.0.1) so host backoff on b does not pause a.
        inst = _write_collect_instance(
            tmp_path,
            council_a_url=f"https://localhost:{srv_a.port}/a.ics",
            council_b_url=f"https://127.0.0.1:{srv_b.port}/b.ics",
            parish_url="https://parish.neubach.example/p.ics",
        )
        fetch_runner, read_runner = _make_in_process_runners(verify=srv_a.client_ssl_context())

        # Run 1 (07:23): both ok -> green.
        t1 = datetime(2026, 12, 28, 7, 23, tzinfo=UTC)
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
        b_asset = release_dir / DEFAULT_RELEASE_TAG / "assets" / "council_b.json"
        b_first_text = b_asset.read_text("utf-8")

        # Run 2 (10:23, +3h): council_a ok, council_b refused -> state stored, old asset kept, RED!
        mode["b"] = 429
        hits_a.clear()
        hits_b.clear()
        t2 = t1 + timedelta(hours=3)
        run_read_job(
            instance_dir=inst,
            work_dir=tmp_path / "w2",
            handover_dir=tmp_path / "h2",
            gh_bin=str(gh_bin),
            as_of=t2,
            fetch_runner=fetch_runner,
            read_runner=read_runner,
        )
        s2 = run_store_job(
            instance_dir=inst,
            handover_dir=tmp_path / "h2",
            gh_bin=str(gh_bin),
            summary_path=tmp_path / "s2.md",
        )
        assert s2.ok is False
        assert "fetch-state.json" in s2.uploaded_assets
        assert "council_a.json" in s2.uploaded_assets
        assert "council_b.json" not in s2.uploaded_assets
        assert b_asset.read_text("utf-8") == b_first_text

        # Run 3 (10:40, manual run <3h): asks NOBODY, ends GREEN!
        hits_a.clear()
        hits_b.clear()
        t3 = t2 + timedelta(minutes=17)
        run_read_job(
            instance_dir=inst,
            work_dir=tmp_path / "w3",
            handover_dir=tmp_path / "h3",
            gh_bin=str(gh_bin),
            as_of=t3,
            fetch_runner=fetch_runner,
            read_runner=read_runner,
        )
        assert hits_a == [] and hits_b == []
        s3 = run_store_job(instance_dir=inst, handover_dir=tmp_path / "h3", gh_bin=str(gh_bin))
        assert s3.ok is True
        assert s3.uploaded_assets == ("fetch-state.json",)
        assert {r.source_id: r.state for r in s3.rows} == {
            "council_a": "not_due",
            "council_b": "paused",
        }

        # Run 4 (13:23, +3h after refusal): council_b refuses again -> pause doubles to 7200s!
        t4 = t2 + timedelta(hours=3)
        run_read_job(
            instance_dir=inst,
            work_dir=tmp_path / "w4",
            handover_dir=tmp_path / "h4",
            gh_bin=str(gh_bin),
            as_of=t4,
            fetch_runner=fetch_runner,
            read_runner=read_runner,
        )
        s4 = run_store_job(instance_dir=inst, handover_dir=tmp_path / "h4", gh_bin=str(gh_bin))
        assert s4.ok is False
        st4 = load_fetch_state(release_dir / DEFAULT_RELEASE_TAG / "assets" / "fetch-state.json")
        assert st4.hosts["127.0.0.1"].pause_seconds == 7200


def test_collect_job_store_rejects_bad_or_foreign_readings(tmp_path: Path) -> None:
    """Req 4: store validates strict codec, original.public=true, matching address, no stray files."""
    inst = _write_collect_instance(
        tmp_path,
        council_a_url="https://a.neubach.example/a.ics",
        council_b_url="https://b.neubach.example/b.ics",
        parish_url="https://parish.neubach.example/p.ics",
    )
    release_dir = tmp_path / "fake_releases"
    gh_bin, _ = _write_fake_gh(tmp_path / "bin", release_dir)

    def _seed(name: str) -> Path:
        h = tmp_path / name
        (h / "readings").mkdir(parents=True)
        (h / "fetch-state.json").write_text('{"version": 1, "sources": {}, "hosts": {}}\n')
        t = "2026-12-28T07:23:00+00:00"
        (h / "report.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "run_at": t,
                    "sources": [
                        {"source_id": "council_a", "state": "ok", "count": 0, "time": t},
                        {"source_id": "council_b", "state": "not_due", "count": None, "time": t},
                    ],
                }
            )
        )
        return h

    base = {
        "fetched_at": "2026-12-28T07:23:00+00:00",
        "address": "https://a.neubach.example/a.ics",
        "sha256": "0" * 64,
        "state": "ok",
        "complete": True,
        "records": [],
        "notes": [],
    }

    h_bad = _seed("h_bad")
    (h_bad / "readings" / "council_a.json").write_text("{broken", encoding="utf-8")
    res_bad = run_store_job(instance_dir=inst, handover_dir=h_bad, gh_bin=str(gh_bin))
    assert res_bad.ok is False
    assert res_bad.uploaded_assets == ("fetch-state.json",)
    assert not (release_dir / DEFAULT_RELEASE_TAG / "assets" / "council_a.json").exists()

    h_addr = _seed("h_addr")
    (h_addr / "readings" / "council_a.json").write_text(
        json.dumps(dict(base, address="https://other.example/evil.ics"))
    )
    res_addr = run_store_job(instance_dir=inst, handover_dir=h_addr, gh_bin=str(gh_bin))
    assert res_addr.ok is False
    assert res_addr.uploaded_assets == ("fetch-state.json",)
    assert not (release_dir / DEFAULT_RELEASE_TAG / "assets" / "council_a.json").exists()

    h_priv = _seed("h_priv")
    (h_priv / "readings" / "council_a.json").write_text(json.dumps(base))
    (h_priv / "readings" / "parish.json").write_text(
        json.dumps(dict(base, address="https://parish.neubach.example/p.ics"))
    )
    with pytest.raises(CollectJobError, match="non-public"):
        run_store_job(instance_dir=inst, handover_dir=h_priv, gh_bin=str(gh_bin))

    h_stray = _seed("h_stray")
    (h_stray / "readings" / "council_a.json").write_text(json.dumps(base))
    (h_stray / "council_a.ics").write_text("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")
    with pytest.raises(CollectJobError, match="unexpected file"):
        run_store_job(instance_dir=inst, handover_dir=h_stray, gh_bin=str(gh_bin))


def test_collect_job_cli_exit_codes_and_empty_asset_replacement(tmp_path: Path) -> None:
    """Req 4 & 5: empty replaces asset; unreachable does not; CLI exits 1 after storing state."""
    inst = _write_collect_instance(
        tmp_path,
        council_a_url="https://a.neubach.example/a.ics",
        council_b_url="https://b.neubach.example/b.ics",
        parish_url="https://parish.neubach.example/p.ics",
    )
    release_dir = tmp_path / "fake_releases"
    gh_bin, _ = _write_fake_gh(tmp_path / "bin", release_dir)

    t = "2026-12-28T07:23:00+00:00"
    h = tmp_path / "h_red"
    (h / "readings").mkdir(parents=True)
    (h / "fetch-state.json").write_text('{"version": 1, "sources": {}, "hosts": {}}\n')
    (h / "report.json").write_text(
        json.dumps(
            {
                "version": 1,
                "run_at": t,
                "sources": [
                    {"source_id": "council_a", "state": "empty", "count": 0, "time": t},
                    {"source_id": "council_b", "state": "unreachable", "count": 0, "time": t},
                ],
            }
        )
    )
    (h / "readings" / "council_a.json").write_text(
        json.dumps(
            {
                "fetched_at": t,
                "address": "https://a.neubach.example/a.ics",
                "sha256": "a" * 64,
                "state": "empty",
                "complete": True,
                "records": [],
                "notes": [],
            }
        )
    )
    (h / "readings" / "council_b.json").write_text(
        json.dumps(
            {
                "fetched_at": t,
                "address": "https://b.neubach.example/b.ics",
                "sha256": None,
                "state": "unreachable",
                "complete": True,
                "records": [],
                "notes": [],
            }
        )
    )
    summary = tmp_path / "summary.md"
    rc = collect_job.main(
        [
            "store",
            "--instance",
            str(inst),
            "--handover",
            str(h),
            "--gh",
            str(gh_bin),
            "--summary",
            str(summary),
        ]
    )
    assert rc == 1
    assert (release_dir / DEFAULT_RELEASE_TAG / "assets" / "fetch-state.json").is_file()
    assert (release_dir / DEFAULT_RELEASE_TAG / "assets" / "council_a.json").is_file()
    assert not (release_dir / DEFAULT_RELEASE_TAG / "assets" / "council_b.json").exists()
    assert "| `council_a` | `empty` | 0 |" in summary.read_text("utf-8")
    assert "| `council_b` | `unreachable` | 0 |" in summary.read_text("utf-8")
