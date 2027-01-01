"""Unit tests for state-border ballot splits, reverse shifts and repeated ballot changes."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from malenter.instance import AreaConfig, FormerAreaKey
from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
from wahlen.math_rules import REASON_MISSING_CONTEST
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ElectionKindReferenceRule,
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceRegistry,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit

STATE_01_AREA = AreaConfig(ars="010990001001", name="Nordort", level="municipality")
STATE_03_AREA = AreaConfig(ars="030990001001", name="Heidestadt", level="municipality")
BORDER_TO_01_AREA = AreaConfig(
    ars="010990001001",
    name="Grenzort",
    level="municipality",
    former_keys=(
        FormerAreaKey(
            ars="030990001001",
            valid_from=None,
            valid_to=date(1992, 12, 31),
            evidence="Wechsel zum 1.1.1993",
            evidence_en="Transferred on 1 Jan 1993",
        ),
    ),
)


def _registry():
    return build_party_registry(
        [
            PartyIdentity("alp", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("blp", "BLP", "Beta Partei", "party", ("BLP",)),
        ]
    )


def _places_cfg() -> PlacesConfig:
    ev = BilingualText(de="Testbeleg", en="Test evidence")
    return PlacesConfig(
        places=(
            PlaceDef(
                "mitte",
                "Mitte",
                (PlacePeriod(date(1985, 1, 1), None, ("001",), ev, True, None),),
            ),
        ),
        unresolved=(),
    )


def _ref_reg() -> ReferenceRegistry:
    return ReferenceRegistry(
        country=ReferenceAreaDef(
            level="country",
            key="000000000000",
            name=BilingualText(de="Deutschland", en="Germany"),
        ),
        states_by_prefix={
            "01": ReferenceAreaDef(
                level="state",
                key="010000000000",
                name=BilingualText(de="Schleswig-Holstein", en="Schleswig-Holstein"),
                prefix="01",
            ),
            "03": ReferenceAreaDef(
                level="state",
                key="030000000000",
                name=BilingualText(de="Niedersachsen", en="Lower Saxony"),
                prefix="03",
            ),
        },
        rules_by_kind={"state": ElectionKindReferenceRule(level="state")},
    )


def _src(year: int) -> SourceMeta:
    return SourceMeta(
        id=f"src-ltw-{year}",
        title=f"Landtagswahl {year}",
        publisher="Landeswahlleitung",
        official_url=f"https://example.invalid/ltw-{year}",
        retrieved_on=date(2026, 1, 1),
        licence="CC BY 4.0",
        sha256="c" * 64,
        role="primary",
        channel="official",
    )


def _single_el(year: int, *, votes: tuple[int, int], area_key: str) -> ElectionInput:
    opts = (
        OptionRow(1, "list", "ALP", "ALP", "D1"),
        OptionRow(2, "list", "BLP", "BLP", "D2"),
    )
    return ElectionInput(
        slug=f"landtagswahl-{year}",
        kind="state",
        election_date=date(year, 3, 20),
        round=1,
        title=BilingualText(de=f"Landtagswahl {year}", en=f"State Election {year}"),
        result_status="final",
        contests=(ContestRow("single", 1, opts),),
        units=(
            UnitRow(
                area_key=area_key,
                number="001",
                printed_name="Mitte",
                kind="ballot_box",
                postal_mode="included",
                source_ref="s:1",
                contests=(
                    UnitContestRow(
                        "single",
                        1,
                        TurnoutRow(entitled=200, voters=sum(votes), invalid=0, valid=sum(votes)),
                        (VoteRow(1, votes[0]), VoteRow(2, votes[1])),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_src(year),),
    )


def _two_vote_el(year: int, *, votes: tuple[int, int], area_key: str) -> ElectionInput:
    f_opts = (
        OptionRow(1, "candidate", "ALP", "ALP", "D1"),
        OptionRow(2, "candidate", "BLP", "BLP", "D2"),
    )
    s_opts = (
        OptionRow(1, "list", "ALP", "ALP", "F1"),
        OptionRow(2, "list", "BLP", "BLP", "F2"),
    )
    return ElectionInput(
        slug=f"landtagswahl-{year}",
        kind="state",
        election_date=date(year, 3, 20),
        round=1,
        title=BilingualText(de=f"Landtagswahl {year}", en=f"State Election {year}"),
        result_status="final",
        contests=(ContestRow("first_vote", 1, f_opts), ContestRow("second_vote", 2, s_opts)),
        units=(
            UnitRow(
                area_key=area_key,
                number="001",
                printed_name="Mitte",
                kind="ballot_box",
                postal_mode="included",
                source_ref="s:1",
                contests=(
                    UnitContestRow(
                        "first_vote",
                        1,
                        TurnoutRow(entitled=200, voters=sum(votes), invalid=0, valid=sum(votes)),
                        (VoteRow(1, votes[0]), VoteRow(2, votes[1])),
                    ),
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(entitled=200, voters=sum(votes), invalid=0, valid=sum(votes)),
                        (VoteRow(1, votes[0]), VoteRow(2, votes[1])),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_src(year),),
    )


def _with_state_total(election: ElectionInput) -> ElectionInput:
    """Attach a state total on every basis the election's own votes are counted on."""
    prefix = election.units[0].area_key[:2]
    contests = tuple(
        ReferenceContestInput(
            contest.kind,
            contest.position,
            (
                ReferenceBasisInput(
                    "all",
                    10,
                    1000,
                    100,
                    1000,
                    1000,
                    0,
                    1000,
                    tuple(
                        ReferenceOptionInput(
                            o.position, o.printed_name, o.printed_short, o.kind, 500
                        )
                        for o in contest.options
                    ),
                ),
            ),
        )
        for contest in election.contests
    )
    total = ReferenceTotalInput(
        area=_ref_reg().states_by_prefix[prefix],
        election_kind=election.kind,
        election_date=election.election_date,
        round=1,
        source_key=f"ref-{election.slug}",
        sha256="d" * 64,
        result_status="final",
        contests=contests,
    )
    return replace(election, references=(total,))


