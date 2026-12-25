"""Archive-gated proof that every entry of ``corrections.toml`` stands on printed figures.

The evidence is read again from the archived PDFs by a small reader of this
file, which uses the word coordinates of ``pdftotext -tsv`` and nothing of
``budget_pdf`` or ``haushalt``. One exception: a supplement whose tables are drawn
as shapes has no text to read, so its amounts come from ``budget_pdf``. No rule
names a unit, a page or a figure: they hold for every ``[[amend]]``. An amend is
proven when, with all amends applied,

1. the totals of its own table hold,
2. it contradicts no plan above or below it that agreed before, and
3. its own cell repairs a printed contradiction: the sum of the partial plans
   against the plan above them, which is open again without the cell; the same
   amount in the other statement; or a total of the table in which it is the
   only open cell. A total is proven with its parts, not a part by its total.

A table that adds up as printed does not show by itself that it is wrong. In the
plan's own year the next year's plan must then name the amounts, unless the other
statement does; another planned year needs the same correction in the own year. Results
of an earlier year are never amended to match a sum.

Where this ends: the test proves the entries that exist and finds a wrong or an
unproven one. It is no defence against a set of entries built to deceive it. For
commitments it asks for no second document. The gaps known today, among them the
partial financial plans of 2022, are listed in
``docs/reviews/2026-12-25-audit-corrections.md``, "Where it ends": whoever adds an
entry there closes the gap first.

Skipped cleanly when ``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Any

import pytest

from haushalt.load import read_pdf
from haushaltsrecht import get_state_profile

pytestmark = pytest.mark.integration

Word = tuple[float, float, float, float, str]  # left, top, width, height, text
Cells = dict[str, dict[int, int]]  # row -> column -> cents
Equation = tuple[str, dict[str, int]]

_NUMBER = re.compile(r"-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{2})?-?")
_ROW = re.compile(r"\d{1,2}[a-f]?")
_COMMITMENT = 0  # the period of a column without a year


def _plus(first: int, last: int) -> dict[str, int]:
    return {str(row): 1 for row in range(first, last + 1)}


# The totals as the forms print them: "17 = Zeilen 9 / 16" is a difference.
_FORMS: dict[tuple[str, bool], tuple[Equation, ...]] = {
    ("result", True): (
        ("10", _plus(1, 9)),
        ("17", _plus(11, 16)),
        ("18", {"10": 1, "17": -1}),
        ("21", {"19": 1, "20": -1}),
        ("22", {"18": 1, "21": 1}),
    ),
    ("result", False): (
        ("10", _plus(1, 9)),
        ("18", _plus(11, 16)),
        ("19", {"10": 1, "18": -1}),
        ("22", {"20": 1, "21": -1}),
        ("23", {"19": 1, "22": 1}),
        ("26", {"23": 1, "24": 1, "25": -1}),
    ),
}
_FINANCIAL: tuple[Equation, ...] = (
    ("9", _plus(1, 8)),
    ("16", _plus(10, 15)),
    ("17", {"9": 1, "16": -1}),
    ("26", _plus(18, 25)),
    ("34", _plus(27, 33)),
    ("35", {"26": 1, "34": -1}),
    ("36", {"17": 1, "35": 1, "35c": 1, "35e": 1}),
    ("43", {"37": 1, "38": 1, "39": 1, "40": -1, "41": -1, "42": -1}),
    ("44", {"36": 1, "43": 1}),
    ("48", {"44": 1, "45": 1, "46": -1, "47": 1}),
)
_OUTFLOWS = {
    ("result", True): {*_plus(11, 17), "20", "internal_out"},
    ("result", False): {*_plus(11, 18), "21", "25"},
    ("financial", True): {*_plus(10, 16), *_plus(27, 34), "40", "41", "42"},
}
_OUTFLOWS["financial", False] = _OUTFLOWS["financial", True]
_EXPENSE_TOTAL = {("result", True): "17", ("result", False): "18"}
# A row of a partial plan and the row of the overall plan it adds up to.
_RESULT_UPWARDS = {
    **{str(row): str(row) for row in range(1, 17)},
    **{"18": "17", "19": "18", "20": "19", "21": "20", "22": "21", "26": "22"},
    "24": "internal_in",
    "25": "internal_out",
}
# Cash balances: one unit prints them, for its own cash, so they do not add up.
_NOT_SUMMED = {"44", "45", "46", "47", "48"}
# Rows both statements of a unit print alike: goods and services.
_FINANCIAL_TO_RESULT = {"12": "13"}


@dataclass
class Table:
    """One printed table; outflows positive, as a release carries them."""

    statement: str
    overall: bool
    heading: str
    pages: list[int]
    rows: Cells = field(default_factory=dict)
    years: dict[int, int] = field(default_factory=dict)
    page_of: dict[str, int] = field(default_factory=dict)

    def period(self, column: int) -> int:
        return self.years.get(column, _COMMITMENT)

    def by_period(self, row: str, period: int) -> int:
        return sum(
            value
            for column, value in self.rows.get(row, {}).items()
            if self.period(column) == period
        )

    @property
    def equations(self) -> tuple[Equation, ...]:
        return _FORMS.get((self.statement, self.overall), _FINANCIAL)

    def broken(self, column: int) -> list[str]:
        """Return the totals of one column that differ by more than rounding."""
        found = []
        for total, parts in self.equations:
            if total not in self.rows:
                continue
            expected = sum(
                sign * self.rows.get(row, {}).get(column, 0) for row, sign in parts.items()
            )
            if abs(self.rows[total].get(column, 0) - expected) > 400:
                found.append(total)
        return found

    def with_cells(self, cells: dict[tuple[str, int], int]) -> Table:
        rows = {row: dict(values) for row, values in self.rows.items()}
        for (row, column), cents in cells.items():
            rows.setdefault(row, {})[column] = cents
        return Table(
            self.statement, self.overall, self.heading, self.pages, rows, self.years, self.page_of
        )


def _cents(token: str) -> int:
    whole, _, fraction = token.strip("-").replace(".", "").partition(",")
    value = int(whole) * 100 + int((fraction or "0").ljust(2, "0"))
    return -value if "-" in token else value


def _euros(cents: int) -> int:
    value = (abs(cents) + 50) // 100
    return -value if cents < 0 else value


def _decoded(words: list[Word]) -> list[Word]:
    """Undo the font of pages whose characters come out 29 code points too low."""
    if sum(any(char < " " for char in word[4]) for word in words) <= 10:
        return words
    return [
        (
            *word[:4],
            word[4]
            if _NUMBER.fullmatch(word[4])
            else "".join(chr(ord(c) + 29) if ord(c) < 0x62 else c for c in word[4]),
        )
        for word in words
    ]


@cache
def _pages(path: Path) -> dict[int, list[list[Word]]]:
    """Return the words of every page, grouped into printed lines."""
    output = subprocess.run(["pdftotext", "-tsv", str(path), "-"], check=True, capture_output=True)
    words: dict[int, list[Word]] = defaultdict(list)
    for line in output.stdout.decode("utf-8", "replace").split("\n")[1:]:
        parts = line.split("\t", 11)
        if len(parts) == 12 and parts[0] == "5":
            left, top, width, height = map(float, parts[6:10])
            words[int(parts[1])].append((left, top, width, height, parts[11]))
    pages: dict[int, list[list[Word]]] = {}
    for number, found in words.items():
        found = _decoded(found)
        lines: list[tuple[float, list[Word]]] = []
        for word in sorted(found, key=lambda item: (item[1] + item[3] / 2, item[0])):
            middle = word[1] + word[3] / 2
            if lines and abs(lines[-1][0] - middle) <= 2.6:
                lines[-1][1].append(word)
            else:
                lines.append((middle, [word]))
        pages[number] = [sorted(line) for _, line in lines]
    return pages


def _text(line: Iterable[Word]) -> str:
    return " ".join(word[4] for word in line)


def _header(lines: list[list[Word]]) -> tuple[int, dict[int, float]] | None:
    """Return the line ``1 2 3 4 ...`` and the centre of every column number."""
    for index, line in enumerate(lines):
        numbers = [(int(w[4]), w[0] + w[2] / 2) for w in line if re.fullmatch(r"\d{1,2}", w[4])]
        order = [number for number, _ in numbers]
        if order[:3] == [1, 2, 3] and len(order) >= 7 and order == sorted(order):
            return index, dict(numbers)
    return None


def _unnumbered_total(previous: str, text: str, statement: str) -> str | None:
    """Name a total printed without its row number by the row above it."""
    row = int(re.sub(r"\D", "", previous))
    if statement != "result":
        return None
    if row <= 9:
        return "10"
    if row <= 17:
        return "19" if "laufenden" in text else "18"
    if row <= 21:
        return "22" if "Finanzergebnis" in text else "23"
    return "26"


def _row_first(body: list[list[Word]], columns: dict[int, float]) -> bool:
    """Say whether the row number stands in the first column, not the second."""

    def steps(centre: float) -> int:
        seen = [
            int(re.sub(r"\D", "", w[4]))
            for line in body
            for w in line
            if _ROW.fullmatch(w[4]) and abs(w[0] + w[2] / 2 - centre) <= 14
        ]
        return sum(after - before == 1 for before, after in pairwise(seen))

    return steps(columns[1]) > steps(columns[2])


def _right_edges(lines: list[list[Word]], centres: list[float]) -> list[float] | None:
    """Return where the figures of every column end, from the lines that fill all columns."""
    full = [line for line in lines if len(line) == len(centres)]
    if full:
        return [median(w[0] + w[2] for w in column) for column in zip(*full, strict=True)]
    # A column blank on the whole page: figures end as far right of its number as elsewhere.
    ends = [w[0] + w[2] for line in lines for w in line]
    if not ends:
        return None
    offset = median(end - max(centre for centre in centres if centre <= end) for end in ends)
    return [centre + offset for centre in centres]


def _read(path: Path) -> list[Table]:
    tables: list[Table] = []
    for number, lines in sorted(_pages(path).items()):
        header = _header(lines)
        top = "\n".join(_text(line) for line in lines[: header[0]]) if header else ""
        title = re.search(r"(Teil)?([Ee]rgebnis|[Ff]inanz)plan\b", top)
        if header is None or title is None or re.search(r"B\. Invest|plan B ", top):
            continue
        index, numbers = header
        columns = {column: centre for column, centre in numbers.items() if column >= 4}
        statement = "result" if title[2].lower() == "ergebnis" else "financial"
        body = lines[index + 1 :]
        row_first = _row_first(body, numbers)
        first = min(columns.values())

        def values(line: list[Word], first: float = first) -> list[Word]:
            return [w for w in line if _NUMBER.fullmatch(w[4]) and w[0] + w[2] > first]

        order = sorted(columns)
        edges = _right_edges([values(line) for line in body], [columns[c] for c in order])
        if edges is None:
            continue

        def cells(
            found: list[Word], edges: list[float] = edges, order: list[int] = order
        ) -> dict[int, int]:
            placed = {}
            for word in found:
                right = word[0] + word[2]
                position = min(range(len(edges)), key=lambda i: abs(edges[i] - right))
                placed[order[position]] = _cents(word[4])
            return placed

        starts = any(re.match(r"(?:1 \d\d|\d\d 1) (?:\+ )?Steuern", _text(line)) for line in body)
        heading = re.sub(r"\b20\d\d\b", "", top)
        previous = tables[-1] if tables else None
        if (
            previous is not None
            and not starts
            and previous.statement == statement
            and previous.pages[-1] == number - 1
        ):
            table = previous
            table.pages.append(number)
        else:
            table = Table(statement, title[1] is None, heading, [number])
            tables.append(table)
        for line in lines[:index]:
            if "plan" in _text(line):
                continue
            for word in line:
                if re.fullmatch(r"20\d\d", word[4]):
                    centre = word[0] + word[2] / 2
                    column = min(columns, key=lambda c: abs(columns[c] - centre))
                    table.years[column] = int(word[4])
        last, memo = "0", False
        for line in body:
            text = _text(line)
            memo = memo or "achrichtlich" in text
            found = values(line)
            if memo:
                key = {"48": "internal_in", "58": "internal_out"}.get(line[0][4])
                if key and found and table.overall and statement == "result":
                    table.rows.setdefault(key, cells(found))
                continue
            centre = numbers[1 if row_first else 2]
            row = next(
                (
                    w[4]
                    for w in line
                    if _ROW.fullmatch(w[4])
                    and w not in found
                    and abs(w[0] + w[2] / 2 - centre) <= 14
                ),
                None,
            )
            if any(re.fullmatch(r"\d{7}", w[4]) for w in line):
                continue
            if row is None and row_first and found and not re.fullmatch(r"(20\d\d ?)+", text):
                row = _unnumbered_total(last, text, statement)
            elif row is not None:
                last = row
            if row is not None and found and row not in table.rows:
                table.rows[row] = cells(found)
                table.page_of[row] = number
    for table in tables:
        _turn_outflows_positive(table)
    return tables


def _turn_outflows_positive(table: Table) -> None:
    """Undo the minus sign some plans print for what goes out."""
    form = (table.statement, table.overall)
    total = table.rows.get(_EXPENSE_TOTAL.get(form, "16"), {})
    if not any(total.values()):
        total = {
            i: value
            for i, row in enumerate(_OUTFLOWS[form])
            for value in table.rows.get(row, {}).values()
        }
    if sum(value < 0 for value in total.values()) <= sum(value > 0 for value in total.values()):
        return
    for row in _OUTFLOWS[form] & set(table.rows):
        for column, value in table.rows[row].items():
            # The commitment column is printed positive in some of these tables.
            if table.period(column) != _COMMITMENT or value < 0:
                table.rows[row][column] = -value


def _department(table: Table) -> str | None:
    """Return the number of the department or budget a partial plan belongs to."""
    match = re.search(
        r"^(\d)(?: \w+)? (?:Sachbereich|Budget)"
        r"|(?:Sachbereichs-(?: /)?|Sachgebietsbudget|Budgetgruppe|Produktbudget) (?:/ )?(\d)",
        table.heading,
        re.MULTILINE,
    )
    return (match[1] or match[2]) if match else None


def _tree(
    printed: list[Table], amended: list[Table], statement: str
) -> list[tuple[int, list[int]]]:
    """Return ``(position of a plan, positions of its parts)`` for every plan with parts.

    A department's table comes before the tables of its units. The departments of
    some plans print none of their own; those with one table are their own part.
    """
    grouped: dict[str, list[int]] = defaultdict(list)
    whole = []
    for position, table in enumerate(printed):
        if table.statement != statement:
            continue
        if table.overall:
            whole.append(position)
        elif (number := _department(table)) is not None:
            grouped[number].append(position)
    pairs, leaves = [], []
    for found in grouped.values():
        if any(_adds_up([tables[position] for position in found]) for tables in (printed, amended)):
            pairs.append((found[0], found[1:]))
            leaves += found[1:]
        else:
            leaves += found
    return pairs + [(position, leaves) for position in whole]


def _adds_up(tables: list[Table]) -> bool:
    """Say whether the first table is the sum of the others in any budgeted year."""
    first, rest = tables[0], tables[1:]
    row = "10" if first.statement == "result" else "9"
    return any(
        value and value == sum(table.rows.get(row, {}).get(column, 0) for table in rest)
        for column, value in list(first.rows.get(row, {}).items())[1:]
    )


@dataclass
class Plan:
    """A budget plan as printed and as amended."""

    printed: list[Table]
    amends: list[dict[str, Any]]

    def table_of(self, amend: dict[str, Any]) -> Table:
        found = [
            table
            for table in self.printed
            if table.statement == amend["statement"]
            and amend["page"] in table.pages
            and table.overall == (amend.get("key") is None)
        ]
        assert len(found) == 1, f"{_name(amend)}: page prints {len(found)} tables of this kind"
        return found[0]

    def amended(self) -> list[Table]:
        cells: dict[int, dict[tuple[str, int], int]] = defaultdict(dict)
        for amend in self.amends:
            table = self.table_of(amend)
            key = (str(amend["row"]), amend["column"])
            cells[id(table)][key] = amend["corrected"] * 100
        return [table.with_cells(cells.get(id(table), {})) for table in self.printed]

    def by_column(self) -> dict[tuple[int, int], dict[str, dict[str, Any]]]:
        """Return the amends of every amended column: ``(position, column) -> row -> amend``."""
        found: dict[tuple[int, int], dict[str, dict[str, Any]]] = defaultdict(dict)
        for amend in self.amends:
            position = self.printed.index(self.table_of(amend))
            found[position, amend["column"]][str(amend["row"])] = amend
        return found


def _name(amend: dict[str, Any]) -> str:
    unit = f"{amend['level']} {amend.get('key', '')}".strip()
    return (
        f"{amend['plan_year']} {amend['statement']} {unit} p. {amend['page']} "
        f"row {amend['row']} column {amend['column']}"
    )


def _differences(
    tables: list[Table], tree: list[tuple[int, list[int]]]
) -> dict[tuple[int, str, int], int]:
    """Return ``(position of a plan, row, period) -> plan minus the sum of its parts``, in cents."""
    found: dict[tuple[int, str, int], int] = {}
    for position, parts in tree:
        upper = tables[position]
        for row in {row for part in parts for row in tables[part].rows}:
            target: str | None = row
            if upper.overall and upper.statement == "result":
                target = _RESULT_UPWARDS.get(row)
            if target is None or row in _NOT_SUMMED:
                continue
            for column, value in upper.rows.get(target, {}).items():
                period = upper.period(column)
                total = sum(tables[part].by_period(row, period) for part in parts)
                found[position, row, period] = value - total
    return found


def _unit(table: Table) -> str:
    """Return the heading without its title, which the two statements of a unit share."""
    return table.heading.split("\n", 1)[-1].split("\nErgebnis")[0]


def _follow(table: Table, amended: set[str], proven: set[str]) -> set[str]:
    """Return the proven rows with the totals whose amended parts are all proven."""
    found = set(proven)
    for total, parts in table.equations:  # a form's totals come after what they add up
        changed = amended & set(parts)
        if total in amended and changed and changed <= found:
            found.add(total)
    return found


def _in_next_plan(table: Table, department: bool, following: list[Table]) -> Table | None:
    """Return the table of the same unit in the next year's plan, if it prints one."""
    found = [
        other
        for other in following
        if other.statement == table.statement and other.overall == table.overall
    ]
    budget = re.search(r"Budgetgruppe (\d{4})", table.heading)
    if table.overall:
        pass
    elif department or table.heading.count("Sachbereichs-"):
        found = [
            other
            for other in found
            if "Sachbereichs-" in other.heading and _department(other) == _department(table)
        ]
    elif budget:
        found = [other for other in found if re.search(rf"{budget[0]}\b", other.heading)]
    else:
        found = [other for other in found if _product(other) == _product(table) is not None]
        if len(found) > 1:  # a product of several departments
            found = [other for other in found if _department(other) == _department(table)]
    return found[0] if found else None


