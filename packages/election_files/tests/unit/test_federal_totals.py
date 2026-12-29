"""Unit tests for ``election_files.total_federal_zip`` and ``AreaTotals`` codec."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from election_files import (
    AreaTotals,
    ElectionFileError,
    area_totals_from_json,
    area_totals_to_json,
    total_federal_zip,
)

pytestmark = pytest.mark.unit


def _write_zip(path: Path, members: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, text in members.items():
            zf.writestr(name, text.encode("utf-8"))
    return path


_BTW_HEADER = (
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
    "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
    "Wählende (B);Wählende mit Wahlschein (B1);"
    "Ungültige - Erststimmen;Gültige - Erststimmen;Partei A - Erststimmen;Partei B - Erststimmen;"
    "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;Partei A - Zweitstimmen;Partei B - Zweitstimmen"
)


def _basis_map(totals: AreaTotals, contest_kind: str) -> dict[str, object]:
    ct = next(c for c in totals.totals if c.contest_kind == contest_kind)
    return {b.basis: b for b in ct.bases}


def test_total_federal_zip_all_bases_bezirksart_and_prefix_filter(tmp_path: Path) -> None:
    """Whole-file and prefix totals honour Bezirksart 0/6/8 -> ballot_box, 5 -> postal, all = bb + postal."""
    csv_text = "\n".join(
        [
            "Bundestagswahl 2025",
            _BTW_HEADER,
            # State 91: ordinary ballot box (0), special ballot box (6), postal (5)
            "1;91;0;01;0001;001;001;0;300;240;60;0;180;4;2;178;100;78;1;179;110;69",
            "1;91;0;01;0001;001;002;6;100;90;10;0;70;10;0;70;40;30;1;69;39;30",
            "1;91;0;01;0001;001;901;5;0;0;0;0;60;60;1;59;30;29;0;60;35;25",
            # State 92: ordinary ballot box (0), unassigned-voters district with votes (8), postal (5)
            "2;92;0;01;0001;001;001;0;200;160;40;0;120;2;0;120;50;70;2;118;48;70",
            "2;92;0;01;0001;001;009;8;50;40;10;0;30;3;1;29;10;19;0;30;12;18",
            "2;92;0;01;0001;001;901;5;0;0;0;0;40;40;0;40;15;25;1;39;14;25",
        ]
    )
    zp = _write_zip(tmp_path / "btw25_wbz.zip", {"btw25_wbz_ergebnisse.csv": csv_text})

    whole = total_federal_zip(zp)
    assert area_totals_from_json(area_totals_to_json(whole)) == whole
    assert whole.area_key_prefix is None
    assert {c.kind for c in whole.contests} == {"first_vote", "second_vote"}

    # Check second_vote across all three bases
    sec_ct = next(c for c in whole.totals if c.contest_kind == "second_vote")
    by_b = {b.basis: b for b in sec_ct.bases}
    assert by_b["ballot_box"].districts == 4  # kinds 0, 6, 0, 8
    assert by_b["postal"].districts == 2  # kind 5
    assert by_b["all"].districts == 6
    assert by_b["ballot_box"].entitled == 650
    assert by_b["postal"].entitled == 0
    assert by_b["all"].entitled == 650
    assert by_b["ballot_box"].voters == 400
    assert by_b["ballot_box"].voters_with_card == 19
    assert by_b["postal"].voters == 100
    assert by_b["all"].voters == 500
    assert by_b["ballot_box"].invalid == 4
    assert by_b["postal"].invalid == 1
    assert by_b["all"].invalid == 5
    assert by_b["ballot_box"].valid == 396
    assert by_b["postal"].valid == 99
    assert by_b["all"].valid == 495
    assert [v.votes for v in by_b["ballot_box"].votes] == [209, 187]
    assert [v.votes for v in by_b["postal"].votes] == [49, 50]
    assert [v.votes for v in by_b["all"].votes] == [258, 237]

    # First vote is totalled too
    first_ct = next(c for c in whole.totals if c.contest_kind == "first_vote")
    f_all = next(b for b in first_ct.bases if b.basis == "all")
    assert f_all.invalid == 4
    assert f_all.valid == 496
    assert [v.votes for v in f_all.votes] == [245, 251]

    # Prefix filter ("91") sums state 91 only
    st91 = total_federal_zip(zp, area_key_prefix="91")
    assert st91.area_key_prefix == "91"
    st_sec = next(c for c in st91.totals if c.contest_kind == "second_vote")
    st_all = next(b for b in st_sec.bases if b.basis == "all")
    assert st_all.districts == 3
    assert st_all.entitled == 400
    assert st_all.voters == 310
    assert st_all.invalid == 2
    assert st_all.valid == 308
    assert [v.votes for v in st_all.votes] == [184, 124]


def test_total_federal_zip_verified_zero_vs_missing_option_and_turnout(tmp_path: Path) -> None:
    """Blank option cell with sum==valid is verified zero; truly missing cells make totals null."""
    # Case 1: empty cell where remaining options add up to valid -> verified 0 + note
    csv_zero = "\n".join(
        [
            "Bundestagswahl 2025",
            _BTW_HEADER,
            "1;91;0;01;0001;001;001;0;200;160;40;0;100;2;0;100;100;;0;100;100;",
            "1;91;0;01;0001;001;901;5;0;0;0;0;50;50;0;50;30;20;0;50;30;20",
        ]
    )
    zp_zero = _write_zip(tmp_path / "zero.zip", {"btw25_wbz_ergebnisse.csv": csv_zero})
    t_zero = total_federal_zip(zp_zero)
    sec_all = next(
        b
        for c in t_zero.totals
        if c.contest_kind == "second_vote"
        for b in c.bases
        if b.basis == "all"
    )
    assert [v.votes for v in sec_all.votes] == [130, 20]
    assert any(n.code == "empty_option_cell_verified_zero" for n in t_zero.notes)

    # Case 2: empty option cell where present options < valid -> that option becomes None + note
    csv_miss_opt = "\n".join(
        [
            "Bundestagswahl 2025",
            _BTW_HEADER,
            "1;91;0;01;0001;001;001;0;200;160;40;0;100;2;0;100;60;;0;100;60;",
            "1;91;0;01;0001;001;901;5;0;0;0;0;50;50;0;50;30;20;0;50;30;20",
        ]
    )
    zp_miss_opt = _write_zip(tmp_path / "miss_opt.zip", {"btw25_wbz_ergebnisse.csv": csv_miss_opt})
    t_miss_opt = total_federal_zip(zp_miss_opt)
    sec_all_m = next(
        b
        for c in t_miss_opt.totals
        if c.contest_kind == "second_vote"
        for b in c.bases
        if b.basis == "all"
    )
    assert [v.votes for v in sec_all_m.votes] == [90, None]
    assert any(n.code == "missing_option_votes" for n in t_miss_opt.notes)

    # Case 3: blank entitled on one ballot-box row -> entitled is None (never smaller!) + note
    csv_miss_turnout = "\n".join(
        [
            "Bundestagswahl 2025",
            _BTW_HEADER,
            "1;91;0;01;0001;001;001;0;;160;40;0;100;2;0;100;60;40;0;100;60;40",
            "1;91;0;01;0001;001;002;0;150;120;30;0;80;1;0;80;40;40;0;80;40;40",
        ]
    )
    zp_miss_t = _write_zip(tmp_path / "miss_t.zip", {"btw25_wbz_ergebnisse.csv": csv_miss_turnout})
    t_miss_t = total_federal_zip(zp_miss_t)
    assert area_totals_from_json(area_totals_to_json(t_miss_t)) == t_miss_t
    sec_bb_t = next(
        b
        for c in t_miss_t.totals
        if c.contest_kind == "second_vote"
        for b in c.bases
        if b.basis == "ballot_box"
    )
    assert sec_bb_t.entitled is None
    assert sec_bb_t.voters == 180
    assert any(n.code == "missing_turnout_figure" for n in t_miss_t.notes)


def test_total_federal_zip_rejects_option_sum_mismatch(tmp_path: Path) -> None:
    """A row whose complete option votes do not equal valid fails before use."""
    csv_bad = "\n".join(
        [
            "Bundestagswahl 2025",
            _BTW_HEADER,
            "1;91;0;01;0001;001;001;0;200;160;40;0;100;2;0;100;60;40;0;100;60;39",
        ]
    )
    zp_bad = _write_zip(tmp_path / "bad.zip", {"btw25_wbz_ergebnisse.csv": csv_bad})
    with pytest.raises(ElectionFileError, match="Option votes sum"):
        total_federal_zip(zp_bad)


def test_total_federal_zip_accumulates_all_independently_and_rejects_drift(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``all`` is accumulated independently of ``ballot_box`` and ``postal`` and checked."""
    from election_files import federal_totals as ft_mod
    from election_files._federal_totals_acc import ContestBucketAcc, make_bucket

    csv_text = "\n".join(
        [
            "Bundestagswahl 2025",
            _BTW_HEADER,
            "1;91;0;01;0001;001;001;0;200;160;40;0;100;2;0;100;60;40;0;100;60;40",
            "1;91;0;01;0001;001;901;5;0;0;0;0;50;50;0;50;30;20;0;50;30;20",
        ]
    )
    zp = _write_zip(tmp_path / "drift.zip", {"btw25_wbz_ergebnisse.csv": csv_text})

    created: list[ContestBucketAcc] = []

    def _spy_make_bucket(
        *,
        has_entitled_with_card: bool,
        has_voters_with_card: bool,
        has_invalid: bool,
        option_count: int,
    ) -> ContestBucketAcc:
        bucket = make_bucket(
            has_entitled_with_card=has_entitled_with_card,
            has_voters_with_card=has_voters_with_card,
            has_invalid=has_invalid,
            option_count=option_count,
        )
        created.append(bucket)
        return bucket

    monkeypatch.setattr(ft_mod, "make_bucket", _spy_make_bucket)
    total_federal_zip(zp)
    # Two contests (first_vote, second_vote) x 3 independent accumulators (all, ballot_box, postal)
    assert len(created) == 6

    # Corrupting the first bucket (all_accs[0]) must trigger check_all_equals_parts
    created.clear()

    def _drift_make_bucket(
        *,
        has_entitled_with_card: bool,
        has_voters_with_card: bool,
        has_invalid: bool,
        option_count: int,
    ) -> ContestBucketAcc:
        bucket = _spy_make_bucket(
            has_entitled_with_card=has_entitled_with_card,
            has_voters_with_card=has_voters_with_card,
            has_invalid=has_invalid,
            option_count=option_count,
        )
        if len(created) == 1:
            bucket.valid.total += 1
        return bucket

    monkeypatch.setattr(ft_mod, "make_bucket", _drift_make_bucket)
    with pytest.raises(ElectionFileError, match="does not equal"):
        total_federal_zip(zp)


