"""When a supplement's preliminary report may stand in for the accounts the supplement drops.

Shared by :mod:`haushalt.income` and :mod:`haushalt.topics` via
:func:`haushalt.income.resolve_tax_overview_row_fallback`.
"""

from __future__ import annotations

from typing import Any

import pytest

from haushalt.income import _extract_unit_block_accounts
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit

SLUGS = {1: "taxes", 2: "transfers"}


def _obs(
    amount: int, *, supp: int = 1, py: int = 2026, others: tuple[dict[str, Any], ...] = ()
) -> dict[str, Any]:
    return {
        "fiscal_year": 2026,
        "amount_eur": amount,
        "kind": "plan",
        "precision_eur": 1000,
        "source_kind": "supplementary_budget",
        "source_plan_year": py,
        "supplement": supp,
        "document_sha256": str(supp) * 64,
        "page": 12,
        "footnote": None,
        "others": list(others),
    }


def _run(
    row: int,
    printed: int,
    original: int,
    items: list[tuple[str, int]],
    overview: list[tuple[str | None, dict[str, Any]]],
    *,
    row_supp: int,
) -> Any:
    def rep(v: int) -> dict[str, int]:
        return {"amount_eur": v, "supplement": row_supp, "page": 95}

    meta = {"row": row, "block": "ordinary_income", "slug_en": SLUGS[row], "page": 64}
    lines = [
        {**meta, "item": None, "label": "Zeile", "amounts": [printed], "replaced": [rep(original)]}
    ]
    lines += [
        {**meta, "item": a, "breakdown": True, "label": a, "amounts": [None], "replaced": [rep(v)]}
        for a, v in items
    ]
    unit = {"slug": "u", "code": "6.1.1.00", "name": "U"}
    detail = {
        "unit": unit,
        "tables": [
            {
                "statement": "result",
                "detailed": True,
                "lines": lines,
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
            }
        ],
    }
    tov = {
        "lines": [
            {"total": False, "budget_row": row, "account": a, "label_de": "x", "values": [o]}
            for a, o in overview
        ]
    }
    return _extract_unit_block_accounts(
        units=[{"id": "u", "unit": unit, "code": "6.1.1.00", "label": "U"}],
        details_by_slug={"u": detail},
        target_block="ordinary_income",
        target_slug_en=SLUGS[row],
        fiscal_year=2026,
        role="plan",
        plan_year=2026,
        tax_overview=tov,
        profile=SCHLESWIG_HOLSTEIN,
    )


def test_overtaken_supplement_refused_full_row() -> None:
    r = _run(
        1,
        3_120_400,
        3_120_000,
        [("4012000", 1_470_000), ("4013000", 1_650_000)],
        [("4012000", _obs(1_470_000)), ("4013000", _obs(1_650_000))],
        row_supp=2,
    )
    assert r.breakdown_source == "row_fallback" and r.tax_overview_source is None


def test_overtaken_supplement_refused_partial_row() -> None:
    r = _run(
        2,
        4_200_000,
        3_573_600,
        [("4111000", 3_059_000), ("4140000", 514_600)],
        [("4111000", _obs(3_059_000)), (None, _obs(744_000))],
        row_supp=2,
    )
    assert r.breakdown_source == "row_fallback" and r.tax_overview_source is None


def test_observation_of_a_later_plan_year_is_not_used() -> None:
    r = _run(
        1,
        1_650_000,
        1_500_000,
        [("4013000", 1_500_000)],
        [("4013000", _obs(1_649_000, py=2027, others=[_obs(1_650_000)]))],
        row_supp=1,
    )
    assert r.tax_overview_source is not None
    assert r.tax_overview_source["source_plan_year"] == 2026
    assert r.tax_overview_source["unit_slugs"] == ["u"]
    assert [a["amount_eur"] for a in r.accounts] == [1_650_000]


def test_account_the_unit_does_not_print_is_not_added() -> None:
    r = _run(
        2,
        3_573_600,
        3_000_000,
        [("4111000", 3_000_000)],
        [("4111000", _obs(3_059_000)), ("4199000", _obs(100_000)), (None, _obs(744_000))],
        row_supp=1,
    )
    assert [a["item"] for a in r.accounts] == ["4111000", ""]
    assert r.accounts[1]["amount_eur"] == 514_600


def test_overview_of_another_plan_year_without_fallback_is_refused() -> None:
    """L1: overview from another plan year (earlier or later) with no matching year is refused."""
    for wrong_py in (2025, 2027):
        r = _run(
            1,
            1_650_000,
            1_500_000,
            [("4013000", 1_500_000)],
            [("4013000", _obs(1_650_000, py=wrong_py))],
            row_supp=1,
        )
        assert r.breakdown_source == "row_fallback"
        assert r.tax_overview_source is None


def test_full_row_sum_outside_rounding_is_refused() -> None:
    """L1: full-row overview whose sum differs from printed row beyond N * precision is refused."""
    r = _run(
        1,
        3_125_000,
        3_120_000,
        [("4012000", 1_470_000), ("4013000", 1_650_000)],
        [("4012000", _obs(1_470_000)), ("4013000", _obs(1_650_000))],
        row_supp=1,
    )
    assert r.breakdown_source == "row_fallback"
    assert r.tax_overview_source is None


def test_partial_row_requires_non_zero_catch_all_line() -> None:
    """L1: partial-row acceptance requires an unmapped non-zero catch-all line (account=None)."""
    # Missing catch-all line completely: refused.
    r_missing = _run(
        2,
        3_573_600,
        3_573_600,
        [("4111000", 3_059_000), ("4140000", 514_600)],
        [("4111000", _obs(3_059_000))],
        row_supp=1,
    )
    assert r_missing.breakdown_source == "row_fallback"
    assert r_missing.tax_overview_source is None

    # Catch-all line present but 0 EUR: refused.
    r_zero = _run(
        2,
        3_573_600,
        3_573_600,
        [("4111000", 3_059_000), ("4140000", 514_600)],
        [("4111000", _obs(3_059_000)), (None, _obs(0))],
        row_supp=1,
    )
    assert r_zero.breakdown_source == "row_fallback"
    assert r_zero.tax_overview_source is None


def test_partial_row_accounts_above_row_total_is_refused() -> None:
    """L1: partial-row overview whose matched accounts exceed printed row beyond rounding is refused."""
    r = _run(
        2,
        3_000_000,
        3_000_000,
        [("4111000", 2_500_000), ("4140000", 500_000)],
        [("4111000", _obs(3_005_000)), (None, _obs(744_000))],
        row_supp=1,
    )
    assert r.breakdown_source == "row_fallback"
    assert r.tax_overview_source is None


def test_full_row_known_accounts_includes_zero_amount_cut_accounts() -> None:
    """L1: accepted overview carries known_accounts (including 0 EUR cuts) so portal needs no copy."""
    r = _run(
        1,
        1_650_000,
        1_700_000,
        [("4013000", 1_650_000), ("4034000", 50_000)],
        [("4013000", _obs(1_650_000)), ("4034000", _obs(0))],
        row_supp=1,
    )
    assert r.breakdown_source == "tax_overview"
    assert r.tax_overview_source is not None
    known = {a["item"]: a["amount_eur"] for a in r.tax_overview_source["known_accounts"]}
    assert known == {"4013000": 1_650_000, "4034000": 0}
