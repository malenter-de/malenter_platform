"""The printed totals of a partial plan, recomputed from its rows.

Every total row of the model forms is a sum or a difference of other rows,
the same in every column; a row broken into items (accounts or products)
is also the sum of its items, a blank cell of an item counting as zero. A table passes when each printed total equals
the recomputed one. Amounts are kept in cents and printed in whole euros, so a
sum of rounded amounts may differ from the rounded sum by up to half a euro
per term; such a difference is reported as rounding, not as an error.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from budget_pdf.forms import rules
from budget_pdf.plans import Column, Item, Row, SubRow, Table


@dataclass(frozen=True)
class Finding:
    """One printed total that differs from the recomputed one.

    `source` says what the total was recomputed from: `rows` for a total row
    of the model form, `items` for a row and the items below it.
    """

    row: int
    column: int
    printed: int
    computed: int
    tolerance: int
    source: str = "rows"

    @property
    def rounding(self) -> bool:
        """Whether rounding explains the difference."""
        return abs(self.printed - self.computed) <= self.tolerance


@dataclass
class Verdict:
    """What the check found in one table.

    `status` is `exact` when every total holds to the euro, `rounding` when
    the only differences are within what rounding explains, `failed` when a
    total is wrong, and `incomplete` when a row or amount the totals need was
    not read, or the table has problems of its own.
    """

    status: str
    findings: list[Finding] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def _check_supplement(table: Table, findings: list[Finding], missing: list[str]) -> None:
    """Check previous + more - less = new or previous + change = new per row."""
    parts = [column.part for column in table.columns]
    if parts == ["previous", "more", "less", "new"]:
        prev_col, more_col, less_col, new_col = table.columns
        for row in table.rows.values():
            prev = row.amounts.get(prev_col.number)
            new = row.amounts.get(new_col.number)
            if prev is None:
                missing.append(f"column {prev_col.number} for row {row.number}")
            if new is None:
                missing.append(f"column {new_col.number} for row {row.number}")
            if prev is None or new is None:
                continue
            has_more = more_col.number in row.amounts
            has_less = less_col.number in row.amounts
            more = row.amounts.get(more_col.number, 0)
            less = row.amounts.get(less_col.number, 0)
            computed = prev + more - less
            if computed != new:
                terms = 1 + int(has_more) + int(has_less)
                tolerance = 0 if terms == 1 else (terms + 1) // 2
                findings.append(
                    Finding(row.number, new_col.number, new, computed, tolerance, "supplement")
                )
        return
    if (
        len(table.columns) >= 3
        and len(table.columns) % 3 == 0
        and all(
            parts[i : i + 3] == ["previous", "change", "new"]
            for i in range(0, len(table.columns), 3)
        )
    ):
        for i in range(0, len(table.columns), 3):
            prev_col, change_col, new_col = table.columns[i : i + 3]
            for row in table.rows.values():
                prev = row.amounts.get(prev_col.number)
                new = row.amounts.get(new_col.number)
                if prev is None:
                    missing.append(f"column {prev_col.number} for row {row.number}")
                if new is None:
                    missing.append(f"column {new_col.number} for row {row.number}")
                if prev is None or new is None:
                    continue
                has_change = change_col.number in row.amounts
                change = row.amounts.get(change_col.number, 0)
                computed = prev + change
                if computed != new:
                    tolerance = 1 if has_change else 0
                    findings.append(
                        Finding(row.number, new_col.number, new, computed, tolerance, "supplement")
                    )
        return
    missing.append("unknown supplementary columns")


def _cell_value(entry: Row | SubRow | Item, column: Column) -> int | None:
    """Return an entry's amount in `column`, treating an explicit dash in carryover as zero."""
    if column.number in entry.amounts:
        return entry.amounts[column.number]
    if column.kind == "carryover" and column.number in entry.dashes:
        return 0
    return None


def _check_accounts_subrows(
    table: Table,
    vertical_columns: list[Column],
    findings: list[Finding],
    missing: list[str],
) -> None:
    """Check `35a + 35b = 35c` where third-party cash-flow subrows are printed."""
    if "35c" not in table.subrows:
        return
    absent = [code for code in ("35a", "35b") if code not in table.subrows]
    if absent:
        missing.append(f"rows {absent} for row 35c")
        return
    for column in vertical_columns:
        v_a = _cell_value(table.subrows["35a"], column)
        v_b = _cell_value(table.subrows["35b"], column)
        v_c = _cell_value(table.subrows["35c"], column)
        if v_c is None:
            if column.kind == "carryover":
                continue
            missing.append(f"column {column.number} for row 35c")
            continue
        if v_a is None or v_b is None:
            missing.append(f"column {column.number} for row 35c")
            continue
        computed = v_a + v_b
        if computed != v_c:
            findings.append(Finding(35, column.number, v_c, computed, 0, "subrows"))


