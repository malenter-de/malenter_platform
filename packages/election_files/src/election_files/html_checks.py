"""Preamble extraction, extra-column notes, and sum/share verification for HTML tables."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from election_files.local_common import (
    LocalReaderLimits,
    check_share,
    normalize_area_label,
    parse_german_share,
    pure_status_from_text,
    refusal,
)
from election_files.reading import ElectionFileError, ReadingNote

if TYPE_CHECKING:
    from election_files.html_grid import ParsedHtmlRow

_BARE_HTML_TITLE_RE = re.compile(
    r"(?:(?:gemeinde|kreis|kreistags|landtags|bundestags|europa|"
    r"b(?:ü|ue)rgermeister(?:in)?-?|bm-|landrats)wahl(?:en)?"
    r"(?:\s+(?:am\s+)?(?:\d{1,2}\.\s*(?:\d{1,2}\.|[A-Za-zÄÖÜäöüß]+)\s*\d{4}|\d{4}))?|"
    r"vorläufiges\s+endergebnis|endergebnis|endgültiges\s+ergebnis|zwischenergebnis)",
    re.IGNORECASE,
)


def find_html_area_heading(
    header_rows: tuple[ParsedHtmlRow, ...],
    *,
    area_name: str | None = None,
    filename: str = "",
) -> tuple[str | None, list[str], list[tuple[int, str]]]:
    """Separate the printed municipality heading from other preamble texts and remarks."""
    candidates: list[str] = []
    all_texts: list[str] = []
    row_texts: list[tuple[int, list[str]]] = []
    for row in header_rows:
        non_empty = [c.strip() for c in row.cells if c.strip()]
        if not non_empty:
            continue
        all_texts.extend(non_empty)
        row_texts.append((row.line, non_empty))
        if len(non_empty) == 1:
            txt = non_empty[0]
            if not _BARE_HTML_TITLE_RE.fullmatch(txt) and pure_status_from_text(txt) == "unstated":
                candidates.append(txt)
    area_heading: str | None = None
    if area_name is not None:
        if candidates:
            target = normalize_area_label(area_name)
            matched = [c for c in candidates if normalize_area_label(c) == target]
            if not matched:
                raise refusal(
                    "area_name_mismatch",
                    filename,
                    f"caller area_name {area_name!r} disagrees with table headings {candidates!r}",
                )
            area_heading = matched[0]
    elif len(candidates) == 1:
        area_heading = candidates[0]
    preamble_remarks: list[tuple[int, str]] = []
    for line, cells in row_texts:
        for txt in cells:
            if (
                txt == area_heading
                or _BARE_HTML_TITLE_RE.fullmatch(txt)
                or pure_status_from_text(txt) != "unstated"
            ):
                continue
            preamble_remarks.append((line, txt))
    return area_heading, all_texts, preamble_remarks


def collect_extra_col_notes(
    row: ParsedHtmlRow,
    *,
    votes_col: int,
    share_col: int | None,
    seats_col: int | None,
    header_cells: tuple[str, ...],
    row_label: str,
    ref: str,
    notes: list[ReadingNote],
) -> None:
    """Emit a ``source_remark`` note for any non-empty cell in an extra table column."""
    known_cols = {votes_col, share_col, seats_col}
    for c_idx in range(votes_col + 1, len(row.cells)):
        if c_idx in known_cols:
            continue
        val = row.cells[c_idx].strip()
        if not val:
            continue
        col_hdr = header_cells[c_idx].strip() if c_idx < len(header_cells) else f"col {c_idx + 1}"
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Extra table column ({col_hdr or f'col {c_idx + 1}'} / {row_label}): {val!r}",
                source_ref=ref,
            )
        )


def verify_html_totals_and_shares(
    *,
    filename: str,
    turnout_vals: dict[str, int],
    turnout_shares: list[tuple[str, str, int, int, str]],
    option_rows: list[tuple[int, str, int | None, str, int | None]],
    total_row: tuple[int, int, str, int | None] | None,
    notes: list[ReadingNote],
) -> None:
    """Verify turnout/option sums against printed totals and check printed shares."""
    voters = turnout_vals["voters"]
    invalid = turnout_vals.get("invalid")
    valid = turnout_vals.get("valid")
    if invalid is not None and valid is not None and invalid + valid != voters:
        raise refusal(
            "column_sum_mismatch",
            filename,
            f"invalid ({invalid}) + valid ({valid}) != voters ({voters})",
        )

    sum_option_votes = sum(item[2] for item in option_rows if item[2] is not None)
    if total_row is not None:
        tot_line, tot_votes, tot_share, tot_seats = total_row
        tot_ref = f"{filename}:line {tot_line}"
        if sum_option_votes != tot_votes:
            raise refusal(
                "column_sum_mismatch",
                tot_ref,
                f"sum of option votes ({sum_option_votes}) != printed total ({tot_votes})",
            )
        if valid is not None and tot_votes != valid:
            raise refusal(
                "column_sum_mismatch",
                tot_ref,
                f"printed total ({tot_votes}) != valid votes ({valid})",
            )
        if tot_seats is not None:
            sum_option_seats = sum(item[4] or 0 for item in option_rows)
            if sum_option_seats != tot_seats:
                raise refusal(
                    "column_sum_mismatch",
                    tot_ref,
                    f"sum of option seats ({sum_option_seats}) != printed total seats ({tot_seats})",
                )
        if tot_share:
            if valid:
                _, tot_dp = parse_german_share(tot_share, place=tot_ref)
                mismatch = check_share(
                    tot_share,
                    numerator=tot_votes,
                    denominator=valid,
                    decimal_places=tot_dp,
                    label="Gesamt",
                    source_ref=tot_ref,
                )
                if mismatch is not None:
                    notes.append(mismatch)
            else:
                notes.append(
                    ReadingNote(
                        code="source_remark",
                        message=(
                            f"Unchecked printed share (Gesamt): {tot_share!r} "
                            "(valid votes denominator unavailable)"
                        ),
                        source_ref=tot_ref,
                    )
                )
    elif valid is not None and sum_option_votes != valid:
        raise refusal(
            "column_sum_mismatch",
            filename,
            f"sum of option votes ({sum_option_votes}) != valid votes ({valid})",
        )

    for label, raw_share, num, den, ref in turnout_shares:
        _, dp = parse_german_share(raw_share, place=ref)
        mismatch = check_share(
            raw_share,
            numerator=num,
            denominator=den,
            decimal_places=dp,
            label=label,
            source_ref=ref,
        )
        if mismatch is not None:
            notes.append(mismatch)


# ---------------------------------------------------------------------------
# Strict real-file HTML style allowlist (archived spreadsheet-exported HTML)
# ---------------------------------------------------------------------------

_SAFE_STYLE_PROPS = frozenset(
    {
        "border",
        "border-bottom",
        "border-collapse",
        "border-color",
        "border-left",
        "border-right",
        "border-spacing",
        "border-style",
        "border-top",
        "border-width",
        "font-family",
        "font-style",
        "font-variant",
        "font-weight",
        "overflow-wrap",
        "padding",
        "padding-bottom",
        "padding-left",
        "padding-right",
        "padding-top",
        "size",
        "table-layout",
        "text-align",
        "vertical-align",
        "white-space",
        "word-wrap",
    }
)
_MARGIN_PROPS = frozenset({"margin", "margin-bottom", "margin-left", "margin-right", "margin-top"})
_SIZE_PROPS = frozenset({"height", "width"})
_ALLOWED_INK_NAMES = frozenset(
    {
        "black",
        "blue",
        "brown",
        "darkblue",
        "darkgray",
        "darkgreen",
        "darkgrey",
        "darkred",
        "dimgray",
        "dimgrey",
        "gray",
        "green",
        "grey",
        "maroon",
        "navy",
        "olive",
        "orange",
        "purple",
        "red",
        "teal",
        "windowtext",
    }
)
_FONT_SIZE_KEYWORDS = frozenset(
    {"xx-small", "x-small", "small", "medium", "large", "x-large", "xx-large", "smaller", "larger"}
)
_SIMPLE_SELECTOR_RE = re.compile(r"^(?:[a-z][a-z0-9]*|\.[A-Za-z_][A-Za-z0-9_-]*)$")
_AT_RULE_NAME_RE = re.compile(r"^@[A-Za-z0-9_-]+")
_HEX_3_RE = re.compile(r"^#([0-9a-f]{3})$")
_HEX_6_RE = re.compile(r"^#([0-9a-f]{6})$")
_RGB_COMMA_RE = re.compile(r"^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$")
_POSITIVE_LEN_RE = re.compile(r"^\+?(\d+(?:\.\d+)?|\.\d+)\s*(?:px|pt|em|rem|%|in|cm|mm|pc|ex|ch)?$")
_NEG_NUM_RE = re.compile(r"(?:^|\s)-\s*(?:\d|\.)")
_IMPORTANT_RE = re.compile(r"\s*!\s*important\s*$", re.IGNORECASE)
_COMMON_HTML_TAGS = frozenset(
    {"body", "font", "head", "html", "meta", "table", "td", "title", "tr"}
)
HTML_TABLE_ELEMENTS = _COMMON_HTML_TAGS | frozenset(
    {
        "b",
        "br",
        "caption",
        "col",
        "colgroup",
        "div",
        "em",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "i",
        "link",
        "p",
        "small",
        "span",
        "strong",
        "style",
        "sub",
        "sup",
        "tbody",
        "tfoot",
        "th",
        "thead",
        "u",
    }
)
PCWAHL_HTML_ELEMENTS = _COMMON_HTML_TAGS | frozenset(
    {"a", "form", "img", "option", "script", "select"}
)


def check_allowed_html_element(
    tag: str, allowed: frozenset[str], *, filename: str, line: int
) -> None:
    """Shared HTML element allowlist gate for both spreadsheet HTML and PC-Wahl HTML."""
    if tag not in allowed:
        raise style_err(filename, line, f"HTML element <{tag}> is not supported")


def style_err(filename: str, line: int, detail: str) -> ElectionFileError:
    """Build an ``[unsupported_style]`` refusal naming file, line, and construct."""
    return refusal("unsupported_style", f"{filename}:line {line}", detail)


def _has_unquoted_backslash(text: str) -> bool:
    quote, idx = "", 0
    while idx < len(text):
        ch = text[idx]
        if quote:
            if ch == "\\" and idx + 1 < len(text):
                idx += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "\\":
            return True
        idx += 1
    return False


def _parse_rgb_triplet(val: str) -> tuple[int, int, int] | None:
    m3 = _HEX_3_RE.fullmatch(val)
    if m3 is not None:
        r, g, b = (int(ch * 2, 16) for ch in m3.group(1))
        return (r, g, b)
    m6 = _HEX_6_RE.fullmatch(val)
    if m6 is not None:
        h = m6.group(1)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    mrgb = _RGB_COMMA_RE.fullmatch(val)
    if mrgb is not None:
        r, g, b = int(mrgb.group(1)), int(mrgb.group(2)), int(mrgb.group(3))
        if max(r, g, b) <= 255:
            return (r, g, b)
    return None


def validate_ink_color(raw_val: str, *, filename: str, line: int) -> None:
    """Allow only ``windowtext`` or dark/saturated ink (disjoint from light backgrounds)."""
    val = _IMPORTANT_RE.sub("", raw_val).strip().lower()
    if val in _ALLOWED_INK_NAMES:
        return
    rgb = _parse_rgb_triplet(val)
    if rgb is not None and min(rgb) < 160:
        return
    raise style_err(
        filename, line, f"CSS property 'color' value {raw_val.strip()!r} is not supported"
    )


def _validate_light_bg(prop: str, raw_val: str, *, filename: str, line: int) -> None:
    """Allow only transparent/white/light-pastel backgrounds used by spreadsheet exports."""
    val = _IMPORTANT_RE.sub("", raw_val).strip().lower()
    if val in {"transparent", "none", "white"}:
        return
    rgb = _parse_rgb_triplet(val)
    if rgb is not None and min(rgb) >= 180:
        return
    raise style_err(
        filename, line, f"CSS property {prop!r} value {raw_val.strip()!r} is not supported"
    )


def _is_positive_length(val: str) -> bool:
    match = _POSITIVE_LEN_RE.fullmatch(val)
    return match is not None and float(match.group(1)) > 0.0


def _split_declarations(text: str, *, start_line: int) -> list[tuple[int, str]]:
    decls: list[tuple[int, str]] = []
    cur: list[str] = []
    cur_line = line = start_line
    quote, idx = "", 0
    while idx < len(text):
        ch = text[idx]
        if ch == "\n":
            line += 1
        if quote:
            cur.append(ch)
            if ch == "\\" and idx + 1 < len(text):
                idx += 1
                line += int(text[idx] == "\n")
                cur.append(text[idx])
            elif ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            if not cur or all(c.isspace() for c in cur):
                cur_line = line
            quote = ch
            cur.append(ch)
        elif ch == ";":
            chunk = "".join(cur).strip()
            if chunk:
                decls.append((cur_line, chunk))
            cur, cur_line = [], line
        else:
            if not ch.isspace() and (not cur or all(c.isspace() for c in cur)):
                cur_line = line
            cur.append(ch)
        idx += 1
    chunk = "".join(cur).strip()
    if chunk:
        decls.append((cur_line, chunk))
    return decls


def validate_declarations(
    text: str, *, filename: str, start_line: int, for_col: bool = False
) -> None:
    """Validate every CSS declaration against the real-file allowlist."""
    for decl_line, decl in _split_declarations(text, start_line=start_line):
        if ":" not in decl:
            raise style_err(
                filename, decl_line, f"malformed CSS declaration {decl!r} is not supported"
            )
        prop_raw, val_raw = decl.split(":", 1)
        prop = prop_raw.strip().lower()
        if (
            "/*" in prop_raw
            or "/*" in val_raw
            or "\\" in prop_raw
            or _has_unquoted_backslash(val_raw)
        ):
            raise style_err(
                filename,
                decl_line,
                f"CSS property {prop or decl!r} uses unsupported comment/escape",
            )
        val = _IMPORTANT_RE.sub("", val_raw).strip().lower()
        if for_col:
            if prop.startswith("mso-") or (
                prop == "width" and (val == "auto" or _is_positive_length(val))
            ):
                continue
            raise style_err(filename, decl_line, f"CSS property {prop!r} on <col> is not supported")
        if prop.startswith("mso-") or prop in _SAFE_STYLE_PROPS:
            continue
        if prop == "color":
            validate_ink_color(val_raw, filename=filename, line=decl_line)
            continue
        if prop in {"background", "background-color"}:
            _validate_light_bg(prop, val_raw, filename=filename, line=decl_line)
            continue
        if prop == "text-decoration":
            if "line-through" not in val:
                continue
            raise style_err(
                filename,
                decl_line,
                f"CSS property 'text-decoration' value {val_raw.strip()!r} is not supported",
            )
        if prop == "font-size":
            if val in _FONT_SIZE_KEYWORDS or _is_positive_length(val):
                continue
            raise style_err(
                filename,
                decl_line,
                f"CSS property 'font-size' value {val_raw.strip()!r} is not supported",
            )
        if prop in _SIZE_PROPS:
            if val == "auto" or _is_positive_length(val):
                continue
            raise style_err(
                filename,
                decl_line,
                f"CSS property {prop!r} value {val_raw.strip()!r} is not supported",
            )
        if prop in _MARGIN_PROPS:
            if _NEG_NUM_RE.search(val) is None:
                continue
            raise style_err(
                filename, decl_line, f"CSS property {prop!r} negative value is not supported"
            )
        raise style_err(filename, decl_line, f"CSS property {prop!r} is not supported")


def is_excel_spacer_tr_style(inline_style: str) -> bool:
    """Return True only for Excel's plain ``display:none`` spacer ``<tr>`` style."""
    if "/*" in inline_style or "\\" in inline_style:
        return False
    saw_display_none = False
    for _, decl in _split_declarations(inline_style, start_line=1):
        if ":" not in decl:
            return False
        prop_raw, val_raw = decl.split(":", 1)
        prop = prop_raw.strip().lower()
        val = _IMPORTANT_RE.sub("", val_raw).strip().lower()
        if prop == "display" and val == "none":
            saw_display_none = True
        elif not prop.startswith("mso-"):
            return False
    return saw_display_none


