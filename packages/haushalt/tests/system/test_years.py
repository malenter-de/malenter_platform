"""System tests for ``Budget.years`` on PostgreSQL under ``SET ROLE malenter_api``.

Uses the shared ``database_url`` fixture (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset), migrates to ``head``, seeds
``published.*`` rows, and verifies that ``get_budget`` and ``freeze_release``
produce ``Budget.years`` matching the contract and ``get_plan`` totals under
``SET ROLE malenter_api``.
"""

from __future__ import annotations

import json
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
from malenter import db

pytestmark = pytest.mark.system


def _seed_published_release(conn: psycopg.Connection[Any], sample: PublishedRelease) -> None:
    """Insert ``core.dataset``, ``core.release`` and ``published.*`` rows for ``sample``."""
    rel = sample.release
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO core.dataset (id, title, description, licence, cadence)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (rel.dataset_id, "Haushalt", "Municipal budget dataset", rel.licence, "yearly"),
        )
        cur.execute(
            """
            INSERT INTO core.release (id, dataset_id, label, released_at, released_by, note)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (rel.release_id, rel.dataset_id, rel.label, rel.released_at, "test", rel.note),
        )
        cur.execute(
            """
            INSERT INTO published.release
                (release_id, dataset_id, label, released_at, licence, ars, area_name, note)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                rel.release_id,
                rel.dataset_id,
                rel.label,
                rel.released_at,
                rel.licence,
                rel.ars,
                rel.area_name,
                rel.note,
            ),
        )
        cur.executemany(
            """
            INSERT INTO published.haushalt_document
                (release_id, plan_year, kind, title, official_url, sha256, pages, fetched_at,
                 tables, held_back)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    rel.release_id,
                    doc.plan_year,
                    doc.kind,
                    doc.title,
                    doc.official_url,
                    doc.sha256,
                    doc.pages,
                    doc.fetched_at,
                    doc.tables,
                    doc.held_back,
                )
                for doc in sample.documents
            ],
        )
        held_back_rows = [
            (
                rel.release_id,
                doc.sha256,
                held.unit_slug,
                held.level,
                held.key,
                held.unit_name,
                held.statement,
                held.part,
                held.reason,
            )
            for doc in sample.documents
            for held in doc.held_back_tables
        ]
        if held_back_rows:
            cur.executemany(
                """
                INSERT INTO published.haushalt_held_back
                    (release_id, sha256, unit_slug, level, key, unit_name, statement, part, reason)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                held_back_rows,
            )
        cur.executemany(
            """
            INSERT INTO published.haushalt_unit
                (release_id, plan_year, slug, level, key, code, name, parent_slug)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    rel.release_id,
                    unit.plan_year,
                    unit.slug,
                    unit.level,
                    unit.key,
                    unit.code,
                    unit.name,
                    unit.parent_slug,
                )
                for unit in sample.units
            ],
        )
        cur.executemany(
            """
            INSERT INTO published.haushalt_amount
                (release_id, ars, plan_year, statement, unit_slug, part, position, row_no,
                 item_no, breakdown, is_total, account_groups, label, column_no, kind,
                 fiscal_year, amount_eur, check_status, document_sha256, page)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    rel.release_id,
                    amt.ars,
                    amt.plan_year,
                    amt.statement,
                    amt.unit_slug,
                    amt.part,
                    amt.position,
                    amt.row_no,
                    amt.item_no,
                    amt.breakdown,
                    amt.is_total,
                    list(amt.account_groups),
                    amt.label,
                    amt.column_no,
                    amt.kind,
                    amt.fiscal_year,
                    amt.amount_eur,
                    amt.check_status,
                    amt.document_sha256,
                    amt.page,
                )
                for amt in sample.amounts
            ],
        )
        from haushalt.income import compute_income_checks
        from haushalt.release import _insert_income_checks

        checks = sample.income_checks or compute_income_checks(sample)
        _insert_income_checks(cur, release_id=rel.release_id, checks=checks)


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
    )


@pytest.mark.timeout(30)
def test_budget_years_and_freeze_under_malenter_api(
    database_url: str,
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """``get_budget`` and ``freeze_release`` serve ``years`` under ``SET ROLE malenter_api``."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _seed_published_release(conn, sample_release)

    ars = sample_release.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        budget_db = get_budget(conn, ars)
        assert budget_db == get_budget(sample_release, ars)
        validator.validate("getBudget", f"/v1/budget/{ars}", budget_db)

        plans_by_year = {
            plan_year: {
                (t["fiscal_year"], t["role"]): t for t in get_plan(conn, ars, plan_year)["totals"]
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
        freeze_release(conn, out_dir, release="latest", spec_path=haushalt_openapi_spec)
        frozen_budget = json.loads((out_dir / f"v1/budget/{ars}.json").read_text(encoding="utf-8"))
        assert frozen_budget == budget_db
        validator.validate("getBudget", f"/v1/budget/{ars}", frozen_budget)


@pytest.mark.timeout(30)
def test_budget_years_multi_plan_resolution_under_malenter_api(
    database_url: str,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Five plans (2021, 2023..2026) in Postgres resolve fiscal years 2019..2029 identically to the contract."""
    db.upgrade(database_url, "head")
    five_plan = _build_five_plan_release()
    with psycopg.connect(database_url) as conn:
        _seed_published_release(conn, five_plan)

    ars = five_plan.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        budget_db = get_budget(conn, ars)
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
        freeze_release(conn, out_dir, release="latest", spec_path=haushalt_openapi_spec)
        frozen_budget = json.loads((out_dir / f"v1/budget/{ars}.json").read_text(encoding="utf-8"))
        assert frozen_budget == budget_db
        validator.validate("getBudget", f"/v1/budget/{ars}", frozen_budget)
