"""Red-first reproduction tests for review-1-of-run-4 findings M1-M6 and L1-L7."""

from __future__ import annotations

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


def _js(
    *,
    gemeinde: str = "Neuburg am See",
    titel: str = "Gemeindewahl 2018",
    zw: str = "Endergebnis",
    vorl: str = "false",
    extra: str = "",
) -> str:
    return (
        f'titel = "{titel}";\n'
        f'gemeinde = "{gemeinde}";\n'
        f'zw = "{zw}";\n'
        f"vorl = {vorl};\n"
        "banz = 2;\n"
        "panz = 2;\n"
        'beznamen = new Array("Rathaus Neuburg", "Schule Neuburg");\n'
        'pnamen = new Array("ALP", "BVP", "Wähler", "Wahlberechtigte");\n'
        "erg = new Array(60, 40, 100, 200, 50, 30, 80, 150, 0);\n"
        f"{extra}\n"
    )


def _html_tbl(
    rows: list[tuple[str, ...]],
    *,
    preamble: list[str] | None = None,
    header: tuple[str, ...] = ("", "Anzahl", "in %", "Sitze"),
    head_extra: str = "",
) -> str:
    pre_rows = (
        preamble if preamble is not None else ["Gemeindewahl am 25. Mai 2008", "Neuburg am See"]
    )
    pre_html = "".join(f"<tr><td>{line}</td></tr>" for line in pre_rows)
    hdr_html = "<tr>" + "".join(f"<td>{c}</td>" for c in header) + "</tr>"
    body_html = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (
        f"<html><head>{head_extra}</head><body><table>"
        f"{pre_html}{hdr_html}{body_html}"
        "</table></body></html>"
    )


_BASE_HTML_ROWS: list[tuple[str, ...]] = [
    ("Wahlberechtigte", "1.000", "", ""),
    ("Wähler", "600", "60,0%", ""),
    ("Ungültig", "10", "", ""),
    ("Gültig", "590", "", ""),
    ("ALP", "300", "", "5"),
    ("BVP", "290", "", "4"),
]

_PDF_HEADERS = [
    "Nr.",
    "Bereich",
    "Wahlb.\nA",
    "Wähler\nB",
    "Ungült.\nC",
    "Gültige\nD",
    "ALP\nD1",
    "BVP\nD2",
]
_PDF_ROWS = [
    ["1", "Rathaus", "400", "200", "4", "196", "120", "76"],
    ["2", "Schule", "300", "150", "6", "144", "80", "64"],
    ["", "Gesamt", "700", "350", "10", "340", "200", "140"],
]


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


def _build_raw_pdf(objs: list[bytes]) -> bytes:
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
    return bytes(out)


