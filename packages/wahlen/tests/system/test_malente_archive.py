"""Real-archive proof tests for Malente elections since 2000.

Skipped when ``ELECTION_FILES_FEDERAL_ARCHIVE`` is unset. When set, freezes
``instances/malente`` against the real Bundeswahlleiterin archive, verifies
every frozen JSON file against ``spec/api/wahlen.openapi.yaml``, proves
byte-identical determinism, and checks every municipality total against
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

_ROW_RE = re.compile(
    r"\{BWL\}/[^/]+/(?P<zip>[a-z0-9_]+\.zip)`\s*\|\s*read\s+"
    r"(?P<entitled>[\d,]+)\s*/\s*(?P<voters>[\d,]+)\s*/\s*(?P<valid>[\d,]+)"
)
_ZIP_TO_SLUG = {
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
}


def _expected_since_2000() -> dict[str, tuple[int, int, int]]:
    expected: dict[str, tuple[int, int, int]] = {}
    for line in RESEARCH_NOTE.read_text(encoding="utf-8").splitlines():
        match = _ROW_RE.search(line)
        if not match:
            continue
        slug = _ZIP_TO_SLUG.get(match.group("zip"))
        if slug is None:
            continue
        expected[slug] = (
            int(match.group("entitled").replace(",", "")),
            int(match.group("voters").replace(",", "")),
            int(match.group("valid").replace(",", "")),
        )
    assert len(expected) == 11
    return expected


@pytest.mark.timeout(120)
def test_malente_archive_freeze_matches_research_note_and_is_deterministic(
    federal_archive: Path,
    tmp_path: Path,
    wahlen_validator: ContractValidator,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _ = sandbox_worker_if_no_bwrap
    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"

    started = time.monotonic()
    written1 = freeze_instance(MALENTE_INSTANCE, federal_archive, out1)
    assert time.monotonic() - started < 120.0
    written2 = freeze_instance(MALENTE_INSTANCE, federal_archive, out2)

    assert len(written1) == 29
    assert [p.relative_to(out1) for p in written1] == [p.relative_to(out2) for p in written2]
    for p1, p2 in zip(written1, written2, strict=True):
        assert p1.read_bytes() == p2.read_bytes()

    expected = _expected_since_2000()
    base = out1 / "v1" / "elections" / MALENTE_ARS

    coming = json.loads((base / "coming.json").read_text(encoding="utf-8"))
    wahlen_validator.validate("getComingElections", f"/v1/elections/{MALENTE_ARS}/coming", coming)
    assert len(coming["coming"]) == 6

    council = json.loads((base / "council.json").read_text(encoding="utf-8"))
    wahlen_validator.validate("getCouncil", f"/v1/elections/{MALENTE_ARS}/council", council)
    assert council["seats"]["total"] == 25
    assert council["seats"]["majority"] == 13
    assert len(council["members"]) == 25

    direct_votes = json.loads((base / "direct-votes.json").read_text(encoding="utf-8"))
    wahlen_validator.validate(
        "getDirectVotes", f"/v1/elections/{MALENTE_ARS}/direct-votes", direct_votes
    )
    assert len(direct_votes["votes"]) == 3
    assert direct_votes["petitions"] == []
    assert len(direct_votes["rules"]) == 2

    for slug, (exp_ent, exp_vot, exp_val) in expected.items():
        detail = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        wahlen_validator.validate(
            "getElection", f"/v1/elections/{MALENTE_ARS}/elections/{slug}", detail
        )
        lead = next(c for c in detail["result"] if c["leads"])
        t = lead["turnout"]
        assert (t["entitled"], t["voters"], t["valid"]) == (exp_ent, exp_vot, exp_val), slug
        assert all(chk["passed"] for chk in detail["checks"]), slug
        assert len(detail["places"]) == 9, slug

    timmdorf = json.loads((base / "places" / "timmdorf.json").read_text(encoding="utf-8"))
    wahlen_validator.validate("getPlace", f"/v1/elections/{MALENTE_ARS}/places/timmdorf", timmdorf)
    assert len(timmdorf["membership"]) == 11
    assert all(m["comparable"] for m in timmdorf["membership"])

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
