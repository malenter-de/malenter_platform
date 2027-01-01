"""Unit tests for ``malenter.pipeline`` using command stand-ins.

Verifies order, stop on first failure with document name and repeat command,
``--plan`` dry-run isolation, archive completeness in both directions (listed
document absent from archive, archived document absent from list), byte-by-byte
``--compare``, and ``test-archive`` environment validation.
"""

from __future__ import annotations

import ast
import importlib
import io
import json
import re
import shlex
import tomllib
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest

from malenter import __main__ as malenter_cli
from malenter import config as malenter_config
from malenter import datasets, pipeline
from malenter.cli import build_dataset_parser

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


@dataclass
class _FixtureSetup:
    instance_dir: Path
    archive_root: Path
    budget_dir: Path
    population_dir: Path
    population_history_dir: Path
    stats_dir: Path
    out_dir: Path


def _build_synthetic_instance(tmp_path: Path) -> _FixtureSetup:
    """Create a complete synthetic instance + archives with all three datasets."""
    archive_root = tmp_path / "datasets"
    budget_root = archive_root / "DEMO" / "BUDGET"
    budget_dir = budget_root / "2026-12-16"
    population_dir = archive_root / "DEMO" / "POPULATION"
    population_history_dir = archive_root / "DEMO" / "POPULATION_HISTORY"
    stats_dir = archive_root / "DEMO" / "STATS"
    federal_dir = archive_root / "DEMO" / "FEDERAL"
    sn_dir = archive_root / "DEMO" / "STATISTIK_NORD"
    wsh_dir = archive_root / "DEMO" / "WAHLEN_SH"
    koh_dir = archive_root / "DEMO" / "KREIS_OH"
    kpl_dir = archive_root / "DEMO" / "KREIS_PLOEN"
    mal_dir = archive_root / "DEMO" / "MALENTE"
    gerda_dir = archive_root / "DEMO" / "GERDA"
    sb_dir = archive_root / "DEMO" / "STATISTISCHE_BIBLIOTHEK"
    bwl_laender_dir = archive_root / "DEMO" / "BUNDESWAHLLEITERIN_LAENDER"
    for d in (
        federal_dir,
        sn_dir,
        wsh_dir,
        koh_dir,
        kpl_dir,
        mal_dir,
        gerda_dir,
        sb_dir,
        bwl_laender_dir,
    ):
        d.mkdir(parents=True, exist_ok=True)

    for path in (
        budget_dir / "Plans" / "plan_2024.pdf",
        budget_dir / "Plans" / "plan_2025.pdf",
        budget_dir / "Supplements" / "supplement_2025.pdf",
        budget_dir / "Accounts" / "accounts_2024.pdf",
        budget_dir / "Notices" / "notice_only.pdf",
        population_dir / "2024-12-31" / "pop_2024.xlsx",
        population_dir / "2025-12-31" / "pop_2025.xlsx",
        population_history_dir / "2000-2025" / "series.csv",
        stats_dir / "2024" / "debt_2024.xlsx",
        stats_dir / "2024" / "notes.pdf",
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic\n")

    # Catalogue metadata files at archive root must be ignored by archive completeness.
    for folder in (budget_root, population_dir, population_history_dir, stats_dir):
        (folder / "manifest.yaml").write_text("schema: 2\n", encoding="utf-8")
        (folder / "SHA256SUMS").write_text("", encoding="utf-8")

    instance_dir = tmp_path / "instances" / "demo"
    sources_dir = instance_dir / "sources"
    sources_dir.mkdir(parents=True)

    (instance_dir / "instance.toml").write_text(
        f"""
state = "SH"
root_levels = ["Gesamtbudget"]

[area]
ars = "990550028028"
name = "Musterstadt"
level = "municipality"

[archives]
datasets = "{archive_root}"
budget = "{budget_root}"
budget_pdf_archive = "{budget_dir}"
population = "{population_dir}"
population_history = "{population_history_dir}"
stats = "{stats_dir}"
bundeswahlleiterin = "{federal_dir}"
statistik_nord = "{sn_dir}"
wahlen_sh = "{wsh_dir}"
kreis_oh = "{koh_dir}"
kreis_ploen = "{kpl_dir}"
malente_de = "{mal_dir}"
gerda = "{gerda_dir}"
statistische_bibliothek = "{sb_dir}"
bundeswahlleiterin_laender = "{bwl_laender_dir}"

[datasets.haushalt]
title = "Budget Musterstadt"
description = "Budget plans."
licence = "CC-BY-4.0"
cadence = "yearly"

[datasets.bevoelkerung]
title = "Population Musterstadt"
description = "Population figures."
licence = "DL-DE-BY-2.0"
cadence = "yearly"

[datasets.finanzstatistik]
title = "Finance stats Musterstadt"
description = "Official statistics."
licence = "DL-DE-BY-2.0"
cadence = "yearly"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    # Checked-in transcription CSV in the instance directory.
    (sources_dir / "stats_transcription.csv").write_text("year,val\n2020,1\n", encoding="utf-8")

    (sources_dir / "budget_documents.toml").write_text(
        """
id = "demo_budget"
dataset = "haushalt"
title = "Budget Musterstadt"
publisher = "Stadt Musterstadt"
address = "https://example.invalid"

[load]
archive = "budget"
order = 10
from_state = true
""".strip()
        + "\n",
        encoding="utf-8",
    )

    # Deliberately out of order in JSON to prove sorting follows `order`.
    budget_state = {
        "source": "demo_budget",
        "checked": "2026-12-16T12:00:00+00:00",
        "documents": [
            {
                "url": "https://example.invalid/Accounts/accounts_2024.pdf",
                "title": "",
                "found_on": "https://example.invalid",
                "kind": "annual_accounts",
                "year": 2024,
                "bytes": 10,
                "last_modified": None,
                "etag": None,
                "archive_path": "2026-12-16/Accounts/accounts_2024.pdf",
                "fetched_at": "2026-12-16",
                "order": 4,
            },
            {
                "url": "https://example.invalid/Supplements/supplement_2025.pdf",
                "title": "",
                "found_on": "https://example.invalid",
                "kind": "supplementary_budget",
                "year": 2025,
                "bytes": 10,
                "last_modified": None,
                "etag": None,
                "archive_path": "2026-12-16/Supplements/supplement_2025.pdf",
                "fetched_at": "2026-12-16",
                "order": 3,
            },
            {
                "url": "https://example.invalid/Notices/notice_only.pdf",
                "title": "Public notice",
                "found_on": "https://example.invalid",
                "kind": "budget_statute",
                "year": 2025,
                "bytes": 10,
                "last_modified": None,
                "etag": None,
                "archive_path": "2026-12-16/Notices/notice_only.pdf",
                "skip_reason": "Notice only, carries no budget tables.",
            },
            {
                "url": "https://example.invalid/Plans/plan_2025.pdf",
                "title": "",
                "found_on": "https://example.invalid",
                "kind": "budget_plan",
                "year": 2025,
                "bytes": 10,
                "last_modified": None,
                "etag": None,
                "archive_path": "2026-12-16/Plans/plan_2025.pdf",
                "fetched_at": "2026-12-16",
                "order": 2,
            },
            {
                "url": "https://example.invalid/Plans/plan_2024.pdf",
                "title": "",
                "found_on": "https://example.invalid",
                "kind": "budget_plan",
                "year": 2024,
                "bytes": 10,
                "last_modified": None,
                "etag": None,
                "archive_path": "2026-12-16/Plans/plan_2024.pdf",
                "fetched_at": "2026-12-16",
                "order": 1,
            },
        ],
    }
    (sources_dir / "budget_documents.state.json").write_text(
        json.dumps(budget_state, indent=2) + "\n", encoding="utf-8"
    )

    (sources_dir / "population.toml").write_text(
        """
id = "demo_population"
dataset = "bevoelkerung"
title = "Population"
publisher = "Stats Office"
address = "https://example.invalid"

[load]
archive = "population"
order = 20

[[load.documents]]
path = "2024-12-31/pop_2024.xlsx"
fetched_at = "2026-12-17"

[[load.documents]]
path = "2025-12-31/pop_2025.xlsx"
fetched_at = "2026-12-17"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    (sources_dir / "population_history.toml").write_text(
        """
id = "demo_population_history"
dataset = "bevoelkerung"
title = "Population History"
publisher = "Stats Office"
address = "https://example.invalid"

[load]
archive = "population_history"
order = 30

[[load.documents]]
path = "2000-2025/series.csv"
fetched_at = "2026-12-22"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    (sources_dir / "finance_stats.toml").write_text(
        """
id = "demo_stats"
dataset = "finanzstatistik"
title = "Debt"
publisher = "Stats Office"
address = "https://example.invalid"

[load]
archive = "stats"
order = 40

[[load.documents]]
instance_path = "sources/stats_transcription.csv"
fetched_at = "2026-12-18"

[[load.documents]]
path = "2024/debt_2024.xlsx"
fetched_at = "2026-12-18"

[[load.documents]]
path = "2024/notes.pdf"
skip_reason = "Explanatory notes PDF; not a data table."
""".strip()
        + "\n",
        encoding="utf-8",
    )

    return _FixtureSetup(
        instance_dir=instance_dir,
        archive_root=archive_root,
        budget_dir=budget_dir,
        population_dir=population_dir,
        population_history_dir=population_history_dir,
        stats_dir=stats_dir,
        out_dir=tmp_path / "out",
    )


def _make_standin_runner(
    out_dir: Path,
    *,
    labels: dict[str, str] | None = None,
    fail_on_step: str | None = None,
    payloads: dict[str, dict[str, bytes]] | None = None,
) -> tuple[list[pipeline.PipelineStep], pipeline.StepRunner]:
    """Build a stand-in command runner recording steps and writing minimal release files."""
    recorded: list[pipeline.PipelineStep] = []
    release_labels = labels or {
        "haushalt": "2026-12-23.2",
        "bevoelkerung": "2026-12-23.2",
        "finanzstatistik": "2026-12-23.2",
    }
    release_files = payloads or {
        "haushalt": {
            "amounts.csv": b"ars,plan_year,amount_eur\n990550028028,2024,100\n",
            "units.csv": b"plan_year,slug\n2024,gesamtbudget\n",
        },
        "bevoelkerung": {
            "population.csv": b"ars,reference_date,residents\n990550028028,2024-12-31,1000\n",
        },
        "finanzstatistik": {
            "indicators.csv": b"ars,fiscal_year,indicator,value\n990550028028,2024,debt_core_total,500.00\n",
        },
    }

    def runner(step: pipeline.PipelineStep) -> pipeline.CommandResult:
        recorded.append(step)
        if fail_on_step is not None and step.name == fail_on_step:
            return pipeline.CommandResult(
                returncode=1, stderr=f"simulated failure in {step.name}\n"
            )
        if step.kind == "release" and step.dataset is not None:
            label = release_labels[step.dataset]
            rel_dir = out_dir / step.dataset / label
            rel_dir.mkdir(parents=True, exist_ok=True)
            for fname, content in release_files[step.dataset].items():
                (rel_dir / fname).write_bytes(content)
            if step.dataset == "haushalt":
                summary_line = f"release {label} (id 1): 4 of 4 plan(s) released -> {rel_dir}\n"
            else:
                summary_line = f"release {label} (id 1): ok -> {rel_dir}\n"
            return pipeline.CommandResult(returncode=0, stdout=summary_line)
        return pipeline.CommandResult(returncode=0, stdout=f"ok: {step.name}\n")

    return recorded, runner


def test_pipeline_runs_steps_in_declared_order_with_standin_commands(tmp_path: Path) -> None:
    """Every step runs in exact declared order and resolves release labels into freeze and proof."""
    setup = _build_synthetic_instance(tmp_path)
    recorded, runner = _make_standin_runner(setup.out_dir)
    buf = io.StringIO()

    result = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        note="Rebuild test",
        runner=runner,
        stream=buf,
    )

    names = [step.name for step in recorded]
    assert names == [
        "db-migrate",
        "register",
        "load:budget_documents:plan_2024.pdf",
        "load:budget_documents:plan_2025.pdf",
        "load:budget_documents:supplement_2025.pdf",
        "load:budget_documents:accounts_2024.pdf",
        "load:population:pop_2024.xlsx",
        "load:population:pop_2025.xlsx",
        "load:population_history:series.csv",
        "load:finance_stats:stats_transcription.csv",
        "load:finance_stats:debt_2024.xlsx",
        "release:bevoelkerung",
        "freeze:bevoelkerung",
        "release:haushalt",
        "freeze:haushalt",
        "proof:haushalt",
        "release:finanzstatistik",
        "freeze:finanzstatistik",
    ]
    assert result.release_labels == {
        "haushalt": "2026-12-23.2",
        "bevoelkerung": "2026-12-23.2",
        "finanzstatistik": "2026-12-23.2",
    }

    # Annual accounts passes --fiscal-year; plans and supplements pass --plan-year.
    by_name = {step.name: step for step in recorded}
    assert "--plan-year" in by_name["load:budget_documents:plan_2024.pdf"].command
    assert "--fiscal-year" in by_name["load:budget_documents:accounts_2024.pdf"].command

    # Release label was substituted into freeze and proof commands (no leftover <label>).
    for step_name in (
        "freeze:haushalt",
        "proof:haushalt",
        "freeze:bevoelkerung",
        "freeze:finanzstatistik",
    ):
        assert "<label>" not in " ".join(by_name[step_name].command)
        assert "2026-12-23.2" in " ".join(by_name[step_name].command)

    # Skipped documents were never scheduled for load.
    assert not any("notice_only.pdf" in name or "notes.pdf" in name for name in names)


def test_pipeline_stops_at_first_failure_naming_document_and_repeat_command(tmp_path: Path) -> None:
    """First non-zero exit halts execution immediately and names the document and repeat command."""
    setup = _build_synthetic_instance(tmp_path)
    recorded, runner = _make_standin_runner(
        setup.out_dir,
        fail_on_step="load:budget_documents:plan_2025.pdf",
    )

    with pytest.raises(pipeline.PipelineFailure) as exc_info:
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            released_by="Test Operator",
            runner=runner,
            stream=io.StringIO(),
        )

    assert [step.name for step in recorded] == [
        "db-migrate",
        "register",
        "load:budget_documents:plan_2024.pdf",
        "load:budget_documents:plan_2025.pdf",
    ]
    message = str(exc_info.value)
    assert "plan_2025.pdf" in message
    assert "Repeat with: just budget-load" in message
    assert "--plan-year 2025" in message
    assert "simulated failure" in message


def test_pipeline_plan_prints_steps_and_changes_nothing(tmp_path: Path) -> None:
    """--plan executes zero commands, creates no files, and lists steps and skipped documents."""
    setup = _build_synthetic_instance(tmp_path)
    recorded, runner = _make_standin_runner(setup.out_dir)
    buf = io.StringIO()

    result = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        plan_only=True,
        runner=runner,
        stream=buf,
    )

    assert recorded == []
    assert result.executed == ()
    assert not setup.out_dir.exists()
    output = buf.getvalue()
    assert "Pipeline plan (18 steps):" in output
    assert "just db-migrate" in output
    assert "just budget-load" in output
    assert "just budget-proof" in output
    assert "Skipped on purpose (2 documents):" in output
    assert "notice_only.pdf" in output
    assert "notes.pdf" in output


def test_pipeline_rejects_listed_document_absent_from_archive(tmp_path: Path) -> None:
    """A listed document missing on disk fails before any command runs."""
    setup = _build_synthetic_instance(tmp_path)
    missing_pdf = setup.budget_dir / "Plans" / "plan_2025.pdf"
    missing_pdf.unlink()
    recorded, runner = _make_standin_runner(setup.out_dir)

    with pytest.raises(pipeline.ArchiveError, match="absent from archive") as exc_info:
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            released_by="Test Operator",
            runner=runner,
            stream=io.StringIO(),
        )

    assert recorded == []
    assert "plan_2025.pdf" in str(exc_info.value)


def test_pipeline_rejects_archived_document_absent_from_list(tmp_path: Path) -> None:
    """An archived file not mentioned in any source list fails before any command runs."""
    setup = _build_synthetic_instance(tmp_path)
    extra_pdf = setup.budget_dir / "Plans" / "surprise_2027.pdf"
    extra_pdf.write_bytes(b"unlisted\n")
    recorded, runner = _make_standin_runner(setup.out_dir)

    with pytest.raises(pipeline.ArchiveError, match="absent from the instance list") as exc_info:
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            released_by="Test Operator",
            runner=runner,
            stream=io.StringIO(),
        )

    assert recorded == []
    assert "Plans/surprise_2027.pdf" in str(exc_info.value)
    assert "budget_documents.state.json" in str(exc_info.value)


def test_pipeline_compare_passes_when_byte_identical_and_excludes_new_release(
    tmp_path: Path,
) -> None:
    """--compare passes on identical bytes even when --out and --compare point to the same root."""
    setup = _build_synthetic_instance(tmp_path)
    # Seed an earlier release (from an earlier day so it does not collide with today's .1).
    baseline_files = {
        "haushalt": {
            "2026-12-22.1": {
                "amounts.csv": b"ars,plan_year,amount_eur\n990550028028,2024,100\n",
                "units.csv": b"plan_year,slug\n2024,gesamtbudget\n",
            }
        },
        "bevoelkerung": {
            "2026-12-22.1": {
                "population.csv": b"ars,reference_date,residents\n990550028028,2024-12-31,1000\n",
            }
        },
        "finanzstatistik": {
            "2026-12-22.1": {
                "indicators.csv": b"ars,fiscal_year,indicator,value\n990550028028,2024,debt_core_total,500.00\n",
            }
        },
    }
    for dataset, versions in baseline_files.items():
        for label, files in versions.items():
            target = setup.out_dir / dataset / label
            target.mkdir(parents=True, exist_ok=True)
            for fname, content in files.items():
                (target / fname).write_bytes(content)

    _, runner = _make_standin_runner(setup.out_dir)
    buf = io.StringIO()
    result = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        compare_items=[str(setup.out_dir)],
        runner=runner,
        stream=buf,
    )

    assert result.comparisons_passed
    assert len(result.comparisons) == 4
    assert all(c.baseline_path != c.current_path for c in result.comparisons)
    assert "compare haushalt/amounts.csv: identical" in buf.getvalue()
    assert "compare bevoelkerung/population.csv: identical" in buf.getvalue()
    assert "compare finanzstatistik/indicators.csv: identical" in buf.getvalue()


def test_pipeline_compare_names_first_byte_and_line_difference(tmp_path: Path) -> None:
    """A single differing byte fails comparison and names file, line number, byte offset and lines."""
    setup = _build_synthetic_instance(tmp_path)
    baseline_root = tmp_path / "baseline"
    (baseline_root / "haushalt" / "2026-12-23.1").mkdir(parents=True)
    (baseline_root / "haushalt" / "2026-12-23.1" / "amounts.csv").write_bytes(
        b"ars,plan_year,amount_eur\n990550028028,2024,100\n990550028028,2025,200\n"
    )
    (baseline_root / "haushalt" / "2026-12-23.1" / "units.csv").write_bytes(
        b"plan_year,slug\n2024,gesamtbudget\n"
    )
    (baseline_root / "bevoelkerung" / "2026-12-22.1").mkdir(parents=True)
    (baseline_root / "bevoelkerung" / "2026-12-22.1" / "population.csv").write_bytes(
        b"ars,reference_date,residents\n990550028028,2024-12-31,1000\n"
    )
    (baseline_root / "finanzstatistik" / "2026-12-23.1").mkdir(parents=True)
    (baseline_root / "finanzstatistik" / "2026-12-23.1" / "indicators.csv").write_bytes(
        b"ars,fiscal_year,indicator,value\n990550028028,2024,debt_core_total,500.00\n"
    )

    _, runner = _make_standin_runner(
        setup.out_dir,
        payloads={
            "haushalt": {
                "amounts.csv": b"ars,plan_year,amount_eur\n990550028028,2024,100\n990550028028,2025,201\n",
                "units.csv": b"plan_year,slug\n2024,gesamtbudget\n",
            },
            "bevoelkerung": {
                "population.csv": b"ars,reference_date,residents\n990550028028,2024-12-31,1000\n",
            },
            "finanzstatistik": {
                "indicators.csv": b"ars,fiscal_year,indicator,value\n990550028028,2024,debt_core_total,500.00\n",
            },
        },
    )
    buf = io.StringIO()
    result = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        compare_items=[str(baseline_root)],
        runner=runner,
        stream=buf,
    )

    assert not result.comparisons_passed
    amounts_cmp = next(c for c in result.comparisons if c.filename == "amounts.csv")
    assert not amounts_cmp.identical
    assert amounts_cmp.difference is not None
    assert amounts_cmp.difference.line_no == 3
    assert amounts_cmp.difference.baseline_line == "990550028028,2025,200"
    assert amounts_cmp.difference.current_line == "990550028028,2025,201"
    output = buf.getvalue()
    assert "DIFFERS at line 3" in output
    assert "990550028028,2025,200" in output
    assert "990550028028,2025,201" in output


def test_test_archive_env_fails_red_when_archive_missing(tmp_path: Path) -> None:
    """resolve_test_archive_env exports default folders and raises ArchiveError if any is absent."""
    setup = _build_synthetic_instance(tmp_path)
    env = pipeline.resolve_test_archive_env(setup.instance_dir)
    assert env == {
        "BUDGET_PDF_ARCHIVE": str(setup.budget_dir),
        "POPULATION_ARCHIVE": str(setup.population_dir),
        "POPULATION_HISTORY_ARCHIVE": str(setup.population_history_dir),
        "FINANZSTATISTIK_ARCHIVE": str(setup.archive_root),
        "ELECTION_FILES_FEDERAL_ARCHIVE": str(setup.archive_root / "DEMO" / "FEDERAL"),
        "ELECTION_FILES_STATISTIK_NORD_ARCHIVE": str(
            setup.archive_root / "DEMO" / "STATISTIK_NORD"
        ),
        "ELECTION_FILES_WAHLEN_SH_ARCHIVE": str(setup.archive_root / "DEMO" / "WAHLEN_SH"),
        "ELECTION_FILES_KREIS_OH_ARCHIVE": str(setup.archive_root / "DEMO" / "KREIS_OH"),
        "ELECTION_FILES_KREIS_PLOEN_ARCHIVE": str(setup.archive_root / "DEMO" / "KREIS_PLOEN"),
        "ELECTION_FILES_MALENTE_ARCHIVE": str(setup.archive_root / "DEMO" / "MALENTE"),
        "ELECTION_FILES_GERDA_ARCHIVE": str(setup.archive_root / "DEMO" / "GERDA"),
        "ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE": str(
            setup.archive_root / "DEMO" / "STATISTISCHE_BIBLIOTHEK"
        ),
        "ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE": str(
            setup.archive_root / "DEMO" / "BUNDESWAHLLEITERIN_LAENDER"
        ),
    }

    # Explicit override to a missing path fails red (ArchiveError, never a skip).
    with pytest.raises(pipeline.ArchiveError, match="BUDGET_PDF_ARCHIVE"):
        pipeline.resolve_test_archive_env(
            setup.instance_dir,
            environ={"BUDGET_PDF_ARCHIVE": str(tmp_path / "missing_archive")},
        )

    # CLI test-archive returns exit code 1 when an archive is missing.
    captured_env: dict[str, str] = {}

    def fake_runner(cmd: object, run_env: object) -> int:
        assert isinstance(run_env, dict)
        captured_env.update(run_env)
        return 0

    exit_ok = pipeline.run_test_archive(
        setup.instance_dir,
        environ={},
        runner=fake_runner,
    )
    assert exit_ok == 0
    assert captured_env["BUDGET_PDF_ARCHIVE"] == str(setup.budget_dir)


def test_cli_plan_succeeds_without_database_url_and_missing_archive_exits_one(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI --plan needs no MALENTER_DATABASE_URL; test-archive exits 1 on a missing archive."""
    setup = _build_synthetic_instance(tmp_path)
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)

    code = malenter_cli.main(["pipeline", "--instance", str(setup.instance_dir), "--plan"])
    assert code == 0
    assert "Pipeline plan (18 steps):" in capsys.readouterr().out

    # Without --plan, missing MALENTER_DATABASE_URL returns config error code 2.
    code_no_db = malenter_cli.main(
        ["pipeline", "--instance", str(setup.instance_dir), "--released-by", "Op"]
    )
    assert code_no_db == 2
    assert "MALENTER_DATABASE_URL" in capsys.readouterr().err

    # test-archive with missing override fails red with exit 1.
    monkeypatch.setenv("BUDGET_PDF_ARCHIVE", str(tmp_path / "does_not_exist"))
    code_missing = malenter_cli.main(["test-archive", "--instance", str(setup.instance_dir)])
    assert code_missing == 1
    assert "BUDGET_PDF_ARCHIVE" in capsys.readouterr().err


def test_real_instance_load_configuration_parses_completely() -> None:
    """Every instance under instances/ declares valid [archives] and complete source load lists."""
    instance_dir = pipeline.discover_archive_instance(REPO_ROOT / "instances")
    archives = pipeline.load_instance_archives(instance_dir)
    sources = pipeline.load_pipeline_sources(instance_dir, archives)

    # Every local source TOML under sources/ is loaded; datasets declaring sources_provider
    # may additionally contribute shared catalogue sources. All load in unique positive order.
    expected_stems = {p.stem for p in (instance_dir / "sources").glob("*.toml")}
    loaded_stems = {spec.stem for spec in sources}
    assert sources
    assert expected_stems <= loaded_stems
    provider_datasets = {
        e.id for e in datasets.discover_datasets().entries if e.source.sources_provider is not None
    }
    assert all(
        spec.dataset in provider_datasets for spec in sources if spec.stem not in expected_stems
    )
    assert [spec.order for spec in sources] == sorted(spec.order for spec in sources)
    assert len({spec.order for spec in sources}) == len(sources)
    assert all(spec.documents for spec in sources)

    steps = pipeline.build_steps(
        instance_dir,
        sources,
        archives,
        out_dir=Path("_workspace/release"),
        released_by="Test",
    )
    step_kinds = [step.kind for step in steps]
    assert step_kinds[:2] == ["migrate", "register"]
    # Budget release -> freeze -> proof ordering is preserved.
    release_idx = next(i for i, s in enumerate(steps) if s.name == "release:haushalt")
    freeze_idx = next(i for i, s in enumerate(steps) if s.name == "freeze:haushalt")
    proof_idx = next(i for i, s in enumerate(steps) if s.name == "proof:haushalt")
    assert release_idx < freeze_idx < proof_idx


def test_archive_root_and_override_retarget_archive_folders(tmp_path: Path) -> None:
    """--archive-root rebases archive paths under datasets and --archive overrides individual keys."""
    setup = _build_synthetic_instance(tmp_path)
    moved_root = tmp_path / "relocated"
    defaults = pipeline.load_instance_archives(setup.instance_dir)
    custom_stats = tmp_path / "custom_stats"

    resolved = pipeline.resolve_archives(
        defaults,
        archive_root=moved_root,
        overrides=pipeline.parse_archive_overrides([f"stats={custom_stats}"]),
    )

    assert resolved["datasets"] == moved_root
    assert resolved["budget"] == moved_root / "DEMO" / "BUDGET"
    assert resolved["budget_pdf_archive"] == moved_root / "DEMO" / "BUDGET" / "2026-12-16"
    assert resolved["population"] == moved_root / "DEMO" / "POPULATION"
    assert resolved["stats"] == custom_stats


def test_pipeline_rejects_contradictory_and_traversal_load_entries(tmp_path: Path) -> None:
    """Malformed entries (both skip_reason and fetched_at, or path traversal) fail validation."""
    setup = _build_synthetic_instance(tmp_path)
    state_path = setup.instance_dir / "sources" / "budget_documents.state.json"
    raw = json.loads(state_path.read_text(encoding="utf-8"))

    # Contradictory: skip_reason alongside fetched_at.
    raw["documents"][2]["fetched_at"] = "2026-12-16"
    state_path.write_text(json.dumps(raw), encoding="utf-8")
    archives = pipeline.load_instance_archives(setup.instance_dir)
    with pytest.raises(pipeline.InstanceConfigError, match="skip_reason"):
        pipeline.load_pipeline_sources(setup.instance_dir, archives)

    # Path traversal outside archive root.
    raw["documents"][2].pop("fetched_at")
    raw["documents"][2]["archive_path"] = "../escape.pdf"
    state_path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(pipeline.InstanceConfigError, match="relative path"):
        pipeline.load_pipeline_sources(setup.instance_dir, archives)


def test_pipeline_rejects_missing_skipped_document_in_archive(tmp_path: Path) -> None:
    """A skipped document whose archive_path is absent from disk fails archive validation."""
    setup = _build_synthetic_instance(tmp_path)
    (setup.budget_dir / "Notices" / "notice_only.pdf").unlink()

    with pytest.raises(pipeline.ArchiveError, match=r"notice_only\.pdf"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            plan_only=True,
            stream=io.StringIO(),
        )


def test_pipeline_compare_accepts_explicit_per_dataset_folders(tmp_path: Path) -> None:
    """--compare supports repeatable dataset=folder pairs pinning exact baseline labels."""
    setup = _build_synthetic_instance(tmp_path)
    b_hh = tmp_path / "base_hh"
    b_pop = tmp_path / "base_pop"
    b_fs = tmp_path / "base_fs"
    for d in (b_hh, b_pop, b_fs):
        d.mkdir()
    (b_hh / "amounts.csv").write_bytes(b"ars,plan_year,amount_eur\n990550028028,2024,100\n")
    (b_hh / "units.csv").write_bytes(b"plan_year,slug\n2024,gesamtbudget\n")
    (b_pop / "population.csv").write_bytes(
        b"ars,reference_date,residents\n990550028028,2024-12-31,1000\n"
    )
    (b_fs / "indicators.csv").write_bytes(
        b"ars,fiscal_year,indicator,value\n990550028028,2024,debt_core_total,500.00\n"
    )

    _, runner = _make_standin_runner(setup.out_dir)
    result = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        compare_items=[
            f"haushalt={b_hh}",
            f"bevoelkerung={b_pop}",
            f"finanzstatistik={b_fs}",
        ],
        runner=runner,
        stream=io.StringIO(),
    )
    assert result.comparisons_passed
    assert len(result.comparisons) == 4


def test_h1_budget_archive_is_dataset_root_for_new_version_folder(tmp_path: Path) -> None:
    """H1: [archives].budget points to the dataset root so a new version folder is one entry."""
    inst_dir = pipeline.discover_archive_instance(REPO_ROOT / "instances")
    archives = pipeline.load_instance_archives(inst_dir)
    budget_toml = tomllib.loads(
        (inst_dir / "sources" / "budget_documents.toml").read_text(encoding="utf-8")
    )
    catalogue = budget_toml["ingest"]["catalogue"]
    assert archives["budget"] == archives["datasets"] / catalogue

    # Synthetic instance rooted at the budget dataset folder: adding a 2027 plan in a new version
    # folder works as one entry in budget_documents.state.json, and an unlisted file there fails.
    setup = _build_synthetic_instance(tmp_path)
    dataset_root = setup.budget_dir.parent
    state_path = setup.instance_dir / "sources" / "budget_documents.state.json"
    raw_state = json.loads(state_path.read_text(encoding="utf-8"))

    # Dropping an unlisted file into a new version folder fails archive validation.
    new_plan = dataset_root / "2027-02-20" / "Plans" / "plan_2027.pdf"
    new_plan.parent.mkdir(parents=True)
    new_plan.write_bytes(b"new-plan\n")
    _, runner = _make_standin_runner(setup.out_dir)
    with pytest.raises(pipeline.ArchiveError, match=r"2027-02-20/Plans/plan_2027\.pdf"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            released_by="Test Operator",
            runner=runner,
            stream=io.StringIO(),
        )

    # Adding ONE entry to budget_documents.state.json loads the new version cleanly.
    raw_state["documents"].append(
        {
            "url": "https://example.invalid/Plans/plan_2027.pdf",
            "title": "",
            "found_on": "https://example.invalid",
            "kind": "budget_plan",
            "year": 2027,
            "bytes": 9,
            "last_modified": None,
            "etag": None,
            "archive_path": "2027-02-20/Plans/plan_2027.pdf",
            "fetched_at": "2027-02-20",
            "order": 5,
        }
    )
    state_path.write_text(json.dumps(raw_state, indent=2) + "\n", encoding="utf-8")
    recorded, runner2 = _make_standin_runner(setup.out_dir)
    pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        runner=runner2,
        stream=io.StringIO(),
    )
    assert any(
        step.name == "load:budget_documents:plan_2027.pdf"
        and str(new_plan) in step.command
        and "--fetched-at" in step.command
        and "2027-02-20" in step.command
        for step in recorded
    )


