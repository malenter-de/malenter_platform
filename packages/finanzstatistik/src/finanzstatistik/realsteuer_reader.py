"""Read official municipal real-tax comparison tables (report ``L II 7``).

Provides two readers behind one shared data model:

- :func:`read_real_tax_workbook` parses machine-readable ``.xlsx`` tables
  (locating the municipality sheet and every column strictly by header text,
  tracking district headers and independent cities, accepting revised-value
  markers such as ``r 45``, and checking every arithmetic identity on every
  municipality row).
- :func:`read_real_tax_transcription` parses an instance's CSV transcription of
  scanned PDF years, requiring each row's original document SHA-256, byte size,
  filename and page reference and refusing any row that fails any arithmetic
  check.

Knows no municipality.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import openpyxl

from finanzstatistik.debt_reader import _build_resolved_header_grid, _norm_cell
from finanzstatistik.indicators import require_indicator

RealTaxKeyKind = Literal["district_mun", "ags"]

_HEADER_SCAN_LIMIT = 20
_MAX_HEADER_SPAN = 6
_YEAR_IN_TITLE_RE = re.compile(r"\b(19\d{2}|20\d{2}|21\d{2})\b")
_ARS_RE = re.compile(r"^\d{12}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_PAGES_RE = re.compile(r"^(\d+)(?:-(\d+))?$")
_DASH_TOKENS = frozenset({"-", "–", "—", "."})
_QUANT_2 = Decimal("0.01")


class RealTaxError(ValueError):
    """Raised when a real-tax comparison workbook or transcription fails validation."""


@dataclass(frozen=True)
class MunicipalityRealTax:
    """One municipality's real-tax comparison figures in euros and percent."""

    key: str
    name: str
    ga_revenue_eur: Decimal
    ga_rate_pct: Decimal
    ga_base_eur: Decimal
    gb_revenue_eur: Decimal
    gb_rate_pct: Decimal
    gb_base_eur: Decimal
    gw_revenue_eur: Decimal
    gw_rate_pct: Decimal
    gw_base_eur: Decimal
    real_total_eur: Decimal
    capacity_total_eur: Decimal
    capacity_trade_eur: Decimal
    shared_taxes_share_eur: Decimal
    income_tax_share_eur: Decimal | None
    turnover_tax_share_eur: Decimal | None
    trade_tax_levy_eur: Decimal
    tax_strength_total_eur: Decimal
    per_res_total_eur: Decimal
    per_res_capacity_eur: Decimal
    tax_strength_per_resident_eur: Decimal
    residents: int

    @property
    def property_tax_b_per_resident_eur(self) -> Decimal | None:
        """Derived property tax B revenue per resident using the row's own denominator."""
        if self.residents <= 0:
            return None
        return (self.gb_revenue_eur / Decimal(self.residents)).quantize(
            _QUANT_2, rounding=ROUND_HALF_UP
        )

    def to_indicator_values(self) -> tuple[tuple[str, Decimal], ...]:
        """Return validated ``(indicator_code, value)`` pairs for every non-null indicator."""
        raw_pairs: list[tuple[str, Decimal | None]] = [
            ("property_tax_a_revenue", self.ga_revenue_eur),
            ("property_tax_a_rate", self.ga_rate_pct),
            ("property_tax_a_base", self.ga_base_eur),
            ("property_tax_b_revenue", self.gb_revenue_eur),
            ("property_tax_b_rate", self.gb_rate_pct),
            ("property_tax_b_base", self.gb_base_eur),
            ("property_tax_b_per_resident", self.property_tax_b_per_resident_eur),
            ("trade_tax_revenue", self.gw_revenue_eur),
            ("trade_tax_rate", self.gw_rate_pct),
            ("trade_tax_base", self.gw_base_eur),
            ("shared_taxes_share", self.shared_taxes_share_eur),
            ("income_tax_share", self.income_tax_share_eur),
            ("turnover_tax_share", self.turnover_tax_share_eur),
            ("trade_tax_levy", self.trade_tax_levy_eur),
            ("tax_strength_total", self.tax_strength_total_eur),
            ("tax_strength_per_resident", self.tax_strength_per_resident_eur),
        ]
        result: list[tuple[str, Decimal]] = []
        for code, value in raw_pairs:
            if value is None:
                continue
            require_indicator(code)
            result.append((code, value))
        return tuple(result)


