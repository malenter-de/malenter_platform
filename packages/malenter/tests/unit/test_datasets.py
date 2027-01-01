"""Unit tests for ``malenter.datasets`` manifest discovery and validation."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from malenter import datasets

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMA_PATH = REPO_ROOT / "spec" / "dataset.schema.json"


def _minimal_manifest_toml(
    *,
    dataset_id: str = "sample",
    order: int = 10,
    extra_top: str = "",
    source_block: str = "",
    load_args: str = '["--instance", "{instance}", "--source", "{source}", "--fetched-at", "{fetched_at}", "{file}"]',
    release_args: str = '["--instance", "{instance}", "--out", "{out}", "--released-by", "{released_by}"]',
    extra_commands: str = "",
    compare_block: str = 'required = ["items.csv"]',
    test_archives_block: str = "",
) -> str:
    return (
        f'id = "{dataset_id}"\n'
        f"order = {order}\n"
        f"{extra_top}\n"
        f"{source_block}\n"
        "[commands.load]\n"
        f'module = "{dataset_id}"\n'
        'subcommand = ["load"]\n'
        f"args = {load_args}\n\n"
        "[commands.release]\n"
        f'module = "{dataset_id}"\n'
        'subcommand = ["release"]\n'
        f"args = {release_args}\n"
        'note_args = ["--note", "{note}"]\n'
        f"{extra_commands}\n"
        "[compare]\n"
        f"{compare_block}\n"
        f"{test_archives_block}\n"
    )


def test_installed_manifests_match_schema_and_discover_in_order() -> None:
    """Every installed dataset.toml validates against spec/dataset.schema.json and loads in order."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    registry = datasets.discover_datasets()
    assert registry.ids() == (
        "bevoelkerung",
        "haushalt",
        "finanzstatistik",
        "termine",
        "wahlen",
        "beteiligungen",
    )

    for entry in registry.entries:
        raw = tomllib.loads(entry.manifest_path.read_text(encoding="utf-8"))
        errors = list(validator.iter_errors(raw))
        assert errors == [], f"{entry.manifest_path} failed schema validation: {errors}"

    assert registry.test_archive_env_keys() == (
        ("POPULATION_ARCHIVE", ("population",)),
        ("POPULATION_HISTORY_ARCHIVE", ("population_history",)),
        ("BUDGET_PDF_ARCHIVE", ("budget_pdf_archive", "budget")),
        ("FINANZSTATISTIK_ARCHIVE", ("datasets",)),
        ("ELECTION_FILES_FEDERAL_ARCHIVE", ("bundeswahlleiterin",)),
        ("ELECTION_FILES_STATISTIK_NORD_ARCHIVE", ("statistik_nord",)),
        ("ELECTION_FILES_WAHLEN_SH_ARCHIVE", ("wahlen_sh",)),
        ("ELECTION_FILES_KREIS_OH_ARCHIVE", ("kreis_oh",)),
        ("ELECTION_FILES_KREIS_PLOEN_ARCHIVE", ("kreis_ploen",)),
        ("ELECTION_FILES_MALENTE_ARCHIVE", ("malente_de",)),
        ("ELECTION_FILES_GERDA_ARCHIVE", ("gerda",)),
        ("ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE", ("statistische_bibliothek",)),
        ("ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE", ("bundeswahlleiterin_laender",)),
    )
    assert registry.archive_fixtures() == frozenset(
        {
            "archive",
            "population_archive",
            "population_history_archive",
            "finanzstatistik_archive",
            "federal_archive",
            "statistik_nord_archive",
            "wahlen_sh_archive",
            "kreis_oh_archive",
            "kreis_ploen_archive",
            "malente_archive",
            "gerda_archive",
            "statistische_bibliothek_archive",
            "bundeswahlleiterin_laender_archive",
        }
    )
    assert registry.workspace_package_dirs(REPO_ROOT) == (
        Path("packages/bevoelkerung"),
        Path("packages/haushalt"),
        Path("packages/finanzstatistik"),
        Path("packages/termine"),
        Path("packages/wahlen"),
        Path("packages/beteiligungen"),
    )


