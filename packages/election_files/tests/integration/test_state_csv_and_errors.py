"""Integration tests for ``wahlen-sh.de`` CSV downloads, CLI and error handling.

Uses invented municipalities in state 99 (``Neuburg am See`` and twin-ending
``Altdorf-West``) so no real dataset or real municipality is referenced.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    cli,
    read_election_file,
    reading_from_json,
)

from ._xlsx_helper import TARGET_ARS, TWIN_ARS, write_minimal_xlsx

pytestmark = pytest.mark.integration


def test_wahlen_sh_csv_all_companion_layouts_and_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. Municipal form: multi-sheet companion, empty vs 0, unmapped empty code vs unmapped with votes, twin exclusion.
    comp_gw = write_minimal_xlsx(
        tmp_path / "gw_comp.xlsx",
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
                        "Name Einzelbewerberin bzw. -bewerber",
                    ],
                    ["Neuburg am See", TARGET_ARS, "D1", "ALP", "Allgemeine Liste Partei", ""],
                    ["", "", "D17", "FWN", "Freie Wähler Neuburg", ""],
                    ["", "", "D18", "", "Einzelbewerber", "Brandt, Lena"],
                ],
                None,
                None,
            ),
            (
                "Nachbarkreis",
                [
                    [
                        "Gemeinde",
                        "Regionalschlüssel",
                        "Feld",
                        "Wahlvorschlag Kurzbezeichnung",
                        "Wahlvorschlag Langbezeichnung",
                        "Name Einzelbewerberin bzw. -bewerber",
                    ],
                    ["Altdorf-West", TWIN_ARS, "D1", "ALP", "Allgemeine Liste Partei", ""],
                    ["", "", "D17", "UWA", "Unabhängige Altdorf", ""],
                ],
                None,
                None,
            ),
        ],
    )
    csv_gw = tmp_path / "ergebnis-download-gemeindewahl.csv"
    csv_gw.write_text(
        "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);Waehlende ohne Wahlschein;Waehlende mit Wahlschein;"
        "Urnenwaehlende mit Wahlschein in Urnenwahllokal;"
        "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2;D17;D18;D99;\n"
        # D18 has 0 (kept!), D2 and D99 are empty (omitted with unmapped_empty_code_column note).
        # Multi-vote valid (540) > voters (200).
        f"{TARGET_ARS};{TARGET_ARS}01;77042001;STIMMBEZIRK;;;N;400;350;50;0;200;155;45;0;45;5;540;300;;240;0;;\n"
        f"{TWIN_ARS};{TWIN_ARS}01;78042001;STIMMBEZIRK;;;N;220;200;20;0;120;105;15;0;15;2;118;70;;48;;;\n",
        encoding="utf-8-sig",
    )

    rc = cli.main(["read", str(csv_gw), "--key", TARGET_ARS, "--companion", str(comp_gw)])
    assert rc == 0
    out_reading = reading_from_json(capsys.readouterr().out)
    assert out_reading.election.kind == "municipal_council"
    assert len(out_reading.units) == 1
    u0 = out_reading.units[0]
    assert u0.area_key == TARGET_ARS
    assert u0.postal_mode == "included"
    assert any(a.level == "ward" and a.key == "01" for a in u0.areas)
    # 0 is kept in votes[], empty D2/D99 are omitted with notes.
    votes_by_col = {
        out_reading.contests[0].options[v.option_position - 1].source_column: v.votes
        for v in u0.contests[0].votes
    }
    assert votes_by_col == {"D1": 300, "D17": 240, "D18": 0}
    assert any(
        n.code == "unmapped_empty_code_column" and "'D99'" in n.message for n in out_reading.notes
    )

    # Now add votes to unmapped code D99 -> must end reading with ElectionFileError.
    csv_bad_code = tmp_path / "ergebnis-download-gemeindewahl-bad.csv"
    csv_bad_code.write_text(
        csv_gw.read_text(encoding="utf-8-sig").replace("300;;240;0;;", "300;;240;0;5;"),
        encoding="utf-8-sig",
    )
    with pytest.raises(ElectionFileError, match="Coded column 'D99' has 5 votes"):
        read_election_file(csv_bad_code, key=TARGET_ARS, companion=comp_gw)

    # 2. Constituency-matrix companion (federal style) with separate postal district.
    comp_btw = write_minimal_xlsx(
        tmp_path / "feldbezeichner_btw99.xlsx",
        [
            (
                "Feldbezeichner BTW25",
                [
                    ["Statistikamt", "Bundestagswahl 2025"],
                    [],
                    [],
                    [],
                    [
                        "Wahlbezirk",
                        "Wahlbezirksart",
                        "Gemeinde",
                        "Landkreis",
                        "Wahlkreis",
                        "D1",
                        "D2",
                        "F1",
                        "F2",
                    ],
                    [
                        "…",
                        "…",
                        "…",
                        "…",
                        "9 - Seeland",
                        "Meyer, Kai (ALP)",
                        "Schulz, Lea (BVP)",
                        "ALP",
                        "BVP",
                    ],
                ],
                None,
                None,
            )
        ],
    )
    csv_btw = tmp_path / "ergebnis-download-bundestagswahl_2025.csv"
    csv_btw.write_text(
        "Wahlbezirk;Wahlbezirksart;Ortsteil;Gemeinde;Amt;Verwaltungsgemeinschaft;Landkreis;Wahlkreis;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehler gesamt (B);Waehler ohne Wahlschein;Waehler mit Wahlschein;"
        "Urnenwaehler mit Wahlschein in Urnenwahllokal;Briefwaehler mit Wahlschein in Urnenwahllokal;"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2;\n"
        "77042001;STIMMBEZIRK;;Neuburg am See;;;Seelandkreis;9 - Seeland;300;240;60;0;180;180;0;0;0;2;178;100;78;1;179;99;80;\n"
        "77942001;BRIEFWAHLBEZIRK;;Neuburg am See;;;Seelandkreis;9 - Seeland;0;0;0;0;55;0;55;0;0;1;54;30;24;0;55;28;27;\n"
        "78042001;STIMMBEZIRK;;Altdorf-West;;;Nachbarkreis;9 - Seeland;200;180;20;0;120;120;0;0;0;0;120;60;60;0;120;60;60;\n",
        encoding="utf-8-sig",
    )
    btw_reading = read_election_file(
        csv_btw, key=TARGET_ARS, companion=comp_btw, state_prefix="990"
    )
    assert btw_reading.election.kind == "federal"
    assert [(u.kind, u.postal_mode) for u in btw_reading.units] == [
        ("ballot_box", "separate"),
        ("postal", None),
    ]
    assert any(n.code == "duplicate_unit_number_across_kinds" for n in btw_reading.notes)
    assert any(
        a.level == "federal_constituency" and a.key == "9" and a.name == "Seeland"
        for a in btw_reading.units[0].areas
    )
    assert [o.printed_name for o in btw_reading.contests[0].options] == [
        "Meyer, Kai (ALP)",
        "Schulz, Lea (BVP)",
    ]
    assert [o.printed_short for o in btw_reading.contests[0].options] == ["ALP", "BVP"]


def test_companion_stand_date_does_not_override_election_year(tmp_path: Path) -> None:
    """Reproduce H3: ``Stand: 31.01.2025`` before ``Bundestagswahl 2021`` yields year 2021."""
    comp = write_minimal_xlsx(
        tmp_path / "feldbezeichner_btw21.xlsx",
        [
            (
                "Feldbezeichner",
                [
                    ["Statistikamt", "Zuordnung der Parteien"],
                    ["Stand: 31.01.2025"],
                    ["– Direktstimme und Listenstimme der Bundestagswahl 2021"],
                    [],
                    [
                        "Wahlbezirk",
                        "Wahlbezirksart",
                        "Gemeinde",
                        "Landkreis",
                        "Wahlkreis",
                        "D1",
                        "F1",
                    ],
                    ["…", "…", "…", "…", "9 - Seeland", "Meyer, Kai (ALP)", "ALP"],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "ergebnis-download-bundestagswahl_2021.csv"
    csv_path.write_text(
        "Wahlbezirk;Wahlbezirksart;Ortsteil;Gemeinde;Amt;Verwaltungsgemeinschaft;Landkreis;Wahlkreis;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehler gesamt (B);Waehler ohne Wahlschein;Waehler mit Wahlschein;"
        "Urnenwaehler mit Wahlschein in Urnenwahllokal;Briefwaehler mit Wahlschein in Urnenwahllokal;"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;\n"
        "77042001;STIMMBEZIRK;;Neuburg am See;;;Seelandkreis;9 - Seeland;300;240;60;0;180;180;0;0;0;2;178;178;1;179;179;\n",
        encoding="utf-8-sig",
    )
    reading = read_election_file(csv_path, key=TARGET_ARS, companion=comp, state_prefix="990")
    assert reading.election.kind == "federal"
    assert reading.election.year == 2021


def test_error_cases_damaged_wrong_ending_formula_and_shifted_merge(tmp_path: Path) -> None:
    # 1. Wrong file ending.
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    with pytest.raises(ElectionFileError, match=r"Unsupported election file extension.*\.pdf"):
        read_election_file(pdf)

    # 2. Damaged XLSX and damaged XLS.
    broken_xlsx = tmp_path / "broken.xlsx"
    broken_xlsx.write_bytes(b"PK\x03\x04truncated-corrupt-bytes")
    with pytest.raises(ElectionFileError, match=r"broken\.xlsx"):
        read_election_file(broken_xlsx)

    broken_xls = tmp_path / "broken.xls"
    broken_xls.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    with pytest.raises(ElectionFileError, match=r"broken\.xls"):
        read_election_file(broken_xls)

    # 3. Formula instead of a value in a data row (XML <f> tag).
    base_rows = [
        ["Endgültige Ergebnisse der Kommunalwahlen in Testland 2018"],
        [
            "Statistische Kennziffer",
            "Kreis",
            "Gemeindename",
            "Wahlberechtigte",
            "",
            "",
            "",
            "Wähler/-innen",
            "",
            "",
            "",
            "Stimmen",
            "",
            "Von den gültigen Stimmen",
        ],
        [
            "",
            "",
            "",
            "ohne Sperrvermerk",
            "mit Sperrvermerk",
            "nach § 16 GKWO",
            "insgesamt",
            "Urnenwähler Stimmabgabe",
            "Urnenwähler mit Wahlschein",
            "Briefwähler",
            "insgesamt",
            "Ungültige",
            "Gültige",
            "ALP",
        ],
        ["", "", "", "A1", "A2", "A3", "A", "B1", "B2a", "B2b", "B", "C", "D", "D1"],
        [
            "77042001",
            "Seelandkreis",
            "Neuburg am See",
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
    formula_wb = write_minimal_xlsx(
        tmp_path / "with_formula.xlsx",
        [("Tabelle1", base_rows, ["D2:G2", "H2:K2", "L2:M2"], {(5, 6): "SUM(D5:F5)"})],
    )
    with pytest.raises(ElectionFileError, match=r"Formula.*with_formula\.xlsx.*Tabelle1:G5"):
        read_election_file(formula_wb, state_prefix="990")

    # 4. Non-integer float in an integer cell.
    float_rows = [list(r) for r in base_rows]
    float_rows[4][13] = 173.5
    float_wb = write_minimal_xlsx(
        tmp_path / "with_float.xlsx",
        [("Tabelle1", float_rows, ["D2:G2", "H2:K2", "L2:M2"], None)],
    )
    with pytest.raises(ElectionFileError, match=r"Non-integer float.*with_float\.xlsx.*row 5"):
        read_election_file(float_wb, state_prefix="990")

    # 5. Merged heading that moved (Wahlberechtigte shifted right over B1 at col H).
    shifted_wb = write_minimal_xlsx(
        tmp_path / "shifted_merge.xlsx",
        [("Tabelle1", base_rows, ["D2:H2", "I2:K2", "L2:M2"], None)],
    )
    with pytest.raises(ElectionFileError, match=r"Merged heading.*D2:H2.*shifted_merge\.xlsx"):
        read_election_file(shifted_wb, state_prefix="990")


def test_xls_formula_cell_raises_election_file_error(tmp_path: Path) -> None:
    """Reproduce M1: BIFF8 FORMULA (0x0006) record in an ``.xls`` data cell must raise."""
    from ..fixtures.make_xls_fixture import write_biff8_xls

    rows = [
        ["Endgültige Ergebnisse der Kommunalwahlen in Testland 2018"],
        [
            "Statistische Kennziffer",
            "Kreis",
            "Gemeindename",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte nach § 16 GKWO",
            "Wahlberechtigte insgesamt",
            "Urnenwähler ohne Wahlschein",
            "Urnenwähler mit Wahlschein",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
        ],
        ["", "", "", "A1", "A2", "A3", "A", "B1", "B2a", "B2b", "B", "C", "D", "D1"],
        [
            "77042001",
            "Seelandkreis",
            "Neuburg am See",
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
    xls_formula = write_biff8_xls(
        tmp_path / "with_formula.xls", "Daten", rows, formula_cells={(3, 13)}
    )
    with pytest.raises(ElectionFileError, match=r"Formula.*with_formula\.xls.*Daten:N4"):
        read_election_file(xls_formula, state_prefix="990")


def test_leading_blank_rows_preserve_row_numbers_and_catch_formulas(tmp_path: Path) -> None:
    """Reproduce L1: blank rows above row 1 must not shift source_ref or hide formulas."""
    rows = [
        [],
        [],
        ["Endgültige Ergebnisse der Kommunalwahlen in Testland 2018"],
        [
            "Statistische Kennziffer",
            "Kreis",
            "Gemeindename",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte nach § 16 GKWO",
            "Wahlberechtigte insgesamt",
            "Urnenwähler ohne Wahlschein",
            "Urnenwähler mit Wahlschein",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
        ],
        ["", "", "", "A1", "A2", "A3", "A", "B1", "B2a", "B2b", "B", "C", "D", "D1"],
        [
            "77042001",
            "Seelandkreis",
            "Neuburg am See",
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
    # Data row is physical Excel row 6; formula at (6, 6) = G6 must be caught.
    wb_formula = write_minimal_xlsx(
        tmp_path / "blank_top_formula.xlsx",
        [("Tabelle1", rows, None, {(6, 6): "SUM(D6:F6)"})],
    )
    with pytest.raises(ElectionFileError, match=r"Formula.*blank_top_formula\.xlsx.*Tabelle1:G6"):
        read_election_file(wb_formula, state_prefix="990")

    wb_clean = write_minimal_xlsx(
        tmp_path / "blank_top_clean.xlsx",
        [("Tabelle1", rows, None, None)],
    )
    reading = read_election_file(wb_clean, state_prefix="990")
    assert reading.units[0].source_ref == "Tabelle1:row 6"
