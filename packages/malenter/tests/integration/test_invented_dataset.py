"""End-to-end test of adding an invented dataset following ``docs/monorepo.md``.

Creates a standalone invented dataset package (``pegel``) with its own
``dataset.toml`` manifest and ``malenter.datasets`` entry-point metadata in a
temporary site-packages directory, then exercises discovery, ``--plan``,
``register``, ``load``, ``release``, ``--compare``, ``test-archive`` and
``python -m malenter dataset`` in a fresh Python process with zero changes in
``packages/malenter`` and without ever importing ``pegel`` inside ``malenter``.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import jsonschema
import pytest

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMA_PATH = REPO_ROOT / "spec" / "dataset.schema.json"

_PEGEL_DATASET_TOML = (
    """
id = "pegel"
order = 40

[source]
require_year = true
year_flag = "--year"

[source.kind_year_flags]
gauge_summary = "--summary-year"

[commands.register]
module = "pegel"
subcommand = ["register"]
args = ["--instance", "{instance}"]

[commands.load]
module = "pegel"
subcommand = ["load"]
args = [
  "--instance",
  "{instance}",
  "--source",
  "{source}",
  "{year_flag}",
  "{year}",
  "--fetched-at",
  "{fetched_at}",
  "{file}",
]

[commands.release]
module = "pegel"
subcommand = ["release"]
args = [
  "--instance",
  "{instance}",
  "--out",
  "{out}",
  "--released-by",
  "{released_by}",
]
note_args = ["--note", "{note}"]

[compare]
required = ["readings.csv"]
optional = ["stations.csv"]
when_in_baseline = ["checks.csv"]

