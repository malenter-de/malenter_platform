"""Behaviour tests for latest-election presence and intervening line breaks."""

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
        ),
        unaligned_labels=frozenset({"Übrige"}),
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
    *,
    group_opts_all: tuple[tuple[str, int], ...] = (),
) -> ReferenceTotalInput:
    area = ReferenceAreaDef(level="country", key="990000000000", name=BilingualText("Land", "Land"))

    def _basis(
        name: str,
        items: tuple[tuple[str, int], ...],
        dist: int,
        groups: tuple[tuple[str, int], ...] = (),
    ) -> ReferenceBasisInput:
        val = sum(v for _, v in items) + sum(v for _, v in groups)
        opts = [
            ReferenceOptionInput(
                option_position=i + 1,
                printed_name=n,
                printed_short=n,
                option_kind="list",
                votes=v,
            )
            for i, (n, v) in enumerate(items)
        ] + [
            ReferenceOptionInput(
                option_position=len(items) + j + 1,
                printed_name=n,
                printed_short=n,
                option_kind="group",
                votes=v,
            )
            for j, (n, v) in enumerate(groups)
        ]
        return ReferenceBasisInput(
            basis="all" if name == "all" else "ballot_box",
            districts=dist,
            entitled=val + 200,
            entitled_with_card=100,
            voters=val + 5,
            voters_with_card=100 if name == "all" else 5,
            invalid=5,
            valid=val,
            options=tuple(opts),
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
                (_basis("all", opts_all, 10, group_opts_all), _basis("ballot_box", opts_bb, 8)),
            ),
        ),
    )


def _el_with_ref(
    helpers: Any,
    slug: str,
    el_date: date,
    contest: ContestRow,
    u1: tuple[tuple[int, int], ...],
    u2: tuple[tuple[int, int], ...],
    postal: tuple[tuple[int, int], ...],
    ref_all: tuple[tuple[str, int], ...] | None = None,
    ref_bb: tuple[tuple[str, int], ...] | None = None,
    ref_groups_all: tuple[tuple[str, int], ...] = (),
) -> Any:
    el = helpers.make_election(
        slug,
        election_date=el_date,
        contests=(contest,),
        units=_two_place_units(helpers, u1, u2, postal),
    )
    if ref_all is None or ref_bb is None:
        return el
    return replace(
        el,
        references=(_make_ref(slug, el_date, ref_all, ref_bb, group_opts_all=ref_groups_all),),
    )


def _build_three_election_scenario(
    helpers: Any,
    *,
    mid_contest: ContestRow,
    mid_u1: tuple[tuple[int, int], ...],
    mid_u2: tuple[tuple[int, int], ...],
    mid_postal: tuple[tuple[int, int], ...],
    mid_ref_all: tuple[tuple[str, int], ...],
    mid_ref_bb: tuple[tuple[str, int], ...],
    mid_ref_groups_all: tuple[tuple[str, int], ...] = (),
) -> Any:
    c3 = ContestRow(
        "second_vote",
        1,
        tuple(helpers.make_option(i, n) for i, n in enumerate(("ALP", "BET", "DEL"), 1)),
    )
    el1 = _el_with_ref(
        helpers,
        "wahl-2017",
        date(2017, 9, 24),
        c3,
        ((1, 100), (2, 80), (3, 20)),
        ((1, 150), (2, 120), (3, 30)),
        ((1, 50), (2, 40), (3, 10)),
        (("ALP", 500), ("BET", 300), ("DEL", 40)),
        (("ALP", 350), ("BET", 200), ("DEL", 25)),
    )
    el2 = _el_with_ref(
        helpers,
        "wahl-2021",
        date(2021, 9, 26),
        mid_contest,
        mid_u1,
        mid_u2,
        mid_postal,
        mid_ref_all,
        mid_ref_bb,
        mid_ref_groups_all,
    )
    el3 = _el_with_ref(
        helpers,
        "wahl-2025",
        date(2025, 2, 23),
        c3,
        ((1, 130), (2, 85), (3, 15)),
        ((1, 190), (2, 125), (3, 25)),
        ((1, 65), (2, 45), (3, 10)),
        (("ALP", 540), ("BET", 330), ("DEL", 60)),
        (("ALP", 370), ("BET", 220), ("DEL", 40)),
    )
    return prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el1, el2, el3),
        places_config=_places_cfg(),
        party_registry=_registry(),
    )


