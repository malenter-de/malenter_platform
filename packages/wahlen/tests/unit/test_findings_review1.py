"""Unit tests reproducing and guarding review_1 findings for ``wahlen.findings``."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
from wahlen.checks import AcceptedCheck
from wahlen.findings import compute_contest_findings
from wahlen.model import BilingualText, ContestRow, GapDef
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


def test_independent_winner_is_not_replaced_by_runner_up(helpers: Any) -> None:
    """Review 1 Finding 1: party-less winner stays first in history and place findings."""
    reg = load_party_registry()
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
        unresolved=(),
    )
    opts = (
        helpers.make_option(
            1, "Unabhängig, Ute", printed_short="Unabhängig, Ute", kind="candidate"
        ),
        helpers.make_option(2, "Meyer, Anna", printed_short="CDU", kind="candidate"),
    )
    e1 = helpers.make_election(
        "buergermeisterwahl-2016",
        kind="mayor",
        election_date=date(2016, 6, 5),
        contests=(ContestRow(kind="single", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 700), (2, 300)),
            ),
        ),
    )
    e2 = helpers.make_election(
        "buergermeisterwahl-2022",
        kind="mayor",
        election_date=date(2022, 6, 5),
        contests=(ContestRow(kind="single", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 650), (2, 350)),
            ),
        ),
    )
    data = prepare_wahlen_data(
        area=AreaConfig(ars="039990009010", name="Testdorf", level="municipality"),
        elections=(e1, e2),
        party_registry=reg,
        places_config=places_cfg,
        release=helpers.test_release,
    )

    hist = get_history(data, "039990009010", "mayor")
    hf = hist["findings"][0]
    assert hf["elections_count"] == 2
    assert len(hf["led"]) == 1
    assert hf["led"][0]["party"] is None
    assert hf["led"][0]["printed_name"] == "Unabhängig, Ute"
    assert hf["led"][0]["count"] == 2
    assert hf["last"]["top_two"][0]["party"] is None
    assert hf["last"]["top_two"][0]["printed_name"] == "Unabhängig, Ute"
    assert hf["last"]["top_two"][0]["share_percent"] == 65.0
    assert hf["last"]["top_two"][1]["party"]["key"] == "cdu"
    assert hf["last"]["top_two"][1]["share_percent"] == 35.0

    pl = get_place(data, "039990009010", "mitte")
    pf = next(k for k in pl["kinds"] if k["kind"] == "mayor")["findings"][0]
    assert len(pf["led"]) == 1
    assert pf["led"][0]["party"] is None
    assert pf["led"][0]["printed_name"] == "Unabhängig, Ute"
    assert pf["led"][0]["count"] == 2


def test_reference_leader_that_did_not_stand_in_municipality(helpers: Any) -> None:
    """Review 1 Finding 2: reference findings inspect uncut reference contests, not only local parties."""
    reg = load_party_registry()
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
        unresolved=(),
    )
    # Municipality only has SPD and FDP; reference area has GRÜNE leading with 100 votes.
    muni_opts = (
        helpers.make_option(1, "SPD"),
        helpers.make_option(2, "FDP"),
    )

    ref_area = load_reference_registry().country

    def _ref_total(el_date: date, filename: str) -> ReferenceTotalInput:
        ref_opts = (
            ReferenceOptionInput(1, "GRÜNE", "GRÜNE", "list", 100),
            ReferenceOptionInput(2, "SPD", "SPD", "list", 80),
            ReferenceOptionInput(3, "FDP", "FDP", "list", 20),
        )
        basis_in = ReferenceBasisInput(
            basis="all",
            districts=2,
            entitled=400,
            entitled_with_card=0,
            voters=200,
            voters_with_card=0,
            invalid=0,
            valid=200,
            options=ref_opts,
        )
        return ReferenceTotalInput(
            area=ref_area,
            election_kind="federal",
            election_date=el_date,
            round=1,
            source_key=f"src-{filename}",
            sha256="a" * 64,
            result_status="final",
            contests=(
                ReferenceContestInput(
                    contest_kind="second_vote",
                    contest_position=1,
                    bases=(basis_in,),
                ),
            ),
            notes=(),
            reader="test",
            filename=filename,
        )

    e1 = replace(
        helpers.make_election(
            "bundestagswahl-2021",
            kind="federal",
            election_date=date(2021, 9, 26),
            contests=(ContestRow(kind="second_vote", position=1, options=muni_opts),),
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
        ),
        references=(_ref_total(date(2021, 9, 26), "btw21.zip"),),
    )
    e2 = replace(
        helpers.make_election(
            "bundestagswahl-2025",
            kind="federal",
            election_date=date(2025, 2, 23),
            contests=(ContestRow(kind="second_vote", position=1, options=muni_opts),),
            units=(
                helpers.make_unit(
                    "001",
                    contest_kind="second_vote",
                    postal_mode="included",
                    entitled=200,
                    voters=100,
                    invalid=0,
                    valid=100,
                    votes=((1, 55), (2, 45)),
                ),
            ),
        ),
        references=(_ref_total(date(2025, 2, 23), "btw25.zip"),),
    )
    data = prepare_wahlen_data(
        area=AreaConfig(ars="039990009011", name="Referenzdorf", level="municipality"),
        elections=(e1, e2),
        party_registry=reg,
        places_config=places_cfg,
        release=helpers.test_release,
        accepted_checks=(
            AcceptedCheck(
                election="bundestagswahl-2021",
                check="reference_official_total",
                reason=BilingualText(de="Test", en="Test"),
            ),
            AcceptedCheck(
                election="bundestagswahl-2025",
                check="reference_official_total",
                reason=BilingualText(de="Test", en="Test"),
            ),
        ),
    )

    hist = get_history(data, "039990009011", "federal")
    ref_hist = hist["reference_series"][0]
    # Printed series stays cut to parties that stood locally, while findings report true reference leader.
    assert {s["party"]["key"] for s in ref_hist["series"]} == {"spd", "fdp"}
    rf = ref_hist["findings"][0]
    assert [(x["party"]["key"], x["count"]) for x in rf["led"]] == [("gruene", 2)]
    assert [x["party"]["key"] for x in rf["last"]["top_two"]] == ["gruene", "spd"]

    pl = get_place(data, "039990009011", "mitte")
    ref_pl = next(k for k in pl["kinds"] if k["kind"] == "federal")["reference_series"][0]
    assert [(x["party"]["key"], x["count"]) for x in ref_pl["findings"][0]["led"]] == [
        ("gruene", 2)
    ]
    assert [x["party"]["key"] for x in ref_pl["findings"][0]["last"]["top_two"]] == [
        "gruene",
        "spd",
    ]


def test_series_point_comparison_matches_option_result_including_reasons(helpers: Any) -> None:
    """Review 1 Finding 5: SeriesPoint.comparison equals OptionResult.comparison including reason."""
    reg = load_party_registry()
    places_cfg = PlacesConfig(
        places=(
            PlaceDef(
                slug="mitte",
                name="Mitte",
                periods=(
                    PlacePeriod(
                        from_date=date(2005, 1, 1),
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
    opts = (helpers.make_option(1, "CDU"), helpers.make_option(2, "SPD"))

    # Case A: unknown basis in 2008 + declared gap (2013) + full basis in 2018.
    gw08 = helpers.make_election(
        "gemeindewahl-2008",
        kind="municipal_council",
        election_date=date(2008, 5, 25),
        contests=(ContestRow(kind="single", position=1, options=opts),),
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
                votes=((1, 60), (2, 40)),
            ),
        ),
    )
    gw18 = helpers.make_election(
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
                votes=((1, 55), (2, 45)),
            ),
        ),
    )

    # Case B: county 2008 with place -> 2013 without place + gap -> 2018 with place.
    kw08 = helpers.make_election(
        "kreiswahl-2008",
        kind="district_council",
        election_date=date(2008, 5, 25),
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
    kw13 = helpers.make_election(
        "kreiswahl-2013",
        kind="district_council",
        election_date=date(2013, 5, 26),
        contests=(ContestRow(kind="single", position=1, options=opts),),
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
                votes=((1, 58), (2, 42)),
            ),
        ),
    )
    kw18 = helpers.make_election(
        "kreiswahl-2018",
        kind="district_council",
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
                votes=((1, 52), (2, 48)),
            ),
        ),
    )
    gaps = (
        GapDef(
            kind="municipal_council",
            from_date=date(2013, 1, 1),
            to_date=date(2013, 12, 31),
            missing="votes",
            note=BilingualText(de="2013 nicht veröffentlicht.", en="2013 not published."),
        ),
        GapDef(
            kind="district_council",
            from_date=date(2013, 1, 1),
            to_date=date(2013, 12, 31),
            missing="districts",
            note=BilingualText(de="2013 ohne Orte.", en="2013 without places."),
        ),
    )
    ars = "039990009012"
    data = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Grunddorf", level="municipality"),
        elections=(gw08, gw18, kw08, kw13, kw18),
        party_registry=reg,
        places_config=places_cfg,
        gaps=gaps,
        release=helpers.test_release,
    )

    for kind in ("municipal_council", "district_council"):
        hist = get_history(data, ars, kind)
        for s in hist["series"]:
            pk, ck = s["party"]["key"], s["contest"]
            for pt in s["points"]:
                detail = get_election(data, ars, pt["election"])
                opt = next(
                    o
                    for c in detail["result"]
                    if c["kind"] == ck
                    for o in c["options"]
                    if o["party_key"] == pk
                )
                assert pt["comparison"] == opt["comparison"], (kind, pt["election"], pk)

    pl = get_place(data, ars, "mitte")
    for k in pl["kinds"]:
        for s in k["series"]:
            pk, ck = s["party"]["key"], s["contest"]
            for pt in s["points"]:
                detail = get_election(data, ars, pt["election"])
                opt = next(
                    o
                    for p in detail["places"]
                    if p["slug"] == "mitte"
                    for c in p["contests"]
                    if c["kind"] == ck
                    for o in c["options"]
                    if o["party_key"] == pk
                )
                assert pt["comparison"] == opt["comparison"], (k["kind"], pt["election"], pk)


def test_gone_includes_partyless_list_options() -> None:
    """Review 1 Finding 8 + Review 3 Finding 1: party-less list options >= 5% enter ``gone[]``; persons do not."""
    no_comp = {"with": None, "points": None, "votes": None, "reason": {"de": "Neu.", "en": "New."}}
    turnout = {
        "basis": "all",
        "entitled": 2000,
        "voters": 1000,
        "valid": 1000,
        "invalid": 0,
        "turnout_percent": 50.0,
    }
    prev = {
        "kind": "single",
        "leads": True,
        "votes_per_voter": 1,
        "turnout": turnout,
        "options": [
            {
                "party_key": None,
                "kind": "list",
                "printed_name": "Altliste A",
                "printed_short": "Altliste A",
                "votes": 600,
                "share_percent": 60.0,
                "folded": False,
                "comparison": no_comp,
                "against": [],
            },
            {
                "party_key": "spd",
                "kind": "list",
                "printed_name": "SPD",
                "printed_short": "SPD",
                "votes": 400,
                "share_percent": 40.0,
                "folded": False,
                "comparison": no_comp,
                "against": [],
            },
        ],
    }
    curr = {
        "kind": "single",
        "leads": True,
        "votes_per_voter": 1,
        "turnout": turnout,
        "options": [
            {
                "party_key": None,
                "kind": "list",
                "printed_name": "Neuliste N",
                "printed_short": "Neuliste N",
                "votes": 1000,
                "share_percent": 100.0,
                "folded": False,
                "comparison": no_comp,
                "against": [],
            },
        ],
    }
    f = compute_contest_findings(curr, prev_contest=prev, comparison_allowed=True)
    assert f is not None
    assert [(o["printed_name"], o["share_percent"]) for o in f["gone"]] == [
        ("Altliste A", 60.0),
        ("SPD", 40.0),
    ]

    # When "Altliste A" stands again, only "SPD" is gone.
    curr_same = {
        **curr,
        "options": [
            {
                "party_key": None,
                "kind": "list",
                "printed_name": "Altliste A",
                "printed_short": "Altliste A",
                "votes": 1000,
                "share_percent": 100.0,
                "folded": False,
                "comparison": no_comp,
                "against": [],
            },
        ],
    }
    f2 = compute_contest_findings(curr_same, prev_contest=prev, comparison_allowed=True)
    assert f2 is not None
    assert [o["printed_name"] for o in f2["gone"]] == ["SPD"]
