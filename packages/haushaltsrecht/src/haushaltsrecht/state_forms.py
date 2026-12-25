"""Schleswig-Holstein statutory municipal budget forms, accounts and product framework.

Single source of truth for the state's model-form semantics used across
``budget_pdf`` and ``haushalt``:

- named rows, totals, closing roles, and cash rows for each model form
  (GemHVO-Doppik SH Muster 1 to 4, annual accounts §§ 45 and 46, and the
  preliminary-report tax overview § 6 Abs. 1 Nr. 1);
- row mappings between partial plans (26- and 27-row variants), overall plans,
  and annual accounts;
- statutory financing account groups and row labels (VV-Kontenrahmen SH);
- product-framework code patterns and formatting (VV-Produktrahmen SH);
- canonical word catalogue and row/account mappings for § 6 Abs. 1 Nr. 1 GemHVO.

Plain data plus small pure functions — one entry per form, each carrying its
statutory ``source`` citation; no class hierarchy, no plugin mechanism, and no
dependency on PDF parsing or the database.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, Literal


class InvalidFrameworkCodeError(ValueError):
    """Raised when a unit's product-framework code or key does not fit the state's framework."""

    def __init__(self, code: str, message: str, *, unit: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.unit = unit


# ---------------------------------------------------------------------------
# Model-form data entries (one entry per statutory form, each with its source)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PartialResultForm:
    """Statutory row layout of a partial result plan (Muster 3, 26- or 27-row variant)."""

    name: str
    source: str
    statement: Literal["result"]
    income: int
    of_which_discretionary: int
    global_expense_reduction: int | None
    expenses: int
    financial_income: int
    financial_expenses: int
    result_before_internal: int
    internal_income: int
    internal_expenses: int
    result: int
    last_row: int
    totals: tuple[int, ...]
    outflow_rows: tuple[int, ...]

    @property
    def summary_rows(self) -> tuple[int, int, int]:
        """Return ``(income, expenses, result)`` row numbers."""
        return (self.income, self.expenses, self.result)

    @property
    def summary_fields(self) -> tuple[tuple[str, int], ...]:
        """Return ``(field_name, row_no)`` pairs for result summary figures."""
        return (
            ("income", self.income),
            ("expenses", self.expenses),
            ("result", self.result),
        )


@dataclass(frozen=True)
class OverallResultForm:
    """Statutory row layout of an overall result plan (Muster 1) or Ergebnisrechnung (§ 45)."""

    name: str
    source: str
    statement: Literal["result"]
    income: int
    personnel_expenses: int
    expenses: int
    financial_income: int
    financial_expenses: int
    result: int
    closing_start_row: int
    extended_closing_last_row: int
    summable_rows: tuple[int, ...]
    outflow_rows: tuple[int, ...]
    negated_rows: frozenset[int]
    closing_roles_standard: Mapping[int, str]
    closing_roles_extended: Mapping[int, str]

    @property
    def summary_rows(self) -> tuple[int, int, int]:
        """Return ``(income, expenses, result)`` row numbers."""
        return (self.income, self.expenses, self.result)

    @property
    def summary_fields(self) -> tuple[tuple[str, int], ...]:
        """Return ``(field_name, row_no)`` pairs for overall/accounts result summary figures."""
        return (
            ("income", self.income),
            ("expenses", self.expenses),
            ("result", self.result),
        )


@dataclass(frozen=True)
class FinancialForm:
    """Statutory row layout of a financial plan (Muster 2 / 4) or Finanzrechnung (§ 46)."""

    name: str
    source: str
    statement: Literal["financial"]
    operating_in: int
    operating_out: int
    operating: int
    investing_in: int
    investing_out: int
    investing: int
    balance: int
    borrowing: int
    loan_return: int
    cash_credit_in: int
    repayment: int
    loan_grant: int
    cash_credit_out: int
    financing_balance: int
    cash_change: int | None
    cash_opening: int | None
    cash_other_out: int | None
    cash_other_in: int | None
    cash_closing: int | None
    last_row: int
    totals: tuple[int, ...]
    outflow_rows: tuple[int, ...]
    summable_rows: tuple[int, ...]
    whole_only_balance_subrows: tuple[str, ...]
    total_subrows: frozenset[str]
    negated_rows: frozenset[int]

    @property
    def financing_in_rows(self) -> tuple[int, int, int]:
        """Return the inflow row numbers of the financing block (borrowing, returns, cash credits)."""
        return (self.borrowing, self.loan_return, self.cash_credit_in)

    @property
    def financing_out_rows(self) -> tuple[int, int, int]:
        """Return the outflow row numbers of the financing block (repayments, loans, cash credits)."""
        return (self.repayment, self.loan_grant, self.cash_credit_out)

    @property
    def financing_base_rows(self) -> tuple[int, ...]:
        """Return the six non-total financing rows (rows 37 to 42)."""
        return (*self.financing_in_rows, *self.financing_out_rows)

    @property
    def financing_rows(self) -> frozenset[int]:
        """Return all rows of the financing block including its balance (rows 37 to 43)."""
        return frozenset((*self.financing_base_rows, self.financing_balance))

    @property
    def cash_carry_rows(self) -> tuple[int, ...]:
        """Return the non-total cash rows carried beside cash change and closing (rows 45 to 47)."""
        if self.cash_opening is None or self.cash_other_out is None or self.cash_other_in is None:
            return ()
        return (self.cash_opening, self.cash_other_out, self.cash_other_in)

    @property
    def summary_fields(self) -> tuple[tuple[str, int], ...]:
        """Return ``(field_name, row_no)`` pairs for financial summary figures."""
        return (
            ("operating_in", self.operating_in),
            ("operating_out", self.operating_out),
            ("operating", self.operating),
            ("investing_in", self.investing_in),
            ("investing_out", self.investing_out),
            ("investing", self.investing),
            ("balance", self.balance),
            ("borrowing", self.borrowing),
            ("repayment", self.repayment),
        )


@dataclass(frozen=True)
class TaxOverviewLineSpec:
    """Canonical specification of one statutory line in the § 6 (1) no. 1 GemHVO table."""

    code: str
    section: str
    is_total: bool
    label_de: str
    label_en: str
    budget_row: int | None
    account: str | None
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class TaxOverviewForm:
    """Statutory layout of the § 6 (1) no. 1 GemHVO tax overview."""

    name: str
    source: str
    revenue_total_code: str
    levy_total_code: str
    balance_code: str


@dataclass(frozen=True)
class ProductFrameworkSpec:
    """Statutory numbering pattern of the state's municipal product framework."""

    name: str
    source: str
    code_pattern: re.Pattern[str]
    heading_code_pattern: re.Pattern[str]
    numeric_key_pattern: re.Pattern[str]
    group_part_count: int
    top_code_pattern: re.Pattern[str]
    area_code_pattern: re.Pattern[str]
    group_code_pattern: re.Pattern[str]
    product_code_pattern: re.Pattern[str]
    printed_code_pattern: re.Pattern[str]
    area_range_pattern: re.Pattern[str] | None = None


PARTIAL_RESULT_FORM = PartialResultForm(
    name="partial_result",
    source="GemHVO-Doppik SH, Muster 3 (Teilergebnisplan, 26 rows)",
    statement="result",
    income=10,
    of_which_discretionary=17,
    global_expense_reduction=None,
    expenses=18,
    financial_income=20,
    financial_expenses=21,
    result_before_internal=23,
    internal_income=24,
    internal_expenses=25,
    result=26,
    last_row=26,
    totals=(10, 18, 19, 22, 23, 26),
    outflow_rows=(11, 12, 13, 14, 15, 16, 17, 18, 21, 25),
)

PARTIAL_RESULT_27_FORM = PartialResultForm(
    name="partial_result_27",
    source=(
        "GemHVO-Doppik SH, Muster 3 (Teilergebnisplan, 27 rows with "
        "§ 26 Abs. 1 Satz 3 GemHVO global expense reduction)"
    ),
    statement="result",
    income=10,
    of_which_discretionary=17,
    global_expense_reduction=18,
    expenses=19,
    financial_income=21,
    financial_expenses=22,
    result_before_internal=24,
    internal_income=25,
    internal_expenses=26,
    result=27,
    last_row=27,
    totals=(10, 19, 20, 23, 24, 27),
    outflow_rows=(11, 12, 13, 14, 15, 16, 17, 18, 19, 22, 26),
)

OVERALL_RESULT_FORM = OverallResultForm(
    name="overall_result",
    source="GemHVO-Doppik SH, Muster 1 (Ergebnisplan)",
    statement="result",
    income=10,
    personnel_expenses=11,
    expenses=17,
    financial_income=19,
    financial_expenses=20,
    result=22,
    closing_start_row=23,
    extended_closing_last_row=25,
    summable_rows=tuple(range(1, 23)),
    outflow_rows=(11, 12, 13, 14, 15, 16, 17, 20),
    negated_rows=frozenset(),
    closing_roles_standard={
        23: "reserve_drawdown",
        24: "result_after_reserve",
    },
    closing_roles_extended={
        23: "global_expense_reduction",
        24: "reserve_drawdown",
        25: "result_after_reserve",
    },
)

ACCOUNTS_RESULT_FORM = OverallResultForm(
    name="accounts_result",
    source="GemHVO-Doppik SH, § 45 (Jahresabschluss – Ergebnisrechnung)",
    statement="result",
    income=10,
    personnel_expenses=11,
    expenses=17,
    financial_income=19,
    financial_expenses=20,
    result=22,
    closing_start_row=23,
    extended_closing_last_row=25,
    summable_rows=tuple(range(1, 23)),
    outflow_rows=(11, 12, 13, 14, 15, 16, 17, 20),
    # Row 20 is printed with a trailing minus sign in annual accounts; API views
    # normalise it to a positive outflow magnitude matching ``sign = -1``.
    negated_rows=frozenset({20}),
    closing_roles_standard=OVERALL_RESULT_FORM.closing_roles_standard,
    closing_roles_extended=OVERALL_RESULT_FORM.closing_roles_extended,
)

_PARTIAL_FINANCIAL_OUTFLOW_ROWS: tuple[int, ...] = (
    *range(10, 17),
    *range(27, 35),
    40,
    41,
    42,
)
_OVERALL_FINANCIAL_OUTFLOW_ROWS: tuple[int, ...] = (*_PARTIAL_FINANCIAL_OUTFLOW_ROWS, 46)

