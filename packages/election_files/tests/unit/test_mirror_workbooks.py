"""Unit tests for mirrored workbook forms (headerless, CP850, uncoded 2013, summary tables).

Every fixture uses small invented tables for Neuburg am See (99077042) and
Altdorf (99077099) — no real archive file or municipality is copied here.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from election_files import ElectionFileError, read_election_file
from election_files._county_summary_table import (
    SummaryHeaderOverride,
    read_municipality_summary_table,
)
from election_files.excel_io import read_workbook_sheets
from election_files.headerless import HeaderlessColumn, HeaderlessLayout, repair_text_encoding
from election_files.state_workbook_postal import _is_ignorable_row

pytestmark = pytest.mark.unit

TARGET_ARS = "990770042042"
TARGET_AGS = "99077042"


def _write_xlsx(
    path: Path,
    rows: list[list[Any]],
    *,
    sheet_name: str = "Tabelle1",
    merges: list[str] | None = None,
) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = sheet_name
    for row in rows:
        ws.append(row)
    for rng in merges or ():
        ws.merge_cells(rng)
    wb.save(path)
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _headerless_columns() -> tuple[HeaderlessColumn, ...]:
    return (
        HeaderlessColumn("statistical_key", "EF1", "Statistische Kennziffer"),
        HeaderlessColumn("municipality_name", "EF2", "Gemeindename"),
        HeaderlessColumn("unit_name", "EF3", "Wahlbezirksname"),
        HeaderlessColumn("entitled_without_card", "A1", "Wahlberechtigte ohne Sperrvermerk"),
        HeaderlessColumn("entitled_with_card", "A2", "Wahlberechtigte mit Sperrvermerk"),
        HeaderlessColumn("entitled", "A", "Wahlberechtigte insgesamt"),
        HeaderlessColumn("voters_without_card", "B1", "Wähler ohne Wahlschein"),
        HeaderlessColumn("voters_postal", "B2b", "Briefwähler"),
        HeaderlessColumn("voters", "B", "Wähler insgesamt"),
        HeaderlessColumn("single_invalid", "C", "Ungültige Stimmen"),
        HeaderlessColumn("single_valid", "D", "Gültige Stimmen"),
        HeaderlessColumn("single_option", "D1", "ALP"),
        HeaderlessColumn("single_option", "D2", "BLP"),
    )


def test_headerless_expected_totals_verified_and_cp850_decoded(tmp_path: Path) -> None:
    """Headerless layout verifies every expected total and decodes CP850-in-CP1252 names."""
    # CP850 bytes for "Gasthof Nüchel" (0x81), "Dörpskrug" (0x94), "Gaststätte" (0x84)
    # decoded mistakenly as CP1252 -> '\x81', '\u201d', '\u201e'.
    bad_nuechel = "Gasthof N\x81chel"
    bad_doerpskrug = "D\u201drpskrug"
    bad_undecodable = "Kulturhaus \u2603"
    rows: list[list[Any]] = [
        ["77042001", "Neuburg", bad_nuechel, 180, 20, 200, 120, 18, 138, 2, 136, 80, 56],
        ["77042002", "Neuburg", bad_doerpskrug, 150, 15, 165, 100, 12, 112, 1, 111, 61, 50],
        ["77099001", "Altdorf", bad_undecodable, 100, 10, 110, 70, 9, 79, 0, 79, 40, 39],
    ]
    assert _is_ignorable_row(("\x1a", "", "")) is True
    path = _write_xlsx(tmp_path / "headerless_1996.xlsx", rows)
    digest = _sha256(path)
    layout = HeaderlessLayout(
        sha256=digest,
        description_document="Test_Infodat.doc",
        description_page=3,
        election_kind="state",
        mixed_kreisfreie=False,
        election_date=date(1996, 3, 24),
        year=1996,
        result_status="final",
        state_prefix="990",
        note="Verified against table 1.2.",
        columns=_headerless_columns(),
        text_encoding_repair="cp850_from_cp1252",
        expected_totals={"A": 475, "B": 329, "C": 3, "D": 326, "D1": 181, "D2": 145},
    )

    reading = read_election_file(path, key=None, extra_headerless_layouts={digest: layout})
    assert len(reading.units) == 3
    by_num = {(u.area_key, u.number): u for u in reading.units}
    assert by_num[("99077042", "001")].printed_name == "Gasthof Nüchel"
    assert by_num[("99077042", "002")].printed_name == "Dörpskrug"
    assert by_num[("99077099", "001")].printed_name is None
    assert all(u.postal_mode == "included" for u in reading.units)
    assert any(n.code == "headerless_layout" for n in reading.notes)


def test_headerless_refuses_when_one_expected_party_total_mismatches(tmp_path: Path) -> None:
    """If any party sum disagrees with expected_totals, reading fails loudly."""
    rows: list[list[Any]] = [
        ["77042001", "Neuburg", "Saal 1", 180, 20, 200, 120, 18, 138, 2, 136, 80, 56],
        ["77099001", "Altdorf", "Saal 2", 100, 10, 110, 70, 9, 79, 0, 79, 40, 39],
    ]
    path = _write_xlsx(tmp_path / "headerless_bad_sum.xlsx", rows)
    digest = _sha256(path)
    layout = HeaderlessLayout(
        sha256=digest,
        description_document="Test_Infodat.doc",
        description_page=3,
        election_kind="state",
        mixed_kreisfreie=False,
        election_date=date(1996, 3, 24),
        year=1996,
        result_status="final",
        state_prefix="990",
        note=None,
        columns=_headerless_columns(),
        expected_totals={"A": 310, "D1": 120, "D2": 999},
    )

    with pytest.raises(ElectionFileError, match=r"D2.*BLP.*summed 95.*expected 999"):
        read_election_file(path, key=TARGET_ARS, extra_headerless_layouts={digest: layout})


def test_repair_text_encoding_decodes_cp850_and_omits_undecodable() -> None:
    """CP850 mojibake restores German umlauts; non-CP1252 characters return None."""
    assert repair_text_encoding("Gastst\u201ette N\x81chel", "cp850_from_cp1252") == (
        "Gaststätte Nüchel"
    )
    assert repair_text_encoding("Bad \u2603 Hall", "cp850_from_cp1252") is None
    assert repair_text_encoding("Plain", None) == "Plain"


def test_headed_workbook_with_uncoded_option_columns_after_d(tmp_path: Path) -> None:
    """County district workbook with letter codes A..D and uncoded party columns reads cleanly."""
    rows: list[list[Any]] = [
        [
            "Stat. Kennziffer",
            "Kreisname",
            "Gemeindename",
            "Name bzw. Bezeichnung des Wahlbezirks",
            "Gemeindegrößenklasse nach § 8 GKWG",
            "Wahlberechtigte ohne Sperrvermerk",
            "Wahlberechtigte mit Sperrvermerk",
            "Wahlberechtigte insgesamt",
            "Wähler ohne Wahlschein",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
            "BLP",
            "Wählergruppen",
        ],
        ["", "", "", "", "", "A1", "A2", "A", "B1", "B2b", "B", "C", "D", "", "", ""],
        [
            "77042001",
            "Seeland",
            "Neuburg",
            "Schule Nord",
            5,
            220,
            30,
            250,
            120,
            25,
            145,
            3,
            142,
            70,
            52,
            20,
        ],
        [
            "77042002",
            "Seeland",
            "Neuburg",
            "Schule Süd",
            5,
            180,
            20,
            200,
            95,
            18,
            113,
            1,
            112,
            50,
            42,
            20,
        ],
    ]
    path = _write_xlsx(tmp_path / "county_2013_form.xlsx", rows, sheet_name="Exportdatei")
    reading = read_election_file(path, key=TARGET_ARS, state_prefix="990")
    assert reading.election.kind is None
    assert all(u.election_kind is None for u in reading.units)
    assert any(n.code == "election_kind_unstated" for n in reading.notes)
    assert len(reading.units) == 2
    assert all(u.postal_mode == "included" for u in reading.units)
    assert [(o.printed_name, o.kind) for o in reading.contests[0].options] == [
        ("ALP", "list"),
        ("BLP", "list"),
        ("Wählergruppen", "group"),
    ]


def _summary_rows() -> list[list[Any]]:
    return [
        [
            "Gemeinde",
            None,
            "Wahlberechtigte",
            "Wählerinnen/Wähler",
            None,
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "Von den gültigen Stimmen entfallen auf",
            None,
            None,
            None,
            None,
        ],
        [
            "Nr.",
            "Name",
            "insgesamt",
            "insgesamt",
            "darunter Briefwahl",
            None,
            None,
            "Nr.",
            "ALP",
            "BLP",
            "Wählergruppen",
            "Andere",
        ],
        [
            "77 042",
            "Neuburg am See",
            "1000",
            "650",
            "80",
            "10",
            "640",
            "77 042",
            "300",
            "-",
            "240",
            "100",
        ],
        ["77 099", "Altdorf", 500, 320, 40, "–", 320, "77 099", 180, 140, "—", "_"],
    ]


def test_county_summary_table_dashes_text_numbers_keys_and_groups(tmp_path: Path) -> None:
    """Grouped municipality summary table reads dashes as None, text ints, KK GGG keys, groups."""
    path = _write_xlsx(
        tmp_path / "summary_1994.xlsx",
        _summary_rows(),
        merges=["A1:B1", "D1:E1", "H1:L1"],
    )
    # Reading all rows keeps BLP (non-null in Altdorf) and proves dashes are omitted (not 0).
    reading_all = read_election_file(path, key=None, state_prefix="990")
    by_ags = {u.area_key: u for u in reading_all.printed_totals}
    assert [(v.option_position, v.votes) for v in by_ags[TARGET_AGS].contests[0].votes] == [
        (1, 300),
        (3, 240),
        (4, 100),
    ]
    assert [(v.option_position, v.votes) for v in by_ags["99077099"].contests[0].votes] == [
        (1, 180),
        (2, 140),
    ]
    assert by_ags["99077099"].contests[0].turnout.invalid is None
    assert [(o.printed_name, o.kind) for o in reading_all.contests[0].options] == [
        ("ALP", "list"),
        ("BLP", "list"),
        ("Wählergruppen", "group"),
        ("Andere", "group"),
    ]

    # Keyed read drops all-None option columns (BLP) with an empty_option_column note.
    reading = read_election_file(path, key=TARGET_ARS, state_prefix="990")
    assert reading.units == ()
    assert len(reading.printed_totals) == 1
    unit = reading.printed_totals[0]
    assert unit.area_key == TARGET_AGS
    assert unit.kind == "total"
    assert unit.postal_mode == "included"
    t = unit.contests[0].turnout
    assert (t.entitled, t.voters, t.voters_postal, t.invalid, t.valid) == (1000, 650, 80, 10, 640)
    assert [v.votes for v in unit.contests[0].votes] == [300, 240, 100]
    assert any(n.code == "empty_option_column" for n in reading.notes)

    # Key lookup does not match by name alone when the key does not exist.
    miss = read_election_file(path, key="990770011011", state_prefix="990")
    assert miss.printed_totals == ()
    assert any(n.code == "key_not_found" for n in miss.notes)


def test_county_summary_table_refuses_mismatched_repeated_key(tmp_path: Path) -> None:
    """If the second page's repeated Nr. column disagrees with column 0, reading fails."""
    rows = _summary_rows()
    rows[2][7] = "77 099"
    path = _write_xlsx(
        tmp_path / "summary_bad_repeat_key.xlsx",
        rows,
        merges=["A1:B1", "D1:E1", "H1:L1"],
    )
    with pytest.raises(ElectionFileError, match="Municipality key mismatch"):
        read_election_file(path, key=TARGET_ARS, state_prefix="990")


