"""Read official municipal population workbooks (Statistischer Bericht A I 2)
and regional-database population time-series CSV exports.

Finds sheets and columns strictly by cell content rather than fixed positions,
extracts reference dates and census continuation bases from the file's own
headings and footnotes, and verifies internal totals (``male + female == total``
for workbooks; sum of age groups ``== total`` for time-series CSVs). Knows no
municipality.
"""

from __future__ import annotations

import csv
import itertools
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import openpyxl

# German month names as printed in official German statistical report headings.
_GERMAN_MONTHS: dict[str, int] = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "maerz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}

# Quarter-end calendar dates (month, day) for German quarterly population reports.
_QUARTER_ENDS: dict[int, tuple[int, int]] = {
    1: (3, 31),
    2: (6, 30),
    3: (9, 30),
    4: (12, 31),
}

# Patterns matching German text in official statistical workbooks.
_QUARTER_RE = re.compile(r"\b([1-4])\.\s*Quartal\s+(\d{4})\b", re.IGNORECASE)
_CENSUS_RE = re.compile(r"\bZensus\s+(\d{4})\b", re.IGNORECASE)
_TITLE_WORD_DATE_RE = re.compile(
    r"(?:Bevölkerung\s+am|Stand(?:\s+am)?[:\s]+)\s*(\d{1,2})\.\s*([A-Za-zÄÖÜäöüß]+)\s+(\d{4})\b",
    re.IGNORECASE,
)
_TITLE_NUMERIC_DATE_RE = re.compile(
    r"(?:Bevölkerung\s+am|Stand(?:\s+am)?[:\s]+)\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\b",
    re.IGNORECASE,
)

_HEADER_SCAN_LIMIT = 30
_MALE_HEADERS = frozenset({"männlich", "maennlich"})
_FEMALE_HEADERS = frozenset({"weiblich"})
_TOTAL_HEADERS = frozenset({"insgesamt", "gesamt"})
_CSV_YEAR_HEADER = "zeit"
_CSV_COUNT_HEADER = "anzahl"

# Patterns matching German text in regional-database population time-series CSV exports.
_CSV_SERIES_AREA_RE = re.compile(r"^Zeitreihe\s+für\s+(.+?)\s*$", re.IGNORECASE)
_CSV_TITLE_AREA_DATE_RE = re.compile(
    r"\bin\s+(.+?)\s+am\s+(\d{1,2})\.(\d{1,2})\.\s*$",
    re.IGNORECASE,
)
_CSV_DAY_MONTH_RE = re.compile(r"\bam\s+(\d{1,2})\.(\d{1,2})\.", re.IGNORECASE)
_CSV_CENSUS_CLAUSE_RE = re.compile(
    r"\b(Volkszählung|Zensus)\s+(\d{4})\s*\(([^)]+)\)",
    re.IGNORECASE,
)
_CSV_UNTIL_INCL_RE = re.compile(
    r"bis\s+einschließlich\s+(\d{1,2})\.(\d{1,2})\.(\d{4})",
    re.IGNORECASE,
)
_CSV_FROM_DATE_RE = re.compile(
    r"ab(?:\s+dem)?\s+(\d{1,2})\.(\d{1,2})\.(\d{4})",
    re.IGNORECASE,
)
_CSV_RANGE_DATE_RE = re.compile(
    r"(\d{1,2})\.(\d{1,2})\.(\d{4})\s+bis(?:\s+einschließlich)?\s+(\d{1,2})\.(\d{1,2})\.(\d{4})",
    re.IGNORECASE,
)


class WorkbookError(ValueError):
    """Raised when a population workbook or time-series CSV cannot be read or fails validation."""


@dataclass(frozen=True)
class MunicipalityPopulation:
    """One municipality's population counts from an official statistics workbook."""

    ags: str
    name: str
    male: int
    female: int
    total: int


