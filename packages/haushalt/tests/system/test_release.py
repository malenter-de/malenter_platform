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
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from budget_pdf.forms import RULES
from budget_pdf.plans import Column, Reading, Row, Table, Unit
from haushalt.instance import load_instance, load_source
from haushalt.load import load_reading
from haushalt.release import (
    AMOUNTS_COLUMNS,
    DOCUMENTS_COLUMNS,
    UNITS_COLUMNS,
    release,
)
from malenter import db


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


def _build_valid_plan_reading(year: int) -> Reading:
    """Build a synthetic reading exercising exact, rounding, failed, incomplete and hold-back."""
    res_cols = _columns("result", year)
    fin_cols = _columns("financial", year)

    base_a = _scaled_base("result", res_cols, factor=10)
    base_b = _scaled_base("result", res_cols, factor=20)
    base_c = _scaled_base("result", res_cols, factor=5)
    base_total = _sum_bases(_sum_bases(base_a, base_b), base_c)

    unit_root = Unit("Gesamtbudget", None, None, "Gesamthaushalt")
    unit_a = Unit("Produktgruppe", "111", None, "Steuerung")
    unit_b = Unit("Produkt", "61100", None, "Steuern und Zuweisungen")
    unit_printed = Unit("Produkt", "21100", "2.1.1.99", "Schulen")
    unit_incomplete = Unit("Produktbudget", "880101", None, "Unvollstaendiges Produkt")
    unit_failed = Unit("Produktbudget", "990101", None, "Fehlerhaftes Produkt")

    # Root result table (exact, sum of unit_a + unit_b + unit_printed).
    t_root = Table(
        statement="result",
        year=year,
        unit=unit_root,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, base_total, page=1),
        pages=[1],
    )
    # Child A result table (exact; no printed code -> derived "1.1.1"; parent -> gesamtbudget).
    t_a_res = Table(
        statement="result",
        year=year,
        unit=unit_a,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, base_a, page=2),
        pages=[2],
    )
    # Child B result table (rounding in past-year col 4 by +1 EUR, exact in plan year col 6;
    # no printed code -> derived "6.1.1.00").
    rows_b = _rows_from_base("result", res_cols, base_b, page=3)
    rows_b[10].amounts[4] += 1
    t_b_res = Table(
        statement="result",
        year=year,
        unit=unit_b,
        parents=[],
        columns=res_cols,
        rows=rows_b,
        pages=[3],
    )
    # Child C result table (exact; printed code "2.1.1.99" must not be overwritten).
    t_c_res = Table(
        statement="result",
        year=year,
        unit=unit_printed,
        parents=[],
        columns=res_cols,
        rows=_rows_from_base("result", res_cols, base_c, page=4),
        pages=[4],
    )
    # Child B financial table (exact, allowed and released).
    t_b_fin = Table(
        statement="financial",
        year=year,
        unit=unit_b,
        parents=[],
        columns=fin_cols,
        rows=_rows_from_base("financial", fin_cols, _scaled_base("financial", fin_cols, 5), page=5),
        pages=[5],
    )
    # Financial table for unit_a (exact, held back via corrections.toml!).
    t_a_fin = Table(
        statement="financial",
        year=year,
        unit=unit_a,
        parents=[],
        columns=fin_cols,
        rows=_rows_from_base("financial", fin_cols, _scaled_base("financial", fin_cols, 3), page=6),
        pages=[6],
    )
    # Incomplete financial table (missing total row 36 -> held back by check).
    incomplete_fin = _rows_from_base(
        "financial", fin_cols, _scaled_base("financial", fin_cols, 2), page=7
    )
    del incomplete_fin[36]
    t_incomplete = Table(
        statement="financial",
        year=year,
        unit=unit_incomplete,
        parents=[unit_a],
        columns=fin_cols,
        rows=incomplete_fin,
        pages=[7],
    )
    # Failed result table (row 10 off by +999 -> held back by check; unit excluded from published).
    failed_res = _rows_from_base("result", res_cols, _scaled_base("result", res_cols, 1), page=8)
    failed_res[10].amounts[6] += 999
    t_failed = Table(
        statement="result",
        year=year,
        unit=unit_failed,
        parents=[],
        columns=res_cols,
        rows=failed_res,
        pages=[8],
    )

    return Reading(
        tables=[t_root, t_a_res, t_b_res, t_c_res, t_b_fin, t_a_fin, t_incomplete, t_failed],
        pages=8,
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
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert run.stdout == ""
    assert "MALENTER_DATABASE_URL" in run.stderr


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
    assert plan.units == 4
    assert plan.tables_released == 5
    assert len(plan.held_back_tables) == 3
    reasons = {(h.unit_slug, h.statement): h.reason for h in plan.held_back_tables}
    assert reasons[("produktgruppe-111", "financial")] == (
        "Reviewed: source page has misprinted heading"
    )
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
        assert pub_docs == [(2026, "1" * 64, 5, 3)]

        pub_units = conn.execute(
            "SELECT slug, code, parent_slug FROM published.haushalt_unit "
            "WHERE release_id = %s ORDER BY slug",
            (res.release_id,),
        ).fetchall()
        assert pub_units == [
            ("gesamtbudget", None, None),
            ("produkt-21100", "2.1.1.99", "gesamtbudget"),
            ("produkt-61100", "6.1.1.00", "gesamtbudget"),
            ("produktgruppe-111", "1.1.1", "gesamtbudget"),
        ]

        # Only the 5 allowed tables appear in published.haushalt_amount.
        published_tables = conn.execute(
            "SELECT DISTINCT unit_slug, statement, check_status "
            "FROM published.haushalt_amount WHERE release_id = %s "
            "ORDER BY unit_slug, statement",
            (res.release_id,),
        ).fetchall()
        assert published_tables == [
            ("gesamtbudget", "result", "exact"),
            ("produkt-21100", "result", "exact"),
            ("produkt-61100", "financial", "exact"),
            ("produkt-61100", "result", "rounding"),
            ("produktgruppe-111", "result", "exact"),
        ]

    # Verify files and manifest hashes on disk.
    release_dir = out_dir / "haushalt" / "2026-12-17.1"
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["release"] == "2026-12-17.1"
    assert manifest["licence"] == "CC-BY-4.0"
    manifest_files = {entry["path"]: entry for entry in manifest["files"]}
    assert set(manifest_files) == {"LICENSE.txt", "amounts.csv", "documents.csv", "units.csv"}
    for filename, entry in manifest_files.items():
        raw = (release_dir / filename).read_bytes()
        assert entry["bytes"] == len(raw)
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()

    with (release_dir / "units.csv").open("r", encoding="utf-8", newline="") as fh:
        unit_csv_rows = list(csv.reader(fh))
    assert tuple(unit_csv_rows[0]) == UNITS_COLUMNS
    assert len(unit_csv_rows) == 5  # header + 4 units

    with (release_dir / "documents.csv").open("r", encoding="utf-8", newline="") as fh:
        doc_csv_rows = list(csv.reader(fh))
    assert tuple(doc_csv_rows[0]) == DOCUMENTS_COLUMNS
    assert len(doc_csv_rows) == 2  # header + 1 document

    with (release_dir / "amounts.csv").open("r", encoding="utf-8", newline="") as fh:
        amount_csv_rows = list(csv.reader(fh))
    assert tuple(amount_csv_rows[0]) == AMOUNTS_COLUMNS
    assert len(amount_csv_rows) > 1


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
        rejected_only = release(conn, instance, out_dir=out_dir, released_at=ts1)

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
        first = release(conn, instance, out_dir=out_dir, note="First", released_at=ts1)

    assert first.released is True
    assert first.label == "2026-12-17.1"
    assert [p.plan_year for p in first.plans if p.released] == [2026]
    assert [p.plan_year for p in first.plans if not p.released] == [2025]

    first_manifest_bytes = (out_dir / "haushalt" / "2026-12-17.1" / "manifest.json").read_bytes()

    # Second release on the same day gets label 2026-12-17.2 and leaves 2026-12-17.1 untouched.
    ts2 = datetime(2026, 12, 17, 15, 0, 0, tzinfo=UTC)
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_release")
        conn.commit()
        second = release(conn, instance, out_dir=out_dir, note="Second", released_at=ts2)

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

        # Earlier release's rows remain intact alongside the new release's rows.
        first_amounts = conn.execute(
            "SELECT count(*) FROM published.haushalt_amount WHERE release_id = %s",
            (first.release_id,),
        ).fetchone()
        second_amounts = conn.execute(
            "SELECT count(*) FROM published.haushalt_amount WHERE release_id = %s",
            (second.release_id,),
        ).fetchone()
        assert first_amounts is not None and first_amounts[0] > 0
        assert second_amounts == first_amounts

    assert (
        out_dir / "haushalt" / "2026-12-17.1" / "manifest.json"
    ).read_bytes() == first_manifest_bytes
    assert (out_dir / "haushalt" / "2026-12-17.2" / "manifest.json").is_file()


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