def test_county_summary_table_header_override_renames_and_refuses_mismatch(tmp_path: Path) -> None:
    """SHA-256-pinned header override fixes swapped columns and refuses unexpected headings."""
    path = _write_xlsx(
        tmp_path / "summary_1998.xlsx",
        _summary_rows(),
        merges=["A1:B1", "D1:E1", "H1:L1"],
    )
    digest = _sha256(path)
    sheets = read_workbook_sheets(path)

    good_override = SummaryHeaderOverride(
        sha256=digest,
        description_document="Printed report p. 67",
        election_kind="district_council",
        mixed_kreisfreie=True,
        election_date=date(1998, 3, 22),
        year=1998,
        result_status="final",
        note="Swapped ALP/BLP columns restored from printed report.",
        column_renames={8: ("ALP", "BLP"), 9: ("BLP", "ALP")},
    )
    reading = read_municipality_summary_table(
        path,
        sheets,
        key=None,
        state_prefix="990",
        extra_overrides={digest: good_override},
    )
    assert [o.printed_name for o in reading.contests[0].options[:2]] == ["BLP", "ALP"]
    assert any(n.code == "source_remark" and "printed report" in n.message for n in reading.notes)

    bad_override = SummaryHeaderOverride(
        sha256=digest,
        description_document="Printed report p. 67",
        election_kind="district_council",
        mixed_kreisfreie=True,
        election_date=date(1998, 3, 22),
        year=1998,
        result_status="final",
        note="Wrong expected heading.",
        column_renames={8: ("WRONG", "BLP")},
    )
    with pytest.raises(ElectionFileError, match="Header override mismatch"):
        read_municipality_summary_table(
            path,
            sheets,
            key=TARGET_ARS,
            state_prefix="990",
            extra_overrides={digest: bad_override},
        )


