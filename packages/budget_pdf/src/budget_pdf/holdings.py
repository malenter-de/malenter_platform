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
from collections.abc import Iterable, Sequence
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
_LIST_PREFIX_RE = re.compile(r"^\d+\.?\)\s*")
_ROW_NUM_PREFIX_RE = re.compile(r"^(\d{1,2})\.$")
_FOOTNOTE_LINE_RE = re.compile(r"^(?:\*+|\d+\))\s+\S")
_TRAILING_FOOTNOTE_RE = re.compile(r"(?:\s*\d+\)|\s*\*+)+$")
_PAGE_NUMBER_ONLY_RE = re.compile(r"^(?:\d{1,3}\s*/\s*\d{1,3}|\d{1,3})$")
_NUMERIC_TOKEN_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?%?$")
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


def _clean_printed_name(parts: Sequence[str]) -> str:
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
    cleaned = _LIST_PREFIX_RE.sub("", joined)
    cleaned = _TRAILING_FOOTNOTE_RE.sub("", cleaned)
    # Strip trailing unspaced footnote markers such as `GmbH**` or `waltung*`
    cleaned = re.sub(r"\*+$", "", cleaned)
    return _norm_ws(cleaned)


def _filter_superscripts(words: Sequence[Word]) -> list[Word]:
    """Drop tiny raised footnote markers (e.g. superscript ``1``/``2``) from a line."""
    if len(words) < 2:
        return list(words)
    heights = [w.y1 - w.y0 for w in words if (w.y1 - w.y0) > 0]
    if not heights:
        return list(words)
    med_h = median(heights)
    base_y = median([w.y0 for w in words])
    out: list[Word] = []
    for w in words:
        h = w.y1 - w.y0
        is_small = h < 0.78 * med_h
        is_raised = w.y0 > base_y + 1.4
        if is_small and is_raised and re.fullmatch(r"[\d*)\]]+", w.text):
            continue
        out.append(w)
    return out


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
    token = token.lstrip("*").rstrip("*")
    token = re.sub(r"\d+\)$", "", token).strip()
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


def _is_footer_line(line: Line, form: HoldingsOverviewForm) -> bool:
    text = _norm_ws(line.text)
    if not text:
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
    if any(low.startswith(prefix) for prefix in form.memo_prefixes):
        return True
    if _FOOTNOTE_LINE_RE.match(text):
        # Distinguish footnote text (`1) Zahlen gem. ...`) from numbered org rows (`1) Musterbetrieb`)
        return any(hint in low for hint in form.footnote_hints)
    return any(
        bool(re.match(rf"^\d+\s+{re.escape(prefix)}\b", low))
        for prefix in form.footnote_number_prefixes
    )


def _find_unit_scales_in_text(text: str, form: HoldingsOverviewForm) -> list[tuple[str, int]]:
    """Return every distinct ``(token, scale_eur)`` matched in ``text``, masking longer matches first."""
    low = _norm_ws(text).lower()
    if not low:
        return []
    # Strip per-capita ratios (e.g. `EUR/Ew`, `€/Einw.`) so they do not conflict with table totals.
    remaining = re.sub(r"(?:eur|€)\s*/\s*[a-zäöüß.]+", " ", low)
    found: list[tuple[str, int]] = []
    seen_scales: set[int] = set()
    for token, scale_eur in form.unit_scale_tokens:
        pat = rf"(?:^|[^a-zäöüß])({re.escape(token)})(?:$|[^a-zäöüß])"
        if re.search(pat, remaining):
            remaining = re.sub(pat, " ", remaining)
            if scale_eur not in seen_scales:
                seen_scales.add(scale_eur)
                found.append((token, scale_eur))
    return found


def _match_unit_scale_in_text(text: str, form: HoldingsOverviewForm) -> int | None:
    """Return the euro multiplier printed in ``text`` according to ``form.unit_scale_tokens``."""
    low = _norm_ws(text).lower()
    if not low:
        return None
    for token, scale_eur in form.unit_scale_tokens:
        pat = rf"(?:^|[^a-zäöüß]){re.escape(token)}(?:$|[^a-zäöüß])"
        if re.search(pat, low):
            return scale_eur
    return None


def _detect_table_scale_eur(
    lines: Sequence[Line],
    form: HoldingsOverviewForm,
    *,
    default_scale_eur: int,
    page_number: int,
) -> int:
    """Read the printed monetary unit scale from table header ``lines``; refuse mixed units."""
    header_text = " ".join(_norm_ws(line.text) for line in lines)
    matches = _find_unit_scales_in_text(header_text, form)
    if len(matches) > 1:
        desc = ", ".join(f"{tok!r} ({scale} EUR)" for tok, scale in matches)
        msg = (
            f"Holdings overview table on page {page_number} mixes conflicting monetary "
            f"units in its header ({desc}); cannot scale columns under one unit."
        )
        raise ValueError(msg)
    return matches[0][1] if matches else default_scale_eur


