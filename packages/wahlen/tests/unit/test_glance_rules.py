"""Direct unit tests for every single-home glance-view derivation function."""

from __future__ import annotations

from datetime import date

import pytest

from wahlen._answers_contest import serialize_contest
from wahlen._answers_series_cmp import classify_line_break
from wahlen._glance_rules import (
    REASON_NO_COMPARABLE_OPTIONS,
    REASON_OPTION_NOT_IN_PLACE,
    REASON_PLACE_CONTEST_ABSENT,
    REASON_PLACE_MISSING_FIGURE,
    REASON_PLACES_DIFFERENT_BASIS,
    REASON_PLACES_UNKNOWN_BASIS,
    LatestContestAvailability,
    build_code_texts,
    classify_latest_presence,
    latest_contest_availability_from_slices,
    latest_election_by_contest,
    previous_share_percent,
    reference_latest_contest_availability,
    resolve_change_reason,
    round_whole_percent,
    summarize_basis,
    turnout_of_100,
)
from wahlen.answers_series import SeriesElectionSlice, SeriesOptionEntry
from wahlen.findings import evaluate_places_shared_basis, rank_places_for_option
from wahlen.math_rules import (
    REASON_COUNTED_WITH_OTHER,
    REASON_DIFFERENT_BASIS,
    REASON_FIRST_ELECTION,
)
from wahlen.model import BilingualText, ContestRow, GapDef, OptionRow
from wahlen.prepare import AggContest, AggOption
from wahlen.references import (
    PreparedReference,
    ReferenceAreaDef,
    ResolvedReferenceContest,
    ResolvedReferenceOption,
)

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


def test_latest_presence_and_reference_availability_rules() -> None:
    """Single-home latest-election presence, own/reference availability, and code texts."""
    assert classify_latest_presence("alpha", None) == "unknown"
    assert (
        classify_latest_presence("alpha", LatestContestAvailability(has_result=False)) == "unknown"
    )
    avail = LatestContestAvailability(has_result=True, parties_with_votes=frozenset({"alpha"}))
    assert classify_latest_presence("alpha", avail) == "stood"
    assert classify_latest_presence("beta", avail) == "ended_or_absent"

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
            "second_vote": {
                "alpha": SeriesOptionEntry("alpha", 20, 60.0),
                "zero_party": SeriesOptionEntry("zero_party", 0, 0.0),
            },
            "first_vote": {"beta": SeriesOptionEntry("beta", 15, 45.0)},
        },
        declared_party_keys_by_contest={"second_vote": frozenset({"alpha", "delta"})},
    )
    latest = latest_election_by_contest([s2, s1])
    assert latest == {"second_vote": "e2", "first_vote": "e2"}
    own_avail = latest_contest_availability_from_slices([s1, s2], latest)
    assert own_avail["second_vote"] == LatestContestAvailability(
        has_result=True,
        parties_with_votes=frozenset({"alpha"}),
        declared_party_keys=frozenset({"alpha", "delta"}),
        group_labels_by_basis=((),),
    )
    assert own_avail["first_vote"] == LatestContestAvailability(
        has_result=True,
        parties_with_votes=frozenset({"beta"}),
        declared_party_keys=frozenset(),
        group_labels_by_basis=((),),
    )
    assert latest_contest_availability_from_slices([s1], latest)["second_vote"] == (
        LatestContestAvailability(has_result=False)
    )
    pooled_avail = LatestContestAvailability(
        has_result=True,
        parties_with_votes=frozenset({"alpha"}),
        declared_party_keys=frozenset({"delta"}),
        group_labels_by_basis=(("Wählergruppen",),),
    )
    assert classify_latest_presence("wg", pooled_avail, party_kind="voter_group") == "unknown"
    assert classify_latest_presence("delta", pooled_avail, party_kind="voter_group") == (
        "ended_or_absent"
    )
    assert classify_latest_presence("gamma", pooled_avail, party_kind="party") == "ended_or_absent"

    ref_opt_a = ResolvedReferenceOption("alpha", None, "ALP", 500, 50.0)
    ref_opt_z = ResolvedReferenceOption("zero_party", None, "ZER", 0, 0.0)
    ref_rc = ResolvedReferenceContest(
        kind="second_vote",
        position=1,
        basis="all",
        districts=10,
        turnout={},
        valid=1000,
        options=(ref_opt_a, ref_opt_z),
        by_lookup_party={"alpha": ref_opt_a, "zero_party": ref_opt_z},
    )
    ref_obj = PreparedReference(
        area=ReferenceAreaDef("country", "990000000000", BilingualText("Land", "Land")),
        source_id="s1",
        sha256="a" * 64,
        result_contests=(ref_rc,),
        ballot_box_contests=(),
        postal_contests=(),
    )
    ref_avail = reference_latest_contest_availability({"e2": ref_obj}, latest)
    assert ref_avail["second_vote"] == LatestContestAvailability(
        has_result=True,
        parties_with_votes=frozenset({"alpha"}),
        declared_party_keys=frozenset(),
        group_labels_by_basis=((),),
    )
    assert ref_avail["first_vote"] == LatestContestAvailability(has_result=False)
    assert reference_latest_contest_availability({"e2": None}, latest)["second_vote"] == (
        LatestContestAvailability(has_result=False)
    )

    texts = build_code_texts()
    assert set(texts["latest_presence"]) == {"stood", "ended_or_absent", "unknown"}
    assert "at least one intervening election" in texts["line_breaks"]["no_votes_or_absent"]["en"]
    assert "Did not stand" in texts["line_breaks"]["party_did_not_stand"]["en"]


