"""System tests for ``haushalt.release`` against PostgreSQL under ``malenter_release``.

Database tests use the shared ``database_url`` fixture from
``packages/malenter/tests/conftest.py`` (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset) against a fresh PostGIS database filled
through :func:`haushalt.load.load_reading`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from dataclasses import replace as dc_replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
import psycopg
import pytest

from haushalt import release as release_mod
from haushalt.instance import load_instance, load_source
from haushalt.load import load_reading
from haushalt.release import (
    AMOUNTS_COLUMNS,
    DOCUMENTS_COLUMNS,
    UNITS_COLUMNS,
    release,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.forms import RULES
from malenter import db
from malenter.reading import Column, Reading, Row, Table, Unit


def _columns(statement: str, year: int) -> list[Column]:
    if statement == "result":
        return [
            Column(4, "result", year - 2, 274.0),
            Column(5, "plan", year - 1, 327.0),
            Column(6, "plan", year, 380.0),
        ]
    return [
        Column(4, "result", year - 2, 222.0),
        Column(5, "plan", year, 275.0),
        Column(6, "commitment", None, 328.0),
    ]


def _rows_from_base(
    statement: str,
    columns: list[Column],
    base_values: dict[int, dict[int, int]],
    *,
    page: int = 1,
) -> dict[int, Row]:
    """Build exact model-form rows from non-total base row amounts."""
    rules = [rule for rule in RULES[statement] if not rule.optional]
    last = max(rule.total for rule in rules)
    total_nos = {rule.total for rule in rules}
    rows: dict[int, Row] = {}
    for num in range(1, last + 1):
        if num not in total_nos:
            amounts = {col.number: base_values.get(num, {}).get(col.number, 0) for col in columns}
            rows[num] = Row(
                number=num,
                page=page,
                groups=["40"] if num == 1 else [],
                words=[f"Zeile {num}"],
                amounts=amounts,
            )
    for rule in rules:
        rows[rule.total] = Row(
            number=rule.total,
            page=page,
            groups=[],
            words=[f"Summe {rule.total}"],
            amounts={
                col.number: sum(rows[n].amounts[col.number] for n in rule.plus)
                - sum(rows[n].amounts[col.number] for n in rule.minus)
                for col in columns
            },
        )
    return dict(sorted(rows.items()))


def _scaled_base(statement: str, columns: list[Column], factor: int) -> dict[int, dict[int, int]]:
    rules = [rule for rule in RULES[statement] if not rule.optional]
    last = max(rule.total for rule in rules)
    total_nos = {rule.total for rule in rules}
    return {
        num: {col.number: factor * (num + col.number) for col in columns}
        for num in range(1, last + 1)
        if num not in total_nos
    }


def _sum_bases(
    first: dict[int, dict[int, int]],
    second: dict[int, dict[int, int]],
) -> dict[int, dict[int, int]]:
    return {
        row_no: {col_no: first[row_no][col_no] + second[row_no][col_no] for col_no in first[row_no]}
        for row_no in first
    }


def _create_test_instance(root: Path, *, corrections_toml: str | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "instance.toml").write_text(
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n\n'
            "[area]\n"
            'ars = "999990000000"\n'
            'name = "Musterstadt"\n'
            'level = "municipality"\n\n'
            "[framework]\n"
            'key_levels = ["Produktgruppe", "Produkt"]\n\n'
            "[project]\n"
            'name = "Musterstadt Open Budget"\n'
        ),
        encoding="utf-8",
    )
    if corrections_toml is not None:
        (root / "corrections.toml").write_text(corrections_toml, encoding="utf-8")

    sources = root / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    (sources / "budget_documents.toml").write_text(
        (
            'id = "musterstadt_budget_documents"\n'
            'title = "Budget documents of Musterstadt"\n'
            'publisher = "Stadt Musterstadt"\n'
            'base = "https://example.invalid"\n'
            'address = "https://example.invalid/finanzen"\n'
            'licence = "CC-BY-4.0"\n'
            'terms = "Synthetic test fixture"\n'
        ),
        encoding="utf-8",
    )
    state = {
        "source": "musterstadt_budget_documents",
        "checked": "2026-12-16T12:00:00+00:00",
        "documents": [
            {
                "url": "https://example.invalid/finanzen/Haushaltsplan_2025.pdf",
                "title": "Haushaltsplan 2025 der Stadt Musterstadt",
                "kind": "budget_plan",
                "year": 2025,
                "bytes": 1000,
            },
            {
                "url": "https://example.invalid/finanzen/Haushaltsplan_2026.pdf",
                "title": "Haushaltsplan 2026 der Stadt Musterstadt",
                "kind": "budget_plan",
                "year": 2026,
                "bytes": 2000,
            },
        ],
    }
    (sources / "budget_documents.state.json").write_text(
        json.dumps(state),
        encoding="utf-8",
    )
    return root


def _seed_dataset(conn: psycopg.Connection[object]) -> None:
    conn.execute(
        """
        INSERT INTO core.dataset (id, title, description, licence, cadence)
        VALUES ('haushalt', 'Budget', 'Municipal budget plans', 'CC-BY-4.0', 'yearly')
        ON CONFLICT (id) DO NOTHING
        """
    )


def _build_valid_plan_reading(year: int, *, multiplier: int = 1) -> Reading:
    """Build a synthetic reading exercising all parent rules, statuses, hold-backs and financial-only units."""
    res_cols = _columns("result", year)
    fin_cols = _columns("financial", year)

    base_a = _scaled_base("result", res_cols, factor=10 * multiplier)
    base_b = _scaled_base("result", res_cols, factor=20 * multiplier)
    base_c = _scaled_base("result", res_cols, factor=5 * multiplier)
    base_total = _sum_bases(_sum_bases(base_a, base_b), base_c)

    unit_root = Unit("Gesamtbudget", None, None, "Gesamthaushalt")
    unit_prefix_parent = Unit("Budgetgruppe", "11", None, "Steuerung gesamt")
    unit_a = Unit("Produktgruppe", "111", None, "Steuerung")
    unit_printed_parent = Unit("Budgetgruppe", "21", None, "Bildung")
    unit_printed = Unit("Produkt", "21100", "2.1.1.99", "Schulen")
    unit_b = Unit("Produkt", "61100", None, "Steuern und Zuweisungen")
    unit_fin_only = Unit("Produkt", "51100", None, "Nur Finanzplan")
    unit_incomplete = Unit("Produktbudget", "880101", None, "Unvollstaendiges Produkt")
    unit_failed = Unit("Produktbudget", "990101", None, "Fehlerhaftes Produkt")

    # Root result table (exact, sum of leaves unit_a + unit_b + unit_printed).
    t_root = Table(
        statement="result",
        year=year,
        unit=unit_root,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, base_total, page=1),
        pages=[1],
    )
    # Key-prefix parent ("11" is a proper prefix of unit_a's key "111"): exact, equals unit_a.
    t_prefix_parent = Table(
        statement="result",
        year=year,
        unit=unit_prefix_parent,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, base_a, page=2),
        pages=[2],
    )
    # Child A result table (exact; no printed code -> derived "1.1.1"; parent via key prefix -> budgetgruppe-11).
    t_a_res = Table(
        statement="result",
        year=year,
        unit=unit_a,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, base_a, page=3),
        pages=[3],
    )
    # Child B result table (rounding in past-year col 4 by +1 EUR, exact in plan year col 6;
    # no printed code -> derived "6.1.1.00"; parent via root fallback -> gesamtbudget).
    rows_b = _rows_from_base("result", res_cols, base_b, page=4)
    rows_b[10].amounts[4] += 1
    t_b_res = Table(
        statement="result",
        year=year,
        unit=unit_b,
        parents=[],
        columns=res_cols,
        rows=rows_b,
        pages=[4],
    )
    # Child C result table (exact; printed parent -> budgetgruppe-21; printed code "2.1.1.99" preserved).
    t_c_res = Table(
        statement="result",
        year=year,
        unit=unit_printed,
        parents=[unit_printed_parent],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, base_c, page=5),
        pages=[5],
    )
    # Child B financial table (exact, allowed and released).
    t_b_fin = Table(
        statement="financial",
        year=year,
        unit=unit_b,
        parents=[],
        columns=fin_cols,
        rows=_rows_from_base(
            "financial", fin_cols, _scaled_base("financial", fin_cols, 5 * multiplier), page=6
        ),
        pages=[6],
    )
    # Financial table for unit_a (exact, held back via corrections.toml!).
    t_a_fin = Table(
        statement="financial",
        year=year,
        unit=unit_a,
        parents=[],
        columns=fin_cols,
        rows=_rows_from_base(
            "financial", fin_cols, _scaled_base("financial", fin_cols, 3 * multiplier), page=7
        ),
        pages=[7],
    )
    # Unit whose result table failed but financial table is exact: financial amounts are released,
    # so unit_fin_only must also be published in published.haushalt_unit (no dangling unit_slug).
    fin_only_failed_res = _rows_from_base(
        "result", res_cols, _scaled_base("result", res_cols, 2 * multiplier), page=8
    )
    fin_only_failed_res[10].amounts[6] += 777
    t_fin_only_res = Table(
        statement="result",
        year=year,
        unit=unit_fin_only,
        parents=[],
        columns=res_cols,
        rows=fin_only_failed_res,
        pages=[8],
    )
    t_fin_only_fin = Table(
        statement="financial",
        year=year,
        unit=unit_fin_only,
        parents=[],
        columns=fin_cols,
        rows=_rows_from_base(
            "financial", fin_cols, _scaled_base("financial", fin_cols, 4 * multiplier), page=9
        ),
        pages=[9],
    )
    # Incomplete financial table (missing total row 36 -> held back by check; unit excluded).
    incomplete_fin = _rows_from_base(
        "financial", fin_cols, _scaled_base("financial", fin_cols, 2 * multiplier), page=10
    )
    del incomplete_fin[36]
    t_incomplete = Table(
        statement="financial",
        year=year,
        unit=unit_incomplete,
        parents=[unit_a],
        columns=fin_cols,
        rows=incomplete_fin,
        pages=[10],
    )
    # Failed result table only (row 10 off by +999 -> held back by check; unit excluded).
    failed_res = _rows_from_base(
        "result", res_cols, _scaled_base("result", res_cols, 1 * multiplier), page=11
    )
    failed_res[10].amounts[6] += 999
    t_failed = Table(
        statement="result",
        year=year,
        unit=unit_failed,
        parents=[],
        columns=res_cols,
        rows=failed_res,
        pages=[11],
    )

    return Reading(
        tables=[
            t_root,
            t_prefix_parent,
            t_a_res,
            t_b_res,
            t_c_res,
            t_b_fin,
            t_a_fin,
            t_fin_only_res,
            t_fin_only_fin,
            t_incomplete,
            t_failed,
        ],
        pages=11,
    )


def _build_broken_structure_reading(year: int) -> Reading:
    """Build a reading whose individual tables are exact, but parent != sum of leaves."""
    res_cols = _columns("result", year)
    unit_root = Unit("Gesamtbudget", None, None, "Gesamthaushalt")
    unit_a = Unit("Produktgruppe", "111", None, "Steuerung")
    unit_b = Unit("Produktgruppe", "222", None, "Sicherheit")

    # Root claims factor 50 while children sum to factor 10 + 20 = 30.
    t_root = Table(
        statement="result",
        year=year,
        unit=unit_root,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, _scaled_base("result", res_cols, 50), page=1),
        pages=[1],
    )
    t_a = Table(
        statement="result",
        year=year,
        unit=unit_a,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, _scaled_base("result", res_cols, 10), page=2),
        pages=[2],
    )
    t_b = Table(
        statement="result",
        year=year,
        unit=unit_b,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, _scaled_base("result", res_cols, 20), page=3),
        pages=[3],
    )
    return Reading(tables=[t_root, t_a, t_b], pages=3)


@pytest.mark.system
# Two fresh interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_release_cli_reports_missing_database_url_in_fresh_interpreter(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """Even without a database server, ``python -m haushalt.release`` starts and reports missing config."""
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt.release",
            "--instance",
            str(musterstadt_dir),
            "--out",
            str(tmp_path / "out"),
            "--released-by",
            "tester",
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert run.stdout == ""
    assert "MALENTER_DATABASE_URL" in run.stderr

    missing_actor = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt.release",
            "--instance",
            str(musterstadt_dir),
            "--out",
            str(tmp_path / "out"),
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_actor.returncode == 2
    assert "--released-by" in missing_actor.stderr


@pytest.mark.system
@pytest.mark.timeout(30)
def test_release_end_to_end_under_release_role_with_files_and_hold_backs(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Release under ``SET ROLE malenter_release`` copies allowed tables, writes files and blocks haushalt writes."""
    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(
        tmp_path / "instance",
        corrections_toml=(
            "[[hold_back]]\n"
            "plan_year = 2026\n"
            'level = "Produktgruppe"\n'
            'key = "111"\n'
            'statement = "financial"\n'
            'reason = "Reviewed: source page has misprinted heading"\n'
        ),
    )
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")
    reading_2026 = _build_valid_plan_reading(2026)

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_res = load_reading(
            conn,
            reading_2026,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="1" * 64,
            file_bytes=2000,
            fetched_at="2026-12-16T12:00:00Z",
        )

    out_dir = tmp_path / "out"
    ts = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()

        # Verify malenter_release cannot write to haushalt.*.
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """
                INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
                VALUES (%s, %s, 2026, 'budget_pdf', '0.1.0')
                """,
                (load_res.document_id, load_res.area_id),
            )

        res = release(
            conn,
            instance,
            out_dir=out_dir,
            note="First budget release",
            released_by="releaser",
            released_at=ts,
        )

    assert res.released is True
    assert res.release_id == 1
    assert res.label == "2026-12-17.1"
    assert res.out_dir == out_dir / "haushalt" / "2026-12-17.1"
    assert len(res.plans) == 1
    plan = res.plans[0]
    assert plan.released is True
    assert plan.units == 7
    assert plan.tables_released == 7
    assert len(plan.held_back_tables) == 4
    reasons = {(h.unit_slug, h.statement): h.reason for h in plan.held_back_tables}
    assert reasons[("produktgruppe-111", "financial")] == (
        "Reviewed: source page has misprinted heading"
    )
    assert "failed" in reasons[("produkt-51100", "result")]
    assert "incomplete" in reasons[("produktbudget-880101", "financial")]
    assert "failed" in reasons[("produktbudget-990101", "result")]

    with psycopg.connect(database_url) as conn:
        core_rel = conn.execute(
            "SELECT dataset_id, label, released_by, note FROM core.release WHERE id = %s",
            (res.release_id,),
        ).fetchone()
        assert core_rel == ("haushalt", "2026-12-17.1", "releaser", "First budget release")

        pub_rel = conn.execute(
            "SELECT dataset_id, label, licence, ars, area_name, note "
            "FROM published.release WHERE release_id = %s",
            (res.release_id,),
        ).fetchone()
        assert pub_rel == (
            "haushalt",
            "2026-12-17.1",
            "CC-BY-4.0",
            "999990000000",
            "Musterstadt",
            "First budget release",
        )

        pub_docs = conn.execute(
            "SELECT plan_year, sha256, tables, held_back "
            "FROM published.haushalt_document WHERE release_id = %s",
            (res.release_id,),
        ).fetchall()
        assert pub_docs == [(2026, "1" * 64, 7, 4)]

        pub_held = conn.execute(
            "SELECT sha256, unit_slug, statement, part, reason "
            "FROM published.haushalt_held_back WHERE release_id = %s "
            "ORDER BY unit_slug, statement, part",
            (res.release_id,),
        ).fetchall()
        assert [(row[0], row[1], row[2], row[3]) for row in pub_held] == [
            ("1" * 64, "produkt-51100", "result", 1),
            ("1" * 64, "produktbudget-880101", "financial", 1),
            ("1" * 64, "produktbudget-990101", "result", 1),
            ("1" * 64, "produktgruppe-111", "financial", 1),
        ]
        assert {(row[1], row[2]): row[4] for row in pub_held} == reasons

        # Exercises root fallback (gesamtbudget), key-prefix parent (budgetgruppe-11),
        # printed parent (budgetgruppe-21), derived codes, preserved printed code and
        # financial-only unit (produkt-51100).
        pub_units = conn.execute(
            "SELECT slug, code, parent_slug FROM published.haushalt_unit "
            "WHERE release_id = %s ORDER BY slug",
            (res.release_id,),
        ).fetchall()
        assert pub_units == [
            ("budgetgruppe-11", None, "gesamtbudget"),
            ("budgetgruppe-21", None, "gesamtbudget"),
            ("gesamtbudget", None, None),
            ("produkt-21100", "2.1.1.99", "budgetgruppe-21"),
            ("produkt-51100", "5.1.1.00", "gesamtbudget"),
            ("produkt-61100", "6.1.1.00", "gesamtbudget"),
            ("produktgruppe-111", "1.1.1", "budgetgruppe-11"),
        ]

        # Every unit_slug in published.haushalt_amount must exist in published.haushalt_unit.
        dangling_slugs = conn.execute(
            """
            SELECT DISTINCT unit_slug
            FROM published.haushalt_amount
            WHERE release_id = %s
            EXCEPT
            SELECT slug
            FROM published.haushalt_unit
            WHERE release_id = %s
            """,
            (res.release_id, res.release_id),
        ).fetchall()
        assert dangling_slugs == []

        # Only the 7 allowed tables appear in published.haushalt_amount, and every amount row matches haushalt.*.
        published_tables = conn.execute(
            "SELECT DISTINCT unit_slug, statement, check_status "
            "FROM published.haushalt_amount WHERE release_id = %s "
            "ORDER BY unit_slug, statement",
            (res.release_id,),
        ).fetchall()
        assert published_tables == [
            ("budgetgruppe-11", "result", "exact"),
            ("gesamtbudget", "result", "exact"),
            ("produkt-21100", "result", "exact"),
            ("produkt-51100", "financial", "exact"),
            ("produkt-61100", "financial", "exact"),
            ("produkt-61100", "result", "rounding"),
            ("produktgruppe-111", "result", "exact"),
        ]

        published_amounts = conn.execute(
            """
            SELECT
                ars, plan_year, statement, unit_slug, part, position, row_no,
                item_no, breakdown, is_total, account_groups, label, column_no,
                kind, fiscal_year, amount_eur, check_status, document_sha256, page
            FROM published.haushalt_amount
            WHERE release_id = %s
            ORDER BY plan_year, statement, unit_slug, part, position, column_no
            """,
            (res.release_id,),
        ).fetchall()
        expected_amounts = conn.execute(
            """
            SELECT
                ar.ars, ld.plan_year, pt.statement, u.slug, pt.part, l.position, l.row_no,
                l.item_no, l.breakdown, l.is_total, l.account_groups, l.label, a.column_no,
                a.kind, a.fiscal_year, a.amount_eur, pt.check_status, d.sha256, l.page
            FROM haushalt.plan_table pt
            JOIN haushalt.load ld ON ld.id = pt.load_id
            JOIN core.area ar ON ar.id = ld.area_id
            JOIN core.document d ON d.id = ld.document_id
            JOIN haushalt.unit u ON u.id = pt.unit_id
            JOIN haushalt.line l ON l.table_id = pt.id
            JOIN haushalt.amount a ON a.line_id = l.id
            WHERE pt.load_id = %s
              AND pt.check_status IN ('exact', 'rounding')
              AND NOT (u.level = 'Produktgruppe' AND u.key = '111' AND pt.statement = 'financial')
            ORDER BY ld.plan_year, pt.statement, u.slug, pt.part, l.position, a.column_no
            """,
            (load_res.load_id,),
        ).fetchall()
        assert published_amounts
        assert published_amounts == expected_amounts

    # Verify files and manifest hashes on disk.
    release_dir = out_dir / "haushalt" / "2026-12-17.1"
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["release"] == "2026-12-17.1"
    assert manifest["licence"] == "CC-BY-4.0"
    assert len(manifest["held_back"]) == 4
    manifest_held_by_key = {
        (entry["plan_year"], entry["unit"]["slug"], entry["statement"], entry["part"]): entry
        for entry in manifest["held_back"]
    }
    assert manifest_held_by_key[(2026, "produktgruppe-111", "financial", 1)] == {
        "plan_year": 2026,
        "unit": {
            "slug": "produktgruppe-111",
            "level": "Produktgruppe",
            "key": "111",
            "name": "Steuerung",
        },
        "statement": "financial",
        "part": 1,
        "reason": "Reviewed: source page has misprinted heading",
    }
    assert "failed" in manifest_held_by_key[(2026, "produkt-51100", "result", 1)]["reason"]
    assert (
        "incomplete"
        in manifest_held_by_key[(2026, "produktbudget-880101", "financial", 1)]["reason"]
    )
    assert "failed" in manifest_held_by_key[(2026, "produktbudget-990101", "result", 1)]["reason"]
    manifest_files = {entry["path"]: entry for entry in manifest["files"]}
    assert [entry["path"] for entry in manifest["files"]] == [
        "LICENSE.txt",
        "amounts.csv",
        "amounts.parquet",
        "datapackage.json",
        "documents.csv",
        "units.csv",
    ]
    for filename, entry in manifest_files.items():
        raw = (release_dir / filename).read_bytes()
        assert entry["bytes"] == len(raw)
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()

    with (release_dir / "units.csv").open("r", encoding="utf-8", newline="") as fh:
        unit_csv_rows = list(csv.reader(fh))
    assert tuple(unit_csv_rows[0]) == UNITS_COLUMNS
    assert len(unit_csv_rows) == 8  # header + 7 units

    with (release_dir / "documents.csv").open("r", encoding="utf-8", newline="") as fh:
        doc_csv_rows = list(csv.reader(fh))
    assert tuple(doc_csv_rows[0]) == DOCUMENTS_COLUMNS
    assert len(doc_csv_rows) == 2  # header + 1 document

    with (release_dir / "amounts.csv").open("r", encoding="utf-8", newline="") as fh:
        amount_csv_rows = list(csv.reader(fh))
    assert tuple(amount_csv_rows[0]) == AMOUNTS_COLUMNS
    assert len(amount_csv_rows) == 1 + len(published_amounts)

    # Verify amounts.parquet matches amounts.csv cell by cell with declared types and zstd compression.
    parquet_bytes = (release_dir / "amounts.parquet").read_bytes()
    assert parquet_bytes[:4] == b"PAR1"
    assert parquet_bytes[-4:] == b"PAR1"
    assert b"\x28\xb5\x2f\xfd" in parquet_bytes
    amounts_df = pl.read_parquet(release_dir / "amounts.parquet")
    assert tuple(amounts_df.columns) == AMOUNTS_COLUMNS
    assert amounts_df.height == len(published_amounts)
    assert amounts_df.schema["plan_year"] == pl.Int32
    assert amounts_df.schema["page"] == pl.Int32
    assert amounts_df.schema["amount_eur"] == pl.Int64
    assert amounts_df.schema["ars"] == pl.String
    assert amounts_df.schema["account_groups"] == pl.List(pl.String)
    for pq_row, csv_row in zip(amounts_df.iter_rows(), amount_csv_rows[1:], strict=True):
        formatted = [
            ""
            if val is None
            else (" ".join(val) if isinstance(val, list) else ("true" if val else "false"))
            if isinstance(val, (list, bool))
            else str(val)
            for val in pq_row
        ]
        assert formatted == csv_row

    # Verify datapackage.json describes all three CSV files with exact hashes and header fields in order.
    datapackage = json.loads((release_dir / "datapackage.json").read_text(encoding="utf-8"))
    assert datapackage["profile"] == "tabular-data-package"
    assert datapackage["name"] == "haushalt"
    assert datapackage["version"] == "2026-12-17.1"
    assert datapackage["created"] == ts.isoformat()
    assert datapackage["licenses"][0]["name"] == "CC-BY-4.0"
    headers_by_path = {
        "amounts.csv": amount_csv_rows[0],
        "units.csv": unit_csv_rows[0],
        "documents.csv": doc_csv_rows[0],
    }
    assert [res["path"] for res in datapackage["resources"]] == [
        "amounts.csv",
        "units.csv",
        "documents.csv",
    ]
    for res_entry in datapackage["resources"]:
        csv_raw = (release_dir / res_entry["path"]).read_bytes()
        assert res_entry["mediatype"] == "text/csv"
        assert res_entry["encoding"] == "utf-8"
        assert res_entry["bytes"] == len(csv_raw)
        assert res_entry["hash"] == f"sha256:{hashlib.sha256(csv_raw).hexdigest()}"
        assert [f["name"] for f in res_entry["schema"]["fields"]] == headers_by_path[
            res_entry["path"]
        ]


