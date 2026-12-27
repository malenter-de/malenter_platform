"""Reproducing tests for review_1 findings M3, L1, L5, and L7."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.checks import AcceptedCheck, AcceptedDifference, run_election_checks
from wahlen.math_rules import comparison_refusal_reason
from wahlen.model import BilingualText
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


def test_l1_accepted_failure_carries_status_failed_and_bilingual_reason(
    helpers: Any,
    wahlen_validator: ContractValidator,
) -> None:
    """L1: accepted check failures (generic and second_source) carry status='failed' and bilingual reason."""
    h = helpers
    pl = _places(("a", ["1"]))

    # 1. Generic accepted failure (ballots_equal_voters)
    u_bad = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=125,
        invalid=2,
        valid=120,
        votes=((1, 60), (2, 60)),
    )
    e_gen = h.make_election("w-gen", units=(u_bad,))
    acc_gen = (
        AcceptedCheck(
            election="w-gen",
            check="ballots_equal_voters",
            reason=BilingualText(
                "Official file prints 125 voters vs 122 ballots.",
                "Official file prints 125 voters vs 122 ballots.",
            ),
        ),
    )
    checks_gen = run_election_checks(
        e_gen, places_config=pl, party_registry=REG, accepted_checks=acc_gen
    )
    bad_chk = next(c for c in checks_gen if c.name == "ballots_equal_voters")
    assert bad_chk.passed is False
    assert bad_chk.status == "failed"
    assert bad_chk.reason is not None
    assert bad_chk.reason.de and bad_chk.reason.en

    # 2. Accepted second_source failure (also preserving any partial/uncompared info)
    p_u1 = h.make_unit(
        "1", postal_mode="included", invalid=2, valid=118, voters=120, votes=((1, 60), (2, 58))
    )
    s_u1 = h.make_unit(
        "1", postal_mode="included", invalid=None, valid=118, voters=120, votes=((1, 61), (2, 57))
    )
    e_sec = h.make_election(
        "w-sec",
        units=(p_u1,),
        second_sources=(h.make_election("w-sec", units=(s_u1,)),),
    )
    acc_sec = (
        AcceptedCheck(
            election="w-sec",
            check="second_source",
            reason=BilingualText(
                "Official correction pending in second source.",
                "Official correction pending in second source.",
            ),
            differences=(
                AcceptedDifference("1", "second_vote", "cdu", 60, 61),
                AcceptedDifference("1", "second_vote", "spd", 58, 57),
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(e_sec,),
        places_config=pl,
        party_registry=REG,
        accepted_checks=acc_sec,
    )
    detail = get_election(data, h.invented_ars, "w-sec")
    wahlen_validator.validate("getElection", "/test/getElection", detail)
    sec_chk = next(c for c in detail["checks"] if c["name"] == "second_source")
    assert sec_chk["passed"] is False
    assert sec_chk["status"] == "failed"
    assert sec_chk["reason"] is not None
    assert sec_chk["reason"]["de"] and sec_chk["reason"]["en"]


def test_l5_unstated_primary_adopts_final_status_from_agreeing_second_source(
    helpers: Any,
) -> None:
    """L5: unstated primary with agreeing final second source becomes final; preliminary stays preliminary."""
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit("1", postal_mode="included", votes=((1, 60), (2, 58)))
    s_tot = h.make_unit("", kind="total", postal_mode="included", votes=((1, 60), (2, 58)))

    sec_final = replace(
        h.make_election("gw-18", kind="municipal_council", printed_totals=(s_tot,)),
        result_status="final",
    )
    prim_unstated = replace(
        h.make_election(
            "gw-18", kind="municipal_council", units=(u1,), second_sources=(sec_final,)
        ),
        result_status="unstated",
    )
    data = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(prim_unstated,),
        places_config=pl,
        party_registry=REG,
    )
    d18 = get_election(data, h.invented_ars, "gw-18")
    assert d18["election"]["result_status"] == "final"

    # Guard: a primary that explicitly states preliminary is never upgraded to final
    prim_prelim = replace(prim_unstated, slug="gw-18-p", result_status="preliminary")
    data_p = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(prim_prelim,),
        places_config=pl,
        party_registry=REG,
    )
    assert get_election(data_p, h.invented_ars, "gw-18-p")["election"]["result_status"] == (
        "preliminary"
    )

    # Guard: an uncompared (not_compared) second source does not upgrade unstated to final
    s_diff_basis = h.make_unit("", kind="total", postal_mode="excluded", votes=((1, 60), (2, 58)))
    sec_uncomp = replace(
        h.make_election("gw-18-u", kind="municipal_council", printed_totals=(s_diff_basis,)),
        result_status="final",
    )
    prim_uncomp = replace(
        h.make_election(
            "gw-18-u", kind="municipal_council", units=(u1,), second_sources=(sec_uncomp,)
        ),
        result_status="unstated",
    )
    data_u = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(prim_uncomp,),
        places_config=pl,
        party_registry=REG,
    )
    assert get_election(data_u, h.invented_ars, "gw-18-u")["election"]["result_status"] == (
        "unstated"
    )


def test_l7_derived_valid_votes_emits_bilingual_note_in_answer(helpers: Any) -> None:
    """L7: when valid votes are summed from options because the file omits valid, answer notes say so."""
    h = helpers
    pl = _places(("a", ["1"]))
    u_no_valid = h.make_unit(
        "1",
        postal_mode=None,
        entitled=200,
        voters=120,
        invalid=None,
        valid=None,
        votes=((1, 60), (2, 58)),
    )
    u_with_valid = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    e_derived = h.make_election("ltw-12", kind="state", units=(u_no_valid,))
    e_printed = h.make_election(
        "ltw-17", kind="state", election_date=date(2017, 5, 7), units=(u_with_valid,)
    )
    data = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(e_derived, e_printed),
        places_config=pl,
        party_registry=REG,
    )
    d_derived = get_election(data, h.invented_ars, "ltw-12")
    assert d_derived["result"][0]["turnout"]["valid"] == 118
    notes_de = [n["de"] for n in d_derived.get("notes", [])]
    notes_en = [n["en"] for n in d_derived.get("notes", [])]
    assert any("gültigen Stimmen" in s and "Summe" in s for s in notes_de)
    assert any("valid" in s.lower() and "sum" in s.lower() for s in notes_en)

    d_printed = get_election(data, h.invented_ars, "ltw-17")
    assert not any("Summe der ausgezählten" in n["de"] for n in d_printed.get("notes", []))
