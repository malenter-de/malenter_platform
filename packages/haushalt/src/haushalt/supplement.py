"""Pure supplementary budget matching, figure-in-force calculation, and hold-back checks.

Every function in this module is pure and operates on in-memory dataclasses
without touching PostgreSQL or the filesystem. It names no municipality, year,
or unit.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from types import MappingProxyType
from typing import Any

from haushalt.instance import CorrectionsError, SupplementUnit
from haushalt.load import OVERALL_PLAN_UNIT
from haushalt.structure import (
    ColumnKey,
    PlanTree,
    ResultTotals,
    column_sort_key,
)
from haushaltsrecht import StateProfile

ALLOWED_SUPPLEMENT_CHECK_STATUSES = frozenset({"exact", "rounding"})


def _result_leaf_row_no(
    parent_row_no: int,
    *,
    parent_is_overall: bool,
    parent_is_27: bool,
    leaf_is_27: bool,
    profile: StateProfile,
) -> int | None:
    """Map a result parent row number to a leaf's row number for its 26- or 27-row form."""
    if parent_is_overall:
        return profile.overall_to_partial_result_row(parent_row_no, extended=leaf_is_27)
    return profile.map_partial_result_row(
        parent_row_no,
        source_extended=parent_is_27,
        target_extended=leaf_is_27,
    )


@dataclass(frozen=True)
class PlanCell:
    """One amount cell in a plan table (either original or updated by a supplement)."""

    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int
    document_sha256: str
    page: int | None
    supplement: int | None = None
    replaced_amount_eur: int | None = None
    replaced_document_sha256: str | None = None
    replaced_page: int | None = None
    supplement_derived: str | None = None
    source_line: int | None = None
    replaced_source_line: int | None = None


@dataclass(frozen=True)
class PlanLineState:
    """One line of a plan table together with its cells."""

    position: int
    row_no: int | None
    item_no: str | None
    breakdown: bool | None
    is_total: bool
    account_groups: tuple[str, ...]
    label: str
    page: int | None
    cells: tuple[PlanCell, ...]
    item_kind: str | None = None
    account: str | None = None
    product: str | None = None
    source_line: int | None = None


@dataclass(frozen=True)
class PlanTableState:
    """One plan table of a unit in memory during release evaluation."""

    table_id: int
    unit_slug: str
    statement: str
    part: int
    check_status: str
    lines: tuple[PlanLineState, ...]


@dataclass(frozen=True)
class SupplementCell:
    """One loaded amount cell of a supplementary budget table."""

    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int
    supplement_part: str | None


@dataclass(frozen=True)
class SupplementLine:
    """One loaded line of a supplementary budget table."""

    position: int
    row_no: int | None
    item_no: str | None
    breakdown: bool | None
    is_total: bool
    account_groups: tuple[str, ...]
    label: str
    page: int | None
    cells: tuple[SupplementCell, ...]
    item_kind: str | None = None
    account: str | None = None
    product: str | None = None
    source_line: int | None = None


@dataclass(frozen=True)
class SupplementTable:
    """One loaded table of a supplementary budget together with its unit metadata."""

    table_id: int
    unit_slug: str
    unit_level: str
    unit_key: str | None
    unit_code: str | None
    unit_name: str
    statement: str
    part: int
    check_status: str
    check_notes: str | None
    pages: tuple[int, ...]
    lines: tuple[SupplementLine, ...]


@dataclass(frozen=True)
class LoadedSupplement:
    """One loaded supplementary budget document for a plan year."""

    load_id: int
    document_id: int
    plan_year: int
    supplement: int
    title: str
    official_url: str
    sha256: str
    pages: int
    fetched_at: datetime
    source_date: date | None
    tables: tuple[SupplementTable, ...]
    amends_load_id: int | None = None
    skipped_pages: tuple[dict[str, Any], ...] = ()
    outlined_pages: tuple[int, ...] = ()
    tax_overview_unreadable: tuple[dict[str, Any], ...] = ()
    schedules_unreadable: tuple[dict[str, Any], ...] = ()
    diagnostics_recorded: bool = True
    source_lines: int | None = None


@dataclass(frozen=True)
class HeldBackSupplement:
    """One supplementary budget held back during a release, with its reason."""

    plan_year: int
    supplement: int
    document_sha256: str
    title: str
    reason: str

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this held-back supplement entry for ``manifest.json``."""
        return {
            "plan_year": self.plan_year,
            "supplement": self.supplement,
            "document": self.document_sha256,
            "title": self.title,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class AppliedSupplementUnit:
    """One reviewed ``[[supplement_unit]]`` pairing applied during a release."""

    plan_year: int
    supplement: int
    statement: str | None
    supp_slug: str
    supp_level: str
    supp_key: str | None
    supp_name: str
    plan_slug: str
    plan_level: str
    plan_key: str | None
    plan_name: str
    partial: bool
    reason: str
    unamended_rows: tuple[tuple[int, int], ...] = ()
    note: str | None = None
    note_en: str | None = None
    derived_cells: tuple[dict[str, Any], ...] = ()

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this applied supplement-unit pairing for ``manifest.json``."""
        entry: dict[str, Any] = {
            "plan_year": self.plan_year,
            "supplement": self.supplement,
            "statement": self.statement,
            "supplement_unit": {
                "slug": self.supp_slug,
                "level": self.supp_level,
                "key": self.supp_key,
                "name": self.supp_name,
            },
            "plan_unit": {
                "slug": self.plan_slug,
                "level": self.plan_level,
                "key": self.plan_key,
                "name": self.plan_name,
            },
            "partial": self.partial,
            "reason": self.reason,
        }
        if self.unamended_rows:
            entry["unamended_rows"] = {str(k): v for k, v in self.unamended_rows}
        if self.note is not None:
            entry["note"] = self.note
        if self.note_en is not None:
            entry["note_en"] = self.note_en
        if self.derived_cells:
            entry["derived_cells"] = [dict(c) for c in self.derived_cells]
        return entry


@dataclass(frozen=True)
class AppliedSupplement:
    """One supplementary budget applied into a released plan's figures in force."""

    plan_year: int
    supplement: int
    document_id: int
    document_sha256: str
    title: str
    official_url: str
    pages: int
    fetched_at: datetime
    source_date: date | None
    tables_count: int
    dropped_items: int
    paired_units: tuple[AppliedSupplementUnit, ...] = ()
    skipped_pages: tuple[dict[str, Any], ...] = ()
    outlined_pages: tuple[int, ...] = ()
    tax_overview_unreadable: tuple[dict[str, Any], ...] = ()
    schedules_unreadable: tuple[dict[str, Any], ...] = ()
    diagnostics_recorded: bool = True
    source_lines: int | None = None

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this applied supplement summary for ``manifest.json``."""
        return {
            "plan_year": self.plan_year,
            "supplement": self.supplement,
            "document": self.document_sha256,
            "title": self.title,
            "source_date": None if self.source_date is None else self.source_date.isoformat(),
            "dropped_items": self.dropped_items,
        }


@dataclass(frozen=True)
class DroppedItemCell:
    """One plan item cell omitted from figures in force when a supplement reprints its parent row."""

    unit_slug: str
    statement: str
    part: int
    position: int
    row_no: int | None
    item_no: str
    breakdown: bool | None
    is_total: bool
    account_groups: tuple[str, ...]
    label: str
    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int
    check_status: str
    document_sha256: str
    page: int | None
    supplement: int
    supplement_document_sha256: str
    supplement_page: int | None
    item_kind: str | None = None
    account: str | None = None
    product: str | None = None
    source_line: int | None = None
    supplement_source_line: int | None = None


@dataclass(frozen=True)
class SupplementOverallCell:
    """One printed ``new``-column row cell from an applied supplement's overall plan."""

    statement: str
    supplement: int
    row_no: int
    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int
    document_sha256: str
    page: int | None
    source_line: int | None = None


@dataclass(frozen=True)
class SupplementEvaluation:
    """Result of evaluating and applying all loaded supplements for one plan year."""

    tables_in_force: tuple[PlanTableState, ...]
    applied: tuple[AppliedSupplement, ...]
    held_back: tuple[HeldBackSupplement, ...]
    totals_in_force: Mapping[ColumnKey, ResultTotals]
    dropped_item_cells: tuple[DroppedItemCell, ...] = ()
    overall_cells: tuple[SupplementOverallCell, ...] = ()


def _col_match_key(kind: str, fiscal_year: int | None) -> tuple[str, int | None]:
    """Canonical column key matching plan and supplement columns.

    Yearly plans print commitment columns with ``fiscal_year = None`` whereas
    supplementary budgets print them with ``fiscal_year = plan_year``.
    """
    if kind == "commitment":
        return ("commitment", None)
    return (kind, fiscal_year)


def _is_27_row_result(
    lines: Sequence[PlanLineState] | Sequence[SupplementLine],
    *,
    profile: StateProfile,
) -> bool:
    return profile.is_extended_partial_result(
        {line.row_no for line in lines if line.item_no is None and line.row_no is not None}
    )


def _closing_role_value(
    role_name: str,
    col_key: tuple[str, int | None],
    supp_closing_by_role: Mapping[str, tuple[SupplementLine, Mapping[tuple[str, int | None], int]]],
    plan_line_by_role: Mapping[str, PlanLineState],
) -> tuple[int, int | None, int | None, bool]:
    """Return ``(amount_eur, supp_page, supp_source_line, from_supplement)``."""
    supp_entry = supp_closing_by_role.get(role_name)
    if supp_entry is not None and col_key in supp_entry[1]:
        return supp_entry[1][col_key], supp_entry[0].page, supp_entry[0].source_line, True
    pln = plan_line_by_role.get(role_name)
    if pln is not None:
        for cell in pln.cells:
            if _col_match_key(cell.kind, cell.fiscal_year) == col_key:
                return cell.amount_eur, None, None, False
    return 0, None, None, False


def _supp_row_to_plan_row(
    *,
    statement: str,
    supp_is_27: bool,
    plan_is_27: bool,
    supp_row_no: int,
    profile: StateProfile,
) -> int | None:
    """Map a supplement partial row number to the plan table's row number."""
    if statement == "result":
        return profile.map_partial_result_row(
            supp_row_no,
            source_extended=supp_is_27,
            target_extended=plan_is_27,
        )
    return supp_row_no


def _extract_supplement_column_pairs(
    table: SupplementTable,
) -> dict[tuple[str, int | None], tuple[int, int]]:
    """Return ``col_match_key -> (prev_col_no, new_col_no)`` for a supplement table."""
    prev_by_key: dict[tuple[str, int | None], int] = {}
    new_by_key: dict[tuple[str, int | None], int] = {}
    for line in table.lines:
        for cell in line.cells:
            key = _col_match_key(cell.kind, cell.fiscal_year)
            if cell.supplement_part == "previous":
                prev_by_key.setdefault(key, cell.column_no)
            elif cell.supplement_part == "new":
                new_by_key.setdefault(key, cell.column_no)
    pairs: dict[tuple[str, int | None], tuple[int, int]] = {}
    for key, prev_col in prev_by_key.items():
        if key in new_by_key:
            pairs[key] = (prev_col, new_by_key[key])
    return pairs


def _derived_financing_by_unit(
    tables: Sequence[PlanTableState],
    *,
    profile: StateProfile,
) -> dict[str, dict[tuple[int, tuple[str, int | None]], tuple[int, str, int | None, int | None]]]:
    """Derive financing rows 37..43 from extra items below row 36 for units that omit them.

    Returns ``unit_slug -> {(row_no, col_match_key): (amount_eur, document_sha256, page, source_line)}``.
    """
    by_unit: dict[str, list[PlanTableState]] = defaultdict(list)
    for tbl in tables:
        if tbl.statement == "financial":
            by_unit[tbl.unit_slug].append(tbl)

    result: dict[
        str, dict[tuple[int, tuple[str, int | None]], tuple[int, str, int | None, int | None]]
    ] = {}
    for slug, unit_tables in by_unit.items():
        ordered = sorted(unit_tables, key=lambda t: t.part)
        explicit_cells: dict[tuple[int, tuple[str, int | None]], int] = {}
        for line in ordered[0].lines:
            if (
                line.item_no is None
                and line.row_no is not None
                and line.row_no in profile.partial_financial.financing_rows
            ):
                for cell in line.cells:
                    explicit_cells[(line.row_no, _col_match_key(cell.kind, cell.fiscal_year))] = (
                        cell.amount_eur
                    )

        for tbl in ordered:
            sums: dict[tuple[int, tuple[str, int | None]], int] = defaultdict(int)
            meta: dict[tuple[str, int | None], tuple[str, int | None, int | None]] = {}
            found_any = False
            for line in tbl.lines:
                if (
                    line.row_no != profile.partial_financial.balance
                    or line.item_no is None
                    or line.breakdown is not False
                ):
                    continue
                mapped_row = profile.financing_row_for_account(line.item_no)
                if mapped_row is None:
                    continue
                found_any = True
                for cell in line.cells:
                    ckey = _col_match_key(cell.kind, cell.fiscal_year)
                    sums[(mapped_row, ckey)] += cell.amount_eur
                    meta.setdefault(ckey, (cell.document_sha256, line.page, line.source_line))
            if found_any:
                unit_out: dict[
                    tuple[int, tuple[str, int | None]], tuple[int, str, int | None, int | None]
                ] = {}
                fin_balance_row = profile.partial_financial.financing_balance
                for ckey, (doc_sha, pg, sl) in meta.items():
                    derived_any_for_col = False
                    for rn in profile.partial_financial.financing_base_rows:
                        if (rn, ckey) in explicit_cells:
                            continue
                        if (rn, ckey) in sums:
                            unit_out[(rn, ckey)] = (sums[(rn, ckey)], doc_sha, pg, sl)
                            derived_any_for_col = True
                    if derived_any_for_col and (fin_balance_row, ckey) not in explicit_cells:
                        eff = {
                            rn: (
                                explicit_cells[(rn, ckey)]
                                if (rn, ckey) in explicit_cells
                                else sums.get((rn, ckey), 0)
                            )
                            for rn in profile.partial_financial.financing_base_rows
                        }
                        unit_out[(fin_balance_row, ckey)] = (
                            profile.compute_financing_balance(eff),
                            doc_sha,
                            pg,
                            sl,
                        )
                if unit_out:
                    result[slug] = unit_out
                break
    return result


def _unit_current_row_map(
    tables: Sequence[PlanTableState],
    derived_fin: Mapping[
        str, Mapping[tuple[int, tuple[str, int | None]], tuple[int, str, int | None, int | None]]
    ],
    unit_slug: str,
    statement: str,
    *,
    profile: StateProfile,
) -> tuple[dict[tuple[int, tuple[str, int | None]], int], bool, bool]:
    """Return ``(row_amounts, has_table, plan_is_27)`` for ``(unit_slug, statement)``."""
    unit_tables = sorted(
        (t for t in tables if t.unit_slug == unit_slug and t.statement == statement),
        key=lambda t: t.part,
    )
    if not unit_tables:
        return {}, False, False
    part1 = unit_tables[0]
    plan_is_27 = statement == "result" and _is_27_row_result(part1.lines, profile=profile)
    amounts: dict[tuple[int, tuple[str, int | None]], int] = {}
    for line in part1.lines:
        if line.item_no is not None or line.row_no is None:
            continue
        for cell in line.cells:
            amounts[(line.row_no, _col_match_key(cell.kind, cell.fiscal_year))] = cell.amount_eur
    if statement == "financial":
        for (rn, ckey), (val, _sha, _pg, _sl) in derived_fin.get(unit_slug, {}).items():
            amounts.setdefault((rn, ckey), val)
    return amounts, True, plan_is_27


