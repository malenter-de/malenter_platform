"""Additional archive proof checks for CLI defaults, key/district consistency and associations.

Skipped when ``ELECTION_FILES_STATISTIK_NORD_ARCHIVE`` or
``ELECTION_FILES_WAHLEN_SH_ARCHIVE`` is unset.
"""

from __future__ import annotations

import io
import tomllib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from election_files import cli, read_election_file, reading_from_json

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
INSTANCE_TOML = REPO_ROOT / "instances" / "malente" / "instance.toml"


def _load_instance_ars() -> str:
    data = tomllib.loads(INSTANCE_TOML.read_text(encoding="utf-8"))
    ars = data["area"]["ars"]
    assert isinstance(ars, str) and len(ars) == 12
    return ars


def _archive_files(sn: Path, wsh: Path) -> list[tuple[str, Path, Path | None]]:
    return [
        (
            "state-2005",
            sn
            / "landtag-2005/Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx",
            None,
        ),
        ("state-2009", sn / "landtag-2009/DatenL2009Wb.xls", None),
        ("state-2017", sn / "landtag-2017/LTW2017_e_Inter_Down_5.xlsx", None),
        (
            "state-2022",
            wsh / "landtag-2022/ergebnis-download.csv",
            wsh / "landtag-2022/Feldbezeichnungen_Ltw_SH_2022.xlsx",
        ),
        ("county-2008", sn / "kommunal-2008/DatenK2008Wb.xls", None),
        (
            "county-2018",
            sn / "kommunal-2018/SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_ergänzt.xlsx",
            None,
        ),
        (
            "county-2023",
            wsh / "kreiswahl-2023/ergebnis-download-kreiswahl.csv",
            wsh / "kreiswahl-2023/kreiswahlen_wahlvorschlaege_feldbezeichner.xlsx",
        ),
        (
            "municipal-2018",
            sn / "kommunal-2018/Endgültige_Ergebnisse_Gemeindewahlen_SH_2018.xlsx",
            None,
        ),
        (
            "municipal-2023",
            wsh / "gemeindewahl-2023/ergebnis-download-gemeindewahl.csv",
            wsh / "gemeindewahl-2023/gemeindewahlen_wahlvorschlaege_feldbezeichner.xlsx",
        ),
        (
            "federal-2021",
            wsh / "bundestag-2021/ergebnis-download-bundestagswahl_2021_sh.csv",
            wsh / "bundestag-2021/feldbezeichner_btw21-sh.xlsx",
        ),
        (
            "federal-2025",
            wsh / "bundestag-2025/ergebnis-download-bundestagswahl_2025_sh.csv",
            wsh / "bundestag-2025/feldbezeichner_btw25-sh.xlsx",
        ),
        (
            "europe-2024",
            wsh / "europa-2024/ergebnis-download-europawahl_2024_sh.csv",
            wsh / "europa-2024/feldbezeichnungen_export_ew24_sh_gebiet_stand_14052024.xlsx",
        ),
    ]


@pytest.mark.timeout(120)
def test_cli_reads_all_archive_files_with_documented_default(
    statistik_nord_archive: Path,
    wahlen_sh_archive: Path,
) -> None:
    """Reproduce H1: CLI must read all 12 archive files (incl. Municipal 2018) with default flags."""
    ars = _load_instance_ars()
    for label, fpath, comp in _archive_files(statistik_nord_archive, wahlen_sh_archive):
        argv = ["read", str(fpath), "--key", ars]
        if comp is not None:
            argv.extend(["--companion", str(comp)])
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(argv)
        assert rc == 0, f"{label}: CLI exited {rc}: {err.getvalue()}"
        reading = reading_from_json(out.getvalue())
        assert reading.units or reading.printed_totals, f"{label}: empty CLI output"


