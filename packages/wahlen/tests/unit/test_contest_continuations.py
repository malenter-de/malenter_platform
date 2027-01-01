"""Unit tests for single-vote to two-vote contest continuations (Requirement 11).

Uses invented state elections (1990, 1994 single-vote; 1998, 2002 two-vote)
with invented municipality ``910110001001`` and state ``Musterland``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
from wahlen.contest_continuations import (
    ContestContinuation,
    ContestContinuationRegistry,
    load_contest_continuations,
)
from wahlen.instance import AreaConfig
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

SAMPLE_AREA = AreaConfig(ars="910110001001", name="Neuburg", level="municipality")
SAMPLE_STATE = ReferenceAreaDef(
    level="state",
    key="910000000000",
    name=BilingualText(de="Musterland", en="Sample State"),
    prefix="91",
)
SAMPLE_COUNTRY = ReferenceAreaDef(
    level="country",
    key="000000000000",
    name=BilingualText(de="Testbund", en="Sample Country"),
)


def _reg():
    return build_party_registry(
        [
            PartyIdentity("alp", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("blp", "BLP", "Beta Partei", "party", ("BLP",)),
            PartyIdentity("clp", "CLP", "Gamma Partei", "party", ("CLP",)),
            PartyIdentity("dlp", "DLP", "Delta Partei", "party", ("DLP",)),
        ]
    )


def _ref_reg() -> ReferenceRegistry:
    return ReferenceRegistry(
        country=SAMPLE_COUNTRY,
        states_by_prefix={"91": SAMPLE_STATE},
        rules_by_kind={"state": ElectionKindReferenceRule(level="state")},
    )


def _places_cfg() -> PlacesConfig:
    ev = BilingualText(de="Test", en="Test")
    return PlacesConfig(
        places=(
            PlaceDef(
                "nord", "Norddorf", (PlacePeriod(date(1985, 1, 1), None, ("001",), ev, True, None),)
            ),
            PlaceDef(
                "sued", "Süddorf", (PlacePeriod(date(1985, 1, 1), None, ("002",), ev, True, None),)
            ),
        ),
        unresolved=(),
    )


def _src(year: int) -> SourceMeta:
    return SourceMeta(
        id=f"src-ltw-{year}",
        title=f"LTW {year}",
        publisher="Landesamt",
        official_url=f"https://example.invalid/ltw-{year}",
        retrieved_on=date(2026, 1, 1),
        licence="CC BY 4.0",
        sha256="a" * 64,
        role="primary",
        channel="official",
    )


def _single_el(
    year: int,
    *,
    n_votes: tuple[int, int, int],
    s_votes: tuple[int, int, int],
    ref_votes: tuple[int, int, int],
) -> ElectionInput:
    opts = (
        OptionRow(1, "list", "ALP", "ALP", "D1"),
        OptionRow(2, "list", "BLP", "BLP", "D2"),
        OptionRow(3, "list", "DLP", "DLP", "D3"),
    )
    contest = ContestRow("single", 1, opts)
    units = (
        UnitRow(
            area_key=SAMPLE_AREA.ars,
            number="001",
            printed_name="Norddorf",
            kind="ballot_box",
            postal_mode="included",
            source_ref="s:1",
            contests=(
                UnitContestRow(
                    "single",
                    1,
                    TurnoutRow(entitled=200, voters=sum(n_votes), invalid=0, valid=sum(n_votes)),
                    tuple(VoteRow(i + 1, v) for i, v in enumerate(n_votes)),
                ),
            ),
        ),
        UnitRow(
            area_key=SAMPLE_AREA.ars,
            number="002",
            printed_name="Süddorf",
            kind="ballot_box",
            postal_mode="included",
            source_ref="s:2",
            contests=(
                UnitContestRow(
                    "single",
                    1,
                    TurnoutRow(entitled=200, voters=sum(s_votes), invalid=0, valid=sum(s_votes)),
                    tuple(VoteRow(i + 1, v) for i, v in enumerate(s_votes)),
                ),
            ),
        ),
    )
    ref = ReferenceTotalInput(
        area=SAMPLE_STATE,
        election_kind="state",
        election_date=date(year, 3, 20),
        round=1,
        source_key=f"src-ltw-{year}",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                "single",
                1,
                (
                    ReferenceBasisInput(
                        "all",
                        4,
                        2000,
                        200,
                        sum(ref_votes),
                        200,
                        0,
                        sum(ref_votes),
                        (
                            ReferenceOptionInput(1, "ALP", "ALP", "list", ref_votes[0]),
                            ReferenceOptionInput(2, "BLP", "BLP", "list", ref_votes[1]),
                            ReferenceOptionInput(3, "DLP", "DLP", "list", ref_votes[2]),
                        ),
                    ),
                ),
            ),
        ),
    )
    return ElectionInput(
        slug=f"landtagswahl-{year}",
        kind="state",
        election_date=date(year, 3, 20),
        round=1,
        title=BilingualText(de=f"Landtagswahl {year}", en=f"State Election {year}"),
        result_status="final",
        contests=(contest,),
        units=units,
        printed_totals=(),
        notes=(),
        sources=(_src(year),),
        references=(ref,),
    )


def _two_vote_el(
    year: int,
    *,
    n_sec: tuple[int, int, int],
    s_sec: tuple[int, int, int],
    ref_sec: tuple[int, int, int],
) -> ElectionInput:
    f_opts = (
        OptionRow(1, "candidate", "ALP", "ALP", "D1"),
        OptionRow(2, "candidate", "BLP", "BLP", "D2"),
        OptionRow(3, "candidate", "CLP", "CLP", "D3"),
    )
    s_opts = (
        OptionRow(1, "list", "ALP", "ALP", "F1"),
        OptionRow(2, "list", "BLP", "BLP", "F2"),
        OptionRow(3, "list", "CLP", "CLP", "F3"),
    )
    units = (
        UnitRow(
            area_key=SAMPLE_AREA.ars,
            number="001",
            printed_name="Norddorf",
            kind="ballot_box",
            postal_mode="included",
            source_ref="s:1",
            contests=(
                UnitContestRow(
                    "first_vote",
                    1,
                    TurnoutRow(entitled=200, voters=sum(n_sec), invalid=0, valid=sum(n_sec)),
                    tuple(VoteRow(i + 1, v) for i, v in enumerate(n_sec)),
                ),
                UnitContestRow(
                    "second_vote",
                    2,
                    TurnoutRow(entitled=200, voters=sum(n_sec), invalid=0, valid=sum(n_sec)),
                    tuple(VoteRow(i + 1, v) for i, v in enumerate(n_sec)),
                ),
            ),
        ),
        UnitRow(
            area_key=SAMPLE_AREA.ars,
            number="002",
            printed_name="Süddorf",
            kind="ballot_box",
            postal_mode="included",
            source_ref="s:2",
            contests=(
                UnitContestRow(
                    "first_vote",
                    1,
                    TurnoutRow(entitled=200, voters=sum(s_sec), invalid=0, valid=sum(s_sec)),
                    tuple(VoteRow(i + 1, v) for i, v in enumerate(s_sec)),
                ),
                UnitContestRow(
                    "second_vote",
                    2,
                    TurnoutRow(entitled=200, voters=sum(s_sec), invalid=0, valid=sum(s_sec)),
                    tuple(VoteRow(i + 1, v) for i, v in enumerate(s_sec)),
                ),
            ),
        ),
    )
    ref = ReferenceTotalInput(
        area=SAMPLE_STATE,
        election_kind="state",
        election_date=date(year, 3, 20),
        round=1,
        source_key=f"src-ltw-{year}",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                "first_vote",
                1,
                (
                    ReferenceBasisInput(
                        "all",
                        4,
                        2000,
                        200,
                        sum(ref_sec),
                        200,
                        0,
                        sum(ref_sec),
                        (
                            ReferenceOptionInput(1, "ALP", "ALP", "candidate", ref_sec[0]),
                            ReferenceOptionInput(2, "BLP", "BLP", "candidate", ref_sec[1]),
                            ReferenceOptionInput(3, "CLP", "CLP", "candidate", ref_sec[2]),
                        ),
                    ),
                ),
            ),
            ReferenceContestInput(
                "second_vote",
                2,
                (
                    ReferenceBasisInput(
                        "all",
                        4,
                        2000,
                        200,
                        sum(ref_sec),
                        200,
                        0,
                        sum(ref_sec),
                        (
                            ReferenceOptionInput(1, "ALP", "ALP", "list", ref_sec[0]),
                            ReferenceOptionInput(2, "BLP", "BLP", "list", ref_sec[1]),
                            ReferenceOptionInput(3, "CLP", "CLP", "list", ref_sec[2]),
                        ),
                    ),
                ),
            ),
        ),
    )
    return ElectionInput(
        slug=f"landtagswahl-{year}",
        kind="state",
        election_date=date(year, 3, 20),
        round=1,
        title=BilingualText(de=f"Landtagswahl {year}", en=f"State Election {year}"),
        result_status="final",
        contests=(ContestRow("first_vote", 1, f_opts), ContestRow("second_vote", 2, s_opts)),
        units=units,
        printed_totals=(),
        notes=(),
        sources=(_src(year),),
        references=(ref,),
    )


def test_single_vote_continues_into_second_vote_across_answers_history_places_and_refs() -> None:
    """Single-vote elections merge into the second_vote series with dynamic years and comparisons."""
    elections = [
        _single_el(1990, n_votes=(50, 40, 10), s_votes=(40, 50, 10), ref_votes=(450, 450, 100)),
        _single_el(1994, n_votes=(60, 30, 10), s_votes=(50, 40, 10), ref_votes=(500, 400, 100)),
        _two_vote_el(1998, n_sec=(45, 45, 10), s_sec=(35, 55, 10), ref_sec=(400, 500, 100)),
        _two_vote_el(2002, n_sec=(50, 40, 10), s_sec=(40, 50, 10), ref_sec=(450, 450, 100)),
    ]
    cont_reg = ContestContinuationRegistry(
        by_kind={
            "state": (
                ContestContinuation(
                    election_kind="state",
                    from_contest="single",
                    to_contest="second_vote",
                    evidence="Sample state continuation rule",
                    states=("91",),
                ),
            )
        }
    )
    data = prepare_wahlen_data(
        release=ReleaseMeta("test-1", datetime(2026, 1, 1, tzinfo=UTC), "CC BY 4.0"),
        area=SAMPLE_AREA,
        elections=elections,
        places_config=_places_cfg(),
        party_registry=_reg(),
        reference_registry=_ref_reg(),
        official_totals={},
        contest_continuations=cont_reg,
    )

    # Dynamic years in single-vote reader notes (1990 and 1994) AND on the transition
    # election (1998, whose second_vote compares against 1994's single vote), not on 2002.
    want_de = "Bis 1994 hatte man eine Stimme, seit 1998 zwei. Verglichen wird mit der Zweitstimme."
    want_en = "Until 1994 voters had one vote, since 1998 two. Comparisons are made against the second vote."
    want_note = {"de": want_de, "en": want_en}
    a90 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-1990")
    a94 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-1994")
    a98 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-1998")
    a02 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-2002")
    assert a90["result"][0]["kind"] == "single"
    assert a94["result"][0]["kind"] == "single"
    assert {**want_note, "kind": "reading"} in a90["notes"]
    assert {**want_note, "kind": "reading"} in a94["notes"]
    assert {**want_note, "kind": "reading"} in a98["notes"]
    assert "notes" not in a02

    # 1998 second_vote compares against 1994 single (municipality AND places), including gone + findings
    sec98 = next(c for c in a98["result"] if c["kind"] == "second_vote")
    alp98 = next(o for o in sec98["options"] if o["party_key"] == "alp")
    blp98 = next(o for o in sec98["options"] if o["party_key"] == "blp")
    assert alp98["comparison"]["with"] == "landtagswahl-1994"
    assert alp98["comparison"]["votes"] == -30  # 80 - 110
    assert alp98["comparison"]["points"] == -15.0  # 40.0% - 55.0%
    assert blp98["comparison"]["points"] == 15.0  # 50.0% - 35.0%
    assert [g["party_key"] for g in sec98["findings"]["gone"]] == ["dlp"]
    assert sec98["findings"]["largest_gain"][0]["option"]["party_key"] == "blp"
    assert sec98["findings"]["largest_loss"][0]["option"]["party_key"] == "alp"

    # 1998 first_vote stays uncompared (no first_vote in 1994)
    first98 = next(c for c in a98["result"] if c["kind"] == "first_vote")
    assert first98["options"][0]["comparison"]["with"] is None
    assert first98["options"][0]["comparison"]["reason"] == REASON_MISSING_CONTEST.to_dict()

    # Places compare 1998 second_vote against 1994 single too
    nord98 = next(p for p in a98["places"] if p["slug"] == "nord")
    nord_sec98 = next(c for c in nord98["contests"] if c["kind"] == "second_vote")
    nord_alp98 = next(o for o in nord_sec98["options"] if o["party_key"] == "alp")
    assert nord_alp98["comparison"]["with"] == "landtagswahl-1994"
    assert nord_alp98["comparison"]["points"] == -15.0  # 45% - 60%

    # History has ONE second_vote series (1990..2002, no 'single' tab), carries the
    # continuation note, and marks single-vote points with source_contest='single'.
    hist = get_history(data, SAMPLE_AREA.ars, "state")
    assert want_note in hist["notes"]
    assert {s["contest"] for s in hist["series"]} == {"second_vote", "first_vote"}
    alp_sec = next(
        s for s in hist["series"] if s["party"]["key"] == "alp" and s["contest"] == "second_vote"
    )
    assert [p["election"] for p in alp_sec["points"]] == [
        "landtagswahl-1990",
        "landtagswahl-1994",
        "landtagswahl-1998",
        "landtagswahl-2002",
    ]
    assert [p.get("source_contest") for p in alp_sec["points"]] == ["single", "single", None, None]
    pt98 = next(p for p in alp_sec["points"] if p["election"] == "landtagswahl-1998")
    assert pt98["joined"] is True
    assert pt98["comparison"]["with"] == "landtagswahl-1994"
    assert pt98["comparison"]["points"] == -15.0

    alp_first = next(
        s for s in hist["series"] if s["party"]["key"] == "alp" and s["contest"] == "first_vote"
    )
    assert [p["election"] for p in alp_first["points"]] == [
        "landtagswahl-1998",
        "landtagswahl-2002",
    ]
    assert [p.get("source_contest") for p in alp_first["points"]] == [None, None]

    # Reference series also spans 1990..2002 as one joined second_vote line with source_contest
    ref_sec = next(
        s
        for s in hist["reference_series"][0]["series"]
        if s["party"]["key"] == "alp" and s["contest"] == "second_vote"
    )
    assert [p["election"] for p in ref_sec["points"]] == [
        "landtagswahl-1990",
        "landtagswahl-1994",
        "landtagswahl-1998",
        "landtagswahl-2002",
    ]
    assert [p.get("source_contest") for p in ref_sec["points"]] == ["single", "single", None, None]
    assert next(p for p in ref_sec["points"] if p["election"] == "landtagswahl-1998")["joined"]

    # Place series, municipality_series and reference_series all unify single -> second_vote,
    # carry the continuation note on the state kind entry, and mark source_contest='single'.
    nord_place = get_place(data, SAMPLE_AREA.ars, "nord")
    st_kind = next(k for k in nord_place["kinds"] if k["kind"] == "state")
    assert want_note in st_kind["notes"]
    assert {s["contest"] for s in st_kind["series"]} == {"second_vote", "first_vote"}
    assert {s["contest"] for s in st_kind["municipality_series"]} == {"second_vote", "first_vote"}
    assert {s["contest"] for s in st_kind["reference_series"][0]["series"]} == {
        "second_vote",
        "first_vote",
    }
    nord_ref_alp = next(
        s
        for s in st_kind["reference_series"][0]["series"]
        if s["party"]["key"] == "alp" and s["contest"] == "second_vote"
    )
    assert [p["election"] for p in nord_ref_alp["points"]] == [
        "landtagswahl-1990",
        "landtagswahl-1994",
        "landtagswahl-1998",
        "landtagswahl-2002",
    ]
    assert [p.get("source_contest") for p in nord_ref_alp["points"]] == [
        "single",
        "single",
        None,
        None,
    ]


def test_empty_continuation_registry_leaves_single_vote_separate() -> None:
    """Without a declared continuation, single and second_vote stay separate series."""
    elections = [
        _single_el(1994, n_votes=(60, 30, 10), s_votes=(50, 40, 10), ref_votes=(500, 400, 100)),
        _two_vote_el(1998, n_sec=(45, 45, 10), s_sec=(35, 55, 10), ref_sec=(400, 500, 100)),
    ]
    data = prepare_wahlen_data(
        release=ReleaseMeta("test-1", datetime(2026, 1, 1, tzinfo=UTC), "CC BY 4.0"),
        area=SAMPLE_AREA,
        elections=elections,
        places_config=_places_cfg(),
        party_registry=_reg(),
        reference_registry=_ref_reg(),
        official_totals={},
        contest_continuations=ContestContinuationRegistry(by_kind={}),
    )
    a94 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-1994")
    a98 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-1998")
    hist = get_history(data, SAMPLE_AREA.ars, "state")
    assert {s["contest"] for s in hist["series"]} == {"single", "second_vote", "first_vote"}
    assert "notes" in hist and len(hist["notes"]) == 1
    assert {**hist["notes"][0], "kind": "reading"} in a94["notes"]
    assert {**hist["notes"][0], "kind": "reading"} in a98["notes"]

    # Shipped registry declares state: single -> second_vote scoped to Schleswig-Holstein ("01")
    shipped = load_contest_continuations()
    rule = shipped.by_kind["state"][0]
    assert len(shipped.by_kind["state"]) == 1
    assert (rule.election_kind, rule.from_contest, rule.to_contest, rule.states) == (
        "state",
        "single",
        "second_vote",
        ("01",),
    )
    assert "B VII 2 - 5/05 S" in rule.evidence
