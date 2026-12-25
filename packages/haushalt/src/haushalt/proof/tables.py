"""Rows and columns of a plan or account table in a PDF's layout text.

A cell is the number printed under a column number of the table's header line.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from statistics import median

from haushalt.proof.text import NUMBER, to_cents, tokens
from haushaltsrecht import StateProfile

_TABLE_HEADING = re.compile(
    r"^\s*(?:\d\s+)?(?:Gesamt)?(Ergebnisplan|Finanzplan|Ergebnisrechnung|Finanzrechnung)\b"
)
_PARTIAL_HEADING = re.compile(r"Teil(?:ergebnis|finanz)")
_ROW_NUMBER = re.compile(r"(\d{1,2})([a-f])?")
# An account has seven digits, a product named below a row five.
_ITEM_NUMBER = re.compile(r"\d{5}(?:\d{2})?")
_LEAD = re.compile(r"\d[\d.,…+]*[a-f]?\.*|C|#+")
_ACCOUNT_GROUP = re.compile(r"\d{3},?")
_PAGE_NUMBER = re.compile(r"\s*\d{1,3}(?:\s*/\s*\d+)?\s*")
HEADING_LINES = 8


@dataclass(frozen=True)
class Cell:
    """One printed number: its value in cents and the page it stands on."""

    cents: int
    page: int


@dataclass
class Table:
    """A whole-budget table, possibly running over several pages.

    Rows are keyed by their printed row number (``"22"``, ``"35a"``), an
    account item by ``"<row>/<account>"``, and the memo lines of the internal
    charges by ``"internal_in"`` and ``"internal_out"``. Column numbers are the
    ones the header line prints.
    """

    statement: str
    columns: tuple[int, ...]
    pages: list[int] = field(default_factory=list)
    unit_level: str | None = None
    rows: dict[str, dict[int, Cell]] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    years: dict[int, int] = field(default_factory=dict)
    unplaced: list[tuple[str, str, int]] = field(default_factory=list)


@dataclass
class Line:
    """A row read from a page: its key, its words and its values with their right edges."""

    key: str
    label: str
    values: list[tuple[str, int]]


def column_header(line: str) -> tuple[tuple[int, ...], tuple[float, ...]] | None:
    """Return the value columns and their centres from a ``1 2 3 4 …`` header line."""
    parts = tokens(line)
    words = [token for token, _, _ in parts]
    for index, word in enumerate(words):
        rest = words[index + 1 :]
        if word != "3" or len(rest) < 3 or not all(item.isdigit() for item in rest):
            continue
        numbers = tuple(int(item) for item in rest)
        if numbers[0] in (4, 5) and numbers == tuple(range(numbers[0], numbers[-1] + 1)):
            centres = tuple((start + end - 1) / 2 for _, start, end in parts[index + 1 :])
            return numbers, centres
    return None


def row_key(label: Sequence[str], *, row_first: bool = False, profile: StateProfile) -> str | None:
    """Return the row or account key a line's words before its first value name.

    Most tables print the account group before the row number; ``row_first``
    reads those that print the row number first.
    """
    lead: list[str] = []
    for position, word in enumerate(label):
        # "571 +  53110 Name": a sign between an account group and a product.
        if (
            word == "+"
            and [len(part) for part in lead] == [3]
            and position + 1 < len(label)
            and _ITEM_NUMBER.fullmatch(label[position + 1])
        ):
            continue
        if (word[0].isalpha() and word != "C") or word[0] in "+-=/":
            break
        lead.append(word)
    if not lead or not all(_LEAD.fullmatch(word) for word in lead):
        return None
    last = lead[0] if row_first and not _ITEM_NUMBER.fullmatch(lead[-1]) else lead[-1]
    # An account line may wrap its whole name onto the next line.
    if _ITEM_NUMBER.fullmatch(last):
        return f"item/{last}"
    # "23  686" with its text above or below is still a row, in the order that
    # names the row first.
    if len(lead) == len(label) and not (row_first and len(lead) == 2):
        return None
    # A spreadsheet column too narrow for its row number prints "####".
    if lead[0].startswith("#"):
        return "####"
    match = _ROW_NUMBER.fullmatch(last)
    if match and 0 < int(match[1]) <= profile.max_form_row:
        return last
    return None


def _memo_key(label: Sequence[str], *, profile: StateProfile) -> str | None:
    if not label:
        return None
    return profile.internal_memo_account_groups.get(label[0])


def _is_total_line(label: Sequence[str]) -> bool:
    """Say whether a line's words name a total, whose figures no blank row above may take."""
    return (
        any(word.startswith("=") for word in label)
        or "Ergebnisaus" in label
        or list(label) == ["Ergebnis"]
    )


