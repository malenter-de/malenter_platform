"""Printed whole-budget tables, keyed and signed the way a release is."""

from __future__ import annotations

from dataclasses import dataclass

from haushalt.proof.release import COMMITMENT, result_row_key
from haushalt.proof.tables import Table
from haushalt.proof.text import euros

Period = int | str

_OUTFLOWS = {
    "result": {*(str(row) for row in range(11, 18)), "20", "internal_out"},
    "financial": {*(str(row) for row in (*range(10, 17), *range(27, 35), 40, 41, 42))},
}
_OUTFLOW_TOTAL = {"result": "17", "financial": "16"}


@dataclass
class Printed:
    """A printed table in whole euros with its columns dated."""

    statement: str
    rows: dict[str, dict[int, tuple[int, int]]]  # row -> column -> (euros, page)
    periods: dict[int, Period]
    columns: tuple[int, ...]
    unplaced: list[tuple[str, str, int]]

    def column_of(self, period: Period) -> int | None:
        return next((c for c, found in self.periods.items() if found == period), None)

    def cell(self, row: str, period: Period) -> int:
        """Return a figure by its period, 0 where nothing is printed."""
        column = self.column_of(period)
        if column is None:
            return 0
        return self.rows.get(row, {}).get(column, (0, 0))[0]


def prints_negative(table: Table) -> bool:
    """Say whether a table prints what goes out with a minus sign."""
    cells = table.rows.get(_OUTFLOW_TOTAL[table.statement], {})
    return next((cells[c].cents for c in table.columns if c in cells), 0) < 0


def printed_table(table: Table, *, positive_outflows: bool = True) -> Printed:
    """Date a table's columns and give its rows the keys a release's rows have.

    A column the header gives no year is the commitment column. With
    ``positive_outflows``, a plan that prints what goes out with a minus sign is
    turned positive, the commitment column aside, which prints it positive.
    """
    periods: dict[int, Period] = {
        column: table.years.get(column, COMMITMENT) for column in table.columns
    }
    rows: dict[str, dict[int, tuple[int, int]]] = {}
    for key, cells in table.rows.items():
        name = key
        if table.statement == "result" and key.isdigit():
            label = table.labels[key].lstrip("0123456789 .,…+-=/")
            name = result_row_key(int(key), label)
        rows[name] = {column: (euros(cell.cents), cell.page) for column, cell in cells.items()}
    if positive_outflows and prints_negative(table):
        for key in _OUTFLOWS[table.statement] & set(rows):
            rows[key] = {
                column: (value if periods[column] == COMMITMENT else -value, page)
                for column, (value, page) in rows[key].items()
            }
    return Printed(table.statement, rows, periods, table.columns, table.unplaced)
