"""Character-level geometry extractor for PDF election result tables.

Uses ``pdfminer.six`` (already in the workspace) with a strict allowlist
derived from the two archived PDF election tables
(``ergebniszusammenstellung_gemeindewahl_2018_001.pdf`` and
``finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf``):

- Content-stream operators are checked against the contract allowlist; any
  unlisted operator (such as ``sh``, ``k``, ``Tz``, ``Ts``, ``'``) ends the
  reading with ``[unsupported_pdf_operator]``, page, and operator name.
- Form XObjects (``/Subtype /Form``) are refused with
  ``[unsupported_form_object]``, page, and name before ``pdfminer`` creates a
  child interpreter.
- Optional-content layers (``/OC ... BDC``) are refused with
  ``[unsupported_optional_content]``.
- Any filled shape, thick stroke (``linewidth > 2.5``), or image painted
  *after* text it overlaps ends the reading with ``[covered_text]``, page, and
  vertical place (using 20-pt spatial Y-bucketing).
- Non-default text render modes (``Tr != 0``), non-device colour spaces,
  ``ExtGState`` keys/values outside ``Type``/``BM=/Normal``/``ca=1``/``CA=1``,
  white ink, same-colour ink on an earlier fill, and corrupted ``FlateDecode``
  streams or ``pdfminer`` corruption warnings end the reading by rule name.
- File-size, line-length, token (including filled shapes/images), row, and
  nesting limits are enforced.
"""

from __future__ import annotations

import io
import logging
import zlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pdfminer.converter import PDFLayoutAnalyzer
from pdfminer.layout import LAParams, LTChar, LTCurve, LTLine, LTRect
from pdfminer.pdfinterp import PDFContentParser, PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdftypes import PDFStream, dict_value, resolve1, stream_value
from pdfminer.psparser import PSEOF, PSKeyword, keyword_name, literal_name
from pdfminer.utils import apply_matrix_pt

