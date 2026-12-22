"""Compare what the documents print with what a release says.

Every check reduces to one printed figure against one released figure or sum
of released figures. A plan year is checked against the plan as first decided,
a supplement's columns against the figures before and after it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from itertools import zip_longest

from haushalt.instance import Amend, Assign, HoldBack
from haushalt.proof.explanations import Explanations, Known
from haushalt.proof.leaves import Leaves, amend_applies, amend_name, read_leaves
from haushalt.proof.outcome import PROVEN, Comparison, Outcome
from haushalt.proof.printed import Period, Printed, printed_table
from haushalt.proof.prose import (
    OVERVIEW_WIDTH,
    OVERVIEW_YEARS,
    Overview,
    OverviewRow,
    Statute,
)
from haushalt.proof.release import COMMITMENT, Release, Statement
from haushalt.proof.tables import Table
from haushalt.proof.text import euros
from haushalt.proof.units import Unconfirmed, UnitCheck

# The rows of the overall plans that partial plans print too.
_SUMMABLE = {
    "result": {*(str(row) for row in range(1, 23)), "internal_in", "internal_out"},
    "financial": {str(row) for row in range(1, 44)},
}
# Third-party funds (35c, 35e) stand only in the overall plan, yet its row 36
# includes them: the leaf units' row 36 is compared without them.
_WHOLE_ONLY_TERMS = {("financial", "36"): ("35c", "35e")}

# What each figure of the statute totals: rows of one statement.
_STATUTE_TERMS: dict[str, tuple[str, tuple[str, ...]]] = {
    "income": ("result", ("10", "19")),
    "expenses": ("result", ("17", "20")),
    "result": ("result", ("22",)),
    "reserve_use": ("result", ("reserve_use",)),
    "after_reserve": ("result", ("after_reserve",)),
    "operating_in": ("financial", ("9",)),
    "operating_out": ("financial", ("16",)),
    "investing_financing_in": ("financial", ("26", "37", "38", "39")),
    "investing_financing_out": ("financial", ("34", "40", "41", "42")),
    "loans": ("financial", ("37",)),
    "commitments": ("financial", ("34",)),
}

# The columns of one year of an overview: name and the rows each one totals.
# The result of an overview of income is what its first two columns leave.
_OVERVIEW_COLUMNS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "result": (
        ("income", ("10", "19", "internal_in")),
        ("expenses", ("17", "20", "internal_out")),
        ("personnel", ("11",)),
        ("result", ()),
    ),
    "financial": (
        ("operating in", ("9",)),
        ("operating out", ("16",)),
        ("operating balance", ("17",)),
        ("investing in", ("26",)),
        ("investing out", ("34",)),
        ("investing balance", ("35",)),
    ),
}
_OUTGOING_COLUMNS = {"expenses", "personnel", "operating out", "investing out"}


class Checker:
    """Run the checks of one release against the tables read from its documents."""

    def __init__(
        self,
        release: Release,
        amends: Sequence[Amend],
        explanations: Explanations,
        root_levels: Collection[str],
        *,
        assigns: Sequence[Assign] = (),
        key_levels: Collection[str] = (),
    ) -> None:
        self.release = release
        self.amends = amends
        self.assigns = assigns
        self.key_levels = key_levels
        self.explanations = explanations
        self.root_levels = root_levels
        self.outcome = Outcome()
        self._leaves: dict[tuple[int, str], Leaves] = {}
        self._overall: dict[tuple[int, str], Printed] = {}
        self._unconfirmed: Unconfirmed = {}
        # (year, check) of figures a document states that the reader did not find
        self._unread: set[tuple[int, str]] = set()
        # (year, statement, row, period) -> the difference found in that cell
        self._explained: dict[tuple[int, str, str, Period], Comparison] = {}

    # --- building blocks ----------------------------------------------------

    def leaves(self, year: int, statement: str) -> Leaves:
        """Return the leaf tables of a plan year, read once."""
        if (year, statement) not in self._leaves:
            self._leaves[(year, statement)] = read_leaves(
                self.release, year, statement, self.amends, self.root_levels
            )
        return self._leaves[(year, statement)]

    def _whole(self, year: int, statement: str) -> Statement | None:
        """Return the released overall plan of a year, if the release has it."""
        unit = self.release.overall_unit(year, self.root_levels)
        return self.release.statement(year, unit, statement) if unit else None

    def _proven(
        self, year: int, statement: str, rows: Iterable[str], units: Iterable[str] | None = None
    ) -> bool:
        """Say whether every unit figure behind these rows was found on its page."""
        unconfirmed = self._unconfirmed.get((year, statement))
        if unconfirmed is None:
            return False
        chosen = set(self.leaves(year, statement).units if units is None else units)
        wanted = set(rows)
        return not any(unit in chosen and row in wanted for unit, row in unconfirmed)

    def _root_amend(
        self, year: int, statement: str, row: str, column: int, printed: int | None, released: int
    ) -> str:
        """Return the name of the whole budget's amend that turns printed into released."""
        unit = self.release.overall_unit(year, self.root_levels)
        if unit is None:
            return ""
        info = self.release.units[(year, unit)]
        return next(
            (
                amend_name(amend)
                for amend in self.amends
                if amend.plan_year == year
                and amend.statement == statement
                and str(amend.row) == row
                and amend.column == column
                and amend.printed == printed
                and amend.corrected == released
                and amend_applies(amend, info.level, info.key, unit)
            ),
            "",
        )

    def _unreadable(self, year: int, check: str, unplaced: Iterable[tuple[str, str, int]]) -> None:
        for row, token, page in unplaced:
            reason = f"row {row}: {token!r} on page {page} stands under no column"
            self.outcome.skip(year, check, reason)

    # --- plan years ---------------------------------------------------------

    def units(self, year: int, pages: Sequence[str], held_back: Iterable[str | HoldBack]) -> None:
        """Check every released unit figure of a plan year against its page."""
        check = UnitCheck(
            self.release,
            self.amends,
            self.outcome,
            year,
            pages,
            assigns=self.assigns,
            key_levels=self.key_levels,
        )
        roots = self.release.roots(year, self.root_levels)
        self._unconfirmed |= check.run(roots, held_back)

    def overall_plan(self, year: int, table: Table) -> None:
        """Compare a printed overall plan with the released whole and with the leaf sums."""
        printed = printed_table(table)
        statement = printed.statement
        self._overall[(year, statement)] = printed
        released = self._whole(year, statement)
        check = f"{statement} plan"
        self._unreadable(year, check, printed.unplaced)
        if released is None:
            self.outcome.skip(
                year,
                check,
                "not released for the whole budget; compared as leaf sums",
                sum(len(cells) for cells in printed.rows.values()),
            )
        else:
            self._against_whole(year, check, printed, released)
        self._against_leaves(year, printed, released is not None)

    def _against_whole(self, year: int, check: str, printed: Printed, released: Statement) -> None:
        statement = printed.statement
        for row, cells in printed.rows.items():
            if row.startswith("internal"):
                continue
            for column, (value, page) in cells.items():
                found = released.rows.get(row, {}).get(column)
                period = printed.periods[column]
                original = None if found is None else found.original
                amend = ""
                if original is not None and original != value:
                    amend = self._root_amend(year, statement, row, column, value, original)
                detail = ""
                if found is not None and released.periods[column] != period:
                    # A figure under the wrong year is wrong however it reads.
                    detail = f"the release dates the column {released.periods[column]}"
                    original, amend = None, ""
                elif (
                    found is not None and not found.supplement_only and found.original_page is None
                ):
                    detail = "released cell cites no page"
                    original, amend = None, ""
                item = self.outcome.add(
                    year,
                    check,
                    row,
                    f"{column}: {period}",
                    page,
                    value,
                    original,
                    correction=amend,
                    detail=detail,
                )
                if not item.equal:
                    self._explained[(year, statement, row, period)] = item
        for row, cells in released.rows.items():
            for column, value in cells.items():
                # A line only a supplement has is nothing the plan could print.
                if column in printed.rows.get(row, {}) or value.supplement_only:
                    continue
                period = released.periods[column]
                amend = self._root_amend(year, statement, row, column, None, value.original)
                item = self.outcome.add(
                    year,
                    check,
                    row,
                    f"{column}: {period}",
                    value.page,
                    None,
                    value.original,
                    correction=amend,
                )
                self._explained[(year, statement, row, period)] = item

    def _against_leaves(self, year: int, printed: Printed, has_whole: bool) -> None:
        statement = printed.statement
        check = f"leaf sums {statement}"
        for row, cells in printed.rows.items():
            if row not in _SUMMABLE[statement] and not has_whole:
                reason = f"row {row} is printed for the whole budget only"
                self.outcome.skip(year, check, reason, len(cells))
        dated = {period: column for column, period in printed.periods.items()}
        for row in sorted(_SUMMABLE[statement]):
            for period, column in dated.items():
                self._leaf_sum(year, check, printed, row, column, period, has_whole)

    def _leaf_sum(
        self,
        year: int,
        check: str,
        printed: Printed,
        row: str,
        column: int,
        period: Period,
        has_whole: bool,
    ) -> None:
        statement = printed.statement
        leaves = self.leaves(year, statement)
        total, terms = leaves.total(row, period)
        cell = printed.rows.get(row, {}).get(column)
        # A row the whole budget leaves blank must be nothing in the leaves too.
        if cell is None and not total:
            return
        value, page = None, None
        if cell is not None:
            value, page = cell
            value -= sum(
                printed.rows.get(other, {}).get(column, (0, 0))[0]
                for other in _WHOLE_ONLY_TERMS.get((statement, row), ())
            )
        correction = ""
        if total != value:
            correction = self._root_amend(year, statement, row, column, value, total)
            delta, names = leaves.correction(row, period)
            if not correction and delta and value is not None and total - delta == value:
                correction = "; ".join(names)
        item = self.outcome.add(
            year,
            check,
            row,
            f"{column}: {period}",
            page,
            value,
            total,
            correction=correction,
            terms=terms,
            actual=isinstance(period, int) and period < year - 1,
            proven=self._proven(year, statement, [row]),
        )
        if not item.equal and not has_whole:
            self._explained[(year, statement, row, period)] = item

    # --- statute and overviews ----------------------------------------------

    def _cell(self, year: int, statement: str, row: str, period: Period) -> tuple[int | None, int]:
        """Return a whole-budget figure as released: the whole's own, else the leaf sum."""
        released = self._whole(year, statement)
        if released is not None:
            column = next((c for c, found in released.periods.items() if found == period), None)
            if column is not None:
                value = released.rows.get(row, {}).get(column)
                return (0 if value is None else value.original), 1
        if row not in _SUMMABLE[statement]:
            return None, 0
        return self.leaves(year, statement).total(row, period)

    def statute(self, statute: Statute, source: str) -> None:
        """Compare §§ 1 and 2 of a statute with the whole budget's released figures."""
        year = statute.year
        self._unread |= {(year, f"statute {name}") for name in statute.unread}
        for name, printed in statute.figures.items():
            statement, rows = _STATUTE_TERMS[name]
            period: Period = COMMITMENT if name == "commitments" else year
            found = {row: self._cell(year, statement, row, period) for row in rows}
            if any(value is None for value, _ in found.values()):
                self.outcome.skip(year, "statute", f"{name}: not in the release files")
                continue
            released = sum(value or 0 for value, _ in found.values())
            overall = self._overall.get((year, statement))
            plan = {row: overall.cell(row, period) if overall else 0 for row in rows}
            # A statute that follows an overall plan the release amends is
            # covered by the same corrections.
            correction = ""
            differing = [row for row, (value, _) in found.items() if plan[row] != value]
            causes = [self._explained.get((year, statement, row, period)) for row in differing]
            if (
                printed != released
                and causes
                and printed == sum(plan.values())
                and all(c is not None and c.cause == "known correction" for c in causes)
            ):
                correction = "; ".join(c.detail for c in causes if c is not None)
            whole = self._whole(year, statement)
            if whole is not None and all(row in whole.rows for row in rows):
                proven = released == sum(plan.values())
            else:
                proven = self._proven(year, statement, rows)
            item = self.outcome.add(
                year,
                "statute",
                name,
                str(period),
                statute.page,
                printed,
                released,
                correction=correction,
                proven=proven,
                detail=source,
            )
            if item.detail == PROVEN:
                item.detail = f"{source}: {PROVEN}"

    def overview(self, year: int, overview: Overview) -> None:
        """Compare an overview by product area with the leaf units of each area."""
        statement = overview.statement
        leaves = self.leaves(year, statement)
        width = OVERVIEW_WIDTH[statement]
        areas: dict[str, tuple[int, Counter[int]]] = {}
        # A table split by department names an area once per department.
        for row in _area_rows(overview.rows):
            _, cells = areas.setdefault(row.code.replace(".", ""), (row.page, Counter()))
            for position, cents in row.cells.items():
                cells[position] += cents
        all_cells = [cells for _, cells in areas.values()]
        extra = statement == "result" and _personnel_is_extra(all_cells)
        negative = {
            index
            for index, (name, _) in enumerate(_OVERVIEW_COLUMNS[statement])
            if name in _OUTGOING_COLUMNS and _mostly_negative(all_cells, index, width)
        }
        for code, (page, cells) in areas.items():
            units = [
                unit
                for unit in leaves.units
                if _in_area(self.release.units[(year, unit)].code, code)
            ]
            # Check blank cells too (as 0) on populated rows; a heading line
            # carrying only a single stray figure keeps its lone cell.
            positions = range(width * OVERVIEW_YEARS) if len(cells) > 1 else sorted(cells)
            for position in positions:
                cents = cells.get(position, 0)
                index, offset = position % width, position // width
                name, rows = _OVERVIEW_COLUMNS[statement][index]
                if extra and name == "expenses":
                    cents += cells.get(position + 1, 0)
                if index in negative:
                    cents = -cents
                signed = dict.fromkeys(rows, 1)
                if name == "result":
                    income, expenses = (rows for _, rows in _OVERVIEW_COLUMNS[statement][:2])
                    signed = dict.fromkeys(income, 1) | dict.fromkeys(expenses, -1)
                period = year - OVERVIEW_YEARS + 1 + offset
                released = terms = amended = 0
                names: list[str] = []
                for row, sign in signed.items():
                    total, count = leaves.total(row, period, units=units)
                    delta, found = leaves.correction(row, period, units)
                    released += sign * total
                    terms += count
                    amended += sign * delta
                    names += found
                printed = euros(cents)
                self.outcome.add(
                    year,
                    f"overview {statement}",
                    f"{code} {name}",
                    str(period),
                    page,
                    printed,
                    released,
                    correction="; ".join(names)
                    if amended and released - amended == printed
                    else "",
                    terms=terms,
                    actual=period < year - 1,
                    proven=self._proven(year, statement, signed, units),
                )

    # --- supplement ---------------------------------------------------------

    def supplement(self, year: int, table: Table) -> None:
        """Compare a supplement's overall plan, before and after, with the release."""
        printed = printed_table(table)
        statement = printed.statement
        check = f"supplement {statement}"
        self._unreadable(year, check, printed.unplaced)
        released = self._whole(year, statement)
        leaves = self.leaves(year, statement)
        # The first column is the plan so far, the last the plan as amended.
        sides = {printed.columns[0]: ("previous", False), printed.columns[-1]: ("new", True)}
        if released is None:
            for row, cells in printed.rows.items():
                if row not in _SUMMABLE[statement]:
                    reason = f"row {row} is not in the release files"
                    self.outcome.skip(year, check, reason, len(sides.keys() & cells.keys()))
        else:
            self._supplement_whole(year, check, printed, released, sides)
        for column, (name, in_force) in sides.items():
            for row in sorted(_SUMMABLE[statement]):
                cell = printed.rows.get(row, {}).get(column)
                total, terms = leaves.total(row, year, in_force=in_force)
                # A row the supplement leaves blank must be nothing in the leaves too.
                if cell is None and not total:
                    continue
                value, page = None, None
                if cell is not None:
                    value, page = cell
                    value -= sum(
                        printed.rows.get(other, {}).get(column, (0, 0))[0]
                        for other in _WHOLE_ONLY_TERMS.get((statement, row), ())
                    )
                self.outcome.add(
                    year,
                    f"supplement leaf sums {statement}",
                    row,
                    name,
                    page,
                    value,
                    total,
                    terms=terms,
                    # The unit check reads the plan's pages, not the supplement's.
                    proven=not in_force and self._proven(year, statement, [row]),
                )

    def _supplement_whole(
        self,
        year: int,
        check: str,
        printed: Printed,
        released: Statement,
        sides: Mapping[int, tuple[str, bool]],
    ) -> None:
        """Compare both sides of every row the print or the released whole holds."""
        current = next(c for c, found in released.periods.items() if found == year)
        for row in dict.fromkeys([*printed.rows, *released.rows]):
            if row.startswith("internal"):
                continue
            found = released.rows.get(row, {}).get(current)
            for column, (name, in_force) in sides.items():
                cell = printed.rows.get(row, {}).get(column)
                whole = None
                if found is not None:
                    whole = found.in_force if in_force else found.original
                # A side left blank must be nothing in the release too.
                if cell is None and not whole:
                    continue
                value, page = None, None
                if cell is not None:
                    value, page = cell
                elif found is not None:
                    page = found.page
                self.outcome.add(year, check, row, name, page, value, whole)

    # --- annual accounts and printed budget units -----------------------------

    def _printed_unit(
        self,
        year: int,
        check: str,
        table: Table,
        released: Statement | None,
        periods: Mapping[int, Period] | None = None,
    ) -> None:
        """Compare a unit's printed table cell by cell.

        Args:
            periods: What each compared column holds, where the header prints no
                years; else the header's years say it.
        """
        # Accounts keep the signs they print; a budget unit reads like its plan.
        printed = printed_table(table, positive_outflows=table.unit_level is not None)
        self._unreadable(year, check, printed.unplaced)
        rows = printed.rows
        periods = printed.periods if periods is None else periods
        if released is None:
            self.outcome.skip(year, check, "table not released", sum(map(len, rows.values())))
            return
        for row, cells in rows.items():
            if row.startswith("internal"):
                reason = "memo lines on internal charges are not released"
                self.outcome.skip(year, check, reason, len(cells))
                continue
            for column, (value, page) in cells.items():
                if column not in periods:
                    continue
                found = released.rows.get(row, {}).get(column)
                dated = released.periods.get(column, "?")
                original = None if found is None else found.original
                detail = ""
                if found is not None and dated != periods[column]:
                    # A figure under the wrong year is wrong however it reads.
                    original, detail = None, f"the column holds {periods[column]}"
                self.outcome.add(
                    year,
                    check,
                    row,
                    f"{column}: {dated}",
                    page,
                    value,
                    original,
                    detail=detail,
                )
        for row, cells in released.rows.items():
            for column, value in cells.items():
                if column not in periods or column not in rows.get(row, {}):
                    self.outcome.add(
                        year,
                        check,
                        row,
                        f"{column}: {released.periods[column]}",
                        value.page,
                        None,
                        value.original,
                    )

    def accounts(self, year: int, tables: Sequence[Table]) -> None:
        """Compare the statements of one year's annual accounts, previous year included.

        No header prints a year over a column, so its place says what it holds:
        from the right, the authorisations carried into the next year, the
        comparison of plan and result, which is not released, the year's result,
        its plan and, where printed, the previous year's result.
        """
        unit = next(
            (
                slug
                for plan_year, is_accounts, slug, _ in self.release.statements
                if plan_year == year and is_accounts
            ),
            None,
        )
        # A statement printed twice, short and by account, is released as two parts.
        seen: Counter[str] = Counter()
        for table in tables:
            seen[table.statement] += 1
            released = None
            if unit is not None:
                released = self.release.statement(
                    year, unit, table.statement, accounts=True, part=seen[table.statement]
                )
            columns = [c for c in table.columns if c != table.columns[-2]]
            periods = dict(zip(reversed(columns), (year + 1, year, year, year - 1), strict=False))
            self._printed_unit(year, f"accounts {table.statement}", table, released, periods)
        if unit is None:
            return
        for (plan_year, is_accounts, slug, statement), parts in sorted(
            self.release.statements.items()
        ):
            if plan_year != year or not is_accounts or slug != unit:
                continue
            for part, released in sorted(parts.items()):
                if part <= seen[statement]:
                    continue
                for row, cells in released.rows.items():
                    for column, value in cells.items():
                        self.outcome.add(
                            year,
                            f"accounts {statement}",
                            row,
                            f"{column}: {released.periods[column]}",
                            value.page,
                            None,
                            value.original,
                            detail=f"released part {part} not matched in the document",
                        )

    def budget_unit(self, year: int, table: Table) -> None:
        """Compare the printed plan of a whole-budget unit other than the overall plan."""
        unit = next(
            (
                unit.slug
                for (plan_year, _), unit in self.release.units.items()
                if plan_year == year and unit.level == table.unit_level
            ),
            None,
        )
        released = self.release.statement(year, unit, table.statement) if unit else None
        self._printed_unit(year, f"budget unit {table.statement}", table, released)

    # --- verdict ------------------------------------------------------------

    def explain(self) -> None:
        """Apply the instance's reviewed findings to what is still unexplained.

        A cell of a finding explains one difference: two pages printing the same
        figure need two, and one left over is stale.
        """
        waiting: dict[tuple[int, str, str, str, int | None, int | None], list[Known]] = {}
        for k in self.explanations.known:
            key = (k.plan_year, k.check, k.row, k.column, k.printed, k.released)
            waiting.setdefault(key, []).append(k)
        for item in self.outcome.differences:
            key = (item.year, item.check, item.row, item.column, item.printed, item.released)
            if item.cause == "unexplained" and waiting.get(key):
                known = waiting[key].pop()
                item.cause = known.cause
                item.detail = known.reason
        self.outcome.stale = [known for left in waiting.values() for known in left]

    def require(self, expected: Iterable[tuple[int, str]]) -> None:
        """Fail a check that compared nothing, unless the instance says why.

        A figure a document states that was not read fails in the same way.
        """
        made = {(item.year, item.check) for item in self.outcome.comparisons}
        for year, check in (*expected, *sorted(self._unread)):
            if (year, check) in made:
                continue
            reason = (self.explanations.not_compared or {}).get((year, check))
            if reason:
                self.outcome.skip(year, check, reason)
            else:
                self.outcome.missing.append((year, check))