def test_m2_test_archive_selects_every_archive_fixture_test_dynamically(tmp_path: Path) -> None:
    """M2: test-archive discovers every test requesting an archive fixture, DB-backed included."""
    setup = _build_synthetic_instance(tmp_path)
    captured_cmd: list[str] = []

    def fake_runner(cmd: object, _env: object) -> int:
        assert isinstance(cmd, list)
        captured_cmd.extend(str(part) for part in cmd)
        return 0

    exit_code = pipeline.run_test_archive(setup.instance_dir, environ={}, runner=fake_runner)
    assert exit_code == 0
    # Must use dynamic plugin selection over packages/, not a static subset dropping DB+archive tests.
    assert "-p" in captured_cmd
    plugin_idx = captured_cmd.index("-p")
    plugin_mod = importlib.import_module(captured_cmd[plugin_idx + 1])

    # Every archive fixture defined in packages/*/tests/**/conftest.py (referencing any env var
    # declared by installed dataset.toml manifests) must match _archive_plugin.archive_fixtures().
    env_var_names = {env_name for env_name, _ in pipeline.test_archive_env_keys()}
    discovered_conftest_fixtures: set[str] = set()
    for conftest_path in sorted((REPO_ROOT / "packages").rglob("tests/**/conftest.py")):
        tree = ast.parse(conftest_path.read_text(encoding="utf-8"))
        const_map: dict[str, str] = {}
        for node in tree.body:
            if (
                isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        const_map[target.id] = node.value.value
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and any(
                "fixture" in ast.unparse(dec) for dec in node.decorator_list
            ):
                strings = {
                    sub.value
                    for sub in ast.walk(node)
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
                }
                names = {sub.id for sub in ast.walk(node) if isinstance(sub, ast.Name)}
                referenced = strings | {const_map[nm] for nm in names if nm in const_map}
                if referenced & env_var_names:
                    discovered_conftest_fixtures.add(node.name)

    assert discovered_conftest_fixtures == plugin_mod.archive_fixtures()
    assert discovered_conftest_fixtures == plugin_mod.ARCHIVE_FIXTURES

    class _FakeItem:
        def __init__(self, nodeid: str, fixturenames: list[str]) -> None:
            self.nodeid = nodeid
            self.fixturenames = fixturenames

    items = [
        _FakeItem("pkg/test_a.py::test_unit", ["tmp_path"]),
        _FakeItem("pkg/test_b.py::test_pdf", ["archive"]),
        _FakeItem("pkg/test_c.py::test_pg_archive", ["archive", "database_url"]),
        _FakeItem("pkg/test_d.py::test_pop", ["population_archive", "database_url"]),
        _FakeItem("pkg/test_e.py::test_fs", ["finanzstatistik_archive"]),
    ]

    class _FakeConfig:
        def __init__(self) -> None:
            self.deselected: list[object] = []

        @property
        def hook(self) -> _FakeConfig:
            return self

        def pytest_deselected(self, items: list[object]) -> None:
            self.deselected.extend(items)

    cfg = _FakeConfig()
    plugin_mod.pytest_collection_modifyitems(cfg, items)
    assert [it.nodeid for it in items] == [
        "pkg/test_b.py::test_pdf",
        "pkg/test_c.py::test_pg_archive",
        "pkg/test_d.py::test_pop",
        "pkg/test_e.py::test_fs",
    ]
    assert len(cfg.deselected) == 1


def test_m3_pipeline_forwards_stderr_warnings_of_successful_steps(tmp_path: Path) -> None:
    """M3: warnings emitted on stderr by a succeeding step reach the operator."""
    setup = _build_synthetic_instance(tmp_path)
    _, base_runner = _make_standin_runner(setup.out_dir)

    def warning_runner(step: pipeline.PipelineStep) -> pipeline.CommandResult:
        res = base_runner(step)
        if step.name == "freeze:haushalt":
            return pipeline.CommandResult(
                returncode=0,
                stdout=res.stdout,
                stderr="warning: accounts 2024 row 3 items left empty\n",
            )
        return res

    out_buf = io.StringIO()
    err_buf = io.StringIO()
    pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        runner=warning_runner,
        stream=out_buf,
        err_stream=err_buf,
    )
    assert "items left empty" in err_buf.getvalue()


