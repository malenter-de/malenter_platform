"""End-to-end PostgreSQL system test for series, comparisons, flow, and investment checks.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset. Verifies:
1. ``release()`` populates ``published.haushalt_flow_check`` and
   ``published.haushalt_investment_check`` (migration 0021).
2. ``freeze_release()`` writes OpenAPI-valid ``series.json``,
   ``comparisons/{year}.json``, ``flow/{year}.json``, and
   ``investments/{year}.json``.
3. Deleting rows from either check table (simulating an older release predating
   migration 0021) aborts ``freeze_release()`` with the re-release / re-freeze
   sentence.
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
from haushalt.release import format_release_summary, release
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter import db

pytestmark = pytest.mark.system

SYNTHETIC_ARS = "999990000012"
REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "haushalt.openapi.yaml"


def _synthetic_reading(plan_year: int) -> Reading:
    cols = [
        Column(5, "result", plan_year - 2, 320.0),
        Column(6, "plan", plan_year, 386.0),
    ]
    root_unit = Unit(level="Gesamtbudget", key=None, code=None, name="Gesamt")
    leaf_unit = Unit(
        level="Produktbudget",
        key="11101",
        code="1.1.1",
        name="Verwaltung",
    )

    def _result_rows(
        income: int,
        expenses: int,
        *,
        actual_income: int | None = None,
        actual_expenses: int | None = None,
    ) -> dict[int, Row]:
        act_inc = income if actual_income is None else actual_income
        act_exp = expenses if actual_expenses is None else actual_expenses
        printed_plan = {1: income, 10: income, 11: expenses, 18: expenses}
        printed_plan |= dict.fromkeys((19, 23, 26), income - expenses)
        printed_act = {1: act_inc, 10: act_inc, 11: act_exp, 18: act_exp}
        printed_act |= dict.fromkeys((19, 23, 26), act_inc - act_exp)
        totals = {10, 18, 19, 22, 23, 26}
        return {
            number: Row(
                number,
                5,
                words=[f"Zeile {number}"],
                amounts={5: printed_act.get(number, 0), 6: printed_plan.get(number, 0)},
                operator="=" if number in totals else None,
            )
            for number in range(1, 27)
        }

    def _financial_rows(
        op_in: int, op_out: int, inv_out: int, borrowing: int | None = None
    ) -> dict[int, Row]:
        printed = {
            1: op_in,
            9: op_in,
            10: op_out,
            16: op_out,
            17: op_in - op_out,
            26: 0,
            29: inv_out,
            34: inv_out,
            35: -inv_out,
            36: (op_in - op_out) - inv_out,
        }
        totals = {9, 16, 17, 26, 34, 35, 36}
        last_row = 36
        if borrowing is not None:
            printed |= {37: borrowing, 43: borrowing, 44: printed[36] + borrowing}
            totals |= {43, 44}
            last_row = 44
        return {
            number: Row(
                number,
                6,
                words=[f"Finanzzeile {number}"],
                amounts={5: printed.get(number, 0), 6: printed.get(number, 0)},
                operator="=" if number in totals else None,
            )
            for number in range(1, last_row + 1)
        }

    return Reading(
        pages=20,
        tables=[
            Table(
                statement="result",
                year=plan_year,
                unit=root_unit,
                parents=[],
                columns=cols,
                # Other-year actual column (plan_year - 2) differs from units by +5,000 EUR
                # so published.haushalt_result_check stores non-empty whole_budget_diffs (L4).
                rows=_result_rows(100_000, 80_000, actual_income=105_000, actual_expenses=80_000),
                pages=[5],
            ),
            Table(
                statement="result",
                year=plan_year,
                unit=leaf_unit,
                parents=[],
                columns=cols,
                rows=_result_rows(100_000, 80_000, actual_income=100_000, actual_expenses=80_000),
                pages=[10],
            ),
            Table(
                statement="financial",
                year=plan_year,
                unit=root_unit,
                parents=[],
                columns=cols,
                # The loan stands in the overall financial plan only; no unit prints it.
                rows=_financial_rows(100_000, 80_000, 40_000, borrowing=20_000),
                pages=[6],
            ),
            Table(
                statement="financial",
                year=plan_year,
                unit=leaf_unit,
                parents=[],
                columns=cols,
                rows=_financial_rows(100_000, 80_000, 40_000),
                pages=[11],
            ),
        ],
    )


def _write_synthetic_instance(tmp_path: Path) -> tuple[Path, Path, str, int]:
    inst_dir = tmp_path / "instance"
    sources_dir = inst_dir / "sources"
    sources_dir.mkdir(parents=True)
    (inst_dir / "instance.toml").write_text(
        f"""
state = "SH"
root_levels = ["Gesamtbudget"]

[area]
ars = "{SYNTHETIC_ARS}"
name = "Musterdorf"
level = "municipality"

