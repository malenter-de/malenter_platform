"""The partial and supplementary plans of a budget, read from its pages.

A partial plan (`Teilergebnisplan`, `Teilfinanzplan`) is one table per budget
unit on one page or more. A supplementary budget (`- <n>.Nachtrag`) prints
partial plans and overall plans (`Ergebnisplan`, `Finanzplan`, with an empty
unit) in two forms. Yearly overall plans (`Ergebnisplan`, `Finanzplan`, both
dated and untitled with a year) and annual accounts (`Ergebnisrechnung`,
`Finanzrechnung`) are read directly alongside partial plans. The layouts follow
the state's model forms:

- a title: `<plan> <year>` for a yearly partial plan, or
  `<plan> <year> - <n>.Nachtrag` (with or without blanks after the dash or full
  stop) for a supplementary plan;
- the budget unit (omitted on overall plans), one line or more from the general
  to the specific: a level word, a key, a product code, a name (`Produktbudget
  120101 1.1.1.20 Haupt- und Personalamt`, or `Sachgebietsbudget 12 Hauptamt`
  over `Produktgruppe 111 Verwaltungssteuerung`); department and whole-budget
  totals (`Sachbereichs- / Sonderbudget`, `Gesamtbudget`) are units too;
- column headings and a column-number line:
  - yearly plans: a kind word over a year (`Ansatz` over `2026`), columns 1 to N
    (1 account groups, 2 row number, 3 label, 4 to N amounts);
  - four-column supplementary form: `bisheriger Ansatz`, `mehr`, `weniger`,
    `neuer Gesamtansatz` with the year over 4 and 7, columns 1 to 7 (`part`
    `previous`, `more`, `less`, `new`; empty `more`/`less` cells give no
    amount);
  - three-line supplementary form: printed columns (`Ansatz`, `Verpfl.Erm.`,
    `Planung` with years) each split vertically into `a)` (`previous`), `b)`
    (`change`, signed, optional), `c)` (`new`), numbered `1 2 3 4, 5, 6 ...`;
- the rows, each with its number, its account groups and label (which may wrap
  onto following lines, including `b)`/`c)` lines in the three-line form), and
  its amounts;
- items below a row, each opening its label with a number of five digits or
  more: the accounts a detailed plan breaks a row into (`4012000 Grundsteuer
  B`), or the products of a department's plan (`11184 KiTa`). Items below a
  total row are no breakdown of it: the general finance product lists its loans
  and repayments after its last total.

Pages whose text is drawn as Bézier curves with next to no characters (see
`Page.outlined`) are collected by page number in `Reading.outlined` without
text recognition.

The column-number line is the anchor: every position on the page is read
against it, so the reader needs no coordinates of its own. An amount belongs to
the column whose number stands at or left of its right edge, within one
column's width, because amounts are set flush right. Whatever does not fit is
reported as a problem of its table, never guessed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path

from budget_pdf.tax_overview import (
    TaxOverviewTable,
    _page_has_tax_overview_heading,
    parse_tax_overview_page,
)
from budget_pdf.text import UNKNOWN, Line, Page, Word, read_pages
from haushaltsrecht import StateProfile, get_state_profile

TITLES = {"Teilergebnisplan": "result", "Teilfinanzplan": "financial"}
OVERALL_TITLES = {"Ergebnisplan": "result", "Finanzplan": "financial"}
ACCOUNTS_TITLES = {"Ergebnisrechnung": "result", "Finanzrechnung": "financial"}
ALL_TITLES = {**TITLES, **OVERALL_TITLES}
TITLE = re.compile(
    r"^(Teilergebnisplan|Teilfinanzplan|Ergebnisplan|Finanzplan)\s+"
    r"((?:19|20)\d{2})(?:\s*[-–]\s*([1-9]\d*)\.\s*Nachtrag)?$"
)
BARE_TITLE = re.compile(r"^(Teilergebnisplan|Teilfinanzplan|Ergebnisplan|Finanzplan)$")
ACCOUNTS_TITLE = re.compile(r"^(Ergebnisrechnung|Finanzrechnung)\s+((?:19|20)\d{2})$")
# Statutory Muster 4 Teil B (investment list by project), not yet read (reserved for hh-projects).
PROJECT_LIST_TITLE = re.compile(
    r"^Teilfinanzplan(?:\s+(?:19|20)\d{2})?(?:\s*[,–-]\s*|\s+)B\.?(?:\s+.*)?$",
    re.IGNORECASE,
)
# Untitled continuation pages immediately following a Teilfinanzplan B opening page carry
# statutory investment-project list headings or account blocks (Muster 4 Teil B).
_PROJECT_LIST_CONTINUATION_RE = re.compile(
    r"(?:Investitionsmaßnahme|Maßnahm?en?\s+(?:Nr\.\s*)?\d|Maßname\s+Nr\.\s*\d|"
    r"Investitionsförderungsmaßnahmen|Investitionszuwend|"
    r"Einzahlungen\s+aus\s+Inve|Auszahlungen\s+aus\s+Investitionstätigkeit|"
    r"Summe\s+der\s+investiven)",
    re.IGNORECASE,
)
MEMO_PAGE_SKIP_REASON = "memo page (nachrichtlich)"
PROJECT_LIST_SKIP_REASON = "Teilfinanzplan B (project investment list; not yet read)"
INTENTIONAL_SKIP_REASONS: frozenset[str] = frozenset(
    {MEMO_PAGE_SKIP_REASON, PROJECT_LIST_SKIP_REASON}
)
KINDS = {
    "Ergebnis": "result",
    "Ist": "result",
    "Ansatz": "plan",
    "Planung": "plan",
    "Haushalts-jahr": "plan",
    "Haushalts-": "plan",
    "Haushaltsjahres": "plan",
    "Verpfl.": "commitment",
    "Verpfl.Erm.": "commitment",
    "Verpflichtungs-": "commitment",
    "Verpflichtungsermächtigung": "commitment",
    "ermächtigung": "commitment",
}
SECTION_SUBTITLES = {"laufende Verwaltungstätigkeit", "Investitionstätigkeit"}
TOP_LEVEL_WORDS = {"Sachbereich", "Budget"}
FOUR_COLUMN_PARTS = {
    "bisheriger": "previous",
    "mehr": "more",
    "weniger": "less",
    "neuer": "new",
    "Gesamtansatz": "new",
}
THREE_LINE_MARKS = {"a)": "previous", "b)": "change", "c)": "new"}
THREE_LINE_PARTS = ("previous", "change", "new")
YEAR = re.compile(r"^(19|20)\d{2}$")
AMOUNT = re.compile(r"^-?\d{1,3}(\.\d{3})*$")
CENT_AMOUNT = re.compile(r"^-?\d{1,3}(?:\.\d{3})*,\d{2}-?$")
GROUP = re.compile(r"^\d{2,4},?$")
GROUP_CLASS = re.compile(r"^\d{1,4},?$")
WRAPPED_GROUP_PREFIX = re.compile(r"^\d{2,4}\.+$")
ITEM = re.compile(r"^\d{5,8}$")
SUBROW = re.compile(r"^(\d{1,2})([a-f])$")
OPERATORS = {"+", "-", "=", "/", "+/-", "-/+"}
_FOOTNOTE_START = re.compile(r"^\d+\s+[A-ZÄÖÜ]")
_DIVIDER_FOOTER = re.compile(
    r"^(?:\d+(?:\s*/\s*\d+)?|Seite\s+\d+(?:\s+von\s+\d+)?|erstellt\s+am\b.*|\ufffd+)$",
    re.IGNORECASE,
)


def _parse_cent_amount(text: str) -> int:
    """Parse a German euro-and-cent amount (including trailing minus) into cents."""
    negative = text.startswith("-") or text.endswith("-")
    digits = text.strip("-").replace(".", "").replace(",", "")
    value = int(digits)
    return -value if negative else value


@dataclass(frozen=True)
class Column:
    """One amount column: its printed number, what it holds, and for which year."""

    number: int
    kind: str | None
    year: int | None
    centre: float
    part: str | None = None


@dataclass
class Item:
    """An account or product listed below a row; `row` is the row it follows.

    A blank cell of an item is no amount and stays out of `amounts`; the
    check counts it as zero, and the row's printed amount confirms that.
    """

    number: str
    row: int
    page: int
    groups: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    amounts: dict[int, int] = field(default_factory=dict)
    comparison: int | None = None
    dashes: set[int] = field(default_factory=set)

    @property
    def label(self) -> str:
        """The item's label, its wrapped lines joined."""
        return " ".join(self.words)


