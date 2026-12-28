"""Unit tests for ``haushalt.release`` file export, summary formatting and CLI."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import jsonschema
import polars as pl
import pytest
import yaml

from haushalt import release as release_mod
from haushalt.answers import PublishedRelease
from haushalt.release import (
    AMOUNTS_COLUMNS,
    DOCUMENTS_COLUMNS,
    UNITS_COLUMNS,
    HeldBackTable,
    PlanReleaseSummary,
    ReleaseError,
    ReleaseResult,
    format_release_summary,
    main,
    write_release_files,
)
from haushalt.structure import ColumnKey, ColumnMismatch, PlanUnit, ResultTotals, UnitMismatch
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter import config

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _no_portal_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Release from printed documents alone: the fake cursors here know no portal answers.

    ``tests/system/test_account_figures.py`` releases with them, on PostgreSQL.
    """
    monkeypatch.setattr(release_mod, "attach_account_figures", lambda *_args, **_kwargs: (None, ()))


SPEC_TABLES_DIR = Path(__file__).resolve().parents[4] / "spec" / "tables"


def _spec_columns_without_release_id(filename: str) -> tuple[str, ...]:
    """Read column names from a ``spec/tables/*.yaml`` file without external YAML deps."""
    lines = (SPEC_TABLES_DIR / filename).read_text(encoding="utf-8").splitlines()
    columns: list[str] = []
    for line in lines:
        if line.startswith("  - name: "):
            name = line.removeprefix("  - name: ").strip().strip('"').strip("'")
            if name != "release_id":
                columns.append(name)
    return tuple(columns)


def test_csv_column_lists_match_published_table_specs() -> None:
    assert _spec_columns_without_release_id("published.haushalt_amount.yaml") == AMOUNTS_COLUMNS
    assert _spec_columns_without_release_id("published.haushalt_unit.yaml") == UNITS_COLUMNS
    assert _spec_columns_without_release_id("published.haushalt_document.yaml") == DOCUMENTS_COLUMNS


def test_write_release_files_formats_csv_license_and_manifest_hashes(tmp_path: Path) -> None:
    released_at = datetime(2026, 12, 17, 14, 30, 0, tzinfo=UTC)
    fetched_at = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
    sha = "a" * 64

    amounts_rows = [
        (
            "999990000000",
            2026,
            "result",
            "produktgruppe-111",
            1,
            1,
            1,
            None,
            None,
            False,
            ["40", "41"],
            "Steuern, allgemein",
            6,
            "plan",
            2026,
            125000,
            "exact",
            sha,
            12,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
        ),
        (
            "999990000000",
            2026,
            "result",
            "produktgruppe-111",
            1,
            2,
            1,
            "4012000",
            True,
            False,
            [],
            "Grundsteuer B",
            6,
            "plan",
            None,
            125000,
            "rounding",
            sha,
            12,
            None,
            None,
            None,
            None,
            None,
            "account",
            "4012000",
            None,
            None,
            None,
        ),
    ]
    units_rows = [
        (
            2026,
            "gesamtbudget",
            "Gesamtbudget",
            None,
            None,
            "Gesamthaushalt",
            None,
            True,
            None,
            None,
            None,
        ),
        (
            2026,
            "produktgruppe-111",
            "Produktgruppe",
            "111",
            "1.1.1",
            "Verwaltung",
            "gesamtbudget",
            False,
            None,
            None,
            None,
        ),
    ]
    documents_rows = [
        (
            2026,
            "budget_plan",
            "Haushaltsplan 2026 der Stadt Musterstadt",
            "https://example.invalid/Haushaltsplan_2026.pdf",
            sha,
            42,
            fetched_at,
            5,
            1,
            None,
            None,
        )
    ]

    held_back_entries = (
        HeldBackTable(
            unit_slug="produktgruppe-111",
            level="Produktgruppe",
            key="111",
            statement="financial",
            part=1,
            reason="check failed (row 36 off)",
            plan_year=2026,
            unit_name="Verwaltung",
        ),
    )

    release_dir = write_release_files(
        tmp_path,
        label="2026-12-17.1",
        released_at=released_at,
        licence="CC-BY-4.0",
        ars="999990000000",
        area_name="Musterstadt",
        note="Initial release",
        amounts_rows=amounts_rows,
        units_rows=units_rows,
        documents_rows=documents_rows,
        project_name="Open Budget Test",
        held_back=held_back_entries,
    )

    assert release_dir == tmp_path / "haushalt" / "2026-12-17.1"
    expected_files = {
        "amounts.csv",
        "amounts.parquet",
        "units.csv",
        "documents.csv",
        "datapackage.json",
        "LICENSE.txt",
        "manifest.json",
    }
    assert {p.name for p in release_dir.iterdir()} == expected_files

    # Check LF-only line endings and exact CSV formatting rules.
    for csv_name in ("amounts.csv", "units.csv", "documents.csv"):
        raw_bytes = (release_dir / csv_name).read_bytes()
        assert b"\r\n" not in raw_bytes
        assert raw_bytes.endswith(b"\n")

    with (release_dir / "amounts.csv").open("r", encoding="utf-8", newline="") as fh:
        parsed_amounts = list(csv.reader(fh))
    assert tuple(parsed_amounts[0]) == AMOUNTS_COLUMNS
    assert parsed_amounts[1] == [
        "999990000000",
        "2026",
        "result",
        "produktgruppe-111",
        "1",
        "1",
        "1",
        "",
        "",
        "false",
        "40 41",
        "Steuern, allgemein",
        "6",
        "plan",
        "2026",
        "125000",
        "exact",
        sha,
        "12",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
    ]
    assert parsed_amounts[2][7:11] == ["4012000", "true", "false", ""]
    assert parsed_amounts[2][14] == ""

    with (release_dir / "units.csv").open("r", encoding="utf-8", newline="") as fh:
        parsed_units = list(csv.reader(fh))
    assert tuple(parsed_units[0]) == UNITS_COLUMNS
    assert parsed_units[1] == [
        "2026",
        "gesamtbudget",
        "Gesamtbudget",
        "",
        "",
        "Gesamthaushalt",
        "",
        "true",
        "",
        "",
        "",
    ]
    assert parsed_units[2] == [
        "2026",
        "produktgruppe-111",
        "Produktgruppe",
        "111",
        "1.1.1",
        "Verwaltung",
        "gesamtbudget",
        "false",
        "",
        "",
        "",
    ]

    with (release_dir / "documents.csv").open("r", encoding="utf-8", newline="") as fh:
        parsed_docs = list(csv.reader(fh))
    assert tuple(parsed_docs[0]) == DOCUMENTS_COLUMNS
    assert parsed_docs[1][6] == "2026-12-16T12:00:00+00:00"
    assert parsed_docs[1][7:9] == ["5", "1"]

    # LICENSE.txt names CC BY 4.0, municipality as figure source, and project as reader.
    license_text = (release_dir / "LICENSE.txt").read_text(encoding="utf-8")
    assert "CC BY 4.0" in license_text
    assert "CC-BY-4.0" in license_text
    assert "Musterstadt" in license_text
    assert "999990000000" in license_text
    assert "Open Budget Test" in license_text

    # manifest.json holds release metadata and exact byte size + SHA-256 of every file.
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataset"] == "haushalt"
    assert manifest["release"] == "2026-12-17.1"
    assert manifest["released_at"] == "2026-12-17T14:30:00+00:00"
    assert manifest["licence"] == "CC-BY-4.0"
    assert manifest["area"] == {"ars": "999990000000", "name": "Musterstadt"}
    assert manifest["note"] == "Initial release"
    assert manifest["held_back"] == [
        {
            "plan_year": 2026,
            "unit": {
                "slug": "produktgruppe-111",
                "level": "Produktgruppe",
                "key": "111",
                "name": "Verwaltung",
            },
            "statement": "financial",
            "part": 1,
            "reason": "check failed (row 36 off)",
        }
    ]
    manifest_files = {entry["path"]: entry for entry in manifest["files"]}
    assert [entry["path"] for entry in manifest["files"]] == [
        "LICENSE.txt",
        "amounts.csv",
        "amounts.parquet",
        "datapackage.json",
        "documents.csv",
        "units.csv",
    ]
    for filename, entry in manifest_files.items():
        content = (release_dir / filename).read_bytes()
        assert entry["bytes"] == len(content)
        assert entry["sha256"] == hashlib.sha256(content).hexdigest()

    # Refuses to overwrite an existing release folder.
    with pytest.raises(ReleaseError, match="already exists"):
        write_release_files(
            tmp_path,
            label="2026-12-17.1",
            released_at=released_at,
            licence="CC-BY-4.0",
            ars="999990000000",
            area_name="Musterstadt",
            note=None,
            amounts_rows=[],
            units_rows=[],
            documents_rows=[],
        )


def test_format_release_summary_includes_units_held_back_verdict_and_totals() -> None:
    bad_unit = PlanUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamt")
    mismatch = UnitMismatch(
        unit=bad_unit,
        mismatches=(
            ColumnMismatch(
                column=ColumnKey("plan", 2025),
                printed=ResultTotals(1000, 900, 100),
                computed=ResultTotals(950, 900, 50),
                tolerance=0,
                leaf_count=2,
            ),
        ),
    )
    result = ReleaseResult(
        released=True,
        release_id=3,
        label="2026-12-17.1",
        released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
        released_by="tester",
        licence="CC-BY-4.0",
        note="check",
        out_dir=Path("/tmp/out/haushalt/2026-12-17.1"),
        plans=(
            PlanReleaseSummary(
                plan_year=2025,
                load_id=1,
                document_sha256="a" * 64,
                released=False,
                units=3,
                tables_released=0,
                held_back_tables=(),
                structure_mismatches=(mismatch,),
                totals={ColumnKey("plan", 2025): ResultTotals(950, 900, 50)},
                plan_year_totals=ResultTotals(950, 900, 50),
                rejection_reason="structure check failed",
            ),
            PlanReleaseSummary(
                plan_year=2026,
                load_id=2,
                document_sha256="b" * 64,
                released=True,
                units=5,
                tables_released=4,
                held_back_tables=(
                    HeldBackTable(
                        unit_slug="produktbudget-120101",
                        level="Produktbudget",
                        key="120101",
                        statement="financial",
                        part=1,
                        reason="check incomplete",
                    ),
                ),
                structure_mismatches=(),
                totals={ColumnKey("plan", 2026): ResultTotals(2000, 1800, 200)},
                plan_year_totals=ResultTotals(2000, 1800, 200),
            ),
        ),
    )

    text = format_release_summary(result)
    assert "release 2026-12-17.1 (id 3): 1 of 2 plan(s) released" in text
    assert "plan 2025 [not released (structure check failed)]: 3 units" in text
    assert "structure check: failed (1 unit(s) off)" in text
    assert "printed (income=1000, expenses=900, result=100)" in text
    assert "leaves (income=950, expenses=900, result=50)" in text
    assert "plan 2026 [released]: 5 units, 4 tables released, 1 held back" in text
    assert "structure check: ok" in text
    assert "totals 2026: income 2000 EUR, expenses 1800 EUR, result 200 EUR" in text
    assert "Produktbudget 120101 (financial part 1): check incomplete" in text


def test_cli_exit_codes_and_error_handling(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Missing MALENTER_DATABASE_URL exits 1.
    def fail_db_url() -> str:
        msg = "MALENTER_DATABASE_URL is not set"
        raise config.ConfigError(msg)

    monkeypatch.setattr(config, "database_url", fail_db_url)
    rc = main(
        ["--instance", str(musterstadt_dir), "--out", str(tmp_path), "--released-by", "tester"]
    )
    assert rc == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "MALENTER_DATABASE_URL" in captured.err

    # Mock DB connection and release() to verify exit 0 when released and 1 when not.
    monkeypatch.setattr(config, "database_url", lambda: "postgresql://u:p@127.0.0.1:5433/db")

    class _DummyConn:
        def __enter__(self) -> _DummyConn:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

    monkeypatch.setattr(release_mod.psycopg, "connect", lambda _url: _DummyConn())

    def fake_release(*_args: Any, **_kwargs: Any) -> ReleaseResult:
        return ReleaseResult(
            released=False,
            release_id=None,
            label=None,
            released_at=None,
            released_by="tester",
            licence="CC-BY-4.0",
            note=None,
            out_dir=None,
            plans=(),
        )

    monkeypatch.setattr(release_mod, "release", fake_release)
    assert (
        main(
            [
                "--instance",
                str(musterstadt_dir),
                "--out",
                str(tmp_path),
                "--released-by",
                "tester",
            ]
        )
        == 1
    )
    assert "no release written" in capsys.readouterr().out

    def fake_release_ok(*_args: Any, **_kwargs: Any) -> ReleaseResult:
        return ReleaseResult(
            released=True,
            release_id=1,
            label="2026-12-17.1",
            released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
            released_by="tester",
            licence="CC-BY-4.0",
            note="ok",
            out_dir=tmp_path / "haushalt" / "2026-12-17.1",
            plans=(
                PlanReleaseSummary(
                    plan_year=2026,
                    load_id=1,
                    document_sha256="a" * 64,
                    released=True,
                    units=2,
                    tables_released=2,
                    held_back_tables=(),
                    structure_mismatches=(),
                    totals={ColumnKey("plan", 2026): ResultTotals(100, 80, 20)},
                    plan_year_totals=ResultTotals(100, 80, 20),
                ),
            ),
        )

    monkeypatch.setattr(release_mod, "release", fake_release_ok)
    assert (
        main(
            [
                "--instance",
                str(musterstadt_dir),
                "--out",
                str(tmp_path),
                "--released-by",
                "tester",
                "--note",
                "ok",
            ]
        )
        == 0
    )
    out_ok = capsys.readouterr().out
    assert "release 2026-12-17.1 (id 1)" in out_ok
    assert "totals 2026: income 100 EUR, expenses 80 EUR, result 20 EUR" in out_ok


def test_cli_require_complete_exits_nonzero_on_unreleased_plan_or_held_back_supplement(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--require-complete fails on partial plans or held-back supplements and passes when complete."""
    from haushalt.supplement import HeldBackSupplement

    monkeypatch.setattr(config, "database_url", lambda: "postgresql://u:p@127.0.0.1:5433/db")

    class _DummyConn:
        def __enter__(self) -> _DummyConn:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

    monkeypatch.setattr(release_mod.psycopg, "connect", lambda _url: _DummyConn())

    base_argv = [
        "--instance",
        str(musterstadt_dir),
        "--out",
        str(tmp_path),
        "--released-by",
        "tester",
    ]
    complete_plan = PlanReleaseSummary(
        plan_year=2024,
        load_id=1,
        document_sha256="a" * 64,
        released=True,
        units=2,
        tables_released=2,
        held_back_tables=(),
        structure_mismatches=(),
        totals={ColumnKey("plan", 2024): ResultTotals(100, 80, 20)},
        plan_year_totals=ResultTotals(100, 80, 20),
    )
    unreleased_plan = PlanReleaseSummary(
        plan_year=2025,
        load_id=2,
        document_sha256="b" * 64,
        released=False,
        rejection_reason="structure check failed",
        units=2,
        tables_released=0,
        held_back_tables=(),
        structure_mismatches=(),
        totals={},
        plan_year_totals=None,
    )

    def make_result(
        plans: tuple[PlanReleaseSummary, ...], *, released: bool = True
    ) -> ReleaseResult:
        return ReleaseResult(
            released=released,
            release_id=1 if released else None,
            label="2026-12-17.1" if released else None,
            released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC) if released else None,
            released_by="tester",
            licence="CC-BY-4.0",
            note=None,
            out_dir=(tmp_path / "haushalt" / "2026-12-17.1") if released else None,
            plans=plans,
        )

    # 1) Complete release passes with --require-complete.
    monkeypatch.setattr(release_mod, "release", lambda *_a, **_kw: make_result((complete_plan,)))
    assert main([*base_argv, "--require-complete"]) == 0
    captured = capsys.readouterr()
    assert "1 of 1 plan(s) released" in captured.out
    assert captured.err == ""

    # 2) Partial release (1 of 2 plans) passes without flag, fails with --require-complete.
    monkeypatch.setattr(
        release_mod,
        "release",
        lambda *_a, **_kw: make_result((complete_plan, unreleased_plan)),
    )
    assert main(base_argv) == 0
    capsys.readouterr()
    assert main([*base_argv, "--require-complete"]) == 1
    captured_partial = capsys.readouterr()
    assert "1 of 2 plan(s) released" in captured_partial.out
    assert "1 of 2 plan(s) released" in captured_partial.err
    assert "2025" in captured_partial.err

    # 3) Held-back supplementary budget passes without flag, fails with --require-complete.
    plan_with_held_supp = PlanReleaseSummary(
        plan_year=2025,
        load_id=3,
        document_sha256="c" * 64,
        released=True,
        units=2,
        tables_released=2,
        held_back_tables=(),
        structure_mismatches=(),
        totals={ColumnKey("plan", 2025): ResultTotals(100, 80, 20)},
        plan_year_totals=ResultTotals(100, 80, 20),
        held_back_supplements=(
            HeldBackSupplement(
                plan_year=2025,
                supplement=1,
                document_sha256="d" * 64,
                title="1. Nachtrag 2025",
                reason="base plan loaded after supplement",
            ),
        ),
    )
    monkeypatch.setattr(
        release_mod, "release", lambda *_a, **_kw: make_result((plan_with_held_supp,))
    )
    assert main(base_argv) == 0
    capsys.readouterr()
    assert main([*base_argv, "--require-complete"]) == 1
    captured_supp = capsys.readouterr()
    assert "supplementary budget" in captured_supp.err
    assert "base plan loaded after supplement" in captured_supp.err

    # 4) Zero plans released fails with --require-complete.
    monkeypatch.setattr(release_mod, "release", lambda *_a, **_kw: make_result((), released=False))
    assert main([*base_argv, "--require-complete"]) == 1
    capsys.readouterr()


def test_next_release_label_increments_numerically_past_nine() -> None:
    class _FakeCursor:
        def __init__(self, labels: list[tuple[str]]) -> None:
            self._labels = labels

        def execute(self, _query: str, _params: tuple[Any, ...]) -> _FakeCursor:
            return self

        def fetchall(self) -> list[tuple[str]]:
            return self._labels

    cur_empty: Any = _FakeCursor([])
    assert release_mod._next_release_label(cur_empty, "2026-12-17") == "2026-12-17.1"

    cur_many: Any = _FakeCursor(
        [("2026-12-17.1",), ("2026-12-17.2",), ("2026-12-17.9",), ("2026-12-17.draft",)]
    )
    assert release_mod._next_release_label(cur_many, "2026-12-17") == "2026-12-17.10"


def test_release_orchestration_missing_dataset_and_happy_path_without_db(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """Exercise ``release()`` orchestration, label increment and file export with a fake cursor."""
    from contextlib import contextmanager

    from haushalt.instance import load_instance

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 17, 13, 0, tzinfo=UTC)
    sha = "a" * 64

    class _FakeCursor:
        def __init__(self, *, has_dataset: bool) -> None:
            self.has_dataset = has_dataset
            self.inserts: list[str] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("INSERT INTO core.release"):
                self.inserts.append("core.release")
                self._one = (2,)
            elif q.startswith("INSERT INTO published.release"):
                self.inserts.append("published.release")
            elif q.startswith("INSERT INTO published.haushalt_document"):
                self.inserts.append("published.haushalt_document")
            elif q.startswith("INSERT INTO published.haushalt_held_back"):
                self.inserts.append("published.haushalt_held_back")
            elif q.startswith("INSERT INTO published.haushalt_amount"):
                self.inserts.append("published.haushalt_amount")
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",) if self.has_dataset else None
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        12,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [
                    (1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None),
                    (2, "produktgruppe-111", "Produktgruppe", "111", None, "Steuerung", None),
                ]
            elif "FROM haushalt.plan_table" in q:
                self._all = [
                    (100, 1, "result", 1, "exact", None),
                    (101, 2, "result", 1, "exact", None),
                    (102, 2, "financial", 1, "failed", "row 36 off"),
                ]
            elif "FROM haushalt.line" in q:
                self._all = [
                    (100, 10, "plan", 2026, 500),
                    (100, 18, "plan", 2026, 400),
                    (100, 26, "plan", 2026, 100),
                    (101, 10, "plan", 2026, 500),
                    (101, 18, "plan", 2026, 400),
                    (101, 26, "plan", 2026, 100),
                ]
            elif "FROM core.release" in q:
                self._all = [("2026-12-17.1",)]
            elif "FROM published.haushalt_amount" in q:
                self._all = [
                    (
                        "999990000000",
                        2026,
                        "result",
                        "produktgruppe-111",
                        1,
                        1,
                        10,
                        None,
                        None,
                        True,
                        [],
                        "Summe Ertraege",
                        6,
                        "plan",
                        2026,
                        500,
                        "exact",
                        sha,
                        2,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                    )
                ]
            elif "FROM published.haushalt_unit" in q:
                self._all = [
                    (2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None),
                    (
                        2026,
                        "produktgruppe-111",
                        "Produktgruppe",
                        "111",
                        None,
                        "Steuerung",
                        "gesamtbudget",
                    ),
                ]
            elif (
                "FROM published.haushalt_held_back" in q
                or "FROM haushalt.tax_overview" in q
                or "FROM haushalt.schedule_" in q
                or "FROM published.haushalt_tax_overview" in q
            ):
                self._all = []
            elif "FROM published.haushalt_document" in q:
                self._all = [
                    (
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        12,
                        fetched,
                        2,
                        1,
                        None,
                        None,
                    )
                ]
            return self

        def executemany(self, query: str, _params: Any) -> None:
            if "published.haushalt_unit" in query:
                self.inserts.append("published.haushalt_unit")

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self, *, has_dataset: bool) -> None:
            self.cur = _FakeCursor(has_dataset=has_dataset)

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return self.cur

    # Missing core.dataset row raises a clear ReleaseError naming python -m haushalt.register.
    missing_conn: Any = _FakeConn(has_dataset=False)
    with pytest.raises(ReleaseError) as missing_exc:
        release_mod.release(
            missing_conn,
            instance,
            released_by="tester",
            released_at=released,
        )
    assert "core.dataset" in str(missing_exc.value)
    assert "python -m haushalt.register --instance" in str(missing_exc.value)

    # Happy path writes core.release, all published.* tables and the release directory.
    conn: Any = _FakeConn(has_dataset=True)
    res = release_mod.release(
        conn,
        instance,
        out_dir=tmp_path,
        note="Second today",
        released_by="tester",
        released_at=released,
    )
    assert res.released is True
    assert res.release_id == 2
    assert res.label == "2026-12-17.2"
    assert conn.cur.inserts == [
        "core.release",
        "published.release",
        "published.haushalt_document",
        "published.haushalt_unit",
        "published.haushalt_amount",
    ]
    assert res.out_dir == tmp_path / "haushalt" / "2026-12-17.2"
    manifest_path = res.out_dir / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["held_back"] == [
        {
            "plan_year": 2026,
            "unit": {
                "slug": "produktgruppe-111",
                "level": "Produktgruppe",
                "key": "111",
                "name": "Steuerung",
            },
            "statement": "financial",
            "part": 1,
            "reason": "check failed (row 36 off)",
        }
    ]
    assert res.plans[0].tables_released == 2
    assert len(res.plans[0].held_back_tables) == 1
    assert res.plans[0].plan_year_totals == ResultTotals(income=500, expenses=400, result=100)


def test_release_publishes_unit_and_ancestors_for_financial_only_released_table(
    musterstadt_dir: Path,
) -> None:
    """Every released table's unit (and its tree ancestors) must appear in published.haushalt_unit."""
    from contextlib import contextmanager

    from haushalt.instance import load_instance

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 17, 13, 0, tzinfo=UTC)
    sha = "b" * 64

    class _FakeCursor:
        def __init__(self) -> None:
            self.unit_rows: list[tuple[Any, ...]] = []
            self.amount_table_ids: list[int] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif q.startswith("INSERT INTO published.haushalt_amount"):
                self.amount_table_ids = list(params[-1])
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        9,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [
                    (1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None),
                    (2, "produktgruppe-111", "Produktgruppe", "111", None, "A", None),
                    # Parent-only department above unit 4 whose result table failed.
                    (3, "budgetgruppe-22", "Budgetgruppe", "22", None, "Abteilung 22", None),
                    (4, "produktgruppe-222", "Produktgruppe", "222", None, "B", 3),
                ]
            elif "FROM haushalt.plan_table" in q:
                self._all = [
                    (100, 1, "result", 1, "exact", None),
                    (101, 2, "result", 1, "exact", None),
                    # Unit 4: result table failed, financial table exact.
                    (102, 4, "result", 1, "failed", "row 10 off"),
                    (103, 4, "financial", 1, "exact", None),
                ]
            elif "FROM haushalt.line" in q:
                self._all = [
                    (100, 10, "plan", 2026, 500),
                    (100, 18, "plan", 2026, 400),
                    (100, 26, "plan", 2026, 100),
                    (101, 10, "plan", 2026, 500),
                    (101, 18, "plan", 2026, 400),
                    (101, 26, "plan", 2026, 100),
                ]
            elif (
                "FROM core.release" in q
                or "FROM haushalt.tax_overview" in q
                or "FROM haushalt.schedule_" in q
            ):
                self._all = []
            return self

        def executemany(self, query: str, params: Any) -> None:
            if "published.haushalt_unit" in query:
                self.unit_rows = list(params)

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self) -> None:
            self.cur = _FakeCursor()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return self.cur

    conn: Any = _FakeConn()
    res = release_mod.release(
        conn,
        instance,
        released_by="tester",
        released_at=released,
        corrections=(),
    )
    assert res.released is True
    assert 103 in conn.cur.amount_table_ids
    published_by_slug = {row[2]: row[7] for row in conn.cur.unit_rows}
    # Both unit 4 (financial-only released table) and its ancestor unit 3 must be published.
    assert "produktgruppe-222" in published_by_slug
    assert "budgetgruppe-22" in published_by_slug
    assert published_by_slug["produktgruppe-222"] == "budgetgruppe-22"
    assert published_by_slug["budgetgruppe-22"] == "gesamtbudget"
    # Every non-null parent_slug must point to another published unit.
    for parent_slug in published_by_slug.values():
        assert parent_slug is None or parent_slug in published_by_slug
    assert res.plans[0].units == len(published_by_slug)


