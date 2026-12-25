"""Mutation-killing and shared-comparability unit tests (L5 and M7)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.answers import (
    get_election,
    get_elections,
    get_history,
    get_place,
    list_places,
    prepare_wahlen_data,
)
from wahlen.math_rules import REASON_DIFFERENT_KIND, comparison_refusal_reason
from wahlen.model import BilingualText, ContestRow, GapDef, NoteRow
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit

REG = load_party_registry()


def _places(*groups: tuple[str, list[str]], unresolved: list[dict[str, Any]] | None = None) -> Any:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": slug,
                    "name": slug.title(),
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1)},
                            "numbers": nums,
                            "evidence": f"Evidence for {slug}",
                        }
                    ],
                }
                for slug, nums in groups
            ],
            "unresolved": unresolved or [],
        },
        Path("places.toml"),
    )


def _el(
    h: Any,
    slug: str,
    el_date: date,
    units: tuple[Any, ...],
    opts: tuple[str, ...] = ("CDU", "SPD"),
    **kwargs: Any,
) -> Any:
    return h.make_election(
        slug,
        election_date=el_date,
        units=units,
        contests=(
            ContestRow(
                kind="second_vote",
                position=1,
                options=tuple(h.make_option(i + 1, name) for i, name in enumerate(opts)),
            ),
        ),
        **kwargs,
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


def test_l5_and_m7_shares_order_gaps_unresolved_and_evidence(helpers: Any) -> None:
    h = helpers
    assert (
        comparison_refusal_reason(
            prev_kind="federal", curr_kind="european", prev_basis="all", curr_basis="all"
        )
        == REASON_DIFFERENT_KIND
    )

    pl = _places(
        ("a", ["1"]),
        unresolved=[
            {
                "election": "w2013",
                "reason": {"de": "2013 ungeklärt", "en": "2013 unresolved"},
            }
        ],
    )
    # invalid > 0 (voters=100, invalid=20, valid=80) and opt1 < opt2 guard denominator & sorting
    e1 = _el(
        h,
        "w2009",
        date(2009, 9, 27),
        (
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=20,
                valid=80,
                votes=((1, 20), (2, 60)),
            ),
        ),
    )
    e_unres = _el(
        h,
        "w2013",
        date(2013, 9, 22),
        (
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=20,
                valid=80,
                votes=((1, 30), (2, 50)),
            ),
        ),
    )
    e2 = _el(
        h,
        "w2017",
        date(2017, 9, 24),
        (
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=20,
                valid=80,
                votes=((1, 20), (2, 60)),
            ),
        ),
    )
    e3 = _el(
        h,
        "w2025",
        date(2025, 2, 23),
        (
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=20,
                valid=80,
                votes=((1, 24), (2, 56)),
            ),
        ),
    )
    gap = GapDef(
        "federal",
        date(2021, 9, 26),
        date(2021, 9, 26),
        "everything",
        BilingualText("2021 fehlt", "2021 missing"),
    )
    data = _prep(h, (e1, e_unres, e2, e3), pl, gaps=(gap,))

    # 1. getElections newest first
    slugs = [e["slug"] for e in get_elections(data, h.invented_ars)["elections"]]
    assert slugs == ["w2025", "w2017", "w2013", "w2009"]

    # 2. Shares use valid (80), not voters (100), and options sorted most votes first
    d_2009 = get_election(data, h.invented_ars, "w2009")
    opts_2009 = d_2009["result"][0]["options"]
    assert [o["party_key"] for o in opts_2009] == ["spd", "cdu"]
    assert opts_2009[0]["share_percent"] == 75.0
    assert opts_2009[1]["share_percent"] == 25.0

    # 3. L5: declared gap refuses BOTH getHistory join AND getElection comparison
    hist = get_history(data, h.invented_ars, "federal")
    spd_hist_pts = next(s["points"] for s in hist["series"] if s["party"]["key"] == "spd")
    pt_2025 = next(p for p in spd_hist_pts if p["election"] == "w2025")
    assert pt_2025["joined"] is False
    assert pt_2025["break_reason"]["en"] == "2021 missing"
    d_2025 = get_election(data, h.invented_ars, "w2025")
    assert d_2025["result"][0]["options"][0]["comparison"]["with"] is None
    assert d_2025["result"][0]["options"][0]["comparison"]["reason"]["en"] == "2021 missing"

    # 4. Unresolved election between two resolved ones breaks getPlace & evidence is non-empty
    pl_list = list_places(data, h.invented_ars)
    assert pl_list["places"][0]["membership"][0]["evidence"] == "Evidence for a"
    p_det = get_place(data, h.invented_ars, "a")
    assert p_det["membership"][0]["evidence"] == "Evidence for a"
    spd_place_pts = next(
        s["points"] for s in p_det["kinds"][0]["series"] if s["party"]["key"] == "spd"
    )
    assert [p["election"] for p in spd_place_pts] == ["w2009", "w2017", "w2025"]
    assert spd_place_pts[1]["joined"] is False
    assert spd_place_pts[1]["break_reason"]["en"] == "2013 unresolved"


def test_m7_missing_election_between_and_get_place_joint_postal(helpers: Any) -> None:
    h = helpers
    e1 = _el(
        h,
        "w1",
        date(2013, 9, 22),
        (
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 50), (2, 40), (3, 10)),
            ),
        ),
        ("CDU", "SPD", "AfD"),
    )
    e2 = _el(
        h,
        "w2",
        date(2017, 9, 24),
        (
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
        ("CDU", "SPD"),
    )
    e3 = _el(
        h,
        "w3",
        date(2021, 9, 26),
        (
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 45), (2, 40), (3, 15)),
            ),
        ),
        ("CDU", "SPD", "AfD"),
    )
    d_miss = _prep(h, (e1, e2, e3), _places(("a", ["1"])))
    afd_pts = next(
        s["points"]
        for s in get_history(d_miss, h.invented_ars, "federal")["series"]
        if s["party"]["key"] == "afd"
    )
    assert [p["election"] for p in afd_pts] == ["w1", "w3"]
    assert afd_pts[1]["joined"] is False

    # getPlace municipality_series forwards joint_postal when basis is not ballot_box
    e_jp1 = _el(
        h,
        "jp1",
        date(2017, 9, 24),
        (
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
        notes=(NoteRow("joint_postal_district", "Joint postal key.", None),),
    )
    e_jp2 = _el(
        h,
        "jp2",
        date(2021, 9, 26),
        (
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 55), (2, 45)),
            ),
        ),
        notes=(NoteRow("joint_postal_district", "Joint postal key.", None),),
    )
    d_jp = _prep(h, (e_jp1, e_jp2), _places(("a", ["1"])))
    muni_pts = get_place(d_jp, h.invented_ars, "a")["kinds"][0]["municipality_series"][0]["points"]
    assert muni_pts[1]["joined"] is False