PARTIAL_FINANCIAL_FORM = FinancialForm(
    name="partial_financial",
    source="GemHVO-Doppik SH, Muster 4 (Teilfinanzplan)",
    statement="financial",
    operating_in=9,
    operating_out=16,
    operating=17,
    investing_in=26,
    investing_out=34,
    investing=35,
    balance=36,
    borrowing=37,
    loan_return=38,
    cash_credit_in=39,
    repayment=40,
    loan_grant=41,
    cash_credit_out=42,
    financing_balance=43,
    cash_change=None,
    cash_opening=None,
    cash_other_out=None,
    cash_other_in=None,
    cash_closing=None,
    last_row=43,
    totals=(9, 16, 17, 26, 34, 35, 36, 43),
    outflow_rows=_PARTIAL_FINANCIAL_OUTFLOW_ROWS,
    summable_rows=tuple(range(1, 44)),
    whole_only_balance_subrows=(),
    total_subrows=frozenset(),
    negated_rows=frozenset(),
)

OVERALL_FINANCIAL_FORM = FinancialForm(
    name="overall_financial",
    source="GemHVO-Doppik SH, Muster 2 (Finanzplan)",
    statement="financial",
    operating_in=9,
    operating_out=16,
    operating=17,
    investing_in=26,
    investing_out=34,
    investing=35,
    balance=36,
    borrowing=37,
    loan_return=38,
    cash_credit_in=39,
    repayment=40,
    loan_grant=41,
    cash_credit_out=42,
    financing_balance=43,
    cash_change=44,
    cash_opening=45,
    cash_other_out=46,
    cash_other_in=47,
    cash_closing=48,
    last_row=48,
    totals=(9, 16, 17, 26, 34, 35, 36, 43, 44, 48),
    outflow_rows=_OVERALL_FINANCIAL_OUTFLOW_ROWS,
    summable_rows=tuple(range(1, 44)),
    # Third-party funds (35c, 35e) stand only in the overall plan, yet its row 36
    # includes them; leaf sums for row 36 are compared without them.
    whole_only_balance_subrows=("35c", "35e"),
    # Sub-row 35c ("Saldo aus durchlaufenden Geldern") is a balance total even
    # when the PDF prints it without a leading "=".
    total_subrows=frozenset({"35c"}),
    negated_rows=frozenset(),
)

ACCOUNTS_FINANCIAL_FORM = FinancialForm(
    name="accounts_financial",
    source="GemHVO-Doppik SH, § 46 (Jahresabschluss – Finanzrechnung)",
    statement="financial",
    operating_in=9,
    operating_out=16,
    operating=17,
    investing_in=26,
    investing_out=34,
    investing=35,
    balance=36,
    borrowing=37,
    loan_return=38,
    cash_credit_in=39,
    repayment=40,
    loan_grant=41,
    cash_credit_out=42,
    financing_balance=43,
    cash_change=44,
    cash_opening=45,
    cash_other_out=46,
    cash_other_in=47,
    cash_closing=48,
    last_row=48,
    totals=(9, 16, 17, 26, 34, 35, 36, 43, 44, 48),
    outflow_rows=_OVERALL_FINANCIAL_OUTFLOW_ROWS,
    summable_rows=tuple(range(1, 44)),
    whole_only_balance_subrows=("35c", "35e"),
    total_subrows=frozenset({"35c"}),
    # Financing outflow rows 40 to 42 print with a trailing minus sign in annual
    # accounts; API views normalise them to positive outflow magnitudes.
    negated_rows=frozenset({40, 41, 42}),
)

# ---------------------------------------------------------------------------
# Statutory financing accounts & chart-of-accounts rules (VV-Kontenrahmen SH)
# ---------------------------------------------------------------------------

# Statutory account-group prefixes (Kontengruppen) of the financial plan's
# optional financing block (rows 37 to 42, Muster 2 / 4 of Schleswig-Holstein).
# Detailed partial plans whose software omits rows 37 to 43 print these
# account items directly below row 36.
FINANCING_ACCOUNT_GROUPS: Mapping[str, int] = {
    "692": PARTIAL_FINANCIAL_FORM.borrowing,
    "695": PARTIAL_FINANCIAL_FORM.loan_return,
    "693": PARTIAL_FINANCIAL_FORM.cash_credit_in,
    "792": PARTIAL_FINANCIAL_FORM.repayment,
    "795": PARTIAL_FINANCIAL_FORM.loan_grant,
    "793": PARTIAL_FINANCIAL_FORM.cash_credit_out,
}

# Account-group prefix -> (financial row number, sign in row 43 financing balance).
FINANCING_ACCOUNT_SIGNS: Mapping[str, tuple[int, int]] = {
    prefix: (row_no, 1 if row_no in PARTIAL_FINANCIAL_FORM.financing_in_rows else -1)
    for prefix, row_no in FINANCING_ACCOUNT_GROUPS.items()
}

# Statutory German row labels of rows 37 to 42 (Muster 2 / 4 of
# Schleswig-Holstein), used when a partial plan prints only the financing
# account items below row 36 without printing the numbered row lines.
# German labels stay verbatim because they mirror the statutory model form.
FINANCING_ROW_LABELS: Mapping[int, str] = {
    PARTIAL_FINANCIAL_FORM.borrowing: (
        "Aufnahme von Krediten für Investitionen und Investitionsförderungsmaßnahmen"
    ),
    PARTIAL_FINANCIAL_FORM.loan_return: (
        "Einzahlungen aus Rückflüssen von Darlehen aus der Anlage liquider Mittel"
    ),
    PARTIAL_FINANCIAL_FORM.cash_credit_in: "Aufnahme von Kassenkrediten (ohne Kontokorrent)",
    PARTIAL_FINANCIAL_FORM.repayment: (
        "Tilgung von Krediten für Investitionen und Investitionsförderungsmaßnahmen"
    ),
    PARTIAL_FINANCIAL_FORM.loan_grant: (
        "Auszahlungen aus der Gewährung von Darlehen zur Anlage liquider Mittel"
    ),
    PARTIAL_FINANCIAL_FORM.cash_credit_out: "Tilgung von Kassenkrediten (ohne Kontokorrent)",
}

# First digit of outgoing account numbers per statement (VV-Kontenrahmen SH:
# class 5 = Aufwendungen, class 7 = Auszahlungen).
OUTFLOW_ACCOUNT_CLASS: Mapping[str, str] = {
    "result": "5",
    "financial": "7",
}

# Account-group prefixes of memo lines for internal charges printed below
# "Nachrichtlich:" on overall result statements (VV-Kontenrahmen SH: 48/58).
INTERNAL_MEMO_ACCOUNT_GROUPS: Mapping[str, str] = {
    "48": "internal_in",
    "58": "internal_out",
}


def financing_row_for_account(item_no: str | None) -> int | None:
    """Return the financial-plan row (37..42) for a financing account number, or None.

    Matches six-to-eight-digit account numbers whose three-digit account-group
    prefix belongs to the statutory financing block (``692``, ``695``, ``693``,
    ``792``, ``795``, ``793``). Five-digit product numbers are ignored.
    """
    if item_no is None or len(item_no) < 6 or not item_no.isdigit():
        return None
    return FINANCING_ACCOUNT_GROUPS.get(item_no[:3])


def financing_group_and_sign(account: str) -> tuple[int, int] | None:
    """Return ``(row_no, sign)`` for a 7-digit statutory financing account, or None."""
    if len(account) != 7 or not account.isdigit():
        return None
    return FINANCING_ACCOUNT_SIGNS.get(account[:3])


def compute_financing_balance(amounts_by_row: Mapping[int, int]) -> int:
    """Compute the financing balance row (row 43) from financing rows 37..42."""
    return sum(amounts_by_row.get(r, 0) for r in PARTIAL_FINANCIAL_FORM.financing_in_rows) - sum(
        amounts_by_row.get(r, 0) for r in PARTIAL_FINANCIAL_FORM.financing_out_rows
    )


def compute_overall_cash_closing(amounts_by_row: Mapping[int, int]) -> int:
    """Compute the overall financial plan's closing cash row (row 48) from rows 44..47."""
    assert OVERALL_FINANCIAL_FORM.cash_change is not None
    assert OVERALL_FINANCIAL_FORM.cash_opening is not None
    assert OVERALL_FINANCIAL_FORM.cash_other_out is not None
    assert OVERALL_FINANCIAL_FORM.cash_other_in is not None
    return (
        amounts_by_row.get(OVERALL_FINANCIAL_FORM.cash_change, 0)
        + amounts_by_row.get(OVERALL_FINANCIAL_FORM.cash_opening, 0)
        - amounts_by_row.get(OVERALL_FINANCIAL_FORM.cash_other_out, 0)
        + amounts_by_row.get(OVERALL_FINANCIAL_FORM.cash_other_in, 0)
    )


# ---------------------------------------------------------------------------
# Row mappings between partial plans, overall plans and annual accounts
# ---------------------------------------------------------------------------

# Map overall result plan rows (Muster 1: 1..22) to partial result plan rows
# (Muster 3, 26-row form: inserts row 17 "davon Verfügungsmittel").
OVERALL_TO_PARTIAL_RESULT_ROWS_26: Mapping[int, int] = {
    **{r: r for r in range(1, PARTIAL_RESULT_FORM.of_which_discretionary)},
    17: 18,
    18: 19,
    19: 20,
    20: 21,
    21: 22,
    22: 23,
}

# Map overall result plan rows (Muster 1: 1..22) to 27-row partial result plan
# rows (inserts row 17 "davon Verfügungsmittel" and row 18 "Globale
# Minderaufwendungen").
OVERALL_TO_PARTIAL_RESULT_ROWS_27: Mapping[int, int] = {
    **{r: r for r in range(1, PARTIAL_RESULT_27_FORM.of_which_discretionary)},
    17: 19,
    18: 20,
    19: 21,
    20: 22,
    21: 23,
    22: 24,
}

# Map non-total kind rows of the 26-row partial result plan (Muster 3) to their
# corresponding row in the overall result plan / annual accounts (Muster 1).
# Internal-transfer rows (24, 25) have no numbered row in Muster 1.
PARTIAL_TO_OVERALL_RESULT_KIND_ROWS: Mapping[int, int] = {
    **{r: r for r in range(1, PARTIAL_RESULT_FORM.income)},
    **{
        r: r
        for r in range(
            PARTIAL_RESULT_FORM.income + 1,
            PARTIAL_RESULT_FORM.of_which_discretionary,
        )
    },
    PARTIAL_RESULT_FORM.financial_income: OVERALL_RESULT_FORM.financial_income,
    PARTIAL_RESULT_FORM.financial_expenses: OVERALL_RESULT_FORM.financial_expenses,
}