def _prepare(elections: list[ElectionInput], *, area: AreaConfig):
    return prepare_wahlen_data(
        release=ReleaseMeta("test-1", datetime(2026, 1, 1, tzinfo=UTC), "CC BY 4.0"),
        area=area,
        elections=elections,
        places_config=_places_cfg(),
        party_registry=_registry(),
        reference_registry=_ref_reg(),
        official_totals={},
    )


def test_state_move_before_ballot_change_emits_consistent_break_across_election_history_and_place() -> (
    None
):
    """1990 single (03, no rule) -> 1994 single (01, rule) -> 1998 two-vote (01) agrees everywhere."""
    elections = [
        _single_el(1990, votes=(50, 50), area_key="030990001001"),
        _single_el(1994, votes=(60, 40), area_key="010990001001"),
        _two_vote_el(1998, votes=(55, 45), area_key="010990001001"),
    ]
    data = _prepare(elections, area=BORDER_TO_01_AREA)

    hist = get_history(data, BORDER_TO_01_AREA.ars, "state")
    assert {s["contest"] for s in hist["series"]} == {"single", "second_vote", "first_vote"}
    alp_single = next(
        s for s in hist["series"] if s["party"]["key"] == "alp" and s["contest"] == "single"
    )
    alp_sec = next(
        s for s in hist["series"] if s["party"]["key"] == "alp" and s["contest"] == "second_vote"
    )
    assert [p["election"] for p in alp_single["points"]] == ["landtagswahl-1990"]
    assert [p["election"] for p in alp_sec["points"]] == ["landtagswahl-1994", "landtagswahl-1998"]

    # 1994 point in history must carry a true bilingual break reason (never REASON_MISSING_CONTEST).
    pt94_hist = alp_sec["points"][0]
    assert pt94_hist["comparison"]["with"] is None
    split_reason = pt94_hist["comparison"]["reason"]
    assert split_reason is not None
    assert split_reason != REASON_MISSING_CONTEST.to_dict()
    assert "1990" in split_reason["de"] and "1994" in split_reason["de"]
    assert "1990" in split_reason["en"] and "1994" in split_reason["en"]
    assert split_reason in hist["notes"]

    # 1994 -> 1998 remains joined and compared.
    assert alp_sec["points"][1]["comparison"]["with"] == "landtagswahl-1994"

    # getElection(1994) must agree with getHistory: NOT compared with 1990, same true break reason.
    e94 = get_election(data, BORDER_TO_01_AREA.ars, "landtagswahl-1994")
    e90 = get_election(data, BORDER_TO_01_AREA.ars, "landtagswahl-1990")
    s94 = e94["result"][0]
    assert s94["options"][0]["comparison"]["with"] is None
    assert s94["options"][0]["comparison"]["reason"] == split_reason
    assert s94["findings"]["change_state"] == "not_compared"
    assert s94["findings"]["change_reason"] == split_reason
    assert {**split_reason, "kind": "reading"} in e94["notes"]
    assert {**split_reason, "kind": "reading"} in e90["notes"]

    # getPlace must agree with getHistory and getElection.
    place = get_place(data, BORDER_TO_01_AREA.ars, "mitte")
    st_kind = next(k for k in place["kinds"] if k["kind"] == "state")
    assert split_reason in st_kind["notes"]
    pl_sec = next(
        s for s in st_kind["series"] if s["party"]["key"] == "alp" and s["contest"] == "second_vote"
    )
    assert pl_sec["points"][0]["comparison"]["with"] is None
    assert pl_sec["points"][0]["comparison"]["reason"] == split_reason


