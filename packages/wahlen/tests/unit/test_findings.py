"""Unit tests for pure ``wahlen.findings`` calculations and permutation invariance."""

from __future__ import annotations

from typing import Any

import pytest

from wahlen.findings import (
    ONE_VOTE_MATTERS_VALID_LIMIT,
    compute_contest_findings,
    compute_folded_rest,
    round_whole_percent,
    turnout_of_100,
)

pytestmark = pytest.mark.unit


def _opt(
    party_key: str | None,
    name: str,
    votes: int | None,
    share: float | None,
    *,
    short: str | None = None,
    kind: str = "party",
    folded: bool = False,
    comp_with: str | None = None,
    comp_points: float | None = None,
    comp_votes: int | None = None,
    against: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "party_key": party_key,
        "kind": kind,
        "printed_name": name,
        "printed_short": name if short is None else short,
        "votes": votes,
        "share_percent": share,
        "folded": folded,
        "comparison": {
            "with": comp_with,
            "points": comp_points,
            "votes": comp_votes,
            "reason": None if comp_with is not None else {"de": "Kein Vergleich.", "en": "None."},
        },
        "against": [] if against is None else against,
    }


def _contest(
    options: list[dict[str, Any]],
    *,
    kind: str = "second_vote",
    basis: str = "all",
    entitled: int | None = 10000,
    voters: int | None = 8000,
    valid: int | None = 8000,
    turnout_percent: float | None = 80.0,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "leads": kind in ("second_vote", "single"),
        "votes_per_voter": 1,
        "turnout": {
            "basis": basis,
            "entitled": entitled,
            "voters": voters,
            "valid": valid,
            "invalid": 0 if voters is not None and valid is not None else None,
            "turnout_percent": turnout_percent,
        },
        "options": options,
    }


def test_one_vote_matters_limit_and_uncounted() -> None:
    """``one_vote_matters`` flips strictly below 1,000 valid votes; uncounted returns ``None``."""
    assert ONE_VOTE_MATTERS_VALID_LIMIT == 1000

    c_below = _contest([_opt("a", "Alpha", 999, 100.0)], valid=999, voters=999)
    c_at = _contest([_opt("a", "Alpha", 1000, 100.0)], valid=1000, voters=1000)
    c_zero = _contest([_opt("a", "Alpha", 0, None)], valid=0, voters=0)
    c_empty = _contest([], valid=None, voters=None, turnout_percent=None)

    f_below = compute_contest_findings(c_below)
    f_at = compute_contest_findings(c_at)
    assert f_below is not None and f_below["one_vote_matters"] is True
    assert f_at is not None and f_at["one_vote_matters"] is False
    assert compute_contest_findings(c_zero) is None
    assert compute_folded_rest(c_zero) is None
    assert compute_contest_findings(c_empty) is None
    assert compute_folded_rest(c_empty) is None


def test_turnout_of_100_rounding_and_basis() -> None:
    """Whole-number turnout uses exact half-up rounding and is ``None`` outside full basis."""
    # 4946 / 10000 = 49.46% -> 49 (must NOT double-round via 49.5% -> 50).
    assert round_whole_percent(4946, 10000) == 49
    assert round_whole_percent(4950, 10000) == 50
    assert (
        turnout_of_100({"basis": "all", "voters": 4946, "entitled": 10000, "turnout_percent": 49.5})
        == 49
    )
    assert (
        turnout_of_100({"basis": "all", "voters": 4950, "entitled": 10000, "turnout_percent": 49.5})
        == 50
    )
    assert (
        turnout_of_100({"basis": "all", "voters": None, "entitled": None, "turnout_percent": 62.5})
        == 63
    )
    for basis in ("ballot_box", "without_postal", "postal", "unknown"):
        assert (
            turnout_of_100(
                {"basis": basis, "voters": 600, "entitled": 1000, "turnout_percent": 60.0}
            )
            is None
        )
    assert (
        turnout_of_100({"basis": "all", "voters": 600, "entitled": 1000, "turnout_percent": None})
        is None
    )


def test_folded_rest_exact_sum_and_share() -> None:
    """Folded rest sums exact integer votes and rounds the exact total share once."""
    # Three folded options of 144 / 10000 = 1.44% each (printed 1.4%; 3 * 1.4 = 4.2%,
    # while exact 432 / 10000 = 4.32% -> 4.3%).
    c = _contest(
        [
            _opt("a", "Alpha", 9568, 95.7, folded=False),
            _opt("b", "Beta", 144, 1.4, folded=True),
            _opt("c", "Gamma", 144, 1.4, folded=True),
            _opt("d", "Delta", 144, 1.4, folded=True),
        ],
        valid=10000,
    )
    assert compute_folded_rest(c) == {"count": 3, "votes": 432, "share_percent": 4.3}

    c_none_folded = _contest([_opt("a", "Alpha", 1000, 100.0, folded=False)], valid=1000)
    assert compute_folded_rest(c_none_folded) is None

    c_missing_votes = _contest(
        [
            _opt("a", "Alpha", 900, 90.0, folded=False),
            _opt("b", "Beta", None, 4.0, folded=True),
            _opt("c", "Gamma", 40, 4.0, folded=True),
        ],
        valid=1000,
    )
    assert compute_folded_rest(c_missing_votes) == {
        "count": 2,
        "votes": None,
        "share_percent": None,
    }


