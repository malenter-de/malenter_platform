"""Unit tests for vector outline geometry, clustering, and alphabet lookup."""

from __future__ import annotations

import math

import pytest
from pdfminer.layout import LTCurve

from budget_pdf.outlines import (
    UNKNOWN,
    Alphabet,
    OutlineGlyph,
    OutlineLine,
    OutlinePage,
    Shape,
    _cluster_samples,
    _compute_shape,
    _is_dark_fill,
    _shape_distance,
    decode_outline_page,
    learn_alphabet,
)
from budget_pdf.text import Line, Page, Word

pytestmark = pytest.mark.unit


_SYNTHETIC_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_CODEWORDS_12: list[int] = []
for _cand in range(1, 1 << 12):
    if 3 <= _cand.bit_count() <= 9 and all(
        (_cand ^ _prev).bit_count() >= 4 for _prev in _CODEWORDS_12
    ):
        _CODEWORDS_12.append(_cand)


def _synthetic_shape(char: str, *, ascender: float = 6.0) -> Shape:
    """Build a deterministic, mutually distinct vector Shape for `char`."""
    code = _CODEWORDS_12[_SYNTHETIC_CHARS.index(char)]
    w = 3.8 if char.isupper() or char.isdigit() else 3.4
    h = 5.6 if char.isupper() or char.isdigit() else 4.4
    cx, cy = w / 2.0, h / 2.0
    pts: list[tuple[float, float]] = []
    bit = 0
    for k in range(14):
        angle = 2.0 * math.pi * k / 14.0
        rad = 0.50 if k in (0, 7) else (0.50 if (code >> bit) & 1 else 0.16)
        if k not in (0, 7):
            bit += 1
        pts.append((cx + rad * w * math.cos(angle), cy + rad * h * math.sin(angle)))
    pts.append(pts[0])
    curve = LTCurve(0.0, pts, stroke=False, fill=True, non_stroking_color=0.0)
    return _compute_shape([curve], ascender=ascender, baseline=0.0)


def _outline_word(
    text: str,
    x0: float,
    y0: float,
    *,
    overrides: dict[str, str] | None = None,
) -> list[OutlineGlyph]:
    """Build a list of OutlineGlyphs for `text` starting at `(x0, y0)`."""
    glyphs: list[OutlineGlyph] = []
    x = x0
    for ch in text:
        drawn = overrides.get(ch, ch) if overrides else ch
        shape = _synthetic_shape(drawn)
        glyphs.append(OutlineGlyph(x, x + 3.8, y0, y0 + 5.6, shape))
        x += 4.2
    return glyphs


def _outline_form_page(
    extra_words: list[str],
    *,
    overrides: dict[str, str] | None = None,
    number: int = 2,
) -> OutlinePage:
    """Build a minimal outlined four-column form page with extra words above the table."""
    lines_out: list[OutlineLine] = []
    # Unit / label line carrying the words under test
    unit_words: list[list[OutlineGlyph]] = []
    x = 70.0
    for word in extra_words:
        unit_words.append(_outline_word(word, x, 740.0, overrides=overrides))
        x += 4.2 * (len(word) + 2)
    if unit_words:
        lines_out.append(OutlineLine(ascender=6.0, baseline=740.0, words=unit_words))
    # Model four-column header line (Anchor 3: teaches A, G, a, b, e, g, h, i, m, n, r, s, t, u, w, z)
    header_tokens = ("bisheriger", "Ansatz", "mehr", "weniger", "neuer", "Gesamtansatz")
    hx = 200.0
    header_words: list[list[OutlineGlyph]] = []
    for tok in header_tokens:
        header_words.append(_outline_word(tok, hx, 710.0, overrides=overrides))
        hx += 4.2 * (len(tok) + 2)
    lines_out.append(OutlineLine(ascender=6.0, baseline=710.0, words=header_words))
    # Column-number line 1..7 with uniform spacing > 30 in cols 4..7 (Anchor 1)
    col_xs = (39.0, 56.5, 119.5, 288.0, 367.0, 446.0, 525.0)
    col_words = [
        _outline_word(str(idx), cx - 1.9, 695.0, overrides=overrides)
        for idx, cx in enumerate(col_xs, 1)
    ]
    lines_out.append(OutlineLine(ascender=6.0, baseline=695.0, words=col_words))
    return OutlinePage(number=number, lines=lines_out, curves=200)


def _written_text_page(words: list[str], number: int = 1) -> Page:
    """Build a non-table written page (e.g. contents or preliminary report) holding `words`."""
    line_words = [
        Word(w, 40.0 + 60.0 * i, 40.0 + 60.0 * i + 4.0 * len(w), 700.0, 708.0)
        for i, w in enumerate(words)
    ]
    return Page(number=number, lines=[Line(line_words)])