@dataclass(frozen=True)
class RealTaxWorkbook:
    """Parsed municipality real-tax table from one official ``.xlsx`` workbook."""

    fiscal_year: int
    key_kind: RealTaxKeyKind
    records: tuple[MunicipalityRealTax, ...]


@dataclass(frozen=True)
class TranscribedRealTaxRow:
    """One arithmetically checked transcribed year from a scanned PDF report."""

    fiscal_year: int
    ars: str
    document_filename: str
    document_sha256: str
    document_bytes: int
    pages: str
    record: MunicipalityRealTax


@dataclass(frozen=True)
class _RealTaxHeader:
    sheet_name: str
    header_top_row: int
    header_bottom_row: int
    key_col: int
    key_kind: RealTaxKeyKind
    name_col: int
    col_map: dict[str, int]


_REQUIRED_XLSX_COLS: tuple[str, ...] = (
    "ga_revenue",
    "ga_rate",
    "ga_base",
    "gb_revenue",
    "gb_rate",
    "gb_base",
    "gw_revenue",
    "gw_rate",
    "gw_base",
    "real_total",
    "capacity_total",
    "capacity_trade",
    "income_share",
    "turnover_share",
    "trade_tax_levy",
    "tax_strength",
    "per_res_total",
    "per_res_capacity",
    "per_res_strength",
    "residents",
)


def _norm_header_stack(stack: Sequence[str]) -> str:
    joined = " ".join(stack)
    # Rejoin German line-break hyphens such as "Grund- betrag", "Ist-aufkommen"
    # and "aufbrin-gungskraft".
    return re.sub(r"-\s*", "", joined)


def _classify_real_tax_column(stack: Sequence[str]) -> str | None:
    norm = _norm_header_stack(stack)
    is_per_res = "je einwohner" in norm or "pro kopf" in norm

    if is_per_res:
        if "steuereinnahmekraft" in norm:
            return "per_res_strength"
        if "aufbringungskraft" in norm:
            return "per_res_capacity"
        if "istaufkommen" in norm:
            return "per_res_total"
        return None

    if ("einwohner" in norm or "bevölkerung" in norm) and ("anzahl" in norm or "am " in norm):
        return "residents"

    if "grundsteuer a" in norm:
        if "istaufkommen" in norm:
            return "ga_revenue"
        if "hebesatz" in norm:
            return "ga_rate"
        if "grundbetrag" in norm or "grundbeträge" in norm:
            return "ga_base"
        return None

    if "grundsteuer b" in norm:
        if "istaufkommen" in norm:
            return "gb_revenue"
        if "hebesatz" in norm:
            return "gb_rate"
        if "grundbetrag" in norm or "grundbeträge" in norm:
            return "gb_base"
        return None

    if "realsteueraufbringungskraft" in norm:
        if "gewerbesteuer" in norm:
            return "capacity_trade"
        if "insgesamt" in norm or "zusammen" in norm:
            return "capacity_total"
        return None

    if "gewerbesteuerumlage" in norm:
        return "trade_tax_levy"

    if "gewerbesteuer" in norm:
        if "istaufkommen" in norm:
            return "gw_revenue"
        if "hebesatz" in norm:
            return "gw_rate"
        if "grundbetrag" in norm or "grundbeträge" in norm:
            return "gw_base"
        return None

    if "realsteueristaufkommen" in norm:
        return "real_total"

    if "einkommensteuer" in norm:
        return "income_share"

    if "umsatzsteuer" in norm:
        return "turnover_share"

    if "steuereinnahmekraft" in norm:
        return "tax_strength"

    return None


