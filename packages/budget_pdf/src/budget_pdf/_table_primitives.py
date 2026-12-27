"""Shared table-parsing, unit-scale, footnote-marker, and cell-validation primitives.

Imported by both :mod:`budget_pdf.holdings` and :mod:`budget_pdf.schedules` so
monetary unit parsing, strict cell validation, and footnote marker resolution
live in one place with zero duplication.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from statistics import median
from typing import Protocol

from budget_pdf.text import Line, Word
from malenter.schedule_reading import ScheduleRefusalError

__all__ = [
    "_EXACT_YEAR_RE",
    "_FOOTNOTE_DEF_INLINE_RE",
    "_FOOTNOTE_DEF_STANDALONE_RE",
    "_FOOTNOTE_LINE_RE",
    "_GARBLED_ONLY_RE",
    "_MINUS_WORDS",
    "_NUMERIC_TOKEN_RE",
    "_PAGE_NUMBER_ONLY_RE",
    "_PURE_FOOTNOTE_MARKER_RE",
    "_SUPERSCRIPT_RE",
    "_YEAR_RE",
    "_YEAR_WITH_STARS_RE",
    "TableFormProtocol",
    "_ColAnchor",
    "_assign_cell_word_strict",
    "_assign_row_cells_and_markers",
    "_assign_word_to_anchor",
    "_clean_joined_prose",
    "_collect_header_column_markers",
    "_detect_table_scale_eur",
    "_extract_cell_markers",
    "_extract_page_footnotes",
    "_filter_superscripts",
    "_filter_superscripts_with_markers",
    "_find_unit_scales_in_text",
    "_has_later_table_body_line",
    "_is_footer_line",
    "_is_footnote_line",
    "_is_inline_numbered_footnote_start",
    "_is_numeric_cell_token",
    "_is_prose_line",
    "_is_standalone_footnote_marker_line",
    "_is_valid_cell_row_words",
    "_join_adjacent_numeric_words",
    "_match_unit_scale_in_text",
    "_norm_fn_marker",
    "_norm_ws",
    "_parse_cell_decimal",
    "_parse_german_decimal",
    "_parse_year_token_with_markers",
    "_precision_from_token",
    "_resolve_footnotes",
    "_scale_to_eur",
    "_try_parse_mid_table_star_footnote",
]

_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
_EXACT_YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")
_YEAR_WITH_STARS_RE = re.compile(r"^((?:19|20)\d{2})(\*+)?$")
_FOOTNOTE_LINE_RE = re.compile(r"^(?:\*+|\d+\))\s+\S")
_FOOTNOTE_DEF_INLINE_RE = re.compile(r"^(\*+|\d+\))\s+(\S.*)$")
_FOOTNOTE_DEF_STANDALONE_RE = re.compile(r"^(\*+|\d+\)|\d{1,2})$")
_PURE_FOOTNOTE_MARKER_RE = re.compile(r"^(?:\*+|†+|[1-9]\)|[a-z]\)|[¹²³⁴⁵⁶⁷⁸⁹]\)?)$")
_SUPERSCRIPT_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_MINUS_WORDS = frozenset({"-", "\u2013", "\u2212"})
_SUPERSCRIPT_RE = re.compile(r"^\d+\)$")
_PAGE_NUMBER_ONLY_RE = re.compile(r"^(?:\d{1,3}\s*/\s*\d{1,3}|\d{1,3}|-\s*\d{1,3}\s*-)$")
_GARBLED_ONLY_RE = re.compile(r"^[\ufffd\s]+$")
_NUMERIC_TOKEN_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?%?$")
_UNKNOWN_ATTACHED_CURRENCY_RE = re.compile(
    r"(?<![a-zäöüß0-9])([a-zäöüß0-9.-]+(?:eur|euro|€))(?![a-zäöüß])"
)
_UNKNOWN_QUALIFIED_CURRENCY_RE = re.compile(
    r"(?<![a-zäöüß0-9])"
    r"((?:\d{1,3}(?:\.\d{3})+|\d+|[a-zäöüß]+\.-?|[a-zäöüß]+-|"
    r"t|tsd|tausend|mio|million(?:en)?|mrd|milliarden?|bio|hundert|thousand|billion)"
    r"\s+(?:eur|euro|€))"
    r"(?![a-zäöüß])"
)
# Whatever single word stands between "in" and a currency word qualifies it.
_UNKNOWN_IN_WORD_CURRENCY_RE = re.compile(
    r"(?<![a-zäöüß0-9])(in\s+(?!(?:eur|euro|€)(?![a-zäöüß]))[a-zäöüß.-]+\s+(?:eur|euro|€))(?![a-zäöüß])"
)
_UNKNOWN_UNDECLARED_UNIT_RE = re.compile(
    r"(?<![a-zäöüß])((?:in\s+(?:\|\s+)?(?:tdm|dm|usd|chf|gbp|euro))|euro)(?![a-zäöüß])"
)
_UNKNOWN_MULTIPLIER_RE = re.compile(
    r"(?<![a-zäöüß0-9])"
    r"("
    r"(?:in\s+)?(?:"
    r"tsd\.?(?![a-zäöüß])"
    r"|[a-zäöüß]*tausend(?![a-zäöüß])"
    r"|mrd\.?(?![a-zäöüß])"
    r"|milliarden?(?![a-zäöüß])"
    r"|mio\.?(?![a-zäöüß])"
    r"|million(?:en)?(?![a-zäöüß])"
    r"|bio\.?(?![a-zäöüß])"
    r"|billionen?(?![a-zäöüß])"
    r"|hundert(?![a-zäöüß])"
    r"|thousand(?![a-zäöüß])"
    r"|billion(?![a-zäöüß])"
    r"|tdm(?![a-zäöüß])"
    r"|t\.(?![a-zäöüß0-9])"
    r")"
    r"|(?:in|x|×)\s+(?:1\.000\.000|1000000|1\.000|1000|100)(?![0-9.])"
    r")"
)


class TableFormProtocol(Protocol):
    """Structural subset of form fields shared by holdings overviews and statutory schedules."""

    @property
    def unit_scale_tokens(self) -> tuple[tuple[str, int], ...]: ...

    @property
    def footer_line_patterns(self) -> tuple[str, ...]: ...

    @property
    def actual_tokens(self) -> frozenset[str]: ...

    @property
    def plan_tokens(self) -> frozenset[str]: ...


def _empty_markers_of(form: object) -> frozenset[str]:
    markers = getattr(form, "empty_markers", None)
    if markers is not None:
        return markers
    return getattr(form, "empty_cell_markers", frozenset())


def _memo_prefixes_of(form: object) -> tuple[str, ...]:
    prefixes = getattr(form, "memo_prefixes", None)
    if prefixes is not None:
        return prefixes
    return getattr(form, "memo_prefix_tokens", ())


def _footnote_number_prefixes_of(form: object) -> tuple[str, ...]:
    return getattr(form, "footnote_number_prefixes", ())


def _section_prefixes_of(form: object) -> tuple[str, ...]:
    return getattr(form, "section_prefixes", ())


@dataclass(frozen=True)
class _ColAnchor:
    """One column anchor located by horizontal centre and x-span."""

    key: str
    x0: float
    x1: float
    centre: float


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _norm_fn_marker(raw: str) -> str | None:
    """Normalise a footnote marker (`*`, `**`, `1)`, `1`) to a canonical lookup key."""
    token = raw.strip().translate(_SUPERSCRIPT_DIGITS)
    if not token:
        return None
    if re.fullmatch(r"\*+|†+|[a-z]\)", token):
        return token
    m = re.fullmatch(r"(\d{1,2})\)?", token)
    if m is not None:
        return m.group(1)
    return None


def _extract_cell_markers(raw: str) -> list[str]:
    """Return footnote marker keys attached to a numeric cell token (e.g. ``*541``, ``-332*``)."""
    token = raw.strip()
    if not token:
        return []
    markers: list[str] = []
    lead = re.match(r"^(\*+)", token)
    if lead is not None:
        markers.append(lead.group(1))
        token = token[lead.end() :]
    trail_star = re.search(r"(\*+)$", token)
    if trail_star is not None:
        markers.append(trail_star.group(1))
    return markers


def _parse_year_token_with_markers(raw: str) -> tuple[int, list[str]] | None:
    """Parse ``2025`` or ``2025*`` / ``2025**`` into ``(year, marker_keys)``."""
    m = _YEAR_WITH_STARS_RE.fullmatch(raw.strip())
    if m is None:
        return None
    stars = m.group(2)
    return int(m.group(1)), ([stars] if stars else [])


def _resolve_footnotes(
    markers: Iterable[str],
    footnotes: Mapping[str, str],
    *,
    unresolved: set[str] | None = None,
) -> str | None:
    """Resolve footnote marker keys against ``footnotes``, deduplicating texts in order."""
    texts: list[str] = []
    for raw_key in markers:
        key = _norm_fn_marker(raw_key)
        if key is None:
            continue
        text = footnotes.get(key)
        if text:
            if text not in texts:
                texts.append(text)
        elif unresolved is not None:
            unresolved.add(key)
    return "; ".join(texts) if texts else None


def _filter_superscripts_with_markers(
    words: Sequence[Word],
) -> tuple[list[Word], list[tuple[str, Word]]]:
    """Separate raised footnote superscripts from body words, returning both."""
    if len(words) < 2:
        return list(words), []
    heights = [w.y1 - w.y0 for w in words if (w.y1 - w.y0) > 0]
    if not heights:
        return list(words), []
    med_h = median(heights)
    base_y = median([w.y0 for w in words])
    out: list[Word] = []
    dropped: list[tuple[str, Word]] = []
    for w in words:
        h = w.y1 - w.y0
        is_small = h < 0.78 * med_h
        is_raised = w.y0 > base_y + 1.4
        if is_small and is_raised and re.fullmatch(r"[\d*)\]]+", w.text):
            norm = _norm_fn_marker(w.text)
            if norm is not None:
                dropped.append((norm, w))
            continue
        out.append(w)
    return out, dropped


def _filter_superscripts(words: Sequence[Word], *, drop_paren_markers: bool = False) -> list[Word]:
    """Drop tiny raised footnote markers (e.g. superscript ``1``/``2``) from a line."""
    if not words:
        return []
    kept, _dropped = _filter_superscripts_with_markers(words)
    if drop_paren_markers:
        kept = [w for w in kept if not _SUPERSCRIPT_RE.fullmatch(w.text)]
    return kept


def _join_adjacent_numeric_words(
    words: Sequence[Word], *, join_split_signs: bool = False
) -> list[Word]:
    """Merge split digits of one printed number (e.g. ``1`` + ``.300`` or ``1`` + ``33``)."""
    if not words:
        return []
    merged: list[Word] = [words[0]]
    for w in words[1:]:
        prev = merged[-1]
        gap = w.x0 - prev.x1
        if join_split_signs:
            should_join = (
                gap <= 4.0
                and abs(w.y0 - prev.y0) <= 2.5
                and (
                    (prev.text in {"+", "-"} and bool(w.text) and w.text[0].isdigit())
                    or (prev.text.replace(".", "").isdigit() and w.text.startswith((".", ",")))
                    or (
                        prev.text.isdigit()
                        and len(prev.text) <= 2
                        and re.fullmatch(r"\.\d{3}(?:,\d+)?", w.text) is not None
                    )
                    or (
                        prev.text.isdigit()
                        and re.fullmatch(r"\d{3}(?:,\d+)?", w.text) is not None
                        and gap <= 2.2
                    )
                )
            )
        else:
            should_join = (
                -1.0 <= gap <= 2.2
                and re.fullmatch(r"[+-]?[\d.,]+", prev.text) is not None
                and re.fullmatch(r"[\d.,]+%?\*?", w.text) is not None
            )
        if should_join:
            merged[-1] = Word(
                text=prev.text + w.text,
                x0=prev.x0,
                x1=w.x1,
                y0=min(prev.y0, w.y0),
                y1=max(prev.y1, w.y1),
            )
        else:
            merged.append(w)
    return merged


def _parse_german_decimal(
    raw: str,
    empty_markers: frozenset[str],
    *,
    allow_percent: bool = True,
    allow_currency: bool = False,
    allow_trailing_sign: bool = False,
) -> Decimal | None:
    """Parse a German formatted number (optional ``*``, ``%``, currency, or trailing sign)."""
    token = raw.strip().replace("\u00a0", "")
    if allow_currency:
        token = token.replace(" ", "")
    if not token or token.lower() in empty_markers:
        return None
    if allow_currency:
        low = token.lower()
        if token.endswith("€"):
            token = token[:-1].strip()
        elif low.endswith("eur"):
            token = token[:-3].strip()
    token = token.lstrip("*").rstrip("*").strip()
    if not token or token.lower() in empty_markers:
        return None
    if allow_percent and token.endswith("%"):
        token = token[:-1].strip()
    if not token or token.lower() in empty_markers:
        return None
    trailing_neg = False
    if allow_trailing_sign:
        if token.endswith("-") and not token.startswith("-"):
            trailing_neg = True
            token = token[:-1]
        elif token.endswith("+") and not token.startswith("+"):
            token = token[:-1]
    if not _NUMERIC_TOKEN_RE.fullmatch(token):
        return None
    if "," in token:
        int_part, frac_part = token.split(",", 1)
        normalized = f"{int_part.replace('.', '')}.{frac_part}"
    elif "." in token and allow_currency:
        parts = token.lstrip("+-").split(".")
        if len(parts) >= 2 and all(len(p) == 3 for p in parts[1:]):
            normalized = token.replace(".", "")
        else:
            normalized = token
    else:
        normalized = token.replace(".", "")
    try:
        val = Decimal(normalized)
    except InvalidOperation:
        return None
    return -val if trailing_neg else val


def _parse_cell_decimal(
    raw: str,
    empty_markers: frozenset[str],
    *,
    page_number: int,
    overview: str,
) -> Decimal | None:
    """Parse one cell token strictly, refusing unparseable non-empty values instead of dropping them."""
    token = raw.strip()
    if not token or token.lower() in empty_markers or _PURE_FOOTNOTE_MARKER_RE.fullmatch(token):
        return None
    parsed = _parse_german_decimal(token, empty_markers)
    if parsed is None:
        msg = (
            f"Holdings overview {overview} on page {page_number} has unparseable "
            f"numeric cell token {raw!r}."
        )
        raise ScheduleRefusalError(
            msg,
            reason_code="unparseable_cell",
            detail_de="unlesbare Zahlenzelle in der Tabelle.",
        )
    return parsed


def _is_footer_line(
    line: Line, form: TableFormProtocol, *, drop_single_letter: bool = False
) -> bool:
    text = _norm_ws(line.text)
    if not text:
        return True
    if _GARBLED_ONLY_RE.fullmatch(text):
        return True
    if _PAGE_NUMBER_ONLY_RE.fullmatch(text):
        return True
    if drop_single_letter and len(text) == 1 and text.isalpha():
        return True
    if any(re.match(pat, text, re.IGNORECASE) for pat in form.footer_line_patterns):
        return True
    return bool(re.match(r"^\(cid:\d+\)", text))


def _is_footnote_line(line: Line, form: TableFormProtocol, *, check_hints: bool = False) -> bool:
    text = _norm_ws(line.text)
    if not text:
        return False
    low = text.lower()
    if check_hints:
        hints = getattr(form, "footnote_hints", ())
        if hints:
            if _FOOTNOTE_LINE_RE.match(text) and any(h in low for h in hints):
                return True
            if any(h in low for h in hints):
                has_decimal = any(
                    _parse_german_decimal(
                        w.text,
                        _empty_markers_of(form),
                        allow_currency=True,
                        allow_trailing_sign=True,
                    )
                    is not None
                    for w in line.words[1:]
                )
                if not has_decimal:
                    return True
        return False
    basis_tokens = form.actual_tokens | form.plan_tokens
    for prefix in _memo_prefixes_of(form):
        if low.startswith(prefix):
            if prefix.rstrip(":") in basis_tokens and _YEAR_RE.search(text) is not None:
                continue
            return True
    if _FOOTNOTE_LINE_RE.match(text) and text.startswith("*"):
        return True
    return any(
        bool(re.match(rf"^\d+\s+{re.escape(prefix)}\b", low))
        for prefix in _footnote_number_prefixes_of(form)
    )


def _is_prose_line(text: str, form: TableFormProtocol) -> bool:
    """Return True when ``text`` looks like footnote prose rather than a page number or empty line."""
    clean = _norm_ws(text)
    if not clean or _GARBLED_ONLY_RE.fullmatch(clean) or _PAGE_NUMBER_ONLY_RE.fullmatch(clean):
        return False
    if any(re.match(pat, clean, re.IGNORECASE) for pat in form.footer_line_patterns):
        return False
    return bool(re.search(r"[A-Za-zÄÖÜäöüß]{2,}", clean))


def _is_numeric_cell_token(raw: str, empty_markers: frozenset[str]) -> bool:
    """Return True when ``raw`` has the syntax of a German numeric table cell token."""
    token = raw.strip()
    if not token or token.lower() in empty_markers:
        return False
    token = token.lstrip("*").rstrip("*").strip()
    if not token or token.lower() in empty_markers:
        return False
    if token.endswith("%"):
        token = token[:-1].strip()
    return _NUMERIC_TOKEN_RE.fullmatch(token) is not None


def _is_valid_cell_row_words(
    right_words: Sequence[Word],
    empty_markers: frozenset[str],
) -> bool:
    """Return True when ``right_words`` look like numeric/empty table cells rather than prose."""
    if not right_words:
        return False
    for w in right_words:
        tok = w.text.strip()
        if not tok or tok.lower() in empty_markers or _PURE_FOOTNOTE_MARKER_RE.fullmatch(tok):
            continue
        if _is_numeric_cell_token(tok, empty_markers):
            continue
        if _parse_year_token_with_markers(tok) is not None:
            continue
        return False
    return True


def _has_later_table_body_line(
    body_lines: Sequence[Line],
    start_idx: int,
    form: TableFormProtocol,
    *,
    first_val_x: float,
) -> bool:
    """Return True when ``body_lines[start_idx:]`` still contains a section, placeholder or data row."""
    empty_markers = _empty_markers_of(form)
    section_prefixes = _section_prefixes_of(form)
    for idx in range(start_idx, len(body_lines)):
        line = body_lines[idx]
        if _is_footer_line(line, form) or _is_footnote_line(line, form):
            break
        kept_words, _sups = _filter_superscripts_with_markers(line.words)
        clean_words = _join_adjacent_numeric_words(kept_words)
        if not clean_words:
            continue
        full_text = _norm_ws(" ".join(w.text for w in clean_words))
        if section_prefixes and any(
            full_text.startswith(f"{p} ") or full_text == p for p in section_prefixes
        ):
            return True
        if full_text.lower() in empty_markers:
            return True
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        if _is_valid_cell_row_words(right_words, empty_markers):
            return True
    return False


def _is_inline_numbered_footnote_start(
    body_lines: Sequence[Line],
    idx: int,
    form: TableFormProtocol,
    *,
    allow_numbered_org_rows: bool,
    first_val_x: float,
) -> bool:
    """Return True when ``body_lines[idx]`` starts a numbered footnote block (`1) text`)."""
    line = body_lines[idx]
    text = _norm_ws(line.text)
    if not text or text.startswith("*") or _FOOTNOTE_DEF_INLINE_RE.match(text) is None:
        return False
    empty_markers = _empty_markers_of(form)
    kept_words, _sups = _filter_superscripts_with_markers(line.words)
    clean_words = _join_adjacent_numeric_words(kept_words)
    right_words = [w for w in clean_words if w.x0 >= first_val_x]
    if not allow_numbered_org_rows:
        return not _is_valid_cell_row_words(right_words, empty_markers)
    if _is_valid_cell_row_words(right_words, empty_markers):
        return False
    return not _has_later_table_body_line(body_lines, idx + 1, form, first_val_x=first_val_x)


def _try_parse_mid_table_star_footnote(
    body_lines: Sequence[Line],
    idx: int,
    form: TableFormProtocol,
    *,
    first_val_x: float,
    inline_footnotes: dict[str, str],
) -> bool:
    """Capture a mid-table ``* text`` footnote without dropping rows behind it."""
    text = _norm_ws(body_lines[idx].text)
    if not text.startswith("*"):
        return False
    m = _FOOTNOTE_DEF_INLINE_RE.match(text)
    if m is None:
        return False
    if not _has_later_table_body_line(body_lines, idx + 1, form, first_val_x=first_val_x):
        return False
    mk = _norm_fn_marker(m.group(1))
    if mk is not None:
        inline_footnotes[mk] = m.group(2).strip()
    return True


def _is_standalone_footnote_marker_line(
    lines: Sequence[Line], idx: int, form: TableFormProtocol
) -> str | None:
    """Return marker key if ``lines[idx]`` is a raised standalone footnote marker before prose text."""
    line = lines[idx]
    text = _norm_ws(line.text)
    m = _FOOTNOTE_DEF_STANDALONE_RE.fullmatch(text)
    if m is None or not line.words:
        return None
    if line.words[0].x0 > 180.0:
        return None
    if idx + 1 >= len(lines):
        return None
    next_text = _norm_ws(lines[idx + 1].text)
    if not _is_prose_line(next_text, form):
        return None
    next_low = next_text.lower()
    fn_prefixes = _footnote_number_prefixes_of(form)
    if text.isdigit() and not (
        any(next_low.startswith(p) for p in fn_prefixes) or len(next_text.split()) >= 3
    ):
        return None
    return _norm_fn_marker(m.group(1))


def _clean_joined_prose(parts: Sequence[str]) -> str:
    """Join multi-line footnote prose without introducing broken hyphenation."""
    out = ""
    for raw in parts:
        chunk = _norm_ws(raw)
        if not chunk:
            continue
        if not out:
            out = chunk
        elif out.endswith("-") and chunk[0].islower():
            out = out[:-1] + chunk
        else:
            out = f"{out} {chunk}"
    return _norm_ws(out)


def _extract_page_footnotes(
    lines: Sequence[Line],
    form: TableFormProtocol,
) -> dict[str, str]:
    """Parse footnote definitions from the tail block of a table into ``{marker: text}``."""
    start_idx: int | None = None
    for i, line in enumerate(lines):
        text = _norm_ws(line.text)
        if (
            _is_footnote_line(line, form)
            or _FOOTNOTE_DEF_INLINE_RE.match(text) is not None
            or _is_standalone_footnote_marker_line(lines, i, form) is not None
        ):
            start_idx = i
            break
    if start_idx is None:
        return {}

    footnotes: dict[str, str] = {}
    current_marker: str | None = None
    current_parts: list[str] = []
    memo_prefixes = _memo_prefixes_of(form)
    fn_prefixes = _footnote_number_prefixes_of(form)

    def _flush() -> None:
        nonlocal current_marker, current_parts
        if current_marker is not None and current_parts:
            footnotes[current_marker] = _clean_joined_prose(current_parts)
        current_marker = None
        current_parts = []

    for i in range(start_idx, len(lines)):
        line = lines[i]
        text = _norm_ws(line.text)
        if not text or _GARBLED_ONLY_RE.fullmatch(text):
            continue
        if any(re.match(pat, text, re.IGNORECASE) for pat in form.footer_line_patterns):
            _flush()
            break
        if re.match(r"^\(cid:\d+\)", text):
            _flush()
            break
        low = text.lower()
        if any(low.startswith(prefix) for prefix in memo_prefixes):
            _flush()
            continue

        inline_m = _FOOTNOTE_DEF_INLINE_RE.match(text)
        if inline_m is not None:
            marker_key = _norm_fn_marker(inline_m.group(1))
            if marker_key is not None:
                _flush()
                current_marker = marker_key
                current_parts = [inline_m.group(2).strip()]
                continue

        standalone_key = _is_standalone_footnote_marker_line(lines, i, form)
        if standalone_key is not None:
            _flush()
            current_marker = standalone_key
            current_parts = []
            continue

        if _PAGE_NUMBER_ONLY_RE.fullmatch(text):
            _flush()
            break

        num_prose_m = re.match(r"^(\d{1,2})\s+(\S.*)$", text)
        if num_prose_m is not None and any(
            num_prose_m.group(2).lower().startswith(p) for p in fn_prefixes
        ):
            _flush()
            current_marker = num_prose_m.group(1)
            current_parts = [num_prose_m.group(2).strip()]
            continue

        if current_marker is not None:
            current_parts.append(text)

    _flush()
    return footnotes


def _find_unit_scales_in_text(
    text: str,
    form: TableFormProtocol,
    *,
    page_number: int | None = None,
) -> list[tuple[str, int]]:
    """Return every distinct ``(token, scale_eur)`` matched in ``text``, refusing unknown units."""
    low = _norm_ws(text).lower()
    if not low:
        return []
    # Strip per-capita ratios (e.g. `EUR/Ew`, `€/Einw.`, `¬/Ew`) so they do not conflict with table totals.
    remaining = re.sub(r"(?:eur|€|¬)\s*/\s*[a-zäöüß.]+", " ", low)
    found: list[tuple[str, int]] = []
    seen_scales: set[int] = set()

    # Pass 1: match multi-word / scaled / prefixed unit tokens before checking unknown units or bare EUR.
    bare_tokens: list[tuple[str, int]] = []
    for token, scale_eur in form.unit_scale_tokens:
        if token in ("eur", "€", "in eur", "in €"):
            bare_tokens.append((token, scale_eur))
            continue
        pat = rf"(?<![a-zäöüß]){re.escape(token)}(?![a-zäöüß])"
        if re.search(pat, remaining):
            # The bar keeps the words on both sides of a declared unit apart for pass 2.
            remaining = re.sub(pat, " | ", remaining)
            if scale_eur not in seen_scales:
                seen_scales.add(scale_eur)
                found.append((token, scale_eur))

    # Pass 2: refuse any qualified, attached or undeclared currency/multiplier unit before bare EUR matches.
    for unknown_re in (
        _UNKNOWN_ATTACHED_CURRENCY_RE,
        _UNKNOWN_QUALIFIED_CURRENCY_RE,
        _UNKNOWN_IN_WORD_CURRENCY_RE,
        _UNKNOWN_UNDECLARED_UNIT_RE,
        _UNKNOWN_MULTIPLIER_RE,
    ):
        um = unknown_re.search(remaining)
        if um is not None:
            bad_tok = _norm_ws(um.group(1))
            where = f" on page {page_number}" if page_number is not None else ""
            msg = (
                f"Table{where} prints unknown monetary unit {bad_tok!r}; "
                "declare its scale in StateProfile unit_scale_tokens."
            )
            raise ScheduleRefusalError(
                msg,
                reason_code="unknown_unit",
                detail_de=f"unbekannte Geldeinheit „{bad_tok}“.",
            )

    # Pass 3: match bare currency tokens (`in eur`, `in €`, `eur`, `€`) only after qualifiers are ruled out.
    for token, scale_eur in bare_tokens:
        pat = rf"(?<![a-zäöüß]){re.escape(token)}(?![a-zäöüß])"
        if re.search(pat, remaining):
            remaining = re.sub(pat, " ", remaining)
            if scale_eur not in seen_scales:
                seen_scales.add(scale_eur)
                found.append((token, scale_eur))
    return found


def _match_unit_scale_in_text(
    text: str,
    form: TableFormProtocol,
    *,
    page_number: int | None = None,
) -> int | None:
    """Return the euro multiplier printed in ``text`` according to ``form.unit_scale_tokens``."""
    matches = _find_unit_scales_in_text(text, form, page_number=page_number)
    return matches[0][1] if matches else None


def _detect_table_scale_eur(
    lines: Sequence[Line],
    form: TableFormProtocol,
    *,
    default_scale_eur: int,
    page_number: int,
) -> int:
    """Read the printed monetary unit scale line-by-line; refuse mixed or unknown units."""
    matches: list[tuple[str, int]] = []
    seen_scales: set[int] = set()
    for line in lines:
        for tok, scale in _find_unit_scales_in_text(line.text, form, page_number=page_number):
            if scale not in seen_scales:
                seen_scales.add(scale)
                matches.append((tok, scale))
    if len(matches) > 1:
        desc = ", ".join(f"{tok!r} ({scale} EUR)" for tok, scale in matches)
        msg = (
            f"Table on page {page_number} mixes conflicting monetary "
            f"units in its header ({desc}); cannot scale columns under one unit."
        )
        raise ScheduleRefusalError(
            msg,
            reason_code="conflicting_units",
            detail_de="widersprüchliche Geldeinheiten in der Tabellenüberschrift.",
        )
    return matches[0][1] if matches else default_scale_eur


def _precision_from_token(raw: str, *, scale_eur: int) -> int:
    """Derive the rounding step in euros from a printed numeric token and table scale."""
    token = raw.strip().rstrip("*†¹²³⁴⁵⁶⁷⁸⁹⁰)€%+-").strip()
    if "," in token:
        decimals = len(token.split(",", 1)[1])
        return max(1, scale_eur // (10**decimals))
    return scale_eur


def _scale_to_eur(val: Decimal, scale_eur: int) -> Decimal:
    return (val * Decimal(scale_eur)).normalize()


def _assign_word_to_anchor(
    word: Word,
    anchors: Sequence[_ColAnchor],
    *,
    max_dist: float,
    inside_margin: float = 8.0,
) -> str | None:
    """Assign a word to the closest column anchor within ``max_dist``."""
    best_key: str | None = None
    best_dist = max_dist
    for anchor in anchors:
        if inside_margin == 0.0:
            if anchor.x0 <= word.centre <= anchor.x1:
                dist = abs(word.centre - anchor.centre)
            else:
                dist = min(abs(word.centre - anchor.centre), abs(word.x1 - anchor.x1))
            if dist <= best_dist:
                best_dist = dist
                best_key = anchor.key
        else:
            dist = min(abs(word.centre - anchor.centre), abs(word.x1 - anchor.x1))
            if anchor.x0 - inside_margin <= word.centre <= anchor.x1 + inside_margin:
                dist = min(dist, 0.5)
            if dist < best_dist:
                best_dist = dist
                best_key = anchor.key
    return best_key


def _assign_cell_word_strict(
    word: Word,
    anchors: Sequence[_ColAnchor],
    cells: dict[str, str],
    *,
    max_dist: float,
    empty_markers: frozenset[str],
    page_number: int,
    overview: str,
    ignored_anchors: Sequence[_ColAnchor] = (),
) -> str | None:
    """Assign a numeric/cell word to an anchor, refusing unclaimed or duplicate numeric tokens."""
    col_key = _assign_word_to_anchor(word, anchors, max_dist=max_dist)
    token = word.text.strip()
    is_ignorable = (
        not token
        or token.lower() in empty_markers
        or bool(_PURE_FOOTNOTE_MARKER_RE.fullmatch(token))
    )
    has_digit = bool(re.search(r"\d", token))
    if col_key is None:
        if ignored_anchors and _assign_word_to_anchor(word, ignored_anchors, max_dist=max_dist):
            return None
        if not is_ignorable and has_digit:
            msg = (
                f"Holdings overview {overview} on page {page_number} has numeric token "
                f"{word.text!r} outside every table column anchor."
            )
            raise ScheduleRefusalError(
                msg,
                reason_code="stray_cell",
                detail_de="mehrdeutige oder nicht zuordenbare Spaltenwerte.",
            )
        return None
    if col_key in cells:
        if not is_ignorable and has_digit:
            msg = (
                f"Holdings overview {overview} on page {page_number} has a second numeric token "
                f"{word.text!r} in column {col_key!r} (already holds {cells[col_key]!r})."
            )
            raise ScheduleRefusalError(
                msg,
                reason_code="duplicate_cell",
                detail_de="mehrdeutige oder nicht zuordenbare Spaltenwerte.",
            )
        return col_key
    cells[col_key] = word.text
    return col_key


def _assign_row_cells_and_markers(
    right_words: Sequence[Word],
    right_sups: Sequence[tuple[str, Word]],
    anchors: Sequence[_ColAnchor],
    cells: dict[str, str],
    cell_markers: dict[str, list[str]],
    *,
    max_dist: float,
    empty_markers: frozenset[str],
    page_number: int,
    overview: str,
    ignored_anchors: Sequence[_ColAnchor] = (),
) -> None:
    """Assign a row's right-hand words to columns and attach standalone/raised cell markers."""
    assigned_words: list[tuple[Word, str]] = []
    marker_words: list[tuple[str, Word]] = []

    for w in right_words:
        tok = w.text.strip()
        if _PURE_FOOTNOTE_MARKER_RE.fullmatch(tok):
            mk = _norm_fn_marker(tok)
            if mk is not None:
                marker_words.append((mk, w))
            continue
        ckey = _assign_cell_word_strict(
            w,
            anchors,
            cells,
            max_dist=max_dist,
            empty_markers=empty_markers,
            page_number=page_number,
            overview=overview,
            ignored_anchors=ignored_anchors,
        )
        if ckey is not None:
            if tok in _MINUS_WORDS and any(
                ck == ckey and re.search(r"\d", cw.text) and -1.0 <= w.x0 - cw.x1 <= 8.0
                for cw, ck in assigned_words
            ):
                msg = (
                    f"Holdings overview {overview} on page {page_number} prints a minus behind "
                    f"the figure {cells[ckey]!r} in column {ckey!r}; its sign cannot be read."
                )
                raise ScheduleRefusalError(
                    msg,
                    reason_code="ambiguous_sign",
                    detail_de="mehrdeutige oder nicht zuordenbare Spaltenwerte.",
                )
            assigned_words.append((w, ckey))

    def _resolve_marker_col(mw: Word) -> str | None:
        left_neighbors = [(cw, ck) for cw, ck in assigned_words if -4.0 <= mw.x0 - cw.x1 <= 10.0]
        if left_neighbors:
            return max(left_neighbors, key=lambda pair: pair[0].x1)[1]
        right_neighbors = [(cw, ck) for cw, ck in assigned_words if -4.0 <= cw.x0 - mw.x1 <= 6.0]
        if right_neighbors:
            return min(right_neighbors, key=lambda pair: pair[0].x0)[1]
        return _assign_word_to_anchor(mw, anchors, max_dist=max_dist)

    for mk, mw in [*marker_words, *right_sups]:
        ckey = _resolve_marker_col(mw)
        if ckey is not None:
            bucket = cell_markers.setdefault(ckey, [])
            if mk not in bucket:
                bucket.append(mk)