@pytest.mark.timeout(120)
def test_archive_ballot_box_keys_agree_with_district_numbers_or_carry_note(
    wahlen_sh_archive: Path,
) -> None:
    """Reproduce H2 on real archives: Bosau is not filed under county 57, mismatches carry notes."""
    import csv

    from election_files.state_keys import parse_statistical_key

    # 1. State 2022: Bosau (01055007) has 4 districts (2,937 entitled), Blekendorf (01057007) has 3 (1,443).
    ltw22_csv = wahlen_sh_archive / "landtag-2022/ergebnis-download.csv"
    ltw22_comp = wahlen_sh_archive / "landtag-2022/Feldbezeichnungen_Ltw_SH_2022.xlsx"

    r_bosau = read_election_file(ltw22_csv, key="01055007", companion=ltw22_comp)
    assert len(r_bosau.units) == 4
    assert sum(u.contests[0].turnout.entitled or 0 for u in r_bosau.units) == 2937
    assert all(u.area_key == "01055007" for u in r_bosau.units)
    assert all(u.postal_mode == "separate" for u in r_bosau.units)
    bosau_mm = [n for n in r_bosau.notes if n.code == "area_key_district_mismatch"]
    assert {n.source_ref for n in bosau_mm} == {u.source_ref for u in r_bosau.units}

    r_blekendorf = read_election_file(ltw22_csv, key="01057007", companion=ltw22_comp)
    assert len(r_blekendorf.units) == 3
    assert sum(u.contests[0].turnout.entitled or 0 for u in r_blekendorf.units) == 1443
    assert not any(n.code == "area_key_district_mismatch" for n in r_blekendorf.notes)

    # 2. Municipal 2023: 010625207091 has 4 pre-merger district numbers noted on each row.
    gw23_csv = wahlen_sh_archive / "gemeindewahl-2023/ergebnis-download-gemeindewahl.csv"
    gw23_comp = (
        wahlen_sh_archive / "gemeindewahl-2023/gemeindewahlen_wahlvorschlaege_feldbezeichner.xlsx"
    )
    r_gw_mm = read_election_file(gw23_csv, key="01062091", companion=gw23_comp)
    assert len(r_gw_mm.units) == 4
    gw_mm_notes = [n for n in r_gw_mm.notes if n.code == "area_key_district_mismatch"]
    assert {n.source_ref for n in gw_mm_notes} == {u.source_ref for u in r_gw_mm.units}

    # 3. Across State 2022 and Europe 2024 statewide readings: every ballot box's district number
    #    agrees with its resolved AGS, or that exact row carries an area_key_district_mismatch note.
    for csv_path, comp_path in [
        (ltw22_csv, ltw22_comp),
        (
            wahlen_sh_archive / "europa-2024/ergebnis-download-europawahl_2024_sh.csv",
            wahlen_sh_archive
            / "europa-2024/feldbezeichnungen_export_ew24_sh_gebiet_stand_14052024.xlsx",
        ),
    ]:
        reading = read_election_file(csv_path, key=None, companion=comp_path)
        noted_refs = {n.source_ref for n in reading.notes if n.code == "area_key_district_mismatch"}
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            raw_rows = list(csv.reader(handle, delimiter=";"))
        hdr = [c.strip().lower() for c in raw_rows[0]]
        uk_col = next(
            i
            for i, h in enumerate(hdr)
            if h in {"wahlbezirk", "wahlbezirk nr.", "erfassungsgebietsnummer"}
        )
        uk_by_ref = {
            f"{csv_path.name}:line {ln}": r[uk_col].strip() for ln, r in enumerate(raw_rows[1:], 2)
        }
        for u in reading.units:
            if u.kind != "ballot_box":
                continue
            sk = parse_statistical_key(uk_by_ref[u.source_ref], source_ref=u.source_ref)
            ags = u.area_key[:5] + u.area_key[9:12] if len(u.area_key) == 12 else u.area_key
            agrees = ags[3:5] == sk.county and ags[5:8] == sk.municipality
            assert agrees or u.source_ref in noted_refs, (
                f"{csv_path.name} {u.source_ref}: ags={ags} vs district={uk_by_ref[u.source_ref]}"
            )


@pytest.mark.timeout(60)
def test_archive_municipal_2018_association_keys_match_contract(
    statistik_nord_archive: Path,
) -> None:
    """Reproduce L2 on Municipal 2018: every association key is 7-digit SS0KKAA; cities have none."""
    m18 = statistik_nord_archive / "kommunal-2018/Endgültige_Ergebnisse_Gemeindewahlen_SH_2018.xlsx"
    reading = read_election_file(m18, key=None)
    by_ags = {u.area_key: {a.level: a.key for a in u.areas} for u in reading.printed_totals}
    for ags, areas in by_ags.items():
        if ags.endswith("000"):
            assert "association" not in areas, f"Independent city {ags} got association {areas}"
        elif "association" in areas:
            ak = areas["association"]
            assert (
                len(ak) == 7 and ak.isdigit() and ak.startswith("010") and not ak.endswith("00")
            ), f"Malformed association key {ak!r} for {ags}"
    assert by_ags["01055007"]["association"] == "0105739"
    assert by_ags["01062076"]["association"] == "0106034"
    skip_notes = [n for n in reading.notes if n.code == "skipped_formula_total"]
    assert len(skip_notes) == 1
    assert "Schleswig-Holstein gesamt" in skip_notes[0].message