def _default_unlabelled_basis(
    fiscal_year: int,
    document_year: int,
    form: HoldingsOverviewForm,
) -> str:
    """Return ``actual`` or ``plan`` for a year column without an explicit basis header."""
    if (
        form.unlabelled_actual_lag_years is not None
        and fiscal_year <= document_year - form.unlabelled_actual_lag_years
    ):
        return "actual"
    return "plan"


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

    # Continuation pages (e.g. single-organisation Nr. 14/15/16 pages without repeated § header)
    if any(tok in top_text for tok in form.nr14_title_tokens):
        return "nr14_financial_position", 0, False
    if any(tok in top_text for tok in form.nr15_title_tokens):
        return "nr15_loans", 0, False
    if any(tok in top_text for tok in form.nr16_title_tokens):
        return "nr16_investments", 0, False
    if any(tok in top_text for tok in form.nr17_title_tokens):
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


def _parse_nr13_or_annex44(
    page: Page,
    *,
    overview: str,
    start_idx: int,
    document_kind: str,
    document_year: int,
    form: HoldingsOverviewForm,
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
    """Parse § 6 Abs. 1 Nr. 13 or Annex 4.4 holdings overview table."""
    lines = page.lines[start_idx:]
    col_prefix = list(form.col_number_prefix)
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

    # Locate payment year columns strictly from 4-digit year headers (handles 3 or 4 years)
    year_words: list[tuple[int, Word]] = []
    jahr_col_word: Word | None = None
    result_val_col_word: Word | None = None
    year_header_tokens = set(form.annex44_year_header_tokens)
    for hline in header_lines:
        clean_words = _filter_superscripts(hline.words)
        for w in clean_words:
            if _EXACT_YEAR_RE.fullmatch(w.text) and w.x0 > last_fixed_x + 5.0:
                year_words.append((int(w.text), w))
            elif w.text.lower() in year_header_tokens and w.x0 > last_fixed_x + 40.0:
                jahr_col_word = w
    year_words.sort(key=lambda pair: pair[1].centre)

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
    for yr, yw in year_words:
        anchors.append(_ColAnchor(f"pay:{yr}", yw.x0 - 8.0, yw.x1 + 14.0, yw.centre))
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

    buckets: list[_RowBucket] = []
    pending_name_lines: list[tuple[float, str]] = []

    for line in body_lines:
        if _is_footer_line(line, form) or _is_footnote_line(line, form):
            break
        clean_words = _join_adjacent_numeric_words(_filter_superscripts(line.words))
        if not clean_words:
            continue
        full_text = _norm_ws(" ".join(w.text for w in clean_words))
        sec = _section_match(full_text, form)
        if sec is not None:
            current_section = sec
            in_section_wrap = True
            pending_name_lines.clear()
            continue
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))

        if not right_words:
            if not left_text or _is_empty_section_placeholder(left_text, form):
                in_section_wrap = False
                pending_name_lines.clear()
                continue
            # Check if this is a wrapped continuation of a section heading (before any org starts)
            if (
                in_section_wrap
                and not _LIST_PREFIX_RE.match(left_text)
                and not pending_name_lines
                and (not buckets or buckets[-1].section != current_section)
            ):
                # Multi-line section header like `IV. Kommunalunternehmen nach` / `§ 106 a GO`
                # Distinguish from unnumbered org name right below a value row
                if any(tok in left_text.lower() for tok in form.section_wrap_hints):
                    current_section = _clean_printed_name([current_section or "", left_text])
                    continue
                in_section_wrap = False

            # If the immediately preceding value row has no name yet and this name line sits
            # at most a fraction of a line below it (e.g. a raised footnote digit lifted the
            # value line slightly above `1) Musterbetrieb`), attach it unconditionally.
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
            else:
                pending_name_lines.append((line.y0, left_text))
            continue

        # Line has value cells on the right
        in_section_wrap = False
        cells: dict[str, str] = {}
        for w in right_words:
            col_key = _assign_word_to_anchor(w, anchors, max_dist=max_dist)
            if col_key is not None and col_key not in cells:
                cells[col_key] = w.text

        name_parts = [txt for _y, txt in pending_name_lines]
        pending_name_lines.clear()
        if left_text:
            name_parts.append(left_text)
        buckets.append(
            _RowBucket(section=current_section, y0=line.y0, cells=cells, name_parts=name_parts)
        )

    facts: list[HoldingsFact] = []
    checks: list[HoldingsSumCheck] = []
    is_accounts = document_kind == "annual_accounts" or overview == "annex44_overview"
    cap_basis = "actual" if is_accounts else "plan"
    cap_inferred = not is_accounts

    for bucket in buckets:
        printed_name = _clean_printed_name(bucket.name_parts)
        has_any_numeric = any(
            _parse_german_decimal(raw_v, form.empty_markers) is not None
            for k, raw_v in bucket.cells.items()
            if k != "result_year"
        )
        if not printed_name:
            if has_any_numeric:
                msg = (
                    f"Holdings overview {overview} on page {page.number} has a row with "
                    f"values ({bucket.cells}) but no organisation name attached."
                )
                raise ValueError(msg)
            continue

        cap_raw = bucket.cells.get("capital", "")
        hcap_raw = bucket.cells.get("holder_capital", "")
        cap_val = _parse_german_decimal(cap_raw, form.empty_markers)
        hcap_val = _parse_german_decimal(hcap_raw, form.empty_markers)
        pct_raw = bucket.cells.get("share_pct", "")
        pct_val = _parse_german_decimal(pct_raw, form.empty_markers)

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
            pay_val = _parse_german_decimal(raw_val, form.empty_markers)
            if pay_val is None:
                continue
            pay_inferred = not is_accounts
            pay_basis = (
                "actual" if is_accounts else _default_unlabelled_basis(yr, document_year, form)
            )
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
                )
            )

        if overview == "annex44_overview":
            raw_res_yr = bucket.cells.get("result_year", "")
            raw_res_val = bucket.cells.get("result_val", "")
            if _EXACT_YEAR_RE.fullmatch(raw_res_yr.strip()):
                res_val = _parse_german_decimal(raw_res_val, form.empty_markers)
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
                        )
                    )

    return facts, checks


