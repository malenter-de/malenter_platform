"""Unit tests for ``haushalt.supplements_api`` and ``published.haushalt_supplement_check``."""

from __future__ import annotations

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
    get_supplements,
)
from haushalt.freeze import build_frozen_answers, freeze_release, load_contract_validator
from haushalt.income import compute_income_checks
from haushalt.release import ReleaseResult, format_release_summary
from haushalt.series import (
    compute_flow_checks,
    compute_investment_checks,
    compute_result_checks,
)
from haushalt.supplements_api import (
    build_supplements_answer,
    build_supplements_answer_from_loaders,
    compute_supplement_checks,
)

pytestmark = pytest.mark.unit


def _with_all_checks(rel: PublishedRelease) -> PublishedRelease:
    return replace(
        rel,
        income_checks=compute_income_checks(rel),
        flow_checks=compute_flow_checks(rel),
        investment_checks=compute_investment_checks(rel),
        result_checks=compute_result_checks(rel),
        supplement_checks=compute_supplement_checks(rel),
    )


def _sample_supplemented_release() -> PublishedRelease:
    """Build an in-memory release with one supplemented plan (2026) and one unsupplemented (2025)."""
    ars = "999990000000"
    now = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
    orig_2026_sha = "1" * 64
    supp_2026_sha = "2" * 64
    orig_2025_sha = "3" * 64

    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.1",
        released_at=now,
        licence="CC-BY-4.0",
        ars=ars,
        area_name="Musterstadt",
        note=None,
    )
    docs = (
        DocumentRow(
            plan_year=2026,
            kind="budget_plan",
            title="Haushaltsplan 2026",
            official_url="https://example.invalid/plan-2026.pdf",
            sha256=orig_2026_sha,
            pages=120,
            fetched_at=now,
            tables=4,
            held_back=0,
        ),
        DocumentRow(
            plan_year=2026,
            kind="supplementary_budget",
            title="1. Nachtragshaushalt 2026",
            official_url="https://example.invalid/nachtrag-1-2026.pdf",
            sha256=supp_2026_sha,
            pages=24,
            fetched_at=now,
            tables=2,
            held_back=0,
            supplement=1,
            source_date="2026-11-15",
        ),
        DocumentRow(
            plan_year=2025,
            kind="budget_plan",
            title="Haushaltsplan 2025",
            official_url="https://example.invalid/plan-2025.pdf",
            sha256=orig_2025_sha,
            pages=100,
            fetched_at=now,
            tables=2,
            held_back=0,
        ),
    )
    units = (
        UnitRow(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
        UnitRow(
            2026,
            "produktbudget-11101",
            "Produktbudget",
            "11101",
            "1.1.1.01",
            "Steuerung",
            "gesamtbudget",
        ),
        UnitRow(
            2026,
            "produktbudget-61100",
            "Produktbudget",
            "61100",
            "6.1.1.00",
            "Steuern und allgemeine Zuweisungen",
            "gesamtbudget",
        ),
        UnitRow(2025, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
        UnitRow(
            2025,
            "produktbudget-11101",
            "Produktbudget",
            "11101",
            "1.1.1.01",
            "Steuerung",
            "gesamtbudget",
        ),
    )

    def _amt(
        *,
        plan_year: int,
        statement: str,
        unit_slug: str,
        pos: int,
        row_no: int,
        item_no: str | None,
        breakdown: bool | None,
        is_total: bool,
        label: str,
        col_no: int,
        kind: str,
        fy: int | None,
        amount_eur: int,
        sha: str,
        page: int | None,
        supplement: int | None = None,
        replaced_amount_eur: int | None = None,
        replaced_sha: str | None = None,
        replaced_page: int | None = None,
    ) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=plan_year,
            statement=statement,
            unit_slug=unit_slug,
            part=1,
            position=pos,
            row_no=row_no,
            item_no=item_no,
            breakdown=breakdown,
            is_total=is_total,
            account_groups=(),
            label=label,
            column_no=col_no,
            kind=kind,
            fiscal_year=fy,
            amount_eur=amount_eur,
            check_status="exact",
            document_sha256=sha,
            page=page,
            supplement=supplement,
            replaced_amount_eur=replaced_amount_eur,
            replaced_document_sha256=replaced_sha,
            replaced_page=replaced_page,
        )

    amounts = (
        # Unit 11101 (2026 result, supplemented: expenses raised 100k -> 120k, printed on p.14 vs p.40)
        _amt(
            plan_year=2026,
            statement="result",
            unit_slug="produktbudget-11101",
            pos=1,
            row_no=1,
            item_no=None,
            breakdown=None,
            is_total=False,
            label="Steuern",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=10_000,
            sha=orig_2026_sha,
            page=40,
        ),
        _amt(
            plan_year=2026,
            statement="result",
            unit_slug="produktbudget-11101",
            pos=2,
            row_no=10,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Ertraege",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=10_000,
            sha=orig_2026_sha,
            page=40,
        ),
        _amt(
            plan_year=2026,
            statement="result",
            unit_slug="produktbudget-11101",
            pos=3,
            row_no=11,
            item_no=None,
            breakdown=None,
            is_total=False,
            label="Personalaufwendungen",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=120_000,
            sha=supp_2026_sha,
            page=14,
            supplement=1,
            replaced_amount_eur=100_000,
            replaced_sha=orig_2026_sha,
            replaced_page=40,
        ),
        _amt(
            plan_year=2026,
            statement="result",
            unit_slug="produktbudget-11101",
            pos=4,
            row_no=18,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Aufwendungen",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=120_000,
            sha=supp_2026_sha,
            page=14,
            supplement=1,
            replaced_amount_eur=100_000,
            replaced_sha=orig_2026_sha,
            replaced_page=40,
        ),
        _amt(
            plan_year=2026,
            statement="result",
            unit_slug="produktbudget-11101",
            pos=5,
            row_no=26,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Ergebnis",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=-110_000,
            sha=supp_2026_sha,
            page=14,
            supplement=1,
            replaced_amount_eur=-90_000,
            replaced_sha=orig_2026_sha,
            replaced_page=40,
        ),
        # Unit 11101 (2026 financial, supplemented: investing_out 50k -> 80k, commitment 10k -> 25k)
        _amt(
            plan_year=2026,
            statement="financial",
            unit_slug="produktbudget-11101",
            pos=1,
            row_no=26,
            item_no=None,
            breakdown=None,
            is_total=False,
            label="Auszahlungen fuer Baumaßnahmen",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=80_000,
            sha=supp_2026_sha,
            page=15,
            supplement=1,
            replaced_amount_eur=50_000,
            replaced_sha=orig_2026_sha,
            replaced_page=41,
        ),
        _amt(
            plan_year=2026,
            statement="financial",
            unit_slug="produktbudget-11101",
            pos=2,
            row_no=34,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Summe Investitionsauszahlungen",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=80_000,
            sha=supp_2026_sha,
            page=15,
            supplement=1,
            replaced_amount_eur=50_000,
            replaced_sha=orig_2026_sha,
            replaced_page=41,
        ),
        _amt(
            plan_year=2026,
            statement="financial",
            unit_slug="produktbudget-11101",
            pos=2,
            row_no=34,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Summe Investitionsauszahlungen",
            col_no=2,
            kind="commitment",
            fy=None,
            amount_eur=25_000,
            sha=supp_2026_sha,
            page=15,
            supplement=1,
            replaced_amount_eur=10_000,
            replaced_sha=orig_2026_sha,
            replaced_page=41,
        ),
        # Unit 61100 (2026 result, unchanged)
        _amt(
            plan_year=2026,
            statement="result",
            unit_slug="produktbudget-61100",
            pos=1,
            row_no=1,
            item_no=None,
            breakdown=None,
            is_total=False,
            label="Steuern",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=200_000,
            sha=orig_2026_sha,
            page=80,
        ),
        _amt(
            plan_year=2026,
            statement="result",
            unit_slug="produktbudget-61100",
            pos=2,
            row_no=10,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Ertraege",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=200_000,
            sha=orig_2026_sha,
            page=80,
        ),
        _amt(
            plan_year=2026,
            statement="result",
            unit_slug="produktbudget-61100",
            pos=3,
            row_no=18,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Aufwendungen",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=0,
            sha=orig_2026_sha,
            page=80,
        ),
        _amt(
            plan_year=2026,
            statement="result",
            unit_slug="produktbudget-61100",
            pos=4,
            row_no=26,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Ergebnis",
            col_no=1,
            kind="plan",
            fy=2026,
            amount_eur=200_000,
            sha=orig_2026_sha,
            page=80,
        ),
        # Unit 11101 (2025 unsupplemented)
        _amt(
            plan_year=2025,
            statement="result",
            unit_slug="produktbudget-11101",
            pos=1,
            row_no=10,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Ertraege",
            col_no=1,
            kind="plan",
            fy=2025,
            amount_eur=90_000,
            sha=orig_2025_sha,
            page=10,
        ),
        _amt(
            plan_year=2025,
            statement="result",
            unit_slug="produktbudget-11101",
            pos=2,
            row_no=18,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Aufwendungen",
            col_no=1,
            kind="plan",
            fy=2025,
            amount_eur=95_000,
            sha=orig_2025_sha,
            page=10,
        ),
        _amt(
            plan_year=2025,
            statement="result",
            unit_slug="produktbudget-11101",
            pos=3,
            row_no=26,
            item_no=None,
            breakdown=None,
            is_total=True,
            label="Ergebnis",
            col_no=1,
            kind="plan",
            fy=2025,
            amount_eur=-5_000,
            sha=orig_2025_sha,
            page=10,
        ),
    )

    return _with_all_checks(
        PublishedRelease(
            release=release,
            documents=docs,
            units=units,
            amounts=amounts,
        )
    )


def test_supplements_answer_overall_units_tables_nodes_and_contract(
    haushalt_openapi_spec: Path,
) -> None:
    """getSupplements returns validated before/after overall, unit, table, node and trend data."""
    rel = _sample_supplemented_release()
    ars = rel.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    payload = get_supplements(rel, ars, require_stored_checks=True)
    validator.validate("getSupplements", f"/v1/budget/{ars}/supplements", payload)

    # Checks cover BOTH released plan years (2026 supplemented, 2025 none).
    checks_by_year = {c["plan_year"]: c for c in payload["checks"]}
    assert set(checks_by_year) == {2025, 2026}
    assert checks_by_year[2025]["status"] == "none"
    assert checks_by_year[2025]["supplement_count"] == 0
    assert checks_by_year[2026]["supplement_count"] == 1
    assert checks_by_year[2026]["changed_units_count"] == 2
    assert checks_by_year[2026]["changed_tables_count"] == 2
    assert checks_by_year[2026]["dropped_items_count"] == 0

    # Only supplemented plan year 2026 appears in plans[].
    assert [p["plan_year"] for p in payload["plans"]] == [2026]
    p2026 = payload["plans"][0]
    assert p2026["result_changed"] is True
    assert p2026["financial_changed"] is True
    assert p2026["investments_changed"] is True
    assert p2026["commitments_changed"] is True
    assert p2026["commitment"]["row"]["original_eur"] == 10_000
    assert p2026["commitment"]["row"]["in_force_eur"] == 25_000
    assert p2026["commitment"]["row"]["diff_eur"] == 15_000

    # Overall result rows reflect 100k -> 120k expenses (+20k).
    res_rows = {r["key"]: r for r in p2026["result_totals"]["rows"]}
    assert res_rows["expenses"]["original_eur"] == 100_000
    assert res_rows["expenses"]["in_force_eur"] == 120_000
    assert res_rows["expenses"]["diff_eur"] == 20_000
    assert res_rows["expenses"]["diff_share"] == pytest.approx(0.2)
    assert res_rows["result"]["signed"] is True
    assert res_rows["result"]["diff_share"] is None

    # Changed units include task unit 11101 (task_area_code "1") and dept-only gesamtbudget.
    assert len(p2026["changed_units"]) == 2
    by_slug = {u["slug"]: u for u in p2026["changed_units"]}
    u = by_slug["produktbudget-11101"]
    assert u["in_task_lens"] is True
    assert u["task_area_code"] == "1"
    assert u["max_abs_delta_eur"] == 30_000
    assert {c["measure_key"] for c in u["changes"]} == {
        "expenses",
        "result",
        "investing_in",
        "investing_out",
        "commitment",
    }
    assert by_slug["gesamtbudget"]["in_task_lens"] is False
    assert by_slug["gesamtbudget"]["task_area_code"] is None

    # Per-unit table changes include printed supplement and original pages.
    u_detail = next(ud for ud in p2026["units"] if ud["slug"] == "produktbudget-11101")
    tbl_by_stmt = {t["statement"]: t for t in u_detail["tables"]}
    assert tbl_by_stmt["result"]["supplement_page"] == 14
    assert tbl_by_stmt["result"]["original_page"] == 40
    assert tbl_by_stmt["financial"]["supplement_page"] == 15
    assert tbl_by_stmt["financial"]["original_page"] == 41

    # Node column changes cover task root result_totals, children_expenses, and investment_units.
    root_nc = next(
        nc
        for nc in p2026["node_changes"]
        if nc["lens"] == "task" and nc["node_id"] == "root" and nc["fiscal_year"] == 2026
    )
    assert root_nc["result_totals"] is not None
    assert root_nc["children_expenses"] is not None
    assert root_nc["investment_units"] is not None
    assert [c["key"] for c in root_nc["investment_units"]["changes"]] == ["produktbudget-11101"]

    # Directory helper flag & multi-year overview/trend entries are populated.
    assert p2026["result_changed_columns"] == [{"fiscal_year": 2026, "role": "plan"}]
    assert len(payload["overview_years"]) == 1
    assert payload["overview_years"][0]["fiscal_year"] == 2026
    root_trend = next(tn for tn in payload["trend_nodes"] if tn["node_id"] == "root")
    assert len(root_trend["result_entries"]) == 2
    assert len(root_trend["investment_entries"]) == 1


def test_dropped_accounts_and_tax_overview_rounding_check_in_backend(
    haushalt_openapi_spec: Path,
) -> None:
    """Backend resolves dropped accounts and preliminary-report rounding precision checks."""
    validator = load_contract_validator(haushalt_openapi_spec)
    ars = "999990000000"
    release = {
        "label": "2026-12-24.1",
        "released_at": "2026-12-24T10:00:00Z",
        "licence": "CC-BY-4.0",
    }
    area = {"ars": ars, "name": "Musterstadt"}
    orig_doc = {
        "plan_year": 2026,
        "kind": "budget_plan",
        "title": "Haushaltsplan 2026",
        "official_url": "https://example.invalid/plan-2026.pdf",
        "sha256": "1" * 64,
        "pages": 100,
        "fetched_at": "2026-01-10T08:00:00Z",
        "tables": 1,
        "held_back": 0,
    }
    supp_ref = {
        "number": 1,
        "title": "1. Nachtrag 2026",
        "official_url": "https://example.invalid/nachtrag-1-2026.pdf",
        "sha256": "2" * 64,
        "pages": 12,
        "source_date": "2026-11-15",
    }
    plan_2026 = {
        "release": release,
        "area": area,
        "plan_year": 2026,
        "document": orig_doc,
        "supplements": [supp_ref],
        "columns": [{"fiscal_year": 2026, "role": "plan"}],
        "totals": [
            {
                "fiscal_year": 2026,
                "role": "plan",
                "income": 1_000_000,
                "expenses": 0,
                "result": 1_000_000,
            }
        ],
        "lenses": ["task"],
    }
    budget = {
        "release": release,
        "area": area,
        "plans": [
            {
                "plan_year": 2026,
                "document": orig_doc,
                "supplements": [supp_ref],
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "totals": plan_2026["totals"],
                "lenses": ["task"],
            }
        ],
        "years": [
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {
                    "plan_year": 2026,
                    "role": "plan",
                    "totals": {"income": 1_000_000, "expenses": 0, "result": 1_000_000},
                },
                "planned": None,
                "accounts": None,
            }
        ],
    }
    task_tree = {
        "release": release,
        "area": area,
        "plan_year": 2026,
        "lens": "task",
        "document": orig_doc,
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Gesamthaushalt",
                "code": None,
                "unit": None,
                "figures": plan_2026["totals"],
                "financial": [],
                "kinds": [],
                "financial_kinds": [],
            },
            {
                "id": "unit-61100",
                "parent": "root",
                "kind": "unit",
                "label": "Steuern",
                "code": "6.1.1.00",
                "unit": {
                    "slug": "produktbudget-61100",
                    "level": "Produktbudget",
                    "key": "61100",
                    "name": "Steuern",
                },
                "figures": plan_2026["totals"],
                "financial": [],
                "kinds": [],
                "financial_kinds": [],
            },
        ],
    }
    unit_detail = {
        "release": release,
        "area": area,
        "plan_year": 2026,
        "document": orig_doc,
        "supplements": [supp_ref],
        "unit": {
            "slug": "produktbudget-61100",
            "level": "Produktbudget",
            "key": "61100",
            "name": "Steuern",
        },
        "trails": {"task": ["root"], "department": []},
        "children": [],
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "pages": [80],
                "check": "exact",
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    # Item 4011000 dropped & filled by rounded tax overview within 1,000 EUR precision (unchanged!)
                    {
                        "row": 1,
                        "block": "ordinary_income",
                        "item": "4011000",
                        "breakdown": True,
                        "total": False,
                        "groups": ["40"],
                        "label": "Grundsteuer A",
                        "display_label": "Grundsteuer A",
                        "label_truncated": False,
                        "page": 80,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 45_400,
                                "supplement": 1,
                                "supplement_document_sha256": "2" * 64,
                                "supplement_page": 16,
                                "document_sha256": "1" * 64,
                                "page": 80,
                            }
                        ],
                    },
                    # Item 4013000 dropped & filled by rounded tax overview BEYOND 1,000 EUR precision (changed!)
                    {
                        "row": 1,
                        "block": "ordinary_income",
                        "item": "4013000",
                        "breakdown": True,
                        "total": False,
                        "groups": ["40"],
                        "label": "Gewerbesteuer",
                        "display_label": "Gewerbesteuer",
                        "label_truncated": False,
                        "page": 80,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 500_000,
                                "supplement": 1,
                                "supplement_document_sha256": "2" * 64,
                                "supplement_page": 16,
                                "document_sha256": "1" * 64,
                                "page": 80,
                            }
                        ],
                    },
                    # Item 4021000 dropped with NO tax overview entry -> reported as dropped change!
                    {
                        "row": 1,
                        "block": "ordinary_income",
                        "item": "4021000",
                        "breakdown": True,
                        "total": False,
                        "groups": ["40"],
                        "label": "Hundesteuer",
                        "display_label": "Hundesteuer",
                        "label_truncated": False,
                        "page": 80,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 30_000,
                                "supplement": 1,
                                "supplement_document_sha256": "2" * 64,
                                "supplement_page": 16,
                                "document_sha256": "1" * 64,
                                "page": 80,
                            }
                        ],
                    },
                ],
            }
        ],
    }
    income_2026 = {
        "default": {
            "general_finance_unit_slugs": ["produktbudget-61100"],
            "kinds": [
                {
                    "row": 1,
                    "slug_en": "taxes",
                    "tax_overview_source": {
                        "precision_eur": 1000,
                        "unit_slugs": ["produktbudget-61100"],
                        "known_accounts": [
                            {"item": "4011000", "amount_eur": 45_000},
                            {"item": "4013000", "amount_eur": 560_000},
                        ],
                    },
                }
            ],
            "levies": None,
        },
        "planned": None,
    }

    payload = build_supplements_answer_from_loaders(
        release=release,
        area=area,
        budget=budget,
        plans_by_year={2026: plan_2026},
        task_trees_by_plan_year={2026: task_tree},
        dept_trees_by_plan_year={},
        orig_plans_by_year={},
        orig_task_trees_by_plan_year={},
        orig_dept_trees_by_plan_year={},
        income_by_year={2026: income_2026},
        load_unit=lambda py, slug: (
            unit_detail if (py, slug) == (2026, "produktbudget-61100") else None
        ),
    )
    validator.validate("getSupplements", f"/v1/budget/{ars}/supplements", payload)

    chk = payload["plans"][0]["check"]
    assert chk["dropped_items_count"] == 3
    assert chk["tax_overview_changed_count"] == 1
    assert chk["tax_overview_unchanged_count"] == 1

    tbl = payload["plans"][0]["units"][0]["tables"][0]
    assert {d["item"] for d in tbl["dropped_accounts"]} == {"4011000", "4013000", "4021000"}
    by_item_dropped = {d["item"]: d for d in tbl["dropped_accounts"]}
    assert by_item_dropped["4011000"]["within_tax_overview_precision"] is True
    assert by_item_dropped["4013000"]["within_tax_overview_precision"] is False
    assert by_item_dropped["4021000"]["tax_overview_replaced"] is False

    # 4011000 (within rounding precision) MUST be suppressed from changes; 4013000 and 4021000 MUST appear.
    changes_by_item = {c["item"]: c for c in tbl["changes"]}
    assert set(changes_by_item) == {"4013000", "4021000"}
    assert changes_by_item["4013000"]["is_tax_overview_rounded"] is True
    assert changes_by_item["4013000"]["in_force_eur"] == 560_000
    assert changes_by_item["4013000"]["diff_eur"] == 60_000
    assert changes_by_item["4021000"]["dropped"] is True
    assert changes_by_item["4021000"]["in_force_eur"] is None


