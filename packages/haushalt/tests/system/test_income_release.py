"""End-to-end PostgreSQL system test for ``getIncome`` and ``published.haushalt_income_check``.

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

from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.instance import load_instance, load_source
from haushalt.load import load_reading
from haushalt.release import format_release_summary, release
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter import db
from malenter.reading import Column, Item, Reading, Row, Table, Unit

pytestmark = pytest.mark.system

SYNTHETIC_ARS = "999990000009"
REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "haushalt.openapi.yaml"


def _synthetic_income_reading(plan_year: int) -> Reading:
    cols = [Column(6, "plan", plan_year, 386.0)]
    root_unit = Unit(level="Gesamtbudget", key=None, code=None, name="Gesamt")
    tax_unit = Unit(
        level="Produktbudget",
        key="61100",
        code="6.1.1",
        name="Steuern und allgemeine Zuweisungen",
    )

    def _result_rows(income: int, transfer: int) -> dict[int, Row]:
        printed = {1: income, 10: income, 15: transfer, 18: transfer}
        printed |= dict.fromkeys((19, 23, 26), income - transfer)
        totals = {10, 18, 19, 22, 23, 26}
        return {
            number: Row(
                number,
                5,
                words=[f"Zeile {number}"],
                amounts={6: printed.get(number, 0)},
                operator="=" if number in totals else None,
            )
            for number in range(1, 27)
        }

    root_table = Table(
        statement="result",
        year=plan_year,
        unit=root_unit,
        parents=[],
        columns=cols,
        rows=_result_rows(100_000, 30_000),
        pages=[5],
    )
    tax_rows = _result_rows(100_000, 30_000)
    tax_rows[1].items = [
        Item(number="4012000", row=1, page=10, words=["Grundsteuer", "B"], amounts={6: 100_000}),
    ]
    tax_rows[15].items = [
        Item(
            number="5372000", row=15, page=10, words=["Allgemeine", "Umlage"], amounts={6: 30_000}
        ),
    ]
    tax_table = Table(
        statement="result",
        year=plan_year,
        unit=tax_unit,
        parents=[],
        columns=cols,
        rows=tax_rows,
        pages=[10],
    )
    return Reading(pages=20, tables=[root_table, tax_table])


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
    pdf_bytes = b"%PDF-1.4 synthetic income\n"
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


def test_income_release_stores_checks_and_freezes_valid_answer(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Release populates ``published.haushalt_income_check`` and freeze writes valid ``income/{year}.json``."""
    inst_dir, pdf_path, sha, file_bytes = _write_synthetic_instance(tmp_path)
    instance = load_instance(inst_dir)
    source = load_source(inst_dir, "haushalt")
    fetched = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)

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
            _synthetic_income_reading(2026),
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
        )
        assert rel_res.released, format_release_summary(rel_res)
        assert len(rel_res.income_checks) > 0

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT section, slug_en, status, gap_eur
                FROM published.haushalt_income_check
                WHERE ars = %s AND fiscal_year = 2026
                """,
                (SYNTHETIC_ARS,),
            )
            rows = cur.fetchall()
        assert ("income_kind", "taxes", "exact", 0) in rows
        assert ("transfers", "grants-and-levies", "exact", 0) in rows

        assert rel_res.out_dir is not None
        api_dir = rel_res.out_dir / "api"
        written = freeze_release(
            conn,
            api_dir,
            release=rel_res.label or "latest",
            spec_path=OPENAPI_SPEC,
            profile=SCHLESWIG_HOLSTEIN,
        )
        income_file = api_dir / f"v1/budget/{SYNTHETIC_ARS}/income/2026.json"
        assert income_file in written
        payload = json.loads(income_file.read_text(encoding="utf-8"))
        load_contract_validator(OPENAPI_SPEC).validate(
            "getIncome", f"/v1/budget/{SYNTHETIC_ARS}/income/2026", payload
        )
        assert payload["default"]["levies"]["district_levy"]["item"] == "5372000"
