"""Unit tests for all 25 basis pairs and unit/party second_source checks (Req 2, 3, 12)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_election, get_place, prepare_wahlen_data
from wahlen.checks import AcceptedCheck, AcceptedDifference, CheckFailureError, run_election_checks
from wahlen.math_rules import (
    REASON_CURR_UNKNOWN_BASIS,
    REASON_DIFFERENT_BASIS,
    REASON_PREV_UNKNOWN_BASIS,
    REASON_UNKNOWN_BASIS,
    comparison_refusal_reason,
)
from wahlen.model import Basis, BilingualText, ContestRow, OptionRow
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit

REG = load_party_registry()
ALL_BASES: tuple[Basis, ...] = ("all", "ballot_box", "postal", "without_postal", "unknown")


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


def _prep(
    h: Any,
    elections: tuple[Any, ...],
    pl: Any,
    *,
    accepted: tuple[AcceptedCheck, ...] = (),
) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=REG,
        accepted_checks=accepted,
    )


def _validate(v: ContractValidator, op: str, payload: dict[str, Any]) -> None:
    v.validate(op, f"/test/{op}", payload)


@pytest.mark.parametrize("prev_basis", ALL_BASES)
@pytest.mark.parametrize("curr_basis", ALL_BASES)
def test_every_basis_pair_comparison_rule(prev_basis: Basis, curr_basis: Basis) -> None:
    reason = comparison_refusal_reason(
        prev_kind="state",
        curr_kind="state",
        prev_basis=prev_basis,
        curr_basis=curr_basis,
    )
    if prev_basis == "unknown" and curr_basis == "unknown":
        assert reason == REASON_UNKNOWN_BASIS
    elif curr_basis == "unknown":
        assert reason == REASON_CURR_UNKNOWN_BASIS
    elif prev_basis == "unknown":
        assert reason == REASON_PREV_UNKNOWN_BASIS
    elif prev_basis != curr_basis:
        assert reason == REASON_DIFFERENT_BASIS
    else:
        assert reason is None


def test_place_included_vs_separate_never_compared_and_breaks_series(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("dorf", ["1"]))
    e_incl = h.make_election(
        "landtagswahl-2009",
        kind="state",
        election_date=date(2009, 9, 27),
        units=(
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=150,
                invalid=2,
                valid=148,
                votes=((1, 80), (2, 68)),
            ),
        ),
    )
    e_sep = h.make_election(
        "landtagswahl-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(
            h.make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=1,
                valid=99,
                votes=((1, 50), (2, 49)),
            ),
            h.make_unit(
                "001",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=50,
                invalid=0,
                valid=50,
                votes=((1, 30), (2, 20)),
            ),
        ),
    )
    e_incl2 = h.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=140,
                invalid=2,
                valid=138,
                votes=((1, 75), (2, 63)),
            ),
        ),
    )
    data = _prep(h, (e_incl, e_sep, e_incl2), pl)

    d09 = get_election(data, h.invented_ars, "landtagswahl-2009")
    d17 = get_election(data, h.invented_ars, "landtagswahl-2017")
    d22 = get_election(data, h.invented_ars, "landtagswahl-2022")
    p_det = get_place(data, h.invented_ars, "dorf")
    for op, payload in (
        ("getElection", d09),
        ("getElection", d17),
        ("getElection", d22),
        ("getPlace", p_det),
    ):
        _validate(wahlen_validator, op, payload)

    t09 = d09["places"][0]["contests"][0]["turnout"]
    assert t09["basis"] == "all"
    assert t09["turnout_percent"] == 75.0
    assert t09["ballot_box_percent"] is None

    c17_place = d17["places"][0]["contests"][0]["options"][0]["comparison"]
    assert c17_place["with"] is None
    assert c17_place["reason"] == REASON_DIFFERENT_BASIS.to_dict()
    assert d17["result"][0]["options"][0]["comparison"]["with"] == "landtagswahl-2009"

    c22_place = d22["places"][0]["contests"][0]["options"][0]["comparison"]
    assert c22_place["with"] is None
    assert c22_place["reason"] == REASON_DIFFERENT_BASIS.to_dict()

    cdu_pts = next(s["points"] for s in p_det["kinds"][0]["series"] if s["party"]["key"] == "cdu")
    assert [pt["joined"] for pt in cdu_pts] == [False, False, False]
    assert cdu_pts[1]["break_reason"] == REASON_DIFFERENT_BASIS.to_dict()
    assert cdu_pts[2]["break_reason"] == REASON_DIFFERENT_BASIS.to_dict()


def test_second_source_compares_unit_by_unit_even_when_totals_match(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    p_u1 = h.make_unit(
        "1", entitled=200, voters=100, invalid=0, valid=100, votes=((1, 60), (2, 40))
    )
    p_u2 = h.make_unit(
        "2", entitled=200, voters=100, invalid=0, valid=100, votes=((1, 50), (2, 50))
    )
    s_u1 = h.make_unit(
        "1", entitled=200, voters=100, invalid=0, valid=100, votes=((1, 65), (2, 35))
    )
    s_u2 = h.make_unit(
        "2", entitled=200, voters=100, invalid=0, valid=100, votes=((1, 45), (2, 55))
    )
    second = h.make_election("bundestagswahl-2021", units=(s_u1, s_u2))
    primary = h.make_election(
        "bundestagswahl-2021",
        units=(p_u1, p_u2),
        second_sources=(second,),
    )
    with pytest.raises(CheckFailureError) as exc_info:
        run_election_checks(primary, places_config=pl, party_registry=REG)
    msg = str(exc_info.value)
    assert "second_source" in msg
    assert "unit 1" in msg
    assert "primary 60 != second 65" in msg

    acc = (
        AcceptedCheck(
            election="bundestagswahl-2021",
            check="second_source",
            reason=BilingualText(
                "Known district revision: primary 60 vs second 65.",
                "Known district revision: primary 60 vs second 65.",
            ),
            differences=(
                AcceptedDifference("unit 1", "second_vote", "cdu", 60, 65),
                AcceptedDifference("unit 1", "second_vote", "spd", 40, 35),
                AcceptedDifference("unit 2", "second_vote", "cdu", 50, 45),
                AcceptedDifference("unit 2", "second_vote", "spd", 50, 55),
            ),
        ),
    )
    data = _prep(h, (primary,), pl, accepted=acc)
    det = get_election(data, h.invented_ars, "bundestagswahl-2021")
    _validate(wahlen_validator, "getElection", det)
    sec_chk = next(c for c in det["checks"] if c["name"] == "second_source")
    assert sec_chk["passed"] is False
    assert "primary 60 != second 65" in sec_chk["note"]
    assert "Known district revision" in sec_chk["note"]


def test_second_source_matches_renumbered_postal_units_and_residual_other_bucket(
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    opts_p = (
        h.make_option(1, "CDU"),
        h.make_option(2, "SPD"),
        h.make_option(3, "Übrige", kind="group"),
    )
    opts_s = (
        h.make_option(1, "CDU"),
        h.make_option(2, "SPD"),
        OptionRow(
            position=3,
            printed_name="Muster, Max",
            printed_short="EzB",
            kind="candidate",
            source_column="c3",
        ),
    )
    primary = h.make_election(
        "bundestagswahl-2021",
        contests=(ContestRow(kind="first_vote", position=1, options=opts_p),),
        units=(
            h.make_unit(
                "000001",
                contest_kind="first_vote",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 50), (2, 45), (3, 5)),
            ),
            h.make_unit(
                "901",
                kind="postal",
                contest_kind="first_vote",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=30,
                invalid=0,
                valid=30,
                votes=((1, 15), (2, 12), (3, 3)),
            ),
            h.make_unit(
                "902",
                kind="postal",
                contest_kind="first_vote",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=20,
                invalid=0,
                valid=20,
                votes=((1, 10), (2, 9), (3, 1)),
            ),
        ),
        second_sources=(
            h.make_election(
                "bundestagswahl-2021",
                contests=(ContestRow(kind="first_vote", position=1, options=opts_s),),
                units=(
                    h.make_unit(
                        "001",
                        contest_kind="first_vote",
                        postal_mode="separate",
                        entitled=200,
                        voters=100,
                        invalid=0,
                        valid=100,
                        votes=((1, 50), (2, 45), (3, 5)),
                    ),
                    h.make_unit(
                        "001",
                        kind="postal",
                        contest_kind="first_vote",
                        postal_mode=None,
                        entitled=0,
                        with_card=0,
                        voters=30,
                        invalid=0,
                        valid=30,
                        votes=((1, 15), (2, 12), (3, 3)),
                    ),
                    h.make_unit(
                        "002",
                        kind="postal",
                        contest_kind="first_vote",
                        postal_mode=None,
                        entitled=0,
                        with_card=0,
                        voters=20,
                        invalid=0,
                        valid=20,
                        votes=((1, 10), (2, 9), (3, 1)),
                    ),
                ),
            ),
        ),
    )
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is True


def test_uncomparable_second_source_is_reported_as_not_compared_with_reason(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    second_diff_basis = h.make_election(
        "europawahl-2024",
        kind="european",
        units=(
            h.make_unit(
                "1",
                contest_kind="single",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
            ),
        ),
        contests=(
            ContestRow(
                kind="single",
                position=1,
                options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
            ),
        ),
    )
    primary = h.make_election(
        "europawahl-2024",
        kind="european",
        contests=(
            ContestRow(
                kind="single",
                position=1,
                options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
            ),
        ),
        units=(
            h.make_unit(
                "1",
                contest_kind="single",
                postal_mode="included",
                entitled=200,
                voters=150,
                invalid=0,
                valid=150,
                votes=((1, 90), (2, 60)),
            ),
        ),
        second_sources=(second_diff_basis,),
    )
    data = _prep(h, (primary,), pl)
    det = get_election(data, h.invented_ars, "europawahl-2024")
    _validate(wahlen_validator, "getElection", det)
    sec = next(c for c in det["checks"] if c["name"] == "second_source")
    assert sec["passed"] is None
    assert sec["status"] == "not_compared"
    assert sec["note"].startswith("not compared:")
    assert "different counting basis" in sec["note"]