def test_missing_supplement_checks_aborts_freeze_and_summary_reports_checks(
    tmp_path: Path,
) -> None:
    """Missing published.haushalt_supplement_check aborts freeze; release summary reports checks."""
    rel = _sample_supplemented_release()
    rel_missing = replace(rel, supplement_checks=())
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        build_supplements_answer(rel_missing, rel.release.ars, require_stored_checks=True)
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        freeze_release(rel_missing, tmp_path / "should_not_exist")
    assert not (tmp_path / "should_not_exist").exists()

    # Release summary names supplement checks with counts.
    res = ReleaseResult(
        released=True,
        release_id=1,
        label="2026-12-24.1",
        released_at=rel.release.released_at,
        released_by="tester",
        licence="CC-BY-4.0",
        note=None,
        out_dir=None,
        plans=(),
        supplement_checks=rel.supplement_checks,
    )
    summary = format_release_summary(res)
    assert "supplement checks: 2 plans (1 supplemented:" in summary
    assert "supplement 2026 (1 applied):" in summary
    assert "2 changed units" in summary


def test_freeze_reuses_plans_and_trees_with_get_supplements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L7 invariant still holds: freeze builds plans and lens trees once even with getSupplements."""
    from haushalt import freeze as freeze_mod

    rel = _sample_supplemented_release()
    plan_calls: list[int] = []
    lens_calls: list[tuple[int, str]] = []
    orig_plan_calls: list[int] = []
    orig_lens_calls: list[tuple[int, str]] = []

    real_get_plan = freeze_mod.get_plan
    real_get_lens = freeze_mod.get_lens
    real_get_orig_plan = freeze_mod.get_original_plan
    real_get_orig_lens = freeze_mod.get_original_lens

    def _cnt_plan(data: Any, ars: str, yr: int) -> Any:
        plan_calls.append(yr)
        return real_get_plan(data, ars, yr)

    def _cnt_lens(data: Any, ars: str, yr: int, lens: str, **kw: Any) -> Any:
        lens_calls.append((yr, lens))
        return real_get_lens(data, ars, yr, lens, **kw)

    def _cnt_orig_plan(data: Any, ars: str, yr: int) -> Any:
        orig_plan_calls.append(yr)
        return real_get_orig_plan(data, ars, yr)

    def _cnt_orig_lens(data: Any, ars: str, yr: int, lens: str, **kw: Any) -> Any:
        orig_lens_calls.append((yr, lens))
        return real_get_orig_lens(data, ars, yr, lens, **kw)

    monkeypatch.setattr(freeze_mod, "get_plan", _cnt_plan)
    monkeypatch.setattr(freeze_mod, "get_lens", _cnt_lens)
    monkeypatch.setattr(freeze_mod, "get_original_plan", _cnt_orig_plan)
    monkeypatch.setattr(freeze_mod, "get_original_lens", _cnt_orig_lens)

    answers = build_frozen_answers(rel)
    assert any(op == "getSupplements" for op, _, _ in answers)
    assert sorted(plan_calls) == [2025, 2026]
    assert sorted(lens_calls) == [
        (2025, "department"),
        (2025, "task"),
        (2026, "department"),
        (2026, "task"),
    ]
    assert orig_plan_calls == [2026]
    assert sorted(orig_lens_calls) == [(2026, "department"), (2026, "task")]


def test_every_printed_unit_figure_and_overall_row_names_its_pages() -> None:
    """Review 1 M1: every printed unit figure and overall comparison row carries both pages."""
    from haushalt.answers import SupplementOverallRow

    rel = _sample_supplemented_release()
    ars = rel.release.ars
    orig_sha = "1" * 64
    supp_sha = "2" * 64

    # Replace 2026 gesamtbudget parent with a statutory Gesamthaushalt unit carrying overall result
    # rows (10/17/22, p.98/p.26) and unreplaced original financial rows across parts 1 & 2 (p.100/101),
    # plus supplement_overall rows on pages 26 and 30 (mirroring real Malente 2025/2026 plans).
    updated_units = (
        *(
            replace(u, parent_slug="gesamthaushalt")
            if u.plan_year == 2026 and u.slug == "gesamtbudget"
            else u
            for u in rel.units
        ),
        UnitRow(
            2026,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            None,
            is_whole_budget=True,
        ),
    )
    extra_amounts = (
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="result",
            unit_slug="gesamthaushalt",
            part=1,
            position=1,
            row_no=10,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Erträge",
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=210_000,
            check_status="exact",
            document_sha256=orig_sha,
            page=98,
        ),
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="result",
            unit_slug="gesamthaushalt",
            part=1,
            position=2,
            row_no=17,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Aufwendungen",
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=120_000,
            check_status="exact",
            document_sha256=supp_sha,
            page=26,
            supplement=1,
            replaced_amount_eur=100_000,
            replaced_document_sha256=orig_sha,
            replaced_page=98,
        ),
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="result",
            unit_slug="gesamthaushalt",
            part=1,
            position=3,
            row_no=22,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Jahresergebnis",
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=90_000,
            check_status="exact",
            document_sha256=supp_sha,
            page=26,
            supplement=1,
            replaced_amount_eur=110_000,
            replaced_document_sha256=orig_sha,
            replaced_page=98,
        ),
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="financial",
            unit_slug="gesamthaushalt",
            part=1,
            position=1,
            row_no=9,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Laufende Einzahlungen",
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=0,
            check_status="exact",
            document_sha256=orig_sha,
            page=100,
        ),
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="financial",
            unit_slug="gesamthaushalt",
            part=1,
            position=2,
            row_no=26,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Investitionseinzahlungen",
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=50_000,
            check_status="exact",
            document_sha256=orig_sha,
            page=100,
        ),
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="financial",
            unit_slug="gesamthaushalt",
            part=2,
            position=1,
            row_no=34,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Investitionsauszahlungen",
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=50_000,
            check_status="exact",
            document_sha256=orig_sha,
            page=101,
        ),
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="financial",
            unit_slug="gesamthaushalt",
            part=2,
            position=2,
            row_no=35,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Saldo Investitionen",
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=0,
            check_status="exact",
            document_sha256=orig_sha,
            page=101,
        ),
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="financial",
            unit_slug="gesamthaushalt",
            part=2,
            position=3,
            row_no=36,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Finanzierungssaldo",
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=0,
            check_status="exact",
            document_sha256=orig_sha,
            page=101,
        ),
    )
    supp_overall = (
        SupplementOverallRow(ars, 2026, "result", 1, 10, 1, "plan", 2026, 210_000, supp_sha, 26),
        SupplementOverallRow(ars, 2026, "result", 1, 17, 1, "plan", 2026, 120_000, supp_sha, 26),
        SupplementOverallRow(ars, 2026, "result", 1, 22, 1, "plan", 2026, 90_000, supp_sha, 26),
        SupplementOverallRow(ars, 2026, "financial", 1, 26, 1, "plan", 2026, 80_000, supp_sha, 29),
        SupplementOverallRow(ars, 2026, "financial", 1, 34, 1, "plan", 2026, 80_000, supp_sha, 30),
        SupplementOverallRow(ars, 2026, "financial", 1, 35, 1, "plan", 2026, 0, supp_sha, 30),
        SupplementOverallRow(ars, 2026, "financial", 1, 36, 1, "plan", 2026, 0, supp_sha, 30),
    )
    rel_full = _with_all_checks(
        replace(
            rel,
            units=updated_units,
            amounts=(*rel.amounts, *extra_amounts),
            supplement_overall=supp_overall,
        )
    )

    answer = build_supplements_answer(rel_full, ars, require_stored_checks=True)
    plan26 = answer["plans"][0]

    # 1. Unit changes carry per-figure pages even when result (p.14/40) and financial (p.15/41)
    #    are printed on different pages.
    unit = next(u for u in plan26["changed_units"] if u["slug"] == "produktbudget-11101")
    by_key = {c["measure_key"]: c for c in unit["changes"]}
    assert by_key["expenses"]["original_page"] == 40
    assert by_key["expenses"]["supplement_page"] == 14
    assert by_key["result"]["original_page"] == 40
    assert by_key["result"]["supplement_page"] == 14
    assert by_key["investing_out"]["original_page"] == 41
    assert by_key["investing_out"]["supplement_page"] == 15
    assert by_key["commitment"]["original_page"] == 41
    assert by_key["commitment"]["supplement_page"] == 15

    # 2. Whole-budget result and financial comparison rows carry per-row original and supplement pages
    #    even when the financial plan spans two pages (p.100/29 for row 26, p.101/30 for rows 34-36).
    res_rows = {r["key"]: r for r in plan26["result_totals"]["rows"]}
    assert res_rows["expenses"]["original_page"] == 98
    assert res_rows["expenses"]["supplement_page"] == 26
    assert res_rows["result"]["original_page"] == 98
    assert res_rows["result"]["supplement_page"] == 26

    fin_rows = {r["key"]: r for r in plan26["financial_totals"]["rows"]}
    assert fin_rows["investing_in"]["original_page"] == 100
    assert fin_rows["investing_in"]["supplement_page"] == 29
    assert fin_rows["investing_out"]["original_page"] == 101
    assert fin_rows["investing_out"]["supplement_page"] == 30


def test_freeze_refuses_answer_contradicting_stored_supplement_check() -> None:
    """Review 1 M2: freeze refuses when the stored check contradicts the computed answer."""
    rel = _sample_supplemented_release()
    wrong = tuple(
        replace(c, changed_units_count=99, changed_tables_count=99) if c.supplement_count else c
        for c in rel.supplement_checks
    )
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        build_supplements_answer(
            replace(rel, supplement_checks=wrong),
            rel.release.ars,
            require_stored_checks=True,
        )


def test_freeze_uses_stored_tax_overview_verdicts_without_reapplying_rounding_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 1 M2: freeze reads stored tax-overview verdicts instead of re-running rounding."""
    from haushalt import supplements_api as supp_mod
    from haushalt.answers import SupplementCheckRow

    ars = "999990000000"
    release = {
        "label": "2026-12-24.1",
        "released_at": "2026-12-24T10:00:00Z",
        "licence": "CC-BY-4.0",
    }
    area = {"ars": ars, "name": "Musterstadt"}
    orig_doc = {
        "plan_year": 2026,
        "title": "Haushaltsplan 2026",
        "official_url": "https://example.invalid/plan-2026.pdf",
        "sha256": "1" * 64,
        "pages": 120,
        "tables": 2,
        "held_back": 0,
    }
    supp_ref = {
        "number": 1,
        "title": "1. Nachtrag 2026",
        "official_url": "https://example.invalid/nachtrag-1-2026.pdf",
        "sha256": "2" * 64,
        "pages": 24,
        "source_date": "2026-11-15",
        "tables": 1,
    }
    totals = [
        {
            "fiscal_year": 2026,
            "role": "plan",
            "income": 560_000,
            "expenses": 100_000,
            "result": 460_000,
            "replaced": {
                "income": 500_000,
                "expenses": 100_000,
                "result": 400_000,
                "document_sha256": "1" * 64,
                "page": 10,
                "supplement": 1,
                "supplement_document_sha256": "2" * 64,
                "supplement_page": 4,
            },
        }
    ]
    budget = {
        "release": release,
        "area": area,
        "plans": [{"plan_year": 2026, "document": orig_doc, "supplements": [supp_ref]}],
        "years": [
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan", "totals": totals[0]},
                "planned": {"plan_year": 2026, "role": "plan", "totals": totals[0]},
                "accounts": None,
            }
        ],
    }
    plan_2026 = {
        "plan_year": 2026,
        "document": orig_doc,
        "supplements": [supp_ref],
        "totals": totals,
    }
    task_tree = {
        "nodes": [
            {"id": "root", "kind": "root", "parent": None, "figures": totals, "financial": []},
            {
                "id": "unit-61100",
                "kind": "unit",
                "parent": "root",
                "label": "Steuern",
                "unit": {"slug": "produktbudget-61100", "name": "Steuern"},
                "figures": totals,
                "financial": [],
            },
        ]
    }
    unit_detail = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "block": "ordinary_income",
                        "item": "4013000",
                        "breakdown": True,
                        "total": False,
                        "groups": ["40"],
                        "label": "Gewerbesteuer",
                        "display_label": "Gewerbesteuer",
                        "label_truncated": False,
                        "page": 80,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 500_000,
                                "supplement": 1,
                                "supplement_document_sha256": "2" * 64,
                                "supplement_page": 16,
                                "document_sha256": "1" * 64,
                                "page": 80,
                            }
                        ],
                    }
                ],
            }
        ]
    }
    income_2026 = {
        "default": {
            "general_finance_unit_slugs": ["produktbudget-61100"],
            "kinds": [
                {
                    "row": 1,
                    "slug_en": "taxes",
                    "tax_overview_source": {
                        "precision_eur": 1000,
                        "unit_slugs": ["produktbudget-61100"],
                        "known_accounts": [{"item": "4013000", "amount_eur": 560_000}],
                    },
                }
            ],
            "levies": None,
        },
        "planned": None,
    }

    # Stored verdict from the release marks account 4013000 as within rounding precision
    # (contradicting a fresh call to _is_within_tax_overview_precision on a 60k delta).
    stored_row = SupplementCheckRow(
        ars=ars,
        plan_year=2026,
        supplement_count=1,
        status="verified",
        result_overall_status="verified",
        financial_overall_status="unchanged",
        commitment_status="unchanged",
        changed_units_count=1,
        derived_units_count=0,
        changed_tables_count=1,
        dropped_items_count=1,
        tax_overview_changed_count=0,
        tax_overview_unchanged_count=1,
        tax_overview_verdicts=(
            {
                "unit_slug": "produktbudget-61100",
                "statement": "result",
                "part": 1,
                "row": 1,
                "item": "4013000",
                "fiscal_year": 2026,
                "within_precision": True,
            },
        ),
    )

    def _forbid_rounding_rule(*_args: Any, **_kwargs: Any) -> bool:
        msg = "freeze must use stored tax_overview_verdicts, not re-run rounding rule"
        raise AssertionError(msg)

    monkeypatch.setattr(supp_mod, "_is_within_tax_overview_precision", _forbid_rounding_rule)

    payload = build_supplements_answer_from_loaders(
        release=release,
        area=area,
        budget=budget,
        plans_by_year={2026: plan_2026},
        task_trees_by_plan_year={2026: task_tree},
        dept_trees_by_plan_year={},
        orig_plans_by_year={},
        orig_task_trees_by_plan_year={},
        orig_dept_trees_by_plan_year={},
        income_by_year={2026: income_2026},
        load_unit=lambda py, slug: (
            unit_detail if (py, slug) == (2026, "produktbudget-61100") else None
        ),
        stored_checks={2026: stored_row},
        require_stored_checks=True,
    )
    tbl = payload["plans"][0]["units"][0]["tables"][0]
    assert tbl["dropped_accounts"][0]["within_tax_overview_precision"] is True
    assert tbl["changes"] == []
    assert payload["plans"][0]["check"]["tax_overview_unchanged_count"] == 1
    assert payload["plans"][0]["check"]["tax_overview_changed_count"] == 0


def test_load_unit_propagates_unexpected_error_in_supplement_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 1 L3: unexpected errors while loading a unit must propagate, not be swallowed."""
    import haushalt.answers as answers_mod

    rel = _sample_supplemented_release()

    real_get_unit = answers_mod.get_unit

    def _boom(data: Any, ars: str, py: int, slug: str, **kw: Any) -> Any:
        if slug == "produktbudget-11101":
            msg = "corrupted unit table"
            raise ValueError(msg)
        return real_get_unit(data, ars, py, slug, **kw)

    monkeypatch.setattr(answers_mod, "get_unit", _boom)
    with pytest.raises(ValueError, match="corrupted unit table"):
        compute_supplement_checks(rel)
