"""Regression tests for independent review round 3 findings (H2, L1-L5)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from election_files import ElectionFileError, read_election_file

from ._xlsx_helper import write_minimal_xlsx

pytestmark = pytest.mark.integration


def test_foreign_county_association_does_not_move_a_municipality(tmp_path: Path) -> None:
    """Reproduce H2: foreign-county association must not file votes under another county's AGS."""
    comp_path = write_minimal_xlsx(
        tmp_path / "comp_ltw.xlsx",
        [
            (
                "Feldbezeichnungen",
                [
                    ["Landtagswahl 2022"],
                    ["CDU", "SPD", "CDU", "SPD"],
                    ["D1", "D2", "F1", "F2"],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "ltw_foreign_assoc.csv"
    csv_path.write_text(
        "\n".join(
            [
                "Wahlkreis;Wahlbezirk Nr.;Erfassungsgebietsart;Gemeinde/Amt Nr.;"
                "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
                "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im Waehlerverzeichnis (A3);"
                "Waehlende gesamt (B);Urnenwaehlende laut Stimmabgabevermerk im Waehlerverzeichnis (B1);"
                "Urnenwaehlende mit Wahlschein (B2a);Briefwaehlende (B2b);"
                "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
                "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2",
                # Pooled postal district for association 7839 (county 78)
                "9916;78939001;BRIEFWAHLBEZIRK;99078783900016;0;0;0;0;120;0;0;0;2;118;60;58;1;119;61;58",
                # Native municipality 99078007 (county 78, association 7827)
                "9915;78007001;STIMMBEZIRK;99078782700715;400;320;80;0;200;190;10;0;2;198;100;98;2;198;99;99",
                # Municipality 99077007 (county 77) administered by county 78's association 7839
                "9916;77007001;STIMMBEZIRK;99078783900716;600;480;120;0;300;295;5;0;3;297;150;147;3;297;148;149",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # Native county-78 municipality must receive ONLY its own 1 district (400 entitled), not county 77's.
    r_native = read_election_file(csv_path, key="99078007", companion=comp_path)
    assert len(r_native.units) == 1
    assert r_native.units[0].contests[0].turnout.entitled == 400
    assert not any(n.code == "area_key_district_mismatch" for n in r_native.notes)

    # County-77 municipality must be found under 99077007, keep association 990787839 and pooled postal.
    r_foreign = read_election_file(csv_path, key="99077007", companion=comp_path)
    assert len(r_foreign.units) == 1
    u = r_foreign.units[0]
    assert u.area_key == "99077007"
    assert u.contests[0].turnout.entitled == 600
    assert u.postal_mode == "separate"
    areas_by_level = {a.level: a.key for a in u.areas}
    assert areas_by_level["district"] == "99077"
    assert areas_by_level["association"] == "990787839"
    assert areas_by_level["municipality"] == "99077007"
    mm_notes = [n for n in r_foreign.notes if n.code == "area_key_district_mismatch"]
    assert len(mm_notes) == 1
    assert mm_notes[0].source_ref == u.source_ref
    assert "990787839007" in mm_notes[0].message and "77007001" in mm_notes[0].message
    assert any(n.code == "joint_postal_district" for n in r_foreign.notes)

    # Statewide reading must place the foreign-administered municipality in district 99077.
    r_all = read_election_file(csv_path, key=None, companion=comp_path)
    by_area = {unit.area_key: unit for unit in r_all.units if unit.kind == "ballot_box"}
    assert set(by_area) == {"990787827007", "99077007"}


def test_same_county_municipality_mismatch_keeps_area_key_with_note(tmp_path: Path) -> None:
    """Reproduce H2: same-county municipality-part mismatch keeps area_key and emits a note."""
    comp_path = write_minimal_xlsx(
        tmp_path / "comp_gw.xlsx",
        [
            (
                "Kreis",
                [
                    [
                        "Gemeinde",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                    ],
                    ["Neudorf", "990787807091", "D1", "CDU", "CDU"],
                    ["Neudorf", "990787807091", "D2", "SPD", "SPD"],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "gw_premerger.csv"
    csv_path.write_text(
        "\n".join(
            [
                "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
                "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
                "Wahlberechtigte mit Wahlschein (A2);Waehlende gesamt (B);"
                "Briefwaehlende (B2b);Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2",
                "990787807091;99078780709101;78101001;STIMMBEZIRK;250;200;50;150;20;3;147;80;67",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    reading = read_election_file(csv_path, key="99078091", companion=comp_path)
    assert len(reading.units) == 1
    u = reading.units[0]
    assert u.area_key == "990787807091"
    mm_notes = [n for n in reading.notes if n.code == "area_key_district_mismatch"]
    assert len(mm_notes) == 1
    assert mm_notes[0].source_ref == u.source_ref
    assert "990787807091" in mm_notes[0].message and "78101001" in mm_notes[0].message


@pytest.mark.parametrize("encoding", ["shift_jis", "utf-7", "big5"])
def test_multibyte_xml_encoding_is_an_election_file_error(tmp_path: Path, encoding: str) -> None:
    """Reproduce L1: multi-byte XML encodings in workbook XML must raise ElectionFileError."""
    base = write_minimal_xlsx(
        tmp_path / f"base_{encoding}.xlsx",
        [("S1", [["a", "b"], [1, 2]], None, None)],
    )
    bad = tmp_path / f"multibyte_{encoding}.xlsx"
    with zipfile.ZipFile(base, "r") as zin, zipfile.ZipFile(bad, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "xl/workbook.xml":
                data = f'<?xml version="1.0" encoding="{encoding}"?><workbook/>'.encode("ascii")
            zout.writestr(info, data)

    with pytest.raises(ElectionFileError, match=r"multibyte_.*xl/workbook\.xml"):
        read_election_file(bad)


def test_municipal_table_normalizes_cross_county_and_city_associations(tmp_path: Path) -> None:
    """Reproduce L2: municipal table emits SS0KKAA for cross-county Amt and omits city 0100."""
    xlsx = write_minimal_xlsx(
        tmp_path / "muni_assoc.xlsx",
        [
            (
                "Tabelle1",
                [
                    ["Kommunalwahl am 6. Mai 2018"],
                    ["Endgültige Ergebnisse der Gemeindewahlen"],
                    [],
                    [
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        1,
                        "CDU",
                        "Partei",
                        2,
                        "SPD",
                        "Partei",
                    ],
                    [
                        "Lfd. Nr",
                        "Ämterschlüssel",
                        "Gemeinde / Amt",
                        "Gemeindekennziffer",
                        "Gemeindename",
                        "Regulär zu vergebende Sitze",
                        "Tatsächlich vergebene Sitze",
                        "Wahlberechtigte",
                        "Wähler insgesamt",
                        "darunter Briefwähler",
                        "Ungültige Stimmen",
                        "Gültige Stimmen",
                        "Stimmen",
                        "Mandate Frauen",
                        "Mandate Männer",
                        "Stimmen",
                        "Mandate Frauen",
                        "Mandate Männer",
                    ],
                    [
                        1,
                        100,
                        "Seestadt",
                        99001000,
                        "Seestadt",
                        10,
                        10,
                        500,
                        300,
                        50,
                        5,
                        295,
                        150,
                        3,
                        2,
                        145,
                        2,
                        3,
                    ],
                    [
                        2,
                        7877,
                        "Amt Nachbarkreis",
                        99077042,
                        "Neuburg",
                        10,
                        10,
                        400,
                        250,
                        40,
                        4,
                        246,
                        130,
                        3,
                        3,
                        116,
                        2,
                        2,
                    ],
                ],
                None,
                None,
            )
        ],
    )
    reading = read_election_file(xlsx, key=None)
    by_key = {u.area_key: {a.level: a.key for a in u.areas} for u in reading.printed_totals}
    assert "association" not in by_key["99001000"]
    assert by_key["99077042"]["association"] == "9907877"


def test_municipal_table_keeps_option_and_seat_when_votes_cell_is_empty(tmp_path: Path) -> None:
    """Reproduce L3: an option with printed seats but an empty votes cell must not be dropped."""
    xlsx = write_minimal_xlsx(
        tmp_path / "muni_seat_no_votes.xlsx",
        [
            (
                "Tabelle1",
                [
                    ["Kommunalwahl am 6. Mai 2018"],
                    ["Endgültige Ergebnisse der Gemeindewahlen"],
                    [],
                    [
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        1,
                        "CDU",
                        "Partei",
                        2,
                        "SPD",
                        "Partei",
                        3,
                        "WG Nord",
                        "Wählergruppe",
                    ],
                    [
                        "Lfd. Nr",
                        "Gemeindekennziffer",
                        "Gemeindename",
                        "Regulär zu vergebende Sitze",
                        "Tatsächlich vergebene Sitze",
                        "Wahlberechtigte",
                        "Wähler insgesamt",
                        "darunter Briefwähler",
                        "Ungültige Stimmen",
                        "Gültige Stimmen",
                        "Stimmen",
                        "Mandate Frauen",
                        "Mandate Männer",
                        "Stimmen",
                        "Mandate Frauen",
                        "Mandate Männer",
                        "Stimmen",
                        "Mandate Frauen",
                        "Mandate Männer",
                    ],
                    [
                        1,
                        99077042,
                        "Neuburg",
                        3,
                        3,
                        200,
                        120,
                        20,
                        2,
                        118,
                        70,
                        1,
                        0,
                        48,
                        0,
                        1,
                        None,
                        1,
                        0,
                    ],
                ],
                None,
                None,
            )
        ],
    )
    reading = read_election_file(xlsx, key="99077042")
    opt_names = [o.printed_name for o in reading.contests[0].options]
    assert opt_names == ["CDU", "SPD", "WG Nord"]
    seats = reading.printed_totals[0].contests[0].seats
    assert seats is not None
    assert seats.awarded == 3
    assert sum((s.women or 0) + (s.men or 0) for s in seats.options) == 3
    assert not any(n.code == "empty_option_column" for n in reading.notes)


def test_xls_shifted_merged_heading_is_refused(tmp_path: Path) -> None:
    """Reproduce L4: a shifted BIFF8 MERGEDCELLS heading in .xls must raise ElectionFileError."""
    from ..fixtures.make_xls_fixture import write_biff8_xls

    rows: list[list[object]] = [
        ["Landtagswahl 2017"],
        [
            "Statistische Kennziffer",
            "Wahlberechtigte",
            "",
            "",
            "Wähler",
            "",
            "",
            "Stimmen",
            "",
            "Von den gültigen Stimmen entfielen auf",
            "",
        ],
        [
            "",
            "ohne Sperrvermerk",
            "mit Sperrvermerk",
            "insgesamt",
            "ohne Wahlschein",
            "Briefwähler",
            "insgesamt",
            "ungültig",
            "gültig",
            "CDU",
            "SPD",
        ],
        ["", "A1", "A2", "A", "B1", "B2b", "B", "C", "D", "D1", "D2"],
        ["77042001", 200, 50, 250, 120, 30, 150, 2, 148, 80, 68],
    ]
    # Aligned merge: "Wahlberechtigte" covers cols 1..3 (A1, A2, A).
    ok_xls = write_biff8_xls(
        tmp_path / "aligned_merge.xls", "Daten", rows, merged_ranges=[(1, 1, 1, 3)]
    )
    ok_reading = read_election_file(ok_xls, key="99077042", state_prefix="990")
    assert len(ok_reading.units) == 1

    # Shifted by 1 column: "Wahlberechtigte" spans cols 1..4 (includes B1!).
    shifted_xls = write_biff8_xls(
        tmp_path / "shifted_merge.xls", "Daten", rows, merged_ranges=[(1, 1, 1, 4)]
    )
    with pytest.raises(ElectionFileError, match=r"shifted over codes.*shifted_merge\.xls"):
        read_election_file(shifted_xls, key="99077042", state_prefix="990")


def test_extra_non_empty_data_sheet_emits_note_in_workbooks(tmp_path: Path) -> None:
    """Reproduce L5: unread non-empty extra worksheets must emit an extra_sheet_ignored note."""
    state_rows: list[list[object]] = [
        ["Landtagswahl 2017"],
        [
            "Statistische Kennziffer",
            "Wahlberechtigte",
            "",
            "",
            "Wähler",
            "",
            "",
            "Stimmen",
            "",
            "Von den gültigen Stimmen entfielen auf",
            "",
        ],
        [
            "",
            "ohne Sperrvermerk",
            "mit Sperrvermerk",
            "insgesamt",
            "ohne Wahlschein",
            "Briefwähler",
            "insgesamt",
            "ungültig",
            "gültig",
            "CDU",
            "SPD",
        ],
        ["", "A1", "A2", "A", "B1", "B2b", "B", "C", "D", "D1", "D2"],
        ["77042001", 200, 50, 250, 120, 30, 150, 2, 148, 80, 68],
    ]
    state_xlsx = write_minimal_xlsx(
        tmp_path / "state_two_sheets.xlsx",
        [
            ("Kreis1", state_rows, None, None),
            ("Kreis2", state_rows, None, None),
            ("Leer", [], None, None),
        ],
    )
    r_state = read_election_file(state_xlsx, key=None, state_prefix="990")
    extra_state = [n for n in r_state.notes if n.code == "extra_sheet_ignored"]
    assert [n.source_ref for n in extra_state] == ["Kreis2"]

    muni_rows: list[list[object]] = [
        ["Kommunalwahl am 6. Mai 2018"],
        ["Endgültige Ergebnisse der Gemeindewahlen"],
        [],
        ["", "", "", "", "", "", "", "", "", "", 1, "CDU", "Partei", 2, "SPD", "Partei"],
        [
            "Lfd. Nr",
            "Gemeindekennziffer",
            "Gemeindename",
            "Regulär zu vergebende Sitze",
            "Tatsächlich vergebene Sitze",
            "Wahlberechtigte",
            "Wähler insgesamt",
            "darunter Briefwähler",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "Stimmen",
            "Mandate Frauen",
            "Mandate Männer",
            "Stimmen",
            "Mandate Frauen",
            "Mandate Männer",
        ],
        [1, 99077042, "Neuburg", 4, 4, 200, 120, 20, 2, 118, 70, 1, 1, 48, 1, 1],
    ]
    muni_xlsx = write_minimal_xlsx(
        tmp_path / "muni_two_sheets.xlsx",
        [
            ("Tabelle1", muni_rows, None, None),
            ("Tabelle2", muni_rows, None, None),
            ("Leer", [], None, None),
        ],
    )
    r_muni = read_election_file(muni_xlsx, key=None)
    extra_muni = [n for n in r_muni.notes if n.code == "extra_sheet_ignored"]
    assert [n.source_ref for n in extra_muni] == ["Tabelle2"]