def test_discovery_imports_no_application_and_no_reader() -> None:
    """Discovering dataset manifests in a fresh interpreter imports no application or reader."""
    script = (
        "import json, sys\n"
        "from malenter import _archive_plugin, datasets, pipeline\n"
        "reg = datasets.discover_datasets()\n"
        "fixtures = _archive_plugin.archive_fixtures()\n"
        "env_keys = pipeline.test_archive_env_keys(reg)\n"
        "forbidden = {'haushalt', 'bevoelkerung', 'finanzstatistik', 'termine', 'wahlen', "
        "'beteiligungen', "
        "'budget_pdf', 'haushaltsrecht', 'election_files', 'event_feeds'}\n"
        "imported = sorted(m for m in sys.modules if m.split('.', 1)[0] in forbidden)\n"
        "print(json.dumps({'ids': list(reg.ids()), 'imported': imported, "
        "'fixtures': sorted(fixtures), 'env_count': len(env_keys)}))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["ids"] == [
        "bevoelkerung",
        "haushalt",
        "finanzstatistik",
        "termine",
        "wahlen",
        "beteiligungen",
    ]
    assert payload["imported"] == []
    assert payload["env_count"] == 13


def test_duplicate_dataset_id_rejected_naming_both_files(tmp_path: Path) -> None:
    """Two entries sharing one id raise DatasetRegistryError naming both manifest files."""
    first = tmp_path / "pkg_a" / "dataset.toml"
    second = tmp_path / "pkg_b" / "dataset.toml"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_text(_minimal_manifest_toml(dataset_id="dup", order=10), encoding="utf-8")
    second.write_text(_minimal_manifest_toml(dataset_id="dup", order=20), encoding="utf-8")

    entry_a = datasets.load_dataset_manifest(first)
    entry_b = datasets.load_dataset_manifest(second)
    with pytest.raises(datasets.DatasetRegistryError) as exc_info:
        datasets.build_registry([entry_a, entry_b])

    message = str(exc_info.value)
    assert str(first.resolve()) in message
    assert str(second.resolve()) in message
    assert "dup" in message


def test_duplicate_test_archive_env_and_fixture_rejected_naming_files(tmp_path: Path) -> None:
    """Duplicate test_archives env or fixture across entries fails naming both manifests."""
    first = tmp_path / "a" / "dataset.toml"
    second = tmp_path / "b" / "dataset.toml"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    ta_env = '[[test_archives]]\nenv = "SHARED_ARCHIVE"\narchive_keys = ["a"]\nfixture = "fix_a"\n'
    ta_dup_env = (
        '[[test_archives]]\nenv = "SHARED_ARCHIVE"\narchive_keys = ["b"]\nfixture = "fix_b"\n'
    )
    first.write_text(
        _minimal_manifest_toml(dataset_id="alpha", order=10, test_archives_block=ta_env),
        encoding="utf-8",
    )
    second.write_text(
        _minimal_manifest_toml(dataset_id="beta", order=20, test_archives_block=ta_dup_env),
        encoding="utf-8",
    )
    with pytest.raises(datasets.DatasetRegistryError, match="SHARED_ARCHIVE") as exc_env:
        datasets.build_registry(
            [datasets.load_dataset_manifest(first), datasets.load_dataset_manifest(second)]
        )
    assert str(first.resolve()) in str(exc_env.value)
    assert str(second.resolve()) in str(exc_env.value)

    ta_dup_fix = (
        '[[test_archives]]\nenv = "BETA_ARCHIVE"\narchive_keys = ["b"]\nfixture = "fix_a"\n'
    )
    second.write_text(
        _minimal_manifest_toml(dataset_id="beta", order=20, test_archives_block=ta_dup_fix),
        encoding="utf-8",
    )
    with pytest.raises(datasets.DatasetRegistryError, match="fix_a") as exc_fix:
        datasets.build_registry(
            [datasets.load_dataset_manifest(first), datasets.load_dataset_manifest(second)]
        )
    assert str(first.resolve()) in str(exc_fix.value)
    assert str(second.resolve()) in str(exc_fix.value)


