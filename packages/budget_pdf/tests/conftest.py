"""Synthetic budget pages and PDFs for the tests: no page of a real budget.

Originals are archived, never served (AGENTS.md), and a test fixture in a
public repository would serve one. So the tests build what they read: pages
of words at the positions the plans 2021 to 2026 use, with invented
amounts whose totals are computed here, and small PDFs whose one font, like
the 2026 plan's, carries no ToUnicode map.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from pathlib import Path

import pytest

from budget_pdf.text import Line, Page, Word, glyph_map
from haushaltsrecht.forms import RULES, Rule

WIDTH = 4.5
HEIGHT = 8.0
SPACING = 53.0


def german(amount: int) -> str:
    """Format an amount the way the plans print it: 1.234.567, -800."""
    return f"{amount:,}".replace(",", ".")


def german_cents(cents: int) -> str:
    """Format a cent amount as annual accounts print it: 1.234.567,89 or 800,50-."""
    negative = cents < 0
    euros, rem = divmod(abs(cents), 100)
    text = f"{euros:,}".replace(",", ".") + f",{rem:02d}"
    return f"{text}-" if negative else text


def complete(statement: str, base: int = 100) -> dict[int, list[int]]:
    """Return a table's rows with invented amounts and totals that hold.

    Every component row gets its own amounts; every total row is computed
    with the form's rules, so the table passes its check exactly.
    """
    columns = 6 if statement == "result" else 7
    rules = [r for r in RULES[statement] if not r.optional]
    last = max(r.total for r in rules)
    rows: dict[int, list[int]] = {}
    for number in range(1, last + 1):
        if all(number != r.total for r in rules):
            rows[number] = [base * number + 7 * column for column in range(columns)]
    for rule in rules:
        rows[rule.total] = [
            sum(rows[n][c] for n in rule.plus) - sum(rows[n][c] for n in rule.minus)
            for c in range(columns)
        ]
    return dict(sorted(rows.items()))


class Sheet:
    """Builds the pages of one partial plan, word by word, at real positions."""

    def __init__(
        self,
        statement: str = "result",
        year: int = 2026,
        units: tuple[tuple[str, ...], ...] = (
            ("Produktbudget", "120101", "1.1.1.20", "Haupt- und Personalamt"),
        ),
    ) -> None:
        self.statement = statement
        self.year = year
        self.units = units
        if statement == "result":
            self.heads = [("Ergebnis", str(year - 2))] + [
                ("Ansatz", str(year + k)) for k in range(-1, 4)
            ]
        else:
            self.heads = [("Ergebnis", str(year - 2)), ("Ansatz", str(year - 1))]
            self.heads += [("Ansatz", str(year)), ("Verpfl.", "Erm.")]
            self.heads += [("Ansatz", str(year + k)) for k in range(1, 4)]
        self.first = 274.0 if statement == "result" else 222.0
        self.body: list[tuple[float, list[Word]]] = []
        self.y = 670.0

    def centre(self, column: int) -> float:
        """Return the centre of a column, numbered as the page numbers it."""
        return {1: 39.0, 2: 57.0, 3: 119.0}.get(column, self.first + SPACING * (column - 4))

    @staticmethod
    def word(x0: float, text: str, y: float) -> Word:
        """Return a word starting at x0 on the line at y."""
        return Word(text, x0, x0 + WIDTH * len(text), y, y + HEIGHT)

    def words(self, x0: float, text: str, y: float) -> list[Word]:
        """Return the words of a text, set from x0 with single spaces."""
        result = []
        for part in text.split():
            result.append(self.word(x0, part, y))
            x0 += WIDTH * (len(part) + 1)
        return result

    def amounts(self, values: list[int | None], y: float) -> list[Word]:
        """Return amounts set flush right in their columns; None leaves a cell blank."""
        result = []
        for index, value in enumerate(values):
            if value is None:
                continue
            text = german(value)
            right = self.centre(4 + index) + 24
            result.append(Word(text, right - WIDTH * len(text), right, y, y + HEIGHT))
        return result

    def line(self, words: list[Word], gap: float = 16.0) -> Sheet:
        """Add a line of words below the last one."""
        self.y -= gap
        for word in words:
            word.y0, word.y1 = self.y, self.y + HEIGHT
        self.body.append((self.y, words))
        return self

    def row(
        self, number: int, label: str, values: list[int | None], groups: tuple[str, ...] = ()
    ) -> Sheet:
        """Add a numbered row with its account groups, label and amounts."""
        words = [self.word(30, groups[0], 0)] if groups else []
        words += [self.word(57 - WIDTH * len(str(number)) + 2, str(number), 0)]
        words += [self.word(66, "+", 0), *self.words(74, label, 0), *self.amounts(values, 0)]
        return self.line(words)

    def item(self, number: str, label: str, values: list[int | None]) -> Sheet:
        """Add an item: an account or product number opening its label, then amounts."""
        return self.line(self.words(74, f"{number} {label}", 0) + self.amounts(values, 0))

    def wrap(self, text: str, x0: float = 74) -> Sheet:
        """Add a continuation line close below the last one."""
        return self.line(self.words(x0, text, 0), gap=8.0)

    def rows(self, rows: dict[int, list[int]], groups: bool = True) -> Sheet:
        """Add every row of a table, row 5 with account groups over three lines."""
        for number, values in rows.items():
            if number == 5 and groups:
                self.row(number, f"Zeile {number}", list(values), ("441,",))
                self.wrap("442,", 30).wrap("446", 30)
            else:
                self.row(number, f"Zeile {number}", list(values))
        return self

    def header(self) -> list[Line]:
        """Return the lines above the body: title, units, headings, column numbers."""
        title = "Teilergebnisplan" if self.statement == "result" else "Teilfinanzplan"
        lines = [Line(self.words(38, f"{title} {self.year}", 776))]
        y = 754.0
        for unit in self.units:
            level, *rest = unit
            words = self.words(38, level, y) if level else []
            if rest:
                words += self.words(159, " ".join(rest), y)
            lines.append(Line(words))
            y -= 11.5
        kinds, years = [], []
        for index, (kind, year) in enumerate(self.heads):
            centre = self.centre(4 + index)
            kinds.append(self.word(centre - WIDTH * len(kind) / 2, kind, 705))
            years.append(self.word(centre - WIDTH * len(year) / 2, year, 694))
        lines.append(Line(kinds))
        lines.append(Line(self.words(53, "Ertrags- und Aufwandsarten", 700)))
        lines.append(Line(years))
        numbers = [
            self.word(self.centre(n) - WIDTH * len(str(n)) / 2, str(n), 682)
            for n in range(1, 4 + len(self.heads))
        ]
        lines.append(Line(numbers))
        return lines

    def page(self, number: int = 1) -> Page:
        """Return a page of everything added since the last page, and start afresh."""
        body = [Line(words) for _, words in self.body]
        self.body, self.y = [], 670.0
        return Page(number=number, lines=self.header() + body)


def complete_four_column(
    statement: str,
    *,
    overall: bool = False,
    variant: int = 24,
    base: int = 100,
) -> dict[int, list[int | None]]:
    """Return invented rows of a four-column supplementary plan whose totals hold.

    Component rows mix increases (`more`), decreases (`less`), and unchanged
    rows (both blank). Total rows are computed for `previous` and `new`, with
    `more` or `less` carrying the net difference where non-zero.
    """
    if not overall:
        if statement == "result" and variant == 27:
            rules = [
                Rule(10, tuple(range(1, 10))),
                Rule(19, tuple(range(11, 17)), (18,)),
                Rule(20, (10,), (19,)),
                Rule(23, (21,), (22,)),
                Rule(24, (20, 23)),
                Rule(27, (24, 25), (26,)),
            ]
        else:
            rules = [r for r in RULES[statement] if not r.optional]
    elif statement == "result":
        closing = Rule(25, (22, 24), (23,)) if variant == 25 else Rule(24, (22, 23))
        rules = [
            Rule(10, tuple(range(1, 10))),
            Rule(17, tuple(range(11, 17))),
            Rule(18, (10,), (17,)),
            Rule(21, (19,), (20,)),
            Rule(22, (18, 21)),
            closing,
        ]
    else:
        rules = [
            *RULES["financial"],
            Rule(44, (36, 43)),
            Rule(48, (44, 45, 47), (46,)),
        ]
    last = max(r.total for r in rules)
    total_numbers = {r.total for r in rules}
    prev_map: dict[int, int] = {}
    new_map: dict[int, int] = {}
    for number in range(1, last + 1):
        if number in total_numbers:
            continue
        prev = base * number
        if number % 3 == 1:
            delta = 25 * number
        elif number % 3 == 2:
            delta = -10 * number
        else:
            delta = 0
        prev_map[number] = prev
        new_map[number] = prev + delta
    for rule in rules:
        prev_map[rule.total] = sum(prev_map[n] for n in rule.plus) - sum(
            prev_map[n] for n in rule.minus
        )
        new_map[rule.total] = sum(new_map[n] for n in rule.plus) - sum(
            new_map[n] for n in rule.minus
        )
    rows: dict[int, list[int | None]] = {}
    for number in range(1, last + 1):
        prev = prev_map[number]
        new = new_map[number]
        diff = new - prev
        more = diff if diff > 0 else None
        less = -diff if diff < 0 else None
        rows[number] = [prev, more, less, new]
    return rows


class FourColumnSheet:
    """Builds pages of a four-column supplementary plan at real positions."""

    def __init__(
        self,
        statement: str = "result",
        year: int = 2026,
        supplement: int = 1,
        *,
        overall: bool = False,
        title_text: str | None = None,
        units: tuple[tuple[str, ...], ...] | None = None,
    ) -> None:
        self.statement = statement
        self.year = year
        self.supplement = supplement
        self.overall = overall
        self.title_text = title_text
        if units is None:
            self.units: tuple[tuple[str, ...], ...] = (
                ()
                if overall
                else (("Budgetgruppe", "1201", "1.1.1.", "Verwaltungssteuerung und -Service"),)
            )
        else:
            self.units = units
        self.body: list[tuple[float, list[Word]]] = []
        self.y = 690.0

    def centre(self, column: int) -> float:
        """Return the centre of a column, numbered 1 to 7."""
        return {1: 39.0, 2: 56.5, 3: 119.5}.get(column, 288.0 + 79.0 * (column - 4))

    @staticmethod
    def word(x0: float, text: str, y: float) -> Word:
        """Return a word starting at x0 on the line at y."""
        return Word(text, x0, x0 + WIDTH * len(text), y, y + HEIGHT)

    def words(self, x0: float, text: str, y: float) -> list[Word]:
        """Return the words of a text, set from x0 with single spaces."""
        result = []
        for part in text.split():
            result.append(self.word(x0, part, y))
            x0 += WIDTH * (len(part) + 1)
        return result

    def amounts(self, values: list[int | None], y: float) -> list[Word]:
        """Return amounts set flush right in columns 4 to 7; None leaves a cell blank."""
        result = []
        for index, value in enumerate(values):
            if value is None:
                continue
            text = german(value)
            right = self.centre(4 + index) + 38.0
            result.append(Word(text, right - WIDTH * len(text), right, y, y + HEIGHT))
        return result

    def line(self, words: list[Word], gap: float = 16.0) -> FourColumnSheet:
        """Add a line of words below the last one."""
        self.y -= gap
        for word in words:
            word.y0, word.y1 = self.y, self.y + HEIGHT
        self.body.append((self.y, words))
        return self

    def row(self, number: int, label: str, values: list[int | None]) -> FourColumnSheet:
        """Add a numbered row with its label and amounts."""
        words = [self.word(57 - WIDTH * len(str(number)) + 2, str(number), 0)]
        words += [self.word(66, "+", 0), *self.words(74, label, 0), *self.amounts(values, 0)]
        return self.line(words)

    def rows(self, rows: dict[int, list[int | None]]) -> FourColumnSheet:
        """Add every row of a table."""
        for number, values in rows.items():
            self.row(number, f"Zeile {number}", list(values))
        return self

    def header(self) -> list[Line]:
        """Return the lines above the body: title, optional units, headings, column numbers."""
        if self.title_text is not None:
            heading = self.title_text
        else:
            if self.overall:
                plan = "Ergebnisplan" if self.statement == "result" else "Finanzplan"
            else:
                plan = "Teilergebnisplan" if self.statement == "result" else "Teilfinanzplan"
            heading = f"{plan} {self.year} - {self.supplement}.Nachtrag"
        lines = [Line(self.words(38, heading, 778))]
        y = 755.0
        for unit in self.units:
            level, *rest = unit
            words = self.words(38, level, y) if level else []
            if rest:
                words += self.words(159, " ".join(rest), y)
            lines.append(Line(words))
            y -= 11.5
        col_heads = (
            self.words(261, "bisheriger Ansatz", 722)
            + self.words(359, "mehr", 722)
            + self.words(434, "weniger", 722)
            + self.words(492, "neuer Gesamtansatz", 722)
        )
        lines.append(Line(col_heads))
        kind_label = (
            "Ertrags- und Aufwandsarten"
            if self.statement == "result"
            else "Ein- und Auszahlungsarten"
        )
        lines.append(Line(self.words(53, kind_label, 716)))
        year_text = str(self.year)
        years = [
            self.word(self.centre(4) - WIDTH * len(year_text) / 2, year_text, 711),
            self.word(self.centre(7) - WIDTH * len(year_text) / 2, year_text, 711),
        ]
        lines.append(Line(years))
        numbers = [
            self.word(self.centre(n) - WIDTH * len(str(n)) / 2, str(n), 698) for n in range(1, 8)
        ]
        lines.append(Line(numbers))
        return lines

    def page(self, number: int = 1) -> Page:
        """Return a page of everything added since the last page, and start afresh."""
        body = [Line(words) for _, words in self.body]
        self.body, self.y = [], 690.0
        return Page(number=number, lines=self.header() + body)


@pytest.fixture
def four_column_sheet() -> type[FourColumnSheet]:
    """The four-column supplementary plan builder."""
    return FourColumnSheet


@pytest.fixture
def four_column_rows() -> Callable[..., dict[int, list[int | None]]]:
    """Invented four-column supplementary rows whose totals hold."""
    return complete_four_column


def complete_three_line(
    base: int = 100,
    *,
    omit_unchanged: bool = False,
) -> dict[int, list[tuple[int, int | None, int]]]:
    """Return invented rows of a five-column three-line supplementary financial plan.

    Every printed column carries `(previous, change, new)`, mixing positive,
    negative and zero changes. When `omit_unchanged` is true, rows with zero
    change across all columns carry `None` for `change` so the builder omits
    their `b)` line.
    """
    rules = [r for r in RULES["financial"] if not r.optional]
    last = max(r.total for r in rules)
    total_numbers = {r.total for r in rules}
    prev_map: dict[int, list[int]] = {}
    new_map: dict[int, list[int]] = {}
    for number in range(1, last + 1):
        if number in total_numbers:
            continue
        prevs = [base * number + 10 * col for col in range(5)]
        if number == 29:
            deltas = [-600, 1500, 250, -100, 0]
        elif number == 12:
            deltas = [0, 0, 0, 0, 0]
        elif number % 4 == 1:
            deltas = [50, 0, -25, 0, 10]
        else:
            deltas = [0, 0, 0, 0, 0]
        prev_map[number] = prevs
        new_map[number] = [p + d for p, d in zip(prevs, deltas, strict=True)]
    for rule in rules:
        prev_map[rule.total] = [
            sum(prev_map[n][c] for n in rule.plus) - sum(prev_map[n][c] for n in rule.minus)
            for c in range(5)
        ]
        new_map[rule.total] = [
            sum(new_map[n][c] for n in rule.plus) - sum(new_map[n][c] for n in rule.minus)
            for c in range(5)
        ]
    rows: dict[int, list[tuple[int, int | None, int]]] = {}
    for number in range(1, last + 1):
        diffs = [n - p for p, n in zip(prev_map[number], new_map[number], strict=True)]
        omit = omit_unchanged and all(d == 0 for d in diffs)
        rows[number] = [
            (p, None if omit else d, n)
            for p, d, n in zip(prev_map[number], diffs, new_map[number], strict=True)
        ]
    return rows


class ThreeLineSheet:
    """Builds pages of a three-line supplementary financial plan at real positions."""

    def __init__(
        self,
        year: int = 2025,
        supplement: int = 1,
        units: tuple[tuple[str, ...], ...] = (
            ("Budgetgruppe", "1201", "1.1.1.", "Verwaltungssteuerung und -Service"),
        ),
    ) -> None:
        self.year = year
        self.supplement = supplement
        self.units = units
        self.heads = [
            ("Ansatz", str(year)),
            ("Verpfl.Erm.", str(year)),
            ("Planung", str(year + 1)),
            ("Planung", str(year + 2)),
            ("Planung", str(year + 3)),
        ]
        self.body: list[tuple[float, list[Word]]] = []
        self.y = 660.0

    def slot_centre(self, slot: int) -> float:
        """Return the horizontal centre of printed amount column `slot` (0..4)."""
        return 271.5 + 65.0 * slot

    @staticmethod
    def word(x0: float, text: str, y: float) -> Word:
        """Return a word starting at x0 on the line at y."""
        return Word(text, x0, x0 + WIDTH * len(text), y, y + 7.0)

    def words(self, x0: float, text: str, y: float) -> list[Word]:
        """Return the words of a text, set from x0 with single spaces."""
        result = []
        for part in text.split():
            result.append(self.word(x0, part, y))
            x0 += WIDTH * (len(part) + 1)
        return result

    def part_cells(self, mark: str, values: list[int | None], y: float) -> list[Word]:
        """Return `mark` and right-aligned amounts for each printed column."""
        result = []
        for slot, value in enumerate(values):
            centre = self.slot_centre(slot)
            result.append(self.word(centre - 30.5, mark, y))
            if value is None:
                continue
            text = german(value)
            right = centre + 28.5
            result.append(Word(text, right - WIDTH * len(text), right, y, y + 7.0))
        return result

    def line(self, words: list[Word], gap: float = 10.0) -> ThreeLineSheet:
        """Add a line of words below the last one."""
        self.y -= gap
        for word in words:
            word.y0, word.y1 = self.y, self.y + 7.0
        self.body.append((self.y, words))
        return self

    def row(
        self,
        number: int,
        label: str,
        triples: list[tuple[int, int | None, int]],
        *,
        groups: tuple[str, ...] = (),
        b_label: str | None = None,
        between: str | None = None,
        skip_c: bool = False,
    ) -> ThreeLineSheet:
        """Add one row as `a)`, optional `b)`, optional wrap, and `c)` lines."""
        a_words = [self.word(30, groups[0], 0)] if groups else []
        a_words += [self.word(57 - WIDTH * len(str(number)) + 2, str(number), 0)]
        a_words += [self.word(66, "+", 0), *self.words(74, label, 0)]
        a_words += self.part_cells("a)", [t[0] for t in triples], 0)
        self.line(a_words, gap=15.0)
        b_vals = [t[1] for t in triples]
        if any(v is not None for v in b_vals):
            b_words: list[Word] = []
            if len(groups) > 1:
                b_words.append(self.word(30, groups[1], 0))
            if b_label:
                b_words += self.words(74, b_label, 0)
            b_words += self.part_cells("b)", b_vals, 0)
            self.line(b_words, gap=10.0)
        if len(groups) > 2:
            self.line([self.word(30, groups[2], 0)], gap=6.0)
        if between:
            self.line(self.words(74, between, 0), gap=6.0)
        if not skip_c:
            c_words = self.part_cells("c)", [t[2] for t in triples], 0)
            self.line(c_words, gap=10.0)
        return self

    def rows(
        self, rows: dict[int, list[tuple[int, int | None, int]]], *, wrap: bool = True
    ) -> ThreeLineSheet:
        """Add every row, with wrapped groups on row 5 and wrapped label on row 27."""
        for number, triples in rows.items():
            if number == 5 and wrap:
                self.row(number, f"Zeile {number}", triples, groups=("641,", "642,", "646"))
            elif number == 27 and wrap:
                self.row(
                    number,
                    f"Zeile {number}",
                    triples,
                    b_label="für Investitionen",
                    between="und Förderung",
                )
            else:
                self.row(number, f"Zeile {number}", triples)
        return self

    def header(self) -> list[Line]:
        """Return title, units, headings, a)/b)/c) legend and column-number line."""
        lines = [
            Line(self.words(38, f"Teilfinanzplan {self.year} - {self.supplement}.Nachtrag", 778))
        ]
        y = 755.0
        for unit in self.units:
            level, *rest = unit
            words = self.words(38, level, y) if level else []
            if rest:
                words += self.words(159, " ".join(rest), y)
            lines.append(Line(words))
            y -= 11.5
        head_words: list[Word] = []
        for slot, (kind, year) in enumerate(self.heads):
            centre = self.slot_centre(slot)
            label = f"{kind} {year}"
            head_words += self.words(centre - WIDTH * len(label) / 2, label, 710)
        lines.append(Line(head_words))
        lines.append(Line(self.words(53, "Ein- und Auszahlungsarten", 702)))
        for mark, text, ly in (
            ("a)", "bisher", 697),
            ("b)", "mehr/weniger", 687),
            ("c)", "neu", 677),
        ):
            legend: list[Word] = []
            for slot in range(len(self.heads)):
                centre = self.slot_centre(slot)
                legend.append(self.word(centre - 30.5, mark, ly))
                legend.append(self.word(centre - 20.5, text, ly))
            lines.append(Line(legend))
        numbers = [
            self.word(37.0, "1", 666),
            self.word(54.5, "2", 666),
            self.word(117.5, "3", 666),
        ]
        for slot in range(len(self.heads)):
            centre = self.slot_centre(slot)
            base_col = 4 + 3 * slot
            triple = f"{base_col}, {base_col + 1}, {base_col + 2}"
            numbers += self.words(centre - WIDTH * len(triple) / 2, triple, 666)
        lines.append(Line(numbers))
        return lines

    def page(self, number: int = 1) -> Page:
        """Return a page of everything added since the last page, and start afresh."""
        body = [Line(words) for _, words in self.body]
        self.body, self.y = [], 660.0
        return Page(number=number, lines=self.header() + body)


@pytest.fixture
def three_line_sheet() -> type[ThreeLineSheet]:
    """The three-line supplementary financial plan builder."""
    return ThreeLineSheet


@pytest.fixture
def three_line_rows() -> Callable[..., dict[int, list[tuple[int, int | None, int]]]]:
    """Invented three-line supplementary rows whose totals hold."""
    return complete_three_line


@pytest.fixture
def sheet() -> type[Sheet]:
    """The page builder."""
    return Sheet


@pytest.fixture
def table_rows() -> Callable[..., dict[int, list[int]]]:
    """Invented rows whose totals hold: `table_rows("result")`."""
    return complete


def pdf_string(text: str) -> bytes:
    """Return text as a PDF literal string in WinAnsi."""
    raw = text.encode("cp1252")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


def glyph_string(text: str) -> bytes:
    """Return text as glyph numbers of Liberation Sans, as a font without ToUnicode holds it."""
    mapping = glyph_map("LiberationSans")
    assert mapping is not None
    inverse = {char: gid for gid, char in mapping.items()}
    return b"<" + "".join(f"{inverse[c]:04X}" for c in text).encode() + b">"


def write_pdf(
    path: Path,
    pages: list[list[tuple[float, float, str, str]]],
    curves: list[int] | None = None,
) -> Path:
    """Write a small PDF: each page a list of (x, y, text, font) runs.

    Font `plain` is Helvetica with WinAnsi, which any reader decodes; font
    `glyphs` is a subset of Liberation Sans named as LibreOffice names it,
    Identity-H, with no ToUnicode map and no embedded file, so a reader sees
    glyph numbers only, as in the 2026 plan. When `curves` is given, page i
    gets that many filled Bézier curves, modelling outlined text.
    """
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    plain = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    descriptor = add(
        b"<< /Type /FontDescriptor /FontName /ABCDEF+LiberationSans /Flags 32"
        b" /FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 900 /Descent -200"
        b" /CapHeight 700 /StemV 80 >>"
    )
    cid = add(
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /ABCDEF+LiberationSans"
        b" /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >>"
        b" /FontDescriptor " + str(descriptor).encode() + b" 0 R /DW 500 /CIDToGIDMap /Identity >>"
    )
    glyphs = add(
        b"<< /Type /Font /Subtype /Type0 /BaseFont /ABCDEF+LiberationSans /Encoding /Identity-H"
        b" /DescendantFonts [" + str(cid).encode() + b" 0 R] >>"
    )
    pages_id = len(objects) + 2 * len(pages) + 1
    kids = []
    for page_index, runs in enumerate(pages):
        stream = b""
        for x, y, text, font in runs:
            name, data = (
                (b"/F1", pdf_string(text)) if font == "plain" else (b"/F2", glyph_string(text))
            )
            stream += b"BT " + name + b" 8 Tf 1 0 0 1 %.2f %.2f Tm " % (x, y) + data + b" Tj ET\n"
        if curves is not None:
            for k in range(curves[page_index]):
                y = 100.0 + (k % 50)
                stream += b"10 %.1f m 12 %.1f 14 %.1f 16 %.1f c f\n" % (y, y + 4, y - 4, y)
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream")
        kids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] /Contents %d 0 R"
                b" /Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> >>"
                % (pages_id, content, plain, glyphs)
            )
        )
    add(
        b"<< /Type /Pages /Kids ["
        + b" ".join(b"%d 0 R" % k for k in kids)
        + b"] /Count %d >>" % len(kids)
    )
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    out = b"%PDF-1.7\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        catalog,
        xref,
    )
    path.write_bytes(out)
    return path


@pytest.fixture
def pdf() -> Callable[..., Path]:
    """The PDF writer: `pdf(path, [[(x, y, text, font), ...], ...], curves=...)`."""
    return write_pdf


def sheet_pdf(path: Path, pages: list[Page], font: str = "glyphs") -> Path:
    """Write pages built by a Sheet as a PDF, every word at its place, in one font."""
    return write_pdf(
        path,
        [[(w.x0, w.y0, w.text, font) for line in page.lines for w in line.words] for page in pages],
    )


@pytest.fixture
def plan_pdf() -> Callable[[Path, list[Page], str], Path]:
    """Pages of a Sheet as a PDF: `plan_pdf(path, [sheet.page()])`."""
    return sheet_pdf


def complete_six_column(base: int = 100) -> dict[int, list[int]]:
    """Return invented rows of a six-column supplementary financial plan whose totals hold.

    Columns 4 to 6 hold Ansatz (`previous`, `change`, `new`); columns 7 to 9 hold
    commitment authorisations (`previous`, `change`, `new`).
    """
    rules = [r for r in RULES["financial"] if not r.optional]
    last = max(r.total for r in rules)
    total_numbers = {r.total for r in rules}
    prev_a: dict[int, int] = {}
    new_a: dict[int, int] = {}
    prev_v: dict[int, int] = {}
    new_v: dict[int, int] = {}
    for number in range(1, last + 1):
        if number in total_numbers:
            continue
        pa = base * number
        da = 20 * number if number % 3 == 1 else (-15 * number if number % 3 == 2 else 0)
        pv = 50 * number if number in (29, 31) else 0
        dv = 10 * number if number == 31 else 0
        prev_a[number], new_a[number] = pa, pa + da
        prev_v[number], new_v[number] = pv, pv + dv
    for rule in rules:
        prev_a[rule.total] = sum(prev_a[n] for n in rule.plus) - sum(prev_a[n] for n in rule.minus)
        new_a[rule.total] = sum(new_a[n] for n in rule.plus) - sum(new_a[n] for n in rule.minus)
        prev_v[rule.total] = sum(prev_v[n] for n in rule.plus) - sum(prev_v[n] for n in rule.minus)
        new_v[rule.total] = sum(new_v[n] for n in rule.plus) - sum(new_v[n] for n in rule.minus)
    return {
        number: [
            prev_a[number],
            new_a[number] - prev_a[number],
            new_a[number],
            prev_v[number],
            new_v[number] - prev_v[number],
            new_v[number],
        ]
        for number in range(1, last + 1)
    }


class SixColumnSheet:
    """Builds pages of a six-column supplementary financial plan (columns 1 to 9)."""

    def __init__(
        self,
        year: int = 2026,
        supplement: int = 1,
        units: tuple[tuple[str, ...], ...] = (("Produkt", "11100", "Gemeindeorgane"),),
    ) -> None:
        self.year = year
        self.supplement = supplement
        self.units = units
        self.body: list[tuple[float, list[Word]]] = []
        self.y = 630.0

    def centre(self, column: int) -> float:
        """Return the centre of a column, numbered 1 to 9."""
        return {1: 63.0, 2: 79.0, 3: 138.0}.get(column, 260.0 + 58.0 * (column - 4))

    @staticmethod
    def word(x0: float, text: str, y: float) -> Word:
        """Return a word starting at x0 on the line at y."""
        return Word(text, x0, x0 + 3.6 * len(text), y, y + 5.0)

    def words(self, x0: float, text: str, y: float) -> list[Word]:
        """Return the words of a text, set from x0 with single spaces."""
        result = []
        for part in text.split():
            result.append(self.word(x0, part, y))
            x0 += 3.6 * (len(part) + 1)
        return result

    def amounts(self, values: list[int | None], y: float) -> list[Word]:
        """Return amounts set flush right in columns 4 to 9."""
        result = []
        for index, value in enumerate(values):
            if value is None:
                continue
            text = german(value)
            right = self.centre(4 + index) + 24.0
            result.append(Word(text, right - 3.6 * len(text), right, y, y + 5.0))
        return result

    def line(self, words: list[Word], gap: float = 14.0) -> SixColumnSheet:
        """Add a line of words below the last one."""
        self.y -= gap
        for word in words:
            word.y0, word.y1 = self.y, self.y + 5.0
        self.body.append((self.y, words))
        return self

    def row(self, number: int, label: str, values: list[int | None]) -> SixColumnSheet:
        """Add a numbered row with its label and six amounts."""
        words = [self.word(75.0, str(number), 0)]
        words += [self.word(88.0, "+", 0), *self.words(96.0, label, 0), *self.amounts(values, 0)]
        return self.line(words)

    def rows(self, rows: dict[int, list[int]]) -> SixColumnSheet:
        """Add every row of a table."""
        for number, values in rows.items():
            self.row(number, f"Zeile {number}", list(values))
        return self

    def header(self) -> list[Line]:
        """Return title, unit, six-column headings and column numbers 1 to 9."""
        title_words = []
        tx = 62.0
        for part in f"Teilfinanzplan {self.year} - {self.supplement}.Nachtrag".split():
            title_words.append(Word(part, tx, tx + 4.5 * len(part), 734.0, 740.0))
            tx += 4.5 * (len(part) + 1)
        lines = [Line(title_words)]
        y = 712.0
        for unit in self.units:
            level, *rest = unit
            words = self.words(62.0, level, y) if level else []
            if rest:
                words += self.words(168.0, " ".join(rest), y)
            lines.append(Line(words))
            y -= 11.5
        heads_top = (
            self.words(self.centre(4) - 22.0, "bisheriger", 666)
            + self.words(self.centre(5) - 24.0, "mehr o. weniger", 666)
            + self.words(self.centre(6) - 22.0, "neuer Ansatz", 666)
            + self.words(self.centre(7) - 24.0, "bish. Betrag an", 666)
            + self.words(self.centre(8) - 24.0, "mehr o. weniger", 666)
            + self.words(self.centre(9) - 24.0, "neuer Betrag an", 666)
        )
        heads_mid = (
            self.words(76.0, "Ein- und Auszahlungsarten", 660)
            + self.words(self.centre(4) - 18.0, "Ansatz", 659)
            + self.words(self.centre(7) - 24.0, "Verpflichtungs-", 659)
            + self.words(self.centre(9) - 24.0, "Verpflichtungs-", 659)
        )
        heads_bot = self.words(self.centre(8) - 22.0, "Betrag an VE", 650) + self.words(
            self.centre(9) - 24.0, "ermächtigungen", 650
        )
        lines += [Line(heads_top), Line(heads_mid), Line(heads_bot)]
        numbers = [self.word(self.centre(n) - 1.8, str(n), 635) for n in range(1, 10)]
        lines.append(Line(numbers))
        return lines

    def page(self, number: int = 1) -> Page:
        """Return a page of everything added since the last page, and start afresh."""
        body = [Line(words) for _, words in self.body]
        self.body, self.y = [], 630.0
        return Page(number=number, lines=self.header() + body)


@pytest.fixture
def six_column_sheet() -> type[SixColumnSheet]:
    """The six-column supplementary financial plan builder."""
    return SixColumnSheet


@pytest.fixture
def six_column_rows() -> Callable[..., dict[int, list[int]]]:
    """Invented six-column supplementary financial rows whose totals hold."""
    return complete_six_column


def complete_accounts(
    statement: str,
    *,
    has_prev: bool = True,
    variant: int = 24,
    base_cents: int = 10_013,
    omit_zero_rows: bool = False,
) -> tuple[dict[int, list[int | str | None]], dict[str, list[int | str | None]]]:
    """Return invented rows (and subrows) of an annual accounts statement in cents.

    Columns are `[prev, plan, actual, comparison, carryover]` when `has_prev` is true,
    or `[plan, actual, comparison, carryover]` when false (the 2019 summary layout).
    Carryover is `"-"` on income/inflow rows and `None` (blank) on financial rows 45..48.
    Outflow rows with a leading `-` (result row 20; financial rows 35b, 40, 41, 42, 46)
    are negative as printed in annual accounts.
    """
    subrows: dict[str, list[int | str | None]] = {}
    if statement == "result":
        closing_row = 24 if variant == 24 else 22
        income_rows = set(range(1, 10)) | {19}
        expense_rows = set(range(11, 17)) | {20}
        prev: dict[int, int] = {}
        plan: dict[int, int] = {}
        actual: dict[int, int] = {}
        carry: dict[int, int | str | None] = {}
        for n in range(1, closing_row + 1):
            if n in (10, 17, 18, 21, 22, 24):
                continue
            if n == 23:
                prev[n] = plan[n] = actual[n] = 0
                carry[n] = "-"
            elif n == 20:
                prev[n] = -(base_cents * 2 + 17)
                plan[n] = -(base_cents * 2 + 50)
                actual[n] = -(base_cents * 2 + 23)
                carry[n] = 0
            elif n in income_rows:
                prev[n] = base_cents * n + 11
                plan[n] = base_cents * n + 100
                actual[n] = base_cents * n + 37
                carry[n] = "-"
            elif n in expense_rows:
                prev[n] = base_cents * (n - 5) + 19
                plan[n] = base_cents * (n - 5) + 200
                actual[n] = base_cents * (n - 5) + 41
                carry[n] = 1_250 if n == 13 else 0

        def cval(v: int | str | None) -> int:
            return v if isinstance(v, int) else 0

        prev[10] = sum(prev[n] for n in range(1, 10))
        plan[10] = sum(plan[n] for n in range(1, 10))
        actual[10] = sum(actual[n] for n in range(1, 10))
        carry[10] = "-"
        prev[17] = sum(prev[n] for n in range(11, 17))
        plan[17] = sum(plan[n] for n in range(11, 17))
        actual[17] = sum(actual[n] for n in range(11, 17))
        carry[17] = sum(cval(carry[n]) for n in range(11, 17))
        prev[18] = prev[10] - prev[17]
        plan[18] = plan[10] - plan[17]
        actual[18] = actual[10] - actual[17]
        carry[18] = cval(carry[10]) - cval(carry[17])
        prev[21] = prev[19] + prev[20]
        plan[21] = plan[19] + plan[20]
        actual[21] = actual[19] + actual[20]
        carry[21] = cval(carry[19]) + cval(carry[20])
        prev[22] = prev[18] + prev[21]
        plan[22] = plan[18] + plan[21]
        actual[22] = actual[18] + actual[21]
        carry[22] = cval(carry[18]) + cval(carry[21])
        if variant == 24:
            prev[24] = prev[22] + prev[23]
            plan[24] = plan[22] + plan[23]
            actual[24] = actual[22] + actual[23]
            carry[24] = cval(carry[22]) + cval(carry[23])
        rows: dict[int, list[int | str | None]] = {}
        for n in range(1, closing_row + 1):
            comp = plan[n] - actual[n]
            cols: list[int | str | None] = [plan[n], actual[n], comp, carry[n]]
            if has_prev:
                cols.insert(0, prev[n])
            rows[n] = cols
        return rows, subrows

    # Financial statement (`Finanzrechnung`), rows 1..48 + subrows 35a..35c.
    inflow_rows = set(range(1, 9)) | set(range(18, 26)) | {37, 38, 39}
    neg_outflow_rows = {40, 41, 42, 46}
    omitted = {21, 22, 23, 24, 25, 30, 32, 33, 38, 41, 46, 47} if omit_zero_rows else set()
    prev_f: dict[int, int] = {}
    plan_f: dict[int, int] = {}
    actual_f: dict[int, int] = {}
    carry_f: dict[int, int | str | None] = {}
    total_f = {9, 16, 17, 26, 34, 35, 36, 43, 44, 48}
    for n in range(1, 49):
        if n in total_f:
            continue
        if n in omitted:
            prev_f[n] = plan_f[n] = actual_f[n] = 0
            carry_f[n] = "-" if n in inflow_rows else (None if n >= 45 else 0)
            continue
        if n in neg_outflow_rows:
            prev_f[n] = -(base_cents + n * 7) if n != 46 else 0
            plan_f[n] = -(base_cents + n * 13) if n != 46 else 0
            actual_f[n] = -(base_cents + n * 11) if n != 46 else 0
            carry_f[n] = None if n >= 45 else 0
        elif n in (45, 47):
            prev_f[n] = 500_000 if n == 45 else 0
            plan_f[n] = 0
            actual_f[n] = 600_000 if n == 45 else 0
            carry_f[n] = None
        elif n in inflow_rows:
            prev_f[n] = base_cents * 2 + n * 17
            plan_f[n] = base_cents * 2 + n * 23
            actual_f[n] = base_cents * 2 + n * 19
            carry_f[n] = "-"
        else:
            prev_f[n] = base_cents + n * 13
            plan_f[n] = base_cents + n * 29
            actual_f[n] = base_cents + n * 21
            carry_f[n] = 3_500 if n == 29 else 0

    def cval_f(v: int | str | None) -> int:
        return v if isinstance(v, int) else 0

    # Subrows 35a, 35b (negative), 35c = 35a + 35b
    s35a = (12_000, 0, 15_000, 0)
    s35b = (-10_000, 0, -18_000, 0)
    s35c = tuple(a + b for a, b in zip(s35a, s35b, strict=True))
    for code, vals in (("35a", s35a), ("35b", s35b), ("35c", s35c)):
        p_v, pl_v, ac_v, ca_v = vals
        comp_v = ac_v - pl_v
        cols_s: list[int | str | None] = [pl_v, ac_v, comp_v, ca_v]
        if has_prev:
            cols_s.insert(0, p_v)
        subrows[code] = cols_s

    prev_f[9] = sum(prev_f[n] for n in range(1, 9))
    plan_f[9] = sum(plan_f[n] for n in range(1, 9))
    actual_f[9] = sum(actual_f[n] for n in range(1, 9))
    carry_f[9] = "-"
    prev_f[16] = sum(prev_f[n] for n in range(10, 16))
    plan_f[16] = sum(plan_f[n] for n in range(10, 16))
    actual_f[16] = sum(actual_f[n] for n in range(10, 16))
    carry_f[16] = sum(cval_f(carry_f[n]) for n in range(10, 16))
    prev_f[17] = prev_f[9] - prev_f[16]
    plan_f[17] = plan_f[9] - plan_f[16]
    actual_f[17] = actual_f[9] - actual_f[16]
    carry_f[17] = cval_f(carry_f[9]) - cval_f(carry_f[16])
    prev_f[26] = sum(prev_f[n] for n in range(18, 26))
    plan_f[26] = sum(plan_f[n] for n in range(18, 26))
    actual_f[26] = sum(actual_f[n] for n in range(18, 26))
    carry_f[26] = "-"
    prev_f[34] = sum(prev_f[n] for n in range(27, 34))
    plan_f[34] = sum(plan_f[n] for n in range(27, 34))
    actual_f[34] = sum(actual_f[n] for n in range(27, 34))
    carry_f[34] = sum(cval_f(carry_f[n]) for n in range(27, 34))
    prev_f[35] = prev_f[26] - prev_f[34]
    plan_f[35] = plan_f[26] - plan_f[34]
    actual_f[35] = actual_f[26] - actual_f[34]
    carry_f[35] = cval_f(carry_f[26]) - cval_f(carry_f[34])
    prev_f[36] = prev_f[17] + prev_f[35] + s35c[0]
    plan_f[36] = plan_f[17] + plan_f[35] + s35c[1]
    actual_f[36] = actual_f[17] + actual_f[35] + s35c[2]
    carry_f[36] = cval_f(carry_f[17]) + cval_f(carry_f[35]) + s35c[3]
    prev_f[43] = sum(prev_f[n] for n in range(37, 43))
    plan_f[43] = sum(plan_f[n] for n in range(37, 43))
    actual_f[43] = sum(actual_f[n] for n in range(37, 43))
    carry_f[43] = sum(cval_f(carry_f[n]) for n in range(37, 43))
    prev_f[44] = prev_f[36] + prev_f[43]
    plan_f[44] = plan_f[36] + plan_f[43]
    actual_f[44] = actual_f[36] + actual_f[43]
    carry_f[44] = cval_f(carry_f[36]) + cval_f(carry_f[43])
    prev_f[48] = prev_f[44] + prev_f[45] + prev_f[46] + prev_f[47]
    plan_f[48] = plan_f[44] + plan_f[45] + plan_f[46] + plan_f[47]
    actual_f[48] = actual_f[44] + actual_f[45] + actual_f[46] + actual_f[47]
    carry_f[48] = None

    fin_rows: dict[int, list[int | str | None]] = {}
    for n in range(1, 49):
        if n in omitted:
            continue
        comp_f: int | None = None if n >= 45 else actual_f[n] - plan_f[n]
        cols_f: list[int | str | None] = [plan_f[n], actual_f[n], comp_f, carry_f[n]]
        if has_prev:
            cols_f.insert(0, prev_f[n])
        fin_rows[n] = cols_f
    return fin_rows, subrows


class AccountsSheet:
    """Builds synthetic annual accounts pages (`Ergebnisrechnung` / `Finanzrechnung`)."""

    def __init__(
        self,
        statement: str = "result",
        year: int = 2024,
        *,
        has_prev: bool = True,
        footnote_digits: bool = True,
    ) -> None:
        self.statement = statement
        self.year = year
        self.has_prev = has_prev
        self.footnote_digits = footnote_digits
        self.num_amount_cols = 5 if has_prev else 4
        self.first = 266.0 if has_prev else 326.0
        self.col_spacing = 60.0
        self.body: list[tuple[float, list[Word]]] = []
        self.y = 660.0

    def centre(self, column: int) -> float:
        """Return the horizontal centre of printed column 1..8 (or 1..7)."""
        return {1: 39.0, 2: 57.0, 3: 119.0}.get(
            column, self.first + self.col_spacing * (column - 4)
        )

    @staticmethod
    def word(x0: float, text: str, y: float) -> Word:
        """Return a word starting at x0 on the line at y."""
        return Word(text, x0, x0 + WIDTH * len(text), y, y + HEIGHT)

    def words(self, x0: float, text: str, y: float) -> list[Word]:
        """Return words set from x0 with single spaces."""
        result = []
        for part in text.split():
            result.append(self.word(x0, part, y))
            x0 += WIDTH * (len(part) + 1)
        return result

    def amounts(self, values: list[int | str | None], y: float) -> list[Word]:
        """Return right-aligned cent amounts (or `-` dashes); None leaves cell blank."""
        result = []
        for index, value in enumerate(values):
            if value is None:
                continue
            text = value if isinstance(value, str) else german_cents(value)
            right = self.centre(4 + index) + 28.0
            result.append(Word(text, right - WIDTH * len(text), right, y, y + HEIGHT))
        return result

    def line(self, words: list[Word], gap: float = 14.0) -> AccountsSheet:
        """Add a line of words below the last one."""
        self.y -= gap
        for word in words:
            word.y0, word.y1 = self.y, self.y + HEIGHT
        self.body.append((self.y, words))
        return self

    def row(
        self,
        number: int | str,
        label: str,
        values: list[int | str | None] | None,
        *,
        operator: str = "+",
        groups: tuple[str, ...] = (),
    ) -> AccountsSheet:
        """Add a numbered row (or subrow like `35a`) with optional amounts."""
        num_text = str(number)
        words = [self.word(30, groups[0], 0)] if groups else []
        words += [self.word(57 - WIDTH * len(num_text) + 2, num_text, 0)]
        words += [self.word(66, operator, 0), *self.words(74, label, 0)]
        if values is not None:
            words += self.amounts(values, 0)
        return self.line(words)

    def item(
        self,
        number: str,
        label: str,
        values: list[int | str | None],
        *,
        group: str = "40",
    ) -> AccountsSheet:
        """Add an account line below a row."""
        words = [self.word(30, group, 0)]
        words += self.words(74, f"{number} {label}", 0)
        words += self.amounts(values, 0)
        return self.line(words)

    def wrap(self, text: str, x0: float = 74) -> AccountsSheet:
        """Add a close continuation line below the last line."""
        return self.line(self.words(x0, text, 0), gap=7.0)

    def rows(
        self,
        rows: dict[int, list[int | str | None]],
        subrows: dict[str, list[int | str | None]] | None = None,
    ) -> AccountsSheet:
        """Add every row (and financial subrows 35a..35c right after row 35)."""
        neg_ops = {20} if self.statement == "result" else {40, 41, 42, 46}
        eq_ops = (
            {10, 17, 18, 21, 22, 24}
            if self.statement == "result"
            else {9, 16, 17, 26, 34, 35, 36, 43, 44, 48}
        )
        for number, values in rows.items():
            op = "-" if number in neg_ops else ("=" if number in eq_ops else "+")
            self.row(number, f"Zeile {number}", values, operator=op)
            if number == 35 and subrows:
                for code, s_op in (("35a", "+"), ("35b", "-"), ("35c", "=")):
                    if code in subrows:
                        self.row(code, f"Zeile {code}", subrows[code], operator=s_op)
        return self

    def header(self) -> list[Line]:
        """Return annual accounts title, column headings, `in EUR`, and column numbers."""
        title_word = "Ergebnisrechnung" if self.statement == "result" else "Finanzrechnung"
        lines = [
            Line(self.words(38, f"{title_word} {self.year}", 778)),
            Line(self.words(38, "Monate: 1 bis 13", 764)),
        ]
        head_specs = [
            ("Ergebnis", "des", "Vorjahres"),
            ("Fortge-", "schriebener", "Ansatz"),
            ("Ist-", "Ergebnis", "des"),
            ("Vergleich", "Ansatz /", "Ist (Spalte"),
            ("übertrage-", "ne Er-", "mächtigungen"),
        ]
        if not self.has_prev:
            head_specs = head_specs[1:]
        for row_idx, y in enumerate((734.0, 722.0, 710.0)):
            row_words: list[Word] = []
            for col_idx, parts in enumerate(head_specs):
                centre = self.centre(4 + col_idx)
                text = parts[row_idx]
                row_words += self.words(centre - WIDTH * len(text) / 2, text, y)
            lines.append(Line(row_words))
        eur_words: list[Word] = []
        for col_idx in range(self.num_amount_cols):
            centre = self.centre(4 + col_idx)
            eur_words += self.words(centre - WIDTH * 3, "in EUR", 696.0)
        lines.append(Line(eur_words))
        if self.footnote_digits:
            col_words = [
                self.word(self.centre(1) - 4, "13" if self.has_prev else "12", 682.0),
                self.word(self.centre(2) - 2, "2", 682.0),
                self.word(self.centre(2) + 8, "4" if self.has_prev else "3", 682.0),
                self.word(self.centre(3) - 2, "3", 682.0),
            ]
        else:
            col_words = [
                self.word(self.centre(1) - 2, "1", 682.0),
                self.word(self.centre(2) - 2, "2", 682.0),
                self.word(self.centre(3) - 2, "3", 682.0),
            ]
        for col_idx in range(self.num_amount_cols):
            num = str(4 + col_idx)
            col_words.append(self.word(self.centre(4 + col_idx) - 2, num, 682.0))
        lines.append(Line(col_words))
        return lines

    def page(self, number: int = 1) -> Page:
        """Return a page of everything added since the last page, and start afresh."""
        body = [Line(words) for _, words in self.body]
        self.body, self.y = [], 660.0
        return Page(number=number, lines=self.header() + body)


@pytest.fixture
def accounts_sheet() -> type[AccountsSheet]:
    """The synthetic annual accounts page builder."""
    return AccountsSheet


@pytest.fixture
def accounts_rows() -> Callable[
    ..., tuple[dict[int, list[int | str | None]], dict[str, list[int | str | None]]]
]:
    """Invented annual accounts rows and subrows in cents whose totals hold."""
    return complete_accounts


def _hamming_codewords(n_bits: int = 10, min_dist: int = 3) -> list[int]:
    """Return a deterministic list of n-bit codewords with pairwise Hamming distance >= min_dist."""
    chosen: list[int] = []
    for candidate in range(1, 1 << n_bits):
        if candidate.bit_count() < 3 or candidate.bit_count() > n_bits - 3:
            continue
        if all((candidate ^ prev).bit_count() >= min_dist for prev in chosen):
            chosen.append(candidate)
    return chosen


_SYNTHETIC_CODES = _hamming_codewords(12, 4)
_SYNTHETIC_CHAR_INDEX = {
    ch: idx
    for idx, ch in enumerate(
        "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyzäöüÄÖÜß§.,-+=:/()[]%!?;"
    )
}


def _synthetic_glyph_ops(
    char: str,
    x0: float,
    y0: float,
    cap_h: float,
    *,
    seed: int = 0,
    jitter: float = 0.0,
    step: int = 0,
) -> tuple[bytes, float]:
    """Render one synthetic character as filled PDF curve/rect operators.

    Produces distinct, scale-invariant vector outlines (with inner counters for
    looped glyphs, separate dots for umlauts and `i`, stacked bars for `=`, and
    tall thin rects for `I` vs `l`) so tests exercise real curve geometry
    without embedding any real font or real budget page.
    """
    jx = jitter * (((step * 7) % 5) - 2) / 2.0
    jy = jitter * (((step * 11) % 5) - 2) / 2.0
    x = x0 + jx
    y = y0 + jy

    def rect_op(rx: float, ry: float, rw: float, rh: float) -> bytes:
        return b"%.3f %.3f %.3f %.3f re f\n" % (rx, ry, rw, rh)

    if char == ".":
        s = 0.14 * cap_h
        return rect_op(x, y, s, s), s
    if char == "-":
        w, h = 0.38 * cap_h, 0.12 * cap_h
        return rect_op(x, y + 0.36 * cap_h, w, h), w
    if char == "=":
        w, h = 0.56 * cap_h, 0.11 * cap_h
        ops = rect_op(x, y + 0.24 * cap_h, w, h) + rect_op(x, y + 0.48 * cap_h, w, h)
        return ops, w
    if char == "l":
        w, h = 0.15 * cap_h, 1.00 * cap_h
        return rect_op(x, y, w, h), w
    if char == "I":
        w, h = 0.15 * cap_h, 0.93 * cap_h
        return rect_op(x, y, w, h), w
    if char == "i":
        w = 0.15 * cap_h
        ops = rect_op(x, y, w, 0.72 * cap_h) + rect_op(x, y + 0.85 * cap_h, w, 0.14 * cap_h)
        return ops, w

    # Determine height class and vertical offset (authentic typography bands)
    if char in "gpqy":
        h = 0.92 * cap_h
        yb = y - 0.20 * cap_h
        w = 0.62 * cap_h
    elif char in "bdfhkt":
        h = 1.00 * cap_h
        yb = y
        w = 0.58 * cap_h
    elif char in "()":
        h = 1.15 * cap_h
        yb = y - 0.18 * cap_h
        w = 0.32 * cap_h
    elif char == ",":
        h = 0.30 * cap_h
        yb = y - 0.14 * cap_h
        w = 0.18 * cap_h
    elif char.islower() or char in "äöüß":
        h = 0.74 * cap_h
        yb = y
        w = 0.60 * cap_h
    else:
        h = 0.94 * cap_h
        yb = y
        w = 0.64 * cap_h

    # Build a genuinely distinct closed Bézier outline per character: a 14-vertex
    # star polygon inside [x, x+w] x [yb, yb+h] whose 12 variable spokes use a
    # guaranteed Hamming-distance >= 4 codeword so synthetic glyphs never collide.
    char_idx = _SYNTHETIC_CHAR_INDEX.get(char, ord(char))
    code12 = _SYNTHETIC_CODES[(char_idx + seed * 37) % len(_SYNTHETIC_CODES)]
    cx = x + 0.5 * w
    cy = yb + 0.5 * h
    verts: list[tuple[float, float]] = []
    bit_pos = 0
    for k in range(14):
        angle = 2.0 * math.pi * k / 14.0
        # Keep left/right extremes (k=0, 7) at full width so glyph spacing stays uniform.
        if k in (0, 7):
            rad = 0.50
        else:
            rad = 0.50 if (code12 >> bit_pos) & 1 else 0.16
            bit_pos += 1
        verts.append((cx + rad * w * math.cos(angle), cy + rad * h * math.sin(angle)))
    # Fit the polygon cleanly to [x, x+w] x [yb, yb+h] so glyphs share a true baseline and height.
    vx0 = min(pt[0] for pt in verts)
    vx1 = max(pt[0] for pt in verts)
    vy0 = min(pt[1] for pt in verts)
    vy1 = max(pt[1] for pt in verts)
    verts = [
        (
            x + (pt[0] - vx0) / (vx1 - vx0) * w,
            yb + (pt[1] - vy0) / (vy1 - vy0) * h,
        )
        for pt in verts
    ]
    # Emit first edge as a cubic Bézier so pdfminer always parses it as LTCurve.
    p0, p1 = verts[0], verts[1]
    mid = ((p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0)
    parts = [
        b"%.3f %.3f m\n" % p0,
        b"%.3f %.3f %.3f %.3f %.3f %.3f c\n" % (*mid, *mid, *p1),
        *(b"%.3f %.3f l\n" % pt for pt in verts[2:]),
        b"h f\n",
    ]
    # Add realistic inner counters (separate curve) for looped characters
    if char in "0469abdegopqABDOPQR":
        cy_frac = 0.62 if char == "9" else (0.34 if char == "6" else 0.50)
        rx, ry = 0.10 * w, 0.09 * h
        cy_abs = yb + cy_frac * h
        parts.append(
            b"%.3f %.3f m %.3f %.3f %.3f %.3f %.3f %.3f c "
            b"%.3f %.3f %.3f %.3f %.3f %.3f c h f\n"
            % (
                cx - rx,
                cy_abs,
                cx - rx,
                cy_abs + ry,
                cx + rx,
                cy_abs + ry,
                cx + rx,
                cy_abs,
                cx + rx,
                cy_abs - ry,
                cx - rx,
                cy_abs - ry,
                cx - rx,
                cy_abs,
            )
        )
    elif char in "8B":
        for cy_frac in (0.32, 0.68):
            rx, ry = 0.09 * w, 0.08 * h
            cy_abs = yb + cy_frac * h
            parts.append(rect_op(cx - rx, cy_abs - ry, 2 * rx, 2 * ry))
    # Add two umlaut dots for ä, ö, ü, Ä, Ö, Ü
    if char in "äöüÄÖÜ":
        ds = 0.11 * cap_h
        dy = max(pt[1] for pt in verts) + 0.05 * cap_h
        parts.append(rect_op(x + 0.18 * w, dy, ds, ds))
        parts.append(rect_op(x + 0.64 * w, dy, ds, ds))
    return b"".join(parts), w


def write_outlined_pdf(
    path: Path,
    pages: list[tuple[Page, bool]],
    *,
    footers: list[str | None] | None = None,
    borders: bool = True,
    jitter: float = 0.03,
    seed: int = 0,
    overrides: dict[str, str] | None = None,
    unknown_marker: str | None = None,
) -> Path:
    """Write a PDF mixing written pages (`is_outlined=False`) and drawn pages (`is_outlined=True`).

    On drawn pages every character is rendered as filled vector curves/rects,
    with optional table border rules (`re f`), sub-point jitter, and an optional
    plain-text footer. `overrides` maps a character to another character's shape
    (to test collisions or unknown shapes); `unknown_marker` draws a unique shape
    not used by any other character.
    """
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    plain = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    pages_id = len(objects) + 2 * len(pages) + 1
    kids = []
    step = 0
    for page_index, (page, is_outlined) in enumerate(pages):
        stream = bytearray()
        stream += b"0 0 0 rg\n"
        if not is_outlined:
            for line in page.lines:
                for w in line.words:
                    stream += (
                        b"BT /F1 8 Tf 1 0 0 1 %.2f %.2f Tm " % (w.x0, w.y0)
                        + pdf_string(w.text)
                        + b" Tj ET\n"
                    )
        else:
            if borders:
                # Horizontal and vertical table border rules
                stream += b"50 692 505 1 re f\n50 708 505 1 re f\n"
                for vx in (48.0, 64.0, 248.0, 327.0, 406.0, 485.0, 555.0):
                    for vy in range(250, 690, 16):
                        stream += b"%.2f %.2f 1.0 15.0 re f\n" % (vx, float(vy))
            for line_idx, line in enumerate(page.lines):
                cap_h = 6.0 if line_idx == 0 else (5.5 if line_idx == 1 else 5.0)
                char_gap = 0.08 * cap_h
                for w in line.words:
                    # Place glyphs flush-right for amounts (x0 > 240), flush-left otherwise
                    widths_ops: list[tuple[bytes, float]] = []
                    cx = w.x0
                    for ch in w.text:
                        step += 1
                        draw_ch = (overrides or {}).get(ch, ch)
                        ch_seed = seed + 99991 if unknown_marker and ch == unknown_marker else seed
                        ops, gw = _synthetic_glyph_ops(
                            draw_ch, cx, w.y0, cap_h, seed=ch_seed, jitter=jitter, step=step
                        )
                        widths_ops.append((ops, gw))
                        cx += gw + char_gap
                    total_w = cx - w.x0 - char_gap if widths_ops else 0.0
                    # If right-aligned amount word, shift so its right edge matches w.x1
                    if w.x0 > 240.0 and w.x1 - w.x0 > 0 and total_w > 0:
                        shift = w.x1 - (w.x0 + total_w)
                        cx = w.x0 + shift
                        for ch in w.text:
                            step += 1
                            draw_ch = (overrides or {}).get(ch, ch)
                            ch_seed = (
                                seed + 99991 if unknown_marker and ch == unknown_marker else seed
                            )
                            ops, gw = _synthetic_glyph_ops(
                                draw_ch, cx, w.y0, cap_h, seed=ch_seed, jitter=jitter, step=step
                            )
                            stream += ops
                            cx += gw + char_gap
                    else:
                        for ops, _ in widths_ops:
                            stream += ops
            footer = footers[page_index] if footers is not None else str(page.number)
            if footer:
                stream += b"BT /F1 9 Tf 1 0 0 1 290 6 Tm " + pdf_string(footer) + b" Tj ET\n"
        raw = bytes(stream)
        content = add(b"<< /Length %d >>\nstream\n" % len(raw) + raw + b"endstream")
        kids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] /Contents %d 0 R"
                b" /Resources << /Font << /F1 %d 0 R >> >> >>" % (pages_id, content, plain)
            )
        )
    add(
        b"<< /Type /Pages /Kids ["
        + b" ".join(b"%d 0 R" % k for k in kids)
        + b"] /Count %d >>" % len(kids)
    )
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    out = b"%PDF-1.7\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        catalog,
        xref,
    )
    path.write_bytes(out)
    return path


@pytest.fixture
def outlined_pdf() -> Callable[..., Path]:
    """PDF writer with drawn vector pages and optional written pages."""
    return write_outlined_pdf


def german_signed_cents(cents: int) -> str:
    """Format a cent amount with a leading minus sign: 1.234.567,89 or -800,50."""
    negative = cents < 0
    euros, rem = divmod(abs(cents), 100)
    text = f"{euros:,}".replace(",", ".") + f",{rem:02d}"
    return f"-{text}" if negative else text


class CentPlanSheet:
    """Builds synthetic pages of a cent-denominated bare-title plan (2020 layout)."""

    def __init__(
        self,
        statement: str = "result",
        year: int = 2020,
        *,
        overall: bool = False,
        section: str | None = None,
        units: tuple[str, ...] = (
            "1 Sachbereich Hauptamt",
            "1.1. Innere Verwaltung",
            "1.1.1. Verwaltungssteuerung und -Service",
        ),
    ) -> None:
        self.statement = statement
        self.year = year
        self.overall = overall
        self.section = section
        self.units = units
        self.col_numbers = (5, 6, 7, 8, 9) if statement == "result" else (5, 6, 7, 8, 9, 10)
        self.spacing = 54.0 if statement == "result" else 48.0
        self.first = 290.0 if statement == "result" else 276.0
        self.body: list[tuple[float, list[Word]]] = []
        self.y = 680.0

    def centre(self, column: int) -> float:
        """Return horizontal centre for column 1, 2, 3 or 5..10."""
        if column == 1:
            return 74.0
        if column == 2:
            return 90.0
        if column == 3:
            return 175.0
        return self.first + self.spacing * (column - 5)

    @staticmethod
    def word(x0: float, text: str, y: float) -> Word:
        """Return a word starting at x0 on line y."""
        return Word(text, x0, x0 + WIDTH * len(text), y, y + 7.5)

    def words(self, x0: float, text: str, y: float) -> list[Word]:
        """Return positioned words from x0."""
        result: list[Word] = []
        for part in text.split():
            result.append(self.word(x0, part, y))
            x0 += WIDTH * (len(part) + 1)
        return result

    def amounts(self, values: list[int | None], y: float) -> list[Word]:
        """Return right-aligned cent amounts in columns 5..9 or 5..10."""
        result: list[Word] = []
        for idx, val in enumerate(values):
            if val is None:
                continue
            text = german_signed_cents(val)
            right = self.centre(self.col_numbers[idx]) + self.spacing * 0.44
            result.append(Word(text, right - WIDTH * len(text), right, y, y + 7.5))
        return result

    def line(self, words: list[Word], gap: float = 15.0) -> CentPlanSheet:
        """Append a body line."""
        self.y -= gap
        for w in words:
            w.y0, w.y1 = self.y, self.y + 7.5
        self.body.append((self.y, words))
        return self

    def row(
        self,
        number: int,
        label: str,
        values: list[int | None],
        *,
        operator: str = "+",
        groups: tuple[str, ...] = (),
        above_label: str | None = None,
    ) -> CentPlanSheet:
        """Add a row, optionally with wrapped account groups or label line above it."""
        for g in groups[:-1]:
            self.line([self.word(66.0, g, 0)], gap=8.0)
        if above_label:
            self.line(self.words(110.0, above_label, 0), gap=8.0)
        words: list[Word] = []
        if groups:
            words.append(self.word(66.0, groups[-1], 0))
        num_text = str(number)
        words.append(self.word(94.0 - WIDTH * len(num_text), num_text, 0))
        if operator:
            words.append(self.word(102.0, operator, 0))
        words += self.words(110.0, label, 0) + self.amounts(values, 0)
        gap = 8.0 if above_label or len(groups) > 1 else 15.0
        return self.line(words, gap=gap)

    def item(
        self,
        number: str,
        label: str,
        values: list[int | None],
        *,
        wrap_line: str | None = None,
    ) -> CentPlanSheet:
        """Add an account item, optionally splitting its label so amounts sit on the second line."""
        if wrap_line is None:
            return self.line(self.words(110.0, f"{number} {label}", 0) + self.amounts(values, 0))
        self.line(self.words(110.0, f"{number} {label}", 0), gap=12.0)
        return self.line(self.words(110.0, wrap_line, 0) + self.amounts(values, 0), gap=8.0)

    def header(self) -> list[Line]:
        """Build title, unit lines, column headings and column-number line."""
        if self.overall:
            title_word = "Ergebnisplan" if self.statement == "result" else "Finanzplan"
        else:
            title_word = "Teilergebnisplan" if self.statement == "result" else "Teilfinanzplan"
        out = [Line(self.words(260.0, title_word, 789.0))]
        y = 774.0
        if self.section:
            out.append(Line(self.words(250.0, self.section, y)))
            y -= 10.0
        if self.overall:
            out.append(Line(self.words(250.0, "Gemeinde Musterstadt", y)))
            y -= 10.0
        else:
            for u in self.units:
                out.append(Line(self.words(250.0, u, y)))
                y -= 10.0
        # Headings over columns 5..9 or 5..10
        row1: list[Word] = []
        row2: list[Word] = []
        row3: list[Word] = []
        row4: list[Word] = []
        if self.statement == "result":
            specs = [
                (5, "Ansatz des", "Vorjahres", str(self.year - 1)),
                (6, "Ansatz des", "Haushaltsjahres", str(self.year)),
                (7, "Planung", "", str(self.year + 1)),
                (8, "Planung", "", str(self.year + 2)),
                (9, "Planung", "", str(self.year + 3)),
            ]
        else:
            specs = [
                (5, "Ansatz des", "Vorjahres", str(self.year - 1)),
                (6, "Ansatz des", "Haushaltsjahres", str(self.year)),
                (7, "Verpflichtungs-", "ermächtigung", ""),
                (8, "Planung", "", str(self.year + 1)),
                (9, "Planung", "", str(self.year + 2)),
                (10, "Planung", "", str(self.year + 3)),
            ]
        for col_no, h1, h2, yr in specs:
            c = self.centre(col_no)
            row1 += self.words(c - WIDTH * len(h1) / 2, h1, 735.0)
            if h2:
                row2 += self.words(c - WIDTH * len(h2) / 2, h2, 726.0)
            if yr:
                row3.append(self.word(c - WIDTH * len(yr) / 2, yr, 714.0))
                row4 += self.words(c - WIDTH * 3.0, "in EUR", 704.0)
        out.append(Line(row1))
        if row2:
            out.append(Line(row2))
        out.append(Line(row3))
        out.append(Line(row4))
        nums = [
            self.word(self.centre(n) - WIDTH * len(str(n)) / 2, str(n), 695.0)
            for n in (1, 2, 3, *self.col_numbers)
        ]
        out.append(Line(nums))
        return out

    def page(self, number: int = 1) -> Page:
        """Emit one Page and reset body."""
        body = [Line(words) for _, words in self.body]
        self.body, self.y = [], 680.0
        return Page(number=number, lines=self.header() + body)


class PivotPlanSheet:
    """Builds synthetic pages of a swapped-column, unnumbered-total plan (2022 layout)."""

    def __init__(
        self,
        statement: str = "result",
        year: int = 2022,
        *,
        section: str | None = None,
        units: tuple[str, ...] = (
            "1 Sachbereich Hauptamt",
            "1.1 Innere Verwaltung",
            "1.1.1 Verwaltungssteuerung und -service",
        ),
    ) -> None:
        self.statement = statement
        self.year = year
        self.section = section
        self.units = units
        self.spacing = 42.0
        self.first = 297.0 if statement == "result" else 269.0
        self.body: list[tuple[float, list[Word]]] = []
        self.y = 635.0

    def slot_centre(self, slot: int) -> float:
        """Horizontal centre of amount slot (0..5 for result; 0..6 for financial with VE at 3)."""
        return self.first + self.spacing * slot

    @staticmethod
    def word(x0: float, text: str, y: float) -> Word:
        """Return a word starting at x0."""
        return Word(text, x0, x0 + WIDTH * len(text), y, y + 7.5)

    def words(self, x0: float, text: str, y: float) -> list[Word]:
        """Return positioned words from x0."""
        result: list[Word] = []
        for part in text.split():
            result.append(self.word(x0, part, y))
            x0 += WIDTH * (len(part) + 1)
        return result

    def amounts(self, values: list[int | None], y: float) -> list[Word]:
        """Return right-aligned whole-euro amounts."""
        result: list[Word] = []
        for slot, val in enumerate(values):
            if val is None:
                continue
            text = german(val)
            right = self.slot_centre(slot) + 19.0
            result.append(Word(text, right - WIDTH * len(text), right, y, y + 7.5))
        return result

    def line(self, words: list[Word], gap: float = 13.0) -> PivotPlanSheet:
        """Append a body line."""
        self.y -= gap
        for w in words:
            w.y0, w.y1 = self.y, self.y + 7.5
        self.body.append((self.y, words))
        return self

    def row(
        self,
        number: int | None,
        label: str,
        values: list[int | None],
        *,
        group: str = "",
        wrap_after: str | None = None,
    ) -> PivotPlanSheet:
        """Add a numbered row (col 1 = row, col 2 = group) or unnumbered `= ...` total row."""
        words: list[Word] = []
        if number is not None:
            num_text = str(number)
            row_x1 = 127.0 if self.statement == "result" else 97.0
            words.append(self.word(row_x1 - WIDTH * len(num_text), num_text, 0))
            if group:
                grp_x = 137.0 if self.statement == "result" else 108.0
                words.append(self.word(grp_x, group, 0))
            lbl_x = 156.0 if self.statement == "result" else 128.0
        else:
            lbl_x = 110.0 if self.statement == "result" else 75.0
        if wrap_after is None:
            words += self.words(lbl_x, label, 0) + self.amounts(values, 0)
            return self.line(words)
        words += self.words(lbl_x, label, 0)
        self.line(words)
        return self.line(self.words(lbl_x, wrap_after, 0) + self.amounts(values, 0), gap=8.0)

    def header(self) -> list[Line]:
        """Build title, unit lines, column headings and column-number line."""
        title_word = "Teilergebnisplan" if self.statement == "result" else "Teilfinanzplan"
        out = [Line(self.words(300.0, title_word, 773.0))]
        y = 748.0
        for u in self.units:
            parts = u.split(maxsplit=1)
            row_words = [self.word(277.0, parts[0], y)]
            if len(parts) > 1:
                row_words += self.words(319.0, parts[1], y)
            out.append(Line(row_words))
            y -= 12.5
        if self.section:
            out.append(Line(self.words(71.0, self.section, y)))
        if self.statement == "result":
            heads = [
                (0, "vorl.", "Ergebnis", str(self.year - 2)),
                (1, "Planung", "", str(self.year - 1)),
                (2, "Haushalts-jahr", "", str(self.year)),
                (3, "Planung", "", str(self.year + 1)),
                (4, "Planung", "", str(self.year + 2)),
                (5, "Planung", "", str(self.year + 3)),
            ]
            col_nums = [
                (117.5, "1"),
                (141.9, "2"),
                (215.6, "3"),
                *[(self.slot_centre(i), str(4 + i)) for i in range(6)],
            ]
        else:
            heads = [
                (0, "vorl.", "Ergebnis", str(self.year - 2)),
                (1, "Planung", "", str(self.year - 1)),
                (2, "Haushalts-", "jahr", str(self.year)),
                (3, "Verpflichtungs-", "ermächtigung", ""),
                (4, "Planung", "", str(self.year + 1)),
                (5, "Planung", "", str(self.year + 2)),
                (6, "Planung", "", str(self.year + 3)),
            ]
            # Unnumbered VE column sits at slot 3 between printed numbers 6 and 7!
            col_nums = [
                (84.2, "1"),
                (112.6, "2"),
                (187.5, "3"),
                (self.slot_centre(0), "4"),
                (self.slot_centre(1), "5"),
                (self.slot_centre(2), "6"),
                (self.slot_centre(4), "7"),
                (self.slot_centre(5), "8"),
                (self.slot_centre(6), "9"),
            ]
        h_line1: list[Word] = []
        h_line2: list[Word] = []
        h_line3: list[Word] = []
        for slot, a, b, yr in heads:
            c = self.slot_centre(slot)
            h_line1.append(self.word(c - WIDTH * len(a) / 2, a, 684.0))
            if b:
                h_line2.append(self.word(c - WIDTH * len(b) / 2, b, 678.0))
            if yr:
                h_line3.append(self.word(c - WIDTH * len(yr) / 2, yr, 672.0))
        out.append(Line(h_line1))
        out.append(Line(h_line2))
        out.append(Line(h_line3))
        out.append(Line(self.words(self.slot_centre(0) - 10.0, "in EUR", 660.0)))
        out.append(Line([self.word(x - WIDTH * len(t) / 2, t, 647.0) for x, t in col_nums]))
        return out

    def page(self, number: int = 1) -> Page:
        """Emit one Page and reset body."""
        body = [Line(words) for _, words in self.body]
        self.body, self.y = [], 635.0
        return Page(number=number, lines=self.header() + body)


@pytest.fixture
def cent_plan_sheet() -> type[CentPlanSheet]:
    """Synthetic builder for 2020-style cent-denominated bare-title plan pages."""
    return CentPlanSheet


@pytest.fixture
def pivot_plan_sheet() -> type[PivotPlanSheet]:
    """Synthetic builder for 2022-style swapped-column unnumbered-total plan pages."""
    return PivotPlanSheet


@pytest.fixture
def archive() -> Path:
    """The archived budget documents, one version of `MALENTE_DE/HAUSHALT`.

    Read from `BUDGET_PDF_ARCHIVE`; a test that asks for it is skipped where
    that is unset, as in CI, which has no archive. When set to a missing path,
    the fixture fails rather than skipping silently.
    """
    folder = os.environ.get("BUDGET_PDF_ARCHIVE", "").strip()
    if not folder:
        pytest.skip("BUDGET_PDF_ARCHIVE names no archive of the budget documents")
    archive_dir = Path(folder).expanduser()
    assert archive_dir.is_dir(), f"BUDGET_PDF_ARCHIVE is not a directory: {archive_dir}"
    return archive_dir