@pytest.mark.system
@pytest.mark.timeout(30)
def test_plan_that_does_not_add_up_stays_out_and_two_releases_coexist(
    database_url: str,
    tmp_path: Path,
) -> None:
    """A plan failing the structure check stays out; two releases coexist without touching the first."""
    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(tmp_path / "instance")
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    # Load a broken 2025 plan first -> releasing it alone writes nothing.
    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            _build_broken_structure_reading(2025),
            instance=instance,
            source=source,
            plan_year=2025,
            filename="Haushaltsplan_2025.pdf",
            sha256="2" * 64,
            file_bytes=1000,
            fetched_at="2026-12-16",
        )

    out_dir = tmp_path / "out"
    ts1 = datetime(2026, 12, 17, 11, 0, 0, tzinfo=UTC)
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        rejected_only = release(
            conn, instance, out_dir=out_dir, released_by="releaser", released_at=ts1
        )

    assert rejected_only.released is False
    assert rejected_only.release_id is None
    assert len(rejected_only.plans) == 1
    assert rejected_only.plans[0].plan_year == 2025
    assert rejected_only.plans[0].released is False
    assert len(rejected_only.plans[0].structure_mismatches) == 1
    assert rejected_only.plans[0].structure_mismatches[0].unit.slug == "gesamtbudget"
    assert not (out_dir / "haushalt").exists()

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM core.release").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM published.release").fetchone() == (0,)

    # Now load a valid 2026 plan alongside the broken 2025 plan -> only 2026 is released.
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            _build_valid_plan_reading(2026),
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="3" * 64,
            file_bytes=2000,
            fetched_at="2026-12-16",
        )

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        first = release(
            conn, instance, out_dir=out_dir, note="First", released_by="releaser", released_at=ts1
        )

    assert first.released is True
    assert first.label == "2026-12-17.1"
    assert [p.plan_year for p in first.plans if p.released] == [2026]
    assert [p.plan_year for p in first.plans if not p.released] == [2025]

    first_manifest_bytes = (out_dir / "haushalt" / "2026-12-17.1" / "manifest.json").read_bytes()

    with psycopg.connect(database_url) as conn:
        first_docs_before = conn.execute(
            """
            SELECT plan_year, kind, title, official_url, sha256, pages, fetched_at, tables, held_back
            FROM published.haushalt_document
            WHERE release_id = %s
            ORDER BY plan_year, sha256
            """,
            (first.release_id,),
        ).fetchall()
        first_units_before = conn.execute(
            """
            SELECT plan_year, slug, level, key, code, name, parent_slug
            FROM published.haushalt_unit
            WHERE release_id = %s
            ORDER BY plan_year, slug
            """,
            (first.release_id,),
        ).fetchall()
        first_amounts_before = conn.execute(
            """
            SELECT
                ars, plan_year, statement, unit_slug, part, position, row_no,
                item_no, breakdown, is_total, account_groups, label, column_no,
                kind, fiscal_year, amount_eur, check_status, document_sha256, page
            FROM published.haushalt_amount
            WHERE release_id = %s
            ORDER BY plan_year, statement, unit_slug, part, position, column_no
            """,
            (first.release_id,),
        ).fetchall()
    assert first_amounts_before

    # Second release on the same day gets label 2026-12-17.2 and leaves 2026-12-17.1 untouched.
    ts2 = datetime(2026, 12, 17, 15, 0, 0, tzinfo=UTC)
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        second = release(
            conn, instance, out_dir=out_dir, note="Second", released_by="releaser", released_at=ts2
        )

    assert second.released is True
    assert second.label == "2026-12-17.2"
    assert second.release_id != first.release_id

    with psycopg.connect(database_url) as conn:
        labels = conn.execute(
            "SELECT label, note FROM published.release ORDER BY release_id"
        ).fetchall()
        assert labels == [("2026-12-17.1", "First"), ("2026-12-17.2", "Second")]

        # Neither release includes the broken 2025 plan.
        doc_years = conn.execute(
            "SELECT release_id, plan_year FROM published.haushalt_document ORDER BY release_id"
        ).fetchall()
        assert doc_years == [(first.release_id, 2026), (second.release_id, 2026)]

        # Earlier release's rows remain byte/value identical alongside the new release's rows.
        first_docs_after = conn.execute(
            """
            SELECT plan_year, kind, title, official_url, sha256, pages, fetched_at, tables, held_back
            FROM published.haushalt_document
            WHERE release_id = %s
            ORDER BY plan_year, sha256
            """,
            (first.release_id,),
        ).fetchall()
        first_units_after = conn.execute(
            """
            SELECT plan_year, slug, level, key, code, name, parent_slug
            FROM published.haushalt_unit
            WHERE release_id = %s
            ORDER BY plan_year, slug
            """,
            (first.release_id,),
        ).fetchall()
        first_amounts_after = conn.execute(
            """
            SELECT
                ars, plan_year, statement, unit_slug, part, position, row_no,
                item_no, breakdown, is_total, account_groups, label, column_no,
                kind, fiscal_year, amount_eur, check_status, document_sha256, page
            FROM published.haushalt_amount
            WHERE release_id = %s
            ORDER BY plan_year, statement, unit_slug, part, position, column_no
            """,
            (first.release_id,),
        ).fetchall()
        second_amounts_after = conn.execute(
            """
            SELECT
                ars, plan_year, statement, unit_slug, part, position, row_no,
                item_no, breakdown, is_total, account_groups, label, column_no,
                kind, fiscal_year, amount_eur, check_status, document_sha256, page
            FROM published.haushalt_amount
            WHERE release_id = %s
            ORDER BY plan_year, statement, unit_slug, part, position, column_no
            """,
            (second.release_id,),
        ).fetchall()
        assert first_docs_after == first_docs_before
        assert first_units_after == first_units_before
        assert first_amounts_after == first_amounts_before
        assert second_amounts_after == first_amounts_before

    assert (
        out_dir / "haushalt" / "2026-12-17.1" / "manifest.json"
    ).read_bytes() == first_manifest_bytes
    assert (out_dir / "haushalt" / "2026-12-17.2" / "manifest.json").is_file()
    assert (out_dir / "haushalt" / "2026-12-17.1" / "amounts.parquet").read_bytes() == (
        out_dir / "haushalt" / "2026-12-17.2" / "amounts.parquet"
    ).read_bytes()


