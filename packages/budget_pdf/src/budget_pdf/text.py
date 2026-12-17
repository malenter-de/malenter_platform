"""The text of a PDF page as lines of positioned words, with broken fonts repaired.

A font embedded without a ToUnicode map gives pdfminer no characters, only
glyph numbers, which it reports as `(cid:N)`. Where the font kept its own
glyph order, a glyph map of the full font (`glyphs/<family>.json`, written by
the repository's `scripts/glyph_maps.py`) turns each number back into its
character. The repair is per font: a character from a font that has its map,
or that pdfminer could decode, is left as it is. A glyph number no map
covers becomes U+FFFD and is counted, so a page that could not be read whole
says so.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files
from pathlib import Path

from pdfminer.high_level import extract_pages
from pdfminer.layout import LTChar, LTComponent, LTContainer, LTCurve

CID = re.compile(r"^\(cid:(\d+)\)$")
SUBSET = re.compile(r"^[A-Z]{6}\+")
# A page with at most five non-whitespace characters (a bare page number) and at
# least a hundred Bézier curves holds text drawn as vector outlines rather than
# characters. Measured on the archived budgets: outlined partial plans carry
# 2-3 characters and 510-3,066 curves; yearly plans have no page below 7
# non-whitespace characters with curves.
OUTLINED_MAX_CHARS = 5
OUTLINED_MIN_CURVES = 100
UNKNOWN = "�"


@dataclass(frozen=True)
class Char:
    """One character with its box, in PDF points from the page's bottom left."""

    text: str
    x0: float
    x1: float
    y0: float
    y1: float

    @property
    def size(self) -> float:
        """The height of the character's box, about its font size."""
        return self.y1 - self.y0


@dataclass
class Word:
    """Characters that stand together on one line."""

    text: str
    x0: float
    x1: float
    y0: float
    y1: float

    @property
    def centre(self) -> float:
        """The word's horizontal centre."""
        return (self.x0 + self.x1) / 2


@dataclass
class Line:
    """Words that share a baseline, left to right."""

    words: list[Word]

    @property
    def y0(self) -> float:
        """The bottom of the line's lowest word."""
        return min(w.y0 for w in self.words)

    @property
    def y1(self) -> float:
        """The top of the line's highest word."""
        return max(w.y1 for w in self.words)

    @property
    def text(self) -> str:
        """The words joined by single spaces."""
        return " ".join(w.text for w in self.words)


@dataclass
class Page:
    """The lines of one page, top to bottom."""

    number: int
    lines: list[Line]
    unknown: int = 0
    repaired: int = 0
    fonts: set[str] = field(default_factory=set)
    curves: int = 0

    @property
    def outlined(self) -> bool:
        """Whether the page holds drawn curves and next to no characters."""
        characters = sum(len(word.text) for line in self.lines for word in line.words)
        return characters <= OUTLINED_MAX_CHARS and self.curves >= OUTLINED_MIN_CURVES


def family(fontname: str) -> str:
    """Return a PDF font's family: no subset prefix, no style.

    `DXCYXR+LiberationSans-Bold` and `LiberationSans,Italic` are both
    `LiberationSans`.
    """
    return re.split(r"[-,]", SUBSET.sub("", fontname), maxsplit=1)[0]


@cache
def glyph_map(name: str) -> dict[int, str] | None:
    """Return the glyph map of a font family, or None if the package has none."""
    resource = files("budget_pdf").joinpath("glyphs", f"{name}.json")
    if not resource.is_file():
        return None
    glyphs = json.loads(resource.read_text(encoding="utf-8"))["glyphs"]
    return {int(gid): char for gid, char in glyphs.items()}


def decode(text: str, fontname: str) -> tuple[str, bool]:
    """Return a character as it reads and whether it was repaired.

    Args:
        text: What pdfminer reports: the character, or `(cid:N)`.
        fontname: The name of the font it was set in.

    Returns:
        The character, U+FFFD where no glyph map knows it, and True where a
        glyph map supplied it.
    """
    match = CID.match(text)
    if match is None:
        return text, False
    mapping = glyph_map(family(fontname))
    if mapping is None:
        return UNKNOWN, False
    char = mapping.get(int(match.group(1)))
    return (char, True) if char is not None else (UNKNOWN, False)


def chars(component: LTComponent) -> Iterator[LTChar]:
    """Yield every character of a layout object, inside figures too."""
    if isinstance(component, LTChar):
        yield component
    elif isinstance(component, LTContainer):
        for child in component:
            yield from chars(child)


def curve_count(component: LTComponent) -> int:
    """Count Bézier curves in a layout object, excluding straight lines and rectangles."""
    if type(component) is LTCurve:
        return 1
    if isinstance(component, LTContainer):
        return sum(curve_count(child) for child in component)
    return 0


def lines(page_chars: Iterable[Char]) -> list[Line]:
    """Group characters into lines and words.

    A character joins a line when its vertical centre lies within a third of
    its height of the line's; it starts a new word after a space or a gap of
    more than a fifth of its height.
    """
    rows: list[tuple[float, list[Char]]] = []
    for char in sorted(page_chars, key=lambda c: -(c.y0 + c.y1)):
        middle = (char.y0 + char.y1) / 2
        if rows and abs(rows[-1][0] - middle) <= char.size / 3:
            rows[-1][1].append(char)
        else:
            rows.append((middle, [char]))
    result = []
    for _, row in rows:
        words: list[Word] = []
        last: Char | None = None
        for char in sorted(row, key=lambda c: c.x0):
            if char.text.isspace():
                last = None
                continue
            gap = char.x0 - last.x1 if last else None
            if words and gap is not None and gap <= char.size / 5:
                word = words[-1]
                word.text += char.text
                word.x1 = max(word.x1, char.x1)
                word.y0, word.y1 = min(word.y0, char.y0), max(word.y1, char.y1)
            else:
                words.append(Word(char.text, char.x0, char.x1, char.y0, char.y1))
            last = char
        if words:
            result.append(Line(words))
    return result


def read_pages(path: Path, numbers: Iterable[int] | None = None) -> Iterator[Page]:
    """Read a PDF's pages as lines of words.

    Args:
        path: The PDF.
        numbers: The pages to read, counted from 1; all when None.

    Yields:
        Each page with its lines and how many characters were repaired or
        stayed unknown.
    """
    wanted = None if numbers is None else sorted({n - 1 for n in numbers})
    for index, layout in enumerate(extract_pages(path, page_numbers=wanted, laparams=None)):
        number = index + 1 if wanted is None else wanted[index] + 1
        page = Page(number=number, lines=[])
        found = []
        for raw in chars(layout):
            text, repaired = decode(raw.get_text(), raw.fontname)
            page.fonts.add(raw.fontname)
            page.repaired += repaired
            page.unknown += text == UNKNOWN
            found.append(Char(text, raw.x0, raw.x1, raw.y0, raw.y1))
        page.curves = curve_count(layout)
        page.lines = lines(found)
        yield page
