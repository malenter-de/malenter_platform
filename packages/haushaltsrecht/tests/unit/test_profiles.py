"""Unit tests for state profiles and strict framework-code rules in ``haushaltsrecht``."""

from __future__ import annotations

from pathlib import Path

import pytest

from haushaltsrecht import (
    SCHLESWIG_HOLSTEIN,
    STATE_PROFILES,
    InvalidFrameworkCodeError,
    StateProfile,
    UnknownStateError,
    get_state_profile,
    load_product_areas,
)

pytestmark = pytest.mark.unit


def test_state_profiles_table_contains_only_sh_and_resolves_case_insensitively() -> None:
    assert set(STATE_PROFILES) == {"SH"}
    assert STATE_PROFILES["SH"] is SCHLESWIG_HOLSTEIN
    assert isinstance(SCHLESWIG_HOLSTEIN, StateProfile)
    assert get_state_profile("SH") is SCHLESWIG_HOLSTEIN
    assert get_state_profile("sh") is SCHLESWIG_HOLSTEIN
    assert get_state_profile(" sh ") is SCHLESWIG_HOLSTEIN


@pytest.mark.parametrize("bad_state", ["BW", "BY", "NI", "Schleswig-Holstein", "", "   "])
def test_unknown_state_raises_clear_sentence(bad_state: str) -> None:
    with pytest.raises(UnknownStateError) as exc_info:
        get_state_profile(bad_state)
    message = str(exc_info.value)
    assert "SH" in message
    assert message.endswith(".")


@pytest.mark.parametrize(
    ("raw_key", "expected"),
    [
        ("111", "1.1.1"),
        ("1110", "1.1.1.0"),
        ("61100", "6.1.1.00"),
    ],
)
def test_format_framework_code_accepts_valid_sh_keys(raw_key: str, expected: str) -> None:
    assert SCHLESWIG_HOLSTEIN.format_framework_code(raw_key, unit="produkt-1") == expected


@pytest.mark.parametrize("bad_key", ["11240201", "010101", "711", "999", "12", "11A", ""])
def test_format_framework_code_rejects_foreign_or_invalid_keys_naming_code_and_unit(
    bad_key: str,
) -> None:
    with pytest.raises(InvalidFrameworkCodeError) as exc_info:
        SCHLESWIG_HOLSTEIN.format_framework_code(bad_key, unit="produkt-bw-42")
    message = str(exc_info.value)
    assert repr(bad_key) in message
    assert "produkt-bw-42" in message
    assert exc_info.value.code == bad_key
    assert exc_info.value.unit == "produkt-bw-42"


@pytest.mark.parametrize(
    "bad_code",
    [
        "1.1.2.40201",
        "0.1.0.101",
        "1.26",
        "1.2.26",
        "1.26.0",
        "9.9.9",
        "11240201",
        "1.a.!",
        "1.1.1.20.1",
    ],
)
def test_validate_and_parse_framework_code_reject_invalid_codes_naming_code_and_unit(
    bad_code: str,
) -> None:
    with pytest.raises(InvalidFrameworkCodeError) as val_exc:
        SCHLESWIG_HOLSTEIN.validate_framework_code(bad_code, unit="unit-xyz")
    assert repr(bad_code) in str(val_exc.value)
    assert "unit-xyz" in str(val_exc.value)

    with pytest.raises(InvalidFrameworkCodeError) as parse_exc:
        SCHLESWIG_HOLSTEIN.parse_framework_code(bad_code, unit="unit-xyz")
    assert repr(bad_code) in str(parse_exc.value)
    assert "unit-xyz" in str(parse_exc.value)


def test_validate_framework_code_allows_area_ranges_only_when_explicitly_enabled() -> None:
    for area_range in ("2.1-2.4", "2.5-2.9", "3.1-3.5"):
        assert (
            SCHLESWIG_HOLSTEIN.validate_framework_code(
                area_range, unit="produktbereich-21-24", allow_area_range=True
            )
            == area_range
        )
        assert (
            SCHLESWIG_HOLSTEIN.parse_framework_code(
                area_range, unit="produktbereich-21-24", allow_area_range=True
            )
            is None
        )
        with pytest.raises(InvalidFrameworkCodeError):
            SCHLESWIG_HOLSTEIN.validate_framework_code(area_range, unit="produktbereich-21-24")
        with pytest.raises(InvalidFrameworkCodeError):
            SCHLESWIG_HOLSTEIN.parse_framework_code(area_range, unit="produktbereich-21-24")
    with pytest.raises(InvalidFrameworkCodeError):
        SCHLESWIG_HOLSTEIN.validate_framework_code(
            "3.5-2.1", unit="produktbereich-bad", allow_area_range=True
        )
    with pytest.raises(InvalidFrameworkCodeError):
        SCHLESWIG_HOLSTEIN.parse_framework_code(
            "3.5-2.1", unit="produktbereich-bad", allow_area_range=True
        )