def _check_comparison(table: Table, findings: list[Finding], missing: list[str]) -> None:
    """Check the printed comparison column of an annual accounts table in cents.

    Ergebnisrechnung prints `plan - actual` (Ansatz minus Ist); Finanzrechnung
    prints `actual - plan` (Ist minus Ansatz). Rows 45..48 of Finanzrechnung
    leave the comparison column blank.
    """
    comp_col = table.comparison_column
    plan_col = next((c for c in table.columns if c.kind == "plan" and c.year == table.year), None)
    actual_col = next(
        (c for c in table.columns if c.kind == "result" and c.year == table.year), None
    )
    if comp_col is None or plan_col is None or actual_col is None:
        missing.append("comparison, plan or actual column")
        return

    def expected(plan_val: int, actual_val: int) -> int:
        return plan_val - actual_val if table.statement == "result" else actual_val - plan_val

    for row in table.rows.values():
        if row.comparison is None:
            if table.statement == "financial" and row.number >= 45:
                continue
            missing.append(f"column {comp_col} for row {row.number}")
            continue
        plan_val = row.amounts.get(plan_col.number)
        actual_val = row.amounts.get(actual_col.number)
        if plan_val is None or actual_val is None:
            continue
        comp_expected = expected(plan_val, actual_val)
        if row.comparison != comp_expected:
            findings.append(
                Finding(row.number, comp_col, row.comparison, comp_expected, 0, "comparison")
            )
        for item in row.items:
            if item.comparison is None:
                continue
            i_plan = item.amounts.get(plan_col.number, 0)
            i_actual = item.amounts.get(actual_col.number, 0)
            i_expected = expected(i_plan, i_actual)
            if item.comparison != i_expected:
                findings.append(
                    Finding(row.number, comp_col, item.comparison, i_expected, 0, "comparison")
                )
    for subrow in table.subrows.values():
        if subrow.comparison is None:
            continue
        s_plan = subrow.amounts.get(plan_col.number)
        s_actual = subrow.amounts.get(actual_col.number)
        if s_plan is None or s_actual is None:
            continue
        s_expected = expected(s_plan, s_actual)
        if subrow.comparison != s_expected:
            findings.append(Finding(35, comp_col, subrow.comparison, s_expected, 0, "comparison"))


def check(table: Table) -> Verdict:
    """Recompute every total of a table and compare it with the printed one."""
    findings: list[Finding] = []
    missing: list[str] = []
    vertical_columns: list[Column] = (
        table.columns
        if table.supplement is None
        else [column for column in table.columns if column.part in ("previous", "new")]
    )
    active_rules = rules(
        table.statement, overall=table.overall, accounts=table.accounts, rows=table.rows
    )
    total_numbers = {r.total for r in active_rules}
    allow_omitted_components = table.accounts and table.statement == "financial"
    for rule in active_rules:
        if rule.optional and rule.total not in table.rows:
            continue
        if rule.total not in table.rows:
            missing.append(f"rows {[rule.total]} for row {rule.total}")
            continue
        if allow_omitted_components:
            absent = [n for n in rule.terms if n in total_numbers and n not in table.rows]
        else:
            absent = [n for n in rule.terms if n not in table.rows]
        if absent:
            missing.append(f"rows {absent} for row {rule.total}")
            continue
        tolerance = 0 if table.cents else rule.tolerance
        for column in vertical_columns:
            total_val = _cell_value(table.rows[rule.total], column)
            if total_val is None:
                if table.accounts and column.kind == "carryover":
                    continue
                missing.append(f"column {column.number} for row {rule.total}")
                continue
            values: dict[int, int] = {}
            missing_col = False
            for n in rule.terms:
                if n not in table.rows:
                    values[n] = 0
                    continue
                val = _cell_value(table.rows[n], column)
                if val is None:
                    missing_col = True
                    break
                values[n] = val
            if missing_col:
                missing.append(f"column {column.number} for row {rule.total}")
                continue
            computed = sum(values[n] for n in rule.plus) - sum(values[n] for n in rule.minus)
            if (
                table.accounts
                and table.statement == "financial"
                and rule.total == 36
                and "35c" in table.subrows
            ):
                sub_val = _cell_value(table.subrows["35c"], column)
                if sub_val is None:
                    missing.append(f"column {column.number} for row 36")
                    continue
                computed += sub_val
            if computed != total_val:
                findings.append(Finding(rule.total, column.number, total_val, computed, tolerance))
    if table.accounts and table.statement == "financial":
        _check_accounts_subrows(table, vertical_columns, findings, missing)
    for row in table.rows.values():
        if not row.items:
            continue
        tolerance = 0 if table.cents else (len(row.items) + 1) // 2
        negated = table.accounts and row.operator == "-"
        for column in vertical_columns:
            printed = _cell_value(row, column)
            if printed is None:
                continue
            item_sum = sum(_cell_value(item, column) or 0 for item in row.items)
            computed = -item_sum if negated else item_sum
            if computed != printed:
                findings.append(
                    Finding(row.number, column.number, printed, computed, tolerance, "items")
                )
    if table.accounts:
        _check_comparison(table, findings, missing)
    if table.supplement is not None:
        _check_supplement(table, findings, missing)
    missing = list(dict.fromkeys(missing))
    if missing or table.problems:
        status = "incomplete"
    elif any(not f.rounding for f in findings):
        status = "failed"
    else:
        status = "rounding" if findings else "exact"
    return Verdict(status, findings, missing)