def _find_header_bottom(rows: Sequence[tuple[Any, ...]], top_row: int) -> int:
    max_row = min(len(rows) - 1, top_row + _MAX_HEADER_SPAN)
    bottom = top_row
    for r in range(top_row + 1, max_row + 1):
        norm_cells = [_norm_cell(cell) for cell in rows[r]]
        non_empty = [c for c in norm_cells if c]
        if not non_empty:
            continue
        if any(re.fullmatch(r"\d{3,8}", c) for c in non_empty[:2]):
            break
        if any(
            kw in cell
            for cell in non_empty
            for kw in (
                "ist",
                "hebesatz",
                "grund",
                "insgesamt",
                "einkommen",
                "umsatz",
                "euro",
                "%",
                "anzahl",
                "aufbring",
                "einwohner",
            )
        ):
            bottom = r
            if any("euro" in cell for cell in non_empty):
                break
        else:
            break
    return bottom


def _inspect_sheet_header(
    ws: Any,
    rows: Sequence[tuple[Any, ...]],
    path: Path,
) -> tuple[_RealTaxHeader | None, str | None]:
    limit = min(len(rows), _HEADER_SCAN_LIMIT)
    for top_row in range(limit):
        row = rows[top_row]
        key_col: int | None = None
        key_kind: RealTaxKeyKind | None = None
        name_col: int | None = None
        has_grundsteuer = False

        for col_idx, cell in enumerate(row):
            norm = _norm_cell(cell)
            if not norm:
                continue
            if key_col is None and (norm in {"nr.", "nr", "schl. nr.", "ags"}):
                key_col = col_idx
                key_kind = "ags" if norm == "ags" else "district_mun"
            elif (
                name_col is None
                and ("gemeinde" in norm or "gebietskörperschaft" in norm)
                and "größenklasse" not in norm
                and "groessenklasse" not in norm
            ):
                name_col = col_idx
            if "grundsteuer a" in norm:
                has_grundsteuer = True

        if key_col is None or key_kind is None or name_col is None or not has_grundsteuer:
            continue

        bottom_row = _find_header_bottom(rows, top_row)
        grid = _build_resolved_header_grid(ws, rows, top_row, bottom_row)
        width = len(grid[0]) if grid else 0
        col_stacks = [[grid[r][c] for r in range(len(grid)) if grid[r][c]] for c in range(width)]

        col_map: dict[str, int] = {}
        unknown_cols: list[str] = []
        for col_idx, stack in enumerate(col_stacks):
            if col_idx in {key_col, name_col} or not stack:
                continue
            role = _classify_real_tax_column(stack)
            if role is None:
                unknown_cols.append(" | ".join(stack))
                continue
            if role in col_map:
                return (
                    None,
                    f"{path}: sheet {ws.title!r}: duplicate column role {role!r} at column {col_idx + 1}",
                )
            col_map[role] = col_idx

        if unknown_cols:
            return (
                None,
                f"{path}: sheet {ws.title!r}: unrecognised real-tax column header(s): "
                + "; ".join(unknown_cols),
            )

        missing = [req for req in _REQUIRED_XLSX_COLS if req not in col_map]
        if missing:
            return (
                None,
                f"{path}: sheet {ws.title!r}: missing required real-tax column(s): "
                + ", ".join(missing),
            )

        return (
            _RealTaxHeader(
                sheet_name=ws.title,
                header_top_row=top_row,
                header_bottom_row=bottom_row,
                key_col=key_col,
                key_kind=key_kind,
                name_col=name_col,
                col_map=col_map,
            ),
            None,
        )

    return None, None


def _extract_fiscal_year(rows: Sequence[tuple[Any, ...]], top_row: int, path: Path) -> int:
    years: set[int] = set()
    for row in rows[:top_row]:
        for cell in row:
            if isinstance(cell, str) and cell.strip():
                for match in _YEAR_IN_TITLE_RE.finditer(cell):
                    years.add(int(match.group(1)))
    if len(years) == 1:
        return next(iter(years))
    if not years:
        msg = f"{path}: could not find fiscal year in title rows above real-tax table header"
        raise RealTaxError(msg)
    listed = ", ".join(str(y) for y in sorted(years))
    msg = f"{path}: conflicting fiscal years in real-tax title rows: {listed}"
    raise RealTaxError(msg)


