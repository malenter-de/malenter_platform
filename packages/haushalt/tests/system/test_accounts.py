"""End-to-end PostgreSQL system test for annual accounts: load, release, freeze as malenter_api.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset. Uses only
synthetic PDFs built in memory (no pages of real municipal documents) and a
synthetic 12-digit ARS.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from budget_pdf.plans import Column, Reading, Row, Table, Unit
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.instance import load_instance, load_source
from haushalt.load import load_reading
from haushalt.release import release
from malenter import db

pytestmark = pytest.mark.system

SYNTHETIC_ARS = "999990000001"


def _synthetic_accounts_reading(
    closing_year: int,
    *,
    prev_income_cents: int,
    prev_expenses_cents: int,
    income_cents: int,
    expenses_cents: int,
) -> Reading:
    """Build a minimal passing annual accounts Reading (result + financial) in cents."""
    prev_res = prev_income_cents - prev_expenses_cents
    cur_res = income_cents - expenses_cents
    plan_inc = income_cents + 5_000
    plan_exp = expenses_cents + 3_000
    plan_res = plan_inc - plan_exp

    res_cols = [
        Column(4, "result", closing_year - 1, 266.0),
        Column(5, "plan", closing_year, 326.0),
        Column(6, "result", closing_year, 386.0),
        Column(8, "carryover", closing_year + 1, 506.0),
    ]
    res_rows: dict[int, Row] = {}
    for n in range(1, 10):
        v_p = prev_income_cents if n == 1 else 0
        v_pl = plan_inc if n == 1 else 0
        v_a = income_cents if n == 1 else 0
        res_rows[n] = Row(
            n,
            75,
            words=[f"Ertrag {n}"],
            amounts={4: v_p, 5: v_pl, 6: v_a},
            comparison=v_pl - v_a,
            dashes={8},
        )
    res_rows[10] = Row(
        10,
        75,
        words=["Erträge"],
        amounts={4: prev_income_cents, 5: plan_inc, 6: income_cents},
        operator="=",
        comparison=plan_inc - income_cents,
        dashes={8},
    )
    for n in range(11, 17):
        v_p = prev_expenses_cents if n == 11 else 0
        v_pl = plan_exp if n == 11 else 0
        v_a = expenses_cents if n == 11 else 0
        res_rows[n] = Row(
            n,
            75,
            words=[f"Aufwand {n}"],
            amounts={4: v_p, 5: v_pl, 6: v_a, 8: 0},
            comparison=v_pl - v_a,
        )
    res_rows[17] = Row(
        17,
        75,
        words=["Aufwendungen"],
        amounts={4: prev_expenses_cents, 5: plan_exp, 6: expenses_cents, 8: 0},
        operator="=",
        comparison=plan_exp - expenses_cents,
    )
    res_rows[18] = Row(
        18,
        75,
        words=["Ergebnis laufend"],
        amounts={4: prev_res, 5: plan_res, 6: cur_res, 8: 0},
        operator="=",
        comparison=plan_res - cur_res,
    )
    res_rows[19] = Row(
        19, 75, words=["Finanzerträge"], amounts={4: 0, 5: 0, 6: 0}, comparison=0, dashes={8}
    )
    res_rows[20] = Row(
        20,
        75,
        words=["Finanzaufwendungen"],
        amounts={4: 0, 5: 0, 6: 0, 8: 0},
        operator="-",
        comparison=0,
    )
    res_rows[21] = Row(
        21,
        75,
        words=["Finanzergebnis"],
        amounts={4: 0, 5: 0, 6: 0, 8: 0},
        operator="=",
        comparison=0,
    )
    res_rows[22] = Row(
        22,
        75,
        words=["Jahresergebnis"],
        amounts={4: prev_res, 5: plan_res, 6: cur_res, 8: 0},
        operator="=",
        comparison=plan_res - cur_res,
    )
    res_table = Table(
        statement="result",
        year=closing_year,
        unit=Unit("", None, None, ""),
        parents=[],
        columns=res_cols,
        rows=res_rows,
        pages=[75],
        overall=True,
        accounts=True,
        cents=True,
        comparison_column=7,
    )
    return Reading(tables=[res_table], pages=90)


def _synthetic_plan_reading(
    plan_year: int,
    *,
    actual_income_eur: int,
    actual_expenses_eur: int,
) -> Reading:
    """Build a minimal passing budget plan Reading for ``plan_year`` (result table)."""
    cols = [
        Column(4, "result", plan_year - 2, 274.0),
        Column(5, "plan", plan_year - 1, 327.0),
        Column(6, "plan", plan_year, 380.0),
    ]
    act_res = actual_income_eur - actual_expenses_eur
    rows: dict[int, Row] = {}
    for n in range(1, 27):
        if n == 1 or n == 10:
            amts = {4: actual_income_eur, 5: 1000, 6: 1100}
        elif n == 11 or n == 18:
            amts = {4: actual_expenses_eur, 5: 950, 6: 1050}
        elif n in (19, 23, 26):
            amts = {4: act_res, 5: 50, 6: 50}
        else:
            amts = {4: 0, 5: 0, 6: 0}
        rows[n] = Row(n, 10, words=[f"Zeile {n}"], amounts=amts)
    root = Unit("Gesamtbudget", None, None, "Gesamthaushalt")
    leaf = Unit("Produktbudget", "11101", "1.1.1.01", "Steuerung")
    t_root = Table(
        statement="result",
        year=plan_year,
        unit=root,
        parents=[],
        columns=cols,
        rows=rows,
        pages=[10],
    )
    t_leaf = Table(
        statement="result",
        year=plan_year,
        unit=leaf,
        parents=[root],
        columns=cols,
        rows=rows,
        pages=[11],
    )
    return Reading(tables=[t_root, t_leaf], pages=20)


def _setup_synthetic_instance(base: Path) -> tuple[Path, dict[str, tuple[str, int]]]:
    """Create a minimal instance directory with two accounts and one plan in source state."""
    inst = base / "instance"
    sources = inst / "sources"
    sources.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f"""
