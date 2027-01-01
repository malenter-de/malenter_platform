"""Old reports print council groups cut off or in capitals; readers see one name per group."""

from __future__ import annotations

import pytest

from wahlen.model import SeatGroupRow, SeatsRow
from wahlen.parties import load_party_registry
from wahlen.seats import name_seat_groups

pytestmark = pytest.mark.unit


def test_seat_groups_carry_the_short_name_or_the_full_word() -> None:
    seats = SeatsRow(
        total=19,
        majority=10,
        groups=(
            SeatGroupRow(name="F.D.P.", party_key="fdp", seats=10, direct_seats=None),
            SeatGroupRow(name="GRUENE", party_key="gruene", seats=5, direct_seats=None),
            SeatGroupRow(name="WAEHLERGRUPP.", party_key=None, seats=3, direct_seats=0),
            SeatGroupRow(name="Dorfliste", party_key=None, seats=1, direct_seats=None),
        ),
    )

    named = name_seat_groups(seats, load_party_registry())

    assert [g.name for g in named.groups] == ["FDP", "GRÜNE", "Wählergruppen", "Dorfliste"]
    assert [(g.party_key, g.seats, g.direct_seats) for g in named.groups] == [
        (g.party_key, g.seats, g.direct_seats) for g in seats.groups
    ]
