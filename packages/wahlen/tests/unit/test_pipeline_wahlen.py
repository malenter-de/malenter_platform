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
from wahlen.cli import _build_parser
from wahlen.instance import load_elections_instance

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"


def test_wahlen_source_tomls_do_not_duplicate_urls_or_sha256_from_elections_sources() -> None:
    """Req. 7: every per-file URL and SHA-256 stays solely in elections/sources.toml."""
    cfg = load_elections_instance(MALENTE_INSTANCE)
    source_files = sorted((MALENTE_INSTANCE / "sources").glob("wahlen_*.toml"))
    assert [p.stem for p in source_files] == [
        "wahlen_bundeswahlleiterin",
        "wahlen_bundeswahlleiterin_laender",
        "wahlen_gemeinde_malente",
        "wahlen_gerda",
        "wahlen_kreis_ostholstein",
        "wahlen_kreis_ploen",
        "wahlen_sh",
        "wahlen_statistik_nord",
        "wahlen_statistische_bibliothek",
    ]

    laender_address = tomllib.loads(
        (MALENTE_INSTANCE / "sources" / "wahlen_bundeswahlleiterin_laender.toml").read_text(
            encoding="utf-8"
        )
    )["address"]
    combined_source_text = "\n".join(p.read_text(encoding="utf-8") for p in source_files)
    expected_loaded_by_archive: dict[str, set[str]] = {}
    expected_companions_by_archive: dict[str, set[str]] = {}
    expected_meta: dict[tuple[str, str], tuple[str, str]] = {}

    for decl in cfg.elections:
        for src in decl.sources:
            assert src.archive is not None
            expected_loaded_by_archive.setdefault(src.archive, set()).add(src.file)
            expected_meta[(src.archive, src.file)] = (
                src.meta.retrieved_on.isoformat(),
                src.meta.publisher,
            )
            # The bundeswahlleiterin_laender manifest records no per-file download URL yet,
            # so only its entries fall back to that publisher's home-page address.
            if not (
                src.archive == "bundeswahlleiterin_laender"
                and src.meta.official_url == laender_address
            ):
                assert src.meta.official_url not in combined_source_text, (
                    f"Per-file URL {src.meta.official_url!r} duplicated in instances/malente/sources/"
                )
            assert src.meta.sha256 not in combined_source_text, (
                f"Per-file SHA-256 {src.meta.sha256!r} duplicated in instances/malente/sources/"
            )
            if src.companion is not None:
                expected_companions_by_archive.setdefault(src.archive, set()).add(src.companion)
            if src.companion_sha256 is not None:
                assert src.companion_sha256 not in combined_source_text, (
                    f"Companion SHA-256 {src.companion_sha256!r} duplicated in sources/"
                )

    actual_loaded_by_archive: dict[str, set[str]] = {}
    actual_skipped_by_archive: dict[str, set[str]] = {}
    for path in source_files:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        assert raw["dataset"] == "wahlen"
        archive_key = raw["load"]["archive"]
        for doc in raw["load"]["documents"]:
            if "fetched_at" in doc:
                rel = doc["path"]
                actual_loaded_by_archive.setdefault(archive_key, set()).add(rel)
                exp_retrieved_on, exp_publisher = expected_meta[(archive_key, rel)]
                assert doc["fetched_at"] == exp_retrieved_on, (
                    f"{path.name}: {rel} fetched_at {doc['fetched_at']!r} != "
                    f"elections/sources.toml retrieved_on {exp_retrieved_on!r}"
                )
                assert raw["publisher"] == exp_publisher, (
                    f"{path.name}: publisher {raw['publisher']!r} != "
                    f"elections/sources.toml publisher {exp_publisher!r} for {rel}"
                )
            elif "skip_reason" in doc:
                actual_skipped_by_archive.setdefault(archive_key, set()).add(doc["path"])

    assert actual_loaded_by_archive == expected_loaded_by_archive
    for archive_key, companions in expected_companions_by_archive.items():
        assert companions <= actual_skipped_by_archive.get(archive_key, set())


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

    # Create stub files for every document declared in sources/*.toml and state JSONs.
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

    # Re-point instance.toml [archives] to the temporary stub archive folders.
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


def test_pipeline_plan_adds_all_wahlen_loads_and_leaves_other_datasets_unchanged(
    tmp_path: Path,
    declared_wahlen_loads: Any,
) -> None:
    """Req. 7: just pipeline --plan includes every declared wahlen load in order and changes no other dataset."""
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

    # The sources run in their declared order, each with every document it declares.
    planned = [s.name.split(":")[1] for s in wahlen_load_steps]
    declared = [
        (
            raw["load"]["order"],
            path.stem,
            sum("fetched_at" in doc for doc in raw["load"]["documents"]),
        )
        for path in (inst_with / "sources").glob("wahlen_*.toml")
        for raw in [tomllib.loads(path.read_text(encoding="utf-8"))]
    ]
    assert planned == [stem for _, stem, count in sorted(declared) for _ in range(count)]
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

    # Remove the wahlen source TOMLs and verify every other dataset's plan is byte-identical.
    for path in (inst_with / "sources").glob("wahlen_*.toml"):
        path.unlink()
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

    # Restore wahlen_sh.toml and verify missing or stray archive file fails with ArchiveError.
    shutil.copy2(
        MALENTE_INSTANCE / "sources" / "wahlen_sh.toml", inst_with / "sources" / "wahlen_sh.toml"
    )
    (archives["wahlen_sh"] / "landtag-2022" / "ergebnis-download.csv").unlink()
    with pytest.raises(pipeline.ArchiveError, match=r"ergebnis-download\.csv"):
        pipeline.run_pipeline(
            inst_with, out_dir=tmp_path / "out_err", plan_only=True, stream=io.StringIO()
        )


def test_wahlen_dataset_manifest_discovered_by_malenter() -> None:
    """malenter.datasets discovers wahlen with its nine election test archives."""
    reg = datasets.discover_datasets()
    entry = reg.require("wahlen")
    assert entry.order == 50
    assert entry.load.recipe == "wahlen-load"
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
