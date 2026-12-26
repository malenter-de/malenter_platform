"""The text of a PDF page as lines of positioned words, with broken fonts repaired.

A font embedded without a ToUnicode map gives pdfminer no characters, only
glyph numbers, which it reports as `(cid:N)`. Where the font kept its own
glyph order, a glyph map of the full font (`glyphs/<family>.json`, written by
the repository's `scripts/glyph_maps.py`) turns each number back into its
character. The repair is per font: a character from a font that has its map,
or that pdfminer could decode, is left as it is. A glyph number no map
covers becomes U+FFFD and is counted, so a page that could not be read whole
says so.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LTChar, LTComponent, LTContainer, LTCurve, LTPage, LTRect
from pdfminer.pdfcolor import PDFColorSpace
from pdfminer.pdfdevice import PDFDevice
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdffont import PDFFont, PDFUnicodeNotDefined
from pdfminer.pdfinterp import PDFGraphicState, PDFPageInterpreter, PDFResourceManager, PDFStackT
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import PDFStream, dict_value, list_value, resolve1
from pdfminer.psparser import PSLiteral, literal_name
from pdfminer.utils import Matrix, PathSegment, apply_matrix_pt

from budget_pdf.outlines import (
    OutlinePage,
    decode_outline_page,
    extract_outline_page,
    learn_alphabet,
)

CID = re.compile(r"^\(cid:(\d+)\)$")
SUBSET = re.compile(r"^[A-Z]{6}\+")
# A page whose filled, unstroked Bézier curves far outnumber its text-layer
# characters (at least a hundred curves, and more than twice as many curves as
# non-whitespace characters) draws its text as vector outlines regardless of
# how long its page-number footer or header is.
OUTLINED_MIN_CURVES = 100
UNKNOWN = "�"


@dataclass(frozen=True)
class Char:
    """One character with its box, in PDF points from the page's bottom left."""

    text: str
    x0: float
    x1: float
    y0: float
    y1: float

    @property
    def size(self) -> float:
        """The height of the character's box, about its font size."""
        return self.y1 - self.y0


@dataclass
class Word:
    """Characters that stand together on one line."""

    text: str
    x0: float
    x1: float
    y0: float
    y1: float

    @property
    def centre(self) -> float:
        """The word's horizontal centre."""
        return (self.x0 + self.x1) / 2


@dataclass
class Line:
    """Words that share a baseline, left to right."""

    words: list[Word]

    @property
    def y0(self) -> float:
        """The bottom of the line's lowest word."""
        return min(w.y0 for w in self.words)

    @property
    def y1(self) -> float:
        """The top of the line's highest word."""
        return max(w.y1 for w in self.words)

    @property
    def text(self) -> str:
        """The words joined by single spaces."""
        return " ".join(w.text for w in self.words)


def _has_written_columns(page_lines: list[Line]) -> bool:
    """Return whether the text layer already contains a table's column-number line."""
    for line in page_lines:
        texts = [w.text.rstrip(",") for w in line.words]
        if len(texts) >= 4 and texts == [str(n) for n in range(1, len(texts) + 1)]:
            return True
    return False


@dataclass
class Page:
    """The lines of one page, top to bottom."""

    number: int
    lines: list[Line]
    unknown: int = 0
    repaired: int = 0
    fonts: set[str] = field(default_factory=set)
    curves: int = 0
    decoded: bool = False
    alphabet_size: int = 0
    dropped_shapes: list[tuple[str, ...]] = field(default_factory=list)

    @property
    def outlined(self) -> bool:
        """Whether the page draws its text as filled curves rather than characters."""
        if self.decoded or _has_written_columns(self.lines):
            return False
        characters = sum(len(word.text) for line in self.lines for word in line.words)
        return self.curves >= OUTLINED_MIN_CURVES and characters * 2 < self.curves


def family(fontname: str) -> str:
    """Return a PDF font's family: no subset prefix, no style.

    `DXCYXR+LiberationSans-Bold` and `LiberationSans,Italic` are both
    `LiberationSans`.
    """
    return re.split(r"[-,]", SUBSET.sub("", fontname), maxsplit=1)[0]


@cache
def glyph_map(name: str) -> dict[int, str] | None:
    """Return the glyph map of a font family, or None if the package has none."""
    resource = files("budget_pdf").joinpath("glyphs", f"{name}.json")
    if not resource.is_file():
        return None
    glyphs = json.loads(resource.read_text(encoding="utf-8"))["glyphs"]
    return {int(gid): char for gid, char in glyphs.items()}


