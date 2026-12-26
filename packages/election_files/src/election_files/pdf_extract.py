"""Character-level geometry extractor for PDF election result tables.

Uses ``pdfminer.six`` (already in the workspace) with a custom
``PDFPageInterpreter`` and ``PDFLayoutAnalyzer`` so characters, filled shapes,
and images are tracked in exact content-stream paint order:
- invisible text rendering modes (``3 Tr`` and ``7 Tr``) are skipped;
- stroke-only (``1 Tr``/``5 Tr``) and fill+stroke (``2 Tr``/``6 Tr``) modes
  evaluate stroking colour as well as fill colour;
- ``/Separation`` black/all tint polarity (1 = full ink, 0 = no ink) is
  handled explicitly, while unsupported colour spaces refuse with
  ``undecidable_text_visibility``;
- ExtGState opacity (``/ca``, ``/CA``), clipping paths (``W``/``W*``),
  off-page text, and covers from filled rectangles, polygons, curves, or images
  painted after text are enforced.

Enforces file-size, line-length, token (including filled shapes/images), row,
and nesting limits.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pdfminer.converter import PDFLayoutAnalyzer
from pdfminer.layout import LAParams, LTChar, LTCurve, LTLine, LTRect
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdftypes import dict_value, resolve1
from pdfminer.psparser import literal_name
from pdfminer.utils import apply_matrix_pt

from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    read_bounded_bytes,
    refusal,
    truncate_snippet,
)
from election_files.pdf_visibility import (
    ClipBox,
    ExtractedPdf,
    FilledShape,
    GsMeta,
    PdfLine,
    PdfPageGeometry,
    PdfShadedBand,
    PdfWord,
    cluster_coords,
    group_chars_into_lines,
    intersect_clip,
    is_pdf_bytes,
    is_pdf_char_visible,
    is_white_rgb,
    pdf_color_to_rgb,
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


class _StrictPdfDevice(PDFLayoutAnalyzer):
    """Layout device recording chars, filled shapes, and images in content-stream paint order."""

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
        self.current_clip: ClipBox | None = None
        self.current_gs_meta: GsMeta = ("DeviceGray", None, "DeviceGray", None, 1.0, 1.0)
        self._cur_render_mode = 0
        self.paint_order = 0
        self.raw_chars: list[tuple[int, LTChar, int, GsMeta]] = []
        self.filled_shapes: list[FilledShape] = []
        self.vlines: list[float] = []
        self.shaded_bands: list[PdfShadedBand] = []
        self.page_x0 = 0.0
        self.page_y0 = 0.0
        self.page_x1 = 0.0
        self.page_y1 = 0.0
        self.page_width = 0.0
        self.page_height = 0.0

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
        self.page_x0 = float(self.cur_item.x0)
        self.page_y0 = float(self.cur_item.y0)
        self.page_x1 = float(self.cur_item.x1)
        self.page_y1 = float(self.cur_item.y1)
        self.page_width = float(self.cur_item.width)
        self.page_height = float(self.cur_item.height)

    def render_string(self, textstate: Any, seq: Any, ncs: Any, graphicstate: Any) -> None:
        mode = int(getattr(textstate, "render", 0))
        if mode in (3, 7):
            return
        self._cur_render_mode = mode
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
                    cx = (obj.x0 + obj.x1) / 2.0
                    cy = (obj.y0 + obj.y1) / 2.0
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
                        self.raw_chars.append(
                            (self.paint_order, obj, self._cur_render_mode, self.current_gs_meta)
                        )
        return adv

    def render_image(self, name: str, stream: Any) -> None:
        super().render_image(name, stream)
        self._bump_token()
        if self.current_gs_meta[4] > 0.02:
            self.paint_order += 1
            self.filled_shapes.append(
                (
                    self.paint_order,
                    float(self.cur_item.x0),
                    float(self.cur_item.x1),
                    float(self.cur_item.y0),
                    float(self.cur_item.y1),
                    None,
                    True,
                )
            )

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
        ncs_name, ncs_sep, _scs, _ssep, ca_fill, _ca_stroke = self.current_gs_meta
        for obj in self.cur_item._objs[before:]:
            if isinstance(obj, LTLine):
                if abs(obj.x0 - obj.x1) <= 1.5 and abs(obj.y1 - obj.y0) >= 20.0:
                    self.vlines.append((obj.x0 + obj.x1) / 2.0)
            elif isinstance(obj, LTRect) and obj.width <= 1.5 and obj.height >= 20.0:
                self.vlines.append((obj.x0 + obj.x1) / 2.0)
            elif isinstance(obj, LTCurve) and obj.fill:
                self._bump_token()
                if ca_fill <= 0.02:
                    continue
                self.paint_order += 1
                fill_rgb, decidable = pdf_color_to_rgb(obj.non_stroking_color, ncs_name, ncs_sep)
                self.filled_shapes.append(
                    (
                        self.paint_order,
                        float(obj.x0),
                        float(obj.x1),
                        float(obj.y0),
                        float(obj.y1),
                        fill_rgb if decidable else None,
                        False,
                    )
                )
                if (
                    isinstance(obj, LTRect)
                    and decidable
                    and not is_white_rgb(fill_rgb)
                    and obj.width >= 100.0
                    and 5.0 <= obj.height <= 40.0
                ):
                    self.shaded_bands.append(
                        PdfShadedBand(x0=obj.x0, x1=obj.x1, y0=obj.y0, y1=obj.y1)
                    )


class _StrictPageInterpreter(PDFPageInterpreter):
    """PDF interpreter enforcing nesting limits and tracking clip, colour spaces, and alpha."""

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
        self._clip_stack: list[ClipBox | None] = [None]
        self._gs_stack: list[GsMeta] = [("DeviceGray", None, "DeviceGray", None, 1.0, 1.0)]
        self._cs_meta: dict[str, tuple[str, str | None]] = {}
        self._extgstates: dict[str, dict[Any, Any]] = {}
        self._xobj_depth = 0

    def init_resources(self, resources: dict[object, object]) -> None:
        super().init_resources(resources)
        self._cs_meta = {}
        self._extgstates = {}
        if not resources:
            return
        res_dict = dict_value(resources)
        raw_cs = res_dict.get("ColorSpace")
        if raw_cs is not None:
            for csid, spec_ref in dict_value(raw_cs).items():
                spec = resolve1(spec_ref)
                if isinstance(spec, list) and spec:
                    cs_name = literal_name(spec[0])
                    sep_col = (
                        literal_name(spec[1])
                        if cs_name == "Separation" and len(spec) >= 2
                        else None
                    )
                    self._cs_meta[str(csid)] = (cs_name, sep_col)
                else:
                    self._cs_meta[str(csid)] = (literal_name(spec), None)
        raw_gs = res_dict.get("ExtGState")
        if raw_gs is not None:
            for gsid, gs_ref in dict_value(raw_gs).items():
                resolved = resolve1(gs_ref)
                if isinstance(resolved, dict):
                    self._extgstates[str(gsid)] = resolved

    def _sync_gs(self) -> None:
        self._strict_device.current_gs_meta = self._gs_stack[-1]

    def _set_ncs(self, cs_name: str, sep: str | None = None) -> None:
        _, _, scs, ssep, ca, ca_s = self._gs_stack[-1]
        self._gs_stack[-1] = (cs_name, sep, scs, ssep, ca, ca_s)
        self._sync_gs()

    def _set_scs(self, cs_name: str, sep: str | None = None) -> None:
        ncs, nsep, _, _, ca, ca_s = self._gs_stack[-1]
        self._gs_stack[-1] = (ncs, nsep, cs_name, sep, ca, ca_s)
        self._sync_gs()

    def do_g(self, gray: Any) -> None:
        super().do_g(gray)
        self._set_ncs("DeviceGray")

    def do_G(self, gray: Any) -> None:
        super().do_G(gray)
        self._set_scs("DeviceGray")

    def do_rg(self, r: Any, g: Any, b: Any) -> None:
        super().do_rg(r, g, b)
        self._set_ncs("DeviceRGB")

    def do_RG(self, r: Any, g: Any, b: Any) -> None:
        super().do_RG(r, g, b)
        self._set_scs("DeviceRGB")

    def do_k(self, c: Any, m: Any, y: Any, k: Any) -> None:
        super().do_k(c, m, y, k)
        self._set_ncs("DeviceCMYK")

    def do_K(self, c: Any, m: Any, y: Any, k: Any) -> None:
        super().do_K(c, m, y, k)
        self._set_scs("DeviceCMYK")

    def do_cs(self, name: Any) -> None:
        super().do_cs(name)
        key = literal_name(name)
        cs_name, sep = self._cs_meta.get(key, (key, None))
        self._set_ncs(cs_name, sep)

    def do_CS(self, name: Any) -> None:
        super().do_CS(name)
        key = literal_name(name)
        cs_name, sep = self._cs_meta.get(key, (key, None))
        self._set_scs(cs_name, sep)

    def do_gs(self, name: Any) -> None:
        super().do_gs(name)
        gs_dict = self._extgstates.get(literal_name(name))
        if not gs_dict:
            return
        ncs, nsep, scs, ssep, ca, ca_s = self._gs_stack[-1]
        if "ca" in gs_dict:
            val = resolve1(gs_dict["ca"])
            if isinstance(val, (int, float)):
                ca = max(0.0, min(1.0, float(val)))
        if "CA" in gs_dict:
            val = resolve1(gs_dict["CA"])
            if isinstance(val, (int, float)):
                ca_s = max(0.0, min(1.0, float(val)))
        self._gs_stack[-1] = (ncs, nsep, scs, ssep, ca, ca_s)
        self._sync_gs()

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
        self._gs_stack.append(self._gs_stack[-1])
        self._check_depth()

    def do_Q(self) -> None:
        super().do_Q()
        if len(self._clip_stack) > 1:
            self._clip_stack.pop()
        if len(self._gs_stack) > 1:
            self._gs_stack.pop()
        self._strict_device.current_clip = self._clip_stack[-1]
        self._sync_gs()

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
            bbox: ClipBox = (min(xs), min(ys), max(xs), max(ys))
            self._clip_stack[-1] = intersect_clip(self._clip_stack[-1], bbox)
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
                for order, ch, mode, gs_meta in device.raw_chars
                if is_pdf_char_visible(
                    order, ch, mode, gs_meta, device.filled_shapes, filename=filename, page=pno
                )
            ]

            lines, total_rows = group_chars_into_lines(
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
                    vlines=cluster_coords(device.vlines, tol=1.5),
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
