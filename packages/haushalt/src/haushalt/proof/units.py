"""Find every released unit figure of a plan on the page the release names.

A sum of units can only be blamed on the document once each summand is known to
be printed. A row that cannot be found is a difference of its own, and keeps
every sum it feeds from being blamed on the document.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from haushalt.instance import Amend, Assign
from haushalt.proof.leaves import (
    FINANCING_GROUPS,
    amend_applies,
    amend_name,
    has_of_which,
    overall_rows,
)
from haushalt.proof.outcome import Outcome
from haushalt.proof.partial import UnitPage, partial_plan_pages, read_unit_page
from haushalt.proof.release import COMMITMENT, Release, Statement, Unit, account_of
from haushalt.proof.text import euros

CHECK = "unit tables"
# A code of the product framework as a heading prints it: "1.1.1", "1.1.1.20".
_CODE = re.compile(r"(?<![\d.,])[1-9]\.\d(?:\.\d{1,2}){0,2}(?=\.?(?![\d,.]))")
# The totals some partial plans print without their row number.
_TOTALS = {
    "result": {"10", "18", "19", "22", "23", "26"},
    "financial": {"9", "16", "17", "26", "34", "35", "36", "43", "44", "48"},
}
# Rows of a partial plan that hold what goes out, printed negative by some plans.
_OUTFLOWS = {
    "result": {str(row) for row in (*range(11, 19), 21, 25)},
    "financial": {str(row) for row in (*range(10, 17), *range(27, 35), 40, 41, 42)},
}
_OUTFLOW_ACCOUNTS = {"result": "5", "financial": "7"}
_FINANCING_ROWS = {"37", "38", "39", "40", "41", "42", "43"}

# (year, statement) -> (unit, overall row) pairs a unit's page does not confirm
Unconfirmed = dict[tuple[int, str], set[tuple[str, str]]]


@dataclass
class _Row:
    """One released row of a unit against its page."""

    ok: bool
    pages: set[int]
    # column, page, printed and released in the release's sign, the amend's name
    cells: list[tuple[str, int | None, int | None, int, str]]


class UnitCheck:
    """Compare the released unit tables of one plan year with the plan's pages."""

    def __init__(
        self,
        release: Release,
        amends: Sequence[Amend],
        outcome: Outcome,
        year: int,
        pages: Sequence[str],
        *,
        assigns: Sequence[Assign] = (),
        key_levels: Collection[str] = (),
    ) -> None:
        self.release = release
        self.amends = amends
        self.assigns = assigns
        self.key_levels = key_levels
        self.outcome = outcome
        self.year = year
        self.pages = pages
        self.unconfirmed: Unconfirmed = {}
        self._read: dict[int, UnitPage | None] = {}

    def _page(self, number: int) -> UnitPage | None:
        if number not in self._read:
            self._read[number] = read_unit_page(self.pages[number - 1])
        return self._read[number]

    def run(self, roots: Collection[str], held_back: Iterable[str]) -> Unconfirmed:
        """Check every unit table, and that no partial plan is missing from the release.

        Args:
            roots: Slugs of the whole-budget units, checked as overall plans instead.
            held_back: Keys of the units the instance keeps out of this year.
        """
        tables = {
            (slug, statement): parts
            for (plan_year, accounts, slug, statement), parts in self.release.statements.items()
            if plan_year == self.year and not accounts
        }
        cited: dict[str, set[int]] = {"result": set(), "financial": set()}
        partial: dict[str, set[int]] = {"result": set(), "financial": set()}
        for (slug, statement), parts in tables.items():
            numbers = set().union(*map(_pages, parts.values()))
            cited[statement] |= numbers
            if slug not in roots:
                partial[statement] |= numbers
        negative = {name for name, pages in partial.items() if self._prints_negative(name, pages)}
        units = {key: parts for key, parts in tables.items() if key[0] not in roots}
        for (slug, statement), parts in units.items():
            self._table(slug, statement, parts, statement in negative)
        self._shared_pages(units)
        self._codes(units)
        for number, (statement, heading) in partial_plan_pages(self.pages).items():
            if number not in cited[statement] and not any(key in heading for key in held_back):
                self.outcome.add(
                    self.year, CHECK, f"{statement} page not released", "?", number, 0, None
                )
        return self.unconfirmed

    def _prints_negative(self, statement: str, numbers: Iterable[int]) -> bool:
        """Say from the pages alone whether partial plans print outflows negative.

        The release has no say in it, or a sign it got wrong would pass. Partial
        plans need not follow the overall plan, and a single row may print a
        credit, so all their outflow figures vote.
        """
        values = [
            value
            for number in numbers
            if (text := self._page(number)) is not None
            for key, lines in text.rows.items()
            if _is_outflow(statement, key)
            for line in lines
            for value in line
            if value
        ]
        return sum(value < 0 for value in values) > len(values) / 2

    def _table(
        self, slug: str, statement: str, parts: Mapping[int, Statement], negative: bool
    ) -> None:
        """Compare one unit's released table with the pages it cites."""
        unconfirmed = self.unconfirmed.setdefault((self.year, statement), set())
        of_which = has_of_which(statement, parts.values())

        found = [
            (row, self._row(slug, statement, row, table, negative))
            for table in parts.values()
            for row in table.rows
        ]
        if not self._columns(slug, statement, parts):
            unconfirmed |= _fed_by(slug, parts, of_which)
        numbers: set[int] = set()
        for row, result in found:
            numbers |= result.pages
            for column, number, shown, released, correction in result.cells:
                self.outcome.add(
                    self.year,
                    CHECK,
                    f"{slug} {statement} row {row}",
                    column,
                    number,
                    shown,
                    released,
                    correction=correction,
                )
            if not result.ok:
                unconfirmed |= {(slug, name) for name in overall_rows(row, of_which)}
        # A figure the page prints in a row the release leaves out is missing.
        released_rows = {account_of(row) for table in parts.values() for row in table.rows}
        for number in sorted(numbers):
            text = self._page(number)
            for key, lines in (text.rows if text else {}).items():
                value = next((v for values in lines for v in values if v), None)
                if key in released_rows or not key.isdigit() or value is None:
                    continue
                self.outcome.add(
                    self.year,
                    CHECK,
                    f"{slug} {statement} row {key}",
                    "?",
                    number,
                    euros(value),
                    None,
                )
                unconfirmed |= {(slug, name) for name in overall_rows(key, of_which)}

    def _columns(self, slug: str, statement: str, parts: Mapping[int, Statement]) -> bool:
        """Compare the years of a table's columns with those its pages print."""
        ok = True
        for table in parts.values():
            released = {
                column: period
                for column, period in sorted(table.periods.items())
                if period != COMMITMENT
            }
            for number in sorted(_pages(table)):
                text = self._page(number)
                printed = text.years if text else ()
                if printed == tuple(released.values()):
                    continue
                ok = False
                shown = printed if len(printed) == len(released) else [None] * len(released)
                for (column, period), year in zip(released.items(), shown, strict=True):
                    if year != period:
                        self.outcome.add(
                            self.year,
                            CHECK,
                            f"{slug} {statement} columns",
                            str(column),
                            number,
                            year,
                            int(period),
                            detail="the page prints other years over its columns",
                        )
        return ok

    def _shared_pages(self, units: Mapping[tuple[str, str], Mapping[int, Statement]]) -> None:
        """Flag units released from one page: a plan starts every unit on its own."""
        holders: dict[tuple[str, int], list[str]] = {}
        for (slug, statement), parts in units.items():
            for number in set().union(*map(_pages, parts.values())):
                holders.setdefault((statement, number), []).append(slug)
        for (statement, number), slugs in sorted(holders.items()):
            if len(slugs) < 2:
                continue
            for slug in slugs:
                others = ", ".join(sorted(set(slugs) - {slug}))
                self.outcome.add(
                    self.year,
                    CHECK,
                    f"{slug} {statement} page",
                    "?",
                    number,
                    None,
                    number,
                    detail=f"the same page as {others}",
                )
                self._distrust(slug, units)

    def _codes(self, units: Mapping[tuple[str, str], Mapping[int, Statement]]) -> None:
        """Check each unit's framework code, which files it into an overview's area."""
        cited: dict[str, set[int]] = {}
        for (slug, _), parts in units.items():
            cited.setdefault(slug, set()).update(*map(_pages, parts.values()))
        for slug, numbers in sorted(cited.items()):
            unit = self.release.units[(self.year, slug)]
            # Both plans of a unit together: one may repeat a wrong heading.
            head = [
                line
                for number in sorted(numbers)
                if (text := self._page(number)) is not None
                for line in text.head
            ]
            if not head or self._code_stands(unit, head):
                continue
            self.outcome.add(
                self.year,
                CHECK,
                f"{slug} code",
                "?",
                min(numbers),
                None,
                int(unit.code.replace(".", "") or 0),
                detail=f"its pages do not bear out the code {unit.code or '(none)'}",
            )
            self._distrust(slug, units)

    def _code_stands(self, unit: Unit, head: Sequence[str]) -> bool:
        """Say whether a unit's headings bear out its code, or its having none.

        Where the instance says a level's key is its number in the framework,
        the code follows the key, which the page must name. Elsewhere the code
        stands on the line that names the key, or a reviewed ``[[assign]]``
        gives it. A unit with a unit below it needs no code.
        """
        if any(
            assign.plan_year == self.year
            and (assign.slug is None or assign.slug == unit.slug)
            and (assign.level is None or assign.level == unit.level)
            and (assign.key is None or assign.key == unit.key)
            and assign.code == unit.code
            for assign in self.assigns
        ):
            return True
        key = re.compile(rf"(?<![\d.]){re.escape(unit.key)}(?![\d.])")
        keyed = [line for line in head if unit.key and key.search(line)]
        if unit.level in self.key_levels:
            named = [line for line in head if unit.level in line]
            if named:
                printed = any(key.search(line) for line in named)
            else:
                codes = (code for line in head for code in _CODE.findall(line))
                printed = any(code.replace(".", "") == unit.key for code in codes)
            return printed and unit.code.replace(".", "").startswith(unit.key)
        if unit.code:
            return any(unit.code in _CODE.findall(line) for line in keyed)
        parent_of_others = any(
            other.parent == unit.slug
            for (plan_year, _), other in self.release.units.items()
            if plan_year == self.year
        )
        return parent_of_others or not any(_CODE.search(line) for line in keyed)

    def _distrust(
        self, slug: str, units: Mapping[tuple[str, str], Mapping[int, Statement]]
    ) -> None:
        """Keep every sum a unit feeds from being taken for the document's figures."""
        for (holder, statement), parts in units.items():
            if holder != slug:
                continue
            of_which = has_of_which(statement, parts.values())
            self.unconfirmed.setdefault((self.year, statement), set()).update(
                _fed_by(slug, parts, of_which)
            )

    def _lines(self, numbers: Iterable[int], key: str) -> list[list[int]]:
        return [
            [euros(value) for value in line]
            for number in sorted(numbers)
            if (text := self._page(number)) is not None
            for line in text.rows.get(key, [])
        ]

    def _candidates(self, statement: str, row: str, numbers: set[int]) -> list[list[int]]:
        """Return the printed lines a released row may stand on."""
        found = self._lines(numbers, account_of(row))
        if not found and row.isdigit() and row not in _TOTALS[statement]:
            # A row printed with the number of the row above it: that number
            # then stands twice. Or its number did not fit its column.
            previous = self._lines(numbers, str(int(row) - 1))
            found = previous if len(previous) > 1 else self._lines(numbers, "####")
        if not found and row in _FINANCING_ROWS:
            found = _account_sum(row, [self._page(number) for number in sorted(numbers)])
        return found

    def _row(self, slug: str, statement: str, row: str, table: Statement, negative: bool) -> _Row:
        """Compare one released row of a unit with the line its page prints."""
        cells = [
            (column, value)
            for column, value in sorted(table.rows[row].items())
            if value.original_page
        ]
        if not cells:
            return _Row(True, set(), [])
        numbers = {value.original_page for _, value in cells if value.original_page}
        outflow = _is_outflow(statement, row)
        info = self.release.units[(self.year, slug)]
        amends = {
            amend.column: amend
            for amend in self.amends
            if amend.plan_year == self.year
            and amend.statement == statement
            and str(amend.row) == row
            and amend.item is None
            and amend_applies(amend, info.level, info.key, slug)
        }
        sign = -1 if negative and outflow else 1
        expected: list[int | None] = []
        for column, value in cells:
            amount = value.original
            amend = amends.get(column)
            if amend is not None and amend.corrected == amount:
                amount = amend.printed
            expected.append(None if amount is None else sign * amount)
        positions = [i for i, amount in enumerate(expected) if amount is not None]
        printed = [amount for amount in expected if amount is not None]
        # Where the years print outflows negative, the commitment column beside
        # them may print either sign; the release holds it positive.
        either = {
            new
            for new, old in enumerate(positions)
            if sign < 0 and table.periods[cells[old][0]] == COMMITMENT
        }
        # A line prints every column of its table; a supplement may have taken
        # the budget year's figure of an account line out of the release.
        columns = sorted(table.periods)
        kept = [columns.index(cells[old][0]) for old in positions]

        def matches(line: list[int]) -> bool:
            if len(line) != len(printed) and len(line) == len(columns):
                line = [line[i] for i in kept]
            return len(line) == len(printed) and all(
                abs(found) == -amount if place in either else found == amount
                for place, (found, amount) in enumerate(zip(line, printed, strict=True))
            )

        candidates = self._candidates(statement, row, numbers)
        ok = any(map(matches, candidates)) or (not printed and not candidates)
        if not ok and not candidates and row in _TOTALS[statement]:
            # A total may be printed without its row number.
            ok = any(
                matches([euros(value) for value in line])
                for number in numbers
                if (text := self._page(number)) is not None
                for line in text.lines
            )
        shown_line: list[int | None] = expected
        if not ok:
            near = next((line for line in candidates if len(line) == len(printed)), None)
            seen = iter(near or ())
            shown_line = [None if amount is None else next(seen, None) for amount in expected]
            # A row that is not confirmed must show a difference.
            if all(
                shown is not None and sign * shown == value.original
                for shown, (_, value) in zip(shown_line, cells, strict=True)
            ):
                shown_line = [None] * len(cells)
        compared: list[tuple[str, int | None, int | None, int, str]] = []
        for (column, value), shown in zip(cells, shown_line, strict=True):
            amend = amends.get(column)
            correction = ""
            if ok and amend is not None and amend.corrected == value.original:
                correction = amend_name(amend)
            compared.append(
                (
                    f"{column}: {table.periods[column]}",
                    value.original_page,
                    None if shown is None else sign * shown,
                    value.original,
                    correction,
                )
            )
        return _Row(ok, numbers, compared)


