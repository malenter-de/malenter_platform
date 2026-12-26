"""Regression tests for Review 3 findings M2 (unit kinds), L2 (PC-Wahl seats), and L8 (content dispatch).

Written failing-first against the class of each defect:
- M2: joined districts in any wording (including bare ranges, repeated keywords,
  slash ranges, ``Ortsteile`` with parenthesised codes, and PDF number-cell
  ranges like ``3-5``) become ``municipality_part``, never ``ballot_box``;
  whole municipalities whose names end in building words (``Neuhaus``,
  ``Altenkrug``, ``Bergheim``) match their county group and become ``total``.
- L2: single-municipality PC-Wahl files preserve seat allocations whether or
  not the caller passes ``area_name``.
- L8: HTML tables, PC-Wahl HTML, and PDFs saved under misleading spreadsheet/CSV
  suffixes (such as ``.xls`` or ``.csv``) are dispatched by content.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_election_file

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"
SEELAND_COUNTY = "99077"


def _build_pdf_with_rows(rows: list[tuple[str, str, int, int, int, int, int]]) -> bytes:
    xs = [20.0, 65.0, 210.0, 270.0, 330.0, 390.0, 450.0, 510.0]
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(25.0, 560.0, "Gemeindewahl 2018", size=10.0)
    for x in xs:
        page.add_line(x, 320.0, x, 520.0)
    for x, t in [
        (25.0, "Nr"),
        (70.0, "Bereich"),
        (215.0, "Wahlb."),
        (275.0, "Wähler"),
        (335.0, "Gültige"),
        (395.0, "ALP"),
        (455.0, "BVP"),
    ]:
        page.add_text(x, 505.0, t, size=9.0)
    for x, t in [(215.0, "A"), (275.0, "B"), (335.0, "D"), (395.0, "D1"), (455.0, "D2")]:
        page.add_text(x, 490.0, t, size=9.0)
    y = 470.0
    for nr, name, a, b, d, d1, d2 in rows:
        if nr:
            page.add_text(28.0, y, nr, size=9.0)
        page.add_text(70.0, y, name, size=9.0)
        for x, val in [(225.0, a), (285.0, b), (345.0, d), (405.0, d1), (465.0, d2)]:
            page.add_text(x, y, str(val), size=9.0)
        y -= 18.0
    page.add_text(70.0, y, "Gesamt", size=9.0)
    for x, val in [
        (225.0, sum(r[2] for r in rows)),
        (285.0, sum(r[3] for r in rows)),
        (345.0, sum(r[4] for r in rows)),
        (405.0, sum(r[5] for r in rows)),
        (465.0, sum(r[6] for r in rows)),
    ]:
        page.add_text(x, y, str(val), size=9.0)
    return build_pdf_bytes([page])


# ---------------------------------------------------------------------------
# M2: Joined districts in any wording & municipalities ending in venue words
# ---------------------------------------------------------------------------


def test_m2_joined_districts_in_varied_wordings_are_never_ballot_box(tmp_path: Path) -> None:
    """Joined districts with bare ranges, repeated keywords, slashes, or PDF Nr ranges -> municipality_part."""
    js_doc = (
        'titel = "Kreiswahl 2013";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 5; panz = 2;\n"
        "beznamen = new Array(\n"
        '  "Neuburg 1 bis 4",\n'
        '  "Neuburg Wahlbezirk 3 und Wahlbezirk 4",\n'
        '  "Bezirk 3/4",\n'
        '  "Neuburg Ortsteile 1 bis 4 (1.1)",\n'
        '  "Südbereich 5 - 7"\n'
        ");\n"
        'pnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(\n"
        "  60, 40, 100, 200,\n"
        "  60, 40, 100, 200,\n"
        "  60, 40, 100, 200,\n"
        "  60, 40, 100, 200,\n"
        "  60, 40, 100, 200\n"
        ");\n"
    )
    p_js = tmp_path / "joined_any_wording.js"
    p_js.write_text(js_doc, encoding="utf-8")
    r_js = read_election_file(p_js, key=SEELAND_COUNTY)
    assert [(u.printed_name, u.kind, u.number) for u in r_js.units] == [
        ("Neuburg 1 bis 4", "municipality_part", ""),
        ("Neuburg Wahlbezirk 3 und Wahlbezirk 4", "municipality_part", ""),
        ("Bezirk 3/4", "municipality_part", ""),
        ("Neuburg Ortsteile 1 bis 4 (1.1)", "municipality_part", ""),
        ("Südbereich 5 - 7", "municipality_part", ""),
    ]

    p_pdf = tmp_path / "joined_pdf_ranges.pdf"
    p_pdf.write_bytes(
        _build_pdf_with_rows(
            [
                ("1", "Rathaus", 200, 100, 100, 60, 40),
                ("", "Ortsteile 3 bis 5", 300, 150, 150, 90, 60),
                ("3-5", "Nordbereich", 300, 150, 150, 80, 70),
                ("6/7", "Südbereich", 200, 100, 100, 50, 50),
            ]
        )
    )
    r_pdf = read_election_file(p_pdf, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert [(u.printed_name, u.kind, u.number) for u in r_pdf.units] == [
        ("Rathaus", "ballot_box", "1"),
        ("Ortsteile 3 bis 5", "municipality_part", ""),
        ("Nordbereich", "municipality_part", ""),
        ("Südbereich", "municipality_part", ""),
    ]


def test_m2_county_municipalities_ending_in_building_words_are_total(tmp_path: Path) -> None:
    """Whole municipalities named Neuhaus, Altenkrug, Bergheim get kind='total', never ballot_box."""
    doc = (
        "<html><head><meta charset='utf-8'></head><body>"
        "<select name='gruppen'>"
        "<option value='0'>Endergebnis</option>"
        "<option value='1'>1 Neuhaus, Altenkrug, Bergheim</option>"
        "</select>"
        "<script>\n"
        'titel = "Kreiswahl 2013";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 3; panz = 2;\n"
        'beznamen = new Array("Neuhaus", "Altenkrug", "Bergheim");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        "gidx = new Array(0, 3);\n"
        "gdata = new Array(1, 2, 3);\n"
        "erg = new Array(60, 40, 100, 200, 55, 45, 100, 200, 50, 50, 100, 200);\n"
        "</script></body></html>"
    )
    p = tmp_path / "county_muni_suffixes.html"
    p.write_text(doc, encoding="utf-8")
    r = read_election_file(p, key=SEELAND_COUNTY)
    assert [(u.printed_name, u.kind) for u in r.units] == [
        ("Neuhaus", "total"),
        ("Altenkrug", "total"),
        ("Bergheim", "total"),
    ]


# ---------------------------------------------------------------------------
# L2: Single-municipality PC-Wahl seats preserved with and without area_name
# ---------------------------------------------------------------------------


def test_l2_single_municipality_pcwahl_keeps_seats_with_or_without_area_name(
    tmp_path: Path,
) -> None:
    """A single-municipality PC-Wahl file emits the same seats whether or not area_name is given."""
    js_doc = (
        'titel = "Gemeindewahl 2018";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "vorl = false;\n"
        "banz = 1; panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("ALP", "BVP");\n'
        "erg = new Array(60, 40, 100, 200);\n"
        "mitsitz = true;\n"
        "sitze = new Array(11, 8);\n"
    )
    p = tmp_path / "single_muni_seats.js"
    p.write_text(js_doc, encoding="utf-8")

    with pytest.raises(ElectionFileError, match=r"\[missing_area_name\]"):
        read_election_file(p, key=NEUBURG_ARS)
    r_county = read_election_file(p, key=NEUBURG_ARS[:5])
    r_with = read_election_file(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert len(r_county.printed_totals) == 1
    assert len(r_with.printed_totals) == 1
    assert (
        r_county.printed_totals[0].contests[0].seats == r_with.printed_totals[0].contests[0].seats
    )
    seats = r_with.printed_totals[0].contests[0].seats
    assert seats is not None
    assert [(s.option_position, s.seats) for s in seats.options] == [(1, 11), (2, 8)]


# ---------------------------------------------------------------------------
# L8: Content-based dispatch even when saved under .xls or .csv suffix
# ---------------------------------------------------------------------------


def test_l8_html_and_pdf_saved_under_xls_or_csv_extension_dispatched_by_content(
    tmp_path: Path,
) -> None:
    """HTML tables, PC-Wahl HTML, and PDFs saved as .xls/.csv are dispatched by content."""
    html_table = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr><td>ALP</td><td>60</td></tr>"
        "<tr><td>BVP</td><td>40</td></tr>"
        "<tr><td>Gesamt</td><td>100</td></tr>"
        "</table></body></html>"
    )
    p_html_xls = tmp_path / "export.xls"
    p_html_xls.write_text(html_table, encoding="utf-8")
    r_html = read_election_file(p_html_xls, key=NEUBURG_ARS)
    assert r_html.printed_totals[0].contests[0].turnout.valid == 100

    p_pdf_xls = tmp_path / "table.xls"
    p_pdf_xls.write_bytes(_build_pdf_with_rows([("1", "Rathaus", 200, 100, 100, 60, 40)]))
    r_pdf = read_election_file(p_pdf_xls, key=NEUBURG_ARS)
    assert r_pdf.units[0].contests[0].turnout.valid == 100

    pcwahl_html = (
        "<html><body><script>\n"
        'titel = "Bürgermeisterwahl 2016";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "banz = 1; panz = 2;\n"
        'beznamen = new Array("Rathaus (1.1)");\n'
        'pnamen = new Array("Muster, Anna", "Beispiel, Karl");\n'
        "erg = new Array(60, 40, 100, 200);\n"
        "</script></body></html>"
    )
    p_pc_csv = tmp_path / "page.csv"
    p_pc_csv.write_text(pcwahl_html, encoding="utf-8")
    r_pc = read_election_file(p_pc_csv, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert r_pc.units[0].contests[0].turnout.voters == 100
