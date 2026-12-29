"""Tests reproducing Review 1 findings 2, 4, and 11 for ``wa-history-federal``."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_election, get_place
from wahlen.checks import run_election_checks
from wahlen.checks_second import evaluate_second_sources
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
from wahlen.parties import load_party_registry
from wahlen.places import PlaceAssignmentError, parse_places_config, resolve_election_places
from wahlen.prepare import prepare_wahlen_data

pytestmark = pytest.mark.unit

_RELEASE = ReleaseMeta(
    label="2026-12-29.1",
    released_at="2026-12-29T00:00:00Z",
    licence="CC-BY-4.0",
)


def _src(source_id: str, *, role: str = "primary") -> SourceMeta:
    return SourceMeta(
        id=source_id,
        title=f"Source {source_id}",
        publisher="Test Returning Officer",
        official_url="https://example.invalid/file.zip",
        sha256="a" * 64,
        retrieved_on=date(2026, 12, 25),
        licence="dl-de/by-2-0",
        channel="official",
        role="second_source" if role == "second_source" else "primary",
    )


def _second_vote_unit(
    number: str,
    *,
    entitled: int,
    voters: int = 100,
    valid: int = 100,
    source_ref: str,
    area_key: str = "010550028028",
    kind: str = "ballot_box",
    postal_mode: str = "separate",
) -> UnitRow:
    return UnitRow(
        area_key=area_key,
        kind="postal" if kind == "postal" else "ballot_box",
        postal_mode="separate" if postal_mode == "separate" else "included",
        number=number,
        printed_name=f"Wahlbezirk {number}",
        source_ref=source_ref,
        contests=(
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(entitled=entitled, voters=voters, invalid=0, valid=valid),
                (VoteRow(1, valid),),
            ),
        ),
    )


# --- Finding 2: unresolved election must NOT publish places_complete=True ---


def test_unresolved_election_omits_places_complete_check() -> None:
    """Finding 2: an unresolved election has no places and must omit places_complete."""
    reg = load_party_registry()
    contest = ContestRow("second_vote", 1, (OptionRow(1, "list", "SPD", "SPD", "SPD"),))
    u1 = _second_vote_unit("010000", entitled=300, source_ref="btw90.csv:10")
    el = ElectionInput(
        slug="bundestagswahl-1990",
        kind="federal",
        election_date=date(1990, 12, 2),
        round=1,
        title=BilingualText(de="Bundestagswahl 1990", en="Federal election 1990"),
        result_status="final",
        contests=(contest,),
        units=(u1,),
        printed_totals=(),
        notes=(),
        sources=(_src("bwl-1990"),),
    )
    places = parse_places_config(
        {
            "place": [
                {
                    "slug": "dorf-a",
                    "name": "Dorf A",
                    "units": [
                        {
                            "elections": {"from": date(1983, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Plausibel.", "en": "Plausible."},
                        }
                    ],
                }
            ],
            "unresolved": [
                {
                    "election": "bundestagswahl-1990",
                    "reason": {
                        "de": "Abweichende Nummerierung.",
                        "en": "Different numbering order.",
                    },
                }
            ],
        },
        Path("places.toml"),
    )
    checks = run_election_checks(el, places_config=places, party_registry=reg)
    assert "places_complete" not in {c.name for c in checks}


# --- Finding 4: place answer carries why places have no first votes before 2002 ---


def test_place_first_vote_missing_before_2002_states_gap_reason() -> None:
    """Finding 4: place first_vote 2002 comparison carries the 1983-1998 first-vote district gap reason."""
    reg = load_party_registry()
    area = AreaConfig(ars="010550028028", name="Musterdorf", level="municipality")
    places = parse_places_config(
        {
            "place": [
                {
                    "slug": "dorf-a",
                    "name": "Dorf A",
                    "units": [
                        {
                            "elections": {"from": date(1990, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Belegt.", "en": "Verified."},
                        }
                    ],
                }
            ]
        },
        Path("places.toml"),
    )
    first_gap_note = BilingualText(
        de="Erststimmen 1983 bis 1998 nur für die gesamte Gemeinde, nicht nach Wahlbezirken.",
        en="First votes 1983 to 1998 are published for the municipality total only, not by polling district.",
    )
    gap = GapDef(
        kind="federal",
        from_date=date(1983, 3, 6),
        to_date=date(1998, 9, 27),
        missing="districts",
        note=first_gap_note,
        contest="first_vote",
    )

    c_sec = ContestRow("second_vote", 1, (OptionRow(1, "list", "SPD", "SPD", "SPD"),))
    c_first = ContestRow("first_vote", 2, (OptionRow(1, "candidate", "SPD", "SPD", "SPD"),))

    el_1998 = ElectionInput(
        slug="bundestagswahl-1998",
        kind="federal",
        election_date=date(1998, 9, 27),
        round=1,
        title=BilingualText(de="Bundestagswahl 1998", en="Federal election 1998"),
        result_status="final",
        contests=(c_sec, c_first),
        units=(
            _second_vote_unit("1", entitled=200, voters=150, valid=150, source_ref="btw98.csv:2"),
            _second_vote_unit(
                "91", entitled=0, voters=30, valid=30, kind="postal", source_ref="btw98.csv:3"
            ),
        ),
        printed_totals=(
            UnitRow(
                area_key=area.ars,
                kind="total",
                postal_mode="included",
                number="",
                printed_name="Total",
                source_ref="btw98_e.csv:2",
                contests=(
                    UnitContestRow(
                        "first_vote",
                        2,
                        TurnoutRow(entitled=200, voters=180, invalid=0, valid=180),
                        (VoteRow(1, 180),),
                    ),
                ),
            ),
        ),
        notes=(),
        sources=(_src("bwl-1998"),),
    )

    el_2002 = ElectionInput(
        slug="bundestagswahl-2002",
        kind="federal",
        election_date=date(2002, 9, 22),
        round=1,
        title=BilingualText(de="Bundestagswahl 2002", en="Federal election 2002"),
        result_status="final",
        contests=(c_sec, c_first),
        units=(
            UnitRow(
                area_key=area.ars,
                kind="ballot_box",
                postal_mode="separate",
                number="1",
                printed_name="Wahlbezirk 1",
                source_ref="btw02.csv:2",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        1,
                        TurnoutRow(entitled=210, voters=160, invalid=0, valid=160),
                        (VoteRow(1, 160),),
                    ),
                    UnitContestRow(
                        "first_vote",
                        2,
                        TurnoutRow(entitled=210, voters=160, invalid=0, valid=160),
                        (VoteRow(1, 160),),
                    ),
                ),
            ),
            UnitRow(
                area_key=area.ars,
                kind="postal",
                postal_mode="separate",
                number="901",
                printed_name="Briefwahl",
                source_ref="btw02.csv:3",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        1,
                        TurnoutRow(entitled=0, voters=40, invalid=0, valid=40),
                        (VoteRow(1, 40),),
                    ),
                    UnitContestRow(
                        "first_vote",
                        2,
                        TurnoutRow(entitled=0, voters=40, invalid=0, valid=40),
                        (VoteRow(1, 40),),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_src("bwl-2002"),),
    )

    prepared = prepare_wahlen_data(
        release=_RELEASE,
        area=area,
        elections=(el_1998, el_2002),
        places_config=places,
        party_registry=reg,
        gaps=(gap,),
    )

    place_ans = get_place(prepared, area.ars, "dorf-a")
    fed = next(k for k in place_ans["kinds"] if k["kind"] == "federal")
    spd_first = next(
        s for s in fed["series"] if s["party"]["key"] == "spd" and s["contest"] == "first_vote"
    )
    assert spd_first["points"][0]["election"] == "bundestagswahl-2002"
    assert spd_first["points"][0]["comparison"]["reason"] == first_gap_note.to_dict()

    # Second-vote comparison 2002 vs 1998 on the place must stay compared cleanly!
    spd_sec = next(
        s for s in fed["series"] if s["party"]["key"] == "spd" and s["contest"] == "second_vote"
    )
    assert spd_sec["points"][1]["joined"] is True
    assert spd_sec["points"][1]["comparison"]["with"] == "bundestagswahl-1998"

    # Also on bundestagswahl-2002 election detail, place first_vote comparison carries the gap note.
    detail_02 = get_election(prepared, area.ars, "bundestagswahl-2002")
    p_first = next(c for c in detail_02["places"][0]["contests"] if c["kind"] == "first_vote")
    assert p_first["options"][0]["comparison"]["reason"] == first_gap_note.to_dict()


# --- Finding 11: guard tests catching surviving mutants ---


def test_match_selector_with_no_matching_unit_raises() -> None:
    """Finding 11: a match=[{number, entitled}] that matches no unit must raise PlaceAssignmentError."""
    contest = ContestRow("second_vote", 1, (OptionRow(1, "list", "SPD", "SPD", "SPD"),))
    u1 = _second_vote_unit("100000", entitled=273, source_ref="btw87.csv:10")
    el = ElectionInput(
        slug="bundestagswahl-1987",
        kind="federal",
        election_date=date(1987, 1, 25),
        round=1,
        title=BilingualText(de="BTW 1987", en="BTW 1987"),
        result_status="final",
        contests=(contest,),
        units=(u1,),
        printed_totals=(),
        notes=(),
        sources=(_src("bwl-1987"),),
    )
    ev = {"de": "Plausibel.", "en": "Plausible."}
    cfg = parse_places_config(
        {
            "place": [
                {
                    "slug": "dorf-a",
                    "name": "Dorf A",
                    "units": [
                        {
                            "election": "bundestagswahl-1987",
                            "match": [
                                {"number": "100000", "entitled": 273},
                                {"number": "100000", "entitled": 999},
                            ],
                            "evidence": ev,
                        }
                    ],
                }
            ]
        },
        Path("places.toml"),
    )
    with pytest.raises(PlaceAssignmentError, match="999"):
        resolve_election_places(el, cfg)


def test_duplicate_district_with_identical_entitled_raises() -> None:
    """Finding 11: two units sharing both district number and entitled count must raise."""
    contest = ContestRow("second_vote", 1, (OptionRow(1, "list", "SPD", "SPD", "SPD"),))
    u1 = _second_vote_unit("100000", entitled=300, source_ref="btw87.csv:10")
    u2 = _second_vote_unit("100000", entitled=300, source_ref="btw87.csv:11")
    el = ElectionInput(
        slug="bundestagswahl-1987",
        kind="federal",
        election_date=date(1987, 1, 25),
        round=1,
        title=BilingualText(de="BTW 1987", en="BTW 1987"),
        result_status="final",
        contests=(contest,),
        units=(u1, u2),
        printed_totals=(),
        notes=(),
        sources=(_src("bwl-1987"),),
    )
    cfg = parse_places_config(
        {
            "place": [
                {
                    "slug": "dorf-a",
                    "name": "Dorf A",
                    "units": [
                        {
                            "election": "bundestagswahl-1987",
                            "match": [{"number": "100000", "entitled": 300}],
                            "evidence": {"de": "Plausibel.", "en": "Plausible."},
                        }
                    ],
                }
            ]
        },
        Path("places.toml"),
    )
    with pytest.raises(PlaceAssignmentError, match="identical entitled"):
        resolve_election_places(el, cfg)


def test_second_source_includes_postal_row_in_printed_totals() -> None:
    """Finding 11: checks_second combines printed_totals total[excluded] + postal[separate] into basis='all'."""
    reg = load_party_registry()
    contest = ContestRow("second_vote", 1, (OptionRow(1, "list", "SPD", "SPD", "SPD"),))
    total_excl = UnitRow(
        area_key="010550028028",
        kind="total",
        postal_mode="excluded",
        number="",
        printed_name="Gemeinde",
        source_ref="p.csv:2",
        contests=(
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(entitled=100, voters=60, invalid=0, valid=60),
                (VoteRow(1, 60),),
            ),
        ),
    )
    postal_sep = UnitRow(
        area_key="010550028028",
        kind="postal",
        postal_mode="separate",
        number="",
        printed_name="Briefwahl",
        source_ref="p.csv:3",
        contests=(
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(entitled=0, voters=20, invalid=0, valid=20),
                (VoteRow(1, 20),),
            ),
        ),
    )
    second_total_incl = UnitRow(
        area_key="010550028028",
        kind="total",
        postal_mode="included",
        number="",
        printed_name="Gemeinde gesamt",
        source_ref="s.csv:2",
        contests=(
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(entitled=100, voters=80, invalid=0, valid=80),
                (VoteRow(1, 80),),
            ),
        ),
    )
    second = ElectionInput(
        slug="bundestagswahl-1980",
        kind="federal",
        election_date=date(1980, 10, 5),
        round=1,
        title=BilingualText(de="BTW 1980", en="BTW 1980"),
        result_status="final",
        contests=(contest,),
        units=(),
        printed_totals=(second_total_incl,),
        notes=(),
        sources=(_src("sec-1980", role="second_source"),),
    )
    primary = ElectionInput(
        slug="bundestagswahl-1980",
        kind="federal",
        election_date=date(1980, 10, 5),
        round=1,
        title=BilingualText(de="BTW 1980", en="BTW 1980"),
        result_status="final",
        contests=(contest,),
        units=(),
        printed_totals=(total_excl, postal_sep),
        notes=(),
        sources=(_src("bwl-1980"),),
        second_sources=(second,),
    )
    outcome = evaluate_second_sources(primary, reg)
    assert outcome is not None
    assert outcome.passed is True
    assert outcome.status is None
