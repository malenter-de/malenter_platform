"""End-to-end PostgreSQL system test for preliminary-report tax overviews.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset. Uses only
synthetic in-memory readings and a synthetic 12-digit ARS.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from budget_pdf.plans import Column, Reading, Row, Table, Unit
from budget_pdf.tax_overview import (
    TaxOverviewColumn as ParsedTaxOverviewColumn,
)
from budget_pdf.tax_overview import (
    TaxOverviewLine as ParsedTaxOverviewLine,
)
from budget_pdf.tax_overview import (
    TaxOverviewTable,
)
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.instance import load_instance, load_source
from haushalt.load import load_reading
from haushalt.release import format_release_summary, release
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter import db

pytestmark = pytest.mark.system

SYNTHETIC_ARS = "999990000002"
REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "haushalt.openapi.yaml"


def _synthetic_plan_reading(
    plan_year: int,
    *,
    gb_teur: int,
    ku_teur: int,
    cameral_year: int | None = None,
) -> Reading:
    unit = Unit(level="Gesamtbudget", key=None, code=None, name="Gesamt")
    cols = [Column(6, "plan", plan_year, 386.0)]
    # Every row of the result plan, so that its printed sums can be checked.
    income, expenses = gb_teur * 1000, ku_teur * 1000
    printed = {1: income, 10: income, 15: expenses, 18: expenses}
    printed |= dict.fromkeys((19, 23, 26), income - expenses)
    totals = {10, 18, 19, 22, 23, 26}
    rows = {
        number: Row(
            number,
            5,
            words=[f"Zeile {number}"],
            amounts={6: printed.get(number, 0)},
            operator="=" if number in totals else None,
        )
        for number in range(1, 27)
    }
    table = Table(
        statement="result",
        year=plan_year,
        unit=unit,
        parents=[],
        columns=cols,
        rows=rows,
        pages=[5],
    )
    to_cols = []
    gb_vals: dict[int, int] = {}
    ku_vals: dict[int, int] = {}
    col_pos = 1
    if cameral_year is not None:
        to_cols.append(
            ParsedTaxOverviewColumn(
                position=col_pos,
                fiscal_year=cameral_year,
                printed_kind=None,
                raw_kind=None,
                footnote_marks=("1)",),
                centre=300.0,
            )
        )
        gb_vals[col_pos] = gb_teur - 100
        ku_vals[col_pos] = ku_teur - 100
        col_pos += 1
    to_cols.append(
        ParsedTaxOverviewColumn(
            position=col_pos,
            fiscal_year=plan_year,
            printed_kind="plan",
            raw_kind="Plan",
            footnote_marks=(),
            centre=380.0,
        )
    )
    gb_vals[col_pos] = gb_teur
    ku_vals[col_pos] = ku_teur

    tax_table = TaxOverviewTable(
        page=12,
        unit_eur=1000,
        columns=list(to_cols),
        lines=[
            ParsedTaxOverviewLine("grundsteuer_b", "revenue", False, "Grundsteuer B", gb_vals),
            ParsedTaxOverviewLine(
                "summe_allgemeine_deckungsmittel",
                "revenue",
                True,
                "Summe der allgemeinen Deckungsmittel",
                gb_vals,
            ),
            ParsedTaxOverviewLine("kreisumlage", "levy", False, "Kreisumlage", ku_vals),
            ParsedTaxOverviewLine("summe_umlagen", "levy", True, "Summe der Umlagen", ku_vals),
            ParsedTaxOverviewLine(
                "differenz",
                "balance",
                True,
                "Differenz (Verbleib bei der Gemeinde)",
                {k: gb_vals[k] - ku_vals[k] for k in gb_vals},
            ),
        ],
        footnotes={"1)": "Zahlen gem. kameralistischem Haushalt"} if cameral_year else {},
    )
    return Reading(
        pages=20,
        tables=[table],
        tax_overviews=[tax_table],
    )


def _write_synthetic_instance(tmp_path: Path) -> tuple[Path, Path, str, int]:
    """Create a minimal synthetic instance, source config, state.json, and dummy PDF."""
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
    pdf_bytes = b"%PDF-1.4 synthetic\n"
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


def test_tax_overview_end_to_end_load_release_and_freeze(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Load, release (CSV + manifest), and freeze tax overview end-to-end against PostgreSQL."""
    inst_dir, pdf_path, sha, file_bytes = _write_synthetic_instance(tmp_path)

    instance = load_instance(inst_dir)
    source = load_source(inst_dir, "haushalt")
    fetched = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)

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
        load_res = load_reading(
            conn,
            _synthetic_plan_reading(2026, gb_teur=2400, ku_teur=4800, cameral_year=2018),
            instance=instance,
            source=source,
            filename=pdf_path.name,
            sha256=sha,
            file_bytes=file_bytes,
            plan_year=2026,
            fetched_at=fetched,
        )
        assert load_res.tax_overview_tables == 1

        out_dir = tmp_path / "releases"
        rel_res = release(
            conn,
            instance,
            out_dir=out_dir,
            released_by="system-test",
            released_at=fetched,
        )
        assert rel_res.released, format_release_summary(rel_res)
        assert rel_res.out_dir is not None
        assert (rel_res.out_dir / "tax_overview.csv").is_file()

        api_dir = rel_res.out_dir / "api"
        written = freeze_release(
            conn,
            api_dir,
            release=rel_res.label or "latest",
            spec_path=OPENAPI_SPEC,
            profile=SCHLESWIG_HOLSTEIN,
        )
        to_file = api_dir / f"v1/budget/{SYNTHETIC_ARS}/tax-overview.json"
        assert to_file in written
        payload = json.loads(to_file.read_text(encoding="utf-8"))
        load_contract_validator(OPENAPI_SPEC).validate(
            "getTaxOverview", f"/v1/budget/{SYNTHETIC_ARS}/tax-overview", payload
        )
        assert payload["years"] == [2018, 2026]
        assert payload["breaks"][0]["fiscal_year"] == 2019