def _product(table: Table) -> str | None:
    """Return the three digits of a table's product group."""
    match = re.search(
        r"^Produktgruppe (\d)(\d)(\d)\b|^(\d)\.(\d)\.(\d)\b", table.heading, re.MULTILINE
    )
    return "".join(filter(None, match.groups())) if match else None


def _named_by_next_plan(
    before: Table, after: Table, other: Table | None, amended: set[str], year: int
) -> set[str]:
    """Return the amended rows of a year whose amounts the next plan prints or implies."""
    if other is None:
        return set()
    named = {
        row
        for row in amended
        if other.by_period(row, year) == after.by_period(row, year) != before.by_period(row, year)
    }
    named = _follow(after, amended, named)
    # A total named by the next plan settles the one amended part it leaves open.
    for total, parts in after.equations:
        missing = amended & set(parts) - named
        if total in named and len(missing) == 1:
            named |= missing
    return named


def _broken_carry(table: Table, column: int, amended: set[str]) -> bool:
    """Say whether an amended cash balance differs from its neighbour year's."""
    year = table.period(column)
    if table.statement != "financial" or year == _COMMITMENT or not amended & {"45", "48"}:
        return False
    return any(
        {opening, opening - 1} <= set(table.years.values())
        and abs(table.by_period("45", opening) - table.by_period("48", opening - 1)) > 100
        for opening in (year, year + 1)
    )