def _parse_xlsx_decimal(
    value: Any,
    *,
    path: Path,
    row_number: int,
    key: str,
    column_label: str,
) -> Decimal:
    if value is None or isinstance(value, bool):
        msg = f"{path}: row {row_number} ({key}): {column_label} must be numeric, got {value!r}"
        raise RealTaxError(msg)
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        try:
            return Decimal(str(value))
        except InvalidOperation as exc:
            msg = f"{path}: row {row_number} ({key}): invalid float {value!r} in {column_label}"
            raise RealTaxError(msg) from exc
    if isinstance(value, str):
        text = value.strip()
        if not text:
            msg = f"{path}: row {row_number} ({key}): {column_label} is empty"
            raise RealTaxError(msg)
        # Strip official statistical revision prefix ("r 45", "r 1 491", "r 2 661,92").
        if re.match(r"^[rR]\s+", text):
            text = re.sub(r"^[rR]\s+", "", text).strip()
        if text in _DASH_TOKENS:
            return Decimal(0)
        compact = text.replace(" ", "").replace("\u00a0", "")
        if "," in compact:
            compact = compact.replace(".", "").replace(",", ".")
        try:
            return Decimal(compact)
        except InvalidOperation as exc:
            msg = f"{path}: row {row_number} ({key}): invalid number {value!r} in {column_label}"
            raise RealTaxError(msg) from exc
    msg = f"{path}: row {row_number} ({key}): {column_label} must be numeric, got {value!r}"
    raise RealTaxError(msg)


def _verify_real_tax_record(
    rec: MunicipalityRealTax,
    *,
    location: str,
    strict_transcription: bool,
) -> None:
    """Verify all arithmetic identities of one municipality's real-tax row."""
    # 1. Revenue == base * rate / 100 for property tax A, property tax B and trade tax.
    for label, rev, rate, base in (
        ("property tax A", rec.ga_revenue_eur, rec.ga_rate_pct, rec.ga_base_eur),
        ("property tax B", rec.gb_revenue_eur, rec.gb_rate_pct, rec.gb_base_eur),
        ("trade tax", rec.gw_revenue_eur, rec.gw_rate_pct, rec.gw_base_eur),
    ):
        if rate == 0:
            if base != 0 or (strict_transcription and rev != 0):
                msg = f"{location}: {label} has rate 0% but revenue={rev} and base={base}"
                raise RealTaxError(msg)
            continue
        expected_rev = base * rate / Decimal(100)
        diff = abs(rev - expected_rev)
        # Base is rounded to whole euros, so base * rate / 100 can differ by up to 0.5 * rate / 100;
        # transcribed rows must additionally hold within 2 EUR.
        max_diff = (
            Decimal("2")
            if strict_transcription
            else max(Decimal("2"), rate / Decimal("200") + Decimal("0.01"))
        )
        if diff > max_diff:
            msg = (
                f"{location}: {label} revenue ({rev}) disagrees with base ({base}) * "
                f"rate ({rate}%) / 100 = {expected_rev:.2f} (diff {diff:.2f} > {max_diff:.2f})"
            )
            raise RealTaxError(msg)

    # 2. The three real taxes add up exactly to the printed total.
    calc_total = rec.ga_revenue_eur + rec.gb_revenue_eur + rec.gw_revenue_eur
    if calc_total != rec.real_total_eur:
        msg = (
            f"{location}: GA ({rec.ga_revenue_eur}) + GB ({rec.gb_revenue_eur}) + "
            f"GW ({rec.gw_revenue_eur}) = {calc_total}, expected real_total {rec.real_total_eur}"
        )
        raise RealTaxError(msg)

    # 3. Tax strength == capacity_total + shared_taxes_share - trade_tax_levy.
    calc_strength = rec.capacity_total_eur + rec.shared_taxes_share_eur - rec.trade_tax_levy_eur
    strength_tol = Decimal("0") if strict_transcription else Decimal("1")
    if abs(calc_strength - rec.tax_strength_total_eur) > strength_tol:
        msg = (
            f"{location}: capacity ({rec.capacity_total_eur}) + shares "
            f"({rec.shared_taxes_share_eur}) - levy ({rec.trade_tax_levy_eur}) = "
            f"{calc_strength}, expected strength {rec.tax_strength_total_eur}"
        )
        raise RealTaxError(msg)

    # 4. The three per-resident figures match numerator / residents.
    if rec.residents <= 0:
        msg = f"{location}: residents must be positive, got {rec.residents}"
        raise RealTaxError(msg)

    res_dec = Decimal(rec.residents)
    pr_tol = (
        Decimal("0.01")
        if strict_transcription
        else max(Decimal("0.01"), Decimal("0.5") / res_dec + Decimal("0.01"))
    )
    for label, printed, numerator in (
        ("real_total per resident", rec.per_res_total_eur, rec.real_total_eur),
        ("capacity per resident", rec.per_res_capacity_eur, rec.capacity_total_eur),
        ("strength per resident", rec.tax_strength_per_resident_eur, rec.tax_strength_total_eur),
    ):
        expected_pr = (numerator / res_dec).quantize(_QUANT_2, rounding=ROUND_HALF_UP)
        if abs(printed - expected_pr) > pr_tol:
            msg = (
                f"{location}: {label} is {printed}, expected {numerator} / {rec.residents} "
                f"= {expected_pr} (tolerance {pr_tol})"
            )
            raise RealTaxError(msg)


