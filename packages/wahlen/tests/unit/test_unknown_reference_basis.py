"""Unit tests for Finding 6: ``unknown`` postal basis on reference tables."""

from __future__ import annotations

from datetime import date

import pytest

from election_files import (
    AreaTotals,
    BasisOptionTotal,
    BasisTotals,
    Contest,
    ContestTotals,
    DocumentMeta,
    ElectionMeta,
    Option,
    ReadingNote,
)
from malenter.instance import AreaConfig
from wahlen._references_notes import (
    REASON_REFERENCE_UNKNOWN_BASIS,
    REASON_REFERENCE_UNKNOWN_BASIS_NOTE,
)
from wahlen.answers import get_election, get_history, prepare_wahlen_data
from wahlen.checks_reference import evaluate_reference_official_totals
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
    OfficialExpectedTotal,
    ReferenceAreaDef,
    area_totals_to_reference_input,
)
from wahlen.references_compare import prepare_reference

pytestmark = pytest.mark.unit

_AREA = AreaConfig(ars="910110001001", name="Musterstadt", level="municipality")
_STATE_REF = ReferenceAreaDef(
    level="state",
    key="910000000000",
    name=BilingualText(de="Musterland", en="Sample State"),
    prefix="91",
)
_PARTIES = build_party_registry(
    [
        PartyIdentity("alp", "ALP", "Alpha Partei", "party", ("ALP",)),
        PartyIdentity("blp", "BLP", "Beta Partei", "party", ("BLP",)),
    ]
)
_RELEASE = ReleaseMeta(
    label="2026-12-30.1", released_at="2026-12-30T00:00:00Z", licence="CC-BY-4.0"
)


def _unknown_area_totals() -> AreaTotals:
    empty_votes = (BasisOptionTotal(1, None), BasisOptionTotal(2, None))
    filled_votes = (BasisOptionTotal(1, 6000), BasisOptionTotal(2, 4000))
    return AreaTotals(
        document=DocumentMeta(sha256="a" * 64, filename="muster_1954.pdf", publisher_url=None),
        election=ElectionMeta(kind="state", election_date=date(1954, 9, 12), year=1954, round=1),
        result_status="final",
        area_key_prefix="91",
        contests=(
            Contest(
                kind="single",
                position=1,
                options=(
                    Option(1, "list", "ALP", "ALP", "ALP"),
                    Option(2, "list", "BLP", "BLP", "BLP"),
                ),
            ),
        ),
        totals=(
            ContestTotals(
                contest_kind="single",
                contest_position=1,
                bases=(
                    BasisTotals("all", 0, None, None, None, None, None, None, empty_votes),
                    BasisTotals("ballot_box", 0, None, None, None, None, None, None, empty_votes),
                    BasisTotals("postal", 0, None, None, None, None, None, None, empty_votes),
                    BasisTotals("unknown", 1, 20000, 500, 10200, None, 200, 10000, filled_votes),
                ),
            ),
        ),
        notes=(
            ReadingNote(
                code="postal_mode_unstated",
                message="Reference postal basis (unknown): Report does not mention postal voting.",
                source_ref="muster_1954.pdf:pdf p.5:Tabelle 1",
            ),
        ),
    )


