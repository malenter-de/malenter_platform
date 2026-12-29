"""Targeted mutation-killing tests covering every rule of ``wahlen.findings`` (Review 1 Finding 4)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.checks import AcceptedCheck
from wahlen.findings import compute_contest_findings, compute_places_findings
from wahlen.model import BilingualText, ContestRow
from wahlen.parties import load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
    load_reference_registry,
)

pytestmark = pytest.mark.unit


def _one_place_cfg() -> PlacesConfig:
    return PlacesConfig(
        places=(
            PlaceDef(
                slug="mitte",
                name="Mitte",
                periods=(
                    PlacePeriod(
                        from_date=date(2010, 1, 1),
                        to_date=None,
                        numbers=("001",),
                        evidence=BilingualText(de="Bezirk 001.", en="District 001."),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )


def _make_places_two() -> PlacesConfig:
    return PlacesConfig(
        places=(
            PlaceDef(
                slug="altdorf",
                name="Altdorf",
                periods=(
                    PlacePeriod(
                        from_date=date(2015, 1, 1),
                        to_date=None,
                        numbers=("001",),
                        evidence=BilingualText(de="Bezirk 001.", en="District 001."),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
            PlaceDef(
                slug="neudorf",
                name="Neudorf",
                periods=(
                    PlacePeriod(
                        from_date=date(2015, 1, 1),
                        to_date=None,
                        numbers=("002",),
                        evidence=BilingualText(de="Bezirk 002.", en="District 002."),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )


def _opt_row(
    pk: str,
    name: str,
    votes: int,
    share: float,
    *,
    folded: bool = False,
    against: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "party_key": pk,
        "kind": "party",
        "printed_name": name,
        "printed_short": name,
        "votes": votes,
        "share_percent": share,
        "folded": folded,
        "comparison": {"with": None, "points": None, "votes": None, "reason": None},
        "against": [] if against is None else against,
    }


def _pl_c(a_v: int, b_v: int) -> dict[str, Any]:
    tot = a_v + b_v
    c = {
        "kind": "single",
        "leads": True,
        "votes_per_voter": 1,
        "turnout": {
            "basis": "all",
            "entitled": 200,
            "voters": tot,
            "valid": tot,
            "invalid": 0,
            "turnout_percent": 50.0,
        },
        "options": [
            _opt_row("a", "Alpha", a_v, round(a_v * 100 / tot, 1)),
            _opt_row("b", "Beta", b_v, round(b_v * 100 / tot, 1)),
        ],
    }
    c["findings"] = compute_contest_findings(c)
    return c


def test_places_findings_lowest_highest_ties_and_same_basis_figures(helpers: Any) -> None:
    """Kills mutants: lowest/highest swap, tie truncation, wrong basis for muni/ref, folded in spread."""
    detail_4 = {
        "result": [_pl_c(35, 65)],
        "ballot_box_result": [],
        "references": [],
        "places": [
            {"slug": "p1", "name": "P1", "basis": "all", "contests": [_pl_c(20, 80)]},
            {"slug": "p2", "name": "P2", "basis": "all", "contests": [_pl_c(20, 80)]},
            {"slug": "p3", "name": "P3", "basis": "all", "contests": [_pl_c(50, 50)]},
            {"slug": "p4", "name": "P4", "basis": "all", "contests": [_pl_c(50, 50)]},
        ],
    }
    pf4 = compute_places_findings(detail_4)[0]
    alpha_sp = next(p for p in pf4["parties"] if p["party_key"] == "a")
    assert [(x["slug"], x["share_percent"]) for x in alpha_sp["lowest"]] == [
        ("p1", 20.0),
        ("p2", 20.0),
    ]
    assert [(x["slug"], x["share_percent"]) for x in alpha_sp["highest"]] == [
        ("p3", 50.0),
        ("p4", 50.0),
    ]

    # 2. Pooled-postal election where ballot_box != total for BOTH municipality and reference,
    #    plus a folded party (FDP at 3%) that must NOT appear in places_findings[].parties.
    reg = load_party_registry()
    ref_area = load_reference_registry().country
    opts = (
        helpers.make_option(1, "CDU"),
        helpers.make_option(2, "SPD"),
        helpers.make_option(3, "FDP"),
    )
    # Places (ballot_box): altdorf CDU 30/100 (30%), neudorf CDU 50/100 (50%) -> ballot_box CDU = 80/200 = 40.0%.
    # Postal unit: CDU 70/100 -> total result CDU = 150/300 = 50.0% (DIFFERENT from ballot_box 40.0%!).
    # FDP: 3 + 3 + 3 = 9/300 = 3.0% (folded=True!).
    ref_all = ReferenceBasisInput(
        basis="all",
        districts=3,
        entitled=1000,
        entitled_with_card=0,
        voters=1000,
        voters_with_card=0,
        invalid=0,
        valid=1000,
        options=(
            ReferenceOptionInput(1, "CDU", "CDU", "list", 350),
            ReferenceOptionInput(2, "SPD", "SPD", "list", 620),
            ReferenceOptionInput(3, "FDP", "FDP", "list", 30),
        ),
    )
    ref_bb = ReferenceBasisInput(
        basis="ballot_box",
        districts=2,
        entitled=1000,
        entitled_with_card=0,
        voters=800,
        voters_with_card=0,
        invalid=0,
        valid=800,
        options=(
            ReferenceOptionInput(1, "CDU", "CDU", "list", 200),  # 25.0% != 35.0% all!
            ReferenceOptionInput(2, "SPD", "SPD", "list", 576),
            ReferenceOptionInput(3, "FDP", "FDP", "list", 24),
        ),
    )
    el = replace(
        helpers.make_election(
            "bundestagswahl-2025",
            kind="federal",
            election_date=date(2025, 2, 23),
            contests=(ContestRow(kind="second_vote", position=1, options=opts),),
            units=(
                helpers.make_unit(
                    "001",
                    contest_kind="second_vote",
                    entitled=200,
                    voters=100,
                    invalid=0,
                    valid=100,
                    votes=((1, 30), (2, 67), (3, 3)),
                ),
                helpers.make_unit(
                    "002",
                    contest_kind="second_vote",
                    entitled=200,
                    voters=100,
                    invalid=0,
                    valid=100,
                    votes=((1, 50), (2, 47), (3, 3)),
                ),
                helpers.make_unit(
                    "901",
                    kind="postal",
                    postal_mode="postal",
                    contest_kind="second_vote",
                    entitled=0,
                    voters=100,
                    invalid=0,
                    valid=100,
                    votes=((1, 70), (2, 27), (3, 3)),
                ),
            ),
        ),
        references=(
            ReferenceTotalInput(
                area=ref_area,
                election_kind="federal",
                election_date=date(2025, 2, 23),
                round=1,
                source_key="src-ref",
                sha256="b" * 64,
                result_status="final",
                contests=(
                    ReferenceContestInput(
                        contest_kind="second_vote",
                        contest_position=1,
                        bases=(ref_all, ref_bb),
                    ),
                ),
                notes=(),
                reader="test",
                filename="btw25.zip",
            ),
        ),
    )
    ars = "039990009030"
    data = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Spreadort", level="municipality"),
        elections=(el,),
        party_registry=reg,
        places_config=_make_places_two(),
        release=helpers.test_release,
        accepted_checks=(
            AcceptedCheck(
                election="bundestagswahl-2025",
                check="reference_official_total",
                reason=BilingualText(de="Test", en="Test"),
            ),
        ),
    )
    detail = get_election(data, ars, "bundestagswahl-2025")
    pf = detail["places_findings"][0]
    assert pf["basis"] == "ballot_box"
    # Folded FDP (3.0%) must NOT appear in spread parties.
    assert [p["party_key"] for p in pf["parties"]] == ["cdu", "spd"]
    cdu_sp = pf["parties"][0]
    assert [(x["slug"], x["share_percent"]) for x in cdu_sp["lowest"]] == [("altdorf", 30.0)]
    assert [(x["slug"], x["share_percent"]) for x in cdu_sp["highest"]] == [("neudorf", 50.0)]
    # Same-basis figures MUST come from ballot_box_result (40.0% muni, 25.0% ref), NOT total (50.0%, 35.0%)!
    assert cdu_sp["municipality"] == {"share_percent": 40.0, "votes": 80}
    assert cdu_sp["references"][0]["share_percent"] == 25.0
    assert cdu_sp["references"][0]["votes"] == 200


def test_against_threshold_exact_ranking_and_refused_gone(helpers: Any) -> None:
    """Kills mutants: 5% threshold on against, exact diff ranking via prev/ref contests, refused gone."""
    # 1. Small party (<5% here and there) has LARGER difference (+2.9 / -2.9) than major party (+1.0),
    #    yet MUST be excluded by the 5% threshold.
    c_thresh = {
        "kind": "second_vote",
        "leads": True,
        "votes_per_voter": 1,
        "turnout": {
            "basis": "all",
            "entitled": 2000,
            "voters": 1000,
            "valid": 1000,
            "invalid": 0,
            "turnout_percent": 50.0,
        },
        "options": [
            _opt_row(
                "major",
                "Major",
                300,
                30.0,
                against=[{"area_key": "R", "name": "Major", "share_percent": 29.0, "points": 1.0}],
            ),
            _opt_row(
                "tiny_pos",
                "TinyPos",
                30,
                3.0,
                folded=True,
                against=[{"area_key": "R", "name": "TinyPos", "share_percent": 0.1, "points": 2.9}],
            ),
            _opt_row(
                "tiny_neg",
                "TinyNeg",
                1,
                0.1,
                folded=True,
                against=[
                    {"area_key": "R", "name": "TinyNeg", "share_percent": 3.0, "points": -2.9}
                ],
            ),
        ],
    }
    ft = compute_contest_findings(c_thresh)
    assert ft is not None
    assert [x["option"]["party_key"] for x in ft["against"][0]["most_above"]] == ["major"]
    assert ft["against"][0]["most_below"] == []

    # 2. Through prepare_wahlen_data + get_election:
    #    - SPD ("SPD" > "CDU") has strictly larger exact gain (+10.34 vs +10.26, both printed +10.3)
    #      and strictly larger exact against diff (+2.34 vs +2.26, both printed +2.3) -> SPD MUST rank first!
    #    - Refused comparison (unknown -> all) with vanished 15% GRÜNE MUST produce gone == [].
    reg = load_party_registry()
    ref_area = load_reference_registry().country
    places_one = _one_place_cfg()
    opts = (
        helpers.make_option(1, "CDU"),
        helpers.make_option(2, "SPD"),
        helpers.make_option(3, "FDP"),
    )
    e1 = helpers.make_election(
        "bundestagswahl-2021",
        kind="federal",
        election_date=date(2021, 9, 26),
        contests=(ContestRow(kind="second_vote", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="second_vote",
                postal_mode="included",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 200), (2, 200), (3, 600)),
            ),
        ),
    )
    # e2 (valid=10000): CDU 3026 (+10.26 pp, printed +10.3), SPD 3034 (+10.34 pp, printed +10.3).
    # Reference (valid=10000): CDU 2800 (28.00% -> +2.26, printed +2.3), SPD 2800 (28.00% -> +2.34, printed +2.3).
    e2 = replace(
        helpers.make_election(
            "bundestagswahl-2025",
            kind="federal",
            election_date=date(2025, 2, 23),
            contests=(ContestRow(kind="second_vote", position=1, options=opts),),
            units=(
                helpers.make_unit(
                    "001",
                    contest_kind="second_vote",
                    postal_mode="included",
                    entitled=20000,
                    voters=10000,
                    invalid=0,
                    valid=10000,
                    votes=((1, 3026), (2, 3034), (3, 3940)),
                ),
            ),
        ),
        references=(
            ReferenceTotalInput(
                area=ref_area,
                election_kind="federal",
                election_date=date(2025, 2, 23),
                round=1,
                source_key="src-ref",
                sha256="c" * 64,
                result_status="final",
                contests=(
                    ReferenceContestInput(
                        contest_kind="second_vote",
                        contest_position=1,
                        bases=(
                            ReferenceBasisInput(
                                basis="all",
                                districts=10,
                                entitled=20000,
                                entitled_with_card=0,
                                voters=10000,
                                voters_with_card=0,
                                invalid=0,
                                valid=10000,
                                options=(
                                    ReferenceOptionInput(1, "CDU", "CDU", "list", 2800),
                                    ReferenceOptionInput(2, "SPD", "SPD", "list", 2800),
                                    ReferenceOptionInput(3, "FDP", "FDP", "list", 4400),
                                ),
                            ),
                        ),
                    ),
                ),
                notes=(),
                reader="test",
                filename="btw25.zip",
            ),
        ),
    )
    # Refused comparison (unknown -> all) with vanished 15% GRÜNE.
    gw1 = helpers.make_election(
        "gemeindewahl-2018",
        kind="municipal_council",
        election_date=date(2018, 5, 6),
        contests=(
            ContestRow(
                kind="single",
                position=1,
                options=(
                    helpers.make_option(1, "CDU"),
                    helpers.make_option(2, "GRÜNE"),
                ),
            ),
        ),
        units=(
            helpers.make_unit(
                "total",
                kind="total",
                contest_kind="single",
                postal_mode="unknown",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 85), (2, 15)),
            ),
        ),
    )
    gw2 = helpers.make_election(
        "gemeindewahl-2023",
        kind="municipal_council",
        election_date=date(2023, 5, 14),
        contests=(ContestRow(kind="single", position=1, options=(helpers.make_option(1, "CDU"),)),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 100),),
            ),
        ),
    )
    ars = "039990009031"
    data = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Exaktort", level="municipality"),
        elections=(e1, e2, gw1, gw2),
        party_registry=reg,
        places_config=places_one,
        release=helpers.test_release,
        accepted_checks=(
            AcceptedCheck(
                election="bundestagswahl-2025",
                check="reference_official_total",
                reason=BilingualText(de="Test", en="Test"),
            ),
        ),
    )
    d2 = get_election(data, ars, "bundestagswahl-2025")
    f2 = d2["result"][0]["findings"]
    # SPD MUST come before CDU despite alphabetical order, proving exact prev_contest & ref_contest ranking!
    assert [g["option"]["party_key"] for g in f2["largest_gain"]] == ["spd", "cdu"]
    assert [x["option"]["party_key"] for x in f2["against"][0]["most_above"]] == ["spd", "cdu"]
    # Refused comparison -> gone MUST be empty even though GRÜNE had 15% before.
    dgw2 = get_election(data, ars, "gemeindewahl-2023")
    assert dgw2["result"][0]["findings"]["change_state"] == "not_compared"
    assert dgw2["result"][0]["findings"]["gone"] == []
