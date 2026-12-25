"""System tests for ``Budget.years`` on PostgreSQL under ``SET ROLE malenter_api``.

Uses the shared ``database_url`` fixture (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset), migrates to ``head``, seeds
``published.*`` rows, and verifies that ``get_budget`` and ``freeze_release``
produce ``Budget.years`` matching the contract and ``get_plan`` totals under
``SET ROLE malenter_api``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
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
from haushalt.freeze import freeze_release, load_contract_validator
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter import db

pytestmark = pytest.mark.system


def _build_five_plan_release() -> PublishedRelease:
    """Build a synthetic 5-plan release (2021 and 2023..2026) with Y-2..Y+3 columns."""
    ars = "999990000000"
    plan_years = (2026, 2025, 2024, 2023, 2021)
    release = ReleaseRow(
        release_id=2,
        dataset_id="haushalt",
        label="2026-12-17.4",
        released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
        licence="CC-BY-4.0",
        ars=ars,
        area_name="Musterstadt",
        note="Five-plan fiscal year resolution test release",
    )

    documents: list[DocumentRow] = []
    units: list[UnitRow] = []
    amounts: list[AmountRow] = []

    for idx, plan_year in enumerate(plan_years, start=1):
        sha = f"{idx:064x}"
        documents.append(
            DocumentRow(
                plan_year=plan_year,
                kind="budget_plan",
                title=f"Haushaltsplan {plan_year} der Stadt Musterstadt",
                official_url=f"https://example.invalid/finanzen/Haushaltsplan_{plan_year}.pdf",
                sha256=sha,
                pages=6,
                fetched_at=datetime(plan_year, 1, 15, 10, 0, tzinfo=UTC),
                tables=1,
                held_back=0,
            )
        )
        units.append(
            UnitRow(
                plan_year=plan_year,
                slug="produktbudget-11110",
                level="Produktbudget",
                key="11110",
                code="1.1.1.10",
                name="Steuerung",
                parent_slug=None,
            )
        )
        cols: tuple[tuple[int, str, int | None], ...] = (
            (1, "result", plan_year - 2),
            (2, "plan", plan_year - 1),
            (3, "plan", plan_year),
            (4, "plan", plan_year + 1),
            (5, "plan", plan_year + 2),
            (6, "plan", plan_year + 3),
            (7, "commitment", None),
        )
        for col_no, kind, fy in cols:
            income = plan_year * 100 + col_no * 10
            expenses = plan_year * 100 + col_no * 10 + 5
            result = income - expenses
            for pos, (row_no, label, value) in enumerate(
                (
                    (10, "Summe der Ertraege", income),
                    (18, "Summe der Aufwendungen", expenses),
                    (26, "Jahresergebnis", result),
                ),
                start=1,
            ):
                amounts.append(
                    AmountRow(
                        ars=ars,
                        plan_year=plan_year,
                        statement="result",
                        unit_slug="produktbudget-11110",
                        part=1,
                        position=pos,
                        row_no=row_no,
                        item_no=None,
                        breakdown=None,
                        is_total=True,
                        account_groups=(),
                        label=label,
                        column_no=col_no,
                        kind=kind,
                        fiscal_year=fy,
                        amount_eur=value,
                        check_status="exact",
                        document_sha256=sha,
                        page=2,
                    )
                )

    return PublishedRelease(
        release=release,
        documents=tuple(documents),
        units=tuple(units),
        amounts=tuple(amounts),
        profile=SCHLESWIG_HOLSTEIN,
    )


@pytest.mark.timeout(30)
def test_budget_years_and_freeze_under_malenter_api(
    database_url: str,
    sample_release: PublishedRelease,
    seed_published_release: Callable[[psycopg.Connection[Any], PublishedRelease], None],
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """``get_budget`` and ``freeze_release`` serve ``years`` under ``SET ROLE malenter_api``."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        seed_published_release(conn, sample_release)

    ars = sample_release.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        budget_db = get_budget(conn, ars, profile=SCHLESWIG_HOLSTEIN)
        assert budget_db == get_budget(sample_release, ars)
        validator.validate("getBudget", f"/v1/budget/{ars}", budget_db)

        plans_by_year = {
            plan_year: {
                (t["fiscal_year"], t["role"]): t
                for t in get_plan(conn, ars, plan_year, profile=SCHLESWIG_HOLSTEIN)["totals"]
            }
            for plan_year in (2025, 2026)
        }
        assert [entry["fiscal_year"] for entry in budget_db["years"]] == [
            2023,
            2024,
            2025,
            2026,
            2027,
        ]
        for entry in budget_db["years"]:
            fy = entry["fiscal_year"]
            best = entry["best"]
            assert best["totals"] == plans_by_year[best["plan_year"]][(fy, best["role"])]
            if entry["planned"] is not None:
                planned = entry["planned"]
                assert (
                    planned["totals"] == plans_by_year[planned["plan_year"]][(fy, planned["role"])]
                )

        out_dir = tmp_path / "frozen_api"
        freeze_release(
            conn,
            out_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )
        frozen_budget = json.loads((out_dir / f"v1/budget/{ars}.json").read_text(encoding="utf-8"))
        assert frozen_budget == budget_db
        validator.validate("getBudget", f"/v1/budget/{ars}", frozen_budget)


@pytest.mark.timeout(30)
def test_budget_years_multi_plan_resolution_under_malenter_api(
    database_url: str,
    seed_published_release: Callable[[psycopg.Connection[Any], PublishedRelease], None],
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Five plans (2021, 2023..2026) in Postgres resolve fiscal years 2019..2029 identically to the contract."""
    db.upgrade(database_url, "head")
    five_plan = _build_five_plan_release()
    with psycopg.connect(database_url) as conn:
        seed_published_release(conn, five_plan)

    ars = five_plan.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        budget_db = get_budget(conn, ars, profile=SCHLESWIG_HOLSTEIN)
        validator.validate("getBudget", f"/v1/budget/{ars}", budget_db)

        summary = [
            (
                y["fiscal_year"],
                y["status"],
                (y["best"]["plan_year"], y["best"]["role"]),
                None if y["planned"] is None else (y["planned"]["plan_year"], y["planned"]["role"]),
            )
            for y in budget_db["years"]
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

        out_dir = tmp_path / "frozen_five_plan"
        freeze_release(
            conn,
            out_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )
        frozen_budget = json.loads((out_dir / f"v1/budget/{ars}.json").read_text(encoding="utf-8"))
        assert frozen_budget == budget_db
        validator.validate("getBudget", f"/v1/budget/{ars}", frozen_budget)
