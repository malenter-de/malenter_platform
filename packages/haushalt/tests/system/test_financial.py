"""System tests for lens ``financial`` and ``financial_kinds`` on PostgreSQL.

Uses the shared ``database_url`` fixture (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset), migrates to ``head``, seeds
``published.*`` rows with full financial plans (including a commitment column
in printed position and a general-finance unit with borrowing/repayment rows
37 to 43), and verifies ``get_lens`` and ``freeze_release`` under
``SET ROLE malenter_api``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest

from budget_pdf.forms import RULES
from haushalt.answers import (
    AmountRow,
    DocumentRow,
    PublishedRelease,
    ReleaseRow,
    UnitRow,
    column_role,
    get_lens,
)
from haushalt.freeze import freeze_release, load_contract_validator
from malenter import db

pytestmark = pytest.mark.system

_FIN_COLS: tuple[tuple[int, str, int | None], ...] = (
    (4, "result", 2024),
    (5, "plan", 2025),
    (6, "plan", 2026),
    (7, "commitment", None),
    (8, "plan", 2027),
)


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
        from haushalt.income import compute_income_checks
        from haushalt.release import _insert_income_checks

        checks = sample.income_checks or compute_income_checks(sample)
        _insert_income_checks(cur, release_id=rel.release_id, checks=checks)


def _build_db_financial_release() -> PublishedRelease:
    ars = "999990000000"
    sha = "d" * 64
    units = (
        UnitRow(2026, "budgetgruppe-100", "Budgetgruppe", "100", None, "Verwaltung", None),
        UnitRow(
            2026,
            "produktbudget-11110",
            "Produktbudget",
            "11110",
            "1.1.1.10",
            "Steuerung",
            "budgetgruppe-100",
        ),
        UnitRow(2026, "produktbudget-21101", "Produktbudget", "21101", "2.1.1.01", "Schulen", None),
        UnitRow(
            2026,
            "produktbudget-61100",
            "Produktbudget",
            "61100",
            "6.1.1.00",
            "Allgemeine Finanzwirtschaft",
            None,
        ),
    )

    amounts: list[AmountRow] = []
    # Minimal result tables on all three leaves.
    for slug, inc, exp in (
        ("produktbudget-11110", 300, 200),
        ("produktbudget-21101", 100, 400),
        ("produktbudget-61100", 1000, 300),
    ):
        for pos, (row_no, is_total, label, val) in enumerate(
            (
                (1, False, "Steuern", inc),
                (10, True, "Summe Ertraege", inc),
                (11, False, "Personal", exp),
                (18, True, "Summe Aufwendungen", exp),
                (26, True, "Jahresergebnis", inc - exp),
            ),
            start=1,
        ):
            for col_no, kind, fy in (
                (4, "result", 2024),
                (5, "plan", 2025),
                (6, "plan", 2026),
                (8, "plan", 2027),
            ):
                amounts.append(
                    AmountRow(
                        ars=ars,
                        plan_year=2026,
                        statement="result",
                        unit_slug=slug,
                        part=1,
                        position=pos,
                        row_no=row_no,
                        item_no=None,
                        breakdown=None,
                        is_total=is_total,
                        account_groups=(),
                        label=label,
                        column_no=col_no,
                        kind=kind,
                        fiscal_year=fy,
                        amount_eur=val,
                        check_status="exact",
                        document_sha256=sha,
                        page=1,
                    )
                )

    # Full exact financial tables on 11110 (no financing) and 61100 (with financing 37..43).
    # Unit 21101 intentionally has no financial plan.
    for slug, base, include_financing in (
        ("produktbudget-11110", 10, False),
        ("produktbudget-61100", 50, True),
    ):
        active_rules = tuple(r for r in RULES["financial"] if not r.optional or include_financing)
        total_rows = {r.total for r in active_rules}
        max_row = 43 if include_financing else 36

        values: dict[int, dict[int, int | None]] = {}
        for row_no in range(1, max_row + 1):
            if row_no in total_rows:
                continue
            values[row_no] = {}
            for col_no, col_kind, _fy in _FIN_COLS:
                if col_kind == "commitment":
                    values[row_no][col_no] = (base * row_no) if 27 <= row_no <= 33 else None
                else:
                    values[row_no][col_no] = base * row_no + col_no

        for rule in active_rules:
            values[rule.total] = {}
            for col_no, col_kind, _fy in _FIN_COLS:
                if col_kind == "commitment" and not any(
                    values[n][col_no] is not None for n in rule.terms
                ):
                    values[rule.total][col_no] = None
                    continue
                plus_sum = sum(values[n][col_no] or 0 for n in rule.plus)
                minus_sum = sum(values[n][col_no] or 0 for n in rule.minus)
                values[rule.total][col_no] = plus_sum - minus_sum

        for pos, row_no in enumerate(sorted(values), start=1):
            for col_no, col_kind, fy in _FIN_COLS:
                amt = values[row_no][col_no]
                if amt is None:
                    continue
                amounts.append(
                    AmountRow(
                        ars=ars,
                        plan_year=2026,
                        statement="financial",
                        unit_slug=slug,
                        part=1,
                        position=pos,
                        row_no=row_no,
                        item_no=None,
                        breakdown=None,
                        is_total=row_no in total_rows,
                        account_groups=(),
                        label=f"Finanzzeile {row_no}",
                        column_no=col_no,
                        kind=col_kind,
                        fiscal_year=fy,
                        amount_eur=amt,
                        check_status="exact",
                        document_sha256=sha,
                        page=2,
                    )
                )

    return PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-17.4",
            released_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
            note="Financial lens DB test release",
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Haushaltsplan 2026",
                official_url="https://example.invalid/plan_2026.pdf",
                sha256=sha,
                pages=10,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=5,
                held_back=0,
            ),
        ),
        units=units,
        amounts=tuple(amounts),
    )


def _assert_exact_financial_identity(
    nodes: list[dict[str, Any]],
    sample: PublishedRelease,
    plan_year: int = 2026,
) -> None:
    row43_by_unit: dict[str, dict[tuple[int | None, str], int]] = {}
    for amt in sample.amounts:
        if (
            amt.plan_year == plan_year
            and amt.statement == "financial"
            and amt.part == 1
            and amt.item_no is None
            and amt.row_no == 43
        ):
            col_key = (amt.fiscal_year, column_role(amt.kind, amt.fiscal_year, plan_year))
            row43_by_unit.setdefault(amt.unit_slug, {})[col_key] = amt.amount_eur

    children_by_id: dict[str, list[str]] = {}
    nodes_by_id = {node["id"]: node for node in nodes}
    for node in nodes:
        if node["parent"] is not None:
            children_by_id.setdefault(node["parent"], []).append(node["id"])

    def _descendant_unit_slugs(node_id: str) -> list[str]:
        node = nodes_by_id[node_id]
        unit = node["unit"]
        slug = unit["slug"] if node["kind"] == "unit" and unit is not None else None
        kids = [s for cid in children_by_id.get(node_id, ()) for s in _descendant_unit_slugs(cid)]
        return [slug] if slug is not None and not kids else kids

    for node in nodes:
        assert "financial" in node
        assert "financial_kinds" in node
        financial = node["financial"]
        fin_kinds = node["financial_kinds"]
        if not financial:
            assert fin_kinds == []
            continue
        assert fin_kinds
        by_row = {k["row"]: k for k in fin_kinds}
        unit = node["unit"]
        slug = unit["slug"] if node["kind"] == "unit" and unit is not None else None
        slugs = [slug] if slug is not None else _descendant_unit_slugs(node["id"])
        for col_idx, fig in enumerate(financial):
            col_key = (fig["fiscal_year"], fig["role"])
            for field, feeds in (
                ("operating_in", 9),
                ("operating_out", 16),
                ("investing_in", 26),
                ("investing_out", 34),
            ):
                if fig[field] is not None:
                    assert (
                        sum(
                            k["amounts"][col_idx]
                            for k in fin_kinds
                            if k["feeds"] == feeds and k["amounts"][col_idx] is not None
                        )
                        == fig[field]
                    )
            for field, feeds_set in (
                ("operating", {9, 16}),
                ("investing", {26, 34}),
                ("balance", {9, 16, 26, 34}),
            ):
                if fig[field] is not None:
                    assert (
                        sum(
                            k["sign"] * k["amounts"][col_idx]
                            for k in fin_kinds
                            if k["feeds"] in feeds_set and k["amounts"][col_idx] is not None
                        )
                        == fig[field]
                    )
            printed_43 = [
                row43_by_unit[s][col_key]
                for s in slugs
                if s in row43_by_unit and col_key in row43_by_unit[s]
            ]
            if printed_43:
                assert sum(
                    k["sign"] * k["amounts"][col_idx]
                    for k in fin_kinds
                    if k["feeds"] == 43 and k["amounts"][col_idx] is not None
                ) == sum(printed_43)
            assert fig["borrowing"] == (by_row[37]["amounts"][col_idx] if 37 in by_row else None)
            assert fig["repayment"] == (by_row[40]["amounts"][col_idx] if 40 in by_row else None)


@pytest.mark.timeout(30)
def test_lens_answers_carry_financial_and_validate_under_malenter_api(
    database_url: str,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """``get_lens`` and ``freeze_release`` serve ``financial`` and ``financial_kinds`` under ``malenter_api``."""
    sample = _build_db_financial_release()
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        _seed_published_release(conn, sample)

    ars = sample.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)
    expected_cols = [
        (2024, "actual"),
        (2025, "previous_plan"),
        (2026, "plan"),
        (None, "commitment"),
        (2027, "planning"),
    ]

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_api")
        conn.commit()

        for lens in ("task", "department"):
            tree = get_lens(conn, ars, 2026, lens)
            assert tree == get_lens(sample, ars, 2026, lens)
            validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/{lens}", tree)
            _assert_exact_financial_identity(tree["nodes"], sample)

        task_by_id = {n["id"]: n for n in get_lens(conn, ars, 2026, "task")["nodes"]}
        assert [(f["fiscal_year"], f["role"]) for f in task_by_id["root"]["financial"]] == (
            expected_cols
        )
        assert task_by_id["area-2"]["financial"] == []
        assert task_by_id["area-2"]["financial_kinds"] == []
        assert task_by_id["area-1"]["financial"][2]["borrowing"] is None
        assert task_by_id["area-1"]["financial"][2]["repayment"] is None
        assert task_by_id["area-6"]["financial"][2]["borrowing"] == 50 * 37 + 6
        assert task_by_id["area-6"]["financial"][2]["repayment"] == 50 * 40 + 6
        assert task_by_id["root"]["financial"][2]["borrowing"] == 50 * 37 + 6
        assert task_by_id["root"]["financial"][2]["repayment"] == 50 * 40 + 6

        out_dir = tmp_path / "frozen_api"
        freeze_release(conn, out_dir, release="latest", spec_path=haushalt_openapi_spec)

        for lens in ("task", "department"):
            lens_path = out_dir / f"v1/budget/{ars}/plans/2026/lenses/{lens}.json"
            parsed = json.loads(lens_path.read_text(encoding="utf-8"))
            validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/{lens}", parsed)
            _assert_exact_financial_identity(parsed["nodes"], sample)


# Pinned general-finance borrowing (row 37 / account group 692) and repayment
# (row 40 / account group 792) in the plan year across archived yearly plans:
# (year, filename, page_range, finance_slug, sibling_slug, source_page, borrowing, repayment).
# - 2021 (p. 305) and 2023 (p. 373) print rows 37..43 explicitly.
# - 2024 (p. 317), 2025 (p. 399, part=2) and 2026 (p. 596, part=2) omit rows 37..43
#   and list financing accounts directly below row 36; repayment sums all 792xxxx
#   accounts (2026: 7922000 [700] + 7926000 [118,800] + 7927000 [1,515,200] = 1,634,700,
#   matching overall Finanzplan 2026 p. 101 row 40).
_ARCHIVED_FINANCING_PINS: tuple[tuple[int, str, range, str, str, int, int, int], ...] = (
    (
        2021,
        "Haushaltsplan_2021.pdf",
        range(298, 306),
        "produktgruppe-612",
        "produktgruppe-611",
        305,
        8_893_750,
        1_100_000,
    ),
    (
        2023,
        "Haushaltsplan_2023.pdf",
        range(367, 374),
        "produkt-61200",
        "produkt-61100",
        373,
        3_276_400,
        1_113_800,
    ),
    (
        2024,
        "Haushaltsplan_2024.pdf",
        range(308, 318),
        "produktbudget-900201",
        "produktbudget-900101",
        317,
        3_588_400,
        1_499_500,
    ),
    (
        2025,
        "Haushaltsplan_2025.pdf",
        range(389, 400),
        "budgetgruppe-9002",
        "budgetgruppe-9001",
        399,
        4_759_800,
        1_117_710,
    ),
    (
        2026,
        "Haushaltsplan_2026.pdf",
        range(586, 597),
        "produktbudget-900201",
        "produktbudget-900101",
        596,
        14_084_100,
        1_634_700,
    ),
)


@pytest.mark.timeout(120)
def test_archived_plans_carry_borrowing_and_repayment_in_answers(
    archive: Path,
    haushalt_openapi_spec: Path,
) -> None:
    """Archived general-finance plans (2021, 2023-2026) populate borrowing and repayment in answers."""
    from budget_pdf.plans import read_tables
    from budget_pdf.text import read_pages
    from haushalt.load import map_reading

    ars = "999990000000"
    sha = "a" * 64
    validator = load_contract_validator(haushalt_openapi_spec)
    folder = archive / "Finanzen"

    for (
        year,
        filename,
        page_range,
        finance_slug,
        sibling_slug,
        source_page,
        want_borrowing,
        want_repayment,
    ) in _ARCHIVED_FINANCING_PINS:
        reading = read_tables(read_pages(folder / filename, numbers=page_range))
        mapped = map_reading(reading)
        assert mapped.status_counts["failed"] == 0, year
        assert mapped.status_counts["incomplete"] == 0, year

        unit_rows = tuple(
            UnitRow(
                plan_year=year,
                slug=u.slug,
                level=u.level,
                key=u.key,
                code=u.code,
                name=u.name,
                parent_slug=None if u.parent_index is None else mapped.units[u.parent_index].slug,
            )
            for u in mapped.units
        )
        amount_rows = tuple(
            AmountRow(
                ars=ars,
                plan_year=year,
                statement=tbl.statement,
                unit_slug=mapped.units[tbl.unit_index].slug,
                part=tbl.part,
                position=ln.position,
                row_no=ln.row_no,
                item_no=ln.item_no,
                breakdown=ln.breakdown,
                is_total=ln.is_total,
                account_groups=ln.account_groups,
                label=ln.label,
                column_no=a.column_no,
                kind=a.kind,
                fiscal_year=a.fiscal_year,
                amount_eur=a.amount_eur,
                check_status=tbl.check_status,
                document_sha256=sha,
                page=ln.page,
            )
            for tbl in mapped.tables
            for ln in tbl.lines
            for a in ln.amounts
        )
        assert any(
            row.unit_slug == finance_slug
            and row.statement == "financial"
            and row.page == source_page
            for row in amount_rows
        ), (year, finance_slug, source_page)

        rel = PublishedRelease(
            release=ReleaseRow(
                release_id=1,
                dataset_id="haushalt",
                label="2026-12-18.1",
                released_at=datetime(2026, 12, 18, 9, 0, tzinfo=UTC),
                licence="CC-BY-4.0",
                ars=ars,
                area_name="Musterstadt",
            ),
            documents=(
                DocumentRow(
                    plan_year=year,
                    kind="budget_plan",
                    title=f"Haushaltsplan {year}",
                    official_url=f"https://example.invalid/{filename}",
                    sha256=sha,
                    pages=len(page_range),
                    fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                    tables=len(mapped.tables),
                    held_back=0,
                ),
            ),
            units=unit_rows,
            amounts=amount_rows,
        )

        for lens in ("department", "task"):
            tree = get_lens(rel, ars, year, lens)
            validator.validate("getLens", f"/v1/budget/{ars}/plans/{year}/lenses/{lens}", tree)
            by_id = {node["id"]: node for node in tree["nodes"]}
            assert "root" in by_id
            if lens == "department":
                assert finance_slug in by_id
                assert sibling_slug in by_id

            target_nodes = ("root", finance_slug) if finance_slug in by_id else ("root",)
            for node_id in target_nodes:
                fin = by_id[node_id]["financial"]
                col_idx, fig = next(
                    (idx, entry)
                    for idx, entry in enumerate(fin)
                    if entry["fiscal_year"] == year and entry["role"] == "plan"
                )
                assert fig["borrowing"] == want_borrowing, (year, lens, node_id)
                assert fig["repayment"] == want_repayment, (year, lens, node_id)

                kinds_by_row = {k["row"]: k for k in by_id[node_id]["financial_kinds"]}
                assert kinds_by_row[37]["amounts"][col_idx] == want_borrowing
                assert kinds_by_row[40]["amounts"][col_idx] == want_repayment

            if sibling_slug in by_id:
                for col in by_id[sibling_slug]["financial"]:
                    assert col["borrowing"] is None, (year, lens, sibling_slug)
                    assert col["repayment"] is None, (year, lens, sibling_slug)
