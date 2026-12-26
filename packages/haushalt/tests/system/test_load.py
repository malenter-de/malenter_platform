"""System tests for loading budget readings into PostgreSQL under ``malenter_loader``.

Every test uses the shared ``database_url`` fixture from
``packages/malenter/tests/conftest.py`` (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset) against a fresh PostGIS database.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql

from budget_pdf.export import amount_lines
from haushalt import load as load_mod
from haushalt.instance import DocumentNotInStateError, load_instance, load_source
from haushalt.load import budget_pdf_version, load_reading, read_pdf
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter import db


def _build_synthetic_plan_pdf(
    tmp_path: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
) -> Path:
    """Write a synthetic multi-page budget PDF exercising all loader requirements."""
    res_rows = table_rows("result", base=100)
    page1 = (
        sheet(
            "result",
            year=2026,
            units=(
                ("Budgetgruppe", "1203", "Bauen"),
                ("Produktgruppe", "551", "5.5.1", "Gruenflaechen"),
            ),
        )
        .rows(res_rows)
        .page(1)
    )

    # Detailed variant for the same unit and statement (part=2): breakdown items under row 1
    # plus an extra item below total row 26.
    s2 = sheet(
        "result",
        year=2026,
        units=(
            ("Budgetgruppe", "1203", "Bauen"),
            ("Produktgruppe", "551", "5.5.1", "Gruenflaechen"),
        ),
    )
    for number, values in res_rows.items():
        s2.row(number, f"Zeile {number}", list(values))
        if number == 1:
            part_a = [v // 2 for v in values]
            part_b = [v - a for v, a in zip(values, part_a, strict=True)]
            s2.item("4012000", "Ertrag A", list(part_a))
            s2.item("4013000", "Ertrag B", list(part_b))
        if number == 26:
            s2.item("3161000", "Kreditaufnahme", [None, None, 5000, None, None, None])
    page2 = s2.page(2)

    # Second unit sharing level + key ("Produktgruppe 551") below a different parent ("1204"),
    # in the financial statement.
    fin_rows = table_rows("financial", base=80)
    page3 = (
        sheet(
            "financial",
            year=2026,
            units=(
                ("Budgetgruppe", "1204", "Schulen"),
                ("Produktgruppe", "551", "5.5.1", "Gruenflaechen"),
            ),
        )
        .rows(fin_rows)
        .page(3)
    )

    # Incomplete financial table (missing total row 36).
    incomplete_rows = dict(table_rows("financial", base=50))
    del incomplete_rows[36]
    page4 = (
        sheet(
            "financial",
            year=2026,
            units=(("Produktbudget", "120101", "1.1.1.20", "Hauptamt"),),
        )
        .rows(incomplete_rows)
        .page(4)
    )

    return plan_pdf(tmp_path / "Haushaltsplan_2026.pdf", [page1, page2, page3, page4], "plain")


@pytest.mark.system
@pytest.mark.timeout(30)
def test_load_reading_end_to_end_under_loader_role_and_roundtrip_exact(
    database_url: str,
    tmp_path: Path,
    musterstadt_dir: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
) -> None:
    """Requirements 3-5: full load under ``SET ROLE malenter_loader``, nothing lost or invented."""
    db.upgrade(database_url, "head")
    pdf_path = _build_synthetic_plan_pdf(tmp_path, sheet, table_rows, plan_pdf)
    reading, digest, file_bytes = read_pdf(pdf_path, profile=SCHLESWIG_HOLSTEIN)
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "budget_documents")
    fetched_at = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()

        result = load_reading(
            conn,
            reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename=pdf_path.name,
            sha256=digest,
            file_bytes=file_bytes,
            fetched_at=fetched_at,
        )

    assert result.tables == len(reading.tables) == 4
    assert result.units == 5
    assert result.statuses == {
        "exact": 3,
        "rounding": 0,
        "sums_only": 0,
        "unchecked": 0,
        "failed": 0,
        "incomplete": 1,
    }

    with psycopg.connect(database_url) as conn:
        # core.area, core.source, core.document
        area_row = conn.execute(
            "SELECT id, level, ars, name FROM core.area WHERE id = %s", (result.area_id,)
        ).fetchone()
        assert area_row == (result.area_id, "municipality", "999990000000", "Musterstadt")

        source_row = conn.execute(
            "SELECT id, title, publisher, address, licence, terms FROM core.source WHERE id = %s",
            (result.source_id,),
        ).fetchone()
        assert source_row == (
            "musterstadt_budget_documents",
            "Budget documents of Musterstadt",
            "Stadt Musterstadt",
            "https://example.invalid/finanzen",
            "CC-BY-4.0",
            "Synthetic test fixture",
        )

        doc_row = conn.execute(
            """
            SELECT source_id, kind, title, official_url, filename, sha256, bytes, pages, fetched_at
            FROM core.document
            WHERE id = %s
            """,
            (result.document_id,),
        ).fetchone()
        assert doc_row == (
            "musterstadt_budget_documents",
            "budget_plan",
            "Haushaltsplan 2026 der Stadt Musterstadt",
            "https://example.invalid/finanzen/Haushaltsplan_2026.pdf",
            "Haushaltsplan_2026.pdf",
            digest,
            file_bytes,
            4,
            fetched_at,
        )

        # haushalt.load and haushalt.current_load
        load_row = conn.execute(
            """
            SELECT id, document_id, area_id, plan_year, parser, parser_version
            FROM haushalt.current_load
            WHERE document_id = %s
            """,
            (result.document_id,),
        ).fetchone()
        assert load_row == (
            result.load_id,
            result.document_id,
            result.area_id,
            2026,
            "budget_pdf",
            budget_pdf_version(),
        )

        # haushalt.unit (including parent-only rows and disambiguated slugs)
        unit_rows = conn.execute(
            """
            SELECT u.slug, u.level, u.key, u.code, u.name, p.slug AS parent_slug
            FROM haushalt.unit u
            LEFT JOIN haushalt.unit p ON p.id = u.parent_id
            WHERE u.load_id = %s
            ORDER BY u.id
            """,
            (result.load_id,),
        ).fetchall()
        units_by_slug = {row[0]: row[1:] for row in unit_rows}
        assert set(units_by_slug) == {
            "budgetgruppe-1203",
            "1203-produktgruppe-551",
            "budgetgruppe-1204",
            "1204-produktgruppe-551",
            "produktbudget-120101",
        }
        assert units_by_slug["budgetgruppe-1203"][-1] is None
        assert units_by_slug["1203-produktgruppe-551"][-1] == "budgetgruppe-1203"
        assert units_by_slug["budgetgruppe-1204"][-1] is None
        assert units_by_slug["1204-produktgruppe-551"][-1] == "budgetgruppe-1204"
        assert units_by_slug["produktbudget-120101"][-1] is None

        # haushalt.plan_table
        table_rows_db = conn.execute(
            """
            SELECT pt.id, u.slug, pt.statement, pt.part, pt.detailed, pt.pages,
                   pt.check_status, pt.check_notes
            FROM haushalt.plan_table pt
            JOIN haushalt.unit u ON u.id = pt.unit_id
            WHERE pt.load_id = %s
            ORDER BY pt.id
            """,
            (result.load_id,),
        ).fetchall()
        assert len(table_rows_db) == len(reading.tables)
        assert [(r[1], r[2], r[3], r[4], r[5], r[6]) for r in table_rows_db] == [
            ("1203-produktgruppe-551", "result", 1, False, [1], "exact"),
            ("1203-produktgruppe-551", "result", 2, True, [2], "exact"),
            ("1204-produktgruppe-551", "financial", 1, False, [3], "exact"),
            ("produktbudget-120101", "financial", 1, False, [4], "incomplete"),
        ]
        assert table_rows_db[0][7] is None
        assert table_rows_db[3][7] is not None and "row 36" in table_rows_db[3][7]

        # Requirement 4: read every line and every amount back and compare with the reader.
        expected_line_count = sum(
            len(t.rows) + sum(len(r.items) for r in t.rows.values()) + len(t.extra)
            for t in reading.tables
        )
        db_line_count_row = conn.execute(
            """
            SELECT count(*)
            FROM haushalt.line l
            JOIN haushalt.plan_table pt ON pt.id = l.table_id
            WHERE pt.load_id = %s
            """,
            (result.load_id,),
        ).fetchone()
        assert db_line_count_row == (expected_line_count,)
        assert result.lines == expected_line_count

        # Verify is_total and breakdown flags on the detailed table's lines.
        detailed_table_id = table_rows_db[1][0]
        detailed_lines = conn.execute(
            """
            SELECT row_no, item_no, breakdown, is_total
            FROM haushalt.line
            WHERE table_id = %s
            ORDER BY position
            """,
            (detailed_table_id,),
        ).fetchall()
        res_totals = SCHLESWIG_HOLSTEIN.totals("result")
        for row_no, item_no, breakdown, is_total in detailed_lines:
            if item_no is None:
                assert breakdown is None
                assert is_total is (row_no in res_totals)
            else:
                assert is_total is False
                assert breakdown is (row_no not in res_totals)

        # Compare every amount in DB against budget_pdf.export.amount_lines.
        table_index_by_id = {row[0]: idx for idx, row in enumerate(table_rows_db, start=1)}
        db_amounts = conn.execute(
            """
            SELECT l.table_id, l.row_no, l.item_no, l.breakdown,
                   a.column_no, a.kind, a.fiscal_year, a.amount_eur, l.page
            FROM haushalt.amount a
            JOIN haushalt.line l ON l.id = a.line_id
            JOIN haushalt.plan_table pt ON pt.id = l.table_id
            WHERE pt.load_id = %s
            ORDER BY pt.id, l.position, a.column_no
            """,
            (result.load_id,),
        ).fetchall()

        actual_records = [
            (
                table_index_by_id[table_id],
                row_no,
                item_no or "",
                "" if breakdown is None else ("yes" if breakdown else "no"),
                column_no,
                kind,
                fiscal_year,
                amount_eur,
                page,
            )
            for (
                table_id,
                row_no,
                item_no,
                breakdown,
                column_no,
                kind,
                fiscal_year,
                amount_eur,
                page,
            ) in db_amounts
        ]
        expected_records = [
            (
                int(str(entry["table"])),
                int(str(entry["row"])),
                str(entry["item"]),
                str(entry["breakdown"]),
                int(str(entry["column"])),
                str(entry["kind"]),
                None if entry["year"] == "" else int(str(entry["year"])),
                int(str(entry["amount"])),
                int(str(entry["page"])),
            )
            for idx, tbl in enumerate(reading.tables, start=1)
            for entry in amount_lines(idx, tbl)
        ]

        assert len(actual_records) == len(expected_records) == result.amounts
        assert actual_records == expected_records


@pytest.mark.system
@pytest.mark.timeout(30)
def test_second_load_leaves_first_untouched_and_advances_current_load(
    database_url: str,
    tmp_path: Path,
    musterstadt_dir: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
) -> None:
    """Loading the same document twice keeps both loads and points current_load at the second."""
    db.upgrade(database_url, "head")
    pdf_path = _build_synthetic_plan_pdf(tmp_path, sheet, table_rows, plan_pdf)
    reading, digest, file_bytes = read_pdf(pdf_path, profile=SCHLESWIG_HOLSTEIN)
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "budget_documents")

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()

        first = load_reading(
            conn,
            reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename=pdf_path.name,
            sha256=digest,
            file_bytes=file_bytes,
            fetched_at="2026-12-16",
        )
        second = load_reading(
            conn,
            reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename=pdf_path.name,
            sha256=digest,
            file_bytes=file_bytes,
            fetched_at="2026-12-16",
        )

    assert second.load_id > first.load_id
    assert second.area_id == first.area_id
    assert second.source_id == first.source_id
    assert second.document_id == first.document_id

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM core.area").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM core.source").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM core.document").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM haushalt.load").fetchone() == (2,)
        assert conn.execute("SELECT id FROM haushalt.current_load").fetchall() == [
            (second.load_id,)
        ]

        for load_id in (first.load_id, second.load_id):
            assert conn.execute(
                "SELECT count(*) FROM haushalt.unit WHERE load_id = %s", (load_id,)
            ).fetchone() == (first.units,)
            assert conn.execute(
                "SELECT count(*) FROM haushalt.plan_table WHERE load_id = %s", (load_id,)
            ).fetchone() == (first.tables,)
            assert conn.execute(
                """
                SELECT count(*)
                FROM haushalt.amount a
                JOIN haushalt.line l ON l.id = a.line_id
                JOIN haushalt.plan_table pt ON pt.id = l.table_id
                WHERE pt.load_id = %s
                """,
                (load_id,),
            ).fetchone() == (first.amounts,)


@pytest.mark.system
@pytest.mark.timeout(30)
def test_rolled_back_load_leaves_nothing_behind(
    database_url: str,
    tmp_path: Path,
    musterstadt_dir: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An error mid-load rolls back every insert in core.* and haushalt.*."""
    db.upgrade(database_url, "head")
    pdf_path = _build_synthetic_plan_pdf(tmp_path, sheet, table_rows, plan_pdf)
    reading, digest, file_bytes = read_pdf(pdf_path, profile=SCHLESWIG_HOLSTEIN)
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "budget_documents")

    def fail_on_amounts(*_args: Any, **_kwargs: Any) -> None:
        msg = "simulated mid-transaction failure"
        raise RuntimeError(msg)

    monkeypatch.setattr(load_mod, "_insert_amounts", fail_on_amounts)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()

        with pytest.raises(RuntimeError, match="simulated mid-transaction failure"):
            load_reading(
                conn,
                reading,
                instance=instance,
                source=source,
                plan_year=2026,
                filename=pdf_path.name,
                sha256=digest,
                file_bytes=file_bytes,
                fetched_at="2026-12-16",
            )

        # Also verify unknown file raises before writing anything.
        with pytest.raises(DocumentNotInStateError, match=r"unknown\.pdf"):
            load_reading(
                conn,
                reading,
                instance=instance,
                source=source,
                plan_year=2026,
                filename="unknown.pdf",
                sha256=digest,
                file_bytes=file_bytes,
                fetched_at="2026-12-16",
            )

    with psycopg.connect(database_url) as conn:
        for schema, table in (
            ("core", "area"),
            ("core", "source"),
            ("core", "document"),
            ("haushalt", "load"),
            ("haushalt", "unit"),
            ("haushalt", "plan_table"),
            ("haushalt", "line"),
            ("haushalt", "amount"),
        ):
            count_row = conn.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, table))
            ).fetchone()
            assert count_row == (0,), f"{schema}.{table} must be empty after rolled-back load"


