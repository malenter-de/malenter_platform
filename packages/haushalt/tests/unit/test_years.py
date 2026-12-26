"""Unit tests for ``haushalt.years``, ``get_budget`` years, and freeze validation."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.answers import (
    AmountRow,
    DocumentRow,
    PublishedRelease,
    ReleaseRow,
    UnitRow,
    get_budget,
    get_plan,
)
from haushalt.freeze import (
    ContractValidationError,
    build_frozen_answers,
    freeze_release,
    load_contract_validator,
)
from haushalt.years import fiscal_years
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit


def _without_held_back_tables(value: Any) -> Any:
    """The answer as it was before later additive keys."""
    if isinstance(value, dict):
        is_kind = "feeds" in value and "row" in value
        return {
            k: _without_held_back_tables(v)
            for k, v in value.items()
            if k
            not in (
                "held_back_tables",
                "corrections",
                "is_whole_budget",
                "moved_to",
                "building_for",
                "block",
                "plain_de",
                "plain_en",
                "slug_de",
                "slug_en",
                "display_label",
                "label_truncated",
                "cash_effect",
                "cash_effect_code",
                "chart_source",
                "figure_kind",
                "parts_figure_kind",
                "unit_agreement_check",
                "item_kind",
                "account",
                "product",
                "source_line",
            )
            and not (is_kind and k == "total")
        }
    if isinstance(value, list):
        return [_without_held_back_tables(v) for v in value]
    return value


def _encode(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


# Exact SHA-256 digests of every frozen file produced from ``sample_release``
# before ``Budget.years`` was added (Requirement 2 byte-for-byte baseline).
_BASELINE_FROZEN_SHA256: dict[str, str] = {
    "v1/budget.json": "a278915a62f4a7897015e08b149f3ea5696b3a09e7aead242942898c1bcffafd",
    "v1/budget/999990000000.json": (
        "1f097736367d96cedd8d0210e50d6f6d73a2528050a712b780058c88020ca0b6"
    ),
    "v1/budget/999990000000/documents.json": (
        "d9e34599d72d9e6253ed5dfe5ff750c5b49488a2efa37ff308e001b09dbebe46"
    ),
    "v1/budget/999990000000/plans/2025.json": (
        "8118e808fcc59481eaa3a660eb827bb4e01a2d5bfce4aac8b3a0d66bd96b9b4a"
    ),
    "v1/budget/999990000000/plans/2025/lenses/department.json": (
        "d210b67e66baff123c0938776bada17005ab3d25416b32263ca84b9cbcdfe70c"
    ),
    "v1/budget/999990000000/plans/2025/lenses/task.json": (
        "18b91e2a6d3c929828b2391199788de3d453ab60a4327ae77b66d77d3d27e835"
    ),
    "v1/budget/999990000000/plans/2025/units/produktbudget-11110.json": (
        "c95a342d2bb0b04da67228b2feb7afec6bf827a1330bf4039a82a69c0a745a65"
    ),
    "v1/budget/999990000000/plans/2026.json": (
        "bc9575e0f4ed2456a21ce35bf928c9987310a187244072390e1b5cabbfd86b0b"
    ),
    "v1/budget/999990000000/plans/2026/lenses/department.json": (
        "3602a0bf134dcdf57fc7c94975b59d8d975f4a668fcfb8dadf3783c1627bfdfe"
    ),
    "v1/budget/999990000000/plans/2026/lenses/task.json": (
        "88722496fb0601f013d2827dec5ec0a2de3f2a23fbcd9156d522bfc85214fe09"
    ),
    "v1/budget/999990000000/plans/2026/units/budgetgruppe-100.json": (
        "c74733e92572210310c31fdb9dce19b5b931d9c61d966a4223ddedea84e2304c"
    ),
    "v1/budget/999990000000/plans/2026/units/budgetgruppe-500.json": (
        "5752bc253e7c8d1326975d44e7d1c8793f7ec20deee51e7fa155510468c8e25c"
    ),
    "v1/budget/999990000000/plans/2026/units/finanz-55199.json": (
        "bf8b3406464d310b153a4f318a4898b1cdd48a638f71fe3e7eb2aa5166c37ef3"
    ),
    "v1/budget/999990000000/plans/2026/units/produktbudget-11110.json": (
        "c09245d13e145687f1e5b919cda020c47b0392346e8beb584b12f41ed001fcc0"
    ),
    "v1/budget/999990000000/plans/2026/units/produktbudget-11120.json": (
        "0e84119277bd4f3a2e6597c5507e7328469667b33ac6566edd86f002f22890c7"
    ),
    "v1/budget/999990000000/plans/2026/units/produktbudget-12101.json": (
        "e11f5926909c4dab9c33f1a9920a151155edc9b105a0e8593c91e2f21af1f624"
    ),
    "v1/budget/999990000000/plans/2026/units/produktbudget-55101.json": (
        "3ec4d3918dd46bd66369b20b9aeb16ecc21b4749f60715734790614d8f453ebc"
    ),
    "v1/budget/999990000000/plans/2026/units/produktgruppe-111.json": (
        "5b6a9174ea8c6dd584fa0c9c8515b2c8ccad36ca837781f9b8d5b8acd0991491"
    ),
    "v1/budget/999990000000/plans/2026/units/sonderbudget-900.json": (
        "d0fe09e5761b0327a22ad14ffbe695260543aa79145e72a6d97783aa38197465"
    ),
}


def _fig(
    fy: int,
    role: str,
    income: int | None = 1000,
    expenses: int | None = 900,
    result: int | None = 100,
) -> dict[str, Any]:
    return {
        "fiscal_year": fy,
        "role": role,
        "income": income,
        "expenses": expenses,
        "result": result,
    }


def _standard_plan(plan_year: int) -> dict[str, Any]:
    """Build a synthetic plan summary with Y-2 actual, Y-1 previous_plan, Y plan, Y+1..Y+3 planning."""
    base = plan_year * 10
    return {
        "plan_year": plan_year,
        "totals": [
            _fig(plan_year - 2, "actual", base + 1, base + 2, -1),
            _fig(plan_year - 1, "previous_plan", base + 11, base + 12, -1),
            _fig(plan_year, "plan", base + 21, base + 22, -1),
            _fig(plan_year + 1, "planning", base + 31, base + 32, -1),
            _fig(plan_year + 2, "planning", base + 41, base + 42, -1),
            _fig(plan_year + 3, "planning", base + 51, base + 52, -1),
        ],
    }


def test_fiscal_years_year_with_actual_and_own_plan() -> None:
    """A year with both an actual result and its own plan picks actual as best and own plan as planned."""
    plan_2023 = {
        "plan_year": 2023,
        "totals": [_fig(2023, "plan", 500, 480, 20)],
    }
    plan_2025 = {
        "plan_year": 2025,
        "totals": [_fig(2023, "actual", 520, 490, 30)],
    }

    years = fiscal_years([plan_2025, plan_2023])
    assert years == [
        {
            "fiscal_year": 2023,
            "status": "actual",
            "figure_kind": "preliminary_result",
            "parts_figure_kind": "preliminary_result",
            "best": {
                "plan_year": 2025,
                "role": "actual",
                "figure_kind": "preliminary_result",
                "totals": {
                    **_fig(2023, "actual", 520, 490, 30),
                    "figure_kind": "preliminary_result",
                },
            },
            "planned": {
                "plan_year": 2023,
                "role": "plan",
                "figure_kind": "planned",
                "totals": {**_fig(2023, "plan", 500, 480, 20), "figure_kind": "planned"},
            },
            "accounts": None,
        }
    ]


def test_fiscal_years_previous_plan_when_own_plan_not_released() -> None:
    """When a year's own plan is missing, previous_plan supplies best (or planned under actual), newest wins."""
    # Case A: no actual result yet, two later plans repeat 2020 as previous_plan -> newer wins.
    plan_2021 = {
        "plan_year": 2021,
        "totals": [_fig(2020, "previous_plan", 200, 210, -10)],
    }
    plan_2022 = {
        "plan_year": 2022,
        "totals": [_fig(2020, "previous_plan", 205, 215, -10)],
    }
    years = fiscal_years([plan_2021, plan_2022])
    assert years == [
        {
            "fiscal_year": 2020,
            "status": "plan",
            "figure_kind": "planned",
            "parts_figure_kind": "planned",
            "best": {
                "plan_year": 2022,
                "role": "previous_plan",
                "figure_kind": "planned",
                "totals": {**_fig(2020, "previous_plan", 205, 215, -10), "figure_kind": "planned"},
            },
            "planned": {
                "plan_year": 2022,
                "role": "previous_plan",
                "figure_kind": "planned",
                "totals": {**_fig(2020, "previous_plan", 205, 215, -10), "figure_kind": "planned"},
            },
            "accounts": None,
        }
    ]
    assert years[0]["planned"] == years[0]["best"]
    assert years[0]["planned"] is not years[0]["best"]

    # Case B: actual exists in 2024, own plan 2022 is missing, 2023 repeats it as previous_plan.
    plan_2023 = {
        "plan_year": 2023,
        "totals": [_fig(2022, "previous_plan", 300, 310, -10)],
    }
    plan_2024 = {
        "plan_year": 2024,
        "totals": [_fig(2022, "actual", 330, 320, 10)],
    }
    years_b = fiscal_years([plan_2024, plan_2023])
    assert years_b == [
        {
            "fiscal_year": 2022,
            "status": "actual",
            "figure_kind": "preliminary_result",
            "parts_figure_kind": "preliminary_result",
            "best": {
                "plan_year": 2024,
                "role": "actual",
                "figure_kind": "preliminary_result",
                "totals": {
                    **_fig(2022, "actual", 330, 320, 10),
                    "figure_kind": "preliminary_result",
                },
            },
            "planned": {
                "plan_year": 2023,
                "role": "previous_plan",
                "figure_kind": "planned",
                "totals": {**_fig(2022, "previous_plan", 300, 310, -10), "figure_kind": "planned"},
            },
            "accounts": None,
        }
    ]