@dataclass
class Row:
    """One numbered row of a partial plan or annual accounts statement, with its items."""

    number: int
    page: int
    groups: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    amounts: dict[int, int] = field(default_factory=dict)
    items: list[Item] = field(default_factory=list)
    operator: str | None = None
    comparison: int | None = None
    dashes: set[int] = field(default_factory=set)

    @property
    def label(self) -> str:
        """The row's label, its wrapped lines joined."""
        return " ".join(self.words)


@dataclass
class SubRow:
    """An alphabetic sub-row of an annual accounts financial statement (e.g. `35a`)."""

    code: str
    page: int
    groups: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    amounts: dict[int, int] = field(default_factory=dict)
    operator: str | None = None
    comparison: int | None = None
    dashes: set[int] = field(default_factory=set)

    @property
    def label(self) -> str:
        """The sub-row's label, its wrapped lines joined."""
        return " ".join(self.words)


@dataclass(frozen=True)
class Unit:
    """A budget unit as a page names it: level, key, product code, name."""

    level: str
    key: str | None
    code: str | None
    name: str


OVERALL_UNIT = Unit("", None, None, "")


@dataclass
class Table:
    """One partial, overall or annual-accounts table over all its pages.

    `unit` is the most specific unit the page names (`Unit("", None, None, "")`
    for an overall plan or annual accounts statement); `parents` are the ones
    named above it, from the general down. `extra` holds the items listed below
    a total row, which are no breakdown of it. `notes` says what the reader
    placed from the page's own evidence where the page misprints it (a row
    number), without making the table incomplete.
    """

    statement: str
    year: int
    unit: Unit
    parents: list[Unit]
    columns: list[Column]
    rows: dict[int, Row] = field(default_factory=dict)
    pages: list[int] = field(default_factory=list)
    extra: list[Item] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    last: Row | Item | SubRow | None = None
    row: Row | None = None
    supplement: int | None = None
    overall: bool = False
    accounts: bool = False
    cents: bool = False
    bare_plan: bool = False
    comparison_column: int | None = None
    subrows: dict[str, SubRow] = field(default_factory=dict)

    @property
    def identity(self) -> tuple[str, int, Unit, tuple[Unit, ...], int | None, bool, bool]:
        """What makes a page part of this table."""
        return (
            self.statement,
            self.year,
            self.unit,
            tuple(self.parents),
            self.supplement,
            self.overall,
            self.accounts,
        )

    @property
    def document_kind(self) -> str:
        """The document kind this table belongs to."""
        if self.accounts:
            return "annual_accounts"
        if self.supplement is not None:
            return "supplementary_budget"
        return "budget_plan"

    @property
    def detailed(self) -> bool:
        """Whether the table breaks rows into items."""
        return any(row.items for row in self.rows.values())


@dataclass(frozen=True)
class Grid:
    """The positions of one page's columns, read from its column-number line."""

    groups: float
    rows: float
    amounts: list[Column]
    three_line: bool = False
    cents: bool = False
    comparison: Column | None = None
    swapped: bool = False
    allow_subrows: bool = False
    bare_plan: bool = False
    plan_year: int | None = None

    @property
    def data_columns(self) -> list[Column]:
        """The non-comparison columns whose amounts are emitted."""
        return [c for c in self.amounts if c.kind != "comparison"]

    @property
    def slots(self) -> tuple[float, ...]:
        """The horizontal centres of the printed amount columns."""
        cols = self.amounts[::3] if self.three_line else self.amounts
        return tuple(column.centre for column in cols)

    @property
    def spacing(self) -> float:
        """The distance between two printed amount columns."""
        return self.slots[1] - self.slots[0]

    @property
    def row_edge(self) -> float:
        """The right edge of the row-number column."""
        return self.rows + (self.rows - self.groups) / 2

    def is_group(self, word: Word) -> bool:
        """Whether a word stands in the account-group column."""
        mid = (self.groups + self.rows) / 2
        if self.swapped:
            if not GROUP.match(word.text):
                return False
            edge = self.groups + (self.groups - self.rows) / 2
            return mid < word.centre <= edge
        pattern = GROUP_CLASS if self.bare_plan else GROUP
        return word.centre <= mid and bool(pattern.match(word.text))

    def is_row(self, word: Word) -> bool:
        """Whether a word is a row number: one or two digits, flush right in its column."""
        if not (word.text.isdigit() and len(word.text) <= 2):
            return False
        mid = (self.groups + self.rows) / 2
        if self.swapped:
            return word.centre <= mid
        return word.centre > mid and word.x1 <= self.row_edge

    def is_overflow_row(self, word: Word) -> bool:
        """Whether a word is an Excel-style `####` overflow placeholder in the row-number column."""
        if len(word.text) < 3 or set(word.text) != {"#"}:
            return False
        mid = (self.groups + self.rows) / 2
        if self.swapped:
            return word.centre <= mid
        return word.centre > mid and word.x1 <= self.row_edge

    def is_subrow(self, word: Word) -> bool:
        """Whether a word is an alphabetic sub-row number (such as `35a`) in column 2."""
        return (
            (self.cents or self.allow_subrows)
            and not self.swapped
            and bool(SUBROW.match(word.text))
            and word.centre > (self.groups + self.rows) / 2
            and word.x1 <= self.row_edge + 6.0
        )

    def part_mark(self, word: Word) -> tuple[int, str] | None:
        """Return `(slot, part)` for a three-line mark (`a)`, `b)`, `c)`), or None."""
        if not self.three_line or word.text not in THREE_LINE_MARKS:
            return None
        for index, centre in enumerate(self.slots):
            if centre - self.spacing / 2 <= word.x0 < centre:
                return index, THREE_LINE_MARKS[word.text]
        return None

    def _slot_by_x(self, word: Word) -> int | None:
        if word.x1 <= self.slots[0]:
            return None
        for index in range(len(self.slots) - 1, -1, -1):
            centre = self.slots[index]
            if centre <= word.x1 < centre + self.spacing:
                return index
        return None

    def slot(self, word: Word) -> int | None:
        """Return the printed column index an amount word belongs to, or None."""
        pattern = CENT_AMOUNT if self.cents else AMOUNT
        if not pattern.match(word.text):
            return None
        return self._slot_by_x(word)

    def dash_column(self, word: Word) -> Column | None:
        """Return the column a lone `-` dash occupies in a cent table, or None."""
        if not self.cents or word.text != "-":
            return None
        index = self._slot_by_x(word)
        return None if index is None else self.amounts[index]

    def column(self, word: Word) -> Column | None:
        """Return the amount column a word belongs to, or None."""
        index = self.slot(word)
        return None if index is None else self.amounts[index]

    def three_line_column(self, slot: int, part: str) -> Column:
        """Return the sub-column for printed column `slot` and `part`."""
        return self.amounts[slot * 3 + THREE_LINE_PARTS.index(part)]


def title(
    lines: list[Line],
) -> tuple[int, str, int | None, int | None, bool, bool, bool] | None:
    """Return index, statement, year, supplement, overall, accounts and bare-title flag.

    Matches dated yearly and supplementary titles (`<plan> <year> [- <n>.Nachtrag]`),
    bare titles without a year (`Teilergebnisplan`, `Teilfinanzplan`, `Ergebnisplan`,
    `Finanzplan`), and annual accounts (`Ergebnisrechnung <year>`, `Finanzrechnung <year>`).
    """
    for index, line in enumerate(lines[:6]):
        match = TITLE.match(line.text)
        if match is not None:
            plan, year_text, supp_text = match.groups()
            overall = plan in OVERALL_TITLES
            supplement = int(supp_text) if supp_text is not None else None
            return index, ALL_TITLES[plan], int(year_text), supplement, overall, False, False
        bare_match = BARE_TITLE.match(line.text)
        if bare_match is not None:
            plan = bare_match.group(1)
            overall = plan in OVERALL_TITLES
            return index, ALL_TITLES[plan], None, None, overall, False, True
        acc_match = ACCOUNTS_TITLE.match(line.text)
        if acc_match is not None:
            stmt, year_text = acc_match.groups()
            return index, ACCOUNTS_TITLES[stmt], int(year_text), None, True, True, False
    return None


