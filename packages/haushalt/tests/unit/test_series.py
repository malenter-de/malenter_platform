"""Unit tests for cross-year series, comparisons, money flow, and investments answers."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.answers import (
    AmountRow,
    DocumentRow,
    FlowCheckRow,
    InvestmentCheckRow,
    ProblemError,
    PublishedRelease,
    ReleaseRow,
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
)

pytestmark = pytest.mark.unit


def _with_all_checks(rel: PublishedRelease) -> PublishedRelease:
    return replace(
        rel,
        income_checks=compute_income_checks(rel),
        flow_checks=compute_flow_checks(rel),
        investment_checks=compute_investment_checks(rel),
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

    # Area 2 exists in 2022 only -> newest_year_status reports missing_from / missing_in_plan.
    area2 = by_id["area-2"]
    assert area2["newest_year_status"] is not None
    assert area2["newest_year_status"]["kind"] in ("missing_from", "missing_in_plan")
    assert area2["newest_year_status"]["fiscal_year"] == 2026

    # Explicit unit links capture both moved_to and building_for.
    link_kinds = {
        (lk["kind"], lk["from_unit_slug"], lk["to_unit_slug"], lk["to_key"])
        for lk in series["unit_links"]
    }
    assert ("moved_to", "pb-11101", "pb-11102", "11102") in link_kinds
    assert ("building_for", "pb-11190", "pb-11102", None) in link_kinds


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

    # 2026 plan validates and exposes check row.
    inv_2026 = get_investments(combined, ars, 2026, require_stored_checks=True)
    validator.validate("getInvestments", f"/v1/budget/{ars}/investments/2026", inv_2026)
    assert inv_2026["default"]["check"]["status"] in ("exact", "undistributed", "unverified")

    # Simulate an exceeds_root stored check row.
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
        undistributed_eur=0,
        gap_eur=200,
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
    assert inv_exceeds["default"]["check"]["gap_eur"] == 200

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
        _verify_answer_blocks([("getFlow", "/v1/budget/999990000000/flow/2026", bad_payload)])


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
    rel = _with_all_checks(sample_release)
    ars = rel.release.ars
    flow = get_flow(rel, ars, 2026, require_stored_checks=True)
    assert "held_back_count" in flow["default"]
    assert isinstance(flow["default"]["held_back_count"], int)

    comp = get_comparisons(rel, ars, 2026)
    root_node = next(n for n in comp["default"]["lenses"]["task"]["nodes"] if n["id"] == "root")
    for field in (
        "current_plan_all_result_corrections",
        "current_plan_descendant_corrected_unit_slugs",
        "current_accounts_all_result_corrections",
        "current_accounts_descendant_corrected_unit_slugs",
        "current_income_corrected",
        "current_expenses_corrected",
        "current_result_corrected",
    ):
        assert field in root_node, f"Missing M1 field {field} on NodeComparison"
