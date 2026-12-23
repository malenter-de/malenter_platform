"""Reader and arithmetic check for the preliminary-report tax overview table.

Implements section 6 (1) no. 1 GemHVO ("Übersicht über die Steuereinnahmen und
wichtigsten Finanzzuweisungen sowie die Umlagen"), printed in 1,000 EUR (TEUR)
across five fiscal years side by side in municipal budget plans and
supplementary budgets.

Columns are located strictly by their printed headers (fiscal year, optional
kind word and unit `in TEUR`) rather than by printed column numbers, which
documents occasionally misnumber. Lines are matched strictly by canonical
labels after joining wrapped multi-line labels. Any unknown column head,
unknown unit or unknown line label is recorded as a problem (never guessed),
marking the table `incomplete`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise

from budget_pdf.text import UNKNOWN, Line, Page, Word

YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")
FOOTNOTE_MARK_RE = re.compile(r"^\d+\)$")
AMOUNT_RE = re.compile(r"^-?\d{1,3}(?:\.\d{3})*$")
COL_NUM_RE = re.compile(r"^[1-9]\d?$")
HEADING_SECTION_RE = re.compile(r"§\s*6\s*Abs\.\s*1\s*Nr\.\s*1\s*GemHVO(?:-Doppik)?", re.IGNORECASE)
PAGE_FOOTER_RE = re.compile(
    rf"^(?:erstellt\s+am\b|seite\s+\d+|vorbericht\s+\d+|\d+\s*/\s*\d+|\d+|{re.escape(UNKNOWN)}+)$",
    re.IGNORECASE,
)

# Known German column-head kind words above fiscal years.
COLUMN_HEAD_KINDS: dict[str, str] = {
    "ergebnis": "result",
    "ist": "result",
    "plan": "plan",
    "ansatz": "plan",
    "soll": "plan",
}

# Non-data header tokens in the column-header band that are not column kinds.
_HEADER_IGNORED_WORDS = frozenset({"bezeichnung", "haushaltsjahr", "haushaltsjahre", "in", "teur"})

# Percentage change lines explicitly recognised and skipped (not TEUR amounts).
_PERCENT_LINE_PREFIXES = ("veränderungen vorjahr", "veränderung vorjahr")


@dataclass(frozen=True)
class TaxOverviewLineSpec:
    """Canonical specification of one statutory line in the § 6 (1) no. 1 table."""

    code: str
    section: str
    is_total: bool
    label_de: str
    label_en: str
    budget_row: int | None
    account: str | None
    aliases: tuple[str, ...]


TAX_OVERVIEW_CATALOGUE: tuple[TaxOverviewLineSpec, ...] = (
    TaxOverviewLineSpec(
        code="grundsteuer_a",
        section="revenue",
        is_total=False,
        label_de="Grundsteuer A",
        label_en="Property tax A",
        budget_row=1,
        account="4011000",
        aliases=("grundsteuer a",),
    ),
    TaxOverviewLineSpec(
        code="grundsteuer_b",
        section="revenue",
        is_total=False,
        label_de="Grundsteuer B",
        label_en="Property tax B",
        budget_row=1,
        account="4012000",
        aliases=("grundsteuer b",),
    ),
    TaxOverviewLineSpec(
        code="grundsteuer_c",
        section="revenue",
        is_total=False,
        label_de="Grundsteuer C",
        label_en="Property tax C",
        budget_row=1,
        account="4012500",
        aliases=("grundsteuer c",),
    ),
    TaxOverviewLineSpec(
        code="gewerbesteuer",
        section="revenue",
        is_total=False,
        label_de="Gewerbesteuer",
        label_en="Trade tax",
        budget_row=1,
        account="4013000",
        aliases=("gewerbesteuer",),
    ),
    TaxOverviewLineSpec(
        code="einkommensteuer_anteil",
        section="revenue",
        is_total=False,
        label_de="Gemeindeanteil an der Einkommensteuer",
        label_en="Municipal share of income tax",
        budget_row=1,
        account="4021000",
        aliases=(
            "gemeindeanteil an der einkommensteuer",
            "gemeindeanteil an der einkommenssteuer",
        ),
    ),
    TaxOverviewLineSpec(
        code="umsatzsteuer_anteil",
        section="revenue",
        is_total=False,
        label_de="Gemeindeanteil an der Umsatzsteuer",
        label_en="Municipal share of VAT",
        budget_row=1,
        account="4022000",
        aliases=("gemeindeanteil an der umsatzsteuer",),
    ),
    TaxOverviewLineSpec(
        code="vergnuegungssteuer",
        section="revenue",
        is_total=False,
        label_de="Vergnügungssteuer",
        label_en="Amusement tax",
        budget_row=1,
        account="4031000",
        aliases=("vergnügungssteuer", "vergnügungssteuern"),
    ),
    TaxOverviewLineSpec(
        code="hundesteuer",
        section="revenue",
        is_total=False,
        label_de="Hundesteuer",
        label_en="Dog tax",
        budget_row=1,
        account="4032000",
        aliases=("hundesteuer",),
    ),
    TaxOverviewLineSpec(
        code="zweitwohnungssteuer",
        section="revenue",
        is_total=False,
        label_de="Zweitwohnungssteuer",
        label_en="Second-home tax",
        budget_row=1,
        account="4034000",
        aliases=("zweitwohnungssteuer",),
    ),
    TaxOverviewLineSpec(
        code="andere_steuern",
        section="revenue",
        is_total=False,
        label_de="Andere Steuern",
        label_en="Other taxes",
        budget_row=1,
        account=None,
        aliases=("andere steuern", "sonstige steuern"),
    ),
    TaxOverviewLineSpec(
        code="schluesselzuweisungen",
        section="revenue",
        is_total=False,
        label_de="Schlüsselzuweisungen (§§ 6–14 FAG)",
        label_en="General key grants (§§ 6–14 FAG)",
        budget_row=2,
        account="4111000",
        aliases=(
            "allgemeine schlüsselzuweisungen",
            "schlüsselzuweisungen",
            "schlüsselzuweisungen nach §§ 6-14 fag",
        ),
    ),
    TaxOverviewLineSpec(
        code="schluesselzuweisungen_15_fag",
        section="revenue",
        is_total=False,
        label_de="Schlüsselzuweisungen nach § 15 FAG",
        label_en="Key grants under § 15 FAG",
        budget_row=2,
        account="4112000",
        aliases=(
            "sonderschlüsselzuweisungen nach § 15 fag",
            "schlüsselzuweisungen nach § 15 fag",
        ),
    ),
    TaxOverviewLineSpec(
        code="familienleistungsausgleich",
        section="revenue",
        is_total=False,
        label_de="Zuweisungen nach § 32 FAG (Familienleistungsausgleich)",
        label_en="Family-benefit equalisation grant (§ 32 FAG)",
        budget_row=1,
        account="4051000",
        aliases=(
            "ausgleichsleistungen nach dem familienleistungsausgleich (§ 31a fag)",
            "zuweisungen nach § 25 fag",
            "zuweisungen nach § 32 fag",
        ),
    ),
    TaxOverviewLineSpec(
        code="sonstige_finanzzuweisungen",
        section="revenue",
        is_total=False,
        label_de="Sonstige allgemeine Finanzzuweisungen",
        label_en="Other general financial grants",
        budget_row=2,
        account=None,
        aliases=("sonstige allgemeine finanzzuweisungen",),
    ),
    TaxOverviewLineSpec(
        code="summe_allgemeine_deckungsmittel",
        section="revenue",
        is_total=True,
        label_de="Summe der allgemeinen Deckungsmittel",
        label_en="Total general revenue",
        budget_row=None,
        account=None,
        aliases=("summe der allgemeinen deckungsmittel",),
    ),
    TaxOverviewLineSpec(
        code="gewerbesteuerumlage",
        section="levy",
        is_total=False,
        label_de="Gewerbesteuerumlage",
        label_en="Trade tax levy",
        budget_row=15,
        account="5341000",
        aliases=("gewerbesteuerumlage",),
    ),
    TaxOverviewLineSpec(
        code="kreisumlage",
        section="levy",
        is_total=False,
        label_de="Kreisumlage",
        label_en="District levy",
        budget_row=15,
        account="5372000",
        aliases=("allgemeine kreisumlage", "kreisumlage"),
    ),
    TaxOverviewLineSpec(
        code="zusaetzliche_kreisumlage",
        section="levy",
        is_total=False,
        label_de="Zusätzliche Kreisumlage",
        label_en="Additional district levy",
        budget_row=15,
        account=None,
        aliases=("zusätzliche kreisumlage",),
    ),
    TaxOverviewLineSpec(
        code="amtsumlage",
        section="levy",
        is_total=False,
        label_de="Amtsumlage",
        label_en="Amt levy",
        budget_row=15,
        account=None,
        aliases=("amtsumlage",),
    ),
    TaxOverviewLineSpec(
        code="zusatzamtsumlage",
        section="levy",
        is_total=False,
        label_de="Zusatzamtsumlage",
        label_en="Additional Amt levy",
        budget_row=15,
        account=None,
        aliases=("zusatzamtsumlage",),
    ),
    TaxOverviewLineSpec(
        code="verbandsumlage",
        section="levy",
        is_total=False,
        label_de="Verbandsumlage",
        label_en="Association levy",
        budget_row=15,
        account=None,
        aliases=("verbandsumlage",),
    ),
    TaxOverviewLineSpec(
        code="finanzausgleichsumlage",
        section="levy",
        is_total=False,
        label_de="Finanzausgleichsumlage",
        label_en="Fiscal equalisation levy",
        budget_row=15,
        account=None,
        aliases=("finanzausgleichsumlage",),
    ),
    TaxOverviewLineSpec(
        code="summe_umlagen",
        section="levy",
        is_total=True,
        label_de="Summe der Umlagen",
        label_en="Total levies",
        budget_row=None,
        account=None,
        aliases=("summe der umlagen",),
    ),
    TaxOverviewLineSpec(
        code="differenz",
        section="balance",
        is_total=True,
        label_de="Differenz (Verbleib bei der Gemeinde)",
        label_en="Net retained by municipality",
        budget_row=None,
        account=None,
        aliases=("differenz (verbleib bei der gemeinde)", "differenz"),
    ),
)

CATALOGUE_BY_CODE: dict[str, TaxOverviewLineSpec] = {
    spec.code: spec for spec in TAX_OVERVIEW_CATALOGUE
}
CATALOGUE_ORDER: dict[str, int] = {
    spec.code: index for index, spec in enumerate(TAX_OVERVIEW_CATALOGUE, 1)
}


def normalize_label(text: str) -> str:
    """Normalise a printed German line label for exact catalogue lookup."""
    collapsed = " ".join(text.lower().replace("–", "-").replace("—", "-").split())
    # Normalise spacing inside legal section numbers (`§§ 6 - 14` -> `§§ 6-14`, `§ 31 a` -> `§ 31a`).
    collapsed = re.sub(r"(\d)\s*-\s*(\d)", r"\1-\2", collapsed)
    collapsed = re.sub(r"(§\s*\d+)\s+([a-z])\b", r"\1\2", collapsed)
    return collapsed.strip()


_ALIAS_TO_SPEC: dict[str, TaxOverviewLineSpec] = {
    normalize_label(alias): spec for spec in TAX_OVERVIEW_CATALOGUE for alias in spec.aliases
}


def match_line_label(label: str) -> TaxOverviewLineSpec | None:
    """Return the canonical line specification matching ``label``, or None if unknown."""
    return _ALIAS_TO_SPEC.get(normalize_label(label))


def _is_percent_line(label: str) -> bool:
    norm = normalize_label(label)
    return any(norm.startswith(prefix) for prefix in _PERCENT_LINE_PREFIXES)


@dataclass(frozen=True)
class TaxOverviewColumn:
    """One fiscal-year column of the tax overview table."""

    position: int
    fiscal_year: int
    printed_kind: str | None
    raw_kind: str | None
    footnote_marks: tuple[str, ...]
    centre: float


@dataclass
class TaxOverviewLine:
    """One recognised line of the tax overview table."""

    code: str
    section: str
    is_total: bool
    label: str
    amounts_teur: dict[int, int] = field(default_factory=dict)


@dataclass
class TaxOverviewTable:
    """One parsed § 6 (1) no. 1 GemHVO overview table from a PDF page."""

    page: int
    unit_eur: int
    columns: list[TaxOverviewColumn]
    lines: list[TaxOverviewLine] = field(default_factory=list)
    footnotes: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TaxOverviewFinding:
    """One printed total that differs from its recomputed sum."""

    line_code: str
    column_pos: int
    fiscal_year: int
    printed_teur: int
    computed_teur: int
    tolerance_teur: int

    @property
    def rounding(self) -> bool:
        """Whether per-line rounding of 1,000 EUR explains the difference."""
        return abs(self.printed_teur - self.computed_teur) <= self.tolerance_teur


@dataclass
class TaxOverviewVerdict:
    """Arithmetic and completeness verdict for one :class:`TaxOverviewTable`."""

    status: str
    findings: list[TaxOverviewFinding] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


@dataclass
class TaxOverviewReading:
    """Every § 6 (1) no. 1 table found across a document's pages."""

    tables: list[TaxOverviewTable] = field(default_factory=list)
    unreadable_pages: list[tuple[int, str]] = field(default_factory=list)