def test_m4_compare_rejects_root_missing_any_active_dataset_and_names_baseline(
    tmp_path: Path,
) -> None:
    """M4: --compare on a release root fails if any active dataset lacks a baseline, and names baselines."""
    setup = _build_synthetic_instance(tmp_path)
    partial_base = tmp_path / "earlier"
    hh_base = partial_base / "haushalt" / "2026-12-23.1"
    hh_base.mkdir(parents=True)
    (hh_base / "amounts.csv").write_bytes(b"ars,plan_year,amount_eur\n990550028028,2024,100\n")
    (hh_base / "units.csv").write_bytes(b"plan_year,slug\n2024,gesamtbudget\n")

    recorded, runner = _make_standin_runner(setup.out_dir)
    with pytest.raises(pipeline.CompareError, match="bevoelkerung") as exc_info:
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            released_by="Test Operator",
            compare_items=[str(partial_base)],
            runner=runner,
            stream=io.StringIO(),
        )
    assert "finanzstatistik" in str(exc_info.value)
    assert recorded == []

    # When all datasets are present, identical output names the baseline path used.
    pop_base = partial_base / "bevoelkerung" / "2026-12-22.1"
    pop_base.mkdir(parents=True)
    (pop_base / "population.csv").write_bytes(
        b"ars,reference_date,residents\n990550028028,2024-12-31,1000\n"
    )
    fs_base = partial_base / "finanzstatistik" / "2026-12-23.1"
    fs_base.mkdir(parents=True)
    (fs_base / "indicators.csv").write_bytes(
        b"ars,fiscal_year,indicator,value\n990550028028,2024,debt_core_total,500.00\n"
    )
    buf = io.StringIO()
    result = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        compare_items=[str(partial_base)],
        runner=runner,
        stream=buf,
    )
    assert result.comparisons_passed
    assert str(hh_base / "amounts.csv") in buf.getvalue()