def partial_result_form(*, extended: bool = False) -> PartialResultForm:
    """Return the 27-row or standard 26-row partial result form entry."""
    return PARTIAL_RESULT_27_FORM if extended else PARTIAL_RESULT_FORM


def is_extended_partial_result(row_nos: Collection[int]) -> bool:
    """Return whether a partial result table uses the 27-row variant (with row 18)."""
    return PARTIAL_RESULT_27_FORM.last_row in row_nos


def all_result_summary_rows() -> tuple[int, ...]:
    """Return the sorted union of overall and partial result summary rows for SQL parameters."""
    return tuple(sorted({*OVERALL_RESULT_FORM.summary_rows, *PARTIAL_RESULT_FORM.summary_rows}))


def is_total_subrow(statement: str, subrow_code: str) -> bool:
    """Return whether ``subrow_code`` is a statutory balance sub-row of ``statement``."""
    return statement == "financial" and subrow_code in OVERALL_FINANCIAL_FORM.total_subrows


def accounts_negated_rows(statement: str) -> frozenset[int]:
    """Return annual-accounts rows printed negative whose API views expose positive magnitudes."""
    if statement == "result":
        return ACCOUNTS_RESULT_FORM.negated_rows
    if statement == "financial":
        return ACCOUNTS_FINANCIAL_FORM.negated_rows
    return frozenset()


def overall_to_partial_result_row(row_no: int, *, extended: bool = False) -> int | None:
    """Map an overall result row (Muster 1: 1..22) to its partial-plan row (26- or 27-row)."""
    mapping = OVERALL_TO_PARTIAL_RESULT_ROWS_27 if extended else OVERALL_TO_PARTIAL_RESULT_ROWS_26
    return mapping.get(row_no)


def partial_to_overall_result_kind_row(row_no: int) -> int | None:
    """Map a 26-row partial result kind row to its overall/accounts row, or None if absent."""
    return PARTIAL_TO_OVERALL_RESULT_KIND_ROWS.get(row_no)


def map_partial_result_row(
    row_no: int,
    *,
    source_extended: bool,
    target_extended: bool,
) -> int | None:
    """Translate a partial result row between the 26-row and 27-row Muster 3 forms."""
    inserted = PARTIAL_RESULT_27_FORM.global_expense_reduction
    assert inserted is not None
    if source_extended and not target_extended:
        if row_no == inserted:
            return None
        return row_no - 1 if row_no > inserted else row_no
    if not source_extended and target_extended:
        return row_no + 1 if row_no >= inserted else row_no
    return row_no


def partial_to_overall_result_row_key(row_no: int, *, has_of_which: bool) -> str | None:
    """Map a partial result plan row number to the proof's overall-plan row key.

    The 26-row partial form inserts row 17 ("davon Verfügungsmittel"), shifting
    rows 18..23 down by one relative to Muster 1 rows 17..22, and places
    internal charges in rows 24 and 25.
    """
    if not has_of_which or row_no < PARTIAL_RESULT_FORM.of_which_discretionary:
        return str(row_no)
    if row_no == PARTIAL_RESULT_FORM.internal_income:
        return "internal_in"
    if row_no == PARTIAL_RESULT_FORM.internal_expenses:
        return "internal_out"
    if PARTIAL_RESULT_FORM.of_which_discretionary < row_no < PARTIAL_RESULT_FORM.internal_income:
        return str(row_no - 1)
    return None


# ---------------------------------------------------------------------------
# Overall closing rows (Muster 1) & cash rows (Muster 2)
# ---------------------------------------------------------------------------

# German statutory wording fragments identifying Muster 1 closing rows below
# row 22 (kept in German because they match printed German budget plans).
_CLOSING_RESERVE_WORDS: tuple[str, ...] = (
    "ausgleichsrücklage",
    "ausgleichsruecklage",
    "inanspruchnahme",
)
_CLOSING_RESULT_PREFIX = "jahresergebnis"
_CLOSING_RESULT_UNDER_PREFIX = "jahresergebnis unter"
_CLOSING_GLOBAL_CUT_FRAGMENT = "minderaufw"
_CLOSING_GLOBAL_CUT_GROUP = "59"
_CLOSING_RESERVE_GROUP = "49"

_PROOF_CLOSING_KEY_BY_ROLE: Mapping[str, str] = {
    "result_after_reserve": "after_reserve",
    "reserve_drawdown": "reserve_use",
    "global_expense_reduction": "global_cut",
}


def has_extended_overall_result_closing(row_nos: Collection[int]) -> bool:
    """Return whether an overall result table prints the 25-row closing layout."""
    return OVERALL_RESULT_FORM.extended_closing_last_row in row_nos


def is_overall_result_closing_row(row_no: int) -> bool:
    """Return whether ``row_no`` lies in the closing block below annual result (row 22)."""
    return row_no > OVERALL_RESULT_FORM.result


def is_overall_financial_cash_row(row_no: int) -> bool:
    """Return whether ``row_no`` lies in the overall financial cash block (rows 44..48)."""
    assert OVERALL_FINANCIAL_FORM.cash_change is not None
    return row_no >= OVERALL_FINANCIAL_FORM.cash_change


def classify_result_closing_label(
    label: str,
    account_groups: Sequence[str] = (),
) -> str | None:
    """Classify a Muster 1 closing row by its printed German label and account groups.

    Returns ``"result_after_reserve"``, ``"global_expense_reduction"``,
    ``"reserve_drawdown"``, or ``None`` when the wording does not match a known
    statutory closing line.
    """
    norm_label = " ".join(label.lower().split())
    groups = {g.strip() for g in account_groups if g.strip()}
    if norm_label.startswith(_CLOSING_RESULT_UNDER_PREFIX) or (
        _CLOSING_RESULT_PREFIX in norm_label
        and any(word in norm_label for word in _CLOSING_RESERVE_WORDS)
    ):
        return "result_after_reserve"
    if _CLOSING_GLOBAL_CUT_FRAGMENT in norm_label or _CLOSING_GLOBAL_CUT_GROUP in groups:
        return "global_expense_reduction"
    if (
        any(word in norm_label for word in _CLOSING_RESERVE_WORDS)
        or _CLOSING_RESERVE_GROUP in groups
    ):
        return "reserve_drawdown"
    return None


def overall_result_closing_role(
    row_no: int,
    label: str,
    account_groups: Sequence[str] = (),
    *,
    has_extended_closing: bool = False,
) -> str | None:
    """Classify a statutory closing row (> 22) of an overall result plan (Muster 1).

    Matches by statutory label pattern and account group first (handling both
    the 24-row form without global expense reduction and the 25-row form with
    row 23 global expense reduction), falling back to the Muster 1 row position
    when labels are generic.
    """
    if not is_overall_result_closing_row(row_no):
        return None
    by_label = classify_result_closing_label(label, account_groups)
    if by_label is not None:
        return by_label
    positions = (
        OVERALL_RESULT_FORM.closing_roles_extended
        if has_extended_closing
        else OVERALL_RESULT_FORM.closing_roles_standard
    )
    return positions.get(row_no)


def proof_result_closing_key(row_no: int, label: str) -> str:
    """Return the proof's row key for a result row, naming statutory closing lines by role."""
    if row_no >= OVERALL_RESULT_FORM.closing_start_row:
        role = classify_result_closing_label(label)
        if role is not None:
            return _PROOF_CLOSING_KEY_BY_ROLE[role]
    return str(row_no)


# ---------------------------------------------------------------------------
# Proof form constants derived from the form entries above
# ---------------------------------------------------------------------------

MAX_FORM_ROW: int = OVERALL_FINANCIAL_FORM.last_row

PROOF_SUMMABLE_ROWS: Mapping[str, frozenset[str]] = {
    "result": frozenset(
        {*(str(r) for r in OVERALL_RESULT_FORM.summable_rows), "internal_in", "internal_out"}
    ),
    "financial": frozenset(str(r) for r in OVERALL_FINANCIAL_FORM.summable_rows),
}

PROOF_WHOLE_ONLY_TERMS: Mapping[tuple[str, str], tuple[str, ...]] = {
    ("financial", str(OVERALL_FINANCIAL_FORM.balance)): (
        OVERALL_FINANCIAL_FORM.whole_only_balance_subrows
    ),
}

PROOF_STATUTE_TERMS: Mapping[str, tuple[str, tuple[str, ...]]] = {
    "income": (
        "result",
        (str(OVERALL_RESULT_FORM.income), str(OVERALL_RESULT_FORM.financial_income)),
    ),
    "expenses": (
        "result",
        (str(OVERALL_RESULT_FORM.expenses), str(OVERALL_RESULT_FORM.financial_expenses)),
    ),
    "result": ("result", (str(OVERALL_RESULT_FORM.result),)),
    "reserve_use": ("result", ("reserve_use",)),
    "after_reserve": ("result", ("after_reserve",)),
    "operating_in": ("financial", (str(OVERALL_FINANCIAL_FORM.operating_in),)),
    "operating_out": ("financial", (str(OVERALL_FINANCIAL_FORM.operating_out),)),
    "investing_financing_in": (
        "financial",
        (
            str(OVERALL_FINANCIAL_FORM.investing_in),
            *(str(r) for r in OVERALL_FINANCIAL_FORM.financing_in_rows),
        ),
    ),
    "investing_financing_out": (
        "financial",
        (
            str(OVERALL_FINANCIAL_FORM.investing_out),
            *(str(r) for r in OVERALL_FINANCIAL_FORM.financing_out_rows),
        ),
    ),
    "loans": ("financial", (str(OVERALL_FINANCIAL_FORM.borrowing),)),
    "commitments": ("financial", (str(OVERALL_FINANCIAL_FORM.investing_out),)),
}

