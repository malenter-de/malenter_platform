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
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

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
    operating_result: int
    financial_income: int
    financial_expenses: int
    financial_result: int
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
    operating_result: int
    financial_income: int
    financial_expenses: int
    financial_result: int
    result: int
    closing_start_row: int
    closing_last_row: int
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
    def cash_rows(self) -> tuple[int, ...]:
        """Return all cash rows below the financing balance (rows 44 to 48)."""
        if self.cash_change is None or self.cash_closing is None:
            return ()
        return (self.cash_change, *self.cash_carry_rows, self.cash_closing)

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
    """Statutory layout and word catalogue of the § 6 (1) no. 1 GemHVO tax overview."""

    name: str
    source: str
    lines: tuple[TaxOverviewLineSpec, ...]
    column_head_kinds: Mapping[str, str]
    header_ignored_words: frozenset[str]
    percent_line_prefixes: tuple[str, ...]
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


PARTIAL_RESULT_FORM = PartialResultForm(
    name="partial_result",
    source="GemHVO-Doppik SH, Muster 3 (Teilergebnisplan, 26 rows)",
    statement="result",
    income=10,
    of_which_discretionary=17,
    global_expense_reduction=None,
    expenses=18,
    operating_result=19,
    financial_income=20,
    financial_expenses=21,
    financial_result=22,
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
    operating_result=20,
    financial_income=21,
    financial_expenses=22,
    financial_result=23,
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
    operating_result=18,
    financial_income=19,
    financial_expenses=20,
    financial_result=21,
    result=22,
    closing_start_row=23,
    closing_last_row=24,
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
    operating_result=18,
    financial_income=19,
    financial_expenses=20,
    financial_result=21,
    result=22,
    closing_start_row=23,
    closing_last_row=24,
    extended_closing_last_row=25,
    summable_rows=tuple(range(1, 23)),
    outflow_rows=(11, 12, 13, 14, 15, 16, 17, 20),
    # Row 20 is printed with a trailing minus sign in annual accounts; API views
    # normalise it to a positive outflow magnitude matching ``sign = -1``.
    negated_rows=frozenset({20}),
    closing_roles_standard=OVERALL_RESULT_FORM.closing_roles_standard,
    closing_roles_extended=OVERALL_RESULT_FORM.closing_roles_extended,
)

_FINANCIAL_OUTFLOW_ROWS: tuple[int, ...] = (
    *range(10, 17),
    *range(27, 35),
    40,
    41,
    42,
)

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
    outflow_rows=_FINANCIAL_OUTFLOW_ROWS,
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
    outflow_rows=_FINANCIAL_OUTFLOW_ROWS,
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
    outflow_rows=_FINANCIAL_OUTFLOW_ROWS,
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


def result_summary_rows(*, overall: bool = False, extended: bool = False) -> tuple[int, int, int]:
    """Return ``(income, expenses, result)`` row numbers for a result statement."""
    if overall:
        return OVERALL_RESULT_FORM.summary_rows
    return partial_result_form(extended=extended).summary_rows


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


# ---------------------------------------------------------------------------
# Product framework pattern & helpers (VV-Produktrahmen SH)
# ---------------------------------------------------------------------------

PRODUCT_FRAMEWORK = ProductFrameworkSpec(
    name="product_framework",
    source="VV-Produktrahmen SH (Schleswig-Holstein municipal product framework)",
    code_pattern=re.compile(r"^[1-9](?:\.[0-9]+){0,3}$"),
    heading_code_pattern=re.compile(r"(?<![\d.,])[1-9]\.\d(?:\.\d{1,2}){0,2}(?=\.?(?![\d,.]))"),
    numeric_key_pattern=re.compile(r"^[0-9]{3,}$"),
    group_part_count=3,
)

FRAMEWORK_CODE_PATTERN: re.Pattern[str] = PRODUCT_FRAMEWORK.code_pattern
FRAMEWORK_HEADING_CODE_PATTERN: re.Pattern[str] = PRODUCT_FRAMEWORK.heading_code_pattern
_FRAMEWORK_PART_PATTERN: re.Pattern[str] = re.compile(r"^[a-z0-9]+$")


def parse_framework_code(code: str | None) -> tuple[str, str | None] | None:
    """Return ``(area_code, group_code)`` from a product framework code, or ``None``.

    A valid framework code has dot-separated alphanumeric parts:
    - At least ``PRODUCT_FRAMEWORK.group_part_count`` parts (for example
      ``"1.1.1"`` or ``"1.1.1.20"``) return the product area (``"1"``) and the
      product group of that depth (``"1.1.1"``).
    - Fewer parts (for example ``"1"`` or ``"1.2"``) return the product area
      and ``None`` so a leaf attaches directly under its area rather than
      ``unassigned``.
    """
    if code is None:
        return None
    cleaned = code.strip()
    if not cleaned:
        return None
    depth = PRODUCT_FRAMEWORK.group_part_count
    parts = [part.strip() for part in cleaned.split(".")]
    head = parts[:depth]
    if any(not _FRAMEWORK_PART_PATTERN.fullmatch(part.lower()) for part in head):
        return None
    if len(parts) < depth:
        return head[0], None
    return head[0], ".".join(head)


def format_framework_code(key: str) -> str | None:
    """Format a purely numeric unit key (3+ digits) into a dotted product-framework code.

    Under VV-Produktrahmen SH, the first three digits denote product main area,
    product area and product group (``111`` -> ``1.1.1``), and any further
    digits form the fourth product part (``61100`` -> ``6.1.1.00``).
    """
    cleaned = key.strip()
    if not PRODUCT_FRAMEWORK.numeric_key_pattern.fullmatch(cleaned):
        return None
    head = f"{cleaned[0]}.{cleaned[1]}.{cleaned[2]}"
    tail = cleaned[3:]
    return f"{head}.{tail}" if tail else head


def normalize_framework_code(code: str | None) -> str | None:
    """Strip dots and whitespace from a framework code or unit key for matching."""
    if code is None:
        return None
    cleaned = code.replace(".", "").strip()
    return cleaned if cleaned else None


def is_product_group_code(code: str) -> bool:
    """Return whether ``code`` has the 3-part depth of a product group (``d.d.d``)."""
    return len(code.split(".")) == PRODUCT_FRAMEWORK.group_part_count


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
    lines=TAX_OVERVIEW_CATALOGUE,
    column_head_kinds=COLUMN_HEAD_KINDS,
    header_ignored_words=TAX_OVERVIEW_HEADER_IGNORED_WORDS,
    percent_line_prefixes=TAX_OVERVIEW_PERCENT_LINE_PREFIXES,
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


def match_line_label(label: str) -> TaxOverviewLineSpec | None:
    """Return the canonical § 6 (1) no. 1 line specification matching ``label``, or None."""
    return _ALIAS_TO_SPEC.get(normalize_label(label))


def is_tax_overview_percent_line(label: str) -> bool:
    """Return whether ``label`` is a percentage-change line skipped by the TEUR reader."""
    norm = normalize_label(label)
    return any(norm.startswith(prefix) for prefix in TAX_OVERVIEW_PERCENT_LINE_PREFIXES)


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