def _page_has_tax_overview_heading(page: Page) -> tuple[bool, int | None]:
    """Return ``(has_heading, title_end_line_index)`` for a page."""
    section_idx: int | None = None
    title_start: int | None = None
    title_end: int | None = None

    top_limit = min(len(page.lines), 12)
    for idx in range(top_limit):
        text = page.lines[idx].text
        if HEADING_SECTION_RE.search(text):
            section_idx = idx
        lower = text.lower()
        if "übersicht über die steuereinnahmen" in lower:
            title_start = idx
            title_end = idx
            if idx + 1 < top_limit and "umlagen" not in lower:
                next_lower = page.lines[idx + 1].text.lower()
                if "umlagen" in next_lower or "finanzzuweisungen" in next_lower:
                    title_end = idx + 1
            break

    if title_start is not None and title_end is not None:
        combined = " ".join(page.lines[i].text.lower() for i in range(title_start, title_end + 1))
        if "finanzzuweisungen" in combined and "umlagen" in combined:
            return True, title_end
    if section_idx is not None:
        return True, section_idx
    return False, None


def _find_unit_line(page: Page, start_idx: int) -> int | None:
    """Locate the `in TEUR` (or other `in <unit>`) column unit header line."""
    search_end = min(len(page.lines), start_idx + 10)
    for idx in range(start_idx + 1, search_end):
        tokens = [w.text for w in page.lines[idx].words]
        teur_hits = sum(1 for tok in tokens if tok.upper() == "TEUR")
        if teur_hits >= 2:
            return idx
        # Also detect an `in <unit>` line with non-TEUR units (for example `in EUR`)
        # so the reader reports an explicit unit error rather than skipping the table.
        in_pairs = sum(
            1
            for i in range(len(tokens) - 1)
            if tokens[i].lower() == "in" and tokens[i + 1].isalpha()
        )
        if in_pairs >= 2:
            return idx
    return None


