"""Integration tests for state/portal edge cases (wards, duplicates, companion scopes)."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_election_file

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
        a.level == "constituency" and a.key == "16" and a.name is None for a in r_ltw.units[0].areas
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
    assert any(a.level == "constituency" for a in r_kw.units[0].areas)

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
    assert not any(a.level == "constituency" for a in r_city.units[0].areas)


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
