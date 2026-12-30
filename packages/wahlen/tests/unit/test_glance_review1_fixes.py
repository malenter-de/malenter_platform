"""Regression tests reproducing and verifying findings from review_1."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_history, get_place, prepare_wahlen_data
from wahlen.model import BilingualText, ContestRow, UnitRow
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig, UnresolvedElection
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit


def _registry() -> Any:
    return build_party_registry(
        (
            PartyIdentity("alpha", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("beta", "BET", "Beta Partei", "party", ("BET",)),
            PartyIdentity("gamma", "GAM", "Gamma Liste", "voter_group", ("GAM",)),
            PartyIdentity("delta", "DEL", "Delta Partei", "party", ("DEL",)),
        )
    )


def _places_cfg(*, unresolved: tuple[UnresolvedElection, ...] = ()) -> PlacesConfig:
    ev = BilingualText(de="Testzuordnung.", en="Test assignment.")
    return PlacesConfig(
        places=tuple(
            PlaceDef(
                slug=slug,
                name=name,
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
            for slug, name, num in (
                ("zedernhof", "Zedernhof", "1"),
                ("ahornfeld", "Ahornfeld", "2"),
            )
        ),
        unresolved=unresolved,
    )


def _two_place_units(
    helpers: Any,
    u1_votes: tuple[tuple[int, int], ...],
    u2_votes: tuple[tuple[int, int], ...],
    postal_votes: tuple[tuple[int, int], ...],
) -> tuple[UnitRow, ...]:
    v1 = sum(v for _, v in u1_votes)
    v2 = sum(v for _, v in u2_votes)
    vp = sum(v for _, v in postal_votes)
    return (
        helpers.make_unit(
            "1",
            postal_mode="separate",
            entitled=400,
            voters=v1,
            invalid=0,
            valid=v1,
            votes=u1_votes,
        ),
        helpers.make_unit(
            "2",
            postal_mode="separate",
            entitled=600,
            voters=v2,
            invalid=0,
            valid=v2,
            votes=u2_votes,
        ),
        helpers.make_unit(
            "901",
            kind="postal",
            postal_mode=None,
            entitled=0,
            with_card=0,
            voters=vp,
            invalid=0,
            valid=vp,
            votes=postal_votes,
        ),
    )


def _make_ref(
    slug: str,
    el_date: date,
    opts_all: tuple[tuple[str, int], ...],
    opts_bb: tuple[tuple[str, int], ...],
) -> ReferenceTotalInput:
    area = ReferenceAreaDef(level="country", key="990000000000", name=BilingualText("Land", "Land"))

    def _basis(name: str, items: tuple[tuple[str, int], ...], dist: int) -> ReferenceBasisInput:
        val = sum(v for _, v in items)
        return ReferenceBasisInput(
            basis="all" if name == "all" else "ballot_box",
            districts=dist,
            entitled=val + 200,
            entitled_with_card=100,
            voters=val + 5,
            voters_with_card=100 if name == "all" else 5,
            invalid=5,
            valid=val,
            options=tuple(
                ReferenceOptionInput(i + 1, "list", n, n, v) for i, (n, v) in enumerate(items)
            ),
        )

    return ReferenceTotalInput(
        area=area,
        election_kind="federal",
        election_date=el_date,
        round=1,
        result_status="final",
        source_key=f"ref-{slug}",
        sha256="b" * 64,
        contests=(
            ReferenceContestInput(
                "second_vote",
                1,
                (_basis("all", opts_all, 10), _basis("ballot_box", opts_bb, 8)),
            ),
        ),
    )


def test_place_without_latest_election_does_not_claim_latest(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """L2: when the kind's latest election is unresolved for places, ended parties stay false."""
    c3 = ContestRow(
        "second_vote",
        1,
        (
            helpers.make_option(1, "ALP"),
            helpers.make_option(2, "BET"),
            helpers.make_option(3, "GAM"),
        ),
    )
    c2 = ContestRow(
        "second_vote", 1, (helpers.make_option(1, "ALP"), helpers.make_option(2, "BET"))
    )
    el1 = replace(
        helpers.make_election(
            "wahl-2021",
            election_date=date(2021, 9, 26),
            contests=(c3,),
            units=_two_place_units(
                helpers,
                ((1, 120), (2, 80), (3, 40)),
                ((1, 180), (2, 120), (3, 60)),
                ((1, 60), (2, 40), (3, 20)),
            ),
        ),
        references=(
            _make_ref(
                "wahl-2021",
                date(2021, 9, 26),
                (("ALP", 500), ("BET", 300), ("GAM", 100)),
                (("ALP", 350), ("BET", 200), ("GAM", 60)),
            ),
        ),
    )
    el2 = replace(
        helpers.make_election(
            "wahl-2025",
            election_date=date(2025, 2, 23),
            contests=(c2,),
            units=_two_place_units(
                helpers, ((1, 150), (2, 90)), ((1, 210), (2, 150)), ((1, 80), (2, 40))
            ),
        ),
        references=(
            _make_ref(
                "wahl-2025",
                date(2025, 2, 23),
                (("ALP", 550), ("BET", 350)),
                (("ALP", 380), ("BET", 240)),
            ),
        ),
    )
    cfg = _places_cfg(
        unresolved=(
            UnresolvedElection(
                election="wahl-2025",
                reason=BilingualText(
                    de="Wahlbezirke 2025 noch nicht zugeordnet.",
                    en="2025 polling districts not yet assigned to places.",
                ),
            ),
        )
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el1, el2),
        places_config=cfg,
        party_registry=_registry(),
    )
    ars = helpers.invented_ars
    hist = get_history(data, ars, "federal")
    pl = get_place(data, ars, "zedernhof")
    wahlen_validator.validate("getHistory", f"/v1/elections/{ars}/history/federal", hist)
    wahlen_validator.validate("getPlace", f"/v1/elections/{ars}/places/zedernhof", pl)

    hist_by_key = {s["party"]["key"]: s["stood_in_latest"] for s in hist["series"]}
    assert hist_by_key == {"alpha": True, "beta": True, "gamma": False}

    kind_entry = pl["kinds"][0]
    place_by_key = {s["party"]["key"]: s["stood_in_latest"] for s in kind_entry["series"]}
    muni_by_key = {
        s["party"]["key"]: s["stood_in_latest"] for s in kind_entry["municipality_series"]
    }
    ref_by_key = {
        s["party"]["key"]: s["stood_in_latest"] for s in kind_entry["reference_series"][0]["series"]
    }
    assert place_by_key["gamma"] is False
    assert muni_by_key["gamma"] is False
    assert ref_by_key["gamma"] is False
    assert muni_by_key["alpha"] is True
    assert place_by_key["alpha"] is True
    assert ref_by_key["alpha"] is True


