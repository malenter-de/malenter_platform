"""Unit tests for vector outline geometry, clustering, and alphabet lookup."""

from __future__ import annotations

import pytest
from pdfminer.layout import LTCurve

from budget_pdf.outlines import (
    UNKNOWN,
    Alphabet,
    Shape,
    _cluster_samples,
    _compute_shape,
    _is_dark_fill,
    _shape_distance,
)

pytestmark = pytest.mark.unit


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
