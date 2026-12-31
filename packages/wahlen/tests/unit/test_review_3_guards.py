"""Unit tests for wa-answers review finding L3 (unguarded edits) and L4 exact reader wordings."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from wahlen.answers import (
    get_election,
    get_elections,
    get_history,
    get_place,
    get_turnout_history,
    prepare_wahlen_data,
)
from wahlen.checks import CheckFailureError, run_election_checks
from wahlen.model import (
    BilingualText,
    ContestRow,
    GapDef,
    NoteRow,
    ReadingContradictionError,
    reading_to_election_input,
)
from wahlen.parties import load_party_registry
from wahlen.places import PlaceAssignmentError, parse_places_config

pytestmark = pytest.mark.unit

REG = load_party_registry()


def _places(*groups: tuple[str, list[str]], unresolved: list[dict[str, Any]] | None = None) -> Any:
    raw: dict[str, Any] = {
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
    }
    if unresolved:
        raw["unresolved"] = unresolved
    return parse_places_config(raw, Path("places.toml"))


def _prep(h: Any, elections: tuple[Any, ...], pl: Any, **kwargs: Any) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=REG,
        **kwargs,
    )


def test_l3_gaps_published_in_get_elections_and_get_history(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    gap = GapDef(
        kind="federal",
        from_date=date(2013, 9, 22),
        to_date=date(2013, 9, 22),
        missing="everything",
        note=BilingualText(de="Fehlt 2013.", en="Missing 2013."),
    )
    e1 = h.make_election("w2009", election_date=date(2009, 9, 27), units=(h.make_unit("1"),))
    e2 = h.make_election("w2017", election_date=date(2017, 9, 24), units=(h.make_unit("1"),))
    data = _prep(h, (e1, e2), pl, gaps=(gap,))

    cat = get_elections(data, h.invented_ars)
    assert len(cat["gaps"]) == 1
    assert cat["gaps"][0]["from"] == "2013-09-22"

    hist = get_history(data, h.invented_ars, "federal")
    assert len(hist["gaps"]) == 1
    assert hist["gaps"][0]["note"]["en"] == "Missing 2013."


def test_l3_next_slug_and_second_sources_published_in_all_views(helpers: Any) -> None:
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
    sec = h.make_election("w2017", election_date=date(2017, 9, 24), units=(u1,))
    src_primary = h.make_source("p-2017", role="primary")
    src_second = h.make_source("s-2017", role="second_source")
    e1_base = h.make_election(
        "w2017",
        election_date=date(2017, 9, 24),
        units=(u1,),
        second_sources=(sec,),
    )
    e1 = type(e1_base)(
        **{**e1_base.__dict__, "sources": (src_primary, src_second)},
    )
    e2 = h.make_election("w2021", election_date=date(2021, 9, 26), units=(u1,))
    data = _prep(h, (e1, e2), pl)

    d17 = get_election(data, h.invented_ars, "w2017")
    d21 = get_election(data, h.invented_ars, "w2021")
    assert d17["next"] == "w2021"
    assert d21["next"] is None
    assert {s["id"] for s in d17["sources"]} == {"p-2017", "s-2017"}
    assert "s-2017" in {s["id"] for s in get_history(data, h.invented_ars, "federal")["sources"]}
    assert "s-2017" in {s["id"] for s in get_turnout_history(data, h.invented_ars)["sources"]}
    assert "s-2017" in {s["id"] for s in get_place(data, h.invented_ars, "a")["sources"]}


@pytest.mark.parametrize("field", ["entitled", "voters"])
def test_l3_units_equal_total_catches_wrong_entitled_and_voters(field: str, helpers: Any) -> None:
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
    tot_kwargs: dict[str, Any] = {
        "kind": "total",
        "postal_mode": "included",
        "entitled": 200,
        "voters": 120,
        "invalid": 2,
        "valid": 118,
        "votes": ((1, 60), (2, 58)),
    }
    tot_kwargs[field] += 1
    if field == "voters":
        tot_kwargs["invalid"] += 1
    tot = h.make_unit("", **tot_kwargs)
    el = h.make_election("w", units=(u1,), printed_totals=(tot,))
    with pytest.raises(CheckFailureError, match="units_equal_total"):
        run_election_checks(el, places_config=pl, party_registry=REG)


@pytest.mark.parametrize("field", ["entitled", "voters", "valid"])
def test_l3_second_source_catches_wrong_entitled_voters_and_valid(field: str, helpers: Any) -> None:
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
    sec_kwargs: dict[str, Any] = {
        "kind": "total",
        "postal_mode": "included",
        "entitled": 200,
        "voters": 120,
        "invalid": 2,
        "valid": 118,
        "votes": ((1, 60), (2, 58)),
    }
    sec_kwargs[field] += 1
    sec = h.make_election("w", units=(h.make_unit("", **sec_kwargs),))
    el = h.make_election("w", units=(u1,), second_sources=(sec,))
    with pytest.raises(CheckFailureError, match="second_source"):
        run_election_checks(el, places_config=pl, party_registry=REG)


def test_l3_votes_equal_valid_checks_postal_districts(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit(
        "1",
        postal_mode="separate",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    up = h.make_unit(
        "901",
        kind="postal",
        postal_mode=None,
        entitled=0,
        with_card=0,
        voters=50,
        invalid=0,
        valid=50,
        votes=((1, 25), (2, 20)),
    )
    el = h.make_election("w", units=(u1, up))
    with pytest.raises(CheckFailureError, match="votes_equal_valid"):
        run_election_checks(el, places_config=pl, party_registry=REG)


def test_l3_prepare_wahlen_data_refuses_election_in_unexplained_period_gap(helpers: Any) -> None:
    h = helpers
    pl = parse_places_config(
        {
            "place": [
                {
                    "slug": "a",
                    "name": "A",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1), "to": date(2010, 12, 31)},
                            "numbers": ["1"],
                            "evidence": {"de": "Früh", "en": "early"},
                            "comparable_with_next": True,
                        },
                        {
                            "elections": {"from": date(2020, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Spät", "en": "late"},
                        },
                    ],
                }
            ]
        },
        Path("places.toml"),
    )
    e_gap = h.make_election("w2015", election_date=date(2015, 5, 10), units=(h.make_unit("1"),))
    with pytest.raises(PlaceAssignmentError, match="unexplained gap"):
        _prep(h, (e_gap,), pl)


@pytest.mark.parametrize(
    ("meta_kwargs", "match_text"),
    [
        ({"kind": "federal", "election_date": date(2024, 6, 10), "year": 2024, "round": 1}, "date"),
        ({"kind": "federal", "election_date": None, "year": 2023, "round": 1}, "year"),
        ({"kind": "federal", "election_date": None, "year": 2024, "round": 2}, "round"),
    ],
)
def test_l3_reading_to_election_input_refuses_date_year_and_round_contradictions(
    meta_kwargs: dict[str, Any],
    match_text: str,
    helpers: Any,
) -> None:
    fake = SimpleNamespace(
        election=SimpleNamespace(**meta_kwargs),
        result_status="final",
        contests=(
            ContestRow(kind="second_vote", position=1, options=(helpers.make_option(1, "CDU"),)),
        ),
        units=(),
        printed_totals=(),
        notes=(),
    )
    with pytest.raises(ReadingContradictionError, match=match_text):
        reading_to_election_input(
            fake,
            slug="bundestagswahl-2024",
            kind="federal",
            election_date=date(2024, 6, 9),
            round_no=1,
            title=BilingualText(de="Test", en="Test"),
            sources=(helpers.make_source("s1"),),
        )


def test_l3_joint_postal_district_not_ignored_when_own_postal_exists(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit(
        "1",
        postal_mode="separate",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    up = h.make_unit(
        "901",
        kind="postal",
        postal_mode=None,
        entitled=0,
        with_card=0,
        voters=40,
        invalid=0,
        valid=40,
        votes=((1, 20), (2, 20)),
    )
    e1 = h.make_election("w1", election_date=date(2017, 9, 24), units=(u1, up))
    e2 = h.make_election(
        "w2",
        election_date=date(2021, 9, 26),
        units=(u1, up),
        notes=(NoteRow("joint_postal_district", "Shared postal district exists.", None),),
    )
    det = get_election(_prep(h, (e1, e2), pl), h.invented_ars, "w2")
    assert det["result"][0]["turnout"]["basis"] == "without_postal"
    assert det["result"][0]["options"][0]["comparison"]["with"] is None
    assert "joint postal" in det["result"][0]["options"][0]["comparison"]["reason"]["en"].lower()


def test_l3_gap_stops_comparison_of_ballot_box_result(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit(
        "1",
        postal_mode="separate",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    up = h.make_unit(
        "901",
        kind="postal",
        postal_mode=None,
        entitled=0,
        with_card=0,
        voters=40,
        invalid=0,
        valid=40,
        votes=((1, 20), (2, 20)),
    )
    e1 = h.make_election("w2009", election_date=date(2009, 9, 27), units=(u1, up))
    e2 = h.make_election("w2017", election_date=date(2017, 9, 24), units=(u1, up))
    gap = GapDef(
        kind="federal",
        from_date=date(2013, 9, 22),
        to_date=date(2013, 9, 22),
        missing="districts",
        note=BilingualText(de="Wahlbezirke 2013 fehlen.", en="2013 districts missing."),
    )
    det = get_election(_prep(h, (e1, e2), pl, gaps=(gap,)), h.invented_ars, "w2017")
    bb_comp = det["ballot_box_result"][0]["options"][0]["comparison"]
    assert bb_comp["with"] is None
    assert bb_comp["reason"]["en"] == "2013 districts missing."


def test_l3_unresolved_election_reason_preserved_in_next_elections_places(helpers: Any) -> None:
    h = helpers
    pl = _places(
        ("a", ["1"]),
        unresolved=[
            {
                "election": "w2013",
                "reason": {"de": "Zuordnung 2013 unklar.", "en": "2013 districts unresolved."},
            }
        ],
    )
    e1 = h.make_election("w2013", election_date=date(2013, 9, 22), units=(h.make_unit("1"),))
    e2 = h.make_election("w2017", election_date=date(2017, 9, 24), units=(h.make_unit("1"),))
    det = get_election(_prep(h, (e1, e2), pl), h.invented_ars, "w2017")
    p_comp = det["places"][0]["contests"][0]["options"][0]["comparison"]
    assert p_comp["with"] is None
    assert p_comp["reason"]["en"] == "2013 districts unresolved."


def test_l4_exact_wahlen_sh_reader_merged_partner_wording_refuses_only_pair(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]), ("c", ["3"]))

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
        "w1", election_date=date(2017, 9, 24), units=(_u("1", 60), _u("2", 100), _u("3", 90))
    )
    e2 = h.make_election(
        "w2",
        election_date=date(2021, 9, 26),
        units=(_u("1", 0, "f:1"), _u("2", 160, "f:2"), _u("3", 96, "f:3")),
        notes=(
            NoteRow(
                "merged_ballot_box",
                f"Polling district 001 ({h.invented_ars}) was counted in 002 / {h.invented_ars}",
                "f:1",
                partner_area=h.invented_ars,
                partner_number="002",
            ),
        ),
    )
    det = get_election(_prep(h, (e1, e2), pl), h.invented_ars, "w2")
    by_slug = {p["slug"]: p for p in det["places"]}
    assert by_slug["a"]["contests"][0]["options"][0]["comparison"]["with"] is None
    assert by_slug["b"]["contests"][0]["options"][0]["comparison"]["with"] is None
    assert by_slug["c"]["contests"][0]["options"][0]["comparison"]["with"] == "w1"