def test_zero_votes_at_latest_is_not_ended(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """M1: a party declared with zero votes locally or with votes in the reference is not ended."""
    c4 = ContestRow(
        "second_vote",
        1,
        (
            helpers.make_option(1, "ALP"),
            helpers.make_option(2, "BET"),
            helpers.make_option(3, "GAM"),
            helpers.make_option(4, "DEL"),
        ),
    )
    c3_del_zero = ContestRow(
        "second_vote",
        1,
        (
            helpers.make_option(1, "ALP"),
            helpers.make_option(2, "BET"),
            helpers.make_option(3, "DEL"),
        ),
    )
    el1 = replace(
        helpers.make_election(
            "wahl-2021",
            election_date=date(2021, 9, 26),
            contests=(c4,),
            units=_two_place_units(
                helpers,
                ((1, 100), (2, 80), (3, 30), (4, 10)),
                ((1, 150), (2, 120), (3, 40), (4, 15)),
                ((1, 50), (2, 40), (3, 10), (4, 5)),
            ),
        ),
        references=(
            _make_ref(
                "wahl-2021",
                date(2021, 9, 26),
                (("ALP", 500), ("BET", 300), ("GAM", 100), ("DEL", 40)),
                (("ALP", 350), ("BET", 200), ("GAM", 60), ("DEL", 25)),
            ),
        ),
    )
    el2 = replace(
        helpers.make_election(
            "wahl-2025",
            election_date=date(2025, 2, 23),
            contests=(c3_del_zero,),
            units=_two_place_units(
                helpers,
                ((1, 120), (2, 90), (3, 0)),
                ((1, 180), (2, 130), (3, 0)),
                ((1, 60), (2, 50), (3, 0)),
            ),
        ),
        references=(
            _make_ref(
                "wahl-2025",
                date(2025, 2, 23),
                (("ALP", 550), ("BET", 350), ("DEL", 50)),
                (("ALP", 380), ("BET", 240), ("DEL", 35)),
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el1, el2),
        places_config=_places_cfg(),
        party_registry=_registry(),
    )
    ars = helpers.invented_ars
    hist = get_history(data, ars, "federal")
    pl = get_place(data, ars, "zedernhof")
    wahlen_validator.validate("getHistory", f"/v1/elections/{ars}/history/federal", hist)
    wahlen_validator.validate("getPlace", f"/v1/elections/{ars}/places/zedernhof", pl)

    own_stood = {s["party"]["key"]: s["stood_in_latest"] for s in hist["series"]}
    ref_stood = {
        s["party"]["key"]: s["stood_in_latest"] for s in hist["reference_series"][0]["series"]
    }
    assert own_stood["gamma"] is False
    assert ref_stood["gamma"] is False
    assert own_stood["delta"] is True
    assert ref_stood["delta"] is True

    pl_kind = pl["kinds"][0]
    pl_own = {s["party"]["key"]: s["stood_in_latest"] for s in pl_kind["series"]}
    pl_muni = {s["party"]["key"]: s["stood_in_latest"] for s in pl_kind["municipality_series"]}
    pl_ref = {
        s["party"]["key"]: s["stood_in_latest"] for s in pl_kind["reference_series"][0]["series"]
    }
    assert pl_own["delta"] is True
    assert pl_muni["delta"] is True
    assert pl_ref["delta"] is True
    assert pl_own["gamma"] is False
    assert pl_muni["gamma"] is False
    assert pl_ref["gamma"] is False