PROOF_OVERVIEW_COLUMNS: Mapping[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "result": (
        (
            "income",
            (
                str(OVERALL_RESULT_FORM.income),
                str(OVERALL_RESULT_FORM.financial_income),
                "internal_in",
            ),
        ),
        (
            "expenses",
            (
                str(OVERALL_RESULT_FORM.expenses),
                str(OVERALL_RESULT_FORM.financial_expenses),
                "internal_out",
            ),
        ),
        ("personnel", (str(OVERALL_RESULT_FORM.personnel_expenses),)),
        ("result", ()),
    ),
    "financial": (
        ("operating in", (str(OVERALL_FINANCIAL_FORM.operating_in),)),
        ("operating out", (str(OVERALL_FINANCIAL_FORM.operating_out),)),
        ("operating balance", (str(OVERALL_FINANCIAL_FORM.operating),)),
        ("investing in", (str(OVERALL_FINANCIAL_FORM.investing_in),)),
        ("investing out", (str(OVERALL_FINANCIAL_FORM.investing_out),)),
        ("investing balance", (str(OVERALL_FINANCIAL_FORM.investing),)),
    ),
}

PROOF_OVERALL_OUTFLOW_ROWS: Mapping[str, frozenset[str]] = {
    "result": frozenset({*(str(r) for r in OVERALL_RESULT_FORM.outflow_rows), "internal_out"}),
    "financial": frozenset(str(r) for r in OVERALL_FINANCIAL_FORM.outflow_rows),
}

PROOF_OVERALL_OUTFLOW_TOTAL_ROW: Mapping[str, str] = {
    "result": str(OVERALL_RESULT_FORM.expenses),
    "financial": str(OVERALL_FINANCIAL_FORM.operating_out),
}

PROOF_PARTIAL_TOTAL_ROWS: Mapping[str, frozenset[str]] = {
    "result": frozenset(str(r) for r in PARTIAL_RESULT_FORM.totals),
    "financial": frozenset(str(r) for r in OVERALL_FINANCIAL_FORM.totals),
}

PROOF_PARTIAL_OUTFLOW_ROWS: Mapping[str, frozenset[str]] = {
    "result": frozenset(str(r) for r in PARTIAL_RESULT_FORM.outflow_rows),
    "financial": frozenset(str(r) for r in PARTIAL_FINANCIAL_FORM.outflow_rows),
}


# Third-party funds sub-row arithmetic triplets `(in_code, out_code, net_code, signed_out)`.
FINANCIAL_SUBROW_TRIPLETS_PLAN: tuple[tuple[str, str, str, bool], ...] = (
    ("35a", "35b", "35c", False),
    ("35d", "35f", "35e", False),
)
FINANCIAL_SUBROW_TRIPLETS_ACCOUNTS: tuple[tuple[str, str, str, bool], ...] = (
    ("35a", "35b", "35c", True),
)


# ---------------------------------------------------------------------------
# Product framework pattern & helpers (VV-Produktrahmen SH)
# ---------------------------------------------------------------------------

PRODUCT_FRAMEWORK = ProductFrameworkSpec(
    name="product_framework",
    source="VV-Produktrahmen SH (Schleswig-Holstein municipal product framework)",
    code_pattern=re.compile(r"^[1-9](?:\.[0-9](?:\.[0-9](?:\.[0-9]{1,2})?)?)?$"),
    heading_code_pattern=re.compile(r"(?<![\d.,])[1-9]\.\d(?:\.\d{1,2}){0,2}(?=\.?(?![\d,.]))"),
    numeric_key_pattern=re.compile(r"^[1-6][0-9]{2,4}$"),
    group_part_count=3,
    top_code_pattern=re.compile(r"^\d{1,2}$"),
    area_code_pattern=re.compile(r"^\d\.\d\.?(?:-\d\.\d\.?)?$"),
    group_code_pattern=re.compile(r"^\d\.\d\.\d\.?$"),
    product_code_pattern=re.compile(r"^\d\.\d\.\d\.\d{1,2}\.?$"),
    printed_code_pattern=re.compile(r"^\d(\.\d{1,2})+\.?$"),
    area_range_pattern=re.compile(r"^[1-6]\.[0-9]-[1-6]\.[0-9]$"),
)

FRAMEWORK_CODE_PATTERN: re.Pattern[str] = PRODUCT_FRAMEWORK.code_pattern
FRAMEWORK_HEADING_CODE_PATTERN: re.Pattern[str] = PRODUCT_FRAMEWORK.heading_code_pattern

# Statutory general-finance product groups under VV-Produktrahmen SH:
# 6.1.1 = taxes, general grants and levies; 6.1.2 = general financial management.
GENERAL_FINANCE_TAX_TRANSFER_PREFIX = "6.1.1"
GENERAL_FINANCE_MANAGEMENT_PREFIX = "6.1.2"


def load_product_areas(path: Path | None = None) -> dict[str, str]:
    """Load the product-area digit-to-name table from ``product_areas.toml``.

    Args:
        path: Optional explicit TOML file path; defaults to the packaged
            ``haushaltsrecht/frameworks/product_areas.toml``.

    Returns:
        Mapping from product-area digit string (for example ``"1"``) to its
        German display name.
    """
    if path is None:
        raw_text = (
            resources.files("haushaltsrecht")
            .joinpath("frameworks", "product_areas.toml")
            .read_text(encoding="utf-8")
        )
    else:
        raw_text = path.read_text(encoding="utf-8")
    parsed = tomllib.loads(raw_text)
    if not isinstance(parsed, dict):
        msg = "product_areas.toml must contain a TOML table"
        raise ValueError(msg)

    raw_table: Any
    if "areas" in parsed and isinstance(parsed["areas"], dict):
        raw_table = parsed["areas"]
    else:
        raw_table = parsed

    result: dict[str, str] = {}
    for key, value in raw_table.items():
        if not isinstance(key, str) or not isinstance(value, str):
            msg = f"Invalid product_areas.toml entry {key!r}: expected string -> string"
            raise ValueError(msg)
        cleaned = value.strip()
        if cleaned:
            result[key.strip()] = cleaned
    return result


@cache
def framework_area_codes() -> frozenset[str]:
    """Return the valid product-area digits declared in ``frameworks/product_areas.toml``."""
    return frozenset(load_product_areas())


def _invalid_code_error(
    code: str,
    spec: ProductFrameworkSpec,
    *,
    unit: str | None = None,
    detail: str | None = None,
) -> InvalidFrameworkCodeError:
    unit_part = f" for unit {unit!r}" if unit else ""
    detail_part = f" ({detail})" if detail else ""
    msg = f"Framework code {code!r}{unit_part} does not fit {spec.source}{detail_part}"
    return InvalidFrameworkCodeError(code, msg, unit=unit)


def validate_framework_code(
    code: str,
    *,
    unit: str | None = None,
    allow_area_range: bool = False,
    spec: ProductFrameworkSpec | None = None,
    valid_areas: Collection[str] | None = None,
) -> str:
    """Validate that dotted ``code`` fits ``spec`` and a known product area, and return it trimmed.

    Raises:
        InvalidFrameworkCodeError: Naming ``code`` and ``unit`` when ``code``
            does not fit the state's product framework or names an unknown
            product area.
    """
    active = PRODUCT_FRAMEWORK if spec is None else spec
    areas = framework_area_codes() if valid_areas is None else frozenset(valid_areas)
    cleaned = code.strip()
    if active.code_pattern.fullmatch(cleaned):
        area = cleaned.split(".", 1)[0]
        if area not in areas:
            allowed = ", ".join(sorted(areas))
            raise _invalid_code_error(
                cleaned,
                active,
                unit=unit,
                detail=f"unknown product area {area!r}; allowed: {allowed}",
            )
        return cleaned
    if (
        allow_area_range
        and active.area_range_pattern is not None
        and active.area_range_pattern.fullmatch(cleaned)
    ):
        left, _, right = cleaned.partition("-")
        left_area = left.split(".", 1)[0]
        right_area = right.split(".", 1)[0]
        if left <= right and left_area in areas and right_area in areas:
            return cleaned
    raise _invalid_code_error(cleaned, active, unit=unit)


def is_code_under_prefix(code: str | None, prefix: str) -> bool:
    """Return whether ``code`` equals ``prefix`` or sits under it on a dot boundary."""
    if not code:
        return False
    trimmed = code.strip()
    return trimmed == prefix or trimmed.startswith(f"{prefix}.")


def parse_framework_code(
    code: str | None,
    *,
    unit: str | None = None,
    allow_area_range: bool = False,
    spec: ProductFrameworkSpec | None = None,
    valid_areas: Collection[str] | None = None,
) -> tuple[str, str | None] | None:
    """Return ``(area_code, group_code)`` from a product framework code, or ``None``.

    An absent or blank code returns ``None`` (unassigned unit). When
    ``allow_area_range=True``, a valid multi-area container range (such as
    ``"2.1-2.4"``) also returns ``None`` because it spans multiple sub-areas
    rather than belonging to a single product group. Any other non-empty code
    that does not fit the state's product framework raises
    :class:`InvalidFrameworkCodeError` naming the code and unit.

    - At least ``spec.group_part_count`` parts (for example ``"1.1.1"`` or
      ``"1.1.1.20"``) return the product area (``"1"``) and the product group
      of that depth (``"1.1.1"``).
    - Fewer parts (for example ``"1"`` or ``"1.2"``) return the product area
      and ``None`` so a leaf attaches directly under its area rather than
      ``unassigned``.
    """
    if code is None:
        return None
    cleaned = code.strip()
    if not cleaned:
        return None
    active = PRODUCT_FRAMEWORK if spec is None else spec
    validated = validate_framework_code(
        cleaned,
        unit=unit,
        allow_area_range=allow_area_range,
        spec=active,
        valid_areas=valid_areas,
    )
    if (
        allow_area_range
        and active.area_range_pattern is not None
        and active.area_range_pattern.fullmatch(validated)
    ):
        return None
    depth = active.group_part_count
    parts = validated.split(".")
    if len(parts) < depth:
        return parts[0], None
    return parts[0], ".".join(parts[:depth])


def format_framework_code(
    key: str,
    *,
    unit: str | None = None,
    spec: ProductFrameworkSpec | None = None,
    valid_areas: Collection[str] | None = None,
) -> str:
    """Format a dotless numeric unit key into a dotted product-framework code.

    Under VV-Produktrahmen SH, valid keys are 3 to 5 digits starting with a
    valid product area ``1``–``6``: the first three digits denote product main
    area, product area and product group (``111`` -> ``1.1.1``), and one or two
    further digits form the fourth product part (``1110`` -> ``1.1.1.0``,
    ``61100`` -> ``6.1.1.00``). Any other key (such as an 8-digit code
    ``11240201`` or a 0-prefixed code ``010101``) raises
    :class:`InvalidFrameworkCodeError` naming the code and unit instead of
    silently cutting it.
    """
    active = PRODUCT_FRAMEWORK if spec is None else spec
    areas = framework_area_codes() if valid_areas is None else frozenset(valid_areas)
    cleaned = key.strip()
    if not active.numeric_key_pattern.fullmatch(cleaned) or cleaned[0] not in areas:
        raise _invalid_code_error(
            cleaned,
            active,
            unit=unit,
            detail="expected 3 to 5 digits starting with product area 1-6",
        )
    head = f"{cleaned[0]}.{cleaned[1]}.{cleaned[2]}"
    tail = cleaned[3:]
    return f"{head}.{tail}" if tail else head


