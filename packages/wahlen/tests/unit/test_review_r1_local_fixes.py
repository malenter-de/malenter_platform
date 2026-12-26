"""Reproducing tests for review_1 findings M3, L1, L5, and L7."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.math_rules import comparison_refusal_reason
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


def test_m3_unknown_basis_reason_names_which_election_lacks_statement(helpers: Any) -> None:
    """M3: current=all / prev=unknown must blame the previous election, and vice versa."""
    r_prev_unknown = comparison_refusal_reason(
        prev_kind="municipal_council",
        curr_kind="municipal_council",
        prev_basis="unknown",
        curr_basis="all",
    )
    assert r_prev_unknown is not None
    assert "vorherigen Wahl" in r_prev_unknown.de
    assert "previous election" in r_prev_unknown.en.lower()

    r_curr_unknown = comparison_refusal_reason(
        prev_kind="state",
        curr_kind="state",
        prev_basis="all",
        curr_basis="unknown",
    )
    assert r_curr_unknown is not None
    assert "dieser Wahl" in r_curr_unknown.de
    assert "this election" in r_curr_unknown.en.lower()

    r_both_unknown = comparison_refusal_reason(
        prev_kind="mayor",
        curr_kind="mayor",
        prev_basis="unknown",
        curr_basis="unknown",
    )
    assert r_both_unknown is not None
    assert "beider Wahlen" in r_both_unknown.de
    assert "neither election" in r_both_unknown.en.lower()

    # End-to-end check on an election answer (all following unknown, like gemeindewahl-2018 after 2008)
    h = helpers
    pl = _places(("a", ["1"]))
    e08 = h.make_election(
        "gw-2008",
        kind="municipal_council",
        election_date=date(2008, 5, 25),
        printed_totals=(h.make_unit("", kind="total", postal_mode=None, votes=((1, 60), (2, 58))),),
    )
    e18 = h.make_election(
        "gw-2018",
        kind="municipal_council",
        election_date=date(2018, 5, 6),
        units=(h.make_unit("1", postal_mode="included", votes=((1, 65), (2, 53))),),
    )
    data = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(e08, e18),
        places_config=pl,
        party_registry=REG,
    )
    d18 = get_election(data, h.invented_ars, "gw-2018")
    comp = d18["result"][0]["options"][0]["comparison"]
    assert comp["with"] is None
    assert "vorherigen Wahl" in comp["reason"]["de"]
    assert "previous election" in comp["reason"]["en"].lower()
