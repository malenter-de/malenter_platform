"""Direct unit tests for every single-home glance-view derivation function."""

from __future__ import annotations

from datetime import date

import pytest

from wahlen._answers_series_cmp import classify_line_break
from wahlen._glance_rules import (
    REASON_NO_COMPARABLE_OPTIONS,
    REASON_OPTION_NOT_IN_PLACE,
    REASON_PLACE_CONTEST_ABSENT,
    REASON_PLACE_MISSING_FIGURE,
    REASON_PLACES_DIFFERENT_BASIS,
    REASON_PLACES_UNKNOWN_BASIS,
    latest_election_by_contest,
    party_stood_in_latest,
    previous_share_percent,
    resolve_change_reason,
    round_whole_percent,
    standing_parties_in_latest,
    summarize_basis,
    turnout_of_100,
)
from wahlen.answers_series import SeriesElectionSlice
from wahlen.findings import evaluate_places_shared_basis, rank_places_for_option
from wahlen.math_rules import (
    REASON_COUNTED_WITH_OTHER,
    REASON_FIRST_ELECTION,
    REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW,
    REASON_OTHER_MUNICIPALITY_POSTAL,
    REASON_POSTAL_IN_BALLOT_BOX,
)
from wahlen.model import BilingualText, GapDef

pytestmark = pytest.mark.unit


def test_summarize_basis_uniform_mixed_and_empty() -> None:
    """``summarize_basis`` returns the shared basis, ``mixed`` on difference, ``unknown`` if empty."""
    assert summarize_basis([]) == "unknown"
    assert summarize_basis(["all"]) == "all"
    assert summarize_basis(["ballot_box", "ballot_box"]) == "ballot_box"
    assert summarize_basis(["unknown", "unknown"]) == "unknown"
    assert summarize_basis(["without_postal", "all"]) == "mixed"
    assert summarize_basis(["ballot_box", "unknown"]) == "mixed"


def test_previous_share_percent_rounding_and_none_cases() -> None:
    """``previous_share_percent`` uses the single half-up one-decimal rounding rule."""
    assert previous_share_percent(255, 1000) == 25.5
    assert previous_share_percent(2505, 10000) == 25.1
    assert previous_share_percent(0, 100) == 0.0
    assert previous_share_percent(None, 100) is None
    assert previous_share_percent(10, 0) is None
    assert previous_share_percent(10, None) is None


def test_round_whole_percent_and_turnout_of_100() -> None:
    """``round_whole_percent`` and ``turnout_of_100`` round half up and guard non-all bases."""
    assert round_whole_percent(825, 1000) == 83
    assert round_whole_percent(8249, 10000) == 82
    assert round_whole_percent(None, 1000) is None
    assert round_whole_percent(100, 0) is None
    assert (
        turnout_of_100({"basis": "all", "voters": 825, "entitled": 1000, "turnout_percent": 82.5})
        == 83
    )
    assert (
        turnout_of_100(
            {"basis": "ballot_box", "voters": 825, "entitled": 1000, "turnout_percent": None}
        )
        is None
    )
    assert (
        turnout_of_100({"basis": "all", "voters": 825, "entitled": 1000, "turnout_percent": None})
        is None
    )


def test_resolve_change_reason_precedence() -> None:
    """``resolve_change_reason`` prefers contest refusal, then uniform option refusal, then fallback."""
    assert (
        resolve_change_reason([], contest_refusal=REASON_FIRST_ELECTION)
        == REASON_FIRST_ELECTION.to_dict()
    )
    r1 = {"de": "Grund A.", "en": "Reason A."}
    r2 = {"de": "Grund B.", "en": "Reason B."}
    opts_uniform = [
        {"kind": "list", "comparison": {"reason": r1}},
        {"kind": "list", "comparison": {"reason": r1}},
        {"kind": "group", "comparison": {"reason": r2}},
    ]
    assert resolve_change_reason(opts_uniform) == r1
    opts_mixed = [
        {"kind": "list", "comparison": {"reason": r1}},
        {"kind": "list", "comparison": {"reason": r2}},
    ]
    assert resolve_change_reason(opts_mixed) == REASON_NO_COMPARABLE_OPTIONS.to_dict()


