"""Unit tests for Schleswig-Holstein statutory form definitions in ``haushaltsrecht.state_forms``."""

from __future__ import annotations

from dataclasses import asdict

import pytest

from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.forms import (
    ACCOUNTS_FINANCIAL,
    ACCOUNTS_RESULT_BASE,
    OVERALL_FINANCIAL,
    OVERALL_RESULT_BASE,
    PARTIAL_RESULT_27,
    RULES,
)
from haushaltsrecht.state_forms import (
    ACCOUNTS_FINANCIAL_FORM,
    ACCOUNTS_RESULT_FORM,
    CATALOGUE_BY_CODE,
    CATALOGUE_ORDER,
    COLUMN_HEAD_KINDS,
    FINANCING_ACCOUNT_GROUPS,
    FINANCING_ACCOUNT_SIGNS,
    FINANCING_ROW_LABELS,
    FRAMEWORK_CODE_PATTERN,
    FRAMEWORK_HEADING_CODE_PATTERN,
    INTERNAL_MEMO_ACCOUNT_GROUPS,
    MAX_FORM_ROW,
    OUTFLOW_ACCOUNT_CLASS,
    OVERALL_FINANCIAL_FORM,
    OVERALL_RESULT_FORM,
    OVERALL_TO_PARTIAL_RESULT_ROWS_26,
    OVERALL_TO_PARTIAL_RESULT_ROWS_27,
    PARTIAL_FINANCIAL_FORM,
    PARTIAL_RESULT_27_FORM,
    PARTIAL_RESULT_FORM,
    PARTIAL_TO_OVERALL_RESULT_KIND_ROWS,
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
    format_framework_code,
    framework_code_in_area,
    is_product_group_code,
    is_tax_overview_percent_line,
    match_line_label,
    normalize_framework_code,
    parse_framework_code,
)

pytestmark = pytest.mark.unit


def test_every_state_form_entry_declares_name_and_source() -> None:
    expected_names = {
        "partial_result",
        "partial_result_27",
        "overall_result",
        "accounts_result",
        "partial_financial",
        "overall_financial",
        "accounts_financial",
        "tax_overview",
        "product_framework",
    }
    assert set(STATE_FORMS) == expected_names
    for name, entry in STATE_FORMS.items():
        assert entry.name == name
        assert entry.source.strip() != ""


def test_heading_code_pattern_matches_areas_1_through_9_for_proof_detection() -> None:
    """L3: heading_code_pattern must detect 7.x-9.x codes in headings so proof distrusts them."""
    assert FRAMEWORK_HEADING_CODE_PATTERN.findall("Produkt 8101 7.1.1 Sonderbereich") == ["7.1.1"]
    assert FRAMEWORK_HEADING_CODE_PATTERN.findall("Produkt 9101 9.2.3 Test") == ["9.2.3"]


def test_form_totals_align_with_budget_pdf_forms_rules() -> None:
    assert PARTIAL_RESULT_FORM.totals == tuple(rule.total for rule in RULES["result"])
    assert PARTIAL_RESULT_27_FORM.totals == tuple(rule.total for rule in PARTIAL_RESULT_27)
    assert PARTIAL_FINANCIAL_FORM.totals == tuple(rule.total for rule in RULES["financial"])
    assert OVERALL_FINANCIAL_FORM.totals == tuple(rule.total for rule in OVERALL_FINANCIAL)
    assert ACCOUNTS_FINANCIAL_FORM.totals == tuple(rule.total for rule in ACCOUNTS_FINANCIAL)
    assert OVERALL_RESULT_FORM.summary_rows == (10, 17, 22)
    assert OVERALL_RESULT_BASE[-1].total == OVERALL_RESULT_FORM.result
    assert ACCOUNTS_RESULT_BASE[-1].total == ACCOUNTS_RESULT_FORM.result


def test_form_outflow_rows_align_with_budget_pdf_forms_expense_rows() -> None:
    assert set(PARTIAL_RESULT_FORM.outflow_rows) == SCHLESWIG_HOLSTEIN.expense_rows("result")
    assert set(PARTIAL_RESULT_27_FORM.outflow_rows) == SCHLESWIG_HOLSTEIN.expense_rows(
        "result", rows={27}
    )
    assert set(OVERALL_RESULT_FORM.outflow_rows) == SCHLESWIG_HOLSTEIN.expense_rows(
        "result", overall=True
    )
    assert set(ACCOUNTS_RESULT_FORM.outflow_rows) == SCHLESWIG_HOLSTEIN.expense_rows(
        "result", overall=True
    )
    assert set(PARTIAL_FINANCIAL_FORM.outflow_rows) == (
        SCHLESWIG_HOLSTEIN.expense_rows("financial") - {OVERALL_FINANCIAL_FORM.cash_other_out}
    )
    assert set(OVERALL_FINANCIAL_FORM.outflow_rows) == SCHLESWIG_HOLSTEIN.expense_rows("financial")
    assert set(ACCOUNTS_FINANCIAL_FORM.outflow_rows) == SCHLESWIG_HOLSTEIN.expense_rows("financial")


