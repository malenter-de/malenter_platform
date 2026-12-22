"""Read official municipal core-budget debt workbooks (``Gemeindetabelle``).

Locates the municipality table sheet, its multi-row header block, columns and
currency unit (``1 000 Euro`` or ``volle Euro``) strictly by cell content
rather than by sheet name or fixed positions, handles both full tables
(overall ``Insgesamt`` plus non-public/public breakdown) and non-public-only
tables (such as 2021, emitting only ``debt_non_public_total``,
``debt_investment_credits`` and ``debt_cash_credits``), scales amounts to
euros, and verifies the internal sums on every municipality row. Knows no
municipality.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import openpyxl

from finanzstatistik.indicators import require_indicator

KeyKind = Literal["gem_gv", "ags"]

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

# Patterns matching German reference dates in debt table headings (ignoring
# "Herausgegeben am" publication dates and "Bevölkerung am 30.06." columns).
_NUMERIC_DATE_RE = re.compile(r"\bam\s+(\d{1,2})\.(\d{1,2})\.(\d{4})\b", re.IGNORECASE)
_WORD_DATE_RE = re.compile(
    r"\bam\s+(\d{1,2})\.\s*([A-Za-zÄÖÜäöüß]+)\s+(\d{4})\b",
    re.IGNORECASE,
)
_PUBLICATION_DATE_RE = re.compile(r"\bherausgegeben\s+am\b", re.IGNORECASE)

_HEADER_SCAN_LIMIT = 30
_MAX_HEADER_SPAN = 8
_DASH_TOKENS = frozenset({"-", "–", "—"})
_LOCKED_TOKENS = frozenset({"x", "×"})
_QUANT_2 = Decimal("0.01")


class DebtWorkbookError(ValueError):
    """Raised when a core-budget debt workbook cannot be read or fails validation."""


@dataclass(frozen=True)
class MunicipalityDebt:
    """One municipality's core-budget debt figures in euros from one table.

    Columns not printed in a given year's publication are ``None`` so only the
    matching indicators are emitted (for example, non-public-only workbooks
    omit ``total_eur``, ``per_resident_eur``, ``yoy_change_pct`` and
    ``public_sector_total_eur``; older PDF tables omit ``investment_credits_eur``
    and, before the creditor split, ``non_public_total_eur`` and
    ``public_sector_total_eur``).
    """

    key: str
    name: str
    total_eur: Decimal | None
    per_resident_eur: Decimal | None
    yoy_change_pct: Decimal | None
    non_public_total_eur: Decimal | None
    investment_credits_eur: Decimal | None
    cash_credits_eur: Decimal | None
    public_sector_total_eur: Decimal | None
    public_cash_credits_eur: Decimal | None = None
    total_cash_credits_eur: Decimal | None = None
    missing_columns: tuple[str, ...] = ()

    def to_indicator_values(self) -> tuple[tuple[str, Decimal], ...]:
        """Return validated ``(indicator_code, value)`` pairs for every non-null figure."""
        raw_pairs: list[tuple[str, Decimal | None]] = [
            ("debt_core_total", self.total_eur),
            ("debt_core_per_resident", self.per_resident_eur),
            ("debt_core_yoy_pct", self.yoy_change_pct),
            ("debt_non_public_total", self.non_public_total_eur),
            ("debt_investment_credits", self.investment_credits_eur),
            ("debt_cash_credits", self.cash_credits_eur),
            ("debt_cash_credits_total", self.total_cash_credits_eur),
            ("debt_public_sector_total", self.public_sector_total_eur),
        ]
        result: list[tuple[str, Decimal]] = []
        for code, value in raw_pairs:
            if value is None:
                continue
            require_indicator(code)
            result.append((code, value))
        return tuple(result)


@dataclass(frozen=True)
class DebtWorkbook:
    """Parsed core-budget debt table from one official ``.xlsx`` workbook."""

    reference_date: date
    fiscal_year: int
    key_kind: KeyKind
    unit_multiplier: int
    records: tuple[MunicipalityDebt, ...]


@dataclass(frozen=True)
class _DebtHeader:
    sheet_name: str
    header_top_row: int  # 0-based
    header_bottom_row: int  # 0-based
    key_col: int
    key_kind: KeyKind
    name_col: int
    total_col: int | None
    per_resident_col: int | None
    yoy_col: int | None
    non_public_total_col: int | None
    investment_col: int
    cash_col: int
    public_total_col: int | None
    public_cash_col: int | None
    unit_multiplier: int


def _norm_cell(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).casefold()


def _is_non_public_text(text: str) -> bool:
    return "nicht-öffentlichen" in text or "nicht-oeffentlichen" in text


def _is_public_only_text(text: str) -> bool:
    return ("öffentlichen" in text or "oeffentlichen" in text) and not _is_non_public_text(text)


def _is_per_resident_text(text: str) -> bool:
    return "pro kopf" in text or "einwohner" in text


def _is_yoy_text(text: str) -> bool:
    return "veränd" in text or "veraend" in text or "vorjahr" in text or "%" in text


def _detect_unit_multiplier(stack_texts: Sequence[str]) -> int | None:
    """Detect whether an EUR amount column states thousands (``1000``) or whole euros (``1``)."""
    for text in reversed(stack_texts):
        if _is_per_resident_text(text) or _is_yoy_text(text):
            continue
        if re.search(r"\b1[\s.]?000\s*euro\b|\btausend\s*euro\b|\bt€\b|\bteuro\b", text):
            return 1000
        if "volle euro" in text or re.search(r"\beuro\b", text):
            return 1
    return None


def _build_resolved_header_grid(
    ws: Any,
    rows: Sequence[tuple[Any, ...]],
    top_row: int,
    bottom_row: int,
) -> list[list[str]]:
    """Return a 2D normalised header grid for ``top_row..bottom_row`` with merged cells propagated."""
    width = max((len(rows[r]) for r in range(top_row, bottom_row + 1)), default=0)
    grid: list[list[str]] = [
        [_norm_cell(rows[r][c]) if c < len(rows[r]) else "" for c in range(width)]
        for r in range(top_row, bottom_row + 1)
    ]
    for rng in ws.merged_cells.ranges:
        # Convert openpyxl's 1-based bounds (min_col, min_row, max_col, max_row) to 0-based indices.
        min_col, min_row, max_col, max_row = rng.bounds
        r1 = int(min_row) - 1
        r2 = int(max_row) - 1
        c1 = int(min_col) - 1
        c2 = int(max_col) - 1
        if r2 < top_row or r1 > bottom_row:
            continue
        anchor_val = _norm_cell(ws.cell(int(min_row), int(min_col)).value)
        if not anchor_val:
            continue
        for r in range(max(r1, top_row), min(r2, bottom_row) + 1):
            for c in range(max(c1, 0), min(c2, width - 1) + 1):
                if not grid[r - top_row][c]:
                    grid[r - top_row][c] = anchor_val
    return grid


def _find_header_bottom(rows: Sequence[tuple[Any, ...]], top_row: int) -> int:
    """Locate the bottom row of a multi-row table header starting at ``top_row``."""
    max_row = min(len(rows) - 1, top_row + _MAX_HEADER_SPAN)
    bottom = top_row
    for r in range(top_row + 1, max_row + 1):
        norm_cells = [_norm_cell(cell) for cell in rows[r]]
        non_empty = [c for c in norm_cells if c]
        if not non_empty:
            continue
        # Stop if we hit a data row (an 8-digit key in the first few columns).
        if any(re.fullmatch(r"\d{8}", c) for c in non_empty[:3]):
            break
        if any(
            kw in cell
            for cell in non_empty
            for kw in (
                "insgesamt",
                "davon",
                "darunter",
                "nicht-öffentlichen",
                "öffentlichen",
                "investitions",
                "kassen",
                "euro",
                "pro kopf",
                "einwohner",
                "vorjahr",
            )
        ):
            bottom = r
            if any("euro" in cell for cell in non_empty):
                # The currency/unit row is the final header row in every Gemeindetabelle layout.
                break
        else:
            break
    return bottom


def _inspect_sheet_header(
    ws: Any,
    rows: Sequence[tuple[Any, ...]],
    path: Path,
) -> tuple[_DebtHeader | None, str | None]:
    """Try to identify a debt table header on ``ws``.

    Returns ``(header, refusal_reason)``. When a sheet has a matching key/name
    table that fails structural checks (such as non-public-only debt without an
    overall ``Insgesamt`` block), ``refusal_reason`` names why it was refused.
    """
    limit = min(len(rows), _HEADER_SCAN_LIMIT)
    for top_row in range(limit):
        row = rows[top_row]
        key_col: int | None = None
        key_kind: KeyKind | None = None
        name_col: int | None = None
        for col_idx, cell in enumerate(row):
            norm = _norm_cell(cell)
            if not norm:
                continue
            if key_col is None and (
                norm == "ags" or "schlüssel" in norm or "schluessel" in norm or "gem./gv" in norm
            ):
                key_col = col_idx
                key_kind = "ags" if norm == "ags" else "gem_gv"
            elif name_col is None and (
                "gebietskörperschaft" in norm
                or "gebietskoerperschaft" in norm
                or "gemeinde" in norm
            ):
                name_col = col_idx
        if key_col is None or key_kind is None or name_col is None:
            continue

        bottom_row = _find_header_bottom(rows, top_row)
        grid = _build_resolved_header_grid(ws, rows, top_row, bottom_row)
        width = len(grid[0]) if grid else 0

        total_col: int | None = None
        per_resident_col: int | None = None
        yoy_col: int | None = None
        non_public_total_col: int | None = None
        investment_col: int | None = None
        cash_col: int | None = None
        public_total_col: int | None = None
        public_cash_col: int | None = None

        col_stacks: list[list[str]] = [
            [grid[r][c] for r in range(len(grid)) if grid[r][c]] for c in range(width)
        ]

        for col_idx, stack in enumerate(col_stacks):
            if col_idx in {key_col, name_col} or not stack:
                continue
            joined = " | ".join(stack)
            is_non_pub = _is_non_public_text(joined)
            is_pub = _is_public_only_text(joined)
            has_insgesamt = any("insgesamt" in s for s in stack)
            has_inv = any("investitions" in s for s in stack)
            has_cash = any("kassen" in s for s in stack)
            is_per_res = any(_is_per_resident_text(s) for s in stack)
            is_yoy = any(_is_yoy_text(s) for s in stack)

            if not is_non_pub and not is_pub:
                if has_insgesamt and not has_inv and not has_cash:
                    if is_per_res and per_resident_col is None:
                        per_resident_col = col_idx
                    elif is_yoy and yoy_col is None:
                        yoy_col = col_idx
                    elif not is_per_res and not is_yoy and total_col is None:
                        total_col = col_idx
                elif has_inv and investment_col is None:
                    investment_col = col_idx
                elif has_cash and cash_col is None:
                    cash_col = col_idx
            elif is_non_pub:
                if has_inv and investment_col is None:
                    investment_col = col_idx
                elif has_cash and cash_col is None:
                    cash_col = col_idx
                elif (
                    has_insgesamt and not is_per_res and not is_yoy and non_public_total_col is None
                ):
                    non_public_total_col = col_idx
            elif is_pub and has_insgesamt and not has_cash and public_total_col is None:
                public_total_col = col_idx
            elif is_pub and has_cash and public_cash_col is None:
                public_cash_col = col_idx

        if total_col is None and non_public_total_col is None:
            return (
                None,
                f"{path}: sheet {ws.title!r} is missing an overall 'Insgesamt' or "
                "'beim nicht-öffentlichen Bereich' debt total column",
            )

        if total_col is not None:
            missing_full: list[str] = []
            if per_resident_col is None:
                missing_full.append("overall per-resident ('pro Kopf' / 'Betrag je Einwohner:in')")
            if investment_col is None:
                missing_full.append("investment credits ('Investitions-kredite')")
            if cash_col is None:
                missing_full.append("cash credits ('Kassen-kredite')")
            if missing_full:
                return (
                    None,
                    f"{path}: sheet {ws.title!r} is missing required debt columns: "
                    f"{', '.join(missing_full)}",
                )
            primary_amount_col = total_col
        else:
            # Non-public-only table (e.g. 2021): emit only the matching non-public indicators.
            missing_np: list[str] = []
            if investment_col is None:
                missing_np.append("investment credits ('Investitions-kredite')")
            if cash_col is None:
                missing_np.append("cash credits ('Kassen-kredite')")
            if missing_np:
                return (
                    None,
                    f"{path}: sheet {ws.title!r} is missing required non-public debt columns: "
                    f"{', '.join(missing_np)}",
                )
            assert non_public_total_col is not None
            per_resident_col = None
            yoy_col = None
            public_total_col = None
            public_cash_col = None
            primary_amount_col = non_public_total_col

        assert investment_col is not None and cash_col is not None
        unit_multiplier = _detect_unit_multiplier(col_stacks[primary_amount_col])
        if unit_multiplier is None:
            return (
                None,
                f"{path}: sheet {ws.title!r}: could not determine currency unit for debt total "
                "(looked for 'volle Euro' or '1 000 Euro')",
            )

        eur_cols: list[tuple[str, int]] = [
            ("investment credits", investment_col),
            ("cash credits", cash_col),
        ]
        if non_public_total_col is not None:
            eur_cols.append(("non-public total", non_public_total_col))
        if public_total_col is not None:
            eur_cols.append(("public-sector total", public_total_col))
        if public_cash_col is not None:
            eur_cols.append(("public-sector cash credits", public_cash_col))
        for label, c_idx in eur_cols:
            col_mult = _detect_unit_multiplier(col_stacks[c_idx])
            if col_mult is not None and col_mult != unit_multiplier:
                return (
                    None,
                    f"{path}: sheet {ws.title!r}: currency unit mismatch on {label} column "
                    f"(multiplier {col_mult} vs overall {unit_multiplier})",
                )

        return (
            _DebtHeader(
                sheet_name=ws.title,
                header_top_row=top_row,
                header_bottom_row=bottom_row,
                key_col=key_col,
                key_kind=key_kind,
                name_col=name_col,
                total_col=total_col,
                per_resident_col=per_resident_col,
                yoy_col=yoy_col,
                non_public_total_col=non_public_total_col,
                investment_col=investment_col,
                cash_col=cash_col,
                public_total_col=public_total_col,
                public_cash_col=public_cash_col,
                unit_multiplier=unit_multiplier,
            ),
            None,
        )

    return None, None


def _extract_reference_date(texts: Sequence[str], path: Path) -> date:
    found: set[date] = set()
    for text in texts:
        if _PUBLICATION_DATE_RE.search(text):
            continue
        for match in _NUMERIC_DATE_RE.finditer(text):
            day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
            try:
                found.add(date(year, month, day))
            except ValueError as exc:
                msg = f"{path}: invalid reference date in heading {text!r}: {exc}"
                raise DebtWorkbookError(msg) from exc
        for match in _WORD_DATE_RE.finditer(text):
            day = int(match.group(1))
            month = _GERMAN_MONTHS.get(match.group(2).casefold())
            year = int(match.group(3))
            if month is None:
                continue
            try:
                found.add(date(year, month, day))
            except ValueError as exc:
                msg = f"{path}: invalid reference date in heading {text!r}: {exc}"
                raise DebtWorkbookError(msg) from exc
    if not found:
        msg = (
            f"{path}: could not find reference date above the table header "
            "(looked for a heading like 'am 31.12.YYYY' or 'am 31. Dezember YYYY')"
        )
        raise DebtWorkbookError(msg)
    if len(found) > 1:
        listed = ", ".join(d.isoformat() for d in sorted(found))
        msg = f"{path}: conflicting reference dates found above table header: {listed}"
        raise DebtWorkbookError(msg)
    return next(iter(found))


def _parse_eight_digit_key(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if len(text) == 8 and text.isascii() and text.isdigit():
            return text
        return None
    if isinstance(value, int) and 100_000 <= value <= 99_999_999:
        return f"{value:08d}"
    return None


def _is_municipality_gem_gv_key(key: str) -> bool:
    """Return True if an 8-digit ``Schlüssel für Gem./Gv.`` denotes a municipality.

    District administrations end in ``00`` with municipality digits != ``000``
    (``xxx00100``), whereas independent cities have ``xxx00000``. Municipal
    association administrations (``Amtsverwaltungen``) carry ``999`` in digits 4-6.
    """
    if key.endswith("00") and key[3:] != "00000":
        return False
    return key[3:6] != "999"


def _parse_decimal_cell(
    value: Any,
    *,
    path: Path,
    row_number: int,
    key: str,
    column_label: str,
    allow_negative: bool = False,
    allow_locked: bool = False,
) -> Decimal | None:
    if value is None:
        if allow_locked:
            return None
        msg = (
            f"{path}: row {row_number} ({key}): {column_label} cell is blank "
            "(expected a number or dash '-'/'–')"
        )
        raise DebtWorkbookError(msg)
    if isinstance(value, bool):
        msg = f"{path}: row {row_number} ({key}): {column_label} must be numeric, got {value!r}"
        raise DebtWorkbookError(msg)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            if allow_locked:
                return None
            msg = (
                f"{path}: row {row_number} ({key}): {column_label} cell is empty "
                "(expected a number or dash '-'/'–')"
            )
            raise DebtWorkbookError(msg)
        if stripped in _DASH_TOKENS:
            return None if allow_locked else Decimal(0)
        if stripped.casefold() in _LOCKED_TOKENS:
            if allow_locked:
                return None
            msg = f"{path}: row {row_number} ({key}): unexpected locked cell {value!r} in {column_label}"
            raise DebtWorkbookError(msg)
        if stripped == "0":
            return Decimal(0)
        msg = f"{path}: row {row_number} ({key}): unexpected text {value!r} in {column_label}"
        raise DebtWorkbookError(msg)
    if isinstance(value, int):
        parsed = Decimal(value)
    elif isinstance(value, float):
        try:
            parsed = Decimal(str(value))
        except InvalidOperation as exc:
            msg = f"{path}: row {row_number} ({key}): invalid float {value!r} in {column_label}"
            raise DebtWorkbookError(msg) from exc
    else:
        msg = f"{path}: row {row_number} ({key}): {column_label} must be numeric, got {value!r}"
        raise DebtWorkbookError(msg)

    if not allow_negative and parsed < 0:
        msg = f"{path}: row {row_number} ({key}): {column_label} cannot be negative ({parsed})"
        raise DebtWorkbookError(msg)
    return parsed


def _cell_at(row: tuple[Any, ...], index: int) -> Any:
    return row[index] if index < len(row) else None


def _scale_eur(value: Decimal, multiplier: int) -> Decimal:
    scaled = value * Decimal(multiplier)
    if scaled == scaled.to_integral_value():
        return scaled.quantize(Decimal("1"))
    return scaled.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def read_debt_workbook(path: Path) -> DebtWorkbook:
    """Read an official core-budget debt workbook and validate every municipality row.

    Args:
        path: Path to the ``.xlsx`` workbook on disk.

    Returns:
        A :class:`DebtWorkbook` containing the reference date, key kind, currency
        multiplier and one :class:`MunicipalityDebt` per municipality.

    Raises:
        DebtWorkbookError: If the workbook cannot be opened, has no unique
            overall municipality debt table, lacks a reference date, or fails
            numeric or internal-sum validation on any municipality row.
    """
    if not path.is_file():
        msg = f"Debt workbook not found: {path}"
        raise DebtWorkbookError(msg)

    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as exc:
        msg = f"Failed to open debt workbook {path}: {exc}"
        raise DebtWorkbookError(msg) from exc

    try:
        sheet_names = list(wb.sheetnames)
        matches: list[tuple[_DebtHeader, list[tuple[Any, ...]]]] = []
        refusals: list[str] = []

        for sheet_name in sheet_names:
            ws = wb[sheet_name]
            rows = list(ws.iter_rows(values_only=True))
            header, refusal = _inspect_sheet_header(ws, rows, path)
            if header is not None:
                matches.append((header, rows))
            elif refusal is not None:
                refusals.append(refusal)
    finally:
        wb.close()

    if not matches:
        if refusals:
            raise DebtWorkbookError("; ".join(refusals))
        sheets_str = ", ".join(sheet_names) if sheet_names else "<none>"
        msg = (
            f"{path}: could not find a core-budget debt municipality table (looked for "
            "'Schlüssel für Gem./Gv.' or 'AGS', 'Gebietskörperschaft' or 'Gemeinde', "
            "an overall 'Insgesamt' block, 'Investitions-kredite' and 'Kassen-kredite'; "
            f"inspected sheets: {sheets_str})"
        )
        raise DebtWorkbookError(msg)
    if len(matches) > 1:
        names = ", ".join(m[0].sheet_name for m in matches)
        msg = f"{path}: found multiple municipality debt tables: {names}"
        raise DebtWorkbookError(msg)

    header, data_rows = matches[0]
    date_texts = [
        cell.strip()
        for row in data_rows[: header.header_top_row]
        for cell in row
        if isinstance(cell, str) and cell.strip()
    ]
    # Also inspect debt-block header cells (ignoring the population column's 30.06. date),
    # because the 2021 table prints "am 31.12.2021" in its debt block heading rather than row 1.
    for row in data_rows[header.header_top_row : header.header_bottom_row + 1]:
        for cell in row:
            if isinstance(cell, str) and cell.strip():
                norm = cell.casefold()
                if "bevölkerung" not in norm and "bevoelkerung" not in norm:
                    date_texts.append(cell.strip())
    reference_date = _extract_reference_date(date_texts, path)

    tolerance = Decimal(header.unit_multiplier) if header.unit_multiplier > 1 else Decimal(0)
    records: list[MunicipalityDebt] = []
    seen_keys: dict[str, int] = {}
    seen_prefix6: dict[str, int] = {}

    for row_idx in range(header.header_bottom_row + 1, len(data_rows)):
        row = data_rows[row_idx]
        row_number = row_idx + 1
        key = _parse_eight_digit_key(_cell_at(row, header.key_col))
        if key is None:
            continue
        if header.key_kind == "gem_gv" and not _is_municipality_gem_gv_key(key):
            continue

        if key in seen_keys:
            msg = (
                f"{path}: duplicate municipality key {key} on row {row_number} "
                f"(first seen on row {seen_keys[key]})"
            )
            raise DebtWorkbookError(msg)
        seen_keys[key] = row_number

        if header.key_kind == "gem_gv":
            prefix6 = key[:6]
            if prefix6 in seen_prefix6:
                msg = (
                    f"{path}: duplicate 6-digit municipality prefix {prefix6} (key {key}) "
                    f"on row {row_number} (first seen on row {seen_prefix6[prefix6]})"
                )
                raise DebtWorkbookError(msg)
            seen_prefix6[prefix6] = row_number

        raw_name = _cell_at(row, header.name_col)
        if not isinstance(raw_name, str) or not raw_name.strip():
            msg = f"{path}: row {row_number} ({key}): missing municipality name"
            raise DebtWorkbookError(msg)
        name = raw_name.strip()

        total_eur: Decimal | None = None
        if header.total_col is not None:
            raw_total = _parse_decimal_cell(
                _cell_at(row, header.total_col),
                path=path,
                row_number=row_number,
                key=key,
                column_label="overall total debt ('Insgesamt')",
            )
            assert raw_total is not None
            total_eur = _scale_eur(raw_total, header.unit_multiplier)

        per_resident_eur: Decimal | None = None
        if header.per_resident_col is not None:
            raw_per_res = _parse_decimal_cell(
                _cell_at(row, header.per_resident_col),
                path=path,
                row_number=row_number,
                key=key,
                column_label="debt per resident",
            )
            assert raw_per_res is not None
            per_resident_eur = raw_per_res.quantize(_QUANT_2, rounding=ROUND_HALF_UP)

        yoy_change_pct: Decimal | None = None
        if header.yoy_col is not None:
            raw_yoy = _parse_decimal_cell(
                _cell_at(row, header.yoy_col),
                path=path,
                row_number=row_number,
                key=key,
                column_label="year-on-year change (%)",
                allow_negative=True,
                allow_locked=True,
            )
            if raw_yoy is not None:
                yoy_change_pct = raw_yoy.quantize(_QUANT_2, rounding=ROUND_HALF_UP)

        raw_inv = _parse_decimal_cell(
            _cell_at(row, header.investment_col),
            path=path,
            row_number=row_number,
            key=key,
            column_label="investment credits ('Investitions-kredite')",
        )
        assert raw_inv is not None
        investment_credits_eur = _scale_eur(raw_inv, header.unit_multiplier)

        raw_cash = _parse_decimal_cell(
            _cell_at(row, header.cash_col),
            path=path,
            row_number=row_number,
            key=key,
            column_label="cash credits ('Kassen-kredite')",
        )
        assert raw_cash is not None
        cash_credits_eur = _scale_eur(raw_cash, header.unit_multiplier)

        if header.non_public_total_col is not None:
            raw_np = _parse_decimal_cell(
                _cell_at(row, header.non_public_total_col),
                path=path,
                row_number=row_number,
                key=key,
                column_label="non-public sector total debt",
            )
            assert raw_np is not None
            non_public_total_eur = _scale_eur(raw_np, header.unit_multiplier)
        else:
            assert total_eur is not None
            non_public_total_eur = total_eur

        public_sector_total_eur: Decimal | None = None
        if header.public_total_col is not None:
            raw_pub = _parse_decimal_cell(
                _cell_at(row, header.public_total_col),
                path=path,
                row_number=row_number,
                key=key,
                column_label="public sector total debt",
            )
            assert raw_pub is not None
            public_sector_total_eur = _scale_eur(raw_pub, header.unit_multiplier)

        public_cash_credits_eur: Decimal | None = None
        total_cash_credits_eur: Decimal | None = None
        if header.public_cash_col is not None:
            raw_pub_cash = _parse_decimal_cell(
                _cell_at(row, header.public_cash_col),
                path=path,
                row_number=row_number,
                key=key,
                column_label="public sector cash credits ('darunter Kassen-kredite')",
            )
            assert raw_pub_cash is not None
            public_cash_credits_eur = _scale_eur(raw_pub_cash, header.unit_multiplier)
            if (
                public_sector_total_eur is not None
                and public_cash_credits_eur > public_sector_total_eur + tolerance
            ):
                msg = (
                    f"{path}: row {row_number} ({key}, {name}): public cash credits "
                    f"({public_cash_credits_eur}) exceed public-sector total debt "
                    f"({public_sector_total_eur})"
                )
                raise DebtWorkbookError(msg)
            total_cash_credits_eur = cash_credits_eur + public_cash_credits_eur

        # Arithmetic check 1: investment credits + cash credits == non-public total
        # (or overall total when the table has no public-sector split).
        inv_plus_cash = investment_credits_eur + cash_credits_eur
        if abs(inv_plus_cash - non_public_total_eur) > tolerance:
            msg = (
                f"{path}: row {row_number} ({key}, {name}): investment credits "
                f"({investment_credits_eur}) + cash credits ({cash_credits_eur}) = "
                f"{inv_plus_cash}, expected {non_public_total_eur} (tolerance {tolerance})"
            )
            raise DebtWorkbookError(msg)

        # Arithmetic check 2: non-public total + public-sector total == overall total.
        if total_eur is not None and public_sector_total_eur is not None:
            combined = non_public_total_eur + public_sector_total_eur
            if abs(combined - total_eur) > tolerance:
                msg = (
                    f"{path}: row {row_number} ({key}, {name}): non-public debt "
                    f"({non_public_total_eur}) + public-sector debt ({public_sector_total_eur}) = "
                    f"{combined}, expected overall total {total_eur} (tolerance {tolerance})"
                )
                raise DebtWorkbookError(msg)

        records.append(
            MunicipalityDebt(
                key=key,
                name=name,
                total_eur=total_eur,
                per_resident_eur=per_resident_eur,
                yoy_change_pct=yoy_change_pct,
                non_public_total_eur=non_public_total_eur,
                investment_credits_eur=investment_credits_eur,
                cash_credits_eur=cash_credits_eur,
                public_sector_total_eur=public_sector_total_eur,
                public_cash_credits_eur=public_cash_credits_eur,
                total_cash_credits_eur=total_cash_credits_eur,
            )
        )

    if not records:
        msg = (
            f"{path}: sheet {header.sheet_name!r} contained no municipality records "
            "(looked for 8-digit keys below the header row)"
        )
        raise DebtWorkbookError(msg)

    return DebtWorkbook(
        reference_date=reference_date,
        fiscal_year=reference_date.year,
        key_kind=header.key_kind,
        unit_multiplier=header.unit_multiplier,
        records=tuple(records),
    )