def test_party_stood_in_latest_rule() -> None:
    """``party_stood_in_latest`` and ``latest_election_by_contest`` single-home rules."""
    pts = [
        {"election": "e1", "votes": 100, "share_percent": 20.0},
        {"election": "e2", "votes": 120, "share_percent": 24.0},
    ]
    assert party_stood_in_latest(pts, "e2") is True
    assert party_stood_in_latest(pts, "e3") is False
    assert (
        party_stood_in_latest(pts, "e3", party_key="alpha", standing_in_latest=frozenset({"alpha"}))
        is True
    )
    assert party_stood_in_latest([pts[0]], "e1") is True
    assert (
        party_stood_in_latest([{"election": "e2", "votes": None, "share_percent": None}], "e2")
        is False
    )
    assert party_stood_in_latest(pts, None) is False

    from wahlen.answers_series import SeriesOptionEntry

    s1 = SeriesElectionSlice(
        "e1",
        "federal",
        date(2021, 9, 26),
        "all",
        "second_vote",
        {},
        {"second_vote": {"alpha": SeriesOptionEntry("alpha", 10, 50.0)}},
    )
    s2 = SeriesElectionSlice(
        "e2",
        "federal",
        date(2025, 2, 23),
        "all",
        "second_vote",
        {},
        {
            "second_vote": {"alpha": SeriesOptionEntry("alpha", 20, 60.0)},
            "first_vote": {"beta": SeriesOptionEntry("beta", 15, 45.0)},
        },
        declared_party_keys_by_contest={"second_vote": frozenset({"alpha", "delta"})},
    )
    latest = latest_election_by_contest([s2, s1])
    assert latest == {"second_vote": "e2", "first_vote": "e2"}
    assert standing_parties_in_latest([s1, s2], latest) == {
        "second_vote": frozenset({"alpha", "delta"}),
        "first_vote": frozenset({"beta"}),
    }


