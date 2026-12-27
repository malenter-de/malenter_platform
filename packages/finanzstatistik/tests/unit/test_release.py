"""Unit tests for ``finanzstatistik.release`` file export and orchestration."""

from __future__ import annotations

import csv
import hashlib
import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import polars as pl
import pytest
import yaml
from psycopg.pq import TransactionStatus

from finanzstatistik.instance import load_instance
from finanzstatistik.release import (
    DATASET_ID,
    INDICATOR_COLUMNS,
    FinanceStatsReleaseResult,
    SourceInfo,
    format_release_summary,
    release,
    render_license_text,
    write_release_files,
)
from malenter.release import DEFAULT_PROJECT_NAME, DL_DE_BY_2_0_URL, ReleaseError

pytestmark = pytest.mark.unit

SPEC_TABLES_DIR = Path(__file__).resolve().parents[4] / "spec" / "tables"

SAMPLE_DEBT_SOURCE = SourceInfo(
    key="musterland_core_budget_debt",
    title="Schulden der kommunalen Kernhaushalte im Musterland (Gemeindetabelle)",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)

SAMPLE_WEGWEISER_SOURCE = SourceInfo(
    key="wegweiser_finances",
    title="Wegweiser Kommune – Finanzen",
    publisher="Bertelsmann Stiftung",
    address="https://www.wegweiser-kommune.de",
    licence="CC0-1.0",
)

SAMPLE_SOURCES: tuple[SourceInfo, ...] = (SAMPLE_DEBT_SOURCE, SAMPLE_WEGWEISER_SOURCE)

SAMPLE_ROWS: list[tuple[Any, ...]] = [
    (
        "999950028028",
        "Musterstadt",
        2023,
        "grundsteuer_b_per_resident",
        Decimal("215.50"),
        "EUR_per_resident",
        SAMPLE_WEGWEISER_SOURCE.key,
        SAMPLE_WEGWEISER_SOURCE.title,
        SAMPLE_WEGWEISER_SOURCE.publisher,
        SAMPLE_WEGWEISER_SOURCE.licence,
        "https://wegweiser.example.invalid/finanzen+musterstadt+2022-2024+tabelle.csv",
        "b" * 64,
    ),
    (
        "999950028028",
        "Musterstadt",
        2024,
        "debt_core_total",
        Decimal("16400000.00"),
        "EUR",
        SAMPLE_DEBT_SOURCE.key,
        SAMPLE_DEBT_SOURCE.title,
        SAMPLE_DEBT_SOURCE.publisher,
        SAMPLE_DEBT_SOURCE.licence,
        "https://stats.example.invalid/debt_2024.xlsx",
        "a" * 64,
    ),
    (
        "999950028028",
        "Musterstadt",
        2024,
        "hebesatz_grundsteuer_b",
        Decimal("444.00"),
        "percent",
        SAMPLE_WEGWEISER_SOURCE.key,
        SAMPLE_WEGWEISER_SOURCE.title,
        SAMPLE_WEGWEISER_SOURCE.publisher,
        SAMPLE_WEGWEISER_SOURCE.licence,
        "https://wegweiser.example.invalid/finanzen+musterstadt+2022-2024+tabelle.csv",
        "b" * 64,
    ),
]


def test_indicator_columns_match_published_table_spec() -> None:
    raw = yaml.safe_load(
        (SPEC_TABLES_DIR / "published.finanzstatistik_indicator.yaml").read_text(encoding="utf-8")
    )
    spec_cols = tuple(c["name"] for c in raw["columns"] if c["name"] != "release_id")
    assert spec_cols == INDICATOR_COLUMNS


