"""Neutral handover format for budget and financial-statement readers.

Defined once in the core package (``spec/readings/budget_reading.md``). Every
format reader (PDF, spreadsheet, CSV) fills these dataclasses, and every
application loader and table check consumes them without importing any reader.

Every read line (:class:`Row`, :class:`SubRow`, :class:`Item`) carries exactly
one 1-based source evidence reference: either ``page`` (for page-based
documents) or ``source_line`` (for line-based files such as CSV or
spreadsheets).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

ITEM_KINDS: frozenset[str] = frozenset({"account", "product", "subrow"})
SUBROW = re.compile(r"^(\d{1,2})([a-f])$")
ACCOUNT_ITEM_RE = re.compile(r"^\d{7}$")
PRODUCT_ITEM_RE = re.compile(r"^\d{5}$")


def validate_evidence(
    page: int | None,
    source_line: int | None,
    *,
    context: str = "entry",
) -> None:
    """Validate that exactly one of ``page`` or ``source_line`` is a positive integer."""
    if page is not None and (isinstance(page, bool) or not isinstance(page, int) or page < 1):
        msg = f"{context}: page must be a positive integer when set, got {page!r}"
        raise ValueError(msg)
    if source_line is not None and (
        isinstance(source_line, bool) or not isinstance(source_line, int) or source_line < 1
    ):
        msg = f"{context}: source_line must be a positive integer when set, got {source_line!r}"
        raise ValueError(msg)
    if (page is not None) == (source_line is not None):
        msg = (
            f"{context}: evidence requires exactly one of page or source_line "
            f"(got page={page!r}, source_line={source_line!r})"
        )
        raise ValueError(msg)


def classify_item_no(item_no: str) -> tuple[str, str | None, str | None]:
    """Classify a printed ``item_no`` into ``(item_kind, account, product)``.

    Proven across all archived municipal budget documents:
    - ``^\\d{1,2}[a-f]$`` (e.g. ``35a``..``35e``): model-form sub-row (``subrow``)
    - ``^\\d{7}$`` (e.g. ``4012000``, ``6927000``): single account (``account``)
    - ``^\\d{5}$`` (e.g. ``11120``, ``61100``): budget product (``product``)

    Raises:
        ValueError: If ``item_no`` does not match any of the three proven forms.
    """
    cleaned = item_no.strip()
    if SUBROW.fullmatch(cleaned):
        return ("subrow", None, None)
    if ACCOUNT_ITEM_RE.fullmatch(cleaned):
        return ("account", cleaned, None)
    if PRODUCT_ITEM_RE.fullmatch(cleaned):
        return ("product", None, cleaned)
    msg = (
        f"Cannot decide item_kind for item_no {item_no!r}: expected a 7-digit account, "
        "a 5-digit product, or a model-form sub-row code (such as '35a')"
    )
    raise ValueError(msg)


@dataclass(frozen=True)
class Column:
    """One amount column: its number, what it holds, and for which year."""

    number: int
    kind: str | None
    year: int | None
    centre: float = 0.0
    part: str | None = None


@dataclass
class Item:
    """An account or product line below a model-form row or in a form-free table.

    A blank cell of an item is no amount and stays out of ``amounts``; the
    check counts it as zero, and the row's printed amount confirms that.
    """

    number: str
    row: int | None
    page: int | None = None
    groups: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    amounts: dict[int, int] = field(default_factory=dict)
    comparison: int | None = None
    dashes: set[int] = field(default_factory=set)
    source_line: int | None = None
    item_kind: str | None = None
    account: str | None = None
    product: str | None = None

    def __post_init__(self) -> None:
        validate_evidence(self.page, self.source_line, context=f"Item({self.number!r})")
        if self.item_kind is not None:
            if self.item_kind not in ITEM_KINDS:
                allowed = ", ".join(sorted(ITEM_KINDS))
                msg = (
                    f"Item({self.number!r}): unsupported item_kind {self.item_kind!r}; "
                    f"expected one of ({allowed})"
                )
                raise ValueError(msg)
            if self.item_kind == "account":
                if self.account is None:
                    self.account = self.number
            elif self.item_kind == "product":
                if self.account is not None:
                    msg = f"Item({self.number!r}): product item cannot also set account"
                    raise ValueError(msg)
                if self.product is None:
                    self.product = self.number
            elif self.item_kind == "subrow" and (
                self.account is not None or self.product is not None
            ):
                msg = f"Item({self.number!r}): subrow item cannot set account or product"
                raise ValueError(msg)

    @property
    def label(self) -> str:
        """The item's label, its wrapped lines joined."""
        return " ".join(self.words)


