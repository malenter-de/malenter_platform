"""Exhaustive M1 pair-of-district-modes tests through getElection and getHistory."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.answers import get_election, get_history, prepare_wahlen_data
from wahlen.math_rules import (
    READER_NOTE_COLLECTS_OTHER_POSTAL,
    READER_NOTE_INCLUDED_WITH_POSTAL,
    READER_NOTE_MIXED_POSTAL_WITHOUT_POSTAL,
    READER_NOTE_UNSTATED_POSTAL_MODE,
    REASON_CURR_UNKNOWN_BASIS,
    REASON_DIFFERENT_BASIS,
    REASON_INCLUDED_WITH_POSTAL,
    REASON_MIXED_POSTAL_WITHOUT_POSTAL,
    REASON_OTHER_MUNICIPALITY_POSTAL,
    REASON_PREV_UNKNOWN_BASIS,
    REASON_UNKNOWN_BASIS,
    resolve_postal_basis,
)
from wahlen.model import NoteRow, UnitRow
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit

REG = load_party_registry()


def _places(*groups: tuple[str, list[str]]) -> Any:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": slug,
                    "name": slug.title(),
                    "units": [
                        {
                            "elections": {"from": date(1990, 1, 1)},
                            "numbers": nums,
                            "evidence": {"de": f"Beleg für {slug}", "en": f"Evidence for {slug}"},
                        }
                    ],
                }
                for slug, nums in groups
            ]
        },
        Path("places.toml"),
    )


def _prep(h: Any, elections: tuple[Any, ...], pl: Any, **kwargs: Any) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=REG,
        **kwargs,
    )


DISTRICT_MODE_SPECS: dict[str, tuple[str, bool, bool]] = {
    # spec_id -> (expected_basis, expects_ballot_box_result, expects_unstated_note)
    "included": ("all", False, False),
    "included_with_postal": ("unknown", False, False),
    "separate_with_postal": ("all", True, False),
    "separate_only": ("without_postal", True, False),
    "unstated": ("unknown", False, True),
    "mixed_included_unstated": ("unknown", False, True),
    "mixed_separate_unstated": ("unknown", False, True),
    "mixed_included_separate_no_postal": ("unknown", False, False),
    "mixed_included_separate_with_postal": ("all", False, False),
    "collects_other_postal": ("unknown", False, False),
}


def _build_mode_election(h: Any, slug: str, election_date: date, spec_id: str) -> Any:
    def _bb(
        num: str,
        mode: Any,
        votes: tuple[tuple[int, int], ...] = ((1, 60), (2, 58)),
    ) -> UnitRow:
        return h.make_unit(
            num,
            postal_mode=mode,
            entitled=200,
            voters=120,
            invalid=2,
            valid=118,
            votes=votes,
            source_ref=f"{slug}:u{num}",
        )

    def _postal() -> UnitRow:
        return h.make_unit(
            "901",
            kind="postal",
            postal_mode=None,
            entitled=0,
            with_card=0,
            voters=40,
            invalid=0,
            valid=40,
            votes=((1, 22), (2, 18)),
            source_ref=f"{slug}:p901",
        )

    notes: tuple[NoteRow, ...] = ()
    if spec_id == "included":
        units: tuple[UnitRow, ...] = (_bb("1", "included"), _bb("2", "included"))
    elif spec_id == "included_with_postal":
        units = (_bb("1", "included"), _bb("2", "included"), _postal())
    elif spec_id == "separate_with_postal":
        units = (_bb("1", "separate"), _bb("2", "separate"), _postal())
    elif spec_id == "separate_only":
        units = (_bb("1", "separate"), _bb("2", "separate"))
    elif spec_id == "unstated":
        units = (_bb("1", None), _bb("2", None))
    elif spec_id == "mixed_included_unstated":
        units = (_bb("1", "included"), _bb("2", None))
    elif spec_id == "mixed_separate_unstated":
        units = (_bb("1", "separate"), _bb("2", None), _postal())
    elif spec_id == "mixed_included_separate_no_postal":
        units = (_bb("1", "included"), _bb("2", "separate"))
    elif spec_id == "mixed_included_separate_with_postal":
        units = (_bb("1", "included"), _bb("2", "separate"), _postal())
    elif spec_id == "collects_other_postal":
        u1 = h.make_unit(
            "1",
            postal_mode=None,
            entitled=200,
            voters=260,
            invalid=0,
            valid=260,
            votes=((1, 140), (2, 120)),
            source_ref=f"{slug}:u1",
        )
        u2 = _bb("2", "included")
        units = (u1, u2)
        notes = (
            NoteRow("collects_other_postal_votes", "Collects other postal votes.", f"{slug}:u1"),
        )
    else:
        raise AssertionError(f"Unknown spec_id: {spec_id}")

    return h.make_election(
        slug,
        kind="state",
        election_date=election_date,
        units=units,
        notes=notes,
    )


@pytest.mark.parametrize("prev_spec", list(DISTRICT_MODE_SPECS))
@pytest.mark.parametrize("curr_spec", list(DISTRICT_MODE_SPECS))
def test_m1_every_pair_of_district_modes_through_get_election_and_get_history(
    prev_spec: str,
    curr_spec: str,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    e1 = _build_mode_election(h, "ltw-2017", date(2017, 5, 7), prev_spec)
    e2 = _build_mode_election(h, "ltw-2022", date(2022, 5, 8), curr_spec)
    data = _prep(h, (e1, e2), pl)

    d2 = get_election(data, h.invented_ars, "ltw-2022")
    hist = get_history(data, h.invented_ars, "state")

    prev_basis, _, _ = DISTRICT_MODE_SPECS[prev_spec]
    curr_basis, curr_has_bb, curr_unstated_note = DISTRICT_MODE_SPECS[curr_spec]

    assert d2["result"][0]["turnout"]["basis"] == curr_basis
    assert bool(d2["ballot_box_result"]) is curr_has_bb

    notes = d2.get("notes", [])
    if curr_unstated_note:
        assert READER_NOTE_UNSTATED_POSTAL_MODE.to_dict() in notes
    elif curr_spec == "collects_other_postal":
        assert READER_NOTE_COLLECTS_OTHER_POSTAL.to_dict() in notes
        assert READER_NOTE_UNSTATED_POSTAL_MODE.to_dict() not in notes
    elif curr_spec == "included_with_postal":
        assert READER_NOTE_INCLUDED_WITH_POSTAL.to_dict() in notes
        assert d2["result"][0]["turnout"]["voters"] == 280
    elif curr_spec == "mixed_included_separate_no_postal":
        assert READER_NOTE_MIXED_POSTAL_WITHOUT_POSTAL.to_dict() in notes
    else:
        assert READER_NOTE_UNSTATED_POSTAL_MODE.to_dict() not in notes

    if curr_spec == "mixed_separate_unstated":
        assert d2["result"][0]["turnout"]["voters"] == 280

    comp = d2["result"][0]["options"][0]["comparison"]
    cdu_pts = next(s["points"] for s in hist["series"] if s["party"]["key"] == "cdu")
    assert [p["basis"] for p in cdu_pts] == [prev_basis, curr_basis]

    can_compare = prev_basis == curr_basis and prev_basis != "unknown"
    if can_compare:
        assert comp["with"] == "ltw-2017"
        assert comp["reason"] is None
        assert cdu_pts[1]["joined"] is True
        assert cdu_pts[1]["break_reason"] is None
    else:
        assert comp["with"] is None
        assert cdu_pts[1]["joined"] is False
        spec_extra = {
            "collects_other_postal": REASON_OTHER_MUNICIPALITY_POSTAL.to_dict(),
            "included_with_postal": REASON_INCLUDED_WITH_POSTAL.to_dict(),
            "mixed_included_separate_no_postal": REASON_MIXED_POSTAL_WITHOUT_POSTAL.to_dict(),
        }
        if curr_spec in spec_extra:
            expected_reason = spec_extra[curr_spec]
        elif prev_spec in spec_extra:
            expected_reason = spec_extra[prev_spec]
        elif prev_basis == "unknown" and curr_basis == "unknown":
            expected_reason = REASON_UNKNOWN_BASIS.to_dict()
        elif curr_basis == "unknown":
            expected_reason = REASON_CURR_UNKNOWN_BASIS.to_dict()
        elif prev_basis == "unknown":
            expected_reason = REASON_PREV_UNKNOWN_BASIS.to_dict()
        else:
            expected_reason = REASON_DIFFERENT_BASIS.to_dict()
        assert comp["reason"] == expected_reason
        assert cdu_pts[1]["break_reason"] == expected_reason


def test_m1_resolve_postal_basis_shared_helper_covers_place_unit_and_municipality(
    helpers: Any,
) -> None:
    h = helpers
    u_incl = h.make_unit("1", postal_mode="included")
    u_none = h.make_unit("2", postal_mode=None)
    assert resolve_postal_basis((u_incl,), municipality=False).basis == "all"
    assert resolve_postal_basis((u_none,), municipality=False).basis == "unknown"
    assert resolve_postal_basis((u_incl, u_none), municipality=False).basis == "unknown"
    assert resolve_postal_basis((u_incl, u_none), municipality=True).basis == "unknown"
    assert resolve_postal_basis((u_incl, u_none), municipality=True).ballot_box_units == ()
