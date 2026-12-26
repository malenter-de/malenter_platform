"""Regression tests for Review 2 findings M4 (unit kinds) and M6 (result status).

Written failing-first against the class of each defect:
- M4: whole municipalities on a county page get ``total``, joined districts in
  any wording (PC-Wahl and PDF) get ``municipality_part``, polling districts
  get ``ballot_box`` only when their name or number identifies one, and unknown
  bare unit names never become ``ballot_box`` silently and emit a note.
- M6: HTML and PDF result status is read from headings outside the table head
  and from trailing rows/remarks; contradicting statuses yield ``unstated``
  with a note naming both statements.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import read_election_file

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"
ALTDORF_ARS = "990770099099"
SEELAND_COUNTY = "99077"


def _simple_html_table(
    *,
    above: str = "",
    preamble_extra: str = "",
    below_gesamt: str = "",
) -> str:
    return (
        "<html><head><meta charset='utf-8'></head><body>"
        f"{above}"
        "<table>"
        "<tr><td></td><td>Seelandkreis</td><td></td>"
        "<td colspan=2>Gemeindewahl am 25. Mai 2008</td></tr>"
        f"{preamble_extra}"
        "<tr><td></td><td colspan=4>Neuburg am See</td></tr>"
        "<tr><td></td><td></td><td></td><td>Anzahl</td><td>in %</td></tr>"
        "<tr><td></td><td>Wahlberechtigte</td><td></td><td>1.000</td><td></td></tr>"
        "<tr><td></td><td>Wähler/-innen</td><td></td><td>500</td><td>50,0%</td></tr>"
        "<tr><td></td><td>Ungültig</td><td></td><td>0</td><td>0,0%</td></tr>"
        "<tr><td></td><td>Gültig</td><td></td><td>500</td><td>100,0%</td></tr>"
        "<tr><td></td><td>ALP</td><td></td><td>300</td><td>60,0%</td></tr>"
        "<tr><td></td><td>BVP</td><td></td><td>200</td><td>40,0%</td></tr>"
        "<tr><td></td><td>Gesamt</td><td></td><td>500</td><td>100,0%</td></tr>"
        f"{below_gesamt}"
        "</table></body></html>"
    )


def _build_gridded_pdf(
    rows: list[tuple[str, str, int, int, int, int, int, int]],
    *,
    preamble_lines: list[str] | None = None,
    footer_lines: list[str] | None = None,
) -> bytes:
    """Build a minimal 1-page gridded PDF table with optional preamble and footer lines."""
    xs = [20.0, 60.0, 210.0, 270.0, 330.0, 390.0, 450.0, 510.0, 570.0]
    page = PdfPageSpec(width=842.0, height=595.0)
    y = 560.0
    for pline in preamble_lines or ["Gemeindewahl 2018"]:
        page.add_text(25.0, y, pline, size=10.0)
        y -= 14.0
    for x in xs:
        page.add_line(x, 260.0, x, 510.0)
    for x, t in [
        (25.0, "Nr"),
        (65.0, "Bereich"),
        (215.0, "Wahlb."),
        (275.0, "Wähler"),
        (335.0, "Ungült."),
        (395.0, "Gültige"),
        (455.0, "ALP"),
        (515.0, "BVP"),
    ]:
        page.add_text(x, 495.0, t, size=9.0)
    for x, t in [
        (215.0, "A"),
        (275.0, "B"),
        (335.0, "C"),
        (395.0, "D"),
        (455.0, "D1"),
        (515.0, "D2"),
    ]:
        page.add_text(x, 480.0, t, size=9.0)

    row_y = 460.0
    for nr, name, a, b, c, d, d1, d2 in rows:
        if nr:
            page.add_text(28.0, row_y, nr, size=9.0)
        page.add_text(65.0, row_y, name, size=9.0)
        for x, val in [
            (225.0, a),
            (285.0, b),
            (345.0, c),
            (405.0, d),
            (465.0, d1),
            (525.0, d2),
        ]:
            page.add_text(x, row_y, str(val), size=9.0)
        row_y -= 16.0

    tot_a = sum(r[2] for r in rows)
    tot_b = sum(r[3] for r in rows)
    tot_c = sum(r[4] for r in rows)
    tot_d = sum(r[5] for r in rows)
    tot_d1 = sum(r[6] for r in rows)
    tot_d2 = sum(r[7] for r in rows)
    page.add_text(65.0, row_y, "Gesamt", size=9.0)
    for x, val in [
        (225.0, tot_a),
        (285.0, tot_b),
        (345.0, tot_c),
        (405.0, tot_d),
        (465.0, tot_d1),
        (525.0, tot_d2),
    ]:
        page.add_text(x, row_y, str(val), size=9.0)
    row_y -= 24.0
    for fline in footer_lines or []:
        page.add_text(25.0, row_y, fline, size=9.0)
        row_y -= 14.0
    return build_pdf_bytes([page])


# ---------------------------------------------------------------------------
# M4: Unit kind classification across whole municipalities, joined districts,
# polling districts, and unknown names
# ---------------------------------------------------------------------------


def test_m4_county_page_whole_municipalities_are_total_not_ballot_box(tmp_path: Path) -> None:
    """Whole municipalities on a county page get kind='total' (county and filtered reads)."""
    doc = (
        "<html><head><meta charset='utf-8'></head><body>"
        "<select name='gruppen'>"
        "<option value='0'>Endergebnis</option>"
        "<option value='1'>01 Neuburg am See, GW WK 1 bis 4, Altdorf</option>"
        "<option value='2'>02 Seedorf</option>"
        "<option value='3'>03 Nordst., Osthausen</option>"
        "</select>"
        "<script>\n"
        'titel = "Kreiswahl 2013";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 6; panz = 2;\n"
        "beznamen = new Array(\n"
        '  "Neuburg am See GW WK 1 bis 4",\n'
        '  "Altdorf",\n'
        '  "Seedorf",\n'
        '  "Nordstadt",\n'
        '  "Osthausen",\n'
        '  "Wiesental"\n'
        ");\n"
        'pnamen = new Array("ALP", "BVP");\n'
        "gidx = new Array(0, 2, 3, 6);\n"
        "gdata = new Array(1, 2, 3, 4, 5, 6);\n"
        "erg = new Array(\n"
        "  100, 80, 190, 400,\n"
        "  90, 70, 170, 350,\n"
        "  80, 60, 150, 300,\n"
        "  70, 50, 130, 250,\n"
        "  60, 40, 110, 220,\n"
        "  50, 30, 90, 180\n"
        ");\n"
        "</script></body></html>"
    )
    p = tmp_path / "county_whole_munis.html"
    p.write_text(doc, encoding="utf-8")

    r_county = read_election_file(p, key=SEELAND_COUNTY)
    kinds = {u.printed_name: u.kind for u in r_county.units}
    assert kinds == {
        "Neuburg am See GW WK 1 bis 4": "municipality_part",
        "Altdorf": "total",
        "Seedorf": "total",
        "Nordstadt": "total",
        "Osthausen": "total",
        "Wiesental": "total",
    }
    assert all(u.number == "" for u in r_county.units)

    # Filtered by municipality name also keeps kind='total' (never ballot_box)
    r_altdorf = read_election_file(p, key=ALTDORF_ARS, area_name="Altdorf")
    assert len(r_altdorf.units) == 1
    assert r_altdorf.units[0].kind == "total"


def test_m4_joined_districts_in_any_wording_are_municipality_part(tmp_path: Path) -> None:
    """Joined districts in varied German wordings become municipality_part in PC-Wahl and PDF."""
    js_doc = (
        'titel = "Kreiswahl 2013";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 6; panz = 2;\n"
        "beznamen = new Array(\n"
        '  "Altdorf WK 1 bis 4",\n'
        '  "Altdorf Wahlbezirk 1 bis 4",\n'
        '  "Altdorf Bezirke 5 - 8",\n'
        '  "Stimmbezirke 1, 2 und 3",\n'
        '  "Neuburg GW WK I bis III",\n'
        '  "Rathaus WK 3"\n'
        ");\n"
        'pnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(\n"
        "  60, 40, 100, 200,\n"
        "  55, 45, 100, 200,\n"
        "  50, 50, 100, 200,\n"
        "  45, 55, 100, 200,\n"
        "  40, 60, 100, 200,\n"
        "  35, 65, 100, 200\n"
        ");\n"
    )
    p_js = tmp_path / "joined_variants.js"
    p_js.write_text(js_doc, encoding="utf-8")
    r_js = read_election_file(p_js, key=SEELAND_COUNTY)
    kinds_js = {u.printed_name: u.kind for u in r_js.units}
    assert kinds_js == {
        "Altdorf WK 1 bis 4": "municipality_part",
        "Altdorf Wahlbezirk 1 bis 4": "municipality_part",
        "Altdorf Bezirke 5 - 8": "municipality_part",
        "Stimmbezirke 1, 2 und 3": "municipality_part",
        "Neuburg GW WK I bis III": "municipality_part",
        "Rathaus WK 3": "ballot_box",
    }

    # Same class in a PDF table: joined districts get municipality_part, single numbered gets ballot_box
    pdf_bytes = _build_gridded_pdf(
        [
            ("1", "Rathaus", 200, 100, 0, 100, 60, 40),
            ("", "Wahlbezirke 3 bis 5", 400, 200, 0, 200, 110, 90),
            ("", "Stimmbezirke 6 und 7", 300, 150, 0, 150, 80, 70),
        ]
    )
    p_pdf = tmp_path / "joined_districts.pdf"
    p_pdf.write_bytes(pdf_bytes)
    r_pdf = read_election_file(p_pdf, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert [(u.printed_name, u.kind, u.number) for u in r_pdf.units] == [
        ("Rathaus", "ballot_box", "1"),
        ("Wahlbezirke 3 bis 5", "municipality_part", ""),
        ("Stimmbezirke 6 und 7", "municipality_part", ""),
    ]


def test_m4_polling_venues_are_ballot_box_and_unknown_name_emits_note(tmp_path: Path) -> None:
    """Polling venues/numbered units are ballot_box; unknown bare names are noted, never ballot_box."""
    js_doc = (
        'titel = "Kreiswahl 2018";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 4; panz = 2;\n"
        "beznamen = new Array(\n"
        '  "Gasthof Nord (1.1)",\n'
        '  "Gemeindehaus Altdorf",\n'
        '  "Grundschule Nord",\n'
        '  "Sondergebiet Alpha"\n'
        ");\n"
        'pnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(\n"
        "  60, 40, 100, 200,\n"
        "  50, 50, 100, 200,\n"
        "  40, 60, 100, 200,\n"
        "  30, 70, 100, 200\n"
        ");\n"
    )
    p_js = tmp_path / "unknown_unit.js"
    p_js.write_text(js_doc, encoding="utf-8")
    r_js = read_election_file(p_js, key=SEELAND_COUNTY)
    by_name = {u.printed_name: u.kind for u in r_js.units}
    assert by_name["Gasthof Nord (1.1)"] == "ballot_box"
    assert by_name["Gemeindehaus Altdorf"] == "ballot_box"
    assert by_name["Grundschule Nord"] == "ballot_box"
    assert by_name["Sondergebiet Alpha"] != "ballot_box"
    assert any(n.code == "source_remark" and "Sondergebiet Alpha" in n.message for n in r_js.notes)

    # Unknown unnumbered unit in a PDF table also never silently becomes ballot_box
    pdf_bytes = _build_gridded_pdf(
        [
            ("1", "Rathaus", 200, 100, 0, 100, 60, 40),
            ("", "Sondergebiet Alpha", 200, 100, 0, 100, 50, 50),
        ]
    )
    p_pdf = tmp_path / "unknown_unit.pdf"
    p_pdf.write_bytes(pdf_bytes)
    r_pdf = read_election_file(p_pdf, key=NEUBURG_ARS, area_name="Neuburg am See")
    by_name_pdf = {u.printed_name: u.kind for u in r_pdf.units}
    assert by_name_pdf["Rathaus"] == "ballot_box"
    assert by_name_pdf["Sondergebiet Alpha"] != "ballot_box"
    assert any(n.code == "source_remark" and "Sondergebiet Alpha" in n.message for n in r_pdf.notes)


def test_m4_whole_municipality_with_sibling_postal_uses_valid_excluded_mode(
    tmp_path: Path,
) -> None:
    """Whole municipality in a group with a postal unit uses postal_mode='excluded' (never 'separate')."""
    doc = (
        "<html><head><meta charset='utf-8'></head><body>"
        "<select name='gruppen'>"
        "<option value='1'>01 Altdorf</option>"
        "</select>"
        "<script>\n"
        'titel = "Kreiswahl 2013";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 2; panz = 2;\n"
        'beznamen = new Array("Altdorf", "Briefwahl Altdorf");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        "gidx = new Array(0, 2);\n"
        "gdata = new Array(1, 2);\n"
        "erg = new Array(90, 70, 170, 350, 30, 20, 50, 0);\n"
        "</script></body></html>"
    )
    p = tmp_path / "muni_with_postal.html"
    p.write_text(doc, encoding="utf-8")
    r = read_election_file(p, key=SEELAND_COUNTY)
    by_name = {u.printed_name: (u.kind, u.postal_mode) for u in r.units}
    assert by_name == {
        "Altdorf": ("total", "excluded"),
        "Briefwahl Altdorf": ("postal", None),
    }


# ---------------------------------------------------------------------------
# M6: HTML & PDF result status outside table head and contradicting statuses
# ---------------------------------------------------------------------------


def test_m6_html_status_above_table_and_below_gesamt(tmp_path: Path) -> None:
    """HTML heading above <table> or row below Gesamt sets result_status='preliminary'."""
    p_above = tmp_path / "status_above.html"
    p_above.write_text(
        _simple_html_table(above="<h1>Vorläufiges Endergebnis</h1>"),
        encoding="utf-8",
    )
    r_above = read_election_file(p_above, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r_above.result_status == "preliminary"

    p_below = tmp_path / "status_below.html"
    p_below.write_text(
        _simple_html_table(
            below_gesamt="<tr><td></td><td colspan=4>Vorläufiges Endergebnis</td></tr>"
        ),
        encoding="utf-8",
    )
    r_below = read_election_file(p_below, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r_below.result_status == "preliminary"


def test_m6_html_contradicting_status_yields_unstated_with_note(tmp_path: Path) -> None:
    """Contradicting HTML statuses (above table vs below Gesamt) yield unstated + note naming both."""
    p = tmp_path / "status_conflict.html"
    p.write_text(
        _simple_html_table(
            above="<h1>Endergebnis</h1>",
            below_gesamt="<tr><td></td><td colspan=4>Vorläufiges Ergebnis</td></tr>",
        ),
        encoding="utf-8",
    )
    r = read_election_file(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r.result_status == "unstated"
    conflict_notes = [
        n for n in r.notes if n.code == "source_remark" and "Result status conflict" in n.message
    ]
    assert conflict_notes, f"Expected status conflict note, got: {[n.message for n in r.notes]}"
    msg = conflict_notes[0].message
    assert "Endergebnis" in msg and "Vorläufiges Ergebnis" in msg


def test_m6_pdf_footer_status_and_contradicting_status(tmp_path: Path) -> None:
    """PDF footer-only status sets preliminary; contradicting preamble/footer yields unstated + note."""
    p_footer = tmp_path / "pdf_footer_prelim.pdf"
    p_footer.write_bytes(
        _build_gridded_pdf(
            [("1", "Rathaus", 200, 100, 0, 100, 60, 40)],
            preamble_lines=["Gemeindewahl 2018"],
            footer_lines=["Vorläufiges Endergebnis"],
        )
    )
    r_footer = read_election_file(p_footer, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r_footer.result_status == "preliminary"

    p_conflict = tmp_path / "pdf_status_conflict.pdf"
    p_conflict.write_bytes(
        _build_gridded_pdf(
            [("1", "Rathaus", 200, 100, 0, 100, 60, 40)],
            preamble_lines=["Gemeindewahl 2018", "Endergebnis"],
            footer_lines=["Vorläufiges Ergebnis"],
        )
    )
    r_conflict = read_election_file(p_conflict, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r_conflict.result_status == "unstated"
    conflict_notes = [
        n
        for n in r_conflict.notes
        if n.code == "source_remark" and "Result status conflict" in n.message
    ]
    assert conflict_notes, (
        f"Expected status conflict note, got: {[n.message for n in r_conflict.notes]}"
    )
    msg = conflict_notes[0].message
    assert "Endergebnis" in msg and "Vorläufiges Ergebnis" in msg
