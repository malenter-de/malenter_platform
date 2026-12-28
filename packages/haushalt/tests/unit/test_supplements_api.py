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
from haushalt.caveats import compute_caveat_checks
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
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit


def _with_all_checks(rel: PublishedRelease) -> PublishedRelease:
    from haushalt.answers import compute_lens_unit_checks
    from haushalt.schedules import reconcile_schedules
    from haushalt.statement_checks import (
        compute_accounts_column_checks,
        compute_cash_checks,
    )

    return replace(
        rel,
        income_checks=compute_income_checks(rel),
        flow_checks=compute_flow_checks(rel),
        investment_checks=compute_investment_checks(rel),
        result_checks=compute_result_checks(rel),
        supplement_checks=compute_supplement_checks(rel),
        caveat_checks=compute_caveat_checks(rel),
        lens_unit_checks=compute_lens_unit_checks(rel),
        cash_checks=compute_cash_checks(rel),
        accounts_column_checks=compute_accounts_column_checks(rel),
        schedule_checks=reconcile_schedules((), profile=rel.profile).checks,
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
            profile=SCHLESWIG_HOLSTEIN,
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
    assert p2026["result_changed_columns"] == [
        {"fiscal_year": 2026, "role": "plan", "figure_kind": "planned"}
    ]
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
        profile=SCHLESWIG_HOLSTEIN,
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
        profile=SCHLESWIG_HOLSTEIN,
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


def test_review_1_m3_derived_status_and_derived_page_suppression() -> None:
    """Review 1 M3: derived figures produce status='derived' and never name a supplement page."""
    from haushalt import supplements_api as supp_mod

    # 1. End-to-end release with derived supplement amounts -> status & overall status are 'derived'.
    rel = _sample_supplemented_release()
    derived_amounts = tuple(
        replace(a, supplement_derived="partial_delta", page=None) if a.supplement else a
        for a in rel.amounts
    )
    rel_der = _with_all_checks(replace(rel, amounts=derived_amounts))
    chk_2026 = next(c for c in rel_der.supplement_checks if c.plan_year == 2026)
    assert chk_2026.status == "derived"
    assert chk_2026.result_overall_status == "derived"
    assert chk_2026.financial_overall_status == "derived"
    assert chk_2026.commitment_status == "derived"
    assert chk_2026.derived_units_count >= 1

    # 2. Even if an upstream dict carries derived=True alongside a non-null supplement_page,
    #    both overall totals and unit table line changes MUST emit supplement_page=None.
    ars = "999990000000"
    orig_doc = {
        "plan_year": 2026,
        "title": "Plan 2026",
        "official_url": "https://example.invalid/p26.pdf",
        "sha256": "1" * 64,
        "pages": 100,
        "tables": 1,
        "held_back": 0,
    }
    supp_ref = {
        "number": 1,
        "title": "1. Nachtrag 2026",
        "official_url": "https://example.invalid/n1.pdf",
        "sha256": "2" * 64,
        "pages": 20,
        "source_date": "2026-11-01",
        "tables": 1,
    }
    fig_der = {
        "fiscal_year": 2026,
        "role": "plan",
        "income": 100_000,
        "expenses": 120_000,
        "result": -20_000,
        "replaced": {
            "income": 100_000,
            "expenses": 100_000,
            "result": 0,
            "document_sha256": "1" * 64,
            "page": 10,
            "supplement": 1,
            "supplement_document_sha256": "2" * 64,
            "supplement_page": 99,
            "derived": True,
        },
    }
    unit_detail = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 18,
                        "block": "ordinary_expenses_total",
                        "item": None,
                        "breakdown": None,
                        "total": True,
                        "groups": [],
                        "label": "Aufwendungen",
                        "display_label": "Aufwendungen",
                        "label_truncated": False,
                        "page": 40,
                        "amounts": [120_000],
                        "replaced": [
                            {
                                "amount_eur": 100_000,
                                "supplement": 1,
                                "supplement_document_sha256": "2" * 64,
                                "supplement_page": 77,
                                "document_sha256": "1" * 64,
                                "page": 40,
                                "derived": True,
                            }
                        ],
                    },
                    {
                        # An account a budget portal's data adds: exact, on no printed page.
                        "row": 18,
                        "block": "ordinary_expenses_total",
                        "item": "5211000",
                        "breakdown": True,
                        "total": False,
                        "groups": [],
                        "label": "Unterhaltung",
                        "display_label": "Unterhaltung",
                        "label_truncated": False,
                        "page": None,
                        "amounts": [120_000],
                        "replaced": [
                            {
                                "amount_eur": 100_000,
                                "supplement": 1,
                                "supplement_document_sha256": "3" * 64,
                                "supplement_page": None,
                                "document_sha256": "4" * 64,
                                "page": None,
                            }
                        ],
                    },
                ],
            }
        ]
    }
    task_tree = {
        "nodes": [
            {"id": "root", "kind": "root", "parent": None, "figures": [fig_der], "financial": []},
            {
                "id": "unit-11101",
                "kind": "unit",
                "parent": "root",
                "label": "Steuerung",
                "unit": {"slug": "produktbudget-11101", "name": "Steuerung"},
                "figures": [fig_der],
                "financial": [],
            },
        ]
    }
    summary, chk = supp_mod._compute_plan_supplement_summary(
        plan_year=2026,
        plan={"supplements": [supp_ref], "document": orig_doc, "totals": [fig_der]},
        original_plan=None,
        task_tree=task_tree,
        original_task_tree=None,
        dept_tree=None,
        original_dept_tree=None,
        income_for_plan_year=None,
        load_unit=lambda py, slug: (
            unit_detail if (py, slug) == (2026, "produktbudget-11101") else None
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert summary is not None
    assert chk["status"] == "derived"
    assert chk["result_overall_status"] == "derived"
    assert summary["result_totals"]["supplement_page"] is None
    assert all(r["supplement_page"] is None for r in summary["result_totals"]["rows"])
    assert summary["changed_units"][0]["supplement_page"] is None
    assert all(c["supplement_page"] is None for c in summary["changed_units"][0]["changes"])
    tbl_changes = summary["units"][0]["tables"][0]["changes"]
    assert tbl_changes[0]["derived"] is True
    assert tbl_changes[0]["supplement_page"] is None
    # The account is listed, but the table's figures stay derived and cite the supplement.
    assert (tbl_changes[1]["item"], tbl_changes[1]["derived"]) == ("5211000", False)
    assert summary["units"][0]["tables"][0]["all_derived"] is True
    assert summary["units"][0]["tables"][0]["supplement_document_sha256"] == "2" * 64
    assert ars == "999990000000"


def test_review_1_m3_missing_original_two_supplements_zero_drop_and_multiyear_rules() -> None:
    """Review 1 M3: missing original stays null, highest supplement wins, 0-EUR not dropped, multi-year sections."""
    from haushalt import supplements_api as supp_mod

    # 1. Missing original_plan and no replaced dict -> original_eur stays None (never takes in_force).
    fig_no_orig = {
        "fiscal_year": 2026,
        "role": "plan",
        "income": 500,
        "expenses": 400,
        "result": 100,
    }
    supp_1 = {
        "number": 1,
        "title": "1. Nachtrag 2026",
        "official_url": "https://example.invalid/n1.pdf",
        "sha256": "2" * 64,
        "pages": 10,
        "source_date": "2026-06-01",
        "tables": 1,
    }
    supp_2 = {
        "number": 2,
        "title": "2. Nachtrag 2026",
        "official_url": "https://example.invalid/n2.pdf",
        "sha256": "4" * 64,
        "pages": 12,
        "source_date": "2026-11-01",
        "tables": 1,
    }
    orig_doc = {
        "plan_year": 2026,
        "title": "Plan 2026",
        "official_url": "https://example.invalid/p26.pdf",
        "sha256": "1" * 64,
        "pages": 100,
        "tables": 1,
        "held_back": 0,
    }
    # Pass two supplements out of order ([2, 1]) -> latest_supplement must be #2.
    summary_no_orig, _ = supp_mod._compute_plan_supplement_summary(
        plan_year=2026,
        plan={"supplements": [supp_2, supp_1], "document": orig_doc, "totals": [fig_no_orig]},
        original_plan=None,
        task_tree=None,
        original_task_tree=None,
        dept_tree=None,
        original_dept_tree=None,
        income_for_plan_year=None,
        load_unit=lambda *_: None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert summary_no_orig is not None
    assert [r["original_eur"] for r in summary_no_orig["result_totals"]["rows"]] == [
        None,
        None,
        None,
    ]
    assert summary_no_orig["latest_supplement"]["number"] == 2
    assert summary_no_orig["latest_supplement"]["sha256"] == "4" * 64

    # 2. _finalize_change_group with reps from supplements 1 and 2 picks highest supplement #2.
    rep1 = {
        "supplement": 1,
        "supplement_document_sha256": "2" * 64,
        "supplement_page": 5,
        "page": 10,
    }
    rep2 = {
        "supplement": 2,
        "supplement_document_sha256": "4" * 64,
        "supplement_page": 7,
        "page": 10,
    }
    grp = supp_mod._finalize_change_group([{"key": "a"}], reps=[rep1, rep2])
    assert grp is not None
    assert grp["supplement_number"] == 2
    assert grp["supplement_document_sha256"] == "4" * 64

    # 3. Account with original 0 EUR and in_force None is NOT counted as dropped.
    zero_detail = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": [{"fiscal_year": 2026, "role": "plan"}],
                "lines": [
                    {
                        "row": 1,
                        "block": "ordinary_income",
                        "item": "4099000",
                        "breakdown": True,
                        "total": False,
                        "groups": ["40"],
                        "label": "Nullposten",
                        "display_label": "Nullposten",
                        "label_truncated": False,
                        "page": 80,
                        "amounts": [None],
                        "replaced": [
                            {
                                "amount_eur": 0,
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
    u_det, tbl_cnt, drop_cnt, _, _ = supp_mod._build_unit_detail_supplements(
        slug="produktbudget-61100",
        unit_node=None,
        detail=zero_detail,
        plan_year=2026,
        known_tov_by_row={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert u_det is None
    assert tbl_cnt == 0
    assert drop_cnt == 0

    # 4. Multi-year rules:
    #    - overview_years excludes years with actual figures (role='actual' or accounts),
    #    - trend_nodes for root still includes planned source when best is annual accounts,
    #    - income_kind_years is non-empty when general-finance unit has a supplemented income row.
    ars = "999990000000"
    release = {
        "label": "2026-12-24.1",
        "released_at": "2026-12-24T10:00:00Z",
        "licence": "CC-BY-4.0",
    }
    area = {"ars": ars, "name": "Musterstadt"}
    fig_2026_plan = {
        "fiscal_year": 2026,
        "role": "plan",
        "income": 300_000,
        "expenses": 250_000,
        "result": 50_000,
        "replaced": {
            "income": 200_000,
            "expenses": 200_000,
            "result": 0,
            "document_sha256": "1" * 64,
            "page": 10,
            "supplement": 1,
            "supplement_document_sha256": "2" * 64,
            "supplement_page": 4,
        },
    }
    fig_2025_actual = {
        "fiscal_year": 2025,
        "role": "actual",
        "income": 180_000,
        "expenses": 190_000,
        "result": -10_000,
        "replaced": {
            "income": 180_000,
            "expenses": 170_000,
            "result": 10_000,
            "document_sha256": "1" * 64,
            "page": 10,
            "supplement": 1,
            "supplement_document_sha256": "2" * 64,
            "supplement_page": 4,
        },
    }
    fig_2025_planned = {
        "fiscal_year": 2025,
        "role": "plan",
        "income": 210_000,
        "expenses": 220_000,
        "result": -10_000,
        "replaced": {
            "income": 210_000,
            "expenses": 200_000,
            "result": 10_000,
            "document_sha256": "3" * 64,
            "page": 9,
            "supplement": 1,
            "supplement_document_sha256": "5" * 64,
            "supplement_page": 3,
        },
    }
    plan_2025 = {
        "plan_year": 2025,
        "document": {**orig_doc, "plan_year": 2025, "sha256": "3" * 64},
        "supplements": [{**supp_1, "sha256": "5" * 64}],
        "totals": [fig_2025_planned],
    }
    plan_2026 = {
        "plan_year": 2026,
        "document": orig_doc,
        "supplements": [supp_1],
        "totals": [fig_2025_actual, fig_2026_plan],
    }
    budget = {
        "release": release,
        "area": area,
        "plans": [
            {"plan_year": 2026, "document": orig_doc, "supplements": [supp_1]},
            {
                "plan_year": 2025,
                "document": plan_2025["document"],
                "supplements": plan_2025["supplements"],
            },
        ],
        "years": [
            {
                "fiscal_year": 2025,
                "status": "actual",
                "best": {"plan_year": 2026, "role": "actual", "totals": fig_2025_actual},
                "planned": {"plan_year": 2025, "role": "plan", "totals": fig_2025_planned},
                "accounts": {"totals": {"income": 180_000, "expenses": 190_000, "result": -10_000}},
            },
            {
                "fiscal_year": 2026,
                "status": "plan",
                "best": {"plan_year": 2026, "role": "plan", "totals": fig_2026_plan},
                "planned": {"plan_year": 2026, "role": "plan", "totals": fig_2026_plan},
                "accounts": None,
            },
        ],
    }
    tree_2025 = {
        "nodes": [
            {
                "id": "root",
                "kind": "root",
                "parent": None,
                "figures": [fig_2025_planned],
                "financial": [],
            }
        ]
    }
    tree_2026 = {
        "nodes": [
            {
                "id": "root",
                "kind": "root",
                "parent": None,
                "figures": [fig_2025_actual, fig_2026_plan],
                "financial": [],
            }
        ]
    }
    gf_unit_2026 = {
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
                        "amounts": [300_000],
                        "replaced": [
                            {
                                "amount_eur": 200_000,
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
            "kinds": [{"row": 1, "slug_en": "taxes"}],
            "levies": None,
        },
        "planned": None,
    }
    payload = build_supplements_answer_from_loaders(
        release=release,
        area=area,
        budget=budget,
        plans_by_year={2025: plan_2025, 2026: plan_2026},
        task_trees_by_plan_year={2025: tree_2025, 2026: tree_2026},
        dept_trees_by_plan_year={},
        orig_plans_by_year={},
        orig_task_trees_by_plan_year={},
        orig_dept_trees_by_plan_year={},
        income_by_year={2026: income_2026},
        load_unit=lambda py, slug: (
            gf_unit_2026 if (py, slug) == (2026, "produktbudget-61100") else None
        ),
        series_payload={"nodes": [{"id": "root", "kind": "root"}], "investments_years": []},
        profile=SCHLESWIG_HOLSTEIN,
    )
    # overview_years must include only 2026 (plan), never 2025 (actual/accounts).
    assert [e["fiscal_year"] for e in payload["overview_years"]] == [2026]
    # trend_nodes root must include 2025 planned source even though 2025 best has annual accounts.
    root_trend = next(n for n in payload["trend_nodes"] if n["node_id"] == "root")
    assert any(
        e["fiscal_year"] == 2025 and e["plan_year"] == 2025 for e in root_trend["result_entries"]
    )
    # income_kind_years must carry row 1 taxes entry for 2026.
    assert len(payload["income_kind_years"]) == 1
    assert payload["income_kind_years"][0]["row"] == 1
    assert payload["income_kind_years"][0]["slug_en"] == "taxes"
    assert payload["income_kind_years"][0]["entries"][0]["in_force_eur"] == 300_000


def test_review_2_m1_unit_result_and_expenses_pages_follow_muster_3_not_muster_1() -> None:
    """Review 2 M1: Muster 3 unit page lookup uses rows 18/26, never Muster 1 rows 17/22."""
    rel = _sample_supplemented_release()
    row18 = next(
        a
        for a in rel.amounts
        if a.plan_year == 2026
        and a.unit_slug == "produktbudget-11101"
        and a.statement == "result"
        and a.row_no == 18
    )
    row26 = next(
        a
        for a in rel.amounts
        if a.plan_year == 2026
        and a.unit_slug == "produktbudget-11101"
        and a.statement == "result"
        and a.row_no == 26
    )
    # Row 17 (discretionary part of expenses) stands on page 38/12 while row 18 stands on 39/13;
    # row 22 (financial result) stands on page 39/13 while row 26 (result) stands on 40/14.
    row17 = replace(
        row18,
        row_no=17,
        position=row18.position,
        label="davon freiwillige Leistungen",
        is_total=False,
        amount_eur=0,
        supplement=None,
        replaced_amount_eur=None,
        replaced_document_sha256=None,
        replaced_page=None,
        page=38,
        document_sha256="1" * 64,
    )
    row18_moved = replace(row18, position=row18.position + 1, replaced_page=39, page=13)
    row22 = replace(
        row26,
        row_no=22,
        position=row26.position + 1,
        label="Finanzergebnis",
        is_total=True,
        amount_eur=0,
        supplement=None,
        replaced_amount_eur=None,
        replaced_document_sha256=None,
        replaced_page=None,
        page=39,
        document_sha256="1" * 64,
    )
    row26_moved = replace(row26, position=row26.position + 2, replaced_page=40, page=14)
    rebuilt: list[AmountRow] = []
    for a in rel.amounts:
        if a is row18:
            rebuilt.extend((row17, row18_moved))
        elif a is row26:
            rebuilt.extend((row22, row26_moved))
        else:
            rebuilt.append(a)
    rel_split = _with_all_checks(replace(rel, amounts=tuple(rebuilt)))

    ans = build_supplements_answer(rel_split, rel_split.release.ars, require_stored_checks=True)
    u = next(u for u in ans["plans"][0]["changed_units"] if u["slug"] == "produktbudget-11101")
    by_key = {c["measure_key"]: c for c in u["changes"]}
    assert by_key["expenses"]["original_page"] == 39
    assert by_key["expenses"]["supplement_page"] == 13
    assert by_key["result"]["original_page"] == 40
    assert by_key["result"]["supplement_page"] == 14


def test_review_2_m1_unit_pages_follow_27_row_partial_result_form() -> None:
    """Review 2 M1: 27-row Muster 3 tables take expenses from row 19 and result from row 27."""
    from haushalt.supplements_api import _extract_unit_metric_pages

    detail_27 = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": [{"role": "plan", "fiscal_year": 2026}],
                "lines": [
                    {
                        "row": 10,
                        "item": None,
                        "page": 38,
                        "replaced": [{"page": 38, "supplement_page": 12}],
                    },
                    {
                        "row": 18,
                        "item": None,
                        "page": 38,
                        "replaced": [{"page": 38, "supplement_page": 12}],
                    },
                    {
                        "row": 19,
                        "item": None,
                        "page": 39,
                        "replaced": [{"page": 39, "supplement_page": 13}],
                    },
                    {
                        "row": 26,
                        "item": None,
                        "page": 39,
                        "replaced": [{"page": 39, "supplement_page": 13}],
                    },
                    {
                        "row": 27,
                        "item": None,
                        "page": 40,
                        "replaced": [{"page": 40, "supplement_page": 14}],
                    },
                ],
            }
        ]
    }
    pages = _extract_unit_metric_pages(
        detail_27, plan_year=2026, is_whole_budget=False, profile=SCHLESWIG_HOLSTEIN
    )
    assert pages["income"] == (38, 12)
    assert pages["expenses"] == (39, 13)
    assert pages["result"] == (40, 14)


@pytest.mark.parametrize("within", [True, False])
def test_review_2_m2_income_kind_years_follow_stored_verdict(
    within: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 2 M2: income_kind_years reads stored tax-overview verdicts without re-running rounding."""
    from haushalt import supplements_api as supp_mod
    from haushalt.supplements_api import _compute_multi_year_sections

    def _forbid_recompute(*_a: Any, **_kw: Any) -> bool:
        msg = "_is_within_tax_overview_precision must not run when stored verdicts are supplied"
        raise AssertionError(msg)

    monkeypatch.setattr(supp_mod, "_is_within_tax_overview_precision", _forbid_recompute)

    fig = {"plan_year": 2026, "role": "plan", "totals": {}}
    fy = {"fiscal_year": 2026, "status": "plan", "best": fig, "planned": None}
    line = {
        "row": 1,
        "item": "4013000",
        "label": "Gewerbesteuer",
        "amounts": [None],
        "breakdown": None,
        "replaced": [{"amount_eur": 100_400, "supplement": 1, "page": 40, "supplement_page": 3}],
    }
    unit = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": [{"role": "plan", "fiscal_year": 2026}],
                "lines": [line],
            }
        ]
    }
    src = {
        "known_accounts": [{"item": "4013000", "amount_eur": 100_000}],
        "precision_eur": 1000,
        "unit_slugs": ["gf"],
    }
    view = {
        "kinds": [{"row": 1, "slug_en": "taxes", "tax_overview_source": src}],
        "general_finance_unit_slugs": ["gf"],
    }
    vkey = ("gf", "result", 1, 1, "4013000", 2026)
    _, _, kinds = _compute_multi_year_sections(
        budget={"plans": [{"plan_year": 2026, "supplements": [{"number": 1}]}], "years": [fy]},
        plans_by_year={},
        task_trees_by_plan_year={},
        series_payload={},
        income_by_year={2026: {"default": view}},
        load_unit=lambda *_: unit,
        stored_tov_verdicts_by_plan_year={2026: {vkey: within}},
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(kinds) == (0 if within else 1)


def test_review_2_m2_stored_verdicts_reach_insert_supplement_checks() -> None:
    """Review 2 M2: _insert_supplement_checks writes tax_overview_verdicts JSONB."""
    import json

    from haushalt.release import _insert_supplement_checks

    verdict = {
        "unit_slug": "gf",
        "statement": "result",
        "part": 1,
        "row": 1,
        "item": "4013000",
        "fiscal_year": 2026,
        "within_precision": True,
    }
    seen_sql: list[str] = []
    seen_rows: list[tuple[Any, ...]] = []

    class _Cur:
        def executemany(self, sql: str, rows: Any) -> None:
            seen_sql.append(sql)
            seen_rows.extend(rows)

    rel = _sample_supplemented_release()
    row = replace(rel.supplement_checks[0], tax_overview_verdicts=(verdict,))
    _insert_supplement_checks(_Cur(), release_id=1, checks=(row,))  # type: ignore[arg-type]
    assert len(seen_sql) == 1
    assert "tax_overview_verdicts" in seen_sql[0]
    assert json.loads(seen_rows[0][-1]) == [verdict]


def test_review_2_l2_non_total_line_in_signed_block_is_not_signed() -> None:
    """Review 2 L2: only total lines in signed blocks are marked signed=True."""
    from haushalt.supplements_api import _build_unit_detail_supplements

    detail = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": [{"role": "plan", "fiscal_year": 2026}],
                "lines": [
                    {
                        "row": 20,
                        "block": "financial",
                        "item": "4611000",
                        "label": "Zinserträge",
                        "total": False,
                        "amounts": [15_000],
                        "replaced": [
                            {
                                "amount_eur": 10_000,
                                "supplement": 1,
                                "page": 40,
                                "supplement_page": 14,
                            }
                        ],
                    },
                    {
                        "row": 22,
                        "block": "financial",
                        "item": None,
                        "label": "Finanzergebnis",
                        "total": True,
                        "amounts": [-5_000],
                        "replaced": [
                            {
                                "amount_eur": -10_000,
                                "supplement": 1,
                                "page": 40,
                                "supplement_page": 14,
                            }
                        ],
                    },
                ],
            }
        ]
    }
    unit_node = {"unit": {"name": "Testeinheit"}}
    u_detail, _, _, _, _ = _build_unit_detail_supplements(
        slug="produktbudget-11101",
        unit_node=unit_node,
        detail=detail,
        plan_year=2026,
        known_tov_by_row={},
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert u_detail is not None
    changes_by_row = {c["row"]: c for c in u_detail["tables"][0]["changes"]}
    assert changes_by_row[20]["signed"] is False
    assert changes_by_row[22]["signed"] is True


def test_review_2_l2_unit_with_printed_and_derived_change_is_not_derived() -> None:
    """Review 2 L2: a unit with one printed change and one derived change stays derived=False."""
    rel = _sample_supplemented_release()
    # Keep produktbudget-11101's result change printed (page 14) and mark its financial rows derived.
    mixed_amounts = tuple(
        replace(a, supplement_derived=True, page=None)
        if a.plan_year == 2026
        and a.unit_slug == "produktbudget-11101"
        and a.statement == "financial"
        and a.supplement is not None
        else a
        for a in rel.amounts
    )
    rel_mixed = _with_all_checks(replace(rel, amounts=mixed_amounts))
    ans = build_supplements_answer(rel_mixed, rel_mixed.release.ars, require_stored_checks=True)
    u = next(u for u in ans["plans"][0]["changed_units"] if u["slug"] == "produktbudget-11101")
    by_key = {c["measure_key"]: c for c in u["changes"]}
    assert by_key["expenses"]["derived"] is False
    assert by_key["investing_out"]["derived"] is True
    assert u["derived"] is False
    assert u["supplement_page"] == 14


def test_review_2_l2_income_kind_years_suppresses_dropped_items_when_all_dropped() -> None:
    """Review 2 L2: when every item under a row is dropped without fill, only the row is emitted."""
    from haushalt.supplements_api import _compute_multi_year_sections

    fig = {"plan_year": 2026, "role": "plan", "totals": {}}
    fy = {"fiscal_year": 2026, "status": "plan", "best": fig, "planned": None}
    lines = [
        {
            "row": 1,
            "item": None,
            "label": "Steuern und ähnliche Abgaben",
            "amounts": [250_000],
            "breakdown": None,
            "replaced": [
                {"amount_eur": 200_000, "supplement": 1, "page": 40, "supplement_page": 3}
            ],
        },
        {
            "row": 1,
            "item": "4011000",
            "label": "Grundsteuer A",
            "amounts": [None],
            "breakdown": True,
            "replaced": [{"amount_eur": 80_000, "supplement": 1, "page": 40, "supplement_page": 3}],
        },
        {
            "row": 1,
            "item": "4012000",
            "label": "Grundsteuer B",
            "amounts": [None],
            "breakdown": True,
            "replaced": [
                {"amount_eur": 120_000, "supplement": 1, "page": 40, "supplement_page": 3}
            ],
        },
    ]
    unit = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": [{"role": "plan", "fiscal_year": 2026}],
                "lines": lines,
            }
        ]
    }
    view = {
        "kinds": [{"row": 1, "slug_en": "taxes", "tax_overview_source": None}],
        "general_finance_unit_slugs": ["gf"],
    }
    _, _, kinds = _compute_multi_year_sections(
        budget={"plans": [{"plan_year": 2026, "supplements": [{"number": 1}]}], "years": [fy]},
        plans_by_year={},
        task_trees_by_plan_year={},
        series_payload={},
        income_by_year={2026: {"default": view}},
        load_unit=lambda *_: unit,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(kinds) == 1
    assert [e["item"] for e in kinds[0]["entries"]] == [None]


def test_review_2_l2_result_overall_status_is_unchanged_when_only_financial_changed() -> None:
    """Review 2 L2: result_overall_status is 'unchanged' when a supplement leaves result unchanged."""
    rel = _sample_supplemented_release()
    # Keep result amounts unchanged (remove supplement markers on result) and change only financial.
    orig_sha = "1" * 64
    supp_sha = "2" * 64
    unchanged_result = tuple(
        replace(
            a,
            amount_eur=a.replaced_amount_eur if a.replaced_amount_eur is not None else a.amount_eur,
            supplement=None,
            replaced_amount_eur=None,
            replaced_document_sha256=None,
            replaced_page=None,
            document_sha256=orig_sha,
            page=a.replaced_page if a.replaced_page is not None else a.page,
        )
        if a.statement == "result" and a.plan_year == 2026
        else a
        for a in rel.amounts
    )
    fin_change = AmountRow(
        ars=rel.release.ars,
        plan_year=2026,
        statement="financial",
        unit_slug="produktbudget-11101",
        part=1,
        position=1,
        row_no=34,
        item_no=None,
        breakdown=None,
        is_total=True,
        account_groups=(),
        label="Auszahlungen für Investitionstätigkeit",
        column_no=1,
        kind="plan",
        fiscal_year=2026,
        amount_eur=90_000,
        check_status="exact",
        document_sha256=supp_sha,
        page=15,
        supplement=1,
        replaced_amount_eur=50_000,
        replaced_document_sha256=orig_sha,
        replaced_page=41,
    )
    rel_fin_only = _with_all_checks(
        replace(rel, amounts=(*unchanged_result, fin_change), supplement_overall=())
    )
    ans = build_supplements_answer(
        rel_fin_only, rel_fin_only.release.ars, require_stored_checks=True
    )
    chk = ans["plans"][0]["check"]
    assert ans["plans"][0]["result_changed"] is False
    assert chk["result_overall_status"] == "unchanged"


def test_review_2_l2_tax_overview_precision_boundary_and_unit_one() -> None:
    """Review 2 L2: rounding precision check uses <= and requires precision_eur > 1."""
    from haushalt.supplements_api import _is_within_tax_overview_precision

    assert _is_within_tax_overview_precision(101_000, 100_000, 1000) is True
    assert _is_within_tax_overview_precision(101_001, 100_000, 1000) is False
    assert _is_within_tax_overview_precision(100_001, 100_000, 1) is False
    assert _is_within_tax_overview_precision(100_000, 100_000, 1) is False


def test_review_2_l2_multi_year_non_root_uses_planned_only_on_accounts_only_actual() -> None:
    """Review 2 L2: non-root trend node reads planned on accounts-only actual and best otherwise."""
    from haushalt.supplements_api import _compute_multi_year_sections

    # 2025 is an accounts-only actual: annual accounts exist, best has no plan-actual column,
    # so non-root nodes fall back to planned (2025 plan) instead of best (2026 plan).
    fy_2025 = {
        "fiscal_year": 2025,
        "status": "actual",
        "accounts": {"totals": {"income": 100_000, "expenses": 200_000, "result": -100_000}},
        "best": {"plan_year": 2026, "role": "plan", "totals": {}},
        "planned": {"plan_year": 2025, "role": "plan", "totals": {}},
    }
    # 2026 is a normal plan year where best (2026 plan) differs from planned (2025 plan).
    fy_2026 = {
        "fiscal_year": 2026,
        "status": "plan",
        "best": {"plan_year": 2026, "role": "plan", "totals": {}},
        "planned": {"plan_year": 2025, "role": "plan", "totals": {}},
    }
    tree_2025 = {
        "nodes": [
            {"id": "root", "kind": "root", "parent": None, "figures": [], "financial": []},
            {
                "id": "area-1",
                "kind": "area",
                "parent": "root",
                "figures": [
                    {
                        "fiscal_year": 2025,
                        "role": "plan",
                        "expenses": 210_000,
                        "income": 100_000,
                        "result": -110_000,
                        "replaced": {
                            "expenses": 200_000,
                            "income": 100_000,
                            "result": -100_000,
                            "supplement": 1,
                            "page": 40,
                            "supplement_page": 10,
                        },
                    },
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "expenses": 999_000,
                        "income": 100_000,
                        "result": -899_000,
                        "replaced": {
                            "expenses": 111_000,
                            "income": 100_000,
                            "result": -11_000,
                            "supplement": 1,
                            "page": 40,
                            "supplement_page": 10,
                        },
                    },
                ],
                "financial": [],
            },
        ]
    }
    tree_2026 = {
        "nodes": [
            {"id": "root", "kind": "root", "parent": None, "figures": [], "financial": []},
            {
                "id": "area-1",
                "kind": "area",
                "parent": "root",
                "figures": [
                    {
                        "fiscal_year": 2026,
                        "role": "plan",
                        "expenses": 320_000,
                        "income": 100_000,
                        "result": -220_000,
                        "replaced": {
                            "expenses": 300_000,
                            "income": 100_000,
                            "result": -200_000,
                            "supplement": 1,
                            "page": 50,
                            "supplement_page": 12,
                        },
                    }
                ],
                "financial": [],
            },
        ]
    }
    _, trend_nodes, _ = _compute_multi_year_sections(
        budget={
            "plans": [
                {"plan_year": 2025, "supplements": [{"number": 1}]},
                {"plan_year": 2026, "supplements": [{"number": 1}]},
            ],
            "years": [fy_2025, fy_2026],
        },
        plans_by_year={},
        task_trees_by_plan_year={2025: tree_2025, 2026: tree_2026},
        series_payload={"nodes": [{"id": "area-1", "kind": "area"}], "investments_years": []},
        income_by_year={},
        load_unit=lambda *_: None,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(trend_nodes) == 1
    entries = trend_nodes[0]["result_entries"]
    by_fy = {e["fiscal_year"]: e for e in entries}
    # 2025 accounts-only actual uses planned (2025 plan -> 210_000).
    assert by_fy[2025]["plan_year"] == 2025
    assert by_fy[2025]["in_force_eur"] == 210_000
    # 2026 normal plan year uses best (2026 plan -> 320_000), not planned (2025 plan -> 999_000).
    assert by_fy[2026]["plan_year"] == 2026
    assert by_fy[2026]["in_force_eur"] == 320_000


def test_whole_budget_unit_names_the_page_the_overall_plan_prints() -> None:
    """The whole-budget unit and the overall plan's rows show one figure, so they name one page."""
    orig_sha, supp_sha = "1" * 64, "2" * 64
    doc = {"plan_year": 2026, "sha256": orig_sha, "title": "P", "official_url": "x", "pages": 9}
    supp = {"number": 1, "sha256": supp_sha, "title": "N", "official_url": "y", "pages": 9}
    replaced = {
        "supplement": 1,
        "supplement_document_sha256": supp_sha,
        "supplement_page": 29,
        "document_sha256": orig_sha,
        "page": None,
        "investing_out": 140,
        "borrowing": 140,
    }
    financial = [
        {
            "fiscal_year": 2026,
            "role": "plan",
            "investing_out": 40,
            "borrowing": 40,
            "replaced": replaced,
        }
    ]
    unit = {
        "slug": "gesamthaushalt",
        "name": "Gesamthaushalt",
        "level": "Gesamthaushalt",
        "is_whole_budget": True,
    }
    tree = {
        "nodes": [
            {"id": "root", "kind": "root", "parent": None, "figures": [], "financial": financial},
            {
                "id": "u",
                "kind": "unit",
                "parent": "root",
                "label": "Gesamthaushalt",
                "unit": unit,
                "figures": [],
                "financial": financial,
            },
        ]
    }
    plan = {"plan_year": 2026, "document": doc, "supplements": [supp]}

    def page_key(row: int) -> tuple[str, int, str, tuple[int | None, str], int]:
        return ("financial", 1, supp_sha, (2026, "plan"), row)

    answer = build_supplements_answer_from_loaders(
        release={"label": "r"},
        area={},
        series_payload={"nodes": [], "investments_years": []},
        budget={"plans": [plan], "years": []},
        plans_by_year={2026: {**plan, "totals": []}},
        task_trees_by_plan_year={},
        dept_trees_by_plan_year={2026: tree},
        orig_plans_by_year={},
        orig_task_trees_by_plan_year={},
        orig_dept_trees_by_plan_year={},
        income_by_year={},
        load_unit=lambda *_: {"tables": []},
        overall_supp_pages_by_year={2026: {page_key(34): 29, page_key(37): 30}},
        profile=SCHLESWIG_HOLSTEIN,
    )
    [plan_answer] = answer["plans"]
    overall = {
        row["key"]: row["supplement_page"]
        for row in plan_answer["financial_totals"]["rows"]
        if row["changed"]
    }
    whole = {
        change["measure_key"]: change["supplement_page"]
        for change in plan_answer["changed_units"][0]["changes"]
    }
    assert overall == {"investing_out": 29, "borrowing": 30}
    assert whole == overall


def test_preliminary_report_covers_transfers_in_tax_overview_verdicts() -> None:
    """Requirement 8a: _index_known_tax_overview_accounts_by_row also indexes levies.transfers."""
    from haushalt.supplements_api import _index_known_tax_overview_accounts_by_row

    income_view: dict[str, Any] = {
        "kinds": [
            {
                "row": 1,
                "tax_overview_source": {
                    "precision_eur": 100,
                    "unit_slugs": ["pb-61101"],
                    "known_accounts": [{"item": "4011000", "amount_eur": 500_000}],
                },
            }
        ],
        "levies": {
            "transfers": {
                "row": 15,
                "tax_overview_source": {
                    "precision_eur": 100,
                    "unit_slugs": ["pb-61101"],
                    "known_accounts": [{"item": "5372000", "amount_eur": 1_200_000}],
                },
            }
        },
    }
    indexed = _index_known_tax_overview_accounts_by_row(income_view, unit_slug="pb-61101")
    assert indexed[1]["4011000"] == (500_000, 100)
    assert indexed[15]["5372000"] == (1_200_000, 100)


def test_extract_unit_metric_pages_picks_lower_page_when_row_spans_two_pages() -> None:
    """Requirement 8b: a metric row printed on two pages is answered with the lower page."""
    from haushalt.supplements_api import _extract_unit_metric_pages
    from haushaltsrecht.state_forms import PARTIAL_RESULT_FORM

    cols = [{"fiscal_year": 2026, "role": "plan"}]
    unit_detail: dict[str, Any] = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": cols,
                "lines": [
                    {
                        "row": PARTIAL_RESULT_FORM.expenses,
                        "item": None,
                        "page": 48,
                        "replaced": [{"page": 48, "supplement_page": 19}],
                    }
                ],
            },
            {
                "statement": "result",
                "part": 2,
                "columns": cols,
                "lines": [
                    {
                        "row": PARTIAL_RESULT_FORM.expenses,
                        "item": None,
                        "page": 41,
                        "replaced": [{"page": 41, "supplement_page": 12}],
                    }
                ],
            },
        ],
    }
    pages = _extract_unit_metric_pages(
        unit_detail, plan_year=2026, is_whole_budget=False, profile=SCHLESWIG_HOLSTEIN
    )
    assert pages["expenses"] == (41, 12)


def test_overall_plan_form_decides_whole_budget_unit_pages() -> None:
    """Requirement 8c: overall plan's statutory form (Muster 1 vs partial) decides whole-budget pages."""
    from haushaltsrecht.state_forms import OVERALL_RESULT_FORM, PARTIAL_RESULT_FORM

    orig_sha, supp_sha = "1" * 64, "2" * 64
    doc = {"plan_year": 2026, "sha256": orig_sha, "title": "P", "official_url": "x", "pages": 90}
    supp = {"number": 1, "sha256": supp_sha, "title": "N", "official_url": "y", "pages": 40}
    replaced = {
        "supplement": 1,
        "supplement_document_sha256": supp_sha,
        "supplement_page": None,
        "document_sha256": orig_sha,
        "page": None,
        "income": 1_000,
        "expenses": 900,
        "result": 100,
    }
    figures = [
        {
            "fiscal_year": 2026,
            "role": "plan",
            "income": 1_000,
            "expenses": 950,
            "result": 50,
            "replaced": replaced,
        }
    ]
    plan = {"plan_year": 2026, "document": doc, "supplements": [supp]}
    cols = [{"fiscal_year": 2026, "role": "plan"}]

    def _run_with_level(
        level: str, slug: str, unit_detail: dict[str, Any]
    ) -> dict[str, int | None]:
        unit = {"slug": slug, "name": level, "level": level, "is_whole_budget": True}
        tree = {
            "nodes": [
                {"id": "root", "kind": "root", "parent": None, "figures": figures, "financial": []},
                {
                    "id": "u",
                    "kind": "unit",
                    "parent": "root",
                    "label": level,
                    "unit": unit,
                    "figures": figures,
                    "financial": [],
                },
            ]
        }
        answer = build_supplements_answer_from_loaders(
            release={"label": "r"},
            area={},
            series_payload={"nodes": [], "investments_years": []},
            budget={"plans": [plan], "years": []},
            plans_by_year={2026: {**plan, "totals": figures}},
            task_trees_by_plan_year={},
            dept_trees_by_plan_year={2026: tree},
            orig_plans_by_year={},
            orig_task_trees_by_plan_year={},
            orig_dept_trees_by_plan_year={},
            income_by_year={},
            load_unit=lambda *_: unit_detail,
            profile=SCHLESWIG_HOLSTEIN,
        )
        [plan_answer] = answer["plans"]
        return {
            row["key"]: row["original_page"]
            for row in plan_answer["result_totals"]["rows"]
            if row["changed"]
        }

    # Case 1: Gesamthaushalt uses Muster 1 overall rows (expenses=17, result=22).
    muster1_detail: dict[str, Any] = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": cols,
                "lines": [
                    {
                        "row": OVERALL_RESULT_FORM.expenses,
                        "item": None,
                        "block": "ordinary_expenses",
                        "label": "Aufwendungen",
                        "total": True,
                        "amounts": [950],
                        "page": 7,
                        "replaced": [
                            {
                                "supplement": 1,
                                "amount": 900,
                                "page": 7,
                                "supplement_page": 3,
                            }
                        ],
                    },
                    {
                        "row": OVERALL_RESULT_FORM.result,
                        "item": None,
                        "block": "result",
                        "label": "Jahresergebnis",
                        "total": True,
                        "amounts": [50],
                        "page": 8,
                        "replaced": [
                            {
                                "supplement": 1,
                                "amount": 100,
                                "page": 8,
                                "supplement_page": 4,
                            }
                        ],
                    },
                ],
            }
        ],
    }
    assert _run_with_level("Gesamthaushalt", "gesamthaushalt", muster1_detail) == {
        "expenses": 7,
        "result": 8,
    }

    # Case 2: Gesamtbudget (is_whole_budget=True, NOT Gesamthaushalt) uses partial 26-row form
    # (expenses=18, result=26) — rows 17/22 mean different lines on the partial form!
    partial_detail: dict[str, Any] = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": cols,
                "lines": [
                    {
                        "row": PARTIAL_RESULT_FORM.expenses,
                        "item": None,
                        "block": "ordinary_expenses",
                        "label": "Aufwendungen",
                        "total": True,
                        "amounts": [950],
                        "page": 11,
                        "replaced": [
                            {
                                "supplement": 1,
                                "amount": 900,
                                "page": 11,
                                "supplement_page": 5,
                            }
                        ],
                    },
                    {
                        "row": PARTIAL_RESULT_FORM.result,
                        "item": None,
                        "block": "result",
                        "label": "Jahresergebnis",
                        "total": True,
                        "amounts": [50],
                        "page": 12,
                        "replaced": [
                            {
                                "supplement": 1,
                                "amount": 100,
                                "page": 12,
                                "supplement_page": 6,
                            }
                        ],
                    },
                ],
            }
        ],
    }
    assert _run_with_level("Gesamtbudget", "gesamtbudget", partial_detail) == {
        "expenses": 11,
        "result": 12,
    }


