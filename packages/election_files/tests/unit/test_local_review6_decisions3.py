"""Failing-first regression tests for decisions-3.md (M1-M4, L1-L5) including input/r6/test_r6.py."""

from __future__ import annotations

import re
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
from election_files.pdf_extract import _ALLOWED_PDF_OPS

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"
REPO_ROOT = Path(__file__).resolve().parents[4]
CONTRACT_MD = REPO_ROOT / "spec" / "readings" / "election_files.md"

_HTML_BASE = [
    ("Wahlberechtigte", "1000", "", ""),
    ("Wähler/-innen", "600", "60,0%", ""),
    ("Ungültig", "10", "1,7%", ""),
    ("Gültig", "590", "98,3%", ""),
]
_HTML_OPTS = [
    ("ALP", "300", "50,8%", ""),
    ("BVP", "290", "49,2%", ""),
]


def _rd(tmp_path: Path, name: str, data: str | bytes, **kw: object) -> object:
    p = tmp_path / name
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return read_election_file(p, key=NEUBURG_ARS, **kw)  # type: ignore[arg-type]


def _tbl(rows: list[tuple[str, str, str, str]], *, body_tag: str = "<body>") -> str:
    body = "".join(
        f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td>{d}</td></tr>" for a, b, c, d in rows
    )
    return (
        f"<html>{body_tag}<table>"
        "<tr><td>Gemeindewahl am 25. Mai 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td><td>Sitze</td></tr>"
        f"{body}"
        "</table></body></html>"
    )


def _county_js(
    extra: str = "", *, gemeinde: str = "Seelandkreis", titel: str = "Kreiswahl 2018"
) -> str:
    return (
        f'titel = "{titel}";\n'
        f'gemeinde = "{gemeinde}";\n'
        'zw = "Endergebnis";\n'
        "vorl = false;\n"
        "banz = 2;\n"
        "panz = 2;\n"
        'beznamen = new Array("Rathaus Neuburg", "Schule Altdorf");\n'
        'pnamen = new Array("ALP", "BVP", "Wähler", "Wahlberechtigte");\n'
        "erg = new Array(60, 40, 100, 200, 50, 30, 80, 150, 0);\n"
        f"{extra}\n"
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


_PDF_H = [
    "Nr.",
    "Bereich",
    "Wahlb.\nA",
    "Wähler\nB",
    "Ungült.\nC",
    "Gültige\nD",
    "ALP\nD1",
    "BVP\nD2",
]
_PDF_H_FW = [
    "Nr.",
    "Bereich",
    "Wahlb.\nA",
    "Wähler\nB",
    "Ungült.\nC",
    "Gültige\nD",
    "ALP\nD1",
    "FREIE WÄHLER\nD2",
]
_PDF_ROWS = [
    ["1", "Rathaus", "400", "200", "4", "196", "120", "76"],
    ["2", "Schule", "300", "150", "6", "144", "80", "64"],
    ["", "Gesamt", "700", "350", "10", "340", "200", "140"],
]


# ---------------------------------------------------------------------------
# M1: HTML turnout sub-rows and unlisted total labels
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        ("davon Briefwähler", "5", "", ""),
        ("darunter mit Wahlschein", "100", "", ""),
    ],
)
def test_m1_turnout_subrow_is_never_an_option(
    tmp_path: Path, extra: tuple[str, str, str, str]
) -> None:
    """M1: unknown labelled row before Gültig ends reading by name instead of becoming a party."""
    with pytest.raises(ElectionFileError, match=r"\[unknown_turnout_row\]"):
        _rd(tmp_path, "a.htm", _tbl([*_HTML_BASE[:2], extra, *_HTML_BASE[2:], *_HTML_OPTS]))


def test_m1_zusammen_and_post_valid_turnout_word_are_never_options(tmp_path: Path) -> None:
    """M1: Zusammen is never a party; post-Gültig row carrying a turnout/total word is refused."""
    with pytest.raises(ElectionFileError):
        _rd(tmp_path, "a.htm", _tbl([*_HTML_BASE[:2], *_HTML_OPTS, ("Zusammen", "590", "", "")]))

    with pytest.raises(ElectionFileError, match=r"\[unexpected_turnout_or_total_row\]"):
        _rd(
            tmp_path,
            "b.htm",
            _tbl([*_HTML_BASE, *_HTML_OPTS, ("davon Briefwähler", "5", "", "")]),
        )


# ---------------------------------------------------------------------------
# M2: PC-Wahl HTML strict element allowlist & visible non-script text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "el",
    [
        "<h1>Vorläufiges Ergebnis</h1>",
        "<p>ohne Briefwahl</p>",
        "<iframe src=x></iframe>",
        "<object data=x></object>",
    ],
)
def test_m2_pcwahl_html_unlisted_element_refused(tmp_path: Path, el: str) -> None:
    """M2: PC-Wahl HTML uses the shared element allowlist and refuses unlisted elements."""
    doc = f"<html><body>{el}<script>{_county_js(gemeinde='Neuburg am See', titel='Gemeindewahl 2018')}</script></body></html>"
    with pytest.raises(ElectionFileError, match="unsupported"):
        _rd(tmp_path, "a.html", doc)