def _is_framework_unit_line(line: Line, profile: StateProfile) -> bool:
    """Whether a header line opens with a framework unit number or department key."""
    if not line.words or len(line.words) < 2:
        return False
    first = line.words[0].text
    fw = profile.product_framework
    return bool(
        fw.top_code_pattern.match(first)
        or fw.area_code_pattern.match(first)
        or fw.group_code_pattern.match(first)
        or fw.product_code_pattern.match(first)
    )


def _bare_units(lines: list[Line], profile: StateProfile) -> list[Unit]:
    """Read framework-numbered unit lines (`1 Sachbereich ...`, `1.1 ...`, `1.1.1 ...`)."""
    fw = profile.product_framework
    found: list[Unit] = []
    last_y: float | None = None
    last_h: float = 0.0
    for line in lines:
        text = line.text
        if (
            not line.words
            or text in SECTION_SUBTITLES
            or (text.startswith("(") and text.endswith(")"))
        ):
            continue
        first = line.words[0].text
        rest = " ".join(w.text for w in line.words[1:])
        if rest and fw.top_code_pattern.match(first):
            parts = rest.split(maxsplit=1)
            if len(parts) == 2 and parts[0] in TOP_LEVEL_WORDS:
                found.append(Unit(parts[0], first, None, parts[1]))
            else:
                found.append(Unit("Budget", first, None, rest))
            last_y, last_h = line.y0, max(line.y1 - line.y0, 1.0)
        elif rest and fw.area_code_pattern.match(first):
            code = "-".join(part.rstrip(".") for part in first.split("-"))
            found.append(Unit("Produktbereich", code.replace(".", ""), code, rest))
            last_y, last_h = line.y0, max(line.y1 - line.y0, 1.0)
        elif rest and fw.group_code_pattern.match(first):
            code = first.rstrip(".")
            found.append(Unit("Produktgruppe", code.replace(".", ""), code, rest))
            last_y, last_h = line.y0, max(line.y1 - line.y0, 1.0)
        elif rest and fw.product_code_pattern.match(first):
            code = first.rstrip(".")
            found.append(Unit("Produkt", code.replace(".", ""), code, rest))
            last_y, last_h = line.y0, max(line.y1 - line.y0, 1.0)
        elif any(w.text in KINDS for w in line.words) or text == "in EUR":
            break
        elif found and last_y is not None and last_y - line.y0 <= 2.0 * last_h:
            found[-1] = replace(found[-1], name=f"{found[-1].name} {text}")
            last_y = line.y0
        elif found:
            break
    return found


def units(
    lines: list[Line],
    *,
    bare: bool = False,
    profile: StateProfile,
) -> list[Unit]:
    """Read the budget units named between the title and the column headings.

    On standard plans (`bare=False`), unit lines have two columns: the level on
    the left, then key, code and name, which start where the first key or code
    of the page starts. On older bare-title plans (`bare=True`), unit lines
    open with their department or product-framework number and name.
    """
    if bare:
        return _bare_units(lines, profile)
    code_pattern = profile.product_framework.printed_code_pattern
    heading = []
    for line in lines:
        if any(
            w.text in KINDS or w.text in FOUR_COLUMN_PARTS or w.text == "bish." for w in line.words
        ):
            break
        heading.append(line.words)
    starts = [
        w.x0 for words in heading for w in words if w.text.isdigit() or code_pattern.match(w.text)
    ]
    if not starts:
        return []
    boundary = min(starts) - 2
    found: list[Unit] = []
    for words in heading:
        left = [w.text for w in words if w.x0 < boundary]
        right = [w.text for w in words if w.x0 >= boundary]
        if left and right:
            key = right.pop(0) if right[0].isdigit() else None
            code = right.pop(0).rstrip(".") if right and code_pattern.match(right[0]) else None
            found.append(Unit(" ".join(left), key, code, " ".join(right)))
        elif left and found and found[-1].level.endswith(("-", "/")):
            found[-1] = replace(found[-1], level=f"{found[-1].level} {' '.join(left)}")
        elif right and found:
            found[-1] = replace(found[-1], name=f"{found[-1].name} {' '.join(right)}")
    return found


def _three_line_grid(lines: list[Line], index: int, start: int) -> Grid | None:
    """Parse a three-line column-number line (`1 2 3 4, 5, 6 7, 8, 9 ...`) and its headings."""
    line = lines[index]
    words = [w.text for w in line.words]
    if len(words) < 5 or words[:3] != ["1", "2", "3"] or not any("," in w for w in words[3:]):
        return None
    tokens: list[tuple[str, Word]] = [
        (part, word) for word in line.words[3:] for part in word.text.split(",") if part
    ]
    if (
        len(tokens) < 6
        or len(tokens) % 3 != 0
        or [text for text, _ in tokens] != [str(n) for n in range(4, 4 + len(tokens))]
    ):
        return None
    centres = [(tokens[k][1].x0 + tokens[k + 2][1].x1) / 2 for k in range(0, len(tokens), 3)]
    spacing = centres[1] - centres[0]
    window = lines[max(start + 1, index - 6) : index]
    head_start = next(
        (i for i, above in enumerate(window) if any(w.text in KINDS for w in above.words)),
        0,
    )
    heads = [w for above in window[head_start:] for w in above.words]
    columns: list[Column] = []
    for slot, centre in enumerate(centres):
        near = [h for h in heads if abs(h.centre - centre) < spacing / 2]
        kind = next((KINDS[h.text] for h in near if h.text in KINDS), None)
        year = next((int(h.text) for h in near if YEAR.match(h.text)), None)
        base = 4 + 3 * slot
        for offset, part in enumerate(THREE_LINE_PARTS):
            columns.append(Column(base + offset, kind, year, centre, part))
    return Grid(line.words[0].centre, line.words[1].centre, columns, three_line=True)


def _six_column_grid(
    lines: list[Line], index: int, start: int, plan_year: int | None
) -> Grid | None:
    """Parse a six-column supplementary financial column-number line (`1..9`) and its headings."""
    line = lines[index]
    words = [w.text for w in line.words]
    if words != [str(col) for col in range(1, 10)]:
        return None
    numbers = line.words
    spacing = numbers[4].centre - numbers[3].centre
    window = lines[max(start + 1, index - 6) : index]
    heads = [w for above in window for w in above.words]
    columns: list[Column] = []
    for word in numbers[3:]:
        near = [h for h in heads if abs(h.centre - word.centre) < spacing / 2]
        texts = {h.text for h in near}
        if {"mehr", "weniger"} & texts:
            part: str | None = "change"
        elif {"bisheriger", "bish."} & texts:
            part = "previous"
        elif "neuer" in texts:
            part = "new"
        else:
            part = None
        if {"Verpflichtungs-", "ermächtigungen", "VE"} & texts:
            kind: str | None = "commitment"
        elif "Ansatz" in texts:
            kind = "plan"
        else:
            kind = None
        year = next((int(h.text) for h in near if YEAR.match(h.text)), plan_year)
        columns.append(Column(int(word.text), kind, year, word.centre, part))
    # If the middle `change` column of a 3-column group omits its kind word,
    # inherit the shared kind of its `previous` and `new` neighbours.
    for group_start in (0, 3):
        prev_col, change_col, new_col = columns[group_start : group_start + 3]
        if change_col.kind is None and prev_col.kind is not None and prev_col.kind == new_col.kind:
            columns[group_start + 1] = replace(change_col, kind=prev_col.kind)
    return Grid(numbers[0].centre, numbers[1].centre, columns)


def _classify_accounts_column(text: str, year: int) -> tuple[str | None, int | None]:
    """Return `(kind, column_year)` from the heading text above an annual accounts column."""
    low = text.lower()
    if "vorjahr" in low:
        return "result", year - 1
    if "vergleich" in low or "spalte" in low:
        return "comparison", year
    if "übertrag" in low or "mächti" in low or "gung" in low:
        return "carryover", year + 1
    if "fortge" in low or "ansatz" in low:
        return "plan", year
    if "ist" in low:
        return "result", year
    return None, None


