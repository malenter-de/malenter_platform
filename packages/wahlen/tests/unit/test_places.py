"""Unit tests for ``wahlen.places``."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.places import (
    PlaceAssignmentError,
    PlaceConfigError,
    canonical_unit_number,
    parse_places_config,
    place_break_between,
    resolve_election_places,
    validate_no_unexplained_election_gaps,
)

pytestmark = pytest.mark.unit


def _sample_places_raw() -> dict[str, object]:
    return {
        "place": [
            {
                "slug": "norddorf",
                "name": "Norddorf",
                "units": [
                    {
                        "elections": {"from": date(2013, 1, 1), "to": date(2017, 12, 31)},
                        "numbers": ["1"],
                        "evidence": {"de": "Straßenverzeichnis 2017", "en": "Street list 2017"},
                        "comparable_with_next": False,
                        "break_reason": {
                            "de": "Wahlbezirk 2021 zusammengelegt.",
                            "en": "Polling district merged in 2021.",
                        },
                    },
                    {
                        "elections": {"from": date(2021, 1, 1)},
                        "numbers": ["1"],
                        "evidence": {"de": "Straßenverzeichnis 2021", "en": "Street list 2021"},
                    },
                ],
            },
            {
                "slug": "westfeld",
                "name": "Westfeld",
                "units": [
                    {
                        "elections": {"from": date(2013, 1, 1), "to": date(2017, 12, 31)},
                        "numbers": ["2"],
                        "evidence": {"de": "Straßenverzeichnis 2017", "en": "Street list 2017"},
                        "comparable_with_next": True,
                    },
                    {
                        "elections": {"from": date(2021, 1, 1)},
                        "numbers": ["2"],
                        "evidence": {"de": "Straßenverzeichnis 2021", "en": "Street list 2021"},
                    },
                ],
            },
        ],
        "unresolved": [
            {
                "election": "bundestagswahl-2013",
                "reason": {
                    "de": "Zuordnung 2013 ungeklärt.",
                    "en": "2013 assignment unresolved.",
                },
            }
        ],
    }


def test_canonical_unit_number_strips_leading_zeros_on_digits_only() -> None:
    assert canonical_unit_number("000008") == "8"
    assert canonical_unit_number("07") == "7"
    assert canonical_unit_number("000") == "0"
    assert canonical_unit_number("12A") == "12A"


def test_resolve_places_matches_padded_numbers_and_keeps_postal_pooled(helpers: Any) -> None:
    cfg = parse_places_config(_sample_places_raw(), Path("places.toml"))
    election = helpers.make_election(
        "bundestagswahl-2021",
        election_date=date(2021, 9, 26),
        units=(
            helpers.make_unit("000001", kind="ballot_box", postal_mode="separate"),
            helpers.make_unit("000002", kind="ballot_box", postal_mode="separate"),
            helpers.make_unit("000001", kind="postal", postal_mode=None, entitled=0, with_card=0),
        ),
    )
    res = resolve_election_places(election, cfg)
    assert res.unresolved_reason is None
    assert [rp.place.slug for rp in res.places] == ["norddorf", "westfeld"]
    assert res.places[0].unit_numbers == ("000001",)
    assert res.places[1].unit_numbers == ("000002",)
    assert len(res.pooled_postal_units) == 1
    assert res.pooled_postal_units[0].kind == "postal"


def test_resolve_places_releases_unresolved_election_without_places(helpers: Any) -> None:
    cfg = parse_places_config(_sample_places_raw(), Path("places.toml"))
    election = helpers.make_election(
        "bundestagswahl-2013",
        election_date=date(2013, 9, 22),
        units=(helpers.make_unit("99", kind="ballot_box", postal_mode="separate"),),
    )
    res = resolve_election_places(election, cfg)
    assert res.places == ()
    assert res.unresolved_reason is not None
    assert "2013" in res.unresolved_reason.en


def test_two_places_for_one_unit_raises_naming_unit(helpers: Any) -> None:
    raw = _sample_places_raw()
    raw["place"] = [
        {
            "slug": "alpha",
            "name": "Alpha",
            "units": [
                {
                    "elections": {"from": date(2020, 1, 1)},
                    "numbers": ["3"],
                    "evidence": {"de": "Beleg", "en": "e"},
                }
            ],
        },
        {
            "slug": "beta",
            "name": "Beta",
            "units": [
                {
                    "elections": {"from": date(2020, 1, 1)},
                    "numbers": ["3"],
                    "evidence": {"de": "Beleg", "en": "e"},
                }
            ],
        },
    ]
    cfg = parse_places_config(raw, Path("places.toml"))
    election = helpers.make_election(
        "bundestagswahl-2021",
        election_date=date(2021, 9, 26),
        units=(helpers.make_unit("003", kind="ballot_box", postal_mode="separate"),),
    )
    with pytest.raises(PlaceAssignmentError) as exc_info:
        resolve_election_places(election, cfg)
    msg = str(exc_info.value)
    assert "003" in msg
    assert "alpha" in msg
    assert "beta" in msg


def test_unmapped_unit_raises_naming_unit(helpers: Any) -> None:
    cfg = parse_places_config(_sample_places_raw(), Path("places.toml"))
    election = helpers.make_election(
        "bundestagswahl-2021",
        election_date=date(2021, 9, 26),
        units=(
            helpers.make_unit("001", kind="ballot_box", postal_mode="separate"),
            helpers.make_unit("099", kind="ballot_box", postal_mode="separate"),
        ),
    )
    with pytest.raises(PlaceAssignmentError) as exc_info:
        resolve_election_places(election, cfg)
    assert "099" in str(exc_info.value)


def test_unexplained_break_in_places_toml_raises_naming_unit() -> None:
    raw = {
        "place": [
            {
                "slug": "norddorf",
                "name": "Norddorf",
                "units": [
                    {
                        "elections": {"from": date(2013, 1, 1), "to": date(2017, 12, 31)},
                        "numbers": ["7"],
                        "evidence": {"de": "Liste 2017", "en": "2017 list"},
                        "comparable_with_next": False,
                    },
                    {
                        "elections": {"from": date(2021, 1, 1)},
                        "numbers": ["8"],
                        "evidence": {"de": "Liste 2021", "en": "2021 list"},
                    },
                ],
            }
        ]
    }
    with pytest.raises(PlaceConfigError) as exc_info:
        parse_places_config(raw, Path("places.toml"))
    msg = str(exc_info.value)
    assert "7" in msg
    assert "8" in msg


def test_omitted_comparable_with_next_without_reason_is_unexplained_break() -> None:
    raw = {
        "place": [
            {
                "slug": "norddorf",
                "name": "Norddorf",
                "units": [
                    {
                        "elections": {"from": date(2013, 1, 1), "to": date(2017, 12, 31)},
                        "numbers": ["4"],
                        "evidence": {"de": "Liste 2017", "en": "2017 list"},
                    },
                    {
                        "elections": {"from": date(2021, 1, 1)},
                        "numbers": ["5"],
                        "evidence": {"de": "Liste 2021", "en": "2021 list"},
                    },
                ],
            }
        ]
    }
    with pytest.raises(PlaceConfigError) as exc_info:
        parse_places_config(raw, Path("places.toml"))
    assert "4" in str(exc_info.value)


def test_election_falling_into_unexplained_gap_raises_naming_units(helpers: Any) -> None:
    raw = {
        "place": [
            {
                "slug": "norddorf",
                "name": "Norddorf",
                "units": [
                    {
                        "elections": {"from": date(2013, 1, 1), "to": date(2015, 12, 31)},
                        "numbers": ["1"],
                        "evidence": {"de": "Früh", "en": "early"},
                        "comparable_with_next": True,
                    },
                    {
                        "elections": {"from": date(2021, 1, 1)},
                        "numbers": ["1"],
                        "evidence": {"de": "Spät", "en": "late"},
                    },
                ],
            }
        ]
    }
    cfg = parse_places_config(raw, Path("places.toml"))
    gap_election = helpers.make_election(
        "bundestagswahl-2017",
        election_date=date(2017, 9, 24),
        units=(helpers.make_unit("1", kind="ballot_box", postal_mode="separate"),),
    )
    with pytest.raises(PlaceAssignmentError) as exc_info:
        validate_no_unexplained_election_gaps([gap_election], cfg)
    assert "norddorf" in str(exc_info.value)
    assert "1" in str(exc_info.value)


def test_place_break_between_detects_non_comparable_boundary() -> None:
    cfg = parse_places_config(_sample_places_raw(), Path("places.toml"))
    nord = cfg.place_by_slug()["norddorf"]
    west = cfg.place_by_slug()["westfeld"]
    brk = place_break_between(nord, 0, 1)
    assert brk is not None
    assert "merged" in brk.en
    assert place_break_between(west, 0, 1) is None
