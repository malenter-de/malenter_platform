"""Read outlined PDF pages from their filled vector curves without OCR.

Some budget PDFs print partial plans as vector drawings: every character is one
or more filled, unstroked Bézier curves or small rectangles (a character with a
counter such as `0`, `6`, `8` or `9` splits into outer and inner contours; `i`,
`ä`, `ö`, `ü` and `=` split vertically), and the page carries no usable text
layer.

This module turns such pages back into lines of positioned words so the rest of
the reader parses and checks them unchanged:

1. Filled dark curves and glyph-sized rectangles (excluding table borders) are
   grouped into characters by horizontal overlap and vertical proximity, then
   into lines and words by geometry.
2. Each character gets a scale-invariant shape descriptor (a 16x16 even-odd
   scanline raster plus relative height, baseline offset, aspect ratio, fill
   ratio and sub-contour centres), matched with a Euclidean Chamfer tolerance
   rather than exact coordinate equality.
3. The document's alphabet is learned fresh per document from known places of
   the model forms: the column-number line (`1` to `7` or `1` to `9`),
   sequential row numbers in column 2, the form's column headings, the account
   groups and row labels printed as text on the written pages of the same
   document, and finally any decoded word with unknown shapes that matches
   exactly one non-numeric word of the same document's text layer (its written
   pages: contents, preliminary report, form labels), letter for letter except
   at the unknown shapes. Only places where the count and order of shapes fit
   the known text contribute. Any shape assigned two different characters is
   dropped from the alphabet and reported; any shape not in the alphabet
   becomes U+FFFD, never guessed.
"""

from __future__ import annotations

import itertools
import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from pdfminer.layout import LTComponent, LTContainer, LTCurve, LTRect

UNKNOWN = "\ufffd"
GRID_SIZE = 16
CLUSTER_TOLERANCE = 0.025
DECODE_TOLERANCE = 0.036
AMBIGUITY_MARGIN = 0.004
KNOWN_VARIANT_CHAMFER = 0.06
MAX_TEXT_LAYER_PASSES = 5

# Standard four-column supplementary headings from the state model form, used as
# fallback known places when a document has no written pages of its own.
MODEL_FOUR_COLUMN_HEADERS: dict[tuple[int, ...], tuple[str, ...]] = {
    (10, 6, 4, 7, 5, 12): ("bisheriger", "Ansatz", "mehr", "weniger", "neuer", "Gesamtansatz"),
    (8, 3, 13): ("Ertrags-", "und", "Aufwandsarten"),
    (4, 3, 16): ("Ein-", "und", "Auszahlungsarten"),
}

_AMOUNT_RE = re.compile(r"^-?\d{1,3}(\.\d{3})*$")
_GROUP_RE = re.compile(r"^\d{2,4},?$")


class _WordLike(Protocol):
    @property
    def text(self) -> str: ...
    @property
    def x0(self) -> float: ...
    @property
    def x1(self) -> float: ...
    @property
    def y0(self) -> float: ...
    @property
    def y1(self) -> float: ...
    @property
    def centre(self) -> float: ...


class _LineLike(Protocol):
    @property
    def words(self) -> Sequence[_WordLike]: ...
    @property
    def text(self) -> str: ...


class _PageLike(Protocol):
    @property
    def lines(self) -> Sequence[_LineLike]: ...


@dataclass(frozen=True)
class Shape:
    """Scale-invariant geometric descriptor of one drawn glyph."""

    contours: int
    w_norm: float
    h_norm: float
    h_rel: float
    y0_rel: float
    sub_centres: tuple[tuple[float, float], ...]
    mask: int
    pixels: tuple[int, ...]
    fill_ratio: float


@dataclass(frozen=True)
class OutlineGlyph:
    """One grouped drawn character with its page bounding box and shape."""

    x0: float
    x1: float
    y0: float
    y1: float
    shape: Shape


@dataclass(frozen=True)
class OutlineLine:
    """One horizontal line of drawn words on an outlined page."""

    ascender: float
    baseline: float
    words: list[list[OutlineGlyph]]


@dataclass(frozen=True)
class OutlinePage:
    """Geometric words extracted from one outlined page before decoding."""

    number: int
    lines: list[OutlineLine]
    curves: int


def _is_dark_fill(color: object) -> bool:
    """Return whether a pdfminer non-stroking color is dark ink (not white/gray shading)."""
    if color is None:
        return True
    if isinstance(color, int | float):
        return float(color) < 0.4
    if isinstance(color, tuple | list):
        if len(color) == 1:
            return float(color[0]) < 0.4
        if len(color) == 3:
            return max(float(c) for c in color) < 0.4
        if len(color) == 4:
            return float(color[3]) > 0.6
    return False


def _walk(component: LTComponent) -> list[LTCurve]:
    """Collect every filled, unstroked, dark curve/rect in a layout tree."""
    result: list[LTCurve] = []
    stack: list[LTComponent] = [component]
    while stack:
        current = stack.pop()
        if isinstance(current, LTCurve):
            if current.fill and not current.stroke and _is_dark_fill(current.non_stroking_color):
                result.append(current)
        elif isinstance(current, LTContainer):
            stack.extend(current)
    return result


