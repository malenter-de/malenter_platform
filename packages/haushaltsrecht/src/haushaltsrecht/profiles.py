"""State profiles bundling statutory municipal budget law per federal state.

One immutable :class:`StateProfile` per federal state, looked up in the plain
table :data:`STATE_PROFILES` via :func:`get_state_profile`. Currently only
Schleswig-Holstein (``"SH"``) exists; there is no plug-in system and no
registry beyond :data:`STATE_PROFILES`.
"""

from __future__ import annotations

import re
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
    UNNUMBERED_TOTAL_RULES,
    Rule,
    UnnumberedTotalRule,
)
from haushaltsrecht.schedule_forms import (
    SH_STATUTORY_SCHEDULE_FORMS,
    StatutoryScheduleForm,
)
from haushaltsrecht.state_forms import (
    ACCOUNTS_FINANCIAL_FORM,
    ACCOUNTS_RESULT_FORM,
    CASH_CREDIT_CLOSING_FRAGMENTS,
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
    OVERALL_TO_PARTIAL_RESULT_ROWS_26,
    OVERALL_TO_PARTIAL_RESULT_ROWS_27,
    PARTIAL_FINANCIAL_FORM,
    PARTIAL_RESULT_27_FORM,
    PARTIAL_RESULT_27_ROW_SPECS,
    PARTIAL_RESULT_FORM,
    PARTIAL_RESULT_ROW_SPECS,
    PARTIAL_TO_OVERALL_RESULT_KIND_ROWS,
    PRODUCT_FRAMEWORK,
    PROOF_CLOSING_KEY_BY_ROLE,
    PROOF_OVERALL_OUTFLOW_ROWS,
    PROOF_OVERALL_OUTFLOW_TOTAL_ROW,
    PROOF_OVERVIEW_COLUMNS,
    PROOF_PARTIAL_OUTFLOW_ROWS,
    PROOF_PARTIAL_TOTAL_ROWS,
    PROOF_STATUTE_TERMS,
    PROOF_SUMMABLE_ROWS,
    PROOF_WHOLE_ONLY_TERMS,
    RESULT_CLOSING_LABEL_RULES,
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
    ResultClosingLabelRule,
    TaxOverviewForm,
    TaxOverviewLineSpec,
    format_framework_code,
    framework_code_in_area,
    is_code_under_prefix,
    is_product_group_code,
    is_tax_overview_percent_line,
    load_product_areas,
    match_line_label,
    normalize_framework_code,
    parse_framework_code,
    validate_framework_code,
)


class UnknownStateError(ValueError):
    """Raised when a requested federal state has no profile in :data:`STATE_PROFILES`."""

    def __init__(self, state: str, message: str) -> None:
        super().__init__(message)
        self.state = state