def _expand_unamended_rows(
    statement: str,
    unamended_rows: Sequence[tuple[int, int]],
    *,
    plan_is_27: bool,
    profile: StateProfile,
) -> dict[int, int]:
    """Expand declared non-total unamended sibling amounts through the statement's total rules."""
    expanded: dict[int, int] = dict(unamended_rows)
    if not expanded:
        return expanded
    active_rules = (
        profile.partial_result_27_rules
        if (statement == "result" and plan_is_27)
        else profile.form_rules.get(statement, ())
    )
    for rule in active_rules:
        if rule.total in expanded:
            continue
        val = sum(expanded.get(r, 0) for r in rule.plus) - sum(
            expanded.get(r, 0) for r in rule.minus
        )
        if val != 0:
            expanded[rule.total] = val
    return expanded


def _compare_previous_rows(
    supp_table: SupplementTable,
    plan_unit_slug: str,
    current_tables: Sequence[PlanTableState],
    derived_fin: Mapping[
        str, Mapping[tuple[int, tuple[str, int | None]], tuple[int, str, int | None, int | None]]
    ],
    *,
    unamended_rows: Sequence[tuple[int, int]] = (),
    profile: StateProfile,
) -> list[str]:
    """Compare every printed row's ``previous`` column against the plan unit's current amounts."""
    plan_amounts, has_table, plan_is_27 = _unit_current_row_map(
        current_tables, derived_fin, plan_unit_slug, supp_table.statement, profile=profile
    )
    if not has_table:
        return [f"unit {plan_unit_slug} has no {supp_table.statement} table in plan"]

    col_pairs = _extract_supplement_column_pairs(supp_table)
    if not col_pairs:
        return [
            f"supplement {supp_table.statement} table for {supp_table.unit_slug} has no previous/new columns"
        ]

    expected_offsets = _expand_unamended_rows(
        supp_table.statement, unamended_rows, plan_is_27=plan_is_27, profile=profile
    )
    supp_is_27 = supp_table.statement == "result" and _is_27_row_result(
        supp_table.lines, profile=profile
    )
    prev_col_to_key = {prev_col: ckey for ckey, (prev_col, _new_col) in col_pairs.items()}
    diffs: list[str] = []

    # Index current item amounts across all parts of this plan unit/statement (for L2 item checks).
    plan_items: dict[tuple[int, str, tuple[str, int | None]], int] = {}
    for tbl in sorted(
        (
            t
            for t in current_tables
            if t.unit_slug == plan_unit_slug and t.statement == supp_table.statement
        ),
        key=lambda t: t.part,
    ):
        for pline in tbl.lines:
            if pline.item_no is None or pline.row_no is None:
                continue
            for pcell in pline.cells:
                plan_items.setdefault(
                    (pline.row_no, pline.item_no, _col_match_key(pcell.kind, pcell.fiscal_year)),
                    pcell.amount_eur,
                )

    for line in supp_table.lines:
        if line.row_no is None:
            continue
        plan_rn = _supp_row_to_plan_row(
            statement=supp_table.statement,
            supp_is_27=supp_is_27,
            plan_is_27=plan_is_27,
            supp_row_no=line.row_no,
            profile=profile,
        )
        if line.item_no is not None:
            for cell in line.cells:
                ckey = prev_col_to_key.get(cell.column_no)
                if ckey is None:
                    continue
                if plan_rn is None:
                    if cell.amount_eur != 0:
                        diffs.append(
                            f"unit {plan_unit_slug} ({supp_table.statement}) row {line.row_no} "
                            f"item {line.item_no}: supplement previous {cell.amount_eur} != plan 0 "
                            "(row absent in 26-row form)"
                        )
                    continue
                # On a row with declared unamended sibling offsets, items belong to a combined
                # unit and are checked through the parent row's offset rule.
                if ckey[0] == "plan" and expected_offsets.get(plan_rn, 0) != 0:
                    continue
                plan_item_val = plan_items.get((plan_rn, line.item_no, ckey))
                if plan_item_val is None:
                    if cell.amount_eur != 0:
                        diffs.append(
                            f"unit {plan_unit_slug} ({supp_table.statement}) row {plan_rn} "
                            f"item {line.item_no}: supplement previous {cell.amount_eur} != plan missing"
                        )
                elif plan_item_val != cell.amount_eur:
                    diffs.append(
                        f"unit {plan_unit_slug} ({supp_table.statement}) row {plan_rn} "
                        f"item {line.item_no}: supplement previous {cell.amount_eur} != plan {plan_item_val}"
                    )
            continue
        for cell in line.cells:
            ckey = prev_col_to_key.get(cell.column_no)
            if ckey is None:
                continue
            if plan_rn is None:
                if cell.amount_eur != 0:
                    diffs.append(
                        f"unit {plan_unit_slug} ({supp_table.statement}) row {line.row_no}: "
                        f"supplement previous {cell.amount_eur} != plan 0 (row absent in 26-row form)"
                    )
                continue
            offset = expected_offsets.get(plan_rn, 0) if ckey[0] == "plan" else 0
            expected_plan_val = cell.amount_eur + offset
            plan_val = plan_amounts.get((plan_rn, ckey))
            if plan_val is None:
                if (
                    ckey[0] == "commitment"
                    or (
                        supp_table.statement == "financial"
                        and plan_rn in profile.partial_financial.financing_rows
                    )
                ) and expected_plan_val == 0:
                    continue
                diffs.append(
                    f"unit {plan_unit_slug} ({supp_table.statement}) row {plan_rn}: "
                    f"supplement previous {cell.amount_eur} != plan missing"
                )
            elif plan_val != expected_plan_val:
                if offset != 0:
                    diffs.append(
                        f"unit {plan_unit_slug} ({supp_table.statement}) row {plan_rn}: "
                        f"supplement previous {cell.amount_eur} + unamended {offset} "
                        f"({expected_plan_val}) != plan {plan_val}"
                    )
                else:
                    diffs.append(
                        f"unit {plan_unit_slug} ({supp_table.statement}) row {plan_rn}: "
                        f"supplement previous {cell.amount_eur} != plan {plan_val}"
                    )
    return diffs


def _financial_leaves(tree: PlanTree, tables: Sequence[PlanTableState]) -> tuple[str, ...]:
    """Identify the plan's financial leaf units (units with a financial table and no financial descendant)."""
    has_fin = {t.unit_slug for t in tables if t.statement == "financial"}
    fin_desc: dict[str, bool] = {}

    def _desc_has_fin(slug: str) -> bool:
        if slug in fin_desc:
            return fin_desc[slug]
        found = any(ch in has_fin or _desc_has_fin(ch) for ch in tree.children.get(slug, ()))
        fin_desc[slug] = found
        return found

    leaves: list[str] = []
    for slug in tree.units:
        if slug in has_fin and not _desc_has_fin(slug):
            leaves.append(slug)
    return tuple(leaves)


def _match_supplement_unit_entry(
    entry: SupplementUnit,
    table: SupplementTable,
) -> bool:
    if entry.statement is not None and entry.statement != table.statement:
        return False
    if entry.supplement_slug is not None and entry.supplement_slug != table.unit_slug:
        return False
    if entry.supplement_level is not None and entry.supplement_level != table.unit_level:
        return False
    return entry.supplement_key is None or entry.supplement_key == table.unit_key


def _plan_totals_from_tables(
    tree: PlanTree,
    tables: Sequence[PlanTableState],
    *,
    profile: StateProfile,
) -> dict[ColumnKey, ResultTotals]:
    """Compute whole-budget result totals per column from the plan's result leaves."""
    part1_by_unit: dict[str, PlanTableState] = {}
    for tbl in sorted(tables, key=lambda t: t.part):
        if tbl.statement == "result" and tbl.unit_slug not in part1_by_unit:
            part1_by_unit[tbl.unit_slug] = tbl

    totals_by_col: dict[ColumnKey, list[int]] = {}
    for leaf_slug in tree.leaves:
        tbl = part1_by_unit.get(leaf_slug)
        if tbl is None:
            continue
        form = profile.partial_result_form(extended=_is_27_row_result(tbl.lines, profile=profile))
        for line in tbl.lines:
            if line.item_no is not None or line.row_no not in form.summary_rows:
                continue
            slot = 0 if line.row_no == form.income else (1 if line.row_no == form.expenses else 2)
            for cell in line.cells:
                col_key = ColumnKey(kind=cell.kind, fiscal_year=cell.fiscal_year)
                acc = totals_by_col.setdefault(col_key, [0, 0, 0])
                acc[slot] += cell.amount_eur
    return {
        col: ResultTotals(income=vals[0], expenses=vals[1], result=vals[2])
        for col, vals in sorted(totals_by_col.items(), key=lambda kv: column_sort_key(kv[0]))
    }