def _parse_columns(
    page: Page,
    title_end_idx: int,
    unit_line_idx: int,
    problems: list[str],
) -> tuple[list[TaxOverviewColumn], int, float]:
    """Parse fiscal-year columns strictly from the header band above ``unit_line_idx``."""
    unit_line = page.lines[unit_line_idx]
    # Validate unit line tokens strictly: every unit must be `in TEUR` / `TEUR`.
    unit_eur = 1000
    unknown_units: list[str] = []
    for word in unit_line.words:
        low = word.text.lower()
        if low in ("in", "teur", "bezeichnung"):
            continue
        unknown_units.append(word.text)
    if unknown_units:
        problems.append(
            f"page {page.number}: unknown unit header token(s) {', '.join(repr(u) for u in unknown_units)}"
        )

    header_lines = page.lines[title_end_idx + 1 : unit_line_idx]
    year_words: list[Word] = []
    footnote_words: list[Word] = []
    other_words: list[Word] = []

    for line in header_lines:
        for word in line.words:
            if YEAR_RE.fullmatch(word.text):
                year_words.append(word)
            elif FOOTNOTE_MARK_RE.fullmatch(word.text):
                footnote_words.append(word)
            elif word.text.lower() not in _HEADER_IGNORED_WORDS:
                other_words.append(word)

    year_words.sort(key=lambda w: w.centre)
    if not year_words:
        problems.append(f"page {page.number}: no fiscal-year column headers found")
        return [], unit_eur, 0.0

    # Compute typical column spacing for alignment tolerances.
    if len(year_words) >= 2:
        spacings = [
            year_words[i + 1].centre - year_words[i].centre for i in range(len(year_words) - 1)
        ]
        col_spacing = min(spacings)
    else:
        col_spacing = 54.0

    # Attach footnote markers (e.g. `1)`) that sit immediately right of a year header.
    col_footnotes: dict[int, list[str]] = {i: [] for i in range(len(year_words))}
    for fword in footnote_words:
        attached = False
        for idx, yw in enumerate(year_words):
            dx = fword.x0 - yw.x1
            dy = abs((fword.y0 + fword.y1) / 2 - (yw.y0 + yw.y1) / 2)
            if -4.0 <= dx <= 16.0 and dy <= 10.0:
                col_footnotes[idx].append(fword.text)
                attached = True
                break
        if not attached:
            problems.append(f"page {page.number}: unattached header footnote {fword.text!r}")

    # Attach kind words directly above each year column; reject any unknown head.
    col_raw_kinds: dict[int, list[str]] = {i: [] for i in range(len(year_words))}
    for oword in other_words:
        nearest_idx = min(
            range(len(year_words)),
            key=lambda i: abs(year_words[i].centre - oword.centre),
        )
        dist = abs(year_words[nearest_idx].centre - oword.centre)
        if dist <= col_spacing * 0.65:
            col_raw_kinds[nearest_idx].append(oword.text)
        else:
            problems.append(f"page {page.number}: unknown header token {oword.text!r}")

    columns: list[TaxOverviewColumn] = []
    for idx, yw in enumerate(year_words):
        fiscal_year = int(yw.text)
        raw_tokens = col_raw_kinds[idx]
        raw_kind = " ".join(raw_tokens) if raw_tokens else None
        printed_kind: str | None = None
        if raw_kind is not None:
            printed_kind = COLUMN_HEAD_KINDS.get(raw_kind.lower())
            if printed_kind is None:
                problems.append(
                    f"page {page.number}: unknown column head {raw_kind!r} for year {fiscal_year}"
                )
        columns.append(
            TaxOverviewColumn(
                position=idx + 1,
                fiscal_year=fiscal_year,
                printed_kind=printed_kind,
                raw_kind=raw_kind,
                footnote_marks=tuple(col_footnotes[idx]),
                centre=yw.centre,
            )
        )

    # Left boundary of the first numeric column: everything left of it is label text.
    first_unit_words = [
        w for w in unit_line.words if w.centre >= year_words[0].centre - col_spacing * 0.6
    ]
    first_data_x0 = min(
        year_words[0].x0,
        *(w.x0 for w in first_unit_words[:1]),
    )
    label_right_limit = first_data_x0 - 8.0
    return columns, unit_eur, label_right_limit


