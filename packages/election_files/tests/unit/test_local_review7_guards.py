"""Guard tests for review-1-of-run-4 M7 (untested safety and arithmetic guards).

Each test pins one specific guard in ``pcwahl_extract.py``, ``pdf_checks.py``,
``html_checks.py``, or ``pdf_extract.py`` so disabling that guard alone causes
an immediate test failure.
"""

from __future__ import annotations

import logging
import tracemalloc
import zlib
from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    LocalReaderLimits,
    read_election_file,
    read_html_table,
    read_pcwahl_html,
    read_pcwahl_js,
    read_pdf_table,
)

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"


def _pcwahl_js(extra: str = "") -> str:
    return (
        'titel = "Gemeindewahl 2018";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "vorl = false;\n"
        "banz = 2;\n"
        "panz = 2;\n"
        'beznamen = new Array("Rathaus Neuburg", "Schule Neuburg");\n'
        'pnamen = new Array("ALP", "BVP", "Wähler", "Wahlberechtigte");\n'
        "erg = new Array(60, 40, 100, 200, 50, 30, 80, 150, 0);\n"
        f"{extra}\n"
    )


def _html_tbl(rows: list[tuple[str, str, str, str]]) -> str:
    body = "".join(
        f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td>{d}</td></tr>" for a, b, c, d in rows
    )
    return (
        "<html><body><table>"
        "<tr><td>Gemeindewahl am 25. Mai 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td><td>Sitze</td></tr>"
        f"{body}"
        "</table></body></html>"
    )


def _pdf_page(headers: list[str], rows: list[list[str]]) -> PdfPageSpec:
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(30.0, 560.0, "Gemeindewahl am 06.05.2018", size=12.0)
    page.add_text(30.0, 540.0, "Endergebnis", size=11.0)
    xs = (20.0, 50.0, 165.0, 225.0, 285.0, 345.0, 405.0, 465.0, 535.0)
    for x in xs:
        page.add_line(x, 400.0, x, 520.0)
    for idx, h in enumerate(headers):
        if "\n" in h:
            top, bot = h.split("\n", 1)
            page.add_text(xs[idx] + 5.0, 508.0, top, size=8.5)
            page.add_text(xs[idx] + 5.0, 495.0, bot, size=8.5)
        else:
            page.add_text(xs[idx] + 5.0, 508.0, h, size=8.5)
    for r_i, row in enumerate(rows):
        y = 470.0 - r_i * 20.0
        for idx, text in enumerate(row):
            if text:
                page.add_text(xs[idx] + 5.0, y, text, size=8.5)
    return page


