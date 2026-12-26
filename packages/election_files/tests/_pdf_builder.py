"""Minimal pure-Python PDF 1.4 fixture builder for local election PDF tests.

Produces valid single- or multi-page PDF documents with positioned WinAnsi
Helvetica text, vertical/horizontal vector rules, and filled rectangles so
tests can exercise ``pdfminer.six`` geometry extraction, boundary straddling,
side boxes, hidden text, and limits without binary fixtures or external tools.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PdfPageSpec:
    """Drawing instructions for one synthetic PDF page."""

    width: float = 842.0
    height: float = 595.0
    ops: list[str] = field(default_factory=list)
    extra_resources: dict[str, str] = field(default_factory=dict)
    extra_objects: dict[str, bytes] = field(default_factory=dict)

    def add_text(
        self,
        x: float,
        y: float,
        text: str,
        *,
        size: float = 10.0,
        rgb: tuple[float, float, float] = (0.0, 0.0, 0.0),
        render_mode: int | None = None,
    ) -> None:
        """Paint ``text`` at ``(x, y)`` using WinAnsi-encoded Helvetica."""
        encoded = text.encode("cp1252")
        hex_str = encoded.hex().upper()
        r, g, b = rgb
        tr = f"{render_mode} Tr " if render_mode is not None else ""
        self.ops.append(
            f"q {r:.3f} {g:.3f} {b:.3f} rg BT {tr}/F1 {size:.2f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm <{hex_str}> Tj ET Q"
        )

    def add_raw_op(self, op: str) -> None:
        """Append a raw PDF content-stream operator line."""
        self.ops.append(op)

    def add_line(self, x0: float, y0: float, x1: float, y1: float, *, width: float = 0.5) -> None:
        """Stroke a straight vector line segment."""
        self.ops.append(f"q {width:.2f} w {x0:.2f} {y0:.2f} m {x1:.2f} {y1:.2f} l S Q")

    def add_filled_rect(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        *,
        rgb: tuple[float, float, float] = (0.85, 0.90, 0.96),
    ) -> None:
        """Paint a filled axis-aligned rectangle."""
        r, g, b = rgb
        self.ops.append(
            f"q {r:.3f} {g:.3f} {b:.3f} rg {x0:.2f} {y0:.2f} {x1 - x0:.2f} {y1 - y0:.2f} re f Q"
        )


def build_pdf_bytes(pages: list[PdfPageSpec]) -> bytes:
    """Serialize ``pages`` into a valid minimal PDF 1.4 byte stream."""
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add_obj(b"")  # placeholder 1
    pages_id = add_obj(b"")  # placeholder 2
    font_id = add_obj(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )

    page_ids: list[int] = []
    for spec in pages:
        extra_refs: dict[str, str] = {}
        for placeholder, obj_body in spec.extra_objects.items():
            oid = add_obj(obj_body)
            extra_refs[placeholder] = f"{oid} 0 R"
        res_parts = [f"/Font << /F1 {font_id} 0 R >>"]
        for res_key, res_val in spec.extra_resources.items():
            resolved = res_val
            for ph, ref in extra_refs.items():
                resolved = resolved.replace(ph, ref)
            res_parts.append(f"/{res_key} {resolved}")
        stream_bytes = ("\n".join(spec.ops) + "\n").encode("ascii")
        content_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"endstream"
        )
        page_dict = (
            f"<< /Type /Page /Parent {pages_id} 0 R "
            f"/MediaBox [0 0 {spec.width:.1f} {spec.height:.1f}] "
            f"/Resources << {' '.join(res_parts)} >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        page_ids.append(add_obj(page_dict))

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode(
        "ascii"
    )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)