def _unproven(plan: Plan, following: list[Table]) -> list[str]:
    """Return every amend that contradicts a printed figure, or that none proves."""
    after = plan.amended()
    columns = plan.by_column()
    trees = {}
    differences = {}
    for statement in {amend["statement"] for amend in plan.amends}:
        trees[statement] = _tree(plan.printed, after, statement)
        differences[statement] = tuple(
            _differences(tables, trees[statement]) for tables in (plan.printed, after)
        )
    results = {_unit(table): table for table in after if table.statement == "result"}
    problems = []
    own_year = plan.amends[0]["plan_year"]
    settled: dict[tuple[int, str], int] = {}  # what was corrected in the plan's own year
    # The plan's own year first: the years after it lean on it.
    for (position, column), amends in sorted(
        columns.items(), key=lambda item: plan.printed[item[0][0]].period(item[0][1]) != own_year
    ):
        table, amended = plan.printed[position], after[position]
        period, rows = table.period(column), set(amends)
        known = len(problems)
        broken = amended.broken(column)
        if broken:
            problems += [f"{_name(amend)}: {broken} do not hold" for amend in amends.values()]
            continue
        proven, elsewhere = set(), set()
        change = {
            row: amended.rows[row][column] - table.rows.get(row, {}).get(column, 0) for row in rows
        }
        problems += [
            f"{_name(amend)}: changes nothing"
            for row, amend in amends.items()
            if _euros(table.rows.get(row, {}).get(column, 1)) == amend["corrected"]
        ]
        # Results of an earlier year may differ from their sum: that proves nothing there.
        planned = period == _COMMITMENT or period >= own_year - 1
        related = {
            upper
            for upper, parts in trees[table.statement]
            if position == upper or position in parts
        }
        before_all, after_all = differences[table.statement]
        for row, amend in amends.items():
            # The partial plans against the plans above them.
            lower = {row}
            if table.overall and table.statement == "result":
                lower = {low for low, high in _RESULT_UPWARDS.items() if high == row}
            for key, before in before_all.items():
                if key[0] not in related or key[1] not in lower or key[2] != period:
                    continue
                # The cell itself has to close the gap: without it, the gap is open.
                moved = change[row] if key[0] == position else -change[row]
                closes = moved * before < 0 and abs(after_all[key] - moved) > 300
                if planned and closes and abs(before) > 300 and abs(after_all[key]) <= 300:
                    proven.add(row)
                if abs(before) <= 300 and abs(after_all[key]) > 300:
                    problems.append(f"{_name(amend)}: contradicts the plan of p. {table.pages[0]}")
            # The other statement of the same unit.
            partner = results.get(_unit(table)) if table.statement == "financial" else None
            if partner is not None and row in _FINANCIAL_TO_RESULT and not table.overall:
                expected = partner.by_period(_FINANCIAL_TO_RESULT[row], period)
                if amended.by_period(row, period) == expected != table.by_period(row, period):
                    elsewhere.add(row)
        # The table's own totals: one that did not hold proves the only open cell in it.
        proven = _follow(table, rows, proven | elsewhere)
        for total, parts in table.equations:
            open_cells = rows & {total, *parts} - proven
            if total in table.broken(column) and len(open_cells) == 1:
                proven = _follow(table, rows, proven | open_cells)
        problems += [f"{_name(amends[row])}: no proof" for row in rows - proven]
        if _broken_carry(amended, column, rows):
            problems.append(f"p. {table.pages[-1]}: cash is not carried over to the next year")
        # A table whose totals hold as printed does not say itself that it is wrong. In
        # the plan's own year the next plan has to name the corrected amounts, unless the
        # other statement does; a later year needs the same correction in the own year.
        if not table.broken(column) and period == own_year:
            department = any(position == upper for upper, _ in trees[table.statement])
            other = _in_next_plan(table, department, following)
            named = _named_by_next_plan(table, amended, other, rows, period)
            missing = rows - named - _follow(table, rows, elsewhere)
            problems += [f"{_name(amends[row])}: not in the next plan" for row in missing]
        if not table.broken(column) and period not in (_COMMITMENT, own_year):
            problems += [
                f"{_name(amends[row])}: not corrected in {own_year}"
                for row in rows
                if settled.get((position, row), 0) * change[row] <= 0
            ]
        if period == own_year and len(problems) == known:
            settled |= {(position, row): change[row] for row in rows}
    return problems


