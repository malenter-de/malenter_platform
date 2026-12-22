"""Unit tests for the official population workbook reader."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from bevoelkerung.reader import (
    MunicipalityPopulation,
    PopulationTimeline,
    PopulationWorkbook,
    TimelineFigure,
    WorkbookError,
    read_timeline_csv,
    read_workbook,
)


@pytest.mark.unit
def test_read_workbook_extracts_date_basis_and_municipality_records(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """Standard layout with cover sheet, integer and string AGS, district and state subtotals."""
    wb_path = build_workbook(
        tmp_path / "report_2021.xlsx",
        quarter_label="4. Quartal 2021",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2021 nach Gemeinden und Kreisen",
        rows=[
            (9001000, "MUSTERSTADT, Kreisfreie Stadt", 4000, 4100, 8100),
            ("99051", "Musterkreis", 1000, 1050, 2050),
            ("99051001", "Altdorf", 480, 520, 1000),
            ("99051002", "Neudorf", 520, 530, 1050),
            (None, "Musterland", 5000, 5150, 10150),
        ],
    )

    result = read_workbook(wb_path)
    assert result == PopulationWorkbook(
        reference_date=date(2021, 12, 31),
        basis="Zensus 2011",
        records=(
            MunicipalityPopulation("09001000", "MUSTERSTADT, Kreisfreie Stadt", 4000, 4100, 8100),
            MunicipalityPopulation("99051001", "Altdorf", 480, 520, 1000),
            MunicipalityPopulation("99051002", "Neudorf", 520, 530, 1050),
        ),
    )


@pytest.mark.unit
def test_read_workbook_finds_sheet_and_columns_by_content_not_position(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """Renamed sheet, shifted rows/columns, single header row and reordered columns all parse."""
    wb_path = build_workbook(
        tmp_path / "reordered.xlsx",
        sheet_name="Gemeindeliste",
        include_cover=False,
        include_t2=False,
        quarter_label=None,
        basis_line="Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2024 nach Gemeinden und Kreisen",
        header_row_offset=4,
        col_offset=3,
        column_order=("total", "name", "female", "ags", "male"),
        single_header_row=True,
        rows=[
            ("99055028", "Beispielgemeinde", 500, 550, 1050),
            (1, "Musterland", 500, 550, 1050),
        ],
    )

    result = read_workbook(wb_path)
    assert result.reference_date == date(2024, 12, 31)
    assert result.basis == "Zensus 2022"
    assert result.records == (
        MunicipalityPopulation("99055028", "Beispielgemeinde", 500, 550, 1050),
    )


@pytest.mark.unit
def test_read_workbook_prefers_quarter_end_when_table_heading_has_day_typo(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """When the cover states '4. Quartal 2022' and Table 1 has '30. Dezember 2022', use 2022-12-31."""
    wb_path = build_workbook(
        tmp_path / "typo_2022.xlsx",
        quarter_label="4. Quartal 2022",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 30. Dezember 2022 nach Gemeinden und Kreisen",
        rows=[("99055028", "Beispielgemeinde", 510, 540, 1050)],
    )

    result = read_workbook(wb_path)
    assert result.reference_date == date(2022, 12, 31)
    assert result.basis == "Zensus 2022"


@pytest.mark.unit
def test_read_workbook_refuses_conflicting_quarter_and_table_date(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """Quarter declaration and table heading disagreeing on year or month must be refused."""
    wb_path = build_workbook(
        tmp_path / "conflict.xlsx",
        quarter_label="4. Quartal 2023",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2022 nach Gemeinden und Kreisen",
        rows=[("99055028", "Beispielgemeinde", 510, 540, 1050)],
    )

    with pytest.raises(WorkbookError, match=r"2023-12-31.*2022-12-31|conflict"):
        read_workbook(wb_path)


@pytest.mark.unit
def test_read_workbook_refuses_missing_municipality_sheet_naming_looked_for_headers(
    tmp_path: Path,
) -> None:
    """A workbook without an AGS/Gemeinde/Geschlecht table is refused with what was searched."""
    path = tmp_path / "no_table.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Notes"
    ws.cell(row=1, column=1, value="4. Quartal 2025")
    ws.cell(row=2, column=1, value="Zensus 2022")
    wb.save(path)
    wb.close()

    with pytest.raises(WorkbookError, match=r"AGS.*männlich.*weiblich.*insgesamt"):
        read_workbook(path)


@pytest.mark.unit
def test_read_workbook_refuses_ambiguous_multiple_matching_sheets(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """Two sheets both containing an AGS municipality table must be refused."""
    path = build_workbook(
        tmp_path / "two_tables.xlsx",
        rows=[("99055028", "Beispielgemeinde", 500, 550, 1050)],
    )
    wb = openpyxl.load_workbook(path)
    dup = wb.copy_worksheet(wb["T1_1"])
    dup.title = "T1_2"
    wb.save(path)
    wb.close()

    with pytest.raises(WorkbookError, match=r"T1_1.*T1_2"):
        read_workbook(path)


@pytest.mark.unit
def test_read_workbook_refuses_sum_mismatch_between_male_female_and_total(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """Every municipality record must satisfy male + female == total."""
    wb_path = build_workbook(
        tmp_path / "bad_sum.xlsx",
        rows=[
            ("99055001", "Gutdorf", 100, 120, 220),
            ("99055002", "Fehldorf", 100, 120, 221),
        ],
    )

    with pytest.raises(WorkbookError, match=r"99055002.*100.*120.*221"):
        read_workbook(wb_path)


@pytest.mark.unit
def test_read_workbook_refuses_missing_reference_date(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """A workbook stating neither a quarter nor a population date is refused."""
    wb_path = build_workbook(
        tmp_path / "no_date.xlsx",
        quarter_label=None,
        table_title="Tabelle 1: Bevölkerung nach Gemeinden",
        rows=[("99055028", "Beispielgemeinde", 500, 550, 1050)],
    )

    with pytest.raises(WorkbookError, match=r"reference date|Quartal"):
        read_workbook(wb_path)


@pytest.mark.unit
def test_read_workbook_refuses_missing_or_conflicting_census_basis(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """A workbook without a census statement or with two different censuses is refused."""
    no_basis = build_workbook(
        tmp_path / "no_basis.xlsx",
        basis_line=None,
        rows=[("99055028", "Beispielgemeinde", 500, 550, 1050)],
    )
    with pytest.raises(WorkbookError, match=r"Zensus"):
        read_workbook(no_basis)

    conflict = build_workbook(
        tmp_path / "two_bases.xlsx",
        basis_line="Vergleich Zensus 2011 und Zensus 2022",
        rows=[("99055028", "Beispielgemeinde", 500, 550, 1050)],
    )
    with pytest.raises(WorkbookError, match=r"Zensus 2011.*Zensus 2022"):
        read_workbook(conflict)


@pytest.mark.unit
def test_read_workbook_refuses_duplicate_ags_and_empty_tables(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """Duplicate municipality keys and tables without any 8-digit AGS are refused."""
    dup = build_workbook(
        tmp_path / "dup.xlsx",
        rows=[
            ("99055028", "Beispielgemeinde", 500, 550, 1050),
            ("99055028", "Beispielgemeinde", 500, 550, 1050),
        ],
    )
    with pytest.raises(WorkbookError, match=r"duplicate.*99055028"):
        read_workbook(dup)

    empty = build_workbook(
        tmp_path / "empty.xlsx",
        rows=[("99055", "Musterkreis", 500, 550, 1050)],
    )
    with pytest.raises(WorkbookError, match=r"no municipality records|8-digit AGS"):
        read_workbook(empty)


@pytest.mark.unit
def test_read_workbook_refuses_non_integer_or_negative_counts_and_missing_file(
    tmp_path: Path,
    build_workbook: Any,
) -> None:
    """Malformed counts, blank names and unreadable files raise WorkbookError."""
    bad_count = build_workbook(
        tmp_path / "bad_count.xlsx",
        rows=[("99055028", "Beispielgemeinde", "n/a", 550, 1050)],
    )
    with pytest.raises(WorkbookError, match=r"99055028.*männlich|male"):
        read_workbook(bad_count)

    neg_count = build_workbook(
        tmp_path / "neg_count.xlsx",
        rows=[("99055028", "Beispielgemeinde", -1, 10, 9)],
    )
    with pytest.raises(WorkbookError, match=r"99055028.*negative"):
        read_workbook(neg_count)

    blank_name = build_workbook(
        tmp_path / "blank_name.xlsx",
        rows=[("99055028", "   ", 500, 550, 1050)],
    )
    with pytest.raises(WorkbookError, match=r"99055028.*name"):
        read_workbook(blank_name)

    with pytest.raises(WorkbookError, match=r"not found"):
        read_workbook(tmp_path / "does_not_exist.xlsx")


@pytest.mark.unit
def test_read_timeline_csv_parses_three_census_eras_and_checks_age_group_sums(
    tmp_path: Path,
    build_timeline_csv: Any,
) -> None:
    """UTF-8 BOM CSV with semicolon delimiter, trailing blanks and three census intervals parses."""
    csv_path = build_timeline_csv(
        tmp_path / "770",
        area_name="Musterstadt",
        rows=[
            (2000, [180, 70, 60, 290, 220, 230], 1050),
            (2010, [160, 70, 50, 270, 210, 300], 1060),
            (2011, [155, 65, 45, 255, 220, 290], 1030),
            (2021, [150, 60, 40, 215, 270, 325], 1060),
            (2022, [145, 55, 45, 220, 270, 320], 1055),
            (2025, [140, 60, 45, 225, 260, 330], 1060),
        ],
    )

    result = read_timeline_csv(csv_path)
    assert result == PopulationTimeline(
        area_name="Musterstadt",
        figures=(
            TimelineFigure(date(2000, 12, 31), 1050, "Volkszählung 1987"),
            TimelineFigure(date(2010, 12, 31), 1060, "Volkszählung 1987"),
            TimelineFigure(date(2011, 12, 31), 1030, "Zensus 2011"),
            TimelineFigure(date(2021, 12, 31), 1060, "Zensus 2011"),
            TimelineFigure(date(2022, 12, 31), 1055, "Zensus 2022"),
            TimelineFigure(date(2025, 12, 31), 1060, "Zensus 2022"),
        ),
    )


@pytest.mark.unit
def test_read_timeline_csv_refuses_age_group_sum_mismatch_and_malformed_inputs(
    tmp_path: Path,
    build_timeline_csv: Any,
) -> None:
    """Age-group sum mismatch, duplicate year, missing footnote and missing file are refused."""
    bad_sum = build_timeline_csv(
        tmp_path / "bad_sum.csv",
        rows=[(2000, [180, 70, 60, 290, 220, 230], 1051)],
    )
    with pytest.raises(WorkbookError, match=r"2000.*1050.*1051"):
        read_timeline_csv(bad_sum)

    dup_year = build_timeline_csv(
        tmp_path / "dup.csv",
        rows=[
            (2010, [160, 70, 50, 270, 210, 300], 1060),
            (2010, [160, 70, 50, 270, 210, 300], 1060),
        ],
    )
    with pytest.raises(WorkbookError, match=r"duplicate year 2010"):
        read_timeline_csv(dup_year)

    no_footnote = build_timeline_csv(
        tmp_path / "no_fn.csv",
        rows=[(2010, [160, 70, 50, 270, 210, 300], 1060)],
        footnote="Keine Zensusangabe.",
    )
    with pytest.raises(WorkbookError, match=r"census basis footnote"):
        read_timeline_csv(no_footnote)

    uncovered = build_timeline_csv(
        tmp_path / "uncovered.csv",
        rows=[(2005, [160, 70, 50, 270, 210, 300], 1060)],
        footnote="Grundlage ist der Zensus 2011 (ab dem 31.12.2011).",
    )
    with pytest.raises(WorkbookError, match=r"2005-12-31.*not covered"):
        read_timeline_csv(uncovered)

    overlapping = build_timeline_csv(
        tmp_path / "overlap.csv",
        rows=[(2011, [160, 70, 50, 270, 210, 300], 1060)],
        footnote=(
            "Volkszählung 1987 (bis einschließlich 31.12.2011) und Zensus 2011 (ab dem 31.12.2011)."
        ),
    )
    with pytest.raises(WorkbookError, match=r"overlapping census intervals"):
        read_timeline_csv(overlapping)

    with pytest.raises(WorkbookError, match=r"not found"):
        read_timeline_csv(tmp_path / "missing_csv")


@pytest.mark.unit
def test_read_timeline_csv_refuses_blank_line_followed_by_year_rows(
    tmp_path: Path,
    build_timeline_csv: Any,
) -> None:
    """L4: a blank line inside the table must fail instead of silently dropping later years."""
    csv_path = build_timeline_csv(
        tmp_path / "split.csv",
        area_name="Musterstadt",
        rows=[
            (2017, [150, 60, 40, 215, 250, 285], 1000),
            (2018, [155, 65, 45, 220, 255, 280], 1020),
        ],
    )
    # Insert a blank line between 2017 and 2018.
    lines = csv_path.read_text(encoding="utf-8-sig").splitlines()
    idx_2018 = next(i for i, line in enumerate(lines) if line.startswith("2018;"))
    lines.insert(idx_2018, '""')
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")

    with pytest.raises(WorkbookError, match=r"2018.*blank"):
        read_timeline_csv(csv_path)


@pytest.mark.unit
def test_read_timeline_csv_refuses_missing_year_gap_in_series(
    tmp_path: Path,
    build_timeline_csv: Any,
) -> None:
    """Review 2 M1: a missing calendar year inside the series must fail instead of leaving a gap."""
    csv_path = build_timeline_csv(
        tmp_path / "gap.csv",
        area_name="Musterstadt",
        rows=[
            (2011, [155, 65, 45, 255, 220, 290], 1030),
            (2013, [150, 60, 40, 250, 225, 300], 1025),
        ],
    )
    with pytest.raises(WorkbookError, match=r"2012"):
        read_timeline_csv(csv_path)