def _apply_overall_financing_to_unique_leaf(
    *,
    tables: list[PlanTableState],
    fin_leaves: Collection[str],
    partial_tables: Sequence[SupplementTable],
    overall_tables: Sequence[SupplementTable],
    supp: LoadedSupplement,
    plan_sha256: str,
    original_derived_fin: Mapping[
        str, Mapping[tuple[int, tuple[str, int | None]], tuple[int, str, int | None, int | None]]
    ],
    original_row_by_key: Mapping[
        tuple[str, str, int, int, tuple[str, int | None]],
        tuple[int, str, int | None, int | None],
    ],
    profile: StateProfile,
) -> tuple[list[PlanTableState], int, list[DroppedItemCell]]:
    """Apply overall financial plan financing rows (37..43) to the unique financing leaf.

    Under GemHVO Muster 4, partial financial plans end at row 36; financing
    rows 37..43 (borrowing and repayment) may therefore be amended only in the
    overall financial plan when no partial financial plan prints rows 37..43.
    Only acts when every overall financing row's ``previous`` equals the sum of
    current financial leaves to 0 EUR and strictly one financial leaf carries
    financing activity in that column; otherwise leaves ``tables`` untouched so
    overall reconciliation holds the supplement back.
    """
    ov_fin_tbl = next((t for t in overall_tables if t.statement == "financial"), None)
    if ov_fin_tbl is None:
        return tables, 0, []

    # If any partial financial table prints explicit financing rows, partial tables govern.
    for pt in partial_tables:
        if pt.statement == "financial" and any(
            ln.item_no is None and ln.row_no in profile.partial_financial.financing_rows
            for ln in pt.lines
        ):
            return tables, 0, []

    ov_col_pairs = _extract_supplement_column_pairs(ov_fin_tbl)
    if not ov_col_pairs:
        return tables, 0, []

    current_derived = _derived_financing_by_unit(tables, profile=profile)
    leaf_fin_maps: dict[str, dict[tuple[int, tuple[str, int | None]], int]] = {
        slug: _unit_current_row_map(tables, current_derived, slug, "financial", profile=profile)[0]
        for slug in fin_leaves
    }

    # Index overall financing lines by row_no -> (SupplementLine, {col_no: amount}).
    ov_fin_lines: dict[int, tuple[SupplementLine, dict[int, int]]] = {}
    for sline in ov_fin_tbl.lines:
        if sline.item_no is None and sline.row_no in profile.partial_financial.financing_rows:
            ov_fin_lines[sline.row_no] = (sline, {c.column_no: c.amount_eur for c in sline.cells})
    if not ov_fin_lines:
        return tables, 0, []

    # Determine per-column target leaf updates: target_slug -> {ckey: (changed_base, ov_rows)}.
    updates_by_slug: dict[
        str,
        dict[
            tuple[str, int | None],
            tuple[set[int], dict[int, tuple[SupplementLine, int, int]]],
        ],
    ] = defaultdict(dict)

    for ckey, (prev_col, new_col) in ov_col_pairs.items():
        ov_rows: dict[int, tuple[SupplementLine, int, int]] = {}
        for rn, (sline, by_col) in ov_fin_lines.items():
            if prev_col in by_col and new_col in by_col:
                ov_rows[rn] = (sline, by_col[prev_col], by_col[new_col])
        changed_base = {
            rn
            for rn in profile.partial_financial.financing_base_rows
            if rn in ov_rows and ov_rows[rn][1] != ov_rows[rn][2]
        }
        if not changed_base:
            continue

        # Strictly verify previous == leaf sum on every printed financing row.
        if any(
            sum(leaf_fin_maps[slug].get((rn, ckey), 0) for slug in fin_leaves) != ov_prev
            for rn, (_sline, ov_prev, _ov_new) in ov_rows.items()
        ):
            continue

        # Identify the unique financial leaf holding financing activity in this column.
        active_leaves = [
            slug
            for slug in fin_leaves
            if any(
                leaf_fin_maps[slug].get((rn, ckey), 0) != 0
                for rn in profile.partial_financial.financing_base_rows
            )
            or any(
                (rn, ckey) in current_derived.get(slug, {})
                for rn in profile.partial_financial.financing_base_rows
            )
        ]
        if len(active_leaves) != 1:
            continue
        updates_by_slug[active_leaves[0]][ckey] = (changed_base, ov_rows)

    if not updates_by_slug:
        return tables, 0, []

    min_part_by_slug: dict[str, int] = {}
    for tbl in tables:
        if (
            tbl.statement == "financial"
            and tbl.unit_slug in updates_by_slug
            and (
                tbl.unit_slug not in min_part_by_slug or tbl.part < min_part_by_slug[tbl.unit_slug]
            )
        ):
            min_part_by_slug[tbl.unit_slug] = tbl.part

    dropped_items = 0
    dropped_cells: list[DroppedItemCell] = []
    updated_tables: list[PlanTableState] = []

    for tbl in tables:
        col_updates = updates_by_slug.get(tbl.unit_slug) if tbl.statement == "financial" else None
        if not col_updates:
            updated_tables.append(tbl)
            continue

        is_primary = tbl.part == min_part_by_slug[tbl.unit_slug]
        plan_col_by_ckey: dict[tuple[str, int | None], tuple[int, str, int | None]] = {}
        for line in tbl.lines:
            for cell in line.cells:
                plan_col_by_ckey.setdefault(
                    _col_match_key(cell.kind, cell.fiscal_year),
                    (cell.column_no, cell.kind, cell.fiscal_year),
                )

        existing_row_nos = {line.row_no for line in tbl.lines if line.item_no is None}
        new_lines: list[PlanLineState] = []

        for line in tbl.lines:
            # Drop only extra financing items below balance row whose mapped row actually changed.
            if (
                line.item_no is not None
                and line.row_no == profile.partial_financial.balance
                and line.breakdown is False
            ):
                fin_rn = profile.financing_row_for_account(line.item_no)
                if fin_rn is not None:
                    kept_cells: list[PlanCell] = []
                    dropped_any = False
                    for cell in line.cells:
                        ckey = _col_match_key(cell.kind, cell.fiscal_year)
                        upd = col_updates.get(ckey)
                        if upd is not None and fin_rn in upd[0]:
                            dropped_any = True
                            orig_amt = (
                                cell.replaced_amount_eur
                                if cell.replaced_amount_eur is not None
                                else cell.amount_eur
                            )
                            orig_doc = cell.replaced_document_sha256 or cell.document_sha256
                            orig_pg = (
                                cell.replaced_page
                                if cell.replaced_page is not None
                                else (cell.page if cell.page is not None else line.page)
                            )
                            dropped_cells.append(
                                DroppedItemCell(
                                    unit_slug=tbl.unit_slug,
                                    statement=tbl.statement,
                                    part=tbl.part,
                                    position=line.position,
                                    row_no=line.row_no,
                                    item_no=line.item_no,
                                    breakdown=line.breakdown,
                                    is_total=line.is_total,
                                    account_groups=line.account_groups,
                                    label=line.label,
                                    column_no=cell.column_no,
                                    kind=cell.kind,
                                    fiscal_year=cell.fiscal_year,
                                    amount_eur=orig_amt,
                                    check_status=tbl.check_status,
                                    document_sha256=orig_doc,
                                    page=orig_pg,
                                    supplement=supp.supplement,
                                    supplement_document_sha256=supp.sha256,
                                    supplement_page=upd[1][fin_rn][0].page,
                                    item_kind=line.item_kind,
                                    account=line.account,
                                    product=line.product,
                                    source_line=line.source_line,
                                    supplement_source_line=upd[1][fin_rn][0].source_line,
                                )
                            )
                        else:
                            kept_cells.append(cell)
                    if dropped_any:
                        dropped_items += 1
                    if kept_cells:
                        new_lines.append(
                            PlanLineState(
                                position=line.position,
                                row_no=line.row_no,
                                item_no=line.item_no,
                                breakdown=line.breakdown,
                                is_total=line.is_total,
                                account_groups=line.account_groups,
                                label=line.label,
                                page=line.page,
                                cells=tuple(kept_cells),
                                item_kind=line.item_kind,
                                account=line.account,
                                product=line.product,
                                source_line=line.source_line,
                            )
                        )
                    continue

            # Update existing explicit financing rows on the primary part if already present.
            if (
                is_primary
                and line.item_no is None
                and line.row_no in profile.partial_financial.financing_rows
            ):
                updated_cells: list[PlanCell] = []
                for cell in line.cells:
                    ckey = _col_match_key(cell.kind, cell.fiscal_year)
                    upd = col_updates.get(ckey)
                    if upd is None or line.row_no not in upd[1]:
                        updated_cells.append(cell)
                        continue
                    sline, _ov_prev, ov_new = upd[1][line.row_no]
                    if ov_new == cell.amount_eur:
                        updated_cells.append(cell)
                        continue
                    orig_info = original_row_by_key.get(
                        (tbl.unit_slug, tbl.statement, tbl.part, line.position, ckey)
                    )
                    if orig_info is not None:
                        orig_val, orig_sha, orig_page, orig_sl = orig_info
                    elif (
                        cell.replaced_amount_eur is not None
                        and cell.replaced_document_sha256 is not None
                    ):
                        orig_val = cell.replaced_amount_eur
                        orig_sha = cell.replaced_document_sha256
                        orig_page = cell.replaced_page
                        orig_sl = cell.replaced_source_line
                    else:
                        derived_orig = original_derived_fin.get(tbl.unit_slug, {}).get(
                            (line.row_no, ckey)
                        )
                        if derived_orig is not None:
                            orig_val, orig_sha, orig_page, orig_sl = derived_orig
                        else:
                            orig_val, orig_sha, orig_page, orig_sl = (
                                0,
                                plan_sha256,
                                tbl.lines[0].page if tbl.lines else line.page,
                                tbl.lines[0].source_line if tbl.lines else line.source_line,
                            )
                    if ov_new != orig_val:
                        updated_cells.append(
                            PlanCell(
                                column_no=cell.column_no,
                                kind=cell.kind,
                                fiscal_year=cell.fiscal_year,
                                amount_eur=ov_new,
                                document_sha256=supp.sha256,
                                page=None,
                                supplement=supp.supplement,
                                replaced_amount_eur=orig_val,
                                replaced_document_sha256=orig_sha,
                                replaced_page=orig_page,
                                supplement_derived="overall_attribution",
                                source_line=None,
                                replaced_source_line=orig_sl,
                            )
                        )
                    else:
                        updated_cells.append(
                            PlanCell(
                                column_no=cell.column_no,
                                kind=cell.kind,
                                fiscal_year=cell.fiscal_year,
                                amount_eur=orig_val,
                                document_sha256=orig_sha,
                                page=orig_page,
                                source_line=orig_sl,
                            )
                        )
                new_lines.append(
                    PlanLineState(
                        position=line.position,
                        row_no=line.row_no,
                        item_no=None,
                        breakdown=None,
                        is_total=line.is_total,
                        account_groups=line.account_groups,
                        label=line.label,
                        page=line.page,
                        cells=tuple(updated_cells),
                    )
                )
                continue

            new_lines.append(line)

        # Append only changed financing rows absent from the primary part; unchanged
        # financing rows stay in their original extra items below row 36 without duplication.
        if is_primary:
            next_pos = max((ln.position for ln in (*tbl.lines, *new_lines)), default=0)
            unit_orig_derived = original_derived_fin.get(tbl.unit_slug, {})
            candidate_rows = sorted(
                {
                    rn
                    for ckey, (_changed_base, ov_rows) in col_updates.items()
                    for rn, (_sline, ov_prev, ov_new) in ov_rows.items()
                    if rn not in existing_row_nos and ov_new != ov_prev
                }
            )
            for rn in candidate_rows:
                added_cells: list[PlanCell] = []
                ref_sline: SupplementLine | None = None
                ref_plan_page: int | None = None
                uses_derived_label = False
                for ckey, (_changed_base, ov_rows) in col_updates.items():
                    if ckey not in plan_col_by_ckey or rn not in ov_rows:
                        continue
                    p_col_no, p_kind, p_fy = plan_col_by_ckey[ckey]
                    sline, ov_prev, ov_new = ov_rows[rn]
                    if ov_new == ov_prev:
                        continue
                    ref_sline = sline
                    derived_orig = unit_orig_derived.get((rn, ckey))
                    if derived_orig is not None:
                        orig_val, orig_sha, orig_page, orig_sl = derived_orig
                        uses_derived_label = True
                    else:
                        orig_val, orig_sha, orig_page, orig_sl = (
                            0,
                            plan_sha256,
                            tbl.lines[0].page if tbl.lines else sline.page,
                            tbl.lines[0].source_line if tbl.lines else sline.source_line,
                        )
                    if ref_plan_page is None:
                        ref_plan_page = orig_page
                    if ov_new != orig_val:
                        added_cells.append(
                            PlanCell(
                                column_no=p_col_no,
                                kind=p_kind,
                                fiscal_year=p_fy,
                                amount_eur=ov_new,
                                document_sha256=supp.sha256,
                                page=None,
                                supplement=supp.supplement,
                                replaced_amount_eur=orig_val,
                                replaced_document_sha256=orig_sha,
                                replaced_page=orig_page,
                                supplement_derived="overall_attribution",
                                source_line=None,
                                replaced_source_line=orig_sl,
                            )
                        )
                    else:
                        added_cells.append(
                            PlanCell(
                                column_no=p_col_no,
                                kind=p_kind,
                                fiscal_year=p_fy,
                                amount_eur=ov_new,
                                document_sha256=orig_sha,
                                page=orig_page,
                                source_line=orig_sl,
                            )
                        )
                if added_cells and ref_sline is not None:
                    next_pos += 1
                    added_cells.sort(key=lambda c: c.column_no)
                    row_label = (
                        profile.financing_row_labels[rn]
                        if (uses_derived_label and rn in profile.financing_row_labels)
                        else ref_sline.label
                    )
                    new_lines.append(
                        PlanLineState(
                            position=next_pos,
                            row_no=rn,
                            item_no=None,
                            breakdown=None,
                            is_total=ref_sline.is_total,
                            account_groups=ref_sline.account_groups,
                            label=row_label,
                            page=ref_plan_page
                            if ref_plan_page is not None
                            else (tbl.lines[0].page if tbl.lines else ref_sline.page),
                            cells=tuple(added_cells),
                        )
                    )

        updated_tables.append(
            PlanTableState(
                table_id=tbl.table_id,
                unit_slug=tbl.unit_slug,
                statement=tbl.statement,
                part=tbl.part,
                check_status=tbl.check_status,
                lines=tuple(new_lines),
            )
        )

    return updated_tables, dropped_items, dropped_cells