def prints_row_first(lines: Sequence[str], *, profile: StateProfile) -> bool:
    """Say whether a table prints the row number before the account group."""
    last_row = profile.max_form_row
    votes = 0
    for line in lines:
        words = line.split()[:2]
        if len(words) == 2 and all(word.isdigit() for word in words):
            first, second = int(words[0]), int(words[1])
            if max(first, second) < 1000:  # not an account line
                votes += (first <= last_row < second) - (second <= last_row < first)
    return votes > 0


def page_lines(
    lines: Sequence[str],
    threshold: float,
    state: dict[str, bool],
    *,
    row_first: bool = False,
    profile: StateProfile,
) -> list[Line]:
    """Return the rows of one page below its header line."""
    last_row = profile.max_form_row
    found: list[Line] = []
    pending: Line | None = None
    bare: str | None = None  # a row number standing alone above its text
    held: list[tuple[str, int]] = []  # values printed on the next row's account codes
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("Nachrichtlich"):
            state["memo"] = True
            pending = None
            continue
        parts = tokens(line)
        values = [
            (token, end)
            for token, _, end in parts
            if end > threshold and (token == "-" or NUMBER.fullmatch(token))
        ]
        first_value = next(
            (
                index
                for index, (token, _, end) in enumerate(parts)
                if end > threshold and (token == "-" or NUMBER.fullmatch(token))
            ),
            len(parts),
        )
        label = [token for token, _, _ in parts[:first_value]]
        key = (
            _memo_key(label, profile=profile)
            if state["memo"]
            else row_key(label, row_first=row_first, profile=profile)
        )
        if key is None and bare and values and label and label[0] == "=":
            key = bare
        if not values and len(label) == len(parts) and all(word.isdigit() for word in label):
            if label and len(label[0]) <= 2 and 0 < int(label[0]) <= last_row:
                bare = label[0]
        elif values:
            bare = None
        if key is None and values and label and all(map(_ACCOUNT_GROUP.fullmatch, label)):
            # "641, / 642, <values> / 646 Name": the figures are centred on the
            # row below, never on a blank row above.
            held, pending = values, None
            continue
        if key is not None:
            entry = Line(key, " ".join(label), values or held)
            values, held = entry.values, []
            if values:
                found.append(entry)
                pending = None
            else:
                pending = entry
        elif (
            pending is not None
            and values
            and not _is_total_line(label)
            # Tables that name the row first set a row's figures on its own line.
            and not (row_first and label and not pending.key.startswith("item/"))
            and not _PAGE_NUMBER.fullmatch(line)
            # A header's year alone is no figure.
            and not all(re.fullmatch(r"20\d\d", token) for token, _ in values)
        ):
            pending.values = values
            found.append(pending)
            pending = None
    return found


