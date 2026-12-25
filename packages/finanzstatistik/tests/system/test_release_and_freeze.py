"""End-to-end PostgreSQL system tests for ``finanzstatistik`` register, load, release and freeze.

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
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import psycopg
import pytest
import yaml

from finanzstatistik.answers import get_finance_stats, list_finance_stats_areas, load_release
from finanzstatistik.compare import check_release_break_amounts
from finanzstatistik.freeze import freeze_release, load_contract_validator
from finanzstatistik.instance import load_instance
from finanzstatistik.release import INDICATOR_COLUMNS, SourceInfo, release
from malenter import db
from malenter.freeze import ProblemError
from malenter.release import DL_DE_BY_2_0_URL, ReleaseError

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_TABLES_DIR = REPO_ROOT / "spec" / "tables"
OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "finanzstatistik.openapi.yaml"

EXPECTED_DEBT_SOURCE = SourceInfo(
    key="musterland_core_budget_debt",
    title="Schulden der kommunalen Kernhaushalte im Musterland (Gemeindetabelle)",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)

EXPECTED_WEGWEISER_SOURCE = SourceInfo(
    key="wegweiser_finances",
    title="Wegweiser Kommune – Finanzen",
    publisher="Bertelsmann Stiftung",
    address="https://www.wegweiser-kommune.de",
    licence="CC0-1.0",
)

EXPECTED_SOURCES: tuple[SourceInfo, ...] = (EXPECTED_DEBT_SOURCE, EXPECTED_WEGWEISER_SOURCE)


def _create_instance_with_datasets(root: Path) -> Path:
    sources = root / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    (root / "instance.toml").write_text(
        (
            'state = "SH"\n'
            'root_levels = ["Gesamtbudget"]\n\n'
            "[area]\n"
            'ars = "999950028028"\n'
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
            'cadence = "yearly"\n\n'
            "[datasets.finanzstatistik]\n"
            'title = "Amtliche Finanzstatistik Musterstadt"\n'
            'description = "Amtliche Finanzkennzahlen aus externen Statistiken für Musterstadt."\n'
            'licence = "DL-DE-BY-2.0"\n'
            'cadence = "yearly"\n'
        ),
        encoding="utf-8",
    )
    (sources / "core_budget_debt.toml").write_text(
        (
            f'id = "{EXPECTED_DEBT_SOURCE.key}"\n'
            'format = "debt_xlsx"\n'
            f'title = "{EXPECTED_DEBT_SOURCE.title}"\n'
            f'publisher = "{EXPECTED_DEBT_SOURCE.publisher}"\n'
            f'address = "{EXPECTED_DEBT_SOURCE.address}"\n'
            f'licence = "{EXPECTED_DEBT_SOURCE.licence}"\n'
            'state_code = "99"\n\n'
            "[files]\n"
            '"2021" = "https://stats.example.invalid/debt_2021.xlsx"\n'
            '"2024" = "https://stats.example.invalid/debt_2024.xlsx"\n\n'
            "[[breaks]]\n"
            "fiscal_year = 2024\n"
            'kind = "definition"\n'
            'indicators = ["debt_non_public_total"]\n'
            'text_de = "Neue Abgrenzung ab 2024."\n'
            'text_en = "Updated definition from 2024."\n'
        ),
        encoding="utf-8",
    )
    (sources / "wegweiser_finances.toml").write_text(
        (
            f'id = "{EXPECTED_WEGWEISER_SOURCE.key}"\n'
            'format = "wegweiser_csv"\n'
            f'title = "{EXPECTED_WEGWEISER_SOURCE.title}"\n'
            f'publisher = "{EXPECTED_WEGWEISER_SOURCE.publisher}"\n'
            f'address = "{EXPECTED_WEGWEISER_SOURCE.address}"\n'
            f'licence = "{EXPECTED_WEGWEISER_SOURCE.licence}"\n'
            'area_name = "Musterstadt (im Landkreis Musterkreis)"\n\n'
            "[files]\n"
            'export = "https://wegweiser.example.invalid/finanzen+musterstadt+2022-2024+tabelle.csv"\n'
            'definitions = "https://wegweiser.example.invalid/finanzen.pdf"\n'
        ),
        encoding="utf-8",
    )
    return root


def _create_second_area_instance(root: Path) -> Path:
    """Create a second municipality sharing the same DB to test release area filtering."""
    sources = root / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    (root / "instance.toml").write_text(
        (
            'state = "SH"\n'
            'root_levels = ["Gesamtbudget"]\n\n'
            "[area]\n"
            'ars = "999950001001"\n'
            'name = "Altdorf"\n'
            'level = "municipality"\n\n'
            "[project]\n"
            'name = "Altdorf Open Data"\n'
        ),
        encoding="utf-8",
    )
    (sources / "core_budget_debt.toml").write_text(
        (
            f'id = "{EXPECTED_DEBT_SOURCE.key}"\n'
            'format = "debt_xlsx"\n'
            f'title = "{EXPECTED_DEBT_SOURCE.title}"\n'
            f'publisher = "{EXPECTED_DEBT_SOURCE.publisher}"\n'
            f'address = "{EXPECTED_DEBT_SOURCE.address}"\n'
            f'licence = "{EXPECTED_DEBT_SOURCE.licence}"\n'
            'state_code = "99"\n\n'
            "[files]\n"
            '"2024" = "https://stats.example.invalid/debt_2024.xlsx"\n'
        ),
        encoding="utf-8",
    )
    return root


def _verify_release_folder(
    release_dir: Path,
    *,
    expected_label: str,
    expected_row_count: int,
    expected_sources: tuple[SourceInfo, ...],
) -> None:
    expected_files = {
        "LICENSE.txt",
        "datapackage.json",
        "manifest.json",
        "indicators.csv",
        "indicators.parquet",
    }
    assert {p.name for p in release_dir.iterdir() if p.is_file()} == expected_files

    csv_bytes = (release_dir / "indicators.csv").read_bytes()
    assert b"\r\n" not in csv_bytes
    assert csv_bytes.endswith(b"\n")
    with (release_dir / "indicators.csv").open("r", encoding="utf-8", newline="") as fh:
        csv_rows = list(csv.reader(fh))
    assert tuple(csv_rows[0]) == INDICATOR_COLUMNS
    assert len(csv_rows) - 1 == expected_row_count
    csv_keys = [(row[0], int(row[2]), row[3], row[6]) for row in csv_rows[1:]]
    assert csv_keys == sorted(csv_keys)
    # Only Musterstadt's ARS appears in Musterstadt's release.
    assert {row[0] for row in csv_rows[1:]} == {"999950028028"}

    pq_bytes = (release_dir / "indicators.parquet").read_bytes()
    assert pq_bytes[:4] == b"PAR1"
    assert pq_bytes[-4:] == b"PAR1"
    assert b"\x28\xb5\x2f\xfd" in pq_bytes
    df = pl.read_parquet(release_dir / "indicators.parquet")
    assert tuple(df.columns) == INDICATOR_COLUMNS
    assert df.height == expected_row_count
    assert df.schema["fiscal_year"] == pl.Int32
    assert df.schema["value"] == pl.Decimal(18, 2)
    for pq_row, csv_row in zip(df.iter_rows(), csv_rows[1:], strict=True):
        formatted = [
            "" if v is None else (format(v, "f") if isinstance(v, Decimal) else str(v))
            for v in pq_row
        ]
        assert formatted == csv_row

    raw_spec = yaml.safe_load(
        (SPEC_TABLES_DIR / "published.finanzstatistik_indicator.yaml").read_text(encoding="utf-8")
    )
    dp = json.loads((release_dir / "datapackage.json").read_text(encoding="utf-8"))
    assert dp["profile"] == "tabular-data-package"
    assert dp["name"] == "finanzstatistik"
    assert dp["version"] == expected_label
    assert dp["licenses"][0]["name"] == "DL-DE-BY-2.0"
    assert dp["licenses"][0]["path"] == DL_DE_BY_2_0_URL
    assert len(dp["resources"]) == 1
    res = dp["resources"][0]
    assert res["name"] == "indicators"
    assert res["path"] == "indicators.csv"
    assert res["bytes"] == len(csv_bytes)
    assert res["hash"] == f"sha256:{hashlib.sha256(csv_bytes).hexdigest()}"
    spec_cols = [c for c in raw_spec["columns"] if c["name"] != "release_id"]
    assert [f["name"] for f in res["schema"]["fields"]] == [c["name"] for c in spec_cols]
    for field, spec_col in zip(res["schema"]["fields"], spec_cols, strict=True):
        assert field["description"] == spec_col["description"].strip()

    lic = (release_dir / "LICENSE.txt").read_text(encoding="utf-8")
    assert "DL-DE-BY-2.0" in lic
    assert DL_DE_BY_2_0_URL in lic
    assert "CC0-1.0" in lic
    assert "no attribution required" in lic.lower()
    for src in expected_sources:
        assert src.publisher in lic
        assert src.title in lic

    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataset"] == "finanzstatistik"
    assert manifest["release"] == expected_label
    assert manifest["licence"] == "DL-DE-BY-2.0"
    assert manifest["sources"] == [s.to_dict() for s in expected_sources]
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
            "finanzstatistik",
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
            "finanzstatistik",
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
            "finanzstatistik",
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
    build_debt_workbook: Any,
    build_wegweiser_csv: Any,
) -> None:
    """Full lifecycle: register, load both sources, empty guard, two releases, and freeze under ``malenter_api``."""
    db.upgrade(database_url, "head")
    inst_dir = _create_instance_with_datasets(tmp_path / "instance")
    instance = load_instance(inst_dir)

    # 1. Register datasets using the same register command as the other datasets.
    reg_run = subprocess.run(
        [sys.executable, "-m", "haushalt.register", "--instance", str(inst_dir)],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert reg_run.returncode == 0, reg_run.stderr
    assert "finanzstatistik: created (DL-DE-BY-2.0, yearly)" in reg_run.stdout
    assert "bevoelkerung: created (DL-DE-BY-2.0, yearly)" in reg_run.stdout
    assert "haushalt: created (CC-BY-4.0, yearly)" in reg_run.stdout

    # 2. Releasing with no loaded rows fails clearly and writes nothing.
    releases_out = tmp_path / "releases"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        with pytest.raises(ReleaseError, match=r"No finance-statistics rows"):
            release(
                conn,
                instance,
                out_dir=releases_out,
                released_by="releaser",
                released_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
            )
    assert not (releases_out / "finanzstatistik").exists()
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM core.release").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM published.release").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM published.source").fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM published.finanzstatistik_indicator"
        ).fetchone() == (0,)

    # 3. Load both sources for Musterstadt plus a second municipality (Altdorf) into the same DB.
    debt_2021 = build_debt_workbook(
        tmp_path / "debt_2021.xlsx",
        year=2021,
        unit_label="1 000 Euro",
        non_public_only=True,
        rows=[
            ("99502849", "Musterstadt", 10000, 12000, -1.5, 11000, 1000, 1200),
        ],
    )
    debt_2024_v1 = build_debt_workbook(
        tmp_path / "debt_2024_v1.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            (
                "99500149",
                "Altdorf",
                5000,
                500000,
                2.0,
                100.0,
                500000,
                2.0,
                100.0,
                500000,
                "–",
                "–",
                "–",
            ),
            (
                "99502849",
                "Musterstadt",
                10000,
                16400000,
                6.67,
                1640.00,
                15400000,
                7.14,
                1540.00,
                14400000,
                1000000,
                1000000,
                "–",
            ),
        ],
    )
    ww_csv = build_wegweiser_csv(
        tmp_path / "ww.csv",
        years=(2022, 2023, 2024),
        indicator_rows=[
            ("Grundsteuer B (Euro je Einwohner:in)", ("210", "215,50", "225")),
            ("Hebesatz Grundsteuer B (v.H.)", ("420", "k.A.", "444")),
        ],
    )

    other_inst_dir = _create_second_area_instance(tmp_path / "other_instance")
    other_load = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(other_inst_dir),
            "--source",
            "core_budget_debt",
            "--fetched-at",
            "2026-12-18",
            str(debt_2024_v1),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert other_load.returncode == 0, other_load.stderr

    for source_name, files in (
        ("core_budget_debt", [str(debt_2021), str(debt_2024_v1)]),
        ("wegweiser_finances", [str(ww_csv)]),
    ):
        load_run = subprocess.run(
            [
                sys.executable,
                "-m",
                "finanzstatistik",
                "load",
                "--instance",
                str(inst_dir),
                "--source",
                source_name,
                "--fetched-at",
                "2026-12-18",
                *files,
            ],
            env=cli_database_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert load_run.returncode == 0, load_run.stderr

    # Expected Musterstadt rows: 3 (debt 2021) + 8 (debt 2024) + 5 (Wegweiser 3 + 2 non-k.A.) = 16.
    expected_count = 16

    # 4. Cut Release #1 under SET ROLE malenter_release (stamped 2 days earlier so Release #2 is newer).
    ts_1 = datetime.now(UTC) - timedelta(days=2)
    expected_rel_1_label = f"{ts_1.date().isoformat()}.1"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("DELETE FROM finanzstatistik.indicator")

        rel_1 = release(
            conn,
            instance,
            out_dir=releases_out,
            released_by="releaser",
            note="First finance statistics release",
            released_at=ts_1,
        )

    assert rel_1.label == expected_rel_1_label
    assert rel_1.rows == expected_count
    assert rel_1.first_year == 2021
    assert rel_1.last_year == 2024
    assert rel_1.sources == EXPECTED_SOURCES
    assert rel_1.out_dir == releases_out / "finanzstatistik" / expected_rel_1_label
    _verify_release_folder(
        rel_1.out_dir,
        expected_label=expected_rel_1_label,
        expected_row_count=expected_count,
        expected_sources=EXPECTED_SOURCES,
    )
    rel_1_csv_snapshot = (rel_1.out_dir / "indicators.csv").read_bytes()

    # 5. Update 2024 debt workbook and cut Release #2 via CLI; Release #1 stays untouched.
    debt_2024_v2 = build_debt_workbook(
        tmp_path / "debt_2024_v2.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            (
                "99502849",
                "Musterstadt",
                10000,
                16300000,
                6.00,
                1630.00,
                15300000,
                6.50,
                1530.00,
                14300000,
                1000000,
                1000000,
                "–",
            ),
        ],
    )
    load_run_2 = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(inst_dir),
            "--source",
            "core_budget_debt",
            "--fetched-at",
            "2026-12-19",
            str(debt_2024_v2),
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
            "finanzstatistik",
            "release",
            "--instance",
            str(inst_dir),
            "--out",
            str(releases_out),
            "--released-by",
            "releaser",
            "--note",
            "Corrected 2024 core-budget debt",
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rel_2_run.returncode == 0, rel_2_run.stderr

    release_dirs = sorted(p for p in (releases_out / "finanzstatistik").iterdir() if p.is_dir())
    assert len(release_dirs) == 2
    rel_2_dir = next(p for p in release_dirs if p != rel_1.out_dir)
    rel_2_label = rel_2_dir.name
    _verify_release_folder(
        rel_2_dir,
        expected_label=rel_2_label,
        expected_row_count=expected_count,
        expected_sources=EXPECTED_SOURCES,
    )
    assert (rel_1.out_dir / "indicators.csv").read_bytes() == rel_1_csv_snapshot

    with psycopg.connect(database_url) as conn:
        rel_1_debt_2024 = conn.execute(
            """
            SELECT value
            FROM published.finanzstatistik_indicator
            WHERE release_id = %s AND fiscal_year = 2024 AND indicator = 'debt_core_total'
            """,
            (rel_1.release_id,),
        ).fetchone()
        assert rel_1_debt_2024 == (Decimal("16400000.00"),)

        rel_2_id_row = conn.execute(
            "SELECT release_id FROM published.release WHERE dataset_id = 'finanzstatistik' AND label = %s",
            (rel_2_label,),
        ).fetchone()
        assert rel_2_id_row is not None
        rel_2_debt_2024 = conn.execute(
            """
            SELECT value
            FROM published.finanzstatistik_indicator
            WHERE release_id = %s AND fiscal_year = 2024 AND indicator = 'debt_core_total'
            """,
            (rel_2_id_row[0],),
        ).fetchone()
        assert rel_2_debt_2024 == (Decimal("16300000.00"),)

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
                (s.key, s.title, s.publisher, s.address, s.licence) for s in EXPECTED_SOURCES
            ]

    # 6. Answer and freeze under SET ROLE malenter_api (published.* alone).
    validator = load_contract_validator(OPENAPI_SPEC)
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        latest_areas = list_finance_stats_areas(conn)
        validator.validate("listFinanceStatsAreas", "/v1/finance-stats", latest_areas)
        assert latest_areas["release"]["label"] == rel_2_label
        assert latest_areas["sources"] == [s.to_dict() for s in EXPECTED_SOURCES]
        assert latest_areas["areas"] == [
            {
                "ars": "999950028028",
                "name": "Musterstadt",
                "first_year": 2021,
                "last_year": 2024,
                "years": [2021, 2022, 2023, 2024],
            }
        ]

        stats_1 = get_finance_stats(conn, "999950028028", release=rel_1.label)
        validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", stats_1)
        by_code_1 = {ind["code"]: ind for ind in stats_1["indicators"]}
        assert [
            (pt["fiscal_year"], pt["value"], pt["value_exact"], pt["value_cents"])
            for pt in by_code_1["debt_core_total"]["values"]
        ] == [(2024, 16400000.0, "16400000.00", 1640000000)]
        assert [
            (pt["fiscal_year"], pt["value"], pt["value_exact"], pt["value_cents"])
            for pt in by_code_1["debt_non_public_total"]["values"]
        ] == [
            (2021, 12000000.0, "12000000.00", 1200000000),
            (2024, 15400000.0, "15400000.00", 1540000000),
        ]
        assert by_code_1["debt_non_public_total"]["breaks"] == [
            {
                "fiscal_year": 2024,
                "kind": "definition",
                "text_de": "Neue Abgrenzung ab 2024.",
                "text_en": "Updated definition from 2024.",
            }
        ]
        assert check_release_break_amounts(load_release(conn, release=rel_1.label)) == ()
        # debt_core_total only has 2024 so no breaks appear on it.
        assert "breaks" not in by_code_1["debt_core_total"]
        # 2023 k.A. omitted for hebesatz_grundsteuer_b.
        assert [
            (pt["fiscal_year"], pt["value"], pt["value_exact"])
            for pt in by_code_1["hebesatz_grundsteuer_b"]["values"]
        ] == [
            (2022, 420.0, "420.00"),
            (2024, 444.0, "444.00"),
        ]
        assert stats_1["history"]["check"]["status"] == "ok"

        with pytest.raises(ProblemError) as missing_area:
            get_finance_stats(conn, "999999999999", release=rel_1.label)
        assert missing_area.value.code == "unknown_area"
        assert missing_area.value.status == 404

        written = freeze_release(
            conn,
            rel_1.out_dir / "api",
            release=rel_1.label,
            spec_path=OPENAPI_SPEC,
        )
        assert {p.relative_to(rel_1.out_dir / "api").as_posix() for p in written} == {
            "v1/finance-stats.json",
            "v1/finance-stats/999950028028.json",
        }
        assert (
            json.loads(
                (rel_1.out_dir / "api" / "v1" / "finance-stats" / "999950028028.json").read_text(
                    "utf-8"
                )
            )
            == stats_1
        )

    # 7. Freeze Release #2 via CLI into a standalone folder and validate against the contract.
    standalone_cli_dir = tmp_path / "standalone_cli_api"
    freeze_cli = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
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
    stats_2 = json.loads(
        (standalone_cli_dir / "v1" / "finance-stats" / "999950028028.json").read_text(
            encoding="utf-8"
        )
    )
    validator.validate("getFinanceStats", "/v1/finance-stats/999950028028", stats_2)
    by_code_2 = {ind["code"]: ind for ind in stats_2["indicators"]}
    assert [
        (v["fiscal_year"], v["value"], v["value_exact"], v["value_cents"])
        for v in by_code_2["debt_core_total"]["values"]
    ] == [(2024, 16300000.0, "16300000.00", 1630000000)]
    assert stats_2["history"]["check"]["status"] == "ok"