def _is_column_number_line(line: Line, expected_cols: int) -> tuple[bool, bool]:
    """Return ``(is_col_number_line, is_sequential)`` for a line directly below `in TEUR`."""
    texts = [w.text for w in line.words]
    if len(texts) < expected_cols:
        return False, False
    if not all(COL_NUM_RE.fullmatch(tok) for tok in texts):
        return False, False
    nums = [int(tok) for tok in texts]
    # Usually `1 2 3 4 5 6` (1 for Bezeichnung + N data columns), or misprinted `1 3 4 5 6 6`.
    is_seq = nums == list(range(1, len(nums) + 1))
    return True, is_seq


def _split_line_words(line: Line, label_right_limit: float) -> tuple[list[Word], list[Word]]:
    label_words = [w for w in line.words if w.x1 <= label_right_limit]
    value_words = [w for w in line.words if w.x1 > label_right_limit]
    return label_words, value_words


def _assign_amounts(
    page_number: int,
    label: str,
    value_words: Sequence[Word],
    columns: Sequence[TaxOverviewColumn],
    problems: list[str],
) -> dict[int, int]:
    """Assign numeric value words to columns by horizontal proximity, joining split digits."""
    if not value_words or not columns:
        return {}
    if len(columns) >= 2:
        col_spacing = min(
            columns[i + 1].centre - columns[i].centre for i in range(len(columns) - 1)
        )
    else:
        col_spacing = 54.0
    max_dist = col_spacing * 0.65

    grouped: dict[int, list[Word]] = {col.position: [] for col in columns}
    for word in sorted(value_words, key=lambda w: w.x0):
        nearest = min(columns, key=lambda c: abs(c.centre - word.centre))
        if abs(nearest.centre - word.centre) > max_dist:
            problems.append(f"page {page_number}: unplaced value {word.text!r} on line {label!r}")
            continue
        grouped[nearest.position].append(word)

    amounts: dict[int, int] = {}
    for col in columns:
        words = grouped[col.position]
        if not words:
            continue
        # Join adjacent fragments split by zero-width/thin kerning spaces inside one cell
        # (e.g. `4` + `.758`, `7` + `90`, `1` + `7.751`).
        joined_parts = [words[0].text]
        for prev, curr in pairwise(words):
            if curr.x0 - prev.x1 <= 2.5:
                joined_parts.append(curr.text)
            else:
                joined_parts.append(" " + curr.text)
        raw_text = "".join(joined_parts)
        if not AMOUNT_RE.fullmatch(raw_text):
            problems.append(
                f"page {page_number}: invalid amount {raw_text!r} on line {label!r} "
                f"(year {col.fiscal_year})"
            )
            continue
        amounts[col.position] = int(raw_text.replace(".", ""))
    return amounts