# ---------------------------------------------------------------------------
# M1: Status conflict never overwritten by later visible text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("vorl", "zw", "vis_cells"),
    [
        ("true", "Endergebnis", "<tr><td>Endergebnis</td></tr>"),
        (
            "false",
            "Endergebnis",
            "<tr><td>Vorläufiges Endergebnis</td></tr><tr><td>Zwischenergebnis</td></tr>",
        ),
        (
            "true",
            "Vorläufiges Endergebnis",
            "<tr><td>Endergebnis</td></tr><tr><td>Vorläufiges Ergebnis</td></tr>",
        ),
    ],
)
def test_m1_status_conflict_never_overwritten_by_later_visible_text(
    tmp_path: Path, vorl: str, zw: str, vis_cells: str
) -> None:
    """M1: once a status conflict occurs, later visible status text cannot set a definite state."""
    p = tmp_path / "conflict.html"
    p.write_text(
        f"<html><body><table>{vis_cells}</table><script>{_js(vorl=vorl, zw=zw)}</script></body></html>",
        encoding="utf-8",
    )
    r = read_pcwahl_html(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r.result_status == "unstated"
    assert any("Result status conflict" in n.message for n in r.notes)


# ---------------------------------------------------------------------------
# M2: Text in HTML header row is not lost
# ---------------------------------------------------------------------------


def test_m2_html_header_row_state_and_remark_not_lost(tmp_path: Path) -> None:
    """M2: status or remark text in the label cell of the HTML header row is preserved."""
    p_st = tmp_path / "hdr_state.htm"
    p_st.write_text(
        _html_tbl(_BASE_HTML_ROWS, header=("Vorläufiges Endergebnis", "Anzahl", "in %", "Sitze")),
        encoding="utf-8",
    )
    r_st = read_html_table(p_st, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r_st.result_status == "preliminary"

    p_rm = tmp_path / "hdr_rem.htm"
    p_rm.write_text(
        _html_tbl(_BASE_HTML_ROWS, header=("ohne Briefwahl", "Anzahl", "in %", "Sitze")),
        encoding="utf-8",
    )
    r_rm = read_html_table(p_rm, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert any("ohne Briefwahl" in n.message for n in r_rm.notes)


# ---------------------------------------------------------------------------
# M3: Sentence above HTML table never becomes municipality name; Stadt accepted
# ---------------------------------------------------------------------------


def test_m3_html_sentence_not_municipality_and_stadt_accepted(tmp_path: Path) -> None:
    """M3: multiple preamble candidates leave area heading unchosen; 'Stadt Neuburg' is accepted."""
    p_sent = tmp_path / "sentence.htm"
    p_sent.write_text(
        _html_tbl(
            _BASE_HTML_ROWS,
            preamble=["Gemeindewahl am 25. Mai 2008", "Alle Angaben ohne Gewähr", "Neuburg am See"],
        ),
        encoding="utf-8",
    )
    r_sent = read_html_table(p_sent, key=NEUBURG_ARS)
    assert r_sent.printed_totals[0].printed_name != "Alle Angaben ohne Gewähr"
    assert r_sent.printed_totals[0].areas[0].name != "Alle Angaben ohne Gewähr"
    assert any("Alle Angaben ohne Gewähr" in n.message for n in r_sent.notes)
    assert any("Neuburg am See" in n.message for n in r_sent.notes)

    p_stadt = tmp_path / "stadt.htm"
    p_stadt.write_text(
        _html_tbl(_BASE_HTML_ROWS, preamble=["Gemeindewahl am 25. Mai 2008", "Stadt Neuburg"]),
        encoding="utf-8",
    )
    r_stadt = read_html_table(p_stadt, key=NEUBURG_ARS, area_name="Neuburg")
    assert r_stadt.printed_totals[0].areas[0].name == "Stadt Neuburg"


# ---------------------------------------------------------------------------
# M4: PC-Wahl page with municipality key and no area_name is refused
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("gemeinde", ["Amt Seeland", "Seeland"])
def test_m4_pcwahl_municipality_key_without_area_name_refused(
    tmp_path: Path, gemeinde: str
) -> None:
    """M4: without area_name, a PC-Wahl page cannot verify whether gemeinde matches the municipality key."""
    p = tmp_path / "amt.js"
    p.write_text(_js(gemeinde=gemeinde, titel="Landtagswahl 2017"), encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[missing_area_name\]"):
        read_pcwahl_js(p, key=NEUBURG_ARS)


# ---------------------------------------------------------------------------
# M5: State beside PDF table participates in result_status
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("side_y", [508.0, 450.0])
def test_m5_pdf_side_state_participates_in_result_status(tmp_path: Path, side_y: float) -> None:
    """M5: contradicting state text beside the PDF table (header or body height) leaves status unstated."""
    page = _pdf_page(_PDF_HEADERS, _PDF_ROWS)
    page.add_text(570.0, side_y, "Vorläufiges Ergebnis", size=9.0)
    p = tmp_path / "side_state.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    r = read_pdf_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r.result_status == "unstated"
    assert any("Result status conflict" in n.message for n in r.notes)


# ---------------------------------------------------------------------------
# M6: Non-single-FlateDecode filters and oversized ToUnicode stream refused
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "filter_decl", "payload"),
    [
        (
            "double_flate",
            b"[/FlateDecode /FlateDecode]",
            zlib.compress(zlib.compress(b" " * 20_000)),
        ),
        ("abbr_fl", b"/Fl", zlib.compress(b" " * 20_000)),
        (
            "hex_flate",
            b"[/ASCIIHexDecode /FlateDecode]",
            zlib.compress(b" " * 20_000).hex().encode("ascii"),
        ),
    ],
)
def test_m6_pdf_non_single_flate_filters_refused(
    tmp_path: Path, kind: str, filter_decl: bytes, payload: bytes
) -> None:
    """M6: filter chains, /Fl abbreviations, and non-Flate filters are refused before pdfminer decodes."""
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Filter "
        + filter_decl
        + f" /Length {len(payload)} >>\nstream\n".encode("ascii")
        + payload
        + b"\nendstream",
    ]
    p = tmp_path / f"{kind}.pdf"
    p.write_bytes(_build_raw_pdf(objs))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_pdf_filter\]"):
        read_pdf_table(
            p,
            key=NEUBURG_ARS,
            area_name="Neuburg am See",
            limits=LocalReaderLimits(max_pdf_stream_bytes=4096),
        )