def test_fiscal_years_planning_only_has_null_planned_and_newest_plan_wins() -> None:
    """A year reached only by financial planning has status planning, newest plan wins, planned is null."""
    plan_2025 = {
        "plan_year": 2025,
        "totals": [_fig(2027, "planning", 700, 750, -50)],
    }
    plan_2026 = {
        "plan_year": 2026,
        "totals": [_fig(2027, "planning", 710, 740, -30)],
    }

    years = fiscal_years([plan_2025, plan_2026])
    assert years == [
        {
            "fiscal_year": 2027,
            "status": "planning",
            "figure_kind": "financial_planning",
            "parts_figure_kind": "financial_planning",
            "best": {
                "plan_year": 2026,
                "role": "planning",
                "figure_kind": "financial_planning",
                "totals": {
                    **_fig(2027, "planning", 710, 740, -30),
                    "figure_kind": "financial_planning",
                },
            },
            "planned": None,
            "accounts": None,
        }
    ]


def test_fiscal_years_two_plans_with_actual_result_newer_wins() -> None:
    """When two released plans both print an actual result for the same year, the newer plan wins."""
    plan_2024 = {
        "plan_year": 2024,
        "totals": [_fig(2022, "actual", 400, 390, 10)],
    }
    plan_2025 = {
        "plan_year": 2025,
        "totals": [_fig(2022, "actual", 405, 395, 10)],
    }

    # Test both input orders to prove order-independence.
    for ordering in ([plan_2024, plan_2025], [plan_2025, plan_2024]):
        years = fiscal_years(ordering)
        assert years == [
            {
                "fiscal_year": 2022,
                "status": "actual",
                "figure_kind": "preliminary_result",
                "parts_figure_kind": "preliminary_result",
                "best": {
                    "plan_year": 2025,
                    "role": "actual",
                    "figure_kind": "preliminary_result",
                    "totals": {
                        **_fig(2022, "actual", 405, 395, 10),
                        "figure_kind": "preliminary_result",
                    },
                },
                "planned": None,
                "accounts": None,
            }
        ]


