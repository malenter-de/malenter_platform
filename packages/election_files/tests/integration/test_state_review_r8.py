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