def test_m5_pipeline_refuses_existing_today_first_release_before_loading(tmp_path: Path) -> None:
    """M5: if --out already holds <today>.1, refuse before running any load step."""
    setup = _build_synthetic_instance(tmp_path)
    today_label = f"{datetime.now().astimezone().date().isoformat()}.1"
    (setup.out_dir / "haushalt" / today_label).mkdir(parents=True)
    recorded, runner = _make_standin_runner(setup.out_dir)

    with pytest.raises(pipeline.InstanceConfigError, match=today_label):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            released_by="Test Operator",
            runner=runner,
            stream=io.StringIO(),
        )
    assert recorded == []


def test_m6_and_l3_built_commands_exact_args_real_parsers_and_repeat_parity(
    tmp_path: Path,
) -> None:
    """M6/L3: every built command carries exact modules/flags, parses with real CLIs, and matches repeat."""
    setup = _build_synthetic_instance(tmp_path)
    recorded, runner = _make_standin_runner(
        setup.out_dir,
        labels={
            "haushalt": "2026-12-23.2",
            "bevoelkerung": "2026-12-23.2",
            "finanzstatistik": "2026-12-23.2",
        },
    )
    pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        note="Check args",
        runner=runner,
        stream=io.StringIO(),
    )
    by_name = {step.name: step for step in recorded}
    inst = str(setup.instance_dir)
    out = str(setup.out_dir)

    # Assert exact module and arguments for every kind of step (kills module/flag/date mutants).
    assert by_name["db-migrate"].command[1:] == ("-m", "malenter", "db", "upgrade")
    assert by_name["register"].command[1:] == ("-m", "haushalt.register", "--instance", inst)
    assert by_name["register"].repeat_command == ("just", "budget-register", "--instance", inst)
    assert by_name["load:budget_documents:plan_2024.pdf"].command[1:] == (
        "-m",
        "haushalt",
        "load",
        "--instance",
        inst,
        "--source",
        "budget_documents",
        "--plan-year",
        "2024",
        "--fetched-at",
        "2026-12-16",
        str(setup.budget_dir / "Plans" / "plan_2024.pdf"),
    )
    assert by_name["load:budget_documents:accounts_2024.pdf"].command[1:] == (
        "-m",
        "haushalt",
        "load",
        "--instance",
        inst,
        "--source",
        "budget_documents",
        "--fiscal-year",
        "2024",
        "--fetched-at",
        "2026-12-16",
        str(setup.budget_dir / "Accounts" / "accounts_2024.pdf"),
    )
    assert by_name["load:population:pop_2024.xlsx"].command[1:] == (
        "-m",
        "bevoelkerung",
        "load",
        "--instance",
        inst,
        "--source",
        "population",
        "--fetched-at",
        "2026-12-17",
        str(setup.population_dir / "2024-12-31" / "pop_2024.xlsx"),
    )
    assert by_name["load:population_history:series.csv"].command[1:] == (
        "-m",
        "bevoelkerung",
        "load",
        "--instance",
        inst,
        "--source",
        "population_history",
        "--fetched-at",
        "2026-12-22",
        str(setup.population_history_dir / "2000-2025" / "series.csv"),
    )
    assert by_name["load:finance_stats:debt_2024.xlsx"].command[1:] == (
        "-m",
        "finanzstatistik",
        "load",
        "--instance",
        inst,
        "--source",
        "finance_stats",
        "--fetched-at",
        "2026-12-18",
        str(setup.stats_dir / "2024" / "debt_2024.xlsx"),
    )
    assert by_name["release:haushalt"].command[1:] == (
        "-m",
        "haushalt.release",
        "--instance",
        inst,
        "--out",
        out,
        "--released-by",
        "Test Operator",
        "--require-complete",
        "--note",
        "Check args",
    )
    assert by_name["freeze:haushalt"].command[1:] == (
        "-m",
        "haushalt.freeze",
        "--instance",
        inst,
        "--release",
        "2026-12-23.2",
        "--out",
        str(setup.out_dir / "haushalt" / "2026-12-23.2" / "api"),
        "--population-api-dir",
        out,
    )
    assert "--instance" in by_name["freeze:haushalt"].repeat_command
    assert by_name["proof:haushalt"].command[1:] == (
        "-m",
        "haushalt.proof",
        "--release",
        str(setup.out_dir / "haushalt" / "2026-12-23.2"),
        "--archive",
        str(setup.budget_dir.parent),
        "--instance",
        inst,
        "--report",
        str(setup.out_dir / "haushalt" / "2026-12-23.2-proof.md"),
    )
    assert by_name["release:bevoelkerung"].command[1:] == (
        "-m",
        "bevoelkerung",
        "release",
        "--instance",
        inst,
        "--out",
        out,
        "--released-by",
        "Test Operator",
        "--note",
        "Check args",
    )
    assert by_name["freeze:finanzstatistik"].command[1:] == (
        "-m",
        "finanzstatistik",
        "freeze",
        "--release",
        "2026-12-23.2",
        "--out",
        str(setup.out_dir / "finanzstatistik" / "2026-12-23.2" / "api"),
    )

    # Parse local.just on disk so every repeat_command recipe is verified against the real file,
    # and parse EVERY built command with the real CLI parser of its target module (no silent skips).
    registry = datasets.discover_datasets()
    recipe_to_module: dict[str, tuple[str, ...]] = {}
    current_recipe: str | None = None
    local_just_text = (REPO_ROOT / "local.just").read_text(encoding="utf-8")
    assert "python -m malenter datasets --packages" in local_just_text
    for line in local_just_text.splitlines():
        header = re.match(r"^([a-z0-9][a-z0-9-]*)(?:\s+\*args)?:\s*$", line)
        if header is not None:
            current_recipe = header.group(1)
            continue
        if current_recipe is not None and line.startswith("    "):
            tokens = shlex.split(line.strip())
            if "-m" in tokens:
                mod_idx = tokens.index("-m")
                cmd_tail = [tok for tok in tokens[mod_idx + 1 :] if tok != "$@"]
                if len(cmd_tail) == 4 and cmd_tail[:2] == ["malenter", "dataset"]:
                    cmd_spec = registry.require(cmd_tail[2]).command_for(cmd_tail[3])
                    assert cmd_spec is not None
                    recipe_to_module[current_recipe] = (cmd_spec.module, *cmd_spec.subcommand)
                else:
                    recipe_to_module[current_recipe] = tuple(cmd_tail)
            current_recipe = None
        elif line and not line.startswith(" "):
            current_recipe = None

    parser_modules = {
        "malenter": "malenter.__main__",
        "haushalt": "haushalt.__main__",
        "haushalt.register": "malenter.register",
        "haushalt.release": "haushalt.release",
        "haushalt.freeze": "haushalt.freeze",
        "haushalt.proof": "haushalt.proof.__main__",
        "bevoelkerung": "bevoelkerung.__main__",
        "finanzstatistik": "finanzstatistik.__main__",
    }
    for step in recorded:
        assert step.repeat_command[0] == "just"
        recipe = step.repeat_command[1]
        assert recipe in recipe_to_module, f"recipe {recipe!r} missing from local.just"
        assert (*recipe_to_module[recipe], *step.repeat_command[2:]) == step.command[2:]
        mod_name = step.command[2]
        assert mod_name in parser_modules, f"no CLI parser configured for {mod_name!r}"
        mod = importlib.import_module(parser_modules[mod_name])
        spec = getattr(mod, "_CLI_SPEC", None)
        parser = build_dataset_parser(spec) if spec is not None else mod._build_parser()
        parser.parse_args(list(step.command[3:]))