def test_release_enforces_local_release_role_as_first_statement_in_transaction(
    musterstadt_dir: Path,
) -> None:
    """``release()`` must issue ``SET LOCAL ROLE malenter_release`` before any query or write."""
    from contextlib import contextmanager

    from haushalt.instance import load_instance

    instance = load_instance(musterstadt_dir)
    statements: list[str] = []

    class _FakeCursor:
        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCursor:
            statements.append(" ".join(query.split()))
            return self

        def fetchone(self) -> Any:
            return ("CC-BY-4.0",) if "core.dataset" in statements[-1] else ("Musterstadt",)

        def fetchall(self) -> list[Any]:
            return []

    class _FakeConn:
        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    conn: Any = _FakeConn()
    res = release_mod.release(
        conn,
        instance,
        released_by="tester",
        released_at=datetime(2026, 12, 17, 13, 0, tzinfo=UTC),
        corrections=(),
    )
    assert res.released is False
    assert statements, "expected statements inside the release transaction"
    assert statements[0] == "SET LOCAL ROLE malenter_release"


def test_release_label_uses_local_calendar_date_not_utc_date(
    musterstadt_dir: Path,
) -> None:
    """At 00:30+01:00 on 18 Dec, the label date must be 2026-12-18 while released_at is UTC."""
    from contextlib import contextmanager

    from haushalt.instance import load_instance

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    cet = timezone(timedelta(hours=1))
    released_cet = datetime(2026, 12, 18, 0, 30, tzinfo=cet)
    sha = "c" * 64

    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        5,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [(1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None)]
            elif "FROM haushalt.plan_table" in q:
                self._all = [(100, 1, "result", 1, "exact", None)]
            elif "FROM haushalt.line" in q:
                self._all = [
                    (100, 10, "plan", 2026, 500),
                    (100, 18, "plan", 2026, 400),
                    (100, 26, "plan", 2026, 100),
                ]
            elif (
                "FROM core.release" in q
                or "FROM haushalt.tax_overview" in q
                or "FROM haushalt.schedule_" in q
            ):
                self._all = []
            return self

        def executemany(self, _query: str, _params: Any) -> None:
            return None

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    conn: Any = _FakeConn()
    res = release_mod.release(
        conn,
        instance,
        released_by="tester",
        released_at=released_cet,
        corrections=(),
    )
    assert res.released is True
    assert res.label == "2026-12-18.1"
    assert res.released_at == datetime(2026, 12, 17, 23, 30, tzinfo=UTC)


def test_render_license_text_uses_neutral_default_and_instance_project_name() -> None:
    text = release_mod.render_license_text(
        label="2026-12-17.1",
        licence="CC-BY-4.0",
        area_name="Musterstadt",
        ars="999990000000",
    )
    assert "malente" not in text.lower()
    assert release_mod.DEFAULT_PROJECT_NAME in text
    assert "Musterstadt" in text
    assert "CC BY 4.0" in text

    custom = release_mod.render_license_text(
        label="2026-12-17.1",
        licence="CC-BY-4.0",
        area_name="Musterstadt",
        ars="999990000000",
        project_name="Musterstadt Open Data",
    )
    assert "Musterstadt Open Data" in custom
    assert release_mod.DEFAULT_PROJECT_NAME not in custom


def test_release_leaves_no_output_directory_if_commit_fails(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """If the DB commit fails, neither the final release folder nor a staging folder may remain."""
    from contextlib import contextmanager

    from haushalt.instance import load_instance

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 17, 13, 0, tzinfo=UTC)
    sha = "d" * 64

    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        5,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [(1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None)]
            elif "FROM haushalt.plan_table" in q:
                self._all = [(100, 1, "result", 1, "exact", None)]
            elif "FROM haushalt.line" in q:
                self._all = [
                    (100, 10, "plan", 2026, 500),
                    (100, 18, "plan", 2026, 400),
                    (100, 26, "plan", 2026, 100),
                ]
            elif "FROM core.release" in q or "FROM published.haushalt_amount" in q:
                self._all = []
            elif "FROM published.haushalt_unit" in q:
                self._all = [(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None)]
            elif (
                "FROM published.haushalt_held_back" in q
                or "FROM haushalt.tax_overview" in q
                or "FROM haushalt.schedule_" in q
                or "FROM published.haushalt_tax_overview" in q
            ):
                self._all = []
            elif "FROM published.haushalt_document" in q:
                self._all = [
                    (
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        5,
                        fetched,
                        1,
                        0,
                        None,
                        None,
                        "[]",
                        "[]",
                        [],
                    )
                ]
            return self

        def executemany(self, _query: str, _params: Any) -> None:
            return None

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FailingCommitConn:
        @contextmanager
        def transaction(self) -> Any:
            yield None
            msg = "simulated COMMIT failure"
            raise RuntimeError(msg)

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    conn: Any = _FailingCommitConn()
    with pytest.raises(RuntimeError, match="simulated COMMIT failure"):
        release_mod.release(
            conn,
            instance,
            out_dir=tmp_path,
            released_by="tester",
            released_at=released,
            corrections=(),
        )

    assert not (tmp_path / "haushalt" / "2026-12-17.1").exists()
    dataset_dir = tmp_path / "haushalt"
    if dataset_dir.exists():
        assert list(dataset_dir.iterdir()) == []


def test_cli_runs_real_release_and_writes_files_without_mocking_release(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exercise ``main()`` through the real ``release()`` pipeline and file writer."""
    from contextlib import contextmanager

    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    sha = "e" * 64

    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        5,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [(1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None)]
            elif "FROM haushalt.plan_table" in q:
                self._all = [(100, 1, "result", 1, "exact", None)]
            elif "FROM haushalt.line" in q:
                self._all = [
                    (100, 10, "plan", 2026, 500),
                    (100, 18, "plan", 2026, 400),
                    (100, 26, "plan", 2026, 100),
                ]
            elif "FROM core.release" in q or "FROM published.haushalt_amount" in q:
                self._all = []
            elif "FROM published.haushalt_unit" in q:
                self._all = [(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None)]
            elif (
                "FROM published.haushalt_held_back" in q
                or "FROM haushalt.tax_overview" in q
                or "FROM haushalt.schedule_" in q
                or "FROM published.haushalt_tax_overview" in q
            ):
                self._all = []
            elif "FROM published.haushalt_document" in q:
                self._all = [
                    (
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        5,
                        fetched,
                        1,
                        0,
                        None,
                        None,
                        "[]",
                        "[]",
                        [],
                    )
                ]
            return self

        def executemany(self, _query: str, _params: Any) -> None:
            return None

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __enter__(self) -> _FakeConn:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    monkeypatch.setattr(config, "database_url", lambda: "postgresql://u:p@127.0.0.1:5433/db")
    monkeypatch.setattr(release_mod.psycopg, "connect", lambda _url: _FakeConn())

    rc = main(
        [
            "--instance",
            str(musterstadt_dir),
            "--out",
            str(tmp_path),
            "--note",
            "CLI real release",
            "--released-by",
            "cli-tester",
        ]
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "plan 2026 [released]: 1 units, 1 tables released, 0 held back" in captured.out
    assert "totals 2026: income 500 EUR, expenses 400 EUR, result 100 EUR" in captured.out
    release_dirs = list((tmp_path / "haushalt").iterdir())
    assert len(release_dirs) == 1
    assert (release_dirs[0] / "manifest.json").is_file()
    assert (release_dirs[0] / "amounts.parquet").is_file()
    assert (release_dirs[0] / "datapackage.json").is_file()
    license_text = (release_dirs[0] / "LICENSE.txt").read_text(encoding="utf-8")
    assert "malente" not in license_text.lower()
    assert release_mod.DEFAULT_PROJECT_NAME in license_text


def test_system_test_synthetic_readings_match_map_reading_and_structure() -> None:
    """Verify the synthetic Reading fixtures in tests/system/test_release.py without a database."""
    import importlib.util

    from haushalt.load import map_reading
    from haushalt.structure import build_plan_tree, check_structure, derive_framework_code

    system_test_path = Path(__file__).resolve().parents[1] / "system" / "test_release.py"
    spec = importlib.util.spec_from_file_location("_haushalt_sys_test_release", system_test_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    mapped_valid = map_reading(mod._build_valid_plan_reading(2026), profile=SCHLESWIG_HOLSTEIN)
    assert mapped_valid.status_counts == {
        "exact": 7,
        "rounding": 1,
        "sums_only": 0,
        "unchecked": 0,
        "failed": 2,
        "incomplete": 1,
    }

    res_figs: dict[str, dict[ColumnKey, ResultTotals]] = {}
    released_unit_slugs: set[str] = set()
    for table in mapped_valid.tables:
        unit = mapped_valid.units[table.unit_index]
        # Mirror the system test's hold_back on produktgruppe-111 financial.
        if unit.slug == "produktgruppe-111" and table.statement == "financial":
            continue
        if table.check_status not in ("exact", "rounding"):
            continue
        released_unit_slugs.add(unit.slug)
        if table.statement == "result" and unit.slug not in res_figs:
            by_col: dict[ColumnKey, dict[int, int]] = {}
            for line in table.lines:
                if line.item_no is None and line.row_no in (10, 18, 26):
                    for amt in line.amounts:
                        by_col.setdefault(ColumnKey(amt.kind, amt.fiscal_year), {})[line.row_no] = (
                            amt.amount_eur
                        )
            res_figs[unit.slug] = {
                col: ResultTotals(v[10], v[18], v[26]) for col, v in by_col.items()
            }

    plan_units = [
        PlanUnit(
            slug=u.slug,
            level=u.level,
            key=u.key,
            code=u.code,
            name=u.name,
            printed_parent_slug=None
            if u.parent_index is None
            else mapped_valid.units[u.parent_index].slug,
            result_figures=res_figs.get(u.slug),
        )
        for u in mapped_valid.units
    ]
    tree = build_plan_tree(plan_units, root_levels=("Gesamtbudget",))
    published_slugs = release_mod._published_unit_slugs(tree, released_unit_slugs)
    pub_units = sorted(
        (
            u.slug,
            derive_framework_code(
                level=u.level,
                key=u.key,
                printed_code=u.code,
                key_levels=("Produktgruppe", "Produkt"),
                profile=SCHLESWIG_HOLSTEIN,
            ),
            tree.parent[u.slug],
        )
        for u in tree.units.values()
        if u.slug in published_slugs
    )
    assert pub_units == [
        ("budgetgruppe-11", None, "gesamtbudget"),
        ("budgetgruppe-21", None, "gesamtbudget"),
        ("gesamtbudget", None, None),
        ("produkt-21100", "2.1.1.99", "budgetgruppe-21"),
        ("produkt-51100", "5.1.1.00", "gesamtbudget"),
        ("produkt-61100", "6.1.1.00", "gesamtbudget"),
        ("produktgruppe-111", "1.1.1", "budgetgruppe-11"),
    ]
    assert check_structure(tree, 2026) == ()

    mapped_broken = map_reading(
        mod._build_broken_structure_reading(2025), profile=SCHLESWIG_HOLSTEIN
    )
    assert mapped_broken.status_counts == {
        "exact": 3,
        "rounding": 0,
        "sums_only": 0,
        "unchecked": 0,
        "failed": 0,
        "incomplete": 0,
    }
    broken_figs: dict[str, dict[ColumnKey, ResultTotals]] = {}
    for table in mapped_broken.tables:
        unit = mapped_broken.units[table.unit_index]
        by_col = {}
        for line in table.lines:
            if line.item_no is None and line.row_no in (10, 18, 26):
                for amt in line.amounts:
                    by_col.setdefault(ColumnKey(amt.kind, amt.fiscal_year), {})[line.row_no] = (
                        amt.amount_eur
                    )
        broken_figs[unit.slug] = {
            col: ResultTotals(v[10], v[18], v[26]) for col, v in by_col.items()
        }
    broken_tree = build_plan_tree(
        [
            PlanUnit(
                u.slug,
                u.level,
                u.key,
                u.code,
                u.name,
                None if u.parent_index is None else mapped_broken.units[u.parent_index].slug,
                broken_figs.get(u.slug),
            )
            for u in mapped_broken.units
        ],
        root_levels=("Gesamtbudget",),
    )
    assert [m.unit.slug for m in check_structure(broken_tree, 2025)] == ["gesamtbudget"]


def test_budget_release_recipe_preserves_quoted_arguments(tmp_path: Path) -> None:
    """``just budget-release`` must preserve multi-word ``--note`` and paths with spaces."""
    import shutil
    import subprocess
    import sys

    just_bin = shutil.which("just")
    assert just_bin is not None, "just binary must be available"

    repo_root = Path(__file__).resolve().parents[4]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    argv_file = tmp_path / "uv_argv.json"
    stub_uv = bin_dir / "uv"
    stub_uv.write_text(
        (
            f"#!{sys.executable}\n"
            "import json, pathlib, sys\n"
            f"pathlib.Path({str(argv_file)!r}).write_text("
            "json.dumps(sys.argv[1:]), encoding='utf-8')\n"
        ),
        encoding="utf-8",
    )
    stub_uv.chmod(0o755)

    run = subprocess.run(
        [
            just_bin,
            "budget-release",
            "--instance",
            "/tmp/my instance",
            "--out",
            "/tmp/out dir",
            "--note",
            "Initial release",
        ],
        cwd=repo_root,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    recorded_argv = json.loads(argv_file.read_text(encoding="utf-8"))
    assert recorded_argv == [
        "run",
        "--locked",
        "python",
        "-m",
        "malenter",
        "dataset",
        "haushalt",
        "release",
        "--instance",
        "/tmp/my instance",
        "--out",
        "/tmp/out dir",
        "--note",
        "Initial release",
    ]


def test_release_rejects_connection_with_open_transaction(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """``release()`` must refuse a connection that is already inside an open transaction."""
    from contextlib import contextmanager
    from types import SimpleNamespace

    from psycopg.pq import TransactionStatus

    from haushalt.instance import load_instance

    instance = load_instance(musterstadt_dir)
    entered_transaction = False

    class _InTransConn:
        info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)

        @contextmanager
        def transaction(self) -> Any:
            nonlocal entered_transaction
            entered_transaction = True
            yield None

        def cursor(self) -> Any:
            msg = "cursor() must not be called when transaction_status is INTRANS"
            raise AssertionError(msg)

    conn: Any = _InTransConn()
    with pytest.raises(ReleaseError, match="INTRANS"):
        release_mod.release(
            conn,
            instance,
            out_dir=tmp_path,
            released_by="tester",
            released_at=datetime(2026, 12, 17, 13, 0, tzinfo=UTC),
            corrections=(),
        )
    assert entered_transaction is False
    assert not (tmp_path / "haushalt").exists()


def test_release_keeps_staged_files_and_names_path_when_post_commit_rename_fails(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After DB commit succeeds, a rename failure must keep the staged files and name them."""
    from contextlib import contextmanager

    from haushalt.instance import load_instance

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 17, 13, 0, tzinfo=UTC)
    sha = "f" * 64

    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        5,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [(1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None)]
            elif "FROM haushalt.plan_table" in q:
                self._all = [(100, 1, "result", 1, "exact", None)]
            elif "FROM haushalt.line" in q:
                self._all = [
                    (100, 10, "plan", 2026, 500),
                    (100, 18, "plan", 2026, 400),
                    (100, 26, "plan", 2026, 100),
                ]
            elif "FROM core.release" in q or "FROM published.haushalt_amount" in q:
                self._all = []
            elif "FROM published.haushalt_unit" in q:
                self._all = [(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None)]
            elif (
                "FROM published.haushalt_held_back" in q
                or "FROM haushalt.tax_overview" in q
                or "FROM haushalt.schedule_" in q
                or "FROM published.haushalt_tax_overview" in q
            ):
                self._all = []
            elif "FROM published.haushalt_document" in q:
                self._all = [
                    (
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        5,
                        fetched,
                        1,
                        0,
                        None,
                        None,
                        "[]",
                        "[]",
                        [],
                    )
                ]
            return self

        def executemany(self, _query: str, _params: Any) -> None:
            return None

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    def fail_rename(self: Path, _target: Path) -> Path:
        msg = "simulated post-commit rename failure"
        raise OSError(msg)

    monkeypatch.setattr(Path, "rename", fail_rename)

    conn: Any = _FakeConn()
    with pytest.raises(ReleaseError) as exc_info:
        release_mod.release(
            conn,
            instance,
            out_dir=tmp_path,
            released_by="tester",
            released_at=released,
            corrections=(),
        )

    staged = list((tmp_path / "haushalt").glob(".2026-12-17.1.tmp-*"))
    assert len(staged) == 1, f"expected preserved staging directory, found {staged}"
    staging_dir = staged[0]
    assert {p.name for p in staging_dir.iterdir()} == {
        "LICENSE.txt",
        "amounts.csv",
        "amounts.parquet",
        "datapackage.json",
        "documents.csv",
        "manifest.json",
        "units.csv",
    }
    message = str(exc_info.value)
    assert "2026-12-17.1" in message
    assert str(staging_dir) in message


@pytest.mark.unit
def test_only_the_plan_years_column_keeps_a_plan_out() -> None:
    """A difference in another year's column is reported and does not block a release."""
    from haushalt.release import blocks_release
    from haushalt.structure import ColumnKey, ColumnMismatch, ResultTotals, UnitMismatch

    def off(kind: str, year: int) -> ColumnMismatch:
        return ColumnMismatch(
            column=ColumnKey(kind=kind, fiscal_year=year),
            printed=ResultTotals(income=100, expenses=80, result=20),
            computed=ResultTotals(income=90, expenses=80, result=10),
            tolerance=0,
            leaf_count=2,
        )

    unit = object()
    earlier = UnitMismatch(unit=unit, mismatches=(off("result", 2024), off("plan", 2025)))  # type: ignore[arg-type]
    own_year = UnitMismatch(unit=unit, mismatches=(off("plan", 2026),))  # type: ignore[arg-type]

    assert blocks_release((earlier,), 2026) == ()
    assert blocks_release((earlier, own_year), 2026) == (own_year,)