def _accounts_grid(lines: list[Line], index: int, start: int, year: int) -> Grid | None:
    """Parse an annual accounts column-number line (`1..7` or `1..8`, with optional footnote digits)."""
    line = lines[index]
    words = [w.text for w in line.words]
    if len(words) < 7:
        return None
    if words[-5:] == ["4", "5", "6", "7", "8"]:
        n_amounts = 5
    elif words[-4:] == ["4", "5", "6", "7"]:
        n_amounts = 4
    else:
        return None
    pos_4 = len(words) - n_amounts
    if pos_4 < 3 or words[pos_4 - 1] != "3":
        return None
    if not words[0].startswith("1") or not words[1].startswith("2"):
        return None
    amount_words = line.words[pos_4:]
    spacing = amount_words[1].centre - amount_words[0].centre
    window = lines[start + 1 : index]
    heads = [w for above in window for w in above.words]
    columns: list[Column] = []
    comparison: Column | None = None
    for word in amount_words:
        near = [h for h in heads if abs(h.centre - word.centre) < spacing / 2]
        heading_text = " ".join(h.text for h in near)
        kind, col_year = _classify_accounts_column(heading_text, year)
        col = Column(int(word.text), kind, col_year, word.centre)
        columns.append(col)
        if kind == "comparison":
            comparison = col
    return Grid(
        line.words[0].centre,
        line.words[1].centre,
        columns,
        cents=True,
        comparison=comparison,
    )


def _yearly_grid(
    lines: list[Line],
    index: int,
    start: int,
    *,
    bare: bool,
    overall: bool,
    statement: str | None,
    profile: StateProfile,
) -> tuple[int, Grid] | None:
    """Parse a yearly plan column-number line (`1..9`, `1..10`, `1 2 3 5..9/10`, or split `1 2 3` / `4..9`)."""
    line = lines[index]
    words = [w.text for w in line.words]
    grid_end = index
    if words == ["1", "2", "3"] and index + 1 < len(lines):
        nxt = [w.text for w in lines[index + 1].words]
        if len(nxt) >= 6 and nxt == [str(n) for n in range(4, 4 + len(nxt))]:
            numbers = line.words + lines[index + 1].words
            grid_end = index + 1
        else:
            return None
    elif (len(words) >= 9 and words == [str(n) for n in range(1, len(words) + 1)]) or (
        len(words) >= 8
        and words[:3] == ["1", "2", "3"]
        and words[3:] == [str(n) for n in range(5, 5 + len(words) - 3)]
    ):
        numbers = line.words
    else:
        return None

    amount_words = numbers[3:]
    steps = [
        amount_words[i + 1].centre - amount_words[i].centre for i in range(len(amount_words) - 1)
    ]
    spacing = min(steps)

    # Collect heading words above `index`, stopping before any unit line or title.
    heading_lines: list[Line] = []
    limit = max(start + 1 if bare else 0, index - (7 if bare else 4))
    for back in range(index - 1, limit - 1, -1):
        above = lines[back]
        if bare and (_is_framework_unit_line(above, profile) or above.text in SECTION_SUBTITLES):
            break
        heading_lines.append(above)
    heads = [w for above in reversed(heading_lines) for w in above.words]

    # Build raw slots: include an unnumbered gap column (e.g. Verpflichtungsermächtigung
    # sitting between printed column numbers 6 and 7 in 2022 Teilfinanzplan).
    raw_slots: list[tuple[int | None, float]] = [
        (int(amount_words[0].text), amount_words[0].centre)
    ]
    has_unnumbered_gap = False
    for prev_w, next_w in pairwise(amount_words):
        if next_w.centre - prev_w.centre > 1.5 * spacing:
            mid_x = (prev_w.centre + next_w.centre) / 2
            near_mid = [h for h in heads if abs(h.centre - mid_x) < spacing / 2]
            if any(h.text in KINDS for h in near_mid):
                raw_slots.append((None, mid_x))
                has_unnumbered_gap = True
        raw_slots.append((int(next_w.text), next_w.centre))

    first_col_no = int(amount_words[0].text)
    columns: list[Column] = []
    plan_year: int | None = None
    for slot_idx, (printed_no, centre) in enumerate(raw_slots):
        near = [h for h in heads if abs(h.centre - centre) < spacing / 2]
        kind = next((KINDS[h.text] for h in near if h.text in KINDS), None)
        col_year = next((int(h.text) for h in near if YEAR.match(h.text)), None)
        if kind == "commitment":
            col_year = None
        if any("haushalts" in h.text.lower() for h in near) and col_year is not None:
            plan_year = col_year
        col_no = (
            first_col_no + slot_idx
            if has_unnumbered_gap
            else (printed_no or first_col_no + slot_idx)
        )
        columns.append(Column(col_no, kind, col_year, centre))

    # Inspect body lines below the grid to detect cents and swapped columns 1 & 2.
    body = lines[grid_end + 1 :]
    first_slot = columns[0].centre
    cents = False
    col1_c, col2_c = numbers[0].centre, numbers[1].centre
    mid_12 = (col1_c + col2_c) / 2
    col2_edge = col2_c + (col2_c - col1_c) / 2
    swapped_votes = 0
    normal_votes = 0
    c1_small: list[int] = []
    c2_small: list[int] = []
    prev_wrapped_group = False
    for body_line in body:
        if body_line.text.lower().startswith("nachrichtlich"):
            break
        c1_num: int | None = None
        c2_num: int | None = None
        has_content = False
        has_amounts = False
        starts_wrapped_group = False
        for w in body_line.words:
            if w.centre > col2_edge:
                has_content = True
            if w.x1 > first_slot and (AMOUNT.match(w.text) or CENT_AMOUNT.match(w.text)):
                has_amounts = True
                if CENT_AMOUNT.match(w.text):
                    cents = True
            if w.centre <= col2_edge and WRAPPED_GROUP_PREFIX.match(w.text):
                starts_wrapped_group = True
            if w.text.rstrip(",").isdigit():
                val = int(w.text.rstrip(","))
                if w.centre <= mid_12 and c1_num is None:
                    c1_num = val
                elif mid_12 < w.centre <= col2_edge and c2_num is None:
                    c2_num = val
        is_wrapped_continuation = (not has_content) or (prev_wrapped_group and not has_amounts)
        prev_wrapped_group = starts_wrapped_group
        if is_wrapped_continuation:
            continue
        max_row = profile.max_form_row
        if c1_num is not None and c2_num is not None:
            if 1 <= c1_num <= max_row and c2_num >= 40 and c1_num < c2_num:
                swapped_votes += 1
            elif 1 <= c2_num <= max_row and c1_num >= 40 and c2_num < c1_num:
                normal_votes += 1
        elif c1_num is not None and 1 <= c1_num <= max_row:
            c1_small.append(c1_num)
        elif c2_num is not None and 1 <= c2_num <= max_row:
            c2_small.append(c2_num)
    if swapped_votes != normal_votes:
        swapped = swapped_votes > normal_votes
    else:
        c1_rising = len(c1_small) >= 2 and all(a < b for a, b in pairwise(c1_small))
        c2_rising = len(c2_small) >= 2 and all(a < b for a, b in pairwise(c2_small))
        swapped = c1_rising and not c2_rising
    groups_c, rows_c = (col2_c, col1_c) if swapped else (col1_c, col2_c)
    allow_subrows = overall and statement == "financial"
    return grid_end, Grid(
        groups_c,
        rows_c,
        columns,
        cents=cents,
        swapped=swapped,
        allow_subrows=allow_subrows,
        bare_plan=bare,
        plan_year=plan_year,
    )


def grid(
    lines: list[Line],
    *,
    supplement: int | None = None,
    accounts: bool = False,
    start: int = 0,
    year: int | None = None,
    bare: bool = False,
    overall: bool = False,
    statement: str | None = None,
    profile: StateProfile,
) -> tuple[int, Grid] | None:
    """Find the column-number line and the headings above it.

    Returns:
        The index of the column-number line and the page's grid, or None
        when the page has no such line.
    """
    for index, line in enumerate(lines):
        if index <= start:
            continue
        words = [w.text for w in line.words]
        if accounts:
            if year is None:
                return None
            acc = _accounts_grid(lines, index, start, year)
            if acc is not None:
                return index, acc
            continue
        if supplement is None:
            yearly = _yearly_grid(
                lines,
                index,
                start,
                bare=bare,
                overall=overall,
                statement=statement,
                profile=profile,
            )
            if yearly is not None:
                return yearly
            continue
        if words == ["1", "2", "3", "4", "5", "6", "7"]:
            numbers = line.words
            spacing = numbers[4].centre - numbers[3].centre
            heads = [w for above in lines[max(0, index - 4) : index] for w in above.words]
            parts: list[str | None] = []
            years: list[int | None] = []
            for word in numbers[3:]:
                near = [h for h in heads if abs(h.centre - word.centre) < spacing / 2]
                part = next(
                    (FOUR_COLUMN_PARTS[h.text] for h in near if h.text in FOUR_COLUMN_PARTS), None
                )
                col_year = next((int(h.text) for h in near if YEAR.match(h.text)), None)
                parts.append(part)
                years.append(col_year)
            shared_year = years[0] if years[0] is not None and years[0] == years[3] else None
            columns = [
                Column(
                    int(word.text),
                    "plan" if part is not None else None,
                    shared_year if shared_year is not None else col_year,
                    word.centre,
                    part,
                )
                for word, part, col_year in zip(numbers[3:], parts, years, strict=True)
            ]
            return index, Grid(numbers[0].centre, numbers[1].centre, columns)
        six_col = _six_column_grid(lines, index, start, year)
        if six_col is not None:
            return index, six_col
        three_line = _three_line_grid(lines, index, start)
        if three_line is not None:
            return index, three_line
    return None


