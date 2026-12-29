"""Unit tests reproducing and guarding review_2 findings for ``wahlen``."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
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


def _one_place_cfg() -> PlacesConfig:
    return PlacesConfig(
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


@pytest.mark.parametrize(
    ("sum_label", "raw_kind"),
    [
        ("Einzelbewerber", "candidate"),
        ("Wählergruppen", "list"),
    ],
)
def test_printed_sum_group_never_leads_history_or_place_findings(
    helpers: Any,
    sum_label: str,
    raw_kind: Any,
) -> None:
    """Review 2 Finding 1A: printed residual sums never enter history or place series findings."""
    reg = load_party_registry()
    opts = (
        helpers.make_option(1, sum_label, printed_short=sum_label, kind=raw_kind),
        helpers.make_option(2, "CDU"),
        helpers.make_option(3, "SPD"),
    )
    e1 = helpers.make_election(
        "gemeindewahl-2018",
        kind="municipal_council",
        election_date=date(2018, 5, 6),
        contests=(ContestRow(kind="single", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 500), (2, 300), (3, 200)),
            ),
        ),
    )
    e2 = helpers.make_election(
        "gemeindewahl-2023",
        kind="municipal_council",
        election_date=date(2023, 5, 14),
        contests=(ContestRow(kind="single", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 500), (2, 300), (3, 200)),
            ),
        ),
    )
    ars = "039990009040"
    data = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Summendorf", level="municipality"),
        elections=(e1, e2),
        party_registry=reg,
        places_config=_one_place_cfg(),
        release=helpers.test_release,
    )

    detail = get_election(data, ars, "gemeindewahl-2023")
    assert [o["party_key"] for o in detail["result"][0]["findings"]["most_votes"]] == ["cdu"]
    sum_opt = next(o for o in detail["result"][0]["options"] if o["printed_name"] == sum_label)
    assert sum_opt["kind"] == "group"

    hist = get_history(data, ars, "municipal_council")
    hf = hist["findings"][0]
    assert [
        ((None if x["party"] is None else x["party"]["key"]), x["count"]) for x in hf["led"]
    ] == [("cdu", 2)]
    assert [None if x["party"] is None else x["party"]["key"] for x in hf["first"]["top_two"]] == [
        "cdu",
        "spd",
    ]
    assert [None if x["party"] is None else x["party"]["key"] for x in hf["last"]["top_two"]] == [
        "cdu",
        "spd",
    ]

    pl = get_place(data, ars, "mitte")
    pf = next(k for k in pl["kinds"] if k["kind"] == "municipal_council")["findings"][0]
    assert [
        ((None if x["party"] is None else x["party"]["key"]), x["count"]) for x in pf["led"]
    ] == [("cdu", 2)]
    assert [None if x["party"] is None else x["party"]["key"] for x in pf["first"]["top_two"]] == [
        "cdu",
        "spd",
    ]
    assert [None if x["party"] is None else x["party"]["key"] for x in pf["last"]["top_two"]] == [
        "cdu",
        "spd",
    ]


@pytest.mark.parametrize(
    ("group_label", "raw_kind"),
    [
        ("Übrige", "group"),
        ("Einzelbewerber", "candidate"),
    ],
)
def test_reference_group_option_never_leads_or_enters_top_two(
    helpers: Any,
    group_label: str,
    raw_kind: Any,
) -> None:
    """Review 2 Finding 1B: reference group/residual options never lead or enter top_two."""
    reg = load_party_registry()
    ref_area = load_reference_registry().country
    muni_opts = (helpers.make_option(1, "CDU"), helpers.make_option(2, "SPD"))

    def _ref_total(el_date: date, filename: str) -> ReferenceTotalInput:
        ref_opts = (
            ReferenceOptionInput(1, group_label, group_label, raw_kind, 120),
            ReferenceOptionInput(2, "CDU", "CDU", "list", 100),
            ReferenceOptionInput(3, "SPD", "SPD", "list", 80),
        )
        basis_in = ReferenceBasisInput(
            basis="all",
            districts=2,
            entitled=600,
            entitled_with_card=0,
            voters=300,
            voters_with_card=0,
            invalid=0,
            valid=300,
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
    ars = "039990009041"
    data = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Refsummendorf", level="municipality"),
        elections=(e1, e2),
        party_registry=reg,
        places_config=_one_place_cfg(),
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

    hist = get_history(data, ars, "federal")
    rf = hist["reference_series"][0]["findings"][0]
    assert [
        ((None if x["party"] is None else x["party"]["key"]), x["count"]) for x in rf["led"]
    ] == [("cdu", 2)]
    assert [None if x["party"] is None else x["party"]["key"] for x in rf["first"]["top_two"]] == [
        "cdu",
        "spd",
    ]
    assert [None if x["party"] is None else x["party"]["key"] for x in rf["last"]["top_two"]] == [
        "cdu",
        "spd",
    ]

    pl = get_place(data, ars, "mitte")
    rpf = next(k for k in pl["kinds"] if k["kind"] == "federal")["reference_series"][0]["findings"][
        0
    ]
    assert [
        ((None if x["party"] is None else x["party"]["key"]), x["count"]) for x in rpf["led"]
    ] == [("cdu", 2)]
    assert [None if x["party"] is None else x["party"]["key"] for x in rpf["first"]["top_two"]] == [
        "cdu",
        "spd",
    ]
    assert [None if x["party"] is None else x["party"]["key"] for x in rpf["last"]["top_two"]] == [
        "cdu",
        "spd",
    ]