def _glyph_parts(layout: LTComponent) -> list[LTCurve]:
    """Return filled glyph components from a page layout, excluding table rules."""
    raw: list[LTCurve] = []
    h_rules: list[LTRect] = []
    all_thin_v: list[LTRect] = []
    for item in _walk(layout):
        if type(item) is LTRect:
            if item.width > 20.0 and item.height <= 3.0:
                h_rules.append(item)
            if item.width <= 2.5 and item.height >= 4.0:
                all_thin_v.append(item)
            if item.width > 12.0 or item.height > 12.0:
                continue
        raw.append(item)

    rule_ids: set[int] = set()
    for rect in all_thin_v:
        for hrule in h_rules:
            if hrule.x0 - 2.0 <= rect.x0 <= hrule.x1 + 2.0 and (
                abs(rect.y0 - hrule.y0) <= 1.5
                or abs(rect.y0 - hrule.y1) <= 1.5
                or abs(rect.y1 - hrule.y0) <= 1.5
                or abs(rect.y1 - hrule.y1) <= 1.5
            ):
                rule_ids.add(id(rect))
                break
    by_x: dict[int, list[LTRect]] = defaultdict(list)
    for rect in all_thin_v:
        by_x[round(rect.x0 * 2)].append(rect)
    for column in by_x.values():
        if len(column) >= 3 and sum(r.height for r in column) > 30.0:
            for rect in column:
                if rect.height > 7.5:
                    rule_ids.add(id(rect))
    return [item for item in raw if id(item) not in rule_ids]


def _point(value: object) -> tuple[float, float] | None:
    """Narrow a pdfminer path coordinate pair to `(float, float)`."""
    if isinstance(value, tuple) and len(value) == 2:
        return (float(value[0]), float(value[1]))
    return None


def _sample_curve(curve: LTCurve, n_per_seg: int = 2) -> list[tuple[float, float]]:
    """Sample a closed polyline along a pdfminer curve's original path."""
    path = curve.original_path
    if not path:
        return [(float(px), float(py)) for px, py in curve.pts]
    pts: list[tuple[float, float]] = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    for item in path:
        op = item[0]
        if op == "m" and len(item) >= 2:
            pt = _point(item[1])
            if pt is not None:
                cur = pt
                start = pt
                pts.append(pt)
        elif op == "l" and len(item) >= 2:
            pt = _point(item[1])
            if pt is not None:
                pts.append(pt)
                cur = pt
        elif op == "c" and len(item) >= 4:
            p1, p2, p3 = _point(item[1]), _point(item[2]), _point(item[3])
            if p1 is not None and p2 is not None and p3 is not None:
                p0 = cur
                for step in range(1, n_per_seg + 1):
                    t = step / n_per_seg
                    mt = 1.0 - t
                    mt2 = mt * mt
                    t2 = t * t
                    pts.append(
                        (
                            mt2 * mt * p0[0]
                            + 3.0 * mt2 * t * p1[0]
                            + 3.0 * mt * t2 * p2[0]
                            + t2 * t * p3[0],
                            mt2 * mt * p0[1]
                            + 3.0 * mt2 * t * p1[1]
                            + 3.0 * mt * t2 * p2[1]
                            + t2 * t * p3[1],
                        )
                    )
                cur = p3
        elif op in ("v", "y") and len(item) >= 3:
            a, b = _point(item[1]), _point(item[2])
            if a is not None and b is not None:
                p0 = cur
                p1, p2, p3 = (cur, a, b) if op == "v" else (a, b, b)
                for step in range(1, n_per_seg + 1):
                    t = step / n_per_seg
                    mt = 1.0 - t
                    mt2 = mt * mt
                    t2 = t * t
                    pts.append(
                        (
                            mt2 * mt * p0[0]
                            + 3.0 * mt2 * t * p1[0]
                            + 3.0 * mt * t2 * p2[0]
                            + t2 * t * p3[0],
                            mt2 * mt * p0[1]
                            + 3.0 * mt2 * t * p1[1]
                            + 3.0 * mt * t2 * p2[1]
                            + t2 * t * p3[1],
                        )
                    )
                cur = p3
        elif op == "h":
            if cur != start:
                pts.append(start)
            cur = start
    return pts