def test_release_requires_explicit_released_by_and_never_reads_os_user(
    tmp_path: Path,
    musterstadt_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``python -m haushalt.release`` refuses to run without ``--released-by`` and never uses OS user."""
    from haushalt.instance import load_instance

    assert not hasattr(release_mod, "getpass")
    assert not hasattr(release_mod, "_default_released_by")

    with pytest.raises(SystemExit) as missing_exc:
        main(["--instance", str(musterstadt_dir), "--out", str(tmp_path)])
    assert missing_exc.value.code == 2
    assert "--released-by" in capsys.readouterr().err

    rc_blank = main(
        [
            "--instance",
            str(musterstadt_dir),
            "--out",
            str(tmp_path),
            "--released-by",
            "   ",
        ]
    )
    assert rc_blank == 1
    err_blank = capsys.readouterr().err
    assert err_blank.startswith("error:")
    assert "released_by" in err_blank

    instance = load_instance(musterstadt_dir)
    dummy_conn: Any = object()
    with pytest.raises(ReleaseError, match="released_by"):
        release_mod.release(dummy_conn, instance, released_by="  ")


def test_format_release_summary_separates_blocking_and_other_year_differences() -> None:
    """Other-year structure differences appear under their own heading with unit count, apart from blockers."""
    root_unit = PlanUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamt")
    dept_a = PlanUnit("budgetgruppe-10", "Budgetgruppe", "10", None, "Amt 10")
    dept_b = PlanUnit("budgetgruppe-20", "Budgetgruppe", "20", None, "Amt 20")

    def col_err(kind: str, year: int, *, printed_inc: int, leaves_inc: int) -> ColumnMismatch:
        return ColumnMismatch(
            column=ColumnKey(kind=kind, fiscal_year=year),
            printed=ResultTotals(printed_inc, 100, printed_inc - 100),
            computed=ResultTotals(leaves_inc, 100, leaves_inc - 100),
            tolerance=0,
            leaf_count=2,
        )

    result = ReleaseResult(
        released=True,
        release_id=4,
        label="2026-12-17.1",
        released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
        released_by="tester",
        licence="CC-BY-4.0",
        note=None,
        out_dir=Path("/tmp/out/haushalt/2026-12-17.1"),
        plans=(
            PlanReleaseSummary(
                plan_year=2025,
                load_id=1,
                document_sha256="a" * 64,
                released=False,
                units=3,
                tables_released=0,
                held_back_tables=(),
                structure_mismatches=(
                    UnitMismatch(
                        unit=root_unit,
                        mismatches=(
                            col_err("result", 2023, printed_inc=500, leaves_inc=480),
                            col_err("plan", 2025, printed_inc=1000, leaves_inc=950),
                        ),
                    ),
                    UnitMismatch(
                        unit=dept_a,
                        mismatches=(col_err("plan", 2024, printed_inc=300, leaves_inc=290),),
                    ),
                ),
                totals={ColumnKey("plan", 2025): ResultTotals(950, 900, 50)},
                plan_year_totals=ResultTotals(950, 900, 50),
                rejection_reason="structure check failed",
            ),
            PlanReleaseSummary(
                plan_year=2026,
                load_id=2,
                document_sha256="b" * 64,
                released=True,
                units=2,
                tables_released=2,
                held_back_tables=(),
                structure_mismatches=(
                    UnitMismatch(
                        unit=dept_b,
                        mismatches=(col_err("result", 2024, printed_inc=400, leaves_inc=395),),
                    ),
                ),
                totals={ColumnKey("plan", 2026): ResultTotals(2000, 1800, 200)},
                plan_year_totals=ResultTotals(2000, 1800, 200),
            ),
        ),
    )

    text = format_release_summary(result)
    plan_2025_idx = text.index("plan 2025 [not released")
    plan_2026_idx = text.index("plan 2026 [released]")
    sec_2025 = text[plan_2025_idx:plan_2026_idx]
    sec_2026 = text[plan_2026_idx:]

    # Plan 2025 has a blocking heading (1 unit) and a separate other-years heading (2 units).
    assert "blocking structure mismatches (1 unit(s)):" in sec_2025
    assert "other-year structure differences (2 unit(s), not blocking):" in sec_2025
    block_pos = sec_2025.index("blocking structure mismatches (1 unit(s)):")
    other_pos = sec_2025.index("other-year structure differences (2 unit(s), not blocking):")
    blocking_part = sec_2025[block_pos:other_pos]
    other_part = sec_2025[other_pos:]

    assert "[plan 2025]" in blocking_part
    assert "[result 2023]" not in blocking_part
    assert "budgetgruppe-10" not in blocking_part

    assert "[result 2023]" in other_part
    assert "[plan 2024]" in other_part
    assert "budgetgruppe-10" in other_part
    assert "[plan 2025]" not in other_part

    # Plan 2026 is released (no blocking heading) and lists its 1 other-year unit under its heading.
    assert "blocking structure mismatches" not in sec_2026
    assert "other-year structure differences (1 unit(s), not blocking):" in sec_2026
    assert "budgetgruppe-20" in sec_2026
    assert "[result 2024]" in sec_2026


def test_write_release_files_defaults_manifest_held_back_to_empty_list(tmp_path: Path) -> None:
    release_dir = write_release_files(
        tmp_path,
        label="2026-12-17.9",
        released_at=datetime(2026, 12, 17, 14, 0, 0, tzinfo=UTC),
        licence="CC-BY-4.0",
        ars="999990000000",
        area_name="Musterstadt",
        note=None,
        amounts_rows=[],
        units_rows=[],
        documents_rows=[],
    )
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["held_back"] == []


def _sample_release_export_rows(
    sample_release: PublishedRelease,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    def _item_cols(a: Any) -> tuple[str | None, str | None, str | None]:
        ik = getattr(a, "item_kind", None)
        acct = getattr(a, "account", None)
        prod = getattr(a, "product", None)
        if ik is None and a.item_no is not None:
            ik, acct, derived_prod = sample_release.profile.classify_item_no(a.item_no)
            if prod is None:
                prod = derived_prod
        return ik, acct, prod

    amounts_rows = [
        (
            a.ars,
            a.plan_year,
            a.statement,
            a.unit_slug,
            a.part,
            a.position,
            a.row_no,
            a.item_no,
            a.breakdown,
            a.is_total,
            list(a.account_groups),
            a.label,
            a.column_no,
            a.kind,
            a.fiscal_year,
            a.amount_eur,
            a.check_status,
            a.document_sha256,
            a.page,
            getattr(a, "supplement", None),
            getattr(a, "replaced_amount_eur", None),
            getattr(a, "replaced_document_sha256", None),
            getattr(a, "replaced_page", None),
            getattr(a, "supplement_derived", None),
            *_item_cols(a),
            getattr(a, "source_line", None),
            getattr(a, "replaced_source_line", None),
        )
        for a in sample_release.amounts
    ]
    units_rows = [
        (
            u.plan_year,
            u.slug,
            u.level,
            u.key,
            u.code,
            u.name,
            u.parent_slug,
            u.is_whole_budget,
            u.moved_to_year,
            u.moved_to_key,
            u.building_for_slug,
        )
        for u in sample_release.units
    ]
    documents_rows = [
        (
            d.plan_year,
            d.kind,
            d.title,
            d.official_url,
            d.sha256,
            d.pages,
            d.fetched_at,
            d.tables,
            d.held_back,
            getattr(d, "supplement", None),
            getattr(d, "source_date", None),
            json.dumps(list(getattr(d, "tax_overview_unreadable", ())), ensure_ascii=False),
            json.dumps(list(getattr(d, "skipped_pages", ())), ensure_ascii=False),
            list(getattr(d, "outlined_pages", ())),
            getattr(d, "source_lines", None),
            json.dumps(list(getattr(d, "schedules_unreadable", ())), ensure_ascii=False),
        )
        for d in sample_release.documents
    ]
    return amounts_rows, units_rows, documents_rows


def _write_sample_release(
    out_dir: Path,
    sample_release: PublishedRelease,
    *,
    licence: str | None = None,
    spec_tables_dir: Path | None = None,
) -> Path:
    rel = sample_release.release
    amounts_rows, units_rows, documents_rows = _sample_release_export_rows(sample_release)
    return write_release_files(
        out_dir,
        label=rel.label,
        released_at=rel.released_at,
        licence=rel.licence if licence is None else licence,
        ars=rel.ars,
        area_name=rel.area_name,
        note=rel.note,
        amounts_rows=amounts_rows,
        units_rows=units_rows,
        documents_rows=documents_rows,
        spec_tables_dir=spec_tables_dir,
    )


def _format_parquet_value_like_csv(value: Any, dtype: pl.DataType) -> str:
    if value is None:
        return ""
    if dtype == pl.List(pl.String):
        assert isinstance(value, list)
        return " ".join(value)
    if dtype == pl.Boolean:
        assert isinstance(value, bool)
        return "true" if value else "false"
    if dtype.is_integer():
        assert isinstance(value, int) and not isinstance(value, bool)
        return str(value)
    assert isinstance(value, str)
    return value


def test_amounts_parquet_matches_csv_cell_by_cell_with_declared_types_zstd_and_determinism(
    tmp_path: Path,
    sample_release: PublishedRelease,
) -> None:
    """``amounts.parquet`` matches ``amounts.csv`` cell by cell, uses declared types, zstd and deterministic bytes."""
    release_a = _write_sample_release(tmp_path / "run_a", sample_release)
    release_b = _write_sample_release(tmp_path / "run_b", sample_release)

    parquet_path = release_a / "amounts.parquet"
    csv_path = release_a / "amounts.csv"
    raw_a = parquet_path.read_bytes()
    raw_b = (release_b / "amounts.parquet").read_bytes()

    # Deterministic: two releases of the same data produce byte-identical Parquet, datapackage and manifest.
    assert raw_a == raw_b
    assert (release_a / "datapackage.json").read_bytes() == (
        release_b / "datapackage.json"
    ).read_bytes()
    assert (release_a / "manifest.json").read_bytes() == (release_b / "manifest.json").read_bytes()

    # Valid Parquet magic and RFC 8878 Zstandard frame magic inside compressed pages.
    assert raw_a[:4] == b"PAR1"
    assert raw_a[-4:] == b"PAR1"
    assert b"\x28\xb5\x2f\xfd" in raw_a

    df = pl.read_parquet(parquet_path)
    expected_schema = {
        "ars": pl.String,
        "plan_year": pl.Int32,
        "statement": pl.String,
        "unit_slug": pl.String,
        "part": pl.Int16,
        "position": pl.Int32,
        "row_no": pl.Int32,
        "item_no": pl.String,
        "breakdown": pl.Boolean,
        "is_total": pl.Boolean,
        "account_groups": pl.List(pl.String),
        "label": pl.String,
        "column_no": pl.Int16,
        "kind": pl.String,
        "fiscal_year": pl.Int32,
        "amount_eur": pl.Int64,
        "check_status": pl.String,
        "document_sha256": pl.String,
        "page": pl.Int32,
        "supplement": pl.Int16,
        "replaced_amount_eur": pl.Int64,
        "replaced_document_sha256": pl.String,
        "replaced_page": pl.Int32,
        "supplement_derived": pl.String,
        "item_kind": pl.String,
        "account": pl.String,
        "product": pl.String,
        "source_line": pl.Int32,
        "replaced_source_line": pl.Int32,
    }
    assert tuple(df.columns) == AMOUNTS_COLUMNS
    assert dict(df.schema) == expected_schema

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        csv_rows = list(csv.reader(fh))
    assert tuple(csv_rows[0]) == AMOUNTS_COLUMNS
    csv_data = csv_rows[1:]
    assert df.height == len(csv_data)
    assert df.height > 0

    # Confirm the fixture actually exercises nulls, booleans, arrays, negative amounts and numeric strings.
    assert df["item_no"].null_count() > 0
    assert df["item_no"].drop_nulls().len() > 0
    assert df["breakdown"].null_count() > 0
    assert df["fiscal_year"].null_count() > 0
    assert (df["amount_eur"] < 0).any()

    # Cell-by-cell comparison in exact row and column order.
    dtypes = [df.schema[name] for name in AMOUNTS_COLUMNS]
    for row_idx, (pq_row, csv_row) in enumerate(zip(df.iter_rows(), csv_data, strict=True)):
        for col_idx, (col_name, dtype, pq_val, csv_val) in enumerate(
            zip(AMOUNTS_COLUMNS, dtypes, pq_row, csv_row, strict=True)
        ):
            if csv_val == "" and col_name != "account_groups":
                assert pq_val is None, (
                    f"row {row_idx} col {col_idx} ({col_name}): empty CSV field must be null in Parquet, got {pq_val!r}"
                )
            formatted = _format_parquet_value_like_csv(pq_val, dtype)
            assert formatted == csv_val, (
                f"row {row_idx} col {col_idx} ({col_name}): parquet={pq_val!r} != csv={csv_val!r}"
            )


def test_amounts_parquet_preserves_declared_schema_when_empty(tmp_path: Path) -> None:
    """An empty release still writes a valid zero-row ``amounts.parquet`` with declared types."""
    release_dir = write_release_files(
        tmp_path,
        label="2026-12-17.1",
        released_at=datetime(2026, 12, 17, 14, 0, 0, tzinfo=UTC),
        licence="CC-BY-4.0",
        ars="999990000000",
        area_name="Musterstadt",
        note=None,
        amounts_rows=[],
        units_rows=[],
        documents_rows=[],
    )
    df = pl.read_parquet(release_dir / "amounts.parquet")
    assert df.height == 0
    assert tuple(df.columns) == AMOUNTS_COLUMNS
    assert df.schema["plan_year"] == pl.Int32
    assert df.schema["page"] == pl.Int32
    assert df.schema["amount_eur"] == pl.Int64
    assert df.schema["ars"] == pl.String
    assert df.schema["account_groups"] == pl.List(pl.String)


_FRICTIONLESS_V1_PACKAGE_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["profile", "name", "version", "created", "licenses", "resources"],
    "properties": {
        "profile": {"const": "tabular-data-package"},
        "name": {"type": "string", "pattern": "^[-a-z0-9._/]+$"},
        "version": {"type": "string", "minLength": 1},
        "created": {"type": "string", "minLength": 10},
        "licenses": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["name"],
                "properties": {
                    "name": {"type": "string", "pattern": "^[-a-zA-Z0-9._]+$"},
                    "title": {"type": "string", "minLength": 1},
                    "path": {"type": "string", "minLength": 1},
                },
            },
        },
        "resources": {
            "type": "array",
            "minItems": 3,
            "maxItems": 3,
            "items": {
                "type": "object",
                "required": [
                    "profile",
                    "name",
                    "path",
                    "format",
                    "mediatype",
                    "encoding",
                    "bytes",
                    "hash",
                    "dialect",
                    "schema",
                ],
                "properties": {
                    "profile": {"const": "tabular-data-resource"},
                    "name": {"type": "string", "pattern": "^[-a-z0-9._/]+$"},
                    "description": {"type": "string", "minLength": 1},
                    "path": {"type": "string", "pattern": r"\.csv$"},
                    "format": {"const": "csv"},
                    "mediatype": {"const": "text/csv"},
                    "encoding": {"const": "utf-8"},
                    "bytes": {"type": "integer", "minimum": 0},
                    "hash": {"type": "string", "pattern": "^sha256:[0-9a-f]{64}$"},
                    "dialect": {
                        "type": "object",
                        "required": ["delimiter", "lineTerminator", "header"],
                        "properties": {
                            "delimiter": {"const": ","},
                            "lineTerminator": {"const": "\n"},
                            "header": {"const": True},
                        },
                    },
                    "schema": {
                        "type": "object",
                        "required": ["fields", "missingValues"],
                        "properties": {
                            "missingValues": {"const": [""]},
                            "primaryKey": {
                                "type": "array",
                                "minItems": 1,
                                "items": {"type": "string", "minLength": 1},
                            },
                            "fields": {
                                "type": "array",
                                "minItems": 1,
                                "items": {
                                    "type": "object",
                                    "required": ["name", "type", "title", "description"],
                                    "properties": {
                                        "name": {"type": "string", "minLength": 1},
                                        "type": {
                                            "enum": [
                                                "string",
                                                "integer",
                                                "boolean",
                                                "date",
                                                "datetime",
                                            ]
                                        },
                                        "title": {"type": "string", "minLength": 1},
                                        "description": {"type": "string", "minLength": 1},
                                    },
                                },
                            },
                        },
                    },
                },
            },
        },
    },
}


def _validate_csv_rows_against_table_schema(
    csv_rows: list[list[str]], schema: dict[str, Any]
) -> None:
    fields = schema["fields"]
    missing = set(schema["missingValues"])
    for row_idx, row in enumerate(csv_rows):
        assert len(row) == len(fields), f"row {row_idx} width mismatch"
        for field, cell in zip(fields, row, strict=True):
            constraints = field.get("constraints", {})
            if cell in missing:
                assert not constraints.get("required", False), (
                    f"row {row_idx} field {field['name']!r}: required field is empty"
                )
                continue
            field_type = field["type"]
            if field_type == "integer":
                int(cell)
            elif field_type == "boolean":
                allowed_bool = set(field.get("trueValues", ["true"])) | set(
                    field.get("falseValues", ["false"])
                )
                assert cell in allowed_bool, f"row {row_idx} field {field['name']!r}: {cell!r}"
            elif field_type == "datetime":
                parsed = datetime.fromisoformat(cell)
                assert parsed.tzinfo is not None
            if "enum" in constraints:
                assert cell in constraints["enum"], (
                    f"row {row_idx} field {field['name']!r}: {cell!r} not in {constraints['enum']}"
                )
            if "minLength" in constraints:
                assert len(cell) >= constraints["minLength"]
            if "maxLength" in constraints:
                assert len(cell) <= constraints["maxLength"]


def test_datapackage_json_validates_against_csv_headers_rows_and_table_specs(
    tmp_path: Path,
    sample_release: PublishedRelease,
) -> None:
    """``datapackage.json`` is valid Frictionless v1 matching CSV headers, hashes and ``spec/tables/``."""
    release_dir = _write_sample_release(tmp_path / "ccby", sample_release)
    dp_path = release_dir / "datapackage.json"
    dp_raw = dp_path.read_bytes()
    assert b"\r\n" not in dp_raw
    assert dp_raw.endswith(b"\n")

    dp = json.loads(dp_raw.decode("utf-8"))
    jsonschema.Draft202012Validator(_FRICTIONLESS_V1_PACKAGE_SCHEMA).validate(dp)

    assert dp["name"] == "haushalt"
    assert dp["version"] == sample_release.release.label
    assert dp["created"] == sample_release.release.released_at.isoformat()
    assert datetime.fromisoformat(dp["created"]).tzinfo is not None

    license_text = (release_dir / "LICENSE.txt").read_text(encoding="utf-8")
    assert dp["licenses"] == [
        {
            "name": "CC-BY-4.0",
            "title": "Creative Commons Attribution 4.0 International (CC BY 4.0)",
            "path": release_mod.CC_BY_4_0_URL,
        }
    ]
    assert dp["licenses"][0]["name"] in license_text
    assert dp["licenses"][0]["title"] in license_text
    assert dp["licenses"][0]["path"] in license_text

    assert [res["path"] for res in dp["resources"]] == [
        "amounts.csv",
        "units.csv",
        "documents.csv",
    ]
    spec_files = {
        "amounts.csv": "published.haushalt_amount.yaml",
        "units.csv": "published.haushalt_unit.yaml",
        "documents.csv": "published.haushalt_document.yaml",
    }

    for resource in dp["resources"]:
        csv_path = release_dir / resource["path"]
        csv_bytes = csv_path.read_bytes()
        assert resource["bytes"] == len(csv_bytes)
        assert resource["hash"] == f"sha256:{hashlib.sha256(csv_bytes).hexdigest()}"

        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        header = rows[0]
        schema_fields = resource["schema"]["fields"]
        assert [f["name"] for f in schema_fields] == header

        raw_spec = yaml.safe_load(
            (SPEC_TABLES_DIR / spec_files[resource["path"]]).read_text(encoding="utf-8")
        )
        assert resource["description"] == raw_spec["description"].strip()
        spec_cols = [c for c in raw_spec["columns"] if c["name"] != "release_id"]
        assert len(schema_fields) == len(spec_cols)
        for field, spec_col in zip(schema_fields, spec_cols, strict=True):
            assert field["name"] == spec_col["name"]
            assert field["description"] == spec_col["description"].strip()
            assert field["title"]
            if "unit" in spec_col:
                assert field["unit"] == spec_col["unit"]
            if "codes" in spec_col:
                assert field["constraints"]["enum"] == spec_col["codes"]

        _validate_csv_rows_against_table_schema(rows[1:], resource["schema"])

    # Non-CC-BY-4.0 licence stays consistent with LICENSE.txt.
    custom_dir = _write_sample_release(tmp_path / "cc0", sample_release, licence="CC0-1.0")
    custom_dp = json.loads((custom_dir / "datapackage.json").read_text(encoding="utf-8"))
    custom_lic = (custom_dir / "LICENSE.txt").read_text(encoding="utf-8")
    assert custom_dp["licenses"] == [{"name": "CC0-1.0", "title": "CC0-1.0"}]
    assert "SPDX: CC0-1.0" in custom_lic


def test_datapackage_reads_descriptions_dynamically_from_spec_tables(
    tmp_path: Path,
    sample_release: PublishedRelease,
) -> None:
    """Table and column descriptions come from ``spec/tables/`` at runtime, never copied into code."""
    custom_specs = tmp_path / "specs"
    custom_specs.mkdir()
    sentinels = {
        "published.haushalt_amount.yaml": ("Sentinel amounts table.", "Sentinel amount eur."),
        "published.haushalt_unit.yaml": ("Sentinel units table.", "Sentinel unit slug."),
        "published.haushalt_document.yaml": ("Sentinel docs table.", "Sentinel doc title."),
    }
    for filename, (table_desc, col_desc) in sentinels.items():
        parsed = yaml.safe_load((SPEC_TABLES_DIR / filename).read_text(encoding="utf-8"))
        parsed["description"] = table_desc
        for col in parsed["columns"]:
            if col["name"] in {"amount_eur", "slug", "title"}:
                col["description"] = col_desc
        (custom_specs / filename).write_text(
            yaml.safe_dump(parsed, sort_keys=False), encoding="utf-8"
        )

    release_dir = _write_sample_release(
        tmp_path / "out", sample_release, spec_tables_dir=custom_specs
    )
    dp = json.loads((release_dir / "datapackage.json").read_text(encoding="utf-8"))
    by_path = {res["path"]: res for res in dp["resources"]}
    assert by_path["amounts.csv"]["description"] == "Sentinel amounts table."
    assert by_path["units.csv"]["description"] == "Sentinel units table."
    assert by_path["documents.csv"]["description"] == "Sentinel docs table."

    amount_fields = {f["name"]: f for f in by_path["amounts.csv"]["schema"]["fields"]}
    unit_fields = {f["name"]: f for f in by_path["units.csv"]["schema"]["fields"]}
    doc_fields = {f["name"]: f for f in by_path["documents.csv"]["schema"]["fields"]}
    assert amount_fields["amount_eur"]["description"] == "Sentinel amount eur."
    assert unit_fields["slug"]["description"] == "Sentinel unit slug."
    assert doc_fields["title"]["description"] == "Sentinel doc title."

    # Verify package source files do not copy YAML descriptions into code.
    pkg_src = Path(__file__).resolve().parents[2] / "src" / "haushalt"
    source_blob = (pkg_src / "export.py").read_text(encoding="utf-8") + (
        pkg_src / "release.py"
    ).read_text(encoding="utf-8")
    for filename in sentinels:
        raw_spec = yaml.safe_load((SPEC_TABLES_DIR / filename).read_text(encoding="utf-8"))
        for col in raw_spec["columns"]:
            if col["name"] == "release_id":
                continue
            assert col["description"].strip() not in source_blob


def test_existing_release_files_stay_byte_identical_to_pre_change_checksums(
    tmp_path: Path,
    sample_release: PublishedRelease,
) -> None:
    """``units.csv`` and ``LICENSE.txt`` stay byte-identical; additive CSV columns leave existing cells unchanged."""
    expected_unchanged = {
        "LICENSE.txt": (
            903,
            "d89f13e695d2e98eec6a445cb663042029858e225e90ea30a0c39015e738535c",
        ),
    }

    release_dir = _write_sample_release(tmp_path, sample_release)
    for filename, (expected_bytes, expected_sha256) in expected_unchanged.items():
        content = (release_dir / filename).read_bytes()
        assert len(content) == expected_bytes, f"{filename}: byte count changed"
        assert hashlib.sha256(content).hexdigest() == expected_sha256, (
            f"{filename}: SHA-256 changed"
        )

    # Stripping the additive trailing columns restores the exact pre-change byte counts & SHA-256 hashes.
    import io

    def _strip_trailing_csv_columns(raw_path: Path, count: int) -> tuple[list[list[str]], bytes]:
        with raw_path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        for row in rows:
            writer.writerow(row[:-count])
        return rows, buf.getvalue().encode("utf-8")

    unit_rows_csv, stripped_units = _strip_trailing_csv_columns(release_dir / "units.csv", 4)
    assert tuple(unit_rows_csv[0][-4:]) == (
        "is_whole_budget",
        "moved_to_year",
        "moved_to_key",
        "building_for_slug",
    )
    assert all(row[-4:] == ["false", "", "", ""] for row in unit_rows_csv[1:])
    assert len(stripped_units) == 778
    assert (
        hashlib.sha256(stripped_units).hexdigest()
        == "d8770e5095c3f63180c8dcf74f1af3ab88673484750d5b3d882309e5f5c73a4d"
    )

    amount_rows, stripped_amounts = _strip_trailing_csv_columns(release_dir / "amounts.csv", 10)
    assert tuple(amount_rows[0][-10:]) == (
        "supplement",
        "replaced_amount_eur",
        "replaced_document_sha256",
        "replaced_page",
        "supplement_derived",
        "item_kind",
        "account",
        "product",
        "source_line",
        "replaced_source_line",
    )
    assert all(row[-10:-5] == ["", "", "", "", ""] for row in amount_rows[1:])
    assert all(row[-2:] == ["", ""] for row in amount_rows[1:])
    assert len(stripped_amounts) == 30016
    assert (
        hashlib.sha256(stripped_amounts).hexdigest()
        == "19992bece455ba973ccec933c41176d8f472d59ca10fb9b148b6318921d84def"
    )

    doc_rows, stripped_docs = _strip_trailing_csv_columns(release_dir / "documents.csv", 7)
    assert tuple(doc_rows[0][-7:]) == (
        "supplement",
        "source_date",
        "tax_overview_unreadable",
        "skipped_pages",
        "outlined_pages",
        "source_lines",
        "schedules_unreadable",
    )
    assert all(row[-7:] == ["", "", "[]", "[]", "", "", "[]"] for row in doc_rows[1:])
    assert len(stripped_docs) == 499
    assert (
        hashlib.sha256(stripped_docs).hexdigest()
        == "894cf423a3cd1bc7d2b38fd34135d0db5762eb4f8231746a3d2ae9ac98ec482a"
    )

    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    by_path = {entry["path"]: entry for entry in manifest["files"]}
    assert set(by_path) == {
        "LICENSE.txt",
        "amounts.csv",
        "amounts.parquet",
        "datapackage.json",
        "documents.csv",
        "units.csv",
    }
    for filename, entry in by_path.items():
        content = (release_dir / filename).read_bytes()
        assert entry["bytes"] == len(content)
        assert entry["sha256"] == hashlib.sha256(content).hexdigest()


def test_write_release_files_rejects_missing_or_mismatched_table_spec(
    tmp_path: Path,
    sample_release: PublishedRelease,
) -> None:
    """Missing or mismatched ``spec/tables/`` files raise ``ReleaseError`` and leave no output."""
    out_missing = tmp_path / "out_missing"
    with pytest.raises(ReleaseError, match="not found"):
        _write_sample_release(
            out_missing,
            sample_release,
            spec_tables_dir=tmp_path / "does_not_exist",
        )
    assert not (out_missing / "haushalt" / sample_release.release.label).exists()

    bad_specs = tmp_path / "bad_specs"
    bad_specs.mkdir()
    for filename in (
        "published.haushalt_amount.yaml",
        "published.haushalt_unit.yaml",
        "published.haushalt_document.yaml",
    ):
        parsed = yaml.safe_load((SPEC_TABLES_DIR / filename).read_text(encoding="utf-8"))
        if filename == "published.haushalt_unit.yaml":
            parsed["columns"] = [c for c in parsed["columns"] if c["name"] != "parent_slug"]
        (bad_specs / filename).write_text(yaml.safe_dump(parsed, sort_keys=False), encoding="utf-8")

    out_bad = tmp_path / "out_bad"
    with pytest.raises(ReleaseError, match="do not match export columns"):
        _write_sample_release(out_bad, sample_release, spec_tables_dir=bad_specs)
    assert not (out_bad / "haushalt" / sample_release.release.label).exists()
    if (out_bad / "haushalt").exists():
        assert list((out_bad / "haushalt").iterdir()) == []


def test_write_release_files_finds_spec_tables_from_other_working_directory(
    tmp_path: Path,
    sample_release: PublishedRelease,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Running outside the repository root still locates ``spec/tables/`` via the package path."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    release_dir = _write_sample_release(tmp_path / "out", sample_release)
    assert (release_dir / "amounts.parquet").is_file()
    assert (release_dir / "datapackage.json").is_file()


def test_compute_accounts_checks_verifies_previous_year_cents_and_plan_diffs() -> None:
    """Previous-year check runs to the exact cent; plan comparison reports whole-EUR diffs."""
    from haushalt.release import compute_accounts_checks

    sha_2023 = "1" * 64
    sha_2024 = "2" * 64
    sha_2025 = "3" * 64
    sha_plan_2025 = "4" * 64
    sha_plan_2026 = "5" * 64

    accounts_by_year = {
        2023: (
            sha_2023,
            {ColumnKey("result", 2023): ResultTotals(income=1000, expenses=900, result=100)},
            {
                ColumnKey("result", 2023): ResultTotals(
                    income=100_040, expenses=90_010, result=10_030
                )
            },
        ),
        2024: (
            sha_2024,
            {
                ColumnKey("result", 2023): ResultTotals(income=1000, expenses=900, result=100),
                ColumnKey("result", 2024): ResultTotals(income=1200, expenses=1300, result=-100),
            },
            {
                # Exact cent match with 2023 accounts!
                ColumnKey("result", 2023): ResultTotals(
                    income=100_040, expenses=90_010, result=10_030
                ),
                ColumnKey("result", 2024): ResultTotals(
                    income=120_000, expenses=130_000, result=-10_000
                ),
            },
        ),
        2025: (
            sha_2025,
            {
                ColumnKey("result", 2024): ResultTotals(income=1200, expenses=1300, result=-100),
                ColumnKey("result", 2025): ResultTotals(income=1500, expenses=1400, result=100),
            },
            {
                # 1-cent mismatch on result_diff against 2024 accounts (non-blocking).
                ColumnKey("result", 2024): ResultTotals(
                    income=120_000, expenses=130_000, result=-10_001
                ),
                ColumnKey("result", 2025): ResultTotals(
                    income=150_000, expenses=140_000, result=10_000
                ),
            },
        ),
    }

    plans = (
        PlanReleaseSummary(
            plan_year=2025,
            load_id=1,
            document_sha256=sha_plan_2025,
            released=True,
            units=1,
            tables_released=2,
            held_back_tables=(),
            structure_mismatches=(),
            totals={
                ColumnKey("result", 2023): ResultTotals(income=1005, expenses=902, result=103),
                ColumnKey("plan", 2025): ResultTotals(income=1500, expenses=1500, result=0),
            },
            plan_year_totals=ResultTotals(income=1500, expenses=1500, result=0),
        ),
        PlanReleaseSummary(
            plan_year=2026,
            load_id=2,
            document_sha256=sha_plan_2026,
            released=True,
            units=1,
            tables_released=2,
            held_back_tables=(),
            structure_mismatches=(),
            totals={
                ColumnKey("result", 2024): ResultTotals(income=1190, expenses=1310, result=-120),
                ColumnKey("plan", 2026): ResultTotals(income=1600, expenses=1500, result=100),
            },
            plan_year_totals=ResultTotals(income=1600, expenses=1500, result=100),
        ),
    )

    checks = compute_accounts_checks(accounts_by_year, plans)

    assert len(checks.previous_year) == 2
    chk_2024, chk_2025 = checks.previous_year
    assert (chk_2024.fiscal_year, chk_2024.prior_year, chk_2024.prior_sha256, chk_2024.matches) == (
        2024,
        2023,
        sha_2023,
        True,
    )
    assert (
        chk_2024.income_diff_cents,
        chk_2024.expenses_diff_cents,
        chk_2024.result_diff_cents,
    ) == (
        0,
        0,
        0,
    )
    assert (chk_2025.fiscal_year, chk_2025.prior_year, chk_2025.matches) == (2025, 2024, False)
    assert chk_2025.result_diff_cents == -1

    assert len(checks.plan_comparisons) == 2
    cmp_2023 = next(c for c in checks.plan_comparisons if c.fiscal_year == 2023)
    assert (
        cmp_2023.plan_year,
        cmp_2023.plan_sha256,
        cmp_2023.income_diff_eur,
        cmp_2023.expenses_diff_eur,
        cmp_2023.result_diff_eur,
    ) == (2025, sha_plan_2025, 5, 2, 3)

    cmp_2024 = next(c for c in checks.plan_comparisons if c.fiscal_year == 2024)
    assert (
        cmp_2024.plan_year,
        cmp_2024.plan_sha256,
        cmp_2024.income_diff_eur,
        cmp_2024.expenses_diff_eur,
        cmp_2024.result_diff_eur,
    ) == (2026, sha_plan_2026, -10, 10, -20)


def test_release_publishes_annual_accounts_alongside_plan_and_persists_checks(
    musterstadt_dir: Path,
) -> None:
    """Annual accounts release alongside plans for the same year, hold back failing tables, and persist checks."""
    from contextlib import contextmanager

    from haushalt.instance import load_instance

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 17, 13, 0, tzinfo=UTC)
    sha_acc_2023 = "a" * 64
    sha_acc_2024 = "b" * 64
    sha_plan_2024 = "d" * 64
    sha_plan_2025 = "c" * 64

    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []
            self.check_rows: list[tuple[Any, ...]] = []
            self.held_back_rows: list[tuple[Any, ...]] = []
            self.doc_rows: list[tuple[Any, ...]] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif q.startswith("INSERT INTO published.haushalt_document"):
                self.doc_rows.append(tuple(params))
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        1,
                        10,
                        1,
                        2023,
                        "annual_accounts",
                        "Jahresabschluss 2023",
                        "https://example.invalid/ja-2023.pdf",
                        sha_acc_2023,
                        92,
                        fetched,
                    ),
                    (
                        2,
                        11,
                        1,
                        2024,
                        "annual_accounts",
                        "Jahresabschluss 2024",
                        "https://example.invalid/ja-2024.pdf",
                        sha_acc_2024,
                        95,
                        fetched,
                    ),
                    (
                        4,
                        13,
                        1,
                        2024,
                        "budget_plan",
                        "Haushaltsplan 2024",
                        "https://example.invalid/plan-2024.pdf",
                        sha_plan_2024,
                        115,
                        fetched,
                    ),
                    (
                        3,
                        12,
                        1,
                        2025,
                        "budget_plan",
                        "Haushaltsplan 2025",
                        "https://example.invalid/plan-2025.pdf",
                        sha_plan_2025,
                        120,
                        fetched,
                    ),
                ]
            elif "FROM haushalt.unit" in q:
                load_id = params[0]
                if load_id in (1, 2):
                    self._all = [
                        (
                            load_id * 10,
                            "jahresabschluss",
                            "Jahresabschluss",
                            None,
                            None,
                            "Jahresabschluss",
                            None,
                        )
                    ]
                elif load_id == 4:
                    self._all = [
                        (40, "gesamtbudget", "Gesamtbudget", None, None, "Gesamthaushalt", None),
                        (41, "produktbudget-100", "Produktbudget", "100", "1.1.1", "Amt", 40),
                    ]
                else:
                    self._all = [
                        (30, "gesamtbudget", "Gesamtbudget", None, None, "Gesamthaushalt", None),
                        (31, "produktbudget-100", "Produktbudget", "100", "1.1.1", "Amt", 30),
                    ]
            elif "FROM haushalt.plan_table" in q:
                load_id = params[0]
                if load_id == 1:
                    self._all = [
                        (101, 10, "result", 1, "exact", None),
                        (102, 10, "financial", 1, "exact", None),
                    ]
                elif load_id == 2:
                    self._all = [
                        (201, 20, "result", 1, "exact", None),
                        # Hold back failing financial table on 2024 accounts.
                        (202, 20, "financial", 1, "failed", "row 36 off"),
                    ]
                elif load_id == 4:
                    self._all = [
                        (401, 40, "result", 1, "exact", None),
                        (402, 41, "result", 1, "exact", None),
                    ]
                else:
                    self._all = [
                        (301, 30, "result", 1, "exact", None),
                        (302, 31, "result", 1, "exact", None),
                    ]
            elif "FROM haushalt.line" in q and "a.amount_cents" in q:
                table_ids = set(params[0])
                out: list[Any] = []
                if 101 in table_ids:
                    out.extend(
                        [
                            (101, 10, "result", 2023, 1000, 100_020),
                            (101, 17, "result", 2023, 900, 90_010),
                            (101, 22, "result", 2023, 100, 10_010),
                        ]
                    )
                if 201 in table_ids:
                    out.extend(
                        [
                            (201, 10, "result", 2023, 1000, 100_020),
                            (201, 17, "result", 2023, 900, 90_010),
                            (201, 22, "result", 2023, 100, 10_010),
                            (201, 10, "result", 2024, 1200, 120_000),
                            (201, 17, "result", 2024, 1100, 110_000),
                            (201, 22, "result", 2024, 100, 10_000),
                        ]
                    )
                self._all = out
            elif "FROM haushalt.line" in q:
                table_ids = set(params[0])
                out_plan: list[Any] = []
                if 301 in table_ids:
                    out_plan.extend(
                        [
                            (301, 10, "result", 2023, 1004),
                            (301, 18, "result", 2023, 901),
                            (301, 26, "result", 2023, 103),
                            (301, 10, "plan", 2025, 1300),
                            (301, 18, "plan", 2025, 1250),
                            (301, 26, "plan", 2025, 50),
                            (302, 10, "result", 2023, 1004),
                            (302, 18, "result", 2023, 901),
                            (302, 26, "result", 2023, 103),
                            (302, 10, "plan", 2025, 1300),
                            (302, 18, "plan", 2025, 1250),
                            (302, 26, "plan", 2025, 50),
                        ]
                    )
                if 401 in table_ids:
                    out_plan.extend(
                        [
                            (401, 10, "plan", 2024, 1190),
                            (401, 18, "plan", 2024, 1110),
                            (401, 26, "plan", 2024, 80),
                            (402, 10, "plan", 2024, 1190),
                            (402, 18, "plan", 2024, 1110),
                            (402, 26, "plan", 2024, 80),
                        ]
                    )
                self._all = out_plan
            elif (
                "FROM core.release" in q
                or "FROM haushalt.tax_overview" in q
                or "FROM haushalt.schedule_" in q
            ):
                self._all = []
            return self

        def executemany(self, query: str, params: Any) -> None:
            if "published.haushalt_accounts_check" in query:
                self.check_rows.extend(tuple(p) for p in params)
            elif "published.haushalt_held_back" in query:
                self.held_back_rows.extend(tuple(p) for p in params)

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self) -> None:
            self.cur = _FakeCursor()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return self.cur

    conn: Any = _FakeConn()
    res = release_mod.release(
        conn,
        instance,
        released_by="tester",
        released_at=released,
        corrections=(),
    )

    assert res.released is True
    assert len(res.plans) == 4
    assert {(p.plan_year, p.kind) for p in res.plans} == {
        (2023, "annual_accounts"),
        (2024, "annual_accounts"),
        (2024, "budget_plan"),
        (2025, "budget_plan"),
    }
    assert len(conn.cur.doc_rows) == 4
    assert len(conn.cur.held_back_rows) == 1
    assert conn.cur.held_back_rows[0][1:5] == (
        2024,
        sha_acc_2024,
        "jahresabschluss",
        "Jahresabschluss",
    )
    # Persisted checks: 1 previous_year (2024 vs 2023 in cents) + 1 plan_comparison (2023 vs plan 2025 in eur).
    assert len(conn.cur.check_rows) == 2
    by_kind = {row[2]: row for row in conn.cur.check_rows}
    assert by_kind["previous_year"] == (
        1,
        2024,
        "previous_year",
        2023,
        sha_acc_2023,
        0,
        0,
        0,
        "cents",
    )
    assert by_kind["plan_comparison"] == (
        1,
        2023,
        "plan_comparison",
        2025,
        sha_plan_2025,
        4,
        1,
        3,
        "eur",
    )

    summary = release_mod.format_release_summary(res)
    assert "accounts 2023 [released]" in summary
    assert "accounts 2024 [released]" in summary
    assert "previous-year" in summary
    assert "plan 2025" in summary


def test_plan_only_release_keeps_five_data_files_identical_and_scopes_metadata_diff(
    tmp_path: Path,
    sample_release: PublishedRelease,
) -> None:
    """Pin all 7 release files for a plan-only release against pre-accounts table specs.

    The 5 data and licence files (``amounts.csv``, ``amounts.parquet``,
    ``units.csv``, ``documents.csv``, ``LICENSE.txt``) are byte-for-byte
    identical; ``datapackage.json`` and ``manifest.json`` differ solely on the
    Requirement 2 widened descriptions and ``carryover`` enum.
    """
    baseline_specs = tmp_path / "baseline_specs"
    shutil.copytree(SPEC_TABLES_DIR, baseline_specs)

    # Restore the three published table specs to their pre-accounts descriptions and kind enum.
    amt_spec = yaml.safe_load((baseline_specs / "published.haushalt_amount.yaml").read_text())
    for col in amt_spec["columns"]:
        if col["name"] == "plan_year":
            col["description"] = "The budget year of the plan the amount is printed in."
        elif col["name"] == "statement":
            col["description"] = "Result plan or financial plan."
        elif col["name"] == "kind":
            col["description"] = "Actual result, planned amount or commitment authorisation."
            col["codes"] = ["result", "plan", "commitment"]
        elif col["name"] == "amount_eur":
            col["description"] = "The amount in whole euros, as printed."
    (baseline_specs / "published.haushalt_amount.yaml").write_text(
        yaml.safe_dump(amt_spec, sort_keys=False), encoding="utf-8"
    )

    doc_spec = yaml.safe_load((baseline_specs / "published.haushalt_document.yaml").read_text())
    for col in doc_spec["columns"]:
        if col["name"] == "plan_year":
            col["description"] = "The budget year the document plans."
    (baseline_specs / "published.haushalt_document.yaml").write_text(
        yaml.safe_dump(doc_spec, sort_keys=False), encoding="utf-8"
    )

    unit_spec = yaml.safe_load((baseline_specs / "published.haushalt_unit.yaml").read_text())
    unit_spec["description"] = (
        "The budget units of each released plan, with their place in its structure."
    )
    for col in unit_spec["columns"]:
        if col["name"] == "plan_year":
            col["description"] = "The budget year of the plan."
    (baseline_specs / "published.haushalt_unit.yaml").write_text(
        yaml.safe_dump(unit_spec, sort_keys=False), encoding="utf-8"
    )

    baseline_dir = _write_sample_release(
        tmp_path / "baseline", sample_release, spec_tables_dir=baseline_specs
    )
    current_dir = _write_sample_release(tmp_path / "current", sample_release)

    expected_files = {
        "LICENSE.txt",
        "amounts.csv",
        "amounts.parquet",
        "datapackage.json",
        "documents.csv",
        "manifest.json",
        "units.csv",
    }
    assert {p.name for p in baseline_dir.iterdir()} == expected_files
    assert {p.name for p in current_dir.iterdir()} == expected_files

    # Five data and licence files are byte-for-byte identical between baseline and current specs.
    for name in ("LICENSE.txt", "amounts.csv", "amounts.parquet", "documents.csv", "units.csv"):
        assert (current_dir / name).read_bytes() == (baseline_dir / name).read_bytes(), name
    # Pin exact deterministic byte counts and SHA-256 digests of all 7 release files (Review 2 L4).
    expected_current_pins = {
        "LICENSE.txt": (
            903,
            "d89f13e695d2e98eec6a445cb663042029858e225e90ea30a0c39015e738535c",
        ),
        "amounts.csv": (
            32044,
            "013fd0a0127d044d43b62fc72e8e750e44317cd6aae7c257387953f33f52ff03",
        ),
        "amounts.parquet": (
            11685,
            "b7f685619495cef001e8d5281821993ee58e73d0c4ec35a665c9c279a7916ce8",
        ),
        "datapackage.json": (
            20242,
            "27224ef38e284e8012f13f66ce2bf9fbe6cf17632dc54e12daf6663a3c3ac6eb",
        ),
        "documents.csv": (
            635,
            "c3fb22f7f3a5936057bc41d5529bbc548c279ebe15abaa80527dc56fbab93cbb",
        ),
        "manifest.json": (
            1154,
            "8a4d5c014b4bfaff3d64f126d35a86b343d02aa82c6fbb981b4d627ccec6eea3",
        ),
        "units.csv": (
            929,
            "eb9bed7da09937fd3ee92080dd110440e4721181d6c7c69406934b7cbfceaff1",
        ),
    }
    for name, (expected_len, expected_sha) in expected_current_pins.items():
        raw = (current_dir / name).read_bytes()
        assert len(raw) == expected_len, name
        assert hashlib.sha256(raw).hexdigest() == expected_sha, name
    # Stripping the additive trailing columns restores the exact pre-change CSV pins.
    import io

    for name, drop_n, expected_len, expected_sha in (
        (
            "amounts.csv",
            10,
            30016,
            "19992bece455ba973ccec933c41176d8f472d59ca10fb9b148b6318921d84def",
        ),
        (
            "documents.csv",
            7,
            499,
            "894cf423a3cd1bc7d2b38fd34135d0db5762eb4f8231746a3d2ae9ac98ec482a",
        ),
        (
            "units.csv",
            4,
            778,
            "d8770e5095c3f63180c8dcf74f1af3ab88673484750d5b3d882309e5f5c73a4d",
        ),
    ):
        with (current_dir / name).open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        for row in rows:
            writer.writerow(row[:-drop_n])
        stripped = buf.getvalue().encode("utf-8")
        assert len(stripped) == expected_len, name
        assert hashlib.sha256(stripped).hexdigest() == expected_sha, name

    # datapackage.json differs only on the widened descriptions and carryover enum.
    dp_base = json.loads((baseline_dir / "datapackage.json").read_text(encoding="utf-8"))
    dp_curr = json.loads((current_dir / "datapackage.json").read_text(encoding="utf-8"))
    assert [r["path"] for r in dp_curr["resources"]] == [r["path"] for r in dp_base["resources"]]
    for r_base, r_curr in zip(dp_base["resources"], dp_curr["resources"], strict=True):
        assert r_curr["hash"] == r_base["hash"]
        assert r_curr["bytes"] == r_base["bytes"]
        assert [f["name"] for f in r_curr["schema"]["fields"]] == [
            f["name"] for f in r_base["schema"]["fields"]
        ]
        for f_base, f_curr in zip(
            r_base["schema"]["fields"], r_curr["schema"]["fields"], strict=True
        ):
            if r_curr["name"] == "amounts" and f_curr["name"] == "kind":
                assert f_curr["constraints"]["enum"] == [
                    *f_base["constraints"]["enum"],
                    "carryover",
                ]
            else:
                assert f_curr.get("constraints") == f_base.get("constraints")

    # manifest.json matches everywhere except the datapackage.json hash and byte size.
    man_base = json.loads((baseline_dir / "manifest.json").read_text(encoding="utf-8"))
    man_curr = json.loads((current_dir / "manifest.json").read_text(encoding="utf-8"))
    files_base = {entry["path"]: entry for entry in man_base.pop("files")}
    files_curr = {entry["path"]: entry for entry in man_curr.pop("files")}
    assert man_curr == man_base
    assert set(files_curr) == set(files_base)
    for name in ("LICENSE.txt", "amounts.csv", "amounts.parquet", "documents.csv", "units.csv"):
        assert files_curr[name] == files_base[name]
    assert files_curr["datapackage.json"]["sha256"] != files_base["datapackage.json"]["sha256"]


def test_fetch_current_plans_partitions_only_by_accounts_flag() -> None:
    """``_fetch_current_plans`` keeps non-accounts kinds in one partition per year."""
    captured: list[str] = []

    class _CaptureCursor:
        def execute(self, query: str, _params: Any = None) -> _CaptureCursor:
            captured.append(" ".join(query.split()))
            return self

        def fetchall(self) -> list[Any]:
            return []

    cur: Any = _CaptureCursor()
    release_mod._fetch_current_plans(cur, "999990000000")
    assert len(captured) == 1
    sql = captured[0]
    # Must partition by `(cl.plan_year, (d.kind = 'annual_accounts'))` so e.g.
    # `budget_statute` and `budget_plan` for the same year collapse to the latest load.
    assert "DISTINCT ON (cl.plan_year, (d.kind = 'annual_accounts'))" in sql
    assert "ORDER BY cl.plan_year ASC, (d.kind = 'annual_accounts') ASC" in sql


def test_release_applies_refile_before_structure_check_and_records_manifest(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """Refiling moves a duplicate-flagged table to its target unit before structure check and logs it in manifest.json."""
    from contextlib import contextmanager

    from haushalt.instance import Refile, load_instance

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    sha = "c" * 64

    class _FakeCursor:
        def __init__(self) -> None:
            self.refiled_inserts: list[tuple[Any, ...]] = []
            self.bulk_amount_table_ids: list[int] = []
            self.unit_rows: list[tuple[Any, ...]] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif q.startswith("INSERT INTO published.haushalt_amount"):
                if "WHERE pt.id = ANY(%s)" in q:
                    self.bulk_amount_table_ids = list(params[-1])
                else:
                    self.refiled_inserts.append(tuple(params))
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2022,
                        "budget_plan",
                        "Haushaltsplan 2022",
                        "https://example.invalid/2022.pdf",
                        sha,
                        290,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [
                    (1, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
                    (2, "sachbereich-1", "Sachbereich", "1", None, "Hauptamt", None),
                    (3, "1-11-produktgruppe-111", "Produktgruppe", "111", "1.1.1", "Verwaltung", 2),
                    (4, "1-12-produktgruppe-122", "Produktgruppe", "122", "1.2.2", "Ordnung", 2),
                    (5, "sachbereich-3", "Sachbereich", "3", None, "Buergerservice", None),
                    (6, "3-12-produktgruppe-122", "Produktgruppe", "122", "1.2.2", "Ordnung 3", 5),
                ]
            elif "FROM haushalt.plan_table" in q:
                self._all = [
                    (100, 1, "result", 1, "exact", None, [91]),
                    (101, 2, "result", 1, "exact", None, [99]),
                    (102, 3, "result", 1, "exact", None, [102]),
                    (
                        103,
                        3,
                        "result",
                        2,
                        "incomplete",
                        "page 105: duplicate result table for Produktgruppe 111 (already on page 102); "
                        "page 105: row 18 placed by label; "
                        "row 18 column 4: printed 150, computed 149 (rows)",
                        [105],
                    ),
                    (104, 4, "financial", 1, "exact", None, [106, 107]),
                ]
            elif "amount_cents IS NOT NULL" in q:
                self._one = None
            elif "FROM haushalt.line" in q:
                table_ids = set(params[0])
                rows: list[tuple[Any, ...]] = []
                if 100 in table_ids:
                    # Overall Muster 1 result table: rows 10, 17 (expenses), 18 (operating), 22 (result).
                    rows.extend(
                        [
                            (100, 10, "plan", 2022, 500),
                            (100, 17, "plan", 2022, 400),
                            (100, 18, "plan", 2022, 100),
                            (100, 22, "plan", 2022, 100),
                        ]
                    )
                if 101 in table_ids:
                    rows.extend(
                        [
                            (101, 10, "plan", 2022, 500),
                            (101, 18, "plan", 2022, 400),
                            (101, 26, "plan", 2022, 100),
                        ]
                    )
                if 102 in table_ids:
                    rows.extend(
                        [
                            (102, 10, "plan", 2022, 300),
                            (102, 18, "plan", 2022, 250),
                            (102, 26, "plan", 2022, 50),
                        ]
                    )
                if 103 in table_ids:
                    rows.extend(
                        [
                            (103, 10, "plan", 2022, 200),
                            (103, 18, "plan", 2022, 150),
                            (103, 26, "plan", 2022, 50),
                        ]
                    )
                self._all = rows
            elif (
                "FROM core.release" in q
                or "FROM haushalt.tax_overview" in q
                or "FROM haushalt.schedule_" in q
            ):
                self._all = []
            elif "FROM published.haushalt_amount" in q:
                self._all = [
                    (
                        "999990000000",
                        2022,
                        "result",
                        "1-12-produktgruppe-122",
                        1,
                        1,
                        10,
                        None,
                        None,
                        True,
                        [],
                        "Ertraege",
                        6,
                        "plan",
                        2022,
                        200,
                        "rounding",
                        sha,
                        105,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                    )
                ]
            elif "FROM published.haushalt_unit" in q:
                self._all = [
                    (2022, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
                    (2022, "sachbereich-1", "Sachbereich", "1", None, "Hauptamt", "gesamthaushalt"),
                    (
                        2022,
                        "1-12-produktgruppe-122",
                        "Produktgruppe",
                        "122",
                        "1.2.2",
                        "Ordnung",
                        "sachbereich-1",
                    ),
                ]
            elif "FROM published.haushalt_document" in q:
                self._all = [
                    (
                        2022,
                        "budget_plan",
                        "Haushaltsplan 2022",
                        "https://example.invalid/2022.pdf",
                        sha,
                        290,
                        fetched,
                        5,
                        0,
                        None,
                        None,
                    )
                ]
            return self

        def executemany(self, query: str, params: Any) -> None:
            if "published.haushalt_unit" in query:
                self.unit_rows = list(params)
            elif "published.haushalt_correction" in query:
                self.correction_rows = list(params)

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self) -> None:
            self.cur = _FakeCursor()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return self.cur

    refile = Refile(
        plan_year=2022,
        page=105,
        statement="result",
        level="Produktgruppe",
        key="122",
        slug="1-12-produktgruppe-122",
        reason="Printed heading 1.1.1 belongs to 1.2.2",
        note="Auf Seite 105 steht die Ueberschrift 1.1.1; die Zahlen gehoeren zu 1.2.2 Ordnung.",
    )
    conn: Any = _FakeConn()
    res = release_mod.release(
        conn,
        instance,
        out_dir=tmp_path,
        released_by="tester",
        released_at=released,
        corrections=(refile,),
    )

    assert res.released is True
    plan_summary = res.plans[0]
    assert plan_summary.released is True
    assert plan_summary.structure_mismatches == ()
    assert plan_summary.held_back_tables == ()
    assert plan_summary.tables_released == 5
    assert plan_summary.plan_year_totals == ResultTotals(income=500, expenses=400, result=100)
    assert len(plan_summary.refiled_tables) == 1
    assert plan_summary.refiled_tables[0].to_manifest_dict() == {
        "plan_year": 2022,
        "page": 105,
        "statement": "result",
        "from_unit": {
            "slug": "1-11-produktgruppe-111",
            "level": "Produktgruppe",
            "key": "111",
            "name": "Verwaltung",
        },
        "to_unit": {
            "slug": "1-12-produktgruppe-122",
            "level": "Produktgruppe",
            "key": "122",
            "name": "Ordnung",
        },
        "reason": "Printed heading 1.1.1 belongs to 1.2.2",
        "note": "Auf Seite 105 steht die Ueberschrift 1.1.1; die Zahlen gehoeren zu 1.2.2 Ordnung.",
    }
    assert len(conn.cur.correction_rows) == 1
    assert conn.cur.correction_rows[0][1] == 2022
    assert conn.cur.correction_rows[0][4] == "refile"
    assert conn.cur.correction_rows[0][5] == "1-12-produktgruppe-122"
    assert conn.cur.correction_rows[0][12:15] == ("Produktgruppe", "111", "Verwaltung")
    assert conn.cur.correction_rows[0][23] == refile.note

    # Refiled table 103 was inserted with overridden target slug, part=1, and check_status='rounding'.
    assert 103 not in conn.cur.bulk_amount_table_ids
    assert sorted(conn.cur.bulk_amount_table_ids) == [100, 101, 102, 104]
    assert len(conn.cur.refiled_inserts) == 1
    assert "1-12-produktgruppe-122" in conn.cur.refiled_inserts[0]
    assert "rounding" in conn.cur.refiled_inserts[0]
    assert conn.cur.refiled_inserts[0][-1] == 103

    # Manifest records the applied refile and validates against the spec JSON schema.
    assert res.out_dir is not None
    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["refiled"] == [plan_summary.refiled_tables[0].to_manifest_dict()]
    schema_path = (
        Path(__file__).resolve().parents[4]
        / "spec"
        / "release"
        / "haushalt"
        / "manifest.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    jsonschema.validate(instance=manifest, schema=schema)

    summary_text = format_release_summary(res)
    assert "refiled:" in summary_text
    assert "page 105" in summary_text
    assert "1-12-produktgruppe-122" in summary_text


def test_release_still_holds_back_refiled_table_when_own_sums_fail(
    musterstadt_dir: Path,
) -> None:
    """A refiled table whose own arithmetic fails stays held back and blocks the structure check."""
    from contextlib import contextmanager

    from haushalt.instance import Refile, load_instance

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    sha = "d" * 64

    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2022,
                        "budget_plan",
                        "Plan 2022",
                        "https://example.invalid/22.pdf",
                        sha,
                        10,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [
                    (1, "sachbereich-1", "Sachbereich", "1", None, "Hauptamt", None),
                    (2, "produktgruppe-111", "Produktgruppe", "111", "1.1.1", "Verwaltung", 1),
                    (3, "produktgruppe-122", "Produktgruppe", "122", "1.2.2", "Ordnung", 1),
                ]
            elif "FROM haushalt.plan_table" in q:
                self._all = [
                    (101, 1, "result", 1, "exact", None, [99]),
                    (102, 2, "result", 1, "exact", None, [102]),
                    (
                        103,
                        2,
                        "result",
                        2,
                        "incomplete",
                        "page 105: duplicate result table for Produktgruppe 111 (already on page 102); "
                        "row 19 column 6: printed 50, computed 999 (rows)",
                        [105],
                    ),
                ]
            elif "amount_cents IS NOT NULL" in q:
                self._one = None
            elif "FROM haushalt.line" in q:
                table_ids = set(params[0])
                rows: list[tuple[Any, ...]] = []
                if 101 in table_ids:
                    rows.extend(
                        [
                            (101, 10, "plan", 2022, 500),
                            (101, 18, "plan", 2022, 400),
                            (101, 26, "plan", 2022, 100),
                        ]
                    )
                if 102 in table_ids:
                    rows.extend(
                        [
                            (102, 10, "plan", 2022, 300),
                            (102, 18, "plan", 2022, 250),
                            (102, 26, "plan", 2022, 50),
                        ]
                    )
                self._all = rows
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self) -> None:
            self.cur = _FakeCursor()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return self.cur

    refile = Refile(
        plan_year=2022,
        page=105,
        statement="result",
        level="Produktgruppe",
        key="122",
        reason="Printed heading 1.1.1 belongs to 1.2.2",
        note="Auf Seite 105 steht die Ueberschrift 1.1.1; die Zahlen gehoeren zu 1.2.2.",
    )
    res = release_mod.release(
        _FakeConn(),  # type: ignore[arg-type]
        instance,
        released_by="tester",
        released_at=released,
        corrections=(refile,),
    )
    assert res.released is False
    assert res.plans[0].rejection_reason == "structure check failed"
    assert len(res.plans[0].held_back_tables) == 1
    assert res.plans[0].held_back_tables[0].unit_slug == "produktgruppe-122"


def test_evaluate_plans_packs_partial_vs_overall_result_rows_by_unit_level(
    tmp_path: Path,
) -> None:
    """Partial tables never fall back to Muster 1 rows (10/17/22) when row 26 is absent."""
    from haushalt.instance import AreaConfig, InstanceConfig
    from haushalt.release import _evaluate_plans, _LoadedPlan
    from haushalt.structure import ColumnKey, ResultTotals

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )

    class _FakeCursor:
        def __init__(self) -> None:
            self._all: list[Any] = []

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
            q = " ".join(query.split())
            if "FROM haushalt.unit" in q:
                self._all = [
                    (1, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
                    (2, "sachbereich-1", "Sachbereich", "1", None, "Hauptamt", None),
                    (3, "produktgruppe-111", "Produktgruppe", "111", "1.1.1", "Verwaltung", 2),
                ]
            elif "FROM haushalt.plan_table" in q:
                self._all = [
                    (101, 1, "result", 1, "exact", None, [1]),
                    (102, 2, "result", 1, "exact", None, [2]),
                    (103, 3, "result", 1, "exact", None, [3]),
                ]
            elif "FROM haushalt.line" in q:
                self._all = [
                    # Overall Muster 1 table (rows 10, 17, 22).
                    (101, 10, "plan", 2022, 500),
                    (101, 17, "plan", 2022, 400),
                    (101, 22, "plan", 2022, 100),
                    # Partial department table (rows 10, 17, 18, 22, 26 in 2022; row 26 absent in 2020).
                    (102, 10, "plan", 2022, 500),
                    (102, 17, "plan", 2022, 5),
                    (102, 18, "plan", 2022, 400),
                    (102, 22, "plan", 2022, 12),
                    (102, 26, "plan", 2022, 100),
                    (102, 10, "result", 2020, 450),
                    (102, 17, "result", 2020, 7),
                    (102, 18, "result", 2020, 390),
                    (102, 22, "result", 2020, 15),
                    # Partial leaf table with the same 2020 column where row 26 is absent.
                    (103, 10, "plan", 2022, 500),
                    (103, 17, "plan", 2022, 5),
                    (103, 18, "plan", 2022, 400),
                    (103, 22, "plan", 2022, 12),
                    (103, 26, "plan", 2022, 100),
                    (103, 10, "result", 2020, 450),
                    (103, 17, "result", 2020, 7),
                    (103, 18, "result", 2020, 390),
                    (103, 22, "result", 2020, 15),
                ]
            else:
                self._all = []
            return self

        def fetchall(self) -> list[Any]:
            return list(self._all)

    plan = _LoadedPlan(
        load_id=10,
        document_id=1,
        area_id=1,
        plan_year=2022,
        kind="budget_plan",
        title="Haushaltsplan 2022",
        official_url="https://example.invalid/22.pdf",
        sha256="a" * 64,
        pages=3,
        fetched_at=datetime(2026, 12, 18, tzinfo=UTC),
    )
    evaluated = _evaluate_plans(
        _FakeCursor(),  # type: ignore[arg-type]
        [plan],
        instance,
        hold_backs=(),
        refiles=(),
    )
    assert len(evaluated) == 1
    tree = evaluated[0].tree
    col_2022 = ColumnKey(kind="plan", fiscal_year=2022)
    col_2020 = ColumnKey(kind="result", fiscal_year=2020)

    overall_figs = tree.units["gesamthaushalt"].result_figures
    assert overall_figs is not None
    assert overall_figs[col_2022] == ResultTotals(income=500, expenses=400, result=100)

    leaf_figs = tree.units["produktgruppe-111"].result_figures
    assert leaf_figs is not None
    assert leaf_figs[col_2020] == ResultTotals(income=450, expenses=390, result=0)
    assert evaluated[0].summary.totals[col_2020] == ResultTotals(income=450, expenses=390, result=0)


def _fake_result_table_join_rows(
    table_id: int,
    *,
    page: int,
    plan_year: int,
    income: int,
    expenses: int,
    row24: int | None,
    row25: int,
    row26: int,
) -> list[tuple[Any, ...]]:
    """Build ``LEFT JOIN haushalt.amount`` rows for a complete 26-row partial result table."""
    values: dict[int, int | None] = dict.fromkeys(range(1, 27), 0)
    values[4] = income
    values[10] = income
    values[11] = expenses
    values[18] = expenses
    values[19] = income - expenses
    values[23] = income - expenses
    values[24] = row24
    values[25] = row25
    values[26] = row26
    rows: list[tuple[Any, ...]] = []
    for pos, rno in enumerate(range(1, 27), start=1):
        val = values[rno]
        line_id = table_id * 100 + pos
        is_total = rno in (10, 18, 19, 22, 23, 26)
        if val is None:
            rows.append(
                (
                    table_id,
                    line_id,
                    pos,
                    rno,
                    None,
                    None,
                    is_total,
                    [],
                    f"Zeile {rno}",
                    page,
                    None,
                    None,
                    None,
                    None,
                )
            )
        else:
            rows.append(
                (
                    table_id,
                    line_id,
                    pos,
                    rno,
                    None,
                    None,
                    is_total,
                    [],
                    f"Zeile {rno}",
                    page,
                    6,
                    "plan",
                    plan_year,
                    val,
                )
            )
    return rows


def test_release_applies_amends_before_checks_and_records_in_db_and_manifest(
    musterstadt_dir: Path,
    tmp_path: Path,
) -> None:
    """An amend fixes a failed table, publishes corrected amounts, and writes correction + manifest."""
    from contextlib import contextmanager

    from haushalt.instance import Amend, CorrectionsError, load_instance

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    sha = "e" * 64

    # Parent sachbereich-1 prints 36000 / 21400 / 14300.
    # Leaf produktgruppe-546 prints row 24 = -300, row 25 = 300, row 26 = 14300 -> fails check.
    # Amending row 24 (-300 -> 0) makes 546 pass and makes sachbereich-1's structure check pass.
    # A second leaf produktgruppe-999 has a failed financial table with NO amend -> stays held back.
    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []
            self.bulk_amount_table_ids: list[int] = []
            self.amended_amount_rows: list[tuple[Any, ...]] = []
            self.correction_rows: list[tuple[Any, ...]] = []
            self.held_back_rows: list[tuple[Any, ...]] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2020,
                        "budget_plan",
                        "Haushaltsplan 2020",
                        "https://example.invalid/2020.pdf",
                        sha,
                        300,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [
                    (1, "sachbereich-1", "Sachbereich", "1", None, "Buergerservice", None),
                    (2, "produktgruppe-546", "Produktgruppe", "546", "5.4.6", "Parken", 1),
                    (3, "produktgruppe-547", "Produktgruppe", "547", "5.4.7", "Sonstiges", 1),
                ]
            elif "INSERT INTO published.haushalt_amount" in q and "WHERE pt.id = ANY" in q:
                self.bulk_amount_table_ids = list(params[-1])
            elif "FROM haushalt.plan_table" in q:
                self._all = [
                    (101, 1, "result", 1, "exact", None, [100]),
                    (
                        102,
                        2,
                        "result",
                        1,
                        "failed",
                        "row 26 column 6: printed 14300, computed 14000 (rows)",
                        [235],
                    ),
                    (
                        103,
                        3,
                        "financial",
                        1,
                        "failed",
                        "row 35 column 6: printed 10, computed 0 (rows)",
                        [250],
                    ),
                ]
            elif "LEFT JOIN haushalt.amount" in q:
                tids = set(params[0])
                out: list[tuple[Any, ...]] = []
                if 102 in tids:
                    out.extend(
                        _fake_result_table_join_rows(
                            102,
                            page=235,
                            plan_year=2020,
                            income=36000,
                            expenses=21400,
                            row24=-300,
                            row25=300,
                            row26=14300,
                        )
                    )
                self._all = out
            elif "l.row_no = ANY(%s)" in q:
                tids = set(params[0])
                row_nos = set(params[1])
                out = []
                if 101 in tids:
                    out.extend(
                        row
                        for row in [
                            (101, 10, "plan", 2020, 36000),
                            (101, 18, "plan", 2020, 21400),
                            (101, 26, "plan", 2020, 14300),
                        ]
                        if row[1] in row_nos
                    )
                self._all = out
            elif q.startswith("SELECT label FROM core.release"):
                self._all = []
            elif "INSERT INTO core.release" in q:
                self._one = (7,)
            elif "FROM core.document d JOIN core.source" in q or "FROM haushalt.schedule_" in q:
                self._all = []
            elif "FROM published.haushalt_amount" in q:
                self._all = list(self.amended_amount_rows)
            elif "FROM published.haushalt_unit" in q:
                self._all = [
                    (2020, "sachbereich-1", "Sachbereich", "1", None, "Buergerservice", None),
                    (
                        2020,
                        "produktgruppe-546",
                        "Produktgruppe",
                        "546",
                        "5.4.6",
                        "Parken",
                        "sachbereich-1",
                    ),
                ]
            elif "FROM published.haushalt_document" in q:
                self._all = [
                    (
                        2020,
                        "budget_plan",
                        "Haushaltsplan 2020",
                        "https://example.invalid/2020.pdf",
                        sha,
                        300,
                        fetched,
                        2,
                        1,
                        None,
                        None,
                    )
                ]
            return self

        def executemany(self, query: str, params: Any) -> None:
            if "published.haushalt_amount" in query:
                # Strip release_id for export rows while retaining full rows to inspect.
                self.amended_amount_rows = [row[1:] for row in params]
            elif "published.haushalt_correction" in query:
                self.correction_rows = list(params)
            elif "published.haushalt_held_back" in query:
                self.held_back_rows = list(params)

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self) -> None:
            self.cur = _FakeCursor()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return self.cur

    good_amend = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=24,
        column=6,
        printed=-300,
        corrected=0,
        note="Zeile 24 druckt versehentlich -300 EUR statt 0 EUR.",
    )
    conn: Any = _FakeConn()
    res = release_mod.release(
        conn,
        instance,
        out_dir=tmp_path,
        released_by="tester",
        released_at=released,
        corrections=(good_amend,),
    )
    assert res.released is True
    plan = res.plans[0]
    assert plan.released is True
    assert plan.structure_mismatches == ()
    assert plan.tables_released == 2
    assert [(h.unit_slug, h.statement) for h in plan.held_back_tables] == [
        ("produktgruppe-547", "financial")
    ]
    assert len(plan.amended_cells) == 1
    assert plan.amended_cells[0].to_manifest_dict() == {
        "plan_year": 2020,
        "document": sha,
        "page": 235,
        "unit": {
            "slug": "produktgruppe-546",
            "level": "Produktgruppe",
            "key": "546",
            "name": "Parken",
        },
        "statement": "result",
        "row": 24,
        "item": None,
        "column": 6,
        "fiscal_year": 2020,
        "printed": -300,
        "corrected": 0,
        "note": "Zeile 24 druckt versehentlich -300 EUR statt 0 EUR.",
    }

    # Published amounts for amended table 102 carry the corrected value 0 on row 24 and status exact.
    assert conn.cur.bulk_amount_table_ids == [101]
    row24_pub = next(r for r in conn.cur.amended_amount_rows if r[6] == 24)
    assert row24_pub[15] == 0
    assert row24_pub[16] == "exact"

    # published.haushalt_correction holds the amend row with all required fields.
    assert len(conn.cur.correction_rows) == 1
    crow = conn.cur.correction_rows[0]
    assert crow[1] == 2020
    assert crow[4] == "amend"
    assert crow[5:9] == ("produktgruppe-546", "Produktgruppe", "546", "Parken")
    assert crow[9:12] == ("result", 1, 235)
    assert crow[12:15] == (None, None, None)
    assert crow[15:23] == (24, None, "Zeile 24", 6, 2020, "plan", -300, 0)
    assert crow[23] == good_amend.note

    # Manifest validates against spec/release/haushalt/manifest.schema.json.
    assert res.out_dir is not None
    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["amended"] == [plan.amended_cells[0].to_manifest_dict()]
    schema_path = (
        Path(__file__).resolve().parents[4]
        / "spec"
        / "release"
        / "haushalt"
        / "manifest.schema.json"
    )
    jsonschema.validate(
        instance=manifest, schema=json.loads(schema_path.read_text(encoding="utf-8"))
    )

    summary_text = format_release_summary(res)
    assert "amended:" in summary_text
    assert "produktgruppe-546" in summary_text

    # An amend whose sums still fail aborts the release naming the entry.
    bad_amend = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=24,
        column=6,
        printed=-300,
        corrected=100,
        note="Summe stimmt weiterhin nicht.",
    )
    with pytest.raises(CorrectionsError) as exc_bad:
        release_mod.release(
            _FakeConn(),  # type: ignore[arg-type]
            instance,
            released_by="tester",
            released_at=released,
            corrections=(bad_amend,),
        )
    assert bad_amend.describe() in str(exc_bad.value)


def test_release_uses_amended_parent_summary_totals_in_structure_check(
    musterstadt_dir: Path,
) -> None:
    """Amending a parent table's row 25 and row 26 feeds the amended row 26 into check_structure."""
    from haushalt.instance import Amend, load_instance
    from haushalt.release import _evaluate_plans, _LoadedPlan

    instance = load_instance(musterstadt_dir)

    # Parent sachbereich-3 prints row 25 = 215700 and row 26 = -6997200 (off by 4000 vs leaf -7001200).
    class _FakeCursor:
        def __init__(self) -> None:
            self._all: list[Any] = []

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
            q = " ".join(query.split())
            if "FROM haushalt.unit" in q:
                self._all = [
                    (1, "sachbereich-3", "Sachbereich", "3", None, "Buergerservice", None),
                    (2, "produktgruppe-546", "Produktgruppe", "546", "5.4.6", "Parken", 1),
                ]
            elif "FROM haushalt.plan_table" in q:
                self._all = [
                    (101, 1, "result", 1, "exact", None, [155]),
                    (102, 2, "result", 1, "exact", None, [230]),
                ]
            elif "LEFT JOIN haushalt.amount" in q:
                self._all = _fake_result_table_join_rows(
                    101,
                    page=155,
                    plan_year=2022,
                    income=4120600,
                    expenses=10902100,
                    row24=None,
                    row25=215700,
                    row26=-6997200,
                )
            elif "l.row_no = ANY(%s)" in q:
                tids = set(params[0])
                row_nos = set(params[1])
                out: list[tuple[Any, ...]] = []
                if 102 in tids:
                    out.extend(
                        row
                        for row in [
                            (102, 10, "plan", 2022, 4120600),
                            (102, 18, "plan", 2022, 10902100),
                            (102, 26, "plan", 2022, -7001200),
                        ]
                        if row[1] in row_nos
                    )
                self._all = out
            return self

        def fetchall(self) -> list[Any]:
            return list(self._all)

    plan = _LoadedPlan(
        load_id=10,
        document_id=1,
        area_id=1,
        plan_year=2022,
        kind="budget_plan",
        title="Haushaltsplan 2022",
        official_url="https://example.invalid/2022.pdf",
        sha256="f" * 64,
        pages=250,
        fetched_at=datetime(2026, 12, 18, tzinfo=UTC),
    )
    amends = (
        Amend(
            plan_year=2022,
            statement="result",
            level="Sachbereich",
            key="3",
            page=155,
            row=25,
            column=6,
            printed=215700,
            corrected=219700,
            note="Zeile 25 um 4.000 EUR korrigiert.",
        ),
        Amend(
            plan_year=2022,
            statement="result",
            level="Sachbereich",
            key="3",
            page=155,
            row=26,
            column=6,
            printed=-6997200,
            corrected=-7001200,
            note="Zeile 26 um 4.000 EUR korrigiert.",
        ),
    )
    evaluated = _evaluate_plans(
        _FakeCursor(),  # type: ignore[arg-type]
        [plan],
        instance,
        hold_backs=(),
        refiles=(),
        amends=amends,
    )
    assert evaluated[0].summary.released is True
    assert evaluated[0].summary.structure_mismatches == ()
    assert evaluated[0].summary.held_back_tables == ()
    assert len(evaluated[0].summary.amended_cells) == 2


def test_release_applies_assign_writes_unit_code_and_records_manifest(
    musterstadt_dir: Path,
    tmp_path: Path,
) -> None:
    """An [[assign]] entry populates published.haushalt_unit.code, manifest.assigned and task lens."""
    from contextlib import contextmanager

    from haushalt.answers import (
        AmountRow,
        DocumentRow,
        PublishedRelease,
        UnitRow,
        get_lens,
        get_unit,
    )
    from haushalt.instance import Assign, CorrectionsError, load_instance
    from malenter.freeze import ReleaseRow

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    sha = "a" * 64

    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []
            self.unit_rows: list[tuple[Any, ...]] = []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM haushalt.current_load" in q:
                self._all = [
                    (
                        10,
                        1,
                        1,
                        2026,
                        "budget_plan",
                        "Haushaltsplan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        100,
                        fetched,
                    )
                ]
            elif "FROM haushalt.unit" in q:
                self._all = [
                    (1, "sonderbudget-9", "Sonderbudget", "9", None, "Sonderaufgabe", None),
                    (2, "produktbudget-910101", "Produktbudget", "910101", None, "Schutz", 1),
                    (3, "produktbudget-999", "Produktbudget", "999", None, "Unveroeffentlicht", 1),
                ]
            elif "FROM haushalt.plan_table" in q:
                self._all = [
                    (101, 1, "result", 1, "exact", None, [50]),
                    (102, 2, "result", 1, "exact", None, [51]),
                    (103, 3, "result", 1, "failed", "row 26 column 6: mismatch", [52]),
                ]
            elif "l.row_no = ANY(%s)" in q:
                tids = set(params[0])
                row_nos = set(params[1])
                out: list[tuple[Any, ...]] = []
                for tid in (101, 102):
                    if tid in tids:
                        out.extend(
                            row
                            for row in [
                                (tid, 10, "plan", 2026, 50_000),
                                (tid, 18, "plan", 2026, 900_000),
                                (tid, 26, "plan", 2026, -850_000),
                            ]
                            if row[1] in row_nos
                        )
                self._all = out
            elif q.startswith("SELECT label FROM core.release"):
                self._all = []
            elif "INSERT INTO core.release" in q:
                self._one = (11,)
            elif (
                "FROM core.document d JOIN core.source" in q
                or "FROM published.haushalt_amount" in q
                or "FROM haushalt.tax_overview" in q
                or "FROM haushalt.schedule_" in q
                or "FROM published.haushalt_tax_overview" in q
            ):
                self._all = []
            elif "FROM published.haushalt_unit" in q:
                self._all = [row[1:] for row in self.unit_rows]
            elif "FROM published.haushalt_document" in q:
                self._all = [
                    (
                        2026,
                        "budget_plan",
                        "Haushaltsplan 2026",
                        "https://example.invalid/2026.pdf",
                        sha,
                        100,
                        fetched,
                        2,
                        1,
                        None,
                        None,
                    )
                ]
            return self

        def executemany(self, query: str, params_seq: Any) -> None:
            if "INSERT INTO published.haushalt_unit" in " ".join(query.split()):
                self.unit_rows = list(params_seq)

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return list(self._all)

    class _FakeConn:
        def __init__(self, cur: _FakeCursor) -> None:
            self._cur = cur
            self.info = type("_Info", (), {"transaction_status": 0})()

        @contextmanager
        def transaction(self) -> Any:
            yield

        def cursor(self) -> _FakeCursor:
            return self._cur

    assign = Assign(
        plan_year=2026,
        slug="produktbudget-910101",
        code="1.2.6",
        reason="Product group 1.2.6 per prior plan and overview.",
    )
    cursor = _FakeCursor()
    result = release_mod.release(
        _FakeConn(cursor),  # type: ignore[arg-type]
        instance,
        released_by="Test Operator",
        out_dir=tmp_path,
        released_at=released,
        corrections=(assign,),
    )
    assert result.released is True
    assert result.out_dir is not None

    # Assigned code landed on published.haushalt_unit, while parent stays codeless.
    by_slug = {row[2]: row[5] for row in cursor.unit_rows}
    assert by_slug == {
        "sonderbudget-9": None,
        "produktbudget-910101": "1.2.6",
    }

    # Manifest lists assigned entry and validates against manifest.schema.json.
    manifest = json.loads((result.out_dir / "manifest.json").read_text(encoding="utf-8"))
    schema = json.loads(
        (
            Path(__file__).resolve().parents[4]
            / "spec"
            / "release"
            / "haushalt"
            / "manifest.schema.json"
        ).read_text(encoding="utf-8")
    )
    jsonschema.Draft202012Validator(schema).validate(manifest)
    assert manifest["assigned"] == [
        {
            "plan_year": 2026,
            "unit": {
                "slug": "produktbudget-910101",
                "level": "Produktbudget",
                "key": "910101",
                "name": "Schutz",
            },
            "code": "1.2.6",
            "reason": "Product group 1.2.6 per prior plan and overview.",
        }
    ]

    # Operator summary renders the applied assignment visibly.
    summary_text = format_release_summary(result)
    assert "assigned:" in summary_text
    assert "produktbudget-910101 -> 1.2.6" in summary_text

    # Answers task lens and get_unit place the leaf under group-1-2-6 with no unassigned node.
    published = PublishedRelease(
        release=ReleaseRow(
            release_id=11,
            dataset_id="haushalt",
            label="2026-12-18.1",
            released_at=released,
            licence="CC-BY-4.0",
            ars=instance.area.ars,
            area_name="Musterstadt",
            note=None,
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Haushaltsplan 2026",
                official_url="https://example.invalid/2026.pdf",
                sha256=sha,
                pages=100,
                fetched_at=fetched,
                tables=2,
                held_back=1,
            ),
        ),
        units=tuple(
            UnitRow(
                plan_year=int(r[1]),
                slug=str(r[2]),
                level=str(r[3]),
                key=r[4],
                code=r[5],
                name=str(r[6]),
                parent_slug=r[7],
            )
            for r in cursor.unit_rows
        ),
        amounts=(
            AmountRow(
                ars=instance.area.ars,
                plan_year=2026,
                statement="result",
                unit_slug="produktbudget-910101",
                part=1,
                position=1,
                row_no=10,
                item_no=None,
                breakdown=None,
                is_total=True,
                account_groups=(),
                label="Ertraege",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=50_000,
                check_status="exact",
                document_sha256=sha,
                page=51,
            ),
            AmountRow(
                ars=instance.area.ars,
                plan_year=2026,
                statement="result",
                unit_slug="produktbudget-910101",
                part=1,
                position=2,
                row_no=18,
                item_no=None,
                breakdown=None,
                is_total=True,
                account_groups=(),
                label="Aufwendungen",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=900_000,
                check_status="exact",
                document_sha256=sha,
                page=51,
            ),
            AmountRow(
                ars=instance.area.ars,
                plan_year=2026,
                statement="result",
                unit_slug="produktbudget-910101",
                part=1,
                position=3,
                row_no=26,
                item_no=None,
                breakdown=None,
                is_total=True,
                account_groups=(),
                label="Ergebnis",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=-850_000,
                check_status="exact",
                document_sha256=sha,
                page=51,
            ),
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    lens = get_lens(published, instance.area.ars, 2026, "task")
    node_ids = {n["id"] for n in lens["nodes"]}
    assert "unassigned" not in node_ids
    assert "group-1-2-6" in node_ids
    by_id = {n["id"]: n for n in lens["nodes"]}
    assert by_id["produktbudget-910101"]["parent"] == "group-1-2-6"
    assert by_id["group-1-2-6"]["figures"][0]["expenses"] == 900_000

    unit_detail = get_unit(published, instance.area.ars, 2026, "produktbudget-910101")
    assert [step["id"] for step in unit_detail["trails"]["task"]] == [
        "root",
        "area-1",
        "group-1-2-6",
        "produktbudget-910101",
    ]

    # Assigning a code to a unit whose tables are all held back / failed aborts naming the entry.
    unpub_assign = Assign(
        plan_year=2026,
        slug="produktbudget-999",
        code="1.2.8",
        reason="Should fail because unit has no released table.",
    )
    with pytest.raises(CorrectionsError) as exc_unpub:
        release_mod.release(
            _FakeConn(_FakeCursor()),  # type: ignore[arg-type]
            instance,
            released_by="Test Operator",
            released_at=released,
            corrections=(unpub_assign,),
        )
    assert unpub_assign.describe() in str(exc_unpub.value)
    assert "no released tables" in str(exc_unpub.value)

    # Assigning a code to a non-leaf parent unit (with published children) aborts naming the entry.
    parent_assign = Assign(
        plan_year=2026,
        slug="sonderbudget-9",
        code="1.2.6.00",
        reason="Should fail because sonderbudget-9 is a container above produktbudget-910101.",
    )
    with pytest.raises(CorrectionsError) as exc_parent:
        release_mod.release(
            _FakeConn(_FakeCursor()),  # type: ignore[arg-type]
            instance,
            released_by="Test Operator",
            released_at=released,
            corrections=(parent_assign,),
        )
    assert parent_assign.describe() in str(exc_parent.value)
    assert "not a leaf" in str(exc_parent.value)


def test_release_assign_preserves_printed_group_label_and_rejects_conflicting_3part_code(
    musterstadt_dir: Path,
) -> None:
    """A 3-part [[assign]] cannot overwrite a printed group label; 4-part codes keep the group name."""
    from haushalt.answers import AmountRow, DocumentRow, PublishedRelease, UnitRow, get_lens
    from haushalt.instance import Assign, CorrectionsError, load_instance
    from haushalt.release import _evaluate_plans, _LoadedPlan, resolve_unit_code
    from malenter.freeze import ReleaseRow

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)

    class _TwoPlanCursor:
        def __init__(self) -> None:
            self._all: list[Any] = []

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _TwoPlanCursor:
            q = " ".join(query.split())
            if "FROM haushalt.unit" in q:
                load_id = int(params[0])
                if load_id == 1:
                    self._all = [
                        (
                            1,
                            "budgetgruppe-3103",
                            "Budgetgruppe",
                            "3103",
                            "1.2.6",
                            "Brandschutz",
                            None,
                        ),
                        (2, "sonderbudget-8", "Sonderbudget", "8", None, "Feuerwehr", None),
                    ]
                else:
                    self._all = [
                        (
                            3,
                            "produktbudget-810101",
                            "Produktbudget",
                            "810101",
                            None,
                            "Brandschutz und Katastrophenschutz",
                            None,
                        ),
                    ]
            elif "FROM haushalt.plan_table" in q:
                load_id = int(params[0])
                if load_id == 1:
                    self._all = [
                        (101, 1, "result", 1, "exact", None, [10]),
                        (102, 2, "result", 1, "exact", None, [20]),
                    ]
                else:
                    self._all = [(201, 3, "result", 1, "exact", None, [30])]
            elif "l.row_no = ANY(%s)" in q:
                tids = set(params[0])
                row_nos = set(params[1])
                out: list[tuple[Any, ...]] = []
                if 101 in tids:
                    out.extend(
                        row
                        for row in [
                            (101, 10, "plan", 2024, 0),
                            (101, 18, "plan", 2024, 0),
                            (101, 26, "plan", 2024, 0),
                        ]
                        if row[1] in row_nos
                    )
                if 102 in tids:
                    out.extend(
                        row
                        for row in [
                            (102, 10, "plan", 2024, 1000),
                            (102, 18, "plan", 2024, 5000),
                            (102, 26, "plan", 2024, -4000),
                        ]
                        if row[1] in row_nos
                    )
                if 201 in tids:
                    out.extend(
                        row
                        for row in [
                            (201, 10, "plan", 2026, 1200),
                            (201, 18, "plan", 2026, 6000),
                            (201, 26, "plan", 2026, -4800),
                        ]
                        if row[1] in row_nos
                    )
                self._all = out
            return self

        def fetchall(self) -> list[Any]:
            return list(self._all)

    plans = [
        _LoadedPlan(
            1,
            1,
            1,
            2024,
            "budget_plan",
            "Plan 2024",
            "https://example.invalid/24.pdf",
            "a" * 64,
            50,
            fetched,
        ),
        _LoadedPlan(
            2,
            2,
            1,
            2026,
            "budget_plan",
            "Plan 2026",
            "https://example.invalid/26.pdf",
            "b" * 64,
            50,
            fetched,
        ),
    ]

    # Same-plan conflict: assigning 3-part "1.2.6" to "Feuerwehr" beside printed "1.2.6" "Brandschutz".
    bad_same_plan = Assign(
        plan_year=2024, slug="sonderbudget-8", code="1.2.6", reason="3-part conflict"
    )
    with pytest.raises(CorrectionsError) as exc_same:
        _evaluate_plans(_TwoPlanCursor(), plans, instance, (), assigns=(bad_same_plan,))  # type: ignore[arg-type]
    assert bad_same_plan.describe() in str(exc_same.value)
    assert "Brandschutz" in str(exc_same.value)

    # Cross-plan conflict: assigning 3-part "1.2.6" in 2026 conflicts with 2024's printed "1.2.6" "Brandschutz".
    bad_cross_plan = Assign(
        plan_year=2026,
        slug="produktbudget-810101",
        code="1.2.6",
        reason="cross-plan 3-part conflict",
    )
    with pytest.raises(CorrectionsError) as exc_cross:
        _evaluate_plans(_TwoPlanCursor(), plans, instance, (), assigns=(bad_cross_plan,))  # type: ignore[arg-type]
    assert bad_cross_plan.describe() in str(exc_cross.value)
    assert "Brandschutz" in str(exc_cross.value)

    # Assigning 4-part product code "1.2.6.00" succeeds and keeps "Brandschutz" as group-1-2-6's label in both plans.
    good_assigns = (
        Assign(plan_year=2024, slug="sonderbudget-8", code="1.2.6.00", reason="product code 2024"),
        Assign(
            plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="product code 2026"
        ),
    )
    evaluated = _evaluate_plans(_TwoPlanCursor(), plans, instance, (), assigns=good_assigns)  # type: ignore[arg-type]
    assert all(ev.summary.released for ev in evaluated)

    units: list[UnitRow] = []
    for ev in evaluated:
        for u in ev.tree.units.values():
            if u.slug not in ev.published_unit_slugs:
                continue
            code = resolve_unit_code(u, instance, ev.assigned_codes_by_slug)
            units.append(
                UnitRow(
                    plan_year=ev.loaded.plan_year,
                    slug=u.slug,
                    level=u.level,
                    key=u.key,
                    code=code,
                    name=u.name,
                    parent_slug=ev.tree.parent[u.slug],
                )
            )
    amounts = (
        AmountRow(
            instance.area.ars,
            2024,
            "result",
            "budgetgruppe-3103",
            1,
            1,
            18,
            None,
            None,
            True,
            (),
            "Aufwendungen",
            6,
            "plan",
            2024,
            0,
            "exact",
            "a" * 64,
            10,
        ),
        AmountRow(
            instance.area.ars,
            2024,
            "result",
            "sonderbudget-8",
            1,
            1,
            18,
            None,
            None,
            True,
            (),
            "Aufwendungen",
            6,
            "plan",
            2024,
            5000,
            "exact",
            "a" * 64,
            20,
        ),
        AmountRow(
            instance.area.ars,
            2026,
            "result",
            "produktbudget-810101",
            1,
            1,
            18,
            None,
            None,
            True,
            (),
            "Aufwendungen",
            6,
            "plan",
            2026,
            6000,
            "exact",
            "b" * 64,
            30,
        ),
    )
    published = PublishedRelease(
        release=ReleaseRow(
            1,
            "haushalt",
            "2026-12-18.1",
            fetched,
            "CC-BY-4.0",
            instance.area.ars,
            "Musterstadt",
            None,
        ),
        documents=(
            DocumentRow(
                2024,
                "budget_plan",
                "Plan 2024",
                "https://example.invalid/24.pdf",
                "a" * 64,
                50,
                fetched,
                2,
                0,
            ),
            DocumentRow(
                2026,
                "budget_plan",
                "Plan 2026",
                "https://example.invalid/26.pdf",
                "b" * 64,
                50,
                fetched,
                1,
                0,
            ),
        ),
        units=tuple(units),
        amounts=amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    lens_2024 = {n["id"]: n for n in get_lens(published, instance.area.ars, 2024, "task")["nodes"]}
    lens_2026 = {n["id"]: n for n in get_lens(published, instance.area.ars, 2026, "task")["nodes"]}
    assert lens_2024["group-1-2-6"]["label"] == "Brandschutz"
    assert lens_2026["group-1-2-6"]["label"] == "Brandschutz"
    assert lens_2024["sonderbudget-8"]["label"] == "Feuerwehr"
    assert lens_2026["produktbudget-810101"]["label"] == "Brandschutz und Katastrophenschutz"


def test_release_assign_follows_task_lens_leaf_rule_with_financial_only_child(
    musterstadt_dir: Path,
) -> None:
    """Task-lens leaf rule: result unit with financial-only child is assignable; financial-only child is not."""
    from haushalt.answers import AmountRow, DocumentRow, PublishedRelease, UnitRow, get_lens
    from haushalt.instance import Assign, CorrectionsError, load_instance
    from haushalt.release import _evaluate_plans, _LoadedPlan, resolve_unit_code
    from malenter.freeze import ReleaseRow

    instance = load_instance(musterstadt_dir)
    fetched = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    plans = [
        _LoadedPlan(
            load_id=1,
            document_id=1,
            area_id=1,
            plan_year=2024,
            kind="budget_plan",
            title="Plan 2024",
            official_url="https://example.invalid/24.pdf",
            sha256="c" * 64,
            pages=60,
            fetched_at=fetched,
        )
    ]

    class _FinChildCursor:
        def __init__(self) -> None:
            self._rows: list[tuple[Any, ...]] = []

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _FinChildCursor:
            sql = " ".join(query.split())
            if "FROM haushalt.unit" in sql:
                self._rows = [
                    (1, "sonderbudget-9", "Sonderbudget", "9", None, "Sonderbereich", None),
                    (2, "budgetgruppe-9101", "Budgetgruppe", "9101", None, "Investitionen", 1),
                ]
            elif "FROM haushalt.plan_table" in sql:
                self._rows = [
                    (101, 1, "result", 1, "exact", None, [40]),
                    (102, 2, "financial", 1, "exact", None, [41]),
                ]
            elif "l.row_no = ANY(%s)" in sql:
                tids = set(params[0])
                row_nos = set(params[1])
                self._rows = (
                    [
                        row
                        for row in [
                            (101, 10, "plan", 2024, 1_000),
                            (101, 18, "plan", 2024, 5_000),
                            (101, 26, "plan", 2024, -4_000),
                        ]
                        if row[1] in row_nos
                    ]
                    if 101 in tids
                    else []
                )
            else:
                msg = f"Unexpected query: {sql}"
                raise AssertionError(msg)
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._rows[0] if self._rows else None

    # Half 1: parent with released result table and only a financial-only child IS a task-lens leaf.
    parent_assign = Assign(
        plan_year=2024,
        slug="sonderbudget-9",
        code="1.2.6.00",
        reason="Parent holds the result plan; child only prints a financial plan.",
    )
    evaluated = _evaluate_plans(
        _FinChildCursor(),  # type: ignore[arg-type]
        plans,
        instance,
        (),
        assigns=(parent_assign,),
    )
    assert len(evaluated) == 1
    ev = evaluated[0]
    assert ev.summary.released is True
    assert ev.assigned_codes_by_slug == {"sonderbudget-9": "1.2.6.00"}

    units = tuple(
        UnitRow(
            plan_year=2024,
            slug=u.slug,
            level=u.level,
            key=u.key,
            code=resolve_unit_code(u, instance, ev.assigned_codes_by_slug),
            name=u.name,
            parent_slug=ev.tree.parent[u.slug],
        )
        for u in ev.tree.units.values()
        if u.slug in ev.published_unit_slugs
    )
    amounts = (
        AmountRow(
            instance.area.ars,
            2024,
            "result",
            "sonderbudget-9",
            1,
            1,
            10,
            None,
            None,
            True,
            (),
            "Ertraege",
            1,
            "plan",
            2024,
            1_000,
            "exact",
            "c" * 64,
            40,
        ),
        AmountRow(
            instance.area.ars,
            2024,
            "result",
            "sonderbudget-9",
            1,
            2,
            18,
            None,
            None,
            True,
            (),
            "Aufwendungen",
            1,
            "plan",
            2024,
            5_000,
            "exact",
            "c" * 64,
            40,
        ),
        AmountRow(
            instance.area.ars,
            2024,
            "result",
            "sonderbudget-9",
            1,
            3,
            26,
            None,
            None,
            True,
            (),
            "Ergebnis",
            1,
            "plan",
            2024,
            -4_000,
            "exact",
            "c" * 64,
            40,
        ),
        AmountRow(
            instance.area.ars,
            2024,
            "financial",
            "budgetgruppe-9101",
            1,
            1,
            34,
            None,
            None,
            True,
            (),
            "Investitionen",
            1,
            "plan",
            2024,
            2_000,
            "exact",
            "c" * 64,
            41,
        ),
    )
    published = PublishedRelease(
        release=ReleaseRow(
            1,
            "haushalt",
            "2026-12-18.1",
            fetched,
            "CC-BY-4.0",
            instance.area.ars,
            "Musterstadt",
            None,
        ),
        documents=(
            DocumentRow(
                2024,
                "budget_plan",
                "Plan 2024",
                "https://example.invalid/24.pdf",
                "c" * 64,
                60,
                fetched,
                2,
                0,
            ),
        ),
        units=units,
        amounts=amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    lens = {n["id"]: n for n in get_lens(published, instance.area.ars, 2024, "task")["nodes"]}
    assert "unassigned" not in lens
    assert lens["sonderbudget-9"]["parent"] == "group-1-2-6"

    # Half 2: financial-only child has no released result table and is NOT a task-lens leaf.
    child_assign = Assign(
        plan_year=2024,
        slug="budgetgruppe-9101",
        code="1.2.6.00",
        reason="Should fail because child has no released result table.",
    )
    with pytest.raises(CorrectionsError) as exc_child:
        _evaluate_plans(
            _FinChildCursor(),  # type: ignore[arg-type]
            plans,
            instance,
            (),
            assigns=(child_assign,),
        )
    assert child_assign.describe() in str(exc_child.value)
    assert "result table" in str(exc_child.value)


def _partial_result_rows_with_totals(
    *,
    row1: int,
    row5: int,
    row11: int,
    row13: int,
) -> dict[int, list[int]]:
    """Build exact 26-row Muster 3 partial result amounts across 6 columns."""
    inc = row1 + row5
    exp = row11 + row13
    res = inc - exp
    rows: dict[int, list[int]] = {r: [0] * 6 for r in range(1, 27)}
    rows[1] = [row1] * 6
    rows[5] = [row5] * 6
    rows[10] = [inc] * 6
    rows[11] = [row11] * 6
    rows[13] = [row13] * 6
    rows[18] = [exp] * 6
    rows[19] = [res] * 6
    rows[23] = [res] * 6
    rows[26] = [res] * 6
    return rows


def _overall_result_rows_with_plan_offset(
    *,
    row1: int,
    row5: int,
    row11: int,
    row13: int,
    plan_year_offset: int,
) -> dict[int, list[int]]:
    """Build exact 22-row Muster 1 overall result amounts with an offset in col 6 (index 2)."""
    rows: dict[int, list[int]] = {r: [0] * 6 for r in range(1, 23)}
    rows[1] = [row1] * 6
    rows[5] = [row5 + (plan_year_offset if idx == 2 else 0) for idx in range(6)]
    rows[10] = [rows[1][idx] + rows[5][idx] for idx in range(6)]
    rows[11] = [row11] * 6
    rows[13] = [row13 + (plan_year_offset if idx == 2 else 0) for idx in range(6)]
    rows[17] = [rows[11][idx] + rows[13][idx] for idx in range(6)]
    rows[18] = [rows[10][idx] - rows[17][idx] for idx in range(6)]
    rows[22] = list(rows[18])
    return rows


@pytest.mark.parametrize(
    ("whole_budget_level", "root_levels"),
    [
        (None, ("Gesamtbudget",)),
        ("Gesamtbudget", ("Gesamtbudget",)),
        ("Kernhaushalt", ("Kernhaushalt",)),
    ],
)
def test_release_rejects_plan_whose_leaves_differ_from_printed_overall_result_plan_until_amended(
    tmp_path: Path,
    sheet: Any,
    mapped_load_cursor: Any,
    whole_budget_level: str | None,
    root_levels: tuple[str, ...],
) -> None:
    """Reader-to-release check blocks on printed overall mismatch even beside a whole-budget partial."""
    from budget_pdf.plans import read_tables
    from haushalt.instance import Amend, AreaConfig, InstanceConfig
    from haushalt.load import map_reading
    from haushalt.release import _evaluate_plans, _LoadedPlan, blocks_release
    from haushalt.structure import ColumnKey, ResultTotals

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=root_levels,
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )

    # Synthetic pages: overall Ergebnisplan 2024 (p. 10) carries +50,000 in col 6 (Ansatz 2024)
    # rows 5, 10, 13 and 17 compared with the two leaf partial plans (and any whole-budget partial).
    ov_page = (
        sheet("result", 2024, units=())
        .rows(
            _overall_result_rows_with_plan_offset(
                row1=100_000,
                row5=30_000,
                row11=110_000,
                row13=30_000,
                plan_year_offset=50_000,
            )
        )
        .page(10)
    )
    ov_page.lines[0].words[0].text = "Ergebnisplan"

    pages = [ov_page]
    if whole_budget_level is not None:
        pages.append(
            sheet("result", 2024, units=((whole_budget_level, "0", whole_budget_level),))
            .rows(
                _partial_result_rows_with_totals(
                    row1=100_000,
                    row5=30_000,
                    row11=110_000,
                    row13=30_000,
                )
            )
            .page(15)
        )

    pages.append(
        sheet("result", 2024, units=(("Budgetgruppe", "1001", "1.1.1", "Verwaltung"),))
        .rows(_partial_result_rows_with_totals(row1=100_000, row5=0, row11=110_000, row13=0))
        .page(20)
    )
    pages.append(
        sheet("result", 2024, units=(("Budgetgruppe", "4001", "1.1.1", "Gebaeude"),))
        .rows(_partial_result_rows_with_totals(row1=0, row5=30_000, row11=0, row13=30_000))
        .page(30)
    )

    reading = read_tables(pages, profile=SCHLESWIG_HOLSTEIN)
    mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
    plan = _LoadedPlan(
        load_id=1,
        document_id=1,
        area_id=1,
        plan_year=2024,
        kind="budget_plan",
        title="Haushaltsplan 2024",
        official_url="https://example.invalid/plan.pdf",
        sha256="b" * 64,
        pages=40,
        fetched_at=datetime(2026, 12, 19, tzinfo=UTC),
    )

    # 1. Without amends: release fails because summed leaves differ from printed overall result plan.
    [rejected] = _evaluate_plans(
        mapped_load_cursor({1: mapped}),
        [plan],
        instance,
        hold_backs=(),
    )
    assert rejected.tree.top_level == ("gesamthaushalt",)
    assert rejected.summary.released is False
    assert rejected.summary.rejection_reason == "structure check failed"
    blocking = blocks_release(rejected.summary.structure_mismatches, 2024)
    assert len(blocking) == 1
    assert blocking[0].unit.slug == "gesamthaushalt"
    assert blocking[0].mismatches[0].column == ColumnKey(kind="plan", fiscal_year=2024)
    assert blocking[0].mismatches[0].printed == ResultTotals(180_000, 190_000, -10_000)
    assert blocking[0].mismatches[0].computed == ResultTotals(130_000, 140_000, -10_000)

    # 2. With proven amends on the overall result plan: release succeeds and records the amends.
    amends = (
        Amend(
            plan_year=2024,
            statement="result",
            level="Gesamthaushalt",
            key=None,
            page=10,
            row=5,
            column=6,
            printed=80_000,
            corrected=30_000,
            note="Veralteter Druckstand in Zeile 5 (S. 10).",
        ),
        Amend(
            plan_year=2024,
            statement="result",
            level="Gesamthaushalt",
            key=None,
            page=10,
            row=10,
            column=6,
            printed=180_000,
            corrected=130_000,
            note="Folgekorrektur aus Zeile 5 (S. 10).",
        ),
        Amend(
            plan_year=2024,
            statement="result",
            level="Gesamthaushalt",
            key=None,
            page=10,
            row=13,
            column=6,
            printed=80_000,
            corrected=30_000,
            note="Veralteter Druckstand in Zeile 13 (S. 10).",
        ),
        Amend(
            plan_year=2024,
            statement="result",
            level="Gesamthaushalt",
            key=None,
            page=10,
            row=17,
            column=6,
            printed=190_000,
            corrected=140_000,
            note="Folgekorrektur aus Zeile 13 (S. 10).",
        ),
    )
    [accepted] = _evaluate_plans(
        mapped_load_cursor({1: mapped}),
        [plan],
        instance,
        hold_backs=(),
        amends=amends,
    )
    assert accepted.tree.top_level == ("gesamthaushalt",)
    assert accepted.summary.released is True
    assert accepted.summary.rejection_reason is None
    assert accepted.summary.structure_mismatches == ()
    assert accepted.summary.plan_year_totals == ResultTotals(130_000, 140_000, -10_000)
    assert [
        (c.unit_slug, c.row, c.printed, c.corrected) for c in accepted.summary.amended_cells
    ] == [
        ("gesamthaushalt", 5, 80_000, 30_000),
        ("gesamthaushalt", 10, 180_000, 130_000),
        ("gesamthaushalt", 13, 80_000, 30_000),
        ("gesamthaushalt", 17, 190_000, 140_000),
    ]


def test_release_names_stale_load_when_overall_amend_has_no_loaded_overall_table(
    tmp_path: Path,
    sheet: Any,
    mapped_load_cursor: Any,
) -> None:
    """An overall-table amend against a load predating overall reading names the stale load."""
    from budget_pdf.plans import read_tables
    from haushalt.instance import Amend, AreaConfig, CorrectionsError, InstanceConfig
    from haushalt.load import map_reading
    from haushalt.release import _evaluate_plans, _LoadedPlan

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )

    # Simulate a stale load from an older budget_pdf reader: only partial plans were stored.
    pages = [
        sheet("result", 2024, units=(("Budgetgruppe", "1001", "1.1.1", "Verwaltung"),))
        .rows(_partial_result_rows_with_totals(row1=100_000, row5=0, row11=110_000, row13=0))
        .page(20),
    ]
    mapped = map_reading(read_tables(pages, profile=SCHLESWIG_HOLSTEIN), profile=SCHLESWIG_HOLSTEIN)
    plan = _LoadedPlan(
        load_id=1,
        document_id=1,
        area_id=1,
        plan_year=2024,
        kind="budget_plan",
        title="Haushaltsplan 2024",
        official_url="https://example.invalid/plan.pdf",
        sha256="c" * 64,
        pages=40,
        fetched_at=datetime(2026, 12, 19, tzinfo=UTC),
    )
    overall_amend = Amend(
        plan_year=2024,
        statement="result",
        level="Gesamthaushalt",
        key=None,
        page=10,
        row=5,
        column=6,
        printed=80_000,
        corrected=30_000,
        note="Veralteter Druckstand in Zeile 5 (S. 10).",
    )

    with pytest.raises(CorrectionsError) as exc_info:
        _evaluate_plans(
            mapped_load_cursor({1: mapped}),
            [plan],
            instance,
            hold_backs=(),
            amends=(overall_amend,),
        )

    message = str(exc_info.value).lower()
    assert "stale load" in message
    assert "reload" in message
    assert "2024" in message


def test_release_blocks_when_overall_result_plan_is_held_back_on_check_failure(
    tmp_path: Path,
    sheet: Any,
    mapped_load_cursor: Any,
) -> None:
    """A held-back overall result plan must never silently disable the overall-vs-leaves check."""
    from budget_pdf.plans import read_tables
    from haushalt.instance import AreaConfig, HoldBack, InstanceConfig
    from haushalt.load import map_reading
    from haushalt.release import _evaluate_plans, _LoadedPlan, blocks_release
    from haushalt.structure import ColumnKey, ResultTotals

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )

    def _build_plan(plan_year_offset: int) -> Any:
        ov_rows = _overall_result_rows_with_plan_offset(
            row1=100_000,
            row5=30_000,
            row11=110_000,
            row13=30_000,
            plan_year_offset=plan_year_offset,
        )
        # Corrupt col 4 (prior-year actuals, index 0) row 10 by -7 so Muster 1 sum check fails.
        ov_rows[10][0] -= 7
        ov_page = sheet("result", 2024, units=()).rows(ov_rows).page(10)
        ov_page.lines[0].words[0].text = "Ergebnisplan"
        pages = [
            ov_page,
            sheet("result", 2024, units=(("Budgetgruppe", "1001", "1.1.1", "Verwaltung"),))
            .rows(_partial_result_rows_with_totals(row1=100_000, row5=0, row11=110_000, row13=0))
            .page(20),
            sheet("result", 2024, units=(("Budgetgruppe", "4001", "1.1.1", "Gebaeude"),))
            .rows(_partial_result_rows_with_totals(row1=0, row5=30_000, row11=0, row13=30_000))
            .page(30),
        ]
        return map_reading(
            read_tables(pages, profile=SCHLESWIG_HOLSTEIN), profile=SCHLESWIG_HOLSTEIN
        )

    plan = _LoadedPlan(
        load_id=1,
        document_id=1,
        area_id=1,
        plan_year=2024,
        kind="budget_plan",
        title="Haushaltsplan 2024",
        official_url="https://example.invalid/plan.pdf",
        sha256="d" * 64,
        pages=40,
        fetched_at=datetime(2026, 12, 19, tzinfo=UTC),
    )

    # 1. Failed overall check + 50,000 EUR plan-year offset: must still catch the mismatch and block.
    [rejected_mismatch] = _evaluate_plans(
        mapped_load_cursor({1: _build_plan(plan_year_offset=50_000)}),
        [plan],
        instance,
        hold_backs=(),
    )
    assert rejected_mismatch.summary.released is False
    assert rejected_mismatch.summary.rejection_reason == "structure check failed"
    blocking = blocks_release(rejected_mismatch.summary.structure_mismatches, 2024)
    assert [m.unit.slug for m in blocking] == ["gesamthaushalt"]
    plan_mismatch = next(
        m for m in blocking[0].mismatches if m.column == ColumnKey(kind="plan", fiscal_year=2024)
    )
    assert plan_mismatch.printed == ResultTotals(180_000, 190_000, -10_000)
    assert plan_mismatch.computed == ResultTotals(130_000, 140_000, -10_000)
    assert any(h.unit_slug == "gesamthaushalt" for h in rejected_mismatch.summary.held_back_tables)

    # 2. Failed overall check even with 0 plan-year offset: still blocks unless explicitly held back.
    mapped_zero_offset = _build_plan(plan_year_offset=0)
    [rejected_held_back] = _evaluate_plans(
        mapped_load_cursor({1: mapped_zero_offset}),
        [plan],
        instance,
        hold_backs=(),
    )
    assert rejected_held_back.summary.released is False
    assert rejected_held_back.summary.rejection_reason == "overall result plan held back"

    # 3. With a reviewed [[hold_back]] on the overall result table, release is allowed and recorded.
    [accepted_reviewed] = _evaluate_plans(
        mapped_load_cursor({1: mapped_zero_offset}),
        [plan],
        instance,
        hold_backs=(
            HoldBack(
                plan_year=2024,
                statement="result",
                level="Gesamthaushalt",
                key=None,
                reason="Reviewed: prior-year column misprint prevents releasing overall page",
            ),
        ),
    )
    assert accepted_reviewed.summary.released is True
    assert any(h.unit_slug == "gesamthaushalt" for h in accepted_reviewed.summary.held_back_tables)


