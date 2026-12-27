"""Unit tests for ``bevoelkerung.release`` file export, orchestration and CLI."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import polars as pl
import pytest
import yaml
from psycopg.pq import TransactionStatus

from bevoelkerung import __main__ as cli_mod
from bevoelkerung.instance import load_instance
from bevoelkerung.release import (
    DATASET_ID,
    POPULATION_COLUMNS,
    PopulationReleaseResult,
    SourceInfo,
    format_release_summary,
    release,
    render_license_text,
    write_release_files,
)
from malenter import config
from malenter.release import DEFAULT_PROJECT_NAME, DL_DE_BY_2_0_URL, ReleaseError

pytestmark = pytest.mark.unit

SPEC_TABLES_DIR = Path(__file__).resolve().parents[4] / "spec" / "tables"

SAMPLE_SOURCE = SourceInfo(
    id="musterland_population",
    title="Bevölkerung der Gemeinden im Musterland",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)

SAMPLE_HISTORY_SOURCE = SourceInfo(
    id="musterland_population_timeline",
    title="Bevölkerungsstand nach Altersgruppen in Musterstadt am 31.12.",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)

SAMPLE_ROWS: list[tuple[Any, ...]] = [
    (
        "990550028028",
        "Musterstadt",
        date(2021, 12, 31),
        1000,
        490,
        510,
        "Zensus 2011",
        "https://stats.example.invalid/pop_2021.xlsx",
        "a" * 64,
        "musterland_population",
    ),
    (
        "990550028028",
        "Musterstadt",
        date(2022, 12, 31),
        1020,
        None,
        None,
        None,
        "https://stats.example.invalid/pop_2022.xlsx",
        "b" * 64,
        "musterland_population",
    ),
    (
        "990550028028",
        "Musterstadt",
        date(2025, 12, 31),
        1050,
        500,
        550,
        "Zensus 2022",
        "https://stats.example.invalid/pop_2025.xlsx",
        "c" * 64,
        "musterland_population",
    ),
]


def test_population_columns_match_published_table_spec() -> None:
    raw = yaml.safe_load(
        (SPEC_TABLES_DIR / "published.bevoelkerung_population.yaml").read_text(encoding="utf-8")
    )
    spec_cols = tuple(c["name"] for c in raw["columns"] if c["name"] != "release_id")
    assert spec_cols == POPULATION_COLUMNS


def test_write_release_files_writes_csv_parquet_datapackage_license_and_manifest(
    tmp_path: Path,
) -> None:
    released_at = datetime(2026, 12, 17, 14, 30, 0, tzinfo=UTC)
    release_dir = write_release_files(
        tmp_path,
        label="2026-12-17.1",
        released_at=released_at,
        licence="DL-DE-BY-2.0",
        ars="990550028028",
        area_name="Musterstadt",
        source=SAMPLE_SOURCE,
        note="Initial population release",
        population_rows=SAMPLE_ROWS,
        project_name="Musterstadt Open Data",
    )

    assert release_dir == tmp_path / "bevoelkerung" / "2026-12-17.1"
    expected_files = {
        "population.csv",
        "population.parquet",
        "datapackage.json",
        "LICENSE.txt",
        "manifest.json",
    }
    assert {p.name for p in release_dir.iterdir()} == expected_files

    # CSV: UTF-8, LF-only, ISO dates, empty fields for nulls.
    csv_raw = (release_dir / "population.csv").read_bytes()
    assert b"\r\n" not in csv_raw
    assert csv_raw.endswith(b"\n")
    with (release_dir / "population.csv").open("r", encoding="utf-8", newline="") as fh:
        parsed_csv = list(csv.reader(fh))
    assert tuple(parsed_csv[0]) == POPULATION_COLUMNS
    assert parsed_csv[1] == [
        "990550028028",
        "Musterstadt",
        "2021-12-31",
        "1000",
        "490",
        "510",
        "Zensus 2011",
        "https://stats.example.invalid/pop_2021.xlsx",
        "a" * 64,
        "musterland_population",
    ]
    assert parsed_csv[2] == [
        "990550028028",
        "Musterstadt",
        "2022-12-31",
        "1020",
        "",
        "",
        "",
        "https://stats.example.invalid/pop_2022.xlsx",
        "b" * 64,
        "musterland_population",
    ]

    # Parquet: zstd compressed, declared types, deterministic bytes, matches CSV cell by cell.
    pq_bytes = (release_dir / "population.parquet").read_bytes()
    assert pq_bytes[:4] == b"PAR1"
    assert pq_bytes[-4:] == b"PAR1"
    assert b"\x28\xb5\x2f\xfd" in pq_bytes

    df = pl.read_parquet(release_dir / "population.parquet")
    assert tuple(df.columns) == POPULATION_COLUMNS
    assert dict(df.schema) == {
        "ars": pl.String,
        "area_name": pl.String,
        "reference_date": pl.Date,
        "residents": pl.Int32,
        "male": pl.Int32,
        "female": pl.Int32,
        "basis": pl.String,
        "official_url": pl.String,
        "sha256": pl.String,
        "source_id": pl.String,
    }
    assert df.height == 3
    assert df["reference_date"].to_list() == [
        date(2021, 12, 31),
        date(2022, 12, 31),
        date(2025, 12, 31),
    ]
    assert df["male"].to_list() == [490, None, 500]

    # Determinism across two runs.
    release_dir_2 = write_release_files(
        tmp_path / "second_run",
        label="2026-12-17.1",
        released_at=released_at,
        licence="DL-DE-BY-2.0",
        ars="990550028028",
        area_name="Musterstadt",
        source=SAMPLE_SOURCE,
        note="Initial population release",
        population_rows=SAMPLE_ROWS,
        project_name="Musterstadt Open Data",
    )
    for name in expected_files:
        assert (release_dir / name).read_bytes() == (release_dir_2 / name).read_bytes()

    # LICENSE.txt names publisher, source title, licence and project in line 1 of the credit block.
    lic = (release_dir / "LICENSE.txt").read_text(encoding="utf-8")
    expected_credit_line = (
        f"1. Source of the figures: {SAMPLE_SOURCE.publisher}, {SAMPLE_SOURCE.title} "
        f"({SAMPLE_SOURCE.address}, {SAMPLE_SOURCE.licence})."
    )
    assert expected_credit_line in lic.splitlines()
    assert "DL-DE-BY-2.0" in lic
    assert DL_DE_BY_2_0_URL in lic
    assert SAMPLE_SOURCE.publisher in lic
    assert SAMPLE_SOURCE.title in lic
    assert "Musterstadt Open Data" in lic

    # datapackage.json describes population.csv with spec/tables/ descriptions and units.
    dp = json.loads((release_dir / "datapackage.json").read_text(encoding="utf-8"))
    assert dp["profile"] == "tabular-data-package"
    assert dp["name"] == DATASET_ID
    assert dp["version"] == "2026-12-17.1"
    assert dp["licenses"] == [
        {
            "name": "DL-DE-BY-2.0",
            "title": "Datenlizenz Deutschland – Namensnennung – Version 2.0 (dl-de/by-2-0)",
            "path": DL_DE_BY_2_0_URL,
        }
    ]
    assert len(dp["resources"]) == 1
    res = dp["resources"][0]
    assert res["name"] == "population"
    assert res["path"] == "population.csv"
    assert res["bytes"] == len(csv_raw)
    assert res["hash"] == f"sha256:{hashlib.sha256(csv_raw).hexdigest()}"
    assert [f["name"] for f in res["schema"]["fields"]] == list(POPULATION_COLUMNS)
    fields_by_name = {f["name"]: f for f in res["schema"]["fields"]}
    assert fields_by_name["reference_date"]["type"] == "date"
    assert fields_by_name["residents"]["unit"] == "person"
    assert fields_by_name["ars"]["constraints"] == {
        "required": True,
        "minLength": 12,
        "maxLength": 12,
    }
    jsonschema.Draft202012Validator(
        {"type": "object", "required": ["profile", "name", "version", "licenses", "resources"]}
    ).validate(dp)

    # manifest.json holds metadata, source info and exact byte sizes + SHA-256 of every file.
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataset"] == "bevoelkerung"
    assert manifest["release"] == "2026-12-17.1"
    assert manifest["licence"] == "DL-DE-BY-2.0"
    assert manifest["area"] == {"ars": "990550028028", "name": "Musterstadt"}
    assert manifest["note"] == "Initial population release"
    assert manifest["source"] == SAMPLE_SOURCE.to_dict()
    assert manifest["sources"] == [SAMPLE_SOURCE.to_entry_dict()]
    assert [entry["path"] for entry in manifest["files"]] == [
        "LICENSE.txt",
        "datapackage.json",
        "population.csv",
        "population.parquet",
    ]
    for entry in manifest["files"]:
        raw = (release_dir / entry["path"]).read_bytes()
        assert entry["bytes"] == len(raw)
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()

    # Refuses to overwrite an existing release folder.
    with pytest.raises(ReleaseError, match="already exists"):
        write_release_files(
            tmp_path,
            label="2026-12-17.1",
            released_at=released_at,
            licence="DL-DE-BY-2.0",
            ars="990550028028",
            area_name="Musterstadt",
            source=SAMPLE_SOURCE,
            note=None,
            population_rows=SAMPLE_ROWS,
        )


def test_render_license_text_defaults_to_neutral_project_name() -> None:
    text = render_license_text(
        label="2026-12-17.1",
        licence="DL-DE-BY-2.0",
        area_name="Musterstadt",
        ars="990550028028",
        source=SAMPLE_SOURCE,
    )
    assert DEFAULT_PROJECT_NAME in text
    assert SAMPLE_SOURCE.publisher in text
    assert "malente" not in text.lower()


def test_release_orchestration_sets_role_fails_on_empty_and_writes_on_happy_path(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    instance = load_instance(musterstadt_dir)
    cet = timezone(timedelta(hours=1))
    released_cet = datetime(2026, 12, 18, 0, 30, tzinfo=cet)

    class _FakeCur:
        def __init__(self, *, has_dataset: bool, loaded_rows: list[tuple[Any, ...]]) -> None:
            self.has_dataset = has_dataset
            self.loaded_rows = loaded_rows
            self.statements: list[str] = []
            self.inserted_rows: list[tuple[Any, ...]] = []
            self.inserted_sources: list[tuple[Any, ...]] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            self.statements.append(q)
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("DL-DE-BY-2.0",) if self.has_dataset else None
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM bevoelkerung.population" in q:
                if "WHERE a.ars = %s" in q and params:
                    target_ars = params[0]
                    self._all = [row for row in self.loaded_rows if row[0] == target_ars]
                else:
                    self._all = list(self.loaded_rows)
            elif "FROM core.release" in q:
                self._all = [("2026-12-18.1",)]
            elif q.startswith("INSERT INTO core.release"):
                self._one = (2,)
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [
                    (
                        f"{row[1]}  ",
                        row[2],
                        row[3],
                        row[4],
                        row[5],
                        row[6],
                        row[7],
                        row[8],
                        f"{row[9]} ",
                        row[10],
                    )
                    for row in self.inserted_rows
                ]
            return self

        def executemany(self, query: str, params: Any) -> None:
            q = " ".join(query.split())
            if "INSERT INTO published.bevoelkerung_population" in q:
                self.inserted_rows = [tuple(row) for row in params]
            elif "INSERT INTO published.source" in q:
                self.inserted_sources = [tuple(row) for row in params]

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self, *, has_dataset: bool, loaded_rows: list[tuple[Any, ...]]) -> None:
            self.cur = _FakeCur(has_dataset=has_dataset, loaded_rows=loaded_rows)

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCur:
            return self.cur

    # Rejects open transaction.
    in_trans: Any = SimpleNamespace(
        info=SimpleNamespace(transaction_status=TransactionStatus.INTRANS)
    )
    with pytest.raises(ReleaseError, match="INTRANS"):
        release(in_trans, instance, released_by="tester")

    # Missing core.dataset entry fails clearly.
    missing_ds: Any = _FakeConn(has_dataset=False, loaded_rows=[])
    with pytest.raises(ReleaseError, match=r"core\.dataset"):
        release(missing_ds, instance, released_by="tester")
    assert missing_ds.cur.statements[0] == "SET LOCAL ROLE malenter_release"

    # Releasing with no loaded rows fails with a clear message and writes nothing.
    empty_conn: Any = _FakeConn(has_dataset=True, loaded_rows=[])
    with pytest.raises(ReleaseError, match=r"No population rows"):
        release(empty_conn, instance, released_by="tester", out_dir=tmp_path)
    assert not (tmp_path / "bevoelkerung").exists()

    # Happy path writes DB rows and release folder with local-date label, filtering out other areas.
    other_area_row = (
        "990550001001",
        "Altdorf",
        date(2025, 12, 31),
        500,
        240,
        260,
        "Zensus 2022",
        "https://stats.example.invalid/pop_2025.xlsx",
        "c" * 64,
        "musterland_population",
        SAMPLE_SOURCE.title,
        SAMPLE_SOURCE.publisher,
        SAMPLE_SOURCE.address,
        SAMPLE_SOURCE.licence,
    )
    loaded_db_rows = [
        other_area_row,
        *(
            (
                r[0],
                r[1],
                r[2],
                r[3],
                r[4],
                r[5],
                r[6],
                r[7],
                r[8],
                "musterland_population",
                SAMPLE_SOURCE.title,
                SAMPLE_SOURCE.publisher,
                SAMPLE_SOURCE.address,
                SAMPLE_SOURCE.licence,
            )
            for r in SAMPLE_ROWS
        ),
    ]
    ok_conn: Any = _FakeConn(has_dataset=True, loaded_rows=loaded_db_rows)
    result = release(
        ok_conn,
        instance,
        out_dir=tmp_path,
        released_by="releaser",
        note="Second release",
        released_at=released_cet,
    )
    assert ok_conn.cur.statements[0] == "SET LOCAL ROLE malenter_release"
    assert isinstance(result, PopulationReleaseResult)
    assert result.release_id == 2
    assert result.label == "2026-12-18.2"
    assert result.released_at == datetime(2026, 12, 17, 23, 30, tzinfo=UTC)
    assert result.rows == 3
    assert result.first_date == date(2021, 12, 31)
    assert result.last_date == date(2025, 12, 31)
    assert result.out_dir == tmp_path / "bevoelkerung" / "2026-12-18.2"
    assert (result.out_dir / "population.parquet").is_file()
    assert ok_conn.cur.inserted_rows == [(2, *r) for r in SAMPLE_ROWS]
    assert ok_conn.cur.inserted_sources == [
        (
            2,
            "musterland_population",
            SAMPLE_SOURCE.title,
            SAMPLE_SOURCE.publisher,
            SAMPLE_SOURCE.address,
            SAMPLE_SOURCE.licence,
        )
    ]
    with (result.out_dir / "population.csv").open("r", encoding="utf-8", newline="") as fh:
        csv_rows = list(csv.reader(fh))
    assert csv_rows[1:] == [
        ["" if v is None else (v.isoformat() if isinstance(v, date) else str(v)) for v in row]
        for row in SAMPLE_ROWS
    ]
    assert "2026-12-18.2" in format_release_summary(result)


def test_release_cli_requires_released_by_and_database_url(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as missing_actor:
        cli_mod.main(["release", "--instance", str(musterstadt_dir), "--out", str(tmp_path)])
    assert missing_actor.value.code == 2
    assert "--released-by" in capsys.readouterr().err

    def fail_db_url() -> str:
        msg = "MALENTER_DATABASE_URL is not set"
        raise config.ConfigError(msg)

    monkeypatch.setattr(config, "database_url", fail_db_url)
    rc = cli_mod.main(
        [
            "release",
            "--instance",
            str(musterstadt_dir),
            "--out",
            str(tmp_path),
            "--released-by",
            "tester",
        ]
    )
    assert rc == 1
    assert "MALENTER_DATABASE_URL" in capsys.readouterr().err


def test_population_release_and_freeze_recipes_preserve_quoted_arguments(tmp_path: Path) -> None:
    """``just population-release`` and ``just population-freeze`` preserve multi-word arguments."""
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

    rel_run = subprocess.run(
        [
            just_bin,
            "population-release",
            "--instance",
            "/tmp/my instance",
            "--out",
            "/tmp/out dir",
            "--released-by",
            "Jane Doe",
            "--note",
            "Initial population release",
        ],
        cwd=repo_root,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert rel_run.returncode == 0, rel_run.stderr
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "run",
        "--locked",
        "python",
        "-m",
        "malenter",
        "dataset",
        "bevoelkerung",
        "release",
        "--instance",
        "/tmp/my instance",
        "--out",
        "/tmp/out dir",
        "--released-by",
        "Jane Doe",
        "--note",
        "Initial population release",
    ]

    freeze_run = subprocess.run(
        [
            just_bin,
            "population-freeze",
            "--release",
            "2026-12-17.1",
            "--out",
            "/tmp/out dir/api",
        ],
        cwd=repo_root,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert freeze_run.returncode == 0, freeze_run.stderr
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "run",
        "--locked",
        "python",
        "-m",
        "malenter",
        "dataset",
        "bevoelkerung",
        "freeze",
        "--release",
        "2026-12-17.1",
        "--out",
        "/tmp/out dir/api",
    ]


def test_release_reads_loaded_population_rows_only_once(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """``release()`` must read ``bevoelkerung.population`` once so concurrent loads cannot slip past checks (L6)."""
    instance = load_instance(musterstadt_dir)
    loaded_db_rows = [
        (
            r[0],
            r[1],
            r[2],
            r[3],
            r[4],
            r[5],
            r[6],
            r[7],
            r[8],
            "musterland_population",
            SAMPLE_SOURCE.title,
            SAMPLE_SOURCE.publisher,
            SAMPLE_SOURCE.address,
            SAMPLE_SOURCE.licence,
        )
        for r in SAMPLE_ROWS
    ]

    class _SingleReadCur:
        def __init__(self) -> None:
            self.population_reads = 0
            self.inserted_rows: list[tuple[Any, ...]] = []
            self.inserted_sources: list[tuple[Any, ...]] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _SingleReadCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _SingleReadCur:
            q = " ".join(query.split())
            if "FROM bevoelkerung.population" in q:
                self.population_reads += 1
                self._all = list(loaded_db_rows)
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("DL-DE-BY-2.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM core.release" in q:
                self._all = []
            elif q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [row[1:] for row in self.inserted_rows]
            return self

        def executemany(self, query: str, params: Any) -> None:
            q = " ".join(query.split())
            if "INSERT INTO published.bevoelkerung_population" in q:
                self.inserted_rows = list(params)
            elif "INSERT INTO published.source" in q:
                self.inserted_sources = [tuple(row) for row in params]

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _SingleReadConn:
        def __init__(self) -> None:
            self.cur = _SingleReadCur()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _SingleReadCur:
            return self.cur

    conn: Any = _SingleReadConn()
    result = release(
        conn,
        instance,
        out_dir=tmp_path,
        released_by="releaser",
        released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
    )
    assert conn.cur.population_reads == 1
    assert conn.cur.inserted_rows == [(1, *r) for r in SAMPLE_ROWS]
    assert conn.cur.inserted_sources == [
        (
            1,
            "musterland_population",
            SAMPLE_SOURCE.title,
            SAMPLE_SOURCE.publisher,
            SAMPLE_SOURCE.address,
            SAMPLE_SOURCE.licence,
        )
    ]
    assert result.rows == len(SAMPLE_ROWS)


def test_write_release_files_orders_rows_by_ars_then_reference_date_ascending(
    tmp_path: Path,
) -> None:
    """``population.csv`` and ``population.parquet`` are always ordered by ``(ars, reference_date)`` ascending (L5)."""
    unsorted_rows = [
        (
            "990550028028",
            "Musterstadt",
            date(2025, 12, 31),
            1050,
            500,
            550,
            "Zensus 2022",
            "https://stats.example.invalid/pop_2025.xlsx",
            "c" * 64,
            "musterland_population",
        ),
        (
            "990550001001",
            "Altdorf",
            date(2022, 12, 31),
            500,
            240,
            260,
            "Zensus 2022",
            "https://stats.example.invalid/pop_2022.xlsx",
            "b" * 64,
            "musterland_population",
        ),
        (
            "990550028028",
            "Musterstadt",
            date(2021, 12, 31),
            1000,
            490,
            510,
            "Zensus 2011",
            "https://stats.example.invalid/pop_2021.xlsx",
            "a" * 64,
            "musterland_population",
        ),
    ]
    release_dir = write_release_files(
        tmp_path,
        label="2026-12-17.1",
        released_at=datetime(2026, 12, 17, 14, 30, tzinfo=UTC),
        licence="DL-DE-BY-2.0",
        ars="990550028028",
        area_name="Musterstadt",
        source=SAMPLE_SOURCE,
        note=None,
        population_rows=unsorted_rows,
    )
    with (release_dir / "population.csv").open("r", encoding="utf-8", newline="") as fh:
        csv_rows = list(csv.reader(fh))[1:]
    assert [(r[0], r[2]) for r in csv_rows] == [
        ("990550001001", "2022-12-31"),
        ("990550028028", "2021-12-31"),
        ("990550028028", "2025-12-31"),
    ]
    df = pl.read_parquet(release_dir / "population.parquet")
    assert list(zip(df["ars"].to_list(), df["reference_date"].to_list(), strict=True)) == [
        ("990550001001", date(2022, 12, 31)),
        ("990550028028", date(2021, 12, 31)),
        ("990550028028", date(2025, 12, 31)),
    ]


def test_release_rejects_non_uri_source_address_before_inserting_release(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """``release`` refuses a source address that violates the OpenAPI ``uri`` format (L1)."""
    instance = load_instance(musterstadt_dir)
    bad_rows = [
        (
            SAMPLE_ROWS[0][0],
            SAMPLE_ROWS[0][1],
            SAMPLE_ROWS[0][2],
            SAMPLE_ROWS[0][3],
            SAMPLE_ROWS[0][4],
            SAMPLE_ROWS[0][5],
            SAMPLE_ROWS[0][6],
            SAMPLE_ROWS[0][7],
            SAMPLE_ROWS[0][8],
            "musterland_population",
            SAMPLE_SOURCE.title,
            SAMPLE_SOURCE.publisher,
            "Statistikamt Musterland (no URI)",
            SAMPLE_SOURCE.licence,
        )
    ]

    class _Cur:
        def __init__(self) -> None:
            self.inserted_core_release = False
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _Cur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _Cur:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("DL-DE-BY-2.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM bevoelkerung.population" in q:
                self._all = list(bad_rows)
            elif "FROM core.release" in q:
                self._all = []
            elif q.startswith("INSERT INTO core.release"):
                self.inserted_core_release = True
                self._one = (1,)
            return self

        def executemany(self, _query: str, _params: Any) -> None:
            return None

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _Conn:
        def __init__(self) -> None:
            self.cur = _Cur()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _Cur:
            return self.cur

    conn: Any = _Conn()
    with pytest.raises(ReleaseError, match=r"URI"):
        release(conn, instance, out_dir=tmp_path, released_by="releaser")
    assert conn.cur.inserted_core_release is False
    assert not (tmp_path / "bevoelkerung").exists()


def test_bevoelkerung_package_names_no_municipality_or_other_application() -> None:
    """No source file under ``packages/bevoelkerung/src/`` names a municipality or other dataset (L3)."""
    src_dir = Path(__file__).resolve().parents[2] / "src" / "bevoelkerung"
    py_files = sorted(src_dir.rglob("*.py"))
    assert py_files
    forbidden = re.compile(r"\b(malente|haushalt)\b", re.IGNORECASE)
    for path in py_files:
        text = path.read_text(encoding="utf-8")
        assert forbidden.search(text) is None, (
            f"{path.relative_to(src_dir)} must not name a municipality or another dataset"
        )


@pytest.mark.parametrize("raw_licence", [None, "", "   "])
def test_release_rejects_source_without_declared_licence(
    tmp_path: Path,
    musterstadt_dir: Path,
    raw_licence: str | None,
) -> None:
    """``release`` must not stamp the dataset's licence onto a source that declared none (L4)."""
    instance = load_instance(musterstadt_dir)
    unlicensed_rows = [
        (
            SAMPLE_ROWS[0][0],
            SAMPLE_ROWS[0][1],
            SAMPLE_ROWS[0][2],
            SAMPLE_ROWS[0][3],
            SAMPLE_ROWS[0][4],
            SAMPLE_ROWS[0][5],
            SAMPLE_ROWS[0][6],
            SAMPLE_ROWS[0][7],
            SAMPLE_ROWS[0][8],
            "unlicensed_source",
            SAMPLE_SOURCE.title,
            SAMPLE_SOURCE.publisher,
            SAMPLE_SOURCE.address,
            raw_licence,
        )
    ]

    class _Cur:
        def __init__(self) -> None:
            self.inserted_core_release = False
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _Cur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _Cur:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM bevoelkerung.population" in q:
                self._all = list(unlicensed_rows)
            elif "FROM core.release" in q:
                self._all = []
            elif q.startswith("INSERT INTO core.release"):
                self.inserted_core_release = True
                self._one = (1,)
            return self

        def executemany(self, _query: str, _params: Any) -> None:
            return None

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _Conn:
        def __init__(self) -> None:
            self.cur = _Cur()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _Cur:
            return self.cur

    conn: Any = _Conn()
    with pytest.raises(ReleaseError, match=r"unlicensed_source"):
        release(conn, instance, out_dir=tmp_path, released_by="releaser")
    assert conn.cur.inserted_core_release is False
    assert not (tmp_path / "bevoelkerung").exists()


