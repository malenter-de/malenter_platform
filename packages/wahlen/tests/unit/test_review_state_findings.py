"""Failing-first tests for review findings L1, L3 and L5 from review-answers-state.md."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.checks import (
    CheckFailureError,
    run_election_checks,
)
from wahlen.math_rules import REASON_UNKNOWN_BASIS
from wahlen.model import (
    ContestRow,
    NoteRow,
    OptionRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyMappingError, load_party_registry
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


def _prep(h: Any, elections: tuple[Any, ...], pl: Any, **kwargs: Any) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=REG,
        **kwargs,
    )


def _two_contest_unit(
    number: str,
    *,
    v1: tuple[int, int],
    v2: tuple[int, int],
    inv1: int | None = 0,
    inv2: int | None = 0,
    val1: int | None = None,
    val2: int | None = None,
    postal_mode: Any = "included",
) -> UnitRow:
    s1 = v1[0] + v1[1]
    s2 = v2[0] + v2[1]
    return UnitRow(
        area_key="031590016016",
        number=number,
        printed_name=None,
        kind="ballot_box",
        postal_mode=postal_mode,
        source_ref=f"f.csv:u{number}",
        contests=(
            UnitContestRow(
                contest_kind="first_vote",
                contest_position=1,
                turnout=TurnoutRow(
                    entitled=200,
                    voters=s1 + (inv1 or 0),
                    invalid=inv1,
                    valid=s1 if val1 is None else val1,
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
                    valid=s2 if val2 is None else val2,
                ),
                votes=(VoteRow(1, v2[0]), VoteRow(2, v2[1])),
            ),
        ),
    )


# --- L1: foreign zero-vote local groups in a statewide second source ---


def test_l1_foreign_zero_group_in_second_source_statewide_table(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_contest = ContestRow(
        kind="single",
        position=1,
        options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
    )
    s_contest = ContestRow(
        kind="single",
        position=1,
        options=(
            h.make_option(1, "CDU"),
            h.make_option(2, "SPD"),
            h.make_option(3, "1. WG Langeneß-Oland"),
        ),
    )
    p_u1 = h.make_unit(
        "1",
        contest_kind="single",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    s_tot = h.make_unit(
        "",
        kind="total",
        contest_kind="single",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40), (3, 0)),
    )
    second = h.make_election(
        "gw-2018",
        kind="municipal_council",
        contests=(s_contest,),
        printed_totals=(s_tot,),
    )
    primary = h.make_election(
        "gw-2018",
        kind="municipal_council",
        contests=(p_contest,),
        units=(p_u1,),
        second_sources=(second,),
    )
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is True


def test_l1_foreign_nonzero_group_in_second_source_still_raises(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_contest = ContestRow(
        kind="single",
        position=1,
        options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
    )
    s_contest = ContestRow(
        kind="single",
        position=1,
        options=(
            h.make_option(1, "CDU"),
            h.make_option(2, "SPD"),
            h.make_option(3, "1. WG Langeneß-Oland"),
        ),
    )
    p_u1 = h.make_unit(
        "1",
        contest_kind="single",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    s_tot = h.make_unit(
        "",
        kind="total",
        contest_kind="single",
        postal_mode="included",
        entitled=200,
        voters=105,
        invalid=0,
        valid=105,
        votes=((1, 60), (2, 40), (3, 5)),
    )
    second = h.make_election(
        "gw-2018",
        kind="municipal_council",
        contests=(s_contest,),
        printed_totals=(s_tot,),
    )
    primary = h.make_election(
        "gw-2018",
        kind="municipal_council",
        contests=(p_contest,),
        units=(p_u1,),
        second_sources=(second,),
    )
    with pytest.raises(PartyMappingError, match="Langeneß-Oland"):
        run_election_checks(primary, places_config=pl, party_registry=REG)


# --- L3: four parts of a second source left out without a word ---


def test_l3_postal_entitled_mismatch_fails_second_source(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_units = (
        h.make_unit("1", postal_mode="separate"),
        h.make_unit(
            "901",
            kind="postal",
            postal_mode=None,
            entitled=0,
            voters=30,
            invalid=0,
            valid=30,
            votes=((1, 18), (2, 12)),
        ),
    )
    s_units = (
        h.make_unit("1", postal_mode="separate"),
        h.make_unit(
            "901",
            kind="postal",
            postal_mode=None,
            entitled=77,
            voters=30,
            invalid=0,
            valid=30,
            votes=((1, 18), (2, 12)),
        ),
    )
    second = h.make_election("w1", units=s_units)
    primary = h.make_election("w1", units=p_units, second_sources=(second,))
    with pytest.raises(CheckFailureError, match="entitled"):
        run_election_checks(primary, places_config=pl, party_registry=REG)


def test_l3_two_independent_candidates_swapped_fail_second_source(helpers: Any) -> None:
    h = helpers
    # Independent direct candidates are declared as party-less, as in parties.toml.
    reg = replace(REG, unaligned_labels=REG.unaligned_labels | {"Bewerber Alpha", "Bewerber Beta"})
    pl = _places(("a", ["1"]))
    opts = (
        h.make_option(1, "CDU"),
        OptionRow(2, "candidate", "Bewerber Alpha", "Bewerber Alpha", "c2"),
        OptionRow(3, "candidate", "Bewerber Beta", "Bewerber Beta", "c3"),
    )
    contest = ContestRow("first_vote", 1, opts)
    p_u1 = h.make_unit(
        "1",
        contest_kind="first_vote",
        postal_mode="included",
        entitled=200,
        voters=108,
        invalid=0,
        valid=108,
        votes=((1, 50), (2, 50), (3, 8)),
    )
    s_u1 = h.make_unit(
        "1",
        contest_kind="first_vote",
        postal_mode="included",
        entitled=200,
        voters=108,
        invalid=0,
        valid=108,
        votes=((1, 50), (2, 8), (3, 50)),
    )
    second = h.make_election("w1", contests=(contest,), units=(s_u1,))
    primary = h.make_election("w1", contests=(contest,), units=(p_u1,), second_sources=(second,))
    with pytest.raises(CheckFailureError):
        run_election_checks(primary, places_config=pl, party_registry=reg)


def test_l3_extra_contest_only_in_second_source_is_reported(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    c_both = (
        ContestRow("first_vote", 1, (h.make_option(1, "CDU"), h.make_option(2, "SPD"))),
        ContestRow("second_vote", 2, (h.make_option(1, "CDU"), h.make_option(2, "SPD"))),
    )
    p_u1 = h.make_unit(
        "1",
        contest_kind="second_vote",
        contest_position=2,
        postal_mode="included",
        entitled=200,
        voters=118,
        invalid=0,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    s_u1 = _two_contest_unit("1", v1=(60, 58), v2=(60, 58), inv1=0, inv2=0)
    second = h.make_election("w1", contests=c_both, units=(s_u1,))
    primary = h.make_election("w1", contests=(c_both[1],), units=(p_u1,), second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.status == "not_compared"
    assert sec.note is not None
    assert "first_vote" in sec.note


def test_l3_same_contest_kind_at_different_position_not_called_no_shared_kind(
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    c_p = ContestRow("second_vote", 2, (h.make_option(1, "CDU"), h.make_option(2, "SPD")))
    c_s = ContestRow("second_vote", 1, (h.make_option(1, "CDU"), h.make_option(2, "SPD")))
    p_u1 = h.make_unit("1", contest_kind="second_vote", contest_position=2, postal_mode="included")
    s_u1 = h.make_unit("1", contest_kind="second_vote", contest_position=1, postal_mode="included")
    second = h.make_election("w1", contests=(c_s,), units=(s_u1,))
    primary = h.make_election("w1", contests=(c_p,), units=(p_u1,), second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.status == "not_compared"
    assert sec.note is not None
    assert "no shared contest kind" not in sec.note
    assert "position" in sec.note.lower()


# --- L5: included or unstated districts beside a postal district ---


def test_l5_included_districts_with_postal_keep_postal_votes_and_accurate_note(
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    prev = h.make_election(
        "ltw-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(h.make_unit("1", postal_mode="included"), h.make_unit("2", postal_mode="included")),
    )
    curr = h.make_election(
        "ltw-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit("1", postal_mode="included", voters=120, invalid=2, valid=118),
            h.make_unit("2", postal_mode="included", voters=120, invalid=2, valid=118),
            h.make_unit(
                "901",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=40,
                invalid=0,
                valid=40,
                votes=((1, 22), (2, 18)),
            ),
        ),
    )
    det = get_election(_prep(h, (prev, curr), pl), h.invented_ars, "ltw-2022")
    assert det["result"][0]["turnout"]["basis"] == "unknown"
    assert det["result"][0]["turnout"]["voters"] == 280
    assert det.get("notes"), "must explain contradictory included + postal districts"
    reason = det["result"][0]["options"][0]["comparison"]["reason"]
    assert reason is not None
    assert reason != REASON_UNKNOWN_BASIS.to_dict()


def test_l5_unstated_districts_with_postal_keep_postal_votes(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    el = h.make_election(
        "ltw-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit("1", postal_mode=None, voters=120, invalid=2, valid=118),
            h.make_unit("2", postal_mode=None, voters=120, invalid=2, valid=118),
            h.make_unit(
                "901",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=40,
                invalid=0,
                valid=40,
                votes=((1, 22), (2, 18)),
            ),
        ),
        notes=(NoteRow("postal_mode_unstated", "Unstated.", "fixture.csv:unit-ballot_box-1"),),
    )
    det = get_election(_prep(h, (el,), pl), h.invented_ars, "ltw-2022")
    assert det["result"][0]["turnout"]["basis"] == "unknown"
    assert det["result"][0]["turnout"]["voters"] == 280
    assert det.get("notes")


def test_l5_included_and_separate_without_postal_emits_note_and_accurate_reason(
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    prev = h.make_election(
        "ltw-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(h.make_unit("1", postal_mode="included"), h.make_unit("2", postal_mode="included")),
    )
    curr = h.make_election(
        "ltw-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit("1", postal_mode="included"),
            h.make_unit("2", postal_mode="separate"),
        ),
    )
    det = get_election(_prep(h, (prev, curr), pl), h.invented_ars, "ltw-2022")
    assert det["result"][0]["turnout"]["basis"] == "unknown"
    assert det.get("notes"), "must explain mixed included + separate without postal district"
    reason = det["result"][0]["options"][0]["comparison"]["reason"]
    assert reason is not None
    assert reason != REASON_UNKNOWN_BASIS.to_dict()