@dataclass(frozen=True)
class PopulationWorkbook:
    """Parsed population report from one workbook."""

    reference_date: date
    basis: str
    records: tuple[MunicipalityPopulation, ...]


@dataclass(frozen=True)
class TimelineFigure:
    """One reference date's total residents and census basis from a time-series CSV."""

    reference_date: date
    residents: int
    basis: str


@dataclass(frozen=True)
class PopulationTimeline:
    """Parsed multi-year municipal population series from a regional-database CSV."""

    area_name: str
    figures: tuple[TimelineFigure, ...]
    source_name: str | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class _TableHeader:
    sheet_name: str
    header_top_row: int  # 0-based index of the first header row
    header_bottom_row: int  # 0-based index of the last header row
    ags_col: int
    name_col: int
    male_col: int
    female_col: int
    total_col: int


def _norm_cell(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).casefold()


def _find_header_in_rows(
    sheet_name: str,
    rows: Sequence[tuple[Any, ...]],
) -> _TableHeader | None:
    """Locate the municipality table header by cell content within the leading rows."""
    limit = min(len(rows), _HEADER_SCAN_LIMIT)
    for row_idx in range(limit):
        row = rows[row_idx]
        ags_col: int | None = None
        name_col: int | None = None
        for col_idx, cell in enumerate(row):
            norm = _norm_cell(cell)
            if norm == "ags" and ags_col is None:
                ags_col = col_idx
            elif "gemeinde" in norm and name_col is None:
                name_col = col_idx
        if ags_col is None or name_col is None:
            continue

        # The male/female/total labels stand either on the same header row or on the
        # immediately following subheader row (under a merged "Geschlecht" heading).
        candidate_rows = [row_idx]
        if row_idx + 1 < len(rows):
            candidate_rows.append(row_idx + 1)

        male_col: int | None = None
        female_col: int | None = None
        total_col: int | None = None
        bottom_row = row_idx
        for sub_idx in candidate_rows:
            for col_idx, cell in enumerate(rows[sub_idx]):
                norm = _norm_cell(cell)
                if norm in _MALE_HEADERS and male_col is None:
                    male_col = col_idx
                    bottom_row = max(bottom_row, sub_idx)
                elif norm in _FEMALE_HEADERS and female_col is None:
                    female_col = col_idx
                    bottom_row = max(bottom_row, sub_idx)
                elif norm in _TOTAL_HEADERS and total_col is None:
                    total_col = col_idx
                    bottom_row = max(bottom_row, sub_idx)

        if male_col is not None and female_col is not None and total_col is not None:
            return _TableHeader(
                sheet_name=sheet_name,
                header_top_row=row_idx,
                header_bottom_row=bottom_row,
                ags_col=ags_col,
                name_col=name_col,
                male_col=male_col,
                female_col=female_col,
                total_col=total_col,
            )
    return None


def _extract_quarter_dates(texts: Sequence[str]) -> set[date]:
    found: set[date] = set()
    for text in texts:
        for match in _QUARTER_RE.finditer(text):
            quarter = int(match.group(1))
            year = int(match.group(2))
            month, day = _QUARTER_ENDS[quarter]
            found.add(date(year, month, day))
    return found


def _extract_title_dates(texts: Sequence[str], path: Path) -> set[date]:
    found: set[date] = set()
    for text in texts:
        for match in _TITLE_WORD_DATE_RE.finditer(text):
            day = int(match.group(1))
            month_word = match.group(2).casefold()
            year = int(match.group(3))
            month = _GERMAN_MONTHS.get(month_word)
            if month is None:
                continue
            try:
                found.add(date(year, month, day))
            except ValueError as exc:
                msg = f"{path}: invalid reference date in heading {text!r}: {exc}"
                raise WorkbookError(msg) from exc
        for match in _TITLE_NUMERIC_DATE_RE.finditer(text):
            day = int(match.group(1))
            month = int(match.group(2))
            year = int(match.group(3))
            try:
                found.add(date(year, month, day))
            except ValueError as exc:
                msg = f"{path}: invalid reference date in heading {text!r}: {exc}"
                raise WorkbookError(msg) from exc
    return found


