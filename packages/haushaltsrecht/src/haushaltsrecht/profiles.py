"""State profiles bundling statutory municipal budget law per federal state.

One immutable :class:`StateProfile` per federal state, looked up in the plain
table :data:`STATE_PROFILES` via :func:`get_state_profile`. Currently only
Schleswig-Holstein (``"SH"``) exists; there is no plug-in system and no
registry beyond :data:`STATE_PROFILES`.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from haushaltsrecht.account_chart import (
    ACCOUNT_CHART_ENTRIES,
    DISTRICT_LEVY_ACCOUNT_PREFIX,
    AccountChartEntry,
    AccountChartInfo,
    FormattedAccountLabel,
    format_account_label,
    is_district_levy_account,
    lookup_account_chart,
)
from haushaltsrecht.forms import (
    ACCOUNTS_FINANCIAL,
    ACCOUNTS_RESULT_BASE,
    OVERALL_FINANCIAL,
    OVERALL_RESULT_BASE,
    PARTIAL_RESULT_27,
    RULES,
    Rule,
    expense_rows,
    place_unnumbered_total,
    rules,
    totals,
)
from haushaltsrecht.state_forms import (
    ACCOUNTS_FINANCIAL_FORM,
    ACCOUNTS_RESULT_FORM,
    CATALOGUE_BY_CODE,
    CATALOGUE_ORDER,
    CLOSING_ROLE_ROW_SPECS,
    COLUMN_HEAD_KINDS,
    FINANCIAL_CASH_CREDIT_CLOSING_SPECS,
    FINANCIAL_ROW_SPECS,
    FINANCIAL_SUBROW_SPECS,
    FINANCIAL_SUBROW_TRIPLETS_ACCOUNTS,
    FINANCIAL_SUBROW_TRIPLETS_PLAN,
    FINANCING_ACCOUNT_GROUPS,
    FINANCING_ACCOUNT_SIGNS,
    FINANCING_ROW_LABELS,
    GENERAL_FINANCE_MANAGEMENT_PREFIX,
    GENERAL_FINANCE_TAX_TRANSFER_PREFIX,
    INTERNAL_MEMO_ACCOUNT_GROUPS,
    MAX_FORM_ROW,
    OUTFLOW_ACCOUNT_CLASS,
    OVERALL_FINANCIAL_FORM,
    OVERALL_RESULT_FORM,
    OVERALL_RESULT_ROW_SPECS,
    PARTIAL_FINANCIAL_FORM,
    PARTIAL_RESULT_27_FORM,
    PARTIAL_RESULT_27_ROW_SPECS,
    PARTIAL_RESULT_FORM,
    PARTIAL_RESULT_ROW_SPECS,
    PRODUCT_FRAMEWORK,
    PROOF_OVERALL_OUTFLOW_ROWS,
    PROOF_OVERALL_OUTFLOW_TOTAL_ROW,
    PROOF_OVERVIEW_COLUMNS,
    PROOF_PARTIAL_OUTFLOW_ROWS,
    PROOF_PARTIAL_TOTAL_ROWS,
    PROOF_STATUTE_TERMS,
    PROOF_SUMMABLE_ROWS,
    PROOF_WHOLE_ONLY_TERMS,
    STATE_FORMS,
    TAX_OVERVIEW_CATALOGUE,
    TAX_OVERVIEW_FORM,
    TAX_OVERVIEW_HEADER_IGNORED_WORDS,
    TAX_OVERVIEW_PERCENT_LINE_PREFIXES,
    VALID_ROW_BLOCKS,
    FinancialForm,
    FormRowSpec,
    OverallResultForm,
    PartialResultForm,
    ProductFrameworkSpec,
    TaxOverviewForm,
    TaxOverviewLineSpec,
    accounts_negated_rows,
    all_result_summary_rows,
    classify_result_closing_label,
    compute_financing_balance,
    compute_overall_cash_closing,
    financing_group_and_sign,
    financing_row_for_account,
    format_framework_code,
    framework_code_in_area,
    has_extended_overall_result_closing,
    is_code_under_prefix,
    is_extended_partial_result,
    is_overall_financial_cash_row,
    is_overall_result_closing_row,
    is_product_group_code,
    is_tax_overview_percent_line,
    is_total_subrow,
    load_product_areas,
    map_partial_result_row,
    match_line_label,
    normalize_framework_code,
    overall_result_closing_role,
    overall_to_partial_result_row,
    parse_framework_code,
    partial_result_form,
    partial_to_overall_result_kind_row,
    partial_to_overall_result_row_key,
    proof_result_closing_key,
    require_row_spec,
    row_spec,
    row_specs_payload,
    validate_framework_code,
)


class UnknownStateError(ValueError):
    """Raised when a requested federal state has no profile in :data:`STATE_PROFILES`."""

    def __init__(self, state: str, message: str) -> None:
        super().__init__(message)
        self.state = state


@dataclass(frozen=True)
class StateProfile:
    """Statutory municipal budget rules for one German federal state."""

    code: str
    name_de: str
    name_en: str
    legal_basis: str
    # Model forms
    partial_result: PartialResultForm
    partial_result_27: PartialResultForm
    overall_result: OverallResultForm
    accounts_result: OverallResultForm
    partial_financial: FinancialForm
    overall_financial: FinancialForm
    accounts_financial: FinancialForm
    tax_overview_form: TaxOverviewForm
    product_framework: ProductFrameworkSpec
    state_forms: Mapping[
        str,
        PartialResultForm
        | OverallResultForm
        | FinancialForm
        | TaxOverviewForm
        | ProductFrameworkSpec,
    ]
    # Total rules
    form_rules: Mapping[str, tuple[Rule, ...]]
    partial_result_27_rules: tuple[Rule, ...]
    overall_result_base_rules: tuple[Rule, ...]
    overall_financial_rules: tuple[Rule, ...]
    accounts_result_base_rules: tuple[Rule, ...]
    accounts_financial_rules: tuple[Rule, ...]
    financial_subrow_triplets_plan: tuple[tuple[str, str, str, bool], ...]
    financial_subrow_triplets_accounts: tuple[tuple[str, str, str, bool], ...]
    # Row semantics
    valid_row_blocks: frozenset[str]
    partial_result_row_specs: Mapping[int, FormRowSpec]
    partial_result_27_row_specs: Mapping[int, FormRowSpec]
    overall_result_row_specs: Mapping[int, FormRowSpec]
    closing_role_row_specs: Mapping[str, FormRowSpec]
    financial_row_specs: Mapping[int, FormRowSpec]
    financial_cash_credit_closing_specs: Mapping[str, FormRowSpec]
    financial_subrow_specs: Mapping[str, FormRowSpec]
    # Financing and chart of accounts
    financing_account_groups: Mapping[str, int]
    financing_account_signs: Mapping[str, tuple[int, int]]
    financing_row_labels: Mapping[int, str]
    outflow_account_class: Mapping[str, str]
    internal_memo_account_groups: Mapping[str, str]
    district_levy_account_prefix: str
    account_chart_entries: tuple[AccountChartEntry, ...]
    # Product framework
    product_areas: Mapping[str, str]
    general_finance_tax_transfer_prefix: str
    general_finance_management_prefix: str
    # Preliminary-report tax overview
    column_head_kinds: Mapping[str, str]
    tax_overview_header_ignored_words: frozenset[str]
    tax_overview_percent_line_prefixes: tuple[str, ...]
    tax_overview_catalogue: tuple[TaxOverviewLineSpec, ...]
    catalogue_by_code: Mapping[str, TaxOverviewLineSpec]
    catalogue_order: Mapping[str, int]
    # Proof constants
    max_form_row: int
    proof_summable_rows: Mapping[str, frozenset[str]]
    proof_whole_only_terms: Mapping[tuple[str, str], tuple[str, ...]]
    proof_statute_terms: Mapping[str, tuple[str, tuple[str, ...]]]
    proof_overview_columns: Mapping[str, tuple[tuple[str, tuple[str, ...]], ...]]
    proof_overall_outflow_rows: Mapping[str, frozenset[str]]
    proof_overall_outflow_total_row: Mapping[str, str]
    proof_partial_total_rows: Mapping[str, frozenset[str]]
    proof_partial_outflow_rows: Mapping[str, frozenset[str]]

    @property
    def product_area_codes(self) -> frozenset[str]:
        """Valid product-area codes declared by this state's product framework."""
        return frozenset(self.product_areas)

    # --- Model-form rules ---------------------------------------------------

    def rules(
        self,
        statement: str,
        *,
        overall: bool = False,
        accounts: bool = False,
        rows: Collection[int] | None = None,
    ) -> tuple[Rule, ...]:
        """Return the total rules for a partial, overall or annual-accounts statement."""
        return rules(statement, overall=overall, accounts=accounts, rows=rows)

    def totals(
        self,
        statement: str,
        *,
        overall: bool = False,
        accounts: bool = False,
        rows: Collection[int] | None = None,
    ) -> set[int]:
        """Return the numbers of the total rows of a statement's form."""
        return totals(statement, overall=overall, accounts=accounts, rows=rows)

    def expense_rows(
        self,
        statement: str,
        *,
        overall: bool = False,
        rows: Collection[int] | None = None,
    ) -> set[int]:
        """Return the expense or outflow row numbers that some layouts print negative."""
        return expense_rows(statement, overall=overall, rows=rows)

    def place_unnumbered_total(
        self,
        statement: str,
        label: str,
        previous: int,
        following: int | None,
        existing: Collection[int],
        *,
        overall: bool = False,
    ) -> int | None:
        """Place a total row printed without a row number using its label and position."""
        return place_unnumbered_total(
            statement,
            label,
            previous,
            following,
            existing,
            overall=overall,
        )

    def financial_subrow_triplets(
        self, *, accounts: bool = False
    ) -> tuple[tuple[str, str, str, bool], ...]:
        """Return third-party funds sub-row arithmetic triplets for plans or accounts."""
        return (
            self.financial_subrow_triplets_accounts
            if accounts
            else self.financial_subrow_triplets_plan
        )

    def partial_result_form(self, *, extended: bool = False) -> PartialResultForm:
        """Return the 27-row or standard 26-row partial result form entry."""
        return partial_result_form(extended=extended)

    def is_extended_partial_result(self, row_nos: Collection[int]) -> bool:
        """Return whether a partial result table uses the extended variant."""
        return is_extended_partial_result(row_nos)

    def all_result_summary_rows(self) -> tuple[int, ...]:
        """Return the sorted union of overall and partial result summary rows."""
        return all_result_summary_rows()

    def is_total_subrow(self, statement: str, subrow_code: str) -> bool:
        """Return whether ``subrow_code`` is a statutory balance sub-row."""
        return is_total_subrow(statement, subrow_code)

    def accounts_negated_rows(self, statement: str) -> frozenset[int]:
        """Return annual-accounts rows printed negative whose API views expose positive magnitudes."""
        return accounts_negated_rows(statement)

    def overall_to_partial_result_row(self, row_no: int, *, extended: bool = False) -> int | None:
        """Map an overall result row to its partial-plan row."""
        return overall_to_partial_result_row(row_no, extended=extended)

    def partial_to_overall_result_kind_row(self, row_no: int) -> int | None:
        """Map a partial result kind row to its overall/accounts row."""
        return partial_to_overall_result_kind_row(row_no)

    def map_partial_result_row(
        self,
        row_no: int,
        *,
        source_extended: bool,
        target_extended: bool,
    ) -> int | None:
        """Translate a partial result row between standard and extended variants."""
        return map_partial_result_row(
            row_no,
            source_extended=source_extended,
            target_extended=target_extended,
        )

    def partial_to_overall_result_row_key(self, row_no: int, *, has_of_which: bool) -> str | None:
        """Map a partial result plan row number to the proof's overall-plan row key."""
        return partial_to_overall_result_row_key(row_no, has_of_which=has_of_which)

    def has_extended_overall_result_closing(self, row_nos: Collection[int]) -> bool:
        """Return whether an overall result table prints the extended closing layout."""
        return has_extended_overall_result_closing(row_nos)

    def is_overall_result_closing_row(self, row_no: int) -> bool:
        """Return whether ``row_no`` lies in the closing block below annual result."""
        return is_overall_result_closing_row(row_no)

    def is_overall_financial_cash_row(self, row_no: int) -> bool:
        """Return whether ``row_no`` lies in the overall financial cash block."""
        return is_overall_financial_cash_row(row_no)

    def classify_result_closing_label(
        self,
        label: str,
        account_groups: Sequence[str] = (),
    ) -> str | None:
        """Classify an overall result closing row by printed label and account groups."""
        return classify_result_closing_label(label, account_groups)

    def overall_result_closing_role(
        self,
        row_no: int,
        label: str,
        account_groups: Sequence[str] = (),
        *,
        has_extended_closing: bool = False,
    ) -> str | None:
        """Classify a statutory closing row of an overall result plan."""
        return overall_result_closing_role(
            row_no,
            label,
            account_groups,
            has_extended_closing=has_extended_closing,
        )

    def proof_result_closing_key(self, row_no: int, label: str) -> str:
        """Return the proof's row key for a result row."""
        return proof_result_closing_key(row_no, label)

    # --- Row semantics ------------------------------------------------------

    def row_spec(
        self,
        statement: str,
        row_no: int,
        *,
        overall: bool = False,
        extended: bool = False,
        label: str = "",
        account_groups: Sequence[str] = (),
        item: str | None = None,
    ) -> FormRowSpec | None:
        """Return the statutory :class:`FormRowSpec` for ``(statement, row_no)``."""
        return row_spec(
            statement,
            row_no,
            overall=overall,
            extended=extended,
            label=label,
            account_groups=account_groups,
            item=item,
        )

    def require_row_spec(
        self,
        statement: str,
        row_no: int,
        *,
        overall: bool = False,
        extended: bool = False,
        label: str = "",
        account_groups: Sequence[str] = (),
        item: str | None = None,
    ) -> FormRowSpec:
        """Return the statutory :class:`FormRowSpec` or raise :class:`ValueError`."""
        return require_row_spec(
            statement,
            row_no,
            overall=overall,
            extended=extended,
            label=label,
            account_groups=account_groups,
            item=item,
        )

    def row_specs_payload(self) -> dict[str, dict[str, dict[str, object]]]:
        """Return the deterministic JSON-serialisable snapshot of statutory row metadata."""
        return row_specs_payload()

    # --- Financing & chart of accounts --------------------------------------

    def financing_row_for_account(self, item_no: str | None) -> int | None:
        """Return the financial-plan row for a financing account number, or None."""
        return financing_row_for_account(item_no)

    def financing_group_and_sign(self, account: str) -> tuple[int, int] | None:
        """Return ``(row_no, sign)`` for a 7-digit statutory financing account, or None."""
        return financing_group_and_sign(account)

    def compute_financing_balance(self, amounts_by_row: Mapping[int, int]) -> int:
        """Compute the financing balance row from financing rows."""
        return compute_financing_balance(amounts_by_row)

    def compute_overall_cash_closing(self, amounts_by_row: Mapping[int, int]) -> int:
        """Compute the overall financial plan's closing cash row."""
        return compute_overall_cash_closing(amounts_by_row)

    def is_district_levy_account(self, item_code: str | None) -> bool:
        """Return whether ``item_code`` belongs to the statutory district levy account group."""
        return is_district_levy_account(item_code)

    def lookup_account_chart(self, item_code: str | None) -> AccountChartInfo:
        """Look up cash-effect classification and citation by account number."""
        return lookup_account_chart(item_code)

    def format_account_label(
        self, item_code: str | None, printed_label: str
    ) -> FormattedAccountLabel:
        """Format an account or table line's display label and resolve chart metadata."""
        return format_account_label(item_code, printed_label)

    # --- Product framework & code rules -------------------------------------

    def validate_framework_code(
        self,
        code: str,
        *,
        unit: str | None = None,
        allow_area_range: bool = False,
    ) -> str:
        """Validate that dotted ``code`` fits this state's product framework."""
        return validate_framework_code(
            code,
            unit=unit,
            allow_area_range=allow_area_range,
            spec=self.product_framework,
            valid_areas=self.product_area_codes,
        )

    def format_framework_code(self, key: str, *, unit: str | None = None) -> str:
        """Format a dotless numeric key into a dotted framework code or raise."""
        return format_framework_code(
            key,
            unit=unit,
            spec=self.product_framework,
            valid_areas=self.product_area_codes,
        )

    def parse_framework_code(
        self,
        code: str | None,
        *,
        unit: str | None = None,
        allow_area_range: bool = False,
    ) -> tuple[str, str | None] | None:
        """Parse a framework code into ``(area_code, group_code)`` or raise on invalid code."""
        return parse_framework_code(
            code,
            unit=unit,
            allow_area_range=allow_area_range,
            spec=self.product_framework,
            valid_areas=self.product_area_codes,
        )

    def normalize_framework_code(self, code: str | None) -> str | None:
        """Strip dots and whitespace from a framework code or unit key."""
        return normalize_framework_code(code)

    def is_product_group_code(self, code: str) -> bool:
        """Return whether ``code`` has the product-group depth of this state's framework."""
        return is_product_group_code(code, spec=self.product_framework)

    def is_code_under_prefix(self, code: str | None, prefix: str) -> bool:
        """Return whether ``code`` equals ``prefix`` or sits under it on a dot boundary."""
        return is_code_under_prefix(code, prefix)

    def framework_code_in_area(self, code: str, area: str) -> bool:
        """Return whether a dotted framework ``code`` belongs to an overview ``area``."""
        return framework_code_in_area(code, area)

    # --- Preliminary-report tax overview ------------------------------------

    def match_tax_overview_label(self, label: str) -> TaxOverviewLineSpec | None:
        """Return the canonical tax-overview line specification matching ``label``, or None."""
        return match_line_label(label)

    def is_tax_overview_percent_line(self, label: str) -> bool:
        """Return whether ``label`` is a percentage-change line skipped by the reader."""
        return is_tax_overview_percent_line(label)