def _pages(table: Statement) -> set[int]:
    """Return the plan pages a released table's figures cite."""
    return {
        value.original_page
        for cells in table.rows.values()
        for value in cells.values()
        if value.original_page
    }


def _fed_by(slug: str, parts: Mapping[int, Statement], of_which: bool) -> set[tuple[str, str]]:
    """Return ``(unit, overall row)`` of every row a unit's table feeds."""
    return {
        (slug, name)
        for table in parts.values()
        for row in table.rows
        for name in overall_rows(row, of_which)
    }


def _is_outflow(statement: str, key: str) -> bool:
    """Say whether a partial plan's row or account line holds what goes out."""
    account = account_of(key)
    return key in _OUTFLOWS[statement] or (
        len(account) == 7 and account.startswith(_OUTFLOW_ACCOUNTS[statement])
    )


def _account_sum(row: str, texts: Sequence[UnitPage | None]) -> list[list[int]]:
    """Return rows 37 to 43 as the account lines of these pages add up to them."""
    total: list[int] = []
    for text in texts:
        for account, lines in (text.rows if text else {}).items():
            if len(account) != 7 or account[:3] not in FINANCING_GROUPS:
                continue
            group, sign = FINANCING_GROUPS[account[:3]]
            factor = 1 if group == row else sign if row == "43" else 0
            for line in lines if factor else []:
                total = total or [0] * len(line)
                total = [t + factor * euros(v) for t, v in zip(total, line, strict=True)]
    return [total] if total else []