def test_fiscal_years_ignores_commitment_columns() -> None:
    """Commitment columns (no fiscal year) are ignored whether minimal or full dicts."""
    plan_2026 = {
        "plan_year": 2026,
        "totals": [
            _fig(2026, "plan", 100, 90, 10),
            {"role": "commitment", "fiscal_year": None},
            {
                "fiscal_year": None,
                "role": "commitment",
                "income": None,
                "expenses": 5000,
                "result": None,
            },
        ],
    }

    years = fiscal_years([plan_2026])
    assert [entry["fiscal_year"] for entry in years] == [2026]
    assert years[0]["status"] == "plan"
    assert years[0]["best"]["role"] == "plan"


def test_fiscal_years_single_plan_area() -> None:
    """An area with a single released plan resolves actual, previous_plan, plan and planning."""
    plan_2026 = {
        "plan_year": 2026,
        "totals": [
            _fig(2024, "actual", 10, 8, 2),
            _fig(2025, "previous_plan", 20, 19, 1),
            _fig(2026, "plan", 30, 35, -5),
            _fig(2027, "planning", 40, 42, -2),
        ],
    }

    years = fiscal_years([plan_2026])
    assert [
        (
            y["fiscal_year"],
            y["status"],
            (y["best"]["plan_year"], y["best"]["role"]),
            None if y["planned"] is None else (y["planned"]["plan_year"], y["planned"]["role"]),
        )
        for y in years
    ] == [
        (2024, "actual", (2026, "actual"), None),
        (2025, "plan", (2026, "previous_plan"), (2026, "previous_plan")),
        (2026, "plan", (2026, "plan"), (2026, "plan")),
        (2027, "planning", (2026, "planning"), None),
    ]