def test_release_supports_multiple_sources_and_rejects_non_uri_official_url(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """``release`` writes all sources into ``published.source``/manifest/LICENSE and rejects non-URI ``official_url``."""
    instance = load_instance(musterstadt_dir)

    def _run_with_rows(rows: list[tuple[Any, ...]], out: Path) -> Any:
        class _Cur:
            def __init__(self) -> None:
                self.inserted_core_release = False
                self.inserted_rows: list[tuple[Any, ...]] = []
                self.inserted_sources: list[tuple[Any, ...]] = []
                self._one: Any = None
                self._all: list[Any] = []

            def __enter__(self) -> _Cur:
                return self

            def __exit__(self, *_exc: object) -> None:
                return None

            def execute(self, query: str, _params: Any = None) -> _Cur:
                q = " ".join(query.split())
                if q.startswith("SELECT licence FROM core.dataset"):
                    self._one = ("DL-DE-BY-2.0",)
                elif q.startswith("SELECT name FROM core.area"):
                    self._one = ("Musterstadt",)
                elif "FROM bevoelkerung.population" in q:
                    self._all = list(rows)
                elif "FROM core.release" in q:
                    self._all = []
                elif q.startswith("INSERT INTO core.release"):
                    self.inserted_core_release = True
                    self._one = (1,)
                elif "FROM published.bevoelkerung_population" in q:
                    self._all = [row[1:] for row in self.inserted_rows]
                return self

            def executemany(self, query: str, params: Any) -> None:
                q = " ".join(query.split())
                if "INSERT INTO published.bevoelkerung_population" in q:
                    self.inserted_rows = [tuple(row) for row in params]
                elif "INSERT INTO published.source" in q:
                    self.inserted_sources = [tuple(row) for row in params]

            def fetchone(self) -> Any:
                return self._one

            def fetchall(self) -> list[Any]:
                return self._all

        class _Conn:
            def __init__(self) -> None:
                self.cur = _Cur()

            @contextmanager
            def transaction(self) -> Any:
                yield None

            def cursor(self) -> _Cur:
                return self.cur

        conn: Any = _Conn()
        return conn, out

    multi_source_rows = [
        (
            "990550028028",
            "Musterstadt",
            date(2010, 12, 31),
            980,
            None,
            None,
            "Volkszählung 1987",
            "https://region.example.invalid/detail_timelineexport/999/",
            "d" * 64,
            "musterland_population_timeline",
            SAMPLE_HISTORY_SOURCE.title,
            SAMPLE_HISTORY_SOURCE.publisher,
            SAMPLE_HISTORY_SOURCE.address,
            SAMPLE_HISTORY_SOURCE.licence,
        ),
        (
            "990550028028",
            "Musterstadt",
            date(2025, 12, 31),
            1050,
            500,
            550,
            "Zensus 2022",
            "https://stats.example.invalid/pop_2025.xlsx",
            "c" * 64,
            "musterland_population",
            SAMPLE_SOURCE.title,
            SAMPLE_SOURCE.publisher,
            SAMPLE_SOURCE.address,
            SAMPLE_SOURCE.licence,
        ),
    ]
    conn_multi, out_multi = _run_with_rows(multi_source_rows, tmp_path / "multi")
    rel_multi = release(
        conn_multi,
        instance,
        out_dir=out_multi,
        released_by="releaser",
        released_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
    )
    assert rel_multi.source == SAMPLE_SOURCE
    assert rel_multi.sources == (SAMPLE_SOURCE, SAMPLE_HISTORY_SOURCE)
    assert len(conn_multi.cur.inserted_sources) == 2
    assert rel_multi.out_dir is not None
    manifest = json.loads((rel_multi.out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["source"] == SAMPLE_SOURCE.to_dict()
    assert manifest["sources"] == [
        SAMPLE_SOURCE.to_entry_dict(),
        SAMPLE_HISTORY_SOURCE.to_entry_dict(),
    ]
    lic = (rel_multi.out_dir / "LICENSE.txt").read_text(encoding="utf-8")
    assert SAMPLE_SOURCE.title in lic
    assert SAMPLE_HISTORY_SOURCE.title in lic
    assert "source_id" in lic
    with (rel_multi.out_dir / "population.csv").open("r", encoding="utf-8", newline="") as fh:
        csv_rows = list(csv.reader(fh))
    assert csv_rows[1][-1] == "musterland_population_timeline"
    assert csv_rows[2][-1] == "musterland_population"

    bad_url_row = (
        SAMPLE_ROWS[0][0],
        SAMPLE_ROWS[0][1],
        SAMPLE_ROWS[0][2],
        SAMPLE_ROWS[0][3],
        SAMPLE_ROWS[0][4],
        SAMPLE_ROWS[0][5],
        SAMPLE_ROWS[0][6],
        "not a valid url",
        SAMPLE_ROWS[0][8],
        "musterland_population",
        SAMPLE_SOURCE.title,
        SAMPLE_SOURCE.publisher,
        SAMPLE_SOURCE.address,
        SAMPLE_SOURCE.licence,
    )
    conn_url, out_url = _run_with_rows([bad_url_row], tmp_path / "bad_url")
    with pytest.raises(ReleaseError, match=r"official_url.*URI"):
        release(conn_url, instance, out_dir=out_url, released_by="releaser")
    assert conn_url.cur.inserted_core_release is False
    assert not out_url.exists()


@pytest.mark.parametrize("blank_title", ["", "   "])
def test_release_rejects_blank_source_title(
    tmp_path: Path,
    musterstadt_dir: Path,
    blank_title: str,
) -> None:
    """``release`` refuses a source with an empty or whitespace-only title (Review 4 L3)."""
    instance = load_instance(musterstadt_dir)
    blank_row = (
        *SAMPLE_ROWS[0][:9],
        "blank_title_source",
        blank_title,
        SAMPLE_SOURCE.publisher,
        SAMPLE_SOURCE.address,
        SAMPLE_SOURCE.licence,
    )

    class _Cur:
        def __init__(self) -> None:
            self.inserted_core_release = False
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _Cur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _Cur:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("DL-DE-BY-2.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM bevoelkerung.population" in q:
                self._all = [blank_row]
            elif "FROM core.release" in q:
                self._all = []
            elif q.startswith("INSERT INTO core.release"):
                self.inserted_core_release = True
                self._one = (1,)
            return self

        def executemany(self, _query: str, _params: Any) -> None:
            return None

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _Conn:
        def __init__(self) -> None:
            self.cur = _Cur()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _Cur:
            return self.cur

    conn: Any = _Conn()
    with pytest.raises(ReleaseError, match=r"blank_title_source.*title"):
        release(conn, instance, out_dir=tmp_path, released_by="releaser")
    assert conn.cur.inserted_core_release is False
    assert not (tmp_path / "bevoelkerung").exists()


def test_source_info_has_no_unused_manifest_from_dict_parser() -> None:
    """``SourceInfo.from_dict`` was only for manifest parsing and is removed (L3)."""
    assert not hasattr(SourceInfo, "from_dict")


def test_render_license_text_names_csv_and_parquet_files() -> None:
    """Both single-source and multi-source LICENSE.txt name population.csv and population.parquet."""
    single = render_license_text(
        label="2026-12-17.1",
        licence="DL-DE-BY-2.0",
        area_name="Musterstadt",
        ars="990550028028",
        source=SAMPLE_SOURCE,
    )
    assert "population.csv" in single
    assert "population.parquet" in single

    multi = render_license_text(
        label="2026-12-17.1",
        licence="DL-DE-BY-2.0",
        area_name="Musterstadt",
        ars="990550028028",
        source=SAMPLE_SOURCE,
        sources=(SAMPLE_SOURCE, SAMPLE_HISTORY_SOURCE),
    )
    assert "population.csv" in multi
    assert "population.parquet" in multi


def test_rv2_low5_release_select_uses_dataset_document_source_mapping() -> None:
    """RV2 LOW-5: bevoelkerung release reads core.dataset_document_source before core.document.source_id."""
    import sqlite3

    from bevoelkerung.release import _SELECT_LOADED_SQL

    conn = sqlite3.connect(":memory:")
    conn.execute("ATTACH DATABASE ':memory:' AS core")
    conn.execute("ATTACH DATABASE ':memory:' AS bevoelkerung")
    conn.executescript(
        """
        CREATE TABLE core.area (id INTEGER PRIMARY KEY, ars TEXT NOT NULL, name TEXT NOT NULL);
        CREATE TABLE core.source (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            publisher TEXT NOT NULL,
            address TEXT NOT NULL,
            licence TEXT
        );
        CREATE TABLE core.document (
            id INTEGER PRIMARY KEY,
            source_id TEXT NOT NULL,
            official_url TEXT NOT NULL,
            sha256 TEXT NOT NULL
        );
        CREATE TABLE core.dataset_document_source (
            document_id INTEGER NOT NULL,
            dataset_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            PRIMARY KEY (document_id, dataset_id)
        );
        CREATE TABLE bevoelkerung.population (
            area_id INTEGER NOT NULL,
            reference_date TEXT NOT NULL,
            residents INTEGER NOT NULL,
            male INTEGER,
            female INTEGER,
            basis TEXT,
            document_id INTEGER NOT NULL
        );

        INSERT INTO core.area VALUES (1, '990550028028', 'Musterstadt');
        INSERT INTO core.source VALUES
            ('other_src', 'Other', 'Pub', 'https://other.example', 'CC-BY-4.0'),
            ('pop_src', 'Population', 'Stats', 'https://stats.example', 'DL-DE-BY-2.0'),
            ('fallback_src', 'Fallback', 'Stats', 'https://fallback.example', 'DL-DE-BY-2.0');
        INSERT INTO core.document VALUES
            (10, 'other_src', 'https://stats.example/2024.xlsx', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'),
            (11, 'fallback_src', 'https://stats.example/2025.xlsx', 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb');
        INSERT INTO core.dataset_document_source VALUES
            (10, 'bevoelkerung', 'pop_src'),
            (10, 'other_ds', 'other_src');
        INSERT INTO bevoelkerung.population VALUES
            (1, '2024-12-31', 1000, 490, 510, 'Zensus 2022', 10),
            (1, '2025-12-31', 1010, 495, 515, 'Zensus 2022', 11);
        """
    )
    sql = _SELECT_LOADED_SQL.replace("%s", "?")
    rows = conn.execute(sql, ("990550028028",)).fetchall()
    conn.close()
    by_date = {row[2]: row[9] for row in rows}
    assert by_date == {
        "2024-12-31": "pop_src",
        "2025-12-31": "fallback_src",
    }