def test_every_form_entry_row_fields_and_mappings_are_pinned_literally() -> None:
    """Pin every statutory row field across all seven numeric form entries and mappings."""
    expected_partial_fin_outflow = (
        10,
        11,
        12,
        13,
        14,
        15,
        16,
        27,
        28,
        29,
        30,
        31,
        32,
        33,
        34,
        40,
        41,
        42,
    )
    expected_overall_fin_outflow = (*expected_partial_fin_outflow, 46)
    expected_fin_summary = (
        ("operating_in", 9),
        ("operating_out", 16),
        ("operating", 17),
        ("investing_in", 26),
        ("investing_out", 34),
        ("investing", 35),
        ("balance", 36),
        ("borrowing", 37),
        ("repayment", 40),
    )
    expected_closing_standard = {23: "reserve_drawdown", 24: "result_after_reserve"}
    expected_closing_extended = {
        23: "global_expense_reduction",
        24: "reserve_drawdown",
        25: "result_after_reserve",
    }

    assert asdict(PARTIAL_RESULT_FORM) == {
        "name": "partial_result",
        "source": PARTIAL_RESULT_FORM.source,
        "statement": "result",
        "income": 10,
        "of_which_discretionary": 17,
        "global_expense_reduction": None,
        "expenses": 18,
        "financial_income": 20,
        "financial_expenses": 21,
        "result_before_internal": 23,
        "internal_income": 24,
        "internal_expenses": 25,
        "result": 26,
        "last_row": 26,
        "totals": (10, 18, 19, 22, 23, 26),
        "outflow_rows": (11, 12, 13, 14, 15, 16, 17, 18, 21, 25),
    }
    assert asdict(PARTIAL_RESULT_27_FORM) == {
        "name": "partial_result_27",
        "source": PARTIAL_RESULT_27_FORM.source,
        "statement": "result",
        "income": 10,
        "of_which_discretionary": 17,
        "global_expense_reduction": 18,
        "expenses": 19,
        "financial_income": 21,
        "financial_expenses": 22,
        "result_before_internal": 24,
        "internal_income": 25,
        "internal_expenses": 26,
        "result": 27,
        "last_row": 27,
        "totals": (10, 19, 20, 23, 24, 27),
        "outflow_rows": (11, 12, 13, 14, 15, 16, 17, 18, 19, 22, 26),
    }
    assert asdict(OVERALL_RESULT_FORM) == {
        "name": "overall_result",
        "source": OVERALL_RESULT_FORM.source,
        "statement": "result",
        "income": 10,
        "personnel_expenses": 11,
        "expenses": 17,
        "financial_income": 19,
        "financial_expenses": 20,
        "result": 22,
        "closing_start_row": 23,
        "extended_closing_last_row": 25,
        "summable_rows": tuple(range(1, 23)),
        "outflow_rows": (11, 12, 13, 14, 15, 16, 17, 20),
        "negated_rows": frozenset(),
        "closing_roles_standard": expected_closing_standard,
        "closing_roles_extended": expected_closing_extended,
    }
    assert asdict(ACCOUNTS_RESULT_FORM) == {
        "name": "accounts_result",
        "source": ACCOUNTS_RESULT_FORM.source,
        "statement": "result",
        "income": 10,
        "personnel_expenses": 11,
        "expenses": 17,
        "financial_income": 19,
        "financial_expenses": 20,
        "result": 22,
        "closing_start_row": 23,
        "extended_closing_last_row": 25,
        "summable_rows": tuple(range(1, 23)),
        "outflow_rows": (11, 12, 13, 14, 15, 16, 17, 20),
        "negated_rows": frozenset({20}),
        "closing_roles_standard": expected_closing_standard,
        "closing_roles_extended": expected_closing_extended,
    }
    assert asdict(PARTIAL_FINANCIAL_FORM) == {
        "name": "partial_financial",
        "source": PARTIAL_FINANCIAL_FORM.source,
        "statement": "financial",
        "operating_in": 9,
        "operating_out": 16,
        "operating": 17,
        "investing_in": 26,
        "investing_out": 34,
        "investing": 35,
        "balance": 36,
        "borrowing": 37,
        "loan_return": 38,
        "cash_credit_in": 39,
        "repayment": 40,
        "loan_grant": 41,
        "cash_credit_out": 42,
        "financing_balance": 43,
        "cash_change": None,
        "cash_opening": None,
        "cash_other_out": None,
        "cash_other_in": None,
        "cash_closing": None,
        "last_row": 43,
        "totals": (9, 16, 17, 26, 34, 35, 36, 43),
        "outflow_rows": expected_partial_fin_outflow,
        "summable_rows": tuple(range(1, 44)),
        "whole_only_balance_subrows": (),
        "total_subrows": frozenset(),
        "negated_rows": frozenset(),
    }
    assert asdict(OVERALL_FINANCIAL_FORM) == {
        "name": "overall_financial",
        "source": OVERALL_FINANCIAL_FORM.source,
        "statement": "financial",
        "operating_in": 9,
        "operating_out": 16,
        "operating": 17,
        "investing_in": 26,
        "investing_out": 34,
        "investing": 35,
        "balance": 36,
        "borrowing": 37,
        "loan_return": 38,
        "cash_credit_in": 39,
        "repayment": 40,
        "loan_grant": 41,
        "cash_credit_out": 42,
        "financing_balance": 43,
        "cash_change": 44,
        "cash_opening": 45,
        "cash_other_out": 46,
        "cash_other_in": 47,
        "cash_closing": 48,
        "last_row": 48,
        "totals": (9, 16, 17, 26, 34, 35, 36, 43, 44, 48),
        "outflow_rows": expected_overall_fin_outflow,
        "summable_rows": tuple(range(1, 44)),
        "whole_only_balance_subrows": ("35c", "35e"),
        "total_subrows": frozenset({"35c"}),
        "negated_rows": frozenset(),
    }
    assert asdict(ACCOUNTS_FINANCIAL_FORM) == {
        "name": "accounts_financial",
        "source": ACCOUNTS_FINANCIAL_FORM.source,
        "statement": "financial",
        "operating_in": 9,
        "operating_out": 16,
        "operating": 17,
        "investing_in": 26,
        "investing_out": 34,
        "investing": 35,
        "balance": 36,
        "borrowing": 37,
        "loan_return": 38,
        "cash_credit_in": 39,
        "repayment": 40,
        "loan_grant": 41,
        "cash_credit_out": 42,
        "financing_balance": 43,
        "cash_change": 44,
        "cash_opening": 45,
        "cash_other_out": 46,
        "cash_other_in": 47,
        "cash_closing": 48,
        "last_row": 48,
        "totals": (9, 16, 17, 26, 34, 35, 36, 43, 44, 48),
        "outflow_rows": expected_overall_fin_outflow,
        "summable_rows": tuple(range(1, 44)),
        "whole_only_balance_subrows": ("35c", "35e"),
        "total_subrows": frozenset({"35c"}),
        "negated_rows": frozenset({40, 41, 42}),
    }
    assert PARTIAL_FINANCIAL_FORM.summary_fields == expected_fin_summary
    assert OVERALL_FINANCIAL_FORM.summary_fields == expected_fin_summary
    assert ACCOUNTS_FINANCIAL_FORM.summary_fields == expected_fin_summary
    assert dict(OVERALL_TO_PARTIAL_RESULT_ROWS_26) == {
        **{r: r for r in range(1, 17)},
        17: 18,
        18: 19,
        19: 20,
        20: 21,
        21: 22,
        22: 23,
    }
    assert dict(OVERALL_TO_PARTIAL_RESULT_ROWS_27) == {
        **{r: r for r in range(1, 17)},
        17: 19,
        18: 20,
        19: 21,
        20: 22,
        21: 23,
        22: 24,
    }
    assert dict(PARTIAL_TO_OVERALL_RESULT_KIND_ROWS) == {
        **{r: r for r in range(1, 10)},
        **{r: r for r in range(11, 17)},
        20: 19,
        21: 20,
    }
    assert dict(FINANCING_ACCOUNT_GROUPS) == {
        "692": 37,
        "695": 38,
        "693": 39,
        "792": 40,
        "795": 41,
        "793": 42,
    }
    assert dict(FINANCING_ACCOUNT_SIGNS) == {
        "692": (37, 1),
        "695": (38, 1),
        "693": (39, 1),
        "792": (40, -1),
        "795": (41, -1),
        "793": (42, -1),
    }
    assert [(spec.code, spec.budget_row, spec.account) for spec in TAX_OVERVIEW_CATALOGUE] == [
        ("grundsteuer_a", 1, "4011000"),
        ("grundsteuer_b", 1, "4012000"),
        ("grundsteuer_c", 1, "4012500"),
        ("gewerbesteuer", 1, "4013000"),
        ("einkommensteuer_anteil", 1, "4021000"),
        ("umsatzsteuer_anteil", 1, "4022000"),
        ("vergnuegungssteuer", 1, "4031000"),
        ("hundesteuer", 1, "4032000"),
        ("zweitwohnungssteuer", 1, "4034000"),
        ("andere_steuern", 1, None),
        ("schluesselzuweisungen", 2, "4111000"),
        ("schluesselzuweisungen_15_fag", 2, "4112000"),
        ("familienleistungsausgleich", 1, "4051000"),
        ("sonstige_finanzzuweisungen", 2, None),
        ("summe_allgemeine_deckungsmittel", None, None),
        ("gewerbesteuerumlage", 15, "5341000"),
        ("kreisumlage", 15, "5372000"),
        ("zusaetzliche_kreisumlage", 15, None),
        ("amtsumlage", 15, None),
        ("zusatzamtsumlage", 15, None),
        ("verbandsumlage", 15, None),
        ("finanzausgleichsumlage", 15, None),
        ("summe_umlagen", None, None),
        ("differenz", None, None),
    ]


def test_summary_and_negated_row_helpers() -> None:
    assert PARTIAL_RESULT_FORM.summary_rows == (10, 18, 26)
    assert PARTIAL_RESULT_27_FORM.summary_rows == (10, 19, 27)
    assert OVERALL_RESULT_FORM.summary_rows == (10, 17, 22)
    assert ACCOUNTS_RESULT_FORM.summary_rows == (10, 17, 22)
    assert SCHLESWIG_HOLSTEIN.all_result_summary_rows() == (10, 17, 18, 22, 26)
    assert SCHLESWIG_HOLSTEIN.partial_result_form(extended=False) is PARTIAL_RESULT_FORM
    assert SCHLESWIG_HOLSTEIN.partial_result_form(extended=True) is PARTIAL_RESULT_27_FORM
    assert not SCHLESWIG_HOLSTEIN.is_extended_partial_result({10, 18, 26})
    assert SCHLESWIG_HOLSTEIN.is_extended_partial_result({10, 19, 27})
    assert SCHLESWIG_HOLSTEIN.accounts_negated_rows("result") == frozenset({20})
    assert SCHLESWIG_HOLSTEIN.accounts_negated_rows("financial") == frozenset({40, 41, 42})
    assert SCHLESWIG_HOLSTEIN.accounts_negated_rows("other") == frozenset()
    assert SCHLESWIG_HOLSTEIN.is_total_subrow("financial", "35c")
    assert not SCHLESWIG_HOLSTEIN.is_total_subrow("financial", "35e")
    assert not SCHLESWIG_HOLSTEIN.is_total_subrow("result", "35c")
    assert OVERALL_FINANCIAL_FORM.total_subrows == frozenset({"35c"})
    assert ACCOUNTS_FINANCIAL_FORM.total_subrows == frozenset({"35c"})
    assert PARTIAL_FINANCIAL_FORM.total_subrows == frozenset()
    assert OVERALL_FINANCIAL_FORM.whole_only_balance_subrows == ("35c", "35e")
    assert ACCOUNTS_FINANCIAL_FORM.whole_only_balance_subrows == ("35c", "35e")
    assert PARTIAL_FINANCIAL_FORM.whole_only_balance_subrows == ()
    assert MAX_FORM_ROW == 48
    assert OUTFLOW_ACCOUNT_CLASS == {"result": "5", "financial": "7"}
    assert INTERNAL_MEMO_ACCOUNT_GROUPS == {"48": "internal_in", "58": "internal_out"}


