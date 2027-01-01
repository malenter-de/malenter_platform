"""Unit tests for state-scoped contest continuations and unjoined ballot-change breaks."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
from wahlen.instance import AreaConfig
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
    ReferenceRegistry,
)

pytestmark = pytest.mark.unit

OTHER_STATE_AREA = AreaConfig(ars="039990001001", name="Heidestadt", level="municipality")
OTHER_STATE_REF = ReferenceAreaDef(
    level="state",
    key="030000000000",
    name=BilingualText(de="Niedersachsen", en="Lower Saxony"),
    prefix="03",
)
COUNTRY_REF = ReferenceAreaDef(
    level="country",
    key="000000000000",
    name=BilingualText(de="Deutschland", en="Germany"),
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
                "Heidestadt-Mitte",
                (PlacePeriod(date(1985, 1, 1), None, ("001",), ev, True, None),),
            ),
        ),
        unresolved=(),
    )


def _ref_reg() -> ReferenceRegistry:
    return ReferenceRegistry(
        country=COUNTRY_REF,
        states_by_prefix={"03": OTHER_STATE_REF},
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
        sha256="b" * 64,
        role="primary",
        channel="official",
    )


def _single_election(year: int, *, votes: tuple[int, int], area_key: str) -> ElectionInput:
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
                printed_name="Heidestadt-Mitte",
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


def _two_vote_election(year: int, *, votes: tuple[int, int], area_key: str) -> ElectionInput:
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
                printed_name="Heidestadt-Mitte",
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


def test_other_state_without_continuation_rule_breaks_instead_of_joining_silently() -> None:
    """A state without a declared continuation rule must not join single into second_vote."""
    elections = [
        _single_election(1994, votes=(60, 40), area_key=OTHER_STATE_AREA.ars),
        _two_vote_election(1998, votes=(55, 45), area_key=OTHER_STATE_AREA.ars),
    ]
    data = prepare_wahlen_data(
        release=ReleaseMeta("test-1", datetime(2026, 1, 1, tzinfo=UTC), "CC BY 4.0"),
        area=OTHER_STATE_AREA,
        elections=elections,
        places_config=_places_cfg(),
        party_registry=_registry(),
        reference_registry=_ref_reg(),
        official_totals={},
    )

    hist = get_history(data, OTHER_STATE_AREA.ars, "state")
    assert {s["contest"] for s in hist["series"]} == {"single", "second_vote", "first_vote"}
    assert "notes" in hist and len(hist["notes"]) == 1
    assert "1994" in hist["notes"][0]["de"] and "1998" in hist["notes"][0]["de"]
    assert "nicht miteinander verglichen" in hist["notes"][0]["de"]
    assert "1994" in hist["notes"][0]["en"] and "1998" in hist["notes"][0]["en"]
    assert "not compared" in hist["notes"][0]["en"]

    a98 = get_election(data, OTHER_STATE_AREA.ars, "landtagswahl-1998")
    sec98 = next(c for c in a98["result"] if c["kind"] == "second_vote")
    assert sec98["options"][0]["comparison"]["with"] is None
    assert sec98["options"][0]["comparison"]["reason"] == hist["notes"][0]
    assert hist["notes"][0] in a98["notes"]

    place = get_place(data, OTHER_STATE_AREA.ars, "mitte")
    st_kind = next(k for k in place["kinds"] if k["kind"] == "state")
    assert {s["contest"] for s in st_kind["series"]} == {"single", "second_vote", "first_vote"}
    assert hist["notes"][0] in st_kind["notes"]