@dataclass(frozen=True)
class HoldingsOverviewForm:
    """Statutory headings, section markers and row rules for holdings overviews of one state."""

    legal_reference: str
    nr13_heading_tokens: tuple[str, ...]
    nr14_heading_tokens: tuple[str, ...]
    nr15_heading_tokens: tuple[str, ...]
    nr16_heading_tokens: tuple[str, ...]
    nr17_heading_tokens: tuple[str, ...]
    annex44_heading_tokens: tuple[str, ...]
    section_prefixes: tuple[str, ...]
    empty_markers: frozenset[str]
    actual_tokens: frozenset[str]
    plan_tokens: frozenset[str]
    # Nr. 14 row-label fragments -> (metric, sign, year_role)
    # year_role: "explicit_year" (extract YYYY from label), "opening_prev_year" (extract YYYY -> YYYY-1)
    nr14_row_rules: tuple[tuple[str, str, int, str], ...]
    # Title fragments that identify continuation pages without a repeated paragraph heading
    nr14_title_tokens: tuple[str, ...] = ()
    nr14_row_index_tokens: tuple[str, ...] = ()
    nr14_header_skip_tokens: tuple[str, ...] = ()
    nr15_title_tokens: tuple[str, ...] = ()
    nr16_title_tokens: tuple[str, ...] = ()
    nr17_title_tokens: tuple[str, ...] = ()
    annex44_year_header_tokens: tuple[str, ...] = ()
    # Statutory Nr. 17 row/column indices for municipality-wide debt totals
    nr17_horizontal_metrics: tuple[tuple[int, str], ...] = ()
    nr17_horizontal_total_i_cols: tuple[int, ...] = ()
    nr17_horizontal_total_i_col: int | None = None
    nr17_horizontal_total_ii_extra_cols: tuple[int, ...] = ()
    nr17_horizontal_total_ii_col: int | None = None
    nr17_transposed_metrics: tuple[tuple[int, str], ...] = ()
    nr17_transposed_total_i_rows: tuple[int, ...] = ()
    nr17_transposed_total_i_row: int | None = None
    nr17_transposed_total_ii_extra_rows: tuple[int, ...] = ()
    nr17_transposed_total_ii_row: int | None = None
    statute_heading_tokens: tuple[str, ...] = ()
    toc_markers: tuple[str, ...] = ()
    memo_prefixes: tuple[str, ...] = ()
    footnote_hints: tuple[str, ...] = ()
    footnote_number_prefixes: tuple[str, ...] = ()
    section_wrap_hints: tuple[str, ...] = ()
    # Ordered (unit_token, scale_eur) pairs from most specific to least specific
    unit_scale_tokens: tuple[tuple[str, int], ...] = ()
    default_table_scale_eur: int = 1
    default_nr17_scale_eur: int = 1
    unlabelled_actual_lag_years: int | None = None
    # Regex patterns (case-insensitive) matching running page footers on overview/raster pages
    footer_line_patterns: tuple[str, ...] = ()
    # Leading column-number tokens identifying numbered table header rows (e.g. `1 2 3 4`)
    col_number_prefix: tuple[str, ...] = ("1", "2", "3", "4")
    # 1-based numbered column positions on Nr. 13 / Annex 4.4, Nr. 15 subtable and Nr. 16 subtable
    nr13_capital_col: int = 2
    nr13_holder_capital_col: int = 3
    nr13_share_pct_col: int = 4
    nr15_subtable_cols: tuple[tuple[int, str], ...] = (
        (2, "opening"),
        (3, "borrowing"),
        (4, "repayment"),
        (5, "closing"),
    )
    nr16_subtable_cols: tuple[tuple[int, str], ...] = (
        (2, "plan"),
        (3, "actual"),
    )


SH_ORGANISATION_KIND_LABELS_DE: Mapping[str, str] = MappingProxyType(
    {
        "municipality": "Gemeinde",
        "municipal_enterprise": "Eigenbetrieb",
        "public_institution": "Kommunalunternehmen (AöR nach § 106a GO)",
        "company": "Kapitalgesellschaft",
        "cooperative": "Genossenschaft",
        "special_purpose_association": "Zweckverband",
        "special_fund": "Sondervermögen",
    }
)

SH_ORGANISATION_KIND_LABELS_EN: Mapping[str, str] = MappingProxyType(
    {
        "municipality": "Municipality",
        "municipal_enterprise": "Municipal enterprise (Eigenbetrieb)",
        "public_institution": "Public-law municipal institution (AöR, § 106a GO SH)",
        "company": "Company",
        "cooperative": "Cooperative",
        "special_purpose_association": "Special-purpose association (Zweckverband)",
        "special_fund": "Special fund (Sondervermögen)",
    }
)

