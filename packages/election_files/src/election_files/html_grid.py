"""Safe stdlib HTML table grid extractor for local election tables.

Uses only Python's standard library ``html.parser``. No external URLs are
followed, no scripts, styles or frames are evaluated, hidden HTML/CSS elements
are excluded, and token, nesting, row and column limits are enforced.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from election_files.local_common import LocalReaderLimits, refusal

_IGNORED_ELEMENTS = frozenset({"script", "iframe", "frame", "object", "embed", "noscript"})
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
_HIDDEN_STYLE_RE = re.compile(
    r"(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|"
    r"opacity\s*:\s*0(?:\.0+)?(?:\s*;|\s*$)|"
    r"font-size\s*:\s*0(?:\.0+)?(?:px|pt|em|rem|%)?(?:\s*;|\s*$)|"
    r"(?<![a-z-])color\s*:\s*(?:white|#fff(?:fff)?(?![0-9a-f])|rgb\(\s*255\s*,\s*255\s*,\s*255\s*\)))",
    re.IGNORECASE,
)
_NON_WHITE_BG_RE = re.compile(
    r"background(?:-color)?\s*:\s*(?!\s*(?:none|transparent|white|#fff(?:fff)?(?![0-9a-f])|rgb\(\s*255\s*,\s*255\s*,\s*255\s*\)))",
    re.IGNORECASE,
)


def norm_html_ws(text: str) -> str:
    """Unescape HTML entities and collapse whitespace (including NBSP)."""
    cleaned = html.unescape(text).replace("\xa0", " ")
    return " ".join(cleaned.split())


def _is_hidden_style_block(css_body: str) -> bool:
    """Return True if a CSS declaration block hides text (display/visibility/opacity/font-size/white ink)."""
    if not _HIDDEN_STYLE_RE.search(css_body):
        return False
    # White ink on an explicitly non-white background is visible (unless another hide rule applies).
    if re.search(
        r"(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|"
        r"opacity\s*:\s*0(?:\.0+)?(?:\s*;|\s*$)|"
        r"font-size\s*:\s*0(?:\.0+)?(?:px|pt|em|rem|%)?(?:\s*;|\s*$))",
        css_body,
        re.IGNORECASE,
    ):
        return True
    return not _NON_WHITE_BG_RE.search(css_body)


def _match_simple_selector(sel: str, tag: str, elem_id: str, classes: frozenset[str]) -> bool:
    """Match a simple CSS selector (``tag``, ``.cls``, ``#id``, ``tag.cls``, ``tag#id``)."""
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


def _extract_hidden_selectors(css_text: str) -> list[tuple[str, ...]]:
    """Extract static selector chains declared hidden inside a ``<style>`` block."""
    cleaned = _CSS_COMMENT_RE.sub("", css_text)
    cleaned = cleaned.replace("<!--", "").replace("-->", "")
    chains: list[tuple[str, ...]] = []
    for match in _CSS_RULE_RE.finditer(cleaned):
        raw_sels, body = match.group(1), match.group(2)
        if not _is_hidden_style_block(body):
            continue
        for sel in raw_sels.split(","):
            tokens = [t for t in re.split(r"[\s>]+", sel.strip()) if t]
            if tokens:
                chains.append(tuple(tokens))
    return chains


def _selector_chain_matches(
    chain: tuple[str, ...],
    tag: str,
    elem_id: str,
    classes: frozenset[str],
    ancestors: list[tuple[str, str, frozenset[str], bool, bool]],
) -> bool:
    """Match a simple or descendant CSS selector chain against current element + ancestors."""
    if not _match_simple_selector(chain[-1], tag, elem_id, classes):
        return False
    if len(chain) == 1:
        return True
    need_idx = len(chain) - 2
    for anc_tag, anc_id, anc_classes, _h, _ig in reversed(ancestors):
        if _match_simple_selector(chain[need_idx], anc_tag, anc_id, anc_classes):
            need_idx -= 1
            if need_idx < 0:
                return True
    return False


def _is_hidden_element(
    tag: str,
    attrs_map: dict[str, str | None],
    hidden_selectors: list[tuple[str, ...]],
    ancestors: list[tuple[str, str, frozenset[str], bool, bool]],
) -> tuple[bool, str, frozenset[str]]:
    """Return ``(is_hidden, elem_id, classes)`` for an element and its ancestor stack."""
    elem_id = (attrs_map.get("id") or "").strip()
    classes = frozenset((attrs_map.get("class") or "").split())
    if "hidden" in attrs_map:
        return True, elem_id, classes
    if (attrs_map.get("aria-hidden") or "").strip().lower() == "true":
        return True, elem_id, classes
    style = attrs_map.get("style") or ""
    if style and _is_hidden_style_block(style):
        return True, elem_id, classes
    for chain in hidden_selectors:
        if _selector_chain_matches(chain, tag, elem_id, classes, ancestors):
            return True, elem_id, classes
    return False, elem_id, classes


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
    """Safe stdlib HTML parser extracting visible table grids with strict limits."""

    def __init__(self, *, filename: str, limits: LocalReaderLimits) -> None:
        super().__init__(convert_charrefs=True)
        self.filename = filename
        self.limits = limits
        self.tokens = 0
        self.depth = 0
        self._stack: list[tuple[str, str, frozenset[str], bool, bool]] = []
        self._in_style = False
        self._style_chunks: list[str] = []
        self._hidden_selectors: list[tuple[str, ...]] = []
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

    def _is_hidden_or_ignored(self) -> bool:
        return any(hidden or ignored for _, _, _, hidden, ignored in self._stack)

    def _parse_span(self, raw: str | None, *, kind: str, line: int) -> int:
        if raw is None or not raw.strip():
            return 1
        try:
            val = int(raw.strip())
        except ValueError:
            return 1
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
        is_void = low in _VOID_ELEMENTS
        if not is_void:
            self.depth += 1
            if self.depth > self.limits.max_nesting:
                raise refusal(
                    "nesting_limit",
                    f"{self.filename}:line {line}",
                    f"HTML nesting depth {self.depth} exceeds limit {self.limits.max_nesting}",
                )
        hidden, elem_id, classes = _is_hidden_element(
            low, attrs_map, self._hidden_selectors, self._stack
        )
        ignored = low in _IGNORED_ELEMENTS or low == "style"
        if not is_void:
            self._stack.append((low, elem_id, classes, hidden, ignored))
        if low == "style":
            self._in_style = True
            self._style_chunks = []
            return
        if low == "title":
            self._in_title = True
            return
        if self._is_hidden_or_ignored():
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
            low in ("td", "th")
            and self._in_table_depth == 1
            and self._current_row_cells is not None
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
        was_hidden_or_ignored = self._is_hidden_or_ignored()
        if low == "style" and self._in_style:
            self._hidden_selectors.extend(_extract_hidden_selectors("".join(self._style_chunks)))
            self._in_style = False
            self._style_chunks = []
        if low == "title":
            self._in_title = False
        if not was_hidden_or_ignored:
            if low in ("td", "th") and self._in_cell and self._current_row_cells is not None:
                text = norm_html_ws(" ".join(self._cell_chunks))
                self._current_row_cells.append((self._cell_colspan, self._cell_rowspan, text))
                self._in_cell = False
                self._cell_chunks = []
            elif low == "tr" and self._in_table_depth == 1 and self._current_row_cells is not None:
                self._table_rows.append((self._current_row_line or 1, self._current_row_cells))
                self._current_row_cells = None
                self._current_row_line = None
            elif low == "table" and self._in_table_depth > 0:
                self._in_table_depth -= 1

        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == low:
                del self._stack[idx:]
                self.depth = len(self._stack)
                break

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
        if self._is_hidden_or_ignored():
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