def _recompute_upper_tables(
    *,
    tree: PlanTree,
    tables: list[PlanTableState],
    fin_leaves: Collection[str],
    supplemented_cols_by_stmt: Mapping[str, set[tuple[str, int | None]]],
    supp: LoadedSupplement,
    overall_tables: Sequence[SupplementTable],
    overall_supp_pages: Mapping[tuple[str, int], int],
    overall_supp_source_lines: Mapping[tuple[str, int], int] = MappingProxyType({}),
    original_row_by_key: Mapping[
        tuple[str, str, int, int, tuple[str, int | None]],
        tuple[int, str, int | None, int | None],
    ],
    profile: StateProfile,
) -> tuple[list[PlanTableState], int, list[DroppedItemCell], list[str]]:
    """Recompute every parent unit's rows in force and update overall closing/cash rows."""
    result_leaves_set = frozenset(tree.leaves)
    fin_leaves_set = frozenset(fin_leaves)
    derived_fin = _derived_financing_by_unit(tables, profile=profile)

    # Index descendant financial leaves per unit.
    fin_leaves_by_unit: dict[str, tuple[str, ...]] = {}

    def _get_fin_leaves(slug: str) -> tuple[str, ...]:
        if slug in fin_leaves_by_unit:
            return fin_leaves_by_unit[slug]
        if slug in fin_leaves_set:
            fin_leaves_by_unit[slug] = (slug,)
            return (slug,)
        acc: list[str] = []
        for ch in tree.children.get(slug, ()):
            acc.extend(_get_fin_leaves(ch))
        fin_leaves_by_unit[slug] = tuple(acc)
        return fin_leaves_by_unit[slug]

    for slug in tree.units:
        _get_fin_leaves(slug)

    # Pre-index leaf row values in force (and each result leaf's 26/27-row form) for parent sums.
    leaf_rows: dict[tuple[str, str], dict[tuple[int, tuple[str, int | None]], int]] = {}
    result_leaf_is_27: dict[str, bool] = {}
    for slug in result_leaves_set:
        row_map, _has, is_27 = _unit_current_row_map(
            tables, derived_fin, slug, "result", profile=profile
        )
        leaf_rows[(slug, "result")] = row_map
        result_leaf_is_27[slug] = is_27
    for slug in fin_leaves_set:
        row_map, _has, _is27 = _unit_current_row_map(
            tables, derived_fin, slug, "financial", profile=profile
        )
        leaf_rows[(slug, "financial")] = row_map

    # Pre-index supplement overall closing/cash rows.
    ov_res_tbl = next((t for t in overall_tables if t.statement == "result"), None)
    ov_fin_tbl = next((t for t in overall_tables if t.statement == "financial"), None)

    supp_res_closing_by_role: dict[
        str, tuple[SupplementLine, dict[tuple[str, int | None], int]]
    ] = {}
    supp_res_unclassified: list[tuple[SupplementLine, dict[tuple[str, int | None], int]]] = []
    if ov_res_tbl is not None:
        ov_res_pairs = _extract_supplement_column_pairs(ov_res_tbl)
        ov_res_new_cols = {new_c: ckey for ckey, (_p, new_c) in ov_res_pairs.items()}
        ov_res_has_ext = profile.has_extended_overall_result_closing(
            {ln.row_no for ln in ov_res_tbl.lines if ln.item_no is None and ln.row_no is not None}
        )
        for sline in ov_res_tbl.lines:
            if (
                sline.item_no is not None
                or sline.row_no is None
                or not profile.is_overall_result_closing_row(sline.row_no)
            ):
                continue
            new_vals = {
                ov_res_new_cols[c.column_no]: c.amount_eur
                for c in sline.cells
                if c.column_no in ov_res_new_cols
            }
            role = profile.overall_result_closing_role(
                sline.row_no,
                sline.label,
                sline.account_groups,
                has_extended_closing=ov_res_has_ext,
            )
            if role is None:
                supp_res_unclassified.append((sline, new_vals))
            else:
                supp_res_closing_by_role[role] = (sline, new_vals)

    supp_fin_cash_by_row: dict[
        int,
        tuple[SupplementLine, dict[tuple[str, int | None], int], dict[tuple[str, int | None], int]],
    ] = {}
    if ov_fin_tbl is not None:
        ov_fin_pairs = _extract_supplement_column_pairs(ov_fin_tbl)
        ov_fin_prev_cols = {prev_c: ckey for ckey, (prev_c, _n) in ov_fin_pairs.items()}
        ov_fin_new_cols = {new_c: ckey for ckey, (_p, new_c) in ov_fin_pairs.items()}
        for sline in ov_fin_tbl.lines:
            if (
                sline.item_no is not None
                or sline.row_no is None
                or not profile.is_overall_financial_cash_row(sline.row_no)
            ):
                continue
            prev_vals = {
                ov_fin_prev_cols[c.column_no]: c.amount_eur
                for c in sline.cells
                if c.column_no in ov_fin_prev_cols
            }
            new_vals = {
                ov_fin_new_cols[c.column_no]: c.amount_eur
                for c in sline.cells
                if c.column_no in ov_fin_new_cols
            }
            supp_fin_cash_by_row[sline.row_no] = (sline, prev_vals, new_vals)

    dropped_items = 0
    dropped_cells: list[DroppedItemCell] = []
    overall_hold_errors: list[str] = []
    updated_tables: list[PlanTableState] = []

    for tbl in tables:
        stmt = tbl.statement
        supp_cols = supplemented_cols_by_stmt.get(stmt)
        if not supp_cols:
            updated_tables.append(tbl)
            continue

        is_result_parent = (
            stmt == "result"
            and tbl.unit_slug not in result_leaves_set
            and bool(tree.leaves_by_unit.get(tbl.unit_slug))
        )
        is_fin_parent = (
            stmt == "financial"
            and tbl.unit_slug not in fin_leaves_set
            and bool(fin_leaves_by_unit.get(tbl.unit_slug))
        )
        if not is_result_parent and not is_fin_parent:
            updated_tables.append(tbl)
            continue

        unit = tree.units[tbl.unit_slug]
        is_overall_result = stmt == "result" and unit.level == OVERALL_PLAN_UNIT.level
        is_overall_financial = stmt == "financial" and unit.level == OVERALL_PLAN_UNIT.level
        desc_leaves = (
            tree.leaves_by_unit[tbl.unit_slug]
            if is_result_parent
            else fin_leaves_by_unit[tbl.unit_slug]
        )

        # Map plan's existing columns: col_match_key -> (column_no, kind, fiscal_year).
        plan_col_by_ckey: dict[tuple[str, int | None], tuple[int, str, int | None]] = {}
        for line in tbl.lines:
            for cell in line.cells:
                ckey = _col_match_key(cell.kind, cell.fiscal_year)
                plan_col_by_ckey.setdefault(ckey, (cell.column_no, cell.kind, cell.fiscal_year))

        # Compute target values keyed by (line.position, ckey) -> (amount, page, source_line).
        target_by_pos: dict[
            tuple[int, tuple[str, int | None]], tuple[int, int | None, int | None]
        ] = {}
        changed_row_ckeys: set[tuple[int, tuple[str, int | None]]] = set()
        parent_is_27 = (
            stmt == "result"
            and not is_overall_result
            and _is_27_row_result(tbl.lines, profile=profile)
        )

        for line in tbl.lines:
            if line.item_no is not None or line.row_no is None:
                continue
            if is_overall_result and profile.is_overall_result_closing_row(line.row_no):
                # Overall result closing rows are matched by Muster 1 role below.
                continue
            if is_overall_financial and profile.is_overall_financial_cash_row(line.row_no):
                # Overall financial cash rows are never leaf sums.
                continue
            for cell in line.cells:
                ckey = _col_match_key(cell.kind, cell.fiscal_year)
                if ckey not in supp_cols:
                    continue
                if stmt == "result":
                    total = 0
                    for leaf_slug in desc_leaves:
                        leaf_rn = _result_leaf_row_no(
                            line.row_no,
                            parent_is_overall=is_overall_result,
                            parent_is_27=parent_is_27,
                            leaf_is_27=result_leaf_is_27.get(leaf_slug, False),
                            profile=profile,
                        )
                        if leaf_rn is not None:
                            total += leaf_rows.get((leaf_slug, "result"), {}).get(
                                (leaf_rn, ckey), 0
                            )
                else:
                    total = sum(
                        leaf_rows.get((leaf_slug, stmt), {}).get((line.row_no, ckey), 0)
                        for leaf_slug in desc_leaves
                    )
                supp_page: int | None = (
                    overall_supp_pages.get(
                        (stmt, line.row_no),
                        overall_supp_pages.get((stmt, 0)),
                    )
                    if (is_overall_result or is_overall_financial)
                    else None
                )
                supp_sl: int | None = (
                    overall_supp_source_lines.get(
                        (stmt, line.row_no),
                        overall_supp_source_lines.get((stmt, 0)),
                    )
                    if (is_overall_result or is_overall_financial)
                    else None
                )
                target_by_pos[(line.position, ckey)] = (total, supp_page, supp_sl)
                if total != cell.amount_eur:
                    changed_row_ckeys.add((line.row_no, ckey))

        carried_lines: list[PlanLineState] = []
        next_pos = max((ln.position for ln in tbl.lines), default=0)

        # Overall result closing rows: match by statutory Muster 1 role.
        if is_overall_result:
            plan_has_ext = profile.has_extended_overall_result_closing(
                {ln.row_no for ln in tbl.lines if ln.item_no is None and ln.row_no is not None}
            )
            plan_line_by_role: dict[str, PlanLineState] = {}
            for line in tbl.lines:
                if (
                    line.item_no is not None
                    or line.row_no is None
                    or not profile.is_overall_result_closing_row(line.row_no)
                ):
                    continue
                role = profile.overall_result_closing_role(
                    line.row_no,
                    line.label,
                    line.account_groups,
                    has_extended_closing=plan_has_ext,
                )
                if role is not None:
                    plan_line_by_role[role] = line

            for ckey in supp_cols:
                r_annual_in_force = sum(
                    leaf_rows.get((leaf_slug, "result"), {}).get(
                        (
                            profile.partial_result_form(
                                extended=result_leaf_is_27.get(leaf_slug, False)
                            ).result_before_internal,
                            ckey,
                        ),
                        0,
                    )
                    for leaf_slug in desc_leaves
                )

                glob_val, glob_pg, glob_sl, glob_from_supp = _closing_role_value(
                    "global_expense_reduction",
                    ckey,
                    supp_res_closing_by_role,
                    plan_line_by_role,
                )
                res_val, res_pg, res_sl, res_from_supp = _closing_role_value(
                    "reserve_drawdown",
                    ckey,
                    supp_res_closing_by_role,
                    plan_line_by_role,
                )

                if "global_expense_reduction" in plan_line_by_role and glob_from_supp:
                    target_by_pos[
                        (plan_line_by_role["global_expense_reduction"].position, ckey)
                    ] = (
                        glob_val,
                        glob_pg,
                        glob_sl,
                    )
                if "reserve_drawdown" in plan_line_by_role and res_from_supp:
                    target_by_pos[(plan_line_by_role["reserve_drawdown"].position, ckey)] = (
                        res_val,
                        res_pg,
                        res_sl,
                    )
                if "result_after_reserve" in plan_line_by_role:
                    supp_after = supp_res_closing_by_role.get("result_after_reserve")
                    if supp_after is not None and ckey in supp_after[1]:
                        after_val = supp_after[1][ckey]
                        after_pg: int | None = supp_after[0].page
                        after_sl: int | None = supp_after[0].source_line
                    else:
                        after_val = r_annual_in_force - glob_val + res_val
                        after_pg = overall_supp_pages.get(
                            ("result", profile.overall_result.result),
                            overall_supp_pages.get(("result", 0)),
                        )
                        after_sl = overall_supp_source_lines.get(
                            ("result", profile.overall_result.result),
                            overall_supp_source_lines.get(("result", 0)),
                        )
                    target_by_pos[(plan_line_by_role["result_after_reserve"].position, ckey)] = (
                        after_val,
                        after_pg,
                        after_sl,
                    )

            # Carry zero-EUR supplement-only closing rows; hold back if non-zero and unplaceable.
            unmatched_closing: list[tuple[SupplementLine, dict[tuple[str, int | None], int]]] = [
                (sline, new_vals)
                for role, (sline, new_vals) in supp_res_closing_by_role.items()
                if role not in plan_line_by_role
            ]
            unmatched_closing.extend(supp_res_unclassified)
            for sline, new_vals in unmatched_closing:
                nonzero = [(ck, v) for ck, v in new_vals.items() if v != 0]
                if nonzero:
                    ck_bad, val_bad = nonzero[0]
                    overall_hold_errors.append(
                        f"overall result row {sline.row_no} ({sline.label!r}): supplement prints "
                        f"non-zero new ({val_bad}) in {ck_bad} for a closing row absent from the plan"
                    )
                    continue
                if tbl.part == 1:
                    carried_cells: list[PlanCell] = []
                    for ckey in new_vals:
                        if ckey not in plan_col_by_ckey:
                            continue
                        p_col_no, p_kind, p_fy = plan_col_by_ckey[ckey]
                        carried_cells.append(
                            PlanCell(
                                column_no=p_col_no,
                                kind=p_kind,
                                fiscal_year=p_fy,
                                amount_eur=0,
                                document_sha256=supp.sha256,
                                page=sline.page,
                                supplement=supp.supplement,
                                source_line=sline.source_line,
                            )
                        )
                    if carried_cells:
                        carried_cells.sort(key=lambda c: c.column_no)
                        next_pos += 1
                        carried_lines.append(
                            PlanLineState(
                                position=next_pos,
                                row_no=sline.row_no,
                                item_no=None,
                                breakdown=None,
                                is_total=sline.is_total,
                                account_groups=sline.account_groups,
                                label=sline.label,
                                page=sline.page,
                                cells=tuple(carried_cells),
                                source_line=sline.source_line,
                            )
                        )

        # Overall financial cash rows: never leaf sums.
        if is_overall_financial:
            cash_change_row = profile.overall_financial.cash_change
            cash_opening_row = profile.overall_financial.cash_opening
            cash_closing_row = profile.overall_financial.cash_closing
            assert (
                cash_change_row is not None
                and cash_opening_row is not None
                and cash_closing_row is not None
            )
            plan_cash_line_by_row: dict[int, PlanLineState] = {
                line.row_no: line
                for line in tbl.lines
                if line.item_no is None
                and line.row_no is not None
                and profile.is_overall_financial_cash_row(line.row_no)
            }
            for ckey in supp_cols:
                # Years not printed in the supplement's overall financial cash rows
                # (for example post-supplement financial-planning years) stay on the
                # original plan's basis verbatim and are never recomputed.
                if not any(
                    ckey in new_vals for _sl, _pv, new_vals in supp_fin_cash_by_row.values()
                ):
                    continue
                bal_in_force = sum(
                    leaf_rows.get((leaf_slug, "financial"), {}).get(
                        (profile.overall_financial.balance, ckey), 0
                    )
                    for leaf_slug in desc_leaves
                )
                fin_bal_in_force = sum(
                    leaf_rows.get((leaf_slug, "financial"), {}).get(
                        (profile.overall_financial.financing_balance, ckey), 0
                    )
                    for leaf_slug in desc_leaves
                )

                cash_in_force: dict[int, int] = {}
                opening_preserved = False
                for rn in profile.overall_financial.cash_carry_rows:
                    plan_val: int | None = None
                    if rn in plan_cash_line_by_row:
                        for c in plan_cash_line_by_row[rn].cells:
                            if _col_match_key(c.kind, c.fiscal_year) == ckey:
                                plan_val = c.amount_eur
                                break
                    supp_entry = supp_fin_cash_by_row.get(rn)
                    if supp_entry is not None and ckey in supp_entry[2]:
                        supp_prev = supp_entry[1].get(ckey)
                        val = supp_entry[2][ckey]
                        # Never let an unpopulated opening-cash row (previous=0, new=0)
                        # overwrite a printed non-zero opening balance from the plan.
                        if (
                            rn == cash_opening_row
                            and supp_prev == 0
                            and val == 0
                            and plan_val is not None
                            and plan_val != 0
                        ):
                            cash_in_force[rn] = plan_val
                            opening_preserved = True
                            continue
                        cash_in_force[rn] = val
                        if rn in plan_cash_line_by_row:
                            target_by_pos[(plan_cash_line_by_row[rn].position, ckey)] = (
                                val,
                                supp_entry[0].page,
                                supp_entry[0].source_line,
                            )
                    elif plan_val is not None:
                        cash_in_force[rn] = plan_val

                supp_change = supp_fin_cash_by_row.get(cash_change_row)
                if supp_change is not None and ckey in supp_change[2]:
                    change_val = supp_change[2][ckey]
                    change_pg: int | None = supp_change[0].page
                    change_sl: int | None = supp_change[0].source_line
                else:
                    change_val = bal_in_force + fin_bal_in_force
                    change_pg = overall_supp_pages.get(
                        ("financial", profile.overall_financial.balance),
                        overall_supp_pages.get(("financial", 0)),
                    )
                    change_sl = overall_supp_source_lines.get(
                        ("financial", profile.overall_financial.balance),
                        overall_supp_source_lines.get(("financial", 0)),
                    )
                cash_in_force[cash_change_row] = change_val
                if cash_change_row in plan_cash_line_by_row:
                    target_by_pos[(plan_cash_line_by_row[cash_change_row].position, ckey)] = (
                        change_val,
                        change_pg,
                        change_sl,
                    )

                if cash_closing_row in plan_cash_line_by_row:
                    supp_closing = supp_fin_cash_by_row.get(cash_closing_row)
                    if (
                        not opening_preserved
                        and supp_closing is not None
                        and ckey in supp_closing[2]
                    ):
                        closing_val = supp_closing[2][ckey]
                        closing_pg: int | None = supp_closing[0].page
                        closing_sl: int | None = supp_closing[0].source_line
                    else:
                        closing_val = profile.compute_overall_cash_closing(cash_in_force)
                        closing_pg = (
                            supp_closing[0].page
                            if supp_closing is not None
                            else overall_supp_pages.get(
                                ("financial", cash_change_row),
                                overall_supp_pages.get(("financial", 0)),
                            )
                        )
                        closing_sl = (
                            supp_closing[0].source_line
                            if supp_closing is not None
                            else overall_supp_source_lines.get(
                                ("financial", cash_change_row),
                                overall_supp_source_lines.get(("financial", 0)),
                            )
                        )
                    target_by_pos[(plan_cash_line_by_row[cash_closing_row].position, ckey)] = (
                        closing_val,
                        closing_pg,
                        closing_sl,
                    )

            for rn, (sline, _prev_vals, new_vals) in sorted(supp_fin_cash_by_row.items()):
                if rn in plan_cash_line_by_row:
                    continue
                nonzero = [(ck, v) for ck, v in new_vals.items() if v != 0]
                if nonzero:
                    ck_bad, val_bad = nonzero[0]
                    overall_hold_errors.append(
                        f"overall financial row {rn} ({sline.label!r}): supplement prints "
                        f"non-zero new ({val_bad}) in {ck_bad} for a cash row absent from the plan"
                    )
                    continue
                if tbl.part == 1:
                    carried_cells = []
                    for ckey in new_vals:
                        if ckey not in plan_col_by_ckey:
                            continue
                        p_col_no, p_kind, p_fy = plan_col_by_ckey[ckey]
                        carried_cells.append(
                            PlanCell(
                                column_no=p_col_no,
                                kind=p_kind,
                                fiscal_year=p_fy,
                                amount_eur=0,
                                document_sha256=supp.sha256,
                                page=sline.page,
                                supplement=supp.supplement,
                                source_line=sline.source_line,
                            )
                        )
                    if carried_cells:
                        carried_cells.sort(key=lambda c: c.column_no)
                        next_pos += 1
                        carried_lines.append(
                            PlanLineState(
                                position=next_pos,
                                row_no=sline.row_no,
                                item_no=None,
                                breakdown=None,
                                is_total=sline.is_total,
                                account_groups=sline.account_groups,
                                label=sline.label,
                                page=sline.page,
                                cells=tuple(carried_cells),
                                source_line=sline.source_line,
                            )
                        )

        subrow_specs = profile.financial_subrow_specs
        new_lines: list[PlanLineState] = []
        for line in tbl.lines:
            if line.item_no is not None:
                # Statutory overall financial sub-rows (e.g. 35a-35f) are form rows,
                # never droppable account items of a changed parent row.
                if is_overall_financial and line.item_no in subrow_specs:
                    new_lines.append(line)
                    continue
                if any(
                    (line.row_no, _col_match_key(c.kind, c.fiscal_year)) in changed_row_ckeys
                    for c in line.cells
                ):
                    kept_cells: list[PlanCell] = []
                    dropped_any = False
                    parent_supp_page: int | None = (
                        overall_supp_pages.get(
                            (stmt, line.row_no),
                            overall_supp_pages.get((stmt, 0)),
                        )
                        if (is_overall_result or is_overall_financial)
                        else None
                    )
                    parent_supp_sl: int | None = (
                        overall_supp_source_lines.get(
                            (stmt, line.row_no),
                            overall_supp_source_lines.get((stmt, 0)),
                        )
                        if (is_overall_result or is_overall_financial)
                        else None
                    )
                    for cell in line.cells:
                        ckey = _col_match_key(cell.kind, cell.fiscal_year)
                        if (line.row_no, ckey) in changed_row_ckeys:
                            dropped_any = True
                            orig_amt = (
                                cell.replaced_amount_eur
                                if cell.replaced_amount_eur is not None
                                else cell.amount_eur
                            )
                            orig_doc = cell.replaced_document_sha256 or cell.document_sha256
                            orig_pg = (
                                cell.replaced_page
                                if cell.replaced_page is not None
                                else (cell.page if cell.page is not None else line.page)
                            )
                            orig_sl = (
                                cell.replaced_source_line
                                if cell.replaced_source_line is not None
                                else (
                                    cell.source_line
                                    if cell.source_line is not None
                                    else line.source_line
                                )
                            )
                            dropped_cells.append(
                                DroppedItemCell(
                                    unit_slug=tbl.unit_slug,
                                    statement=stmt,
                                    part=tbl.part,
                                    position=line.position,
                                    row_no=line.row_no,
                                    item_no=line.item_no,
                                    breakdown=line.breakdown,
                                    is_total=line.is_total,
                                    account_groups=line.account_groups,
                                    label=line.label,
                                    column_no=cell.column_no,
                                    kind=cell.kind,
                                    fiscal_year=cell.fiscal_year,
                                    amount_eur=orig_amt,
                                    check_status=tbl.check_status,
                                    document_sha256=orig_doc,
                                    page=orig_pg,
                                    supplement=supp.supplement,
                                    supplement_document_sha256=supp.sha256,
                                    supplement_page=parent_supp_page,
                                    item_kind=line.item_kind,
                                    account=line.account,
                                    product=line.product,
                                    source_line=orig_sl,
                                    supplement_source_line=parent_supp_sl,
                                )
                            )
                        else:
                            kept_cells.append(cell)
                    if dropped_any:
                        dropped_items += 1
                    if kept_cells:
                        new_lines.append(
                            PlanLineState(
                                position=line.position,
                                row_no=line.row_no,
                                item_no=line.item_no,
                                breakdown=line.breakdown,
                                is_total=line.is_total,
                                account_groups=line.account_groups,
                                label=line.label,
                                page=line.page,
                                cells=tuple(kept_cells),
                                item_kind=line.item_kind,
                                account=line.account,
                                product=line.product,
                                source_line=line.source_line,
                            )
                        )
                    continue
                new_lines.append(line)
                continue

            new_cells: list[PlanCell] = []
            for cell in line.cells:
                ckey = _col_match_key(cell.kind, cell.fiscal_year)
                if (line.position, ckey) not in target_by_pos:
                    new_cells.append(cell)
                    continue
                new_val, target_page, target_sl = target_by_pos[(line.position, ckey)]
                # Review 2 L2: if this supplement did not change the figure already in force,
                # preserve the existing cell attribution (original plan or an earlier supplement).
                if new_val == cell.amount_eur:
                    new_cells.append(cell)
                    continue
                orig_info = original_row_by_key.get(
                    (tbl.unit_slug, stmt, tbl.part, line.position, ckey)
                )
                if orig_info is not None:
                    orig_val, orig_sha, orig_page, orig_sl = orig_info
                else:
                    orig_val, orig_sha, orig_page, orig_sl = (
                        cell.amount_eur,
                        cell.document_sha256,
                        cell.page,
                        cell.source_line if cell.source_line is not None else line.source_line,
                    )

                if new_val != orig_val:
                    if is_overall_result or is_overall_financial:
                        supp_page = target_page
                        supp_cell_sl = target_sl
                        derived_kind: str | None = None
                    else:
                        # Intermediate upper units (Sachbereich, Budgetgruppe) are not printed in
                        # the supplement; their figures in force are computed from leaves in force.
                        supp_page = None
                        supp_cell_sl = None
                        derived_kind = "upper_sum"
                    new_cells.append(
                        PlanCell(
                            column_no=cell.column_no,
                            kind=cell.kind,
                            fiscal_year=cell.fiscal_year,
                            amount_eur=new_val,
                            document_sha256=supp.sha256,
                            page=supp_page,
                            supplement=supp.supplement,
                            replaced_amount_eur=orig_val,
                            replaced_document_sha256=orig_sha,
                            replaced_page=orig_page,
                            supplement_derived=derived_kind,
                            source_line=supp_cell_sl,
                            replaced_source_line=orig_sl,
                        )
                    )
                else:
                    new_cells.append(
                        PlanCell(
                            column_no=cell.column_no,
                            kind=cell.kind,
                            fiscal_year=cell.fiscal_year,
                            amount_eur=orig_val,
                            document_sha256=orig_sha,
                            page=orig_page,
                            source_line=orig_sl,
                        )
                    )
            new_lines.append(
                PlanLineState(
                    position=line.position,
                    row_no=line.row_no,
                    item_no=line.item_no,
                    breakdown=line.breakdown,
                    is_total=line.is_total,
                    account_groups=line.account_groups,
                    label=line.label,
                    page=line.page,
                    cells=tuple(new_cells),
                    item_kind=line.item_kind,
                    account=line.account,
                    product=line.product,
                    source_line=line.source_line,
                )
            )
        new_lines.extend(carried_lines)
        updated_tables.append(
            PlanTableState(
                table_id=tbl.table_id,
                unit_slug=tbl.unit_slug,
                statement=tbl.statement,
                part=tbl.part,
                check_status=tbl.check_status,
                lines=tuple(new_lines),
            )
        )

    return updated_tables, dropped_items, dropped_cells, overall_hold_errors