def _parse_footnotes(lines_after_table: Sequence[Line]) -> dict[str, str]:
    """Parse numbered footnotes (`1) ...`) directly below the `Differenz` row."""
    footnotes: dict[str, str] = {}
    current_mark: str | None = None
    current_parts: list[str] = []

    for line in lines_after_table:
        text = line.text.strip()
        if not text:
            continue
        # Stop when reaching chart axis numbers or page footers.
        if PAGE_FOOTER_RE.fullmatch(text) or AMOUNT_RE.fullmatch(text):
            break
        if text.lower().startswith(("allgemeinen deckungsmittel", "umlagen (aufwand)")):
            break
        words = line.words
        if FOOTNOTE_MARK_RE.fullmatch(words[0].text):
            if current_mark is not None and current_parts:
                footnotes[current_mark] = " ".join(current_parts).strip()
            current_mark = words[0].text
            current_parts = [w.text for w in words[1:]]
        elif current_mark is not None:
            # Footnote text placed on the immediately following line (e.g. superscript `1)` above).
            if not current_parts:
                current_parts = [w.text for w in words]
            else:
                # Only continue if vertical spacing is tight; otherwise a new block began.
                break
        else:
            break

    if current_mark is not None and current_parts:
        footnotes[current_mark] = " ".join(current_parts).strip()
    return footnotes