def test_l4_pipeline_stops_when_budget_release_leaves_any_plan_unreleased(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L4: a partial budget release (1 of 2 plans) stops the rebuild via haushalt.release exit 1."""
    assert not hasattr(pipeline, "_check_complete_budget_release")
    setup = _build_synthetic_instance(tmp_path)
    release_mod = importlib.import_module("haushalt.release")
    recorded, base_runner = _make_standin_runner(setup.out_dir)

    partial_result = release_mod.ReleaseResult(
        released=True,
        release_id=1,
        label="2026-12-23.2",
        released_at=None,
        released_by="Test Operator",
        licence="CC-BY-4.0",
        note=None,
        out_dir=setup.out_dir / "haushalt" / "2026-12-23.2",
        plans=(
            release_mod.PlanReleaseSummary(
                plan_year=2024,
                load_id=1,
                document_sha256="a" * 64,
                released=True,
                units=1,
                tables_released=1,
                held_back_tables=(),
                structure_mismatches=(),
                totals={},
                plan_year_totals=None,
            ),
            release_mod.PlanReleaseSummary(
                plan_year=2025,
                load_id=2,
                document_sha256="b" * 64,
                released=False,
                rejection_reason="structure check failed",
                units=1,
                tables_released=0,
                held_back_tables=(),
                structure_mismatches=(),
                totals={},
                plan_year_totals=None,
            ),
        ),
    )

    class _DummyConn:
        def __enter__(self) -> _DummyConn:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

    monkeypatch.setattr(malenter_config, "database_url", lambda: "postgresql://u:p@127.0.0.1/db")
    monkeypatch.setattr(release_mod.psycopg, "connect", lambda _url: _DummyConn())
    monkeypatch.setattr(release_mod, "release", lambda *_a, **_kw: partial_result)

    def partial_runner(step: pipeline.PipelineStep) -> pipeline.CommandResult:
        if step.name == "release:haushalt":
            recorded.append(step)
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                rc = release_mod.main(list(step.command[3:]))
            return pipeline.CommandResult(
                returncode=rc, stdout=out_buf.getvalue(), stderr=err_buf.getvalue()
            )
        return base_runner(step)

    with pytest.raises(pipeline.PipelineFailure, match="1 of 2"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            released_by="Test Operator",
            runner=partial_runner,
            stream=io.StringIO(),
        )
    assert recorded[-1].name == "release:haushalt"
    assert "--require-complete" in recorded[-1].command


def test_r2_m1_pipeline_rejects_archived_file_size_mismatch_against_state_bytes(
    tmp_path: Path,
) -> None:
    """M1: archive validation refuses a loaded state file whose disk size differs from state bytes."""
    setup = _build_synthetic_instance(tmp_path)
    state_path = setup.instance_dir / "sources" / "budget_documents.state.json"
    raw = json.loads(state_path.read_text(encoding="utf-8"))
    for entry in raw["documents"]:
        if entry.get("archive_path", "").endswith("plan_2025.pdf"):
            entry["bytes"] = 999
    state_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(pipeline.ArchiveError, match=r"plan_2025\.pdf.*999"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            plan_only=True,
            stream=io.StringIO(),
        )


def test_r2_m1_replaced_document_with_superseded_entry_loads_new_version_and_resolves_in_haushalt(
    tmp_path: Path,
) -> None:
    """M1: replaced document kept via active + superseded entries runs cleanly and resolves in haushalt."""
    setup = _build_synthetic_instance(tmp_path)
    new_pdf = setup.budget_dir.parent / "2027-01-10" / "Plans" / "plan_2025.pdf"
    new_pdf.parent.mkdir(parents=True, exist_ok=True)
    new_pdf.write_bytes(b"v2-plan!\n")

    state_path = setup.instance_dir / "sources" / "budget_documents.state.json"
    raw = json.loads(state_path.read_text(encoding="utf-8"))
    old_entry = next(
        entry
        for entry in raw["documents"]
        if entry.get("archive_path", "").endswith("plan_2025.pdf")
    )
    superseded_entry = {
        **old_entry,
        "withdrawn": True,
        "skip_reason": "Superseded by 2027-01-10 version at the same address.",
    }
    superseded_entry.pop("fetched_at", None)
    superseded_entry.pop("order", None)
    old_entry["archive_path"] = "2027-01-10/Plans/plan_2025.pdf"
    old_entry["fetched_at"] = "2027-01-10"
    old_entry["bytes"] = len(b"v2-plan!\n")
    raw["documents"].append(superseded_entry)
    state_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")

    recorded, runner = _make_standin_runner(setup.out_dir)
    pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        runner=runner,
        stream=io.StringIO(),
    )
    plan_2025_steps = [s for s in recorded if s.name == "load:budget_documents:plan_2025.pdf"]
    assert len(plan_2025_steps) == 1
    assert str(new_pdf) in plan_2025_steps[0].command

    # haushalt.instance.SourceConfig.find_document must also resolve unambiguously without file_bytes
    # (and even if two versions happen to have identical byte counts).
    haushalt_instance = importlib.import_module("haushalt.instance")
    source_cfg = haushalt_instance.load_source(setup.instance_dir, "budget_documents")
    resolved = source_cfg.find_document("plan_2025.pdf")
    assert resolved.bytes == len(b"v2-plan!\n")


def test_r2_l1_compare_accepts_multiple_bare_release_folders_and_single_folder(
    tmp_path: Path,
) -> None:
    """L1: repeatable bare --compare release folders accumulate instead of overwriting."""
    setup = _build_synthetic_instance(tmp_path)
    base_root = tmp_path / "baselines"
    hh_rel = base_root / "haushalt" / "2026-12-22.1"
    pop_rel = base_root / "bevoelkerung" / "2026-12-22.1"
    fs_rel = base_root / "finanzstatistik" / "2026-12-22.1"
    for folder in (hh_rel, pop_rel, fs_rel):
        folder.mkdir(parents=True)
    (hh_rel / "amounts.csv").write_bytes(b"ars,plan_year,amount_eur\n990550028028,2024,100\n")
    (hh_rel / "units.csv").write_bytes(b"plan_year,slug\n2024,gesamtbudget\n")
    (pop_rel / "population.csv").write_bytes(
        b"ars,reference_date,residents\n990550028028,2024-12-31,1000\n"
    )
    (fs_rel / "indicators.csv").write_bytes(
        b"ars,fiscal_year,indicator,value\n990550028028,2024,debt_core_total,500.00\n"
    )

    _, runner = _make_standin_runner(setup.out_dir)
    result_all = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        compare_items=[str(hh_rel), str(pop_rel), str(fs_rel)],
        runner=runner,
        stream=io.StringIO(),
    )
    assert result_all.comparisons_passed
    assert len(result_all.comparisons) == 4

    # A single bare single-dataset release folder compares that dataset cleanly.
    _, runner_single = _make_standin_runner(tmp_path / "out_single")
    result_single = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=tmp_path / "out_single",
        released_by="Test Operator",
        compare_items=[str(hh_rel)],
        runner=runner_single,
        stream=io.StringIO(),
    )
    assert result_single.comparisons_passed
    assert {c.dataset for c in result_single.comparisons} == {"haushalt"}

    # Two bare single-dataset folders for the same dataset are rejected rather than overwriting.
    hh_rel2 = base_root / "haushalt" / "2026-12-21.1"
    hh_rel2.mkdir(parents=True)
    (hh_rel2 / "amounts.csv").write_bytes(b"ars,plan_year,amount_eur\n990550028028,2024,100\n")
    with pytest.raises(pipeline.CompareError, match="Duplicate"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=tmp_path / "out_dup",
            plan_only=True,
            compare_items=[str(hh_rel), str(hh_rel2)],
            stream=io.StringIO(),
        )


def test_r2_l2_compare_refuses_explicit_dataset_folder_missing_csv_before_loading(
    tmp_path: Path,
) -> None:
    """L2: explicit dataset=folder missing its required CSV fails before running any step."""
    setup = _build_synthetic_instance(tmp_path)
    dataset_dir = tmp_path / "baselines" / "haushalt"
    version_dir = dataset_dir / "2026-12-22.1"
    version_dir.mkdir(parents=True)
    (version_dir / "amounts.csv").write_bytes(b"ars,plan_year,amount_eur\n990550028028,2024,100\n")

    recorded, runner = _make_standin_runner(setup.out_dir)
    with pytest.raises(pipeline.CompareError, match=r"amounts\.csv"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            released_by="Test Operator",
            compare_items=[f"haushalt={dataset_dir}"],
            runner=runner,
            stream=io.StringIO(),
        )
    assert recorded == []

    with pytest.raises(pipeline.CompareError, match=r"amounts\.csv"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            plan_only=True,
            compare_items=[f"haushalt={dataset_dir}"],
            stream=io.StringIO(),
        )


def test_r2_l3_unknown_archive_override_key_refused(tmp_path: Path) -> None:
    """L3: misspelt --archive KEY=PATH fails immediately instead of being silently ignored."""
    setup = _build_synthetic_instance(tmp_path)

    with pytest.raises(pipeline.InstanceConfigError, match="bugdet"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            archive_overrides={"bugdet": tmp_path / "other"},
            plan_only=True,
            stream=io.StringIO(),
        )


def test_r2_l4_budget_release_check_fails_on_held_back_supplement_and_unknown_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L4: held-back supplements and zero-plan releases stop the pipeline via haushalt.release."""
    setup = _build_synthetic_instance(tmp_path)
    release_mod = importlib.import_module("haushalt.release")
    supplement_mod = importlib.import_module("haushalt.supplement")

    held_back_result = release_mod.ReleaseResult(
        released=True,
        release_id=1,
        label="2026-12-23.2",
        released_at=None,
        released_by="Test Operator",
        licence="CC-BY-4.0",
        note=None,
        out_dir=setup.out_dir / "haushalt" / "2026-12-23.2",
        plans=(
            release_mod.PlanReleaseSummary(
                plan_year=2025,
                load_id=1,
                document_sha256="a" * 64,
                released=True,
                units=1,
                tables_released=1,
                held_back_tables=(),
                structure_mismatches=(),
                totals={},
                plan_year_totals=None,
                held_back_supplements=(
                    supplement_mod.HeldBackSupplement(
                        plan_year=2025,
                        supplement=1,
                        document_sha256="b" * 64,
                        title="1. Nachtrag 2025",
                        reason="base plan loaded after supplement",
                    ),
                ),
            ),
        ),
    )

    class _DummyConn:
        def __enter__(self) -> _DummyConn:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

    monkeypatch.setattr(malenter_config, "database_url", lambda: "postgresql://u:p@127.0.0.1/db")
    monkeypatch.setattr(release_mod.psycopg, "connect", lambda _url: _DummyConn())
    monkeypatch.setattr(release_mod, "release", lambda *_a, **_kw: held_back_result)

    _, base_runner = _make_standin_runner(setup.out_dir)

    def held_back_runner(step: pipeline.PipelineStep) -> pipeline.CommandResult:
        if step.name == "release:haushalt":
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                rc = release_mod.main(list(step.command[3:]))
            return pipeline.CommandResult(
                returncode=rc, stdout=out_buf.getvalue(), stderr=err_buf.getvalue()
            )
        return base_runner(step)

    with pytest.raises(pipeline.PipelineFailure, match="supplement"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=setup.out_dir,
            released_by="Test Operator",
            runner=held_back_runner,
            stream=io.StringIO(),
        )

    # Zero-plan release must also exit non-zero and stop the pipeline.
    empty_result = release_mod.ReleaseResult(
        released=False,
        release_id=None,
        label=None,
        released_at=None,
        released_by="Test Operator",
        licence="CC-BY-4.0",
        note=None,
        out_dir=None,
        plans=(),
    )
    monkeypatch.setattr(release_mod, "release", lambda *_a, **_kw: empty_result)
    _, base_runner2 = _make_standin_runner(tmp_path / "out_empty")

    def empty_runner(step: pipeline.PipelineStep) -> pipeline.CommandResult:
        if step.name == "release:haushalt":
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                rc = release_mod.main(list(step.command[3:]))
            return pipeline.CommandResult(
                returncode=rc, stdout=out_buf.getvalue(), stderr=err_buf.getvalue()
            )
        return base_runner2(step)

    with pytest.raises(pipeline.PipelineFailure):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=tmp_path / "out_empty",
            released_by="Test Operator",
            runner=empty_runner,
            stream=io.StringIO(),
        )