SH_HOLDINGS_OVERVIEW_FORM = HoldingsOverviewForm(
    legal_reference="§ 6 Abs. 1 Nr. 13–17 GemHVO SH; Anhang Anlage 4.4",
    nr13_heading_tokens=("nr. 13", "nr.13"),
    nr14_heading_tokens=("nr. 14", "nr.14"),
    nr15_heading_tokens=("nr. 15", "nr.15"),
    nr16_heading_tokens=("nr. 16", "nr.16"),
    nr17_heading_tokens=("nr. 17", "nr.17"),
    annex44_heading_tokens=(
        "4.4 übersicht über die sondervermögen",
        "4.4 übersicht über sondervermögen",
    ),
    section_prefixes=("I.", "II.", "III.", "IV.", "V.", "VI."),
    empty_markers=frozenset({"keine", "-", "--", "—", "–", "*"}),
    actual_tokens=frozenset({"ist", "ergebnis"}),
    plan_tokens=frozenset({"soll", "plan", "planung", "ansatz"}),
    nr14_row_rules=(
        ("jahresüberschuss", "result", 1, "explicit_year"),
        ("jahresfehlbetrag", "result", -1, "explicit_year"),
        ("eigenkapital ende", "equity", 1, "explicit_year"),
        ("eine verschuldung anfang", "loans", 1, "opening_prev_year"),
        ("eine verschuldung ende", "loans", 1, "explicit_year"),
    ),
    nr14_title_tokens=("übersicht über die finanzlage",),
    nr14_row_index_tokens=("lfd-nr", "lfd. nr"),
    nr14_header_skip_tokens=("beteiligungen",),
    nr15_title_tokens=("entwicklung der verbindlichkeiten aus krediten",),
    nr16_title_tokens=("auszahlungen für investitionen",),
    nr17_title_tokens=("übersicht über die gesamtverschuldung",),
    annex44_year_header_tokens=("jahr",),
    nr17_horizontal_metrics=(
        (2, "total_debt_core"),
        (3, "total_debt_cash"),
        (9, "total_debt_i"),
        (14, "total_debt_ii"),
    ),
    nr17_horizontal_total_i_cols=(2, 3, 4, 5, 6, 7, 8),
    nr17_horizontal_total_i_col=9,
    nr17_horizontal_total_ii_extra_cols=(11, 12, 13),
    nr17_horizontal_total_ii_col=14,
    nr17_transposed_metrics=(
        (1, "total_debt_core"),
        (2, "total_debt_cash"),
        (8, "total_debt_i"),
        (13, "total_debt_ii"),
    ),
    nr17_transposed_total_i_rows=(1, 2, 3, 4, 5, 6, 7),
    nr17_transposed_total_i_row=8,
    nr17_transposed_total_ii_extra_rows=(10, 11, 12),
    nr17_transposed_total_ii_row=13,
    statute_heading_tokens=("§", "gemhvo"),
    toc_markers=("inhaltsverzeichnis",),
    memo_prefixes=("nachrichtlich:",),
    footnote_hints=(
        "zahlen",
        "auflösung",
        "wirtschaftsplan",
        "jahresabschluss",
        "ausgleich",
        "restkredit",
        "keine angaben",
        "gemäß",
        "jahresergebnis",
        "die ",
        "der ",
        "es findet",
    ),
    footnote_number_prefixes=("jahresergebnis",),
    section_wrap_hints=(
        "§",
        "go",
        "gkz",
        "gemeinde",
        "ausnahme",
        "sparkasse",
        "anstalten",
        "kommunalunter",
        "nehmen",
        "rechtlichen",
        "öffentlich",
        "verbände",
        "mitglied",
    ),
    unit_scale_tokens=(
        ("mio. eur", 1_000_000),
        ("mio. €", 1_000_000),
        ("mio eur", 1_000_000),
        ("mio.", 1_000_000),
        ("mio", 1_000_000),
        ("teur", 1_000),
        ("t€", 1_000),
        ("in eur", 1),
        ("in €", 1),
        ("eur", 1),
        ("€", 1),
    ),
    default_table_scale_eur=1_000,
    default_nr17_scale_eur=1_000_000,
    unlabelled_actual_lag_years=2,
    footer_line_patterns=(
        r"^erstellt\s+am\b.*",
        r"^seite\s+\d+.*",
        r"^vorbericht\s+\d+.*",
    ),
    col_number_prefix=("1", "2", "3", "4"),
    nr13_capital_col=2,
    nr13_holder_capital_col=3,
    nr13_share_pct_col=4,
    nr15_subtable_cols=(
        (2, "opening"),
        (3, "borrowing"),
        (4, "repayment"),
        (5, "closing"),
    ),
    nr16_subtable_cols=(
        (2, "plan"),
        (3, "actual"),
    ),
)