@pytest.mark.system
@pytest.mark.timeout(30)
def test_load_updates_core_source_when_source_declaration_changes(
    database_url: str,
    tmp_path: Path,
    musterstadt_dir: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
) -> None:
    """Updating a source's declared metadata updates ``core.source`` on the next load."""
    from dataclasses import replace

    db.upgrade(database_url, "head")
    pdf_path = _build_synthetic_plan_pdf(tmp_path, sheet, table_rows, plan_pdf)
    reading, digest, file_bytes = read_pdf(pdf_path, profile=SCHLESWIG_HOLSTEIN)
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "budget_documents")
    updated_source = replace(
        source,
        title="Revised budget documents of Musterstadt",
        publisher="Gemeinde Musterstadt — Kämmerei",
        address="https://example.invalid/finanzen/neu",
        licence="CC0-1.0",
        terms="Updated terms",
    )

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        load_reading(
            conn,
            reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename=pdf_path.name,
            sha256=digest,
            file_bytes=file_bytes,
            fetched_at="2026-12-16",
        )
        load_reading(
            conn,
            reading,
            instance=instance,
            source=updated_source,
            plan_year=2026,
            filename=pdf_path.name,
            sha256=digest,
            file_bytes=file_bytes,
            fetched_at="2026-12-17",
        )

    with psycopg.connect(database_url) as conn:
        source_row = conn.execute(
            "SELECT id, title, publisher, address, licence, terms FROM core.source WHERE id = %s",
            (source.id,),
        ).fetchone()
        assert source_row == (
            source.id,
            updated_source.title,
            updated_source.publisher,
            updated_source.address,
            updated_source.licence,
            updated_source.terms,
        )