def test_total_federal_zip_compensating_row_misprints_emit_notes_and_keep_exact_total(
    tmp_path: Path,
) -> None:
    """Paired +1/-1 row misprints whose aggregate matches valid emit notes without aborting."""
    csv_text = "\n".join(
        [
            "Bundestagswahl 1980",
            _BTW_HEADER,
            # Row 1 second_vote: 61 + 40 = 101 vs valid 100 (+1)
            "1;91;0;01;0001;001;001;0;200;160;40;0;100;2;0;100;60;40;0;100;61;40",
            # Row 2 second_vote: 29 + 20 = 49 vs valid 50 (-1); aggregate = 150 == valid 150
            "1;91;0;01;0001;001;901;5;0;0;0;0;50;50;0;50;30;20;0;50;29;20",
        ]
    )
    zp = _write_zip(tmp_path / "comp.zip", {"btw80_wbz.csv": csv_text})
    totals = total_federal_zip(zp)
    sec_all = next(
        b
        for c in totals.totals
        if c.contest_kind == "second_vote"
        for b in c.bases
        if b.basis == "all"
    )
    assert sec_all.valid == 150
    assert [v.votes for v in sec_all.votes] == [90, 60]
    mm = [n for n in totals.notes if n.code == "votes_sum_mismatch"]
    assert len(mm) == 2


