"""Reproducing tests for review_1 PDF findings H3, H4, M3-PDF, M4-PDF, M5, L8 and damaged PDF."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_pdf_table

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

INVENTED_ARS = "990770042042"

_GRID_XS = [20.0, 50.0, 170.0, 230.0, 290.0, 350.0, 410.0, 470.0, 530.0]


def _draw_grid_header(page: PdfPageSpec) -> None:
    for x in _GRID_XS:
        page.add_line(x, 300.0, x, 530.0)
    for x, t in [
        (175.0, "Wahlb."),
        (235.0, "Wähler"),
        (295.0, "Ungült."),
        (355.0, "Gültige"),
        (415.0, "ALP"),
        (475.0, "BVP"),
    ]:
        page.add_text(x, 510.0, t, size=9.0)
    for x, t in [
        (25.0, "Nr"),
        (55.0, "Bereich"),
        (175.0, "A"),
        (235.0, "B"),
        (295.0, "C"),
        (355.0, "D"),
        (415.0, "D1"),
        (475.0, "D2"),
    ]:
        page.add_text(x, 495.0, t, size=9.0)


def _draw_row(page: PdfPageSpec, y: float, vals: list[tuple[float, str]]) -> None:
    for x, t in vals:
        page.add_text(x, y, t, size=9.0)


def test_h3_white_background_painted_before_text_must_be_read(tmp_path: Path) -> None:
    """H3: white page background, white remark box, and white zebra band painted BEFORE text are visible."""
    # 1. White page background painted first, then table
    p1 = PdfPageSpec()
    p1.add_filled_rect(0.0, 0.0, 842.0, 595.0, rgb=(1.0, 1.0, 1.0))
    _draw_grid_header(p1)
    _draw_row(
        p1,
        475.0,
        [
            (28.0, "1"),
            (55.0, "Rathaus"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    _draw_row(
        p1,
        455.0,
        [
            (55.0, "Gesamt"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    # White remark box painted before remark text
    p1.add_filled_rect(40.0, 350.0, 350.0, 375.0, rgb=(1.0, 1.0, 1.0))
    p1.add_text(55.0, 360.0, "Hinweis: Nachzählung bestätigt.", size=9.0)

    f1 = tmp_path / "white_bg.pdf"
    f1.write_bytes(build_pdf_bytes([p1]))
    r1 = read_pdf_table(f1, key=INVENTED_ARS)
    assert len(r1.units) == 1
    assert r1.units[0].contests[0].turnout.entitled == 200
    assert any("Nachzählung bestätigt" in n.message for n in r1.notes)

    # 2. District row on a white zebra band, table without a total row
    p2 = PdfPageSpec()
    _draw_grid_header(p2)
    p2.add_filled_rect(20.0, 470.0, 530.0, 488.0, rgb=(1.0, 1.0, 1.0))
    _draw_row(
        p2,
        475.0,
        [
            (28.0, "1"),
            (55.0, "Rathaus"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    f2 = tmp_path / "white_zebra.pdf"
    f2.write_bytes(build_pdf_bytes([p2]))
    r2 = read_pdf_table(f2, key=INVENTED_ARS)
    assert len(r2.units) == 1
    assert r2.units[0].printed_name == "Rathaus"


def test_h4_districts_after_total_or_subtotal_are_never_silently_demoted_to_remarks(
    tmp_path: Path,
) -> None:
    """H4: total-first tables read all districts; page subtotal followed by more districts refuses or reads all."""
    # 1. Total row printed FIRST, then district row
    p_first = PdfPageSpec()
    _draw_grid_header(p_first)
    _draw_row(
        p_first,
        475.0,
        [
            (55.0, "Gesamt"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    _draw_row(
        p_first,
        455.0,
        [
            (28.0, "1"),
            (55.0, "Rathaus"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    f_first = tmp_path / "total_first.pdf"
    f_first.write_bytes(build_pdf_bytes([p_first]))
    r_first = read_pdf_table(f_first, key=INVENTED_ARS)
    assert len(r_first.units) == 1
    assert r_first.units[0].printed_name == "Rathaus"

    # 2. Page 1 has district 1 + page subtotal ("Summe"), page 2 has district 2 + grand total ("Gesamt")
    p1 = PdfPageSpec()
    _draw_grid_header(p1)
    _draw_row(
        p1,
        475.0,
        [
            (28.0, "1"),
            (55.0, "Rathaus"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    _draw_row(
        p1,
        455.0,
        [
            (55.0, "Summe"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    p2 = PdfPageSpec()
    _draw_grid_header(p2)
    _draw_row(
        p2,
        475.0,
        [
            (28.0, "2"),
            (55.0, "Schule"),
            (185.0, "300"),
            (245.0, "150"),
            (305.0, "6"),
            (365.0, "144"),
            (425.0, "80"),
            (485.0, "64"),
        ],
    )
    _draw_row(
        p2,
        455.0,
        [
            (55.0, "Gesamt"),
            (185.0, "500"),
            (245.0, "250"),
            (305.0, "10"),
            (365.0, "240"),
            (425.0, "140"),
            (485.0, "100"),
        ],
    )
    f_sub = tmp_path / "subtotal_then_more.pdf"
    f_sub.write_bytes(build_pdf_bytes([p1, p2]))
    with pytest.raises(ElectionFileError, match="multiple_total_rows"):
        read_pdf_table(f_sub, key=INVENTED_ARS)


def test_m3_pdf_checks_or_notes_entitled_share_empty_count_share_and_zero_entitled_turnout_share(
    tmp_path: Path,
) -> None:
    """M3 (PDF): share under A, share with empty count, and inline share with entitled==0 are noted."""
    # 1. Share under column A (77,7) + empty count cell with share (12,3)
    p = PdfPageSpec()
    _draw_grid_header(p)
    _draw_row(
        p,
        475.0,
        [
            (28.0, "1"),
            (55.0, "Rathaus"),
            (185.0, "200"),
            (245.0, "100"),
            (365.0, "100"),
            (425.0, "60"),
            (485.0, "40"),
        ],
    )
    _draw_row(
        p,
        460.0,
        [
            (55.0, "in %"),
            (185.0, "77,7"),
            (245.0, "50,0"),
            (305.0, "12,3"),
            (365.0, "100,0"),
            (425.0, "60,0"),
            (485.0, "40,0"),
        ],
    )
    f = tmp_path / "m3_pdf.pdf"
    f.write_bytes(build_pdf_bytes([p]))
    r = read_pdf_table(f, key=INVENTED_ARS)
    assert any("77,7" in n.message for n in r.notes), r.notes
    assert any("12,3" in n.message for n in r.notes), r.notes

    # 2. Inline Wahlbeteiligung share on a postal row where entitled == 0
    pm = PdfPageSpec(width=900.0, height=600.0)
    for x, t in [
        (50.0, "Wahlbezirk"),
        (260.0, "Wahlberechtigte"),
        (370.0, "Wähler"),
        (450.0, "Ungültige"),
        (530.0, "Gültige"),
        (610.0, "Weber"),
        (680.0, "Klein"),
        (745.0, "Wahlbeteiligung"),
    ]:
        pm.add_text(x, 540.0, t, size=10.0)
    for x, t in [
        (60.0, "B1"),
        (115.0, "Briefwahl"),
        (295.0, "0"),
        (380.0, "100"),
        (465.0, "0"),
        (540.0, "100"),
        (615.0, "60"),
        (685.0, "40"),
        (755.0, "99,99%"),
    ]:
        pm.add_text(x, 510.0, t, size=10.0)
    fm = tmp_path / "m3_pdf_zero_ent.pdf"
    fm.write_bytes(build_pdf_bytes([pm]))
    rm = read_pdf_table(fm, key=INVENTED_ARS)
    assert any("99,99%" in n.message for n in rm.notes), rm.notes


def test_m4_pdf_skips_render_mode_3_clipped_and_colored_cover_text(tmp_path: Path) -> None:
    """M4 (PDF): W n clipped text is skipped; 3 Tr and later coloured covers are refused."""

    def _base() -> PdfPageSpec:
        p = PdfPageSpec()
        _draw_grid_header(p)
        _draw_row(
            p,
            475.0,
            [
                (28.0, "1"),
                (55.0, "Rathaus"),
                (185.0, "200"),
                (245.0, "100"),
                (305.0, "4"),
                (365.0, "96"),
                (425.0, "60"),
                (485.0, "36"),
            ],
        )
        _draw_row(
            p,
            455.0,
            [
                (55.0, "Gesamt"),
                (185.0, "200"),
                (245.0, "100"),
                (305.0, "4"),
                (365.0, "96"),
                (425.0, "60"),
                (485.0, "36"),
            ],
        )
        return p

    # 1. Clipped-out text (clip rect [0, 0, 10, 10] excludes text at (55, 405)) is skipped
    p_clip = _base()
    hex_clip = b"CLIPPED_SECRET".hex().upper()
    p_clip.add_raw_op(f"q 0 0 10 10 re W n BT /F1 9 Tf 1 0 0 1 55 405 Tm <{hex_clip}> Tj ET Q")
    f_clip = tmp_path / "clipped.pdf"
    f_clip.write_bytes(build_pdf_bytes([p_clip]))
    r = read_pdf_table(f_clip, key=INVENTED_ARS)
    assert "CLIPPED_SECRET" not in " ".join(n.message for n in r.notes)

    # 2. Invisible text render mode (3 Tr) is refused
    p_mode3 = _base()
    p_mode3.add_text(55.0, 420.0, "OCR_INVISIBLE_LAYER", size=9.0, render_mode=3)
    f_mode3 = tmp_path / "mode3.pdf"
    f_mode3.write_bytes(build_pdf_bytes([p_mode3]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_render_mode\]"):
        read_pdf_table(f_mode3, key=INVENTED_ARS)

    # 3. Text covered by a LATER coloured (grey) opaque rectangle is refused with [covered_text]
    p_cov = _base()
    p_cov.add_text(55.0, 390.0, "COLOR_COVERED_SECRET", size=9.0)
    p_cov.add_filled_rect(45.0, 385.0, 260.0, 402.0, rgb=(0.5, 0.5, 0.5))
    f_cov = tmp_path / "covered.pdf"
    f_cov.write_bytes(build_pdf_bytes([p_cov]))
    with pytest.raises(ElectionFileError, match=r"\[covered_text\]"):
        read_pdf_table(f_cov, key=INVENTED_ARS)


def test_m5_pdf_preamble_remark_above_header_is_preserved_as_note(tmp_path: Path) -> None:
    """M5: remark text printed above the PDF table header is preserved in a source_remark note."""
    p = PdfPageSpec()
    p.add_text(55.0, 560.0, "Gemeindewahl 2018", size=12.0)
    p.add_text(55.0, 540.0, "Hinweis: Bezirk 1 wurde am 3.6. neu ausgezählt.", size=9.0)
    _draw_grid_header(p)
    _draw_row(
        p,
        475.0,
        [
            (28.0, "1"),
            (55.0, "Rathaus"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    f = tmp_path / "preamble_remark.pdf"
    f.write_bytes(build_pdf_bytes([p]))
    r = read_pdf_table(f, key=INVENTED_ARS)
    assert any("neu ausgezählt" in n.message for n in r.notes), r.notes


def test_l8_empty_cell_in_pdf_total_row_refuses_reading(tmp_path: Path) -> None:
    """L8: an empty cell in the printed total row for a populated numeric column ends the reading."""
    p = PdfPageSpec()
    _draw_grid_header(p)
    _draw_row(
        p,
        475.0,
        [
            (28.0, "1"),
            (55.0, "Rathaus"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    # Total row leaves Wahlb. (A) blank while printing the rest!
    _draw_row(
        p,
        455.0,
        [
            (55.0, "Gesamt"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ],
    )
    f = tmp_path / "missing_total_cell.pdf"
    f.write_bytes(build_pdf_bytes([p]))
    with pytest.raises(ElectionFileError, match=r"column_sum_mismatch|missing_total_cell"):
        read_pdf_table(f, key=INVENTED_ARS)


def test_damaged_pdf_is_refused_with_pdf_parse_error(tmp_path: Path) -> None:
    """A truncated/corrupted PDF file raises ElectionFileError."""
    p = tmp_path / "damaged.pdf"
    p.write_bytes(b"%PDF-1.7\n1 0 obj\n<< /broken ")
    with pytest.raises(ElectionFileError, match=r"pdf_parse_error|empty_pdf"):
        read_pdf_table(p, key=INVENTED_ARS)