def test_r2_l5_pipeline_flushes_progress_and_warning_streams(tmp_path: Path) -> None:
    """L5: non-TTY streams receive explicit flushes after progress lines and stderr warnings."""
    setup = _build_synthetic_instance(tmp_path)
    recorded, base_runner = _make_standin_runner(setup.out_dir)

    class _TrackingStream(io.StringIO):
        def __init__(self) -> None:
            super().__init__()
            self.flush_count = 0

        def flush(self) -> None:
            self.flush_count += 1
            super().flush()

    def warn_runner(step: pipeline.PipelineStep) -> pipeline.CommandResult:
        res = base_runner(step)
        if step.name == "freeze:haushalt":
            return pipeline.CommandResult(
                returncode=0, stdout=res.stdout, stderr="warning: check me\n"
            )
        return res

    out_stream = _TrackingStream()
    err_stream = _TrackingStream()
    pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        runner=warn_runner,
        stream=out_stream,
        err_stream=err_stream,
    )
    assert out_stream.flush_count >= len(recorded)
    assert err_stream.flush_count >= 1


def test_r2_l6_proof_module_exposes_cli_parser_for_pipeline_commands(tmp_path: Path) -> None:
    """L6: haushalt.proof exposes _build_parser() so every pipeline step is parsed by its real CLI."""
    setup = _build_synthetic_instance(tmp_path)
    archives = pipeline.load_instance_archives(setup.instance_dir)
    sources = pipeline.load_pipeline_sources(setup.instance_dir, archives)
    steps = pipeline.build_steps(
        setup.instance_dir,
        sources,
        archives,
        out_dir=setup.out_dir,
        released_by="Test Operator",
    )
    proof_step = next(step for step in steps if step.name == "proof:haushalt").with_label(
        "2026-12-23.2"
    )
    proof_mod = importlib.import_module("haushalt.proof.__main__")
    assert hasattr(proof_mod, "_build_parser")
    parsed = proof_mod._build_parser().parse_args(list(proof_step.command[3:]))
    assert parsed.release == setup.out_dir / "haushalt" / "2026-12-23.2"


def test_r2_l6_cli_exits_one_on_compare_mismatch_and_reports_exact_byte_offset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """L6: CLI exits 1 on --compare mismatch and prints the exact 0-based byte offset."""
    setup = _build_synthetic_instance(tmp_path)
    base_dir = tmp_path / "baseline"
    hh_dir = base_dir / "haushalt" / "2026-12-22.1"
    hh_dir.mkdir(parents=True)
    baseline_bytes = b"ars,plan_year,amount_eur\n990550028028,2024,100\n990550028028,2025,200\n"
    current_bytes = b"ars,plan_year,amount_eur\n990550028028,2024,100\n990550028028,2025,201\n"
    expected_offset = baseline_bytes.index(b"200") + 2
    assert baseline_bytes[:expected_offset] == current_bytes[:expected_offset]
    assert baseline_bytes[expected_offset] != current_bytes[expected_offset]

    (hh_dir / "amounts.csv").write_bytes(baseline_bytes)
    (hh_dir / "units.csv").write_bytes(b"plan_year,slug\n2024,gesamtbudget\n")

    diff = pipeline.first_byte_difference(baseline_bytes, current_bytes)
    assert diff is not None
    assert diff.byte_offset == expected_offset
    assert diff.line_no == 3

    _, runner = _make_standin_runner(
        setup.out_dir,
        payloads={
            "haushalt": {
                "amounts.csv": current_bytes,
                "units.csv": b"plan_year,slug\n2024,gesamtbudget\n",
            },
            "bevoelkerung": {
                "population.csv": b"ars,reference_date,residents\n990550028028,2024-12-31,1000\n",
            },
            "finanzstatistik": {
                "indicators.csv": b"ars,fiscal_year,indicator,value\n990550028028,2024,debt_core_total,500.00\n",
            },
        },
    )
    monkeypatch.setenv("MALENTER_DATABASE_URL", "postgresql://test:test@127.0.0.1:5433/test")
    monkeypatch.setattr(pipeline, "subprocess_runner", runner)

    exit_code = malenter_cli.main(
        [
            "pipeline",
            "--instance",
            str(setup.instance_dir),
            "--out",
            str(setup.out_dir),
            "--released-by",
            "Test Operator",
            "--compare",
            str(hh_dir),
        ]
    )
    assert exit_code == 1
    out = capsys.readouterr().out
    assert f"DIFFERS at line 3, byte {expected_offset}" in out


def test_r2_l6_compare_root_selects_newest_release_with_numeric_counter_order(
    tmp_path: Path,
) -> None:
    """L6: compare root selects the newest version numerically (.10 > .9, not oldest or lex)."""
    setup = _build_synthetic_instance(tmp_path)
    base_root = tmp_path / "earlier"
    stale_hh = b"ars,plan_year,amount_eur\n990550028028,2024,999\n"
    fresh_hh = b"ars,plan_year,amount_eur\n990550028028,2024,100\n"
    units = b"plan_year,slug\n2024,gesamtbudget\n"

    for label, content in (
        ("2026-12-21.1", stale_hh),
        ("2026-12-22.9", stale_hh),
        ("2026-12-22.10", fresh_hh),
    ):
        d = base_root / "haushalt" / label
        d.mkdir(parents=True)
        (d / "amounts.csv").write_bytes(content)
        (d / "units.csv").write_bytes(units)

    pop_dir = base_root / "bevoelkerung" / "2026-12-22.1"
    pop_dir.mkdir(parents=True)
    (pop_dir / "population.csv").write_bytes(
        b"ars,reference_date,residents\n990550028028,2024-12-31,1000\n"
    )
    fs_dir = base_root / "finanzstatistik" / "2026-12-22.1"
    fs_dir.mkdir(parents=True)
    (fs_dir / "indicators.csv").write_bytes(
        b"ars,fiscal_year,indicator,value\n990550028028,2024,debt_core_total,500.00\n"
    )

    _, runner = _make_standin_runner(setup.out_dir)
    result = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        compare_items=[str(base_root)],
        runner=runner,
        stream=io.StringIO(),
    )
    assert result.comparisons_passed
    hh_cmp = next(
        c for c in result.comparisons if c.dataset == "haushalt" and c.filename == "amounts.csv"
    )
    assert hh_cmp.baseline_path == base_root / "haushalt" / "2026-12-22.10" / "amounts.csv"


def test_pipeline_refuses_loaded_dataset_without_registration(tmp_path: Path) -> None:
    """A dataset with sources but no [datasets.<id>] entry is named, never silently left out."""
    setup = _build_synthetic_instance(tmp_path)
    toml = setup.instance_dir / "instance.toml"
    text = toml.read_text("utf-8")
    start = text.index("[datasets.bevoelkerung]")
    end = text.index("[datasets.finanzstatistik]")
    toml.write_text(text[:start] + text[end:], "utf-8")
    with pytest.raises(pipeline.InstanceConfigError, match="bevoelkerung"):
        pipeline.run_pipeline(
            setup.instance_dir, out_dir=setup.out_dir, plan_only=True, stream=io.StringIO()
        )


def test_compare_refuses_baseline_for_a_dataset_the_run_does_not_release(tmp_path: Path) -> None:
    """A baseline that would be ignored is an error, not a silent pass."""
    folder = tmp_path / "population"
    folder.mkdir()
    (folder / "population.csv").write_bytes(b"x\n")
    with pytest.raises(pipeline.CompareError, match="does not release"):
        pipeline.resolve_compare_targets([f"bevoelkerung={folder}"], ("haushalt",))


def test_r2_l4_compare_releases_checks_tax_overview_csv_when_present_in_baseline(
    tmp_path: Path,
) -> None:
    """R2 L4: compare_releases compares tax_overview.csv when baseline has it, and skips older baselines without it."""
    base = tmp_path / "base"
    curr = tmp_path / "curr"
    base.mkdir()
    curr.mkdir()
    (base / "amounts.csv").write_bytes(b"a,b\n1,2\n")
    (curr / "amounts.csv").write_bytes(b"a,b\n1,2\n")
    (curr / "tax_overview.csv").write_bytes(b"ars,line_code\n990550028028,grundsteuer_b\n")

    # Older baseline without tax_overview.csv stays comparable (no CompareError).
    older_cmp = pipeline.compare_releases({"haushalt": base}, {"haushalt": curr})
    assert all(c.identical for c in older_cmp)

    # Once baseline carries tax_overview.csv, a byte difference in it MUST be reported.
    (base / "tax_overview.csv").write_bytes(b"ars,line_code\n990550028028,gewerbesteuer\n")
    with_tov = pipeline.compare_releases({"haushalt": base}, {"haushalt": curr})
    tov_cmp = [c for c in with_tov if c.filename == "tax_overview.csv"]
    assert len(tov_cmp) == 1
    assert not tov_cmp[0].identical