def test_write_release_files_writes_csv_parquet_datapackage_license_and_manifest(
    tmp_path: Path,
) -> None:
    released_at = datetime(2026, 12, 18, 14, 30, 0, tzinfo=UTC)
    # Pass sources and rows in reverse order to prove deterministic sorting.
    release_dir = write_release_files(
        tmp_path,
        label="2026-12-18.1",
        released_at=released_at,
        licence="DL-DE-BY-2.0",
        ars="999950028028",
        area_name="Musterstadt",
        sources=(SAMPLE_WEGWEISER_SOURCE, SAMPLE_DEBT_SOURCE),
        note="Initial finance statistics release",
        indicator_rows=list(reversed(SAMPLE_ROWS)),
        project_name="Musterstadt Open Data",
    )

    assert release_dir == tmp_path / "finanzstatistik" / "2026-12-18.1"
    expected_files = {
        "indicators.csv",
        "indicators.parquet",
        "datapackage.json",
        "LICENSE.txt",
        "manifest.json",
    }
    assert {p.name for p in release_dir.iterdir()} == expected_files

    # CSV: UTF-8, LF-only, fixed-point decimals, ordered by (ars, fiscal_year, indicator, source_key).
    csv_raw = (release_dir / "indicators.csv").read_bytes()
    assert b"\r\n" not in csv_raw
    assert csv_raw.endswith(b"\n")
    with (release_dir / "indicators.csv").open("r", encoding="utf-8", newline="") as fh:
        parsed_csv = list(csv.reader(fh))
    assert tuple(parsed_csv[0]) == INDICATOR_COLUMNS
    assert parsed_csv[1:] == [
        [
            "999950028028",
            "Musterstadt",
            "2023",
            "grundsteuer_b_per_resident",
            "215.50",
            "EUR_per_resident",
            SAMPLE_WEGWEISER_SOURCE.key,
            SAMPLE_WEGWEISER_SOURCE.title,
            SAMPLE_WEGWEISER_SOURCE.publisher,
            "CC0-1.0",
            "https://wegweiser.example.invalid/finanzen+musterstadt+2022-2024+tabelle.csv",
            "b" * 64,
            "",
        ],
        [
            "999950028028",
            "Musterstadt",
            "2024",
            "debt_core_total",
            "16400000.00",
            "EUR",
            SAMPLE_DEBT_SOURCE.key,
            SAMPLE_DEBT_SOURCE.title,
            SAMPLE_DEBT_SOURCE.publisher,
            "DL-DE-BY-2.0",
            "https://stats.example.invalid/debt_2024.xlsx",
            "a" * 64,
            "",
        ],
        [
            "999950028028",
            "Musterstadt",
            "2024",
            "hebesatz_grundsteuer_b",
            "444.00",
            "percent",
            SAMPLE_WEGWEISER_SOURCE.key,
            SAMPLE_WEGWEISER_SOURCE.title,
            SAMPLE_WEGWEISER_SOURCE.publisher,
            "CC0-1.0",
            "https://wegweiser.example.invalid/finanzen+musterstadt+2022-2024+tabelle.csv",
            "b" * 64,
            "",
        ],
    ]

    # Parquet: zstd compressed, exact declared types, matches CSV row by row and cell by cell.
    pq_bytes = (release_dir / "indicators.parquet").read_bytes()
    assert pq_bytes[:4] == b"PAR1"
    assert pq_bytes[-4:] == b"PAR1"
    assert b"\x28\xb5\x2f\xfd" in pq_bytes

    df = pl.read_parquet(release_dir / "indicators.parquet")
    assert tuple(df.columns) == INDICATOR_COLUMNS
    assert dict(df.schema) == {
        "ars": pl.String,
        "area_name": pl.String,
        "fiscal_year": pl.Int32,
        "indicator": pl.String,
        "value": pl.Decimal(18, 2),
        "unit": pl.String,
        "source_key": pl.String,
        "source_title": pl.String,
        "publisher": pl.String,
        "licence": pl.String,
        "official_url": pl.String,
        "sha256": pl.String,
        "page": pl.Int32,
    }
    assert df.height == 3
    for pq_row, csv_row in zip(df.iter_rows(), parsed_csv[1:], strict=True):
        formatted = [
            "" if v is None else (format(v, "f") if isinstance(v, Decimal) else str(v))
            for v in pq_row
        ]
        assert formatted == csv_row

    # Deterministic bytes across two runs.
    release_dir_2 = write_release_files(
        tmp_path / "second_run",
        label="2026-12-18.1",
        released_at=released_at,
        licence="DL-DE-BY-2.0",
        ars="999950028028",
        area_name="Musterstadt",
        sources=SAMPLE_SOURCES,
        note="Initial finance statistics release",
        indicator_rows=SAMPLE_ROWS,
        project_name="Musterstadt Open Data",
    )
    for name in expected_files:
        assert (release_dir / name).read_bytes() == (release_dir_2 / name).read_bytes()

    # LICENSE.txt: stricter dataset licence, credits DL-DE-BY-2.0 source, names CC0-1.0 source
    # while noting CC0 requires no credit.
    lic = (release_dir / "LICENSE.txt").read_text(encoding="utf-8")
    assert "Dataset: finanzstatistik (release 2026-12-18.1)" in lic
    assert "SPDX: DL-DE-BY-2.0" in lic
    assert DL_DE_BY_2_0_URL in lic
    assert SAMPLE_DEBT_SOURCE.publisher in lic
    assert SAMPLE_DEBT_SOURCE.title in lic
    assert SAMPLE_WEGWEISER_SOURCE.publisher in lic
    assert SAMPLE_WEGWEISER_SOURCE.title in lic
    assert "CC0-1.0" in lic
    assert "no attribution required" in lic.lower()
    assert "Musterstadt Open Data" in lic

    # datapackage.json describes indicators.csv with spec/tables/ descriptions and constraints.
    dp = json.loads((release_dir / "datapackage.json").read_text(encoding="utf-8"))
    assert dp["profile"] == "tabular-data-package"
    assert dp["name"] == DATASET_ID
    assert dp["version"] == "2026-12-18.1"
    assert dp["licenses"] == [
        {
            "name": "DL-DE-BY-2.0",
            "title": "Datenlizenz Deutschland – Namensnennung – Version 2.0 (dl-de/by-2-0)",
            "path": DL_DE_BY_2_0_URL,
        }
    ]
    assert len(dp["resources"]) == 1
    res = dp["resources"][0]
    assert res["name"] == "indicators"
    assert res["path"] == "indicators.csv"
    assert res["bytes"] == len(csv_raw)
    assert res["hash"] == f"sha256:{hashlib.sha256(csv_raw).hexdigest()}"
    assert res["schema"]["primaryKey"] == ["ars", "fiscal_year", "indicator", "source_key"]
    assert [f["name"] for f in res["schema"]["fields"]] == list(INDICATOR_COLUMNS)
    fields_by_name = {f["name"]: f for f in res["schema"]["fields"]}
    assert fields_by_name["fiscal_year"]["type"] == "integer"
    assert fields_by_name["value"]["type"] == "number"
    assert fields_by_name["ars"]["constraints"] == {
        "required": True,
        "minLength": 12,
        "maxLength": 12,
    }
    assert fields_by_name["sha256"]["constraints"] == {
        "required": True,
        "minLength": 64,
        "maxLength": 64,
    }
    jsonschema.Draft202012Validator(
        {"type": "object", "required": ["profile", "name", "version", "licenses", "resources"]}
    ).validate(dp)

    # manifest.json holds metadata, sorted sources and exact byte sizes + SHA-256 of every file.
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataset"] == "finanzstatistik"
    assert manifest["release"] == "2026-12-18.1"
    assert manifest["licence"] == "DL-DE-BY-2.0"
    assert manifest["area"] == {"ars": "999950028028", "name": "Musterstadt"}
    assert manifest["note"] == "Initial finance statistics release"
    assert manifest["sources"] == [s.to_dict() for s in SAMPLE_SOURCES]
    assert [entry["path"] for entry in manifest["files"]] == [
        "LICENSE.txt",
        "datapackage.json",
        "indicators.csv",
        "indicators.parquet",
    ]
    for entry in manifest["files"]:
        raw = (release_dir / entry["path"]).read_bytes()
        assert entry["bytes"] == len(raw)
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()

    # Refuses to overwrite an existing release folder.
    with pytest.raises(ReleaseError, match="already exists"):
        write_release_files(
            tmp_path,
            label="2026-12-18.1",
            released_at=released_at,
            licence="DL-DE-BY-2.0",
            ars="999950028028",
            area_name="Musterstadt",
            sources=SAMPLE_SOURCES,
            note=None,
            indicator_rows=SAMPLE_ROWS,
        )