def parse_tax_overview_page(page: Page) -> TaxOverviewTable | None:
    """Parse a § 6 (1) no. 1 GemHVO table from ``page``, or return None if absent.

    Returns ``None`` when the page does not carry a readable tax-overview table
    header. When the page carries the table header, returns a
    :class:`TaxOverviewTable` (recording any unknown head, unknown unit or
    unknown line in ``table.problems``).
    """
    has_heading, title_end_idx = _page_has_tax_overview_heading(page)
    if not has_heading or title_end_idx is None:
        return None
    unit_line_idx = _find_unit_line(page, title_end_idx)
    if unit_line_idx is None:
        return None

    problems: list[str] = []
    notes: list[str] = []
    if page.unknown > 0:
        # Ignore unknown glyphs in a page-number footer, but flag if inside the table band.
        pass

    columns, unit_eur, label_right_limit = _parse_columns(
        page, title_end_idx, unit_line_idx, problems
    )
    if not columns:
        return TaxOverviewTable(
            page=page.number,
            unit_eur=unit_eur,
            columns=[],
            problems=problems,
            notes=notes,
        )

    body_start = unit_line_idx + 1
    if body_start < len(page.lines):
        is_col_nums, is_seq = _is_column_number_line(page.lines[body_start], len(columns))
        if is_col_nums:
            if not is_seq:
                notes.append(
                    f"page {page.number}: non-sequential column numbers "
                    f"({page.lines[body_start].text!r}); columns read by headers"
                )
            body_start += 1

    # Estimate normal row vertical spacing to distinguish wrapped-label sub-lines.
    lines_out: list[TaxOverviewLine] = []
    seen_codes: set[str] = set()
    idx = body_start
    after_table_idx = len(page.lines)

    while idx < len(page.lines):
        line = page.lines[idx]
        lbl_words, val_words = _split_line_words(line, label_right_limit)
        text_full = line.text.strip()
        if not text_full:
            idx += 1
            continue
        if PAGE_FOOTER_RE.fullmatch(text_full):
            idx += 1
            continue

        # Pattern 1: 3-line wrapped label with amounts vertically centred in the middle.
        if lbl_words and not val_words and idx + 2 < len(page.lines):
            l1_lbl, l1_val = _split_line_words(page.lines[idx + 1], label_right_limit)
            l2_lbl, l2_val = _split_line_words(page.lines[idx + 2], label_right_limit)
            gap1 = line.y0 - page.lines[idx + 1].y0
            gap2 = page.lines[idx + 1].y0 - page.lines[idx + 2].y0
            if (
                not l1_lbl
                and l1_val
                and l2_lbl
                and not l2_val
                and 0.0 < gap1 <= 13.0
                and 0.0 < gap2 <= 13.0
            ):
                label_text = (
                    " ".join(w.text for w in lbl_words) + " " + " ".join(w.text for w in l2_lbl)
                )
                val_words = l1_val
                idx += 3
            else:
                label_text = " ".join(w.text for w in lbl_words)
                idx += 1
        else:
            label_text = " ".join(w.text for w in lbl_words)
            idx += 1

        # Pattern 2: 2-line wrapped label (continuation directly below with tight vertical gap).
        while (
            label_text
            and match_line_label(label_text) is None
            and not _is_percent_line(label_text)
            and idx < len(page.lines)
        ):
            nxt = page.lines[idx]
            nxt_lbl, nxt_val = _split_line_words(nxt, label_right_limit)
            prev_y = page.lines[idx - 1].y0
            if nxt_lbl and 0.0 < (prev_y - nxt.y0) <= 13.0:
                if not val_words and nxt_val:
                    label_text = f"{label_text} {' '.join(w.text for w in nxt_lbl)}"
                    val_words = nxt_val
                    idx += 1
                    continue
                if not nxt_val:
                    candidate = f"{label_text} {' '.join(w.text for w in nxt_lbl)}"
                    if match_line_label(candidate) is not None or _is_percent_line(candidate):
                        label_text = candidate
                        idx += 1
                        continue
            break

        if not label_text:
            # Unexpected values-only line inside the table body.
            problems.append(f"page {page.number}: stray values without label ({text_full!r})")
            continue

        if _is_percent_line(label_text):
            continue

        if UNKNOWN in label_text or any(UNKNOWN in w.text for w in val_words):
            problems.append(f"page {page.number}: undecoded glyph on line {label_text!r}")

        spec = match_line_label(label_text)
        if spec is None:
            problems.append(f"page {page.number}: unknown line label {label_text!r}")
            continue

        if spec.code in seen_codes:
            problems.append(f"page {page.number}: duplicate line {spec.code!r}")
            continue
        seen_codes.add(spec.code)

        amounts_teur = _assign_amounts(page.number, label_text, val_words, columns, problems)
        lines_out.append(
            TaxOverviewLine(
                code=spec.code,
                section=spec.section,
                is_total=spec.is_total,
                label=label_text,
                amounts_teur=amounts_teur,
            )
        )

        if spec.code == "differenz":
            after_table_idx = idx
            break

    footnotes = _parse_footnotes(page.lines[after_table_idx:])
    return TaxOverviewTable(
        page=page.number,
        unit_eur=unit_eur,
        columns=columns,
        lines=lines_out,
        footnotes=footnotes,
        problems=problems,
        notes=notes,
    )


