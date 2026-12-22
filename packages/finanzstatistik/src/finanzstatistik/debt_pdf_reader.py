"""Read official municipal core-budget debt PDF tables (``Gemeindetabelle``).

Locates every table page, year block (supporting both single-year tables and
combined two-year tables), column header and currency unit strictly by header
text rather than fixed column positions. Refuses unknown column heads, scales
thousand-euro figures to whole euros, skips non-municipality rows (district and
association administrations) and verifies internal sums on every municipality
row. Knows no municipality.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from pdfminer.high_level import extract_pages
from pdfminer.layout import LAParams, LTTextLine

from finanzstatistik.debt_reader import (
    DebtWorkbook,
    DebtWorkbookError,
    KeyKind,
    MunicipalityDebt,
    _is_municipality_gem_gv_key,
    _scale_eur,
)

ColumnRole = Literal[
    "key",
    "name",
    "population",
    "total",
    "yoy_pct",
    "cash_credits",
    "non_public_total",
    "public_total",
    "per_resident",
]

# German month names for reference dates in PDF headings.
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

_SCHULDEN_DATE_NUM_RE = re.compile(
    r"\bschulden\s+am\s+(\d{1,2})\.(\d{1,2})\.(\d{4})\b", re.IGNORECASE
)
_SCHULDEN_DATE_WORD_RE = re.compile(
    r"\bschulden\s+am\s+(\d{1,2})\.\s*([A-Za-zÄÖÜäöüß]+)\s+(\d{4})\b",
    re.IGNORECASE,
)
_EIGHT_DIGIT_START_RE = re.compile(r"^(\d{8})(?:\s+(.*))?$")
_DASH_TOKENS = frozenset({"-", "–", "—"})
_LOCKED_TOKENS = frozenset({"x", "×"})
_QUANT_2 = Decimal("0.01")
_ROW_Y_TOLERANCE = 3.2
_COL_ASSIGN_MAX_DIST = 48.0


class DebtPdfError(DebtWorkbookError):
    """Raised when a core-budget debt PDF table cannot be read or fails validation."""


@dataclass(frozen=True)
class _LineBox:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def x_center(self) -> float:
        return (self.x0 + self.x1) / 2.0


@dataclass(frozen=True)
class _YearGroup:
    reference_date: date
    x0: float
    x1: float
    y0: float
    y1: float

    @property
    def x_center(self) -> float:
        return (self.x0 + self.x1) / 2.0


@dataclass(frozen=True)
class _ParsedColumn:
    role: ColumnRole
    x0: float
    x1: float
    year_index: int | None  # None for key/name/population
    unit_multiplier: int | None
    raw_text: str

    @property
    def x_center(self) -> float:
        return (self.x0 + self.x1) / 2.0


@dataclass(frozen=True)
class _PageLayout:
    year_groups: tuple[_YearGroup, ...]
    columns: tuple[_ParsedColumn, ...]
    key_header_is_ags: bool
    header_bottom_y: float


def _iter_text_lines(element: Any) -> Iterator[_LineBox]:
    if isinstance(element, LTTextLine):
        text = " ".join(element.get_text().split())
        if text:
            yield _LineBox(
                x0=float(element.x0),
                y0=float(element.y0),
                x1=float(element.x1),
                y1=float(element.y1),
                text=text,
            )
    elif hasattr(element, "__iter__"):
        for child in element:
            yield from _iter_text_lines(child)


def _extract_year_groups(lines: Sequence[_LineBox], path: Path, page_no: int) -> list[_YearGroup]:
    groups: list[_YearGroup] = []
    for box in lines:
        match_num = _SCHULDEN_DATE_NUM_RE.search(box.text)
        if match_num:
            day, month, year = (
                int(match_num.group(1)),
                int(match_num.group(2)),
                int(match_num.group(3)),
            )
            try:
                ref_date = date(year, month, day)
            except ValueError as exc:
                msg = f"{path}: page {page_no}: invalid date in heading {box.text!r}: {exc}"
                raise DebtPdfError(msg) from exc
            groups.append(_YearGroup(ref_date, box.x0, box.x1, box.y0, box.y1))
            continue
        match_word = _SCHULDEN_DATE_WORD_RE.search(box.text)
        if match_word:
            day = int(match_word.group(1))
            month = _GERMAN_MONTHS.get(match_word.group(2).casefold())
            year = int(match_word.group(3))
            if month is not None:
                try:
                    ref_date = date(year, month, day)
                except ValueError as exc:
                    msg = f"{path}: page {page_no}: invalid date in heading {box.text!r}: {exc}"
                    raise DebtPdfError(msg) from exc
                groups.append(_YearGroup(ref_date, box.x0, box.x1, box.y0, box.y1))
    groups.sort(key=lambda g: g.x0)
    return groups


def _is_unit_only_text(text: str) -> bool:
    norm = text.casefold().strip("-–— ")
    return norm in {"1 000 euro", "1.000 euro", "tausend euro", "volle euro", "euro"}


def _detect_unit_multiplier(text: str) -> int | None:
    norm = text.casefold()
    if re.search(r"1[\s.]?000\s*euro|tausend\s*euro|\bt€\b|\bteuro\b", norm):
        return 1000
    if "volle euro" in norm or re.search(r"\beuro\b", norm):
        return 1
    return None


def _join_hyphenated(lines: Sequence[_LineBox]) -> str:
    """Join stacked header lines top-to-bottom, rejoining soft end-of-line hyphens."""
    ordered = sorted(lines, key=lambda b: (-b.y0, b.x0))
    parts: list[str] = []
    for box in ordered:
        txt = box.text.strip()
        if not txt:
            continue
        if parts and parts[-1].endswith("-") and not parts[-1].casefold().endswith("nicht-"):
            parts[-1] = parts[-1][:-1] + txt
        else:
            parts.append(txt)
    return " ".join(parts)


def _overlaps_x(a0: float, a1: float, b0: float, b1: float, pad: float = 1.5) -> bool:
    return min(a1, b1) >= max(a0, b0) - pad


def _cluster_by_x(boxes: Sequence[_LineBox]) -> list[list[_LineBox]]:
    """Group vertically stacked header lines into horizontal column clusters."""
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda b: b.x0)
    clusters: list[list[_LineBox]] = []
    for box in ordered:
        placed = False
        for cluster in clusters:
            c_x0 = min(b.x0 for b in cluster)
            c_x1 = max(b.x1 for b in cluster)
            # Only merge lines that sit at different vertical positions and overlap horizontally.
            if _overlaps_x(c_x0, c_x1, box.x0, box.x1, pad=1.0) and all(
                abs(b.y0 - box.y0) > 2.5 for b in cluster
            ):
                cluster.append(box)
                placed = True
                break
        if not placed:
            clusters.append([box])
    clusters.sort(key=lambda cl: min(b.x0 for b in cl))
    return clusters


_COL_KEY_RE = re.compile(r"^(?:ags|schl(?:ü|ue)ssel(?:\s+f(?:ü|ue)r\s+gem\.?/gv\.?)?)$")
_COL_NAME_RE = re.compile(r"^(?:gebietsk(?:ö|oe)rperschaft|gemeinde)$")
_COL_POP_RE = re.compile(
    r"^(?:einwohner(?:zahl)?|bev(?:ö|oe)lkerung)"
    r"(?:\s+am\s+(?:\d{1,2}\.\d{1,2}\.\d{4}|\d{1,2}\.\s*[a-zäöüß]+\s+\d{4}))?$"
)
_COL_YOY_RE = re.compile(
    r"^ver(?:ä|ae)nd(?:erung|\.)?\s+(?:gegen(?:ü|ue)ber|zum)\s+vorjahr(?:\s+in)?\s*%$"
)
_TRAILING_UNIT_RE = re.compile(
    r"(?:^|\s+)[-–—]?\s*(?:in\s+)?(?:1[\s.]?000\s*euro|tausend\s*euro|volle\s+euro|euro)\s*[-–—]?$"
)
_COL_CASH_RE = re.compile(r"^(?:(?:darunter|davon)\s+)?kassen-?kredite$")
_COL_NON_PUBLIC_RE = re.compile(
    r"^(?:(?:darunter|davon)\s+)?beim\s+nicht-(?:ö|oe)ffentlichen\s+bereich$"
)
_COL_PUBLIC_RE = re.compile(r"^(?:(?:darunter|davon)\s+)?beim\s+(?:ö|oe)ffentlichen\s+bereich$")
_COL_PER_RES_RE = re.compile(
    r"^(?:(?:betrag\s+)?je\s+ein-?w(?:\.|ohner(?:in|innen|:in)?)|pro\s+kopf)$"
)


def _classify_column(
    raw_text: str,
    *,
    has_parent_insgesamt: bool,
    path: Path,
    page_no: int,
) -> tuple[ColumnRole, int | None]:
    norm = " ".join(raw_text.casefold().split())
    # Rejoin soft line-break hyphens such as "nicht- öffentlichen" or "je ein- wohner".
    compact = re.sub(r"-\s+", "-", norm)

    if _COL_KEY_RE.fullmatch(compact):
        return "key", None
    if _COL_NAME_RE.fullmatch(compact):
        return "name", None
    if _COL_POP_RE.fullmatch(compact):
        return "population", None
    if _COL_YOY_RE.fullmatch(compact):
        return "yoy_pct", None

    mult = _detect_unit_multiplier(compact)
    stem = _TRAILING_UNIT_RE.sub("", compact).strip()

    if _COL_CASH_RE.fullmatch(stem):
        return "cash_credits", mult
    if _COL_NON_PUBLIC_RE.fullmatch(stem):
        return "non_public_total", mult
    if _COL_PUBLIC_RE.fullmatch(stem):
        return "public_total", mult
    if _COL_PER_RES_RE.fullmatch(stem) and (mult is None or mult == 1):
        return "per_resident", 1
    if (stem == "insgesamt" or (has_parent_insgesamt and stem == "")) and mult is not None:
        return "total", mult

    msg = f"{path}: page {page_no}: unknown column header {raw_text!r}"
    raise DebtPdfError(msg)


def _assign_year_index(
    x_center: float,
    year_groups: Sequence[_YearGroup],
    split_boundaries: Sequence[float],
) -> int:
    if len(year_groups) == 1:
        return 0
    for idx, boundary in enumerate(split_boundaries):
        if x_center < boundary:
            return idx
    return len(year_groups) - 1


def _parse_page_header(
    lines: Sequence[_LineBox],
    year_groups: Sequence[_YearGroup],
    *,
    path: Path,
    page_no: int,
) -> _PageLayout:
    schulden_top_y = max(g.y1 for g in year_groups)
    schulden_bottom_y = min(g.y0 for g in year_groups)

    # First data row is the highest line below the year heading starting with an 8-digit key
    # or a numeric/dash table cell below the unit row.
    key_lines_below = [
        b
        for b in lines
        if b.y1 < schulden_bottom_y and _EIGHT_DIGIT_START_RE.match(b.text) is not None
    ]
    if key_lines_below:
        first_data_y = max(b.y1 for b in key_lines_below)
    else:
        # Fallback if a page has only summary rows or footnotes: stop below the lowest header
        # bottom-row marker (unit lines or standalone "in %").
        unit_ys = [
            b.y0
            for b in lines
            if b.y1 < schulden_bottom_y
            and (_is_unit_only_text(b.text) or b.text.strip().casefold() == "in %")
        ]
        first_data_y = min(unit_ys) - 1.0 if unit_ys else 0.0

    schulden_set = set(year_groups)
    header_boxes: list[_LineBox] = []
    for box in lines:
        if box.y0 < first_data_y - 1.0 or box.y1 > schulden_top_y + 1.0:
            continue
        if any(
            abs(box.x0 - g.x0) < 0.5 and abs(box.y0 - g.y0) < 0.5 and box.text.startswith("Schuld")
            for g in schulden_set
        ):
            continue
        # Exclude any district heading or summary label sitting strictly below the unit row
        # when the first 8-digit key appears further down the page (e.g. "Kreis Plön").
        header_boxes.append(box)

    # Determine the actual bottom of the header band from unit lines and "in %" lines so
    # district banner lines like "Kreis Ostholstein" above the first key are excluded.
    marker_ys = [
        b.y0
        for b in header_boxes
        if _is_unit_only_text(b.text)
        or "in %" in b.text.casefold()
        or "30.06." in b.text
        or "31.12." in b.text
    ]
    if marker_ys:
        band_bottom = min(marker_ys) - 1.5
        header_boxes = [b for b in header_boxes if b.y0 >= band_bottom]
    else:
        band_bottom = first_data_y

    # Separate standalone parent spanning headers ("davon" and "insgesamt") that sit above
    # multiple distinct lower columns so they do not merge sibling columns into one cluster.
    spanning_parents: list[_LineBox] = []
    leaf_boxes: list[_LineBox] = []
    for box in header_boxes:
        norm = box.text.casefold().strip()
        if norm in {"davon", "insgesamt"}:
            lower = [b for b in header_boxes if b.y1 < box.y0 + 0.5]
            # Check whether this label bridges or spans multiple horizontal groups below it.
            lower_clusters = _cluster_by_x(lower)
            overlapping_or_near = [
                cl
                for cl in lower_clusters
                if _overlaps_x(
                    min(b.x0 for b in cl),
                    max(b.x1 for b in cl),
                    box.x0,
                    box.x1,
                    pad=12.0,
                )
            ]
            if len(overlapping_or_near) >= 2:
                spanning_parents.append(box)
                continue
        leaf_boxes.append(box)

    # Also check whether any standalone unit-only line ("1 000 Euro") bridges two non-unit
    # columns (e.g. shared "1 000 Euro" centered beneath non-public / public columns).
    non_unit_leaves = [b for b in leaf_boxes if not _is_unit_only_text(b.text)]
    non_unit_clusters = _cluster_by_x(non_unit_leaves)
    shared_unit_boxes: list[_LineBox] = []
    kept_leaves: list[_LineBox] = []
    for box in leaf_boxes:
        if _is_unit_only_text(box.text):
            overlapped = [
                cl
                for cl in non_unit_clusters
                if _overlaps_x(
                    min(b.x0 for b in cl),
                    max(b.x1 for b in cl),
                    box.x0,
                    box.x1,
                    pad=1.0,
                )
            ]
            if len(overlapped) >= 2:
                shared_unit_boxes.append(box)
                continue
        kept_leaves.append(box)

    clusters = _cluster_by_x(kept_leaves)
    if not clusters:
        msg = f"{path}: page {page_no}: found debt year heading but no column headers below it"
        raise DebtPdfError(msg)

    # Determine currency multiplier fallback from shared unit boxes and total column unit.
    shared_mults = {
        m for b in shared_unit_boxes if (m := _detect_unit_multiplier(b.text)) is not None
    }
    if len(shared_mults) > 1:
        msg = f"{path}: page {page_no}: conflicting currency units in shared header row"
        raise DebtPdfError(msg)

    # Compute split boundaries between year groups (when >1 year group, e.g. 2009-2010).
    # Each year group starts at the leftmost column of its own block (typically 'insgesamt').
    split_boundaries: list[float] = []
    if len(year_groups) > 1:
        for i in range(len(year_groups) - 1):
            right_g = year_groups[i + 1]
            # The boundary lies just left of right_g.x0 (within 10pt tolerance for left-extending label).
            split_boundaries.append(right_g.x0 - 10.0)

    insgesamt_parents = [p for p in spanning_parents if p.text.casefold().strip() == "insgesamt"]

    parsed_cols: list[_ParsedColumn] = []
    key_header_is_ags = False
    for cl in clusters:
        cx0 = min(b.x0 for b in cl)
        cx1 = max(b.x1 for b in cl)
        raw_text = _join_hyphenated(cl)
        has_parent_insg = any(
            _overlaps_x(cx0, cx1, p.x0, p.x1, pad=12.0) and p.y0 > max(b.y0 for b in cl) - 2.0
            for p in insgesamt_parents
        )
        role, mult = _classify_column(
            raw_text,
            has_parent_insgesamt=has_parent_insg,
            path=path,
            page_no=page_no,
        )
        if role == "key" and raw_text.casefold().strip() == "ags":
            key_header_is_ags = True
        year_idx: int | None = None
        if role not in {"key", "name", "population"}:
            year_idx = _assign_year_index((cx0 + cx1) / 2.0, year_groups, split_boundaries)
        parsed_cols.append(
            _ParsedColumn(
                role=role,
                x0=cx0,
                x1=cx1,
                year_index=year_idx,
                unit_multiplier=mult,
                raw_text=raw_text,
            )
        )

    # Propagate currency unit multiplier to EUR amount columns that share a block unit label.
    default_eur_mult: int | None = next(iter(shared_mults), None)
    if default_eur_mult is None:
        total_mults = {
            c.unit_multiplier
            for c in parsed_cols
            if c.role == "total" and c.unit_multiplier is not None
        }
        if len(total_mults) == 1:
            default_eur_mult = next(iter(total_mults))

    resolved_cols: list[_ParsedColumn] = []
    for col in parsed_cols:
        if col.role in {"total", "cash_credits", "non_public_total", "public_total"}:
            resolved_mult = col.unit_multiplier or default_eur_mult
            if resolved_mult is None:
                msg = (
                    f"{path}: page {page_no}: could not determine currency unit for "
                    f"column {col.raw_text!r}"
                )
                raise DebtPdfError(msg)
            resolved_cols.append(
                _ParsedColumn(
                    role=col.role,
                    x0=col.x0,
                    x1=col.x1,
                    year_index=col.year_index,
                    unit_multiplier=resolved_mult,
                    raw_text=col.raw_text,
                )
            )
        else:
            resolved_cols.append(col)

    # Validate required columns per year group.
    roles_present = {c.role for c in resolved_cols}
    if "key" not in roles_present or "name" not in roles_present:
        msg = f"{path}: page {page_no}: missing key or municipality name column header"
        raise DebtPdfError(msg)
    for y_idx, yg in enumerate(year_groups):
        y_roles = [c.role for c in resolved_cols if c.year_index == y_idx]
        if "total" not in y_roles:
            msg = (
                f"{path}: page {page_no}: year block {yg.reference_date.isoformat()} "
                "is missing a total ('insgesamt') column"
            )
            raise DebtPdfError(msg)
        if len(y_roles) != len(set(y_roles)):
            msg = (
                f"{path}: page {page_no}: duplicate column roles in year block "
                f"{yg.reference_date.isoformat()}: {y_roles}"
            )
            raise DebtPdfError(msg)

    return _PageLayout(
        year_groups=tuple(year_groups),
        columns=tuple(resolved_cols),
        key_header_is_ags=key_header_is_ags,
        header_bottom_y=band_bottom,
    )


def _parse_german_pdf_number(
    raw: str,
    *,
    path: Path,
    page_no: int,
    key: str,
    column_label: str,
    allow_negative: bool = False,
    allow_locked: bool = False,
) -> Decimal | None:
    text = raw.strip()
    if text in _DASH_TOKENS:
        return None if allow_locked else Decimal(0)
    if text.casefold() in _LOCKED_TOKENS:
        if allow_locked:
            return None
        msg = f"{path}: page {page_no} ({key}): unexpected locked symbol {raw!r} in {column_label}"
        raise DebtPdfError(msg)

    # Handle minus sign variants with intervening spaces: "- 13", "–   11,7", "-1".
    sign = ""
    body = text
    if body and body[0] in {"-", "–", "—", "+"}:
        sign = "-" if body[0] in {"-", "–", "—"} else ""
        body = body[1:].strip()

    # Strip thousand spaces/dots and convert German decimal comma to dot.
    compact = body.replace(" ", "").replace("\u00a0", "")
    if "," in compact:
        compact = compact.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", compact):
        compact = compact.replace(".", "")
    if not compact:
        msg = f"{path}: page {page_no} ({key}): invalid number {raw!r} in {column_label}"
        raise DebtPdfError(msg)
    try:
        parsed = Decimal(sign + compact)
    except InvalidOperation as exc:
        msg = f"{path}: page {page_no} ({key}): invalid number {raw!r} in {column_label}"
        raise DebtPdfError(msg) from exc

    if not allow_negative and parsed < 0:
        msg = f"{path}: page {page_no} ({key}): {column_label} cannot be negative ({parsed})"
        raise DebtPdfError(msg)
    return parsed


def _group_data_rows(boxes: Sequence[_LineBox], header_bottom_y: float) -> list[list[_LineBox]]:
    """Group data-area text lines into horizontal rows by y-coordinate."""
    data_boxes = [b for b in boxes if b.y1 < header_bottom_y + 1.0]
    if not data_boxes:
        return []
    data_boxes.sort(key=lambda b: (-b.y0, b.x0))
    rows: list[list[_LineBox]] = []
    for box in data_boxes:
        if rows and abs(rows[-1][0].y0 - box.y0) <= _ROW_Y_TOLERANCE:
            rows[-1].append(box)
        else:
            rows.append([box])
    for row in rows:
        row.sort(key=lambda b: b.x0)
    return rows


def _assign_box_to_column(
    box: _LineBox,
    data_cols: Sequence[_ParsedColumn],
    *,
    path: Path,
    page_no: int,
    key: str,
) -> _ParsedColumn:
    # Prefer a column whose horizontal span overlaps the box; otherwise nearest center.
    overlapping = [col for col in data_cols if _overlaps_x(col.x0, col.x1, box.x0, box.x1, pad=2.0)]
    if len(overlapping) == 1:
        return overlapping[0]
    candidates = overlapping if overlapping else list(data_cols)
    best = min(candidates, key=lambda col: abs(col.x_center - box.x_center))
    if abs(best.x_center - box.x_center) > _COL_ASSIGN_MAX_DIST:
        msg = (
            f"{path}: page {page_no} ({key}): value {box.text!r} at x={box.x_center:.1f} "
            f"does not align with any table column"
        )
        raise DebtPdfError(msg)
    return best


def read_debt_pdf(path: Path) -> tuple[DebtWorkbook, ...]:
    """Read an official core-budget debt PDF table and validate every municipality row.

    Supports both single-year PDFs (returning a 1-tuple) and combined multi-year
    tables such as 2009–2010 (returning one :class:`DebtWorkbook` per year in
    ascending fiscal-year order).

    Args:
        path: Path to the ``.pdf`` file on disk.

    Returns:
        Tuple of :class:`DebtWorkbook` objects ordered by ``fiscal_year`` ascending.

    Raises:
        DebtPdfError: If the PDF cannot be opened, contains no debt table, has
            an unknown column header, or fails numeric or internal-sum
            validation on any municipality row.
    """
    if not path.is_file():
        msg = f"Debt PDF not found: {path}"
        raise DebtPdfError(msg)

    try:
        # boxes_flow=None skips pdfminer's expensive O(N^2) textbox-grouping pass;
        # we position lines directly by their (x0, y0, x1, y1) coordinates.
        pages = list(extract_pages(path, laparams=LAParams(boxes_flow=None)))
    except Exception as exc:
        msg = f"Failed to open debt PDF {path}: {exc}"
        raise DebtPdfError(msg) from exc

    year_dates: tuple[date, ...] | None = None
    unit_multiplier_by_year: dict[date, int] = {}
    raw_rows_by_year: dict[
        date, list[tuple[int, str, str, dict[ColumnRole, Decimal | None], frozenset[ColumnRole]]]
    ] = {}
    all_keys_seen: list[str] = []
    any_key_header_is_non_ags = False
    found_table_pages = 0

    for page_no, page in enumerate(pages, start=1):
        lines = list(_iter_text_lines(page))
        year_groups = _extract_year_groups(lines, path, page_no)
        if not year_groups:
            continue
        found_table_pages += 1
        layout = _parse_page_header(lines, year_groups, path=path, page_no=page_no)
        if not layout.key_header_is_ags:
            any_key_header_is_non_ags = True

        page_dates = tuple(g.reference_date for g in layout.year_groups)
        if year_dates is None:
            year_dates = page_dates
            for d in page_dates:
                raw_rows_by_year[d] = []
        elif page_dates != year_dates:
            msg = (
                f"{path}: page {page_no}: reference dates {page_dates} differ from "
                f"earlier pages {year_dates}"
            )
            raise DebtPdfError(msg)

        printed_roles_by_year: dict[date, set[ColumnRole]] = {
            g.reference_date: set() for g in layout.year_groups
        }
        for col in layout.columns:
            if col.year_index is not None:
                d = layout.year_groups[col.year_index].reference_date
                printed_roles_by_year[d].add(col.role)
            if col.role == "total" and col.year_index is not None and col.unit_multiplier:
                d = layout.year_groups[col.year_index].reference_date
                prev_mult = unit_multiplier_by_year.get(d)
                if prev_mult is not None and prev_mult != col.unit_multiplier:
                    msg = f"{path}: page {page_no}: conflicting currency multiplier for {d}"
                    raise DebtPdfError(msg)
                unit_multiplier_by_year[d] = col.unit_multiplier

        key_col = next(c for c in layout.columns if c.role == "key")
        name_col = next(c for c in layout.columns if c.role == "name")
        value_cols = [c for c in layout.columns if c.role not in {"key", "name"}]

        for row in _group_data_rows(lines, layout.header_bottom_y):
            # Look for an 8-digit key box aligned with the key column.
            key_box = next(
                (
                    b
                    for b in row
                    if b.x0 <= name_col.x1 + 10.0 and _EIGHT_DIGIT_START_RE.match(b.text)
                ),
                None,
            )
            if key_box is None:
                continue
            key_match = _EIGHT_DIGIT_START_RE.match(key_box.text)
            assert key_match is not None
            key = key_match.group(1)
            name_part = (key_match.group(2) or "").strip()

            other_boxes = [b for b in row if b is not key_box]
            if not name_part:
                name_boxes = [
                    b
                    for b in other_boxes
                    if b.x_center < min(c.x0 for c in value_cols) - 5.0 and b.x0 >= key_col.x0 - 5.0
                ]
                if not name_boxes:
                    # Handle two-line wrapped names whose baseline sits just above/below the key.
                    name_boxes = sorted(
                        (
                            b
                            for b in lines
                            if b is not key_box
                            and abs(b.y0 - key_box.y0) <= 10.0
                            and key_col.x1 - 2.0 <= b.x0 < min(c.x0 for c in value_cols) - 5.0
                            and _EIGHT_DIGIT_START_RE.match(b.text) is None
                        ),
                        key=lambda b: (-b.y0, b.x0),
                    )
                if name_boxes:
                    name_part = " ".join(b.text for b in name_boxes).strip()
                    other_boxes = [b for b in other_boxes if b not in name_boxes]

            all_keys_seen.append(key)

            # Assign each value box to its column.
            per_year_values: dict[date, dict[ColumnRole, Decimal | None]] = {
                g.reference_date: {} for g in layout.year_groups
            }
            seen_cols: set[tuple[int | None, ColumnRole]] = set()
            for vbox in other_boxes:
                col = _assign_box_to_column(vbox, value_cols, path=path, page_no=page_no, key=key)
                col_key = (col.year_index, col.role)
                if col_key in seen_cols:
                    msg = (
                        f"{path}: page {page_no} ({key}): multiple values aligned to column "
                        f"{col.raw_text!r}"
                    )
                    raise DebtPdfError(msg)
                seen_cols.add(col_key)
                if col.role == "population" or col.year_index is None:
                    continue
                ref_date = layout.year_groups[col.year_index].reference_date
                if col.role == "yoy_pct":
                    val = _parse_german_pdf_number(
                        vbox.text,
                        path=path,
                        page_no=page_no,
                        key=key,
                        column_label=col.raw_text,
                        allow_negative=True,
                        allow_locked=True,
                    )
                    if val is not None:
                        val = val.quantize(_QUANT_2, rounding=ROUND_HALF_UP)
                    per_year_values[ref_date][col.role] = val
                elif col.role == "per_resident":
                    # Strip optional parentheses around Kreisverwaltung/Amtsverwaltung memo figures.
                    cleaned = vbox.text.strip("() ").strip()
                    val = _parse_german_pdf_number(
                        cleaned,
                        path=path,
                        page_no=page_no,
                        key=key,
                        column_label=col.raw_text,
                    )
                    assert val is not None
                    per_year_values[ref_date][col.role] = val.quantize(
                        _QUANT_2, rounding=ROUND_HALF_UP
                    )
                else:
                    val = _parse_german_pdf_number(
                        vbox.text,
                        path=path,
                        page_no=page_no,
                        key=key,
                        column_label=col.raw_text,
                    )
                    assert val is not None
                    assert col.unit_multiplier is not None
                    per_year_values[ref_date][col.role] = _scale_eur(val, col.unit_multiplier)

            for ref_date, col_map in per_year_values.items():
                raw_rows_by_year[ref_date].append(
                    (
                        page_no,
                        key,
                        name_part,
                        col_map,
                        frozenset(printed_roles_by_year[ref_date]),
                    )
                )

    if found_table_pages == 0 or year_dates is None:
        msg = (
            f"{path}: could not find a core-budget debt table "
            "(looked for a 'Schulden am DD.MM.YYYY' column heading)"
        )
        raise DebtPdfError(msg)

    # Determine key_kind: state-internal Gem./Gv. keys even when older PDFs print "AGS" as heading
    # are recognisable by "00" city prefixes or "999" municipal-association keys.
    key_kind: KeyKind
    if any_key_header_is_non_ags or any(
        k.startswith("00") or k[3:6] == "999" for k in all_keys_seen
    ):
        key_kind = "gem_gv"
    else:
        key_kind = "ags"

    workbooks: list[DebtWorkbook] = []
    for ref_date in sorted(year_dates):
        mult = unit_multiplier_by_year[ref_date]
        tolerance = Decimal(mult) if mult > 1 else Decimal(0)
        records: list[MunicipalityDebt] = []
        seen_keys: dict[str, int] = {}
        seen_prefix6: dict[str, int] = {}

        for page_no, key, name, col_map, printed_roles in raw_rows_by_year[ref_date]:
            if key_kind == "gem_gv" and not _is_municipality_gem_gv_key(key):
                continue

            if not name:
                msg = f"{path}: page {page_no} ({key}): missing municipality name"
                raise DebtPdfError(msg)

            if key in seen_keys:
                msg = (
                    f"{path}: duplicate municipality key {key} on page {page_no} "
                    f"(first seen on page {seen_keys[key]})"
                )
                raise DebtPdfError(msg)
            seen_keys[key] = page_no

            if key_kind == "gem_gv":
                prefix6 = key[:6]
                if prefix6 in seen_prefix6:
                    msg = (
                        f"{path}: duplicate 6-digit municipality prefix {prefix6} (key {key}) "
                        f"on page {page_no} (first seen on page {seen_prefix6[prefix6]})"
                    )
                    raise DebtPdfError(msg)
                seen_prefix6[prefix6] = page_no

            total_eur = col_map.get("total")
            if total_eur is None:
                msg = (
                    f"{path}: page {page_no} ({key}, {name}): missing overall total debt "
                    f"for {ref_date.isoformat()}"
                )
                raise DebtPdfError(msg)

            per_resident_eur = col_map.get("per_resident")
            yoy_change_pct = col_map.get("yoy_pct")
            cash_credits_eur = col_map.get("cash_credits")
            non_public_total_eur = col_map.get("non_public_total")
            public_sector_total_eur = col_map.get("public_total")

            # Require both creditor-split cells whenever the page prints the split so a missing
            # cell cannot silently bypass the sum check (L4).
            if "non_public_total" in printed_roles and non_public_total_eur is None:
                msg = (
                    f"{path}: page {page_no} ({key}, {name}): missing non-public debt value "
                    f"under printed creditor split for {ref_date.isoformat()}"
                )
                raise DebtPdfError(msg)
            if "public_total" in printed_roles and public_sector_total_eur is None:
                msg = (
                    f"{path}: page {page_no} ({key}, {name}): missing public-sector debt value "
                    f"under printed creditor split for {ref_date.isoformat()}"
                )
                raise DebtPdfError(msg)

            # Record any remaining printed column whose cell was blank in the source PDF.
            missing_columns = tuple(
                role
                for role in ("cash_credits", "per_resident", "yoy_pct")
                if role in printed_roles and role not in col_map
            )

            # Arithmetic check 1: non-public + public == total (when creditor split is present).
            if non_public_total_eur is not None and public_sector_total_eur is not None:
                combined = non_public_total_eur + public_sector_total_eur
                if abs(combined - total_eur) > tolerance:
                    msg = (
                        f"{path}: page {page_no} ({key}, {name}): non-public debt "
                        f"({non_public_total_eur}) + public-sector debt ({public_sector_total_eur}) "
                        f"= {combined}, expected overall total {total_eur} (tolerance {tolerance})"
                    )
                    raise DebtPdfError(msg)

            # Arithmetic check 2: cash credits cannot exceed overall total (within rounding).
            if cash_credits_eur is not None and cash_credits_eur > total_eur + tolerance:
                msg = (
                    f"{path}: page {page_no} ({key}, {name}): cash credits ({cash_credits_eur}) "
                    f"exceed overall total debt ({total_eur})"
                )
                raise DebtPdfError(msg)

            records.append(
                MunicipalityDebt(
                    key=key,
                    name=name,
                    total_eur=total_eur,
                    per_resident_eur=per_resident_eur,
                    yoy_change_pct=yoy_change_pct,
                    non_public_total_eur=non_public_total_eur,
                    investment_credits_eur=None,
                    cash_credits_eur=None,
                    public_sector_total_eur=public_sector_total_eur,
                    public_cash_credits_eur=None,
                    total_cash_credits_eur=cash_credits_eur,
                    missing_columns=missing_columns,
                )
            )

        if not records:
            msg = f"{path}: no municipality rows found for {ref_date.isoformat()}"
            raise DebtPdfError(msg)

        workbooks.append(
            DebtWorkbook(
                reference_date=ref_date,
                fiscal_year=ref_date.year,
                key_kind=key_kind,
                unit_multiplier=mult,
                records=tuple(records),
            )
        )

    return tuple(workbooks)