def test_unknown_reference_basis_publishes_unknown_and_is_never_comparable() -> None:
    """Finding 6: unknown reference basis publishes basis='unknown', refuses comparison even vs all."""
    ref_in = area_totals_to_reference_input(
        _unknown_area_totals(),
        area=_STATE_REF,
        election_kind="state",
        election_date=date(1954, 9, 12),
        round_no=1,
        source_key="src-1954",
    )
    prepared_ref = prepare_reference(ref_in, _PARTIES)

    # contest_for must never return an unknown-basis contest as comparable for any basis
    assert prepared_ref.contest_for("single", "all") is None
    assert prepared_ref.contest_for("single", "ballot_box") is None
    assert prepared_ref.contest_for("single", "postal") is None
    assert prepared_ref.contest_for("single", "unknown") is None

    # Even if the municipality itself has basis='all', comparison against unknown ref is refused
    election = ElectionInput(
        slug="landtagswahl-1954",
        kind="state",
        election_date=date(1954, 9, 12),
        round=1,
        title=BilingualText(de="Landtagswahl 1954", en="State election 1954"),
        result_status="final",
        contests=(
            ContestRow(
                kind="single",
                position=1,
                options=(
                    OptionRow(1, "list", "ALP", "ALP", "ALP"),
                    OptionRow(2, "list", "BLP", "BLP", "BLP"),
                ),
            ),
        ),
        units=(),
        printed_totals=(
            UnitRow(
                area_key=_AREA.ars,
                number="",
                printed_name="Musterstadt",
                kind="total",
                postal_mode="included",
                source_ref="muster_1954.pdf:pdf p.20:Tabelle 2",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(
                            entitled=2000,
                            voters=1000,
                            invalid=0,
                            valid=1000,
                        ),
                        votes=(VoteRow(1, 550), VoteRow(2, 450)),
                    ),
                ),
            ),
        ),
        notes=(),
        sources=(
            SourceMeta(
                id="src-1954",
                publisher="Statistisches Landesamt Musterland",
                title="Landtagswahl 1954",
                official_url="https://example.invalid/1954.pdf",
                sha256="a" * 64,
                retrieved_on=date(2026, 1, 1),
                licence="other-closed",
                channel="transcribed",
                role="primary",
            ),
        ),
        references=(ref_in,),
    )
    data = prepare_wahlen_data(
        release=_RELEASE,
        area=_AREA,
        elections=(election,),
        places_config=PlacesConfig(places=(), unresolved=()),
        party_registry=_PARTIES,
    )
    ans = get_election(data, _AREA.ars, "landtagswahl-1954")
    assert ans["references"][0]["reason"] == REASON_REFERENCE_UNKNOWN_BASIS_NOTE.to_dict()
    ref_to = ans["references"][0]["result"][0]["turnout"]
    assert ref_to["basis"] == "unknown"
    assert ref_to["turnout_percent"] is None
    assert ref_to["with_card_percent"] == 2.5
    assert ans["references"][0]["result"][0]["options"][0]["votes"] == 6000

    # Municipality's own result has basis='all', yet against[] refuses comparison against unknown ref
    alp_opt = next(o for o in ans["result"][0]["options"] if o["party_key"] == "alp")
    assert ans["result"][0]["turnout"]["basis"] == "all"
    assert alp_opt["against"][0]["area_key"] == "910000000000"
    assert alp_opt["against"][0]["points"] is None
    assert alp_opt["against"][0]["share_percent"] is None
    assert alp_opt["against"][0]["reason"] == REASON_REFERENCE_UNKNOWN_BASIS.to_dict()

    # History reference_series never draws a point from an unknown-basis reference
    hist = get_history(data, _AREA.ars, "state")
    assert hist["reference_series"] == [] or all(
        s["points"] == [] for rs in hist["reference_series"] for s in rs["series"]
    )

    # Finding 4: official total held against an unknown-basis reference fails with missing 'all' basis
    expected = OfficialExpectedTotal(
        area_key="910000000000",
        election_kind="state",
        year=1954,
        contest_kind="single",
        official_url="https://example.invalid/official-1954.pdf",
        entitled=20000,
        voters=10200,
        invalid=200,
        valid=10000,
        votes_by_party={"alp": 6000, "blp": 4000},
    )
    outcome = evaluate_reference_official_totals(
        (ref_in,),
        party_registry=_PARTIES,
        official_totals={("910000000000", "state", 1954, "single"): expected},
    )
    assert outcome is not None
    assert outcome.status == "failed"
    assert outcome.passed is False
    assert outcome.note is not None and "missing 'all' basis" in outcome.note


def test_unknown_reference_is_no_yardstick_for_places() -> None:
    """An unknown-basis reference never appears in places_findings when places are basis='all'."""
    ref_in = area_totals_to_reference_input(
        _unknown_area_totals(),
        area=_STATE_REF,
        election_kind="state",
        election_date=date(1954, 9, 12),
        round_no=1,
        source_key="src-1954",
    )
    ev = BilingualText(de="Beleg", en="Evidence")
    cfg = PlacesConfig(
        places=tuple(
            PlaceDef(
                slug=slug,
                name=name,
                periods=(PlacePeriod(date(1950, 1, 1), None, (unit_no,), ev, True, None),),
            )
            for slug, name, unit_no in (("nord", "Norddorf", "001"), ("sued", "Sueddorf", "002"))
        ),
        unresolved=(),
    )

    def _unit(unit_no: str, name: str, votes_a: int, votes_b: int) -> UnitRow:
        return UnitRow(
            area_key=_AREA.ars,
            number=unit_no,
            printed_name=name,
            kind="ballot_box",
            postal_mode="included",
            source_ref=f"s:{unit_no}",
            contests=(
                UnitContestRow(
                    contest_kind="single",
                    contest_position=1,
                    turnout=TurnoutRow(
                        entitled=200,
                        voters=votes_a + votes_b,
                        invalid=0,
                        valid=votes_a + votes_b,
                    ),
                    votes=(VoteRow(1, votes_a), VoteRow(2, votes_b)),
                ),
            ),
        )

    election = ElectionInput(
        slug="landtagswahl-1954",
        kind="state",
        election_date=date(1954, 9, 12),
        round=1,
        title=BilingualText(de="Landtagswahl 1954", en="State election 1954"),
        result_status="final",
        contests=(
            ContestRow(
                kind="single",
                position=1,
                options=(
                    OptionRow(1, "list", "ALP", "ALP", "A"),
                    OptionRow(2, "list", "BLP", "BLP", "B"),
                ),
            ),
        ),
        units=(_unit("001", "Norddorf", 80, 20), _unit("002", "Sueddorf", 30, 70)),
        printed_totals=(),
        notes=(),
        sources=(
            SourceMeta(
                id="src-1954",
                publisher="Statistisches Landesamt Musterland",
                title="Landtagswahl 1954",
                official_url="https://example.invalid/1954.pdf",
                sha256="a" * 64,
                retrieved_on=date(2026, 1, 1),
                licence="other-closed",
                channel="transcribed",
                role="primary",
            ),
        ),
        references=(ref_in,),
    )
    data = prepare_wahlen_data(
        release=_RELEASE,
        area=_AREA,
        elections=(election,),
        places_config=cfg,
        party_registry=_PARTIES,
    )
    ans = get_election(data, _AREA.ars, election.slug)
    assert ans["references"][0]["result"][0]["turnout"]["basis"] == "unknown"
    assert ans["result"][0]["options"][0]["against"][0]["points"] is None
    pf = ans["places_findings"][0]
    assert pf["basis"] == "all"
    assert pf["parties"][0]["references"] == []
