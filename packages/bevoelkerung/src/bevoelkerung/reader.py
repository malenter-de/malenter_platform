"""Read official municipal population workbooks (Statistischer Bericht A I 2).

Finds the municipality sheet and its columns strictly by cell content rather
than by sheet name or fixed row/column positions, extracts the reference date
and census continuation basis, and checks ``male + female == total`` on every
municipality record. Knows no municipality.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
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


class WorkbookError(ValueError):
    """Raised when a population workbook cannot be read or fails validation."""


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
