"""The reading passes the platform's own statement check, or fails it for cause."""

from __future__ import annotations

from pathlib import Path

import pytest

from _answer import answer, write
from haushaltsrecht import get_state_profile
from kslplus.statements import read_statement
from malenter.statement_checks import check

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("supplement", [None, 1])
def test_totals_and_accounts_add_up_to_the_cent(tmp_path: Path, supplement: int | None) -> None:
    reading = read_statement(
        write(tmp_path / "answer.json", answer()),
        kind="budget_plan" if supplement is None else "supplementary_budget",
        year=2026,
        supplement=supplement,
    )
    verdict = check(reading.tables[0], profile=get_state_profile("SH"))
    assert (verdict.status, verdict.findings, verdict.missing) == ("exact", [], [])


@pytest.mark.parametrize("row", [13, 10])
def test_a_cent_too_much_fails(tmp_path: Path, row: int) -> None:
    content = answer()
    content["zeilen"][row - 1]["ansatzPj"] += 0.01
    reading = read_statement(
        write(tmp_path / "answer.json", content), kind="budget_plan", year=2026
    )
    verdict = check(reading.tables[0], profile=get_state_profile("SH"))
    assert verdict.status == "failed"
    assert row in {finding.row for finding in verdict.findings}
