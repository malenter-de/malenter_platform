"""Archive proof tests against the real Statistikamt Nord and wahlen-sh.de files.

Skipped when ``ELECTION_FILES_STATISTIK_NORD_ARCHIVE`` or
``ELECTION_FILES_WAHLEN_SH_ARCHIVE`` is unset. When set, every file named in
the archive set must exist, every municipality total in
``docs/research/elections-2026-12.md`` must match exactly, option votes must
add up to ``valid`` across every row read, and federal/European portal CSVs
must match the Bundeswahlleiterin ZIPs unit by unit across the whole state.
"""

from __future__ import annotations

import csv
import re
import tomllib
from collections import defaultdict
from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    Unit,
    read_election_file,
    read_federal_zip,
    reading_from_json,
    reading_to_json,
)

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
RESEARCH_NOTE = REPO_ROOT / "docs" / "research" / "elections-2026-12.md"
INSTANCE_TOML = REPO_ROOT / "instances" / "malente" / "instance.toml"

_PARTY_SPELLING_ALIASES: dict[str, str] = {
    "Die Linke": "DIE LINKE",
    "BÜNDNIS 90/DIE GRÜNEN": "GRÜNE",
    "Bündnis 90/Die Grünen": "GRÜNE",
    "Bündnis Deutschland": "BÜNDNIS DEUTSCHLAND",
    "Freie Wähler": "FREIE WÄHLER",
    "Volt Deutschland": "Volt",
    "TIERSCHUTZ": "Tierschutzpartei",
    "PdH": "Die Humanisten",
    "EzB": "Übrige",
    "DieBasis": "dieBasis",
    "MERA25 – Gemeinsam für Europäische Unabhängigkeit": "MERA25",
    "Aktion Partei für Tierschutz": "TIERSCHUTZ hier!",
    "KLIMALISTE": "Klimaliste",
    "LETZTE GENERATION": "Letzte Generation",
    "VERJÜNGUNGSFORSCHUNG": "Verjüngungsforschung",
    "Partei für schulmedizinische Verjüngungsforschung": "Verjüngungsforschung",
}

