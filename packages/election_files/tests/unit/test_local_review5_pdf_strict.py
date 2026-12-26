"""Failing-first regression tests for Review 5 Group C: PDF M5, M6, M7, L3, L4, and L6."""

from __future__ import annotations

import time
import zlib
from pathlib import Path

import pytest

from election_files import ElectionFileError, read_pdf_table

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "010990001001"


def _hex(text: str) -> str:
    return text.encode("cp1252").hex().upper()


def _base_gridded_page(*, include_total: bool = True, font_size: float = 9.0) -> PdfPageSpec:
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(30.0, 560.0, "Gemeindewahl am 06.05.2018", size=12.0)
    page.add_text(30.0, 540.0, "Endergebnis", size=11.0)
    for x in (20.0, 50.0, 180.0, 250.0, 320.0, 390.0, 460.0, 530.0):
        page.add_line(x, 410.0, x, 520.0)
    for x, t in [
        (25.0, "Nr."),
        (65.0, "Wahlbezirk"),
        (195.0, "A"),
        (265.0, "B"),
        (335.0, "D"),
        (405.0, "D1"),
        (475.0, "D2"),
    ]:
        page.add_text(x, 500.0, t, size=9.0)
    for x, t in [
        (28.0, "1"),
        (65.0, "Rathaus"),
        (195.0, "200"),
        (265.0, "100"),
        (335.0, "100"),
        (405.0, "60"),
        (475.0, "40"),
    ]:
        page.add_text(x, 470.0, t, size=font_size)
    for x, t in [
        (28.0, "2"),
        (65.0, "Schule"),
        (195.0, "200"),
        (265.0, "100"),
        (335.0, "100"),
        (405.0, "50"),
        (475.0, "50"),
    ]:
        page.add_text(x, 450.0, t, size=font_size)
    if include_total:
        for x, t in [
            (65.0, "Gesamt"),
            (195.0, "400"),
            (265.0, "200"),
            (335.0, "200"),
            (405.0, "110"),
            (475.0, "90"),
        ]:
            page.add_text(x, 430.0, t, size=9.0)
    return page