@pytest.mark.parametrize(
    ("name", "html_doc"),
    [
        (
            "hidden_attr",
            f"<html><body><table><tr hidden><td>x</td></tr></table><script>{_pcwahl_js()}</script></body></html>",
        ),
        (
            "body_text_attr",
            f'<html><body text="#ffffff"><script>{_pcwahl_js()}</script></body></html>',
        ),
        (
            "width_zero",
            f'<html><body><table><tr><td width="0">x</td></tr></table><script>{_pcwahl_js()}</script></body></html>',
        ),
        (
            "height_zero",
            f'<html><body><table><tr><td height="0">x</td></tr></table><script>{_pcwahl_js()}</script></body></html>',
        ),
        (
            "font_white",
            f'<html><body><font color="#ffffff">Vorläufiges Ergebnis</font><script>{_pcwahl_js()}</script></body></html>',
        ),
        (
            "inline_style",
            f'<html><body><table><tr style="display:none"><td>x</td></tr></table><script>{_pcwahl_js()}</script></body></html>',
        ),
    ],
)
def test_m7_pcwahl_html_hiding_and_style_guards(tmp_path: Path, name: str, html_doc: str) -> None:
    """M7: hidden, <body text>, width/height=0, white <font>, and inline style are refused on PC-Wahl HTML."""
    p = tmp_path / f"{name}.html"
    p.write_text(html_doc, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_pcwahl_html(p, key=NEUBURG_ARS, area_name="Neuburg am See")


def test_m7_pdf_invalid_plus_valid_must_equal_voters(tmp_path: Path) -> None:
    """M7: PDF row with invalid + valid != voters raises [column_sum_mismatch]."""
    headers = [
        "Nr.",
        "Bereich",
        "Wahlb.\nA",
        "Wähler\nB",
        "Ungült.\nC",
        "Gültige\nD",
        "ALP\nD1",
        "BVP\nD2",
    ]
    # voters=200, invalid=5, valid=196 -> 5 + 196 = 201 != 200 (while D1+D2 == 196 == valid).
    rows = [
        ["1", "Rathaus", "400", "200", "5", "196", "120", "76"],
        ["", "Gesamt", "400", "200", "5", "196", "120", "76"],
    ]
    p = tmp_path / "bad_turnout.pdf"
    p.write_bytes(build_pdf_bytes([_pdf_page(headers, rows)]))
    with pytest.raises(ElectionFileError, match=r"\[column_sum_mismatch\]"):
        read_pdf_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


def test_m7_html_printed_total_must_equal_valid_votes(tmp_path: Path) -> None:
    """M7: HTML printed total matching option sum but disagreeing with Gültig raises [column_sum_mismatch]."""
    # invalid(10) + valid(590) == voters(600), and ALP(300)+BVP(295) == Gesamt(595),
    # so ONLY the printed total != Gültig guard catches 595 != 590.
    p = tmp_path / "tot_vs_valid.htm"
    p.write_text(
        _html_tbl(
            [
                ("Wahlberechtigte", "1.000", "", ""),
                ("Wähler", "600", "60,0%", ""),
                ("Ungültig", "10", "", ""),
                ("Gültig", "590", "", ""),
                ("ALP", "300", "", "5"),
                ("BVP", "295", "", "4"),
                ("Gesamt", "595", "", "9"),
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"\[column_sum_mismatch\]"):
        read_html_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


@pytest.mark.parametrize(
    ("extra", "rule"),
    [
        ("gidx = new Array(0, 5); gdata = new Array(1, 2);", "invalid_group_index"),
        ("gidx = new Array(0, 2); gdata = new Array(1, 9);", "invalid_group_member"),
        ('erf = "101";', "invalid_reporting_mask"),
        ('erf = "12";', "invalid_reporting_mask"),
    ],
)
def test_m7_pcwahl_group_and_erf_bounds_guards(tmp_path: Path, extra: str, rule: str) -> None:
    """M7: out-of-range gidx/gdata and malformed erf are refused by named rule."""
    p = tmp_path / "bounds.js"
    p.write_text(_pcwahl_js(extra), encoding="utf-8")
    with pytest.raises(ElectionFileError, match=rf"\[{rule}\]"):
        read_pcwahl_js(p, key=NEUBURG_ARS, area_name="Neuburg am See")


def test_m7_pcwahl_prozform_controls_turnout_share_decimal_precision(tmp_path: Path) -> None:
    """M7: prozform=1 checks wbges at 2 decimal places (180/350 = 51.43%, not 51.42%)."""
    # Exact share: 180 / 350 = 51.42857...% -> 51.4% (1 dp) vs 51.43% (2 dp).
    p_dp2 = tmp_path / "dp2.js"
    p_dp2.write_text(_pcwahl_js('prozform = 1;\nwbges = "51,42 %";'), encoding="utf-8")
    r_dp2 = read_pcwahl_js(p_dp2, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert any("Share mismatch" in n.message and "51.43%" in n.message for n in r_dp2.notes)

    p_dp2_ok = tmp_path / "dp2_ok.js"
    p_dp2_ok.write_text(_pcwahl_js('prozform = 1;\nwbges = "51,43 %";'), encoding="utf-8")
    r_dp2_ok = read_pcwahl_js(p_dp2_ok, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert not any("Share mismatch" in n.message for n in r_dp2_ok.notes)


def test_m7_pdfminer_warning_refused_as_corrupted_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M7: a pdfminer warning emitted during page interpretation raises [corrupted_pdf_stream]."""
    from pdfminer.pdfinterp import PDFPageInterpreter

    headers = [
        "Nr.",
        "Bereich",
        "Wahlb.\nA",
        "Wähler\nB",
        "Ungült.\nC",
        "Gültige\nD",
        "ALP\nD1",
        "BVP\nD2",
    ]
    rows = [
        ["1", "Rathaus", "400", "200", "4", "196", "120", "76"],
        ["", "Gesamt", "400", "200", "4", "196", "120", "76"],
    ]
    p = tmp_path / "warn.pdf"
    p.write_bytes(build_pdf_bytes([_pdf_page(headers, rows)]))

    orig_process = PDFPageInterpreter.process_page

    def _warn_and_process(self: object, page: object) -> None:
        logging.getLogger("pdfminer.pdfinterp").warning("synthetic stream corruption warning")
        orig_process(self, page)  # type: ignore[arg-type]

    monkeypatch.setattr(PDFPageInterpreter, "process_page", _warn_and_process)
    with pytest.raises(ElectionFileError, match=r"\[corrupted_pdf_stream\]"):
        read_pdf_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


def test_m7_pdf_stream_limit_stops_while_decompressing_before_flush(tmp_path: Path) -> None:
    """M7: a 40 MB Flate payload aborts during bounded decompress without inflating into memory."""
    compressed = zlib.compress(b" " * 40_000_000, level=1)
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        (
            f"<< /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n".encode("ascii")
            + compressed
            + b"\nendstream"
        ),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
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
    p = tmp_path / "bomb40m.pdf"
    p.write_bytes(bytes(out))

    tracemalloc.start()
    try:
        with pytest.raises(ElectionFileError, match=r"\[pdf_stream_size_limit\]"):
            read_election_file(
                p,
                key=NEUBURG_ARS,
                area_name="Neuburg am See",
                limits=LocalReaderLimits(max_file_bytes=512 * 1024, max_pdf_stream_bytes=4096),
            )
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 5 * 1024 * 1024, (
        f"Expected bounded peak < 5 MiB, got {peak / (1024 * 1024):.1f} MiB"
    )
