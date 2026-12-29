"""Unit tests for ``reference_series`` break reasons, gaps, unresolved dates and area-basis refusals."""

from __future__ import annotations

from datetime import date

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_history, get_place, prepare_wahlen_data
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.math_rules import REASON_MISSING_ELECTION_BETWEEN, reason_zero_or_not_on_ballot
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    GapDef,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig, UnresolvedElection
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)
from wahlen.references_compare import build_reference_series, prepare_reference

pytestmark = pytest.mark.unit


def _make_registry():
    return build_party_registry(
        [
            PartyIdentity("partei-a", "A", "Partei A", "party", ("A",)),
            PartyIdentity("partei-b", "B", "Partei B", "party", ("B",)),
            PartyIdentity("partei-c", "C", "Partei C", "party", ("C",)),
        ]
    )


def _make_ref(el_date: date, *, c_votes: int = 20) -> ReferenceTotalInput:
    area = ReferenceAreaDef(
        level="country",
        key="900000000000",
        name=BilingualText(de="Testland", en="Testland"),
    )
    opts = (
        ReferenceOptionInput(1, "Partei A", "A", "list", 100),
        ReferenceOptionInput(2, "Partei B", "B", "list", 80),
        ReferenceOptionInput(3, "Partei C", "C", "list", c_votes),
    )
    valid = 180 + c_votes
    basis_all = ReferenceBasisInput(
        basis="all",
        districts=4,
        entitled=300,
        entitled_with_card=50,
        voters=valid + 10,
        voters_with_card=60,
        invalid=10,
        valid=valid,
        options=opts,
    )
    basis_bb = ReferenceBasisInput(
        basis="ballot_box",
        districts=2,
        entitled=300,
        entitled_with_card=50,
        voters=valid - 20,
        voters_with_card=10,
        invalid=10,
        valid=valid - 30,
        options=(
            ReferenceOptionInput(1, "Partei A", "A", "list", 80),
            ReferenceOptionInput(2, "Partei B", "B", "list", 70),
            ReferenceOptionInput(3, "Partei C", "C", "list", c_votes),
        ),
    )
    return ReferenceTotalInput(
        area=area,
        election_kind="federal",
        election_date=el_date,
        round=1,
        source_key=f"ref-{el_date.year}",
        sha256=f"{el_date.year:064d}",
        result_status="final",
        contests=(ReferenceContestInput("second_vote", 2, (basis_all, basis_bb)),),
    )


