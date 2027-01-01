"""Unit tests for ``wahlen`` pipeline integration and single-source-of-truth guards."""

from __future__ import annotations

import io
import json
import shutil
import tomllib
from pathlib import Path
from typing import Any

import pytest

from malenter import datasets, pipeline
from wahlen.catalogue import default_catalogue_dir, list_applicable_publishers
from wahlen.cli import _build_parser
from wahlen.instance import load_elections_instance

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"


def test_wahlen_source_tomls_do_not_duplicate_urls_or_sha256_from_elections_sources() -> None:
    """Every shared publisher lives in the catalogue, local ones in instance/sources, and none repeat [[load.documents]]."""
    cfg = load_elections_instance(MALENTE_INSTANCE)
    local_source_files = sorted((MALENTE_INSTANCE / "sources").glob("wahlen_*.toml"))
    assert [p.stem for p in local_source_files] == [
        "wahlen_gemeinde_malente",
        "wahlen_kreis_ostholstein",
        "wahlen_kreis_ploen",
    ]
    cat_root = default_catalogue_dir()
    shared_source_files = sorted(
        [
            *(cat_root / "country" / "publishers").glob("wahlen_*.toml"),
            *(cat_root / "states" / "01" / "publishers").glob("wahlen_*.toml"),
        ]
    )
    assert [p.stem for p in shared_source_files] == [
        "wahlen_bundeswahlleiterin",
        "wahlen_bundeswahlleiterin_laender",
        "wahlen_gerda",
        "wahlen_sh",
        "wahlen_statistik_nord",
        "wahlen_statistische_bibliothek",
    ]

    all_source_files = [*local_source_files, *shared_source_files]
    combined_source_text = "\n".join(p.read_text(encoding="utf-8") for p in all_source_files)
    for decl in cfg.elections:
        for src in decl.sources:
            assert src.archive is not None
            assert src.meta.official_url not in combined_source_text, (
                f"Per-file URL {src.meta.official_url!r} duplicated in publisher TOMLs"
            )
            assert src.meta.sha256 not in combined_source_text, (
                f"Per-file SHA-256 {src.meta.sha256!r} duplicated in publisher TOMLs"
            )
            if src.companion_sha256 is not None:
                assert src.companion_sha256 not in combined_source_text, (
                    f"Companion SHA-256 {src.companion_sha256!r} duplicated in publisher TOMLs"
                )

    for path in all_source_files:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        assert raw["dataset"] == "wahlen"
        assert "documents" not in raw.get("load", {}), (
            f"{path.name} must not repeat [[load.documents]]; files follow from catalogue + instance"
        )

    publishers = list_applicable_publishers(
        cfg.area, instance_dir=MALENTE_INSTANCE, forbid_instance_load_documents=True
    )
    pub_by_archive = {p.archive: p for p in publishers if p.archive is not None}
    for decl in cfg.elections:
        for src in decl.sources:
            assert src.archive in pub_by_archive
            assert pub_by_archive[src.archive].header.publisher == src.meta.publisher