def test_row_mappings_between_forms() -> None:
    assert SCHLESWIG_HOLSTEIN.overall_to_partial_result_row(1) == 1
    assert SCHLESWIG_HOLSTEIN.overall_to_partial_result_row(16) == 16
    assert SCHLESWIG_HOLSTEIN.overall_to_partial_result_row(17) == 18
    assert SCHLESWIG_HOLSTEIN.overall_to_partial_result_row(22) == 23
    assert SCHLESWIG_HOLSTEIN.overall_to_partial_result_row(23) is None

    assert SCHLESWIG_HOLSTEIN.overall_to_partial_result_row(17, extended=True) == 19
    assert SCHLESWIG_HOLSTEIN.overall_to_partial_result_row(22, extended=True) == 24

    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_kind_row(1) == 1
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_kind_row(10) is None
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_kind_row(16) == 16
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_kind_row(17) is None
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_kind_row(20) == 19
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_kind_row(21) == 20
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_kind_row(24) is None

    assert (
        SCHLESWIG_HOLSTEIN.map_partial_result_row(18, source_extended=True, target_extended=False)
        is None
    )
    assert (
        SCHLESWIG_HOLSTEIN.map_partial_result_row(19, source_extended=True, target_extended=False)
        == 18
    )
    assert (
        SCHLESWIG_HOLSTEIN.map_partial_result_row(18, source_extended=False, target_extended=True)
        == 19
    )
    assert (
        SCHLESWIG_HOLSTEIN.map_partial_result_row(17, source_extended=False, target_extended=True)
        == 17
    )

    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_row_key(16, has_of_which=True) == "16"
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_row_key(17, has_of_which=True) is None
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_row_key(18, has_of_which=True) == "17"
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_row_key(23, has_of_which=True) == "22"
    assert (
        SCHLESWIG_HOLSTEIN.partial_to_overall_result_row_key(24, has_of_which=True) == "internal_in"
    )
    assert (
        SCHLESWIG_HOLSTEIN.partial_to_overall_result_row_key(25, has_of_which=True)
        == "internal_out"
    )
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_row_key(26, has_of_which=True) is None
    assert SCHLESWIG_HOLSTEIN.partial_to_overall_result_row_key(22, has_of_which=False) == "22"


def test_financing_accounts_and_cash_arithmetic() -> None:
    assert set(FINANCING_ACCOUNT_GROUPS) == {"692", "695", "693", "792", "795", "793"}
    assert set(FINANCING_ROW_LABELS) == {37, 38, 39, 40, 41, 42}
    assert FINANCING_ACCOUNT_SIGNS["692"] == (37, 1)
    assert FINANCING_ACCOUNT_SIGNS["792"] == (40, -1)
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("6927000") == 37
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("7922000") == 40
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("69200") is None
    assert SCHLESWIG_HOLSTEIN.financing_group_and_sign("6927000") == (37, 1)
    assert SCHLESWIG_HOLSTEIN.financing_group_and_sign("7937000") == (42, -1)
    assert SCHLESWIG_HOLSTEIN.financing_group_and_sign("69200") is None

    assert (
        SCHLESWIG_HOLSTEIN.compute_financing_balance({37: 100, 38: 10, 39: 5, 40: 40, 41: 3, 42: 2})
        == 70
    )
    assert SCHLESWIG_HOLSTEIN.compute_overall_cash_closing({44: 100, 45: 50, 46: 20, 47: 5}) == 135
    assert SCHLESWIG_HOLSTEIN.is_overall_financial_cash_row(44)
    assert not SCHLESWIG_HOLSTEIN.is_overall_financial_cash_row(43)


def test_overall_result_closing_classification() -> None:
    assert not SCHLESWIG_HOLSTEIN.is_overall_result_closing_row(22)
    assert SCHLESWIG_HOLSTEIN.is_overall_result_closing_row(23)
    assert SCHLESWIG_HOLSTEIN.has_extended_overall_result_closing({22, 23, 24, 25})
    assert not SCHLESWIG_HOLSTEIN.has_extended_overall_result_closing({22, 23, 24})

    assert SCHLESWIG_HOLSTEIN.classify_result_closing_label(
        "Glob. Minderaufw. nach § 26 Abs. 1 Satz 3 GemHVO"
    ) == ("global_expense_reduction")
    assert SCHLESWIG_HOLSTEIN.classify_result_closing_label(
        "Inanspruchnahme der Ausgleichsrücklage"
    ) == ("reserve_drawdown")
    assert (
        SCHLESWIG_HOLSTEIN.classify_result_closing_label(
            "Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage"
        )
        == "result_after_reserve"
    )
    assert (
        SCHLESWIG_HOLSTEIN.classify_result_closing_label("Ergebnis", ("59",))
        == "global_expense_reduction"
    )
    assert (
        SCHLESWIG_HOLSTEIN.classify_result_closing_label("Ergebnis", ("49",)) == "reserve_drawdown"
    )

    assert (
        SCHLESWIG_HOLSTEIN.overall_result_closing_role(
            23, "Generic", (), has_extended_closing=False
        )
        == "reserve_drawdown"
    )
    assert (
        SCHLESWIG_HOLSTEIN.overall_result_closing_role(23, "Generic", (), has_extended_closing=True)
        == "global_expense_reduction"
    )
    assert (
        SCHLESWIG_HOLSTEIN.overall_result_closing_role(25, "Generic", (), has_extended_closing=True)
        == "result_after_reserve"
    )
    assert SCHLESWIG_HOLSTEIN.overall_result_closing_role(22, "Inanspruchnahme", ()) is None

    assert (
        SCHLESWIG_HOLSTEIN.proof_result_closing_key(24, "Jahresergebnis unter Inanspruchnahme")
        == "after_reserve"
    )
    assert (
        SCHLESWIG_HOLSTEIN.proof_result_closing_key(23, "Inanspruchnahme der Ausgleichsrücklage")
        == "reserve_use"
    )
    assert (
        SCHLESWIG_HOLSTEIN.proof_result_closing_key(23, "Globale Minderaufwendungen")
        == "global_cut"
    )
    assert SCHLESWIG_HOLSTEIN.proof_result_closing_key(23, "Ergebnis vor Berücksichtigung") == "23"
    assert SCHLESWIG_HOLSTEIN.proof_result_closing_key(18, "Globale Minderaufwendungen") == "18"

    # Pin the unified Muster 1 closing-label rule across both release and proof,
    # including edge wordings where earlier separate rules diverged.
    unified_closing_cases: list[tuple[int, str, str | None, str]] = [
        (
            24,
            "Jahresergebnis unter Berücksichtigung globaler Minderaufwendungen",
            "result_after_reserve",
            "after_reserve",
        ),
        (
            24,
            "Jahresergebnis nach Inanspruchnahme der Ausgleichsrücklage",
            "result_after_reserve",
            "after_reserve",
        ),
        (
            24,
            "Entnahme aus der Ausgleichsrücklage",
            "reserve_drawdown",
            "reserve_use",
        ),
        (
            23,
            "Inanspruchnahme der Ausgleichsruecklage",
            "reserve_drawdown",
            "reserve_use",
        ),
        (
            23,
            "Glob. Minderaufw. nach § 26 Abs. 1 Satz 3 GemHVO",
            "global_expense_reduction",
            "global_cut",
        ),
        (
            24,
            "Erträge aus internen Leistungsbeziehungen",
            None,
            "24",
        ),
        (
            25,
            "Aufwendungen aus internen Leistungsbeziehungen",
            None,
            "25",
        ),
        (
            26,
            "Ergebnis",
            None,
            "26",
        ),
    ]
    for row_no, label, expected_role, expected_proof_key in unified_closing_cases:
        assert SCHLESWIG_HOLSTEIN.classify_result_closing_label(label) == expected_role
        assert SCHLESWIG_HOLSTEIN.proof_result_closing_key(row_no, label) == expected_proof_key
        if expected_role is not None:
            assert SCHLESWIG_HOLSTEIN.overall_result_closing_role(row_no, label) == expected_role


