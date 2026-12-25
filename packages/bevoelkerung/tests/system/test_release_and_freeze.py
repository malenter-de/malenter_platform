"""End-to-end PostgreSQL system tests for ``bevoelkerung`` register, load, release and freeze.

Database tests use the shared ``database_url`` fixture from
``packages/malenter/tests/conftest.py`` (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset) and run under ``just test-db``.
"""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import psycopg
import pytest
import yaml

from bevoelkerung.answers import (
    get_population,
    list_population_areas,
)
from bevoelkerung.freeze import freeze_release, load_contract_validator
from bevoelkerung.instance import load_instance
from bevoelkerung.release import POPULATION_COLUMNS, SourceInfo, release
from malenter import db
from malenter.freeze import ProblemError
from malenter.release import DL_DE_BY_2_0_URL, ReleaseError

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_TABLES_DIR = REPO_ROOT / "spec" / "tables"
OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "bevoelkerung.openapi.yaml"


def _create_instance_with_datasets(root: Path) -> Path:
    sources = root / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    (root / "instance.toml").write_text(
        (
            'state = "SH"\n'
            'root_levels = ["Gesamtbudget"]\n\n'
            "[area]\n"
            'ars = "990550028028"\n'
            'name = "Musterstadt"\n'
            'level = "municipality"\n\n'
            "[project]\n"
            'name = "Musterstadt Open Data"\n\n'
            "[datasets.haushalt]\n"
            'title = "Haushalt Musterstadt"\n'
            'description = "Haushaltspläne Musterstadt"\n'
            'licence = "CC-BY-4.0"\n'
            'cadence = "yearly"\n\n'
            "[datasets.bevoelkerung]\n"
            'title = "Bevölkerung Musterstadt"\n'
            'description = "Amtliche Einwohnerzahlen Musterstadt"\n'
            'licence = "DL-DE-BY-2.0"\n'
            'cadence = "yearly"\n'
        ),
        encoding="utf-8",
    )
    (sources / "population.toml").write_text(
        (
            'id = "musterland_population"\n'
            'title = "Bevölkerung der Gemeinden im Musterland"\n'
            'publisher = "Statistisches Landesamt Musterland"\n'
            'address = "https://opendata.example.invalid"\n'
            'licence = "DL-DE-BY-2.0"\n\n'
            "[files]\n"
            '"2021-12-31" = "https://stats.example.invalid/pop_2021.xlsx"\n'
            '"2025-12-31" = "https://stats.example.invalid/pop_2025.xlsx"\n'
        ),
        encoding="utf-8",
    )
    return root


def _create_second_area_instance(root: Path) -> Path:
    """Create a second municipality sharing the same database to test release area filtering (L1)."""
    sources = root / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    (root / "instance.toml").write_text(
        (
            'state = "SH"\n'
            'root_levels = ["Gesamtbudget"]\n\n'
            "[area]\n"
            'ars = "990550001001"\n'
            'name = "Altdorf"\n'
            'level = "municipality"\n\n'
            "[project]\n"
            'name = "Altdorf Open Data"\n'
        ),
        encoding="utf-8",
    )
    (sources / "population.toml").write_text(
        (
            'id = "musterland_population"\n'
            'title = "Bevölkerung der Gemeinden im Musterland"\n'
            'publisher = "Statistisches Landesamt Musterland"\n'
            'address = "https://opendata.example.invalid"\n'
            'licence = "DL-DE-BY-2.0"\n\n'
            "[files]\n"
            '"2021-12-31" = "https://stats.example.invalid/pop_2021.xlsx"\n'
        ),
        encoding="utf-8",
    )
    return root


def _format_expected_csv_rows(rows: list[tuple[Any, ...]]) -> list[list[str]]:
    return [
        ["" if v is None else (v.isoformat() if isinstance(v, date) else str(v)) for v in row]
        for row in rows
    ]


