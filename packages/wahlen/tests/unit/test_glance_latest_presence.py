"""Behaviour tests for latest-election presence when options are pooled in sum rows."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from election_files import ContestKind
from malenter.freeze import ContractValidator
from wahlen._glance_rules import (
    canonical_contest_kind,
    classify_latest_presence,
    reference_latest_contest_availability,
)
from wahlen.answers import get_history, get_place, prepare_wahlen_data
from wahlen.model import (
    BilingualText,
    ContestRow,
    OptionRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    PreparedReference,
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
    ResolvedReferenceContest,
    ResolvedReferenceOption,
)

pytestmark = pytest.mark.unit


def _places_cfg() -> PlacesConfig:
    return PlacesConfig(
        places=(
            PlaceDef(
                slug="adorf",
                name="Adorf",
                periods=(
                    PlacePeriod(
                        from_date=date(2000, 1, 1),
                        to_date=None,
                        numbers=("1",),
                        evidence=BilingualText("Test.", "Test."),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )


def _registry() -> Any:
    return build_party_registry(
        (
            PartyIdentity("alpha", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("beta", "BET", "Beta Partei", "party", ("BET",)),
            PartyIdentity("gamma", "GAM", "Gamma Partei", "party", ("GAM",)),
            PartyIdentity("delta", "DEL", "Delta Partei", "party", ("DEL",)),
            PartyIdentity("wg-nord", "WG Nord", "Wählergruppe Nord", "voter_group", ("WG Nord",)),
        ),
        unaligned_labels=frozenset({"Übrige", "Wählergruppen"}),
    )


def test_party_pooled_in_latest_sum_row_is_unknown_on_own_place_and_reference(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """An option omitted behind a matching sum row at the latest election is unknown, not ended."""
    c_2021 = ContestRow(
        "second_vote",
        1,
        (
            helpers.make_option(1, "ALP"),
            helpers.make_option(2, "BET"),
            helpers.make_option(3, "GAM"),
            helpers.make_option(4, "DEL"),
            helpers.make_option(5, "WG Nord"),
        ),
    )
    # Latest election prints ALP, BET, DEL (with 0 votes) and pooled "Wählergruppen" (15 votes),
    # omitting WG Nord (voter_group -> could be inside "Wählergruppen") and GAM (party -> not in
    # "Wählergruppen").
    c_2025 = ContestRow(
        "second_vote",
        1,
        (
            helpers.make_option(1, "ALP"),
            helpers.make_option(2, "BET"),
            helpers.make_option(3, "DEL"),
            OptionRow(
                position=4,
                kind="group",
                printed_name="Wählergruppen",
                printed_short="Wählergruppen",
                source_column="Wählergruppen",
            ),
        ),
    )
    ref_area = ReferenceAreaDef(
        level="state", key="990000000000", name=BilingualText("Nordland", "Nordland")
    )

    def _ref(slug: str, dt: date, opts: tuple[ReferenceOptionInput, ...]) -> ReferenceTotalInput:
        valid = sum(o.votes or 0 for o in opts)
        return ReferenceTotalInput(
            area=ref_area,
            election_kind="state",
            election_date=dt,
            round=1,
            result_status="final",
            source_key=f"ref-{slug}",
            sha256="d" * 64,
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
                            voters=valid,
                            voters_with_card=100,
                            invalid=0,
                            valid=valid,
                            options=opts,
                        ),
                    ),
                ),
            ),
        )

    u_2021 = UnitRow(
        helpers.invented_ars,
        "1",
        "Adorf",
        "ballot_box",
        "included",
        "f1.csv:u1",
        (
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(200, 10, 100, 0, 100),
                (VoteRow(1, 40), VoteRow(2, 30), VoteRow(3, 10), VoteRow(4, 10), VoteRow(5, 10)),
            ),
        ),
    )
    u_2025 = UnitRow(
        helpers.invented_ars,
        "1",
        "Adorf",
        "ballot_box",
        "included",
        "f2.csv:u1",
        (
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(200, 10, 100, 0, 100),
                (VoteRow(1, 50), VoteRow(2, 35), VoteRow(3, 0), VoteRow(4, 15)),
            ),
        ),
    )
    el_2021 = replace(
        helpers.make_election(
            "ltw-2021",
            kind="state",
            election_date=date(2021, 5, 2),
            contests=(c_2021,),
            units=(u_2021,),
        ),
        references=(
            _ref(
                "ltw-2021",
                date(2021, 5, 2),
                (
                    ReferenceOptionInput(1, "ALP", "ALP", "list", 400),
                    ReferenceOptionInput(2, "BET", "BET", "list", 300),
                    ReferenceOptionInput(3, "GAM", "GAM", "list", 100),
                    ReferenceOptionInput(4, "DEL", "DEL", "list", 100),
                    ReferenceOptionInput(5, "WG Nord", "WG Nord", "list", 100),
                ),
            ),
        ),
    )
    el_2025 = replace(
        helpers.make_election(
            "ltw-2025",
            kind="state",
            election_date=date(2025, 5, 4),
            contests=(c_2025,),
            units=(u_2025,),
        ),
        references=(
            _ref(
                "ltw-2025",
                date(2025, 5, 4),
                (
                    ReferenceOptionInput(1, "ALP", "ALP", "list", 500),
                    ReferenceOptionInput(2, "BET", "BET", "list", 350),
                    ReferenceOptionInput(3, "DEL", "DEL", "list", 0),
                    ReferenceOptionInput(4, "Wählergruppen", "Wählergruppen", "group", 150),
                ),
            ),
        ),
    )

    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el_2021, el_2025),
        places_config=_places_cfg(),
        party_registry=_registry(),
    )
    ars = helpers.invented_ars
    hist = get_history(data, ars, "state")
    place = get_place(data, ars, "adorf")
    wahlen_validator.validate("getHistory", f"/v1/elections/{ars}/history/state", hist)
    wahlen_validator.validate("getPlace", f"/v1/elections/{ars}/places/adorf", place)

    place_state = next(k for k in place["kinds"] if k["kind"] == "state")
    for label, series_list in (
        ("history own", hist["series"]),
        ("history ref", hist["reference_series"][0]["series"]),
        ("place own", place_state["series"]),
        ("place muni", place_state["municipality_series"]),
        ("place ref", place_state["reference_series"][0]["series"]),
    ):
        by_key = {s["party"]["key"]: s["latest_presence"] for s in series_list}
        assert by_key["alpha"] == "stood", label
        assert by_key["wg-nord"] == "unknown", f"{label}: voter group hidden in Wählergruppen"
        assert by_key["delta"] == "ended_or_absent", (
            f"{label}: explicit 0 votes stays ended_or_absent"
        )
        assert by_key["gamma"] == "ended_or_absent", f"{label}: party not covered by Wählergruppen"


def test_party_pooled_in_general_uebrige_at_latest_is_unknown(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """A party omitted behind a general Übrige sum row at the latest election is unknown."""
    c_2021 = ContestRow(
        "second_vote",
        1,
        (
            helpers.make_option(1, "ALP"),
            helpers.make_option(2, "GAM"),
            helpers.make_option(3, "DEL"),
        ),
    )
    c_2025 = ContestRow(
        "second_vote",
        1,
        (
            helpers.make_option(1, "ALP"),
            helpers.make_option(2, "DEL"),
            OptionRow(
                position=3,
                kind="group",
                printed_name="Übrige",
                printed_short="Übrige",
                source_column="Übrige",
            ),
        ),
    )
    u_2021 = UnitRow(
        helpers.invented_ars,
        "1",
        "Adorf",
        "ballot_box",
        "included",
        "f1.csv:u1",
        (
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(200, 10, 100, 0, 100),
                (VoteRow(1, 70), VoteRow(2, 20), VoteRow(3, 10)),
            ),
        ),
    )
    u_2025 = UnitRow(
        helpers.invented_ars,
        "1",
        "Adorf",
        "ballot_box",
        "included",
        "f2.csv:u1",
        (
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(200, 10, 100, 0, 100),
                (VoteRow(1, 80), VoteRow(2, 0), VoteRow(3, 20)),
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(
            helpers.make_election(
                "ltw-2021",
                kind="state",
                election_date=date(2021, 5, 2),
                contests=(c_2021,),
                units=(u_2021,),
            ),
            helpers.make_election(
                "ltw-2025",
                kind="state",
                election_date=date(2025, 5, 4),
                contests=(c_2025,),
                units=(u_2025,),
            ),
        ),
        places_config=_places_cfg(),
        party_registry=_registry(),
    )
    hist = get_history(data, helpers.invented_ars, "state")
    wahlen_validator.validate(
        "getHistory", f"/v1/elections/{helpers.invented_ars}/history/state", hist
    )
    by_key = {s["party"]["key"]: s["latest_presence"] for s in hist["series"]}
    assert by_key["alpha"] == "stood"
    assert by_key["gamma"] == "unknown"
    assert by_key["delta"] == "ended_or_absent"


def test_canonical_contest_kind_maps_only_when_target_is_absent() -> None:
    """``canonical_contest_kind`` remaps single->second_vote unless second_vote is already present."""
    cmap: dict[ContestKind, ContestKind] = {"single": "second_vote"}
    assert canonical_contest_kind("single", {"single"}, cmap) == "second_vote"
    assert canonical_contest_kind("single", {"single", "second_vote"}, cmap) == "single"
    assert canonical_contest_kind("first_vote", {"first_vote"}, cmap) == "first_vote"
    assert canonical_contest_kind("single", {"single"}, None) == "single"


def test_reference_latest_availability_uses_ballot_box_contests_and_contest_map() -> None:
    """Reference availability reads ballot_box_contests when result is empty and maps continuations."""
    area = ReferenceAreaDef("state", "990000000000", BilingualText("Nordland", "Nordland"))
    opt_a = ResolvedReferenceOption("alpha", None, "ALP", 300, 60.0)
    rc_bb = ResolvedReferenceContest(
        kind="second_vote",
        position=1,
        basis="ballot_box",
        districts=8,
        turnout={},
        valid=500,
        options=(opt_a,),
        by_lookup_party={"alpha": opt_a},
    )
    ref_bb_only = PreparedReference(
        area=area,
        source_id="s-bb",
        sha256="a" * 64,
        result_contests=(),
        ballot_box_contests=(rc_bb,),
        postal_contests=(),
    )
    bb_avail = reference_latest_contest_availability({"e2": ref_bb_only}, {"second_vote": "e2"})
    assert bb_avail["second_vote"].has_result is True
    assert classify_latest_presence("alpha", bb_avail["second_vote"]) == "stood"

    rc_single = ResolvedReferenceContest(
        kind="single",
        position=1,
        basis="all",
        districts=10,
        turnout={},
        valid=500,
        options=(opt_a,),
        by_lookup_party={"alpha": opt_a},
    )
    ref_single = PreparedReference(
        area=area,
        source_id="s-single",
        sha256="b" * 64,
        result_contests=(rc_single,),
        ballot_box_contests=(),
        postal_contests=(),
    )
    cmap: dict[ContestKind, ContestKind] = {"single": "second_vote"}
    mapped_avail = reference_latest_contest_availability(
        {"e2": ref_single}, {"second_vote": "e2"}, contest_map=cmap
    )
    assert mapped_avail["second_vote"].has_result is True
    assert classify_latest_presence("alpha", mapped_avail["second_vote"]) == "stood"


def test_reference_intervening_zero_vote_column_is_coded_no_votes_or_absent(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """When a reference prints a party column with 0 votes in between, break_code is no_votes_or_absent."""
    c_full = ContestRow(
        "second_vote",
        1,
        (helpers.make_option(1, "ALP"), helpers.make_option(2, "GAM")),
    )
    c_mid_own = ContestRow("second_vote", 1, (helpers.make_option(1, "ALP"),))
    ref_area = ReferenceAreaDef(
        level="state", key="990000000000", name=BilingualText("Nordland", "Nordland")
    )

    def _ref(slug: str, dt: date, gam_votes: int) -> ReferenceTotalInput:
        opts = (
            ReferenceOptionInput(1, "ALP", "ALP", "list", 400),
            ReferenceOptionInput(2, "GAM", "GAM", "list", gam_votes),
        )
        valid = 400 + gam_votes
        return ReferenceTotalInput(
            area=ref_area,
            election_kind="state",
            election_date=dt,
            round=1,
            result_status="final",
            source_key=f"ref-{slug}",
            sha256="e" * 64,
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
                            voters=valid,
                            voters_with_card=100,
                            invalid=0,
                            valid=valid,
                            options=opts,
                        ),
                    ),
                ),
            ),
        )

    def _unit(src: str, votes: tuple[VoteRow, ...]) -> UnitRow:
        valid = sum(v.votes or 0 for v in votes)
        return UnitRow(
            helpers.invented_ars,
            "1",
            "Adorf",
            "ballot_box",
            "included",
            src,
            (UnitContestRow("second_vote", 1, TurnoutRow(200, 10, valid, 0, valid), votes),),
        )

    e1 = replace(
        helpers.make_election(
            "ltw-2017",
            kind="state",
            election_date=date(2017, 5, 7),
            contests=(c_full,),
            units=(_unit("f1:u1", (VoteRow(1, 70), VoteRow(2, 30))),),
        ),
        references=(_ref("ltw-2017", date(2017, 5, 7), 100),),
    )
    e2 = replace(
        helpers.make_election(
            "ltw-2021",
            kind="state",
            election_date=date(2021, 5, 2),
            contests=(c_mid_own,),
            units=(_unit("f2:u1", (VoteRow(1, 100),)),),
        ),
        references=(_ref("ltw-2021", date(2021, 5, 2), 0),),
    )
    e3 = replace(
        helpers.make_election(
            "ltw-2025",
            kind="state",
            election_date=date(2025, 5, 4),
            contests=(c_full,),
            units=(_unit("f3:u1", (VoteRow(1, 80), VoteRow(2, 20))),),
        ),
        references=(_ref("ltw-2025", date(2025, 5, 4), 80),),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(e1, e2, e3),
        places_config=_places_cfg(),
        party_registry=_registry(),
    )
    hist = get_history(data, helpers.invented_ars, "state")
    wahlen_validator.validate(
        "getHistory", f"/v1/elections/{helpers.invented_ars}/history/state", hist
    )
    ref_gam = next(s for s in hist["reference_series"][0]["series"] if s["party"]["key"] == "gamma")
    assert [p["election"] for p in ref_gam["points"]] == ["ltw-2017", "ltw-2025"]
    assert ref_gam["points"][1]["joined"] is False
    assert ref_gam["points"][1]["break_code"] == "no_votes_or_absent"
