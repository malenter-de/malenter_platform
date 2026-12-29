"""Guard unit tests for multi-contest reference checks and contest-continuation edge cases.

Each test pins one invariant reported in review_1 Finding 2 using invented
municipalities, states and parties (``Musterland``, ``Erlenhagen``, ``ALP``/``BLP``/``CLP``).
"""

from __future__ import annotations

from datetime import date

import pytest

from election_files import ContestKind, ElectionKind
from wahlen.answers import get_election, get_history, prepare_wahlen_data
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.contest_continuations import (
    ContestContinuation,
    ContestContinuationRegistry,
    load_contest_continuations,
)
from wahlen.instance import AreaConfig
from wahlen.math_rules import reason_zero_or_not_on_ballot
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
from wahlen.parties import PartyIdentity, PartyRegistry, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    OfficialExpectedTotal,
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit

SAMPLE_AREA = AreaConfig(ars="910110001001", name="Erlenhagen", level="municipality")
SAMPLE_STATE = ReferenceAreaDef(
    level="state",
    key="910000000000",
    name=BilingualText(de="Musterland", en="Sample State"),
    prefix="91",
)
RELEASE = ReleaseMeta("test-1", "2026-01-01T00:00:00Z", "CC BY 4.0")


def _registry() -> PartyRegistry:
    return build_party_registry(
        [
            PartyIdentity("alp", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("blp", "BLP", "Beta Partei", "party", ("BLP",)),
            PartyIdentity("clp", "CLP", "Gamma Partei", "party", ("CLP",)),
            PartyIdentity("wvg", "WVG", "Wählergemeinschaft Erlenhagen", "voter_group", ("WVG",)),
        ],
        unaligned_labels=frozenset({"Wählergruppen", "Einzelbewerber"}),
    )


def _src(year: int) -> SourceMeta:
    return SourceMeta(
        id=f"src-ltw-{year}",
        title=f"Landtagswahl {year}",
        publisher="Statistisches Landesamt Musterland",
        official_url="https://example.invalid/ltw",
        retrieved_on=date(2026, 1, 1),
        licence="DL-DE->Zero-2.0",
        sha256="a" * 64,
        role="primary",
        channel="official",
    )


def test_official_totals_fails_when_only_second_vote_differs() -> None:
    """Tampering with second_vote alone while first_vote matches must fail the check."""
    reg = _registry()
    ref_in = ReferenceTotalInput(
        area=SAMPLE_STATE,
        election_kind="state",
        election_date=date(2020, 5, 10),
        round=1,
        source_key="src-ltw-2020",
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
                        300,
                        1010,
                        300,
                        10,
                        1000,
                        (
                            ReferenceOptionInput(1, "ALP", "ALP", "candidate", 600),
                            ReferenceOptionInput(2, "BLP", "BLP", "candidate", 400),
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
                        300,
                        1010,
                        300,
                        10,
                        1000,
                        (
                            ReferenceOptionInput(1, "ALP", "ALP", "list", 550),
                            ReferenceOptionInput(2, "BLP", "BLP", "list", 450),
                        ),
                    ),
                ),
            ),
        ),
        reader="state_workbook_totals 0.1.0",
        filename="ltw_2020.xlsx",
    )
    catalogue: dict[tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal] = {
        ("910000000000", "state", 2020, "first_vote"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="first_vote",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 600, "blp": 400},
        ),
        ("910000000000", "state", 2020, "second_vote"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="second_vote",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 551, "blp": 449},
        ),
    }

    fail = evaluate_reference_official_totals(
        [ref_in], party_registry=reg, official_totals=catalogue
    )
    assert fail is not None and fail.status == "failed" and fail.passed is False
    assert fail.note is not None
    assert "second_vote" in fail.note
    assert "Report_2020.pdf" in fail.note


