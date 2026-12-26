"""Regression tests for independent review round 5 findings (M1-M3, L1, L4)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest

from election_files import ElectionFileError, read_election_file

from ._xlsx_helper import write_minimal_xlsx

pytestmark = pytest.mark.integration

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
    merges: list[str] | None = None,
    formulas: dict[tuple[int, int], str] | None = None,
) -> Path:
    return write_minimal_xlsx(
        path, [("2017", [[title], _STATE_HD, _STATE_CO, *rows], merges, formulas)]
    )


def test_keyed_state_workbook_single_misprint_is_note_not_unknown_column(tmp_path: Path) -> None:
    """Reproduce M1 (state_workbook): keyed read of a single misprinted row keeps it as a note."""
    wb_path = _write_state_wb(
        tmp_path / "misprint_wb.xlsx",
        "Landtagswahl 2017",
        [
            # Municipality 1 adds up cleanly (90 + 58 == 148).
            [
                "77042001",
                "K",
                "Neuburg",
                "N 001",
                43,
                "N",
                260,
                40,
                300,
                150,
                30,
                180,
                2,
                148,
                90,
                58,
            ],
            # Municipality 2 (single row) has printed valid off by 1 (50 + 48 == 98 != 99).
            ["77001001", "K", "Asch", "A 001", 90, "A", 160, 40, 200, 100, 20, 120, 2, 99, 50, 48],
        ],
    )
    reading = read_election_file(wb_path, key="99077001", state_prefix="990")
    assert len(reading.units) == 1
    assert any(n.code == "votes_sum_mismatch" for n in reading.notes)


def test_keyed_municipal_table_single_misprint_is_note_not_unknown_column(tmp_path: Path) -> None:
    """Reproduce M1 (municipal_table): keyed read of a misprinted municipality stays a note."""
    xlsx = write_minimal_xlsx(
        tmp_path / "misprint_muni.xlsx",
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
                    # Municipality 1 adds up cleanly (70 + 48 == 118).
                    [1, 99077042, "Neuburg", 4, 4, 200, 120, 20, 2, 118, 70, 1, 1, 48, 1, 1],
                    # Municipality 2 has printed valid off by 1 (50 + 40 == 90 != 91).
                    [2, 99077001, "Asch", 4, 4, 180, 100, 15, 2, 91, 50, 1, 1, 40, 1, 1],
                ],
                None,
                None,
            )
        ],
    )
    reading = read_election_file(xlsx, key="99077001")
    assert len(reading.printed_totals) == 1
    assert any(n.code == "votes_sum_mismatch" for n in reading.notes)


def test_keyed_wahlen_sh_csv_single_misprint_is_note_not_unknown_column(tmp_path: Path) -> None:
    """Reproduce M1 (wahlen_sh_csv): keyed read of a single misprinted row stays a note."""
    comp = write_minimal_xlsx(
        tmp_path / "comp_ltw.xlsx",
        [
            (
                "Feldbezeichnungen",
                [["Landtagswahl 2022"], ["ALP", "BVP"], ["D1", "D2"]],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "misprint_wsh.csv"
    csv_path.write_text(
        "\n".join(
            [
                "Gemeinde;Erfassungsgebietsnummer;Erfassungsgebietsart;"
                "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
                "Wahlberechtigte mit Wahlschein (A2);Waehlende gesamt (B);"
                "Briefwaehlende (B2b);Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2",
                # Municipality 1 adds up cleanly (100 + 95 == 195).
                "990770042042;77042001;STIMMBEZIRK;400;350;50;200;45;5;195;100;95",
                # Municipality 2 (single row) has valid off by 1 (60 + 50 == 110 != 111).
                "990770001001;77001001;STIMMBEZIRK;250;210;40;115;25;4;111;60;50",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    reading = read_election_file(csv_path, key="99077001", companion=comp)
    assert len(reading.units) == 1
    assert any(n.code == "votes_sum_mismatch" for n in reading.notes)


def test_error_cell_is_refused_not_null(tmp_path: Path) -> None:
    """Reproduce M2 (.xlsx): an Excel error cell (#REF!) must raise ElectionFileError, not null."""
    src = _write_state_wb(
        tmp_path / "base_err.xlsx",
        "Landtagswahl 2017",
        [["77042001", "K", "N", "N 001", 43, "N", 260, 40, 300, 150, 30, 180, 2, 178, 90, 88]],
    )
    bad = tmp_path / "ref_error.xlsx"
    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(bad, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if "sheet1" in name:
                data = re.sub(
                    rb'<c r="I4"><v>300</v></c>',
                    b'<c r="I4" t="e"><v>#REF!</v></c>',
                    data,
                )
            zout.writestr(name, data)

    with pytest.raises(ElectionFileError, match=r"#REF!.*ref_error\.xlsx.*2017:I4"):
        read_election_file(bad, state_prefix="990")


def test_xls_error_cell_is_refused_not_null(tmp_path: Path) -> None:
    """Reproduce M2 (.xls): a BIFF BOOLERR error cell (#REF!) must raise ElectionFileError."""
    from ..fixtures.make_xls_fixture import write_biff8_xls

    rows: list[list[object]] = [
        ["Landtagswahl 2017"],
        _STATE_HD,
        _STATE_CO,
        ["77042001", "K", "N", "N 001", 43, "N", 260, 40, 300, 150, 30, 180, 2, 178, 90, 88],
    ]
    bad = write_biff8_xls(
        tmp_path / "ref_error.xls",
        "2017",
        rows,
        error_cells={(3, 8): 0x17},  # Row 4, col I (entitled) = #REF!
    )
    with pytest.raises(ElectionFileError, match=r"#REF!.*ref_error\.xls.*2017:I4"):
        read_election_file(bad, state_prefix="990")


def test_companion_heading_row_repeating_a_code_is_refused(tmp_path: Path) -> None:
    """Reproduce M3 (global companion): repeated code in heading row must raise ElectionFileError."""
    comp = write_minimal_xlsx(
        tmp_path / "dup_global_comp.xlsx",
        [
            (
                "Feldbezeichnungen",
                [["Landtagswahl 2022"], ["ALP", "BVP", "CVP"], ["D1", "D2", "D1"]],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "ltw.csv"
    csv_path.write_text(
        "Gemeinde;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Waehlende gesamt (B);"
        "Briefwaehlende (B2b);Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2\n"
        "990770042042;77042001;STIMMBEZIRK;400;350;50;200;45;5;195;60;135\n",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"Duplicate code 'D1'.*dup_global_comp\.xlsx"):
        read_election_file(csv_path, key="99077042", companion=comp)


def test_companion_constituency_matrix_repeating_wk_is_refused(tmp_path: Path) -> None:
    """Reproduce M3 (constituency companion): duplicate constituency row must raise ElectionFileError."""
    comp = write_minimal_xlsx(
        tmp_path / "dup_wk_comp.xlsx",
        [
            (
                "Bundestagswahl 2025",
                [
                    ["Wahlkreis", "D1", "D2", "F1", "F2"],
                    ["01 - Nord", "A (ALP)", "B (BVP)", "ALP", "BVP"],
                    ["01 - Nord", "C (ALP)", "B (BVP)", "ALP", "BVP"],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "btw.csv"
    csv_path.write_text(
        "Wahlkreis;Gemeinde;Erfassungsgebietsnummer;Erfassungsgebietsart;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Waehlende gesamt (B);"
        "Briefwaehlende (B2b);Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2\n"
        "01 - Nord;990770042042;77042001;STIMMBEZIRK;400;350;50;200;45;5;195;60;135;5;195;60;135\n",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"Duplicate constituency.*dup_wk_comp\.xlsx"):
        read_election_file(csv_path, key="99077042", companion=comp)


def test_workbook_repeating_code_A_is_refused(tmp_path: Path) -> None:
    """Reproduce M3 (workbook): duplicate structural code 'A' must raise ElectionFileError."""
    hd = [*_STATE_HD[:9], "Wahlberechtigte insgesamt", *_STATE_HD[9:]]
    co = [*_STATE_CO[:9], "A", *_STATE_CO[9:]]
    row = ["77042001", "K", "N", "N 001", 43, "N", 260, 40, 300, 999, 150, 30, 180, 2, 178, 90, 88]
    wb = write_minimal_xlsx(
        tmp_path / "dup_code_a.xlsx",
        [("2017", [["Landtagswahl 2017"], hd, co, row], None, None)],
    )
    with pytest.raises(ElectionFileError, match=r"Duplicate column code 'A'.*dup_code_a\.xlsx"):
        read_election_file(wb, state_prefix="990")


def test_workbook_repeating_option_code_D2_is_refused(tmp_path: Path) -> None:
    """Reproduce M3 (workbook): duplicate option code 'D2' must raise ElectionFileError."""
    hd = [*_STATE_HD, "CVP"]
    co = [*_STATE_CO, "D2"]
    row = ["77042001", "K", "N", "N 001", 43, "N", 260, 40, 300, 150, 30, 180, 2, 178, 90, 40, 48]
    wb = write_minimal_xlsx(
        tmp_path / "dup_code_d2.xlsx",
        [("2017", [["Landtagswahl 2017"], hd, co, row], None, None)],
    )
    with pytest.raises(ElectionFileError, match=r"Duplicate column code 'D2'.*dup_code_d2\.xlsx"):
        read_election_file(wb, state_prefix="990")


def test_ballot_box_with_postal_voters_and_separate_postal_keeps_separate_and_notes(
    tmp_path: Path,
) -> None:
    """Verify L1: ballot box with voters_postal > 0 beside separate postal stays separate + note."""
    wb = _write_state_wb(
        tmp_path / "sep_with_postal.xlsx",
        "Endgültige Ergebnisse der Landtagswahl 2017",
        [
            [
                "77042001",
                "K",
                "Neuburg",
                "N 001",
                43,
                "Neuburg",
                260,
                40,
                300,
                150,
                2,
                152,
                2,
                150,
                90,
                60,
            ],
            [
                "77943001",
                "K",
                "",
                "Neuburg Briefwahl",
                43,
                "Neuburg",
                0,
                0,
                0,
                0,
                30,
                30,
                1,
                29,
                15,
                14,
            ],
        ],
    )
    reading = read_election_file(wb, key="99077042", state_prefix="990")
    bb = next(u for u in reading.units if u.kind == "ballot_box")
    assert bb.postal_mode == "separate"
    l1_notes = [
        n for n in reading.notes if n.code == "postal_voters_in_ballot_box_with_separate_postal"
    ]
    assert len(l1_notes) == 1
    assert l1_notes[0].source_ref == bb.source_ref
    assert "2" in l1_notes[0].message


def _to_strict_ooxml(src: Path, dst: Path) -> Path:
    """Rewrite a transitional .xlsx into Strict Open XML Spreadsheet namespaces."""
    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(dst, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            data = data.replace(
                b"http://schemas.openxmlformats.org/spreadsheetml/2006/main",
                b"http://purl.oclc.org/ooxml/spreadsheetml/main",
            )
            data = data.replace(
                b"http://schemas.openxmlformats.org/officeDocument/2006/relationships",
                b"http://purl.oclc.org/ooxml/officeDocument/relationships",
            )
            zout.writestr(name, data)
    return dst


def test_strict_open_xml_workbook_formulas_and_merges_are_detected(tmp_path: Path) -> None:
    """Reproduce L4: Strict Open XML workbooks must still have formulas and merges checked."""
    trans_formula = _write_state_wb(
        tmp_path / "trans_f.xlsx",
        "Landtagswahl 2017",
        [["77042001", "K", "N", "N 001", 43, "N", 260, 40, 300, 150, 30, 180, 2, 178, 90, 88]],
        formulas={(4, 8): "G4+H4"},
    )
    strict_formula = _to_strict_ooxml(trans_formula, tmp_path / "strict_formula.xlsx")
    with pytest.raises(ElectionFileError, match=r"Formula.*strict_formula\.xlsx.*2017:I4"):
        read_election_file(strict_formula, state_prefix="990")

    trans_merge = write_minimal_xlsx(
        tmp_path / "trans_m.xlsx",
        [
            (
                "2017",
                [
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
                        "ALP",
                        "BVP",
                    ],
                    ["", "A1", "A2", "A", "B1", "B2b", "B", "C", "D", "D1", "D2"],
                    ["77042001", 260, 40, 300, 150, 30, 180, 2, 178, 90, 88],
                ],
                ["B2:E2"],  # Shifted over B1
                None,
            )
        ],
    )
    strict_merge = _to_strict_ooxml(trans_merge, tmp_path / "strict_merge.xlsx")
    with pytest.raises(ElectionFileError, match=r"shifted over codes.*strict_merge\.xlsx"):
        read_election_file(strict_merge, state_prefix="990")