def test_total_federal_zip_rejects_large_offsetting_ballot_box_and_postal_misprints(
    tmp_path: Path,
) -> None:
    """Finding 5: +5000 on ballot_box and -5000 on postal cancel in all, yet must fail."""
    csv_text = "\n".join(
        [
            "Bundestagswahl 1980",
            _BTW_HEADER,
            # Ballot box: 11000 + 4000 = 15000 vs valid 10000 (+5000)
            "1;91;0;01;0001;001;001;0;20000;16000;4000;0;10000;0;0;10000;6000;4000;0;10000;11000;4000",
            # Postal: 3000 + 2000 = 5000 vs valid 10000 (-5000); all sums to 20000 == valid 20000
            "1;91;0;01;0001;001;901;5;0;0;0;0;10000;10000;0;10000;6000;4000;0;10000;3000;2000",
        ]
    )
    zp = _write_zip(tmp_path / "offset_big.zip", {"btw80_wbz.csv": csv_text})
    with pytest.raises(ElectionFileError, match="Option votes sum"):
        total_federal_zip(zp)


def test_total_federal_zip_rejects_complete_row_mismatch_even_when_other_option_is_null(
    tmp_path: Path,
) -> None:
    """Finding 5: a non-cancelling complete-row mismatch still fails even if another row has a blank cell."""
    csv_text = "\n".join(
        [
            "Bundestagswahl 1980",
            _BTW_HEADER,
            # Row 1: complete row with +1 mismatch (61 + 40 = 101 != 100)
            "1;91;0;01;0001;001;001;0;200;160;40;0;100;2;0;100;60;40;0;100;61;40",
            # Row 2: blank option cell whose present votes (20) < valid (50) -> option 2 becomes None
            "1;91;0;01;0001;001;002;0;100;80;20;0;50;0;0;50;30;20;0;50;20;",
        ]
    )
    zp = _write_zip(tmp_path / "null_opt_mismatch.zip", {"btw80_wbz.csv": csv_text})
    with pytest.raises(ElectionFileError, match="Option votes sum"):
        total_federal_zip(zp)


