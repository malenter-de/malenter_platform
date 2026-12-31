"""Unit tests for ``reference_official_total`` check semantics and acceptance guards."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files import ContestKind, ElectionKind
from wahlen._freeze_refs import merge_election_references
from wahlen.checks import AcceptedCheck, AcceptedDifference, CheckFailureError, run_election_checks
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.instance import load_elections_instance
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyIdentity, PartyRegistry, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit

_COUNTRY = ReferenceAreaDef(
    level="country",
    key="000000000000",
    name=BilingualText(de="Deutschland", en="Germany"),
)


def _registry() -> PartyRegistry:
    return build_party_registry(
        [
            PartyIdentity("alp", "ALP", "Alpha Party", "party", ("ALP",)),
            PartyIdentity("bvp", "BVP", "Beta Party", "party", ("BVP",)),
        ]
    )


def _places() -> PlacesConfig:
    return PlacesConfig(
        places=(
            PlaceDef(
                slug="zentrum",
                name="Zentrum",
                periods=(
                    PlacePeriod(
                        from_date=date(1970, 1, 1),
                        to_date=None,
                        numbers=("001",),
                        evidence=BilingualText(de="Test", en="Test"),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )


def _make_ref(
    *,
    source_key: str,
    filename: str,
    contests: tuple[tuple[ContestKind, int, int, int, int, dict[str, int]], ...],
    election_date: date = date(1994, 6, 12),
    election_kind: ElectionKind = "european",
    sha256: str = "a" * 64,
) -> ReferenceTotalInput:
    built: list[ReferenceContestInput] = []
    for pos, (ckind, ent, vot, inv, val, party_votes) in enumerate(contests, start=1):
        opts = tuple(
            ReferenceOptionInput(
                option_position=i,
                printed_name=name,
                printed_short=name,
                option_kind="list",
                votes=votes,
            )
            for i, (name, votes) in enumerate(party_votes.items(), start=1)
        )
        built.append(
            ReferenceContestInput(
                contest_kind=ckind,
                contest_position=pos,
                bases=(
                    ReferenceBasisInput(
                        basis="all",
                        districts=1,
                        entitled=ent,
                        entitled_with_card=None,
                        voters=vot,
                        voters_with_card=None,
                        invalid=inv,
                        valid=val,
                        options=opts,
                    ),
                ),
            )
        )
    return ReferenceTotalInput(
        area=_COUNTRY,
        election_kind=election_kind,
        election_date=election_date,
        round=1,
        source_key=source_key,
        sha256=sha256,
        result_status="final",
        contests=tuple(built),
        filename=filename,
    )


def _make_election(
    *,
    references: tuple[ReferenceTotalInput, ...] = (),
    official_reference_checks: tuple[ReferenceTotalInput, ...] = (),
    reference_error: str | None = None,
    election_date: date = date(1994, 6, 12),
    election_kind: ElectionKind = "european",
    slug: str = "europawahl-1994",
    extra_sources: tuple[SourceMeta, ...] = (),
) -> ElectionInput:
    return ElectionInput(
        slug=slug,
        kind=election_kind,
        election_date=election_date,
        round=1,
        title=BilingualText(de="Testwahl", en="Test election"),
        result_status="final",
        contests=(
            ContestRow(
                kind="single",
                position=1,
                options=(
                    OptionRow(
                        position=1,
                        kind="list",
                        printed_name="ALP",
                        printed_short="ALP",
                        source_column="ALP",
                    ),
                    OptionRow(
                        position=2,
                        kind="list",
                        printed_name="BVP",
                        printed_short="BVP",
                        source_column="BVP",
                    ),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key="031590016016",
                kind="ballot_box",
                number="001",
                printed_name="Zentrum",
                postal_mode="included",
                source_ref="row 1",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(entitled=100, voters=80, invalid=0, valid=80),
                        votes=(
                            VoteRow(option_position=1, votes=50),
                            VoteRow(option_position=2, votes=30),
                        ),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(
            SourceMeta(
                id="prim-1994",
                publisher="Test Office",
                title="Test Primary",
                official_url="https://example.test/prim.csv",
                retrieved_on=date(2026, 12, 30),
                licence="DL-DE-BY-2.0",
                sha256="b" * 64,
                role="primary",
                channel="official",
            ),
            *extra_sources,
        ),
        references=references,
        official_reference_checks=official_reference_checks,
        reference_error=reference_error,
    )


def test_official_reference_source_does_not_deny_official_total() -> None:
    """When a ``role='reference'`` table supplies the reference itself, no denial check is emitted."""
    official_ref = _make_ref(
        source_key="kerg-ew-1994",
        filename="ew_kerg.zip:ew1994_kerg.csv",
        contests=(("single", 1000, 600, 10, 590, {"ALP": 350, "BVP": 240}),),
    )
    refs, official_checks, err = merge_election_references((), None, [((official_ref,), None)])
    assert err is None
    assert official_checks == ()
    election = _make_election(references=refs, official_reference_checks=official_checks)

    checks = run_election_checks(
        election,
        places_config=_places(),
        party_registry=_registry(),
        official_totals={},
    )
    ref_chk: Any = next((c for c in checks if c.name == "reference_official_total"), None)
    assert ref_chk is None


def test_uncompared_official_contest_reports_partial_and_names_contest() -> None:
    """When the official table has a contest absent from the summed reference, report ``partial``."""
    summed = _make_ref(
        source_key="wbz-btw-1987",
        filename="btw87_wbz.zip",
        election_kind="federal",
        election_date=date(1987, 1, 25),
        contests=(("second_vote", 1000, 800, 10, 790, {"ALP": 450, "BVP": 340}),),
    )
    official = _make_ref(
        source_key="kerg-btw-1987",
        filename="btw_kerg.zip:btw1987_kerg.csv",
        election_kind="federal",
        election_date=date(1987, 1, 25),
        contests=(
            ("first_vote", 1000, 800, 12, 788, {"ALP": 440, "BVP": 348}),
            ("second_vote", 1000, 800, 10, 790, {"ALP": 450, "BVP": 340}),
        ),
    )

    outcome = evaluate_reference_official_totals(
        (summed,),
        party_registry=_registry(),
        official_totals={},
        official_references=(official,),
    )
    assert outcome is not None
    assert outcome.passed is True
    assert outcome.status == "partial"
    assert outcome.note is not None and "first_vote" in outcome.note
    assert outcome.reason is not None
    assert "Erststimmen" in outcome.reason.de
    assert "first vote" in outcome.reason.en

    # When the shared contest also differs, the uncompared official contest is still named.
    official_diff = _make_ref(
        source_key="kerg-btw-1987",
        filename="btw_kerg.zip:btw1987_kerg.csv",
        election_kind="federal",
        election_date=date(1987, 1, 25),
        contests=(
            ("first_vote", 1000, 800, 12, 788, {"ALP": 440, "BVP": 348}),
            ("second_vote", 1000, 800, 10, 790, {"ALP": 455, "BVP": 335}),
        ),
    )
    failed = evaluate_reference_official_totals(
        (summed,),
        party_registry=_registry(),
        official_totals={},
        official_references=(official_diff,),
    )
    assert failed is not None
    assert failed.passed is False
    assert failed.status == "failed"
    assert failed.note is not None and "first_vote" in failed.note
    assert failed.reason is not None
    assert "Erststimmen" in failed.reason.de
    assert "first vote" in failed.reason.en


def test_declared_reference_acceptance_refuses_unreadable_file_and_undeclared_diffs() -> None:
    """A ``reference_official_total`` acceptance with declared differences rejects read errors and extra diffs."""
    summed = _make_ref(
        source_key="wbz-btw-1987",
        filename="btw87_wbz.zip",
        election_kind="federal",
        election_date=date(1987, 1, 25),
        contests=(("second_vote", 1000, 800, 10, 790, {"ALP": 455, "BVP": 335}),),
    )
    official_exact = _make_ref(
        source_key="kerg-btw-1987",
        filename="btw_kerg.zip:btw1987_kerg.csv",
        election_kind="federal",
        election_date=date(1987, 1, 25),
        contests=(("second_vote", 1000, 800, 10, 790, {"ALP": 450, "BVP": 340}),),
    )
    accepted = (
        AcceptedCheck(
            election="bundestagswahl-1987",
            check="reference_official_total",
            reason=BilingualText(de="Bekannt.", en="Known."),
            differences=(
                AcceptedDifference(
                    unit="000000000000",
                    contest="second_vote",
                    field="alp",
                    primary=455,
                    second=450,
                    source="kerg-btw-1987",
                ),
                AcceptedDifference(
                    unit="000000000000",
                    contest="second_vote",
                    field="bvp",
                    primary=335,
                    second=340,
                    source="kerg-btw-1987",
                ),
            ),
        ),
    )

    # Exact declared differences pass acceptance while keeping passed=False.
    ok_election = _make_election(
        slug="bundestagswahl-1987",
        election_kind="federal",
        election_date=date(1987, 1, 25),
        references=(summed,),
        official_reference_checks=(official_exact,),
    )
    checks = run_election_checks(
        ok_election,
        places_config=_places(),
        party_registry=_registry(),
        accepted_checks=accepted,
        official_totals={},
    )
    ref_chk = next(c for c in checks if c.name == "reference_official_total")
    assert ref_chk.passed is False and ref_chk.status == "failed"

    # Unreadable reference file MUST NOT be covered by a figure-diff acceptance.
    unreadable = _make_election(
        slug="bundestagswahl-1987",
        election_kind="federal",
        election_date=date(1987, 1, 25),
        references=(summed,),
        reference_error="row 999 not found",
    )
    with pytest.raises(CheckFailureError, match="row 999 not found"):
        run_election_checks(
            unreadable,
            places_config=_places(),
            party_registry=_registry(),
            accepted_checks=accepted,
            official_totals={},
        )

    # An altered or extra figure diff MUST NOT be covered by the declared acceptance.
    official_shifted = _make_ref(
        source_key="kerg-btw-1987",
        filename="btw_kerg.zip:btw1987_kerg.csv",
        election_kind="federal",
        election_date=date(1987, 1, 25),
        contests=(("second_vote", 1000, 800, 10, 790, {"ALP": 449, "BVP": 341}),),
    )
    shifted = _make_election(
        slug="bundestagswahl-1987",
        election_kind="federal",
        election_date=date(1987, 1, 25),
        references=(summed,),
        official_reference_checks=(official_shifted,),
    )
    with pytest.raises(CheckFailureError, match="reference_official_total"):
        run_election_checks(
            shifted,
            places_config=_places(),
            party_registry=_registry(),
            accepted_checks=accepted,
            official_totals={},
        )


def test_malente_reference_official_total_acceptances_declare_explicit_differences() -> None:
    """Every ``reference_official_total`` acceptance in ``instances/malente`` names its diffs."""
    repo_root = Path(__file__).resolve().parents[4]
    cfg = load_elections_instance(repo_root / "instances" / "malente")
    ref_acceptances = [a for a in cfg.accepted_checks if a.check == "reference_official_total"]
    assert ref_acceptances
    for acc in ref_acceptances:
        assert acc.differences, (
            f"{acc.election}: reference_official_total acceptance must declare explicit differences"
        )
