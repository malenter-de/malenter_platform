"""Unit tests for decisions-2 M3 and M4 (PDF strict allowlist, [covered_text], [unsupported_form_object]).

Every paint construct outside what the archived real PDFs use is refused by
rule name, page, and place rather than approximated with opacity, blend, or
shape arithmetic.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_pdf_table

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "010990001001"


def _hex(text: str) -> str:
    return text.encode("cp1252").hex().upper()


def _base_gridded_page(*, total_entitled: str = "200") -> PdfPageSpec:
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(30.0, 560.0, "Gemeindewahl am 06.05.2018", size=12.0)
    page.add_text(30.0, 540.0, "Endergebnis", size=11.0)
    for x in (20.0, 50.0, 180.0, 250.0, 320.0, 390.0, 460.0, 530.0):
        page.add_line(x, 420.0, x, 520.0)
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
        page.add_text(x, 470.0, t, size=9.0)
    for x, t in [
        (65.0, "Gesamt"),
        (195.0, total_entitled),
        (265.0, "100"),
        (335.0, "100"),
        (405.0, "60"),
        (475.0, "40"),
    ]:
        page.add_text(x, 450.0, t, size=9.0)
    return page


@pytest.mark.parametrize(
    "case",
    [
        "yellow_highlight_ca03",
        "multiply_highlight",
        "evenodd_frame",
        "opaque_white_rect",
        "filled_polygon",
        "filled_curve",
        "image_xobject",
    ],
)
def test_m3_pdf_refuses_any_later_fill_or_image_over_text(tmp_path: Path, case: str) -> None:
    """M3: any fill or image painted after text it overlaps ends reading with [covered_text]."""
    page = _base_gridded_page(total_entitled="999")
    if case == "yellow_highlight_ca03":
        page.extra_objects["__GS__"] = b"<< /Type /ExtGState /ca 0.3 /CA 0.3 >>"
        page.extra_resources["ExtGState"] = "<< /GSHi __GS__ >>"
        page.add_raw_op("q /GSHi gs 1 1 0 rg 50 444 480 20 re f Q")
    elif case == "multiply_highlight":
        page.extra_objects["__GS__"] = b"<< /Type /ExtGState /BM /Multiply /ca 1 /CA 1 >>"
        page.extra_resources["ExtGState"] = "<< /GSMul __GS__ >>"
        page.add_raw_op("q /GSMul gs 1 1 0 rg 50 444 480 20 re f Q")
    elif case == "evenodd_frame":
        # Even-odd frame: outer rect + inner cutout around Gesamt row
        page.add_raw_op("q 0.8 0.8 0.8 rg 45 442 490 24 re 55 446 470 16 re f* Q")
    elif case == "opaque_white_rect":
        page.add_filled_rect(50.0, 444.0, 530.0, 464.0, rgb=(1.0, 1.0, 1.0))
    elif case == "filled_polygon":
        page.add_text(25.0, 350.0, "Bezirk 1 nachgezaehlt", size=9.0)
        page.add_raw_op("q 1 1 1 rg 15 340 m 200 340 l 210 370 l 15 370 l h f Q")
    elif case == "filled_curve":
        page.add_text(25.0, 350.0, "Bezirk 1 nachgezaehlt", size=9.0)
        page.add_raw_op(
            "q 1 1 1 rg 15 340 m 100 338 180 338 200 340 c 202 355 202 365 200 370 c "
            "100 372 50 372 15 370 c h f Q"
        )
    elif case == "image_xobject":
        page.extra_objects["__IMG__"] = (
            b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 "
            b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n\xff\nendstream"
        )
        page.extra_resources["XObject"] = "<< /Im1 __IMG__ >>"
        page.add_text(25.0, 350.0, "Bezirk 1 nachgezaehlt", size=9.0)
        page.add_raw_op("q 200 0 0 30 15 340 cm /Im1 Do Q")

    p = tmp_path / f"cover_{case}.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError) as exc_info:
        read_pdf_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    if case == "image_xobject":
        assert "[unsupported_image_object]" in msg
        assert "page 1" in msg
    else:
        assert "[covered_text]" in msg
        assert "page 1" in msg
        assert "y=" in msg


def test_m3_pdf_refuses_later_highlight_over_remark(tmp_path: Path) -> None:
    """M3: a yellow highlight painted after a remark ends the reading with [covered_text]."""
    page = _base_gridded_page()
    page.extra_objects["__GS__"] = b"<< /Type /ExtGState /ca 0.3 /CA 0.3 >>"
    page.extra_resources["ExtGState"] = "<< /GSHi __GS__ >>"
    page.add_text(25.0, 350.0, "Bezirk 2 wurde neu ausgezaehlt", size=9.0)
    page.add_raw_op("q /GSHi gs 1 1 0 rg 20 344 260 18 re f Q")

    p = tmp_path / "remark_highlight.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError, match=r"\[covered_text\].*page 1.*y="):
        read_pdf_table(p, key=NEUBURG_ARS)


def test_m3_pdf_accepts_earlier_shaded_band_under_text(tmp_path: Path) -> None:
    """Real-file shaded row band painted BEFORE text stays accepted."""
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(30.0, 560.0, "Gemeindewahl am 06.05.2018", size=12.0)
    page.add_text(30.0, 540.0, "Endergebnis", size=11.0)
    for x in (20.0, 50.0, 180.0, 250.0, 320.0, 390.0, 460.0, 530.0):
        page.add_line(x, 420.0, x, 520.0)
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
    # Earlier shaded background painted BEFORE the district row text
    page.add_filled_rect(20.0, 464.0, 530.0, 482.0, rgb=(0.9, 0.9, 0.9))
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
        (65.0, "Gesamt"),
        (195.0, "200"),
        (265.0, "100"),
        (335.0, "100"),
        (405.0, "60"),
        (475.0, "40"),
    ]:
        page.add_text(x, 450.0, t, size=9.0)

    p = tmp_path / "earlier_band.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    r = read_pdf_table(p, key=NEUBURG_ARS)
    assert r.printed_totals[0].contests[0].turnout.entitled == 200


@pytest.mark.parametrize(
    ("form_name", "stream_body"),
    [
        ("FmEmpty", b""),
        ("FmLogo", b"0 0 10 10 re f"),
    ],
)
def test_m4_pdf_refuses_form_xobject_with_rule_page_and_name(
    tmp_path: Path, form_name: str, stream_body: bytes
) -> None:
    """M4: any PDF Form XObject ends reading with [unsupported_form_object], page and name."""
    page = _base_gridded_page()
    page.extra_objects["__FORM__"] = (
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 20 20] "
        + f"/Length {len(stream_body)} >>\nstream\n".encode("ascii")
        + stream_body
        + b"\nendstream"
    )
    page.extra_resources["XObject"] = f"<< /{form_name} __FORM__ >>"
    page.add_raw_op(f"q 1 0 0 1 700 540 cm /{form_name} Do Q")

    p = tmp_path / f"form_{form_name}.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError) as exc_info:
        read_pdf_table(p, key=NEUBURG_ARS)
    msg = str(exc_info.value)
    assert "[unsupported_form_object]" in msg
    assert "page 1" in msg
    assert form_name in msg
    assert "TypeError" not in msg and "pdf_parse_error" not in msg


@pytest.mark.parametrize("mode", [1, 2, 3, 7])
def test_pdf_refuses_unused_text_render_modes(tmp_path: Path, mode: int) -> None:
    """Non-default PDF text render modes (Tr != 0) are refused with [unsupported_render_mode]."""
    page = _base_gridded_page()
    page.add_text(25.0, 350.0, "TEXT_MODE", size=9.0, render_mode=mode)
    p = tmp_path / f"mode_{mode}.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError, match=rf"\[unsupported_render_mode\].*page 1.*{mode}"):
        read_pdf_table(p, key=NEUBURG_ARS)


@pytest.mark.parametrize("space_kind", ["sep_black", "sep_spot", "lab"])
def test_pdf_refuses_unused_color_spaces(tmp_path: Path, space_kind: str) -> None:
    """Non-device PDF colour spaces (/Separation, /Lab) are refused with [unsupported_color_space]."""
    page = _base_gridded_page()
    if space_kind == "sep_black":
        page.extra_objects["__FN__"] = b"<< /FunctionType 2 /Domain [0 1] /C0 [1] /C1 [0] /N 1 >>"
        page.extra_resources["ColorSpace"] = "<< /CS1 [/Separation /Black /DeviceGray __FN__] >>"
        page.add_raw_op(
            f"q /CS1 cs 1 scn BT /F1 9 Tf 1 0 0 1 25 350 Tm <{_hex('Sep black')}> Tj ET Q"
        )
    elif space_kind == "sep_spot":
        page.extra_objects["__FN__"] = (
            b"<< /FunctionType 2 /Domain [0 1] /C0 [1 1 1] /C1 [1 0.5 0] /N 1 >>"
        )
        page.extra_resources["ColorSpace"] = (
            "<< /CS1 [/Separation /SpotOrange /DeviceRGB __FN__] >>"
        )
        page.add_raw_op(f"q /CS1 cs 0.8 scn BT /F1 9 Tf 1 0 0 1 25 350 Tm <{_hex('Spot')}> Tj ET Q")
    else:
        page.extra_resources["ColorSpace"] = (
            "<< /CS1 [/Lab << /WhitePoint [0.9505 1.0 1.0890] >>] >>"
        )
        page.add_raw_op(
            f"q /CS1 cs 50 0 0 scn BT /F1 9 Tf 1 0 0 1 25 350 Tm <{_hex('Lab')}> Tj ET Q"
        )
    p = tmp_path / f"cs_{space_kind}.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_pdf_operator\].*page 1"):
        read_pdf_table(p, key=NEUBURG_ARS)


@pytest.mark.parametrize(
    ("kind", "expected_code"),
    [
        ("alpha0_text", "unsupported_graphics_state"),
        ("multiply_no_overlap", "unsupported_graphics_state"),
        ("white_text", "unsupported_text_color"),
    ],
)
def test_pdf_refuses_unsupported_extgstate_and_white_text(
    tmp_path: Path, kind: str, expected_code: str
) -> None:
    """Non-Normal /BM, /ca != 1, and white text are refused by rule name and page."""
    page = _base_gridded_page()
    if kind == "alpha0_text":
        page.extra_objects["__GS__"] = b"<< /Type /ExtGState /ca 0.0 /CA 0.0 >>"
        page.extra_resources["ExtGState"] = "<< /GS0 __GS__ >>"
        page.add_raw_op(
            f"q /GS0 gs 0 g BT /F1 9 Tf 1 0 0 1 25 350 Tm <{_hex('Alpha zero')}> Tj ET Q"
        )
    elif kind == "multiply_no_overlap":
        page.extra_objects["__GS__"] = b"<< /Type /ExtGState /BM /Multiply /ca 1 /CA 1 >>"
        page.extra_resources["ExtGState"] = "<< /GSMul __GS__ >>"
        page.add_raw_op("q /GSMul gs 0.9 0.9 0.9 rg 20 100 100 20 re f Q")
    else:
        page.add_text(25.0, 350.0, "WHITE_TEXT", size=9.0, rgb=(1.0, 1.0, 1.0))
    p = tmp_path / f"gs_{kind}.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError, match=rf"\[{expected_code}\].*page 1"):
        read_pdf_table(p, key=NEUBURG_ARS)