def _check_overall_new_against_leaves(
    *,
    supp: LoadedSupplement,
    overall_tables: Sequence[SupplementTable],
    tree: PlanTree,
    candidate_tables: Sequence[PlanTableState],
    fin_leaves: Collection[str],
    profile: StateProfile,
) -> list[str]:
    """Verify every printed row of both overall plans against leaves and figures in force."""
    derived_fin = _derived_financing_by_unit(candidate_tables, profile=profile)
    res_leaf_maps: dict[str, dict[tuple[int, tuple[str, int | None]], int]] = {}
    res_leaf_is_27: dict[str, bool] = {}
    for slug in tree.leaves:
        row_map, _has, is_27 = _unit_current_row_map(
            candidate_tables, derived_fin, slug, "result", profile=profile
        )
        res_leaf_maps[slug] = row_map
        res_leaf_is_27[slug] = is_27
    fin_leaf_maps = {
        slug: _unit_current_row_map(
            candidate_tables, derived_fin, slug, "financial", profile=profile
        )[0]
        for slug in fin_leaves
    }

    # Index the plan's overall tables in force (if present).
    overall_plan_res_tbl = next(
        (
            t
            for t in sorted(candidate_tables, key=lambda tbl: tbl.part)
            if t.statement == "result" and tree.units[t.unit_slug].level == OVERALL_PLAN_UNIT.level
        ),
        None,
    )
    overall_plan_fin_tbl = next(
        (
            t
            for t in sorted(candidate_tables, key=lambda tbl: tbl.part)
            if t.statement == "financial"
            and tree.units[t.unit_slug].level == OVERALL_PLAN_UNIT.level
        ),
        None,
    )

    in_force_res_rows: dict[tuple[int, tuple[str, int | None]], int] = {}
    in_force_res_closing: dict[tuple[str, tuple[str, int | None]], int] = {}
    if overall_plan_res_tbl is not None:
        plan_res_has_ext = profile.has_extended_overall_result_closing(
            {
                ln.row_no
                for ln in overall_plan_res_tbl.lines
                if ln.item_no is None and ln.row_no is not None
            }
        )
        for line in overall_plan_res_tbl.lines:
            if line.item_no is not None or line.row_no is None:
                continue
            if not profile.is_overall_result_closing_row(line.row_no):
                for cell in line.cells:
                    in_force_res_rows[
                        (line.row_no, _col_match_key(cell.kind, cell.fiscal_year))
                    ] = cell.amount_eur
            else:
                role = profile.overall_result_closing_role(
                    line.row_no,
                    line.label,
                    line.account_groups,
                    has_extended_closing=plan_res_has_ext,
                )
                if role is not None:
                    for cell in line.cells:
                        in_force_res_closing[
                            (role, _col_match_key(cell.kind, cell.fiscal_year))
                        ] = cell.amount_eur

    in_force_fin_rows: dict[tuple[int, tuple[str, int | None]], int] = {}
    if overall_plan_fin_tbl is not None:
        for line in overall_plan_fin_tbl.lines:
            if line.item_no is not None or line.row_no is None:
                continue
            for cell in line.cells:
                in_force_fin_rows[(line.row_no, _col_match_key(cell.kind, cell.fiscal_year))] = (
                    cell.amount_eur
                )

    errors: list[str] = []
    for ov_tbl in overall_tables:
        col_pairs = _extract_supplement_column_pairs(ov_tbl)
        prev_col_to_key = {prev_col: ckey for ckey, (prev_col, _new_col) in col_pairs.items()}
        new_col_to_key = {new_col: ckey for ckey, (_prev_col, new_col) in col_pairs.items()}

        if ov_tbl.statement == "result":
            ov_has_ext = profile.has_extended_overall_result_closing(
                {ln.row_no for ln in ov_tbl.lines if ln.item_no is None and ln.row_no is not None}
            )
            supp_closing_vals: dict[tuple[str, tuple[str, int | None]], int] = {}
            supp_closing_row_no: dict[tuple[str, tuple[str, int | None]], int] = {}
            checked_ckeys: set[tuple[str, int | None]] = set()
            for line in ov_tbl.lines:
                if line.item_no is not None or line.row_no is None:
                    continue
                for cell in line.cells:
                    ckey = new_col_to_key.get(cell.column_no)
                    if ckey is None:
                        continue
                    checked_ckeys.add(ckey)
                    if not profile.is_overall_result_closing_row(line.row_no):
                        if (
                            profile.overall_to_partial_result_row(line.row_no, extended=False)
                            is None
                        ):
                            continue
                        leaf_sum = 0
                        for slug, m in res_leaf_maps.items():
                            leaf_rn = _result_leaf_row_no(
                                line.row_no,
                                parent_is_overall=True,
                                parent_is_27=False,
                                leaf_is_27=res_leaf_is_27[slug],
                                profile=profile,
                            )
                            if leaf_rn is not None:
                                leaf_sum += m.get((leaf_rn, ckey), 0)
                        if leaf_sum != cell.amount_eur:
                            errors.append(
                                f"overall result row {line.row_no}: printed new {cell.amount_eur} "
                                f"!= leaf sum in force {leaf_sum}"
                            )
                        if line.row_no == profile.overall_result.result:
                            # Also check partial closing row (internal charges must balance to 0).
                            leaf_sum_closing = sum(
                                m.get(
                                    (
                                        profile.partial_result_form(
                                            extended=res_leaf_is_27[slug]
                                        ).result,
                                        ckey,
                                    ),
                                    0,
                                )
                                for slug, m in res_leaf_maps.items()
                            )
                            if leaf_sum_closing != cell.amount_eur:
                                errors.append(
                                    f"overall result row {profile.overall_result.result} vs partial "
                                    f"closing row: printed new {cell.amount_eur} != leaf sum in "
                                    f"force {leaf_sum_closing}"
                                )
                        if overall_plan_res_tbl is not None:
                            if_val = in_force_res_rows.get((line.row_no, ckey))
                            if if_val != cell.amount_eur:
                                errors.append(
                                    f"overall result row {line.row_no}: printed new {cell.amount_eur} "
                                    f"!= gesamthaushalt in force {if_val}"
                                )
                    else:
                        role = profile.overall_result_closing_role(
                            line.row_no,
                            line.label,
                            line.account_groups,
                            has_extended_closing=ov_has_ext,
                        )
                        if role is None:
                            if cell.amount_eur != 0:
                                errors.append(
                                    f"overall result row {line.row_no} ({line.label!r}): "
                                    f"unrecognised non-zero closing row ({cell.amount_eur})"
                                )
                            continue
                        supp_closing_vals[(role, ckey)] = cell.amount_eur
                        supp_closing_row_no[(role, ckey)] = line.row_no
                        if overall_plan_res_tbl is not None:
                            if_val = in_force_res_closing.get((role, ckey))
                            if if_val != cell.amount_eur:
                                errors.append(
                                    f"overall result row {line.row_no} ({role}): printed new "
                                    f"{cell.amount_eur} != gesamthaushalt in force {if_val}"
                                )

            for ckey in checked_ckeys:
                if ("result_after_reserve", ckey) not in supp_closing_vals:
                    continue
                leaf_sum_annual = sum(
                    m.get(
                        (
                            profile.partial_result_form(
                                extended=res_leaf_is_27[slug]
                            ).result_before_internal,
                            ckey,
                        ),
                        0,
                    )
                    for slug, m in res_leaf_maps.items()
                )
                glob_red = supp_closing_vals.get(("global_expense_reduction", ckey), 0)
                reserve = supp_closing_vals.get(("reserve_drawdown", ckey), 0)
                expected_after = leaf_sum_annual - glob_red + reserve
                printed_after = supp_closing_vals[("result_after_reserve", ckey)]
                if printed_after != expected_after:
                    after_rn = supp_closing_row_no[("result_after_reserve", ckey)]
                    errors.append(
                        f"overall result row {after_rn} (result_after_reserve): printed new "
                        f"{printed_after} != row {profile.overall_result.result} ({leaf_sum_annual}) "
                        f"- global reduction ({glob_red}) + reserve ({reserve}) = {expected_after}"
                    )

        elif ov_tbl.statement == "financial":
            bal_row = profile.overall_financial.balance
            fin_bal_row = profile.overall_financial.financing_balance
            cash_change_row = profile.overall_financial.cash_change
            cash_opening_row = profile.overall_financial.cash_opening
            cash_other_out_row = profile.overall_financial.cash_other_out
            cash_other_in_row = profile.overall_financial.cash_other_in
            cash_closing_row = profile.overall_financial.cash_closing
            assert (
                cash_change_row is not None
                and cash_opening_row is not None
                and cash_other_out_row is not None
                and cash_other_in_row is not None
                and cash_closing_row is not None
            )
            supp_cash_prev_vals: dict[tuple[int, tuple[str, int | None]], int] = {}
            supp_cash_vals: dict[tuple[int, tuple[str, int | None]], int] = {}
            checked_ckeys: set[tuple[str, int | None]] = set()
            for line in ov_tbl.lines:
                if (
                    line.item_no is not None
                    or line.row_no is None
                    or not profile.is_overall_financial_cash_row(line.row_no)
                ):
                    continue
                for cell in line.cells:
                    prev_ckey = prev_col_to_key.get(cell.column_no)
                    if prev_ckey is not None:
                        supp_cash_prev_vals[(line.row_no, prev_ckey)] = cell.amount_eur
                    new_ckey = new_col_to_key.get(cell.column_no)
                    if new_ckey is not None:
                        supp_cash_vals[(line.row_no, new_ckey)] = cell.amount_eur
                        checked_ckeys.add(new_ckey)

            preserved_opening_ckeys: set[tuple[str, int | None]] = set()
            if overall_plan_fin_tbl is not None:
                for ckey in checked_ckeys:
                    if (
                        supp_cash_prev_vals.get((cash_opening_row, ckey)) == 0
                        and supp_cash_vals.get((cash_opening_row, ckey)) == 0
                        and in_force_fin_rows.get((cash_opening_row, ckey), 0) != 0
                    ):
                        preserved_opening_ckeys.add(ckey)

            for line in ov_tbl.lines:
                if line.item_no is not None or line.row_no is None:
                    continue
                for cell in line.cells:
                    ckey = new_col_to_key.get(cell.column_no)
                    if ckey is None:
                        continue
                    checked_ckeys.add(ckey)
                    if not profile.is_overall_financial_cash_row(line.row_no):
                        leaf_sum = sum(
                            m.get((line.row_no, ckey), 0) for m in fin_leaf_maps.values()
                        )
                        if leaf_sum != cell.amount_eur:
                            errors.append(
                                f"overall financial row {line.row_no}: printed new {cell.amount_eur} "
                                f"!= leaf sum in force {leaf_sum}"
                            )
                        if overall_plan_fin_tbl is not None:
                            if_val = in_force_fin_rows.get((line.row_no, ckey))
                            if if_val != cell.amount_eur:
                                errors.append(
                                    f"overall financial row {line.row_no}: printed new "
                                    f"{cell.amount_eur} != gesamthaushalt in force {if_val}"
                                )
                    else:
                        if overall_plan_fin_tbl is not None:
                            if ckey in preserved_opening_ckeys and line.row_no in (
                                cash_opening_row,
                                cash_closing_row,
                            ):
                                continue
                            if_val = in_force_fin_rows.get((line.row_no, ckey))
                            if if_val != cell.amount_eur:
                                errors.append(
                                    f"overall financial row {line.row_no}: printed new "
                                    f"{cell.amount_eur} != gesamthaushalt in force {if_val}"
                                )

            for ckey in checked_ckeys:
                leaf_sum_bal = sum(m.get((bal_row, ckey), 0) for m in fin_leaf_maps.values())
                leaf_sum_fin_bal = sum(
                    m.get((fin_bal_row, ckey), 0) for m in fin_leaf_maps.values()
                )
                if (cash_change_row, ckey) in supp_cash_vals:
                    expected_change = leaf_sum_bal + leaf_sum_fin_bal
                    if supp_cash_vals[(cash_change_row, ckey)] != expected_change:
                        errors.append(
                            f"overall financial row {cash_change_row}: printed new "
                            f"{supp_cash_vals[(cash_change_row, ckey)]} != row {bal_row} "
                            f"({leaf_sum_bal}) + row {fin_bal_row} ({leaf_sum_fin_bal}) = "
                            f"{expected_change}"
                        )
                if (cash_closing_row, ckey) in supp_cash_vals:
                    c_change = supp_cash_vals.get(
                        (cash_change_row, ckey), leaf_sum_bal + leaf_sum_fin_bal
                    )
                    c_open = supp_cash_vals.get(
                        (cash_opening_row, ckey),
                        in_force_fin_rows.get((cash_opening_row, ckey), 0),
                    )
                    c_out = supp_cash_vals.get(
                        (cash_other_out_row, ckey),
                        in_force_fin_rows.get((cash_other_out_row, ckey), 0),
                    )
                    c_in = supp_cash_vals.get(
                        (cash_other_in_row, ckey),
                        in_force_fin_rows.get((cash_other_in_row, ckey), 0),
                    )
                    expected_closing = profile.compute_overall_cash_closing(
                        {
                            cash_change_row: c_change,
                            cash_opening_row: c_open,
                            cash_other_out_row: c_out,
                            cash_other_in_row: c_in,
                        }
                    )
                    if supp_cash_vals[(cash_closing_row, ckey)] != expected_closing:
                        errors.append(
                            f"overall financial row {cash_closing_row}: printed new "
                            f"{supp_cash_vals[(cash_closing_row, ckey)]} != row {cash_change_row} "
                            f"({c_change}) + row {cash_opening_row} ({c_open}) - row "
                            f"{cash_other_out_row} ({c_out}) + row {cash_other_in_row} ({c_in}) = "
                            f"{expected_closing}"
                        )
                    if overall_plan_fin_tbl is not None and ckey in preserved_opening_ckeys:
                        preserved_open = in_force_fin_rows.get((cash_opening_row, ckey), 0)
                        expected_in_force_closing = profile.compute_overall_cash_closing(
                            {
                                cash_change_row: c_change,
                                cash_opening_row: preserved_open,
                                cash_other_out_row: c_out,
                                cash_other_in_row: c_in,
                            }
                        )
                        actual_in_force_closing = in_force_fin_rows.get((cash_closing_row, ckey))
                        if actual_in_force_closing != expected_in_force_closing:
                            errors.append(
                                f"overall financial row {cash_closing_row}: gesamthaushalt in force "
                                f"{actual_in_force_closing} != preserved opening ({preserved_open}) "
                                f"+ cash change ({c_change}) = {expected_in_force_closing}"
                            )

    return errors