def _verify_release_folder(
    release_dir: Path,
    *,
    expected_label: str,
    expected_rows: list[tuple[Any, ...]],
    expected_source: SourceInfo,
) -> None:
    expected_files = {
        "LICENSE.txt",
        "datapackage.json",
        "manifest.json",
        "population.csv",
        "population.parquet",
    }
    assert {p.name for p in release_dir.iterdir() if p.is_file()} == expected_files

    csv_bytes = (release_dir / "population.csv").read_bytes()
    assert b"\r\n" not in csv_bytes
    assert csv_bytes.endswith(b"\n")
    with (release_dir / "population.csv").open("r", encoding="utf-8", newline="") as fh:
        csv_rows = list(csv.reader(fh))
    assert tuple(csv_rows[0]) == POPULATION_COLUMNS
    assert csv_rows[1:] == _format_expected_csv_rows(expected_rows)
    csv_keys = [(row[0], row[2]) for row in csv_rows[1:]]
    assert csv_keys == sorted(csv_keys)

    pq_bytes = (release_dir / "population.parquet").read_bytes()
    assert pq_bytes[:4] == b"PAR1"
    assert pq_bytes[-4:] == b"PAR1"
    assert b"\x28\xb5\x2f\xfd" in pq_bytes
    df = pl.read_parquet(release_dir / "population.parquet")
    assert tuple(df.columns) == POPULATION_COLUMNS
    assert df.height == len(expected_rows)
    assert df.schema["reference_date"] == pl.Date
    assert df.schema["residents"] == pl.Int32
    for pq_row, csv_row in zip(df.iter_rows(), csv_rows[1:], strict=True):
        formatted = [
            "" if v is None else (v.isoformat() if isinstance(v, date) else str(v)) for v in pq_row
        ]
        assert formatted == csv_row

    raw_spec = yaml.safe_load(
        (SPEC_TABLES_DIR / "published.bevoelkerung_population.yaml").read_text(encoding="utf-8")
    )
    dp = json.loads((release_dir / "datapackage.json").read_text(encoding="utf-8"))
    assert dp["profile"] == "tabular-data-package"
    assert dp["name"] == "bevoelkerung"
    assert dp["version"] == expected_label
    assert dp["licenses"][0]["name"] == "DL-DE-BY-2.0"
    assert dp["licenses"][0]["path"] == DL_DE_BY_2_0_URL
    assert len(dp["resources"]) == 1
    res = dp["resources"][0]
    assert res["path"] == "population.csv"
    assert res["bytes"] == len(csv_bytes)
    assert res["hash"] == f"sha256:{hashlib.sha256(csv_bytes).hexdigest()}"
    spec_cols = [c for c in raw_spec["columns"] if c["name"] != "release_id"]
    assert [f["name"] for f in res["schema"]["fields"]] == [c["name"] for c in spec_cols]
    for field, spec_col in zip(res["schema"]["fields"], spec_cols, strict=True):
        assert field["description"] == spec_col["description"].strip()
        if "unit" in spec_col:
            assert field["unit"] == spec_col["unit"]

    lic = (release_dir / "LICENSE.txt").read_text(encoding="utf-8")
    expected_credit_line = (
        f"1. Source of the figures: {expected_source.publisher}, {expected_source.title} "
        f"({expected_source.address}, {expected_source.licence})."
    )
    assert expected_credit_line in lic.splitlines()
    assert "DL-DE-BY-2.0" in lic
    assert DL_DE_BY_2_0_URL in lic

    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataset"] == "bevoelkerung"
    assert manifest["release"] == expected_label
    assert manifest["licence"] == "DL-DE-BY-2.0"
    assert manifest["source"] == expected_source.to_dict()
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


# Two fresh interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_release_and_freeze_cli_report_missing_database_url_in_fresh_interpreter(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """Even without Postgres, ``release`` and ``freeze`` CLIs report missing config cleanly."""
    rel_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "release",
            "--instance",
            str(musterstadt_dir),
            "--out",
            str(tmp_path / "out"),
            "--released-by",
            "tester",
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert rel_run.returncode == 1
    assert rel_run.stdout == ""
    assert "MALENTER_DATABASE_URL" in rel_run.stderr

    missing_actor = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "release",
            "--instance",
            str(musterstadt_dir),
            "--out",
            str(tmp_path / "out"),
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_actor.returncode == 2
    assert "--released-by" in missing_actor.stderr

    freeze_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "freeze",
            "--release",
            "latest",
            "--out",
            str(tmp_path / "api"),
            "--spec",
            str(OPENAPI_SPEC),
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert freeze_run.returncode == 1
    assert freeze_run.stdout == ""
    assert "MALENTER_DATABASE_URL" in freeze_run.stderr


