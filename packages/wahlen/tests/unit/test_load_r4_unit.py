"""Red-first unit tests for final Review 4 decisions (M1, L2, L3, L4)."""

from __future__ import annotations

import io
import json
import shutil
import tomllib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from malenter import datasets, pipeline
from wahlen.db_read import freeze_from_db, read_checks_from_db, read_election_inputs_from_db
from wahlen.load import load_election_input

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"


def _decl_for(bundle_cfg: Any, source_id: str) -> Any:
    for decl in bundle_cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def _materialize_synthetic_malente(tmp_path: Path) -> tuple[Path, dict[str, Path]]:
    inst_copy = tmp_path / "instances" / "malente"
    shutil.copytree(MALENTE_INSTANCE, inst_copy)

    raw_inst = tomllib.loads((inst_copy / "instance.toml").read_text(encoding="utf-8"))
    archive_keys = [k for k in raw_inst["archives"] if k != "datasets"]
    archives: dict[str, Path] = {}
    for key in archive_keys:
        folder = tmp_path / "datasets" / key
        folder.mkdir(parents=True, exist_ok=True)
        archives[key] = folder

    for toml_path in sorted((inst_copy / "sources").glob("*.toml")):
        raw = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        load_tbl = raw.get("load")
        if not isinstance(load_tbl, dict):
            continue
        arch_key = load_tbl.get("archive")
        if not isinstance(arch_key, str) or arch_key not in archives:
            continue
        arch_dir = archives[arch_key]
        if load_tbl.get("from_state"):
            state_path = toml_path.with_suffix(".state.json")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            for doc in state.get("documents", []):
                rel = doc.get("archive_path")
                if rel:
                    target = arch_dir / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b"stub\n")
                    if "bytes" in doc and doc["bytes"] is not None:
                        doc["bytes"] = 5
            state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        for doc in load_tbl.get("documents", []):
            rel = doc.get("path")
            if rel:
                target = arch_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"stub\n")

    lines: list[str] = []
    in_archives = False
    for line in (inst_copy / "instance.toml").read_text(encoding="utf-8").splitlines():
        if line.strip() == "[archives]":
            in_archives = True
            lines.append(line)
            lines.append(f'datasets = "{tmp_path / "datasets"}"')
            for key, folder in archives.items():
                lines.append(f'{key} = "{folder}"')
            continue
        if in_archives:
            if line.startswith("["):
                in_archives = False
                lines.append(line)
            continue
        lines.append(line)
    (inst_copy / "instance.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return inst_copy, archives


def test_r4_m1_reload_with_changed_reading_payload_creates_new_version(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """M1: same SHA-256 and reader label with changed reading payload writes a new version."""
    bundle = invented_municipality
    conn = fake_wahlen_conn_factory()

    # 1. Changed votes_per_voter (declaration change) with identical SHA-256 and reader.
    grw_decl = _decl_for(bundle.cfg, "ni-grw-2021")
    r1 = load_election_input(
        conn,
        bundle.council,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=grw_decl,
        filename="grw21.xlsx",
        sha256=grw_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert (r1.action, r1.version) == ("inserted", 1)

    changed_vpv = replace(
        bundle.council,
        contests=tuple(replace(c, votes_per_voter=4) for c in bundle.council.contests),
    )
    r2 = load_election_input(
        conn,
        changed_vpv,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=grw_decl,
        filename="grw21.xlsx",
        sha256=grw_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert (r2.action, r2.version) == ("updated", 2)
    after_grw = read_election_inputs_from_db(
        conn, ars=bundle.ars, election_slugs=("gemeinderatswahl-2021",)
    )[0]
    assert after_grw.contests[0].votes_per_voter == 4

    # 2. Changed question/option text (e.g. companion workbook or reader fix) with same SHA-256.
    ref_decl = _decl_for(bundle.cfg, "ni-be-2024")
    r3 = load_election_input(
        conn,
        bundle.referendum_primary,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=ref_decl,
        filename="be24.xlsx",
        sha256=ref_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert (r3.action, r3.version) == ("inserted", 1)

    c0 = bundle.referendum_primary.contests[0]
    changed_ref = replace(
        bundle.referendum_primary,
        contests=(replace(c0, question=(c0.question or "") + " (korrigiert)"),),
    )
    r4 = load_election_input(
        conn,
        changed_ref,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=ref_decl,
        filename="be24.xlsx",
        sha256=ref_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert (r4.action, r4.version) == ("updated", 2)
    after_ref = read_election_inputs_from_db(
        conn, ars=bundle.ars, election_slugs=("buergerentscheid-2024",)
    )[0]
    assert after_ref.contests[0].question == changed_ref.contests[0].question


def test_r4_l2_live_pipeline_and_compare_finish_with_wahlen_release(
    tmp_path: Path,
    declared_wahlen_loads: Any,
) -> None:
    """L2: wahlen declares release + compare, so live pipeline releases and compares all 4 datasets."""
    inst, _ = _materialize_synthetic_malente(tmp_path)
    reg = datasets.discover_datasets()

    # Create a baseline release root holding the released datasets (including wahlen's 10 compared CSVs).
    baseline_root = tmp_path / "baseline"
    wahlen_csvs = dict.fromkeys(
        (
            "elections.csv",
            "options.csv",
            "places.csv",
            "units.csv",
            "turnout.csv",
            "votes.csv",
            "seats.csv",
            "gaps.csv",
            "council.csv",
            "checks.csv",
        ),
        b"ars\n010550028028\n",
    )
    baseline_payloads = {
        "haushalt": {"amounts.csv": b"year,amount\n2025,1\n"},
        "bevoelkerung": {"population.csv": b"year,pop\n2025,10000\n"},
        "finanzstatistik": {"indicators.csv": b"year,val\n2025,42\n"},
        "wahlen": wahlen_csvs,
        "beteiligungen": {
            "organisations.csv": b"key,kind\nworks,company\n",
            "organisation_relations.csv": b"holder,held\ntown,works\n",
            "facts.csv": b"year,val\n2025,7\n",
            "checks.csv": b"check,status\nsum,passed\n",
        },
    }
    for ds_id, files in baseline_payloads.items():
        folder = baseline_root / ds_id / "2026-12-20.1"
        folder.mkdir(parents=True)
        for fname, content in files.items():
            (folder / fname).write_bytes(content)

    # Plan must include release:wahlen and accept --compare.
    plan_buf = io.StringIO()
    plan_res = pipeline.run_pipeline(
        inst,
        out_dir=tmp_path / "out_plan",
        compare_items=(str(baseline_root),),
        plan_only=True,
        stream=plan_buf,
        registry=reg,
    )
    assert any(s.kind == "release" and s.dataset == "wahlen" for s in plan_res.steps)

    # Live run with fake runner must complete exit 0 and compare every released dataset.
    out_live = tmp_path / "out_live"
    executed_names: list[str] = []

    def fake_runner(step: pipeline.PipelineStep) -> pipeline.CommandResult:
        executed_names.append(step.name)
        if step.kind == "release" and step.dataset in baseline_payloads:
            rel_dir = out_live / step.dataset / "2026-12-26.1"
            rel_dir.mkdir(parents=True, exist_ok=True)
            for fname, content in baseline_payloads[step.dataset].items():
                (rel_dir / fname).write_bytes(content)
            return pipeline.CommandResult(
                returncode=0, stdout="release 2026-12-26.1 (id 1): ok\n", stderr=""
            )
        return pipeline.CommandResult(returncode=0, stdout="", stderr="")

    live_buf = io.StringIO()
    live_res = pipeline.run_pipeline(
        inst,
        out_dir=out_live,
        released_by="Tester",
        compare_items=(str(baseline_root),),
        runner=fake_runner,
        stream=live_buf,
        registry=reg,
    )
    loads = [n for n in executed_names if n.startswith("load:wahlen_")]
    assert len(loads) == declared_wahlen_loads(inst) > 0
    assert "release:wahlen" in executed_names
    assert sorted(live_res.release_labels) == sorted(baseline_payloads)
    assert len(live_res.comparisons) == sum(map(len, baseline_payloads.values()))
    assert all(c.identical for c in live_res.comparisons)


def test_r4_l3_read_back_for_configuration_omits_removed_election(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
    tmp_path: Path,
) -> None:
    """L3: read-back with source_order / freeze_from_db returns only declared elections."""
    bundle = invented_municipality
    conn = fake_wahlen_conn_factory()
    grw_decl = _decl_for(bundle.cfg, "ni-grw-2021")
    ref_decl = _decl_for(bundle.cfg, "ni-be-2024")

    load_election_input(
        conn,
        bundle.council,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=grw_decl,
        filename="grw21.xlsx",
        sha256=grw_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    load_election_input(
        conn,
        bundle.referendum_primary,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=ref_decl,
        filename="be24.xlsx",
        sha256=ref_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )

    cfg_without = replace(
        bundle.cfg,
        elections=tuple(e for e in bundle.cfg.elections if e.slug != "gemeinderatswahl-2021"),
    )
    declared = {d.slug: tuple(s.meta.id for s in d.sources) for d in cfg_without.elections}
    back = read_election_inputs_from_db(conn, ars=bundle.ars, source_order=declared)
    assert [e.slug for e in back] == ["buergerentscheid-2024"]

    # Empty declared configuration returns no elections.
    assert read_election_inputs_from_db(conn, ars=bundle.ars, source_order={}) == ()

    # freeze_from_db against a copy of the instance without gemeinderatswahl-2021 omits it.
    inst_trim = tmp_path / "inst_trim"
    shutil.copytree(bundle.instance_dir, inst_trim)
    sources_toml = inst_trim / "elections" / "sources.toml"
    text = sources_toml.read_text(encoding="utf-8")
    cut = text.index('slug = "gemeinderatswahl-2021"')
    start = text.rindex("[[election]]", 0, cut)
    sources_toml.write_text(text[:start], encoding="utf-8")
    out_dir = tmp_path / "out_trim"
    written = freeze_from_db(conn, inst_trim, out_dir)
    assert all(p.name != "gemeinderatswahl-2021.json" for p in written)


def test_r4_l4_retired_second_source_removes_stale_second_source_check_on_primary(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L4: a check no longer produced on reload (retired second_source) is deleted from wahlen.check."""
    bundle = invented_municipality
    prim = _decl_for(bundle.cfg, "ni-be-2024")
    sec = _decl_for(bundle.cfg, "ni-be-2024-second")
    conn = fake_wahlen_conn_factory()

    r1 = load_election_input(
        conn,
        bundle.referendum_primary,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=prim,
        filename="be24.xlsx",
        sha256=prim.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    load_election_input(
        conn,
        bundle.referendum_second,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=sec,
        filename="be24_second.xlsx",
        sha256=sec.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    before = {c.name: c for c in read_checks_from_db(conn, load_id=r1.load_id)}
    assert before["second_source"].status == "passed"

    cfg_no_sec = replace(
        bundle.cfg,
        elections=tuple(
            replace(e, sources=tuple(s for s in e.sources if s.meta.id != sec.meta.id))
            for e in bundle.cfg.elections
        ),
    )
    again = load_election_input(
        conn,
        bundle.referendum_primary,
        cfg=cfg_no_sec,
        publisher_source=bundle.publisher_source,
        source_decl=prim,
        filename="be24.xlsx",
        sha256=prim.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    assert again.action == "unchanged"
    after = {c.name: c for c in read_checks_from_db(conn, load_id=r1.load_id)}
    assert "second_source" not in after
