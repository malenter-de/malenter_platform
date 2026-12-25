"""Text of a PDF's pages and the German numbers in it, read with ``pdftotext``.

Nothing in this package imports the ``budget_pdf`` reader modules or
``haushalt.load``: only the statutory form catalogue
(:mod:`haushaltsrecht.state_forms`) is shared, and the proof reads every PDF
independently with ``pdftotext``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from malenter.intake import IntakeException
from malenter.sandbox import SANDBOX_INPUT_PLACEHOLDER, run_command_in_sandbox

# Some documents embed a subset font without a usable character map: every
# glyph then comes out 29 code points below the character it draws (the
# standard TrueType glyph order). A line holding control characters is such a
# line, since its digits and spaces land there.
_GLYPH_OFFSET = 29
_GLYPH_LIMIT = 0x62


NUMBER = re.compile(r"-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{2})?-?")
_TOKEN = re.compile(r"\S+")


def decode_line(line: str) -> str:
    """Undo the glyph offset of a line set in a font without a character map."""
    if not any(char < " " and char not in "\t\r" for char in line):
        return line
    return "".join(
        chr(ord(char) + _GLYPH_OFFSET) if ord(char) < _GLYPH_LIMIT and char not in " \t\r" else char
        for char in line
    )


def split_pages(text: str) -> list[str]:
    """Split ``pdftotext`` output into decoded pages, the first page first."""
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return ["\n".join(decode_line(line) for line in page.split("\n")) for page in pages]


def pdf_pages(
    path: Path,
    first: int | None = None,
    last: int | None = None,
    *,
    intake_exceptions: Sequence[IntakeException] = (),
) -> list[str]:
    """Return the decoded layout text of a PDF's pages via sandboxed ``pdftotext``."""
    command = ["pdftotext", "-layout"]
    if first is not None:
        command += ["-f", str(first)]
    if last is not None:
        command += ["-l", str(last)]
    command += [SANDBOX_INPUT_PLACEHOLDER, "-"]
    raw = run_command_in_sandbox(
        path,
        command,
        kind="pdf",
        exceptions=intake_exceptions,
    )
    return split_pages(raw.decode("utf-8", errors="replace"))


def to_cents(token: str) -> int:
    """Return a German-formatted amount (``1.234,50`` or ``1.234,50-``) in cents."""
    negative = token.startswith("-") or token.endswith("-")
    digits = token.strip("-").replace(".", "")
    whole, _, fraction = digits.partition(",")
    value = int(whole) * 100 + int((fraction or "0").ljust(2, "0"))
    return -value if negative else value


def euros(cents: int) -> int:
    """Round cents to whole euros, half away from zero."""
    quotient = (abs(cents) + 50) // 100
    return -quotient if cents < 0 else quotient


def tokens(line: str) -> list[tuple[str, int, int]]:
    """Return ``(word, start, end)`` of every word of a layout line."""
    return [(match.group(), match.start(), match.end()) for match in _TOKEN.finditer(line)]