def test_county_summary_table_refuses_malformed_int_missing_prefix_duplicate_heading_and_notes_unstated_postal(
    tmp_path: Path,
) -> None:
    """Finding 5: malformed int ('36?'), missing prefix, duplicate heading, and unstated postal."""
    # 1. Malformed integer ('36?') is refused, never silently turned into None.
    rows_bad_int = _summary_rows()
    rows_bad_int[2][8] = "36?"
    p_bad_int = _write_xlsx(
        tmp_path / "summary_bad_int.xlsx",
        rows_bad_int,
        merges=["A1:B1", "D1:E1", "H1:L1"],
    )
    with pytest.raises(ElectionFileError, match="Malformed integer"):
        read_election_file(p_bad_int, key=TARGET_ARS, state_prefix="990")

    # 2. 5-digit municipality key without state_prefix is refused.
    p_no_prefix = _write_xlsx(
        tmp_path / "summary_no_prefix.xlsx",
        _summary_rows(),
        merges=["A1:B1", "D1:E1", "H1:L1"],
    )
    with pytest.raises(ElectionFileError, match="state_prefix"):
        read_election_file(p_no_prefix, key=TARGET_ARS, state_prefix=None)

    # 3. Duplicate option heading is refused.
    rows_dup = _summary_rows()
    rows_dup[1][9] = "ALP"
    p_dup = _write_xlsx(
        tmp_path / "summary_dup_heading.xlsx",
        rows_dup,
        merges=["A1:B1", "D1:E1", "H1:L1"],
    )
    with pytest.raises(ElectionFileError, match="Duplicate option heading"):
        read_election_file(p_dup, key=TARGET_ARS, state_prefix="990")

    # 4. Omitting 'darunter Briefwahl' leaves postal_mode=None with a postal_mode_unstated note.
    rows_no_postal = [
        [
            "Gemeinde",
            None,
            "Wahlberechtigte",
            "Wählerinnen/Wähler",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "Von den gültigen Stimmen entfallen auf",
            None,
        ],
        ["Nr.", "Name", "insgesamt", "insgesamt", None, None, "ALP", "BLP"],
        ["77 042", "Neuburg am See", 1000, 650, 10, 640, 400, 240],
    ]
    p_no_postal = _write_xlsx(
        tmp_path / "summary_no_postal.xlsx",
        rows_no_postal,
        merges=["A1:B1", "G1:H1"],
    )
    reading = read_election_file(p_no_postal, key=TARGET_ARS, state_prefix="990")
    assert reading.printed_totals[0].postal_mode is None
    assert any(n.code == "postal_mode_unstated" for n in reading.notes)


