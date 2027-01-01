"""Behaviour tests for places-by-party ranking and shared-basis context."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from fractions import Fraction
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen._glance_rules import exact_option_share
from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.findings import (
    compute_places_findings,
    evaluate_places_shared_basis,
    rank_places_for_option,
)
from wahlen.model import BilingualText, ContestRow, NoteRow
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit


def _place_row(slug: str, basis: str) -> dict[str, Any]:
    return {
        "slug": slug,
        "name": slug.title(),
        "basis": basis,
        "contests": [
            {
                "kind": "single",
                "turnout": {"basis": basis, "valid": 20},
                "options": [
                    {
                        "party_key": "alpha",
                        "printed_name": "Alpha",
                        "printed_short": "ALP",
                        "votes": 10,
                        "share_percent": 50.0,
                    }
                ],
                "findings": {
                    "most_votes": [
                        {
                            "party_key": "alpha",
                            "printed_name": "Alpha",
                            "printed_short": "ALP",
                        }
                    ]
                },
            }
        ],
    }


def test_ranked_places_carry_municipality_and_references_on_shared_basis() -> None:
    """When one refused place differs in basis, ranked places still carry shared-basis context."""
    muni_bb = {
        "kind": "single",
        "turnout": {"basis": "ballot_box", "valid": 60},
        "options": [
            {
                "party_key": "alpha",
                "printed_name": "Alpha",
                "printed_short": "ALP",
                "votes": 30,
                "share_percent": 50.0,
                "folded": False,
                "against": [],
            }
        ],
    }
    ref = {
        "area": {"key": "990000000000"},
        "result": [],
        "ballot_box_result": [
            {
                "kind": "single",
                "turnout": {"basis": "ballot_box"},
                "options": [
                    {
                        "party_key": "alpha",
                        "printed_name": "Alpha",
                        "printed_short": "ALP",
                        "votes": 9,
                        "share_percent": 45.0,
                    }
                ],
            }
        ],
    }
    detail = {
        "places": [
            _place_row("p", "ballot_box"),
            _place_row("q", "ballot_box"),
            _place_row("r", "without_postal"),
        ],
        "result": [{**muni_bb, "turnout": {"basis": "all", "valid": 60}}],
        "ballot_box_result": [muni_bb],
        "references": [ref],
    }
    findings = compute_places_findings(
        detail, place_refusals={"r": BilingualText("Grund", "Reason")}
    )[0]
    assert findings["basis"] == "unknown"
    assert findings["shared_basis"] == "ballot_box"
    assert findings["comparable"] is True

    party = findings["parties"][0]
    assert [p["slug"] for p in party["places"]] == ["p", "q"]
    assert party.get("ranking_municipality") == {"share_percent": 50.0, "votes": 30}
    assert party.get("ranking_municipality_reason") is None
    assert party.get("ranking_references") == [
        {"area_key": "990000000000", "name": "ALP", "share_percent": 45.0, "votes": 9}
    ]


def test_withheld_place_on_other_basis_preserves_ranking_references_end_to_end(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """End-to-end: a refused place on another basis does not erase ranking references or reason."""
    ev = BilingualText("Test.", "Test.")
    cfg = PlacesConfig(
        places=tuple(
            PlaceDef(
                slug=slug,
                name=slug.title(),
                periods=(
                    PlacePeriod(
                        from_date=date(2000, 1, 1),
                        to_date=None,
                        numbers=(num,),
                        evidence=ev,
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            )
            for slug, num in (("adorf", "1"), ("bdorf", "2"), ("cdorf", "3"))
        ),
        unresolved=(),
    )
    registry = build_party_registry(
        (
            PartyIdentity("alpha", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("beta", "BET", "Beta Partei", "party", ("BET",)),
        )
    )
    votes = ((1, 60), (2, 40))
    units = tuple(
        helpers.make_unit(
            str(i),
            postal_mode="included" if i == 3 else "separate",
            entitled=200,
            voters=100,
            invalid=0,
            valid=100,
            votes=votes,
        )
        for i in (1, 2, 3)
    )
    contest = ContestRow(
        "second_vote", 1, (helpers.make_option(1, "ALP"), helpers.make_option(2, "BET"))
    )
    ref_area = ReferenceAreaDef(
        level="country", key="990000000000", name=BilingualText("Land", "Land")
    )
    ref_in = ReferenceTotalInput(
        area=ref_area,
        election_kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        result_status="final",
        source_key="ref-2025",
        sha256="c" * 64,
        contests=(
            ReferenceContestInput(
                "second_vote",
                1,
                (
                    ReferenceBasisInput(
                        basis="all",
                        districts=10,
                        entitled=1000,
                        entitled_with_card=100,
                        voters=700,
                        voters_with_card=100,
                        invalid=0,
                        valid=700,
                        options=(
                            ReferenceOptionInput(1, "ALP", "ALP", "list", 400),
                            ReferenceOptionInput(2, "BET", "BET", "list", 300),
                        ),
                    ),
                    ReferenceBasisInput(
                        basis="ballot_box",
                        districts=8,
                        entitled=1000,
                        entitled_with_card=100,
                        voters=500,
                        voters_with_card=5,
                        invalid=0,
                        valid=500,
                        options=(
                            ReferenceOptionInput(1, "ALP", "ALP", "list", 300),
                            ReferenceOptionInput(2, "BET", "BET", "list", 200),
                        ),
                    ),
                ),
            ),
        ),
    )
    el = replace(
        helpers.make_election(
            "wahl-2025",
            election_date=date(2025, 2, 23),
            contests=(contest,),
            units=units,
            notes=(NoteRow("area_key_district_mismatch", "x", source_ref=units[2].source_ref),),
        ),
        references=(ref_in,),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el,),
        places_config=cfg,
        party_registry=registry,
    )
    detail = get_election(data, helpers.invented_ars, "wahl-2025")
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{helpers.invented_ars}/elections/wahl-2025", detail
    )

    pf = detail["places_findings"][0]
    assert pf["basis"] == "unknown"
    assert pf["shared_basis"] == "ballot_box"
    assert pf["comparable"] is True
    party = pf["parties"][0]
    assert [p["slug"] for p in party["places"]] == ["adorf", "bdorf"]
    assert [p["slug"] for p in party["missing_places"]] == ["cdorf"]
    assert party.get("ranking_references") == [
        {"area_key": "990000000000", "name": "ALP", "share_percent": 60.0, "votes": 300}
    ]
    assert party.get("ranking_municipality") is None
    assert isinstance(party.get("ranking_municipality_reason"), dict)


def test_rank_places_for_option_ranks_by_exact_fraction_not_rounded_share() -> None:
    """Two places with identical 1-decimal share still rank by exact votes/valid fraction."""
    # Place A: 4000 / 10000 = 40.00% (rounds to 40.0); Place B: 4004 / 10000 = 40.04% (also 40.0).
    place_a = {
        "slug": "adorf",
        "name": "Adorf",
        "basis": "ballot_box",
        "contests": [
            {
                "kind": "second_vote",
                "turnout": {"basis": "ballot_box", "valid": 10000},
                "options": [
                    {
                        "party_key": "alpha",
                        "printed_name": "Alpha",
                        "printed_short": "ALP",
                        "votes": 4000,
                        "share_percent": 40.0,
                    }
                ],
            }
        ],
    }
    place_b = {
        "slug": "bdorf",
        "name": "Bdorf",
        "basis": "ballot_box",
        "contests": [
            {
                "kind": "second_vote",
                "turnout": {"basis": "ballot_box", "valid": 10000},
                "options": [
                    {
                        "party_key": "alpha",
                        "printed_name": "Alpha",
                        "printed_short": "ALP",
                        "votes": 4004,
                        "share_percent": 40.0,
                    }
                ],
            }
        ],
    }
    _, comp, reason, entries = evaluate_places_shared_basis([place_a, place_b], "second_vote")
    ranked, missing = rank_places_for_option(
        ("party", "alpha"),
        places=[place_a, place_b],
        place_entries=entries,
        contest_kind="second_vote",
        contest_comparable=comp,
        comparison_reason=reason,
    )
    assert missing == []
    assert [r["slug"] for r in ranked] == ["bdorf", "adorf"]
    assert [r["share_percent"] for r in ranked] == [40.0, 40.0]
    assert [r["votes"] for r in ranked] == [4004, 4000]


def test_ranking_references_reason_when_reference_only_exists_on_other_basis() -> None:
    """When ranking references are empty on shared_basis, a bilingual reason explains why."""
    muni_bb = {
        "kind": "second_vote",
        "turnout": {"basis": "ballot_box", "valid": 40},
        "options": [
            {
                "party_key": "alpha",
                "printed_name": "Alpha",
                "printed_short": "ALP",
                "votes": 20,
                "share_percent": 50.0,
                "folded": False,
                "against": [],
            }
        ],
    }
    # Reference publishes 'all' only, no ballot_box_result (mirrors a state election with mixed
    # postal districts where places are comparable on ballot_box).
    ref_all_only = {
        "area": {"key": "990000000000"},
        "result": [
            {
                "kind": "second_vote",
                "options": [
                    {
                        "party_key": "alpha",
                        "printed_name": "Alpha",
                        "printed_short": "ALP",
                        "votes": 400,
                        "share_percent": 40.0,
                    }
                ],
            }
        ],
        "ballot_box_result": [],
    }
    p1 = _place_row("p", "ballot_box")
    p2 = _place_row("q", "ballot_box")
    p1["contests"][0]["kind"] = "second_vote"
    p2["contests"][0]["kind"] = "second_vote"
    detail = {
        "places": [p1, p2],
        "result": [{**muni_bb, "turnout": {"basis": "all", "valid": 40}}],
        "ballot_box_result": [muni_bb],
        "references": [ref_all_only],
    }
    pf = compute_places_findings(detail)[0]
    assert pf["shared_basis"] == "ballot_box"
    assert pf["comparable"] is True
    party = pf["parties"][0]
    assert party["ranking_references"] == []
    assert isinstance(party.get("ranking_references_reason"), dict)
    assert party["ranking_references_reason"]["de"]
    assert party["ranking_references_reason"]["en"]


def test_single_counted_place_with_figure_is_listed_in_places_not_missing() -> None:
    """A single place that has a figure appears in places, not missing_places."""
    muni_bb = {
        "kind": "single",
        "turnout": {"basis": "ballot_box", "valid": 20},
        "options": [
            {
                "party_key": "alpha",
                "printed_name": "Alpha",
                "printed_short": "ALP",
                "votes": 10,
                "share_percent": 50.0,
                "folded": False,
                "against": [],
            }
        ],
    }
    detail = {
        "places": [_place_row("p", "ballot_box")],
        "result": [{**muni_bb, "turnout": {"basis": "all", "valid": 20}}],
        "ballot_box_result": [muni_bb],
        "references": [],
    }
    pf = compute_places_findings(detail)[0]
    assert pf["shared_basis"] == "ballot_box"
    assert pf["comparable"] is False
    party = pf["parties"][0]
    assert [p["slug"] for p in party["places"]] == ["p"]
    assert party["missing_places"] == []


def test_two_same_basis_places_plus_one_other_basis_ranks_the_two_and_marks_third_missing() -> None:
    """When two places share ballot_box and a third counts all, the two rank and the third is missing."""
    p1 = _place_row("p", "ballot_box")
    p1["contests"][0]["options"][0]["votes"] = 12
    p1["contests"][0]["options"][0]["share_percent"] = 60.0
    p2 = _place_row("q", "ballot_box")
    p2["contests"][0]["options"][0]["votes"] = 8
    p2["contests"][0]["options"][0]["share_percent"] = 40.0
    p3 = _place_row("r", "all")

    muni_bb = {
        "kind": "single",
        "turnout": {"basis": "ballot_box", "valid": 40},
        "options": [
            {
                "party_key": "alpha",
                "printed_name": "Alpha",
                "printed_short": "ALP",
                "votes": 20,
                "share_percent": 50.0,
                "folded": False,
                "against": [],
            }
        ],
    }
    ref = {
        "area": {"key": "990000000000"},
        "result": [],
        "ballot_box_result": [
            {
                "kind": "single",
                "turnout": {"basis": "ballot_box"},
                "options": [
                    {
                        "party_key": "alpha",
                        "printed_name": "Alpha",
                        "printed_short": "ALP",
                        "votes": 9,
                        "share_percent": 45.0,
                    }
                ],
            }
        ],
    }
    detail = {
        "places": [p1, p2, p3],
        "result": [{**muni_bb, "turnout": {"basis": "all", "valid": 60}}],
        "ballot_box_result": [muni_bb],
        "references": [ref],
    }
    pf = compute_places_findings(detail)[0]
    assert pf["shared_basis"] == "mixed"
    assert pf["comparable"] is False
    party = pf["parties"][0]
    assert [p["slug"] for p in party["places"]] == ["p", "q"]
    assert [m["slug"] for m in party["missing_places"]] == ["r"]
    assert party["ranking_municipality"] == {"share_percent": 50.0, "votes": 20}
    assert party["ranking_municipality_reason"] is None
    assert party["ranking_references"] == [
        {"area_key": "990000000000", "name": "ALP", "share_percent": 45.0, "votes": 9}
    ]
    assert party["ranking_references_reason"] is None


def test_exact_option_share_uses_rational_votes_and_falls_back_to_share() -> None:
    """``exact_option_share`` prefers votes/valid and falls back to printed share when unstated."""
    assert exact_option_share(1, 3, 33.3) == Fraction(1, 3)
    assert exact_option_share(None, 100, 33.3) == Fraction("33.3")
    assert exact_option_share(10, 0, 10.0) == Fraction("10.0")
