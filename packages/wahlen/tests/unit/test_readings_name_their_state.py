"""Every reading outside the loader hands over its state: references, official totals, second seats."""

from __future__ import annotations

from datetime import date

import pytest

from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    OptionSeatRow,
    SeatAllocationRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import (
    load_party_registry,
)
from wahlen.references import (
    OfficialExpectedTotal,
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)
from wahlen.references_compare import prepare_reference
from wahlen.seats import extract_election_seats

pytestmark = pytest.mark.unit


def _state_01_ref_with_gruene_liste() -> ReferenceTotalInput:
    return ReferenceTotalInput(
        area=ReferenceAreaDef(
            level="state",
            key="010000000000",
            name=BilingualText(de="Schleswig-Holstein", en="Schleswig-Holstein"),
            prefix="01",
        ),
        election_kind="state",
        election_date=date(1979, 4, 29),
        round=1,
        source_key="src-sh-1979",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                "single",
                1,
                (
                    ReferenceBasisInput(
                        "all",
                        10,
                        1000,
                        100,
                        300,
                        100,
                        0,
                        300,
                        (
                            ReferenceOptionInput(1, "CDU", "CDU", "list", 200),
                            ReferenceOptionInput(2, "Grüne Liste", "Grüne Liste", "list", 100),
                        ),
                    ),
                ),
            ),
        ),
    )


def test_prepare_reference_passes_state_prefix_for_state_scoped_alias() -> None:
    """``prepare_reference`` scopes party lookup to the reference area's state prefix."""
    resolved = prepare_reference(_state_01_ref_with_gruene_liste(), load_party_registry())
    assert "grl" in resolved.result_contests[0].by_lookup_party


def test_reference_official_totals_check_passes_state_prefix_for_state_scoped_alias() -> None:
    """``evaluate_reference_official_totals`` scopes party lookup to the reference area's state."""
    ref_in = _state_01_ref_with_gruene_liste()
    catalogue = {
        ("010000000000", "state", 1979, "single"): OfficialExpectedTotal(
            area_key="010000000000",
            election_kind="state",
            year=1979,
            contest_kind="single",
            official_url=None,
            report="B_VII_2_5_1979.pdf",
            page=5,
            sha256="b" * 64,
            entitled=1000,
            voters=300,
            invalid=0,
            valid=300,
            votes_by_party={"cdu": 200, "grl": 100},
        )
    }
    outcome = evaluate_reference_official_totals(
        [ref_in], party_registry=load_party_registry(), official_totals=catalogue
    )
    assert outcome is not None and outcome.passed is True and outcome.status == "passed"


def test_second_source_seat_extraction_passes_state_prefix_for_state_scoped_alias() -> None:
    """``extract_election_seats`` scopes second-source party mapping to ``state_prefix``."""
    src = SourceMeta(
        id="src-gw-1982",
        title="Gemeindewahl 1982",
        publisher="Wahlamt",
        official_url="https://example.invalid/gw-1982",
        retrieved_on=date(2026, 1, 1),
        licence="CC BY 4.0",
        sha256="d" * 64,
        role="second_source",
        channel="official",
    )
    opts = (
        OptionRow(1, "list", "CDU", "CDU", "D1"),
        OptionRow(2, "list", "Grüne Liste", "Grüne Liste", "D2"),
    )
    seat_alloc = SeatAllocationRow(
        regular=10,
        awarded=10,
        options=(OptionSeatRow(1, seats=7), OptionSeatRow(2, seats=3)),
    )

    def _unit(seats: SeatAllocationRow | None) -> UnitRow:
        return UnitRow(
            area_key="010550028099",
            number="001",
            printed_name="Mitte",
            kind="ballot_box",
            postal_mode="included",
            source_ref="s:1",
            contests=(
                UnitContestRow(
                    "single",
                    1,
                    TurnoutRow(entitled=500, voters=300, invalid=0, valid=300),
                    (VoteRow(1, 200), VoteRow(2, 100)),
                    seats=seats,
                ),
            ),
        )

    title = BilingualText(de="Gemeindewahl 1982", en="Municipal election 1982")
    second = ElectionInput(
        slug="gemeindewahl-1982",
        kind="municipal_council",
        election_date=date(1982, 3, 7),
        round=1,
        title=title,
        result_status="final",
        contests=(ContestRow("single", 1, opts),),
        units=(_unit(seat_alloc),),
        printed_totals=(),
        notes=(),
        sources=(src,),
    )
    primary = ElectionInput(
        slug="gemeindewahl-1982",
        kind="municipal_council",
        election_date=date(1982, 3, 7),
        round=1,
        title=title,
        result_status="final",
        contests=(ContestRow("single", 1, opts),),
        units=(_unit(None),),
        printed_totals=(),
        notes=(),
        sources=(src,),
        second_sources=(second,),
    )
    seats = extract_election_seats(
        primary,
        {("single", 1, 1): "cdu", ("single", 1, 2): "grl"},
        party_registry=load_party_registry(),
        state_prefix="01",
    )
    assert seats is not None
    assert {g.party_key for g in seats.groups} == {"cdu", "grl"}
