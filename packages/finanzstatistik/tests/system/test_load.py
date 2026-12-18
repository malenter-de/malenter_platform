"""System tests for loading official finance statistics into PostgreSQL as ``malenter_loader``.

Every database test uses the shared ``database_url`` fixture from
``packages/malenter/tests/conftest.py`` (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset) and runs under ``just test-db``.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql

from finanzstatistik.instance import load_instance, load_source
from finanzstatistik.load import load_files, sha256_file
from malenter import db


@pytest.mark.system
@pytest.mark.timeout(30)
def test_load_debt_and_wegweiser_end_to_end_idempotent_and_replaceable(
    database_url: str,
    tmp_path: Path,
    musterstadt_dir: Path,
    build_debt_workbook: Any,
    build_wegweiser_csv: Any,
) -> None:
    """Loads both sources as ``malenter_loader``, is idempotent, and replaces on new checksum."""
    db.upgrade(database_url, "head")
    instance = load_instance(musterstadt_dir)
    debt_source = load_source(musterstadt_dir, "core_budget_debt")
    ww_source = load_source(musterstadt_dir, "wegweiser_finances")

    debt_2022 = build_debt_workbook(
        tmp_path / "debt_2022.xlsx",
        year=2022,
        unit_label="1 000 Euro",
        per_resident_label="pro Kopf\nin Euro",
        rows=[
            (
                "05502849",
                "Musterstadt",
                10000,
                15000,
                10.0,
                1500,
                14000,
                11.0,
                1400,
                13000,
                1000,
                1000,
                "–",
            ),
        ],
    )
    debt_2024_v1 = build_debt_workbook(
        tmp_path / "debt_2024_v1.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            (
                "05502849",
                "Musterstadt",
                10000,
                16000000,
                6.67,
                1600.00,
                15000000,
                7.14,
                1500.00,
                14000000,
                1000000,
                1000000,
                "–",
            ),
        ],
    )
    debt_2024_v2 = build_debt_workbook(
        tmp_path / "debt_2024_v2.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            (
                "05502849",
                "Musterstadt",
                10000,
                16100000,
                7.33,
                1610.00,
                15100000,
                7.86,
                1510.00,
                14100000,
                1000000,
                1000000,
                "–",
            ),
        ],
    )
    ww_v1 = build_wegweiser_csv(
        tmp_path / "ww_v1.csv",
        years=(2023, 2024),
        indicator_rows=[
            ("Verschuldung im Kernhaushalt (Euro je Einwohner:in)", ("1.550", "1.600")),
            ("Grundsteuer B (Euro je Einwohner:in)", ("173", "168")),
            ("Hebesatz Grundsteuer B (v.H.)", ("k.A.", "425")),
        ],
    )
    ww_v2 = build_wegweiser_csv(
        tmp_path / "ww_v2.csv",
        years=(2023, 2024),
        indicator_rows=[
            ("Verschuldung im Kernhaushalt (Euro je Einwohner:in)", ("1.550", "1.610")),
            ("Grundsteuer B (Euro je Einwohner:in)", ("173", "170")),
            # Turned into k.A. in 2024: replacement must remove the stale 2024 row.
            ("Hebesatz Grundsteuer B (v.H.)", ("k.A.", "k.A.")),
        ],
    )

    fetched_1 = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
    fetched_2 = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)

    # 1. Load debt 2022 + 2024 v1 under explicit malenter_loader role.
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        res_debt_1 = load_files(
            conn,
            [debt_2022, debt_2024_v1],
            instance=instance,
            source=debt_source,
            fetched_at=fetched_1,
        )

    assert len(res_debt_1) == 2
    assert res_debt_1[0].years[0].action == "inserted"
    assert res_debt_1[1].years[0].action == "inserted"

    with psycopg.connect(database_url) as conn:
        doc_row = conn.execute(
            """
            SELECT source_id, kind, official_url, filename, sha256, bytes, pages, fetched_at
            FROM core.document
            WHERE id = %s
            """,
            (res_debt_1[1].document_id,),
        ).fetchone()
        assert doc_row == (
            "musterland_core_budget_debt",
            "finance_statistics",
            "https://stats.example.invalid/debt_2024.xlsx",
            "debt_2024_v1.xlsx",
            sha256_file(debt_2024_v1),
            debt_2024_v1.stat().st_size,
            None,
            fetched_1,
        )
        loaded_at_2024_v1 = conn.execute(
            """
            SELECT loaded_at
            FROM finanzstatistik.indicator
            WHERE source_id = 'musterland_core_budget_debt'
              AND fiscal_year = 2024
              AND indicator = 'debt_core_total'
            """
        ).fetchone()
        assert loaded_at_2024_v1 is not None

    # 2. Re-loading identical debt 2024 v1 is a no-op (unchanged, loaded_at untouched).
    with psycopg.connect(database_url) as conn:
        res_debt_same = load_files(
            conn,
            [debt_2024_v1],
            instance=instance,
            source=debt_source,
            fetched_at=fetched_2,
        )
    assert res_debt_same[0].years[0].action == "unchanged"
    assert res_debt_same[0].document_id == res_debt_1[1].document_id

    with psycopg.connect(database_url) as conn:
        loaded_at_after_same = conn.execute(
            """
            SELECT loaded_at
            FROM finanzstatistik.indicator
            WHERE source_id = 'musterland_core_budget_debt'
              AND fiscal_year = 2024
              AND indicator = 'debt_core_total'
            """
        ).fetchone()
        assert loaded_at_after_same == loaded_at_2024_v1

    # 3. Load Wegweiser v1 (coexists cleanly with debt source in the same year 2024).
    with psycopg.connect(database_url) as conn:
        res_ww_1 = load_files(
            conn,
            [ww_v1],
            instance=instance,
            source=ww_source,
            fetched_at=fetched_1,
        )
    assert [yr.action for yr in res_ww_1[0].years] == ["inserted", "inserted"]

    with psycopg.connect(database_url) as conn:
        per_res_rows = conn.execute(
            """
            SELECT source_id, indicator, value
            FROM finanzstatistik.indicator
            WHERE fiscal_year = 2024
              AND indicator IN ('debt_core_per_resident', 'wegweiser_debt_core_per_resident')
            ORDER BY source_id
            """
        ).fetchall()
        assert per_res_rows == [
            ("musterland_core_budget_debt", "debt_core_per_resident", Decimal("1600.00")),
            ("wegweiser_finances", "wegweiser_debt_core_per_resident", Decimal("1600.00")),
        ]

    # 4. Replace debt 2024 with v2 (leaves 2022 and Wegweiser untouched).
    with psycopg.connect(database_url) as conn:
        res_debt_v2 = load_files(
            conn,
            [debt_2024_v2],
            instance=instance,
            source=debt_source,
            fetched_at=fetched_2,
        )
    assert res_debt_v2[0].years[0].action == "updated"
    assert res_debt_v2[0].document_id != res_debt_1[1].document_id

    with psycopg.connect(database_url) as conn:
        debt_2024_val = conn.execute(
            """
            SELECT value, document_id
            FROM finanzstatistik.indicator
            WHERE source_id = 'musterland_core_budget_debt'
              AND fiscal_year = 2024
              AND indicator = 'debt_core_total'
            """
        ).fetchone()
        assert debt_2024_val == (Decimal("16100000.00"), res_debt_v2[0].document_id)
        # 2022 debt row is untouched
        debt_2022_val = conn.execute(
            """
            SELECT value, document_id
            FROM finanzstatistik.indicator
            WHERE source_id = 'musterland_core_budget_debt'
              AND fiscal_year = 2022
              AND indicator = 'debt_core_total'
            """
        ).fetchone()
        assert debt_2022_val == (Decimal("15000000.00"), res_debt_1[0].document_id)

    # 5. Replace Wegweiser with v2 (removes stale hebesatz_grundsteuer_b 2024 row).
    with psycopg.connect(database_url) as conn:
        res_ww_v2 = load_files(
            conn,
            [ww_v2],
            instance=instance,
            source=ww_source,
            fetched_at=fetched_2,
        )
    assert [yr.action for yr in res_ww_v2[0].years] == ["updated", "updated"]

    with psycopg.connect(database_url) as conn:
        ww_2024 = conn.execute(
            """
            SELECT indicator, value
            FROM finanzstatistik.indicator
            WHERE source_id = 'wegweiser_finances' AND fiscal_year = 2024
            ORDER BY indicator
            """
        ).fetchall()
        assert ww_2024 == [
            ("grundsteuer_b_per_resident", Decimal("170.00")),
            ("wegweiser_debt_core_per_resident", Decimal("1610.00")),
        ]


@pytest.mark.system
@pytest.mark.timeout(30)
def test_cli_loads_multiple_files_and_rolls_back_on_error(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    musterstadt_dir: Path,
    build_debt_workbook: Any,
) -> None:
    """``python -m finanzstatistik load`` writes nothing on a bad file and commits a valid batch."""
    db.upgrade(database_url, "head")

    good_2024 = build_debt_workbook(
        tmp_path / "debt_2024.xlsx",
        year=2024,
        rows=[
            (
                "05502849",
                "Musterstadt",
                10000,
                5000000,
                5.0,
                500.0,
                5000000,
                5.0,
                500.0,
                5000000,
                "–",
                "–",
                "–",
            )
        ],
    )
    undeclared_2025 = build_debt_workbook(
        tmp_path / "debt_2025.xlsx",
        year=2025,
        rows=[
            (
                "05502849",
                "Musterstadt",
                10000,
                5100000,
                2.0,
                510.0,
                5100000,
                2.0,
                510.0,
                5100000,
                "–",
                "–",
                "–",
            )
        ],
    )

    bad_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "core_budget_debt",
            "--fetched-at",
            "2026-12-18",
            str(good_2024),
            str(undeclared_2025),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_run.returncode == 1
    assert "2025" in bad_run.stderr

    with psycopg.connect(database_url) as conn:
        for schema, table in (
            ("core", "area"),
            ("core", "source"),
            ("core", "document"),
            ("finanzstatistik", "indicator"),
        ):
            assert conn.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, table))
            ).fetchone() == (0,)

    good_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "core_budget_debt",
            "--fetched-at",
            "2026-12-18",
            str(good_2024),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert good_run.returncode == 0, good_run.stderr
    assert good_run.stderr == ""
    assert "musterland_core_budget_debt (2024): inserted" in good_run.stdout
