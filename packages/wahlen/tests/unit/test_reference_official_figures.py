"""Every figure of ``reference_official_total`` is compared, and only declared differences pass."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from election_files import ContestKind
from wahlen.checks import AcceptedCheck, AcceptedDifference, CheckFailureError, run_election_checks
from wahlen.checks_reference import (
    ReferenceOfficialCheckOutcome,
    evaluate_reference_official_totals,
)
from wahlen.model import BilingualText
from wahlen.references import ReferenceOptionInput, ReferenceTotalInput
from wahlen.verified_sources import merge_election_references

from .test_reference_official_checks import _make_election, _make_ref, _places, _registry

pytestmark = pytest.mark.unit

_Contest = tuple[ContestKind, int, int, int, int, dict[str, int]]
_SLUG = "bundestagswahl-1987"
_DATE = date(1987, 1, 25)
_VOTES = {"ALP": 350, "BVP": 240}


def _ref(source_key: str, *contests: _Contest) -> ReferenceTotalInput:
    return _make_ref(
        source_key=source_key,
        filename=f"{source_key}.zip",
        election_kind="federal",
        election_date=_DATE,
        contests=contests,
    )


def _with_extra_option(
    ref: ReferenceTotalInput, option: ReferenceOptionInput
) -> ReferenceTotalInput:
    contest = ref.contests[0]
    basis = contest.bases[0]
    return replace(
        ref,
        contests=(
            replace(contest, bases=(replace(basis, options=(*basis.options, option)),)),
            *ref.contests[1:],
        ),
    )


def _compare(
    summed: ReferenceTotalInput, official: ReferenceTotalInput
) -> ReferenceOfficialCheckOutcome:
    outcome = evaluate_reference_official_totals(
        (summed,),
        party_registry=_registry(),
        official_totals={},
        official_references=(official,),
    )
    assert outcome is not None
    return outcome


def _run(
    summed: ReferenceTotalInput,
    official: ReferenceTotalInput,
    *differences: AcceptedDifference,
) -> None:
    run_election_checks(
        _make_election(
            slug=_SLUG,
            election_kind="federal",
            election_date=_DATE,
            references=(summed,),
            official_reference_checks=(official,),
        ),
        places_config=_places(),
        party_registry=_registry(),
        accepted_checks=(
            AcceptedCheck(
                election=_SLUG,
                check="reference_official_total",
                reason=BilingualText(de="Grund", en="Reason"),
                differences=differences,
            ),
        ),
        official_totals={},
    )


@pytest.mark.parametrize(
    ("position", "name"), [(0, "entitled"), (1, "voters"), (2, "invalid"), (3, "valid")]
)
def test_each_turnout_figure_is_compared(position: int, name: str) -> None:
    figures = [1000, 600, 10, 590]
    other = list(figures)
    other[position] += 1
    outcome = _compare(
        _ref("sum", ("second_vote", figures[0], figures[1], figures[2], figures[3], _VOTES)),
        _ref("official", ("second_vote", other[0], other[1], other[2], other[3], _VOTES)),
    )
    assert outcome.status == "failed"
    assert [(d.field, d.primary, d.second) for d in outcome.diffs] == [
        (name, figures[position], other[position])
    ]


def test_votes_for_independents_are_compared() -> None:
    base = _ref("sum", ("first_vote", 1000, 600, 10, 595, _VOTES))
    official = replace(base, source_key="official", filename="official.zip")
    outcome = _compare(
        _with_extra_option(base, ReferenceOptionInput(3, "Einzel", "Einzel", "independent", 5)),
        _with_extra_option(official, ReferenceOptionInput(3, "Einzel", "Einzel", "independent", 7)),
    )
    assert outcome.status == "failed"
    assert [(d.field, d.primary, d.second) for d in outcome.diffs] == [("independent", 5, 7)]


def test_contest_missing_from_the_official_table_fails_and_cannot_be_accepted() -> None:
    summed = _ref(
        "sum",
        ("first_vote", 1000, 600, 10, 590, _VOTES),
        ("second_vote", 1000, 600, 10, 590, _VOTES),
    )
    official = _ref("official", ("second_vote", 1000, 600, 10, 590, {"ALP": 351, "BVP": 239}))
    outcome = _compare(summed, official)
    assert outcome.status == "failed"
    assert outcome.note is not None
    assert "first_vote" in outcome.note
    with pytest.raises(CheckFailureError):
        _run(
            summed,
            official,
            *(
                AcceptedDifference(
                    unit="000000000000",
                    contest="second_vote",
                    field=field,
                    primary=primary,
                    second=second,
                    source="official",
                )
                for field, primary, second in (("alp", 350, 351), ("bvp", 240, 239))
            ),
        )


def test_acceptance_without_declared_differences_is_refused() -> None:
    summed = _ref("sum", ("second_vote", 1000, 600, 10, 590, _VOTES))
    official = _ref("official", ("second_vote", 1000, 600, 10, 590, {"ALP": 1, "BVP": 589}))
    with pytest.raises(CheckFailureError, match="must declare every differing"):
        _run(summed, official)


def test_read_error_of_a_reference_source_is_kept() -> None:
    refs, checks, error = merge_election_references((), None, [((), "row 999 not found")])
    assert (refs, checks, error) == ((), (), "row 999 not found")