def test_product_framework_helpers() -> None:
    assert FRAMEWORK_CODE_PATTERN.fullmatch("1.1.1.20")
    assert not FRAMEWORK_CODE_PATTERN.fullmatch("0.1.1")
    assert FRAMEWORK_HEADING_CODE_PATTERN.findall("Produkt 1.1.1.20 Verwaltung") == ["1.1.1.20"]
    assert FRAMEWORK_HEADING_CODE_PATTERN.findall("Teilhaushalt 2.3.1.") == ["2.3.1"]
    assert FRAMEWORK_HEADING_CODE_PATTERN.findall("01.2.3") == []
    assert FRAMEWORK_HEADING_CODE_PATTERN.findall("12.3.4") == []
    assert FRAMEWORK_HEADING_CODE_PATTERN.findall("9,1.2.3") == []
    assert FRAMEWORK_HEADING_CODE_PATTERN.findall("1.2.3,45 EUR") == []
    assert format_framework_code("111") == "1.1.1"
    assert format_framework_code("61100") == "6.1.1.00"
    from haushaltsrecht import InvalidFrameworkCodeError

    for bad_key in ("11", "abc", "11240201", "010101", "711"):
        with pytest.raises(InvalidFrameworkCodeError, match=bad_key):
            format_framework_code(bad_key, unit="produkt-test")
    assert normalize_framework_code("1.1.1.20") == "11120"
    assert normalize_framework_code("  ") is None
    assert normalize_framework_code(None) is None
    assert parse_framework_code("1.1.1.20") == ("1", "1.1.1")
    assert parse_framework_code("1.1.1") == ("1", "1.1.1")
    assert parse_framework_code("1.2") == ("1", None)
    assert parse_framework_code("3") == ("3", None)
    assert parse_framework_code("  ") is None
    assert parse_framework_code(None) is None
    for bad_code in ("1.a.!", "1.1.2.40201", "0.1.0.101", "1.26.0", "9.9.9"):
        with pytest.raises(InvalidFrameworkCodeError):
            parse_framework_code(bad_code, unit="unit-test")
    assert is_product_group_code("1.1.1")
    assert not is_product_group_code("1.1.1.00")
    assert framework_code_in_area("2.3.1.00", "21-24")
    assert framework_code_in_area("1.1.1", "11")
    assert not framework_code_in_area("3.1.1", "21-24")
    assert PRODUCT_FRAMEWORK.group_part_count == 3


def test_outflow_rows_and_proof_constants_are_pinned() -> None:
    expected_partial_financial_outflow = (
        10,
        11,
        12,
        13,
        14,
        15,
        16,
        27,
        28,
        29,
        30,
        31,
        32,
        33,
        34,
        40,
        41,
        42,
    )
    expected_overall_financial_outflow = (*expected_partial_financial_outflow, 46)
    assert PARTIAL_RESULT_FORM.outflow_rows == (11, 12, 13, 14, 15, 16, 17, 18, 21, 25)
    assert PARTIAL_RESULT_27_FORM.outflow_rows == (11, 12, 13, 14, 15, 16, 17, 18, 19, 22, 26)
    assert OVERALL_RESULT_FORM.outflow_rows == (11, 12, 13, 14, 15, 16, 17, 20)
    assert ACCOUNTS_RESULT_FORM.outflow_rows == (11, 12, 13, 14, 15, 16, 17, 20)
    assert PARTIAL_FINANCIAL_FORM.outflow_rows == expected_partial_financial_outflow
    assert OVERALL_FINANCIAL_FORM.outflow_rows == expected_overall_financial_outflow
    assert ACCOUNTS_FINANCIAL_FORM.outflow_rows == expected_overall_financial_outflow

    assert dict(PROOF_SUMMABLE_ROWS) == {
        "result": frozenset({*(str(r) for r in range(1, 23)), "internal_in", "internal_out"}),
        "financial": frozenset(str(r) for r in range(1, 44)),
    }
    assert PROOF_WHOLE_ONLY_TERMS == {("financial", "36"): ("35c", "35e")}
    assert PROOF_STATUTE_TERMS == {
        "income": ("result", ("10", "19")),
        "expenses": ("result", ("17", "20")),
        "result": ("result", ("22",)),
        "reserve_use": ("result", ("reserve_use",)),
        "after_reserve": ("result", ("after_reserve",)),
        "operating_in": ("financial", ("9",)),
        "operating_out": ("financial", ("16",)),
        "investing_financing_in": ("financial", ("26", "37", "38", "39")),
        "investing_financing_out": ("financial", ("34", "40", "41", "42")),
        "loans": ("financial", ("37",)),
        "commitments": ("financial", ("34",)),
    }
    assert PROOF_OVERVIEW_COLUMNS == {
        "result": (
            ("income", ("10", "19", "internal_in")),
            ("expenses", ("17", "20", "internal_out")),
            ("personnel", ("11",)),
            ("result", ()),
        ),
        "financial": (
            ("operating in", ("9",)),
            ("operating out", ("16",)),
            ("operating balance", ("17",)),
            ("investing in", ("26",)),
            ("investing out", ("34",)),
            ("investing balance", ("35",)),
        ),
    }
    assert dict(PROOF_OVERALL_OUTFLOW_ROWS) == {
        "result": frozenset({"11", "12", "13", "14", "15", "16", "17", "20", "internal_out"}),
        "financial": frozenset(str(r) for r in expected_overall_financial_outflow),
    }
    assert PROOF_OVERALL_OUTFLOW_TOTAL_ROW == {"result": "17", "financial": "16"}
    assert dict(PROOF_PARTIAL_TOTAL_ROWS) == {
        "result": frozenset({"10", "18", "19", "22", "23", "26"}),
        "financial": frozenset({"9", "16", "17", "26", "34", "35", "36", "43", "44", "48"}),
    }
    assert dict(PROOF_PARTIAL_OUTFLOW_ROWS) == {
        "result": frozenset({"11", "12", "13", "14", "15", "16", "17", "18", "21", "25"}),
        "financial": frozenset(str(r) for r in expected_partial_financial_outflow),
    }


def test_tax_overview_catalogue_and_proof_constants() -> None:
    assert len(TAX_OVERVIEW_CATALOGUE) == 24
    assert TAX_OVERVIEW_FORM.revenue_total_code in CATALOGUE_BY_CODE
    assert TAX_OVERVIEW_FORM.levy_total_code in CATALOGUE_BY_CODE
    assert TAX_OVERVIEW_FORM.balance_code in CATALOGUE_BY_CODE
    assert CATALOGUE_ORDER["grundsteuer_a"] == 1
    assert COLUMN_HEAD_KINDS["ergebnis"] == "result"
    assert COLUMN_HEAD_KINDS["plan"] == "plan"
    assert (
        match_line_label("Schlüsselzuweisungen nach §§ 6 - 14 FAG")
        is (CATALOGUE_BY_CODE["schluesselzuweisungen"])
    )
    assert is_tax_overview_percent_line("Veränderungen Vorjahr in %")
    assert not is_tax_overview_percent_line("Gewerbesteuer")