def test_two_vote_to_single_vote_shift_without_rule_emits_true_break_sentence() -> None:
    """A reverse two-vote -> single-vote ballot shift emits a bilingual break note and reason."""
    elections = [
        _two_vote_el(1994, votes=(60, 40), area_key=STATE_03_AREA.ars),
        _single_el(1998, votes=(55, 45), area_key=STATE_03_AREA.ars),
    ]
    data = _prepare(elections, area=STATE_03_AREA)

    hist = get_history(data, STATE_03_AREA.ars, "state")
    assert "notes" in hist and len(hist["notes"]) == 1
    note = hist["notes"][0]
    assert "1994" in note["de"] and "1998" in note["de"]
    assert "zwei" in note["de"] and "eine" in note["de"]
    assert "nicht miteinander verglichen" in note["de"]
    assert "1994" in note["en"] and "1998" in note["en"]
    assert "two" in note["en"] and "one" in note["en"]
    assert "not compared" in note["en"]

    e94 = get_election(data, STATE_03_AREA.ars, "landtagswahl-1994")
    e98 = get_election(data, STATE_03_AREA.ars, "landtagswahl-1998")
    assert {**note, "kind": "reading"} in e94["notes"]
    assert {**note, "kind": "reading"} in e98["notes"]
    assert e98["result"][0]["options"][0]["comparison"]["with"] is None
    assert e98["result"][0]["options"][0]["comparison"]["reason"] == note
    assert e98["result"][0]["findings"]["change_reason"] == note

    alp_single = next(
        s for s in hist["series"] if s["party"]["key"] == "alp" and s["contest"] == "single"
    )
    assert alp_single["points"][0]["comparison"]["reason"] == note


def test_repeated_ballot_changes_emit_one_true_sentence_per_change_without_inverted_years() -> None:
    """One -> two -> one -> two emits three chronological break sentences with true years."""
    elections = [
        _single_el(1990, votes=(50, 50), area_key=STATE_03_AREA.ars),
        _two_vote_el(1994, votes=(60, 40), area_key=STATE_03_AREA.ars),
        _single_el(1998, votes=(55, 45), area_key=STATE_03_AREA.ars),
        _two_vote_el(2002, votes=(45, 55), area_key=STATE_03_AREA.ars),
    ]
    data = _prepare(elections, area=STATE_03_AREA)

    hist = get_history(data, STATE_03_AREA.ars, "state")
    assert len(hist["notes"]) == 3
    n1, n2, n3 = hist["notes"]
    assert "1990" in n1["de"] and "1994" in n1["de"]
    assert "1994" in n2["de"] and "1998" in n2["de"]
    assert "1998" in n3["de"] and "2002" in n3["de"]
    for n in hist["notes"]:
        assert not ("Bis 1998" in n["de"] and "seit 1994" in n["de"])

    # Each election after a shift carries that specific shift's break reason.
    e94 = get_election(data, STATE_03_AREA.ars, "landtagswahl-1994")
    e98 = get_election(data, STATE_03_AREA.ars, "landtagswahl-1998")
    e02 = get_election(data, STATE_03_AREA.ars, "landtagswahl-2002")
    sec94 = next(c for c in e94["result"] if c["kind"] == "second_vote")
    sec02 = next(c for c in e02["result"] if c["kind"] == "second_vote")
    assert sec94["options"][0]["comparison"]["reason"] == n1
    assert e98["result"][0]["options"][0]["comparison"]["reason"] == n2
    assert sec02["options"][0]["comparison"]["reason"] == n3


