"""Regression tests for independent review run 2 findings (H1, M1, L2, L3, L4, L6)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest

from election_files import ElectionFileError, read_election_file

from ._xlsx_helper import write_minimal_xlsx

pytestmark = pytest.mark.integration

_COMP_HEADER = [
    "Gemeinde",
    "Regionalschlüssel",
    "Feld",
    "Wahlvorschlag Kurzbezeichnung",
    "Wahlvorschlag Langbezeichnung",
    "Name Einzelbewerberin bzw. -bewerber",
]
_GW_CSV_HEADER = (
    "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
    "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
    "Wahlberechtigte mit Wahlschein (A2);Waehlende gesamt (B);"
    "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
    "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D18\n"
)


def test_code_shared_by_two_independents_is_not_given_to_the_last(tmp_path: Path) -> None:
    """Reproduce H1: repeated candidate code becomes one group naming all candidates + note."""
    comp = write_minimal_xlsx(
        tmp_path / "gemeindewahl_comp.xlsx",
        [
            (
                "Seelandkreis",
                [
                    _COMP_HEADER,
                    ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
                    ["", "", "D18", "", "Einzelbewerber", "Brandt, Lena"],
                    ["", "", "D18", "", "Einzelbewerber", "Voss, Kim"],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "gw.csv"
    csv_path.write_text(
        _GW_CSV_HEADER
        + "990770042042;99077004204201;77042001;STIMMBEZIRK;400;350;50;200;45;5;195;100;95\n",
        encoding="utf-8",
    )

    reading = read_election_file(csv_path, key="990770042042", companion=comp)
    opt = next(o for o in reading.contests[0].options if o.source_column == "D18")
    assert opt.kind == "group"
    assert opt.printed_name == "Brandt, Lena; Voss, Kim"
    shared_notes = [n for n in reading.notes if n.code == "shared_option_code"]
    assert len(shared_notes) == 1
    assert "D18" in shared_notes[0].message
    assert "Brandt, Lena" in shared_notes[0].message and "Voss, Kim" in shared_notes[0].message


def test_repeated_code_with_mixed_kinds_or_duplicate_party_is_refused(tmp_path: Path) -> None:
    """Reproduce H1: repeated code with mixed kinds or duplicate party must fail cleanly."""
    csv_path = tmp_path / "gw.csv"
    csv_path.write_text(
        _GW_CSV_HEADER
        + "990770042042;99077004204201;77042001;STIMMBEZIRK;400;350;50;200;45;5;195;100;95\n",
        encoding="utf-8",
    )

    mixed_comp = write_minimal_xlsx(
        tmp_path / "mixed_comp.xlsx",
        [
            (
                "Seelandkreis",
                [
                    _COMP_HEADER,
                    ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
                    ["", "", "D18", "BVP", "Bürgerliste", ""],
                    ["", "", "D18", "", "Einzelbewerber", "Voss, Kim"],
                ],
                None,
                None,
            )
        ],
    )
    with pytest.raises(ElectionFileError, match=r"D18.*mixed_comp\.xlsx|mixed_comp\.xlsx.*D18"):
        read_election_file(csv_path, key="990770042042", companion=mixed_comp)

    dup_party_comp = write_minimal_xlsx(
        tmp_path / "dup_party_comp.xlsx",
        [
            (
                "Seelandkreis",
                [
                    _COMP_HEADER,
                    ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
                    ["", "", "D1", "BVP", "Bürgerliste", ""],
                    ["", "", "D18", "", "Einzelbewerber", "Voss, Kim"],
                ],
                None,
                None,
            )
        ],
    )
    with pytest.raises(
        ElectionFileError, match=r"D1.*dup_party_comp\.xlsx|dup_party_comp\.xlsx.*D1"
    ):
        read_election_file(csv_path, key="990770042042", companion=dup_party_comp)


_STATE_HD = [
    "Statistische Kennziffer",
    "Kreisname",
    "Gemeindename",
    "Name bzw. Bezeichnung des Wahlbezirkes",
    "Ämterschlüssel",
    "Ämtername",
    "Wahlberechtigte ohne Sperrvermerk",
    "Wahlberechtigte mit Sperrvermerk",
    "Wahlberechtigte insgesamt",
    "Stimmabgabevermerk",
    "Briefwähler",
    "Wähler insgesamt",
    "Ungültige Stimmen",
    "Gültige Stimmen",
    "ALP",
    "BVP",
]
_STATE_CO = ["", "", "", "", "", "", "A1", "A2", "A", "B1", "B2b", "B", "C", "D", "D1", "D2"]


def _write_state_wb(
    path: Path,
    title: str,
    rows: list[list[object]],
    *,
    formulas: dict[tuple[int, int], str] | None = None,
) -> Path:
    return write_minimal_xlsx(
        path, [("2017", [[title], _STATE_HD, _STATE_CO, *rows], None, formulas)]
    )


def test_shared_postal_district_is_not_filed_as_one_towns_own(tmp_path: Path) -> None:
    """Reproduce M1: postal row exceeding linked cards stays joint with note; no false wording."""
    wb_path = _write_state_wb(
        tmp_path / "shared_postal.xlsx",
        "Endgültige Ergebnisse der Landtagswahl 2017",
        [
            [
                "77042001",
                "K",
                "Neuburg",
                "Neuburg 001",
                43,
                "Neuburg",
                260,
                40,
                300,
                150,
                0,
                150,
                2,
                148,
                90,
                58,
            ],
            [
                "77001001",
                "K",
                "Asch",
                "Asch 001",
                90,
                "Asch",
                160,
                40,
                200,
                100,
                0,
                100,
                2,
                98,
                50,
                48,
            ],
            [
                "77943001",
                "K",
                "",
                "Neuburg/Asch Briefwahl",
                43,
                "Neuburg",
                0,
                0,
                0,
                0,
                75,
                75,
                1,
                74,
                40,
                34,
            ],
        ],
    )

    # Filtered for Neuburg: shared postal row is NOT filed as Neuburg's own; joint note points to it.
    r_neuburg = read_election_file(wb_path, key="99077042", state_prefix="990")
    assert len(r_neuburg.units) == 1
    assert r_neuburg.units[0].kind == "ballot_box"
    assert r_neuburg.units[0].postal_mode == "separate"
    assert any(
        n.code == "joint_postal_district" and "99077943" in n.message for n in r_neuburg.notes
    )

    # Whole file: postal row stays at 99077943 and carries postal_district_exceeds_cards with 75 and 40.
    r_all = read_election_file(wb_path, key=None, state_prefix="990")
    postal_units = [u for u in r_all.units if u.kind == "postal"]
    assert len(postal_units) == 1
    assert postal_units[0].area_key == "99077943"
    exceed_notes = [n for n in r_all.notes if n.code == "postal_district_exceeds_cards"]
    assert len(exceed_notes) == 1
    assert exceed_notes[0].source_ref == postal_units[0].source_ref
    assert "75" in exceed_notes[0].message and "40" in exceed_notes[0].message

    # Filtered for Asch: file has postal rows, so note must not claim "no separate postal unit".
    r_asch = read_election_file(wb_path, key="99077001", state_prefix="990")
    assert len(r_asch.units) == 1
    assert r_asch.units[0].postal_mode is None
    unstated = [n for n in r_asch.notes if n.code == "postal_mode_unstated"]
    assert len(unstated) == 1
    assert "no separate postal unit" not in unstated[0].message.lower()
    assert "does not name the postal district" in unstated[0].message.lower()


def test_multi_muni_postal_district_exceeding_cards_gets_note(tmp_path: Path) -> None:
    """Reproduce M1: multi-municipality postal row exceeding linked cards also gets a note."""
    wb_path = _write_state_wb(
        tmp_path / "multi_shared_postal.xlsx",
        "Endgültige Ergebnisse der Landtagswahl 2017",
        [
            [
                "77010001",
                "K",
                "Dorf A",
                "A 001",
                39,
                "Amt See",
                170,
                30,
                200,
                100,
                0,
                100,
                1,
                99,
                50,
                49,
            ],
            [
                "77011001",
                "K",
                "Dorf B",
                "B 001",
                39,
                "Amt See",
                180,
                20,
                200,
                100,
                0,
                100,
                1,
                99,
                50,
                49,
            ],
            [
                "77939001",
                "K",
                "",
                "Amt See Briefwahl",
                39,
                "Amt See",
                0,
                0,
                0,
                0,
                70,
                70,
                1,
                69,
                35,
                34,
            ],
        ],
    )
    reading = read_election_file(wb_path, key=None, state_prefix="990")
    exceed = [n for n in reading.notes if n.code == "postal_district_exceeds_cards"]
    assert len(exceed) == 1
    assert "70" in exceed[0].message and "50" in exceed[0].message


def test_formula_cell_without_reference_attribute(tmp_path: Path) -> None:
    """Reproduce L2: a formula cell omitting the optional XML r attribute must be refused."""
    src = _write_state_wb(
        tmp_path / "f_with_ref.xlsx",
        "Landtagswahl 2017",
        [["77042001", "K", "N", "N 001", 43, "N", 260, 40, 300, 150, 30, 180, 2, 178, 90, 88]],
        formulas={(4, 8): "G4+H4"},
    )
    no_ref = tmp_path / "f_without_ref.xlsx"
    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(no_ref, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if "sheet1" in name:
                data = re.sub(rb'<c r="[A-Z]+4"', b"<c", data)
            zout.writestr(name, data)

    with pytest.raises(ElectionFileError, match=r"f_without_ref\.xlsx.*sheet1\.xml"):
        read_election_file(no_ref, state_prefix="990")


def test_impossible_title_date_is_clean_error(tmp_path: Path) -> None:
    """Reproduce L3: impossible title dates must raise ElectionFileError in both workbook forms."""
    state_bad = _write_state_wb(
        tmp_path / "bad_date_state.xlsx",
        "Landtagswahl am 31. Februar 2017",
        [["77042001", "K", "N", "N 001", 43, "N", 260, 40, 300, 150, 30, 180, 2, 178, 90, 88]],
    )
    with pytest.raises(ElectionFileError, match=r"31\. Februar 2017.*bad_date_state\.xlsx"):
        read_election_file(state_bad, state_prefix="990")

    muni_bad = write_minimal_xlsx(
        tmp_path / "bad_date_muni.xlsx",
        [
            (
                "Tabelle1",
                [
                    ["Kommunalwahl am 31. Februar 2018"],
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
                    ],
                    [1, 99077042, "Neuburg", 4, 4, 200, 120, 20, 2, 118, 70, 1, 1, 48, 1, 1],
                ],
                None,
                None,
            )
        ],
    )
    with pytest.raises(ElectionFileError, match=r"31\. Februar 2018.*bad_date_muni\.xlsx"):
        read_election_file(muni_bad)


def test_malformed_district_key_error_names_file(tmp_path: Path) -> None:
    """Reproduce L4: malformed district/municipality key errors must name file and location."""
    bad_state = _write_state_wb(
        tmp_path / "bad_stat_key.xlsx",
        "Landtagswahl 2017",
        [["55x42001", "K", "N", "N 001", 43, "N", 260, 40, 300, 150, 30, 180, 2, 178, 90, 88]],
    )
    with pytest.raises(ElectionFileError, match=r"bad_stat_key\.xlsx.*2017:row 4"):
        read_election_file(bad_state, state_prefix="990")

    bad_muni = write_minimal_xlsx(
        tmp_path / "bad_muni_key.xlsx",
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
                    ],
                    [1, "99x77042", "Neuburg", 4, 4, 200, 120, 20, 2, 118, 70, 1, 1, 48, 1, 1],
                ],
                None,
                None,
            )
        ],
    )
    with pytest.raises(ElectionFileError, match=r"bad_muni_key\.xlsx.*Tabelle1:row 6"):
        read_election_file(bad_muni)


def test_municipal_table_notes_skipped_state_total_row(tmp_path: Path) -> None:
    """Reproduce L6: skipped summary 'gesamt' row must be recorded in notes with its name."""
    xlsx = write_minimal_xlsx(
        tmp_path / "muni_with_total.xlsx",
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
                    ],
                    [1, 99077042, "Neuburg", 4, 4, 200, 120, 20, 2, 118, 70, 1, 1, 48, 1, 1],
                    [
                        "Testland gesamt",
                        "",
                        "",
                        4,
                        4,
                        200,
                        120,
                        20,
                        2,
                        118,
                        70,
                        1,
                        1,
                        48,
                        1,
                        1,
                    ],
                ],
                None,
                {(7, 5): "SUM(F6:F6)"},
            )
        ],
    )
    reading = read_election_file(xlsx, key=None)
    assert len(reading.printed_totals) == 1
    skip_notes = [n for n in reading.notes if n.code == "skipped_formula_total"]
    assert len(skip_notes) == 1
    assert "Testland gesamt" in skip_notes[0].message
    assert skip_notes[0].source_ref == "Tabelle1:row 7"