SCHLESWIG_HOLSTEIN = StateProfile(
    code="SH",
    name_de="Schleswig-Holstein",
    name_en="Schleswig-Holstein",
    legal_basis="GemHVO-Doppik SH, VV-Produktrahmen SH, VV-Kontenrahmen SH",
    partial_result=PARTIAL_RESULT_FORM,
    partial_result_27=PARTIAL_RESULT_27_FORM,
    overall_result=OVERALL_RESULT_FORM,
    accounts_result=ACCOUNTS_RESULT_FORM,
    partial_financial=PARTIAL_FINANCIAL_FORM,
    overall_financial=OVERALL_FINANCIAL_FORM,
    accounts_financial=ACCOUNTS_FINANCIAL_FORM,
    tax_overview_form=TAX_OVERVIEW_FORM,
    product_framework=PRODUCT_FRAMEWORK,
    state_forms=MappingProxyType(dict(STATE_FORMS)),
    form_rules=MappingProxyType(dict(RULES)),
    partial_result_27_rules=PARTIAL_RESULT_27,
    overall_result_base_rules=OVERALL_RESULT_BASE,
    overall_financial_rules=OVERALL_FINANCIAL,
    accounts_result_base_rules=ACCOUNTS_RESULT_BASE,
    accounts_financial_rules=ACCOUNTS_FINANCIAL,
    financial_subrow_triplets_plan=FINANCIAL_SUBROW_TRIPLETS_PLAN,
    financial_subrow_triplets_accounts=FINANCIAL_SUBROW_TRIPLETS_ACCOUNTS,
    valid_row_blocks=VALID_ROW_BLOCKS,
    partial_result_row_specs=MappingProxyType(dict(PARTIAL_RESULT_ROW_SPECS)),
    partial_result_27_row_specs=MappingProxyType(dict(PARTIAL_RESULT_27_ROW_SPECS)),
    overall_result_row_specs=MappingProxyType(dict(OVERALL_RESULT_ROW_SPECS)),
    closing_role_row_specs=MappingProxyType(dict(CLOSING_ROLE_ROW_SPECS)),
    financial_row_specs=MappingProxyType(dict(FINANCIAL_ROW_SPECS)),
    financial_cash_credit_closing_specs=MappingProxyType(dict(FINANCIAL_CASH_CREDIT_CLOSING_SPECS)),
    financial_subrow_specs=MappingProxyType(dict(FINANCIAL_SUBROW_SPECS)),
    financing_account_groups=MappingProxyType(dict(FINANCING_ACCOUNT_GROUPS)),
    financing_account_signs=MappingProxyType(dict(FINANCING_ACCOUNT_SIGNS)),
    financing_row_labels=MappingProxyType(dict(FINANCING_ROW_LABELS)),
    outflow_account_class=MappingProxyType(dict(OUTFLOW_ACCOUNT_CLASS)),
    internal_memo_account_groups=MappingProxyType(dict(INTERNAL_MEMO_ACCOUNT_GROUPS)),
    district_levy_account_prefix=DISTRICT_LEVY_ACCOUNT_PREFIX,
    account_chart_entries=ACCOUNT_CHART_ENTRIES,
    product_areas=MappingProxyType(load_product_areas()),
    general_finance_tax_transfer_prefix=GENERAL_FINANCE_TAX_TRANSFER_PREFIX,
    general_finance_management_prefix=GENERAL_FINANCE_MANAGEMENT_PREFIX,
    column_head_kinds=MappingProxyType(dict(COLUMN_HEAD_KINDS)),
    tax_overview_header_ignored_words=TAX_OVERVIEW_HEADER_IGNORED_WORDS,
    tax_overview_percent_line_prefixes=TAX_OVERVIEW_PERCENT_LINE_PREFIXES,
    tax_overview_catalogue=TAX_OVERVIEW_CATALOGUE,
    catalogue_by_code=MappingProxyType(dict(CATALOGUE_BY_CODE)),
    catalogue_order=MappingProxyType(dict(CATALOGUE_ORDER)),
    max_form_row=MAX_FORM_ROW,
    proof_summable_rows=MappingProxyType(dict(PROOF_SUMMABLE_ROWS)),
    proof_whole_only_terms=MappingProxyType(dict(PROOF_WHOLE_ONLY_TERMS)),
    proof_statute_terms=MappingProxyType(dict(PROOF_STATUTE_TERMS)),
    proof_overview_columns=MappingProxyType(dict(PROOF_OVERVIEW_COLUMNS)),
    proof_overall_outflow_rows=MappingProxyType(dict(PROOF_OVERALL_OUTFLOW_ROWS)),
    proof_overall_outflow_total_row=MappingProxyType(dict(PROOF_OVERALL_OUTFLOW_TOTAL_ROW)),
    proof_partial_total_rows=MappingProxyType(dict(PROOF_PARTIAL_TOTAL_ROWS)),
    proof_partial_outflow_rows=MappingProxyType(dict(PROOF_PARTIAL_OUTFLOW_ROWS)),
)

# Plain lookup table of every state profile; no plug-in system or dynamic registry.
STATE_PROFILES: Mapping[str, StateProfile] = MappingProxyType(
    {
        SCHLESWIG_HOLSTEIN.code: SCHLESWIG_HOLSTEIN,
    }
)


def get_state_profile(state: str) -> StateProfile:
    """Return the :class:`StateProfile` for ``state`` (for example ``"SH"``).

    Raises:
        UnknownStateError: With a human-readable sentence naming the unknown
            state and the supported state codes.
    """
    if not isinstance(state, str) or not state.strip():
        supported = ", ".join(
            f"{code} ({profile.name_de})" for code, profile in sorted(STATE_PROFILES.items())
        )
        msg = f"State code must be a non-empty string; supported states are: {supported}."
        raise UnknownStateError(str(state), msg)
    key = state.strip().upper()
    profile = STATE_PROFILES.get(key)
    if profile is None:
        supported = ", ".join(
            f"{code} ({entry.name_de})" for code, entry in sorted(STATE_PROFILES.items())
        )
        msg = f"Unknown state {state!r}; supported states are: {supported}."
        raise UnknownStateError(state, msg)
    return profile
