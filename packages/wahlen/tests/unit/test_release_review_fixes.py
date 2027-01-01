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
from malenter.pipeline import compare_releases
from malenter.release import ReleaseError
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.load_source import load_publisher_source
from wahlen.release import release

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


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


def _keep_only_elections(instance_dir: Path, keep_slugs: set[str]) -> None:
    sources_toml = instance_dir / "elections" / "sources.toml"
    raw = sources_toml.read_text(encoding="utf-8")
    parts = raw.split("[[election]]\n")
    kept = [parts[0]]
    for block in parts[1:]:
        slug_line = next(ln for ln in block.splitlines() if ln.startswith("slug = "))
        if slug_line.split('"', 2)[1] in keep_slugs:
            kept.append("[[election]]\n" + block)
    sources_toml.write_text("".join(kept), encoding="utf-8")


def _load_all_musterhausen(bundle: Any, conn: Any, *, skip_slugs: set[str] = frozenset()) -> Any:
    cfg = load_elections_instance(bundle.instance_dir, catalogue_dir=bundle.catalogue_dir)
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
            catalogue_dir=invented_municipality.catalogue_dir,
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
            catalogue_dir=invented_municipality.catalogue_dir,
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
            catalogue_dir=invented_municipality.catalogue_dir,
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
            catalogue_dir=invented_municipality.catalogue_dir,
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
        catalogue_dir=invented_municipality.catalogue_dir,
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
        catalogue_dir=invented_municipality.catalogue_dir,
    )
    assert res.out_dir is not None
    elec_rows = {r["slug"]: r for r in _read_csv_dicts(res.out_dir / "elections.csv")}
    assert "buergermeisterwahl-2024" not in elec_rows
    assert elec_rows["buergermeisterwahl-2024-stichwahl"]["runs_after_slug"] == ""


