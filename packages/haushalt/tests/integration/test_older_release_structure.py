"""Archive-gated integration test: 2020 and 2022 plans through the release structure check.

Reads the archived 2020 and 2022 budget plan PDFs without a database, maps them
with ``haushalt.load.map_reading``, applies the instance's ``corrections.toml``,
and runs ``haushalt.release._evaluate_plans`` end to end. Skipped cleanly when
``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.instance import (
    HoldBack,
    Refile,
    load_corrections,
    load_instance,
)
from haushalt.load import MappedReading, map_reading, read_pdf
from haushalt.release import _evaluate_plans, _LoadedPlan, blocks_release
from haushalt.structure import ColumnKey, ResultTotals

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]


def _find_instance_with_corrections() -> Path:
    """Return the single instance directory under ``instances/`` carrying ``corrections.toml``."""
    instances_root = REPO_ROOT / "instances"
    matches = [
        inst_dir
        for inst_dir in sorted(instances_root.iterdir())
        if (inst_dir / "instance.toml").is_file() and (inst_dir / "corrections.toml").is_file()
    ]
    assert len(matches) == 1, f"Expected 1 instance with corrections.toml, got {matches}"
    return matches[0]


class _MappedLoadCursor:
    """In-memory cursor serving ``_evaluate_plans`` directly from mapped PDF readings."""

    def __init__(self, loads: dict[int, MappedReading]) -> None:
        self._units_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._table_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._has_cents: set[int] = set()
        self._figure_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._rows: list[tuple[Any, ...]] = []

        next_unit_id = 1
        next_table_id = 1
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
                for line in table.lines:
                    for amount in line.amounts:
                        if amount.amount_cents is not None:
                            self._has_cents.add(tid)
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
            table_rows.sort(key=lambda row: (row[1], row[2], row[3], row[0]))
            self._table_rows[load_id] = table_rows

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> _MappedLoadCursor:
        sql = " ".join(query.split())
        if "FROM haushalt.unit" in sql:
            self._rows = list(self._units_rows[int(params[0])])
        elif "FROM haushalt.plan_table" in sql:
            self._rows = list(self._table_rows[int(params[0])])
        elif "a.amount_cents IS NOT NULL" in sql:
            tid = int(params[0])
            self._rows = [(1,)] if tid in self._has_cents else []
        elif "l.row_no IN (10, 17, 18, 22, 26)" in sql:
            tids = [int(tid) for tid in params[0]]
            out: list[tuple[Any, ...]] = []
            for tid in tids:
                out.extend(self._figure_rows.get(tid, ()))
            self._rows = out
        else:
            msg = f"Unexpected query in _MappedLoadCursor: {sql}"
            raise AssertionError(msg)
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


@pytest.mark.timeout(60)
def test_older_plans_2020_and_2022_through_release_structure_check(archive: Path) -> None:
    """2022 passes with its refiles and SB 3 hold-back; 2020 blocks only on its 3 broken leaves."""
    instance_dir = _find_instance_with_corrections()
    instance = load_instance(instance_dir)
    corrections = load_corrections(instance_dir)

    pdf_2020 = archive / "Finanzen" / "haushaltsplan_2020.pdf"
    pdf_2022 = archive / "Finanzen" / "Haushaltsplan_2022.pdf"
    assert pdf_2020.is_file(), f"Missing archived 2020 plan at {pdf_2020}"
    assert pdf_2022.is_file(), f"Missing archived 2022 plan at {pdf_2022}"

    reading_2020, digest_2020, _ = read_pdf(pdf_2020)
    reading_2022, digest_2022, _ = read_pdf(pdf_2022)
    mapped_2020 = map_reading(reading_2020)
    mapped_2022 = map_reading(reading_2022)

    loaded_years = {2020, 2022}
    hold_backs = tuple(
        c for c in corrections if isinstance(c, HoldBack) and c.plan_year in loaded_years
    )
    refiles = tuple(c for c in corrections if isinstance(c, Refile) and c.plan_year in loaded_years)

    now = datetime(2026, 12, 18, tzinfo=UTC)
    plans = [
        _LoadedPlan(
            load_id=1,
            document_id=1,
            area_id=1,
            plan_year=2020,
            kind="budget_plan",
            title="Haushaltsplan 2020",
            official_url="https://example.invalid/2020.pdf",
            sha256=digest_2020,
            pages=reading_2020.pages,
            fetched_at=now,
        ),
        _LoadedPlan(
            load_id=2,
            document_id=2,
            area_id=1,
            plan_year=2022,
            kind="budget_plan",
            title="Haushaltsplan 2022",
            official_url="https://example.invalid/2022.pdf",
            sha256=digest_2022,
            pages=reading_2022.pages,
            fetched_at=now,
        ),
    ]
    cursor = _MappedLoadCursor({1: mapped_2020, 2: mapped_2022})

    evaluated = _evaluate_plans(
        cursor,  # type: ignore[arg-type]
        plans,
        instance,
        hold_backs,
        refiles,
    )
    by_year = {item.loaded.plan_year: item for item in evaluated}

    # --- 2022: passes completely with 3 refiles and 1 department-summary hold-back ---
    ev_2022 = by_year[2022]
    assert ev_2022.summary.released is True
    assert ev_2022.summary.rejection_reason is None
    assert blocks_release(ev_2022.summary.structure_mismatches, 2022) == ()
    assert [(r.page, r.to_unit_slug) for r in ev_2022.summary.refiled_tables] == [
        (105, "1-12-produktgruppe-122"),
        (230, "produktgruppe-546"),
        (236, "3-57-produktgruppe-573"),
    ]
    assert [(hb.unit_slug, hb.statement) for hb in ev_2022.summary.held_back_tables] == [
        ("sachbereich-3", "result"),
    ]
    assert ev_2022.summary.plan_year_totals == ResultTotals(
        income=22_001_300,
        expenses=25_426_700,
        result=-3_637_700,
    )

    # --- 2020: blocked only on gesamthaushalt and sachbereich-3 due to 3 failed leaf tables ---
    ev_2020 = by_year[2020]
    assert ev_2020.summary.released is False
    assert ev_2020.summary.rejection_reason == "structure check failed"
    blocking_2020 = blocks_release(ev_2020.summary.structure_mismatches, 2020)
    assert [m.unit.slug for m in blocking_2020] == ["gesamthaushalt", "sachbereich-3"]

    col_2020 = ColumnKey(kind="plan", fiscal_year=2020)
    blocking_by_slug = {
        m.unit.slug: next(c for c in m.mismatches if c.column == col_2020) for m in blocking_2020
    }
    assert blocking_by_slug["gesamthaushalt"].printed == ResultTotals(
        income=18_160_540,
        expenses=20_751_880,
        result=-2_795_540,
    )
    assert blocking_by_slug["gesamthaushalt"].computed == ResultTotals(
        income=4_059_440,
        expenses=16_486_680,
        result=-12_376_140,
    )
    assert blocking_by_slug["sachbereich-3"].printed == ResultTotals(
        income=2_190_250,
        expenses=7_676_500,
        result=-5_513_550,
    )
    assert blocking_by_slug["sachbereich-3"].computed == ResultTotals(
        income=2_154_250,
        expenses=7_655_100,
        result=-5_527_850,
    )
    assert sorted((hb.unit_slug, hb.statement) for hb in ev_2020.summary.held_back_tables) == [
        ("gesamthaushalt", "financial"),
        ("produktgruppe-546", "result"),
        ("produktgruppe-611", "result"),
        ("produktgruppe-612", "financial"),
        ("produktgruppe-612", "result"),
    ]
