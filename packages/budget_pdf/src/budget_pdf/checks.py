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

from budget_pdf.plans import Column, Item, Row, SubRow, Table
from haushaltsrecht import SCHLESWIG_HOLSTEIN, StateProfile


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


def _cell_value(
    entry: Row | SubRow | Item,
    column: Column,
    *,
    blank_commitment: bool = False,
    blank_empty_row: bool = False,
) -> int | None:
    """Return an entry's amount in `column`, treating explicit dashes or allowed blanks as zero."""
    if column.number in entry.amounts:
        return entry.amounts[column.number]
    if column.kind == "carryover" and column.number in entry.dashes:
        return 0
    if blank_commitment and column.kind == "commitment":
        return 0
    if blank_empty_row and isinstance(entry, Row) and not entry.amounts:
        return 0
    return None


def _check_financial_subrows(
    table: Table,
    vertical_columns: list[Column],
    findings: list[Finding],
    missing: list[str],
    *,
    profile: StateProfile = SCHLESWIG_HOLSTEIN,
) -> None:
    """Check third-party funds sub-row arithmetic (e.g. ``35a +/- 35b = 35c``) where printed."""
    triplets = profile.financial_subrow_triplets(accounts=table.accounts)
    investing_row = profile.overall_financial.investing
    for in_code, out_code, net_code, signed_out in triplets:
        if net_code not in table.subrows:
            continue
        net_row = table.subrows[net_code]
        if not net_row.amounts and not net_row.dashes:
            continue
        absent = [code for code in (in_code, out_code) if code not in table.subrows]
        if absent:
            missing.append(f"rows {absent} for row {net_code}")
            continue
        tolerance = 0 if table.cents else 1
        for column in vertical_columns:
            v_a = _cell_value(table.subrows[in_code], column, blank_commitment=table.bare_plan)
            v_b = _cell_value(table.subrows[out_code], column, blank_commitment=table.bare_plan)
            v_c = _cell_value(net_row, column, blank_commitment=table.bare_plan)
            if v_c is None:
                if column.kind == "carryover":
                    continue
                missing.append(f"column {column.number} for row {net_code}")
                continue
            if v_a is None or v_b is None:
                missing.append(f"column {column.number} for row {net_code}")
                continue
            computed = v_a + v_b if signed_out else v_a - v_b
            if computed != v_c:
                findings.append(
                    Finding(investing_row, column.number, v_c, computed, tolerance, "subrows")
                )


def _check_comparison(
    table: Table,
    findings: list[Finding],
    missing: list[str],
    *,
    profile: StateProfile = SCHLESWIG_HOLSTEIN,
) -> None:
    """Check the printed comparison column of an annual accounts table in cents.

    Ergebnisrechnung prints `plan - actual` (Ansatz minus Ist); Finanzrechnung
    prints `actual - plan` (Ist minus Ansatz). Cash rows from opening cash on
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

    cash_opening = profile.overall_financial.cash_opening
    investing_row = profile.overall_financial.investing
    for row in table.rows.values():
        if row.comparison is None:
            if (
                table.statement == "financial"
                and cash_opening is not None
                and row.number >= cash_opening
            ):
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
            findings.append(
                Finding(investing_row, comp_col, subrow.comparison, s_expected, 0, "comparison")
            )


def check(table: Table, *, profile: StateProfile = SCHLESWIG_HOLSTEIN) -> Verdict:
    """Recompute every total of a table using ``profile`` and compare it with the printed one."""
    findings: list[Finding] = []
    missing: list[str] = []
    vertical_columns: list[Column] = (
        table.columns
        if table.supplement is None
        else [column for column in table.columns if column.part in ("previous", "new")]
    )
    active_rules = profile.rules(
        table.statement, overall=table.overall, accounts=table.accounts, rows=table.rows
    )
    total_numbers = {r.total for r in active_rules}
    allow_omitted_components = table.accounts and table.statement == "financial"
    balance_row = profile.overall_financial.balance
    whole_only_subrows = profile.overall_financial.whole_only_balance_subrows
    for rule in active_rules:
        if rule.optional and rule.total not in table.rows:
            continue
        needed = (
            (rule.total, *(n for n in rule.terms if n in total_numbers))
            if allow_omitted_components
            else (rule.total, *rule.terms)
        )
        absent = [n for n in needed if n not in table.rows]
        if absent:
            missing.append(f"rows {absent} for row {rule.total}")
            continue
        tolerance = 0 if table.cents else rule.tolerance
        for column in vertical_columns:
            total_row = table.rows[rule.total]
            if (
                table.bare_plan
                and column.kind == "commitment"
                and column.number not in total_row.amounts
                and all(
                    n not in table.rows or column.number not in table.rows[n].amounts
                    for n in rule.terms
                )
            ):
                # Commitment column is blank on rows without commitment authorisations.
                continue
            total_val = _cell_value(
                total_row,
                column,
                blank_empty_row=table.bare_plan,
            )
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
                val = _cell_value(
                    table.rows[n],
                    column,
                    blank_commitment=table.bare_plan,
                    blank_empty_row=table.bare_plan,
                )
                if val is None:
                    missing_col = True
                    break
                values[n] = val
            if missing_col:
                missing.append(f"column {column.number} for row {rule.total}")
                continue
            computed = sum(values[n] for n in rule.plus) - sum(values[n] for n in rule.minus)
            if table.overall and table.statement == "financial" and rule.total == balance_row:
                sub_missing = False
                for sub_code in whole_only_subrows:
                    if sub_code not in table.subrows:
                        continue
                    sub_row = table.subrows[sub_code]
                    if not table.accounts and not sub_row.amounts:
                        continue
                    sub_val = _cell_value(sub_row, column, blank_commitment=table.bare_plan)
                    if sub_val is None:
                        missing.append(f"column {column.number} for row {balance_row}")
                        sub_missing = True
                        break
                    computed += sub_val
                if sub_missing:
                    continue
            if computed != total_val:
                findings.append(Finding(rule.total, column.number, total_val, computed, tolerance))
    if table.overall and table.statement == "financial":
        _check_financial_subrows(table, vertical_columns, findings, missing, profile=profile)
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
        _check_comparison(table, findings, missing, profile=profile)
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
