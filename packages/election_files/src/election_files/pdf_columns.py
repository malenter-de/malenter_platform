"""Column layout detection and strict position-based cell assignment for PDF tables.

Detects gridded (vertical-rule) and ungridded (header-interval) column layouts
from character-level PDF geometry, classifies each column strictly from its
printed heading, separates side boxes outside the main table bounds, and
refuses any cell word that straddles or lies ambiguously between two columns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from election_files.local_common import LocalReaderLimits, refusal
from election_files.pdf_extract import PdfLine, PdfPageGeometry, PdfWord

_HEADER_KEYWORD_RE = re.compile(
    r"(?:wahlberecht|wahlb\.|wähler|ungült|gültig|wahlbezirk|bereich|stimmen|"
    r"wahlbe|teiligung|sperrv|wahlschein|briefwähl|urnenw\.?|"
    r"^(?:a1|a2|a3|a|b|b1|b2a|b2b|b1\+b2b|c|d|nr)$)",
    re.IGNORECASE,
)
_OPTION_CODE_RE = re.compile(r"^(?:[DF]\d+)$", re.IGNORECASE)
_TOTAL_ROW_RE = re.compile(r"^(?:gesamt|gesamtstimmen|insgesamt|summe)\b", re.IGNORECASE)
_SHARE_ROW_RE = re.compile(r"^(?:in\s*%|%)$", re.IGNORECASE)


@dataclass(frozen=True)
class PdfColumn:
    """One positioned table column with its classified semantic role."""

    index: int
    x0: float
    x1: float
    heading: str
    code: str | None
    role: str  # structural role or "option"
    option_name: str | None = None


@dataclass(frozen=True)
class PdfTableLayout:
    """Detected table geometry on page 1, reused across continuation pages."""

    columns: tuple[PdfColumn, ...]
    gridded: bool
    table_x0: float
    table_x1: float
    header_line_indices: tuple[int, ...]
    header_signatures: frozenset[str]
    first_numeric_x0: float


def _join_wrapped_header(lines: list[str]) -> str:
    """Join multi-line PDF column header fragments, resolving trailing hyphens."""
    out = ""
    for raw in lines:
        part = raw.strip()
        if not part:
            continue
        if not out:
            out = part
        elif out.endswith("-") and not part.startswith("-"):
            out = out[:-1] + part
        elif out.lower().endswith("/in") and part.lower().startswith("nen"):
            out = out + part
        else:
            out = f"{out} {part}"
    return " ".join(out.split())


def _is_header_candidate(line: PdfLine) -> bool:
    hits = sum(1 for w in line.words if _HEADER_KEYWORD_RE.search(w.text))
    return hits >= 3


def _find_header_block(page: PdfPageGeometry, *, filename: str) -> list[int]:
    """Locate the contiguous header line indices on page 1."""
    first_idx: int | None = None
    for idx, line in enumerate(page.lines):
        if _is_header_candidate(line):
            first_idx = idx
            break
    if first_idx is None:
        raise refusal(
            "missing_table_header",
            f"{filename}:page {page.page}",
            "could not locate election table header rows on page 1",
        )
    block = [first_idx]
    # Include wrapped top lines immediately above the first matched header line
    # (within 16pt vertically) that contain no election title/status/date text.
    top_idx = first_idx
    while top_idx > 0 and len(block) < 4:
        prev = page.lines[top_idx - 1]
        curr = page.lines[top_idx]
        if (
            prev.y0 - curr.y0 <= 16.0
            and len(prev.words) >= 2
            and not re.search(
                r"(?:endergebnis|vorläufig|wahl\s+\d{2,4}|\d{2}\.\d{2}\.\d{4})",
                prev.text,
                re.IGNORECASE,
            )
        ):
            top_idx -= 1
            block.insert(0, top_idx)
            continue
        break
    for idx in range(first_idx + 1, min(first_idx + 7, len(page.lines))):
        line = page.lines[idx]
        prev_line = page.lines[block[-1]]
        if prev_line.y0 - line.y0 > 24.0:
            break
        numeric_tokens = sum(1 for w in line.words if re.fullmatch(r"[\d.,]+%?", w.text))
        if numeric_tokens >= 3 and not _is_header_candidate(line):
            break
        if _is_header_candidate(line) or any(_OPTION_CODE_RE.fullmatch(w.text) for w in line.words):
            block.append(idx)
            continue
        if numeric_tokens == 0 and idx + 1 < len(page.lines):
            nxt = page.lines[idx + 1]
            if line.y0 - nxt.y0 <= 24.0 and (
                _is_header_candidate(nxt)
                or any(_OPTION_CODE_RE.fullmatch(w.text) for w in nxt.words)
            ):
                block.append(idx)
                continue
        break
    return block


def _classify_column(heading: str, code: str | None, *, seen_valid: bool) -> tuple[str, str | None]:
    """Classify a PDF table column from its code and printed heading."""
    code_up = (code or "").strip().upper()
    low = heading.strip().lower()
    if code_up == "NR" or low in ("nr", "nr.", "wahlbezirk", "wbz", "bezirk-nr"):
        return "number", None
    if low in ("bereich", "bezirk", "name", "wahllokal", "stimmbezirk"):
        return "name", None
    if code_up == "A1" or "ohne sperrv" in low:
        return "entitled_without_card", None
    if code_up == "A2" or "mit sperrv" in low:
        return "entitled_with_card", None
    if code_up == "A3":
        return "entitled_added", None
    if code_up == "A" or "wahlberechtigte" in low or ("wahlb." in low and "insg" in low):
        return "entitled", None
    if code_up == "B" or (
        ("wähler" in low or "wählende" in low)
        and "verz" not in low
        and "brief" not in low
        and "schein" not in low
        and "beteilig" not in low
    ):
        return "voters", None
    if code_up == "B1+B2B":
        return "voters_without_card_plus_postal", None
    if code_up == "B1":
        return "voters_without_card", None
    if code_up == "B2A" or ("urnenw" in low and "schein" in low):
        return "voters_ballot_box_with_card", None
    if code_up == "B2B" or "briefwähl" in low:
        return "voters_postal", None
    if code_up == "C" or "ungült" in low:
        return "invalid", None
    if code_up == "D" or "gültig" in low:
        return "valid", None
    if "wahlbeteiligung" in low or "beteiligung" in low:
        return "turnout_share", None
    if _OPTION_CODE_RE.fullmatch(code_up) or seen_valid:
        opt_name = heading.strip() or code_up
        return "option", opt_name
    return "unknown", None


def _build_gridded_columns(
    header_lines: list[PdfLine],
    vlines: list[float],
    *,
    filename: str,
    limits: LocalReaderLimits,
) -> tuple[list[PdfColumn], float, float]:
    """Construct columns from vertical grid lines spanning the header block."""
    ncols = len(vlines) - 1
    if ncols > limits.max_columns:
        raise refusal(
            "column_limit",
            f"{filename}:page 1",
            f"PDF table column count {ncols} exceeds limit {limits.max_columns}",
        )
    table_x0, table_x1 = vlines[0], vlines[-1]
    col_line_texts: list[list[str]] = [[] for _ in range(ncols)]
    for hline in header_lines:
        per_col: list[list[str]] = [[] for _ in range(ncols)]
        for w in hline.words:
            if w.x1 < table_x0 - 2.0 or w.x0 > table_x1 + 2.0:
                continue
            c_idx = _locate_gridded_col(w, vlines, filename=filename, page=hline.page, y=hline.y0)
            per_col[c_idx].append(w.text)
        for c_idx, parts in enumerate(per_col):
            if parts:
                col_line_texts[c_idx].append(" ".join(parts))

    columns: list[PdfColumn] = []
    seen_valid = False
    for c_idx in range(ncols):
        lines_c = col_line_texts[c_idx]
        code: str | None = None
        name_lines = lines_c
        if (
            lines_c
            and re.fullmatch(
                r"(?:Nr|Bereich|A1|A2|A3|A|B|B1\+B2b|B1|B2a|B2b|C|D|[DF]\d+)",
                lines_c[-1],
                re.IGNORECASE,
            )
            and (len(lines_c) > 1 or lines_c[-1].upper() not in ("NR", "BEREICH"))
        ):
            code = lines_c[-1]
            name_lines = lines_c[:-1]
        heading = _join_wrapped_header(name_lines) if name_lines else (code or "")
        role, opt_name = _classify_column(heading, code, seen_valid=seen_valid)
        if role == "valid":
            seen_valid = True
        if role == "unknown":
            raise refusal(
                "unknown_column_heading",
                f"{filename}:page 1",
                f"unrecognized PDF table column heading {heading!r} (code={code!r})",
            )
        columns.append(
            PdfColumn(
                index=c_idx,
                x0=vlines[c_idx],
                x1=vlines[c_idx + 1],
                heading=heading,
                code=code,
                role=role,
                option_name=opt_name,
            )
        )
    return columns, table_x0, table_x1


def _build_ungridded_columns(
    page: PdfPageGeometry,
    header_lines: list[PdfLine],
    *,
    filename: str,
    limits: LocalReaderLimits,
) -> tuple[list[PdfColumn], float, float]:
    """Construct columns from clustered header word intervals on an ungridded page."""
    # Group closely spaced words on each header line into header fragments.
    fragments: list[tuple[int, float, float, str]] = []
    for l_idx, hline in enumerate(header_lines):
        cur_x0 = 0.0
        cur_x1 = 0.0
        cur_parts: list[str] = []
        for w in hline.words:
            if not cur_parts:
                cur_x0, cur_x1, cur_parts = w.x0, w.x1, [w.text]
            elif w.x0 - cur_x1 <= 8.0:
                cur_x1 = max(cur_x1, w.x1)
                cur_parts.append(w.text)
            else:
                fragments.append((l_idx, cur_x0, cur_x1, " ".join(cur_parts)))
                cur_x0, cur_x1, cur_parts = w.x0, w.x1, [w.text]
        if cur_parts:
            fragments.append((l_idx, cur_x0, cur_x1, " ".join(cur_parts)))

    # Cluster vertically overlapping fragments into header columns.
    clusters: list[list[tuple[int, float, float, str]]] = []
    for frag in sorted(fragments, key=lambda f: (f[1], f[0])):
        _, fx0, fx1, _ = frag
        merged = False
        for cl in clusters:
            cl_x0 = min(item[1] for item in cl)
            cl_x1 = max(item[2] for item in cl)
            if fx0 <= cl_x1 + 2.0 and fx1 >= cl_x0 - 2.0:
                cl.append(frag)
                merged = True
                break
        if not merged:
            clusters.append([frag])

    clusters.sort(key=lambda cl: min(item[1] for item in cl))
    raw_boxes: list[tuple[float, float, str]] = []
    for cl in clusters:
        cl.sort(key=lambda item: (item[0], item[1]))
        hx0 = min(item[1] for item in cl)
        hx1 = max(item[2] for item in cl)
        heading = _join_wrapped_header([item[3] for item in cl])
        raw_boxes.append((hx0, hx1, heading))

    # Insert an implicit district-name column when there is a wide gap after col 0.
    expanded: list[tuple[float, float, str, bool]] = []
    for idx, (hx0, hx1, heading) in enumerate(raw_boxes):
        if idx == 1 and hx0 - raw_boxes[0][1] > 60.0:
            expanded.append((raw_boxes[0][1] + 4.0, hx0 - 4.0, "Bereich", True))
        expanded.append((hx0, hx1, heading, False))

    if len(expanded) > limits.max_columns:
        raise refusal(
            "column_limit",
            f"{filename}:page 1",
            f"PDF table column count {len(expanded)} exceeds limit {limits.max_columns}",
        )

    # Determine table bounds (bounded by shaded bands overlapping the header if present).
    hdr_left = expanded[0][0]
    hdr_right = expanded[-1][1]
    table_x0 = hdr_left - 15.0
    table_x1 = hdr_right + 15.0
    for band in page.shaded_bands:
        if band.x0 <= hdr_left + 10.0 and band.x1 >= hdr_right - 10.0:
            table_x0 = min(table_x0, band.x0)
            table_x1 = max(table_x1, band.x1)

    boundaries: list[float] = [table_x0]
    for i in range(len(expanded) - 1):
        left_end = expanded[i][1]
        right_start = expanded[i + 1][0]
        if expanded[i][3]:
            boundaries.append(right_start - 4.0)
        elif expanded[i + 1][3]:
            boundaries.append(left_end + 4.0)
        else:
            boundaries.append((left_end + right_start) / 2.0)
    boundaries.append(table_x1)

    columns: list[PdfColumn] = []
    seen_valid = False
    for c_idx, (_hx0, _hx1, heading, is_implicit_name) in enumerate(expanded):
        if is_implicit_name:
            role, opt_name = "name", None
        else:
            role, opt_name = _classify_column(heading, None, seen_valid=seen_valid)
        if role == "valid":
            seen_valid = True
        if role == "unknown":
            raise refusal(
                "unknown_column_heading",
                f"{filename}:page 1",
                f"unrecognized PDF table column heading {heading!r}",
            )
        columns.append(
            PdfColumn(
                index=c_idx,
                x0=boundaries[c_idx],
                x1=boundaries[c_idx + 1],
                heading=heading,
                code=None,
                role=role,
                option_name=opt_name,
            )
        )
    return columns, table_x0, table_x1


def detect_table_layout(
    page: PdfPageGeometry, *, filename: str, limits: LocalReaderLimits
) -> PdfTableLayout:
    """Detect column layout (gridded or ungridded) from page 1 geometry."""
    block_indices = _find_header_block(page, filename=filename)
    header_lines = [page.lines[i] for i in block_indices]
    hdr_min_x = min(w.x0 for ln in header_lines for w in ln.words)
    hdr_max_x = max(w.x1 for ln in header_lines for w in ln.words)

    spanning_vlines = [x for x in page.vlines if hdr_min_x - 30.0 <= x <= hdr_max_x + 50.0]
    if len(spanning_vlines) >= 5:
        columns, table_x0, table_x1 = _build_gridded_columns(
            header_lines, spanning_vlines, filename=filename, limits=limits
        )
        gridded = True
    else:
        columns, table_x0, table_x1 = _build_ungridded_columns(
            page, header_lines, filename=filename, limits=limits
        )
        gridded = False

    numeric_cols = [c for c in columns if c.role not in ("number", "name")]
    if not numeric_cols:
        raise refusal(
            "missing_numeric_columns",
            f"{filename}:page 1",
            "PDF table header contains no recognized turnout or vote columns",
        )
    first_numeric_x0 = numeric_cols[0].x0
    signatures = frozenset(ln.text for ln in header_lines)
    return PdfTableLayout(
        columns=tuple(columns),
        gridded=gridded,
        table_x0=table_x0,
        table_x1=table_x1,
        header_line_indices=tuple(block_indices),
        header_signatures=signatures,
        first_numeric_x0=first_numeric_x0,
    )


def _locate_gridded_col(
    word: PdfWord, vlines: list[float], *, filename: str, page: int, y: float
) -> int:
    """Locate ``word`` in gridded columns, refusing any boundary straddling."""
    tol = 1.5
    for boundary in vlines[1:-1]:
        if word.x0 < boundary - tol and word.x1 > boundary + tol:
            raise refusal(
                "ambiguous_column_position",
                f"{filename}:page {page}:y={y:.1f}",
                f"cell {word.text!r} straddles column boundary at x={boundary:.1f}",
            )
    cx = (word.x0 + word.x1) / 2.0
    for idx in range(len(vlines) - 1):
        if vlines[idx] - tol <= cx <= vlines[idx + 1] + tol:
            return idx
    raise refusal(
        "ambiguous_column_position",
        f"{filename}:page {page}:y={y:.1f}",
        f"cell {word.text!r} at x=[{word.x0:.1f},{word.x1:.1f}] lies outside grid columns",
    )


def assign_row_words(
    line: PdfLine,
    layout: PdfTableLayout,
    *,
    filename: str,
) -> tuple[str, dict[int, list[str]], list[str]]:
    """Assign a visual line's words into label text, table column cells, and side text.

    Returns ``(left_label, col_words_by_index, outside_words)``.
    Raises ``ElectionFileError`` if any cell word straddles or lies ambiguously
    between two columns.
    """
    outside: list[str] = []
    inside: list[PdfWord] = []
    for w in line.words:
        if w.x0 > layout.table_x1 + 10.0 or w.x1 < layout.table_x0 - 10.0:
            outside.append(w.text)
        else:
            inside.append(w)

    if not inside:
        return "", {}, outside

    left_words = [w for w in inside if w.x1 <= layout.first_numeric_x0 + 2.0]
    left_text = " ".join(w.text for w in left_words).strip()
    is_special_label = bool(_TOTAL_ROW_RE.match(left_text) or _SHARE_ROW_RE.match(left_text))

    cols = layout.columns
    col_map: dict[int, list[str]] = {}
    tol = 1.5
    for w in inside:
        if is_special_label and w.x1 <= layout.first_numeric_x0 + 2.0:
            continue
        # Check interior column boundaries for straddling.
        for c_idx in range(len(cols) - 1):
            b = cols[c_idx].x1
            if w.x0 < b - tol and w.x1 > b + tol:
                raise refusal(
                    "ambiguous_column_position",
                    f"{filename}:page {line.page}:y={line.y0:.1f}",
                    f"cell {w.text!r} straddles boundary between "
                    f"{cols[c_idx].heading!r} and {cols[c_idx + 1].heading!r} (x={b:.1f})",
                )
            if not layout.gridded and cols[c_idx].role not in ("number", "name"):
                cx = (w.x0 + w.x1) / 2.0
                if abs(cx - b) <= 2.0:
                    raise refusal(
                        "ambiguous_column_position",
                        f"{filename}:page {line.page}:y={line.y0:.1f}",
                        f"cell {w.text!r} lies ambiguously between "
                        f"{cols[c_idx].heading!r} and {cols[c_idx + 1].heading!r}",
                    )
        cx = (w.x0 + w.x1) / 2.0
        assigned: int | None = None
        for col in cols:
            if col.x0 - tol <= cx <= col.x1 + tol:
                assigned = col.index
                break
        if assigned is None:
            raise refusal(
                "ambiguous_column_position",
                f"{filename}:page {line.page}:y={line.y0:.1f}",
                f"cell {w.text!r} at x=[{w.x0:.1f},{w.x1:.1f}] does not fall in any column",
            )
        col_map.setdefault(assigned, []).append(w.text)
    return left_text, col_map, outside