def _assert_three_answers_agree_on_break(
    data,
    *,
    area_ars: str,
    break_slug: str,
    election_contest: str,
    series_contest: str,
    expected_from_year: int,
    expected_to_year: int,
) -> None:
    """Verify getElection, getHistory and getPlace all refuse joining/comparing across break_slug."""
    el = get_election(data, area_ars, break_slug)
    el_c = next(c for c in el["result"] if c["kind"] == election_contest)
    el_cmp = el_c["options"][0]["comparison"]
    assert el_cmp["with"] is None
    assert el_cmp["points"] is None
    assert el_cmp["votes"] is None
    reason = el_cmp["reason"]
    assert reason is not None
    assert str(expected_from_year) in reason["de"] and str(expected_to_year) in reason["de"]
    assert str(expected_from_year) in reason["en"] and str(expected_to_year) in reason["en"]
    assert {**reason, "kind": "reading"} in el["notes"]

    hist = get_history(data, area_ars, "state")
    assert reason in hist["notes"]
    h_series = next(
        s for s in hist["series"] if s["party"]["key"] == "alp" and s["contest"] == series_contest
    )
    h_pt = next(p for p in h_series["points"] if p["election"] == break_slug)
    assert h_pt["joined"] is False
    assert h_pt["comparison"]["with"] is None
    assert h_pt["comparison"]["points"] is None
    assert h_pt["comparison"]["votes"] is None
    assert h_pt["comparison"]["reason"] == reason

    place = get_place(data, area_ars, "mitte")
    st_kind = next(k for k in place["kinds"] if k["kind"] == "state")
    assert reason in st_kind["notes"]
    p_series = next(
        s
        for s in st_kind["series"]
        if s["party"]["key"] == "alp" and s["contest"] == series_contest
    )
    p_pt = next(p for p in p_series["points"] if p["election"] == break_slug)
    assert p_pt["joined"] is False
    assert p_pt["comparison"]["with"] is None
    assert p_pt["comparison"]["points"] is None
    assert p_pt["comparison"]["votes"] is None
    assert p_pt["comparison"]["reason"] == reason

    m_series = next(
        s
        for s in st_kind["municipality_series"]
        if s["party"]["key"] == "alp" and s["contest"] == series_contest
    )
    m_pt = next(p for p in m_series["points"] if p["election"] == break_slug)
    assert m_pt["joined"] is False


def test_recorded_ballot_break_wins_over_join_across_election_history_and_place() -> None:
    """Election, history and place all refuse joining/comparing across any recorded ballot break."""
    a01, a03 = STATE_01_AREA.ars, STATE_03_AREA.ars

    # 1. two -> one -> two with state change (03 -> 01 -> 01): 1994 moves to second_vote, must NOT join 1990.
    d_moved = _prepare(
        [
            _two_vote_el(1990, votes=(50, 50), area_key=a03),
            _single_el(1994, votes=(60, 40), area_key=a01),
            _two_vote_el(1998, votes=(55, 45), area_key=a01),
        ],
        area=BORDER_TO_01_AREA,
    )
    _assert_three_answers_agree_on_break(
        d_moved,
        area_ars=BORDER_TO_01_AREA.ars,
        break_slug="landtagswahl-1994",
        election_contest="single",
        series_contest="second_vote",
        expected_from_year=1990,
        expected_to_year=1994,
    )

    # 2. two -> one -> two in same state with rule (01 -> 01 -> 01): 1994 must NOT join 1990.
    d_same = _prepare(
        [
            _two_vote_el(1990, votes=(50, 50), area_key=a01),
            _single_el(1994, votes=(60, 40), area_key=a01),
            _two_vote_el(1998, votes=(55, 45), area_key=a01),
        ],
        area=STATE_01_AREA,
    )
    _assert_three_answers_agree_on_break(
        d_same,
        area_ars=a01,
        break_slug="landtagswahl-1994",
        election_contest="single",
        series_contest="second_vote",
        expected_from_year=1990,
        expected_to_year=1994,
    )

    # 3. one -> two -> one in state with rule (01): 1990->1994 joins, 1994->1998 breaks consistently.
    d_121 = _prepare(
        [
            _single_el(1990, votes=(50, 50), area_key=a01),
            _two_vote_el(1994, votes=(60, 40), area_key=a01),
            _single_el(1998, votes=(55, 45), area_key=a01),
        ],
        area=STATE_01_AREA,
    )
    _assert_three_answers_agree_on_break(
        d_121,
        area_ars=a01,
        break_slug="landtagswahl-1998",
        election_contest="single",
        series_contest="single",
        expected_from_year=1994,
        expected_to_year=1998,
    )

    # 4. one -> two -> one -> two in state with rule (01): 1994->1998 breaks on second_vote too.
    d_1212 = _prepare(
        [
            _single_el(1990, votes=(50, 50), area_key=a01),
            _two_vote_el(1994, votes=(60, 40), area_key=a01),
            _single_el(1998, votes=(55, 45), area_key=a01),
            _two_vote_el(2002, votes=(45, 55), area_key=a01),
        ],
        area=STATE_01_AREA,
    )
    _assert_three_answers_agree_on_break(
        d_1212,
        area_ars=a01,
        break_slug="landtagswahl-1998",
        election_contest="single",
        series_contest="second_vote",
        expected_from_year=1994,
        expected_to_year=1998,
    )