def apply_supplements(
    *,
    plan_year: int,
    plan_sha256: str,
    tree: PlanTree,
    plan_unit_codes: Mapping[str, str | None],
    plan_tables: Sequence[PlanTableState],
    supplements: Sequence[LoadedSupplement],
    supplement_units: Sequence[SupplementUnit] = (),
    plan_load_id: int | None = None,
    profile: StateProfile,
) -> SupplementEvaluation:
    """Evaluate and apply all loaded supplementary budgets for one plan year in order.

    Every supplement is checked all-or-nothing (Requirements 3 to 5):
    - Every table must be ``exact`` or ``rounding``.
    - Every partial table must match a unique plan unit (by framework code,
      disambiguated by exact ``previous`` row equality, or by a reviewed
      ``[[supplement_unit]]`` entry).
    - Every non-partial matched table's ``previous`` column must equal the
      plan's current amounts on every printed row.
    - The resulting sums of all leaves in force must equal the supplement's
      printed overall result and financial plans (``new`` column) on every row.

    A failing supplement is held back in full with its reason and leaves the
    plan (or earlier applied supplements) untouched.
    """
    current_tables = list(plan_tables)
    fin_leaves = _financial_leaves(tree, current_tables)

    # Snapshot the plan as first decided for replaced_* provenance.
    original_row_by_key: dict[
        tuple[str, str, int, int, tuple[str, int | None]],
        tuple[int, str, int | None, int | None],
    ] = {}
    original_item_by_key: dict[
        tuple[str, str, int, int | None, str, tuple[str, int | None]],
        tuple[int, str, int | None, int | None],
    ] = {}
    for tbl in current_tables:
        for line in tbl.lines:
            for cell in line.cells:
                ckey = _col_match_key(cell.kind, cell.fiscal_year)
                orig_pg = cell.page if cell.page is not None else line.page
                orig_sl = cell.source_line if cell.source_line is not None else line.source_line
                if line.item_no is None:
                    original_row_by_key[
                        (tbl.unit_slug, tbl.statement, tbl.part, line.position, ckey)
                    ] = (
                        cell.amount_eur,
                        cell.document_sha256,
                        orig_pg,
                        orig_sl,
                    )
                else:
                    original_item_by_key[
                        (tbl.unit_slug, tbl.statement, tbl.part, line.row_no, line.item_no, ckey)
                    ] = (cell.amount_eur, cell.document_sha256, orig_pg, orig_sl)
    original_derived_fin = _derived_financing_by_unit(current_tables, profile=profile)

    # Index published plan units by normalized framework code (including [[assign]])
    # and by printed (level, key) for codeless supplement units.
    plan_units_by_norm_code: dict[str, list[str]] = defaultdict(list)
    plan_units_by_level_key: dict[tuple[str, str], list[str]] = defaultdict(list)
    for slug, unit in tree.units.items():
        norm = profile.normalize_framework_code(plan_unit_codes.get(slug))
        if norm is not None:
            plan_units_by_norm_code[norm].append(slug)
        if unit.key is not None:
            plan_units_by_level_key[(unit.level, unit.key)].append(slug)

    applied_list: list[AppliedSupplement] = []
    held_back_list: list[HeldBackSupplement] = []
    all_dropped_cells: list[DroppedItemCell] = []
    all_overall_cells: dict[tuple[str, int, int, int], SupplementOverallCell] = {}

    for supp in sorted(supplements, key=lambda s: s.supplement):
        # Validate reviewed [[supplement_unit]] entries targeting this supplement.
        supp_entries = [
            entry
            for entry in supplement_units
            if entry.plan_year == plan_year and entry.supplement == supp.supplement
        ]
        for entry in supp_entries:
            if entry.plan_slug not in tree.units:
                msg = (
                    "Invalid supplement_unit entry in corrections.toml "
                    f"(plan unit {entry.plan_slug!r} does not exist in plan {plan_year}): "
                    f"{entry.describe()}"
                )
                raise CorrectionsError(msg)
            if not any(_match_supplement_unit_entry(entry, t) for t in supp.tables):
                msg = (
                    "Unknown supplement_unit entry in corrections.toml "
                    f"(matches no table in plan {plan_year} supplement {supp.supplement}): "
                    f"{entry.describe()}"
                )
                raise CorrectionsError(msg)

        # Check L1: supplement must target the current base plan load (hold back if plan was reloaded).
        if (
            plan_load_id is not None
            and supp.amends_load_id is not None
            and supp.amends_load_id != plan_load_id
        ):
            reason = (
                f"supplement {supp.supplement} was loaded against superseded plan load "
                f"{supp.amends_load_id} (current plan load is {plan_load_id}); "
                "reload the supplement"
            )
            held_back_list.append(
                HeldBackSupplement(
                    plan_year=plan_year,
                    supplement=supp.supplement,
                    document_sha256=supp.sha256,
                    title=supp.title,
                    reason=reason,
                )
            )
            continue

        # Check 5a: every table of the supplement must be exact or rounding.
        bad_tables = [
            t for t in supp.tables if t.check_status not in ALLOWED_SUPPLEMENT_CHECK_STATUSES
        ]
        if bad_tables:
            first_details = "; ".join(
                f"{t.unit_level} {t.unit_key or t.unit_slug} ({t.statement} p.{t.pages[0] if t.pages else '?'}): "
                f"{t.check_status}" + (f" ({t.check_notes})" if t.check_notes else "")
                for t in bad_tables[:3]
            )
            reason = (
                f"supplement {supp.supplement} has {len(bad_tables)} of {len(supp.tables)} "
                f"table(s) not exact/rounding ({first_details})"
            )
            held_back_list.append(
                HeldBackSupplement(
                    plan_year=plan_year,
                    supplement=supp.supplement,
                    document_sha256=supp.sha256,
                    title=supp.title,
                    reason=reason,
                )
            )
            continue

        current_derived_fin = _derived_financing_by_unit(current_tables, profile=profile)
        overall_tables = [t for t in supp.tables if t.unit_level == OVERALL_PLAN_UNIT.level]
        partial_tables = [t for t in supp.tables if t.unit_level != OVERALL_PLAN_UNIT.level]

        # Check 5c prerequisite (M1): both overall result and overall financial plans must be read
        # with previous/new columns so reconciliation against leaves is never vacuous.
        overall_stmts = {t.statement for t in overall_tables}
        missing_overall_reason: str | None = None
        if "result" not in overall_stmts:
            missing_overall_reason = "overall result plan not read"
        elif "financial" not in overall_stmts:
            missing_overall_reason = "overall financial plan not read"
        else:
            for ov_tbl in overall_tables:
                if not _extract_supplement_column_pairs(ov_tbl):
                    missing_overall_reason = (
                        f"overall {ov_tbl.statement} plan has no previous/new columns"
                    )
                    break
        if missing_overall_reason is not None:
            held_back_list.append(
                HeldBackSupplement(
                    plan_year=plan_year,
                    supplement=supp.supplement,
                    document_sha256=supp.sha256,
                    title=supp.title,
                    reason=missing_overall_reason,
                )
            )
            continue

        # Check 3 & 5b: match each partial supplement table to a plan unit and verify previous.
        matched_pairs: list[tuple[SupplementTable, str, bool]] = []
        applied_su_records: list[AppliedSupplementUnit] = []
        seen_target_stmt: set[tuple[str, str]] = set()
        hold_reason: str | None = None

        for st in partial_tables:
            matching_entries = [e for e in supp_entries if _match_supplement_unit_entry(e, st)]
            if len(matching_entries) > 1:
                msg = (
                    "Ambiguous supplement_unit entries in corrections.toml for "
                    f"{st.unit_level} {st.unit_key or st.unit_slug} ({st.statement})"
                )
                raise CorrectionsError(msg)

            if matching_entries:
                entry = matching_entries[0]
                target_slug = entry.plan_slug
                is_partial = entry.partial
                diffs = _compare_previous_rows(
                    st,
                    target_slug,
                    current_tables,
                    current_derived_fin,
                    unamended_rows=entry.unamended_rows if is_partial else (),
                    profile=profile,
                )
                if diffs:
                    hold_reason = f"previous differs from plan: {diffs[0]}"
                    break
                target_unit = tree.units[target_slug]
                applied_su_records.append(
                    AppliedSupplementUnit(
                        plan_year=plan_year,
                        supplement=supp.supplement,
                        statement=entry.statement,
                        supp_slug=st.unit_slug,
                        supp_level=st.unit_level,
                        supp_key=st.unit_key,
                        supp_name=st.unit_name,
                        plan_slug=target_slug,
                        plan_level=target_unit.level,
                        plan_key=target_unit.key,
                        plan_name=target_unit.name,
                        partial=is_partial,
                        reason=entry.reason,
                        unamended_rows=entry.unamended_rows,
                        note=entry.note,
                        note_en=entry.note_en,
                    )
                )
            else:
                norm_code = profile.normalize_framework_code(
                    st.unit_code
                ) or profile.normalize_framework_code(st.unit_key)
                if norm_code is None:
                    hold_reason = (
                        f"supplement unit {st.unit_level} {st.unit_slug!r} ({st.statement}) "
                        "has no framework code or key"
                    )
                    break
                candidates = plan_units_by_norm_code.get(norm_code, [])
                if not candidates and st.unit_code is None and st.unit_key is not None:
                    candidates = plan_units_by_level_key.get((st.unit_level, st.unit_key), [])
                if not candidates:
                    hold_reason = (
                        f"no plan unit matches supplement {st.unit_level} {st.unit_key or st.unit_slug} "
                        f"code {norm_code!r} ({st.statement})"
                    )
                    break
                if len(candidates) == 1:
                    target_slug = candidates[0]
                    diffs = _compare_previous_rows(
                        st, target_slug, current_tables, current_derived_fin, profile=profile
                    )
                    if diffs:
                        hold_reason = f"previous differs from plan: {diffs[0]}"
                        break
                else:
                    diffs_by_cand = {
                        cand: _compare_previous_rows(
                            st, cand, current_tables, current_derived_fin, profile=profile
                        )
                        for cand in candidates
                    }
                    exact = [cand for cand in candidates if not diffs_by_cand[cand]]
                    if len(exact) == 1:
                        target_slug = exact[0]
                    elif not exact:
                        cand_desc = ", ".join(candidates)
                        closest = min(candidates, key=lambda cand: len(diffs_by_cand[cand]))
                        first_diff = diffs_by_cand[closest][0]
                        hold_reason = (
                            f"ambiguous framework code {norm_code!r} ({st.statement}) matches "
                            f"plan units [{cand_desc}], none match previous ({first_diff}); "
                            "add [[supplement_unit]] in corrections.toml"
                        )
                        break
                    else:
                        cand_desc = ", ".join(exact)
                        hold_reason = (
                            f"ambiguous framework code {norm_code!r} ({st.statement}) matches "
                            f"multiple plan units with identical previous [{cand_desc}]; "
                            "add [[supplement_unit]] in corrections.toml"
                        )
                        break
                is_partial = False

            if (target_slug, st.statement) in seen_target_stmt:
                hold_reason = (
                    f"multiple supplement tables map to plan unit {target_slug} ({st.statement})"
                )
                break
            seen_target_stmt.add((target_slug, st.statement))
            matched_pairs.append((st, target_slug, is_partial))

        if hold_reason is not None:
            held_back_list.append(
                HeldBackSupplement(
                    plan_year=plan_year,
                    supplement=supp.supplement,
                    document_sha256=supp.sha256,
                    title=supp.title,
                    reason=hold_reason,
                )
            )
            continue

        # Check for non-zero row 18 (Globale Minderaufwendungen) on a 27-row result supplement
        # applied to a 26-row plan table.
        for st, target_slug, _is_partial in matched_pairs:
            if st.statement != "result" or not _is_27_row_result(st.lines, profile=profile):
                continue
            target_tables = [
                t for t in current_tables if t.unit_slug == target_slug and t.statement == "result"
            ]
            if target_tables and not _is_27_row_result(target_tables[0].lines, profile=profile):
                col_pairs = _extract_supplement_column_pairs(st)
                new_cols = {new_c for _p, new_c in col_pairs.values()}
                global_cut_row = profile.partial_result_27.global_expense_reduction
                for line in st.lines:
                    if line.item_no is None and line.row_no == global_cut_row:
                        for cell in line.cells:
                            if cell.column_no in new_cols and cell.amount_eur != 0:
                                hold_reason = (
                                    f"unit {target_slug} (result): 27-row supplement prints non-zero "
                                    f"row {global_cut_row} ({cell.amount_eur}) on a 26-row plan table"
                                )
                                break
                if hold_reason is not None:
                    break

        if hold_reason is not None:
            held_back_list.append(
                HeldBackSupplement(
                    plan_year=plan_year,
                    supplement=supp.supplement,
                    document_sha256=supp.sha256,
                    title=supp.title,
                    reason=hold_reason,
                )
            )
            continue

        # Apply supplement tables to a candidate copy of current_tables.
        candidate_tables = list(current_tables)
        dropped_items = 0
        supp_dropped_cells: list[DroppedItemCell] = []
        supplemented_cols_by_stmt: dict[str, set[tuple[str, int | None]]] = defaultdict(set)
        matched_by_unit_stmt: dict[tuple[str, str], tuple[SupplementTable, bool]] = {
            (target_slug, st.statement): (st, is_partial)
            for st, target_slug, is_partial in matched_pairs
        }

        min_part_by_unit_stmt: dict[tuple[str, str], int] = {}
        item_target_part_by_unit_stmt: dict[tuple[str, str], int] = {}
        for tbl in candidate_tables:
            key_us = (tbl.unit_slug, tbl.statement)
            if key_us not in min_part_by_unit_stmt or tbl.part < min_part_by_unit_stmt[key_us]:
                min_part_by_unit_stmt[key_us] = tbl.part
            if any(ln.item_no is not None for ln in tbl.lines):
                item_target_part_by_unit_stmt.setdefault(key_us, tbl.part)
        for key_us, min_part in min_part_by_unit_stmt.items():
            item_target_part_by_unit_stmt.setdefault(key_us, min_part)

        next_tables: list[PlanTableState] = []
        for tbl in candidate_tables:
            match = matched_by_unit_stmt.get((tbl.unit_slug, tbl.statement))
            if match is None:
                next_tables.append(tbl)
                continue
            st, is_partial = match
            col_pairs = _extract_supplement_column_pairs(st)
            for ckey in col_pairs:
                supplemented_cols_by_stmt[tbl.statement].add(ckey)

            supp_is_27 = tbl.statement == "result" and _is_27_row_result(st.lines, profile=profile)
            plan_is_27 = tbl.statement == "result" and _is_27_row_result(tbl.lines, profile=profile)

            # Index supplement rows and items by mapped plan row number.
            supp_rows_by_plan_rn: dict[int, SupplementLine] = {}
            supp_items_by_plan_key: dict[tuple[int, str], SupplementLine] = {}
            for sline in st.lines:
                if sline.row_no is None:
                    continue
                prn = _supp_row_to_plan_row(
                    statement=tbl.statement,
                    supp_is_27=supp_is_27,
                    plan_is_27=plan_is_27,
                    supp_row_no=sline.row_no,
                    profile=profile,
                )
                if prn is None:
                    continue
                if sline.item_no is None:
                    supp_rows_by_plan_rn[prn] = sline
                else:
                    supp_items_by_plan_key[(prn, sline.item_no)] = sline

            supp_has_explicit_financing = tbl.statement == "financial" and any(
                rn in profile.partial_financial.financing_rows for rn in supp_rows_by_plan_rn
            )

            # Map plan's existing columns: col_match_key -> (column_no, kind, fiscal_year).
            plan_col_by_ckey: dict[tuple[str, int | None], tuple[int, str, int | None]] = {}
            for line in tbl.lines:
                for cell in line.cells:
                    ckey = _col_match_key(cell.kind, cell.fiscal_year)
                    plan_col_by_ckey.setdefault(ckey, (cell.column_no, cell.kind, cell.fiscal_year))

            existing_row_nos = {line.row_no for line in tbl.lines if line.item_no is None}
            existing_item_keys = {
                (line.row_no, line.item_no) for line in tbl.lines if line.item_no is not None
            }
            # Track which (row_no, ckey) cells actually change on this table so items below
            # rows reprinted unchanged stay in force (Passing-review F1).
            changed_row_ckeys: set[tuple[int, tuple[str, int | None]]] = set()
            for rline in tbl.lines:
                if rline.item_no is not None or rline.row_no is None:
                    continue
                sline = supp_rows_by_plan_rn.get(rline.row_no)
                if sline is None:
                    continue
                s_by_col = {c.column_no: c.amount_eur for c in sline.cells}
                seen_ckeys: set[tuple[str, int | None]] = set()
                for rcell in rline.cells:
                    ckey = _col_match_key(rcell.kind, rcell.fiscal_year)
                    pair = col_pairs.get(ckey)
                    if pair is None or pair[1] not in s_by_col:
                        continue
                    seen_ckeys.add(ckey)
                    prev_col, new_col = pair
                    s_new = s_by_col[new_col]
                    s_prev = s_by_col.get(prev_col, rcell.amount_eur)
                    new_val = rcell.amount_eur + (s_new - s_prev) if is_partial else s_new
                    if new_val != rcell.amount_eur:
                        changed_row_ckeys.add((rline.row_no, ckey))
                for ckey, (prev_col, new_col) in col_pairs.items():
                    if (
                        ckey in seen_ckeys
                        or ckey not in plan_col_by_ckey
                        or new_col not in s_by_col
                    ):
                        continue
                    s_new = s_by_col[new_col]
                    s_prev = s_by_col.get(prev_col, 0)
                    new_val = s_new - s_prev if is_partial else s_new
                    if new_val != 0:
                        changed_row_ckeys.add((rline.row_no, ckey))

            new_lines: list[PlanLineState] = []

            for line in tbl.lines:
                if line.item_no is None:
                    sline = supp_rows_by_plan_rn.get(line.row_no)
                    if sline is None:
                        new_lines.append(line)
                        continue
                    s_by_col = {c.column_no: c.amount_eur for c in sline.cells}
                    existing_cells_by_ckey = {
                        _col_match_key(c.kind, c.fiscal_year): c for c in line.cells
                    }
                    updated_cells: list[PlanCell] = []
                    handled_ckeys: set[tuple[str, int | None]] = set()
                    for cell in line.cells:
                        ckey = _col_match_key(cell.kind, cell.fiscal_year)
                        pair = col_pairs.get(ckey)
                        if pair is None:
                            updated_cells.append(cell)
                            continue
                        prev_col, new_col = pair
                        if new_col not in s_by_col:
                            updated_cells.append(cell)
                            continue
                        handled_ckeys.add(ckey)
                        s_new = s_by_col[new_col]
                        s_prev = s_by_col.get(prev_col, cell.amount_eur)
                        new_val = cell.amount_eur + (s_new - s_prev) if is_partial else s_new
                        # Review 2 L2: if this supplement reprints the value already in force,
                        # preserve the existing cell attribution (plan or earlier supplement).
                        if new_val == cell.amount_eur:
                            updated_cells.append(cell)
                            continue
                        orig_info = original_row_by_key.get(
                            (tbl.unit_slug, tbl.statement, tbl.part, line.position, ckey)
                        )
                        if orig_info is not None:
                            orig_val, orig_sha, orig_page, orig_sl = orig_info
                        else:
                            orig_val, orig_sha, orig_page, orig_sl = (
                                cell.amount_eur,
                                cell.document_sha256,
                                line.page,
                                line.source_line,
                            )
                        if new_val != orig_val:
                            updated_cells.append(
                                PlanCell(
                                    column_no=cell.column_no,
                                    kind=cell.kind,
                                    fiscal_year=cell.fiscal_year,
                                    amount_eur=new_val,
                                    document_sha256=supp.sha256,
                                    page=sline.page,
                                    supplement=supp.supplement,
                                    replaced_amount_eur=orig_val,
                                    replaced_document_sha256=orig_sha,
                                    replaced_page=orig_page,
                                    supplement_derived="partial_delta" if is_partial else None,
                                    source_line=sline.source_line,
                                    replaced_source_line=orig_sl,
                                )
                            )
                        else:
                            updated_cells.append(
                                PlanCell(
                                    column_no=cell.column_no,
                                    kind=cell.kind,
                                    fiscal_year=cell.fiscal_year,
                                    amount_eur=orig_val,
                                    document_sha256=orig_sha,
                                    page=orig_page,
                                    source_line=orig_sl,
                                )
                            )
                    # Add any supplemented column that existed in the table but was blank on this row.
                    for ckey, (prev_col, new_col) in col_pairs.items():
                        if ckey in handled_ckeys or ckey in existing_cells_by_ckey:
                            continue
                        if ckey not in plan_col_by_ckey or new_col not in s_by_col:
                            continue
                        p_col_no, p_kind, p_fy = plan_col_by_ckey[ckey]
                        s_new = s_by_col[new_col]
                        s_prev = s_by_col.get(prev_col, 0)
                        new_val = s_new - s_prev if is_partial else s_new
                        if new_val != 0:
                            updated_cells.append(
                                PlanCell(
                                    column_no=p_col_no,
                                    kind=p_kind,
                                    fiscal_year=p_fy,
                                    amount_eur=new_val,
                                    document_sha256=supp.sha256,
                                    page=sline.page,
                                    supplement=supp.supplement,
                                    replaced_amount_eur=0,
                                    replaced_document_sha256=plan_sha256,
                                    replaced_page=line.page,
                                    supplement_derived="partial_delta" if is_partial else None,
                                    source_line=sline.source_line,
                                    replaced_source_line=line.source_line,
                                )
                            )
                    updated_cells.sort(key=lambda c: c.column_no)
                    new_lines.append(
                        PlanLineState(
                            position=line.position,
                            row_no=line.row_no,
                            item_no=None,
                            breakdown=None,
                            is_total=line.is_total,
                            account_groups=line.account_groups,
                            label=line.label,
                            page=line.page,
                            cells=tuple(updated_cells),
                            source_line=line.source_line,
                        )
                    )
                    continue

                # Plan item below a row (item_no is not None).
                supp_item = supp_items_by_plan_key.get((line.row_no, line.item_no))
                is_replaced_fin_item = (
                    supp_has_explicit_financing
                    and line.row_no == profile.partial_financial.balance
                    and line.breakdown is False
                    and profile.financing_row_for_account(line.item_no) is not None
                )
                row_reprinted_without_item = (
                    line.row_no in supp_rows_by_plan_rn and supp_item is None
                ) or is_replaced_fin_item

                if supp_item is not None:
                    s_by_col = {c.column_no: c.amount_eur for c in supp_item.cells}
                    item_cells: list[PlanCell] = []
                    for cell in line.cells:
                        ckey = _col_match_key(cell.kind, cell.fiscal_year)
                        pair = col_pairs.get(ckey)
                        if pair is None or pair[1] not in s_by_col:
                            item_cells.append(cell)
                            continue
                        prev_col, new_col = pair
                        s_new = s_by_col[new_col]
                        s_prev = s_by_col.get(prev_col, cell.amount_eur)
                        new_val = cell.amount_eur + (s_new - s_prev) if is_partial else s_new
                        if new_val == cell.amount_eur:
                            item_cells.append(cell)
                            continue
                        orig_info = original_item_by_key.get(
                            (
                                tbl.unit_slug,
                                tbl.statement,
                                tbl.part,
                                line.row_no,
                                line.item_no,
                                ckey,
                            )
                        )
                        if orig_info is not None:
                            orig_val, orig_sha, orig_page, orig_sl = orig_info
                        else:
                            orig_val, orig_sha, orig_page, orig_sl = (
                                cell.amount_eur,
                                cell.document_sha256,
                                line.page,
                                line.source_line,
                            )
                        if new_val != orig_val:
                            item_cells.append(
                                PlanCell(
                                    column_no=cell.column_no,
                                    kind=cell.kind,
                                    fiscal_year=cell.fiscal_year,
                                    amount_eur=new_val,
                                    document_sha256=supp.sha256,
                                    page=supp_item.page,
                                    supplement=supp.supplement,
                                    replaced_amount_eur=orig_val,
                                    replaced_document_sha256=orig_sha,
                                    replaced_page=orig_page,
                                    supplement_derived="partial_delta" if is_partial else None,
                                    source_line=supp_item.source_line,
                                    replaced_source_line=orig_sl,
                                )
                            )
                        else:
                            item_cells.append(
                                PlanCell(
                                    column_no=cell.column_no,
                                    kind=cell.kind,
                                    fiscal_year=cell.fiscal_year,
                                    amount_eur=orig_val,
                                    document_sha256=orig_sha,
                                    page=orig_page,
                                    source_line=orig_sl,
                                )
                            )
                    new_lines.append(
                        PlanLineState(
                            position=line.position,
                            row_no=line.row_no,
                            item_no=line.item_no,
                            breakdown=line.breakdown,
                            is_total=line.is_total,
                            account_groups=line.account_groups,
                            label=line.label,
                            page=line.page,
                            cells=tuple(item_cells),
                            item_kind=line.item_kind,
                            account=line.account,
                            product=line.product,
                            source_line=line.source_line,
                        )
                    )
                elif row_reprinted_without_item:
                    kept_cells = []
                    dropped_any = False
                    drop_supp_page: int | None = None
                    drop_supp_sl: int | None = None
                    if line.row_no in supp_rows_by_plan_rn:
                        drop_supp_page = supp_rows_by_plan_rn[line.row_no].page
                        drop_supp_sl = supp_rows_by_plan_rn[line.row_no].source_line
                    elif is_replaced_fin_item:
                        fin_rn = profile.financing_row_for_account(line.item_no)
                        if fin_rn is not None and fin_rn in supp_rows_by_plan_rn:
                            drop_supp_page = supp_rows_by_plan_rn[fin_rn].page
                            drop_supp_sl = supp_rows_by_plan_rn[fin_rn].source_line
                        elif st.pages:
                            drop_supp_page = st.pages[0]
                    for cell in line.cells:
                        ckey = _col_match_key(cell.kind, cell.fiscal_year)
                        if ckey in col_pairs and (
                            is_replaced_fin_item or (line.row_no, ckey) in changed_row_ckeys
                        ):
                            dropped_any = True
                            orig_amt = (
                                cell.replaced_amount_eur
                                if cell.replaced_amount_eur is not None
                                else cell.amount_eur
                            )
                            orig_doc = cell.replaced_document_sha256 or cell.document_sha256
                            orig_pg = (
                                cell.replaced_page
                                if cell.replaced_page is not None
                                else (cell.page if cell.page is not None else line.page)
                            )
                            orig_sl = (
                                cell.replaced_source_line
                                if cell.replaced_source_line is not None
                                else (
                                    cell.source_line
                                    if cell.source_line is not None
                                    else line.source_line
                                )
                            )
                            supp_dropped_cells.append(
                                DroppedItemCell(
                                    unit_slug=tbl.unit_slug,
                                    statement=tbl.statement,
                                    part=tbl.part,
                                    position=line.position,
                                    row_no=line.row_no,
                                    item_no=line.item_no,
                                    breakdown=line.breakdown,
                                    is_total=line.is_total,
                                    account_groups=line.account_groups,
                                    label=line.label,
                                    column_no=cell.column_no,
                                    kind=cell.kind,
                                    fiscal_year=cell.fiscal_year,
                                    amount_eur=orig_amt,
                                    check_status=tbl.check_status,
                                    document_sha256=orig_doc,
                                    page=orig_pg,
                                    supplement=supp.supplement,
                                    supplement_document_sha256=supp.sha256,
                                    supplement_page=drop_supp_page,
                                    item_kind=line.item_kind,
                                    account=line.account,
                                    product=line.product,
                                    source_line=orig_sl,
                                    supplement_source_line=drop_supp_sl,
                                )
                            )
                        else:
                            kept_cells.append(cell)
                    if dropped_any:
                        dropped_items += 1
                    if kept_cells:
                        new_lines.append(
                            PlanLineState(
                                position=line.position,
                                row_no=line.row_no,
                                item_no=line.item_no,
                                breakdown=line.breakdown,
                                is_total=line.is_total,
                                account_groups=line.account_groups,
                                label=line.label,
                                page=line.page,
                                cells=tuple(kept_cells),
                                item_kind=line.item_kind,
                                account=line.account,
                                product=line.product,
                                source_line=line.source_line,
                            )
                        )
                else:
                    new_lines.append(line)

            # Append any rows printed by the supplement that were absent from the primary plan part
            # (e.g. explicit financing rows 37..43 when the plan printed extra items below row 36).
            if tbl.part == min_part_by_unit_stmt[(tbl.unit_slug, tbl.statement)]:
                next_pos = max(
                    (ln.position for ln in (*tbl.lines, *new_lines)),
                    default=0,
                )
                for prn in sorted(rn for rn in supp_rows_by_plan_rn if rn not in existing_row_nos):
                    sline = supp_rows_by_plan_rn[prn]
                    s_by_col = {c.column_no: c.amount_eur for c in sline.cells}
                    added_cells: list[PlanCell] = []
                    for ckey, (prev_col, new_col) in col_pairs.items():
                        if ckey not in plan_col_by_ckey or new_col not in s_by_col:
                            continue
                        p_col_no, p_kind, p_fy = plan_col_by_ckey[ckey]
                        s_new = s_by_col[new_col]
                        s_prev = s_by_col.get(prev_col, 0)
                        derived_orig = original_derived_fin.get(tbl.unit_slug, {}).get((prn, ckey))
                        if derived_orig is not None:
                            orig_val, orig_sha, orig_page, orig_sl = derived_orig
                        else:
                            orig_val, orig_sha, orig_page, orig_sl = (
                                0,
                                plan_sha256,
                                tbl.lines[0].page if tbl.lines else sline.page,
                                tbl.lines[0].source_line if tbl.lines else sline.source_line,
                            )
                        new_val = orig_val + (s_new - s_prev) if is_partial else s_new
                        if new_val != orig_val:
                            added_cells.append(
                                PlanCell(
                                    column_no=p_col_no,
                                    kind=p_kind,
                                    fiscal_year=p_fy,
                                    amount_eur=new_val,
                                    document_sha256=supp.sha256,
                                    page=sline.page,
                                    supplement=supp.supplement,
                                    replaced_amount_eur=orig_val,
                                    replaced_document_sha256=orig_sha,
                                    replaced_page=orig_page,
                                    supplement_derived="partial_delta" if is_partial else None,
                                    source_line=sline.source_line,
                                    replaced_source_line=orig_sl,
                                )
                            )
                        else:
                            added_cells.append(
                                PlanCell(
                                    column_no=p_col_no,
                                    kind=p_kind,
                                    fiscal_year=p_fy,
                                    amount_eur=new_val,
                                    document_sha256=(
                                        orig_sha if derived_orig is not None else supp.sha256
                                    ),
                                    page=orig_page if derived_orig is not None else sline.page,
                                    supplement=(
                                        None if derived_orig is not None else supp.supplement
                                    ),
                                    source_line=(
                                        orig_sl if derived_orig is not None else sline.source_line
                                    ),
                                )
                            )
                    if added_cells:
                        next_pos += 1
                        added_cells.sort(key=lambda c: c.column_no)
                        # Use statutory financing row labels when replacing derived financing rows
                        # so original-plan reconstruction keeps identical labels (L4).
                        row_label = (
                            profile.financing_row_labels[prn]
                            if (
                                tbl.statement == "financial"
                                and prn in profile.financing_row_labels
                                and any(
                                    (prn, ckey) in original_derived_fin.get(tbl.unit_slug, {})
                                    for ckey in col_pairs
                                )
                            )
                            else sline.label
                        )
                        new_lines.append(
                            PlanLineState(
                                position=next_pos,
                                row_no=prn,
                                item_no=None,
                                breakdown=None,
                                is_total=sline.is_total,
                                account_groups=sline.account_groups,
                                label=row_label,
                                page=sline.page,
                                cells=tuple(added_cells),
                            )
                        )

            # Append any new items printed by the supplement that were absent from this plan table
            # so item breakdowns in force still sum to their parent row (Review 1 L2).
            if tbl.part == item_target_part_by_unit_stmt[(tbl.unit_slug, tbl.statement)]:
                next_pos = max(
                    (ln.position for ln in (*tbl.lines, *new_lines)),
                    default=0,
                )
                for (prn, item_no), sline in sorted(
                    supp_items_by_plan_key.items(),
                    key=lambda kv: kv[1].position,
                ):
                    if (prn, item_no) in existing_item_keys:
                        continue
                    s_by_col = {c.column_no: c.amount_eur for c in sline.cells}
                    added_item_cells: list[PlanCell] = []
                    for ckey, (prev_col, new_col) in col_pairs.items():
                        if ckey not in plan_col_by_ckey or new_col not in s_by_col:
                            continue
                        p_col_no, p_kind, p_fy = plan_col_by_ckey[ckey]
                        s_new = s_by_col[new_col]
                        s_prev = s_by_col.get(prev_col, 0)
                        new_val = s_new - s_prev if is_partial else s_new
                        added_item_cells.append(
                            PlanCell(
                                column_no=p_col_no,
                                kind=p_kind,
                                fiscal_year=p_fy,
                                amount_eur=new_val,
                                document_sha256=supp.sha256,
                                page=sline.page,
                                supplement=supp.supplement,
                                replaced_amount_eur=None,
                                replaced_document_sha256=None,
                                replaced_page=None,
                                supplement_derived="partial_delta" if is_partial else None,
                            )
                        )
                    if added_item_cells:
                        next_pos += 1
                        added_item_cells.sort(key=lambda c: c.column_no)
                        new_lines.append(
                            PlanLineState(
                                position=next_pos,
                                row_no=prn,
                                item_no=item_no,
                                breakdown=sline.breakdown,
                                is_total=sline.is_total,
                                account_groups=sline.account_groups,
                                label=sline.label,
                                page=sline.page,
                                cells=tuple(added_item_cells),
                            )
                        )

            next_tables.append(
                PlanTableState(
                    table_id=tbl.table_id,
                    unit_slug=tbl.unit_slug,
                    statement=tbl.statement,
                    part=tbl.part,
                    check_status=tbl.check_status,
                    lines=tuple(new_lines),
                )
            )

        # When no partial financial table prints financing rows 37..43, propagate
        # overall financial plan changes in rows 37..42 to the unique financial leaf
        # carrying the plan's financing activity (verifying previous to 0 EUR).
        next_tables, ov_fin_dropped, ov_fin_dropped_cells = _apply_overall_financing_to_unique_leaf(
            tables=next_tables,
            fin_leaves=fin_leaves,
            partial_tables=partial_tables,
            overall_tables=overall_tables,
            supp=supp,
            plan_sha256=plan_sha256,
            original_derived_fin=original_derived_fin,
            original_row_by_key=original_row_by_key,
            profile=profile,
        )
        dropped_items += ov_fin_dropped
        supp_dropped_cells.extend(ov_fin_dropped_cells)

        # Index overall supplement row pages/source lines and supplemented columns.
        overall_supp_pages: dict[tuple[str, int], int] = {}
        overall_supp_source_lines: dict[tuple[str, int], int] = {}
        for ov_tbl in overall_tables:
            for ckey in _extract_supplement_column_pairs(ov_tbl):
                supplemented_cols_by_stmt[ov_tbl.statement].add(ckey)
            if ov_tbl.pages:
                overall_supp_pages.setdefault((ov_tbl.statement, 0), ov_tbl.pages[0])
            for sline in ov_tbl.lines:
                if sline.item_no is None and sline.row_no is not None:
                    if sline.page is not None:
                        overall_supp_pages[(ov_tbl.statement, sline.row_no)] = sline.page
                        overall_supp_pages.setdefault((ov_tbl.statement, 0), sline.page)
                    if sline.source_line is not None:
                        overall_supp_source_lines[(ov_tbl.statement, sline.row_no)] = (
                            sline.source_line
                        )
                        overall_supp_source_lines.setdefault(
                            (ov_tbl.statement, 0), sline.source_line
                        )
        for st in partial_tables:
            if st.pages:
                overall_supp_pages.setdefault((st.statement, 0), st.pages[0])

        # Recompute upper/parent tables as sums of their leaves in force, and update
        # overall result closing rows (23..25) and overall financial cash rows (44..48).
        next_tables, parent_dropped, parent_dropped_cells, overall_update_errors = (
            _recompute_upper_tables(
                tree=tree,
                tables=next_tables,
                fin_leaves=fin_leaves,
                supplemented_cols_by_stmt=supplemented_cols_by_stmt,
                supp=supp,
                overall_tables=overall_tables,
                overall_supp_pages=overall_supp_pages,
                overall_supp_source_lines=overall_supp_source_lines,
                original_row_by_key=original_row_by_key,
                profile=profile,
            )
        )
        dropped_items += parent_dropped
        supp_dropped_cells.extend(parent_dropped_cells)

        # Check 5c: every printed row of both overall plans must match leaves / figures in force.
        overall_errors = [
            *overall_update_errors,
            *_check_overall_new_against_leaves(
                supp=supp,
                overall_tables=overall_tables,
                tree=tree,
                candidate_tables=next_tables,
                fin_leaves=fin_leaves,
                profile=profile,
            ),
        ]
        if overall_errors:
            held_back_list.append(
                HeldBackSupplement(
                    plan_year=plan_year,
                    supplement=supp.supplement,
                    document_sha256=supp.sha256,
                    title=supp.title,
                    reason="; ".join(overall_errors[:5]),
                )
            )
            continue

        # Record every cell set by partial_delta on each applied partial [[supplement_unit]] entry.
        final_su_records: list[AppliedSupplementUnit] = []
        for rec in applied_su_records:
            if not rec.partial:
                final_su_records.append(rec)
                continue
            derived_list: list[dict[str, Any]] = []
            for tbl in next_tables:
                if tbl.unit_slug != rec.plan_slug:
                    continue
                if rec.statement is not None and tbl.statement != rec.statement:
                    continue
                for line in tbl.lines:
                    for cell in line.cells:
                        if (
                            cell.supplement == supp.supplement
                            and cell.supplement_derived == "partial_delta"
                        ):
                            derived_list.append(
                                {
                                    "statement": tbl.statement,
                                    "part": tbl.part,
                                    "row": line.row_no,
                                    "item": line.item_no,
                                    "column": cell.column_no,
                                    "kind": cell.kind,
                                    "fiscal_year": cell.fiscal_year,
                                    "amount_eur": cell.amount_eur,
                                    "replaced_amount_eur": cell.replaced_amount_eur,
                                }
                            )
            derived_list.sort(
                key=lambda c: (
                    c["statement"],
                    c["part"],
                    c["row"],
                    "" if c["item"] is None else c["item"],
                    c["column"],
                )
            )
            final_su_records.append(
                AppliedSupplementUnit(
                    plan_year=rec.plan_year,
                    supplement=rec.supplement,
                    statement=rec.statement,
                    supp_slug=rec.supp_slug,
                    supp_level=rec.supp_level,
                    supp_key=rec.supp_key,
                    supp_name=rec.supp_name,
                    plan_slug=rec.plan_slug,
                    plan_level=rec.plan_level,
                    plan_key=rec.plan_key,
                    plan_name=rec.plan_name,
                    partial=rec.partial,
                    reason=rec.reason,
                    unamended_rows=rec.unamended_rows,
                    note=rec.note,
                    note_en=rec.note_en,
                    derived_cells=tuple(derived_list),
                )
            )

        # All checks passed: commit supplement to current_tables and record overall printed rows.
        for ov_tbl in overall_tables:
            ov_col_pairs = _extract_supplement_column_pairs(ov_tbl)
            ov_new_cols = {new_col for _prev_col, new_col in ov_col_pairs.values()}
            for sline in ov_tbl.lines:
                if sline.item_no is not None or sline.row_no is None:
                    continue
                for scell in sline.cells:
                    if scell.column_no not in ov_new_cols:
                        continue
                    cell_key = (ov_tbl.statement, supp.supplement, sline.row_no, scell.column_no)
                    all_overall_cells[cell_key] = SupplementOverallCell(
                        statement=ov_tbl.statement,
                        supplement=supp.supplement,
                        row_no=sline.row_no,
                        column_no=scell.column_no,
                        kind=scell.kind,
                        fiscal_year=None if scell.kind == "commitment" else scell.fiscal_year,
                        amount_eur=scell.amount_eur,
                        document_sha256=supp.sha256,
                        page=sline.page,
                        source_line=sline.source_line,
                    )

        current_tables = next_tables
        all_dropped_cells.extend(supp_dropped_cells)
        applied_list.append(
            AppliedSupplement(
                plan_year=plan_year,
                supplement=supp.supplement,
                document_id=supp.document_id,
                document_sha256=supp.sha256,
                title=supp.title,
                official_url=supp.official_url,
                pages=supp.pages,
                fetched_at=supp.fetched_at,
                source_date=supp.source_date,
                tables_count=len(supp.tables),
                dropped_items=dropped_items,
                paired_units=tuple(final_su_records),
                skipped_pages=supp.skipped_pages,
                outlined_pages=supp.outlined_pages,
                tax_overview_unreadable=supp.tax_overview_unreadable,
                schedules_unreadable=supp.schedules_unreadable,
                source_lines=supp.source_lines,
            )
        )

    totals_in_force = _plan_totals_from_tables(tree, current_tables, profile=profile)
    return SupplementEvaluation(
        tables_in_force=tuple(current_tables),
        applied=tuple(applied_list),
        held_back=tuple(held_back_list),
        totals_in_force=totals_in_force,
        dropped_item_cells=tuple(all_dropped_cells),
        overall_cells=tuple(all_overall_cells[key] for key in sorted(all_overall_cells)),
    )