@pytest.mark.parametrize(
    ("case_name", "toml_kwargs", "expected_fragment", "schema_rejects"),
    [
        (
            "unknown_top_field",
            {"extra_top": 'mystery = "value"'},
            "unknown field 'mystery'",
            True,
        ),
        (
            "unknown_source_field",
            {"source_block": "[source]\nrequire_year = false\nbogus = 1"},
            "unknown field 'source.bogus'",
            True,
        ),
        (
            "unknown_command_step",
            {
                "extra_commands": (
                    '\n[commands.publish]\nmodule = "sample"\nargs = ["--instance", "{instance}"]\n'
                )
            },
            "unknown field 'commands.publish'",
            True,
        ),
        (
            "unknown_command_field",
            {
                "extra_commands": (
                    '\n[commands.freeze]\nmodule = "sample"\nargs = []\nextra = true\n'
                )
            },
            "unknown field 'commands.freeze.extra'",
            True,
        ),
        (
            "registers_all_non_bool",
            {
                "extra_commands": (
                    '\n[commands.register]\nmodule = "sample"\n'
                    'registers_all = "yes"\nargs = ["--instance", "{instance}"]\n'
                )
            },
            "commands.register.registers_all",
            True,
        ),
        (
            "registers_all_on_wrong_step",
            {
                "extra_commands": (
                    '\n[commands.freeze]\nmodule = "sample"\nregisters_all = true\nargs = []\n'
                )
            },
            "unknown field 'commands.freeze.registers_all'",
            True,
        ),
        (
            "unknown_compare_field",
            {"compare_block": 'required = ["items.csv"]\nunknown_group = ["x.csv"]'},
            "unknown field 'compare.unknown_group'",
            True,
        ),
        (
            "unknown_test_archive_field",
            {
                "test_archives_block": (
                    '[[test_archives]]\nenv = "SAMPLE_ARCHIVE"\n'
                    'archive_keys = ["sample"]\nfixture = "sample_archive"\nextra = 1\n'
                )
            },
            "unknown field 'test_archives[0].extra'",
            True,
        ),
        (
            "unknown_placeholder",
            {"load_args": '["--instance", "{instance}", "--who", "{nobody_fills_this}"]'},
            "{nobody_fills_this}",
            False,
        ),
        (
            "wrong_step_placeholder",
            {"release_args": '["--instance", "{instance}", "--archive", "{archive}"]'},
            "{archive}",
            False,
        ),
        (
            "note_placeholder_in_release_args",
            {"release_args": '["--instance", "{instance}", "--note", "{note}"]'},
            "{note}",
            False,
        ),
        (
            "year_placeholder_without_require_year",
            {
                "source_block": "[source]\nrequire_year = false",
                "load_args": '["--year", "{year}", "{file}"]',
            },
            "{year}",
            False,
        ),
        (
            "year_flag_placeholder_without_flag_config",
            {
                "source_block": "[source]\nrequire_year = true",
                "load_args": '["{year_flag}", "{year}", "{file}"]',
            },
            "{year_flag}",
            False,
        ),
        (
            "malformed_placeholder_syntax",
            {"load_args": '["--instance", "{unclosed"]'},
            "malformed placeholder",
            False,
        ),
        (
            "empty_placeholder_syntax",
            {"load_args": '["--instance", "{}"]'},
            "unsupported placeholder",
            False,
        ),
        (
            "overlapping_compare_files",
            {"compare_block": 'required = ["items.csv"]\noptional = ["items.csv"]'},
            "items.csv",
            False,
        ),
    ],
)
def test_invalid_manifest_reports_file_name_and_reason(
    tmp_path: Path,
    case_name: str,
    toml_kwargs: dict[str, str],
    expected_fragment: str,
    schema_rejects: bool,
) -> None:
    """Every unknown field or unfillable placeholder fails with a sentence naming the file."""
    manifest = tmp_path / case_name / "dataset.toml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(_minimal_manifest_toml(**toml_kwargs), encoding="utf-8")

    if schema_rejects:
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        raw = tomllib.loads(manifest.read_text(encoding="utf-8"))
        assert list(jsonschema.Draft202012Validator(schema).iter_errors(raw)), (
            f"spec/dataset.schema.json unexpectedly accepted invalid case {case_name!r}"
        )

    with pytest.raises(datasets.DatasetRegistryError) as exc_info:
        datasets.load_dataset_manifest(manifest)

    message = str(exc_info.value)
    assert str(manifest) in message
    assert expected_fragment in message


def test_missing_manifest_for_entry_point_names_expected_file(tmp_path: Path) -> None:
    """An entry point whose package lacks dataset.toml fails with the expected file path."""
    ep = SimpleNamespace(name="ghost", value="nonexistent_pkg_xyz", dist=None)
    with pytest.raises(datasets.DatasetRegistryError) as exc_info:
        datasets.discover_datasets(entry_points=[ep])
    message = str(exc_info.value)
    assert "dataset.toml" in message
    assert "ghost" in message


