"""Unit tests for cross-year series, comparisons, money flow, and investments answers."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.answers import (
    AmountRow,
    CorrectionRow,
    DocumentRow,
    FlowCheckRow,
    InvestmentCheckRow,
    ProblemError,
    PublishedRelease,
    ReleaseRow,
    ResultCheckRow,
    UnitRow,
    get_comparisons,
    get_flow,
    get_investments,
    get_series,
)
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.income import compute_income_checks
from haushalt.series import (
    available_navigable_years,
    compute_flow_checks,
    compute_investment_checks,
    compute_result_checks,
)
from haushalt.supplements_api import compute_supplement_checks
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit


def _with_all_checks(rel: PublishedRelease) -> PublishedRelease:
    from haushalt.caveats import compute_caveat_checks

    return replace(
        rel,
        income_checks=compute_income_checks(rel),
        flow_checks=compute_flow_checks(rel),
        investment_checks=compute_investment_checks(rel),
        result_checks=compute_result_checks(rel),
        supplement_checks=compute_supplement_checks(rel),
        caveat_checks=compute_caveat_checks(rel),
    )


def _accounts_release(sample_release: PublishedRelease) -> PublishedRelease:
    """Extend ``sample_release`` with 2024 and 2025 annual accounts (2025 financial held back)."""
    from .test_accounts import _release_with_accounts

    return _release_with_accounts(sample_release)


def _build_gap_and_break_release() -> PublishedRelease:
    """Build a multi-plan release with a year gap, zeroed node, and moved/building links."""
    ars = "999990000001"
    fetched = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    sha_2022 = "1" * 64
    sha_2026 = "2" * 64

    docs = (
        DocumentRow(
            plan_year=2026,
            kind="budget_plan",
            title="Haushaltsplan 2026",
            official_url="https://example.invalid/plan-2026.pdf",
            sha256=sha_2026,
            pages=10,
            fetched_at=fetched,
            tables=4,
            held_back=0,
        ),
        DocumentRow(
            plan_year=2022,
            kind="budget_plan",
            title="Haushaltsplan 2022",
            official_url="https://example.invalid/plan-2022.pdf",
            sha256=sha_2022,
            pages=10,
            fetched_at=fetched,
            tables=2,
            held_back=0,
        ),
    )

    units = (
        # 2022 has area 1 (group 1.1.1) and area 2 (group 2.1.1), which drops to 0 in 2026.
        UnitRow(
            2022,
            "pb-11101",
            "Produktbudget",
            "11101",
            "1.1.1.01",
            "Verwaltung",
            None,
            moved_to_year=2026,
            moved_to_key="11102",
        ),
        UnitRow(2022, "pb-21101", "Produktbudget", "21101", "2.1.1.01", "Schulen", None),
        # 2026 has area 1 (group 1.1.1 + building_for link), area 2 is absent.
        UnitRow(2026, "pb-11102", "Produktbudget", "11102", "1.1.1.02", "Verwaltung neu", None),
        UnitRow(
            2026,
            "pb-11190",
            "Produktbudget",
            "11190",
            "1.1.1.90",
            "Rathaus",
            None,
            building_for_slug="pb-11102",
        ),
    )

    def _res(
        plan_year: int,
        sha: str,
        slug: str,
        col_vals: list[tuple[int, str, int, int, int]],
    ) -> list[AmountRow]:
        out: list[AmountRow] = []
        for col_no, kind, fy, inc, exp in col_vals:
            for pos, (row_no, is_total, label, amt) in enumerate(
                (
                    (1, False, "Steuern", inc),
                    (10, True, "Erträge", inc),
                    (11, False, "Personalaufwendungen", exp),
                    (18, True, "Aufwendungen", exp),
                    (26, True, "Jahresergebnis", inc - exp),
                ),
                start=1,
            ):
                out.append(
                    AmountRow(
                        ars=ars,
                        plan_year=plan_year,
                        statement="result",
                        unit_slug=slug,
                        part=1,
                        position=pos,
                        row_no=row_no,
                        item_no=None,
                        breakdown=None,
                        is_total=is_total,
                        account_groups=(),
                        label=label,
                        column_no=col_no,
                        kind=kind,
                        fiscal_year=fy,
                        amount_eur=amt,
                        check_status="exact",
                        document_sha256=sha,
                        page=1,
                    )
                )
        return out

    amounts = (
        *_res(2022, sha_2022, "pb-11101", [(1, "plan", 2022, 1000, 800)]),
        *_res(2022, sha_2022, "pb-21101", [(1, "plan", 2022, 500, 400)]),
        *_res(
            2026,
            sha_2026,
            "pb-11102",
            [
                (1, "result", 2024, 1100, 900),
                (2, "plan", 2025, 1150, 950),
                (3, "plan", 2026, 1200, 1000),
                (4, "plan", 2027, 1250, 1050),
            ],
        ),
        *_res(
            2026,
            sha_2026,
            "pb-11190",
            [
                (1, "result", 2024, 100, 200),
                (2, "plan", 2025, 100, 200),
                (3, "plan", 2026, 100, 200),
                (4, "plan", 2027, 100, 200),
            ],
        ),
    )

    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-24.1",
            released_at=fetched,
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterdorf",
        ),
        documents=docs,
        units=units,
        amounts=amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    return _with_all_checks(rel)


def test_get_series_tracks_nodes_gaps_breaks_and_unit_links(
    haushalt_openapi_spec: Path,
) -> None:
    """getSeries reports cross-year rows, gaps, breaks, newest-year absence, and unit links."""
    rel = _build_gap_and_break_release()
    ars = rel.release.ars
    series = get_series(rel, ars)

    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getSeries", f"/v1/budget/{ars}/series", series)

    by_id = {n["id"]: n for n in series["nodes"]}
    assert "root" in by_id
    assert "area-1" in by_id
    assert "area-2" in by_id

    # Root has a calendar gap at 2023 between plan 2022 and actual 2024.
    root = by_id["root"]
    assert root["gap_years"] == [2023]
    assert [r["fiscal_year"] for r in root["years"]] == [2022, 2024, 2025, 2026, 2027]
    assert root["has_any_planning"] is True
    assert [(p["fiscal_year"], p["result_eur"]) for p in root["planning_trajectory"]] == [
        (2026, 100),
        (2027, 100),
    ]
    assert any(b["kind"] == "gap" and b["fiscal_year"] == 2023 for b in root["breaks"])

    # Area 2 exists in 2022 only -> newest_year_status reports missing_from (last shown 2022, absent from 2024).
    area2 = by_id["area-2"]
    assert area2["newest_year_status"] is not None
    assert area2["newest_year_status"]["kind"] == "missing_from"
    assert area2["newest_year_status"]["last_year"] == 2022
    assert area2["newest_year_status"]["from_year"] == 2024
    assert area2["newest_year_status"]["fiscal_year"] == 2026

    # Explicit unit links capture both moved_to (with resolved target name) and building_for.
    link_tuples = {
        (lk["kind"], lk["from_unit_slug"], lk["to_unit_slug"], lk["to_key"], lk["to_unit_name"])
        for lk in series["unit_links"]
    }
    assert ("moved_to", "pb-11101", "pb-11102", "11102", "Verwaltung neu") in link_tuples
    assert ("building_for", "pb-11190", "pb-11102", None, "Verwaltung neu") in link_tuples


def test_get_series_root_uses_annual_accounts_for_actuals(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Annual accounts take precedence over plan columns on root while leaving areas/groups untouched."""
    combined = _accounts_release(sample_release)
    ars = combined.release.ars
    series = get_series(combined, ars)

    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getSeries", f"/v1/budget/{ars}/series", series)

    by_id = {n["id"]: n for n in series["nodes"]}
    root_rows = {r["fiscal_year"]: r for r in by_id["root"]["years"]}
    assert root_rows[2024]["actual"]["source_kind"] == "accounts"
    assert root_rows[2024]["actual"]["expenses_eur"] == 850
    assert root_rows[2024]["status"] == "actual"
    assert root_rows[2025]["actual"]["source_kind"] == "accounts"
    assert root_rows[2025]["status"] == "actual"

    # Area 1 does not come from annual accounts.
    area1_rows = {r["fiscal_year"]: r for r in by_id["area-1"]["years"]}
    assert area1_rows[2025]["planned"]["source_kind"] == "plan"


