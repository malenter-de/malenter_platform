"""Synthetic budget pages and PDFs for the tests: no page of a real budget.

Originals are archived, never served (AGENTS.md), and a test fixture in a
public repository would serve one. So the tests build what they read: pages
of words at the positions the plans 2021 to 2026 use, with invented
amounts whose totals are computed here, and small PDFs whose one font, like
the 2026 plan's, carries no ToUnicode map.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from budget_pdf.forms import RULES, Rule
from budget_pdf.text import Line, Page, Word, glyph_map

WIDTH = 4.5
HEIGHT = 8.0
SPACING = 53.0


def german(amount: int) -> str:
    """Format an amount the way the plans print it: 1.234.567, -800."""
    return f"{amount:,}".replace(",", ".")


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


@pytest.fixture
def archive() -> Path:
    """The archived budget documents, one version of `MALENTE_DE/HAUSHALT`.

    Read from `BUDGET_PDF_ARCHIVE`; a test that asks for it is skipped where
    that is unset, as in CI, which has no archive.
    """
    folder = os.environ.get("BUDGET_PDF_ARCHIVE")
    if not folder:
        pytest.skip("BUDGET_PDF_ARCHIVE names no archive of the budget documents")
    return Path(folder).expanduser()
