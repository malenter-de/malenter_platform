"""Integration tests exercising synthetic debt workbooks, Wegweiser CSVs and CLI error paths."""

from __future__ import annotations

import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from finanzstatistik.instance import load_instance, load_source
from finanzstatistik.load import prepare_files


@pytest.mark.integration
def test_debt_and_wegweiser_prepare_pipeline_across_layout_variants(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_debt_workbook: Any,
    build_wegweiser_csv: Any,
) -> None:
    """Multi-year debt workbooks (thousands + whole euros) and Wegweiser CSV prepare cleanly."""
    debt_2022 = build_debt_workbook(
        tmp_path / "debt_2022.xlsx",
        year=2022,
        unit_label="1 000 Euro",
        per_resident_label="pro Kopf\nin Euro",
        header_row_offset=2,
        col_offset=1,
        rows=[
            (
                "99500100",
                "Kreisverwaltung Musterkreis",
                150000,
                30000,
                -5.0,
                200,
                30000,
                -5.0,
                200,
                30000,
                "–",
                "–",
                "–",
            ),
            (
                "99502849",
                "Musterstadt",
                10000,
                14500,
                10.0,
                1450,
                13500,
                11.0,
                1350,
                12500,
                1000,
                1000,
                "–",
            ),
        ],
    )
    debt_2024 = build_debt_workbook(
        tmp_path / "debt_2024.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            (
                "99502849",
                "Musterstadt",
                10000,
                16500123,
                5.555,
                1650.0123,
                15500123,
                6.0,
                1550.0123,
                14500123,
                1000000,
                1000000,
                "–",
            ),
        ],
    )
    ww_csv = build_wegweiser_csv(
        tmp_path / "wegweiser.csv",
        years=(2022, 2023, 2024),
        indicator_rows=[
            ("Verschuldung im Kernhaushalt (Euro je Einwohner:in)", ("1.450", "1.550", "1.650")),
            ("Grundsteuer B (Euro je Einwohner:in)", ("210", "215", "225")),
            ("Hebesatz Grundsteuer B (v.H.)", ("k.A.", "333", "444")),
        ],
    )

    instance = load_instance(musterstadt_dir)
    debt_source = load_source(musterstadt_dir, "core_budget_debt")
    ww_source = load_source(musterstadt_dir, "wegweiser_finances")

    prepared_debt = prepare_files([debt_2022, debt_2024], instance=instance, source=debt_source)
    assert len(prepared_debt) == 2
    assert prepared_debt[0].official_url == "https://stats.example.invalid/debt_2022.xlsx"
    debt_2022_map = {c: v for c, _, v in prepared_debt[0].years[0].indicators}
    debt_2024_map = {c: v for c, _, v in prepared_debt[1].years[0].indicators}
    assert debt_2022_map["debt_core_total"] == Decimal("14500000")
    assert debt_2024_map["debt_core_total"] == Decimal("16500123")
    assert debt_2024_map["debt_core_per_resident"] == Decimal("1650.01")

    prepared_ww = prepare_files([ww_csv], instance=instance, source=ww_source)
    assert len(prepared_ww) == 1
    assert [yr.fiscal_year for yr in prepared_ww[0].years] == [2022, 2023, 2024]
    # 2022 skips k.A. for Hebesatz Grundsteuer B -> 2 indicators; 2023 and 2024 have 3.
    assert [len(yr.indicators) for yr in prepared_ww[0].years] == [2, 3, 3]


@pytest.mark.integration
def test_cli_reports_missing_database_url_in_fresh_interpreter(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_wegweiser_csv: Any,
) -> None:
    """In a fresh interpreter without MALENTER_DATABASE_URL, the CLI exits 1 cleanly."""
    ww_csv = build_wegweiser_csv(
        tmp_path / "ww.csv",
        years=(2024,),
        indicator_rows=[("Grundsteuer B (Euro je Einwohner:in)", ("225",))],
    )
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "wegweiser_finances",
            "--fetched-at",
            "2026-12-18",
            str(ww_csv),
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert run.stdout == ""
    assert "MALENTER_DATABASE_URL" in run.stderr


@pytest.mark.integration
def test_cli_refuses_wrong_wegweiser_area_and_unknown_indicator_before_connecting(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_wegweiser_csv: Any,
) -> None:
    """Wrong area header or unknown indicator row fails before opening any database connection."""
    wrong_area = build_wegweiser_csv(
        tmp_path / "other_town.csv",
        municipality_header="Nachbarstadt (im Landkreis Musterkreis)",
        column_municipality="Nachbarstadt",
        years=(2024,),
        indicator_rows=[("Grundsteuer B (Euro je Einwohner:in)", ("225",))],
    )
    env = {"PATH": "", "MALENTER_DATABASE_URL": "postgresql://u:p@127.0.0.1:1/unreachable"}
    r1 = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "wegweiser_finances",
            "--fetched-at",
            "2026-12-18",
            str(wrong_area),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r1.returncode == 1
    assert "Nachbarstadt" in r1.stderr

    unknown_ind = build_wegweiser_csv(
        tmp_path / "unknown.csv",
        years=(2024,),
        indicator_rows=[("Unbekannte Kennzahl (Euro je Einwohner:in)", ("12",))],
    )
    r2 = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "wegweiser_finances",
            "--fetched-at",
            "2026-12-18",
            str(unknown_ind),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r2.returncode == 1
    assert "Unbekannte Kennzahl" in r2.stderr