def decode(text: str, fontname: str) -> tuple[str, bool]:
    """Return a character as it reads and whether it was repaired.

    Args:
        text: What pdfminer reports: the character, or `(cid:N)`.
        fontname: The name of the font it was set in.

    Returns:
        The character, U+FFFD where no glyph map knows it, and True where a
        glyph map supplied it.
    """
    match = CID.match(text)
    if match is None:
        return text, False
    mapping = glyph_map(family(fontname))
    if mapping is None:
        return UNKNOWN, False
    char = mapping.get(int(match.group(1)))
    return (char, True) if char is not None else (UNKNOWN, False)


def chars(component: LTComponent) -> Iterator[LTChar]:
    """Yield every character of a layout object, inside figures too."""
    if isinstance(component, LTChar):
        yield component
    elif isinstance(component, LTContainer):
        for child in component:
            yield from chars(child)


def curve_count(component: LTComponent) -> int:
    """Count filled, unstroked Bézier curves in a layout object, excluding lines and rectangles."""
    if type(component) is LTCurve:
        return 1 if component.fill and not component.stroke else 0
    if isinstance(component, LTContainer):
        return sum(curve_count(child) for child in component)
    return 0


def lines(page_chars: Iterable[Char]) -> list[Line]:
    """Group characters into lines and words.

    A character joins a line when its vertical centre lies within a third of
    its height of the line's; it starts a new word after a space or a gap of
    more than a fifth of its height.
    """
    rows: list[tuple[float, list[Char]]] = []
    for char in sorted(page_chars, key=lambda c: -(c.y0 + c.y1)):
        middle = (char.y0 + char.y1) / 2
        if rows and abs(rows[-1][0] - middle) <= char.size / 3:
            rows[-1][1].append(char)
        else:
            rows.append((middle, [char]))
    result = []
    for _, row in rows:
        words: list[Word] = []
        last: Char | None = None
        for char in sorted(row, key=lambda c: c.x0):
            if char.text.isspace():
                last = None
                continue
            gap = char.x0 - last.x1 if last else None
            if words and gap is not None and gap <= char.size / 5:
                word = words[-1]
                word.text += char.text
                word.x1 = max(word.x1, char.x1)
                word.y0, word.y1 = min(word.y0, char.y0), max(word.y1, char.y1)
            else:
                words.append(Word(char.text, char.x0, char.x1, char.y0, char.y1))
            last = char
        if words:
            result.append(Line(words))
    return result


def _is_light_color(ncolor: object, ncs_name: str | None) -> bool:
    """Return whether a fill color is white or near-white background shading."""
    if ncs_name == "DeviceGray":
        value = ncolor[0] if isinstance(ncolor, (tuple, list)) and ncolor else ncolor
        return isinstance(value, (int, float)) and value >= 0.9
    if ncs_name == "DeviceRGB" and isinstance(ncolor, (tuple, list)) and len(ncolor) == 3:
        return all(isinstance(v, (int, float)) and v >= 0.9 for v in ncolor)
    if ncs_name == "DeviceCMYK" and isinstance(ncolor, (tuple, list)) and len(ncolor) == 4:
        return all(isinstance(v, (int, float)) and v <= 0.1 for v in ncolor)
    return False