def test_get_comparisons_handles_same_plan_cross_plan_accounts_and_unlinked(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """getComparisons resolves ownCol, cross-plan nodes, units (not_linked), and accounts views."""
    combined = _accounts_release(sample_release)
    ars = combined.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    for fy in available_navigable_years(combined, ars):
        comp = get_comparisons(combined, ars, fy)
        validator.validate("getComparisons", f"/v1/budget/{ars}/comparisons/{fy}", comp)

    # 2025 has both annual accounts (default) and adopted plan (planned view).
    comp_2025 = get_comparisons(combined, ars, 2025)
    assert comp_2025["default"]["parts_basis"] == "plan"
    assert comp_2025["planned"] is not None

    # On 2025 default (accounts), root compares actual 2025 vs plan 2025 and vs actual 2024.
    root_2025 = next(
        n for n in comp_2025["default"]["lenses"]["task"]["nodes"] if n["id"] == "root"
    )
    assert root_2025["current_basis"] == "actual"
    assert root_2025["same_year_other_basis"]["comparable"] is True
    assert root_2025["prev_year"]["comparable"] is True
    assert root_2025["prev_year"]["source_kind"] == "accounts"
    assert root_2025["prev_year"]["same_basis"] is True

    # On 2026 plan, unit nodes compare via ownCol (same plan).
    comp_2026 = get_comparisons(combined, ars, 2026)
    assert comp_2026["planned"] is None
    unit_2026 = next(
        n
        for n in comp_2026["default"]["lenses"]["task"]["nodes"]
        if n["id"] == "produktbudget-11110"
    )
    assert unit_2026["prev_year"]["comparable"] is True
    assert unit_2026["prev_year"]["from_own_plan"] is True
    assert unit_2026["prev_year"]["same_basis"] is True

    # Unknown year raises 404 ProblemError.
    with pytest.raises(ProblemError) as exc_info:
        get_comparisons(combined, ars, 1999)
    assert exc_info.value.status == 404


def test_get_flow_and_stored_checks_for_plan_and_accounts(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """getFlow returns streams with stored release checks and aborts when checks are missing."""
    combined = _accounts_release(sample_release)
    ars = combined.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    # Plan year 2026: exact euro check passes.
    flow_2026 = get_flow(combined, ars, 2026, require_stored_checks=True)
    validator.validate("getFlow", f"/v1/budget/{ars}/flow/2026", flow_2026)
    assert flow_2026["default"]["available"] is True
    assert flow_2026["default"]["check"]["status"] == "ok"
    assert flow_2026["default"]["check"]["income_gap_eur"] == 0
    assert flow_2026["default"]["check"]["expenses_gap_eur"] == 0
    assert flow_2026["planned"] is None

    # Accounts year 2025: default is accounts (with rounding tolerance), planned is plan 2025.
    flow_2025 = get_flow(combined, ars, 2025, require_stored_checks=True)
    validator.validate("getFlow", f"/v1/budget/{ars}/flow/2025", flow_2025)
    assert flow_2025["default"]["source_kind"] == "accounts"
    assert flow_2025["default"]["available"] is True
    assert flow_2025["default"]["check"]["status"] == "ok"
    assert flow_2025["planned"] is not None
    assert flow_2025["planned"]["source_kind"] == "plan"

    # Stored check mismatch overrides availability to False so portal hides broken diagrams.
    bad_flow_check = FlowCheckRow(
        ars=ars,
        fiscal_year=2026,
        view_basis="default",
        source_kind="plan",
        source_plan_year=2026,
        column_role="plan",
        status="mismatch",
        root_income_eur=1550,
        income_sum_eur=1500,
        income_gap_eur=50,
        income_tolerance_eur=0,
        root_expenses_eur=1670,
        expenses_sum_eur=1670,
        expenses_gap_eur=0,
        expenses_tolerance_eur=0,
    )
    rel_mismatch = replace(
        combined,
        flow_checks=tuple(
            bad_flow_check if (c.fiscal_year == 2026 and c.view_basis == "default") else c
            for c in combined.flow_checks
        ),
    )
    flow_bad = get_flow(rel_mismatch, ars, 2026, require_stored_checks=True)
    validator.validate("getFlow", f"/v1/budget/{ars}/flow/2026", flow_bad)
    assert flow_bad["default"]["available"] is False
    assert flow_bad["default"]["check"]["status"] == "mismatch"
    assert flow_bad["default"]["check"]["income_gap_eur"] == 50

    # Missing stored check aborts get_flow(require_stored_checks=True) with re-release sentence.
    rel_missing = replace(combined, flow_checks=())
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        get_flow(rel_missing, ars, 2026, require_stored_checks=True)


def test_get_investments_and_stored_checks_cover_all_statuses_and_missing_abort(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """getInvestments surfaces stored investment check statuses and aborts freeze when missing."""
    combined = _accounts_release(sample_release)
    ars = combined.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    # 2024 accounts has financial statement -> accounts view + planned view.
    inv_2024 = get_investments(combined, ars, 2024, require_stored_checks=True)
    validator.validate("getInvestments", f"/v1/budget/{ars}/investments/2024", inv_2024)
    assert inv_2024["default"]["source_kind"] == "accounts"
    assert inv_2024["default"]["figures"] is not None
    assert inv_2024["default"]["figures"]["investing_out"] == 130

    # 2025 accounts has financial statement held back -> source_kind is accounts_held_back.
    inv_2025 = get_investments(combined, ars, 2025, require_stored_checks=True)
    validator.validate("getInvestments", f"/v1/budget/{ars}/investments/2025", inv_2025)
    assert inv_2025["default"]["source_kind"] == "accounts_held_back"
    assert inv_2025["default"]["check"]["status"] == "unverified"
    assert inv_2025["default"]["figures"] is None
    assert inv_2025["planned"] is not None

    # 2026 plan validates and exposes check row (sample_release has no investing_out rows -> unverified).
    inv_2026 = get_investments(combined, ars, 2026, require_stored_checks=True)
    validator.validate("getInvestments", f"/v1/budget/{ars}/investments/2026", inv_2026)
    assert inv_2026["default"]["check"]["status"] == "unverified"

    # Simulate an exceeds_root stored check row (signed gap_eur = root_total_eur - units_sum_eur = -200).
    exceeds_row = InvestmentCheckRow(
        ars=ars,
        fiscal_year=2026,
        view_basis="default",
        source_kind="plan",
        source_plan_year=2026,
        column_role="plan",
        is_accounts_fallback=False,
        status="exceeds_root",
        units_sum_eur=1200,
        root_total_eur=1000,
        undistributed_eur=None,
        gap_eur=-200,
        unit_count=1,
    )
    rel_exceeds = replace(
        combined,
        investment_checks=tuple(
            exceeds_row if (c.fiscal_year == 2026 and c.view_basis == "default") else c
            for c in combined.investment_checks
        ),
    )
    inv_exceeds = get_investments(rel_exceeds, ars, 2026, require_stored_checks=True)
    validator.validate("getInvestments", f"/v1/budget/{ars}/investments/2026", inv_exceeds)
    assert inv_exceeds["default"]["check"]["status"] == "exceeds_root"
    assert inv_exceeds["default"]["check"]["undistributed_eur"] is None
    assert inv_exceeds["default"]["check"]["gap_eur"] == -200

    # Missing stored investment check aborts freeze_release before writing anything.
    rel_missing_inv = replace(combined, investment_checks=())
    out_dir = tmp_path / "should_not_exist"
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        freeze_release(rel_missing_inv, out_dir, spec_path=haushalt_openapi_spec)
    assert not out_dir.exists()


def test_get_investments_computes_exact_and_undistributed_from_financial_release(
    haushalt_openapi_spec: Path,
) -> None:
    """Investment check distinguishes exact leaf match vs undistributed root remainder."""
    from .test_financial import _build_financial_release

    rel = _with_all_checks(_build_financial_release())
    ars = rel.release.ars
    inv = get_investments(rel, ars, 2026, require_stored_checks=True)
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getInvestments", f"/v1/budget/{ars}/investments/2026", inv)

    check = inv["default"]["check"]
    assert check["status"] == "exact"
    assert check["units_sum_eur"] == check["root_total_eur"]
    assert check["undistributed_eur"] is None
    assert check["gap_eur"] == 0
    assert check["unit_count"] == len(inv["default"]["units"])
    assert check["unit_count"] == 4


def test_freeze_rejects_flow_item_missing_block(
    sample_release: PublishedRelease,
) -> None:
    """_verify_answer_blocks rejects getFlow items lacking a valid statutory block."""
    from haushalt.freeze import _verify_answer_blocks

    bad_payload: dict[str, Any] = {
        "default": {
            "left_items": [{"row": 1, "label": "Steuern", "amount_eur": 100}],
            "right_expense_kinds": [],
        },
        "planned": None,
    }
    with pytest.raises(ValueError, match="missing a valid statutory block"):
        _verify_answer_blocks(
            [("getFlow", "/v1/budget/999990000000/flow/2026", bad_payload)],
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_newest_year_missing_from_picks_last_shown_year_not_first() -> None:
    """When a node has multiple shown years (e.g. 2022-2024) and is absent in 2025-2026,
    newest_year_status must name last_year=2024 and from_year=2025 (not oldest year 2022)."""
    from haushalt.series import _compute_newest_year_status

    navigable = [
        {"fiscal_year": 2026, "status": "plan", "best": {"plan_year": 2026, "role": "plan"}},
        {"fiscal_year": 2025, "status": "plan", "best": {"plan_year": 2025, "role": "plan"}},
        {"fiscal_year": 2024, "status": "plan", "best": {"plan_year": 2024, "role": "plan"}},
        {"fiscal_year": 2023, "status": "actual", "best": {"plan_year": 2025, "role": "actual"}},
        {"fiscal_year": 2022, "status": "actual", "best": {"plan_year": 2024, "role": "actual"}},
    ]
    rows_ascending = [
        {
            "fiscal_year": 2022,
            "is_planning": False,
            "actual": {"expenses_eur": 1918},
            "planned": None,
        },
        {"fiscal_year": 2023, "is_planning": False, "actual": None, "planned": {"expenses_eur": 0}},
        {"fiscal_year": 2024, "is_planning": False, "actual": None, "planned": {"expenses_eur": 0}},
    ]
    status = _compute_newest_year_status(
        budget={"plans": [], "years": navigable},
        node_id="group-1-2-8",
        navigable=navigable,
        rows=rows_ascending,
        plans_by_year={},
        task_indexes={},
    )
    assert status is not None
    assert status["kind"] == "missing_from"
    assert status["last_year"] == 2024
    assert status["from_year"] == 2025
    assert status["fiscal_year"] == 2026


def test_review_1_m2_whole_budget_printed_vs_units_diffs_in_api_and_check() -> None:
    """Review 1 M2: getInvestments and getComparisons must report printed-overall vs unit-sum diffs."""
    from haushalt.series import (
        build_comparisons_answer_from_loaders,
        build_investments_answer_from_loaders,
    )

    release = {
        "label": "2026-12-24.1",
        "released_at": "2026-12-24T00:00:00Z",
        "licence": "CC-BY-4.0",
    }
    area = {"ars": "999990000000", "name": "Musterstadt"}
    plan_doc = {
        "plan_year": 2022,
        "kind": "budget_plan",
        "title": "Haushaltsplan 2022",
        "official_url": "https://example.invalid/plan-2022.pdf",
        "sha256": "a" * 64,
        "pages": 100,
        "fetched_at": "2026-12-24T00:00:00Z",
        "tables": 10,
        "held_back": 0,
        "held_back_tables": [],
        "corrections": [],
    }
    fy_entry = {
        "fiscal_year": 2022,
        "status": "plan",
        "best": {
            "plan_year": 2022,
            "role": "plan",
            "totals": {
                "fiscal_year": 2022,
                "role": "plan",
                "income": 10_000,
                "expenses": 10_000,
                "result": 0,
            },
            "financial": {
                "fiscal_year": 2022,
                "role": "plan",
                "operating_in": 10_000,
                "operating_out": 10_000,
                "operating": 0,
                "investing_in": 0,
                "investing_out": 1_000,
                "investing": -1_000,
                "balance": -1_000,
                "borrowing": None,
                "repayment": None,
            },
        },
        "planned": {
            "plan_year": 2022,
            "role": "plan",
            "totals": {
                "fiscal_year": 2022,
                "role": "plan",
                "income": 10_000,
                "expenses": 10_000,
                "result": 0,
            },
            "financial": {
                "fiscal_year": 2022,
                "role": "plan",
                "operating_in": 10_000,
                "operating_out": 10_000,
                "operating": 0,
                "investing_in": 0,
                "investing_out": 1_000,
                "investing": -1_000,
                "balance": -1_000,
                "borrowing": None,
                "repayment": None,
            },
        },
        "accounts": None,
    }
    task_tree = {
        "lens": "task",
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Gesamthaushalt",
                "code": None,
                "unit": None,
                "figures": [fy_entry["best"]["totals"]],
                "financial": [fy_entry["best"]["financial"]],
            },
            {
                "id": "area-1",
                "parent": "root",
                "kind": "area",
                "label": "Verwaltung",
                "code": "1",
                "unit": None,
                "figures": [fy_entry["best"]["totals"]],
                "financial": [fy_entry["best"]["financial"]],
            },
            {
                "id": "unit-1",
                "parent": "area-1",
                "kind": "unit",
                "label": "Bau",
                "code": "1.1",
                "unit": {"slug": "produkt-1", "level": "Produkt", "key": "1", "name": "Bau"},
                "figures": [fy_entry["best"]["totals"]],
                "financial": [fy_entry["best"]["financial"]],
            },
        ],
    }
    dept_tree = {
        "lens": "department",
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Gesamthaushalt",
                "code": None,
                "unit": None,
                "figures": [fy_entry["best"]["totals"]],
                "financial": [fy_entry["best"]["financial"]],
            },
            {
                "id": "unit-overall",
                "parent": "root",
                "kind": "unit",
                "label": "Gesamthaushalt",
                "code": None,
                "unit": {
                    "slug": "gesamthaushalt",
                    "level": "Gesamthaushalt",
                    "key": None,
                    "name": "Gesamthaushalt",
                },
                "figures": [
                    {
                        "fiscal_year": 2022,
                        "role": "plan",
                        "income": 10_000,
                        "expenses": 10_500,
                        "result": -500,
                    }
                ],
                "financial": [
                    {
                        "fiscal_year": 2022,
                        "role": "plan",
                        "operating_in": 10_000,
                        "operating_out": 10_500,
                        "operating": -500,
                        "investing_in": 0,
                        "investing_out": 1_000,
                        "investing": -1_000,
                        "balance": -1_500,
                        "borrowing": 4_001_200,
                        "repayment": 1_528_900,
                    }
                ],
            },
        ],
    }
    budget = {
        "release": release,
        "area": area,
        "plans": [
            {"plan_year": 2022, "document": plan_doc, "totals": [fy_entry["best"]["totals"]]}
        ],
        "years": [fy_entry],
    }
    plans_by_year = {
        2022: {
            "plan_year": 2022,
            "document": plan_doc,
            "columns": [{"column": 1, "kind": "plan", "role": "plan", "fiscal_year": 2022}],
            "lenses": ["task", "department"],
        }
    }

    inv = build_investments_answer_from_loaders(
        release=release,
        area=area,
        fiscal_year=2022,
        fy_entry=fy_entry,
        load_task_lens=lambda _py: task_tree,
        load_dept_lens=lambda _py: dept_tree,
        stored_checks={},
        require_stored_checks=False,
    )
    assert "whole_budget_financial_diffs" in inv["default"]
    assert inv["default"]["whole_budget_financial_diffs"] == [
        {"field": "borrowing", "units_eur": None, "printed_eur": 4_001_200, "diff_eur": 4_001_200},
        {"field": "repayment", "units_eur": None, "printed_eur": 1_528_900, "diff_eur": 1_528_900},
    ]

    comp = build_comparisons_answer_from_loaders(
        release=release,
        area=area,
        fiscal_year=2022,
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year={2022: task_tree},
        dept_trees_by_plan_year={2022: dept_tree},
        accounts_docs_by_year={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert "whole_budget_result_diffs" in comp["default"]
    assert comp["default"]["whole_budget_result_diffs"] == [
        {"measure": "expenses", "units_eur": 10_000, "printed_eur": 10_500, "diff_eur": 500},
        {"measure": "result", "units_eur": 0, "printed_eur": -500, "diff_eur": 500},
    ]


def test_review_1_m1_flow_and_comparisons_expose_held_back_and_full_result_corrections(
    sample_release: PublishedRelease,
) -> None:
    """Review 1 M1: getFlow exposes held_back_count and getComparisons exposes full node result corrections."""
    from haushalt.answers import HeldBackRow

    hb = HeldBackRow(
        unit_slug="produktbudget-11110",
        level="Produktbudget",
        key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        reason="Unvollständig.",
    )
    inc_amend = CorrectionRow(
        kind="amend",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=12,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=1,
        item_no=None,
        label="Steuern",
        column_no=6,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=100,
        corrected_eur=200,
        note="Druckfehler Einnahme.",
    )
    exp_amend = CorrectionRow(
        kind="amend",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=13,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=11,
        item_no=None,
        label="Personalaufwendungen",
        column_no=6,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=300,
        corrected_eur=400,
        note="Druckfehler Ausgabe.",
    )
    docs = tuple(
        replace(d, held_back=1, held_back_tables=(hb,), corrections=(inc_amend, exp_amend))
        if d.plan_year == 2026
        else d
        for d in sample_release.documents
    )
    rel = _with_all_checks(replace(sample_release, documents=docs))
    ars = rel.release.ars
    flow = get_flow(rel, ars, 2026, require_stored_checks=True)
    assert flow["default"]["held_back_count"] == 1

    comp = get_comparisons(rel, ars, 2026, require_stored_checks=True)
    root_node = next(n for n in comp["default"]["lenses"]["task"]["nodes"] if n["id"] == "root")
    assert len(root_node["current_plan_all_result_corrections"]) == 2
    assert root_node["current_plan_descendant_corrected_unit_slugs"] == ["produktbudget-11110"]
    assert root_node["current_accounts_all_result_corrections"] == []
    assert root_node["current_accounts_descendant_corrected_unit_slugs"] == []
    assert root_node["current_income_corrected"] is True
    assert root_node["current_expenses_corrected"] is True
    assert root_node["current_result_corrected"] is True


def test_review_1_m3_accounts_flow_income_mismatch_and_tolerance() -> None:
    """Review 1 M3: annual accounts flow check catches income mismatches beyond rounding tolerance."""
    from haushalt.series import build_flow_answer_from_loaders

    release = {
        "label": "2026-12-24.1",
        "released_at": "2026-12-24T00:00:00Z",
        "licence": "CC-BY-4.0",
    }
    area = {"ars": "999990000000", "name": "Musterstadt"}

    def _run(printed_income: int) -> dict[str, Any]:
        fy_entry = {
            "fiscal_year": 2024,
            "status": "actual",
            "best": {"plan_year": 2025, "role": "previous_plan", "totals": {}},
            "planned": None,
            "accounts": {
                "sha256": "a" * 64,
                "totals": {
                    "fiscal_year": 2024,
                    "role": "actual",
                    "income": printed_income,
                    "expenses": 9_000,
                    "result": printed_income - 9_000,
                },
                "updated_plan": None,
                "financial": None,
            },
        }
        accounts_payload = {
            "fiscal_year": 2024,
            "columns": [{"column": 1, "kind": "result", "role": "actual", "fiscal_year": 2024}],
            "result": [
                {
                    "row": 1,
                    "label": "Steuern",
                    "block": "ordinary_income",
                    "sign": 1,
                    "amounts": [6_000],
                },
                {
                    "row": 2,
                    "label": "Zuwendungen",
                    "block": "ordinary_income",
                    "sign": 1,
                    "amounts": [4_000],
                },
                {
                    "row": 11,
                    "label": "Personalaufwendungen",
                    "block": "ordinary_expenses",
                    "sign": -1,
                    "amounts": [9_000],
                },
            ],
        }
        return build_flow_answer_from_loaders(
            release=release,
            area=area,
            fiscal_year=2024,
            fy_entry=fy_entry,
            accounts_payload=accounts_payload,
            load_task_lens=lambda _py: None,
            stored_checks={},
            require_stored_checks=False,
        )

    # 500 EUR off on income -> mismatch & available=False.
    bad = _run(10_500)
    assert bad["default"]["available"] is False
    assert bad["default"]["check"]["status"] == "mismatch"
    assert bad["default"]["check"]["income_gap_eur"] == 500
    assert bad["default"]["check"]["income_tolerance_eur"] == 1

    # 1 EUR rounding drift across 2 kinds (tol = (2+1)//2 = 1) -> ok & available=True.
    ok = _run(10_001)
    assert ok["default"]["available"] is True
    assert ok["default"]["check"]["status"] == "ok"
    assert ok["default"]["check"]["income_gap_eur"] == 1


def test_review_1_m3_investments_computes_undistributed_exceeds_root_and_accounts_diff() -> None:
    """Review 1 M3 + L4: investments check computes undistributed, exceeds_root, and accounts_diff directly."""
    from haushalt.series import build_investments_answer_from_loaders

    release = {
        "label": "2026-12-24.1",
        "released_at": "2026-12-24T00:00:00Z",
        "licence": "CC-BY-4.0",
    }
    area = {"ars": "999990000000", "name": "Musterstadt"}

    def _fin(fy: int, role: str, inv_out: int) -> dict[str, Any]:
        return {
            "fiscal_year": fy,
            "role": role,
            "operating_in": 100_000,
            "operating_out": 90_000,
            "operating": 10_000,
            "investing_in": 0,
            "investing_out": inv_out,
            "investing": -inv_out,
            "balance": 10_000 - inv_out,
            "borrowing": None,
            "repayment": None,
        }

    def _task_tree(fy: int, role: str, root_inv: int, unit_inv: int) -> dict[str, Any]:
        return {
            "lens": "task",
            "nodes": [
                {
                    "id": "root",
                    "parent": None,
                    "kind": "root",
                    "label": "Gesamthaushalt",
                    "code": None,
                    "unit": None,
                    "figures": [],
                    "financial": [_fin(fy, role, root_inv)],
                },
                {
                    "id": "area-1",
                    "parent": "root",
                    "kind": "area",
                    "label": "Bau",
                    "code": "1",
                    "unit": None,
                    "figures": [],
                    "financial": [_fin(fy, role, unit_inv)],
                },
                {
                    "id": "unit-1",
                    "parent": "area-1",
                    "kind": "unit",
                    "label": "Straßen",
                    "code": "1.1",
                    "unit": {"slug": "pb-1", "level": "Produkt", "key": "1", "name": "Straßen"},
                    "figures": [],
                    "financial": [_fin(fy, role, unit_inv)],
                },
            ],
        }

    # Case A: plan undistributed (root 100k > units 70k -> residual 30k appended).
    fy_undist = {
        "fiscal_year": 2026,
        "status": "plan",
        "best": {"plan_year": 2026, "role": "plan"},
        "planned": {"plan_year": 2026, "role": "plan"},
        "accounts": None,
    }
    inv_undist = build_investments_answer_from_loaders(
        release=release,
        area=area,
        fiscal_year=2026,
        fy_entry=fy_undist,
        load_task_lens=lambda _py: _task_tree(2026, "plan", 100_000, 70_000),
    )
    chk_u = inv_undist["default"]["check"]
    assert chk_u["status"] == "undistributed"
    assert chk_u["units_sum_eur"] == 70_000
    assert chk_u["root_total_eur"] == 100_000
    assert chk_u["undistributed_eur"] == 30_000
    assert chk_u["gap_eur"] == 30_000
    assert chk_u["unit_count"] == 1
    assert any(
        u["is_undistributed"] and u["amount_eur"] == 30_000 for u in inv_undist["default"]["units"]
    )

    # Case B: plan exceeds_root (root 100k < units 120k -> negative gap -20k, no undistributed row).
    inv_exceeds = build_investments_answer_from_loaders(
        release=release,
        area=area,
        fiscal_year=2026,
        fy_entry=fy_undist,
        load_task_lens=lambda _py: _task_tree(2026, "plan", 100_000, 120_000),
    )
    chk_e = inv_exceeds["default"]["check"]
    assert chk_e["status"] == "exceeds_root"
    assert chk_e["units_sum_eur"] == 120_000
    assert chk_e["root_total_eur"] == 100_000
    assert chk_e["undistributed_eur"] is None
    assert chk_e["gap_eur"] == -20_000
    assert chk_e["unit_count"] == 1
    assert not any(u["is_undistributed"] for u in inv_exceeds["default"]["units"])

    # Case C: annual accounts fallback with accounts total 130k > plan units 90k -> accounts_diff, NO undistributed row!
    fy_acc_diff = {
        "fiscal_year": 2024,
        "status": "actual",
        "best": {"plan_year": 2026, "role": "actual"},
        "planned": None,
        "accounts": {
            "sha256": "b" * 64,
            "totals": {
                "fiscal_year": 2024,
                "role": "actual",
                "income": 100_000,
                "expenses": 90_000,
                "result": 10_000,
            },
            "updated_plan": None,
            "financial": _fin(2024, "actual", 130_000),
        },
    }
    inv_acc = build_investments_answer_from_loaders(
        release=release,
        area=area,
        fiscal_year=2024,
        fy_entry=fy_acc_diff,
        load_task_lens=lambda _py: _task_tree(2024, "actual", 90_000, 90_000),
    )
    assert inv_acc["default"]["is_accounts_fallback"] is True
    chk_a = inv_acc["default"]["check"]
    assert chk_a["status"] == "accounts_diff"
    assert chk_a["units_sum_eur"] == 90_000
    assert chk_a["root_total_eur"] == 130_000
    assert chk_a["undistributed_eur"] is None
    assert chk_a["gap_eur"] == 40_000
    assert chk_a["unit_count"] == 1
    assert not any(u["is_undistributed"] for u in inv_acc["default"]["units"])


def test_review_1_l4_moved_rules_pinned() -> None:
    """Review 1 L4: pin every moved cross-year rule directly so single-line mutations cannot survive."""
    from haushalt.caveats import (
        is_plan_column_confirmed_complete as _is_plan_column_confirmed_complete,
    )
    from haushalt.series import (
        _compute_node_series_breaks,
        _find_plan_basis_column,
        _resolve_trend_level_target,
        build_comparisons_answer_from_loaders,
        build_series_answer_from_loaders,
    )

    # 1. _find_plan_basis_column must NEVER accept a planning column as a plan.
    cols_with_planning = [
        {"column": 1, "kind": "plan", "role": "plan", "fiscal_year": 2026},
        {"column": 2, "kind": "plan", "role": "planning", "fiscal_year": 2027},
    ]
    assert _find_plan_basis_column(cols_with_planning, 2027, "plan") is None
    assert _find_plan_basis_column(cols_with_planning, 2026, "plan") is not None

    # 2. _is_plan_column_confirmed_complete via annual accounts totals.
    doc_hb = {
        "plan_year": 2025,
        "kind": "budget_plan",
        "held_back": 1,
        "held_back_tables": [{"statement": "result", "unit": {"slug": "u1"}}],
    }
    totals_2023 = {
        "fiscal_year": 2023,
        "role": "actual",
        "income": 1000,
        "expenses": 900,
        "result": 100,
    }
    budget_acc_confirm = {
        "plans": [{"plan_year": 2025, "document": doc_hb, "totals": [totals_2023]}],
        "years": [
            {
                "fiscal_year": 2023,
                "status": "actual",
                "accounts": {"totals": dict(totals_2023)},
            }
        ],
    }
    assert _is_plan_column_confirmed_complete(budget_acc_confirm, 2025, 2023, "actual") is True
    budget_acc_diff = {
        "plans": [{"plan_year": 2025, "document": doc_hb, "totals": [totals_2023]}],
        "years": [
            {
                "fiscal_year": 2023,
                "status": "actual",
                "accounts": {"totals": {**totals_2023, "expenses": 950}},
            }
        ],
    }
    assert _is_plan_column_confirmed_complete(budget_acc_diff, 2025, 2023, "actual") is False

    # 3. _resolve_trend_level_target emits view="plan" when node is absent from best but present in distinct planned.
    from haushalt.series import _index_lens_tree

    idx_best = _index_lens_tree(
        {
            "lens": "task",
            "nodes": [
                {"id": "root", "parent": None, "kind": "root", "label": "Root"},
            ],
        }
    )
    idx_planned = _index_lens_tree(
        {
            "lens": "task",
            "nodes": [
                {"id": "root", "parent": None, "kind": "root", "label": "Root"},
                {"id": "area-2", "parent": "root", "kind": "area", "label": "Area 2"},
                {"id": "unit-2", "parent": "area-2", "kind": "unit", "label": "U2"},
            ],
        }
    )
    assert idx_best is not None and idx_planned is not None
    fy_distinct = {
        "fiscal_year": 2024,
        "status": "actual",
        "best": {"plan_year": 2026, "role": "actual"},
        "planned": {"plan_year": 2024, "role": "plan"},
        "accounts": None,
    }
    lt = _resolve_trend_level_target({2026: idx_best, 2024: idx_planned}, fy_distinct, "area-2")
    assert lt == {"fiscal_year": 2024, "view": "plan", "is_root_fallback": False}

    # 4. refile break emitted in _compute_node_series_breaks.
    breaks = _compute_node_series_breaks(
        [],
        [],
        {
            "kind": "zero_refile",
            "fiscal_year": 2026,
            "source_plan_year": 2026,
            "target_unit_name": "Bauhof",
        },
    )
    assert breaks == [{"fiscal_year": 2026, "kind": "refile", "detail": "Bauhof"}]

    # 5. Comparisons: other-basis prev_year fallback, kind mismatch across plans, and supplement_changed/supplement_number.
    release = {
        "label": "2026-12-24.1",
        "released_at": "2026-12-24T00:00:00Z",
        "licence": "CC-BY-4.0",
    }
    area = {"ars": "999990000000", "name": "Musterstadt"}
    doc25 = {
        "plan_year": 2025,
        "kind": "budget_plan",
        "title": "Plan 2025",
        "official_url": "https://example.invalid/2025.pdf",
        "sha256": "5" * 64,
        "pages": 10,
        "fetched_at": "2026-01-01T00:00:00Z",
        "tables": 2,
        "held_back": 0,
        "held_back_tables": [],
        "corrections": [],
    }
    doc26 = {**doc25, "plan_year": 2026, "title": "Plan 2026", "sha256": "6" * 64}
    fig25_plan = {
        "fiscal_year": 2025,
        "role": "plan",
        "income": 1000,
        "expenses": 950,
        "result": 50,
        "replaced": {"income": 1000, "expenses": 900, "result": 100, "supplement": 1},
    }
    fig26_actual_of_24 = {
        "fiscal_year": 2024,
        "role": "actual",
        "income": 800,
        "expenses": 800,
        "result": 0,
    }
    fig26_plan = {
        "fiscal_year": 2026,
        "role": "plan",
        "income": 1100,
        "expenses": 1000,
        "result": 100,
    }

    tree25 = {
        "lens": "task",
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Root",
                "code": None,
                "unit": None,
                "figures": [fig25_plan],
            },
            {
                "id": "area-1",
                "parent": "root",
                "kind": "area",
                "label": "Area 1",
                "code": "1",
                "unit": None,
                "figures": [fig25_plan],
            },
            # Intentionally same id "area-mismatch" with DIFFERENT kind ("group" vs "area").
            {
                "id": "area-mismatch",
                "parent": "root",
                "kind": "group",
                "label": "Mismatch",
                "code": "2.1",
                "unit": None,
                "figures": [fig25_plan],
            },
        ],
    }
    tree26 = {
        "lens": "task",
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Root",
                "code": None,
                "unit": None,
                "figures": [fig26_actual_of_24, fig26_plan],
            },
            {
                "id": "area-1",
                "parent": "root",
                "kind": "area",
                "label": "Area 1",
                "code": "1",
                "unit": None,
                "figures": [fig26_actual_of_24, fig26_plan],
            },
            {
                "id": "area-mismatch",
                "parent": "root",
                "kind": "area",
                "label": "Mismatch",
                "code": "2",
                "unit": None,
                "figures": [fig26_actual_of_24, fig26_plan],
            },
        ],
    }
    budget = {
        "release": release,
        "area": area,
        "plans": [
            {"plan_year": 2026, "document": doc26, "totals": [fig26_actual_of_24, fig26_plan]},
            {
                "plan_year": 2025,
                "document": doc25,
                "totals": [fig25_plan],
                "supplements": [{"number": 1}],
            },
        ],
        "years": [
            {
                "fiscal_year": 2024,
                "status": "actual",
                "best": {"plan_year": 2026, "role": "actual", "totals": fig26_actual_of_24},
                "planned": None,
                "accounts": None,
            },
            {
                "fiscal_year": 2025,
                "status": "plan",
                "best": {"plan_year": 2025, "role": "plan", "totals": fig25_plan},
                "planned": {"plan_year": 2025, "role": "plan", "totals": fig25_plan},
                "accounts": None,
            },
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan", "totals": fig26_plan},
                "planned": {"plan_year": 2026, "role": "plan", "totals": fig26_plan},
                "accounts": None,
            },
        ],
    }
    plans_by_year = {
        2025: {
            "plan_year": 2025,
            "document": doc25,
            "columns": [{"column": 1, "kind": "plan", "role": "plan", "fiscal_year": 2025}],
            "supplements": [{"number": 1}],
            "lenses": ["task"],
        },
        2026: {
            "plan_year": 2026,
            "document": doc26,
            "columns": [
                {"column": 1, "kind": "result", "role": "actual", "fiscal_year": 2024},
                {"column": 2, "kind": "plan", "role": "plan", "fiscal_year": 2026},
            ],
            "supplements": [],
            "lenses": ["task"],
        },
    }
    # On 2025 plan: prev_year 2024 has ONLY actual -> other-basis fallback (same_basis=False, diff_eur=None).
    comp25 = build_comparisons_answer_from_loaders(
        release=release,
        area=area,
        fiscal_year=2025,
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year={2025: tree25, 2026: tree26},
        dept_trees_by_plan_year={},
        accounts_docs_by_year={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    area1_25 = next(n for n in comp25["default"]["lenses"]["task"]["nodes"] if n["id"] == "area-1")
    assert area1_25["prev_year"]["comparable"] is True
    assert area1_25["prev_year"]["same_basis"] is False
    assert area1_25["prev_year"]["basis"] == "actual"
    assert area1_25["prev_year"]["diff_eur"] is None

    # On 2026 plan: prev_year 2025 on area-1 picks up supplement_changed=True, supplement_number=1;
    # on area-mismatch (kind "area" vs "group") it MUST refuse with missing_in_plan!
    comp26 = build_comparisons_answer_from_loaders(
        release=release,
        area=area,
        fiscal_year=2026,
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year={2025: tree25, 2026: tree26},
        dept_trees_by_plan_year={},
        accounts_docs_by_year={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    area1_26 = next(n for n in comp26["default"]["lenses"]["task"]["nodes"] if n["id"] == "area-1")
    assert area1_26["prev_year"]["comparable"] is True
    assert area1_26["prev_year"]["supplement_changed"] is True
    assert area1_26["prev_year"]["supplement_number"] == 1

    mismatch_26 = next(
        n for n in comp26["default"]["lenses"]["task"]["nodes"] if n["id"] == "area-mismatch"
    )
    assert mismatch_26["prev_year"]["comparable"] is False
    assert mismatch_26["prev_year"]["reason"] == "missing_in_plan"

    # Also confirm series emits supplement break on 2025.
    series = build_series_answer_from_loaders(
        release=release,
        area=area,
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year={2025: tree25, 2026: tree26},
        accounts_docs_by_year={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    area1_series = next(n for n in series["nodes"] if n["id"] == "area-1")
    assert any(
        b["kind"] == "supplement" and b["fiscal_year"] == 2025 for b in area1_series["breaks"]
    )


def test_review_1_l6_units_never_match_across_plans_by_code_slug_or_name() -> None:
    """Review 1 L6: individual units sharing identical code, slug, key and name across plans stay not_linked."""
    from haushalt.series import (
        build_comparisons_answer_from_loaders,
        build_series_answer_from_loaders,
    )

    release = {
        "label": "2026-12-24.1",
        "released_at": "2026-12-24T00:00:00Z",
        "licence": "CC-BY-4.0",
    }
    area = {"ars": "999990000000", "name": "Musterstadt"}
    doc25 = {
        "plan_year": 2025,
        "kind": "budget_plan",
        "title": "Plan 2025",
        "official_url": "https://example.invalid/2025.pdf",
        "sha256": "5" * 64,
        "pages": 10,
        "fetched_at": "2026-01-01T00:00:00Z",
        "tables": 2,
        "held_back": 0,
        "held_back_tables": [],
        "corrections": [],
    }
    doc26 = {**doc25, "plan_year": 2026, "title": "Plan 2026", "sha256": "6" * 64}
    fig25 = {"fiscal_year": 2025, "role": "plan", "income": 500, "expenses": 500, "result": 0}
    fig26 = {"fiscal_year": 2026, "role": "plan", "income": 600, "expenses": 600, "result": 0}
    shared_unit_ref = {
        "slug": "produktbudget-11101",
        "level": "Produktbudget",
        "key": "11101",
        "code": "1.1.1.01",
        "name": "Gremien",
    }
    tree25 = {
        "lens": "task",
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Root",
                "code": None,
                "unit": None,
                "figures": [fig25],
            },
            {
                "id": "area-1",
                "parent": "root",
                "kind": "area",
                "label": "Verwaltung",
                "code": "1",
                "unit": None,
                "figures": [fig25],
            },
            {
                "id": "unit-produktbudget-11101",
                "parent": "area-1",
                "kind": "unit",
                "label": "Gremien",
                "code": "1.1.1.01",
                "unit": shared_unit_ref,
                "figures": [fig25],
            },
        ],
    }
    tree26 = {
        "lens": "task",
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Root",
                "code": None,
                "unit": None,
                "figures": [fig26],
            },
            {
                "id": "area-1",
                "parent": "root",
                "kind": "area",
                "label": "Verwaltung",
                "code": "1",
                "unit": None,
                "figures": [fig26],
            },
            {
                "id": "unit-produktbudget-11101",
                "parent": "area-1",
                "kind": "unit",
                "label": "Gremien",
                "code": "1.1.1.01",
                "unit": shared_unit_ref,
                "figures": [fig26],
            },
        ],
    }
    budget = {
        "release": release,
        "area": area,
        "plans": [
            {"plan_year": 2026, "document": doc26, "totals": [fig26]},
            {"plan_year": 2025, "document": doc25, "totals": [fig25]},
        ],
        "years": [
            {
                "fiscal_year": 2025,
                "status": "plan",
                "best": {"plan_year": 2025, "role": "plan", "totals": fig25},
                "planned": {"plan_year": 2025, "role": "plan", "totals": fig25},
                "accounts": None,
            },
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan", "totals": fig26},
                "planned": {"plan_year": 2026, "role": "plan", "totals": fig26},
                "accounts": None,
            },
        ],
    }
    plans_by_year = {
        2025: {
            "plan_year": 2025,
            "document": doc25,
            "columns": [{"column": 1, "kind": "plan", "role": "plan", "fiscal_year": 2025}],
            "lenses": ["task"],
        },
        2026: {
            "plan_year": 2026,
            "document": doc26,
            "columns": [{"column": 1, "kind": "plan", "role": "plan", "fiscal_year": 2026}],
            "lenses": ["task"],
        },
    }

    comp26 = build_comparisons_answer_from_loaders(
        release=release,
        area=area,
        fiscal_year=2026,
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year={2025: tree25, 2026: tree26},
        dept_trees_by_plan_year={},
        accounts_docs_by_year={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    # Area matches across plans, while the unit with identical code/slug/key/name stays not_linked.
    area1 = next(n for n in comp26["default"]["lenses"]["task"]["nodes"] if n["id"] == "area-1")
    unit1 = next(
        n
        for n in comp26["default"]["lenses"]["task"]["nodes"]
        if n["id"] == "unit-produktbudget-11101"
    )
    assert area1["prev_year"]["comparable"] is True
    assert unit1["prev_year"]["comparable"] is False
    assert unit1["prev_year"]["reason"] == "not_linked"

    # Series tracks only root/area/group, never individual units.
    series = build_series_answer_from_loaders(
        release=release,
        area=area,
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year={2025: tree25, 2026: tree26},
        accounts_docs_by_year={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert all(n["kind"] in ("root", "area", "group") for n in series["nodes"])
    assert not any(n["id"] == "unit-produktbudget-11101" for n in series["nodes"])


BORROWING_DIFF = {
    "field": "borrowing",
    "units_eur": None,
    "printed_eur": 4_001_200,
    "diff_eur": 4_001_200,
}


def test_stored_whole_budget_diffs_are_answered(sample_release: PublishedRelease) -> None:
    """``getInvestments`` answers the differences the release stored, not freshly computed ones."""
    rel = _with_all_checks(sample_release)
    rows = tuple(
        replace(c, whole_budget_diffs=(BORROWING_DIFF,))
        if (c.fiscal_year, c.view_basis) == (2026, "default")
        else c
        for c in rel.investment_checks
    )
    answer = get_investments(
        replace(rel, investment_checks=rows), rel.release.ars, 2026, require_stored_checks=True
    )
    assert answer["default"]["whole_budget_financial_diffs"] == [BORROWING_DIFF]


def test_release_check_row_carries_whole_budget_diffs(
    sample_release: PublishedRelease, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check row a release stores keeps the differences the comparison found."""
    monkeypatch.setattr(
        "haushalt.series._compute_whole_budget_financial_diffs", lambda *_: [BORROWING_DIFF]
    )
    checks = compute_investment_checks(sample_release)
    assert any(c.whole_budget_diffs == (BORROWING_DIFF,) for c in checks)


RESULT_EXPENSES_DIFF = {
    "measure": "expenses",
    "units_eur": 120_000,
    "printed_eur": 162_234,
    "diff_eur": 42_234,
}


def test_l1_stored_whole_budget_result_diffs_are_answered(
    sample_release: PublishedRelease,
) -> None:
    """``getComparisons`` answers stored ``whole_budget_result_diffs``, not freshly computed ones."""
    rel = _with_all_checks(sample_release)
    rows = tuple(
        replace(c, whole_budget_diffs=(RESULT_EXPENSES_DIFF,))
        if (c.fiscal_year, c.view_basis) == (2026, "default")
        else c
        for c in rel.result_checks
    )
    answer = get_comparisons(
        replace(rel, result_checks=rows),
        rel.release.ars,
        2026,
        require_stored_checks=True,
    )
    assert answer["default"]["whole_budget_result_diffs"] == [RESULT_EXPENSES_DIFF]


def test_l1_missing_result_checks_abort_comparisons_when_required(
    sample_release: PublishedRelease,
) -> None:
    """Missing ``published.haushalt_result_check`` rows abort freeze with re-release hint."""
    rel = replace(_with_all_checks(sample_release), result_checks=())
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        get_comparisons(rel, rel.release.ars, 2026, require_stored_checks=True)


def test_l1_release_result_check_row_and_summary_name_both_halves(
    sample_release: PublishedRelease, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Release check rows capture result diffs, and the release summary names both halves."""
    from haushalt.release import ReleaseResult, format_release_summary

    monkeypatch.setattr(
        "haushalt.series._compute_whole_budget_result_diffs", lambda *_: [RESULT_EXPENSES_DIFF]
    )
    res_checks = compute_result_checks(sample_release)
    assert any(c.whole_budget_diffs == (RESULT_EXPENSES_DIFF,) for c in res_checks)

    inv_row = InvestmentCheckRow(
        ars=sample_release.release.ars,
        fiscal_year=2026,
        view_basis="default",
        source_kind="plan",
        source_plan_year=2026,
        column_role="plan",
        is_accounts_fallback=False,
        status="exact",
        units_sum_eur=40_000,
        root_total_eur=40_000,
        undistributed_eur=None,
        gap_eur=0,
        unit_count=1,
        whole_budget_diffs=(BORROWING_DIFF,),
    )
    res_row = ResultCheckRow(
        ars=sample_release.release.ars,
        fiscal_year=2026,
        view_basis="default",
        source_plan_year=2026,
        column_role="plan",
        whole_budget_diffs=(RESULT_EXPENSES_DIFF,),
    )
    summary = format_release_summary(
        ReleaseResult(
            released=True,
            release_id=1,
            label="2026-12-24.1",
            released_at=sample_release.release.released_at,
            released_by="test",
            licence="CC-BY-4.0",
            note=None,
            out_dir=None,
            plans=(),
            investment_checks=(inv_row,),
            result_checks=(res_row,),
        )
    )
    assert "whole-budget financial diffs: 1" in summary
    assert "borrowing: units n/a vs printed 4001200 EUR (diff 4001200 EUR)" in summary
    assert "whole-budget result checks: 1 rows (1 diffs)" in summary
    assert "expenses: units 120000 EUR vs printed 162234 EUR (diff 42234 EUR)" in summary


@pytest.mark.parametrize(
    ("printed_key", "printed_name", "from_slug"),
    [
        ("11120", "Personal", "produktbudget-11120"),
        # The key alone does not name a unit: several may share it.
        ("11120", "Anderer Name", None),
        ("99999", "Personal", None),
    ],
)
def test_refile_link_starts_at_a_unit_of_the_plan_or_at_none(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    printed_key: str,
    printed_name: str,
    from_slug: str | None,
) -> None:
    """``from_unit_slug`` of a refile is a slug ``getUnit`` knows, never the printed key."""
    refile = CorrectionRow(
        kind="refile",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=105,
        printed_level="Produktbudget",
        printed_key=printed_key,
        printed_name=printed_name,
        row_no=None,
        item_no=None,
        label=None,
        column_no=None,
        fiscal_year=None,
        column_kind=None,
        printed_eur=None,
        corrected_eur=None,
        note="Falscher Kopf.",
        unit_is_whole_budget=False,
        printed_code=None,
    )
    documents = tuple(
        replace(d, corrections=(refile,)) if d.plan_year == 2026 else d
        for d in sample_release.documents
    )
    ars = sample_release.release.ars
    series = get_series(replace(sample_release, documents=documents), ars)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSeries", f"/v1/budget/{ars}/series", series
    )
    links = [link for link in series["unit_links"] if link["kind"] == "refile"]
    assert [(link["from_unit_slug"], link["from_unit_name"]) for link in links] == [
        (from_slug, printed_name)
    ]


def test_refile_link_uses_stored_from_unit_slug_when_several_units_share_heading(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """When several units share a printed heading, ``from_unit_slug`` answers the release's stored slug."""
    # Add a second unit in 2026 sharing the exact (level, key, name) of produktbudget-11120.
    orig_unit = next(
        u for u in sample_release.units if u.plan_year == 2026 and u.slug == "produktbudget-11120"
    )
    dup_unit = replace(orig_unit, slug="produktbudget-11120-dup")
    dup_amounts = tuple(
        replace(a, unit_slug=dup_unit.slug)
        for a in sample_release.amounts
        if a.plan_year == 2026 and a.unit_slug == "produktbudget-11120"
    )
    refile = CorrectionRow(
        kind="refile",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=105,
        printed_level="Produktbudget",
        printed_key="11120",
        printed_name="Personal",
        row_no=None,
        item_no=None,
        label=None,
        column_no=None,
        fiscal_year=None,
        column_kind=None,
        printed_eur=None,
        corrected_eur=None,
        note="Falscher Kopf.",
        unit_is_whole_budget=False,
        printed_code="1.1.1",
        printed_unit_slug="produktbudget-11120",
    )
    rel = replace(
        sample_release,
        units=(*sample_release.units, dup_unit),
        amounts=(*sample_release.amounts, *dup_amounts),
        documents=tuple(
            replace(d, corrections=(refile,)) if d.plan_year == 2026 else d
            for d in sample_release.documents
        ),
    )
    ars = rel.release.ars
    series = get_series(rel, ars)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSeries", f"/v1/budget/{ars}/series", series
    )
    links = [link for link in series["unit_links"] if link["kind"] == "refile"]
    assert [
        (link["from_unit_slug"], link["from_unit_name"], link["to_unit_slug"]) for link in links
    ] == [("produktbudget-11120", "Personal", "produktbudget-11110")]


def test_review_2_l4_refile_unpublished_source_does_not_name_other_unit_with_same_heading(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Review 2 L4: unpublished refile source must not fall back to another unit with same heading."""
    import re
    from datetime import UTC, datetime

    from haushalt.answers import get_plan
    from haushalt.instance import AreaConfig, InstanceConfig
    from haushalt.release import (
        PlanReleaseSummary,
        RefiledTable,
        _EvaluatedPlan,
        _insert_published_plan,
        _LoadedPlan,
    )
    from haushalt.structure import PlanTree

    # Source unit "2-11-produktbudget-11120" lost its only table to a refile and is NOT published,
    # while another published unit "produktbudget-11120" shares ("Produktbudget", "11120", "Personal").
    refiled = RefiledTable(
        plan_year=2026,
        from_unit_slug="2-11-produktbudget-11120",
        from_level="Produktbudget",
        from_key="11120",
        from_unit_name="Personal",
        to_unit_slug="produktbudget-11110",
        to_level="Produktbudget",
        to_key="11110",
        to_unit_name="Steuerung",
        statement="result",
        part=1,
        page=105,
        reason="misprinted_header",
        note="Falscher Kopf.",
        note_en="Misprinted heading.",
        from_code="1.1.1",
    )
    loaded = _LoadedPlan(
        load_id=1,
        document_id=1,
        area_id=1,
        plan_year=2026,
        kind="budget_plan",
        title="Plan 2026",
        official_url="https://example.invalid/plan-2026.pdf",
        sha256="a" * 64,
        pages=120,
        fetched_at=datetime(2026, 12, 24, 10, 0, tzinfo=UTC),
    )
    summary = PlanReleaseSummary(
        plan_year=2026,
        load_id=1,
        document_sha256="a" * 64,
        released=True,
        units=2,
        tables_released=0,
        held_back_tables=(),
        structure_mismatches=(),
        totals={},
        plan_year_totals=None,
        refiled_tables=(refiled,),
    )
    ev = _EvaluatedPlan(
        loaded=loaded,
        tree=PlanTree(
            units={},
            parent={},
            children={},
            top_level=(),
            root_slug=None,
            has_figures=frozenset(),
            leaves_by_unit={},
            leaves=(),
        ),
        published_unit_slugs=frozenset({"produktbudget-11110", "produktbudget-11120"}),
        candidate_table_ids=(),
        summary=summary,
    )
    inserted_sql: list[str] = []
    inserted_rows: list[tuple[Any, ...]] = []

    class _RecCur:
        def execute(self, _sql: str, _params: Any = ()) -> _RecCur:
            return self

        def executemany(self, sql: str, rows: Any) -> _RecCur:
            if "published.haushalt_correction" in sql:
                inserted_sql.append(sql)
                inserted_rows.extend(rows)
            return self

    inst = InstanceConfig(
        root=haushalt_openapi_spec.parent,
        area=AreaConfig(ars=sample_release.release.ars, name="Musterstadt", level="municipality"),
        root_levels=("Gesamthaushalt",),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    _insert_published_plan(
        _RecCur(),  # type: ignore[arg-type]
        release_id=1,
        ars=sample_release.release.ars,
        instance=inst,
        evaluated=ev,
    )
    assert len(inserted_rows) == 1
    m = re.search(r"INSERT INTO\s+[\w.]+\s*\(([^)]+)\)", inserted_sql[0], re.DOTALL)
    assert m is not None
    cols = [c.strip() for c in m.group(1).split(",") if c.strip()]
    stored = dict(zip(cols, inserted_rows[0], strict=True))

    refile = CorrectionRow(
        kind="refile",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=105,
        printed_level="Produktbudget",
        printed_key="11120",
        printed_name="Personal",
        row_no=None,
        item_no=None,
        label=None,
        column_no=None,
        fiscal_year=None,
        column_kind=None,
        printed_eur=None,
        corrected_eur=None,
        note="Falscher Kopf.",
        unit_is_whole_budget=False,
        printed_code="1.1.1",
        printed_unit_slug=stored["printed_unit_slug"],
    )
    rel = replace(
        sample_release,
        documents=tuple(
            replace(d, corrections=(refile,)) if d.plan_year == 2026 else d
            for d in sample_release.documents
        ),
    )
    ars = rel.release.ars
    plan = get_plan(rel, ars, 2026)
    assert plan["document"]["corrections"][0]["printed_unit"]["slug"] is None

    series = get_series(rel, ars)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSeries", f"/v1/budget/{ars}/series", series
    )
    links = [link for link in series["unit_links"] if link["kind"] == "refile"]
    assert [
        (link["from_unit_slug"], link["from_unit_name"], link["to_unit_slug"]) for link in links
    ] == [(None, "Personal", "produktbudget-11110")]


def test_l7_freeze_builds_plans_and_trees_once(
    sample_release: PublishedRelease,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``build_frozen_answers`` builds each plan and lens tree once, not once per year (L7)."""
    from haushalt import answers as answers_mod
    from haushalt import freeze as freeze_mod
    from haushalt import series as series_mod
    from haushalt.freeze import build_frozen_answers

    plan_calls: list[int] = []
    lens_calls: list[tuple[int, str]] = []
    ctx_calls: list[int] = []
    load_ctx_calls: list[bool] = []

    orig_get_plan = answers_mod.get_plan
    orig_get_lens = answers_mod.get_lens
    orig_build_ctx = answers_mod._build_plan_context
    orig_load_ctx = series_mod._load_release_context

    def _count_plan(source: Any, ars: str, plan_year: int, **kw: Any) -> dict[str, Any]:
        plan_calls.append(plan_year)
        return orig_get_plan(source, ars, plan_year, **kw)

    def _count_lens(source: Any, ars: str, plan_year: int, lens: str, **kw: Any) -> dict[str, Any]:
        lens_calls.append((plan_year, lens))
        return orig_get_lens(source, ars, plan_year, lens, **kw)

    def _count_ctx(data: PublishedRelease, plan_year: int) -> Any:
        ctx_calls.append(plan_year)
        return orig_build_ctx(data, plan_year)

    def _count_load_ctx(*args: Any, **kwargs: Any) -> Any:
        load_ctx_calls.append(True)
        return orig_load_ctx(*args, **kwargs)

    monkeypatch.setattr(answers_mod, "get_plan", _count_plan)
    monkeypatch.setattr(freeze_mod, "get_plan", _count_plan)
    monkeypatch.setattr(answers_mod, "get_lens", _count_lens)
    monkeypatch.setattr(freeze_mod, "get_lens", _count_lens)
    monkeypatch.setattr(answers_mod, "_build_plan_context", _count_ctx)
    monkeypatch.setattr(series_mod, "_load_release_context", _count_load_ctx)

    answers = build_frozen_answers(sample_release)
    assert any(op == "getComparisons" for op, _, _ in answers)
    assert any(op == "getFlow" for op, _, _ in answers)
    assert any(op == "getInvestments" for op, _, _ in answers)
    assert any(op == "getSeries" for op, _, _ in answers)
    assert sorted(plan_calls) == [2025, 2026]
    assert sorted(lens_calls) == [
        (2025, "department"),
        (2025, "task"),
        (2026, "department"),
        (2026, "task"),
    ]
    assert sorted(ctx_calls) == [2025, 2026]
    assert load_ctx_calls == []


# ---------------------------------------------------------------------------
# review_series L4: direct tests for all 15 previously untested rules
# ---------------------------------------------------------------------------


def test_review_series_l4_r1_parent_unit_not_counted_beside_children() -> None:
    """L4 R1 (:1429): a parent unit with child units is excluded from leaf investment sum."""
    from haushalt.series import build_investments_answer_from_loaders

    task_tree = {
        "lens": "task",
        "nodes": [
            {
                "id": "root",
                "kind": "root",
                "parent": None,
                "label": "Gesamt",
                "financial": [{"fiscal_year": 2026, "role": "plan", "investing_out": 50_000}],
            },
            {
                "id": "area-1",
                "kind": "area",
                "parent": "root",
                "code": "1",
                "label": "Innere Verwaltung",
            },
            {
                "id": "unit-parent",
                "kind": "unit",
                "parent": "area-1",
                "label": "Parent Unit",
                "unit": {"slug": "parent-unit"},
                "financial": [{"fiscal_year": 2026, "role": "plan", "investing_out": 50_000}],
            },
            {
                "id": "unit-child",
                "kind": "unit",
                "parent": "unit-parent",
                "label": "Child Unit",
                "unit": {"slug": "child-unit"},
                "financial": [{"fiscal_year": 2026, "role": "plan", "investing_out": 50_000}],
            },
        ],
    }
    fy_entry = {
        "fiscal_year": 2026,
        "status": "plan",
        "best": {"plan_year": 2026, "role": "plan"},
        "planned": None,
        "accounts": None,
    }
    ans = build_investments_answer_from_loaders(
        release={"label": "r1"},
        area={"ars": "999990000000"},
        fiscal_year=2026,
        fy_entry=fy_entry,
        load_task_lens=lambda py: task_tree if py == 2026 else None,
    )
    assert [u["slug"] for u in ans["default"]["units"]] == ["child-unit"]
    assert ans["default"]["check"]["units_sum_eur"] == 50_000
    assert ans["default"]["check"]["status"] == "exact"


def test_review_series_l4_r2_unit_investing_out_falls_back_to_financial_kinds() -> None:
    """L4 R2 (:1321): when direct investing_out is None, fall back to financial_kinds block='investing_out'."""
    from haushalt.series import _read_unit_investing_out

    node = {
        "financial": [{"fiscal_year": 2026, "role": "plan", "investing_out": None}],
        "financial_kinds": [
            {"row": 29, "block": "investing_out", "amounts": [12_000]},
            {"row": 30, "block": "investing_out", "amounts": [8_000]},
            {"row": 18, "block": "investing_in", "amounts": [99_000]},
        ],
    }
    assert _read_unit_investing_out(node, 2026, "plan") == 20_000


def test_review_series_l4_r3_negative_income_kind_in_plan_fails_flow() -> None:
    """L4 R3 (:809): a negative ordinary_income kind in a plan fails reconciliation with mismatch."""
    from haushalt.series import _evaluate_plan_flow, _index_lens_tree

    tree = {
        "lens": "task",
        "nodes": [
            {
                "id": "root",
                "kind": "root",
                "parent": None,
                "label": "Gesamt",
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 90_000,
                        "expenses": 90_000,
                        "result": 0,
                    }
                ],
                "kinds": [
                    {
                        "row": 1,
                        "block": "ordinary_income",
                        "sign": 1,
                        "label": "Steuern",
                        "amounts": [100_000],
                    },
                    {
                        "row": 2,
                        "block": "ordinary_income",
                        "sign": 1,
                        "label": "Zuwendungen",
                        "amounts": [-10_000],
                    },
                ],
            },
            {
                "id": "area-1",
                "kind": "area",
                "parent": "root",
                "code": "1",
                "label": "Verwaltung",
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "income": 0,
                        "expenses": 90_000,
                        "result": -90_000,
                    }
                ],
            },
        ],
    }
    res = _evaluate_plan_flow(
        _index_lens_tree(tree), fiscal_year=2026, source_plan_year=2026, role="plan"
    )
    assert res["available"] is False
    assert res["check"]["status"] == "mismatch"


def test_review_series_l4_r4_investing_balance_diff_dropped_when_flow_explains_it() -> None:
    """L4 R4 (:704): whole-budget financial diffs drop derived `investing` when investing_out explains it."""
    from haushalt.series import _compute_whole_budget_financial_diffs, _index_lens_tree

    dept_tree = {
        "lens": "department",
        "nodes": [
            {
                "id": "root",
                "kind": "root",
                "parent": None,
                "financial": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "investing_in": 10_000,
                        "investing_out": 40_000,
                        "investing": -30_000,
                    }
                ],
            },
            {
                "id": "unit-gesamt",
                "kind": "unit",
                "parent": "root",
                "financial": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "investing_in": 10_000,
                        "investing_out": 60_000,
                        "investing": -50_000,
                    }
                ],
            },
        ],
    }
    diffs = _compute_whole_budget_financial_diffs(_index_lens_tree(dept_tree), 2026, "plan")
    assert [d["field"] for d in diffs] == ["investing_out"]


