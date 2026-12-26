"""Integration tests with invented municipality fixtures across all four local forms.

Uses the invented municipality "Neuburg am See" (ARS ``990770042042``), neighbour
"Altdorf" (``990770099099``), and county "Seelandkreis" (``99077``). No real
municipality, key, or archived file is copied into the repository.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import (
    read_election_file,
    reading_from_json,
    reading_to_json,
)

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.integration

NEUBURG_ARS = "990770042042"
SEELAND_COUNTY = "99077"


def test_form1_pcwahl_js_two_vote_with_postal_and_mayor_preliminary(tmp_path: Path) -> None:
    """PC-Wahl JS form: state two-vote election (with postal unit) and preliminary mayor."""
    state_js = (
        'titel = "LW 17 Ergebnis Erststimmen";\n'
        'gemeinde = "Kreisverwaltung Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "vorl = false;\n"
        'about = "Erfasst: 4 Gemeinden<br>Status: endg&uuml;ltig<br>Stand: 09.05.2017, 10:00 Uhr";\n'
        "banz = 4; panz = 2; zwpanz = 3;\n"
        "beznamen = new Array(\n"
        '  "Gemeinde Neuburg am See BW 1 (16.17.77949.B1)",\n'
        '  "Neuburg am See 1 (16.17.77042.1)",\n'
        '  "Neuburg am See 2 (16.17.77042.2)",\n'
        '  "Altdorf 1 (16.17.77099.1)"\n'
        ");\n"
        'pnamen = new Array("ALP", "BVP");\n'
        'zwpnamen = new Array("ALP", "BVP", "CVP");\n'
        'befnamen = new Array("Neuburg am See", "Altdorf");\n'
        "befnr = new Array(1, 2);\n"
        "gidx = new Array(0, 3, 4);\n"
        "gdata = new Array(1, 2, 3, 4);\n"
        # erg: [opt1, opt2, voters, entitled] per unit
        "erg = new Array(\n"
        "  60, 38, 100, 0,\n"
        "  120, 75, 200, 400,\n"
        "  90, 58, 150, 300,\n"
        "  80, 65, 150, 300\n"
        ");\n"
        "zwerg = new Array(\n"
        "  55, 35, 9, 100, 0,\n"
        "  110, 70, 18, 200, 400,\n"
        "  85, 50, 14, 150, 300,\n"
        "  75, 60, 12, 150, 300\n"
        ");\n"
        'wbges = "60,0";\n'  # 600 / 1000 = 60.0%
        'grwbet = new Array("64,3", "50,0");\n'  # group 1: 450/700=64.3%, group 2: 150/300=50.0%
    )
    p_state = tmp_path / "state_two_vote.js"
    p_state.write_bytes(state_js.encode("cp1252"))

    r = read_election_file(p_state, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert reading_from_json(reading_to_json(r)) == r
    assert r.election.kind == "state"
    assert r.election.year == 2017
    assert r.result_status == "final"
    assert len(r.contests) == 2
    assert [u.kind for u in r.units] == ["postal", "ballot_box", "ballot_box"]
    assert [u.postal_mode for u in r.units] == [None, "separate", "separate"]
    assert all(u.area_key == NEUBURG_ARS and u.area_key_source == "supplied" for u in r.units)
    assert not any("Share mismatch" in n.message for n in r.notes)
    # Check sum of entitled/voters/second valid across Neuburg am See units
    assert sum(u.contests[0].turnout.entitled or 0 for u in r.units) == 700
    assert sum(u.contests[0].turnout.voters or 0 for u in r.units) == 450
    assert sum(v.votes or 0 for u in r.units for v in u.contests[1].votes) == 446

    mayor_js = (
        'titel = "Bürgermeisterwahl 2016";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Vorläufiges Endergebnis";\n'
        "vorl = true;\n"
        'about = "Status: vorl&auml;ufig<br>Stand: 31.05.2016, 18:50 Uhr";\n'
        "banz = 2; panz = 2;\n"
        'beznamen = new Array("Gasthof Nord (1.1)", "Feuerwehr Süd (1.2)");\n'
        'pnamen = new Array("Muster, Anna", "Beispiel, Karl");\n'
        "erg = new Array(110, 88, 200, 400, 95, 102, 200, 350);\n"
        'wbges = "53,3";\n'  # 400 / 750 = 53.33%
    )
    p_mayor = tmp_path / "mayor_prelim.js"
    p_mayor.write_bytes(mayor_js.encode("cp1252"))
    rm = read_election_file(p_mayor, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert reading_from_json(reading_to_json(rm)) == rm
    assert rm.election.kind == "mayor"
    assert rm.election.year == 2016
    assert rm.result_status == "preliminary"
    assert [o.kind for o in rm.contests[0].options] == ["candidate", "candidate"]
    assert [u.number for u in rm.units] == ["1", "2"]
    assert all(u.postal_mode is None for u in rm.units)
    assert sum(1 for n in rm.notes if n.code == "postal_mode_unstated") == 2


def test_form2_pcwahl_html_municipality_parts_and_county_seats(tmp_path: Path) -> None:
    """PC-Wahl embedded HTML: municipality_part units (never summed) and whole-county seats."""
    html_doc = (
        "<html><head><meta charset='windows-1252'></head><body>"
        "<select name='gruppen'>"
        "<option value='0'>Seelandkreis</option>"
        "<option value='1'>01 Neuburg am See, GW WK 5 bis 8</option>"
        "<option value='2'>02 Neuburg am See, GW WK 1 bis 4, Altdorf</option>"
        "</select>"
        "<script>\n"
        'titel = "Kreiswahl 2013";\n'
        'gemeinde = "Seelandkreis";\n'
        'zw = "Endergebnis";\n'
        "banz = 3; panz = 3;\n"
        'beznamen = new Array("Neuburg am See GW WK 5 bis 8", "Neuburg am See GW WK 1 bis 4", "Altdorf");\n'
        'pnamen = new Array("ALP", "BVP", "Sommer, K.");\n'
        "gidx = new Array(0, 1, 3);\n"
        "gdata = new Array(1, 2, 3);\n"
        "erg = new Array(\n"
        "  200, 140, 10, 360, 700,\n"
        "  120, 90, 5, 220, 400,\n"
        "  100, 80, 0, 190, 350\n"
        ");\n"
        "mitsitz = true;\n"
        "sitze = new Array(15, 11, 0);\n"
        'wbges = "53,1";\n'  # 770 / 1450 = 53.10%
        "</script></body></html>"
    )
    p = tmp_path / "county_2013.html"
    p.write_bytes(html_doc.encode("cp1252"))

    # Municipality filter picks ONLY the two municipality_part units (not Altdorf!) and does NOT sum them
    r_muni = read_election_file(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert reading_from_json(reading_to_json(r_muni)) == r_muni
    assert r_muni.election.kind == "district_council"
    assert r_muni.election.year == 2013
    assert [u.printed_name for u in r_muni.units] == [
        "Neuburg am See GW WK 5 bis 8",
        "Neuburg am See GW WK 1 bis 4",
    ]
    assert all(u.kind == "municipality_part" for u in r_muni.units)
    assert all(u.number == "" for u in r_muni.units)
    assert r_muni.printed_totals == ()
    assert [o.kind for o in r_muni.contests[0].options] == ["list", "list", "candidate"]

    # County-level read keeps all 3 units AND emits the whole-county seat allocation in printed_totals
    r_county = read_election_file(p, key=SEELAND_COUNTY)
    assert len(r_county.units) == 3
    assert [u.kind for u in r_county.units] == [
        "municipality_part",
        "municipality_part",
        "total",
    ]
    assert len(r_county.printed_totals) == 1
    tot_seats = r_county.printed_totals[0].contests[0].seats
    assert tot_seats is not None
    assert [(s.option_position, s.seats) for s in tot_seats.options] == [(1, 15), (2, 11), (3, 0)]


def test_form3_excel_exported_html_with_seats_and_hidden_footer(tmp_path: Path) -> None:
    """Spreadsheet-exported HTML form: cp1252, colspan/rowspan, seats, hidden trailing row."""
    doc = (
        "<html><head>"
        "<meta http-equiv=Content-Type content='text/html; charset=windows-1252'>"
        "</head><body><table>"
        "<tr><td></td><td>Seelandkreis</td><td></td>"
        "<td colspan=2 rowspan=3>Gemeindewahl&nbsp;&nbsp;am 25. Mai 2008</td></tr>"
        "<tr><td></td><td>Der Landrat</td></tr>"
        "<tr><td></td><td>Kreiswahlleiter</td></tr>"
        "<tr><td></td><td colspan=4>Neuburg am See</td></tr>"
        "<tr><td></td><td></td><td></td><td>Anzahl</td><td>in %</td></tr>"
        "<tr><td></td><td>Wahlberechtigte</td><td></td><td>1.000</td><td></td></tr>"
        "<tr><td></td><td>Wähler/-innen</td><td></td><td>520</td><td>52,0%</td></tr>"
        "<tr><td></td><td>Ungültig</td><td></td><td>20</td><td>3,8%</td></tr>"
        "<tr><td></td><td>Gültig</td><td></td><td>500</td><td>96,2%</td></tr>"
        "<tr><td></td><td></td><td></td><td></td><td></td><td>Sitze</td></tr>"
        "<tr><td></td><td>ALP</td><td></td><td>260</td><td>52,0%</td><td>10</td></tr>"
        "<tr><td></td><td>BVP</td><td></td><td>150</td><td>30,0%</td><td>6</td></tr>"
        "<tr><td></td><td>FWN</td><td></td><td>90</td><td>18,0%</td><td>3</td></tr>"
        "<tr><td></td><td>Gesamt</td><td></td><td>500</td><td>100,0%</td><td>19</td></tr>"
        "<tr height=0 style='display:none'><td></td><td></td><td></td><td></td></tr>"
        "</table></body></html>"
    )
    p = tmp_path / "neuburg_2008.htm"
    p.write_bytes(doc.encode("cp1252"))

    r = read_election_file(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert reading_from_json(reading_to_json(r)) == r
    assert r.election.kind == "municipal_council"
    assert str(r.election.election_date) == "2008-05-25"
    assert r.result_status == "unstated"
    assert r.units == ()
    assert len(r.printed_totals) == 1
    tot = r.printed_totals[0]
    assert tot.area_key == NEUBURG_ARS
    assert tot.area_key_source == "supplied"
    assert tot.postal_mode is None
    assert tot.contests[0].turnout.entitled == 1000
    assert tot.contests[0].turnout.voters == 520
    assert tot.contests[0].turnout.invalid == 20
    assert tot.contests[0].turnout.valid == 500
    assert tot.contests[0].seats is not None
    assert tot.contests[0].seats.awarded == 19
    assert not any("Share mismatch" in n.message for n in r.notes)


def test_form4_pdf_multipage_gridded_and_ungridded_mayor(tmp_path: Path) -> None:
    """PDF form: 2-page gridded table with B1+B2b and 1-page ungridded mayor with side box."""
    xs = [20.0, 50.0, 170.0, 230.0, 290.0, 360.0, 420.0, 480.0, 540.0, 600.0]

    def add_header(page: PdfPageSpec) -> None:
        for x in xs:
            page.add_line(x, 320.0, x, 530.0)
        for x, t in [
            (175.0, "Wahlb."),
            (235.0, "Wähler"),
            (295.0, "gemäß"),
            (365.0, "Ungült."),
            (425.0, "Gültige"),
            (485.0, "ALP"),
            (545.0, "Bürger-"),
        ]:
            page.add_text(x, 515.0, t, size=9.0)
        for x, t in [(545.0, "liste")]:
            page.add_text(x, 504.0, t, size=9.0)
        for x, t in [
            (25.0, "Nr"),
            (55.0, "Bereich"),
            (175.0, "A"),
            (235.0, "B"),
            (295.0, "B1+B2b"),
            (365.0, "C"),
            (425.0, "D"),
            (485.0, "D1"),
            (545.0, "D2"),
        ]:
            page.add_text(x, 490.0, t, size=9.0)

    p1 = PdfPageSpec(width=842.0, height=595.0)
    add_header(p1)
    for x, t in [
        (28.0, "1"),
        (55.0, "Rathaus"),
        (185.0, "400"),
        (245.0, "200"),
        (305.0, "200"),
        (375.0, "4"),
        (435.0, "196"),
        (495.0, "120"),
        (555.0, "76"),
    ]:
        p1.add_text(x, 470.0, t, size=9.0)
    for x, t in [
        (55.0, "in %"),
        (245.0, "50"),
        (305.0, "100"),
        (375.0, "2"),
        (435.0, "98"),
        (495.0, "61,2"),
        (555.0, "38,8"),
    ]:
        p1.add_text(x, 455.0, t, size=9.0)

    p2 = PdfPageSpec(width=842.0, height=595.0)
    add_header(p2)
    for x, t in [
        (28.0, "2"),
        (55.0, "Schule"),
        (185.0, "300"),
        (245.0, "150"),
        (305.0, "150"),
        (375.0, "6"),
        (435.0, "144"),
        (495.0, "80"),
        (555.0, "64"),
    ]:
        p2.add_text(x, 470.0, t, size=9.0)
    for x, t in [
        (55.0, "in %"),
        (245.0, "50"),
        (305.0, "100"),
        (375.0, "4"),
        (435.0, "96"),
        (495.0, "55,6"),
        (555.0, "44,4"),
    ]:
        p2.add_text(x, 455.0, t, size=9.0)
    for x, t in [
        (55.0, "Gesamt"),
        (185.0, "700"),
        (245.0, "350"),
        (305.0, "350"),
        (375.0, "10"),
        (435.0, "340"),
        (495.0, "200"),
        (555.0, "140"),
    ]:
        p2.add_text(x, 435.0, t, size=9.0)
    for x, t in [
        (55.0, "in %"),
        (245.0, "50"),
        (305.0, "100"),
        (375.0, "2,9"),
        (435.0, "97,1"),
        (495.0, "58,8"),
        (555.0, "41,2"),
    ]:
        p2.add_text(x, 420.0, t, size=9.0)

    pdf_path = tmp_path / "gw_multipage.pdf"
    pdf_path.write_bytes(build_pdf_bytes([p1, p2]))
    r = read_election_file(pdf_path, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert reading_from_json(reading_to_json(r)) == r
    assert [o.printed_name for o in r.contests[0].options] == ["ALP", "Bürgerliste"]
    assert len(r.units) == 2
    assert all(u.postal_mode == "included" for u in r.units)
    assert r.printed_totals[0].contests[0].turnout.valid == 340
    assert not any("Share mismatch" in n.message for n in r.notes)
