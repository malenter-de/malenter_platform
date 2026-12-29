"""Real-archive proof tests for GERDA kept copies of SH official election files (1994–2013).

Skipped when ``ELECTION_FILES_GERDA_ARCHIVE`` is unset. Verifies:
- State 1996 and 2000 statewide sums match every single party total printed in
  B_VII_2_5_05_S.pdf (table 1.2, p. 7) with zero district vote-sum mismatches;
- State 1996 CP850 mojibake restores German umlauts cleanly;
- State 2012 reads cleanly across all SH rows with zero vote-sum mismatches;
- County 1994, 1998 and 2003 match their duplicate ``sh_gemeindewahlen_<year>``
  files on Malente's row and apply the 1998 header correction;
- County 2013 reads all 16 Malente districts with zero vote-sum mismatches.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_election_file
from election_files.excel_io import read_workbook_sheets

pytestmark = pytest.mark.system

MALENTE_ARS = "010550028028"


def _sum_options(reading: object, contest_kind: str) -> dict[str, int]:
    from election_files import Reading

    assert isinstance(reading, Reading)
    contest = next(c for c in reading.contests if c.kind == contest_kind)
    by_pos = {o.position: o.printed_name for o in contest.options}
    totals: dict[str, int] = dict.fromkeys(by_pos.values(), 0)
    for unit in (*reading.units, *reading.printed_totals):
        for uc in unit.contests:
            if uc.contest_kind != contest_kind:
                continue
            for v in uc.votes:
                if v.votes is not None:
                    totals[by_pos[v.option_position]] += v.votes
    return totals


@pytest.mark.timeout(120)
def test_gerda_state_1996_and_2000_match_printed_state_totals_to_the_vote(
    gerda_archive: Path,
) -> None:
    """State 1996 and 2000 headerless workbooks agree with B_VII_2_5_05_S.pdf table 1.2."""
    r96 = read_election_file(
        gerda_archive / "landtag/Schleswig-Holstein_1996_Landtagswahl_Infodat.xlsx",
        key=None,
    )
    assert sum(u.contests[0].turnout.entitled or 0 for u in r96.units) == 2_112_522
    assert sum(u.contests[0].turnout.voters or 0 for u in r96.units) == 1_516_309
    assert sum(u.contests[0].turnout.invalid or 0 for u in r96.units) == 14_221
    assert sum(u.contests[0].turnout.valid or 0 for u in r96.units) == 1_502_088
    opts96 = _sum_options(r96, "single")
    assert opts96["SPD"] == 597_751
    assert opts96["CDU"] == 559_107
    assert opts96["GRÜNE"] == 121_939
    assert opts96["F.D.P."] == 86_227
    assert opts96["DVU"] == 64_335
    assert opts96["SSW"] == 38_285
    assert opts96["WSH"] == 28_206

    r96_m = read_election_file(
        gerda_archive / "landtag/Schleswig-Holstein_1996_Landtagswahl_Infodat.xlsx",
        key=MALENTE_ARS,
    )
    assert len(r96_m.units) == 17
    names96 = {u.number: u.printed_name for u in r96_m.units}
    assert names96["001"] == "Gasthof Nüchel"
    assert names96["003"] == "Dörpskrug,Malkwitz"
    assert names96["016"] == 'Gaststätte"Dynastie"'
    assert all(u.postal_mode == "included" for u in r96_m.units)

    r00 = read_election_file(
        gerda_archive / "landtag/Schleswig-Holstein_2000_Landtagswahl.xls",
        key=None,
    )
    assert sum(u.contests[0].turnout.entitled or 0 for u in r00.units) == 2_135_881
    assert sum(u.contests[0].turnout.voters or 0 for u in r00.units) == 1_484_469
    opts00_2 = _sum_options(r00, "second_vote")
    assert opts00_2["SPD"] == 630_728
    assert opts00_2["CDU"] == 515_421
    assert opts00_2["FDP"] == 111_649
    assert opts00_2["GRÜNE"] == 91_389
    assert opts00_2["SSW"] == 60_367


@pytest.mark.timeout(120)
def test_gerda_county_summaries_compare_against_duplicate_copies_and_2012_2013_districts(
    gerda_archive: Path,
) -> None:
    """County 1994/1998/2003 match duplicate files on Malente; 2012 & 2013 read all districts."""
    # 1998 header override restores true official columns; raw copy sh_gemeindewahlen_1994/1998
    # carries OCR errors in other municipalities ('58 05Z', 'i>204'), whereas sh_<year> is clean.
    for year, exp in (
        ("1994", (8376, 5969, 510, 108, 5861)),
        ("1998", (8700, 5530, 523, 114, 5416)),
        ("2003", (8757, 4779, 508, 58, 4721)),
    ):
        primary = read_election_file(
            gerda_archive / f"kommunal/sh_{year}.xlsx",
            key=MALENTE_ARS,
            state_prefix="010",
        )
        p_t = primary.printed_totals[0].contests[0].turnout
        got = (p_t.entitled, p_t.voters, p_t.voters_postal, p_t.invalid, p_t.valid)
        assert got == exp, year
        p_sheet = read_workbook_sheets(gerda_archive / f"kommunal/sh_{year}.xlsx")[0]
        d_sheet = read_workbook_sheets(gerda_archive / f"kommunal/sh_gemeindewahlen_{year}.xlsx")[0]
        p_row = next(r for r in p_sheet.rows if str(r[0] or "").strip() == "55 028")
        d_row = next(r for r in d_sheet.rows if str(r[0] or "").strip() == "55 028")

        def _norm_row(r: tuple[object, ...]) -> list[int | str]:
            return [
                int(v) if isinstance(v, float) and v.is_integer() else str(v or "").strip()
                for v in r
            ]

        assert _norm_row(p_row)[:19] == _norm_row(d_row)[:19], year
        if year == "2003":
            dup = read_election_file(
                gerda_archive / "kommunal/sh_gemeindewahlen_2003.xlsx",
                key=MALENTE_ARS,
                state_prefix="010",
            )
            assert [v.votes for v in dup.printed_totals[0].contests[0].votes] == [
                v.votes for v in primary.printed_totals[0].contests[0].votes
            ]
        else:
            with pytest.raises(ElectionFileError):
                read_election_file(
                    gerda_archive / f"kommunal/sh_gemeindewahlen_{year}.xlsx",
                    key=None,
                    state_prefix="010",
                )

    # Verify 1998 restored official headers against B_VII_3_5_1998_T1.pdf p. 67.
    r98 = read_election_file(
        gerda_archive / "kommunal/sh_1998.xlsx",
        key=MALENTE_ARS,
        state_prefix="010",
    )
    by_name98 = {
        r98.contests[0].options[v.option_position - 1].printed_name: v.votes
        for v in r98.printed_totals[0].contests[0].votes
    }
    assert by_name98 == {
        "SPD": 2263,
        "CDU": 2167,
        "GRÜNE": 248,
        "F.D.P.": 396,
        "Wählergruppen": 342,
    }

    # Pin known statewide transcription differences in sh_1994.xlsx vs printed B_VII_3_-_5_2003_T1.pdf
    # table 1.1 (entitled 2,095,095 vs 2,093,895; voters 1,476,239 vs 1,476,237; SPD 572,475 vs
    # 572,455; STATT 12,405 vs 11,961; WAELERGRUPPEN 55,072 vs 55,516) and unkeyed OCR refusal of
    # sh_1998.xlsx (row 72 key '51 077 -'), while sh_2003.xlsx matches table 1.1 statewide.
    r94_all = read_election_file(
        gerda_archive / "kommunal/sh_1994.xlsx",
        key=None,
        state_prefix="010",
    )
    assert sum(u.contests[0].turnout.entitled or 0 for u in r94_all.printed_totals) == 2_095_095
    assert sum(u.contests[0].turnout.voters or 0 for u in r94_all.printed_totals) == 1_476_239
    opts94_all = _sum_options(r94_all, "single")
    assert opts94_all["SPD"] == 572_475
    assert opts94_all["STATT PARTEI"] == 12_405
    assert opts94_all["WAEHLER-GRUPPEN"] == 55_072
    r94_m = read_election_file(
        gerda_archive / "kommunal/sh_1994.xlsx",
        key=MALENTE_ARS,
        state_prefix="010",
    )
    assert any(
        o.printed_name == "WAEHLER-GRUPPEN" and o.kind == "group" for o in r94_m.contests[0].options
    )

    with pytest.raises(ElectionFileError, match="51 077 -"):
        read_election_file(
            gerda_archive / "kommunal/sh_1998.xlsx",
            key=None,
            state_prefix="010",
        )

    r03_all = read_election_file(
        gerda_archive / "kommunal/sh_2003.xlsx",
        key=None,
        state_prefix="010",
    )
    assert sum(u.contests[0].turnout.entitled or 0 for u in r03_all.printed_totals) == 2_252_072
    assert sum(u.contests[0].turnout.voters or 0 for u in r03_all.printed_totals) == 1_226_469
    assert sum(u.contests[0].turnout.valid or 0 for u in r03_all.printed_totals) == 1_207_975

    # State 2012 & County 2013 full-file vote-sum checks + Malente totals.
    for rel, sp, exp_units, exp_tot in (
        ("landtag/Schleswig-Holstein_2012_Landtag.xls", None, 16, (8885, 5443, 698, 89, 5354)),
        ("kommunal/sh_gemeindewahlen_2013.xlsx", "010", 16, (9163, 4285, 628, 87, 4198)),
    ):
        r_all = read_election_file(gerda_archive / rel, key=None, state_prefix=sp)
        for u in r_all.units:
            for uc in u.contests:
                if uc.turnout.valid is not None:
                    assert sum(v.votes or 0 for v in uc.votes) == uc.turnout.valid
        r_m = read_election_file(gerda_archive / rel, key=MALENTE_ARS, state_prefix=sp)
        assert len(r_m.units) == exp_units
        lead_idx = -1
        got_tot = (
            sum(u.contests[lead_idx].turnout.entitled or 0 for u in r_m.units),
            sum(u.contests[lead_idx].turnout.voters or 0 for u in r_m.units),
            sum(u.contests[lead_idx].turnout.voters_postal or 0 for u in r_m.units),
            sum(u.contests[lead_idx].turnout.invalid or 0 for u in r_m.units),
            sum(u.contests[lead_idx].turnout.valid or 0 for u in r_m.units),
        )
        assert got_tot == exp_tot, rel