_HEADERLESS_STATEWIDE_TOTALS: dict[str, tuple[str, dict[str, int]]] = {
    "state-2005": (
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
    "state-2009": (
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
    "county-2008": (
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
}

_GW23_INCOMPLETE_COMPANION_KEYS: frozenset[str] = frozenset(
    {
        "010515163016",
        "010515163032",
        "010515166046",
        "010535308067",
        "010535323003",
        "010565690001",
        "010585864049",
        "010585893004",
        "010585893012",
        "010595912131",
        "010595974083",
        "010615134041",
        "010620009009",
    }
)


def _load_instance_ars() -> str:
    data = tomllib.loads(INSTANCE_TOML.read_text(encoding="utf-8"))
    ars = data["area"]["ars"]
    assert isinstance(ars, str) and len(ars) == 12
    return ars


def _parse_research_totals_by_filename() -> dict[str, tuple[int, int, int]]:
    pattern = re.compile(
        r"(?P<file>[A-Za-z0-9_äöüÄÖÜß%-]+\.(?:xlsx|xls|csv|zip))`[^|]*\|\s*read[^0-9]*"
        r"(?P<entitled>[\d,]+)\s*/\s*(?P<voters>[\d,]+)\s*/\s*(?P<valid>[\d,]+)"
    )
    found: dict[str, tuple[int, int, int]] = {}
    for line in RESEARCH_NOTE.read_text(encoding="utf-8").splitlines():
        for match in pattern.finditer(line):
            fname = match.group("file").replace("%C3%A4", "ä").replace("%C3%BC", "ü")
            found[fname] = (
                int(match.group("entitled").replace(",", "")),
                int(match.group("voters").replace(",", "")),
                int(match.group("valid").replace(",", "")),
            )
    return found


def _archive_specs(sn: Path, wsh: Path) -> list[tuple[str, Path, Path | None, str]]:
    return [
        (
            "state-2005",
            sn
            / "landtag-2005/Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx",
            None,
            "Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx",
        ),
        ("state-2009", sn / "landtag-2009/DatenL2009Wb.xls", None, "DatenL2009Wb.xls"),
        (
            "state-2017",
            sn / "landtag-2017/LTW2017_e_Inter_Down_5.xlsx",
            None,
            "LTW2017_e_Inter_Down_5.xlsx",
        ),
        (
            "state-2022",
            wsh / "landtag-2022/ergebnis-download.csv",
            wsh / "landtag-2022/Feldbezeichnungen_Ltw_SH_2022.xlsx",
            "ergebnis-download.csv",
        ),
        ("county-2008", sn / "kommunal-2008/DatenK2008Wb.xls", None, "DatenK2008Wb.xls"),
        (
            "county-2018",
            sn / "kommunal-2018/SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_ergänzt.xlsx",
            None,
            "SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_ergänzt.xlsx",
        ),
        (
            "county-2023",
            wsh / "kreiswahl-2023/ergebnis-download-kreiswahl.csv",
            wsh / "kreiswahl-2023/kreiswahlen_wahlvorschlaege_feldbezeichner.xlsx",
            "ergebnis-download-kreiswahl.csv",
        ),
        (
            "municipal-2018",
            sn / "kommunal-2018/Endgültige_Ergebnisse_Gemeindewahlen_SH_2018.xlsx",
            None,
            "Endgültige_Ergebnisse_Gemeindewahlen_SH_2018.xlsx",
        ),
        (
            "municipal-2023",
            wsh / "gemeindewahl-2023/ergebnis-download-gemeindewahl.csv",
            wsh / "gemeindewahl-2023/gemeindewahlen_wahlvorschlaege_feldbezeichner.xlsx",
            "ergebnis-download-gemeindewahl.csv",
        ),
        (
            "federal-2021",
            wsh / "bundestag-2021/ergebnis-download-bundestagswahl_2021_sh.csv",
            wsh / "bundestag-2021/feldbezeichner_btw21-sh.xlsx",
            "btw21_wbz.zip",
        ),
        (
            "federal-2025",
            wsh / "bundestag-2025/ergebnis-download-bundestagswahl_2025_sh.csv",
            wsh / "bundestag-2025/feldbezeichner_btw25-sh.xlsx",
            "btw25_wbz.zip",
        ),
        (
            "europe-2024",
            wsh / "europa-2024/ergebnis-download-europawahl_2024_sh.csv",
            wsh / "europa-2024/feldbezeichnungen_export_ew24_sh_gebiet_stand_14052024.xlsx",
            "ew24_wbz.zip",
        ),
    ]


@pytest.mark.timeout(120)
def test_state_archive_all_files_match_research_totals(
    statistik_nord_archive: Path,
    wahlen_sh_archive: Path,
) -> None:
    ars = _load_instance_ars()
    expected = _parse_research_totals_by_filename()

    for label, fpath, comp, research_key in _archive_specs(
        statistik_nord_archive, wahlen_sh_archive
    ):
        assert fpath.is_file(), f"Missing archive file for {label}: {fpath}"
        if comp is not None:
            assert comp.is_file(), f"Missing companion file for {label}: {comp}"

        reading = read_election_file(fpath, key=ars, companion=comp)
        assert reading_from_json(reading_to_json(reading)) == reading
        expected_year = int(label.rsplit("-", 1)[-1])
        assert reading.election.year == expected_year, (
            f"{label}: expected election.year={expected_year}, got {reading.election.year}"
        )

        rows = reading.units if reading.units else reading.printed_totals
        assert rows, f"No rows read for {ars} in {label}"
        target_contest = (
            "second_vote" if any(c.kind == "second_vote" for c in reading.contests) else "single"
        )
        entitled = sum(
            uc.turnout.entitled or 0
            for u in rows
            for uc in u.contests
            if uc.contest_kind == target_contest
        )
        voters = sum(
            uc.turnout.voters or 0
            for u in rows
            for uc in u.contests
            if uc.contest_kind == target_contest
        )
        valid = sum(
            uc.turnout.valid or 0
            for u in rows
            for uc in u.contests
            if uc.contest_kind == target_contest
        )
        assert (entitled, voters, valid) == expected[research_key], label

        if label == "municipal-2018":
            seats = rows[0].contests[0].seats
            assert seats is not None
            assert (seats.regular, seats.awarded) == (23, 28)
            assert sum((o.women or 0) + (o.men or 0) for o in seats.options) == 28
            assert all(o.seats is None for o in seats.options)


@pytest.mark.timeout(180)
def test_state_archive_all_municipalities_add_up_to_valid_votes(
    statistik_nord_archive: Path,
    wahlen_sh_archive: Path,
) -> None:
    specs = _archive_specs(statistik_nord_archive, wahlen_sh_archive)
    for label, fpath, comp, _ in specs:
        if label in {"county-2023", "municipal-2023"}:
            # Companion omits independent cities (county-2023) / 13 late codes (municipal-2023).
            with pytest.raises(ElectionFileError, match="has no name in companion"):
                read_election_file(fpath, key=None, companion=comp)
            continue

        reading = read_election_file(fpath, key=None, companion=comp)
        if label in {"county-2008", "county-2018"}:
            assert reading.election.kind is None
            assert {u.election_kind for u in reading.units} == {
                "district_council",
                "municipal_council",
            }
        if label == "state-2017":
            bad_city_postal = [
                u.area_key
                for u in reading.units
                if u.area_key[:5] in {"01001", "01002", "01003", "01004"}
                and u.area_key[5:8] >= "900"
            ]
            assert not bad_city_postal, (
                f"Independent city postal units filed under fake key: {bad_city_postal[:5]}"
            )
        zero_entitled_bb = [
            (u.area_key, u.number)
            for u in reading.units
            if u.kind == "ballot_box"
            and u.contests[0].turnout.entitled == 0
            and (u.contests[0].turnout.voters or 0) > 0
        ]
        assert not zero_entitled_bb, (
            f"{label}: ballot_box with entitled=0 and voters>0: {zero_entitled_bb[:5]}"
        )
        expected_collectors = {
            "state-2005": 91,
            "state-2009": 111,
            "state-2017": 8,
            "state-2022": 4,
            "county-2008": 141,
            "county-2018": 37,
        }
        if label in expected_collectors:
            coll_notes = [n for n in reading.notes if n.code == "collects_other_postal_votes"]
            assert len(coll_notes) == expected_collectors[label], (
                f"{label}: expected {expected_collectors[label]} collects_other_postal_votes notes, "
                f"got {len(coll_notes)}"
            )
            bad_inc = [
                (u.area_key, u.number)
                for u in reading.units
                if u.kind == "ballot_box"
                and u.postal_mode == "included"
                and (
                    (
                        u.contests[0].turnout.entitled is not None
                        and u.contests[0].turnout.voters is not None
                        and u.contests[0].turnout.voters > u.contests[0].turnout.entitled
                    )
                    or (
                        u.contests[0].turnout.entitled_with_card is not None
                        and (u.contests[0].turnout.voters_postal or 0)
                        > u.contests[0].turnout.entitled_with_card
                        + (u.contests[0].turnout.entitled_added or 0)
                    )
                )
            ]
            assert not bad_inc, (
                f"{label}: included ballot_box contradicts own postal: {bad_inc[:5]}"
            )
        mismatches = 0
        for unit in (*reading.units, *reading.printed_totals):
            for uc in unit.contests:
                if uc.turnout.valid is None:
                    continue
                if sum(v.votes or 0 for v in uc.votes) != uc.turnout.valid:
                    mismatches += 1
        assert mismatches == 0, f"{label}: found {mismatches} vote-sum mismatch(es)"
        if label in _HEADERLESS_STATEWIDE_TOTALS:
            target_ck, want_totals = _HEADERLESS_STATEWIDE_TOTALS[label]
            contest_obj = next(c for c in reading.contests if c.kind == target_ck)
            pos_name = {o.position: o.printed_name for o in contest_obj.options}
            got_totals: dict[str, int] = dict.fromkeys(pos_name.values(), 0)
            for unit in reading.units:
                uc = next(x for x in unit.contests if x.contest_kind == target_ck)
                for v in uc.votes:
                    got_totals[pos_name[v.option_position]] += v.votes or 0
            assert got_totals == want_totals, f"{label}: headerless party totals mismatch"

    # Verify county-2023 across EVERY municipality of all 11 counties (with county companion)
    # and all 4 independent cities (with municipal companion), and 0 vote-sum mismatches.
    kw23_csv = wahlen_sh_archive / "kreiswahl-2023/ergebnis-download-kreiswahl.csv"
    kw23_comp = wahlen_sh_archive / "kreiswahl-2023/kreiswahlen_wahlvorschlaege_feldbezeichner.xlsx"
    gw23_csv = wahlen_sh_archive / "gemeindewahl-2023/ergebnis-download-gemeindewahl.csv"
    gw23_comp = (
        wahlen_sh_archive / "gemeindewahl-2023/gemeindewahlen_wahlvorschlaege_feldbezeichner.xlsx"
    )
    with kw23_csv.open(encoding="utf-8-sig", newline="") as handle:
        kw_raw_keys = sorted({r[0].strip() for r in list(csv.reader(handle, delimiter=";"))[1:]})
    kw_muni_keys = sorted(
        {k[:12] if len(k) == 14 else (f"{k}000" if len(k) == 5 else k) for k in kw_raw_keys}
    )
    kw_kreis_rows = 0
    kw_city_rows = 0
    for mk in kw_muni_keys:
        is_city = mk[:5] in {"01001", "01002", "01003", "01004"}
        if is_city:
            with pytest.raises(ElectionFileError, match="has no name in companion"):
                read_election_file(kw23_csv, key=mk, companion=kw23_comp)
            reading = read_election_file(kw23_csv, key=mk, companion=gw23_comp)
            assert all(
                (u.election_kind or reading.election.kind) == "municipal_council"
                for u in reading.units
            )
            kw_city_rows += len(reading.units)
        else:
            reading = read_election_file(kw23_csv, key=mk, companion=kw23_comp)
            assert all(
                (u.election_kind or reading.election.kind) == "district_council"
                for u in reading.units
            )
            kw_kreis_rows += len(reading.units)
        for unit in reading.units:
            for uc in unit.contests:
                if uc.turnout.valid is not None:
                    assert sum(v.votes or 0 for v in uc.votes) == uc.turnout.valid
    assert kw_kreis_rows == 2316 and kw_city_rows == 357

    # Verify municipal-2023 fails on the 13 incomplete-companion municipalities and reads ALL
    # 1,064 clean municipalities (every single row) with 0 vote-sum mismatches.
    with gw23_csv.open(encoding="utf-8-sig", newline="") as handle:
        gw_raw_keys = sorted({r[0].strip() for r in list(csv.reader(handle, delimiter=";"))[1:]})
    gw_muni_keys = sorted({f"{k}000" if len(k) == 5 else k for k in gw_raw_keys})
    gw_clean_munis = 0
    for mk in gw_muni_keys:
        if mk in _GW23_INCOMPLETE_COMPANION_KEYS:
            with pytest.raises(ElectionFileError, match="has no name in companion"):
                read_election_file(gw23_csv, key=mk, companion=gw23_comp)
            continue
        reading = read_election_file(gw23_csv, key=mk, companion=gw23_comp)
        gw_clean_munis += 1
        for unit in reading.units:
            for uc in unit.contests:
                if uc.turnout.valid is not None:
                    assert sum(v.votes or 0 for v in uc.votes) == uc.turnout.valid
    assert gw_clean_munis == 1064


@pytest.mark.timeout(240)
def test_second_source_bwl_vs_wsh_unit_by_unit(
    federal_archive: Path,
    wahlen_sh_archive: Path,
) -> None:
    pairs = [
        (
            "federal-2021",
            federal_archive / "bundestag-2021/btw21_wbz.zip",
            wahlen_sh_archive / "bundestag-2021/ergebnis-download-bundestagswahl_2021_sh.csv",
            wahlen_sh_archive / "bundestag-2021/feldbezeichner_btw21-sh.xlsx",
            0,
        ),
        (
            "federal-2025",
            federal_archive / "bundestag-2025/btw25_wbz.zip",
            wahlen_sh_archive / "bundestag-2025/ergebnis-download-bundestagswahl_2025_sh.csv",
            wahlen_sh_archive / "bundestag-2025/feldbezeichner_btw25-sh.xlsx",
            0,
        ),
        (
            "europe-2024",
            federal_archive / "europa-2024/ew24_wbz.zip",
            wahlen_sh_archive / "europa-2024/ergebnis-download-europawahl_2024_sh.csv",
            wahlen_sh_archive
            / "europa-2024/feldbezeichnungen_export_ew24_sh_gebiet_stand_14052024.xlsx",
            6,  # 3 Ausbleibend=J merged districts: invalid/valid printed as 0 in BWL vs blank in WSH
        ),
    ]

    def norm_party(name: str, short: str | None) -> str:
        s = (short or name).strip()
        return _PARTY_SPELLING_ALIASES.get(s, s)

    def norm_num(num: str, kind: str) -> str:
        s = num.strip()
        if kind == "postal" and "B" in s.upper():
            s = s.upper().rsplit("B", 1)[-1]
        return str(int(s)) if s.isdigit() else (s.lstrip("0") or "0")

    def ags8(area_key: str) -> str:
        return area_key[:5] + area_key[9:12] if len(area_key) == 12 else area_key

    for label, bwl_path, wsh_path, comp_path, expected_t_diffs in pairs:
        rb = read_federal_zip(bwl_path, key=None)
        rw = read_election_file(wsh_path, key=None, companion=comp_path)
        b_opts = {
            (c.kind, o.position): norm_party(o.printed_name, o.printed_short)
            for c in rb.contests
            for o in c.options
        }
        w_opts = {
            (c.kind, o.position): norm_party(o.printed_name, o.printed_short)
            for c in rw.contests
            for o in c.options
        }
        b_sh = [u for u in rb.units if u.area_key.startswith("01")]
        b_bb = {
            (ags8(u.area_key), norm_num(u.number, "ballot_box")): u
            for u in b_sh
            if u.kind == "ballot_box"
        }
        w_bb = {
            (ags8(u.area_key), norm_num(u.number, "ballot_box")): u
            for u in rw.units
            if u.kind == "ballot_box"
        }

        # Every WSH ballot box exists in BWL; extra BWL ballot boxes are all zeroed merged units.
        assert not (set(w_bb) - set(b_bb)), f"{label}: WSH ballot boxes missing from BWL"
        for extra_k in set(b_bb) - set(w_bb):
            t0 = b_bb[extra_k].contests[0].turnout
            assert (t0.entitled, t0.voters) == (0, 0), f"{label}: non-zero BWL-only unit {extra_k}"

        # Match postal units directly when (ags8, norm_num) is unique on both sides,
        # and by county + (voters, valid, invalid) for pooled Amt postal districts
        # whose keys differ between BWL (…999) and WSH (…9xx).
        b_po = [u for u in b_sh if u.kind == "postal"]
        w_po = [u for u in rw.units if u.kind == "postal"]
        assert len(b_po) == len(w_po), f"{label}: postal unit count mismatch"
        # Independently verify county-level postal turnout sums match before pairing pooled units.
        b_po_county: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        w_po_county: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        for u in b_po:
            t0 = u.contests[0].turnout
            agg = b_po_county[ags8(u.area_key)[:5]]
            agg[0] += t0.voters or 0
            agg[1] += t0.valid or 0
            agg[2] += t0.invalid or 0
        for u in w_po:
            t0 = u.contests[0].turnout
            agg = w_po_county[ags8(u.area_key)[:5]]
            agg[0] += t0.voters or 0
            agg[1] += t0.valid or 0
            agg[2] += t0.invalid or 0
        assert dict(b_po_county) == dict(w_po_county), f"{label}: county postal turnout mismatch"
        b_po_buckets: dict[tuple[str, str], list[Unit]] = defaultdict(list)
        w_po_buckets: dict[tuple[str, str], list[Unit]] = defaultdict(list)
        for u in b_po:
            b_po_buckets[(ags8(u.area_key), norm_num(u.number, "postal"))].append(u)
        for u in w_po:
            w_po_buckets[(ags8(u.area_key), norm_num(u.number, "postal"))].append(u)
        po_pairs: list[tuple[Unit, Unit]] = []
        b_po_rem: list[Unit] = []
        w_po_rem: list[Unit] = []
        for k, b_list in b_po_buckets.items():
            w_list = w_po_buckets.get(k, [])
            if len(b_list) == 1 and len(w_list) == 1:
                po_pairs.append((b_list[0], w_list[0]))
            else:
                b_po_rem.extend(b_list)
        for k, w_list in w_po_buckets.items():
            b_list = b_po_buckets.get(k, [])
            if not (len(b_list) == 1 and len(w_list) == 1):
                w_po_rem.extend(w_list)
        w_rem: dict[tuple[str, int | None, int | None, int | None], list[Unit]] = defaultdict(list)
        for u in w_po_rem:
            c0 = u.contests[0].turnout
            w_rem[(ags8(u.area_key)[:5], c0.voters, c0.valid, c0.invalid)].append(u)
        for u in b_po_rem:
            c0 = u.contests[0].turnout
            sig = (ags8(u.area_key)[:5], c0.voters, c0.valid, c0.invalid)
            assert w_rem[sig], f"{label}: unmatched BWL postal unit {u.area_key}/{u.number}"
            po_pairs.append((u, w_rem[sig].pop(0)))

        all_pairs = [(b_bb[k], w_bb[k]) for k in w_bb] + po_pairs
        t_diffs = 0
        p_diffs = 0
        bb_bwl_zero_wsh_absent = 0
        bb_wsh_zero_bwl_absent = 0
        for bu, wu in all_pairs:
            bc_by = {uc.contest_kind: uc for uc in bu.contests}
            wc_by = {uc.contest_kind: uc for uc in wu.contests}
            assert set(bc_by) == set(wc_by)
            for ckind in bc_by:
                bc, wc = bc_by[ckind], wc_by[ckind]
                for field in ("entitled", "voters", "invalid", "valid"):
                    if getattr(bc.turnout, field) != getattr(wc.turnout, field):
                        t_diffs += 1
                bv: dict[str, int] = defaultdict(int)
                for v in bc.votes:
                    bv[b_opts[(ckind, v.option_position)]] += v.votes or 0
                wv: dict[str, int] = defaultdict(int)
                for v in wc.votes:
                    wv[w_opts[(ckind, v.option_position)]] += v.votes or 0
                for party in set(bv) | set(wv):
                    b_val, w_val = bv.get(party, 0), wv.get(party, 0)
                    if b_val != w_val:
                        p_diffs += 1
                    elif bu.kind == "ballot_box":
                        if party in bv and party not in wv and b_val == 0:
                            bb_bwl_zero_wsh_absent += 1
                        elif party in wv and party not in bv and w_val == 0:
                            bb_wsh_zero_bwl_absent += 1
        assert t_diffs == expected_t_diffs, (
            f"{label}: turnout diffs {t_diffs} != {expected_t_diffs}"
        )
        assert p_diffs == 0, f"{label}: party vote diffs {p_diffs} != 0"
        expected_bb_zero_absent = {
            "federal-2021": 127664,
            "federal-2025": 85135,
            "europe-2024": 2457,
        }
        assert bb_bwl_zero_wsh_absent == expected_bb_zero_absent[label], (
            f"{label}: BWL=0 vs WSH=absent count {bb_bwl_zero_wsh_absent}"
        )
        assert bb_wsh_zero_bwl_absent == 0, (
            f"{label}: unexpected WSH=0 vs BWL=absent count {bb_wsh_zero_bwl_absent}"
        )
