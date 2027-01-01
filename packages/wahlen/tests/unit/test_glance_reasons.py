"""The reasons and states the review of the glance fields found unpinned."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from wahlen._findings_places import _match_references_on_basis
from wahlen._glance_rules import ranking_references_reason
from wahlen.answers import get_history, prepare_wahlen_data
from wahlen.model import (
    BilingualText,
    ContestRow,
    OptionRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig

pytestmark = pytest.mark.unit


def _reference(basis: str) -> dict[str, Any]:
    option = {
        "party_key": "a",
        "printed_name": "A",
        "printed_short": "A",
        "share_percent": 40.0,
        "votes": 4,
    }
    contest = {"kind": "single", "turnout": {"basis": basis}, "options": [option]}
    return {
        "area": {"key": "9"},
        "result": [] if basis == "ballot_box" else [contest],
        "ballot_box_result": [contest] if basis == "ballot_box" else [],
    }


@pytest.mark.parametrize(
    ("party", "basis", "references", "own", "comparison", "expected"),
    [
        (None, "ballot_box", [_reference("ballot_box")], None, None, "No stable party identity"),
        ("b", "ballot_box", [_reference("ballot_box")], None, None, "No figure is reported"),
        ("a", "all", [_reference("ballot_box")], None, None, "same counting basis"),
        ("a", "all", [_reference("unknown")], None, None, "does not state whether postal votes"),
        ("a", "ballot_box", [], {"de": "x", "en": "own reason"}, None, "own reason"),
        ("a", None, [_reference("all")], None, {"de": "x", "en": "refused"}, "refused"),
    ],
)
def test_each_reason_for_a_missing_comparison_area(
    party: str | None,
    basis: Any,
    references: list[dict[str, Any]],
    own: dict[str, str] | None,
    comparison: dict[str, str] | None,
    expected: str,
) -> None:
    reason = ranking_references_reason(
        {"party_key": party}, "single", basis, references, own, comparison, ()
    )
    assert reason is not None
    assert expected in reason["en"]


def test_a_reference_of_unknown_basis_never_stands_beside_a_known_one() -> None:
    option = {"party_key": "a", "printed_name": "A"}
    assert _match_references_on_basis(option, "single", "all", [_reference("unknown")], None) == []
    assert _match_references_on_basis(option, "single", "all", [_reference("all")], None) != []


def test_a_candidate_inside_a_sum_row_is_unknown_not_ended(helpers: Any) -> None:
    registry = build_party_registry(
        (
            PartyIdentity("alpha", "ALP", "Alpha", "party", ("ALP",)),
            PartyIdentity("gamma", "GAM", "Gamma", "voter_group", ("GAM",)),
        ),
        unaligned_labels=frozenset({"Einzelbewerber"}),
    )

    def option(position: int, name: str, kind: Any = "candidate") -> OptionRow:
        return OptionRow(
            position=position,
            printed_name=name,
            printed_short=name,
            kind=kind,
            source_column=name,
        )

    printed = ContestRow("first_vote", 1, (option(1, "ALP"), option(2, "GAM")))
    pooled = ContestRow("first_vote", 1, (option(1, "ALP"), option(2, "Einzelbewerber", "group")))

    def election(slug: str, day: date, contest: ContestRow) -> Any:
        votes = (VoteRow(1, 80), VoteRow(2, 20))
        counted = UnitContestRow("first_vote", 1, TurnoutRow(200, 0, 100, 0, 100), votes)
        unit = UnitRow(
            helpers.invented_ars, "1", "A", "ballot_box", "included", f"{slug}:1", (counted,)
        )
        return helpers.make_election(slug, election_date=day, contests=(contest,), units=(unit,))

    period = PlacePeriod(
        from_date=date(2000, 1, 1),
        to_date=None,
        numbers=("1",),
        evidence=BilingualText("T", "T"),
        comparable_with_next=True,
        break_reason=None,
    )
    place = PlaceDef(slug="a", name="A", periods=(period,))
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(
            election("w1", date(2013, 9, 22), printed),
            election("w2", date(2017, 9, 24), pooled),
            election("w3", date(2021, 9, 26), printed),
            election("w4", date(2025, 2, 23), pooled),
        ),
        places_config=PlacesConfig(places=(place,), unresolved=()),
        party_registry=registry,
    )
    history = get_history(data, helpers.invented_ars, "federal")
    line = next(s for s in history["series"] if s["party"]["key"] == "gamma")
    assert line["points"][1]["break_code"] == "pooled_in_group"
    assert line["latest_presence"] == "unknown"
