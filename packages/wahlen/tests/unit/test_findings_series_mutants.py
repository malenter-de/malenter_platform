"""Targeted mutation-killing tests for series findings, comparison reasons and council ordering."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_council, get_history, get_place, prepare_wahlen_data
from wahlen.council import CouncilConfig
from wahlen.findings import compute_series_findings
from wahlen.math_rules import reason_zero_or_not_on_ballot
from wahlen.model import BilingualText, ContestRow, SeatGroupRow, SeatsRow
from wahlen.parties import load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig

pytestmark = pytest.mark.unit


def test_second_place_tie_series_comparison_reasons_and_future_council_excluded(
    helpers: Any,
) -> None:
    """Kills mutants: second-place tie cut off, missing-prev/zero-vote series reasons, future council in earlier."""
    # 1. Tie at second place keeps all 3 entries in top_two.
    s_tie2 = [
        {
            "party": {"key": k, "kind": "party", "name": n, "short_name": n},
            "contest": "single",
            "points": [
                {
                    "election": "e1",
                    "date": "2023-05-14",
                    "votes": v,
                    "share_percent": v / 10,
                    "joined": False,
                }
            ],
        }
        for k, n, v in (
            ("a", "Alpha", 400),
            ("b", "Beta", 250),
            ("c", "Gamma", 250),
            ("d", "Delta", 100),
        )
    ]
    sf = compute_series_findings(s_tie2)[0]
    assert [x["party"]["key"] for x in sf["first"]["top_two"]] == ["a", "b", "c"]

    # 2. Missing election before in place series + zero-vote declared party reason in history series
    #    + future municipal council NOT added to council.json earlier.
    reg = load_party_registry()
    places_one = PlacesConfig(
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
    opts3 = (
        helpers.make_option(1, "CDU"),
        helpers.make_option(2, "SPD"),
        helpers.make_option(3, "FDP"),
    )
    gw13 = helpers.make_election(
        "gemeindewahl-2013",
        kind="municipal_council",
        election_date=date(2013, 5, 26),
        contests=(ContestRow(kind="single", position=1, options=opts3),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40), (3, 0)),
            ),
        ),
    )
    gw18 = replace(
        helpers.make_election(
            "gemeindewahl-2018",
            kind="municipal_council",
            election_date=date(2018, 5, 6),
            contests=(ContestRow(kind="single", position=1, options=opts3),),
            units=(
                helpers.make_unit(
                    "total",
                    kind="total",
                    contest_kind="single",
                    postal_mode="included",
                    entitled=200,
                    voters=100,
                    invalid=0,
                    valid=100,
                    votes=((1, 50), (2, 30), (3, 20)),
                ),
            ),
        ),
        seats=SeatsRow(
            total=5,
            majority=3,
            groups=(
                SeatGroupRow(name="CDU", party_key="cdu", seats=3, direct_seats=None),
                SeatGroupRow(name="SPD", party_key="spd", seats=1, direct_seats=None),
                SeatGroupRow(name="FDP", party_key="fdp", seats=1, direct_seats=None),
            ),
        ),
    )
    gw23 = replace(
        helpers.make_election(
            "gemeindewahl-2023",
            kind="municipal_council",
            election_date=date(2023, 5, 14),
            contests=(ContestRow(kind="single", position=1, options=opts3),),
            units=(
                helpers.make_unit(
                    "001",
                    contest_kind="single",
                    postal_mode="included",
                    entitled=200,
                    voters=100,
                    invalid=0,
                    valid=100,
                    votes=((1, 45), (2, 35), (3, 20)),
                ),
            ),
        ),
        seats=SeatsRow(
            total=5,
            majority=3,
            groups=(
                SeatGroupRow(name="CDU", party_key="cdu", seats=2, direct_seats=None),
                SeatGroupRow(name="SPD", party_key="spd", seats=2, direct_seats=None),
                SeatGroupRow(name="FDP", party_key="fdp", seats=1, direct_seats=None),
            ),
        ),
    )
    council_cfg = CouncilConfig(
        path=Path("council.toml"),
        as_of=date(2022, 1, 1),
        election="gemeindewahl-2018",
        source_url="https://example.invalid/rat",
        election_notice_url=None,
        seats=gw18.seats,  # type: ignore[arg-type]
        members=(),
        changes=(),
        earlier=(),
        elsewhere=(),
    )
    ars = "039990009032"
    data = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Zukunftort", level="municipality"),
        elections=(gw13, gw18, gw23),
        party_registry=reg,
        places_config=places_one,
        council=council_cfg,
        release=helpers.test_release,
    )
    council = get_council(data, ars)
    assert "gemeindewahl-2023" not in [e["election"] for e in council["earlier"]]

    hist = get_history(data, ars, "municipal_council")
    fdp_18_comp = next(
        pt["comparison"]
        for s in hist["series"]
        if s["party"]["key"] == "fdp"
        for pt in s["points"]
        if pt["election"] == "gemeindewahl-2018"
    )
    assert fdp_18_comp["with"] is None
    assert fdp_18_comp["reason"] == reason_zero_or_not_on_ballot("Zukunftort").to_dict()

    pl = get_place(data, ars, "mitte")
    cdu_23_pl = next(
        pt["comparison"]
        for k in pl["kinds"]
        if k["kind"] == "municipal_council"
        for s in k["series"]
        if s["party"]["key"] == "cdu"
        for pt in s["points"]
        if pt["election"] == "gemeindewahl-2023"
    )
    assert cdu_23_pl["with"] is None
    assert cdu_23_pl["reason"] is not None