@dataclass
class Row:
    """One numbered row of a partial plan or annual accounts statement, with its items."""

    number: int
    page: int | None = None
    groups: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    amounts: dict[int, int] = field(default_factory=dict)
    items: list[Item] = field(default_factory=list)
    operator: str | None = None
    comparison: int | None = None
    dashes: set[int] = field(default_factory=set)
    source_line: int | None = None

    def __post_init__(self) -> None:
        validate_evidence(self.page, self.source_line, context=f"Row({self.number})")

    @property
    def label(self) -> str:
        """The row's label, its wrapped lines joined."""
        return " ".join(self.words)


@dataclass
class SubRow:
    """An alphabetic sub-row of a financial statement (for example ``35a``)."""

    code: str
    page: int | None = None
    groups: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    amounts: dict[int, int] = field(default_factory=dict)
    operator: str | None = None
    comparison: int | None = None
    dashes: set[int] = field(default_factory=set)
    source_line: int | None = None

    def __post_init__(self) -> None:
        validate_evidence(self.page, self.source_line, context=f"SubRow({self.code!r})")

    @property
    def label(self) -> str:
        """The sub-row's label, its wrapped lines joined."""
        return " ".join(self.words)


@dataclass(frozen=True)
class Unit:
    """A budget unit as a document names it: level, key, product code, name."""

    level: str
    key: str | None
    code: str | None
    name: str


OVERALL_UNIT = Unit("", None, None, "")


@dataclass
class Table:
    """One partial, overall, annual-accounts, or form-free statement table.

    ``unit`` is the most specific unit the source names (``OVERALL_UNIT`` for an
    overall plan or annual accounts statement); ``parents`` are the units named
    above it, from the general down. ``extra`` holds non-breakdown items listed
    below a total row. ``form_free`` marks a table read without a state model
    form (flat product × account × amount rows in ``items`` and optional
    ``printed_totals`` per column).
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
    source_lines: list[int] = field(default_factory=list)
    form_free: bool = False
    items: list[Item] = field(default_factory=list)
    printed_totals: dict[int, int] = field(default_factory=dict)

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
        """Whether the table carries item-level lines."""
        return any(row.items for row in self.rows.values()) or bool(self.items)


@dataclass(frozen=True)
class TaxOverviewColumn:
    """One fiscal-year column of a preliminary-report tax overview table."""

    position: int
    fiscal_year: int
    printed_kind: str | None
    raw_kind: str | None
    footnote_marks: tuple[str, ...]
    centre: float = 0.0


@dataclass
class TaxOverviewLine:
    """One recognised line of a preliminary-report tax overview table."""

    code: str
    section: str
    is_total: bool
    label: str
    amounts_teur: dict[int, int] = field(default_factory=dict)


@dataclass
class TaxOverviewTable:
    """One parsed preliminary-report tax overview table (section 6 (1) no. 1 GemHVO)."""

    page: int
    unit_eur: int
    columns: list[TaxOverviewColumn]
    lines: list[TaxOverviewLine] = field(default_factory=list)
    footnotes: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class TaxOverviewReading:
    """Every preliminary-report tax overview table found across a document."""

    tables: list[TaxOverviewTable] = field(default_factory=list)
    unreadable_pages: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class Reading:
    """What a format reader hands over for one document."""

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
    source_lines: int = 0

    @property
    def document_kind(self) -> str | None:
        """The document kind inferred from the tables read, or ``None`` when empty."""
        if not self.tables:
            return None
        return self.tables[0].document_kind

    @property
    def year(self) -> int | None:
        """The single fiscal year of the document's tables, or ``None`` when none or mixed."""
        years = {table.year for table in self.tables if table.year is not None}
        return next(iter(years)) if len(years) == 1 else None

    @property
    def years(self) -> tuple[int, ...]:
        """All distinct fiscal years present across the document's tables, ascending."""
        return tuple(sorted({table.year for table in self.tables if table.year is not None}))
