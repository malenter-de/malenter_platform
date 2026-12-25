"""Integration tests for state/portal edge cases (wards, duplicates, companion scopes)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from election_files import ElectionFileError, ZipLimitError, read_election_file

from ._xlsx_helper import CITY_KEY, TARGET_ARS, TWIN_ARS, write_minimal_xlsx

pytestmark = pytest.mark.integration


def test_state_and_county_constituency_tail_is_not_emitted_as_ward(tmp_path: Path) -> None:
    """Reproduce M2: 14-digit key tail matching constituency must not invent a ``ward``."""
    comp_ltw = write_minimal_xlsx(
        tmp_path / "ltw_comp.xlsx",
        [
            (
                "Feldbezeichner",
                [
                    ["Zuordnung der Parteien der Landtagswahl 2022"],
                    ["", "ALP", "ALP"],
                    ["", "D1", "F1"],
                ],
                None,
                None,
            )
        ],
    )
    csv_ltw = tmp_path / "ergebnis-download-landtag.csv"
    csv_ltw.write_text(
        "Wahlkreis;Wahlbezirk Nr.;Erfassungsgebietsart;Gemeinde/Amt Nr.;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehler gesamt (B);Waehler ohne Wahlschein;Waehler mit Wahlschein;"
        "Urnenwaehler mit Wahlschein in Urnenwahllokal;Briefwaehler mit Wahlschein in Urnenwahllokal;"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;\n"
        f"9916;77042001;STIMMBEZIRK;{TARGET_ARS}16;300;240;60;0;180;150;30;0;30;2;178;178;1;179;179;\n",
        encoding="utf-8-sig",
    )
    r_ltw = read_election_file(csv_ltw, key=TARGET_ARS, companion=comp_ltw)
    assert not any(a.level == "ward" for a in r_ltw.units[0].areas)
    assert any(
        a.level == "state_constituency" and a.key == "16" and a.name is None
        for a in r_ltw.units[0].areas
    )

    # County-form CSV: 14-digit Gemeinde suffix 14 matches county constituency 9907714 -> no ward.
    comp_kw = write_minimal_xlsx(
        tmp_path / "kw_comp.xlsx",
        [
            (
                "Kreise",
                [
                    [
                        "Kreis",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                    ],
                    ["Seelandkreis", "99077", "D1", "ALP", "Allgemeine Liste Partei"],
                ],
                None,
                None,
            )
        ],
    )
    csv_kw = tmp_path / "ergebnis-download-kreiswahl.csv"
    csv_kw.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;\n"
        f"{TARGET_ARS}14;9907714;77042001;STIMMBEZIRK;;;N;300;250;50;0;160;130;30;0;30;2;158;158;\n",
        encoding="utf-8-sig",
    )
    r_kw = read_election_file(csv_kw, key=TARGET_ARS, companion=comp_kw)
    assert not any(a.level == "ward" for a in r_kw.units[0].areas)
    assert any(
        a.level == "county_constituency" and a.key == "14" and a.name is None
        for a in r_kw.units[0].areas
    )

    # Independent city in municipal-form CSV: 7-digit Wahlkreisnummer 9900101 IS a municipal ward.
    comp_city = write_minimal_xlsx(
        tmp_path / "city_comp.xlsx",
        [
            (
                "Staedte",
                [
                    [
                        "Gemeinde",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                    ],
                    ["Seestadt", "99001000", "D1", "ALP", "Allgemeine Liste Partei"],
                ],
                None,
                None,
            )
        ],
    )
    csv_city = tmp_path / "ergebnis-download-gemeindewahl.csv"
    csv_city.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;\n"
        "99001;9900101;01000001;STIMMBEZIRK;;;N;300;250;50;0;160;130;30;0;30;2;158;158;\n",
        encoding="utf-8-sig",
    )
    r_city = read_election_file(csv_city, key=CITY_KEY, companion=comp_city)
    assert any(a.level == "ward" and a.key == "01" for a in r_city.units[0].areas)
    assert not any(a.level.endswith("constituency") for a in r_city.units[0].areas)


def test_unnamed_code_column_holding_zero_stops_reading(tmp_path: Path) -> None:
    """Reproduce M4: printed ``0`` in an unmapped code column must stop with ElectionFileError."""
    comp = write_minimal_xlsx(
        tmp_path / "gw_comp_zero.xlsx",
        [
            (
                "Seelandkreis",
                [
                    [
                        "Gemeinde",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                    ],
                    ["Neuburg am See", TARGET_ARS, "D1", "ALP", "Allgemeine Liste Partei"],
                    # D2 is intentionally absent for TARGET_ARS, but named for TWIN_ARS.
                    ["Altdorf-West", TWIN_ARS, "D1", "ALP", "Allgemeine Liste Partei"],
                    ["", "", "D2", "BVP", "Bürgervereinigung"],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "ergebnis-download-gemeindewahl.csv"
    csv_path.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2;\n"
        f"{TARGET_ARS};{TARGET_ARS}01;77042001;STIMMBEZIRK;;;N;300;250;50;0;150;120;30;0;30;2;148;148;0;\n"
        f"{TWIN_ARS};{TWIN_ARS}01;78042001;STIMMBEZIRK;;;N;200;180;20;0;110;90;20;0;20;1;109;99;10;\n",
        encoding="utf-8-sig",
    )
    with pytest.raises(ElectionFileError, match=r"Coded column 'D2' has 0 votes"):
        read_election_file(csv_path, key=None, companion=comp)
    with pytest.raises(ElectionFileError, match=r"Coded column 'D2' has 0 votes"):
        read_election_file(csv_path, key=TARGET_ARS, companion=comp)


def test_global_companion_wk_override_merged_box_and_pooled_csv_postal(tmp_path: Path) -> None:
    """Cover L3: global 2-row companion with 'im WK' override, merged box, pooled Amt postal."""
    comp = write_minimal_xlsx(
        tmp_path / "global_wk_comp.xlsx",
        [
            (
                "Feldbezeichner",
                [
                    ["Zuordnung der Parteien der Landtagswahl 2022"],
                    ["", "ALP", "Einzelbewerber", "ALP"],
                    ["", "D1", "D17", "F1"],
                    ["", "", "Brandt, Lena im WK 03", ""],
                ],
                None,
                None,
            )
        ],
    )
    # Two rows in WK 03: one merged/omitted ballot box (Ausbleibend=J) and one Amt-pooled postal
    # row (990775542000 -> Amt 5542, municipality 000) beside a normal ballot box in Amt 5542.
    amt_muni = "990775542042"
    amt_pool = "990775542000"
    csv_path = tmp_path / "ergebnis-download-landtag.csv"
    csv_path.write_text(
        "Wahlkreis;Wahlbezirk Nr.;Erfassungsgebietsart;Gemeinde/Amt Nr.;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehler gesamt (B);Waehler ohne Wahlschein;Waehler mit Wahlschein;"
        "Urnenwaehler mit Wahlschein in Urnenwahllokal;Briefwaehler mit Wahlschein in Urnenwahllokal;"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D17;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;\n"
        f"9903;77042001;STIMMBEZIRK;{amt_muni}03;;;N;300;240;60;0;180;180;0;0;0;2;178;150;28;1;179;179;\n"
        f"9903;77042002;STIMMBEZIRK;{amt_muni}03;77042001;{amt_muni};J;0;0;0;0;0;0;0;0;0;;; ; ;;;;\n"
        f"9903;77942001;BRIEFWAHLBEZIRK;{amt_pool}03;;;N;0;0;0;0;40;0;40;0;0;0;40;30;10;0;40;40;\n",
        encoding="utf-8-sig",
    )
    reading = read_election_file(csv_path, key=amt_muni, companion=comp)
    assert reading.election.kind == "state"
    assert reading.election.year == 2022
    # WK 03 footnote resolved D17 to "Brandt, Lena" rather than generic "Einzelbewerber".
    d_names = {o.source_column: o.printed_name for o in reading.contests[0].options}
    assert d_names == {"D1": "ALP", "D17": "Brandt, Lena"}
    # Ballot box sees pooled Amt postal district -> separate + joint_postal_district note.
    assert reading.units[0].postal_mode == "separate"
    assert any(n.code == "joint_postal_district" for n in reading.notes)
    # Merged ballot box emitted merged_ballot_box note.
    assert any(n.code == "merged_ballot_box" for n in reading.notes)


def test_independent_city_900_postal_key_in_headed_workbook(tmp_path: Path) -> None:
    """Cover L3: independent city postal district keyed ``01900001`` maps to ``99001000``."""
    rows = [
        ["Endgültige Ergebnisse der Landtagswahl 2017 in Testland"],
        [
            "Statistische Kennziffer",
            "Kreisname",
            "Gemeindename",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte nach § 16",
            "Wahlberechtigte insgesamt",
            "Wähler ohne Wahlschein",
            "Wähler mit Wahlschein Urne",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
        ],
        ["", "", "", "A1", "A2", "A3", "A", "B1", "B2a", "B2b", "B", "C", "D", "D1"],
        ["01000001", "Seestadt", "Seestadt", 300, 50, 0, 350, 190, 0, 0, 190, 2, 188, 188],
        ["01900001", "Seestadt", "", 0, 0, 0, 0, 0, 0, 45, 45, 1, 44, 44],
    ]
    wb_path = write_minimal_xlsx(tmp_path / "city_900.xlsx", [("2017", rows, None, None)])
    reading = read_election_file(wb_path, key=CITY_KEY, state_prefix="990")
    assert [(u.area_key, u.kind, u.postal_mode, u.number) for u in reading.units] == [
        (CITY_KEY, "ballot_box", "separate", "001"),
        (CITY_KEY, "postal", None, "001"),
    ]
    assert any(n.code == "duplicate_unit_number_across_kinds" for n in reading.notes)


def test_collecting_district_is_not_silently_included(tmp_path: Path) -> None:
    """Reproduce M1: district with B2b > A2+A3 or B > A gets null + collects_other_postal_votes."""
    rows = [
        ["Endgültige Ergebnisse der Landtagswahl 2017 in Testland"],
        [
            "Statistische Kennziffer",
            "Kreisname",
            "Gemeindename",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte nach § 16",
            "Wahlberechtigte insgesamt",
            "Wähler ohne Wahlschein",
            "Wähler mit Wahlschein Urne",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
        ],
        ["", "", "", "A1", "A2", "A3", "A", "B1", "B2a", "B2b", "B", "C", "D", "D1"],
        # Sole collecting district 001 in TARGET: entitled=280, A2=60, B2b=350, B=500 (> A!).
        [
            "77042001",
            "Seelandkreis",
            "Neuburg am See",
            220,
            60,
            0,
            280,
            150,
            0,
            350,
            500,
            5,
            495,
            495,
        ],
        # Sister district 002 in TARGET: B2b=0, A2=50 -> null + note naming sole collector 001.
        [
            "77042002",
            "Seelandkreis",
            "Neuburg am See",
            200,
            50,
            0,
            250,
            120,
            0,
            0,
            120,
            2,
            118,
            118,
        ],
    ]
    wb_path = write_minimal_xlsx(tmp_path / "collecting_m1.xlsx", [("2017", rows, None, None)])
    reading = read_election_file(wb_path, key=TARGET_ARS, state_prefix="990")
    u1, u2 = reading.units
    assert u1.postal_mode is None
    assert u2.postal_mode is None
    coll_notes = [n for n in reading.notes if n.code == "collects_other_postal_votes"]
    assert len(coll_notes) == 1
    assert coll_notes[0].source_ref == u1.source_ref
    assert "350" in coll_notes[0].message and "60" in coll_notes[0].message
    sister_notes = [
        n
        for n in reading.notes
        if n.code == "postal_mode_unstated" and n.source_ref == u2.source_ref
    ]
    assert len(sister_notes) == 1
    assert "001" in sister_notes[0].message


def test_byte_limit_covers_shared_strings_companion_and_member_count(tmp_path: Path) -> None:
    """Reproduce M2: caller byte limit must cap xl/sharedStrings.xml, companions, and member count."""
    base_wb = write_minimal_xlsx(
        tmp_path / "base_bomb.xlsx",
        [("Tabelle1", [["Title"], ["A1", "B1"], ["x", "y"]], None, None)],
    )
    # Inject a 120 KiB xl/sharedStrings.xml into a copy of the workbook.
    bomb_wb = tmp_path / "shared_strings_bomb.xlsx"
    big_sst = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + ("<si><t>" + "X" * 1000 + "</t></si>") * 120
        + "</sst>"
    ).encode("utf-8")
    with (
        zipfile.ZipFile(base_wb, "r") as zin,
        zipfile.ZipFile(bomb_wb, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("xl/sharedStrings.xml", big_sst)

    with pytest.raises(ZipLimitError):
        read_election_file(bomb_wb, max_member_bytes=20_000)

    # Same limit must hold when passed as a CSV companion.
    csv_path = tmp_path / "dummy.csv"
    csv_path.write_text(
        "Gemeinde;Erfassungsgebietsnummer;Erfassungsgebietsart;D1;\n", encoding="utf-8"
    )
    with pytest.raises(ZipLimitError):
        read_election_file(csv_path, companion=bomb_wb, max_member_bytes=20_000)

    # Excessive ZIP member count must also raise ZipLimitError.
    many_wb = tmp_path / "many_members.xlsx"
    with (
        zipfile.ZipFile(base_wb, "r") as zin,
        zipfile.ZipFile(many_wb, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        for i in range(1005):
            zout.writestr(f"xl/extra/pad_{i}.xml", b"<x/>")
    with pytest.raises(ZipLimitError):
        read_election_file(many_wb)


def test_named_but_empty_code_column_is_noted(tmp_path: Path) -> None:
    """Reproduce L1: a code named in the companion yet empty in every read row emits empty_option_column."""
    comp = write_minimal_xlsx(
        tmp_path / "named_empty_comp.xlsx",
        [
            (
                "Feldbezeichner",
                [
                    ["Zuordnung der Parteien der Landtagswahl 2022"],
                    ["", "ALP", "BVP", "ALP"],
                    ["", "D1", "D2", "F1"],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "ergebnis-download-landtag.csv"
    csv_path.write_text(
        "Wahlkreis;Wahlbezirk Nr.;Erfassungsgebietsart;Gemeinde/Amt Nr.;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehler gesamt (B);Waehler ohne Wahlschein;Waehler mit Wahlschein;"
        "Urnenwaehler mit Wahlschein in Urnenwahllokal;Briefwaehler mit Wahlschein in Urnenwahllokal;"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;\n"
        f"9916;77042001;STIMMBEZIRK;{TARGET_ARS}16;300;240;60;0;180;150;30;0;30;2;178;178;;1;179;179;\n",
        encoding="utf-8-sig",
    )
    reading = read_election_file(csv_path, key=TARGET_ARS, companion=comp)
    assert [o.source_column for o in reading.contests[0].options] == ["D1"]
    assert any(n.code == "empty_option_column" and "'D2'" in n.message for n in reading.notes)


def test_state_and_federal_constituency_both_preserved_with_distinct_levels(
    tmp_path: Path,
) -> None:
    """Reproduce L3: workbook carrying both state and federal constituency preserves both."""
    rows = [
        ["Endgültige Ergebnisse der Kommunalwahlen 2018 in Testland"],
        [
            "Statistische Kennziffer",
            "Kreisname",
            "Gemeindename",
            "Landtagswahlkreis-Nr.",
            "Landtagswahlkreisname",
            "Bundestagswahlkreis-Nr.",
            "Bundestagswahlkreisname",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte nach § 16",
            "Wahlberechtigte insgesamt",
            "Wähler ohne Wahlschein",
            "Wähler mit Wahlschein Urne",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
        ],
        [
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "A1",
            "A2",
            "A3",
            "A",
            "B1",
            "B2a",
            "B2b",
            "B",
            "C",
            "D",
            "D1",
        ],
        [
            "77042001",
            "Seelandkreis",
            "Neuburg am See",
            21,
            "Seeland-Nord",
            9,
            "Seeland - Ost",
            260,
            40,
            0,
            300,
            140,
            0,
            35,
            175,
            2,
            173,
            173,
        ],
    ]
    wb_path = write_minimal_xlsx(
        tmp_path / "both_constituencies.xlsx", [("2018", rows, None, None)]
    )
    reading = read_election_file(wb_path, key=TARGET_ARS, state_prefix="990")
    by_level = {a.level: (a.key, a.name) for a in reading.units[0].areas}
    assert by_level["state_constituency"] == ("21", "Seeland-Nord")
    assert by_level["federal_constituency"] == ("9", "Seeland - Ost")


def test_unknown_xml_encoding_in_xlsx_raises_election_file_error(tmp_path: Path) -> None:
    """Reproduce L6: unknown XML encoding in xl/workbook.xml must raise ElectionFileError."""
    base_wb = write_minimal_xlsx(
        tmp_path / "base_enc.xlsx",
        [("Tabelle1", [["Title"], ["A", "B"], [1, 2]], None, None)],
    )
    bad_enc = tmp_path / "bad_encoding.xlsx"
    with (
        zipfile.ZipFile(base_wb, "r") as zin,
        zipfile.ZipFile(bad_enc, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename == "xl/workbook.xml":
                raw = raw.replace(b'encoding="UTF-8"', b'encoding="UTF-z"')
            zout.writestr(item, raw)

    with pytest.raises(
        ElectionFileError,
        match=r"bad_encoding\.xlsx.*xl/workbook\.xml|xl/workbook\.xml.*bad_encoding\.xlsx",
    ):
        read_election_file(bad_enc)


def test_european_companion_general_ew_code_and_city_county_companion_hint(tmp_path: Path) -> None:
    """Reproduce L7: no hardcoded year 'ew24' in companion; city error names municipal companion."""
    comp_ew = write_minimal_xlsx(
        tmp_path / "feldbezeichnungen_ew29.xlsx",
        [
            (
                "Feldbezeichnungen EW29",
                [
                    ["Zuordnung der Parteien"],
                    ["", "ALP", "BVP"],
                    ["", "D1", "D2"],
                ],
                None,
                None,
            )
        ],
    )
    csv_ew = tmp_path / "export.csv"
    csv_ew.write_text(
        "Gemeinde;Wahlbezirk Nr.;Erfassungsgebietsart;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehler gesamt (B);Waehler ohne Wahlschein;Waehler mit Wahlschein;"
        "Urnenwaehler mit Wahlschein in Urnenwahllokal;Briefwaehler mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2;\n"
        f"{TARGET_ARS};77042001;STIMMBEZIRK;300;240;60;0;180;150;30;0;30;2;178;100;78;\n",
        encoding="utf-8-sig",
    )
    r_ew = read_election_file(csv_ew, key=TARGET_ARS, companion=comp_ew)
    assert r_ew.election.kind == "european"
    assert r_ew.election.year == 2029

    # Independent city in county CSV with county companion must hint at municipal companion.
    comp_kw = write_minimal_xlsx(
        tmp_path / "kw_comp_only_counties.xlsx",
        [
            (
                "Kreise",
                [
                    [
                        "Kreis",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                    ],
                    ["Seelandkreis", "99077", "D1", "ALP", "Allgemeine Liste Partei"],
                ],
                None,
                None,
            )
        ],
    )
    csv_kw = tmp_path / "ergebnis-download-kreiswahl.csv"
    csv_kw.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;\n"
        "99001;9900101;01000001;STIMMBEZIRK;;;N;300;250;50;0;160;130;30;0;30;2;158;158;\n",
        encoding="utf-8-sig",
    )
    with pytest.raises(ElectionFileError, match=r"municipal companion"):
        read_election_file(csv_kw, key=CITY_KEY, companion=comp_kw)
