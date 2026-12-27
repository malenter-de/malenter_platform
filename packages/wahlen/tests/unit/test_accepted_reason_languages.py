"""An accepted failure states its reason in German and in English (``checks.toml``)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import InstanceConfigError
from wahlen._load_db import accepted_reason_for
from wahlen.checks import CheckFailureError, run_election_checks
from wahlen.instance import _parse_checks_toml
from wahlen.model import BilingualText
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit

_DE = "Die Datei nennt 125 Wählende, die Stimmzettel ergeben 122."
_EN = "The file prints 125 voters, the ballots give 122."


def _accepted(tmp_path: Path, reason: str) -> Any:
    path = tmp_path / "checks.toml"
    path.write_text(
        f'[[accepted]]\nelection = "w-gen"\ncheck = "ballots_equal_voters"\nreason = {reason}\n',
        encoding="utf-8",
    )
    return _parse_checks_toml(path)


def _places() -> Any:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": "a",
                    "name": "A",
                    "units": [
                        {
                            "elections": {"from": "1990-01-01"},
                            "numbers": ["1"],
                            "evidence": {"de": "Beleg", "en": "Evidence"},
                        }
                    ],
                }
            ]
        },
        Path("places.toml"),
    )


def test_each_language_carries_its_own_reason(tmp_path: Path, helpers: Any) -> None:
    accepted = _accepted(tmp_path, f'{{ de = "{_DE}", en = "{_EN}" }}')
    unit = helpers.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=125,
        invalid=2,
        valid=120,
        votes=((1, 60), (2, 60)),
    )
    checks = run_election_checks(
        helpers.make_election("w-gen", units=(unit,)),
        places_config=_places(),
        party_registry=load_party_registry(),
        accepted_checks=accepted,
    )
    check = next(c for c in checks if c.name == "ballots_equal_voters")
    assert check.reason is not None
    assert check.reason.de == f"Abweichung geprüft und freigegeben: {_DE}"
    assert check.reason.en == f"Difference reviewed and accepted: {_EN}"
    assert check.note is not None and _EN in check.note and _DE not in check.note
    # The one column of the database keeps both, so a change to either stops a release.
    stored = accepted_reason_for(accepted, election_slug="w-gen", check_name=check.name)
    assert _DE in stored and _EN in stored


@pytest.mark.parametrize("reason", [BilingualText(" ", _EN), BilingualText(_DE, "")])
def test_a_blank_reason_accepts_nothing(
    tmp_path: Path, helpers: Any, reason: BilingualText
) -> None:
    accepted = [
        replace(acc, reason=reason)
        for acc in _accepted(tmp_path, f'{{ de = "{_DE}", en = "{_EN}" }}')
    ]
    unit = helpers.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=125,
        invalid=2,
        valid=120,
        votes=((1, 60), (2, 60)),
    )
    with pytest.raises(CheckFailureError):
        run_election_checks(
            helpers.make_election("w-gen", units=(unit,)),
            places_config=_places(),
            party_registry=load_party_registry(),
            accepted_checks=accepted,
        )
    assert "|" not in accepted_reason_for(
        accepted, election_slug="w-gen", check_name="ballots_equal_voters"
    )


@pytest.mark.parametrize(
    "reason",
    ['"Official file prints 125 voters."', '{ de = "Nur deutsch." }', '{ en = "English only." }'],
)
def test_a_reason_in_one_language_is_refused(tmp_path: Path, reason: str) -> None:
    with pytest.raises(InstanceConfigError, match="reason"):
        _accepted(tmp_path, reason)