def _area_rows(rows: Sequence[OverviewRow]) -> list[OverviewRow]:
    """Leave out the subtotal of a department in a table split by department.

    A department has a number of one digit like a main area. The row after a
    main area is one of its product areas, written without a dot (``6``, then
    ``61``); the row after a department lies outside its number (``4``, then
    ``53``) or is written with a dot (``1``, then ``1.1``).
    """
    return [
        row
        for row, following in zip_longest(rows, rows[1:])
        if not (
            len(row.code) == 1
            and following is not None
            and ("." in following.code or not following.code.startswith(row.code))
        )
    ]


def _personnel_is_extra(rows: Sequence[Mapping[int, int]]) -> bool:
    """Say whether an overview's expenses leave the personnel expenses out."""
    width = OVERVIEW_WIDTH["result"]
    votes: Counter[bool] = Counter()
    for cells in rows:
        for start in range(0, width * OVERVIEW_YEARS, width):
            income, expenses, personnel, result = (cells.get(start + i, 0) for i in range(width))
            if not personnel:
                continue
            for extra in (False, True):
                spent = abs(expenses) + (abs(personnel) if extra else 0)
                votes[extra] += abs(income - spent - result) < 100
    return votes[True] > votes[False]


def _mostly_negative(rows: Iterable[Mapping[int, int]], index: int, width: int) -> bool:
    values = [
        cents
        for cells in rows
        for position, cents in cells.items()
        if position % width == index and cents
    ]
    return sum(value < 0 for value in values) > len(values) / 2


def _in_area(code: str, area: str) -> bool:
    """Say whether a unit of framework code ``code`` belongs to an overview's area.

    An area is a main area (``"1"``), a product area (``"11"``) or a range of
    them (``"21-24"``).
    """
    parts = code.split(".")
    if len(parts) < 2:
        return False
    number = parts[0] + parts[1]
    first, _, last = area.partition("-")
    if last:
        return first <= number <= last
    return number.startswith(area)