def test_headerless_spec_refuses_unknown_expected_totals_code() -> None:
    """Finding 5: unknown code in expected_totals fails loudly rather than silently disabling proof."""
    from election_files.state_workbook_spec import spec_from_headerless

    layout = HeaderlessLayout(
        sha256="a" * 64,
        description_document="Test spec",
        description_page=1,
        election_kind="state",
        mixed_kreisfreie=False,
        election_date=date(1996, 3, 24),
        year=1996,
        result_status="final",
        state_prefix="990",
        note=None,
        columns=(
            HeaderlessColumn("statistical_key", "K", "Key"),
            HeaderlessColumn("entitled", "A", "Wahlberechtigte"),
            HeaderlessColumn("voters", "B", "Wähler"),
            HeaderlessColumn("single_valid", "D", "Gültige"),
            HeaderlessColumn("single_option", "D1", "ALP"),
        ),
        expected_totals={"ZZZ": 100},
    )
    with pytest.raises(ElectionFileError, match="ZZZ"):
        spec_from_headerless(layout, filename="invented.xlsx")


def test_1994_summary_override_restores_waehler_gruppen_as_group(tmp_path: Path) -> None:
    """Finding 6: summary_header_overrides.json restores 1994's WAELERGRUPPEN typo to WAEHLER-GRUPPEN as group."""
    from election_files._county_summary_table import _load_summary_overrides

    overrides = _load_summary_overrides()
    sha94 = "28358d30944daf882d55a713ebe7eafd0c11de12b787bb66a4106caa9f46f00d"
    assert sha94 in overrides
    assert overrides[sha94].election_date == date(1994, 3, 20)
    assert overrides[sha94].year == 1994
    assert overrides[sha94].column_renames[21] == ("WAELERGRUPPEN", "WAEHLER-GRUPPEN")

    # Verify 'WAEHLER-GRUPPEN' is classified as a residual 'group' option.
    rows = _summary_rows()
    rows[1][10] = "WAEHLER-GRUPPEN"
    p = _write_xlsx(
        tmp_path / "summary_1994_hyphen.xlsx",
        rows,
        merges=["A1:B1", "D1:E1", "H1:L1"],
    )
    reading = read_election_file(p, key=TARGET_ARS, state_prefix="990")
    wg = next(o for o in reading.contests[0].options if o.printed_name == "WAEHLER-GRUPPEN")
    assert wg.kind == "group"