def test_row_specs_cover_every_form_and_align_plans_with_accounts() -> None:
    import re

    from haushaltsrecht.state_forms import (
        FINANCIAL_ROW_SPECS,
        OVERALL_RESULT_ROW_SPECS,
        PARTIAL_RESULT_27_ROW_SPECS,
        PARTIAL_RESULT_ROW_SPECS,
        VALID_ROW_BLOCKS,
    )

    slug_re = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

    # Every form's rows are complete, have valid blocks, non-empty plain names, and valid slugs.
    assert set(PARTIAL_RESULT_ROW_SPECS) == set(range(1, 27))
    assert set(PARTIAL_RESULT_27_ROW_SPECS) == set(range(1, 28))
    assert set(OVERALL_RESULT_ROW_SPECS) == set(range(1, 23))
    assert set(FINANCIAL_ROW_SPECS) == set(range(1, 49))

    for table in (
        PARTIAL_RESULT_ROW_SPECS,
        PARTIAL_RESULT_27_ROW_SPECS,
        OVERALL_RESULT_ROW_SPECS,
        FINANCIAL_ROW_SPECS,
    ):
        for r, spec in table.items():
            assert spec.block in VALID_ROW_BLOCKS, f"row {r} invalid block {spec.block}"
            assert spec.plain_de.strip()
            assert spec.plain_en.strip()
            assert slug_re.fullmatch(spec.slug_de), f"row {r} bad slug_de {spec.slug_de}"
            assert slug_re.fullmatch(spec.slug_en), f"row {r} bad slug_en {spec.slug_en}"

    # Totals agree with the statutory form entries.
    assert {r for r, s in PARTIAL_RESULT_ROW_SPECS.items() if s.is_total} == set(
        PARTIAL_RESULT_FORM.totals
    )
    assert {r for r, s in PARTIAL_RESULT_27_ROW_SPECS.items() if s.is_total} == set(
        PARTIAL_RESULT_27_FORM.totals
    )
    assert {r for r, s in OVERALL_RESULT_ROW_SPECS.items() if s.is_total} == {
        10,
        17,
        18,
        21,
        22,
    }
    assert {r for r, s in FINANCIAL_ROW_SPECS.items() if s.is_total} == set(
        OVERALL_FINANCIAL_FORM.totals
    )

    # Plan (26-row and 27-row partial) and overall / annual accounts name the same economic kind alike.
    for row_no in (*range(1, 10), *range(11, 17)):
        assert SCHLESWIG_HOLSTEIN.row_spec("result", row_no) == SCHLESWIG_HOLSTEIN.row_spec(
            "result", row_no, overall=True
        )
        assert SCHLESWIG_HOLSTEIN.row_spec("result", row_no) == SCHLESWIG_HOLSTEIN.row_spec(
            "result", row_no, extended=True
        )
    # Financial income (partial 20, partial-27 21, overall/accounts 19)
    assert (
        SCHLESWIG_HOLSTEIN.row_spec("result", 20)
        == SCHLESWIG_HOLSTEIN.row_spec("result", 21, extended=True)
        == SCHLESWIG_HOLSTEIN.row_spec("result", 19, overall=True)
    )
    # Financial expenses (partial 21, partial-27 22, overall/accounts 20)
    assert (
        SCHLESWIG_HOLSTEIN.row_spec("result", 21)
        == SCHLESWIG_HOLSTEIN.row_spec("result", 22, extended=True)
        == SCHLESWIG_HOLSTEIN.row_spec("result", 20, overall=True)
    )
    # Overall/accounts closing rows 23..25
    assert (
        SCHLESWIG_HOLSTEIN.row_spec(
            "result", 23, overall=True, label="Inanspruchnahme der Ausgleichsrücklage"
        )
        is not None
    )
    closing_24 = SCHLESWIG_HOLSTEIN.require_row_spec(
        "result", 24, overall=True, label="Jahresergebnis unter Inanspruchnahme"
    )
    assert closing_24.block == "closing"
    assert closing_24.is_total is True

    # Unknown row without a statutory block returns None / raises ValueError.
    assert SCHLESWIG_HOLSTEIN.row_spec("result", 99) is None
    assert SCHLESWIG_HOLSTEIN.row_spec("financial", 99) is None
    with pytest.raises(ValueError, match="No statutory block"):
        SCHLESWIG_HOLSTEIN.require_row_spec("result", 99)
    with pytest.raises(ValueError, match="No statutory block"):
        SCHLESWIG_HOLSTEIN.require_row_spec("financial", 99)


def test_row_spec_classifies_financial_closing_cash_credit_labels() -> None:
    """Review 1 L1: overall financial cash rows 46/47 follow printed Kassenkredite labels."""

    open_cc = SCHLESWIG_HOLSTEIN.require_row_spec(
        "financial",
        46,
        overall=True,
        label="Anfangsbestand Kassenkredite aus Kontokorrent",
    )
    assert open_cc.block == "cash"
    assert open_cc.is_total is False
    assert open_cc.plain_de == "Anfangsbestand Kassenkredite"
    assert open_cc.plain_en == "Opening cash-credit balance"
    assert open_cc.slug_de == "anfangsbestand-kassenkredite"
    assert open_cc.slug_en == "opening-cash-credits"

    close_cc = SCHLESWIG_HOLSTEIN.require_row_spec(
        "financial",
        47,
        overall=True,
        label="Endbestand Kassenkredite aus Kontokorrent",
    )
    assert close_cc.block == "cash"
    assert close_cc.is_total is False
    assert close_cc.plain_de == "Endbestand Kassenkredite"
    assert close_cc.plain_en == "Closing cash-credit balance"
    assert close_cc.slug_de == "endbestand-kassenkredite"
    assert close_cc.slug_en == "closing-cash-credits"

    # Standard Muster 2 wording (and unlabeled lookups) keep non-budgetary outflow/inflow specs.
    std_46 = SCHLESWIG_HOLSTEIN.require_row_spec(
        "financial", 46, overall=True, label="Sonstige haushaltsunwirksame Auszahlungen"
    )
    assert std_46.plain_de == "Sonstige haushaltsunwirksame Auszahlungen"
    std_47 = SCHLESWIG_HOLSTEIN.require_row_spec(
        "financial", 47, overall=True, label="Sonstige haushaltsunwirksame Einzahlungen"
    )
    assert std_47.plain_de == "Sonstige haushaltsunwirksame Einzahlungen"


