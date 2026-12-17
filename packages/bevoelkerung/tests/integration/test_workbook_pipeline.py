"""Integration tests exercising synthetic multi-year workbooks across layout variants."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from bevoelkerung.reader import read_workbook


@pytest.mark.integration
def test_reader_handles_both_census_eras_and_shifted_headers(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """Synthetic workbooks covering 2018-2021 (7-digit int AGS, shifted header) and 2022-2025."""
    early = build_workbook(
        tmp_path / "early_2019.xlsx",
        quarter_label="4. Quartal 2019",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2019 nach Gemeinden und Kreisen",
        header_row_offset=1,
        rows=[
            (9001000, "STADT A", 12000, 12500, 24500),
            ("99055", "Landkreis Muster", 5000, 5200, 10200),
            ("99055001", "Gemeinde Nord", 2400, 2500, 4900),
            ("99055028", "Gemeinde Mitte", 2600, 2700, 5300),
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
            ("99055028", "Gemeinde Mitte", 2650, 2750, 5400),
            (1, "Musterland", 17200, 17900, 35100),
        ],
    )

    r_early = read_workbook(early)
    r_late = read_workbook(late)

    assert r_early.reference_date == date(2019, 12, 31)
    assert r_early.basis == "Zensus 2011"
    assert [rec.ags for rec in r_early.records] == ["09001000", "99055001", "99055028"]

    assert r_late.reference_date == date(2022, 12, 31)
    assert r_late.basis == "Zensus 2022"
    assert [rec.ags for rec in r_late.records] == ["09001000", "99055001", "99055028"]
    assert r_late.records[-1].total == 5400
