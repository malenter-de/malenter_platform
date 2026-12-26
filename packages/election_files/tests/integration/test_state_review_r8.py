"""Regression tests for independent review round 8 findings (L1-L3)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from election_files import ElectionFileError, load_headerless_layouts, read_election_file

from ._xlsx_helper import write_minimal_xlsx

pytestmark = pytest.mark.integration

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

_CSV_HEADER = (
    "Wahlbezirk;Wahlbezirksart;Ortsteil;Gemeinde;Amt;Verwaltungsgemeinschaft;Landkreis;Wahlkreis;"
    "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
    "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im Waehlerverzeichnis (A3);"
    "Waehlende gesamt (B);Urnenwaehlende laut Stimmabgabevermerk im Waehlerverzeichnis (B1);"
    "Urnenwaehlende mit Wahlschein (B2a);Briefwaehlende (B2b);"
    "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);"
    "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);D1;D2;F1;F2\n"
)


def _write_csv_companion(tmp_path: Path) -> Path:
    rows: list[list[object]] = [
        ["Bundestagswahl 2025 in Testland"],
        ["Wahlkreis", "D1", "D2", "F1", "F2"],
        ["1", "ALP", "BVP", "ALP", "BVP"],
    ]
    return write_minimal_xlsx(tmp_path / "btw_comp.xlsx", [("Feldbezeichnungen", rows, None, None)])


def _mt_header_rows() -> list[list[object]]:
    top: list[object] = [""] * 10 + [1, "ALP", "Partei"]
    sub: list[object] = [
        "Lfd. Nr",
        "Gemeindekennziffer",
        "Gemeindename",
        "Regulär zu vergebende Sitze",
        "Tatsächlich vergebene Sitze",
        "Wahlberechtigte",
        "Wähler insgesamt",
        "Darunter Briefwähler",
        "Ungültige Stimmen",
        "Gültige Stimmen",
        "Stimmen",
        "Mandate Frauen",
        "Mandate Männer",
    ]
    return [["Endgültige Ergebnisse der Gemeindewahlen am 6. Mai 2018"], top, sub]


@pytest.mark.parametrize("short_key", ["1", "42", "770", "7704", "77042", "770420"])
def test_l1_headed_workbook_refuses_short_numeric_key_with_file_and_row(
    tmp_path: Path, short_key: str
) -> None:
    """L1: a 1-to-6-digit statistical key in a headed workbook is damage and must be refused."""
    rows: list[list[object]] = [
        _WB_TITLE,
        _WB_HEADING,
        _WB_CODES,
        ["77042001", "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58],
        [short_key, "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58],
    ]
    wb = write_minimal_xlsx(tmp_path / f"short_{short_key}.xlsx", [("Daten", rows, None, None)])
    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(wb, state_prefix="990")
    msg = str(exc_info.value)
    assert f"short_{short_key}.xlsx" in msg
    assert "row 5" in msg


@pytest.mark.parametrize("short_key", ["1", "42", "280", "2800", "28001", "280010"])
def test_l1_csv_refuses_short_numeric_key_with_file_and_row(tmp_path: Path, short_key: str) -> None:
    """L1: a 1-to-6-digit district key in a portal CSV is damage and must be refused."""
    comp = _write_csv_companion(tmp_path)
    csv_path = tmp_path / f"short_{short_key}.csv"
    csv_path.write_text(
        _CSV_HEADER
        + "77042001;STIMMBEZIRK;;Neuburg;;;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48\n"
        + f"{short_key};STIMMBEZIRK;;Neuburg;;;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48\n",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(csv_path, companion=comp, state_prefix="990")
    msg = str(exc_info.value)
    assert f"short_{short_key}.csv" in msg
    assert "line 3" in msg


def test_l1_seven_digit_key_with_lost_leading_zero_stays_accepted(tmp_path: Path) -> None:
    """L1: a 7-digit numeric key (single lost leading zero) remains valid."""
    rows: list[list[object]] = [
        _WB_TITLE,
        _WB_HEADING,
        _WB_CODES,
        [1000001, "Stadt Eins", 260, 40, 300, 30, 150, 2, 148, 90, 58],
    ]
    wb = write_minimal_xlsx(tmp_path / "seven_digits.xlsx", [("Daten", rows, None, None)])
    reading = read_election_file(wb, state_prefix="990")
    assert len(reading.units) == 1
    assert reading.units[0].area_key == "99001000"
    assert reading.units[0].number == "001"


def test_l1_header_only_workbook_municipal_table_and_csv_are_refused(tmp_path: Path) -> None:
    """L1: files carrying headings and no data rows must raise ElectionFileError."""
    wb = write_minimal_xlsx(
        tmp_path / "empty_wb.xlsx",
        [("Daten", [_WB_TITLE, _WB_HEADING, _WB_CODES], None, None)],
    )
    with pytest.raises(ElectionFileError, match=r"empty_wb\.xlsx"):
        read_election_file(wb, state_prefix="990")

    mt = write_minimal_xlsx(
        tmp_path / "empty_mt.xlsx",
        [("Daten", _mt_header_rows(), None, None)],
    )
    with pytest.raises(ElectionFileError, match=r"empty_mt\.xlsx"):
        read_election_file(mt)

    comp = _write_csv_companion(tmp_path)
    csv_path = tmp_path / "empty.csv"
    csv_path.write_text(_CSV_HEADER, encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"empty\.csv"):
        read_election_file(csv_path, companion=comp, state_prefix="990")


def test_l2_file_assigned_postal_row_exceeding_cards_keeps_place_and_honest_note(
    tmp_path: Path,
) -> None:
    """L2: a postal row assigned to one municipality by the file keeps its place without claiming joint."""
    # 1. Headed workbook: postal row carries municipality key 77042 (77042950), 100 postal > 40 cards.
    wb_rows: list[list[object]] = [
        _WB_TITLE,
        _WB_HEADING,
        _WB_CODES,
        ["77042001", "Neuburg", 260, 40, 300, 0, 150, 2, 148, 90, 58],
        ["77042950", "Neuburg", 0, 0, 0, 100, 100, 1, 99, 55, 44],
    ]
    wb = write_minimal_xlsx(tmp_path / "own_postal_exceeds.xlsx", [("Daten", wb_rows, None, None)])
    r_wb = read_election_file(wb, state_prefix="990")
    bb_wb = [u for u in r_wb.units if u.kind == "ballot_box"]
    po_wb = [u for u in r_wb.units if u.kind == "postal"]
    assert (
        len(bb_wb) == 1 and bb_wb[0].area_key == "99077042" and bb_wb[0].postal_mode == "separate"
    )
    assert len(po_wb) == 1 and po_wb[0].area_key == "99077042" and po_wb[0].number == "950"
    assert not any(n.code == "joint_postal_district" for n in r_wb.notes)
    wb_notes = [n for n in r_wb.notes if n.code == "postal_district_exceeds_cards"]
    assert len(wb_notes) == 1
    assert "100" in wb_notes[0].message and "40" in wb_notes[0].message
    assert "joint postal district" not in wb_notes[0].message.lower()
    assert "assigned by the file" in wb_notes[0].message.lower()

    # 2. Portal CSV: postal row carries the municipality's own name, 100 postal > 40 cards.
    comp = _write_csv_companion(tmp_path)
    csv_path = tmp_path / "own_postal_exceeds.csv"
    csv_path.write_text(
        _CSV_HEADER
        + "77042001;STIMMBEZIRK;;Neuburg;;;Kreis Test;1;300;260;40;0;150;150;0;0;2;148;1;149;90;58;91;58\n"
        + "77942001;BRIEFWAHLBEZIRK;;Neuburg;;;Kreis Test;1;0;0;0;0;100;0;0;100;1;99;1;99;55;44;56;43\n",
        encoding="utf-8",
    )
    r_csv = read_election_file(csv_path, companion=comp, state_prefix="990")
    bb_csv = [u for u in r_csv.units if u.kind == "ballot_box"]
    po_csv = [u for u in r_csv.units if u.kind == "postal"]
    assert (
        len(bb_csv) == 1
        and bb_csv[0].area_key == "99077042"
        and bb_csv[0].postal_mode == "separate"
    )
    assert len(po_csv) == 1 and po_csv[0].area_key == "99077042"
    assert not any(n.code == "joint_postal_district" for n in r_csv.notes)
    csv_notes = [n for n in r_csv.notes if n.code == "postal_district_exceeds_cards"]
    assert len(csv_notes) == 1
    assert "100" in csv_notes[0].message and "40" in csv_notes[0].message
    assert "joint postal district" not in csv_notes[0].message.lower()
    assert "assigned by the file" in csv_notes[0].message.lower()


def test_l3_01_unknown_wahlbezirksart_is_refused(tmp_path: Path) -> None:
    """L3 #1: unknown Wahlbezirksart must raise ElectionFileError rather than silently becoming ballot_box."""
    comp = _write_csv_companion(tmp_path)
    csv_path = tmp_path / "bad_art.csv"
    csv_path.write_text(
        _CSV_HEADER
        + "77042001;SONDERBEZIRK;;Neuburg;;;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48\n",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"Unknown unit kind 'SONDERBEZIRK'.*line 2"):
        read_election_file(csv_path, companion=comp, state_prefix="990")