def _expand_subtracted_rows(active_rules: Sequence[Rule]) -> set[int]:
    """Return every subtracted row and all rows feeding into a subtracted total."""
    by_total = {rule.total: rule for rule in active_rules}
    subtracted: set[int] = {row for rule in active_rules for row in rule.minus}
    frontier = list(subtracted)
    while frontier:
        current = frontier.pop()
        rule = by_total.get(current)
        if rule is None:
            continue
        for term in rule.terms:
            if term not in subtracted:
                subtracted.add(term)
                frontier.append(term)
    return subtracted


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
    partial_financial_cash_change_rule: Rule | None
    overall_result_base_rules: tuple[Rule, ...]
    overall_result_closing_standard_rule: Rule | None
    overall_result_closing_extended_rule: Rule | None
    overall_financial_rules: tuple[Rule, ...]
    accounts_result_base_rules: tuple[Rule, ...]
    accounts_result_closing_standard_rule: Rule | None
    accounts_result_closing_extended_rule: Rule | None
    accounts_financial_rules: tuple[Rule, ...]
    unnumbered_total_rules: Mapping[str, tuple[UnnumberedTotalRule, ...]]
    financial_subrow_triplets_plan: tuple[tuple[str, str, str, bool], ...]
    financial_subrow_triplets_accounts: tuple[tuple[str, str, str, bool], ...]
    # Row mappings between overall and partial forms
    overall_to_partial_result_rows_26: Mapping[int, int]
    overall_to_partial_result_rows_27: Mapping[int, int]
    partial_to_overall_result_kind_rows: Mapping[int, int]
    # Row semantics
    valid_row_blocks: frozenset[str]
    partial_result_row_specs: Mapping[int, FormRowSpec]
    partial_result_27_row_specs: Mapping[int, FormRowSpec]
    overall_result_row_specs: Mapping[int, FormRowSpec]
    closing_role_row_specs: Mapping[str, FormRowSpec]
    result_closing_label_rules: tuple[ResultClosingLabelRule, ...]
    proof_closing_key_by_role: Mapping[str, str]
    financial_row_specs: Mapping[int, FormRowSpec]
    financial_cash_credit_closing_specs: Mapping[str, FormRowSpec]
    cash_credit_closing_fragments: tuple[str, str, str]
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
    # Printed item-number classification patterns (state chart of accounts, product
    # framework, and model-form sub-rows)
    account_item_pattern: re.Pattern[str] = re.compile(r"^\d{7}$")
    product_item_pattern: re.Pattern[str] = re.compile(r"^\d{5}$")
    subrow_item_pattern: re.Pattern[str] = re.compile(r"^\d{1,2}[a-f]$")
    # State-law labels for neutral organisation kinds and statutory holdings overview form
    organisation_kind_labels_de: Mapping[str, str] = MappingProxyType({})
    organisation_kind_labels_en: Mapping[str, str] = MappingProxyType({})
    holdings_overview_form: HoldingsOverviewForm | None = None
    schedule_forms: Mapping[str, StatutoryScheduleForm] = MappingProxyType({})

    def schedule_form(self, key: str) -> StatutoryScheduleForm:
        """Return the statutory schedule form definition for ``key``."""
        form = self.schedule_forms.get(key)
        if form is None:
            allowed = ", ".join(sorted(self.schedule_forms))
            msg = (
                f"Unknown statutory schedule {key!r} for state profile {self.code!r}; "
                f"expected one of ({allowed})."
            )
            raise KeyError(msg)
        return form

    def schedule_forms_for_document_kind(
        self, document_kind: str
    ) -> tuple[StatutoryScheduleForm, ...]:
        """Return every statutory schedule form applicable to ``document_kind``."""
        return tuple(
            form for form in self.schedule_forms.values() if document_kind in form.document_kinds
        )

    def organisation_kind_label(self, kind: str, *, lang: str = "de") -> str:
        """Return the statutory label this state's law uses for neutral organisation ``kind``."""
        if lang == "de":
            labels = self.organisation_kind_labels_de
        elif lang == "en":
            labels = self.organisation_kind_labels_en
        else:
            msg = f"Unsupported language {lang!r}; expected 'de' or 'en'."
            raise ValueError(msg)
        label = labels.get(kind)
        if label is None:
            allowed = ", ".join(sorted(labels))
            msg = (
                f"Unknown organisation kind {kind!r} for state profile {self.code!r}; "
                f"expected one of ({allowed})."
            )
            raise ValueError(msg)
        return label

    @property
    def product_area_codes(self) -> frozenset[str]:
        """Valid product-area codes declared by this state's product framework."""
        return frozenset(self.product_areas)

    @property
    def result_summary_field_names(self) -> tuple[str, ...]:
        """Result summary field names derived from this state's partial result form."""
        return tuple(name for name, _ in self.partial_result.summary_fields)

    @property
    def financial_summary_field_names(self) -> tuple[str, ...]:
        """Financial summary field names derived from this state's partial financial form."""
        return tuple(name for name, _ in self.partial_financial.summary_fields)

    @property
    def all_summary_field_names(self) -> tuple[str, ...]:
        """All result and financial summary field names derived from this state's forms."""
        return self.result_summary_field_names + self.financial_summary_field_names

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
        if statement not in {"result", "financial"}:
            raise KeyError(statement)
        if accounts:
            if statement == "financial":
                return self.accounts_financial_rules
            if not self.accounts_result_base_rules:
                return ()
            closing = (
                self.accounts_result_closing_extended_rule
                if rows is not None and self.accounts_result.extended_closing_last_row in rows
                else self.accounts_result_closing_standard_rule
            )
            return (
                (*self.accounts_result_base_rules, closing)
                if closing is not None
                else self.accounts_result_base_rules
            )
        if not overall:
            if (
                statement == "result"
                and rows is not None
                and self.partial_result_27.last_row in rows
            ):
                return self.partial_result_27_rules
            base = self.form_rules.get(statement, ())
            if (
                statement == "financial"
                and base
                and rows is not None
                and self.partial_financial_cash_change_rule is not None
                and self.partial_financial_cash_change_rule.total in rows
            ):
                return (*base, self.partial_financial_cash_change_rule)
            return base
        if statement == "financial":
            return self.overall_financial_rules
        if not self.overall_result_base_rules:
            return ()
        closing = (
            self.overall_result_closing_extended_rule
            if rows is not None and self.overall_result.extended_closing_last_row in rows
            else self.overall_result_closing_standard_rule
        )
        return (
            (*self.overall_result_base_rules, closing)
            if closing is not None
            else self.overall_result_base_rules
        )

    def totals(
        self,
        statement: str,
        *,
        overall: bool = False,
        accounts: bool = False,
        rows: Collection[int] | None = None,
    ) -> set[int]:
        """Return the numbers of the total rows of a statement's form."""
        return {
            rule.total
            for rule in self.rules(statement, overall=overall, accounts=accounts, rows=rows)
        }

    def expense_rows(
        self,
        statement: str,
        *,
        overall: bool = False,
        rows: Collection[int] | None = None,
    ) -> set[int]:
        """Return the expense or outflow row numbers that some layouts print negative."""
        if statement == "financial":
            active = (
                self.overall_financial_rules
                if self.overall_financial_rules
                else self.rules(statement, overall=overall, rows=rows)
            )
            return _expand_subtracted_rows(active)
        if statement == "result":
            active = self.rules(statement, overall=overall, rows=rows)
            subtracted = _expand_subtracted_rows(active)
            if not overall and subtracted:
                extended = rows is not None and self.partial_result_27.last_row in rows
                form = self.partial_result_27 if extended else self.partial_result
                if form.expenses in subtracted:
                    subtracted.add(form.of_which_discretionary)
            return subtracted
        raise KeyError(statement)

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
        if overall:
            return None
        valid_totals = self.totals(statement, overall=overall)
        candidates = self.unnumbered_total_rules.get(statement, ())
        if not valid_totals or not candidates:
            return None
        low = " ".join(label.lower().split())
        for rule in candidates:
            if rule.row_no not in valid_totals or rule.row_no in existing or not rule.matches(low):
                continue
            if rule.min_previous <= previous < rule.row_no and (
                following is None or rule.row_no < following
            ):
                return rule.row_no
        return None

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
        return self.partial_result_27 if extended else self.partial_result

    def is_extended_partial_result(self, row_nos: Collection[int]) -> bool:
        """Return whether a partial result table uses the extended variant."""
        return self.partial_result_27.last_row in row_nos

    def all_result_summary_rows(self) -> tuple[int, ...]:
        """Return the sorted union of overall and partial result summary rows."""
        return tuple(sorted({*self.overall_result.summary_rows, *self.partial_result.summary_rows}))

    def is_total_subrow(self, statement: str, subrow_code: str) -> bool:
        """Return whether ``subrow_code`` is a statutory balance sub-row."""
        return statement == "financial" and subrow_code in self.overall_financial.total_subrows

    def accounts_negated_rows(self, statement: str) -> frozenset[int]:
        """Return annual-accounts rows printed negative whose API views expose positive magnitudes."""
        if statement == "result":
            return self.accounts_result.negated_rows
        if statement == "financial":
            return self.accounts_financial.negated_rows
        return frozenset()

    def overall_to_partial_result_row(self, row_no: int, *, extended: bool = False) -> int | None:
        """Map an overall result row to its partial-plan row."""
        mapping = (
            self.overall_to_partial_result_rows_27
            if extended
            else self.overall_to_partial_result_rows_26
        )
        return mapping.get(row_no)

    def partial_to_overall_result_kind_row(self, row_no: int) -> int | None:
        """Map a partial result kind row to its overall/accounts row."""
        return self.partial_to_overall_result_kind_rows.get(row_no)

    def map_partial_result_row(
        self,
        row_no: int,
        *,
        source_extended: bool,
        target_extended: bool,
    ) -> int | None:
        """Translate a partial result row between standard and extended variants."""
        inserted = self.partial_result_27.global_expense_reduction
        if inserted is None:
            return row_no
        if source_extended and not target_extended:
            if row_no == inserted:
                return None
            return row_no - 1 if row_no > inserted else row_no
        if not source_extended and target_extended:
            return row_no + 1 if row_no >= inserted else row_no
        return row_no

    def partial_to_overall_result_row_key(self, row_no: int, *, has_of_which: bool) -> str | None:
        """Map a partial result plan row number to the proof's overall-plan row key."""
        form = self.partial_result
        if not has_of_which or row_no < form.of_which_discretionary:
            return str(row_no)
        if row_no == form.internal_income:
            return "internal_in"
        if row_no == form.internal_expenses:
            return "internal_out"
        if form.of_which_discretionary < row_no < form.internal_income:
            return str(row_no - 1)
        return None

    def has_extended_overall_result_closing(self, row_nos: Collection[int]) -> bool:
        """Return whether an overall result table prints the extended closing layout."""
        return self.overall_result.extended_closing_last_row in row_nos

    def is_overall_result_closing_row(self, row_no: int) -> bool:
        """Return whether ``row_no`` lies in the closing block below annual result."""
        return row_no > self.overall_result.result

    def is_overall_financial_cash_row(self, row_no: int) -> bool:
        """Return whether ``row_no`` lies in the overall financial cash block."""
        cash_change = self.overall_financial.cash_change
        return cash_change is not None and row_no >= cash_change

    def classify_result_closing_label(
        self,
        label: str,
        account_groups: Sequence[str] = (),
    ) -> str | None:
        """Classify an overall result closing row by printed label and account groups."""
        norm_label = " ".join(label.lower().split())
        groups = {g.strip() for g in account_groups if g.strip()}
        for rule in self.result_closing_label_rules:
            if rule.matches(norm_label, groups):
                return rule.role
        return None

    def overall_result_closing_role(
        self,
        row_no: int,
        label: str,
        account_groups: Sequence[str] = (),
        *,
        has_extended_closing: bool = False,
    ) -> str | None:
        """Classify a statutory closing row of an overall result plan."""
        if not self.is_overall_result_closing_row(row_no):
            return None
        by_label = self.classify_result_closing_label(label, account_groups)
        if by_label is not None:
            return by_label
        positions = (
            self.overall_result.closing_roles_extended
            if has_extended_closing
            else self.overall_result.closing_roles_standard
        )
        return positions.get(row_no)

    def proof_result_closing_key(self, row_no: int, label: str) -> str:
        """Return the proof's row key for a result row."""
        if row_no >= self.overall_result.closing_start_row:
            role = self.classify_result_closing_label(label)
            if role is not None and role in self.proof_closing_key_by_role:
                return self.proof_closing_key_by_role[role]
        return str(row_no)

    def classify_financial_closing_label(self, row_no: int, label: str) -> str | None:
        """Classify an overall financial cash closing row when the printed label names cash credits."""
        if not self.is_overall_financial_cash_row(row_no) or not label:
            return None
        credit_frag, opening_frag, closing_frag = self.cash_credit_closing_fragments
        if not credit_frag:
            return None
        norm = " ".join(label.lower().split())
        if credit_frag not in norm:
            return None
        if opening_frag and opening_frag in norm:
            return "opening_cash_credits"
        if closing_frag and closing_frag in norm:
            return "closing_cash_credits"
        return None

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
        if statement == "financial":
            if item is not None and row_no == self.overall_financial.investing:
                sub_spec = self.financial_subrow_specs.get(item.strip().lower())
                if sub_spec is not None:
                    return sub_spec
            closing_role = self.classify_financial_closing_label(row_no, label)
            if closing_role is not None:
                return self.financial_cash_credit_closing_specs.get(closing_role)
            return self.financial_row_specs.get(row_no)
        if statement == "result":
            if overall:
                direct = self.overall_result_row_specs.get(row_no)
                if direct is not None:
                    return direct
                role = self.overall_result_closing_role(
                    row_no,
                    label,
                    account_groups,
                    has_extended_closing=extended,
                )
                return self.closing_role_row_specs.get(role) if role is not None else None
            table = self.partial_result_27_row_specs if extended else self.partial_result_row_specs
            return table.get(row_no)
        return None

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
        spec = self.row_spec(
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

    def row_specs_payload(self) -> dict[str, dict[str, dict[str, object]]]:
        """Return the deterministic JSON-serialisable snapshot of statutory row metadata."""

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
            "partial_result": _encode_int(self.partial_result_row_specs),
            "partial_result_27": _encode_int(self.partial_result_27_row_specs),
            "overall_result": _encode_int(self.overall_result_row_specs),
            "overall_result_closing": _encode_str(self.closing_role_row_specs),
            "financial": _encode_int(self.financial_row_specs),
            "financial_subrows": _encode_str(self.financial_subrow_specs),
        }

    # --- Financing & chart of accounts --------------------------------------

    def financing_row_for_account(self, item_no: str | None) -> int | None:
        """Return the financial-plan row for a financing account number, or None.

        Matches all-digit account numbers of six or more digits whose
        three-digit account-group prefix belongs to the statutory financing
        block. Five-digit product numbers are ignored.
        """
        if item_no is None or len(item_no) < 6 or not item_no.isdigit():
            return None
        return self.financing_account_groups.get(item_no[:3])

    def financing_group_and_sign(self, account: str) -> tuple[int, int] | None:
        """Return ``(row_no, sign)`` for a 7-digit statutory financing account, or None."""
        if len(account) != 7 or not account.isdigit():
            return None
        return self.financing_account_signs.get(account[:3])

    def compute_financing_balance(self, amounts_by_row: Mapping[int, int]) -> int:
        """Compute the financing balance row from financing rows."""
        inflows = sum(amounts_by_row.get(r, 0) for r in self.overall_financial.financing_in_rows)
        outflows = sum(amounts_by_row.get(r, 0) for r in self.overall_financial.financing_out_rows)
        return inflows - outflows

    def compute_overall_cash_closing(self, amounts_by_row: Mapping[int, int]) -> int:
        """Compute the overall financial plan's closing cash row."""
        fin = self.overall_financial
        assert (
            fin.cash_change is not None
            and fin.cash_opening is not None
            and fin.cash_other_out is not None
            and fin.cash_other_in is not None
        )
        return (
            amounts_by_row.get(fin.cash_change, 0)
            + amounts_by_row.get(fin.cash_opening, 0)
            - amounts_by_row.get(fin.cash_other_out, 0)
            + amounts_by_row.get(fin.cash_other_in, 0)
        )

    def is_district_levy_account(self, item_code: str | None) -> bool:
        """Return whether ``item_code`` belongs to the statutory district levy account group."""
        return is_district_levy_account(item_code, prefix=self.district_levy_account_prefix)

    def lookup_account_chart(self, item_code: str | None) -> AccountChartInfo:
        """Look up cash-effect classification and citation by account number."""
        return lookup_account_chart(item_code, entries=self.account_chart_entries)

    def format_account_label(
        self, item_code: str | None, printed_label: str
    ) -> FormattedAccountLabel:
        """Format an account or table line's display label and resolve chart metadata."""
        return format_account_label(item_code, printed_label, entries=self.account_chart_entries)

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
        return match_line_label(label, catalogue=self.tax_overview_catalogue)

    def is_tax_overview_percent_line(self, label: str) -> bool:
        """Return whether ``label`` is a percentage-change line skipped by the reader."""
        return is_tax_overview_percent_line(label, prefixes=self.tax_overview_percent_line_prefixes)

    # --- Item-number classification -----------------------------------------

    def classify_item_no(self, item_no: str) -> tuple[str, str | None, str | None]:
        """Classify a printed ``item_no`` under this state's chart and product framework.

        Returns ``(item_kind, account, product)`` where ``item_kind`` is
        ``'account'``, ``'product'``, or ``'subrow'``.

        Raises:
            ValueError: If ``item_no`` matches none of this profile's item patterns.
        """
        cleaned = item_no.strip()
        if self.subrow_item_pattern.fullmatch(cleaned):
            return ("subrow", None, None)
        if self.account_item_pattern.fullmatch(cleaned):
            return ("account", cleaned, None)
        if self.product_item_pattern.fullmatch(cleaned):
            return ("product", None, cleaned)
        msg = (
            f"Cannot decide item_kind for item_no {item_no!r} under {self.name_en} "
            f"({self.code}) rules: does not match account, product, or model-form sub-row pattern"
        )
        raise ValueError(msg)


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
    partial_financial_cash_change_rule=Rule(44, (36, 43), optional=True),
    overall_result_base_rules=OVERALL_RESULT_BASE,
    overall_result_closing_standard_rule=Rule(24, (22, 23), optional=True),
    overall_result_closing_extended_rule=Rule(25, (22, 24), (23,)),
    overall_financial_rules=OVERALL_FINANCIAL,
    accounts_result_base_rules=ACCOUNTS_RESULT_BASE,
    accounts_result_closing_standard_rule=Rule(24, (22, 23), optional=True),
    accounts_result_closing_extended_rule=Rule(25, (22, 24), (23,)),
    accounts_financial_rules=ACCOUNTS_FINANCIAL,
    unnumbered_total_rules=MappingProxyType(dict(UNNUMBERED_TOTAL_RULES)),
    financial_subrow_triplets_plan=FINANCIAL_SUBROW_TRIPLETS_PLAN,
    financial_subrow_triplets_accounts=FINANCIAL_SUBROW_TRIPLETS_ACCOUNTS,
    overall_to_partial_result_rows_26=MappingProxyType(dict(OVERALL_TO_PARTIAL_RESULT_ROWS_26)),
    overall_to_partial_result_rows_27=MappingProxyType(dict(OVERALL_TO_PARTIAL_RESULT_ROWS_27)),
    partial_to_overall_result_kind_rows=MappingProxyType(dict(PARTIAL_TO_OVERALL_RESULT_KIND_ROWS)),
    valid_row_blocks=VALID_ROW_BLOCKS,
    partial_result_row_specs=MappingProxyType(dict(PARTIAL_RESULT_ROW_SPECS)),
    partial_result_27_row_specs=MappingProxyType(dict(PARTIAL_RESULT_27_ROW_SPECS)),
    overall_result_row_specs=MappingProxyType(dict(OVERALL_RESULT_ROW_SPECS)),
    closing_role_row_specs=MappingProxyType(dict(CLOSING_ROLE_ROW_SPECS)),
    result_closing_label_rules=RESULT_CLOSING_LABEL_RULES,
    proof_closing_key_by_role=MappingProxyType(dict(PROOF_CLOSING_KEY_BY_ROLE)),
    financial_row_specs=MappingProxyType(dict(FINANCIAL_ROW_SPECS)),
    financial_cash_credit_closing_specs=MappingProxyType(dict(FINANCIAL_CASH_CREDIT_CLOSING_SPECS)),
    cash_credit_closing_fragments=CASH_CREDIT_CLOSING_FRAGMENTS,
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
    organisation_kind_labels_de=SH_ORGANISATION_KIND_LABELS_DE,
    organisation_kind_labels_en=SH_ORGANISATION_KIND_LABELS_EN,
    holdings_overview_form=SH_HOLDINGS_OVERVIEW_FORM,
    schedule_forms=SH_STATUTORY_SCHEDULE_FORMS,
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
