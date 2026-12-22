"""The budget statute's figures and the preliminary report's overviews by product area."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from statistics import median

from haushalt.proof.text import euros, to_cents

_WORD = re.compile(r"\S+")
_AMOUNT = r"(-?\d{1,3}(?:\.\d{3})*(?:,\d{2})?)"
# Matched against the text with all white space removed, since letter spacing
# splits words; "." stands for an umlaut a broken font may garble.
_STATUTE_FIGURES: dict[str, str] = {
    "income": r"GesamtbetragderErtr.geauf",
    "expenses": r"GesamtbetragderAufwendungenauf",
    "result": r"(Jahresergebnis|Jahresfehlbetrags?|Jahres.berschuss(?:es)?)von",
    "reserve_use": r"Haushaltsausgleich",
    "after_reserve": r"unterInanspruchnahmederAusgleichsr.cklage(?:von)?",
    "operating_in": r"EinzahlungenauslaufenderVerwaltungst.tigkeitauf",
    "operating_out": r"AuszahlungenauslaufenderVerwaltungst.tigkeitauf",
    "investing_financing_in": (
        r"EinzahlungenausderInvestitionst.tigkeitundderFinanzierungst.tigkeitauf"
    ),
    "investing_financing_out": (
        r"AuszahlungenausderInvestitionst.tigkeitundderFinanzierungst.tigkeitauf"
    ),
    "loans": r"Kreditef.rInvestitionenundInvestitionsf.rder(?:ungs)?ma.nahmenauf",
    "commitments": r"Verpflichtungserm.chtigungenauf",
}


# Figures only a statute that provides for a reserve states.
_RESERVE_FIGURES = {"reserve_use", "after_reserve"}


@dataclass(frozen=True)
class Statute:
    """The figures of §§ 1 and 2 of a budget statute, keyed by what they total."""

    year: int
    page: int
    figures: dict[str, int]
    unread: tuple[str, ...] = ()  # figures a statute states that were not found


def find_statutes(pages: Sequence[str]) -> list[Statute]:
    """Return the budget statutes printed in a document, supplements left out."""
    found: list[Statute] = []
    for number, page in enumerate(pages, start=1):
        squashed = "".join(page.split())
        if "Haushaltssatzung" not in squashed or "GesamtbetragderErtr" not in squashed:
            continue
        year = re.search(r"Haushaltsjahr(20\d\d)", squashed)
        if year is None or "Nachtragshaushaltssatzung" in squashed:
            continue
        if number < len(pages) and "Verpflichtungserm" not in squashed:
            squashed += "".join(pages[number].split())
        figures: dict[str, int] = {}
        for key, pattern in _STATUTE_FIGURES.items():
            match = re.search(pattern + _AMOUNT, squashed)
            if match is None:
                continue
            value = euros(to_cents(match[match.lastindex or 1]))
            if key == "result" and match[1].startswith("Jahresfehlbetrag"):
                value = -abs(value)
            figures[key] = value
        reserve = re.search(r"Ausgleichsr.cklage", squashed) is not None
        unread = tuple(
            key
            for key in _STATUTE_FIGURES
            if key not in figures and (reserve or key not in _RESERVE_FIGURES)
        )
        found.append(Statute(int(year[1]), number, figures, unread))
    return found


_OVERVIEW_ROW = re.compile(
    r"^\s*(?P<code>\d\.\d|\d{2}\s*-\s*\d{2}|\d{1,2})\s+(?P<label>[A-ZÄÖÜa-z][^\d]*?)\s+"
    r"(?P<values>(?:-?\d[\d.]*(?:,\d{2})?(?:\s+|$))+)$"
)
# A code and a name that wraps before any figure.
_OVERVIEW_OPENING = re.compile(r"^\s*(?P<code>\d\.\d|\d{2}(?:-\d{2})?)\s+[A-ZÄÖÜa-z][^\d]*$")
_OVERVIEW_TITLES = {
    "result": "ÜbersichtüberErträgeundAufwendungen",
    "financial": "ÜbersichtüberEinzahlungenundAuszahlungen",
}
# Value columns of one of the three years.
OVERVIEW_WIDTH = {"result": 4, "financial": 6}
OVERVIEW_YEARS = 3


@dataclass(frozen=True)
class OverviewRow:
    """One line of an overview: its area code and the printed cents by position.

    Position ``3 * width`` positions run over the year before last, the last
    year and the budget year.
    """

    code: str
    label: str
    page: int
    cells: dict[int, int]


@dataclass
class Overview:
    """One overview table by product area, over all its pages."""

    statement: str
    rows: list[OverviewRow] = field(default_factory=list)


def _join_wrapped(lines: Iterable[str]) -> list[str]:
    """Put an area's code back in front of figures that stand on its name's next line."""
    joined: list[str] = []
    code = ""
    for line in lines:
        opening = _OVERVIEW_OPENING.match(line)
        if opening:
            code = opening["code"]
            continue
        indent = len(line) - len(line.lstrip())
        if code and indent > len(code) and not _OVERVIEW_ROW.match(line):
            # The code takes blanks, so every figure keeps its place on the line.
            candidate = code + line[len(code) :]
            if _OVERVIEW_ROW.match(candidate):
                line = candidate
        if line.strip():
            code = ""
        joined.append(line)
    return joined


def _overview_rows(page: str, number: int, width: int) -> list[OverviewRow]:
    lines = [
        match for line in _join_wrapped(page.split("\n")) if (match := _OVERVIEW_ROW.match(line))
    ]
    full = width * OVERVIEW_YEARS
    parsed = [
        (match, [(m.group(), m.end()) for m in _WORD.finditer(match.string, match.start("values"))])
        for match in lines
    ]
    complete = [values for _, values in parsed if len(values) == full]
    if not complete:
        return []
    edges = [median(values[i][1] for values in complete) for i in range(full)]
    rows: list[OverviewRow] = []
    for match, values in parsed:
        cells = {
            min(range(full), key=lambda i: abs(edges[i] - end)): to_cents(token)
            for token, end in values
        }
        code = "".join(match["code"].split())
        rows.append(OverviewRow(code, match["label"].strip(), number, cells))
    return rows


def find_overviews(pages: Sequence[str]) -> list[Overview]:
    """Return the overviews of income or payments by product area of a document."""
    found: list[Overview] = []
    current: Overview | None = None
    for number, page in enumerate(pages, start=1):
        head = "".join("".join([line for line in page.split("\n") if line.strip()][:8]).split())
        statement = next((key for key, title in _OVERVIEW_TITLES.items() if title in head), None)
        if statement is not None:
            # A table by budget rather than by product area numbers its rows
            # with four digits or more, so it yields none.
            rows = _overview_rows(page, number, OVERVIEW_WIDTH[statement])
            if not rows:
                current = None
                continue
            if current is None or current.statement != statement:
                current = Overview(statement)
                found.append(current)
            current.rows.extend(rows)
        elif current is not None:
            rows = _overview_rows(page, number, OVERVIEW_WIDTH[current.statement])
            if rows:
                current.rows.extend(rows)
            else:
                current = None
    return found
