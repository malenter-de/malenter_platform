"""Failing-first regression tests for wa-answers review findings (L1, L2, L4, L5, L6)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.answers import get_election, get_place, prepare_wahlen_data
from wahlen.checks import run_election_checks
from wahlen.model import NoteRow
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


def _prep(h: Any, elections: tuple[Any, ...], pl: Any, **kwargs: Any) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=REG,
        **kwargs,
    )


# --- L1: Null is not zero in units_equal_total and second_source ---


def test_l1_second_source_turnout_only_without_votes_passes(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    sec_tot = h.make_unit(
        "",
        kind="total",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=(),
    )
    second = h.make_election("w1", units=(sec_tot,))
    el = h.make_election("w1", units=(u1,), second_sources=(second,))
    checks = run_election_checks(el, places_config=pl, party_registry=REG)
    sec_chk = next(c for c in checks if c.name == "second_source")
    assert sec_chk.passed is True
    assert sec_chk.note is not None
    assert "cdu" in sec_chk.note and "spd" in sec_chk.note
    assert "overall result" in sec_chk.note.lower() and "district" in sec_chk.note.lower()


def test_l1_second_source_missing_one_option_passes(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    sec_tot = h.make_unit(
        "",
        kind="total",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60),),
    )
    second = h.make_election("w1", units=(sec_tot,))
    el = h.make_election("w1", units=(u1,), second_sources=(second,))
    checks = run_election_checks(el, places_config=pl, party_registry=REG)
    sec_chk = next(c for c in checks if c.name == "second_source")
    assert sec_chk.passed is True
    assert sec_chk.note is not None
    assert "spd" in sec_chk.note
    assert "overall result" in sec_chk.note.lower() and "district" in sec_chk.note.lower()


def test_l1_units_without_entitled_against_total_with_entitled_passes(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=None,
        with_card=None,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    tot = h.make_unit(
        "",
        kind="total",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    el = h.make_election("w1", units=(u1,), printed_totals=(tot,))
    checks = run_election_checks(el, places_config=pl, party_registry=REG)
    tot_chk = next(c for c in checks if c.name == "units_equal_total")
    assert tot_chk.passed is True


def test_l1_incomplete_unit_null_figures_not_treated_as_zero_in_total(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=100,
        voters=60,
        invalid=0,
        valid=60,
        votes=((1, 35), (2, 25)),
    )
    u2 = h.make_unit(
        "2",
        postal_mode="included",
        entitled=None,
        with_card=None,
        voters=None,
        invalid=None,
        valid=None,
        votes=(),
    )
    tot_only_u1 = h.make_unit(
        "",
        kind="total",
        postal_mode="included",
        entitled=100,
        voters=60,
        invalid=0,
        valid=60,
        votes=((1, 35), (2, 25)),
    )
    el = h.make_election("w1", units=(u1, u2), printed_totals=(tot_only_u1,))
    checks = run_election_checks(el, places_config=pl, party_registry=REG)
    assert "units_equal_total" not in {c.name for c in checks}


# --- L2: Ballot-box result after included-postal election gives basis reason ---


def test_l2_ballot_box_result_after_included_election_gives_basis_reason(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    e1 = h.make_election(
        "landtagswahl-2012",
        kind="state",
        election_date=date(2012, 5, 6),
        units=(
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=140,
                invalid=0,
                valid=140,
                votes=((1, 80), (2, 60)),
            ),
        ),
    )
    e2 = h.make_election(
        "landtagswahl-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(
            h.make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 55), (2, 45)),
            ),
            h.make_unit(
                "901",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=40,
                invalid=0,
                valid=40,
                votes=((1, 25), (2, 15)),
            ),
        ),
    )
    det = get_election(_prep(h, (e1, e2), pl), h.invented_ars, "landtagswahl-2017")
    bb_comp = det["ballot_box_result"][0]["options"][0]["comparison"]
    assert bb_comp["with"] is None
    assert "zählgrundlage" in bb_comp["reason"]["de"].lower()
    assert "basis" in bb_comp["reason"]["en"].lower()


# --- L4: Partner accepted only in exact reader wording; all other phrasings refuse all ---


@pytest.mark.parametrize(
    "note_message",
    [
        "Ballot box 1 was counted with districts 2-3.",
        "Ballot box 1 was counted with polling district 2 / 3.",
        "Ballot box 1 was counted with district 2 + 3.",
        "Ballot box 1 was counted with polling district 2 as well as polling district 3.",
        "Ballot box 1 was counted with district 2.",
    ],
)
def test_l4_non_reader_merged_partner_phrasings_refuse_all_places(
    note_message: str,
    helpers: Any,
) -> None:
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
        notes=(NoteRow("merged_ballot_box", note_message, "f:1"),),
    )
    det = get_election(_prep(h, (e1, e2), pl), h.invented_ars, "w2")
    for place_res in det["places"]:
        assert place_res["contests"][0]["options"][0]["comparison"]["with"] is None


# --- L5: Override outside every period does not inherit period 0's break or skip later breaks ---


def test_l5_override_outside_periods_does_not_inherit_earlier_break(helpers: Any) -> None:
    h = helpers
    pl = parse_places_config(
        {
            "place": [
                {
                    "slug": "a",
                    "name": "A",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1), "to": date(2005, 12, 31)},
                            "numbers": ["1"],
                            "evidence": {"de": "Abschnitt 0", "en": "p0"},
                            "comparable_with_next": False,
                            "break_reason": {"de": "Bruch 2005.", "en": "2005 break."},
                        },
                        {
                            "elections": {"from": date(2006, 1, 1), "to": date(2010, 12, 31)},
                            "numbers": ["1"],
                            "evidence": {"de": "Abschnitt 1", "en": "p1"},
                            "comparable_with_next": True,
                        },
                        {
                            "elections": {"from": date(2015, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Abschnitt 2", "en": "p2"},
                        },
                        {
                            "election": "w2012",
                            "numbers": ["1"],
                            "evidence": {"de": "Ausnahme 2012", "en": "override 2012"},
                            "comparable_with_next": True,
                        },
                    ],
                }
            ]
        },
        Path("places.toml"),
    )
    e05 = h.make_election("w2005", election_date=date(2005, 9, 18), units=(h.make_unit("1"),))
    e09 = h.make_election("w2009", election_date=date(2009, 9, 27), units=(h.make_unit("1"),))
    e12 = h.make_election("w2012", election_date=date(2012, 5, 6), units=(h.make_unit("1"),))
    e16 = h.make_election("w2016", election_date=date(2016, 9, 18), units=(h.make_unit("1"),))

    data = _prep(h, (e05, e09, e12, e16), pl)
    d16 = get_election(data, h.invented_ars, "w2016")
    assert d16["places"][0]["contests"][0]["options"][0]["comparison"]["with"] == "w2012"


def test_l5_override_outside_periods_honours_break_before_and_after_override(helpers: Any) -> None:
    h = helpers
    pl = parse_places_config(
        {
            "place": [
                {
                    "slug": "a",
                    "name": "A",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1), "to": date(2005, 12, 31)},
                            "numbers": ["1"],
                            "evidence": {"de": "Abschnitt 0", "en": "p0"},
                            "comparable_with_next": True,
                        },
                        {
                            "elections": {"from": date(2006, 1, 1), "to": date(2010, 12, 31)},
                            "numbers": ["1"],
                            "evidence": {"de": "Abschnitt 1", "en": "p1"},
                            "comparable_with_next": False,
                            "break_reason": {"de": "Bruch 2010.", "en": "2010 break."},
                        },
                        {
                            "elections": {"from": date(2015, 1, 1), "to": date(2018, 12, 31)},
                            "numbers": ["1"],
                            "evidence": {"de": "Abschnitt 2", "en": "p2"},
                            "comparable_with_next": False,
                            "break_reason": {"de": "Bruch 2018.", "en": "2018 break."},
                        },
                        {
                            "elections": {"from": date(2020, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Abschnitt 3", "en": "p3"},
                        },
                        {
                            "election": "w2012",
                            "numbers": ["1"],
                            "evidence": {"de": "Ausnahme 2012", "en": "override 2012"},
                            "comparable_with_next": True,
                        },
                    ],
                }
            ]
        },
        Path("places.toml"),
    )
    e09 = h.make_election("w2009", election_date=date(2009, 9, 27), units=(h.make_unit("1"),))
    e12 = h.make_election("w2012", election_date=date(2012, 5, 6), units=(h.make_unit("1"),))
    e21 = h.make_election("w2021", election_date=date(2021, 9, 26), units=(h.make_unit("1"),))

    data = _prep(h, (e09, e12, e21), pl)
    d12 = get_election(data, h.invented_ars, "w2012")
    comp12 = d12["places"][0]["contests"][0]["options"][0]["comparison"]
    assert comp12["with"] is None
    assert "2010 break" in comp12["reason"]["en"]

    d21 = get_election(data, h.invented_ars, "w2021")
    comp21 = d21["places"][0]["contests"][0]["options"][0]["comparison"]
    assert comp21["with"] is None
    assert "2018 break" in comp21["reason"]["en"]


# --- L6: Place with postal votes included is refused when joint_postal_district is present ---


def test_l6_place_with_included_postal_and_joint_postal_note_is_refused(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    e1 = h.make_election(
        "w1",
        kind="state",
        election_date=date(2012, 5, 6),
        units=(
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=140,
                invalid=0,
                valid=140,
                votes=((1, 80), (2, 60)),
            ),
        ),
    )
    e2 = h.make_election(
        "w2",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=130,
                invalid=0,
                valid=130,
                votes=((1, 70), (2, 60)),
            ),
        ),
        notes=(NoteRow("joint_postal_district", "Postal votes stand under a joint key.", None),),
    )
    data = _prep(h, (e1, e2), pl)
    d2 = get_election(data, h.invented_ars, "w2")
    p_comp = d2["places"][0]["contests"][0]["options"][0]["comparison"]
    assert p_comp["with"] is None
    assert "joint postal" in p_comp["reason"]["en"].lower()

    pd = get_place(data, h.invented_ars, "a")
    state_kind = pd["kinds"][0]
    assert state_kind["series"][0]["points"][1]["joined"] is False
    assert "joint postal" in state_kind["series"][0]["points"][1]["break_reason"]["en"].lower()
    assert state_kind["turnout"]["points"][1]["joined"] is False