def test_review_series_l4_r5_investment_shares_measured_against_root() -> None:
    """L4 R5 (:1513): unit investment shares divide by root_total even when units_sum differs from root."""
    from haushalt.series import build_investments_answer_from_loaders

    task_tree = {
        "lens": "task",
        "nodes": [
            {
                "id": "root",
                "kind": "root",
                "parent": None,
                "label": "Gesamt",
                "financial": [{"fiscal_year": 2026, "role": "plan", "investing_out": 100_000}],
            },
            {
                "id": "area-1",
                "kind": "area",
                "parent": "root",
                "code": "1",
                "label": "Verwaltung",
            },
            {
                "id": "unit-a",
                "kind": "unit",
                "parent": "area-1",
                "label": "Unit A",
                "unit": {"slug": "unit-a"},
                "financial": [{"fiscal_year": 2026, "role": "plan", "investing_out": 80_000}],
            },
            {
                "id": "unit-b",
                "kind": "unit",
                "parent": "area-1",
                "label": "Unit B",
                "unit": {"slug": "unit-b"},
                "financial": [{"fiscal_year": 2026, "role": "plan", "investing_out": 40_000}],
            },
        ],
    }
    fy_entry = {
        "fiscal_year": 2026,
        "status": "plan",
        "best": {"plan_year": 2026, "role": "plan"},
        "planned": None,
        "accounts": None,
    }
    ans = build_investments_answer_from_loaders(
        release={"label": "r1"},
        area={"ars": "999990000000"},
        fiscal_year=2026,
        fy_entry=fy_entry,
        load_task_lens=lambda py: task_tree if py == 2026 else None,
    )
    assert ans["default"]["check"]["status"] == "exceeds_root"
    by_slug = {u["slug"]: u["share"] for u in ans["default"]["units"]}
    # Shares must be 80k/100k = 0.8 and 40k/100k = 0.4 (NOT 80k/120k = 0.667).
    assert by_slug["unit-a"] == pytest.approx(0.8)
    assert by_slug["unit-b"] == pytest.approx(0.4)


