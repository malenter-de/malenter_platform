"""System tests for ``haushalt.answers`` and ``haushalt.freeze`` against PostgreSQL.

Every database test uses the shared ``database_url`` fixture (which skips cleanly
when ``MALENTER_TEST_DATABASE_URL`` is unset), migrates to ``head``, populates
``published.*`` by SQL inserts, and verifies answers and freezing under
``SET ROLE malenter_api``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import psycopg
import pytest

from haushalt.answers import (
    ProblemError,
    PublishedRelease,
    get_budget,
    get_lens,
    get_plan,
    get_unit,
    list_budgets,
    list_documents,
)
from haushalt.freeze import (
    build_frozen_answers,
    freeze_release,
    load_contract_validator,
)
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


def test_freeze_cli_reports_missing_database_url_in_fresh_interpreter(
    tmp_path: Path,
    haushalt_openapi_spec: Path,
) -> None:
    """Even without a database server, ``python -m haushalt.freeze`` reports missing config cleanly."""
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt.freeze",
            "--release",
            "latest",
            "--out",
            str(tmp_path / "out"),
            "--spec",
            str(haushalt_openapi_spec),
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert run.stdout == ""
    assert "MALENTER_DATABASE_URL" in run.stderr


@pytest.mark.timeout(30)
def test_answers_and_freeze_against_published_under_malenter_api(
    database_url: str,
    cli_database_env: dict[str, str],
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Answers work under ``SET ROLE malenter_api``, freeze writes valid files, unknown year raises."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _seed_published_release(conn, sample_release)

    ars = sample_release.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)
    expected_answers = build_frozen_answers(sample_release)
    expected_by_path = {
        address.lstrip("/") + ".json": (op_id, address, payload)
        for op_id, address, payload in expected_answers
    }

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        budgets_db = list_budgets(conn)
        assert budgets_db == list_budgets(sample_release)
        validator.validate("listBudgets", "/v1/budget", budgets_db)

        budget_db = get_budget(conn, ars)
        assert budget_db == get_budget(sample_release, ars)
        validator.validate("getBudget", f"/v1/budget/{ars}", budget_db)

        docs_db = list_documents(conn, ars)
        assert docs_db == list_documents(sample_release, ars)
        validator.validate("listDocuments", f"/v1/budget/{ars}/documents", docs_db)

        for plan_year in (2026, 2025):
            plan_db = get_plan(conn, ars, plan_year)
            assert plan_db == get_plan(sample_release, ars, plan_year)
            validator.validate("getPlan", f"/v1/budget/{ars}/plans/{plan_year}", plan_db)
            for lens in ("task", "department"):
                lens_db = get_lens(conn, ars, plan_year, lens)
                assert lens_db == get_lens(sample_release, ars, plan_year, lens)
                validator.validate(
                    "getLens",
                    f"/v1/budget/{ars}/plans/{plan_year}/lenses/{lens}",
                    lens_db,
                )

        for unit in sample_release.units:
            unit_db = get_unit(conn, ars, unit.plan_year, unit.slug)
            assert unit_db == get_unit(sample_release, ars, unit.plan_year, unit.slug)
            validator.validate(
                "getUnit",
                f"/v1/budget/{ars}/plans/{unit.plan_year}/units/{unit.slug}",
                unit_db,
            )

        # Unknown plan year raises ProblemError with its code and allowed values.
        with pytest.raises(ProblemError) as err_info:
            get_plan(conn, ars, 2019)
        assert err_info.value.code == "unknown_plan_year"
        assert err_info.value.allowed == ("2026", "2025")
        validator.validate_component(
            "Problem", f"/v1/budget/{ars}/plans/2019", err_info.value.to_dict()
        )

        # Freezing directly via the malenter_api connection writes bytes identical to in-memory answers.
        api_dir = tmp_path / "api_from_role"
        written = freeze_release(conn, api_dir, release="latest", spec_path=haushalt_openapi_spec)
        assert {p.relative_to(api_dir).as_posix() for p in written} == set(expected_by_path)
        for path in written:
            rel_path = path.relative_to(api_dir).as_posix()
            raw_text = path.read_text(encoding="utf-8")
            parsed = json.loads(raw_text)
            op_id, address, expected_payload = expected_by_path[rel_path]
            assert parsed == expected_payload
            assert (
                raw_text
                == json.dumps(expected_payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
            )
            validator.validate(op_id, address, parsed)

    # Freezing via ``python -m haushalt.freeze`` CLI produces the exact same validated files.
    cli_dir = tmp_path / "api_from_cli"
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt.freeze",
            "--release",
            sample_release.release.label,
            "--out",
            str(cli_dir),
            "--spec",
            str(haushalt_openapi_spec),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    assert run.stderr == ""
    assert str(len(expected_by_path)) in run.stdout

    actual_files = {p.relative_to(cli_dir).as_posix() for p in cli_dir.rglob("*.json")}
    assert actual_files == set(expected_by_path)
    for rel_path, (op_id, address, expected_payload) in expected_by_path.items():
        text = (cli_dir / rel_path).read_text(encoding="utf-8")
        parsed = json.loads(text)
        assert parsed == expected_payload
        assert (
            text
            == json.dumps(expected_payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        )
        validator.validate(op_id, address, parsed)