def test_review2_l3_changed_unit_with_overall_form_level_uses_overall_rows() -> None:
    """Review 2 L3: a second Gesamthaushalt-level unit in changed_units reads overall-form rows 17/22."""
    from haushalt.supplements_api import build_supplements_answer_from_loaders
    from haushaltsrecht.state_forms import OVERALL_RESULT_FORM, PARTIAL_RESULT_FORM

    # First whole-budget unit is `gesamtbudget` (is_whole_budget=True, level="Gesamtbudget"),
    # so overall_unit_slug="gesamtbudget". A second unit in dept_tree has level="Gesamthaushalt"
    # (slug="gesamtergebnis-extra" != overall_unit_slug), exercising the per-unit
    # `_extract_unit_metric_pages(..., is_whole_budget=is_overall_form_unit)` call at line 1544.
    cols = [{"column": 1, "kind": "plan", "role": "plan", "fiscal_year": 2026}]
    base_plan = {
        "plan_year": 2026,
        "document": {"sha256": "a" * 64, "plan_year": 2026, "kind": "budget_plan"},
        "supplements": [{"number": 1, "sha256": "b" * 64, "title": "1. Nachtrag 2026"}],
        "totals": [
            {
                "fiscal_year": 2026,
                "role": "plan",
                "income": 1000,
                "expenses": 950,
                "result": 50,
                "replaced": {"supplement": 1, "income": 1000, "expenses": 900, "result": 100},
            }
        ],
        "columns": cols,
    }
    orig_plan = {
        "plan_year": 2026,
        "document": {"sha256": "a" * 64, "plan_year": 2026, "kind": "budget_plan"},
        "supplements": [],
        "totals": [
            {"fiscal_year": 2026, "role": "plan", "income": 1000, "expenses": 900, "result": 100}
        ],
        "columns": cols,
    }
    dept_tree = {
        "lens": "department",
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Gesamt",
                "code": None,
                "unit": None,
                "figures": base_plan["totals"],
            },
            {
                "id": "u-gb",
                "parent": "root",
                "kind": "unit",
                "label": "Gesamtbudget",
                "code": None,
                "unit": {
                    "slug": "gesamtbudget",
                    "level": "Gesamtbudget",
                    "key": None,
                    "name": "Gesamtbudget",
                    "is_whole_budget": True,
                },
                "figures": base_plan["totals"],
            },
            {
                "id": "u-gh",
                "parent": "root",
                "kind": "unit",
                "label": "Gesamthaushalt",
                "code": None,
                "unit": {
                    "slug": "gesamthaushalt-extra",
                    "level": "Gesamthaushalt",
                    "key": None,
                    "name": "Gesamthaushalt",
                    "is_whole_budget": False,
                },
                "figures": base_plan["totals"],
            },
        ],
    }
    orig_dept_tree = {
        "lens": "department",
        "nodes": [
            {
                "id": "root",
                "parent": None,
                "kind": "root",
                "label": "Gesamt",
                "code": None,
                "unit": None,
                "figures": orig_plan["totals"],
            },
            {
                "id": "u-gb",
                "parent": "root",
                "kind": "unit",
                "label": "Gesamtbudget",
                "code": None,
                "unit": {
                    "slug": "gesamtbudget",
                    "level": "Gesamtbudget",
                    "key": None,
                    "name": "Gesamtbudget",
                    "is_whole_budget": True,
                },
                "figures": orig_plan["totals"],
            },
            {
                "id": "u-gh",
                "parent": "root",
                "kind": "unit",
                "label": "Gesamthaushalt",
                "code": None,
                "unit": {
                    "slug": "gesamthaushalt-extra",
                    "level": "Gesamthaushalt",
                    "key": None,
                    "name": "Gesamthaushalt",
                    "is_whole_budget": False,
                },
                "figures": orig_plan["totals"],
            },
        ],
    }
    extra_detail = {
        "tables": [
            {
                "statement": "result",
                "part": 1,
                "columns": cols,
                "lines": [
                    {
                        "row": OVERALL_RESULT_FORM.expenses,
                        "item": None,
                        "block": "ordinary_expenses",
                        "label": "Aufwendungen",
                        "total": True,
                        "amounts": [950],
                        "page": 31,
                        "replaced": [
                            {"supplement": 1, "amount": 900, "page": 31, "supplement_page": 13}
                        ],
                    },
                    {
                        "row": OVERALL_RESULT_FORM.result,
                        "item": None,
                        "block": "result",
                        "label": "Jahresergebnis",
                        "total": True,
                        "amounts": [50],
                        "page": 32,
                        "replaced": [
                            {"supplement": 1, "amount": 100, "page": 32, "supplement_page": 14}
                        ],
                    },
                    {
                        "row": PARTIAL_RESULT_FORM.expenses,
                        "item": None,
                        "block": "ordinary_result",
                        "label": "Ordentliches Ergebnis",
                        "total": True,
                        "amounts": [50],
                        "page": 99,
                        "replaced": [
                            {"supplement": 1, "amount": 100, "page": 99, "supplement_page": 99}
                        ],
                    },
                ],
            }
        ]
    }
    ans = build_supplements_answer_from_loaders(
        release={
            "label": "2026-12-24.2",
            "released_at": "2026-12-24T12:00:00Z",
            "licence": "CC-BY-4.0",
        },
        area={"ars": "010550028028", "name": "Musterstadt"},
        budget={"plans": [base_plan], "years": []},
        plans_by_year={2026: base_plan},
        orig_plans_by_year={2026: orig_plan},
        task_trees_by_plan_year={2026: {"lens": "task", "nodes": []}},
        orig_task_trees_by_plan_year={2026: {"lens": "task", "nodes": []}},
        dept_trees_by_plan_year={2026: dept_tree},
        orig_dept_trees_by_plan_year={2026: orig_dept_tree},
        load_unit=lambda _py, slug: extra_detail if slug == "gesamthaushalt-extra" else None,
        series_payload={"nodes": []},
        income_by_year={},
        stored_checks={},
        require_stored_checks=False,
        profile=SCHLESWIG_HOLSTEIN,
    )
    extra_cu = next(
        u for u in ans["plans"][0]["changed_units"] if u["slug"] == "gesamthaushalt-extra"
    )
    pages = {
        c["measure_key"]: (c["original_page"], c["supplement_page"]) for c in extra_cu["changes"]
    }
    assert pages["expenses"] == (31, 13)
    assert pages["result"] == (32, 14)


