"""Unit tests for ``reference_official_total`` check semantics and acceptance guards."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files import ContestKind, ElectionKind
from malenter.instance import AreaConfig, SourceHeader
from malenter.load import LoadError
from wahlen.checks import AcceptedCheck, AcceptedDifference, CheckFailureError, run_election_checks
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.db_read import read_checks_from_db, read_election_inputs_from_db
from wahlen.instance import (
    ElectionDecl,
    ElectionsInstanceConfig,
    ElectionSourceDecl,
    load_elections_instance,
)
from wahlen.load import load_election_input
from wahlen.load_source import PublisherSourceConfig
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
from wahlen.verified_sources import merge_election_references

from ..fake_wahlen_db import FakeWahlenConn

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
    built = tuple(
        ReferenceContestInput(
            contest_kind=ckind,
            contest_position=pos,
            bases=(
                ReferenceBasisInput(
                    "all",
                    1,
                    ent,
                    None,
                    vot,
                    None,
                    inv,
                    val,
                    tuple(
                        ReferenceOptionInput(i, name, name, "list", votes)
                        for i, (name, votes) in enumerate(party_votes.items(), start=1)
                    ),
                ),
            ),
        )
        for pos, (ckind, ent, vot, inv, val, party_votes) in enumerate(contests, start=1)
    )
    return ReferenceTotalInput(
        area=_COUNTRY,
        election_kind=election_kind,
        election_date=election_date,
        round=1,
        source_key=source_key,
        sha256=sha256,
        result_status="final",
        contests=built,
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


def test_fake_db_roundtrip_cross_checks_stored_district_sum_against_reference_role(
    tmp_path: Path,
) -> None:
    """Stored primary district-sum reference is cross-checked by a stored ``role='reference'`` load."""
    area = AreaConfig(ars="031590016016", name="Musterhausen", level="municipality")
    prim_sha, ref_sha = "1" * 64, "2" * 64
    prim_meta = SourceMeta(
        id="prim-ew-2009",
        publisher="Test Office",
        title="District archive 2009",
        official_url="https://example.test/ew09_wbz.zip",
        retrieved_on=date(2026, 12, 30),
        licence="DL-DE-BY-2.0",
        sha256=prim_sha,
        role="primary",
        channel="official",
    )
    ref_meta = SourceMeta(
        id="kerg-ew-2009",
        publisher="Test Office",
        title="Official final table 2009",
        official_url="https://example.test/ew_kerg.zip",
        retrieved_on=date(2026, 12, 30),
        licence="DL-DE-BY-2.0",
        sha256=ref_sha,
        role="reference",
        channel="official",
    )
    p_decl = ElectionSourceDecl(meta=prim_meta, format="federal_wbz_zip", file="ew09_wbz.zip")
    r_decl = ElectionSourceDecl(
        meta=ref_meta, format="federal_kerg_zip", file="ew_kerg.zip", member="ew2009_kerg.csv"
    )
    decl = ElectionDecl(
        slug="europawahl-2009",
        kind="european",
        election_date=date(2009, 6, 7),
        round=1,
        title=BilingualText(de="Europawahl 2009", en="European election 2009"),
        sources=(p_decl, r_decl),
    )
    cfg = ElectionsInstanceConfig(
        root=tmp_path,
        area=area,
        licence="CC-BY-4.0",
        elections=(decl,),
        places=_places(),
        parties=_registry(),
        gaps=(),
        accepted_checks=(),
    )
    pub_prim = PublisherSourceConfig(
        toml_path=tmp_path / "p.toml",
        header=SourceHeader(
            "p", "P", "Test Office", "https://example.test/p", "DL-DE-BY-2.0", None
        ),
    )
    pub_ref = PublisherSourceConfig(
        toml_path=tmp_path / "r.toml",
        header=SourceHeader(
            "r", "R", "Test Office", "https://example.test/r", "DL-DE-BY-2.0", None
        ),
    )
    summed_ref = _make_ref(
        source_key=prim_meta.id,
        filename="ew09_wbz.zip",
        election_date=date(2009, 6, 7),
        contests=(("single", 1000, 600, 10, 590, {"ALP": 350, "BVP": 240}),),
        sha256=prim_sha,
    )
    official_match = _make_ref(
        source_key=ref_meta.id,
        filename="ew_kerg.zip:ew2009_kerg.csv",
        election_date=date(2009, 6, 7),
        contests=(("single", 1000, 600, 10, 590, {"ALP": 350, "BVP": 240}),),
        sha256=ref_sha,
    )
    base = _make_election()
    p_in = ElectionInput(
        decl.slug,
        decl.kind,
        decl.election_date,
        1,
        decl.title,
        "final",
        base.contests,
        base.units,
        (),
        (),
        (prim_meta,),
        references=(summed_ref,),
    )
    r_in_match = ElectionInput(
        decl.slug,
        decl.kind,
        decl.election_date,
        1,
        decl.title,
        "final",
        (),
        (),
        (),
        (),
        (ref_meta,),
        references=(official_match,),
    )

    conn = FakeWahlenConn()
    res_p = load_election_input(
        conn,
        p_in,
        cfg=cfg,
        publisher_source=pub_prim,
        source_decl=p_decl,
        filename="ew09_wbz.zip",
        sha256=prim_sha,
        file_bytes=128,
        fetched_at="2026-12-30",
    )
    res_r = load_election_input(
        conn,
        r_in_match,
        cfg=cfg,
        publisher_source=pub_ref,
        source_decl=r_decl,
        filename="ew_kerg.zip",
        sha256=ref_sha,
        file_bytes=256,
        fetched_at="2026-12-30",
    )
    assert res_p.action == "inserted" and res_r.action == "inserted"
    with conn.cursor() as cur:
        p_chk = next(
            c
            for c in read_checks_from_db(cur, load_id=res_p.load_id)
            if c.name == "reference_official_total"
        )
        r_chk = next(
            c
            for c in read_checks_from_db(cur, load_id=res_r.load_id)
            if c.name == "reference_official_total"
        )
    assert p_chk.passed is True and p_chk.status == "passed"
    assert r_chk.passed is True and r_chk.status == "passed"

    db_inputs = read_election_inputs_from_db(
        conn,
        ars=area.ars,
        source_order={decl.slug: (prim_meta.id, ref_meta.id)},
        source_filenames={prim_meta.id: "ew09_wbz.zip", ref_meta.id: "ew_kerg.zip:ew2009_kerg.csv"},
    )
    assert len(db_inputs) == 1
    assert db_inputs[0].references[0].source_key == prim_meta.id
    assert db_inputs[0].official_reference_checks[0].source_key == ref_meta.id

    official_diff = _make_ref(
        source_key=ref_meta.id,
        filename="ew_kerg.zip:ew2009_kerg.csv",
        election_date=date(2009, 6, 7),
        contests=(("single", 1000, 600, 10, 590, {"ALP": 355, "BVP": 235}),),
        sha256="3" * 64,
    )
    r_in_diff = ElectionInput(
        decl.slug,
        decl.kind,
        decl.election_date,
        1,
        decl.title,
        "final",
        (),
        (),
        (),
        (),
        (SourceMeta(**{**ref_meta.__dict__, "sha256": "3" * 64}),),
        references=(official_diff,),
    )
    with pytest.raises(LoadError, match="reference_official_total"):
        load_election_input(
            conn,
            r_in_diff,
            cfg=cfg,
            publisher_source=pub_ref,
            source_decl=r_decl,
            filename="ew_kerg.zip",
            sha256="3" * 64,
            file_bytes=256,
            fetched_at="2026-12-30",
        )
