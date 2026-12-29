"""Regression and guard tests for round-2 review findings of ``wa-history-mirrors``."""

from __future__ import annotations

import pytest

from wahlen._references_notes import ballots_voters_mismatch_reason
from wahlen.model import NoteRow

pytestmark = pytest.mark.unit


def test_ballots_voters_mismatch_counts_distinct_rows_and_does_not_sum_across_contests() -> None:
    """Finding 4: multi-contest mismatches count distinct rows and never add ballots across votes."""
    two_rows_both_votes = (
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (325) = 330 differs from voters (400) by -70 (first_vote)",
            "btw80.csv:line 10",
        ),
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (325) = 330 differs from voters (400) by -70 (second_vote)",
            "btw80.csv:line 10",
        ),
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (385) = 390 differs from voters (400) by -10 (first_vote)",
            "btw80.csv:line 11",
        ),
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (385) = 390 differs from voters (400) by -10 (second_vote)",
            "btw80.csv:line 11",
        ),
    )
    multi = ballots_voters_mismatch_reason(two_rows_both_votes)
    assert multi is not None
    assert "In 2 Zeilen" in multi.de
    assert "In 2 rows" in multi.en
    assert "160" not in multi.de and "160" not in multi.en
    assert "Erststimmen" in multi.de and "Zweitstimmen" in multi.de
    assert "first votes" in multi.en and "second votes" in multi.en
    assert "80" in multi.de and "80" in multi.en

    single_contest = (
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (325) = 330 differs from voters (400) by -70 (first_vote)",
            "btw80.csv:line 10",
        ),
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (385) = 390 differs from voters (400) by -10 (first_vote)",
            "btw80.csv:line 11",
        ),
    )
    one = ballots_voters_mismatch_reason(single_contest)
    assert one is not None
    assert "In 2 Zeilen" in one.de and "Erststimmen" in one.de and "80" in one.de
    assert "In 2 rows" in one.en and "first votes" in one.en and "80" in one.en