def test_load_product_areas_ships_the_six_areas_and_reads_tables(tmp_path: Path) -> None:
    shipped = load_product_areas()
    assert set(shipped) == {"1", "2", "3", "4", "5", "6"}
    assert shipped["1"] == "Zentrale Verwaltung"
    assert dict(SCHLESWIG_HOLSTEIN.product_areas) == shipped

    sectioned = tmp_path / "sectioned.toml"
    sectioned.write_text('[areas]\n"1" = "Innere Verwaltung"\n', encoding="utf-8")
    assert load_product_areas(sectioned) == {"1": "Innere Verwaltung"}

    flat = tmp_path / "flat.toml"
    flat.write_text('"5" = "Gestaltung der Umwelt"\n', encoding="utf-8")
    assert load_product_areas(flat) == {"5": "Gestaltung der Umwelt"}


def test_state_profile_methods_read_own_fields_never_sh_module_globals() -> None:
    """M1: every StateProfile method must consult self's fields, not SH module constants."""
    from dataclasses import replace

    empty_rules = replace(
        SCHLESWIG_HOLSTEIN,
        form_rules={},
        partial_result_27_rules=(),
        overall_result_base_rules=(),
        overall_financial_rules=(),
        accounts_result_base_rules=(),
        accounts_financial_rules=(),
    )
    assert empty_rules.rules("result") == ()
    assert empty_rules.totals("result") == set()
    assert empty_rules.expense_rows("result") == set()
    assert empty_rules.totals("financial", overall=True) == set()

    empty_tax = replace(
        SCHLESWIG_HOLSTEIN,
        tax_overview_catalogue=(),
        catalogue_by_code={},
        catalogue_order={},
        tax_overview_percent_line_prefixes=(),
    )
    assert empty_tax.match_tax_overview_label("Grundsteuer A") is None
    assert empty_tax.is_tax_overview_percent_line("Veränderung Vorjahr") is False

    empty_chart = replace(
        SCHLESWIG_HOLSTEIN,
        account_chart_entries=(),
        district_levy_account_prefix="9999",
        financing_account_groups={},
        financing_account_signs={},
        partial_result_row_specs={},
        financial_subrow_specs={},
    )
    assert empty_chart.lookup_account_chart("4160000").cash_effect is None
    assert empty_chart.is_district_levy_account("5372000") is False
    assert empty_chart.financing_row_for_account("6927000") is None
    assert empty_chart.financing_group_and_sign("6927000") is None
    assert empty_chart.row_spec("result", 1) is None
    assert empty_chart.row_specs_payload()["partial_result"] == {}


@pytest.mark.parametrize(
    ("item_no", "expected"),
    [
        ("6927000", 37),
        ("6950000", 38),
        ("693001", 39),
        ("7927000", 40),
        ("7950000", 41),
        ("7937000", 42),
        # Five-digit product numbers and non-digit / whitespace / short strings are ignored.
        ("69200", None),
        ("79300", None),
        ("692", None),
        (" 6927000", None),
        ("6927000 ", None),
        ("692700a", None),
        ("", None),
        (None, None),
    ],
)
def test_state_profile_financing_row_for_account_requires_six_plus_digits(
    item_no: str | None,
    expected: int | None,
) -> None:
    """M1: production StateProfile.financing_row_for_account ignores 5-digit product numbers."""
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account(item_no) == expected


def test_forms_and_state_forms_keep_no_duplicate_rule_functions_beside_state_profile() -> None:
    """M1: every state rule lives in one place (StateProfile), never in duplicate module twins."""
    from haushaltsrecht import forms, state_forms

    for name in ("rules", "totals", "expense_rows", "place_unnumbered_total"):
        assert not hasattr(forms, name), (
            f"haushaltsrecht.forms.{name} duplicates StateProfile.{name}"
        )

    for name in (
        "financing_row_for_account",
        "financing_group_and_sign",
        "compute_financing_balance",
        "compute_overall_cash_closing",
        "partial_result_form",
        "is_extended_partial_result",
        "all_result_summary_rows",
        "is_total_subrow",
        "accounts_negated_rows",
        "overall_to_partial_result_row",
        "partial_to_overall_result_kind_row",
        "map_partial_result_row",
        "partial_to_overall_result_row_key",
        "has_extended_overall_result_closing",
        "is_overall_result_closing_row",
        "is_overall_financial_cash_row",
        "classify_result_closing_label",
        "overall_result_closing_role",
        "proof_result_closing_key",
        "classify_financial_closing_label",
        "row_spec",
        "require_row_spec",
        "row_specs_payload",
    ):
        assert not hasattr(state_forms, name), (
            f"haushaltsrecht.state_forms.{name} duplicates StateProfile.{name}"
        )


