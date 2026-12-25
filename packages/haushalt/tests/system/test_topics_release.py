"""End-to-end PostgreSQL system test for ``getTopics`` and ``published.haushalt_topic*``.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset. Verifies:
1. ``release()`` reads ``topics.toml``, validates selectors, populates
   ``published.haushalt_topic_release`` and ``published.haushalt_topic``, and
   ``freeze_release()`` writes OpenAPI-valid ``v1/budget/{ars}/topics.json``.
2. A dead selector in ``topics.toml`` aborts ``release()`` before commit,
   leaving no partial release behind.
3. Removing the ``published.haushalt_topic_release`` marker (simulating an old
   release before migration 0020) makes ``freeze_release()`` abort with the
   re-release / re-freeze sentence.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from budget_pdf.plans import Column, Item, Reading, Row, Table, Unit
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.instance import load_instance, load_source
from haushalt.load import load_reading
from haushalt.release import format_release_summary, release
from haushalt.topics import TopicsValidationError
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter import db

pytestmark = pytest.mark.system

SYNTHETIC_ARS = "999990000010"
REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "haushalt.openapi.yaml"


def _synthetic_reading(plan_year: int) -> Reading:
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


def _write_synthetic_instance(tmp_path: Path, topics_toml: str) -> tuple[Path, Path, str, int]:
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

[questions]
council = {{ codes = ["6.1.1"] }}
""",
        encoding="utf-8",
    )
    (inst_dir / "topics.toml").write_text(topics_toml, encoding="utf-8")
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
    pdf_bytes = b"%PDF-1.4 synthetic topics\n"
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


_VALID_TOPICS_TOML = """
[[topics]]
id = "steuern"
name_de = "Steuern"
name_en = "Taxes"
description_de = "Steuereinnahmen"
description_en = "Tax revenues"
measure = "income"
codes = ["6.1.1"]
items = ["4012000"]
"""

_DEAD_TOPICS_TOML = """
[[topics]]
id = "dead"
name_de = "Tot"
name_en = "Dead"
description_de = "Tot"
description_en = "Dead"
measure = "expenses"
codes = ["9.9.9"]
"""


def test_topics_release_freeze_dead_abort_and_old_release_refreeze(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Release stores topics, dead entries abort release, and missing topic_release fails freeze."""
    inst_dir, pdf_path, sha, file_bytes = _write_synthetic_instance(tmp_path, _VALID_TOPICS_TOML)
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

        # 1) Dead selector aborts release cleanly without committing a release
        (inst_dir / "topics.toml").write_text(_DEAD_TOPICS_TOML, encoding="utf-8")
        with pytest.raises(TopicsValidationError, match=r"9\.9\.9"):
            release(
                conn,
                instance,
                out_dir=tmp_path / "releases_dead",
                released_by="system-test",
                released_at=fetched,
            )
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM published.haushalt_topic WHERE ars = %s",
                (SYNTHETIC_ARS,),
            )
            row = cur.fetchone()
            assert row is not None and row[0] == 0

        # 2) Valid topics.toml releases and freezes valid topics.json under malenter_api
        (inst_dir / "topics.toml").write_text(_VALID_TOPICS_TOML, encoding="utf-8")
        rel_res = release(
            conn,
            instance,
            out_dir=tmp_path / "releases",
            released_by="system-test",
            released_at=fetched,
        )
        assert rel_res.released, format_release_summary(rel_res)
        assert rel_res.topics_count == 1
        assert rel_res.out_dir is not None

        api_dir = rel_res.out_dir / "api"
        with psycopg.connect(conninfo) as api_conn:
            api_conn.execute("SET ROLE malenter_api")
            api_conn.commit()
            written = freeze_release(
                api_conn,
                api_dir,
                release=rel_res.label or "latest",
                spec_path=OPENAPI_SPEC,
                profile=SCHLESWIG_HOLSTEIN,
            )
        topics_file = api_dir / f"v1/budget/{SYNTHETIC_ARS}/topics.json"
        assert topics_file in written
        payload = json.loads(topics_file.read_text(encoding="utf-8"))
        load_contract_validator(OPENAPI_SPEC).validate(
            "getTopics", f"/v1/budget/{SYNTHETIC_ARS}/topics", payload
        )
        assert payload["topics"][0]["id"] == "steuern"
        assert payload["topics"][0]["years"][0]["amount_eur"] == 100_000
        assert [qt["slot"] for qt in payload["question_targets"]] == ["council"]

        # 3) Removing published.haushalt_topic_release simulates an older release -> freeze must fail
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "DELETE FROM published.haushalt_topic_release WHERE ars = %s", (SYNTHETIC_ARS,)
            )
        with psycopg.connect(conninfo) as api_conn:
            api_conn.execute("SET ROLE malenter_api")
            api_conn.commit()
            with pytest.raises(ValueError, match=r"release.*freeze`? again"):
                freeze_release(
                    api_conn,
                    tmp_path / "releases_old_api",
                    release=rel_res.label or "latest",
                    spec_path=OPENAPI_SPEC,
                    profile=SCHLESWIG_HOLSTEIN,
                )