def test_m4_refuses_source_with_no_licence_and_no_terms(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M4: a source with neither SPDX licence nor declared terms must be refused."""
    _keep_only_elections(invented_municipality.instance_dir, {"gemeinderatswahl-2021"})
    conn = FakeWahlenReleaseConn()
    sources_toml = invented_municipality.instance_dir / "elections" / "sources.toml"
    sources_toml.write_text(
        sources_toml.read_text(encoding="utf-8").replace('licence = "DL-DE-BY-2.0"\n', ""),
        encoding="utf-8",
    )
    pub_toml = invented_municipality.instance_dir / "sources" / "wahlen_niedersachsen.toml"
    pub_toml.write_text(
        pub_toml.read_text(encoding="utf-8").replace('licence = "DL-DE-BY-2.0"\n', ""),
        encoding="utf-8",
    )
    pub = load_publisher_source(invented_municipality.instance_dir, "wahlen_niedersachsen")
    cfg = load_elections_instance(
        invented_municipality.instance_dir, catalogue_dir=invented_municipality.catalogue_dir
    )
    conn.register_dataset("wahlen", "CC-BY-4.0")
    src_decl = _decl_for(cfg, "ni-grw-2021")
    load_election_input(
        conn,
        replace(invented_municipality.council, sources=(src_decl.meta,)),
        cfg=cfg,
        publisher_source=pub,
        source_decl=src_decl,
        filename="grw21.xlsx",
        sha256=src_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    inst = load_instance(invented_municipality.instance_dir)
    with pytest.raises(ReleaseError, match=r"licence|terms"):
        release(
            conn,
            inst,
            released_by="op",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
            catalogue_dir=invented_municipality.catalogue_dir,
        )
    assert conn.core_releases == []


def test_m4_refuses_other_open_without_declared_publisher_terms(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M4: file licence='other-open' without core.source.terms must be refused rather than guessed."""
    _keep_only_elections(invented_municipality.instance_dir, {"gemeinderatswahl-2021"})
    conn = FakeWahlenReleaseConn()
    sources_toml = invented_municipality.instance_dir / "elections" / "sources.toml"
    sources_toml.write_text(
        sources_toml.read_text(encoding="utf-8").replace(
            'licence = "DL-DE-BY-2.0"', 'licence = "other-open"'
        ),
        encoding="utf-8",
    )
    pub_toml = invented_municipality.instance_dir / "sources" / "wahlen_niedersachsen.toml"
    pub_toml.write_text(
        pub_toml.read_text(encoding="utf-8").replace('licence = "DL-DE-BY-2.0"\n', ""),
        encoding="utf-8",
    )
    pub = load_publisher_source(invented_municipality.instance_dir, "wahlen_niedersachsen")
    cfg = load_elections_instance(
        invented_municipality.instance_dir, catalogue_dir=invented_municipality.catalogue_dir
    )
    conn.register_dataset("wahlen", "CC-BY-4.0")
    src_decl = _decl_for(cfg, "ni-grw-2021")
    load_election_input(
        conn,
        replace(invented_municipality.council, sources=(src_decl.meta,)),
        cfg=cfg,
        publisher_source=pub,
        source_decl=src_decl,
        filename="grw21.xlsx",
        sha256=src_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    inst = load_instance(invented_municipality.instance_dir)
    with pytest.raises(ReleaseError, match="terms"):
        release(
            conn,
            inst,
            released_by="op",
            out_dir=tmp_path / "out",
            released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
            catalogue_dir=invented_municipality.catalogue_dir,
        )
    assert conn.core_releases == []


def test_m4_license_prints_declared_terms_only_and_malente_sources_declare_terms(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """M4: LICENSE.txt prints declared terms verbatim without invented wording; Malente sources declare terms."""
    malente_dir = REPO_ROOT / "instances" / "malente"
    for source_id in ("wahlen_bundeswahlleiterin", "wahlen_statistik_nord", "wahlen_sh"):
        src = load_publisher_source(malente_dir, source_id)
        assert src.terms and src.terms.strip(), f"{source_id} must declare terms"
        if source_id in ("wahlen_statistik_nord", "wahlen_sh"):
            assert "unaltered" in src.terms.lower(), (
                f"{source_id} terms must preserve unaltered condition"
            )

    # With declared terms and file licence='other-open', LICENSE.txt prints verbatim terms only.
    _keep_only_elections(invented_municipality.instance_dir, {"gemeinderatswahl-2021"})
    conn = FakeWahlenReleaseConn()
    sources_toml = invented_municipality.instance_dir / "elections" / "sources.toml"
    sources_toml.write_text(
        sources_toml.read_text(encoding="utf-8").replace(
            'licence = "DL-DE-BY-2.0"', 'licence = "other-open"'
        ),
        encoding="utf-8",
    )
    pub_toml = invented_municipality.instance_dir / "sources" / "wahlen_niedersachsen.toml"
    pub_toml.write_text(
        pub_toml.read_text(encoding="utf-8").replace(
            'licence = "DL-DE-BY-2.0"\n',
            'terms = "With source attribution, unaltered."\n',
        ),
        encoding="utf-8",
    )
    pub = load_publisher_source(invented_municipality.instance_dir, "wahlen_niedersachsen")
    cfg = load_elections_instance(
        invented_municipality.instance_dir, catalogue_dir=invented_municipality.catalogue_dir
    )
    conn.register_dataset("wahlen", "CC-BY-4.0")
    src_decl = _decl_for(cfg, "ni-grw-2021")
    load_election_input(
        conn,
        replace(invented_municipality.council, sources=(src_decl.meta,)),
        cfg=cfg,
        publisher_source=pub,
        source_decl=src_decl,
        filename="grw21.xlsx",
        sha256=src_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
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
    lic = (res.out_dir / "LICENSE.txt").read_text(encoding="utf-8")
    assert "With source attribution, unaltered." in lic
    assert "publisher open reuse terms" not in lic
    assert "no SPDX stated" not in lic


def test_l1_post_commit_rename_failure_preserves_staged_api(
    tmp_path: Path,
    invented_municipality: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L1: if commit_staged_dir rename fails after DB commit, staged api/ must be kept, not deleted."""
    conn = FakeWahlenReleaseConn()
    _load_all_musterhausen(invented_municipality, conn)
    inst = load_instance(invented_municipality.instance_dir)
    out_root = tmp_path / "out"
    ts = datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC)

    orig_rename = Path.rename

    def _fail_release_rename(self: Path, target: Path) -> Path:
        if self.name.startswith(".2026-12-26.1.tmp-"):
            raise OSError("simulated rename failure after commit")
        return orig_rename(self, target)

    monkeypatch.setattr(Path, "rename", _fail_release_rename)
    with pytest.raises(ReleaseError, match="committed to the database") as exc_info:
        release(
            conn,
            inst,
            released_by="op",
            out_dir=out_root,
            released_at=ts,
            catalogue_dir=invented_municipality.catalogue_dir,
        )

    # DB release is committed, and the single unified staging dir keeps both data files and api/.
    assert len(conn.core_releases) == 1
    ds_dir = out_root / "wahlen"
    data_staged = [p for p in ds_dir.iterdir() if p.name.startswith(".2026-12-26.1.tmp-")]
    assert len(data_staged) == 1
    assert (data_staged[0] / "manifest.json").is_file()
    assert (data_staged[0] / "api" / "v1" / "elections.json").is_file()
    assert not list(ds_dir.glob("*.api-tmp-*"))
    assert str(data_staged[0]) in str(exc_info.value)


def test_l4_rebuild_compare_ignores_db_load_version_counter(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """L4: loading twice with two reader labels then rebuilding into empty DB compares identical."""
    _keep_only_elections(invented_municipality.instance_dir, {"gemeinderatswahl-2021"})
    cfg = load_elections_instance(
        invented_municipality.instance_dir, catalogue_dir=invented_municipality.catalogue_dir
    )
    src_decl = _decl_for(cfg, "ni-grw-2021")
    ts = datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC)

    # Original DB: loaded once with reader v1, then updated with reader v2 -> load_version = 2.
    conn_orig = FakeWahlenReleaseConn()
    conn_orig.register_dataset("wahlen", "CC-BY-4.0")
    for reader in ("municipal_table:1.0", "municipal_table:2.0"):
        load_election_input(
            conn_orig,
            invented_municipality.council,
            cfg=cfg,
            publisher_source=invented_municipality.publisher_source,
            source_decl=src_decl,
            filename="grw21.xlsx",
            sha256=src_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
            reader=reader,
        )
    inst = load_instance(invented_municipality.instance_dir)
    r_base = release(
        conn_orig,
        inst,
        released_by="op",
        out_dir=tmp_path / "base",
        released_at=ts,
        catalogue_dir=invented_municipality.catalogue_dir,
    )

    # Fresh empty DB rebuild: loaded once with current reader v2 -> load_version = 1.
    conn_rebuild = FakeWahlenReleaseConn()
    conn_rebuild.register_dataset("wahlen", "CC-BY-4.0")
    load_election_input(
        conn_rebuild,
        invented_municipality.council,
        cfg=cfg,
        publisher_source=invented_municipality.publisher_source,
        source_decl=src_decl,
        filename="grw21.xlsx",
        sha256=src_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
        reader="municipal_table:2.0",
    )
    r_new = release(
        conn_rebuild,
        inst,
        released_by="op",
        out_dir=tmp_path / "rebuild",
        released_at=ts,
        catalogue_dir=invented_municipality.catalogue_dir,
    )
    assert r_base.out_dir is not None and r_new.out_dir is not None

    comparisons = compare_releases({"wahlen": r_base.out_dir}, {"wahlen": r_new.out_dir})
    assert comparisons
    assert all(c.identical for c in comparisons), [
        (c.filename, c.difference) for c in comparisons if not c.identical
    ]