def _collect_header_column_markers(
    header_lines: Sequence[Line],
    anchors: Sequence[_ColAnchor],
    *,
    first_val_x: float,
    max_dist: float,
    ignored_anchors: Sequence[_ColAnchor] = (),
) -> dict[str, list[str]]:
    """Collect column-header footnote markers and attach each to its closest column anchor."""
    all_anchors = [*anchors, *ignored_anchors]
    anchor_keys = {a.key for a in anchors}

    def _closest_anchor_key(target_x: float) -> str | None:
        best_key: str | None = None
        best_dist = max_dist
        for anchor in all_anchors:
            dist = abs(target_x - anchor.centre)
            if dist < best_dist:
                best_dist = dist
                best_key = anchor.key
        return best_key

    raw_markers: list[tuple[str, float]] = []
    open_parens_by_col: dict[str, int] = {}
    for hline in header_lines:
        kept_hw, sup_hw = _filter_superscripts_with_markers(hline.words)
        non_marker_hw = [w for w in kept_hw if not _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text)]
        for mk, mw in sup_hw:
            if mw.x0 >= first_val_x:
                prev_same = [w for w in non_marker_hw if -4.0 <= mw.x0 - w.x1 <= 12.0]
                target_x = max(prev_same, key=lambda w: w.x1).centre if prev_same else mw.centre
                raw_markers.append((mk, target_x))
        for idx_w, w in enumerate(kept_hw):
            if w.x0 < first_val_x:
                continue
            col_key = _closest_anchor_key(w.centre)
            if _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                if w.text.endswith(")"):
                    line_open = sum(
                        prev.text.count("(") - prev.text.count(")") for prev in kept_hw[:idx_w]
                    )
                    prev_word = kept_hw[idx_w - 1].text.lower() if idx_w > 0 else ""
                    col_open = open_parens_by_col.get(col_key, 0) if col_key is not None else 0
                    if col_open > 0 or line_open > 0 or prev_word in {"bis", "und", "-", "–", "—"}:
                        if col_key is not None and col_open > 0:
                            open_parens_by_col[col_key] = max(0, col_open - w.text.count(")"))
                        continue
                mk = _norm_fn_marker(w.text)
                if mk is not None:
                    prev_w = kept_hw[idx_w - 1] if idx_w > 0 else None
                    if (
                        prev_w is not None
                        and prev_w.x0 >= first_val_x - 10.0
                        and not _PURE_FOOTNOTE_MARKER_RE.fullmatch(prev_w.text)
                        and -12.0 <= w.x0 - prev_w.x1 <= 12.0
                    ):
                        raw_markers.append((mk, prev_w.centre))
                    else:
                        raw_markers.append((mk, w.centre))
            else:
                if col_key is not None and ("(" in w.text or ")" in w.text):
                    delta = w.text.count("(") - w.text.count(")")
                    open_parens_by_col[col_key] = max(0, open_parens_by_col.get(col_key, 0) + delta)
                star_m = re.search(r"(\*+)$", w.text)
                if star_m is not None:
                    raw_markers.append((star_m.group(1), w.centre))

    col_fn_markers: dict[str, list[str]] = {}
    for mk, target_x in raw_markers:
        best_key = _closest_anchor_key(target_x)
        if best_key is not None and best_key in anchor_keys:
            bucket = col_fn_markers.setdefault(best_key, [])
            if mk not in bucket:
                bucket.append(mk)
    return col_fn_markers