@pytest.mark.system
@pytest.mark.timeout(30)
def test_release_cli_command_end_to_end(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
) -> None:
    """``python -m haushalt.release`` exits 0 on release and prints totals, held-back reasons and verdict."""
    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(tmp_path / "instance")
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            _build_valid_plan_reading(2026),
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="4" * 64,
            file_bytes=2000,
            fetched_at="2026-12-16",
        )

    out_dir = tmp_path / "cli_out"
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt.release",
            "--instance",
            str(instance_dir),
            "--out",
            str(out_dir),
            "--released-by",
            "cli-releaser",
            "--note",
            "CLI release test",
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    assert run.stderr == ""
    assert "plan 2026 [released]:" in run.stdout
    assert "structure check: ok" in run.stdout
    assert "totals 2026:" in run.stdout
    assert "held back:" in run.stdout
    cli_release_dirs = list((out_dir / "haushalt").iterdir())
    assert len(cli_release_dirs) == 1
    assert (cli_release_dirs[0] / "amounts.parquet").is_file()
    assert (cli_release_dirs[0] / "datapackage.json").is_file()


@pytest.mark.system
@pytest.mark.timeout(30)
def test_release_enforces_release_role_even_on_superuser_connection(
    database_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even when connected as superuser without prior SET ROLE, ``release()`` runs as ``malenter_release``."""
    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(tmp_path / "instance")
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_res = load_reading(
            conn,
            _build_valid_plan_reading(2026),
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="5" * 64,
            file_bytes=2000,
            fetched_at="2026-12-16",
        )

    observed_role: list[str] = []
    original_insert = release_mod._insert_published_plan

    def probed_insert(cur: psycopg.Cursor[Any], **kwargs: Any) -> None:
        role_row = cur.execute("SELECT current_user").fetchone()
        assert role_row is not None
        observed_role.append(str(role_row[0]))
        with pytest.raises(psycopg.errors.InsufficientPrivilege), cur.connection.transaction():
            cur.execute(
                """
                INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
                VALUES (%s, %s, 2026, 'budget_pdf', '0.1.0')
                """,
                (load_res.document_id, load_res.area_id),
            )
        original_insert(cur, **kwargs)

    monkeypatch.setattr(release_mod, "_insert_published_plan", probed_insert)

    with psycopg.connect(database_url) as conn:
        before_row = conn.execute("SELECT current_user").fetchone()
        assert before_row is not None
        before_user = str(before_row[0])
        conn.commit()

        res = release(
            conn,
            instance,
            released_by="tester",
            released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
        )
        assert res.released is True
        assert observed_role == ["malenter_release"]

        # SET LOCAL ROLE resets when the release transaction commits.
        after_row = conn.execute("SELECT current_user").fetchone()
        assert after_row is not None
        assert str(after_row[0]) == before_user


@pytest.mark.system
@pytest.mark.timeout(30)
def test_release_uses_latest_of_two_loads_for_same_plan_year(
    database_url: str,
    tmp_path: Path,
) -> None:
    """When two loads exist for the same plan year, ``release()`` publishes only the latest load."""
    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(tmp_path / "instance")
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        first_load = load_reading(
            conn,
            _build_valid_plan_reading(2026, multiplier=1),
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="6" * 64,
            file_bytes=2000,
            fetched_at="2026-12-16",
        )
        second_load = load_reading(
            conn,
            _build_valid_plan_reading(2026, multiplier=2),
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="7" * 64,
            file_bytes=2000,
            fetched_at="2026-12-16",
        )

    assert second_load.load_id > first_load.load_id

    with psycopg.connect(database_url) as conn:
        res = release(
            conn,
            instance,
            released_by="tester",
            released_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
        )

    assert res.released is True
    assert len(res.plans) == 1
    assert res.plans[0].load_id == second_load.load_id
    assert res.plans[0].document_sha256 == "7" * 64

    with psycopg.connect(database_url) as conn:
        docs = conn.execute(
            "SELECT plan_year, sha256 FROM published.haushalt_document WHERE release_id = %s",
            (res.release_id,),
        ).fetchall()
        assert docs == [(2026, "7" * 64)]

        # Compare published gesamtbudget plan-year row 10 against load 2's row 10.
        pub_row10 = conn.execute(
            """
            SELECT amount_eur
            FROM published.haushalt_amount
            WHERE release_id = %s
              AND unit_slug = 'gesamtbudget'
              AND statement = 'result'
              AND row_no = 10
              AND item_no IS NULL
              AND kind = 'plan'
              AND fiscal_year = 2026
            """,
            (res.release_id,),
        ).fetchone()
        load2_row10 = conn.execute(
            """
            SELECT a.amount_eur
            FROM haushalt.amount a
            JOIN haushalt.line l ON l.id = a.line_id
            JOIN haushalt.plan_table pt ON pt.id = l.table_id
            JOIN haushalt.unit u ON u.id = pt.unit_id
            WHERE pt.load_id = %s
              AND u.slug = 'gesamtbudget'
              AND pt.statement = 'result'
              AND l.row_no = 10
              AND l.item_no IS NULL
              AND a.kind = 'plan'
              AND a.fiscal_year = 2026
            """,
            (second_load.load_id,),
        ).fetchone()
        assert pub_row10 is not None
        assert pub_row10 == load2_row10


@pytest.mark.system
@pytest.mark.timeout(30)
def test_release_and_freeze_roundtrip_note_en_for_all_four_correction_kinds(
    database_url: str,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Full load -> release -> published.* -> manifest.json -> freeze round-trips note_en."""
    from haushalt.freeze import freeze_release

    db.upgrade(database_url, "head")

    hb_note_en = "Budget plan 2026 prints whole-budget totals under Budgetgruppe 3103 (p. 40)."
    ref_note = "Auf Seite 25 steht versehentlich 1001; die Zahlen gehören zu 1002 Ordnung."
    ref_note_en = "Page 25 erroneously repeats heading 1001; the figures belong to 1002 Ordnung."
    am_note = "Zeile 1 druckt 41.000 EUR statt 40.000 EUR (S. 30)."
    am_note_en = "Row 1 prints €41,000 instead of €40,000 (p. 30)."
    asgn_note_en = "Assigned product-framework code 1.2.6.00 to Budgetgruppe 8101."

    corrections_toml = (
        "[[hold_back]]\n"
        "plan_year = 2026\n"
        'level = "Budgetgruppe"\n'
        'key = "3103"\n'
        'reason = "the document prints the whole budget totals under this unit"\n'
        f"note_en = {json.dumps(hb_note_en)}\n\n"
        "[[refile]]\n"
        "plan_year = 2026\n"
        "page = 25\n"
        'statement = "result"\n'
        'level = "Budgetgruppe"\n'
        'key = "1002"\n'
        'reason = "page 25 repeats heading 1001"\n'
        f"note = {json.dumps(ref_note)}\n"
        f"note_en = {json.dumps(ref_note_en)}\n\n"
        "[[amend]]\n"
        "plan_year = 2026\n"
        'statement = "result"\n'
        'level = "Budgetgruppe"\n'
        'key = "8101"\n'
        "page = 30\n"
        "row = 1\n"
        "column = 6\n"
        "printed = 41000\n"
        "corrected = 40000\n"
        f"note = {json.dumps(am_note)}\n"
        f"note_en = {json.dumps(am_note_en)}\n\n"
        "[[assign]]\n"
        "plan_year = 2026\n"
        'level = "Budgetgruppe"\n'
        'key = "8101"\n'
        'code = "1.2.6.00"\n'
        'reason = "fire brigade product 1.2.6.00"\n'
        f"note_en = {json.dumps(asgn_note_en)}\n"
    )
    instance_dir = _create_test_instance(tmp_path / "instance", corrections_toml=corrections_toml)
    with (instance_dir / "instance.toml").open("a", encoding="utf-8") as fh:
        fh.write(
            '\n[framework.level_names.de]\nBudgetgruppe = "Bereich"\n'
            '[framework.level_names.en]\nBudgetgruppe = "Department"\n'
            '[framework.department_heading.de]\nactual = "Welcher {year}?"\nplanned = "Welcher {year}?"\n'
            '[framework.department_heading.en]\nactual = "Which {year}?"\nplanned = "Which {year}?"\n'
            '\n[portal]\nlanguages = ["de", "en"]\n'
        )
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    res_cols = _columns("result", 2026)
    fin_cols = _columns("financial", 2026)

    def _result_base(row1: int, row11: int) -> dict[int, dict[int, int]]:
        return {
            1: {4: row1, 5: row1, 6: row1},
            11: {4: row11, 5: row11, 6: row11},
        }

    u_root = Unit("Gesamtbudget", None, None, "Gesamthaushalt")
    u_1001 = Unit("Budgetgruppe", "1001", "1.1.1", "Verwaltung")
    u_1002 = Unit("Budgetgruppe", "1002", "1.2.2", "Ordnung")
    u_8101 = Unit("Budgetgruppe", "8101", None, "Feuerwehr")
    u_3103 = Unit("Budgetgruppe", "3103", "1.2.6", "Brandschutz alt")

    t_root = Table(
        statement="result",
        year=2026,
        unit=u_root,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, _result_base(170_000, 195_000), page=10),
        pages=[10],
    )
    t_1001 = Table(
        statement="result",
        year=2026,
        unit=u_1001,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, _result_base(100_000, 110_000), page=20),
        pages=[20],
    )
    # Misprinted under 1001's heading on page 25 -> refiled to 1002.
    t_1002_refiled = Table(
        statement="result",
        year=2026,
        unit=u_1001,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, _result_base(30_000, 35_000), page=25),
        pages=[25],
    )
    t_1002_fin = Table(
        statement="financial",
        year=2026,
        unit=u_1002,
        parents=[],
        columns=fin_cols,
        rows=_rows_from_base("financial", fin_cols, {}, page=26),
        pages=[26],
    )
    rows_8101 = _rows_from_base("result", res_cols, _result_base(40_000, 50_000), page=30)
    rows_8101[1].amounts[6] = 41_000  # Misprinted cell amended back to 40,000.
    t_8101 = Table(
        statement="result",
        year=2026,
        unit=u_8101,
        parents=[],
        columns=res_cols,
        rows=rows_8101,
        pages=[30],
    )
    t_3103 = Table(
        statement="result",
        year=2026,
        unit=u_3103,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, _result_base(170_000, 195_000), page=40),
        pages=[40],
    )
    reading = Reading(
        tables=[t_root, t_1001, t_1002_refiled, t_1002_fin, t_8101, t_3103],
        pages=50,
    )

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="8" * 64,
            file_bytes=2000,
            fetched_at="2026-12-19",
        )

    out_dir = tmp_path / "releases"
    with psycopg.connect(database_url) as conn:
        res = release(
            conn,
            instance,
            out_dir=out_dir,
            released_by="tester",
            released_at=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        )

    assert res.released is True
    assert res.out_dir is not None

    with psycopg.connect(database_url) as conn:
        hb_rows = conn.execute(
            """
            SELECT unit_slug, reason, note_en
            FROM published.haushalt_held_back
            WHERE release_id = %s
            ORDER BY unit_slug
            """,
            (res.release_id,),
        ).fetchall()
        assert hb_rows == [
            (
                "budgetgruppe-3103",
                "the document prints the whole budget totals under this unit",
                hb_note_en,
            )
        ]

        corr_rows = conn.execute(
            """
            SELECT kind, unit_slug, note, note_en
            FROM published.haushalt_correction
            WHERE release_id = %s
            ORDER BY position
            """,
            (res.release_id,),
        ).fetchall()
        assert corr_rows == [
            ("refile", "budgetgruppe-1002", ref_note, ref_note_en),
            ("amend", "budgetgruppe-8101", am_note, am_note_en),
        ]

    manifest = json.loads((res.out_dir / "manifest.json").read_text("utf-8"))
    assert manifest["held_back"][0]["note_en"] == hb_note_en
    assert manifest["refiled"][0]["note_en"] == ref_note_en
    assert manifest["amended"][0]["note_en"] == am_note_en
    assert manifest["assigned"][0]["note_en"] == asgn_note_en

    api_dir = tmp_path / "api"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()
        freeze_release(
            conn,
            api_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )

    docs_json = json.loads(
        (api_dir / f"v1/budget/{instance.area.ars}/documents.json").read_text("utf-8")
    )
    doc = docs_json["documents"][0]
    assert doc["held_back_tables"][0]["note_en"] == hb_note_en
    assert [(c["kind"], c["note"], c["note_en"]) for c in doc["corrections"]] == [
        ("refile", ref_note, ref_note_en),
        ("amend", am_note, am_note_en),
    ]


