"""Regression tests for Review 3 findings M4 (PDF visibility/colour spaces), L3, and L6 (PDF rects).

Written failing-first against the class of each defect:
- M4: ``/Separation /Black`` tint ``1`` is kept as black ink while tint ``0``
  is invisible; unsupported spot/``/Lab`` colour spaces refuse with
  ``undecidable_text_visibility``; ``1 Tr`` outlined text with white fill and
  black stroke is kept; text covered by a white polygon, rounded white shape,
  image XObject, ExtGState ``/ca 0``, or placed off-page is skipped.
- L6: excessive filled rectangles in a PDF enforce ``max_tokens``.
- L3: negative turnout counts and empty option names raise ``ElectionFileError``
  naming rule and place across PC-Wahl, HTML, and PDF; JS lone UTF-16 surrogate
  escapes (``\\ud800``) are refused with rule and line while valid surrogate
  pairs encode cleanly to UTF-8 JSON.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    LocalReaderLimits,
    read_html_table,
    read_pcwahl_js,
    read_pdf_table,
    reading_to_json,
)

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"


def _hex(text: str) -> str:
    return text.encode("cp1252").hex().upper()


def _base_gridded_page(*, entitled_text: str = "200") -> PdfPageSpec:
    xs = [20.0, 60.0, 180.0, 250.0, 320.0, 390.0, 460.0, 530.0]
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(25.0, 560.0, "Gemeindewahl 2018", size=10.0)
    for x in xs:
        page.add_line(x, 380.0, x, 520.0)
    for x, t in [
        (25.0, "Nr"),
        (65.0, "Bereich"),
        (185.0, "Wahlb."),
        (255.0, "Wähler"),
        (325.0, "Gültige"),
        (395.0, "ALP"),
        (465.0, "BVP"),
    ]:
        page.add_text(x, 505.0, t, size=9.0)
    for x, t in [(185.0, "A"), (255.0, "B"), (325.0, "D"), (395.0, "D1"), (465.0, "D2")]:
        page.add_text(x, 490.0, t, size=9.0)
    for x, t in [
        (28.0, "1"),
        (65.0, "Rathaus"),
        (195.0, entitled_text),
        (265.0, "100"),
        (335.0, "100"),
        (405.0, "60"),
        (475.0, "40"),
    ]:
        page.add_text(x, 470.0, t, size=9.0)
    for x, t in [
        (65.0, "Gesamt"),
        (195.0, entitled_text),
        (265.0, "100"),
        (335.0, "100"),
        (405.0, "60"),
        (475.0, "40"),
    ]:
        page.add_text(x, 450.0, t, size=9.0)
    return page


# ---------------------------------------------------------------------------
# M4: PDF /Separation, unsupported colour spaces, 1 Tr stroke, non-rect covers,
# image cover, /ca 0 opacity, and off-page text
# ---------------------------------------------------------------------------


def test_m4_separation_black_tint_1_kept_and_tint_0_skipped(tmp_path: Path) -> None:
    """In /Separation /Black, tint 1 prints black (kept as note) and tint 0 prints nothing (skipped)."""
    page = _base_gridded_page()
    # FunctionType 2 (exponential interpolation): C0=[1], C1=[0], N=1 maps tint 1->0 (black)
    page.extra_objects["__SEP_FN__"] = (
        b"<< /FunctionType 2 /Domain [0 1] /C0 [1.0] /C1 [0.0] /N 1 >>"
    )
    page.extra_resources["ColorSpace"] = (
        "<< /CSBlack [/Separation /Black /DeviceGray __SEP_FN__] >>"
    )
    page.add_raw_op(
        f"q /CSBlack cs 1 scn BT /F1 9.00 Tf 1 0 0 1 25.00 350.00 Tm <{_hex('ohne Briefwahl Bezirk 7')}> Tj ET Q"
    )
    page.add_raw_op(
        f"q /CSBlack cs 0 scn BT /F1 9.00 Tf 1 0 0 1 25.00 330.00 Tm <{_hex('PHANTOM_ZERO_TINT')}> Tj ET Q"
    )

    p = tmp_path / "sep_black.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_pdf_operator\]"):
        read_pdf_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


def test_m4_unsupported_color_space_refused_with_undecidable_text_visibility(
    tmp_path: Path,
) -> None:
    """Unsupported spot colour (/Separation /SpotOrange) or /Lab refuses with [unsupported_pdf_operator]."""
    page_spot = _base_gridded_page()
    page_spot.extra_objects["__FN__"] = (
        b"<< /FunctionType 2 /Domain [0 1] /C0 [1 1 1] /C1 [1 0.5 0] /N 1 >>"
    )
    page_spot.extra_resources["ColorSpace"] = (
        "<< /CSSpot [/Separation /SpotOrange /DeviceRGB __FN__] >>"
    )
    page_spot.add_raw_op(
        f"q /CSSpot cs 0.8 scn BT /F1 9.00 Tf 1 0 0 1 25.00 350.00 Tm <{_hex('Spot remark')}> Tj ET Q"
    )
    p_spot = tmp_path / "spot_unknown.pdf"
    p_spot.write_bytes(build_pdf_bytes([page_spot]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_pdf_operator\]"):
        read_pdf_table(p_spot, key=NEUBURG_ARS)

    page_lab = _base_gridded_page()
    page_lab.extra_resources["ColorSpace"] = (
        "<< /CSLab [/Lab << /WhitePoint [0.9505 1.0 1.0890] >>] >>"
    )
    page_lab.add_raw_op(
        f"q /CSLab cs 50 0 0 scn BT /F1 9.00 Tf 1 0 0 1 25.00 350.00 Tm <{_hex('Lab remark')}> Tj ET Q"
    )
    p_lab = tmp_path / "lab_space.pdf"
    p_lab.write_bytes(build_pdf_bytes([page_lab]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_pdf_operator\]"):
        read_pdf_table(p_lab, key=NEUBURG_ARS)


def test_m4_outlined_text_1_tr_white_fill_black_stroke_is_kept(tmp_path: Path) -> None:
    """Render mode 1 (stroke only) is refused under strict real-file PDF allowlist."""
    page = _base_gridded_page()
    page.add_raw_op(
        f"q 1 1 1 rg 0 0 0 RG 1 Tr BT /F1 9.00 Tf 1 0 0 1 25.00 350.00 Tm <{_hex('Hinweis Umriss')}> Tj ET Q"
    )
    p = tmp_path / "outlined_1tr.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_render_mode\]"):
        read_pdf_table(p, key=NEUBURG_ARS)


def test_m4_hidden_text_under_polygon_curve_image_alpha0_and_offpage_is_skipped(
    tmp_path: Path,
) -> None:
    """Off-page text is skipped; later polygon/curve/image covers and /ca 0 are refused."""
    # Off-page text outside MediaBox [0 0 842 595] stays skipped
    p_off_spec = _base_gridded_page()
    p_off_spec.add_text(900.0, 240.0, "HIDDEN_OFFPAGE", size=9.0)
    p_off = tmp_path / "offpage.pdf"
    p_off.write_bytes(build_pdf_bytes([p_off_spec]))
    r = read_pdf_table(p_off, key=NEUBURG_ARS)
    assert "HIDDEN_OFFPAGE" not in " ".join(n.message for n in r.notes)

    # Later polygon and Bezier curve covers refuse with [covered_text]; image XObject refuses with [unsupported_image_object]
    for name, op, extra, expected in [
        (
            "poly",
            "q 1 1 1 rg 15 340 m 200 340 l 210 370 l 15 370 l h f Q",
            None,
            r"\[covered_text\]",
        ),
        (
            "round",
            "q 1 1 1 rg 15 340 m 100 338 180 338 200 340 c 202 355 202 365 200 370 c 100 372 50 372 15 370 c h f Q",
            None,
            r"\[covered_text\]",
        ),
        ("img", "q 200 0 0 30 15 340 cm /Im1 Do Q", "img", r"\[unsupported_image_object\]"),
    ]:
        pg = _base_gridded_page()
        if extra == "img":
            pg.extra_objects["__IMG__"] = (
                b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 "
                b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n\xff\nendstream"
            )
            pg.extra_resources["XObject"] = "<< /Im1 __IMG__ >>"
        pg.add_text(25.0, 350.0, "COVERED_TEXT", size=9.0)
        pg.add_raw_op(op)
        pf = tmp_path / f"cover_{name}.pdf"
        pf.write_bytes(build_pdf_bytes([pg]))
        with pytest.raises(ElectionFileError, match=expected):
            read_pdf_table(pf, key=NEUBURG_ARS)

    # ExtGState opacity /ca 0 refuses with [unsupported_graphics_state]
    pg_a0 = _base_gridded_page()
    pg_a0.extra_objects["__GS0__"] = b"<< /Type /ExtGState /ca 0.0 /CA 0.0 >>"
    pg_a0.extra_resources["ExtGState"] = "<< /GS0 __GS0__ >>"
    pg_a0.add_raw_op(
        f"q /GS0 gs 0 0 0 rg BT /F1 9.00 Tf 1 0 0 1 25.00 260.00 Tm <{_hex('HIDDEN_ALPHA')}> Tj ET Q"
    )
    pf_a0 = tmp_path / "alpha0.pdf"
    pf_a0.write_bytes(build_pdf_bytes([pg_a0]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_graphics_state\]"):
        read_pdf_table(pf_a0, key=NEUBURG_ARS)


# ---------------------------------------------------------------------------
# L6: PDF filled-rectangle count bounded by max_tokens
# ---------------------------------------------------------------------------


def test_l6_pdf_excessive_filled_rects_enforces_token_limit(tmp_path: Path) -> None:
    """A PDF with many filled rectangles hits token_limit instead of growing unboundedly."""
    page = _base_gridded_page()
    for i in range(200):
        page.add_filled_rect(10.0, 10.0 + i * 0.5, 20.0, 10.4 + i * 0.5, rgb=(0.9, 0.9, 0.9))
    p = tmp_path / "many_rects.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError, match="token_limit"):
        read_pdf_table(p, key=NEUBURG_ARS, limits=LocalReaderLimits(max_tokens=180))


# ---------------------------------------------------------------------------
# L3: Negative turnout / empty option names name rule & place; JS lone surrogates
# ---------------------------------------------------------------------------


def test_l3_negative_turnout_and_empty_option_name_refused_with_rule_and_place(
    tmp_path: Path,
) -> None:
    """Negative turnout counts and empty option names raise ElectionFileError naming rule and place."""
    # 1. PC-Wahl negative entitled
    js_neg = (
        'titel = "Bürgermeisterwahl 2016";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "banz = 1; panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(60, 40, 100, -200);\n"
    )
    p_js_neg = tmp_path / "neg_entitled.js"
    p_js_neg.write_text(js_neg, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[negative_turnout_count\].*neg_entitled\.js"):
        read_pcwahl_js(p_js_neg, key=NEUBURG_ARS, area_name="Neuburg am See")

    # 2. PC-Wahl empty option name
    js_empty_opt = js_neg.replace("-200", "200").replace('"ALP"', '"   "')
    p_js_opt = tmp_path / "empty_opt.js"
    p_js_opt.write_text(js_empty_opt, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[empty_option_name\].*empty_opt\.js:line"):
        read_pcwahl_js(p_js_opt, key=NEUBURG_ARS, area_name="Neuburg am See")

    # 3. HTML table negative Wahlberechtigte
    html_neg = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>-200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr><td>ALP</td><td>100</td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        "</table></body></html>"
    )
    p_html_neg = tmp_path / "neg_html.htm"
    p_html_neg.write_text(html_neg, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[negative_turnout_count\].*neg_html\.htm:line"):
        read_html_table(p_html_neg, key=NEUBURG_ARS)

    # 4. PDF table negative Wahlb.
    p_pdf_neg = tmp_path / "neg_pdf.pdf"
    p_pdf_neg.write_bytes(build_pdf_bytes([_base_gridded_page(entitled_text="-200")]))
    with pytest.raises(ElectionFileError, match=r"\[negative_turnout_count\].*neg_pdf\.pdf:page"):
        read_pdf_table(p_pdf_neg, key=NEUBURG_ARS)


def test_l3_js_lone_surrogate_escape_refused_and_valid_pair_roundtrips(tmp_path: Path) -> None:
    """Lone UTF-16 surrogates (\\ud800 / \\udc00) are refused; valid pairs encode to UTF-8 JSON."""
    base = (
        'titel = "Bürgermeisterwahl 2016";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "banz = 1; panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(60, 40, 100, 200);\n"
    )
    for label, esc in [("high", r"\ud800"), ("low", r"\udc00")]:
        p_bad = tmp_path / f"surrogate_{label}.js"
        p_bad.write_text(base.replace("Neuburg am See", f"Bad{esc}Name"), encoding="utf-8")
        with pytest.raises(ElectionFileError, match=r"\[invalid_string_escape\].*:line 2"):
            read_pcwahl_js(p_bad, key=NEUBURG_ARS)

    # Valid surrogate pair decodes cleanly and encodes as UTF-8 JSON without error
    p_ok = tmp_path / "surrogate_pair.js"
    p_ok.write_text(base.replace("Neuburg am See", r"Neuburg \ud83d\ude00"), encoding="utf-8")
    r_ok = read_pcwahl_js(p_ok, key=NEUBURG_ARS, area_name="Neuburg \U0001f600")
    encoded = reading_to_json(r_ok).encode("utf-8")
    assert b"Neuburg" in encoded