def _extract_basis(texts: Sequence[str], path: Path) -> str:
    found: set[str] = set()
    for text in texts:
        for match in _CENSUS_RE.finditer(text):
            found.add(f"Zensus {match.group(1)}")
    if not found:
        msg = (
            f"{path}: could not find census basis statement (looked for 'Zensus <year>', "
            "for example 'Zensus 2011' or 'Zensus 2022')"
        )
        raise WorkbookError(msg)
    if len(found) > 1:
        listed = ", ".join(sorted(found))
        msg = f"{path}: conflicting census basis statements found: {listed}"
        raise WorkbookError(msg)
    return next(iter(found))


def _resolve_reference_date(
    quarter_dates: set[date],
    title_dates: set[date],
    path: Path,
) -> date:
    if len(quarter_dates) > 1:
        listed = ", ".join(d.isoformat() for d in sorted(quarter_dates))
        msg = f"{path}: conflicting quarter declarations found: {listed}"
        raise WorkbookError(msg)
    if len(title_dates) > 1:
        listed = ", ".join(d.isoformat() for d in sorted(title_dates))
        msg = f"{path}: conflicting reference dates found in table heading: {listed}"
        raise WorkbookError(msg)

    quarter_date = next(iter(quarter_dates), None)
    title_date = next(iter(title_dates), None)

    if quarter_date is not None and title_date is not None:
        if (title_date.year, title_date.month) != (quarter_date.year, quarter_date.month):
            msg = (
                f"{path}: reference date conflict between quarter declaration "
                f"({quarter_date.isoformat()}) and table heading ({title_date.isoformat()})"
            )
            raise WorkbookError(msg)
        # The official 2022 report (4. Quartal 2022) prints a day typo ("30. Dezember 2022")
        # in Table 1's heading while the cover sheet states "4. Quartal 2022" and Table 2
        # states "31. Dezember 2022". When year and month match, the quarter end date rules.
        return quarter_date
    if title_date is not None:
        return title_date
    if quarter_date is not None:
        return quarter_date

    msg = (
        f"{path}: could not find reference date (looked for a quarter declaration like "
        "'4. Quartal YYYY' or a heading like 'Bevölkerung am 31. Dezember YYYY')"
    )
    raise WorkbookError(msg)