def test_m2_pcwahl_html_visible_text_is_note_and_participates_in_status(tmp_path: Path) -> None:
    """M2: visible text inside allowed PC-Wahl HTML elements becomes a note and affects status."""
    js_body = _county_js(gemeinde="Neuburg am See", titel="Gemeindewahl 2018")
    doc = (
        "<html><body><table><tr><td>Vorläufiges Endergebnis</td></tr>"
        "<tr><td>ohne Briefwahl</td></tr></table>"
        f"<script>{js_body}</script></body></html>"
    )
    p = tmp_path / "vis.html"
    p.write_text(doc, encoding="utf-8")
    r = read_pcwahl_html(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    # Visible heading "Vorläufiges Endergebnis" conflicts with script zw="Endergebnis" -> unstated + note
    assert r.result_status == "unstated"
    assert any("ohne Briefwahl" in n.message for n in r.notes)


# ---------------------------------------------------------------------------
# M3: PDF images, annotations, and contract == _ALLOWED_PDF_OPS
# ---------------------------------------------------------------------------


def test_m3_pdf_image_and_annotation_refused_by_name_and_page(tmp_path: Path) -> None:
    """M3: PDF Image XObjects and /Annots annotations end reading by name and page."""
    p_img = _pdf_page(_PDF_H, _PDF_ROWS)
    p_img.extra_objects["IMG"] = (
        b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 "
        b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n\x80\nendstream"
    )
    p_img.extra_resources["XObject"] = "<< /Im1 IMG >>"
    p_img.ops.insert(0, "q 300 0 0 40 500 520 cm /Im1 Do Q")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_image_object\].*page 1.*Im1"):
        _rd(tmp_path, "img.pdf", build_pdf_bytes([p_img]))

    raw_annot = build_pdf_bytes([_pdf_page(_PDF_H, _PDF_ROWS)]).replace(
        b"/Contents 4 0 R >>",
        b"/Contents 4 0 R /Annots [<< /Type /Annot /Subtype /FreeText /Rect [55 100 400 130] "
        b"/Contents (ohne Briefwahl) /DA (/F1 9 Tf) >>] >>",
    )
    with pytest.raises(ElectionFileError, match=r"\[unsupported_pdf_annotation\].*page 1"):
        _rd(tmp_path, "annot.pdf", raw_annot)


def test_m3_contract_pdf_operators_match_code_allowlist_and_refuse_cs_sc(tmp_path: Path) -> None:
    """M3: the backtick operator list in spec/readings/election_files.md equals _ALLOWED_PDF_OPS."""
    text = CONTRACT_MD.read_text(encoding="utf-8")
    m = re.search(r"\*Content-stream operators:\*[^\n]*\(([^)]+)\)", text, re.S)
    assert m is not None, "Could not locate Content-stream operators list in contract"
    contract_ops = set(re.findall(r"`([A-Za-z*'\"]+)`", m.group(1)))
    assert contract_ops == set(_ALLOWED_PDF_OPS)
    assert not ({"cs", "CS", "sc", "scn", "SC", "SCN"} & set(_ALLOWED_PDF_OPS))

    p_cs = _pdf_page(_PDF_H, _PDF_ROWS)
    p_cs.add_raw_op("q /DeviceGray cs 0 sc Q")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_pdf_operator\].*page 1"):
        _rd(tmp_path, "cs_sc.pdf", build_pdf_bytes([p_cs]))


# ---------------------------------------------------------------------------
# M4: County page without groups needs area_name; incomplete gidx/gdata refused
# ---------------------------------------------------------------------------


def test_m4_county_page_without_groups_needs_area_name_and_incomplete_gidx_refused(
    tmp_path: Path,
) -> None:
    """M4: county page without groups refuses municipality key without area_name; gidx without gdata refused."""
    with pytest.raises(ElectionFileError, match=r"\[missing_area_name\]"):
        _rd(tmp_path, "county.js", _county_js())

    with pytest.raises(ElectionFileError, match=r"\[incomplete_group_table\]"):
        _rd(
            tmp_path,
            "gidx_only.js",
            _county_js(
                "gidx = new Array(1, 2);", gemeinde="Neuburg am See", titel="Gemeindewahl 2018"
            ),
        )


# ---------------------------------------------------------------------------
# L1 & L2: FREIE WÄHLER option precedence; zusatz note
# ---------------------------------------------------------------------------


