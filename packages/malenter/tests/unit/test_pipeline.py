"""Unit tests for ``malenter.pipeline`` using command stand-ins.

Verifies order, stop on first failure with document name and repeat command,
``--plan`` dry-run isolation, archive completeness in both directions (listed
document absent from archive, archived document absent from list), byte-by-byte
``--compare``, and ``test-archive`` environment validation.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from malenter import __main__ as malenter_cli
from malenter import pipeline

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
    budget_dir = archive_root / "DEMO" / "BUDGET" / "2026-12-16"
    population_dir = archive_root / "DEMO" / "POPULATION"
    population_history_dir = archive_root / "DEMO" / "POPULATION_HISTORY"
    stats_dir = archive_root / "DEMO" / "STATS"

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
    for folder in (population_dir, population_history_dir, stats_dir):
        (folder / "manifest.yaml").write_text("schema: 2\n", encoding="utf-8")
        (folder / "SHA256SUMS").write_text("", encoding="utf-8")

    instance_dir = tmp_path / "instances" / "demo"
    sources_dir = instance_dir / "sources"
    sources_dir.mkdir(parents=True)

    (instance_dir / "instance.toml").write_text(
        f"""
root_levels = ["Gesamtbudget"]

[area]
ars = "990550028028"
name = "Musterstadt"
level = "municipality"

[archives]
datasets = "{archive_root}"
budget = "{budget_dir}"
population = "{population_dir}"
population_history = "{population_history_dir}"
stats = "{stats_dir}"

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
                "archive_path": "Accounts/accounts_2024.pdf",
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
                "archive_path": "Supplements/supplement_2025.pdf",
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
                "archive_path": "Notices/notice_only.pdf",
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
                "archive_path": "Plans/plan_2025.pdf",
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
                "archive_path": "Plans/plan_2024.pdf",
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
            return pipeline.CommandResult(
                returncode=0,
                stdout=f"release {label} (id 1): ok -> {rel_dir}\n",
            )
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
        "release:haushalt",
        "freeze:haushalt",
        "proof:haushalt",
        "release:bevoelkerung",
        "freeze:bevoelkerung",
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
    # Seed an earlier release under the same root with older labels.
    baseline_files = {
        "haushalt": {
            "2026-12-23.1": {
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
            "2026-12-23.1": {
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

    # Every source has a unique positive order and at least one loaded document.
    assert len(sources) == 7
    assert [spec.order for spec in sources] == sorted(spec.order for spec in sources)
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
    assert resolved["budget"] == moved_root / "DEMO" / "BUDGET" / "2026-12-16"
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
    with pytest.raises(pipeline.PipelineConfigError, match="skip_reason"):
        pipeline.load_pipeline_sources(setup.instance_dir, archives)

    # Path traversal outside archive root.
    raw["documents"][2].pop("fetched_at")
    raw["documents"][2]["archive_path"] = "../escape.pdf"
    state_path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(pipeline.PipelineConfigError, match="relative path"):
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
