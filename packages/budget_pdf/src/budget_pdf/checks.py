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
from budget_pdf.plans import Column, Table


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


def check(table: Table) -> Verdict:
    """Recompute every total of a table and compare it with the printed one."""
    findings: list[Finding] = []
    missing: list[str] = []
    vertical_columns: list[Column] = (
        table.columns
        if table.supplement is None
        else [column for column in table.columns if column.part in ("previous", "new")]
    )
    for rule in rules(table.statement, overall=table.overall, rows=table.rows):
        if rule.optional and rule.total not in table.rows:
            continue
        needed = (rule.total, *rule.terms)
        absent = [n for n in needed if n not in table.rows]
        if absent:
            missing.append(f"rows {absent} for row {rule.total}")
            continue
        for column in vertical_columns:
            amounts = [table.rows[n].amounts.get(column.number) for n in needed]
            if any(a is None for a in amounts):
                missing.append(f"column {column.number} for row {rule.total}")
                continue
            values = {n: table.rows[n].amounts[column.number] for n in needed}
            computed = sum(values[n] for n in rule.plus) - sum(values[n] for n in rule.minus)
            if computed != values[rule.total]:
                findings.append(
                    Finding(rule.total, column.number, values[rule.total], computed, rule.tolerance)
                )
    for row in table.rows.values():
        if not row.items:
            continue
        tolerance = (len(row.items) + 1) // 2
        for column in vertical_columns:
            printed = row.amounts.get(column.number)
            if printed is None:
                continue
            computed = sum(item.amounts.get(column.number, 0) for item in row.items)
            if computed != printed:
                findings.append(
                    Finding(row.number, column.number, printed, computed, tolerance, "items")
                )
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