def _cell_at(row: tuple[Any, ...], index: int) -> Any:
    return row[index] if index < len(row) else None


def read_real_tax_workbook(path: Path) -> RealTaxWorkbook:
    """Read an official real-tax comparison ``.xlsx`` workbook (report ``L II 7``).

    Args:
        path: Path to the ``.xlsx`` workbook on disk.

    Returns:
        A :class:`RealTaxWorkbook` holding the fiscal year, key kind and all
        validated municipality records.

    Raises:
        RealTaxError: If the workbook cannot be opened, lacks a unique
            municipality real-tax sheet, contains unknown column headers, or
            fails numeric or arithmetic validation on any municipality row.
    """
    if not path.is_file():
        msg = f"Real-tax workbook not found: {path}"
        raise RealTaxError(msg)

    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as exc:
        msg = f"Failed to open real-tax workbook {path}: {exc}"
        raise RealTaxError(msg) from exc

    try:
        sheet_names = list(wb.sheetnames)
        matches: list[tuple[_RealTaxHeader, list[tuple[Any, ...]]]] = []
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
            raise RealTaxError("; ".join(refusals))
        sheets_str = ", ".join(sheet_names) if sheet_names else "<none>"
        msg = (
            f"{path}: could not find a municipality real-tax comparison table "
            f"(inspected sheets: {sheets_str})"
        )
        raise RealTaxError(msg)
    if len(matches) > 1:
        names = ", ".join(m[0].sheet_name for m in matches)
        msg = f"{path}: found multiple municipality real-tax tables: {names}"
        raise RealTaxError(msg)

    header, data_rows = matches[0]
    fiscal_year = _extract_fiscal_year(data_rows, header.header_top_row, path)
    cm = header.col_map

    records: list[MunicipalityRealTax] = []
    seen_keys: dict[str, int] = {}
    current_district: str | None = None

    for row_idx in range(header.header_bottom_row + 1, len(data_rows)):
        row = data_rows[row_idx]
        row_number = row_idx + 1
        raw_key = _cell_at(row, header.key_col)
        if raw_key is None or isinstance(raw_key, bool):
            continue
        key_str = str(raw_key).strip()
        if not key_str or not key_str.isascii() or not key_str.isdigit():
            continue

        # Check whether numeric columns are blank (a district heading row such as 55 or '055').
        sample_cells = [_cell_at(row, cm[c]) for c in ("ga_revenue", "gb_revenue", "gw_revenue")]
        if all(c is None or (isinstance(c, str) and not c.strip()) for c in sample_cells):
            if header.key_kind == "district_mun" and len(key_str) in {2, 3}:
                current_district = f"{int(key_str):03d}"
            continue

        if header.key_kind == "ags":
            if len(key_str) != 8:
                continue
            full_key = key_str
        else:
            if len(key_str) != 3:
                continue
            if current_district is None:
                # Independent cities appear before the first district heading (e.g. '001' -> '001000').
                full_key = f"{key_str}000"
            else:
                full_key = f"{current_district}{key_str}"

        if full_key in seen_keys:
            msg = (
                f"{path}: duplicate municipality key {full_key} on row {row_number} "
                f"(first seen on row {seen_keys[full_key]})"
            )
            raise RealTaxError(msg)
        seen_keys[full_key] = row_number

        raw_name = _cell_at(row, header.name_col)
        if not isinstance(raw_name, str) or not raw_name.strip():
            msg = f"{path}: row {row_number} ({full_key}): missing municipality name"
            raise RealTaxError(msg)
        name = raw_name.strip()

        def _val(
            col_key: str, *, _row: tuple[Any, ...] = row, _rn: int = row_number, _k: str = full_key
        ) -> Decimal:
            return _parse_xlsx_decimal(
                _cell_at(_row, cm[col_key]),
                path=path,
                row_number=_rn,
                key=_k,
                column_label=col_key,
            )

        ga_rev = _val("ga_revenue").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        ga_rate = _val("ga_rate").quantize(_QUANT_2, rounding=ROUND_HALF_UP)
        ga_base = _val("ga_base").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        gb_rev = _val("gb_revenue").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        gb_rate = _val("gb_rate").quantize(_QUANT_2, rounding=ROUND_HALF_UP)
        gb_base = _val("gb_base").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        gw_rev = _val("gw_revenue").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        gw_rate = _val("gw_rate").quantize(_QUANT_2, rounding=ROUND_HALF_UP)
        gw_base = _val("gw_base").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        real_total = _val("real_total").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        cap_total = _val("capacity_total").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        cap_trade = _val("capacity_trade").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        inc_share = _val("income_share").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        vat_share = _val("turnover_share").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        levy = _val("trade_tax_levy").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        strength = _val("tax_strength").quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        pr_total = _val("per_res_total").quantize(_QUANT_2, rounding=ROUND_HALF_UP)
        pr_cap = _val("per_res_capacity").quantize(_QUANT_2, rounding=ROUND_HALF_UP)
        pr_strength = _val("per_res_strength").quantize(_QUANT_2, rounding=ROUND_HALF_UP)
        residents_dec = _val("residents")
        if residents_dec != residents_dec.to_integral_value() or residents_dec <= 0:
            msg = (
                f"{path}: row {row_number} ({full_key}): residents must be a positive integer, "
                f"got {residents_dec}"
            )
            raise RealTaxError(msg)

        rec = MunicipalityRealTax(
            key=full_key,
            name=name,
            ga_revenue_eur=ga_rev,
            ga_rate_pct=ga_rate,
            ga_base_eur=ga_base,
            gb_revenue_eur=gb_rev,
            gb_rate_pct=gb_rate,
            gb_base_eur=gb_base,
            gw_revenue_eur=gw_rev,
            gw_rate_pct=gw_rate,
            gw_base_eur=gw_base,
            real_total_eur=real_total,
            capacity_total_eur=cap_total,
            capacity_trade_eur=cap_trade,
            shared_taxes_share_eur=inc_share + vat_share,
            income_tax_share_eur=inc_share,
            turnover_tax_share_eur=vat_share,
            trade_tax_levy_eur=levy,
            tax_strength_total_eur=strength,
            per_res_total_eur=pr_total,
            per_res_capacity_eur=pr_cap,
            tax_strength_per_resident_eur=pr_strength,
            residents=int(residents_dec),
        )
        _verify_real_tax_record(
            rec,
            location=f"{path}: row {row_number} ({full_key}, {name})",
            strict_transcription=False,
        )
        records.append(rec)

    if not records:
        msg = f"{path}: sheet {header.sheet_name!r} contained no municipality real-tax records"
        raise RealTaxError(msg)

    return RealTaxWorkbook(
        fiscal_year=fiscal_year,
        key_kind=header.key_kind,
        records=tuple(records),
    )


