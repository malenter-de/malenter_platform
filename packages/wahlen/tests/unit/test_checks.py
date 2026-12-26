"""Unit tests for ``wahlen.checks`` and reading contradiction detection."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from wahlen.checks import AcceptedCheck, CheckFailureError, run_election_checks
from wahlen.model import (
    BilingualText,
    ContestRow,
    ReadingContradictionError,
    reading_to_election_input,
)
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit


def _one_place_config():
    return parse_places_config(
        {
            "place": [
                {
                    "slug": "nord",
                    "name": "Nord",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1)},
                            "numbers": ["1"],
                            "evidence": "test",
                        }
                    ],
                },
            ]
        },
        Path("places.toml"),
    )


def _two_place_config():
    return parse_places_config(
        {
            "place": [
                {
                    "slug": "nord",
                    "name": "Nord",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1)},
                            "numbers": ["1"],
                            "evidence": "test",
                        }
                    ],
                },
                {
                    "slug": "sued",
                    "name": "Süd",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1)},
                            "numbers": ["2"],
                            "evidence": "test",
                        }
                    ],
                },
            ]
        },
        Path("places.toml"),
    )


def test_all_checks_pass_on_consistent_election_with_total_and_second_source(helpers: Any) -> None:
    cfg = _two_place_config()
    reg = load_party_registry()
    u1 = helpers.make_unit(
        "1", entitled=200, voters=120, invalid=2, valid=118, votes=((1, 60), (2, 58))
    )
    u2 = helpers.make_unit(
        "2", entitled=180, voters=100, invalid=1, valid=99, votes=((1, 50), (2, 49))
    )
    up = helpers.make_unit(
        "901",
        kind="postal",
        postal_mode=None,
        entitled=0,
        with_card=0,
        voters=80,
        invalid=1,
        valid=79,
        votes=((1, 40), (2, 39)),
    )
    tot = helpers.make_unit(
        "",
        kind="total",
        postal_mode="included",
        entitled=380,
        voters=300,
        invalid=4,
        valid=296,
        votes=((1, 150), (2, 146)),
    )
    second = helpers.make_election(
        "bundestagswahl-2021",
        units=(tot,),
    )
    election = helpers.make_election(
        "bundestagswahl-2021",
        units=(u1, u2, up),
        printed_totals=(tot,),
        second_sources=(second,),
    )
    results = run_election_checks(election, places_config=cfg, party_registry=reg)
    by_name = {r.name: r for r in results}
    assert set(by_name) == {
        "votes_equal_valid",
        "ballots_equal_voters",
        "voters_within_entitled",
        "units_equal_total",
        "second_source",
        "places_complete",
        "options_mapped",
    }
    assert all(r.passed for r in results)


@pytest.mark.parametrize(
    ("bad_unit_kwargs", "expected_check"),
    [
        ({"votes": ((1, 60), (2, 50)), "valid": 118}, "votes_equal_valid"),
        ({"voters": 120, "invalid": 5, "valid": 118}, "ballots_equal_voters"),
        ({"entitled": 100, "voters": 120, "invalid": 2, "valid": 118}, "voters_within_entitled"),
    ],
)
def test_red_check_stops_run_unless_accepted_with_reason(
    bad_unit_kwargs: dict[str, object],
    expected_check: str,
    helpers: Any,
) -> None:
    cfg = _one_place_config()
    reg = load_party_registry()
    u1 = helpers.make_unit("1", **bad_unit_kwargs)
    election = helpers.make_election("bundestagswahl-2021", units=(u1,))

    with pytest.raises(CheckFailureError) as exc_info:
        run_election_checks(election, places_config=cfg, party_registry=reg)
    assert expected_check in str(exc_info.value)

    accepted = (
        AcceptedCheck(
            election="bundestagswahl-2021",
            check=expected_check,
            reason="Known official print error in archive.",
        ),
    )
    results = run_election_checks(
        election, places_config=cfg, party_registry=reg, accepted_checks=accepted
    )
    chk = next(r for r in results if r.name == expected_check)
    assert chk.passed is False
    assert chk.note is not None
    assert "Known official print error" in chk.note


def test_units_equal_total_and_second_source_fail_on_mismatch(helpers: Any) -> None:
    cfg = _one_place_config()
    reg = load_party_registry()
    u1 = helpers.make_unit(
        "1", entitled=200, voters=120, invalid=2, valid=118, votes=((1, 60), (2, 58))
    )
    wrong_tot = helpers.make_unit(
        "",
        kind="total",
        postal_mode="excluded",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 61), (2, 57)),
    )
    el_bad_total = helpers.make_election(
        "bundestagswahl-2021",
        units=(u1,),
        printed_totals=(wrong_tot,),
    )
    with pytest.raises(CheckFailureError) as exc_info:
        run_election_checks(el_bad_total, places_config=cfg, party_registry=reg)
    assert "units_equal_total" in str(exc_info.value)

    wrong_second = helpers.make_election("bundestagswahl-2021", units=(wrong_tot,))
    el_bad_second = helpers.make_election(
        "bundestagswahl-2021",
        units=(u1,),
        second_sources=(wrong_second,),
    )
    with pytest.raises(CheckFailureError) as exc_info2:
        run_election_checks(el_bad_second, places_config=cfg, party_registry=reg)
    assert "second_source" in str(exc_info2.value)


def test_printed_total_with_null_postal_mode_is_not_compared_against_units(helpers: Any) -> None:
    cfg = _one_place_config()
    reg = load_party_registry()
    u1 = helpers.make_unit(
        "1", entitled=200, voters=120, invalid=2, valid=118, votes=((1, 60), (2, 58))
    )
    null_tot = helpers.make_unit(
        "",
        kind="total",
        postal_mode=None,
        entitled=200,
        voters=150,
        invalid=2,
        valid=148,
        votes=((1, 80), (2, 68)),
    )
    election = helpers.make_election("bundestagswahl-2021", units=(u1,), printed_totals=(null_tot,))
    results = run_election_checks(election, places_config=cfg, party_registry=reg)
    assert "units_equal_total" not in {r.name for r in results}


def test_reading_to_election_input_refuses_metadata_contradiction(helpers: Any) -> None:
    fake_reading = SimpleNamespace(
        election=SimpleNamespace(kind="european", election_date=None, year=2024, round=1),
        result_status="final",
        contests=(ContestRow(kind="single", position=1, options=(helpers.make_option(1, "CDU"),)),),
        units=(),
        printed_totals=(),
        notes=(),
    )
    with pytest.raises(ReadingContradictionError, match="kind"):
        reading_to_election_input(
            fake_reading,
            slug="bundestagswahl-2024",
            kind="federal",
            election_date=date(2024, 6, 9),
            round_no=1,
            title=BilingualText(de="Test", en="Test"),
            sources=(helpers.make_source("s1"),),
        )


def test_every_note_code_the_reader_writes_is_known_or_refused_on_purpose() -> None:
    """A code the reader gains must be judged here: does it touch what may be compared?"""
    import re
    from pathlib import Path

    import election_files
    from wahlen.math_rules import KNOWN_NOTE_CODES

    package = Path(election_files.__file__).parent
    written = {
        code
        for path in package.glob("*.py")
        for code in re.findall(r'\bcode="([a-z_]+)"', path.read_text(encoding="utf-8"))
    }
    refused_on_purpose = {
        "key_not_found",  # the file holds nothing for this municipality
        # Each of these changes what a municipality's figures mean. A reading that
        # carries one is refused until the answers say so on the page.
        "area_key_district_mismatch",
        "collects_other_postal_votes",
        "mixed_election_kinds",
        "postal_district_exceeds_cards",
        "postal_voters_in_ballot_box_with_separate_postal",
        "unlinked_postal_district",
    }
    assert "merged_ballot_box" in written
    assert written - KNOWN_NOTE_CODES == refused_on_purpose