def test_review_series_l4_r6_r7_r8_held_back_confirmation_rules() -> None:
    """L4 R6 (:313), R7 (:305), R8 (:271): confirming plan must match result, be clean, and match basis (not planning)."""
    from haushalt.caveats import (
        is_plan_column_confirmed_complete as _is_plan_column_confirmed_complete,
    )

    base_plan = {
        "plan_year": 2025,
        "document": {"held_back": 1, "held_back_tables": [{"statement": "result"}]},
        "totals": [
            {"fiscal_year": 2025, "role": "plan", "income": 100, "expenses": 80, "result": 20}
        ],
    }
    # R6: matching income & expenses but different result does NOT confirm.
    bad_result_peer = {
        "plan_year": 2026,
        "document": {"held_back": 0, "held_back_tables": []},
        "totals": [
            {
                "fiscal_year": 2025,
                "role": "previous_plan",
                "income": 100,
                "expenses": 80,
                "result": 15,
            }
        ],
    }
    assert not _is_plan_column_confirmed_complete(
        {"plans": [base_plan, bad_result_peer], "years": []}, 2025, 2025, "plan"
    )

    # R7: peer matching all three figures but having held-back result tables itself does NOT confirm.
    dirty_peer = {
        "plan_year": 2026,
        "document": {"held_back": 1, "held_back_tables": [{"statement": "result"}]},
        "totals": [
            {
                "fiscal_year": 2025,
                "role": "previous_plan",
                "income": 100,
                "expenses": 80,
                "result": 20,
            }
        ],
    }
    assert not _is_plan_column_confirmed_complete(
        {"plans": [base_plan, dirty_peer], "years": []}, 2025, 2025, "plan"
    )

    # R8: clean peer matching all three figures under `planning` role does NOT confirm a `plan` column.
    planning_peer = {
        "plan_year": 2024,
        "document": {"held_back": 0, "held_back_tables": []},
        "totals": [
            {"fiscal_year": 2025, "role": "planning", "income": 100, "expenses": 80, "result": 20}
        ],
    }
    assert not _is_plan_column_confirmed_complete(
        {"plans": [base_plan, planning_peer], "years": []}, 2025, 2025, "plan"
    )

    # Control: clean peer matching income, expenses, result under `previous_plan` DOES confirm.
    good_peer = {
        "plan_year": 2026,
        "document": {"held_back": 0, "held_back_tables": []},
        "totals": [
            {
                "fiscal_year": 2025,
                "role": "previous_plan",
                "income": 100,
                "expenses": 80,
                "result": 20,
            }
        ],
    }
    assert _is_plan_column_confirmed_complete(
        {"plans": [base_plan, good_peer], "years": []}, 2025, 2025, "plan"
    )