def _materialize_synthetic_malente_archives(tmp_path: Path) -> tuple[Path, dict[str, Path]]:
    """Copy ``instances/malente`` and create stub files for every declared archive entry."""
    inst_copy = tmp_path / "instances" / "malente"
    shutil.copytree(MALENTE_INSTANCE, inst_copy)

    raw_inst = tomllib.loads((inst_copy / "instance.toml").read_text(encoding="utf-8"))
    archive_keys = [k for k in raw_inst["archives"] if k != "datasets"]
    archives: dict[str, Path] = {}
    for key in archive_keys:
        folder = tmp_path / "datasets" / key
        folder.mkdir(parents=True, exist_ok=True)
        archives[key] = folder

    # Re-point instance.toml [archives] to the temporary stub archive folders first.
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

    # Create stub files for every document collected by the pipeline (including wahlen provider).
    specs, _ = pipeline.collect_pipeline_sources(inst_copy, archives)
    for spec in specs:
        if spec.state_path is not None and spec.state_path.is_file():
            state = json.loads(spec.state_path.read_text(encoding="utf-8"))
            for doc in state.get("documents", []):
                rel = doc.get("archive_path")
                if rel:
                    target = archives[spec.archive_key] / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b"stub\n")
                    if "bytes" in doc and doc["bytes"] is not None:
                        doc["bytes"] = 5
            spec.state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        for doc in spec.documents:
            doc.resolved_path.parent.mkdir(parents=True, exist_ok=True)
            doc.resolved_path.write_bytes(b"stub\n")
        for skip in spec.skipped:
            if skip.resolved_path is not None:
                skip.resolved_path.parent.mkdir(parents=True, exist_ok=True)
                skip.resolved_path.write_bytes(b"stub\n")

    # Skipped files of every publisher come from its TOML, not from the pipeline's own answer:
    # a skip entry the pipeline loses must leave an unlisted file behind and fail.
    area = load_elections_instance(inst_copy).area
    for pub in list_applicable_publishers(area, instance_dir=inst_copy):
        raw_load = tomllib.loads(pub.toml_path.read_text(encoding="utf-8")).get("load", {})
        for entry in raw_load.get("skipped", []):
            target = archives[raw_load["archive"]] / entry["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"stub\n")

    return inst_copy, archives


def test_pipeline_plan_adds_all_wahlen_loads_and_leaves_other_datasets_unchanged(
    tmp_path: Path,
    declared_wahlen_loads: Any,
) -> None:
    """just pipeline --plan includes every declared wahlen load in order and changes no other dataset."""
    inst_with, archives = _materialize_synthetic_malente_archives(tmp_path)

    buf_with = io.StringIO()
    res_with = pipeline.run_pipeline(
        inst_with,
        out_dir=tmp_path / "out_with",
        plan_only=True,
        stream=buf_with,
    )
    assert res_with.skipped_datasets == ()

    wahlen_load_steps = [s for s in res_with.steps if s.kind == "load" and s.dataset == "wahlen"]
    wahlen_release_steps = [
        s for s in res_with.steps if s.kind == "release" and s.dataset == "wahlen"
    ]
    assert len(wahlen_load_steps) == declared_wahlen_loads(inst_with) > 0
    assert len(wahlen_release_steps) == 1
    assert wahlen_release_steps[0].repeat_command[:2] == ("just", "wahlen-data-release")
    assert "No release step declared" not in buf_with.getvalue()

    # The sources run in their declared order (80..135).
    planned = [s.name.split(":")[1] for s in wahlen_load_steps]
    assert list(dict.fromkeys(planned)) == [
        "wahlen_bundeswahlleiterin",
        "wahlen_statistik_nord",
        "wahlen_gerda",
        "wahlen_statistische_bibliothek",
        "wahlen_sh",
        "wahlen_kreis_ostholstein",
        "wahlen_kreis_ploen",
        "wahlen_gemeinde_malente",
        "wahlen_bundeswahlleiterin_laender",
    ]

    # Every planned wahlen step parses cleanly against wahlen.cli._build_parser().
    parser = _build_parser()
    for step in res_with.steps:
        if step.dataset == "wahlen":
            assert step.command[2] == "wahlen"
            parser.parse_args(list(step.command[3:]))

    # Missing archive file fails with ArchiveError.
    missing_csv = archives["wahlen_sh"] / "landtag-2022" / "ergebnis-download.csv"
    missing_csv.unlink()
    with pytest.raises(pipeline.ArchiveError, match=r"ergebnis-download\.csv"):
        pipeline.run_pipeline(
            inst_with, out_dir=tmp_path / "out_err", plan_only=True, stream=io.StringIO()
        )
    missing_csv.write_bytes(b"stub\n")

    # Removing elections configuration leaves every other dataset's plan byte-identical.
    shutil.rmtree(inst_with / "elections")
    for path in (inst_with / "sources").glob("wahlen_*.toml"):
        path.unlink()
    inst_toml = (inst_with / "instance.toml").read_text(encoding="utf-8")
    out_lines: list[str] = []
    skip_section = False
    for line in inst_toml.splitlines():
        if line.strip() == "[datasets.wahlen]":
            skip_section = True
            continue
        if skip_section and line.startswith("["):
            skip_section = False
        if not skip_section:
            out_lines.append(line)
    (inst_with / "instance.toml").write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    buf_without = io.StringIO()
    res_without = pipeline.run_pipeline(
        inst_with,
        out_dir=tmp_path / "out_with",
        plan_only=True,
        stream=buf_without,
    )
    assert "No release step declared" not in buf_without.getvalue()
    non_wahlen_with = [
        (s.name, s.command, s.repeat_command) for s in res_with.steps if s.dataset != "wahlen"
    ]
    non_wahlen_without = [(s.name, s.command, s.repeat_command) for s in res_without.steps]
    assert non_wahlen_with == non_wahlen_without


def test_wahlen_dataset_manifest_discovered_by_malenter() -> None:
    """malenter.datasets discovers wahlen with its nine election test archives."""
    reg = datasets.discover_datasets()
    entry = reg.require("wahlen")
    assert entry.order == 50
    assert entry.load.recipe == "wahlen-load"
    assert entry.source.sources_provider == (
        "wahlen.pipeline_sources:collect_wahlen_pipeline_sources"
    )
    assert [ta.env for ta in entry.test_archives] == [
        "ELECTION_FILES_FEDERAL_ARCHIVE",
        "ELECTION_FILES_STATISTIK_NORD_ARCHIVE",
        "ELECTION_FILES_WAHLEN_SH_ARCHIVE",
        "ELECTION_FILES_KREIS_OH_ARCHIVE",
        "ELECTION_FILES_KREIS_PLOEN_ARCHIVE",
        "ELECTION_FILES_MALENTE_ARCHIVE",
        "ELECTION_FILES_GERDA_ARCHIVE",
        "ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE",
        "ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE",
    ]