def _parse_ags(value: Any) -> str | None:
    """Return an 8-digit municipality AGS, or ``None`` for non-municipality rows."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        # German AGS keys start with federal state codes 01..16; Excel drops the
        # leading zero for states 01..09 when stored numerically (7 digits).
        if 1_000_000 <= value <= 99_999_999:
            return f"{value:08d}"
        return None
    if isinstance(value, float):
        if value.is_integer():
            as_int = int(value)
            if 1_000_000 <= as_int <= 99_999_999:
                return f"{as_int:08d}"
        return None
    if isinstance(value, str):
        text = value.strip()
        if len(text) == 8 and text.isascii() and text.isdigit():
            return text
        return None
    return None


def _parse_count(value: Any, *, path: Path, row_number: int, ags: str, column_label: str) -> int:
    if isinstance(value, bool):
        msg = f"{path}: row {row_number} ({ags}): {column_label} must be an integer, got {value!r}"
        raise WorkbookError(msg)
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, float) and value.is_integer():
        parsed = int(value)
    else:
        msg = f"{path}: row {row_number} ({ags}): {column_label} must be an integer, got {value!r}"
        raise WorkbookError(msg)
    if parsed < 0:
        msg = f"{path}: row {row_number} ({ags}): {column_label} cannot be negative ({parsed})"
        raise WorkbookError(msg)
    return parsed


def _cell_at(row: tuple[Any, ...], index: int) -> Any:
    return row[index] if index < len(row) else None


def read_workbook(path: Path) -> PopulationWorkbook:
    """Read an official population workbook and validate every municipality row.

    Args:
        path: Path to the ``.xlsx`` workbook on disk.

    Returns:
        A :class:`PopulationWorkbook` with the reference date, census basis and
        every municipality record found.

    Raises:
        WorkbookError: If the file cannot be opened, no unique municipality
            table sheet or required columns can be identified, the reference
            date or census basis is missing or conflicting, or any municipality
            record fails validation (including ``male + female == total``).
    """
    if not path.is_file():
        msg = f"Population workbook not found: {path}"
        raise WorkbookError(msg)

    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:
        msg = f"Failed to open population workbook {path}: {exc}"
        raise WorkbookError(msg) from exc

    try:
        sheet_names = list(wb.sheetnames)
        leading_by_sheet: dict[str, list[tuple[Any, ...]]] = {}
        matches: list[_TableHeader] = []

        for sheet_name in sheet_names:
            ws = wb[sheet_name]
            leading = list(ws.iter_rows(min_row=1, max_row=_HEADER_SCAN_LIMIT, values_only=True))
            leading_by_sheet[sheet_name] = leading
            header = _find_header_in_rows(sheet_name, leading)
            if header is not None:
                matches.append(header)

        if not matches:
            sheets_str = ", ".join(sheet_names) if sheet_names else "<none>"
            msg = (
                f"{path}: could not find a municipality table sheet (looked for columns "
                "'AGS', a 'Gemeinde' name column, and 'männlich' / 'weiblich' / 'insgesamt'; "
                f"inspected sheets: {sheets_str})"
            )
            raise WorkbookError(msg)
        if len(matches) > 1:
            names = ", ".join(m.sheet_name for m in matches)
            msg = f"{path}: found multiple municipality table sheets: {names}"
            raise WorkbookError(msg)

        header = matches[0]
        data_ws = wb[header.sheet_name]
        data_rows = list(data_ws.iter_rows(values_only=True))

        # Collect text cells from non-data sheets and rows above the table header
        # for quarter and census statements, plus rows above the header for the title date.
        metadata_texts: list[str] = []
        title_texts: list[str] = []

        for sheet_name in sheet_names:
            if sheet_name == header.sheet_name:
                for row in data_rows[: header.header_top_row]:
                    for cell in row:
                        if isinstance(cell, str) and cell.strip():
                            text = cell.strip()
                            metadata_texts.append(text)
                            title_texts.append(text)
            else:
                ws = wb[sheet_name]
                for row in ws.iter_rows(min_row=1, max_row=_HEADER_SCAN_LIMIT, values_only=True):
                    for cell in row:
                        if isinstance(cell, str) and cell.strip():
                            metadata_texts.append(cell.strip())
    finally:
        wb.close()

    quarter_dates = _extract_quarter_dates(metadata_texts)
    title_dates = _extract_title_dates(title_texts, path)
    reference_date = _resolve_reference_date(quarter_dates, title_dates, path)
    basis = _extract_basis(metadata_texts, path)

    records: list[MunicipalityPopulation] = []
    seen_ags: dict[str, int] = {}

    for row_idx in range(header.header_bottom_row + 1, len(data_rows)):
        row = data_rows[row_idx]
        row_number = row_idx + 1
        ags = _parse_ags(_cell_at(row, header.ags_col))
        if ags is None:
            continue

        if ags in seen_ags:
            msg = (
                f"{path}: duplicate municipality AGS {ags} on row {row_number} "
                f"(first seen on row {seen_ags[ags]})"
            )
            raise WorkbookError(msg)
        seen_ags[ags] = row_number

        raw_name = _cell_at(row, header.name_col)
        if not isinstance(raw_name, str) or not raw_name.strip():
            msg = f"{path}: row {row_number} ({ags}): missing municipality name"
            raise WorkbookError(msg)
        name = raw_name.strip()

        male = _parse_count(
            _cell_at(row, header.male_col),
            path=path,
            row_number=row_number,
            ags=ags,
            column_label="male ('männlich')",
        )
        female = _parse_count(
            _cell_at(row, header.female_col),
            path=path,
            row_number=row_number,
            ags=ags,
            column_label="female ('weiblich')",
        )
        total = _parse_count(
            _cell_at(row, header.total_col),
            path=path,
            row_number=row_number,
            ags=ags,
            column_label="total ('insgesamt')",
        )

        if male + female != total:
            msg = (
                f"{path}: row {row_number} ({ags}, {name}): male ({male}) + female ({female}) "
                f"= {male + female}, expected total {total}"
            )
            raise WorkbookError(msg)

        records.append(
            MunicipalityPopulation(
                ags=ags,
                name=name,
                male=male,
                female=female,
                total=total,
            )
        )

    if not records:
        msg = (
            f"{path}: sheet {header.sheet_name!r} contained no municipality records "
            "(looked for 8-digit AGS keys below the header row)"
        )
        raise WorkbookError(msg)

    return PopulationWorkbook(
        reference_date=reference_date,
        basis=basis,
        records=tuple(records),
    )


@dataclass(frozen=True)
class _CsvHeader:
    group_row: int
    sub_row: int
    year_col: int
    total_col: int
    age_group_cols: tuple[int, ...]


@dataclass(frozen=True)
class _CensusRule:
    basis: str
    start: date | None
    end: date | None


def _is_blank_csv_row(row: Sequence[str]) -> bool:
    return all(not cell.strip() for cell in row)


def _find_csv_header(rows: Sequence[list[str]], path: Path) -> _CsvHeader:
    """Locate the time-series CSV table header by cell content."""
    matches: list[_CsvHeader] = []
    for sub_idx in range(1, len(rows)):
        sub_row = rows[sub_idx]
        if not sub_row:
            continue
        year_col: int | None = None
        for col_idx, cell in enumerate(sub_row):
            if _norm_cell(cell) == _CSV_YEAR_HEADER:
                year_col = col_idx
                break
        if year_col is None:
            continue

        group_idx = sub_idx - 1
        group_row = rows[group_idx]
        total_cols: list[int] = []
        for col_idx, cell in enumerate(group_row):
            if _norm_cell(cell) in _TOTAL_HEADERS:
                total_cols.append(col_idx)
        if not total_cols:
            continue
        if len(total_cols) > 1:
            msg = f"{path}: ambiguous total columns on header row {group_idx + 1}"
            raise WorkbookError(msg)
        total_col = total_cols[0]
        if total_col >= len(sub_row) or _norm_cell(sub_row[total_col]) != _CSV_COUNT_HEADER:
            continue

        age_cols: list[int] = []
        for col_idx, cell in enumerate(group_row):
            if col_idx in {year_col, total_col}:
                continue
            if not cell.strip():
                continue
            if col_idx < len(sub_row) and _norm_cell(sub_row[col_idx]) == _CSV_COUNT_HEADER:
                age_cols.append(col_idx)

        matches.append(
            _CsvHeader(
                group_row=group_idx,
                sub_row=sub_idx,
                year_col=year_col,
                total_col=total_col,
                age_group_cols=tuple(age_cols),
            )
        )

    if not matches:
        msg = (
            f"{path}: could not find a population time-series table header "
            "(looked for a 'Zeit' / 'Anzahl' row below an 'Insgesamt' group header)"
        )
        raise WorkbookError(msg)
    if len(matches) > 1:
        msg = f"{path}: found multiple population time-series table headers"
        raise WorkbookError(msg)
    return matches[0]


def _extract_csv_area_and_day_month(
    leading_rows: Sequence[Sequence[str]],
    path: Path,
) -> tuple[str, tuple[int, int]]:
    area_names: list[str] = []
    day_months: set[tuple[int, int]] = set()

    for row in leading_rows:
        for cell in row:
            text = cell.strip()
            if not text:
                continue
            series_match = _CSV_SERIES_AREA_RE.match(text)
            if series_match:
                area_names.append(series_match.group(1).strip())
            title_match = _CSV_TITLE_AREA_DATE_RE.search(text)
            if title_match:
                area_names.append(title_match.group(1).strip())
            for dm_match in _CSV_DAY_MONTH_RE.finditer(text):
                day = int(dm_match.group(1))
                month = int(dm_match.group(2))
                try:
                    # Validate calendar day/month against a non-leap year (leap day handled below).
                    date(2000, month, day)
                except ValueError as exc:
                    msg = f"{path}: invalid reference day/month {day}.{month}. in {text!r}: {exc}"
                    raise WorkbookError(msg) from exc
                day_months.add((month, day))

    if not area_names:
        msg = (
            f"{path}: could not find municipality name in CSV header "
            "(looked for 'Zeitreihe für <name>' or '... in <name> am DD.MM.')"
        )
        raise WorkbookError(msg)
    folded = {name.casefold() for name in area_names}
    if len(folded) > 1:
        listed = ", ".join(dict.fromkeys(area_names))
        msg = f"{path}: conflicting municipality names in CSV header: {listed}"
        raise WorkbookError(msg)
    area_name = area_names[0]

    if not day_months:
        msg = (
            f"{path}: could not find reference day/month in CSV header "
            "(looked for 'am DD.MM.', for example 'am 31.12.')"
        )
        raise WorkbookError(msg)
    if len(day_months) > 1:
        listed = ", ".join(f"{d:02d}.{m:02d}." for m, d in sorted(day_months))
        msg = f"{path}: conflicting reference day/month values in CSV header: {listed}"
        raise WorkbookError(msg)
    return area_name, next(iter(day_months))


def _canonical_census_label(kind: str, year: str) -> str:
    canonical_kind = "Volkszählung" if kind.casefold() == "volkszählung" else "Zensus"
    return f"{canonical_kind} {year}"


def _parse_dmy(day_s: str, month_s: str, year_s: str, path: Path, context: str) -> date:
    try:
        return date(int(year_s), int(month_s), int(day_s))
    except ValueError as exc:
        msg = f"{path}: invalid date in census footnote ({context!r}): {exc}"
        raise WorkbookError(msg) from exc


def _extract_csv_census_rules(
    footer_rows: Sequence[Sequence[str]],
    path: Path,
) -> tuple[_CensusRule, ...]:
    raw_rules: list[_CensusRule] = []
    for row in footer_rows:
        for cell in row:
            text = cell.strip()
            if not text:
                continue
            for match in _CSV_CENSUS_CLAUSE_RE.finditer(text):
                basis = _canonical_census_label(match.group(1), match.group(2))
                clause = match.group(3).strip()

                range_match = _CSV_RANGE_DATE_RE.search(clause)
                until_match = _CSV_UNTIL_INCL_RE.search(clause)
                from_match = _CSV_FROM_DATE_RE.search(clause)

                if range_match:
                    start = _parse_dmy(
                        range_match.group(1),
                        range_match.group(2),
                        range_match.group(3),
                        path,
                        clause,
                    )
                    end = _parse_dmy(
                        range_match.group(4),
                        range_match.group(5),
                        range_match.group(6),
                        path,
                        clause,
                    )
                    if end < start:
                        msg = (
                            f"{path}: census interval for {basis!r} ends before it starts "
                            f"({start.isoformat()}..{end.isoformat()})"
                        )
                        raise WorkbookError(msg)
                    raw_rules.append(_CensusRule(basis=basis, start=start, end=end))
                elif until_match:
                    end = _parse_dmy(
                        until_match.group(1),
                        until_match.group(2),
                        until_match.group(3),
                        path,
                        clause,
                    )
                    raw_rules.append(_CensusRule(basis=basis, start=None, end=end))
                elif from_match:
                    start = _parse_dmy(
                        from_match.group(1),
                        from_match.group(2),
                        from_match.group(3),
                        path,
                        clause,
                    )
                    raw_rules.append(_CensusRule(basis=basis, start=start, end=None))
                else:
                    msg = (
                        f"{path}: could not parse date range {clause!r} for census {basis!r} "
                        "(expected 'bis einschließlich DD.MM.YYYY' or 'ab dem DD.MM.YYYY')"
                    )
                    raise WorkbookError(msg)

    if not raw_rules:
        msg = (
            f"{path}: could not find census basis footnote "
            "(looked for 'Volkszählung <year> (...)' or 'Zensus <year> (...)')"
        )
        raise WorkbookError(msg)

    # Resolve open-ended 'ab dem <start>' clauses into consecutive non-overlapping spans.
    open_from = sorted(
        (r for r in raw_rules if r.start is not None and r.end is None),
        key=lambda r: r.start or date.min,
    )
    resolved: list[_CensusRule] = [r for r in raw_rules if r.end is not None]

    for idx, rule in enumerate(open_from):
        assert rule.start is not None
        if idx + 1 < len(open_from):
            next_start = open_from[idx + 1].start
            assert next_start is not None
            if next_start <= rule.start:
                msg = (
                    f"{path}: conflicting census start dates for {rule.basis!r} and "
                    f"{open_from[idx + 1].basis!r} ({rule.start.isoformat()})"
                )
                raise WorkbookError(msg)
            resolved.append(
                _CensusRule(
                    basis=rule.basis,
                    start=rule.start,
                    end=next_start - timedelta(days=1),
                )
            )
        else:
            resolved.append(rule)

    # Verify no two resolved rules overlap.
    ordered = sorted(
        resolved,
        key=lambda r: (r.start or date.min, r.end or date.max),
    )
    for prev, curr in itertools.pairwise(ordered):
        prev_end = prev.end or date.max
        curr_start = curr.start or date.min
        if prev_end >= curr_start:
            msg = (
                f"{path}: overlapping census intervals for {prev.basis!r} and {curr.basis!r} "
                f"around {curr_start.isoformat()}"
            )
            raise WorkbookError(msg)
    return tuple(ordered)


def _basis_for_date(ref_date: date, rules: Sequence[_CensusRule], path: Path) -> str:
    matches = [
        rule.basis
        for rule in rules
        if (rule.start is None or ref_date >= rule.start)
        and (rule.end is None or ref_date <= rule.end)
    ]
    if not matches:
        msg = (
            f"{path}: reference date {ref_date.isoformat()} is not covered by any census "
            "basis statement in the CSV footnote"
        )
        raise WorkbookError(msg)
    if len(matches) > 1:
        listed = ", ".join(matches)
        msg = (
            f"{path}: reference date {ref_date.isoformat()} matched multiple census bases: {listed}"
        )
        raise WorkbookError(msg)
    return matches[0]


def _parse_csv_int(raw: str, *, path: Path, row_number: int, label: str) -> int:
    text = raw.strip()
    if not text or not text.isascii() or not text.isdigit():
        msg = f"{path}: row {row_number}: {label} must be a non-negative integer, got {raw!r}"
        raise WorkbookError(msg)
    return int(text)


def read_timeline_csv(path: Path) -> PopulationTimeline:
    """Read an official regional-database population time-series CSV and validate totals and censuses.

    Reads UTF-8 (with optional BOM), semicolon-delimited exports whose header
    identifies the municipality and reference day/month, whose table lists
    calendar years and counts (optionally broken down by age groups whose sum is
    checked against ``Insgesamt``), and whose footnote states the census
    continuation basis for every period.

    Args:
        path: Path to the CSV file on disk.

    Returns:
        A :class:`PopulationTimeline` with the area name and figures ordered by
        reference date ascending.

    Raises:
        WorkbookError: If the file cannot be read, its header, counts, internal
            age-group sums or census basis footnotes are missing, inconsistent
            or invalid.
    """
    if not path.is_file():
        msg = f"Population time-series CSV not found: {path}"
        raise WorkbookError(msg)

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle, delimiter=";"))
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        msg = f"Failed to read population time-series CSV {path}: {exc}"
        raise WorkbookError(msg) from exc

    header = _find_csv_header(rows, path)
    area_name, (ref_month, ref_day) = _extract_csv_area_and_day_month(
        rows[: header.group_row], path
    )

    data_end_idx = len(rows)
    parsed_entries: list[tuple[date, int]] = []
    seen_years: dict[int, int] = {}

    for row_idx in range(header.sub_row + 1, len(rows)):
        row = rows[row_idx]
        row_number = row_idx + 1
        if _is_blank_csv_row(row):
            data_end_idx = row_idx + 1
            break

        raw_year = row[header.year_col].strip() if header.year_col < len(row) else ""
        if len(raw_year) != 4 or not raw_year.isascii() or not raw_year.isdigit():
            msg = f"{path}: row {row_number}: expected 4-digit year in 'Zeit', got {raw_year!r}"
            raise WorkbookError(msg)
        year = int(raw_year)
        if year in seen_years:
            msg = (
                f"{path}: duplicate year {year} on row {row_number} "
                f"(first seen on row {seen_years[year]})"
            )
            raise WorkbookError(msg)
        seen_years[year] = row_number

        try:
            ref_date = date(year, ref_month, ref_day)
        except ValueError as exc:
            msg = f"{path}: row {row_number}: invalid reference date {year}-{ref_month:02d}-{ref_day:02d}: {exc}"
            raise WorkbookError(msg) from exc

        raw_total = row[header.total_col] if header.total_col < len(row) else ""
        total = _parse_csv_int(
            raw_total,
            path=path,
            row_number=row_number,
            label=f"total ({year})",
        )

        if header.age_group_cols:
            group_sum = 0
            for col_idx in header.age_group_cols:
                raw_group = row[col_idx] if col_idx < len(row) else ""
                group_sum += _parse_csv_int(
                    raw_group,
                    path=path,
                    row_number=row_number,
                    label=f"age group column {col_idx + 1} ({year})",
                )
            if group_sum != total:
                msg = (
                    f"{path}: row {row_number} ({year}): sum of age groups ({group_sum}) "
                    f"does not equal total ({total})"
                )
                raise WorkbookError(msg)

        parsed_entries.append((ref_date, total))

    if not parsed_entries:
        msg = f"{path}: population time-series table contained no yearly records"
        raise WorkbookError(msg)

    years_sorted = sorted(seen_years)
    missing_years = [y for y in range(years_sorted[0], years_sorted[-1] + 1) if y not in seen_years]
    if missing_years:
        listed = ", ".join(str(y) for y in missing_years)
        msg = (
            f"{path}: population time-series has missing year(s) between "
            f"{years_sorted[0]} and {years_sorted[-1]}: {listed}"
        )
        raise WorkbookError(msg)

    footer_rows = rows[data_end_idx:]
    for offset, footer_row in enumerate(footer_rows):
        if _is_blank_csv_row(footer_row):
            continue
        raw_cell = footer_row[header.year_col].strip() if header.year_col < len(footer_row) else ""
        if len(raw_cell) == 4 and raw_cell.isascii() and raw_cell.isdigit():
            row_number = data_end_idx + offset + 1
            msg = (
                f"{path}: row {row_number}: unexpected yearly data row for {raw_cell} "
                "after a blank line in the time-series table"
            )
            raise WorkbookError(msg)

    census_rules = _extract_csv_census_rules(footer_rows, path)
    figures = tuple(
        TimelineFigure(
            reference_date=ref_date,
            residents=total,
            basis=_basis_for_date(ref_date, census_rules, path),
        )
        for ref_date, total in sorted(parsed_entries, key=lambda item: item[0])
    )
    return PopulationTimeline(area_name=area_name, figures=figures, source_name=path.name)
