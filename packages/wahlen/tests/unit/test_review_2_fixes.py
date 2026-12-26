"""Failing-first regression tests reproducing review 2 findings (M1-M3, L1-L5)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.answers import (
    get_election,
    get_history,
    get_place,
    list_places,
    prepare_wahlen_data,
)
from wahlen.checks import run_election_checks
from wahlen.model import ContestRow, NoteRow, TurnoutRow, UnitContestRow, UnitRow, VoteRow
from wahlen.parties import PartyMappingError, load_party_registry
from wahlen.places import (
    PlaceAssignmentError,
    PlaceConfigError,
    parse_places_config,
    resolve_election_places,
)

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
                            "elections": {"from": date(1980, 1, 1)},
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


# --- M1: Per-contest basis in getHistory (null-mode first_vote total vs all second_vote) ---


def test_m1_history_uses_each_contests_own_basis_and_never_joins_null_mode_first_vote(
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    contests = (
        ContestRow(
            kind="first_vote",
            position=1,
            options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
        ),
        ContestRow(
            kind="second_vote",
            position=2,
            options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
        ),
    )

    # 1998: second_vote per ballot_box + postal ('all'), first_vote only as null-mode total ('unknown')
    bb_98 = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name=None,
        kind="ballot_box",
        postal_mode="separate",
        source_ref="f98:1",
        contests=(
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(200, 40, 100, 0, 100),
                votes=(VoteRow(1, 55), VoteRow(2, 45)),
            ),
        ),
    )
    post_98 = UnitRow(
        area_key=h.invented_ars,
        number="901",
        printed_name=None,
        kind="postal",
        postal_mode=None,
        source_ref="f98:p",
        contests=(
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(0, 0, 50, 0, 50),
                votes=(VoteRow(1, 25), VoteRow(2, 25)),
            ),
        ),
    )
    tot_first_98 = UnitRow(
        area_key=h.invented_ars,
        number="",
        printed_name=None,
        kind="total",
        postal_mode=None,
        source_ref="f98:tot",
        contests=(
            UnitContestRow(
                contest_kind="first_vote",
                contest_position=1,
                turnout=TurnoutRow(200, 40, 150, 0, 150),
                votes=(VoteRow(1, 80), VoteRow(2, 70)),
            ),
        ),
    )
    e98 = h.make_election(
        "bundestagswahl-1998",
        election_date=date(1998, 9, 27),
        contests=contests,
        units=(bb_98, post_98),
        printed_totals=(tot_first_98,),
    )

    # 2002: both first_vote and second_vote on ballot_box + postal ('all')
    bb_02 = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name=None,
        kind="ballot_box",
        postal_mode="separate",
        source_ref="f02:1",
        contests=(
            UnitContestRow(
                contest_kind="first_vote",
                contest_position=1,
                turnout=TurnoutRow(200, 40, 100, 0, 100),
                votes=(VoteRow(1, 52), VoteRow(2, 48)),
            ),
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(200, 40, 100, 0, 100),
                votes=(VoteRow(1, 50), VoteRow(2, 50)),
            ),
        ),
    )
    post_02 = UnitRow(
        area_key=h.invented_ars,
        number="901",
        printed_name=None,
        kind="postal",
        postal_mode=None,
        source_ref="f02:p",
        contests=(
            UnitContestRow(
                contest_kind="first_vote",
                contest_position=1,
                turnout=TurnoutRow(0, 0, 50, 0, 50),
                votes=(VoteRow(1, 28), VoteRow(2, 22)),
            ),
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(0, 0, 50, 0, 50),
                votes=(VoteRow(1, 26), VoteRow(2, 24)),
            ),
        ),
    )
    e02 = h.make_election(
        "bundestagswahl-2002",
        election_date=date(2002, 9, 22),
        contests=contests,
        units=(bb_02, post_02),
    )

    data = _prep(h, (e98, e02), pl)
    hist = get_history(data, h.invented_ars, "federal")
    cdu_first = next(
        s for s in hist["series"] if s["party"]["key"] == "cdu" and s["contest"] == "first_vote"
    )
    cdu_second = next(
        s for s in hist["series"] if s["party"]["key"] == "cdu" and s["contest"] == "second_vote"
    )

    assert cdu_first["points"][0]["basis"] == "unknown"
    assert cdu_first["points"][1]["basis"] == "all"
    assert cdu_first["points"][1]["joined"] is False
    assert cdu_first["points"][1]["break_reason"] is not None
    assert cdu_second["points"][0]["basis"] == "all"
    assert cdu_second["points"][1]["joined"] is True


# --- M2: One-election override comparability and break enforcement ---


def test_m2_override_with_other_numbers_requires_explanation() -> None:
    with pytest.raises(PlaceConfigError, match="unexplained break"):
        parse_places_config(
            {
                "place": [
                    {
                        "slug": "a",
                        "name": "A",
                        "units": [
                            {
                                "elections": {"from": date(2000, 1, 1)},
                                "numbers": ["1"],
                                "evidence": {"de": "Basis", "en": "base"},
                            },
                            {
                                "election": "w2021",
                                "numbers": ["2"],
                                "evidence": {
                                    "de": "Ausnahme ohne Vergleichshinweis",
                                    "en": "override without comparability note",
                                },
                            },
                        ],
                    }
                ]
            },
            Path("places.toml"),
        )


def test_m2_override_declared_break_is_honoured_in_detail_series_and_membership(
    helpers: Any,
) -> None:
    h = helpers
    pl = parse_places_config(
        {
            "place": [
                {
                    "slug": "a",
                    "name": "A",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Basis", "en": "base"},
                        },
                        {
                            "election": "w2021",
                            "numbers": ["2"],
                            "evidence": {"de": "2021 verschoben", "en": "2021 moved"},
                            "comparable_with_next": False,
                            "break_reason": {
                                "de": "Grenze 2021 verschoben.",
                                "en": "Boundary moved in 2021.",
                            },
                        },
                    ],
                }
            ]
        },
        Path("places.toml"),
    )
    e17 = h.make_election("w2017", election_date=date(2017, 9, 24), units=(h.make_unit("1"),))
    e21 = h.make_election("w2021", election_date=date(2021, 9, 26), units=(h.make_unit("2"),))
    e25 = h.make_election("w2025", election_date=date(2025, 2, 23), units=(h.make_unit("1"),))

    data = _prep(h, (e17, e21, e25), pl)

    # 2021 vs 2017 refused; 2025 vs 2021 refused
    d21 = get_election(data, h.invented_ars, "w2021")
    d25 = get_election(data, h.invented_ars, "w2025")
    assert d21["places"][0]["contests"][0]["options"][0]["comparison"]["with"] is None
    assert (
        "Boundary moved"
        in d21["places"][0]["contests"][0]["options"][0]["comparison"]["reason"]["en"]
    )
    assert d25["places"][0]["contests"][0]["options"][0]["comparison"]["with"] is None
    assert (
        "Boundary moved"
        in d25["places"][0]["contests"][0]["options"][0]["comparison"]["reason"]["en"]
    )

    # Place series and membership reflect the break on both transitions
    pd = get_place(data, h.invented_ars, "a")
    pts = pd["kinds"][0]["series"][0]["points"]
    assert [p["joined"] for p in pts] == [False, False, False]
    assert "Boundary moved" in pts[1]["break_reason"]["en"]
    assert "Boundary moved" in pts[2]["break_reason"]["en"]

    lp = list_places(data, h.invented_ars)
    mem = lp["places"][0]["membership"]
    assert [m["comparable"] for m in mem] == [True, False, False]
    assert "Boundary moved" in mem[1]["break_reason"]["en"]
    assert "Boundary moved" in mem[2]["break_reason"]["en"]


# --- M3: Separate party identities (HP, B90/Gr, DIE GRAUEN) & duplicate key collision refusal ---


def test_m3_distinct_parties_have_distinct_keys_and_same_contest_collision_stops(
    helpers: Any,
) -> None:
    h = helpers
    assert REG.lookup(h.make_option(1, "HP")) != REG.lookup(
        h.make_option(2, "HUMANWIRTSCHAFTSPARTEI")
    )
    assert REG.lookup(h.make_option(1, "GRÜNE")) != REG.lookup(h.make_option(2, "B90/Gr"))
    assert REG.lookup(h.make_option(1, "DIE GRAUEN")) != REG.lookup(h.make_option(2, "Die Grauen"))

    # Two aliases of the same party in one contest must stop, naming both printed names
    colliding = (
        ContestRow(
            kind="second_vote",
            position=1,
            options=(h.make_option(1, "DIE LINKE"), h.make_option(2, "PDS")),
        ),
    )
    with pytest.raises(PartyMappingError) as exc_info:
        REG.map_contests(colliding, election="w1")
    msg = str(exc_info.value)
    assert "DIE LINKE" in msg and "PDS" in msg


# --- L1: Multiple partners in merged_ballot_box refuse every ballot-box place ---


def test_l1_merged_ballot_box_with_multiple_partners_refuses_all_places(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]), ("c", ["3"]), ("d", ["4"]))

    def _u(num: str, voters: int, ref: str | None = None) -> Any:
        return h.make_unit(
            num,
            entitled=200,
            voters=voters,
            invalid=0,
            valid=voters,
            votes=((1, voters // 2), (2, voters - voters // 2)),
            source_ref=ref,
        )

    e1 = h.make_election(
        "w1",
        election_date=date(2017, 9, 24),
        units=(_u("1", 60), _u("2", 100), _u("3", 90), _u("4", 80)),
    )
    e2 = h.make_election(
        "w2",
        election_date=date(2021, 9, 26),
        units=(_u("1", 0, "f:1"), _u("2", 130, "f:2"), _u("3", 120, "f:3"), _u("4", 84, "f:4")),
        notes=(
            NoteRow(
                "merged_ballot_box",
                "Ballot box 1 was counted with district 2 and district 3.",
                "f:1",
            ),
        ),
    )
    det = get_election(_prep(h, (e1, e2), pl), h.invented_ars, "w2")
    for place_res in det["places"]:
        assert place_res["contests"][0]["options"][0]["comparison"]["with"] is None


# --- L2: Second source silent (None) on entitled is not a mismatch ---


def test_l2_second_source_silent_on_entitled_is_no_mismatch(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit("1", entitled=200, voters=120, invalid=2, valid=118, votes=((1, 60), (2, 58)))
    sec_tot = h.make_unit(
        "",
        kind="total",
        postal_mode="excluded",
        entitled=None,
        with_card=None,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    second = h.make_election("w", units=(sec_tot,))
    el = h.make_election("w", units=(u1,), second_sources=(second,))
    checks = run_election_checks(el, places_config=pl, party_registry=REG)
    sec_chk = next(c for c in checks if c.name == "second_source")
    assert sec_chk.passed is True


# --- L3: places_complete omitted when an election has no polling districts ---


def test_l3_places_complete_left_out_without_districts(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    tot = h.make_unit(
        "", kind="total", postal_mode="included", entitled=200, voters=120, invalid=2, valid=118
    )
    el = h.make_election("w", printed_totals=(tot,))
    checks = run_election_checks(el, places_config=pl, party_registry=REG)
    assert "places_complete" not in {c.name for c in checks}


# --- L4: Two ballot boxes with the same number are refused ---


def test_l4_two_ballot_boxes_with_one_number_are_refused(helpers: Any) -> None:
    h = helpers
    pl = parse_places_config(
        {
            "place": [
                {
                    "slug": "a",
                    "name": "A",
                    "units": [
                        {
                            "elections": {"from": date(1980, 1, 1)},
                            "numbers": ["100000"],
                            "evidence": {"de": "Beleg", "en": "e"},
                        }
                    ],
                }
            ]
        },
        Path("places.toml"),
    )
    u_a = h.make_unit("100000", source_ref="f:line 2")
    u_b = h.make_unit("100000", source_ref="f:line 3")
    el = h.make_election("btw1987", election_date=date(1987, 1, 25), units=(u_a, u_b))
    with pytest.raises(PlaceAssignmentError, match="duplicate"):
        resolve_election_places(el, pl)


# --- L5: Unit without a contest row is not silently left out of municipality/place sums ---


def test_l5_unit_without_contest_row_is_not_silently_left_out(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    contests = (
        ContestRow(
            kind="first_vote",
            position=1,
            options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
        ),
        ContestRow(
            kind="second_vote",
            position=2,
            options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
        ),
    )
    u1 = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name=None,
        kind="ballot_box",
        postal_mode="included",
        source_ref="f:1",
        contests=(
            UnitContestRow(
                contest_kind="first_vote",
                contest_position=1,
                turnout=TurnoutRow(200, 0, 100, 0, 100),
                votes=(VoteRow(1, 60), VoteRow(2, 40)),
            ),
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(200, 0, 100, 0, 100),
                votes=(VoteRow(1, 55), VoteRow(2, 45)),
            ),
        ),
    )
    u2 = UnitRow(
        area_key=h.invented_ars,
        number="2",
        printed_name=None,
        kind="ballot_box",
        postal_mode="included",
        source_ref="f:2",
        contests=(
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(200, 0, 100, 0, 100),
                votes=(VoteRow(1, 50), VoteRow(2, 50)),
            ),
        ),
    )
    el = h.make_election(
        "w",
        contests=contests,
        units=(u1, u2),
        notes=(NoteRow("unpaired_contest_row", "District 2 has no first_vote row.", "f:2"),),
    )
    det = get_election(_prep(h, (el,), pl), h.invented_ars, "w")
    first = next(c for c in det["result"] if c["kind"] == "first_vote")
    assert first["turnout"]["voters"] is None
    assert first["turnout"]["valid"] is None
    assert all(o["votes"] is None for o in first["options"])