@cache
def _tables(path: Path) -> list[Table]:
    return _read(path)


def _plan_file(archive: Path, year: int) -> Path:
    found = [p for p in archive.rglob("*.pdf") if p.stem.lower() == f"haushaltsplan_{year}"]
    assert len(found) == 1, f"{len(found)} files for the plan of {year}"
    return found[0]


def _following(archive: Path, year: int) -> list[Table]:
    """Return the tables of the next year's plan, none if there is no such plan yet."""
    found = [p for p in archive.rglob("*.pdf") if p.stem.lower() == f"haushaltsplan_{year + 1}"]
    return _tables(_plan_file(archive, year + 1)) if found else []


def _entries(instance: Path) -> dict[str, list[dict[str, Any]]]:
    return tomllib.loads((instance / "corrections.toml").read_text(encoding="utf-8"))


def _plan(archive: Path, instance: Path, year: int) -> Plan:
    amends = [entry for entry in _entries(instance)["amend"] if entry["plan_year"] == year]
    return Plan(_tables(_plan_file(archive, year)), amends)


def _amended_years() -> list[int]:
    instances = Path(__file__).resolve().parents[4] / "instances"
    return sorted(
        {
            entry["plan_year"]
            for path in instances.glob("*/corrections.toml")
            for entry in tomllib.loads(path.read_text(encoding="utf-8")).get("amend", ())
        }
    )


def _misquoted(plan: Plan) -> list[str]:
    """Return the amends whose printed value does not stand on the page they name."""
    found = []
    for amend in plan.amends:
        table, row = plan.table_of(amend), str(amend["row"])
        printed = table.rows.get(row, {}).get(amend["column"])
        quoted = (None if printed is None else _euros(printed)) == amend.get("printed")
        if not quoted or table.page_of.get(row) != amend["page"]:
            found.append(_name(amend))
    return found