def _box_curve(x0: float, y0: float, x1: float, y1: float) -> LTCurve:
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return LTCurve(0.0, pts, stroke=False, fill=True, non_stroking_color=0.0)


def _triangle_curve(x0: float, y0: float, x1: float, y1: float) -> LTCurve:
    pts = [(x0, y0), (x1, y0), ((x0 + x1) / 2.0, y1), (x0, y0)]
    return LTCurve(0.0, pts, stroke=False, fill=True, non_stroking_color=0.0)


def test_is_dark_fill_filters_shading_and_accepts_ink() -> None:
    assert _is_dark_fill(None)  # pdfminer defaults black fill to None
    assert _is_dark_fill(0.0)
    assert _is_dark_fill(0.2)
    assert _is_dark_fill((0.0, 0.0, 0.0))
    assert _is_dark_fill((0.1, 0.1, 0.1))
    assert _is_dark_fill((0.0, 0.0, 0.0, 1.0))  # CMYK black
    assert not _is_dark_fill(1.0)
    assert not _is_dark_fill(0.85)  # table row shading
    assert not _is_dark_fill((0.9, 0.9, 0.9))
    assert not _is_dark_fill((0.0, 0.0, 0.0, 0.1))  # CMYK light grey


def test_compute_shape_is_scale_invariant() -> None:
    small = _compute_shape([_triangle_curve(10.0, 20.0, 15.0, 26.0)], ascender=6.0, baseline=20.0)
    large = _compute_shape(
        [_triangle_curve(100.0, 200.0, 110.0, 212.0)], ascender=12.0, baseline=200.0
    )

    assert _shape_distance(small, large, {}) == pytest.approx(0.0, abs=1e-6)


def test_tall_narrow_bars_separate_by_relative_height() -> None:
    # Mimics sans-serif capital I (~0.93 ascender) vs lowercase l (1.00 ascender)
    bar_i = _compute_shape([_box_curve(0.0, 0.0, 0.8, 5.58)], ascender=6.0, baseline=0.0)
    bar_l = _compute_shape([_box_curve(0.0, 0.0, 0.8, 6.00)], ascender=6.0, baseline=0.0)

    assert bar_i.mask == bar_l.mask
    assert _shape_distance(bar_i, bar_l, {}) > 0.05


def test_cluster_samples_drops_conflicting_shapes() -> None:
    box = _compute_shape([_box_curve(0.0, 0.0, 4.0, 6.0)], ascender=6.0, baseline=0.0)
    tri = _compute_shape([_triangle_curve(0.0, 0.0, 4.0, 6.0)], ascender=6.0, baseline=0.0)

    alphabet = _cluster_samples([(box, "A"), (box, "B"), (tri, "C")], {})

    assert alphabet.lookup(tri) == "C"
    assert alphabet.lookup(box) is None
    assert ("A", "B") in alphabet.dropped


def test_alphabet_refuses_unknown_or_ambiguous_shapes() -> None:
    box = _compute_shape([_box_curve(0.0, 0.0, 4.0, 6.0)], ascender=6.0, baseline=0.0)
    tri = _compute_shape([_triangle_curve(0.0, 0.0, 4.0, 6.0)], ascender=6.0, baseline=0.0)
    alphabet = Alphabet(entries=[(box, "A")])

    assert alphabet.lookup(box) == "A"
    assert alphabet.lookup(tri) is None

    # Two distinct prototypes equidistant around a probe shape at > AMBIGUITY_FLOOR -> None
    bar = _compute_shape([_box_curve(0.0, 0.0, 0.8, 5.80)], ascender=6.0, baseline=0.0)
    bar_low = Shape(
        contours=bar.contours,
        w_norm=bar.w_norm,
        h_norm=bar.h_norm,
        h_rel=bar.h_rel - 0.025,
        y0_rel=bar.y0_rel,
        sub_centres=bar.sub_centres,
        mask=bar.mask,
        pixels=bar.pixels,
        fill_ratio=bar.fill_ratio,
    )
    bar_high = Shape(
        contours=bar.contours,
        w_norm=bar.w_norm,
        h_norm=bar.h_norm,
        h_rel=bar.h_rel + 0.025,
        y0_rel=bar.y0_rel,
        sub_centres=bar.sub_centres,
        mask=bar.mask,
        pixels=bar.pixels,
        fill_ratio=bar.fill_ratio,
    )
    ambiguous = Alphabet(entries=[(bar_low, "X"), (bar_high, "Y")])
    assert ambiguous.lookup(bar) is None
    assert UNKNOWN == "\ufffd"


