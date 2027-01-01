"""Integration tests for ``wahlen.release`` from real election ZIP files."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from malenter.freeze import format_iso_utc
from malenter.instance import load_instance
from wahlen.freeze import freeze_instance
from wahlen.load import load_election_file
from wahlen.release import release

pytestmark = pytest.mark.integration


def _load_fake_release_conn_cls() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_release_db_int", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


FakeWahlenReleaseConn = _load_fake_release_conn_cls()


def _read_csv_dicts(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.mark.timeout(20)
def test_release_from_real_zip_files_matches_freeze_instance_byte_for_byte(
    tmp_path: Path,
    empty_catalogue: Path,
    build_invented_municipality: Any,
    sandbox_worker_if_no_bwrap: Any,
) -> None:
    """Req. 1, 3, 4, 7, 8: real ZIP files -> load -> release matches freeze_instance byte for byte."""
    _ = sandbox_worker_if_no_bwrap
    inst_dir, archive_dir = build_invented_municipality(tmp_path)

    # Add publisher source declaration, coming.toml and votes.toml beside existing places/gaps/sources.
    (inst_dir / "sources").mkdir(exist_ok=True)
    (inst_dir / "sources" / "wahlen_test_office.toml").write_text(
        'id = "wahlen_test_office"\ndataset = "wahlen"\n'
        'title = "Test Office Election Results"\n'
        'publisher = "Test Office"\n'
        'address = "https://example.invalid/test-office"\n'
        'terms = "Free reuse with attribution."\n\n'
        "[load]\norder = 10\n",
        encoding="utf-8",
    )
    (inst_dir / "elections" / "coming.toml").write_text(
        """
[[coming]]
kind = "federal"
certainty = "window"
from = 2029-01-15
to = 2029-03-31
title = { de = "Bundestagswahl 2029", en = "Federal election 2029" }
when = { de = "Frühjahr 2029", en = "spring 2029" }
source_url = "https://example.invalid/dates"
checked_on = 2026-12-25
""",
        encoding="utf-8",
    )

    conn = FakeWahlenReleaseConn()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    for fname in ("btw13.zip", "btw17.zip", "btw21.zip", "ew24.zip"):
        res_load = load_election_file(
            conn,
            file_path=archive_dir / fname,
            instance_dir=inst_dir,
            source_id="wahlen_test_office",
            fetched_at="2026-12-25",
            catalogue_dir=empty_catalogue,
        )
        assert res_load.action == "inserted"

    out_root = tmp_path / "releases"
    rel_at = datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC)
    inst = load_instance(inst_dir)

    rel = release(
        conn,
        inst,
        released_by="integration-test",
        out_dir=out_root,
        released_at=rel_at,
        catalogue_dir=empty_catalogue,
    )
    assert rel.out_dir is not None
    release_dir = rel.out_dir

    # Compare <release_dir>/api/ byte-for-byte with file-based freeze_instance.
    direct_api = tmp_path / "direct_freeze"
    written_direct = freeze_instance(
        inst_dir,
        archive_dir,
        direct_api,
        release_label=rel.label,
        released_at=format_iso_utc(rel.released_at),
        catalogue_dir=empty_catalogue,
    )
    rel_api_files = sorted(
        p.relative_to(release_dir / "api") for p in (release_dir / "api").rglob("*.json")
    )
    direct_files = sorted(p.relative_to(direct_api) for p in written_direct)
    assert rel_api_files == direct_files
    for rel_path in rel_api_files:
        assert (release_dir / "api" / rel_path).read_bytes() == (
            direct_api / rel_path
        ).read_bytes(), str(rel_path)

    # Every sum of votes.csv equals turnout.csv valid across all 4 elections and both contests.
    turnout_rows = _read_csv_dicts(release_dir / "turnout.csv")
    vote_rows = _read_csv_dicts(release_dir / "votes.csv")
    sums: dict[tuple[str, str, str, str], int] = {}
    for vr in vote_rows:
        key = (vr["election_slug"], vr["unit_key"], vr["contest_kind"], vr["contest_position"])
        sums[key] = sums.get(key, 0) + int(vr["votes"])
    for tr in turnout_rows:
        key = (tr["election_slug"], tr["unit_key"], tr["contest_kind"], tr["contest_position"])
        assert sums[key] == int(tr["valid"]), f"Vote sum mismatch for {key}"

    # Parquet files match CSV row counts and manifest hashes match every file on disk.
    assert pl.read_parquet(release_dir / "turnout.parquet").height == len(turnout_rows)
    assert pl.read_parquet(release_dir / "votes.parquet").height == len(vote_rows)
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        raw = (release_dir / entry["path"]).read_bytes()
        assert entry["bytes"] == len(raw)
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
    assert len(_read_csv_dicts(release_dir / "gaps.csv")) == 1
    assert len(_read_csv_dicts(release_dir / "dates.csv")) == 1
    assert _read_csv_dicts(release_dir / "council.csv") == []