@pytest.mark.timeout(60)
@pytest.mark.parametrize("year", _amended_years())
def test_every_amend_quotes_the_page_and_is_proven(
    archive: Path, instance_with_corrections: Path, year: int
) -> None:
    """The printed value stands on the named page, and printed figures prove ours."""
    plan = _plan(archive, instance_with_corrections, year)
    assert _misquoted(plan) == []
    # The right table, but another of its pages: for blank cells too.
    for position, amend in enumerate(plan.amends):
        others = [page for page in plan.table_of(amend).pages if page != amend["page"]]
        if others:
            moved = [dict(entry) for entry in plan.amends]
            moved[position]["page"] = others[0]
            assert _misquoted(Plan(plan.printed, moved)) == [_name(moved[position])]
    assert _unproven(plan, _following(archive, year)) == []


def test_the_latest_plan_has_none_after_it(archive: Path) -> None:
    """An amend in the newest plan is checked without a next one, not with a crash."""
    years = [int(p.stem[-4:]) for p in archive.rglob("*.pdf") if re.search(r"plan_\d{4}$", p.stem)]
    assert _following(archive, max(years)) == []


def _moved(table: Table, column: int, changes: dict[str, int]) -> dict[str, int]:
    """Return the cells of a column after some change, with every total following along."""
    moved = dict(changes)
    for total, parts in table.equations:
        change = sum(sign * moved.get(row, 0) for row, sign in parts.items())
        if change and total in table.rows:
            moved[total] = moved.get(total, 0) + change
    return {row: table.rows[row].get(column, 0) + change for row, change in moved.items() if change}


def _forged(plan: Plan) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Yield lists of amends that hide a false amount from the totals of its own table."""
    after = plan.amended()
    seen = set()
    for amend in plan.amends:
        position, column = plan.printed.index(plan.table_of(amend)), amend["column"]
        if position in seen:
            continue
        seen.add(position)
        table = after[position]
        totals = {total for total, _ in table.equations}
        amended = {
            str(entry["row"])
            for entry in plan.amends
            if entry["column"] == column and plan.table_of(entry) is plan.printed[position]
        }
        base = [
            [row for row in parts if row not in totals and column in table.rows.get(row, {})]
            for _, parts in table.equations
        ]
        # An amount moved with every total that follows from it, amended before or not.
        moves = [
            {row: 500_000} for rows in base for row in rows if row in amended or row == rows[0]
        ]
        # The same amount added to one row and taken from its neighbour: no total moves.
        moves += [{rows[0]: 500_000, rows[1]: -500_000} for rows in base if len(rows) > 1]
        for changes in moves:
            cells = _moved(table, column, changes)
            kept = [
                entry
                for entry in plan.amends
                if entry["column"] != column
                or str(entry["row"]) not in cells
                or plan.table_of(entry) is not plan.printed[position]
            ]
            forged = [
                {
                    **amend,
                    "row": row,
                    "page": table.page_of.get(row, table.pages[0]),
                    "corrected": _euros(cents),
                }
                for row, cents in cells.items()
            ]
            yield f"{_name(amend)}: {changes}", kept + forged


def _as_amends(
    plan: Plan, table: Table, column: int, cells: dict[str, int]
) -> list[dict[str, Any]]:
    """Return forged entries that set the cells of one column."""
    return [
        {
            "plan_year": plan.amends[0]["plan_year"],
            "statement": table.statement,
            "level": "Forged",
            **({} if table.overall else {"key": "?"}),
            "page": table.page_of.get(row, table.pages[0]),
            "row": row,
            "column": column,
            "corrected": _euros(cents),
        }
        for row, cents in cells.items()
    ]


def _forged_elsewhere(plan: Plan) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Yield lists of amends that hide a false amount behind a true correction of a sum."""
    after, own_year = plan.amended(), plan.amends[0]["plan_year"]
    columns = plan.by_column()
    done = set()
    for (position, column), amends in columns.items():
        table = plan.printed[position]
        period, row = table.period(column), next(iter(amends))
        tree = _tree(plan.printed, after, table.statement)
        above = [(upper, parts) for upper, parts in tree if position == upper or position in parts]
        if position not in done and above:
            done.add(position)
            upper, parts = above[0]
            low = row
            if plan.printed[upper].overall and table.statement == "result" and position == upper:
                low = next(low for low, high in _RESULT_UPWARDS.items() if high == row)
            untouched = [
                (part, c)
                for part in parts
                for c in plan.printed[part].rows.get(low, {})
                if plan.printed[part].period(c) == period and (part, c) not in columns
            ]
            # Two units of one plan, moved against each other: their sum stays.
            pair = list(zip(untouched[:2], (50_000_000, -50_000_000), strict=False))
            offset = [
                entry
                for (part, c), change in pair
                for entry in _as_amends(
                    plan, plan.printed[part], c, _moved(plan.printed[part], c, {low: change})
                )
            ]
            if len(pair) == 2:
                yield f"{_name(amends[row])}: two units offset", [*plan.amends, *offset]
            # An entry that changes nothing, beside a correction that settles the sum.
            for part, c in untouched[:1]:
                same = {low: plan.printed[part].rows[low][c]}
                idle = _as_amends(plan, plan.printed[part], c, same)
                yield f"{_name(amends[row])}: changes nothing", [*plan.amends, *idle]
        # The correction on the wrong side of the sum: in a unit that adds up, or above it.
        if table.statement != "result" or period < own_year - 1 or len(above) != 1:
            continue
        upper, parts = above[0]
        if not plan.printed[upper].overall or table.broken(column):
            continue
        totals = {total for total, _ in table.equations}
        changes = {
            row: after[position].rows[row][column] - table.rows[row].get(column, 0)
            for row in amends
            if row not in totals
        }
        if position == upper:  # the last unit that no department stands above
            inner = {part for u, below in tree if u != upper for part in below}
            other = plan.printed[max(set(parts) - inner - {u for u, _ in tree})]
            lows = {high: low for low, high in _RESULT_UPWARDS.items()}
            moved = {lows[row]: -change for row, change in changes.items()}
        else:
            other = plan.printed[upper]
            moved = {_RESULT_UPWARDS[row]: -change for row, change in changes.items()}
        there = next(c for c, year in other.years.items() if year == period)
        kept = [entry for entry in plan.amends if entry not in amends.values()]
        wrong = _as_amends(plan, other, there, _moved(other, there, moved))
        yield f"{_name(amends[row])}: moved to p. {other.pages[0]}", kept + wrong
    # Results of an earlier year, amended to what the units add up to.
    for upper, parts in _tree(plan.printed, after, "result"):
        table = plan.printed[upper]
        for column, year in table.years.items():
            if not table.overall or year >= own_year - 1:
                continue
            totals = {total for total, _ in table.equations}
            gaps = {
                high: sum(after[part].by_period(low, year) for part in parts)
                - table.rows[high][column]
                for low, high in _RESULT_UPWARDS.items()
                if high not in totals and high in table.rows
            }
            gaps = {row: gap for row, gap in gaps.items() if abs(gap) > 300}
            if gaps:
                cells = _moved(table, column, gaps)
                forged = _as_amends(plan, table, column, cells)
                yield f"results of {year} set to the sum of the units", [*plan.amends, *forged]


