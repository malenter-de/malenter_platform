"""Arithmetic and completeness checks on the core neutral reading format.

Operates solely on :mod:`malenter.reading` dataclasses and structural
form-profile protocols, with no knowledge of PDFs, spreadsheets, databases, or
municipalities.

- For model-form tables (``table.form_free = False``), recomputes every total
  row, financial sub-row triplet, item breakdown, annual-accounts comparison
  column, and supplementary-budget delta using the handed form profile. Status
  is ``exact``, ``rounding``, ``failed``, or ``incomplete``.
- For form-free tables (``table.form_free = True``, such as a flat product ×
  account × amount list without a state model form), verifies every column total
  present in ``table.printed_totals`` against the sum of ``table.items``. Status
  is ``sums_only`` (every supplied printed total passed), ``unchecked`` (no
  printed totals supplied), ``failed`` (a printed total disagreed beyond
  rounding), or ``incomplete`` (problems or empty items). Nothing without a
  checked model form is ever labeled ``exact`` or ``rounding``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from malenter.reading import Column, Item, Row, SubRow, Table, TaxOverviewTable


class FormRuleProtocol(Protocol):
    """Structural contract for one model-form total rule."""

    @property
    def total(self) -> int: ...

    @property
    def plus(self) -> tuple[int, ...]: ...

    @property
    def minus(self) -> tuple[int, ...]: ...

    @property
    def optional(self) -> bool: ...

    @property
    def terms(self) -> tuple[int, ...]: ...

    @property
    def tolerance(self) -> int: ...


class OverallFinancialProtocol(Protocol):
    """Structural contract for overall financial form row indices."""

    @property
    def balance(self) -> int: ...

    @property
    def whole_only_balance_subrows(self) -> tuple[str, ...]: ...

    @property
    def investing(self) -> int: ...

    @property
    def cash_opening(self) -> int | None: ...


class StatementFormProfile(Protocol):
    """Structural contract satisfied by a state budget profile for table checks."""

    @property
    def overall_financial(self) -> OverallFinancialProtocol: ...

    def rules(
        self,
        statement: str,
        *,
        overall: bool = False,
        accounts: bool = False,
        rows: Mapping[int, object] | None = None,
    ) -> tuple[FormRuleProtocol, ...]: ...

    def financial_subrow_triplets(
        self,
        *,
        accounts: bool = False,
    ) -> tuple[tuple[str, str, str, bool], ...]: ...


class TaxOverviewFormProtocol(Protocol):
    """Structural contract for preliminary-report tax overview total line codes."""

    @property
    def revenue_total_code(self) -> str: ...

    @property
    def levy_total_code(self) -> str: ...

    @property
    def balance_code(self) -> str: ...


class TaxOverviewProfile(Protocol):
    """Structural contract satisfied by a state budget profile for tax-overview checks."""

    @property
    def tax_overview_form(self) -> TaxOverviewFormProtocol: ...


@dataclass(frozen=True)
class Finding:
    """One printed total that differs from the recomputed one.

    ``source`` says what the total was recomputed from: ``rows`` for a total row
    of the model form, ``items`` for a row (or form-free table) and its items,
    ``subrows`` for third-party cash-flow sub-rows, ``comparison`` for an annual
    accounts comparison column, or ``supplement`` for supplementary deltas.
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

    - Model-form tables: ``exact``, ``rounding``, ``failed``, or ``incomplete``.
    - Form-free tables: ``sums_only``, ``unchecked``, ``failed``, or ``incomplete``.
    """

    status: str
    findings: list[Finding] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TaxOverviewFinding:
    """One printed tax-overview total that differs from its recomputed sum."""

    line_code: str
    column_pos: int
    fiscal_year: int
    printed_teur: int
    computed_teur: int
    tolerance_teur: int

    @property
    def rounding(self) -> bool:
        """Whether per-line rounding of 1,000 EUR explains the difference."""
        return abs(self.printed_teur - self.computed_teur) <= self.tolerance_teur


@dataclass
class TaxOverviewVerdict:
    """Arithmetic and completeness verdict for one :class:`TaxOverviewTable`."""

    status: str
    findings: list[TaxOverviewFinding] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def _holds_changes_only(table: Table) -> bool:
    """Return whether every column of a supplementary table is a change on its own."""
    return bool(table.columns) and all(column.part == "change" for column in table.columns)


def _check_supplement(table: Table, findings: list[Finding], missing: list[str]) -> None:
    """Check previous + more - less = new or previous + change = new per row.

    A table of changes only has no such sum; its columns are checked like a plan's.
    """
    parts = [column.part for column in table.columns]
    if _holds_changes_only(table):
        return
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
    """Return an entry's amount in ``column``, treating explicit dashes or allowed blanks as zero."""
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
    vertical_columns: Sequence[Column],
    findings: list[Finding],
    missing: list[str],
    *,
    profile: StatementFormProfile,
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
    profile: StatementFormProfile,
) -> None:
    """Check the printed comparison column of an annual accounts table in cents."""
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