def test_alphabet_refuses_near_tie_even_at_small_distance() -> None:
    # Two distinct characters kept apart during clustering (~0.026 apart) with a
    # probe sitting almost midway (~0.013 from each): lookup must refuse instead
    # of picking the marginally closer character.
    bar_i = _compute_shape([_box_curve(0.0, 0.0, 0.8, 5.76)], ascender=6.0, baseline=0.0)
    bar_l = _compute_shape([_box_curve(0.0, 0.0, 0.8, 5.89)], ascender=6.0, baseline=0.0)
    probe = _compute_shape([_box_curve(0.0, 0.0, 0.8, 5.824)], ascender=6.0, baseline=0.0)
    alphabet = Alphabet(entries=[(bar_i, "I"), (bar_l, "l")])

    d_i = _shape_distance(probe, bar_i, {})
    d_l = _shape_distance(probe, bar_l, {})
    assert d_i < 0.02
    assert d_l < 0.02
    assert abs(d_i - d_l) < 0.004
    assert alphabet.lookup(probe) is None


def test_text_layer_word_matching_learns_missing_shape_and_decodes_other_words() -> None:
    """A unique text-layer word on a non-table written page teaches an unknown shape."""
    # 'W' is not in the model header alphabet; 'Westen' is in the document's text layer,
    # while 'Wasser' only appears on the outlined page and must decode via the learned 'W'.
    written = _written_text_page(["Inhaltsverzeichnis", "Westen"])
    outlined = _outline_form_page(["Westen", "Wasser"])

    alphabet = learn_alphabet([written], [outlined])
    decoded = decode_outline_page(outlined, alphabet)

    assert decoded is not None
    word_lines, unknown = decoded
    assert unknown == 0
    assert [w[0] for w in word_lines[0]] == ["Westen", "Wasser"]


def test_text_layer_word_matching_refuses_ambiguous_candidates() -> None:
    """Two matching text-layer words leave the unknown shape unlearned."""
    written = _written_text_page(["Westen", "Testen"])
    outlined = _outline_form_page(["Westen"])

    alphabet = learn_alphabet([written], [outlined])
    decoded = decode_outline_page(outlined, alphabet)

    assert decoded is not None
    word_lines, unknown = decoded
    assert unknown == 1
    assert [w[0] for w in word_lines[0]] == [f"{UNKNOWN}esten"]


def test_text_layer_word_matching_drops_conflicting_shape_and_reports_it() -> None:
    """A shape that would receive two characters from text-layer words is dropped and reported."""
    written = _written_text_page(["Westen", "Jagen"])
    # Draw 'W' and 'J' with the exact same shape.
    outlined = _outline_form_page(["Westen", "Jagen"], overrides={"W": "J"})

    alphabet = learn_alphabet([written], [outlined])
    decoded = decode_outline_page(outlined, alphabet)

    assert ("J", "W") in alphabet.dropped
    assert decoded is not None
    word_lines, unknown = decoded
    assert unknown == 2
    assert [w[0] for w in word_lines[0]] == [f"{UNKNOWN}esten", f"{UNKNOWN}agen"]


def test_text_layer_word_matching_ignores_numeric_tokens() -> None:
    """Unknown shapes inside digit-bearing tokens are never learned from numbers in the text."""
    written = _written_text_page(["152"])
    outlined = _outline_form_page(["1Q2"])

    alphabet = learn_alphabet([written], [outlined])
    decoded = decode_outline_page(outlined, alphabet)

    assert decoded is not None
    word_lines, unknown = decoded
    assert unknown == 1
    assert [w[0] for w in word_lines[0]] == [f"1{UNKNOWN}2"]


def test_text_layer_word_matching_refuses_incompatible_shape_for_known_char() -> None:
    """An unknown glyph never steals an already-known character with an incompatible shape."""
    # 'A' is already known from 'Ansatz'; 'W' is unknown and structurally unlike 'A'.
    # Even if 'Astern' is the sole '_stern' word in the text layer, 'Wstern' must not learn W -> A.
    written = _written_text_page(["Astern"])
    outlined = _outline_form_page(["Wstern"])

    alphabet = learn_alphabet([written], [outlined])
    decoded = decode_outline_page(outlined, alphabet)

    assert decoded is not None
    word_lines, unknown = decoded
    assert unknown == 1
    assert [w[0] for w in word_lines[0]] == [f"{UNKNOWN}stern"]