class _ClippingInterpreter(PDFPageInterpreter):
    """PDF page interpreter tracking clipping bounds and fill opacity/blend state."""

    def __init__(self, rsrcmgr: PDFResourceManager, device: _VisiblePageAggregator) -> None:
        super().__init__(rsrcmgr, device)
        self.state_stack: list[
            tuple[tuple[float, float, float, float] | None, float, str | None]
        ] = []
        self.clip_box: tuple[float, float, float, float] | None = None
        self.fill_alpha: float = 1.0
        self.blend_mode: str | None = None

    @property
    def opaque_fill(self) -> bool:
        """Whether the current non-stroking fill paints opaquely over underlying content."""
        return self.fill_alpha >= 0.99 and self.blend_mode in (None, "Normal", "Compatible")

    def do_q(self) -> None:
        self.state_stack.append((self.clip_box, self.fill_alpha, self.blend_mode))
        super().do_q()

    def do_Q(self) -> None:
        super().do_Q()
        if self.state_stack:
            self.clip_box, self.fill_alpha, self.blend_mode = self.state_stack.pop()
        else:
            self.clip_box, self.fill_alpha, self.blend_mode = None, 1.0, None

    def do_gs(self, name: PDFStackT) -> None:
        ext_gstate = dict_value(dict_value(self.resources).get("ExtGState"))
        spec = dict_value(ext_gstate.get(literal_name(name)))
        if spec:
            if "ca" in spec:
                ca = resolve1(spec["ca"])
                if isinstance(ca, (int, float)):
                    self.fill_alpha = float(ca)
            if "BM" in spec:
                bm = resolve1(spec["BM"])
                if isinstance(bm, list) and bm:
                    bm = bm[0]
                self.blend_mode = literal_name(bm) if isinstance(bm, PSLiteral) else None
        super().do_gs(name)

    def _update_clip(self) -> None:
        if not self.curpath:
            return
        xs: list[float] = []
        ys: list[float] = []
        for seg in self.curpath:
            pts = seg[1:]
            for idx in range(0, len(pts) - 1, 2):
                x, y = apply_matrix_pt(self.ctm, (pts[idx], pts[idx + 1]))
                xs.append(x)
                ys.append(y)
        if not xs:
            return
        box = (min(xs), min(ys), max(xs), max(ys))
        if self.clip_box is None:
            self.clip_box = box
        else:
            self.clip_box = (
                max(self.clip_box[0], box[0]),
                max(self.clip_box[1], box[1]),
                min(self.clip_box[2], box[2]),
                min(self.clip_box[3], box[3]),
            )

    def do_W(self) -> None:
        self._update_clip()
        super().do_W()

    def do_W_a(self) -> None:
        self._update_clip()
        super().do_W_a()


class _VisiblePageAggregator(PDFPageAggregator):
    """Layout aggregator recording character and filled-rectangle paint order."""

    def __init__(self, rsrcmgr: PDFResourceManager) -> None:
        super().__init__(rsrcmgr, laparams=None)
        self.interpreter: _ClippingInterpreter | None = None
        self.char_events: list[tuple[int, LTChar, tuple[float, float, float, float] | None]] = []
        self.cover_rects: list[tuple[int, float, float, float, float]] = []
        self._seq = 0

    def begin_page(self, page: PDFPage, ctm: Matrix) -> None:
        self.char_events = []
        self.cover_rects = []
        self._seq = 0
        super().begin_page(page, ctm)

    def render_char(
        self,
        matrix: Matrix,
        font: PDFFont,
        fontsize: float,
        scaling: float,
        rise: float,
        cid: int,
        ncs: PDFColorSpace,
        graphicstate: PDFGraphicState,
    ) -> float:
        adv = super().render_char(matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate)
        if self.cur_item is not None and self.cur_item._objs:
            last = self.cur_item._objs[-1]
            if isinstance(last, LTChar):
                clip = self.interpreter.clip_box if self.interpreter is not None else None
                self.char_events.append((self._seq, last, clip))
                self._seq += 1
        return adv

    def paint_path(
        self,
        gstate: PDFGraphicState,
        stroke: bool,
        fill: bool,
        evenodd: bool,
        path: Sequence[PathSegment],
    ) -> None:
        before = len(self.cur_item._objs) if self.cur_item is not None else 0
        super().paint_path(gstate, stroke, fill, evenodd, path)
        opaque = self.interpreter is None or self.interpreter.opaque_fill
        if fill and opaque and self.cur_item is not None:
            for obj in self.cur_item._objs[before:]:
                if (
                    isinstance(obj, LTRect)
                    and (obj.x1 - obj.x0) >= 8.0
                    and (obj.y1 - obj.y0) >= 6.0
                ):
                    self.cover_rects.append((self._seq, obj.x0, obj.y0, obj.x1, obj.y1))
                    self._seq += 1


