"""Unit tests for municipal multi-vote, official seats, county notes and printed_name (Req 4-6, 14)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
from wahlen.checks import CheckFailureError, run_election_checks
from wahlen.model import (
    ContestRow,
    OptionSeatRow,
    SeatAllocationRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit

REG = load_party_registry()


def _places(*groups: tuple[str, list[str]]) -> Any:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": slug,
                    "name": slug.title(),
                    "units": [
                        {
                            "elections": {"from": date(1990, 1, 1)},
                            "numbers": nums,
                            "evidence": {"de": f"Beleg für {slug}", "en": f"Evidence for {slug}"},
                        }
                    ],
                }
                for slug, nums in groups
            ]
        },
        Path("places.toml"),
    )


def _prep(h: Any, elections: tuple[Any, ...], pl: Any, *, registry: Any = REG) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=registry,
    )


def _validate(v: ContractValidator, op: str, payload: dict[str, Any]) -> None:
    v.validate(op, f"/test/{op}", payload)


def test_municipal_multi_vote_shares_seats_and_printed_sum_groups(
    tmp_path: Path,
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_file = tmp_path / "parties.toml"
    p_file.write_text(
        '[[party]]\nkey = "fw-muster"\nshort_name = "FWM"\n'
        'name = "Freie Wählergemeinschaft Muster"\nkind = "voter_group"\naliases = ["FWM"]\n',
        encoding="utf-8",
    )
    reg = load_party_registry(p_file)
    opts = (
        h.make_option(1, "CDU"),
        h.make_option(2, "FWM"),
        h.make_option(3, "Wählergruppen", kind="list"),
        h.make_option(4, "Einzelbewerber", kind="list"),
    )
    seats_alloc = SeatAllocationRow(
        regular=9,
        awarded=10,
        options=(
            OptionSeatRow(option_position=1, seats=6, direct_seats=5, women=2, men=4),
            OptionSeatRow(option_position=2, seats=4, direct_seats=1, women=1, men=3),
        ),
    )
    unit = UnitRow(
        area_key=h.invented_ars,
        number="",
        printed_name=None,
        kind="total",
        postal_mode="included",
        source_ref="muni.xlsx:row 2",
        contests=(
            UnitContestRow(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(
                    entitled=200,
                    entitled_with_card=10,
                    voters=100,
                    invalid=2,
                    valid=260,
                ),
                votes=(
                    VoteRow(option_position=1, votes=130),
                    VoteRow(option_position=2, votes=78),
                    VoteRow(option_position=3, votes=39),
                    VoteRow(option_position=4, votes=13),
                ),
                seats=seats_alloc,
            ),
        ),
    )
    el = h.make_election(
        "gemeindewahl-2018",
        kind="municipal_council",
        election_date=date(2018, 5, 6),
        contests=(ContestRow(kind="single", position=1, votes_per_voter=3, options=opts),),
        units=(),
        printed_totals=(unit,),
    )
    data = _prep(h, (el,), pl, registry=reg)
    det = get_election(data, h.invented_ars, "gemeindewahl-2018")
    hist = get_history(data, h.invented_ars, "municipal_council")
    _validate(wahlen_validator, "getElection", det)
    _validate(wahlen_validator, "getHistory", hist)

    c_out = det["result"][0]
    assert c_out["votes_per_voter"] == 3
    by_name = {o["printed_name"]: o for o in c_out["options"]}
    assert by_name["CDU"]["share_percent"] == 50.0
    assert by_name["FWM"]["share_percent"] == 30.0
    assert by_name["Wählergruppen"]["kind"] == "group"
    assert by_name["Wählergruppen"]["party_key"] is None
    assert by_name["Wählergruppen"]["folded"] is True
    assert by_name["Einzelbewerber"]["kind"] == "group"
    assert by_name["Einzelbewerber"]["party_key"] is None
    assert {s["party"]["key"] for s in hist["series"]} == {"cdu", "fw-muster"}

    assert det["seats"]["regular"] == 9
    assert det["seats"]["total"] == 10
    g_cdu = next(g for g in det["seats"]["groups"] if g["party_key"] == "cdu")
    assert (g_cdu["seats"], g_cdu["direct_seats"], g_cdu["women"], g_cdu["men"]) == (6, 5, 2, 4)

    bad_unit = UnitRow(
        area_key=h.invented_ars,
        number="",
        printed_name=None,
        kind="total",
        postal_mode="included",
        source_ref="muni.xlsx:row 2",
        contests=(
            UnitContestRow(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=2, valid=295),
                votes=(VoteRow(option_position=1, votes=295),),
            ),
        ),
    )
    bad_el = h.make_election(
        "gemeindewahl-2018",
        kind="municipal_council",
        election_date=date(2018, 5, 6),
        contests=(ContestRow(kind="single", position=1, votes_per_voter=3, options=opts[:1]),),
        units=(),
        printed_totals=(bad_unit,),
    )
    with pytest.raises(CheckFailureError, match="ballots_equal_voters"):
        run_election_checks(bad_el, places_config=pl, party_registry=reg)


def test_county_election_carries_share_note_and_never_emits_seats(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    seats_alloc = SeatAllocationRow(
        awarded=5,
        options=(OptionSeatRow(option_position=1, seats=5),),
    )
    unit = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="kreis.xlsx:row 2",
        contests=(
            UnitContestRow(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(option_position=1, votes=60), VoteRow(option_position=2, votes=40)),
                seats=seats_alloc,
            ),
        ),
    )
    el = h.make_election(
        "kreiswahl-2018",
        kind="district_council",
        election_date=date(2018, 5, 6),
        contests=(
            ContestRow(
                kind="single",
                position=1,
                options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
            ),
        ),
        units=(unit,),
    )
    data = _prep(h, (el,), pl)
    det = get_election(data, h.invented_ars, "kreiswahl-2018")
    _validate(wahlen_validator, "getElection", det)
    assert det["seats"] is None
    assert len(det["notes"]) == 1
    assert "Kreistag" in det["notes"][0]["de"]
    assert "county council" in det["notes"][0]["en"]


def test_earlier_party_printed_name_on_history_and_place_points(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    e05 = h.make_election(
        "landtagswahl-2005",
        kind="state",
        election_date=date(2005, 2, 20),
        contests=(
            ContestRow(
                kind="second_vote",
                position=1,
                options=(h.make_option(1, "PDS"), h.make_option(2, "NPD")),
            ),
        ),
        units=(
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
            ),
        ),
    )
    e22 = h.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        contests=(
            ContestRow(
                kind="second_vote",
                position=1,
                options=(h.make_option(1, "DIE LINKE"), h.make_option(2, "HEIMAT")),
            ),
        ),
        units=(
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 70), (2, 30)),
            ),
        ),
    )
    data = _prep(h, (e05, e22), pl)
    hist = get_history(data, h.invented_ars, "state")
    place = get_place(data, h.invented_ars, "a")
    _validate(wahlen_validator, "getHistory", hist)
    _validate(wahlen_validator, "getPlace", place)

    for series_list in (hist["series"], place["kinds"][0]["series"]):
        linke = next(s for s in series_list if s["party"]["key"] == "die-linke")
        heimat = next(s for s in series_list if s["party"]["key"] == "heimat")
        assert [p["printed_name"] for p in linke["points"]] == ["PDS", None]
        assert [p["printed_name"] for p in heimat["points"]] == ["NPD", None]
