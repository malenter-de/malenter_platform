"""The totals check, on tables built directly."""

from __future__ import annotations

import pytest

from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.forms import RULES
from malenter.reading import Column, Row, Table, Unit
from malenter.statement_checks import check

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
        verdict = check(table(statement, table_rows(statement)), profile=SCHLESWIG_HOLSTEIN)
        assert (verdict.status, verdict.findings, verdict.missing) == ("exact", [], [])


def test_a_euro_off_in_a_sum_of_nine_is_rounding(table_rows) -> None:
    rows = table_rows("result")
    rows[3][0] += 1

    verdict = check(table("result", rows), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "rounding"
    [finding] = verdict.findings
    assert (finding.row, finding.column, finding.printed - finding.computed) == (10, 4, -1)
    assert finding.rounding


def test_rounding_has_a_limit(table_rows) -> None:
    rows = table_rows("result")
    rows[19][2] -= 2  # a difference of two rows: at most a euro of rounding

    verdict = check(table("result", rows), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "failed"
    # Row 19 is printed two euros short, so row 23, which adds it, no longer holds.
    assert [(f.row, f.column, f.rounding) for f in verdict.findings] == [
        (19, 6, False),
        (23, 6, False),
    ]


def test_a_missing_row_makes_the_table_incomplete(table_rows) -> None:
    rows = table_rows("financial")
    del rows[12]

    verdict = check(table("financial", rows), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "incomplete"
    assert verdict.missing == ["rows [12] for row 16"]


def test_a_problem_found_while_reading_makes_the_table_incomplete(table_rows) -> None:
    read = table("result", table_rows("result"))
    read.problems.append("row 4: no amount in column [5]")

    assert check(read, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_the_financing_rows_are_checked_where_they_are_printed(table_rows) -> None:
    rows = table_rows("financial")
    rows.update({37: [500] * 7, 38: [20] * 7, 39: [0] * 7})
    rows.update({40: [100] * 7, 41: [0] * 7, 42: [20] * 7, 43: [400] * 7})
    assert check(table("financial", rows), profile=SCHLESWIG_HOLSTEIN).status == "exact"

    rows[43] = [410] * 7
    assert check(table("financial", rows), profile=SCHLESWIG_HOLSTEIN).status == "failed"

    del rows[39]
    assert check(table("financial", rows), profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_every_total_is_a_row_of_its_form() -> None:
    assert SCHLESWIG_HOLSTEIN.totals("result") == {10, 18, 19, 22, 23, 26}
    assert SCHLESWIG_HOLSTEIN.totals("financial") == {9, 16, 17, 26, 34, 35, 36, 43}
    for rules in RULES.values():
        for rule in rules:
            assert rule.total not in rule.terms
            assert rule.tolerance == (len(rule.terms) + 1) // 2


def four_column_table(
    statement: str,
    rows: dict[int, list[int | None]],
    *,
    overall: bool = False,
) -> Table:
    """Return a four-column supplementary table built directly from rows."""
    parts = ("previous", "more", "less", "new")
    columns = [Column(4 + i, "plan", 2026, 0.0, part) for i, part in enumerate(parts)]
    unit = Unit("", None, None, "") if overall else Unit("Budgetgruppe", "1201", None, "Test")
    result = Table(statement, 2026, unit, [], columns, supplement=1, overall=overall)
    result.rows = {
        n: Row(
            n,
            1,
            amounts={4 + c: v for c, v in enumerate(values) if v is not None},
        )
        for n, values in rows.items()
    }
    return result


def test_four_column_horizontal_mismatch_fails_and_names_row_and_column(four_column_rows) -> None:
    rows = four_column_rows("result", overall=False)
    # Break row 1 horizontally (previous + more != new) while keeping vertical totals untouched
    # by altering column 5 (`more`) by 500.
    assert rows[1][1] is not None
    rows[1][1] += 500

    verdict = check(four_column_table("result", rows), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "failed"
    assert [(f.row, f.column, f.source, f.rounding) for f in verdict.findings] == [
        (1, 7, "supplement", False)
    ]


def test_four_column_vertical_mismatch_on_previous_or_new_fails(four_column_rows) -> None:
    rows = four_column_rows("result", overall=True, variant=25)
    # Break row 25 (`new`) vertically AND keep horizontal check consistent by adjusting `more`.
    rows[25][3] = (rows[25][3] or 0) + 1000
    diff = (rows[25][3] or 0) - (rows[25][0] or 0)
    rows[25][1] = diff if diff > 0 else None
    rows[25][2] = -diff if diff < 0 else None

    verdict = check(four_column_table("result", rows, overall=True), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "failed"
    assert [(f.row, f.column, f.source) for f in verdict.findings] == [(25, 7, "rows")]


def test_overall_result_row_25_subtracts_row_23_and_adds_row_24(four_column_rows) -> None:
    rows = four_column_rows("result", overall=True, variant=25)
    # Verify non-zero row 23 (account group 59, subtracted) and row 24 (account group 49, added).
    assert rows[23][0] != 0 and rows[24][0] != 0
    assert rows[25][0] == (rows[22][0] or 0) - (rows[23][0] or 0) + (rows[24][0] or 0)
    assert (
        check(four_column_table("result", rows, overall=True), profile=SCHLESWIG_HOLSTEIN).status
        == "exact"
    )


def test_four_column_unchanged_row_off_by_one_fails(four_column_rows) -> None:
    rows = four_column_rows("result", overall=False)
    # Row 3 has neither `more` nor `less`; a 1-euro difference cannot be rounding.
    assert rows[3][1] is None and rows[3][2] is None
    rows[3][3] = (rows[3][0] or 0) + 1
    # Adjust total rows vertically so only the horizontal finding appears.
    for total_row in (10, 19, 23, 26):
        rows[total_row][3] = (rows[total_row][3] or 0) + 1
        diff = (rows[total_row][3] or 0) - (rows[total_row][0] or 0)
        rows[total_row][1] = diff if diff > 0 else None
        rows[total_row][2] = -diff if diff < 0 else None

    verdict = check(four_column_table("result", rows), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "failed"
    assert [(f.row, f.column, f.source, f.rounding) for f in verdict.findings] == [
        (3, 7, "supplement", False)
    ]


def three_line_table(rows: dict[int, list[tuple[int, int | None, int]]]) -> Table:
    """Return a three-line supplementary financial table built directly."""
    columns: list[Column] = []
    specs = [
        ("plan", 2025),
        ("commitment", 2025),
        ("plan", 2026),
        ("plan", 2027),
        ("plan", 2028),
    ]
    for slot, (kind, year) in enumerate(specs):
        base = 4 + 3 * slot
        for offset, part in enumerate(("previous", "change", "new")):
            columns.append(Column(base + offset, kind, year, 0.0, part))
    result = Table(
        "financial", 2025, Unit("Budgetgruppe", "1201", "1.1.1", "Test"), [], columns, supplement=1
    )
    for n, triples in rows.items():
        amounts: dict[int, int] = {}
        for slot, (prev, change, new) in enumerate(triples):
            base = 4 + 3 * slot
            amounts[base] = prev
            if change is not None:
                amounts[base + 1] = change
            amounts[base + 2] = new
        result.rows[n] = Row(n, 1, amounts=amounts)
    return result


def test_three_line_horizontal_mismatch_fails_and_names_row_and_column(three_line_rows) -> None:
    rows = three_line_rows()
    prev, change, new = rows[29][1]
    assert change is not None
    rows[29][1] = (prev, change + 500, new)

    verdict = check(three_line_table(rows), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "failed"
    assert [(f.row, f.column, f.source, f.rounding) for f in verdict.findings] == [
        (29, 9, "supplement", False)
    ]


def test_three_line_missing_change_passes_when_equal_and_fails_when_different(
    three_line_rows,
) -> None:
    rows = three_line_rows(omit_unchanged=True)
    assert check(three_line_table(rows), profile=SCHLESWIG_HOLSTEIN).status == "exact"

    # With `change` absent, a 1-euro difference between previous and new fails.
    prev, change, new = rows[12][0]
    assert change is None
    rows[12][0] = (prev, None, new + 1)
    for total_row, delta in ((16, 1), (17, -1), (36, -1)):
        p, c, n = rows[total_row][0]
        rows[total_row][0] = (p, (c or 0) + delta, n + delta)

    verdict = check(three_line_table(rows), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "failed"
    assert [(f.row, f.column, f.source, f.rounding) for f in verdict.findings] == [
        (12, 6, "supplement", False)
    ]


def test_three_line_change_off_by_one_is_rounding(three_line_rows) -> None:
    rows = three_line_rows()
    prev, change, new = rows[29][0]
    assert change is not None
    rows[29][0] = (prev, change + 1, new)

    verdict = check(three_line_table(rows), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "rounding"
    assert [(f.row, f.column, f.source, f.rounding) for f in verdict.findings] == [
        (29, 6, "supplement", True)
    ]


def test_partial_result_plan_27_row_variant_subtracts_row_18(four_column_rows) -> None:
    rows = four_column_rows("result", overall=False, variant=27)
    assert rows[18][0] is not None and rows[18][0] != 0
    assert (
        check(four_column_table("result", rows, overall=False), profile=SCHLESWIG_HOLSTEIN).status
        == "exact"
    )

    rows[19][3] = (rows[19][3] or 0) + 500
    diff = (rows[19][3] or 0) - (rows[19][0] or 0)
    rows[19][1] = diff if diff > 0 else None
    rows[19][2] = -diff if diff < 0 else None
    verdict = check(four_column_table("result", rows, overall=False), profile=SCHLESWIG_HOLSTEIN)
    assert verdict.status == "failed"
    assert any(f.row == 19 and f.column == 7 and f.source == "rows" for f in verdict.findings)


def test_missing_total_and_component_row_lists_both_rows(table_rows) -> None:
    rows = table_rows("result")
    del rows[3]
    del rows[10]

    verdict = check(table("result", rows), profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "incomplete"
    assert "rows [10, 3] for row 10" in verdict.missing


def test_check_verdict_follows_handed_profile_rules_when_rule_differs(table_rows) -> None:
    """M1: checking a table with a profile whose total rule differs yields the differing verdict."""
    from dataclasses import replace

    from haushaltsrecht import SCHLESWIG_HOLSTEIN
    from haushaltsrecht.forms import Rule

    rows = table_rows("result")
    tbl = table("result", rows)
    assert check(tbl, profile=SCHLESWIG_HOLSTEIN).status == "exact"

    # Under this custom profile, row 10 must equal only row 1 (not rows 1..9).
    custom_profile = replace(
        SCHLESWIG_HOLSTEIN,
        form_rules={"result": (Rule(10, (1,)),), "financial": ()},
    )
    verdict = check(tbl, profile=custom_profile)
    assert verdict.status == "failed"
    assert any(f.row == 10 and f.source == "rows" for f in verdict.findings)