def test_total_federal_zip_omits_impure_muni_level_ballot_box_split(tmp_path: Path) -> None:
    """When municipality-level Erststimmen mix postal-included rows, only 'all' is emitted."""
    first_hdr = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Gemeinde;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültige;Gültige;Partei A;Partei B"
    )
    second_hdr = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültige;Gültige;Partei A;Partei B"
    )
    # Municipality 001 reports postal included in Bezirksart 0 for first_vote (postal=0),
    # while second_vote separates ballot_box (100) and postal (50).
    first_csv = "\n".join(
        [
            "Bundestagswahl 1998 (Erststimmen nach Gemeinden)",
            first_hdr,
            "1;91;0;01;001;0;200;150;0;150;90;60",
        ]
    )
    second_csv = "\n".join(
        [
            "Bundestagswahl 1998 (Zweitstimmen)",
            second_hdr,
            "1;91;0;01;001;001;0;200;100;0;100;60;40",
            "1;91;0;01;001;901;5;0;50;0;50;30;20",
        ]
    )
    zp = _write_zip(
        tmp_path / "btw98_mixed.zip",
        {
            "BTW98_Erststimmen_Gemeinden.csv": first_csv,
            "BTW98_Zweitstimmen_Wahlbezirke.csv": second_csv,
        },
    )
    totals = total_federal_zip(zp)
    first_ct = next(c for c in totals.totals if c.contest_kind == "first_vote")
    second_ct = next(c for c in totals.totals if c.contest_kind == "second_vote")
    assert [b.basis for b in first_ct.bases if b.districts > 0] == ["all"]
    assert first_ct.bases[0].voters == 150
    assert [b.basis for b in second_ct.bases if b.districts > 0] == ["all", "ballot_box", "postal"]
    assert any(n.code == "municipality_level_mixed_postal" for n in totals.notes)


def test_total_federal_zip_records_ballots_voters_mismatch_without_changing_figures(
    tmp_path: Path,
) -> None:
    """Finding 1: rows where invalid + valid != voters emit ballots_voters_mismatch notes."""
    csv_text = "\n".join(
        [
            "Bundestagswahl 1980",
            _BTW_HEADER,
            # Row 1: voters=170, invalid=5, valid=95 (5 + 95 = 100, -70 short of voters)
            "1;91;0;01;0001;001;001;0;200;160;40;0;170;2;5;95;55;40;5;95;55;40",
            # Row 2: voters=60, invalid=2, valid=48 (2 + 48 = 50, -10 short of voters)
            "1;91;0;01;0001;001;901;5;0;0;0;0;60;60;2;48;28;20;2;48;28;20",
        ]
    )
    zp = _write_zip(tmp_path / "ballots_short.zip", {"btw80_wbz.csv": csv_text})
    totals = total_federal_zip(zp)
    sec_all = next(
        b
        for c in totals.totals
        if c.contest_kind == "second_vote"
        for b in c.bases
        if b.basis == "all"
    )
    assert sec_all.voters == 230
    assert sec_all.invalid == 7
    assert sec_all.valid == 143
    mm = [n for n in totals.notes if n.code == "ballots_voters_mismatch"]
    assert len(mm) == 4  # 2 rows * 2 contests
    assert any("-70" in n.message and "line 3" in (n.source_ref or "") for n in mm)
    assert any("-10" in n.message and "line 4" in (n.source_ref or "") for n in mm)


def test_total_federal_zip_rejects_per_basis_drift_above_bound_with_unit_row_errors(
    tmp_path: Path,
) -> None:
    """Finding 6: two +1 ballot-box rows and two -1 postal rows cancel in all, caught by per-basis bound."""
    csv_text = "\n".join(
        [
            "Bundestagswahl 1980",
            _BTW_HEADER,
            # Two ballot-box rows, each +1 (within per-row bound 1, but ballot_box total drift = +2)
            "1;91;0;01;0001;001;001;0;200;160;40;0;100;0;0;100;60;40;0;100;61;40",
            "1;91;0;01;0001;001;002;0;200;160;40;0;100;0;0;100;60;40;0;100;61;40",
            # Two postal rows, each -1 (postal total drift = -2; all total drift = 0)
            "1;91;0;01;0001;001;901;5;0;0;0;0;50;50;0;50;30;20;0;50;29;20",
            "1;91;0;01;0001;001;902;5;0;0;0;0;50;50;0;50;30;20;0;50;29;20",
        ]
    )
    zp = _write_zip(tmp_path / "basis_drift.zip", {"btw80_wbz.csv": csv_text})
    with pytest.raises(ElectionFileError, match=r"ballot_box.*differs from printed valid by \+2"):
        total_federal_zip(zp)