def read_tax_overviews(pages: Iterable[Page]) -> TaxOverviewReading:
    """Scan ``pages`` and extract every § 6 (1) no. 1 GemHVO tax-overview table.

    Pages carrying the section heading without a readable text table (for
    example an embedded raster scan) are recorded in ``unreadable_pages``.
    """
    reading = TaxOverviewReading()
    for page in pages:
        has_heading, title_end_idx = _page_has_tax_overview_heading(page)
        if not has_heading or title_end_idx is None:
            continue
        table = parse_tax_overview_page(page)
        if table is None:
            reading.unreadable_pages.append(
                (page.number, "§ 6 Abs. 1 Nr. 1 GemHVO heading without readable table text")
            )
        else:
            reading.tables.append(table)
    return reading


def check_tax_overview(table: TaxOverviewTable) -> TaxOverviewVerdict:
    """Check every printed subtotal and balance of a :class:`TaxOverviewTable`.

    Verifies for each fiscal-year column:
    - ``summe_allgemeine_deckungsmittel`` equals the sum of all non-total
      ``revenue`` lines within rounding of 1,000 EUR (1 TEUR) per non-blank
      component line;
    - ``summe_umlagen`` equals the sum of all non-total ``levy`` lines within
      rounding of 1,000 EUR (1 TEUR) per non-blank component line;
    - ``differenz`` equals ``summe_allgemeine_deckungsmittel - summe_umlagen``
      within 1,000 EUR (1 TEUR).
    """
    findings: list[TaxOverviewFinding] = []
    missing: list[str] = []

    by_code = {line.code: line for line in table.lines}
    rev_lines = [line for line in table.lines if line.section == "revenue" and not line.is_total]
    levy_lines = [line for line in table.lines if line.section == "levy" and not line.is_total]

    for required in ("summe_allgemeine_deckungsmittel", "summe_umlagen", "differenz"):
        if required not in by_code:
            missing.append(f"missing total line {required!r}")

    if not table.columns:
        missing.append("no fiscal-year columns")

    for col in table.columns:
        pos = col.position
        rev_total_line = by_code.get("summe_allgemeine_deckungsmittel")
        levy_total_line = by_code.get("summe_umlagen")
        diff_line = by_code.get("differenz")

        rev_printed = rev_total_line.amounts_teur.get(pos) if rev_total_line else None
        levy_printed = levy_total_line.amounts_teur.get(pos) if levy_total_line else None
        diff_printed = diff_line.amounts_teur.get(pos) if diff_line else None

        if rev_total_line is not None:
            if rev_printed is None:
                missing.append(
                    f"missing amount for summe_allgemeine_deckungsmittel ({col.fiscal_year})"
                )
            else:
                rev_present = [
                    line.amounts_teur[pos] for line in rev_lines if pos in line.amounts_teur
                ]
                rev_computed = sum(rev_present)
                if rev_computed != rev_printed:
                    # Rounding of 1,000 EUR (1 TEUR) per component line.
                    tolerance = max(1, len(rev_present))
                    findings.append(
                        TaxOverviewFinding(
                            line_code="summe_allgemeine_deckungsmittel",
                            column_pos=pos,
                            fiscal_year=col.fiscal_year,
                            printed_teur=rev_printed,
                            computed_teur=rev_computed,
                            tolerance_teur=tolerance,
                        )
                    )

        if levy_total_line is not None:
            if levy_printed is None:
                missing.append(f"missing amount for summe_umlagen ({col.fiscal_year})")
            else:
                levy_present = [
                    line.amounts_teur[pos] for line in levy_lines if pos in line.amounts_teur
                ]
                levy_computed = sum(levy_present)
                if levy_computed != levy_printed:
                    tolerance = max(1, len(levy_present))
                    findings.append(
                        TaxOverviewFinding(
                            line_code="summe_umlagen",
                            column_pos=pos,
                            fiscal_year=col.fiscal_year,
                            printed_teur=levy_printed,
                            computed_teur=levy_computed,
                            tolerance_teur=tolerance,
                        )
                    )

        if diff_line is not None:
            if diff_printed is None:
                missing.append(f"missing amount for differenz ({col.fiscal_year})")
            elif rev_printed is not None and levy_printed is not None:
                diff_computed = rev_printed - levy_printed
                if diff_computed != diff_printed:
                    findings.append(
                        TaxOverviewFinding(
                            line_code="differenz",
                            column_pos=pos,
                            fiscal_year=col.fiscal_year,
                            printed_teur=diff_printed,
                            computed_teur=diff_computed,
                            tolerance_teur=1,
                        )
                    )

    if table.problems or missing:
        status = "incomplete"
    elif any(not f.rounding for f in findings):
        status = "failed"
    elif findings:
        status = "rounding"
    else:
        status = "exact"

    return TaxOverviewVerdict(status=status, findings=findings, missing=missing)