def test_command_spec_builds_default_and_named_repeat_commands(tmp_path: Path) -> None:
    """Omitted recipe defaults to 'just dataset <id> <step>'; named recipe uses 'just <recipe>'."""
    manifest = tmp_path / "dataset.toml"
    manifest.write_text(_minimal_manifest_toml(dataset_id="sample", order=10), encoding="utf-8")
    entry = datasets.load_dataset_manifest(manifest)

    values = {
        "instance": "instances/demo",
        "source": "readings",
        "fetched_at": "2026-12-25",
        "file": "/data/a.csv",
    }
    assert entry.load.build_command("PY", values) == (
        "PY",
        "-m",
        "sample",
        "load",
        "--instance",
        "instances/demo",
        "--source",
        "readings",
        "--fetched-at",
        "2026-12-25",
        "/data/a.csv",
    )
    assert entry.load.build_repeat_command("sample", values) == (
        "just",
        "dataset",
        "sample",
        "load",
        "--instance",
        "instances/demo",
        "--source",
        "readings",
        "--fetched-at",
        "2026-12-25",
        "/data/a.csv",
    )


def test_manifest_without_release_is_valid_and_rejects_compare_or_freeze(tmp_path: Path) -> None:
    """L2: commands.release and compare are optional for load-only datasets; freeze/compare require release."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    load_only = (
        'id = "loadonly"\n'
        "order = 99\n"
        "[commands.load]\n"
        'module = "loadonly"\n'
        'subcommand = ["load"]\n'
        'args = ["--instance", "{instance}", "--source", "{source}", "--fetched-at", "{fetched_at}", "{file}"]\n'
    )
    valid_path = tmp_path / "valid" / "dataset.toml"
    valid_path.parent.mkdir(parents=True)
    valid_path.write_text(load_only, encoding="utf-8")
    assert list(validator.iter_errors(tomllib.loads(load_only))) == []
    entry = datasets.load_dataset_manifest(valid_path)
    assert entry.release is None
    assert entry.compare is None

    # compare without commands.release must be rejected by both schema and loader.
    bad_cmp_text = load_only + '\n[compare]\nrequired = ["items.csv"]\n'
    bad_cmp = tmp_path / "bad_cmp" / "dataset.toml"
    bad_cmp.parent.mkdir(parents=True)
    bad_cmp.write_text(bad_cmp_text, encoding="utf-8")
    assert list(validator.iter_errors(tomllib.loads(bad_cmp_text)))
    with pytest.raises(datasets.DatasetRegistryError, match="compare"):
        datasets.load_dataset_manifest(bad_cmp)

    # commands.freeze without commands.release must be rejected by both schema and loader.
    bad_frz_text = load_only + '\n[commands.freeze]\nmodule = "loadonly"\nargs = []\n'
    bad_frz = tmp_path / "bad_frz" / "dataset.toml"
    bad_frz.parent.mkdir(parents=True)
    bad_frz.write_text(bad_frz_text, encoding="utf-8")
    assert list(validator.iter_errors(tomllib.loads(bad_frz_text)))
    with pytest.raises(datasets.DatasetRegistryError, match="freeze"):
        datasets.load_dataset_manifest(bad_frz)


def test_only_a_conftest_reads_the_variable_of_an_archive() -> None:
    """``just test-archive`` keeps the tests that ask for a declared archive fixture.

    A test that reads the variable itself is skipped by ``just test`` and deselected by
    ``just test-archive``: it runs under no command at all.
    """
    reads = re.compile(r"""environ(?:\.get\(|\[)\s*["'][A-Z_]*ARCHIVE["']""")
    repo = Path(__file__).resolve().parents[4]
    found = [
        path.relative_to(repo).as_posix()
        for path in sorted(repo.glob("packages/*/tests/**/*.py"))
        if path.name != "conftest.py" and reads.search(path.read_text(encoding="utf-8"))
    ]
    assert found == []


def test_source_sources_provider_validates_against_schema_and_loader(tmp_path: Path) -> None:
    """Optional ``source.sources_provider`` accepts ``module:callable`` and rejects invalid forms."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    base = _minimal_manifest_toml(dataset_id="sample", order=50)
    valid_text = base + '\n[source]\nsources_provider = "sample.provider:collect"\n'
    valid_path = tmp_path / "valid_provider" / "dataset.toml"
    valid_path.parent.mkdir(parents=True)
    valid_path.write_text(valid_text, encoding="utf-8")
    assert list(validator.iter_errors(tomllib.loads(valid_text))) == []
    entry = datasets.load_dataset_manifest(valid_path)
    assert entry.source.sources_provider == "sample.provider:collect"

    bad_text = base + '\n[source]\nsources_provider = "not_a_colon_ref"\n'
    bad_path = tmp_path / "bad_provider" / "dataset.toml"
    bad_path.parent.mkdir(parents=True)
    bad_path.write_text(bad_text, encoding="utf-8")
    assert list(validator.iter_errors(tomllib.loads(bad_text)))
    with pytest.raises(datasets.DatasetRegistryError, match="sources_provider"):
        datasets.load_dataset_manifest(bad_path)