def test_contest_findings_tie_at_top_and_tie_in_gains() -> None:
    """Ties at the top and printed-point ties in gains/losses name all tied options in exact order."""
    # Previous election: valid = 10000; current: valid = 10000.
    # Alpha: 3000 -> 4029 (+10.29 pp, printed +10.3) -> ties Beta at printed +10.3; Alpha first by exact diff.
    # Beta:  3000 -> 4026 (+10.26 pp, printed +10.3)
    # Gamma: 2000 -> 1000 (-10.00 pp, printed -10.0) -> exact tie with Delta; Gamma before Delta alphabetically.
    # Delta: 1945 ->  945 (-10.00 pp, printed -10.0)
    prev = _contest(
        [
            _opt("a", "Alpha", 3000, 30.0),
            _opt("b", "Beta", 3000, 30.0),
            _opt("c", "Gamma", 2000, 20.0),
            _opt("d", "Delta", 1945, 19.5),
        ],
        valid=10000,
    )
    curr = _contest(
        [
            _opt("b", "Beta", 4026, 40.3, comp_with="prev-1", comp_points=10.3, comp_votes=1026),
            _opt("a", "Alpha", 4029, 40.3, comp_with="prev-1", comp_points=10.3, comp_votes=1029),
            _opt("c", "Gamma", 1000, 10.0, comp_with="prev-1", comp_points=-10.0, comp_votes=-1000),
            _opt("d", "Delta", 945, 9.5, comp_with="prev-1", comp_points=-10.0, comp_votes=-1000),
        ],
        valid=10000,
    )
    f = compute_contest_findings(curr, prev_contest=prev)
    assert f is not None
    assert [o["party_key"] for o in f["most_votes"]] == ["a"]
    assert f["change_state"] == "compared"
    assert f["compared_with"] == "prev-1"
    # Alpha had exact +10.29, Beta +10.26 -> both tied at printed +10.3, Alpha first.
    assert [(g["option"]["party_key"], g["points"]) for g in f["largest_gain"]] == [
        ("a", 10.3),
        ("b", 10.3),
    ]
    # Exact tie on -10.00 pp: Delta ("Delta") sorts strictly before Gamma ("Gamma").
    assert [(g["option"]["party_key"], g["points"]) for g in f["largest_loss"]] == [
        ("d", -10.0),
        ("c", -10.0),
    ]

    # Exact tie at the top names both tied leaders in alphabetical order.
    curr_tie_top = _contest(
        [_opt("b", "Beta", 5000, 50.0), _opt("a", "Alpha", 5000, 50.0)],
        valid=10000,
    )
    ft = compute_contest_findings(curr_tie_top)
    assert ft is not None
    assert [o["party_key"] for o in ft["most_votes"]] == ["a", "b"]


def test_contest_findings_no_gain_no_loss_and_not_compared() -> None:
    """All four ``change_state`` values are produced accurately."""
    # no_gain: existing parties only lost, new party has no comparison
    c_no_gain = _contest(
        [
            _opt("a", "Alpha", 400, 40.0, comp_with="e1", comp_points=-5.0, comp_votes=-50),
            _opt("b", "Beta", 300, 30.0, comp_with="e1", comp_points=-2.0, comp_votes=-20),
            _opt("c", "NewParty", 300, 30.0),
        ],
        valid=1000,
    )
    f1 = compute_contest_findings(c_no_gain)
    assert f1 is not None
    assert f1["change_state"] == "no_gain"
    assert f1["largest_gain"] == []
    assert [g["option"]["party_key"] for g in f1["largest_loss"]] == ["a"]

    # no_loss: all compared parties gained (e.g. a large vanished party left votes behind)
    c_no_loss = _contest(
        [
            _opt("a", "Alpha", 600, 60.0, comp_with="e1", comp_points=8.0, comp_votes=80),
            _opt("b", "Beta", 400, 40.0, comp_with="e1", comp_points=2.0, comp_votes=20),
        ],
        valid=1000,
    )
    f2 = compute_contest_findings(c_no_loss)
    assert f2 is not None
    assert f2["change_state"] == "no_loss"
    assert f2["largest_loss"] == []
    assert [g["option"]["party_key"] for g in f2["largest_gain"]] == ["a"]

    # not_compared: no option has a comparison
    c_none = _contest([_opt("a", "Alpha", 600, 60.0), _opt("b", "Beta", 400, 40.0)], valid=1000)
    f3 = compute_contest_findings(c_none, comparison_allowed=False)
    assert f3 is not None
    assert f3["change_state"] == "not_compared"
    assert f3["compared_with"] is None
    assert f3["largest_gain"] == []
    assert f3["largest_loss"] == []

    # All-zero diffs stay "compared" with empty gain and loss lists.
    c_flat = _contest(
        [_opt("a", "Alpha", 500, 50.0, comp_with="e1", comp_points=0.0, comp_votes=0)],
        valid=1000,
    )
    f4 = compute_contest_findings(c_flat)
    assert f4 is not None
    assert f4["change_state"] == "compared"
    assert f4["largest_gain"] == []
    assert f4["largest_loss"] == []


