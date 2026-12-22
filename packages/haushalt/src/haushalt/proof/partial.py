"""Figures of partial plans, read line by line to confirm what a release holds.

Partial plans come in layouts of their own, so a line is matched by the row or
account it names and by its figures in order, not by column numbers.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from haushalt.proof.tables import HEADING_LINES, page_lines, prints_row_first
from haushalt.proof.text import NUMBER, to_cents, tokens

# "2026", but not part of a date, an amount or a note such as "ab 2026:".
_HEADER_YEAR = re.compile(r"(?<![\d.])20\d\d(?![\d.:])")


@dataclass
class UnitPage:
    """The figures of one page of a partial plan, without their column numbers.

    ``rows`` maps a row or account key to the figures of each line naming it,
    ``lines`` holds the figures of every line, for totals printed without a
    row number. All in cents, left to right. ``head`` is what stands above the
    column numbers, ``years`` the years it names over the columns, left to
    right.
    """

    rows: dict[str, list[tuple[int, ...]]]
    lines: set[tuple[int, ...]]
    head: tuple[str, ...]
    years: tuple[int, ...]


def _unit_header(line: str) -> float | None:
    """Return the centre of the first value column of a partial plan's header line."""
    parts = tokens(line)
    words = [word for word, _, _ in parts]
    if words[:2] != ["1", "2"] or "3" not in words:
        return None
    after = words.index("3") + 1
    if sum(word.isdigit() for word in words[after:]) < 3 or not words[after].isdigit():
        return None
    _, start, end = parts[after]
    return (start + end - 1) / 2


def _header_years(head: Sequence[str]) -> tuple[int, ...]:
    """Return the years over a table's columns, from left to right; the title aside."""
    found = [
        ((match.start() + match.end()) / 2, int(match.group()))
        for line in head
        if not re.search(r"Teil(?:ergebnis|finanz)plan", line)
        for match in _HEADER_YEAR.finditer(line)
    ]
    return tuple(year for _, year in sorted(found))


def read_unit_page(page: str) -> UnitPage | None:
    """Read a partial plan's page, or ``None`` if it has no table header."""
    lines = page.split("\n")
    header = next(
        ((i, centre) for i, line in enumerate(lines) if (centre := _unit_header(line))), None
    )
    if header is None:
        return None
    index, first = header
    # Some layouts print how many accounts make up a line, in a column of its own
    # before the next numbered one.
    counted: tuple[int, int] | None = None
    heading = re.search(r"Anzahl von Info", lines[index])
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
    row_first = prints_row_first(body)
    threshold = first - 4
    rows: dict[str, list[tuple[int, ...]]] = {}
    for entry in page_lines(body, threshold, {"memo": False}, row_first=row_first):
        values = tuple(to_cents(token) for token, _ in entry.values if token != "-")
        if values:
            rows.setdefault(entry.key.removeprefix("item/"), []).append(values)
    loose = {
        tuple(
            to_cents(word)
            for word, _, end in tokens(line)
            if end > threshold and NUMBER.fullmatch(word)
        )
        for line in body
    }
    head = tuple(lines[:index])
    return UnitPage(rows, loose - {()}, head, _header_years(head))


def partial_plan_pages(pages: Sequence[str]) -> dict[int, tuple[str, str]]:
    """Return ``page -> (statement, heading)`` of the pages starting a partial plan."""
    found: dict[int, tuple[str, str]] = {}
    for number, page in enumerate(pages, start=1):
        heading = "\n".join([line for line in page.split("\n") if line.strip()][:HEADING_LINES])
        match = re.search(r"Teil(ergebnis|finanz)plan(?! B\b|[ \d]*, B\.)", heading)
        if match and re.search(r"^\s*(?:\d{2}\s+1|1\s+\d{2})\s+\+?\s*Steuern", page, re.MULTILINE):
            found[number] = ("result" if match[1] == "ergebnis" else "financial", heading)
    return found