root_levels = ["Gesamtbudget"]

[area]
level = "municipality"
ars = "{SYNTHETIC_ARS}"
name = "Testgemeinde"
""",
        encoding="utf-8",
    )
    (sources / "budget_documents.toml").write_text(
        """
id = "test_budget_documents"
title = "Test budget documents"
publisher = "Testgemeinde"
address = "https://example.invalid/budget"
licence = "CC-BY-4.0"
terms = "Test fixture"
""",
        encoding="utf-8",
    )
    docs_meta = {
        "Jahresabschluss_2023.pdf": (hashlib.sha256(b"ja-2023").hexdigest(), 1001),
        "Jahresabschluss_2024.pdf": (hashlib.sha256(b"ja-2024").hexdigest(), 1002),
        "Haushaltsplan_2025.pdf": (hashlib.sha256(b"hp-2025").hexdigest(), 2005),
    }
    state = {
        "source": "test_budget_documents",
        "checked": "2026-12-16T12:00:00+00:00",
        "documents": [
            {
                "url": "https://example.invalid/finanzen/Jahresabschluss_2023.pdf",
                "title": "Jahresabschluss 2023",
                "found_on": "https://example.invalid/finanzen",
                "kind": "annual_accounts",
                "year": 2023,
                "bytes": 1001,
                "last_modified": "Wed, 16 Dec 2026 12:00:00 GMT",
                "etag": None,
            },
            {
                "url": "https://example.invalid/finanzen/Jahresabschluss_2024.pdf",
                "title": "Jahresabschluss 2024",
                "found_on": "https://example.invalid/finanzen",
                "kind": "annual_accounts",
                "year": 2024,
                "bytes": 1002,
                "last_modified": "Wed, 16 Dec 2026 12:00:00 GMT",
                "etag": None,
            },
            {
                "url": "https://example.invalid/finanzen/Haushaltsplan_2025.pdf",
                "title": "Haushaltsplan 2025",
                "found_on": "https://example.invalid/finanzen",
                "kind": "budget_plan",
                "year": 2025,
                "bytes": 2005,
                "last_modified": "Wed, 16 Dec 2026 12:00:00 GMT",
                "etag": None,
            },
        ],
    }
    (sources / "budget_documents.state.json").write_text(json.dumps(state), encoding="utf-8")
    return inst, docs_meta


@pytest.mark.timeout(60)
def test_accounts_load_release_and_freeze_as_malenter_api(
    database_url: str,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Load two accounts and a plan, release, freeze under malenter_api, and validate everything."""
    db.upgrade(database_url, "head")
    inst_dir, docs_meta = _setup_synthetic_instance(tmp_path)
    instance = load_instance(inst_dir)
    source = load_source(inst_dir, "budget_documents")
    fetched_at = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)

    with psycopg.connect(database_url) as conn:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO core.dataset (id, title, description, licence, cadence)
                VALUES ('haushalt', 'Haushalt', 'Municipal budget dataset', 'CC-BY-4.0', 'yearly')
                """
            )

        # Load two annual accounts (2023 and 2024, matching to the exact cent on 2023)
        # and one budget plan (2025, printing 2023 actual off by +3 EUR income, 0 expenses).
        r2023 = _synthetic_accounts_reading(
            2023,
            prev_income_cents=90_000,
            prev_expenses_cents=85_000,
            income_cents=100_040,
            expenses_cents=90_010,
        )
        r2024 = _synthetic_accounts_reading(
            2024,
            prev_income_cents=100_040,
            prev_expenses_cents=90_010,
            income_cents=120_050,
            expenses_cents=110_000,
        )
        r_plan = _synthetic_plan_reading(2025, actual_income_eur=1003, actual_expenses_eur=900)

        sha23, sz23 = docs_meta["Jahresabschluss_2023.pdf"]
        load_reading(
            conn,
            r2023,
            instance=instance,
            source=source,
            plan_year=2023,
            filename="Jahresabschluss_2023.pdf",
            sha256=sha23,
            file_bytes=sz23,
            fetched_at=fetched_at,
        )
        sha24, sz24 = docs_meta["Jahresabschluss_2024.pdf"]
        load_reading(
            conn,
            r2024,
            instance=instance,
            source=source,
            plan_year=2024,
            filename="Jahresabschluss_2024.pdf",
            sha256=sha24,
            file_bytes=sz24,
            fetched_at=fetched_at,
        )
        sha25, sz25 = docs_meta["Haushaltsplan_2025.pdf"]
        load_reading(
            conn,
            r_plan,
            instance=instance,
            source=source,
            plan_year=2025,
            filename="Haushaltsplan_2025.pdf",
            sha256=sha25,
            file_bytes=sz25,
            fetched_at=fetched_at,
        )

        rel_res = release(
            conn,
            instance,
            released_by="tester",
            out_dir=tmp_path / "releases",
            released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
            corrections=(),
        )
        assert rel_res.released is True
        assert len(rel_res.accounts_checks.previous_year) == 1
        assert rel_res.accounts_checks.previous_year[0].matches is True
        assert len(rel_res.accounts_checks.plan_comparisons) == 1
        assert rel_res.accounts_checks.plan_comparisons[0].income_diff_eur == 3

    # Freeze strictly under malenter_api (reads published.* only) and validate every file.
    api_dir = tmp_path / "api"
    validator = load_contract_validator(haushalt_openapi_spec)
    with psycopg.connect(database_url) as api_conn, api_conn.transaction():
        api_conn.execute("SET LOCAL ROLE malenter_api")
        written = freeze_release(
            api_conn, api_dir, release="latest", spec_path=haushalt_openapi_spec
        )

    rel_paths = {p.relative_to(api_dir).as_posix() for p in written}
    assert f"v1/budget/{SYNTHETIC_ARS}/accounts/2023.json" in rel_paths
    assert f"v1/budget/{SYNTHETIC_ARS}/accounts/2024.json" in rel_paths

    budget = json.loads((api_dir / f"v1/budget/{SYNTHETIC_ARS}.json").read_text(encoding="utf-8"))
    validator.validate("getBudget", f"/v1/budget/{SYNTHETIC_ARS}", budget)
    by_year = {entry["fiscal_year"]: entry for entry in budget["years"]}
    # 2024 has no plan actual column (plan 2025 prints 2024 as previous_plan), yet status == "actual".
    assert by_year[2024]["status"] == "actual"
    assert by_year[2024]["best"]["role"] == "previous_plan"
    assert by_year[2024]["accounts"]["totals"]["income"] == 1201  # 1200.50 rounded half away from 0

    acc24 = json.loads(
        (api_dir / f"v1/budget/{SYNTHETIC_ARS}/accounts/2024.json").read_text(encoding="utf-8")
    )
    validator.validate("getAccounts", f"/v1/budget/{SYNTHETIC_ARS}/accounts/2024", acc24)
    assert acc24["checks"]["previous_year"]["matches"] is True

    acc23 = json.loads(
        (api_dir / f"v1/budget/{SYNTHETIC_ARS}/accounts/2023.json").read_text(encoding="utf-8")
    )
    validator.validate("getAccounts", f"/v1/budget/{SYNTHETIC_ARS}/accounts/2023", acc23)
    assert acc23["checks"]["plan_comparisons"][0]["income_diff_eur"] == 3