def _extract_visible_pages(
    path: Path, wanted: list[int] | None
) -> Iterator[tuple[int, LTPage, list[LTChar]]]:
    """Yield `(page_number, layout, visible_chars)` for each requested PDF page."""
    rsrcmgr = PDFResourceManager()
    device = _VisiblePageAggregator(rsrcmgr)
    interpreter = _ClippingInterpreter(rsrcmgr, device)
    device.interpreter = interpreter
    wanted_set = None if wanted is None else set(wanted)
    with path.open("rb") as handle:
        parser = PDFParser(handle)
        document = PDFDocument(parser)
        for index, pdf_page in enumerate(PDFPage.create_pages(document)):
            if wanted_set is not None and index not in wanted_set:
                continue
            interpreter.state_stack = []
            interpreter.clip_box = None
            interpreter.fill_alpha = 1.0
            interpreter.blend_mode = None
            interpreter.process_page(pdf_page)
            layout = device.get_result()
            visible: list[LTChar] = []
            covers = device.cover_rects
            for seq, char, clip in device.char_events:
                if _is_light_color(char.graphicstate.ncolor, getattr(char.ncs, "name", None)):
                    continue
                cx = (char.x0 + char.x1) / 2
                cy = (char.y0 + char.y1) / 2
                if clip is not None and not (clip[0] <= cx <= clip[2] and clip[1] <= cy <= clip[3]):
                    continue
                if any(
                    cseq > seq and x0 <= cx <= x1 and y0 <= cy <= y1
                    for cseq, x0, y0, x1, y1 in covers
                ):
                    continue
                visible.append(char)
            yield index + 1, layout, visible


def read_pages(path: Path, numbers: Iterable[int] | None = None) -> Iterator[Page]:
    """Read a PDF's pages as lines of words, decoding outlined form pages from curves.

    Written pages stream out unchanged until an outlined page is encountered.
    When a document holds outlined pages, a per-document shape alphabet is
    learned from known places on the written and outlined form pages, outlined
    form tables are decoded into lines of positioned words, and outlined pages
    that hold no form table remain `outlined`.

    Characters painted in white or pale background shading, clipped outside
    the active PDF clipping path, or painted over by a subsequent opaque
    filled rectangle are skipped so hidden spreadsheet text does not mix with
    visible labels or units.

    When `numbers` selects a subset of pages, the alphabet is learned only from
    the requested pages: a subset without the document's written pages or
    sibling outlined pages may leave characters unknown (`U+FFFD`) that a
    full-document read learns, never guessing them.

    Args:
        path: The PDF.
        numbers: The pages to read, counted from 1; all when None.

    Yields:
        Each page in order with its lines and how many characters were repaired
        or stayed unknown.
    """
    wanted = None if numbers is None else sorted({n - 1 for n in numbers})
    written_pages: list[Page] = []
    buffered: list[tuple[Page, OutlinePage | None]] = []
    outlined_seen = False

    for number, layout, visible_chars in _extract_visible_pages(path, wanted):
        page = Page(number=number, lines=[])
        found = []
        for raw in visible_chars:
            text, repaired = decode(raw.get_text(), raw.fontname)
            page.fonts.add(raw.fontname)
            page.repaired += repaired
            page.unknown += text == UNKNOWN
            found.append(Char(text, raw.x0, raw.x1, raw.y0, raw.y1))
        page.curves = curve_count(layout)
        page.lines = lines(found)

        if page.outlined:
            outlined_seen = True
            buffered.append((page, extract_outline_page(number, layout, page.curves)))
        else:
            written_pages.append(page)
            if outlined_seen:
                buffered.append((page, None))
            else:
                yield page

    if not buffered:
        return

    outline_pages = [op for _, op in buffered if op is not None]
    alphabet = learn_alphabet(written_pages, outline_pages)
    for page, op in buffered:
        if op is None:
            yield page
            continue
        decoded = decode_outline_page(op, alphabet)
        if decoded is None:
            yield page
            continue
        word_lines, unknown = decoded
        page_lines = [
            Line([Word(text, x0, x1, y0, y1) for text, x0, x1, y0, y1 in words])
            for words in word_lines
        ]
        yield Page(
            number=page.number,
            lines=page_lines,
            unknown=unknown,
            curves=page.curves,
            decoded=True,
            alphabet_size=alphabet.size,
            dropped_shapes=list(alphabet.dropped),
        )


_BT_ET_OR_TF_OR_DO_RE = re.compile(
    rb"(?:^|[\s\r\n])BT[\s\r\n].*?[\s\r\n]ET(?=$|[\s\r\n])"
    rb"|/[^\s/\[\]()<>]+\s+[\d.\-]+\s+Tf"
    rb"|/[^\s/\[\]()<>]+\s+Do\b",
    re.DOTALL,
)