def test_l1_party_freie_waehler_is_an_option(tmp_path: Path) -> None:
    """L1: PDF column with code D2 and heading 'FREIE WÄHLER' is an option, not voters."""
    r = _rd(tmp_path, "fw.pdf", build_pdf_bytes([_pdf_page(_PDF_H_FW, _PDF_ROWS)]))
    assert [o.printed_name for o in r.contests[0].options] == [  # type: ignore[attr-defined]
        "ALP",
        "FREIE WÄHLER",
    ]


def test_l2_zusatz_is_noted(tmp_path: Path) -> None:
    """L2: PC-Wahl zusatz variable is emitted as a source_remark note."""
    r = _rd(
        tmp_path,
        "z.js",
        _county_js(
            'zusatz="ohne Briefwahl";', gemeinde="Neuburg am See", titel="Gemeindewahl 2018"
        ),
        area_name="Neuburg am See",
    )
    assert any("ohne Briefwahl" in n.message for n in r.notes)  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# L3: <body text>, width=0/height=0, window alias, rule-named refusals
# ---------------------------------------------------------------------------


def test_l3_body_text_zero_dims_window_alias_and_rule_named_refusals(tmp_path: Path) -> None:
    """L3: <body text>, width/height=0, window alias refused; invalid date names [invalid_date]."""
    p_bt = tmp_path / "body_text.htm"
    p_bt.write_text(
        _tbl([*_HTML_BASE, *_HTML_OPTS], body_tag='<body text="#ffffff">'), encoding="utf-8"
    )
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p_bt, key=NEUBURG_ARS)

    p_w0 = tmp_path / "w0.htm"
    p_w0.write_text(
        _tbl([*_HTML_BASE, *_HTML_OPTS]).replace("<td>300</td>", '<td width="0">300</td>'),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p_w0, key=NEUBURG_ARS)

    p_h0 = tmp_path / "h0.htm"
    p_h0.write_text(
        _tbl([*_HTML_BASE, *_HTML_OPTS]).replace("<td>300</td>", '<td height="0">300</td>'),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p_h0, key=NEUBURG_ARS)

    p_win = tmp_path / "alias.js"
    p_win.write_text(
        _county_js(
            'var w = window; w["erg"] = new Array(0,0,0,0);',
            gemeinde="Neuburg am See",
            titel="Gemeindewahl 2018",
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"\[disallowed_js_expression\]"):
        read_pcwahl_js(p_win, key=NEUBURG_ARS)

    p_date = tmp_path / "bad_date.htm"
    p_date.write_text(
        _tbl([*_HTML_BASE, *_HTML_OPTS]).replace("25. Mai 2008", "31. Februar 2008"),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"\[invalid_date\]"):
        read_html_table(p_date, key=NEUBURG_ARS)


# ---------------------------------------------------------------------------
# L4: Decompressed PDF stream size limit enforced while decompressing
# ---------------------------------------------------------------------------


def test_l4_pdf_decompressed_stream_size_limit_refused(tmp_path: Path) -> None:
    """L4: a FlateDecode stream exceeding max_pdf_stream_bytes is refused while decompressing."""
    page = _pdf_page(_PDF_H, _PDF_ROWS)
    raw_ops = ("\n".join(page.ops) + "\n" + (" " * 40_000)).encode("ascii")
    compressed = zlib.compress(raw_ops)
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
    p = tmp_path / "bomb.pdf"
    p.write_bytes(bytes(out))

    ok_lim = LocalReaderLimits(max_pdf_stream_bytes=len(raw_ops))
    assert len(read_pdf_table(p, key=NEUBURG_ARS, limits=ok_lim).units) == 2

    over_lim = LocalReaderLimits(max_pdf_stream_bytes=len(raw_ops) - 1)
    with pytest.raises(ElectionFileError, match=r"\[pdf_stream_size_limit\].*page 1"):
        read_pdf_table(p, key=NEUBURG_ARS, limits=over_lim)


# ---------------------------------------------------------------------------
# L5: Safe Intake gate guards tokenize_js and parse_pcwahl_assignments
# ---------------------------------------------------------------------------


def test_l5_safe_intake_gate_blocks_outside_calls_to_pcwahl_tokenizer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L5: find_safe_intake_violations rejects direct calls to tokenize_js / parse_pcwahl_assignments."""
    import importlib.util

    monkeypatch.syspath_prepend(str(REPO_ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location(
        "project_checks", REPO_ROOT / "scripts" / "project_checks.py"
    )
    assert spec is not None and spec.loader is not None
    pc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pc)

    for fn in ("tokenize_js", "parse_pcwahl_assignments"):
        probe = tmp_path / "packages" / "other" / "src" / "other" / f"call_{fn}.py"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text(
            f"from election_files.pcwahl_tokenizer import {fn}\n"
            f"def f(x):\n    return {fn}(x, filename='a.js')\n",
            encoding="utf-8",
        )
        violations = pc.find_safe_intake_violations(tmp_path)
        assert any(fn in str(v) for v in violations), (
            f"Expected violation for {fn}, got {violations}"
        )