def test_contest_findings_group_option_excluded_from_all_rankings() -> None:
    """A ``group`` option is never a candidate even with the highest votes or largest rise."""
    prev = _contest(
        [
            _opt("others", "Sonstige", 200, 20.0, kind="group"),
            _opt("a", "Alpha", 500, 50.0),
            _opt("b", "Beta", 300, 30.0),
        ],
        valid=1000,
    )
    curr = _contest(
        [
            _opt(
                "others",
                "Sonstige",
                550,
                55.0,
                kind="group",
                comp_with="e1",
                comp_points=35.0,
                comp_votes=350,
                against=[
                    {"area_key": "00", "name": "Sonstige", "share_percent": 10.0, "points": 45.0}
                ],
            ),
            _opt(
                "a",
                "Alpha",
                300,
                30.0,
                comp_with="e1",
                comp_points=-20.0,
                comp_votes=-200,
                against=[
                    {"area_key": "00", "name": "Alpha", "share_percent": 35.0, "points": -5.0}
                ],
            ),
            _opt(
                "b",
                "Beta",
                150,
                15.0,
                comp_with="e1",
                comp_points=1.5,
                comp_votes=15,
                folded=True,
                against=[{"area_key": "00", "name": "Beta", "share_percent": 10.0, "points": 5.0}],
            ),
        ],
        valid=1000,
    )
    f = compute_contest_findings(curr, prev_contest=prev)
    assert f is not None
    assert [o["party_key"] for o in f["most_votes"]] == ["a"]
    # Folded non-group option IS a candidate; group option is NOT.
    assert [g["option"]["party_key"] for g in f["largest_gain"]] == ["b"]
    assert [g["option"]["party_key"] for g in f["largest_loss"]] == ["a"]
    assert f["against"] == [
        {
            "area_key": "00",
            "most_above": [
                {
                    "option": {
                        "party_key": "b",
                        "printed_name": "Beta",
                        "printed_short": "Beta",
                        "votes": 150,
                        "share_percent": 15.0,
                    },
                    "against_name": "Beta",
                    "against_share_percent": 10.0,
                    "points": 5.0,
                }
            ],
            "most_below": [
                {
                    "option": {
                        "party_key": "a",
                        "printed_name": "Alpha",
                        "printed_short": "Alpha",
                        "votes": 300,
                        "share_percent": 30.0,
                    },
                    "against_name": "Alpha",
                    "against_share_percent": 35.0,
                    "points": -5.0,
                }
            ],
        }
    ]

    # Even if a group option vanishes with >= 5%, it is never placed in gone[].
    curr_no_group = _contest(
        [_opt("a", "Alpha", 1000, 100.0, comp_with="e1", comp_points=50.0, comp_votes=500)],
        valid=1000,
    )
    f_gone = compute_contest_findings(curr_no_group, prev_contest=prev, comparison_allowed=True)
    assert f_gone is not None
    assert [o["party_key"] for o in f_gone["gone"]] == ["b"]


def test_contest_findings_gone_and_against_thresholds() -> None:
    """``gone[]`` requires >= 5% and allowed comparison; ``against[]`` requires >= 5% here or there."""
    prev = _contest(
        [
            _opt("a", "Alpha", 600, 60.0),
            _opt("van_big", "BigGone", 50, 5.0),
            _opt("van_small", "SmallGone", 49, 4.9),
        ],
        valid=1000,
    )
    curr = _contest(
        [
            _opt(
                "a",
                "Alpha",
                700,
                70.0,
                comp_with="e1",
                comp_points=10.0,
                comp_votes=100,
                against=[
                    {
                        "area_key": "REF",
                        "name": "Alpha/Allied",
                        "share_percent": 65.0,
                        "points": 5.0,
                    }
                ],
            ),
            _opt(
                "small_here_big_there",
                "Mid",
                30,
                3.0,
                against=[{"area_key": "REF", "name": "Mid", "share_percent": 12.0, "points": -9.0}],
            ),
            _opt(
                "tiny_both",
                "Tiny",
                20,
                2.0,
                against=[{"area_key": "REF", "name": "Tiny", "share_percent": 4.9, "points": -2.9}],
            ),
        ],
        valid=1000,
    )
    f = compute_contest_findings(curr, prev_contest=prev, comparison_allowed=True)
    assert f is not None
    assert [o["party_key"] for o in f["gone"]] == ["van_big"]
    assert f["against"][0]["most_above"][0]["against_name"] == "Alpha/Allied"
    assert f["against"][0]["most_below"][0]["option"]["party_key"] == "small_here_big_there"

    # Disallowed comparison clears gone[].
    f_refused = compute_contest_findings(curr, prev_contest=prev, comparison_allowed=False)
    assert f_refused is not None
    assert f_refused["gone"] == []
