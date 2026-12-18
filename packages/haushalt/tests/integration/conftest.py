"""Shared fixtures for ``haushalt`` archive-gated integration tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from haushalt.load import MappedReading, MappedTable, MappedUnit

REPO_ROOT = Path(__file__).resolve().parents[4]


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
            msg = f"Unexpected query in MappedLoadCursor: {sql}"
            raise AssertionError(msg)
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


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


@pytest.fixture
def mapped_load_cursor() -> Callable[[dict[int, MappedReading]], MappedLoadCursor]:
    """Return the ``MappedLoadCursor`` constructor for in-memory release evaluation."""
    return MappedLoadCursor