_TRANSCRIPTION_REQUIRED_COLUMNS: tuple[str, ...] = (
    "year",
    "ars",
    "name",
    "document_filename",
    "document_sha256",
    "document_bytes",
    "pages",
    "ga",
    "ga_rate",
    "ga_base",
    "gb",
    "gb_rate",
    "gb_base",
    "gw",
    "gw_rate",
    "gw_base",
    "real_total",
    "shares",
    "levy",
    "capacity_total",
    "capacity_trade",
    "strength",
    "per_res_total",
    "per_res_capacity",
    "per_res_strength",
    "residents",
)


def _parse_csv_decimal(
    raw: str | None,
    *,
    path: Path,
    row_number: int,
    field: str,
) -> Decimal:
    if raw is None or not raw.strip():
        msg = f"{path}: row {row_number}: missing value for {field!r}"
        raise RealTaxError(msg)
    try:
        return Decimal(raw.strip())
    except InvalidOperation as exc:
        msg = f"{path}: row {row_number}: invalid decimal {raw!r} for {field!r}"
        raise RealTaxError(msg) from exc


def read_real_tax_transcription(path: Path) -> tuple[TranscribedRealTaxRow, ...]:
    """Read and arithmetically validate a CSV transcription of scanned real-tax PDFs.

    Every row must name its original PDF's filename, 64-char SHA-256, byte size
    and printed pages, and must pass every arithmetic check:
    ``revenue ≈ base * rate / 100`` (within 2 EUR),
    ``ga + gb + gw == real_total``,
    ``strength == capacity_total + shares - levy``, and all three per-resident
    figures matching ``numerator / residents`` to the cent.
    """
    if not path.is_file():
        msg = f"Real-tax transcription CSV not found: {path}"
        raise RealTaxError(msg)

    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fieldnames = list(reader.fieldnames or [])
            rows = list(reader)
    except (OSError, csv.Error) as exc:
        msg = f"Failed to read real-tax transcription CSV {path}: {exc}"
        raise RealTaxError(msg) from exc

    missing_cols = [c for c in _TRANSCRIPTION_REQUIRED_COLUMNS if c not in fieldnames]
    if missing_cols:
        msg = f"{path}: transcription CSV missing required column(s): {', '.join(missing_cols)}"
        raise RealTaxError(msg)
    extra_cols = [c for c in fieldnames if c not in _TRANSCRIPTION_REQUIRED_COLUMNS]
    if extra_cols:
        msg = f"{path}: transcription CSV contains unknown column(s): {', '.join(extra_cols)}"
        raise RealTaxError(msg)
    if not rows:
        msg = f"{path}: transcription CSV contains no data rows"
        raise RealTaxError(msg)

    parsed: list[TranscribedRealTaxRow] = []
    seen_year_ars: dict[tuple[str, int], int] = {}

    for idx, raw in enumerate(rows, start=2):
        raw_year = (raw.get("year") or "").strip()
        if not re.fullmatch(r"\d{4}", raw_year):
            msg = f"{path}: row {idx}: invalid fiscal year {raw_year!r}"
            raise RealTaxError(msg)
        year = int(raw_year)

        ars = (raw.get("ars") or "").strip()
        if not ars.isascii() or not _ARS_RE.fullmatch(ars):
            msg = f"{path}: row {idx}: field 'ars' must be 12 ASCII digits, got {ars!r}"
            raise RealTaxError(msg)

        if (ars, year) in seen_year_ars:
            msg = (
                f"{path}: row {idx}: duplicate (ars={ars}, year={year}) "
                f"(first seen on row {seen_year_ars[(ars, year)]})"
            )
            raise RealTaxError(msg)
        seen_year_ars[(ars, year)] = idx

        name = (raw.get("name") or "").strip()
        if not name:
            msg = f"{path}: row {idx}: field 'name' must be non-empty"
            raise RealTaxError(msg)

        doc_filename = (raw.get("document_filename") or "").strip()
        if not doc_filename:
            msg = f"{path}: row {idx}: field 'document_filename' must be non-empty"
            raise RealTaxError(msg)

        doc_sha = (raw.get("document_sha256") or "").strip()
        if not _SHA256_RE.fullmatch(doc_sha):
            msg = (
                f"{path}: row {idx}: field 'document_sha256' must be 64 lower-case hex "
                f"characters, got {doc_sha!r}"
            )
            raise RealTaxError(msg)

        raw_bytes = (raw.get("document_bytes") or "").strip()
        if not raw_bytes.isdigit() or int(raw_bytes) <= 0:
            msg = f"{path}: row {idx}: field 'document_bytes' must be a positive integer, got {raw_bytes!r}"
            raise RealTaxError(msg)
        doc_bytes = int(raw_bytes)

        pages = (raw.get("pages") or "").strip()
        page_match = _PAGES_RE.fullmatch(pages)
        if page_match is None:
            msg = (
                f"{path}: row {idx}: field 'pages' must be '<N>' or '<start>-<end>', got {pages!r}"
            )
            raise RealTaxError(msg)
        p_start = int(page_match.group(1))
        p_end = int(page_match.group(2)) if page_match.group(2) is not None else p_start
        if p_start <= 0 or p_end < p_start:
            msg = f"{path}: row {idx}: invalid page range {pages!r}"
            raise RealTaxError(msg)

        def _dec(col: str, *, _r: dict[str, str] = raw, _i: int = idx) -> Decimal:
            return _parse_csv_decimal(_r.get(col), path=path, row_number=_i, field=col)

        residents_dec = _dec("residents")
        if residents_dec != residents_dec.to_integral_value() or residents_dec <= 0:
            msg = f"{path}: row {idx}: field 'residents' must be a positive integer, got {residents_dec}"
            raise RealTaxError(msg)

        rec = MunicipalityRealTax(
            key=ars[:5] + ars[9:],
            name=name,
            ga_revenue_eur=_dec("ga").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            ga_rate_pct=_dec("ga_rate").quantize(_QUANT_2, rounding=ROUND_HALF_UP),
            ga_base_eur=_dec("ga_base").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            gb_revenue_eur=_dec("gb").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            gb_rate_pct=_dec("gb_rate").quantize(_QUANT_2, rounding=ROUND_HALF_UP),
            gb_base_eur=_dec("gb_base").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            gw_revenue_eur=_dec("gw").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            gw_rate_pct=_dec("gw_rate").quantize(_QUANT_2, rounding=ROUND_HALF_UP),
            gw_base_eur=_dec("gw_base").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            real_total_eur=_dec("real_total").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            capacity_total_eur=_dec("capacity_total").quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            ),
            capacity_trade_eur=_dec("capacity_trade").quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            ),
            shared_taxes_share_eur=_dec("shares").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            income_tax_share_eur=None,
            turnover_tax_share_eur=None,
            trade_tax_levy_eur=_dec("levy").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            tax_strength_total_eur=_dec("strength").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
            per_res_total_eur=_dec("per_res_total").quantize(_QUANT_2, rounding=ROUND_HALF_UP),
            per_res_capacity_eur=_dec("per_res_capacity").quantize(
                _QUANT_2, rounding=ROUND_HALF_UP
            ),
            tax_strength_per_resident_eur=_dec("per_res_strength").quantize(
                _QUANT_2, rounding=ROUND_HALF_UP
            ),
            residents=int(residents_dec),
        )
        _verify_real_tax_record(
            rec,
            location=f"{path}: row {idx} (year {year}, {ars})",
            strict_transcription=True,
        )
        parsed.append(
            TranscribedRealTaxRow(
                fiscal_year=year,
                ars=ars,
                document_filename=doc_filename,
                document_sha256=doc_sha,
                document_bytes=doc_bytes,
                pages=pages,
                record=rec,
            )
        )

    parsed.sort(key=lambda item: (item.ars, item.fiscal_year))
    return tuple(parsed)