def test_state_profile_closing_and_unnumbered_total_methods_read_own_fields() -> None:
    """M1/ready.md: unnumbered-total and closing-label classifiers read self, never SH globals."""
    from dataclasses import replace

    # Custom profile with no closing-label or unnumbered-total rules must not match SH German words.
    custom = replace(
        SCHLESWIG_HOLSTEIN,
        unnumbered_total_rules={},
        result_closing_label_rules=(),
        cash_credit_closing_fragments=("", "", ""),
    )
    assert custom.place_unnumbered_total("result", "Erträge", 9, 11, set()) is None
    assert custom.classify_result_closing_label("Entnahme aus der Ausgleichsrücklage") is None
    assert custom.classify_financial_closing_label(46, "Anfangsbestand an Kassenkrediten") is None


def test_state_profile_derives_summary_field_names_from_forms() -> None:
    """L5: summary field names come from the profile's model forms, not hardcoded tuples."""
    assert SCHLESWIG_HOLSTEIN.result_summary_field_names == tuple(
        name for name, _ in SCHLESWIG_HOLSTEIN.partial_result.summary_fields
    )
    assert SCHLESWIG_HOLSTEIN.financial_summary_field_names == tuple(
        name for name, _ in SCHLESWIG_HOLSTEIN.partial_financial.summary_fields
    )
    assert SCHLESWIG_HOLSTEIN.all_summary_field_names == (
        SCHLESWIG_HOLSTEIN.result_summary_field_names
        + SCHLESWIG_HOLSTEIN.financial_summary_field_names
    )


def test_state_profile_classify_item_no_uses_profile_patterns() -> None:
    """LOW-3: item_no classification belongs to StateProfile and respects per-state patterns."""
    import re
    from dataclasses import replace

    assert SCHLESWIG_HOLSTEIN.classify_item_no("4012000") == ("account", "4012000", None)
    assert SCHLESWIG_HOLSTEIN.classify_item_no("6927000") == ("account", "6927000", None)
    assert SCHLESWIG_HOLSTEIN.classify_item_no("11120") == ("product", None, "11120")
    assert SCHLESWIG_HOLSTEIN.classify_item_no("61100") == ("product", None, "61100")
    assert SCHLESWIG_HOLSTEIN.classify_item_no("35a") == ("subrow", None, None)
    assert SCHLESWIG_HOLSTEIN.classify_item_no("35e") == ("subrow", None, None)

    for bad in ("", "1234", "123456", "12345678", "abc", "35z"):
        with pytest.raises(ValueError, match="Cannot decide item_kind"):
            SCHLESWIG_HOLSTEIN.classify_item_no(bad)

    # A different state profile with 7-digit products and 6-digit accounts classifies by its rules.
    other = replace(
        SCHLESWIG_HOLSTEIN,
        account_item_pattern=re.compile(r"^\d{6}$"),
        product_item_pattern=re.compile(r"^\d{7}$"),
    )
    assert other.classify_item_no("1234567") == ("product", None, "1234567")
    assert other.classify_item_no("401200") == ("account", "401200", None)


def test_state_profile_declares_all_ten_sh_statutory_schedule_forms() -> None:
    """StateProfile exposes statutory schedule forms as data (keys, headings, columns, rows, sums)."""
    expected_keys = {
        "loans_nr2",
        "total_debt_nr17",
        "liabilities_maturity",
        "credit_like_nr9",
        "ve_maturities",
        "reserves_provisions_nr4",
        "equity_reserves_5yr",
        "debt_overview_report",
        "third_party_funds_memo",
        "cash_flow_memo",
    }
    assert set(SCHLESWIG_HOLSTEIN.schedule_forms) == expected_keys

    for key in sorted(expected_keys):
        form = SCHLESWIG_HOLSTEIN.schedule_form(key)
        assert form.key == key
        assert form.legal_reference.strip()
        assert form.heading_all_tokens
        assert form.document_kinds
        assert form.layout.strip()

    plan_keys = {f.key for f in SCHLESWIG_HOLSTEIN.schedule_forms_for_document_kind("budget_plan")}
    assert {
        "loans_nr2",
        "total_debt_nr17",
        "credit_like_nr9",
        "ve_maturities",
        "reserves_provisions_nr4",
        "cash_flow_memo",
    } <= plan_keys

    ja_keys = {
        f.key for f in SCHLESWIG_HOLSTEIN.schedule_forms_for_document_kind("annual_accounts")
    }
    assert {
        "liabilities_maturity",
        "equity_reserves_5yr",
        "debt_overview_report",
        "third_party_funds_memo",
        "cash_flow_memo",
    } <= ja_keys

    with pytest.raises(KeyError, match="Unknown statutory schedule"):
        SCHLESWIG_HOLSTEIN.schedule_form("nonexistent_schedule")
