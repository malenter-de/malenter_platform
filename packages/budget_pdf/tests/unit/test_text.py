"""The text layer: font families, the glyph repair, and lines of words."""

from __future__ import annotations

import pytest

from budget_pdf.text import UNKNOWN, Char, Line, Page, Word, decode, family, glyph_map, lines

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("fontname", "expected"),
    [
        ("DXCYXR+LiberationSans-Bold", "LiberationSans"),
        ("LiberationSans,Italic", "LiberationSans"),
        ("ABCDEF+Calibri", "Calibri"),
        ("Helvetica", "Helvetica"),
    ],
)
def test_a_font_family_has_no_subset_prefix_and_no_style(fontname: str, expected: str) -> None:
    assert family(fontname) == expected


def test_the_glyph_map_of_liberation_sans_reads_german_and_digits() -> None:
    mapping = glyph_map("LiberationSans")

    assert mapping is not None
    assert (mapping[57], mapping[166], mapping[184], mapping[19]) == ("V", "ä", "ö", "0")
    assert glyph_map("Calibri") is None


@pytest.mark.parametrize(
    ("text", "fontname", "expected"),
    [
        ("(cid:57)", "GHIJKL+LiberationSans-Bold", ("V", True)),
        ("(cid:166)", "LiberationSans", ("ä", True)),
        ("a", "ABCDEF+Calibri", ("a", False)),
        ("(cid:5)", "ABCDEF+Calibri", (UNKNOWN, False)),
        ("(cid:99999)", "LiberationSans", (UNKNOWN, False)),
    ],
)
def test_a_glyph_number_is_repaired_where_a_map_knows_it(
    text: str, fontname: str, expected: tuple[str, bool]
) -> None:
    assert decode(text, fontname) == expected


def word_chars(text: str, x0: float, y0: float, width: float = 4.0) -> list[Char]:
    """Return a text's characters side by side, from x0 on the baseline y0."""
    return [Char(c, x0 + i * width, x0 + (i + 1) * width, y0, y0 + 8.0) for i, c in enumerate(text)]


def test_characters_are_grouped_into_lines_and_words() -> None:
    chars = word_chars("Steuern", 74, 600) + word_chars("1.234", 280, 600.5)
    chars += [*word_chars("Zeile", 74, 584), Char(" ", 94, 96, 584, 592)]
    chars += word_chars("2", 96, 584)

    found = lines(reversed(chars))

    assert [line.text for line in found] == ["Steuern 1.234", "Zeile 2"]
    assert [(w.x0, w.x1) for w in found[0].words] == [(74, 102), (280, 300)]


def test_a_narrow_gap_stays_inside_a_word() -> None:
    chars = word_chars("Grund", 74, 600) + word_chars("steuer", 94.5, 600)

    [line] = lines(chars)

    assert [w.text for w in line.words] == ["Grundsteuer"]


def test_a_page_with_curves_and_at_most_a_page_number_is_outlined() -> None:
    page_number = [Line([Word("31", 292.0, 302.0, 5.0, 15.0)])]
    footer = [
        Line(
            [
                Word("583", 500.0, 515.0, 5.0, 15.0),
                Word("/", 517.0, 520.0, 5.0, 15.0),
                Word("621", 522.0, 537.0, 5.0, 15.0),
            ]
        )
    ]

    assert Page(number=33, lines=page_number, curves=500).outlined
    assert Page(number=34, lines=[], curves=100).outlined
    assert not Page(number=35, lines=page_number, curves=99).outlined
    assert not Page(number=584, lines=footer, curves=500).outlined