def _parse_nr14(
    page: Page,
    *,
    start_idx: int,
    document_year: int,
    form: HoldingsOverviewForm,
) -> list[HoldingsFact]:
    """Parse § 6 Abs. 1 Nr. 14 financial position (both single-org and matrix layouts)."""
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
    lfd_unit_scale = _match_unit_scale_in_text(lfd_line.text, form)
    is_single_org = lfd_unit_scale is not None and len(lfd_words) <= 4

    org_anchors: list[_ColAnchor] = []
    if is_single_org:
        # Find organisation heading above the financial position title
        org_name = ""
        for hline in lines[:lfd_idx]:
            txt = _norm_ws(hline.text)
            low = txt.lower()
            if (
                not txt
                or any(tok in low for tok in form.statute_heading_tokens)
                or any(tok in low for tok in form.nr14_title_tokens)
                or any(tok in low for tok in form.nr14_header_skip_tokens)
                or _match_unit_scale_in_text(txt, form) is not None
            ):
                continue
            org_name = _clean_printed_name([txt])
            break
        if not org_name:
            return []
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
            if _match_unit_scale_in_text(lines[i].text, form) is not None or any(
                tok in low for tok in form.nr14_title_tokens
            ):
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
        col_words: list[tuple[int, Word]] = []
        for row_ord, hline in enumerate(header_band):
            for w in _filter_superscripts(hline.words):
                if w.x0 <= lfd_right + 160.0:
                    continue
                if re.fullmatch(r"(?:\d+\)|\*+)", w.text):
                    continue
                col_words.append((row_ord, w))
        if not col_words:
            return []
        # Group header words into vertical column bands by strict horizontal overlap
        # across rows; two words on the same visual row merge only when they form one
        # multi-word cell (e.g. `Nord GmbH`, `Werke GmbH`) rather than two adjacent columns.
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
                    # Same-line multi-word label: small space (<= 6pt), distinct words, fits one column
                    if (
                        0.0 <= gap <= 6.0
                        and w.text.lower() != prev_same.text.lower()
                        and combined_width <= 58.0
                    ):
                        cl.append(item)
                        placed = True
                        break
                    continue
                # Different visual row: require genuine horizontal overlap
                if w.x0 < cl_x1 - 0.5 and w.x1 > cl_x0 + 0.5:
                    cl.append(item)
                    placed = True
                    break
            if not placed:
                clusters.append([item])
        for cl in clusters:
            cl.sort(key=lambda item: (item[0], item[1].x0))
            # Re-group per visual row inside the cluster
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
        org_anchors.sort(key=lambda a: a.centre)
        if not org_anchors:
            return []
        body_start = first_row_idx
        label_max_x = org_anchors[0].x0 - 10.0

    col_spacing = min(
        (org_anchors[i + 1].centre - org_anchors[i].centre for i in range(len(org_anchors) - 1)),
        default=60.0,
    )
    max_dist = max(28.0, col_spacing * 0.58)

    # Group body lines around numbered rows (`1.`, `2.`, ..., `16.`)
    @dataclass
    class _Nr14Row:
        row_no: int
        y0: float
        label_parts: list[str]
        values: dict[str, str]

    rows: list[_Nr14Row] = []
    pending_labels: list[tuple[float, str]] = []
    for line in lines[body_start:]:
        if _is_footer_line(line, form) or _is_footnote_line(line, form):
            break
        clean_words = _join_adjacent_numeric_words(_filter_superscripts(line.words))
        if not clean_words:
            continue
        first_m = _ROW_NUM_PREFIX_RE.fullmatch(clean_words[0].text)
        if first_m is not None and clean_words[0].x0 < 120.0:
            row_no = int(first_m.group(1))
            rest = clean_words[1:]
            label_words = [
                w for w in rest if w.x0 < label_max_x and not re.fullmatch(r"\d+\)", w.text)
            ]
            val_words = [w for w in rest if w.x0 >= label_max_x]
            vals: dict[str, str] = {}
            for w in val_words:
                col_key = _assign_word_to_anchor(w, org_anchors, max_dist=max_dist)
                if col_key is not None and col_key not in vals:
                    vals[col_key] = w.text
            parts = [txt for _y, txt in pending_labels]
            pending_labels.clear()
            if label_words:
                parts.append(" ".join(w.text for w in label_words))
            rows.append(_Nr14Row(row_no=row_no, y0=line.y0, label_parts=parts, values=vals))
        else:
            label_words = [w for w in clean_words if w.x0 < label_max_x]
            val_words = [w for w in clean_words if w.x0 >= label_max_x]
            label_txt = _norm_ws(" ".join(w.text for w in label_words))
            if rows and 0.0 <= (rows[-1].y0 - line.y0) <= 13.0:
                if label_txt:
                    rows[-1].label_parts.append(label_txt)
                for w in val_words:
                    col_key = _assign_word_to_anchor(w, org_anchors, max_dist=max_dist)
                    if col_key is not None and col_key not in rows[-1].values:
                        rows[-1].values[col_key] = w.text
            elif label_txt:
                pending_labels.append((line.y0, label_txt))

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
            continue
        year = int(yr_m.group(1))
        fiscal_year = year - 1 if year_role == "opening_prev_year" else year
        if metric == "result":
            basis = "plan"
            inferred = False
        else:
            basis = _default_unlabelled_basis(fiscal_year, document_year, form)
            inferred = True

        for org_name, raw_val in row.values.items():
            parsed = _parse_german_decimal(raw_val, form.empty_markers)
            if parsed is None:
                continue
            signed = -abs(parsed) if sign < 0 else parsed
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
            )
            if metric == "result":
                rkey = (org_name, fiscal_year)
                prev = result_candidates.get(rkey)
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
    document_year: int,
    form: HoldingsOverviewForm,
) -> list[HoldingsFact]:
    """Parse Layout 2 matrix for § 6 Abs. 1 Nr. 15 (loans) or Nr. 16 (investments)."""
    lines = page.lines[start_idx:]
    col_prefix = list(form.col_number_prefix)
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
    year_words: list[tuple[int, Word]] = []
    basis_words: list[tuple[str, Word]] = []
    for hline in header_lines:
        for w in _filter_superscripts(hline.words):
            if _EXACT_YEAR_RE.fullmatch(w.text):
                year_words.append((int(w.text), w))
            else:
                b = _classify_basis_token(w.text, form)
                if b is not None:
                    basis_words.append((b, w))
    year_words.sort(key=lambda pair: pair[1].centre)
    if not year_words:
        return []

    col_meta: dict[str, tuple[int, str, bool]] = {}
    anchors: list[_ColAnchor] = []
    for yr, yw in year_words:
        # Find closest basis word vertically above this year column
        col_basis = _default_unlabelled_basis(yr, document_year, form)
        col_inferred = True
        best_b_dist = 24.0
        for b, bw in basis_words:
            dist = abs(bw.centre - yw.centre)
            if dist < best_b_dist:
                best_b_dist = dist
                col_basis = b
                col_inferred = False
        key = f"{yr}:{col_basis}"
        col_meta[key] = (yr, col_basis, col_inferred)
        anchors.append(_ColAnchor(key, yw.x0 - 10.0, yw.x1 + 14.0, yw.centre))

    first_val_x = anchors[0].x0 - 25.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=50.0,
    )
    max_dist = max(24.0, col_spacing * 0.62)

    current_section: str | None = None
    in_section_wrap = False

    @dataclass
    class _MatRow:
        section: str | None
        y0: float
        name_parts: list[str]
        cells: dict[str, str]

    rows: list[_MatRow] = []
    pending_names: list[tuple[float, str]] = []

    for line in lines[col_num_idx + 1 :]:
        if _is_footer_line(line, form) or _is_footnote_line(line, form):
            break
        clean_words = _join_adjacent_numeric_words(_filter_superscripts(line.words))
        if not clean_words:
            continue
        full_text = _norm_ws(" ".join(w.text for w in clean_words))
        sec_full = _section_match(full_text, form)
        if sec_full is not None:
            current_section = sec_full
            in_section_wrap = True
            pending_names.clear()
            continue
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        left_text = _norm_ws(" ".join(w.text for w in left_words))
        if not right_words:
            if not left_text or _is_empty_section_placeholder(left_text, form):
                in_section_wrap = False
                pending_names.clear()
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
            elif not in_section_wrap:
                pending_names.append((line.y0, left_text))
            continue

        in_section_wrap = False
        cells: dict[str, str] = {}
        for w in right_words:
            col_key = _assign_word_to_anchor(w, anchors, max_dist=max_dist)
            if col_key is not None and col_key not in cells:
                cells[col_key] = w.text
        name_parts = [txt for _y, txt in pending_names]
        pending_names.clear()
        if left_text:
            name_parts.append(left_text)
        rows.append(
            _MatRow(section=current_section, y0=line.y0, name_parts=name_parts, cells=cells)
        )

    facts: list[HoldingsFact] = []
    for row in rows:
        printed_name = _clean_printed_name(row.name_parts)
        has_any_numeric = any(
            _parse_german_decimal(raw_v, form.empty_markers) is not None
            for raw_v in row.cells.values()
        )
        if not printed_name:
            if has_any_numeric:
                msg = (
                    f"Holdings overview {overview} on page {page.number} has a row with "
                    f"values ({row.cells}) but no organisation name attached."
                )
                raise ValueError(msg)
            continue
        for key, raw_val in row.cells.items():
            val = _parse_german_decimal(raw_val, form.empty_markers)
            if val is None:
                continue
            yr, basis, inferred = col_meta[key]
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
                )
            )
    return facts