def test_release_rejects_stale_parser_version_load_without_overall_table(
    tmp_path: Path,
    sheet: Any,
    mapped_load_cursor: Any,
) -> None:
    """A pre-0.2.0 load without an overall result plan is rejected even when no overall amends exist."""
    from budget_pdf.plans import read_tables
    from haushalt.instance import AreaConfig, InstanceConfig
    from haushalt.load import map_reading
    from haushalt.release import _evaluate_plans, _fetch_current_plans

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )

    partial_only_pages = [
        sheet("result", 2023, units=(("Budgetgruppe", "1001", "1.1.1", "Verwaltung"),))
        .rows(_partial_result_rows_with_totals(row1=100_000, row5=0, row11=110_000, row13=0))
        .page(20),
    ]
    mapped_partial_only = map_reading(
        read_tables(partial_only_pages, profile=SCHLESWIG_HOLSTEIN), profile=SCHLESWIG_HOLSTEIN
    )

    ov_page = (
        sheet("result", 2022, units=())
        .rows(
            _overall_result_rows_with_plan_offset(
                row1=100_000,
                row5=0,
                row11=110_000,
                row13=0,
                plan_year_offset=0,
            )
        )
        .page(10)
    )
    ov_page.lines[0].words[0].text = "Ergebnisplan"
    mapped_with_overall = map_reading(
        read_tables(
            [
                ov_page,
                sheet("result", 2022, units=(("Budgetgruppe", "1001", "1.1.1", "Verwaltung"),))
                .rows(
                    _partial_result_rows_with_totals(row1=100_000, row5=0, row11=110_000, row13=0)
                )
                .page(20),
            ],
            profile=SCHLESWIG_HOLSTEIN,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    class _CurrentLoadCursor:
        def __init__(self, rows: list[tuple[Any, ...]]) -> None:
            self._rows = rows

        def execute(self, _query: str, _params: tuple[Any, ...] = ()) -> _CurrentLoadCursor:
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

    now = datetime(2026, 12, 19, tzinfo=UTC)
    plans = _fetch_current_plans(
        _CurrentLoadCursor(
            [
                # 1. Stale 2023 load (parser_version 0.1.0), partial tables only -> must reject.
                (
                    1,
                    1,
                    1,
                    2023,
                    "budget_plan",
                    "Haushaltsplan 2023",
                    "https://example.invalid/2023.pdf",
                    "a" * 64,
                    40,
                    now,
                    "0.1.0",
                ),
                # 2. Current 2023 load (parser_version 0.2.0), partial tables only -> allowed.
                (
                    2,
                    2,
                    1,
                    2023,
                    "budget_plan",
                    "Haushaltsplan 2023",
                    "https://example.invalid/2023b.pdf",
                    "b" * 64,
                    40,
                    now,
                    "0.2.0",
                ),
                # 3. Older 2022 load (parser_version 0.1.0) that already carries Gesamthaushalt -> allowed.
                (
                    3,
                    3,
                    1,
                    2022,
                    "budget_plan",
                    "Haushaltsplan 2022",
                    "https://example.invalid/2022.pdf",
                    "c" * 64,
                    40,
                    now,
                    "0.1.0",
                ),
            ]
        ),  # type: ignore[arg-type]
        instance.area.ars,
    )

    stale_plan, current_plan, old_with_overall_plan = plans
    [ev_stale] = _evaluate_plans(
        mapped_load_cursor({1: mapped_partial_only}),
        [stale_plan],
        instance,
        hold_backs=(),
    )
    assert ev_stale.summary.released is False
    assert ev_stale.summary.rejection_reason is not None
    reason_lower = ev_stale.summary.rejection_reason.lower()
    assert "stale load" in reason_lower
    assert "reload" in reason_lower
    assert "0.1.0" in ev_stale.summary.rejection_reason

    [ev_current] = _evaluate_plans(
        mapped_load_cursor({2: mapped_partial_only}),
        [current_plan],
        instance,
        hold_backs=(),
    )
    assert ev_current.summary.released is True

    [ev_old_with_overall] = _evaluate_plans(
        mapped_load_cursor({3: mapped_with_overall}),
        [old_with_overall_plan],
        instance,
        hold_backs=(),
    )
    assert ev_old_with_overall.summary.released is True


def test_release_manifest_dicts_carry_optional_note_en_and_validate_schema(
    tmp_path: Path,
) -> None:
    """All four manifest record types emit note_en when set, omit when None, and match schema."""
    import jsonschema

    from haushalt.release import (
        AmendedCell,
        AssignedCode,
        HeldBackTable,
        RefiledTable,
        _populate_release_dir,
    )

    hb_en = HeldBackTable(
        plan_year=2025,
        unit_slug="budgetgruppe-3103",
        level="Budgetgruppe",
        key="3103",
        unit_name="Brandschutz",
        statement="result",
        part=1,
        reason="whole budget printed",
        note_en="Prints whole budget totals under this unit.",
    )
    hb_plain = HeldBackTable(
        plan_year=2025,
        unit_slug="budgetgruppe-3104",
        level="Budgetgruppe",
        key="3104",
        unit_name="Katastrophenschutz",
        statement="financial",
        part=1,
        reason="check incomplete",
    )
    ref_en = RefiledTable(
        plan_year=2022,
        page=105,
        statement="result",
        from_unit_slug="1-11-produktgruppe-111",
        from_level="Produktgruppe",
        from_key="111",
        from_unit_name="Steuerung",
        to_unit_slug="1-12-produktgruppe-122",
        to_level="Produktgruppe",
        to_key="122",
        to_unit_name="Ordnung",
        reason="wrong heading",
        note="Falsche Überschrift.",
        note_en="Wrong heading on page 105.",
    )
    am_en = AmendedCell(
        plan_year=2020,
        document_sha256="a" * 64,
        page=235,
        unit_slug="produktgruppe-546",
        unit_level="Produktgruppe",
        unit_key="546",
        unit_name="Parkeinrichtungen",
        statement="result",
        part=1,
        row=24,
        item=None,
        label="Interne Erträge",
        column=6,
        column_kind="plan",
        fiscal_year=2020,
        printed=-300,
        corrected=0,
        note="Falsch gedruckt.",
        note_en="Erroneously printed -€300.",
    )
    asgn_en = AssignedCode(
        plan_year=2026,
        unit_slug="produktbudget-810101",
        unit_level="Produktbudget",
        unit_key="810101",
        unit_name="Brandschutz",
        code="1.2.6.00",
        reason="Vorbericht p. 26",
        note_en="Assigned code 1.2.6.00 based on Vorbericht p. 26.",
    )

    assert hb_en.to_manifest_dict()["note_en"] == "Prints whole budget totals under this unit."
    assert "note_en" not in hb_plain.to_manifest_dict()
    assert ref_en.to_manifest_dict()["note_en"] == "Wrong heading on page 105."
    assert am_en.to_manifest_dict()["note_en"] == "Erroneously printed -€300."
    assert (
        asgn_en.to_manifest_dict()["note_en"] == "Assigned code 1.2.6.00 based on Vorbericht p. 26."
    )

    out = tmp_path / "rel"
    out.mkdir()
    _populate_release_dir(
        out,
        label="2026-12-19.1",
        released_at=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        licence="CC-BY-4.0",
        ars="999990000000",
        area_name="Musterstadt",
        note=None,
        amounts_rows=[],
        units_rows=[],
        documents_rows=[],
        held_back=[hb_en, hb_plain],
        refiled=[ref_en],
        amended=[am_en],
        assigned=[asgn_en],
    )
    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    schema = json.loads(
        (
            Path(__file__).resolve().parents[4]
            / "spec"
            / "release"
            / "haushalt"
            / "manifest.schema.json"
        ).read_text("utf-8")
    )
    jsonschema.validate(manifest, schema)
    assert manifest["held_back"][0]["note_en"] == hb_en.note_en
    assert "note_en" not in manifest["held_back"][1]
    assert manifest["refiled"][0]["note_en"] == ref_en.note_en
    assert manifest["amended"][0]["note_en"] == am_en.note_en
    assert manifest["assigned"][0]["note_en"] == asgn_en.note_en


def test_release_rejects_missing_note_en_when_instance_declares_english(
    tmp_path: Path,
) -> None:
    """release() rejects corrections missing note_en before touching the DB when portal has 'en'."""
    from types import SimpleNamespace

    import psycopg

    from haushalt.instance import (
        AreaConfig,
        CorrectionsError,
        HoldBack,
        InstanceConfig,
        PortalConfig,
    )
    from haushalt.release import release

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        portal=PortalConfig(languages=("de", "en")),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )

    class _IdleConn:
        info = SimpleNamespace(transaction_status=psycopg.pq.TransactionStatus.IDLE)

    with pytest.raises(CorrectionsError, match=r"hold_back\[0\]\.note_en"):
        release(
            _IdleConn(),  # type: ignore[arg-type]
            instance,
            released_by="Tester",
            corrections=(
                HoldBack(
                    plan_year=2025,
                    level="Budgetgruppe",
                    key="3103",
                    reason="whole budget",
                ),
            ),
        )


def test_evaluate_and_insert_published_plan_carries_note_en_for_all_four_kinds(
    tmp_path: Path,
    sheet: Any,
    mapped_load_cursor: Any,
) -> None:
    """_evaluate_plans -> _insert_published_plan -> manifest carries note_en for all 4 kinds."""
    import jsonschema

    from budget_pdf.plans import read_tables
    from haushalt.instance import (
        Amend,
        AreaConfig,
        Assign,
        HoldBack,
        InstanceConfig,
        PortalConfig,
        Refile,
    )
    from haushalt.load import map_reading
    from haushalt.release import (
        _evaluate_plans,
        _insert_published_plan,
        _LoadedPlan,
        _populate_release_dir,
    )

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        portal=PortalConfig(languages=("de", "en")),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )

    # Leaf 1 (1001, with code): 100k income, 110k expenses -> exact.
    # Leaf 2 (1002, with code): its result plan is misprinted under 1001's heading on page 25
    #   (refiled to 1002); its own financial plan on page 26 registers unit 1002 in the load.
    # Leaf 3 (8101, no printed code -> assigned 1.2.6.00): 40k income, 50k expenses, with row 1
    #   printed 1,000 too high (41,000 vs 40,000) so row 10 fails check until amended.
    # Leaf 4 (3103, held back): erroneous whole-budget copy.
    # Overall root (Gesamtbudget): 170k income (100k + 30k + 40k), 195k expenses (110k + 35k + 50k).
    leaf3_rows = _partial_result_rows_with_totals(row1=40_000, row5=0, row11=50_000, row13=0)
    # Misprint row 1 in col 6 (index 2: plan 2025) as 41,000 while row 10 still prints 40,000.
    leaf3_rows[1][2] = 41_000

    pages = [
        sheet("result", 2025, units=(("Gesamtbudget", "0", "Gesamtbudget"),))
        .rows(_partial_result_rows_with_totals(row1=170_000, row5=0, row11=195_000, row13=0))
        .page(10),
        sheet("result", 2025, units=(("Budgetgruppe", "1001", "1.1.1", "Verwaltung"),))
        .rows(_partial_result_rows_with_totals(row1=100_000, row5=0, row11=110_000, row13=0))
        .page(20),
        # Misprinted heading of 1001 on page 25; amounts belong to 1002 Ordnung.
        sheet("result", 2025, units=(("Budgetgruppe", "1001", "1.1.1", "Verwaltung"),))
        .rows(_partial_result_rows_with_totals(row1=30_000, row5=0, row11=35_000, row13=0))
        .page(25),
        sheet("financial", 2025, units=(("Budgetgruppe", "1002", "1.2.2", "Ordnung"),))
        .rows({9: [0] * 6})
        .page(26),
        sheet("result", 2025, units=(("Budgetgruppe", "8101", "Feuerwehr"),))
        .rows(leaf3_rows)
        .page(30),
        sheet("result", 2025, units=(("Budgetgruppe", "3103", "1.2.6", "Brandschutz alt"),))
        .rows(_partial_result_rows_with_totals(row1=170_000, row5=0, row11=195_000, row13=0))
        .page(40),
    ]
    mapped = map_reading(read_tables(pages, profile=SCHLESWIG_HOLSTEIN), profile=SCHLESWIG_HOLSTEIN)
    plan = _LoadedPlan(
        load_id=1,
        document_id=1,
        area_id=1,
        plan_year=2025,
        kind="budget_plan",
        title="Haushaltsplan 2025",
        official_url="https://example.invalid/plan-2025.pdf",
        sha256="d" * 64,
        pages=50,
        fetched_at=datetime(2026, 12, 19, tzinfo=UTC),
    )

    hb = HoldBack(
        plan_year=2025,
        level="Budgetgruppe",
        key="3103",
        reason="whole budget totals printed",
        note_en="Budget plan 2025 prints whole-budget totals under 3103 (p. 40).",
    )
    ref = Refile(
        plan_year=2025,
        page=25,
        statement="result",
        level="Budgetgruppe",
        key="1002",
        reason="page 25 repeats heading 1001",
        note="Auf Seite 25 steht versehentlich 1001; die Zahlen gehören zu 1002.",
        note_en="Page 25 erroneously repeats heading 1001; figures belong to 1002.",
    )
    am = Amend(
        plan_year=2025,
        statement="result",
        level="Budgetgruppe",
        key="8101",
        page=30,
        row=1,
        column=6,
        printed=41_000,
        corrected=40_000,
        note="Zeile 1 druckt 41.000 EUR statt 40.000 EUR (S. 30).",
        note_en="Row 1 prints €41,000 instead of €40,000 (p. 30).",
    )
    asgn = Assign(
        plan_year=2025,
        level="Budgetgruppe",
        key="8101",
        code="1.2.6.00",
        reason="fire brigade product 1.2.6.00",
        note_en="Assigned fire-protection product code 1.2.6.00 to Budgetgruppe 8101.",
    )

    [ev] = _evaluate_plans(
        mapped_load_cursor({1: mapped}),
        [plan],
        instance,
        hold_backs=(hb,),
        refiles=(ref,),
        amends=(am,),
        assigns=(asgn,),
    )
    assert ev.summary.released is True
    assert [h.note_en for h in ev.summary.held_back_tables if h.key == "3103"] == [hb.note_en]
    assert [r.note_en for r in ev.summary.refiled_tables] == [ref.note_en]
    assert [a.note_en for a in ev.summary.amended_cells] == [am.note_en]
    assert [g.note_en for g in ev.summary.assigned_codes] == [asgn.note_en]

    # Verify _insert_published_plan passes note_en to published.haushalt_held_back and correction.
    class _RecordingInsertCursor:
        def __init__(self) -> None:
            self.held_back_rows: list[tuple[Any, ...]] = []
            self.correction_rows: list[tuple[Any, ...]] = []

        def execute(self, _query: str, _params: Any = None) -> None:
            return None

        def executemany(self, query: str, params: Any) -> None:
            if "INSERT INTO published.haushalt_held_back" in query:
                self.held_back_rows.extend(params)
            elif "INSERT INTO published.haushalt_correction" in query:
                self.correction_rows.extend(params)

    rec = _RecordingInsertCursor()
    _insert_published_plan(
        rec,  # type: ignore[arg-type]
        release_id=7,
        ars=instance.area.ars,
        instance=instance,
        evaluated=ev,
    )
    hb_inserted = [r for r in rec.held_back_rows if r[3] == "budgetgruppe-3103"]
    assert len(hb_inserted) == 1
    assert hb_inserted[0][10] == hb.note_en

    corr_by_kind = {r[4]: r for r in rec.correction_rows}
    assert set(corr_by_kind) == {"refile", "amend"}
    assert corr_by_kind["refile"][23] == ref.note
    assert corr_by_kind["refile"][24] == ref.note_en
    assert corr_by_kind["amend"][23] == am.note
    assert corr_by_kind["amend"][24] == am.note_en

    # Verify manifest.json carries all four note_en values from _evaluate_plans output.
    out_dir = tmp_path / "rel"
    out_dir.mkdir()
    _populate_release_dir(
        out_dir,
        label="2026-12-19.1",
        released_at=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        licence="CC-BY-4.0",
        ars=instance.area.ars,
        area_name=instance.area.name,
        note=None,
        amounts_rows=[],
        units_rows=[],
        documents_rows=[],
        held_back=ev.summary.held_back_tables,
        refiled=ev.summary.refiled_tables,
        amended=ev.summary.amended_cells,
        assigned=ev.summary.assigned_codes,
    )
    manifest = json.loads((out_dir / "manifest.json").read_text("utf-8"))
    schema = json.loads(
        (
            Path(__file__).resolve().parents[4]
            / "spec"
            / "release"
            / "haushalt"
            / "manifest.schema.json"
        ).read_text("utf-8")
    )
    jsonschema.validate(manifest, schema)
    hb_manifest = [h for h in manifest["held_back"] if h["unit"]["key"] == "3103"]
    assert [h["note_en"] for h in hb_manifest] == [hb.note_en]
    assert [r["note_en"] for r in manifest["refiled"]] == [ref.note_en]
    assert [a["note_en"] for a in manifest["amended"]] == [am.note_en]
    assert [g["note_en"] for g in manifest["assigned"]] == [asgn.note_en]


