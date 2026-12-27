"""Mutation guard tests for review finding L2 from review-answers-state.md."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.checks import (
    AcceptedCheck,
    AcceptedDifference,
    CheckFailureError,
    run_election_checks,
)
from wahlen.model import BilingualText, ContestRow, TurnoutRow, UnitContestRow, UnitRow, VoteRow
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


def _two_contest_unit(
    number: str,
    *,
    v1: tuple[int, int],
    v2: tuple[int, int],
    inv1: int | None = 0,
    inv2: int | None = 0,
) -> UnitRow:
    s1 = v1[0] + v1[1]
    s2 = v2[0] + v2[1]
    return UnitRow(
        area_key="031590016016",
        number=number,
        printed_name=None,
        kind="ballot_box",
        postal_mode="included",
        source_ref=f"f.csv:u{number}",
        contests=(
            UnitContestRow(
                contest_kind="first_vote",
                contest_position=1,
                turnout=TurnoutRow(
                    entitled=200,
                    voters=s1 + (inv1 or 0),
                    invalid=inv1,
                    valid=s1,
                ),
                votes=(VoteRow(1, v1[0]), VoteRow(2, v1[1])),
            ),
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(
                    entitled=200,
                    voters=s2 + (inv2 or 0),
                    invalid=inv2,
                    valid=s2,
                ),
                votes=(VoteRow(1, v2[0]), VoteRow(2, v2[1])),
            ),
        ),
    )


def test_l2_accepted_diff_unit_is_not_ignored(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    p_u1 = h.make_unit("1", postal_mode="included", votes=((1, 60), (2, 58)))
    p_u2 = h.make_unit("2", postal_mode="included", votes=((1, 60), (2, 58)))
    s_u1 = h.make_unit("1", postal_mode="included", votes=((1, 60), (2, 58)))
    s_u2 = h.make_unit("2", postal_mode="included", votes=((1, 61), (2, 57)))
    second = h.make_election("w1", units=(s_u1, s_u2))
    primary = h.make_election("w1", units=(p_u1, p_u2), second_sources=(second,))
    acc = (
        AcceptedCheck(
            election="w1",
            check="second_source",
            reason=BilingualText("Only unit 1 accepted", "Only unit 1 accepted"),
            differences=(
                AcceptedDifference("1", "second_vote", "cdu", 60, 61),
                AcceptedDifference("1", "second_vote", "spd", 58, 57),
            ),
        ),
    )
    with pytest.raises(CheckFailureError):
        run_election_checks(primary, places_config=pl, party_registry=REG, accepted_checks=acc)


def test_l2_accepted_diff_contest_is_not_ignored(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    contests = (
        ContestRow("first_vote", 1, (h.make_option(1, "CDU"), h.make_option(2, "SPD"))),
        ContestRow("second_vote", 2, (h.make_option(1, "CDU"), h.make_option(2, "SPD"))),
    )
    p_u1 = _two_contest_unit("1", v1=(60, 58), v2=(60, 58))
    s_u1 = _two_contest_unit("1", v1=(61, 57), v2=(60, 58))
    second = h.make_election("w1", contests=contests, units=(s_u1,))
    primary = h.make_election("w1", contests=contests, units=(p_u1,), second_sources=(second,))
    acc = (
        AcceptedCheck(
            election="w1",
            check="second_source",
            reason=BilingualText("Only second_vote accepted", "Only second_vote accepted"),
            differences=(
                AcceptedDifference("1", "second_vote", "cdu", 60, 61),
                AcceptedDifference("1", "second_vote", "spd", 58, 57),
            ),
        ),
    )
    with pytest.raises(CheckFailureError):
        run_election_checks(primary, places_config=pl, party_registry=REG, accepted_checks=acc)


def test_l2_accepted_diff_field_is_not_ignored(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_u1 = h.make_unit(
        "1", postal_mode="included", valid=120, voters=120, invalid=0, votes=((1, 60), (2, 60))
    )
    s_u1 = h.make_unit(
        "1", postal_mode="included", valid=121, voters=121, invalid=0, votes=((1, 60), (2, 61))
    )
    second = h.make_election("w1", units=(s_u1,))
    primary = h.make_election("w1", units=(p_u1,), second_sources=(second,))
    acc = (
        AcceptedCheck(
            election="w1",
            check="second_source",
            reason=BilingualText(
                "Only cdu/valid/voters accepted, not spd", "Only cdu/valid/voters accepted, not spd"
            ),
            differences=(
                AcceptedDifference("1", "second_vote", "cdu", 60, 61),
                AcceptedDifference("1", "second_vote", "valid", 120, 121),
                AcceptedDifference("1", "second_vote", "voters", 120, 121),
            ),
        ),
    )
    with pytest.raises(CheckFailureError):
        run_election_checks(primary, places_config=pl, party_registry=REG, accepted_checks=acc)


def test_l2_district_only_in_second_source_fails_second_source(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_u1 = h.make_unit("1", postal_mode="included")
    s_u1 = h.make_unit("1", postal_mode="included")
    s_u2 = h.make_unit("2", postal_mode="included")
    second = h.make_election("w1", units=(s_u1, s_u2))
    primary = h.make_election("w1", units=(p_u1,), second_sources=(second,))
    with pytest.raises(CheckFailureError, match="only second"):
        run_election_checks(primary, places_config=pl, party_registry=REG)


def test_l2_partial_note_kept_when_another_contest_not_compared(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    c_both = (
        ContestRow("first_vote", 1, (h.make_option(1, "CDU"), h.make_option(2, "SPD"))),
        ContestRow("second_vote", 2, (h.make_option(1, "CDU"), h.make_option(2, "SPD"))),
    )
    c_second_only = (c_both[1],)
    p_u1 = _two_contest_unit("1", v1=(60, 58), v2=(60, 58), inv1=2, inv2=2)
    s_u1 = h.make_unit(
        "1",
        contest_kind="second_vote",
        contest_position=2,
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=None,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    second = h.make_election("w1", contests=c_second_only, units=(s_u1,))
    primary = h.make_election("w1", contests=c_both, units=(p_u1,), second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.status == "not_compared"
    assert sec.note is not None
    assert "first_vote" in sec.note
    assert "invalid" in sec.note


def test_l2_partial_note_kept_when_figure_is_red(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_u1 = h.make_unit("1", postal_mode="included", invalid=2, valid=118, votes=((1, 60), (2, 58)))
    s_u1 = h.make_unit(
        "1", postal_mode="included", invalid=None, valid=118, votes=((1, 61), (2, 57))
    )
    second = h.make_election("w1", units=(s_u1,))
    primary = h.make_election("w1", units=(p_u1,), second_sources=(second,))
    with pytest.raises(CheckFailureError) as exc_info:
        run_election_checks(primary, places_config=pl, party_registry=REG)
    msg = str(exc_info.value)
    assert "60 != second 61" in msg
    assert "invalid" in msg


def test_l2_postal_districts_compared_as_total_only_note_emitted(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_units = (
        h.make_unit("1", postal_mode="separate", votes=((1, 60), (2, 58))),
        h.make_unit(
            "901",
            kind="postal",
            postal_mode=None,
            entitled=0,
            voters=20,
            invalid=0,
            valid=20,
            votes=((1, 12), (2, 8)),
        ),
        h.make_unit(
            "902",
            kind="postal",
            postal_mode=None,
            entitled=0,
            voters=10,
            invalid=0,
            valid=10,
            votes=((1, 6), (2, 4)),
        ),
    )
    s_units = (
        h.make_unit("1", postal_mode="separate", votes=((1, 60), (2, 58))),
        h.make_unit(
            "001",
            kind="postal",
            postal_mode=None,
            entitled=0,
            voters=30,
            invalid=0,
            valid=30,
            votes=((1, 18), (2, 12)),
        ),
    )
    second = h.make_election("w1", units=s_units)
    primary = h.make_election("w1", units=p_units, second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is True
    assert sec.note is not None
    assert "postal districts compared as total only" in sec.note
