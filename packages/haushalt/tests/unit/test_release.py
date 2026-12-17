"""Unit tests for ``haushalt.release`` file export, summary formatting and CLI."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from haushalt import release as release_mod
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
from malenter import config

pytestmark = pytest.mark.unit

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
        ),
    ]
    units_rows = [
        (2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamthaushalt", None),
        (2026, "produktgruppe-111", "Produktgruppe", "111", "1.1.1", "Verwaltung", "gesamtbudget"),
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
    expected_files = {"amounts.csv", "units.csv", "documents.csv", "LICENSE.txt", "manifest.json"}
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
    ]
    assert parsed_amounts[2][7:11] == ["4012000", "true", "false", ""]
    assert parsed_amounts[2][14] == ""

    with (release_dir / "units.csv").open("r", encoding="utf-8", newline="") as fh:
        parsed_units = list(csv.reader(fh))
    assert tuple(parsed_units[0]) == UNITS_COLUMNS
    assert parsed_units[1] == ["2026", "gesamtbudget", "Gesamtbudget", "", "", "Gesamthaushalt", ""]
    assert parsed_units[2] == [
        "2026",
        "produktgruppe-111",
        "Produktgruppe",
        "111",
        "1.1.1",
        "Verwaltung",
        "gesamtbudget",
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
    assert set(manifest_files) == {"LICENSE.txt", "amounts.csv", "documents.csv", "units.csv"}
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
            elif "FROM core.release" in q:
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
            elif "FROM core.release" in q:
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

    mapped_valid = map_reading(mod._build_valid_plan_reading(2026))
    assert mapped_valid.status_counts == {"exact": 7, "rounding": 1, "failed": 2, "incomplete": 1}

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
    tree = build_plan_tree(plan_units)
    published_slugs = release_mod._published_unit_slugs(tree, released_unit_slugs)
    pub_units = sorted(
        (
            u.slug,
            derive_framework_code(
                level=u.level,
                key=u.key,
                printed_code=u.code,
                key_levels=("Produktgruppe", "Produkt"),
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
        ("produkt-61100", "6.1.1.00", "gesamtbudget"),
        ("produkt-71100", "7.1.1.00", "gesamtbudget"),
        ("produktgruppe-111", "1.1.1", "budgetgruppe-11"),
    ]
    assert check_structure(tree, 2026) == ()

    mapped_broken = map_reading(mod._build_broken_structure_reading(2025))
    assert mapped_broken.status_counts == {"exact": 3, "rounding": 0, "failed": 0, "incomplete": 0}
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
        ]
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
        "haushalt.release",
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