def normalize_framework_code(code: str | None) -> str | None:
    """Strip dots and whitespace from a framework code or unit key for matching."""
    if code is None:
        return None
    cleaned = code.replace(".", "").strip()
    return cleaned if cleaned else None


def is_product_group_code(
    code: str,
    *,
    spec: ProductFrameworkSpec | None = None,
) -> bool:
    """Return whether ``code`` has the 3-part depth of a product group (``d.d.d``)."""
    active = PRODUCT_FRAMEWORK if spec is None else spec
    return len(code.split(".")) == active.group_part_count


def framework_code_in_area(code: str, area: str) -> bool:
    """Return whether a dotted framework ``code`` belongs to an overview ``area``.

    ``area`` is a main area (``"1"``), a product area (``"11"``), or a range of
    product areas (``"21-24"``).
    """
    parts = code.split(".")
    if len(parts) < 2:
        return False
    number = parts[0] + parts[1]
    first, _, last = area.partition("-")
    if last:
        return first <= number <= last
    return number.startswith(area)


# ---------------------------------------------------------------------------
# Preliminary-report tax overview (§ 6 Abs. 1 Nr. 1 GemHVO)
# ---------------------------------------------------------------------------

# German statutory column-head kind words, ignored tokens, line labels and
# aliases stay in German because they match printed German municipal budgets.
COLUMN_HEAD_KINDS: Mapping[str, str] = {
    "ergebnis": "result",
    "ist": "result",
    "plan": "plan",
    "ansatz": "plan",
    "soll": "plan",
}

TAX_OVERVIEW_HEADER_IGNORED_WORDS: frozenset[str] = frozenset(
    {"bezeichnung", "haushaltsjahr", "haushaltsjahre", "in", "teur"}
)

TAX_OVERVIEW_PERCENT_LINE_PREFIXES: tuple[str, ...] = (
    "veränderungen vorjahr",
    "veränderung vorjahr",
)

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

TAX_OVERVIEW_FORM = TaxOverviewForm(
    name="tax_overview",
    source=(
        "GemHVO-Doppik SH, § 6 Abs. 1 Nr. 1 "
        "(Übersicht über die Steuereinnahmen und wichtigsten Finanzzuweisungen "
        "sowie die Umlagen)"
    ),
    revenue_total_code="summe_allgemeine_deckungsmittel",
    levy_total_code="summe_umlagen",
    balance_code="differenz",
)

CATALOGUE_BY_CODE: Mapping[str, TaxOverviewLineSpec] = {
    spec.code: spec for spec in TAX_OVERVIEW_CATALOGUE
}
CATALOGUE_ORDER: Mapping[str, int] = {
    spec.code: index for index, spec in enumerate(TAX_OVERVIEW_CATALOGUE, 1)
}


def normalize_label(text: str) -> str:
    """Normalise a printed German tax-overview line label for exact catalogue lookup."""
    collapsed = " ".join(text.lower().replace("–", "-").replace("—", "-").split())
    # Normalise spacing inside legal section numbers (`§§ 6 - 14` -> `§§ 6-14`, `§ 31 a` -> `§ 31a`).
    collapsed = re.sub(r"(\d)\s*-\s*(\d)", r"\1-\2", collapsed)
    collapsed = re.sub(r"(§\s*\d+)\s+([a-z])\b", r"\1\2", collapsed)
    return collapsed.strip()


_ALIAS_TO_SPEC: Mapping[str, TaxOverviewLineSpec] = {
    normalize_label(alias): spec for spec in TAX_OVERVIEW_CATALOGUE for alias in spec.aliases
}


def match_line_label(
    label: str,
    *,
    catalogue: Sequence[TaxOverviewLineSpec] | None = None,
) -> TaxOverviewLineSpec | None:
    """Return the canonical § 6 (1) no. 1 line specification matching ``label``, or None."""
    norm = normalize_label(label)
    if catalogue is None:
        return _ALIAS_TO_SPEC.get(norm)
    for spec in catalogue:
        for alias in spec.aliases:
            if normalize_label(alias) == norm:
                return spec
    return None


def is_tax_overview_percent_line(
    label: str,
    *,
    prefixes: Sequence[str] = TAX_OVERVIEW_PERCENT_LINE_PREFIXES,
) -> bool:
    """Return whether ``label`` is a percentage-change line skipped by the TEUR reader."""
    norm = normalize_label(label)
    return any(norm.startswith(prefix) for prefix in prefixes)


# ---------------------------------------------------------------------------
# Statutory row semantics: named blocks, totals, plain names and URL slugs
# ---------------------------------------------------------------------------

RowBlock = Literal[
    "ordinary_income",
    "ordinary_expenses",
    "ordinary_result",
    "financial",
    "result_before_internal",
    "internal",
    "result",
    "closing",
    "operating_in",
    "operating_out",
    "operating",
    "investing_in",
    "investing_out",
    "investing",
    "third_party_funds",
    "balance",
    "financing",
    "cash",
]

VALID_ROW_BLOCKS: frozenset[str] = frozenset(
    {
        "ordinary_income",
        "ordinary_expenses",
        "ordinary_result",
        "financial",
        "result_before_internal",
        "internal",
        "result",
        "closing",
        "operating_in",
        "operating_out",
        "operating",
        "investing_in",
        "investing_out",
        "investing",
        "third_party_funds",
        "balance",
        "financing",
        "cash",
    }
)


@dataclass(frozen=True)
class FormRowSpec:
    """Statutory semantics of one model-form row across plans and annual accounts.

    Shared between Muster 1, Muster 3 (26- and 27-row variants), Muster 2 / 4,
    and annual accounts (§§ 45 and 46 GemHVO-Doppik SH) so plans and annual
    accounts name the same economic kind alike.

    Attributes:
        block: Named statement block the row belongs to.
        is_total: Whether the row is a statutory total or balance line.
        plain_de: Plain-language German display name for visitors.
        plain_en: Plain-language English display name for visitors.
        slug_de: Stable German URL address segment (ASCII kebab-case).
        slug_en: Stable English URL address segment (ASCII kebab-case).
    """

    block: RowBlock
    is_total: bool
    plain_de: str
    plain_en: str
    slug_de: str
    slug_en: str


