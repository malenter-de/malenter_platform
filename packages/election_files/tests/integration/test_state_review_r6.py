"""Regression tests for independent review round 6 findings (M1, M2, L1-L5)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from election_files import ElectionFileError, UnknownColumnError, read_election_file

from ._xlsx_helper import write_minimal_xlsx

pytestmark = pytest.mark.integration

_TITLE = "Endgültige Ergebnisse der Kommunalwahlen in Testland 2018"
_BASE_MERGES = ["D2:G2", "H2:K2", "L2:M2", "N2:P2"]


def _party_wb_rows(
    names: list[str],
    group: str = "Von den gültigen Stimmen entfallen auf",
) -> list[list[object]]:
    n = len(names)
    return [
        [_TITLE],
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
            group,
            *[""] * (n - 1),
        ],
        [
            "",
            "",
            "",
            "ohne Sperrvermerk",
            "mit Sperrvermerk",
            "nach § 16 GKWO",
            "insgesamt",
            "Stimmabgabevermerk",
            "mit Wahlschein",
            "Briefwähler",
            "insgesamt",
            "Ungültige",
            "Gültige",
            *names,
        ],
        [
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
            *[f"D{i + 1}" for i in range(n)],
        ],
        ["77042001", "K", "Neuburg", 260, 40, 0, 300, 140, 0, 35, 175, 2, 173, 100, 50, 23],
    ]


def test_m1_control_valid_party_headings(tmp_path: Path) -> None:
    p = write_minimal_xlsx(
        tmp_path / "control.xlsx",
        [("S", _party_wb_rows(["ALP", "BVP", "CVP"]), _BASE_MERGES, None)],
    )
    reading = read_election_file(p, state_prefix="990")
    assert [o.printed_name for o in reading.contests[0].options] == ["ALP", "BVP", "CVP"]


def test_party_heading_moved_one_right(tmp_path: Path) -> None:
    """M1: empty option heading under multi-option group merge must be refused."""
    p = write_minimal_xlsx(
        tmp_path / "moved_right.xlsx",
        [("S", _party_wb_rows(["", "ALP", "CVP"]), _BASE_MERGES, None)],
    )
    with pytest.raises(ElectionFileError):
        read_election_file(p, state_prefix="990")


def test_party_heading_merged_over_neighbour(tmp_path: Path) -> None:
    """M1: party heading merged horizontally over neighbour option code must be refused."""
    p = write_minimal_xlsx(
        tmp_path / "merged_over.xlsx",
        [("S", _party_wb_rows(["ALP", "", "CVP"]), [*_BASE_MERGES, "N3:O3"], None)],
    )
    with pytest.raises(ElectionFileError):
        read_election_file(p, state_prefix="990")


def test_two_columns_same_party(tmp_path: Path) -> None:
    """M1: duplicate option name within one contest must be refused."""
    p = write_minimal_xlsx(
        tmp_path / "dup_party.xlsx",
        [("S", _party_wb_rows(["ALP", "ALP", "CVP"]), _BASE_MERGES, None)],
    )
    with pytest.raises(ElectionFileError):
        read_election_file(p, state_prefix="990")


def test_party_heading_moved_in_xls(tmp_path: Path) -> None:
    """M1: moved option heading under unmerged group banner in .xls must be refused."""
    from ..fixtures.make_xls_fixture import write_biff8_xls

    p = write_biff8_xls(tmp_path / "moved.xls", "S", _party_wb_rows(["", "ALP", "CVP"]))
    with pytest.raises(ElectionFileError):
        read_election_file(p, state_prefix="990")


_CSV_HEADER_PREFIX = (
    "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
    "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
    "Waehlende gesamt (B);Briefwaehlende mit Wahlschein in Urnenwahllokal;"
    "Stimmen ungueltige (C);Stimmen gueltige (D);"
)
_COMP_HEADER = [
    "Gemeinde",
    "Regionalschlüssel",
    "Feld",
    "Wahlvorschlag Kurzbezeichnung",
    "Wahlvorschlag Langbezeichnung",
    "Name Einzelbewerberin bzw. -bewerber",
]


def _write_csv_companion(tmp_path: Path, extra: list[list[object]] | None = None) -> Path:
    rows: list[list[object]] = [
        _COMP_HEADER,
        ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
        ["", "", "D2", "BVP", "Bürgerverband", ""],
        *(extra or []),
    ]
    return write_minimal_xlsx(tmp_path / "gemeindewahl_comp.xlsx", [("K", rows, None, None)])


def test_csv_joint_postal_district_exceeding_cards_has_note(tmp_path: Path) -> None:
    """M2: CSV shared postal district exceeding linked polling cards emits note naming both."""
    csv_path = tmp_path / "gw.csv"
    csv_path.write_text(
        _CSV_HEADER_PREFIX
        + "D1;D2\n"
        + "990770042042;;77042001;STIMMBEZIRK;400;40;200;0;5;195;100;95\n"
        + "990770042000;;77942001;BRIEFWAHLBEZIRK;0;0;75;0;0;75;40;35\n",
        encoding="utf-8",
    )
    comp = _write_csv_companion(
        tmp_path,
        [
            ["Amt", "990770042000", "D1", "ALP", "Allgemeine Liste", ""],
            ["", "", "D2", "BVP", "Bürgerverband", ""],
        ],
    )
    reading = read_election_file(csv_path, companion=comp)
    exceed = [n for n in reading.notes if n.code == "postal_district_exceeds_cards"]
    assert len(exceed) == 1
    assert "75" in exceed[0].message and "40" in exceed[0].message
    assert not any(n.code == "unlinked_postal_district" for n in reading.notes)


def test_csv_unlinked_postal_district_does_not_claim_zero_cards(tmp_path: Path) -> None:
    """M2: CSV postal district with no linked municipality emits unlinked_postal_district."""
    csv_path = tmp_path / "gw_unlinked.csv"
    csv_path.write_text(
        _CSV_HEADER_PREFIX
        + "D1;D2\n"
        + "990770042042;;77042001;STIMMBEZIRK;400;40;200;35;5;195;100;95\n"
        + "990770099000;;77999001;BRIEFWAHLBEZIRK;0;0;75;0;0;75;40;35\n",
        encoding="utf-8",
    )
    comp = _write_csv_companion(
        tmp_path,
        [
            ["Amt Unlinked", "990770099000", "D1", "ALP", "Allgemeine Liste", ""],
            ["", "", "D2", "BVP", "Bürgerverband", ""],
        ],
    )
    reading = read_election_file(csv_path, companion=comp)
    unlinked = [n for n in reading.notes if n.code == "unlinked_postal_district"]
    assert len(unlinked) == 1
    assert "no municipality" in unlinked[0].message.lower()
    assert "75" in unlinked[0].message
    assert not any(n.code == "postal_district_exceeds_cards" for n in reading.notes)


def test_workbook_unlinked_postal_district_does_not_claim_zero_cards(tmp_path: Path) -> None:
    """M2: workbook postal row with no linked municipality emits unlinked_postal_district."""
    rows: list[list[object]] = [
        ["Endgültige Ergebnisse der Landtagswahl in Testland 2017"],
        [
            "Statistische Kennziffer",
            "Kreisname",
            "Gemeindename",
            "Ämterschlüssel",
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
        ],
        ["", "", "", "", "A1", "A2", "A", "B1", "B2b", "B", "C", "D", "D1", "D2"],
        ["77042001", "K", "Neuburg", "42", 260, 40, 300, 140, 35, 175, 2, 173, 100, 73],
        ["77999001", "K", "", "99", 0, 0, 0, 0, 75, 75, 0, 75, 40, 35],
    ]
    wb = write_minimal_xlsx(tmp_path / "unlinked_wb.xlsx", [("2017", rows, None, None)])
    reading = read_election_file(wb, state_prefix="990")
    unlinked = [n for n in reading.notes if n.code == "unlinked_postal_district"]
    assert len(unlinked) == 1
    assert "no municipality" in unlinked[0].message.lower()
    assert "75" in unlinked[0].message
    assert not any(n.code == "postal_district_exceeds_cards" for n in reading.notes)


def _write_csv_with_tail(tmp_path: Path, name: str, head: str, row_tail: str) -> Path:
    p = tmp_path / name
    p.write_text(
        _CSV_HEADER_PREFIX
        + head
        + "\n990770042042;99077004204201;77042001;STIMMBEZIRK;400;50;200;45;5;195;"
        + row_tail
        + "\n",
        encoding="utf-8",
    )
    return p


def test_csv_duplicate_code(tmp_path: Path) -> None:
    """L1: duplicate coded column (D1;D1) in CSV header must be refused naming file and code."""
    csv_path = _write_csv_with_tail(tmp_path, "dup_code.csv", "D1;D1", "100;95")
    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(csv_path, key="990770042042", companion=_write_csv_companion(tmp_path))
    msg = str(exc_info.value)
    assert "dup_code.csv" in msg and "D1" in msg


def test_csv_duplicate_code_one_empty(tmp_path: Path) -> None:
    """L1: duplicate coded column in CSV header must be refused even when one column is empty."""
    csv_path = _write_csv_with_tail(tmp_path, "dup_code_empty.csv", "D1;D1", "195;")
    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(csv_path, key="990770042042", companion=_write_csv_companion(tmp_path))
    msg = str(exc_info.value)
    assert "dup_code_empty.csv" in msg and "D1" in msg


def _municipal_table_rows(*, include_summary: bool = False) -> list[list[object]]:
    rows: list[list[object]] = [
        ["Endgültige Ergebnisse der Gemeindewahlen in Testland am 6. Mai 2018"],
        ["", "", "", "", "", "", "", "", "", "", "", "", 1, "ALP", "Partei", 2, "BVP", "Partei"],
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
            "Darunter Briefwähler",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "Stimmen",
            "Mandate Frauen",
            "Mandate Männer",
            "Stimmen",
            "Mandate Frauen",
            "Mandate Männer",
        ],
    ]
    if include_summary:
        rows.append(
            [
                "Testland gesamt",
                "",
                "",
                "",
                "",
                11,
                11,
                300,
                175,
                35,
                2,
                173,
                100,
                3,
                3,
                73,
                2,
                3,
            ]
        )
    rows.append(
        [
            1,
            "7742",
            "Amt Test",
            "99077042",
            "Neuburg",
            11,
            11,
            300,
            175,
            35,
            2,
            173,
            100,
            3,
            3,
            73,
            2,
            3,
        ]
    )
    return rows


def test_negative_turnout_names_file_workbook(tmp_path: Path) -> None:
    """L2: negative turnout in state workbook must name filename and row."""
    rows = _party_wb_rows(["ALP", "BVP", "CVP"])
    rows[4][11] = -2
    p = write_minimal_xlsx(tmp_path / "neg_wb.xlsx", [("S", rows, _BASE_MERGES, None)])
    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(p, state_prefix="990")
    msg = str(exc_info.value)
    assert "neg_wb.xlsx" in msg and "row 5" in msg


def test_negative_turnout_names_file_municipal_table(tmp_path: Path) -> None:
    """L2: negative turnout in municipal table must name filename and row."""
    rows = _municipal_table_rows()
    rows[3][10] = -2
    p = write_minimal_xlsx(tmp_path / "neg_mt.xlsx", [("Daten", rows, None, None)])
    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(p)
    msg = str(exc_info.value)
    assert "neg_mt.xlsx" in msg and "row 4" in msg


def test_negative_turnout_names_file_csv(tmp_path: Path) -> None:
    """L2: negative turnout in portal CSV must name filename and line."""
    p = tmp_path / "neg_csv.csv"
    p.write_text(
        _CSV_HEADER_PREFIX
        + "D1;D2\n990770042042;99077004204201;77042001;STIMMBEZIRK;400;50;200;45;-5;195;100;95\n",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(p, key="990770042042", companion=_write_csv_companion(tmp_path))
    msg = str(exc_info.value)
    assert "neg_csv.csv" in msg and "line 2" in msg


def test_zip_part_case(tmp_path: Path) -> None:
    """L3: XLSX whose worksheet ZIP member differs in case must be refused, not skip XML checks."""
    src = write_minimal_xlsx(
        tmp_path / "formula_ctrl.xlsx",
        [("S", _party_wb_rows(["ALP", "BVP", "CVP"]), _BASE_MERGES, {(5, 15): "1+22"})],
    )
    with pytest.raises(ElectionFileError, match="Formula"):
        read_election_file(src, state_prefix="990")

    mutated = tmp_path / "case.xlsx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(mutated, "w") as zout:
        for name in zin.namelist():
            out_name = (
                name.replace("sheet1.xml", "Sheet1.xml")
                if name.startswith("xl/worksheets")
                else name
            )
            zout.writestr(out_name, zin.read(name))

    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(mutated, state_prefix="990")
    assert "case.xlsx" in str(exc_info.value)


def test_municipal_table_plain_value_gesamt_row_emitted_in_printed_totals(tmp_path: Path) -> None:
    """L5: plain-value '… gesamt' row must be emitted in printed_totals, not skipped as formula."""
    p = write_minimal_xlsx(
        tmp_path / "plain_gesamt.xlsx",
        [("Daten", _municipal_table_rows(include_summary=True), None, None)],
    )
    reading = read_election_file(p)
    assert not any(n.code == "skipped_formula_total" for n in reading.notes)
    assert len(reading.printed_totals) == 2
    summary = next(u for u in reading.printed_totals if u.printed_name == "Testland gesamt")
    assert summary.kind == "total"
    assert summary.number == ""
    assert summary.area_key == "99"
    assert summary.postal_mode == "included"
    assert summary.contests[0].turnout.valid == 173
    assert summary.contests[0].seats is not None
    assert (summary.contests[0].seats.regular, summary.contests[0].seats.awarded) == (11, 11)

    keyed = read_election_file(p, key="99077042")
    assert len(keyed.printed_totals) == 1
    assert keyed.printed_totals[0].area_key == "99077042"
    assert not any(n.code == "skipped_formula_total" for n in keyed.notes)


def test_municipal_table_formula_gesamt_row_skipped_with_note(tmp_path: Path) -> None:
    """L5: formula-bearing '… gesamt' row is skipped with skipped_formula_total."""
    p = write_minimal_xlsx(
        tmp_path / "formula_gesamt.xlsx",
        [("Daten", _municipal_table_rows(include_summary=True), None, {(4, 7): "SUM(H5:H5)"})],
    )
    reading = read_election_file(p)
    assert len(reading.printed_totals) == 1
    assert reading.printed_totals[0].area_key == "99077042"
    skip_notes = [n for n in reading.notes if n.code == "skipped_formula_total"]
    assert len(skip_notes) == 1
    assert "Testland gesamt" in skip_notes[0].message


def test_l4_refuses_shifted_waehler_merge(tmp_path: Path) -> None:
    """L4: shifted 'Wähler/-innen' merge spanning into C must be refused."""
    merges = ["D2:G2", "H2:L2", "N2:P2"]
    p = write_minimal_xlsx(
        tmp_path / "shift_w.xlsx",
        [("S", _party_wb_rows(["ALP", "BVP", "CVP"]), merges, None)],
    )
    with pytest.raises(ElectionFileError, match="shifted"):
        read_election_file(p, state_prefix="990")


def test_l4_refuses_shifted_option_group_merge(tmp_path: Path) -> None:
    """L4: shifted 'Von den gültigen Stimmen' merge spanning into D must be refused."""
    merges = ["D2:G2", "H2:K2", "M2:P2"]
    rows = _party_wb_rows(["ALP", "BVP", "CVP"])
    rows[1][12] = rows[1][13]
    rows[1][13] = ""
    p = write_minimal_xlsx(tmp_path / "shift_opt.xlsx", [("S", rows, merges, None)])
    with pytest.raises(ElectionFileError, match="shifted"):
        read_election_file(p, state_prefix="990")


def test_l4_refuses_code_heading_alignment_mismatch(tmp_path: Path) -> None:
    """L4: code C under 'Gültige' heading must be refused by code-heading check."""
    rows = _party_wb_rows(["ALP", "BVP", "CVP"])
    rows[2][11], rows[2][12] = rows[2][12], rows[2][11]
    p = write_minimal_xlsx(tmp_path / "align_cd.xlsx", [("S", rows, _BASE_MERGES, None)])
    with pytest.raises(ElectionFileError, match="does not align"):
        read_election_file(p, state_prefix="990")


def test_l4_refuses_municipal_table_shifted_option_subheaders(tmp_path: Path) -> None:
    """L4: swapped option sub-headers in municipal table must be refused."""
    rows = _municipal_table_rows()
    rows[2][13], rows[2][14] = rows[2][14], rows[2][13]
    p = write_minimal_xlsx(tmp_path / "mt_shift_sub.xlsx", [("Daten", rows, None, None)])
    with pytest.raises(ElectionFileError, match="option sub-headers"):
        read_election_file(p)


def test_l4_refuses_municipal_table_misaligned_option_top_triple(tmp_path: Path) -> None:
    """L4: malformed option top-header triple in municipal table must be refused."""
    rows = _municipal_table_rows()
    rows[1][14] = "Unbekannt"
    p = write_minimal_xlsx(tmp_path / "mt_bad_top.xlsx", [("Daten", rows, None, None)])
    with pytest.raises(ElectionFileError, match="Misaligned option header triple"):
        read_election_file(p)


def test_l4_refuses_csv_unknown_heading(tmp_path: Path) -> None:
    """L4: unknown CSV column heading must raise UnknownColumnError."""
    p = _write_csv_with_tail(tmp_path, "unk_col.csv", "Mysteriöse Spalte;D1;D2", "0;100;95")
    with pytest.raises(UnknownColumnError, match="Mysteriöse Spalte"):
        read_election_file(p, key="990770042042", companion=_write_csv_companion(tmp_path))


def test_l4_refuses_csv_duplicate_structural_heading(tmp_path: Path) -> None:
    """L4: duplicate structural heading in CSV header must be refused."""
    p = _write_csv_with_tail(
        tmp_path, "dup_struct.csv", "Wahlberechtigte gesamt (A);D1;D2", "400;100;95"
    )
    with pytest.raises(ElectionFileError, match="Duplicate column"):
        read_election_file(p, key="990770042042", companion=_write_csv_companion(tmp_path))


def test_l4_refuses_csv_row_width_mismatch(tmp_path: Path) -> None:
    """L4: CSV data row shorter than its header must be refused naming file and line."""
    p = _write_csv_with_tail(tmp_path, "short_row.csv", "D1;D2", "100")
    with pytest.raises(ElectionFileError) as exc_info:
        read_election_file(p, key="990770042042", companion=_write_csv_companion(tmp_path))
    msg = str(exc_info.value)
    assert "short_row.csv" in msg and "line 2" in msg