def test_l3_02_ausbleibend_j_alone_emits_merged_ballot_box_note(tmp_path: Path) -> None:
    """L3 #2: Ausbleibend='J' without target columns still emits a merged_ballot_box note."""
    comp = write_minimal_xlsx(
        tmp_path / "gw_comp_l3.xlsx",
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
                    ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
                    ["", "", "D2", "BVP", "Bürgerverband", ""],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "ausbleibend_only.csv"
    csv_path.write_text(
        "Gemeinde;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Ausgezaehlt abweichend Gebiet;Ausgezaehlt abweichend AGS;Ausbleibend;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
        "Waehlende gesamt (B);Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2\n"
        "990770042042;77042001;STIMMBEZIRK;;;J;50;0;0;0;0;0;0;0\n"
        "990770042042;77042002;STIMMBEZIRK;;;N;250;40;150;30;2;148;90;58\n",
        encoding="utf-8",
    )
    reading = read_election_file(csv_path, companion=comp)
    merged = [n for n in reading.notes if n.code == "merged_ballot_box"]
    assert len(merged) == 1
    assert "001" in merged[0].message and "elsewhere" in merged[0].message


def test_l3_03_csv_key_association_changed_note(tmp_path: Path) -> None:
    """L3 #3: querying a 12-digit ARS whose association code differs emits key_association_changed."""
    comp = write_minimal_xlsx(
        tmp_path / "gw_comp_assoc.xlsx",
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
                    ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
                    ["", "", "D2", "BVP", "Bürgerverband", ""],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "assoc_changed.csv"
    csv_path.write_text(
        "Gemeinde;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
        "Waehlende gesamt (B);Briefwaehlende mit Wahlschein in Urnenwahllokal;"
        "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2\n"
        "990770042042;77042001;STIMMBEZIRK;300;40;180;30;2;178;100;78\n",
        encoding="utf-8",
    )
    reading = read_election_file(csv_path, key="990770099042", companion=comp)
    assert len(reading.units) == 1
    changed = [n for n in reading.notes if n.code == "key_association_changed"]
    assert len(changed) == 1
    assert "990770099042" in changed[0].message and "990770042042" in changed[0].message


def test_l3_04_admin_union_with_two_postal_keys_links_nobody(tmp_path: Path) -> None:
    """L3 #4: a Verwaltungsgemeinschaft with two distinct postal keys must not link either blindly."""
    comp = _write_csv_companion(tmp_path)
    csv_path = tmp_path / "vg_two_postal.csv"
    csv_path.write_text(
        _CSV_HEADER
        + "77010001;STIMMBEZIRK;;Dorf A;;VG Zwei;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48\n"
        + "77924001;BRIEFWAHLBEZIRK;;;;VG Zwei;Kreis Test;1;0;0;0;0;20;0;0;20;0;20;0;20;12;8;12;8\n"
        + "77925001;BRIEFWAHLBEZIRK;;;;VG Zwei;Kreis Test;1;0;0;0;0;15;0;0;15;0;15;0;15;9;6;9;6\n",
        encoding="utf-8",
    )
    reading = read_election_file(csv_path, companion=comp, state_prefix="990")
    bb = next(u for u in reading.units if u.kind == "ballot_box")
    assert bb.postal_mode is None
    assert not any(n.code == "joint_postal_district" for n in reading.notes)
    unlinked = [n for n in reading.notes if n.code == "unlinked_postal_district"]
    assert len(unlinked) == 2


def test_l3_05_csv_data_in_trailing_unheaded_column_is_refused(tmp_path: Path) -> None:
    """L3 #5: non-empty data in a trailing column without a heading must raise ElectionFileError."""
    comp = _write_csv_companion(tmp_path)
    csv_path = tmp_path / "trailing_data.csv"
    csv_path.write_text(
        _CSV_HEADER.rstrip("\n")
        + ";\n"
        + "77042001;STIMMBEZIRK;;Neuburg;;;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48;STRAY\n",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"STRAY.*trailing empty column.*line 2"):
        read_election_file(csv_path, companion=comp, state_prefix="990")


def test_l3_06_shifted_stimmen_merged_heading_is_refused(tmp_path: Path) -> None:
    """L3 #6: merged heading 'Stimmen' shifted over non-C/D/E/F codes must be refused."""
    rows: list[list[object]] = [
        _WB_TITLE,
        [
            "Statistische Kennziffer",
            "Gemeindename",
            "Wahlberechtigte",
            "",
            "",
            "Wähler",
            "",
            "Stimmen",
            "",
            "Von den gültigen Stimmen",
            "",
        ],
        [
            "",
            "",
            "ohne Sperrvermerk",
            "mit Sperrvermerk",
            "insgesamt",
            "Briefwähler",
            "insgesamt",
            "Ungültige",
            "Gültige",
            "ALP",
            "BVP",
        ],
        _WB_CODES,
        ["77042001", "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58],
    ]
    # H2:J2 merges 'Stimmen' over C, D, and D1 (option column!).
    wb = write_minimal_xlsx(
        tmp_path / "shifted_stimmen.xlsx",
        [("Daten", rows, ["C2:E2", "F2:G2", "H2:J2"], None)],
    )
    with pytest.raises(ElectionFileError, match=r"Merged heading 'Stimmen'.*H2:J2"):
        read_election_file(wb, state_prefix="990")


def test_l3_07_duplicate_metadata_column_in_headed_workbook_is_refused(tmp_path: Path) -> None:
    """L3 #7: duplicate metadata column heading in a headed workbook must be refused."""
    rows: list[list[object]] = [
        _WB_TITLE,
        ["Gemeindename", *_WB_HEADING],
        ["", *_WB_CODES],
        ["Neuburg", "77042001", "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58],
    ]
    wb = write_minimal_xlsx(tmp_path / "dup_meta.xlsx", [("Daten", rows, None, None)])
    with pytest.raises(ElectionFileError, match=r"Duplicate metadata column 'Gemeindename'"):
        read_election_file(wb, state_prefix="990")


def test_l3_08_duplicate_structural_column_in_municipal_table_is_refused(tmp_path: Path) -> None:
    """L3 #8: duplicate structural column in a municipal seat table must be refused."""
    top: list[object] = [""] * 11 + [1, "ALP", "Partei"]
    sub: list[object] = [
        "Lfd. Nr",
        "Gemeindekennziffer",
        "Gemeindename",
        "Gemeindename",
        "Regulär zu vergebende Sitze",
        "Tatsächlich vergebene Sitze",
        "Wahlberechtigte",
        "Wähler insgesamt",
        "Darunter Briefwähler",
        "Ungültige Stimmen",
        "Gültige Stimmen",
        "Stimmen",
        "Mandate Frauen",
        "Mandate Männer",
    ]
    rows: list[list[object]] = [
        ["Endgültige Ergebnisse der Gemeindewahlen am 6. Mai 2018"],
        top,
        sub,
        [1, 1055028, "Norddorf", "Norddorf", 3, 3, 100, 50, 10, 1, 49, 49, 1, 2],
    ]
    mt = write_minimal_xlsx(tmp_path / "dup_mt_col.xlsx", [("Daten", rows, None, None)])
    with pytest.raises(ElectionFileError, match=r"Duplicate structural column 'Gemeindename'"):
        read_election_file(mt)


def test_l3_09_missing_option_number_in_municipal_table_is_refused(tmp_path: Path) -> None:
    """L3 #9: missing option sequence number in municipal table top header must be refused."""
    rows = _mt_header_rows()
    rows[1][10] = ""  # erase option number 1
    rows.append([1, 1055028, "Norddorf", 3, 3, 100, 50, 10, 1, 49, 49, 1, 2])
    mt = write_minimal_xlsx(tmp_path / "missing_opt_no.xlsx", [("Daten", rows, None, None)])
    with pytest.raises(ElectionFileError, match=r"Misaligned option header triple"):
        read_election_file(mt)


def test_l3_10_and_11_turnout_postal_detection_checks_b1_and_b2b(tmp_path: Path) -> None:
    """L3 #10/#11: A=0, B>0 row is NOT postal when B1 > 0 (without B2b) or B2b != B."""
    # Case 10: B1 = 10 (> 0) with A = 0, B = 50 and NO B2b column -> only the B1 guard
    # keeps this row a ballot_box (removing the B1 check turns it into postal).
    heading_b1 = [
        "Statistische Kennziffer",
        "Gemeindename",
        "Wahlberechtigte ohne Sperrvermerk",
        "Wahlberechtigte mit Sperrvermerk",
        "Wahlberechtigte insgesamt",
        "Urnenwähler ohne Wahlschein",
        "Wähler insgesamt",
        "Ungültige Stimmen",
        "Gültige Stimmen",
        "ALP",
        "BVP",
    ]
    codes_b1 = ["", "", "A1", "A2", "A", "B1", "B", "C", "D", "D1", "D2"]
    rows_b1: list[list[object]] = [
        _WB_TITLE,
        heading_b1,
        codes_b1,
        ["77042001", "Neuburg", 0, 0, 0, 10, 50, 0, 50, 30, 20],
    ]
    wb_b1 = write_minimal_xlsx(tmp_path / "b1_nonzero.xlsx", [("Daten", rows_b1, None, None)])
    r_b1 = read_election_file(wb_b1, state_prefix="990")
    assert len(r_b1.units) == 1 and r_b1.units[0].kind == "ballot_box"

    # Case 11: B1 = 0, B2b = 40 != B = 50 with A = 0 -> stays ballot_box (not postal).
    heading_b2b = [
        "Statistische Kennziffer",
        "Gemeindename",
        "Wahlberechtigte ohne Sperrvermerk",
        "Wahlberechtigte mit Sperrvermerk",
        "Wahlberechtigte insgesamt",
        "Urnenwähler ohne Wahlschein",
        "Briefwähler",
        "Wähler insgesamt",
        "Ungültige Stimmen",
        "Gültige Stimmen",
        "ALP",
        "BVP",
    ]
    codes_b2b = ["", "", "A1", "A2", "A", "B1", "B2b", "B", "C", "D", "D1", "D2"]
    rows_b2b: list[list[object]] = [
        _WB_TITLE,
        heading_b2b,
        codes_b2b,
        ["77042001", "Neuburg", 0, 0, 0, 0, 40, 50, 0, 50, 30, 20],
    ]
    wb_b2b = write_minimal_xlsx(tmp_path / "b2b_mismatch.xlsx", [("Daten", rows_b2b, None, None)])
    r_b2b = read_election_file(wb_b2b, state_prefix="990")
    assert len(r_b2b.units) == 1 and r_b2b.units[0].kind == "ballot_box"


@pytest.mark.parametrize("bad_prefix", ["01", "0100", "99A", ""])
def test_l3_12_headerless_layout_refuses_bad_state_prefix_length(
    tmp_path: Path, bad_prefix: str
) -> None:
    """L3 #12: headerless layout state_prefix must be exactly 3 ASCII digits."""
    bad_json = tmp_path / "bad_prefix.json"
    bad_json.write_text(
        json.dumps(
            {
                "b" * 64: {
                    "description_document": "desc.pdf",
                    "description_page": 2,
                    "election_kind": "state",
                    "result_status": "final",
                    "state_prefix": bad_prefix,
                    "columns": [
                        {"role": "statistical_key", "code": "EF1", "heading": "Kennziffer"}
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match="3-digit 'state_prefix'"):
        load_headerless_layouts(bad_json)


def test_l3_voters_equal_entitled_stays_included(tmp_path: Path) -> None:
    """L3 boundary: voters == entitled with voters_postal <= cards stays postal_mode='included'."""
    rows: list[list[object]] = [
        _WB_TITLE,
        _WB_HEADING,
        _WB_CODES,
        ["77042001", "Neuburg", 260, 40, 300, 40, 300, 0, 300, 180, 120],
    ]
    wb = write_minimal_xlsx(tmp_path / "voters_eq_entitled.xlsx", [("Daten", rows, None, None)])
    reading = read_election_file(wb, state_prefix="990")
    assert reading.units[0].postal_mode == "included"
    assert not any(n.code == "collects_other_postal_votes" for n in reading.notes)


@pytest.mark.parametrize("bad_key", ["77042/2", "7704200/2"])
def test_l6_short_key_with_slash_suffix_is_refused_in_workbook_and_csv(
    tmp_path: Path, bad_key: str
) -> None:
    """L6: short statistical keys carrying a slash suffix must be refused with file and row."""
    slug = bad_key.replace("/", "_")
    wb_rows: list[list[object]] = [
        _WB_TITLE,
        _WB_HEADING,
        _WB_CODES,
        ["77044007/2", "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58],
        [bad_key, "Neuburg", 260, 40, 300, 30, 150, 2, 148, 90, 58],
    ]
    wb = write_minimal_xlsx(tmp_path / f"slash_{slug}.xlsx", [("Daten", wb_rows, None, None)])
    with pytest.raises(ElectionFileError) as wb_exc:
        read_election_file(wb, state_prefix="990")
    assert f"slash_{slug}.xlsx" in str(wb_exc.value)
    assert "row 5" in str(wb_exc.value)

    comp = _write_csv_companion(tmp_path)
    csv_path = tmp_path / f"slash_{slug}.csv"
    csv_path.write_text(
        _CSV_HEADER
        + "77044007/2;STIMMBEZIRK;;Neuburg;;;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48\n"
        + f"{bad_key};STIMMBEZIRK;;Neuburg;;;Kreis Test;1;200;160;40;0;120;120;0;0;2;118;1;119;70;48;71;48\n",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError) as csv_exc:
        read_election_file(csv_path, companion=comp, state_prefix="990")
    assert f"slash_{slug}.csv" in str(csv_exc.value)
    assert "line 3" in str(csv_exc.value)


def test_l2_unlinked_file_assigned_postal_row_keeps_place_and_honest_note(
    tmp_path: Path,
) -> None:
    """L2: unlinked postal row assigned by key to one municipality keeps its place and honest note."""
    rows: list[list[object]] = [
        _WB_TITLE,
        _WB_HEADING,
        _WB_CODES,
        ["77043001", "Altdorf", 260, 40, 300, 0, 150, 2, 148, 90, 58],
        ["77042950", "Neuburg", 0, 0, 0, 60, 60, 1, 59, 35, 24],
    ]
    wb = write_minimal_xlsx(tmp_path / "unlinked_assigned.xlsx", [("Daten", rows, None, None)])
    reading = read_election_file(wb, state_prefix="990")
    po = [u for u in reading.units if u.kind == "postal"]
    assert len(po) == 1
    assert po[0].area_key == "99077042"
    assert po[0].number == "950"
    unlinked = [n for n in reading.notes if n.code == "unlinked_postal_district"]
    assert len(unlinked) == 1
    assert "60" in unlinked[0].message
    assert "assigned by the file" in unlinked[0].message.lower()
    assert "joint postal district" not in unlinked[0].message.lower()