def test_official_totals_fails_on_missing_contest_and_extra_party_in_file() -> None:
    """Missing contest in file and extra party absent from official table both fail the check."""
    reg = _registry()
    # 1. File has first_vote only, official catalogue expects both first_vote and second_vote
    ref_missing_contest = ReferenceTotalInput(
        area=SAMPLE_STATE,
        election_kind="state",
        election_date=date(2020, 5, 10),
        round=1,
        source_key="src-ltw-2020",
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
                        300,
                        1010,
                        300,
                        10,
                        1000,
                        (
                            ReferenceOptionInput(1, "ALP", "ALP", "candidate", 600),
                            ReferenceOptionInput(2, "BLP", "BLP", "candidate", 400),
                        ),
                    ),
                ),
            ),
        ),
        reader="state_workbook_totals 0.1.0",
        filename="ltw_2020.xlsx",
    )
    cat_two: dict[tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal] = {
        ("910000000000", "state", 2020, "first_vote"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="first_vote",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 600, "blp": 400},
        ),
        ("910000000000", "state", 2020, "second_vote"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="second_vote",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 550, "blp": 450},
        ),
    }
    miss_out = evaluate_reference_official_totals(
        [ref_missing_contest], party_registry=reg, official_totals=cat_two
    )
    assert miss_out is not None and miss_out.status == "failed" and miss_out.passed is False
    assert miss_out.note is not None and "missing contest 'second_vote'" in miss_out.note

    # 2. File carries an extra party (CLP) with votes that is absent from official table
    ref_extra_party = ReferenceTotalInput(
        area=SAMPLE_STATE,
        election_kind="state",
        election_date=date(2020, 5, 10),
        round=1,
        source_key="src-ltw-2020",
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
                        300,
                        1010,
                        300,
                        10,
                        1000,
                        (
                            ReferenceOptionInput(1, "ALP", "ALP", "list", 600),
                            ReferenceOptionInput(2, "BLP", "BLP", "list", 350),
                            ReferenceOptionInput(3, "CLP", "CLP", "list", 50),
                        ),
                    ),
                ),
            ),
        ),
        reader="state_workbook_totals 0.1.0",
        filename="ltw_2020.xlsx",
    )
    cat_no_clp: dict[tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal] = {
        ("910000000000", "state", 2020, "single"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="single",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 600, "blp": 350},
        ),
    }
    extra_out = evaluate_reference_official_totals(
        [ref_extra_party], party_registry=reg, official_totals=cat_no_clp
    )
    assert extra_out is not None and extra_out.status == "failed" and extra_out.passed is False
    assert extra_out.note is not None and "party clp: got 50, official None" in extra_out.note


