"""Regression tests for independent review round 7 findings (M1, L1-L6)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from election_files import ElectionFileError, UnknownColumnError, read_election_file

from ._xlsx_helper import write_minimal_xlsx

pytestmark = pytest.mark.integration

_FED_CSV_HEADER = (
    "Wahlbezirk;Wahlbezirksart;Ortsteil;Gemeinde;Amt;Verwaltungsgemeinschaft;Landkreis;Wahlkreis;"
    "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
    "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im Waehlerverzeichnis (A3);"
    "Waehlende gesamt (B);Urnenwaehlende laut Stimmabgabevermerk im Waehlerverzeichnis (B1);"
    "Urnenwaehlende mit Wahlschein (B2a);Briefwaehlende (B2b);"
    "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);"
    "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);D1;D2;F1;F2\n"
)


def _write_federal_companion(tmp_path: Path) -> Path:
    rows: list[list[object]] = [
        ["Bundestagswahl 2025 in Testland"],
        ["Wahlkreis", "D1", "D2", "F1", "F2"],
        ["1", "ALP", "BVP", "ALP", "BVP"],
    ]
    return write_minimal_xlsx(tmp_path / "btw_comp.xlsx", [("Feldbezeichnungen", rows, None, None)])


def test_m1_csv_links_pooled_postal_district_by_verwaltungsgemeinschaft(tmp_path: Path) -> None:
    """M1: Verwaltungsgemeinschaft links pooled postal rows without breaking own-postal towns."""
    csv_path = tmp_path / "btw_vg.csv"
    csv_path.write_text(
        _FED_CSV_HEADER
        # VG Test: two municipalities without Amt sharing pooled postal row 77924001 (70 <= 40+40)
        + "77010001;STIMMBEZIRK;;Dorf A;;VG Test;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48\n"
        + "77016001;STIMMBEZIRK;;Dorf B;;VG Test;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48\n"
        + "77924001;BRIEFWAHLBEZIRK;;;;VG Test;Kreis Test;1;0;0;0;0;70;0;0;0;1;69;1;69;40;29;41;28\n"
        # VG Gemischt: town keeps its own postal row while Amt member links to Amt postal row
        + "77050001;STIMMBEZIRK;;Stadt Eigen;;VG Gemischt;Kreis Test;1;300;250;50;0;180;180;0;0;3;177;2;178;100;77;101;77\n"
        + "77950001;BRIEFWAHLBEZIRK;;Stadt Eigen;;VG Gemischt;Kreis Test;1;0;0;0;0;45;0;0;0;0;45;0;45;25;20;26;19\n"
        + "77051001;STIMMBEZIRK;;Amt-Dorf;Amt Misch;VG Gemischt;Kreis Test;1;200;170;30;0;110;110;0;0;1;109;1;109;60;49;61;48\n"
        + "77951001;BRIEFWAHLBEZIRK;;;Amt Misch;VG Gemischt;Kreis Test;1;0;0;0;0;25;0;0;0;0;25;0;25;15;10;15;10\n",
        encoding="utf-8",
    )
    reading = read_election_file(
        csv_path,
        companion=_write_federal_companion(tmp_path),
        state_prefix="990",
    )
    bb_by_area = {u.area_key: u for u in reading.units if u.kind == "ballot_box"}
    assert bb_by_area["99077010"].postal_mode == "separate"
    assert bb_by_area["99077016"].postal_mode == "separate"
    assert bb_by_area["99077050"].postal_mode == "separate"
    assert bb_by_area["99077051"].postal_mode == "separate"

    joint_notes = [n for n in reading.notes if n.code == "joint_postal_district"]
    assert any("99077010" in n.message and "99077924" in n.message for n in joint_notes)
    assert any("99077016" in n.message and "99077924" in n.message for n in joint_notes)
    assert not any("99077050" in n.message for n in joint_notes)
    assert not any(n.code == "unlinked_postal_district" for n in reading.notes)
    assert not any(n.code == "postal_district_exceeds_cards" for n in reading.notes)


def test_l1_damaged_xls_calamine_panic_becomes_election_file_error(tmp_path: Path) -> None:
    """L1: a damaged .xls that triggers a calamine Rust panic must raise ElectionFileError."""
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "invented_headerless.xls"
    buf = bytearray(fixture.read_bytes())
    for offset, value in ((3239, 85), (3808, 203), (4109, 229)):
        buf[offset] = value
    damaged = tmp_path / "panic_damaged.xls"
    damaged.write_bytes(buf)

    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(damaged)
    assert "panic_damaged.xls" in str(exc_info.value)


_WB_TITLE = ["Endgültige Ergebnisse der Landtagswahl in Testland 2017"]
_WB_HEADING = [
    "Statistische Kennziffer",
    "Gemeindename",
    "Wahlberechtigte ohne Sperrvermerk",
    "Wahlberechtigte mit Sperrvermerk",
    "Wahlberechtigte insgesamt",
    "Briefwähler",
    "Wähler insgesamt",
    "Ungültige Stimmen",
    "Gültige Stimmen",
    "ALP",
    "BVP",
]
_WB_CODES = ["", "", "A1", "A2", "A", "B2b", "B", "C", "D", "D1", "D2"]
_WB_DATA = [
    ["77042001", "Neuburg", 260, 40, 300, 30, 150, 2, 148, 148, 0],
    ["77042002", "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58],
]


def test_l2_heading_right_of_last_code_lost_d2_is_refused(tmp_path: Path) -> None:
    """L2: missing code cell under rightmost option heading BVP must raise UnknownColumnError."""
    p = write_minimal_xlsx(
        tmp_path / "lost_d2.xlsx",
        [("T", [_WB_TITLE, _WB_HEADING, _WB_CODES[:-1], *_WB_DATA], None, None)],
    )
    with pytest.raises(UnknownColumnError, match="BVP"):
        read_election_file(p, state_prefix="990")


def test_l2_extra_heading_right_of_last_code_is_refused(tmp_path: Path) -> None:
    """L2: extra heading XYZ to the right of the last letter code must raise UnknownColumnError."""
    rows = [_WB_TITLE, [*_WB_HEADING, "XYZ"], _WB_CODES, *([*r, 3] for r in _WB_DATA)]
    p = write_minimal_xlsx(tmp_path / "extra_xyz.xlsx", [("T", rows, None, None)])
    with pytest.raises(UnknownColumnError, match="XYZ"):
        read_election_file(p, state_prefix="990")


def test_l3_votes_beside_blank_valid_emit_note(tmp_path: Path) -> None:
    """L3: option votes beside a blank 'valid' cell must emit a votes_sum_mismatch note."""
    data = [list(r) for r in _WB_DATA]
    data[1][8] = None  # blank 'Gültige Stimmen' (D) while ALP=90 and BVP=58
    p = write_minimal_xlsx(
        tmp_path / "blank_valid.xlsx",
        [("T", [_WB_TITLE, _WB_HEADING, _WB_CODES, *data], None, None)],
    )
    reading = read_election_file(p, state_prefix="990")
    mm = [n for n in reading.notes if n.code == "votes_sum_mismatch"]
    assert len(mm) == 1
    assert mm[0].source_ref == "T:row 5"
    assert "148" in mm[0].message


def _mt_rows(data_rows: list[list[object]], *, with_postal: bool = True) -> list[list[object]]:
    top: list[object] = [""] * (10 if with_postal else 9) + [1, "ALP", "Partei"]
    sub: list[object] = [
        "Lfd. Nr",
        "Gemeindekennziffer",
        "Gemeindename",
        "Regulär zu vergebende Sitze",
        "Tatsächlich vergebene Sitze",
        "Wahlberechtigte",
        "Wähler insgesamt",
        *(["Darunter Briefwähler"] if with_postal else []),
        "Ungültige Stimmen",
        "Gültige Stimmen",
        "Stimmen",
        "Mandate Frauen",
        "Mandate Männer",
    ]
    return [
        ["Endgültige Ergebnisse der Gemeindewahlen am 6. Mai 2018"],
        top,
        sub,
        *data_rows,
    ]


def test_l4_municipal_table_keeps_county_summary_key_and_accepts_7_and_8_digits(
    tmp_path: Path,
) -> None:
    """L4: 7/8-digit municipality keys accepted; 4/5-digit summary key kept as 5-digit county."""
    rows = _mt_rows(
        [
            [1, 1055028, "Norddorf", 3, 3, 100, 50, 10, 1, 49, 49, 1, 2],
            [2, "01055029", "Süddorf", 3, 3, 100, 50, 10, 1, 49, 49, 1, 2],
            ["Kreis Testland gesamt", 1055, "", 6, 6, 200, 100, 20, 2, 98, 98, 2, 4],
        ]
    )
    p = write_minimal_xlsx(tmp_path / "mt_county_sum.xlsx", [("Daten", rows, None, None)])
    reading = read_election_file(p)
    by_key = {u.area_key: u for u in reading.printed_totals}
    assert set(by_key) == {"01055028", "01055029", "01055"}
    county = by_key["01055"]
    assert county.printed_name == "Kreis Testland gesamt"
    assert any(a.level == "district" and a.key == "01055" for a in county.areas)


def test_l4_municipal_table_refuses_short_key_on_municipality_row(tmp_path: Path) -> None:
    """L4: a 4- or 5-digit key on a non-summary municipality row must be refused."""
    rows = _mt_rows([[1, 1055, "Norddorf", 3, 3, 100, 50, 10, 1, 49, 49, 1, 2]])
    p = write_minimal_xlsx(tmp_path / "mt_short_key.xlsx", [("Daten", rows, None, None)])
    with pytest.raises(ElectionFileError, match="Gemeindekennziffer"):
        read_election_file(p)


def test_l6_unit_election_kind_is_null_when_identical_to_reading_kind(tmp_path: Path) -> None:
    """L6: unit.election_kind must be null whenever reading.election.kind already states it."""
    mt_path = write_minimal_xlsx(
        tmp_path / "mt_kind.xlsx",
        [
            (
                "Daten",
                _mt_rows([[1, 1055028, "Norddorf", 3, 3, 100, 50, 10, 1, 49, 49, 1, 2]]),
                None,
                None,
            )
        ],
    )
    mt_reading = read_election_file(mt_path)
    assert mt_reading.election.kind == "municipal_council"
    assert all(u.election_kind is None for u in mt_reading.printed_totals)

    wb_rows: list[list[object]] = [
        ["Endgültige Ergebnisse der Kommunalwahlen in Testland 2018"],
        _WB_HEADING,
        _WB_CODES,
        ["01000001", "Stadt Test", 260, 40, 300, 30, 150, 2, 148, 90, 58],
        ["77042001", "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58],
    ]
    wb_path = write_minimal_xlsx(tmp_path / "kw_mixed.xlsx", [("T", wb_rows, None, None)])
    full = read_election_file(wb_path, state_prefix="990")
    assert full.election.kind is None
    assert {u.election_kind for u in full.units} == {"municipal_council", "district_council"}

    single_muni = read_election_file(wb_path, key="99077042", state_prefix="990")
    assert single_muni.election.kind == "district_council"
    assert all(u.election_kind is None for u in single_muni.units)

    single_city = read_election_file(wb_path, key="99001000", state_prefix="990")
    assert single_city.election.kind == "municipal_council"
    assert all(u.election_kind is None for u in single_city.units)


def test_l5_municipal_table_refuses_formula_in_data_row(tmp_path: Path) -> None:
    """L5: formula cell in a municipal table data row must raise ElectionFileError."""
    rows = _mt_rows([[1, 1055028, "Norddorf", 3, 3, 100, 50, 10, 1, 49, 49, 1, 2]])
    p = write_minimal_xlsx(tmp_path / "mt_formula.xlsx", [("Daten", rows, None, {(4, 5): "50+50"})])
    with pytest.raises(ElectionFileError, match="Formula"):
        read_election_file(p)


def test_l5_csv_association_name_postal_link_sets_separate_and_card_check(tmp_path: Path) -> None:
    """L5: CSV association-name link sets separate mode, joint note, and card accounting."""
    csv_path = tmp_path / "btw_amt.csv"
    csv_path.write_text(
        _FED_CSV_HEADER
        + "77011001;STIMMBEZIRK;;Amt-Dorf;Amt Nord;;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48\n"
        + "77911001;BRIEFWAHLBEZIRK;;;Amt Nord;;Kreis Test;1;0;0;0;0;55;0;0;0;1;54;1;54;30;24;31;23\n"
        + "77020001;STIMMBEZIRK;;Stadt Direkt;;;Kreis Test;1;200;150;50;0;110;110;0;0;1;109;1;109;60;49;61;48\n"
        + "77920001;BRIEFWAHLBEZIRK;;Stadt Direkt;;;Kreis Test;1;0;0;0;0;40;0;0;0;0;40;0;40;22;18;21;19\n",
        encoding="utf-8",
    )
    reading = read_election_file(
        csv_path,
        companion=_write_federal_companion(tmp_path),
        state_prefix="990",
    )
    bb_by_area = {u.area_key: u for u in reading.units if u.kind == "ballot_box"}
    assert bb_by_area["99077011"].postal_mode == "separate"
    assert bb_by_area["99077020"].postal_mode == "separate"
    assert any(
        n.code == "joint_postal_district" and "99077011" in n.message and "99077911" in n.message
        for n in reading.notes
    )
    exceed = [n for n in reading.notes if n.code == "postal_district_exceeds_cards"]
    assert len(exceed) == 1
    assert "55" in exceed[0].message and "40" in exceed[0].message
    assert not any(n.code == "unlinked_postal_district" for n in reading.notes)
    own_postal = [u for u in reading.units if u.kind == "postal" and u.area_key == "99077020"]
    assert len(own_postal) == 1


def test_l5_csv_fills_municipality_digits_from_district_number_for_assoc_key(
    tmp_path: Path,
) -> None:
    """L5: STIMMBEZIRK row carrying association key ...000 fills municipality from district no."""
    comp_rows: list[list[object]] = [
        [
            "Gemeinde",
            "Regionalschlüssel",
            "Feld",
            "Wahlvorschlag Kurzbezeichnung",
            "Wahlvorschlag Langbezeichnung",
            "Name Einzelbewerberin bzw. -bewerber",
        ],
        ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
        ["", "", "D2", "BVP", "Bürgerverband", ""],
    ]
    comp = write_minimal_xlsx(tmp_path / "gemeindewahl_assoc.xlsx", [("K", comp_rows, None, None)])
    csv_path = tmp_path / "assoc_fill.csv"
    csv_path.write_text(
        "Gemeinde;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
        "Waehlende gesamt (B);Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2\n"
        "990770042000;77042001;STIMMBEZIRK;400;50;200;45;5;195;100;95\n",
        encoding="utf-8",
    )
    reading = read_election_file(csv_path, companion=comp)
    assert len(reading.units) == 1
    assert reading.units[0].area_key == "990770042042"


def test_l5_entitled_added_counts_toward_own_polling_cards(tmp_path: Path) -> None:
    """L5: voters_postal <= A2 + A3 stays postal_mode='included' (not collects_other_postal)."""
    heading = [
        "Statistische Kennziffer",
        "Gemeindename",
        "Wahlberechtigte ohne Sperrvermerk",
        "Wahlberechtigte mit Sperrvermerk",
        "Wahlberechtigte nach § 16 LWO",
        "Wahlberechtigte insgesamt",
        "Briefwähler",
        "Wähler insgesamt",
        "Ungültige Stimmen",
        "Gültige Stimmen",
        "ALP",
        "BVP",
    ]
    codes = ["", "", "A1", "A2", "A3", "A", "B2b", "B", "C", "D", "D1", "D2"]
    row = ["77042001", "Neuburg", 260, 30, 10, 300, 35, 150, 2, 148, 90, 58]
    p = write_minimal_xlsx(
        tmp_path / "a3_cards.xlsx", [("T", [_WB_TITLE, heading, codes, row], None, None)]
    )
    reading = read_election_file(p, state_prefix="990")
    assert reading.units[0].postal_mode == "included"
    assert not any(n.code == "collects_other_postal_votes" for n in reading.notes)


def test_l5_trims_trailing_empty_columns_in_spreadsheet(tmp_path: Path) -> None:
    """L5: trailing blank columns beyond the filled range are trimmed (req. 3)."""
    from election_files.excel_io import read_workbook_sheets

    base = write_minimal_xlsx(
        tmp_path / "base_trim.xlsx",
        [("T", [_WB_TITLE, _WB_HEADING, _WB_CODES, *_WB_DATA], None, None)],
    )
    padded = tmp_path / "trailing_blanks.xlsx"
    with zipfile.ZipFile(base) as zin, zipfile.ZipFile(padded, "w") as zout:
        for name in zin.namelist():
            raw = zin.read(name)
            if name == "xl/worksheets/sheet1.xml":
                xml = raw.decode("utf-8").replace(
                    '<row r="2">',
                    '<row r="2">',
                    1,
                )
                idx = xml.index("</row>", xml.index('<row r="2">'))
                xml = xml[:idx] + '<c r="Z2" t="inlineStr"><is><t></t></is></c>' + xml[idx:]
                raw = xml.encode("utf-8")
            zout.writestr(name, raw)
    sheets = read_workbook_sheets(padded)
    assert len(sheets[0].rows[1]) == len(_WB_HEADING)
    reading = read_election_file(padded, state_prefix="990")
    assert len(reading.units) == 2
    assert [o.printed_name for o in reading.contests[0].options] == ["ALP", "BVP"]


def test_l5_strips_erststimmen_and_zweitstimmen_suffix_from_option_names(tmp_path: Path) -> None:
    """L5: two-vote headed workbook strips Erststimmen/Zweitstimmen suffixes from option names."""
    heading = [
        "Statistische Kennziffer",
        "Gemeindename",
        "Wahlberechtigte ohne Sperrvermerk",
        "Wahlberechtigte mit Sperrvermerk",
        "Wahlberechtigte insgesamt",
        "Briefwähler",
        "Wähler insgesamt",
        "Ungültige Stimmen",
        "Gültige Stimmen",
        "ALP Erststimmen",
        "BVP Erststimmen",
        "Ungültige Stimmen",
        "Gültige Stimmen",
        "ALP Zweitstimmen",
        "BVP Zweitstimmen",
    ]
    codes = ["", "", "A1", "A2", "A", "B2b", "B", "C", "D", "D1", "D2", "E", "F", "F1", "F2"]
    row = ["77042001", "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58, 1, 149, 88, 61]
    p = write_minimal_xlsx(
        tmp_path / "vote_suffixes.xlsx", [("T", [_WB_TITLE, heading, codes, row], None, None)]
    )
    reading = read_election_file(p, state_prefix="990")
    assert [o.printed_name for o in reading.contests[0].options] == ["ALP", "BVP"]
    assert [o.printed_name for o in reading.contests[1].options] == ["ALP", "BVP"]


def test_l5_municipal_table_without_postal_column_sets_null_postal_mode(tmp_path: Path) -> None:
    """L5: municipal table lacking postal-voter column sets postal_mode=None with note."""
    rows = _mt_rows([[1, 1055028, "Norddorf", 3, 3, 100, 50, 1, 49, 49, 1, 2]], with_postal=False)
    p = write_minimal_xlsx(tmp_path / "mt_no_postal.xlsx", [("Daten", rows, None, None)])
    reading = read_election_file(p)
    assert reading.printed_totals[0].postal_mode is None
    assert any(n.code == "postal_mode_unstated" for n in reading.notes)
