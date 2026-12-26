"""Regression tests reproducing review_1 findings for ``wahlen.release``."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
from malenter.release import ReleaseError
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.release import release

pytestmark = pytest.mark.unit


def _load_fake_release_conn_cls() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_release_db_r1", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


FakeWahlenReleaseConn = _load_fake_release_conn_cls()


def _decl_for(cfg: Any, source_id: str) -> Any:
    for decl in cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def _read_csv_dicts(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _load_all_musterhausen(bundle: Any, conn: Any, *, skip_slugs: set[str] = frozenset()) -> Any:
    cfg = load_elections_instance(bundle.instance_dir)
    conn.register_dataset("wahlen", "CC-BY-4.0")
    loads = [
        (bundle.federal_primary, "ni-btw-2025", "btw25_wbz.zip"),
        (bundle.federal_second, "ni-btw-2025-second", "btw25_second.xlsx"),
        (bundle.mayor_round1, "ni-bm-2024-r1", "bm24_r1.xlsx"),
        (bundle.mayor_round2, "ni-bm-2024-r2", "bm24_r2.xlsx"),
        (bundle.referendum_primary, "ni-be-2024", "be24.xlsx"),
        (bundle.referendum_second, "ni-be-2024-second", "be24_second.xlsx"),
        (bundle.council, "ni-grw-2021", "grw21.xlsx"),
    ]
    for inp, sid, fname in loads:
        if inp.slug in skip_slugs:
            continue
        src_decl = _decl_for(cfg, sid)
        load_election_input(
            conn,
            inp,
            cfg=cfg,
            publisher_source=bundle.publisher_source,
            source_decl=src_decl,
            filename=fname,
            sha256=src_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
    return cfg


def test_m1_district_moved_without_reload_refuses_release(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M1: moving district 002 in places.toml without reloading must fail rather than contradict api/."""
    conn = FakeWahlenReleaseConn()
    _load_all_musterhausen(invented_municipality, conn)

    places_toml = invented_municipality.instance_dir / "elections" / "places.toml"
    raw = places_toml.read_text(encoding="utf-8")
    updated = raw.replace('numbers = ["001", "002"]', 'numbers = ["001"]').replace(
        'numbers = ["003"]', 'numbers = ["002", "003"]'
    )
    assert updated != raw
    places_toml.write_text(updated, encoding="utf-8")

    inst = load_instance(invented_municipality.instance_dir)
    with pytest.raises(ReleaseError, match="reload"):
        release(
            conn,
            inst,
            released_by="op",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
        )
    assert conn.core_releases == []


def test_m1_place_renamed_without_reload_refuses_release(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M1: renaming a place slug in places.toml without reloading must fail with ReleaseError."""
    conn = FakeWahlenReleaseConn()
    _load_all_musterhausen(invented_municipality, conn)

    places_toml = invented_municipality.instance_dir / "elections" / "places.toml"
    places_toml.write_text(
        places_toml.read_text(encoding="utf-8").replace('slug = "norddorf"', 'slug = "nordend"'),
        encoding="utf-8",
    )

    inst = load_instance(invented_municipality.instance_dir)
    with pytest.raises(ReleaseError, match="reload"):
        release(
            conn,
            inst,
            released_by="op",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
        )
    assert conn.core_releases == []


def test_m1_gap_added_between_rounds_without_reload_refuses_release(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M1: adding a gap in gaps.toml without reloading must refuse stale runs_after_slug."""
    conn = FakeWahlenReleaseConn()
    _load_all_musterhausen(invented_municipality, conn)

    gaps_toml = invented_municipality.instance_dir / "elections" / "gaps.toml"
    gaps_toml.write_text(
        '[[gap]]\nkind = "mayor"\nfrom = 2024-09-10\nto = 2024-09-15\n'
        'missing = "everything"\n'
        'note = { de = "Lücke im Test.", en = "Gap in test." }\n',
        encoding="utf-8",
    )

    inst = load_instance(invented_municipality.instance_dir)
    with pytest.raises(ReleaseError, match="buergermeisterwahl-2024-stichwahl"):
        release(
            conn,
            inst,
            released_by="op",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
        )
    assert conn.core_releases == []


def test_m1_party_changed_without_reload_refuses_release(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M1: changing a party mapping in parties.toml without reloading must fail with ReleaseError."""
    conn = FakeWahlenReleaseConn()
    _load_all_musterhausen(invented_municipality, conn)

    parties_toml = invented_municipality.instance_dir / "elections" / "parties.toml"
    parties_toml.write_text(
        parties_toml.read_text(encoding="utf-8").replace(
            'key = "buergerliste-musterhausen"', 'key = "blm-neu"'
        ),
        encoding="utf-8",
    )

    inst = load_instance(invented_municipality.instance_dir)
    with pytest.raises(ReleaseError, match="gemeinderatswahl-2021"):
        release(
            conn,
            inst,
            released_by="op",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
        )
    assert conn.core_releases == []


def test_m2_place_renamed_and_reloaded_drops_old_place_from_places_csv(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M2: after renaming a place and reloading all readings, places.csv matches places.json."""
    conn = FakeWahlenReleaseConn()
    _load_all_musterhausen(invented_municipality, conn)

    places_toml = invented_municipality.instance_dir / "elections" / "places.toml"
    places_toml.write_text(
        places_toml.read_text(encoding="utf-8").replace('slug = "norddorf"', 'slug = "nordend"'),
        encoding="utf-8",
    )
    _load_all_musterhausen(invented_municipality, conn)

    inst = load_instance(invented_municipality.instance_dir)
    res = release(
        conn,
        inst,
        released_by="op",
        out_dir=tmp_path / "out",
        released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
    )
    assert res.out_dir is not None
    csv_slugs = [r["place_slug"] for r in _read_csv_dicts(res.out_dir / "places.csv")]
    api_places = json.loads(
        (
            res.out_dir / "api" / "v1" / "elections" / invented_municipality.ars / "places.json"
        ).read_text(encoding="utf-8")
    )
    api_slugs = [p["slug"] for p in api_places["places"]]
    assert csv_slugs == ["nordend", "sueddorf"]
    assert csv_slugs == api_slugs


def test_l3_undeclared_predecessor_cleared_on_reload_and_release_succeeds(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """L3: removing an election from sources.toml and reloading remaining ones allows release."""
    conn = FakeWahlenReleaseConn()
    _load_all_musterhausen(invented_municipality, conn)

    # Remove buergermeisterwahl-2024 (round 1) from sources.toml, keeping round 2.
    sources_toml = invented_municipality.instance_dir / "elections" / "sources.toml"
    raw = sources_toml.read_text(encoding="utf-8")
    start = raw.index('[[election]]\nslug = "buergermeisterwahl-2024"\n')
    end = raw.index('[[election]]\nslug = "buergermeisterwahl-2024-stichwahl"\n')
    sources_toml.write_text(raw[:start] + raw[end:], encoding="utf-8")

    # Reload remaining declared elections (no manual DB edit).
    _load_all_musterhausen(invented_municipality, conn, skip_slugs={"buergermeisterwahl-2024"})

    inst = load_instance(invented_municipality.instance_dir)
    res = release(
        conn,
        inst,
        released_by="op",
        out_dir=tmp_path / "out",
        released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
    )
    assert res.out_dir is not None
    elec_rows = {r["slug"]: r for r in _read_csv_dicts(res.out_dir / "elections.csv")}
    assert "buergermeisterwahl-2024" not in elec_rows
    assert elec_rows["buergermeisterwahl-2024-stichwahl"]["runs_after_slug"] == ""
    _ = replace  # reserved for later tests
