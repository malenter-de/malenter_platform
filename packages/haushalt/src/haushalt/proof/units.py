"""Find every released unit figure of a plan on the page the release names.

A sum of units can only be blamed on the document once each summand is known to
be printed. A row that cannot be found is a difference of its own, and keeps
every sum it feeds from being blamed on the document.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from haushalt.instance import Amend, Assign, HoldBack, ZeroTable
from haushalt.proof.leaves import (
    amend_applies,
    amend_name,
    has_of_which,
    overall_rows,
)
from haushalt.proof.outcome import Outcome
from haushalt.proof.partial import Figures, UnitPage, partial_plan_pages, read_unit_page
from haushalt.proof.release import COMMITMENT, Release, Statement, Unit, account_of
from haushalt.proof.text import euros
from haushaltsrecht import StateProfile

CHECK = "unit tables"

# (year, statement) -> (unit, overall row) pairs a unit's page does not confirm
Unconfirmed = dict[tuple[int, str], set[tuple[str, str]]]
# column, page, printed and released in the release's sign, the amend's name, optional detail
_Cell = tuple[str, int | None, int | None, int | None, str, str]


@dataclass
class _Row:
    """One released row of a unit against its page."""

    ok: bool
    pages: set[int]
    cells: list[_Cell]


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
        profile: StateProfile,
        assigns: Sequence[Assign] = (),
        zero_tables: Sequence[ZeroTable] = (),
        key_levels: Collection[str] = (),
    ) -> None:
        self.release = release
        self.amends = amends
        self.profile = profile
        self.assigns = assigns
        self.zero_tables = zero_tables
        self.key_levels = key_levels
        self.outcome = outcome
        self.year = year
        self.pages = pages
        self.unconfirmed: Unconfirmed = {}
        self._read: dict[int, UnitPage | None] = {}

    def _page(self, number: int) -> UnitPage | None:
        if number not in self._read:
            self._read[number] = read_unit_page(self.pages[number - 1], profile=self.profile)
        return self._read[number]

    def run(self, roots: Collection[str], held_back: Iterable[str | HoldBack]) -> Unconfirmed:
        """Check every unit table, and that no partial plan is missing from the release.

        Args:
            roots: Slugs of the whole-budget units, checked as overall plans instead.
            held_back: Keys or :class:`HoldBack` entries the instance keeps out of this year.
        """
        held_back_list = list(held_back)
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
            if number not in cited[statement] and not self._is_held_back(
                statement, heading, held_back_list
            ):
                self.outcome.add(
                    self.year, CHECK, f"{statement} page not released", "?", number, 0, None
                )
        return self.unconfirmed

    def _is_held_back(
        self, statement: str, heading: str, held_back: Sequence[str | HoldBack]
    ) -> bool:
        """Say whether a missing partial-plan page matches a reviewed hold-back entry."""
        for entry in held_back:
            if isinstance(entry, str):
                if entry in heading:
                    return True
                continue
            if entry.statement is not None and entry.statement != statement:
                continue
            if entry.key and entry.key in heading:
                return True
        return False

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
            if _is_outflow(statement, key, profile=self.profile)
            for line in lines
            for value in line.values()
            if value
        ]
        return sum(value < 0 for value in values) > len(values) / 2

    def _matching_zero_table(
        self, slug: str, statement: str, parts: Mapping[int, Statement]
    ) -> ZeroTable | None:
        """Return the matching ``[[zero_table]]`` entry when this table was proven zero."""
        info = self.release.units.get((self.year, slug))
        pages = tuple(sorted(set().union(*map(_pages, parts.values()))))
        for entry in self.zero_tables:
            if entry.plan_year != self.year or entry.statement != statement:
                continue
            if entry.slug is not None:
                if entry.slug != slug:
                    continue
            elif info is None or info.level != entry.level or info.key != entry.key:
                continue
            if entry.pages == pages:
                return entry
        return None

    def _table(
        self, slug: str, statement: str, parts: Mapping[int, Statement], negative: bool
    ) -> None:
        """Compare one unit's released table with the pages it cites."""
        zero_entry = self._matching_zero_table(slug, statement, parts)
        if zero_entry is not None:
            corr_label = f"zero_table ({zero_entry.group or zero_entry.key or slug})"
            for table in parts.values():
                for row, row_cells in table.rows.items():
                    for column, value in sorted(row_cells.items()):
                        if value.supplement_only:
                            continue
                        period = table.periods[column]
                        if value.original != 0:
                            self.outcome.add(
                                self.year,
                                CHECK,
                                f"{slug} {statement} row {row}",
                                f"{column}: {period}",
                                value.original_page,
                                0,
                                value.original,
                                detail="zero_table correction requires released cell to be 0",
                            )
                        else:
                            self.outcome.add(
                                self.year,
                                CHECK,
                                f"{slug} {statement} row {row}",
                                f"{column}: {period}",
                                value.original_page,
                                None,
                                0,
                                correction=corr_label,
                            )
            return

        unconfirmed = self.unconfirmed.setdefault((self.year, statement), set())
        of_which = has_of_which(statement, parts.values(), profile=self.profile)

        unit_supplemented = any(
            value.supplement
            for table in parts.values()
            for line in table.rows.values()
            for value in line.values()
        )
        found = [
            (row, self._row(slug, statement, part, row, table, negative, unit_supplemented))
            for part, table in parts.items()
            for row in table.rows
        ]
        if not self._columns(slug, statement, parts):
            unconfirmed |= _fed_by(slug, parts, of_which, profile=self.profile)
        numbers: set[int] = set()
        for row, result in found:
            numbers |= result.pages
            for column, number, shown, released, correction, detail in result.cells:
                self.outcome.add(
                    self.year,
                    CHECK,
                    f"{slug} {statement} row {row}",
                    column,
                    number,
                    shown,
                    released,
                    correction=correction,
                    detail=detail,
                )
            if not result.ok:
                unconfirmed |= {
                    (slug, name) for name in overall_rows(row, of_which, profile=self.profile)
                }
        # A figure the page prints in a row the release leaves out is missing,
        # unless every non-zero cell of that account line is in the release's dropped list.
        released_rows = {account_of(row) for table in parts.values() for row in table.rows}
        for number in sorted(numbers):
            text = self._page(number)
            for key, lines in (text.rows if text else {}).items():
                value = next((v for values in lines for v in values.values() if v), None)
                if key in released_rows or not key.isdigit() or value is None:
                    continue
                if len(key) == 7 and self._all_dropped(
                    slug, statement, parts, key, lines, negative
                ):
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
                unconfirmed |= {
                    (slug, name) for name in overall_rows(key, of_which, profile=self.profile)
                }

    def _all_dropped(
        self,
        slug: str,
        statement: str,
        parts: Mapping[int, Statement],
        account: str,
        lines: Sequence[Figures],
        negative: bool,
    ) -> bool:
        """Say whether every non-zero printed cell of an absent account line is listed as dropped."""
        sign = -1 if negative and _is_outflow(statement, account, profile=self.profile) else 1
        matched = 0
        for line in lines:
            for column, cents in line.items():
                printed = euros(cents)
                if not printed:
                    continue
                found = next(
                    (
                        dropped
                        for part in parts
                        if (
                            dropped := self.release.dropped.get(
                                (self.year, slug, statement, part, account, column)
                            )
                        )
                        is not None
                    ),
                    None,
                )
                if found is None:
                    return False
                period = next(
                    (tbl.periods.get(column) for tbl in parts.values() if column in tbl.periods),
                    None,
                )
                ok = (
                    abs(printed) == found.amount_eur
                    if sign < 0 and period == COMMITMENT
                    else printed == sign * found.amount_eur
                )
                if not ok:
                    return False
                matched += 1
        if matched:
            self.outcome.skip(
                self.year, CHECK, "an account line cell dropped by a supplementary budget", matched
            )
            return True
        return False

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
        code_re = self.profile.product_framework.heading_code_pattern
        key = re.compile(rf"(?<![\d.]){re.escape(unit.key)}(?![\d.])")
        keyed = [line for line in head if unit.key and key.search(line)]
        if unit.level in self.key_levels:
            named = [line for line in head if unit.level in line]
            if named:
                printed = any(key.search(line) for line in named)
            else:
                codes = (code for line in head for code in code_re.findall(line))
                printed = any(code.replace(".", "") == unit.key for code in codes)
            return printed and unit.code.replace(".", "").startswith(unit.key)
        if unit.code:
            return any(unit.code in code_re.findall(line) for line in keyed)
        parent_of_others = any(
            other.parent == unit.slug
            for (plan_year, _), other in self.release.units.items()
            if plan_year == self.year
        )
        return parent_of_others or not any(code_re.search(line) for line in keyed)

    def _distrust(
        self, slug: str, units: Mapping[tuple[str, str], Mapping[int, Statement]]
    ) -> None:
        """Keep every sum a unit feeds from being taken for the document's figures."""
        for (holder, statement), parts in units.items():
            if holder != slug:
                continue
            of_which = has_of_which(statement, parts.values(), profile=self.profile)
            self.unconfirmed.setdefault((self.year, statement), set()).update(
                _fed_by(slug, parts, of_which, profile=self.profile)
            )

    def _lines(self, numbers: Iterable[int], key: str) -> list[Figures]:
        return [
            _euros(line)
            for number in sorted(numbers)
            if (text := self._page(number)) is not None
            for line in text.rows.get(key, [])
        ]

    def _candidates(
        self, statement: str, row: str, numbers: set[int]
    ) -> tuple[list[Figures], bool]:
        """Return the printed lines a released row may stand on.

        The flag says that the page does not print the row: it is the sum of
        account lines.
        """
        financing_rows = frozenset(str(r) for r in self.profile.partial_financial.financing_rows)
        found = self._lines(numbers, account_of(row))
        if (
            not found
            and row.isdigit()
            and row not in self.profile.proof_partial_total_rows[statement]
        ):
            # A row printed with the number of the row above it: that number
            # then stands twice. Or its number did not fit its column.
            previous = self._lines(numbers, str(int(row) - 1))
            found = previous if len(previous) > 1 else self._lines(numbers, "####")
        if not found and row in financing_rows:
            return (
                _account_sum(
                    row,
                    [self._page(number) for number in sorted(numbers)],
                    profile=self.profile,
                ),
                True,
            )
        return found, False

    def _row(
        self,
        slug: str,
        statement: str,
        part: int,
        row: str,
        table: Statement,
        negative: bool,
        unit_supplemented: bool,
    ) -> _Row:
        """Compare one released row of a unit with the line its page prints."""
        cells = [
            (column, value)
            for column, value in sorted(table.rows[row].items())
            if not value.supplement_only
        ]
        if not cells:
            return _Row(True, set(), [])
        missing_page = [(column, value) for column, value in cells if value.original_page is None]
        if missing_page:
            compared_missing: list[_Cell] = [
                (
                    f"{column}: {table.periods[column]}",
                    None,
                    None,
                    value.original,
                    "",
                    "released cell cites no page",
                )
                for column, value in missing_page
            ]
            return _Row(
                False, {v.original_page for _, v in cells if v.original_page}, compared_missing
            )
        numbers = {value.original_page for _, value in cells if value.original_page}
        outflow = _is_outflow(statement, row, profile=self.profile)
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
        # What the page must print, column by column; a supplement's own new
        # line stands on no page of the plan.
        expected: Figures = {}
        for column, value in cells:
            amount = value.original
            amend = amends.get(column)
            if amend is not None and amend.corrected == amount:
                amount = amend.printed
            if amount is not None:
                expected[column] = sign * amount
        # Where the years print outflows negative, the commitment column beside
        # them may print either sign; the release holds it positive.
        either = {column for column in expected if sign < 0 and table.periods[column] == COMMITMENT}
        candidates, derived = self._candidates(statement, row, numbers)
        # A row only the supplement prints is released for its year alone.
        of_supplement = unit_supplemented and all(
            table.periods[column] in (self.year, COMMITMENT) for column, _ in cells
        )
        account = account_of(row)

        def dropped_reason(column: int, found: int) -> str | None:
            """Return the skip reason when a supplement dropped this printed cell, else None."""
            period = table.periods.get(column)
            dropped = self.release.dropped.get((self.year, slug, statement, part, account, column))
            if dropped is None:
                return None
            matches_dropped = (
                abs(found) == dropped.amount_eur
                if sign < 0 and period == COMMITMENT
                else found == sign * dropped.amount_eur
            )
            if not matches_dropped:
                return None
            if period == COMMITMENT and not found:
                return "an account line's empty commitment, which the supplement dropped"
            return "an account line cell dropped by a supplementary budget"

        def extra(line: Figures) -> Figures:
            """Return the printed figures the release has no cell for and should have."""
            if derived and of_supplement:
                return {}
            return {
                column: found
                for column, found in line.items()
                if column not in expected
                and dropped_reason(column, found) is None
                # No page prints the row, so a sum of nothing is not missing.
                and not (derived and not found)
            }

        def agrees(line: Figures, column: int) -> bool:
            found = line.get(column)
            if found is None:
                return False
            return (
                abs(found) == -expected[column] if column in either else found == expected[column]
            )

        def matches(line: Figures) -> bool:
            return all(agrees(line, column) for column in expected) and not extra(line)

        ok = any(map(matches, candidates)) or (not expected and not candidates)
        if not ok and not candidates and row in self.profile.proof_partial_total_rows[statement]:
            # A total may be printed without its row number.
            ok = any(
                matches(_euros(line))
                for number in numbers
                if (text := self._page(number)) is not None
                for line in text.lines
            )
        if ok and not derived:
            line = next(filter(matches, candidates), {})
            for col_no, found_val in line.items():
                if col_no in expected:
                    continue
                reason = dropped_reason(col_no, found_val)
                if reason is not None:
                    self.outcome.skip(self.year, CHECK, reason)
        shown: Figures = expected
        unreleased: Figures = {}
        if not ok:
            near = max(
                candidates,
                key=lambda line: sum(agrees(line, column) for column in expected),
                default={},
            )
            shown, unreleased = near, extra(near)
            # A row that is not confirmed must show a difference.
            if not unreleased and all(
                column in shown and sign * shown[column] == value.original
                for column, value in cells
                if column in expected
            ):
                shown = {}
        compared: list[_Cell] = []
        for column, value in cells:
            amend = amends.get(column)
            correction = ""
            if ok and amend is not None and amend.corrected == value.original:
                correction = amend_name(amend)
            printed = shown.get(column) if column in expected else None
            compared.append(
                (
                    f"{column}: {table.periods[column]}",
                    value.original_page,
                    None if printed is None else sign * printed,
                    value.original,
                    correction,
                    "",
                )
            )
        compared += [
            (
                f"{column}: {table.periods.get(column, '?')}",
                min(numbers),
                sign * found,
                None,
                "",
                "",
            )
            for column, found in unreleased.items()
        ]
        compared.sort(key=lambda cell: int(cell[0].partition(":")[0]))
        return _Row(ok, numbers, compared)


