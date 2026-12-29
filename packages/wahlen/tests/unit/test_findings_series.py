"""Unit tests for series/places/council findings and party-name permutation invariance."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from wahlen.findings import (
    annotate_council_seat_changes,
    compute_contest_findings,
    compute_folded_rest,
    compute_places_findings,
    compute_series_findings,
)

pytestmark = pytest.mark.unit


def _opt(
    party_key: str | None,
    name: str,
    votes: int | None,
    share: float | None,
    *,
    short: str | None = None,
    folded: bool = False,
    comp_with: str | None = None,
    comp_points: float | None = None,
    comp_votes: int | None = None,
    against: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "party_key": party_key,
        "kind": "party",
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
    valid: int = 1000,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "leads": kind in ("second_vote", "single"),
        "votes_per_voter": 1,
        "turnout": {
            "basis": basis,
            "entitled": 2000,
            "voters": valid,
            "valid": valid,
            "invalid": 0,
            "turnout_percent": 50.0,
        },
        "options": options,
    }


def test_series_findings_two_elections_ties_and_breaks() -> None:
    """Series findings handle two elections, ties, breaks, and reference series without comparison."""
    p_a = {"key": "a", "kind": "party", "name": "Alpha", "short_name": "Alpha"}
    p_b = {"key": "b", "kind": "party", "name": "Beta", "short_name": "Beta"}
    no_comp = {"with": None, "points": None, "votes": None, "reason": {"de": "1.", "en": "1."}}
    brk_comp = {
        "with": None,
        "points": None,
        "votes": None,
        "reason": {"de": "Bruch", "en": "Break"},
    }
    series = [
        {
            "party": p_a,
            "contest": "single",
            "points": [
                {
                    "election": "e1",
                    "date": "2018-05-06",
                    "votes": 500,
                    "share_percent": 50.0,
                    "joined": False,
                    "comparison": no_comp,
                },
                {
                    "election": "e2",
                    "date": "2023-05-14",
                    "votes": 400,
                    "share_percent": 40.0,
                    "joined": False,
                    "comparison": brk_comp,
                },
            ],
        },
        {
            "party": p_b,
            "contest": "single",
            "points": [
                {
                    "election": "e1",
                    "date": "2018-05-06",
                    "votes": 500,
                    "share_percent": 50.0,
                    "joined": False,
                    "comparison": no_comp,
                },
                {
                    "election": "e2",
                    "date": "2023-05-14",
                    "votes": 600,
                    "share_percent": 60.0,
                    "joined": False,
                    "comparison": brk_comp,
                },
            ],
        },
    ]
    sf = compute_series_findings(series)
    assert len(sf) == 1
    assert sf[0]["elections_count"] == 2
    assert sf[0]["compared_elections_count"] == 0
    assert [(x["party"]["key"], x["count"]) for x in sf[0]["led"]] == [("b", 2), ("a", 1)]
    assert sf[0]["led"][0]["elections"][0]["tied"] is True
    assert sf[0]["led"][0]["elections"][1]["tied"] is False
    assert sf[0]["first"]["election"] == "e1"
    assert sf[0]["last"]["election"] == "e2"

    # Reference series (no comparison field, joined=True on e2) counts 1 compared election.
    ref_series = deepcopy(series)
    for s in ref_series:
        for pt in s["points"]:
            pt.pop("comparison")
        s["points"][1]["joined"] = True
    rf = compute_series_findings(ref_series)
    assert rf[0]["compared_elections_count"] == 1


def test_places_findings_one_place_and_unknown_basis() -> None:
    """One place only puts that place in both lowest and highest; unknown basis omits extremes."""
    p_contest = _contest(
        [_opt("a", "Alpha", 300, 60.0), _opt("b", "Beta", 200, 40.0)],
        kind="single",
        basis="all",
        valid=500,
    )
    p_contest["findings"] = compute_contest_findings(p_contest)
    detail = {
        "result": [p_contest],
        "ballot_box_result": [],
        "references": [],
        "places": [{"slug": "solo", "name": "Solo", "basis": "all", "contests": [p_contest]}],
    }
    pf = compute_places_findings(detail)
    assert len(pf) == 1
    assert pf[0]["places_count"] == 1
    assert pf[0]["led"][0]["party_key"] == "a"
    assert pf[0]["parties"][0]["lowest"][0]["slug"] == "solo"
    assert pf[0]["parties"][0]["highest"][0]["slug"] == "solo"

    p_unk = deepcopy(p_contest)
    p_unk["turnout"]["basis"] = "unknown"
    detail_unk = {
        "result": [p_unk],
        "ballot_box_result": [],
        "references": [],
        "places": [{"slug": "solo", "name": "Solo", "basis": "unknown", "contests": [p_unk]}],
    }
    pf_unk = compute_places_findings(detail_unk)
    assert pf_unk[0]["basis"] == "unknown"
    assert pf_unk[0]["led"][0]["count"] == 1
    assert pf_unk[0]["parties"][0]["lowest"] == []
    assert pf_unk[0]["parties"][0]["highest"] == []


def test_council_seat_changes_with_unseparated_previous_group() -> None:
    """Seat changes are ``None`` when the previous council had an unseparated bucket."""
    payload: dict[str, Any] = {
        "seats": {
            "total": 20,
            "majority": 11,
            "groups": [
                {"name": "Alpha", "party_key": "a", "seats": 10, "direct_seats": None},
                {"name": "Beta", "party_key": "b", "seats": 6, "direct_seats": None},
                {"name": "NewList", "party_key": "new", "seats": 4, "direct_seats": None},
            ],
        },
        "earlier": [
            {
                "election": "gw-2018",
                "date": "2018-05-06",
                "seats": {
                    "total": 20,
                    "majority": 11,
                    "groups": [
                        {"name": "Alpha", "party_key": "a", "seats": 12, "direct_seats": None},
                        {"name": "Beta", "party_key": "b", "seats": 5, "direct_seats": None},
                        {"name": "Local", "party_key": "loc", "seats": 3, "direct_seats": None},
                    ],
                },
            },
            {
                "election": "gw-2013",
                "date": "2013-05-26",
                "seats": {
                    "total": 18,
                    "majority": 10,
                    "groups": [
                        {"name": "Alpha", "party_key": "a", "seats": 11, "direct_seats": None},
                        {
                            "name": "VoterGroups",
                            "party_key": None,
                            "seats": 7,
                            "direct_seats": None,
                        },
                    ],
                },
            },
        ],
    }
    annotate_council_seat_changes(payload)
    assert [g["seat_change"] for g in payload["earlier"][1]["seats"]["groups"]] == [None, None]
    assert [g["seat_change"] for g in payload["earlier"][0]["seats"]["groups"]] == [1, None, None]
    assert [g["seat_change"] for g in payload["seats"]["groups"]] == [-2, 1, 4]


def test_party_name_permutation_invariance() -> None:
    """Requirement 7: permuting party keys and names produces the exact same findings permuted."""
    perm = {
        "p-alpha": ("p-zulu", "Zulu", "ZUL"),
        "p-beta": ("p-yankee", "Yankee", "YAN"),
        "p-gamma": ("p-xray", "Xray", "XRA"),
        "p-delta": ("p-whiskey", "Whiskey", "WHI"),
        "p-eps": ("p-victor", "Victor", "VIC"),
    }
    inv = {new_k: old_k for old_k, (new_k, _, _) in perm.items()}

    def _remap_opt(o: dict[str, Any]) -> dict[str, Any]:
        out = deepcopy(o)
        pk = out.get("party_key")
        if pk in perm:
            nk, nn, ns = perm[pk]
            out["party_key"], out["printed_name"], out["printed_short"] = nk, nn, ns
            for ag in out.get("against", ()):
                ag["name"] = ns
        return out

    prev_c = _contest(
        [
            _opt("p-alpha", "Alpha", 320, 32.0, short="ALP"),
            _opt("p-beta", "Beta", 280, 28.0, short="BET"),
            _opt("p-gamma", "Gamma", 220, 22.0, short="GAM"),
            _opt("p-delta", "Delta", 100, 10.0, short="DEL"),
            _opt("p-eps", "Epsilon", 80, 8.0, short="EPS"),
        ],
    )
    curr_c = _contest(
        [
            _opt(
                "p-alpha",
                "Alpha",
                360,
                36.0,
                short="ALP",
                comp_with="e1",
                comp_points=4.0,
                comp_votes=40,
                against=[{"area_key": "R", "name": "ALP", "share_percent": 31.0, "points": 5.0}],
            ),
            _opt(
                "p-beta",
                "Beta",
                340,
                34.0,
                short="BET",
                comp_with="e1",
                comp_points=6.0,
                comp_votes=60,
                against=[{"area_key": "R", "name": "BET", "share_percent": 36.0, "points": -2.0}],
            ),
            _opt(
                "p-gamma",
                "Gamma",
                260,
                26.0,
                short="GAM",
                comp_with="e1",
                comp_points=4.0,
                comp_votes=40,
                against=[{"area_key": "R", "name": "GAM", "share_percent": 30.0, "points": -4.0}],
            ),
            _opt(
                "p-delta",
                "Delta",
                40,
                4.0,
                short="DEL",
                folded=True,
                comp_with="e1",
                comp_points=-6.0,
                comp_votes=-60,
                against=[{"area_key": "R", "name": "DEL", "share_percent": 3.0, "points": 1.0}],
            ),
        ],
    )
    prev_p = deepcopy(prev_c)
    prev_p["options"] = [_remap_opt(o) for o in prev_c["options"]]
    curr_p = deepcopy(curr_c)
    curr_p["options"] = [_remap_opt(o) for o in curr_c["options"]]

    f_orig = compute_contest_findings(curr_c, prev_contest=prev_c)
    f_perm = compute_contest_findings(curr_p, prev_contest=prev_p)
    assert f_orig is not None and f_perm is not None
    assert [o["party_key"] for o in f_orig["most_votes"]] == [
        inv[o["party_key"]] for o in f_perm["most_votes"]
    ]
    assert [(g["option"]["party_key"], g["points"]) for g in f_orig["largest_gain"]] == [
        (inv[g["option"]["party_key"]], g["points"]) for g in f_perm["largest_gain"]
    ]
    assert [(g["option"]["party_key"], g["points"]) for g in f_orig["largest_loss"]] == [
        (inv[g["option"]["party_key"]], g["points"]) for g in f_perm["largest_loss"]
    ]
    assert [o["party_key"] for o in f_orig["gone"]] == [inv[o["party_key"]] for o in f_perm["gone"]]
    assert [x["option"]["party_key"] for x in f_orig["against"][0]["most_above"]] == [
        inv[x["option"]["party_key"]] for x in f_perm["against"][0]["most_above"]
    ]
    assert [x["option"]["party_key"] for x in f_orig["against"][0]["most_below"]] == [
        inv[x["option"]["party_key"]] for x in f_perm["against"][0]["most_below"]
    ]
    assert compute_folded_rest(curr_c) == compute_folded_rest(curr_p)

    # Places findings permutation invariance.
    curr_c["findings"] = f_orig
    curr_p["findings"] = f_perm
    pf_orig = compute_places_findings(
        {
            "result": [curr_c],
            "ballot_box_result": [],
            "references": [],
            "places": [{"slug": "p1", "name": "P1", "basis": "all", "contests": [curr_c]}],
        }
    )[0]
    pf_perm = compute_places_findings(
        {
            "result": [curr_p],
            "ballot_box_result": [],
            "references": [],
            "places": [{"slug": "p1", "name": "P1", "basis": "all", "contests": [curr_p]}],
        }
    )[0]
    assert [x["party_key"] for x in pf_orig["led"]] == [inv[x["party_key"]] for x in pf_perm["led"]]
    assert [x["party_key"] for x in pf_orig["parties"]] == [
        inv[x["party_key"]] for x in pf_perm["parties"]
    ]

    # Series findings permutation invariance.
    def _mk_series(c1: dict[str, Any], c2: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for o in c1["options"]:
            pk = o["party_key"]
            o2 = next((x for x in c2["options"] if x["party_key"] == pk), None)
            pts = [
                {
                    "election": "e1",
                    "date": "2021-09-26",
                    "votes": o["votes"],
                    "share_percent": o["share_percent"],
                    "joined": False,
                    "comparison": {
                        "with": None,
                        "points": None,
                        "votes": None,
                        "reason": {"de": "1", "en": "1"},
                    },
                }
            ]
            if o2 is not None:
                pts.append(
                    {
                        "election": "e2",
                        "date": "2025-02-23",
                        "votes": o2["votes"],
                        "share_percent": o2["share_percent"],
                        "joined": True,
                        "comparison": o2["comparison"],
                    }
                )
            out.append(
                {
                    "party": {
                        "key": pk,
                        "kind": "party",
                        "name": o["printed_name"],
                        "short_name": o["printed_short"],
                    },
                    "contest": "second_vote",
                    "points": pts,
                }
            )
        return out

    sf_orig = compute_series_findings(_mk_series(prev_c, curr_c))[0]
    sf_perm = compute_series_findings(_mk_series(prev_p, curr_p))[0]
    assert [(x["party"]["key"], x["count"]) for x in sf_orig["led"]] == [
        (inv[x["party"]["key"]], x["count"]) for x in sf_perm["led"]
    ]
    assert [x["party"]["key"] for x in sf_orig["first"]["top_two"]] == [
        inv[x["party"]["key"]] for x in sf_perm["first"]["top_two"]
    ]
    assert [x["party"]["key"] for x in sf_orig["last"]["top_two"]] == [
        inv[x["party"]["key"]] for x in sf_perm["last"]["top_two"]
    ]

    # Ties under permutation: exact ties keep the same set and sort neutrally by the permuted label,
    # while a printed-point tie with unequal exact diffs keeps the exact leader first even when renamed last.
    tie_prev = _contest(
        [
            _opt("p-alpha", "Alpha", 3000, 30.0, short="ALP"),
            _opt("p-beta", "Beta", 3000, 30.0, short="BET"),
        ],
        valid=10000,
    )
    tie_curr = _contest(
        [
            _opt(
                "p-alpha",
                "Alpha",
                4029,
                40.3,
                short="ALP",
                comp_with="e1",
                comp_points=10.3,
                comp_votes=1029,
            ),
            _opt(
                "p-beta",
                "Beta",
                4026,
                40.3,
                short="BET",
                comp_with="e1",
                comp_points=10.3,
                comp_votes=1026,
            ),
        ],
        valid=10000,
    )
    exact_tie_top = _contest(
        [
            _opt("p-alpha", "Alpha", 5000, 50.0, short="ALP"),
            _opt("p-beta", "Beta", 5000, 50.0, short="BET"),
        ],
        valid=10000,
    )
    tie_prev_p = {**tie_prev, "options": [_remap_opt(o) for o in tie_prev["options"]]}
    tie_curr_p = {**tie_curr, "options": [_remap_opt(o) for o in tie_curr["options"]]}
    exact_tie_top_p = {
        **exact_tie_top,
        "options": [_remap_opt(o) for o in exact_tie_top["options"]],
    }

    ft_orig = compute_contest_findings(tie_curr, prev_contest=tie_prev)
    ft_perm = compute_contest_findings(tie_curr_p, prev_contest=tie_prev_p)
    assert ft_orig is not None and ft_perm is not None
    # p-alpha -> p-zulu ("ZUL" > "YAN") STILL ranks first on exact diff (+10.29 > +10.26).
    assert [g["option"]["party_key"] for g in ft_orig["largest_gain"]] == ["p-alpha", "p-beta"]
    assert [inv[g["option"]["party_key"]] for g in ft_perm["largest_gain"]] == ["p-alpha", "p-beta"]

    et_orig = compute_contest_findings(exact_tie_top)
    et_perm = compute_contest_findings(exact_tie_top_p)
    assert et_orig is not None and et_perm is not None
    # Exact tie on votes: same set, neutrally ordered by current label ("ALP"<"BET" vs "YAN"<"ZUL").
    assert [o["party_key"] for o in et_orig["most_votes"]] == ["p-alpha", "p-beta"]
    assert [o["party_key"] for o in et_perm["most_votes"]] == ["p-yankee", "p-zulu"]
    assert {inv[o["party_key"]] for o in et_perm["most_votes"]} == {"p-alpha", "p-beta"}
