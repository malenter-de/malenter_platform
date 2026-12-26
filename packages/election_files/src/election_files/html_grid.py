"""Safe stdlib HTML table grid extractor for local election tables.

Uses only Python's standard library ``html.parser``. No external URLs are
followed, no scripts, styles or frames are evaluated, optional closing tags
for ``td``, ``th``, ``tr``, ``thead``, ``tbody``, and ``tfoot`` follow the
HTML standard, hidden HTML/CSS/colour text (including trailing ``<style>``
blocks and ``<template>`` elements) is excluded by one unified visibility rule,
and token, nesting, row and column limits are enforced.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, replace
from html.parser import HTMLParser

from election_files.html_css import (
    CssRule,
    Rgb255,
    blend_over_bg,
    extract_css_rules,
    matches_simple_selector,
    parse_css_color,
    parse_style_decl,
)
from election_files.local_common import LocalReaderLimits, refusal

_DEFAULT_INK: Rgb255 = (0, 0, 0)
_DEFAULT_BG: Rgb255 = (255, 255, 255)

_IGNORED_ELEMENTS = frozenset(
    {"script", "iframe", "frame", "object", "embed", "noscript", "template"}
)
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
    cleaned = html.unescape(text).replace("\xa0", " ")
    return " ".join(cleaned.split())


@dataclass(frozen=True)
class _ElemState:
    """Open HTML element frame with inherited visibility, attributes and colours."""

    tag: str
    elem_id: str
    classes: frozenset[str]
    attrs: dict[str, str | None]
    child_index: int
    structural_hidden: bool
    ignored: bool
    ink_rgb: Rgb255
    bg_rgb: Rgb255
    counted_table: bool = False

    @property
    def is_hidden(self) -> bool:
        """Unified HTML visibility rule: hidden flag, ignored tag, or ink matching background."""
        if self.structural_hidden or self.ignored:
            return True
        return max(abs(self.ink_rgb[i] - self.bg_rgb[i]) for i in range(3)) <= 8


def _selector_chain_matches(
    rule: CssRule,
    *,
    tag: str,
    elem_id: str,
    classes: frozenset[str],
    attrs: dict[str, str | None],
    child_index: int,
    ancestors: list[_ElemState],
) -> bool:
    last_sel, last_direct = rule.chain[-1]
    if not matches_simple_selector(
        last_sel,
        tag=tag,
        elem_id=elem_id,
        classes=classes,
        attrs=attrs,
        child_index=child_index,
    ):
        return False
    if len(rule.chain) == 1:
        return True
    anc_idx = len(ancestors) - 1
    need_direct = last_direct
    for pos in range(len(rule.chain) - 2, -1, -1):
        sel, prev_direct = rule.chain[pos]
        matched = False
        while anc_idx >= 0:
            anc = ancestors[anc_idx]
            anc_idx -= 1
            if matches_simple_selector(
                sel,
                tag=anc.tag,
                elem_id=anc.elem_id,
                classes=anc.classes,
                attrs=anc.attrs,
                child_index=anc.child_index,
            ):
                matched = True
                break
            if need_direct:
                return False
        if not matched:
            return False
        need_direct = prev_direct
    return True


def _compute_elem_state(
    tag: str,
    attrs_map: dict[str, str | None],
    css_rules: list[CssRule],
    ancestors: list[_ElemState],
    *,
    child_index: int,
    filename: str,
    line: int,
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

    bg_attr, bg_ok = parse_css_color(attrs_map.get("bgcolor"), is_background=True)
    if not bg_ok:
        raise refusal(
            "undecidable_text_visibility",
            f"{filename}:line {line}",
            f"unsupported HTML bgcolor value {attrs_map.get('bgcolor')!r}",
        )
    if bg_attr is not None and bg_attr[3] > 0.02:
        bg_rgb = blend_over_bg(bg_attr, bg_rgb)

    if tag == "font" and attrs_map.get("color"):
        font_col, col_ok = parse_css_color(attrs_map.get("color"), is_background=False)
        if not col_ok:
            raise refusal(
                "undecidable_text_visibility",
                f"{filename}:line {line}",
                f"unsupported <font color> value {attrs_map.get('color')!r}",
            )
        if font_col is not None:
            if font_col[3] <= 0.02:
                struct_hidden = True
            else:
                ink_rgb = blend_over_bg(font_col, bg_rgb)

    for rule in css_rules:
        if _selector_chain_matches(
            rule,
            tag=tag,
            elem_id=elem_id,
            classes=classes,
            attrs=attrs_map,
            child_index=child_index,
            ancestors=ancestors,
        ):
            if rule.structural_hide:
                struct_hidden = True
            if rule.bg_rgba is not None:
                bg_rgb = blend_over_bg(rule.bg_rgba, bg_rgb)
            if rule.ink_rgba is not None:
                ink_rgb = blend_over_bg(rule.ink_rgba, bg_rgb)

    inline_style = attrs_map.get("style") or ""
    if inline_style:
        st_hide, st_ink, st_bg = parse_style_decl(inline_style, filename=filename, line=line)
        if st_hide:
            struct_hidden = True
        if st_bg is not None:
            bg_rgb = blend_over_bg(st_bg, bg_rgb)
        if st_ink is not None:
            ink_rgb = blend_over_bg(st_ink, bg_rgb)

    return _ElemState(
        tag=tag,
        elem_id=elem_id,
        classes=classes,
        attrs=attrs_map,
        child_index=child_index,
        structural_hidden=struct_hidden,
        ignored=ignored,
        ink_rgb=ink_rgb,
        bg_rgb=bg_rgb,
    )


class _StylePrescanParser(HTMLParser):
    """Fast pre-pass collecting all ``<style>`` blocks (before or after tables) and linked CSS."""

    def __init__(self, *, filename: str, limits: LocalReaderLimits) -> None:
        super().__init__(convert_charrefs=True)
        self.filename = filename
        self.limits = limits
        self._in_style = False
        self._style_line = 1
        self._style_chunks: list[str] = []
        self.css_rules: list[CssRule] = []
        self.external_stylesheets: list[tuple[int, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        line, _ = self.getpos()
        if low == "style":
            self._in_style = True
            self._style_line = line
            self._style_chunks = []
        elif low == "link":
            attrs_map = {k.lower(): (v or "") for k, v in attrs}
            rel_tokens = attrs_map.get("rel", "").lower().split()
            if "stylesheet" in rel_tokens:
                href = attrs_map.get("href", "").strip() or "(unnamed)"
                self.external_stylesheets.append((line, href))

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "style" and self._in_style:
            rules, has_import = extract_css_rules(
                "".join(self._style_chunks),
                filename=self.filename,
                line=self._style_line,
            )
            self.css_rules.extend(rules)
            if has_import:
                self.external_stylesheets.append((self._style_line, "@import"))
            self._in_style = False
            self._style_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_style and data:
            self._style_chunks.append(data)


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
    """Safe stdlib HTML parser with optional end-tag closing and unified visibility."""

    def __init__(
        self,
        *,
        filename: str,
        limits: LocalReaderLimits,
        css_rules: list[CssRule],
        external_stylesheets: list[tuple[int, str]],
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.filename = filename
        self.limits = limits
        self.tokens = 0
        self._stack: list[_ElemState] = []
        self._child_counts: list[int] = [0]
        self._css_rules = css_rules
        self._external_stylesheets = external_stylesheets
        self._in_table_depth = 0
        self._table_rows: list[tuple[int, list[tuple[int, int, str]]]] = []
        self._current_row_line: int | None = None
        self._current_row_cells: list[tuple[int, int, str]] | None = None
        self._in_cell = False
        self._cell_colspan = 1
        self._cell_rowspan = 1
        self._cell_chunks: list[str] = []
        self._outside_text: list[tuple[int, str]] = []
        self._outside_block_chunks: list[str] | None = None
        self._outside_block_line = 1
        self._title_chunks: list[str] = []
        self._in_title = False

    def _flush_outside_block(self) -> None:
        if self._outside_block_chunks is not None:
            joined = norm_html_ws(" ".join(self._outside_block_chunks))
            if joined:
                self._outside_text.append((self._outside_block_line, joined))
            self._outside_block_chunks = None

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

    def _pop_stack_to(self, idx: int) -> None:
        del self._stack[idx:]
        del self._child_counts[idx + 1 :]

    def _pop_to_tag(self, targets: frozenset[str]) -> bool:
        """Pop down to the nearest matching open tag within the current table."""
        for idx in range(len(self._stack) - 1, -1, -1):
            t = self._stack[idx].tag
            if t == "table":
                return False
            if t in targets:
                self._pop_stack_to(idx)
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

        # HTML5 optional end-tag closure rules for the active outer table only.
        if self._in_table_depth == 1 and not self._is_structurally_hidden_now():
            if low in _CELL_TAGS:
                self._close_open_cell()
            elif low == "tr":
                self._close_open_row()
            elif low in _TABLE_SECTION_TAGS:
                self._close_open_section()

        self._child_counts[-1] += 1
        child_idx = self._child_counts[-1]

        is_void = low in _VOID_ELEMENTS
        state = _compute_elem_state(
            low,
            attrs_map,
            self._css_rules,
            self._stack,
            child_index=child_idx,
            filename=self.filename,
            line=line,
        )
        will_count_table = low == "table" and not state.structural_hidden and not state.ignored
        if will_count_table:
            state = replace(state, counted_table=True)
        if not is_void:
            self._stack.append(state)
            self._child_counts.append(0)
            if len(self._stack) > self.limits.max_nesting:
                raise refusal(
                    "nesting_limit",
                    f"{self.filename}:line {line}",
                    f"HTML nesting depth {len(self._stack)} exceeds limit {self.limits.max_nesting}",
                )
        if low == "title":
            self._in_title = True
            return
        if self._is_structurally_hidden_now():
            return
        if self._in_table_depth == 0:
            if low in _OUTSIDE_BLOCK_TAGS:
                self._flush_outside_block()
                self._outside_block_chunks = []
                self._outside_block_line = line
            elif low == "br" and self._outside_block_chunks is not None:
                self._outside_block_chunks.append(" ")
        if will_count_table:
            self._flush_outside_block()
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
        if low == "title":
            self._in_title = False
        if self._in_table_depth == 0 and low in _OUTSIDE_BLOCK_TAGS:
            self._flush_outside_block()

        if low == "table":
            for idx in range(len(self._stack) - 1, -1, -1):
                if self._stack[idx].tag == "table":
                    was_counted = self._stack[idx].counted_table
                    if was_counted and self._in_table_depth == 1:
                        self._close_open_section()
                    if was_counted and self._in_table_depth > 0:
                        self._in_table_depth -= 1
                    self._pop_stack_to(idx)
                    return
            return

        if self._in_table_depth == 1 and not self._is_structurally_hidden_now():
            if low in _CELL_TAGS:
                self._close_open_cell()
                return
            if low == "tr":
                self._close_open_row()
                return
            if low in _TABLE_SECTION_TAGS:
                self._close_open_section()
                return

        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx].tag == low:
                self._pop_stack_to(idx)
                break

    def close(self) -> None:
        super().close()
        self._flush_outside_block()
        if self._in_table_depth == 1:
            self._close_open_section()

    def handle_data(self, data: str) -> None:
        if not data:
            return
        self._bump_token()
        if self._in_title:
            self._title_chunks.append(data)
            return
        if self._is_hidden_now():
            return
        if self._in_cell:
            self._cell_chunks.append(data)
        elif self._in_table_depth == 0:
            if self._outside_block_chunks is not None:
                self._outside_block_chunks.append(data)
            else:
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
            external_stylesheets=tuple(self._external_stylesheets),
        )


def extract_html_grid(text: str, *, filename: str, limits: LocalReaderLimits) -> ExtractedHtmlGrid:
    """Parse ``text`` with stdlib ``html.parser`` and return the visible table grid."""
    prescan = _StylePrescanParser(filename=filename, limits=limits)
    prescan.feed(text)
    prescan.close()
    parser = _HtmlTableExtractor(
        filename=filename,
        limits=limits,
        css_rules=prescan.css_rules,
        external_stylesheets=prescan.external_stylesheets,
    )
    parser.feed(text)
    parser.close()
    return parser.build_grid()