@pytest.mark.timeout(120)
def test_archive_2023_shared_option_codes_name_all_candidates(
    wahlen_sh_archive: Path,
) -> None:
    """Reproduce H1 on real 2023 companions: every shared code names all candidates in order."""
    from collections import defaultdict

    from election_files.excel_io import read_workbook_sheets
    from election_files.state_keys import clean_wrapped_heading

    specs = [
        (
            "county-2023",
            wahlen_sh_archive / "kreiswahl-2023/ergebnis-download-kreiswahl.csv",
            wahlen_sh_archive / "kreiswahl-2023/kreiswahlen_wahlvorschlaege_feldbezeichner.xlsx",
            0,
        ),
        (
            "municipal-2023",
            wahlen_sh_archive / "gemeindewahl-2023/ergebnis-download-gemeindewahl.csv",
            wahlen_sh_archive
            / "gemeindewahl-2023/gemeindewahlen_wahlvorschlaege_feldbezeichner.xlsx",
            4,
        ),
    ]
    for label, csv_path, comp_path, expected_shared in specs:
        sheets = read_workbook_sheets(comp_path)
        entries: dict[tuple[str, str], list[str]] = defaultdict(list)
        for sh in sheets:
            if not sh.rows:
                continue
            hdr = [clean_wrapped_heading(str(c or "")).lower() for c in sh.rows[0]]
            if "regionalschlüssel" not in hdr or "feld" not in hdr:
                continue
            k_i = hdr.index("regionalschlüssel")
            c_i = hdr.index("feld")
            e_i = (
                hdr.index("name einzelbewerberin bzw. -bewerber")
                if "name einzelbewerberin bzw. -bewerber" in hdr
                else None
            )
            l_i = (
                hdr.index("wahlvorschlag langbezeichnung")
                if "wahlvorschlag langbezeichnung" in hdr
                else None
            )
            cur_k = ""
            for row in sh.rows[1:]:
                if not row or not any(v not in (None, "") and str(v).strip() for v in row):
                    continue
                rk_val = row[k_i] if k_i < len(row) else None
                if rk_val not in (None, ""):
                    rk = str(int(rk_val)) if isinstance(rk_val, float) else str(rk_val).strip()
                    cur_k = rk.zfill(5) if len(rk) <= 5 else rk.zfill(12)
                code = str(row[c_i] or "").strip() if c_i < len(row) else ""
                if not cur_k or not code:
                    continue
                ev = (
                    clean_wrapped_heading(str(row[e_i] or ""))
                    if e_i is not None and e_i < len(row)
                    else ""
                )
                lv = (
                    clean_wrapped_heading(str(row[l_i] or ""))
                    if l_i is not None and l_i < len(row)
                    else ""
                )
                entries[(cur_k, code)].append(ev or lv)
        shared = {k: v for k, v in entries.items() if len(v) > 1}
        assert len(shared) == expected_shared, f"{label}: expected {expected_shared} shared codes"
        for (area_key, code), names in sorted(shared.items()):
            reading = read_election_file(csv_path, key=area_key, companion=comp_path)
            opt = next(o for o in reading.contests[0].options if o.source_column == code)
            assert opt.kind == "group"
            assert opt.printed_name == "; ".join(names), (
                f"{label} {area_key} {code}: {opt.printed_name!r} != {'; '.join(names)!r}"
            )
            assert any(n.code == "shared_option_code" and code in n.message for n in reading.notes)