from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    read_bounded_bytes,
    refusal,
    truncate_snippet,
)
from election_files.pdf_checks import (
    ExtractedPdf,
    PdfFillBox,
    PdfLine,
    PdfPageGeometry,
    PdfShadedBand,
    PdfWord,
    check_pdf_visible_chars,
    cluster_coords,
    group_chars_into_lines,
    is_pdf_bytes,
    pdf_device_color_to_rgb,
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

_ALLOWED_GS_KEYS = frozenset({"Type", "BM", "ca", "CA"})
_ALLOWED_PDF_OPS = frozenset(
    {
        "BDC",
        "BMC",
        "BT",
        "EMC",
        "ET",
        "G",
        "J",
        "Q",
        "RG",
        "S",
        "TD",
        "TJ",
        "T*",
        "Tc",
        "Td",
        "Tf",
        "Tj",
        "Tm",
        "W",
        "W*",
        "c",
        "cm",
        "f",
        "f*",
        "g",
        "gs",
        "h",
        "j",
        "l",
        "m",
        "n",
        "q",
        "re",
        "rg",
        "w",
    }
)
_ClipBox = tuple[float, float, float, float]


class _PdfWarningCapture(logging.Handler):
    """Capture ``pdfminer`` warning/error logs (e.g. corrupted stream data loss)."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _verify_page_flate_streams(
    pdf_page: PDFPage, *, filename: str, page_num: int, max_stream_bytes: int
) -> None:
    """Strictly verify ``FlateDecode`` streams while capping decompressed bytes."""
    contents = resolve1(pdf_page.contents)
    streams = contents if isinstance(contents, list) else [contents]
    for item in streams:
        obj = resolve1(item)
        if not isinstance(obj, PDFStream):
            continue
        flt = resolve1(obj.attrs.get("Filter"))
        flts = flt if isinstance(flt, list) else ([flt] if flt is not None else [])
        names = [literal_name(f) for f in flts]
        if names == ["FlateDecode"] and obj.rawdata is not None:
            try:
                decomp = zlib.decompressobj()
                chunk = decomp.decompress(obj.rawdata, max_stream_bytes + 1)
                if len(chunk) > max_stream_bytes or decomp.unconsumed_tail:
                    raise refusal(
                        "pdf_stream_size_limit",
                        f"{filename}:page {page_num}",
                        f"decompressed PDF stream exceeds limit {max_stream_bytes} bytes",
                    )
                tail = decomp.flush()
                if len(chunk) + len(tail) > max_stream_bytes:
                    raise refusal(
                        "pdf_stream_size_limit",
                        f"{filename}:page {page_num}",
                        f"decompressed PDF stream exceeds limit {max_stream_bytes} bytes",
                    )
            except zlib.error as exc:
                raise refusal(
                    "corrupted_pdf_stream",
                    f"{filename}:page {page_num}",
                    f"corrupted FlateDecode content stream: {exc}",
                ) from exc


class _StrictPdfDevice(PDFLayoutAnalyzer):
    """Layout device recording chars, filled shapes, thick strokes, and images in paint order."""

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
        self._filename, self._page_num, self._limits = filename, page_num, limits
        self._token_counter = token_counter
        self.current_clip: _ClipBox | None = None
        self.current_ncs = "DeviceGray"
        self.unsupported_gs: str | None = None
        self.paint_order = 0
        self.raw_chars: list[tuple[int, object, str]] = []
        self.filled_shapes: list[PdfFillBox] = []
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

    def _record_box(
        self,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        rgb: tuple[float, float, float] | None,
    ) -> None:
        self._bump_token()
        self.paint_order += 1
        self.filled_shapes.append((self.paint_order, x0, x1, y0, y1, rgb))

    def render_image(self, name: str, stream: Any) -> None:
        before = len(self.cur_item._objs)
        super().render_image(name, stream)
        target = self.cur_item._objs[-1] if len(self.cur_item._objs) > before else self.cur_item
        self._record_box(
            float(target.x0), float(target.x1), float(target.y0), float(target.y1), None
        )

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
            if isinstance(obj, LTCurve) and obj.fill:
                fill_rgb = pdf_device_color_to_rgb(obj.non_stroking_color, self.current_ncs)
                self._record_box(
                    float(obj.x0), float(obj.x1), float(obj.y0), float(obj.y1), fill_rgb
                )
                if (
                    isinstance(obj, LTRect)
                    and min(fill_rgb) < 0.95
                    and obj.width >= 100.0
                    and 5.0 <= obj.height <= 40.0
                ):
                    self.shaded_bands.append(
                        PdfShadedBand(x0=obj.x0, x1=obj.x1, y0=obj.y0, y1=obj.y1)
                    )
            if isinstance(obj, LTCurve) and obj.stroke:
                lw = float(getattr(obj, "linewidth", 0.0))
                if lw > 2.5:
                    pad = lw / 2.0
                    self._record_box(
                        float(obj.x0) - pad,
                        float(obj.x1) + pad,
                        float(obj.y0) - pad,
                        float(obj.y1) + pad,
                        None,
                    )


class _StrictPageInterpreter(PDFPageInterpreter):
    """PDF interpreter enforcing operator allowlist, nesting limits, and graphics state rules."""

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
        self._filename, self._page_num, self._limits = filename, page_num, limits
        self._clip_stack: list[_ClipBox | None] = [None]
        self._ncs_stack: list[str] = ["DeviceGray"]
        self._extgstates: dict[str, dict[Any, Any]] = {}

    def execute(self, streams: Sequence[object]) -> None:
        valid_streams: list[PDFStream] = []
        self.stream_ids.clear()
        for obj in streams:
            stream = stream_value(obj)
            if stream.objid is None or stream.objid in self.parent_stream_ids:
                continue
            valid_streams.append(stream)
            self.stream_ids.add(stream.objid)
        try:
            parser = PDFContentParser(valid_streams)
        except PSEOF:
            return
        while True:
            try:
                _, obj = parser.nextobject()
            except PSEOF:
                break
            if isinstance(obj, PSKeyword):
                op = keyword_name(obj)
                if op not in _ALLOWED_PDF_OPS and op not in {"Do", "Tr"}:
                    raise refusal(
                        "unsupported_pdf_operator",
                        f"{self._filename}:page {self._page_num}",
                        f"PDF operator {op!r} is not supported",
                    )
                method = "do_" + op.replace("*", "_a").replace('"', "_w").replace("'", "_q")
                if hasattr(self, method):
                    func = getattr(self, method)
                    nargs = func.__code__.co_argcount - 1
                    if nargs:
                        args = self.pop(nargs)
                        if len(args) == nargs:
                            func(*args)
                    else:
                        func()
            else:
                self.push(obj)

    def init_resources(self, resources: dict[object, object]) -> None:
        super().init_resources(resources)
        self._extgstates = {}
        if not resources:
            return
        res_dict = dict_value(resources)
        raw_gs = res_dict.get("ExtGState")
        if raw_gs is not None:
            for gsid, gs_ref in dict_value(raw_gs).items():
                resolved = resolve1(gs_ref)
                if isinstance(resolved, dict):
                    self._extgstates[str(gsid)] = resolved

    def _set_ncs(self, cs_name: str) -> None:
        self._ncs_stack[-1] = cs_name
        self._strict_device.current_ncs = cs_name

    def do_g(self, gray: Any) -> None:
        super().do_g(gray)
        self._set_ncs("DeviceGray")

    def do_rg(self, r: Any, g: Any, b: Any) -> None:
        super().do_rg(r, g, b)
        self._set_ncs("DeviceRGB")

    def do_BDC(self, tag: Any, props: Any) -> None:
        if literal_name(tag) == "OC":
            raise refusal(
                "unsupported_optional_content",
                f"{self._filename}:page {self._page_num}",
                "PDF optional-content layer (/OC) is not supported",
            )
        super().do_BDC(tag, props)

    def do_gs(self, name: Any) -> None:
        super().do_gs(name)
        gs_dict = self._extgstates.get(literal_name(name))
        if not gs_dict or self._strict_device.unsupported_gs is not None:
            return
        for key in gs_dict:
            if str(key) not in _ALLOWED_GS_KEYS:
                self._strict_device.unsupported_gs = f"PDF ExtGState key {key!r} is not supported"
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
        subtype = (
            literal_name(raw_xobj.attrs.get("Subtype")) if isinstance(raw_xobj, PDFStream) else ""
        )
        if subtype == "Form":
            raise refusal(
                "unsupported_form_object",
                f"{self._filename}:page {self._page_num}",
                f"PDF Form XObject {name!r} is not supported",
            )
        raise refusal(
            "unsupported_image_object",
            f"{self._filename}:page {self._page_num}",
            f"PDF XObject {name!r} (Subtype={subtype or 'unknown'}) is not supported",
        )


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
    warn_cap = _PdfWarningCapture()
    pdfminer_logger = logging.getLogger("pdfminer")
    pdfminer_logger.addHandler(warn_cap)

    try:
        rsrcmgr = PDFResourceManager()
        for pno, pdf_page in enumerate(PDFPage.get_pages(io.BytesIO(raw)), start=1):
            if pno > limits.max_rows:
                raise refusal(
                    "row_limit",
                    f"{filename}:page {pno}",
                    f"PDF page count exceeds row limit {limits.max_rows}",
                )
            annots = resolve1(pdf_page.annots)
            if annots:
                raise refusal(
                    "unsupported_pdf_annotation",
                    f"{filename}:page {pno}",
                    "PDF page annotations are not supported",
                )
            _verify_page_flate_streams(
                pdf_page,
                filename=filename,
                page_num=pno,
                max_stream_bytes=limits.max_pdf_stream_bytes,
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
            if warn_cap.messages:
                raise refusal(
                    "corrupted_pdf_stream",
                    f"{filename}:page {pno}",
                    f"PDF parser warning: {truncate_snippet(warn_cap.messages[0], max_chars=60)}",
                )
            visible_chars = [
                ch
                for ch in check_pdf_visible_chars(
                    device.raw_chars,
                    device.filled_shapes,
                    device.unsupported_gs,
                    filename=filename,
                    page=pno,
                )
                if isinstance(ch, LTChar)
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
    finally:
        pdfminer_logger.removeHandler(warn_cap)

    if not pages_out:
        raise refusal("empty_pdf", filename, "PDF contains no pages")
    return ExtractedPdf(sha256=sha256, pages=tuple(pages_out))
