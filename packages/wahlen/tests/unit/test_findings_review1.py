"""Unit tests reproducing and guarding review_1 findings for ``wahlen.findings``."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_history, get_place, prepare_wahlen_data
from wahlen.checks import AcceptedCheck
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