@dataclass
class Parsed:
    """One line split into its parts."""

    row: int | None = None
    overflow_row: str | None = None
    subrow: str | None = None
    item: str | None = None
    operator: str | None = None
    groups: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    amounts: dict[int, int] = field(default_factory=dict)
    comparison: int | None = None
    dashes: set[int] = field(default_factory=set)
    twice: list[int] = field(default_factory=list)
    marks: dict[int, str] = field(default_factory=dict)
    unmarked_amounts: bool = False
    bad_marks: bool = False
    stray: list[str] = field(default_factory=list)
    unknown_amounts: list[str] = field(default_factory=list)


def _parse_left(word: Word, layout: Grid, parsed: Parsed) -> None:
    """Classify a word left of the amount columns as row, subrow, item, group or label word."""
    if (
        parsed.row is None
        and parsed.overflow_row is None
        and parsed.subrow is None
        and parsed.item is None
        and not parsed.words
    ):
        if layout.is_row(word):
            parsed.row = int(word.text)
        elif layout.is_overflow_row(word):
            parsed.overflow_row = word.text
        elif layout.is_subrow(word):
            parsed.subrow = word.text
        elif ITEM.match(word.text):
            parsed.item = word.text
        elif layout.is_group(word):
            parsed.groups.append(word.text.rstrip(","))
        elif word.text == "=" and parsed.operator is None:
            parsed.operator = "="
        elif word.text not in OPERATORS:
            parsed.words.append(word.text)
    elif word.text in OPERATORS:
        if (
            parsed.operator is None
            and (
                parsed.row is not None
                or parsed.overflow_row is not None
                or parsed.subrow is not None
            )
            and not parsed.words
        ):
            parsed.operator = word.text
    elif (
        layout.swapped
        and (parsed.row is not None or parsed.overflow_row is not None)
        and not parsed.words
        and layout.is_group(word)
    ):
        parsed.groups.append(word.text.rstrip(","))
    elif (
        layout.cents
        and not layout.bare_plan
        and (parsed.row is not None or parsed.subrow is not None)
        and not parsed.words
        and word.text.isdigit()
        and len(word.text) == 1
    ):
        # Annual accounts print superscript footnote digits (such as `5` on row 22
        # in 2019–2023) that land on the row line before the label words.
        return
    else:
        parsed.words.append(word.text)


def parse(line: Line, layout: Grid) -> Parsed:
    """Split a line into row number or item number, groups, label words and amounts."""
    parsed = Parsed()
    left_edge = layout.slots[0] - layout.spacing / 2
    if not layout.three_line:
        for word in line.words:
            if (column := layout.column(word)) is not None:
                value = (
                    _parse_cent_amount(word.text)
                    if layout.cents
                    else int(word.text.replace(".", ""))
                )
                if column.kind == "comparison":
                    if parsed.comparison is not None:
                        parsed.twice.append(column.number)
                    parsed.comparison = value
                else:
                    if column.number in parsed.amounts:
                        parsed.twice.append(column.number)
                    parsed.amounts[column.number] = value
            elif (dash_col := layout.dash_column(word)) is not None:
                parsed.dashes.add(dash_col.number)
            elif UNKNOWN in word.text and word.x0 >= left_edge:
                parsed.unknown_amounts.append(word.text)
            else:
                _parse_left(word, layout, parsed)
        return parsed
    for word in line.words:
        if (marked := layout.part_mark(word)) is not None:
            slot, part = marked
            if slot in parsed.marks and parsed.marks[slot] != part:
                parsed.bad_marks = True
            parsed.marks[slot] = part
        elif (slot := layout.slot(word)) is not None:
            part = parsed.marks.get(slot)
            if part is None:
                parsed.unmarked_amounts = True
            else:
                column = layout.three_line_column(slot, part)
                if column.number in parsed.amounts:
                    parsed.twice.append(column.number)
                parsed.amounts[column.number] = int(word.text.replace(".", ""))
        elif word.x0 < left_edge:
            _parse_left(word, layout, parsed)
        elif UNKNOWN in word.text:
            parsed.unknown_amounts.append(word.text)
        else:
            parsed.stray.append(word.text)
    return parsed


def first_row(lines: list[Line], layout: Grid) -> int | None:
    """Return the first row number on a page, which tells a new table from a continued one.

    On annual accounts pages, a repeated row header at the top of a continued
    page carries no amounts and does not start a new table.
    """
    for line in lines:
        if (layout.bare_plan or layout.allow_subrows) and line.text.lower().startswith(
            "nachrichtlich"
        ):
            break
        p = parse(line, layout)
        if p.row is not None:
            if (
                layout.cents
                and not layout.bare_plan
                and not p.amounts
                and not p.dashes
                and p.comparison is None
            ):
                continue
            return p.row
    return None


def _unknown_words(words: list[str]) -> list[str]:
    """Return every word carrying an unknown character."""
    return [word for word in words if UNKNOWN in word]


def _fills_gap(number: int, previous: int, table: Table, below: list[Parsed]) -> bool:
    """Whether a row printed with the number of the row above it is the row that is missing.

    Row numbers rise by one down a page. A row printed as `n` right after
    row `n`, with no row `n + 1` read and row `n + 2` the next one below it on
    the same page, can only be row `n + 1`: every other reading leaves a gap
    the form does not have. The plans 2021 and 2023 print row 39 of the
    general finance product's financial plan as 38.
    """
    following = next((p.row for p in below if p.row is not None), None)
    return number == previous and number + 1 not in table.rows and following == number + 2