def test_unknown_dataset_is_reported_and_skipped_while_known_datasets_finish_nonzero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Req 5: unknown/missing dataset is reported with its file, skipped, others finish, exit 1."""
    setup = _build_synthetic_instance(tmp_path)
    unknown_source = setup.instance_dir / "sources" / "uninstalled_pkg.toml"
    unknown_source.write_text(
        'id = "demo_missing"\n'
        'dataset = "missing_pkg"\n'
        'title = "Uninstalled Dataset"\n'
        'publisher = "Example"\n'
        'address = "https://example.invalid"\n'
        "[load]\n"
        'archive = "missing_archive"\n'
        "order = 50\n",
        encoding="utf-8",
    )

    # 1) --plan lists skipped datasets FIRST with the naming file and exits 1.
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)
    rc_plan = malenter_cli.main(["pipeline", "--instance", str(setup.instance_dir), "--plan"])
    assert rc_plan == 1
    plan_out = capsys.readouterr().out
    assert plan_out.startswith("Skipped datasets (1 source file(s)):")
    assert str(unknown_source) in plan_out
    assert "missing_pkg" in plan_out
    assert plan_out.index("Skipped datasets") < plan_out.index("Pipeline plan (18 steps):")

    # 2) Full run skips the unknown dataset, executes all 18 known steps to the end,
    #    prints the skipped dataset FIRST in the summary, and exits 1.
    recorded, runner = _make_standin_runner(setup.out_dir)
    monkeypatch.setenv("MALENTER_DATABASE_URL", "postgresql://test:test@127.0.0.1:5433/test")
    monkeypatch.setattr(pipeline, "subprocess_runner", runner)

    rc_run = malenter_cli.main(
        [
            "pipeline",
            "--instance",
            str(setup.instance_dir),
            "--out",
            str(setup.out_dir),
            "--released-by",
            "Test Operator",
        ]
    )
    assert rc_run == 1
    assert len(recorded) == 18
    assert [s.name for s in recorded][-3:] == [
        "proof:haushalt",
        "release:finanzstatistik",
        "freeze:finanzstatistik",
    ]
    captured = capsys.readouterr()
    assert str(unknown_source) in captured.err
    assert "missing_pkg" in captured.err
    # Final summary prints Skipped datasets FIRST, before Completed releases.
    summary_start = captured.out.index("Skipped datasets (1 source file(s)):")
    completed_start = captured.out.index("Completed releases (3):")
    assert summary_start < completed_start
    assert str(unknown_source) in captured.out[summary_start:completed_start]

    # 3) A failing step of a KNOWN dataset still stops the pipeline immediately.
    recorded_fail, fail_runner = _make_standin_runner(
        tmp_path / "out_fail",
        fail_on_step="load:population:pop_2024.xlsx",
    )
    with pytest.raises(pipeline.PipelineFailure, match=r"pop_2024\.xlsx"):
        pipeline.run_pipeline(
            setup.instance_dir,
            out_dir=tmp_path / "out_fail",
            released_by="Test Operator",
            runner=fail_runner,
            stream=io.StringIO(),
            err_stream=io.StringIO(),
        )
    assert recorded_fail[-1].name == "load:population:pop_2024.xlsx"


def test_only_unknown_datasets_skips_all_and_exits_nonzero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An instance whose only source names a missing dataset runs 0 steps and exits 1."""
    inst_dir = tmp_path / "instances" / "only_missing"
    sources_dir = inst_dir / "sources"
    sources_dir.mkdir(parents=True)
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Muster"\nlevel = "municipality"\n'
        f'[archives]\ndatasets = "{tmp_path}"\n',
        encoding="utf-8",
    )
    src = sources_dir / "only_unknown.toml"
    src.write_text(
        'id = "u1"\ndataset = "not_installed"\ntitle = "X"\npublisher = "P"\n'
        'address = "https://example.invalid"\n[load]\narchive = "datasets"\norder = 1\n',
        encoding="utf-8",
    )

    monkeypatch.setenv("MALENTER_DATABASE_URL", "postgresql://test:test@127.0.0.1:5433/test")
    rc = malenter_cli.main(
        [
            "pipeline",
            "--instance",
            str(inst_dir),
            "--out",
            str(tmp_path / "out"),
            "--released-by",
            "Op",
        ]
    )
    assert rc == 1
    out = capsys.readouterr().out
    assert out.startswith("Skipped datasets (1 source file(s)):")
    assert str(src) in out
    assert "Completed releases: none" in out