def _make_election(
    slug: str,
    el_date: date,
    *,
    local_c_votes: int,
    ref_c_votes: int = 20,
) -> ElectionInput:
    valid_bb = 60 + local_c_votes
    return ElectionInput(
        slug=slug,
        kind="federal",
        election_date=el_date,
        round=1,
        title=BilingualText(de=f"Test {el_date.year}", en=f"Test {el_date.year}"),
        result_status="final",
        contests=(
            ContestRow(
                "second_vote",
                2,
                (
                    OptionRow(1, "list", "Partei A", "A", "A"),
                    OptionRow(2, "list", "Partei B", "B", "B"),
                    OptionRow(3, "list", "Partei C", "C", "C"),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key="910010001001",
                number="001",
                printed_name=None,
                kind="ballot_box",
                postal_mode="separate",
                source_ref=f"{slug}:line 2",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(entitled=100, voters=valid_bb, invalid=0, valid=valid_bb),
                        (VoteRow(1, 40), VoteRow(2, 20), VoteRow(3, local_c_votes)),
                    ),
                ),
            ),
            UnitRow(
                area_key="910010001001",
                number="901",
                printed_name=None,
                kind="postal",
                postal_mode="separate",
                source_ref=f"{slug}:line 3",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(entitled=0, voters=40, invalid=0, valid=40),
                        (VoteRow(1, 20), VoteRow(2, 20), VoteRow(3, 0)),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(
            SourceMeta(
                id=f"src-{el_date.year}",
                publisher="Test",
                title="Test",
                official_url=f"https://example.invalid/{slug}",
                sha256=f"{el_date.year:064d}",
                retrieved_on=date(2026, 1, 1),
                licence="CC-BY-4.0",
                channel="official",
                role="primary",
            ),
        ),
        references=(_make_ref(el_date, c_votes=ref_c_votes),),
    )


def _places_cfg(*, unresolved: tuple[UnresolvedElection, ...] = ()) -> PlacesConfig:
    return PlacesConfig(
        places=(
            PlaceDef(
                slug="ort",
                name="Ort",
                periods=(
                    PlacePeriod(
                        from_date=date(2020, 1, 1),
                        to_date=None,
                        numbers=("001",),
                        evidence=BilingualText(de="Bezirk 001.", en="District 001."),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=unresolved,
    )


def test_reference_series_takes_own_series_break_reason_when_reference_has_votes_between() -> None:
    """When the reference has votes in the middle election, reference_series never claims it is missing."""
    reg = _make_registry()
    elections = (
        _make_election("test-2021", date(2021, 9, 26), local_c_votes=5, ref_c_votes=20),
        _make_election("test-2025", date(2025, 2, 23), local_c_votes=0, ref_c_votes=25),
        _make_election("test-2029", date(2029, 9, 23), local_c_votes=6, ref_c_votes=30),
    )
    data = prepare_wahlen_data(
        release=ReleaseMeta("2026-01-01.1", "2026-01-01T00:00:00Z", "CC-BY-4.0"),
        area=AreaConfig(ars="910010001001", name="Testdorf", level="municipality"),
        elections=elections,
        places_config=_places_cfg(),
        party_registry=reg,
        official_totals={},
    )
    expected_own_reason = reason_zero_or_not_on_ballot("Testdorf").to_dict()

    hist = get_history(data, "910010001001", "federal")
    own_c = next(s for s in hist["series"] if s["party"]["key"] == "partei-c")
    ref_c = next(
        s for s in hist["reference_series"][0]["series"] if s["party"]["key"] == "partei-c"
    )
    assert [p["election"] for p in own_c["points"]] == ["test-2021", "test-2029"]
    assert [p["election"] for p in ref_c["points"]] == ["test-2021", "test-2029"]
    assert own_c["points"][1]["joined"] is False
    assert own_c["points"][1]["break_reason"] == expected_own_reason
    assert ref_c["points"][1]["joined"] is False
    assert ref_c["points"][1]["break_reason"] == expected_own_reason
    assert ref_c["points"][1]["break_reason"] != REASON_MISSING_ELECTION_BETWEEN.to_dict()

    place = get_place(data, "910010001001", "ort")
    kind_block = place["kinds"][0]
    p_own_c = next(s for s in kind_block["series"] if s["party"]["key"] == "partei-c")
    p_ref_c = next(
        s for s in kind_block["reference_series"][0]["series"] if s["party"]["key"] == "partei-c"
    )
    assert p_own_c["points"][1]["break_reason"] == expected_own_reason
    assert p_ref_c["points"][1]["joined"] is False
    assert p_ref_c["points"][1]["break_reason"] == expected_own_reason
    assert p_ref_c["points"][1]["break_reason"] != REASON_MISSING_ELECTION_BETWEEN.to_dict()


def test_reference_series_respects_gaps_and_unresolved_dates_on_joined() -> None:
    """Dropping gaps or unresolved dates from ``reference_series`` must break ``joined``."""
    reg = _make_registry()
    gap_note = BilingualText(de="Wahl 2025 fehlt im Archiv.", en="2025 election missing.")
    gap = GapDef(
        kind="federal",
        from_date=date(2025, 1, 1),
        to_date=date(2025, 12, 31),
        missing="everything",
        note=gap_note,
    )
    elections_gap = (
        _make_election("test-2021", date(2021, 9, 26), local_c_votes=5),
        _make_election("test-2029", date(2029, 9, 23), local_c_votes=6),
    )
    data_gap = prepare_wahlen_data(
        release=ReleaseMeta("2026-01-01.1", "2026-01-01T00:00:00Z", "CC-BY-4.0"),
        area=AreaConfig(ars="910010001001", name="Testdorf", level="municipality"),
        elections=elections_gap,
        places_config=_places_cfg(),
        party_registry=reg,
        gaps=(gap,),
        official_totals={},
    )
    hist = get_history(data_gap, "910010001001", "federal")
    ref_a = next(
        s for s in hist["reference_series"][0]["series"] if s["party"]["key"] == "partei-a"
    )
    assert ref_a["points"][1]["joined"] is False
    assert ref_a["points"][1]["break_reason"] == gap_note.to_dict()

    # Unresolved middle election on place level
    unres_reason = BilingualText(
        de="Wahlbezirke 2025 nicht Orten zuzuordnen.",
        en="2025 districts cannot be mapped to places.",
    )
    elections_unres = (
        _make_election("test-2021", date(2021, 9, 26), local_c_votes=5),
        _make_election("test-2025", date(2025, 2, 23), local_c_votes=5),
        _make_election("test-2029", date(2029, 9, 23), local_c_votes=6),
    )
    data_unres = prepare_wahlen_data(
        release=ReleaseMeta("2026-01-01.1", "2026-01-01T00:00:00Z", "CC-BY-4.0"),
        area=AreaConfig(ars="910010001001", name="Testdorf", level="municipality"),
        elections=elections_unres,
        places_config=_places_cfg(
            unresolved=(UnresolvedElection(election="test-2025", reason=unres_reason),)
        ),
        party_registry=reg,
        official_totals={},
    )
    place = get_place(data_unres, "910010001001", "ort")
    p_ref_a = next(
        s
        for s in place["kinds"][0]["reference_series"][0]["series"]
        if s["party"]["key"] == "partei-a"
    )
    assert [p["election"] for p in p_ref_a["points"]] == ["test-2021", "test-2029"]
    assert p_ref_a["points"][1]["joined"] is False
    assert p_ref_a["points"][1]["break_reason"] == unres_reason.to_dict()

    # Direct build_reference_series call without own_break_reasons still honors gaps & unresolved_dates
    prep_2021 = prepare_reference(_make_ref(date(2021, 9, 26)), reg)
    prep_2025 = prepare_reference(_make_ref(date(2025, 2, 23)), reg)
    prep_2029 = prepare_reference(_make_ref(date(2029, 9, 23)), reg)
    direct = build_reference_series(
        [
            ("test-2021", "federal", date(2021, 9, 26), (("second_vote", "all"),), prep_2021),
            ("test-2025", "federal", date(2025, 2, 23), (("second_vote", "all"),), prep_2025),
            ("test-2029", "federal", date(2029, 9, 23), (("second_vote", "all"),), prep_2029),
        ],
        area=prep_2021.area,
        party_registry=reg,
        all_dates_of_kind=(date(2021, 9, 26), date(2025, 2, 23), date(2029, 9, 23)),
        allowed_party_contests=frozenset({("partei-c", "second_vote")}),
        allowed_points=frozenset(
            {
                ("partei-c", "second_vote", "test-2021"),
                ("partei-c", "second_vote", "test-2029"),
            }
        ),
    )
    direct_pt = direct["series"][0]["points"][1]
    assert direct_pt["joined"] is False
    assert direct_pt["break_reason"] is not None
    assert direct_pt["break_reason"] != REASON_MISSING_ELECTION_BETWEEN.to_dict()


def test_refused_basis_against_area_speaks_of_areas_not_elections() -> None:
    """Basis refusals in ``against[]`` speak of the two areas, never of two elections."""
    from types import SimpleNamespace

    from wahlen.references_compare import (
        _compare_against_municipality,
        _compare_against_reference,
    )

    reg = _make_registry()
    prep_ref = prepare_reference(_make_ref(date(2025, 2, 23)), reg)
    own_opt = SimpleNamespace(party_key="partei-a", votes=50)
    own_without_postal = SimpleNamespace(
        basis="without_postal",
        contest=SimpleNamespace(kind="second_vote"),
        valid=100,
    )
    own_postal = SimpleNamespace(
        basis="postal",
        contest=SimpleNamespace(kind="second_vote"),
        valid=100,
    )
    muni_all = SimpleNamespace(
        basis="all",
        contest=SimpleNamespace(kind="second_vote"),
        valid=200,
        by_party={},
    )

    entries = [
        _compare_against_reference(
            own_opt,  # type: ignore[arg-type]
            own_without_postal,  # type: ignore[arg-type]
            ref=prep_ref,
            own_refusal=None,
        ),
        _compare_against_reference(
            own_opt,  # type: ignore[arg-type]
            own_postal,  # type: ignore[arg-type]
            ref=prep_ref,
            own_refusal=None,
        ),
        _compare_against_municipality(
            own_opt,  # type: ignore[arg-type]
            own_without_postal,  # type: ignore[arg-type]
            municipality_ars="910010001001",
            muni_contest=muni_all,  # type: ignore[arg-type]
            own_refusal=None,
        ),
    ]
    for entry in entries:
        assert entry["points"] is None
        reason = entry["reason"]
        assert reason is not None
        assert "Wahlen" not in reason["de"]
        assert "elections" not in reason["en"].lower()
        assert "Gebiet" in reason["de"]
        assert "area" in reason["en"].lower()


def test_place_reference_series_respects_declared_gap_without_middle_election() -> None:
    """Finding 0(d): ``get_place`` breaks ``reference_series.joined`` across a declared gap."""
    reg = _make_registry()
    gap_note = BilingualText(de="Wahl 2025 fehlt im Archiv.", en="2025 election missing.")
    gap = GapDef(
        kind="federal",
        from_date=date(2025, 1, 1),
        to_date=date(2025, 12, 31),
        missing="everything",
        note=gap_note,
    )
    elections_gap = (
        _make_election("test-2021", date(2021, 9, 26), local_c_votes=5),
        _make_election("test-2029", date(2029, 9, 23), local_c_votes=6),
    )
    data_gap = prepare_wahlen_data(
        release=ReleaseMeta("2026-01-01.1", "2026-01-01T00:00:00Z", "CC-BY-4.0"),
        area=AreaConfig(ars="910010001001", name="Testdorf", level="municipality"),
        elections=elections_gap,
        places_config=_places_cfg(),
        party_registry=reg,
        gaps=(gap,),
        official_totals={},
    )
    place = get_place(data_gap, "910010001001", "ort")
    p_ref_a = next(
        s
        for s in place["kinds"][0]["reference_series"][0]["series"]
        if s["party"]["key"] == "partei-a"
    )
    assert [p["election"] for p in p_ref_a["points"]] == ["test-2021", "test-2029"]
    assert p_ref_a["points"][1]["joined"] is False
    assert p_ref_a["points"][1]["break_reason"] == gap_note.to_dict()


def test_unknown_reference_label_with_votes_fails_without_official_totals() -> None:
    """Finding 0(d): unknown reference label with votes fails even when official_totals is empty."""
    reg = _make_registry()
    area = ReferenceAreaDef(
        level="country",
        key="900000000000",
        name=BilingualText(de="Testland", en="Testland"),
    )
    basis_all = ReferenceBasisInput(
        basis="all",
        districts=2,
        entitled=200,
        entitled_with_card=10,
        voters=150,
        voters_with_card=10,
        invalid=0,
        valid=150,
        options=(
            ReferenceOptionInput(1, "Partei A", "A", "list", 138),
            ReferenceOptionInput(2, "Unbekannte Liste", "UL", "list", 12),
        ),
    )
    ref = ReferenceTotalInput(
        area=area,
        election_kind="federal",
        election_date=date(2029, 9, 23),
        round=1,
        source_key="new-src",
        sha256="1" * 64,
        result_status="final",
        contests=(ReferenceContestInput("second_vote", 2, (basis_all,)),),
        filename="btw29_wbz.zip",
    )
    outcome = evaluate_reference_official_totals((ref,), party_registry=reg, official_totals={})
    assert outcome is not None
    assert outcome.passed is False
    assert outcome.status == "failed"
    assert outcome.note is not None
    assert "UL" in outcome.note
    assert "btw29_wbz.zip" in outcome.note
    assert "900000000000" in outcome.note