ALLOWED_FORM_FREE_COLUMN_KINDS = frozenset({"result", "plan", "commitment", "carryover"})


def _check_form_free(table: Table) -> Verdict:
    """Check a form-free reading (product × account × amount) on the sums it can prove.

    Never returns ``exact`` or ``rounding`` because no state model form was checked:
    - ``incomplete`` when ``table.problems`` is non-empty, ``table.items`` or
      ``table.columns`` is empty, any column has an unknown kind, any item or
      ``printed_totals`` references an undeclared column, or model-form
      ``rows``/``subrows`` are attached;
    - ``failed`` when any supplied printed column total disagrees with the sum of
      items beyond rounding tolerance;
    - ``sums_only`` when at least one printed column total was verified and none failed;
    - ``unchecked`` when no printed totals were supplied.
    """
    findings: list[Finding] = []
    missing: list[str] = []
    if not table.columns:
        missing.append("no columns in form-free table")
    if not table.items:
        missing.append("no items in form-free table")
    if table.rows:
        missing.append(f"form-free table carries {len(table.rows)} model-form row(s)")
    if table.subrows:
        missing.append(f"form-free table carries {len(table.subrows)} model-form sub-row(s)")

    known_col_nos = {col.number for col in table.columns}
    for col in table.columns:
        if col.kind not in ALLOWED_FORM_FREE_COLUMN_KINDS:
            missing.append(f"column {col.number}: unknown kind {col.kind!r}")
    for col_no in sorted(table.printed_totals):
        if col_no not in known_col_nos:
            missing.append(f"printed total for unknown column {col_no}")
    undeclared_item_cols = sorted(
        {col_no for item in table.items for col_no in item.amounts if col_no not in known_col_nos}
    )
    if undeclared_item_cols:
        cols_desc = ", ".join(str(c) for c in undeclared_item_cols)
        noun = "column" if len(undeclared_item_cols) == 1 else "columns"
        missing.append(f"item amounts for undeclared {noun}: {cols_desc}")

    if missing or table.problems:
        return Verdict("incomplete", findings, list(dict.fromkeys(missing)))

    if not table.printed_totals:
        return Verdict("unchecked", findings, missing)

    notes: list[str] = []
    tolerance = 0 if table.cents else (len(table.items) + 1) // 2
    for col_no, printed in sorted(table.printed_totals.items()):
        computed = sum(item.amounts.get(col_no, 0) for item in table.items)
        if computed != printed:
            findings.append(Finding(0, col_no, printed, computed, tolerance, "items"))

    unproven_cols = sorted(known_col_nos - set(table.printed_totals))
    if unproven_cols:
        col_list = ", ".join(str(c) for c in unproven_cols)
        noun = "column" if len(unproven_cols) == 1 else "columns"
        notes.append(f"unproven {noun} without printed total: {col_list}")

    if any(not f.rounding for f in findings):
        return Verdict("failed", findings, missing, notes)
    if findings:
        col_list = ", ".join(str(f.column) for f in findings)
        noun = "column" if len(findings) == 1 else "columns"
        notes.append(
            f"printed total matched within rounding tolerance (+/-{tolerance}) "
            f"for {noun}: {col_list}"
        )
    return Verdict("sums_only", findings, missing, notes)


