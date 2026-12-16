"""The totals check, on tables built directly."""

from __future__ import annotations

import pytest

from budget_pdf.checks import check
from budget_pdf.forms import RULES, totals
from budget_pdf.plans import Column, Row, Table, Unit

pytestmark = pytest.mark.unit


def table(statement: str, rows: dict[int, list[int]]) -> Table:
    """Return a table of the given rows, one column per amount."""
    width = len(next(iter(rows.values())))
    columns = [Column(4 + c, "plan", 2026, 0.0) for c in range(width)]
    result = Table(statement, 2026, Unit("Produkt", "11100", None, "Test"), [], columns)
    result.rows = {
        n: Row(n, 1, amounts={4 + c: v for c, v in enumerate(values)}) for n, values in rows.items()
    }
    return result


def test_a_table_whose_totals_hold_is_exact(table_rows) -> None:
    for statement in RULES:
        verdict = check(table(statement, table_rows(statement)))
        assert (verdict.status, verdict.findings, verdict.missing) == ("exact", [], [])


def test_a_euro_off_in_a_sum_of_nine_is_rounding(table_rows) -> None:
    rows = table_rows("result")
    rows[3][0] += 1

    verdict = check(table("result", rows))

    assert verdict.status == "rounding"
    [finding] = verdict.findings
    assert (finding.row, finding.column, finding.printed - finding.computed) == (10, 4, -1)
    assert finding.rounding


def test_rounding_has_a_limit(table_rows) -> None:
    rows = table_rows("result")
    rows[19][2] -= 2  # a difference of two rows: at most a euro of rounding

    verdict = check(table("result", rows))

    assert verdict.status == "failed"
    # Row 19 is printed two euros short, so row 23, which adds it, no longer holds.
    assert [(f.row, f.column, f.rounding) for f in verdict.findings] == [
        (19, 6, False),
        (23, 6, False),
    ]


def test_a_missing_row_makes_the_table_incomplete(table_rows) -> None:
    rows = table_rows("financial")
    del rows[12]

    verdict = check(table("financial", rows))

    assert verdict.status == "incomplete"
    assert verdict.missing == ["rows [12] for row 16"]


def test_a_problem_found_while_reading_makes_the_table_incomplete(table_rows) -> None:
    read = table("result", table_rows("result"))
    read.problems.append("row 4: no amount in column [5]")

    assert check(read).status == "incomplete"


def test_the_financing_rows_are_checked_where_they_are_printed(table_rows) -> None:
    rows = table_rows("financial")
    rows.update({37: [500] * 7, 38: [20] * 7, 39: [0] * 7})
    rows.update({40: [100] * 7, 41: [0] * 7, 42: [20] * 7, 43: [400] * 7})
    assert check(table("financial", rows)).status == "exact"

    rows[43] = [410] * 7
    assert check(table("financial", rows)).status == "failed"

    del rows[39]
    assert check(table("financial", rows)).status == "incomplete"


def test_every_total_is_a_row_of_its_form() -> None:
    assert totals("result") == {10, 18, 19, 22, 23, 26}
    assert totals("financial") == {9, 16, 17, 26, 34, 35, 36, 43}
    for rules in RULES.values():
        for rule in rules:
            assert rule.total not in rule.terms
            assert rule.tolerance == (len(rule.terms) + 1) // 2
