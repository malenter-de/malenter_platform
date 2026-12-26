"""Safe stdlib HTML table grid extractor for local election tables.

Uses only Python's standard library ``html.parser`` in a single pass with a
strict allowlist derived from archived spreadsheet-exported HTML tables:

- No external URLs are followed; ``<script>`` and ``<iframe>`` are ignored.
- Optional closing tags for ``td``, ``th``, ``tr``, ``thead``, ``tbody``, and
  ``tfoot`` follow the HTML standard.
- There is no CSS cascade or hiding engine: every ``<style>`` rule and inline
  ``style`` attribute is validated by ``html_checks``, and any unsupported
  at-rule, complex selector, hiding/moving property, white or transparent ink,
  or hiding element/attribute ends the reading with ``[unsupported_style]``,
  the construct/property name, and the line number.
- The only accepted hiding style is Excel's empty column-width spacer row
  ``<tr height=0 style="display:none">`` containing no text; no cell is ever
  dropped from a row that is read.
- Token, nesting, row, column, CSS-rule, and styled-element limits are enforced.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from html.parser import HTMLParser

from election_files.html_checks import (
    HTML_TABLE_ELEMENTS,
    check_allowed_html_element,
    is_excel_spacer_tr_style,
    style_err,
    validate_declarations,
    validate_ink_color,
    validate_style_block,
)
from election_files.local_common import LocalReaderLimits, refusal

_IGNORED_ELEMENTS = frozenset({"script", "iframe"})
_TABLE_SECTION_TAGS = frozenset({"thead", "tbody", "tfoot"})
_CELL_TAGS = frozenset({"td", "th"})
_OUTSIDE_BLOCK_TAGS = frozenset(
    {"h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "li", "header", "footer", "section", "article"}
)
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


def norm_html_ws(text: str) -> str:
    """Unescape HTML entities and collapse whitespace (including NBSP)."""
    return " ".join(html.unescape(text).replace("\xa0", " ").split())


@dataclass(frozen=True)
class ParsedHtmlRow:
    """One visible HTML table row expanded across colspan/rowspan."""

    line: int
    cells: tuple[str, ...]


@dataclass(frozen=True)
class ExtractedHtmlGrid:
    """Extracted visible table rows plus page title, non-table text, and linked stylesheets."""

    rows: tuple[ParsedHtmlRow, ...]
    title_text: str
    outside_text: tuple[tuple[int, str], ...]
    external_stylesheets: tuple[tuple[int, str], ...] = ()


class _HtmlTableExtractor(HTMLParser):
    """Single-pass stdlib HTML table extractor enforcing the real-file style allowlist."""

    def __init__(self, *, filename: str, limits: LocalReaderLimits) -> None:
        super().__init__(convert_charrefs=True)
        self.filename = filename
        self.limits = limits
        self._tokens = self._css_rules = self._styled_elements = self._ignored_depth = 0
        self._stack: list[str] = []
        self._in_style = self._in_title = False
        self._style_line = self._outside_block_line = self._tr_line = 1
        self._style_chunks: list[str] = []
        self._title_chunks: list[str] = []
        self._outside_text: list[tuple[int, str]] = []
        self._outside_block_chunks: list[str] | None = None
        self._external_stylesheets: list[tuple[int, str]] = []
        self._table_depth = 0
        self._in_tr = self._in_cell = self._in_caption = False
        self._nested_table_chunks: list[str] = []
        self._nested_table_line = 1
        self._spacer_tr_line: int | None = None
        self._cur_row: list[tuple[int, int, str]] = []
        self._cell_colspan = self._cell_rowspan = 1
        self._cell_chunks: list[str] = []
        self._table_rows: list[tuple[int, list[tuple[int, int, str]]]] = []

    def _bump_tokens(self, line: int) -> None:
        self._tokens += 1
        if self._tokens > self.limits.max_tokens:
            raise refusal(
                "token_limit",
                f"{self.filename}:line {line}",
                f"HTML token count exceeds limit {self.limits.max_tokens}",
            )

    def _flush_outside_block(self) -> None:
        if self._outside_block_chunks is None:
            return
        cleaned = norm_html_ws(" ".join(self._outside_block_chunks))
        if cleaned:
            self._outside_text.append((self._outside_block_line, cleaned))
        self._outside_block_chunks = None

    def _close_current_cell(self) -> None:
        if not self._in_cell:
            return
        if self._spacer_tr_line is None:
            self._cur_row.append(
                (self._cell_colspan, self._cell_rowspan, norm_html_ws(" ".join(self._cell_chunks)))
            )
        self._in_cell, self._cell_chunks = False, []

    def _close_current_row(self) -> None:
        if not self._in_tr:
            return
        self._close_current_cell()
        if self._spacer_tr_line is None:
            if len(self._table_rows) + 1 > self.limits.max_rows:
                raise refusal(
                    "row_limit",
                    f"{self.filename}:line {self._tr_line}",
                    f"HTML table row count exceeds limit {self.limits.max_rows}",
                )
            self._table_rows.append((self._tr_line, self._cur_row))
        self._in_tr, self._spacer_tr_line, self._cur_row = False, None, []

    def _pop_until(self, stop_tags: frozenset[str]) -> None:
        while self._stack and self._stack[-1] in stop_tags:
            popped = self._stack.pop()
            if popped in _CELL_TAGS:
                self._close_current_cell()
            elif popped == "tr":
                self._close_current_row()

    def _parse_span(self, raw: str | None, *, attr: str, line: int) -> int:
        if raw is None or not raw.strip():
            return 1
        cleaned = raw.strip()
        if not (cleaned.isascii() and cleaned.isdigit()) or len(cleaned) > 10:
            raise refusal(
                "invalid_html_span", f"{self.filename}:line {line}", f"non-integer {attr}={raw!r}"
            )
        val = int(cleaned)
        if val < 1 or val > self.limits.max_columns:
            raise refusal(
                "invalid_html_span", f"{self.filename}:line {line}", f"unbounded {attr}={val}"
            )
        return val

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        line, _ = self.getpos()
        self._bump_tokens(line)

        if self._ignored_depth > 0:
            self._ignored_depth += int(low in _IGNORED_ELEMENTS)
            return
        if low in _IGNORED_ELEMENTS:
            self._ignored_depth = 1
            return
        check_allowed_html_element(low, HTML_TABLE_ELEMENTS, filename=self.filename, line=line)

        attrs_map = {k.lower(): v for k, v in attrs}
        if "hidden" in attrs_map:
            raise style_err(self.filename, line, "HTML attribute 'hidden' is not supported")
        if "bgcolor" in attrs_map:
            raise style_err(self.filename, line, "HTML attribute 'bgcolor' is not supported")
        if low == "body" and "text" in attrs_map:
            raise style_err(self.filename, line, "HTML attribute 'text' on <body> is not supported")
        if (attrs_map.get("aria-hidden") or "").strip().lower() == "true":
            raise style_err(
                self.filename, line, "HTML attribute 'aria-hidden=\"true\"' is not supported"
            )
        if "style" in attrs_map or "class" in attrs_map or (low == "font" and "color" in attrs_map):
            self._styled_elements += 1
            if self._styled_elements > self.limits.max_styled_elements:
                raise refusal(
                    "styled_element_limit",
                    f"{self.filename}:line {line}",
                    f"styled element count {self._styled_elements} exceeds limit {self.limits.max_styled_elements}",
                )

        if low == "link":
            rel_tokens = (attrs_map.get("rel") or "").lower().split()
            allowed_rels = {"file-list", "edit-time-data", "ole-object-data", "stylesheet"}
            if not rel_tokens or any(tok not in allowed_rels for tok in rel_tokens):
                raise style_err(
                    self.filename,
                    line,
                    f"HTML <link rel={(attrs_map.get('rel') or '')!r}> is not supported",
                )
            if "stylesheet" in rel_tokens:
                self._external_stylesheets.append(
                    (line, (attrs_map.get("href") or "").strip() or "(unnamed)")
                )
            return
        if low == "style":
            self._in_style, self._style_line, self._style_chunks = True, line, []
            return
        if low == "font" and attrs_map.get("color"):
            validate_ink_color(attrs_map["color"] or "", filename=self.filename, line=line)

        inline_style = (attrs_map.get("style") or "").strip()
        is_spacer_tr = (
            bool(inline_style)
            and low == "tr"
            and (attrs_map.get("height") or "").strip() == "0"
            and is_excel_spacer_tr_style(inline_style)
        )
        if inline_style and not is_spacer_tr:
            validate_declarations(
                inline_style, filename=self.filename, start_line=line, for_col=(low == "col")
            )
        for dim_attr in ("width", "height"):
            if dim_attr in attrs_map and not (low == "tr" and is_spacer_tr):
                dim_val = (attrs_map[dim_attr] or "").strip().lower()
                if dim_val in {"0", "0px", "0pt", "0%"}:
                    raise style_err(
                        self.filename, line, f"HTML attribute '{dim_attr}=0' is not supported"
                    )

        if self._table_depth == 1:
            if low in _CELL_TAGS:
                self._pop_until(_CELL_TAGS)
            elif low == "tr":
                self._pop_until(_CELL_TAGS | {"tr"})
            elif low in _TABLE_SECTION_TAGS:
                self._pop_until(_CELL_TAGS | {"tr"} | _TABLE_SECTION_TAGS)

        if low not in _VOID_ELEMENTS:
            self._stack.append(low)
            if len(self._stack) > self.limits.max_nesting:
                raise refusal(
                    "nesting_limit",
                    f"{self.filename}:line {line}",
                    f"HTML nesting depth {len(self._stack)} exceeds limit {self.limits.max_nesting}",
                )

        if low == "title":
            self._in_title = True
            return
        if self._table_depth == 0 and low in _OUTSIDE_BLOCK_TAGS:
            self._flush_outside_block()
            self._outside_block_chunks, self._outside_block_line = [], line
        if low == "table":
            self._flush_outside_block()
            if self._table_depth == 1:
                self._nested_table_chunks, self._nested_table_line = [], line
            self._table_depth += 1
        elif low == "caption" and self._table_depth == 1:
            self._flush_outside_block()
            self._outside_block_chunks, self._outside_block_line, self._in_caption = [], line, True
        elif low == "tr" and self._table_depth == 1:
            self._in_tr, self._tr_line, self._cur_row = True, line, []
            self._spacer_tr_line = line if is_spacer_tr else None
        elif low in _CELL_TAGS and self._table_depth == 1 and self._in_tr:
            self._in_cell, self._cell_chunks = True, []
            self._cell_colspan = self._parse_span(
                attrs_map.get("colspan"), attr="colspan", line=line
            )
            self._cell_rowspan = self._parse_span(
                attrs_map.get("rowspan"), attr="rowspan", line=line
            )
        elif low == "br":
            if self._in_cell:
                self._cell_chunks.append(" ")
            elif self._outside_block_chunks is not None:
                self._outside_block_chunks.append(" ")

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        line, _ = self.getpos()
        self._bump_tokens(line)

        if self._ignored_depth > 0:
            self._ignored_depth -= int(low in _IGNORED_ELEMENTS)
            return
        if low == "style" and self._in_style:
            self._css_rules = validate_style_block(
                "".join(self._style_chunks),
                filename=self.filename,
                start_line=self._style_line,
                limits=self.limits,
                rule_count=self._css_rules,
            )
            self._in_style, self._style_chunks = False, []
            return
        if low == "title":
            self._in_title = False
        if low == "caption" and self._in_caption:
            self._flush_outside_block()
            self._in_caption = False
        if self._table_depth == 0 and low in _OUTSIDE_BLOCK_TAGS:
            self._flush_outside_block()

        if low in self._stack:
            while self._stack:
                popped = self._stack.pop()
                if popped in _CELL_TAGS and self._table_depth == 1:
                    self._close_current_cell()
                elif popped == "tr" and self._table_depth == 1:
                    self._close_current_row()
                elif popped == "caption" and self._in_caption:
                    self._flush_outside_block()
                    self._in_caption = False
                elif popped == "table":
                    if self._table_depth == 1:
                        self._close_current_row()
                    elif self._table_depth == 2 and self._nested_table_chunks:
                        nested = norm_html_ws(" ".join(self._nested_table_chunks))
                        if nested:
                            self._outside_text.append((self._nested_table_line, nested))
                        self._nested_table_chunks = []
                    self._table_depth = max(0, self._table_depth - 1)
                if popped == low:
                    break

    def handle_data(self, data: str) -> None:
        if not data or self._ignored_depth > 0:
            return
        if self._in_style:
            self._style_chunks.append(data)
            return
        if self._in_title:
            self._title_chunks.append(data)
            return
        if self._spacer_tr_line is not None:
            if data.strip():
                raise style_err(
                    self.filename,
                    self._spacer_tr_line,
                    "CSS property 'display' on non-empty <tr> is not supported",
                )
            return
        if self._in_caption and self._outside_block_chunks is not None:
            self._outside_block_chunks.append(data)
        elif self._table_depth >= 2:
            self._nested_table_chunks.append(data)
        elif self._in_cell and self._table_depth == 1:
            self._cell_chunks.append(data)
        elif self._outside_block_chunks is not None:
            self._outside_block_chunks.append(data)
        else:
            cleaned = norm_html_ws(data)
            if cleaned:
                line, _ = self.getpos()
                self._outside_text.append((line, cleaned))

    def build_grid(self) -> ExtractedHtmlGrid:
        """Expand colspan/rowspan into a rectangular grid enforcing limits."""
        self._flush_outside_block()
        self._close_current_row()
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
            external_stylesheets=tuple(self._external_stylesheets),
        )


def extract_html_grid(text: str, *, filename: str, limits: LocalReaderLimits) -> ExtractedHtmlGrid:
    """Parse ``text`` with stdlib ``html.parser`` and return the visible table grid."""
    parser = _HtmlTableExtractor(filename=filename, limits=limits)
    parser.feed(text)
    parser.close()
    return parser.build_grid()