# Result statement row concepts (shared across partial 26-row, partial 27-row,
# overall Muster 1 and § 45 annual accounts). German visitor display names and
# German URL slugs stay German because the API serves both German and English
# portal pages (AGENTS.md).
RESULT_ROW_TAXES = FormRowSpec(
    block="ordinary_income",
    is_total=False,
    plain_de="Steuern",
    plain_en="Taxes",
    slug_de="steuern",
    slug_en="taxes",
)
RESULT_ROW_GRANTS_ALLOCATIONS = FormRowSpec(
    block="ordinary_income",
    is_total=False,
    plain_de="Zuweisungen und Zuschüsse",
    plain_en="Grants and allocations",
    slug_de="zuwendungen",
    slug_en="transfers",
)
RESULT_ROW_OTHER_TRANSFERS = FormRowSpec(
    block="ordinary_income",
    is_total=False,
    plain_de="Sonstige Übertragungen",
    plain_en="Other transfers",
    slug_de="sonstige-uebertragungen",
    slug_en="other-transfers",
)
RESULT_ROW_FEES_CONTRIBUTIONS = FormRowSpec(
    block="ordinary_income",
    is_total=False,
    plain_de="Gebühren und Beiträge",
    plain_en="Fees and contributions",
    slug_de="gebuehren-und-beitraege",
    slug_en="fees-and-contributions",
)
RESULT_ROW_RENTS_SALES = FormRowSpec(
    block="ordinary_income",
    is_total=False,
    plain_de="Mieten und Verkäufe",
    plain_en="Rents and sales",
    slug_de="mieten-und-verkaeufe",
    slug_en="rents-and-sales",
)
RESULT_ROW_REIMBURSEMENTS = FormRowSpec(
    block="ordinary_income",
    is_total=False,
    plain_de="Erstattungen",
    plain_en="Reimbursements",
    slug_de="erstattungen",
    slug_en="reimbursements",
)
RESULT_ROW_OTHER_INCOME = FormRowSpec(
    block="ordinary_income",
    is_total=False,
    plain_de="Sonstiges",
    plain_en="Other income",
    slug_de="sonstiges",
    slug_en="other-income",
)
RESULT_ROW_SELF_CONSTRUCTED = FormRowSpec(
    block="ordinary_income",
    is_total=False,
    plain_de="Selbst erstellte Anlagen",
    plain_en="Self-constructed assets",
    slug_de="selbst-erstellte-anlagen",
    slug_en="self-constructed-assets",
)
RESULT_ROW_INVENTORY_CHANGES = FormRowSpec(
    block="ordinary_income",
    is_total=False,
    plain_de="Bestandsveränderungen",
    plain_en="Inventory changes",
    slug_de="bestandsveraenderungen",
    slug_en="inventory-changes",
)
RESULT_ROW_ORDINARY_INCOME_TOTAL = FormRowSpec(
    block="ordinary_income",
    is_total=True,
    plain_de="Laufende Einnahmen",
    plain_en="Operating income",
    slug_de="laufende-einnahmen",
    slug_en="operating-income",
)
RESULT_ROW_STAFF = FormRowSpec(
    block="ordinary_expenses",
    is_total=False,
    plain_de="Personal",
    plain_en="Staff",
    slug_de="personal",
    slug_en="staff",
)
RESULT_ROW_PENSIONS = FormRowSpec(
    block="ordinary_expenses",
    is_total=False,
    plain_de="Versorgung",
    plain_en="Pensions",
    slug_de="versorgung",
    slug_en="pensions",
)
RESULT_ROW_GOODS_SERVICES = FormRowSpec(
    block="ordinary_expenses",
    is_total=False,
    plain_de="Sach- und Dienstleistungen",
    plain_en="Goods and services",
    slug_de="sach-und-dienstleistungen",
    slug_en="goods-and-services",
)
RESULT_ROW_DEPRECIATION = FormRowSpec(
    block="ordinary_expenses",
    is_total=False,
    plain_de="Abschreibungen",
    plain_en="Depreciation",
    slug_de="abschreibungen",
    slug_en="depreciation",
)
RESULT_ROW_TRANSFER_EXPENSES = FormRowSpec(
    block="ordinary_expenses",
    is_total=False,
    plain_de="Zuschüsse und Umlagen",
    plain_en="Grants and levies",
    slug_de="zuschuesse-und-umlagen",
    slug_en="grants-and-levies",
)
RESULT_ROW_OTHER_EXPENSES = FormRowSpec(
    block="ordinary_expenses",
    is_total=False,
    plain_de="Sonstiges",
    plain_en="Other expenses",
    slug_de="sonstiges",
    slug_en="other-expenses",
)
RESULT_ROW_DISCRETIONARY_MEMO = FormRowSpec(
    block="ordinary_expenses",
    is_total=False,
    plain_de="Davon Verfügungsmittel",
    plain_en="Of which discretionary funds",
    slug_de="verfuegungsmittel",
    slug_en="discretionary-funds",
)
RESULT_ROW_GLOBAL_EXPENSE_REDUCTION = FormRowSpec(
    block="ordinary_expenses",
    is_total=False,
    plain_de="Globale Minderaufwendungen",
    plain_en="Global expense reduction",
    slug_de="globale-minderaufwendungen",
    slug_en="global-expense-reduction",
)
RESULT_ROW_ORDINARY_EXPENSES_TOTAL = FormRowSpec(
    block="ordinary_expenses",
    is_total=True,
    plain_de="Laufende Ausgaben",
    plain_en="Operating expenses",
    slug_de="laufende-ausgaben",
    slug_en="operating-expenses",
)
RESULT_ROW_ORDINARY_BALANCE = FormRowSpec(
    block="ordinary_result",
    is_total=True,
    plain_de="Ordentliches Ergebnis",
    plain_en="Operating balance",
    slug_de="ordentliches-ergebnis",
    slug_en="operating-balance",
)
RESULT_ROW_FINANCIAL_INCOME = FormRowSpec(
    block="financial",
    is_total=False,
    plain_de="Zinserträge",
    plain_en="Interest received",
    slug_de="zinsertraege",
    slug_en="interest-received",
)
RESULT_ROW_FINANCIAL_EXPENSES = FormRowSpec(
    block="financial",
    is_total=False,
    plain_de="Zinsen",
    plain_en="Interest paid",
    slug_de="zinsen",
    slug_en="interest-paid",
)
RESULT_ROW_FINANCIAL_BALANCE = FormRowSpec(
    block="financial",
    is_total=True,
    plain_de="Finanzergebnis",
    plain_en="Financial result",
    slug_de="finanzergebnis",
    slug_en="financial-result",
)
RESULT_ROW_BEFORE_INTERNAL = FormRowSpec(
    block="result_before_internal",
    is_total=True,
    plain_de="Ergebnis vor internen Verrechnungen",
    plain_en="Result before internal charges",
    slug_de="ergebnis-vor-internen-verrechnungen",
    slug_en="result-before-internal-charges",
)
RESULT_ROW_INTERNAL_INCOME = FormRowSpec(
    block="internal",
    is_total=False,
    plain_de="Verrechnungen innerhalb der Verwaltung (erhalten)",
    plain_en="Internal charges between units (received)",
    slug_de="interne-verrechnungen-erhalten",
    slug_en="internal-charges-received",
)
RESULT_ROW_INTERNAL_EXPENSES = FormRowSpec(
    block="internal",
    is_total=False,
    plain_de="Verrechnungen innerhalb der Verwaltung (gezahlt)",
    plain_en="Internal charges between units (charged)",
    slug_de="interne-verrechnungen-gezahlt",
    slug_en="internal-charges-charged",
)
RESULT_ROW_FINAL_TOTAL = FormRowSpec(
    block="result",
    is_total=True,
    plain_de="Ergebnis",
    plain_en="Result",
    slug_de="ergebnis",
    slug_en="result",
)
RESULT_ROW_CLOSING_GLOBAL_CUT = FormRowSpec(
    block="closing",
    is_total=False,
    plain_de="Globale Minderaufwendungen",
    plain_en="Global expense reduction",
    slug_de="globale-minderaufwendungen",
    slug_en="global-expense-reduction",
)
RESULT_ROW_CLOSING_RESERVE_DRAWDOWN = FormRowSpec(
    block="closing",
    is_total=False,
    plain_de="Inanspruchnahme der Ausgleichsrücklage",
    plain_en="Drawdown from equalisation reserve",
    slug_de="ausgleichsruecklage",
    slug_en="equalisation-reserve",
)
RESULT_ROW_CLOSING_AFTER_RESERVE = FormRowSpec(
    block="closing",
    is_total=True,
    plain_de="Jahresergebnis nach Ausgleichsrücklage",
    plain_en="Annual result after reserve",
    slug_de="ergebnis-nach-ausgleichsruecklage",
    slug_en="result-after-reserve",
)

_RESULT_COMMON_ROWS_1_TO_16: Mapping[int, FormRowSpec] = {
    1: RESULT_ROW_TAXES,
    2: RESULT_ROW_GRANTS_ALLOCATIONS,
    3: RESULT_ROW_OTHER_TRANSFERS,
    4: RESULT_ROW_FEES_CONTRIBUTIONS,
    5: RESULT_ROW_RENTS_SALES,
    6: RESULT_ROW_REIMBURSEMENTS,
    7: RESULT_ROW_OTHER_INCOME,
    8: RESULT_ROW_SELF_CONSTRUCTED,
    9: RESULT_ROW_INVENTORY_CHANGES,
    10: RESULT_ROW_ORDINARY_INCOME_TOTAL,
    11: RESULT_ROW_STAFF,
    12: RESULT_ROW_PENSIONS,
    13: RESULT_ROW_GOODS_SERVICES,
    14: RESULT_ROW_DEPRECIATION,
    15: RESULT_ROW_TRANSFER_EXPENSES,
    16: RESULT_ROW_OTHER_EXPENSES,
}

PARTIAL_RESULT_ROW_SPECS: Mapping[int, FormRowSpec] = {
    **_RESULT_COMMON_ROWS_1_TO_16,
    17: RESULT_ROW_DISCRETIONARY_MEMO,
    18: RESULT_ROW_ORDINARY_EXPENSES_TOTAL,
    19: RESULT_ROW_ORDINARY_BALANCE,
    20: RESULT_ROW_FINANCIAL_INCOME,
    21: RESULT_ROW_FINANCIAL_EXPENSES,
    22: RESULT_ROW_FINANCIAL_BALANCE,
    23: RESULT_ROW_BEFORE_INTERNAL,
    24: RESULT_ROW_INTERNAL_INCOME,
    25: RESULT_ROW_INTERNAL_EXPENSES,
    26: RESULT_ROW_FINAL_TOTAL,
}

PARTIAL_RESULT_27_ROW_SPECS: Mapping[int, FormRowSpec] = {
    **_RESULT_COMMON_ROWS_1_TO_16,
    17: RESULT_ROW_DISCRETIONARY_MEMO,
    18: RESULT_ROW_GLOBAL_EXPENSE_REDUCTION,
    19: RESULT_ROW_ORDINARY_EXPENSES_TOTAL,
    20: RESULT_ROW_ORDINARY_BALANCE,
    21: RESULT_ROW_FINANCIAL_INCOME,
    22: RESULT_ROW_FINANCIAL_EXPENSES,
    23: RESULT_ROW_FINANCIAL_BALANCE,
    24: RESULT_ROW_BEFORE_INTERNAL,
    25: RESULT_ROW_INTERNAL_INCOME,
    26: RESULT_ROW_INTERNAL_EXPENSES,
    27: RESULT_ROW_FINAL_TOTAL,
}

OVERALL_RESULT_ROW_SPECS: Mapping[int, FormRowSpec] = {
    **_RESULT_COMMON_ROWS_1_TO_16,
    17: RESULT_ROW_ORDINARY_EXPENSES_TOTAL,
    18: RESULT_ROW_ORDINARY_BALANCE,
    19: RESULT_ROW_FINANCIAL_INCOME,
    20: RESULT_ROW_FINANCIAL_EXPENSES,
    21: RESULT_ROW_FINANCIAL_BALANCE,
    22: RESULT_ROW_FINAL_TOTAL,
}

CLOSING_ROLE_ROW_SPECS: Mapping[str, FormRowSpec] = {
    "global_expense_reduction": RESULT_ROW_CLOSING_GLOBAL_CUT,
    "reserve_drawdown": RESULT_ROW_CLOSING_RESERVE_DRAWDOWN,
    "result_after_reserve": RESULT_ROW_CLOSING_AFTER_RESERVE,
}

