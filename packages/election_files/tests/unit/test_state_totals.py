"""Unit tests for ``total_state_workbook`` and ``total_wahlen_sh_csv``.

All fixtures are invented small tables (states 91 and 92, counties 11/12/21/22);
no real municipality, state, year, or archive file is copied here.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from election_files import (
    AreaTotals,
    ElectionFileError,
    area_totals_from_json,
    area_totals_to_json,
    total_state_workbook,
    total_wahlen_sh_csv,
)
from election_files.headerless import HeaderlessColumn, HeaderlessLayout

pytestmark = pytest.mark.unit


def _write_xlsx(path: Path, rows: list[list[Any]], *, sheet_name: str = "Tabelle1") -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = sheet_name
    for row in rows:
        ws.append(row)
    wb.save(path)
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _basis_map(totals: AreaTotals, contest_kind: str) -> dict[str, Any]:
    ct = next(c for c in totals.totals if c.contest_kind == contest_kind)
    return {b.basis: b for b in ct.bases}


def _make_companion(path: Path, *, scope_title: str = "Landtagswahl 2022") -> Path:
    rows: list[list[Any]] = [
        [scope_title, "", "", "", ""],
        ["ALP", "BLP", "Einzelbewerber:in", "ALP", "BLP"],
        ["D1", "D2", "D3", "F1", "F2"],
    ]
    return _write_xlsx(path, rows, sheet_name="Feldbezeichnungen")


_WB_HEADERS: list[list[Any]] = [
    ["Landtagswahl am 14.05.2020 - Endgültiges Ergebnis"],
    [
        "Landesschlüssel",
        "Statistische Kennziffer",
        "Gemeindename",
        "Wahlberechtigte insgesamt",
        "Wahlberechtigte mit Sperrvermerk",
        "Wähler insgesamt",
        "Briefwähler",
        "Ungültige Erststimmen",
        "Gültige Erststimmen",
        "ALP Erststimmen",
        "BLP Erststimmen",
        "Ungültige Zweitstimmen",
        "Gültige Zweitstimmen",
        "ALP Zweitstimmen",
        "BLP Zweitstimmen",
    ],
    ["", "", "", "A", "A2", "B", "B2b", "C", "D", "D1", "D2", "E", "F", "F1", "F2"],
]


def test_total_state_workbook_two_states_prefix_and_clean_basis_split(tmp_path: Path) -> None:
    """Two-state workbook sums whole file and per-state prefix with clean ballot_box/postal split."""
    rows: list[list[Any]] = [
        *_WB_HEADERS,
        # State 91, county 11 (separate ballot box + own postal row)
        ["910", "11001001", "Nordstadt", 200, 50, 100, 0, 2, 98, 60, 38, 1, 99, 55, 44],
        ["910", "11001901", "Nordstadt Briefwahl", 0, 0, 45, 45, 1, 44, 24, 20, 0, 45, 25, 20],
        # State 91, county 12 (separate ballot box + own postal row)
        ["910", "12002001", "Osthausen", 300, 60, 160, 0, 3, 157, 80, 77, 2, 158, 90, 68],
        ["910", "12002901", "Osthausen Briefwahl", 0, 0, 55, 55, 0, 55, 30, 25, 1, 54, 29, 25],
        # State 92, county 21 & 22
        ["920", "21001001", "Westdorf", 150, 30, 90, 0, 1, 89, 40, 49, 1, 89, 42, 47],
        ["920", "21001901", "Westdorf Briefwahl", 0, 0, 25, 25, 0, 25, 10, 15, 0, 25, 11, 14],
        ["920", "22002001", "Südfeld", 100, 20, 60, 0, 0, 60, 25, 35, 0, 60, 28, 32],
        ["920", "22002901", "Südfeld Briefwahl", 0, 0, 15, 15, 0, 15, 7, 8, 0, 15, 8, 7],
    ]
    wb_path = _write_xlsx(tmp_path / "two_states.xlsx", rows)

    whole = total_state_workbook(wb_path)
    assert area_totals_from_json(area_totals_to_json(whole)) == whole
    assert whole.area_key_prefix is None
    sec = _basis_map(whole, "second_vote")
    assert sec["all"].districts == 8
    assert sec["ballot_box"].districts == 4
    assert sec["postal"].districts == 4
    assert sec["all"].entitled == 750
    assert sec["ballot_box"].entitled == 750
    assert sec["postal"].entitled == 0
    assert sec["all"].voters == 550
    assert sec["ballot_box"].voters == 410
    assert sec["postal"].voters == 140
    assert sec["all"].invalid == 5
    assert sec["all"].valid == 545
    assert [v.votes for v in sec["all"].votes] == [288, 257]
    assert [v.votes for v in sec["ballot_box"].votes] == [215, 191]
    assert [v.votes for v in sec["postal"].votes] == [73, 66]

    # Filter to state 91 via prefix
    st91 = total_state_workbook(wb_path, area_key_prefix="91")
    assert st91.area_key_prefix == "91"
    s91 = _basis_map(st91, "second_vote")
    assert s91["all"].districts == 4
    assert s91["all"].entitled == 500
    assert s91["ballot_box"].voters == 260
    assert s91["postal"].voters == 100
    assert s91["all"].voters == 360
    assert [v.votes for v in s91["all"].votes] == [199, 157]

    # Unmatched prefix returns zero districts + key_not_found note
    none_matched = total_state_workbook(wb_path, area_key_prefix="99")
    assert any(n.code == "key_not_found" for n in none_matched.notes)
    assert _basis_map(none_matched, "second_vote")["all"].districts == 0


def test_total_state_workbook_basis_split_omitted_for_included_and_mixed(tmp_path: Path) -> None:
    """Postal-included and mixed workbooks omit ballot_box/postal with clear diagnostic notes."""
    # Case A: postal included inside polling districts (no postal rows)
    rows_inc: list[list[Any]] = [
        *_WB_HEADERS,
        ["910", "11001001", "Nordstadt", 200, 40, 140, 35, 1, 139, 70, 69, 2, 138, 68, 70],
        ["910", "12002001", "Osthausen", 300, 50, 210, 45, 2, 208, 100, 108, 1, 209, 99, 110],
    ]
    inc = total_state_workbook(_write_xlsx(tmp_path / "included.xlsx", rows_inc))
    assert any(n.code == "postal_included_in_ballot_boxes" for n in inc.notes)
    sec_inc = _basis_map(inc, "second_vote")
    assert sec_inc["all"].districts == 2
    assert sec_inc["all"].voters == 350
    assert sec_inc["ballot_box"].districts == 0
    assert sec_inc["ballot_box"].voters is None
    assert sec_inc["postal"].districts == 0
    assert sec_inc["postal"].voters is None

    # Case B: mixed (county 11 includes postal in ballot box, county 12 splits postal)
    rows_mix: list[list[Any]] = [
        *_WB_HEADERS,
        ["910", "11001001", "Nordstadt", 200, 40, 140, 35, 1, 139, 70, 69, 2, 138, 68, 70],
        ["910", "12002001", "Osthausen", 300, 50, 160, 0, 1, 159, 80, 79, 1, 159, 81, 78],
        ["910", "12002901", "Osthausen BW", 0, 0, 50, 50, 0, 50, 25, 25, 0, 50, 24, 26],
    ]
    mix = total_state_workbook(_write_xlsx(tmp_path / "mixed.xlsx", rows_mix))
    assert any(n.code == "mixed_postal_basis" for n in mix.notes)
    sec_mix = _basis_map(mix, "second_vote")
    assert sec_mix["all"].districts == 3
    assert sec_mix["all"].voters == 350
    assert sec_mix["ballot_box"].districts == 0
    assert sec_mix["postal"].districts == 0


def test_total_state_workbook_missing_cells_and_sum_checks(tmp_path: Path) -> None:
    """Missing cells become null (never 0), verified blanks become 0, mismatches raise."""
    # Missing entitled on one row + missing option cell (< valid) on another
    rows_miss: list[list[Any]] = [
        *_WB_HEADERS,
        ["910", "11001001", "Nordstadt", None, 40, 100, 20, 0, 100, 60, 40, 0, 100, 55, None],
        ["910", "12002001", "Osthausen", 300, 50, 150, 30, 0, 150, 90, 60, 0, 150, 80, 70],
    ]
    miss = total_state_workbook(_write_xlsx(tmp_path / "missing.xlsx", rows_miss))
    assert area_totals_from_json(area_totals_to_json(miss)) == miss
    sec_all = _basis_map(miss, "second_vote")["all"]
    assert sec_all.entitled is None
    assert sec_all.voters == 250
    assert [v.votes for v in sec_all.votes] == [135, None]
    codes = {n.code for n in miss.notes}
    assert "missing_turnout_figure" in codes
    assert "missing_option_votes" in codes

    # Blank option cell when remaining options already sum to valid -> verified zero
    rows_vzero: list[list[Any]] = [
        *_WB_HEADERS,
        ["910", "11001001", "Nordstadt", 200, 40, 100, 20, 0, 100, 100, None, 0, 100, 100, None],
        ["910", "12002001", "Osthausen", 300, 50, 150, 30, 0, 150, 90, 60, 0, 150, 80, 70],
    ]
    vz = total_state_workbook(_write_xlsx(tmp_path / "vzero.xlsx", rows_vzero))
    assert [v.votes for v in _basis_map(vz, "second_vote")["all"].votes] == [180, 70]
    assert any(n.code == "empty_option_cell_verified_zero" for n in vz.notes)

    # Complete row option sum != valid raises ElectionFileError
    rows_bad: list[list[Any]] = [
        *_WB_HEADERS,
        ["910", "11001001", "Nordstadt", 200, 40, 100, 20, 0, 100, 60, 40, 0, 100, 55, 44],
        ["910", "12002001", "Osthausen", 300, 50, 150, 30, 0, 150, 90, 60, 0, 150, 80, 70],
    ]
    with pytest.raises(ElectionFileError, match="Option votes sum"):
        total_state_workbook(_write_xlsx(tmp_path / "bad_sum.xlsx", rows_bad))


def test_total_state_workbook_sub_state_coverage_and_headerless_expected_totals(
    tmp_path: Path,
) -> None:
    """Single-county and single-municipality files omit totals; headerless checks expected_totals."""
    # Single county (only county 11, two municipalities)
    rows_county: list[list[Any]] = [
        *_WB_HEADERS,
        ["910", "11001001", "Nordstadt", 200, 40, 120, 20, 0, 120, 60, 60, 0, 120, 62, 58],
        ["910", "11002001", "Nachbardorf", 150, 30, 90, 15, 0, 90, 50, 40, 0, 90, 48, 42],
    ]
    county_tot = total_state_workbook(_write_xlsx(tmp_path / "one_county.xlsx", rows_county))
    assert county_tot.totals == ()
    assert any(n.code == "sub_state_coverage_only" for n in county_tot.notes)

    # Single municipality
    rows_muni: list[list[Any]] = [
        *_WB_HEADERS,
        ["910", "11001001", "Nordstadt 1", 200, 40, 120, 20, 0, 120, 60, 60, 0, 120, 62, 58],
        ["910", "11001002", "Nordstadt 2", 180, 35, 110, 18, 0, 110, 55, 55, 0, 110, 53, 57],
    ]
    muni_tot = total_state_workbook(_write_xlsx(tmp_path / "one_muni.xlsx", rows_muni))
    assert muni_tot.totals == ()
    assert any(
        n.code == "sub_state_coverage_only" and "municipality" in n.message for n in muni_tot.notes
    )

    # Headerless layout checks expected_totals (printed total against parts)
    hl_rows: list[list[Any]] = [
        ["11001001", "Nordstadt", "Saal 1", 200, 30, 120, 20, 2, 118, 68, 50],
        ["12002001", "Osthausen", "Saal 2", 150, 25, 100, 15, 1, 99, 54, 45],
    ]
    hl_path = _write_xlsx(tmp_path / "hl.xlsx", hl_rows)
    digest = _sha256(hl_path)
    cols = (
        HeaderlessColumn("statistical_key", "EF1", "Key"),
        HeaderlessColumn("municipality_name", "EF2", "Gemeinde"),
        HeaderlessColumn("unit_name", "EF3", "Bezirk"),
        HeaderlessColumn("entitled", "A", "Wahlberechtigte"),
        HeaderlessColumn("entitled_with_card", "A2", "Mit Wahlschein"),
        HeaderlessColumn("voters", "B", "Wähler"),
        HeaderlessColumn("voters_postal", "B2b", "Briefwähler"),
        HeaderlessColumn("single_invalid", "C", "Ungültige"),
        HeaderlessColumn("single_valid", "D", "Gültige"),
        HeaderlessColumn("single_option", "D1", "ALP"),
        HeaderlessColumn("single_option", "D2", "BLP"),
    )
    ok_layout = HeaderlessLayout(
        sha256=digest,
        description_document="Test_Report.pdf",
        description_page=7,
        election_kind="state",
        mixed_kreisfreie=False,
        election_date=date(1996, 3, 24),
        year=1996,
        result_status="final",
        state_prefix="910",
        note="Test",
        columns=cols,
        expected_totals={"A": 350, "B": 220, "C": 3, "D": 217, "D1": 122, "D2": 95},
    )
    ok_tot = total_state_workbook(hl_path, extra_headerless_layouts={digest: ok_layout})
    assert _basis_map(ok_tot, "single")["all"].valid == 217

    bad_layout = HeaderlessLayout(
        sha256=digest,
        description_document="Test_Report.pdf",
        description_page=7,
        election_kind="state",
        mixed_kreisfreie=False,
        election_date=date(1996, 3, 24),
        year=1996,
        result_status="final",
        state_prefix="910",
        note="Test",
        columns=cols,
        expected_totals={"A": 350, "B": 220, "C": 3, "D": 217, "D1": 123, "D2": 95},
    )
    with pytest.raises(ElectionFileError, match="total mismatch"):
        total_state_workbook(hl_path, extra_headerless_layouts={digest: bad_layout})


def test_total_wahlen_sh_csv_two_states_prefix_missing_cell_and_one_county(
    tmp_path: Path,
) -> None:
    """Coded CSV sums two states, filters by prefix, keeps missing cells null, rejects one county."""
    comp = _make_companion(tmp_path / "comp.xlsx")
    header = (
        "Gemeinde/Amt Nr.;Wahlbezirk Nr.;Wahlbezirksart;Gemeinde;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
        "Waehlende gesamt (B);Briefwaehlende (B2b);"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;D3;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2"
    )

    csv_two = "\n".join(
        [
            header,
            # State 91, county 11 & 12 (separate ballot box + own postal)
            "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;40;110;0;1;109;60;45;4;2;108;58;50",
            "910110001001;11001901;BRIEFWAHLBEZIRK;Nordstadt;0;0;35;35;0;35;20;15;0;0;35;19;16",
            "910120002002;12002001;STIMMBEZIRK;Osthausen;250;50;130;0;2;128;70;58;;1;129;69;60",
            "910120002002;12002901;BRIEFWAHLBEZIRK;Osthausen;0;0;45;45;0;45;25;20;0;0;45;24;21",
            # State 92, county 21 & 22
            "920210001001;21001001;STIMMBEZIRK;Westdorf;180;30;100;0;0;100;40;60;0;0;100;45;55",
            "920210001001;21001901;BRIEFWAHLBEZIRK;Westdorf;0;0;25;25;0;25;10;15;0;0;25;12;13",
            "920220002002;22002001;STIMMBEZIRK;Suedfeld;120;20;70;0;1;69;30;39;0;0;70;32;38",
            "920220002002;22002901;BRIEFWAHLBEZIRK;Suedfeld;0;0;15;15;0;15;7;8;0;0;15;7;8",
        ]
    )
    p_two = tmp_path / "two_states.csv"
    p_two.write_text(csv_two, encoding="utf-8")

    whole = total_wahlen_sh_csv(p_two, companion=comp)
    assert area_totals_from_json(area_totals_to_json(whole)) == whole
    sec = _basis_map(whole, "second_vote")
    assert sec["all"].districts == 8
    assert sec["ballot_box"].districts == 4
    assert sec["postal"].districts == 4
    assert sec["all"].entitled == 750
    assert sec["all"].voters == 530
    assert sec["ballot_box"].voters == 410
    assert sec["postal"].voters == 120
    assert [v.votes for v in sec["all"].votes] == [266, 261]

    # Prefix filter ("91")
    st91 = total_wahlen_sh_csv(p_two, companion=comp, area_key_prefix="91")
    s91 = _basis_map(st91, "second_vote")
    assert s91["all"].entitled == 450
    assert s91["all"].voters == 320
    assert [v.votes for v in s91["all"].votes] == [170, 147]
    # D3 blank cell on Ost 1 was verified zero because 70+58 == 128
    f91 = _basis_map(st91, "first_vote")
    assert [v.votes for v in f91["all"].votes] == [175, 138, 4]
    assert any(n.code == "empty_option_cell_verified_zero" for n in st91.notes)

    # Missing cell in CSV -> null (never 0)
    csv_miss = "\n".join(
        [
            header,
            "910110001001;11001001;STIMMBEZIRK;Nordstadt;;40;110;20;0;110;60;50;0;0;110;58;",
            "910120002002;12002001;STIMMBEZIRK;Osthausen;250;50;130;30;0;130;70;60;0;0;130;69;61",
        ]
    )
    p_miss = tmp_path / "missing.csv"
    p_miss.write_text(csv_miss, encoding="utf-8")
    t_miss = total_wahlen_sh_csv(p_miss, companion=comp)
    s_miss = _basis_map(t_miss, "second_vote")["all"]
    assert s_miss.entitled is None
    assert [v.votes for v in s_miss.votes] == [127, None]
    assert {n.code for n in t_miss.notes} >= {"missing_turnout_figure", "missing_option_votes"}

    # One-county CSV gives no totals with sub_state_coverage_only
    csv_county = "\n".join(
        [
            header,
            "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;40;110;20;0;110;60;50;0;0;110;58;52",
            "910110002002;11002001;STIMMBEZIRK;Norddorf;150;30;90;15;0;90;50;40;0;0;90;48;42",
        ]
    )
    p_county = tmp_path / "one_county.csv"
    p_county.write_text(csv_county, encoding="utf-8")
    t_county = total_wahlen_sh_csv(p_county, companion=comp)
    assert t_county.totals == ()
    assert any(n.code == "sub_state_coverage_only" for n in t_county.notes)


def test_state_workbook_and_csv_postal_basis_county_companion_and_unmapped_votes(
    tmp_path: Path,
) -> None:
    """Guard unsplit/included/mixed postal bases, county-scoped companion, and unmapped codes."""
    # 1. state_workbook without voters_postal column and without postal rows -> unsplit_postal_basis
    wb_no_b2b: list[list[Any]] = [
        ["Landtagswahl am 14.05.2020 - Endgültiges Ergebnis"],
        [
            "Landesschlüssel",
            "Statistische Kennziffer",
            "Gemeindename",
            "Wahlberechtigte insgesamt",
            "Wahlberechtigte mit Sperrvermerk",
            "Wähler insgesamt",
            "Ungültige Erststimmen",
            "Gültige Erststimmen",
            "ALP Erststimmen",
            "BLP Erststimmen",
            "Ungültige Zweitstimmen",
            "Gültige Zweitstimmen",
            "ALP Zweitstimmen",
            "BLP Zweitstimmen",
        ],
        ["", "", "", "A", "A2", "B", "C", "D", "D1", "D2", "E", "F", "F1", "F2"],
        ["910", "11001001", "Nordstadt", 200, 40, 120, 0, 120, 72, 48, 0, 120, 70, 50],
        ["910", "12002001", "Osthausen", 250, 50, 140, 0, 140, 82, 58, 0, 140, 80, 60],
    ]
    t_wb_unsplit = total_state_workbook(_write_xlsx(tmp_path / "wb_unsplit.xlsx", wb_no_b2b))
    bm_wb = _basis_map(t_wb_unsplit, "second_vote")
    assert bm_wb["all"].districts == 2
    assert bm_wb["ballot_box"].districts == 0 and bm_wb["ballot_box"].voters is None
    assert bm_wb["postal"].districts == 0 and bm_wb["postal"].voters is None
    assert any(n.code == "unsplit_postal_basis" for n in t_wb_unsplit.notes)

    comp = _make_companion(tmp_path / "comp_guard.xlsx")
    hdr_b2b = (
        "Gemeinde/Amt Nr.;Wahlbezirk Nr.;Wahlbezirksart;Gemeinde;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
        "Waehlende gesamt (B);Briefwaehlende (B2b);"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2"
    )
    # 2. CSV with postal included in ballot-box rows (no postal rows)
    p_incl = tmp_path / "csv_included.csv"
    p_incl.write_text(
        "\n".join(
            [
                hdr_b2b,
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;40;120;20;0;120;70;50;0;120;68;52",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;250;50;140;30;0;140;80;60;0;140;78;62",
            ]
        ),
        encoding="utf-8",
    )
    t_incl = total_wahlen_sh_csv(p_incl, companion=comp)
    bm_incl = _basis_map(t_incl, "second_vote")
    assert bm_incl["all"].districts == 2
    assert bm_incl["ballot_box"].districts == 0 and bm_incl["postal"].districts == 0
    assert any(n.code == "postal_included_in_ballot_boxes" for n in t_incl.notes)

    # 3. CSV with mixed postal basis (included ballot-box row + separate postal row)
    p_mixed = tmp_path / "csv_mixed.csv"
    p_mixed.write_text(
        "\n".join(
            [
                hdr_b2b,
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;40;120;20;0;120;70;50;0;120;68;52",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;250;50;110;0;0;110;60;50;0;110;58;52",
                "910120002002;12002901;BRIEFWAHLBEZIRK;Osthausen;0;0;30;30;0;30;18;12;0;30;17;13",
            ]
        ),
        encoding="utf-8",
    )
    t_mixed = total_wahlen_sh_csv(p_mixed, companion=comp)
    bm_mixed = _basis_map(t_mixed, "second_vote")
    assert bm_mixed["all"].districts == 3
    assert bm_mixed["ballot_box"].districts == 0 and bm_mixed["postal"].districts == 0
    assert any(n.code == "mixed_postal_basis" for n in t_mixed.notes)

    # 4. CSV without voters_postal column and without postal rows -> unsplit_postal_basis
    hdr_no_b2b = (
        "Gemeinde/Amt Nr.;Wahlbezirk Nr.;Wahlbezirksart;Gemeinde;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
        "Waehlende gesamt (B);"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2"
    )
    p_unsplit = tmp_path / "csv_unsplit.csv"
    p_unsplit.write_text(
        "\n".join(
            [
                hdr_no_b2b,
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;40;120;0;120;70;50;0;120;68;52",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;250;50;140;0;140;80;60;0;140;78;62",
            ]
        ),
        encoding="utf-8",
    )
    t_unsplit = total_wahlen_sh_csv(p_unsplit, companion=comp)
    bm_unsplit = _basis_map(t_unsplit, "second_vote")
    assert bm_unsplit["all"].districts == 2
    assert bm_unsplit["ballot_box"].districts == 0 and bm_unsplit["postal"].districts == 0
    assert any(n.code == "unsplit_postal_basis" for n in t_unsplit.notes)

    # 5. Two-county CSV paired with a county-scoped companion -> omits totals
    county_comp = _write_xlsx(
        tmp_path / "county_comp.xlsx",
        [
            [
                "Kreis",
                "Regionalschlüssel",
                "Feld",
                "Wahlvorschlag Kurzbezeichnung",
                "Wahlvorschlag Langbezeichnung",
            ],
            ["Nordkreis", "91011", "D1", "ALP", "Alpha Partei"],
            ["", "", "D2", "BLP", "Beta Partei"],
            ["Ostkreis", "91012", "D1", "ALP", "Alpha Partei"],
            ["", "", "D2", "BLP", "Beta Partei"],
        ],
        sheet_name="Kreise",
    )
    p_two_c = tmp_path / "csv_county_comp.csv"
    p_two_c.write_text(
        "\n".join(
            [
                (
                    "Gemeinde;Wahlbezirk Nr.;Wahlbezirksart;"
                    "Wahlberechtigte gesamt (A);Wahlberechtigte mit Wahlschein (A2);"
                    "Waehlende gesamt (B);Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2"
                ),
                "910110001001;11001001;STIMMBEZIRK;200;40;120;0;120;70;50",
                "910120002002;12002001;STIMMBEZIRK;250;50;140;0;140;80;60",
            ]
        ),
        encoding="utf-8",
    )
    t_cc = total_wahlen_sh_csv(p_two_c, companion=county_comp)
    assert t_cc.totals == ()
    assert any(n.code == "sub_state_coverage_only" and "county" in n.message for n in t_cc.notes)

    # 6. CSV with positive votes in an unmapped code column -> raises ElectionFileError
    p_unmapped = tmp_path / "csv_unmapped.csv"
    p_unmapped.write_text(
        "\n".join(
            [
                hdr_b2b.replace(";D1;D2;", ";D1;D2;D9;"),
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;40;120;0;0;120;65;50;5;0;120;68;52",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;250;50;140;0;0;140;80;60;0;0;140;78;62",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"has 5 votes.*no name in companion"):
        total_wahlen_sh_csv(p_unmapped, companion=comp)


def test_state_totals_check_entitled_and_voters_against_printed_parts(tmp_path: Path) -> None:
    """Printed entitled and voters totals are checked against parts; postal zero-parts pass."""
    wb_parts_headers: list[list[Any]] = [
        ["Landtagswahl am 14.05.2020 - Endgültiges Ergebnis"],
        [
            "Landesschlüssel",
            "Statistische Kennziffer",
            "Gemeindename",
            "Ohne Wahlschein",
            "Mit Wahlschein",
            "Nach § 25",
            "Wahlberechtigte insgesamt",
            "Ohne Wahlschein Wähler",
            "Mit Wahlschein Urne",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Erststimmen",
            "Gültige Erststimmen",
            "ALP Erststimmen",
            "BLP Erststimmen",
        ],
        ["", "", "", "A1", "A2", "A3", "A", "B1", "B2a", "B2b", "B", "C", "D", "D1", "D2"],
    ]

    # 1. Workbook: entitled (2000) != A1 (160) + A2 (40) + A3 (0) -> raises
    wb_bad_a = _write_xlsx(
        tmp_path / "wb_bad_a.xlsx",
        [
            *wb_parts_headers,
            ["910", "11001001", "Nordstadt", 160, 40, 0, 2000, 100, 2, 18, 120, 0, 120, 70, 50],
            ["910", "12002001", "Osthausen", 160, 40, 0, 200, 100, 2, 18, 120, 0, 120, 70, 50],
        ],
    )
    with pytest.raises(
        ElectionFileError, match="Entitled parts sum to 200, printed entitled is 2000"
    ):
        total_state_workbook(wb_bad_a)

    # 2. Workbook: voters (150) != B1 (100) + B2a (2) + B2b (18) -> raises
    wb_bad_b = _write_xlsx(
        tmp_path / "wb_bad_b.xlsx",
        [
            *wb_parts_headers,
            ["910", "11001001", "Nordstadt", 160, 40, 0, 200, 100, 2, 18, 150, 0, 150, 80, 70],
            ["910", "12002001", "Osthausen", 160, 40, 0, 200, 100, 2, 18, 120, 0, 120, 70, 50],
        ],
    )
    with pytest.raises(ElectionFileError, match="Voter parts sum to 120, printed voters is 150"):
        total_state_workbook(wb_bad_b)

    # 3. Workbook: postal row with zero voter parts passes while ballot-box rows match parts
    wb_postal_zero = _write_xlsx(
        tmp_path / "wb_postal_zero.xlsx",
        [
            *wb_parts_headers,
            ["910", "11001001", "Nordstadt", 160, 40, 0, 200, 98, 2, 0, 100, 0, 100, 60, 40],
            ["910", "11901001", "Nordstadt BW", 0, 0, 0, 0, 0, 0, 0, 35, 0, 35, 20, 15],
            ["910", "12002001", "Osthausen", 160, 40, 0, 200, 98, 2, 0, 100, 0, 100, 55, 45],
            ["910", "12901001", "Osthausen BW", 0, 0, 0, 0, 0, 0, 0, 30, 0, 30, 15, 15],
        ],
    )
    tot_wb = total_state_workbook(wb_postal_zero)
    assert _basis_map(tot_wb, "single")["all"].voters == 265

    # 4. Coded CSV: bad A, bad B, and postal row with all-zero parts (2022 pattern)
    comp = _make_companion(tmp_path / "comp_parts.xlsx")
    hdr_parts = (
        "Gemeinde/Amt Nr.;Wahlbezirk Nr.;Wahlbezirksart;Gemeinde;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);"
        "Urnenwaehlende laut Stimmabgabevermerk im Waehlerverzeichnis (B1);"
        "Urnenwaehlende mit Wahlschein (B2a);Briefwaehlende (B2b);"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2"
    )
    p_csv_bad_a = tmp_path / "csv_bad_a.csv"
    p_csv_bad_a.write_text(
        "\n".join(
            [
                hdr_parts,
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;2000;160;40;0;100;98;2;0;0;100;60;40;0;100;58;42",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;200;160;40;0;100;98;2;0;0;100;60;40;0;100;58;42",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(
        ElectionFileError, match="Entitled parts sum to 200, printed entitled is 2000"
    ):
        total_wahlen_sh_csv(p_csv_bad_a, companion=comp)

    p_csv_bad_b = tmp_path / "csv_bad_b.csv"
    p_csv_bad_b.write_text(
        "\n".join(
            [
                hdr_parts,
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;160;40;0;130;98;2;0;0;130;70;60;0;130;68;62",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;200;160;40;0;100;98;2;0;0;100;60;40;0;100;58;42",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match="Voter parts sum to 100, printed voters is 130"):
        total_wahlen_sh_csv(p_csv_bad_b, companion=comp)

    p_csv_postal_zero = tmp_path / "csv_postal_zero.csv"
    p_csv_postal_zero.write_text(
        "\n".join(
            [
                hdr_parts,
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;160;40;0;100;98;2;0;0;100;60;40;0;100;58;42",
                "910110001001;11001901;BRIEFWAHLBEZIRK;Nordstadt;0;0;0;0;35;0;0;0;0;35;20;15;0;35;19;16",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;200;160;40;0;100;98;2;0;0;100;55;45;0;100;54;46",
                "910120002002;12002901;BRIEFWAHLBEZIRK;Osthausen;0;0;0;0;30;0;0;0;0;30;15;15;0;30;14;16",
            ]
        ),
        encoding="utf-8",
    )
    tot_csv = total_wahlen_sh_csv(p_csv_postal_zero, companion=comp)
    assert _basis_map(tot_csv, "second_vote")["all"].voters == 265
