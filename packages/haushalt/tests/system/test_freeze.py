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
from collections.abc import Callable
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
from haushalt.caveats import compute_caveat_checks
from haushalt.freeze import (
    build_frozen_answers,
    freeze_release,
    load_contract_validator,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter import db

pytestmark = pytest.mark.system


def _write_sh_instance(tmp_path: Path) -> Path:
    inst_dir = tmp_path / "inst"
    inst_dir.mkdir(exist_ok=True)
    (inst_dir / "instance.toml").write_text(
        'state = "SH"\n'
        'root_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "010550028028"\nname = "Gemeinde Malente"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    return inst_dir


# Two fresh interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_freeze_cli_reports_missing_database_url_in_fresh_interpreter(
    tmp_path: Path,
    haushalt_openapi_spec: Path,
) -> None:
    """Even without a database server, ``python -m haushalt.freeze`` reports missing config cleanly."""
    inst_dir = _write_sh_instance(tmp_path)
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt.freeze",
            "--instance",
            str(inst_dir),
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
    seed_published_release: Callable[[psycopg.Connection[Any], PublishedRelease], None],
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Answers work under ``SET ROLE malenter_api``, freeze writes valid files, unknown year raises."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        seed_published_release(conn, sample_release)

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

        budgets_db = list_budgets(conn, profile=SCHLESWIG_HOLSTEIN)
        assert budgets_db == list_budgets(sample_release)
        validator.validate("listBudgets", "/v1/budget", budgets_db)

        budget_db = get_budget(conn, ars, profile=SCHLESWIG_HOLSTEIN)
        assert budget_db == get_budget(sample_release, ars)
        validator.validate("getBudget", f"/v1/budget/{ars}", budget_db)

        docs_db = list_documents(conn, ars, profile=SCHLESWIG_HOLSTEIN)
        assert docs_db == list_documents(sample_release, ars)
        validator.validate("listDocuments", f"/v1/budget/{ars}/documents", docs_db)

        for plan_year in (2026, 2025):
            plan_db = get_plan(conn, ars, plan_year, profile=SCHLESWIG_HOLSTEIN)
            assert plan_db == get_plan(sample_release, ars, plan_year)
            validator.validate("getPlan", f"/v1/budget/{ars}/plans/{plan_year}", plan_db)
            for lens in ("task", "department"):
                lens_db = get_lens(conn, ars, plan_year, lens, profile=SCHLESWIG_HOLSTEIN)
                assert lens_db == get_lens(sample_release, ars, plan_year, lens)
                validator.validate(
                    "getLens",
                    f"/v1/budget/{ars}/plans/{plan_year}/lenses/{lens}",
                    lens_db,
                )

        for unit in sample_release.units:
            unit_db = get_unit(conn, ars, unit.plan_year, unit.slug, profile=SCHLESWIG_HOLSTEIN)
            assert unit_db == get_unit(sample_release, ars, unit.plan_year, unit.slug)
            validator.validate(
                "getUnit",
                f"/v1/budget/{ars}/plans/{unit.plan_year}/units/{unit.slug}",
                unit_db,
            )

        # Unknown plan year raises ProblemError with its code and allowed values.
        with pytest.raises(ProblemError) as err_info:
            get_plan(conn, ars, 2019, profile=SCHLESWIG_HOLSTEIN)
        assert err_info.value.code == "unknown_plan_year"
        assert err_info.value.allowed == ("2026", "2025")
        validator.validate_component(
            "Problem", f"/v1/budget/{ars}/plans/2019", err_info.value.to_dict()
        )

        # Freezing directly via the malenter_api connection writes bytes identical to in-memory answers.
        api_dir = tmp_path / "api_from_role"
        written = freeze_release(
            conn,
            api_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )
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
    inst_dir = _write_sh_instance(tmp_path)
    cli_dir = tmp_path / "api_from_cli"
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt.freeze",
            "--instance",
            str(inst_dir),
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
    # No population is released here, and the freeze says so; it says nothing else.
    assert run.stderr.splitlines() == [
        f"warning: no released population answer for {sample_release.release.ars}; "
        "debt_per_resident series will be empty"
    ]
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


@pytest.mark.timeout(30)
def test_freeze_roundtrips_note_en_through_published_tables(
    database_url: str,
    sample_release: PublishedRelease,
    seed_published_release: Callable[[psycopg.Connection[Any], PublishedRelease], None],
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """published.haushalt_correction and haushalt_held_back round-trip note_en into frozen JSON."""
    from dataclasses import replace

    from haushalt.answers import CorrectionRow, HeldBackRow

    db.upgrade(database_url, "head")
    doc0 = sample_release.documents[0]
    enriched = replace(
        sample_release,
        documents=(
            replace(
                doc0,
                held_back=1,
                held_back_tables=(
                    HeldBackRow(
                        unit_slug="budgetgruppe-3103",
                        level="Budgetgruppe",
                        key="3103",
                        unit_name="Brandschutz",
                        statement="result",
                        part=1,
                        reason="whole budget printed",
                        note_en="Prints whole budget totals under this unit.",
                    ),
                ),
                corrections=(
                    CorrectionRow(
                        kind="amend",
                        unit_slug="produktbudget-11110",
                        unit_level="Produktbudget",
                        unit_key="11110",
                        unit_name="Steuerung",
                        statement="result",
                        part=1,
                        page=106,
                        printed_level=None,
                        printed_key=None,
                        printed_name=None,
                        row_no=24,
                        item_no=None,
                        label="Interne Erträge",
                        column_no=6,
                        fiscal_year=2026,
                        column_kind="plan",
                        printed_eur=-300,
                        corrected_eur=0,
                        note="Im Plan stehen versehentlich -300 EUR.",
                        note_en="The plan erroneously prints -€300.",
                    ),
                ),
            ),
            *sample_release.documents[1:],
        ),
    )
    # The sample's stored counts belong to its own documents; a release counts what it publishes.
    enriched = replace(
        enriched, caveat_checks=compute_caveat_checks(replace(enriched, caveat_checks=()))
    )
    with psycopg.connect(database_url) as conn:
        seed_published_release(conn, enriched)

    out_dir = tmp_path / "api"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()
        freeze_release(
            conn,
            out_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )

    ars = enriched.release.ars
    docs_json = json.loads((out_dir / f"v1/budget/{ars}/documents.json").read_text("utf-8"))
    assert docs_json["documents"][0]["corrections"][0]["note_en"] == (
        "The plan erroneously prints -€300."
    )
    assert docs_json["documents"][0]["held_back_tables"][0]["note_en"] == (
        "Prints whole budget totals under this unit."
    )
