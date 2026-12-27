"""One case for each edit of the second-source check that no test noticed.

The last review of the local sources changed the code line by line; thirteen
changes left every test green. Each case here turns red under one of them.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.checks import (
    AcceptedCheck,
    AcceptedDifference,
    CheckFailureError,
    run_election_checks,
)
from wahlen.checks_second import evaluate_second_sources
from wahlen.math_rules import inspect_anomalies, resolve_postal_basis
from wahlen.model import BilingualText, ContestRow, NoteRow
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit

REG = load_party_registry()
PLACES = parse_places_config(
    {
        "place": [
            {
                "slug": "a",
                "name": "A",
                "units": [
                    {
                        "elections": {"from": date(1990, 1, 1)},
                        "numbers": ["1"],
                        "evidence": {"de": "Beleg", "en": "Evidence"},
                    }
                ],
            }
        ]
    },
    "places.toml",
)


def _second_check(h: Any, primary: Any, *, registry: Any = REG, **kwargs: Any) -> Any:
    checks = run_election_checks(primary, places_config=PLACES, party_registry=registry, **kwargs)
    return next(c for c in checks if c.name == "second_source")


def _pair(h: Any, primary: dict[str, Any], second: dict[str, Any]) -> Any:
    """An election of one district, and a second source of one district."""
    other = h.make_election("w", **second)
    return h.make_election("w", second_sources=(other,), **primary)


def _contest(h: Any, kind: str, position: int, *names: str) -> ContestRow:
    return ContestRow(kind, position, tuple(h.make_option(i + 1, n) for i, n in enumerate(names)))


# --- Why nothing was compared is said in both languages ------------------------


def _unknown_basis(h: Any) -> Any:
    return _pair(
        h,
        {"units": (h.make_unit("1", postal_mode=None),)},
        {"units": (h.make_unit("1", postal_mode="included"),)},
    )


def _no_figures(h: Any) -> Any:
    empty = h.make_unit(
        "1",
        postal_mode="included",
        entitled=None,
        with_card=None,
        voters=None,
        invalid=None,
        valid=None,
        votes=(),
    )
    return _pair(
        h,
        {"units": (h.make_unit("1", postal_mode="included"),)},
        {"units": (empty,)},
    )


def _other_contests(h: Any, *second: tuple[str, int], both: bool = False) -> Any:
    contests = tuple(_contest(h, kind, pos, "CDU", "SPD") for kind, pos in second)
    unit = h.make_unit("1", postal_mode="included")
    rows = tuple(
        replace(unit.contests[0], contest_kind=kind, contest_position=pos) for kind, pos in second
    )
    if both:
        contests = (_contest(h, "second_vote", 1, "CDU", "SPD"), *contests)
        rows = (unit.contests[0], *rows)
    return _pair(
        h,
        {"units": (unit,)},
        {"contests": contests, "units": (replace(unit, contests=rows),)},
    )


@pytest.mark.parametrize(
    ("build", "de", "en"),
    [
        (_unknown_basis, "Briefwahl ist unklar", "counting basis is unstated"),
        (_no_figures, "keine vergleichbaren Zahlen", "no comparable figures"),
        (
            lambda h: _other_contests(h, ("first_vote", 1)),
            "keine gemeinsame Stimmart",
            "share no vote type",
        ),
        (
            lambda h: _other_contests(h, ("first_vote", 2), both=True),
            "fehlt in der Hauptquelle",
            "absent in the primary source",
        ),
        (
            lambda h: _other_contests(h, ("second_vote", 2)),
            "abweichende Position",
            "different contest position",
        ),
    ],
    ids=["unknown-basis", "no-figures", "no-shared-contest", "absent-in-primary", "position"],
)
def test_the_reason_is_stated_in_german_and_english(
    helpers: Any, build: Any, de: str, en: str
) -> None:
    check = _second_check(helpers, build(helpers))
    assert check.reason is not None, check.note
    assert de in check.reason.de
    assert en in check.reason.en


# --- An accepted difference keeps what was not compared -------------------------


def _differs_and_lacks_invalid(h: Any) -> Any:
    return _pair(
        h,
        {"units": (h.make_unit("1", postal_mode="included"),)},
        {
            "units": (
                h.make_unit("1", postal_mode="included", invalid=None, votes=((1, 61), (2, 57))),
            )
        },
    )


def test_a_red_comparison_carries_what_it_did_not_compare(helpers: Any) -> None:
    outcome = evaluate_second_sources(_differs_and_lacks_invalid(helpers), REG)
    assert outcome is not None and outcome.passed is False
    assert outcome.reason is not None
    assert "ungültige Stimmen" in outcome.reason.de


def test_an_accepted_difference_still_names_what_was_not_compared(helpers: Any) -> None:
    accepted = AcceptedCheck(
        election="w",
        check="second_source",
        reason=BilingualText(de="Nachzählung.", en="Recount."),
        differences=(
            AcceptedDifference("1", "second_vote", "cdu", 60, 61),
            AcceptedDifference("1", "second_vote", "spd", 58, 57),
        ),
    )
    check = _second_check(helpers, _differs_and_lacks_invalid(helpers), accepted_checks=(accepted,))
    assert check.reason is not None
    assert "Nachzählung." in check.reason.de
    assert "nicht verglichen (Angaben: ungültige Stimmen)" in check.reason.de
    assert "not compared (figures: invalid votes)" in check.reason.en


# --- Candidates, status, and parties of one source only -------------------------


def test_two_independents_are_not_one_sum_without_a_group_column(helpers: Any) -> None:
    registry = replace(REG, unaligned_labels=REG.unaligned_labels | {"Ada", "Ben", "Cem", "Dia"})

    def side(first: str, other: str) -> dict[str, Any]:
        contest = ContestRow(
            "first_vote",
            1,
            (
                helpers.make_option(1, first, kind="candidate"),
                helpers.make_option(2, other, kind="candidate"),
            ),
        )
        unit = helpers.make_unit("1", postal_mode="included", contest_kind="first_vote")
        return {"contests": (contest,), "units": (unit,)}

    with pytest.raises(CheckFailureError, match="candidate:"):
        _second_check(
            helpers,
            _pair(helpers, side("Ada", "Ben"), side("Cem", "Dia")),
            registry=registry,
        )


def test_a_preliminary_second_source_keeps_the_status_unstated(helpers: Any) -> None:
    unit = helpers.make_unit("1", postal_mode="included")
    total = helpers.make_unit("", kind="total", postal_mode="included")

    def second(name: str, status: str) -> Any:
        election = helpers.make_election("w", printed_totals=(total,))
        return replace(election, result_status=status, sources=(helpers.make_source(name),))

    primary = replace(
        helpers.make_election(
            "w",
            units=(unit,),
            second_sources=(second("src-a", "final"), second("src-b", "preliminary")),
        ),
        result_status="unstated",
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(primary,),
        places_config=PLACES,
        party_registry=REG,
    )
    detail = get_election(data, helpers.invented_ars, "w")
    assert detail["election"]["result_status"] == "unstated"


def test_a_party_only_the_second_source_has_is_named(helpers: Any) -> None:
    primary = helpers.make_unit("1", postal_mode="included", valid=None, votes=((1, 60),))
    second = helpers.make_unit("1", postal_mode="included", votes=((1, 60), (2, 58)))
    check = _second_check(
        helpers,
        _pair(
            helpers,
            {"contests": (_contest(helpers, "second_vote", 1, "CDU"),), "units": (primary,)},
            {"units": (second,)},
        ),
    )
    assert check.status == "partial"
    assert check.note is not None and "parties: spd" in check.note


@pytest.mark.parametrize(("spd_votes", "named"), [(0, False), (1, True)])
def test_a_party_one_source_lacks_is_named_only_with_a_vote(
    helpers: Any, spd_votes: int, named: bool
) -> None:
    primary = helpers.make_unit(
        "1", postal_mode="included", voters=62, valid=None, votes=((1, 60), (2, spd_votes))
    )
    second = helpers.make_unit("1", postal_mode="included", voters=62, valid=None, votes=((1, 60),))
    check = _second_check(
        helpers,
        _pair(
            helpers,
            {"units": (primary,)},
            {"contests": (_contest(helpers, "second_vote", 1, "CDU"),), "units": (second,)},
        ),
    )
    assert check.passed is True
    assert ("parties: spd" in (check.note or "")) is named


def test_an_inactive_unknown_option_of_the_primary_is_not_looked_up(helpers: Any) -> None:
    contest = _contest(helpers, "second_vote", 1, "CDU", "SPD", "Liste ohne Stimmen")
    unit = helpers.make_unit("1", postal_mode="included", votes=((1, 60), (2, 58), (3, 0)))
    check = _second_check(
        helpers,
        _pair(
            helpers,
            {"contests": (contest,), "units": (unit,)},
            {"units": (helpers.make_unit("1", postal_mode="included"),)},
        ),
    )
    assert check.passed is True


# --- Postal districts that must not enter a sum ---------------------------------


@pytest.mark.parametrize("note", ["joint_postal_district", "unlinked_postal_district"])
@pytest.mark.parametrize(
    ("kind", "mode"),
    [("ballot_box", None), ("ballot_box", "included"), ("municipality_part", None)],
)
def test_a_postal_district_shared_with_others_is_not_added(
    helpers: Any, note: str, kind: str, mode: str | None
) -> None:
    anomalies = inspect_anomalies((NoteRow(code=note, message="x", source_ref="p:1"),), ())
    assert anomalies.has_joint_postal or anomalies.has_other_municipality_postal
    district = helpers.make_unit("1", kind=kind, postal_mode=mode)
    postal = helpers.make_unit("9", kind="postal", postal_mode=None)
    resolved = resolve_postal_basis((district, postal), anomalies, municipality=True)
    assert resolved.units == (district,)
