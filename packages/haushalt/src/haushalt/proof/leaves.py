"""The leaf units of a release, summed up in the rows of the overall plans."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from haushalt.instance import Amend
from haushalt.proof.printed import Period
from haushalt.proof.release import Release, Statement, Value, account_of
from haushaltsrecht import StateProfile

# row -> period -> (as the plan decided it, in force)
Rows = dict[str, dict[Period, tuple[int, int]]]


def has_of_which(statement: str, tables: Iterable[Statement], *, profile: StateProfile) -> bool:
    """Say whether partial result plans use the form with a "davon" line.

    A table may omit empty rows, the "davon" line among them: the last row
    number says which form a year's plans use.
    """
    return statement == "result" and any(
        row.isdigit() and int(row) >= profile.partial_result.last_row
        for table in tables
        for row in table.rows
    )


def leaf_row(row: str, of_which: bool, *, profile: StateProfile) -> str | None:
    """Map a partial plan's row to the overall plan's row that totals it.

    The newer form inserts a "davon" line at row 17, so every later result row
    of a partial plan is one higher than in the overall plan.
    """
    if not row.isdigit():
        return None
    return profile.partial_to_overall_result_row_key(int(row), has_of_which=of_which)


def overall_rows(row: str, of_which: bool, *, profile: StateProfile) -> list[str]:
    """Return the overall plan's rows a partial plan's row or account line feeds."""
    account = account_of(row)
    group = profile.financing_group_and_sign(account)
    if group is not None:
        return [str(group[0]), str(profile.partial_financial.financing_balance)]
    if len(account) == 7:
        return []
    name = leaf_row(row, of_which, profile=profile)
    return [name] if name else []


def amend_name(amend: Amend) -> str:
    unit = " ".join(filter(None, (amend.level, amend.key or amend.slug)))
    return (
        f"amend {amend.plan_year} {unit}, {amend.statement} p. {amend.page} "
        f"row {amend.row} column {amend.column}"
    )


def amend_applies(amend: Amend, level: str, key: str, slug: str) -> bool:
    return (
        amend.level == level
        and (amend.slug is None or amend.slug == slug)
        and (amend.key is None or amend.key == key)
    )


@dataclass
class Leaves:
    """The leaf tables of one plan year and statement."""

    units: list[str]
    rows: dict[str, Rows]  # unit -> its rows
    # unit -> (row, period) -> (released minus printed, the amend's name)
    amended: dict[str, dict[tuple[str, Period], tuple[int, str]]]

    def total(
        self,
        row: str,
        period: Period,
        *,
        in_force: bool = False,
        units: Iterable[str] | None = None,
    ) -> tuple[int, int]:
        """Return the sum of a row and how many non-zero figures went into it."""
        total = terms = 0
        for unit in self.units if units is None else units:
            values = self.rows[unit].get(row, {}).get(period)
            if values:
                value = values[1] if in_force else values[0]
                total += value
                terms += value != 0
        return total, terms

    def correction(
        self, row: str, period: Period, units: Iterable[str] | None = None
    ) -> tuple[int, list[str]]:
        """Return what amends of leaf tables added to a row's sum, and their names."""
        found = [
            entry
            for unit in (self.units if units is None else units)
            if (entry := self.amended.get(unit, {}).get((row, period)))
        ]
        return sum(delta for delta, _ in found), [name for _, name in found]


def _add_financing_lines(
    rows: Rows, parts: Mapping[int, Statement], *, profile: StateProfile
) -> None:
    """Fill rows 37 to 43 from the account lines of a unit that prints no such row.

    A supplement may print the rows for its own year only, as new lines the
    plan did not have; the plan's figure is then still the account lines'.
    """
    financing_balance_key = str(profile.partial_financial.financing_balance)
    lines: dict[str, dict[Period, Value]] = {}
    for _, table in sorted(parts.items(), reverse=True):
        for row, cells in table.rows.items():
            account = account_of(row)
            if profile.financing_group_and_sign(account) is not None:
                lines[account] = {table.periods[column]: value for column, value in cells.items()}
    found: Rows = {}
    for account, cells in lines.items():
        group = profile.financing_group_and_sign(account)
        if group is None:
            continue
        row_key, sign = str(group[0]), group[1]
        for period, value in cells.items():
            for target, factor in ((row_key, 1), (financing_balance_key, sign)):
                original, in_force = found.setdefault(target, {}).get(period, (0, 0))
                found[target][period] = (
                    original + factor * value.original,
                    in_force + factor * value.in_force,
                )
    for row, cells in found.items():
        printed = rows.setdefault(row, {})
        for period, (original, in_force) in cells.items():
            if period not in printed:
                printed[period] = (original, in_force)
            elif not printed[period][0]:
                printed[period] = (original, printed[period][1])


def read_leaves(
    release: Release,
    year: int,
    statement: str,
    amends: Sequence[Amend],
    root_levels: Collection[str],
    *,
    profile: StateProfile,
) -> Leaves:
    """Collect the leaf tables of a plan year, keyed like the overall plan."""
    units = release.leaves(year, statement, release.roots(year, root_levels))
    tables = {
        unit: table
        for unit in units
        if (table := release.statement(year, unit, statement)) is not None
    }
    of_which = has_of_which(statement, tables.values(), profile=profile)
    rows: dict[str, Rows] = {}
    amended: dict[str, dict[tuple[str, Period], tuple[int, str]]] = {}
    for unit, table in tables.items():
        rows[unit] = {}
        for row, cells in table.rows.items():
            name = leaf_row(row, of_which, profile=profile)
            if name is not None:
                rows[unit][name] = {
                    table.periods[column]: (value.original, value.in_force)
                    for column, value in cells.items()
                }
        if statement == "financial":
            _add_financing_lines(
                rows[unit], release.statements[(year, False, unit, statement)], profile=profile
            )
        info = release.units[(year, unit)]
        for amend in amends:
            name = leaf_row(str(amend.row), of_which, profile=profile)
            if (
                amend.plan_year == year
                and amend.statement == statement
                and amend.item is None
                and name is not None
                and amend.column in table.periods
                and amend_applies(amend, info.level, info.key, unit)
            ):
                delta = amend.corrected - (amend.printed or 0)
                cell = (name, table.periods[amend.column])
                amended.setdefault(unit, {})[cell] = (delta, amend_name(amend))
    return Leaves(units, rows, amended)