def read_rows(
    table: Table,
    page: Page,
    lines: list[Line],
    layout: Grid,
    *,
    profile: StateProfile,
) -> None:
    """Read the rows below the column-number line into the table.

    A line with a row number starts a row, one with an item number an item
    of the row above; a line without either, close below and without
    amounts, continues the row or item above (its label or its account
    groups), also across a page break. A line with amounts but neither
    number is a memo line ("Nachrichtlich") or a page footer; it is not
    read, and ends the label above it, unless it continues an open row or
    item whose amounts sit on its wrapped line. A row printed with the number
    of the row above it is read as the missing row below it when the page
    leaves no other reading (`_fills_gap`), and noted in `Table.notes`. An
    unnumbered total row (`= ...`) is placed by its label and position
    between numbered rows, and noted in `Table.notes`.
    """
    current = table.last
    last_y: float | None = None
    previous = max(table.rows) if table.bare_plan and table.rows else 0
    pending_groups: list[str] = []
    pending_words: list[str] = []
    pending_amounts: dict[int, int] = {}
    pending_twice: list[int] = []
    pending_unknown: list[str] = []
    pending_y: float | None = None
    form_totals = profile.totals(
        table.statement, overall=table.overall, accounts=table.accounts, rows=table.rows
    )
    if table.accounts:
        required = [c for c in layout.data_columns if c.kind in ("result", "plan")]
    elif table.bare_plan:
        required = [c for c in layout.amounts if c.kind != "commitment"]
    elif table.supplement is None:
        required = layout.amounts
    else:
        required = [c for c in layout.amounts if c.part in ("previous", "new")]
    body_lines: list[Line] = []
    for line in lines:
        if (
            table.bare_plan or (table.overall and table.supplement is None)
        ) and line.text.lower().startswith("nachrichtlich"):
            break
        body_lines.append(line)
    parsed_lines = [parse(line, layout) for line in body_lines]
    for index, (line, parsed) in enumerate(zip(body_lines, parsed_lines, strict=True)):
        has_amounts = bool(parsed.amounts or parsed.unknown_amounts)
        if (
            table.accounts
            and parsed.row is not None
            and parsed.row in table.rows
            and not has_amounts
            and not parsed.dashes
            and parsed.comparison is None
        ):
            # Repeated row header at the top of a continued detailed page.
            previous = parsed.row
            current = table.row = table.rows[parsed.row]
            last_y = line.y0
            continue
        if (
            parsed.row is None
            and parsed.subrow is None
            and parsed.item is None
            and parsed.operator == "="
            and not table.accounts
        ):
            following = next((p.row for p in parsed_lines[index + 1 :] if p.row is not None), None)
            placed = profile.place_unnumbered_total(
                table.statement,
                " ".join(parsed.words),
                previous,
                following,
                table.rows,
                overall=table.overall,
            )
            if placed is not None:
                parsed.row = placed
                table.notes.append(f"page {page.number}: row {placed} placed by label")
        if parsed.overflow_row is not None:
            following = next((p.row for p in parsed_lines[index + 1 :] if p.row is not None), None)
            if previous > 0 and previous + 1 not in table.rows and following == previous + 2:
                table.notes.append(
                    f"page {page.number}: row {previous + 1} printed as {parsed.overflow_row}"
                )
                parsed.row = previous + 1
            else:
                table.problems.append(
                    f"page {page.number}: unplaceable row marker {parsed.overflow_row!r}"
                )
        if (
            parsed.row is not None
            and has_amounts
            and _fills_gap(parsed.row, previous, table, parsed_lines[index + 1 :])
        ):
            table.notes.append(f"page {page.number}: row {previous + 1} printed as {parsed.row}")
            parsed.row = previous + 1
        if parsed.row is not None and parsed.row <= previous:
            # Row numbers rise down a page; a smaller one is part of a label,
            # unless the line carries amounts: then the source misnumbered the
            # row, and what follows it belongs to no row this reader knows.
            if has_amounts:
                table.problems.append(
                    f"page {page.number}: row number {parsed.row} again after {previous}"
                )
                table.row = None
            parsed.words.insert(0, str(parsed.row))
            parsed.row = None
        line_h = max(line.y1 - line.y0, 1.0)
        gap = None if last_y is None else last_y - line.y0
        close = gap is None or gap <= 1.5 * line_h
        last_y = line.y0
        if parsed.row is not None:
            if pending_y is not None and pending_y - line.y0 <= 1.5 * line_h:
                if pending_groups or pending_words:
                    parsed.groups = pending_groups + parsed.groups
                    parsed.words = pending_words + parsed.words
                if pending_amounts and not parsed.amounts:
                    parsed.amounts = dict(pending_amounts)
                    parsed.twice = pending_twice + parsed.twice
                    parsed.unknown_amounts = pending_unknown + parsed.unknown_amounts
            pending_groups, pending_words = [], []
            pending_amounts, pending_twice, pending_unknown = {}, [], []
            pending_y = None
            previous = parsed.row
            if parsed.twice:
                table.problems.append(f"row {parsed.row}: two amounts in column {parsed.twice}")
            if parsed.bad_marks or parsed.unmarked_amounts:
                table.problems.append(f"row {parsed.row}: unmarked amount on page {page.number}")
            if parsed.stray:
                table.problems.append(
                    f"row {parsed.row}: unexpected text {parsed.stray} in amount area on page {page.number}"
                )
            if parsed.unknown_amounts:
                table.problems.append(
                    f"page {page.number}: row {parsed.row}: unknown shape in amount "
                    f"({', '.join(parsed.unknown_amounts)})"
                )
            if page.decoded:
                bad_label = _unknown_words(parsed.words)
                if bad_label:
                    table.notes.append(
                        f"page {page.number}: row {parsed.row}: unknown shape in label "
                        f"({' '.join(bad_label)})"
                    )
            if not layout.three_line and not table.bare_plan:
                missing = [c.number for c in required if c.number not in parsed.amounts]
                if missing:
                    table.problems.append(f"row {parsed.row}: no amount in column {missing}")
            if parsed.row in table.rows:
                first = table.rows[parsed.row].page
                table.problems.append(f"row {parsed.row} twice, pages {first} and {page.number}")
                current = table.row = None
                continue
            current = table.row = Row(
                parsed.row,
                page.number,
                parsed.groups,
                parsed.words,
                parsed.amounts,
                operator=parsed.operator,
                comparison=parsed.comparison,
                dashes=parsed.dashes,
            )
            table.rows[parsed.row] = table.row
        elif parsed.subrow is not None:
            pending_groups, pending_words = [], []
            pending_amounts, pending_twice, pending_unknown = {}, [], []
            pending_y = None
            if parsed.twice:
                table.problems.append(f"row {parsed.subrow}: two amounts in column {parsed.twice}")
            if parsed.unknown_amounts:
                table.problems.append(
                    f"page {page.number}: row {parsed.subrow}: unknown shape in amount "
                    f"({', '.join(parsed.unknown_amounts)})"
                )
            if page.decoded:
                bad_label = _unknown_words(parsed.words)
                if bad_label:
                    table.notes.append(
                        f"page {page.number}: row {parsed.subrow}: unknown shape in label "
                        f"({' '.join(bad_label)})"
                    )
            if not table.bare_plan:
                missing = [c.number for c in required if c.number not in parsed.amounts]
                if missing:
                    table.problems.append(f"row {parsed.subrow}: no amount in column {missing}")
            subrow = SubRow(
                parsed.subrow,
                page.number,
                parsed.groups,
                parsed.words,
                parsed.amounts,
                operator=parsed.operator,
                comparison=parsed.comparison,
                dashes=parsed.dashes,
            )
            table.subrows[parsed.subrow] = subrow
            current = subrow
        elif parsed.item is not None:
            pending_groups, pending_words = [], []
            pending_amounts, pending_twice, pending_unknown = {}, [], []
            pending_y = None
            if table.row is None:
                table.problems.append(f"page {page.number}: item {parsed.item} below no row")
                current = None
                continue
            if parsed.twice:
                table.problems.append(f"item {parsed.item}: two amounts in column {parsed.twice}")
            if parsed.stray:
                table.problems.append(
                    f"item {parsed.item}: unexpected text {parsed.stray} in amount area on page {page.number}"
                )
            if parsed.unknown_amounts:
                table.problems.append(
                    f"page {page.number}: item {parsed.item}: unknown shape in amount "
                    f"({', '.join(parsed.unknown_amounts)})"
                )
            if page.decoded:
                bad_label = _unknown_words(parsed.words)
                if bad_label:
                    table.notes.append(
                        f"page {page.number}: item {parsed.item}: unknown shape in label "
                        f"({' '.join(bad_label)})"
                    )
            current = Item(
                parsed.item,
                table.row.number,
                page.number,
                parsed.groups,
                parsed.words,
                parsed.amounts,
                comparison=parsed.comparison,
                dashes=parsed.dashes,
            )
            if table.row.number in form_totals:
                table.extra.append(current)
            else:
                table.row.items.append(current)
        elif layout.three_line and parsed.marks:
            pending_groups, pending_words = [], []
            pending_amounts, pending_twice, pending_unknown = {}, [], []
            pending_y = None
            if (
                current is None
                or isinstance(current, SubRow)
                or "previous" in parsed.marks.values()
            ):
                table.problems.append(f"page {page.number}: part line below no row")
                current = None
                continue
            if parsed.bad_marks or parsed.unmarked_amounts:
                table.problems.append(
                    f"page {page.number}: unmarked amount on row {current.number}"
                )
            if parsed.stray:
                table.problems.append(
                    f"row {current.number}: unexpected text {parsed.stray} in amount area on page {page.number}"
                )
            if parsed.unknown_amounts:
                table.problems.append(
                    f"page {page.number}: row {current.number}: unknown shape in amount "
                    f"({', '.join(parsed.unknown_amounts)})"
                )
            duplicates = list(parsed.twice)
            for col_no, amount in parsed.amounts.items():
                if col_no in current.amounts:
                    duplicates.append(col_no)
                current.amounts[col_no] = amount
            if duplicates:
                table.problems.append(f"row {current.number}: two amounts in column {duplicates}")
            current.groups += parsed.groups
            current.words += parsed.words
        elif parsed.amounts or parsed.unmarked_amounts or parsed.unknown_amounts:
            if (
                table.bare_plan
                and current is not None
                and not current.amounts
                and close
                and not parsed.unmarked_amounts
                and (parsed.words or not parsed.groups)
            ):
                pending_groups, pending_words = [], []
                pending_amounts, pending_twice, pending_unknown = {}, [], []
                pending_y = None
                if parsed.twice:
                    label_id = current.code if isinstance(current, SubRow) else current.number
                    table.problems.append(f"row {label_id}: two amounts in column {parsed.twice}")
                if parsed.unknown_amounts:
                    label_id = current.code if isinstance(current, SubRow) else current.number
                    table.problems.append(
                        f"page {page.number}: row {label_id}: unknown shape in amount "
                        f"({', '.join(parsed.unknown_amounts)})"
                    )
                current.amounts.update(parsed.amounts)
                current.groups += parsed.groups
                current.words += parsed.words
            elif table.bare_plan and not parsed.unmarked_amounts and not parsed.words:
                # Vertically centred amounts on a wrapped account-group line just above its row.
                if pending_y is not None and pending_y - line.y0 <= 1.5 * line_h:
                    pending_groups += parsed.groups
                else:
                    pending_groups = list(parsed.groups)
                    pending_words = []
                pending_amounts = dict(parsed.amounts)
                pending_twice = list(parsed.twice)
                pending_unknown = list(parsed.unknown_amounts)
                pending_y = line.y0
                current = None
            else:
                pending_groups, pending_words = [], []
                pending_amounts, pending_twice, pending_unknown = {}, [], []
                pending_y = None
                current = None
        elif (
            current is not None
            and close
            and (
                not table.bare_plan
                or (not current.amounts and (parsed.words or not current.groups))
                or (parsed.groups and not parsed.words and gap is not None and gap < line_h)
            )
        ):
            if page.decoded:
                bad_wrap = _unknown_words(parsed.words)
                if bad_wrap:
                    label_id = current.code if isinstance(current, SubRow) else current.number
                    table.notes.append(
                        f"page {page.number}: row {label_id}: unknown shape in label "
                        f"({' '.join(bad_wrap)})"
                    )
            current.groups += parsed.groups
            current.words += parsed.words
        elif table.bare_plan and (parsed.groups or parsed.words):
            # Bottom-aligned cell: wrapped groups or label lines sitting closely above the next row.
            if pending_y is not None and pending_y - line.y0 <= 1.5 * line_h:
                pending_groups += parsed.groups
                pending_words += parsed.words
            else:
                pending_groups = list(parsed.groups)
                pending_words = list(parsed.words)
            pending_y = line.y0
            current = None
        else:
            pending_groups, pending_words = [], []
            pending_amounts, pending_twice, pending_unknown = {}, [], []
            pending_y = None
            current = None
    table.last = current