[[test_archives]]
env = "PEGEL_ARCHIVE"
archive_keys = ["pegel"]
fixture = "pegel_archive"
""".strip()
    + "\n"
)

_PEGEL_MAIN_PY = (
    """
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _append_event(event: dict[str, object]) -> None:
    log_path = Path(os.environ["PEGEL_LOG_FILE"])
    events = json.loads(log_path.read_text(encoding="utf-8")) if log_path.is_file() else []
    events.append(event)
    log_path.write_text(json.dumps(events), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pegel")
    sub = parser.add_subparsers(dest="cmd", required=True)

    reg = sub.add_parser("register")
    reg.add_argument("--instance", type=Path, required=True)

    ld = sub.add_parser("load")
    ld.add_argument("--instance", type=Path, required=True)
    ld.add_argument("--source", required=True)
    ld.add_argument("--year", "--summary-year", dest="year", type=int, required=True)
    ld.add_argument("--fetched-at", required=True)
    ld.add_argument("file", type=Path)

    rel = sub.add_parser("release")
    rel.add_argument("--instance", type=Path, required=True)
    rel.add_argument("--out", type=Path, required=True)
    rel.add_argument("--released-by", required=True)
    rel.add_argument("--note", default=None)

    args = parser.parse_args(argv)
    if args.cmd == "register":
        _append_event({"cmd": "register", "instance": str(args.instance)})
        print("pegel: created (CC-BY-4.0, daily) — Water level readings")
        return 0
    if args.cmd == "load":
        _append_event(
            {
                "cmd": "load",
                "source": args.source,
                "year": args.year,
                "fetched_at": args.fetched_at,
                "file": args.file.name,
                "flag": "--summary-year" if "--summary-year" in (argv or sys.argv[1:]) else "--year",
            }
        )
        print(f"loaded {args.file.name} ({args.year})")
        return 0
    if args.cmd == "release":
        label = "2026-12-25.1"
        rel_dir = args.out / "pegel" / label
        rel_dir.mkdir(parents=True, exist_ok=True)
        (rel_dir / "readings.csv").write_bytes(b"station,year,cm\\nS1,2024,142\\nS1,2025,155\\n")
        (rel_dir / "stations.csv").write_bytes(b"station,name\\nS1,Seebruecke\\n")
        _append_event(
            {"cmd": "release", "released_by": args.released_by, "note": args.note, "label": label}
        )
        print(f"release {label} (id 1): ok -> {rel_dir}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
""".strip()
    + "\n"
)


def _create_invented_dataset_package(site_dir: Path) -> Path:
    """Install an invented ``pegel`` package + dist-info entry point into ``site_dir``."""
    pkg_dir = site_dir / "pegel"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "__init__.py").write_text(
        '"""Invented water-level dataset package for pipeline extensibility testing."""\n',
        encoding="utf-8",
    )
    manifest_path = pkg_dir / "dataset.toml"
    manifest_path.write_text(_PEGEL_DATASET_TOML, encoding="utf-8")
    (pkg_dir / "__main__.py").write_text(_PEGEL_MAIN_PY, encoding="utf-8")

    dist_info = site_dir / "pegel-0.1.0.dist-info"
    dist_info.mkdir(parents=True)
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: pegel\nVersion: 0.1.0\n",
        encoding="utf-8",
    )
    (dist_info / "entry_points.txt").write_text(
        "[malenter.datasets]\npegel = pegel\n",
        encoding="utf-8",
    )
    return manifest_path


def test_invented_dataset_registers_loads_and_releases_without_touching_malenter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Following docs/monorepo.md, an invented dataset works end-to-end with zero malenter edits."""
    site_dir = tmp_path / "site_packages"
    manifest_path = _create_invented_dataset_package(site_dir)

    # Validate the invented manifest against the contract schema in spec/dataset.schema.json.
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    raw_manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(raw_manifest)) == []

    # Build a synthetic instance containing ONLY the invented dataset.
    archive_root = tmp_path / "datasets"
    pegel_archive = archive_root / "DEMO" / "PEGEL"
    (pegel_archive / "2024").mkdir(parents=True)
    (pegel_archive / "2024" / "daily_2024.csv").write_text("day,cm\n1,142\n", encoding="utf-8")
    (pegel_archive / "2025").mkdir(parents=True)
    (pegel_archive / "2025" / "summary_2025.csv").write_text("day,cm\n1,155\n", encoding="utf-8")

    inst_dir = tmp_path / "instances" / "demo"
    sources_dir = inst_dir / "sources"
    sources_dir.mkdir(parents=True)
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        f'[archives]\ndatasets = "{archive_root}"\npegel = "{pegel_archive}"\n\n'
        '[datasets.pegel]\ntitle = "Water levels"\ndescription = "Daily levels."\n'
        'licence = "CC-BY-4.0"\ncadence = "daily"\n',
        encoding="utf-8",
    )
    (sources_dir / "pegel_readings.toml").write_text(
        'id = "demo_pegel"\ndataset = "pegel"\ntitle = "Water levels"\n'
        'publisher = "Gauge Office"\naddress = "https://example.invalid"\n\n'
        '[load]\narchive = "pegel"\norder = 10\n\n'
        '[[load.documents]]\npath = "2024/daily_2024.csv"\nkind = "daily"\n'
        'year = 2024\nfetched_at = "2026-12-25"\n\n'
        '[[load.documents]]\npath = "2025/summary_2025.csv"\nkind = "gauge_summary"\n'
        'year = 2025\nfetched_at = "2026-12-25"\n',
        encoding="utf-8",
    )

    # Seed an identical baseline for --compare verification.
    baseline_dir = tmp_path / "baseline" / "pegel" / "2026-12-24.1"
    baseline_dir.mkdir(parents=True)
    (baseline_dir / "readings.csv").write_bytes(b"station,year,cm\nS1,2024,142\nS1,2025,155\n")
    (baseline_dir / "stations.csv").write_bytes(b"station,name\nS1,Seebruecke\n")

    out_dir = tmp_path / "out"
    log_file = tmp_path / "pegel_events.json"

    monkeypatch.setenv("PYTHONPATH", str(site_dir))
    monkeypatch.setenv("PEGEL_LOG_FILE", str(log_file))

    # Run discovery, --plan, full execution (real child processes for pegel's register/load/release),
    # --compare, test-archive env/fixture resolution, and `malenter dataset` in a fresh interpreter.
    driver = f"""
import io, json, sys
from pathlib import Path
from malenter import __main__ as cli
from malenter import _archive_plugin, datasets, pipeline

inst_dir = Path({str(inst_dir)!r})
out_dir = Path({str(out_dir)!r})
baseline_root = Path({str(tmp_path / "baseline")!r})

reg = datasets.discover_datasets()
assert "pegel" in reg.ids(), reg.ids()
assert "pegel_archive" in _archive_plugin.archive_fixtures()
assert "pegel" not in sys.modules

plan_buf = io.StringIO()
plan_res = pipeline.run_pipeline(inst_dir, out_dir=out_dir, plan_only=True, stream=plan_buf)
assert plan_res.skipped_datasets == ()
assert [s.name for s in plan_res.steps] == [
    "db-migrate",
    "register",
    "load:pegel_readings:daily_2024.csv",
    "load:pegel_readings:summary_2025.csv",
    "release:pegel",
]

# Execute every pegel step via the real subprocess_runner; stub only db-migrate (no DB in sandbox).
def runner(step):
    if step.kind == "migrate":
        return pipeline.CommandResult(returncode=0, stdout="migrated\\n")
    return pipeline.subprocess_runner(step)

run_buf = io.StringIO()
run_res = pipeline.run_pipeline(
    inst_dir,
    out_dir=out_dir,
    released_by="Test Operator",
    note="First pegel release",
    compare_items=[str(baseline_root)],
    runner=runner,
    stream=run_buf,
)
assert run_res.skipped_datasets == ()
assert run_res.release_labels == {{"pegel": "2026-12-25.1"}}
assert run_res.comparisons_passed
assert len(run_res.comparisons) == 2

# Verify test-archive resolves PEGEL_ARCHIVE from the invented dataset's manifest.
pegel_only_reg = datasets.build_registry([reg.require("pegel")])
arch_env = pipeline.resolve_test_archive_env(inst_dir, registry=pegel_only_reg)
assert arch_env == {{"PEGEL_ARCHIVE": str(Path({str(pegel_archive)!r}))}}

# Verify `python -m malenter dataset pegel register` dispatches to pegel's CLI directly.
assert cli.main(["dataset", "pegel", "register", "--instance", str(inst_dir)]) == 0

# Core process must NEVER have imported pegel at any point.
assert "pegel" not in sys.modules
print(json.dumps({{"plan": plan_buf.getvalue(), "labels": dict(run_res.release_labels)}}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", driver],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    lines = proc.stdout.splitlines()
    assert lines[0] == "pegel: created (CC-BY-4.0, daily) — Water level readings"
    result = json.loads(lines[-1])
    assert result["labels"] == {"pegel": "2026-12-25.1"}
    assert "just dataset pegel register" in result["plan"]
    assert "just dataset pegel load" in result["plan"]
    assert "--year 2024" in result["plan"]
    assert "--summary-year 2025" in result["plan"]
    assert "just dataset pegel release" in result["plan"]

    # Verify the actual child processes ran register, both loads, release, and direct CLI register.
    events = json.loads(log_file.read_text(encoding="utf-8"))
    assert events == [
        {"cmd": "register", "instance": str(inst_dir)},
        {
            "cmd": "load",
            "source": "pegel_readings",
            "year": 2024,
            "fetched_at": "2026-12-25",
            "file": "daily_2024.csv",
            "flag": "--year",
        },
        {
            "cmd": "load",
            "source": "pegel_readings",
            "year": 2025,
            "fetched_at": "2026-12-25",
            "file": "summary_2025.csv",
            "flag": "--summary-year",
        },
        {
            "cmd": "release",
            "released_by": "Test Operator",
            "note": "First pegel release",
            "label": "2026-12-25.1",
        },
        {"cmd": "register", "instance": str(inst_dir)},
    ]
