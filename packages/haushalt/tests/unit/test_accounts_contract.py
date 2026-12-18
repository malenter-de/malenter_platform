"""OpenAPI contract tests for annual accounts schemas and the ``getAccounts`` operation."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from haushalt.freeze import ContractValidationError, load_contract_validator

pytestmark = pytest.mark.unit

SYNTHETIC_ARS = "999990000001"
SYNTHETIC_SHA_A = "a" * 64
SYNTHETIC_SHA_B = "b" * 64
SYNTHETIC_SHA_C = "c" * 64


def _valid_accounts_payload() -> dict[str, object]:
    return {
        "release": {
            "label": "2026-12-17.1",
            "released_at": "2026-12-17T12:00:00Z",
            "licence": "CC-BY-4.0",
        },
        "area": {"ars": SYNTHETIC_ARS, "name": "Testgemeinde"},
        "fiscal_year": 2024,
        "document": {
            "plan_year": 2024,
            "kind": "annual_accounts",
            "title": "Jahresabschluss 2024",
            "official_url": "https://example.invalid/jahresabschluss-2024.pdf",
            "sha256": SYNTHETIC_SHA_A,
            "pages": 95,
            "fetched_at": "2026-12-16T10:00:00Z",
            "tables": 3,
            "held_back": 0,
            "held_back_tables": [],
        },
        "columns": [
            {"column": 4, "kind": "result", "role": "actual", "fiscal_year": 2023},
            {"column": 5, "kind": "plan", "role": "updated_plan", "fiscal_year": 2024},
            {"column": 6, "kind": "result", "role": "actual", "fiscal_year": 2024},
            {"column": 8, "kind": "carryover", "role": "carryover", "fiscal_year": 2025},
        ],
        "result": [
            {
                "row": 1,
                "label": "Steuern und ähnliche Abgaben",
                "sign": 1,
                "feeds": 10,
                "amounts": [1000, 1100, 1050, None],
            },
            {
                "row": 11,
                "label": "Personalaufwendungen",
                "sign": -1,
                "feeds": 17,
                "amounts": [800, 900, 850, 20],
            },
        ],
        "financial": [
            {
                "row": 1,
                "label": "Steuern und ähnliche Abgaben",
                "sign": 1,
                "feeds": 9,
                "amounts": [1000, 1100, 1040, None],
            },
        ],
        "checks": {
            "previous_year": {
                "prior_year": 2023,
                "prior_sha256": SYNTHETIC_SHA_B,
                "matches": True,
                "income_diff_cents": 0,
                "expenses_diff_cents": 0,
                "result_diff_cents": 0,
            },
            "plan_comparisons": [
                {
                    "plan_year": 2026,
                    "plan_sha256": SYNTHETIC_SHA_C,
                    "income_diff_eur": 0,
                    "expenses_diff_eur": -5,
                    "result_diff_eur": 5,
                },
            ],
        },
    }


def _valid_budget_with_accounts() -> dict[str, object]:
    return {
        "release": {
            "label": "2026-12-17.1",
            "released_at": "2026-12-17T12:00:00Z",
            "licence": "CC-BY-4.0",
        },
        "area": {"ars": SYNTHETIC_ARS, "name": "Testgemeinde"},
        "plans": [],
        "years": [
            {
                "fiscal_year": 2024,
                "status": "actual",
                "best": {
                    "plan_year": 2024,
                    "role": "plan",
                    "totals": {
                        "fiscal_year": 2024,
                        "role": "plan",
                        "income": 1000,
                        "expenses": 900,
                        "result": 100,
                    },
                },
                "planned": {
                    "plan_year": 2024,
                    "role": "plan",
                    "totals": {
                        "fiscal_year": 2024,
                        "role": "plan",
                        "income": 1000,
                        "expenses": 900,
                        "result": 100,
                    },
                },
                "accounts": {
                    "sha256": SYNTHETIC_SHA_A,
                    "totals": {
                        "fiscal_year": 2024,
                        "role": "actual",
                        "income": 1050,
                        "expenses": 850,
                        "result": 200,
                    },
                    "updated_plan": {
                        "fiscal_year": 2024,
                        "role": "plan",
                        "income": 1100,
                        "expenses": 900,
                        "result": 200,
                    },
                    "financial": {
                        "fiscal_year": 2024,
                        "role": "actual",
                        "operating_in": 1040,
                        "operating_out": 840,
                        "operating": 200,
                        "investing_in": 50,
                        "investing_out": 100,
                        "investing": -50,
                        "balance": 150,
                        "borrowing": 0,
                        "repayment": 25,
                    },
                },
            },
        ],
    }


def test_get_accounts_is_a_frozen_operation_and_validates_payload(
    haushalt_openapi_spec: Path,
) -> None:
    validator = load_contract_validator(haushalt_openapi_spec)
    assert "getAccounts" in validator.frozen_operations

    address = f"/v1/budget/{SYNTHETIC_ARS}/accounts/2024"
    payload = _valid_accounts_payload()
    validator.validate("getAccounts", address, payload)

    # Previous-year check may be null (e.g. earliest released accounts year).
    no_prev = copy.deepcopy(payload)
    checks = no_prev["checks"]
    assert isinstance(checks, dict)
    checks["previous_year"] = None
    checks["plan_comparisons"] = []
    validator.validate("getAccounts", address, no_prev)

    # Missing required property is rejected.
    missing = copy.deepcopy(payload)
    del missing["checks"]
    with pytest.raises(ContractValidationError):
        validator.validate("getAccounts", address, missing)

    # Extra property is rejected.
    extra = copy.deepcopy(payload)
    extra["unexpected"] = True
    with pytest.raises(ContractValidationError):
        validator.validate("getAccounts", address, extra)


def test_fiscal_year_accounts_is_optional_and_validates_summary_and_null(
    haushalt_openapi_spec: Path,
) -> None:
    validator = load_contract_validator(haushalt_openapi_spec)
    address = f"/v1/budget/{SYNTHETIC_ARS}"

    # With full AccountsSummary.
    payload = _valid_budget_with_accounts()
    validator.validate("getBudget", address, payload)

    # With financial: null (financial statement held back).
    no_fin = copy.deepcopy(payload)
    years = no_fin["years"]
    assert isinstance(years, list)
    assert isinstance(years[0], dict)
    assert isinstance(years[0]["accounts"], dict)
    years[0]["accounts"]["financial"] = None
    validator.validate("getBudget", address, no_fin)

    # With accounts: null.
    null_acc = copy.deepcopy(payload)
    years2 = null_acc["years"]
    assert isinstance(years2, list) and isinstance(years2[0], dict)
    years2[0]["accounts"] = None
    validator.validate("getBudget", address, null_acc)

    # Without accounts key (older frozen answers remain valid).
    legacy = copy.deepcopy(payload)
    years3 = legacy["years"]
    assert isinstance(years3, list) and isinstance(years3[0], dict)
    del years3[0]["accounts"]
    validator.validate("getBudget", address, legacy)

    # Malformed AccountsSummary (missing updated_plan) is rejected.
    bad = copy.deepcopy(payload)
    years4 = bad["years"]
    assert isinstance(years4, list) and isinstance(years4[0], dict)
    assert isinstance(years4[0]["accounts"], dict)
    del years4[0]["accounts"]["updated_plan"]
    with pytest.raises(ContractValidationError):
        validator.validate("getBudget", address, bad)