@pytest.mark.timeout(120)
@pytest.mark.parametrize("year", _amended_years())
def test_an_amend_without_proof_is_found(
    archive: Path, instance_with_corrections: Path, year: int
) -> None:
    """Changing any corrected amount, or inventing an entry, does not pass unnoticed."""
    plan = _plan(archive, instance_with_corrections, year)
    following = _following(archive, year)

    def passes(amends: list[dict[str, Any]]) -> bool:
        return not _unproven(Plan(plan.printed, amends), following)

    groups: dict[str, int] = {}
    for position, amend in enumerate(plan.amends):
        groups.setdefault(str(amend.get("group", position)), position)
    for position in groups.values():
        changed = [dict(entry) for entry in plan.amends]
        changed[position]["corrected"] += 1_000
        assert not passes(changed), _name(changed[position])
    forged = [*_forged(plan), *_forged_elsewhere(plan)]
    unnoticed = [name for name, amends in forged if passes(amends)]
    assert unnoticed == []


def _not_contained(plan: Plan) -> tuple[int, list[str]]:
    """Return how many cells of plans set to 0 were checked, and those no other unit holds."""
    zeroed: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for amend in plan.amends:
        if amend["statement"] == "financial":
            zeroed[plan.printed.index(plan.table_of(amend))].append(amend)
    # A plan is set to 0 when that is what its amends mostly do; then all must.
    zeroed = {
        position: amends
        for position, amends in zeroed.items()
        if 2 * sum(amend["corrected"] == 0 for amend in amends) > len(amends)
    }
    problems = []
    after, own_year = plan.amended(), plan.amends[0]["plan_year"]
    for position, amends in zeroed.items():
        table = plan.printed[position]
        amended = {(str(amend["row"]), amend["column"]) for amend in amends}
        if any(table.period(column) == own_year for _, column in amended):
            # The unit has no plan any more: nothing planned may be left in it.
            problems += [
                f"p. {table.page_of[row]} row {row} column {column}: left standing"
                for row, cells in after[position].rows.items()
                for column, cents in cells.items()
                if cents and (row, column) not in amended
                if table.period(column) == _COMMITMENT or table.period(column) >= own_year
            ]
        financial = [
            other
            for index, other in enumerate(plan.printed)
            if index != position and other.statement == "financial"
        ]
        # The other unit with this product; without one, the plan of the whole budget.
        product = _product(table)
        twins = [
            other
            for other in financial
            if product is not None and not other.overall and _product(other) == product
        ]
        [other] = twins or [other for other in financial if other.overall]
        for amend in amends:
            row, column = str(amend["row"]), amend["column"]
            here, there = table.rows[row][column], other.rows[row][column]
            if amend["row"] <= 17 or table.period(column) == _COMMITMENT:
                contained = here == there
            else:  # investments: part of a larger amount, never more than it
                contained = abs(here) <= abs(there) and here * there > 0
            if not contained or amend["corrected"] != 0:
                problems.append(_name(amend))
    return sum(map(len, zeroed.values())), problems


@pytest.mark.timeout(120)
def test_a_plan_set_to_nought_is_contained_in_another_unit(
    archive: Path, instance_with_corrections: Path
) -> None:
    """No money disappears where a unit's whole financial plan is amended to 0."""
    checked = 0
    for year in _amended_years():
        plan = _plan(archive, instance_with_corrections, year)
        cells, problems = _not_contained(plan)
        assert problems == []
        checked += cells
        if cells:
            # The same without the names of their groups.
            ungrouped = [{k: v for k, v in e.items() if k != "group"} for e in plan.amends]
            assert _not_contained(Plan(plan.printed, ungrouped)) == (cells, [])
        if cells > 1:
            # One amount left standing in a plan that is otherwise 0.
            amends = [dict(entry) for entry in plan.amends]
            last = [e for e in amends if e["statement"] == "financial" and e["corrected"] == 0][-1]
            last["corrected"] = 500_000
            assert _not_contained(Plan(plan.printed, amends))[1] == [_name(last)]
            # A whole column left standing, and the plan above raised to match it.
            position = plan.printed.index(plan.table_of(last))
            table, after = plan.printed[position], plan.amended()
            column = next(c for c in table.rows["34"] if table.period(c) == _COMMITMENT)
            left = [
                entry
                for entry in plan.amends
                if entry["column"] != column or plan.table_of(entry) is not table
            ]
            upper = next(
                above
                for above, parts in _tree(plan.printed, after, "financial")
                if position in parts and not plan.printed[above].overall
            )
            raised = {"29": table.rows["29"][column]}
            forged = _as_amends(
                plan, plan.printed[upper], column, _moved(plan.printed[upper], column, raised)
            )
            hidden = Plan(plan.printed, [*left, *forged])
            assert _unproven(hidden, _following(archive, year)) or _not_contained(hidden)[1]
    assert checked > 0


@pytest.mark.timeout(60)
def test_held_back_tables_print_the_whole_budget(
    archive: Path, instance_with_corrections: Path
) -> None:
    """Any remaining hold_back entry for holding the whole budget equals the overall plan."""
    entries = _entries(instance_with_corrections).get("hold_back", ())
    for entry in entries:
        tables = _tables(_plan_file(archive, entry["plan_year"]))
        held = [
            table
            for table in tables
            if not table.overall
            and re.search(rf"^{entry['level']} {entry['key']}\b", table.heading, re.MULTILINE)
        ]
        assert {table.statement for table in held} == {"result", "financial"}
        for table in held:
            overall = next(t for t in tables if t.overall and t.statement == table.statement)
            pairs = (
                _RESULT_UPWARDS
                if table.statement == "result"
                else {str(row): str(row) for row in range(1, 37)}
            )
            for row, target in pairs.items():
                for column, value in table.rows.get(row, {}).items():
                    if (year := table.period(column)) == _COMMITMENT:
                        continue
                    expected = overall.by_period(target, year)
                    if (table.statement, row) == ("financial", "36"):
                        # Money held for others stands in the overall plan only.
                        expected -= sum(overall.by_period(extra, year) for extra in ("35c", "35e"))
                    assert abs(value - expected) <= 100, (entry["key"], row, year)


