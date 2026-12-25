"""Figures of partial plans, read line by line to confirm what a release holds.

Partial plans come in layouts of their own, so a line is matched by the row or
account it names, and each figure by the column number it stands under.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

from haushalt.proof.tables import HEADING_LINES, column_finder, page_lines, prints_row_first
from haushalt.proof.text import NUMBER, to_cents, tokens
from haushaltsrecht import StateProfile

# "2026", but not part of a date, an amount or a note such as "ab 2026:".
_HEADER_YEAR = re.compile(r"(?<![\d.])20\d\d(?![\d.:])")

_COUNTED = re.compile(r"Anzahl von Info")

# The figures of one line: ``column number -> cents``. A figure that stands under
# no column, or under one already taken, has a negative number and matches none.
Figures = dict[int, int]


@dataclass
class UnitPage:
    """The figures of one page of a partial plan.

    ``rows`` maps a row or account key to the figures of each line naming it,
    ``lines`` holds the figures of every line, for totals printed without a
    row number. ``head`` is what stands above the column numbers, ``years`` the
    years it names over the columns, left to right.
    """

    rows: dict[str, list[Figures]]
    lines: list[Figures]
    head: tuple[str, ...]
    years: tuple[int, ...]


def _unit_header(line: str) -> tuple[tuple[int, ...], tuple[float, ...]] | None:
    """Return the value columns and their centres from a partial plan's header line.

    A column headed by words instead of a number is counted like the others, and
    the numbers printed after it move up by one. A column counting accounts holds
    no figures of the plan and is left out.
    """
    parts = tokens(line)
    words = [word for word, _, _ in parts]
    if words[:2] != ["1", "2"] or "3" not in words:
        return None
    after = words.index("3") + 1
    if sum(word.isdigit() for word in words[after:]) < 3 or not words[after].isdigit():
        return None
    found: list[tuple[int, float]] = []
    label: list[tuple[str, int, int]] = []
    number = shift = 0
    for word, start, end in parts[after:]:
        if not word.isdigit():
            label.append((word, start, end))
            continue
        if label:
            shift += 1
            if not _COUNTED.search(" ".join(name for name, _, _ in label)):
                found.append((number + 1, (label[0][1] + label[-1][2] - 1) / 2))
            label = []
        number = int(word) + shift
        found.append((number, (start + end - 1) / 2))
    return tuple(column for column, _ in found), tuple(centre for _, centre in found)


def _finder(
    lines: Sequence[Sequence[int]], centres: Sequence[float]
) -> Callable[[int], int | None]:
    """Return the lookup from a figure's right edge to its column on one page.

    Figures need not stand under their column's number, so a line that fills
    every column says where the columns are; a page without one goes by the
    header.

    Args:
        lines: The right edges of each line's figures.
        centres: Centres of the column numbers in the header line.
    """
    full = [ends for ends in lines if len(ends) == len(centres)]
    if not full:
        return column_finder((end for ends in lines for end in ends), centres)
    anchors = [median(column) for column in zip(*full, strict=True)]
    spacing = min(right - left for left, right in pairwise(anchors))

    def find(end: int) -> int | None:
        distance, index = min((abs(end - anchor), index) for index, anchor in enumerate(anchors))
        return None if distance > spacing / 2 else index

    return find


def _header_years(head: Sequence[str]) -> tuple[int, ...]:
    """Return the years over a table's columns, from left to right; the title aside."""
    found = [
        ((match.start() + match.end()) / 2, int(match.group()))
        for line in head
        if not re.search(r"Teil(?:ergebnis|finanz)plan", line)
        for match in _HEADER_YEAR.finditer(line)
    ]
    return tuple(year for _, year in sorted(found))


def _figures(
    values: Iterable[tuple[str, int]],
    columns: Sequence[int],
    find: Callable[[int], int | None],
) -> Figures:
    figures: Figures = {}
    for number, (word, end) in enumerate(values, start=1):
        index = find(end)
        column = -number if index is None or columns[index] in figures else columns[index]
        figures[column] = to_cents(word)
    return figures


def read_unit_page(page: str, *, profile: StateProfile) -> UnitPage | None:
    """Read a partial plan's page, or ``None`` if it has no table header."""
    lines = page.split("\n")
    header = next(
        ((i, found) for i, line in enumerate(lines) if (found := _unit_header(line))), None
    )
    if header is None:
        return None
    index, (columns, centres) = header
    # Some layouts print how many accounts make up a line, in a column of its own
    # before the next numbered one.
    counted: tuple[int, int] | None = None
    heading = _COUNTED.search(lines[index])
    if heading:
        following = next(
            start
            for word, start, _ in tokens(lines[index])
            if word.isdigit() and start > heading.end()
        )
        counted = (heading.start(), following)
    body = []
    for line in lines[index + 1 :]:
        # A partial plan's memo block names products like any other line.
        if line.strip().startswith("Nachrichtlich"):
            continue
        if counted:
            for word, start, end in tokens(line):
                if counted[0] <= start and end <= counted[1] and word.isdigit():
                    line = line[:start] + " " * (end - start) + line[end:]
        body.append(line)
    threshold = centres[0] - 4
    entries = page_lines(
        body,
        threshold,
        {"memo": False},
        row_first=prints_row_first(body, profile=profile),
        profile=profile,
    )
    loose = [
        [(word, end) for word, _, end in tokens(line) if end > threshold and NUMBER.fullmatch(word)]
        for line in body
    ]
    find = _finder([[end for _, end in values] for values in loose], centres)
    rows: dict[str, list[Figures]] = {}
    for entry in entries:
        values = [(word, end) for word, end in entry.values if word != "-"]
        if values:
            key = entry.key.removeprefix("item/")
            rows.setdefault(key, []).append(_figures(values, columns, find))
    head = tuple(lines[:index])
    totals = [_figures(values, columns, find) for values in loose if values]
    return UnitPage(rows, totals, head, _header_years(head))


def partial_plan_pages(pages: Sequence[str]) -> dict[int, tuple[str, str]]:
    """Return ``page -> (statement, heading)`` of the pages starting a partial plan."""
    found: dict[int, tuple[str, str]] = {}
    for number, page in enumerate(pages, start=1):
        heading = "\n".join([line for line in page.split("\n") if line.strip()][:HEADING_LINES])
        match = re.search(r"Teil(ergebnis|finanz)plan(?! B\b|[ \d]*, B\.)", heading)
        if match and re.search(r"^\s*(?:\d{2}\s+1|1\s+\d{2})\s+\+?\s*Steuern", page, re.MULTILINE):
            found[number] = ("result" if match[1] == "ergebnis" else "financial", heading)
    return found