@dataclass
class Reading:
    """What was read from a document: its tables, and the pages that failed."""

    tables: list[Table] = field(default_factory=list)
    skipped: list[tuple[int, str]] = field(default_factory=list)
    outlined: list[int] = field(default_factory=list)
    tax_overviews: list[TaxOverviewTable] = field(default_factory=list)
    tax_overview_unreadable: list[tuple[int, str]] = field(default_factory=list)
    pages: int = 0
    repaired: int = 0
    unknown: int = 0
    alphabet_size: int = 0
    dropped_shapes: list[tuple[str, ...]] = field(default_factory=list)

    @property
    def document_kind(self) -> str | None:
        """The document kind inferred from the tables read, or None when no tables were read."""
        if not self.tables:
            return None
        return self.tables[0].document_kind

    @property
    def year(self) -> int | None:
        """The fiscal year of the document's tables, or None when none or mixed."""
        years = {table.year for table in self.tables}
        return next(iter(years)) if len(years) == 1 else None


def _check_decoded_units(table: Table, page: Page, found: list[Unit]) -> None:
    """Report any unknown shape in the budget unit lines of a decoded outline page.

    An unknown shape in a unit's level, key or code stays a problem (`incomplete`);
    one in the unit's name alone keeps U+FFFD and becomes a note (`Table.notes`).
    """
    if not page.decoded:
        return
    for unit in found:
        id_fields = [f for f in (unit.level, unit.key, unit.code) if f and UNKNOWN in f]
        if id_fields:
            table.problems.append(
                f"page {page.number}: unknown shape in unit ({' '.join(id_fields)})"
            )
        if unit.name and UNKNOWN in unit.name:
            table.notes.append(f"page {page.number}: unknown shape in unit ({unit.name})")


def _normalize_negative_expenses(
    table: Table,
    *,
    profile: StateProfile,
) -> None:
    """Flip expenses and outflows printed negative to the positive sign the model forms expect."""
    if not table.bare_plan or table.accounts or table.supplement is not None:
        return
    exp_rows = profile.expense_rows(table.statement, overall=table.overall, rows=table.rows)
    commitment_cols = {c.number for c in table.columns if c.kind == "commitment"}
    if table.statement == "result":
        if table.overall:
            total_exp_rows = {profile.overall_result.expenses}
        else:
            partial_form = profile.partial_result_form(
                extended=profile.is_extended_partial_result(table.rows)
            )
            total_exp_rows = {partial_form.expenses}
    else:
        total_exp_rows = {
            profile.partial_financial.operating_out,
            profile.partial_financial.investing_out,
        }
    total_vals = [
        v
        for rno in total_exp_rows
        if rno in table.rows
        for cno, v in table.rows[rno].amounts.items()
        if cno not in commitment_cols and v != 0
    ]
    if total_vals:
        is_negative = all(v < 0 for v in total_vals)
    else:
        comp_vals = [
            v
            for rno in exp_rows
            if rno in table.rows
            for cno, v in table.rows[rno].amounts.items()
            if cno not in commitment_cols and v != 0
        ]
        is_negative = bool(comp_vals) and all(v < 0 for v in comp_vals)
    negate_cols: set[int] = set()
    if is_negative:
        negate_cols.update(c.number for c in table.columns if c.number not in commitment_cols)
    for cno in commitment_cols:
        comm_vals = [
            table.rows[rno].amounts[cno]
            for rno in exp_rows
            if rno in table.rows
            and cno in table.rows[rno].amounts
            and table.rows[rno].amounts[cno] != 0
        ]
        if comm_vals and all(v < 0 for v in comm_vals):
            negate_cols.add(cno)
    if not negate_cols:
        return
    for rno in exp_rows:
        row = table.rows.get(rno)
        if row is None:
            continue
        for cno in negate_cols:
            if cno in row.amounts:
                row.amounts[cno] = -row.amounts[cno]
        for item in row.items:
            for cno in negate_cols:
                if cno in item.amounts:
                    item.amounts[cno] = -item.amounts[cno]


def _is_project_list_page(lines: list[Line]) -> bool:
    """Return whether ``lines`` opens a statutory Teilfinanzplan B (project investment list)."""
    top = lines[:10]
    if any("inhaltsverzeichnis" in ln.text.lower() for ln in top):
        return False
    return any(PROJECT_LIST_TITLE.match(ln.text.strip()) for ln in top)


def _is_project_list_continuation(lines: list[Line]) -> bool:
    """Return whether ``lines`` is an untitled continuation page of Teilfinanzplan B."""
    top = lines[:12]
    if any("inhaltsverzeichnis" in ln.text.lower() for ln in top):
        return False
    return any(_PROJECT_LIST_CONTINUATION_RE.search(ln.text) for ln in top)


def _is_memo_page_without_grid(
    page: Page,
    *,
    start: int,
    overall: bool,
    accounts: bool,
) -> bool:
    """Return whether a statement-titled page without a column grid is a memo page."""
    if not (accounts or overall):
        return False
    header_slice = page.lines[start + 1 : min(len(page.lines), start + 15)]
    return any("nachrichtlich" in ln.text.lower() for ln in header_slice)