def test_m6_pdf_oversized_tounicode_stream_refused(tmp_path: Path) -> None:
    """M6: an oversized FlateDecode /ToUnicode CMap stream is refused by max_pdf_stream_bytes."""
    page = _pdf_page(_PDF_HEADERS, _PDF_ROWS)
    content = "\n".join(page.ops).encode("ascii")
    cmap_bomb = zlib.compress(b" " * 50_000)
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding /ToUnicode 6 0 R >>",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"\nendstream",
        f"<< /Filter /FlateDecode /Length {len(cmap_bomb)} >>\nstream\n".encode("ascii")
        + cmap_bomb
        + b"\nendstream",
    ]
    p = tmp_path / "tounicode_bomb.pdf"
    p.write_bytes(_build_raw_pdf(objs))
    with pytest.raises(ElectionFileError, match=r"\[pdf_stream_size_limit\]"):
        read_pdf_table(
            p,
            key=NEUBURG_ARS,
            area_name="Neuburg am See",
            limits=LocalReaderLimits(max_pdf_stream_bytes=10_000),
        )


# ---------------------------------------------------------------------------
# L1: HTML unlabeled seat row refused; extra-column remark on non-vote row preserved
# ---------------------------------------------------------------------------


def test_l1_html_unlabeled_seats_refused_and_extra_column_remark_preserved(tmp_path: Path) -> None:
    """L1: unlabeled seat row raises [unlabeled_vote_row]; extra-column remark without votes is noted."""
    p_seats = tmp_path / "unlabeled_seats.htm"
    p_seats.write_text(_html_tbl([*_BASE_HTML_ROWS, ("", "", "", "3")]), encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unlabeled_vote_row\]"):
        read_html_table(p_seats, key=NEUBURG_ARS, area_name="Neuburg am See")

    p_extra = tmp_path / "extra_remark.htm"
    p_extra.write_text(
        _html_tbl(
            [
                ("Wahlberechtigte", "1.000", "", "", ""),
                ("Wähler", "600", "60,0%", "", ""),
                ("Ungültig", "10", "", "", ""),
                ("Gültig", "590", "", "", ""),
                ("ALP", "300", "", "5", ""),
                ("BVP", "290", "", "4", ""),
                ("", "", "", "", "ohne Briefwahl"),
            ],
            header=("", "Anzahl", "in %", "Sitze", "Hinweis"),
        ),
        encoding="utf-8",
    )
    r_extra = read_html_table(p_extra, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert any("ohne Briefwahl" in n.message for n in r_extra.notes)


# ---------------------------------------------------------------------------
# L2: PC-Wahl readings note caller's area_name
# ---------------------------------------------------------------------------


def test_l2_pcwahl_notes_caller_area_name(tmp_path: Path) -> None:
    """L2: PC-Wahl reading emits an 'Area name supplied' source_remark when area_name is passed."""
    p = tmp_path / "muni.js"
    p.write_text(_js(), encoding="utf-8")
    r = read_pcwahl_js(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert any("Area name supplied" in n.message and "Neuburg am See" in n.message for n in r.notes)


# ---------------------------------------------------------------------------
# L3: HTML <link> refuses unlisted rel values
# ---------------------------------------------------------------------------


def test_l3_html_unlisted_link_rel_refused(tmp_path: Path) -> None:
    """L3: <link> with rel outside Office metadata/stylesheet (e.g. rel=import) is refused."""
    p = tmp_path / "link_import.htm"
    p.write_text(
        _html_tbl(_BASE_HTML_ROWS, head_extra='<link rel="import" href="other.html">'),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


# ---------------------------------------------------------------------------
# L4: Shared word list covers Wähler/-innen & Wählerinnen und Wähler, and PDF uses it
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_label", ["Wähler/-innen", "Wählerinnen und Wähler"])
def test_l4_html_waehler_variants_after_valid_refused(tmp_path: Path, bad_label: str) -> None:
    """L4: Wähler/-innen and Wählerinnen und Wähler after Gültig are refused, never options."""
    p = tmp_path / "waehler_post.htm"
    p.write_text(_html_tbl([*_BASE_HTML_ROWS, (bad_label, "0", "", "")]), encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unexpected_turnout_or_total_row\]"):
        read_html_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


@pytest.mark.parametrize("bad_col", ["Summe\nD2", "Briefwähler\nD2"])
def test_l4_pdf_turnout_or_total_word_column_after_valid_refused(
    tmp_path: Path, bad_col: str
) -> None:
    """L4: PDF column after Gültige whose heading holds a turnout/total word is refused."""
    headers = [
        "Nr.",
        "Bereich",
        "Wahlb.\nA",
        "Wähler\nB",
        "Ungült.\nC",
        "Gültige\nD",
        "ALP\nD1",
        bad_col,
    ]
    rows = [
        ["1", "Rathaus", "400", "200", "4", "196", "196", "0"],
        ["", "Gesamt", "400", "200", "4", "196", "196", "0"],
    ]
    p = tmp_path / "bad_col.pdf"
    p.write_bytes(build_pdf_bytes([_pdf_page(headers, rows)]))
    with pytest.raises(ElectionFileError, match=r"\[unexpected_turnout_or_total_column\]"):
        read_pdf_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


# ---------------------------------------------------------------------------
# L6: Bare carriage return ends a JavaScript // comment
# ---------------------------------------------------------------------------


def test_l6_js_cr_only_ends_single_line_comment(tmp_path: Path) -> None:
    """L6: a bare CR after // ends the comment so a following conflicting assignment is caught."""
    p = tmp_path / "cr_comment.js"
    p.write_bytes(
        (_js() + "// note\rerg = new Array(1, 2, 3, 4, 5, 6, 7, 8, 0);\n").encode("utf-8")
    )
    with pytest.raises(ElectionFileError, match=r"\[duplicate_js_assignment\]"):
        read_pcwahl_js(p, key=NEUBURG_ARS, area_name="Neuburg am See")


# ---------------------------------------------------------------------------
# L7: PDF wrapped district continuation not duplicated; PC-Wahl <title> status checked
# ---------------------------------------------------------------------------


def test_l7_pdf_wrapped_name_not_duplicated_and_pcwahl_title_status_checked(tmp_path: Path) -> None:
    """L7: wrapped PDF district text is noted once ('am See', not 'am See am See'); PC-Wahl <title> joins status."""
    page = _pdf_page(
        _PDF_HEADERS,
        [
            ["1", "Rathaus Neuburg", "400", "200", "4", "196", "120", "76"],
            ["", "am See", "", "", "", "", "", ""],
            ["", "Gesamt", "400", "200", "4", "196", "120", "76"],
        ],
    )
    p_pdf = tmp_path / "wrapped.pdf"
    p_pdf.write_bytes(build_pdf_bytes([page]))
    r_pdf = read_pdf_table(p_pdf, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert any(n.message == "am See" for n in r_pdf.notes)
    assert not any("am See am See" in n.message for n in r_pdf.notes)

    p_html = tmp_path / "title_conflict.html"
    p_html.write_text(
        f"<html><head><title>Vorläufiges Ergebnis</title></head><body><script>{_js()}</script></body></html>",
        encoding="utf-8",
    )
    r_html = read_election_file(p_html, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r_html.result_status == "unstated"
    assert any("Result status conflict" in n.message for n in r_html.notes)