def test_row_specs_pin_literal_blocks_plain_names_and_slugs() -> None:
    """Review 1 M1: pin every literal block, total, plain name and live URL slug in state_forms."""
    from haushaltsrecht.state_forms import (
        CLOSING_ROLE_ROW_SPECS,
        FINANCIAL_CASH_CREDIT_CLOSING_SPECS,
        FINANCIAL_ROW_SPECS,
        OVERALL_RESULT_ROW_SPECS,
        PARTIAL_RESULT_27_ROW_SPECS,
        PARTIAL_RESULT_ROW_SPECS,
    )

    def _as_tuples(mapping: dict[object, object] | object) -> dict[object, tuple[object, ...]]:
        return {
            k: (s.block, s.is_total, s.plain_de, s.plain_en, s.slug_de, s.slug_en)
            for k, s in mapping.items()  # type: ignore[union-attr]
        }

    expected_common_result_1_16 = {
        1: ("ordinary_income", False, "Steuern", "Taxes", "steuern", "taxes"),
        2: (
            "ordinary_income",
            False,
            "Zuweisungen und Zuschüsse",
            "Grants and allocations",
            "zuwendungen",
            "transfers",
        ),
        3: (
            "ordinary_income",
            False,
            "Sonstige Übertragungen",
            "Other transfers",
            "sonstige-uebertragungen",
            "other-transfers",
        ),
        4: (
            "ordinary_income",
            False,
            "Gebühren und Beiträge",
            "Fees and contributions",
            "gebuehren-und-beitraege",
            "fees-and-contributions",
        ),
        5: (
            "ordinary_income",
            False,
            "Mieten und Verkäufe",
            "Rents and sales",
            "mieten-und-verkaeufe",
            "rents-and-sales",
        ),
        6: (
            "ordinary_income",
            False,
            "Erstattungen",
            "Reimbursements",
            "erstattungen",
            "reimbursements",
        ),
        7: ("ordinary_income", False, "Sonstiges", "Other income", "sonstiges", "other-income"),
        8: (
            "ordinary_income",
            False,
            "Selbst erstellte Anlagen",
            "Self-constructed assets",
            "selbst-erstellte-anlagen",
            "self-constructed-assets",
        ),
        9: (
            "ordinary_income",
            False,
            "Bestandsveränderungen",
            "Inventory changes",
            "bestandsveraenderungen",
            "inventory-changes",
        ),
        10: (
            "ordinary_income",
            True,
            "Laufende Einnahmen",
            "Operating income",
            "laufende-einnahmen",
            "operating-income",
        ),
        11: ("ordinary_expenses", False, "Personal", "Staff", "personal", "staff"),
        12: ("ordinary_expenses", False, "Versorgung", "Pensions", "versorgung", "pensions"),
        13: (
            "ordinary_expenses",
            False,
            "Sach- und Dienstleistungen",
            "Goods and services",
            "sach-und-dienstleistungen",
            "goods-and-services",
        ),
        14: (
            "ordinary_expenses",
            False,
            "Abschreibungen",
            "Depreciation",
            "abschreibungen",
            "depreciation",
        ),
        15: (
            "ordinary_expenses",
            False,
            "Zuschüsse und Umlagen",
            "Grants and levies",
            "zuschuesse-und-umlagen",
            "grants-and-levies",
        ),
        16: (
            "ordinary_expenses",
            False,
            "Sonstiges",
            "Other expenses",
            "sonstiges",
            "other-expenses",
        ),
    }

    assert _as_tuples(PARTIAL_RESULT_ROW_SPECS) == {
        **expected_common_result_1_16,
        17: (
            "ordinary_expenses",
            False,
            "Davon Verfügungsmittel",
            "Of which discretionary funds",
            "verfuegungsmittel",
            "discretionary-funds",
        ),
        18: (
            "ordinary_expenses",
            True,
            "Laufende Ausgaben",
            "Operating expenses",
            "laufende-ausgaben",
            "operating-expenses",
        ),
        19: (
            "ordinary_result",
            True,
            "Ordentliches Ergebnis",
            "Operating balance",
            "ordentliches-ergebnis",
            "operating-balance",
        ),
        20: (
            "financial",
            False,
            "Zinserträge",
            "Interest received",
            "zinsertraege",
            "interest-received",
        ),
        21: ("financial", False, "Zinsen", "Interest paid", "zinsen", "interest-paid"),
        22: (
            "financial",
            True,
            "Finanzergebnis",
            "Financial result",
            "finanzergebnis",
            "financial-result",
        ),
        23: (
            "result_before_internal",
            True,
            "Ergebnis vor internen Verrechnungen",
            "Result before internal charges",
            "ergebnis-vor-internen-verrechnungen",
            "result-before-internal-charges",
        ),
        24: (
            "internal",
            False,
            "Verrechnungen innerhalb der Verwaltung (erhalten)",
            "Internal charges between units (received)",
            "interne-verrechnungen-erhalten",
            "internal-charges-received",
        ),
        25: (
            "internal",
            False,
            "Verrechnungen innerhalb der Verwaltung (gezahlt)",
            "Internal charges between units (charged)",
            "interne-verrechnungen-gezahlt",
            "internal-charges-charged",
        ),
        26: ("result", True, "Ergebnis", "Result", "ergebnis", "result"),
    }

    assert _as_tuples(PARTIAL_RESULT_27_ROW_SPECS) == {
        **expected_common_result_1_16,
        17: (
            "ordinary_expenses",
            False,
            "Davon Verfügungsmittel",
            "Of which discretionary funds",
            "verfuegungsmittel",
            "discretionary-funds",
        ),
        18: (
            "ordinary_expenses",
            False,
            "Globale Minderaufwendungen",
            "Global expense reduction",
            "globale-minderaufwendungen",
            "global-expense-reduction",
        ),
        19: (
            "ordinary_expenses",
            True,
            "Laufende Ausgaben",
            "Operating expenses",
            "laufende-ausgaben",
            "operating-expenses",
        ),
        20: (
            "ordinary_result",
            True,
            "Ordentliches Ergebnis",
            "Operating balance",
            "ordentliches-ergebnis",
            "operating-balance",
        ),
        21: (
            "financial",
            False,
            "Zinserträge",
            "Interest received",
            "zinsertraege",
            "interest-received",
        ),
        22: ("financial", False, "Zinsen", "Interest paid", "zinsen", "interest-paid"),
        23: (
            "financial",
            True,
            "Finanzergebnis",
            "Financial result",
            "finanzergebnis",
            "financial-result",
        ),
        24: (
            "result_before_internal",
            True,
            "Ergebnis vor internen Verrechnungen",
            "Result before internal charges",
            "ergebnis-vor-internen-verrechnungen",
            "result-before-internal-charges",
        ),
        25: (
            "internal",
            False,
            "Verrechnungen innerhalb der Verwaltung (erhalten)",
            "Internal charges between units (received)",
            "interne-verrechnungen-erhalten",
            "internal-charges-received",
        ),
        26: (
            "internal",
            False,
            "Verrechnungen innerhalb der Verwaltung (gezahlt)",
            "Internal charges between units (charged)",
            "interne-verrechnungen-gezahlt",
            "internal-charges-charged",
        ),
        27: ("result", True, "Ergebnis", "Result", "ergebnis", "result"),
    }

    assert _as_tuples(OVERALL_RESULT_ROW_SPECS) == {
        **expected_common_result_1_16,
        17: (
            "ordinary_expenses",
            True,
            "Laufende Ausgaben",
            "Operating expenses",
            "laufende-ausgaben",
            "operating-expenses",
        ),
        18: (
            "ordinary_result",
            True,
            "Ordentliches Ergebnis",
            "Operating balance",
            "ordentliches-ergebnis",
            "operating-balance",
        ),
        19: (
            "financial",
            False,
            "Zinserträge",
            "Interest received",
            "zinsertraege",
            "interest-received",
        ),
        20: ("financial", False, "Zinsen", "Interest paid", "zinsen", "interest-paid"),
        21: (
            "financial",
            True,
            "Finanzergebnis",
            "Financial result",
            "finanzergebnis",
            "financial-result",
        ),
        22: ("result", True, "Ergebnis", "Result", "ergebnis", "result"),
    }

    assert _as_tuples(CLOSING_ROLE_ROW_SPECS) == {
        "global_expense_reduction": (
            "closing",
            False,
            "Globale Minderaufwendungen",
            "Global expense reduction",
            "globale-minderaufwendungen",
            "global-expense-reduction",
        ),
        "reserve_drawdown": (
            "closing",
            False,
            "Inanspruchnahme der Ausgleichsrücklage",
            "Drawdown from equalisation reserve",
            "ausgleichsruecklage",
            "equalisation-reserve",
        ),
        "result_after_reserve": (
            "closing",
            True,
            "Jahresergebnis nach Ausgleichsrücklage",
            "Annual result after reserve",
            "ergebnis-nach-ausgleichsruecklage",
            "result-after-reserve",
        ),
    }

    assert _as_tuples(FINANCIAL_ROW_SPECS) == {
        1: ("operating_in", False, "Steuern", "Taxes", "steuern", "taxes"),
        2: (
            "operating_in",
            False,
            "Zuweisungen und Zuschüsse",
            "Grants and allocations",
            "zuwendungen",
            "transfers",
        ),
        3: (
            "operating_in",
            False,
            "Sonstige Transfereinzahlungen",
            "Other transfer inflows",
            "sonstige-transfereinzahlungen",
            "other-transfer-inflows",
        ),
        4: (
            "operating_in",
            False,
            "Gebühren und Beiträge",
            "Fees and contributions",
            "gebuehren-und-beitraege",
            "fees-and-contributions",
        ),
        5: (
            "operating_in",
            False,
            "Mieten und Verkäufe",
            "Rents and sales",
            "mieten-und-verkaeufe",
            "rents-and-sales",
        ),
        6: (
            "operating_in",
            False,
            "Erstattungen",
            "Reimbursements",
            "erstattungen",
            "reimbursements",
        ),
        7: (
            "operating_in",
            False,
            "Sonstige Einzahlungen",
            "Other operating inflows",
            "sonstige-einzahlungen",
            "other-operating-inflows",
        ),
        8: (
            "operating_in",
            False,
            "Zinserträge (Einzahlungen)",
            "Interest received (cash)",
            "zinseinzahlungen",
            "interest-inflows",
        ),
        9: (
            "operating_in",
            True,
            "Einzahlungen laufender Betrieb",
            "Operating inflows",
            "einzahlungen-laufender-betrieb",
            "operating-inflows",
        ),
        10: ("operating_out", False, "Personal", "Staff", "personal", "staff"),
        11: ("operating_out", False, "Versorgung", "Pensions", "versorgung", "pensions"),
        12: (
            "operating_out",
            False,
            "Sach- und Dienstleistungen",
            "Goods and services",
            "sach-und-dienstleistungen",
            "goods-and-services",
        ),
        13: (
            "operating_out",
            False,
            "Zinsen (Auszahlungen)",
            "Interest paid (cash)",
            "zinsauszahlungen",
            "interest-outflows",
        ),
        14: (
            "operating_out",
            False,
            "Zuschüsse und Umlagen",
            "Grants and levies",
            "zuschuesse-und-umlagen",
            "grants-and-levies",
        ),
        15: (
            "operating_out",
            False,
            "Sonstige Auszahlungen",
            "Other operating outflows",
            "sonstige-auszahlungen",
            "other-operating-outflows",
        ),
        16: (
            "operating_out",
            True,
            "Auszahlungen laufender Betrieb",
            "Operating outflows",
            "auszahlungen-laufender-betrieb",
            "operating-outflows",
        ),
        17: (
            "operating",
            True,
            "Saldo laufender Betrieb",
            "Operating cash balance",
            "saldo-laufender-betrieb",
            "operating-balance",
        ),
        18: (
            "investing_in",
            False,
            "Investitionszuschüsse (erhalten)",
            "Investment grants received",
            "investitionszuschuesse-erhalten",
            "investment-grants-received",
        ),
        19: (
            "investing_in",
            False,
            "Verkauf von Grundstücken und Gebäuden",
            "Sale of land and buildings",
            "verkauf-grundstuecke-gebaeude",
            "sale-of-land-and-buildings",
        ),
        20: (
            "investing_in",
            False,
            "Verkauf von beweglichem Vermögen",
            "Sale of movable assets",
            "verkauf-bewegliches-vermoegen",
            "sale-of-movable-assets",
        ),
        21: (
            "investing_in",
            False,
            "Verkauf von Finanzanlagen",
            "Sale of financial assets",
            "verkauf-finanzanlagen",
            "sale-of-financial-assets",
        ),
        22: (
            "investing_in",
            False,
            "Abwicklung von Baumaßnahmen",
            "Settlement of construction projects",
            "abwicklung-baumassnahmen",
            "construction-settlement",
        ),
        23: (
            "investing_in",
            False,
            "Rückflüsse aus Ausleihungen",
            "Loan repayments received",
            "rueckfluesse-ausleihungen",
            "loan-repayments-received",
        ),
        24: (
            "investing_in",
            False,
            "Beiträge für Investitionen",
            "Investment contributions",
            "investitionsbeitraege",
            "investment-contributions",
        ),
        25: (
            "investing_in",
            False,
            "Sonstige Investitionseinzahlungen",
            "Other investment inflows",
            "sonstige-investitionseinzahlungen",
            "other-investment-inflows",
        ),
        26: (
            "investing_in",
            True,
            "Einzahlungen für Investitionen",
            "Investment inflows",
            "einzahlungen-investitionen",
            "investment-inflows",
        ),
        27: (
            "investing_out",
            False,
            "Investitionszuschüsse (gezahlt)",
            "Investment grants paid",
            "investitionszuschuesse-gezahlt",
            "investment-grants-paid",
        ),
        28: (
            "investing_out",
            False,
            "Kauf von Grundstücken und Gebäuden",
            "Purchase of land and buildings",
            "kauf-grundstuecke-gebaeude",
            "purchase-of-land-and-buildings",
        ),
        29: (
            "investing_out",
            False,
            "Kauf von beweglichem Vermögen",
            "Purchase of movable assets",
            "kauf-bewegliches-vermoegen",
            "purchase-of-movable-assets",
        ),
        30: (
            "investing_out",
            False,
            "Kauf von Finanzanlagen",
            "Purchase of financial assets",
            "kauf-finanzanlagen",
            "purchase-of-financial-assets",
        ),
        31: (
            "investing_out",
            False,
            "Baumaßnahmen",
            "Construction works",
            "baumassnahmen",
            "construction-works",
        ),
        32: (
            "investing_out",
            False,
            "Gewährung von Ausleihungen",
            "Loans granted for investments",
            "gewaehrung-ausleihungen",
            "investment-loans-granted",
        ),
        33: (
            "investing_out",
            False,
            "Sonstige Investitionsauszahlungen",
            "Other investment outflows",
            "sonstige-investitionsauszahlungen",
            "other-investment-outflows",
        ),
        34: (
            "investing_out",
            True,
            "Auszahlungen für Investitionen",
            "Investment outflows",
            "auszahlungen-investitionen",
            "investment-outflows",
        ),
        35: (
            "investing",
            True,
            "Saldo Investitionen",
            "Investing cash balance",
            "saldo-investitionen",
            "investing-balance",
        ),
        36: (
            "balance",
            True,
            "Finanzmittelüberschuss/-fehlbetrag",
            "Cash surplus or shortfall",
            "finanzmittelsaldo-vor-finanzierung",
            "cash-surplus-or-shortfall",
        ),
        37: (
            "financing",
            False,
            "Kreditaufnahmen für Investitionen",
            "Borrowing for investments",
            "kreditaufnahmen",
            "borrowing",
        ),
        38: (
            "financing",
            False,
            "Rückflüsse aus Geldanlagen",
            "Returns from cash loans",
            "rueckfluesse-geldanlagen",
            "cash-loan-returns",
        ),
        39: (
            "financing",
            False,
            "Aufnahme von Kassenkrediten",
            "Short-term cash credits taken",
            "kassenkredite-aufnahme",
            "cash-credits-taken",
        ),
        40: (
            "financing",
            False,
            "Tilgung von Investitionskrediten",
            "Repayment of investment loans",
            "tilgung",
            "repayment",
        ),
        41: (
            "financing",
            False,
            "Anlage liquider Mittel (Darlehen)",
            "Cash loans granted",
            "geldanlagen-darlehen",
            "cash-loans-granted",
        ),
        42: (
            "financing",
            False,
            "Tilgung von Kassenkrediten",
            "Repayment of cash credits",
            "kassenkredite-tilgung",
            "cash-credits-repaid",
        ),
        43: (
            "financing",
            True,
            "Saldo Finanzierung",
            "Financing balance",
            "saldo-finanzierung",
            "financing-balance",
        ),
        44: (
            "cash",
            True,
            "Veränderung der Zahlungsmittel",
            "Change in cash",
            "veraenderung-zahlungsmittel",
            "change-in-cash",
        ),
        45: (
            "cash",
            False,
            "Anfangsbestand Zahlungsmittel",
            "Opening cash balance",
            "anfangsbestand-zahlungsmittel",
            "opening-cash",
        ),
        46: (
            "cash",
            False,
            "Sonstige haushaltsunwirksame Auszahlungen",
            "Other non-budgetary outflows",
            "sonstige-haushaltsunwirksame-auszahlungen",
            "other-non-budgetary-outflows",
        ),
        47: (
            "cash",
            False,
            "Sonstige haushaltsunwirksame Einzahlungen",
            "Other non-budgetary inflows",
            "sonstige-haushaltsunwirksame-einzahlungen",
            "other-non-budgetary-inflows",
        ),
        48: (
            "cash",
            True,
            "Endbestand Zahlungsmittel",
            "Closing cash balance",
            "endbestand-zahlungsmittel",
            "closing-cash",
        ),
    }

    assert _as_tuples(FINANCIAL_CASH_CREDIT_CLOSING_SPECS) == {
        "opening_cash_credits": (
            "cash",
            False,
            "Anfangsbestand Kassenkredite",
            "Opening cash-credit balance",
            "anfangsbestand-kassenkredite",
            "opening-cash-credits",
        ),
        "closing_cash_credits": (
            "cash",
            False,
            "Endbestand Kassenkredite",
            "Closing cash-credit balance",
            "endbestand-kassenkredite",
            "closing-cash-credits",
        ),
    }