def test_continuation_ballot_box_comparison_declared_zero_and_group_sum() -> None:
    """Continuation maps ballot_box comparisons, zero-vote declared parties and group sums."""
    reg = _registry()
    el94 = ElectionInput(
        slug="landtagswahl-1994",
        kind="state",
        election_date=date(1994, 3, 20),
        round=1,
        title=BilingualText(de="Landtagswahl 1994", en="State Election 1994"),
        result_status="final",
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "ALP", "ALP", "D1"),
                    OptionRow(2, "list", "BLP", "BLP", "D2"),
                    OptionRow(3, "list", "CLP", "CLP", "D3"),
                    OptionRow(4, "group", "Wählergruppen", "Wählergruppen", "D4"),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key=SAMPLE_AREA.ars,
                number="001",
                printed_name="Erlenhagen",
                kind="ballot_box",
                postal_mode="separate",
                source_ref="s:1",
                contests=(
                    UnitContestRow(
                        "single",
                        1,
                        TurnoutRow(
                            entitled=200,
                            entitled_with_card=40,
                            voters=100,
                            voters_with_card=0,
                            invalid=0,
                            valid=100,
                        ),
                        (VoteRow(1, 50), VoteRow(2, 40), VoteRow(3, 0), VoteRow(4, 10)),
                    ),
                ),
            ),
            UnitRow(
                area_key=SAMPLE_AREA.ars,
                number="901",
                printed_name="Briefwahl",
                kind="postal",
                postal_mode=None,
                source_ref="s:2",
                contests=(
                    UnitContestRow(
                        "single",
                        1,
                        TurnoutRow(
                            entitled=0,
                            entitled_with_card=0,
                            voters=40,
                            voters_with_card=40,
                            invalid=0,
                            valid=40,
                        ),
                        (VoteRow(1, 20), VoteRow(2, 16), VoteRow(3, 0), VoteRow(4, 4)),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_src(1994),),
    )
    el98 = ElectionInput(
        slug="landtagswahl-1998",
        kind="state",
        election_date=date(1998, 3, 22),
        round=1,
        title=BilingualText(de="Landtagswahl 1998", en="State Election 1998"),
        result_status="final",
        contests=(
            ContestRow(
                "first_vote",
                1,
                (
                    OptionRow(1, "candidate", "ALP", "ALP", "D1"),
                    OptionRow(2, "candidate", "BLP", "BLP", "D2"),
                ),
            ),
            ContestRow(
                "second_vote",
                2,
                (
                    OptionRow(1, "list", "ALP", "ALP", "F1"),
                    OptionRow(2, "list", "BLP", "BLP", "F2"),
                    OptionRow(3, "list", "CLP", "CLP", "F3"),
                    OptionRow(4, "list", "WVG", "WVG", "F4"),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key=SAMPLE_AREA.ars,
                number="001",
                printed_name="Erlenhagen",
                kind="ballot_box",
                postal_mode="separate",
                source_ref="s:1",
                contests=(
                    UnitContestRow(
                        "first_vote",
                        1,
                        TurnoutRow(
                            entitled=200,
                            entitled_with_card=40,
                            voters=100,
                            voters_with_card=0,
                            invalid=0,
                            valid=100,
                        ),
                        (VoteRow(1, 55), VoteRow(2, 45)),
                    ),
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(
                            entitled=200,
                            entitled_with_card=40,
                            voters=100,
                            voters_with_card=0,
                            invalid=0,
                            valid=100,
                        ),
                        (VoteRow(1, 60), VoteRow(2, 20), VoteRow(3, 10), VoteRow(4, 10)),
                    ),
                ),
            ),
            UnitRow(
                area_key=SAMPLE_AREA.ars,
                number="901",
                printed_name="Briefwahl",
                kind="postal",
                postal_mode=None,
                source_ref="s:2",
                contests=(
                    UnitContestRow(
                        "first_vote",
                        1,
                        TurnoutRow(
                            entitled=0,
                            entitled_with_card=0,
                            voters=40,
                            voters_with_card=40,
                            invalid=0,
                            valid=40,
                        ),
                        (VoteRow(1, 22), VoteRow(2, 18)),
                    ),
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(
                            entitled=0,
                            entitled_with_card=0,
                            voters=40,
                            voters_with_card=40,
                            invalid=0,
                            valid=40,
                        ),
                        (VoteRow(1, 24), VoteRow(2, 8), VoteRow(3, 4), VoteRow(4, 4)),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_src(1998),),
    )

    places_cfg = PlacesConfig(
        places=(
            PlaceDef(
                "erlenhagen",
                "Erlenhagen",
                (
                    PlacePeriod(
                        date(1990, 1, 1),
                        None,
                        ("001",),
                        BilingualText(de="Testbeleg", en="Test evidence"),
                        True,
                        None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )

    data = prepare_wahlen_data(
        release=RELEASE,
        area=SAMPLE_AREA,
        elections=[el94, el98],
        places_config=places_cfg,
        party_registry=reg,
        contest_continuations=load_contest_continuations(),
    )

    # 1. Ballot-box comparison across single (1994) -> second_vote (1998) (answers.py:154)
    a98 = get_election(data, SAMPLE_AREA.ars, "landtagswahl-1998")
    bb_sec = next(c for c in a98["ballot_box_result"] if c["kind"] == "second_vote")
    alp_bb = next(o for o in bb_sec["options"] if o["party_key"] == "alp")
    assert alp_bb["comparison"]["with"] == "landtagswahl-1994"
    assert alp_bb["comparison"]["points"] == 10.0  # 60.0% - 50.0%
    assert alp_bb["comparison"]["votes"] == 10
    bb_first = next(c for c in a98["ballot_box_result"] if c["kind"] == "first_vote")
    assert bb_first["options"][0]["comparison"]["with"] is None

    # 2. History series carries declared_party_keys (answers_series.py:325) and
    #    group_options (answers_series.py:328) across single -> second_vote
    hist = get_history(data, SAMPLE_AREA.ars, "state")
    clp_series = next(
        s for s in hist["series"] if s["party"]["key"] == "clp" and s["contest"] == "second_vote"
    )
    clp_98 = next(p for p in clp_series["points"] if p["election"] == "landtagswahl-1998")
    assert clp_98["comparison"]["with"] is None
    assert clp_98["comparison"]["reason"] == reason_zero_or_not_on_ballot("Erlenhagen").to_dict()

    wvg_series = next(
        s for s in hist["series"] if s["party"]["key"] == "wvg" and s["contest"] == "second_vote"
    )
    wvg_98 = next(p for p in wvg_series["points"] if p["election"] == "landtagswahl-1998")
    assert wvg_98["comparison"]["with"] is None
    assert "Wählergruppen" in wvg_98["comparison"]["reason"]["de"]


def test_continuation_only_counts_to_contest_years_after_last_from() -> None:
    """Only to_contest elections strictly after last_from_year activate a transition."""
    reg = _registry()
    cont_reg = ContestContinuationRegistry(
        by_kind={
            "state": (
                ContestContinuation(
                    election_kind="state",
                    from_contest="single",
                    to_contest="second_vote",
                    evidence="Test rule",
                ),
            )
        }
    )
    places_cfg = PlacesConfig(
        places=(
            PlaceDef(
                "erlenhagen",
                "Erlenhagen",
                (
                    PlacePeriod(
                        date(1990, 1, 1),
                        None,
                        ("001",),
                        BilingualText(de="Testbeleg", en="Test evidence"),
                        True,
                        None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )

    def _simple_el(year: int, contest_kinds: tuple[ContestKind, ...]) -> ElectionInput:
        return ElectionInput(
            slug=f"landtagswahl-{year}",
            kind="state",
            election_date=date(year, 3, 15),
            round=1,
            title=BilingualText(de=f"Landtagswahl {year}", en=f"State Election {year}"),
            result_status="final",
            contests=tuple(
                ContestRow(ck, idx + 1, (OptionRow(1, "list", "ALP", "ALP", "D1"),))
                for idx, ck in enumerate(contest_kinds)
            ),
            units=(
                UnitRow(
                    area_key=SAMPLE_AREA.ars,
                    number="001",
                    printed_name="Erlenhagen",
                    kind="ballot_box",
                    postal_mode="included",
                    source_ref="s:1",
                    contests=tuple(
                        UnitContestRow(
                            ck,
                            idx + 1,
                            TurnoutRow(
                                entitled=100,
                                entitled_with_card=10,
                                voters=50,
                                voters_with_card=10,
                                invalid=0,
                                valid=50,
                            ),
                            (VoteRow(1, 50),),
                        )
                        for idx, ck in enumerate(contest_kinds)
                    ),
                ),
            ),
            printed_totals=(),
            notes=(),
            sources=(_src(year),),
        )

    # 1990 has second_vote BEFORE 1994 single -> no to_contest AFTER 1994 -> inactive
    data_inactive = prepare_wahlen_data(
        release=RELEASE,
        area=SAMPLE_AREA,
        elections=[_simple_el(1990, ("first_vote", "second_vote")), _simple_el(1994, ("single",))],
        places_config=places_cfg,
        party_registry=reg,
        contest_continuations=cont_reg,
    )
    assert "state" not in data_inactive.active_continuations

    # Adding 1998 second_vote AFTER 1994 single -> first_to_year must be 1998, NOT 1990
    data_active = prepare_wahlen_data(
        release=RELEASE,
        area=SAMPLE_AREA,
        elections=[
            _simple_el(1990, ("first_vote", "second_vote")),
            _simple_el(1994, ("single",)),
            _simple_el(1998, ("first_vote", "second_vote")),
        ],
        places_config=places_cfg,
        party_registry=reg,
        contest_continuations=cont_reg,
    )
    tr = data_active.active_continuations["state"]
    assert (tr.last_from_year, tr.first_to_year) == (1994, 1998)