[datasets.haushalt]
title = "Haushalt Musterdorf"
description = "Synthetic test dataset"
licence = "CC-BY-4.0"
cadence = "yearly"
""",
        encoding="utf-8",
    )
    (sources_dir / "haushalt.toml").write_text(
        """
id = "haushalt"
title = "Haushalt"
publisher = "Gemeinde Musterdorf"
address = "https://example.invalid/haushalt"
""",
        encoding="utf-8",
    )
    pdf_path = tmp_path / "plan_2026.pdf"
    pdf_bytes = b"%PDF-1.4 synthetic series\n"
    pdf_path.write_bytes(pdf_bytes)
    sha = hashlib.sha256(pdf_bytes).hexdigest()
    (sources_dir / "haushalt.state.json").write_text(
        json.dumps(
            {
                "source": "haushalt",
                "documents": [
                    {
                        "url": f"https://example.invalid/{pdf_path.name}",
                        "title": "Haushaltsplan 2026",
                        "kind": "budget_plan",
                        "year": 2026,
                        "bytes": len(pdf_bytes),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return inst_dir, pdf_path, sha, len(pdf_bytes)


def test_series_release_stores_checks_and_missing_checks_abort_freeze(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Release stores flow & investment checks, freeze validates all 4 endpoints, and missing rows abort."""
    inst_dir, pdf_path, sha, file_bytes = _write_synthetic_instance(tmp_path)
    instance = load_instance(inst_dir)
    source = load_source(inst_dir, "haushalt")
    fetched = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)

    db.upgrade(database_url, "head")
    conninfo = db.psycopg_url(database_url)
    with psycopg.connect(conninfo) as conn:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO core.dataset (id, title, description, licence, cadence)
                VALUES ('haushalt', 'Haushalt', 'Synthetic', 'CC-BY-4.0', 'yearly')
                ON CONFLICT (id) DO NOTHING
                """
            )
        load_reading(
            conn,
            _synthetic_reading(2026),
            instance=instance,
            source=source,
            filename=pdf_path.name,
            sha256=sha,
            file_bytes=file_bytes,
            plan_year=2026,
            fetched_at=fetched,
        )

        out_dir = tmp_path / "releases"
        rel_res = release(
            conn,
            instance,
            out_dir=out_dir,
            released_by="system-test",
            released_at=fetched,
            topics=(),
        )
        assert rel_res.released, format_release_summary(rel_res)
        assert len(rel_res.flow_checks) == 2
        assert len(rel_res.investment_checks) == 2
        assert len(rel_res.result_checks) == 2
        assert len(rel_res.supplement_checks) == 1
        assert len(rel_res.caveat_checks) == 1

        summary = format_release_summary(rel_res)
        assert "whole-budget financial diffs: 2" in summary
        assert "borrowing" in summary
        assert "whole-budget result checks: 2 rows (2 diffs)" in summary
        assert "supplement checks: 1 plans" in summary

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT fiscal_year, view_basis, status, income_gap_eur, expenses_gap_eur
                FROM published.haushalt_flow_check
                WHERE ars = %s
                ORDER BY fiscal_year
                """,
                (SYNTHETIC_ARS,),
            )
            flow_rows = cur.fetchall()
            cur.execute(
                """
                SELECT fiscal_year, view_basis, status, units_sum_eur, root_total_eur,
                       whole_budget_diffs
                FROM published.haushalt_investment_check
                WHERE ars = %s
                ORDER BY fiscal_year
                """,
                (SYNTHETIC_ARS,),
            )
            inv_rows = cur.fetchall()
            cur.execute(
                """
                SELECT fiscal_year, view_basis, source_plan_year, column_role,
                       whole_budget_diffs
                FROM published.haushalt_result_check
                WHERE ars = %s
                ORDER BY fiscal_year
                """,
                (SYNTHETIC_ARS,),
            )
            res_rows = cur.fetchall()
            cur.execute(
                """
                SELECT plan_year, supplement_count, status, result_overall_status,
                       financial_overall_status, commitment_status,
                       changed_units_count, derived_units_count, changed_tables_count,
                       dropped_items_count, tax_overview_changed_count,
                       tax_overview_unchanged_count, tax_overview_verdicts
                FROM published.haushalt_supplement_check
                WHERE ars = %s
                """,
                (SYNTHETIC_ARS,),
            )
            supp_rows = cur.fetchall()
        conn.rollback()

        assert flow_rows == [
            (2024, "default", "ok", 0, 0),
            (2026, "default", "ok", 0, 0),
        ]
        loan_diff = {
            "field": "borrowing",
            "units_eur": None,
            "printed_eur": 20_000,
            "diff_eur": 20_000,
        }
        assert inv_rows == [
            (2024, "default", "exact", 40_000, 40_000, [loan_diff]),
            (2026, "default", "exact", 40_000, 40_000, [loan_diff]),
        ]
        res_diffs_2024 = [
            {
                "measure": "income",
                "units_eur": 100_000,
                "printed_eur": 105_000,
                "diff_eur": 5_000,
            },
            {
                "measure": "result",
                "units_eur": 20_000,
                "printed_eur": 25_000,
                "diff_eur": 5_000,
            },
        ]
        assert res_rows == [
            (2024, "default", 2026, "actual", res_diffs_2024),
            (2026, "default", 2026, "plan", []),
        ]
        assert supp_rows == [(2026, 0, "none", "none", "none", "none", 0, 0, 0, 0, 0, 0, [])]

        assert rel_res.out_dir is not None
        api_dir = rel_res.out_dir / "api"
        written = freeze_release(
            conn,
            api_dir,
            release=rel_res.label or "latest",
            spec_path=OPENAPI_SPEC,
            profile=SCHLESWIG_HOLSTEIN,
        )
        rel_paths = {p.relative_to(api_dir).as_posix() for p in written}
        assert f"v1/budget/{SYNTHETIC_ARS}/series.json" in rel_paths
        assert f"v1/budget/{SYNTHETIC_ARS}/supplements.json" in rel_paths
        assert f"v1/budget/{SYNTHETIC_ARS}/caveats.json" in rel_paths
        assert f"v1/budget/{SYNTHETIC_ARS}/comparisons/2026.json" in rel_paths
        assert f"v1/budget/{SYNTHETIC_ARS}/flow/2026.json" in rel_paths
        assert f"v1/budget/{SYNTHETIC_ARS}/investments/2026.json" in rel_paths

        validator = load_contract_validator(OPENAPI_SPEC)
        for op_id, path_rel in (
            ("getSeries", f"v1/budget/{SYNTHETIC_ARS}/series.json"),
            ("getSupplements", f"v1/budget/{SYNTHETIC_ARS}/supplements.json"),
            ("getCaveats", f"v1/budget/{SYNTHETIC_ARS}/caveats.json"),
            ("getComparisons", f"v1/budget/{SYNTHETIC_ARS}/comparisons/2026.json"),
            ("getFlow", f"v1/budget/{SYNTHETIC_ARS}/flow/2026.json"),
            ("getInvestments", f"v1/budget/{SYNTHETIC_ARS}/investments/2026.json"),
        ):
            payload = json.loads((api_dir / path_rel).read_text(encoding="utf-8"))
            validator.validate(op_id, "/" + path_rel.removesuffix(".json"), payload)
        investments = json.loads(
            (api_dir / f"v1/budget/{SYNTHETIC_ARS}/investments/2026.json").read_text("utf-8")
        )
        assert investments["default"]["whole_budget_financial_diffs"] == [loan_diff]
        comparisons_2024 = json.loads(
            (api_dir / f"v1/budget/{SYNTHETIC_ARS}/comparisons/2024.json").read_text("utf-8")
        )
        assert comparisons_2024["default"]["whole_budget_result_diffs"] == res_diffs_2024

        # Removing caveat checks simulates a pre-0025 release -> freeze must abort.
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "DELETE FROM published.haushalt_caveat_check WHERE ars = %s",
                (SYNTHETIC_ARS,),
            )
        with pytest.raises(Exception, match=r"budget-release.*budget-freeze|haushalt_caveat_check"):
            freeze_release(
                conn,
                tmp_path / "api_missing_caveats",
                release=rel_res.label or "latest",
                spec_path=OPENAPI_SPEC,
                profile=SCHLESWIG_HOLSTEIN,
            )

        # Removing supplement checks simulates a pre-0024 release -> freeze must abort.
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "DELETE FROM published.haushalt_supplement_check WHERE ars = %s",
                (SYNTHETIC_ARS,),
            )
        with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
            freeze_release(
                conn,
                tmp_path / "api_missing_supp",
                release=rel_res.label or "latest",
                spec_path=OPENAPI_SPEC,
                profile=SCHLESWIG_HOLSTEIN,
            )

        # Removing result checks simulates a pre-0022 release -> freeze must abort.
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "DELETE FROM published.haushalt_result_check WHERE ars = %s",
                (SYNTHETIC_ARS,),
            )
        with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
            freeze_release(
                conn,
                tmp_path / "api_missing_result",
                release=rel_res.label or "latest",
                spec_path=OPENAPI_SPEC,
                profile=SCHLESWIG_HOLSTEIN,
            )

        # Removing flow checks simulates a pre-0021 release -> freeze must abort.
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "DELETE FROM published.haushalt_flow_check WHERE ars = %s",
                (SYNTHETIC_ARS,),
            )
        with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
            freeze_release(
                conn,
                tmp_path / "api_missing_flow",
                release=rel_res.label or "latest",
                spec_path=OPENAPI_SPEC,
                profile=SCHLESWIG_HOLSTEIN,
            )
