"""Archive-gated integration test: 2020 and 2022 plans through the release structure check.

Reads the archived 2020 and 2022 budget plan PDFs without a database, maps them
with ``haushalt.load.map_reading``, applies the instance's ``corrections.toml``
(including ``[[refile]]`` and ``[[amend]]`` entries), and runs
``haushalt.release._evaluate_plans`` end to end. Skipped cleanly when
``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.instance import (
    Amend,
    HoldBack,
    Refile,
    load_corrections,
    load_instance,
)
from haushalt.load import MappedReading, MappedTable, map_reading, read_pdf
from haushalt.release import _evaluate_plans, _LoadedPlan, blocks_release
from haushalt.structure import ResultTotals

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
        self._table_line_join_rows: dict[int, list[tuple[Any, ...]]] = {}
        self.mapped_table_by_id: dict[int, MappedTable] = {}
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

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> _MappedLoadCursor:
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
            out: list[tuple[Any, ...]] = []
            for tid in tids:
                out.extend(self._table_line_join_rows.get(tid, ()))
            self._rows = out
        elif "l.row_no IN (10, 17, 18, 22, 26)" in sql:
            tids = [int(tid) for tid in params[0]]
            out = []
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
    """2020 and 2022 both pass _evaluate_plans with 0 held-back tables and exact amend cell diffs."""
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
    amends = tuple(c for c in corrections if isinstance(c, Amend) and c.plan_year in loaded_years)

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
        amends,
    )
    by_year = {item.loaded.plan_year: item for item in evaluated}

    # --- 2020: passes completely with 0 held-back tables and green structure check ---
    ev_2020 = by_year[2020]
    assert ev_2020.summary.released is True
    assert ev_2020.summary.rejection_reason is None
    assert ev_2020.summary.held_back_tables == ()
    assert blocks_release(ev_2020.summary.structure_mismatches, 2020) == ()
    assert ev_2020.summary.structure_mismatches == ()
    assert ev_2020.summary.plan_year_totals == ResultTotals(
        income=18_160_540,
        expenses=20_751_880,
        result=-2_795_540,
    )
    amends_2020 = [a for a in amends if a.plan_year == 2020]
    assert len(ev_2020.summary.amended_cells) == len(amends_2020) == 22

    # --- 2022: passes completely with 3 refiles, 10 amends on SB 3 result, and 0 held-back ---
    ev_2022 = by_year[2022]
    assert ev_2022.summary.released is True
    assert ev_2022.summary.rejection_reason is None
    assert ev_2022.summary.held_back_tables == ()
    assert blocks_release(ev_2022.summary.structure_mismatches, 2022) == ()
    assert [(r.page, r.to_unit_slug) for r in ev_2022.summary.refiled_tables] == [
        (105, "1-12-produktgruppe-122"),
        (230, "produktgruppe-546"),
        (236, "3-57-produktgruppe-573"),
    ]
    assert ev_2022.summary.plan_year_totals == ResultTotals(
        income=22_001_300,
        expenses=25_426_700,
        result=-3_637_700,
    )
    amends_2022 = [a for a in amends if a.plan_year == 2022]
    assert len(ev_2022.summary.amended_cells) == len(amends_2022) == 10

    # --- Verify every single amend changed exactly its own cell and nothing else ---
    for year, ev in ((2020, ev_2020), (2022, ev_2022)):
        actual_diffs: set[tuple[str, str, int, int, str | None, int, int | None, int]] = set()
        for tid, override in ev.table_overrides.items():
            if override.amended_lines is None:
                continue
            orig_table = cursor.mapped_table_by_id[tid]
            assert len(override.amended_lines) == len(orig_table.lines)
            for orig_line, new_line in zip(orig_table.lines, override.amended_lines, strict=True):
                assert (orig_line.row_no, orig_line.item_no, orig_line.page) == (
                    new_line.row_no,
                    new_line.item_no,
                    new_line.page,
                )
                orig_by_col = {a.column_no: a.amount_eur for a in orig_line.amounts}
                new_by_col = {a.column_no: a.amount_eur for a in new_line.amounts}
                for col_no in sorted(set(orig_by_col) | set(new_by_col)):
                    old_val = orig_by_col.get(col_no)
                    new_val = new_by_col.get(col_no)
                    assert new_val is not None
                    if old_val != new_val:
                        actual_diffs.add(
                            (
                                override.unit_slug,
                                override.statement,
                                new_line.page,
                                new_line.row_no,
                                new_line.item_no,
                                col_no,
                                old_val,
                                new_val,
                            )
                        )
        expected_diffs = {
            (
                cell.unit_slug,
                cell.statement,
                cell.page,
                cell.row,
                cell.item,
                cell.column,
                cell.printed,
                cell.corrected,
            )
            for cell in ev.summary.amended_cells
        }
        assert actual_diffs == expected_diffs, f"Plan {year}: amended cell diff mismatch"