def test_review2_m2_supplements_carries_figure_kind_on_all_year_amounts() -> None:
    """Review 2 M2: every year-bearing entry in getSupplements carries figure_kind."""
    rel = _sample_supplemented_release()
    ans = build_supplements_answer(rel, rel.release.ars, require_stored_checks=True)
    plan = ans["plans"][0]
    assert plan["figure_kind"] == "planned"
    assert plan["result_totals"]["figure_kind"] == "planned"
    for nc in plan["node_changes"]:
        assert nc["figure_kind"] in ("planned", "preliminary_result", "financial_planning")
    for u in plan["units"]:
        if u["chart_changes"]:
            for ch in u["chart_changes"]["changes"]:
                assert ch["figure_kind"] in ("planned", "preliminary_result", "financial_planning")
        for tbl in u["tables"]:
            for ch in tbl["changes"]:
                assert ch["figure_kind"] in ("planned", "preliminary_result", "financial_planning")
    for ov in ans["overview_years"]:
        assert ov["figure_kind"] in ("planned", "preliminary_result", "financial_planning")


def test_review1_l2_original_lens_unit_check_computed_at_release_and_enforced_at_freeze(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Review 1 L-2: release checks original lenses of supplemented plans and freeze refuses missing/stale rows."""
    from dataclasses import replace

    import haushalt.answers as answers_mod
    from haushalt.answers import (
        ProblemError,
        compute_lens_unit_checks,
        get_original_lens,
    )
    from haushalt.freeze import DEFAULT_SPEC_PATH, freeze_release

    rel = _sample_supplemented_release()
    ars = rel.release.ars

    # 1. compute_lens_unit_checks checks both in_force and original views for supplemented years.
    checks = compute_lens_unit_checks(rel)
    keys = {(c.plan_year, getattr(c, "view", None)) for c in checks}
    assert (2026, "in_force") in keys
    assert (2026, "original") in keys
    assert (2025, "in_force") in keys
    assert (2025, "original") not in keys

    # 2. Disagreement inside the original view raises ValueError at release time (even when in_force agrees).
    orig_build = answers_mod._build_lens_nodes_raw

    def _tamper_original_task(
        data: Any,
        plan_year: int,
        lens: str,
        *,
        product_areas: Any = None,
    ) -> list[dict[str, Any]]:
        nodes = orig_build(data, plan_year, lens, product_areas=product_areas)
        has_supp = any(
            d.plan_year == plan_year and d.supplement is not None for d in data.documents
        )
        if plan_year == 2026 and not has_supp and lens == "task":
            for node in nodes:
                if node.get("kind") == "unit":
                    node = dict(node)
                    node["figures"] = []
                    return [node if n.get("id") == node["id"] else n for n in nodes]
        return nodes

    monkeypatch.setattr(answers_mod, "_build_lens_nodes_raw", _tamper_original_task)
    with pytest.raises(ValueError, match="2026"):
        compute_lens_unit_checks(rel)
    monkeypatch.undo()

    # 3. Dropping the stored view="original" check makes get_original_lens(require_stored_checks=True)
    #    and freeze_release fail loudly instead of computing one on the fly.
    in_force_only = tuple(c for c in checks if getattr(c, "view", None) != "original")
    missing_orig = replace(rel, lens_unit_checks=in_force_only)
    with pytest.raises(ProblemError) as exc_missing:
        get_original_lens(missing_orig, ars, 2026, "task", require_stored_checks=True)
    assert exc_missing.value.code == "missing_lens_unit_checks"
    assert "release and freeze" in exc_missing.value.detail

    out_dir = tmp_path / "frozen_missing_orig_check"
    with pytest.raises(ProblemError) as exc_freeze:
        freeze_release(missing_orig, out_dir, spec_path=DEFAULT_SPEC_PATH)
    assert exc_freeze.value.code == "missing_lens_unit_checks"
    assert not out_dir.exists()
