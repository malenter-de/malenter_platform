"""Real-archive proof tests for Malente elections (1954–2025, 61 official elections).

Skipped when ``ELECTION_FILES_FEDERAL_ARCHIVE`` (and for the full 61-election
freeze, the state, local, GERDA and Statistische Bibliothek archive environment
variables) are unset. When set, freezes ``instances/malente`` against all eight
real archives, verifies every frozen JSON file against
``spec/api/wahlen.openapi.yaml``, proves byte-identical determinism, and checks
every municipality total and printed share against
``docs/research/elections-2026-12.md`` and the archived files.
"""

from __future__ import annotations

import importlib
import json
import sys
import time
from pathlib import Path

import pytest

from malenter.freeze import ContractValidator
from wahlen.freeze import freeze_instance

sys.path.insert(0, str(Path(__file__).resolve().parent))
_hist = importlib.import_module("_malente_archive_history")

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
RESEARCH_NOTE = REPO_ROOT / "docs" / "research" / "elections-2026-12.md"
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"
MALENTE_ARS = "010550028028"


_TOP_OPS = {
    "turnout.json": ("getTurnoutHistory", "turnout"),
    "places.json": ("listPlaces", "places"),
    "coming.json": ("getComingElections", "coming"),
    "council.json": ("getCouncil", "council"),
    "direct-votes.json": ("getDirectVotes", "direct-votes"),
}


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
        elif path.parent == base and path.name in _TOP_OPS:
            op, sub = _TOP_OPS[path.name]
            addr = f"/v1/elections/{MALENTE_ARS}/{sub}"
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
    statistik_nord_archive: Path,
    wahlen_sh_archive: Path,
    kreis_oh_archive: Path,
    kreis_ploen_archive: Path,
    malente_archive: Path,
    gerda_archive: Path,
    statistische_bibliothek_archive: Path,
    bundeswahlleiterin_laender_archive: Path,
    tmp_path: Path,
    wahlen_validator: ContractValidator,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _ = sandbox_worker_if_no_bwrap
    archives = {
        "bundeswahlleiterin": federal_archive,
        "bundeswahlleiterin_laender": bundeswahlleiterin_laender_archive,
        "statistik_nord": statistik_nord_archive,
        "wahlen_sh": wahlen_sh_archive,
        "kreis_oh": kreis_oh_archive,
        "kreis_ploen": kreis_ploen_archive,
        "malente_de": malente_archive,
        "gerda": gerda_archive,
        "statistische_bibliothek": statistische_bibliothek_archive,
    }
    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"

    started = time.monotonic()
    written1 = freeze_instance(MALENTE_INSTANCE, archives, out1)
    assert time.monotonic() - started < 180.0
    written2 = freeze_instance(MALENTE_INSTANCE, archives, out2)

    # 61 elections + 6 histories + 9 places + 7 top-level files = 83 JSON files
    assert len(written1) == 83
    assert [p.relative_to(out1) for p in written1] == [p.relative_to(out2) for p in written2]
    for p1, p2 in zip(written1, written2, strict=True):
        assert p1.read_bytes() == p2.read_bytes()

    _validate_all_frozen_files(out1, wahlen_validator)

    expected = _hist.expected_vote_elections(RESEARCH_NOTE)
    base = out1 / "v1" / "elections" / MALENTE_ARS

    coming = json.loads((base / "coming.json").read_text(encoding="utf-8"))
    assert len(coming["coming"]) == 6
    council = json.loads((base / "council.json").read_text(encoding="utf-8"))
    assert council["seats"]["total"] == 25
    assert council["seats"]["majority"] == 13
    assert len(council["members"]) == 25
    _hist.assert_historical_report_elections(base)
    direct_votes = json.loads((base / "direct-votes.json").read_text(encoding="utf-8"))
    assert len(direct_votes["votes"]) == 3
    assert direct_votes["petitions"] == []
    assert len(direct_votes["rules"]) == 2

    municipality_only = {
        "bundestagswahl-1972",
        "bundestagswahl-1976",
        "bundestagswahl-1980",
        "europawahl-1984",
        "europawahl-1989",
        "europawahl-1994",
        "europawahl-1999",
        "europawahl-2004",
        "landtagswahl-1954",
        "landtagswahl-1979",
        "landtagswahl-1983",
        "landtagswahl-1987",
        "landtagswahl-1988",
        "landtagswahl-1992",
        "kreiswahl-1974",
        "kreiswahl-1978",
        "kreiswahl-1982",
        "kreiswahl-1986",
        "kreiswahl-1990",
        "kreiswahl-1994",
        "kreiswahl-1998",
        "kreiswahl-2003",
        "gemeindewahl-2008",
    }
    unresolved_places = {"bundestagswahl-1990"}
    uncompared_ref_slugs = {
        "landtagswahl-1954",
        "landtagswahl-2022",
    }
    accepted_failed_ref_slugs = {"bundestagswahl-1987"}
    for slug, (exp_ent, exp_vot, exp_val) in expected.items():
        detail = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        lead = next(c for c in detail["result"] if c["leads"])
        t = lead["turnout"]
        assert (t["entitled"], t["voters"], t["valid"]) == (exp_ent, exp_vot, exp_val), slug
        uncompared = {c["name"] for c in detail["checks"] if c.get("status") == "not_compared"}
        assert uncompared == (
            {"reference_official_total"} if slug in uncompared_ref_slugs else set()
        ), slug
        accepted_failed = {
            c["name"]
            for c in detail["checks"]
            if c.get("status") == "failed" and c["passed"] is False and c.get("reason") is not None
        }
        assert accepted_failed == (
            {"reference_official_total"} if slug in accepted_failed_ref_slugs else set()
        ), slug
        assert all(
            c["passed"] is True
            for c in detail["checks"]
            if c["name"] not in uncompared and c["name"] not in accepted_failed
        ), slug
        if slug in municipality_only:
            assert detail["election"]["coverage"] == "municipality", slug
            assert detail["places"] == [], slug
        elif slug in unresolved_places:
            assert detail["election"]["coverage"] == "districts", slug
            assert detail["places"] == [], slug
        else:
            assert detail["election"]["coverage"] == "districts", slug
            assert len(detail["places"]) == 9, slug

    # Historical Bundestag 1980-1998 checks: postal totals, no second_source, first-vote availability,
    # CDU/CSU -> cdu, date-scoped DIE GRAUEN / FRAUEN, historical Germany scope notes, comparisons.
    expected_postal_1980_1998 = {
        "bundestagswahl-1980": 793,
        "bundestagswahl-1983": 790,
        "bundestagswahl-1987": 749,
        "bundestagswahl-1990": 633,
        "bundestagswahl-1994": 1035,
        "bundestagswahl-1998": 1020,
    }
    prev_slug_map = {
        "bundestagswahl-1980": None,
        "bundestagswahl-1983": "bundestagswahl-1980",
        "bundestagswahl-1987": "bundestagswahl-1983",
        "bundestagswahl-1990": "bundestagswahl-1987",
        "bundestagswahl-1994": "bundestagswahl-1990",
        "bundestagswahl-1998": "bundestagswahl-1994",
        "bundestagswahl-2002": "bundestagswahl-1998",
    }
    for slug, exp_postal in expected_postal_1980_1998.items():
        detail = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        assert not any(c["name"] == "second_source" for c in detail["checks"]), slug
        if slug == "bundestagswahl-1990":
            assert not any(c["name"] == "places_complete" for c in detail["checks"]), slug
        notes_de = " ".join(n["de"] for n in detail.get("notes", []))
        notes_en = " ".join(n["en"] for n in detail.get("notes", []))
        assert "Bundesarchiv" not in notes_de, slug
        assert "zweite amtliche Datei" in notes_de and "No second official file" in notes_en, slug
        lead = next(c for c in detail["result"] if c["leads"])
        bb = next(c for c in detail["ballot_box_result"] if c["leads"])
        assert lead["turnout"]["voters"] - bb["turnout"]["voters"] == exp_postal, slug
        has_first = any(c["kind"] == "first_vote" for c in detail["result"])
        assert has_first == (slug != "bundestagswahl-1987"), slug
        for pl in detail["places"]:
            assert not any(c["kind"] == "first_vote" for c in pl["contests"]), slug
        cdu = next(o for o in lead["options"] if o["party_key"] == "cdu")
        assert cdu["comparison"]["with"] == prev_slug_map[slug], slug
        assert cdu["against"][0]["area_key"] == "000000000000", slug
        assert cdu["against"][0]["name"] == "CDU/CSU", slug
        ref_en = (detail["references"][0].get("reason") or {}).get("en", "")
        if slug in ("bundestagswahl-1980", "bundestagswahl-1983", "bundestagswahl-1987"):
            assert "ten West German states" in ref_en, slug
        elif slug == "bundestagswahl-1990":
            assert "separate five-percent thresholds" in ref_en, slug

    btw87 = json.loads(
        (base / "elections" / "bundestagswahl-1987.json").read_text(encoding="utf-8")
    )
    assert any(
        o["party_key"] == "frauenpartei" and o["votes"] == 13 for o in btw87["result"][0]["options"]
    )
    btw90 = json.loads(
        (base / "elections" / "bundestagswahl-1990.json").read_text(encoding="utf-8")
    )
    assert any(
        o["party_key"] == "graue" and o["votes"] == 40 for o in btw90["result"][0]["options"]
    )
    btw02 = json.loads(
        (base / "elections" / "bundestagswahl-2002.json").read_text(encoding="utf-8")
    )
    cdu02 = next(o for o in btw02["result"][0]["options"] if o["party_key"] == "cdu")
    assert cdu02["comparison"]["with"] == "bundestagswahl-1998"

    # Second-source checks: full pass on 2021/2024/2025, partial with bilingual reason on 2017/2018
    for slug in ("bundestagswahl-2021", "europawahl-2024", "bundestagswahl-2025"):
        detail = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        sec_chk = next(c for c in detail["checks"] if c["name"] == "second_source")
        assert sec_chk["passed"] is True and sec_chk.get("status") is None, slug
        assert len(detail["sources"]) == 2, slug
    for slug in ("landtagswahl-2012", "kreiswahl-2013", "landtagswahl-2017", "gemeindewahl-2018"):
        detail = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        sec_chk = next(c for c in detail["checks"] if c["name"] == "second_source")
        assert sec_chk["passed"] is True and sec_chk["status"] == "partial", slug
        assert sec_chk["reason"]["de"] and sec_chk["reason"]["en"], slug
        assert len(detail["sources"]) == 2, slug

    expected_gerda_channels = {
        "kreiswahl-1994": "transcribed",
        "landtagswahl-1996": "mirror",
        "kreiswahl-1998": "transcribed",
        "landtagswahl-2000": "mirror",
        "kreiswahl-2003": "transcribed",
        "landtagswahl-2012": "mirror",
        "kreiswahl-2013": "mirror",
    }
    for slug, exp_channel in expected_gerda_channels.items():
        detail = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        prim_src = next(s for s in detail["sources"] if s["role"] == "primary")
        assert prim_src["channel"] == exp_channel, slug
        assert "GERDA" in prim_src["note"]["de"] and "5d042a48" in prim_src["note"]["en"], slug

    # State 2012: all 9 places keep basis='all'; Nüchel withholds turnout alone, shares stay live.
    ltw12 = json.loads((base / "elections" / "landtagswahl-2012.json").read_text(encoding="utf-8"))
    assert all(p["basis"] == "all" for p in ltw12["places"])
    nue12 = next(p for p in ltw12["places"] if p["slug"] == "nuechel")
    assert nue12["contests"][0]["turnout"]["turnout_percent"] is None
    assert all(o["share_percent"] is not None for o in nue12["contests"][0]["options"])
    assert nue12["contests"][0]["options"][0]["comparison"]["with"] == "landtagswahl-2009"

    # Municipal 2008 printed shares & 27 seats
    gw08 = json.loads((base / "elections" / "gemeindewahl-2008.json").read_text(encoding="utf-8"))
    assert gw08["seats"]["total"] == 27
    assert [
        (o["printed_name"], o["votes"], o["share_percent"]) for o in gw08["result"][0]["options"]
    ] == [
        ("CDU", 1875, 41.2),
        ("SPD", 1097, 24.1),
        ("FDP", 474, 10.4),
        ("FWM", 439, 9.7),
        ("GRÜNE", 352, 7.7),
        ("UMB", 311, 6.8),
    ]

    # Municipal 2018 PDF primary (printed shares + 9 places) + Statistikamt Nord seats & final status
    gw18 = json.loads((base / "elections" / "gemeindewahl-2018.json").read_text(encoding="utf-8"))
    assert gw18["election"]["result_status"] == "final"
    assert gw18["result"][0]["votes_per_voter"] == 1
    assert gw18["result"][0]["turnout"]["basis"] == "all"
    assert gw18["result"][0]["turnout"]["turnout_percent"] == 46.7
    assert [
        (o["printed_name"], o["votes"], o["share_percent"]) for o in gw18["result"][0]["options"]
    ] == [
        ("CDU", 1311, 30.9),
        ("SPD", 901, 21.2),
        ("FWM", 672, 15.8),
        ("GRÜNE", 520, 12.2),
        ("FDP", 456, 10.7),
        ("Bürger-innen für Malente", 386, 9.1),
    ]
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

    # Mayoral 2016 (preliminary, first ballot) and 2022 (final, printed shares)
    bm16 = json.loads(
        (base / "elections" / "buergermeisterwahl-2016.json").read_text(encoding="utf-8")
    )
    assert bm16["election"]["result_status"] == "preliminary"
    assert bm16["election"]["round"] == 1
    assert any("Summe" in n["de"] for n in bm16.get("notes", []))
    assert [
        (o["printed_name"], o["votes"], o["share_percent"]) for o in bm16["result"][0]["options"]
    ] == [
        ("Rönck, Tanja", 2304, 48.4),
        ("Witt, Christian", 952, 20.0),
        ("Meyer, Jörg", 896, 18.8),
        ("Salomon, Hans-Werner", 612, 12.8),
    ]
    bm22 = json.loads(
        (base / "elections" / "buergermeisterwahl-2022.json").read_text(encoding="utf-8")
    )
    assert bm22["election"]["result_status"] == "final"
    assert [
        (o["printed_name"], o["votes"], o["share_percent"]) for o in bm22["result"][0]["options"]
    ] == [
        ("Godow", 3239, 60.0),
        ("Rönck", 2159, 40.0),
    ]

    gw23 = json.loads((base / "elections" / "gemeindewahl-2023.json").read_text(encoding="utf-8"))
    assert gw23["result"][0]["votes_per_voter"] == 1
    assert gw23["seats"] is not None
    assert gw23["seats"]["total"] == 25
    assert gw23["seats"]["majority"] == 13
    assert [(g["name"], g["party_key"], g["seats"]) for g in gw23["seats"]["groups"]] == [
        ("CDU", "cdu", 11),
        ("SPD", "spd", 6),
        ("FWM", "fwm", 3),
        ("für Malente", "fuer-malente", 3),
        ("FDP", "fdp", 2),
    ]
    gw23_keys = {o["party_key"] for o in gw23["result"][0]["options"]}
    assert {"cdu", "spd", "fdp", "fwm", "fuer-malente"} <= gw23_keys
    assert "buerger-innen-fuer-malente" not in gw23_keys

    # County elections carry title + note and no seats
    for slug in ("kreiswahl-2008", "kreiswahl-2013", "kreiswahl-2018", "kreiswahl-2023"):
        kw = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        assert kw["seats"] is None, slug
        assert "Anteil Malente" in kw["election"]["title"]["de"], slug
        assert "Malente share" in kw["election"]["title"]["en"], slug
        assert kw.get("notes") and "Kreistag" in kw["notes"][0]["de"], slug

    # Timmdorf has 30 district elections (all 36 except btw1980, btw1990, kw1994/1998/2003 and gw2008)
    timmdorf = json.loads((base / "places" / "timmdorf.json").read_text(encoding="utf-8"))
    assert len(timmdorf["membership"]) == 30
    fed_kind = next(k for k in timmdorf["kinds"] if k["kind"] == "federal")
    cdu_fed_pts = next(s["points"] for s in fed_kind["series"] if s["party"]["key"] == "cdu")
    assert [p["election"] for p in cdu_fed_pts[:5]] == [
        "bundestagswahl-1983",
        "bundestagswahl-1987",
        "bundestagswahl-1994",
        "bundestagswahl-1998",
        "bundestagswahl-2002",
    ]
    assert [p["joined"] for p in cdu_fed_pts[:5]] == [False, True, False, True, True]
    assert "1990" in cdu_fed_pts[2]["break_reason"]["en"]
    cdu_fed_first = next(
        s["points"]
        for s in fed_kind["series"]
        if s["party"]["key"] == "cdu" and s["contest"] == "first_vote"
    )
    assert cdu_fed_first[0]["election"] == "bundestagswahl-2002"
    assert "1983" in cdu_fed_first[0]["comparison"]["reason"]["de"]
    assert "2002" in cdu_fed_first[0]["comparison"]["reason"]["en"]
    assert all(
        isinstance(m["evidence"], dict) and m["evidence"]["de"] for m in timmdorf["membership"]
    )
    state_kind = next(k for k in timmdorf["kinds"] if k["kind"] == "state")
    assert {s["contest"] for s in state_kind["series"]} == {"second_vote", "first_vote"}
    cdu_state_pts = next(
        s["points"]
        for s in state_kind["series"]
        if s["party"]["key"] == "cdu" and s["contest"] == "second_vote"
    )
    assert [p["election"] for p in cdu_state_pts] == [
        "landtagswahl-1996",
        "landtagswahl-2000",
        "landtagswahl-2005",
        "landtagswahl-2009",
        "landtagswahl-2012",
        "landtagswahl-2017",
        "landtagswahl-2022",
    ]
    assert [p["basis"] for p in cdu_state_pts] == [
        "all",
        "all",
        "all",
        "all",
        "all",
        "ballot_box",
        "all",
    ]
    assert [p["joined"] for p in cdu_state_pts] == [False, True, True, True, True, False, False]

    # Statewide Schleswig-Holstein references on all 13 state elections, CDU vs CDU, single->second_vote
    state_slugs = (
        "landtagswahl-1954",
        "landtagswahl-1979",
        "landtagswahl-1983",
        "landtagswahl-1987",
        "landtagswahl-1988",
        "landtagswahl-1992",
        "landtagswahl-1996",
        "landtagswahl-2000",
        "landtagswahl-2005",
        "landtagswahl-2009",
        "landtagswahl-2012",
        "landtagswahl-2017",
        "landtagswahl-2022",
    )
    for slug in state_slugs:
        st_el = json.loads((base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        assert st_el["references_reason"] is None, slug
        assert len(st_el["references"]) == 1, slug
        assert st_el["references"][0]["area"]["level"] == "state", slug
        assert st_el["references"][0]["area"]["key"] == "010000000000", slug
        if slug == "landtagswahl-1954":
            ref_to = st_el["references"][0]["result"][0]["turnout"]
            assert ref_to["basis"] == "unknown"
            assert ref_to["turnout_percent"] is None
            ref_reason = st_el["references"][0]["reason"]
            assert ref_reason is not None and ref_reason["de"] and ref_reason["en"]
        lead_st = next(c for c in st_el["result"] if c["leads"])
        cdu_st = next(o for o in lead_st["options"] if o["party_key"] == "cdu")
        assert cdu_st["against"][0]["area_key"] == "010000000000", slug
        if lead_st["turnout"]["basis"] == "all":
            assert cdu_st["against"][0]["name"] == "CDU", slug
            assert cdu_st["against"][0]["reason"] is None, slug
        elif lead_st["turnout"]["basis"] == "without_postal":
            # 1979/1983 (without_postal) carry SH's official share with points=None and reason
            assert cdu_st["against"][0]["name"] == "CDU", slug
            assert cdu_st["against"][0]["share_percent"] is not None, slug
            assert cdu_st["against"][0]["points"] is None, slug
            assert cdu_st["against"][0]["reason"] is not None, slug
        else:
            # 1954 (unknown) keeps null name, share and points against SH
            assert cdu_st["against"][0]["name"] is None, slug
            assert cdu_st["against"][0]["share_percent"] is None, slug
            assert cdu_st["against"][0]["points"] is None, slug
            assert cdu_st["against"][0]["reason"] is not None, slug
    ltw96 = json.loads((base / "elections" / "landtagswahl-1996.json").read_text(encoding="utf-8"))
    assert ltw96["result"][0]["kind"] == "single"
    expected_cont_de = (
        "Bis 1996 hatte man eine Stimme, seit 2000 zwei. Verglichen wird mit der Zweitstimme."
    )
    assert any(n["de"] == expected_cont_de for n in ltw96.get("notes", []))
    ltw00 = json.loads((base / "elections" / "landtagswahl-2000.json").read_text(encoding="utf-8"))
    assert any(n["de"] == expected_cont_de for n in ltw00.get("notes", []))
    sec00 = next(c for c in ltw00["result"] if c["kind"] == "second_vote")
    assert next(o for o in sec00["options"] if o["party_key"] == "cdu")["comparison"]["with"] == (
        "landtagswahl-1996"
    )
    first00 = next(c for c in ltw00["result"] if c["kind"] == "first_vote")
    assert first00["options"][0]["comparison"]["with"] is None
    hist_state = json.loads((base / "history" / "state.json").read_text(encoding="utf-8"))
    assert any(n["de"] == expected_cont_de for n in hist_state.get("notes", []))
    assert {s["contest"] for s in hist_state["series"]} == {"second_vote", "first_vote"}
    hist_cdu_pts = next(
        s["points"]
        for s in hist_state["series"]
        if s["party"]["key"] == "cdu" and s["contest"] == "second_vote"
    )
    assert [p["source_contest"] for p in hist_cdu_pts[:7]] == ["single"] * 7
    assert "source_contest" not in hist_cdu_pts[7]
    assert len(hist_state["reference_series"]) == 1
    assert hist_state["reference_series"][0]["area"]["key"] == "010000000000"
    ref_cdu_pts = next(
        s["points"]
        for s in hist_state["reference_series"][0]["series"]
        if s["party"]["key"] == "cdu" and s["contest"] == "second_vote"
    )
    # Only elections whose municipality basis matches SH's 'all' basis (1987 onward) join reference_series
    assert [p["election"] for p in ref_cdu_pts] == list(state_slugs[3:])
    assert [p["source_contest"] for p in ref_cdu_pts[:4]] == ["single"] * 4
    assert "source_contest" not in ref_cdu_pts[4]
    assert any(n["de"] == expected_cont_de for n in state_kind.get("notes", []))
    assert cdu_state_pts[0]["source_contest"] == "single"
    assert "source_contest" not in cdu_state_pts[1]

    muni_kind = next(k for k in timmdorf["kinds"] if k["kind"] == "municipal_council")
    cdu_muni_pts = next(s["points"] for s in muni_kind["series"] if s["party"]["key"] == "cdu")
    assert [p["election"] for p in cdu_muni_pts] == ["gemeindewahl-2018", "gemeindewahl-2023"]
    assert [p["basis"] for p in cdu_muni_pts] == ["all", "all"]
    assert [p["joined"] for p in cdu_muni_pts] == [False, True]

    turnout = json.loads((base / "turnout.json").read_text(encoding="utf-8"))
    mayor_turnout = next(s for s in turnout["series"] if s["kind"] == "mayor")
    assert [p["election"] for p in mayor_turnout["points"]] == [
        "buergermeisterwahl-2016",
        "buergermeisterwahl-2022",
    ]
    assert [p["joined"] for p in mayor_turnout["points"]] == [False, False]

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
    _hist.assert_malente_election_note_kinds(base)