@pytest.mark.timeout(60)
def test_zero_table_entries_are_proven_by_overall_parent_and_overviews(
    archive: Path, instance_with_corrections: Path
) -> None:
    """Every [[zero_table]] entry prints the overall plan and leaves 0 under its parent and overviews."""
    entries = _entries(instance_with_corrections).get("zero_table", ())
    assert entries
    by_year_stmt: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        by_year_stmt[(entry["plan_year"], entry["statement"])].append(entry)

    for (year, statement), group_entries in sorted(by_year_stmt.items()):
        path = _plan_file(archive, year)
        tables = _tables(path)
        pages = _pages(path)
        overall = next(t for t in tables if t.overall and t.statement == statement)
        pairs = (
            _RESULT_UPWARDS
            if statement == "result"
            else {str(row): str(row) for row in range(1, 37)}
        )

        zero_positions: set[int] = set()
        zero_by_pos: dict[int, dict[str, Any]] = {}
        for entry in group_entries:
            matched = [
                pos
                for pos, table in enumerate(tables)
                if not table.overall
                and table.statement == statement
                and table.pages == entry["pages"]
                and re.search(rf"^{entry['level']} {entry['key']}\b", table.heading, re.MULTILINE)
            ]
            assert len(matched) == 1, f"expected unique table for {entry}"
            pos = matched[0]
            zero_positions.add(pos)
            zero_by_pos[pos] = entry
            table = tables[pos]

            # Half 1: printed table equals overall plan on all mapped rows and shared columns.
            for row, target in pairs.items():
                for column, value in table.rows.get(row, {}).items():
                    if (period := table.period(column)) == _COMMITMENT:
                        continue
                    expected = overall.by_period(target, period)
                    if (statement, row) == ("financial", "36"):
                        expected -= sum(
                            overall.by_period(extra, period) for extra in ("35c", "35e")
                        )
                    assert abs(value - expected) <= 100, (entry["key"], statement, row, period)

            # Overview pages print 0 across every numeric column for this unit key.
            for ov_page in entry.get("overview_pages", ()):
                ov_lines = pages.get(ov_page, ())
                matching_rows = [line for line in ov_lines if line and line[0][4] == entry["key"]]
                assert matching_rows, f"key {entry['key']} not found on overview p. {ov_page}"
                for line in matching_rows:
                    nums = [_cents(w[4]) for w in line[1:] if _NUMBER.fullmatch(w[4])]
                    assert nums, f"no numeric columns for {entry['key']} on overview p. {ov_page}"
                    assert all(v == 0 for v in nums), (
                        f"non-zero overview figure for {entry['key']} on p. {ov_page}: {nums}"
                    )

        # Half 2: parent department less all non-zeroed children equals 0 in every plan & VE col.
        by_dept: dict[str, list[int]] = defaultdict(list)
        for pos, table in enumerate(tables):
            if (
                not table.overall
                and table.statement == statement
                and (dept := _department(table)) is not None
            ):
                by_dept[dept].append(pos)
        for pos, entry in zero_by_pos.items():
            dept = _department(tables[pos])
            assert dept is not None
            dept_tables = by_dept[dept]
            parent_table = tables[dept_tables[0]]
            other_children = [tables[p] for p in dept_tables[1:] if p not in zero_positions]
            assert other_children
            for row, cells in parent_table.rows.items():
                if row in _NOT_SUMMED:
                    continue
                for column, parent_val in cells.items():
                    period = parent_table.period(column)
                    if period != _COMMITMENT and period < year - 1:
                        # Historical actual column must be backed by overview_pages.
                        assert entry.get("overview_pages"), (
                            f"{entry['key']} needs overview_pages for historical {period}"
                        )
                        continue
                    children_sum = sum(child.by_period(row, period) for child in other_children)
                    assert parent_val == children_sum, (
                        entry["key"],
                        statement,
                        row,
                        period,
                        parent_val,
                        children_sum,
                    )


@pytest.mark.timeout(60)
def test_refiled_tables_belong_to_the_unit_of_the_next_page(
    archive: Path, instance_with_corrections: Path
) -> None:
    """The financial plan that follows a refiled table names its unit and repeats its fees."""
    entries = _entries(instance_with_corrections)["refile"]
    assert entries
    for entry in entries:
        tables = _tables(_plan_file(archive, entry["plan_year"]))
        [table] = [t for t in tables if t.pages[0] == entry["page"]]
        following = next(t for t in tables if t.pages[0] == entry["page"] + 1)
        code = re.compile(r"^(\d)\.(\d)\.(\d)\b", re.MULTILINE)
        own, next_code = code.search(table.heading), code.search(following.heading)
        assert own is not None
        assert next_code is not None
        assert "".join(next_code.groups()) == entry["key"] != "".join(own.groups())
        # Fees of the coming years come in as they are booked.
        years = sorted(table.years.values())[1:]
        assert years
        for year in years:
            assert table.by_period("4", year) == following.by_period("4", year) != 0


def _unit_table(tables: list[Table], entry: dict[str, Any], statement: str = "result") -> Table:
    level = re.escape(entry["level"].split()[0])
    found = [
        table
        for table in tables
        if table.statement == statement
        and re.search(rf"^{level} (?:/ )?{entry['key']}\b", table.heading, re.MULTILINE)
    ]
    assert found, f"{entry['level']} {entry['key']} has no {statement} plan"
    return found[0]


def _listed_results(path: Path, key: str, code: str, year: int) -> list[int]:
    """Return a year's results of a unit's product with this code, from the list of products.

    A line of the list names the product's number, which starts with the unit's
    key, its code, and one result for every year in the head of the page.
    """
    found = []
    for lines in _pages(path).values():
        years: list[int] = []
        for line in lines:
            words = [word[4] for word in line]
            head = [int(word) for word in words if re.fullmatch(r"20\d\d", word)]
            if len(head) >= 4 and head == list(range(head[0], head[0] + len(head))):
                years = head
            elif words[0].isdigit() and words[0].startswith(key) and words[1:2] == [code]:
                results = [_cents(word) for word in words[2:] if _NUMBER.fullmatch(word)]
                if year in years and len(results) == len(years):
                    found.append(results[years.index(year)])
    return found


def _unfounded_codes(archive: Path, entries: list[dict[str, Any]]) -> list[str]:
    """Return the assigned units whose code no plan shows."""
    problems = []
    before: dict[tuple[str, int], Table] = {}
    for entry in sorted(entries, key=lambda entry: entry["plan_year"]):
        year = entry["plan_year"]
        path = _plan_file(archive, year)
        table = _unit_table(_tables(path), entry)
        previous = before.get((entry["code"], year - 1))
        if previous is None:
            result = table.by_period("26", year)
            listed = _listed_results(path, entry["key"], entry["code"], year)
            founded = result != 0 and any(0.98 <= cents / result <= 1 for cents in listed)
        else:
            founded = all(
                table.by_period(row, year - 1) == previous.by_period(row, year - 1) != 0
                for row in ("10", "18", "26")
            )
        if not founded:
            problems.append(f"{year} {entry['level']} {entry['key']}: {entry['code']}")
            continue
        before[entry["code"], year] = table
    return problems


