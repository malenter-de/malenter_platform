"""Character-level geometry extractor for PDF election result tables.

Uses ``pdfminer.six`` (already in the workspace) with a custom
``PDFPageInterpreter`` and ``PDFLayoutAnalyzer`` so characters and filled
rectangles are tracked in exact content-stream paint order:
- invisible text rendering mode (``3 Tr``) is skipped;
- characters outside the active clipping path (``W`` / ``W*`` + ``n``) are skipped;
- zero-size and white-ink characters are skipped;
- characters covered by an opaque filled rectangle (white or coloured) painted
  *after* the character are skipped, while backgrounds painted *before* text
  remain visible.

Enforces file-size, line-length, token, row and nesting limits.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pdfminer.converter import PDFLayoutAnalyzer
from pdfminer.layout import LAParams, LTChar, LTLine, LTRect
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.utils import apply_matrix_pt

from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    read_bounded_bytes,
    refusal,
    truncate_snippet,
)
from election_files.reading import ElectionFileError

_PDF_MAGIC = b"%PDF-"
_ClipBox = tuple[float, float, float, float]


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


_RgbColor = tuple[float, float, float]


def _pdf_color_to_rgb(color: Any) -> _RgbColor | None:
    """Normalize a pdfminer colour value to ``(r, g, b)`` in ``[0, 1]``, or ``None`` if unknown."""
    if color is None:
        return (0.0, 0.0, 0.0)
    if isinstance(color, (int, float)):
        g = max(0.0, min(1.0, float(color)))
        return (g, g, g)
    if isinstance(color, (tuple, list)):
        if len(color) == 1 and isinstance(color[0], (int, float)):
            g = max(0.0, min(1.0, float(color[0])))
            return (g, g, g)
        if len(color) == 3 and all(isinstance(v, (int, float)) for v in color):
            return (
                max(0.0, min(1.0, float(color[0]))),
                max(0.0, min(1.0, float(color[1]))),
                max(0.0, min(1.0, float(color[2]))),
            )
        if len(color) == 4 and all(isinstance(v, (int, float)) for v in color):
            c, m, y, k = (max(0.0, min(1.0, float(v))) for v in color)
            return ((1.0 - c) * (1.0 - k), (1.0 - m) * (1.0 - k), (1.0 - y) * (1.0 - k))
    return None


def _is_white_color(color: Any) -> bool:
    """Return True when a pdfminer colour value represents white/near-white."""
    rgb = _pdf_color_to_rgb(color)
    return rgb is not None and all(ch >= 0.98 for ch in rgb)


def _is_pdf_char_visible(
    order: int,
    ch: LTChar,
    filled_rects: list[tuple[int, float, float, float, float, _RgbColor | None]],
    *,
    filename: str,
    page: int,
) -> bool:
    """Single visibility rule for PDF characters: paint order, cover rects, and ink vs background."""
    if ch.size <= 0.1 or ch.width <= 0.0 or ch.height <= 0.0:
        return False
    cx = (ch.x0 + ch.x1) / 2.0
    cy = (ch.y0 + ch.y1) / 2.0
    bg_rgb: _RgbColor | None = (1.0, 1.0, 1.0)
    bg_order = -1
    for r_ord, rx0, rx1, ry0, ry1, r_rgb in filled_rects:
        if not (rx0 <= cx <= rx1 and ry0 <= cy <= ry1):
            continue
        if r_ord > order:
            # Opaque filled rectangle painted after this character covers it.
            return False
        if r_ord > bg_order:
            bg_order = r_ord
            bg_rgb = r_rgb
    gs = getattr(ch, "graphicstate", None)
    raw_ink = getattr(gs, "ncolor", None) if gs is not None else None
    ink_rgb = _pdf_color_to_rgb(raw_ink)
    if ink_rgb is None or bg_rgb is None:
        raise refusal(
            "undecidable_text_visibility",
            f"{filename}:page {page}:y={ch.y0:.1f}",
            "PDF text visibility cannot be decided from unsupported colour space",
        )
    contrast = max(abs(ink_rgb[i] - bg_rgb[i]) for i in range(3))
    return contrast >= 0.04


def _cluster_coords(values: list[float], *, tol: float = 1.5) -> tuple[float, ...]:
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


def _intersect_clip(a: _ClipBox | None, b: _ClipBox) -> _ClipBox:
    if a is None:
        return b
    return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


class _StrictPdfDevice(PDFLayoutAnalyzer):
    """Layout device recording chars and filled rects in true content-stream paint order."""

    def __init__(
        self,
        rsrcmgr: PDFResourceManager,
        *,
        filename: str,
        page_num: int,
        limits: LocalReaderLimits,
        token_counter: list[int],
    ) -> None:
        super().__init__(rsrcmgr, laparams=LAParams(char_margin=2.0, line_margin=0.5))
        self._filename = filename
        self._page_num = page_num
        self._limits = limits
        self._token_counter = token_counter
        self.current_clip: _ClipBox | None = None
        self.paint_order = 0
        self.raw_chars: list[tuple[int, LTChar]] = []
        self.filled_rects: list[tuple[int, float, float, float, float, _RgbColor | None]] = []
        self.vlines: list[float] = []
        self.shaded_bands: list[PdfShadedBand] = []
        self.page_width = 0.0
        self.page_height = 0.0

    def begin_page(self, page: PDFPage, ctm: Any) -> None:
        super().begin_page(page, ctm)
        self.page_width = float(self.cur_item.width)
        self.page_height = float(self.cur_item.height)

    def render_string(self, textstate: Any, seq: Any, ncs: Any, graphicstate: Any) -> None:
        # PDF Reference Table 106: render modes 3 (neither) and 7 (clip only) are invisible.
        if getattr(textstate, "render", 0) in (3, 7):
            return
        super().render_string(textstate, seq, ncs, graphicstate)

    def render_char(
        self,
        matrix: Any,
        font: Any,
        fontsize: float,
        scaling: float,
        rise: float,
        cid: int,
        ncs: Any,
        graphicstate: Any,
    ) -> float:
        before = len(self.cur_item._objs)
        adv = super().render_char(matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate)
        if len(self.cur_item._objs) > before:
            obj = self.cur_item._objs[-1]
            if isinstance(obj, LTChar):
                txt = obj.get_text()
                if txt and not txt.isspace():
                    self._token_counter[0] += 1
                    if self._token_counter[0] > self._limits.max_tokens:
                        raise refusal(
                            "token_limit",
                            f"{self._filename}:page {self._page_num}",
                            f"PDF token count exceeds limit {self._limits.max_tokens}",
                        )
                    cx = (obj.x0 + obj.x1) / 2.0
                    cy = (obj.y0 + obj.y1) / 2.0
                    clip = self.current_clip
                    if clip is None or (clip[0] <= cx <= clip[2] and clip[1] <= cy <= clip[3]):
                        self.paint_order += 1
                        self.raw_chars.append((self.paint_order, obj))
        return adv

    def paint_path(
        self,
        gstate: Any,
        stroke: bool,
        fill: bool,
        evenodd: bool,
        path: Sequence[Any],
    ) -> None:
        before = len(self.cur_item._objs)
        super().paint_path(gstate, stroke, fill, evenodd, path)
        for obj in self.cur_item._objs[before:]:
            if isinstance(obj, LTLine):
                if abs(obj.x0 - obj.x1) <= 1.5 and abs(obj.y1 - obj.y0) >= 20.0:
                    self.vlines.append((obj.x0 + obj.x1) / 2.0)
            elif isinstance(obj, LTRect):
                if obj.width <= 1.5 and obj.height >= 20.0:
                    self.vlines.append((obj.x0 + obj.x1) / 2.0)
                elif obj.fill:
                    self.paint_order += 1
                    fill_rgb = _pdf_color_to_rgb(obj.non_stroking_color)
                    self.filled_rects.append(
                        (self.paint_order, obj.x0, obj.x1, obj.y0, obj.y1, fill_rgb)
                    )
                    if (
                        not _is_white_color(obj.non_stroking_color)
                        and obj.width >= 100.0
                        and 5.0 <= obj.height <= 40.0
                    ):
                        self.shaded_bands.append(
                            PdfShadedBand(x0=obj.x0, x1=obj.x1, y0=obj.y0, y1=obj.y1)
                        )


class _StrictPageInterpreter(PDFPageInterpreter):
    """PDF interpreter enforcing graphics-state nesting limits and tracking clipping paths."""

    def __init__(
        self,
        rsrcmgr: PDFResourceManager,
        device: _StrictPdfDevice,
        *,
        filename: str,
        page_num: int,
        limits: LocalReaderLimits,
    ) -> None:
        super().__init__(rsrcmgr, device)
        self._strict_device = device
        self._filename = filename
        self._page_num = page_num
        self._limits = limits
        self._clip_stack: list[_ClipBox | None] = [None]
        self._xobj_depth = 0

    def _check_depth(self) -> None:
        depth = len(self._clip_stack) + self._xobj_depth
        if depth > self._limits.max_nesting:
            raise refusal(
                "nesting_limit",
                f"{self._filename}:page {self._page_num}",
                f"PDF graphics nesting depth {depth} exceeds limit {self._limits.max_nesting}",
            )

    def do_q(self) -> None:
        super().do_q()
        self._clip_stack.append(self._clip_stack[-1])
        self._check_depth()

    def do_Q(self) -> None:
        super().do_Q()
        if len(self._clip_stack) > 1:
            self._clip_stack.pop()
        self._strict_device.current_clip = self._clip_stack[-1]

    def _apply_clip(self) -> None:
        pts: list[tuple[float, float]] = []
        for seg in self.curpath:
            if seg[0] == "h":
                continue
            coords = seg[1:]
            for idx in range(0, len(coords) - 1, 2):
                px, py = float(coords[idx]), float(coords[idx + 1])
                pts.append(apply_matrix_pt(self.ctm, (px, py)))
        if pts:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            bbox: _ClipBox = (min(xs), min(ys), max(xs), max(ys))
            self._clip_stack[-1] = _intersect_clip(self._clip_stack[-1], bbox)
            self._strict_device.current_clip = self._clip_stack[-1]

    def do_W(self) -> None:
        self._apply_clip()

    def do_W_a(self) -> None:
        self._apply_clip()

    def do_Do(self, xobjid_arg: Any) -> None:
        self._xobj_depth += 1
        self._check_depth()
        try:
            super().do_Do(xobjid_arg)
        finally:
            self._xobj_depth -= 1


def _group_chars_into_lines(
    chars: list[LTChar],
    *,
    page: int,
    filename: str,
    limits: LocalReaderLimits,
    total_rows: int,
) -> tuple[list[PdfLine], int]:
    """Cluster visible chars by vertical baseline and split each line into words."""
    row_buckets: list[tuple[float, list[LTChar]]] = []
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
        cur_chars: list[LTChar] = []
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


def extract_pdf_geometry(
    path: Path,
    *,
    limits: LocalReaderLimits = DEFAULT_LOCAL_LIMITS,
) -> ExtractedPdf:
    """Extract visible word geometry, grid lines and shaded bands from a PDF."""
    raw, sha256 = read_bounded_bytes(path, limits=limits)
    filename = path.name
    if not is_pdf_bytes(raw):
        raise refusal("invalid_pdf_magic", filename, "file does not begin with %PDF- header")

    pages_out: list[PdfPageGeometry] = []
    token_counter = [0]
    total_rows = 0

    try:
        rsrcmgr = PDFResourceManager()
        for pno, pdf_page in enumerate(PDFPage.get_pages(io.BytesIO(raw)), start=1):
            if pno > limits.max_rows:
                raise refusal(
                    "row_limit",
                    f"{filename}:page {pno}",
                    f"PDF page count exceeds row limit {limits.max_rows}",
                )
            device = _StrictPdfDevice(
                rsrcmgr,
                filename=filename,
                page_num=pno,
                limits=limits,
                token_counter=token_counter,
            )
            interpreter = _StrictPageInterpreter(
                rsrcmgr, device, filename=filename, page_num=pno, limits=limits
            )
            interpreter.process_page(pdf_page)

            visible_chars = [
                ch
                for order, ch in device.raw_chars
                if _is_pdf_char_visible(order, ch, device.filled_rects, filename=filename, page=pno)
            ]

            lines, total_rows = _group_chars_into_lines(
                visible_chars,
                page=pno,
                filename=filename,
                limits=limits,
                total_rows=total_rows,
            )
            pages_out.append(
                PdfPageGeometry(
                    page=pno,
                    width=device.page_width,
                    height=device.page_height,
                    lines=tuple(lines),
                    vlines=_cluster_coords(device.vlines, tol=1.5),
                    shaded_bands=tuple(device.shaded_bands),
                )
            )
    except Exception as exc:
        if isinstance(exc, ElectionFileError):
            raise
        raise refusal(
            "pdf_parse_error",
            filename,
            f"failed to read PDF: {truncate_snippet(str(exc), max_chars=60)}",
        ) from exc

    if not pages_out:
        raise refusal("empty_pdf", filename, "PDF contains no pages")
    return ExtractedPdf(sha256=sha256, pages=tuple(pages_out))