def test_repeated_joined_ballot_changes_emit_one_chronological_note_per_change() -> None:
    """One -> two -> one -> two in a state with a rule emits three ordered notes, never inverted years."""
    a01 = STATE_01_AREA.ars
    data = _prepare(
        [
            _single_el(1990, votes=(50, 50), area_key=a01),
            _two_vote_el(1994, votes=(60, 40), area_key=a01),
            _single_el(1998, votes=(55, 45), area_key=a01),
            _two_vote_el(2002, votes=(45, 55), area_key=a01),
        ],
        area=STATE_01_AREA,
    )

    hist = get_history(data, a01, "state")
    assert len(hist["notes"]) == 3
    n1, n2, n3 = hist["notes"]
    assert "Bis 1990" in n1["de"] and "seit 1994" in n1["de"]
    assert "Bis 1994" in n2["de"] and "ab 1998" in n2["de"]
    assert "Bis 1998" in n3["de"] and "seit 2002" in n3["de"]
    assert "Until 1990" in n1["en"] and "since 1994" in n1["en"]
    assert "Until 1994" in n2["en"] and "from 1998" in n2["en"]
    assert "Until 1998" in n3["en"] and "since 2002" in n3["en"]

    place = get_place(data, a01, "mitte")
    st_kind = next(k for k in place["kinds"] if k["kind"] == "state")
    assert st_kind["notes"] == hist["notes"]

    e90 = get_election(data, a01, "landtagswahl-1990")
    e02 = get_election(data, a01, "landtagswahl-2002")
    assert e90["notes"] == [{**n1, "kind": "reading"}]
    assert e02["notes"] == [{**n3, "kind": "reading"}]
    for slug in (
        "landtagswahl-1990",
        "landtagswahl-1994",
        "landtagswahl-1998",
        "landtagswahl-2002",
    ):
        for note in get_election(data, a01, slug).get("notes", ()):
            assert not ("Bis 1998" in note["de"] and "seit 1994" in note["de"])


def test_ballot_break_splits_the_state_line_beside_the_municipality_line() -> None:
    """The line of the state breaks where the municipality's line does, in history and place."""
    key = STATE_01_AREA.ars
    data = _prepare(
        [
            _with_state_total(_two_vote_el(1990, votes=(50, 50), area_key=key)),
            _with_state_total(_single_el(1994, votes=(60, 40), area_key=key)),
            _with_state_total(_two_vote_el(1998, votes=(55, 45), area_key=key)),
        ],
        area=STATE_01_AREA,
    )
    history = get_history(data, key, "state")
    place_kind = next(k for k in get_place(data, key, "mitte")["kinds"] if k["kind"] == "state")
    for answer in (history, place_kind):
        assert len(answer["reference_series"]) == 1
        line = next(
            s
            for s in answer["reference_series"][0]["series"]
            if s["party"]["key"] == "alp" and s["contest"] == "second_vote"
        )
        joined = {p["election"]: p["joined"] for p in line["points"]}
        assert joined["landtagswahl-1994"] is False
        assert joined["landtagswahl-1998"] is True
