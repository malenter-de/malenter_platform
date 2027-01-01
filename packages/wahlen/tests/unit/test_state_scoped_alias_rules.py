"""Unit tests for state-scoped party alias rules and election-day state lookup."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.council import parse_council_config
from wahlen.parties import PartyMappingError, load_party_registry

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("label", "election_date"),
    [
        ("Grüne Liste", date(1979, 4, 29)),
        ("GRL", date(1979, 4, 29)),
        ("DGL", date(1983, 3, 13)),
        ("Grüne Demokraten", date(1983, 3, 13)),
        ("GR", date(1983, 3, 13)),
        ("FP", date(1983, 3, 13)),
        ("Z.", date(2022, 5, 8)),
        ("Arbeitnehmer", date(1989, 6, 18)),
        ("Autonome Liste", date(1994, 6, 12)),
        ("STATT", date(1998, 3, 22)),
        ("DSP", date(2005, 2, 20)),
        ("IPD", date(2009, 9, 27)),
        ("MUD", date(2012, 5, 6)),
        ("VERBRAUCHERSCHUTZPARTEI", date(2008, 5, 25)),
    ],
)
def test_single_state_generic_alias_is_refused_in_other_state_and_nationwide(
    helpers: Any,
    label: str,
    election_date: date,
) -> None:
    """Generic aliases proven only in one state must not resolve in other states or nationwide."""
    registry = load_party_registry()
    opt = helpers.make_option(1, label)

    other_state = registry.for_election("state", state_prefix="03", election_date=election_date)
    with pytest.raises(PartyMappingError) as exc_other:
        other_state.lookup(opt)
    assert "01" in str(exc_other.value)
    assert "03" in str(exc_other.value)
    assert "parties.toml" in str(exc_other.value)

    nationwide = registry.for_election("federal", state_prefix=None, election_date=election_date)
    with pytest.raises(PartyMappingError) as exc_nat:
        nationwide.lookup(opt)
    assert "01" in str(exc_nat.value)


def test_council_earlier_groups_use_election_date_when_looking_up_parties() -> None:
    """``council.toml`` earlier terms must scope party lookup to the term's election date."""
    registry = load_party_registry()
    raw: dict[str, Any] = {
        "as_of": date(2024, 1, 1),
        "election": "gemeinderatswahl-2023",
        "total": 1,
        "source_url": "https://example.invalid/council",
        "group": [{"name": "CDU", "seats": 1}],
        "member": [{"name": "Alex Beispiel", "group": "CDU"}],
        "earlier": [
            {
                "election": "gemeinderatswahl-1990",
                "date": date(1990, 5, 6),
                "source_url": "https://example.invalid/council-1990",
                "total": 2,
                "groups": [
                    {"name": "FRAUEN", "seats": 1},
                    {"name": "DIE GRAUEN", "seats": 1},
                ],
            }
        ],
    }
    cfg = parse_council_config(raw, Path("council.toml"), party_registry=registry)
    earlier_groups = {g.name: g.party_key for g in cfg.earlier[0].seats.groups}
    assert earlier_groups["FRAUEN"] == "frauenpartei"
    assert earlier_groups["DIE GRAUEN"] == "graue"
