"""Integration tests exercising synthetic multi-year workbooks across layout variants."""

from __future__ import annotations

import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from bevoelkerung.instance import load_instance, load_source
from bevoelkerung.load import prepare_files
from bevoelkerung.reader import read_workbook


@pytest.mark.integration
def test_reader_handles_both_census_eras_and_shifted_headers(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
) -> None:
    """Synthetic workbooks covering 2018-2021 (7-digit int AGS, shifted header) and 2022-2025."""
    early = build_workbook(
        tmp_path / "early_2021.xlsx",
        quarter_label="4. Quartal 2021",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2021 nach Gemeinden und Kreisen",
        header_row_offset=1,
        rows=[
            (9001000, "STADT A", 12000, 12500, 24500),
            ("99055", "Landkreis Muster", 5000, 5200, 10200),
            ("99055001", "Gemeinde Nord", 2400, 2500, 4900),
            ("99055028", "Musterstadt", 2600, 2700, 5300),
            (None, "Musterland", 17000, 17700, 34700),
        ],
    )
    late = build_workbook(
        tmp_path / "late_2022.xlsx",
        quarter_label="4. Quartal 2022",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 30. Dezember 2022 nach Gemeinden und Kreisen",
        rows=[
            ("09001000", "STADT A", 12100, 12600, 24700),
            ("99055", "Landkreis Muster", 5100, 5300, 10400),
            ("99055001", "Gemeinde Nord", 2450, 2550, 5000),
            ("99055028", "Musterstadt", 2650, 2750, 5400),
            (1, "Musterland", 17200, 17900, 35100),
        ],
    )

    r_early = read_workbook(early)
    r_late = read_workbook(late)

    assert r_early.reference_date == date(2021, 12, 31)
    assert r_early.basis == "Zensus 2011"
    assert [rec.ags for rec in r_early.records] == ["09001000", "99055001", "99055028"]

    assert r_late.reference_date == date(2022, 12, 31)
    assert r_late.basis == "Zensus 2022"
    assert [rec.ags for rec in r_late.records] == ["09001000", "99055001", "99055028"]
    assert r_late.records[-1].total == 5400

    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "population")
    prepared = prepare_files([early, late], instance=instance, source=source)
    assert [(p.workbook.reference_date, p.record.total, p.official_url) for p in prepared] == [
        (date(2021, 12, 31), 5300, "https://stats.example.invalid/pop_2021.xlsx"),
        (date(2022, 12, 31), 5400, "https://stats.example.invalid/pop_2022.xlsx"),
    ]


@pytest.mark.integration
def test_cli_reports_missing_database_url_in_fresh_interpreter(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
) -> None:
    """In a fresh interpreter without MALENTER_DATABASE_URL, the CLI exits 1 with a clear error."""
    wb = build_workbook(
        tmp_path / "pop_2025.xlsx",
        rows=[("99055028", "Musterstadt", 500, 550, 1050)],
    )
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-17",
            str(wb),
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert run.stdout == ""
    assert "MALENTER_DATABASE_URL" in run.stderr
