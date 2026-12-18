"""Read Wegweiser Kommune finance CSV exports (Bertelsmann Stiftung).

Parses Latin-1 semicolon-delimited exports with a header block naming the
municipality, multiline year column headers, German number formatting
(thousands dot, decimal comma) and ``k.A.`` for missing values. Maps every row
label strictly through :mod:`finanzstatistik.indicators`, refusing any unknown
indicator row. Knows no municipality.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from finanzstatistik.indicators import (
    IndicatorUnit,
    UnknownIndicatorError,
    lookup_wegweiser_indicator,
)

_YEAR_RE = re.compile(r"^(19\d{2}|20\d{2}|21\d{2})$")
_GERMAN_NUMBER_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?$")
_HEADER_SCAN_LIMIT = 15
# German topic heading printed on line 1 of Wegweiser Kommune finance exports.
_TOPIC_HEADINGS = frozenset({"finanzen"})


class WegweiserError(ValueError):
    """Raised when a Wegweiser Kommune CSV export cannot be read or fails validation."""


@dataclass(frozen=True)
class WegweiserObservation:
    """One indicator figure for one fiscal year from a Wegweiser Kommune export."""

    indicator: str
    unit: IndicatorUnit
    fiscal_year: int
    value: Decimal | None


@dataclass(frozen=True)
class WegweiserExport:
    """Parsed Wegweiser Kommune finance export for one municipality."""

    municipality: str
    years: tuple[int, ...]
    records: tuple[WegweiserObservation, ...]


def _parse_german_decimal(
    raw: str,
    *,
    path: Path,
    row_number: int,
    indicator_label: str,
    fiscal_year: int,
) -> Decimal | None:
    text = raw.strip()
    if text.casefold() == "k.a.":
        return None
    if not _GERMAN_NUMBER_RE.fullmatch(text):
        msg = (
            f"{path}: row {row_number} ({indicator_label!r}, year {fiscal_year}): "
            f"invalid German number {raw!r}"
        )
        raise WegweiserError(msg)
    normalised = text.replace(".", "").replace(",", ".")
    try:
        return Decimal(normalised)
    except InvalidOperation as exc:
        msg = (
            f"{path}: row {row_number} ({indicator_label!r}, year {fiscal_year}): "
            f"could not parse decimal {raw!r}"
        )
        raise WegweiserError(msg) from exc


def _parse_year_headers(
    header_cells: list[str],
    *,
    path: Path,
) -> tuple[int, ...]:
    if not header_cells:
        msg = f"{path}: 'Indikatoren' header row has no year columns"
        raise WegweiserError(msg)

    years: list[int] = []
    seen_years: set[int] = set()
    column_municipalities: set[str] = set()

    for idx, cell in enumerate(header_cells, start=2):
        parts = [line.strip() for line in cell.splitlines() if line.strip()]
        if not parts or not _YEAR_RE.fullmatch(parts[0]):
            msg = (
                f"{path}: column {idx} header {cell!r} does not start with a 4-digit year "
                "(expected '<YYYY>' or '<YYYY>\\n<municipality>')"
            )
            raise WegweiserError(msg)
        year = int(parts[0])
        if year in seen_years:
            msg = f"{path}: duplicate year {year} in 'Indikatoren' header row"
            raise WegweiserError(msg)
        seen_years.add(year)
        years.append(year)
        if len(parts) > 1:
            column_municipalities.add(" ".join(parts[1:]))

    if len(column_municipalities) > 1:
        listed = ", ".join(sorted(column_municipalities))
        msg = f"{path}: header columns reference multiple municipalities: {listed}"
        raise WegweiserError(msg)

    return tuple(years)


def read_wegweiser_csv(path: Path) -> WegweiserExport:
    """Read a Wegweiser Kommune Latin-1 semicolon-delimited finance CSV export.

    Args:
        path: Path to the ``.csv`` file on disk.

    Returns:
        A :class:`WegweiserExport` with the municipality name from the header
        block, the years from the column header row, and one
        :class:`WegweiserObservation` per indicator and year (``value=None`` for
        ``k.A.``).

    Raises:
        WegweiserError: If the file is missing, unreadable, lacks the expected
            municipality or ``Indikatoren`` header, references multiple
            municipalities, or contains malformed values.
        UnknownIndicatorError: If any data row names an indicator absent from
            :mod:`finanzstatistik.indicators`.
    """
    if not path.is_file():
        msg = f"Wegweiser CSV file not found: {path}"
        raise WegweiserError(msg)

    try:
        with path.open("r", encoding="latin-1", newline="") as handle:
            rows = list(csv.reader(handle, delimiter=";"))
    except (OSError, csv.Error) as exc:
        msg = f"Failed to read Wegweiser CSV {path}: {exc}"
        raise WegweiserError(msg) from exc

    header_idx: int | None = None
    for idx in range(min(len(rows), _HEADER_SCAN_LIMIT)):
        row = rows[idx]
        if row and row[0].strip().casefold() == "indikatoren":
            header_idx = idx
            break

    if header_idx is None:
        msg = (
            f"{path}: could not find 'Indikatoren' header row within the first "
            f"{_HEADER_SCAN_LIMIT} rows"
        )
        raise WegweiserError(msg)

    # Collect non-empty single-column header lines above the Indikatoren row.
    preamble_lines: list[str] = []
    for row in rows[:header_idx]:
        non_empty = [cell.strip() for cell in row if cell.strip()]
        if non_empty:
            preamble_lines.append(" ".join(non_empty))

    municipality_candidates = [
        line for line in preamble_lines if line.casefold() not in _TOPIC_HEADINGS
    ]
    if not municipality_candidates:
        msg = f"{path}: could not find municipality name in header block above 'Indikatoren'"
        raise WegweiserError(msg)
    municipality = municipality_candidates[-1]

    header_row = rows[header_idx]
    years = _parse_year_headers(header_row[1:], path=path)
    expected_len = 1 + len(years)

    observations: list[WegweiserObservation] = []
    seen_indicators: dict[str, int] = {}

    for row_idx in range(header_idx + 1, len(rows)):
        row = rows[row_idx]
        row_number = row_idx + 1
        if not row or not any(cell.strip() for cell in row):
            # Blank line marks the end of the data table and the start of footer notes.
            break

        raw_label = row[0].strip()
        if len(row) != expected_len:
            msg = (
                f"{path}: row {row_number} ({raw_label!r}): expected {expected_len} columns "
                f"matching the header, got {len(row)}"
            )
            raise WegweiserError(msg)

        try:
            indicator = lookup_wegweiser_indicator(raw_label)
        except UnknownIndicatorError as exc:
            msg = f"{path}: row {row_number}: {exc}"
            raise UnknownIndicatorError(msg) from exc

        if indicator.code in seen_indicators:
            msg = (
                f"{path}: duplicate indicator {indicator.code!r} ({raw_label!r}) on row "
                f"{row_number} (first seen on row {seen_indicators[indicator.code]})"
            )
            raise WegweiserError(msg)
        seen_indicators[indicator.code] = row_number

        for year, raw_cell in zip(years, row[1:], strict=True):
            value = _parse_german_decimal(
                raw_cell,
                path=path,
                row_number=row_number,
                indicator_label=raw_label,
                fiscal_year=year,
            )
            observations.append(
                WegweiserObservation(
                    indicator=indicator.code,
                    unit=indicator.unit,
                    fiscal_year=year,
                    value=value,
                )
            )

    if not observations:
        msg = f"{path}: no indicator rows found below 'Indikatoren' header"
        raise WegweiserError(msg)

    return WegweiserExport(
        municipality=municipality,
        years=years,
        records=tuple(observations),
    )
