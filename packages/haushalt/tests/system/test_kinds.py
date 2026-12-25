"""System tests for lens ``kinds`` on PostgreSQL under ``SET ROLE malenter_api``.

Uses the shared ``database_url`` fixture (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset), migrates to ``head``, seeds
``published.*`` rows, and verifies that ``get_lens`` and ``freeze_release``
carry ``kinds``, satisfy the kind-to-figures identity, and validate against
``spec/api/haushalt.openapi.yaml`` after ``SET ROLE malenter_api``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest

from haushalt.answers import PublishedRelease, get_lens
from haushalt.freeze import freeze_release, load_contract_validator
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.forms import RULES
from malenter import db

pytestmark = pytest.mark.system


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
    seed_published_release: Callable[[psycopg.Connection[Any], PublishedRelease], None],
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Migrated database answers carry ``kinds`` and validate after ``SET ROLE malenter_api``."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        seed_published_release(conn, sample_release)

    ars = sample_release.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        for plan_year in (2026, 2025):
            for lens in ("task", "department"):
                tree = get_lens(conn, ars, plan_year, lens, profile=SCHLESWIG_HOLSTEIN)
                validator.validate(
                    "getLens",
                    f"/v1/budget/{ars}/plans/{plan_year}/lenses/{lens}",
                    tree,
                )
                _assert_exact_node_identity(tree["nodes"])

        dept_2026 = get_lens(conn, ars, 2026, "department", profile=SCHLESWIG_HOLSTEIN)
        dept_by_id = {node["id"]: node for node in dept_2026["nodes"]}
        assert dept_by_id["finanz-55199"]["kinds"] == []
        assert dept_by_id["budgetgruppe-100"]["kinds"]

        out_dir = tmp_path / "frozen_api"
        freeze_release(
            conn,
            out_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )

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
