"""Reproducing tests for review_2 findings M2, M3 (visibility), M5 (optional HTML tags), and L5."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_html_table, read_pdf_table

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

INVENTED_ARS = "990770042042"
_GRID_XS = [20.0, 50.0, 170.0, 230.0, 290.0, 350.0, 410.0, 470.0, 530.0]


def _draw_grid_header(page: PdfPageSpec) -> None:
    for x in _GRID_XS:
        page.add_line(x, 320.0, x, 530.0)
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


def test_m2_pdf_white_text_on_earlier_dark_band_is_visible(tmp_path: Path) -> None:
    """M2 (PDF): white ink on an earlier dark band is read, so a wrong total sum is caught."""

    def make_pdf(total_entitled: str) -> bytes:
        p = PdfPageSpec()
        _draw_grid_header(p)
        for x, t in [
            (28.0, "1"),
            (55.0, "Rathaus"),
            (185.0, "200"),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ]:
            p.add_text(x, 475.0, t, size=9.0)
        # Dark blue band painted BEFORE white text
        p.add_filled_rect(20.0, 450.0, 530.0, 468.0, rgb=(0.0, 0.2, 0.4))
        for x, t in [
            (55.0, "Gesamt"),
            (185.0, total_entitled),
            (245.0, "100"),
            (305.0, "4"),
            (365.0, "96"),
            (425.0, "60"),
            (485.0, "36"),
        ]:
            p.add_text(x, 455.0, t, size=9.0, rgb=(1.0, 1.0, 1.0))
        return build_pdf_bytes([p])

    p_bad = tmp_path / "white_dark_bad.pdf"
    p_bad.write_bytes(make_pdf("999"))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_text_color\]"):
        read_pdf_table(p_bad, key=INVENTED_ARS)

    p_ok = tmp_path / "white_dark_ok.pdf"
    p_ok.write_bytes(make_pdf("200"))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_text_color\]"):
        read_pdf_table(p_ok, key=INVENTED_ARS)


def test_m2_html_white_ink_on_dark_ancestor_bgcolor_is_visible(tmp_path: Path) -> None:
    """M2 (HTML): white ink (even inside <tr bgcolor='#003366'>) is refused under strict allowlist."""
    doc = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr bgcolor='#003366'><td style='color:white'>ALP</td><td style='color:#fff'>60</td></tr>"
        "<tr><td>BVP</td><td>40</td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        "</table></body></html>"
    )
    p = tmp_path / "white_on_dark.htm"
    p.write_text(doc, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p, key=INVENTED_ARS)


def test_m3_pdf_render_mode_7_row_is_invisible(tmp_path: Path) -> None:
    """M3 (PDF): text in render mode 7 (clip only) must not be read as a district or note."""
    p = PdfPageSpec()
    _draw_grid_header(p)
    for x, t in [
        (28.0, "1"),
        (55.0, "Rathaus"),
        (185.0, "200"),
        (245.0, "100"),
        (305.0, "4"),
        (365.0, "96"),
        (425.0, "60"),
        (485.0, "36"),
    ]:
        p.add_text(x, 475.0, t, size=9.0)
    # Phantom district in render mode 7
    for x, t in [
        (28.0, "3"),
        (55.0, "PHANTOM"),
        (185.0, "200"),
        (245.0, "100"),
        (305.0, "4"),
        (365.0, "96"),
        (425.0, "60"),
        (485.0, "36"),
    ]:
        p.add_text(x, 455.0, t, size=9.0, render_mode=7)
    f = tmp_path / "mode7.pdf"
    f.write_bytes(build_pdf_bytes([p]))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_render_mode\]"):
        read_pdf_table(f, key=INVENTED_ARS)


@pytest.mark.parametrize("color_val", ["#FFFFFF", "white", "#fff"])
def test_m3_html_font_color_white_hides_row(tmp_path: Path, color_val: str) -> None:
    """M3 (HTML): <font color='#FFFFFF'> or color='white' is refused under strict allowlist."""
    doc = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr><td>ALP</td><td>60</td></tr>"
        "<tr><td>BVP</td><td>40</td></tr>"
        f"<tr><td><font color='{color_val}'>HID</font></td>"
        f"<td><font color='{color_val}'>50</font></td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        "</table></body></html>"
    )
    p = tmp_path / "font_white.htm"
    p.write_text(doc, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p, key=INVENTED_ARS)


def test_m5_html_optional_closing_tags_give_identical_reading(tmp_path: Path) -> None:
    """M5: HTML tables omitting optional </td>, </th>, </tr>, </tbody> give identical readings."""
    closed = (
        "<html><body><table>"
        "<thead><tr><th>Gemeindewahl 2008</th></tr>"
        "<tr><th></th><th>Anzahl</th><th>in %</th></tr></thead>"
        "<tbody>"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td><td>50,0%</td></tr>"
        "<tr><td>Ungültig</td><td>0</td><td>0,0%</td></tr>"
        "<tr><td>Gültig</td><td>100</td><td>100,0%</td></tr>"
        "<tr><td>ALP</td><td>60</td><td>60,0%</td></tr>"
        "<tr><td>CVP</td><td>7</td><td>7,0%</td></tr>"
        "<tr><td>BVP</td><td>33</td><td>33,0%</td></tr>"
        "</tbody>"
        "<tfoot><tr><td>Gesamt</td><td>100</td><td>100,0%</td></tr></tfoot>"
        "</table></body></html>"
    )
    unclosed = (
        "<html><body><table>"
        "<thead><tr><th>Gemeindewahl 2008"
        "<tr><th><th>Anzahl<th>in %"
        "<tbody>"
        "<tr><td>Wahlberechtigte<td>200<td>"
        "<tr><td>Wähler/-innen<td>100<td>50,0%"
        "<tr><td>Ungültig<td>0<td>0,0%"
        "<tr><td>Gültig<td>100<td>100,0%"
        "<tr><td>ALP<td>60<td>60,0%"
        "<tr><td>CVP<td>7<td>7,0%"
        "<tr><td>BVP<td>33<td>33,0%"
        "<tfoot><tr><td>Gesamt<td>100<td>100,0%"
        "</table></body></html>"
    )
    p_closed = tmp_path / "closed.htm"
    p_unclosed = tmp_path / "unclosed.htm"
    p_closed.write_text(closed, encoding="utf-8")
    p_unclosed.write_text(unclosed, encoding="utf-8")

    r_closed = read_html_table(p_closed, key=INVENTED_ARS)
    r_unclosed = read_html_table(p_unclosed, key=INVENTED_ARS)
    assert [o.printed_name for o in r_unclosed.contests[0].options] == [
        o.printed_name for o in r_closed.contests[0].options
    ]
    assert (
        r_unclosed.printed_totals[0].contests[0].votes
        == r_closed.printed_totals[0].contests[0].votes
    )
    assert (
        r_unclosed.printed_totals[0].contests[0].turnout
        == r_closed.printed_totals[0].contests[0].turnout
    )


def test_l5_html_seats_only_option_and_media_print_not_hidden(tmp_path: Path) -> None:
    """L5: row with seats but empty votes stays in options/seats; @media print is refused."""
    doc_seats = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>Sitze</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td><td></td></tr>"
        "<tr><td>Gültig</td><td>100</td><td></td></tr>"
        "<tr><td>ALP</td><td>60</td><td>6</td></tr>"
        "<tr><td>BVP</td><td>40</td><td>4</td></tr>"
        "<tr><td>Einzelbewerber</td><td></td><td>1</td></tr>"
        "</table></body></html>"
    )
    p = tmp_path / "l5.htm"
    p.write_text(doc_seats, encoding="utf-8")
    r = read_html_table(p, key=INVENTED_ARS)
    assert [o.printed_name for o in r.contests[0].options] == ["ALP", "BVP", "Einzelbewerber"]
    uc = r.printed_totals[0].contests[0]
    assert [(v.option_position, v.votes) for v in uc.votes] == [(1, 60), (2, 40)]
    assert uc.seats is not None
    assert [(s.option_position, s.seats) for s in uc.seats.options] == [(1, 6), (2, 4), (3, 1)]

    doc_media = doc_seats.replace(
        "<body>",
        "<head><style>@media print { .print-hidden { display: none; } }</style></head><body>",
    )
    p_media = tmp_path / "l5_media.htm"
    p_media.write_text(doc_media, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p_media, key=INVENTED_ARS)