def column_finder(ends: Iterable[int], centres: Sequence[float]) -> Callable[[int], int | None]:
    """Return the lookup from a figure's right edge to the column it stands under.

    Args:
        ends: Right edges of a page's figures, which say how far they overhang.
        centres: Centres of the column numbers in the header line.

    Returns:
        A function giving the column's position, or ``None`` between columns.
    """
    offsets = [end - max(c for c in centres if c <= end) for end in ends if end >= centres[0]]
    offset = median(offsets) if offsets else 0
    spacing = min(right - left for left, right in pairwise(centres))

    def find(end: int) -> int | None:
        distance, index = min(
            (abs(end - centre - offset), index) for index, centre in enumerate(centres)
        )
        return None if distance > spacing / 2 else index

    return find


def _place(
    table: Table,
    entries: Iterable[Line],
    centres: Sequence[float],
    page: int,
    current_row: list[str],
) -> None:
    """File each value of a page's rows under the column it stands below."""
    entries = list(entries)
    ends = [end for entry in entries for token, end in entry.values if token != "-"]
    if not any(end >= centres[0] for end in ends):
        return
    find = column_finder(ends, centres)
    for entry in entries:
        key = entry.key
        if key.startswith("item/"):
            key = f"{current_row[-1]}/{key.removeprefix('item/')}"
        elif not key.startswith("internal"):
            current_row.append(key)
        cells = table.rows.setdefault(key, {})
        table.labels.setdefault(key, entry.label)
        for token, end in entry.values:
            if token == "-":
                continue
            index = find(end)
            if index is None or table.columns[index] in cells:
                table.unplaced.append((key, token, page))
                continue
            cells[table.columns[index]] = Cell(to_cents(token), page)


def _year_columns(line: str, columns: Sequence[int], centres: Sequence[float]) -> dict[int, int]:
    """Return ``column -> fiscal year`` from the header line that prints the years."""
    found: dict[int, int] = {}
    for token, start, end in tokens(line):
        if re.fullmatch(r"20\d\d", token):
            centre = (start + end - 1) / 2
            index = min(range(len(centres)), key=lambda i: abs(centres[i] - centre))
            found[columns[index]] = int(token)
    return found


def find_tables(
    pages: Sequence[str],
    root_levels: Iterable[str] = (),
    *,
    profile: StateProfile,
) -> list[Table]:
    """Return every whole-budget plan or account table of a document.

    A table is a page whose heading names a result or financial plan or
    account and which has a column header line. Partial plans are left out,
    except those of a unit whose level is one of ``root_levels``. Consecutive
    pages with the same heading and columns are one table.
    """
    tables: list[Table] = []
    state = {"memo": False}
    current_row: list[str] = ["0"]
    for number, page in enumerate(pages, start=1):
        lines = page.split("\n")
        heading = [line for line in lines if line.strip()][:HEADING_LINES]
        level = None
        if any(_PARTIAL_HEADING.search(line) for line in heading):
            level = next(
                (name for name in root_levels if any(name in line for line in heading)), None
            )
            if level is None:
                continue
            match = re.search(r"Teil(ergebnis|finanz)", "\n".join(heading))
            statement = "result" if match and match[1] == "ergebnis" else "financial"
        else:
            match = next(filter(None, (_TABLE_HEADING.match(line) for line in heading)), None)
            if match is None:
                continue
            statement = "result" if match[1].startswith("Ergebnis") else "financial"
        header = next(
            ((i, found) for i, line in enumerate(lines) if (found := column_header(line))), None
        )
        if header is None:
            continue
        header_index, (columns, centres) = header
        previous = tables[-1] if tables else None
        continues = (
            previous is not None
            and previous.statement == statement
            and previous.columns == columns
            and previous.unit_level == level
            and previous.pages[-1] == number - 1
        )
        if not continues:
            state["memo"] = False
            current_row = ["0"]
        entries = page_lines(lines[header_index + 1 :], centres[0] - 4, state, profile=profile)
        if continues and previous is not None:
            table = previous
        elif entries:
            table = Table(statement, columns, unit_level=level)
            tables.append(table)
        else:
            continue
        table.pages.append(number)
        for line in lines[:header_index]:
            table.years.update(_year_columns(line, columns, centres))
        _place(table, entries, centres, number, current_row)
    return tables
