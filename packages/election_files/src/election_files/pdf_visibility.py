"""Data types, colour-space resolution, visibility rules, and line grouping for PDF tables."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from election_files.local_common import LocalReaderLimits, refusal


class CharLike(Protocol):
    """Minimal character geometry interface matching ``pdfminer.layout.LTChar``."""

    x0: float
    x1: float
    y0: float
    y1: float
    width: float
    height: float
    size: float

    def get_text(self) -> str: ...


_PDF_MAGIC = b"%PDF-"
ClipBox = tuple[float, float, float, float]
RgbColor = tuple[float, float, float]
# (ncs_name, ncs_sep, scs_name, scs_sep, ca_fill, CA_stroke)
GsMeta = tuple[str, str | None, str, str | None, float, float]
# (paint_order, x0, x1, y0, y1, fill_rgb_or_none, is_image)
FilledShape = tuple[int, float, float, float, float, RgbColor | None, bool]


@dataclass(frozen=True)
class PdfWord:
    """One contiguous word on a PDF page with exact bounding coordinates."""

    text: str
    x0: float
    x1: float
    y0: float
    y1: float


@dataclass(frozen=True)
class PdfLine:
    """One visual horizontal line of words on a PDF page."""

    page: int
    y0: float
    y1: float
    words: tuple[PdfWord, ...]

    @property
    def text(self) -> str:
        """Join all word texts on this line with single spaces."""
        return " ".join(w.text for w in self.words)


@dataclass(frozen=True)
class PdfShadedBand:
    """A wide filled horizontal rectangle (such as a zebra-shaded table row)."""

    x0: float
    x1: float
    y0: float
    y1: float


@dataclass(frozen=True)
class PdfPageGeometry:
    """Extracted visible geometry of a single PDF page."""

    page: int
    width: float
    height: float
    lines: tuple[PdfLine, ...]
    vlines: tuple[float, ...]
    shaded_bands: tuple[PdfShadedBand, ...]


@dataclass(frozen=True)
class ExtractedPdf:
    """SHA-256 digest and page geometry for a PDF file."""

    sha256: str
    pages: tuple[PdfPageGeometry, ...]


def is_pdf_bytes(raw: bytes) -> bool:
    """Return True when ``raw`` starts with the PDF magic header."""
    return raw.startswith(_PDF_MAGIC)


def _extract_floats(color: Any) -> list[float] | None:
    if color is None:
        return []
    if isinstance(color, (int, float)):
        return [float(color)]
    if isinstance(color, (tuple, list)) and all(isinstance(v, (int, float)) for v in color):
        return [float(v) for v in color]
    return None


def pdf_color_to_rgb(
    color: Any,
    cs_name: str,
    sep_colorant: str | None = None,
) -> tuple[RgbColor | None, bool]:
    """Resolve ``(color, cs_name, sep_colorant)`` to ``(rgb_or_none, decidable)``."""
    vals = _extract_floats(color)
    if vals is None:
        return None, False
    if not vals:
        return (0.0, 0.0, 0.0), True

    if cs_name in ("DeviceGray", "CalGray") or (cs_name == "ICCBased" and len(vals) == 1):
        if len(vals) != 1:
            return None, False
        g = max(0.0, min(1.0, vals[0]))
        return (g, g, g), True
    if cs_name in ("DeviceRGB", "CalRGB") or (cs_name == "ICCBased" and len(vals) == 3):
        if len(vals) != 3:
            return None, False
        return (
            max(0.0, min(1.0, vals[0])),
            max(0.0, min(1.0, vals[1])),
            max(0.0, min(1.0, vals[2])),
        ), True
    if cs_name == "DeviceCMYK" or (cs_name == "ICCBased" and len(vals) == 4):
        if len(vals) != 4:
            return None, False
        c, m, y, k = (max(0.0, min(1.0, v)) for v in vals)
        return ((1.0 - c) * (1.0 - k), (1.0 - m) * (1.0 - k), (1.0 - y) * (1.0 - k)), True
    if cs_name == "Separation":
        if len(vals) != 1:
            return None, False
        tint = max(0.0, min(1.0, vals[0]))
        col_low = (sep_colorant or "").strip().lower()
        if col_low == "none" or tint <= 0.02:
            return (1.0, 1.0, 1.0), True
        if col_low in ("black", "all", "schwarz", "key"):
            g = 1.0 - tint
            return (g, g, g), True
        return None, False
    return None, False


def is_white_rgb(rgb: RgbColor | None) -> bool:
    """Return True when ``rgb`` is white or near-white."""
    return rgb is not None and all(ch >= 0.98 for ch in rgb)


def _channel_visible(
    raw_color: Any,
    cs_name: str,
    sep_colorant: str | None,
    alpha: float,
    bg_rgb: RgbColor | None,
    *,
    filename: str,
    page: int,
    y0: float,
) -> bool:
    if alpha <= 0.02:
        return False
    ink_rgb, decidable = pdf_color_to_rgb(raw_color, cs_name, sep_colorant)
    if not decidable or ink_rgb is None or bg_rgb is None:
        raise refusal(
            "undecidable_text_visibility",
            f"{filename}:page {page}:y={y0:.1f}",
            f"PDF text visibility cannot be decided for colour space {cs_name!r}",
        )
    return max(abs(ink_rgb[i] - bg_rgb[i]) for i in range(3)) >= 0.04


def is_pdf_char_visible(
    order: int,
    ch: CharLike,
    render_mode: int,
    gs_meta: GsMeta,
    filled_shapes: list[FilledShape],
    *,
    filename: str,
    page: int,
) -> bool:
    """Single visibility rule for PDF characters across paint order, modes, alpha, and colour spaces."""
    if ch.size <= 0.1 or ch.width <= 0.0 or ch.height <= 0.0:
        return False
    cx = (ch.x0 + ch.x1) / 2.0
    cy = (ch.y0 + ch.y1) / 2.0
    bg_rgb: RgbColor | None = (1.0, 1.0, 1.0)
    bg_order = -1
    for r_ord, rx0, rx1, ry0, ry1, r_rgb, _is_img in filled_shapes:
        if not (rx0 <= cx <= rx1 and ry0 <= cy <= ry1):
            continue
        if r_ord > order:
            return False
        if r_ord > bg_order:
            bg_order = r_ord
            bg_rgb = r_rgb

    gs = getattr(ch, "graphicstate", None)
    raw_fill = getattr(gs, "ncolor", None) if gs is not None else None
    raw_stroke = getattr(gs, "scolor", None) if gs is not None else None
    ncs_name, ncs_sep, scs_name, scs_sep, ca_fill, ca_stroke = gs_meta

    if render_mode in (1, 5):
        return _channel_visible(
            raw_stroke, scs_name, scs_sep, ca_stroke, bg_rgb, filename=filename, page=page, y0=ch.y0
        )
    if render_mode in (2, 6):
        fill_vis = _channel_visible(
            raw_fill, ncs_name, ncs_sep, ca_fill, bg_rgb, filename=filename, page=page, y0=ch.y0
        )
        stroke_vis = _channel_visible(
            raw_stroke, scs_name, scs_sep, ca_stroke, bg_rgb, filename=filename, page=page, y0=ch.y0
        )
        return fill_vis or stroke_vis
    return _channel_visible(
        raw_fill, ncs_name, ncs_sep, ca_fill, bg_rgb, filename=filename, page=page, y0=ch.y0
    )


def cluster_coords(values: list[float], *, tol: float = 1.5) -> tuple[float, ...]:
    """Cluster nearby 1D coordinates within ``tol`` points into sorted means."""
    if not values:
        return ()
    ordered = sorted(values)
    clusters: list[list[float]] = [[ordered[0]]]
    for val in ordered[1:]:
        if val - clusters[-1][-1] <= tol:
            clusters[-1].append(val)
        else:
            clusters.append([val])
    return tuple(sum(c) / len(c) for c in clusters)


def intersect_clip(a: ClipBox | None, b: ClipBox) -> ClipBox:
    """Intersect two optional clipping bounding boxes."""
    if a is None:
        return b
    return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def group_chars_into_lines(
    chars: Sequence[CharLike],
    *,
    page: int,
    filename: str,
    limits: LocalReaderLimits,
    total_rows: int,
) -> tuple[list[PdfLine], int]:
    """Cluster visible chars by vertical baseline and split each line into words."""
    row_buckets: list[tuple[float, list[CharLike]]] = []
    for ch in sorted(chars, key=lambda c: (-round(c.y0, 1), c.x0)):
        placed = False
        for idx, (ref_y, bucket) in enumerate(row_buckets):
            if abs(ref_y - ch.y0) <= 2.5:
                bucket.append(ch)
                row_buckets[idx] = (ref_y, bucket)
                placed = True
                break
        if not placed:
            if total_rows + len(row_buckets) >= limits.max_rows:
                raise refusal(
                    "row_limit",
                    f"{filename}:page {page}",
                    f"PDF visual row count exceeds limit {limits.max_rows}",
                )
            row_buckets.append((ch.y0, [ch]))

    lines: list[PdfLine] = []
    for _ref_y, bucket in row_buckets:
        bucket.sort(key=lambda c: c.x0)
        words: list[PdfWord] = []
        cur_chars: list[CharLike] = []
        for ch in bucket:
            if not cur_chars:
                cur_chars = [ch]
                continue
            prev = cur_chars[-1]
            gap_threshold = max(2.2, min(prev.size, ch.size) * 0.25)
            if ch.x0 - prev.x1 > gap_threshold:
                words.append(
                    PdfWord(
                        text="".join(c.get_text() for c in cur_chars),
                        x0=min(c.x0 for c in cur_chars),
                        x1=max(c.x1 for c in cur_chars),
                        y0=min(c.y0 for c in cur_chars),
                        y1=max(c.y1 for c in cur_chars),
                    )
                )
                cur_chars = [ch]
            else:
                cur_chars.append(ch)
        if cur_chars:
            words.append(
                PdfWord(
                    text="".join(c.get_text() for c in cur_chars),
                    x0=min(c.x0 for c in cur_chars),
                    x1=max(c.x1 for c in cur_chars),
                    y0=min(c.y0 for c in cur_chars),
                    y1=max(c.y1 for c in cur_chars),
                )
            )
        line_text = " ".join(w.text for w in words)
        if len(line_text) > limits.max_line_chars:
            raise refusal(
                "line_length_limit",
                f"{filename}:page {page}:y={words[0].y0:.1f}",
                f"PDF line length {len(line_text)} exceeds limit {limits.max_line_chars}",
            )
        lines.append(
            PdfLine(
                page=page,
                y0=min(w.y0 for w in words),
                y1=max(w.y1 for w in words),
                words=tuple(words),
            )
        )
    return lines, total_rows + len(lines)
