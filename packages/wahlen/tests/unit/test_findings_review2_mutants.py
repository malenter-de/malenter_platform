"""Targeted mutation-killing tests for the rules named in Review 2 Finding 8."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_council, get_place, prepare_wahlen_data
from wahlen.council import CouncilConfig
from wahlen.findings import (
    compute_contest_findings,
    compute_folded_rest,
    compute_places_findings,
)
from wahlen.model import (
    BilingualText,
    ContestRow,
    OptionSeatRow,
    SeatAllocationRow,
    SeatGroupRow,
    SeatsRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig, UnresolvedElection

pytestmark = pytest.mark.unit


def _place_contest(basis: str, a_votes: int, valid: int, a_share: float) -> dict[str, Any]:
    b_votes = valid - a_votes
    b_share = round(100.0 - a_share, 1)
    c = {
        "kind": "single",
        "leads": True,
        "votes_per_voter": 1,
        "turnout": {
            "basis": basis,
            "entitled": valid * 2,
            "voters": valid,
            "valid": valid,
            "invalid": 0,
            "turnout_percent": 50.0,
        },
        "options": [
            {
                "party_key": "a",
                "kind": "list",
                "printed_name": "Alpha",
                "printed_short": "Alpha",
                "votes": a_votes,
                "share_percent": a_share,
                "folded": False,
                "comparison": {"with": None, "points": None, "votes": None, "reason": None},
                "against": [],
            },
            {
                "party_key": "b",
                "kind": "list",
                "printed_name": "Beta",
                "printed_short": "Beta",
                "votes": b_votes,
                "share_percent": b_share,
                "folded": False,
                "comparison": {"with": None, "points": None, "votes": None, "reason": None},
                "against": [],
            },
        ],
    }
    c["findings"] = compute_contest_findings(c)
    return c


def test_places_findings_mixed_bases_and_printed_share_ties() -> None:
    """Review 2 Finding 8: mixed place bases collapse to unknown; ties use printed share."""
    mixed = {
        "result": [_place_contest("all", 40, 100, 40.0)],
        "ballot_box_result": [_place_contest("ballot_box", 40, 100, 40.0)],
        "references": [],
        "places": [
            {
                "slug": "p1",
                "name": "P1",
                "basis": "all",
                "contests": [_place_contest("all", 30, 100, 30.0)],
            },
            {
                "slug": "p2",
                "name": "P2",
                "basis": "ballot_box",
                "contests": [_place_contest("ballot_box", 50, 100, 50.0)],
            },
        ],
    }
    pf_mixed = compute_places_findings(mixed)[0]
    assert pf_mixed["basis"] == "unknown"
    assert pf_mixed["parties"][0]["lowest"] == []
    assert pf_mixed["parties"][0]["highest"] == []
    assert pf_mixed["parties"][0]["municipality"] is None
    assert pf_mixed["parties"][0]["references"] == []

    # Different exact shares rounding to the same printed 1-decimal share must both appear in ties.
    tied = {
        "result": [_place_contest("all", 3500, 10000, 35.0)],
        "ballot_box_result": [],
        "references": [],
        "places": [
            {
                "slug": "p1",
                "name": "P1",
                "basis": "all",
                "contests": [_place_contest("all", 1996, 10000, 20.0)],
            },
            {
                "slug": "p2",
                "name": "P2",
                "basis": "all",
                "contests": [_place_contest("all", 2004, 10000, 20.0)],
            },
            {
                "slug": "p3",
                "name": "P3",
                "basis": "all",
                "contests": [_place_contest("all", 4996, 10000, 50.0)],
            },
            {
                "slug": "p4",
                "name": "P4",
                "basis": "all",
                "contests": [_place_contest("all", 5004, 10000, 50.0)],
            },
        ],
    }
    pf_tied = compute_places_findings(tied)[0]
    alpha_sp = next(p for p in pf_tied["parties"] if p["party_key"] == "a")
    assert [(x["slug"], x["share_percent"]) for x in alpha_sp["lowest"]] == [
        ("p1", 20.0),
        ("p2", 20.0),
    ]
    assert [(x["slug"], x["share_percent"]) for x in alpha_sp["highest"]] == [
        ("p4", 50.0),
        ("p3", 50.0),
    ]


def test_folded_rest_suppressed_shares_and_against_exact_five_percent_boundary() -> None:
    """Review 2 Finding 8: suppressed shares yield null folded share; 5.0% exact boundary qualifies."""
    no_comp = {"with": None, "points": None, "votes": None, "reason": None}
    suppressed = {
        "kind": "single",
        "leads": True,
        "votes_per_voter": 1,
        "turnout": {"basis": "ballot_box", "valid": 500, "voters": 500, "entitled": 1000},
        "options": [
            {
                "party_key": "a",
                "kind": "list",
                "printed_name": "Alpha",
                "printed_short": "Alpha",
                "votes": 485,
                "share_percent": None,
                "folded": False,
            },
            {
                "party_key": "b",
                "kind": "list",
                "printed_name": "Beta",
                "printed_short": "Beta",
                "votes": 10,
                "share_percent": None,
                "folded": True,
            },
            {
                "party_key": "c",
                "kind": "list",
                "printed_name": "Gamma",
                "printed_short": "Gamma",
                "votes": 5,
                "share_percent": None,
                "folded": True,
            },
        ],
    }
    assert compute_folded_rest(suppressed) == {"count": 2, "votes": 15, "share_percent": None}

    boundary = {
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
            {
                "party_key": "own5",
                "kind": "list",
                "printed_name": "OwnFive",
                "printed_short": "OwnFive",
                "votes": 50,
                "share_percent": 5.0,
                "folded": False,
                "comparison": no_comp,
                "against": [
                    {"area_key": "R", "name": "OwnFive", "share_percent": 2.0, "points": 3.0}
                ],
            },
            {
                "party_key": "ref5",
                "kind": "list",
                "printed_name": "RefFive",
                "printed_short": "RefFive",
                "votes": 20,
                "share_percent": 2.0,
                "folded": True,
                "comparison": no_comp,
                "against": [
                    {"area_key": "R", "name": "RefFive", "share_percent": 5.0, "points": -3.0}
                ],
            },
            {
                "party_key": "below",
                "kind": "list",
                "printed_name": "BelowFive",
                "printed_short": "BelowFive",
                "votes": 49,
                "share_percent": 4.9,
                "folded": True,
                "comparison": no_comp,
                "against": [
                    {"area_key": "R", "name": "BelowFive", "share_percent": 0.5, "points": 4.4}
                ],
            },
            {
                "party_key": "base",
                "kind": "list",
                "printed_name": "Base",
                "printed_short": "Base",
                "votes": 881,
                "share_percent": 88.1,
                "folded": False,
                "comparison": no_comp,
                "against": [
                    {"area_key": "R", "name": "Base", "share_percent": 88.1, "points": 0.0}
                ],
            },
        ],
    }
    fb = compute_contest_findings(boundary)
    assert fb is not None
    assert [x["option"]["party_key"] for x in fb["against"][0]["most_above"]] == ["own5"]
    assert [x["option"]["party_key"] for x in fb["against"][0]["most_below"]] == ["ref5"]


def test_earlier_council_second_source_url_and_unresolved_place_comparison_reason(
    helpers: Any,
) -> None:
    """Review 2 Finding 8: earlier council cites second-source seat URL; unresolved place date gives its reason."""
    reg = load_party_registry()
    unres_reason = BilingualText(
        de="Bezirksnummern 2021 nicht eindeutig zuordenbar.",
        en="2021 polling district numbers cannot be mapped unambiguously.",
    )
    places_cfg = PlacesConfig(
        places=(
            PlaceDef(
                slug="mitte",
                name="Mitte",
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
        ),
        unresolved=(UnresolvedElection(election="bundestagswahl-2021", reason=unres_reason),),
    )
    opts = (helpers.make_option(1, "CDU"), helpers.make_option(2, "SPD"))

    primary_url = "https://primary.example.invalid/gw18.pdf"
    second_url = "https://second.example.invalid/gw18-seats.xlsx"
    sec_src = SourceMeta(
        id="gw18-sec",
        publisher="Statistikamt",
        title="GW 2018 Sitze",
        official_url=second_url,
        sha256="d" * 64,
        retrieved_on=date(2026, 12, 28),
        licence="DL-DE-BY-2.0",
        channel="official",
        role="second_source",
    )
    sec_unit = UnitRow(
        area_key="total",
        number="total",
        printed_name="Gesamt",
        kind="total",
        postal_mode="included",
        source_ref="row 1",
        contests=(
            UnitContestRow(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 60), VoteRow(2, 40)),
                seats=SeatAllocationRow(
                    regular=5,
                    awarded=5,
                    options=(OptionSeatRow(1, seats=3), OptionSeatRow(2, seats=2)),
                ),
            ),
        ),
    )
    gw18_base = helpers.make_election(
        "gemeindewahl-2018",
        kind="municipal_council",
        election_date=date(2018, 5, 6),
        contests=(ContestRow(kind="single", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
            ),
        ),
    )
    gw18 = replace(
        gw18_base,
        sources=(replace(gw18_base.sources[0], official_url=primary_url),),
        second_sources=(
            replace(gw18_base, sources=(sec_src,), units=(sec_unit,), printed_totals=()),
        ),
    )
    gw23 = helpers.make_election(
        "gemeindewahl-2023",
        kind="municipal_council",
        election_date=date(2023, 5, 14),
        contests=(ContestRow(kind="single", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 55), (2, 45)),
            ),
        ),
    )
    council_cfg = CouncilConfig(
        path=Path("council.toml"),
        as_of=date(2025, 1, 1),
        election="gemeindewahl-2023",
        source_url="https://example.invalid/rat",
        election_notice_url="https://example.invalid/notice-2023.pdf",
        seats=SeatsRow(
            total=5,
            majority=3,
            groups=(
                SeatGroupRow(name="CDU", party_key="cdu", seats=3, direct_seats=None),
                SeatGroupRow(name="SPD", party_key="spd", seats=2, direct_seats=None),
            ),
        ),
        members=(),
        changes=(),
        earlier=(),
        elsewhere=(),
    )

    btw17 = helpers.make_election(
        "bundestagswahl-2017",
        kind="federal",
        election_date=date(2017, 9, 24),
        contests=(ContestRow(kind="second_vote", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="second_vote",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
            ),
        ),
    )
    btw21 = helpers.make_election(
        "bundestagswahl-2021",
        kind="federal",
        election_date=date(2021, 9, 26),
        contests=(ContestRow(kind="second_vote", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "099",
                contest_kind="second_vote",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 55), (2, 45)),
            ),
        ),
    )
    btw25 = helpers.make_election(
        "bundestagswahl-2025",
        kind="federal",
        election_date=date(2025, 2, 23),
        contests=(ContestRow(kind="second_vote", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="second_vote",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 50), (2, 50)),
            ),
        ),
    )

    ars = "039990009033"
    data = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Zweitquellendorf", level="municipality"),
        elections=(gw18, gw23, btw17, btw21, btw25),
        party_registry=reg,
        places_config=places_cfg,
        council=council_cfg,
        release=helpers.test_release,
    )

    council = get_council(data, ars)
    gw18_earlier = next(e for e in council["earlier"] if e["election"] == "gemeindewahl-2018")
    assert gw18_earlier["source_url"] == second_url

    pl = get_place(data, ars, "mitte")
    cdu_25 = next(
        pt["comparison"]
        for k in pl["kinds"]
        if k["kind"] == "federal"
        for s in k["series"]
        if s["party"]["key"] == "cdu"
        for pt in s["points"]
        if pt["election"] == "bundestagswahl-2025"
    )
    assert cdu_25["with"] is None
    assert cdu_25["reason"] == unres_reason.to_dict()