FINANCIAL_ROW_SPECS: Mapping[int, FormRowSpec] = {
    1: FormRowSpec(
        block="operating_in",
        is_total=False,
        plain_de="Steuern",
        plain_en="Taxes",
        slug_de="steuern",
        slug_en="taxes",
    ),
    2: FormRowSpec(
        block="operating_in",
        is_total=False,
        plain_de="Zuweisungen und Zuschüsse",
        plain_en="Grants and allocations",
        slug_de="zuwendungen",
        slug_en="transfers",
    ),
    3: FormRowSpec(
        block="operating_in",
        is_total=False,
        plain_de="Sonstige Transfereinzahlungen",
        plain_en="Other transfer inflows",
        slug_de="sonstige-transfereinzahlungen",
        slug_en="other-transfer-inflows",
    ),
    4: FormRowSpec(
        block="operating_in",
        is_total=False,
        plain_de="Gebühren und Beiträge",
        plain_en="Fees and contributions",
        slug_de="gebuehren-und-beitraege",
        slug_en="fees-and-contributions",
    ),
    5: FormRowSpec(
        block="operating_in",
        is_total=False,
        plain_de="Mieten und Verkäufe",
        plain_en="Rents and sales",
        slug_de="mieten-und-verkaeufe",
        slug_en="rents-and-sales",
    ),
    6: FormRowSpec(
        block="operating_in",
        is_total=False,
        plain_de="Erstattungen",
        plain_en="Reimbursements",
        slug_de="erstattungen",
        slug_en="reimbursements",
    ),
    7: FormRowSpec(
        block="operating_in",
        is_total=False,
        plain_de="Sonstige Einzahlungen",
        plain_en="Other operating inflows",
        slug_de="sonstige-einzahlungen",
        slug_en="other-operating-inflows",
    ),
    8: FormRowSpec(
        block="operating_in",
        is_total=False,
        plain_de="Zinserträge (Einzahlungen)",
        plain_en="Interest received (cash)",
        slug_de="zinseinzahlungen",
        slug_en="interest-inflows",
    ),
    9: FormRowSpec(
        block="operating_in",
        is_total=True,
        plain_de="Einzahlungen laufender Betrieb",
        plain_en="Operating inflows",
        slug_de="einzahlungen-laufender-betrieb",
        slug_en="operating-inflows",
    ),
    10: FormRowSpec(
        block="operating_out",
        is_total=False,
        plain_de="Personal",
        plain_en="Staff",
        slug_de="personal",
        slug_en="staff",
    ),
    11: FormRowSpec(
        block="operating_out",
        is_total=False,
        plain_de="Versorgung",
        plain_en="Pensions",
        slug_de="versorgung",
        slug_en="pensions",
    ),
    12: FormRowSpec(
        block="operating_out",
        is_total=False,
        plain_de="Sach- und Dienstleistungen",
        plain_en="Goods and services",
        slug_de="sach-und-dienstleistungen",
        slug_en="goods-and-services",
    ),
    13: FormRowSpec(
        block="operating_out",
        is_total=False,
        plain_de="Zinsen (Auszahlungen)",
        plain_en="Interest paid (cash)",
        slug_de="zinsauszahlungen",
        slug_en="interest-outflows",
    ),
    14: FormRowSpec(
        block="operating_out",
        is_total=False,
        plain_de="Zuschüsse und Umlagen",
        plain_en="Grants and levies",
        slug_de="zuschuesse-und-umlagen",
        slug_en="grants-and-levies",
    ),
    15: FormRowSpec(
        block="operating_out",
        is_total=False,
        plain_de="Sonstige Auszahlungen",
        plain_en="Other operating outflows",
        slug_de="sonstige-auszahlungen",
        slug_en="other-operating-outflows",
    ),
    16: FormRowSpec(
        block="operating_out",
        is_total=True,
        plain_de="Auszahlungen laufender Betrieb",
        plain_en="Operating outflows",
        slug_de="auszahlungen-laufender-betrieb",
        slug_en="operating-outflows",
    ),
    17: FormRowSpec(
        block="operating",
        is_total=True,
        plain_de="Saldo laufender Betrieb",
        plain_en="Operating cash balance",
        slug_de="saldo-laufender-betrieb",
        slug_en="operating-balance",
    ),
    18: FormRowSpec(
        block="investing_in",
        is_total=False,
        plain_de="Investitionszuschüsse (erhalten)",
        plain_en="Investment grants received",
        slug_de="investitionszuschuesse-erhalten",
        slug_en="investment-grants-received",
    ),
    19: FormRowSpec(
        block="investing_in",
        is_total=False,
        plain_de="Verkauf von Grundstücken und Gebäuden",
        plain_en="Sale of land and buildings",
        slug_de="verkauf-grundstuecke-gebaeude",
        slug_en="sale-of-land-and-buildings",
    ),
    20: FormRowSpec(
        block="investing_in",
        is_total=False,
        plain_de="Verkauf von beweglichem Vermögen",
        plain_en="Sale of movable assets",
        slug_de="verkauf-bewegliches-vermoegen",
        slug_en="sale-of-movable-assets",
    ),
    21: FormRowSpec(
        block="investing_in",
        is_total=False,
        plain_de="Verkauf von Finanzanlagen",
        plain_en="Sale of financial assets",
        slug_de="verkauf-finanzanlagen",
        slug_en="sale-of-financial-assets",
    ),
    22: FormRowSpec(
        block="investing_in",
        is_total=False,
        plain_de="Abwicklung von Baumaßnahmen",
        plain_en="Settlement of construction projects",
        slug_de="abwicklung-baumassnahmen",
        slug_en="construction-settlement",
    ),
    23: FormRowSpec(
        block="investing_in",
        is_total=False,
        plain_de="Rückflüsse aus Ausleihungen",
        plain_en="Loan repayments received",
        slug_de="rueckfluesse-ausleihungen",
        slug_en="loan-repayments-received",
    ),
    24: FormRowSpec(
        block="investing_in",
        is_total=False,
        plain_de="Beiträge für Investitionen",
        plain_en="Investment contributions",
        slug_de="investitionsbeitraege",
        slug_en="investment-contributions",
    ),
    25: FormRowSpec(
        block="investing_in",
        is_total=False,
        plain_de="Sonstige Investitionseinzahlungen",
        plain_en="Other investment inflows",
        slug_de="sonstige-investitionseinzahlungen",
        slug_en="other-investment-inflows",
    ),
    26: FormRowSpec(
        block="investing_in",
        is_total=True,
        plain_de="Einzahlungen für Investitionen",
        plain_en="Investment inflows",
        slug_de="einzahlungen-investitionen",
        slug_en="investment-inflows",
    ),
    27: FormRowSpec(
        block="investing_out",
        is_total=False,
        plain_de="Investitionszuschüsse (gezahlt)",
        plain_en="Investment grants paid",
        slug_de="investitionszuschuesse-gezahlt",
        slug_en="investment-grants-paid",
    ),
    28: FormRowSpec(
        block="investing_out",
        is_total=False,
        plain_de="Kauf von Grundstücken und Gebäuden",
        plain_en="Purchase of land and buildings",
        slug_de="kauf-grundstuecke-gebaeude",
        slug_en="purchase-of-land-and-buildings",
    ),
    29: FormRowSpec(
        block="investing_out",
        is_total=False,
        plain_de="Kauf von beweglichem Vermögen",
        plain_en="Purchase of movable assets",
        slug_de="kauf-bewegliches-vermoegen",
        slug_en="purchase-of-movable-assets",
    ),
    30: FormRowSpec(
        block="investing_out",
        is_total=False,
        plain_de="Kauf von Finanzanlagen",
        plain_en="Purchase of financial assets",
        slug_de="kauf-finanzanlagen",
        slug_en="purchase-of-financial-assets",
    ),
    31: FormRowSpec(
        block="investing_out",
        is_total=False,
        plain_de="Baumaßnahmen",
        plain_en="Construction works",
        slug_de="baumassnahmen",
        slug_en="construction-works",
    ),
    32: FormRowSpec(
        block="investing_out",
        is_total=False,
        plain_de="Gewährung von Ausleihungen",
        plain_en="Loans granted for investments",
        slug_de="gewaehrung-ausleihungen",
        slug_en="investment-loans-granted",
    ),
    33: FormRowSpec(
        block="investing_out",
        is_total=False,
        plain_de="Sonstige Investitionsauszahlungen",
        plain_en="Other investment outflows",
        slug_de="sonstige-investitionsauszahlungen",
        slug_en="other-investment-outflows",
    ),
    34: FormRowSpec(
        block="investing_out",
        is_total=True,
        plain_de="Auszahlungen für Investitionen",
        plain_en="Investment outflows",
        slug_de="auszahlungen-investitionen",
        slug_en="investment-outflows",
    ),
    35: FormRowSpec(
        block="investing",
        is_total=True,
        plain_de="Saldo Investitionen",
        plain_en="Investing cash balance",
        slug_de="saldo-investitionen",
        slug_en="investing-balance",
    ),
    36: FormRowSpec(
        block="balance",
        is_total=True,
        plain_de="Finanzmittelüberschuss/-fehlbetrag",
        plain_en="Cash surplus or shortfall",
        slug_de="finanzmittelsaldo-vor-finanzierung",
        slug_en="cash-surplus-or-shortfall",
    ),
    37: FormRowSpec(
        block="financing",
        is_total=False,
        plain_de="Kreditaufnahmen für Investitionen",
        plain_en="Borrowing for investments",
        slug_de="kreditaufnahmen",
        slug_en="borrowing",
    ),
    38: FormRowSpec(
        block="financing",
        is_total=False,
        plain_de="Rückflüsse aus Geldanlagen",
        plain_en="Returns from cash loans",
        slug_de="rueckfluesse-geldanlagen",
        slug_en="cash-loan-returns",
    ),
    39: FormRowSpec(
        block="financing",
        is_total=False,
        plain_de="Aufnahme von Kassenkrediten",
        plain_en="Short-term cash credits taken",
        slug_de="kassenkredite-aufnahme",
        slug_en="cash-credits-taken",
    ),
    40: FormRowSpec(
        block="financing",
        is_total=False,
        plain_de="Tilgung von Investitionskrediten",
        plain_en="Repayment of investment loans",
        slug_de="tilgung",
        slug_en="repayment",
    ),
    41: FormRowSpec(
        block="financing",
        is_total=False,
        plain_de="Anlage liquider Mittel (Darlehen)",
        plain_en="Cash loans granted",
        slug_de="geldanlagen-darlehen",
        slug_en="cash-loans-granted",
    ),
    42: FormRowSpec(
        block="financing",
        is_total=False,
        plain_de="Tilgung von Kassenkrediten",
        plain_en="Repayment of cash credits",
        slug_de="kassenkredite-tilgung",
        slug_en="cash-credits-repaid",
    ),
    43: FormRowSpec(
        block="financing",
        is_total=True,
        plain_de="Saldo Finanzierung",
        plain_en="Financing balance",
        slug_de="saldo-finanzierung",
        slug_en="financing-balance",
    ),
    44: FormRowSpec(
        block="cash",
        is_total=True,
        plain_de="Veränderung der Zahlungsmittel",
        plain_en="Change in cash",
        slug_de="veraenderung-zahlungsmittel",
        slug_en="change-in-cash",
    ),
    45: FormRowSpec(
        block="cash",
        is_total=False,
        plain_de="Anfangsbestand Zahlungsmittel",
        plain_en="Opening cash balance",
        slug_de="anfangsbestand-zahlungsmittel",
        slug_en="opening-cash",
    ),
    46: FormRowSpec(
        block="cash",
        is_total=False,
        plain_de="Sonstige haushaltsunwirksame Auszahlungen",
        plain_en="Other non-budgetary outflows",
        slug_de="sonstige-haushaltsunwirksame-auszahlungen",
        slug_en="other-non-budgetary-outflows",
    ),
    47: FormRowSpec(
        block="cash",
        is_total=False,
        plain_de="Sonstige haushaltsunwirksame Einzahlungen",
        plain_en="Other non-budgetary inflows",
        slug_de="sonstige-haushaltsunwirksame-einzahlungen",
        slug_en="other-non-budgetary-inflows",
    ),
    48: FormRowSpec(
        block="cash",
        is_total=True,
        plain_de="Endbestand Zahlungsmittel",
        plain_en="Closing cash balance",
        slug_de="endbestand-zahlungsmittel",
        slug_en="closing-cash",
    ),
}

