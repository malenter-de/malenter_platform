"""Real-archive proof tests for Malente elections since 2002.

Skipped when ``ELECTION_FILES_FEDERAL_ARCHIVE`` (and for the full 20-election
freeze, ``ELECTION_FILES_STATISTIK_NORD_ARCHIVE`` and
``ELECTION_FILES_WAHLEN_SH_ARCHIVE``) are unset. When set, freezes
``instances/malente`` against all three real archives, verifies every frozen
JSON file against ``spec/api/wahlen.openapi.yaml``, proves byte-identical
determinism, and checks every municipality total against
``docs/research/elections-2026-12.md``.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest

from election_files import read_election_file, reading_from_json
from malenter.freeze import ContractValidator
from wahlen.cli import main as wahlen_main
from wahlen.freeze import freeze_instance
from wahlen.reader import read_election_file_sandboxed

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
RESEARCH_NOTE = REPO_ROOT / "docs" / "research" / "elections-2026-12.md"
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"
MALENTE_ARS = "010550028028"

_NUMS_RE = re.compile(
    r"read\s+(?P<entitled>[\d,]+)\s*/\s*(?P<voters>[\d,]+)\s*/\s*(?P<valid>[\d,]+)"
)
_FILE_TO_SLUG = {
    "btw02_wbz.zip": "bundestagswahl-2002",
    "btw05_wbz.zip": "bundestagswahl-2005",
    "btw09_wbz.zip": "bundestagswahl-2009",
    "btw13_wbz.zip": "bundestagswahl-2013",
    "btw17_wbz.zip": "bundestagswahl-2017",
    "btw21_wbz.zip": "bundestagswahl-2021",
    "btw25_wbz.zip": "bundestagswahl-2025",
    "ew09_wbz.zip": "europawahl-2009",
    "ew14_wbz.zip": "europawahl-2014",
    "ew19_wbz.zip": "europawahl-2019",
    "ew24_wbz.zip": "europawahl-2024",
    "Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx": "landtagswahl-2005",
    "DatenL2009Wb.xls": "landtagswahl-2009",
    "LTW2017_e_Inter_Down_5.xlsx": "landtagswahl-2017",
    "ltw_2022/ergebnis-download.csv": "landtagswahl-2022",
    "DatenK2008Wb.xls": "kreiswahl-2008",
    "SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_erg%C3%A4nzt.xlsx": "kreiswahl-2018",
    "ergebnis-download-kreiswahl.csv": "kreiswahl-2023",
    "Endg%C3%BCltige_Ergebnisse_Gemeindewahlen_SH_2018.xlsx": "gemeindewahl-2018",
    "grw/ergebnis-download-gemeindewahl.csv": "gemeindewahl-2023",
}


def _expected_all_20() -> dict[str, tuple[int, int, int]]:
    expected: dict[str, tuple[int, int, int]] = {}
    for line in RESEARCH_NOTE.read_text(encoding="utf-8").splitlines():
        nums = _NUMS_RE.search(line)
        if not nums:
            continue
        for token, slug in _FILE_TO_SLUG.items():
            if token in line:
                expected[slug] = (
                    int(nums.group("entitled").replace(",", "")),
                    int(nums.group("voters").replace(",", "")),
                    int(nums.group("valid").replace(",", "")),
                )
                break
    assert len(expected) == 20, f"expected 20 elections in research note, got {sorted(expected)}"
    return expected


def _validate_all_frozen_files(out_dir: Path, validator: ContractValidator) -> list[Path]:
    base = out_dir / "v1" / "elections" / MALENTE_ARS
    files = sorted(out_dir.rglob("*.json"))
    for path in files:
        rel = path.relative_to(out_dir).as_posix()
        payload = json.loads(path.read_text(encoding="utf-8"))
        if rel == "v1/elections.json":
            op, addr = "listElectionAreas", "/v1/elections"
        elif rel == f"v1/elections/{MALENTE_ARS}.json":
            op, addr = "getElections", f"/v1/elections/{MALENTE_ARS}"
        elif path == base / "turnout.json":
            op, addr = "getTurnoutHistory", f"/v1/elections/{MALENTE_ARS}/turnout"
        elif path == base / "places.json":
            op, addr = "listPlaces", f"/v1/elections/{MALENTE_ARS}/places"
        elif path == base / "coming.json":
            op, addr = "getComingElections", f"/v1/elections/{MALENTE_ARS}/coming"
        elif path == base / "council.json":
            op, addr = "getCouncil", f"/v1/elections/{MALENTE_ARS}/council"
        elif path == base / "direct-votes.json":
            op, addr = "getDirectVotes", f"/v1/elections/{MALENTE_ARS}/direct-votes"
        elif path.parent == base / "elections":
            op, addr = "getElection", f"/v1/elections/{MALENTE_ARS}/elections/{path.stem}"
        elif path.parent == base / "history":
            op, addr = "getHistory", f"/v1/elections/{MALENTE_ARS}/history/{path.stem}"
        elif path.parent == base / "places":
            op, addr = "getPlace", f"/v1/elections/{MALENTE_ARS}/places/{path.stem}"
        else:
            pytest.fail(f"Unexpected frozen file: {rel}")
        validator.validate(op, addr, payload)
    return files


@pytest.mark.timeout(240)
def test_malente_archive_freeze_matches_research_note_and_is_deterministic(
    federal_archive: Path,
    optional_state_archives: tuple[Path, Path] | None,
    tmp_path: Path,
    wahlen_validator: ContractValidator,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _ = sandbox_worker_if_no_bwrap
    if optional_state_archives is None:
        pytest.skip(
            "ELECTION_FILES_STATISTIK_NORD_ARCHIVE and ELECTION_FILES_WAHLEN_SH_ARCHIVE "
            "must both be set for the full 20-election Malente freeze"
        )
    sn_archive, wsh_archive = optional_state_archives
    archives = {
        "bundeswahlleiterin": federal_archive,
        "statistik_nord": sn_archive,
        "wahlen_sh": wsh_archive,
    }
    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"

    started = time.monotonic()
    written1 = freeze_instance(MALENTE_INSTANCE, archives, out1)
    assert time.monotonic() - started < 180.0
    written2 = freeze_instance(MALENTE_INSTANCE, archives, out2)

    # 20 elections + 5 histories + 9 places + 7 top-level files = 41 JSON files
    assert len(written1) == 41
    assert [p.relative_to(out1) for p in written1] == [p.relative_to(out2) for p in written2]
    for p1, p2 in zip(written1, written2, strict=True):
        assert p1.read_bytes() == p2.read_bytes()

    _validate_all_frozen_files(out1, wahlen_validator)

    expected = _expected_all_20()
    base = out1 / "v1" / "elections" / MALENTE_ARS

    coming = json.loads((base / "coming.json").read_text(encoding="utf-8"))
    assert len(coming["coming"]) == 6
    council = json.loads((base / "council.json").read_text(encoding="utf-8"))
    assert council["seats"]["total"] == 25
    assert council["seats"]["majority"] == 13
    assert len(council["members"]) == 25
    direct_votes = json.loads((base / "direct-votes.json").read_text(encoding="utf-8"))
    assert len(direct_votes["votes"]) == 3
    assert direct_votes["petitions"] == []
    assert len(direct_votes["rules"]) == 2

    for slug, (exp_ent, exp_vot, exp_val) in expected.items():
        detail = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        lead = next(c for c in detail["result"] if c["leads"])
        t = lead["turnout"]
        assert (t["entitled"], t["voters"], t["valid"]) == (exp_ent, exp_vot, exp_val), slug
        assert all(chk["passed"] is True for chk in detail["checks"]), slug
        if slug == "gemeindewahl-2018":
            assert detail["election"]["coverage"] == "municipality"
            assert detail["places"] == []
        else:
            assert len(detail["places"]) == 9, slug

    # Req 2: second_source check passed on 2021 federal, 2024 European, 2025 federal
    for slug in ("bundestagswahl-2021", "europawahl-2024", "bundestagswahl-2025"):
        detail = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        sec_chk = next(c for c in detail["checks"] if c["name"] == "second_source")
        assert sec_chk["passed"] is True, slug
        assert len(detail["sources"]) == 2, slug

    # Req 4: municipal 2018 seats (regular=23, total=28, women/men) & 2023 no computed seats
    gw18 = json.loads((base / "elections" / "gemeindewahl-2018.json").read_text(encoding="utf-8"))
    assert gw18["result"][0]["votes_per_voter"] == 1
    assert gw18["seats"]["regular"] == 23
    assert gw18["seats"]["total"] == 28
    seats_by_key = {g["party_key"]: g for g in gw18["seats"]["groups"]}
    assert (seats_by_key["cdu"]["women"], seats_by_key["cdu"]["men"]) == (2, 7)
    assert (seats_by_key["spd"]["women"], seats_by_key["spd"]["men"]) == (4, 2)
    assert (seats_by_key["fwm"]["women"], seats_by_key["fwm"]["men"]) == (1, 3)
    assert (
        seats_by_key["buerger-innen-fuer-malente"]["women"],
        seats_by_key["buerger-innen-fuer-malente"]["men"],
    ) == (1, 2)

    gw23 = json.loads((base / "elections" / "gemeindewahl-2023.json").read_text(encoding="utf-8"))
    assert gw23["result"][0]["votes_per_voter"] == 1
    assert gw23["seats"] is None
    gw23_keys = {o["party_key"] for o in gw23["result"][0]["options"]}
    assert {"cdu", "spd", "fdp", "fwm", "fuer-malente"} <= gw23_keys
    assert "buerger-innen-fuer-malente" not in gw23_keys

    # Req 5: county elections carry title + note and no seats
    for slug in ("kreiswahl-2008", "kreiswahl-2018", "kreiswahl-2023"):
        kw = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        assert kw["seats"] is None, slug
        assert "Anteil Malente" in kw["election"]["title"]["de"], slug
        assert "Malente share" in kw["election"]["title"]["en"], slug
        assert kw.get("notes") and "Kreistag" in kw["notes"][0]["de"], slug

    # Req 3 & 13: Timmdorf has 19 district elections (all 20 except gemeindewahl-2018)
    timmdorf = json.loads((base / "places" / "timmdorf.json").read_text(encoding="utf-8"))
    assert len(timmdorf["membership"]) == 19
    assert all(
        isinstance(m["evidence"], dict) and m["evidence"]["de"] for m in timmdorf["membership"]
    )
    state_kind = next(k for k in timmdorf["kinds"] if k["kind"] == "state")
    cdu_state_pts = next(s["points"] for s in state_kind["series"] if s["party"]["key"] == "cdu")
    assert [p["election"] for p in cdu_state_pts] == [
        "landtagswahl-2005",
        "landtagswahl-2009",
        "landtagswahl-2017",
        "landtagswahl-2022",
    ]
    assert [p["basis"] for p in cdu_state_pts] == ["all", "all", "ballot_box", "all"]
    assert [p["joined"] for p in cdu_state_pts] == [False, True, False, False]

    # Req 14: earlier printed_name carried on history and place series points
    hist_fed = json.loads((base / "history" / "federal.json").read_text(encoding="utf-8"))
    linke_fed = next(
        s
        for s in hist_fed["series"]
        if s["party"]["key"] == "die-linke" and s["contest"] == "second_vote"
    )
    by_el = {p["election"]: p["printed_name"] for p in linke_fed["points"]}
    assert by_el["bundestagswahl-2002"] == "PDS"
    assert by_el["bundestagswahl-2021"] is None

    # Guard published shares, turnout percentages, points and folded flags on 2025
    btw25 = json.loads(
        (base / "elections" / "bundestagswahl-2025.json").read_text(encoding="utf-8")
    )
    lead_25 = next(c for c in btw25["result"] if c["leads"])
    bb_25 = next(c for c in btw25["ballot_box_result"] if c["leads"])
    assert lead_25["turnout"]["turnout_percent"] == 81.7
    assert lead_25["turnout"]["with_card_percent"] == 23.7
    assert bb_25["turnout"]["ballot_box_percent"] == 59.3
    cdu_25 = next(o for o in lead_25["options"] if o["party_key"] == "cdu")
    assert (cdu_25["votes"], cdu_25["share_percent"], cdu_25["folded"]) == (2243, 30.7, False)
    assert cdu_25["comparison"]["points"] == 5.0
    small_25 = [o for o in lead_25["options"] if (o["share_percent"] or 0.0) < 5.0]
    assert small_25 and all(o["folded"] is True for o in small_25)


@pytest.mark.timeout(180)
def test_malente_archive_sandboxed_readings_equal_direct_readings(
    federal_archive: Path,
    optional_state_archives: tuple[Path, Path] | None,
    capsys: pytest.CaptureFixture[str],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Req. 4: sandboxed readings equal direct readings across federal and state archives."""
    _ = sandbox_worker_if_no_bwrap
    for rel in sorted(federal_archive.rglob("*.zip")):
        direct = read_election_file(rel, key=MALENTE_ARS)
        sandboxed = read_election_file_sandboxed(rel, key=MALENTE_ARS)
        assert sandboxed == direct, str(rel)

    if optional_state_archives is not None:
        sn, wsh = optional_state_archives
        state_files: list[tuple[Path, Path | None]] = [
            (
                sn
                / "landtag-2005/Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx",
                None,
            ),
            (sn / "landtag-2009/DatenL2009Wb.xls", None),
            (sn / "landtag-2017/LTW2017_e_Inter_Down_5.xlsx", None),
            (
                wsh / "landtag-2022/ergebnis-download.csv",
                wsh / "landtag-2022/Feldbezeichnungen_Ltw_SH_2022.xlsx",
            ),
            (sn / "kommunal-2008/DatenK2008Wb.xls", None),
            (
                sn / "kommunal-2018/SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_ergänzt.xlsx",
                None,
            ),
            (
                wsh / "kreiswahl-2023/ergebnis-download-kreiswahl.csv",
                wsh / "kreiswahl-2023/kreiswahlen_wahlvorschlaege_feldbezeichner.xlsx",
            ),
            (
                sn / "kommunal-2018/Endgültige_Ergebnisse_Gemeindewahlen_SH_2018.xlsx",
                None,
            ),
            (
                wsh / "gemeindewahl-2023/ergebnis-download-gemeindewahl.csv",
                wsh / "gemeindewahl-2023/gemeindewahlen_wahlvorschlaege_feldbezeichner.xlsx",
            ),
            (
                wsh / "bundestag-2021/ergebnis-download-bundestagswahl_2021_sh.csv",
                wsh / "bundestag-2021/feldbezeichner_btw21-sh.xlsx",
            ),
            (
                wsh / "bundestag-2025/ergebnis-download-bundestagswahl_2025_sh.csv",
                wsh / "bundestag-2025/feldbezeichner_btw25-sh.xlsx",
            ),
            (
                wsh / "europa-2024/ergebnis-download-europawahl_2024_sh.csv",
                wsh / "europa-2024/feldbezeichnungen_export_ew24_sh_gebiet_stand_14052024.xlsx",
            ),
        ]
        for fpath, comp in state_files:
            argv = ["read", str(fpath), "--key", MALENTE_ARS]
            if comp is not None:
                argv.extend(["--companion", str(comp)])
            rc = wahlen_main(argv)
            captured = capsys.readouterr()
            assert rc == 0, f"{fpath.name}: {captured.err}"
            cli_reading = reading_from_json(captured.out)
            direct_reading = read_election_file(fpath, key=MALENTE_ARS, companion=comp)
            assert cli_reading == direct_reading, fpath.name


@pytest.mark.timeout(300)
def test_malente_archive_unkeyed_federal_zips_match_direct_readings(
    federal_archive: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """M1: reading whole federal ZIPs without --key behind the sandbox equals direct reading."""
    _ = sandbox_worker_if_no_bwrap
    by_name = {p.name: p for p in federal_archive.rglob("*.zip")}
    for zip_name in ("btw25_wbz.zip", "ew24_wbz.zip"):
        assert zip_name in by_name, f"missing {zip_name} in {federal_archive}"
        zip_path = by_name[zip_name]
        direct = read_election_file(zip_path, key=None)
        sandboxed = read_election_file_sandboxed(zip_path, key=None)
        assert sandboxed == direct, zip_name