def _pages(table: Statement) -> set[int]:
    """Return the plan pages a released table's figures cite."""
    return {
        value.original_page
        for cells in table.rows.values()
        for value in cells.values()
        if value.original_page
    }


def _fed_by(
    slug: str, parts: Mapping[int, Statement], of_which: bool, *, profile: StateProfile
) -> set[tuple[str, str]]:
    """Return ``(unit, overall row)`` of every row a unit's table feeds."""
    return {
        (slug, name)
        for table in parts.values()
        for row in table.rows
        for name in overall_rows(row, of_which, profile=profile)
    }


def _is_outflow(statement: str, key: str, *, profile: StateProfile) -> bool:
    """Say whether a partial plan's row or account line holds what goes out."""
    account = account_of(key)
    return key in profile.proof_partial_outflow_rows[statement] or (
        len(account) == 7 and account.startswith(profile.outflow_account_class[statement])
    )


def _euros(line: Figures) -> Figures:
    return {column: euros(cents) for column, cents in line.items()}


def _account_sum(
    row: str, texts: Sequence[UnitPage | None], *, profile: StateProfile
) -> list[Figures]:
    """Return financing rows as the account lines of these pages add up to them."""
    financing_balance_key = str(profile.partial_financial.financing_balance)
    total: Figures = {}
    for text in texts:
        for account, lines in (text.rows if text else {}).items():
            group_info = profile.financing_group_and_sign(account)
            if group_info is None:
                continue
            group_key, sign = str(group_info[0]), group_info[1]
            factor = 1 if group_key == row else sign if row == financing_balance_key else 0
            for line in lines if factor else []:
                for column, cents in line.items():
                    total[column] = total.get(column, 0) + factor * euros(cents)
    return [total] if total else []