def test_zero_votes_everywhere_is_ended_or_absent_not_stood(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """A zero-vote column locally reports ended_or_absent while an active reference reports stood."""
    c4 = ContestRow(
        "second_vote",
        1,
        tuple(helpers.make_option(i, n) for i, n in enumerate(("ALP", "BET", "GAM", "DEL"), 1)),
    )
    c3 = ContestRow(
        "second_vote",
        1,
        tuple(helpers.make_option(i, n) for i, n in enumerate(("ALP", "BET", "DEL"), 1)),
    )
    el1 = _el_with_ref(
        helpers,
        "wahl-2021",
        date(2021, 9, 26),
        c4,
        ((1, 100), (2, 80), (3, 30), (4, 10)),
        ((1, 150), (2, 120), (3, 40), (4, 15)),
        ((1, 50), (2, 40), (3, 10), (4, 5)),
        (("ALP", 500), ("BET", 300), ("GAM", 100), ("DEL", 40)),
        (("ALP", 350), ("BET", 200), ("GAM", 60), ("DEL", 25)),
    )
    el2 = _el_with_ref(
        helpers,
        "wahl-2025",
        date(2025, 2, 23),
        c3,
        ((1, 120), (2, 90), (3, 0)),
        ((1, 180), (2, 130), (3, 0)),
        ((1, 60), (2, 50), (3, 0)),
        (("ALP", 550), ("BET", 350), ("DEL", 50)),
        (("ALP", 380), ("BET", 240), ("DEL", 35)),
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

    own = {s["party"]["key"]: s.get("latest_presence") for s in hist["series"]}
    ref = {
        s["party"]["key"]: s.get("latest_presence") for s in hist["reference_series"][0]["series"]
    }
    assert own == {
        "alpha": "stood",
        "beta": "stood",
        "gamma": "ended_or_absent",
        "delta": "ended_or_absent",
    }
    assert ref == {
        "alpha": "stood",
        "beta": "stood",
        "gamma": "ended_or_absent",
        "delta": "stood",
    }
    assert set(hist.get("code_texts", {}).get("latest_presence", {})) == {
        "stood",
        "ended_or_absent",
        "unknown",
    }

    pl_kind = pl["kinds"][0]
    assert {s["party"]["key"]: s.get("latest_presence") for s in pl_kind["series"]}[
        "delta"
    ] == "ended_or_absent"
    assert {s["party"]["key"]: s.get("latest_presence") for s in pl_kind["municipality_series"]}[
        "delta"
    ] == "ended_or_absent"
    assert {
        s["party"]["key"]: s.get("latest_presence")
        for s in pl_kind["reference_series"][0]["series"]
    }["delta"] == "stood"


def test_reference_without_latest_election_reports_unknown(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """A reference area lacking the latest election reports unknown, never ended_or_absent."""
    c2 = ContestRow(
        "second_vote", 1, (helpers.make_option(1, "ALP"), helpers.make_option(2, "BET"))
    )
    el1 = _el_with_ref(
        helpers,
        "wahl-2021",
        date(2021, 9, 26),
        c2,
        ((1, 100), (2, 90)),
        ((1, 100), (2, 90)),
        ((1, 100), (2, 90)),
        (("ALP", 400), ("BET", 300)),
        (("ALP", 300), ("BET", 200)),
    )
    el2 = _el_with_ref(
        helpers,
        "wahl-2025",
        date(2025, 2, 23),
        c2,
        ((1, 110), (2, 80)),
        ((1, 110), (2, 80)),
        ((1, 110), (2, 80)),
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

    assert {s["party"]["key"]: s.get("latest_presence") for s in hist["series"]} == {
        "alpha": "stood",
        "beta": "stood",
    }
    assert {
        s["party"]["key"]: s.get("latest_presence") for s in hist["reference_series"][0]["series"]
    } == {"alpha": "unknown", "beta": "unknown"}
    assert {
        s["party"]["key"]: s.get("latest_presence")
        for s in pl["kinds"][0]["reference_series"][0]["series"]
    } == {"alpha": "unknown", "beta": "unknown"}


def test_place_without_latest_election_reports_unknown_for_place_and_exact_for_muni(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """When the kind's latest election is unresolved for places, place is unknown and muni matches history."""
    c3 = ContestRow(
        "second_vote",
        1,
        tuple(helpers.make_option(i, n) for i, n in enumerate(("ALP", "BET", "GAM"), 1)),
    )
    c2 = ContestRow(
        "second_vote", 1, (helpers.make_option(1, "ALP"), helpers.make_option(2, "BET"))
    )
    el1 = _el_with_ref(
        helpers,
        "wahl-2021",
        date(2021, 9, 26),
        c3,
        ((1, 120), (2, 80), (3, 40)),
        ((1, 180), (2, 120), (3, 60)),
        ((1, 60), (2, 40), (3, 20)),
        (("ALP", 500), ("BET", 300), ("GAM", 100)),
        (("ALP", 350), ("BET", 200), ("GAM", 60)),
    )
    el2 = _el_with_ref(
        helpers,
        "wahl-2025",
        date(2025, 2, 23),
        c2,
        ((1, 150), (2, 90)),
        ((1, 210), (2, 150)),
        ((1, 80), (2, 40)),
        (("ALP", 550), ("BET", 350)),
        (("ALP", 380), ("BET", 240)),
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

    assert {s["party"]["key"]: s.get("latest_presence") for s in hist["series"]} == {
        "alpha": "stood",
        "beta": "stood",
        "gamma": "ended_or_absent",
    }
    kind_entry = pl["kinds"][0]
    assert {s["party"]["key"]: s.get("latest_presence") for s in kind_entry["series"]} == {
        "alpha": "unknown",
        "beta": "unknown",
        "gamma": "unknown",
    }
    assert {
        s["party"]["key"]: s.get("latest_presence") for s in kind_entry["municipality_series"]
    } == {"alpha": "stood", "beta": "stood", "gamma": "ended_or_absent"}
    assert {
        s["party"]["key"]: s.get("latest_presence")
        for s in kind_entry["reference_series"][0]["series"]
    } == {"alpha": "stood", "beta": "stood", "gamma": "ended_or_absent"}


def test_party_printed_with_zero_votes_and_multi_election_gap_wording(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """Zero-vote intervening elections use no_votes_or_absent and intervening wording on own lines."""
    c3 = ContestRow(
        "second_vote",
        1,
        (
            helpers.make_option(1, "ALP"),
            helpers.make_option(2, "BET"),
            helpers.make_option(3, "DEL"),
        ),
    )
    data = _build_three_election_scenario(
        helpers,
        mid_contest=c3,
        mid_u1=((1, 120), (2, 90), (3, 0)),
        mid_u2=((1, 180), (2, 130), (3, 0)),
        mid_postal=((1, 60), (2, 50), (3, 0)),
        mid_ref_all=(("ALP", 520), ("BET", 320), ("DEL", 55)),
        mid_ref_bb=(("ALP", 360), ("BET", 210), ("DEL", 35)),
    )
    ars = helpers.invented_ars
    hist = get_history(data, ars, "federal")
    pl = get_place(data, ars, "zedernhof")
    wahlen_validator.validate("getHistory", f"/v1/elections/{ars}/history/federal", hist)
    wahlen_validator.validate("getPlace", f"/v1/elections/{ars}/places/zedernhof", pl)

    own_del = next(s for s in hist["series"] if s["party"]["key"] == "delta")
    pt_own = own_del["points"][1]
    assert pt_own["break_code"] == "no_votes_or_absent"
    line_texts = hist.get("code_texts", {}).get("line_breaks", {})
    assert "intervening election" in line_texts["no_votes_or_absent"]["en"]
    assert "previous election" not in line_texts["no_votes_or_absent"]["en"]
    assert "Wahl dazwischen" in line_texts["no_votes_or_absent"]["de"]

    ref_del = next(s for s in hist["reference_series"][0]["series"] if s["party"]["key"] == "delta")
    assert ref_del["points"][1]["break_code"] == "omitted_to_match_area"
    assert "municipality or place" in line_texts["omitted_to_match_area"]["en"]

    pl_del = next(s for s in pl["kinds"][0]["series"] if s["party"]["key"] == "delta")
    assert pl_del["points"][1]["break_code"] == "no_votes_or_absent"
    pl_ref_del = next(
        s for s in pl["kinds"][0]["reference_series"][0]["series"] if s["party"]["key"] == "delta"
    )
    assert pl_ref_del["points"][1]["break_code"] == "omitted_to_match_area"


def test_party_inside_a_pooled_row_on_own_and_reference_lines(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """Pooled sum rows produce pooled_in_group on both own and reference lines."""
    c_pooled = ContestRow(
        "second_vote",
        1,
        (
            helpers.make_option(1, "ALP"),
            helpers.make_option(2, "BET"),
            helpers.make_option(3, "Übrige", kind="group"),
        ),
    )
    data = _build_three_election_scenario(
        helpers,
        mid_contest=c_pooled,
        mid_u1=((1, 120), (2, 90), (3, 25)),
        mid_u2=((1, 180), (2, 130), (3, 35)),
        mid_postal=((1, 60), (2, 50), (3, 15)),
        mid_ref_all=(("ALP", 520), ("BET", 320)),
        mid_ref_bb=(("ALP", 360), ("BET", 210)),
        mid_ref_groups_all=(("Übrige", 55),),
    )
    ars = helpers.invented_ars
    hist = get_history(data, ars, "federal")
    wahlen_validator.validate("getHistory", f"/v1/elections/{ars}/history/federal", hist)

    own_del = next(s for s in hist["series"] if s["party"]["key"] == "delta")
    assert own_del["points"][1]["break_code"] == "pooled_in_group"
    ref_del = next(s for s in hist["reference_series"][0]["series"] if s["party"]["key"] == "delta")
    assert ref_del["points"][1]["break_code"] == "pooled_in_group"
    pooled_txt = hist.get("code_texts", {}).get("line_breaks", {}).get("pooled_in_group", {})
    assert "combined total" in pooled_txt.get("en", "")


def test_true_absent_party_uses_did_not_stand_code_text(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """Truly absent parties carry party_did_not_stand with matching answer-level code text."""
    c2 = ContestRow(
        "second_vote", 1, (helpers.make_option(1, "ALP"), helpers.make_option(2, "BET"))
    )
    data = _build_three_election_scenario(
        helpers,
        mid_contest=c2,
        mid_u1=((1, 120), (2, 90)),
        mid_u2=((1, 180), (2, 130)),
        mid_postal=((1, 60), (2, 50)),
        mid_ref_all=(("ALP", 520), ("BET", 320)),
        mid_ref_bb=(("ALP", 360), ("BET", 210)),
    )
    ars = helpers.invented_ars
    hist = get_history(data, ars, "federal")
    wahlen_validator.validate("getHistory", f"/v1/elections/{ars}/history/federal", hist)

    absent_txt = hist.get("code_texts", {}).get("line_breaks", {}).get("party_did_not_stand", {})
    assert "Did not stand" in absent_txt.get("en", "")
    assert "nicht an" in absent_txt.get("de", "")
    for series_list in (hist["series"], hist["reference_series"][0]["series"]):
        del_s = next(s for s in series_list if s["party"]["key"] == "delta")
        assert del_s["points"][1]["break_code"] == "party_did_not_stand"
