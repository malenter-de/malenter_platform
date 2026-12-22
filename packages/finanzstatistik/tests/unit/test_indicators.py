"""Unit tests for the finance indicator catalogue."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from finanzstatistik.indicators import (
    ALLOWED_BREAK_KINDS,
    ALLOWED_UNITS,
    BYLAW_TAX_RATE_INDICATOR_CODES,
    DEBT_INDICATOR_CODES,
    INDICATOR_BY_CODE,
    INDICATORS,
    REAL_TAX_INDICATOR_CODES,
    WEGWEISER_LABEL_TO_INDICATOR,
    UnknownIndicatorError,
    lookup_wegweiser_indicator,
    require_indicator,
)


@pytest.mark.unit
def test_indicator_catalogue_is_unique_complete_and_well_formed() -> None:
    """Every indicator has a unique snake_case English code, allowed unit, labels and source wording."""
    assert len(INDICATORS) == 57
    assert len(INDICATOR_BY_CODE) == len(INDICATORS)
    assert set(ALLOWED_BREAK_KINDS) == {"definition", "population_basis", "source"}

    code_re = re.compile(r"^[a-z][a-z0-9_]*$")
    for ind in INDICATORS:
        assert code_re.fullmatch(ind.code), f"Invalid indicator code: {ind.code!r}"
        assert ind.unit in ALLOWED_UNITS, f"{ind.code}: unexpected unit {ind.unit!r}"
        assert ind.label_de.strip(), f"{ind.code}: missing German label"
        assert ind.label_en.strip(), f"{ind.code}: missing English label"
        assert ind.source_wording.strip(), f"{ind.code}: missing source wording"


@pytest.mark.unit
def test_indicator_catalogue_contains_required_core_and_wegweiser_codes() -> None:
    """Core debt indicators and representative Wegweiser indicators exist with expected units."""
    expected_units = {
        "debt_core_total": "EUR",
        "debt_core_per_resident": "EUR_per_resident",
        "debt_core_yoy_pct": "percent",
        "debt_non_public_total": "EUR",
        "debt_investment_credits": "EUR",
        "debt_cash_credits": "EUR",
        "debt_public_sector_total": "EUR",
        "grundsteuer_b_per_resident": "EUR_per_resident",
        "hebesatz_grundsteuer_b": "percent",
        "gewerbesteuer_net_per_resident": "EUR_per_resident",
        "hebesatz_gewerbesteuer": "percent",
    }
    for code, unit in expected_units.items():
        ind = require_indicator(code)
        assert ind.unit == unit

    assert set(DEBT_INDICATOR_CODES).issubset(INDICATOR_BY_CODE)
    assert set(REAL_TAX_INDICATOR_CODES).issubset(INDICATOR_BY_CODE)
    assert set(BYLAW_TAX_RATE_INDICATOR_CODES).issubset(INDICATOR_BY_CODE)
    assert len(REAL_TAX_INDICATOR_CODES) == 16
    assert len(BYLAW_TAX_RATE_INDICATOR_CODES) == 3
    for code in BYLAW_TAX_RATE_INDICATOR_CODES:
        assert require_indicator(code).unit == "percent"
    assert len(WEGWEISER_LABEL_TO_INDICATOR) == 30


@pytest.mark.unit
def test_require_indicator_and_wegweiser_lookup_refuse_unknown_entries() -> None:
    """Unknown indicator codes and unknown Wegweiser row names fail with clear messages."""
    with pytest.raises(UnknownIndicatorError, match=r"not_a_real_indicator"):
        require_indicator("not_a_real_indicator")

    assert (
        lookup_wegweiser_indicator("Grundsteuer B (Euro je Einwohner:in)").code
        == "grundsteuer_b_per_resident"
    )
    assert (
        lookup_wegweiser_indicator("  Hebesatz   Grundsteuer B (v.H.)  ").code
        == "hebesatz_grundsteuer_b"
    )
    with pytest.raises(UnknownIndicatorError, match=r"Unbekannter Finanzindikator"):
        lookup_wegweiser_indicator("Unbekannter Finanzindikator (Euro je Einwohner:in)")


@pytest.mark.unit
def test_every_indicator_code_is_documented_in_pipeline_guide() -> None:
    """The finance-statistics pipeline guide's catalogue table matches INDICATORS row for row (L2)."""
    guide_path = (
        Path(__file__).resolve().parents[4] / "docs" / "development" / "finance-stats-pipeline.md"
    )
    assert guide_path.is_file(), f"Missing pipeline guide: {guide_path}"
    guide_text = guide_path.read_text(encoding="utf-8")

    documented_rows: dict[str, tuple[str, str, str, str]] = {}
    for line in guide_text.splitlines():
        if not line.startswith("| `"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 5:
            continue
        code = cells[0].strip("`")
        unit = cells[1].strip("`")
        documented_rows[code] = (unit, cells[2], cells[3], cells[4])

    expected_rows = {
        ind.code: (ind.unit, ind.label_en, ind.label_de, ind.source_wording) for ind in INDICATORS
    }
    assert documented_rows == expected_rows


@pytest.mark.unit
def test_debt_table_and_wegweiser_indicator_codes_are_disjoint() -> None:
    """Debt-table, real-tax, budget-bylaw, and Wegweiser indicator codes must be mutually disjoint."""
    debt_codes = set(DEBT_INDICATOR_CODES)
    real_tax_codes = set(REAL_TAX_INDICATOR_CODES)
    bylaw_codes = set(BYLAW_TAX_RATE_INDICATOR_CODES)
    wegweiser_codes = {ind.code for ind in WEGWEISER_LABEL_TO_INDICATOR.values()}
    assert debt_codes.isdisjoint(wegweiser_codes)
    assert real_tax_codes.isdisjoint(wegweiser_codes)
    assert debt_codes.isdisjoint(real_tax_codes)
    assert bylaw_codes.isdisjoint(debt_codes)
    assert bylaw_codes.isdisjoint(real_tax_codes)
    assert bylaw_codes.isdisjoint(wegweiser_codes)
    assert (
        lookup_wegweiser_indicator("Verschuldung im Kernhaushalt (Euro je Einwohner:in)").code
        == "wegweiser_debt_core_per_resident"
    )


@pytest.mark.unit
def test_debt_cash_credits_keeps_non_public_meaning_beside_total_cash_credits() -> None:
    """``debt_cash_credits`` keeps its non-public meaning while ``debt_cash_credits_total`` holds all creditors (M2)."""
    non_pub = require_indicator("debt_cash_credits")
    assert non_pub.label_de == "Kassenkredite beim nicht-öffentlichen Bereich"
    assert non_pub.label_en == "Cash credits (non-public sector)"

    total_cash = require_indicator("debt_cash_credits_total")
    assert total_cash.unit == "EUR"
    assert total_cash.label_de == "Kassenkredite im Kernhaushalt insgesamt"
    assert total_cash.label_en == "Cash credits (total, core budget)"