@pytest.mark.timeout(60)
def test_archive_state_2017_shared_postal_districts_noted_and_not_misfiled(
    statistik_nord_archive: Path,
) -> None:
    """Reproduce M1 on State 2017: 5 shared postal rows exceed linked cards and stay joint."""
    ltw17 = statistik_nord_archive / "landtag-2017/LTW2017_e_Inter_Down_5.xlsx"
    reading = read_election_file(ltw17, key=None)

    expected_exceed = {
        "2017:row 801": ("1389", "1282", "01053963"),
        "2017:row 997": ("2149", "2084", "01054992"),
        "2017:row 1221": ("1126", "741", "01055924"),
        "2017:row 1582": ("684", "433", "01057939"),
        "2017:row 1583": ("1515", "1100", "01057943"),
    }
    exceed_notes = {
        n.source_ref: n for n in reading.notes if n.code == "postal_district_exceeds_cards"
    }
    assert set(exceed_notes) == set(expected_exceed)
    postal_by_ref = {u.source_ref: u for u in reading.units if u.kind == "postal"}
    for ref, (pv_str, cards_str, joint_key) in expected_exceed.items():
        assert pv_str in exceed_notes[ref].message and cards_str in exceed_notes[ref].message
        assert postal_by_ref[ref].area_key == joint_key

    # Plön (01057057), Grömitz (01055016), Ratzeburg (01053100) must have NO own postal unit.
    for town_ags, joint_key in [
        ("01057057", "01057943"),
        ("01055016", "01055924"),
        ("01053100", "01053963"),
    ]:
        town_units = [u for u in reading.units if u.area_key == town_ags]
        assert town_units and all(u.kind == "ballot_box" for u in town_units)
        assert all(u.postal_mode == "separate" for u in town_units)
        assert any(
            n.code == "joint_postal_district" and town_ags in n.message and joint_key in n.message
            for n in reading.notes
        )

    # No postal_mode_unstated note in State 2017 may falsely claim "no separate postal unit".
    unstated = [n for n in reading.notes if n.code == "postal_mode_unstated"]
    assert unstated
    assert all("no separate postal unit" not in n.message.lower() for n in unstated)


# Official statewide party totals from the Statistikamt Nord Statistische Berichte PDFs
# stored beside the headerless workbooks under ~/datasets/STATISTIK_NORD/WAHLEN_SH/:
# - state-2005:  landtag-2005/B_VII_2_5_05_S.pdf, Table 1.2 ("Landesergebnisse"), p. 7
# - state-2009:  landtag-2009/B_VII_2_5_09_S.pdf, Table 1.2 ("Landesergebnisse"), p. 7
# - county-2008: kommunal-2008/B_VII_3_5_08_S_Korrektur.pdf, Table 1.1 ("Landesergebnisse"), p. 5
_HEADERLESS_STATEWIDE_TOTALS: tuple[tuple[str, str, str, dict[str, int]], ...] = (
    (
        "state-2005",
        "landtag-2005/Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx",
        "first_vote",
        {
            "SPD": 581242,
            "CDU": 614028,
            "FDP": 87922,
            "GRÜNE": 76831,
            "SSW": 37246,
            "PDS": 6826,
            "NPD": 4486,
            "DSP": 2777,
            "EzB": 2103,
        },
    ),
    (
        "state-2005",
        "landtag-2005/Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx",
        "second_vote",
        {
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
        },
    ),
    (
        "state-2009",
        "landtag-2009/DatenL2009Wb.xls",
        "first_vote",
        {
            "CDU": 585402,
            "SPD": 471075,
            "FDP": 170253,
            "GRÜNE": 170857,
            "SSW": 44675,
            "NPD": 5565,
            "DIE LINKE": 85992,
            "FW-SH": 23646,
            "PIRATEN": 20394,
            "RRP": 1228,
            "RENTNER": 3813,
            "EzB 1": 3607,
            "EzB 2": 361,
        },
    ),
    (
        "state-2009",
        "landtag-2009/DatenL2009Wb.xls",
        "second_vote",
        {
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
        },
    ),
    (
        "county-2008",
        "kommunal-2008/DatenK2008Wb.xls",
        "single",
        {
            "CDU": 432705,
            "SPD": 297491,
            "FDP": 100623,
            "GRÜNE": 115286,
            "SSW": 33799,
            "NPD": 4717,
            "DIE LINKE": 76835,
            "DEMOKRATEN": 418,
            "VERBRAUCHERSCHUTZPARTEI": 62,
            "ZENTRUM": 216,
            "Wählergruppen": 56918,
            "EzB": 1296,
        },
    ),
)


@pytest.mark.timeout(60)
def test_archive_headerless_statewide_totals_match_official_reports(
    statistik_nord_archive: Path,
) -> None:
    """Prove all 3 headerless layouts match published Statistikamt Nord statewide totals."""
    for label, rel, target_ck, want_totals in _HEADERLESS_STATEWIDE_TOTALS:
        reading = read_election_file(statistik_nord_archive / rel, key=None)
        contest_obj = next(c for c in reading.contests if c.kind == target_ck)
        pos_name = {o.position: o.printed_name for o in contest_obj.options}
        got_totals: dict[str, int] = dict.fromkeys(pos_name.values(), 0)
        for unit in reading.units:
            uc = next(x for x in unit.contests if x.contest_kind == target_ck)
            for v in uc.votes:
                got_totals[pos_name[v.option_position]] += v.votes or 0
        assert got_totals == want_totals, f"{label}: headerless party totals mismatch"


