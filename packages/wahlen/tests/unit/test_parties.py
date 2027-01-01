"""Unit tests for ``wahlen.parties``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from malenter.instance import InstanceConfigError
from wahlen.model import ContestRow
from wahlen.parties import (
    PartyIdentity,
    PartyMappingError,
    build_party_registry,
    load_national_parties,
    load_party_registry,
)

pytestmark = pytest.mark.unit


def test_national_registry_maps_renames_to_single_identity(helpers: Any) -> None:
    registry = load_party_registry()
    assert registry.lookup(helpers.make_option(1, "PDS")) == "die-linke"
    assert registry.lookup(helpers.make_option(2, "Die Linke")) == "die-linke"
    assert registry.lookup(helpers.make_option(3, "DIE LINKE")) == "die-linke"
    assert registry.lookup(helpers.make_option(4, "NPD")) == "heimat"
    assert registry.lookup(helpers.make_option(5, "HEIMAT")) == "heimat"
    assert registry.lookup(helpers.make_option(6, "Die Humanisten")) == "pdh"
    assert registry.lookup(helpers.make_option(7, "PdH")) == "pdh"
    assert (
        registry.lookup(helpers.make_option(8, "Gesundheitsforschung")) == "verjuengungsforschung"
    )
    assert (
        registry.lookup(helpers.make_option(9, "Verjüngungsforschung")) == "verjuengungsforschung"
    )


def test_group_and_answer_options_explicitly_have_no_party_key(helpers: Any) -> None:
    registry = load_party_registry()
    assert registry.lookup(helpers.make_option(1, "Übrige", kind="group")) is None
    assert registry.lookup(helpers.make_option(2, "WGr/EB", kind="group")) is None
    assert registry.lookup(helpers.make_option(3, "Ja", kind="answer")) is None


def test_local_voter_groups_and_unaligned_loaded_from_instance_toml(
    tmp_path: Path, helpers: Any
) -> None:
    parties_toml = tmp_path / "parties.toml"
    parties_toml.write_text(
        """
no_party = ["Einzelbewerberin Beispiel"]

[[party]]
key = "fwg-muster"
short_name = "FWG"
name = "Freie Wählergemeinschaft Musterhausen"
kind = "voter_group"
aliases = ["FWG Alt", "FWG Neu"]
""",
        encoding="utf-8",
    )
    registry = load_party_registry(parties_toml)
    assert registry.lookup(helpers.make_option(1, "FWG Alt")) == "fwg-muster"
    assert registry.lookup(helpers.make_option(2, "FWG Neu")) == "fwg-muster"
    assert (
        registry.lookup(helpers.make_option(3, "Einzelbewerberin Beispiel", kind="candidate"))
        is None
    )
    assert registry.parties_by_key["fwg-muster"].kind == "voter_group"


def test_unmapped_option_stops_run_with_printed_name(helpers: Any) -> None:
    registry = load_party_registry()
    contest = ContestRow(
        kind="second_vote",
        position=1,
        options=(
            helpers.make_option(1, "CDU"),
            helpers.make_option(2, "Phantasiepartei 2099"),
        ),
    )
    with pytest.raises(PartyMappingError) as exc_info:
        registry.map_contests((contest,), election="bundestagswahl-2099")
    assert "Phantasiepartei 2099" in str(exc_info.value)
    assert exc_info.value.unmapped == ("Phantasiepartei 2099",)


def test_duplicate_local_key_or_conflicting_alias_raises() -> None:
    national = load_national_parties()
    dup_key = PartyIdentity(
        key="cdu", short_name="CDU2", name="Duplicate", kind="party", aliases=("CDU2",)
    )
    with pytest.raises(InstanceConfigError):
        build_party_registry(national, (dup_key,))

    dup_alias = PartyIdentity(
        key="other-party", short_name="Other", name="Other", kind="party", aliases=("SPD",)
    )
    with pytest.raises(InstanceConfigError):
        build_party_registry(national, (dup_alias,))


def test_registry_names_local_parties_that_continue_each_other_in_a_circle() -> None:
    def party(key: str, successor_of: str) -> PartyIdentity:
        return PartyIdentity(
            key=key,
            name=key,
            short_name=key,
            kind="voter_group",
            aliases=(key,),
            successor_of=successor_of,
        )

    with pytest.raises(InstanceConfigError, match=r"circle: x -> y -> x"):
        build_party_registry([], [party("x", "y"), party("y", "x")])