@pytest.mark.system
@pytest.mark.timeout(30)
def test_supplement_load_release_and_freeze_end_to_end_in_postgres(
    database_url: str,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Full PostgreSQL round-trip: load plan + supplement -> release -> freeze -> OpenAPI validation."""
    from haushalt.freeze import freeze_release
    from haushaltsrecht.forms import OVERALL_FINANCIAL, OVERALL_RESULT_BASE

    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(tmp_path / "instance")
    state_path = instance_dir / "sources" / "budget_documents.state.json"
    state_data = json.loads(state_path.read_text(encoding="utf-8"))
    state_data["documents"].append(
        {
            "url": "https://example.invalid/finanzen/1._Nachtragshaushalt_2026.pdf",
            "title": "1. Nachtragshaushalt 2026",
            "kind": "supplementary_budget",
            "year": 2026,
            "bytes": 1000,
            "last_modified": "Wed, 02 Dec 2026 10:00:00 GMT",
        }
    )
    state_path.write_text(json.dumps(state_data), encoding="utf-8")
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    res_cols = _columns("result", 2026)
    fin_cols = _columns("financial", 2026)
    supp_cols = [
        Column(4, "plan", 2026, 200.0, part="previous"),
        Column(5, "plan", 2026, 260.0, part="more"),
        Column(6, "plan", 2026, 320.0, part="less"),
        Column(7, "plan", 2026, 380.0, part="new"),
    ]

    def _build_supp_rows(
        prev_base: dict[int, int],
        new_base: dict[int, int],
        *,
        statement: str = "result",
        overall: bool,
        page: int,
    ) -> dict[int, Row]:
        if statement == "financial":
            active_rules = tuple(r for r in OVERALL_FINANCIAL if r.total <= 43)
            last = 43
        elif overall:
            active_rules = OVERALL_RESULT_BASE
            last = 22
        else:
            active_rules = tuple(r for r in RULES["result"] if not r.optional)
            last = 26
        totals = {r.total for r in active_rules}
        rows: dict[int, Row] = {}
        for rn in range(1, last + 1):
            if rn not in totals:
                p, n = prev_base.get(rn, 0), new_base.get(rn, 0)
                amts: dict[int, int] = {4: p, 7: n}
                if n > p:
                    amts[5] = n - p
                elif n < p:
                    amts[6] = p - n
                rows[rn] = Row(number=rn, page=page, groups=[], words=[f"Zeile {rn}"], amounts=amts)
        for rule in active_rules:
            p = sum(rows[k].amounts[4] for k in rule.plus) - sum(
                rows[k].amounts[4] for k in rule.minus
            )
            n = sum(rows[k].amounts[7] for k in rule.plus) - sum(
                rows[k].amounts[7] for k in rule.minus
            )
            amts = {4: p, 7: n}
            if n > p:
                amts[5] = n - p
            elif n < p:
                amts[6] = p - n
            rows[rule.total] = Row(
                number=rule.total, page=page, groups=[], words=[f"Summe {rule.total}"], amounts=amts
            )
        return dict(sorted(rows.items()))

    u_root = Unit("Gesamtbudget", None, None, "Gesamthaushalt")
    u_a = Unit("Budgetgruppe", "1001", "1.1.1.60", "Informationstechnik")
    u_b = Unit("Budgetgruppe", "2001", "1.2.6.00", "Brandschutz")

    plan_reading = Reading(
        tables=[
            Table(
                "result",
                2026,
                u_root,
                [],
                res_cols,
                _rows_from_base(
                    "result",
                    res_cols,
                    {1: {4: 100, 5: 200, 6: 300}, 11: {4: 500, 5: 600, 6: 700}},
                    page=10,
                ),
                pages=[10],
            ),
            Table(
                "result",
                2026,
                u_a,
                [u_root],
                res_cols,
                _rows_from_base(
                    "result",
                    res_cols,
                    {1: {4: 60, 5: 120, 6: 200}, 11: {4: 200, 5: 250, 6: 300}},
                    page=20,
                ),
                pages=[20],
            ),
            Table(
                "result",
                2026,
                u_b,
                [u_root],
                res_cols,
                _rows_from_base(
                    "result",
                    res_cols,
                    {1: {4: 40, 5: 80, 6: 100}, 11: {4: 300, 5: 350, 6: 400}},
                    page=30,
                ),
                pages=[30],
            ),
            Table(
                "financial",
                2026,
                u_a,
                [u_root],
                fin_cols,
                _rows_from_base(
                    "financial",
                    fin_cols,
                    {1: {4: 60, 5: 200}, 10: {4: 200, 5: 300}},
                    page=21,
                ),
                pages=[21],
            ),
            Table(
                "financial",
                2026,
                u_b,
                [u_root],
                fin_cols,
                _rows_from_base(
                    "financial",
                    fin_cols,
                    {1: {4: 40, 5: 100}, 10: {4: 300, 5: 400}},
                    page=31,
                ),
                pages=[31],
            ),
        ],
        pages=40,
    )
    supp_reading = Reading(
        tables=[
            Table(
                "result",
                2026,
                Unit("", None, None, ""),
                [],
                supp_cols,
                _build_supp_rows({1: 300, 11: 700}, {1: 300, 11: 850}, overall=True, page=2),
                pages=[2],
                supplement=1,
                overall=True,
            ),
            Table(
                "financial",
                2026,
                Unit("", None, None, ""),
                [],
                supp_cols,
                _build_supp_rows(
                    {1: 300, 10: 700},
                    {1: 300, 10: 700},
                    statement="financial",
                    overall=True,
                    page=3,
                ),
                pages=[3],
                supplement=1,
                overall=True,
            ),
            Table(
                "result",
                2026,
                Unit("Produkt", "11160", None, "Informationstechnik"),
                [],
                supp_cols,
                _build_supp_rows({1: 200, 11: 300}, {1: 200, 11: 450}, overall=False, page=5),
                pages=[5],
                supplement=1,
            ),
        ],
        pages=10,
    )

    plan_sha = "a" * 64
    supp_sha = "b" * 64
    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        plan_load = load_reading(
            conn,
            plan_reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256=plan_sha,
            file_bytes=2000,
            fetched_at="2026-02-18",
        )
        supp_load = load_reading(
            conn,
            supp_reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="1._Nachtragshaushalt_2026.pdf",
            sha256=supp_sha,
            file_bytes=1000,
            fetched_at="2026-12-02",
        )
    assert supp_load.supplement == 1
    assert supp_load.amends_load_id == plan_load.load_id

    out_dir = tmp_path / "releases"
    with psycopg.connect(database_url) as conn:
        res = release(
            conn,
            instance,
            out_dir=out_dir,
            released_by="tester",
            released_at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
        )
    assert res.released is True
    assert res.out_dir is not None
    assert res.plans[0].plan_year_totals is not None
    assert res.plans[0].plan_year_totals.expenses == 850

    # Verify published.haushalt_document and published.haushalt_amount under malenter_api.
    api_dir = tmp_path / "api"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()
        freeze_release(
            conn,
            api_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )

    ars = instance.area.ars
    plan_json = json.loads((api_dir / f"v1/budget/{ars}/plans/2026.json").read_text("utf-8"))
    orig_json = json.loads(
        (api_dir / f"v1/budget/{ars}/plans/2026/original.json").read_text("utf-8")
    )
    tot_2026 = next(t for t in plan_json["totals"] if t["fiscal_year"] == 2026)
    orig_2026 = next(t for t in orig_json["totals"] if t["fiscal_year"] == 2026)
    assert tot_2026["expenses"] == 850
    assert tot_2026["replaced"]["expenses"] == 700
    assert tot_2026["replaced"]["supplement_page"] == 2
    assert tot_2026["replaced"]["page"] is None
    assert "derived" not in tot_2026["replaced"]
    assert orig_2026["expenses"] == 700
    assert "replaced" not in orig_2026
    assert plan_json["supplements"][0]["number"] == 1
    assert plan_json["supplements"][0]["source_date"] == "2026-12-02"
    assert "supplements" not in orig_json

    # Review 1 L1: reloading the base plan supersedes plan_load.load_id, so the older supplement
    # load (still pointing to plan_load.load_id) is held back until the supplement is reloaded.
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        reloaded_plan = load_reading(
            conn,
            plan_reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256=plan_sha,
            file_bytes=2000,
            fetched_at="2026-02-18",
        )
    assert reloaded_plan.load_id != plan_load.load_id

    with psycopg.connect(database_url) as conn:
        res_stale = release(
            conn,
            instance,
            out_dir=out_dir,
            released_by="tester",
            released_at=datetime(2026, 12, 20, 12, 10, tzinfo=UTC),
        )
    assert res_stale.released is True
    assert res_stale.plans[0].applied_supplements == ()
    assert len(res_stale.plans[0].held_back_supplements) == 1
    assert str(plan_load.load_id) in res_stale.plans[0].held_back_supplements[0].reason
    assert str(reloaded_plan.load_id) in res_stale.plans[0].held_back_supplements[0].reason

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        reloaded_supp = load_reading(
            conn,
            supp_reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="1._Nachtragshaushalt_2026.pdf",
            sha256=supp_sha,
            file_bytes=1000,
            fetched_at="2026-12-02",
        )
    assert reloaded_supp.amends_load_id == reloaded_plan.load_id

    with psycopg.connect(database_url) as conn:
        res_reloaded = release(
            conn,
            instance,
            out_dir=out_dir,
            released_by="tester",
            released_at=datetime(2026, 12, 20, 12, 15, tzinfo=UTC),
        )
    assert res_reloaded.released is True
    assert res_reloaded.plans[0].held_back_supplements == ()
    assert len(res_reloaded.plans[0].applied_supplements) == 1
    assert res_reloaded.plans[0].plan_year_totals is not None
    assert res_reloaded.plans[0].plan_year_totals.expenses == 850


@pytest.mark.system
@pytest.mark.timeout(900)
def test_archived_2026_supplementary_budget_in_postgres(
    database_url: str,
    archive: Path,
    haushalt_openapi_spec: Path,
    instance_with_corrections: Path,
    restrict_instance_plan_years: Any,
    tmp_path: Path,
) -> None:
    """L6: real archived 2026 plan + 1st supplementary budget through real PostgreSQL roles."""
    import re

    from haushalt.freeze import freeze_release
    from haushalt.instance import load_corrections
    from haushalt.load import map_reading, read_pdf
    from haushalt.structure import ResultTotals

    plan_2026_re = re.compile(r"^haushaltsplan_2026\.pdf$", re.IGNORECASE)
    supp_2026_re = re.compile(r"^1\._nachtrag.*2026.*seite_1-\d+\.pdf$", re.IGNORECASE)
    pdf_2026 = next(
        (p for p in sorted(archive.rglob("*.pdf")) if plan_2026_re.fullmatch(p.name)), None
    )
    pdf_supp = next(
        (p for p in sorted(archive.rglob("*.pdf")) if supp_2026_re.fullmatch(p.name)), None
    )
    assert pdf_2026 is not None, f"Missing archived 2026 budget plan under {archive}"
    assert pdf_supp is not None, f"Missing archived 1st supplementary budget 2026 under {archive}"

    db.upgrade(database_url, "head")
    instance = load_instance(instance_with_corrections)
    source = load_source(instance_with_corrections, "budget_documents")
    corrections_2026 = tuple(
        c
        for c in load_corrections(instance_with_corrections, instance=instance)
        if c.plan_year == 2026
    )

    reading_2026, sha_2026, bytes_2026 = read_pdf(pdf_2026, profile=SCHLESWIG_HOLSTEIN)
    reading_supp, sha_supp, bytes_supp = read_pdf(pdf_supp, profile=SCHLESWIG_HOLSTEIN)
    mapped_supp = map_reading(reading_supp, profile=SCHLESWIG_HOLSTEIN)
    assert len(mapped_supp.tables) == 71
    assert all(t.check_status == "exact" for t in mapped_supp.tables)

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            reading_2026,
            instance=instance,
            source=source,
            plan_year=2026,
            filename=pdf_2026.name,
            sha256=sha_2026,
            file_bytes=bytes_2026,
            fetched_at="2026-12-16T12:00:00Z",
        )
        load_reading(
            conn,
            reading_supp,
            instance=instance,
            source=source,
            plan_year=2026,
            filename=pdf_supp.name,
            sha256=sha_supp,
            file_bytes=bytes_supp,
            fetched_at="2026-12-16T12:00:00Z",
        )

    # Release the real 1st supplementary budget 2026 directly under malenter_release (no test double),
    # and freeze under malenter_api. Scope to plan 2026 without cross-year topics/questions.
    with psycopg.connect(database_url) as conn:
        res_exact = release(
            conn,
            dc_replace(restrict_instance_plan_years(instance, {2026}), questions=()),
            out_dir=tmp_path / "rel_exact",
            released_by="system-test",
            released_at=datetime(2026, 12, 20, 12, 5, tzinfo=UTC),
            corrections=corrections_2026,
            topics=(),
        )
    assert res_exact.released is True
    assert res_exact.plans[0].held_back_supplements == ()
    assert len(res_exact.plans[0].applied_supplements) == 1
    assert res_exact.plans[0].plan_year_totals == ResultTotals(
        income=31_377_100, expenses=31_846_100, result=-978_900
    )

    api_dir = tmp_path / "api"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()
        freeze_release(
            conn,
            api_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )

    ars = instance.area.ars
    dept_lens = json.loads(
        (api_dir / f"v1/budget/{ars}/plans/2026/lenses/department.json").read_text("utf-8")
    )
    root = dept_lens["nodes"][0]
    res_2026 = next(f for f in root["figures"] if f["fiscal_year"] == 2026 and f["role"] == "plan")
    assert (res_2026["income"], res_2026["expenses"], res_2026["result"]) == (
        31_377_100,
        31_846_100,
        -978_900,
    )
    assert res_2026["replaced"]["supplement_page"] == 26
    assert res_2026["replaced"]["page"] == 98
    assert "derived" not in res_2026["replaced"]
    fin_2026 = next(
        f for f in root["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert (fin_2026["investing_out"], fin_2026["borrowing"], fin_2026["repayment"]) == (
        4_688_000,
        4_688_000,
        1_467_700,
    )
    assert 29 <= fin_2026["replaced"]["supplement_page"] <= 31
    # The plan's own overall financial plan is released, so the replaced figure has its page.
    assert fin_2026["replaced"]["page"] == 100
    assert "derived" not in fin_2026["replaced"]

    # Review 3 H1: overall result closing row 24 and carried 0-EUR row 23 (Glob. Minderaufw.)
    # are in force in frozen getUnit for gesamthaushalt.
    ges_unit = json.loads(
        (api_dir / f"v1/budget/{ars}/plans/2026/units/gesamthaushalt.json").read_text("utf-8")
    )
    ges_res_tbl = next(t for t in ges_unit["tables"] if t["statement"] == "result")
    ges_res_col = next(
        i
        for i, col in enumerate(ges_res_tbl["columns"])
        if col["fiscal_year"] == 2026 and col["role"] == "plan"
    )
    ges_res_r24 = next(ln for ln in ges_res_tbl["lines"] if ln["row"] == 24 and ln["item"] is None)
    assert ges_res_r24["amounts"][ges_res_col] == -978_900
    assert ges_res_r24["replaced"][ges_res_col]["amount_eur"] == -2_695_800
    ges_res_glob = next(
        ln
        for ln in ges_res_tbl["lines"]
        if ln["row"] == 23 and ln["item"] is None and "minderaufw" in ln["label"].lower()
    )
    assert ges_res_glob["amounts"][ges_res_col] == 0

    # Review 2 M1: dropped item 4021000 on produktbudget-900101 is preserved in
    # published.haushalt_dropped_item and surfaced via replaced in frozen getUnit.
    u_900101 = json.loads(
        (api_dir / f"v1/budget/{ars}/plans/2026/units/produktbudget-900101.json").read_text("utf-8")
    )
    det_res = next(t for t in u_900101["tables"] if t["statement"] == "result" and t["detailed"])
    col_2026 = next(
        i
        for i, col in enumerate(det_res["columns"])
        if col["fiscal_year"] == 2026 and col["role"] == "plan"
    )
    item_4021 = next(ln for ln in det_res["lines"] if ln["item"] == "4021000")
    assert item_4021["amounts"][col_2026] is None
    assert item_4021["replaced"][col_2026]["amount_eur"] == 5_923_700


@pytest.mark.system
def test_codeless_supplement_and_overall_financing_attribution_in_postgres(
    database_url: str,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """M3 + M1 + L3: codeless (level, key) pairing and overall_attribution financing rows in PostgreSQL."""
    from haushalt.freeze import freeze_release
    from haushalt.instance import load_corrections
    from haushaltsrecht.forms import OVERALL_FINANCIAL, OVERALL_RESULT_BASE
    from malenter.reading import Item

    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(
        tmp_path / "instance",
        corrections_toml=(
            "[[assign]]\n"
            "plan_year = 2025\n"
            'slug = "budgetgruppe-8101"\n'
            'code = "1.2.6.00"\n'
            'reason = "Plan 2025 prints 8101 without framework code."\n'
        ),
    )
    state_path = instance_dir / "sources" / "budget_documents.state.json"
    state_data = json.loads(state_path.read_text(encoding="utf-8"))
    state_data["documents"].append(
        {
            "url": "https://example.invalid/finanzen/1._Nachtragshaushalt_2025.pdf",
            "title": "1. Nachtragshaushalt 2025",
            "kind": "supplementary_budget",
            "year": 2025,
            "bytes": 1000,
            "last_modified": "Tue, 01 Jul 2025 10:00:00 GMT",
        }
    )
    state_path.write_text(json.dumps(state_data), encoding="utf-8")
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")
    corrections_2025 = load_corrections(instance_dir, instance=instance)

    res_cols = _columns("result", 2025)
    fin_cols = _columns("financial", 2025)
    supp_res_cols = [
        Column(4, "plan", 2025, 200.0, part="previous"),
        Column(5, "plan", 2025, 260.0, part="more"),
        Column(6, "plan", 2025, 320.0, part="less"),
        Column(7, "plan", 2025, 380.0, part="new"),
    ]
    supp_fin_cols = [
        Column(4, "plan", 2025, 200.0, part="previous"),
        Column(5, "plan", 2025, 260.0, part="change"),
        Column(6, "plan", 2025, 320.0, part="new"),
        Column(7, "commitment", None, 380.0, part="previous"),
        Column(8, "commitment", None, 440.0, part="change"),
        Column(9, "commitment", None, 500.0, part="new"),
    ]

    def _overall_rows(
        statement: str,
        prev_base: dict[int, int],
        new_base: dict[int, int],
        *,
        page: int,
    ) -> dict[int, Row]:
        active_rules = (
            tuple(r for r in OVERALL_FINANCIAL if r.total <= 43)
            if statement == "financial"
            else OVERALL_RESULT_BASE
        )
        last = 43 if statement == "financial" else 22
        totals = {r.total for r in active_rules}
        rows: dict[int, Row] = {}
        for rn in range(1, last + 1):
            if rn not in totals:
                p, n = prev_base.get(rn, 0), new_base.get(rn, 0)
                amts: dict[int, int] = {4: p, 7: n}
                if n > p:
                    amts[5] = n - p
                elif n < p:
                    amts[6] = p - n
                rows[rn] = Row(number=rn, page=page, groups=[], words=[f"Zeile {rn}"], amounts=amts)
        for rule in active_rules:
            p = sum(rows[k].amounts[4] for k in rule.plus) - sum(
                rows[k].amounts[4] for k in rule.minus
            )
            n = sum(rows[k].amounts[7] for k in rule.plus) - sum(
                rows[k].amounts[7] for k in rule.minus
            )
            amts = {4: p, 7: n}
            if n > p:
                amts[5] = n - p
            elif n < p:
                amts[6] = p - n
            rows[rule.total] = Row(
                number=rule.total, page=page, groups=[], words=[f"Summe {rule.total}"], amounts=amts
            )
        return dict(sorted(rows.items()))

    def _partial_fin_supp_rows(
        prev_inv: int,
        new_inv: int,
        prev_comm: int,
        new_comm: int,
        *,
        page: int,
    ) -> dict[int, Row]:
        active_rules = tuple(r for r in RULES["financial"] if not r.optional)
        totals = {r.total for r in active_rules}
        rows: dict[int, Row] = {}
        for rn in range(1, 37):
            if rn not in totals:
                p = prev_inv if rn == 29 else 0
                n = new_inv if rn == 29 else 0
                cp = prev_comm if rn == 29 else 0
                cn = new_comm if rn == 29 else 0
                rows[rn] = Row(
                    number=rn,
                    page=page,
                    groups=[],
                    words=[f"Zeile {rn}"],
                    amounts={4: p, 5: n - p, 6: n, 7: cp, 8: cn - cp, 9: cn},
                )
        for rule in active_rules:
            amts: dict[int, int] = {}
            for col_no in (4, 5, 6, 7, 8, 9):
                amts[col_no] = sum(rows[k].amounts[col_no] for k in rule.plus) - sum(
                    rows[k].amounts[col_no] for k in rule.minus
                )
            rows[rule.total] = Row(
                number=rule.total, page=page, groups=[], words=[f"Summe {rule.total}"], amounts=amts
            )
        return dict(sorted(rows.items()))

    def _partial_result_supp_rows(unchanged_income: int, *, page: int) -> dict[int, Row]:
        active_rules = tuple(r for r in RULES["result"] if not r.optional)
        totals = {r.total for r in active_rules}
        rows: dict[int, Row] = {}
        for rn in range(1, 27):
            if rn not in totals:
                v = unchanged_income if rn == 1 else 0
                rows[rn] = Row(number=rn, page=page, words=[f"Zeile {rn}"], amounts={4: v, 7: v})
        for rule in active_rules:
            amts = {
                c: sum(rows[k].amounts[c] for k in rule.plus)
                - sum(rows[k].amounts[c] for k in rule.minus)
                for c in (4, 7)
            }
            rows[rule.total] = Row(
                number=rule.total, page=page, words=[f"Summe {rule.total}"], amounts=amts
            )
        return dict(sorted(rows.items()))

    u_root = Unit("Gesamtbudget", None, None, "Gesamthaushalt")
    u_8101 = Unit("Budgetgruppe", "8101", None, "Feuerwehr")
    u_9002 = Unit("Budgetgruppe", "9002", "6.1.2.00", "Sonstige allgemeine Finanzwirtschaft")

    fin_9002_p1 = _rows_from_base("financial", fin_cols, {}, page=398)
    fin_9002_p2 = _rows_from_base("financial", fin_cols, {}, page=399)
    # The reader files accounts below the last total row as extra items (breakdown false).
    extra_9002 = [
        Item("6927000", 36, 399, words=["Kreditaufnahme"], amounts={4: 0, 5: 500, 6: 0}),
        Item("7927000", 36, 399, words=["Kredittilgung"], amounts={4: 0, 5: 120, 6: 0}),
    ]

    plan_reading = Reading(
        pages=400,
        tables=[
            Table(
                "result",
                2025,
                u_root,
                [],
                res_cols,
                _rows_from_base("result", res_cols, {1: {4: 900, 5: 950, 6: 1000}}, page=10),
                pages=[10],
            ),
            Table(
                "result",
                2025,
                u_8101,
                [u_root],
                res_cols,
                _rows_from_base("result", res_cols, {1: {4: 400, 5: 450, 6: 500}}, page=375),
                pages=[375],
            ),
            Table(
                "result",
                2025,
                u_9002,
                [u_root],
                res_cols,
                _rows_from_base("result", res_cols, {1: {4: 500, 5: 500, 6: 500}}, page=396),
                pages=[396],
            ),
            Table(
                "financial",
                2025,
                u_8101,
                [u_root],
                fin_cols,
                _rows_from_base("financial", fin_cols, {29: {4: 0, 5: 500, 6: 0}}, page=378),
                pages=[378, 379],
            ),
            Table("financial", 2025, u_9002, [u_root], fin_cols, fin_9002_p1, pages=[398]),
            Table(
                "financial",
                2025,
                u_9002,
                [u_root],
                fin_cols,
                fin_9002_p2,
                extra=extra_9002,
                pages=[399],
            ),
        ],
    )

    supp_reading = Reading(
        pages=60,
        tables=[
            Table(
                "result",
                2025,
                Unit("", None, None, ""),
                [],
                supp_res_cols,
                _overall_rows("result", {1: 1000}, {1: 1000}, page=18),
                pages=[18],
                supplement=1,
                overall=True,
            ),
            Table(
                "financial",
                2025,
                Unit("", None, None, ""),
                [],
                supp_res_cols,
                _overall_rows(
                    "financial",
                    {29: 500, 37: 500, 40: 120},
                    {29: 400, 37: 400, 40: 120},
                    page=21,
                ),
                pages=[20, 21],
                supplement=1,
                overall=True,
            ),
            Table(
                "result",
                2025,
                u_8101,
                [],
                supp_res_cols,
                _partial_result_supp_rows(500, page=45),
                pages=[45],
                supplement=1,
            ),
            Table(
                "financial",
                2025,
                u_8101,
                [],
                supp_fin_cols,
                _partial_fin_supp_rows(500, 400, 0, 950, page=47),
                pages=[46, 47, 48],
                supplement=1,
            ),
        ],
    )

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            plan_reading,
            instance=instance,
            source=source,
            plan_year=2025,
            filename="Haushaltsplan_2025.pdf",
            sha256="a" * 64,
            file_bytes=1000,
            fetched_at="2025-01-01T10:00:00Z",
        )
        load_reading(
            conn,
            supp_reading,
            instance=instance,
            source=source,
            plan_year=2025,
            filename="1._Nachtragshaushalt_2025.pdf",
            sha256="b" * 64,
            file_bytes=1000,
            fetched_at="2025-07-01T10:00:00Z",
        )

    with psycopg.connect(database_url) as conn:
        res = release(
            conn,
            instance,
            out_dir=tmp_path / "rel_2025",
            released_by="system-test",
            released_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
            corrections=corrections_2025,
        )
    assert res.released is True
    assert res.plans[0].held_back_supplements == ()
    assert len(res.plans[0].applied_supplements) == 1

    # Verify PostgreSQL stored overall_attribution with page=NULL, no duplicate row 40/42,
    # and dropped item 6927000 in published.haushalt_dropped_item.
    with psycopg.connect(database_url) as conn:
        rows_9002 = conn.execute(
            """
            SELECT part, row_no, item_no, amount_eur, page, supplement,
                   replaced_amount_eur, supplement_derived
            FROM published.haushalt_amount
            WHERE plan_year = 2025 AND unit_slug = 'budgetgruppe-9002'
              AND statement = 'financial' AND kind = 'plan' AND fiscal_year = 2025
              AND (row_no >= 37 OR item_no IS NOT NULL)
            ORDER BY part, row_no, item_no NULLS FIRST
            """
        ).fetchall()
        dropped = conn.execute(
            """
            SELECT unit_slug, item_no, amount_eur
            FROM published.haushalt_dropped_item
            WHERE plan_year = 2025
            """
        ).fetchall()
    assert rows_9002 == [
        (1, 37, None, 400, None, 1, 500, "overall_attribution"),
        (1, 43, None, 280, None, 1, 380, "overall_attribution"),
        (2, 36, "7927000", 120, 399, None, None, None),
    ]
    assert dropped == [("budgetgruppe-9002", "6927000", 500)]

    api_dir = tmp_path / "api_2025"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()
        freeze_release(
            conn,
            api_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )

    ars = instance.area.ars
    dept_lens = json.loads(
        (api_dir / f"v1/budget/{ars}/plans/2025/lenses/department.json").read_text("utf-8")
    )
    by_id = {n["id"]: n for n in dept_lens["nodes"]}
    root_fin = next(
        f for f in by_id["root"]["financial"] if f["fiscal_year"] == 2025 and f["role"] == "plan"
    )
    assert (root_fin["investing_out"], root_fin["borrowing"], root_fin["repayment"]) == (
        400,
        400,
        120,
    )
    assert root_fin["replaced"]["supplement_page"] == 21
    assert "derived" not in root_fin["replaced"]

    leaf_9002 = next(
        f
        for f in by_id["budgetgruppe-9002"]["financial"]
        if f["fiscal_year"] == 2025 and f["role"] == "plan"
    )
    assert leaf_9002["borrowing"] == 400
    assert leaf_9002["repayment"] == 120
    assert leaf_9002["replaced"]["borrowing"] == 500
    assert leaf_9002["replaced"]["derived"] is True
    assert leaf_9002["replaced"]["supplement_page"] is None


@pytest.mark.system
@pytest.mark.timeout(900)
def test_archived_2025_supplementary_budget_in_postgres(
    database_url: str,
    archive: Path,
    haushalt_openapi_spec: Path,
    instance_with_corrections: Path,
    restrict_instance_plan_years: Any,
    tmp_path: Path,
) -> None:
    """M3: real archived 2025 plan + 1st supplementary budget through real PostgreSQL roles."""
    import re

    from haushalt.freeze import freeze_release
    from haushalt.instance import load_corrections
    from haushalt.load import map_reading, read_pdf
    from haushalt.structure import ResultTotals

    plan_2025_re = re.compile(r"^haushaltsplan_2025\.pdf$", re.IGNORECASE)
    supp_2025_re = re.compile(r"^1\._nachtrag.*2025\.pdf$", re.IGNORECASE)
    pdf_2025 = next(
        (p for p in sorted(archive.rglob("*.pdf")) if plan_2025_re.fullmatch(p.name)), None
    )
    pdf_supp = next(
        (p for p in sorted(archive.rglob("*.pdf")) if supp_2025_re.fullmatch(p.name)), None
    )
    assert pdf_2025 is not None, f"Missing archived 2025 budget plan under {archive}"
    assert pdf_supp is not None, f"Missing archived 1st supplementary budget 2025 under {archive}"

    db.upgrade(database_url, "head")
    instance = load_instance(instance_with_corrections)
    source = load_source(instance_with_corrections, "budget_documents")
    corrections_2025 = tuple(
        c
        for c in load_corrections(instance_with_corrections, instance=instance)
        if c.plan_year == 2025
    )

    reading_2025, sha_2025, bytes_2025 = read_pdf(pdf_2025, profile=SCHLESWIG_HOLSTEIN)
    reading_supp, sha_supp, bytes_supp = read_pdf(pdf_supp, profile=SCHLESWIG_HOLSTEIN)
    mapped_supp = map_reading(reading_supp, profile=SCHLESWIG_HOLSTEIN)
    assert len(mapped_supp.tables) == 14
    assert all(t.check_status == "exact" for t in mapped_supp.tables)

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            reading_2025,
            instance=instance,
            source=source,
            plan_year=2025,
            filename=pdf_2025.name,
            sha256=sha_2025,
            file_bytes=bytes_2025,
            fetched_at="2026-12-16T12:00:00Z",
        )
        load_reading(
            conn,
            reading_supp,
            instance=instance,
            source=source,
            plan_year=2025,
            filename=pdf_supp.name,
            sha256=sha_supp,
            file_bytes=bytes_supp,
            fetched_at="2026-12-16T12:00:00Z",
        )

    with psycopg.connect(database_url) as conn:
        res = release(
            conn,
            dc_replace(restrict_instance_plan_years(instance, {2025}), questions=()),
            out_dir=tmp_path / "rel_2025",
            released_by="system-test",
            released_at=datetime(2026, 12, 22, 12, 5, tzinfo=UTC),
            corrections=corrections_2025,
            topics=(),
        )
    assert res.released is True
    assert res.plans[0].held_back_supplements == ()
    assert len(res.plans[0].applied_supplements) == 1
    assert res.plans[0].plan_year_totals == ResultTotals(
        income=29_664_150, expenses=31_354_100, result=-2_137_350
    )

    api_dir = tmp_path / "api_2025"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()
        freeze_release(
            conn,
            api_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )

    ars = instance.area.ars
    dept_lens = json.loads(
        (api_dir / f"v1/budget/{ars}/plans/2025/lenses/department.json").read_text("utf-8")
    )
    by_id = {n["id"]: n for n in dept_lens["nodes"]}
    root_fin = next(
        f for f in by_id["root"]["financial"] if f["fiscal_year"] == 2025 and f["role"] == "plan"
    )
    assert (root_fin["investing_out"], root_fin["borrowing"], root_fin["repayment"]) == (
        4_692_200,
        4_692_200,
        1_117_710,
    )
    assert root_fin["replaced"]["supplement_page"] == 20
    assert "derived" not in root_fin["replaced"]

    u_9002 = next(
        f
        for f in by_id["budgetgruppe-9002"]["financial"]
        if f["fiscal_year"] == 2025 and f["role"] == "plan"
    )
    assert u_9002["borrowing"] == 4_692_200
    assert u_9002["repayment"] == 1_117_710
    assert u_9002["replaced"]["borrowing"] == 4_759_800
    assert u_9002["replaced"]["derived"] is True
    assert u_9002["replaced"]["supplement_page"] is None


@pytest.mark.system
@pytest.mark.timeout(30)
def test_release_persists_unit_relations_and_rejects_unmatched_instance_entry(
    database_url: str,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """DB round-trip: migration 0018 columns flow from instance.toml to published.* and frozen API; unmatched entries abort release."""
    from haushalt.freeze import freeze_release
    from haushalt.instance import InstanceConfigError

    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(tmp_path / "instance")
    base_toml = (instance_dir / "instance.toml").read_text(encoding="utf-8")
    base_instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            _build_valid_plan_reading(2026),
            instance=base_instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="c" * 64,
            file_bytes=2000,
            fetched_at="2026-12-16",
        )

    with psycopg.connect(database_url) as conn:
        leaf_units = conn.execute(
            "SELECT slug, key FROM haushalt.unit WHERE level <> 'Gesamtbudget' ORDER BY slug"
        ).fetchall()
        root_slugs = [
            row[0]
            for row in conn.execute(
                "SELECT slug FROM haushalt.unit WHERE level = 'Gesamtbudget' ORDER BY slug"
            ).fetchall()
        ]
    assert len(leaf_units) >= 2
    assert len(root_slugs) == 1
    first_slug, _first_key = str(leaf_units[0][0]), str(leaf_units[0][1])
    second_slug, second_key = str(leaf_units[1][0]), str(leaf_units[1][1])
    root_slug = str(root_slugs[0])

    # 1. Unmatched [[units.moved]] slug loaded from instance.toml aborts release naming the entry.
    (instance_dir / "instance.toml").write_text(
        base_toml
        + f'\n[[units.moved]]\nplan_year = 2026\nslug = "produktbudget-missing"\nyear = 2026\nkey = "{second_key}"\n',
        encoding="utf-8",
    )
    bad_slug_instance = load_instance(instance_dir)
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        with pytest.raises(InstanceConfigError, match="produktbudget-missing"):
            release(
                conn,
                bad_slug_instance,
                out_dir=tmp_path / "rel_bad_slug",
                released_by="system-test",
            )

    # 2. Unmatched destination key for a loaded plan year aborts release naming the key (M1).
    (instance_dir / "instance.toml").write_text(
        base_toml
        + f'\n[[units.moved]]\nplan_year = 2026\nslug = "{first_slug}"\nyear = 2026\nkey = "99999"\n',
        encoding="utf-8",
    )
    bad_key_instance = load_instance(instance_dir)
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        with pytest.raises(InstanceConfigError, match="99999"):
            release(
                conn,
                bad_key_instance,
                out_dir=tmp_path / "rel_bad_key",
                released_by="system-test",
            )

    # 3. Valid moved + building entries loaded from instance.toml persist to published.haushalt_unit
    #    and round-trip into frozen JSON, with is_whole_budget true on root and false on leaf.
    (instance_dir / "instance.toml").write_text(
        base_toml
        + f'\n[[units.moved]]\nplan_year = 2026\nslug = "{first_slug}"\nyear = 2026\nkey = "{second_key}"\n'
        + f'\n[[units.buildings]]\nfrom_plan_year = 2026\nbuilding_slug = "{first_slug}"\ntask_slug = "{second_slug}"\n',
        encoding="utf-8",
    )
    good_instance = load_instance(instance_dir)
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        res = release(
            conn,
            good_instance,
            out_dir=tmp_path / "rel_good",
            released_by="system-test",
            released_at=datetime(2026, 12, 23, 12, 0, tzinfo=UTC),
        )
    assert res.released is True

    # Verify Postgres columns directly under malenter_api.
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()
        db_units = {
            row[0]: row[1:]
            for row in conn.execute(
                "SELECT slug, is_whole_budget, moved_to_year, moved_to_key, building_for_slug "
                "FROM published.haushalt_unit WHERE release_id = %s",
                (res.release_id,),
            ).fetchall()
        }
        assert db_units[root_slug] == (True, None, None, None)
        assert db_units[first_slug] == (False, 2026, second_key, second_slug)
        assert db_units[second_slug] == (False, None, None, None)

        api_dir = tmp_path / "api_good"
        freeze_release(
            conn,
            api_dir,
            release="latest",
            spec_path=haushalt_openapi_spec,
            profile=SCHLESWIG_HOLSTEIN,
        )

    ars = good_instance.area.ars
    unit_json = json.loads(
        (api_dir / f"v1/budget/{ars}/plans/2026/units/{first_slug}.json").read_text("utf-8")
    )
    assert unit_json["unit"]["moved_to"] == {"year": 2026, "key": second_key}
    assert unit_json["unit"]["building_for"] == second_slug
    assert unit_json["unit"]["is_whole_budget"] is False
    root_json = json.loads(
        (api_dir / f"v1/budget/{ars}/plans/2026/units/{root_slug}.json").read_text("utf-8")
    )
    assert root_json["unit"]["is_whole_budget"] is True


@pytest.mark.system
@pytest.mark.timeout(30)
def test_documents_csv_jsonb_columns_parse_as_json(
    database_url: str,
    tmp_path: Path,
) -> None:
    """M1: released documents.csv serializes PostgreSQL jsonb columns as valid JSON arrays."""
    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(tmp_path / "instance")
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    reading_2025 = _build_valid_plan_reading(2025)
    reading_2025.tax_overview_unreadable.append((15, "Überschrift ohne Text"))
    reading_2025.skipped.append((92, "memo page (nachrichtlich)"))
    reading_2025.outlined.extend([584, 585])
    reading_2026 = _build_valid_plan_reading(2026)

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            reading_2025,
            instance=instance,
            source=source,
            plan_year=2025,
            filename="Haushaltsplan_2025.pdf",
            sha256="a" * 64,
            file_bytes=1000,
            fetched_at="2026-12-16",
        )
        load_reading(
            conn,
            reading_2026,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="b" * 64,
            file_bytes=2000,
            fetched_at="2026-12-16",
        )

    out_dir = tmp_path / "out"
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        res = release(
            conn,
            instance,
            out_dir=out_dir,
            released_by="system-test",
            released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        )
    assert res.released is True
    assert res.out_dir is not None

    with (res.out_dir / "documents.csv").open("r", encoding="utf-8", newline="") as fh:
        rows_by_year = {int(r["plan_year"]): r for r in csv.DictReader(fh)}

    assert set(rows_by_year) == {2025, 2026}
    assert json.loads(rows_by_year[2025]["tax_overview_unreadable"]) == [
        {"page": 15, "reason": "Überschrift ohne Text"}
    ]
    assert json.loads(rows_by_year[2025]["skipped_pages"]) == [
        {"page": 92, "reason": "memo page (nachrichtlich)"}
    ]
    assert rows_by_year[2025]["outlined_pages"] == "584 585"
    assert rows_by_year[2026]["tax_overview_unreadable"] == "[]"
    assert rows_by_year[2026]["skipped_pages"] == "[]"
    assert rows_by_year[2026]["outlined_pages"] == ""


@pytest.mark.system
@pytest.mark.timeout(60)
def test_l2_release_cli_fails_on_unfit_framework_code_and_succeeds_with_assign(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
) -> None:
    """L2: ``python -m haushalt.release`` exits 1 naming the unfit code and unit,
    and succeeds writing the repaired code when ``[[assign]]`` is present in
    ``corrections.toml`` (including on a container unit with children below it).
    """
    db.upgrade(database_url, "head")
    instance_dir = _create_test_instance(tmp_path / "inst")
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    cols = _columns("result", 2026)
    base = _scaled_base("result", cols, 1)
    u_root = Unit("Gesamtbudget", None, None, "Gesamtbudget")
    # Container unit with an unfit key ("999" -> product area "9" does not exist in SH)
    # and a leaf child below it.
    u_bad_container = Unit("Produktgruppe", "999", None, "Fehlgedruckte Gruppe")
    u_child = Unit("Produkt", "11100", "1.1.1.00", "Verwaltung")
    reading = Reading(
        pages=10,
        tables=[
            Table(
                "result",
                2026,
                u_root,
                [],
                cols,
                _rows_from_base("result", cols, base, page=1),
                pages=[1],
            ),
            Table(
                "result",
                2026,
                u_bad_container,
                [u_root],
                cols,
                _rows_from_base("result", cols, base, page=2),
                pages=[2],
            ),
            Table(
                "result",
                2026,
                u_child,
                [u_root, u_bad_container],
                cols,
                _rows_from_base("result", cols, base, page=3),
                pages=[3],
            ),
        ],
    )

    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="e" * 64,
            file_bytes=2000,
            fetched_at="2026-12-26T10:00:00Z",
        )

    # 1. Without [[assign]]: CLI exits 1 naming both the unfit code and the unit, nothing published.
    out_bad = tmp_path / "out_bad"
    run_bad = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt.release",
            "--instance",
            str(instance_dir),
            "--out",
            str(out_bad),
            "--released-by",
            "system-test",
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run_bad.returncode == 1
    assert run_bad.stdout == ""
    assert "Framework code '999' for unit 'produktgruppe-999' does not fit" in run_bad.stderr
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM published.release").fetchone() == (0,)

    # 2. With [[assign]] repairing the container unit in corrections.toml: CLI exits 0
    #    and writes the repaired framework code to published.haushalt_unit.
    (instance_dir / "corrections.toml").write_text(
        "[[assign]]\n"
        "plan_year = 2026\n"
        'slug = "produktgruppe-999"\n'
        'code = "1.1.1"\n'
        'reason = "Key 999 is a misprint for 111."\n',
        encoding="utf-8",
    )
    out_ok = tmp_path / "out_ok"
    run_ok = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt.release",
            "--instance",
            str(instance_dir),
            "--out",
            str(out_ok),
            "--released-by",
            "system-test",
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run_ok.returncode == 0, run_ok.stderr
    assert run_ok.stderr == ""
    with psycopg.connect(database_url) as conn:
        code_row = conn.execute(
            """
            SELECT code FROM published.haushalt_unit
            WHERE plan_year = 2026 AND slug = 'produktgruppe-999'
            """
        ).fetchone()
    assert code_row == ("1.1.1",)


def _create_two_year_test_instance(root: Path) -> Path:
    """Create a test instance whose source state registers ``Doppelhaushalt_2026_2027.pdf``."""
    inst_dir = _create_test_instance(root)
    state_path = inst_dir / "sources" / "budget_documents.state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["documents"].append(
        {
            "url": "https://example.invalid/finanzen/Doppelhaushalt_2026_2027.pdf",
            "title": "Doppelhaushalt 2026/2027 der Stadt Musterstadt",
            "kind": "budget_plan",
            "year": None,
            "bytes": 4096,
        }
    )
    state_path.write_text(json.dumps(state), encoding="utf-8")
    return inst_dir


@pytest.mark.system
def test_two_year_budget_loads_and_releases_both_plan_years_from_one_document(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Req 6: two plan years (2026 and 2027) of one document stand side by side
    in ``haushalt.current_load`` and in every ``published.haushalt_*`` table.
    """
    db.upgrade(database_url, "head")
    instance_dir = _create_two_year_test_instance(tmp_path / "inst_2yr")
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "budget_documents")

    cols_26 = _columns("result", 2026)
    cols_27 = _columns("result", 2027)
    base_26 = _scaled_base("result", cols_26, 1)
    base_27 = _scaled_base("result", cols_27, 2)
    u_root = Unit("Gesamtbudget", None, None, "Gesamtbudget")
    u_leaf = Unit("Produktgruppe", "111", "1.1.1", "Steuerung")
    reading = Reading(
        pages=40,
        tables=[
            Table(
                "result",
                2026,
                u_root,
                [],
                cols_26,
                _rows_from_base("result", cols_26, base_26, page=5),
                pages=[5],
            ),
            Table(
                "result",
                2026,
                u_leaf,
                [u_root],
                cols_26,
                _rows_from_base("result", cols_26, base_26, page=10),
                pages=[10],
            ),
            Table(
                "result",
                2027,
                u_root,
                [],
                cols_27,
                _rows_from_base("result", cols_27, base_27, page=25),
                pages=[25],
            ),
            Table(
                "result",
                2027,
                u_leaf,
                [u_root],
                cols_27,
                _rows_from_base("result", cols_27, base_27, page=30),
                pages=[30],
            ),
        ],
    )
    shared_sha = "d" * 64
    with psycopg.connect(database_url) as conn:
        _seed_dataset(conn)
        conn.commit()
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Doppelhaushalt_2026_2027.pdf",
            sha256=shared_sha,
            file_bytes=4096,
            fetched_at="2026-12-26T10:00:00Z",
        )
        load_reading(
            conn,
            reading,
            instance=instance,
            source=source,
            plan_year=2027,
            filename="Doppelhaushalt_2026_2027.pdf",
            sha256=shared_sha,
            file_bytes=4096,
            fetched_at="2026-12-26T10:00:00Z",
        )
        current_years = [
            int(r[0])
            for r in conn.execute(
                "SELECT plan_year FROM haushalt.current_load ORDER BY plan_year"
            ).fetchall()
        ]
    assert current_years == [2026, 2027]

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        res = release(
            conn,
            instance,
            out_dir=tmp_path / "out_2yr",
            released_by="system-test",
            released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        )
    assert res.released is True
    assert sorted(p.plan_year for p in res.plans if p.released) == [2026, 2027]
    with psycopg.connect(database_url) as conn:
        pub_docs = conn.execute(
            "SELECT plan_year, sha256 FROM published.haushalt_document ORDER BY plan_year"
        ).fetchall()
    assert pub_docs == [(2026, shared_sha), (2027, shared_sha)]