def check(table: Table, *, profile: StatementFormProfile | None = None) -> Verdict:
    """Recompute every provable total of ``table`` and compare with the printed figures.

    Form-free tables (``table.form_free = True``) verify any supplied
    ``printed_totals`` without requiring a state model form and return
    ``sums_only``, ``unchecked``, ``failed``, or ``incomplete`` — never ``exact``.
    Model-form tables require ``profile`` and return ``exact``, ``rounding``,
    ``failed``, or ``incomplete``.
    """
    if table.form_free:
        return _check_form_free(table)
    if profile is None:
        msg = "Model-form table check requires a state profile"
        raise ValueError(msg)

    findings: list[Finding] = []
    missing: list[str] = []
    vertical_columns: list[Column] = (
        table.columns
        if table.supplement is None or _holds_changes_only(table)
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


def check_tax_overview(
    table: TaxOverviewTable,
    *,
    profile: TaxOverviewProfile,
) -> TaxOverviewVerdict:
    """Check every printed subtotal and balance of a :class:`TaxOverviewTable`."""
    findings: list[TaxOverviewFinding] = []
    missing: list[str] = []

    by_code = {line.code: line for line in table.lines}
    rev_lines = [line for line in table.lines if line.section == "revenue" and not line.is_total]
    levy_lines = [line for line in table.lines if line.section == "levy" and not line.is_total]

    rev_total_code = profile.tax_overview_form.revenue_total_code
    levy_total_code = profile.tax_overview_form.levy_total_code
    balance_code = profile.tax_overview_form.balance_code

    for required in (rev_total_code, levy_total_code, balance_code):
        if required not in by_code:
            missing.append(f"missing total line {required!r}")

    if not table.columns:
        missing.append("no fiscal-year columns")

    for col in table.columns:
        pos = col.position
        rev_total_line = by_code.get(rev_total_code)
        levy_total_line = by_code.get(levy_total_code)
        diff_line = by_code.get(balance_code)

        rev_printed = rev_total_line.amounts_teur.get(pos) if rev_total_line else None
        levy_printed = levy_total_line.amounts_teur.get(pos) if levy_total_line else None
        diff_printed = diff_line.amounts_teur.get(pos) if diff_line else None

        if rev_total_line is not None:
            if rev_printed is None:
                missing.append(f"missing amount for {rev_total_code} ({col.fiscal_year})")
            else:
                rev_present = [
                    line.amounts_teur[pos] for line in rev_lines if pos in line.amounts_teur
                ]
                rev_computed = sum(rev_present)
                if rev_computed != rev_printed:
                    tolerance = max(1, len(rev_present))
                    findings.append(
                        TaxOverviewFinding(
                            line_code=rev_total_code,
                            column_pos=pos,
                            fiscal_year=col.fiscal_year,
                            printed_teur=rev_printed,
                            computed_teur=rev_computed,
                            tolerance_teur=tolerance,
                        )
                    )

        if levy_total_line is not None:
            if levy_printed is None:
                missing.append(f"missing amount for {levy_total_code} ({col.fiscal_year})")
            else:
                levy_present = [
                    line.amounts_teur[pos] for line in levy_lines if pos in line.amounts_teur
                ]
                levy_computed = sum(levy_present)
                if levy_computed != levy_printed:
                    tolerance = max(1, len(levy_present))
                    findings.append(
                        TaxOverviewFinding(
                            line_code=levy_total_code,
                            column_pos=pos,
                            fiscal_year=col.fiscal_year,
                            printed_teur=levy_printed,
                            computed_teur=levy_computed,
                            tolerance_teur=tolerance,
                        )
                    )

        if diff_line is not None:
            if diff_printed is None:
                missing.append(f"missing amount for {balance_code} ({col.fiscal_year})")
            elif rev_printed is not None and levy_printed is not None:
                diff_computed = rev_printed - levy_printed
                if diff_computed != diff_printed:
                    findings.append(
                        TaxOverviewFinding(
                            line_code=balance_code,
                            column_pos=pos,
                            fiscal_year=col.fiscal_year,
                            printed_teur=diff_printed,
                            computed_teur=diff_computed,
                            tolerance_teur=1,
                        )
                    )

    if table.problems or missing:
        status = "incomplete"
    elif any(not f.rounding for f in findings):
        status = "failed"
    elif findings:
        status = "rounding"
    else:
        status = "exact"

    return TaxOverviewVerdict(status=status, findings=findings, missing=missing)