def test_fiscal_years_five_plan_gap_scenario_matches_contract_order(
    haushalt_openapi_spec: Path,
) -> None:
    """Plans 2021 and 2023..2026 resolve fiscal years 2019..2029 in ascending order."""
    plans = [_standard_plan(year) for year in (2026, 2025, 2024, 2023, 2021)]
    years = fiscal_years(plans)

    # Shuffled input order produces the exact same output.
    assert years == fiscal_years([plans[4], plans[1], plans[3], plans[0], plans[2]])

    summary = [
        (
            y["fiscal_year"],
            y["status"],
            (y["best"]["plan_year"], y["best"]["role"]),
            None if y["planned"] is None else (y["planned"]["plan_year"], y["planned"]["role"]),
        )
        for y in years
    ]
    assert summary == [
        (2019, "actual", (2021, "actual"), None),
        (2020, "plan", (2021, "previous_plan"), (2021, "previous_plan")),
        (2021, "actual", (2023, "actual"), (2021, "plan")),
        (2022, "actual", (2024, "actual"), (2023, "previous_plan")),
        (2023, "actual", (2025, "actual"), (2023, "plan")),
        (2024, "actual", (2026, "actual"), (2024, "plan")),
        (2025, "plan", (2025, "plan"), (2025, "plan")),
        (2026, "plan", (2026, "plan"), (2026, "plan")),
        (2027, "planning", (2026, "planning"), None),
        (2028, "planning", (2026, "planning"), None),
        (2029, "planning", (2026, "planning"), None),
    ]

    expected_totals = {
        (plan["plan_year"], t["fiscal_year"], t["role"]): t
        for plan in plans
        for t in plan["totals"]
    }
    validator = load_contract_validator(haushalt_openapi_spec)
    for entry in years:
        fy = entry["fiscal_year"]
        best = entry["best"]
        assert {k: v for k, v in best["totals"].items() if k != "figure_kind"} == expected_totals[
            (best["plan_year"], fy, best["role"])
        ]
        if entry["planned"] is not None:
            planned = entry["planned"]
            assert {
                k: v for k, v in planned["totals"].items() if k != "figure_kind"
            } == expected_totals[(planned["plan_year"], fy, planned["role"])]
        validator.validate_component("FiscalYear", "/test/fiscal_years", entry)