def _unit_with_one_product(archive: Path, year: int, but: set[str]) -> dict[str, Any]:
    """Return a unit of a plan whose list of products names one code for all of it."""
    path = _plan_file(archive, year)
    for lines in _pages(path).values():
        for line in lines:
            words = [word[4] for word in line]
            if len(words) < 3 or not re.fullmatch(r"\d{6}", words[0]):
                continue
            if not re.fullmatch(r"\d\.\d\.\d\.\d\d", words[1]) or words[1] in but:
                continue
            entry = {"plan_year": year, "level": "Budgetgruppe", "key": words[0][:4]}
            try:
                result = _unit_table(_tables(path), entry).by_period("26", year)
            except AssertionError:
                continue
            if result and result in {_cents(word) for word in words if _NUMBER.fullmatch(word)}:
                return {**entry, "code": words[1]}
    raise AssertionError(f"no unit with one product in the plan of {year}")


@pytest.mark.timeout(60)
def test_assigned_codes_follow_from_the_plans(
    archive: Path, instance_with_corrections: Path
) -> None:
    """The first assigned unit is nearly all its code; the later ones continue its figures."""
    entries = _entries(instance_with_corrections)["assign"]
    assert entries
    assert _unfounded_codes(archive, entries) == []
    # A second code beside the first, and the same unit under the wrong one.
    codes = {entry["code"] for entry in entries}
    second = _unit_with_one_product(archive, min(e["plan_year"] for e in entries), codes)
    assert _unfounded_codes(archive, [*entries, second]) == []
    wrong = {**second, "code": entries[0]["code"]}
    assert len(_unfounded_codes(archive, [wrong])) == 1
    # Every other code the first plan lists, under all assigned units.
    first = min(entries, key=lambda entry: entry["plan_year"])
    path = _plan_file(archive, first["plan_year"])
    code = re.compile(r"\d\.\d\.\d\.\d\d")
    listed = {w[4] for lines in _pages(path).values() for line in lines for w in line}
    for other in sorted(filter(code.fullmatch, listed - codes)):
        assert _unfounded_codes(archive, [{**entry, "code": other} for entry in entries]), other
    # The assigned code under every other unit, one without any amount included.
    units = {
        match[1]
        for table in _tables(path)
        if (match := re.search(r"^Budgetgruppe (\d{4})", table.heading, re.MULTILINE))
    }
    for key in sorted(units):
        entry = {**first, "level": "Budgetgruppe", "key": key}
        assert _unfounded_codes(archive, [entry]), key


@cache
def _supplement_rows(
    archive: Path, year: int, number: int, key: str, statement: str
) -> dict[tuple[str, int], int]:
    """Return the previous amounts of a supplement's unit: ``(row, period) -> euros``."""
    pattern = f"{number}._*Nachtragshaushaltsplan_{year}*.pdf"
    for path in sorted(archive.rglob(pattern)):
        for table in _drawn_tables(path):
            if table.statement == statement and table.unit is not None and table.unit.key == key:
                periods = {
                    column.number: _COMMITMENT if column.kind == "commitment" else year
                    for column in table.columns
                    if column.part == "previous"
                }
                return {
                    (str(row), period): printed.amounts.get(column, 0)
                    for row, printed in table.rows.items()
                    for column, period in periods.items()
                }
    raise AssertionError(f"no {statement} plan of {key} in {pattern}")


@cache
def _drawn_tables(path: Path) -> list[Any]:
    return list(read_pdf(path, profile=get_state_profile("SH"))[0].tables)


def _wrong_shares(archive: Path, entries: list[dict[str, Any]]) -> list[str]:
    """Return what contradicts the share of a unit that a supplement leaves alone."""
    problems = []
    for entry in entries:
        year = entry["plan_year"]
        path = _plan_file(archive, year)
        level, _, key = entry["plan_slug"].rpartition("-")
        unit = {"level": level.capitalize(), "key": key}
        table = _unit_table(_tables(path), unit, entry["statement"])
        # Row by row: the plan's amount less what the supplement calls the previous one.
        previous = _supplement_rows(
            archive, year, entry["supplement"], entry["supplement_key"], entry["statement"]
        )
        inserted = max(int(row) for row, _ in previous) - max(
            int(row) for row in table.rows if row.isdigit()
        )
        totals = {total for total, _ in table.equations}
        rows = sorted({row for _, parts in table.equations for row in parts} - totals)
        for row in rows:
            # The form of the supplements has one row more, below the expenses.
            theirs = str(int(row) + inserted) if row.isdigit() and int(row) > 17 else row
            for period in {period for _, period in previous}:
                left = _euros(table.by_period(row, period)) - previous.get((theirs, period), 0)
                stated = entry["unamended_rows"].get(row, 0) if period == year else 0
                if left != stated:
                    problems.append(f"{entry['statement']} row {row}: {left}, not {stated}")
        if set(entry["unamended_rows"]) - set(rows):
            problems.append(f"{entry['statement']}: a row that is no amount of its own")
        if entry["statement"] != "result":
            continue
        # The plan itself prints the deficit of the amended part.
        name = re.search(rf"{key} (\w+)", table.heading)
        assert name is not None
        share = sum(entry["unamended_rows"].values()) * 100
        need = -table.by_period("19", year) - share
        if not any(
            line[0][4] == name[1]
            and need in {_cents(w[4]) for w in line if _NUMBER.fullmatch(w[4])}
            for lines in _pages(path).values()
            for line in lines
        ):
            problems.append(f"{name[1]}: {_euros(need)} is printed nowhere")
    return problems


def _shares(instance: Path) -> list[dict[str, Any]]:
    return [entry for entry in _entries(instance)["supplement_unit"] if entry.get("partial")]


@pytest.mark.timeout(240)
def test_share_a_supplement_leaves_alone_is_printed(
    archive: Path, instance_with_corrections: Path
) -> None:
    """A combined unit less the unamended share is the amount the plan prints for the rest."""
    entries = _shares(instance_with_corrections)
    assert entries
    assert _wrong_shares(archive, entries) == []


@pytest.mark.timeout(240)
def test_a_share_in_the_wrong_rows_is_found(archive: Path, instance_with_corrections: Path) -> None:
    """The right sum in the wrong rows does not pass, in either statement."""
    for entry in _shares(instance_with_corrections):
        first, *others = entry["unamended_rows"]
        assert others
        split = {first: sum(entry["unamended_rows"].values()), **dict.fromkeys(others, 0)}
        assert _wrong_shares(archive, [{**entry, "unamended_rows": split}]), entry["statement"]
