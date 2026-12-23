"""Unit tests for Schleswig-Holstein statutory form definitions in ``budget_pdf.state_forms``."""

from __future__ import annotations

import pytest

from budget_pdf.forms import (
    ACCOUNTS_FINANCIAL,
    ACCOUNTS_RESULT_BASE,
    OVERALL_FINANCIAL,
    OVERALL_RESULT_BASE,
    PARTIAL_RESULT_27,
    RULES,
)
from budget_pdf.state_forms import (
    ACCOUNTS_FINANCIAL_FORM,
    ACCOUNTS_RESULT_FORM,
    CATALOGUE_BY_CODE,
    CATALOGUE_ORDER,
    COLUMN_HEAD_KINDS,
    FINANCING_ACCOUNT_GROUPS,
    FINANCING_ACCOUNT_SIGNS,
    FINANCING_ROW_LABELS,
    FRAMEWORK_CODE_PATTERN,
    OVERALL_FINANCIAL_FORM,
    OVERALL_RESULT_FORM,
    PARTIAL_FINANCIAL_FORM,
    PARTIAL_RESULT_27_FORM,
    PARTIAL_RESULT_FORM,
    PRODUCT_FRAMEWORK,
    PROOF_OVERVIEW_COLUMNS,
    PROOF_STATUTE_TERMS,
    PROOF_SUMMABLE_ROWS,
    STATE_FORMS,
    TAX_OVERVIEW_CATALOGUE,
    TAX_OVERVIEW_FORM,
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
    is_extended_partial_result,
    is_overall_financial_cash_row,
    is_overall_result_closing_row,
    is_product_group_code,
    is_tax_overview_percent_line,
    map_partial_result_row,
    match_line_label,
    normalize_framework_code,
    overall_result_closing_role,
    overall_to_partial_result_row,
    partial_result_form,
    partial_to_overall_result_kind_row,
    partial_to_overall_result_row_key,
    proof_result_closing_key,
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


def test_form_totals_align_with_budget_pdf_forms_rules() -> None:
    assert PARTIAL_RESULT_FORM.totals == tuple(rule.total for rule in RULES["result"])
    assert PARTIAL_RESULT_27_FORM.totals == tuple(rule.total for rule in PARTIAL_RESULT_27)
    assert PARTIAL_FINANCIAL_FORM.totals == tuple(rule.total for rule in RULES["financial"])
    assert OVERALL_FINANCIAL_FORM.totals == tuple(rule.total for rule in OVERALL_FINANCIAL)
    assert ACCOUNTS_FINANCIAL_FORM.totals == tuple(rule.total for rule in ACCOUNTS_FINANCIAL)
    assert OVERALL_RESULT_FORM.summary_rows == (10, 17, 22)
    assert OVERALL_RESULT_BASE[-1].total == OVERALL_RESULT_FORM.result
    assert ACCOUNTS_RESULT_BASE[-1].total == ACCOUNTS_RESULT_FORM.result


def test_summary_and_negated_row_helpers() -> None:
    assert PARTIAL_RESULT_FORM.summary_rows == (10, 18, 26)
    assert PARTIAL_RESULT_27_FORM.summary_rows == (10, 19, 27)
    assert OVERALL_RESULT_FORM.summary_rows == (10, 17, 22)
    assert ACCOUNTS_RESULT_FORM.summary_rows == (10, 17, 22)
    assert all_result_summary_rows() == (10, 17, 18, 22, 26)
    assert partial_result_form(extended=False) is PARTIAL_RESULT_FORM
    assert partial_result_form(extended=True) is PARTIAL_RESULT_27_FORM
    assert not is_extended_partial_result({10, 18, 26})
    assert is_extended_partial_result({10, 19, 27})
    assert accounts_negated_rows("result") == frozenset({20})
    assert accounts_negated_rows("financial") == frozenset({40, 41, 42})
    assert accounts_negated_rows("other") == frozenset()


def test_row_mappings_between_forms() -> None:
    assert overall_to_partial_result_row(1) == 1
    assert overall_to_partial_result_row(16) == 16
    assert overall_to_partial_result_row(17) == 18
    assert overall_to_partial_result_row(22) == 23
    assert overall_to_partial_result_row(23) is None

    assert overall_to_partial_result_row(17, extended=True) == 19
    assert overall_to_partial_result_row(22, extended=True) == 24

    assert partial_to_overall_result_kind_row(1) == 1
    assert partial_to_overall_result_kind_row(10) is None
    assert partial_to_overall_result_kind_row(16) == 16
    assert partial_to_overall_result_kind_row(17) is None
    assert partial_to_overall_result_kind_row(20) == 19
    assert partial_to_overall_result_kind_row(21) == 20
    assert partial_to_overall_result_kind_row(24) is None

    assert map_partial_result_row(18, source_extended=True, target_extended=False) is None
    assert map_partial_result_row(19, source_extended=True, target_extended=False) == 18
    assert map_partial_result_row(18, source_extended=False, target_extended=True) == 19
    assert map_partial_result_row(17, source_extended=False, target_extended=True) == 17

    assert partial_to_overall_result_row_key(16, has_of_which=True) == "16"
    assert partial_to_overall_result_row_key(17, has_of_which=True) is None
    assert partial_to_overall_result_row_key(18, has_of_which=True) == "17"
    assert partial_to_overall_result_row_key(23, has_of_which=True) == "22"
    assert partial_to_overall_result_row_key(24, has_of_which=True) == "internal_in"
    assert partial_to_overall_result_row_key(25, has_of_which=True) == "internal_out"
    assert partial_to_overall_result_row_key(26, has_of_which=True) is None
    assert partial_to_overall_result_row_key(22, has_of_which=False) == "22"


def test_financing_accounts_and_cash_arithmetic() -> None:
    assert set(FINANCING_ACCOUNT_GROUPS) == {"692", "695", "693", "792", "795", "793"}
    assert set(FINANCING_ROW_LABELS) == {37, 38, 39, 40, 41, 42}
    assert FINANCING_ACCOUNT_SIGNS["692"] == (37, 1)
    assert FINANCING_ACCOUNT_SIGNS["792"] == (40, -1)
    assert financing_row_for_account("6927000") == 37
    assert financing_row_for_account("7922000") == 40
    assert financing_row_for_account("69200") is None
    assert financing_group_and_sign("6927000") == (37, 1)
    assert financing_group_and_sign("7937000") == (42, -1)
    assert financing_group_and_sign("69200") is None

    assert compute_financing_balance({37: 100, 38: 10, 39: 5, 40: 40, 41: 3, 42: 2}) == 70
    assert compute_overall_cash_closing({44: 100, 45: 50, 46: 20, 47: 5}) == 135
    assert is_overall_financial_cash_row(44)
    assert not is_overall_financial_cash_row(43)


def test_overall_result_closing_classification() -> None:
    assert not is_overall_result_closing_row(22)
    assert is_overall_result_closing_row(23)
    assert has_extended_overall_result_closing({22, 23, 24, 25})
    assert not has_extended_overall_result_closing({22, 23, 24})

    assert classify_result_closing_label("Glob. Minderaufw. nach § 26 Abs. 1 Satz 3 GemHVO") == (
        "global_expense_reduction"
    )
    assert classify_result_closing_label("Inanspruchnahme der Ausgleichsrücklage") == (
        "reserve_drawdown"
    )
    assert (
        classify_result_closing_label("Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage")
        == "result_after_reserve"
    )
    assert classify_result_closing_label("Ergebnis", ("59",)) == "global_expense_reduction"
    assert classify_result_closing_label("Ergebnis", ("49",)) == "reserve_drawdown"

    assert (
        overall_result_closing_role(23, "Generic", (), has_extended_closing=False)
        == "reserve_drawdown"
    )
    assert (
        overall_result_closing_role(23, "Generic", (), has_extended_closing=True)
        == "global_expense_reduction"
    )
    assert (
        overall_result_closing_role(25, "Generic", (), has_extended_closing=True)
        == "result_after_reserve"
    )
    assert overall_result_closing_role(22, "Inanspruchnahme", ()) is None

    assert proof_result_closing_key(24, "Jahresergebnis unter Inanspruchnahme") == "after_reserve"
    assert proof_result_closing_key(23, "Inanspruchnahme der Ausgleichsrücklage") == "reserve_use"
    assert proof_result_closing_key(23, "Globale Minderaufwendungen") == "global_cut"
    assert proof_result_closing_key(23, "Ergebnis vor Berücksichtigung") == "23"
    assert proof_result_closing_key(18, "Globale Minderaufwendungen") == "18"


def test_product_framework_helpers() -> None:
    assert FRAMEWORK_CODE_PATTERN.fullmatch("1.1.1.20")
    assert not FRAMEWORK_CODE_PATTERN.fullmatch("0.1.1")
    assert format_framework_code("111") == "1.1.1"
    assert format_framework_code("61100") == "6.1.1.00"
    assert format_framework_code("11") is None
    assert format_framework_code("abc") is None
    assert normalize_framework_code("1.1.1.20") == "11120"
    assert normalize_framework_code("  ") is None
    assert normalize_framework_code(None) is None
    assert is_product_group_code("1.1.1")
    assert not is_product_group_code("1.1.1.00")
    assert framework_code_in_area("2.3.1.00", "21-24")
    assert framework_code_in_area("1.1.1", "11")
    assert not framework_code_in_area("3.1.1", "21-24")
    assert PRODUCT_FRAMEWORK.group_part_count == 3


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

    assert "22" in PROOF_SUMMABLE_ROWS["result"]
    assert "43" in PROOF_SUMMABLE_ROWS["financial"]
    assert PROOF_STATUTE_TERMS["loans"] == ("financial", ("37",))
    assert PROOF_OVERVIEW_COLUMNS["result"][2] == ("personnel", ("11",))