def _find_block_end(text: str, start: int) -> int:
    quote, idx = "", start
    while idx < len(text):
        ch = text[idx]
        if quote:
            if ch == "\\" and idx + 1 < len(text):
                idx += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "{":
            return -2
        elif ch == "}":
            return idx
        idx += 1
    return -1


def validate_style_block(
    css_text: str,
    *,
    filename: str,
    start_line: int,
    limits: LocalReaderLimits,
    rule_count: int,
) -> int:
    """Validate one ``<style>`` block against the strict real-file CSS allowlist."""
    idx, line, n = 0, start_line, len(css_text)
    while idx < n and css_text[idx].isspace():
        line += int(css_text[idx] == "\n")
        idx += 1
    if css_text.startswith("<!--", idx):
        idx += 4
    end = n
    while end > idx and css_text[end - 1].isspace():
        end -= 1
    if css_text[idx:end].endswith("-->"):
        end -= 3

    while idx < end:
        while idx < end and css_text[idx].isspace():
            line += int(css_text[idx] == "\n")
            idx += 1
        if idx >= end:
            break
        if css_text.startswith("/*", idx):
            raise style_err(filename, line, "CSS comments are not supported")
        rule_line = line
        rule_count += 1
        if rule_count > limits.max_css_rules:
            raise refusal(
                "css_rule_limit",
                f"{filename}:line {rule_line}",
                f"CSS rule count {rule_count} exceeds limit {limits.max_css_rules}",
            )
        if css_text[idx] == "@":
            m_at = _AT_RULE_NAME_RE.match(css_text[idx:end])
            at_name = m_at.group(0) if m_at is not None else "@"
            if at_name.lower() != "@page":
                raise style_err(filename, rule_line, f"CSS at-rule {at_name!r} is not supported")
            brace = css_text.find("{", idx, end)
            if brace == -1:
                raise style_err(filename, rule_line, "CSS @page rule missing block")
        else:
            brace = css_text.find("{", idx, end)
            semi = css_text.find(";", idx, end)
            if brace == -1 or (semi != -1 and semi < brace):
                raise style_err(filename, rule_line, "CSS rule missing selector block")
            prelude = css_text[idx:brace]
            if "/*" in prelude or "\\" in prelude:
                raise style_err(filename, rule_line, "CSS selector uses unsupported comment/escape")
            for raw_sel in prelude.split(","):
                sel = raw_sel.strip()
                if not sel or _SIMPLE_SELECTOR_RE.fullmatch(sel) is None:
                    raise style_err(filename, rule_line, f"CSS selector {sel!r} is not supported")
        body_line = rule_line + css_text.count("\n", idx, brace)
        close = _find_block_end(css_text[:end], brace + 1)
        if close < 0:
            raise style_err(filename, body_line, "CSS rule block is malformed or nested")
        validate_declarations(css_text[brace + 1 : close], filename=filename, start_line=body_line)
        line = body_line + css_text.count("\n", brace + 1, close + 1)
        idx = close + 1
    return rule_count
