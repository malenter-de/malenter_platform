"""Character-level geometry extractor for PDF election result tables.

Uses ``pdfminer.six`` (already in the workspace) to extract visible characters
grouped into positioned words and visual lines, together with vertical table
grid lines and horizontal shaded row bands. Hidden text (zero font size,
white/near-white ink, or characters covered by a later opaque fill) is skipped.
Enforces file-size, line-length, token, row and nesting limits.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pdfminer.high_level import extract_pages
from pdfminer.layout import LAParams, LTChar, LTContainer, LTLine, LTRect

from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    read_bounded_bytes,
    refusal,
)

_PDF_MAGIC = b"%PDF-"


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


def _is_white_color(color: Any) -> bool:
    """Return True when a pdfminer colour value represents white/near-white ink."""
    if color is None:
        return False
    if isinstance(color, (int, float)):
        return float(color) >= 0.98
    if isinstance(color, (tuple, list)):
        if len(color) == 1 and isinstance(color[0], (int, float)):
            return float(color[0]) >= 0.98
        if len(color) == 3 and all(isinstance(v, (int, float)) for v in color):
            return all(float(v) >= 0.98 for v in color)
        if len(color) == 4 and all(isinstance(v, (int, float)) for v in color):
            return all(float(v) <= 0.02 for v in color)
    return False


def _is_char_hidden(ch: LTChar) -> bool:
    """Return True when a PDF character is invisible (zero size or white ink)."""
    if ch.size <= 0.1 or ch.width <= 0.0 or ch.height <= 0.0:
        return True
    gs = getattr(ch, "graphicstate", None)
    return bool(gs is not None and _is_white_color(getattr(gs, "ncolor", None)))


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
    total_tokens = 0
    total_rows = 0

    try:
        page_iter = extract_pages(
            io.BytesIO(raw),
            laparams=LAParams(char_margin=2.0, line_margin=0.5),
        )
        for pno, page_layout in enumerate(page_iter, start=1):
            if pno > limits.max_rows:
                raise refusal(
                    "row_limit",
                    f"{filename}:page {pno}",
                    f"PDF page count exceeds row limit {limits.max_rows}",
                )
            raw_chars: list[tuple[int, LTChar]] = []
            cover_rects: list[tuple[int, float, float, float, float]] = []
            vlines: list[float] = []
            shaded_bands: list[PdfShadedBand] = []
            paint_order = 0

            def _walk(
                obj: object,
                depth: int,
                *,
                _pno: int = pno,
                _raw_chars: list[tuple[int, LTChar]] = raw_chars,
                _cover_rects: list[tuple[int, float, float, float, float]] = cover_rects,
                _vlines: list[float] = vlines,
                _shaded_bands: list[PdfShadedBand] = shaded_bands,
            ) -> None:
                nonlocal total_tokens, paint_order
                if depth > limits.max_nesting:
                    raise refusal(
                        "nesting_limit",
                        f"{filename}:page {_pno}",
                        f"PDF layout nesting depth {depth} exceeds limit {limits.max_nesting}",
                    )
                if isinstance(obj, LTChar):
                    txt = obj.get_text()
                    if txt and not txt.isspace():
                        total_tokens += 1
                        if total_tokens > limits.max_tokens:
                            raise refusal(
                                "token_limit",
                                f"{filename}:page {_pno}",
                                f"PDF token count exceeds limit {limits.max_tokens}",
                            )
                        if not _is_char_hidden(obj):
                            paint_order += 1
                            _raw_chars.append((paint_order, obj))
                elif isinstance(obj, LTLine):
                    if abs(obj.x0 - obj.x1) <= 1.5 and abs(obj.y1 - obj.y0) >= 20.0:
                        _vlines.append((obj.x0 + obj.x1) / 2.0)
                elif isinstance(obj, LTRect):
                    if obj.width <= 1.5 and obj.height >= 20.0:
                        _vlines.append((obj.x0 + obj.x1) / 2.0)
                    elif obj.fill:
                        paint_order += 1
                        if _is_white_color(obj.non_stroking_color):
                            _cover_rects.append((paint_order, obj.x0, obj.x1, obj.y0, obj.y1))
                        elif obj.width >= 100.0 and 5.0 <= obj.height <= 40.0:
                            _shaded_bands.append(
                                PdfShadedBand(x0=obj.x0, x1=obj.x1, y0=obj.y0, y1=obj.y1)
                            )
                if isinstance(obj, LTContainer):
                    for child in obj:
                        _walk(
                            child,
                            depth + 1,
                            _pno=_pno,
                            _raw_chars=_raw_chars,
                            _cover_rects=_cover_rects,
                            _vlines=_vlines,
                            _shaded_bands=_shaded_bands,
                        )

            _walk(page_layout, 1)

            visible_chars: list[LTChar] = []
            for order, ch in raw_chars:
                cx = (ch.x0 + ch.x1) / 2.0
                cy = (ch.y0 + ch.y1) / 2.0
                covered = any(
                    r_ord > order and rx0 <= cx <= rx1 and ry0 <= cy <= ry1
                    for r_ord, rx0, rx1, ry0, ry1 in cover_rects
                )
                if not covered:
                    visible_chars.append(ch)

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
                    width=page_layout.width,
                    height=page_layout.height,
                    lines=tuple(lines),
                    vlines=_cluster_coords(vlines, tol=1.5),
                    shaded_bands=tuple(shaded_bands),
                )
            )
    except Exception as exc:
        from election_files.reading import ElectionFileError

        if isinstance(exc, ElectionFileError):
            raise
        raise refusal(
            "pdf_parse_error",
            filename,
            f"failed to read PDF: {exc}",
        ) from exc

    if not pages_out:
        raise refusal("empty_pdf", filename, "PDF contains no pages")
    return ExtractedPdf(sha256=sha256, pages=tuple(pages_out))
