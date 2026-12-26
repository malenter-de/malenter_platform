"""Shared text normalisation for calendar event titles and place names.

Provides one function for titles (:func:`normalize_title`) and one for places
(:func:`normalize_place`), used everywhere in ``termine`` for matching places,
category labels and cross-source event titles. Leaves key derivation in
``event_feeds`` / ``termine.identity`` untouched.
"""

from __future__ import annotations

import re
import unicodedata

_WS_RE = re.compile(r"\s+")

_DOUBLE_QUOTES: frozenset[str] = frozenset(
    {
        '"',
        "\u201c",  # “
        "\u201d",  # ”
        "\u201e",  # „
        "\u201f",  # ‟
        "\u00ab",  # «
        "\u00bb",  # »
        "\uff02",  # ＂
    }
)

_SINGLE_QUOTES: frozenset[str] = frozenset(
    {
        "'",
        "\u2018",  # ‘
        "\u2019",  # ’
        "\u201a",  # ‚
        "\u201b",  # ‛
        "\u2039",  # ‹
        "\u203a",  # ›
        "\u00b4",  # ´
        "`",
        "\u2032",  # ′
        "\uff07",  # ＇
    }
)


def _is_strippable_edge(ch: str) -> bool:
    """Return True for whitespace or non-bracket punctuation at string boundaries."""
    if ch.isspace():
        return True
    cat = unicodedata.category(ch)
    return cat.startswith("P") and cat not in ("Ps", "Pe")


def _normalize_text(text: str) -> str:
    """Normalise text: NFC, unified dashes/quotes, casefold, collapsed whitespace, trimmed outer punctuation.

    Drops no word, no number and no bracket (``Ps``/``Pe``).
    """
    nfc = unicodedata.normalize("NFC", text)
    chars: list[str] = []
    for ch in nfc:
        if ch == "\u2212" or unicodedata.category(ch) == "Pd":
            chars.append("-")
        elif ch in _DOUBLE_QUOTES:
            chars.append('"')
        elif ch in _SINGLE_QUOTES:
            chars.append("'")
        else:
            chars.append(ch)
    folded = _WS_RE.sub(" ", "".join(chars).casefold()).strip()
    start = 0
    end = len(folded)
    while start < end and _is_strippable_edge(folded[start]):
        start += 1
    while end > start and _is_strippable_edge(folded[end - 1]):
        end -= 1
    return folded[start:end]


def normalize_title(text: str) -> str:
    """Normalise an event title or category label for exact comparison."""
    return _normalize_text(text)


def normalize_place(text: str) -> str:
    """Normalise a place name, spelling or printed location text for exact comparison."""
    return _normalize_text(text)