def test_render_license_text_defaults_to_neutral_project_name() -> None:
    text = render_license_text(
        label="2026-12-18.1",
        licence="DL-DE-BY-2.0",
        area_name="Musterstadt",
        ars="999950028028",
        sources=SAMPLE_SOURCES,
    )
    assert DEFAULT_PROJECT_NAME in text
    assert SAMPLE_DEBT_SOURCE.publisher in text
    assert SAMPLE_WEGWEISER_SOURCE.publisher in text
    assert "malente" not in text.lower()


def test_release_orchestration_sets_role_fails_on_empty_and_writes_on_happy_path(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    instance = load_instance(musterstadt_dir)
    cet = timezone(timedelta(hours=1))
    released_cet = datetime(2026, 12, 19, 0, 30, tzinfo=cet)

    class _FakeCur:
        def __init__(self, *, has_dataset: bool, loaded_rows: list[tuple[Any, ...]]) -> None:
            self.has_dataset = has_dataset
            self.loaded_rows = loaded_rows
            self.statements: list[str] = []
            self.indicator_reads = 0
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
            elif "FROM finanzstatistik.indicator" in q:
                self.indicator_reads += 1
                if "WHERE a.ars = %s" in q and params:
                    target_ars = params[0]
                    self._all = [row for row in self.loaded_rows if row[0] == target_ars]
                else:
                    self._all = list(self.loaded_rows)
            elif "FROM core.release" in q:
                self._all = [("2026-12-19.1",)]
            elif q.startswith("INSERT INTO core.release"):
                self._one = (2,)
            elif "FROM published.finanzstatistik_indicator" in q:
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
                        row[9],
                        row[10],
                        row[11],
                        f"{row[12]} ",
                        row[13],
                    )
                    for row in self.inserted_rows
                ]
            return self

        def executemany(self, query: str, params: Any) -> None:
            q = " ".join(query.split())
            if "INSERT INTO published.finanzstatistik_indicator" in q:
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
    with pytest.raises(ReleaseError, match=r"No finance-statistics rows"):
        release(empty_conn, instance, released_by="tester", out_dir=tmp_path)
    assert not (tmp_path / "finanzstatistik").exists()

    # Happy path writes DB rows, published.source rows (both sources) and release folder,
    # filtering out other areas and reading finanzstatistik.indicator only once.
    source_addr_by_key = {s.key: s.address for s in SAMPLE_SOURCES}
    other_area_row = (
        "999950001001",
        "Altdorf",
        2024,
        "debt_core_total",
        Decimal("500000.00"),
        "EUR",
        SAMPLE_DEBT_SOURCE.key,
        SAMPLE_DEBT_SOURCE.title,
        SAMPLE_DEBT_SOURCE.publisher,
        SAMPLE_DEBT_SOURCE.licence,
        "https://stats.example.invalid/debt_2024.xlsx",
        "a" * 64,
        SAMPLE_DEBT_SOURCE.address,
    )
    loaded_db_rows = [
        other_area_row,
        *((*r, source_addr_by_key[r[6]]) for r in SAMPLE_ROWS),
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
    assert ok_conn.cur.indicator_reads == 1
    assert isinstance(result, FinanceStatsReleaseResult)
    assert result.release_id == 2
    assert result.label == "2026-12-19.2"
    assert result.released_at == datetime(2026, 12, 18, 23, 30, tzinfo=UTC)
    assert result.rows == 3
    assert result.first_year == 2023
    assert result.last_year == 2024
    assert result.sources == SAMPLE_SOURCES
    assert result.out_dir == tmp_path / "finanzstatistik" / "2026-12-19.2"
    assert (result.out_dir / "indicators.parquet").is_file()
    assert ok_conn.cur.inserted_rows == [(2, *r, None) for r in SAMPLE_ROWS]
    assert ok_conn.cur.inserted_sources == [
        (2, s.key, s.title, s.publisher, s.address, s.licence) for s in SAMPLE_SOURCES
    ]
    assert "2026-12-19.2" in format_release_summary(result)


def test_release_rejects_bad_source_metadata_url_or_unknown_indicator_before_inserting(
    musterstadt_dir: Path,
) -> None:
    """``release`` refuses missing licence, invalid URIs, or unknown indicators before creating a release."""
    instance = load_instance(musterstadt_dir)
    base = (*SAMPLE_ROWS[1], SAMPLE_DEBT_SOURCE.address)
    bad_cases: list[tuple[tuple[Any, ...], str]] = [
        # Missing licence on source
        ((*base[:9], None, *base[10:]), "licence"),
        # Non-URI source address
        ((*base[:12], "not a uri"), "URI"),
        # Non-URI official_url
        ((*base[:10], "not a uri", *base[11:]), "URI"),
        # Unknown indicator code
        ((*base[:3], "totally_unknown_code", *base[4:]), "Unknown finance indicator"),
        # Unit mismatch with catalogue
        ((*base[:5], "percent", *base[6:]), "unit"),
    ]

    for bad_row, pattern in bad_cases:

        class _Cur:
            def __init__(self, row: tuple[Any, ...]) -> None:
                self._row = row
                self.inserted_release = False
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
                elif "FROM finanzstatistik.indicator" in q:
                    self._all = [self._row]
                elif q.startswith("INSERT INTO core.release"):
                    self.inserted_release = True
                    self._one = (1,)
                return self

            def fetchone(self) -> Any:
                return self._one

            def fetchall(self) -> list[Any]:
                return self._all

        class _Conn:
            def __init__(self, row: tuple[Any, ...]) -> None:
                self.cur = _Cur(row)

            @contextmanager
            def transaction(self) -> Any:
                yield None

            def cursor(self) -> _Cur:
                return self.cur

        conn: Any = _Conn(bad_row)
        with pytest.raises(ReleaseError, match=pattern):
            release(conn, instance, released_by="tester")
        assert not conn.cur.inserted_release


def test_finance_stats_release_and_freeze_recipes_preserve_quoted_arguments(
    tmp_path: Path,
) -> None:
    """``just finance-stats-release`` and ``just finance-stats-freeze`` preserve multi-word arguments."""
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
            "finance-stats-release",
            "--instance",
            "/tmp/my instance",
            "--out",
            "/tmp/out dir",
            "--released-by",
            "Jane Doe",
            "--note",
            "Initial finance statistics release",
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
        "finanzstatistik",
        "release",
        "--instance",
        "/tmp/my instance",
        "--out",
        "/tmp/out dir",
        "--released-by",
        "Jane Doe",
        "--note",
        "Initial finance statistics release",
    ]

    freeze_run = subprocess.run(
        [
            just_bin,
            "finance-stats-freeze",
            "--release",
            "2026-12-18.1",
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
        "finanzstatistik",
        "freeze",
        "--release",
        "2026-12-18.1",
        "--out",
        "/tmp/out dir/api",
    ]


def test_release_inserts_breaks_only_within_released_series_span(
    musterstadt_dir: Path,
) -> None:
    """Only breaks whose fiscal year falls inside ``(first_year, last_year]`` are written."""
    (musterstadt_dir / "sources" / "core_budget_debt.toml").write_text(
        (
            f'id = "{SAMPLE_DEBT_SOURCE.key}"\n'
            'format = "debt_table"\n'
            f'title = "{SAMPLE_DEBT_SOURCE.title}"\n'
            f'publisher = "{SAMPLE_DEBT_SOURCE.publisher}"\n'
            f'address = "{SAMPLE_DEBT_SOURCE.address}"\n'
            f'licence = "{SAMPLE_DEBT_SOURCE.licence}"\n'
            'state_code = "99"\n\n'
            "[files]\n"
            '"2022" = "https://stats.example.invalid/debt_2022.xlsx"\n'
            '"2024" = "https://stats.example.invalid/debt_2024.xlsx"\n\n'
            "[[breaks]]\n"
            "fiscal_year = 2013\n"
            'kind = "population_basis"\n'
            'indicators = ["debt_core_total"]\n'
            'text_de = "Alter Bruch vor der Reihe."\n'
            'text_en = "Earlier break before the loaded span."\n\n'
            "[[breaks]]\n"
            "fiscal_year = 2022\n"
            'kind = "definition"\n'
            'indicators = ["debt_core_total"]\n'
            'text_de = "Bruch im ersten Jahr der Reihe."\n'
            'text_en = "Break in the first year of the loaded span."\n\n'
            "[[breaks]]\n"
            "fiscal_year = 2024\n"
            'kind = "definition"\n'
            'indicators = ["debt_core_total"]\n'
            'text_de = "Bruch innerhalb der Reihe."\n'
            'text_en = "Break inside the loaded span."\n'
        ),
        encoding="utf-8",
    )
    instance = load_instance(musterstadt_dir)
    loaded_rows = [
        (
            "999950028028",
            "Musterstadt",
            2022,
            "debt_core_total",
            Decimal("14500000.00"),
            "EUR",
            SAMPLE_DEBT_SOURCE.key,
            SAMPLE_DEBT_SOURCE.title,
            SAMPLE_DEBT_SOURCE.publisher,
            SAMPLE_DEBT_SOURCE.licence,
            "https://stats.example.invalid/debt_2022.xlsx",
            "c" * 64,
            SAMPLE_DEBT_SOURCE.address,
        ),
        (
            "999950028028",
            "Musterstadt",
            2024,
            "debt_core_total",
            Decimal("16400000.00"),
            "EUR",
            SAMPLE_DEBT_SOURCE.key,
            SAMPLE_DEBT_SOURCE.title,
            SAMPLE_DEBT_SOURCE.publisher,
            SAMPLE_DEBT_SOURCE.licence,
            "https://stats.example.invalid/debt_2024.xlsx",
            "a" * 64,
            SAMPLE_DEBT_SOURCE.address,
        ),
    ]

    class _BreakCur:
        def __init__(self) -> None:
            self.inserted_indicators: list[tuple[Any, ...]] = []
            self.inserted_breaks: list[tuple[Any, ...]] = []
            self.inserted_history_checks: list[tuple[Any, ...]] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _BreakCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _BreakCur:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("DL-DE-BY-2.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM finanzstatistik.indicator" in q:
                self._all = list(loaded_rows)
            elif "FROM core.release" in q:
                self._all = []
            elif q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif "FROM published.finanzstatistik_indicator" in q:
                self._all = [row[1:] for row in self.inserted_indicators]
            return self

        def executemany(self, query: str, params: Any) -> None:
            q = " ".join(query.split())
            if "INSERT INTO published.finanzstatistik_indicator" in q:
                self.inserted_indicators = [tuple(row) for row in params]
            elif "INSERT INTO published.finanzstatistik_break" in q:
                self.inserted_breaks = [tuple(row) for row in params]
            elif "INSERT INTO published.finanzstatistik_history_check" in q:
                self.inserted_history_checks = [tuple(row) for row in params]

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _BreakConn:
        def __init__(self) -> None:
            self.cur = _BreakCur()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _BreakCur:
            return self.cur

    conn: Any = _BreakConn()
    release(conn, instance, released_by="tester")
    assert conn.cur.inserted_breaks == [
        (
            1,
            "999950028028",
            "debt_core_total",
            SAMPLE_DEBT_SOURCE.key,
            2024,
            "definition",
            "Bruch innerhalb der Reihe.",
            "Break inside the loaded span.",
        )
    ]
    assert conn.cur.inserted_history_checks == [
        (
            1,
            "999950028028",
            "ok",
            1,
            None,
            "debt_core_total",
            0,
            "[]",
            None,
            1,
            "[]",
        )
    ]


def test_release_2021_to_2024_upgrade_keeps_non_public_cash_label_and_no_2021_break() -> None:
    """Releasing an older 2021-2024 state against the checked-in instance keeps non-public semantics (M1/M2)."""
    from finanzstatistik.indicators import require_indicator
    from finanzstatistik.instance import load_all_sources
    from finanzstatistik.release import _collect_release_breaks

    malente_dir = Path(__file__).resolve().parents[4] / "instances" / "malente"
    sources = load_all_sources(malente_dir)
    debt_cfg = sources["sh_core_budget_debt"]
    assert all(
        not (brk.fiscal_year == 2021 and "debt_cash_credits" in brk.indicators)
        for brk in debt_cfg.breaks
    )
    assert require_indicator("debt_cash_credits").label_en == "Cash credits (non-public sector)"

    # Simulate an older DB holding only 2021-2024 debt_cash_credits rows.
    loaded_rows = [
        (
            "999950028028",
            "Musterstadt",
            yr,
            "debt_cash_credits",
            Decimal("0.00"),
            "EUR",
            "sh_core_budget_debt",
            debt_cfg.title,
            debt_cfg.publisher,
            debt_cfg.licence,
            debt_cfg.url_for_year(yr),
            "a" * 64,
            debt_cfg.address,
        )
        for yr in (2021, 2022, 2023, 2024)
    ]
    assert _collect_release_breaks(1, loaded_rows, sources) == []


def test_release_omits_break_after_last_released_year(
    musterstadt_dir: Path,
) -> None:
    """A release whose series ends before a declared break leaves that break out (L3)."""
    from finanzstatistik.instance import load_all_sources
    from finanzstatistik.release import _collect_release_breaks

    (musterstadt_dir / "sources" / "core_budget_debt.toml").write_text(
        (
            f'id = "{SAMPLE_DEBT_SOURCE.key}"\n'
            'dataset = "finanzstatistik"\n'
            'format = "debt_table"\n'
            f'title = "{SAMPLE_DEBT_SOURCE.title}"\n'
            f'publisher = "{SAMPLE_DEBT_SOURCE.publisher}"\n'
            f'address = "{SAMPLE_DEBT_SOURCE.address}"\n'
            f'licence = "{SAMPLE_DEBT_SOURCE.licence}"\n'
            'state_code = "99"\n\n'
            "[files]\n"
            '"2020" = "https://stats.example.invalid/debt_2020.xlsx"\n'
            '"2023" = "https://stats.example.invalid/debt_2023.xlsx"\n'
            '"2024" = "https://stats.example.invalid/debt_2024.xlsx"\n\n'
            "[[breaks]]\n"
            "fiscal_year = 2024\n"
            'kind = "population_basis"\n'
            'indicators = ["debt_core_per_resident"]\n'
            'text_de = "Neue Bevölkerungsbasis ab 2024."\n'
            'text_en = "New population basis from 2024."\n'
        ),
        encoding="utf-8",
    )
    sources = load_all_sources(musterstadt_dir)
    loaded_rows = [
        (
            "999950028028",
            "Musterstadt",
            yr,
            "debt_core_per_resident",
            Decimal("1000.00"),
            "EUR_per_resident",
            SAMPLE_DEBT_SOURCE.key,
            SAMPLE_DEBT_SOURCE.title,
            SAMPLE_DEBT_SOURCE.publisher,
            SAMPLE_DEBT_SOURCE.licence,
            f"https://stats.example.invalid/debt_{yr}.xlsx",
            "a" * 64,
            SAMPLE_DEBT_SOURCE.address,
        )
        for yr in (2020, 2021, 2022, 2023)
    ]
    assert _collect_release_breaks(1, loaded_rows, sources) == []


def test_render_license_text_marks_cc_pdm_as_no_attribution_and_release_refuses_rate_mismatch(
    musterstadt_dir: Path,
) -> None:
    """``CC-PDM-1.0`` requires no attribution in ``LICENSE.txt`` and ``release`` refuses rate conflicts."""
    bylaw_src = SourceInfo(
        key="musterstadt_budget_bylaw_tax_rates",
        title="Haushaltssatzungen der Gemeinde Musterstadt",
        publisher="Gemeinde Musterstadt",
        address="https://musterstadt.example.invalid/finanzen",
        licence="CC-PDM-1.0",
    )
    text = render_license_text(
        label="2026-12-22.1",
        licence="DL-DE-BY-2.0",
        area_name="Musterstadt",
        ars="999950028028",
        sources=(SAMPLE_DEBT_SOURCE, bylaw_src),
        project_name="Musterstadt Open Data",
    )
    assert "CC-PDM-1.0 — public domain mark, no attribution required" in text

    instance = load_instance(musterstadt_dir)
    conflicting_rows = [
        (
            "999950028028",
            "Musterstadt",
            2024,
            "property_tax_b_rate",
            Decimal("415.00"),
            "percent",
            SAMPLE_DEBT_SOURCE.key,
            SAMPLE_DEBT_SOURCE.title,
            SAMPLE_DEBT_SOURCE.publisher,
            SAMPLE_DEBT_SOURCE.licence,
            "https://stats.example.invalid/rt_2024.xlsx",
            "a" * 64,
            SAMPLE_DEBT_SOURCE.address,
            None,
        ),
        (
            "999950028028",
            "Musterstadt",
            2024,
            "bylaw_property_tax_b_rate",
            Decimal("430.00"),
            "percent",
            bylaw_src.key,
            bylaw_src.title,
            bylaw_src.publisher,
            bylaw_src.licence,
            "https://musterstadt.example.invalid/satzung_2024.pdf",
            "b" * 64,
            bylaw_src.address,
            1,
        ),
    ]

    class _MismatchCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _MismatchCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _MismatchCur:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("DL-DE-BY-2.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM finanzstatistik.indicator" in q:
                self._all = list(conflicting_rows)
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _MismatchConn:
        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _MismatchCur:
            return _MismatchCur()

    with pytest.raises(ReleaseError, match=r"property_tax_b_rate 2024"):
        release(_MismatchConn(), instance, released_by="tester")  # type: ignore[arg-type]


@pytest.mark.unit
def test_release_preserves_non_null_page_in_published_rows_csv_and_parquet(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """L1: non-null page flows from release() into published DB rows, CSV and Parquet."""
    instance = load_instance(musterstadt_dir)
    bylaw_src = SourceInfo(
        key="musterstadt_budget_bylaw_tax_rates",
        title="Haushaltssatzungen der Gemeinde Musterstadt",
        publisher="Gemeinde Musterstadt",
        address="https://musterstadt.example.invalid/finanzen",
        licence="CC-PDM-1.0",
    )
    loaded_rows = [
        (
            "999950028028",
            "Musterstadt",
            2024,
            "debt_core_total",
            Decimal("16400000.00"),
            "EUR",
            SAMPLE_DEBT_SOURCE.key,
            SAMPLE_DEBT_SOURCE.title,
            SAMPLE_DEBT_SOURCE.publisher,
            SAMPLE_DEBT_SOURCE.licence,
            "https://stats.example.invalid/debt_2024.xlsx",
            "a" * 64,
            SAMPLE_DEBT_SOURCE.address,
            None,
        ),
        (
            "999950028028",
            "Musterstadt",
            2025,
            "bylaw_property_tax_a_rate",
            Decimal("515.00"),
            "percent",
            bylaw_src.key,
            bylaw_src.title,
            bylaw_src.publisher,
            bylaw_src.licence,
            "https://musterstadt.example.invalid/satzung_2025.pdf",
            "b" * 64,
            bylaw_src.address,
            3,
        ),
    ]

    class _PagedCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []
            self.inserted_rows: list[tuple[Any, ...]] = []

        def __enter__(self) -> _PagedCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _PagedCur:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("DL-DE-BY-2.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM finanzstatistik.indicator" in q:
                self._all = list(loaded_rows)
            elif "FROM core.release" in q:
                self._all = []
            elif q.startswith("INSERT INTO core.release"):
                self._one = (7,)
            elif "FROM published.finanzstatistik_indicator" in q:
                self._all = [
                    (
                        row[1],
                        row[2],
                        row[3],
                        row[4],
                        row[5],
                        row[6],
                        row[7],
                        row[8],
                        row[9],
                        row[10],
                        row[11],
                        row[12],
                        row[13],
                    )
                    for row in self.inserted_rows
                ]
            return self

        def executemany(self, query: str, params: Any) -> None:
            q = " ".join(query.split())
            if "INSERT INTO published.finanzstatistik_indicator" in q:
                self.inserted_rows = [tuple(row) for row in params]

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _PagedConn:
        def __init__(self) -> None:
            self.cur = _PagedCur()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _PagedCur:
            return self.cur

    conn = _PagedConn()
    res = release(conn, instance, released_by="tester", out_dir=tmp_path)  # type: ignore[arg-type]
    assert res.out_dir is not None

    # 1. Published DB INSERT carries page=3 for the bylaw row and None for the debt row.
    pages_inserted = {row[4]: row[13] for row in conn.cur.inserted_rows}
    assert pages_inserted == {"debt_core_total": None, "bylaw_property_tax_a_rate": 3}

    # 2. CSV export preserves page="3" and empty cell for null.
    with (res.out_dir / "indicators.csv").open(encoding="utf-8", newline="") as handle:
        csv_by_ind = {row["indicator"]: row["page"] for row in csv.DictReader(handle)}
    assert csv_by_ind == {"debt_core_total": "", "bylaw_property_tax_a_rate": "3"}

    # 3. Parquet export preserves Int32 page=3 and None for null.
    df = pl.read_parquet(res.out_dir / "indicators.parquet")
    pq_by_ind = dict(zip(df["indicator"].to_list(), df["page"].to_list(), strict=True))
    assert pq_by_ind == {"debt_core_total": None, "bylaw_property_tax_a_rate": 3}


def test_render_license_text_names_csv_and_parquet_files() -> None:
    """LICENSE.txt names both indicators.csv and indicators.parquet."""
    text = render_license_text(
        label="2026-12-18.1",
        licence="DL-DE-BY-2.0",
        area_name="Musterstadt",
        ars="999950028028",
        sources=SAMPLE_SOURCES,
    )
    assert "indicators.csv" in text
    assert "indicators.parquet" in text


def test_release_select_names_the_source_each_row_was_loaded_under() -> None:
    """The row's own source stands, also where one file was loaded under two finance sources."""
    import sqlite3

    from finanzstatistik.release import _SELECT_LOADED_SQL

    conn = sqlite3.connect(":memory:")
    conn.execute("ATTACH DATABASE ':memory:' AS core")
    conn.execute("ATTACH DATABASE ':memory:' AS finanzstatistik")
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
        CREATE TABLE finanzstatistik.indicator (
            area_id INTEGER NOT NULL,
            fiscal_year INTEGER NOT NULL,
            indicator TEXT NOT NULL,
            value TEXT NOT NULL,
            unit TEXT NOT NULL,
            source_id TEXT NOT NULL,
            document_id INTEGER NOT NULL,
            page INTEGER
        );

        INSERT INTO core.area VALUES (1, '999950028028', 'Musterstadt');
        INSERT INTO core.source VALUES
            ('other_src', 'Other', 'Pub', 'https://other.example', 'CC-BY-4.0'),
            ('fs_src', 'Finance Stats', 'Stats', 'https://stats.example', 'DL-DE-BY-2.0'),
            ('fallback_src', 'Fallback', 'Stats', 'https://fallback.example', 'DL-DE-BY-2.0');
        INSERT INTO core.document VALUES
            (10, 'other_src', 'https://stats.example/2023.xlsx', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'),
            (11, 'other_src', 'https://stats.example/2024.xlsx', 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb');
        INSERT INTO core.dataset_document_source VALUES
            (10, 'finanzstatistik', 'fs_src'),
            (10, 'other_ds', 'other_src');
        INSERT INTO finanzstatistik.indicator VALUES
            (1, 2023, 'debt_core_total', '100', 'EUR', 'fs_src', 10, NULL),
            (1, 2023, 'debt_core_total', '100', 'EUR', 'fallback_src', 10, NULL),
            (1, 2024, 'debt_core_total', '200', 'EUR', 'fallback_src', 11, NULL);
        """
    )
    sql = _SELECT_LOADED_SQL.replace("%s", "?")
    rows = conn.execute(sql, ("999950028028",)).fetchall()
    conn.close()
    assert [(row[2], row[6]) for row in rows] == [
        (2023, "fallback_src"),
        (2023, "fs_src"),
        (2024, "fallback_src"),
    ]
