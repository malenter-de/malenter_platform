"""System tests for lens ``kinds`` on PostgreSQL under ``SET ROLE malenter_api``.

Uses the shared ``database_url`` fixture (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset), migrates to ``head``, seeds
``published.*`` rows, and verifies that ``get_lens`` and ``freeze_release``
carry ``kinds``, satisfy the kind-to-figures identity, and validate against
``spec/api/haushalt.openapi.yaml`` after ``SET ROLE malenter_api``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg
import pytest

from budget_pdf.forms import RULES
from haushalt.answers import PublishedRelease, get_lens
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


def _assert_exact_node_identity(nodes: list[dict[str, Any]]) -> None:
    """Verify exact kind-to-figures identity across every node and column."""
    income_row = RULES["result"][0].total
    expenses_row = RULES["result"][1].total

    for node in nodes:
        assert "kinds" in node
        figures = node["figures"]
        kinds = node["kinds"]
        if not figures:
            assert kinds == []
            continue
        assert kinds, f"Node {node['id']!r} has figures but empty kinds"
        for col_idx, fig in enumerate(figures):
            inc_sum = sum(
                k["amounts"][col_idx]
                for k in kinds
                if k["feeds"] == income_row and k["amounts"][col_idx] is not None
            )
            exp_sum = sum(
                k["amounts"][col_idx]
                for k in kinds
                if k["feeds"] == expenses_row and k["amounts"][col_idx] is not None
            )
            res_sum = sum(
                k["sign"] * k["amounts"][col_idx]
                for k in kinds
                if k["amounts"][col_idx] is not None
            )
            assert inc_sum == fig["income"]
            assert exp_sum == fig["expenses"]
            assert res_sum == fig["result"]


@pytest.mark.timeout(30)
def test_lens_answers_carry_kinds_and_validate_under_malenter_api(
    database_url: str,
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Migrated database answers carry ``kinds`` and validate after ``SET ROLE malenter_api``."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _seed_published_release(conn, sample_release)

    ars = sample_release.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        for plan_year in (2026, 2025):
            for lens in ("task", "department"):
                tree = get_lens(conn, ars, plan_year, lens)
                validator.validate(
                    "getLens",
                    f"/v1/budget/{ars}/plans/{plan_year}/lenses/{lens}",
                    tree,
                )
                _assert_exact_node_identity(tree["nodes"])

        dept_2026 = get_lens(conn, ars, 2026, "department")
        dept_by_id = {node["id"]: node for node in dept_2026["nodes"]}
        assert dept_by_id["finanz-55199"]["kinds"] == []
        assert dept_by_id["budgetgruppe-100"]["kinds"]

        out_dir = tmp_path / "frozen_api"
        freeze_release(conn, out_dir, release="latest", spec_path=haushalt_openapi_spec)

        for plan_year in (2026, 2025):
            for lens in ("task", "department"):
                lens_path = out_dir / f"v1/budget/{ars}/plans/{plan_year}/lenses/{lens}.json"
                parsed = json.loads(lens_path.read_text(encoding="utf-8"))
                validator.validate(
                    "getLens",
                    f"/v1/budget/{ars}/plans/{plan_year}/lenses/{lens}",
                    parsed,
                )
                _assert_exact_node_identity(parsed["nodes"])
