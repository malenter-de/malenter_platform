"""Complete hand-written row assertions for all 12 released files and 149 columns (M2)."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
from wahlen.release import release

pytestmark = pytest.mark.unit


def _load_helper(name: str, filename: str) -> Any:
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


FakeWahlenReleaseConn = _load_helper(
    "_vals_fake_db", "fake_wahlen_release_db.py"
).FakeWahlenReleaseConn
_FIX = _load_helper("_vals_m2_fixture", "release_m2_fixture.py")
_EXP = _load_helper("_vals_expected_rows", "release_expected_rows.py")


def test_m2_all_twelve_files_match_complete_expected_rows(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M2: complete hand-written expected rows across all 12 CSVs, Parquet and 11 distinct turnout figures."""
    conn = FakeWahlenReleaseConn()
    _, _, sha_by_source = _FIX.prepare_and_load_m2_musterhausen(
        conn,
        invented_municipality,
        register_fn=lambda: conn.register_dataset("wahlen", "CC-BY-4.0"),
    )
    inst = load_instance(invented_municipality.instance_dir)
    res = release(
        conn,
        inst,
        released_by="op",
        out_dir=tmp_path / "out",
        released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
        catalogue_dir=invented_municipality.catalogue_dir,
    )
    assert res.out_dir is not None
    _EXP.assert_m2_complete_release_rows(
        res.out_dir,
        ars=invented_municipality.ars,
        sha_by_source=sha_by_source,
    )


def test_m2_share_only_reading_and_negative_vote_with_note_roundtrip(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M2: non-null printed_share (votes=None) and negative vote (-1 + negative_note) round-trip."""
    conn = FakeWahlenReleaseConn()
    _FIX.prepare_and_load_share_and_negative(
        conn,
        invented_municipality,
        register_fn=lambda: conn.register_dataset("wahlen", "CC-BY-4.0"),
    )
    inst = load_instance(invented_municipality.instance_dir)
    res = release(
        conn,
        inst,
        released_by="op",
        out_dir=tmp_path / "out",
        released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
        catalogue_dir=invented_municipality.catalogue_dir,
    )
    assert res.out_dir is not None
    _EXP.assert_share_and_negative_rows(res.out_dir, ars=invented_municipality.ars)