def _group_glyph_components(parts: list[LTCurve]) -> list[list[LTCurve]]:
    """Group overlapping or vertically stacked contours (counters, dots, `=`) into glyphs."""
    ordered = sorted(parts, key=lambda p: p.x0)
    parent = list(range(len(ordered)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, left in enumerate(ordered):
        for j in range(i + 1, len(ordered)):
            right = ordered[j]
            if right.x0 > left.x1 + 0.05:
                break
            overlap = min(left.x1, right.x1) - max(left.x0, right.x0)
            min_w = min(left.width, right.width)
            if min_w <= 0 or overlap < 0.4 * min_w:
                continue
            y_gap = max(0.0, max(left.y0, right.y0) - min(left.y1, right.y1))
            if y_gap <= 1.35 and (y_gap == 0.0 or min(left.height, right.height) <= 2.2):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj

    grouped: dict[int, list[LTCurve]] = defaultdict(list)
    for i, part in enumerate(ordered):
        grouped[find(i)].append(part)
    return list(grouped.values())


def _compute_shape(comps: list[LTCurve], ascender: float, baseline: float) -> Shape:
    """Build a scale-invariant shape descriptor from a glyph's contours."""
    x0 = min(c.x0 for c in comps)
    x1 = max(c.x1 for c in comps)
    y0 = min(c.y0 for c in comps)
    y1 = max(c.y1 for c in comps)
    gw = x1 - x0
    gh = y1 - y0
    scale = max(gw, gh, 1e-6)
    ox = (scale - gw) / 2.0
    oy = (scale - gh) / 2.0
    edges: list[tuple[float, float, float, float]] = []
    sub_boxes: list[tuple[float, float, float]] = []
    for comp in comps:
        pts = _sample_curve(comp, n_per_seg=2)
        if len(pts) < 2:
            continue
        if pts[0] != pts[-1]:
            pts = [*pts, pts[0]]
        npts = [
            ((px - x0 + ox) / scale * GRID_SIZE, (py - y0 + oy) / scale * GRID_SIZE)
            for px, py in pts
        ]
        for (ax, ay), (bx, by) in itertools.pairwise(npts):
            if ay != by:
                edges.append((ax, ay, bx, by) if ay < by else (bx, by, ax, ay))
        sub_boxes.append(
            (
                (comp.width * comp.height) / (scale * scale),
                ((comp.x0 + comp.x1) / 2.0 - x0) / scale,
                ((comp.y0 + comp.y1) / 2.0 - y0) / scale,
            )
        )
    sub_boxes.sort(key=lambda t: (-round(t[0], 1), round(t[2], 1), round(t[1], 1)))

    mask = 0
    for row in range(GRID_SIZE):
        yc = row + 0.5
        xs = [ax + (yc - ay) * (bx - ax) / (by - ay) for ax, ay, bx, by in edges if ay <= yc < by]
        xs.sort()
        row_base = row * GRID_SIZE
        for k in range(0, len(xs) - 1, 2):
            x_start, x_end = xs[k], xs[k + 1]
            c0 = max(0, math.floor(x_start))
            c1 = min(GRID_SIZE, math.ceil(x_end))
            for col in range(c0, c1):
                if x_start <= col + 0.5 <= x_end:
                    mask ^= 1 << (row_base + col)
    pixels = tuple(i for i in range(GRID_SIZE * GRID_SIZE) if (mask >> i) & 1)
    w_norm = gw / scale
    h_norm = gh / scale
    fill_ratio = min(
        1.0, len(pixels) / (max(1.0, w_norm * GRID_SIZE) * max(1.0, h_norm * GRID_SIZE))
    )
    return Shape(
        contours=len(comps),
        w_norm=w_norm,
        h_norm=h_norm,
        h_rel=gh / ascender,
        y0_rel=(y0 - baseline) / ascender,
        sub_centres=tuple((cx, cy) for _, cx, cy in sub_boxes),
        mask=mask,
        pixels=pixels,
        fill_ratio=fill_ratio,
    )


def extract_outline_page(number: int, layout: LTComponent, curves: int) -> OutlinePage:
    """Group a page's filled curves into lines of positioned drawn words."""
    parts = _glyph_parts(layout)
    if not parts:
        return OutlinePage(number=number, lines=[], curves=curves)
    raw_groups = _group_glyph_components(parts)
    boxes = [
        (
            min(c.x0 for c in comps),
            max(c.x1 for c in comps),
            min(c.y0 for c in comps),
            max(c.y1 for c in comps),
            comps,
        )
        for comps in raw_groups
    ]
    # Insert taller glyphs first so tiny dots and punctuation attach to their line.
    clusters: list[list[tuple[float, float, float, float, list[LTCurve]]]] = []
    for box in sorted(boxes, key=lambda b: (-round(b[3] - b[2], 1), -(b[2] + b[3]) / 2.0)):
        gyc = (box[2] + box[3]) / 2.0
        best_idx: int | None = None
        best_dist = math.inf
        for idx, cluster in enumerate(clusters):
            max_h = max(item[3] - item[2] for item in cluster)
            tall = [item for item in cluster if (item[3] - item[2]) >= 0.55 * max_h]
            ly0 = min(item[2] for item in tall)
            ly1 = max(item[3] for item in tall)
            if ly0 - 0.15 * max_h <= gyc <= ly1 + 0.15 * max_h:
                dist = abs(gyc - (ly0 + ly1) / 2.0)
                if dist < best_dist:
                    best_dist = dist
                    best_idx = idx
        if best_idx is not None:
            clusters[best_idx].append(box)
        else:
            clusters.append([box])

    clusters.sort(key=lambda cl: -sum(item[2] + item[3] for item in cl) / (2.0 * len(cl)))

    outline_lines: list[OutlineLine] = []
    for cluster in clusters:
        cluster.sort(key=lambda item: item[0])
        y0s = sorted(item[2] for item in cluster)
        baseline = y0s[len(y0s) // 2]
        best_count = 0
        for candidate in y0s:
            count = sum(1 for v in y0s if abs(v - candidate) <= 0.2)
            if count > best_count:
                best_count = count
                baseline = candidate
        non_desc = [
            max(
                (c.y1 for c in item[4] if (c.y1 - c.y0) >= 0.4 * (item[3] - item[2])),
                default=item[3],
            )
            - item[2]
            for item in cluster
            if item[2] >= baseline - 0.25 and item[3] - item[2] > 1.0
        ]
        heights = (
            sorted(non_desc)
            if non_desc
            else sorted(item[3] - item[2] for item in cluster if item[3] - item[2] > 1.0)
        )
        ascender = heights[-1] if heights else max(item[3] - item[2] for item in cluster)
        ascender = max(ascender, 1e-6)
        glyphs = [
            OutlineGlyph(x0, x1, y0, y1, _compute_shape(comps, ascender, baseline))
            for x0, x1, y0, y1, comps in cluster
        ]
        words: list[list[OutlineGlyph]] = [[glyphs[0]]]
        for glyph in glyphs[1:]:
            if glyph.x0 - words[-1][-1].x1 > 0.32 * ascender:
                words.append([glyph])
            else:
                words[-1].append(glyph)
        outline_lines.append(OutlineLine(ascender=ascender, baseline=baseline, words=words))
    return OutlinePage(number=number, lines=outline_lines, curves=curves)


def _distance_transform(pixels: tuple[int, ...]) -> tuple[int, ...]:
    """Compute exact squared Euclidean distance transform on a GRID_SIZE x GRID_SIZE bitmap."""
    inf = 10_000
    pset = set(pixels)
    horiz = [0 if i in pset else inf for i in range(GRID_SIZE * GRID_SIZE)]
    for row in range(GRID_SIZE):
        base = row * GRID_SIZE
        for col in range(1, GRID_SIZE):
            if horiz[base + col - 1] + 1 < horiz[base + col]:
                horiz[base + col] = horiz[base + col - 1] + 1
        for col in range(GRID_SIZE - 2, -1, -1):
            if horiz[base + col + 1] + 1 < horiz[base + col]:
                horiz[base + col] = horiz[base + col + 1] + 1
    horiz_sq = [v * v if v < inf else inf for v in horiz]
    out = [inf] * (GRID_SIZE * GRID_SIZE)
    for col in range(GRID_SIZE):
        column = [horiz_sq[row * GRID_SIZE + col] for row in range(GRID_SIZE)]
        for row in range(GRID_SIZE):
            best = inf
            for other in range(GRID_SIZE):
                val = column[other] + (row - other) * (row - other)
                if val < best:
                    best = val
            out[row * GRID_SIZE + col] = best
    return tuple(out)


def _chamfer_distance(a: Shape, b: Shape, dt_cache: dict[int, tuple[int, ...]]) -> float:
    """Return symmetric bitmap Chamfer distance between two shapes (99.0 when empty)."""
    if a.mask == b.mask:
        return 0.0
    if not a.pixels or not b.pixels:
        return 99.0
    dt_a = dt_cache.get(a.mask)
    if dt_a is None:
        dt_a = _distance_transform(a.pixels)
        dt_cache[a.mask] = dt_a
    dt_b = dt_cache.get(b.mask)
    if dt_b is None:
        dt_b = _distance_transform(b.pixels)
        dt_cache[b.mask] = dt_b
    d_ab = sum(dt_b[i] for i in a.pixels) / len(a.pixels)
    d_ba = sum(dt_a[i] for i in b.pixels) / len(b.pixels)
    return math.sqrt(0.5 * (d_ab + d_ba)) / GRID_SIZE


def _compatible_with_known(
    shape: Shape,
    refs: Sequence[Shape],
    dt_cache: dict[int, tuple[int, ...]],
) -> bool:
    """Return whether `shape` is a plausible style/scale variant of an already-known character."""
    for ref in refs:
        if shape.contours != ref.contours:
            continue
        if abs(shape.h_rel - ref.h_rel) > 0.16 or abs(shape.y0_rel - ref.y0_rel) > 0.16:
            continue
        if _chamfer_distance(shape, ref, dt_cache) <= KNOWN_VARIANT_CHAMFER:
            return True
    return False


def _shape_distance(a: Shape, b: Shape, dt_cache: dict[int, tuple[int, ...]]) -> float:
    """Return geometric distance between two shapes (99.0 when structurally incompatible)."""
    if a.contours != b.contours:
        return 99.0
    if abs(a.h_rel - b.h_rel) > 0.16 or abs(a.y0_rel - b.y0_rel) > 0.16:
        return 99.0
    if abs(a.w_norm - b.w_norm) > 0.24 or abs(a.h_norm - b.h_norm) > 0.24:
        return 99.0
    fr_diff = abs(a.fill_ratio - b.fill_ratio)
    if fr_diff > 0.30:
        return 99.0
    max_sub = 0.0
    for (ax, ay), (bx, by) in zip(a.sub_centres, b.sub_centres, strict=True):
        sd = math.hypot(ax - bx, ay - by)
        if sd > max_sub:
            max_sub = sd
    if max_sub > 0.15:
        return 99.0
    tall_bar = (
        a.contours == 1 and a.h_rel > 0.7 and b.h_rel > 0.7 and a.w_norm < 0.3 and b.w_norm < 0.3
    )
    if a.mask == b.mask:
        # Separate identical-mask single-contour tall thin bars (`I` vs `l`) by
        # relative height while tolerating line-scale variation on `i` and dots.
        weight = 1.2 if tall_bar else 0.15
        return abs(a.h_rel - b.h_rel) * weight
    chamfer = _chamfer_distance(a, b, dt_cache)
    if chamfer >= 99.0:
        return 99.0
    h_pen = abs(a.h_rel - b.h_rel) * (1.2 if tall_bar else 0.15)
    return max(chamfer, 0.2 * max_sub, 0.08 * fr_diff, h_pen)


def _bucket(shape: Shape) -> tuple[int, int, int]:
    """Coarse spatial hash bucket for fast nearest-shape lookup."""
    return (shape.contours, round(shape.h_rel * 4), round(shape.y0_rel * 4))


def _exact_key(shape: Shape) -> tuple[int, int, int, int]:
    """Deduplication key for identical rasterized shapes at the same height/baseline."""
    return (shape.contours, shape.mask, round(shape.h_rel * 50), round(shape.y0_rel * 10))


@dataclass
class Alphabet:
    """Shape-to-character mapping learned for one document."""

    entries: list[tuple[Shape, str]] = field(default_factory=list)
    dropped: list[tuple[str, ...]] = field(default_factory=list)
    _buckets: dict[tuple[int, int, int], list[int]] = field(default_factory=dict, repr=False)
    _dt_cache: dict[int, tuple[int, ...]] = field(default_factory=dict, repr=False)
    _decode_cache: dict[tuple[int, int, int, int], str | None] = field(
        default_factory=dict, repr=False
    )

    def __post_init__(self) -> None:
        buckets: dict[tuple[int, int, int], list[int]] = defaultdict(list)
        for index, (shape, _) in enumerate(self.entries):
            buckets[_bucket(shape)].append(index)
        self._buckets = dict(buckets)

    @property
    def size(self) -> int:
        """Number of clean shape templates in the alphabet."""
        return len(self.entries)

    @property
    def characters(self) -> set[str]:
        """Distinct characters covered by the alphabet."""
        return {ch for _, ch in self.entries}

    def lookup(
        self,
        shape: Shape,
        *,
        tolerance: float = DECODE_TOLERANCE,
        use_cache: bool = True,
    ) -> str | None:
        """Return the matching character for `shape`, or None when unknown or ambiguous."""
        cache_key = _exact_key(shape)
        if use_cache and cache_key in self._decode_cache:
            return self._decode_cache[cache_key]
        bucket = _bucket(shape)
        best_char: str | None = None
        best_dist = tolerance
        second_dist = 99.0
        for db1 in (-1, 0, 1):
            for db2 in (-1, 0, 1):
                for idx in self._buckets.get((bucket[0], bucket[1] + db1, bucket[2] + db2), ()):
                    ref_shape, ref_char = self.entries[idx]
                    dist = _shape_distance(shape, ref_shape, self._dt_cache)
                    if dist < best_dist:
                        if best_char is not None and best_char != ref_char:
                            second_dist = min(second_dist, best_dist)
                        best_dist = dist
                        best_char = ref_char
                    elif ref_char != best_char and dist < second_dist:
                        second_dist = dist
        if best_char is None or second_dist < best_dist + AMBIGUITY_MARGIN:
            result: str | None = None
        else:
            result = best_char
        if use_cache:
            self._decode_cache[cache_key] = result
        return result


def _cluster_samples(
    samples: Sequence[tuple[Shape, str]],
    dt_cache: dict[int, tuple[int, ...]],
) -> Alphabet:
    """Cluster labelled shapes; drop any cluster assigned two different characters."""
    votes_by_key: dict[tuple[int, int, int, int], Counter[str]] = defaultdict(Counter)
    rep_by_key: dict[tuple[int, int, int, int], Shape] = {}
    for shape, char in samples:
        key = _exact_key(shape)
        votes_by_key[key][char] += 1
        if key not in rep_by_key:
            rep_by_key[key] = shape

    clusters: list[tuple[Shape, Counter[str]]] = []
    buckets: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for key, votes in votes_by_key.items():
        shape = rep_by_key[key]
        bucket = _bucket(shape)
        best_ci: int | None = None
        best_dist = CLUSTER_TOLERANCE
        for db1 in (-1, 0, 1):
            for db2 in (-1, 0, 1):
                for ci in buckets.get((bucket[0], bucket[1] + db1, bucket[2] + db2), ()):
                    dist = _shape_distance(shape, clusters[ci][0], dt_cache)
                    if dist < best_dist:
                        best_dist = dist
                        best_ci = ci
        if best_ci is not None:
            clusters[best_ci][1].update(votes)
        else:
            ci = len(clusters)
            clusters.append((shape, Counter(votes)))
            buckets[bucket].append(ci)

    entries: list[tuple[Shape, str]] = []
    dropped: list[tuple[str, ...]] = []
    for shape, counts in clusters:
        if len(counts) == 1:
            entries.append((shape, next(iter(counts))))
        else:
            dropped.append(tuple(sorted(counts)))
    return Alphabet(entries=entries, dropped=dropped, _dt_cache=dt_cache)


def find_column_line(page: OutlinePage) -> tuple[int, list[float]] | None:
    """Return `(line_index, column_centres)` for a 7- or 9-column form table, or None."""
    for idx, line in enumerate(page.lines):
        if len(line.words) in (7, 9) and all(len(word) == 1 for word in line.words):
            centres = [(word[0].x0 + word[0].x1) / 2.0 for word in line.words]
            if not all(centres[k] < centres[k + 1] for k in range(len(centres) - 1)):
                continue
            spacings = [centres[k + 1] - centres[k] for k in range(3, len(centres) - 1)]
            if spacings and spacings[0] > 30.0 and max(spacings) - min(spacings) < 3.0:
                return idx, centres
    return None


@dataclass
class _WrittenReference:
    """Model-form row labels, account groups and headings read from written pages."""

    headers: dict[tuple[int, ...], tuple[str, ...]] = field(default_factory=dict)
    rows_by_number: dict[int, tuple[str | None, list[str]]] = field(default_factory=dict)
    rows_by_group: dict[str, list[str]] = field(default_factory=dict)
    extra_lines: dict[tuple[int, ...], tuple[str, ...]] = field(default_factory=dict)


def _extract_written_references(written_pages: Sequence[_PageLike]) -> dict[str, _WrittenReference]:
    """Build per-statement model-form references from the document's written pages."""
    refs: dict[str, _WrittenReference] = {}
    group_candidates: dict[str, dict[str, list[list[str]]]] = defaultdict(lambda: defaultdict(list))
    extra_candidates: dict[str, dict[tuple[int, ...], set[tuple[str, ...]]]] = defaultdict(
        lambda: defaultdict(set)
    )

    for page in written_pages:
        # Identify statement from title line
        statement: str | None = None
        title_idx = 0
        for idx, line in enumerate(page.lines[:6]):
            text = line.text
            if text.startswith(("Ergebnisplan ", "Teilergebnisplan ")):
                statement = "result"
                title_idx = idx
                break
            if text.startswith(("Finanzplan ", "Teilfinanzplan ")):
                statement = "financial"
                title_idx = idx
                break
        if statement is None:
            continue
        # Find column-number line (`1 2 3 4 5 6 7` or `1..9`)
        col_idx: int | None = None
        col_centres: list[float] = []
        for idx, line in enumerate(page.lines):
            texts = [w.text for w in line.words]
            if len(texts) in (7, 9) and texts == [str(n) for n in range(1, len(texts) + 1)]:
                col_idx = idx
                col_centres = [w.centre for w in line.words]
                break
        if col_idx is None:
            continue

        ref = refs.setdefault(statement, _WrittenReference())
        grp_row_mid = (col_centres[0] + col_centres[1]) / 2.0
        row_edge = col_centres[1] + (col_centres[1] - col_centres[0]) / 2.0
        amt_left = col_centres[3] - (col_centres[4] - col_centres[3]) / 2.0

        for line in page.lines[title_idx + 1 : col_idx]:
            words = tuple(w.text for w in line.words)
            if words and not all(w.isdigit() for w in words):
                ref.headers[tuple(len(w) for w in words)] = words

        cur_row: int | None = None
        for line in page.lines[col_idx + 1 :]:
            left = [w for w in line.words if w.centre < amt_left]
            has_amt = any(w.centre >= amt_left and _AMOUNT_RE.match(w.text) for w in line.words)
            if not left:
                cur_row = None
                continue
            grp: str | None = None
            row_no: int | None = None
            col3: list[str] = []
            for word in left:
                if row_no is None and word.centre <= grp_row_mid and _GROUP_RE.match(word.text):
                    grp = word.text
                elif (
                    row_no is None
                    and word.text.isdigit()
                    and len(word.text) <= 2
                    and word.centre > grp_row_mid
                    and word.x1 <= row_edge
                ):
                    row_no = int(word.text)
                else:
                    col3.append(word.text)
            if row_no is not None:
                cur_row = row_no
                ref.rows_by_number[row_no] = (grp, list(col3))
                if grp is not None:
                    group_candidates[statement][grp.rstrip(",")].append(
                        ref.rows_by_number[row_no][1]
                    )
            elif (
                cur_row is not None
                and col3
                and not has_amt
                and not col3[0].startswith("Nachrichtlich")
            ):
                ref.rows_by_number[cur_row][1].extend(col3)
            else:
                cur_row = None
                if col3:
                    extra_candidates[statement][tuple(len(w) for w in col3)].add(tuple(col3))

    for statement, ref in refs.items():
        for grp, lists in group_candidates[statement].items():
            if len(lists) == 1:
                ref.rows_by_group[grp] = lists[0]
        for sig, vals in extra_candidates[statement].items():
            if len(vals) == 1:
                ref.extra_lines[sig] = next(iter(vals))
    return refs


def _word_fits(
    word_glyphs: Sequence[OutlineGlyph],
    text: str,
    stage1: Alphabet,
    stage1_by_char: dict[str, list[Shape]],
    dt_cache: dict[int, tuple[int, ...]],
) -> bool:
    """Return whether a candidate word is consistent with Stage-1's anchor alphabet."""
    if len(word_glyphs) != len(text):
        return False
    for glyph, char in zip(word_glyphs, text, strict=True):
        known = stage1.lookup(glyph.shape, tolerance=CLUSTER_TOLERANCE, use_cache=False)
        if known is not None and known != char:
            return False
        if char in stage1_by_char and (
            min(_shape_distance(glyph.shape, ref, dt_cache) for ref in stage1_by_char[char]) > 0.045
        ):
            return False
    return True


def _align_shifted_row_words(
    outline_words: Sequence[list[OutlineGlyph]],
    written_words: Sequence[str],
    stage1: Alphabet,
) -> list[tuple[list[OutlineGlyph], str]]:
    """Align matching words around numeric anchors when a row's wording is partially abbreviated."""
    pairs: list[tuple[list[OutlineGlyph], str]] = []
    # Find digit-only anchor tokens decoded by Stage 1 in outline_words that appear uniquely in both.
    out_anchors: dict[str, list[int]] = defaultdict(list)
    for i, wg in enumerate(outline_words):
        decoded = "".join(
            stage1.lookup(g.shape, tolerance=CLUSTER_TOLERANCE, use_cache=False) or "" for g in wg
        )
        if len(decoded) == len(wg) and decoded.isdigit():
            out_anchors[decoded].append(i)
    wr_anchors: dict[str, list[int]] = defaultdict(list)
    for j, txt in enumerate(written_words):
        if txt.isdigit():
            wr_anchors[txt].append(j)
    for token, out_pos in out_anchors.items():
        wr_pos = wr_anchors.get(token)
        if len(out_pos) != 1 or not wr_pos or len(wr_pos) != 1:
            continue
        oi, wi = out_pos[0], wr_pos[0]
        # Walk backwards and forwards from the anchor while word lengths match
        for step in (-1, 1):
            ko, kw = oi + step, wi + step
            while 0 <= ko < len(outline_words) and 0 <= kw < len(written_words):
                if len(outline_words[ko]) != len(written_words[kw]):
                    break
                if not any(ch.isdigit() for ch in written_words[kw]):
                    pairs.append((outline_words[ko], written_words[kw]))
                ko += step
                kw += step
    return pairs


def _extract_written_words(written_pages: Sequence[_PageLike]) -> dict[int, set[str]]:
    """Collect distinct non-numeric words from every written page, bucketed by length."""
    by_length: dict[int, set[str]] = defaultdict(set)
    for page in written_pages:
        for line in page.lines:
            for word in line.words:
                text = word.text
                if UNKNOWN not in text and not any(ch.isdigit() for ch in text):
                    by_length[len(text)].add(text)
    return by_length


def _learn_from_text_layer(
    all_samples: list[tuple[Shape, str]],
    table_pages: Sequence[OutlinePage],
    written_words: dict[int, set[str]],
    dt_cache: dict[int, tuple[int, ...]],
) -> Alphabet:
    """Extend the alphabet from outlined words matching exactly one word in the text layer."""
    alphabet = _cluster_samples(all_samples, dt_cache)
    if not written_words:
        return alphabet

    seen_stage3: set[tuple[tuple[int, int, int, int], str]] = set()
    for _ in range(MAX_TEXT_LAYER_PASSES):
        by_char: dict[str, list[Shape]] = defaultdict(list)
        for shape, ch in alphabet.entries:
            by_char[ch].append(shape)

        new_samples: list[tuple[Shape, str]] = []
        for page in table_pages:
            for line in page.lines:
                for word_glyphs in line.words:
                    candidates = written_words.get(len(word_glyphs))
                    if not candidates:
                        continue
                    decoded = [alphabet.lookup(glyph.shape) for glyph in word_glyphs]
                    if None not in decoded:
                        continue
                    known_count = sum(1 for ch in decoded if ch is not None)
                    unknown_count = len(decoded) - known_count
                    if known_count < 2 or known_count < unknown_count:
                        continue
                    if any(ch is not None and ch.isdigit() for ch in decoded):
                        continue
                    matches = [
                        cand
                        for cand in candidates
                        if all(dc is None or dc == cc for dc, cc in zip(decoded, cand, strict=True))
                    ]
                    if len(matches) != 1:
                        continue
                    cand = matches[0]
                    if any(
                        dc is None
                        and cc in by_char
                        and not _compatible_with_known(glyph.shape, by_char[cc], dt_cache)
                        for glyph, dc, cc in zip(word_glyphs, decoded, cand, strict=True)
                    ):
                        continue
                    for glyph, dc, cc in zip(word_glyphs, decoded, cand, strict=True):
                        if dc is None:
                            sample_key = (_exact_key(glyph.shape), cc)
                            if sample_key not in seen_stage3:
                                seen_stage3.add(sample_key)
                                new_samples.append((glyph.shape, cc))

        if not new_samples:
            break
        all_samples.extend(new_samples)
        alphabet = _cluster_samples(all_samples, dt_cache)
    return alphabet


def learn_alphabet(
    written_pages: Sequence[_PageLike],
    outline_pages: Sequence[OutlinePage],
) -> Alphabet:
    """Learn one document's shape alphabet from known places on its pages."""
    if not any(find_column_line(page) is not None for page in outline_pages):
        return Alphabet()
    refs = _extract_written_references(written_pages)
    dt_cache: dict[int, tuple[int, ...]] = {}
    stage1_samples: list[tuple[Shape, str]] = []
    # Per-page parsed structure saved for Stage 2
    page_blocks: list[
        tuple[
            OutlinePage,
            int,
            list[float],
            list[tuple[list[OutlineGlyph], list[OutlineGlyph] | None, list[list[OutlineGlyph]]]],
            list[list[list[OutlineGlyph]]],
            bool,
        ]
    ] = []

    def add_word(wg: Sequence[OutlineGlyph], text: str, target: list[tuple[Shape, str]]) -> None:
        if len(wg) == len(text):
            for glyph, ch in zip(wg, text, strict=True):
                target.append((glyph.shape, ch))

    for page in outline_pages:
        found = find_column_line(page)
        if found is None:
            continue
        col_idx, col_x = found
        # Anchor 1: column-number line (`1..7` or `1..9`)
        for number, word in enumerate(page.lines[col_idx].words, 1):
            add_word(word, str(number), stage1_samples)

        grp_row_mid = (col_x[0] + col_x[1]) / 2.0
        row_x_hi = col_x[1] + (col_x[1] - col_x[0]) / 2.0
        amt_x_lo = col_x[3] - (col_x[4] - col_x[3]) / 2.0

        # Group body lines into row blocks (row line + non-amount wrap lines) and extra lines
        row_blocks: list[
            tuple[list[OutlineGlyph], list[OutlineGlyph] | None, list[list[OutlineGlyph]]]
        ] = []
        extra_col3: list[list[list[OutlineGlyph]]] = []
        current_col3: list[list[OutlineGlyph]] | None = None
        for line in page.lines[col_idx + 1 :]:
            rws = [
                w
                for w in line.words
                if len(w) <= 2 and grp_row_mid < (w[0].x0 + w[-1].x1) / 2.0 and w[-1].x1 <= row_x_hi
            ]
            gws = [w for w in line.words if (w[0].x0 + w[-1].x1) / 2.0 <= grp_row_mid]
            col3 = [
                w
                for w in line.words
                if w[0].x0 > row_x_hi and (w[0].x0 + w[-1].x1) / 2.0 < amt_x_lo
            ]
            has_amt = any((w[0].x0 + w[-1].x1) / 2.0 >= amt_x_lo for w in line.words)
            if len(rws) == 1:
                current_col3 = list(col3)
                row_blocks.append((rws[0], gws[0] if len(gws) == 1 else None, current_col3))
            elif current_col3 is not None and col3 and not has_amt:
                current_col3.extend(col3)
            else:
                current_col3 = None
                if col3:
                    extra_col3.append(col3)

        # Anchor 2: sequential row numbers 1..N in column 2
        sequential = bool(
            row_blocks
            and len(row_blocks[0][0]) == 1
            and len(row_blocks) >= 15
            and all(len(block[0]) == len(str(row_no)) for row_no, block in enumerate(row_blocks, 1))
        )
        if sequential:
            for row_no, block in enumerate(row_blocks, 1):
                add_word(block[0], str(row_no), stage1_samples)

        # Anchor 3: column headings above column-number line
        header_sources: dict[tuple[int, ...], tuple[str, ...]] = dict(MODEL_FOUR_COLUMN_HEADERS)
        for ref in refs.values():
            header_sources.update(ref.headers)
        for idx in range(max(0, col_idx - 4), col_idx):
            words = page.lines[idx].words
            sig = tuple(len(w) for w in words)
            if sig in header_sources:
                for wg, txt in zip(words, header_sources[sig], strict=True):
                    add_word(wg, txt, stage1_samples)

        page_blocks.append((page, col_idx, col_x, row_blocks, extra_col3, sequential))

    if not stage1_samples:
        return Alphabet()

    stage1 = _cluster_samples(stage1_samples, dt_cache)
    stage1_by_char: dict[str, list[Shape]] = defaultdict(list)
    for shape, ch in stage1.entries:
        stage1_by_char[ch].append(shape)

    # Stage 2: learn row labels, account groups and memo labels from written references
    all_samples = list(stage1_samples)
    for _, _, _, row_blocks, extra_col3, sequential in page_blocks:
        if not refs:
            continue
        # Decode column-2 row numbers using Stage 1 (covers continuation pages too!)
        decoded_rows: list[
            tuple[int | None, list[OutlineGlyph] | None, list[list[OutlineGlyph]]]
        ] = []
        for seq_no, (rw, gw, col3) in enumerate(row_blocks, 1):
            rtext = "".join(
                stage1.lookup(g.shape, tolerance=CLUSTER_TOLERANCE, use_cache=False) or ""
                for g in rw
            )
            if len(rtext) == len(rw) and rtext.isdigit():
                rno: int | None = int(rtext)
            elif sequential:
                rno = seq_no
            else:
                rno = None
            decoded_rows.append((rno, gw, col3))

        # Match this page to the written statement whose row labels fit best
        best_ref: _WrittenReference | None = None
        best_hits = 0
        for ref in refs.values():
            hits = sum(
                1
                for rno, _, col3 in decoded_rows
                if rno is not None
                and rno in ref.rows_by_number
                and tuple(len(w) for w in col3) == tuple(len(t) for t in ref.rows_by_number[rno][1])
            )
            if hits > best_hits:
                best_hits = hits
                best_ref = ref
        if best_ref is None or best_hits < 2:
            continue

        for rno, gw, col3 in decoded_rows:
            matched_exact = False
            if rno is not None and rno in best_ref.rows_by_number:
                w_grp, w_col3 = best_ref.rows_by_number[rno]
                if tuple(len(w) for w in col3) == tuple(len(t) for t in w_col3):
                    matched_exact = True
                    if (
                        gw is not None
                        and w_grp is not None
                        and _word_fits(gw, w_grp, stage1, stage1_by_char, dt_cache)
                    ):
                        add_word(gw, w_grp, all_samples)
                    for wg, txt in zip(col3, w_col3, strict=True):
                        if any(ch.isdigit() for ch in txt):
                            continue
                        if _word_fits(wg, txt, stage1, stage1_by_char, dt_cache):
                            add_word(wg, txt, all_samples)
            if not matched_exact and gw is not None:
                # Try matching a shifted row (e.g. account group 59) by its decoded group
                gtext = "".join(
                    stage1.lookup(g.shape, tolerance=CLUSTER_TOLERANCE, use_cache=False) or ""
                    for g in gw
                ).rstrip(",")
                if gtext and gtext in best_ref.rows_by_group:
                    for wg, txt in _align_shifted_row_words(
                        col3, best_ref.rows_by_group[gtext], stage1
                    ):
                        if _word_fits(wg, txt, stage1, stage1_by_char, dt_cache):
                            add_word(wg, txt, all_samples)

        # Unique extra/memo lines (e.g. `= Nettoabschreibungsaufwand`)
        for col3 in extra_col3:
            sig = tuple(len(w) for w in col3)
            if sig in best_ref.extra_lines and sum(sig) >= 12:
                for wg, txt in zip(col3, best_ref.extra_lines[sig], strict=True):
                    if any(ch.isdigit() for ch in txt):
                        continue
                    if _word_fits(wg, txt, stage1, stage1_by_char, dt_cache):
                        add_word(wg, txt, all_samples)

    # Stage 3: learn remaining shapes from decoded words matching a unique text-layer word
    written_words = _extract_written_words(written_pages)
    table_pages = [block[0] for block in page_blocks]
    return _learn_from_text_layer(all_samples, table_pages, written_words, dt_cache)


def decode_outline_page(
    page: OutlinePage,
    alphabet: Alphabet,
) -> tuple[list[list[tuple[str, float, float, float, float]]], int] | None:
    """Decode an outlined form-table page into word tuples `(text, x0, x1, y0, y1)`.

    Returns None when the page has no form column-number line, so non-table
    outlined pages stay reported as outlined and unread.
    """
    if find_column_line(page) is None or alphabet.size == 0:
        return None
    unknown = 0
    decoded_lines: list[list[tuple[str, float, float, float, float]]] = []
    for line in page.lines:
        decoded_words: list[tuple[str, float, float, float, float]] = []
        for word in line.words:
            chars = []
            for glyph in word:
                ch = alphabet.lookup(glyph.shape)
                if ch is None:
                    unknown += 1
                    chars.append(UNKNOWN)
                else:
                    chars.append(ch)
            decoded_words.append(
                (
                    "".join(chars),
                    min(g.x0 for g in word),
                    max(g.x1 for g in word),
                    min(g.y0 for g in word),
                    max(g.y1 for g in word),
                )
            )
        if decoded_words:
            decoded_lines.append(decoded_words)
    return decoded_lines, unknown
