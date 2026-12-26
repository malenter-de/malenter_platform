"""Repairs after the second review of the local elections."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.checks import run_election_checks
from wahlen.model import BilingualText, ContestRow, GapDef, OptionRow
from wahlen.parties import PartyMappingError, load_party_registry
from wahlen.places import PlacesConfig, parse_places_config

pytestmark = pytest.mark.unit


def _one_place() -> PlacesConfig:
    unit = {
        "elections": {"from": date(1990, 1, 1)},
        "numbers": ["1"],
        "evidence": {"de": "x", "en": "x"},
    }
    return parse_places_config(
        {"place": [{"slug": "a", "name": "A", "units": [unit]}]}, Path("places.toml")
    )


def _ballot_with_unknown_name(helpers: Any, *, kind: str, contest_kind: str) -> Any:
    contest = ContestRow(
        contest_kind,  # ty: ignore[invalid-argument-type]
        1,
        (
            OptionRow(1, "candidate", "CDU", "CDU", "a"),
            OptionRow(2, "candidate", "Neue Mitte", "Neue Mitte", "b"),
        ),
    )
    unit = helpers.make_unit(
        "1", contest_kind=contest_kind, postal_mode="included", votes=((1, 60), (2, 58))
    )
    return helpers.make_election("wahl-2029", kind=kind, contests=(contest,), units=(unit,))


@pytest.mark.parametrize(
    ("kind", "contest_kind"),
    [("federal", "first_vote"), ("state", "first_vote"), ("municipal_council", "single")],
)
def test_unknown_party_label_of_a_candidate_stops_the_run(
    helpers: Any, kind: str, contest_kind: str
) -> None:
    election = _ballot_with_unknown_name(helpers, kind=kind, contest_kind=contest_kind)
    with pytest.raises(PartyMappingError, match="Neue Mitte"):
        run_election_checks(
            election, places_config=_one_place(), party_registry=load_party_registry()
        )


@pytest.mark.parametrize("kind", ["mayor", "district_administrator"])
def test_ballot_of_persons_keeps_an_unknown_name(helpers: Any, kind: str) -> None:
    election = _ballot_with_unknown_name(helpers, kind=kind, contest_kind="single")
    checks = run_election_checks(
        election, places_config=_one_place(), party_registry=load_party_registry()
    )
    assert next(c for c in checks if c.name == "options_mapped").passed is True


def test_election_missing_between_is_named_before_the_unknown_basis(helpers: Any) -> None:
    votes = ((1, 60), (2, 58))
    earlier = helpers.make_election(
        "gw-2008",
        kind="municipal_council",
        election_date=date(2008, 5, 25),
        printed_totals=(helpers.make_unit("", kind="total", postal_mode=None, votes=votes),),
    )
    later = helpers.make_election(
        "gw-2018",
        kind="municipal_council",
        election_date=date(2018, 5, 6),
        units=(helpers.make_unit("1", postal_mode="included", votes=votes),),
    )
    gap = GapDef(
        kind="municipal_council",
        from_date=date(2013, 5, 26),
        to_date=date(2013, 5, 26),
        missing="votes",
        note=BilingualText("Lücke 2013", "gap 2013"),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(earlier, later),
        places_config=_one_place(),
        party_registry=load_party_registry(),
        gaps=(gap,),
    )
    answer = get_election(data, helpers.invented_ars, "gw-2018")
    comparison = answer["result"][0]["options"][0]["comparison"]
    assert comparison["reason"] == {"de": "Lücke 2013", "en": "gap 2013"}