def test_evaluate_and_insert_populate_unit_relations_whole_budget_and_printed_code() -> None:
    """``_evaluate_plans`` and ``_insert_published_plan`` persist moves, buildings, whole-budget flags and refile printed_code."""
    from haushalt.instance import (
        AreaConfig,
        BuildingUnit,
        FrameworkConfig,
        InstanceConfig,
        InstanceConfigError,
        MovedUnit,
        Refile,
        UnitsConfig,
    )
    from haushalt.release import _evaluate_plans, _insert_published_plan, _LoadedPlan

    loaded = _LoadedPlan(
        load_id=10,
        document_id=1,
        area_id=1,
        plan_year=2026,
        kind="budget_plan",
        title="Haushaltsplan 2026",
        official_url="https://example.invalid/plan-2026.pdf",
        sha256="a" * 64,
        pages=100,
        fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
    )
    units_rows = [
        (1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
        (2, "produktbudget-430102", "Produktbudget", "430102", "1.1.1.72", "Baubetriebshof", 1),
        (3, "produktbudget-440101", "Produktbudget", "440101", "5.7.3.50", "Baubetriebshof", 1),
        (
            4,
            "produktbudget-120201",
            "Produktbudget",
            "120201",
            "4.2.4.90",
            "Strandbad am Dieksee ab 2026: 440104",
            1,
        ),
        (5, "produktgruppe-111", "Produktgruppe", "111", None, "Steuerung", 1),
    ]
    tables_rows = [
        (101, 1, "result", 1, "exact", None, [1]),
        (102, 2, "result", 1, "exact", None, [2]),
        (103, 3, "result", 1, "exact", None, [3]),
        (104, 4, "result", 1, "exact", None, [4]),
        (
            105,
            5,
            "result",
            1,
            "incomplete",
            "page 5: duplicate result table for Steuerung (already on page 2)",
            [5],
        ),
    ]
    figures_by_table = {
        101: [
            (10, 1, "plan", 2026, 100),
            (18, 1, "plan", 2026, 200),
            (26, 1, "plan", 2026, -100),
        ],
        102: [
            (10, 1, "plan", 2026, 20),
            (18, 1, "plan", 2026, 50),
            (26, 1, "plan", 2026, -30),
        ],
        103: [
            (10, 1, "plan", 2026, 80),
            (18, 1, "plan", 2026, 150),
            (26, 1, "plan", 2026, -70),
        ],
        104: [
            (10, 1, "plan", 2026, 0),
            (18, 1, "plan", 2026, 0),
            (26, 1, "plan", 2026, 0),
        ],
        105: [
            (10, 1, "plan", 2026, 0),
            (18, 1, "plan", 2026, 0),
            (26, 1, "plan", 2026, 0),
        ],
    }

    class _FakeEvalCursor:
        def __init__(self) -> None:
            self._rows: list[Any] = []

        def execute(self, query: str, params: Any = None) -> _FakeEvalCursor:
            q = " ".join(query.split())
            if "FROM haushalt.unit" in q:
                self._rows = list(units_rows)
            elif "FROM haushalt.plan_table" in q:
                self._rows = list(tables_rows)
            elif ("FROM haushalt.amount" in q and "a.plan_table_id" in q) or (
                "FROM haushalt.line" in q and "row_no IN" in q
            ):
                tid = params[0]
                self._rows = list(figures_by_table.get(tid, []))
            else:
                self._rows = []
            return self

        def fetchall(self) -> list[Any]:
            return self._rows

        def fetchone(self) -> Any:
            return self._rows[0] if self._rows else None

    instance = InstanceConfig(
        root=Path("/tmp/inst"),
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        framework=FrameworkConfig(key_levels=("Produktgruppe", "Produkt")),
        units=UnitsConfig(
            moved=(
                MovedUnit(plan_year=2026, slug="produktbudget-120201", year=2026, key="440101"),
            ),
            buildings=(
                BuildingUnit(
                    from_plan_year=2026,
                    building_slug="produktbudget-430102",
                    task_slug="produktbudget-440101",
                ),
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    refile = Refile(
        plan_year=2026,
        page=5,
        statement="result",
        level="Produktbudget",
        key="120201",
        reason="wrong heading",
        note="Falscher Kopf.",
    )

    evaluated = _evaluate_plans(
        _FakeEvalCursor(),  # type: ignore[arg-type]
        [loaded],
        instance,
        hold_backs=(),
        refiles=(refile,),
    )
    assert len(evaluated) == 1
    ev = evaluated[0]
    assert ev.moved_by_slug == {"produktbudget-120201": (2026, "440101")}
    assert ev.building_for_by_slug == {"produktbudget-430102": "produktbudget-440101"}
    assert ev.summary.refiled_tables[0].from_code == "1.1.1"

    class _InsertRecorder:
        def __init__(self) -> None:
            self.unit_sql: str = ""
            self.unit_rows: list[tuple[Any, ...]] = []
            self.correction_sql: str = ""
            self.correction_rows: list[tuple[Any, ...]] = []

        def execute(self, _q: str, _p: Any = None) -> None:
            return None

        def executemany(self, query: str, params: Any) -> None:
            if "INSERT INTO published.haushalt_unit" in query:
                self.unit_sql = query
                self.unit_rows.extend(params)
            elif "INSERT INTO published.haushalt_correction" in query:
                self.correction_sql = query
                self.correction_rows.extend(params)

    rec = _InsertRecorder()
    _insert_published_plan(
        rec,  # type: ignore[arg-type]
        release_id=3,
        ars=instance.area.ars,
        instance=instance,
        evaluated=ev,
    )

    # Map each inserted tuple against the actual SQL column names so swapping any two columns fails.
    def _parse_insert_cols(sql: str) -> list[str]:
        import re as _re

        m = _re.search(r"INSERT INTO\s+[\w.]+\s*\(([^)]+)\)", sql, _re.DOTALL)
        assert m is not None, f"Could not parse INSERT columns from {sql!r}"
        return [c.strip() for c in m.group(1).split(",") if c.strip()]

    unit_cols = _parse_insert_cols(rec.unit_sql)
    units_by_slug = {
        dict(zip(unit_cols, r, strict=True))["slug"]: dict(zip(unit_cols, r, strict=True))
        for r in rec.unit_rows
    }
    assert units_by_slug["gesamtbudget"]["is_whole_budget"] is True
    assert units_by_slug["gesamtbudget"]["moved_to_year"] is None
    assert units_by_slug["produktbudget-120201"]["is_whole_budget"] is False
    assert units_by_slug["produktbudget-120201"]["moved_to_year"] == 2026
    assert units_by_slug["produktbudget-120201"]["moved_to_key"] == "440101"
    assert units_by_slug["produktbudget-430102"]["building_for_slug"] == "produktbudget-440101"
    assert units_by_slug["produktbudget-440101"]["building_for_slug"] is None

    corr_cols = _parse_insert_cols(rec.correction_sql)
    assert len(rec.correction_rows) == 1
    corr_map = dict(zip(corr_cols, rec.correction_rows[0], strict=True))
    assert corr_map["unit_is_whole_budget"] is False
    assert corr_map["printed_code"] == "1.1.1"
    # The release always stores RefiledTable.from_unit_slug (even when the source unit is not
    # published) so series can distinguish an unpublished source from a legacy release while
    # getPlan/listDocuments omit unpublished slugs from printed_unit.slug.
    assert corr_map["printed_unit_slug"] == "produktgruppe-111"

    # When the refile's source unit stays published in the release, printed_unit_slug carries its slug.
    from dataclasses import replace as dc_replace

    ev_with_source_published = dc_replace(
        ev,
        published_unit_slugs=ev.published_unit_slugs | frozenset({"produktgruppe-111"}),
    )
    rec_pub = _InsertRecorder()
    _insert_published_plan(
        rec_pub,  # type: ignore[arg-type]
        release_id=3,
        ars=instance.area.ars,
        instance=instance,
        evaluated=ev_with_source_published,
    )
    corr_map_pub = dict(
        zip(_parse_insert_cols(rec_pub.correction_sql), rec_pub.correction_rows[0], strict=True)
    )
    assert corr_map_pub["printed_unit_slug"] == "produktgruppe-111"

    # Unmatched moved unit slug aborts release naming the entry (Req 4).
    bad_move_instance = InstanceConfig(
        root=Path("/tmp/inst"),
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        units=UnitsConfig(
            moved=(
                MovedUnit(plan_year=2026, slug="produktbudget-missing", year=2026, key="440101"),
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    with pytest.raises(InstanceConfigError, match="produktbudget-missing"):
        _evaluate_plans(_FakeEvalCursor(), [loaded], bad_move_instance, hold_backs=())  # type: ignore[arg-type]

    # Unmatched moved destination key in a loaded plan year aborts release naming the key (M1).
    bad_target_instance = InstanceConfig(
        root=Path("/tmp/inst"),
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        units=UnitsConfig(
            moved=(
                MovedUnit(plan_year=2026, slug="produktbudget-120201", year=2026, key="999999"),
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    with pytest.raises(InstanceConfigError, match="999999"):
        _evaluate_plans(_FakeEvalCursor(), [loaded], bad_target_instance, hold_backs=())  # type: ignore[arg-type]

    # Unmatched building relation aborts release naming the entry (Req 4).
    bad_building_instance = InstanceConfig(
        root=Path("/tmp/inst"),
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        units=UnitsConfig(
            buildings=(
                BuildingUnit(
                    from_plan_year=2026,
                    building_slug="produktbudget-430102",
                    task_slug="produktbudget-ghost",
                ),
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    with pytest.raises(InstanceConfigError, match="produktbudget-ghost"):
        _evaluate_plans(_FakeEvalCursor(), [loaded], bad_building_instance, hold_backs=())  # type: ignore[arg-type]


def test_multi_plan_release_carries_printed_moves_and_building_relations_forward(
    tmp_path: Path,
) -> None:
    """Director Reqs 1-4: 2026+2027 carry moves & buildings without 2027 entries; 2028 drop warns without abort."""
    from haushalt.instance import load_instance
    from haushalt.release import _evaluate_plans, _LoadedPlan

    (tmp_path / "instance.toml").write_text(
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n\n'
        '[framework]\nkey_levels = ["Produktgruppe", "Produkt"]\n'
        'moved_note = "ab {year}: {key}"\n\n'
        "[[units.buildings]]\nfrom_plan_year = 2026\n"
        'building_slug = "produktbudget-430102"\ntask_slug = "produktbudget-440101"\n',
        encoding="utf-8",
    )
    instance = load_instance(tmp_path)

    def _plan_fixture(
        load_id: int, plan_year: int, *, include_building: bool, bad_move_target: bool
    ) -> tuple[
        _LoadedPlan, list[tuple[Any, ...]], list[tuple[Any, ...]], dict[int, list[tuple[Any, ...]]]
    ]:
        loaded = _LoadedPlan(
            load_id=load_id,
            document_id=load_id,
            area_id=1,
            plan_year=plan_year,
            kind="budget_plan",
            title=f"Haushaltsplan {plan_year}",
            official_url=f"https://example.invalid/{plan_year}.pdf",
            sha256=f"{load_id:064d}",
            pages=20,
            fetched_at=datetime(plan_year, 1, 1, tzinfo=UTC),
        )
        base_uid = load_id * 100
        moved_name = (
            f"Alt ab {plan_year}: 999999" if bad_move_target else f"Alt ab {plan_year}: 440101"
        )
        units_rows: list[tuple[Any, ...]] = [
            (base_uid + 1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
            (
                base_uid + 2,
                "produktbudget-120201",
                "Produktbudget",
                "120201",
                "4.2.4",
                moved_name,
                base_uid + 1,
            ),
            (
                base_uid + 4,
                "produktbudget-440101",
                "Produktbudget",
                "440101",
                "5.7.3",
                "Baubetriebshof",
                base_uid + 1,
            ),
        ]
        if include_building:
            units_rows.append(
                (
                    base_uid + 3,
                    "produktbudget-430102",
                    "Produktbudget",
                    "430102",
                    "1.1.1",
                    "Baubetriebshof",
                    base_uid + 1,
                )
            )
        tables_rows: list[tuple[Any, ...]] = []
        figures_by_table: dict[int, list[tuple[Any, ...]]] = {}
        for idx, urow in enumerate(units_rows, start=1):
            tid = load_id * 1000 + idx
            tables_rows.append((tid, urow[0], "result", 1, "exact", None, [idx]))
            if urow[1] == "gesamtbudget":
                inc, exp = (200 if include_building else 100), (200 if include_building else 100)
            elif urow[1] == "produktbudget-120201":
                inc, exp = 0, 0
            else:
                inc, exp = 100, 100
            figures_by_table[tid] = [
                (10, 3, "plan", plan_year, inc),
                (18, 3, "plan", plan_year, exp),
                (26, 3, "plan", plan_year, 0),
            ]
        return loaded, units_rows, tables_rows, figures_by_table

    fixtures = [
        _plan_fixture(1, 2026, include_building=True, bad_move_target=False),
        _plan_fixture(2, 2027, include_building=True, bad_move_target=True),
        _plan_fixture(3, 2028, include_building=False, bad_move_target=False),
    ]
    units_by_load = {f[0].load_id: f[1] for f in fixtures}
    tables_by_load = {f[0].load_id: f[2] for f in fixtures}
    figures_by_table: dict[int, list[tuple[Any, ...]]] = {}
    for f in fixtures:
        figures_by_table.update(f[3])

    class _MultiPlanCursor:
        def __init__(self) -> None:
            self._rows: list[Any] = []

        def execute(self, query: str, params: Any = None) -> _MultiPlanCursor:
            q = " ".join(query.split())
            if "FROM haushalt.unit" in q:
                self._rows = list(units_by_load[params[0]])
            elif "FROM haushalt.plan_table" in q:
                self._rows = list(tables_by_load[params[0]])
            elif ("FROM haushalt.amount" in q and "a.plan_table_id" in q) or (
                "FROM haushalt.line" in q and "row_no IN" in q
            ):
                self._rows = list(figures_by_table.get(params[0], []))
            else:
                self._rows = []
            return self

        def fetchall(self) -> list[Any]:
            return self._rows

        def fetchone(self) -> Any:
            return self._rows[0] if self._rows else None

    evaluated = _evaluate_plans(
        _MultiPlanCursor(),  # type: ignore[arg-type]
        [f[0] for f in fixtures],
        instance,
        hold_backs=(),
    )
    by_year = {ev.loaded.plan_year: ev for ev in evaluated}
    assert all(ev.summary.released for ev in evaluated)

    # 2026 and 2027 both carry printed moves and inherited buildings without any 2027 entries in instance.toml.
    assert by_year[2026].moved_by_slug == {"produktbudget-120201": (2026, "440101")}
    assert by_year[2026].building_for_by_slug == {"produktbudget-430102": "produktbudget-440101"}
    assert getattr(by_year[2026].summary, "warnings", ()) == ()

    assert by_year[2027].moved_by_slug == {"produktbudget-120201": (2027, "999999")}
    assert by_year[2027].building_for_by_slug == {"produktbudget-430102": "produktbudget-440101"}
    warnings_2027 = getattr(by_year[2027].summary, "warnings", ())
    assert any("999999" in w and "Alt ab 2027: 999999" in w for w in warnings_2027)

    # 2028 drops produktbudget-430102: warning naming the entry and plan 2028, no abort.
    assert by_year[2028].moved_by_slug == {"produktbudget-120201": (2028, "440101")}
    assert by_year[2028].building_for_by_slug == {}
    warnings_2028 = getattr(by_year[2028].summary, "warnings", ())
    assert any("produktbudget-430102" in w and "2028" in w for w in warnings_2028)