# Alternative Muster 2 cash-block rows printed in older SH plans (e.g. 2022)
# where rows 46 and 47 carry opening/closing cash-credit balances instead of
# other non-budgetary outflows/inflows.
FINANCIAL_CASH_CREDIT_CLOSING_SPECS: Mapping[str, FormRowSpec] = {
    "opening_cash_credits": FormRowSpec(
        block="cash",
        is_total=False,
        plain_de="Anfangsbestand Kassenkredite",
        plain_en="Opening cash-credit balance",
        slug_de="anfangsbestand-kassenkredite",
        slug_en="opening-cash-credits",
    ),
    "closing_cash_credits": FormRowSpec(
        block="cash",
        is_total=False,
        plain_de="Endbestand Kassenkredite",
        plain_en="Closing cash-credit balance",
        slug_de="endbestand-kassenkredite",
        slug_en="closing-cash-credits",
    ),
}

# German statutory wording fragments identifying Muster 2 cash-credit closing
# rows (kept in German because they match printed German budget plans).
_CASH_CREDIT_FRAGMENT = "kassenkredit"
_CASH_OPENING_FRAGMENT = "anfangsbestand"
_CASH_CLOSING_FRAGMENT = "endbestand"


def classify_financial_closing_label(row_no: int, label: str) -> str | None:
    """Classify an overall financial cash closing row when the printed label names cash credits."""
    if not is_overall_financial_cash_row(row_no) or not label:
        return None
    norm = " ".join(label.lower().split())
    if _CASH_CREDIT_FRAGMENT not in norm:
        return None
    if _CASH_OPENING_FRAGMENT in norm:
        return "opening_cash_credits"
    if _CASH_CLOSING_FRAGMENT in norm:
        return "closing_cash_credits"
    return None


# Third-party funds sub-rows printed below row 35 on overall financial plans
# (Muster 2) and annual accounts (§ 46 Finanzrechnung): 35a receipts, 35b
# payments, 35c balance ("fremde Finanzmittel" / "durchlaufende Gelder"), and
# the optional second group 35d/35f/35e ("Ein-/Auszahlungen für amtsangehörige
# Gemeinden" — pass-through flows for member municipalities of an Amt).
FINANCIAL_SUBROW_SPECS: Mapping[str, FormRowSpec] = {
    "35a": FormRowSpec(
        block="third_party_funds",
        is_total=False,
        plain_de="Einzahlungen aus fremden Finanzmitteln",
        plain_en="Third-party fund inflows",
        slug_de="fremde-finanzmittel-einzahlungen",
        slug_en="third-party-fund-inflows",
    ),
    "35b": FormRowSpec(
        block="third_party_funds",
        is_total=False,
        plain_de="Auszahlungen aus fremden Finanzmitteln",
        plain_en="Third-party fund outflows",
        slug_de="fremde-finanzmittel-auszahlungen",
        slug_en="third-party-fund-outflows",
    ),
    "35c": FormRowSpec(
        block="third_party_funds",
        is_total=True,
        plain_de="Saldo fremde Finanzmittel",
        plain_en="Third-party funds balance",
        slug_de="saldo-fremde-finanzmittel",
        slug_en="third-party-funds-balance",
    ),
    "35d": FormRowSpec(
        block="third_party_funds",
        is_total=False,
        plain_de="Einzahlungen für amtsangehörige Gemeinden",
        plain_en="Inflows for member municipalities of an Amt",
        slug_de="einzahlungen-amtsangehoerige-gemeinden",
        slug_en="amt-member-municipality-inflows",
    ),
    "35f": FormRowSpec(
        block="third_party_funds",
        is_total=False,
        plain_de="Auszahlungen für amtsangehörige Gemeinden",
        plain_en="Outflows for member municipalities of an Amt",
        slug_de="auszahlungen-amtsangehoerige-gemeinden",
        slug_en="amt-member-municipality-outflows",
    ),
    "35e": FormRowSpec(
        block="third_party_funds",
        is_total=True,
        plain_de="Saldo für amtsangehörige Gemeinden",
        plain_en="Balance for member municipalities of an Amt",
        slug_de="saldo-amtsangehoerige-gemeinden",
        slug_en="amt-member-municipality-balance",
    ),
}


def row_spec(
    statement: str,
    row_no: int,
    *,
    overall: bool = False,
    extended: bool = False,
    label: str = "",
    account_groups: Sequence[str] = (),
    item: str | None = None,
) -> FormRowSpec | None:
    """Return the statutory :class:`FormRowSpec` for ``(statement, row_no)``, or ``None``.

    Args:
        statement: ``"result"`` or ``"financial"``.
        row_no: Model-form row number.
        overall: True for Muster 1/2 overall plans and §§ 45/46 annual accounts;
            False for Muster 3/4 partial plans.
        extended: True for the 27-row partial result form (with row 18 global
            expense reduction) or the 25-row overall result closing layout.
        label: Printed German row label, used to classify overall closing rows
            (> row 22) across 24- and 25-row layouts.
        account_groups: Printed account groups beside the row, used alongside
            ``label`` for overall closing rows.
        item: Optional sub-row or item identifier (for example ``"35a"``..``"35c"``
            under financial row 35).

    Returns:
        The matching :class:`FormRowSpec`, or ``None`` if no statutory row
        exists for the arguments.
    """
    if statement == "financial":
        if item is not None and row_no == OVERALL_FINANCIAL_FORM.investing:
            sub_spec = FINANCIAL_SUBROW_SPECS.get(item.strip().lower())
            if sub_spec is not None:
                return sub_spec
        closing_role = classify_financial_closing_label(row_no, label)
        if closing_role is not None:
            return FINANCIAL_CASH_CREDIT_CLOSING_SPECS[closing_role]
        return FINANCIAL_ROW_SPECS.get(row_no)
    if statement == "result":
        if overall:
            direct = OVERALL_RESULT_ROW_SPECS.get(row_no)
            if direct is not None:
                return direct
            role = overall_result_closing_role(
                row_no,
                label,
                account_groups,
                has_extended_closing=extended,
            )
            return CLOSING_ROLE_ROW_SPECS.get(role) if role is not None else None
        table = PARTIAL_RESULT_27_ROW_SPECS if extended else PARTIAL_RESULT_ROW_SPECS
        return table.get(row_no)
    return None


def require_row_spec(
    statement: str,
    row_no: int,
    *,
    overall: bool = False,
    extended: bool = False,
    label: str = "",
    account_groups: Sequence[str] = (),
    item: str | None = None,
) -> FormRowSpec:
    """Return the statutory :class:`FormRowSpec` for ``(statement, row_no)`` or raise."""
    spec = row_spec(
        statement,
        row_no,
        overall=overall,
        extended=extended,
        label=label,
        account_groups=account_groups,
        item=item,
    )
    if spec is None:
        form_kind = "overall" if overall else ("partial_27" if extended else "partial")
        msg = f"No statutory block defined for {statement} ({form_kind}) row {row_no}" + (
            f" ({label!r})" if label else ""
        )
        raise ValueError(msg)
    return spec


def row_specs_payload() -> dict[str, dict[str, dict[str, object]]]:
    """Return a deterministic JSON-serialisable snapshot of statutory row metadata.

    Shared with ``web/haushalt/tests/helpers/row-meta.json`` (regenerated by
    ``web/haushalt/scripts/gen-row-meta.py`` and checked by the ``Form Rows``
    gate stage) so web test helpers and fixture generators read the same
    blocks, plain names and slugs as the backend without copying tables.
    """

    def _encode_int(specs: Mapping[int, FormRowSpec]) -> dict[str, dict[str, object]]:
        return {
            str(row_no): {
                "block": spec.block,
                "total": spec.is_total,
                "plain_de": spec.plain_de,
                "plain_en": spec.plain_en,
                "slug_de": spec.slug_de,
                "slug_en": spec.slug_en,
            }
            for row_no, spec in sorted(specs.items())
        }

    def _encode_str(specs: Mapping[str, FormRowSpec]) -> dict[str, dict[str, object]]:
        return {
            key: {
                "block": spec.block,
                "total": spec.is_total,
                "plain_de": spec.plain_de,
                "plain_en": spec.plain_en,
                "slug_de": spec.slug_de,
                "slug_en": spec.slug_en,
            }
            for key, spec in sorted(specs.items())
        }

    return {
        "partial_result": _encode_int(PARTIAL_RESULT_ROW_SPECS),
        "partial_result_27": _encode_int(PARTIAL_RESULT_27_ROW_SPECS),
        "overall_result": _encode_int(OVERALL_RESULT_ROW_SPECS),
        "overall_result_closing": _encode_str(CLOSING_ROLE_ROW_SPECS),
        "financial": _encode_int(FINANCIAL_ROW_SPECS),
        "financial_subrows": _encode_str(FINANCIAL_SUBROW_SPECS),
    }


# Registry of every statutory form entry declared in this module, keyed by name.
STATE_FORMS: Mapping[
    str,
    PartialResultForm | OverallResultForm | FinancialForm | TaxOverviewForm | ProductFrameworkSpec,
] = {
    PARTIAL_RESULT_FORM.name: PARTIAL_RESULT_FORM,
    PARTIAL_RESULT_27_FORM.name: PARTIAL_RESULT_27_FORM,
    OVERALL_RESULT_FORM.name: OVERALL_RESULT_FORM,
    ACCOUNTS_RESULT_FORM.name: ACCOUNTS_RESULT_FORM,
    PARTIAL_FINANCIAL_FORM.name: PARTIAL_FINANCIAL_FORM,
    OVERALL_FINANCIAL_FORM.name: OVERALL_FINANCIAL_FORM,
    ACCOUNTS_FINANCIAL_FORM.name: ACCOUNTS_FINANCIAL_FORM,
    TAX_OVERVIEW_FORM.name: TAX_OVERVIEW_FORM,
    PRODUCT_FRAMEWORK.name: PRODUCT_FRAMEWORK,
}