def test_classify_line_break_all_codes() -> None:
    """``classify_line_break`` returns distinct codes for basis, gap, absent party, and place break."""
    s1 = SeriesElectionSlice(
        "e1", "federal", date(2013, 9, 22), "without_postal", "second_vote", {}, {}
    )
    s2 = SeriesElectionSlice("e2", "federal", date(2017, 9, 24), "all", "second_vote", {}, {})
    s3 = SeriesElectionSlice("e3", "federal", date(2021, 9, 26), "all", "second_vote", {}, {})
    s4 = SeriesElectionSlice("e4", "federal", date(2025, 2, 23), "all", "second_vote", {}, {})

    joined, reason, code, text = classify_line_break(
        prev=s1,
        curr=s2,
        prev_basis="without_postal",
        curr_basis="all",
        all_dates_of_kind=(s1.election_date, s2.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
    )
    assert (joined, code) == (False, "different_basis")
    assert reason is not None and text == reason

    joined, reason, code, text = classify_line_break(
        prev=s2,
        curr=s4,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s2.election_date, s3.election_date, s4.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
        contest="second_vote",
        contest_dates=frozenset({s2.election_date, s3.election_date, s4.election_date}),
    )
    assert (joined, code) == (False, "party_did_not_stand")
    assert reason is not None and text is not None and "Did not stand" in text.en

    joined, reason, code, text = classify_line_break(
        prev=s2,
        curr=s4,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s2.election_date, s3.election_date, s4.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
        contest="second_vote",
        contest_dates=frozenset({s2.election_date, s4.election_date}),
    )
    assert (joined, code) == (False, "missing_election")
    assert reason is not None and text == reason

    gap = GapDef(
        "federal", date(2019, 1, 1), date(2019, 12, 31), "everything", BilingualText("Lücke", "Gap")
    )
    joined, reason, code, text = classify_line_break(
        prev=s2,
        curr=s3,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s2.election_date, s3.election_date),
        gaps=(gap,),
        unresolved_dates=(),
        place_break=None,
        contest="second_vote",
    )
    assert (joined, code) == (False, "missing_election")
    assert reason == gap.note and text == gap.note

    p_break = BilingualText("Zuschnitt geändert.", "Boundaries redrawn.")
    joined, reason, code, text = classify_line_break(
        prev=s2,
        curr=s3,
        prev_basis="ballot_box",
        curr_basis="ballot_box",
        all_dates_of_kind=(s2.election_date, s3.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=p_break,
        place_level=True,
    )
    assert (joined, code) == (False, "place_break")
    assert reason == p_break and text == p_break

    joined, reason, code, text = classify_line_break(
        prev=s2,
        curr=s3,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s2.election_date, s3.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
    )
    assert (joined, reason, code, text) == (True, None, None, None)


def test_evaluate_places_shared_basis_and_rank_places_for_option_ties_and_missing() -> None:
    """Ties keep places' own order; missing figures never turn into 0; mixed bases refuse comparison."""
    # Reverse-alphabetical place order: Zedernhof (idx 0), Mittelort (idx 1), Ahornfeld (idx 2).
    places = [
        {
            "slug": "zedernhof",
            "name": "Zedernhof",
            "basis": "ballot_box",
            "contests": [
                {
                    "kind": "second_vote",
                    "turnout": {"basis": "ballot_box", "valid": 100},
                    "options": [
                        {
                            "party_key": "alpha",
                            "printed_name": "ALP",
                            "votes": 40,
                            "share_percent": 40.0,
                        },
                        {
                            "party_key": "beta",
                            "printed_name": "BET",
                            "votes": 0,
                            "share_percent": 0.0,
                        },
                    ],
                }
            ],
        },
        {
            "slug": "mittelort",
            "name": "Mittelort",
            "basis": "ballot_box",
            "contests": [
                {
                    "kind": "second_vote",
                    "turnout": {"basis": "ballot_box", "valid": 200},
                    "options": [
                        # Missing figure (None, never 0) for alpha; absent for beta; gamma counted.
                        {
                            "party_key": "alpha",
                            "printed_name": "ALP",
                            "votes": None,
                            "share_percent": None,
                        },
                        {
                            "party_key": "gamma",
                            "printed_name": "GAM",
                            "votes": 100,
                            "share_percent": 50.0,
                        },
                    ],
                }
            ],
        },
        {
            "slug": "ahornfeld",
            "name": "Ahornfeld",
            "basis": "ballot_box",
            "contests": [
                {
                    "kind": "second_vote",
                    "turnout": {"basis": "ballot_box", "valid": 200},
                    "options": [
                        # Exact tie with Zedernhof (80/200 == 40/100 == 40.0%).
                        {
                            "party_key": "alpha",
                            "printed_name": "ALP",
                            "votes": 80,
                            "share_percent": 40.0,
                        },
                        {
                            "party_key": "beta",
                            "printed_name": "BET",
                            "votes": 20,
                            "share_percent": 10.0,
                        },
                    ],
                }
            ],
        },
    ]

    shared, comp, reason, entries = evaluate_places_shared_basis(places, "second_vote")
    assert (shared, comp, reason) == ("ballot_box", True, None)
    assert [e["slug"] for e in entries] == ["zedernhof", "mittelort", "ahornfeld"]
    assert all(e["comparable"] for e in entries)

    # Exact tie keeps places' own order: zedernhof BEFORE ahornfeld (reverse-alphabetical).
    ranked_a, missing_a = rank_places_for_option(
        ("party", "alpha"),
        places=places,
        place_entries=entries,
        contest_kind="second_vote",
        contest_comparable=comp,
        comparison_reason=reason,
    )
    assert [r["slug"] for r in ranked_a] == ["zedernhof", "ahornfeld"]
    assert missing_a == [
        {"slug": "mittelort", "name": "Mittelort", "reason": REASON_PLACE_MISSING_FIGURE.to_dict()}
    ]

    # Real 0 votes stays in ranked places; absent option goes to missing_places with reason.
    ranked_b, missing_b = rank_places_for_option(
        ("party", "beta"),
        places=places,
        place_entries=entries,
        contest_kind="second_vote",
        contest_comparable=comp,
        comparison_reason=reason,
    )
    assert [(r["slug"], r["share_percent"], r["votes"]) for r in ranked_b] == [
        ("ahornfeld", 10.0, 20),
        ("zedernhof", 0.0, 0),
    ]
    assert missing_b == [
        {"slug": "mittelort", "name": "Mittelort", "reason": REASON_OPTION_NOT_IN_PLACE.to_dict()}
    ]

    # Different counting bases between two places -> shared_basis='mixed', comparable=False.
    mixed_places = [
        places[0],
        {
            **places[2],
            "basis": "all",
            "contests": [{**places[2]["contests"][0], "turnout": {"basis": "all", "valid": 200}}],
        },
    ]
    m_shared, m_comp, m_reason, m_entries = evaluate_places_shared_basis(
        mixed_places, "second_vote"
    )
    assert m_shared == "mixed"
    assert m_comp is False
    assert m_reason == REASON_PLACES_DIFFERENT_BASIS.to_dict()
    assert all(not e["comparable"] for e in m_entries)
    m_ranked, m_missing = rank_places_for_option(
        ("party", "alpha"),
        places=mixed_places,
        place_entries=m_entries,
        contest_kind="second_vote",
        contest_comparable=m_comp,
        comparison_reason=m_reason,
    )
    assert m_ranked == []
    assert len(m_missing) == 2

    # Unknown basis across all places -> shared_basis='unknown', comparable=False.
    unk_places = [
        {
            **places[0],
            "basis": "unknown",
            "contests": [
                {**places[0]["contests"][0], "turnout": {"basis": "unknown", "valid": 100}}
            ],
        },
    ]
    u_shared, u_comp, u_reason, _ = evaluate_places_shared_basis(unk_places, "second_vote")
    assert (u_shared, u_comp, u_reason) == (
        "unknown",
        False,
        REASON_PLACES_UNKNOWN_BASIS.to_dict(),
    )

    # Place-level refusal excludes that place with its exact reason, keeping others comparable.
    _, p_comp, _, p_entries = evaluate_places_shared_basis(
        places, "second_vote", place_refusals={"ahornfeld": REASON_COUNTED_WITH_OTHER}
    )
    assert p_comp is True
    assert p_entries[2]["comparable"] is False
    assert p_entries[2]["reason"] == REASON_COUNTED_WITH_OTHER.to_dict()

    # Place missing the contest altogether (with two other counted places, still comparable).
    no_contest_places = [places[0], places[1], {**places[2], "contests": []}]
    _, nc_comp, _, nc_entries = evaluate_places_shared_basis(no_contest_places, "second_vote")
    assert nc_comp is True
    assert nc_entries[2]["comparable"] is False
    assert nc_entries[2]["reason"] == REASON_PLACE_CONTEST_ABSENT.to_dict()


def test_evaluate_places_shared_basis_edges() -> None:
    """L3 edges: uncounted place on another basis, 2-vs-1 mixed bases, and single place."""

    def _pl(slug: str, name: str, basis: str, share: float | None) -> dict[str, object]:
        return {
            "slug": slug,
            "name": name,
            "basis": basis,
            "contests": [
                {
                    "kind": "second_vote",
                    "turnout": {"basis": basis, "valid": 100 if share is not None else None},
                    "options": [
                        {
                            "party_key": "alpha",
                            "printed_name": "ALP",
                            "votes": int(share) if share is not None else None,
                            "share_percent": share,
                        }
                    ],
                }
            ],
        }

    p_bb1 = _pl("zedernhof", "Zedernhof", "ballot_box", 40.0)
    p_bb2 = _pl("ahornfeld", "Ahornfeld", "ballot_box", 60.0)
    p_all_uncounted = _pl("mittelort", "Mittelort", "all", None)
    p_all_counted = _pl("mittelort", "Mittelort", "all", 50.0)

    # 1. Uncounted place on another basis must not poison shared_basis of the counted places.
    shared, comp, reason, entries = evaluate_places_shared_basis(
        [p_bb1, p_bb2, p_all_uncounted], "second_vote"
    )
    assert (shared, comp, reason) == ("ballot_box", True, None)
    assert [e["comparable"] for e in entries] == [True, True, False]
    assert entries[2]["reason"] == REASON_PLACE_MISSING_FIGURE.to_dict()
    ranked, missing = rank_places_for_option(
        ("party", "alpha"),
        places=[p_bb1, p_bb2, p_all_uncounted],
        place_entries=entries,
        contest_kind="second_vote",
        contest_comparable=comp,
        comparison_reason=reason,
    )
    assert [r["slug"] for r in ranked] == ["ahornfeld", "zedernhof"]
    assert [m["slug"] for m in missing] == ["mittelort"]

    # 2. Two counted places on ballot_box + one on all: the two alike remain comparable.
    m_shared, m_comp, m_reason, m_entries = evaluate_places_shared_basis(
        [p_bb1, p_bb2, p_all_counted], "second_vote"
    )
    assert m_shared == "mixed"
    assert m_comp is False
    assert m_reason == REASON_PLACES_DIFFERENT_BASIS.to_dict()
    assert [e["comparable"] for e in m_entries] == [True, True, False]
    assert m_entries[0]["reason"] is None
    assert m_entries[1]["reason"] is None
    assert m_entries[2]["reason"] == REASON_PLACES_DIFFERENT_BASIS.to_dict()

    # 3. Single comparable place: nothing can stand beside it, so comparable is False.
    s_shared, s_comp, s_reason, s_entries = evaluate_places_shared_basis([p_bb1], "second_vote")
    assert s_shared == "ballot_box"
    assert s_comp is False
    assert s_reason is not None
    assert s_entries[0]["comparable"] is False
    assert s_entries[0]["reason"] == s_reason


def test_withheld_turnout_is_coded_figure_withheld() -> None:
    """L4: a withheld turnout/share anomaly is coded figure_withheld, not different_basis."""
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

    joined, reason, code, text = classify_line_break(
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
    assert text == reason

    joined_prev, reason_prev, code_prev, text_prev = classify_line_break(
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
    assert reason_prev is not None and text_prev == reason_prev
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
    _, _, code_other, _ = classify_line_break(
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
    _, _, code_postal_bb, _ = classify_line_break(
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