def classify_non_statement_page(
    page: Page,
    *,
    start: int,
    overall: bool,
    accounts: bool,
    bare: bool,
) -> str | None:
    """Classify a statement-titled page without a column-number line by rule.

    Returns ``"footnotes"``, ``"toc"``, or ``"divider"`` when the page is
    genuinely not a statement table, or ``None`` when the page carries figures
    or looks like an unread statement table (which must go to
    :attr:`Reading.skipped`). Memo pages are never excused here.
    """
    lines = page.lines
    title_text = lines[start].text
    after = lines[start + 1 :]
    header_slice = lines[start + 1 : min(len(lines), start + 15)]

    if accounts:
        has_eur_header = any("in EUR" in ln.text for ln in header_slice)
        has_cent_amounts = any(CENT_AMOUNT.match(w.text) for ln in after for w in ln.words)
        if not has_eur_header and not has_cent_amounts:
            body_after_months = [ln for ln in after if not ln.text.lower().startswith("monate:")]
            if body_after_months and _FOOTNOTE_START.match(body_after_months[0].text):
                return "footnotes"

    if not overall or accounts:
        return None

    if bare and start > 0:
        section_lines = {ln.text.strip() for ln in lines}
        has_eur_header = any("in EUR" in ln.text for ln in lines)
        has_cent_amounts = any(CENT_AMOUNT.match(w.text) for ln in lines for w in ln.words)
        if (
            not has_eur_header
            and not has_cent_amounts
            and len(section_lines & set(OVERALL_TITLES)) >= 2
        ):
            return "toc"

    if len(lines) <= 4:
        title_word = title_text.split()[0]
        other_lines = [ln for idx, ln in enumerate(lines) if idx != start]
        if all(
            _DIVIDER_FOOTER.match(ln.text.strip())
            or (
                ln.text.strip().startswith(title_word)
                and not any(w.text in KINDS for w in ln.words)
                and not any(AMOUNT.match(w.text) or CENT_AMOUNT.match(w.text) for w in ln.words)
            )
            for ln in other_lines
        ):
            return "divider"

    return None


def read_tables(
    pages: Iterable[Page],
    *,
    profile: StateProfile,
) -> Reading:
    """Read every yearly partial, overall, supplementary and annual-accounts table from a document.

    A page continues a table of the last three with the same identity
    (statement, year, unit, parents, supplement and overall flag), so a page
    printed out of order still finds its table; a page that starts again at
    row 1 begins a table of its own, as a detailed plan does after its
    summary. A page whose title names a statement (partial, overall or annual
    accounts) and is not classified as a non-statement page (divider, table of
    contents or footnote sheet) but whose unit or columns cannot be found is
    listed in `skipped` with the reason, never dropped silently; so are memo
    pages and project lists, which are left out on purpose
    (`INTENTIONAL_SKIP_REASONS`).
    Outlined pages (`Page.outlined`) are collected by number in
    `Reading.outlined`.
    """
    reading = Reading()
    tables = reading.tables
    in_project_list = False
    for page in pages:
        reading.pages += 1
        reading.repaired += page.repaired
        reading.unknown += page.unknown
        if page.alphabet_size > reading.alphabet_size:
            reading.alphabet_size = page.alphabet_size
        if page.dropped_shapes and not reading.dropped_shapes:
            reading.dropped_shapes = list(page.dropped_shapes)
        if page.outlined:
            in_project_list = False
            reading.outlined.append(page.number)
            continue
        if _is_project_list_page(page.lines):
            in_project_list = True
            reading.skipped.append((page.number, PROJECT_LIST_SKIP_REASON))
            continue
        named = title(page.lines)
        if named is None:
            if in_project_list and _is_project_list_continuation(page.lines):
                reading.skipped.append((page.number, PROJECT_LIST_SKIP_REASON))
                continue
            in_project_list = False
            has_tax_heading, _ = _page_has_tax_overview_heading(page, profile=profile)
            if has_tax_heading:
                tax_table = parse_tax_overview_page(page, profile=profile)
                if tax_table is None:
                    reading.tax_overview_unreadable.append(
                        (
                            page.number,
                            "§ 6 Abs. 1 Nr. 1 GemHVO heading without readable table text",
                        )
                    )
                else:
                    reading.tax_overviews.append(tax_table)
            if page.decoded:
                reading.skipped.append((page.number, "unrecognised title on outlined page"))
            continue
        in_project_list = False
        start, statement, year, supplement, overall, accounts, bare = named
        layout = grid(
            page.lines,
            supplement=supplement,
            accounts=accounts,
            start=start,
            year=year,
            bare=bare,
            overall=overall,
            statement=statement,
            profile=profile,
        )
        if accounts and layout is not None:
            header_slice = page.lines[start + 1 : layout[0]]
            if any("nachrichtlich" in ln.text.lower() for ln in header_slice):
                reading.skipped.append((page.number, MEMO_PAGE_SKIP_REASON))
                continue
        if layout is None:
            if _is_memo_page_without_grid(page, start=start, overall=overall, accounts=accounts):
                reading.skipped.append((page.number, MEMO_PAGE_SKIP_REASON))
                continue
            if (
                classify_non_statement_page(
                    page,
                    start=start,
                    overall=overall,
                    accounts=accounts,
                    bare=bare,
                )
                is not None
            ):
                continue
            found = (
                [OVERALL_UNIT]
                if overall
                else units(page.lines[start + 1 :], bare=bare, profile=profile)
            )
            reason = "no budget unit" if not found else "no column-number line"
            reading.skipped.append((page.number, reason))
            continue
        index, columns = layout
        if year is None:
            year = columns.plan_year
        if year is None:
            reading.skipped.append((page.number, "no plan year"))
            continue
        body = page.lines[index + 1 :]
        if overall and not accounts and body and body[0].text.lower().startswith("nachrichtlich"):
            reading.skipped.append((page.number, MEMO_PAGE_SKIP_REASON))
            continue
        header_end = index
        found = (
            [OVERALL_UNIT]
            if overall
            else units(page.lines[start + 1 : header_end], bare=bare, profile=profile)
        )
        if not found:
            reading.skipped.append((page.number, "no budget unit"))
            continue
        data_columns = columns.data_columns if accounts else columns.amounts
        identity = (statement, year, found[-1], tuple(found[:-1]), supplement, overall, accounts)
        table = next((t for t in reversed(tables[-3:]) if t.identity == identity), None)
        starts_at = first_row(body, columns)
        if table is not None and starts_at == 1 and starts_at in table.rows:
            table = None
        if table is not None:
            if [c.number for c in table.columns] != [c.number for c in data_columns]:
                table.problems.append(
                    f"page {page.number}: other columns than page {table.pages[0]}"
                )
        else:
            table = Table(
                statement,
                year,
                found[-1],
                found[:-1],
                data_columns,
                supplement=supplement,
                overall=overall,
                accounts=accounts,
                cents=columns.cents,
                bare_plan=bare,
                comparison_column=(
                    columns.comparison.number if columns.comparison is not None else None
                ),
            )
            tables.append(table)
            unknown = [c.number for c in columns.amounts if c.kind is None]
            if unknown:
                table.problems.append(
                    f"page {page.number}: columns {unknown} have no known heading"
                )
        _check_decoded_units(table, page, found)
        table.pages.append(page.number)
        read_rows(table, page, body, columns, profile=profile)
    seen_bare: dict[
        tuple[tuple[str, int, Unit, tuple[Unit, ...], int | None, bool, bool], bool], int
    ] = {}
    for table in tables:
        table.rows = dict(sorted(table.rows.items()))
        if table.bare_plan:
            required = [c.number for c in table.columns if c.kind != "commitment"]
            for row in table.rows.values():
                if not row.amounts:
                    continue
                missing = [col for col in required if col not in row.amounts]
                if missing:
                    table.problems.append(f"row {row.number}: no amount in column {missing}")
            _normalize_negative_expenses(table, profile=profile)
            if not table.overall and table.pages:
                key = (table.identity, table.detailed)
                first_page = seen_bare.get(key)
                if first_page is not None:
                    unit_label = " ".join(p for p in (table.unit.level, table.unit.key) if p)
                    table.problems.append(
                        f"page {table.pages[0]}: duplicate {table.statement} table for "
                        f"{unit_label} (already on page {first_page})"
                    )
                else:
                    seen_bare[key] = table.pages[0]
        if table.supplement is not None and any(c.part == "change" for c in table.columns):
            required = [c.number for c in table.columns if c.part in ("previous", "new")]
            for row in table.rows.values():
                missing = [col for col in required if col not in row.amounts]
                if missing:
                    table.problems.append(f"row {row.number}: no amount in column {missing}")
    return reading


def read_document(path: Path, *, state: str) -> Reading:
    """Read a budget PDF file end-to-end using the statutory profile for ``state``."""
    profile = get_state_profile(state)
    return read_tables(read_pages(path), profile=profile)
