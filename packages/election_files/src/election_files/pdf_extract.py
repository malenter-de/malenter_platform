"""Character-level geometry extractor for PDF election result tables.

Uses ``pdfminer.six`` (already in the workspace) with a strict allowlist
derived from the two archived PDF election tables
(``ergebniszusammenstellung_gemeindewahl_2018_001.pdf`` and
``finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf``):

- Form XObjects (``/Subtype /Form``) are refused with
  ``[unsupported_form_object]``, page, and name before ``pdfminer`` creates a
  child interpreter.
- Any filled shape or image painted *after* text it overlaps ends the reading
  with ``[covered_text]``, page, and vertical place (no opacity, blend, or
  shape arithmetic).
- Non-default text render modes (``Tr != 0``), non-device colour spaces
  (anything outside ``DeviceGray``/``DeviceRGB``/``DeviceCMYK``), non-Normal
  blend modes or non-unit opacity in ``ExtGState``, and white ink end the
  reading by rule name and page.
- File-size, line-length, token (including filled shapes/images), row, and
  nesting limits are enforced.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pdfminer.converter import PDFLayoutAnalyzer
from pdfminer.layout import LAParams, LTChar, LTCurve, LTLine, LTRect
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdftypes import PDFStream, dict_value, resolve1
from pdfminer.psparser import literal_name
from pdfminer.utils import apply_matrix_pt

from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    read_bounded_bytes,
    refusal,
    truncate_snippet,
)
from election_files.reading import ElectionFileError

__all__ = [
    "ExtractedPdf",
    "PdfLine",
    "PdfPageGeometry",
    "PdfShadedBand",
    "PdfWord",
    "extract_pdf_geometry",
    "is_pdf_bytes",
]

_PDF_MAGIC = b"%PDF-"
_DEVICE_SPACES = frozenset({"DeviceGray", "DeviceRGB", "DeviceCMYK"})
_ClipBox = tuple[float, float, float, float]
_Rgb = tuple[float, float, float]
_FillBox = tuple[int, float, float, float, float]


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


def _device_color_to_rgb(color: Any, cs_name: str) -> _Rgb:
    if color is None:
        return (0.0, 0.0, 0.0)
    vals = (
        [float(color)]
        if isinstance(color, (int, float))
        else [float(v) for v in color]
        if isinstance(color, (tuple, list)) and all(isinstance(v, (int, float)) for v in color)
        else []
    )
    clamped = [max(0.0, min(1.0, v)) for v in vals]
    if not clamped:
        return (0.0, 0.0, 0.0)
    if cs_name == "DeviceGray" or len(clamped) == 1:
        g = clamped[0]
        return (g, g, g)
    if cs_name == "DeviceRGB" or len(clamped) == 3:
        return (clamped[0], clamped[1], clamped[2])
    if cs_name == "DeviceCMYK" and len(clamped) == 4:
        c, m, y, k = clamped
        return ((1.0 - c) * (1.0 - k), (1.0 - m) * (1.0 - k), (1.0 - y) * (1.0 - k))
    return (0.0, 0.0, 0.0)


def _cluster_coords(values: list[float], *, tol: float = 1.5) -> tuple[float, ...]:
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
    chars: Sequence[LTChar],
    *,
    page: int,
    filename: str,
    limits: LocalReaderLimits,
    total_rows: int,
) -> tuple[list[PdfLine], int]:
    row_buckets: list[tuple[float, list[LTChar]]] = []
    for ch in sorted(chars, key=lambda c: (-round(c.y0, 1), c.x0)):
        for ref_y, bucket in row_buckets:
            if abs(ref_y - ch.y0) <= 2.5:
                bucket.append(ch)
                break
        else:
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
        groups: list[list[LTChar]] = []
        for ch in bucket:
            if not groups or ch.x0 - groups[-1][-1].x1 > max(
                2.2, min(groups[-1][-1].size, ch.size) * 0.25
            ):
                groups.append([ch])
            else:
                groups[-1].append(ch)
        words = tuple(
            PdfWord(
                text="".join(c.get_text() for c in grp),
                x0=min(c.x0 for c in grp),
                x1=max(c.x1 for c in grp),
                y0=min(c.y0 for c in grp),
                y1=max(c.y1 for c in grp),
            )
            for grp in groups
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
                page=page, y0=min(w.y0 for w in words), y1=max(w.y1 for w in words), words=words
            )
        )
    return lines, total_rows + len(lines)


class _StrictPdfDevice(PDFLayoutAnalyzer):
    """Layout device recording chars, filled shapes, and images in paint order."""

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
        self.current_ncs = "DeviceGray"
        self.unsupported_gs: str | None = None
        self.paint_order = 0
        self.raw_chars: list[tuple[int, LTChar, str]] = []
        self.filled_shapes: list[_FillBox] = []
        self.vlines: list[float] = []
        self.shaded_bands: list[PdfShadedBand] = []
        self.page_x0 = self.page_y0 = self.page_x1 = self.page_y1 = 0.0
        self.page_width = self.page_height = 0.0

    def _bump_token(self) -> None:
        self._token_counter[0] += 1
        if self._token_counter[0] > self._limits.max_tokens:
            raise refusal(
                "token_limit",
                f"{self._filename}:page {self._page_num}",
                f"PDF token count exceeds limit {self._limits.max_tokens}",
            )

    def begin_page(self, page: PDFPage, ctm: Any) -> None:
        super().begin_page(page, ctm)
        self.page_x0, self.page_y0 = float(self.cur_item.x0), float(self.cur_item.y0)
        self.page_x1, self.page_y1 = float(self.cur_item.x1), float(self.cur_item.y1)
        self.page_width, self.page_height = float(self.cur_item.width), float(self.cur_item.height)

    def render_string(self, textstate: Any, seq: Any, ncs: Any, graphicstate: Any) -> None:
        mode = int(getattr(textstate, "render", 0))
        if mode != 0:
            raise refusal(
                "unsupported_render_mode",
                f"{self._filename}:page {self._page_num}",
                f"PDF text render mode {mode} is not supported",
            )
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
                    self._bump_token()
                    cx, cy = (obj.x0 + obj.x1) / 2.0, (obj.y0 + obj.y1) / 2.0
                    in_page = (
                        self.page_x0 - 0.5 <= cx <= self.page_x1 + 0.5
                        and self.page_y0 - 0.5 <= cy <= self.page_y1 + 0.5
                    )
                    clip = self.current_clip
                    in_clip = clip is None or (
                        clip[0] <= cx <= clip[2] and clip[1] <= cy <= clip[3]
                    )
                    if in_page and in_clip:
                        self.paint_order += 1
                        self.raw_chars.append((self.paint_order, obj, self.current_ncs))
        return adv

    def _record_fill(self, obj: Any) -> None:
        self._bump_token()
        self.paint_order += 1
        self.filled_shapes.append(
            (self.paint_order, float(obj.x0), float(obj.x1), float(obj.y0), float(obj.y1))
        )

    def render_image(self, name: str, stream: Any) -> None:
        before = len(self.cur_item._objs)
        super().render_image(name, stream)
        target = self.cur_item._objs[-1] if len(self.cur_item._objs) > before else self.cur_item
        self._record_fill(target)

    def paint_path(
        self, gstate: Any, stroke: bool, fill: bool, evenodd: bool, path: Sequence[Any]
    ) -> None:
        before = len(self.cur_item._objs)
        super().paint_path(gstate, stroke, fill, evenodd, path)
        for obj in self.cur_item._objs[before:]:
            is_vline = (
                isinstance(obj, LTLine)
                and abs(obj.x0 - obj.x1) <= 1.5
                and abs(obj.y1 - obj.y0) >= 20.0
            ) or (isinstance(obj, LTRect) and obj.width <= 1.5 and obj.height >= 20.0)
            if is_vline:
                self.vlines.append((obj.x0 + obj.x1) / 2.0)
            elif isinstance(obj, LTCurve) and obj.fill:
                self._record_fill(obj)
                fill_rgb = _device_color_to_rgb(obj.non_stroking_color, self.current_ncs)
                if (
                    isinstance(obj, LTRect)
                    and min(fill_rgb) < 0.95
                    and obj.width >= 100.0
                    and 5.0 <= obj.height <= 40.0
                ):
                    self.shaded_bands.append(
                        PdfShadedBand(x0=obj.x0, x1=obj.x1, y0=obj.y0, y1=obj.y1)
                    )


class _StrictPageInterpreter(PDFPageInterpreter):
    """PDF interpreter enforcing nesting limits and the real-file paint allowlist."""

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
        self._ncs_stack: list[str] = ["DeviceGray"]
        self._cs_meta: dict[str, str] = {}
        self._extgstates: dict[str, dict[Any, Any]] = {}

    def init_resources(self, resources: dict[object, object]) -> None:
        super().init_resources(resources)
        self._cs_meta, self._extgstates = {}, {}
        if not resources:
            return
        res_dict = dict_value(resources)
        raw_cs = res_dict.get("ColorSpace")
        if raw_cs is not None:
            for csid, spec_ref in dict_value(raw_cs).items():
                spec = resolve1(spec_ref)
                cs_name = (
                    literal_name(spec[0]) if isinstance(spec, list) and spec else literal_name(spec)
                )
                self._cs_meta[str(csid)] = cs_name
        raw_gs = res_dict.get("ExtGState")
        if raw_gs is not None:
            for gsid, gs_ref in dict_value(raw_gs).items():
                resolved = resolve1(gs_ref)
                if isinstance(resolved, dict):
                    self._extgstates[str(gsid)] = resolved

    def _set_ncs(self, cs_name: str) -> None:
        self._ncs_stack[-1] = cs_name
        self._strict_device.current_ncs = cs_name

    def _check_color_space(self, name: Any) -> str:
        key = literal_name(name)
        cs_name = self._cs_meta.get(key, key)
        if cs_name not in _DEVICE_SPACES:
            raise refusal(
                "unsupported_color_space",
                f"{self._filename}:page {self._page_num}",
                f"PDF colour space {cs_name!r} is not supported",
            )
        return cs_name

    def do_g(self, gray: Any) -> None:
        super().do_g(gray)
        self._set_ncs("DeviceGray")

    def do_rg(self, r: Any, g: Any, b: Any) -> None:
        super().do_rg(r, g, b)
        self._set_ncs("DeviceRGB")

    def do_k(self, c: Any, m: Any, y: Any, k: Any) -> None:
        super().do_k(c, m, y, k)
        self._set_ncs("DeviceCMYK")

    def do_cs(self, name: Any) -> None:
        cs_name = self._check_color_space(name)
        super().do_cs(name)
        self._set_ncs(cs_name)

    def do_CS(self, name: Any) -> None:
        self._check_color_space(name)
        super().do_CS(name)

    def do_gs(self, name: Any) -> None:
        super().do_gs(name)
        gs_dict = self._extgstates.get(literal_name(name))
        if not gs_dict or self._strict_device.unsupported_gs is not None:
            return
        if "BM" in gs_dict:
            bm = resolve1(gs_dict["BM"])
            bm_name = literal_name(bm) if not isinstance(bm, list) else str(bm)
            if bm_name != "Normal":
                self._strict_device.unsupported_gs = (
                    f"PDF ExtGState blend mode {bm_name!r} is not supported"
                )
                return
        for key in ("ca", "CA"):
            if key in gs_dict:
                val = resolve1(gs_dict[key])
                if not isinstance(val, (int, float)) or abs(float(val) - 1.0) > 1e-6:
                    self._strict_device.unsupported_gs = (
                        f"PDF ExtGState opacity {key}={val!r} is not supported"
                    )
                    return

    def do_q(self) -> None:
        super().do_q()
        self._clip_stack.append(self._clip_stack[-1])
        self._ncs_stack.append(self._ncs_stack[-1])
        if len(self._clip_stack) > self._limits.max_nesting:
            raise refusal(
                "nesting_limit",
                f"{self._filename}:page {self._page_num}",
                f"PDF graphics nesting depth {len(self._clip_stack)} exceeds limit {self._limits.max_nesting}",
            )

    def do_Q(self) -> None:
        super().do_Q()
        if len(self._clip_stack) > 1:
            self._clip_stack.pop()
        if len(self._ncs_stack) > 1:
            self._ncs_stack.pop()
        self._strict_device.current_clip = self._clip_stack[-1]
        self._strict_device.current_ncs = self._ncs_stack[-1]

    def do_W(self) -> None:
        pts = [
            apply_matrix_pt(self.ctm, (float(seg[idx]), float(seg[idx + 1])))
            for seg in self.curpath
            if seg[0] != "h"
            for idx in range(1, len(seg) - 1, 2)
        ]
        if pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            cur, b = self._clip_stack[-1], (min(xs), min(ys), max(xs), max(ys))
            self._clip_stack[-1] = (
                b
                if cur is None
                else (max(cur[0], b[0]), max(cur[1], b[1]), min(cur[2], b[2]), min(cur[3], b[3]))
            )
            self._strict_device.current_clip = self._clip_stack[-1]

    do_W_a = do_W

    def do_Do(self, xobjid_arg: Any) -> None:
        name = literal_name(xobjid_arg)
        raw_xobj = resolve1(self.xobjmap.get(name))
        if (
            isinstance(raw_xobj, PDFStream)
            and literal_name(raw_xobj.attrs.get("Subtype")) == "Form"
        ):
            raise refusal(
                "unsupported_form_object",
                f"{self._filename}:page {self._page_num}",
                f"PDF Form XObject {name!r} is not supported",
            )
        super().do_Do(xobjid_arg)


def _check_and_collect_visible_chars(
    device: _StrictPdfDevice, *, filename: str, page: int
) -> list[LTChar]:
    """Refuse covered text, unsupported ExtGState, or white ink; return visible chars."""
    visible: list[LTChar] = []
    for order, ch, _ncs in device.raw_chars:
        if ch.size <= 0.1 or ch.width <= 0.0 or ch.height <= 0.0:
            continue
        cx, cy = (ch.x0 + ch.x1) / 2.0, (ch.y0 + ch.y1) / 2.0
        for r_ord, rx0, rx1, ry0, ry1 in device.filled_shapes:
            if r_ord > order and rx0 <= cx <= rx1 and ry0 <= cy <= ry1:
                raise refusal(
                    "covered_text",
                    f"{filename}:page {page}:y={ch.y0:.1f}",
                    "PDF text is overlapped by a later painted fill or image",
                )
        visible.append(ch)
    if device.unsupported_gs is not None:
        raise refusal(
            "unsupported_graphics_state", f"{filename}:page {page}", device.unsupported_gs
        )
    for _order, ch, ncs in device.raw_chars:
        if ch.size > 0.1 and ch.width > 0.0 and ch.height > 0.0:
            raw_fill = getattr(getattr(ch, "graphicstate", None), "ncolor", None)
            if min(_device_color_to_rgb(raw_fill, ncs)) >= 0.95:
                raise refusal(
                    "unsupported_text_color",
                    f"{filename}:page {page}:y={ch.y0:.1f}",
                    "white PDF text is not supported",
                )
    return visible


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
            visible_chars = _check_and_collect_visible_chars(device, filename=filename, page=pno)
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
