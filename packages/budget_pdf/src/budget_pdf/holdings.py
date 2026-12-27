"""Pure PDF reader for statutory municipal holdings overviews.

Reads the holdings overviews attached to municipal budget plans, supplementary
budgets and annual accounts (in Schleswig-Holstein: § 6 Abs. 1 Nr. 13–17 GemHVO
and Annex 4.4 of the annual accounts) using the statutory form description on
:class:`haushaltsrecht.StateProfile`.

Knows no organisation, no municipality and no database: every fact carries the
exact ``printed_name`` as it stands in the table (or ``is_municipality_total=True``
for municipality-wide total debt rows), leaving name resolution strictly to the
loader. Recomputes printed sums (``Gesamt I``, ``Gesamt II``, loan roll-forwards
and capital share ratios) and records raster-scanned overview pages in
``HoldingsReading.skipped``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median

from budget_pdf.text import Line, Page, Word, read_pages, scan_pages_matching_tokens
from haushaltsrecht import HoldingsOverviewForm, StateProfile, get_state_profile
from malenter.holdings_reading import HoldingsFact, HoldingsReading, HoldingsSumCheck

__all__ = ["read_holdings_overviews", "read_holdings_pages"]

_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
_EXACT_YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")
_YEAR_WITH_STARS_RE = re.compile(r"^((?:19|20)\d{2})(\*+)?$")
_LIST_PREFIX_RE = re.compile(r"^\d+\.?\)\s*")
_SUBTABLE_NUM_PREFIX_RE = re.compile(r"^(?:\d+\.?\)\s*|\d+\.\s+)")
_ROW_NUM_PREFIX_RE = re.compile(r"^(\d{1,2})\.$")
_FOOTNOTE_LINE_RE = re.compile(r"^(?:\*+|\d+\))\s+\S")
_FOOTNOTE_DEF_INLINE_RE = re.compile(r"^(\*+|\d+\))\s+(\S.*)$")
_FOOTNOTE_DEF_STANDALONE_RE = re.compile(r"^(\*+|\d+\)|\d{1,2})$")
_PURE_FOOTNOTE_MARKER_RE = re.compile(r"^(?:\*+|†+|[1-9]\)|[a-z]\)|[¹²³⁴⁵⁶⁷⁸⁹]\)?)$")
_SUPERSCRIPT_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_MINUS_WORDS = frozenset({"-", "\u2013", "\u2212"})
_TRAILING_FOOTNOTE_RE = re.compile(r"(?:\s*\d+\)|\s*\*+)+$")
_PAGE_NUMBER_ONLY_RE = re.compile(r"^(?:\d{1,3}\s*/\s*\d{1,3}|\d{1,3})$")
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
_HUNDRED = Decimal("100")


@dataclass(frozen=True)
class _ColAnchor:
    """One column anchor located by horizontal centre and x-span."""

    key: str
    x0: float
    x1: float
    centre: float


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _clean_printed_name(parts: Sequence[str], *, strip_dot_prefix: bool = False) -> str:
    """Join wrapped organisation name fragments and strip list/footnote markers."""
    joined = ""
    for raw in parts:
        chunk = _norm_ws(raw)
        if not chunk:
            continue
        if not joined:
            joined = chunk
            continue
        if joined.endswith("-"):
            first_ch = chunk[0]
            if first_ch.islower() and not chunk.lower().startswith("und "):
                joined = joined[:-1] + chunk
            elif chunk.lower().startswith("und ") or chunk.lower() == "und":
                joined = f"{joined} {chunk}"
            else:
                joined = joined + chunk
        else:
            joined = f"{joined} {chunk}"
    cleaned = (
        _SUBTABLE_NUM_PREFIX_RE.sub("", joined)
        if strip_dot_prefix
        else _LIST_PREFIX_RE.sub("", joined)
    )
    cleaned = _TRAILING_FOOTNOTE_RE.sub("", cleaned)
    # Strip trailing unspaced footnote markers such as `GmbH**` or `waltung*`
    cleaned = re.sub(r"\*+$", "", cleaned)
    return _norm_ws(cleaned)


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


def _extract_trailing_name_markers(parts: Sequence[str]) -> list[str]:
    """Extract trailing footnote markers from raw organisation name fragments before cleaning."""
    joined = _norm_ws(" ".join(p for p in parts if _norm_ws(p)))
    without_list = _LIST_PREFIX_RE.sub("", joined)
    markers: list[str] = []
    # Match trailing `*+` or `\d+)` (possibly repeated)
    tail_m = re.search(r"((?:\s*\d{1,2}\)|\s*\*+)+)$", without_list)
    if tail_m is not None:
        for tok in re.findall(r"\*+|\d{1,2}\)", tail_m.group(1)):
            norm = _norm_fn_marker(tok)
            if norm is not None and norm not in markers:
                markers.append(norm)
    return markers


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


def _filter_superscripts(words: Sequence[Word]) -> list[Word]:
    """Drop tiny raised footnote markers (e.g. superscript ``1``/``2``) from a line."""
    kept, _dropped = _filter_superscripts_with_markers(words)
    return kept


def _join_adjacent_numeric_words(words: Sequence[Word]) -> list[Word]:
    """Merge split digits of one printed number (e.g. ``1`` + ``.300`` or ``1`` + ``33``)."""
    if not words:
        return []
    merged: list[Word] = [words[0]]
    for w in words[1:]:
        prev = merged[-1]
        gap = w.x0 - prev.x1
        if (
            -1.0 <= gap <= 2.2
            and re.fullmatch(r"[+-]?[\d.,]+", prev.text)
            and re.fullmatch(r"[\d.,]+%?\*?", w.text)
        ):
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


def _parse_german_decimal(raw: str, empty_markers: frozenset[str]) -> Decimal | None:
    """Parse a German formatted number (optional leading/trailing ``*`` or ``%``)."""
    token = raw.strip()
    if not token or token.lower() in empty_markers:
        return None
    token = token.lstrip("*").rstrip("*").strip()
    if not token or token.lower() in empty_markers:
        return None
    if token.endswith("%"):
        token = token[:-1].strip()
    if not _NUMERIC_TOKEN_RE.fullmatch(token):
        return None
    normalized = token.replace(".", "").replace(",", ".")
    try:
        return Decimal(normalized)
    except InvalidOperation:
        return None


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
        raise ValueError(msg)
    return parsed


def _is_footer_line(line: Line, form: HoldingsOverviewForm) -> bool:
    text = _norm_ws(line.text)
    if not text:
        return True
    if _GARBLED_ONLY_RE.fullmatch(text):
        return True
    if _PAGE_NUMBER_ONLY_RE.fullmatch(text):
        return True
    if any(re.match(pat, text, re.IGNORECASE) for pat in form.footer_line_patterns):
        return True
    return bool(re.match(r"^\(cid:\d+\)", text))


def _is_footnote_line(line: Line, form: HoldingsOverviewForm) -> bool:
    text = _norm_ws(line.text)
    if not text:
        return False
    low = text.lower()
    basis_tokens = form.actual_tokens | form.plan_tokens
    for prefix in form.memo_prefixes:
        if low.startswith(prefix):
            # Basis-word legend lines (`IST: Restschulden`) never carry a fiscal year;
            # colon-labelled data rows (`Ist: 2023 110 ...`) do and must stay in the body.
            if prefix.rstrip(":") in basis_tokens and _YEAR_RE.search(text) is not None:
                continue
            return True
    if _FOOTNOTE_LINE_RE.match(text) and text.startswith("*"):
        return True
    return any(
        bool(re.match(rf"^\d+\s+{re.escape(prefix)}\b", low))
        for prefix in form.footnote_number_prefixes
    )


def _is_prose_line(text: str, form: HoldingsOverviewForm) -> bool:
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
    form: HoldingsOverviewForm,
    *,
    first_val_x: float,
) -> bool:
    """Return True when ``body_lines[start_idx:]`` still contains a section, placeholder or data row."""
    for idx in range(start_idx, len(body_lines)):
        line = body_lines[idx]
        if _is_footer_line(line, form) or _is_footnote_line(line, form):
            break
        kept_words, _sups = _filter_superscripts_with_markers(line.words)
        clean_words = _join_adjacent_numeric_words(kept_words)
        if not clean_words:
            continue
        full_text = _norm_ws(" ".join(w.text for w in clean_words))
        if _section_match(full_text, form) is not None:
            return True
        if _is_empty_section_placeholder(full_text, form):
            return True
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        if _is_valid_cell_row_words(right_words, form.empty_markers):
            return True
    return False


def _is_inline_numbered_footnote_start(
    body_lines: Sequence[Line],
    idx: int,
    form: HoldingsOverviewForm,
    *,
    allow_numbered_org_rows: bool,
    first_val_x: float,
) -> bool:
    """Return True when ``body_lines[idx]`` starts a numbered footnote block (`1) text`)."""
    line = body_lines[idx]
    text = _norm_ws(line.text)
    if not text or text.startswith("*") or _FOOTNOTE_DEF_INLINE_RE.match(text) is None:
        return False
    kept_words, _sups = _filter_superscripts_with_markers(line.words)
    clean_words = _join_adjacent_numeric_words(kept_words)
    right_words = [w for w in clean_words if w.x0 >= first_val_x]
    if not allow_numbered_org_rows:
        return not _is_valid_cell_row_words(right_words, form.empty_markers)
    if _is_valid_cell_row_words(right_words, form.empty_markers):
        return False
    return not _has_later_table_body_line(body_lines, idx + 1, form, first_val_x=first_val_x)


def _try_parse_mid_table_star_footnote(
    body_lines: Sequence[Line],
    idx: int,
    form: HoldingsOverviewForm,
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
    lines: Sequence[Line], idx: int, form: HoldingsOverviewForm
) -> str | None:
    """Return marker key if ``lines[idx]`` is a raised standalone footnote marker before prose text."""
    line = lines[idx]
    text = _norm_ws(line.text)
    m = _FOOTNOTE_DEF_STANDALONE_RE.fullmatch(text)
    if m is None or not line.words:
        return None
    # Footnote markers sit near the left margin, never centered like page numbers
    if line.words[0].x0 > 180.0:
        return None
    if idx + 1 >= len(lines):
        return None
    next_text = _norm_ws(lines[idx + 1].text)
    if not _is_prose_line(next_text, form):
        return None
    next_low = next_text.lower()
    # Require prose (not a bare org name or section title) for bare digits `1`, `2`
    if text.isdigit() and not (
        any(next_low.startswith(p) for p in form.footnote_number_prefixes)
        or len(next_text.split()) >= 3
    ):
        return None
    return _norm_fn_marker(m.group(1))


def _extract_page_footnotes(
    lines: Sequence[Line],
    form: HoldingsOverviewForm,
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
        if any(low.startswith(prefix) for prefix in form.memo_prefixes):
            _flush()
            continue

        # Inline footnote definition: `1) text...` or `* text...` or `** text...`
        inline_m = _FOOTNOTE_DEF_INLINE_RE.match(text)
        if inline_m is not None:
            marker_key = _norm_fn_marker(inline_m.group(1))
            if marker_key is not None:
                _flush()
                current_marker = marker_key
                current_parts = [inline_m.group(2).strip()]
                continue

        # Standalone raised marker on its own line (`1)`, `1`, `2`, `*`) followed by prose
        standalone_key = _is_standalone_footnote_marker_line(lines, i, form)
        if standalone_key is not None:
            _flush()
            current_marker = standalone_key
            current_parts = []
            continue

        # Trailing bare page number (e.g. `30`, `27`, `64`, `49 / 621`)
        if _PAGE_NUMBER_ONLY_RE.fullmatch(text):
            _flush()
            break

        # Number + prose on the same line matching `footnote_number_prefixes`
        num_prose_m = re.match(r"^(\d{1,2})\s+(\S.*)$", text)
        if num_prose_m is not None and any(
            num_prose_m.group(2).lower().startswith(p) for p in form.footnote_number_prefixes
        ):
            _flush()
            current_marker = num_prose_m.group(1)
            current_parts = [num_prose_m.group(2).strip()]
            continue

        if current_marker is not None:
            current_parts.append(text)

    _flush()
    return footnotes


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


def _find_unit_scales_in_text(
    text: str,
    form: HoldingsOverviewForm,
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
                f"Holdings overview table{where} prints unknown monetary unit {bad_tok!r}; "
                "declare its scale in StateProfile.holdings_overview_form.unit_scale_tokens."
            )
            raise ValueError(msg)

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
    form: HoldingsOverviewForm,
    *,
    page_number: int | None = None,
) -> int | None:
    """Return the euro multiplier printed in ``text`` according to ``form.unit_scale_tokens``."""
    matches = _find_unit_scales_in_text(text, form, page_number=page_number)
    return matches[0][1] if matches else None


def _detect_table_scale_eur(
    lines: Sequence[Line],
    form: HoldingsOverviewForm,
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
            f"Holdings overview table on page {page_number} mixes conflicting monetary "
            f"units in its header ({desc}); cannot scale columns under one unit."
        )
        raise ValueError(msg)
    return matches[0][1] if matches else default_scale_eur


def _precision_from_token(raw: str, *, scale_eur: int) -> int:
    """Derive the rounding step in euros from a printed numeric token and table scale."""
    token = raw.strip().rstrip("*†¹²³⁴⁵⁶⁷⁸⁹⁰)").strip()
    if "," in token:
        decimals = len(token.split(",", 1)[1])
        return max(1, scale_eur // (10**decimals))
    return scale_eur


def _detect_overview_kind(page: Page, form: HoldingsOverviewForm) -> tuple[str | None, int, bool]:
    """Return ``(overview_kind, heading_line_index, is_explicit_heading)`` for a page."""
    top_text = " ".join(_norm_ws(line.text).lower() for line in page.lines[:8])
    if any(marker in top_text for marker in form.toc_markers):
        return None, 0, False

    saw_other_statute_heading = False
    for idx, line in enumerate(page.lines):
        low = _norm_ws(line.text).lower()
        # Ignore table-of-contents lines with dotted page leaders
        if "...." in low or ". . ." in low:
            continue
        if any(tok in low for tok in form.annex44_heading_tokens):
            return "annex44_overview", idx, True
        # Statutory paragraph headings carry one of the form's statute markers on a short line
        is_statute_heading = (
            any(tok in low for tok in form.statute_heading_tokens) and len(low) <= 90
        )
        if is_statute_heading:
            if any(tok in low for tok in form.nr13_heading_tokens):
                return "nr13_overview", idx, True
            if any(tok in low for tok in form.nr14_heading_tokens):
                return "nr14_financial_position", idx, True
            if any(tok in low for tok in form.nr15_heading_tokens):
                return "nr15_loans", idx, True
            if any(tok in low for tok in form.nr16_heading_tokens):
                return "nr16_investments", idx, True
            if any(tok in low for tok in form.nr17_heading_tokens):
                return "nr17_total_debt", idx, True
            if idx < 4:
                saw_other_statute_heading = True

    if saw_other_statute_heading:
        return None, 0, False

    # Continuation pages (e.g. single-organisation Nr. 14/15/16 pages without repeated § header):
    # inspect only standalone heading lines at the top of the page so prose mentions are ignored.
    for line in page.lines[:4]:
        low = _norm_ws(line.text).lower()
        if not low or len(low) > 120:
            continue
        if any(low.startswith(tok) for tok in form.nr14_title_tokens):
            if any(
                re.search(rf"(?<![a-zäöüß]){re.escape(excl)}(?![a-zäöüß])", low)
                for excl in form.nr14_non_holdings_title_tokens
            ):
                continue
            return "nr14_financial_position", 0, False
        if any(low.startswith(tok) for tok in form.nr15_title_tokens):
            return "nr15_loans", 0, False
        if any(low.startswith(tok) for tok in form.nr16_title_tokens):
            return "nr16_investments", 0, False
        if any(low.startswith(tok) for tok in form.nr17_title_tokens):
            return "nr17_total_debt", 0, False
    return None, 0, False


def _assign_word_to_anchor(
    word: Word, anchors: Sequence[_ColAnchor], *, max_dist: float
) -> str | None:
    """Assign a word to the closest column anchor within ``max_dist``."""
    best_key: str | None = None
    best_dist = max_dist
    for anchor in anchors:
        # Compare both word centre and right edge (amounts are flush-right)
        dist = min(abs(word.centre - anchor.centre), abs(word.x1 - anchor.x1))
        if anchor.x0 - 8.0 <= word.centre <= anchor.x1 + 8.0:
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
            raise ValueError(msg)
        return None
    if col_key in cells:
        if not is_ignorable and has_digit:
            msg = (
                f"Holdings overview {overview} on page {page_number} has a second numeric token "
                f"{word.text!r} in column {col_key!r} (already holds {cells[col_key]!r})."
            )
            raise ValueError(msg)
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
                raise ValueError(msg)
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


def _section_match(text: str, form: HoldingsOverviewForm) -> str | None:
    stripped = _norm_ws(text)
    for prefix in form.section_prefixes:
        if stripped.startswith(f"{prefix} ") or stripped == prefix:
            return stripped
    return None


def _is_empty_section_placeholder(text: str, form: HoldingsOverviewForm) -> bool:
    return _norm_ws(text).lower() in form.empty_markers


def _scale_to_eur(val: Decimal, scale_eur: int) -> Decimal:
    return (val * Decimal(scale_eur)).normalize()


def _decimal_step_percent(raw_token: str) -> Decimal:
    """Return half-step tolerance for a printed percentage string."""
    cleaned = raw_token.strip().rstrip("%")
    if "," in cleaned:
        decimals = len(cleaned.split(",", 1)[1])
        return Decimal("10") ** (-decimals)
    return Decimal("0.5")


def _build_share_check(
    *,
    overview: str,
    printed_name: str,
    fiscal_year: int,
    capital_eur: Decimal,
    holder_capital_eur: Decimal,
    share_pct: Decimal,
    raw_share_token: str,
    page_number: int,
    scale_eur: int,
) -> HoldingsSumCheck:
    computed_pct = (holder_capital_eur / capital_eur) * _HUNDRED
    # Account for both percentage rounding and half-step table-scale rounding on numerator/denominator.
    pct_step = _decimal_step_percent(raw_share_token)
    capital_rounding_pct = ((Decimal(scale_eur) / Decimal("2")) / capital_eur) * _HUNDRED
    tol = max(pct_step, capital_rounding_pct).quantize(Decimal("0.0001"))
    diff = abs(share_pct - computed_pct)
    if diff == 0:
        status = "exact"
    elif diff <= tol:
        status = "rounding"
    else:
        status = "failed"
    return HoldingsSumCheck(
        overview=overview,
        check_kind="share_capital",
        subject=f"{printed_name}:{fiscal_year}",
        fiscal_year=fiscal_year,
        printed_value=share_pct,
        computed_value=computed_pct.quantize(Decimal("0.0001")),
        tolerance=tol,
        status=status,
        page=page_number,
    )


def _section_line_has_numeric_values(
    clean_words: Sequence[Word],
    anchors: Sequence[_ColAnchor],
    *,
    first_val_x: float,
    max_dist: float,
    empty_markers: frozenset[str],
) -> bool:
    """Return True when a section-prefixed line carries numeric cell tokens inside column anchors."""
    for idx_w, w in enumerate(clean_words):
        if w.x0 < first_val_x:
            continue
        if idx_w > 0 and clean_words[idx_w - 1].text == "§":
            continue
        if _assign_word_to_anchor(
            w, anchors, max_dist=max_dist
        ) is not None and _is_numeric_cell_token(w.text, empty_markers):
            return True
    return False


def _parse_nr13_or_annex44(
    page: Page,
    *,
    overview: str,
    start_idx: int,
    document_kind: str,
    document_year: int,
    form: HoldingsOverviewForm,
    unresolved: set[str],
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
    """Parse § 6 Abs. 1 Nr. 13 or Annex 4.4 holdings overview table."""
    lines = page.lines[start_idx:]
    col_prefix = list(form.col_number_prefix)
    if (
        not col_prefix
        or form.nr13_capital_col is None
        or form.nr13_holder_capital_col is None
        or form.nr13_share_pct_col is None
    ):
        return [], []
    col_num_idx: int | None = None
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= max(6, len(col_prefix)) and tokens[: len(col_prefix)] == col_prefix:
            col_num_idx = i
            break
    if col_num_idx is None:
        return [], []

    header_lines = lines[:col_num_idx]
    scale_eur = _detect_table_scale_eur(
        header_lines,
        form,
        default_scale_eur=form.default_table_scale_eur,
        page_number=page.number,
    )
    col_num_words = lines[col_num_idx].words
    col_by_no = {int(w.text): w for w in col_num_words if w.text.isdigit()}
    cap_w = col_by_no.get(form.nr13_capital_col)
    hcap_w = col_by_no.get(form.nr13_holder_capital_col)
    pct_w = col_by_no.get(form.nr13_share_pct_col)
    if cap_w is None or hcap_w is None or pct_w is None:
        return [], []
    cap_x = cap_w.centre
    hcap_x = hcap_w.centre
    pct_x = pct_w.centre
    last_fixed_x = max(cap_x, hcap_x, pct_x)
    first_fixed_x = min(cap_x, hcap_x, pct_x)

    # Locate payment year columns strictly from 4-digit year headers (handles 3 or 4 years, incl. `2019*`)
    year_words: list[tuple[int, Word, list[str]]] = []
    basis_words: list[tuple[str, Word]] = []
    header_fn_markers: list[tuple[str, Word]] = []
    jahr_col_word: Word | None = None
    result_val_col_word: Word | None = None
    year_header_tokens = set(form.annex44_year_header_tokens)
    for hline in header_lines:
        clean_words, sup_markers = _filter_superscripts_with_markers(hline.words)
        header_fn_markers.extend(sup_markers)
        for w in clean_words:
            yr_parsed = _parse_year_token_with_markers(w.text)
            if yr_parsed is not None and w.x0 > last_fixed_x + 5.0:
                year_words.append((yr_parsed[0], w, yr_parsed[1]))
            elif w.text.lower() in year_header_tokens and w.x0 > last_fixed_x + 40.0:
                jahr_col_word = w
            elif _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                mk = _norm_fn_marker(w.text)
                if mk is not None:
                    header_fn_markers.append((mk, w))
            elif len(clean_words) == 1 and w.text.isdigit() and 1 <= int(w.text) <= 9:
                header_fn_markers.append((w.text, w))
            else:
                b = _classify_basis_token(w.text, form)
                if b is not None and w.x0 > last_fixed_x + 5.0:
                    basis_words.append((b, w))
                # Trailing inline footnote digit on a header word (e.g. `Jahresergebnis1` / `nis1`)
                m_hdr_fn = re.match(r"^[A-Za-zÄÖÜäöüß-]{3,}(\d)$", w.text)
                if m_hdr_fn is not None and w.x0 > first_fixed_x - 30.0:
                    header_fn_markers.append((m_hdr_fn.group(1), w))
    year_words.sort(key=lambda triple: triple[1].centre)

    if overview == "annex44_overview":
        if len(col_num_words) >= 8:
            result_val_col_word = col_num_words[-1]
        if jahr_col_word is None and result_val_col_word is not None and year_words:
            mid_x = (year_words[-1][1].x1 + result_val_col_word.x0) / 2.0
            jahr_col_word = Word("Jahr", mid_x - 10.0, mid_x + 10.0, 0.0, 0.0)

    anchors: list[_ColAnchor] = [
        _ColAnchor("capital", cap_x - 18.0, cap_x + 22.0, cap_x),
        _ColAnchor("holder_capital", hcap_x - 18.0, hcap_x + 22.0, hcap_x),
        _ColAnchor("share_pct", pct_x - 18.0, pct_x + 22.0, pct_x),
    ]
    pay_basis_by_yr: dict[int, tuple[str, bool]] = {}
    col_fn_markers: dict[str, list[str]] = {}
    for yr, yw, inline_mks in year_words:
        col_key_yr = f"pay:{yr}"
        anchors.append(_ColAnchor(col_key_yr, yw.x0 - 8.0, yw.x1 + 14.0, yw.centre))
        if inline_mks:
            col_fn_markers.setdefault(col_key_yr, []).extend(inline_mks)
        matched_b: str | None = None
        best_b_dist = 24.0
        for b, bw in basis_words:
            dist = abs(bw.centre - yw.centre)
            if dist < best_b_dist:
                best_b_dist = dist
                matched_b = b
        if matched_b is not None:
            pay_basis_by_yr[yr] = (matched_b, False)
    if (
        overview == "annex44_overview"
        and jahr_col_word is not None
        and result_val_col_word is not None
    ):
        anchors.append(
            _ColAnchor(
                "result_year",
                jahr_col_word.x0 - 8.0,
                jahr_col_word.x1 + 12.0,
                jahr_col_word.centre,
            )
        )
        anchors.append(
            _ColAnchor(
                "result_val",
                result_val_col_word.x0 - 20.0,
                result_val_col_word.x1 + 20.0,
                result_val_col_word.centre,
            )
        )

    anchors.sort(key=lambda a: a.centre)
    first_val_x = first_fixed_x - 42.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=36.0,
    )
    max_dist = max(24.0, col_spacing * 0.62)

    for mk, mw in header_fn_markers:
        ckey = _assign_word_to_anchor(mw, anchors, max_dist=max(max_dist, 45.0))
        if ckey is not None:
            if ckey == "result_year":
                ckey = "result_val"
            col_fn_markers.setdefault(ckey, [])
            if mk not in col_fn_markers[ckey]:
                col_fn_markers[ckey].append(mk)

    body_lines = lines[col_num_idx + 1 :]
    current_section: str | None = None
    in_section_wrap = False

    # Collect structured events: section headers, value rows, and name-only lines
    @dataclass
    class _RowBucket:
        section: str | None
        y0: float
        cells: dict[str, str]
        name_parts: list[str]
        row_markers: list[str]
        cell_sup_markers: dict[str, list[str]]

    buckets: list[_RowBucket] = []
    pending_name_lines: list[tuple[float, str]] = []
    pending_row_markers: list[str] = []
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
        is_unnamed_bucket_name = bool(
            buckets and not buckets[-1].name_parts and 0.0 <= (buckets[-1].y0 - line.y0) <= 6.0
        )
        if (
            _is_footer_line(line, form)
            or _is_footnote_line(line, form)
            or _is_standalone_footnote_marker_line(body_lines, body_idx, form) is not None
            or (
                not is_unnamed_bucket_name
                and _is_inline_numbered_footnote_start(
                    body_lines,
                    body_idx,
                    form,
                    allow_numbered_org_rows=True,
                    first_val_x=first_val_x,
                )
            )
        ):
            foot_start_idx = body_idx
            break
        kept_words, sup_markers = _filter_superscripts_with_markers(line.words)
        clean_words = _join_adjacent_numeric_words(kept_words)
        if not clean_words:
            continue
        full_text = _norm_ws(" ".join(w.text for w in clean_words))
        sec = _section_match(full_text, form)
        if sec is not None:
            if _section_line_has_numeric_values(
                clean_words,
                anchors,
                first_val_x=first_val_x,
                max_dist=max_dist,
                empty_markers=form.empty_markers,
            ):
                msg = (
                    f"Holdings overview {overview} on page {page.number} has numeric values "
                    f"on section heading line {full_text!r}."
                )
                raise ValueError(msg)
            current_section = sec
            in_section_wrap = True
            pending_name_lines.clear()
            pending_row_markers.clear()
            continue
        if (
            in_section_wrap
            and not _LIST_PREFIX_RE.match(full_text)
            and not pending_name_lines
            and (not buckets or buckets[-1].section != current_section)
            and any(tok in full_text.lower() for tok in form.section_wrap_hints)
            and not any(
                _assign_word_to_anchor(w, anchors, max_dist=max_dist) is not None
                for w in clean_words
                if w.x0 >= first_val_x
            )
        ):
            current_section = _clean_printed_name([current_section or "", full_text])
            continue
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))
        line_left_sups = [mk for mk, mw in sup_markers if mw.x0 < first_val_x]
        line_right_sups = [(mk, mw) for mk, mw in sup_markers if mw.x0 >= first_val_x]

        if not right_words:
            if not left_text or _is_empty_section_placeholder(left_text, form):
                in_section_wrap = False
                pending_name_lines.clear()
                pending_row_markers.clear()
                continue
            # Check if this is a wrapped continuation of a section heading (before any org starts)
            if (
                in_section_wrap
                and not _LIST_PREFIX_RE.match(left_text)
                and not pending_name_lines
                and (not buckets or buckets[-1].section != current_section)
            ):
                if any(tok in left_text.lower() for tok in form.section_wrap_hints):
                    current_section = _clean_printed_name([current_section or "", left_text])
                    continue
                in_section_wrap = False

            if (
                buckets
                and buckets[-1].section == current_section
                and not buckets[-1].name_parts
                and 0.0 <= (buckets[-1].y0 - line.y0) <= 6.0
                and not pending_name_lines
            ) or (
                buckets
                and buckets[-1].section == current_section
                and not _LIST_PREFIX_RE.match(left_text)
                and 0.0 <= (buckets[-1].y0 - line.y0) <= 13.5
                and not pending_name_lines
            ):
                buckets[-1].name_parts.append(left_text)
                buckets[-1].row_markers.extend(line_left_sups)
            else:
                pending_name_lines.append((line.y0, left_text))
                pending_row_markers.extend(line_left_sups)
            continue

        # Line has value cells on the right
        in_section_wrap = False
        cells: dict[str, str] = {}
        cell_sups: dict[str, list[str]] = {}
        _assign_row_cells_and_markers(
            right_words,
            line_right_sups,
            anchors,
            cells,
            cell_sups,
            max_dist=max_dist,
            empty_markers=form.empty_markers,
            page_number=page.number,
            overview=overview,
        )

        name_parts = [txt for _y, txt in pending_name_lines]
        pending_name_lines.clear()
        row_mks = list(pending_row_markers)
        pending_row_markers.clear()
        row_mks.extend(line_left_sups)
        if left_text:
            name_parts.append(left_text)
        buckets.append(
            _RowBucket(
                section=current_section,
                y0=line.y0,
                cells=cells,
                name_parts=name_parts,
                row_markers=row_mks,
                cell_sup_markers=cell_sups,
            )
        )

    page_footnotes = {
        **inline_footnotes,
        **_extract_page_footnotes(body_lines[foot_start_idx:], form),
    }
    facts: list[HoldingsFact] = []
    checks: list[HoldingsSumCheck] = []
    is_accounts = document_kind == "annual_accounts" or overview == "annex44_overview"
    cap_basis = "actual" if is_accounts else "plan"
    cap_inferred = not is_accounts

    for bucket in buckets:
        printed_name = _clean_printed_name(bucket.name_parts)
        row_markers = [*bucket.row_markers, *_extract_trailing_name_markers(bucket.name_parts)]
        has_any_non_empty = any(
            raw_v.strip()
            and raw_v.strip().lower() not in form.empty_markers
            and not _PURE_FOOTNOTE_MARKER_RE.fullmatch(raw_v.strip())
            for k, raw_v in bucket.cells.items()
            if k != "result_year"
        )
        if not printed_name:
            if has_any_non_empty:
                msg = (
                    f"Holdings overview {overview} on page {page.number} has a row with "
                    f"values ({bucket.cells}) but no organisation name attached."
                )
                raise ValueError(msg)
            continue

        def _fn_for(
            col_key: str,
            raw_tok: str,
            *,
            _row_mks: list[str] = row_markers,
            _cell_sups: dict[str, list[str]] = bucket.cell_sup_markers,
        ) -> str | None:
            mks = [
                *_extract_cell_markers(raw_tok),
                *_cell_sups.get(col_key, ()),
                *_row_mks,
                *col_fn_markers.get(col_key, ()),
            ]
            return _resolve_footnotes(mks, page_footnotes, unresolved=unresolved)

        cap_raw = bucket.cells.get("capital", "")
        hcap_raw = bucket.cells.get("holder_capital", "")
        pct_raw = bucket.cells.get("share_pct", "")
        cap_val = _parse_cell_decimal(
            cap_raw, form.empty_markers, page_number=page.number, overview=overview
        )
        hcap_val = _parse_cell_decimal(
            hcap_raw, form.empty_markers, page_number=page.number, overview=overview
        )
        pct_val = _parse_cell_decimal(
            pct_raw, form.empty_markers, page_number=page.number, overview=overview
        )

        if cap_val is not None:
            facts.append(
                HoldingsFact(
                    printed_name=printed_name,
                    section=bucket.section,
                    fiscal_year=document_year,
                    metric="capital",
                    basis=cap_basis,
                    value=_scale_to_eur(cap_val, scale_eur),
                    unit="EUR",
                    precision_eur=_precision_from_token(cap_raw, scale_eur=scale_eur),
                    overview=overview,
                    page=page.number,
                    basis_inferred=cap_inferred,
                    footnote=_fn_for("capital", cap_raw),
                )
            )
        if hcap_val is not None:
            facts.append(
                HoldingsFact(
                    printed_name=printed_name,
                    section=bucket.section,
                    fiscal_year=document_year,
                    metric="holder_capital",
                    basis=cap_basis,
                    value=_scale_to_eur(hcap_val, scale_eur),
                    unit="EUR",
                    precision_eur=_precision_from_token(hcap_raw, scale_eur=scale_eur),
                    overview=overview,
                    page=page.number,
                    holder_specific=True,
                    basis_inferred=cap_inferred,
                    footnote=_fn_for("holder_capital", hcap_raw),
                )
            )
        if pct_val is not None:
            facts.append(
                HoldingsFact(
                    printed_name=printed_name,
                    section=bucket.section,
                    fiscal_year=document_year,
                    metric="share_pct",
                    basis=cap_basis,
                    value=pct_val.normalize(),
                    unit="percent",
                    precision_eur=None,
                    overview=overview,
                    page=page.number,
                    holder_specific=True,
                    basis_inferred=cap_inferred,
                    footnote=_fn_for("share_pct", pct_raw),
                )
            )

        if cap_val is not None and cap_val > 0 and hcap_val is not None and pct_val is not None:
            checks.append(
                _build_share_check(
                    overview=overview,
                    printed_name=printed_name,
                    fiscal_year=document_year,
                    capital_eur=_scale_to_eur(cap_val, scale_eur),
                    holder_capital_eur=_scale_to_eur(hcap_val, scale_eur),
                    share_pct=pct_val,
                    raw_share_token=pct_raw,
                    page_number=page.number,
                    scale_eur=scale_eur,
                )
            )

        for key, raw_val in bucket.cells.items():
            if not key.startswith("pay:"):
                continue
            yr = int(key.split(":", 1)[1])
            pay_val = _parse_cell_decimal(
                raw_val, form.empty_markers, page_number=page.number, overview=overview
            )
            if pay_val is None:
                continue
            if is_accounts:
                pay_basis, pay_inferred = "actual", False
            elif yr in pay_basis_by_yr:
                pay_basis, pay_inferred = pay_basis_by_yr[yr]
            else:
                pay_basis, pay_inferred = "unstated", False
            facts.append(
                HoldingsFact(
                    printed_name=printed_name,
                    section=bucket.section,
                    fiscal_year=yr,
                    metric="holder_payment",
                    basis=pay_basis,
                    value=_scale_to_eur(pay_val, scale_eur),
                    unit="EUR",
                    precision_eur=_precision_from_token(raw_val, scale_eur=scale_eur),
                    overview=overview,
                    page=page.number,
                    holder_specific=True,
                    basis_inferred=pay_inferred,
                    footnote=_fn_for(key, raw_val),
                )
            )

        if overview == "annex44_overview":
            raw_res_yr = bucket.cells.get("result_year", "")
            raw_res_val = bucket.cells.get("result_val", "")
            if _EXACT_YEAR_RE.fullmatch(raw_res_yr.strip()):
                res_val = _parse_cell_decimal(
                    raw_res_val, form.empty_markers, page_number=page.number, overview=overview
                )
                if res_val is not None:
                    facts.append(
                        HoldingsFact(
                            printed_name=printed_name,
                            section=bucket.section,
                            fiscal_year=int(raw_res_yr.strip()),
                            metric="result",
                            basis="actual",
                            value=_scale_to_eur(res_val, scale_eur),
                            unit="EUR",
                            precision_eur=_precision_from_token(raw_res_val, scale_eur=scale_eur),
                            overview=overview,
                            page=page.number,
                            footnote=_fn_for("result_val", raw_res_val),
                        )
                    )

    return facts, checks


def _classify_label_basis(label: str, form: HoldingsOverviewForm) -> str | None:
    """Return ``actual`` or ``plan`` if ``label`` explicitly prints a basis token, else ``None``."""
    for raw_tok in re.findall(r"[A-Za-zÄÖÜäöüß-]+", label):
        classified = _classify_basis_token(raw_tok, form)
        if classified is not None:
            return classified
    return None


def _parse_nr14(
    page: Page,
    *,
    start_idx: int,
    document_kind: str,
    document_year: int,
    form: HoldingsOverviewForm,
    unresolved: set[str],
) -> list[HoldingsFact]:
    """Parse § 6 Abs. 1 Nr. 14 financial position (both single-org and matrix layouts)."""
    is_accounts = document_kind == "annual_accounts"
    lines = page.lines[start_idx:]
    lfd_idx: int | None = None
    for i, line in enumerate(lines):
        low = line.text.lower()
        if any(tok in low for tok in form.nr14_row_index_tokens):
            lfd_idx = i
            break
    if lfd_idx is None:
        return []

    lfd_line = lines[lfd_idx]
    lfd_words = _filter_superscripts(lfd_line.words)
    scale_eur = _detect_table_scale_eur(
        lines[: lfd_idx + 1],
        form,
        default_scale_eur=form.default_table_scale_eur,
        page_number=page.number,
    )
    # Determine whether this is Layout 1 (single-org page: unit scale on row-index line)
    # or Layout 2 (matrix: multiple organisation columns right of the row-index column).
    lfd_unit_scale = _match_unit_scale_in_text(lfd_line.text, form, page_number=page.number)
    is_single_org = lfd_unit_scale is not None and len(lfd_words) <= 4

    org_anchors: list[_ColAnchor] = []
    col_fn_markers: dict[str, list[str]] = {}
    if is_single_org:
        # Find organisation heading above the financial position title
        org_name = ""
        raw_org_line = ""
        for hline in lines[:lfd_idx]:
            txt = _norm_ws(hline.text)
            low = txt.lower()
            if (
                not txt
                or any(tok in low for tok in form.statute_heading_tokens)
                or any(tok in low for tok in form.nr14_title_tokens)
                or any(tok in low for tok in form.nr14_header_skip_tokens)
                or _match_unit_scale_in_text(txt, form, page_number=page.number) is not None
            ):
                continue
            raw_org_line = txt
            org_name = _clean_printed_name([txt])
            break
        if not org_name:
            return []
        col_fn_markers[org_name] = _extract_trailing_name_markers([raw_org_line])
        unit_words = [
            w
            for w in lfd_words
            if not any(tok in w.text.lower() for tok in form.nr14_row_index_tokens)
        ]
        val_x0 = min(w.x0 for w in unit_words) if unit_words else 420.0
        val_x1 = max(w.x1 for w in unit_words) if unit_words else 490.0
        org_anchors.append(
            _ColAnchor(org_name, val_x0 - 20.0, val_x1 + 20.0, (val_x0 + val_x1) / 2.0)
        )
        body_start = lfd_idx + 1
        label_max_x = val_x0 - 15.0
    else:
        # Layout 2: collect header band around lfd_idx (from unit line down to first row `1.`)
        header_top = 0
        for i in range(lfd_idx - 1, -1, -1):
            low = lines[i].text.lower()
            if _match_unit_scale_in_text(
                lines[i].text, form, page_number=page.number
            ) is not None or any(tok in low for tok in form.nr14_title_tokens):
                header_top = i + 1
                break
        first_row_idx = lfd_idx + 1
        for i in range(lfd_idx + 1, len(lines)):
            first_tok = lines[i].words[0].text if lines[i].words else ""
            if _ROW_NUM_PREFIX_RE.fullmatch(first_tok):
                first_row_idx = i
                break
        header_band = lines[header_top:first_row_idx]
        row_idx_parts = {part for tok in form.nr14_row_index_tokens for part in tok.split()}
        lfd_right = max(
            (w.x1 for w in lfd_words if any(part in w.text.lower() for part in row_idx_parts)),
            default=120.0,
        )
        # Cluster column header words by x-interval overlap (right of label area)
        # while capturing column footnote markers (`1)`, `2)`, `*`, superscripts) separately.
        col_words: list[tuple[int, Word]] = []
        col_marker_words: list[tuple[str, Word]] = []
        for row_ord, hline in enumerate(header_band):
            kept_hw, sup_hw = _filter_superscripts_with_markers(hline.words)
            for mk, mw in sup_hw:
                if mw.x0 > lfd_right + 160.0:
                    col_marker_words.append((mk, mw))
            for w in kept_hw:
                if w.x0 <= lfd_right + 160.0:
                    continue
                if _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                    mk = _norm_fn_marker(w.text)
                    if mk is not None:
                        col_marker_words.append((mk, w))
                    continue
                col_words.append((row_ord, w))
        if not col_words:
            return []
        col_words_by_x = sorted(col_words, key=lambda item: item[1].centre)
        clusters: list[list[tuple[int, Word]]] = []
        for item in col_words_by_x:
            row_ord, w = item
            placed = False
            for cl in clusters:
                cl_x0 = min(cw.x0 for _, cw in cl)
                cl_x1 = max(cw.x1 for _, cw in cl)
                same_row_words = [cw for r, cw in cl if r == row_ord]
                if same_row_words:
                    prev_same = max(same_row_words, key=lambda cw: cw.x1)
                    gap = w.x0 - prev_same.x1
                    combined_width = max(cl_x1, w.x1) - min(cl_x0, w.x0)
                    if (
                        0.0 <= gap <= 6.0
                        and w.text.lower() != prev_same.text.lower()
                        and combined_width <= 58.0
                    ):
                        cl.append(item)
                        placed = True
                        break
                    continue
                if w.x0 < cl_x1 - 0.5 and w.x1 > cl_x0 + 0.5:
                    cl.append(item)
                    placed = True
                    break
            if not placed:
                clusters.append([item])
        for cl in clusters:
            cl.sort(key=lambda item: (item[0], item[1].x0))
            lines_in_cl: dict[int, list[str]] = {}
            for r, cw in cl:
                lines_in_cl.setdefault(r, []).append(cw.text)
            frag_list = [" ".join(lines_in_cl[r]) for r in sorted(lines_in_cl)]
            name = _clean_printed_name(frag_list)
            if not name:
                continue
            cx0 = min(cw.x0 for _, cw in cl)
            cx1 = max(cw.x1 for _, cw in cl)
            org_anchors.append(_ColAnchor(name, cx0, cx1, (cx0 + cx1) / 2.0))
            col_fn_markers[name] = _extract_trailing_name_markers(frag_list)
        org_anchors.sort(key=lambda a: a.centre)
        if not org_anchors:
            return []
        # Attach each column header footnote marker to the column whose right edge/span it sits in
        # (a marker immediately right of a column's name like `waltung 1)` belongs to that column!).
        for mk, mw in col_marker_words:
            best_org: str | None = None
            best_score = 35.0
            for anchor in org_anchors:
                if anchor.x0 - 4.0 <= mw.centre <= anchor.x1 + 10.0:
                    # Directly inside or immediately trailing this column header
                    score = 0.0 if anchor.x0 <= mw.centre <= anchor.x1 else (mw.centre - anchor.x1)
                else:
                    score = min(abs(mw.centre - anchor.centre), abs(mw.x0 - anchor.x1)) + 15.0
                if score < best_score:
                    best_score = score
                    best_org = anchor.key
            if best_org is not None and mk not in col_fn_markers.setdefault(best_org, []):
                col_fn_markers[best_org].append(mk)
        body_start = first_row_idx
        label_max_x = org_anchors[0].x0 - 10.0

    col_spacing = min(
        (org_anchors[i + 1].centre - org_anchors[i].centre for i in range(len(org_anchors) - 1)),
        default=60.0,
    )
    max_dist = max(28.0, col_spacing * 0.58)
    body_lines = lines[body_start:]

    # Group body lines around numbered rows (`1.`, `2.`, ..., `16.`)
    @dataclass
    class _Nr14Row:
        row_no: int
        y0: float
        label_parts: list[str]
        row_markers: list[str]
        values: dict[str, str]
        cell_sup_markers: dict[str, list[str]]

    rows: list[_Nr14Row] = []
    pending_labels: list[tuple[float, str]] = []
    pending_row_mks: list[str] = []
    inline_footnotes: dict[str, str] = {}
    foot_start_idx = len(body_lines)
    for body_idx, line in enumerate(body_lines):
        if _try_parse_mid_table_star_footnote(
            body_lines,
            body_idx,
            form,
            first_val_x=label_max_x,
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
                first_val_x=label_max_x,
            )
        ):
            foot_start_idx = body_idx
            break
        kept_words, sup_markers = _filter_superscripts_with_markers(line.words)
        clean_words = _join_adjacent_numeric_words(kept_words)
        if not clean_words:
            continue
        first_m = _ROW_NUM_PREFIX_RE.fullmatch(clean_words[0].text)
        line_left_sups = [mk for mk, mw in sup_markers if mw.x0 < label_max_x]
        line_right_sups = [(mk, mw) for mk, mw in sup_markers if mw.x0 >= label_max_x]
        if first_m is not None and clean_words[0].x0 < 120.0:
            row_no = int(first_m.group(1))
            rest = clean_words[1:]
            label_words: list[Word] = []
            row_mks = [*pending_row_mks, *line_left_sups]
            pending_row_mks.clear()
            for w in rest:
                if w.x0 < label_max_x:
                    if _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                        mk = _norm_fn_marker(w.text)
                        if mk is not None:
                            row_mks.append(mk)
                    else:
                        label_words.append(w)
            val_words = [w for w in rest if w.x0 >= label_max_x]
            vals: dict[str, str] = {}
            cell_sups: dict[str, list[str]] = {}
            _assign_row_cells_and_markers(
                val_words,
                line_right_sups,
                org_anchors,
                vals,
                cell_sups,
                max_dist=max_dist,
                empty_markers=form.empty_markers,
                page_number=page.number,
                overview="nr14_financial_position",
            )
            parts = [txt for _y, txt in pending_labels]
            pending_labels.clear()
            if label_words:
                parts.append(" ".join(w.text for w in label_words))
            rows.append(
                _Nr14Row(
                    row_no=row_no,
                    y0=line.y0,
                    label_parts=parts,
                    row_markers=row_mks,
                    values=vals,
                    cell_sup_markers=cell_sups,
                )
            )
        else:
            label_words = []
            extra_mks = list(line_left_sups)
            for w in clean_words:
                if w.x0 < label_max_x:
                    if _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                        mk = _norm_fn_marker(w.text)
                        if mk is not None:
                            extra_mks.append(mk)
                    else:
                        label_words.append(w)
            val_words = [w for w in clean_words if w.x0 >= label_max_x]
            label_txt = _norm_ws(" ".join(w.text for w in label_words))
            if rows and 0.0 <= (rows[-1].y0 - line.y0) <= 13.0:
                if label_txt:
                    rows[-1].label_parts.append(label_txt)
                rows[-1].row_markers.extend(extra_mks)
                _assign_row_cells_and_markers(
                    val_words,
                    line_right_sups,
                    org_anchors,
                    rows[-1].values,
                    rows[-1].cell_sup_markers,
                    max_dist=max_dist,
                    empty_markers=form.empty_markers,
                    page_number=page.number,
                    overview="nr14_financial_position",
                )
            else:
                if any(
                    w.text.strip()
                    and w.text.strip().lower() not in form.empty_markers
                    and not _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text.strip())
                    for w in val_words
                ):
                    msg = (
                        f"Holdings overview nr14_financial_position on page {page.number} has a "
                        f"numeric value line with no row number attached ({label_txt!r})."
                    )
                    raise ValueError(msg)
                if label_txt or extra_mks:
                    if label_txt:
                        pending_labels.append((line.y0, label_txt))
                    pending_row_mks.extend(extra_mks)

    page_footnotes = {
        **inline_footnotes,
        **_extract_page_footnotes(body_lines[foot_start_idx:], form),
    }
    facts: list[HoldingsFact] = []
    # Track Nr. 14 result candidates per (org_name, fiscal_year): non-zero surplus/deficit
    # wins over a zero placeholder in the opposite row, while a standalone printed 0 stays a fact.
    result_candidates: dict[tuple[str, int], HoldingsFact] = {}
    for row in rows:
        label = _norm_ws(" ".join(row.label_parts)).lower()
        matched_rule: tuple[str, str, int, str] | None = None
        for frag, metric, sign, year_role in form.nr14_row_rules:
            if frag in label:
                matched_rule = (frag, metric, sign, year_role)
                break
        if matched_rule is None:
            continue
        _frag, metric, sign, year_role = matched_rule
        yr_m = _YEAR_RE.search(label)
        if yr_m is None:
            has_numeric = any(
                _parse_cell_decimal(
                    raw_val,
                    form.empty_markers,
                    page_number=page.number,
                    overview="nr14_financial_position",
                )
                is not None
                for raw_val in row.values.values()
            )
            if has_numeric:
                msg = (
                    f"Holdings overview nr14_financial_position on page {page.number} has a "
                    f"known metric row with numeric values but no 4-digit fiscal year ({label!r})."
                )
                raise ValueError(msg)
            continue
        year = int(yr_m.group(1))
        fiscal_year = year - 1 if year_role == "opening_prev_year" else year
        printed_basis = _classify_label_basis(label, form)
        if is_accounts and printed_basis is None:
            basis = "actual"
            inferred = False
        elif metric == "result":
            if printed_basis is not None:
                basis = printed_basis
                inferred = False
            else:
                # A result of a year before the budget year may be planned or booked: unlabelled, it stays open.
                inferred = fiscal_year >= document_year
                basis = "plan" if inferred else "unstated"
        elif printed_basis is not None:
            basis = printed_basis
            inferred = False
        else:
            basis = "unstated"
            inferred = False

        for org_name, raw_val in row.values.items():
            parsed = _parse_cell_decimal(
                raw_val,
                form.empty_markers,
                page_number=page.number,
                overview="nr14_financial_position",
            )
            if parsed is None:
                continue
            signed = -abs(parsed) if sign < 0 else parsed
            fn_text = _resolve_footnotes(
                [
                    *_extract_cell_markers(raw_val),
                    *row.cell_sup_markers.get(org_name, ()),
                    *row.row_markers,
                    *_extract_trailing_name_markers(row.label_parts),
                    *col_fn_markers.get(org_name, ()),
                ],
                page_footnotes,
                unresolved=unresolved,
            )
            fact = HoldingsFact(
                printed_name=org_name,
                section=None,
                fiscal_year=fiscal_year,
                metric=metric,
                basis=basis,
                value=_scale_to_eur(signed, scale_eur),
                unit="EUR",
                precision_eur=_precision_from_token(raw_val, scale_eur=scale_eur),
                overview="nr14_financial_position",
                page=page.number,
                basis_inferred=inferred,
                footnote=fn_text,
            )
            if metric == "result":
                rkey = (org_name, fiscal_year)
                prev = result_candidates.get(rkey)
                if prev is not None and prev.value and fact.value and prev.value != fact.value:
                    msg = (
                        f"Holdings overview nr14_financial_position on page {page.number} prints "
                        f"two results of {org_name!r} for {fiscal_year}: {prev.value} and {fact.value} EUR."
                    )
                    raise ValueError(msg)
                if prev is None or (prev.value == Decimal(0) and fact.value != Decimal(0)):
                    result_candidates[rkey] = fact
            else:
                facts.append(fact)

    facts.extend(result_candidates.values())
    return facts


def _classify_basis_token(token: str, form: HoldingsOverviewForm) -> str | None:
    low = token.strip().rstrip("-:").lower()
    if low in form.actual_tokens:
        return "actual"
    if low in form.plan_tokens:
        return "plan"
    return None


def _parse_nr15_or_nr16_matrix(
    page: Page,
    *,
    overview: str,
    metric: str,
    start_idx: int,
    document_kind: str,
    document_year: int,
    form: HoldingsOverviewForm,
    unresolved: set[str],
) -> list[HoldingsFact]:
    """Parse Layout 2 matrix for § 6 Abs. 1 Nr. 15 (loans) or Nr. 16 (investments)."""
    _ = document_year
    is_accounts = document_kind == "annual_accounts"
    lines = page.lines[start_idx:]
    col_prefix = list(form.col_number_prefix)
    if not col_prefix:
        return []
    col_num_idx: int | None = None
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= max(5, len(col_prefix)) and tokens[: len(col_prefix)] == col_prefix:
            col_num_idx = i
            break
    if col_num_idx is None:
        return []

    header_lines = lines[:col_num_idx]
    scale_eur = _detect_table_scale_eur(
        header_lines,
        form,
        default_scale_eur=form.default_table_scale_eur,
        page_number=page.number,
    )
    year_words: list[tuple[int, Word, list[str]]] = []
    basis_words: list[tuple[str, Word]] = []
    header_markers: list[tuple[str, Word]] = []
    for hline in header_lines:
        kept_hw, sup_hw = _filter_superscripts_with_markers(hline.words)
        header_markers.extend(sup_hw)
        for w in kept_hw:
            yr_parsed = _parse_year_token_with_markers(w.text)
            if yr_parsed is not None:
                year_words.append((yr_parsed[0], w, yr_parsed[1]))
            elif _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                mk = _norm_fn_marker(w.text)
                if mk is not None:
                    header_markers.append((mk, w))
            else:
                b = _classify_basis_token(w.text, form)
                if b is not None:
                    basis_words.append((b, w))
    year_words.sort(key=lambda triple: triple[1].centre)
    if not year_words:
        return []

    col_meta: dict[str, tuple[int, str, bool]] = {}
    col_fn_markers: dict[str, list[str]] = {}
    anchors: list[_ColAnchor] = []
    for idx_y, (yr, yw, inline_mks) in enumerate(year_words):
        # Find closest basis word vertically above this year column; unlabelled stays unstated (actual in accounts)
        col_basis = "actual" if is_accounts else "unstated"
        col_inferred = False
        best_b_dist = 24.0
        for b, bw in basis_words:
            dist = abs(bw.centre - yw.centre)
            if dist < best_b_dist:
                best_b_dist = dist
                col_basis = b
                col_inferred = False
        key = f"{idx_y}:{yr}:{col_basis}"
        col_meta[key] = (yr, col_basis, col_inferred)
        col_fn_markers[key] = list(inline_mks)
        anchors.append(_ColAnchor(key, yw.x0 - 10.0, yw.x1 + 14.0, yw.centre))

    first_val_x = anchors[0].x0 - 25.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=50.0,
    )
    max_dist = max(24.0, col_spacing * 0.62)
    for mk, mw in header_markers:
        if mw.x0 >= first_val_x:
            ckey = _assign_word_to_anchor(mw, anchors, max_dist=max_dist)
            if ckey is not None:
                col_fn_markers.setdefault(ckey, []).append(mk)

    body_lines = lines[col_num_idx + 1 :]

    current_section: str | None = None
    in_section_wrap = False

    @dataclass
    class _MatRow:
        section: str | None
        y0: float
        name_parts: list[str]
        sup_markers: list[str]
        cells: dict[str, str]
        cell_sup_markers: dict[str, list[str]]

    rows: list[_MatRow] = []
    pending_names: list[tuple[float, str]] = []
    pending_sups: list[str] = []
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
        is_unnamed_row_name = bool(
            rows and not rows[-1].name_parts and 0.0 <= (rows[-1].y0 - line.y0) <= 6.0
        )
        if (
            _is_footer_line(line, form)
            or _is_footnote_line(line, form)
            or _is_standalone_footnote_marker_line(body_lines, body_idx, form) is not None
            or (
                not is_unnamed_row_name
                and _is_inline_numbered_footnote_start(
                    body_lines,
                    body_idx,
                    form,
                    allow_numbered_org_rows=True,
                    first_val_x=first_val_x,
                )
            )
        ):
            foot_start_idx = body_idx
            break
        kept_words, sup_markers = _filter_superscripts_with_markers(line.words)
        clean_words = _join_adjacent_numeric_words(kept_words)
        if not clean_words:
            continue
        full_text = _norm_ws(" ".join(w.text for w in clean_words))
        sec_full = _section_match(full_text, form)
        if sec_full is not None:
            if _section_line_has_numeric_values(
                clean_words,
                anchors,
                first_val_x=first_val_x,
                max_dist=max_dist,
                empty_markers=form.empty_markers,
            ):
                msg = (
                    f"Holdings overview {overview} on page {page.number} has numeric values "
                    f"on section heading line {full_text!r}."
                )
                raise ValueError(msg)
            current_section = sec_full
            in_section_wrap = True
            pending_names.clear()
            pending_sups.clear()
            continue
        if (
            in_section_wrap
            and not _LIST_PREFIX_RE.match(full_text)
            and not pending_names
            and (not rows or rows[-1].section != current_section)
            and any(tok in full_text.lower() for tok in form.section_wrap_hints)
            and not any(
                _assign_word_to_anchor(w, anchors, max_dist=max_dist) is not None
                for w in clean_words
                if w.x0 >= first_val_x
            )
        ):
            current_section = _clean_printed_name([current_section or "", full_text])
            continue
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_sups = [mk for mk, mw in sup_markers if mw.x0 < first_val_x]
        right_sups = [(mk, mw) for mk, mw in sup_markers if mw.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))
        if not right_words:
            if not left_text or _is_empty_section_placeholder(left_text, form):
                in_section_wrap = False
                pending_names.clear()
                pending_sups.clear()
                continue
            if (
                rows
                and rows[-1].section == current_section
                and not rows[-1].name_parts
                and 0.0 <= (rows[-1].y0 - line.y0) <= 6.0
                and not pending_names
                and not in_section_wrap
            ) or (
                rows
                and rows[-1].section == current_section
                and 0.0 <= (rows[-1].y0 - line.y0) <= 13.5
                and not pending_names
                and not in_section_wrap
            ):
                rows[-1].name_parts.append(left_text)
                rows[-1].sup_markers.extend(left_sups)
            elif not in_section_wrap:
                pending_names.append((line.y0, left_text))
                pending_sups.extend(left_sups)
            continue

        in_section_wrap = False
        cells: dict[str, str] = {}
        cell_sups: dict[str, list[str]] = {}
        _assign_row_cells_and_markers(
            right_words,
            right_sups,
            anchors,
            cells,
            cell_sups,
            max_dist=max_dist,
            empty_markers=form.empty_markers,
            page_number=page.number,
            overview=overview,
        )
        name_parts = [txt for _y, txt in pending_names]
        pending_names.clear()
        row_sups = [*pending_sups, *left_sups]
        pending_sups.clear()
        if left_text:
            name_parts.append(left_text)
        rows.append(
            _MatRow(
                section=current_section,
                y0=line.y0,
                name_parts=name_parts,
                sup_markers=row_sups,
                cells=cells,
                cell_sup_markers=cell_sups,
            )
        )

    page_footnotes = {
        **inline_footnotes,
        **_extract_page_footnotes(body_lines[foot_start_idx:], form),
    }
    facts: list[HoldingsFact] = []
    for row in rows:
        printed_name = _clean_printed_name(row.name_parts)
        parsed_cells: list[tuple[str, str, Decimal]] = []
        for key, raw_val in row.cells.items():
            val = _parse_cell_decimal(
                raw_val, form.empty_markers, page_number=page.number, overview=overview
            )
            if val is not None:
                parsed_cells.append((key, raw_val, val))
        if not printed_name:
            if parsed_cells:
                msg = (
                    f"Holdings overview {overview} on page {page.number} has a row with "
                    f"values ({row.cells}) but no organisation name attached."
                )
                raise ValueError(msg)
            continue
        row_fn_mks = [*row.sup_markers, *_extract_trailing_name_markers(row.name_parts)]
        for key, raw_val, val in parsed_cells:
            yr, basis, inferred = col_meta[key]
            fn_text = _resolve_footnotes(
                [
                    *_extract_cell_markers(raw_val),
                    *row.cell_sup_markers.get(key, ()),
                    *row_fn_mks,
                    *col_fn_markers.get(key, ()),
                ],
                page_footnotes,
                unresolved=unresolved,
            )
            facts.append(
                HoldingsFact(
                    printed_name=printed_name,
                    section=row.section,
                    fiscal_year=yr,
                    metric=metric,
                    basis=basis,
                    value=_scale_to_eur(val, scale_eur),
                    unit="EUR",
                    precision_eur=_precision_from_token(raw_val, scale_eur=scale_eur),
                    overview=overview,
                    page=page.number,
                    basis_inferred=inferred,
                    footnote=fn_text,
                )
            )
    return facts


def _find_subtable_heading(
    lines: Sequence[Line],
    *,
    prev_bound: int,
    col_line_idx: int,
    first_val_x: float,
    form: HoldingsOverviewForm,
    page_number: int,
) -> tuple[int, str, list[str]] | None:
    """Locate the organisation heading above a Layout 1 sub-table (numbered or unnumbered)."""
    # Pass 1: explicit list-prefixed heading (`1) Name`, `2.) Name`).
    for j in range(col_line_idx - 1, prev_bound - 1, -1):
        txt = _norm_ws(lines[j].text)
        if not txt or _is_footnote_line(lines[j], form):
            continue
        if _LIST_PREFIX_RE.match(txt):
            candidate = _clean_printed_name([txt])
            if candidate:
                return j, candidate, _extract_trailing_name_markers([txt])

    # Pass 2: fallback for unnumbered or dot-numbered headings (`2. Name`, `Name GmbH`).
    title_tokens = form.nr15_title_tokens + form.nr16_title_tokens
    for j in range(col_line_idx - 1, prev_bound - 1, -1):
        line = lines[j]
        txt = _norm_ws(line.text)
        if (
            not txt
            or not line.words
            or _is_footer_line(line, form)
            or _is_footnote_line(line, form)
            or _is_standalone_footnote_marker_line(lines, j, form) is not None
        ):
            continue
        low = txt.lower()
        if (
            any(tok in low for tok in form.statute_heading_tokens)
            or any(tok in low for tok in title_tokens)
            or _match_unit_scale_in_text(txt, form, page_number=page_number) is not None
            or _YEAR_RE.search(txt) is not None
            or _PURE_FOOTNOTE_MARKER_RE.fullmatch(txt) is not None
        ):
            continue
        # Skip multi-column header lines (starting in value columns or having wide column gaps)
        if line.words[0].x0 >= first_val_x:
            continue
        if any(line.words[k + 1].x0 - line.words[k].x1 > 18.0 for k in range(len(line.words) - 1)):
            continue
        tokens = re.findall(r"[A-Za-zÄÖÜäöüß-]+", txt)
        if not tokens:
            continue
        if all(_classify_basis_token(t, form) is not None for t in tokens):
            continue
        candidate = _clean_printed_name([txt], strip_dot_prefix=True)
        if candidate:
            return j, candidate, _extract_trailing_name_markers([txt])
    return None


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
                # If a superscript immediately trails a header word on the same line, anchor to that word
                prev_same = [w for w in non_marker_hw if -4.0 <= mw.x0 - w.x1 <= 12.0]
                target_x = max(prev_same, key=lambda w: w.x1).centre if prev_same else mw.centre
                raw_markers.append((mk, target_x))
        for idx_w, w in enumerate(kept_hw):
            if w.x0 < first_val_x:
                continue
            col_key = _closest_anchor_key(w.centre)
            if _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                # Ignore closing-parenthesis digits like `(Summe Spalte 2 bis / 8)` in column headers.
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


def _parse_nr15_subtables(
    page: Page,
    *,
    start_idx: int,
    document_kind: str,
    form: HoldingsOverviewForm,
    unresolved: set[str],
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
    """Parse Layout 1 per-organisation roll-forward sub-tables for § 6 Abs. 1 Nr. 15."""
    is_accounts = document_kind == "annual_accounts"
    lines = page.lines[start_idx:]
    facts: list[HoldingsFact] = []
    checks: list[HoldingsSumCheck] = []

    col_prefix = list(form.col_number_prefix)
    if not col_prefix or not form.nr15_subtable_cols:
        return facts, checks
    sub_starts: list[int] = []
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= max(5, len(col_prefix)) and tokens[: len(col_prefix)] == col_prefix:
            sub_starts.append(i)
    if not sub_starts:
        return facts, checks

    used_col_nos = {cno for cno, _role in form.nr15_subtable_cols}
    # Pre-locate anchors and headings for every sub-table so each body stops before the next heading
    sub_specs: list[
        tuple[
            int,
            list[_ColAnchor],
            list[_ColAnchor],
            float,
            float,
            tuple[int, str, list[str]] | None,
        ]
    ] = []
    for sub_idx, col_line_idx in enumerate(sub_starts):
        prev_bound = sub_starts[sub_idx - 1] + 1 if sub_idx > 0 else 0
        col_words = lines[col_line_idx].words
        col_by_no = {int(w.text): w for w in col_words if w.text.isdigit()}
        anchors = [
            _ColAnchor(
                role,
                col_by_no[cno].x0 - 20.0,
                col_by_no[cno].x1 + 25.0,
                col_by_no[cno].centre,
            )
            for cno, role in form.nr15_subtable_cols
            if cno in col_by_no
        ]
        ignored_anchors = [
            _ColAnchor(
                f"ignored:{cno}",
                w.x0 - 20.0,
                w.x1 + 25.0,
                w.centre,
            )
            for cno, w in col_by_no.items()
            if cno not in used_col_nos and cno > 1
        ]
        anchors.sort(key=lambda a: a.centre)
        first_val_x = anchors[0].centre - 35.0 if anchors else 150.0
        col_spacing = min(
            (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
            default=70.0,
        )
        max_dist = max(30.0, col_spacing * 0.58)
        heading = (
            _find_subtable_heading(
                lines,
                prev_bound=prev_bound,
                col_line_idx=col_line_idx,
                first_val_x=first_val_x,
                form=form,
                page_number=page.number,
            )
            if anchors
            else None
        )
        sub_specs.append((col_line_idx, anchors, ignored_anchors, first_val_x, max_dist, heading))

    parsed_subtables: list[
        tuple[
            str,
            list[str],
            int,
            dict[str, list[str]],
            dict[str, str],
            list[tuple[int, str, bool, dict[str, str], list[str], dict[str, list[str]]]],
        ]
    ] = []
    page_footnotes: dict[str, str] = {}

    for sub_idx, (
        col_line_idx,
        anchors,
        ignored_anchors,
        first_val_x,
        max_dist,
        heading,
    ) in enumerate(sub_specs):
        if not anchors:
            continue
        prev_bound = sub_starts[sub_idx - 1] + 1 if sub_idx > 0 else 0
        next_bound = sub_starts[sub_idx + 1] if sub_idx + 1 < len(sub_starts) else len(lines)
        if sub_idx + 1 < len(sub_specs) and sub_specs[sub_idx + 1][5] is not None:
            next_heading = sub_specs[sub_idx + 1][5]
            assert next_heading is not None
            next_bound = min(next_bound, next_heading[0])

        header_start = heading[0] if heading is not None else prev_bound
        header_lines = lines[header_start:col_line_idx]
        scale_eur = _detect_table_scale_eur(
            header_lines,
            form,
            default_scale_eur=form.default_table_scale_eur,
            page_number=page.number,
        )
        col_fn_markers = _collect_header_column_markers(
            header_lines,
            anchors,
            first_val_x=first_val_x,
            max_dist=max_dist,
            ignored_anchors=ignored_anchors,
        )
        sub_body = lines[col_line_idx + 1 : next_bound]

        parsed_rows: list[
            tuple[int, str, bool, dict[str, str], list[str], dict[str, list[str]]]
        ] = []
        foot_start_idx = len(sub_body)
        for body_idx, line in enumerate(sub_body):
            if (
                _is_footer_line(line, form)
                or _is_footnote_line(line, form)
                or _is_standalone_footnote_marker_line(sub_body, body_idx, form) is not None
                or _is_inline_numbered_footnote_start(
                    sub_body,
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
            left_text = _norm_ws(" ".join(w.text for w in left_words))
            if _LIST_PREFIX_RE.match(left_text):
                foot_start_idx = body_idx
                break
            if not right_words:
                continue
            yr_m = _YEAR_RE.search(left_text)
            if yr_m is None:
                if any(
                    re.search(r"\d", w.text) and not _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text)
                    for w in right_words
                ):
                    msg = (
                        f"Holdings overview nr15_loans on page {page.number} has a numeric "
                        f"sub-table row with no 4-digit fiscal year ({left_text!r})."
                    )
                    raise ValueError(msg)
                continue
            yr = int(yr_m.group(1))
            first_tok = left_words[0].text if left_words else ""
            classified = _classify_basis_token(first_tok, form)
            if classified is not None:
                basis = classified
            elif is_accounts:
                basis = "actual"
            else:
                basis = "unstated"
            inferred = False
            row_mks = [mk for mk, mw in sup_markers if mw.x0 < first_val_x]
            for w in left_words:
                if _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text):
                    mk = _norm_fn_marker(w.text)
                    if mk is not None:
                        row_mks.append(mk)
                else:
                    yr_star = _parse_year_token_with_markers(w.text)
                    if yr_star is not None:
                        row_mks.extend(yr_star[1])
            cells: dict[str, str] = {}
            cell_sups: dict[str, list[str]] = {}
            right_sups = [(mk, mw) for mk, mw in sup_markers if mw.x0 >= first_val_x]
            _assign_row_cells_and_markers(
                right_words,
                right_sups,
                anchors,
                cells,
                cell_sups,
                max_dist=max_dist,
                empty_markers=form.empty_markers,
                page_number=page.number,
                overview="nr15_loans",
                ignored_anchors=ignored_anchors,
            )
            parsed_rows.append((yr, basis, inferred, cells, row_mks, cell_sups))

        sub_footnotes = _extract_page_footnotes(sub_body[foot_start_idx:], form)
        page_footnotes.update(sub_footnotes)
        if heading is None:
            if parsed_rows:
                msg = (
                    f"Holdings overview nr15_loans on page {page.number} has a sub-table with "
                    "numeric rows but no organisation heading above it."
                )
                raise ValueError(msg)
            continue
        _h_idx, org_name, heading_mks = heading
        parsed_subtables.append(
            (org_name, heading_mks, scale_eur, col_fn_markers, sub_footnotes, parsed_rows)
        )

    for (
        org_name,
        heading_mks,
        scale_eur,
        col_fn_markers,
        sub_footnotes,
        parsed_rows,
    ) in parsed_subtables:
        effective_footnotes = {**page_footnotes, **sub_footnotes}
        for yr, basis, inferred, cells, row_mks, cell_sups in parsed_rows:
            opening_raw = cells.get("opening", "")
            borrowing_raw = cells.get("borrowing", "")
            repayment_raw = cells.get("repayment", "")
            closing_raw = cells.get("closing", "")
            opening = _parse_cell_decimal(
                opening_raw, form.empty_markers, page_number=page.number, overview="nr15_loans"
            )
            borrowing = _parse_cell_decimal(
                borrowing_raw, form.empty_markers, page_number=page.number, overview="nr15_loans"
            )
            repayment = _parse_cell_decimal(
                repayment_raw, form.empty_markers, page_number=page.number, overview="nr15_loans"
            )
            closing = _parse_cell_decimal(
                closing_raw, form.empty_markers, page_number=page.number, overview="nr15_loans"
            )

            metric_pairs = (
                ("loans_opening", "opening", opening, opening_raw),
                ("loans_borrowing", "borrowing", borrowing, borrowing_raw),
                ("loans_repayment", "repayment", repayment, repayment_raw),
                ("loans", "closing", closing, closing_raw),
            )
            for metric_name, role_key, val, raw_tok in metric_pairs:
                if val is None:
                    continue
                fn_text = _resolve_footnotes(
                    [
                        *_extract_cell_markers(raw_tok),
                        *cell_sups.get(role_key, ()),
                        *row_mks,
                        *col_fn_markers.get(role_key, ()),
                        *heading_mks,
                    ],
                    effective_footnotes,
                    unresolved=unresolved,
                )
                facts.append(
                    HoldingsFact(
                        printed_name=org_name,
                        section=None,
                        fiscal_year=yr,
                        metric=metric_name,
                        basis=basis,
                        value=_scale_to_eur(val, scale_eur),
                        unit="EUR",
                        precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                        overview="nr15_loans",
                        page=page.number,
                        basis_inferred=inferred,
                        footnote=fn_text,
                    )
                )

            if opening is not None and closing is not None:
                b_eur = _scale_to_eur(borrowing, scale_eur) if borrowing is not None else Decimal(0)
                r_eur = _scale_to_eur(repayment, scale_eur) if repayment is not None else Decimal(0)
                o_eur = _scale_to_eur(opening, scale_eur)
                c_eur = _scale_to_eur(closing, scale_eur)
                computed = o_eur + b_eur - r_eur
                diff = abs(c_eur - computed)
                tol = Decimal(scale_eur)
                status = "exact" if diff == 0 else ("rounding" if diff <= tol else "failed")
                checks.append(
                    HoldingsSumCheck(
                        overview="nr15_loans",
                        check_kind="loan_rollforward",
                        subject=f"{org_name}:{yr}",
                        fiscal_year=yr,
                        printed_value=c_eur,
                        computed_value=computed,
                        tolerance=tol,
                        status=status,
                        page=page.number,
                    )
                )
    return facts, checks


def _parse_nr16_subtables(
    page: Page,
    *,
    start_idx: int,
    document_kind: str,
    form: HoldingsOverviewForm,
    unresolved: set[str],
) -> list[HoldingsFact]:
    """Parse Layout 1 per-organisation sub-tables for § 6 Abs. 1 Nr. 16 (investments)."""
    is_accounts = document_kind == "annual_accounts"
    lines = page.lines[start_idx:]
    facts: list[HoldingsFact] = []
    col_prefix = list(form.col_number_prefix)
    if not col_prefix or not form.nr16_subtable_cols:
        return facts
    sub_starts: list[int] = []
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= max(6, len(col_prefix)) and tokens[: len(col_prefix)] == col_prefix:
            sub_starts.append(i)
    if not sub_starts:
        return facts

    used_col_nos = {cno for cno, _basis in form.nr16_subtable_cols}
    sub_specs: list[
        tuple[
            int,
            list[_ColAnchor],
            list[_ColAnchor],
            float,
            float,
            tuple[int, str, list[str]] | None,
        ]
    ] = []
    for sub_idx, col_line_idx in enumerate(sub_starts):
        prev_bound = sub_starts[sub_idx - 1] + 1 if sub_idx > 0 else 0
        col_words = lines[col_line_idx].words
        col_by_no = {int(w.text): w for w in col_words if w.text.isdigit()}
        anchors = [
            _ColAnchor(
                basis_name,
                col_by_no[cno].x0 - 20.0,
                col_by_no[cno].x1 + 20.0,
                col_by_no[cno].centre,
            )
            for cno, basis_name in form.nr16_subtable_cols
            if cno in col_by_no
        ]
        ignored_anchors = [
            _ColAnchor(
                f"ignored:{cno}",
                w.x0 - 20.0,
                w.x1 + 20.0,
                w.centre,
            )
            for cno, w in col_by_no.items()
            if cno not in used_col_nos and cno > 1
        ]
        anchors.sort(key=lambda a: a.centre)
        first_val_x = anchors[0].centre - 30.0 if anchors else 130.0
        col_spacing = min(
            (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
            default=60.0,
        )
        max_dist = max(25.0, col_spacing * 0.55)
        heading = (
            _find_subtable_heading(
                lines,
                prev_bound=prev_bound,
                col_line_idx=col_line_idx,
                first_val_x=first_val_x,
                form=form,
                page_number=page.number,
            )
            if anchors
            else None
        )
        sub_specs.append((col_line_idx, anchors, ignored_anchors, first_val_x, max_dist, heading))

    parsed_subtables: list[
        tuple[
            str,
            list[str],
            int,
            dict[str, bool],
            dict[str, list[str]],
            dict[str, str],
            list[tuple[int, dict[str, str], list[str], dict[str, list[str]]]],
        ]
    ] = []
    page_footnotes: dict[str, str] = {}

    for sub_idx, (
        col_line_idx,
        anchors,
        ignored_anchors,
        first_val_x,
        max_dist,
        heading,
    ) in enumerate(sub_specs):
        if not anchors:
            continue
        prev_bound = sub_starts[sub_idx - 1] + 1 if sub_idx > 0 else 0
        next_bound = sub_starts[sub_idx + 1] if sub_idx + 1 < len(sub_starts) else len(lines)
        if sub_idx + 1 < len(sub_specs) and sub_specs[sub_idx + 1][5] is not None:
            next_heading = sub_specs[sub_idx + 1][5]
            assert next_heading is not None
            next_bound = min(next_bound, next_heading[0])

        header_start = heading[0] if heading is not None else prev_bound
        header_lines = lines[header_start:col_line_idx]
        scale_eur = _detect_table_scale_eur(
            header_lines,
            form,
            default_scale_eur=form.default_table_scale_eur,
            page_number=page.number,
        )
        # LOW-5: basis_inferred is False only when the column header explicitly prints a matching basis token
        basis_printed: dict[str, bool] = {a.key: False for a in anchors}
        for hline in header_lines:
            for w in _filter_superscripts(hline.words):
                classified = _classify_basis_token(w.text, form)
                if classified is None:
                    continue
                assigned = _assign_word_to_anchor(w, anchors, max_dist=max(45.0, max_dist))
                if assigned == classified:
                    basis_printed[assigned] = True
        col_fn_markers = _collect_header_column_markers(
            header_lines,
            anchors,
            first_val_x=first_val_x,
            max_dist=max_dist,
            ignored_anchors=ignored_anchors,
        )

        sub_body = lines[col_line_idx + 1 : next_bound]
        parsed_rows: list[tuple[int, dict[str, str], list[str], dict[str, list[str]]]] = []
        foot_start_idx = len(sub_body)
        for body_idx, line in enumerate(sub_body):
            if (
                _is_footer_line(line, form)
                or _is_footnote_line(line, form)
                or _is_standalone_footnote_marker_line(sub_body, body_idx, form) is not None
                or _is_inline_numbered_footnote_start(
                    sub_body,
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
            left_text = _norm_ws(" ".join(w.text for w in left_words))
            if _LIST_PREFIX_RE.match(left_text):
                foot_start_idx = body_idx
                break
            year_text = " ".join(
                w.text for w in left_words if not _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text)
            )
            yr_parsed = _parse_year_token_with_markers(year_text)
            if yr_parsed is None:
                if any(
                    re.search(r"\d", w.text) and not _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text)
                    for w in right_words
                ):
                    msg = (
                        f"Holdings overview nr16_investments on page {page.number} has a numeric "
                        f"sub-table row with no 4-digit fiscal year ({left_text!r})."
                    )
                    raise ValueError(msg)
                continue
            yr, yr_mks = yr_parsed
            row_mks = [mk for mk, mw in sup_markers if mw.x0 < first_val_x]
            row_mks.extend(yr_mks)
            row_mks.extend(w.text for w in left_words if _PURE_FOOTNOTE_MARKER_RE.fullmatch(w.text))
            cells: dict[str, str] = {}
            cell_sups: dict[str, list[str]] = {}
            right_sups = [(mk, mw) for mk, mw in sup_markers if mw.x0 >= first_val_x]
            _assign_row_cells_and_markers(
                right_words,
                right_sups,
                anchors,
                cells,
                cell_sups,
                max_dist=max_dist,
                empty_markers=form.empty_markers,
                page_number=page.number,
                overview="nr16_investments",
                ignored_anchors=ignored_anchors,
            )
            parsed_rows.append((yr, cells, row_mks, cell_sups))

        sub_footnotes = _extract_page_footnotes(sub_body[foot_start_idx:], form)
        page_footnotes.update(sub_footnotes)
        if heading is None:
            if parsed_rows:
                msg = (
                    f"Holdings overview nr16_investments on page {page.number} has a sub-table "
                    "with numeric rows but no organisation heading above it."
                )
                raise ValueError(msg)
            continue
        _h_idx, org_name, heading_mks = heading
        parsed_subtables.append(
            (
                org_name,
                heading_mks,
                scale_eur,
                basis_printed,
                col_fn_markers,
                sub_footnotes,
                parsed_rows,
            )
        )

    for (
        org_name,
        heading_mks,
        scale_eur,
        basis_printed,
        col_fn_markers,
        sub_footnotes,
        parsed_rows,
    ) in parsed_subtables:
        effective_footnotes = {**page_footnotes, **sub_footnotes}
        for yr, cells, row_mks, cell_sups in parsed_rows:
            for basis in ("plan", "actual"):
                raw_tok = cells.get(basis, "")
                val = _parse_cell_decimal(
                    raw_tok,
                    form.empty_markers,
                    page_number=page.number,
                    overview="nr16_investments",
                )
                if val is None:
                    continue
                is_printed = basis_printed.get(basis, False)
                if is_accounts and basis == "actual":
                    fact_basis = "actual"
                    fact_inferred = False
                else:
                    fact_basis = basis
                    fact_inferred = not is_printed
                fn_text = _resolve_footnotes(
                    [
                        *_extract_cell_markers(raw_tok),
                        *cell_sups.get(basis, ()),
                        *row_mks,
                        *col_fn_markers.get(basis, ()),
                        *heading_mks,
                    ],
                    effective_footnotes,
                    unresolved=unresolved,
                )
                facts.append(
                    HoldingsFact(
                        printed_name=org_name,
                        section=None,
                        fiscal_year=yr,
                        metric="investments",
                        basis=fact_basis,
                        value=_scale_to_eur(val, scale_eur),
                        unit="EUR",
                        precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                        overview="nr16_investments",
                        page=page.number,
                        basis_inferred=fact_inferred,
                        footnote=fn_text,
                    )
                )
    return facts


def _parse_nr17(
    page: Page,
    *,
    start_idx: int,
    document_kind: str,
    document_year: int,
    form: HoldingsOverviewForm,
    unresolved: set[str],
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
    """Parse § 6 Abs. 1 Nr. 17 total debt (horizontal Layout 1 and transposed Layout 2)."""
    lines = page.lines[start_idx:]
    # Detect Layout 1 (horizontal: column-number line matching the form's prefix with >=14 columns)
    col_prefix = list(form.col_number_prefix)
    col_num_idx: int | None = None
    if col_prefix:
        for i, line in enumerate(lines):
            tokens = [w.text for w in line.words]
            if len(tokens) >= 14 and tokens[: len(col_prefix)] == col_prefix:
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
            unresolved=unresolved,
        )
    return _parse_nr17_transposed(
        page,
        lines=lines,
        document_kind=document_kind,
        document_year=document_year,
        form=form,
        unresolved=unresolved,
    )


def _sum_check_nr17(
    *,
    check_kind: str,
    fiscal_year: int,
    printed_eur: Decimal,
    terms_eur: Sequence[Decimal],
    page_number: int,
    scale_eur: int,
) -> HoldingsSumCheck:
    computed = sum(terms_eur, Decimal(0))
    # Each term printed to 2 decimal places at `scale_eur` can introduce ±(scale_eur / 200) rounding error
    step_tol = max(Decimal("1"), Decimal(scale_eur) / Decimal("200"))
    tol = Decimal(max(1, len(terms_eur))) * step_tol
    diff = abs(printed_eur - computed)
    if diff == 0:
        status = "exact"
    elif diff <= tol:
        status = "rounding"
    else:
        status = "failed"
    return HoldingsSumCheck(
        overview="nr17_total_debt",
        check_kind=check_kind,
        subject=f"{check_kind}:{fiscal_year}",
        fiscal_year=fiscal_year,
        printed_value=printed_eur,
        computed_value=computed,
        tolerance=tol,
        status=status,
        page=page_number,
    )


def _parse_nr17_horizontal(
    page: Page,
    *,
    lines: Sequence[Line],
    col_num_idx: int,
    document_kind: str,
    document_year: int,
    form: HoldingsOverviewForm,
    unresolved: set[str],
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
    """Parse horizontal Nr. 17 table (years as rows, columns 1..21)."""
    _ = document_year
    is_accounts = document_kind == "annual_accounts"
    header_lines = lines[:col_num_idx]
    scale_eur = _detect_table_scale_eur(
        header_lines,
        form,
        default_scale_eur=form.default_nr17_scale_eur,
        page_number=page.number,
    )
    col_words = lines[col_num_idx].words
    anchors = [
        _ColAnchor(w.text, w.x0 - 10.0, w.x1 + 18.0, w.centre)
        for w in col_words[1:]
        if w.text.isdigit()
    ]
    if len(anchors) < 13:
        return [], []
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
            empty_markers=form.empty_markers,
            page_number=page.number,
            overview="nr17_total_debt",
        )
        cells: dict[str, tuple[Decimal, str]] = {}
        for col_key, raw_tok in raw_cells.items():
            parsed = _parse_cell_decimal(
                raw_tok, form.empty_markers, page_number=page.number, overview="nr17_total_debt"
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
                f"Holdings overview nr17_total_debt on page {page.number} has a numeric row "
                f"({sorted(cells)}) with no fiscal year attached."
            )
            raise ValueError(msg)
        used_year_indices.add(best_idx)
        _y_ord, _yy, matched_yr, yr_mks = orphan_years[best_idx]
        rows_to_emit.append((row_ord, matched_yr, cells, [*val_mks, *yr_mks], cell_mks))

    rows_to_emit.sort(key=lambda item: item[0])

    page_footnotes = {
        **inline_footnotes,
        **_extract_page_footnotes(body_lines[foot_start_idx:], form),
    }
    facts: list[HoldingsFact] = []
    checks: list[HoldingsSumCheck] = []
    row_basis = "actual" if is_accounts else "unstated"
    for _row_ord, yr, cells, row_mks, cell_mks in rows_to_emit:
        # Nr. 17 year rows print no plan/actual label -> actual in annual_accounts, else unstated
        for col_int, metric_name in form.nr17_horizontal_metrics:
            col_no = str(col_int)
            if col_no in cells:
                val_dec, raw_tok = cells[col_no]
                fn_text = _resolve_footnotes(
                    [
                        *_extract_cell_markers(raw_tok),
                        *cell_mks.get(col_no, ()),
                        *row_mks,
                        *col_fn_markers.get(col_no, ()),
                    ],
                    page_footnotes,
                    unresolved=unresolved,
                )
                facts.append(
                    HoldingsFact(
                        printed_name="",
                        section=None,
                        fiscal_year=yr,
                        metric=metric_name,
                        basis=row_basis,
                        value=_scale_to_eur(val_dec, scale_eur),
                        unit="EUR",
                        precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                        overview="nr17_total_debt",
                        page=page.number,
                        is_municipality_total=True,
                        basis_inferred=False,
                        footnote=fn_text,
                    )
                )
        terms_i = [
            _scale_to_eur(cells[str(c)][0], scale_eur)
            for c in form.nr17_horizontal_total_i_cols
            if str(c) in cells
        ]
        tot_i_key = (
            str(form.nr17_horizontal_total_i_col)
            if form.nr17_horizontal_total_i_col is not None
            else None
        )
        if tot_i_key is not None and tot_i_key in cells and terms_i:
            checks.append(
                _sum_check_nr17(
                    check_kind="total_debt_i",
                    fiscal_year=yr,
                    printed_eur=_scale_to_eur(cells[tot_i_key][0], scale_eur),
                    terms_eur=terms_i,
                    page_number=page.number,
                    scale_eur=scale_eur,
                )
            )
        terms_ii_extra = [
            _scale_to_eur(cells[str(c)][0], scale_eur)
            for c in form.nr17_horizontal_total_ii_extra_cols
            if str(c) in cells
        ]
        tot_ii_key = (
            str(form.nr17_horizontal_total_ii_col)
            if form.nr17_horizontal_total_ii_col is not None
            else None
        )
        if tot_ii_key is not None and tot_ii_key in cells and (terms_i or terms_ii_extra):
            checks.append(
                _sum_check_nr17(
                    check_kind="total_debt_ii",
                    fiscal_year=yr,
                    printed_eur=_scale_to_eur(cells[tot_ii_key][0], scale_eur),
                    terms_eur=[*terms_i, *terms_ii_extra],
                    page_number=page.number,
                    scale_eur=scale_eur,
                )
            )
    return facts, checks


def _parse_nr17_transposed(
    page: Page,
    *,
    lines: Sequence[Line],
    document_kind: str,
    document_year: int,
    form: HoldingsOverviewForm,
    unresolved: set[str],
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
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
        return [], []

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

    # Extract numbered rows (1..18) sitting just left of a unit token from `form.unit_scale_tokens`.
    # Some PDFs put numbers on an adjacent line ±3pt from the row number/label!
    row_values: dict[int, dict[int, tuple[Decimal, str]]] = {}
    row_cell_markers: dict[int, dict[int, list[str]]] = {}
    row_scales: dict[int, int] = {}
    row_y: dict[int, float] = {}
    row_markers: dict[int, list[str]] = {}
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
            empty_markers=form.empty_markers,
            page_number=page.number,
            overview="nr17_total_debt",
        )
        vals: dict[int, tuple[Decimal, str]] = {}
        for col_key, raw_tok in raw_vals.items():
            parsed = _parse_cell_decimal(
                raw_tok, form.empty_markers, page_number=page.number, overview="nr17_total_debt"
            )
            if parsed is not None:
                vals[int(col_key)] = (parsed, raw_tok)
        cell_mks_by_yr: dict[int, list[str]] = {int(k): v for k, v in raw_cell_mks.items()}

        # Locate the row number right before a unit token declared on the state form (scan right-to-left
        # so digits inside a row description like `Zeilen 1 bis 7 13 Mio. EUR` never shadow row `13`).
        row_no: int | None = None
        non_monetary_row = False
        for idx_w in range(len(left_words) - 2, -1, -1):
            w = left_words[idx_w]
            next_tok = left_words[idx_w + 1].text
            if w.text.isdigit() and 1 <= int(w.text) <= 18 and not next_tok.isdigit():
                unit_slice = " ".join(lw.text for lw in left_words[idx_w + 1 : idx_w + 3])
                slice_scale = _match_unit_scale_in_text(unit_slice, form, page_number=page.number)
                if slice_scale is not None:
                    row_no = int(w.text)
                    row_scales[row_no] = slice_scale
                    break
                if re.search(
                    r"(?:eur|€|¬)\s*/\s*[a-zäöüß.]+|%|^(?:ew|einw\.?|anzahl)$", unit_slice.lower()
                ):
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
            # Check for an unknown monetary unit on the label side before reporting missing row number.
            _find_unit_scales_in_text(left_text, form, page_number=page.number)
            msg = (
                f"Holdings overview nr17_total_debt on page {page.number} has a transposed "
                f"numeric row ({left_text!r}) with no row number and unit."
            )
            raise ValueError(msg)
        elif left_mks and not right_words:
            pending_row_mks.extend(left_mks)

    # Attach orphan value lines (e.g. row 3 values 0.6pt above row 3 label) to nearest row number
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
                f"Holdings overview nr17_total_debt on page {page.number} has a numeric row "
                f"({sorted(ovals)}) with no category row attached."
            )
            raise ValueError(msg)
        row_values[best_r] = ovals
        row_cell_markers[best_r] = omks

    page_footnotes = {
        **inline_footnotes,
        **_extract_page_footnotes(body_lines[foot_start_idx:], form),
    }
    facts: list[HoldingsFact] = []
    checks: list[HoldingsSumCheck] = []
    default_scale = form.default_nr17_scale_eur
    col_basis = "actual" if is_accounts else "unstated"
    for yr, _yw, _mks in year_words:
        for rno, metric_name in form.nr17_transposed_metrics:
            if yr in row_values.get(rno, {}):
                val_dec, raw_tok = row_values[rno][yr]
                r_scale = row_scales.get(rno, default_scale)
                fn_text = _resolve_footnotes(
                    [
                        *_extract_cell_markers(raw_tok),
                        *row_cell_markers.get(rno, {}).get(yr, ()),
                        *row_markers.get(rno, ()),
                        *col_fn_markers.get(str(yr), ()),
                    ],
                    page_footnotes,
                    unresolved=unresolved,
                )
                facts.append(
                    HoldingsFact(
                        printed_name="",
                        section=None,
                        fiscal_year=yr,
                        metric=metric_name,
                        basis=col_basis,
                        value=_scale_to_eur(val_dec, r_scale),
                        unit="EUR",
                        precision_eur=_precision_from_token(raw_tok, scale_eur=r_scale),
                        overview="nr17_total_debt",
                        page=page.number,
                        is_municipality_total=True,
                        basis_inferred=False,
                        footnote=fn_text,
                    )
                )
        terms_i = [
            _scale_to_eur(row_values[r][yr][0], row_scales.get(r, default_scale))
            for r in form.nr17_transposed_total_i_rows
            if yr in row_values.get(r, {})
        ]
        tot_i_row = form.nr17_transposed_total_i_row
        if tot_i_row is not None and yr in row_values.get(tot_i_row, {}) and terms_i:
            tot_i_scale = row_scales.get(tot_i_row, default_scale)
            checks.append(
                _sum_check_nr17(
                    check_kind="total_debt_i",
                    fiscal_year=yr,
                    printed_eur=_scale_to_eur(row_values[tot_i_row][yr][0], tot_i_scale),
                    terms_eur=terms_i,
                    page_number=page.number,
                    scale_eur=tot_i_scale,
                )
            )
        terms_ii_extra = [
            _scale_to_eur(row_values[r][yr][0], row_scales.get(r, default_scale))
            for r in form.nr17_transposed_total_ii_extra_rows
            if yr in row_values.get(r, {})
        ]
        tot_ii_row = form.nr17_transposed_total_ii_row
        if (
            tot_ii_row is not None
            and yr in row_values.get(tot_ii_row, {})
            and (terms_i or terms_ii_extra)
        ):
            tot_ii_scale = row_scales.get(tot_ii_row, default_scale)
            checks.append(
                _sum_check_nr17(
                    check_kind="total_debt_ii",
                    fiscal_year=yr,
                    printed_eur=_scale_to_eur(row_values[tot_ii_row][yr][0], tot_ii_scale),
                    terms_eur=[*terms_i, *terms_ii_extra],
                    page_number=page.number,
                    scale_eur=tot_ii_scale,
                )
            )
    return facts, checks


def _is_raster_or_blank_page(page: Page, form: HoldingsOverviewForm) -> bool:
    """Return True when a page carries only a header/footer and no body text."""
    body_lines = [line for line in page.lines if not _is_footer_line(line, form)]
    return len(body_lines) == 0


def read_holdings_pages(
    pages: Iterable[Page],
    *,
    document_kind: str,
    document_year: int,
    profile: StateProfile,
) -> HoldingsReading:
    """Read statutory holdings overviews from positioned ``Page`` objects."""
    form = profile.holdings_overview_form
    if form is None:
        msg = (
            f"State profile {profile.code!r} declares no holdings_overview_form; "
            "configure HoldingsOverviewForm before reading holdings overviews."
        )
        raise ValueError(msg)
    if not form.legal_reference.strip():
        msg = f"State profile {profile.code!r} holdings_overview_form must set legal_reference."
        raise ValueError(msg)
    page_list = list(pages)
    facts: list[HoldingsFact] = []
    checks: list[HoldingsSumCheck] = []
    skipped: list[tuple[int, str]] = []
    matched_overview_pages: list[tuple[int, str]] = []

    for page in page_list:
        overview, start_idx, is_explicit_heading = _detect_overview_kind(page, form)
        if overview is None:
            continue
        p_facts: list[HoldingsFact] = []
        p_checks: list[HoldingsSumCheck] = []
        unresolved: set[str] = set()
        if overview in ("nr13_overview", "annex44_overview"):
            p_facts, p_checks = _parse_nr13_or_annex44(
                page,
                overview=overview,
                start_idx=start_idx,
                document_kind=document_kind,
                document_year=document_year,
                form=form,
                unresolved=unresolved,
            )
        elif overview == "nr14_financial_position":
            p_facts = _parse_nr14(
                page,
                start_idx=start_idx,
                document_kind=document_kind,
                document_year=document_year,
                form=form,
                unresolved=unresolved,
            )
        elif overview == "nr15_loans":
            p_facts = _parse_nr15_or_nr16_matrix(
                page,
                overview="nr15_loans",
                metric="loans",
                start_idx=start_idx,
                document_kind=document_kind,
                document_year=document_year,
                form=form,
                unresolved=unresolved,
            )
            if not p_facts:
                p_facts, p_checks = _parse_nr15_subtables(
                    page,
                    start_idx=start_idx,
                    document_kind=document_kind,
                    form=form,
                    unresolved=unresolved,
                )
        elif overview == "nr16_investments":
            p_facts = _parse_nr15_or_nr16_matrix(
                page,
                overview="nr16_investments",
                metric="investments",
                start_idx=start_idx,
                document_kind=document_kind,
                document_year=document_year,
                form=form,
                unresolved=unresolved,
            )
            if not p_facts:
                p_facts = _parse_nr16_subtables(
                    page,
                    start_idx=start_idx,
                    document_kind=document_kind,
                    form=form,
                    unresolved=unresolved,
                )
        elif overview == "nr17_total_debt":
            p_facts, p_checks = _parse_nr17(
                page,
                start_idx=start_idx,
                document_kind=document_kind,
                document_year=document_year,
                form=form,
                unresolved=unresolved,
            )
        if p_facts or p_checks:
            matched_overview_pages.append((page.number, overview))
            facts.extend(p_facts)
            checks.extend(p_checks)
            for mk in sorted(unresolved):
                skipped.append(
                    (
                        page.number,
                        f"holdings overview {overview} footnote marker {mk!r} on page "
                        f"{page.number} has no footnote text",
                    )
                )
        else:
            kind_label = "heading" if is_explicit_heading else "continuation title"
            skipped.append(
                (
                    page.number,
                    f"holdings overview {overview} {kind_label} found on page {page.number} "
                    "but table yielded no facts",
                )
            )

    # Detect raster-scanned holdings overview pages sitting adjacent to or between matched pages,
    # or report raster/undecodable pages explicitly when zero overview pages matched at all.
    if matched_overview_pages:
        first_p = matched_overview_pages[0][0]
        last_p = matched_overview_pages[-1][0]
        matched_set = {pno for pno, _ in matched_overview_pages}
        pages_by_no = {p.number: p for p in page_list}
        has_nr13 = any(ov == "nr13_overview" for _, ov in matched_overview_pages)
        has_nr17 = any(ov == "nr17_total_debt" for _, ov in matched_overview_pages)
        # Annual accounts carry one statutory overview (Annex 4.4); once read in full,
        # following raster pages (such as a scanned asset schedule) are not missing overviews.
        is_annex44_only_accounts = document_kind == "annual_accounts" and all(
            ov == "annex44_overview" for _, ov in matched_overview_pages
        )

        raster_pages: set[int] = set()
        for page in page_list:
            if (
                page.number not in matched_set
                and first_p < page.number < last_p
                and _is_raster_or_blank_page(page, form)
            ):
                raster_pages.add(page.number)
        if not is_annex44_only_accounts and not has_nr13:
            pno = first_p - 1
            while pno in pages_by_no and pno not in matched_set:
                if not _is_raster_or_blank_page(pages_by_no[pno], form):
                    break
                raster_pages.add(pno)
                pno -= 1
        if not is_annex44_only_accounts and not has_nr17:
            pno = last_p + 1
            while pno in pages_by_no and pno not in matched_set:
                if not _is_raster_or_blank_page(pages_by_no[pno], form):
                    break
                raster_pages.add(pno)
                pno += 1
        for pno in sorted(raster_pages):
            skipped.append((pno, "holdings overview page has no readable text layer (raster scan)"))
    else:
        for page in page_list:
            if _is_raster_or_blank_page(page, form):
                skipped.append(
                    (
                        page.number,
                        "no readable holdings overview found; page has no readable text layer (raster scan)",
                    )
                )
            elif page.unknown >= 10:
                skipped.append(
                    (
                        page.number,
                        "no readable holdings overview found; page contains undecodable font glyphs",
                    )
                )

    return HoldingsReading(
        document_kind=document_kind,
        document_year=document_year,
        facts=tuple(facts),
        sum_checks=tuple(checks),
        skipped=tuple(skipped),
        pages=len(page_list),
    )


def read_holdings_overviews(
    path: Path,
    *,
    document_kind: str,
    document_year: int,
    state: str,
) -> HoldingsReading:
    """Read statutory holdings overviews from a PDF file using ``state``'s profile."""
    profile = get_state_profile(state)
    form = profile.holdings_overview_form
    if form is None:
        msg = (
            f"State profile {profile.code!r} declares no holdings_overview_form; "
            "configure HoldingsOverviewForm before reading holdings overviews."
        )
        raise ValueError(msg)
    if not form.legal_reference.strip():
        msg = f"State profile {profile.code!r} holdings_overview_form must set legal_reference."
        raise ValueError(msg)

    tokens = (
        form.nr13_heading_tokens
        + form.nr14_heading_tokens
        + form.nr15_heading_tokens
        + form.nr16_heading_tokens
        + form.nr17_heading_tokens
        + form.annex44_heading_tokens
        + form.nr14_title_tokens
        + form.nr15_title_tokens
        + form.nr16_title_tokens
        + form.nr17_title_tokens
    )
    total_pages, candidate_pages, unreadable_pages = scan_pages_matching_tokens(
        path, tokens, neighbor_radius=1
    )
    if not candidate_pages:
        return HoldingsReading(
            document_kind=document_kind,
            document_year=document_year,
            facts=(),
            sum_checks=(),
            skipped=tuple(unreadable_pages),
            pages=total_pages,
        )
    # Extend candidate pages across consecutive unreadable (raster) pages adjacent to matches
    # so multi-page raster gaps behind or before matched overviews are inspected by read_holdings_pages.
    unreadable_set = {pno for pno, _reason in unreadable_pages}
    expanded: set[int] = set(candidate_pages)
    frontier = list(candidate_pages)
    while frontier:
        cur_p = frontier.pop()
        for adj in (cur_p - 1, cur_p + 1):
            if adj in unreadable_set and adj not in expanded:
                expanded.add(adj)
                frontier.append(adj)
    reading = read_holdings_pages(
        read_pages(path, sorted(expanded)),
        document_kind=document_kind,
        document_year=document_year,
        profile=profile,
    )
    if not reading.facts and not reading.sum_checks and unreadable_pages:
        seen = {pno for pno, _ in reading.skipped}
        merged = tuple(
            sorted(
                (
                    *reading.skipped,
                    *(
                        (pno, f"no readable holdings overview found; {reason}")
                        for pno, reason in unreadable_pages
                        if pno not in seen
                    ),
                ),
                key=lambda item: item[0],
            )
        )
        return replace(reading, skipped=merged, pages=total_pages)
    return replace(reading, pages=total_pages)