def test_fiscal_years_empty_and_invalid_inputs() -> None:
    assert fiscal_years([]) == []
    assert fiscal_years([{"plan_year": 2026, "totals": []}]) == []

    with pytest.raises(ValueError, match="Unsupported"):
        fiscal_years([{"plan_year": 2026, "totals": [_fig(2026, "forecast")]}])

    with pytest.raises(ValueError, match="Duplicate plan_year"):
        fiscal_years(
            [
                {"plan_year": 2026, "totals": [_fig(2026, "plan")]},
                {"plan_year": 2026, "totals": [_fig(2026, "plan")]},
            ]
        )

    with pytest.raises(ValueError, match="Duplicate column"):
        fiscal_years(
            [
                {
                    "plan_year": 2026,
                    "totals": [_fig(2026, "plan", 1, 2, -1), _fig(2026, "plan", 3, 4, -1)],
                }
            ]
        )

    with pytest.raises(ValueError, match="fiscal_year"):
        fiscal_years([{"plan_year": 2026, "totals": [_fig(2025, "plan")]}])


def test_get_budget_carries_years_with_exact_plan_totals_and_no_shared_mutation(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """``get_budget`` returns ``years`` oldest first, matching ``get_plan`` totals without aliasing."""
    ars = sample_release.release.ars
    budget = get_budget(sample_release, ars)
    plan_2025 = get_plan(sample_release, ars, 2025)
    plan_2026 = get_plan(sample_release, ars, 2026)

    totals_by_plan_col: dict[tuple[int, int, str], dict[str, Any]] = {
        (2025, t["fiscal_year"], t["role"]): t for t in plan_2025["totals"]
    }
    totals_by_plan_col.update({(2026, t["fiscal_year"], t["role"]): t for t in plan_2026["totals"]})

    assert "years" in budget
    years = budget["years"]
    assert [
        (
            y["fiscal_year"],
            y["status"],
            (y["best"]["plan_year"], y["best"]["role"]),
            None if y["planned"] is None else (y["planned"]["plan_year"], y["planned"]["role"]),
        )
        for y in years
    ] == [
        (2023, "actual", (2025, "actual"), None),
        (2024, "actual", (2026, "actual"), (2025, "previous_plan")),
        (2025, "plan", (2025, "plan"), (2025, "plan")),
        (2026, "plan", (2026, "plan"), (2026, "plan")),
        (2027, "planning", (2026, "planning"), None),
    ]

    for entry in years:
        fy = entry["fiscal_year"]
        best = entry["best"]
        assert best["totals"] == totals_by_plan_col[(best["plan_year"], fy, best["role"])]
        if entry["planned"] is not None:
            planned = entry["planned"]
            assert (
                planned["totals"] == totals_by_plan_col[(planned["plan_year"], fy, planned["role"])]
            )

    # Mutating returned years does not affect plans or subsequent calls.
    snapshot = copy.deepcopy(budget)
    budget["years"][2]["best"]["totals"]["expenses"] = 999_999
    assert budget["years"][2]["planned"]["totals"]["expenses"] != 999_999
    assert budget["plans"] == snapshot["plans"]
    assert get_budget(sample_release, ars) == snapshot

    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getBudget", f"/v1/budget/{ars}", snapshot)


def test_get_budget_single_plan_release_validates(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """A release with only one plan populates ``years`` from that single plan and validates."""
    ars = sample_release.release.ars
    single_plan = replace(
        sample_release,
        documents=tuple(d for d in sample_release.documents if d.plan_year == 2026),
        units=tuple(u for u in sample_release.units if u.plan_year == 2026),
        amounts=tuple(a for a in sample_release.amounts if a.plan_year == 2026),
    )

    budget = get_budget(single_plan, ars)
    assert [
        (y["fiscal_year"], y["status"], y["best"]["plan_year"], y["best"]["role"])
        for y in budget["years"]
    ] == [
        (2024, "actual", 2026, "actual"),
        (2025, "plan", 2026, "previous_plan"),
        (2026, "plan", 2026, "plan"),
        (2027, "planning", 2026, "planning"),
    ]
    assert budget["years"][0]["planned"] is None
    assert budget["years"][1]["planned"] == budget["years"][1]["best"]
    assert budget["years"][2]["planned"] == budget["years"][2]["best"]
    assert budget["years"][3]["planned"] is None

    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getBudget", f"/v1/budget/{ars}", budget)


def test_freeze_leaves_every_other_answer_and_key_byte_for_byte_unchanged(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Requirement 2: every other frozen file and every other key of getBudget is byte-for-byte unchanged."""
    ars = sample_release.release.ars
    out_dir = tmp_path / "api"
    written = freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)

    actual_paths = {p.relative_to(out_dir).as_posix() for p in written}
    tax_overview_rel = f"v1/budget/{ars}/tax-overview.json"
    schedules_rel = f"v1/budget/{ars}/schedules.json"
    topics_rel = f"v1/budget/{ars}/topics.json"
    series_rel = f"v1/budget/{ars}/series.json"
    supplements_rel = f"v1/budget/{ars}/supplements.json"
    caveats_rel = f"v1/budget/{ars}/caveats.json"
    income_rels = {f"v1/budget/{ars}/income/{y}.json" for y in (2023, 2024, 2025, 2026, 2027)}
    series_year_rels = {
        f"v1/budget/{ars}/{kind}/{y}.json"
        for kind in ("comparisons", "flow", "investments")
        for y in (2023, 2024, 2025, 2026)
    }
    additive_rels = (
        {tax_overview_rel, schedules_rel, topics_rel, series_rel, supplements_rel, caveats_rel}
        | income_rels
        | series_year_rels
    )
    assert actual_paths == set(_BASELINE_FROZEN_SHA256) | additive_rels

    budget_rel = f"v1/budget/{ars}.json"
    for path in written:
        rel = path.relative_to(out_dir).as_posix()
        if rel in additive_rels:
            continue
        # Documents later gained held_back_tables; every other key must still match.
        raw_bytes = _encode(_without_held_back_tables(json.loads(path.read_bytes())))
        if rel == budget_rel:
            parsed = json.loads(raw_bytes.decode("utf-8"))
            assert "years" in parsed
            assert len(parsed["years"]) == 5
            without_years = {k: v for k, v in parsed.items() if k != "years"}
            re_encoded = (
                json.dumps(without_years, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
            ).encode("utf-8")
            assert hashlib.sha256(re_encoded).hexdigest() == _BASELINE_FROZEN_SHA256[rel]
        elif "/lenses/" in rel:
            # Lenses later gained Node.financial and Node.financial_kinds; every other key
            # must still match the original pre-years baseline byte for byte.
            parsed = json.loads(raw_bytes.decode("utf-8"))
            without_financial = {
                **parsed,
                "nodes": [
                    {k: v for k, v in node.items() if k not in ("financial", "financial_kinds")}
                    for node in parsed["nodes"]
                ],
            }
            re_encoded = (
                json.dumps(without_financial, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
            ).encode("utf-8")
            assert hashlib.sha256(re_encoded).hexdigest() == _BASELINE_FROZEN_SHA256[rel]
        else:
            assert hashlib.sha256(raw_bytes).hexdigest() == _BASELINE_FROZEN_SHA256[rel], (
                f"Frozen file {rel} changed bytes"
            )


def test_contract_validation_and_freeze_fail_when_years_breaks_schema(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Requirement 4: invalid ``years`` payloads fail contract validation and abort ``freeze_release``."""
    ars = sample_release.release.ars
    address = f"/v1/budget/{ars}"
    validator = load_contract_validator(haushalt_openapi_spec)
    valid_budget = get_budget(sample_release, ars)

    # 1. Invalid status enum (e.g. a role value that is not a valid status).
    bad_status = copy.deepcopy(valid_budget)
    bad_status["years"][0]["status"] = "previous_plan"
    with pytest.raises(ContractValidationError) as exc_status:
        validator.validate("getBudget", address, bad_status)
    assert exc_status.value.address == address
    assert "years[0].status" in exc_status.value.fault

    # 2. Missing required field ``planned``.
    missing_planned = copy.deepcopy(valid_budget)
    del missing_planned["years"][0]["planned"]
    with pytest.raises(ContractValidationError) as exc_missing:
        validator.validate("getBudget", address, missing_planned)
    assert "planned" in exc_missing.value.fault

    # 3. Extra property on YearSource (additionalProperties: false).
    extra_source_prop = copy.deepcopy(valid_budget)
    extra_source_prop["years"][0]["best"]["extra"] = 1
    with pytest.raises(ContractValidationError) as exc_extra:
        validator.validate("getBudget", address, extra_source_prop)
    assert "extra" in exc_extra.value.fault

    # 4. Invalid YearSource.totals (missing required key).
    bad_totals = copy.deepcopy(valid_budget)
    del bad_totals["years"][0]["best"]["totals"]["income"]
    with pytest.raises(ContractValidationError) as exc_totals:
        validator.validate("getBudget", address, bad_totals)
    assert "income" in exc_totals.value.fault

    # 5. freeze_release aborts and writes nothing when get_budget produces broken years.
    from haushalt import freeze as freeze_mod

    monkeypatch.setattr(freeze_mod, "get_budget", lambda _data, _ars: bad_status)
    out_dir = tmp_path / "should_not_exist"
    with pytest.raises(ContractValidationError) as exc_freeze:
        freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)
    assert exc_freeze.value.address == address
    assert not out_dir.exists()


def test_get_budget_handles_plan_with_null_total_cells_and_commitment_column(
    haushalt_openapi_spec: Path,
) -> None:
    """A plan with a commitment column and blank total cells still produces valid ``years``."""
    ars = "999990000000"
    sha = "c" * 64
    release = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-17.4",
            released_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Haushaltsplan 2026",
                official_url="https://example.invalid/plan_2026.pdf",
                sha256=sha,
                pages=2,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=1,
                held_back=0,
            ),
        ),
        units=(
            UnitRow(
                2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt A", None
            ),
        ),
        amounts=(
            AmountRow(
                ars=ars,
                plan_year=2026,
                statement="result",
                unit_slug="produktbudget-11110",
                part=1,
                position=1,
                row_no=18,
                item_no=None,
                breakdown=None,
                is_total=True,
                account_groups=(),
                label="Summe der Aufwendungen",
                column_no=3,
                kind="plan",
                fiscal_year=2026,
                amount_eur=250,
                check_status="exact",
                document_sha256=sha,
                page=1,
            ),
            AmountRow(
                ars=ars,
                plan_year=2026,
                statement="result",
                unit_slug="produktbudget-11110",
                part=1,
                position=1,
                row_no=18,
                item_no=None,
                breakdown=None,
                is_total=True,
                account_groups=(),
                label="Summe der Aufwendungen",
                column_no=5,
                kind="commitment",
                fiscal_year=None,
                amount_eur=900,
                check_status="exact",
                document_sha256=sha,
                page=1,
            ),
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    budget = get_budget(release, ars)
    assert budget["years"] == [
        {
            "fiscal_year": 2026,
            "status": "plan",
            "figure_kind": "planned",
            "parts_figure_kind": "planned",
            "best": {
                "plan_year": 2026,
                "role": "plan",
                "figure_kind": "planned",
                "totals": {
                    "fiscal_year": 2026,
                    "role": "plan",
                    "figure_kind": "planned",
                    "income": None,
                    "expenses": 250,
                    "result": None,
                },
            },
            "planned": {
                "plan_year": 2026,
                "role": "plan",
                "figure_kind": "planned",
                "totals": {
                    "fiscal_year": 2026,
                    "role": "plan",
                    "figure_kind": "planned",
                    "income": None,
                    "expenses": 250,
                    "result": None,
                },
            },
            "accounts": None,
        }
    ]
    from dataclasses import replace

    from haushalt.answers import compute_lens_unit_checks
    from haushalt.caveats import compute_caveat_checks
    from haushalt.income import compute_income_checks
    from haushalt.schedules import reconcile_schedules
    from haushalt.series import (
        compute_flow_checks,
        compute_investment_checks,
        compute_result_checks,
    )
    from haushalt.statement_checks import (
        compute_accounts_column_checks,
        compute_cash_checks,
    )
    from haushalt.supplements_api import compute_supplement_checks

    validator = load_contract_validator(haushalt_openapi_spec)
    checked = replace(
        release,
        income_checks=compute_income_checks(release),
        flow_checks=compute_flow_checks(release),
        investment_checks=compute_investment_checks(release),
        result_checks=compute_result_checks(release),
        supplement_checks=compute_supplement_checks(release),
        caveat_checks=compute_caveat_checks(release),
        lens_unit_checks=compute_lens_unit_checks(release),
        cash_checks=compute_cash_checks(release),
        accounts_column_checks=compute_accounts_column_checks(release),
        schedule_checks=reconcile_schedules((), profile=release.profile).checks,
    )
    for op_id, addr, payload in build_frozen_answers(checked):
        validator.validate(op_id, addr, payload)


def test_fiscal_years_newer_plan_wins_over_supplemented_older_plan_planning_columns() -> None:
    """Plan 2026 beats Plan 2025's supplemented planning columns for 2026, 2027, and 2028."""
    plan_2025_supplemented = {
        "plan_year": 2025,
        "supplements": [{"number": 1}],
        "totals": [
            _fig(2025, "plan", 29_664_150, 31_354_100, -2_137_350),
            {
                **_fig(2026, "planning", 29_000_000, 31_000_000, -2_000_000),
                "replaced": {
                    "supplement": 1,
                    "income": 29_000_000,
                    "expenses": 30_500_000,
                    "result": -1_500_000,
                },
            },
            {
                **_fig(2027, "planning", 29_500_000, 31_500_000, -2_000_000),
                "replaced": {
                    "supplement": 1,
                    "income": 29_500_000,
                    "expenses": 30_800_000,
                    "result": -1_300_000,
                },
            },
            _fig(2028, "planning", 30_000_000, 31_200_000, -1_200_000),
        ],
    }
    plan_2026 = {
        "plan_year": 2026,
        "totals": [
            _fig(2025, "previous_plan", 29_664_150, 31_354_100, -2_137_350),
            _fig(2026, "plan", 31_377_100, 31_846_100, -978_900),
            _fig(2027, "planning", 31_500_000, 32_100_000, -600_000),
            _fig(2028, "planning", 32_000_000, 32_400_000, -400_000),
        ],
    }

    for ordering in ([plan_2025_supplemented, plan_2026], [plan_2026, plan_2025_supplemented]):
        by_year = {entry["fiscal_year"]: entry for entry in fiscal_years(ordering)}
        assert by_year[2025]["best"]["plan_year"] == 2025
        assert by_year[2025]["best"]["supplement"] == 1
        assert by_year[2026]["best"]["plan_year"] == 2026
        assert by_year[2026]["best"]["role"] == "plan"
        assert by_year[2026]["best"]["totals"]["expenses"] == 31_846_100
        assert by_year[2027]["best"]["plan_year"] == 2026
        assert by_year[2027]["best"]["role"] == "planning"
        assert by_year[2027]["best"]["totals"]["expenses"] == 32_100_000
        assert by_year[2028]["best"]["plan_year"] == 2026
        assert by_year[2028]["best"]["role"] == "planning"
        assert by_year[2028]["best"]["totals"]["expenses"] == 32_400_000