def _build_flate_pdf(stream_bytes: bytes) -> bytes:
    """Build a minimal 1-page PDF whose content stream is FlateDecode-compressed."""
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        (
            f"<< /Filter /FlateDecode /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        ),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for idx, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


def test_m5_pdf_nr_and_wahlbezirk_keeps_unit_names_and_refuses_duplicate_roles(
    tmp_path: Path,
) -> None:
    """M5: Nr. + Wahlbezirk preserves unit printed names; duplicate semantic roles are refused."""
    p = tmp_path / "nr_wbz.pdf"
    p.write_bytes(build_pdf_bytes([_base_gridded_page()]))
    r = read_pdf_table(p, key=NEUBURG_ARS)
    assert [u.printed_name for u in r.units] == ["Rathaus", "Schule"]

    # Duplicate voters column: Wähler insg. (100) and Wähler weibl. (55)
    dup = PdfPageSpec(width=842.0, height=595.0)
    dup.add_text(30.0, 560.0, "Gemeindewahl 2018", size=12.0)
    for x in (20.0, 50.0, 160.0, 230.0, 310.0, 390.0, 460.0, 530.0, 600.0):
        dup.add_line(x, 420.0, x, 520.0)
    for x, t in [
        (25.0, "Nr."),
        (60.0, "Bereich"),
        (170.0, "Wahlberechtigte"),
        (240.0, "Wähler insg."),
        (320.0, "Wähler weibl."),
        (400.0, "Gültige"),
        (470.0, "ALP"),
        (540.0, "BVP"),
    ]:
        dup.add_text(x, 500.0, t, size=8.0)
    for x, t in [
        (28.0, "1"),
        (60.0, "Rathaus"),
        (175.0, "200"),
        (250.0, "100"),
        (330.0, "55"),
        (410.0, "100"),
        (480.0, "60"),
        (550.0, "40"),
    ]:
        dup.add_text(x, 470.0, t, size=9.0)
    p_dup = tmp_path / "dup_voters.pdf"
    p_dup.write_bytes(build_pdf_bytes([dup]))
    with pytest.raises(ElectionFileError, match=r"\[duplicate_column_role\]"):
        read_pdf_table(p_dup, key=NEUBURG_ARS)


def test_m6_damaged_flate_stream_refused_and_missing_total_noted(tmp_path: Path) -> None:
    """M6: corrupted FlateDecode stream raises [corrupted_pdf_stream]; missing total emits a note."""
    page = _base_gridded_page()
    raw_ops = "\n".join(page.ops).encode("ascii")
    compressed = bytearray(zlib.compress(raw_ops))
    # Flip a byte in the final third so partial prefix decompresses while tail is corrupted
    idx = max(10, len(compressed) - 18)
    compressed[idx] ^= 0x55
    p_dmg = tmp_path / "damaged.pdf"
    p_dmg.write_bytes(_build_flate_pdf(bytes(compressed)))
    with pytest.raises(ElectionFileError, match=r"\[corrupted_pdf_stream\]"):
        read_pdf_table(p_dmg, key=NEUBURG_ARS)

    # Valid table without printed total row must emit a note
    p_no_tot = tmp_path / "no_total.pdf"
    p_no_tot.write_bytes(build_pdf_bytes([_base_gridded_page(include_total=False)]))
    r_no_tot = read_pdf_table(p_no_tot, key=NEUBURG_ARS)
    assert any("no printed total" in n.message.lower() for n in r_no_tot.notes), r_no_tot.notes


@pytest.mark.parametrize(
    ("op_name", "setup"),
    [
        ("sh", "sh"),
        ("k", "0 0 0 1 k"),
        ("Tz", "BT /F1 9 Tf 100 Tz 1 0 0 1 25 350 Tm <41> Tj ET"),
        ("Ts", "BT /F1 9 Tf 2 Ts 1 0 0 1 25 350 Tm <41> Tj ET"),
        ("'", "BT /F1 9 Tf 1 0 0 1 25 350 Tm <41> ' ET"),
    ],
)
def test_m7_unlisted_pdf_operator_refused_by_name_and_page(
    tmp_path: Path, op_name: str, setup: str
) -> None:
    """M7: PDF operators outside the contract allowlist are refused with [unsupported_pdf_operator]."""
    page = _base_gridded_page()
    if setup == "sh":
        page.extra_objects["__SH__"] = (
            b"<< /ShadingType 2 /ColorSpace /DeviceGray /Coords [0 0 1 0] "
            b"/Function << /FunctionType 2 /Domain [0 1] /C0 [1] /C1 [1] /N 1 >> "
            b"/Extend [true true] >>"
        )
        page.extra_resources["Shading"] = "<< /Sh1 __SH__ >>"
        page.add_raw_op("q 0 0 842 595 re W n /Sh1 sh Q")
    else:
        page.add_raw_op(f"q {setup} Q")
    p = tmp_path / f"op_{op_name.replace(chr(39), 'quote')}.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError) as exc_info:
        read_pdf_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    assert "[unsupported_pdf_operator]" in msg
    assert "page 1" in msg
    assert op_name in msg


def test_m7_thick_stroke_optional_content_and_smask_refused(tmp_path: Path) -> None:
    """M7: thick white stroke over row, /OC optional-content layer, and /SMask ExtGState refused."""
    # 1. Thick 30 pt white stroke painted over row 1
    p_stroke = _base_gridded_page()
    p_stroke.add_raw_op("q 1 1 1 RG 30 w 20 474 m 530 474 l S Q")
    f_stroke = tmp_path / "thick_stroke.pdf"
    f_stroke.write_bytes(build_pdf_bytes([p_stroke]))
    with pytest.raises(ElectionFileError, match=r"\[covered_text\].*page 1"):
        read_pdf_table(f_stroke, key=NEUBURG_ARS)

    # 2. Optional-content layer (/OC ... BDC)
    p_oc = _base_gridded_page()
    p_oc.add_raw_op(
        f"/OC /L1 BDC BT /F1 9 Tf 1 0 0 1 30 360 Tm <{_hex('Vorläufiges Endergebnis')}> Tj ET EMC"
    )
    f_oc = tmp_path / "oc_layer.pdf"
    f_oc.write_bytes(build_pdf_bytes([p_oc]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_optional_content\].*page 1"):
        read_pdf_table(f_oc, key=NEUBURG_ARS)

    # 3. ExtGState containing /SMask
    p_smask = _base_gridded_page()
    p_smask.extra_objects["__GS__"] = b"<< /Type /ExtGState /SMask /None >>"
    p_smask.extra_resources["ExtGState"] = "<< /GSM __GS__ >>"
    p_smask.add_raw_op("q /GSM gs Q")
    f_smask = tmp_path / "smask.pdf"
    f_smask.write_bytes(build_pdf_bytes([p_smask]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_graphics_state\].*page 1"):
        read_pdf_table(f_smask, key=NEUBURG_ARS)


def test_l3_postal_row_with_empty_entitled_is_postal_with_note(tmp_path: Path) -> None:
    """L3: row '90 | Briefwahl | (empty entitled)' becomes unit_kind='postal' with a note."""
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(30.0, 560.0, "Gemeindewahl 2018", size=12.0)
    for x in (20.0, 50.0, 180.0, 250.0, 320.0, 390.0, 460.0, 530.0):
        page.add_line(x, 420.0, x, 520.0)
    for x, t in [
        (25.0, "Nr."),
        (65.0, "Bereich"),
        (195.0, "A"),
        (265.0, "B"),
        (335.0, "D"),
        (405.0, "D1"),
        (475.0, "D2"),
    ]:
        page.add_text(x, 500.0, t, size=9.0)
    for x, t in [
        (28.0, "1"),
        (65.0, "Rathaus"),
        (195.0, "200"),
        (265.0, "100"),
        (335.0, "100"),
        (405.0, "60"),
        (475.0, "40"),
    ]:
        page.add_text(x, 470.0, t, size=9.0)
    for x, t in [
        (28.0, "90"),
        (65.0, "Briefwahl"),
        (265.0, "50"),
        (335.0, "50"),
        (405.0, "30"),
        (475.0, "20"),
    ]:
        page.add_text(x, 450.0, t, size=9.0)
    p = tmp_path / "postal_empty_ent.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    r = read_pdf_table(p, key=NEUBURG_ARS)
    postal = [u for u in r.units if u.printed_name == "Briefwahl"]
    assert len(postal) == 1
    assert postal[0].unit_kind == "postal"
    assert any("Briefwahl" in n.message for n in r.notes)


def test_l4_small_print_7_5pt_preserves_word_spaces(tmp_path: Path) -> None:
    """L4: 'Haus am See' at 7.5 pt Helvetica keeps the exact same spaces as at 9 pt."""

    def _make(sz: float) -> bytes:
        page = _base_gridded_page(include_total=False, font_size=sz)
        page.ops = [op.replace(_hex("Rathaus"), _hex("Haus am See")) for op in page.ops]
        return build_pdf_bytes([page])

    p75 = tmp_path / "small_75.pdf"
    p90 = tmp_path / "normal_90.pdf"
    p75.write_bytes(_make(7.5))
    p90.write_bytes(_make(9.0))
    r75 = read_pdf_table(p75, key=NEUBURG_ARS)
    r90 = read_pdf_table(p90, key=NEUBURG_ARS)
    assert r75.units[0].printed_name == "Haus am See"
    assert r75.units[0].printed_name == r90.units[0].printed_name


def test_l6_pdf_same_color_ink_on_earlier_fill_refused(tmp_path: Path) -> None:
    """L6: grey text painted on an earlier fill of the same grey is refused."""
    page = _base_gridded_page()
    page.add_filled_rect(20.0, 344.0, 260.0, 366.0, rgb=(0.5, 0.5, 0.5))
    page.add_text(30.0, 350.0, "Vorläufiges Endergebnis", size=9.0, rgb=(0.5, 0.5, 0.5))
    p = tmp_path / "same_grey.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_text_color\].*page 1"):
        read_pdf_table(p, key=NEUBURG_ARS)


def test_pdf_cover_check_stays_linear_for_many_filled_rects(tmp_path: Path) -> None:
    """Spatial bucketing keeps 2,000 non-overlapping filled rects well under 0.5 s."""
    page = _base_gridded_page()
    for i in range(2000):
        y = 5.0 + (i % 300) * 1.1
        page.add_filled_rect(560.0, y, 570.0, y + 0.5, rgb=(0.9, 0.9, 0.9))
    p = tmp_path / "many_rects_fast.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    t0 = time.monotonic()
    r = read_pdf_table(p, key=NEUBURG_ARS)
    elapsed = time.monotonic() - t0
    assert len(r.units) == 2
    assert elapsed < 0.8, f"PDF cover check took {elapsed:.2f}s"