def test_classify_line_break_all_codes() -> None:
    """``classify_line_break`` returns distinct codes for basis, gap, absent party, and place break."""
    s1 = SeriesElectionSlice(
        "e1", "federal", date(2013, 9, 22), "without_postal", "second_vote", {}, {}
    )
    s2 = SeriesElectionSlice("e2", "federal", date(2017, 9, 24), "all", "second_vote", {}, {})
    s3 = SeriesElectionSlice("e3", "federal", date(2021, 9, 26), "all", "second_vote", {}, {})
    s4 = SeriesElectionSlice("e4", "federal", date(2025, 2, 23), "all", "second_vote", {}, {})

    joined, reason, code = classify_line_break(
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
    assert reason is not None

    joined, reason, code = classify_line_break(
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
    assert reason is not None

    joined, reason, code = classify_line_break(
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
    assert reason is not None

    gap = GapDef(
        "federal", date(2019, 1, 1), date(2019, 12, 31), "everything", BilingualText("Lücke", "Gap")
    )
    joined, reason, code = classify_line_break(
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
    assert reason == gap.note

    p_break = BilingualText("Zuschnitt geändert.", "Boundaries redrawn.")
    joined, reason, code = classify_line_break(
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
    assert reason == p_break

    joined, reason, code = classify_line_break(
        prev=s2,
        curr=s3,
        prev_basis="all",
        curr_basis="all",
        all_dates_of_kind=(s2.election_date, s3.election_date),
        gaps=(),
        unresolved_dates=(),
        place_break=None,
    )
    assert (joined, reason, code) == (True, None, None)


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
    """Uncounted other-basis places, 2-vs-1 mixed bases, and single comparable places."""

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


def test_serialize_contest_uses_contest_change_refusal_when_no_party_options() -> None:
    """Contest-level change refusal is preserved even when all options are pooled groups."""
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
        prev_contest=agg,
        refusal=REASON_DIFFERENT_BASIS,
        missing_prev_reason=REASON_FIRST_ELECTION,
        include_against=True,
    )
    assert out["findings"]["change_state"] == "not_compared"
    assert out["findings"]["change_reason"] == REASON_DIFFERENT_BASIS.to_dict()
