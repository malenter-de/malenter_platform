"""Shared fixtures for ``haushalt`` unit, integration and system tests.

Reuses the database fixture from ``packages/malenter/tests/conftest.py`` and the
synthetic budget PDF builders from ``packages/budget_pdf/tests/conftest.py``
directly without copying their implementations.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Callable, Collection
from dataclasses import replace as dc_replace
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    import psycopg

from haushalt.answers import (
    AmountRow,
    DocumentRow,
    HeldBackRow,
    PublishedRelease,
    ReleaseRow,
    UnitRow,
)
from haushalt.instance import InstanceConfig, UnitsConfig
from haushalt.load import MappedReading, MappedTable, MappedUnit

PACKAGES_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = PACKAGES_DIR.parent
MUSTERSTADT_DIR = Path(__file__).resolve().parent / "fixtures" / "musterstadt"
HAUSHALT_OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "haushalt.openapi.yaml"


def _load_sibling_conftest(package: str) -> ModuleType:
    path = PACKAGES_DIR / package / "tests" / "conftest.py"
    name = f"_shared_{package}_conftest"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"Could not load shared test module from {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_malenter_conftest = _load_sibling_conftest("malenter")
_budget_pdf_conftest = _load_sibling_conftest("budget_pdf")

# Re-export the shared PostgreSQL database & sandbox-worker fixtures from packages/malenter/tests/conftest.py.
database_url = _malenter_conftest.database_url
cli_database_env = _malenter_conftest.cli_database_env
sandbox_worker_if_no_bwrap = _malenter_conftest.sandbox_worker_if_no_bwrap
sandbox_worker_without_bwrap = _malenter_conftest.sandbox_worker_without_bwrap

# Re-export the synthetic PDF builder fixtures and helpers from packages/budget_pdf/tests/conftest.py.
Sheet = _budget_pdf_conftest.Sheet
complete = _budget_pdf_conftest.complete
sheet_pdf = _budget_pdf_conftest.sheet_pdf
sheet = _budget_pdf_conftest.sheet
table_rows = _budget_pdf_conftest.table_rows
plan_pdf = _budget_pdf_conftest.plan_pdf
archive = _budget_pdf_conftest.archive


def _restrict_instance_plan_years(
    instance: InstanceConfig, plan_years: Collection[int]
) -> InstanceConfig:
    """Return a copy of ``instance`` restricted to unit relations active in ``plan_years``.

    Test-only helper for archive tests evaluating a subset of plan years against
    the full checked-in ``instance.toml``.
    """
    year_set = set(plan_years)
    return dc_replace(
        instance,
        units=UnitsConfig(
            moved=tuple(m for m in instance.units.moved if m.plan_year in year_set),
            buildings=tuple(
                b
                for b in instance.units.buildings
                if any(
                    b.from_plan_year <= y and (b.to_plan_year is None or y <= b.to_plan_year)
                    for y in year_set
                )
            ),
        ),
    )


@pytest.fixture
def restrict_instance_plan_years() -> Callable[[InstanceConfig, Collection[int]], InstanceConfig]:
    """Return a helper restricting an ``InstanceConfig`` to unit relations active in given years."""
    return _restrict_instance_plan_years


def _seed_published_release(conn: psycopg.Connection[Any], sample: PublishedRelease) -> None:
    """Insert ``core.dataset``, ``core.release`` and ``published.*`` rows for ``sample``.

    Shared by PostgreSQL system tests that seed published tables directly before
    exercising ``haushalt.answers`` and ``haushalt.freeze`` under ``malenter_api``:
    populates ``published.haushalt_income_check`` and the ``published.haushalt_topic_release``
    marker (with ``topic_count = len(sample.topics)``) so ``freeze_release`` sees a
    current release schema.
    """
    from haushalt.income import compute_income_checks
    from haushalt.release import (
        _insert_flow_checks,
        _insert_income_checks,
        _insert_investment_checks,
        _insert_published_topics,
        _insert_result_checks,
    )
    from haushalt.series import (
        compute_flow_checks,
        compute_investment_checks,
        compute_result_checks,
    )
    from haushalt.topics import question_slot_from_published_row, topic_config_from_published_row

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
                 tables, held_back, tax_overview_unreadable, skipped_pages, outlined_pages,
                 source_lines)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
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
                    json.dumps(list(doc.tax_overview_unreadable), ensure_ascii=False),
                    json.dumps(list(doc.skipped_pages), ensure_ascii=False),
                    list(doc.outlined_pages),
                    doc.source_lines,
                )
                for doc in sample.documents
            ],
        )
        held_back_rows = [
            (
                rel.release_id,
                doc.plan_year,
                doc.sha256,
                held.unit_slug,
                held.level,
                held.key,
                held.unit_name,
                held.statement,
                held.part,
                held.reason,
                held.note_en,
            )
            for doc in sample.documents
            for held in doc.held_back_tables
        ]
        if held_back_rows:
            cur.executemany(
                """
                INSERT INTO published.haushalt_held_back
                    (release_id, plan_year, sha256, unit_slug, level, key, unit_name, statement,
                     part, reason, note_en)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                held_back_rows,
            )
        correction_rows = [
            (
                rel.release_id,
                doc.plan_year,
                doc.sha256,
                pos,
                corr.kind,
                corr.unit_slug,
                corr.unit_level,
                corr.unit_key,
                corr.unit_name,
                corr.statement,
                corr.part,
                corr.page,
                corr.printed_level,
                corr.printed_key,
                corr.printed_name,
                corr.row_no,
                corr.item_no,
                corr.label,
                corr.column_no,
                corr.fiscal_year,
                corr.column_kind,
                corr.printed_eur,
                corr.corrected_eur,
                corr.note,
                corr.note_en,
                corr.unit_is_whole_budget,
                corr.printed_code,
                corr.printed_unit_slug,
                corr.group_id,
                corr.group_title,
                corr.group_title_en,
                corr.group_reason,
                corr.group_reason_en,
                list(corr.printed_pages) if corr.printed_pages else None,
                list(corr.evidence_pages) if corr.evidence_pages else None,
                corr.printed_source,
                json.dumps(list(corr.printed_totals), ensure_ascii=False)
                if corr.printed_totals
                else None,
            )
            for doc in sample.documents
            for pos, corr in enumerate(doc.corrections, start=1)
        ]
        if correction_rows:
            cur.executemany(
                """
                INSERT INTO published.haushalt_correction (
                    release_id, plan_year, sha256, position, kind,
                    unit_slug, unit_level, unit_key, unit_name,
                    statement, part, page,
                    printed_level, printed_key, printed_name,
                    row_no, item_no, label, column_no, fiscal_year, column_kind,
                    printed_eur, corrected_eur, note, note_en,
                    unit_is_whole_budget, printed_code, printed_unit_slug,
                    group_id, group_title, group_title_en, group_reason, group_reason_en,
                    printed_pages, evidence_pages, printed_source, printed_totals
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s::jsonb
                )
                """,
                correction_rows,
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

        def _seed_item_fields(amt: AmountRow) -> tuple[str | None, str | None, str | None]:
            if amt.item_kind is not None:
                return amt.item_kind, amt.account, amt.product
            if amt.item_no is not None:
                kind, acct, prod = sample.profile.classify_item_no(amt.item_no)
                return kind, acct, amt.product if amt.product is not None else prod
            return None, None, amt.product

        cur.executemany(
            """
            INSERT INTO published.haushalt_amount
                (release_id, ars, plan_year, statement, unit_slug, part, position, row_no,
                 item_no, breakdown, is_total, account_groups, label, column_no, kind,
                 fiscal_year, amount_eur, check_status, document_sha256, page,
                 item_kind, account, product, source_line, replaced_source_line)
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )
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
                    *_seed_item_fields(amt),
                    amt.source_line,
                    amt.replaced_source_line,
                )
                for amt in sample.amounts
            ],
        )
        checks = sample.income_checks or compute_income_checks(sample)
        _insert_income_checks(cur, release_id=rel.release_id, checks=checks)
        flow_checks = sample.flow_checks or compute_flow_checks(sample)
        _insert_flow_checks(cur, release_id=rel.release_id, checks=flow_checks)
        inv_checks = sample.investment_checks or compute_investment_checks(sample)
        _insert_investment_checks(cur, release_id=rel.release_id, checks=inv_checks)
        res_checks = sample.result_checks or compute_result_checks(sample)
        _insert_result_checks(cur, release_id=rel.release_id, checks=res_checks)
        from haushalt.answers import compute_lens_unit_checks
        from haushalt.caveats import compute_caveat_checks
        from haushalt.release import (
            _insert_accounts_column_checks,
            _insert_cash_checks,
            _insert_caveat_checks,
            _insert_lens_unit_checks,
            _insert_published_schedules,
            _insert_supplement_checks,
        )
        from haushalt.schedules import ReconciledSchedules, reconcile_schedules
        from haushalt.statement_checks import compute_accounts_column_checks, compute_cash_checks
        from haushalt.supplements_api import compute_supplement_checks

        acc_col_checks = sample.accounts_column_checks or compute_accounts_column_checks(
            documents=sample.documents, amounts=sample.amounts
        )
        _insert_accounts_column_checks(
            cur, release_id=rel.release_id, ars=rel.ars, checks=acc_col_checks
        )
        cash_checks = sample.cash_checks or compute_cash_checks(
            documents=sample.documents,
            units=sample.units,
            amounts=sample.amounts,
            accounts_column_checks=acc_col_checks,
            profile=sample.profile,
        )
        _insert_cash_checks(cur, release_id=rel.release_id, ars=rel.ars, checks=cash_checks)
        enriched_sample = dc_replace(
            sample, cash_checks=cash_checks, accounts_column_checks=acc_col_checks
        )
        supp_checks = sample.supplement_checks or compute_supplement_checks(enriched_sample)
        _insert_supplement_checks(cur, release_id=rel.release_id, checks=supp_checks)
        cav_checks = sample.caveat_checks or compute_caveat_checks(enriched_sample)
        _insert_caveat_checks(cur, release_id=rel.release_id, checks=cav_checks)
        lu_checks = sample.lens_unit_checks or compute_lens_unit_checks(enriched_sample)
        _insert_lens_unit_checks(cur, release_id=rel.release_id, checks=lu_checks)
        sched_reconciled = (
            ReconciledSchedules(
                tables=sample.schedule_tables,
                rows=sample.schedule_rows,
                amounts=sample.schedule_amounts,
                checks=sample.schedule_checks,
            )
            if sample.schedule_checks
            else reconcile_schedules((), profile=sample.profile)
        )
        _insert_published_schedules(
            cur,
            release_id=rel.release_id,
            ars=rel.ars,
            reconciled=sched_reconciled,
        )
        _insert_published_topics(
            cur,
            release_id=rel.release_id,
            ars=rel.ars,
            topics=tuple(topic_config_from_published_row(r) for r in sample.topics),
            question_slots=tuple(
                question_slot_from_published_row(r) for r in sample.question_slots
            ),
        )


@pytest.fixture
def seed_published_release() -> Callable[[psycopg.Connection[Any], PublishedRelease], None]:
    """Return the shared helper seeding ``published.*`` rows (including topic release marker)."""
    return _seed_published_release


@pytest.fixture
def musterstadt_dir() -> Path:
    """Return the synthetic Musterstadt test instance directory."""
    assert MUSTERSTADT_DIR.is_dir(), f"Missing Musterstadt fixture at {MUSTERSTADT_DIR}"
    return MUSTERSTADT_DIR


@pytest.fixture
def haushalt_openapi_spec() -> Path:
    """Return the path to ``spec/api/haushalt.openapi.yaml``."""
    assert HAUSHALT_OPENAPI_SPEC.is_file(), f"Missing OpenAPI spec at {HAUSHALT_OPENAPI_SPEC}"
    return HAUSHALT_OPENAPI_SPEC


@pytest.fixture
def instance_with_corrections() -> Path:
    """Return the single instance directory under ``instances/`` carrying ``corrections.toml``."""
    instances_root = REPO_ROOT / "instances"
    matches = [
        inst_dir
        for inst_dir in sorted(instances_root.iterdir())
        if (inst_dir / "instance.toml").is_file() and (inst_dir / "corrections.toml").is_file()
    ]
    assert len(matches) == 1, f"Expected 1 instance with corrections.toml, got {matches}"
    return matches[0]


def _result_table_amounts(
    *,
    ars: str,
    plan_year: int,
    unit_slug: str,
    document_sha256: str,
    page: int,
    values: tuple[tuple[int, int, int], ...],
    part: int = 1,
    check_status: str = "exact",
    include_extra_item: bool = False,
    include_breakdown_items: bool = False,
) -> list[AmountRow]:
    """Build synthetic result-table AmountRows for rows 1, 10, 11, 18, 26 across four columns."""
    cols: tuple[tuple[int, str, int], ...] = (
        (1, "result", plan_year - 2),
        (2, "plan", plan_year - 1),
        (3, "plan", plan_year),
        (4, "plan", plan_year + 1),
    )
    rows_out: list[AmountRow] = []
    position = 0

    def add_line(
        *,
        row_no: int,
        item_no: str | None,
        breakdown: bool | None,
        is_total: bool,
        groups: tuple[str, ...],
        label: str,
        col_values: tuple[int | None, ...],
    ) -> None:
        nonlocal position
        position += 1
        for (col_no, kind, fy), val in zip(cols, col_values, strict=True):
            if val is None:
                continue
            rows_out.append(
                AmountRow(
                    ars=ars,
                    plan_year=plan_year,
                    statement="result",
                    unit_slug=unit_slug,
                    part=part,
                    position=position,
                    row_no=row_no,
                    item_no=item_no,
                    breakdown=breakdown,
                    is_total=is_total,
                    account_groups=groups,
                    label=label,
                    column_no=col_no,
                    kind=kind,
                    fiscal_year=fy,
                    amount_eur=val,
                    check_status=check_status,
                    document_sha256=document_sha256,
                    page=page,
                )
            )

    incomes = tuple(v[0] for v in values)
    expenses = tuple(v[1] for v in values)
    results = tuple(v[2] for v in values)

    add_line(
        row_no=1,
        item_no=None,
        breakdown=None,
        is_total=False,
        groups=("40",),
        label="Steuern und aehnliche Abgaben",
        col_values=incomes,
    )
    if include_breakdown_items:
        half = tuple(v // 2 for v in incomes)
        rest = tuple(total - part_a for total, part_a in zip(incomes, half, strict=True))
        add_line(
            row_no=1,
            item_no="4012000",
            breakdown=True,
            is_total=False,
            groups=(),
            label="Ertrag A",
            col_values=half,
        )
        add_line(
            row_no=1,
            item_no="4013000",
            breakdown=True,
            is_total=False,
            groups=(),
            label="Ertrag B",
            col_values=rest,
        )
    add_line(
        row_no=10,
        item_no=None,
        breakdown=None,
        is_total=True,
        groups=(),
        label="Summe der Ertraege",
        col_values=incomes,
    )
    add_line(
        row_no=11,
        item_no=None,
        breakdown=None,
        is_total=False,
        groups=("50",),
        label="Personalaufwendungen",
        col_values=expenses,
    )
    add_line(
        row_no=18,
        item_no=None,
        breakdown=None,
        is_total=True,
        groups=(),
        label="Summe der Aufwendungen",
        col_values=expenses,
    )
    add_line(
        row_no=26,
        item_no=None,
        breakdown=None,
        is_total=True,
        groups=(),
        label="Jahresergebnis",
        col_values=results,
    )
    if include_extra_item:
        add_line(
            row_no=26,
            item_no="3161000",
            breakdown=False,
            is_total=False,
            groups=(),
            label="Kreditaufnahme",
            col_values=(None, None, 9999, None),
        )
    return rows_out


def build_sample_release() -> PublishedRelease:
    """Build a synthetic in-memory :class:`PublishedRelease` exercising all freeze rules."""
    ars = "999990000000"
    sha_2026 = "a" * 64
    sha_2025 = "b" * 64

    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-17.1",
        released_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        licence="CC-BY-4.0",
        ars=ars,
        area_name="Musterstadt",
        note="Initial test release",
    )
    documents = (
        DocumentRow(
            plan_year=2026,
            kind="budget_plan",
            title="Haushaltsplan 2026 der Stadt Musterstadt",
            official_url="https://example.invalid/finanzen/Haushaltsplan_2026.pdf",
            sha256=sha_2026,
            pages=12,
            fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
            tables=8,
            held_back=1,
            held_back_tables=(
                HeldBackRow(
                    unit_slug="produkt-99901",
                    level="Produkt",
                    key="99901",
                    unit_name="Sonderposten",
                    statement="financial",
                    part=1,
                    reason="check incomplete (row 43 could not be checked)",
                ),
            ),
        ),
        DocumentRow(
            plan_year=2025,
            kind="budget_plan",
            title="Haushaltsplan 2025 der Stadt Musterstadt",
            official_url="https://example.invalid/finanzen/Haushaltsplan_2025.pdf",
            sha256=sha_2025,
            pages=10,
            fetched_at=datetime(2025, 12, 15, 9, 30, tzinfo=UTC),
            tables=1,
            held_back=0,
        ),
    )
    units = (
        # Plan 2026
        UnitRow(2026, "budgetgruppe-100", "Budgetgruppe", "100", None, "Verwaltung", None),
        UnitRow(
            2026,
            "produktgruppe-111",
            "Produktgruppe",
            "111",
            "1.1.1",
            "Innere Verwaltung",
            "budgetgruppe-100",
        ),
        UnitRow(
            2026,
            "produktbudget-11110",
            "Produktbudget",
            "11110",
            "1.1.1.10",
            "Steuerung",
            "produktgruppe-111",
        ),
        UnitRow(
            2026,
            "produktbudget-11120",
            "Produktbudget",
            "11120",
            "1.1.1.20",
            "Personal",
            "produktgruppe-111",
        ),
        UnitRow(
            2026,
            "produktbudget-12101",
            "Produktbudget",
            "12101",
            "1.2.1.01",
            "Ordnungsamt",
            "budgetgruppe-100",
        ),
        UnitRow(2026, "budgetgruppe-500", "Budgetgruppe", "500", None, "Bauen und Umwelt", None),
        UnitRow(
            2026,
            "produktbudget-55101",
            "Produktbudget",
            "55101",
            "5.5.1.01",
            "Grünflächen",
            "budgetgruppe-500",
        ),
        UnitRow(
            2026,
            "finanz-55199",
            "Produktbudget",
            "55199",
            "5.5.1.99",
            "Investitionsfonds",
            "budgetgruppe-500",
        ),
        UnitRow(
            2026,
            "sonderbudget-900",
            "Sonderbudget",
            "900",
            None,
            "Allgemeine Finanzen",
            None,
        ),
        # Plan 2025
        UnitRow(
            2025,
            "produktbudget-11110",
            "Produktbudget",
            "11110",
            "1.1.1.10",
            "Steuerung",
            None,
        ),
    )

    amounts: list[AmountRow] = []
    # Leaf 1 (2026): part 1 summary + part 2 detailed with extra item + financial part 1 with VE
    amounts.extend(
        _result_table_amounts(
            ars=ars,
            plan_year=2026,
            unit_slug="produktbudget-11110",
            document_sha256=sha_2026,
            page=2,
            values=((100, 200, -100), (110, 210, -100), (120, 300, -180), (130, 310, -180)),
            part=1,
            include_extra_item=True,
        )
    )
    amounts.extend(
        _result_table_amounts(
            ars=ars,
            plan_year=2026,
            unit_slug="produktbudget-11110",
            document_sha256=sha_2026,
            page=3,
            values=((100, 200, -100), (110, 210, -100), (120, 300, -180), (130, 310, -180)),
            part=2,
            include_breakdown_items=True,
            include_extra_item=True,
        )
    )
    # Financial table for Leaf 1 (2026): commitment column (col 5, fiscal_year=None) and blank cell
    amounts.extend(
        [
            AmountRow(
                ars=ars,
                plan_year=2026,
                statement="financial",
                unit_slug="produktbudget-11110",
                part=1,
                position=1,
                row_no=1,
                item_no=None,
                breakdown=None,
                is_total=False,
                account_groups=("60",),
                label="Einzahlungen",
                column_no=3,
                kind="plan",
                fiscal_year=2026,
                amount_eur=120,
                check_status="rounding",
                document_sha256=sha_2026,
                page=4,
            ),
            AmountRow(
                ars=ars,
                plan_year=2026,
                statement="financial",
                unit_slug="produktbudget-11110",
                part=1,
                position=2,
                row_no=36,
                item_no=None,
                breakdown=None,
                is_total=True,
                account_groups=(),
                label="Finanzmittelueberschuss",
                column_no=3,
                kind="plan",
                fiscal_year=2026,
                amount_eur=-180,
                check_status="rounding",
                document_sha256=sha_2026,
                page=4,
            ),
            AmountRow(
                ars=ars,
                plan_year=2026,
                statement="financial",
                unit_slug="produktbudget-11110",
                part=1,
                position=2,
                row_no=36,
                item_no=None,
                breakdown=None,
                is_total=True,
                account_groups=(),
                label="Finanzmittelueberschuss",
                column_no=5,
                kind="commitment",
                fiscal_year=None,
                amount_eur=5000,
                check_status="rounding",
                document_sha256=sha_2026,
                page=4,
            ),
        ]
    )
    # Leaf 2 (2026): Personal
    amounts.extend(
        _result_table_amounts(
            ars=ars,
            plan_year=2026,
            unit_slug="produktbudget-11120",
            document_sha256=sha_2026,
            page=5,
            values=((50, 400, -350), (55, 420, -365), (60, 500, -440), (65, 510, -445)),
        )
    )
    # Leaf 3 (2026): Ordnungsamt (group 1.2.1 has no unit with exact code "1.2.1")
    amounts.extend(
        _result_table_amounts(
            ars=ars,
            plan_year=2026,
            unit_slug="produktbudget-12101",
            document_sha256=sha_2026,
            page=6,
            values=((200, 100, 100), (210, 120, 90), (220, 150, 70), (230, 160, 70)),
        )
    )
    # Parent with its own printed result table above leaf produktbudget-55101
    amounts.extend(
        _result_table_amounts(
            ars=ars,
            plan_year=2026,
            unit_slug="budgetgruppe-500",
            document_sha256=sha_2026,
            page=7,
            values=((40, 250, -210), (45, 260, -215), (50, 600, -550), (55, 620, -565)),
        )
    )
    # Leaf 4 (2026): area 5, group 5.5.1
    amounts.extend(
        _result_table_amounts(
            ars=ars,
            plan_year=2026,
            unit_slug="produktbudget-55101",
            document_sha256=sha_2026,
            page=8,
            values=((40, 250, -210), (45, 260, -215), (50, 600, -550), (55, 620, -565)),
        )
    )
    # Financial-only unit (no result table, no children)
    amounts.append(
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="financial",
            unit_slug="finanz-55199",
            part=1,
            position=1,
            row_no=36,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Finanzmittelueberschuss",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=250,
            check_status="exact",
            document_sha256=sha_2026,
            page=9,
        )
    )
    # Leaf 5 (2026): unassigned (no framework code)
    amounts.extend(
        _result_table_amounts(
            ars=ars,
            plan_year=2026,
            unit_slug="sonderbudget-900",
            document_sha256=sha_2026,
            page=10,
            values=((1000, 100, 900), (1050, 110, 940), (1100, 120, 980), (1150, 130, 1020)),
        )
    )
    # Plan 2025: single leaf
    amounts.extend(
        _result_table_amounts(
            ars=ars,
            plan_year=2025,
            unit_slug="produktbudget-11110",
            document_sha256=sha_2025,
            page=2,
            values=((90, 180, -90), (95, 190, -95), (100, 200, -100), (105, 210, -105)),
        )
    )

    from dataclasses import replace

    from haushalt.answers import compute_lens_unit_checks
    from haushalt.caveats import compute_caveat_checks
    from haushalt.income import compute_income_checks
    from haushalt.schedules import reconcile_schedules
    from haushalt.series import (
        compute_flow_checks,
        compute_investment_checks,
        compute_result_checks,
    )
    from haushalt.statement_checks import compute_accounts_column_checks, compute_cash_checks
    from haushalt.supplements_api import compute_supplement_checks
    from haushaltsrecht import SCHLESWIG_HOLSTEIN

    base = PublishedRelease(
        release=release,
        documents=documents,
        units=units,
        amounts=tuple(amounts),
        profile=SCHLESWIG_HOLSTEIN,
    )
    acc_col_checks = compute_accounts_column_checks(documents=base.documents, amounts=base.amounts)
    cash_checks = compute_cash_checks(
        documents=base.documents,
        units=base.units,
        amounts=base.amounts,
        accounts_column_checks=acc_col_checks,
        profile=base.profile,
    )
    from datetime import date as _date
    from decimal import Decimal as _Decimal

    from haushalt.schedules import (
        LoadedScheduleAmount,
        LoadedScheduleCheck,
        LoadedScheduleRow,
        LoadedScheduleTable,
    )

    sample_plan_doc = next(
        (d for d in base.documents if d.kind == "budget_plan"),
        base.documents[0],
    )
    sample_sched = LoadedScheduleTable(
        schedule="loans_nr2",
        legal_reference=base.profile.schedule_form("loans_nr2").legal_reference,
        title="Übersicht über die Verbindlichkeiten aus Krediten",
        source_kind=sample_plan_doc.kind,
        source_plan_year=sample_plan_doc.plan_year,
        source_supplement=sample_plan_doc.supplement,
        document_sha256=sample_plan_doc.sha256,
        pages=(14,),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="loans_closing",
                printed_label="Stand der Verbindlichkeiten am 31.12.",
                section=None,
                is_total=False,
                page=14,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=sample_plan_doc.plan_year,
                        as_of_date=_date(sample_plan_doc.plan_year, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=_Decimal("20000000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=14,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(
            LoadedScheduleCheck(
                check_kind="rollforward",
                subject=f"rollforward:{sample_plan_doc.plan_year}",
                fiscal_year=sample_plan_doc.plan_year,
                printed_value=_Decimal("20000000"),
                computed_value=_Decimal("20000000"),
                tolerance=_Decimal("1000"),
                status="exact",
                page=14,
                source_line=None,
                note=None,
            ),
        ),
    )
    reconciled_sched = reconcile_schedules((sample_sched,), profile=base.profile)
    enriched = replace(
        base,
        cash_checks=cash_checks,
        accounts_column_checks=acc_col_checks,
        schedule_tables=reconciled_sched.tables,
        schedule_rows=reconciled_sched.rows,
        schedule_amounts=reconciled_sched.amounts,
        schedule_checks=reconciled_sched.checks,
    )
    return replace(
        enriched,
        income_checks=compute_income_checks(enriched),
        flow_checks=compute_flow_checks(enriched),
        investment_checks=compute_investment_checks(enriched),
        result_checks=compute_result_checks(enriched),
        supplement_checks=compute_supplement_checks(enriched),
        caveat_checks=compute_caveat_checks(enriched),
        lens_unit_checks=compute_lens_unit_checks(enriched),
    )


@pytest.fixture
def sample_release() -> PublishedRelease:
    """Return a rich synthetic in-memory :class:`PublishedRelease`."""
    return build_sample_release()


class MappedLoadCursor:
    """In-memory cursor serving ``_evaluate_plans`` directly from mapped PDF readings."""

    def __init__(self, loads: dict[int, MappedReading]) -> None:
        self._units_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._table_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._has_cents: set[int] = set()
        self._figure_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._table_line_join_rows: dict[int, list[tuple[Any, ...]]] = {}
        self.mapped_table_by_id: dict[int, MappedTable] = {}
        self.mapped_unit_by_table_id: dict[int, MappedUnit] = {}
        self._rows: list[tuple[Any, ...]] = []

        next_unit_id = 1
        next_table_id = 1
        next_line_id = 1
        for load_id, mapped in loads.items():
            unit_ids_by_index: dict[int, int] = {}
            unit_rows: list[tuple[Any, ...]] = []
            for idx, unit in enumerate(mapped.units):
                uid = next_unit_id
                next_unit_id += 1
                unit_ids_by_index[idx] = uid
                parent_id = (
                    None if unit.parent_index is None else unit_ids_by_index[unit.parent_index]
                )
                unit_rows.append(
                    (uid, unit.slug, unit.level, unit.key, unit.code, unit.name, parent_id)
                )
            self._units_rows[load_id] = unit_rows

            table_rows: list[tuple[Any, ...]] = []
            for table in mapped.tables:
                tid = next_table_id
                next_table_id += 1
                uid = unit_ids_by_index[table.unit_index]
                self.mapped_table_by_id[tid] = table
                self.mapped_unit_by_table_id[tid] = mapped.units[table.unit_index]
                table_rows.append(
                    (
                        tid,
                        uid,
                        table.statement,
                        table.part,
                        table.check_status,
                        table.check_notes,
                        list(table.pages),
                    )
                )
                figs: list[tuple[Any, ...]] = []
                join_rows: list[tuple[Any, ...]] = []
                for line in table.lines:
                    lid = next_line_id
                    next_line_id += 1
                    if not line.amounts:
                        join_rows.append(
                            (
                                tid,
                                lid,
                                line.position,
                                line.row_no,
                                line.item_no,
                                line.breakdown,
                                line.is_total,
                                list(line.account_groups),
                                line.label,
                                line.page,
                                None,
                                None,
                                None,
                                None,
                                None,
                            )
                        )
                    for amount in line.amounts:
                        if amount.amount_cents is not None:
                            self._has_cents.add(tid)
                        join_rows.append(
                            (
                                tid,
                                lid,
                                line.position,
                                line.row_no,
                                line.item_no,
                                line.breakdown,
                                line.is_total,
                                list(line.account_groups),
                                line.label,
                                line.page,
                                amount.column_no,
                                amount.kind,
                                amount.fiscal_year,
                                amount.amount_eur,
                                amount.supplement_part,
                            )
                        )
                        if line.item_no is None and line.row_no in (10, 17, 18, 22, 26):
                            figs.append(
                                (
                                    tid,
                                    line.row_no,
                                    amount.kind,
                                    amount.fiscal_year,
                                    amount.amount_eur,
                                )
                            )
                self._figure_rows[tid] = figs
                self._table_line_join_rows[tid] = join_rows
            table_rows.sort(key=lambda row: (row[1], row[2], row[3], row[0]))
            self._table_rows[load_id] = table_rows

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> MappedLoadCursor:
        sql = " ".join(query.split())
        if "FROM haushalt.unit" in sql:
            self._rows = list(self._units_rows[int(params[0])])
        elif "FROM haushalt.plan_table" in sql:
            self._rows = list(self._table_rows[int(params[0])])
        elif "a.amount_cents IS NOT NULL" in sql:
            tid = int(params[0])
            self._rows = [(1,)] if tid in self._has_cents else []
        elif "LEFT JOIN haushalt.amount" in sql:
            tids = [int(tid) for tid in params[0]]
            has_supp_part = "a.supplement_part" in sql
            out: list[tuple[Any, ...]] = []
            for tid in tids:
                for row in self._table_line_join_rows.get(tid, ()):
                    out.append(row if has_supp_part else row[:14])
            self._rows = out
        elif "l.row_no = ANY(%s)" in sql:
            tids = [int(tid) for tid in params[0]]
            row_nos = {int(r) for r in params[1]}
            out = []
            for tid in tids:
                out.extend(row for row in self._figure_rows.get(tid, ()) if row[1] in row_nos)
            self._rows = out
        else:
            msg = f"Unexpected query in MappedLoadCursor: {sql}"
            raise AssertionError(msg)
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


@pytest.fixture
def mapped_load_cursor() -> Callable[[dict[int, MappedReading]], MappedLoadCursor]:
    """Return the ``MappedLoadCursor`` constructor for in-memory release evaluation."""
    return MappedLoadCursor