def test_malenter_datasets_and_dataset_cli_subcommands(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """python -m malenter datasets and dataset <id> <step> use the manifest registry."""
    assert malenter_cli.main(["datasets"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "bevoelkerung",
        "haushalt",
        "finanzstatistik",
        "termine",
        "wahlen",
        "beteiligungen",
    ]

    assert malenter_cli.main(["datasets", "--packages"]) == 0
    pkg_lines = capsys.readouterr().out.splitlines()
    assert [Path(line).name for line in pkg_lines] == [
        "bevoelkerung",
        "haushalt",
        "finanzstatistik",
        "termine",
        "wahlen",
        "beteiligungen",
    ]

    # dataset <id> <step> forwards flags verbatim (including --help) to the declared module.
    captured_cmd: list[str] = []

    def fake_run(cmd: list[str], *, check: bool = False) -> object:
        assert not check
        captured_cmd.extend(cmd)

        class _Proc:
            returncode = 0

        return _Proc()

    monkeypatch.setattr(malenter_cli.subprocess, "run", fake_run)
    rc = malenter_cli.main(["dataset", "haushalt", "release", "--help"])
    assert rc == 0
    assert captured_cmd[1:] == ["-m", "haushalt.release", "--help"]

    # Requesting an undeclared step fails cleanly naming the manifest file.
    rc_missing = malenter_cli.main(["dataset", "bevoelkerung", "proof"])
    assert rc_missing == 1
    err = capsys.readouterr().err
    assert "dataset.toml" in err
    assert "commands.proof" in err


def test_h1_skipped_dataset_sharing_archive_with_known_dataset_still_runs_known(
    tmp_path: Path,
) -> None:
    """H1: a skipped dataset sharing an archive folder with a known one must not abort the run."""
    shared_dir = tmp_path / "shared_archive"
    (shared_dir / "pop_2025.xlsx").parent.mkdir(parents=True)
    (shared_dir / "pop_2025.xlsx").write_bytes(b"pop\n")
    (shared_dir / "election_2025.csv").write_bytes(b"votes\n")

    inst_dir = tmp_path / "instances" / "shared_demo"
    sources_dir = inst_dir / "sources"
    sources_dir.mkdir(parents=True)
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Muster"\nlevel = "municipality"\n\n'
        f'[archives]\ndatasets = "{tmp_path}"\nshared = "{shared_dir}"\n\n'
        '[datasets.bevoelkerung]\ntitle = "Pop"\ndescription = "Pop."\n'
        'licence = "DL-DE-BY-2.0"\ncadence = "yearly"\n',
        encoding="utf-8",
    )
    (sources_dir / "population.toml").write_text(
        'id = "demo_pop"\ndataset = "bevoelkerung"\ntitle = "Pop"\n'
        'publisher = "Office"\naddress = "https://example.invalid"\n\n'
        '[load]\narchive = "shared"\norder = 10\n\n'
        '[[load.documents]]\npath = "pop_2025.xlsx"\nfetched_at = "2026-12-25"\n',
        encoding="utf-8",
    )
    uninstalled_toml = sources_dir / "environment.toml"
    uninstalled_toml.write_text(
        'id = "demo_umwelt"\ndataset = "umwelt"\ntitle = "Environment"\n'
        'publisher = "Office"\naddress = "https://example.invalid"\n\n'
        '[load]\narchive = "shared"\norder = 20\n\n'
        '[[load.documents]]\npath = "election_2025.csv"\nfetched_at = "2026-12-25"\n',
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    plan_buf = io.StringIO()
    plan_res = pipeline.run_pipeline(inst_dir, out_dir=out_dir, plan_only=True, stream=plan_buf)
    assert [s.dataset for s in plan_res.skipped_datasets] == ["umwelt"]
    assert plan_res.skipped_datasets[0].toml_path == uninstalled_toml
    assert "release:bevoelkerung" in [s.name for s in plan_res.steps]

    # A genuinely unlisted stray file in the shared archive is still caught when the skipped
    # source's document list is readable.
    stray = shared_dir / "stray_unlisted.csv"
    stray.write_bytes(b"stray\n")
    with pytest.raises(pipeline.ArchiveError, match=r"stray_unlisted\.csv"):
        pipeline.run_pipeline(inst_dir, out_dir=out_dir, plan_only=True, stream=io.StringIO())
    stray.unlink()

    # Even if a future skipped source uses an unfamiliar [load] shape without [[load.documents]],
    # sharing the archive still lets the known dataset run to completion.
    uninstalled_toml.write_text(
        'id = "demo_umwelt"\ndataset = "umwelt"\ntitle = "Environment"\n'
        'publisher = "Office"\naddress = "https://example.invalid"\n\n'
        '[load]\narchive = "shared"\norder = 20\n',
        encoding="utf-8",
    )
    recorded, runner = _make_standin_runner(out_dir)
    run_buf = io.StringIO()
    run_res = pipeline.run_pipeline(
        inst_dir,
        out_dir=out_dir,
        released_by="Test Operator",
        runner=runner,
        stream=run_buf,
        err_stream=io.StringIO(),
    )
    assert [s.dataset for s in run_res.skipped_datasets] == ["umwelt"]
    assert "release:bevoelkerung" in [s.name for s in recorded]
    assert run_res.release_labels == {"bevoelkerung": "2026-12-23.2"}


def test_h1_missing_state_dataset_sharing_budget_archive_lets_other_datasets_run(
    tmp_path: Path,
) -> None:
    """H1: mirrors real instances/malente when haushalt is uninstalled while finanzstatistik shares archive='budget'."""
    setup = _build_synthetic_instance(tmp_path)
    # Add a finanzstatistik source sharing archive = "budget" (like budget_bylaw_tax_rates.toml).
    bylaw_pdf = setup.budget_dir / "Notices" / "notice_only.pdf"
    assert bylaw_pdf.is_file()
    (setup.instance_dir / "sources" / "budget_bylaws.toml").write_text(
        'id = "demo_bylaws"\ndataset = "finanzstatistik"\ntitle = "Bylaws"\n'
        'publisher = "Stadt"\naddress = "https://example.invalid"\n\n'
        '[load]\narchive = "budget"\norder = 50\n\n'
        '[[load.documents]]\npath = "2026-12-16/Notices/notice_only.pdf"\n'
        'fetched_at = "2026-12-16"\n',
        encoding="utf-8",
    )

    full_reg = datasets.discover_datasets()
    without_haushalt = datasets.build_registry(
        [entry for entry in full_reg.entries if entry.id != "haushalt"]
    )
    recorded, runner = _make_standin_runner(setup.out_dir)
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    result = pipeline.run_pipeline(
        setup.instance_dir,
        out_dir=setup.out_dir,
        released_by="Test Operator",
        runner=runner,
        stream=out_buf,
        err_stream=err_buf,
        registry=without_haushalt,
    )
    assert [s.dataset for s in result.skipped_datasets] == ["haushalt"]
    assert result.skipped_datasets[0].toml_path.name == "budget_documents.toml"
    step_names = [s.name for s in recorded]
    assert "release:bevoelkerung" in step_names
    assert "release:finanzstatistik" in step_names
    assert not any(s.dataset == "haushalt" for s in recorded)


def test_l1_test_db_recipe_fails_when_dataset_discovery_fails(tmp_path: Path) -> None:
    """L1: just test-db must exit non-zero instead of running fewer packages if discovery fails."""
    import shutil
    import subprocess
    import sys

    just_bin = shutil.which("just")
    assert just_bin is not None, "just binary must be available"

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    just_calls = tmp_path / "just_calls.json"

    stub_podman = bin_dir / "podman"
    stub_podman.write_text(
        (
            f"#!{sys.executable}\n"
            "import sys\n"
            "cmd = sys.argv[1] if len(sys.argv) > 1 else ''\n"
            "if cmd == 'run':\n"
            "    print('fake-cid-123')\n"
            "elif cmd == 'port':\n"
            "    print('127.0.0.1:54321')\n"
            "elif cmd == 'ps':\n"
            "    print('fake-cid-123')\n"
        ),
        encoding="utf-8",
    )
    stub_podman.chmod(0o755)

    stub_just = bin_dir / "just"
    stub_just.write_text(
        (
            f"#!{sys.executable}\n"
            "import json, pathlib, sys\n"
            f"p = pathlib.Path({str(just_calls)!r})\n"
            "calls = json.loads(p.read_text('utf-8')) if p.is_file() else []\n"
            "calls.append(sys.argv[1:])\n"
            "p.write_text(json.dumps(calls), 'utf-8')\n"
        ),
        encoding="utf-8",
    )
    stub_just.chmod(0o755)

    stub_uv = bin_dir / "uv"
    stub_uv.write_text(
        (
            f"#!{sys.executable}\n"
            "import sys\n"
            "args = sys.argv[1:]\n"
            "if 'secrets.token_hex' in ' '.join(args):\n"
            "    print('deadbeef')\n"
            "elif 'datasets' in args and '--packages' in args:\n"
            "    print('error: broken manifest', file=sys.stderr)\n"
            "    raise SystemExit(1)\n"
        ),
        encoding="utf-8",
    )
    stub_uv.chmod(0o755)

    res = subprocess.run(
        [just_bin, "test-db"],
        cwd=REPO_ROOT,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode != 0, (
        f"just test-db silently succeeded despite discovery failure; calls={just_calls.read_text('utf-8') if just_calls.is_file() else 'none'}"
    )
    assert "broken manifest" in res.stderr, (
        f"the recipe must fail at the discovery, not before it: {res.stderr}"
    )
    assert not just_calls.is_file(), (
        f"just test-system must not run after discovery failure: {just_calls.read_text('utf-8')}"
    )


def test_skip_report_names_an_archive_that_was_not_checked_for_unlisted_files() -> None:
    """A skipped source without a document list exempts its archive; the report must say so."""
    from malenter.pipeline import SkippedDatasetSource, format_skipped_datasets

    unlisted = SkippedDatasetSource(
        dataset="new",
        toml_path=Path("sources/new.toml"),
        reason="unknown",
        archive_key="shared",
        unlisted_check_exempt=True,
    )
    listed = SkippedDatasetSource(
        dataset="other", toml_path=Path("sources/other.toml"), reason="unknown", archive_key="own"
    )
    report = format_skipped_datasets((unlisted, listed))
    assert "archive 'shared' was not checked" in report
    assert "'own'" not in report


def test_l2_generic_register_stays_when_custom_register_does_not_cover_other_datasets(
    tmp_path: Path,
) -> None:
    """L2: a dataset with its own register command must not drop malenter.register for peers without one."""
    pegel_manifest = tmp_path / "pegel" / "dataset.toml"
    pegel_manifest.parent.mkdir(parents=True)
    pegel_manifest.write_text(
        'id = "pegel"\n'
        "order = 40\n\n"
        "[commands.register]\n"
        'module = "pegel"\n'
        'subcommand = ["register"]\n'
        'args = ["--instance", "{instance}"]\n\n'
        "[commands.load]\n"
        'module = "pegel"\n'
        'subcommand = ["load"]\n'
        'args = ["--instance", "{instance}", "--source", "{source}", "--fetched-at", "{fetched_at}", "{file}"]\n\n'
        "[commands.release]\n"
        'module = "pegel"\n'
        'subcommand = ["release"]\n'
        'args = ["--instance", "{instance}", "--out", "{out}", "--released-by", "{released_by}"]\n\n'
        "[compare]\n"
        'required = ["readings.csv"]\n',
        encoding="utf-8",
    )
    pegel_entry = datasets.load_dataset_manifest(pegel_manifest)
    bev_entry = datasets.discover_datasets().require("bevoelkerung")
    registry = datasets.build_registry([bev_entry, pegel_entry])

    arch_dir = tmp_path / "archives"
    (arch_dir / "pop").mkdir(parents=True)
    (arch_dir / "pop" / "pop_2025.xlsx").write_bytes(b"p\n")
    (arch_dir / "pegel").mkdir(parents=True)
    (arch_dir / "pegel" / "daily.csv").write_bytes(b"g\n")

    inst_dir = tmp_path / "instances" / "mixed"
    sources_dir = inst_dir / "sources"
    sources_dir.mkdir(parents=True)
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Muster"\nlevel = "municipality"\n\n'
        f'[archives]\ndatasets = "{arch_dir}"\npop = "{arch_dir / "pop"}"\n'
        f'pegel = "{arch_dir / "pegel"}"\n\n'
        '[datasets.bevoelkerung]\ntitle = "Pop"\ndescription = "Pop."\n'
        'licence = "DL-DE-BY-2.0"\ncadence = "yearly"\n\n'
        '[datasets.pegel]\ntitle = "Pegel"\ndescription = "Pegel."\n'
        'licence = "CC-BY-4.0"\ncadence = "daily"\n',
        encoding="utf-8",
    )
    (sources_dir / "pop.toml").write_text(
        'id = "s_pop"\ndataset = "bevoelkerung"\ntitle = "Pop"\n'
        'publisher = "Office"\naddress = "https://example.invalid"\n'
        '[load]\narchive = "pop"\norder = 10\n'
        '[[load.documents]]\npath = "pop_2025.xlsx"\nfetched_at = "2026-12-25"\n',
        encoding="utf-8",
    )
    (sources_dir / "pegel.toml").write_text(
        'id = "s_pegel"\ndataset = "pegel"\ntitle = "Pegel"\n'
        'publisher = "Office"\naddress = "https://example.invalid"\n'
        '[load]\narchive = "pegel"\norder = 20\n'
        '[[load.documents]]\npath = "daily.csv"\nfetched_at = "2026-12-25"\n',
        encoding="utf-8",
    )

    archives = pipeline.load_instance_archives(inst_dir)
    sources = pipeline.load_pipeline_sources(inst_dir, archives, registry=registry)
    steps = pipeline.build_steps(
        inst_dir,
        sources,
        archives,
        out_dir=tmp_path / "out",
        released_by="Test Operator",
        registry=registry,
    )
    register_steps = [step for step in steps if step.kind == "register"]
    register_modules = [step.command[2] for step in register_steps]
    assert "malenter.register" in register_modules, (
        f"expected malenter.register for bevoelkerung alongside pegel's register, got {register_steps}"
    )
    assert "pegel" in register_modules


def test_l5_broken_entry_point_fails_pipeline_before_running(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """L5: a registered entry point whose package folder/manifest is missing fails closed at pipeline level."""
    from types import SimpleNamespace

    setup = _build_synthetic_instance(tmp_path)
    broken_ep = SimpleNamespace(name="stale_ds", value="missing_pkg_folder_xyz", dist=None)
    monkeypatch.setattr(
        datasets.importlib.metadata,
        "entry_points",
        lambda *, group: [broken_ep] if group == datasets.ENTRY_POINT_GROUP else [],
    )

    rc = malenter_cli.main(["pipeline", "--instance", str(setup.instance_dir), "--plan"])
    assert rc == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "dataset.toml" in captured.err
    assert "stale_ds" in captured.err


def test_l6_plan_notes_load_only_dataset_without_release_command(tmp_path: Path) -> None:
    """L6: a dataset declaring load without [commands.release] emits the one-line load-only note."""
    archive_dir = tmp_path / "datasets" / "DEMO" / "SENSORS"
    (archive_dir / "2026.csv").parent.mkdir(parents=True, exist_ok=True)
    (archive_dir / "2026.csv").write_bytes(b"ts,val\n2026-01-01,1\n")

    inst_dir = tmp_path / "instances" / "demo"
    (inst_dir / "sources").mkdir(parents=True, exist_ok=True)
    (inst_dir / "instance.toml").write_text(
        f'state = "SH"\n\n[area]\nars = "990550028028"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        f'[archives]\ndatasets = "{tmp_path / "datasets"}"\nsensors = "{archive_dir}"\n\n'
        '[datasets.demo_load_only]\ntitle = "Demo sensors"\ndescription = "Load-only test."\n'
        'licence = "CC-BY-4.0"\ncadence = "daily"\n',
        encoding="utf-8",
    )
    (inst_dir / "sources" / "demo_sensors.toml").write_text(
        'id = "demo_sensors"\ndataset = "demo_load_only"\ntitle = "Sensors"\n'
        'publisher = "Demo Office"\naddress = "https://example.invalid/sensors"\n'
        'licence = "CC-BY-4.0"\n\n[load]\narchive = "sensors"\norder = 10\n\n'
        '[[load.documents]]\npath = "2026.csv"\nfetched_at = "2026-12-25"\n',
        encoding="utf-8",
    )

    manifest_path = tmp_path / "demo_dataset.toml"
    manifest_path.write_text(
        'id = "demo_load_only"\norder = 10\n\n[commands.load]\n'
        'module = "demo_load_only"\nsubcommand = ["load"]\nrecipe = "demo-load"\n'
        'args = ["--instance", "{instance}", "{file}"]\n',
        encoding="utf-8",
    )
    load_only_entry = datasets.load_dataset_manifest(manifest_path)
    registry = datasets.build_registry([load_only_entry])

    buf = io.StringIO()
    res = pipeline.run_pipeline(
        inst_dir,
        out_dir=tmp_path / "out",
        plan_only=True,
        stream=buf,
        registry=registry,
    )
    assert any(s.kind == "load" and s.dataset == "demo_load_only" for s in res.steps)
    assert not any(s.kind == "release" and s.dataset == "demo_load_only" for s in res.steps)
    assert "No release step declared (load only): demo_load_only" in buf.getvalue()


def test_a_folder_left_out_as_a_whole_accounts_for_every_file_below_it(tmp_path: Path) -> None:
    """A skipped folder covers its files; a file beside it is still reported as unlisted."""
    root = tmp_path / "portal"
    draft = root / "2026-12-28" / "draft"
    (draft / "indicators").mkdir(parents=True)
    (draft / "lines.json").write_text("{}", encoding="utf-8")
    (draft / "indicators" / "1.json").write_text("{}", encoding="utf-8")
    spec = pipeline.SourceLoadSpec(
        stem="portal",
        source_id="portal",
        dataset="haushalt",
        archive_key="portal",
        order=1,
        toml_path=tmp_path / "portal.toml",
        state_path=tmp_path / "portal.state.json",
        documents=(),
        skipped=(
            pipeline.SkippedDocument(
                source_stem="portal",
                archive_key="portal",
                archive_path="2026-12-28/draft",
                resolved_path=draft,
                skip_reason="Draft that was not adopted.",
            ),
        ),
    )
    pipeline.validate_archives([spec], {"portal": root})

    (root / "2026-12-28" / "new.json").write_text("{}", encoding="utf-8")
    with pytest.raises(pipeline.ArchiveError, match=r"new\.json"):
        pipeline.validate_archives([spec], {"portal": root})