def _parse_nr15_subtables(
    page: Page,
    *,
    start_idx: int,
    form: HoldingsOverviewForm,
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
    """Parse Layout 1 per-organisation roll-forward sub-tables for § 6 Abs. 1 Nr. 15."""
    lines = page.lines[start_idx:]
    facts: list[HoldingsFact] = []
    checks: list[HoldingsSumCheck] = []

    # Locate every column-number line matching the form's prefix on the page (up to 2 sub-tables per page)
    col_prefix = list(form.col_number_prefix)
    sub_starts: list[int] = []
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= max(5, len(col_prefix)) and tokens[: len(col_prefix)] == col_prefix:
            sub_starts.append(i)

    for sub_idx, col_line_idx in enumerate(sub_starts):
        prev_bound = sub_starts[sub_idx - 1] + 1 if sub_idx > 0 else 0
        next_bound = sub_starts[sub_idx + 1] if sub_idx + 1 < len(sub_starts) else len(lines)
        # Find organisation name heading above this sub-table's title
        org_name = ""
        for j in range(col_line_idx - 1, prev_bound - 1, -1):
            txt = _norm_ws(lines[j].text)
            if _LIST_PREFIX_RE.match(txt):
                candidate = _clean_printed_name([txt])
                if candidate:
                    org_name = candidate
                    break
        if not org_name:
            continue
        scale_eur = _detect_table_scale_eur(
            lines[prev_bound:col_line_idx],
            form,
            default_scale_eur=form.default_table_scale_eur,
            page_number=page.number,
        )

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
        if not anchors:
            continue
        anchors.sort(key=lambda a: a.centre)
        first_val_x = anchors[0].centre - 35.0
        col_spacing = min(
            (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
            default=70.0,
        )
        max_dist = max(30.0, col_spacing * 0.58)

        for line in lines[col_line_idx + 1 : next_bound]:
            if _is_footer_line(line, form) or _is_footnote_line(line, form):
                break
            clean_words = _join_adjacent_numeric_words(_filter_superscripts(line.words))
            left_words = [w for w in clean_words if w.x0 < first_val_x]
            right_words = [w for w in clean_words if w.x0 >= first_val_x]
            left_text = _norm_ws(" ".join(w.text for w in left_words))
            if _LIST_PREFIX_RE.match(left_text):
                break
            yr_m = _YEAR_RE.search(left_text)
            if yr_m is None or not right_words:
                continue
            yr = int(yr_m.group(1))
            first_tok = left_words[0].text if left_words else ""
            classified = _classify_basis_token(first_tok, form)
            basis = classified or "plan"
            inferred = classified is None
            cells: dict[str, str] = {}
            for w in right_words:
                col_key = _assign_word_to_anchor(w, anchors, max_dist=max_dist)
                if col_key is not None and col_key not in cells:
                    cells[col_key] = w.text

            opening_raw = cells.get("opening", "")
            borrowing_raw = cells.get("borrowing", "")
            repayment_raw = cells.get("repayment", "")
            closing_raw = cells.get("closing", "")
            opening = _parse_german_decimal(opening_raw, form.empty_markers)
            borrowing = _parse_german_decimal(borrowing_raw, form.empty_markers)
            repayment = _parse_german_decimal(repayment_raw, form.empty_markers)
            closing = _parse_german_decimal(closing_raw, form.empty_markers)

            metric_pairs = (
                ("loans_opening", opening, opening_raw),
                ("loans_borrowing", borrowing, borrowing_raw),
                ("loans_repayment", repayment, repayment_raw),
                ("loans", closing, closing_raw),
            )
            for metric_name, val, raw_tok in metric_pairs:
                if val is None:
                    continue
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
    form: HoldingsOverviewForm,
) -> list[HoldingsFact]:
    """Parse Layout 1 per-organisation sub-tables for § 6 Abs. 1 Nr. 16 (investments)."""
    lines = page.lines[start_idx:]
    facts: list[HoldingsFact] = []
    col_prefix = list(form.col_number_prefix)
    sub_starts: list[int] = []
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= max(6, len(col_prefix)) and tokens[: len(col_prefix)] == col_prefix:
            sub_starts.append(i)

    for sub_idx, col_line_idx in enumerate(sub_starts):
        prev_bound = sub_starts[sub_idx - 1] + 1 if sub_idx > 0 else 0
        next_bound = sub_starts[sub_idx + 1] if sub_idx + 1 < len(sub_starts) else len(lines)
        org_name = ""
        for j in range(col_line_idx - 1, prev_bound - 1, -1):
            txt = _norm_ws(lines[j].text)
            if _LIST_PREFIX_RE.match(txt):
                candidate = _clean_printed_name([txt])
                if candidate:
                    org_name = candidate
                    break
        if not org_name:
            continue
        scale_eur = _detect_table_scale_eur(
            lines[prev_bound:col_line_idx],
            form,
            default_scale_eur=form.default_table_scale_eur,
            page_number=page.number,
        )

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
        if not anchors:
            continue
        anchors.sort(key=lambda a: a.centre)
        first_val_x = anchors[0].centre - 30.0
        col_spacing = min(
            (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
            default=60.0,
        )
        max_dist = max(25.0, col_spacing * 0.55)

        for line in lines[col_line_idx + 1 : next_bound]:
            if _is_footer_line(line, form) or _is_footnote_line(line, form):
                break
            clean_words = _join_adjacent_numeric_words(_filter_superscripts(line.words))
            left_words = [w for w in clean_words if w.x0 < first_val_x]
            right_words = [w for w in clean_words if w.x0 >= first_val_x]
            left_text = _norm_ws(" ".join(w.text for w in left_words))
            if _LIST_PREFIX_RE.match(left_text):
                break
            if not _EXACT_YEAR_RE.fullmatch(left_text):
                continue
            yr = int(left_text)
            cells: dict[str, str] = {}
            for w in right_words:
                col_key = _assign_word_to_anchor(w, anchors, max_dist=max_dist)
                if col_key is not None and col_key not in cells:
                    cells[col_key] = w.text
            for basis in ("plan", "actual"):
                raw_tok = cells.get(basis, "")
                val = _parse_german_decimal(raw_tok, form.empty_markers)
                if val is None:
                    continue
                facts.append(
                    HoldingsFact(
                        printed_name=org_name,
                        section=None,
                        fiscal_year=yr,
                        metric="investments",
                        basis=basis,
                        value=_scale_to_eur(val, scale_eur),
                        unit="EUR",
                        precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                        overview="nr16_investments",
                        page=page.number,
                    )
                )
    return facts


def _parse_nr17(
    page: Page,
    *,
    start_idx: int,
    document_year: int,
    form: HoldingsOverviewForm,
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
    """Parse § 6 Abs. 1 Nr. 17 total debt (horizontal Layout 1 and transposed Layout 2)."""
    lines = page.lines[start_idx:]
    # Detect Layout 1 (horizontal: column-number line matching the form's prefix with >=14 columns)
    col_prefix = list(form.col_number_prefix)
    col_num_idx: int | None = None
    for i, line in enumerate(lines):
        tokens = [w.text for w in line.words]
        if len(tokens) >= 14 and tokens[: len(col_prefix)] == col_prefix:
            col_num_idx = i
            break
    if col_num_idx is not None:
        return _parse_nr17_horizontal(
            page, lines=lines, col_num_idx=col_num_idx, document_year=document_year, form=form
        )
    return _parse_nr17_transposed(page, lines=lines, document_year=document_year, form=form)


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
    document_year: int,
    form: HoldingsOverviewForm,
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
    """Parse horizontal Nr. 17 table (years as rows, columns 1..21)."""
    scale_eur = _detect_table_scale_eur(
        lines[:col_num_idx],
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

    # Collect complete year+value rows alongside adjacent orphan value/year lines (e.g. when a
    # raised footnote mark like `1)` shifts the value row slightly above or below the year label).
    rows_to_emit: list[tuple[int, int, dict[str, tuple[Decimal, str]]]] = []
    orphan_values: list[tuple[int, float, dict[str, tuple[Decimal, str]]]] = []
    orphan_years: list[tuple[int, float, int]] = []

    for row_ord, line in enumerate(lines[col_num_idx + 1 :]):
        if _is_footer_line(line, form) or _is_footnote_line(line, form):
            continue
        clean_words = _join_adjacent_numeric_words(_filter_superscripts(line.words))
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]
        yr_m = _YEAR_RE.search(" ".join(w.text for w in left_words))
        cells: dict[str, tuple[Decimal, str]] = {}
        for w in right_words:
            col_key = _assign_word_to_anchor(w, anchors, max_dist=max_dist)
            if col_key is not None and col_key not in cells:
                parsed = _parse_german_decimal(w.text, form.empty_markers)
                if parsed is not None:
                    cells[col_key] = (parsed, w.text)
        if yr_m is not None and cells:
            rows_to_emit.append((row_ord, int(yr_m.group(1)), cells))
        elif cells:
            orphan_values.append((row_ord, line.y0, cells))
        elif yr_m is not None and not right_words:
            orphan_years.append((row_ord, line.y0, int(yr_m.group(1))))

    used_year_indices: set[int] = set()
    for row_ord, vy, cells in orphan_values:
        best_idx: int | None = None
        best_dy = 6.0
        for idx_y, (_y_ord, yy, _yr) in enumerate(orphan_years):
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
        rows_to_emit.append((row_ord, orphan_years[best_idx][2], cells))

    rows_to_emit.sort(key=lambda item: item[0])

    facts: list[HoldingsFact] = []
    checks: list[HoldingsSumCheck] = []
    for _row_ord, yr, cells in rows_to_emit:
        basis = _default_unlabelled_basis(yr, document_year, form)

        # Statutory Nr. 17 horizontal columns driven by the state profile
        for col_int, metric_name in form.nr17_horizontal_metrics:
            col_no = str(col_int)
            if col_no in cells:
                val_dec, raw_tok = cells[col_no]
                facts.append(
                    HoldingsFact(
                        printed_name="",
                        section=None,
                        fiscal_year=yr,
                        metric=metric_name,
                        basis=basis,
                        value=_scale_to_eur(val_dec, scale_eur),
                        unit="EUR",
                        precision_eur=_precision_from_token(raw_tok, scale_eur=scale_eur),
                        overview="nr17_total_debt",
                        page=page.number,
                        is_municipality_total=True,
                        basis_inferred=True,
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
    document_year: int,
    form: HoldingsOverviewForm,
) -> tuple[list[HoldingsFact], list[HoldingsSumCheck]]:
    """Parse transposed Nr. 17 table (categories 1..18 as rows, years as columns)."""
    year_line_idx: int | None = None
    year_words: list[tuple[int, Word]] = []
    for i, line in enumerate(lines):
        yrs = [(int(w.text), w) for w in line.words if _EXACT_YEAR_RE.fullmatch(w.text)]
        if len(yrs) >= 3:
            year_line_idx = i
            year_words = sorted(yrs, key=lambda pair: pair[1].centre)
            break
    if year_line_idx is None:
        return [], []

    anchors = [_ColAnchor(str(yr), yw.x0 - 12.0, yw.x1 + 12.0, yw.centre) for yr, yw in year_words]
    first_val_x = anchors[0].x0 - 18.0
    col_spacing = min(
        (anchors[i + 1].centre - anchors[i].centre for i in range(len(anchors) - 1)),
        default=46.0,
    )
    max_dist = max(22.0, col_spacing * 0.58)

    # Extract numbered rows (1..18) sitting just left of a unit token from `form.unit_scale_tokens`.
    # Some PDFs put numbers on an adjacent line ±3pt from the row number/label!
    row_values: dict[int, dict[int, tuple[Decimal, str]]] = {}
    row_scales: dict[int, int] = {}
    row_y: dict[int, float] = {}
    orphan_value_lines: list[tuple[float, dict[int, tuple[Decimal, str]]]] = []

    for line in lines[year_line_idx + 1 :]:
        if _is_footer_line(line, form) or _is_footnote_line(line, form):
            continue
        clean_words = _join_adjacent_numeric_words(_filter_superscripts(line.words))
        left_words = [w for w in clean_words if w.x0 < first_val_x]
        right_words = [w for w in clean_words if w.x0 >= first_val_x]

        vals: dict[int, tuple[Decimal, str]] = {}
        for w in right_words:
            col_key = _assign_word_to_anchor(w, anchors, max_dist=max_dist)
            if col_key is not None:
                parsed = _parse_german_decimal(w.text, form.empty_markers)
                if parsed is not None:
                    vals[int(col_key)] = (parsed, w.text)

        # Locate the row number right before a unit token declared on the state form
        row_no: int | None = None
        for idx_w, w in enumerate(left_words):
            if w.text.isdigit() and 1 <= int(w.text) <= 18 and idx_w + 1 < len(left_words):
                next_scale = _match_unit_scale_in_text(left_words[idx_w + 1].text, form)
                if next_scale is not None:
                    unit_slice = " ".join(lw.text for lw in left_words[idx_w + 1 : idx_w + 3])
                    row_no = int(w.text)
                    row_scales[row_no] = _match_unit_scale_in_text(unit_slice, form) or next_scale
                    break
        if row_no is not None:
            row_y[row_no] = line.y0
            row_values[row_no] = vals
        elif vals and not left_words:
            orphan_value_lines.append((line.y0, vals))

    # Attach orphan value lines (e.g. row 3 values 0.6pt above row 3 label) to nearest row number
    for oy, ovals in orphan_value_lines:
        best_r: int | None = None
        best_dy = 5.0
        for rno, ry in row_y.items():
            dy = abs(oy - ry)
            if dy < best_dy and not row_values.get(rno):
                best_dy = dy
                best_r = rno
        if best_r is not None:
            row_values[best_r] = ovals

    facts: list[HoldingsFact] = []
    checks: list[HoldingsSumCheck] = []
    default_scale = form.default_nr17_scale_eur
    for yr, _yw in year_words:
        basis = _default_unlabelled_basis(yr, document_year, form)
        for rno, metric_name in form.nr17_transposed_metrics:
            if yr in row_values.get(rno, {}):
                val_dec, raw_tok = row_values[rno][yr]
                r_scale = row_scales.get(rno, default_scale)
                facts.append(
                    HoldingsFact(
                        printed_name="",
                        section=None,
                        fiscal_year=yr,
                        metric=metric_name,
                        basis=basis,
                        value=_scale_to_eur(val_dec, r_scale),
                        unit="EUR",
                        precision_eur=_precision_from_token(raw_tok, scale_eur=r_scale),
                        overview="nr17_total_debt",
                        page=page.number,
                        is_municipality_total=True,
                        basis_inferred=True,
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
        if overview in ("nr13_overview", "annex44_overview"):
            p_facts, p_checks = _parse_nr13_or_annex44(
                page,
                overview=overview,
                start_idx=start_idx,
                document_kind=document_kind,
                document_year=document_year,
                form=form,
            )
        elif overview == "nr14_financial_position":
            p_facts = _parse_nr14(page, start_idx=start_idx, document_year=document_year, form=form)
        elif overview == "nr15_loans":
            p_facts = _parse_nr15_or_nr16_matrix(
                page,
                overview="nr15_loans",
                metric="loans",
                start_idx=start_idx,
                document_year=document_year,
                form=form,
            )
            if not p_facts:
                p_facts, p_checks = _parse_nr15_subtables(page, start_idx=start_idx, form=form)
        elif overview == "nr16_investments":
            p_facts = _parse_nr15_or_nr16_matrix(
                page,
                overview="nr16_investments",
                metric="investments",
                start_idx=start_idx,
                document_year=document_year,
                form=form,
            )
            if not p_facts:
                p_facts = _parse_nr16_subtables(page, start_idx=start_idx, form=form)
        elif overview == "nr17_total_debt":
            p_facts, p_checks = _parse_nr17(
                page, start_idx=start_idx, document_year=document_year, form=form
            )
        if p_facts or p_checks:
            matched_overview_pages.append((page.number, overview))
            facts.extend(p_facts)
            checks.extend(p_checks)
        elif is_explicit_heading:
            skipped.append(
                (
                    page.number,
                    f"holdings overview {overview} heading found on page {page.number} "
                    "but table yielded no facts",
                )
            )

    # Detect raster-scanned holdings overview pages sitting adjacent to or between matched pages,
    # or report raster/undecodable pages explicitly when zero overview pages matched at all.
    if matched_overview_pages:
        first_p = matched_overview_pages[0][0]
        last_p = matched_overview_pages[-1][0]
        matched_set = {pno for pno, _ in matched_overview_pages}
        has_nr13 = any(ov == "nr13_overview" for _, ov in matched_overview_pages)
        for page in page_list:
            if page.number in matched_set:
                continue
            in_span = first_p < page.number < last_p
            just_before_missing_nr13 = (not has_nr13) and (page.number == first_p - 1)
            if (in_span or just_before_missing_nr13) and _is_raster_or_blank_page(page, form):
                skipped.append(
                    (page.number, "holdings overview page has no readable text layer (raster scan)")
                )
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
    reading = read_holdings_pages(
        read_pages(path, candidate_pages),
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
