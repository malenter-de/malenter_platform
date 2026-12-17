"""System tests against the archived official population workbooks.

Reads the directory pointed to by ``POPULATION_ARCHIVE`` and skips cleanly when
the environment variable is unset.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from bevoelkerung.reader import read_workbook

EXPECTED_TARGET_AGS = "01055028"
EXPECTED_ARCHIVE_FIGURES: dict[date, tuple[int, str]] = {
    date(2018, 12, 31): (10773, "Zensus 2011"),
    date(2019, 12, 31): (10864, "Zensus 2011"),
    date(2020, 12, 31): (10895, "Zensus 2011"),
    date(2021, 12, 31): (10851, "Zensus 2011"),
    date(2022, 12, 31): (10836, "Zensus 2022"),
    date(2023, 12, 31): (10881, "Zensus 2022"),
    date(2024, 12, 31): (10858, "Zensus 2022"),
    date(2025, 12, 31): (10842, "Zensus 2022"),
}


@pytest.mark.system
@pytest.mark.timeout(30)
def test_archive_workbooks_parse_all_eight_years_and_match_expected_figures(
    population_archive: Path,
) -> None:
    """Every archived A I 2 workbook (2018-2025) parses cleanly and yields the expected figures."""
    xlsx_files = sorted(population_archive.glob("*-12-31/*.xlsx"))
    assert len(xlsx_files) == 8, (
        f"Expected 8 workbooks under {population_archive}, found {len(xlsx_files)}"
    )

    observed: dict[date, tuple[int, str]] = {}
    for xlsx_path in xlsx_files:
        wb = read_workbook(xlsx_path)
        assert len(wb.records) > 1000
        matches = [rec for rec in wb.records if rec.ags == EXPECTED_TARGET_AGS]
        assert len(matches) == 1, f"{xlsx_path.name}: expected 1 match for {EXPECTED_TARGET_AGS}"
        observed[wb.reference_date] = (matches[0].total, wb.basis)

    assert observed == EXPECTED_ARCHIVE_FIGURES
