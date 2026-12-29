"""Unit tests reproducing and guarding review_1 findings for ``wahlen.findings``."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_history, get_place, prepare_wahlen_data
from wahlen.model import BilingualText, ContestRow
from wahlen.parties import load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig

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