def test_web_row_meta_json_and_fixtures_match_state_forms() -> None:
    """Review 1 M1: web tests and fixture generators share one generated row-meta.json synced with state_forms."""
    import json
    from pathlib import Path

    from haushaltsrecht.state_forms import (
        FINANCIAL_ROW_SPECS,
        OVERALL_RESULT_ROW_SPECS,
        PARTIAL_RESULT_27_ROW_SPECS,
        PARTIAL_RESULT_ROW_SPECS,
    )

    repo_root = Path(__file__).resolve().parents[4]
    meta_json_path = repo_root / "web/haushalt/tests/helpers/row-meta.json"
    assert meta_json_path.is_file(), (
        "row-meta.json must be generated from haushaltsrecht.state_forms"
    )

    def _dump(specs: object) -> dict[str, dict[str, object]]:
        return {
            str(r): {
                "block": s.block,
                "total": s.is_total,
                "plain_de": s.plain_de,
                "plain_en": s.plain_en,
                "slug_de": s.slug_de,
                "slug_en": s.slug_en,
            }
            for r, s in sorted(specs.items())  # type: ignore[union-attr]
        }

    from haushaltsrecht.state_forms import CLOSING_ROLE_ROW_SPECS, FINANCIAL_SUBROW_SPECS

    expected_json = {
        "partial_result": _dump(PARTIAL_RESULT_ROW_SPECS),
        "partial_result_27": _dump(PARTIAL_RESULT_27_ROW_SPECS),
        "overall_result": _dump(OVERALL_RESULT_ROW_SPECS),
        "overall_result_closing": {
            key: {
                "block": spec.block,
                "total": spec.is_total,
                "plain_de": spec.plain_de,
                "plain_en": spec.plain_en,
                "slug_de": spec.slug_de,
                "slug_en": spec.slug_en,
            }
            for key, spec in sorted(CLOSING_ROLE_ROW_SPECS.items())
        },
        "financial": _dump(FINANCIAL_ROW_SPECS),
        "financial_subrows": {
            key: {
                "block": spec.block,
                "total": spec.is_total,
                "plain_de": spec.plain_de,
                "plain_en": spec.plain_en,
                "slug_de": spec.slug_de,
                "slug_en": spec.slug_en,
            }
            for key, spec in sorted(FINANCIAL_SUBROW_SPECS.items())
        },
    }
    assert json.loads(meta_json_path.read_text(encoding="utf-8")) == expected_json

    # Neither row-meta.mjs nor the fixture generators may duplicate inline row-metadata tables.
    row_meta_mjs = (repo_root / "web/haushalt/tests/helpers/row-meta.mjs").read_text(
        encoding="utf-8"
    )
    assert "row-meta.json" in row_meta_mjs
    for script_rel, banned in (
        ("web/haushalt/scripts/gen-fixture-accounts.mjs", "ACCOUNTS_RESULT_META"),
        ("web/haushalt/scripts/gen-fixture-accounts.mjs", "ACCOUNTS_FINANCIAL_META"),
        ("web/haushalt/scripts/gen-fixture-taxes.mjs", "RESULT_ROW_META"),
    ):
        text = (repo_root / script_rel).read_text(encoding="utf-8")
        assert banned not in text, (
            f"{script_rel} must read row-meta.mjs instead of defining {banned}"
        )

    # Every checked-in web fixture JSON agrees with state_forms on block, total, plain_* and slug_*.
    for fix_api in sorted((repo_root / "web/haushalt/tests").glob("fixture*/api")):
        for jf in sorted(fix_api.rglob("*.json")):
            data = json.loads(jf.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            if isinstance(data.get("result"), list) and isinstance(data.get("columns"), list):
                for entry in data["result"]:
                    spec = SCHLESWIG_HOLSTEIN.require_row_spec("result", entry["row"], overall=True)
                    assert entry["block"] == spec.block, f"{jf} result row {entry['row']}"
                    assert entry["total"] == spec.is_total
                    assert entry["plain_de"] == spec.plain_de
                    assert entry["plain_en"] == spec.plain_en
                    assert entry["slug_de"] == spec.slug_de
                    assert entry["slug_en"] == spec.slug_en
                for entry in data.get("financial") or ():
                    spec = SCHLESWIG_HOLSTEIN.require_row_spec(
                        "financial", entry["row"], overall=True
                    )
                    assert entry["block"] == spec.block, f"{jf} financial row {entry['row']}"
                    assert entry["total"] == spec.is_total
                    assert entry["plain_de"] == spec.plain_de
                    assert entry["plain_en"] == spec.plain_en
                    assert entry["slug_de"] == spec.slug_de
                    assert entry["slug_en"] == spec.slug_en
            for node in data.get("nodes") or ():
                for stmt, key in (("result", "kinds"), ("financial", "financial_kinds")):
                    for entry in node.get(key) or ():
                        spec = SCHLESWIG_HOLSTEIN.require_row_spec(stmt, entry["row"])
                        assert entry["block"] == spec.block, f"{jf} {key} row {entry['row']}"
                        assert entry["total"] == spec.is_total
                        assert entry["plain_de"] == spec.plain_de
                        assert entry["plain_en"] == spec.plain_en
                        assert entry["slug_de"] == spec.slug_de
                        assert entry["slug_en"] == spec.slug_en
            if isinstance(data.get("tables"), list) and isinstance(data.get("unit"), dict):
                is_overall = bool(data["unit"].get("is_whole_budget"))
                fin_specs_by_tuple = {
                    (s.block, s.plain_de, s.plain_en, s.slug_de, s.slug_en)
                    for s in FINANCIAL_ROW_SPECS.values()
                }
                for tbl in data["tables"]:
                    stmt = tbl["statement"]
                    for line in tbl.get("lines") or ():
                        if stmt == "financial":
                            # Pre-existing synthetic financial table in produktbudget-11101 uses
                            # synthetic row numbers (20, 26, 33) whose metadata matches the
                            # corresponding canonical FINANCIAL_ROW_SPECS entries by meaning.
                            line_tuple = (
                                line["block"],
                                line["plain_de"],
                                line["plain_en"],
                                line["slug_de"],
                                line["slug_en"],
                            )
                            assert line_tuple in fin_specs_by_tuple, (
                                f"{jf} financial row {line['row']} metadata not in FINANCIAL_ROW_SPECS"
                            )
                        else:
                            spec = SCHLESWIG_HOLSTEIN.require_row_spec(
                                stmt, line["row"], overall=is_overall, label=line.get("label", "")
                            )
                            assert line["block"] == spec.block, f"{jf} {stmt} row {line['row']}"
                            assert line["plain_de"] == spec.plain_de
                            assert line["plain_en"] == spec.plain_en
                            assert line["slug_de"] == spec.slug_de
                            assert line["slug_en"] == spec.slug_en


def test_financial_subrows_35a_to_35c_and_general_finance_prefixes() -> None:
    """L4: sub-rows 35a..35c map to third_party_funds with distinct names and slugs."""
    from haushaltsrecht.state_forms import (
        FINANCIAL_SUBROW_SPECS,
        GENERAL_FINANCE_MANAGEMENT_PREFIX,
        GENERAL_FINANCE_TAX_TRANSFER_PREFIX,
        is_code_under_prefix,
    )

    assert GENERAL_FINANCE_TAX_TRANSFER_PREFIX == "6.1.1"
    assert GENERAL_FINANCE_MANAGEMENT_PREFIX == "6.1.2"
    assert is_code_under_prefix("6.1.1", "6.1.1") is True
    assert is_code_under_prefix("6.1.1.00", "6.1.1") is True
    assert is_code_under_prefix("6.1.10", "6.1.1") is False
    assert is_code_under_prefix(None, "6.1.1") is False

    spec_35 = SCHLESWIG_HOLSTEIN.require_row_spec("financial", 35, overall=True)
    assert spec_35.block == "investing"
    assert spec_35.plain_de == "Saldo Investitionen"

    for code, expected_total in (("35a", False), ("35b", False), ("35c", True)):
        sub = SCHLESWIG_HOLSTEIN.require_row_spec("financial", 35, overall=True, item=code)
        assert sub == FINANCIAL_SUBROW_SPECS[code]
        assert sub.block == "third_party_funds"
        assert sub.is_total is expected_total
        assert sub.plain_de != spec_35.plain_de
        assert sub.slug_en != spec_35.slug_en


def test_financial_subrows_35d_to_35f_match_amt_member_municipalities_model_form() -> None:
    """L4: sub-rows 35d..35f name member municipalities of an Amt, matching Muster 2."""
    from haushaltsrecht.state_forms import FINANCIAL_SUBROW_SPECS

    expected = {
        "35d": (False, "amtsangehörige Gemeinden", "member municipalities"),
        "35e": (True, "amtsangehörige Gemeinden", "member municipalities"),
        "35f": (False, "amtsangehörige Gemeinden", "member municipalities"),
    }
    for code, (is_total, de_phrase, en_phrase) in expected.items():
        sub = SCHLESWIG_HOLSTEIN.require_row_spec("financial", 35, overall=True, item=code)
        assert sub == FINANCIAL_SUBROW_SPECS[code]
        assert sub.block == "third_party_funds"
        assert sub.is_total is is_total
        assert de_phrase in sub.plain_de
        assert "durchlaufend" not in sub.plain_de.lower()
        assert en_phrase in sub.plain_en.lower()
