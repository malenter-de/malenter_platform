"""Branch-complete unit tests for ``classify_line_break`` and ``reconcile_reference_breaks``."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen._anomaly_texts import previous_election_refusal_reason
from wahlen._answers_contest import serialize_contest
from wahlen._answers_series_cmp import classify_line_break, reconcile_reference_breaks
from wahlen._references_series import REASON_REFERENCE_OMITTED_TO_MATCH_AREA
from wahlen.answers import get_place, prepare_wahlen_data
from wahlen.answers_series import SeriesElectionSlice
from wahlen.math_rules import (
    REASON_AREA_KEY_MISMATCH,
    REASON_COUNTED_WITH_OTHER,
    REASON_CURR_UNKNOWN_BASIS,
    REASON_DIFFERENT_BASIS,
    REASON_DIFFERENT_KIND,
    REASON_FIRST_ELECTION,
    REASON_INCLUDED_WITH_POSTAL,
    REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW,
    REASON_JOINT_POSTAL,
    REASON_MISSING_CONTEST,
    REASON_MISSING_ELECTION_BETWEEN,
    REASON_MIXED_POSTAL_WITHOUT_POSTAL,
    REASON_OTHER_MUNICIPALITY_POSTAL,
    REASON_POSTAL_IN_BALLOT_BOX,
    REASON_PREV_UNKNOWN_BASIS,
    REASON_UNKNOWN_BASIS,
    comparison_refusal_with_code,
)
from wahlen.model import Basis, BilingualText, ContestRow, GapDef, OptionRow
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.prepare import AggContest, AggOption
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit


_GAP_NOTE = BilingualText("Lücke", "Gap")
_PLACE_BREAK_NOTE = BilingualText("Zuschnitt", "Redrawn")
_SAMPLE_GAP = (
    GapDef(
        "federal",
        date(2019, 1, 1),
        date(2019, 12, 31),
        "everything",
        _GAP_NOTE,
    ),
)


@pytest.mark.parametrize(
    ("kwargs", "expected_reason", "expected_code"),
    [
        ({"prev_kind": "federal", "curr_kind": "state"}, REASON_DIFFERENT_KIND, "different_basis"),
        (
            {"curr_extra_refusal": REASON_INCLUDED_WITH_POSTAL},
            REASON_INCLUDED_WITH_POSTAL,
            "different_basis",
        ),
        (
            {"curr_extra_refusal": REASON_MIXED_POSTAL_WITHOUT_POSTAL},
            REASON_MIXED_POSTAL_WITHOUT_POSTAL,
            "different_basis",
        ),
        (
            {"curr_extra_refusal": REASON_POSTAL_IN_BALLOT_BOX},
            REASON_POSTAL_IN_BALLOT_BOX,
            "different_basis",
        ),
        (
            {"curr_extra_refusal": REASON_OTHER_MUNICIPALITY_POSTAL},
            REASON_OTHER_MUNICIPALITY_POSTAL,
            "figure_withheld",
        ),
        (
            {"curr_extra_refusal": REASON_AREA_KEY_MISMATCH},
            REASON_AREA_KEY_MISMATCH,
            "figure_withheld",
        ),
        (
            {"prev_extra_refusal": REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW},
            previous_election_refusal_reason(REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW),
            "figure_withheld",
        ),
        ({"curr_basis": "unknown", "gaps": _SAMPLE_GAP}, _GAP_NOTE, "missing_election"),
        (
            {"prev_basis": "unknown", "curr_basis": "unknown"},
            REASON_UNKNOWN_BASIS,
            "different_basis",
        ),
        ({"curr_basis": "unknown"}, REASON_CURR_UNKNOWN_BASIS, "different_basis"),
        ({"prev_basis": "unknown"}, REASON_PREV_UNKNOWN_BASIS, "different_basis"),
        ({"curr_joint_postal": True}, REASON_JOINT_POSTAL, "different_basis"),
        ({"prev_joint_postal": True}, REASON_JOINT_POSTAL, "different_basis"),
        ({"curr_counted_with_other": True}, REASON_COUNTED_WITH_OTHER, "place_break"),
        ({"prev_counted_with_other": True}, REASON_COUNTED_WITH_OTHER, "place_break"),
        (
            {"prev_basis": "without_postal", "curr_basis": "all"},
            REASON_DIFFERENT_BASIS,
            "different_basis",
        ),
        ({"place_break": _PLACE_BREAK_NOTE}, _PLACE_BREAK_NOTE, "place_break"),
        ({"gaps": _SAMPLE_GAP}, _GAP_NOTE, "missing_election"),
    ],
)
def test_comparison_refusal_with_code_every_branch(
    kwargs: dict[str, Any], expected_reason: BilingualText, expected_code: str
) -> None:
    """Every refusal branch in ``comparison_refusal_with_code`` returns its exact code and text."""
    params: dict[str, Any] = {
        "prev_kind": "federal",
        "curr_kind": "federal",
        "prev_basis": "all",
        "curr_basis": "all",
        "prev_date": date(2017, 9, 24),
        "curr_date": date(2021, 9, 26),
    }
    params.update(kwargs)
    res = comparison_refusal_with_code(**params)
    assert res is not None
    reason, code = res
    assert reason == expected_reason
    assert code == expected_code


def test_classify_line_break_unresolved_and_counted_with_other_and_gap_unknown() -> None:
    """Exercise unresolved place election, counted_with_other, joint_postal, and gap+unknown."""
    s1 = SeriesElectionSlice("e1", "federal", date(2017, 9, 24), "all", "second_vote", {}, {})
    s2 = SeriesElectionSlice("e2", "federal", date(2021, 9, 26), "all", "second_vote", {}, {})
    s3 = SeriesElectionSlice("e3", "federal", date(2025, 2, 23), "all", "second_vote", {}, {})

    unres = BilingualText("Ungeklärt 2021.", "Unresolved 2021.")
    res_unres = classify_line_break(
        prev=s1,
        curr=s3,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s1.election_date, s2.election_date, s3.election_date),
        gaps=(),
        unresolved_dates=((s2.election_date, unres),),
        place_break=None,
        place_level=True,
        contest="second_vote",
    )
    assert res_unres[0] is False
    assert res_unres[1] == unres
    assert res_unres[2] == "missing_election"

    s2_merged = SeriesElectionSlice(
        "e2",
        "federal",
        date(2021, 9, 26),
        "ballot_box",
        "second_vote",
        {},
        {},
        counted_with_other=True,
    )
    res_merged = classify_line_break(
        prev=s1,
        curr=s2_merged,
        prev_basis="ballot_box",
        curr_basis="ballot_box",
        all_dates_of_kind=(s1.election_date, s2_merged.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
        place_level=True,
    )
    assert res_merged[0] is False
    assert res_merged[1] == REASON_COUNTED_WITH_OTHER
    assert res_merged[2] == "place_break"

    gap = GapDef(
        "federal", date(2019, 1, 1), date(2019, 12, 31), "everything", BilingualText("Lücke", "Gap")
    )
    unk_basis: Basis = "unknown"
    res_gap_unk = classify_line_break(
        prev=s1,
        curr=s2,
        prev_basis="all",
        curr_basis=unk_basis,
        all_dates_of_kind=(s1.election_date, s2.election_date),
        gaps=(gap,),
        unresolved_dates=(),
        place_break=None,
    )
    assert res_gap_unk[0] is False
    assert res_gap_unk[1] == gap.note
    assert res_gap_unk[2] == "missing_election"


def test_reconcile_reference_breaks_all_paths() -> None:
    """Direct unit test of every branch in ``reconcile_reference_breaks``."""
    missing = REASON_MISSING_ELECTION_BETWEEN.to_dict()
    own_place = BilingualText("Zuschnitt geändert.", "Boundaries redrawn.").to_dict()
    own_zero = BilingualText(
        "Bei der vorherigen Wahl keine Stimmen in Musterhausen oder nicht angetreten.",
        "No votes in Musterhausen in the previous election, or did not stand.",
    ).to_dict()
    fallback = REASON_REFERENCE_OMITTED_TO_MATCH_AREA

    def _series(code: str, reason: dict[str, str] | None = None) -> list[dict[str, Any]]:
        return [
            {
                "party": {"key": "delta"},
                "contest": "second_vote",
                "points": [
                    {
                        "election": "e1",
                        "date": "2017-09-24",
                        "joined": False,
                        "break_reason": None,
                    },
                    {
                        "election": "e3",
                        "date": "2025-02-23",
                        "joined": False,
                        "break_code": code,
                        "break_reason": reason if reason is not None else dict(missing),
                    },
                ],
            }
        ]

    # 1. Reference has votes in between -> omitted_to_match_area even if own had zero-vote text.
    s_ref_votes = _series("party_did_not_stand")
    reconcile_reference_breaks(
        s_ref_votes,
        available_dates={("delta", "second_vote"): {date(2021, 9, 26)}},
        own_break_reasons={("delta", "second_vote", "e3"): own_zero},
        fallback_reason=fallback,
    )
    assert s_ref_votes[0]["points"][1]["break_code"] == "omitted_to_match_area"
    assert s_ref_votes[0]["points"][1]["break_reason"] == own_zero

    # 2. Reference has votes in between and own had generic missing text -> fallback text + code.
    s_ref_fallback = _series("party_did_not_stand")
    reconcile_reference_breaks(
        s_ref_fallback,
        available_dates={("delta", "second_vote"): {date(2021, 9, 26)}},
        own_break_reasons={("delta", "second_vote", "e3"): missing},
        fallback_reason=fallback,
    )
    assert s_ref_fallback[0]["points"][1]["break_code"] == "omitted_to_match_area"
    assert s_ref_fallback[0]["points"][1]["break_reason"] == fallback.to_dict()

    # 3. Reference has NO votes in between; own had place_break -> legacy break_reason preserved,
    #    but break_code keeps the reference line's own missing_election classification.
    s_own_place = _series("missing_election")
    reconcile_reference_breaks(
        s_own_place,
        available_dates={},
        own_break_reasons={("delta", "second_vote", "e3"): own_place},
        fallback_reason=fallback,
    )
    assert s_own_place[0]["points"][1]["break_code"] == "missing_election"
    assert s_own_place[0]["points"][1]["break_reason"] == own_place

    # 4. Reference has NO votes in between and own also had missing -> keeps reference's own code.
    s_absent = _series("party_did_not_stand")
    reconcile_reference_breaks(
        s_absent,
        available_dates={},
        own_break_reasons={("delta", "second_vote", "e3"): missing},
        fallback_reason=fallback,
    )
    assert s_absent[0]["points"][1]["break_code"] == "party_did_not_stand"
    assert s_absent[0]["points"][1]["break_reason"] == missing


def test_withheld_turnout_is_coded_figure_withheld() -> None:
    """A withheld turnout or share anomaly is coded figure_withheld, not different_basis."""
    s1 = SeriesElectionSlice("e1", "federal", date(2017, 9, 24), "all", "second_vote", {}, {})
    s2_turnout = SeriesElectionSlice(
        "e2",
        "federal",
        date(2021, 9, 26),
        "all",
        "second_vote",
        {},
        {},
        turnout_extra_refusal=REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW,
    )
    s3 = SeriesElectionSlice("e3", "federal", date(2025, 2, 23), "all", "second_vote", {}, {})

    joined, reason, code = classify_line_break(
        prev=s1,
        curr=s2_turnout,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s1.election_date, s2_turnout.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
        for_turnout=True,
    )
    assert joined is False
    assert reason == REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW
    assert code == "figure_withheld"

    joined_prev, reason_prev, code_prev = classify_line_break(
        prev=s2_turnout,
        curr=s3,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s2_turnout.election_date, s3.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
        for_turnout=True,
    )
    assert joined_prev is False
    assert reason_prev is not None
    assert code_prev == "figure_withheld"

    s2_other = SeriesElectionSlice(
        "e2",
        "federal",
        date(2021, 9, 26),
        "all",
        "second_vote",
        {},
        {},
        extra_refusal=REASON_OTHER_MUNICIPALITY_POSTAL,
    )
    _, _, code_other = classify_line_break(
        prev=s1,
        curr=s2_other,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s1.election_date, s2_other.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
    )
    assert code_other == "figure_withheld"

    s2_postal_bb = SeriesElectionSlice(
        "e2",
        "federal",
        date(2021, 9, 26),
        "ballot_box",
        "second_vote",
        {},
        {},
        extra_refusal=REASON_POSTAL_IN_BALLOT_BOX,
    )
    _, _, code_postal_bb = classify_line_break(
        prev=s1,
        curr=s2_postal_bb,
        prev_basis="ballot_box",
        curr_basis="ballot_box",
        all_dates_of_kind=(s1.election_date, s2_postal_bb.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
    )
    assert code_postal_bb == "different_basis"


def test_reference_line_on_same_basis_across_missing_point_keeps_missing_election_code(
    helpers: Any, wahlen_validator: ContractValidator
) -> None:
    """Reference points on the same basis across an absent middle point keep missing_election."""
    ev = BilingualText("Test.", "Test.")
    cfg = PlacesConfig(
        places=(
            PlaceDef(
                slug="adorf",
                name="Adorf",
                periods=(
                    PlacePeriod(
                        from_date=date(2000, 1, 1),
                        to_date=None,
                        numbers=("1",),
                        evidence=ev,
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )
    registry = build_party_registry(
        (
            PartyIdentity("alpha", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("beta", "BET", "Beta Partei", "party", ("BET",)),
        )
    )
    contest = ContestRow(
        "second_vote", 1, (helpers.make_option(1, "ALP"), helpers.make_option(2, "BET"))
    )
    ref_area = ReferenceAreaDef(
        level="state", key="990000000000", name=BilingualText("Nordland", "Nordland")
    )

    def _make_el(slug: str, dt: date, postal_mode: str) -> Any:
        u = helpers.make_unit(
            "1",
            postal_mode=postal_mode,
            entitled=200,
            voters=100,
            invalid=0,
            valid=100,
            votes=((1, 60), (2, 40)),
        )
        # Reference always publishes 'all' only, so it matches 2012 & 2022 ('all')
        # and has no matching point for 2017 ('ballot_box').
        ref_in = ReferenceTotalInput(
            area=ref_area,
            election_kind="state",
            election_date=dt,
            round=1,
            result_status="final",
            source_key=f"ref-{slug}",
            sha256="b" * 64,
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
                                ReferenceOptionInput(1, "ALP", "ALP", "list", 420),
                                ReferenceOptionInput(2, "BET", "BET", "list", 280),
                            ),
                        ),
                    ),
                ),
            ),
        )
        return replace(
            helpers.make_election(
                slug, kind="state", election_date=dt, contests=(contest,), units=(u,)
            ),
            references=(ref_in,),
        )

    elections = (
        _make_el("ltw-2012", date(2012, 5, 6), "included"),
        _make_el("ltw-2017", date(2017, 5, 7), "separate"),
        _make_el("ltw-2022", date(2022, 5, 8), "included"),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=elections,
        places_config=cfg,
        party_registry=registry,
    )
    place_detail = get_place(data, helpers.invented_ars, "adorf")
    wahlen_validator.validate(
        "getPlace", f"/v1/elections/{helpers.invented_ars}/places/adorf", place_detail
    )

    state_block = next(k for k in place_detail["kinds"] if k["kind"] == "state")
    own_alp = next(s for s in state_block["series"] if s["party"]["key"] == "alpha")
    assert [p["basis"] for p in own_alp["points"]] == ["all", "ballot_box", "all"]
    assert own_alp["points"][2]["break_code"] == "different_basis"

    ref_alp = next(
        s for s in state_block["reference_series"][0]["series"] if s["party"]["key"] == "alpha"
    )
    assert [(p["election"], p["basis"]) for p in ref_alp["points"]] == [
        ("ltw-2012", "all"),
        ("ltw-2022", "all"),
    ]
    assert ref_alp["points"][1]["joined"] is False
    assert ref_alp["points"][1]["break_code"] == "missing_election"


def test_multiple_intervening_elections_missing_contest_in_one_is_missing_election() -> None:
    """If any intervening election lacks the contest, break_code is missing_election, not absent."""
    s_2013 = SeriesElectionSlice("e1", "federal", date(2013, 9, 22), "all", "second_vote", {}, {})
    s_2025 = SeriesElectionSlice("e4", "federal", date(2025, 2, 23), "all", "second_vote", {}, {})
    d_2017 = date(2017, 9, 24)
    d_2021 = date(2021, 9, 26)
    joined, _, code = classify_line_break(
        prev=s_2013,
        curr=s_2025,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s_2013.election_date, d_2017, d_2021, s_2025.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
        contest="second_vote",
        contest_dates=frozenset({s_2013.election_date, d_2017, s_2025.election_date}),
    )
    assert joined is False
    assert code == "missing_election"


def test_serialize_contest_uses_missing_contest_change_refusal_for_group_only_contest() -> None:
    """When previous election lacks the contest and only group options exist, reason names missing contest."""
    group_opt = OptionRow(
        position=1,
        printed_name="Übrige",
        printed_short="Übrige",
        kind="group",
        source_column="Übrige",
    )
    agg = AggContest(
        contest=ContestRow(kind="second_vote", position=1, options=(group_opt,)),
        leads=True,
        basis="all",
        turnout={
            "basis": "all",
            "entitled": 100,
            "voters": 80,
            "valid": 80,
            "invalid": 0,
            "turnout_percent": 80.0,
            "turnout_of_100": 80,
        },
        valid=80,
        options=(AggOption(option=group_opt, party_key=None, votes=80, share_percent=100.0),),
        by_party={},
    )
    out = serialize_contest(
        agg,
        area_name="Musterhausen",
        prev_slug="wahl-2021",
        prev_contest=None,
        refusal=None,
        missing_prev_reason=REASON_FIRST_ELECTION,
        include_against=True,
    )
    assert out["findings"]["change_state"] == "not_compared"
    assert out["findings"]["change_reason"] == REASON_MISSING_CONTEST.to_dict()
