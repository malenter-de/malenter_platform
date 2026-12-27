"""Pure, state-profile-driven PDF reader for statutory budget schedules.

Reads statutory budget schedules outside core result/financial statements
(debt, total municipal debt, liabilities by remaining term, credit-like leases,
commitment maturities, reserves/special items/provisions, five-year equity and
reserves, accounts-report debt overview, third-party money held, and cash-flow
memo redemption splits) into the neutral :mod:`malenter.schedule_reading`
handover types.

Every heading, legal reference, column meaning, stable row key, and sum rule
comes from :class:`haushaltsrecht.StatutoryScheduleForm` on a
:class:`haushaltsrecht.StateProfile`. This module knows no municipality, no
fixed year, no fixed page, and no database.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

from budget_pdf._table_primitives import (
    _PURE_FOOTNOTE_MARKER_RE,
    _SUPERSCRIPT_RE,
    _assign_row_cells_and_markers,
    _assign_word_to_anchor,
    _ColAnchor,
    _collect_header_column_markers,
    _detect_table_scale_eur,
    _extract_cell_markers,
    _extract_page_footnotes,
    _filter_superscripts,
    _filter_superscripts_with_markers,
    _find_unit_scales_in_text,
    _is_footer_line,
    _is_footnote_line,
    _is_inline_numbered_footnote_start,
    _is_standalone_footnote_marker_line,
    _join_adjacent_numeric_words,
    _match_unit_scale_in_text,
    _norm_fn_marker,
    _norm_ws,
    _parse_cell_decimal,
    _parse_german_decimal,
    _parse_year_token_with_markers,
    _precision_from_token,
    _try_parse_mid_table_star_footnote,
)
from budget_pdf.text import Line, Page, Word, read_pages, scan_pages_matching_tokens
from haushaltsrecht import (
    ScheduleColumnSpec,
    ScheduleRowSpec,
    StateProfile,
    StatutoryScheduleForm,
    get_state_profile,
)
from malenter.schedule_reading import (
    ScheduleCheck,
    ScheduleReading,
    ScheduleRefusalError,
    ScheduleRow,
    ScheduleTable,
    ScheduleUnreadable,
)

__all__ = [
    "SchedulePageCollector",
    "parse_nr17_schedule_page",
    "read_schedules",
    "read_schedules_pages",
]

_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
_EXACT_YEAR_RE = re.compile(r"^(19\d{2}|20\d{2})$")
_VE_YEAR_RE = re.compile(r"^(19\d{2}|20\d{2})(ff\.?)?$", re.IGNORECASE)
_DATE_RE = re.compile(r"\b(\d{2})\.(\d{2})\.(19\d{2}|20\d{2})\b")
_FOOTNOTE_LINE_RE = re.compile(r"^(\d+)\)\s*(.+)$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_UNREADABLE_UNKNOWN_THRESHOLD = 20


# --- Shared low-level helpers -----------------------------------------------


def _slugify(text: str) -> str:
    folded = (
        text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    )
    slug = _SLUG_RE.sub("_", folded).strip("_")
    return slug or "row"


def _scale_amount(value: Decimal, scale_eur: int) -> Decimal:
    """Multiply ``value`` by ``scale_eur`` and normalize integer results cleanly."""
    scaled = value * Decimal(scale_eur)
    if scaled == scaled.to_integral_value():
        return scaled.quantize(Decimal("1"))
    return scaled.normalize()


def _detect_explicit_scale_eur(
    lines: Sequence[Line],
    form: StatutoryScheduleForm,
    *,
    page_number: int | None = None,
) -> int | None:
    """Return the explicit EUR scale printed in ``lines``, or ``None`` if no unit is printed."""
    matches: list[tuple[str, int]] = []
    seen_scales: set[int] = set()
    for line in lines:
        for tok, scale in _find_unit_scales_in_text(line.text, form, page_number=page_number):
            if scale not in seen_scales:
                seen_scales.add(scale)
                matches.append((tok, scale))
    if len(matches) > 1:
        desc = ", ".join(f"{tok!r} ({scale} EUR)" for tok, scale in matches)
        where = f" on page {page_number}" if page_number is not None else ""
        msg = (
            f"Table{where} mixes conflicting monetary "
            f"units in its header ({desc}); cannot scale columns under one unit."
        )
        raise ScheduleRefusalError(
            msg,
            reason_code="conflicting_units",
            detail_de="widersprüchliche Geldeinheiten in der Tabellenüberschrift.",
        )
    return matches[0][1] if matches else None


def _parse_row_cells_strict(
    right_words: Sequence[Word],
    anchors: Sequence[_ColAnchor],
    *,
    max_dist: float,
    form: StatutoryScheduleForm,
    page_number: int,
    allow_percent_keys: frozenset[str] = frozenset(),
    ignored_anchors: Sequence[_ColAnchor] = (),
) -> dict[str, tuple[Decimal, str]]:
    """Parse right-hand numeric cells strictly across all schedule layouts.

    Refuses unparseable numeric tokens, stray numeric tokens outside every column anchor,
    and duplicate numeric tokens in the same column via :class:`ScheduleRefusalError`.
    """
    unit_words = {
        tok.strip().lower() for tok, _scale in form.unit_scale_tokens if " " not in tok.strip()
    }
    cells: dict[str, tuple[Decimal, str]] = {}
    for w in right_words:
        tok = w.text.strip()
        low_tok = tok.lower()
        if (
            not tok
            or low_tok in form.empty_cell_markers
            or low_tok in unit_words
            or _PURE_FOOTNOTE_MARKER_RE.fullmatch(tok)
        ):
            continue
        has_digit = any(ch.isdigit() for ch in tok)
        ckey = _assign_word_to_anchor(w, anchors, max_dist=max_dist, inside_margin=0.0)
        if ckey is None:
            if ignored_anchors and _assign_word_to_anchor(
                w, ignored_anchors, max_dist=max_dist, inside_margin=0.0
            ):
                continue
            if has_digit:
                msg = (
                    f"Statutory schedule {form.key} on page {page_number} has numeric token "
                    f"{tok!r} outside every column anchor."
                )
                raise ScheduleRefusalError(
                    msg,
                    reason_code="stray_cell",
                    detail_de="mehrdeutige oder nicht zuordenbare Spaltenwerte.",
                )
            continue
        if ckey in cells:
            if has_digit:
                msg = (
                    f"Statutory schedule {form.key} on page {page_number} has a second numeric "
                    f"token {tok!r} in column {ckey!r} (already holds {cells[ckey][1]!r})."
                )
                raise ScheduleRefusalError(
                    msg,
                    reason_code="duplicate_cell",
                    detail_de="mehrdeutige oder nicht zuordenbare Spaltenwerte.",
                )
            continue
        parsed = _parse_german_decimal(
            tok,
            form.empty_cell_markers,
            allow_percent=ckey in allow_percent_keys,
            allow_currency=True,
            allow_trailing_sign=True,
        )
        if parsed is None:
            if has_digit:
                msg = (
                    f"Statutory schedule {form.key} on page {page_number} has unparseable "
                    f"numeric cell token {tok!r} in column {ckey!r}."
                )
                raise ScheduleRefusalError(
                    msg,
                    reason_code="unparseable_cell",
                    detail_de="unlesbare Zahlenzelle in der Tabelle.",
                )
            continue
        cells[ckey] = (parsed, tok)
    return cells


def _detect_scale_eur(
    lines: Sequence[Line],
    form: StatutoryScheduleForm,
    *,
    default_scale_eur: int | None = None,
    page_number: int = 0,
) -> int:
    fallback = default_scale_eur if default_scale_eur is not None else (form.default_unit_eur or 1)
    return _detect_table_scale_eur(
        lines,
        form,
        default_scale_eur=fallback,
        page_number=page_number,
    )


def _is_stop_heading(line: Line, form: StatutoryScheduleForm) -> bool:
    low = _norm_ws(line.text).lower()
    return any(tok in low for tok in form.stop_heading_tokens)


def _infer_basis(
    label_text: str,
    fiscal_year: int | None,
    document_year: int,
    form: StatutoryScheduleForm,
    *,
    document_kind: str = "budget_plan",
) -> tuple[str | None, bool]:
    _ = document_year
    low = _norm_ws(label_text).lower()
    for tok in form.actual_tokens:
        if re.search(rf"\b{re.escape(tok)}\b", low):
            return ("actual", False)
    for tok in form.plan_tokens:
        if re.search(rf"\b{re.escape(tok)}\b", low):
            return ("plan", False)
    if document_kind == "annual_accounts":
        return ("actual", False)
    if fiscal_year is not None:
        return ("unstated", False)
    return (None, False)


def _collect_footnotes(lines: Sequence[Line], form: StatutoryScheduleForm) -> dict[str, str]:
    """Extract numbered footnotes ``1) ...`` printed below a schedule table."""
    footnotes: dict[str, str] = {}
    current_mark: str | None = None
    for idx, line in enumerate(lines):
        if _is_footer_line(line, form, drop_single_letter=True):
            continue
        text = _norm_ws(line.text)
        m = _FOOTNOTE_LINE_RE.match(text)
        if m:
            mark, body = m.group(1), m.group(2).strip()
            footnotes[mark] = body
            current_mark = mark
            continue
        # Standalone marker `1)` followed on next line by footnote text (not a data row)
        if _SUPERSCRIPT_RE.fullmatch(text):
            mark = text[:-1]
            if idx + 1 < len(lines):
                next_text = _norm_ws(lines[idx + 1].text)
                if (
                    next_text
                    and not _is_footer_line(lines[idx + 1], form, drop_single_letter=True)
                    and any(h in next_text.lower() for h in form.footnote_hints)
                ):
                    footnotes[mark] = next_text
                    current_mark = mark
            continue
        if (
            current_mark is not None
            and any(h in text.lower() for h in form.footnote_hints)
            and text not in footnotes[current_mark]
        ):
            footnotes[current_mark] = f"{footnotes[current_mark]} {text}".strip()
    return footnotes


def _aggregate_check_status(
    checks: Sequence[ScheduleCheck],
    *,
    has_rows: bool,
    is_empty_notice: bool = False,
    problems: Sequence[str] = (),
) -> str:
    if is_empty_notice:
        return "empty_notice"
    statuses = {c.status for c in checks}
    if "failed" in statuses:
        return "failed"
    if problems or not has_rows:
        return "incomplete"
    if not checks:
        return "unchecked"
    if "rounding" in statuses:
        return "rounding"
    return "exact"


def _make_check(
    *,
    schedule: str,
    check_kind: str,
    subject: str,
    printed: Decimal,
    computed: Decimal,
    tolerance: Decimal,
    fiscal_year: int | None,
    page_number: int,
    note: str | None = None,
) -> ScheduleCheck:
    diff = abs(printed - computed)
    if diff == 0:
        status = "exact"
    elif diff <= tolerance:
        status = "rounding"
    else:
        status = "failed"
    return ScheduleCheck(
        schedule=schedule,
        check_kind=check_kind,
        subject=subject,
        printed_value=printed,
        computed_value=computed,
        tolerance=tolerance,
        status=status,
        fiscal_year=fiscal_year,
        page=page_number,
        note=note,
    )


def _match_form_on_page(
    page: Page,
    form: StatutoryScheduleForm,
) -> int | None:
    """Return the 0-based start line index if ``page`` starts ``form``, else None."""
    if not page.lines:
        return None
    full_low = "\n".join(_norm_ws(ln.text).lower() for ln in page.lines)
    if any(ex in full_low for ex in form.exclude_tokens):
        return None

    for idx, line in enumerate(page.lines):
        # Check a small heading window starting at `idx`
        window = " ".join(_norm_ws(ln.text).lower() for ln in page.lines[idx : idx + 6])
        line_low = _norm_ws(line.text).lower()
        for token_group in form.heading_all_tokens:
            if all(tok in window for tok in token_group) and any(
                tok in line_low for tok in token_group
            ):
                return idx
    return None


def _extract_title(lines: Sequence[Line], *, max_lines: int = 3) -> str:
    parts: list[str] = []
    for line in lines[:max_lines]:
        txt = _norm_ws(line.text)
        if not txt:
            continue
        parts.append(txt)
    return " — ".join(parts) if parts else ""


# --- 1. Single shared Nr. 17 parser (`nr17_dual`) ---------------------------


def _nr17_sum_check(
    *,
    schedule: str,
    check_kind: str,
    fiscal_year: int,
    printed_eur: Decimal,
    terms_eur: Sequence[Decimal],
    page_number: int,
    scale_eur: int,
) -> ScheduleCheck:
    computed = sum(terms_eur, Decimal(0))
    step_tol = max(Decimal("1"), Decimal(scale_eur) / Decimal("200"))
    tol = Decimal(max(1, len(terms_eur))) * step_tol
    return _make_check(
        schedule=schedule,
        check_kind=check_kind,
        subject=f"{check_kind}:{fiscal_year}",
        printed=printed_eur,
        computed=computed,
        tolerance=tol,
        fiscal_year=fiscal_year,
        page_number=page_number,
    )


def _join_dehyphenated(parts: Sequence[str]) -> str:
    """Join wrapped German label chunks, removing soft line-break hyphens."""
    joined = ""
    for raw in parts:
        chunk = _norm_ws(raw)
        if not chunk:
            continue
        if not joined:
            joined = chunk
            continue
        if joined.endswith("-") and chunk[:1].islower():
            joined = joined[:-1] + chunk
        elif re.search(r"[A-Za-zÄÖÜäöüß]$", joined) and re.match(r"^[a-zäöüß]-", chunk):
            joined = joined + chunk
        else:
            joined = f"{joined} {chunk}"
    return _norm_ws(joined)


# German words that never open or close a complete row label; no term of a state's law.
_LABEL_CONNECTORS = frozenset({"und", "oder", "bis"})
_LABEL_OPEN_ENDINGS = frozenset({"von", "für", "aus", "nach", "der", "die", "des", "mit"})
# A footnote mark printed as a superscript: one or two digits glued to a word or a closing bracket.
_LABEL_LETTERS_RE = re.compile(r"[^a-zäöüß]")
_LABEL_FOOTNOTE_MARK_RE = re.compile(r"(?<=[a-zäöüß)])\d{1,2}(?=\s|$)")


def _is_safe_printed_label(text: str | None) -> bool:
    """Return True when ``text`` is a clean, non-fragment printed label."""
    if text is None:
        return False
    cleaned = _norm_ws(text)
    if not cleaned:
        return False
    if len(re.findall(r"[A-Za-zÄÖÜäöüß]", cleaned)) < 3:
        return False
    if cleaned.count("(") != cleaned.count(")"):
        return False
    if cleaned.startswith(")") or cleaned.endswith("("):
        return False
    words = cleaned.lower().split()
    if words[0] in _LABEL_CONNECTORS or words[-1] in _LABEL_CONNECTORS | _LABEL_OPEN_ENDINGS:
        return False
    return not re.fullmatch(r"[\d\s.,/+-]+", cleaned)


def _clean_printed_label(label: str | None, required_tokens: Sequence[str] = ()) -> str | None:
    """Return the printed row label without footnote marks, or None when only a fragment is left.

    ``required_tokens`` are the form's own label tokens of a row whose label is assembled from
    several header lines: a label that lacks one of them lost a line.
    """
    if label is None:
        return None
    cleaned = _norm_ws(_LABEL_FOOTNOTE_MARK_RE.sub("", label.replace("*", "")))
    if not _is_safe_printed_label(cleaned):
        return None
    letters = _LABEL_LETTERS_RE.sub("", cleaned.lower())
    if any(_LABEL_LETTERS_RE.sub("", tok.lower()) not in letters for tok in required_tokens):
        return None
    return cleaned


def _with_clean_labels(table: ScheduleTable, form: StatutoryScheduleForm) -> ScheduleTable:
    """Apply :func:`_clean_printed_label` to every row of a table whose rows the form names."""
    if form.layout in {"dynamic_rows_year_cols", "ve_matrix"}:
        return table
    tokens = (
        {spec.key: spec.label_tokens for spec in form.rows} if form.layout == "nr17_dual" else {}
    )
    return replace(
        table,
        rows=tuple(
            replace(
                row,
                printed_label=_clean_printed_label(row.printed_label, tokens.get(row.row_key, ())),
            )
            for row in table.rows
        ),
    )


def _is_unit_only_header_line(words: Sequence[Word], form: StatutoryScheduleForm) -> bool:
    """Return True when every word in ``words`` is a monetary/ratio unit or punctuation token."""
    unit_parts: set[str] = {"in", "/", "%", "€", "¬"}
    for tok, _ in form.unit_scale_tokens:
        for part in tok.lower().split():
            unit_parts.add(part.rstrip(".,:"))
            unit_parts.add(part)
            if "€" in part:
                unit_parts.add(part.replace("€", "¬"))
    for w in words:
        low = w.text.strip().lower()
        if not low:
            continue
        if low in unit_parts or low.rstrip(".,:") in unit_parts:
            continue
        if re.fullmatch(r"(?:[a-zäöüß€¬]+\.?)?\s*/\s*(?:[a-zäöüß.]+\.?)", low):
            continue
        if re.fullmatch(r"(?:ew|einw)\.?$", low):
            continue
        return False
    return True


def _extract_column_headers(
    header_lines: Sequence[Line],
    anchors: Sequence[_ColAnchor],
    *,
    max_dist: float,
    form: StatutoryScheduleForm,
    first_val_x: float | None = None,
) -> dict[str, str]:
    """Assemble printed column-header labels above numbered columns by horizontal alignment."""
    if not header_lines or not anchors:
        return {}
    heading_all = form.heading_all_tokens

    kept_lines: list[tuple[float, list[Word]]] = []
    for line in header_lines:
        low = _norm_ws(line.text).lower()
        if not low:
            continue
        if any(all(tok in low for tok in group) for group in heading_all):
            continue
        words = _filter_superscripts(line.words, drop_paren_markers=True)
        if not words:
            continue
        if _is_unit_only_header_line(words, form):
            continue
        if all(
            _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text) or (w.text.isdigit() and len(w.text) <= 2)
            for w in words
        ):
            continue
        kept_lines.append((line.y0, words))

    if not kept_lines:
        return {}

    column_block: list[list[Word]] = [kept_lines[-1][1]]
    prev_y = kept_lines[-1][0]
    for cur_y, words in reversed(kept_lines[:-1]):
        if abs(cur_y - prev_y) > 18.0:
            break
        column_block.append(words)
        prev_y = cur_y
    column_block.reverse()

    min_x = first_val_x if first_val_x is not None else min(a.x0 for a in anchors) - 10.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=50.0,
    )
    phrase_gap = 7.5 if col_spacing >= 45.0 else 3.0

    per_col: dict[str, list[str]] = {a.key: [] for a in anchors}
    for words in column_block:
        col_words = [
            w
            for w in words
            if w.x0 >= min_x
            and not _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text)
            and not (w.text.isdigit() and len(w.text) <= 2 and (w.y1 - w.y0) < 7.0)
        ]
        if not col_words:
            continue
        phrases: list[list[Word]] = [[col_words[0]]]
        for w in col_words[1:]:
            prev = phrases[-1][-1]
            if (w.x0 - prev.x1) <= phrase_gap:
                phrases[-1].append(w)
            else:
                phrases.append([w])
        for phrase in phrases:
            px0 = phrase[0].x0
            px1 = phrase[-1].x1
            ptext = _norm_ws(" ".join(w.text for w in phrase))
            if not ptext:
                continue
            spanned = [a.key for a in anchors if (px0 - 6.0) <= a.centre <= (px1 + 6.0)]
            if len(spanned) == 1:
                per_col[spanned[0]].append(ptext)
            elif len(spanned) == 2 and col_spacing >= 45.0:
                for ckey in spanned:
                    per_col[ckey].append(ptext)
            else:
                mid_word = Word(
                    text=ptext,
                    x0=px0,
                    x1=px1,
                    y0=phrase[0].y0,
                    y1=phrase[0].y1,
                )
                ckey = _assign_word_to_anchor(
                    mid_word, anchors, max_dist=max_dist, inside_margin=0.0
                )
                if ckey is not None:
                    per_col[ckey].append(ptext)

    result: dict[str, str] = {}
    for ckey, tokens in per_col.items():
        cleaned = _join_dehyphenated(tokens)
        if _is_safe_printed_label(cleaned):
            result[ckey] = cleaned
    return result


def _parse_nr17_horizontal(
    page: Page,
    *,
    lines: Sequence[Line],
    col_num_idx: int,
    document_kind: str,
    document_year: int,
    form: StatutoryScheduleForm,
) -> tuple[list[ScheduleRow], list[ScheduleCheck], int, dict[str, str]]:
    """Parse horizontal Nr. 17 table (years as rows, columns 1..21)."""
    _ = document_year
    is_accounts = document_kind == "annual_accounts"
    header_lines = lines[:col_num_idx]
    scale_eur = _detect_table_scale_eur(
        header_lines,
        form,
        default_scale_eur=form.default_unit_eur or 1,
        page_number=page.number,
    )
    col_words = lines[col_num_idx].words
    anchors = [
        _ColAnchor(w.text, w.x0 - 10.0, w.x1 + 18.0, w.centre)
        for w in col_words[1:]
        if w.text.isdigit()
    ]
    min_horiz_anchors = max(
        4,
        len([r for r in form.rows if r.horizontal_col is not None and r.transposed_row is not None])
        - 5,
    )
    if len(anchors) < min_horiz_anchors:
        return [], [], scale_eur, {}
    first_val_x = col_words[1].x0 - 15.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=36.0,
    )
    max_dist = max(20.0, col_spacing * 0.62)
    col_fn_markers = _collect_header_column_markers(
        header_lines,
        anchors,
        first_val_x=first_val_x,
        max_dist=max(max_dist, 28.0),
    )
    col_headers = _extract_column_headers(
        header_lines,
        anchors,
        max_dist=max_dist,
        form=form,
        first_val_x=first_val_x,
    )

    body_lines = lines[col_num_idx + 1 :]

    # Collect complete year+value rows alongside adjacent orphan value/year lines (e.g. when a
    # raised footnote mark like `1)` shifts the value row slightly above or below the year label).
    rows_to_emit: list[
        tuple[int, int, dict[str, tuple[Decimal, str]], list[str], dict[str, list[str]]]
    ] = []
    orphan_values: list[
        tuple[int, float, dict[str, tuple[Decimal, str]], list[str], dict[str, list[str]]]
    ] = []
    orphan_years: list[tuple[int, float, int, list[str]]] = []
    pending_row_markers: list[str] = []
    inline_footnotes: dict[str, str] = {}
    foot_start_idx = len(body_lines)

    for row_ord, line in enumerate(body_lines):
        if _try_parse_mid_table_star_footnote(
            body_lines,
            row_ord,
            form,
            first_val_x=first_val_x,
            inline_footnotes=inline_footnotes,
        ):
            continue
        if (
            _is_footer_line(line, form)
            or _is_footnote_line(line, form)
            or _is_standalone_footnote_marker_line(body_lines, row_ord, form) is not None
            or _is_inline_numbered_footnote_start(
                body_lines,
                row_ord,
                form,
                allow_numbered_org_rows=False,
                first_val_x=first_val_x,
            )
        ):
            foot_start_idx = row_ord
            break
        kept_words, sup_markers = _filter_superscripts_with_markers(line.words)
        clean_words = _join_adjacent_numeric_words(kept_words)
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        row_mks = [mk for mk, mw in sup_markers if mw.x0 < first_val_x]
        right_sups = [(mk, mw) for mk, mw in sup_markers if mw.x0 >= first_val_x]
        for idx_lw, w in enumerate(left_words):
            if _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                if w.text.endswith(")"):
                    open_parens = sum(
                        prev.text.count("(") - prev.text.count(")") for prev in left_words[:idx_lw]
                    )
                    if open_parens > 0:
                        continue
                mk = _norm_fn_marker(w.text)
                if mk is not None:
                    row_mks.append(mk)
            else:
                yr_star = _parse_year_token_with_markers(w.text)
                if yr_star is not None:
                    row_mks.extend(yr_star[1])
        left_text = " ".join(w.text for w in left_words)
        yr_m = _YEAR_RE.search(left_text)
        raw_cells: dict[str, str] = {}
        cell_mks: dict[str, list[str]] = {}
        _assign_row_cells_and_markers(
            right_words,
            right_sups,
            anchors,
            raw_cells,
            cell_mks,
            max_dist=max_dist,
            empty_markers=form.empty_cell_markers,
            page_number=page.number,
            overview=form.key,
        )
        cells: dict[str, tuple[Decimal, str]] = {}
        for col_key, raw_tok in raw_cells.items():
            parsed = _parse_cell_decimal(
                raw_tok, form.empty_cell_markers, page_number=page.number, overview=form.key
            )
            if parsed is not None:
                cells[col_key] = (parsed, raw_tok)
        if yr_m is not None and cells:
            rows_to_emit.append(
                (row_ord, int(yr_m.group(1)), cells, [*pending_row_markers, *row_mks], cell_mks)
            )
            pending_row_markers.clear()
        elif cells:
            orphan_values.append(
                (row_ord, line.y0, cells, [*pending_row_markers, *row_mks], cell_mks)
            )
            pending_row_markers.clear()
        elif yr_m is not None and not right_words:
            orphan_years.append(
                (row_ord, line.y0, int(yr_m.group(1)), [*pending_row_markers, *row_mks])
            )
            pending_row_markers.clear()
        elif row_mks and not right_words:
            pending_row_markers.extend(row_mks)

    used_year_indices: set[int] = set()
    for row_ord, vy, cells, val_mks, cell_mks in orphan_values:
        best_idx: int | None = None
        best_dy = 6.0
        for idx_y, (_y_ord, yy, _yr, _ymks) in enumerate(orphan_years):
            if idx_y in used_year_indices:
                continue
            dy = abs(vy - yy)
            if dy <= best_dy:
                best_dy = dy
                best_idx = idx_y
        if best_idx is None:
            msg = (
                f"Statutory schedule {form.key} on page {page.number} has a numeric row "
                f"({sorted(cells)}) with no fiscal year attached."
            )
            raise ScheduleRefusalError(
                msg,
                reason_code="missing_year",
                detail_de="Datenzeile ohne Jahresangabe.",
            )
        used_year_indices.add(best_idx)
        _y_ord, _yy, matched_yr, yr_mks = orphan_years[best_idx]
        rows_to_emit.append((row_ord, matched_yr, cells, [*val_mks, *yr_mks], cell_mks))

    rows_to_emit.sort(key=lambda item: item[0])

    page_footnotes = {
        **inline_footnotes,
        **_extract_page_footnotes(body_lines[foot_start_idx:], form),
    }

    spec_by_key = {spec.key: spec for spec in form.rows}
    out_rows: list[ScheduleRow] = []
    out_checks: list[ScheduleCheck] = []
    row_basis = "actual" if is_accounts else "unstated"

    for _row_ord, yr, cells, row_mks, cell_mks in rows_to_emit:
        for spec_order, spec in enumerate(form.rows, start=1):
            if spec.horizontal_col is None:
                continue
            col_no = str(spec.horizontal_col)
            if col_no not in cells:
                continue
            val_dec, raw_tok = cells[col_no]
            cell_scale = 1 if spec.unit == "EUR_per_resident" else scale_eur
            marks = tuple(
                dict.fromkeys(
                    mk
                    for raw_mk in (
                        *_extract_cell_markers(raw_tok),
                        *cell_mks.get(col_no, ()),
                        *row_mks,
                        *col_fn_markers.get(col_no, ()),
                    )
                    if (mk := _norm_fn_marker(raw_mk)) is not None
                )
            )
            out_rows.append(
                ScheduleRow(
                    schedule=form.key,
                    row_key=spec.key,
                    printed_label=col_headers.get(col_no),
                    row_order=spec_order,
                    column_meaning=spec.column_meaning or "stock_at_date",
                    amount=_scale_amount(val_dec, cell_scale),
                    unit=spec.unit,
                    is_total=spec.is_total,
                    basis=row_basis,
                    basis_inferred=False,
                    fiscal_year=yr,
                    as_of_date=f"{yr}-12-31",
                    precision_eur=(
                        _precision_from_token(raw_tok, scale_eur=cell_scale)
                        if spec.unit == "EUR"
                        else None
                    ),
                    page=page.number,
                    footnote_marks=marks,
                )
            )
        for rule in form.sum_rules:
            tot_spec = spec_by_key.get(rule.total_key)
            if tot_spec is None or tot_spec.horizontal_col is None:
                continue
            tot_col = str(tot_spec.horizontal_col)
            if tot_col not in cells:
                continue
            terms: list[Decimal] = []
            for add_key in rule.add_keys:
                add_spec = spec_by_key.get(add_key)
                if add_spec is not None and add_spec.horizontal_col is not None:
                    cno = str(add_spec.horizontal_col)
                    if cno in cells:
                        terms.append(_scale_amount(cells[cno][0], scale_eur))
            if terms:
                out_checks.append(
                    _nr17_sum_check(
                        schedule=form.key,
                        check_kind=rule.check_kind,
                        fiscal_year=yr,
                        printed_eur=_scale_amount(cells[tot_col][0], scale_eur),
                        terms_eur=terms,
                        page_number=page.number,
                        scale_eur=scale_eur,
                    )
                )

    return out_rows, out_checks, scale_eur, page_footnotes


def _parse_nr17_transposed(
    page: Page,
    *,
    lines: Sequence[Line],
    document_kind: str,
    document_year: int,
    form: StatutoryScheduleForm,
) -> tuple[list[ScheduleRow], list[ScheduleCheck], int, dict[str, str]]:
    """Parse transposed Nr. 17 table (categories 1..18 as rows, years as columns)."""
    _ = document_year
    is_accounts = document_kind == "annual_accounts"
    year_line_idx: int | None = None
    year_words: list[tuple[int, Word, list[str]]] = []
    for i, line in enumerate(lines):
        yrs: list[tuple[int, Word, list[str]]] = []
        for w in line.words:
            parsed_yr = _parse_year_token_with_markers(w.text)
            if parsed_yr is not None:
                yrs.append((parsed_yr[0], w, parsed_yr[1]))
        if len(yrs) >= 3:
            year_line_idx = i
            year_words = sorted(yrs, key=lambda triple: triple[1].centre)
            break
    if year_line_idx is None:
        return [], [], form.default_unit_eur or 1, {}

    anchors = [
        _ColAnchor(str(yr), yw.x0 - 12.0, yw.x1 + 12.0, yw.centre) for yr, yw, _mks in year_words
    ]
    first_val_x = anchors[0].x0 - 18.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=46.0,
    )
    max_dist = max(22.0, col_spacing * 0.58)

    col_fn_markers = _collect_header_column_markers(
        lines[max(0, year_line_idx - 1) : year_line_idx + 1],
        anchors,
        first_val_x=first_val_x,
        max_dist=max_dist,
    )
    for yr, _yw, inline_mks in year_words:
        if inline_mks:
            bucket = col_fn_markers.setdefault(str(yr), [])
            for mk in inline_mks:
                if mk not in bucket:
                    bucket.append(mk)

    body_lines = lines[year_line_idx + 1 :]

    row_values: dict[int, dict[int, tuple[Decimal, str]]] = {}
    row_cell_markers: dict[int, dict[int, list[str]]] = {}
    row_scales: dict[int, int] = {}
    row_labels: dict[int, str] = {}
    row_y: dict[int, float] = {}
    row_markers: dict[int, list[str]] = {}
    standalone_row_labels: list[tuple[float, str]] = []
    orphan_value_lines: list[
        tuple[float, dict[int, tuple[Decimal, str]], dict[int, list[str]]]
    ] = []
    pending_row_mks: list[str] = []
    inline_footnotes: dict[str, str] = {}
    foot_start_idx = len(body_lines)

    for body_idx, line in enumerate(body_lines):
        if _try_parse_mid_table_star_footnote(
            body_lines,
            body_idx,
            form,
            first_val_x=first_val_x,
            inline_footnotes=inline_footnotes,
        ):
            continue
        if (
            _is_footer_line(line, form)
            or _is_footnote_line(line, form)
            or _is_standalone_footnote_marker_line(body_lines, body_idx, form) is not None
            or _is_inline_numbered_footnote_start(
                body_lines,
                body_idx,
                form,
                allow_numbered_org_rows=False,
                first_val_x=first_val_x,
            )
        ):
            foot_start_idx = body_idx
            break
        kept_words, sup_markers = _filter_superscripts_with_markers(line.words)
        clean_words = _join_adjacent_numeric_words(kept_words)
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_mks = [mk for mk, mw in sup_markers if mw.x0 < first_val_x]
        right_sups = [(mk, mw) for mk, mw in sup_markers if mw.x0 >= first_val_x]
        for idx_lw, w in enumerate(left_words):
            if _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                if w.text.endswith(")"):
                    open_parens = sum(
                        prev.text.count("(") - prev.text.count(")") for prev in left_words[:idx_lw]
                    )
                    if open_parens > 0:
                        continue
                mk = _norm_fn_marker(w.text)
                if mk is not None:
                    left_mks.append(mk)

        raw_vals: dict[str, str] = {}
        raw_cell_mks: dict[str, list[str]] = {}
        _assign_row_cells_and_markers(
            right_words,
            right_sups,
            anchors,
            raw_vals,
            raw_cell_mks,
            max_dist=max_dist,
            empty_markers=form.empty_cell_markers,
            page_number=page.number,
            overview=form.key,
        )
        vals: dict[int, tuple[Decimal, str]] = {}
        for col_key, raw_tok in raw_vals.items():
            parsed = _parse_cell_decimal(
                raw_tok, form.empty_cell_markers, page_number=page.number, overview=form.key
            )
            if parsed is not None:
                vals[int(col_key)] = (parsed, raw_tok)
        cell_mks_by_yr: dict[int, list[str]] = {int(k): v for k, v in raw_cell_mks.items()}

        row_no: int | None = None
        non_monetary_row = False
        max_transposed_row = max(
            (r.transposed_row for r in form.rows if r.transposed_row is not None),
            default=0,
        )
        for idx_w in range(len(left_words) - 2, -1, -1):
            w = left_words[idx_w]
            next_tok = left_words[idx_w + 1].text
            if (
                w.text.isdigit()
                and 1 <= int(w.text) <= max_transposed_row
                and not next_tok.isdigit()
            ):
                unit_slice = " ".join(lw.text for lw in left_words[idx_w + 1 : idx_w + 4])
                slice_scale = _match_unit_scale_in_text(unit_slice, form, page_number=page.number)
                if slice_scale is not None:
                    row_no = int(w.text)
                    row_scales[row_no] = slice_scale
                    row_labels[row_no] = _norm_ws(" ".join(lw.text for lw in left_words[:idx_w]))
                    break
                if re.search(r"(?:eur|€|¬)\s*/\s*[a-zäöüß.]+", unit_slice.lower()):
                    row_no = int(w.text)
                    row_scales[row_no] = 1
                    row_labels[row_no] = _norm_ws(" ".join(lw.text for lw in left_words[:idx_w]))
                    break
                if re.search(r"%|^(?:ew|einw\.?|anzahl)$", unit_slice.lower()):
                    non_monetary_row = True
                    break
        if row_no is not None:
            row_y[row_no] = line.y0
            row_values[row_no] = vals
            row_cell_markers[row_no] = cell_mks_by_yr
            row_markers[row_no] = [*pending_row_mks, *left_mks]
            pending_row_mks.clear()
        elif non_monetary_row:
            pending_row_mks.clear()
        elif vals and not left_words:
            orphan_value_lines.append((line.y0, vals, cell_mks_by_yr))
        elif vals:
            left_text = _norm_ws(" ".join(w.text for w in left_words))
            _find_unit_scales_in_text(left_text, form, page_number=page.number)
            msg = (
                f"Statutory schedule {form.key} on page {page.number} has a transposed "
                f"numeric row ({left_text!r}) with no row number and unit."
            )
            raise ScheduleRefusalError(
                msg,
                reason_code="missing_row_unit",
                detail_de="Datenzeile ohne Zeilennummer und Einheit.",
            )
        elif left_mks and not right_words:
            pending_row_mks.extend(left_mks)
        elif left_words and not right_words:
            lbl_txt = _norm_ws(" ".join(w.text for w in left_words))
            if lbl_txt and not _is_unit_only_header_line(left_words, form):
                standalone_row_labels.append((line.y0, lbl_txt))

    for sy, stxt in standalone_row_labels:
        unlabelled = [
            rno for rno, ry in row_y.items() if not row_labels.get(rno) and abs(ry - sy) <= 10.0
        ]
        if unlabelled:
            above = [rno for rno in unlabelled if row_y[rno] >= sy]
            target_r = min(above or unlabelled, key=lambda r: abs(row_y[r] - sy))
            row_labels[target_r] = stxt

    for rno in sorted(row_labels):
        lbl = row_labels.get(rno, "")
        nxt = row_labels.get(rno + 1, "")
        if lbl and nxt and lbl.count("(") > lbl.count(")") and nxt.count(")") > nxt.count("("):
            row_labels[rno] = _norm_ws(f"{lbl} {nxt}")
            row_labels[rno + 1] = ""

    for oy, ovals, omks in orphan_value_lines:
        best_r: int | None = None
        best_dy = 5.0
        for rno, ry in row_y.items():
            dy = abs(oy - ry)
            if dy < best_dy and not row_values.get(rno):
                best_dy = dy
                best_r = rno
        if best_r is None:
            msg = (
                f"Statutory schedule {form.key} on page {page.number} has a numeric row "
                f"({sorted(ovals)}) with no category row attached."
            )
            raise ScheduleRefusalError(
                msg,
                reason_code="missing_category_row",
                detail_de="Datenzeile ohne Zeilennummer und Einheit.",
            )
        row_values[best_r] = ovals
        row_cell_markers[best_r] = omks

    page_footnotes = {
        **inline_footnotes,
        **_extract_page_footnotes(body_lines[foot_start_idx:], form),
    }

    default_scale = form.default_unit_eur or 1
    spec_by_key = {spec.key: spec for spec in form.rows}
    out_rows: list[ScheduleRow] = []
    out_checks: list[ScheduleCheck] = []
    col_basis = "actual" if is_accounts else "unstated"

    for yr, _yw, _mks in year_words:
        for spec_order, spec in enumerate(form.rows, start=1):
            if spec.transposed_row is None:
                continue
            rno = spec.transposed_row
            if yr not in row_values.get(rno, {}):
                continue
            val_dec, raw_tok = row_values[rno][yr]
            r_scale = 1 if spec.unit == "EUR_per_resident" else row_scales.get(rno, default_scale)
            raw_lbl = row_labels.get(rno, "")
            printed_lbl = raw_lbl if _is_safe_printed_label(raw_lbl) else None
            marks = tuple(
                dict.fromkeys(
                    mk
                    for raw_mk in (
                        *_extract_cell_markers(raw_tok),
                        *row_cell_markers.get(rno, {}).get(yr, ()),
                        *row_markers.get(rno, ()),
                        *col_fn_markers.get(str(yr), ()),
                    )
                    if (mk := _norm_fn_marker(raw_mk)) is not None
                )
            )
            out_rows.append(
                ScheduleRow(
                    schedule=form.key,
                    row_key=spec.key,
                    printed_label=printed_lbl,
                    row_order=spec_order,
                    column_meaning=spec.column_meaning or "stock_at_date",
                    amount=_scale_amount(val_dec, r_scale),
                    unit=spec.unit,
                    is_total=spec.is_total,
                    basis=col_basis,
                    basis_inferred=False,
                    fiscal_year=yr,
                    as_of_date=f"{yr}-12-31",
                    precision_eur=(
                        _precision_from_token(raw_tok, scale_eur=r_scale)
                        if spec.unit == "EUR"
                        else None
                    ),
                    page=page.number,
                    footnote_marks=marks,
                )
            )
        for rule in form.sum_rules:
            tot_spec = spec_by_key.get(rule.total_key)
            if tot_spec is None or tot_spec.transposed_row is None:
                continue
            tot_r = tot_spec.transposed_row
            if yr not in row_values.get(tot_r, {}):
                continue
            terms: list[Decimal] = []
            for add_key in rule.add_keys:
                add_spec = spec_by_key.get(add_key)
                if add_spec is not None and add_spec.transposed_row is not None:
                    ar = add_spec.transposed_row
                    if yr in row_values.get(ar, {}):
                        terms.append(
                            _scale_amount(row_values[ar][yr][0], row_scales.get(ar, default_scale))
                        )
            if terms:
                tot_scale = row_scales.get(tot_r, default_scale)
                out_checks.append(
                    _nr17_sum_check(
                        schedule=form.key,
                        check_kind=rule.check_kind,
                        fiscal_year=yr,
                        printed_eur=_scale_amount(row_values[tot_r][yr][0], tot_scale),
                        terms_eur=terms,
                        page_number=page.number,
                        scale_eur=tot_scale,
                    )
                )

    table_scale = row_scales.get(1, default_scale)
    return out_rows, out_checks, table_scale, page_footnotes


def parse_nr17_schedule_page(
    page: Page,
    *,
    start_idx: int,
    document_year: int,
    form: StatutoryScheduleForm,
    document_kind: str = "budget_plan",
) -> tuple[list[ScheduleRow], list[ScheduleCheck], int, dict[str, str]]:
    """Single shared parser for dual-layout total municipal debt schedules (horizontal & transposed)."""
    lines = page.lines[start_idx:]
    col_prefix = list(form.col_number_prefix)
    col_num_idx: int | None = None
    min_horiz_cols = max(
        len(col_prefix) + 1,
        len([r for r in form.rows if r.horizontal_col is not None and r.transposed_row is not None])
        - 4,
    )
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= min_horiz_cols and tokens[: len(col_prefix)] == col_prefix:
            col_num_idx = i
            break
    if col_num_idx is not None:
        return _parse_nr17_horizontal(
            page,
            lines=lines,
            col_num_idx=col_num_idx,
            document_kind=document_kind,
            document_year=document_year,
            form=form,
        )
    return _parse_nr17_transposed(
        page,
        lines=lines,
        document_kind=document_kind,
        document_year=document_year,
        form=form,
    )


# --- 2. `year_rows_numbered_cols` (`loans_nr2`) -----------------------------


def _parse_year_rows_numbered_cols(
    page: Page,
    *,
    start_idx: int,
    document_kind: str,
    document_year: int,
    form: StatutoryScheduleForm,
) -> ScheduleTable | None:
    lines = page.lines[start_idx:]
    col_prefix = list(form.col_number_prefix)
    col_num_idx: int | None = None
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= 5 and tokens[: len(col_prefix)] == col_prefix:
            col_num_idx = i
            break
    if col_num_idx is None:
        return None

    scale_eur = _detect_scale_eur(lines[:col_num_idx], form, page_number=page.number)
    col_words = lines[col_num_idx].words
    anchors = [
        _ColAnchor(w.text, w.x0 - 14.0, w.x1 + 20.0, w.centre)
        for w in col_words[1:]
        if w.text.isdigit()
    ]
    if not anchors:
        return None
    first_val_x = col_words[1].x0 - 18.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=50.0,
    )
    max_dist = max(24.0, col_spacing * 0.62)
    col_headers = _extract_column_headers(
        lines[:col_num_idx],
        anchors,
        max_dist=max_dist,
        form=form,
        first_val_x=first_val_x,
    )
    # Capture per-column unit phrases (e.g. `EUR / Ew.`) from unit-only header lines so
    # per-resident columns sharing a spanning header remain distinct from the total column.
    col_unit_phrases: dict[str, str] = {}
    for hline in lines[:col_num_idx]:
        hwords = _filter_superscripts(hline.words, drop_paren_markers=True)
        if not hwords or not _is_unit_only_header_line(hwords, form):
            continue
        by_col: dict[str, list[str]] = {}
        for hw in hwords:
            if hw.x0 < first_val_x:
                continue
            ck = _assign_word_to_anchor(hw, anchors, max_dist=max_dist, inside_margin=0.0)
            if ck is not None:
                by_col.setdefault(ck, []).append(hw.text)
        for ck, toks in by_col.items():
            phrase = _norm_ws(" ".join(toks))
            if phrase:
                col_unit_phrases[ck] = phrase

    col_spec_by_no: dict[str, ScheduleColumnSpec] = {
        str(c.number): c for c in form.columns if c.number is not None
    }
    row_spec_by_meaning: dict[str, tuple[int, ScheduleRowSpec]] = {
        r.column_meaning: (idx, r)
        for idx, r in enumerate(form.rows, start=1)
        if r.column_meaning is not None
    }

    body_lines = lines[col_num_idx + 1 :]
    footnotes = _collect_footnotes(body_lines, form)
    out_rows: list[ScheduleRow] = []
    out_checks: list[ScheduleCheck] = []
    problems: list[str] = []

    for line in body_lines:
        if _is_stop_heading(line, form):
            break
        if _is_footer_line(line, form, drop_single_letter=True) or _is_footnote_line(
            line, form, check_hints=True
        ):
            continue
        clean_words = _join_adjacent_numeric_words(
            _filter_superscripts(line.words, drop_paren_markers=True), join_split_signs=True
        )
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))
        yr_m = _YEAR_RE.search(left_text)
        if yr_m is None or not right_words:
            continue
        yr = int(yr_m.group(1))
        basis, basis_inferred = _infer_basis(
            left_text, yr, document_year, form, document_kind=document_kind
        )

        cells = _parse_row_cells_strict(
            right_words,
            anchors,
            max_dist=max_dist,
            form=form,
            page_number=page.number,
        )
        if not cells:
            continue

        by_meaning: dict[str, Decimal] = {}
        for cno, (val_dec, raw_tok) in cells.items():
            cspec = col_spec_by_no.get(cno)
            if cspec is None:
                continue
            cell_scale = 1 if cspec.unit == "EUR_per_resident" else scale_eur
            scaled = _scale_amount(val_dec, cell_scale)
            by_meaning[cspec.meaning] = scaled
            row_order, rspec = row_spec_by_meaning.get(
                cspec.meaning, (int(cno), ScheduleRowSpec(key=cspec.meaning))
            )
            as_of: str | None = None
            if cspec.date_role == "year_start":
                as_of = f"{yr}-01-01"
            elif cspec.date_role == "year_end":
                as_of = f"{yr}-12-31"
            col_lbl = col_headers.get(cno)
            if cspec.unit == "EUR_per_resident":
                unit_phrase = col_unit_phrases.get(cno)
                if unit_phrase and (col_lbl is None or unit_phrase.lower() not in col_lbl.lower()):
                    col_lbl = f"{col_lbl} ({unit_phrase})" if col_lbl else unit_phrase
            out_rows.append(
                ScheduleRow(
                    schedule=form.key,
                    row_key=rspec.key,
                    printed_label=col_lbl,
                    row_order=row_order,
                    column_meaning=cspec.meaning,
                    amount=scaled,
                    unit=cspec.unit,
                    is_total=rspec.is_total,
                    basis=basis,
                    basis_inferred=basis_inferred,
                    fiscal_year=yr,
                    as_of_date=as_of,
                    precision_eur=(
                        _precision_from_token(raw_tok, scale_eur=cell_scale)
                        if cspec.unit == "EUR"
                        else None
                    ),
                    page=page.number,
                )
            )

        for rule in form.sum_rules:
            if rule.check_kind == "rollforward" and rule.total_meaning is not None:
                required_meanings = (
                    rule.total_meaning,
                    *rule.add_meanings,
                    *rule.subtract_meanings,
                )
                present_meanings = [m for m in required_meanings if m in by_meaning]
                if not present_meanings:
                    continue
                missing_meanings = [m for m in required_meanings if m not in by_meaning]
                if missing_meanings:
                    problems.append(
                        f"Fehlender Operand ({', '.join(missing_meanings)}) für "
                        f"Fortschreibungsprüfung ({yr}) auf Seite {page.number}."
                    )
                    continue
                computed = sum((by_meaning[m] for m in rule.add_meanings), Decimal(0)) - sum(
                    (by_meaning[m] for m in rule.subtract_meanings), Decimal(0)
                )
                tol = Decimal(scale_eur)
                out_checks.append(
                    _make_check(
                        schedule=form.key,
                        check_kind="rollforward",
                        subject=f"rollforward:{yr}",
                        printed=by_meaning[rule.total_meaning],
                        computed=computed,
                        tolerance=tol,
                        fiscal_year=yr,
                        page_number=page.number,
                    )
                )

    if not out_rows:
        return None
    return ScheduleTable(
        schedule=form.key,
        legal_reference=form.legal_reference,
        title=_extract_title(lines[:col_num_idx]),
        pages=(page.number,),
        unit_eur=scale_eur,
        rows=tuple(out_rows),
        checks=tuple(out_checks),
        footnotes=footnotes,
        problems=tuple(problems),
        check_status=_aggregate_check_status(
            out_checks, has_rows=bool(out_rows), problems=problems
        ),
    )


# --- 3. `liabilities_maturity` (Anlage 4.2) ---------------------------------


def _match_row_spec(
    code: str | None,
    label_lower: str,
    specs: Sequence[ScheduleRowSpec],
    *,
    prefer_label_first: bool = False,
) -> tuple[int, ScheduleRowSpec] | None:
    """Match a row against ``specs`` by code and/or label tokens."""
    code_norm = code.strip().lower().rstrip(".") if code is not None else None
    if prefer_label_first:
        label_hits: list[tuple[int, ScheduleRowSpec]] = [
            (idx, spec)
            for idx, spec in enumerate(specs, start=1)
            if spec.label_tokens and all(tok in label_lower for tok in spec.label_tokens)
        ]
        if label_hits:
            # 1. Exact code + label match always wins (e.g. `2.4 nicht aufzulösende Beiträge`).
            if code_norm is not None:
                for idx, spec in label_hits:
                    if spec.code is not None and spec.code.strip().lower().rstrip(".") == code_norm:
                        return (idx, spec)
            # 2. Drop any match whose tokens are strictly shadowed as substrings of another match
            # (e.g. `aufzulösende beiträge` shadowed by `nicht aufzulösende beiträge`), preserving
            # form declaration order for unrelated multi-token hits.
            filtered = [
                (idx, spec)
                for idx, spec in label_hits
                if not any(
                    other_spec is not spec
                    and all(
                        any(
                            tok in otok and len(otok) > len(tok) for otok in other_spec.label_tokens
                        )
                        for tok in spec.label_tokens
                    )
                    for _oidx, other_spec in label_hits
                )
            ]
            return (filtered or label_hits)[0]
    if code_norm is not None:
        for idx, spec in enumerate(specs, start=1):
            if spec.code is not None and spec.code.strip().lower().rstrip(".") == code_norm:
                return (idx, spec)
    for idx, spec in enumerate(specs, start=1):
        if spec.label_tokens and all(tok in label_lower for tok in spec.label_tokens):
            return (idx, spec)
    return None


def _parse_liabilities_maturity(
    page: Page,
    *,
    start_idx: int,
    document_year: int,
    form: StatutoryScheduleForm,
) -> ScheduleTable | None:
    lines = page.lines[start_idx:]
    col_prefix = list(form.col_number_prefix)
    col_num_idx: int | None = None
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= 7 and tokens[: len(col_prefix)] == col_prefix:
            col_num_idx = i
            break
    if col_num_idx is None:
        return None

    scale_eur = _detect_scale_eur(
        lines[:col_num_idx], form, default_scale_eur=1, page_number=page.number
    )
    col_words = lines[col_num_idx].words
    # Columns 1 & 2 are row label / code; columns 3..end are the 5 numeric columns
    # (note: 2022-2024 print column numbers `1 2 3 4 5 6 8`, 2025 prints `1 2 3 4 5 6 7`).
    num_col_words = [w for w in col_words[2:] if w.text.isdigit()]
    if len(num_col_words) < len(form.columns):
        return None
    # Map positional numeric anchors directly to `form.columns`
    anchors = [
        _ColAnchor(cspec.meaning, w.x0 - 20.0, w.x1 + 22.0, w.centre)
        for cspec, w in zip(form.columns, num_col_words, strict=False)
    ]
    col_spec_by_meaning = {c.meaning: c for c in form.columns}
    first_val_x = num_col_words[0].x0 - 30.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=60.0,
    )
    max_dist = max(28.0, col_spacing * 0.62)

    body_lines = lines[col_num_idx + 1 :]
    footnotes = _collect_footnotes(body_lines, form)
    out_rows: list[ScheduleRow] = []
    # Track values by (row_key, meaning) for sum checks
    matrix: dict[str, dict[str, Decimal]] = {}
    code_re = re.compile(form.row_code_pattern) if form.row_code_pattern else None
    memo_section = form.memo_section_name

    pending_label_parts: list[str] = []
    pending_code: str | None = None
    in_memo = False
    has_flushed_in_section = False
    active_row: tuple[str | None, list[str], dict[str, tuple[Decimal, str]], int] | None = None

    def _flush_row(
        code: str | None,
        label: str,
        cells: dict[str, tuple[Decimal, str]],
        line_page: int,
    ) -> None:
        nonlocal in_memo
        label_norm = _norm_ws(label)
        label_low = label_norm.lower()
        candidates = (
            [r for r in form.rows if r.section == memo_section]
            if (in_memo and memo_section is not None)
            else [r for r in form.rows if memo_section is None or r.section != memo_section]
        )
        matched = _match_row_spec(code, label_low, candidates)
        if matched is None:
            matched = _match_row_spec(code, label_low, form.rows)
        if matched is None:
            return
        _local_idx, spec = matched
        row_order = next(
            (i for i, r in enumerate(form.rows, start=1) if r.key == spec.key),
            _local_idx,
        )
        for meaning, (val_dec, raw_tok) in cells.items():
            cspec = col_spec_by_meaning[meaning]
            scaled = _scale_amount(val_dec, scale_eur)
            matrix.setdefault(spec.key, {})[meaning] = scaled
            fy = document_year - 1 if cspec.date_role == "prior_year_end" else document_year
            as_of = f"{fy}-12-31"
            out_rows.append(
                ScheduleRow(
                    schedule=form.key,
                    row_key=spec.key,
                    printed_label=label_norm,
                    row_order=row_order,
                    column_meaning=meaning,
                    amount=scaled,
                    unit=cspec.unit,
                    is_total=spec.is_total,
                    basis="actual",
                    basis_inferred=False,
                    fiscal_year=fy,
                    as_of_date=as_of,
                    precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                    page=line_page,
                    section=spec.section,
                )
            )

    def _flush_active() -> None:
        nonlocal active_row, has_flushed_in_section
        if active_row is None:
            return
        acode, aparts, acells, apage = active_row
        active_row = None
        joined_lbl = _join_dehyphenated(aparts)
        if joined_lbl:
            _flush_row(acode, joined_lbl, acells, apage)
            has_flushed_in_section = True

    for line in body_lines:
        if _is_footer_line(line, form, drop_single_letter=True):
            continue
        text = _norm_ws(line.text)
        low = text.lower()
        if form.memo_section_token and low.startswith(form.memo_section_token):
            _flush_active()
            in_memo = True
            has_flushed_in_section = False
            pending_label_parts = []
            pending_code = None
            continue
        clean_words = _join_adjacent_numeric_words(
            _filter_superscripts(line.words, drop_paren_markers=True), join_split_signs=True
        )
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))

        cells = _parse_row_cells_strict(
            right_words,
            anchors,
            max_dist=max_dist,
            form=form,
            page_number=page.number,
        )

        code_m = None if (in_memo or code_re is None) else code_re.search(left_text)
        if code_m and not cells:
            _flush_active()
            pending_code = code_m.group(1)
            pending_label_parts = [left_text]
            continue

        if cells:
            _flush_active()
            if code_m:
                row_code = code_m.group(1)
                row_parts = [left_text] if left_text else []
                pending_code = None
                pending_label_parts = []
            elif pending_code is not None or not has_flushed_in_section:
                row_code = pending_code
                row_parts = (
                    [*pending_label_parts, left_text] if left_text else list(pending_label_parts)
                )
                pending_code = None
                pending_label_parts = []
            else:
                row_code = None
                row_parts = [left_text] if left_text else []
                pending_code = None
                pending_label_parts = []
            if row_parts:
                active_row = (row_code, row_parts, cells, page.number)
        elif left_text and not _is_footnote_line(line, form, check_hints=True):
            if active_row is not None and not (
                form.total_row_token and left_text.lower().startswith(form.total_row_token)
            ):
                active_row[1].append(left_text)
            elif (pending_code is not None or not has_flushed_in_section) and not any(
                tok in left_text.lower() for tok in form.header_skip_tokens
            ):
                pending_label_parts.append(left_text)

    _flush_active()

    if not out_rows:
        return None

    out_checks: list[ScheduleCheck] = []
    tol = Decimal("0.02") if scale_eur == 1 else Decimal(scale_eur)
    for rule in form.sum_rules:
        if rule.check_kind == "horizontal_sum" and rule.total_meaning is not None:
            for rkey, cols in matrix.items():
                if rule.total_meaning not in cols:
                    continue
                if not any(m in cols for m in rule.add_meanings):
                    continue
                computed = sum((cols.get(m, Decimal(0)) for m in rule.add_meanings), Decimal(0))
                out_checks.append(
                    _make_check(
                        schedule=form.key,
                        check_kind="horizontal_sum",
                        subject=f"{rkey}:horizontal",
                        printed=cols[rule.total_meaning],
                        computed=computed,
                        tolerance=tol,
                        fiscal_year=document_year,
                        page_number=page.number,
                    )
                )
        elif rule.check_kind == "vertical_sum":
            tot_cols = matrix.get(rule.total_key, {})
            for cspec in form.columns:
                m = cspec.meaning
                if m not in tot_cols:
                    continue
                terms = [matrix[k][m] for k in rule.add_keys if m in matrix.get(k, {})]
                if not terms:
                    continue
                fy = document_year - 1 if cspec.date_role == "prior_year_end" else document_year
                out_checks.append(
                    _make_check(
                        schedule=form.key,
                        check_kind="vertical_sum",
                        subject=f"{rule.total_key}:{m}",
                        printed=tot_cols[m],
                        computed=sum(terms, Decimal(0)),
                        tolerance=tol,
                        fiscal_year=fy,
                        page_number=page.number,
                    )
                )

    return ScheduleTable(
        schedule=form.key,
        legal_reference=form.legal_reference,
        title=_extract_title(lines[:col_num_idx]),
        pages=(page.number,),
        unit_eur=scale_eur,
        rows=tuple(out_rows),
        checks=tuple(out_checks),
        footnotes=footnotes,
        check_status=_aggregate_check_status(out_checks, has_rows=bool(out_rows)),
    )


# --- 4. `dynamic_rows_year_cols` (`credit_like_nr9`) ------------------------


def _find_empty_notice(lines: Sequence[Line], form: StatutoryScheduleForm) -> str | None:
    """Return explicit empty-notice text (e.g. ``Fehlanzeige``) if present in ``lines``."""
    body_slice = [
        _norm_ws(line.text)
        for line in lines
        if not _is_footer_line(line, form, drop_single_letter=True)
    ]
    joined_low = " ".join(body_slice).lower()
    if not any(tok in joined_low for tok in form.empty_notice_tokens):
        return None
    notice_lines = [
        txt for txt in body_slice if any(tok in txt.lower() for tok in form.empty_notice_tokens)
    ]
    fallback = form.empty_notice_tokens[0].capitalize() if form.empty_notice_tokens else ""
    return " ".join(notice_lines) or fallback


def _parse_dynamic_rows_year_cols(
    page: Page,
    *,
    start_idx: int,
    document_kind: str,
    document_year: int,
    form: StatutoryScheduleForm,
) -> ScheduleTable | None:
    lines = page.lines[start_idx:]
    # Check for explicit empty notice (e.g. `Fehlanzeige`) before requiring a year header row
    notice_lines: list[Line] = []
    for line in lines:
        if _is_stop_heading(line, form):
            break
        notice_lines.append(line)
    notice = _find_empty_notice(notice_lines, form)
    year_line_idx: int | None = None
    year_words: list[tuple[int, Word]] = []
    for i, line in enumerate(notice_lines):
        yrs = sorted(
            ((int(w.text), w) for w in line.words if _EXACT_YEAR_RE.fullmatch(w.text)),
            key=lambda pair: pair[1].centre,
        )
        if len(yrs) >= 3 or (len(yrs) == 2 and yrs[1][0] - yrs[0][0] == 1):
            year_line_idx = i
            year_words = yrs
            break
    if year_line_idx is None:
        if notice is not None:
            return ScheduleTable(
                schedule=form.key,
                legal_reference=form.legal_reference,
                title=_extract_title(notice_lines),
                pages=(page.number,),
                unit_eur=_detect_scale_eur(
                    notice_lines, form, default_scale_eur=1, page_number=page.number
                ),
                is_empty_notice=True,
                empty_notice_text=notice,
                check_status="empty_notice",
            )
        return None

    scale_eur = _detect_scale_eur(
        lines[: year_line_idx + 1], form, default_scale_eur=1, page_number=page.number
    )
    anchors = [_ColAnchor(str(yr), yw.x0 - 18.0, yw.x1 + 18.0, yw.centre) for yr, yw in year_words]
    first_val_x = anchors[0].x0 - 14.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=50.0,
    )
    max_dist = max(24.0, col_spacing * 0.62)

    # Determine left label boundary before optional date-range columns (e.g. Beginn / Ende)
    label_max_x = first_val_x
    if form.date_column_tokens:
        for hline in lines[max(0, year_line_idx - 1) : year_line_idx + 2]:
            for w in hline.words:
                if w.x0 < first_val_x and any(
                    tok in w.text.lower() for tok in form.date_column_tokens
                ):
                    label_max_x = min(label_max_x, w.x0 - 8.0)

    # Skip optional sub-header lines (e.g. `Grund`, `Beginn Ende in EUR ...`)
    body_start = year_line_idx + 1
    while body_start < len(lines):
        low = _norm_ws(lines[body_start].text).lower()
        if any(tok in low for tok in form.header_skip_tokens) and not any(
            _parse_german_decimal(
                w.text,
                form.empty_cell_markers,
                allow_percent=False,
                allow_currency=True,
                allow_trailing_sign=True,
            )
            is not None
            for w in lines[body_start].words
            if w.x0 >= first_val_x
        ):
            body_start += 1
        else:
            break

    body_lines = lines[body_start:]
    footnotes = _collect_footnotes(body_lines, form)

    # Collect numeric lines and standalone label lines, then attach each standalone label
    # line to its vertically nearest numeric row (handles inline, label-below, and
    # centered 3-line blocks uniformly across layouts).
    num_rows: list[tuple[float, list[tuple[float, str]], dict[int, tuple[Decimal, str]]]] = []
    standalone_labels: list[tuple[float, str]] = []

    for line in body_lines:
        if _is_stop_heading(line, form):
            break
        if _is_footer_line(line, form, drop_single_letter=True) or _is_footnote_line(
            line, form, check_hints=True
        ):
            continue
        clean_words = _join_adjacent_numeric_words(
            _filter_superscripts(line.words, drop_paren_markers=True), join_split_signs=True
        )
        left_words = [w for w in clean_words if w.x0 < label_max_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))

        # Ignore pure date-only prefix columns (`01.01.2020 31.12.2025`) when building label
        label_tokens_clean = [tok for tok in left_text.split() if not _DATE_RE.fullmatch(tok)]
        label_clean = _norm_ws(" ".join(label_tokens_clean))

        raw_vals = _parse_row_cells_strict(
            right_words,
            anchors,
            max_dist=max_dist,
            form=form,
            page_number=page.number,
        )
        vals: dict[int, tuple[Decimal, str]] = {int(k): v for k, v in raw_vals.items()}

        if vals:
            parts: list[tuple[float, str]] = [(line.y0, label_clean)] if label_clean else []
            num_rows.append((line.y0, parts, vals))
        elif label_clean:
            standalone_labels.append((line.y0, label_clean))

    if not num_rows:
        return None

    for lbl_y, lbl_txt in standalone_labels:
        nearest_idx = min(range(len(num_rows)), key=lambda i: abs(num_rows[i][0] - lbl_y))
        if abs(num_rows[nearest_idx][0] - lbl_y) <= 12.0:
            num_rows[nearest_idx][1].append((lbl_y, lbl_txt))

    entries: list[tuple[str, dict[int, tuple[Decimal, str]]]] = []
    for idx_r, (_ny, parts, vals) in enumerate(num_rows, start=1):
        ordered_parts = [txt for _y, txt in sorted(parts, key=lambda item: -item[0])]
        lbl = _norm_ws(" ".join(ordered_parts)) or f"item_{idx_r}"
        entries.append((lbl, vals))

    out_rows: list[ScheduleRow] = []
    seen_slugs: dict[str, int] = {}
    non_total_by_yr: dict[int, list[Decimal]] = {}
    total_by_yr: dict[int, Decimal] = {}
    for row_ord, (lbl, vals) in enumerate(entries, start=1):
        is_total = bool(form.total_row_token and lbl.lower().startswith(form.total_row_token))
        base_slug = _slugify(lbl)
        count = seen_slugs.get(base_slug, 0) + 1
        seen_slugs[base_slug] = count
        row_key = base_slug if count == 1 else f"{base_slug}_{count}"
        for yr, (val_dec, raw_tok) in sorted(vals.items()):
            basis, basis_inferred = _infer_basis(
                lbl, yr, document_year, form, document_kind=document_kind
            )
            meaning = "actual" if basis == "actual" else "plan"
            scaled = _scale_amount(val_dec, scale_eur)
            if is_total:
                total_by_yr[yr] = scaled
            else:
                non_total_by_yr.setdefault(yr, []).append(scaled)
            out_rows.append(
                ScheduleRow(
                    schedule=form.key,
                    row_key=row_key,
                    printed_label=lbl,
                    row_order=row_ord,
                    column_meaning=meaning,
                    amount=scaled,
                    unit="EUR",
                    is_total=is_total,
                    basis=basis,
                    basis_inferred=basis_inferred,
                    fiscal_year=yr,
                    precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                    page=page.number,
                )
            )

    out_checks: list[ScheduleCheck] = []
    tol = Decimal("0.02") if scale_eur == 1 else Decimal(scale_eur)
    for yr, printed_tot in sorted(total_by_yr.items()):
        terms = non_total_by_yr.get(yr, [])
        if terms:
            out_checks.append(
                _make_check(
                    schedule=form.key,
                    check_kind="vertical_sum",
                    subject=f"total:{yr}",
                    printed=printed_tot,
                    computed=sum(terms, Decimal(0)),
                    tolerance=tol,
                    fiscal_year=yr,
                    page_number=page.number,
                )
            )

    return ScheduleTable(
        schedule=form.key,
        legal_reference=form.legal_reference,
        title=_extract_title(lines[:year_line_idx]),
        pages=(page.number,),
        unit_eur=scale_eur,
        rows=tuple(out_rows),
        checks=tuple(out_checks),
        footnotes=footnotes,
        check_status=_aggregate_check_status(out_checks, has_rows=bool(out_rows)),
    )


# --- 5. `ve_matrix` (`ve_maturities`) ---------------------------------------


def _parse_ve_matrix(
    page: Page,
    *,
    start_idx: int,
    document_kind: str,
    document_year: int,
    form: StatutoryScheduleForm,
) -> ScheduleTable | None:
    lines = page.lines[start_idx:]
    col_num_idx: int | None = None
    for i, line in enumerate(lines):
        if _is_stop_heading(line, form):
            break
        tokens = [w.text for w in line.words]
        if len(tokens) >= 3 and tokens[:3] == ["1", "2", "3"]:
            col_num_idx = i
            break
    if col_num_idx is None:
        return None

    header_lines = lines[:col_num_idx]
    scale_eur = _detect_scale_eur(
        header_lines,
        form,
        default_scale_eur=form.default_unit_eur or 1,
        page_number=page.number,
    )

    # Extract maturity years from header using state-form open-ended tokens
    year_tokens: list[tuple[int, bool, Word]] = []
    year_line_idx: int | None = None
    for idx_h, hline in enumerate(header_lines):
        found: list[tuple[int, bool, Word]] = []
        for w in hline.words:
            m = _VE_YEAR_RE.fullmatch(w.text)
            if m:
                found.append((int(m.group(1)), bool(m.group(2)), w))
            elif form.open_ended_year_tokens and any(
                w.text.lower().startswith(tok) for tok in form.open_ended_year_tokens
            ):
                last_yr = found[-1][0] + 1 if found else document_year + 1
                found.append((last_yr, True, w))
        if len(found) >= 2:
            year_tokens = sorted(found, key=lambda t: t[2].centre)
            year_line_idx = idx_h

    if not year_tokens or year_line_idx is None:
        return None

    col_words = lines[col_num_idx].words
    num_cols = [w for w in col_words[1:] if w.text.isdigit()]
    if not num_cols:
        return None

    # Classify each numeric column anchor directly from the header words above it using the
    # state form's supplement/change tokens rather than assuming fixed column positions.
    col_header_band = header_lines[max(0, year_line_idx - 1) : col_num_idx]
    num_col_centres = [cw.centre for cw in num_cols]
    col_step = min(
        (num_col_centres[i + 1] - num_col_centres[i] for i in range(len(num_col_centres) - 1)),
        default=42.0,
    )
    col_hdr_words: list[list[str]] = [[] for _ in num_cols]
    for hline in col_header_band:
        for hw in hline.words:
            best_i = min(
                range(len(num_cols)),
                key=lambda i: abs(hw.centre - num_col_centres[i]),
            )
            if abs(hw.centre - num_col_centres[best_i]) <= max(24.0, col_step * 0.65):
                col_hdr_words[best_i].append(hw.text.lower())

    change_tokens = tuple(
        dict.fromkeys((*form.supplement_change_tokens, *form.change_column_tokens))
    )

    def _classify_ve_col(tokens: Sequence[str]) -> tuple[str, str]:
        joined = " ".join(tokens)
        if form.supplement_new_tokens and any(tok in joined for tok in form.supplement_new_tokens):
            return "supplement_new", "maturity_year"
        if change_tokens and any(tok in joined for tok in change_tokens):
            return "supplement_change", "change"
        if form.supplement_previous_tokens and any(
            tok in joined for tok in form.supplement_previous_tokens
        ):
            return "supplement_previous", "maturity_year"
        return "plan", "maturity_year"

    # Map each column to its maturity year and classified (basis, column_meaning)
    even_group = len(num_cols) % len(year_tokens) == 0
    group_size = len(num_cols) // len(year_tokens) if even_group else 1
    raw_cols: list[tuple[int, bool, str, str, Word]] = []
    for idx_c, cw in enumerate(num_cols):
        if even_group and group_size >= 1:
            myr, is_open, _yw = year_tokens[idx_c // group_size]
        else:
            preceding = [t for t in year_tokens if t[2].x0 <= cw.centre + 12.0]
            myr, is_open, _yw = (
                preceding[-1]
                if preceding
                else min(year_tokens, key=lambda t: abs(t[2].centre - cw.centre))
            )
        basis, col_meaning = _classify_ve_col(col_hdr_words[idx_c])
        raw_cols.append((myr, is_open, basis, col_meaning, cw))

    # A maturity year with a sibling supplement_change / supplement_new column marks its plain
    # year column as supplement_previous (the pre-supplement base), never as an amended total.
    years_with_supp_delta = {
        (myr, is_open)
        for myr, is_open, basis, _cm, _cw in raw_cols
        if basis in {"supplement_change", "supplement_new"}
    }

    col_meta: dict[str, tuple[int, bool, str, str]] = {}
    anchors: list[_ColAnchor] = []
    has_supplement_cols = bool(years_with_supp_delta) or any(
        basis != "plan" for _myr, _op, basis, _cm, _cw in raw_cols
    )
    anchor_pad_l = 14.0 if has_supplement_cols else 18.0
    anchor_pad_r = 14.0 if has_supplement_cols else 22.0
    for idx_c, (myr, is_open, basis, col_meaning, cw) in enumerate(raw_cols):
        if basis == "plan" and (myr, is_open) in years_with_supp_delta:
            basis = "supplement_previous"
        suffix = {
            "supplement_change": "chg",
            "supplement_new": "new",
            "supplement_previous": "prev",
        }.get(basis, "plan")
        ckey = f"{myr}:{suffix}"
        if ckey in col_meta:
            ckey = f"{myr}:{suffix}:{idx_c}"
        col_meta[ckey] = (myr, is_open, basis, col_meaning)
        anchors.append(_ColAnchor(ckey, cw.x0 - anchor_pad_l, cw.x1 + anchor_pad_r, cw.centre))

    # Separate anchors for the memo borrowing row, which aligns to the year headers
    memo_anchors: list[_ColAnchor] = []
    for myr, _open, yw in year_tokens:
        memo_key = next(
            (k for k, (m, _op, _b, cm) in col_meta.items() if m == myr and cm == "maturity_year"),
            next((k for k, (m, _op, _b, _cm) in col_meta.items() if m == myr), None),
        )
        if memo_key is not None:
            memo_anchors.append(_ColAnchor(memo_key, yw.x0 - 20.0, yw.x1 + 24.0, yw.centre))
    first_val_x = anchors[0].x0 - 14.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=42.0,
    )
    max_dist = max(20.0, col_spacing * 0.62)

    body_lines = lines[col_num_idx + 1 :]
    footnotes = _collect_footnotes(body_lines, form)

    memo_row_spec = next((r for r in form.rows if r.column_meaning == "memo_borrowing"), None)
    total_row_spec = next((r for r in form.rows if r.is_total), None)
    memo_row_key = memo_row_spec.key if memo_row_spec is not None else "memo"
    total_row_key = total_row_spec.key if total_row_spec is not None else "total"

    out_rows: list[ScheduleRow] = []
    row_matrix: dict[str, dict[str, Decimal]] = {}
    non_total_keys: list[str] = []
    in_memo = False
    memo_label_parts: list[str] = []
    last_memo_row_indices: list[int] = []
    last_memo_y: float | None = None
    row_order_counter = 0

    for line in body_lines:
        if _is_stop_heading(line, form):
            break
        if _is_footer_line(line, form, drop_single_letter=True):
            continue
        text = _norm_ws(line.text)
        low = text.lower()
        if form.memo_section_token and low.startswith(form.memo_section_token):
            in_memo = True
            last_memo_row_indices = []
            last_memo_y = None
            remainder = _norm_ws(text[len(form.memo_section_token) :].lstrip(": "))
            if remainder:
                memo_label_parts = [remainder]
            continue
        clean_words = _join_adjacent_numeric_words(
            _filter_superscripts(line.words, drop_paren_markers=True), join_split_signs=True
        )
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))

        use_anchors = (
            memo_anchors if (in_memo and has_supplement_cols and memo_anchors) else anchors
        )
        use_max_dist = max(32.0, max_dist) if (in_memo and has_supplement_cols) else max_dist
        cells = _parse_row_cells_strict(
            right_words,
            use_anchors,
            max_dist=use_max_dist,
            form=form,
            page_number=page.number,
        )
        if not cells:
            if in_memo and left_text:
                if (
                    last_memo_row_indices
                    and last_memo_y is not None
                    and abs(last_memo_y - line.y0) <= 15.0
                ):
                    for r_idx in last_memo_row_indices:
                        prev_lbl = out_rows[r_idx].printed_label or ""
                        out_rows[r_idx] = replace(
                            out_rows[r_idx],
                            printed_label=_norm_ws(f"{prev_lbl} {left_text}"),
                        )
                    last_memo_y = line.y0
                else:
                    memo_label_parts.append(left_text)
            continue

        row_order_counter += 1
        if in_memo:
            row_key = memo_row_key
            is_total = False
            section: str | None = form.memo_section_name
            printed_label = _norm_ws(" ".join([*memo_label_parts, left_text])) or (
                form.memo_section_name or row_key
            )
            memo_label_parts = []
            last_memo_row_indices = []
            last_memo_y = line.y0
        elif form.total_row_token and low.startswith(form.total_row_token):
            row_key = total_row_key
            is_total = True
            section = None
            printed_label = left_text or text
        else:
            yr_m = _YEAR_RE.search(left_text)
            if yr_m is None:
                continue
            plan_yr = int(yr_m.group(1))
            row_key = f"{form.dynamic_row_key_prefix}{plan_yr}"
            is_total = False
            section = None
            printed_label = left_text
            if row_key not in non_total_keys:
                non_total_keys.append(row_key)

        for ckey, (val_dec, raw_tok) in cells.items():
            myr, is_open, basis, col_meaning = col_meta[ckey]
            scaled = _scale_amount(val_dec, scale_eur)
            row_matrix.setdefault(row_key, {})[ckey] = scaled
            if in_memo:
                last_memo_row_indices.append(len(out_rows))
            out_rows.append(
                ScheduleRow(
                    schedule=form.key,
                    row_key=row_key,
                    printed_label=printed_label,
                    row_order=row_order_counter,
                    column_meaning="memo_borrowing" if in_memo else col_meaning,
                    amount=scaled,
                    unit="EUR",
                    is_total=is_total,
                    basis="plan" if in_memo else basis,
                    basis_inferred=False,
                    fiscal_year=document_year,
                    maturity_year=myr,
                    maturity_open_ended=is_open,
                    precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                    page=page.number,
                    section=section,
                )
            )

    if not out_rows:
        return None

    out_checks: list[ScheduleCheck] = []
    tot_cols = row_matrix.get(total_row_key, {})
    tol = Decimal(scale_eur)
    for ckey, printed_val in tot_cols.items():
        terms = [row_matrix[k][ckey] for k in non_total_keys if ckey in row_matrix.get(k, {})]
        computed = sum(terms, Decimal(0))
        out_checks.append(
            _make_check(
                schedule=form.key,
                check_kind="vertical_sum",
                subject=f"{total_row_key}:{ckey}",
                printed=printed_val,
                computed=computed,
                tolerance=tol,
                fiscal_year=document_year,
                page_number=page.number,
            )
        )

    return ScheduleTable(
        schedule=form.key,
        legal_reference=form.legal_reference,
        title=_extract_title(header_lines),
        pages=(page.number,),
        unit_eur=scale_eur,
        rows=tuple(out_rows),
        checks=tuple(out_checks),
        footnotes=footnotes,
        check_status=_aggregate_check_status(out_checks, has_rows=bool(out_rows)),
    )


# --- 6. `numbered_section_rows_cols` (`reserves_provisions_nr4`) ------------


def _parse_numbered_section_rows_cols(
    page: Page,
    *,
    start_idx: int,
    document_kind: str,
    document_year: int,
    form: StatutoryScheduleForm,
) -> ScheduleTable | None:
    lines = page.lines[start_idx:]

    # Check statutory empty notice (`Fehlanzeige`) before table parsing
    col_prefix = list(form.col_number_prefix)
    col_num_idx: int | None = None
    for i, line in enumerate(lines):
        if _is_stop_heading(line, form):
            break
        tokens = [w.text for w in line.words]
        if len(tokens) >= 6 and tokens[: len(col_prefix)] == col_prefix:
            col_num_idx = i
            break

    if col_num_idx is None:
        # Check whether the page carries an explicit empty notice (`Fehlanzeige`)
        stop_slice: list[Line] = []
        for line in lines:
            if _is_stop_heading(line, form):
                break
            stop_slice.append(line)
        notice_text = _find_empty_notice(stop_slice, form)
        if notice_text is not None:
            return ScheduleTable(
                schedule=form.key,
                legal_reference=form.legal_reference,
                title=_extract_title(lines),
                pages=(page.number,),
                unit_eur=form.default_unit_eur,
                is_empty_notice=True,
                empty_notice_text=notice_text,
                rows=(),
                checks=(),
                check_status="empty_notice",
            )
        return None

    header_lines = lines[:col_num_idx]
    scale_eur = _detect_scale_eur(
        header_lines, form, default_scale_eur=form.default_unit_eur, page_number=page.number
    )
    col_words = lines[col_num_idx].words
    # Columns 3..8 are the numeric columns
    col_spec_by_no = {str(c.number): c for c in form.columns if c.number is not None}
    num_col_words = [w for w in col_words if w.text in col_spec_by_no]
    if len(num_col_words) < 4:
        return None

    anchors = [_ColAnchor(w.text, w.x0 - 16.0, w.x1 + 20.0, w.centre) for w in num_col_words]
    first_val_x = anchors[0].x0 - 14.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=42.0,
    )
    max_dist = max(20.0, col_spacing * 0.62)

    # Extract explicit header years/dates per column anchor if printed
    col_year_by_no: dict[str, int] = {}
    for hline in header_lines:
        for w in hline.words:
            dm = _DATE_RE.search(w.text)
            yr_val = (
                int(dm.group(3))
                if dm
                else (int(w.text) if _EXACT_YEAR_RE.fullmatch(w.text) else None)
            )
            if yr_val is not None:
                cno = _assign_word_to_anchor(w, anchors, max_dist=max_dist * 1.4, inside_margin=0.0)
                if cno is not None and cno not in col_year_by_no:
                    col_year_by_no[cno] = yr_val
    for cno, cspec in col_spec_by_no.items():
        if cno not in col_year_by_no:
            col_year_by_no[cno] = document_year + (cspec.year_offset or 0)

    body_lines = lines[col_num_idx + 1 :]
    footnotes = _collect_footnotes(body_lines, form)
    code_re = re.compile(form.row_code_pattern) if form.row_code_pattern else None
    section_re = re.compile(form.section_heading_pattern) if form.section_heading_pattern else None

    out_rows: list[ScheduleRow] = []
    # matrix[row_key][col_no] = Decimal
    matrix: dict[str, dict[str, Decimal]] = {}
    pending_code: str | None = None
    pending_label_parts: list[str] = []
    pending_last_y: float | None = None
    last_row_indices: list[int] = []
    last_row_y: float | None = None
    in_section_heading = False
    section_no_re = re.compile(form.section_number_pattern) if form.section_number_pattern else None

    for line in body_lines:
        if _is_stop_heading(line, form):
            break
        if section_no_re is not None and section_no_re.fullmatch(_norm_ws(line.text)):
            # A section number on a line of its own (`3`) stands in the middle of its wrapped
            # heading: what precedes it and what follows up to the next coded row is no row label.
            in_section_heading = True
            pending_code = None
            pending_label_parts = []
            last_row_indices = []
            last_row_y = None
            continue
        if _is_footer_line(line, form, drop_single_letter=True) or _is_footnote_line(
            line, form, check_hints=True
        ):
            continue
        clean_words = _join_adjacent_numeric_words(
            _filter_superscripts(line.words, drop_paren_markers=True), join_split_signs=True
        )
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))

        cells = _parse_row_cells_strict(
            right_words,
            anchors,
            max_dist=max_dist,
            form=form,
            page_number=page.number,
        )

        code_m = code_re.match(left_text) if code_re is not None else None
        if code_m or cells:
            in_section_heading = False
        elif in_section_heading:
            continue
        if not cells:
            if code_m:
                pending_code = code_m.group(1)
                pending_label_parts = [left_text]
                pending_last_y = line.y0
                last_row_indices = []
                last_row_y = None
            elif left_text and not (section_re is not None and section_re.fullmatch(left_text)):
                # Trailing continuation lines below a wrapped numeric row (e.g. row 3.10 wrapping
                # across lines below the numbers) attach to the just-emitted row rather than
                # bleeding into the next row's pending label.
                prev_lbl_tail = (
                    out_rows[last_row_indices[0]].printed_label or "" if last_row_indices else ""
                )
                prev_toks = prev_lbl_tail.split()
                prev_last = prev_toks[-1] if prev_toks else ""
                prev_incomplete = bool(
                    last_row_indices
                    and (
                        len(prev_toks) <= 1
                        or prev_lbl_tail.endswith((",", "-"))
                        or (prev_last[:1].islower() and prev_last not in {"ist", "sind"})
                    )
                )
                if (
                    last_row_indices
                    and last_row_y is not None
                    and abs(last_row_y - line.y0) <= 15.0
                    and (left_text[:1].islower() or prev_incomplete)
                ):
                    for r_idx in last_row_indices:
                        prev_lbl = out_rows[r_idx].printed_label or ""
                        out_rows[r_idx] = replace(
                            out_rows[r_idx],
                            printed_label=_norm_ws(f"{prev_lbl} {left_text}"),
                        )
                    last_row_y = line.y0
                else:
                    if pending_code is not None:
                        # A blank coded row above (e.g. 3.9 with no values) does not own
                        # wrapped heading lines that precede the next row (e.g. 3.10).
                        pending_code = None
                        pending_label_parts = []
                    pending_label_parts.append(left_text)
                    pending_last_y = line.y0
                    last_row_indices = []
                    last_row_y = None
            continue

        if code_m:
            row_code = code_m.group(1)
            rest_after_code = left_text[code_m.end() :].strip()
            if (
                pending_code is None
                and pending_label_parts
                and pending_last_y is not None
                and abs(pending_last_y - line.y0) <= 15.0
            ):
                row_label = _norm_ws(" ".join([row_code, *pending_label_parts, rest_after_code]))
            else:
                row_label = left_text
            match_label = left_text if rest_after_code else row_label
        else:
            row_code = pending_code
            row_label = _norm_ws(" ".join([*pending_label_parts, left_text]))
            match_label = row_label
        pending_code = None
        pending_label_parts = []
        pending_last_y = None

        # Match by label_tokens FIRST (longest token match, breaking ties by code) so both
        # duplicate printed codes (Plan 2022 p.18) and substring pairs (2.3 vs 2.4) map right!
        matched = _match_row_spec(row_code, match_label.lower(), form.rows, prefer_label_first=True)
        if matched is None:
            last_row_indices = []
            last_row_y = None
            continue
        row_order, spec = matched
        last_row_indices = []
        last_row_y = line.y0
        for cno, (val_dec, raw_tok) in cells.items():
            cspec = col_spec_by_no[cno]
            scaled = _scale_amount(val_dec, scale_eur)
            matrix.setdefault(spec.key, {})[cno] = scaled
            fy = col_year_by_no[cno]
            as_of: str | None = None
            if cspec.date_role == "year_start":
                as_of = f"{fy}-01-01"
            elif cspec.date_role == "year_end":
                as_of = f"{fy}-12-31"
            basis, basis_inferred = _infer_basis(
                "", fy, document_year, form, document_kind=document_kind
            )
            last_row_indices.append(len(out_rows))
            out_rows.append(
                ScheduleRow(
                    schedule=form.key,
                    row_key=spec.key,
                    printed_label=row_label,
                    row_order=row_order,
                    column_meaning=cspec.meaning,
                    amount=scaled,
                    unit=cspec.unit,
                    is_total=spec.is_total,
                    basis=basis,
                    basis_inferred=basis_inferred,
                    fiscal_year=fy,
                    as_of_date=as_of,
                    precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                    page=page.number,
                    section=spec.section,
                )
            )

    if not out_rows:
        return None

    out_checks: list[ScheduleCheck] = []
    tol = Decimal(scale_eur)
    # Locate the current-year rollforward columns (opening_stock with year_offset==0, addition, withdrawal, closing_stock)
    rf_open_cno = next(
        (
            str(c.number)
            for c in form.columns
            if c.meaning == "opening_stock" and c.year_offset == 0
        ),
        None,
    )
    rf_add_cno = next((str(c.number) for c in form.columns if c.meaning == "addition"), None)
    rf_sub_cno = next((str(c.number) for c in form.columns if c.meaning == "withdrawal"), None)
    rf_close_cno = next((str(c.number) for c in form.columns if c.meaning == "closing_stock"), None)

    for rule in form.sum_rules:
        if rule.check_kind == "vertical_sum":
            tot_cols = matrix.get(rule.total_key, {})
            for cno, printed_val in tot_cols.items():
                terms = [matrix[k][cno] for k in rule.add_keys if cno in matrix.get(k, {})]
                if not terms:
                    continue
                out_checks.append(
                    _make_check(
                        schedule=form.key,
                        check_kind="vertical_sum",
                        subject=f"{rule.total_key}:col{cno}",
                        printed=printed_val,
                        computed=sum(terms, Decimal(0)),
                        tolerance=tol,
                        fiscal_year=col_year_by_no.get(cno, document_year),
                        page_number=page.number,
                    )
                )
        elif (
            rule.check_kind == "rollforward"
            and rf_open_cno
            and rf_add_cno
            and rf_sub_cno
            and rf_close_cno
        ):
            for rkey, cols in matrix.items():
                if rf_close_cno not in cols or rf_open_cno not in cols:
                    continue
                computed = (
                    cols.get(rf_open_cno, Decimal(0))
                    + cols.get(rf_add_cno, Decimal(0))
                    - cols.get(rf_sub_cno, Decimal(0))
                )
                out_checks.append(
                    _make_check(
                        schedule=form.key,
                        check_kind="rollforward",
                        subject=f"{rkey}:rollforward",
                        printed=cols[rf_close_cno],
                        computed=computed,
                        tolerance=tol,
                        fiscal_year=col_year_by_no.get(rf_close_cno, document_year),
                        page_number=page.number,
                    )
                )

    return ScheduleTable(
        schedule=form.key,
        legal_reference=form.legal_reference,
        title=_extract_title(header_lines),
        pages=(page.number,),
        unit_eur=scale_eur,
        rows=tuple(out_rows),
        checks=tuple(out_checks),
        footnotes=footnotes,
        check_status=_aggregate_check_status(out_checks, has_rows=bool(out_rows)),
    )


# --- 7. `date_cols_table` (`equity_reserves_5yr`, `debt_overview_report`) ---


def _parse_date_cols_table(
    page: Page,
    *,
    start_idx: int,
    document_year: int,
    form: StatutoryScheduleForm,
    implicit_scale_out: set[tuple[str, tuple[int, ...]]] | None = None,
) -> ScheduleTable | None:
    lines = page.lines[start_idx:]

    # Locate the date header line containing `>= 2` `DD.MM.YYYY` dates
    date_line_idx: int | None = None
    date_cols: list[tuple[str, int, Word]] = []
    for i, line in enumerate(lines):
        found: list[tuple[str, int, Word]] = []
        for w in line.words:
            dm = _DATE_RE.fullmatch(w.text)
            if dm:
                dd, mm, yyyy = dm.group(1), dm.group(2), int(dm.group(3))
                found.append((f"{yyyy}-{mm}-{dd}", yyyy, w))
        if len(found) >= 2:
            date_line_idx = i
            date_cols = sorted(found, key=lambda item: item[2].centre)
            break
    if date_line_idx is None:
        return None

    header_window = lines[max(0, date_line_idx - 2) : date_line_idx + 2]
    explicit_scale = _detect_explicit_scale_eur(header_window, form, page_number=page.number)
    scale_eur = explicit_scale if explicit_scale is not None else 1
    if explicit_scale is None and implicit_scale_out is not None:
        implicit_scale_out.add((form.key, (page.number,)))

    anchors: list[_ColAnchor] = []
    # col_meta[key] = (meaning, unit, as_of_date, fiscal_year)
    col_meta: dict[str, tuple[str, str, str | None, int | None]] = {}
    for as_of, yr, w in date_cols:
        ckey = f"date:{as_of}"
        anchors.append(_ColAnchor(ckey, w.x0 - 20.0, w.x1 + 20.0, w.centre))
        col_meta[ckey] = ("stock_at_date", "EUR", as_of, yr)

    # Detect trailing change (`+/-` / `Veränderung in EUR`) and percent (`in %`) columns
    right_of_dates_x = date_cols[-1][2].x1 + 4.0
    extra_change_words: list[tuple[str, Word]] = []
    for hline in header_window:
        for w in hline.words:
            if w.x0 < right_of_dates_x:
                continue
            low = w.text.lower()
            if "%" in low:
                extra_change_words.append(("change_pct", w))
            elif low in {"eur", "€"} or any(tok in low for tok in form.change_column_tokens):
                extra_change_words.append(("change", w))

    # Deduplicate extra columns by x-position
    extra_sorted = sorted(extra_change_words, key=lambda pair: pair[1].centre)
    seen_extra: list[tuple[str, Word]] = []
    for kind, w in extra_sorted:
        if any(abs(w.centre - sw.centre) < 18.0 for _, sw in seen_extra):
            # Prefer `change_pct` over generic token at same x
            for idx_e, (ek, ew) in enumerate(seen_extra):
                if abs(w.centre - ew.centre) < 18.0 and kind == "change_pct" and ek != "change_pct":
                    seen_extra[idx_e] = (kind, w)
            continue
        seen_extra.append((kind, w))

    latest_date, latest_yr, _ = date_cols[-1]
    prev_date, _prev_yr, _ = date_cols[-2]
    for kind, w in seen_extra:
        if kind == "change":
            anchors.append(_ColAnchor("change", w.x0 - 20.0, w.x1 + 22.0, w.centre))
            col_meta["change"] = ("change", "EUR", latest_date, latest_yr)
        elif kind == "change_pct":
            anchors.append(_ColAnchor("change_pct", w.x0 - 16.0, w.x1 + 22.0, w.centre))
            col_meta["change_pct"] = ("change_pct", "percent", latest_date, latest_yr)

    anchors.sort(key=lambda a: a.centre)
    first_val_x = anchors[0].x0 - 16.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=55.0,
    )
    max_dist = max(24.0, col_spacing * 0.62)

    # Start reading body after unit sub-header line (`in EUR` / `in %`) if present
    body_start = date_line_idx + 1
    while body_start < len(lines):
        low = _norm_ws(lines[body_start].text).lower()
        if any(tok in low for tok in form.header_skip_tokens) and not any(
            _parse_german_decimal(
                w.text,
                form.empty_cell_markers,
                allow_percent=True,
                allow_currency=True,
                allow_trailing_sign=True,
            )
            is not None
            for w in lines[body_start].words
            if w.x0 >= first_val_x
        ):
            body_start += 1
        else:
            break

    body_lines = lines[body_start:]
    footnotes = _collect_footnotes(body_lines, form)

    # Collect numeric rows alongside standalone label lines so wrapped multi-line
    # labels bracketing a numeric line (e.g. `vorgetragener` / `<values>` / `Jahresfehlbetrag`)
    # attach to their vertically nearest numeric row cleanly.
    num_rows: list[tuple[float, list[tuple[float, str]], dict[str, tuple[Decimal, str]]]] = []
    standalone_labels: list[tuple[float, str]] = []
    last_table_y: float | None = None

    for line in body_lines:
        if _is_footer_line(line, form, drop_single_letter=True):
            continue
        # Stop when prose resumes below the table (large vertical gap after table lines)
        if last_table_y is not None and (last_table_y - line.y0) > 22.0:
            break
        clean_words = _join_adjacent_numeric_words(
            _filter_superscripts(line.words, drop_paren_markers=True), join_split_signs=True
        )
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))

        if (
            num_rows
            and len(left_text) > 55
            and not any(
                _match_row_spec(None, left_text.lower(), form.rows, prefer_label_first=True)
                is not None
                for _ in (0,)
            )
        ):
            break
        pct_keys = frozenset(k for k, meta in col_meta.items() if meta[1] == "percent")
        cells = _parse_row_cells_strict(
            right_words,
            anchors,
            max_dist=max_dist,
            form=form,
            page_number=page.number,
            allow_percent_keys=pct_keys,
        )

        if not cells:
            # Stop once prose resumes after numeric rows have started
            if num_rows and len(left_text) > 55:
                break
            if left_text and not _is_footnote_line(line, form, check_hints=True):
                standalone_labels.append((line.y0, left_text))
                last_table_y = line.y0
            continue

        parts: list[tuple[float, str]] = [(line.y0, left_text)] if left_text else []
        num_rows.append((line.y0, parts, cells))
        last_table_y = line.y0

    if not num_rows:
        return None

    for lbl_y, lbl_txt in standalone_labels:
        # Prefer attaching wrapped label fragments to a numeric row that lacks an inline label
        unlabelled_idxs = [
            i
            for i, (ny, parts, _c) in enumerate(num_rows)
            if abs(ny - lbl_y) <= 14.0
            and not any(
                _match_row_spec(None, txt.lower(), form.rows, prefer_label_first=True) is not None
                for _py, txt in parts
            )
        ]
        if unlabelled_idxs:
            nearest_idx = min(unlabelled_idxs, key=lambda i: abs(num_rows[i][0] - lbl_y))
        else:
            nearest_idx = min(range(len(num_rows)), key=lambda i: abs(num_rows[i][0] - lbl_y))
        if abs(num_rows[nearest_idx][0] - lbl_y) <= 14.0:
            num_rows[nearest_idx][1].append((lbl_y, lbl_txt))

    out_rows: list[ScheduleRow] = []
    matrix: dict[str, dict[str, Decimal]] = {}
    problems: list[str] = []
    for _ny, parts, cells in num_rows:
        ordered_parts = [txt for _py, txt in sorted(parts, key=lambda item: -item[0])]
        row_label = _norm_ws(" ".join(ordered_parts))
        if not row_label:
            problems.append(f"{form.key} on page {page.number}: numeric row without row label")
            continue
        matched = _match_row_spec(None, row_label.lower(), form.rows, prefer_label_first=True)
        if matched is None:
            # Try matching any single token for dual-name rows like `Jahresüberschuss / Jahresfehlbetrag`
            for idx_r, spec in enumerate(form.rows, start=1):
                if spec.label_tokens and any(tok in row_label.lower() for tok in spec.label_tokens):
                    matched = (idx_r, spec)
                    break
        if matched is None:
            problems.append(
                f"{form.key} on page {page.number}: unmatched numeric row {row_label!r}"
            )
            continue
        row_order, spec = matched
        if spec.key in matrix:
            continue
        for ckey, (val_dec, raw_tok) in cells.items():
            meaning, unit, as_of, fy = col_meta[ckey]
            cell_scale = 1 if unit == "percent" else scale_eur
            scaled = _scale_amount(val_dec, cell_scale)
            matrix.setdefault(spec.key, {})[ckey] = scaled
            out_rows.append(
                ScheduleRow(
                    schedule=form.key,
                    row_key=spec.key,
                    printed_label=row_label,
                    row_order=row_order,
                    column_meaning=meaning,
                    amount=scaled,
                    unit=unit,
                    is_total=spec.is_total,
                    basis="actual",
                    basis_inferred=False,
                    fiscal_year=fy,
                    as_of_date=as_of,
                    precision_eur=(
                        _precision_from_token(raw_tok, scale_eur=cell_scale)
                        if unit == "EUR"
                        else None
                    ),
                    page=page.number,
                )
            )

    if not out_rows:
        return None

    out_checks: list[ScheduleCheck] = []
    tol = Decimal("0.02") if scale_eur == 1 else Decimal(scale_eur)
    for rule in form.sum_rules:
        if rule.check_kind == "vertical_sum":
            tot_cols = matrix.get(rule.total_key, {})
            for as_of, yr, _w in date_cols:
                ckey = f"date:{as_of}"
                if ckey not in tot_cols:
                    continue
                terms = [matrix[k][ckey] for k in rule.add_keys if ckey in matrix.get(k, {})]
                if not terms:
                    continue
                out_checks.append(
                    _make_check(
                        schedule=form.key,
                        check_kind="vertical_sum",
                        subject=f"{rule.total_key}:{as_of}",
                        printed=tot_cols[ckey],
                        computed=sum(terms, Decimal(0)),
                        tolerance=tol,
                        fiscal_year=yr,
                        page_number=page.number,
                    )
                )
        elif rule.check_kind == "yoy_change":
            latest_key = f"date:{latest_date}"
            prev_key = f"date:{prev_date}"
            for rkey, cols in matrix.items():
                if "change" in cols and latest_key in cols and prev_key in cols:
                    computed = cols[latest_key] - cols[prev_key]
                    out_checks.append(
                        _make_check(
                            schedule=form.key,
                            check_kind="yoy_change",
                            subject=f"{rkey}:yoy_{latest_yr}",
                            printed=cols["change"],
                            computed=computed,
                            tolerance=tol,
                            fiscal_year=latest_yr,
                            page_number=page.number,
                        )
                    )

    return ScheduleTable(
        schedule=form.key,
        legal_reference=form.legal_reference,
        title=_extract_title(lines[:date_line_idx]),
        pages=(page.number,),
        unit_eur=scale_eur,
        rows=tuple(out_rows),
        checks=tuple(out_checks),
        footnotes=footnotes,
        problems=tuple(problems),
        check_status=_aggregate_check_status(
            out_checks, has_rows=bool(out_rows), problems=problems
        ),
    )


# --- 8. `memo_rollforward` (`third_party_funds_memo`) -----------------------


def _parse_memo_rollforward(
    page: Page,
    *,
    start_idx: int,
    document_year: int,
    form: StatutoryScheduleForm,
) -> ScheduleTable | None:
    lines = page.lines[start_idx:]
    scale_eur = _detect_scale_eur(lines[:4], form, default_scale_eur=1, page_number=page.number)

    out_rows: list[ScheduleRow] = []
    by_key: dict[str, Decimal] = {}
    for line in lines:
        if _is_footer_line(line, form, drop_single_letter=True):
            continue
        clean_words = _join_adjacent_numeric_words(
            _filter_superscripts(line.words, drop_paren_markers=True), join_split_signs=True
        )
        # Find the rightmost numeric token on the line
        num_idx: int | None = None
        parsed_val: Decimal | None = None
        raw_tok = ""
        for idx_w in range(len(clean_words) - 1, -1, -1):
            p = _parse_german_decimal(
                clean_words[idx_w].text,
                form.empty_cell_markers,
                allow_percent=False,
                allow_currency=True,
                allow_trailing_sign=True,
            )
            if p is not None:
                num_idx = idx_w
                parsed_val = p
                raw_tok = clean_words[idx_w].text
                break
        if num_idx is None or parsed_val is None:
            continue
        label_text = _norm_ws(" ".join(w.text for w in clean_words[:num_idx]))
        matched = _match_row_spec(None, label_text.lower(), form.rows, prefer_label_first=True)
        if matched is None:
            continue
        row_order, spec = matched
        if spec.key in by_key:
            continue
        # Outflow rows print with trailing minus (`4.219.619,14-`); store magnitude for `outflow`
        val_use = abs(parsed_val) if spec.column_meaning == "outflow" else parsed_val
        scaled = _scale_amount(val_use, scale_eur)
        by_key[spec.key] = scaled
        as_of: str | None = None
        if spec.column_meaning == "opening_stock":
            as_of = f"{document_year}-01-01"
        elif spec.column_meaning == "closing_stock":
            as_of = f"{document_year}-12-31"
        out_rows.append(
            ScheduleRow(
                schedule=form.key,
                row_key=spec.key,
                printed_label=label_text,
                row_order=row_order,
                column_meaning=spec.column_meaning or "closing_stock",
                amount=scaled,
                unit=spec.unit,
                is_total=spec.is_total,
                basis="actual",
                basis_inferred=False,
                fiscal_year=document_year,
                as_of_date=as_of,
                precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                page=page.number,
            )
        )

    if not out_rows:
        return None

    out_checks: list[ScheduleCheck] = []
    problems: list[str] = []
    tol = Decimal("0.02") if scale_eur == 1 else Decimal(scale_eur)
    for rule in form.sum_rules:
        if rule.check_kind == "rollforward":
            req_keys = (rule.total_key, *rule.add_keys, *rule.subtract_keys)
            if not any(k in by_key for k in req_keys):
                continue
            missing_keys = [k for k in req_keys if k not in by_key]
            if missing_keys:
                problems.append(
                    f"Fehlender Operand ({', '.join(missing_keys)}) für "
                    f"Fortschreibungsprüfung ({document_year}) auf Seite {page.number}."
                )
                continue
            computed = sum((by_key[k] for k in rule.add_keys), Decimal(0)) - sum(
                (by_key[k] for k in rule.subtract_keys), Decimal(0)
            )
            out_checks.append(
                _make_check(
                    schedule=form.key,
                    check_kind="rollforward",
                    subject=f"rollforward:{document_year}",
                    printed=by_key[rule.total_key],
                    computed=computed,
                    tolerance=tol,
                    fiscal_year=document_year,
                    page_number=page.number,
                )
            )

    return ScheduleTable(
        schedule=form.key,
        legal_reference=form.legal_reference,
        title=_extract_title(lines[:3]),
        pages=(page.number,),
        unit_eur=scale_eur,
        rows=tuple(out_rows),
        checks=tuple(out_checks),
        problems=tuple(problems),
        check_status=_aggregate_check_status(
            out_checks, has_rows=bool(out_rows), problems=problems
        ),
    )


# --- 9. `memo_account_table` (`cash_flow_memo`) -----------------------------


@dataclass(frozen=True)
class _MemoColDef:
    anchor: _ColAnchor
    meaning: str
    basis: str
    fiscal_year: int | None


def _extract_memo_columns(
    page: Page,
    *,
    document_kind: str,
    document_year: int,
    form: StatutoryScheduleForm,
) -> tuple[list[_MemoColDef], list[_ColAnchor], float, int] | None:
    """Detect the Finanzplan / Finanzrechnung numeric columns on ``page``."""
    col_num_idx: int | None = None
    col_words: list[Word] = []
    for i, line in enumerate(page.lines):
        # Accept `1 2 3 4 5 6 7 8` or `14 25 3 4 5 6 7 8` (superscript glued to 1,2)
        nums = [w for w in line.words if re.fullmatch(r"\d{1,2}", w.text)]
        if len(nums) >= 5:
            # Check monotonically increasing tail ending in >= 5
            tail = [int(w.text) for w in nums[-4:]]
            if tail == list(range(tail[0], tail[0] + len(tail))) and tail[-1] >= 5:
                col_num_idx = i
                col_words = nums
                break

    if col_num_idx is not None:
        header_lines = page.lines[:col_num_idx]
        num_col_words = [w for w in col_words if w.text.isdigit() and int(w.text) >= 4]
    else:
        # Annual accounts memo pages (`Finanzrechnung Nachrichtlich`) omit column numbers
        # and print repeated `in EUR` column headers instead.
        eur_idx: int | None = None
        eur_words: list[Word] = []
        for i, line in enumerate(page.lines):
            ews = [
                w
                for w in line.words
                if _find_unit_scales_in_text(w.text, form, page_number=page.number)
            ]
            if len(ews) >= 2:
                eur_idx = i
                eur_words = ews
                break
        if eur_idx is None:
            return None
        header_lines = page.lines[: eur_idx + 1]
        num_col_words = [
            Word(text=str(idx_c), x0=w.x0, x1=w.x1, y0=w.y0, y1=w.y1)
            for idx_c, w in enumerate(eur_words, start=4)
        ]

    scale_eur = _detect_scale_eur(header_lines, form, default_scale_eur=1, page_number=page.number)
    if not num_col_words:
        return None
    first_val_x = num_col_words[0].x0 - 28.0
    col_spacing = min(
        (
            num_col_words[i + 1].centre - num_col_words[i].centre
            for i in range(len(num_col_words) - 1)
        ),
        default=58.0,
    )
    half = max(20.0, col_spacing * 0.48)

    # Assign each header word to its nearest numeric column anchor so adjacent
    # columns (or page-title lines above the header) cannot bleed across boundaries.
    col_line_words: list[list[list[str]]] = [[[] for _ in header_lines] for _ in num_col_words]
    header_keywords = (
        *form.skip_column_tokens,
        *form.prior_year_tokens,
        *form.supplement_previous_tokens,
        *form.supplement_change_tokens,
        *form.supplement_new_tokens,
        *form.actual_tokens,
        *form.plan_tokens,
    )
    for h_idx, hline in enumerate(header_lines):
        # Skip single-column page title lines (e.g. "Finanzplan 2022") when the
        # header has multiple numeric columns: a column-header row carries at least
        # two words over the numeric columns (or a known header keyword).
        col_hits: list[tuple[int, str]] = []
        for w in hline.words:
            best_i: int | None = None
            best_d = half
            for c_idx, cw in enumerate(num_col_words):
                d = abs(w.centre - cw.centre)
                if d <= best_d:
                    best_d = d
                    best_i = c_idx
            if best_i is not None:
                col_hits.append((best_i, w.text.lower()))
        if len(num_col_words) >= 3 and len({ci for ci, _ in col_hits}) < 2:
            hit_tokens = {tok for _, tok in col_hits}
            if not any(tok.startswith(k) for tok in hit_tokens for k in header_keywords):
                continue
        for c_idx, tok in col_hits:
            col_line_words[c_idx][h_idx].append(tok)

    # Gather header text vertically above each numeric column anchor
    col_defs: list[_MemoColDef] = []
    ignored_anchors: list[_ColAnchor] = []
    for c_idx, cw in enumerate(num_col_words):
        per_line = col_line_words[c_idx]
        words_above = [tok for line_toks in per_line for tok in line_toks]
        head_txt = " ".join(words_above)
        # Prefer the year closest to the column-number row (bottom-most header line)
        col_yr: int | None = None
        for line_toks in reversed(per_line):
            yr_m = _YEAR_RE.search(" ".join(line_toks))
            if yr_m is not None:
                col_yr = int(yr_m.group(1))
                break

        # Skip comparison / carryover columns declared on the state form
        if any(tok in head_txt for tok in form.skip_column_tokens):
            ignored_anchors.append(_ColAnchor(cw.text, cw.x0 - 20.0, cw.x1 + 20.0, cw.centre))
            continue

        if document_kind == "annual_accounts":
            if any(tok in head_txt for tok in form.prior_year_tokens):
                basis = "actual"
                meaning = "actual"
                fy: int | None = document_year - 1
            elif any(tok in head_txt for tok in form.plan_tokens):
                basis = "plan"
                meaning = "plan"
                fy = document_year
            else:
                basis = "actual"
                meaning = "actual"
                fy = document_year
        elif document_kind == "supplementary_budget":
            if any(tok in head_txt for tok in form.supplement_previous_tokens):
                basis = "supplement_previous"
                meaning = "plan"
                fy = col_yr or document_year
            elif any(tok in head_txt for tok in form.supplement_change_tokens):
                basis = "supplement_change"
                meaning = "change"
                fy = col_yr or document_year
            elif any(tok in head_txt for tok in form.supplement_new_tokens):
                basis = "supplement_new"
                meaning = "plan"
                fy = col_yr or document_year
            elif any(tok in head_txt for tok in form.actual_tokens):
                basis = "actual"
                meaning = "actual"
                fy = col_yr or (
                    document_year + form.unlabelled_actual_year_offset
                    if form.unlabelled_actual_year_offset is not None
                    else None
                )
            else:
                basis = "plan"
                meaning = "plan"
                fy = col_yr or document_year
        else:
            if any(tok in head_txt for tok in form.actual_tokens):
                basis = "actual"
                meaning = "actual"
                fy = col_yr or (
                    document_year + form.unlabelled_actual_year_offset
                    if form.unlabelled_actual_year_offset is not None
                    else None
                )
            else:
                basis = "plan"
                meaning = "plan"
                fy = col_yr or document_year

        col_defs.append(
            _MemoColDef(
                anchor=_ColAnchor(cw.text, cw.x0 - 20.0, cw.x1 + 20.0, cw.centre),
                meaning=meaning,
                basis=basis,
                fiscal_year=fy,
            )
        )

    if not col_defs:
        return None
    return col_defs, ignored_anchors, first_val_x, scale_eur


def _parse_cash_flow_memo_pages(
    pages: Sequence[Page],
    *,
    start_page_idx: int,
    start_line_idx: int,
    document_kind: str,
    document_year: int,
    form: StatutoryScheduleForm,
) -> tuple[ScheduleTable | None, set[int]]:
    """Parse ``cash_flow_memo`` starting on ``pages[start_page_idx]`` and continuing if needed."""
    consumed_pages: set[int] = set()
    out_rows: list[ScheduleRow] = []
    # matrix[row_key][(basis, fy)] = Decimal
    matrix: dict[str, dict[tuple[str, int | None], Decimal]] = {}
    used_pages: list[int] = []
    table_scale: int = 1
    seen_row_keys: set[str] = set()

    # Derive account-code regex, wrapped code prefixes, and continuation tokens from form.rows
    declared_codes = [r.code for r in form.rows if r.code]
    wrapped_prefixes: dict[str, set[str]] = {}
    for code in declared_codes:
        if ".." in code:
            prefix, suffix = code.split("..", 1)
            if suffix:
                wrapped_prefixes.setdefault(f"{prefix}..", set()).add(suffix)
    all_code_patterns = sorted(
        {*declared_codes, *wrapped_prefixes.keys()},
        key=len,
        reverse=True,
    )
    code_re = (
        re.compile(r"^(" + "|".join(re.escape(c) for c in all_code_patterns) + r")(?:\s|$)")
        if all_code_patterns
        else None
    )
    continuation_match_tokens = tuple(
        dict.fromkeys(
            [
                *(c.lower() for c in wrapped_prefixes),
                *(c.lower() for c in declared_codes),
                *(tok.lower() for r in form.rows for tok in r.label_tokens),
            ]
        )
    )
    outflow_keys = {r.key for r in form.rows if r.column_meaning == "outflow"}

    for p_offset in range(0, 3):
        p_idx = start_page_idx + p_offset
        if p_idx >= len(pages):
            break
        page = pages[p_idx]
        col_info = _extract_memo_columns(
            page,
            document_kind=document_kind,
            document_year=document_year,
            form=form,
        )
        if col_info is None:
            if p_offset == 0:
                return None, set()
            break
        col_defs, ignored_anchors, first_val_x, scale_eur = col_info
        if p_offset == 0:
            table_scale = scale_eur
        anchors = [cd.anchor for cd in col_defs]
        col_by_key = {cd.anchor.key: cd for cd in col_defs}
        col_spacing = min(
            (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
            default=58.0,
        )
        max_dist = max(24.0, col_spacing * 0.60)

        lines = page.lines[start_line_idx:] if p_offset == 0 else page.lines
        # On continuation pages, skip header lines down to the column-number line
        if p_offset > 0:
            page_low = " ".join(_norm_ws(ln.text).lower() for ln in page.lines)
            if form.continuation_stop_tokens and any(
                tok in page_low for tok in form.continuation_stop_tokens
            ):
                break
            if continuation_match_tokens and not any(
                tok in page_low for tok in continuation_match_tokens
            ):
                break

        page_had_rows = False
        i = 0
        while i < len(lines):
            line = lines[i]
            if _is_footer_line(line, form, drop_single_letter=True):
                i += 1
                continue
            clean_words = _join_adjacent_numeric_words(
                _filter_superscripts(line.words, drop_paren_markers=True), join_split_signs=True
            )
            left_words = [w for w in clean_words if w.x0 < first_val_x]
            right_words = [w for w in clean_words if w.x0 >= first_val_x]
            left_text = _norm_ws(" ".join(w.text for w in left_words))

            # Handle wrapped prefix + suffix digit on the very next line (derived from form codes)
            code_m = code_re.match(left_text) if code_re is not None else None
            row_code = code_m.group(1) if code_m else None
            if row_code in wrapped_prefixes and i + 1 < len(lines):
                nxt_left = _norm_ws(
                    " ".join(w.text for w in lines[i + 1].words if w.x0 < first_val_x)
                )
                for suf in wrapped_prefixes[row_code]:
                    if nxt_left.startswith(suf):
                        row_code = f"{row_code}{suf}"
                        break

            matched = _match_row_spec(
                row_code, left_text.lower(), form.rows, prefer_label_first=False
            )
            if matched is not None and right_words:
                cells = _parse_row_cells_strict(
                    right_words,
                    anchors,
                    max_dist=max_dist,
                    form=form,
                    page_number=page.number,
                    ignored_anchors=ignored_anchors,
                )
            else:
                cells = {}

            if cells and matched is not None:
                row_order, spec = matched
                if spec.key not in seen_row_keys:
                    seen_row_keys.add(spec.key)
                    page_had_rows = True
                    for ckey, (val_dec, raw_tok) in cells.items():
                        cdef = col_by_key[ckey]
                        # Redemption rows in JA print trailing `-` (`1.107.795,07-`); store positive magnitude for outflow
                        val_use = (
                            abs(val_dec)
                            if spec.column_meaning == "outflow"
                            and cdef.basis != "supplement_change"
                            else val_dec
                        )
                        scaled = _scale_amount(val_use, scale_eur)
                        col_meaning = (
                            "change"
                            if cdef.basis == "supplement_change"
                            else (spec.column_meaning or cdef.meaning)
                        )
                        matrix.setdefault(spec.key, {})[(cdef.basis, cdef.fiscal_year)] = scaled
                        out_rows.append(
                            ScheduleRow(
                                schedule=form.key,
                                row_key=spec.key,
                                printed_label=left_text,
                                row_order=row_order,
                                column_meaning=col_meaning,
                                amount=scaled,
                                unit=spec.unit,
                                is_total=spec.is_total,
                                basis=cdef.basis,
                                basis_inferred=False,
                                fiscal_year=cdef.fiscal_year,
                                precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                                page=page.number,
                            )
                        )
            i += 1

        if page_had_rows:
            used_pages.append(page.number)
            consumed_pages.add(page.number)
            # Stop once every declared outflow split row has been captured
            if outflow_keys and outflow_keys <= seen_row_keys:
                break
        elif p_offset > 0:
            break

    if not out_rows:
        # Heading and column headers matched cleanly on page 0 without any data rows
        # (e.g. annual accounts printing the statutory memo header blank with footnotes only).
        start_pg = pages[start_page_idx]
        consumed_pages.add(start_pg.number)
        printed_title = next(
            (
                _norm_ws(ln.text)
                for ln in start_pg.lines
                if _norm_ws(ln.text) and not _is_footer_line(ln, form, drop_single_letter=True)
            ),
            form.legal_reference,
        )
        return (
            ScheduleTable(
                schedule=form.key,
                legal_reference=form.legal_reference,
                title=printed_title,
                pages=(start_pg.number,),
                unit_eur=table_scale,
                is_empty_notice=False,
                empty_notice_text=None,
                notes=(f"Nachrichtlicher Teil ohne gedruckte Zeilen auf Seite {start_pg.number}.",),
                check_status="unchecked",
            ),
            consumed_pages,
        )

    out_checks: list[ScheduleCheck] = []
    tol = Decimal("0.02") if table_scale == 1 else Decimal(table_scale)
    for rule in form.sum_rules:
        if rule.check_kind == "vertical_sum":
            tot_cols = matrix.get(rule.total_key, {})
            for (basis, fy), printed_val in tot_cols.items():
                terms = [
                    matrix[k][(basis, fy)]
                    for k in rule.add_keys
                    if (basis, fy) in matrix.get(k, {})
                ]
                if not terms:
                    continue
                out_checks.append(
                    _make_check(
                        schedule=form.key,
                        check_kind="vertical_sum",
                        subject=f"{rule.total_key}:{basis}:{fy}",
                        printed=printed_val,
                        computed=sum(terms, Decimal(0)),
                        tolerance=tol,
                        fiscal_year=fy,
                        page_number=used_pages[0],
                    )
                )

    start_pg = pages[start_page_idx]
    printed_title = next(
        (
            _norm_ws(ln.text)
            for ln in start_pg.lines
            if _norm_ws(ln.text) and not _is_footer_line(ln, form, drop_single_letter=True)
        ),
        form.legal_reference,
    )
    return (
        ScheduleTable(
            schedule=form.key,
            legal_reference=form.legal_reference,
            title=printed_title,
            pages=tuple(used_pages),
            unit_eur=table_scale,
            rows=tuple(out_rows),
            checks=tuple(out_checks),
            check_status=_aggregate_check_status(out_checks, has_rows=bool(out_rows)),
        ),
        consumed_pages,
    )


# --- Public entry points ----------------------------------------------------


def _check_required_rows(table: ScheduleTable, form: StatutoryScheduleForm) -> ScheduleTable:
    """Mark any non-empty table missing a required row or declared sum-rule total as ``incomplete``."""
    if table.is_empty_notice:
        return table
    present_keys = {r.row_key for r in table.rows}
    expected_keys = {spec.key for spec in form.rows if spec.required} | {
        rule.total_key for rule in form.sum_rules if rule.total_key != "*"
    }
    missing = sorted(expected_keys - present_keys)
    if not missing:
        return table
    pages_str = ", ".join(str(p) for p in table.pages) if table.pages else "?"
    prob = f"{form.key} on page {pages_str}: missing required or total row(s): {', '.join(missing)}"
    problems = (*table.problems, prob)
    return replace(
        table,
        problems=problems,
        check_status=_aggregate_check_status(
            table.checks,
            has_rows=bool(table.rows),
            is_empty_notice=table.is_empty_notice,
            problems=problems,
        ),
    )


def _is_empty_body_page(page: Page, forms: Sequence[StatutoryScheduleForm]) -> bool:
    if page.outlined:
        return False
    if not page.lines:
        return True
    sample_form = forms[0]
    return all(_is_footer_line(ln, sample_form, drop_single_letter=True) for ln in page.lines)


def read_schedules_pages(
    pages: Iterable[Page],
    *,
    document_kind: str,
    document_year: int,
    profile: StateProfile,
    tolerant: bool = False,
) -> ScheduleReading:
    """Read every statutory schedule declared on ``profile`` for ``document_kind``."""
    page_list = list(pages)
    applicable = profile.schedule_forms_for_document_kind(document_kind)
    if not applicable:
        return ScheduleReading(pages=len(page_list))

    tables_by_key: dict[str, ScheduleTable] = {}
    table_order: list[str] = []
    candidate_unreadable: list[ScheduleUnreadable] = []
    consumed_by_schedule: dict[str, set[int]] = {}
    implicit_scale_tables: set[tuple[str, tuple[int, ...]]] = set()

    for p_idx, page in enumerate(page_list):
        if page.outlined:
            continue
        for form in applicable:
            existing = tables_by_key.get(form.key)
            # Allow a later real numeric table to supersede an earlier empty notice
            if existing is not None and not existing.is_empty_notice:
                continue
            if page.number in consumed_by_schedule.get(form.key, set()):
                continue
            start_idx = _match_form_on_page(page, form)
            if start_idx is None:
                continue

            table: ScheduleTable | None = None
            try:
                if form.layout == "nr17_dual":
                    rows, checks, scale_eur, footnotes = parse_nr17_schedule_page(
                        page,
                        start_idx=start_idx,
                        document_kind=document_kind,
                        document_year=document_year,
                        form=form,
                    )
                    if rows or checks:
                        table = ScheduleTable(
                            schedule=form.key,
                            legal_reference=form.legal_reference,
                            title=_extract_title(page.lines[start_idx : start_idx + 3]),
                            pages=(page.number,),
                            unit_eur=scale_eur,
                            rows=tuple(rows),
                            checks=tuple(checks),
                            footnotes=footnotes,
                            check_status=_aggregate_check_status(checks, has_rows=bool(rows)),
                        )
                elif form.layout == "year_rows_numbered_cols":
                    table = _parse_year_rows_numbered_cols(
                        page,
                        start_idx=start_idx,
                        document_kind=document_kind,
                        document_year=document_year,
                        form=form,
                    )
                elif form.layout == "liabilities_maturity":
                    table = _parse_liabilities_maturity(
                        page, start_idx=start_idx, document_year=document_year, form=form
                    )
                elif form.layout == "dynamic_rows_year_cols":
                    table = _parse_dynamic_rows_year_cols(
                        page,
                        start_idx=start_idx,
                        document_kind=document_kind,
                        document_year=document_year,
                        form=form,
                    )
                elif form.layout == "ve_matrix":
                    table = _parse_ve_matrix(
                        page,
                        start_idx=start_idx,
                        document_kind=document_kind,
                        document_year=document_year,
                        form=form,
                    )
                elif form.layout == "numbered_section_rows_cols":
                    table = _parse_numbered_section_rows_cols(
                        page,
                        start_idx=start_idx,
                        document_kind=document_kind,
                        document_year=document_year,
                        form=form,
                    )
                elif form.layout == "date_cols_table":
                    table = _parse_date_cols_table(
                        page,
                        start_idx=start_idx,
                        document_year=document_year,
                        form=form,
                        implicit_scale_out=implicit_scale_tables,
                    )
                elif form.layout == "memo_rollforward":
                    table = _parse_memo_rollforward(
                        page, start_idx=start_idx, document_year=document_year, form=form
                    )
                elif form.layout == "memo_account_table":
                    table, used_pages = _parse_cash_flow_memo_pages(
                        page_list,
                        start_page_idx=p_idx,
                        start_line_idx=start_idx,
                        document_kind=document_kind,
                        document_year=document_year,
                        form=form,
                    )
                    consumed_by_schedule.setdefault(form.key, set()).update(used_pages)
            except ScheduleRefusalError as exc:
                if not tolerant:
                    raise
                candidate_unreadable.append(
                    ScheduleUnreadable(
                        schedule=form.key,
                        page=page.number,
                        reason=_format_refusal_reason_de(form.legal_reference, page.number, exc),
                    )
                )
                continue

            if table is not None:
                table = _with_clean_labels(_check_required_rows(table, form), form)
                if existing is None or (existing.is_empty_notice and not table.is_empty_notice):
                    if form.key not in tables_by_key:
                        table_order.append(form.key)
                    tables_by_key[form.key] = table
            else:
                # Heading matched without table text: hold as candidate unreadable until end of doc
                if form.layout == "memo_account_table":
                    continue
                reason = (
                    f"{form.legal_reference}: Überschrift auf Seite {page.number} "
                    "ohne lesbaren Tabellentext."
                )
                if page.unknown >= _UNREADABLE_UNKNOWN_THRESHOLD:
                    reason = (
                        f"{form.legal_reference} auf Seite {page.number} nicht lesbar: "
                        f"codierte Schrift ({page.unknown} nicht decodierbare Zeichen)."
                    )
                candidate_unreadable.append(
                    ScheduleUnreadable(schedule=form.key, page=page.number, reason=reason)
                )

    tables = _reconcile_implicit_document_scales(
        [tables_by_key[k] for k in table_order],
        implicit_scale_tables=implicit_scale_tables,
        profile=profile,
    )
    # Brief requirement 7: a table standing on a glyph-repaired or decoded page is accepted
    # only when recomputed arithmetic sums prove its figures; otherwise it is listed unreadable.
    page_by_num = {pg.number: pg for pg in page_list}
    verified_tables: list[ScheduleTable] = []
    for tbl in tables:
        repaired_or_decoded = any(
            (pg := page_by_num.get(pno)) is not None and (pg.repaired > 0 or pg.decoded)
            for pno in tbl.pages
        )
        if repaired_or_decoded and (
            not tbl.checks or tbl.check_status not in {"exact", "rounding"}
        ):
            p_start = tbl.pages[0] if tbl.pages else None
            p_end = tbl.pages[-1] if len(tbl.pages) > 1 and tbl.pages[-1] != tbl.pages[0] else None
            span_de = f"Seiten {p_start}–{p_end}" if p_end is not None else f"Seite {p_start}"
            candidate_unreadable.append(
                ScheduleUnreadable(
                    schedule=tbl.schedule,
                    page=p_start,
                    page_end=p_end,
                    reason=(
                        f"{tbl.legal_reference} auf {span_de} nicht lesbar: "
                        "reparierte/decodierte Schrift ohne bestätigte Summenprüfung."
                    ),
                )
            )
            continue
        verified_tables.append(tbl)
    tables = verified_tables
    found_keys = {t.schedule for t in tables}
    unreadable: list[ScheduleUnreadable] = []
    seen_unreadable_keys: set[str] = set()
    for item in candidate_unreadable:
        if item.schedule in found_keys or item.schedule in seen_unreadable_keys:
            continue
        unreadable.append(item)
        seen_unreadable_keys.add(item.schedule)

    # Detect unreadable pages for mandatory schedules that were never found at all
    # (only on full budget plans and annual accounts; supplementary budgets only reprint changed schedules).
    if document_kind in {"budget_plan", "annual_accounts"}:
        missing_forms = [
            f
            for f in applicable
            if f.key not in found_keys
            and f.key not in seen_unreadable_keys
            and f.layout != "memo_account_table"
        ]
        if missing_forms:
            coded_pages = [
                p.number
                for p in page_list
                if p.unknown >= _UNREADABLE_UNKNOWN_THRESHOLD and p.repaired == 0
            ]
            if coded_pages:
                page_texts_low = {
                    p.number: _page_lower_text(p)
                    for p in page_list
                    if p.unknown < _UNREADABLE_UNKNOWN_THRESHOLD
                }
                for mf in missing_forms:
                    block = _select_coded_block_for_form(coded_pages, page_texts_low, mf)
                    first_coded = block[0]
                    span = (
                        f"im Seitenbereich {block[0]}–{block[-1]} "
                        f"({len(block)} Seiten; genaue Seite aus der Textschicht nicht bestimmbar)"
                        if len(block) > 1
                        else f"auf Seite {first_coded}"
                    )
                    unreadable.append(
                        ScheduleUnreadable(
                            schedule=mf.key,
                            page=first_coded,
                            page_end=block[-1] if len(block) > 1 else None,
                            reason=(
                                f"{mf.legal_reference} nicht lesbar: codierte Schrift ohne "
                                f"lesbaren Text {span}."
                            ),
                        )
                    )
            else:
                sched_pages = sorted(p for t in tables for p in t.pages)
                if sched_pages:
                    band_lo = max(1, sched_pages[0] - 5)
                    band_hi = sched_pages[-1] + 5
                    raster_pages = [
                        p.number
                        for p in page_list
                        if band_lo <= p.number <= band_hi and _is_empty_body_page(p, applicable)
                    ]
                    if raster_pages:
                        for mf in missing_forms:
                            r_span = (
                                f"im Seitenbereich {raster_pages[0]}–{raster_pages[-1]} "
                                "(genaue Seite aus der Textschicht nicht bestimmbar)"
                                if len(raster_pages) > 1
                                else f"auf Seite {raster_pages[0]}"
                            )
                            unreadable.append(
                                ScheduleUnreadable(
                                    schedule=mf.key,
                                    page=raster_pages[0],
                                    page_end=raster_pages[-1] if len(raster_pages) > 1 else None,
                                    reason=(
                                        f"{mf.legal_reference} nicht lesbar: leere Textschicht "
                                        f"(Rasterscan) {r_span}."
                                    ),
                                )
                            )

    return ScheduleReading(
        tables=tuple(tables),
        unreadable=tuple(unreadable),
        pages=len(page_list),
    )


def _reconcile_implicit_document_scales(
    tables: Sequence[ScheduleTable],
    *,
    implicit_scale_tables: set[tuple[str, tuple[int, ...]]],
    profile: StateProfile,
) -> list[ScheduleTable]:
    """Infer T€ (1,000 EUR) scale for unlabelled whole-number tables proven against explicit tables.

    When a schedule table (such as a report debt overview) prints no explicit unit header
    and only whole numbers, cross-check its stock rows against any explicit-unit schedule
    in the same document sharing ``semantic_role`` and ``as_of_date``. If every shared
    non-zero stock matches ``1000x`` within 1 T€ rounding, rescale the unlabelled table
    to ``unit_eur = 1000``.
    """
    if not implicit_scale_tables:
        return list(tables)

    role_by_key: dict[tuple[str, str], str] = {
        (skey, spec.key): spec.semantic_role
        for skey, form in profile.schedule_forms.items()
        for spec in form.rows
        if spec.semantic_role
    }

    # Build reference stocks from tables whose unit was explicitly printed
    ref_stocks: dict[tuple[str, str], Decimal] = {}
    for tbl in tables:
        if (tbl.schedule, tbl.pages) in implicit_scale_tables:
            continue
        for r in tbl.rows:
            if (
                r.unit != "EUR"
                or r.as_of_date is None
                or r.column_meaning not in {"closing_stock", "opening_stock", "stock_at_date"}
            ):
                continue
            role = role_by_key.get((tbl.schedule, r.row_key))
            if role is not None and r.amount != 0:
                ref_stocks[(role, r.as_of_date)] = r.amount

    if not ref_stocks:
        return list(tables)

    out: list[ScheduleTable] = []
    for tbl in tables:
        if (tbl.schedule, tbl.pages) not in implicit_scale_tables or tbl.unit_eur != 1:
            out.append(tbl)
            continue
        eur_rows = [r for r in tbl.rows if r.unit == "EUR"]
        if not eur_rows or any(r.amount != r.amount.to_integral_value() for r in eur_rows):
            out.append(tbl)
            continue
        matched_pairs: list[tuple[Decimal, Decimal]] = []
        for r in eur_rows:
            if r.as_of_date is None or r.column_meaning not in {
                "closing_stock",
                "opening_stock",
                "stock_at_date",
            }:
                continue
            role = role_by_key.get((tbl.schedule, r.row_key))
            if role is None or r.amount == 0:
                continue
            ref_val = ref_stocks.get((role, r.as_of_date))
            if ref_val is not None and ref_val != 0:
                matched_pairs.append((r.amount, ref_val))
        if not matched_pairs:
            out.append(tbl)
            continue
        form_for_tbl = profile.schedule_forms.get(tbl.schedule)
        candidates = form_for_tbl.implicit_unit_candidates_eur if form_for_tbl is not None else ()
        matched_scale: int | None = None
        for cand_scale in candidates:
            scale_dec = Decimal(cand_scale)
            if all(
                abs(obs * scale_dec - ref) <= scale_dec
                and abs(obs - ref) > (scale_dec / Decimal(10)) * abs(obs)
                for obs, ref in matched_pairs
            ):
                matched_scale = cand_scale
                break
        if matched_scale is not None:
            scale_dec = Decimal(matched_scale)
            rescaled_rows = tuple(
                replace(
                    r,
                    amount=_scale_amount(r.amount, matched_scale),
                    precision_eur=matched_scale,
                )
                if r.unit == "EUR"
                else r
                for r in tbl.rows
            )
            rescaled_checks: list[ScheduleCheck] = []
            for chk in tbl.checks:
                p_val = _scale_amount(chk.printed_value, matched_scale)
                c_val = _scale_amount(chk.computed_value, matched_scale)
                diff = abs(p_val - c_val)
                st = "exact" if diff == 0 else ("rounding" if diff <= scale_dec else "failed")
                rescaled_checks.append(
                    replace(
                        chk,
                        printed_value=p_val,
                        computed_value=c_val,
                        tolerance=scale_dec,
                        status=st,
                    )
                )
            out.append(
                replace(
                    tbl,
                    unit_eur=matched_scale,
                    rows=rescaled_rows,
                    checks=tuple(rescaled_checks),
                    check_status=_aggregate_check_status(
                        rescaled_checks, has_rows=bool(rescaled_rows)
                    ),
                )
            )
        else:
            out.append(tbl)
    return out


def _format_refusal_reason_de(legal_reference: str, page_number: int, exc: ValueError) -> str:
    """Render an internal parser refusal as a plain German user-facing reason."""
    detail = (
        exc.detail_de
        if isinstance(exc, ScheduleRefusalError)
        else "Tabellenstruktur konnte nicht eindeutig geprüft werden."
    )
    return f"{legal_reference} auf Seite {page_number} nicht lesbar: {detail}"


def _page_lower_text(page: Page) -> str:
    return " ".join(_norm_ws(ln.text).lower() for ln in page.lines)


def _select_coded_block_for_form(
    coded_pages: Sequence[int],
    readable_page_texts: dict[int, str],
    form: StatutoryScheduleForm,
) -> list[int]:
    """Pinpoint the coded-font page block where ``form`` sits using readable section landmarks."""
    before_pages = [
        pnum
        for pnum, txt in readable_page_texts.items()
        if form.unreadable_before_tokens
        and any(tok in txt for tok in form.unreadable_before_tokens)
    ]
    before_set = set(before_pages)
    after_pages = [
        pnum
        for pnum, txt in readable_page_texts.items()
        if pnum not in before_set
        and form.unreadable_after_tokens
        and any(tok in txt for tok in form.unreadable_after_tokens)
    ]
    lo = max(after_pages) if after_pages else None
    hi = min((p for p in before_pages if lo is None or p > lo), default=None)
    if lo is not None and hi is not None:
        between = [p for p in coded_pages if lo < p < hi]
        if between:
            return between
    if lo is not None:
        after = [p for p in coded_pages if p > lo]
        if after:
            return after
    if hi is not None:
        before = [p for p in coded_pages if p < hi]
        if before:
            return before
    if readable_page_texts:
        first_readable = min(readable_page_texts)
        after_cover = [p for p in coded_pages if p > first_readable]
        if after_cover:
            return after_cover
    return list(coded_pages)


class SchedulePageCollector:
    """Streaming page filter retaining only pages needed for statutory schedule reading.

    Used by :func:`budget_pdf.plans.read_tables` so a large budget plan never
    buffers unrelated statement pages in memory just to parse schedules at
    the end of the stream.
    """

    def __init__(self, profile: StateProfile, *, neighbor_radius: int = 2) -> None:
        self._forms = tuple(profile.schedule_forms.values())
        self._neighbor_radius = neighbor_radius
        self._heading_tokens = tuple(
            dict.fromkeys(
                tok for form in self._forms for group in form.heading_all_tokens for tok in group
            )
        )
        self._landmark_tokens = tuple(
            dict.fromkeys(
                tok
                for form in self._forms
                for tok in (*form.unreadable_after_tokens, *form.unreadable_before_tokens)
            )
        )
        self._recent: deque[Page] = deque(maxlen=neighbor_radius)
        self._trailing_keep: int = 0
        self._retained: list[Page] = []
        self._retained_numbers: set[int] = set()

    def _keep(self, page: Page) -> None:
        if page.number not in self._retained_numbers:
            self._retained.append(page)
            self._retained_numbers.add(page.number)

    def observe(self, page: Page) -> None:
        """Inspect one streamed page and retain it only if schedules could need it."""
        if not self._forms:
            return
        low = _page_lower_text(page)
        is_heading_hit = any(tok in low for tok in self._heading_tokens)
        is_landmark = any(tok in low for tok in self._landmark_tokens)
        is_coded = page.unknown >= _UNREADABLE_UNKNOWN_THRESHOLD and page.repaired == 0
        is_empty_body = _is_empty_body_page(page, self._forms)

        if is_heading_hit:
            for prev in self._recent:
                self._keep(prev)
            self._keep(page)
            self._trailing_keep = self._neighbor_radius
        elif is_landmark or is_coded or is_empty_body:
            self._keep(page)
        elif self._trailing_keep > 0:
            self._keep(page)
            self._trailing_keep -= 1

        self._recent.append(page)

    @property
    def pages(self) -> list[Page]:
        """Retained candidate pages in original page-number order."""
        return sorted(self._retained, key=lambda p: p.number)


def read_schedules(
    path: Path,
    *,
    document_kind: str,
    document_year: int,
    state: str,
    tolerant: bool = False,
) -> ScheduleReading:
    """Read all statutory schedules from a PDF file using ``state``'s profile."""
    profile = get_state_profile(state)
    applicable = profile.schedule_forms_for_document_kind(document_kind)
    if not applicable:
        return ScheduleReading()

    tokens = tuple(
        dict.fromkeys(
            [
                *(tok for form in applicable for group in form.heading_all_tokens for tok in group),
                *(
                    tok
                    for form in applicable
                    for tok in (*form.unreadable_after_tokens, *form.unreadable_before_tokens)
                ),
            ]
        )
    )
    total_pages, candidate_pages, pre_unreadable = scan_pages_matching_tokens(
        path, tokens, neighbor_radius=2
    )
    merged_pages = sorted(set(candidate_pages) | {p for p, _ in pre_unreadable})
    if not merged_pages:
        return ScheduleReading(tables=(), unreadable=(), pages=total_pages)

    reading = read_schedules_pages(
        read_pages(path, merged_pages),
        document_kind=document_kind,
        document_year=document_year,
        profile=profile,
        tolerant=tolerant,
    )
    return ScheduleReading(
        tables=reading.tables,
        unreadable=reading.unreadable,
        pages=total_pages,
    )
