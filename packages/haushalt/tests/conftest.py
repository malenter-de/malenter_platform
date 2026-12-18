"""Shared fixtures for ``haushalt`` unit, integration and system tests.

Reuses the database fixture from ``packages/malenter/tests/conftest.py`` and the
synthetic budget PDF builders from ``packages/budget_pdf/tests/conftest.py``
directly without copying their implementations.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest

from haushalt.answers import (
    AmountRow,
    DocumentRow,
    HeldBackRow,
    PublishedRelease,
    ReleaseRow,
    UnitRow,
)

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

# Re-export the shared PostgreSQL database fixtures from packages/malenter/tests/conftest.py.
database_url = _malenter_conftest.database_url
cli_database_env = _malenter_conftest.cli_database_env

# Re-export the synthetic PDF builder fixtures and helpers from packages/budget_pdf/tests/conftest.py.
Sheet = _budget_pdf_conftest.Sheet
complete = _budget_pdf_conftest.complete
sheet_pdf = _budget_pdf_conftest.sheet_pdf
sheet = _budget_pdf_conftest.sheet
table_rows = _budget_pdf_conftest.table_rows
plan_pdf = _budget_pdf_conftest.plan_pdf
archive = _budget_pdf_conftest.archive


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

    return PublishedRelease(
        release=release,
        documents=documents,
        units=units,
        amounts=tuple(amounts),
    )


@pytest.fixture
def sample_release() -> PublishedRelease:
    """Return a rich synthetic in-memory :class:`PublishedRelease`."""
    return build_sample_release()