_CSV_POSTAL_CARD_SPECS: tuple[
    tuple[
        str,
        str,
        str,
        int,
        int | None,
        dict[str, tuple[str, str]],
        dict[str, str],
    ],
    ...,
] = (
    (
        "state-2022",
        "landtag-2022/ergebnis-download.csv",
        "landtag-2022/Feldbezeichnungen_Ltw_SH_2022.xlsx",
        2072,
        None,
        {
            "010550016000": ("1927", "1406"),
            "010545492000": ("4494", "4394"),
        },
        {},
    ),
    (
        "federal-2021",
        "bundestag-2021/ergebnis-download-bundestagswahl_2021_sh.csv",
        "bundestag-2021/feldbezeichner_btw21-sh.xlsx",
        2387,
        0,
        {
            "01053943": ("740", "683"),
        },
        {},
    ),
    (
        "federal-2025",
        "bundestag-2025/ergebnis-download-bundestagswahl_2025_sh.csv",
        "bundestag-2025/feldbezeichner_btw25-sh.xlsx",
        2443,
        0,
        {},
        {},
    ),
    (
        "europe-2024",
        "europa-2024/ergebnis-download-europawahl_2024_sh.csv",
        "europa-2024/feldbezeichnungen_export_ew24_sh_gebiet_stand_14052024.xlsx",
        2329,
        None,
        {
            "010545417000": ("2637", "2151"),
            "010545492000": ("3860", "3688"),
        },
        {"010585896000": "2966"},
    ),
)


@pytest.mark.timeout(120)
def test_archive_csv_shared_and_unlinked_postal_districts(
    wahlen_sh_archive: Path,
) -> None:
    """M1/M2/L4: CSV shared/unlinked postal districts, VG links, and exact separate counts."""
    for (
        label,
        csv_rel,
        comp_rel,
        want_separate,
        want_null_bb,
        want_exceed,
        want_unlinked,
    ) in _CSV_POSTAL_CARD_SPECS:
        reading = read_election_file(
            wahlen_sh_archive / csv_rel,
            key=None,
            companion=wahlen_sh_archive / comp_rel,
        )
        got_separate = sum(
            1 for u in reading.units if u.kind == "ballot_box" and u.postal_mode == "separate"
        )
        assert got_separate == want_separate, (
            f"{label}: separate ballot_box count {got_separate} != {want_separate}"
        )
        if want_null_bb is not None:
            got_null_bb = sum(
                1 for u in reading.units if u.kind == "ballot_box" and u.postal_mode is None
            )
            assert got_null_bb == want_null_bb, (
                f"{label}: null ballot_box count {got_null_bb} != {want_null_bb}"
            )
        key_by_ref = {u.source_ref: u.area_key for u in reading.units if u.kind == "postal"}
        exceed_by_key: dict[str, list[str]] = {}
        for n in reading.notes:
            if n.code == "postal_district_exceeds_cards":
                assert n.source_ref in key_by_ref
                exceed_by_key.setdefault(key_by_ref[n.source_ref], []).append(n.message)
        assert set(exceed_by_key) == set(want_exceed), (
            f"{label}: postal_district_exceeds_cards keys {set(exceed_by_key)} != {set(want_exceed)}"
        )
        for pkey, (pv_str, cards_str) in want_exceed.items():
            assert all(pv_str in msg and cards_str in msg for msg in exceed_by_key[pkey]), (
                f"{label} {pkey}: {exceed_by_key[pkey]}"
            )

        unlinked_by_key: dict[str, list[str]] = {}
        for n in reading.notes:
            if n.code == "unlinked_postal_district":
                assert n.source_ref in key_by_ref
                unlinked_by_key.setdefault(key_by_ref[n.source_ref], []).append(n.message)
        assert set(unlinked_by_key) == set(want_unlinked), (
            f"{label}: unlinked_postal_district keys {set(unlinked_by_key)} != {set(want_unlinked)}"
        )
        for pkey, pv_str in want_unlinked.items():
            assert all(
                pv_str in msg and "no municipality" in msg.lower() for msg in unlinked_by_key[pkey]
            ), f"{label} {pkey}: {unlinked_by_key[pkey]}"