class _FastTextDevice(PDFDevice):
    """Minimal pdfminer device collecting only decoded Unicode text for page pre-scanning."""

    def __init__(self, rsrcmgr: PDFResourceManager) -> None:
        super().__init__(rsrcmgr)
        self.chunks: list[str] = []

    def render_string(
        self,
        textstate: Any,
        seq: Any,
        ncs: Any,
        graphicstate: Any,
    ) -> None:
        del ncs, graphicstate
        font = textstate.font
        if font is None:
            return
        fontname = getattr(font, "fontname", "")
        for obj in seq:
            if isinstance(obj, bytes):
                for cid in font.decode(obj):
                    try:
                        ch = font.to_unichr(cid)
                    except PDFUnicodeNotDefined:
                        continue
                    repaired, _ = decode(ch, fontname)
                    self.chunks.append(repaired)
        self.chunks.append(" ")


def scan_pages_matching_tokens(
    path: Path,
    tokens: Sequence[str],
    *,
    neighbor_radius: int = 1,
) -> tuple[int, list[int], list[tuple[int, str]]]:
    """Scan every page's text blocks without rendering vector paths to locate matching pages.

    Returns ``(total_pages, candidate_page_numbers, unreadable_pages)`` where
    ``candidate_page_numbers`` includes ``±neighbor_radius`` adjacent pages
    around each match, and ``unreadable_pages`` records ``(page_no, reason)``
    for pages carrying no text layer or heavily undecodable glyphs so callers
    can surface scan-only gaps when no headings match.
    """
    lowered = tuple(tok.lower() for tok in tokens)
    nospace = tuple(tok.replace(" ", "") for tok in lowered)

    hits: list[int] = []
    unreadable: list[tuple[int, str]] = []
    total_pages = 0
    with path.open("rb") as handle:
        document = PDFDocument(PDFParser(handle))
        rsrcmgr = PDFResourceManager()
        device = _FastTextDevice(rsrcmgr)
        interpreter = PDFPageInterpreter(rsrcmgr, device)
        for page_no, pdf_page in enumerate(PDFPage.create_pages(document), start=1):
            total_pages = page_no
            if pdf_page.contents is None:
                unreadable.append(
                    (
                        page_no,
                        "no readable holdings overview found; page has no readable text layer (raster scan)",
                    )
                )
                continue
            raw_parts = []
            for stream_ref in list_value(pdf_page.contents):
                resolved = resolve1(stream_ref)
                if hasattr(resolved, "get_data"):
                    raw_parts.append(resolved.get_data())
            if not raw_parts:
                unreadable.append(
                    (
                        page_no,
                        "no readable holdings overview found; page has no readable text layer (raster scan)",
                    )
                )
                continue
            blocks = _BT_ET_OR_TF_OR_DO_RE.findall(b"\n".join(raw_parts))
            if not blocks:
                unreadable.append(
                    (
                        page_no,
                        "no readable holdings overview found; page has no readable text layer (raster scan)",
                    )
                )
                continue
            filtered = b"\n".join(blocks)
            stream = PDFStream({}, filtered)
            stream.set_objid(1, 0)
            device.chunks.clear()
            interpreter.init_state((1, 0, 0, 1, 0, 0))
            interpreter.init_resources(pdf_page.resources)
            interpreter.execute([stream])
            raw_text = "".join(device.chunks)
            if not raw_text.strip():
                unreadable.append(
                    (
                        page_no,
                        "no readable holdings overview found; page has no readable text layer (raster scan)",
                    )
                )
                continue
            if raw_text.count(UNKNOWN) >= 10:
                unreadable.append(
                    (
                        page_no,
                        "no readable holdings overview found; page contains undecodable font glyphs",
                    )
                )
            txt = raw_text.lower()
            txt_ns = "".join(txt.split())
            if any(tok in txt for tok in lowered) or any(tok in txt_ns for tok in nospace):
                hits.append(page_no)

    if not hits:
        return total_pages, [], unreadable

    candidates: set[int] = set()
    for pno in hits:
        for delta in range(-neighbor_radius, neighbor_radius + 1):
            neighbor = pno + delta
            if 1 <= neighbor <= total_pages:
                candidates.add(neighbor)
    return total_pages, sorted(candidates), unreadable


def find_pages_matching_tokens(
    path: Path,
    tokens: Sequence[str],
    *,
    neighbor_radius: int = 1,
) -> tuple[int, list[int]]:
    """Return ``(total_pages, candidate_page_numbers)`` for pages matching ``tokens``."""
    total_pages, candidates, _unreadable = scan_pages_matching_tokens(
        path, tokens, neighbor_radius=neighbor_radius
    )
    return total_pages, candidates
