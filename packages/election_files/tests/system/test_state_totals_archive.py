"""Archive proof tests for statewide totals across all seven archived SH state elections.

Holds whole-state sums of 1996, 2000, 2005, 2009, 2012, 2017 and 2022 against
every printed figure of the Statistikamt Nord final reports (B VII 2 - 5/05 S
Table 1.2, B VII 2 - 5/09 S Table 1.2, LTW_2017_Endgueltiger_Bericht_INTERNET
Table 1) and verifies the 2022 portal CSV sums and JSON round-trip.

Skipped when the corresponding archive environment variable is unset.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from election_files import (
    AreaTotals,
    area_totals_from_json,
    area_totals_to_json,
    total_report_transcription,
    total_state_workbook,
    total_wahlen_sh_csv,
)

pytestmark = pytest.mark.system


def _all_basis(totals: AreaTotals, contest_kind: str) -> tuple[Any, dict[str, int]]:
    contest_def = next(c for c in totals.contests if c.kind == contest_kind)
    contest_tot = next(c for c in totals.totals if c.contest_kind == contest_kind)
    all_b = next(b for b in contest_tot.bases if b.basis == "all")
    names = {o.position: (o.printed_short or o.printed_name) for o in contest_def.options}
    opts: dict[str, int] = {}
    for v in all_b.votes:
        assert v.votes is not None, f"Unexpected null votes for {names[v.option_position]}"
        opts[names[v.option_position]] = v.votes
    return all_b, opts


@pytest.mark.timeout(120)
def test_state_totals_statistik_nord_2005_2009_2017(statistik_nord_archive: Path) -> None:
    """Statewide totals for 2005, 2009 and 2017 match every printed report figure."""
    # 2005: B_VII_2_5_05_S.pdf Table 1.2 p. 7
    p05 = (
        statistik_nord_archive
        / "landtag-2005"
        / "Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx"
    )
    t05 = total_state_workbook(p05, area_key_prefix="01", state_prefix="010")
    assert area_totals_from_json(area_totals_to_json(t05)) == t05
    assert any(n.code == "postal_included_in_ballot_boxes" for n in t05.notes)

    f05, f05_opts = _all_basis(t05, "first_vote")
    assert (f05.entitled, f05.voters, f05.invalid, f05.valid) == (2186620, 1455094, 41633, 1413461)
    assert f05_opts == {
        "SPD": 581242,
        "CDU": 614028,
        "FDP": 87922,
        "GRÜNE": 76831,
        "SSW": 37246,
        "PDS": 6826,
        "NPD": 4486,
        "DSP": 2777,
        "EzB": 2103,
    }
    s05, s05_opts = _all_basis(t05, "second_vote")
    assert (s05.entitled, s05.voters, s05.invalid, s05.valid) == (2186620, 1455094, 20289, 1434805)
    assert s05_opts == {
        "SPD": 554879,
        "CDU": 576095,
        "FDP": 94935,
        "GRÜNE": 89387,
        "SSW": 51920,
        "PDS": 11392,
        "NPD": 27676,
        "GRAUE": 7536,
        "PBC": 2930,
        "DKP": 1279,
        "DSP": 3485,
        "FAMILIE": 11802,
        "Offensive D": 1489,
    }

    # 2009: B_VII_2_5_09_S.pdf Table 1.2 p. 7 (includes Husum 003 correction)
    p09 = statistik_nord_archive / "landtag-2009" / "DatenL2009Wb.xls"
    t09 = total_state_workbook(p09, area_key_prefix="01", state_prefix="010")
    assert area_totals_from_json(area_totals_to_json(t09)) == t09
    assert any(n.code == "postal_included_in_ballot_boxes" for n in t09.notes)

    f09, f09_opts = _all_basis(t09, "first_vote")
    assert (f09.entitled, f09.voters, f09.invalid, f09.valid) == (2224100, 1636374, 49506, 1586868)
    assert f09_opts["CDU"] == 585402
    assert f09_opts["SPD"] == 471075
    assert f09_opts["FDP"] == 170253
    assert f09_opts["GRÜNE"] == 170857
    assert f09_opts["SSW"] == 44675
    assert f09_opts["NPD"] == 5565
    assert f09_opts["DIE LINKE"] == 85992
    assert f09_opts["FW-SH"] == 23646
    assert f09_opts["PIRATEN"] == 20394
    assert f09_opts["RRP"] == 1228
    assert f09_opts["RENTNER"] == 3813
    assert f09_opts["EzB 1"] + f09_opts["EzB 2"] == 3968

    s09, s09_opts = _all_basis(t09, "second_vote")
    assert (s09.entitled, s09.voters, s09.invalid, s09.valid) == (2224100, 1636374, 32968, 1603406)
    assert s09_opts == {
        "CDU": 505612,
        "SPD": 407643,
        "FDP": 239338,
        "GRÜNE": 199367,
        "SSW": 69701,
        "NPD": 14991,
        "FAMILIE": 12310,
        "DIE LINKE": 95764,
        "FW-SH": 16362,
        "IPD": 849,
        "PIRATEN": 28837,
        "RRP": 2467,
        "RENTNER": 10165,
    }

    # 2017: LTW_2017_Endgueltiger_Bericht_INTERNET.pdf Table 1 p. 2
    p17 = statistik_nord_archive / "landtag-2017" / "LTW2017_e_Inter_Down_5.xlsx"
    t17 = total_state_workbook(p17, area_key_prefix="01", state_prefix="010")
    assert area_totals_from_json(area_totals_to_json(t17)) == t17
    assert any(n.code == "mixed_postal_basis" for n in t17.notes)

    f17, f17_opts = _all_basis(t17, "first_vote")
    assert (f17.entitled, f17.voters, f17.invalid, f17.valid) == (2318022, 1488354, 23748, 1464606)
    assert f17_opts == {
        "CDU": 565065,
        "SPD": 479840,
        "GRÜNE": 131446,
        "FDP": 106074,
        "PIRATEN": 21942,
        "SSW": 30193,
        "DIE LINKE": 51182,
        "FAMILIE": 2393,
        "FREIE WÄHLER": 7816,
        "AfD": 60990,
        "LKR": 2739,
        "Die PARTEI": 1908,
        "Z.SH": 1167,
        "EzB": 1851,
    }
    s17, s17_opts = _all_basis(t17, "second_vote")
    assert (s17.entitled, s17.voters, s17.invalid, s17.valid) == (2318022, 1488354, 13846, 1474508)
    assert s17_opts == {
        "CDU": 471460,
        "SPD": 401806,
        "GRÜNE": 190181,
        "FDP": 169037,
        "PIRATEN": 17091,
        "SSW": 48968,
        "DIE LINKE": 56018,
        "FAMILIE": 9262,
        "FREIE WÄHLER": 8369,
        "AfD": 86711,
        "LKR": 3053,
        "Die PARTEI": 8219,
        "Z.SH": 4333,
    }


@pytest.mark.timeout(120)
def test_state_totals_gerda_1996_2000_2012(gerda_archive: Path) -> None:
    """Statewide totals for 1996, 2000 and 2012 match every printed report figure."""
    # 1996: B_VII_2_5_05_S.pdf Table 1.2 p. 7 (single vote)
    p96 = gerda_archive / "landtag" / "Schleswig-Holstein_1996_Landtagswahl_Infodat.xlsx"
    t96 = total_state_workbook(p96, area_key_prefix="01", state_prefix="010")
    assert area_totals_from_json(area_totals_to_json(t96)) == t96
    assert any(n.code == "postal_included_in_ballot_boxes" for n in t96.notes)

    s96, s96_opts = _all_basis(t96, "single")
    assert (s96.entitled, s96.voters, s96.invalid, s96.valid) == (2112522, 1516309, 14221, 1502088)
    assert s96_opts["SPD"] == 597751
    assert s96_opts["CDU"] == 559107
    assert s96_opts["DVU"] == 64335
    assert s96_opts["F.D.P."] == 86227
    assert s96_opts["GRÜNE"] == 121939
    assert s96_opts["SSW"] == 38285
    assert s96_opts["DKP"] == 437
    assert s96_opts["DLVH"] == 3144
    assert s96_opts["ÖDP"] == 1581
    assert s96_opts["PBC"] == 231
    assert s96_opts["WSH"] == 28206
    assert s96_opts["EzB 1"] + s96_opts["EzB 2"] == 845

    # 2000: B_VII_2_5_05_S.pdf Table 1.2 p. 7
    p00 = gerda_archive / "landtag" / "Schleswig-Holstein_2000_Landtagswahl.xls"
    t00 = total_state_workbook(p00, area_key_prefix="01", state_prefix="010")
    assert area_totals_from_json(area_totals_to_json(t00)) == t00
    assert any(n.code == "postal_included_in_ballot_boxes" for n in t00.notes)

    f00, f00_opts = _all_basis(t00, "first_vote")
    assert (f00.entitled, f00.voters, f00.invalid, f00.valid) == (2135881, 1484469, 34561, 1449908)
    assert f00_opts == {
        "SPD": 690007,
        "CDU": 567608,
        "GRÜNE": 63277,
        "FDP": 78683,
        "SSW": 37114,
        "PBC": 1119,
        "DIE FRAUEN": 519,
        "NPD": 1405,
        "PDS": 3868,
        "STATT Partei": 4716,
        "DKP": 702,
        "BP": 449,
        "Einzelbewerber/-innen": 441,
    }
    s00, s00_opts = _all_basis(t00, "second_vote")
    assert (s00.entitled, s00.voters, s00.invalid, s00.valid) == (2135881, 1484469, 20373, 1464096)
    assert s00_opts == {
        "SPD": 630728,
        "CDU": 515421,
        "GRÜNE": 91389,
        "FDP": 111649,
        "SSW": 60367,
        "PBC": 2675,
        "GRAUE": 3928,
        "DIE FRAUEN": 4089,
        "NPD": 15121,
        "PDS": 20066,
        "STATT Partei": 8663,
    }

    # 2012: LTW_2017_Endgueltiger_Bericht_INTERNET.pdf Table 1 p. 2
    p12 = gerda_archive / "landtag" / "Schleswig-Holstein_2012_Landtag.xls"
    t12 = total_state_workbook(p12, area_key_prefix="01", state_prefix="010")
    assert area_totals_from_json(area_totals_to_json(t12)) == t12
    assert any(n.code == "postal_included_in_ballot_boxes" for n in t12.notes)

    f12, f12_opts = _all_basis(t12, "first_vote")
    assert (f12.entitled, f12.voters, f12.invalid, f12.valid) == (2239615, 1347911, 27701, 1320210)
    assert f12_opts["CDU"] == 485709
    assert f12_opts["SPD"] == 472752
    assert f12_opts["FDP"] == 56493
    assert f12_opts["GRÜNE"] == 139888
    assert f12_opts["DIE LINKE"] == 32090
    assert f12_opts["SSW"] == 32565
    assert f12_opts["PIRATEN"] == 97335
    assert f12_opts["NPD"] == 1503
    assert f12_opts["Die PARTEI"] == 467
    assert f12_opts["EzB 1"] + f12_opts["EzB2"] == 1408

    s12, s12_opts = _all_basis(t12, "second_vote")
    assert (s12.entitled, s12.voters, s12.invalid, s12.valid) == (2239615, 1347911, 19459, 1328452)
    assert s12_opts == {
        "CDU": 408637,
        "SPD": 404048,
        "FDP": 108953,
        "GRÜNE": 174953,
        "DIE LINKE": 29900,
        "SSW": 61025,
        "PIRATEN": 108902,
        "FREIE WÄHLER": 7823,
        "NPD": 9832,
        "FAMILIE": 12758,
        "MUD": 1621,
    }


@pytest.mark.timeout(120)
def test_state_totals_wahlen_sh_2022(wahlen_sh_archive: Path) -> None:
    """Statewide totals for the 2022 wahlen-sh.de CSV round-trip and match exact CSV sums."""
    d22 = wahlen_sh_archive / "landtag-2022"
    t22 = total_wahlen_sh_csv(
        d22 / "ergebnis-download.csv",
        companion=d22 / "Feldbezeichnungen_Ltw_SH_2022.xlsx",
        area_key_prefix="01",
        state_prefix="010",
    )
    assert area_totals_from_json(area_totals_to_json(t22)) == t22
    assert any(n.code == "mixed_postal_basis" for n in t22.notes)

    f22, f22_opts = _all_basis(t22, "first_vote")
    assert (f22.entitled, f22.voters, f22.invalid, f22.valid) == (2314417, 1396747, 17895, 1378852)
    assert f22_opts == {
        "CDU": 577506,
        "SPD": 284373,
        "GRÜNE": 260122,
        "FDP": 84520,
        "AfD": 62413,
        "DIE LINKE": 29739,
        "SSW": 48551,
        "FREIE WÄHLER": 13803,
        "Die PARTEI": 3096,
        "Z.": 442,
        "dieBasis": 9684,
        "Die Humanisten": 302,
        "Volt": 1896,
        "Bündnis C": 154,
        "FAMILIE": 227,
        "LKR": 368,
        "Einzelbewerber:in": 1656,
    }

    s22, s22_opts = _all_basis(t22, "second_vote")
    assert (s22.entitled, s22.voters, s22.invalid, s22.valid) == (2314417, 1396747, 9349, 1387398)
    assert s22_opts == {
        "CDU": 601964,
        "SPD": 221496,
        "GRÜNE": 254158,
        "FDP": 88593,
        "AfD": 61141,
        "DIE LINKE": 23054,
        "SSW": 79301,
        "PIRATEN": 4753,
        "FREIE WÄHLER": 8190,
        "Die PARTEI": 10292,
        "Z.": 1692,
        "dieBasis": 15400,
        "Die Humanisten": 1603,
        "Gesundheitsforschung": 1319,
        "Tierschutzpartei": 10227,
        "Volt": 4215,
    }


@pytest.mark.timeout(120)
def test_state_totals_report_transcriptions_1954_1992(
    statistische_bibliothek_archive: Path,
) -> None:
    """Statewide SH totals from printed statistical reports 1954 and 1979–1992 verify and match."""
    import hashlib

    tx_dir = (
        Path(__file__).resolve().parents[4]
        / "instances"
        / "malente"
        / "elections"
        / "transcriptions"
    )
    expected: dict[str, tuple[str, tuple[int, int, int, int], dict[str, int]]] = {
        "landtagswahl-1954.json": (
            "landtag-1954-1996/1226-1-7-80-9-54.pdf",
            (1548832, 1217519, 23231, 1194288),
            {
                "SPD": 396073,
                "GB/BHE": 167320,
                "CDU": 384875,
                "FDP": 89415,
                "SSW": 42242,
                "DRP": 17318,
                "KPD": 24731,
                "BdD": 10009,
                "SHB": 61277,
                "SHLP": 1028,
            },
        ),
        "landtagswahl-1979.json": (
            "landtag-1954-1996/B_VII_2_5_1979.pdf",
            (1893242, 1576769, 7936, 1568833),
            {
                "CDU": 757664,
                "SPD": 653982,
                "FDP": 90131,
                "SSW": 22293,
                "NPD": 2825,
                "DKP": 3123,
                "Grüne Liste": 38009,
                "KBW": 806,
            },
        ),
        "landtagswahl-1983.json": (
            "landtag-1954-1996/B_VII_2_5_1983.pdf",
            (1965881, 1667294, 4822, 1662472),
            {
                "CDU": 814557,
                "SPD": 726632,
                "F.D.P.": 35832,
                "SSW": 21807,
                "DKP": 2199,
                "DGL": 1506,
                "GR": 59358,
                "FP": 409,
                "FSU": 8,
                "LLSH": 108,
                "Einzelbewerber": 56,
            },
        ),
        "landtagswahl-1987.json": (
            "landtag-1954-1996/B_VII_2_5_1987.pdf",
            (2035382, 1559330, 9294, 1550036),
            {
                "CDU": 660484,
                "SPD": 701124,
                "GRÜNE": 60408,
                "F.D.P.": 81113,
                "SSW": 23316,
                "DKP": 2338,
                "FSU": 39,
                "ÖDP": 556,
                "UWSH": 20628,
                "Einzelbewerber": 30,
            },
        ),
        "landtagswahl-1988.json": (
            "landtag-1954-1996/B_VII_2_5_1988.pdf",
            (2041062, 1580465, 13628, 1566837),
            {
                "SPD": 857956,
                "CDU": 521264,
                "F.D.P.": 69620,
                "GRÜNE": 44898,
                "SSW": 26643,
                "UWSH": 12791,
                "DKP": 2253,
                "ÖDP": 1170,
                "FSU": 170,
                "REP": 8673,
                "NPD": 19154,
                "S-H-P": 2245,
            },
        ),
        "landtagswahl-1992.json": (
            "landtag-1954-1996/B_VII_2_5_1992.pdf",
            (2091342, 1500410, 12501, 1487909),
            {
                "SPD": 687427,
                "CDU": 503510,
                "F.D.P.": 82963,
                "GRÜNE": 74014,
                "SSW": 28245,
                "REP": 18225,
                "DVU": 93295,
                "Einzelbewerber": 230,
            },
        ),
    }
    for fname, (pdf_rel, exp_turnout, exp_opts) in expected.items():
        pdf_path = statistische_bibliothek_archive / pdf_rel
        pdf_sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
        totals = total_report_transcription(
            tx_dir / fname,
            area_key_prefix="01",
            expected_report_sha256=pdf_sha,
            expected_report_filename=pdf_path.name,
        )
        assert area_totals_from_json(area_totals_to_json(totals)) == totals
        assert totals.area_key_prefix == "01"
        if fname == "landtagswahl-1954.json":
            all_b = totals.totals[0].by_basis("all")
            assert all_b.districts == 0 and all_b.valid is None
            unk_b = totals.totals[0].by_basis("unknown")
            opt_names = {o.position: o.printed_name for o in totals.contests[0].options}
            opts = {opt_names[v.option_position]: v.votes for v in unk_b.votes}
            assert (unk_b.entitled, unk_b.voters, unk_b.invalid, unk_b.valid) == exp_turnout, fname
            assert opts == exp_opts, fname
        else:
            all_b, opts = _all_basis(totals, "single")
            assert (all_b.entitled, all_b.voters, all_b.invalid, all_b.valid) == exp_turnout, fname
            assert opts == exp_opts, fname