@pytest.mark.timeout(30)
def test_register_load_release_and_freeze_end_to_end_on_fresh_database(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """Full lifecycle: register, load, empty-release guard, two releases, and freeze under ``malenter_api``."""
    db.upgrade(database_url, "head")
    inst_dir = _create_instance_with_datasets(tmp_path / "instance")
    instance = load_instance(inst_dir)
    expected_source = SourceInfo(
        id="musterland_population",
        title="Bevölkerung der Gemeinden im Musterland",
        publisher="Statistisches Landesamt Musterland",
        address="https://opendata.example.invalid",
        licence="DL-DE-BY-2.0",
    )

    # 1. Register both datasets using the same register command as the budget.
    reg_run = subprocess.run(
        [sys.executable, "-m", "haushalt.register", "--instance", str(inst_dir)],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert reg_run.returncode == 0, reg_run.stderr
    assert "bevoelkerung: created (DL-DE-BY-2.0, yearly)" in reg_run.stdout
    assert "haushalt: created (CC-BY-4.0, yearly)" in reg_run.stdout

    # 2. Releasing with no loaded rows fails clearly and writes nothing.
    releases_out = tmp_path / "releases"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        with pytest.raises(ReleaseError, match=r"No population rows"):
            release(
                conn,
                instance,
                out_dir=releases_out,
                released_by="releaser",
                released_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
            )
    assert not (releases_out / "bevoelkerung").exists()
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM core.release").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM published.release").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM published.source").fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM published.bevoelkerung_population"
        ).fetchone() == (0,)

    # 3. Load two years for Musterstadt plus a second municipality (Altdorf) into the same DB.
    wb_2021 = build_workbook(
        tmp_path / "pop_2021.xlsx",
        quarter_label="4. Quartal 2021",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2021 nach Gemeinden und Kreisen",
        rows=[
            ("99055001", "Altdorf", 240, 260, 500),
            ("99055028", "Musterstadt", 490, 510, 1000),
        ],
    )
    wb_2025_v1 = build_workbook(
        tmp_path / "pop_2025_v1.xlsx",
        quarter_label="4. Quartal 2025",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2025 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 500, 550, 1050)],
    )
    other_inst_dir = _create_second_area_instance(tmp_path / "other_instance")
    other_load = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(other_inst_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-17",
            str(wb_2021),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert other_load.returncode == 0, other_load.stderr
    load_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(inst_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-17",
            str(wb_2021),
            str(wb_2025_v1),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert load_run.returncode == 0, load_run.stderr
    wb_2021_sha = hashlib.sha256(wb_2021.read_bytes()).hexdigest()
    wb_2025_v1_sha = hashlib.sha256(wb_2025_v1.read_bytes()).hexdigest()
    with psycopg.connect(database_url) as conn:
        loaded_docs = {
            row[0]: row[1].strip()
            for row in conn.execute("SELECT official_url, sha256 FROM core.document").fetchall()
        }
    assert loaded_docs == {
        "https://stats.example.invalid/pop_2021.xlsx": wb_2021_sha,
        "https://stats.example.invalid/pop_2025.xlsx": wb_2025_v1_sha,
    }
    expected_rel_1_rows: list[tuple[Any, ...]] = [
        (
            "990550028028",
            "Musterstadt",
            date(2021, 12, 31),
            1000,
            490,
            510,
            "Zensus 2011",
            "https://stats.example.invalid/pop_2021.xlsx",
            wb_2021_sha,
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
            wb_2025_v1_sha,
            "musterland_population",
        ),
    ]

    # 4. Release #1 under SET ROLE malenter_release (stamped 2 days before wall clock so
    # Release #2 via CLI is always strictly newer regardless of host clock — L4).
    ts_1 = datetime.now(UTC) - timedelta(days=2)
    expected_rel_1_label = f"{ts_1.date().isoformat()}.1"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("DELETE FROM bevoelkerung.population")

        rel_1 = release(
            conn,
            instance,
            out_dir=releases_out,
            released_by="releaser",
            note="First population release",
            released_at=ts_1,
        )

    assert rel_1.label == expected_rel_1_label
    assert rel_1.rows == 2
    assert rel_1.first_date == date(2021, 12, 31)
    assert rel_1.last_date == date(2025, 12, 31)
    assert rel_1.out_dir == releases_out / "bevoelkerung" / expected_rel_1_label
    _verify_release_folder(
        rel_1.out_dir,
        expected_label=expected_rel_1_label,
        expected_rows=expected_rel_1_rows,
        expected_source=expected_source,
    )
    rel_1_csv_snapshot = (rel_1.out_dir / "population.csv").read_bytes()

    # 5. Update 2025 workbook and cut Release #2 via CLI; Release #1 stays untouched.
    wb_2025_v2 = build_workbook(
        tmp_path / "pop_2025_v2.xlsx",
        quarter_label="4. Quartal 2025",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2025 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 505, 555, 1060)],
    )
    wb_2025_v2_sha = hashlib.sha256(wb_2025_v2.read_bytes()).hexdigest()
    expected_rel_2_rows: list[tuple[Any, ...]] = [
        expected_rel_1_rows[0],
        (
            "990550028028",
            "Musterstadt",
            date(2025, 12, 31),
            1060,
            505,
            555,
            "Zensus 2022",
            "https://stats.example.invalid/pop_2025.xlsx",
            wb_2025_v2_sha,
            "musterland_population",
        ),
    ]
    load_run_2 = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(inst_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-18",
            str(wb_2025_v2),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert load_run_2.returncode == 0, load_run_2.stderr

    rel_2_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "release",
            "--instance",
            str(inst_dir),
            "--out",
            str(releases_out),
            "--released-by",
            "releaser",
            "--note",
            "Corrected 2025 figure",
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rel_2_run.returncode == 0, rel_2_run.stderr

    release_dirs = sorted(p for p in (releases_out / "bevoelkerung").iterdir() if p.is_dir())
    assert len(release_dirs) == 2
    rel_2_dir = next(p for p in release_dirs if p != rel_1.out_dir)
    rel_2_label = rel_2_dir.name
    _verify_release_folder(
        rel_2_dir,
        expected_label=rel_2_label,
        expected_rows=expected_rel_2_rows,
        expected_source=expected_source,
    )
    # Release #1 files and every DB column stayed completely untouched; Release #2 has every updated column.
    assert (rel_1.out_dir / "population.csv").read_bytes() == rel_1_csv_snapshot
    with psycopg.connect(database_url) as conn:
        rel_1_db_rows = [
            (
                row[0].strip(),
                row[1],
                row[2],
                row[3],
                row[4],
                row[5],
                row[6],
                row[7],
                row[8].strip(),
                row[9],
            )
            for row in conn.execute(
                """
                SELECT ars, area_name, reference_date, residents, male, female, basis, official_url, sha256, source_id
                FROM published.bevoelkerung_population
                WHERE release_id = %s
                ORDER BY ars ASC, reference_date ASC
                """,
                (rel_1.release_id,),
            ).fetchall()
        ]
        assert rel_1_db_rows == expected_rel_1_rows

        rel_2_id_row = conn.execute(
            "SELECT release_id FROM published.release WHERE dataset_id = 'bevoelkerung' AND label = %s",
            (rel_2_label,),
        ).fetchone()
        assert rel_2_id_row is not None
        rel_2_db_rows = [
            (
                row[0].strip(),
                row[1],
                row[2],
                row[3],
                row[4],
                row[5],
                row[6],
                row[7],
                row[8].strip(),
                row[9],
            )
            for row in conn.execute(
                """
                SELECT ars, area_name, reference_date, residents, male, female, basis, official_url, sha256, source_id
                FROM published.bevoelkerung_population
                WHERE release_id = %s
                ORDER BY ars ASC, reference_date ASC
                """,
                (rel_2_id_row[0],),
            ).fetchall()
        ]
        assert rel_2_db_rows == expected_rel_2_rows

        # Review 4 L3: read release notes back from both core.release and published.release.
        assert conn.execute(
            "SELECT note FROM core.release WHERE id = %s",
            (rel_1.release_id,),
        ).fetchone() == ("First population release",)
        assert conn.execute(
            "SELECT note FROM published.release WHERE release_id = %s",
            (rel_1.release_id,),
        ).fetchone() == ("First population release",)
        assert conn.execute(
            "SELECT note FROM core.release WHERE id = %s",
            (rel_2_id_row[0],),
        ).fetchone() == ("Corrected 2025 figure",)
        assert conn.execute(
            "SELECT note FROM published.release WHERE release_id = %s",
            (rel_2_id_row[0],),
        ).fetchone() == ("Corrected 2025 figure",)

        # Requirement 8: published.source holds the release's source row for both releases.
        for rid in (rel_1.release_id, rel_2_id_row[0]):
            src_rows = conn.execute(
                """
                SELECT source_id, title, publisher, address, licence
                FROM published.source
                WHERE release_id = %s
                ORDER BY source_id ASC
                """,
                (rid,),
            ).fetchall()
            assert src_rows == [
                (
                    "musterland_population",
                    expected_source.title,
                    expected_source.publisher,
                    expected_source.address,
                    expected_source.licence,
                )
            ]

    # 6. Answer and freeze under SET ROLE malenter_api (published.* alone, no manifest needed).
    validator = load_contract_validator(OPENAPI_SPEC)
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        # M1 / Req 8: list_population_areas(conn) with no further argument returns a contract-valid answer.
        latest_areas = list_population_areas(conn)
        validator.validate("listPopulationAreas", "/v1/population", latest_areas)
        assert latest_areas["release"]["label"] == rel_2_label
        assert latest_areas["source"] == expected_source.to_dict()
        assert latest_areas["areas"] == [
            {
                "ars": "990550028028",
                "name": "Musterstadt",
                "first_date": "2021-12-31",
                "last_date": "2025-12-31",
            }
        ]

        areas = list_population_areas(conn, release=rel_1.label)
        validator.validate("listPopulationAreas", "/v1/population", areas)
        assert areas["source"] == expected_source.to_dict()
        assert areas["areas"] == [
            {
                "ars": "990550028028",
                "name": "Musterstadt",
                "first_date": "2021-12-31",
                "last_date": "2025-12-31",
            }
        ]

        pop = get_population(conn, "990550028028", release=rel_1.label)
        validator.validate("getPopulation", "/v1/population/990550028028", pop)
        assert pop["source"] == expected_source.to_dict()
        assert pop["figures"] == [
            {
                "reference_date": "2021-12-31",
                "residents": 1000,
                "male": 490,
                "female": 510,
                "basis": "Zensus 2011",
                "official_url": "https://stats.example.invalid/pop_2021.xlsx",
                "sha256": wb_2021_sha,
                "source_id": "musterland_population",
            },
            {
                "reference_date": "2025-12-31",
                "residents": 1050,
                "male": 500,
                "female": 550,
                "basis": "Zensus 2022",
                "official_url": "https://stats.example.invalid/pop_2025.xlsx",
                "sha256": wb_2025_v1_sha,
                "source_id": "musterland_population",
            },
        ]

        with pytest.raises(ProblemError) as missing_area:
            get_population(conn, "999999999999", release=rel_1.label)
        assert missing_area.value.code == "unknown_area"
        assert missing_area.value.status == 404

        written = freeze_release(
            conn,
            rel_1.out_dir / "api",
            release=rel_1.label,
            spec_path=OPENAPI_SPEC,
        )
        assert {p.relative_to(rel_1.out_dir / "api").as_posix() for p in written} == {
            "v1/population.json",
            "v1/population/990550028028.json",
        }
        assert (
            json.loads((rel_1.out_dir / "api" / "v1" / "population.json").read_text("utf-8"))
            == areas
        )
        assert (
            json.loads(
                (rel_1.out_dir / "api" / "v1" / "population" / "990550028028.json").read_text(
                    "utf-8"
                )
            )
            == pop
        )

        # Freezing into a standalone folder (no sibling manifest.json) works under malenter_api.
        standalone_api = tmp_path / "standalone_api"
        written_standalone = freeze_release(
            conn,
            standalone_api,
            release="latest",
            spec_path=OPENAPI_SPEC,
        )
        assert {p.relative_to(standalone_api).as_posix() for p in written_standalone} == {
            "v1/population.json",
            "v1/population/990550028028.json",
        }

    # 7. Freeze Release #2 via CLI into any standalone folder (no manifest beside it) and validate.
    standalone_cli_dir = tmp_path / "standalone_cli_api"
    freeze_cli = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "freeze",
            "--release",
            "latest",
            "--out",
            str(standalone_cli_dir),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert freeze_cli.returncode == 0, freeze_cli.stderr
    assert "wrote 2 files" in freeze_cli.stdout
    pop_2 = json.loads(
        (standalone_cli_dir / "v1" / "population" / "990550028028.json").read_text(encoding="utf-8")
    )
    validator.validate("getPopulation", "/v1/population/990550028028", pop_2)
    assert pop_2["source"] == expected_source.to_dict()
    assert pop_2["figures"] == [
        {
            "reference_date": "2021-12-31",
            "residents": 1000,
            "male": 490,
            "female": 510,
            "basis": "Zensus 2011",
            "official_url": "https://stats.example.invalid/pop_2021.xlsx",
            "sha256": wb_2021_sha,
            "source_id": "musterland_population",
        },
        {
            "reference_date": "2025-12-31",
            "residents": 1060,
            "male": 505,
            "female": 555,
            "basis": "Zensus 2022",
            "official_url": "https://stats.example.invalid/pop_2025.xlsx",
            "sha256": wb_2025_v2_sha,
            "source_id": "musterland_population",
        },
    ]


@pytest.mark.timeout(30)
def test_multi_source_release_and_freeze_round_trip(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    build_workbook: Any,
    build_timeline_csv: Any,
) -> None:
    """Two-source release writes both published.source rows and freezes contract-valid JSON."""
    db.upgrade(database_url, "head")
    inst_dir = _create_instance_with_datasets(tmp_path / "instance")
    (inst_dir / "sources" / "population_history.toml").write_text(
        (
            'id = "musterland_population_timeline"\n'
            'format = "timeline_csv"\n'
            'workbook_source = "population"\n'
            'title = "Bevölkerungsstand nach Altersgruppen in Musterstadt am 31.12."\n'
            'publisher = "Statistisches Landesamt Musterland"\n'
            'address = "https://opendata.example.invalid"\n'
            'licence = "DL-DE-BY-2.0"\n\n'
            "[files]\n"
            'export = "https://region.example.invalid/detail_timelineexport/999/"\n'
        ),
        encoding="utf-8",
    )

    reg = subprocess.run(
        [sys.executable, "-m", "haushalt.register", "--instance", str(inst_dir)],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert reg.returncode == 0, reg.stderr

    wb_2021 = build_workbook(
        tmp_path / "pop_2021.xlsx",
        quarter_label="4. Quartal 2021",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2021 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 490, 510, 1000)],
    )
    wb_2025 = build_workbook(
        tmp_path / "pop_2025.xlsx",
        quarter_label="4. Quartal 2025",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2025 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 500, 550, 1050)],
    )
    hist_totals = {
        2010: 990,
        2011: 975,
        2012: 978,
        2013: 980,
        2014: 982,
        2015: 984,
        2016: 986,
        2017: 988,
        2018: 992,
        2019: 995,
        2020: 998,
        2021: 1000,
        2022: 1020,
        2023: 1030,
        2024: 1040,
        2025: 1050,
    }
    csv_hist = build_timeline_csv(
        tmp_path / "770",
        area_name="Musterstadt",
        rows=[
            (year, [150, 60, 40, 215, 250, total - 715], total)
            for year, total in hist_totals.items()
        ],
    )

    for source_arg, file_paths in (
        ("population", [wb_2021, wb_2025]),
        ("population_history", [csv_hist]),
    ):
        run = subprocess.run(
            [
                sys.executable,
                "-m",
                "bevoelkerung",
                "load",
                "--instance",
                str(inst_dir),
                "--source",
                source_arg,
                "--fetched-at",
                "2026-12-22",
                *(str(p) for p in file_paths),
            ],
            env=cli_database_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == 0, run.stderr

    releases_out = tmp_path / "releases"
    rel_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "release",
            "--instance",
            str(inst_dir),
            "--out",
            str(releases_out),
            "--released-by",
            "releaser",
            "--note",
            "Add historical population timeline",
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rel_run.returncode == 0, rel_run.stderr

    api_dir = tmp_path / "frozen_api"
    freeze_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "freeze",
            "--release",
            "latest",
            "--out",
            str(api_dir),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert freeze_run.returncode == 0, freeze_run.stderr

    validator = load_contract_validator(OPENAPI_SPEC)
    pop = json.loads((api_dir / "v1" / "population" / "990550028028.json").read_text("utf-8"))
    validator.validate("getPopulation", "/v1/population/990550028028", pop)
    assert [s["id"] for s in pop["sources"]] == [
        "musterland_population",
        "musterland_population_timeline",
    ]
    assert pop["source"]["title"] == "Bevölkerung der Gemeinden im Musterland"
    assert len(pop["figures"]) == 16
    by_date = {f["reference_date"]: f for f in pop["figures"]}
    assert [
        (by_date[d]["basis"], by_date[d]["source_id"], by_date[d]["male"])
        for d in ("2010-12-31", "2011-12-31", "2021-12-31", "2025-12-31")
    ] == [
        ("Volkszählung 1987", "musterland_population_timeline", None),
        ("Zensus 2011", "musterland_population_timeline", None),
        ("Zensus 2011", "musterland_population", 490),
        ("Zensus 2022", "musterland_population", 500),
    ]