def test_review_series_l4_r9_doc_total_corrections_includes_non_result_on_root(
    sample_release: PublishedRelease,
) -> None:
    """L4 R9 (:2793): root `doc_total_corrections` counts all document corrections even when result count is 0."""
    fin_amend = CorrectionRow(
        kind="amend",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="financial",
        part=1,
        page=42,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=29,
        item_no=None,
        label="Baumaßnahmen",
        column_no=6,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=1_000,
        corrected_eur=2_000,
        note="Finanzplan-Druckfehler.",
    )
    docs = tuple(
        replace(d, corrections=(fin_amend,)) if d.plan_year == 2026 else d
        for d in sample_release.documents
    )
    series = get_series(replace(sample_release, documents=docs), sample_release.release.ars)
    root = next(n for n in series["nodes"] if n["id"] == "root")
    yr2026 = next(y for y in root["years"] if y["fiscal_year"] == 2026)
    assert yr2026["planned"]["corrected_count"] == 0
    assert yr2026["planned"]["doc_total_corrections"] == 1


def test_review_series_l4_r10_part_sparkline_falls_back_to_own_window() -> None:
    """L4 R10 (:3231): a part absent from the newest 10 navigable years uses its own present window."""
    from haushalt.series import build_series_answer_from_loaders

    # 12 navigable years (2015..2026): child area-old only exists in 2015 and 2016 (outside last 10: 2017..2026).
    years = list(range(2015, 2027))
    budget = {
        "plans": [
            {"plan_year": y, "document": {"sha256": f"{y:064d}", "held_back": 0}} for y in years
        ],
        "years": [
            {
                "fiscal_year": y,
                "status": "plan",
                "best": {
                    "plan_year": y,
                    "role": "plan",
                    "totals": {"income": 100, "expenses": 100, "result": 0},
                },
                "planned": {
                    "plan_year": y,
                    "role": "plan",
                    "totals": {"income": 100, "expenses": 100, "result": 0},
                },
                "accounts": None,
            }
            for y in years
        ],
    }
    plans_by_year = {
        y: {
            "plan_year": y,
            "document": {"sha256": f"{y:064d}", "held_back": 0, "corrections": []},
            "supplements": [],
        }
        for y in years
    }
    task_trees: dict[int, dict[str, Any]] = {}
    for y in years:
        nodes: list[dict[str, Any]] = [
            {
                "id": "root",
                "kind": "root",
                "parent": None,
                "code": None,
                "label": "Gesamt",
                "figures": [
                    {"fiscal_year": y, "role": "plan", "income": 100, "expenses": 100, "result": 0}
                ],
            },
            {
                "id": "area-1",
                "kind": "area",
                "parent": "root",
                "code": "1",
                "label": "Verwaltung",
                "figures": [
                    {"fiscal_year": y, "role": "plan", "income": 100, "expenses": 100, "result": 0}
                ],
            },
        ]
        if y in (2015, 2016):
            nodes.append(
                {
                    "id": "area-9",
                    "kind": "area",
                    "parent": "root",
                    "code": "9",
                    "label": "Historischer Bereich",
                    "figures": [
                        {
                            "fiscal_year": y,
                            "role": "plan",
                            "income": 10,
                            "expenses": 50,
                            "result": -40,
                        }
                    ],
                }
            )
        task_trees[y] = {"lens": "task", "nodes": nodes}

    series = build_series_answer_from_loaders(
        release={"label": "r1"},
        area={"ars": "999990000000"},
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year=task_trees,
        accounts_docs_by_year={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    root = next(n for n in series["nodes"] if n["id"] == "root")
    old_part = next(p for p in root["parts"] if p["id"] == "area-9")
    assert [(pt["fiscal_year"], pt["amount_eur"]) for pt in old_part["sparkline_points"]] == [
        (2015, 50),
        (2016, 50),
    ]


def test_review_series_l4_r11_level_target_is_root_fallback() -> None:
    """L4 R11 (:2216): `_resolve_trend_level_target` marks `is_root_fallback=True` when node lacks a subpage."""
    from haushalt.series import _index_lens_tree, _resolve_trend_level_target

    tree_2026 = _index_lens_tree(
        {
            "lens": "task",
            "nodes": [
                {"id": "root", "kind": "root", "parent": None, "label": "Gesamt"},
                {"id": "area-1", "kind": "area", "parent": "root", "label": "Verwaltung"},
                {"id": "group-1-1", "kind": "group", "parent": "area-1", "label": "Steuerung"},
            ],
        }
    )
    assert tree_2026 is not None
    fy = {
        "fiscal_year": 2026,
        "best": {"plan_year": 2026, "role": "plan"},
        "planned": None,
    }
    # area-1 has child group-1-1 -> not a fallback.
    assert _resolve_trend_level_target({2026: tree_2026}, fy, "area-1")["is_root_fallback"] is False
    # area-9 is absent in 2026 -> falls back to root.
    assert _resolve_trend_level_target({2026: tree_2026}, fy, "area-9")["is_root_fallback"] is True


def test_review_series_l4_r12_supplement_changing_only_income_marks_root_supplemented() -> None:
    """L4 R12 (:2914): a supplement changing only income/result (not expenses) still marks root supplemented."""
    from haushalt.series import build_series_answer_from_loaders

    budget = {
        "plans": [{"plan_year": 2026, "document": {"sha256": "a" * 64, "held_back": 0}}],
        "years": [
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {
                    "plan_year": 2026,
                    "role": "plan",
                    "totals": {"income": 120, "expenses": 100, "result": 20},
                },
                "planned": {
                    "plan_year": 2026,
                    "role": "plan",
                    "totals": {"income": 120, "expenses": 100, "result": 20},
                },
                "accounts": None,
            }
        ],
    }
    plans_by_year = {
        2026: {
            "plan_year": 2026,
            "document": {"sha256": "a" * 64, "held_back": 0, "corrections": []},
            "supplements": [{"number": 1}],
        }
    }
    task_trees = {
        2026: {
            "lens": "task",
            "nodes": [
                {
                    "id": "root",
                    "kind": "root",
                    "parent": None,
                    "code": None,
                    "label": "Gesamt",
                    "figures": [
                        {
                            "fiscal_year": 2026,
                            "role": "plan",
                            "income": 120,
                            "expenses": 100,
                            "result": 20,
                            "replaced": {
                                "income": 110,
                                "expenses": 100,
                                "result": 10,
                                "supplement": 1,
                            },
                        }
                    ],
                }
            ],
        }
    }
    series = build_series_answer_from_loaders(
        release={"label": "r1"},
        area={"ars": "999990000000"},
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year=task_trees,
        accounts_docs_by_year={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    root = next(n for n in series["nodes"] if n["id"] == "root")
    yr2026 = root["years"][0]
    assert yr2026["planned"]["supplement_changed"] is True
    assert yr2026["planned"]["supplement_number"] == 1
    assert root["supplemented_result_plan_years"] == [2026]


def test_review_series_l4_r13_prev_year_no_other_basis_fallback_when_year_has_same_basis() -> None:
    """L4 R13 (:1892): prev_year only falls back to other basis when the year lacks the same basis."""
    from haushalt.series import _index_lens_tree, _resolve_year_before

    # Year 2024 HAS actuals in plan 2026 (where area-2 is missing) and ALSO has plan figures in plan 2024 (where area-2 exists).
    # When comparing area-2 on actual basis for 2025 -> prev_year 2024, 2024 HAS actuals for the budget,
    # so missing area-2 in actuals must NOT silently fall back to 2024 plan!
    budget = {
        "years": [
            {
                "fiscal_year": 2024,
                "status": "actual",
                "best": {"plan_year": 2026, "role": "actual"},
                "planned": {"plan_year": 2024, "role": "plan"},
                "accounts": None,
            },
            {
                "fiscal_year": 2025,
                "status": "actual",
                "best": {"plan_year": 2026, "role": "actual"},
                "planned": {"plan_year": 2025, "role": "plan"},
                "accounts": None,
            },
        ]
    }
    plan_2026 = {
        "plan_year": 2026,
        "document": {"sha256": "a" * 64, "held_back": 0, "corrections": []},
        "totals": [
            {"fiscal_year": 2024, "role": "actual", "income": 100, "expenses": 100, "result": 0},
            {"fiscal_year": 2025, "role": "actual", "income": 110, "expenses": 110, "result": 0},
        ],
        "supplements": [],
    }
    plan_2024 = {
        "plan_year": 2024,
        "document": {"sha256": "b" * 64, "held_back": 0, "corrections": []},
        "totals": [
            {"fiscal_year": 2024, "role": "plan", "income": 90, "expenses": 90, "result": 0},
        ],
        "supplements": [],
    }
    idx_2026 = _index_lens_tree(
        {
            "lens": "task",
            "nodes": [
                {"id": "root", "kind": "root", "parent": None, "label": "Gesamt", "figures": []},
                {
                    "id": "area-2",
                    "kind": "area",
                    "parent": "root",
                    "label": "Schule",
                    "figures": [
                        {
                            "fiscal_year": 2025,
                            "role": "actual",
                            "income": 0,
                            "expenses": 50,
                            "result": -50,
                        }
                    ],
                },
            ],
        }
    )
    idx_2024 = _index_lens_tree(
        {
            "lens": "task",
            "nodes": [
                {"id": "root", "kind": "root", "parent": None, "label": "Gesamt", "figures": []},
                {
                    "id": "area-2",
                    "kind": "area",
                    "parent": "root",
                    "label": "Schule",
                    "figures": [
                        {
                            "fiscal_year": 2024,
                            "role": "plan",
                            "income": 0,
                            "expenses": 40,
                            "result": -40,
                        }
                    ],
                },
            ],
        }
    )
    assert idx_2026 is not None and idx_2024 is not None
    res = _resolve_year_before(
        idx_2026.by_id["area-2"],
        page_plan_year=2026,
        page_plan=plan_2026,
        page_index=idx_2026,
        fiscal_year=2025,
        current_basis="actual",
        budget=budget,
        plans_by_year={2026: plan_2026, 2024: plan_2024},
        task_indexes={2026: idx_2026, 2024: idx_2024},
        accounts_docs_by_year={},
        current_expenses=50,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert res["comparable"] is False
    assert res["basis"] is None


def test_review_series_l4_r14_move_target_outside_released_plans() -> None:
    """L4 R14 (:2475): a moved_to target in a plan year outside the release keeps to_year/to_key with null slug/name."""
    from haushalt.series import _collect_unit_links, _index_lens_tree

    idx_2025 = _index_lens_tree(
        {
            "lens": "task",
            "nodes": [
                {"id": "root", "kind": "root", "parent": None, "label": "Gesamt"},
                {
                    "id": "unit-1",
                    "kind": "unit",
                    "parent": "root",
                    "label": "Strandbad",
                    "unit": {
                        "slug": "produktbudget-120201",
                        "name": "Strandbad",
                        "moved_to": {"year": 2027, "key": "440104", "slug": None},
                    },
                },
            ],
        }
    )
    assert idx_2025 is not None
    links = _collect_unit_links(
        {2025: {"plan_year": 2025, "document": {"corrections": []}}},
        {2025: idx_2025},
    )
    assert links == [
        {
            "kind": "moved_to",
            "plan_year": 2025,
            "from_unit_slug": "produktbudget-120201",
            "from_unit_name": "Strandbad",
            "to_year": 2027,
            "to_unit_slug": None,
            "to_key": "440104",
            "to_unit_name": None,
        }
    ]


def test_review_series_l4_r15_latest_supplement_number_picks_highest() -> None:
    """L4 R15 (:263): `_latest_supplement_number` returns the highest integer number regardless of order."""
    from haushalt.series import _latest_supplement_number

    assert _latest_supplement_number(None) is None
    assert _latest_supplement_number([]) is None
    assert _latest_supplement_number([{"number": 1}, {"number": 3}, {"number": 2}]) == 3


def test_review_1_l4_load_release_reads_non_empty_result_diffs_and_printed_unit_slug() -> None:
    """Review 1 L4: load_release populates whole_budget_diffs and printed_unit_slug with values."""
    from datetime import UTC, datetime

    from haushalt.answers import load_release

    now = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
    ars = "999990000000"
    doc_sha = "a" * 64
    result_diff = {
        "measure": "income",
        "units_eur": 100_000,
        "printed_eur": 105_000,
        "diff_eur": 5_000,
    }
    tov_verdict = {
        "unit_slug": "produktbudget-61100",
        "statement": "result",
        "part": 1,
        "row": 1,
        "item": "4013000",
        "fiscal_year": 2026,
        "within_precision": True,
    }

    class _FakeCur:
        def __init__(self) -> None:
            self._rows: list[tuple[Any, ...]] = []
            self._one: tuple[Any, ...] | None = None

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_a: Any) -> bool:
            return False

        def execute(self, sql: str, _params: Any = ()) -> _FakeCur:
            q = " ".join(sql.split())
            self._rows = []
            self._one = None
            if "FROM published.release" in q:
                self._one = (
                    1,
                    "haushalt",
                    "2026-12-24.1",
                    now,
                    "CC-BY-4.0",
                    ars,
                    "Musterstadt",
                    None,
                )
            elif "FROM information_schema.tables" in q or "FROM information_schema.columns" in q:
                self._one = (1,)
            elif "FROM published.haushalt_document" in q:
                self._rows = [
                    (
                        2026,
                        "budget_plan",
                        "Plan 2026",
                        "https://example.invalid/p.pdf",
                        doc_sha,
                        10,
                        now,
                        1,
                        0,
                        None,
                        None,
                    )
                ]
            elif "FROM published.haushalt_correction" in q:
                self._rows = [
                    (
                        2026,
                        doc_sha,
                        "refile",
                        "produktgruppe-112",
                        "Produktgruppe",
                        "112",
                        "Ziel",
                        "result",
                        1,
                        42,
                        "Produktgruppe",
                        "111",
                        "Gemeinsamer Titel",
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        "Umgehängt",
                        "Refiled",
                        False,
                        "1.1.1",
                        "1-11-produktgruppe-111",
                    )
                ]
            elif "FROM published.haushalt_result_check" in q:
                self._rows = [(f"{ars} ", 2024, "default", 2026, "actual", [result_diff])]
            elif "FROM published.haushalt_supplement_check" in q:
                self._rows = [
                    (
                        f"{ars} ",
                        2026,
                        1,
                        "verified",
                        "verified",
                        "verified",
                        "unchanged",
                        1,
                        0,
                        1,
                        1,
                        0,
                        1,
                        [tov_verdict],
                    )
                ]
            elif "FROM published.haushalt_topic_release" in q:
                self._one = (0,)
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._one

    class _FakeConn:
        def cursor(self) -> _FakeCur:
            return _FakeCur()

    loaded = load_release(_FakeConn(), "latest", profile=SCHLESWIG_HOLSTEIN)  # type: ignore[arg-type]
    assert len(loaded.result_checks) == 1
    assert loaded.result_checks[0].whole_budget_diffs == (result_diff,)
    assert len(loaded.documents) == 1
    assert len(loaded.documents[0].corrections) == 1
    assert loaded.documents[0].corrections[0].printed_unit_slug == "1-11-produktgruppe-111"
    assert len(loaded.supplement_checks) == 1
    assert loaded.supplement_checks[0].tax_overview_verdicts == (tov_verdict,)


def test_series_tax_and_levy_history_matches_contract_and_computes_summaries(
    haushalt_openapi_spec: Path,
) -> None:
    """Req 4: getSeries precomputes municipal tax/levy series, unbroken tails, diffs, and rankings."""
    from haushalt.freeze import load_contract_validator
    from haushalt.series import build_series_answer_from_loaders

    ars = "999990000000"
    release = {
        "label": "2026-12-25.1",
        "released_at": "2026-12-25T00:00:00Z",
        "licence": "CC-BY-4.0",
    }
    area = {"ars": ars, "name": "Musterstadt"}
    doc_sha = "a" * 64
    budget = {
        "release": release,
        "area": area,
        "plans": [],
        "years": [
            {
                "fiscal_year": 2024,
                "status": "actual",
                "best": {"plan_year": 2024, "role": "plan", "totals": {}},
                "planned": {"plan_year": 2024, "role": "plan", "totals": {}},
                "accounts": {"totals": {"income": 1000, "expenses": 900, "result": 100}},
            }
        ],
    }
    tax_overview = {
        "release": release,
        "area": area,
        "years": [2018, 2019, 2024, 2026],
        "breaks": [
            {
                "fiscal_year": 2019,
                "kind": "accounting_basis",
                "text_de": "Umstellung auf Doppik 2019.",
                "text_en": "Switch to double-entry accounting in 2019.",
                "footnote": "1) Kameralistik",
                "document_sha256": doc_sha,
                "page": 5,
            }
        ],
        "lines": [
            {
                "code": "grundsteuer_b",
                "label_de": "Grundsteuer B",
                "label_en": "Property tax B",
                "account": "4013000",
                "values": [
                    {
                        "fiscal_year": 2018,
                        "kind": "result",
                        "amount_eur": 1_500_000,
                        "precision_eur": 1000,
                    },
                    {
                        "fiscal_year": 2019,
                        "kind": "result",
                        "amount_eur": 1_600_000,
                        "precision_eur": 1000,
                    },
                    {
                        "fiscal_year": 2026,
                        "kind": "plan",
                        "amount_eur": 2_100_000,
                        "precision_eur": 1000,
                    },
                ],
            },
            {
                "code": "gewerbesteuer",
                "label_de": "Gewerbesteuer",
                "label_en": "Trade tax",
                "account": "4014000",
                "values": [
                    {
                        "fiscal_year": 2019,
                        "kind": "result",
                        "amount_eur": 2_500_000,
                        "precision_eur": 1000,
                    },
                    {
                        "fiscal_year": 2026,
                        "kind": "plan",
                        "amount_eur": 3_000_000,
                        "precision_eur": 1000,
                    },
                ],
            },
            {
                "code": "einkommensteuer_anteil",
                "label_de": "Gemeindeanteil an der Einkommensteuer",
                "label_en": "Municipal share of income tax",
                "account": "4021000",
                "values": [
                    {
                        "fiscal_year": 2019,
                        "kind": "result",
                        "amount_eur": 4_100_000,
                        "precision_eur": 1000,
                    },
                ],
            },
            {
                "code": "umsatzsteuer_anteil",
                "label_de": "Gemeindeanteil an der Umsatzsteuer",
                "label_en": "Municipal share of turnover tax",
                "account": "4022000",
                "values": [],
            },
            {
                "code": "schluesselzuweisungen",
                "label_de": "Schlüsselzuweisungen",
                "label_en": "Key grants",
                "account": "411",
                "values": [
                    {
                        "fiscal_year": 2018,
                        "kind": "result",
                        "amount_eur": 3_000_000,
                        "precision_eur": 1000,
                    },
                    {
                        "fiscal_year": 2019,
                        "kind": "result",
                        "amount_eur": 3_200_000,
                        "precision_eur": 1000,
                    },
                    {
                        "fiscal_year": 2024,
                        "kind": "result",
                        "amount_eur": 4_500_000,
                        "precision_eur": 1000,
                    },
                    {
                        "fiscal_year": 2026,
                        "kind": "plan",
                        "amount_eur": 4_800_000,
                        "precision_eur": 1000,
                    },
                ],
            },
            {
                "code": "kreisumlage",
                "label_de": "Kreisumlage",
                "label_en": "District levy",
                "account": "5372000",
                "values": [
                    {
                        "fiscal_year": 2018,
                        "kind": "result",
                        "amount_eur": 4_000_000,
                        "precision_eur": 1000,
                    },
                    {
                        "fiscal_year": 2019,
                        "kind": "result",
                        "amount_eur": 4_100_000,
                        "precision_eur": 1000,
                    },
                    {
                        "fiscal_year": 2024,
                        "kind": "result",
                        "amount_eur": 5_600_000,
                        "precision_eur": 1000,
                    },
                    {
                        "fiscal_year": 2026,
                        "kind": "plan",
                        "amount_eur": 5_900_000,
                        "precision_eur": 1000,
                    },
                ],
            },
        ],
    }
    accounts_2024 = {
        "fiscal_year": 2024,
        "columns": [
            {"fiscal_year": 2024, "role": "plan"},
            {"fiscal_year": 2024, "role": "actual"},
        ],
        "result": [
            {
                "block": "ordinary_income",
                "slug_de": "steuern",
                "slug_en": "taxes",
                "plain_de": "Steuern",
                "plain_en": "Taxes",
                "items": [
                    {"item": "4013000", "amounts": [1_900_000, 1_950_000]},
                    {"item": "4014000", "amounts": [2_700_000, 2_800_000]},
                    {"item": "4021000", "amounts": [4_900_000, 5_100_000]},
                    {"item": "4022000", "amounts": [400_000, 420_000]},
                ],
            },
            {
                "block": "ordinary_income",
                "slug_de": "zuweisungen",
                "slug_en": "grants",
                "plain_de": "Zuweisungen",
                "plain_en": "Grants",
                "items": [
                    # Prefix "411" must sum both 4111000 and 4112000.
                    {"item": "4111000", "amounts": [4_000_000, 4_200_120]},
                    {"item": "4112000", "amounts": [300_000, 300_230]},
                ],
            },
            {
                "block": "ordinary_expenses",
                "slug_de": "transfers",
                "slug_en": "transfers",
                "plain_de": "Transferaufwendungen",
                "plain_en": "Transfers",
                "items": [
                    {"item": "5372000", "amounts": [5_500_000, 5_599_600]},
                ],
            },
        ],
    }

    payload = build_series_answer_from_loaders(
        release=release,
        area=area,
        budget=budget,
        plans_by_year={},
        task_trees_by_plan_year={},
        accounts_docs_by_year={},
        tax_overview=tax_overview,
        accounts_by_year={2024: accounts_2024},
        profile=SCHLESWIG_HOLSTEIN,
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getSeries", f"/v1/budget/{ars}/series", payload)

    hist = payload["tax_and_levy_history"]
    by_subj = {ln["subject"]: ln for ln in hist["lines"]}

    # Prefix account "411" summed both 4111000 and 4112000; 2024 excluded from overview_only_results.
    kg = by_subj["key_grants"]
    assert kg["accounts_results"] == [
        {"fiscal_year": 2024, "amount_eur": 4_500_350, "precision_eur": 1, "kind": "actual"}
    ]
    assert [p["fiscal_year"] for p in kg["overview_only_results"]] == [2018, 2019]
    # Unbroken tail starts strictly at 2019 break (never compares 2018 -> 2024).
    assert kg["unbroken_tail"] == {
        "from_year": 2019,
        "from_amount_eur": 3_200_000,
        "to_year": 2024,
        "to_amount_eur": 4_500_350,
        "break_year": 2019,
        "has_span": True,
        "diff_eur": 1_300_350,
    }

    # Newest accounts tax ranking is sorted descending.
    assert hist["newest_accounts_tax_ranking"] == {
        "fiscal_year": 2024,
        "items": [
            {"subject": "income_tax", "code": "einkommensteuer_anteil", "amount_eur": 5_100_000},
            {"subject": "trade_tax", "code": "gewerbesteuer", "amount_eur": 2_800_000},
            {"subject": "property_tax_b", "code": "grundsteuer_b", "amount_eur": 1_950_000},
            {"subject": "turnover_tax", "code": "umsatzsteuer_anteil", "amount_eur": 420_000},
        ],
    }
    assert hist["newest_plan_tax_year"] == 2026

    # Shared-year diff between overview and annual accounts.
    assert hist["district_state_shared_year_diff"] == {
        "fiscal_year": 2024,
        "items": [
            {
                "subject": "key_grants",
                "code": "schluesselzuweisungen",
                "accounts_eur": 4_500_350,
                "overview_eur": 4_500_000,
                "diff_eur": 350,
            },
            {
                "subject": "district_levy",
                "code": "kreisumlage",
                "accounts_eur": 5_599_600,
                "overview_eur": 5_600_000,
                "diff_eur": -400,
            },
        ],
    }
    assert hist["district_state_summary"] == {
        "from_year": 2019,
        "to_year": 2024,
        "has_span": True,
        "key_grants_from_eur": 3_200_000,
        "key_grants_to_eur": 4_500_350,
        "district_levy_to_eur": 5_599_600,
    }
    assert hist["taxes_kind"] == {
        "slug_de": "steuern",
        "slug_en": "taxes",
        "plain_de": "Steuern",
        "plain_en": "Taxes",
    }
