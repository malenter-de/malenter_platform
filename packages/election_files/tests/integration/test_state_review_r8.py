"""Regression tests for independent review round 8 findings (L1-L3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_election_file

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
