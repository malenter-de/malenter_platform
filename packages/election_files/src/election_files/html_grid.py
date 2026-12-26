"""Safe stdlib HTML table grid extractor for local election tables.

Uses only Python's standard library ``html.parser``. No external URLs are
followed, no scripts, styles or frames are evaluated, optional closing tags
for ``td``, ``th``, ``tr``, ``thead``, ``tbody``, and ``tfoot`` follow the
HTML standard, hidden HTML/CSS/colour text is excluded by one unified
visibility rule, and token, nesting, row and column limits are enforced.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from election_files.local_common import LocalReaderLimits, refusal

_Rgb255 = tuple[int, int, int]
_DEFAULT_INK: _Rgb255 = (0, 0, 0)
_DEFAULT_BG: _Rgb255 = (255, 255, 255)

_IGNORED_ELEMENTS = frozenset({"script", "iframe", "frame", "object", "embed", "noscript"})
_TABLE_SECTION_TAGS = frozenset({"thead", "tbody", "tfoot"})
_CELL_TAGS = frozenset({"td", "th"})
_VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}", re.DOTALL)
_STRUCTURAL_HIDE_RE = re.compile(
    r"(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|"
    r"opacity\s*:\s*0(?:\.0+)?(?:\s*;|\s*$)|"
    r"font-size\s*:\s*0(?:\.0+)?(?:px|pt|em|rem|%)?(?:\s*;|\s*$))",
    re.IGNORECASE,
)
_COLOR_DECL_RE = re.compile(r"(?<![a-z-])color\s*:\s*([^;]+)", re.IGNORECASE)
_BG_DECL_RE = re.compile(r"background(?:-color)?\s*:\s*([^;]+)", re.IGNORECASE)
_RGB_FUNC_RE = re.compile(
    r"rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)",
    re.IGNORECASE,
)
_HEX6_RE = re.compile(r"^#([0-9a-f]{6})$", re.IGNORECASE)
_HEX3_RE = re.compile(r"^#([0-9a-f]{3})$", re.IGNORECASE)

_NAMED_COLORS: dict[str, _Rgb255] = {
    "white": (255, 255, 255),
    "black": (0, 0, 0),
    "windowtext": (0, 0, 0),
    "navy": (0, 0, 128),
    "blue": (0, 0, 255),
    "red": (255, 0, 0),
    "green": (0, 128, 0),
    "lime": (0, 255, 0),
    "yellow": (255, 255, 0),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "silver": (192, 192, 192),
    "maroon": (128, 0, 0),
    "purple": (128, 0, 128),
    "teal": (0, 128, 128),
    "aqua": (0, 255, 255),
    "fuchsia": (255, 0, 255),
    "olive": (128, 128, 0),
    "orange": (255, 165, 0),
}


def norm_html_ws(text: str) -> str:
    """Unescape HTML entities and collapse whitespace (including NBSP)."""
    cleaned = html.unescape(text).replace("\xa0", " ")
    return " ".join(cleaned.split())


def _parse_css_color(raw: str | None) -> _Rgb255 | None:
    """Parse a static CSS/HTML colour token into ``(r, g, b)`` or ``None`` if absent/transparent."""
    if not raw:
        return None
    token = raw.strip().split("!")[0].strip().lower()
    if not token or token in {"none", "transparent", "inherit", "initial", "auto"}:
        return None
    # Background shorthand like "#003366 no-repeat" -> inspect colour tokens.
    parts = [token, *token.split()]
    for part in parts:
        if part in _NAMED_COLORS:
            return _NAMED_COLORS[part]
        m6 = _HEX6_RE.fullmatch(part)
        if m6 is not None:
            h = m6.group(1)
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        m3 = _HEX3_RE.fullmatch(part)
        if m3 is not None:
            h = m3.group(1)
            return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16))
        mrgb = _RGB_FUNC_RE.search(part)
        if mrgb is not None:
            return (
                min(255, int(mrgb.group(1))),
                min(255, int(mrgb.group(2))),
                min(255, int(mrgb.group(3))),
            )
    mrgb_full = _RGB_FUNC_RE.search(token)
    if mrgb_full is not None:
        return (
            min(255, int(mrgb_full.group(1))),
            min(255, int(mrgb_full.group(2))),
            min(255, int(mrgb_full.group(3))),
        )
    return None


def _strip_media_print_blocks(css_text: str) -> str:
    """Remove ``@media print { ... }`` blocks so print-only rules do not hide screen content."""
    out: list[str] = []
    i = 0
    n = len(css_text)
    pat = re.compile(r"@media\b[^{]*", re.IGNORECASE)
    while i < n:
        m = pat.search(css_text, i)
        if m is None:
            out.append(css_text[i:])
            break
        out.append(css_text[i : m.start()])
        header = m.group(0).lower()
        brace = m.end()
        if brace < n and css_text[brace] == "{" and "print" in header and "screen" not in header:
            depth = 1
            j = brace + 1
            while j < n and depth > 0:
                if css_text[j] == "{":
                    depth += 1
                elif css_text[j] == "}":
                    depth -= 1
                j += 1
            i = j
        else:
            out.append(m.group(0))
            i = brace
    return "".join(out)


@dataclass(frozen=True)
class _CssRule:
    """Static CSS rule affecting structural hiding or ink/background colour."""

    chain: tuple[str, ...]
    structural_hide: bool
    ink_rgb: _Rgb255 | None
    bg_rgb: _Rgb255 | None


@dataclass(frozen=True)
class _ElemState:
    """Open HTML element frame with inherited visibility and colours."""

    tag: str
    elem_id: str
    classes: frozenset[str]
    structural_hidden: bool
    ignored: bool
    ink_rgb: _Rgb255
    bg_rgb: _Rgb255

    @property
    def is_hidden(self) -> bool:
        """Unified HTML visibility rule: hidden flag, ignored tag, or ink matching background."""
        if self.structural_hidden or self.ignored:
            return True
        return max(abs(self.ink_rgb[i] - self.bg_rgb[i]) for i in range(3)) <= 8


def _parse_style_decl(css_body: str) -> tuple[bool, _Rgb255 | None, _Rgb255 | None]:
    """Extract ``(structural_hide, ink_rgb, bg_rgb)`` from a CSS declaration body."""
    struct_hide = bool(_STRUCTURAL_HIDE_RE.search(css_body))
    ink: _Rgb255 | None = None
    for m in _COLOR_DECL_RE.finditer(css_body):
        parsed = _parse_css_color(m.group(1))
        if parsed is not None:
            ink = parsed
    bg: _Rgb255 | None = None
    for m in _BG_DECL_RE.finditer(css_body):
        parsed = _parse_css_color(m.group(1))
        if parsed is not None:
            bg = parsed
    return struct_hide, ink, bg


def _extract_css_rules(css_text: str) -> list[_CssRule]:
    """Parse static screen-applicable CSS rules from a ``<style>`` block."""
    cleaned = _CSS_COMMENT_RE.sub("", css_text).replace("<!--", "").replace("-->", "")
    cleaned = _strip_media_print_blocks(cleaned)
    rules: list[_CssRule] = []
    for match in _CSS_RULE_RE.finditer(cleaned):
        raw_sels, body = match.group(1), match.group(2)
        if "@" in raw_sels:
            continue
        struct_hide, ink, bg = _parse_style_decl(body)
        if not struct_hide and ink is None and bg is None:
            continue
        for sel in raw_sels.split(","):
            tokens = [t for t in re.split(r"[\s>]+", sel.strip()) if t]
            if tokens:
                rules.append(_CssRule(tuple(tokens), struct_hide, ink, bg))
    return rules


def _match_simple_selector(sel: str, tag: str, elem_id: str, classes: frozenset[str]) -> bool:
    part = sel.strip()
    if not part:
        return False
    if part == "*":
        return True
    if part.startswith("."):
        return part[1:] in classes
    if part.startswith("#"):
        return bool(elem_id) and elem_id == part[1:]
    if "." in part:
        t_part, c_part = part.split(".", 1)
        return (not t_part or t_part.lower() == tag) and c_part in classes
    if "#" in part:
        t_part, i_part = part.split("#", 1)
        return (not t_part or t_part.lower() == tag) and elem_id == i_part
    return part.lower() == tag


def _selector_chain_matches(
    chain: tuple[str, ...],
    tag: str,
    elem_id: str,
    classes: frozenset[str],
    ancestors: list[_ElemState],
) -> bool:
    if not _match_simple_selector(chain[-1], tag, elem_id, classes):
        return False
    if len(chain) == 1:
        return True
    need_idx = len(chain) - 2
    for anc in reversed(ancestors):
        if _match_simple_selector(chain[need_idx], anc.tag, anc.elem_id, anc.classes):
            need_idx -= 1
            if need_idx < 0:
                return True
    return False


def _compute_elem_state(
    tag: str,
    attrs_map: dict[str, str | None],
    css_rules: list[_CssRule],
    ancestors: list[_ElemState],
) -> _ElemState:
    """Compute inherited ink/background colour and visibility for an HTML element."""
    parent = ancestors[-1] if ancestors else None
    elem_id = (attrs_map.get("id") or "").strip()
    classes = frozenset((attrs_map.get("class") or "").split())

    struct_hidden = (
        (parent.structural_hidden if parent is not None else False)
        or ("hidden" in attrs_map)
        or ((attrs_map.get("aria-hidden") or "").strip().lower() == "true")
    )
    ignored = (
        (parent.ignored if parent is not None else False)
        or (tag in _IGNORED_ELEMENTS)
        or (tag == "style")
    )
    ink_rgb = parent.ink_rgb if parent is not None else _DEFAULT_INK
    bg_rgb = parent.bg_rgb if parent is not None else _DEFAULT_BG

    # HTML presentational attributes (bgcolor, <font color=...>)
    bg_attr = _parse_css_color(attrs_map.get("bgcolor"))
    if bg_attr is not None:
        bg_rgb = bg_attr
    if tag == "font":
        font_color = _parse_css_color(attrs_map.get("color"))
        if font_color is not None:
            ink_rgb = font_color

    # Matching <style> rules
    for rule in css_rules:
        if _selector_chain_matches(rule.chain, tag, elem_id, classes, ancestors):
            if rule.structural_hide:
                struct_hidden = True
            if rule.ink_rgb is not None:
                ink_rgb = rule.ink_rgb
            if rule.bg_rgb is not None:
                bg_rgb = rule.bg_rgb

    # Inline style overrides stylesheet rules
    inline_style = attrs_map.get("style") or ""
    if inline_style:
        st_hide, st_ink, st_bg = _parse_style_decl(inline_style)
        if st_hide:
            struct_hidden = True
        if st_ink is not None:
            ink_rgb = st_ink
        if st_bg is not None:
            bg_rgb = st_bg

    return _ElemState(
        tag=tag,
        elem_id=elem_id,
        classes=classes,
        structural_hidden=struct_hidden,
        ignored=ignored,
        ink_rgb=ink_rgb,
        bg_rgb=bg_rgb,
    )


@dataclass(frozen=True)
class ParsedHtmlRow:
    """One visible HTML table row expanded across colspan/rowspan."""

    line: int
    cells: tuple[str, ...]


@dataclass(frozen=True)
class ExtractedHtmlGrid:
    """Extracted visible table rows plus page title and non-table visible text."""

    rows: tuple[ParsedHtmlRow, ...]
    title_text: str
    outside_text: tuple[tuple[int, str], ...]


class _HtmlTableExtractor(HTMLParser):
    """Safe stdlib HTML parser with optional end-tag closing and unified visibility."""

    def __init__(self, *, filename: str, limits: LocalReaderLimits) -> None:
        super().__init__(convert_charrefs=True)
        self.filename = filename
        self.limits = limits
        self.tokens = 0
        self._stack: list[_ElemState] = []
        self._in_style = False
        self._style_chunks: list[str] = []
        self._css_rules: list[_CssRule] = []
        self._in_table_depth = 0
        self._table_rows: list[tuple[int, list[tuple[int, int, str]]]] = []
        self._current_row_line: int | None = None
        self._current_row_cells: list[tuple[int, int, str]] | None = None
        self._in_cell = False
        self._cell_colspan = 1
        self._cell_rowspan = 1
        self._cell_chunks: list[str] = []
        self._outside_text: list[tuple[int, str]] = []
        self._title_chunks: list[str] = []
        self._in_title = False

    def _bump_token(self) -> None:
        self.tokens += 1
        if self.tokens > self.limits.max_tokens:
            line, _ = self.getpos()
            raise refusal(
                "token_limit",
                f"{self.filename}:line {line}",
                f"HTML token count exceeds limit {self.limits.max_tokens}",
            )

    def _is_hidden_now(self) -> bool:
        return bool(self._stack and self._stack[-1].is_hidden)

    def _is_structurally_hidden_now(self) -> bool:
        return bool(self._stack and (self._stack[-1].structural_hidden or self._stack[-1].ignored))

    def _pop_to_tag(self, targets: frozenset[str]) -> bool:
        """Pop down to the nearest matching open tag within the current table."""
        for idx in range(len(self._stack) - 1, -1, -1):
            t = self._stack[idx].tag
            if t == "table":
                return False
            if t in targets:
                del self._stack[idx:]
                return True
        return False

    def _close_open_cell(self) -> None:
        if self._in_cell and self._current_row_cells is not None:
            text = norm_html_ws(" ".join(self._cell_chunks))
            self._current_row_cells.append((self._cell_colspan, self._cell_rowspan, text))
            self._in_cell = False
            self._cell_chunks = []
        self._pop_to_tag(_CELL_TAGS)

    def _close_open_row(self) -> None:
        self._close_open_cell()
        if self._in_table_depth == 1 and self._current_row_cells is not None:
            self._table_rows.append((self._current_row_line or 1, self._current_row_cells))
            self._current_row_cells = None
            self._current_row_line = None
        self._pop_to_tag(frozenset({"tr"}))

    def _close_open_section(self) -> None:
        self._close_open_row()
        self._pop_to_tag(_TABLE_SECTION_TAGS)

    def _parse_span(self, raw: str | None, *, kind: str, line: int) -> int:
        if raw is None or not raw.strip():
            return 1
        try:
            val = int(raw.strip())
        except ValueError as exc:
            raise refusal(
                "invalid_integer",
                f"{self.filename}:line {line}",
                f"invalid HTML {kind} attribute",
                snippet=raw,
            ) from exc
        if val < 1:
            return 1
        cap = self.limits.max_columns if kind == "colspan" else self.limits.max_rows
        if val > cap:
            rule = "column_limit" if kind == "colspan" else "row_limit"
            raise refusal(
                rule,
                f"{self.filename}:line {line}",
                f"HTML {kind}={val} exceeds limit {cap}",
            )
        return val

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._bump_token()
        low = tag.lower()
        line, _ = self.getpos()
        attrs_map = {k.lower(): v for k, v in attrs}

        # HTML5 optional end-tag closure rules for table elements.
        if self._in_table_depth == 1:
            if low in _CELL_TAGS:
                self._close_open_cell()
            elif low == "tr":
                self._close_open_row()
            elif low in _TABLE_SECTION_TAGS:
                self._close_open_section()

        is_void = low in _VOID_ELEMENTS
        state = _compute_elem_state(low, attrs_map, self._css_rules, self._stack)
        if not is_void:
            self._stack.append(state)
            if len(self._stack) > self.limits.max_nesting:
                raise refusal(
                    "nesting_limit",
                    f"{self.filename}:line {line}",
                    f"HTML nesting depth {len(self._stack)} exceeds limit {self.limits.max_nesting}",
                )
        if low == "style":
            self._in_style = True
            self._style_chunks = []
            return
        if low == "title":
            self._in_title = True
            return
        if self._is_structurally_hidden_now():
            return
        if low == "table":
            self._in_table_depth += 1
        elif low == "tr" and self._in_table_depth == 1:
            if len(self._table_rows) >= self.limits.max_rows:
                raise refusal(
                    "row_limit",
                    f"{self.filename}:line {line}",
                    f"HTML table rows exceed limit {self.limits.max_rows}",
                )
            self._current_row_line = line
            self._current_row_cells = []
        elif (
            low in _CELL_TAGS and self._in_table_depth == 1 and self._current_row_cells is not None
        ):
            self._in_cell = True
            self._cell_colspan = self._parse_span(
                attrs_map.get("colspan"), kind="colspan", line=line
            )
            self._cell_rowspan = self._parse_span(
                attrs_map.get("rowspan"), kind="rowspan", line=line
            )
            self._cell_chunks = []

    def handle_endtag(self, tag: str) -> None:
        self._bump_token()
        low = tag.lower()
        if low in _VOID_ELEMENTS:
            return
        if low == "style" and self._in_style:
            self._css_rules.extend(_extract_css_rules("".join(self._style_chunks)))
            self._in_style = False
            self._style_chunks = []
        if low == "title":
            self._in_title = False
        if self._in_table_depth == 1:
            if low in _CELL_TAGS:
                self._close_open_cell()
                return
            if low == "tr":
                self._close_open_row()
                return
            if low in _TABLE_SECTION_TAGS:
                self._close_open_section()
                return
            if low == "table":
                self._close_open_section()
                self._in_table_depth -= 1
        elif low == "table" and self._in_table_depth > 0:
            self._in_table_depth -= 1

        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx].tag == low:
                del self._stack[idx:]
                break

    def close(self) -> None:
        super().close()
        if self._in_table_depth == 1:
            self._close_open_section()

    def handle_data(self, data: str) -> None:
        if not data:
            return
        self._bump_token()
        if self._in_style:
            self._style_chunks.append(data)
            return
        if self._in_title:
            self._title_chunks.append(data)
            return
        if self._is_hidden_now():
            return
        if self._in_cell:
            self._cell_chunks.append(data)
        elif self._in_table_depth == 0:
            cleaned = norm_html_ws(data)
            if cleaned:
                line, _ = self.getpos()
                self._outside_text.append((line, cleaned))

    def build_grid(self) -> ExtractedHtmlGrid:
        """Expand colspan/rowspan into a rectangular grid enforcing limits."""
        pending: dict[tuple[int, int], str] = {}
        rows: list[ParsedHtmlRow] = []
        for r_idx, (line, raw_cells) in enumerate(self._table_rows):
            row_vals: list[str] = []
            col = 0
            for colspan, rowspan, text in raw_cells:
                while (r_idx, col) in pending:
                    row_vals.append(pending.pop((r_idx, col)))
                    col += 1
                if col + colspan > self.limits.max_columns:
                    raise refusal(
                        "column_limit",
                        f"{self.filename}:line {line}",
                        f"HTML table column count {col + colspan} exceeds limit {self.limits.max_columns}",
                    )
                for dc in range(colspan):
                    row_vals.append(text if dc == 0 else "")
                    for dr in range(1, rowspan):
                        if r_idx + dr < self.limits.max_rows:
                            pending[(r_idx + dr, col + dc)] = ""
                col += colspan
            while (r_idx, col) in pending:
                row_vals.append(pending.pop((r_idx, col)))
                col += 1
            rows.append(ParsedHtmlRow(line=line, cells=tuple(row_vals)))
        return ExtractedHtmlGrid(
            rows=tuple(rows),
            title_text=norm_html_ws(" ".join(self._title_chunks)),
            outside_text=tuple(self._outside_text),
        )


def extract_html_grid(text: str, *, filename: str, limits: LocalReaderLimits) -> ExtractedHtmlGrid:
    """Parse ``text`` with stdlib ``html.parser`` and return the visible table grid."""
    parser = _HtmlTableExtractor(filename=filename, limits=limits)
    parser.feed(text)
    parser.close()
    return parser.build_grid()
