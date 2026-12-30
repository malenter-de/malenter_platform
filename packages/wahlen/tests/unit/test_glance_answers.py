"""End-to-end unit scenario tests for glance-view answers (wa-answers-glance).

Covers every required scenario with OpenAPI contract validation using invented
municipalities only: one election only, a party that ended, a mixed series,
a place with few votes, a tie, merged ballot boxes, and direct-vote turnout.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import (
    get_direct_votes,
    get_election,
    get_history,
    get_place,
    get_turnout_history,
    prepare_wahlen_data,
)
from wahlen.math_rules import REASON_COUNTED_WITH_OTHER, REASON_FIRST_ELECTION
from wahlen.model import (
    BilingualText,
    ContestRow,
    NoteRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)
from wahlen.votes import DirectVote, DirectVoteOption, DirectVoteResult, DirectVotesConfig

pytestmark = pytest.mark.unit


def _two_places_cfg() -> PlacesConfig:
    """Two places whose order (Zedernhof before Ahornfeld) is reverse-alphabetical."""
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
        unresolved=(),
    )


def _registry() -> Any:
    return build_party_registry(
        (
            PartyIdentity("alpha", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("beta", "BET", "Beta Partei", "party", ("BET",)),
            PartyIdentity("gamma", "GAM", "Gamma Liste", "voter_group", ("GAM",)),
            PartyIdentity("delta", "DEL", "Delta Partei", "party", ("DEL",)),
        )
    )


def _make_ref(
    slug: str,
    el_date: date,
    *,
    all_votes: tuple[int, int, int, int],
    bb_votes: tuple[int, int, int, int],
) -> ReferenceTotalInput:
    area = ReferenceAreaDef(level="country", key="990000000000", name=BilingualText("Land", "Land"))
    opts = ("ALP", "BET", "GAM", "DEL")

    def _basis(
        name: str, votes: tuple[int, int, int, int], inv: int, dist: int
    ) -> ReferenceBasisInput:
        val = sum(votes)
        return ReferenceBasisInput(
            basis="all" if name == "all" else "ballot_box",
            districts=dist,
            entitled=val + 200,
            entitled_with_card=100,
            voters=val + inv,
            voters_with_card=100 if name == "all" else 5,
            invalid=inv,
            valid=val,
            options=tuple(
                ReferenceOptionInput(
                    option_position=i + 1,
                    printed_name=n,
                    printed_short=n,
                    option_kind="list",
                    votes=v,
                )
                for i, (n, v) in enumerate(zip(opts, votes, strict=True))
            ),
        )

    return ReferenceTotalInput(
        area=area,
        election_kind="federal",
        election_date=el_date,
        round=1,
        result_status="final",
        source_key=f"ref-{slug}",
        sha256="a" * 64,
        contests=(
            ReferenceContestInput(
                "second_vote",
                1,
                (_basis("all", all_votes, 10, 10), _basis("ballot_box", bb_votes, 5, 8)),
            ),
        ),
    )


def _two_place_units(
    helpers: Any,
    u1_votes: tuple[tuple[int, int], ...],
    u2_votes: tuple[tuple[int, int], ...],
    postal_votes: tuple[tuple[int, int], ...],
    *,
    e1: int = 400,
    e2: int = 600,
) -> tuple[UnitRow, ...]:
    v1 = sum(v for _, v in u1_votes)
    v2 = sum(v for _, v in u2_votes)
    vp = sum(v for _, v in postal_votes)
    return (
        helpers.make_unit(
            "1", postal_mode="separate", entitled=e1, voters=v1, invalid=0, valid=v1, votes=u1_votes
        ),
        helpers.make_unit(
            "2", postal_mode="separate", entitled=e2, voters=v2, invalid=0, valid=v2, votes=u2_votes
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


def test_scenario_one_election_only_with_few_votes_and_place_tie(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """One election only: uniform basis, latest_presence='stood', few votes, tied places order."""
    contest = ContestRow(
        "second_vote", 1, (helpers.make_option(1, "ALP"), helpers.make_option(2, "BET"))
    )
    el = helpers.make_election(
        "wahl-2025",
        election_date=date(2025, 2, 23),
        contests=(contest,),
        units=_two_place_units(
            helpers, ((1, 36), (2, 24)), ((1, 84), (2, 56)), ((1, 28), (2, 20)), e1=100, e2=200
        ),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el,),
        places_config=_two_places_cfg(),
        party_registry=_registry(),
    )
    ars = helpers.invented_ars
    detail = get_election(data, ars, "wahl-2025")
    hist = get_history(data, ars, "federal")
    pl = get_place(data, ars, "zedernhof")

    wahlen_validator.validate("getElection", f"/v1/elections/{ars}/elections/wahl-2025", detail)
    wahlen_validator.validate("getHistory", f"/v1/elections/{ars}/history/federal", hist)
    wahlen_validator.validate("getPlace", f"/v1/elections/{ars}/places/zedernhof", pl)

    muni_f = detail["result"][0]["findings"]
    assert muni_f["basis"] == "all"
    assert muni_f["change_state"] == "not_compared"
    assert muni_f["change_reason"] == REASON_FIRST_ELECTION.to_dict()
    assert detail["result"][0]["turnout"]["turnout_of_100"] == 83  # 248 / 300 = 82.666 -> 83
    assert detail["ballot_box_result"][0]["turnout"]["turnout_of_100"] is None
    for opt in detail["result"][0]["options"]:
        assert opt["comparison"]["previous_share_percent"] is None

    # Place with few votes (< 1,000 valid -> one_vote_matters=True).
    zed = detail["places"][0]["contests"][0]
    assert zed["findings"]["one_vote_matters"] is True
    assert zed["findings"]["basis"] == "ballot_box"
    assert zed["findings"]["change_state"] == "not_compared"
    assert zed["findings"]["change_reason"] == REASON_FIRST_ELECTION.to_dict()
    assert zed["turnout"]["turnout_of_100"] is None

    # Places tied at 60.0% (36/60 == 84/140): tie keeps places' own order (zedernhof before ahornfeld).
    pf = detail["places_findings"][0]
    assert (pf["shared_basis"], pf["comparable"], pf["comparison_reason"]) == (
        "ballot_box",
        True,
        None,
    )
    alp_spread = next(p for p in pf["parties"] if p["party_key"] == "alpha")
    assert [p["slug"] for p in alp_spread["places"]] == ["zedernhof", "ahornfeld"]
    assert alp_spread["missing_places"] == []

    # History & Place: single election -> latest_presence=stood, uniform basis, no break_code.
    assert hist["findings"][0]["basis"] == "all"
    assert hist["findings"][0]["first"]["basis"] == "all"
    assert hist["findings"][0]["last"]["basis"] == "all"
    assert all(s["latest_presence"] == "stood" for s in hist["series"])
    assert all("break_code" not in pt for s in hist["series"] for pt in s["points"])
    assert pl["kinds"][0]["findings"][0]["basis"] == "ballot_box"
    assert all(s["latest_presence"] == "stood" for s in pl["kinds"][0]["series"])


def test_scenario_mixed_series_ended_party_returning_party_and_reference(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """Mixed counting basis, ended party, returning party with party_did_not_stand, and reference."""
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
    c2 = ContestRow(
        "second_vote", 1, (helpers.make_option(1, "ALP"), helpers.make_option(2, "BET"))
    )

    el1 = helpers.make_election(
        "wahl-2013",
        election_date=date(2013, 9, 22),
        contests=(c4,),
        printed_totals=(
            helpers.make_unit(
                "",
                kind="total",
                postal_mode="excluded",
                entitled=1000,
                with_card=100,
                voters=700,
                invalid=0,
                valid=700,
                votes=((1, 350), (2, 200), (3, 100), (4, 50)),
            ),
        ),
    )
    el2 = replace(
        helpers.make_election(
            "wahl-2017",
            election_date=date(2017, 9, 24),
            contests=(c3,),
            units=_two_place_units(
                helpers,
                ((1, 100), (2, 130), (3, 20)),
                ((1, 140), (2, 190), (3, 20)),
                ((1, 80), (2, 100), (3, 20)),
            ),
        ),
        references=(
            _make_ref(
                "wahl-2017",
                date(2017, 9, 24),
                all_votes=(400, 300, 50, 50),
                bb_votes=(300, 200, 30, 30),
            ),
        ),
    )
    el3 = replace(
        helpers.make_election(
            "wahl-2021",
            election_date=date(2021, 9, 26),
            contests=(c2,),
            units=_two_place_units(
                helpers, ((1, 160), (2, 100)), ((1, 220), (2, 140)), ((1, 120), (2, 80))
            ),
        ),
        references=(
            _make_ref(
                "wahl-2021",
                date(2021, 9, 26),
                all_votes=(450, 280, 0, 50),
                bb_votes=(320, 190, 0, 30),
            ),
        ),
    )
    el4 = replace(
        helpers.make_election(
            "wahl-2025",
            election_date=date(2025, 2, 23),
            contests=(c3,),
            units=_two_place_units(
                helpers,
                ((1, 150), (2, 80), (3, 30)),
                ((1, 210), (2, 120), (3, 30)),
                ((1, 110), (2, 70), (3, 20)),
            ),
        ),
        references=(
            _make_ref(
                "wahl-2025",
                date(2025, 2, 23),
                all_votes=(500, 250, 0, 50),
                bb_votes=(350, 180, 0, 30),
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el1, el2, el3, el4),
        places_config=_two_places_cfg(),
        party_registry=_registry(),
    )
    ars = helpers.invented_ars
    hist = get_history(data, ars, "federal")
    d25 = get_election(data, ars, "wahl-2025")
    d17 = get_election(data, ars, "wahl-2017")
    turnout_hist = get_turnout_history(data, ars)

    wahlen_validator.validate("getHistory", f"/v1/elections/{ars}/history/federal", hist)
    wahlen_validator.validate("getElection", f"/v1/elections/{ars}/elections/wahl-2025", d25)
    wahlen_validator.validate("getElection", f"/v1/elections/{ars}/elections/wahl-2017", d17)
    wahlen_validator.validate("getTurnoutHistory", f"/v1/elections/{ars}/turnout", turnout_hist)

    # 1. Mixed basis in own History.findings; uniform 'all' in ReferenceSeries.findings.
    own_f = hist["findings"][0]
    assert own_f["basis"] == "mixed"
    assert own_f["first"]["basis"] == "without_postal"
    assert own_f["last"]["basis"] == "all"
    led_by_key = {leader["party"]["key"]: leader for leader in own_f["led"]}
    assert led_by_key["alpha"]["basis"] == "mixed"
    assert led_by_key["beta"]["basis"] == "all"
    assert [e["basis"] for e in led_by_key["alpha"]["elections"]] == [
        "without_postal",
        "all",
        "all",
    ]
    ref_f = hist["reference_series"][0]["findings"][0]
    assert (ref_f["basis"], ref_f["first"]["basis"], ref_f["last"]["basis"]) == (
        "all",
        "all",
        "all",
    )
    assert ref_f["led"][0]["basis"] == "all"

    # 2. Previous share present when compared (2025), omitted when uncompared (2017 basis change).
    alp_25 = next(o for o in d25["result"][0]["options"] if o["party_key"] == "alpha")
    assert alp_25["comparison"]["points"] == -3.7
    assert alp_25["comparison"]["previous_share_percent"] == 61.0
    alp_17 = next(o for o in d17["result"][0]["options"] if o["party_key"] == "alpha")
    assert alp_17["comparison"]["points"] is None
    assert alp_17["comparison"]["previous_share_percent"] is None

    # Place-level biggest gain/loss and previous_share_percent on ballot_box basis.
    zed_25 = d25["places"][0]["contests"][0]
    assert zed_25["findings"]["basis"] == "ballot_box"
    assert zed_25["findings"]["change_state"] == "no_gain"
    assert zed_25["findings"]["change_reason"] is None
    assert zed_25["findings"]["largest_loss"][0]["option"]["party_key"] == "beta"
    zed_alp = next(o for o in zed_25["options"] if o["party_key"] == "alpha")
    assert zed_alp["comparison"]["previous_share_percent"] == 61.5

    # 6. latest_presence and break_code (different_basis, party_did_not_stand, omitted_to_match_area).
    by_party = {s["party"]["key"]: s for s in hist["series"]}
    assert by_party["alpha"]["latest_presence"] == "stood"
    assert by_party["beta"]["latest_presence"] == "stood"
    assert by_party["gamma"]["latest_presence"] == "ended_or_absent"
    assert by_party["delta"]["latest_presence"] == "stood"
    assert by_party["alpha"]["points"][1]["break_code"] == "different_basis"
    assert "break_code" not in by_party["alpha"]["points"][2]
    assert by_party["delta"]["points"][1]["break_code"] == "different_basis"
    assert by_party["delta"]["points"][2]["break_code"] == "party_did_not_stand"

    ref_delta = next(
        s for s in hist["reference_series"][0]["series"] if s["party"]["key"] == "delta"
    )
    # In 2021 the reference area recorded 50 votes for delta; the point is omitted only to match
    # the municipality's points, never because delta did not stand in the reference area.
    assert ref_delta["points"][1]["break_code"] == "omitted_to_match_area"

    t_pts = turnout_hist["series"][0]["points"]
    assert t_pts[1]["break_code"] == "different_basis"
    assert t_pts[1]["turnout"]["turnout_of_100"] == 80
    assert t_pts[0]["turnout"]["turnout_of_100"] is None
    assert d25["references"][0]["result"][0]["turnout"]["turnout_of_100"] == 81
    assert d25["references"][0]["ballot_box_result"][0]["turnout"]["turnout_of_100"] is None


def test_direct_votes_turnout_of_100_and_contract(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """``DirectVoteResult.turnout_of_100`` rounds half up and is ``None`` when counts are missing."""
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(),
        places_config=PlacesConfig(places=(), unresolved=()),
        party_registry=_registry(),
    )
    votes_cfg = DirectVotesConfig(
        path=Path("votes.toml"),
        votes=(
            DirectVote(
                kind="municipal_referendum",
                vote_date=date(2024, 5, 5),
                title=BilingualText("Entscheid", "Referendum"),
                question_note=BilingualText("Frage.", "Question."),
                scope="municipality",
                outcome="accepted",
                note=None,
                checked_on=date(2026, 12, 1),
                source_url="https://example.invalid/ref.pdf",
                source_title=BilingualText("Quelle", "Source"),
                options=(
                    DirectVoteOption(BilingualText("Ja", "Yes"), BilingualText("Ja.", "Yes.")),
                    DirectVoteOption(BilingualText("Nein", "No"), BilingualText("Nein.", "No.")),
                ),
                results=(
                    DirectVoteResult(
                        BilingualText("Musterhausen", "Musterhausen"),
                        "municipality",
                        1000,
                        455,
                        5,
                        450,
                        (300, 150),
                        "https://example.invalid/ref.pdf",
                        BilingualText("Quelle", "Source"),
                        "S. 1",
                    ),
                    DirectVoteResult(
                        BilingualText("Musterland", "Musterland"),
                        "state",
                        None,
                        10000,
                        None,
                        9900,
                        (6000, 3900),
                        "https://example.invalid/ref.pdf",
                        BilingualText("Quelle", "Source"),
                        "S. 2",
                    ),
                ),
            ),
        ),
        petitions=(),
        rules=(),
    )
    ars = helpers.invented_ars
    payload = get_direct_votes(data, ars, votes_cfg)
    wahlen_validator.validate("getDirectVotes", f"/v1/elections/{ars}/direct-votes", payload)
    res_muni, res_state = payload["votes"][0]["results"]
    assert (res_muni["turnout_percent"], res_muni["turnout_of_100"]) == (45.5, 46)
    assert (res_state["turnout_percent"], res_state["turnout_of_100"]) == (None, None)


def test_place_with_counted_with_other_marked_incomparable_in_places_findings(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """A ballot box counted with another is flagged incomparable and listed in missing_places."""
    contest = ContestRow(
        "second_vote", 1, (helpers.make_option(1, "ALP"), helpers.make_option(2, "BET"))
    )
    u1 = UnitRow(
        helpers.invented_ars,
        "1",
        "Zedernhof",
        "ballot_box",
        "separate",
        "f.csv:u1",
        (
            UnitContestRow(
                "second_vote", 1, TurnoutRow(200, 20, 100, 0, 100), (VoteRow(1, 60), VoteRow(2, 40))
            ),
        ),
    )
    u2 = UnitRow(
        helpers.invented_ars,
        "2",
        "Ahornfeld",
        "ballot_box",
        "separate",
        "f.csv:u2",
        (
            UnitContestRow(
                "second_vote", 1, TurnoutRow(200, 20, 100, 0, 100), (VoteRow(1, 50), VoteRow(2, 50))
            ),
        ),
    )
    el = helpers.make_election(
        "wahl-2025",
        election_date=date(2025, 2, 23),
        contests=(contest,),
        units=(u1, u2),
        notes=(
            NoteRow(
                "merged_ballot_box",
                "Ballot box 2 (code 2) was counted in 99 (999999999999)",
                source_ref="f.csv:u2",
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el,),
        places_config=_two_places_cfg(),
        party_registry=_registry(),
    )
    ars = helpers.invented_ars
    detail = get_election(data, ars, "wahl-2025")
    wahlen_validator.validate("getElection", f"/v1/elections/{ars}/elections/wahl-2025", detail)
    pf = detail["places_findings"][0]
    assert pf["shared_basis"] == "ballot_box"
    assert pf["comparable"] is False
    assert pf["comparison_reason"] == REASON_COUNTED_WITH_OTHER.to_dict()
    assert all(not entry["comparable"] for entry in pf["places"])
    assert pf["parties"][0]["places"] == []
    assert len(pf["parties"][0]["missing_places"]) == 2
