"""Statutory budget schedule form definitions per federal state.

Every statutory schedule outside core result/financial statements (loans,
total municipal debt, liabilities by remaining term, credit-like leases,
commitment maturities, reserves/special items/provisions, five-year equity
and reserves, accounts-report debt overview, third-party money held, and
cash-flow memo redemption splits — plus future schedules for investments,
grants, balance sheets, and staffing) is declared here as pure state-law data
on :class:`~haushaltsrecht.StateProfile`.

Readers (such as ``budget_pdf.schedules``) and loaders know no state-specific
headings, row keys, column positions, or sum rules; they consume only the
:class:`StatutoryScheduleForm` entries handed on a ``StateProfile``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

__all__ = [
    "SH_STATUTORY_SCHEDULE_FORMS",
    "ScheduleColumnSpec",
    "ScheduleRowSpec",
    "ScheduleSumRule",
    "StatutoryScheduleForm",
]


@dataclass(frozen=True)
class ScheduleColumnSpec:
    """One column of a statutory schedule described by semantic meaning."""

    number: int | None
    meaning: str
    unit: str = "EUR"
    date_role: str | None = None  # "year_start" | "year_end" | "prior_year_end" | None
    header_tokens: tuple[str, ...] = ()
    # Relative year offset from document plan year when columns are positional (e.g. Nr. 4)
    year_offset: int | None = None


@dataclass(frozen=True)
class ScheduleRowSpec:
    """One stable semantic row of a statutory schedule form."""

    key: str
    code: str | None = None  # e.g. "4.2", "2.1", "792..5", "1"
    label_tokens: tuple[str, ...] = ()
    section: str | None = None
    is_total: bool = False
    unit: str = "EUR"
    # Horizontal/transposed index for dual-layout schedules such as Nr. 17
    horizontal_col: int | None = None
    transposed_row: int | None = None
    # Column meaning when a schedule transposes metrics into columns (e.g. Nr. 2)
    column_meaning: str | None = None
    # Optional sign convention (+1 or -1) for roll-forward checks
    rollforward_sign: int | None = None
    # Cross-state semantic role consumed by release reconciliation and debt_per_resident
    semantic_role: str | None = None
    # Whether the row must be present whenever the table is printed (else table is incomplete)
    required: bool = False
    # Platform-owned bilingual display labels used when a printed header cannot be assembled safely
    label_de: str | None = None
    label_en: str | None = None


@dataclass(frozen=True)
class ScheduleSumRule:
    """One arithmetic sum, roll-forward, or change rule to prove inside a schedule."""

    check_kind: str  # "rollforward" | "vertical_sum" | "horizontal_sum" | "total_debt_i" | "total_debt_ii" | "yoy_change"
    total_key: str
    add_keys: tuple[str, ...] = ()
    subtract_keys: tuple[str, ...] = ()
    # Optional horizontal column-meaning sum (e.g. maturity_lt_1y + maturity_1_5y + maturity_gt_5y == closing_stock)
    total_meaning: str | None = None
    add_meanings: tuple[str, ...] = ()
    subtract_meanings: tuple[str, ...] = ()


@dataclass(frozen=True)
class StatutoryScheduleForm:
    """Complete state-law description of one statutory budget schedule."""

    key: str
    legal_reference: str
    layout: str
    document_kinds: tuple[str, ...]
    heading_all_tokens: tuple[tuple[str, ...], ...]
    heading_any_tokens: tuple[str, ...] = ()
    exclude_tokens: tuple[str, ...] = ("inhaltsverzeichnis",)
    default_unit_eur: int | None = 1_000
    unit_scale_tokens: tuple[tuple[str, int], ...] = (
        ("mio. eur", 1_000_000),
        ("mio. €", 1_000_000),
        ("mio.eur", 1_000_000),
        ("mio.€", 1_000_000),
        ("mio eur", 1_000_000),
        ("mio.", 1_000_000),
        ("teur", 1_000),
        ("t€", 1_000),
        ("in eur", 1),
        ("in €", 1),
        ("eur", 1),
        ("€", 1),
    )
    columns: tuple[ScheduleColumnSpec, ...] = ()
    rows: tuple[ScheduleRowSpec, ...] = ()
    sum_rules: tuple[ScheduleSumRule, ...] = ()
    empty_notice_tokens: tuple[str, ...] = (
        "fehlanzeige",
        "keine angaben gemacht werden",
        "liegen nicht vor",
    )
    empty_cell_markers: frozenset[str] = frozenset({"-", "--", "—", "–", "keine", "*"})
    actual_tokens: frozenset[str] = frozenset({"ist", "ist-ergebnis", "ergebnis"})
    plan_tokens: frozenset[str] = frozenset(
        {"soll", "plan", "planung", "ansatz", "fortgeschriebener"}
    )
    col_number_prefix: tuple[str, ...] = ("1", "2", "3", "4")
    footer_line_patterns: tuple[str, ...] = (
        r"^erstellt\s+am\b.*",
        r"^seite\s+\d+.*",
        r"^vorbericht\s+\d+.*",
    )
    # Optional relative year offset for an unlabelled "Ist" column in a plan/supplement
    # memo table (e.g. -2 in Schleswig-Holstein Muster 2/4/6).
    unlabelled_actual_year_offset: int | None = None
    # Candidate monetary scales (in EUR, e.g. (1000,)) to test when a table prints no unit
    # header and its stock rows match explicit-unit tables of the same document.
    implicit_unit_candidates_eur: tuple[int, ...] = ()
    # Optional readable-section landmark tokens bracketing where this schedule sits
    # when its own pages have undecodable coded fonts (used to pinpoint the coded block).
    unreadable_after_tokens: tuple[str, ...] = ()
    unreadable_before_tokens: tuple[str, ...] = ()
    # Relative reference priority for cross-schedule stock comparisons (higher wins as reference).
    cross_schedule_priority: int = 0
    # State-language header/section/column classification tokens consumed by budget_pdf.schedules.
    header_skip_tokens: tuple[str, ...] = ()
    date_column_tokens: tuple[str, ...] = ()
    memo_section_token: str | None = "nachrichtlich"
    memo_section_name: str | None = None
    total_row_token: str | None = "summe"
    row_code_pattern: str | None = None
    section_heading_pattern: str | None = None
    # A section number that stands on a line of its own beside its wrapped heading.
    section_number_pattern: str | None = None
    supplement_heading_tokens: tuple[str, ...] = ()
    open_ended_year_tokens: tuple[str, ...] = ()
    continuation_stop_tokens: tuple[str, ...] = ()
    skip_column_tokens: tuple[str, ...] = ()
    prior_year_tokens: tuple[str, ...] = ()
    supplement_previous_tokens: tuple[str, ...] = ()
    supplement_change_tokens: tuple[str, ...] = ()
    supplement_new_tokens: tuple[str, ...] = ()
    change_column_tokens: tuple[str, ...] = ("+/-", "veränder")
    # Footnote substrings marking a historical accounting-regime transition (e.g. cameralistic).
    accounting_regime_footnote_tokens: tuple[str, ...] = ()
    stop_heading_tokens: tuple[str, ...] = ("§ 6 abs", "§ 1 abs")
    memo_prefix_tokens: tuple[str, ...] = ("nachrichtlich:", "nachrichtlich")
    footnote_number_prefixes: tuple[str, ...] = ()
    dynamic_row_key_prefix: str = "plan_"
    footnote_hints: tuple[str, ...] = (
        "restkreditermächtigung",
        "zahlen gem",
        "kameralistischem",
        "anmerkung zu den",
        "hinweise:",
        "bei ämtern",
        "die fortgeschriebenen",
        "übertragene ermächtigungen",
        "die ziffern geben",
        "laufende nummerierung",
    )


_SH_COMMON_FOOTER_PATTERNS: tuple[str, ...] = (
    r"^erstellt\s+am\b.*",
    r"^seite\s+\d+.*",
    r"^vorbericht\s+\d+.*",
    r"^lagebericht\b.*",
    r"^anhang\s+zum\s+jahresabschluss\b.*",
)

_SH_UNIT_SCALE_TOKENS: tuple[tuple[str, int], ...] = (
    ("mio. eur", 1_000_000),
    ("mio. €", 1_000_000),
    ("mio.eur", 1_000_000),
    ("mio.€", 1_000_000),
    ("mio eur", 1_000_000),
    ("mio.", 1_000_000),
    ("mio", 1_000_000),
    ("teur", 1_000),
    ("t€", 1_000),
    ("in eur", 1),
    ("in €", 1),
    ("eur", 1),
    ("€", 1),
)

SH_LOANS_NR2_FORM = StatutoryScheduleForm(
    key="loans_nr2",
    legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO SH",
    layout="year_rows_numbered_cols",
    document_kinds=("budget_plan", "supplementary_budget"),
    heading_all_tokens=(
        ("nr. 2", "verbindlichkeiten aus krediten"),
        ("nr.2", "verbindlichkeiten aus krediten"),
        ("§ 6", "nr. 2"),
    ),
    default_unit_eur=1_000,
    cross_schedule_priority=2,
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    columns=(
        ScheduleColumnSpec(number=2, meaning="opening_stock", unit="EUR", date_role="year_start"),
        ScheduleColumnSpec(number=3, meaning="inflow", unit="EUR"),
        ScheduleColumnSpec(number=4, meaning="outflow", unit="EUR"),
        ScheduleColumnSpec(number=5, meaning="closing_stock", unit="EUR", date_role="year_end"),
        ScheduleColumnSpec(
            number=6,
            meaning="per_resident_printed",
            unit="EUR_per_resident",
            date_role="year_end",
        ),
        ScheduleColumnSpec(
            number=7,
            meaning="carryover_authorisation",
            unit="EUR",
            date_role="year_end",
        ),
    ),
    rows=(
        ScheduleRowSpec(
            key="loans_opening",
            label_tokens=("stand am 01.01.",),
            column_meaning="opening_stock",
            required=True,
            label_de="Kreditbestand am 01.01.",
            label_en="Loan stock on 1 January",
        ),
        ScheduleRowSpec(
            key="loans_borrowing",
            label_tokens=("kreditaufnahmen",),
            column_meaning="inflow",
            semantic_role="core_loan_borrowing",
            required=True,
            label_de="Kreditaufnahmen",
            label_en="New borrowing",
        ),
        ScheduleRowSpec(
            key="loans_repayment",
            label_tokens=("tilgung",),
            column_meaning="outflow",
            semantic_role="core_loan_redemption",
            required=True,
            label_de="Tilgung",
            label_en="Redemption",
        ),
        ScheduleRowSpec(
            key="loans_closing",
            label_tokens=("stand am 31.12.",),
            column_meaning="closing_stock",
            semantic_role="core_loan_stock",
            required=True,
            label_de="Kreditbestand am 31.12.",
            label_en="Loan stock on 31 December",
        ),
        ScheduleRowSpec(
            key="loans_per_resident_printed",
            label_tokens=("eur / ew.",),
            unit="EUR_per_resident",
            column_meaning="per_resident_printed",
            semantic_role="printed_per_resident_loans",
            label_de="Kreditbestand am 31.12. je Einwohnerin und Einwohner (gedruckt)",
            label_en="Loan stock on 31 December per resident (printed)",
        ),
        ScheduleRowSpec(
            key="loans_carryover_authorisation",
            label_tokens=("restkreditermächtigung",),
            column_meaning="carryover_authorisation",
            label_de="Nachrichtlich: Restkreditermächtigung",
            label_en="Memo: carried-forward borrowing authorisation",
        ),
    ),
    sum_rules=(
        ScheduleSumRule(
            check_kind="rollforward",
            total_key="loans_closing",
            add_keys=("loans_opening", "loans_borrowing"),
            subtract_keys=("loans_repayment",),
            total_meaning="closing_stock",
            add_meanings=("opening_stock", "inflow"),
            subtract_meanings=("outflow",),
        ),
    ),
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
    stop_heading_tokens=("nr. 3", "nr.3", "nr. 4", "nr.4", "übernommenen bürgschaften"),
)

SH_TOTAL_DEBT_NR17_FORM = StatutoryScheduleForm(
    key="total_debt_nr17",
    legal_reference="§ 6 Abs. 1 Nr. 17 GemHVO SH",
    layout="nr17_dual",
    document_kinds=("budget_plan", "supplementary_budget"),
    heading_all_tokens=(
        ("nr. 17",),
        ("nr.17",),
        ("übersicht über die gesamtverschuldung",),
    ),
    default_unit_eur=1_000_000,
    cross_schedule_priority=1,
    accounting_regime_footnote_tokens=("kameral",),
    memo_prefix_tokens=("nachrichtlich:", "ist:", "soll:"),
    footnote_number_prefixes=("jahresergebnis",),
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    rows=(
        ScheduleRowSpec(
            key="core_loans",
            code="1",
            label_tokens=("kredite nach §",),
            horizontal_col=2,
            transposed_row=1,
            column_meaning="stock_at_date",
            semantic_role="core_loan_stock",
            label_de="Kredite des Kernhaushalts",
            label_en="Core-budget investment loans",
        ),
        ScheduleRowSpec(
            key="cash_loans",
            code="2",
            label_tokens=("kassenkredite",),
            horizontal_col=3,
            transposed_row=2,
            column_meaning="stock_at_date",
            semantic_role="cash_loans",
            label_de="Kassenkredite",
            label_en="Cash-flow loans",
        ),
        ScheduleRowSpec(
            key="municipal_enterprises",
            code="3",
            label_tokens=("eigenbetriebe",),
            horizontal_col=4,
            transposed_row=3,
            column_meaning="stock_at_date",
            label_de="Eigenbetriebe und andere Sondervermögen",
            label_en="Municipal enterprises and special funds",
        ),
        ScheduleRowSpec(
            key="public_institutions_gt50",
            code="4",
            label_tokens=("kommunalunternehmen", ">50%"),
            horizontal_col=5,
            transposed_row=4,
            column_meaning="stock_at_date",
            label_de="Kommunalunternehmen (> 50 %)",
            label_en="Public-law institutions (> 50%)",
        ),
        ScheduleRowSpec(
            key="other_institutions",
            code="5",
            label_tokens=("andere anstalten",),
            horizontal_col=6,
            transposed_row=5,
            column_meaning="stock_at_date",
            label_de="Andere Anstalten",
            label_en="Other public institutions",
        ),
        ScheduleRowSpec(
            key="associations_gt50",
            code="6",
            label_tokens=("zweckverbände", ">50%"),
            horizontal_col=7,
            transposed_row=6,
            column_meaning="stock_at_date",
            label_de="Zweckverbände (> 50 %)",
            label_en="Special-purpose associations (> 50%)",
        ),
        ScheduleRowSpec(
            key="companies",
            code="7",
            label_tokens=("gesellschaften",),
            horizontal_col=8,
            transposed_row=7,
            column_meaning="stock_at_date",
            label_de="Gesellschaften (> 50 %)",
            label_en="Municipal companies (> 50%)",
        ),
        ScheduleRowSpec(
            key="total_debt_i",
            code="8",
            label_tokens=("gesamt i",),
            is_total=True,
            horizontal_col=9,
            transposed_row=8,
            column_meaning="stock_at_date",
            semantic_role="total_debt_primary",
            label_de="Gesamtverschuldung I",
            label_en="Total municipal debt I",
        ),
        ScheduleRowSpec(
            key="total_debt_i_per_resident_printed",
            code="9",
            label_tokens=("gesamt i", "eur/ew"),
            is_total=True,
            unit="EUR_per_resident",
            horizontal_col=10,
            transposed_row=9,
            column_meaning="per_resident_printed",
            semantic_role="printed_per_resident_total_debt",
            label_de="Gesamtverschuldung I je Einwohnerin und Einwohner (gedruckt)",
            label_en="Total municipal debt I per resident (printed)",
        ),
        ScheduleRowSpec(
            key="public_institutions_20_50",
            code="10",
            label_tokens=("kommunalunternehmen", "20%"),
            horizontal_col=11,
            transposed_row=10,
            column_meaning="stock_at_date",
            label_de="Kommunalunternehmen (20 % bis 50 %)",
            label_en="Public-law institutions (20% to 50%)",
        ),
        ScheduleRowSpec(
            key="associations_20_50",
            code="11",
            label_tokens=("zweckverbände", "20%"),
            horizontal_col=12,
            transposed_row=11,
            column_meaning="stock_at_date",
            label_de="Zweckverbände (20 % bis 50 %)",
            label_en="Special-purpose associations (20% to 50%)",
        ),
        ScheduleRowSpec(
            key="other_companies",
            code="12",
            label_tokens=("andere gesellschaften",),
            horizontal_col=13,
            transposed_row=12,
            column_meaning="stock_at_date",
            label_de="Andere Gesellschaften (20 % bis 50 %)",
            label_en="Other companies (20% to 50%)",
        ),
        ScheduleRowSpec(
            key="total_debt_ii",
            code="13",
            label_tokens=("gesamt ii",),
            is_total=True,
            horizontal_col=14,
            transposed_row=13,
            column_meaning="stock_at_date",
            semantic_role="total_debt_secondary",
            label_de="Gesamtverschuldung II",
            label_en="Total municipal debt II",
        ),
        ScheduleRowSpec(
            key="total_debt_ii_per_resident_printed",
            code="14",
            label_tokens=("gesamt ii", "eur/ew"),
            is_total=True,
            unit="EUR_per_resident",
            horizontal_col=15,
            transposed_row=14,
            column_meaning="per_resident_printed",
            label_de="Gesamtverschuldung II je Einwohnerin und Einwohner (gedruckt)",
            label_en="Total municipal debt II per resident (printed)",
        ),
        ScheduleRowSpec(
            key="credit_like",
            code="15",
            label_tokens=("kreditähnliche",),
            horizontal_col=16,
            transposed_row=15,
            column_meaning="stock_at_date",
            semantic_role="credit_like_stock",
            label_de="Kreditähnliche Rechtsgeschäfte",
            label_en="Credit-like transactions",
        ),
        ScheduleRowSpec(
            key="credit_like_per_resident_printed",
            code="16",
            label_tokens=("kreditähnliche", "eur/ew"),
            unit="EUR_per_resident",
            horizontal_col=17,
            transposed_row=16,
            column_meaning="per_resident_printed",
            label_de="Kreditähnliche Rechtsgeschäfte je Einwohnerin und Einwohner (gedruckt)",
            label_en="Credit-like transactions per resident (printed)",
        ),
        ScheduleRowSpec(
            key="guarantees",
            code="17",
            label_tokens=("bürgschaften",),
            horizontal_col=18,
            transposed_row=17,
            column_meaning="stock_at_date",
            label_de="Bürgschaften",
            label_en="Guarantees",
        ),
        ScheduleRowSpec(
            key="guarantees_per_resident_printed",
            code="18",
            label_tokens=("bürgschaften", "eur/ew"),
            unit="EUR_per_resident",
            horizontal_col=19,
            transposed_row=18,
            column_meaning="per_resident_printed",
            label_de="Bürgschaften je Einwohnerin und Einwohner (gedruckt)",
            label_en="Guarantees per resident (printed)",
        ),
        ScheduleRowSpec(
            key="trust_assets",
            code="19",
            label_tokens=("treuhandvermögen",),
            horizontal_col=20,
            transposed_row=None,
            column_meaning="stock_at_date",
            label_de="Treuhandvermögen",
            label_en="Trust assets",
        ),
        ScheduleRowSpec(
            key="foundations",
            code="20",
            label_tokens=("stiftungen",),
            horizontal_col=21,
            transposed_row=None,
            column_meaning="stock_at_date",
            label_de="Stiftungen",
            label_en="Foundations",
        ),
    ),
    sum_rules=(
        ScheduleSumRule(
            check_kind="total_debt_i",
            total_key="total_debt_i",
            add_keys=(
                "core_loans",
                "cash_loans",
                "municipal_enterprises",
                "public_institutions_gt50",
                "other_institutions",
                "associations_gt50",
                "companies",
            ),
        ),
        ScheduleSumRule(
            check_kind="total_debt_ii",
            total_key="total_debt_ii",
            add_keys=(
                "core_loans",
                "cash_loans",
                "municipal_enterprises",
                "public_institutions_gt50",
                "other_institutions",
                "associations_gt50",
                "companies",
                "public_institutions_20_50",
                "associations_20_50",
                "other_companies",
            ),
        ),
    ),
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
)

SH_LIABILITIES_MATURITY_FORM = StatutoryScheduleForm(
    key="liabilities_maturity",
    legal_reference="§ 51 Abs. 3 Nr. 3 GemHVO SH (Anhang Anlage 4.2)",
    layout="liabilities_maturity",
    document_kinds=("annual_accounts",),
    heading_all_tokens=(
        ("verbindlichkeitenspiegel",),
        ("4.2", "verbindlichkeitenspiegel"),
    ),
    unreadable_after_tokens=("schlussbilanz",),
    unreadable_before_tokens=("anlagenspiegel",),
    cross_schedule_priority=4,
    header_skip_tokens=("verbindlichkeiten", "art der", "gesamtbetrag", "restlaufzeit"),
    memo_section_name="Nachrichtlich",
    row_code_pattern=r"(?:^|\b)(4(?:\.\d+){1,2})\b",
    default_unit_eur=1,
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    columns=(
        ScheduleColumnSpec(number=3, meaning="closing_stock", unit="EUR", date_role="year_end"),
        ScheduleColumnSpec(number=4, meaning="maturity_lt_1y", unit="EUR", date_role="year_end"),
        ScheduleColumnSpec(number=5, meaning="maturity_1_5y", unit="EUR", date_role="year_end"),
        ScheduleColumnSpec(number=6, meaning="maturity_gt_5y", unit="EUR", date_role="year_end"),
        ScheduleColumnSpec(
            number=7, meaning="opening_stock", unit="EUR", date_role="prior_year_end"
        ),
    ),
    rows=(
        ScheduleRowSpec(key="bonds", code="4.1", label_tokens=("anleihen",)),
        ScheduleRowSpec(
            key="investment_loans",
            code="4.2",
            label_tokens=("krediten für investitionen",),
            is_total=True,
            semantic_role="core_loan_stock",
            required=True,
        ),
        ScheduleRowSpec(
            key="investment_loans_affiliated",
            code="4.2.1",
            label_tokens=("verbundenen unternehmen",),
        ),
        ScheduleRowSpec(
            key="investment_loans_public",
            code="4.2.2",
            label_tokens=("öffentlichen bereich",),
        ),
        ScheduleRowSpec(
            key="investment_loans_private",
            code="4.2.3",
            label_tokens=("privaten kreditmarkt",),
        ),
        ScheduleRowSpec(
            key="cash_loans",
            code="4.3",
            label_tokens=("kassenkrediten",),
            semantic_role="cash_loans",
        ),
        ScheduleRowSpec(
            key="credit_like",
            code="4.4",
            label_tokens=("kreditaufnahmen wirtschaftlich gleichkommen",),
            semantic_role="credit_like_stock",
        ),
        ScheduleRowSpec(
            key="trade_payables",
            code="4.5",
            label_tokens=("lieferungen und leistungen",),
        ),
        ScheduleRowSpec(
            key="transfer_payables",
            code="4.6",
            label_tokens=("transferleistungen",),
        ),
        ScheduleRowSpec(
            key="other_liabilities",
            code="4.7",
            label_tokens=("sonstige verbindlichkeiten",),
        ),
        ScheduleRowSpec(
            key="total_liabilities",
            code="summe",
            label_tokens=("summe",),
            is_total=True,
            semantic_role="total_liabilities",
            required=True,
        ),
        ScheduleRowSpec(
            key="memo_credit_like_off_balance",
            label_tokens=("schulden aus vorgän",),
            section="Nachrichtlich",
        ),
        ScheduleRowSpec(
            key="memo_special_funds",
            label_tokens=("schulden der sonder",),
            section="Nachrichtlich",
        ),
        ScheduleRowSpec(
            key="memo_special_funds_loans",
            label_tokens=("- aus krediten",),
            section="Nachrichtlich",
        ),
        ScheduleRowSpec(
            key="memo_special_funds_credit_like",
            label_tokens=("- aus vorgängen",),
            section="Nachrichtlich",
        ),
    ),
    sum_rules=(
        ScheduleSumRule(
            check_kind="horizontal_sum",
            total_key="*",
            total_meaning="closing_stock",
            add_meanings=("maturity_lt_1y", "maturity_1_5y", "maturity_gt_5y"),
        ),
        ScheduleSumRule(
            check_kind="vertical_sum",
            total_key="investment_loans",
            add_keys=(
                "investment_loans_affiliated",
                "investment_loans_public",
                "investment_loans_private",
            ),
        ),
        ScheduleSumRule(
            check_kind="vertical_sum",
            total_key="total_liabilities",
            add_keys=(
                "bonds",
                "investment_loans",
                "cash_loans",
                "credit_like",
                "trade_payables",
                "transfer_payables",
                "other_liabilities",
            ),
        ),
    ),
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
)

SH_CREDIT_LIKE_NR9_FORM = StatutoryScheduleForm(
    key="credit_like_nr9",
    legal_reference="§ 6 Abs. 1 Nr. 9 GemHVO SH",
    layout="dynamic_rows_year_cols",
    document_kinds=("budget_plan", "supplementary_budget"),
    heading_all_tokens=(
        ("nr. 9", "kreditähnlichen"),
        ("nr.9", "kreditähnlichen"),
        ("übersicht über die kreditähnlichen rechtsgeschäfte",),
    ),
    header_skip_tokens=(
        "grund",
        "beginn",
        "ende",
        "vertrags",
        "bezeichnung",
        "in eur",
        "in teur",
        "gesamt",
    ),
    date_column_tokens=("beginn", "ende"),
    default_unit_eur=1,
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
    stop_heading_tokens=("hinweise:", "weitere leasing", "nr. 10", "nr.10"),
)

SH_VE_MATURITIES_FORM = StatutoryScheduleForm(
    key="ve_maturities",
    legal_reference="§ 1 Abs. 2 Nr. 4 GemHVO SH",
    layout="ve_matrix",
    document_kinds=("budget_plan", "supplementary_budget"),
    heading_all_tokens=(
        ("§ 1 abs. 2 nr. 4",),
        ("§ 1 abs.2 nr. 4",),
        ("§ 1 abs. 2 nr.4",),
        ("verpflichtungsermächtigungen", "voraussichtlich fällig"),
    ),
    exclude_tokens=("inhaltsverzeichnis", "bildung und bewirtschaftung"),
    memo_section_name="Nachrichtlich",
    supplement_heading_tokens=("nachtrag",),
    supplement_previous_tokens=("bisher",),
    supplement_change_tokens=("+/-", "nachtrag"),
    supplement_new_tokens=("neu",),
    open_ended_year_tokens=("folgejahr",),
    dynamic_row_key_prefix="ve_plan_",
    default_unit_eur=1,
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    rows=(
        ScheduleRowSpec(
            key="ve_total",
            label_tokens=("summe:", "summe"),
            is_total=True,
            column_meaning="maturity_year",
        ),
        ScheduleRowSpec(
            key="memo_planned_borrowing",
            label_tokens=("mittelfristigen finanzplanung", "kreditaufnahmen"),
            section="Nachrichtlich",
            column_meaning="memo_borrowing",
        ),
    ),
    sum_rules=(
        ScheduleSumRule(
            check_kind="vertical_sum",
            total_key="ve_total",
        ),
    ),
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
    stop_heading_tokens=("anmerkung zu den", "§ 1 abs. 2 nr. 5", "§ 6 abs"),
)

SH_RESERVES_PROVISIONS_NR4_FORM = StatutoryScheduleForm(
    key="reserves_provisions_nr4",
    legal_reference="§ 6 Abs. 1 Nr. 4 GemHVO SH",
    layout="numbered_section_rows_cols",
    document_kinds=("budget_plan", "supplementary_budget"),
    heading_all_tokens=(
        ("nr. 4", "sonderrücklage"),
        ("nr.4", "sonderrücklage"),
        ("stand der sonderrücklage", "rückstellungen"),
        ("§ 6", "nr. 4"),
    ),
    default_unit_eur=1_000,
    row_code_pattern=r"^(\d+\.\d{1,2})\b",
    section_heading_pattern=r"[123]\s+\S+",
    section_number_pattern=r"[123]",
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    columns=(
        ScheduleColumnSpec(
            number=3,
            meaning="opening_stock",
            unit="EUR",
            date_role="year_start",
            year_offset=-2,
        ),
        ScheduleColumnSpec(
            number=4,
            meaning="opening_stock",
            unit="EUR",
            date_role="year_start",
            year_offset=-1,
        ),
        ScheduleColumnSpec(
            number=5,
            meaning="opening_stock",
            unit="EUR",
            date_role="year_start",
            year_offset=0,
        ),
        ScheduleColumnSpec(
            number=6,
            meaning="addition",
            unit="EUR",
            year_offset=0,
        ),
        ScheduleColumnSpec(
            number=7,
            meaning="withdrawal",
            unit="EUR",
            year_offset=0,
        ),
        ScheduleColumnSpec(
            number=8,
            meaning="closing_stock",
            unit="EUR",
            date_role="year_end",
            year_offset=0,
        ),
    ),
    rows=(
        ScheduleRowSpec(
            key="special_reserves_grants",
            code="1.1",
            label_tokens=("nicht aufzulösende zuschüsse",),
            section="1 Sonderrücklage",
        ),
        ScheduleRowSpec(
            key="special_reserves_allocations",
            code="1.2",
            label_tokens=("nicht aufzulösende zuweisungen",),
            section="1 Sonderrücklage",
        ),
        ScheduleRowSpec(
            key="special_reserves_parking",
            code="1.3",
            label_tokens=("stellplatzrücklage",),
            section="1 Sonderrücklage",
        ),
        ScheduleRowSpec(
            key="special_reserves_total",
            code="1.4",
            label_tokens=("zwischensumme zu 1",),
            section="1 Sonderrücklage",
            is_total=True,
        ),
        ScheduleRowSpec(
            key="special_items_grants",
            code="2.1",
            label_tokens=("aufzulösende zuschüsse",),
            section="2 Sonderposten",
        ),
        ScheduleRowSpec(
            key="special_items_allocations",
            code="2.2",
            label_tokens=("aufzulösende zuweisungen",),
            section="2 Sonderposten",
        ),
        ScheduleRowSpec(
            key="special_items_contributions",
            code="2.3",
            label_tokens=("aufzulösende beiträge",),
            section="2 Sonderposten",
        ),
        ScheduleRowSpec(
            key="special_items_contributions_non_dissolving",
            code="2.4",
            label_tokens=("nicht aufzulösende beiträge",),
            section="2 Sonderposten",
        ),
        ScheduleRowSpec(
            key="special_items_fee_equalisation",
            code="2.5",
            label_tokens=("gebührenausgleich",),
            section="2 Sonderposten",
        ),
        ScheduleRowSpec(
            key="special_items_trust_assets",
            code="2.6",
            label_tokens=("treuhandvermögen",),
            section="2 Sonderposten",
        ),
        ScheduleRowSpec(
            key="special_items_grave_care",
            code="2.7",
            label_tokens=("dauergrabpflege",),
            section="2 Sonderposten",
        ),
        ScheduleRowSpec(
            key="special_items_other",
            code="2.8",
            label_tokens=("sonstige sonderposten",),
            section="2 Sonderposten",
        ),
        ScheduleRowSpec(
            key="special_items_total",
            code="2.9",
            label_tokens=("zwischensumme zu 2",),
            section="2 Sonderposten",
            is_total=True,
        ),
        ScheduleRowSpec(
            key="provisions_pensions",
            code="3.1",
            label_tokens=("pensionsrückstellungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_medical_aid",
            code="3.2",
            label_tokens=("beihilfenrückstellungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_partial_retirement",
            code="3.3",
            label_tokens=("altersteilzeitrückstellungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_future_costs",
            code="3.4",
            label_tokens=("später entstehende kosten",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_contaminated_sites",
            code="3.5",
            label_tokens=("altlastenrückstellungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_taxes",
            code="3.6",
            label_tokens=("steuerrückstellungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_litigation",
            code="3.7",
            label_tokens=("verfahrensrückstellungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_fiscal_equalisation",
            code="3.8",
            label_tokens=("finanzausgleichsrückstellungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_maintenance",
            code="3.9",
            label_tokens=("instandhaltungsrückstellungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_outstanding_invoices",
            code="3.10",
            label_tokens=("lieferungen und leistungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_other",
            code="3.11",
            label_tokens=("sonstige rückstellungen",),
            section="3 Rückstellungen",
        ),
        ScheduleRowSpec(
            key="provisions_total",
            code="3.12",
            label_tokens=("zwischensumme zu 3",),
            section="3 Rückstellungen",
            is_total=True,
        ),
    ),
    sum_rules=(
        ScheduleSumRule(
            check_kind="vertical_sum",
            total_key="special_reserves_total",
            add_keys=(
                "special_reserves_grants",
                "special_reserves_allocations",
                "special_reserves_parking",
            ),
        ),
        ScheduleSumRule(
            check_kind="vertical_sum",
            total_key="special_items_total",
            add_keys=(
                "special_items_grants",
                "special_items_allocations",
                "special_items_contributions",
                "special_items_contributions_non_dissolving",
                "special_items_fee_equalisation",
                "special_items_trust_assets",
                "special_items_grave_care",
                "special_items_other",
            ),
        ),
        ScheduleSumRule(
            check_kind="vertical_sum",
            total_key="provisions_total",
            add_keys=(
                "provisions_pensions",
                "provisions_medical_aid",
                "provisions_partial_retirement",
                "provisions_future_costs",
                "provisions_contaminated_sites",
                "provisions_taxes",
                "provisions_litigation",
                "provisions_fiscal_equalisation",
                "provisions_maintenance",
                "provisions_outstanding_invoices",
                "provisions_other",
            ),
        ),
        ScheduleSumRule(
            check_kind="rollforward",
            total_key="*",
            total_meaning="closing_stock",
            add_meanings=("opening_stock", "addition"),
            subtract_meanings=("withdrawal",),
        ),
    ),
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
    stop_heading_tokens=("nr. 5", "nr.5"),
)

SH_EQUITY_RESERVES_5YR_FORM = StatutoryScheduleForm(
    key="equity_reserves_5yr",
    legal_reference="§ 52 GemHVO SH (Lagebericht, Rücklagenentwicklung)",
    layout="date_cols_table",
    document_kinds=("annual_accounts",),
    heading_all_tokens=(
        ("rücklagenentwicklung",),
        ("summe eigenkapital", "allgemeine rücklage"),
    ),
    unreadable_after_tokens=("anlagenspiegel",),
    unreadable_before_tokens=("ergebnisrechnung",),
    header_skip_tokens=("in eur", "in %", "in €", "buchwert", "bilanzposition"),
    default_unit_eur=1,
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    rows=(
        ScheduleRowSpec(
            key="general_reserve", label_tokens=("allgemeine rücklage",), required=True
        ),
        ScheduleRowSpec(key="result_reserve", label_tokens=("ergebnisrücklage",), required=True),
        ScheduleRowSpec(
            key="carried_forward_deficit",
            label_tokens=("vorgetragener jahresfehlbetrag",),
        ),
        ScheduleRowSpec(
            key="annual_result",
            label_tokens=("jahresüberschuss", "jahresfehlbetrag"),
        ),
        ScheduleRowSpec(
            key="equity_total",
            label_tokens=("summe eigenkapital",),
            is_total=True,
            required=True,
        ),
    ),
    sum_rules=(
        ScheduleSumRule(
            check_kind="vertical_sum",
            total_key="equity_total",
            add_keys=(
                "general_reserve",
                "result_reserve",
                "carried_forward_deficit",
                "annual_result",
            ),
        ),
        ScheduleSumRule(
            check_kind="yoy_change",
            total_key="*",
            total_meaning="change",
        ),
    ),
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
)

SH_DEBT_OVERVIEW_REPORT_FORM = StatutoryScheduleForm(
    key="debt_overview_report",
    legal_reference="§ 52 GemHVO SH (Lagebericht, Schuldenübersicht)",
    layout="date_cols_table",
    document_kinds=("annual_accounts",),
    heading_all_tokens=(
        ("schuldenübersicht", "verbindlichkeiten gesamt"),
        ("bilanzposition", "verbindlichkeiten gesamt"),
    ),
    unreadable_after_tokens=("anlagenspiegel",),
    unreadable_before_tokens=("ergebnisrechnung",),
    implicit_unit_candidates_eur=(1_000,),
    cross_schedule_priority=3,
    header_skip_tokens=("in eur", "in %", "in €", "buchwert", "bilanzposition"),
    change_column_tokens=("+/-", "veränder", "abweichung"),
    default_unit_eur=1,
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    rows=(
        ScheduleRowSpec(
            key="total_liabilities",
            label_tokens=("verbindlichkeiten gesamt",),
            is_total=True,
            semantic_role="total_liabilities",
            required=True,
        ),
        ScheduleRowSpec(
            key="investment_loans",
            label_tokens=("krediten für investitionen",),
            semantic_role="core_loan_stock",
            required=True,
        ),
        ScheduleRowSpec(
            key="cash_loans",
            label_tokens=("kassenkrediten",),
            semantic_role="cash_loans",
            required=True,
        ),
        ScheduleRowSpec(
            key="other_liabilities",
            label_tokens=("andere verbindlichkeiten",),
            required=True,
        ),
    ),
    sum_rules=(
        ScheduleSumRule(
            check_kind="vertical_sum",
            total_key="total_liabilities",
            add_keys=("investment_loans", "cash_loans", "other_liabilities"),
        ),
        ScheduleSumRule(
            check_kind="yoy_change",
            total_key="*",
            total_meaning="change",
        ),
    ),
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
)

SH_THIRD_PARTY_FUNDS_MEMO_FORM = StatutoryScheduleForm(
    key="third_party_funds_memo",
    legal_reference="§ 14 GemHVO SH (Finanzrechnung Nachrichtlich: Fremde Finanzmittel)",
    layout="memo_rollforward",
    document_kinds=("annual_accounts",),
    heading_all_tokens=(
        ("fremde finanzmittel", "§ 14"),
        ("fremde finanzmittel", "bestand vorjahr"),
    ),
    default_unit_eur=1,
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    rows=(
        ScheduleRowSpec(
            key="third_party_opening",
            label_tokens=("bestand vorjahr",),
            column_meaning="opening_stock",
            rollforward_sign=1,
            semantic_role="third_party_opening",
            required=True,
        ),
        ScheduleRowSpec(
            key="third_party_inflows",
            label_tokens=("einzahlungen",),
            column_meaning="inflow",
            rollforward_sign=1,
            required=True,
        ),
        ScheduleRowSpec(
            key="third_party_outflows",
            label_tokens=("auszahlungen",),
            column_meaning="outflow",
            rollforward_sign=-1,
            required=True,
        ),
        ScheduleRowSpec(
            key="third_party_closing",
            label_tokens=("bestand haushaltsjahr",),
            is_total=True,
            column_meaning="closing_stock",
            semantic_role="third_party_closing",
            required=True,
        ),
    ),
    sum_rules=(
        ScheduleSumRule(
            check_kind="rollforward",
            total_key="third_party_closing",
            add_keys=("third_party_opening", "third_party_inflows"),
            subtract_keys=("third_party_outflows",),
        ),
    ),
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
)

SH_CASH_FLOW_MEMO_FORM = StatutoryScheduleForm(
    key="cash_flow_memo",
    legal_reference="Muster 2/4/6 GemHVO SH (Finanzplan/-rechnung Nachrichtlich)",
    layout="memo_account_table",
    document_kinds=("budget_plan", "supplementary_budget", "annual_accounts"),
    heading_all_tokens=(
        ("nachrichtlich:", "abzuführender beitrag"),
        ("nachrichtlich:", "tilgung von krediten"),
        ("792..", "umschuldung"),
    ),
    skip_column_tokens=("vergleich", "ermächti", "spalte"),
    prior_year_tokens=("vorjahr",),
    unlabelled_actual_year_offset=-2,
    supplement_previous_tokens=("bisher",),
    supplement_change_tokens=("mehr", "weniger", "veränder"),
    supplement_new_tokens=("neu",),
    continuation_stop_tokens=("teilfinanzplan", "teilplan", "produktbereich"),
    default_unit_eur=1,
    unit_scale_tokens=_SH_UNIT_SCALE_TOKENS,
    rows=(
        ScheduleRowSpec(
            key="hospital_levy",
            code="7311",
            label_tokens=("ag-khg", "abzuführender"),
        ),
        ScheduleRowSpec(
            key="financial_assets_sold",
            code="684",
            label_tokens=("veräußerung von finanzanlagen",),
            is_total=True,
        ),
        ScheduleRowSpec(
            key="financial_assets_sold_listed_shares",
            code="6842",
            label_tokens=("börsennotierte aktien",),
        ),
        ScheduleRowSpec(
            key="financial_assets_sold_unlisted_shares",
            code="6843",
            label_tokens=("nicht börsennotierte aktien",),
        ),
        ScheduleRowSpec(
            key="financial_assets_sold_other_equity",
            code="6844",
            label_tokens=("sonstige anteilsrechte",),
        ),
        ScheduleRowSpec(
            key="financial_assets_sold_funds",
            code="6845",
            label_tokens=("investmentzertifikate",),
        ),
        ScheduleRowSpec(
            key="financial_assets_sold_capital_market",
            code="6846",
            label_tokens=("kapitalmarktpapiere",),
        ),
        ScheduleRowSpec(
            key="financial_assets_sold_money_market",
            code="6847",
            label_tokens=("geldmarktpapiere",),
        ),
        ScheduleRowSpec(
            key="financial_assets_sold_derivatives",
            code="6848",
            label_tokens=("finanzderivate",),
        ),
        ScheduleRowSpec(
            key="financial_assets_bought",
            code="784",
            label_tokens=("erwerb von finanzanlagen",),
            is_total=True,
        ),
        ScheduleRowSpec(
            key="financial_assets_bought_listed_shares",
            code="7842",
            label_tokens=("börsennotierte aktien",),
        ),
        ScheduleRowSpec(
            key="financial_assets_bought_unlisted_shares",
            code="7843",
            label_tokens=("nicht börsennotierte aktien",),
        ),
        ScheduleRowSpec(
            key="financial_assets_bought_other_equity",
            code="7844",
            label_tokens=("sonstige anteilsrechte",),
        ),
        ScheduleRowSpec(
            key="financial_assets_bought_funds",
            code="7845",
            label_tokens=("investmentzertifikate",),
        ),
        ScheduleRowSpec(
            key="financial_assets_bought_capital_market",
            code="7846",
            label_tokens=("kapitalmarktpapiere",),
        ),
        ScheduleRowSpec(
            key="financial_assets_bought_money_market",
            code="7847",
            label_tokens=("geldmarktpapiere",),
        ),
        ScheduleRowSpec(
            key="financial_assets_bought_derivatives",
            code="7848",
            label_tokens=("finanzderivate",),
        ),
        ScheduleRowSpec(
            key="redemption_rescheduled",
            code="792..4",
            label_tokens=("umschuldung",),
            column_meaning="outflow",
            semantic_role="memo_redemption_part",
        ),
        ScheduleRowSpec(
            key="redemption_extra",
            code="792..6",
            label_tokens=("außerordentliche tilgung",),
            column_meaning="outflow",
            semantic_role="memo_redemption_part",
        ),
        ScheduleRowSpec(
            key="redemption_regular",
            code="792..5",
            label_tokens=("ordentliche tilgung",),
            column_meaning="outflow",
            semantic_role="memo_redemption_part",
        ),
    ),
    sum_rules=(),
    footer_line_patterns=_SH_COMMON_FOOTER_PATTERNS,
)

SH_STATUTORY_SCHEDULE_FORMS: Mapping[str, StatutoryScheduleForm] = MappingProxyType(
    {
        form.key: form
        for form in (
            SH_LOANS_NR2_FORM,
            SH_TOTAL_DEBT_NR17_FORM,
            SH_LIABILITIES_MATURITY_FORM,
            SH_CREDIT_LIKE_NR9_FORM,
            SH_VE_MATURITIES_FORM,
            SH_RESERVES_PROVISIONS_NR4_FORM,
            SH_EQUITY_RESERVES_5YR_FORM,
            SH_DEBT_OVERVIEW_REPORT_FORM,
            SH_THIRD_PARTY_FUNDS_MEMO_FORM,
            SH_CASH_FLOW_MEMO_FORM,
        )
    }
)