@pytest.mark.system
@pytest.mark.timeout(30)
def test_load_supplementary_budget_requires_base_plan_and_stores_supplement_columns(
    database_url: str,
    tmp_path: Path,
    musterstadt_dir: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
) -> None:
    """Requirement 2: supplement load refuses without base plan, stores own rows with amends_load_id."""
    from dataclasses import replace
    from datetime import date

    from haushalt.instance import StateDocument
    from haushaltsrecht.forms import RULES
    from malenter.reading import Column, Reading, Row, Table, Unit

    db.upgrade(database_url, "head")
    instance = load_instance(musterstadt_dir)
    base_source = load_source(musterstadt_dir, "budget_documents")
    supp_doc = StateDocument(
        url="https://example.invalid/finanzen/Nachtrag_1_2026.pdf",
        title="",
        kind="supplementary_budget",
        year=2026,
        bytes=999,
        source_date=date(2026, 12, 2),
    )
    source = replace(base_source, documents=(*base_source.documents, supp_doc))

    # Build a synthetic supplementary reading (four-column form, supplement=1).
    supp_cols = [
        Column(4, "plan", 2026, 200.0, part="previous"),
        Column(5, "plan", 2026, 260.0, part="more"),
        Column(6, "plan", 2026, 320.0, part="less"),
        Column(7, "plan", 2026, 380.0, part="new"),
    ]
    supp_rows: dict[int, Row] = {}
    rules = [r for r in RULES["result"] if not r.optional]
    total_nos = {r.total for r in rules}
    for rn in range(1, 27):
        if rn not in total_nos:
            prev = 100 if rn == 1 else 0
            new = 150 if rn == 1 else 0
            amts = {4: prev, 7: new}
            if new > prev:
                amts[5] = new - prev
            supp_rows[rn] = Row(number=rn, page=5, groups=[], words=[f"Zeile {rn}"], amounts=amts)
    for rule in rules:
        prev = sum(supp_rows[n].amounts[4] for n in rule.plus) - sum(
            supp_rows[n].amounts[4] for n in rule.minus
        )
        new = sum(supp_rows[n].amounts[7] for n in rule.plus) - sum(
            supp_rows[n].amounts[7] for n in rule.minus
        )
        amts = {4: prev, 7: new}
        if new > prev:
            amts[5] = new - prev
        elif new < prev:
            amts[6] = prev - new
        supp_rows[rule.total] = Row(
            number=rule.total, page=5, groups=[], words=[f"Summe {rule.total}"], amounts=amts
        )

    supp_reading = Reading(
        tables=[
            Table(
                statement="result",
                year=2026,
                unit=Unit("Produkt", "11120", None, "Hauptamt"),
                parents=[],
                columns=supp_cols,
                rows=dict(sorted(supp_rows.items())),
                pages=[5],
                supplement=1,
            )
        ],
        pages=10,
    )

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()

        # Before the base plan is loaded, loading a supplement must fail clearly.
        with pytest.raises(load_mod.LoadError, match="not loaded yet"):
            load_reading(
                conn,
                supp_reading,
                instance=instance,
                source=source,
                plan_year=2026,
                filename="Nachtrag_1_2026.pdf",
                sha256="b" * 64,
                file_bytes=999,
                fetched_at="2026-12-16",
            )

        # Load the base plan 2026 first.
        pdf_path = _build_synthetic_plan_pdf(tmp_path, sheet, table_rows, plan_pdf)
        plan_reading, plan_digest, plan_bytes = read_pdf(pdf_path, profile=SCHLESWIG_HOLSTEIN)
        plan_res = load_reading(
            conn,
            plan_reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename=pdf_path.name,
            sha256=plan_digest,
            file_bytes=plan_bytes,
            fetched_at="2026-12-16",
        )
        plan_amount_count_before = conn.execute(
            """
            SELECT count(*)
            FROM haushalt.amount a
            JOIN haushalt.line l ON l.id = a.line_id
            JOIN haushalt.plan_table pt ON pt.id = l.table_id
            WHERE pt.load_id = %s
            """,
            (plan_res.load_id,),
        ).fetchone()

        # Now load the 1st supplementary budget 2026.
        supp_res = load_reading(
            conn,
            supp_reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Nachtrag_1_2026.pdf",
            sha256="b" * 64,
            file_bytes=999,
            fetched_at="2026-12-16",
        )
        assert supp_res.supplement == 1
        assert supp_res.amends_load_id == plan_res.load_id

        # Base plan load is untouched.
        plan_amount_count_after = conn.execute(
            """
            SELECT count(*)
            FROM haushalt.amount a
            JOIN haushalt.line l ON l.id = a.line_id
            JOIN haushalt.plan_table pt ON pt.id = l.table_id
            WHERE pt.load_id = %s
            """,
            (plan_res.load_id,),
        ).fetchone()
        assert plan_amount_count_after == plan_amount_count_before

        # Supplement load metadata, document source_date/title, and supplement_part are persisted.
        load_row = conn.execute(
            "SELECT supplement, amends_load_id FROM haushalt.current_load WHERE id = %s",
            (supp_res.load_id,),
        ).fetchone()
        assert load_row == (1, plan_res.load_id)

        doc_row = conn.execute(
            "SELECT title, source_date FROM core.document WHERE id = %s",
            (supp_res.document_id,),
        ).fetchone()
        assert doc_row == ("1. Nachtragshaushalt 2026", date(2026, 12, 2))

        parts = {
            row[0]
            for row in conn.execute(
                """
                SELECT DISTINCT a.supplement_part
                FROM haushalt.amount a
                JOIN haushalt.line l ON l.id = a.line_id
                JOIN haushalt.plan_table pt ON pt.id = l.table_id
                WHERE pt.load_id = %s
                """,
                (supp_res.load_id,),
            ).fetchall()
        }
        assert parts == {"previous", "more", "new"}
