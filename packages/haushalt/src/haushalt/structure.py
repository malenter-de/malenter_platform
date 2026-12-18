"""Pure budget-plan hierarchy, structure check, framework code and hold-back matching.

Every function in this module is pure and operates on in-memory dataclasses without
touching a database or the filesystem.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from budget_pdf.forms import RULES
from haushalt.instance import DEFAULT_ROOT_LEVELS, CorrectionsError, HoldBack, Refile

RESULT_TOTAL_ROWS: tuple[int, int, int] = (10, 18, 26)
_DIGITS_MIN_THREE = re.compile(r"^[0-9]{3,}$")
_DUPLICATE_TABLE_PROBLEM = re.compile(
    r"^page \d+: duplicate (?:result|financial) table for .+ \(already on page \d+\)$"
)
_READER_PLACEMENT_NOTE = re.compile(r"^page \d+: row \d+ (?:placed by label|printed as .+)$")
_CHECK_FINDING = re.compile(
    r"^row (\d+) column (\d+): printed (-?\d+), computed (-?\d+) \((rows|items|subrows|comparison|supplement)\)$"
)


@dataclass(frozen=True)
class ColumnKey:
    """Identifies one result-plan column across the units of a plan."""

    kind: str
    fiscal_year: int | None


def column_sort_key(column: ColumnKey) -> tuple[int, int, str]:
    """Deterministic chronological sort key for :class:`ColumnKey`."""
    return (1 if column.fiscal_year is None else 0, column.fiscal_year or 0, column.kind)


@dataclass(frozen=True)
class ResultTotals:
    """Result-plan summary rows 10 (income), 18 (expenses) and 26 (result) in whole euros."""

    income: int
    expenses: int
    result: int


@dataclass(frozen=True)
class PlanUnit:
    """One budget unit in a plan together with optional released result-plan totals.

    ``result_figures`` is ``None`` when the unit has no released result table
    (for instance, a parent-only header unit, a unit whose result table failed
    or was held back, or a unit with only a financial table).
    """

    slug: str
    level: str
    key: str | None = None
    code: str | None = None
    name: str = ""
    printed_parent_slug: str | None = None
    result_figures: Mapping[ColumnKey, ResultTotals] | None = None


@dataclass(frozen=True)
class PlanTree:
    """Resolved hierarchy of a single budget plan's units."""

    units: Mapping[str, PlanUnit]
    parent: Mapping[str, str | None]
    children: Mapping[str, tuple[str, ...]]
    top_level: tuple[str, ...]
    root_slug: str | None
    has_figures: frozenset[str]
    leaves_by_unit: Mapping[str, tuple[str, ...]]
    leaves: tuple[str, ...]


@dataclass(frozen=True)
class ColumnMismatch:
    """One column where a parent unit's printed totals differ from its leaves' sum."""

    column: ColumnKey
    printed: ResultTotals
    computed: ResultTotals
    tolerance: int
    leaf_count: int


@dataclass(frozen=True)
class UnitMismatch:
    """One parent unit whose result-plan totals do not match the leaves below it."""

    unit: PlanUnit
    mismatches: tuple[ColumnMismatch, ...]


@dataclass(frozen=True)
class TableRef:
    """Identifies one loaded plan table for reviewed correction matching."""

    plan_year: int
    level: str
    key: str | None
    statement: str
    slug: str | None = None
    pages: tuple[int, ...] = ()
    load_id: int | None = None
    kind: str = "budget_plan"


@dataclass(frozen=True)
class UnitRef:
    """Identifies one loaded unit for reviewed ``[[refile]]`` target resolution."""

    plan_year: int
    level: str
    key: str | None
    slug: str
    load_id: int | None = None
    kind: str = "budget_plan"


def _resolve_root_slug(units: Sequence[PlanUnit], root_levels: Collection[str]) -> str | None:
    root_set = set(root_levels)
    if not root_set:
        return None
    for unit in units:
        if unit.printed_parent_slug is None and unit.level in root_set:
            return unit.slug
    return None


def _check_acyclic(parent: Mapping[str, str | None]) -> None:
    visited: set[str] = set()
    for start in parent:
        if start in visited:
            continue
        path: set[str] = set()
        current: str | None = start
        while current is not None:
            if current in path:
                msg = f"Cycle detected in plan unit hierarchy involving {current!r}"
                raise ValueError(msg)
            if current in visited:
                break
            path.add(current)
            current = parent[current]
        visited.update(path)


def build_plan_tree(
    units: Sequence[PlanUnit],
    *,
    root_levels: Collection[str] = DEFAULT_ROOT_LEVELS,
) -> PlanTree:
    """Build the single unit tree for one plan and identify units with figures and leaves.

    Parent resolution rule per unit:
    1. If the unit's page names a direct parent (``printed_parent_slug``), use it.
    2. Otherwise, if the unit is the plan's root unit (first unit without a printed
       parent whose ``level`` is in ``root_levels``), its parent is ``None``.
    3. Otherwise, choose the unit of the same plan (itself without a printed parent
       and not the root unit) whose ``key`` is the longest proper prefix of this
       unit's ``key``.
    4. Failing that, attach to the plan's root unit if one exists, otherwise ``None``.

    A unit "has figures" when it has a released result table or a unit below it
    has figures. The leaves below a unit are the leaves of its children that have
    figures, or the unit itself when no child has figures and it has a result table.

    Args:
        units: Distinct units of one plan (order preserved for deterministic output).
        root_levels: Level names designating the plan's root unit
            (default ``("Gesamtbudget",)``).

    Returns:
        The resolved :class:`PlanTree`.

    Raises:
        ValueError: If two units share a slug, a ``printed_parent_slug`` does not
            exist in ``units``, or the printed parent pointers form a cycle.
    """
    units_by_slug: dict[str, PlanUnit] = {}
    for unit in units:
        if unit.slug in units_by_slug:
            msg = f"Duplicate unit slug in plan: {unit.slug!r}"
            raise ValueError(msg)
        units_by_slug[unit.slug] = unit

    root_slug = _resolve_root_slug(units, root_levels)
    unparented_candidates = [
        unit
        for unit in units
        if unit.printed_parent_slug is None and unit.slug != root_slug and unit.key
    ]

    parent: dict[str, str | None] = {}
    for unit in units:
        if unit.printed_parent_slug is not None:
            if unit.printed_parent_slug not in units_by_slug:
                msg = (
                    f"Unit {unit.slug!r} names printed parent {unit.printed_parent_slug!r}, "
                    "which is not in this plan"
                )
                raise ValueError(msg)
            parent[unit.slug] = unit.printed_parent_slug
            continue
        if unit.slug == root_slug:
            parent[unit.slug] = None
            continue

        best: PlanUnit | None = None
        if unit.key:
            for candidate in unparented_candidates:
                if candidate.slug == unit.slug:
                    continue
                cand_key = candidate.key
                if (
                    cand_key is not None
                    and len(cand_key) < len(unit.key)
                    and unit.key.startswith(cand_key)
                    and (best is None or (best.key is not None and len(cand_key) > len(best.key)))
                ):
                    best = candidate
        parent[unit.slug] = best.slug if best is not None else root_slug

    _check_acyclic(parent)

    child_lists: dict[str, list[str]] = {unit.slug: [] for unit in units}
    top_level_list: list[str] = []
    for unit in units:
        parent_slug = parent[unit.slug]
        if parent_slug is None:
            top_level_list.append(unit.slug)
        else:
            child_lists[parent_slug].append(unit.slug)

    children: dict[str, tuple[str, ...]] = {slug: tuple(kids) for slug, kids in child_lists.items()}
    top_level = tuple(top_level_list)

    leaves_by_unit: dict[str, tuple[str, ...]] = {}

    def compute_leaves(slug: str) -> tuple[str, ...]:
        if slug in leaves_by_unit:
            return leaves_by_unit[slug]
        child_leaves: list[str] = []
        for child_slug in children[slug]:
            child_leaves.extend(compute_leaves(child_slug))
        if child_leaves:
            resolved: tuple[str, ...] = tuple(child_leaves)
        elif units_by_slug[slug].result_figures is not None:
            resolved = (slug,)
        else:
            resolved = ()
        leaves_by_unit[slug] = resolved
        return resolved

    for slug in units_by_slug:
        compute_leaves(slug)

    has_figures = frozenset(slug for slug, leaves in leaves_by_unit.items() if leaves)
    plan_leaves = tuple(leaf for top in top_level for leaf in leaves_by_unit[top])

    return PlanTree(
        units=units_by_slug,
        parent=parent,
        children=children,
        top_level=top_level,
        root_slug=root_slug,
        has_figures=has_figures,
        leaves_by_unit=leaves_by_unit,
        leaves=plan_leaves,
    )


def _sum_leaves_with_count(
    units: Mapping[str, PlanUnit],
    leaves: Sequence[str],
    column: ColumnKey,
) -> tuple[ResultTotals, int]:
    income = 0
    expenses = 0
    result = 0
    count = 0
    for leaf_slug in leaves:
        figures = units[leaf_slug].result_figures
        if figures is None or column not in figures:
            continue
        totals = figures[column]
        income += totals.income
        expenses += totals.expenses
        result += totals.result
        count += 1
    return ResultTotals(income=income, expenses=expenses, result=result), count


def _sum_leaves(
    units: Mapping[str, PlanUnit],
    leaves: Sequence[str],
    column: ColumnKey,
) -> ResultTotals:
    totals, _count = _sum_leaves_with_count(units, leaves, column)
    return totals


def plan_totals(tree: PlanTree) -> dict[ColumnKey, ResultTotals]:
    """Compute a plan's totals per column as the sums of its leaves' rows 10, 18 and 26."""
    columns: set[ColumnKey] = set()
    for leaf_slug in tree.leaves:
        figures = tree.units[leaf_slug].result_figures
        if figures is not None:
            columns.update(figures.keys())
    return {
        column: _sum_leaves(tree.units, tree.leaves, column)
        for column in sorted(columns, key=column_sort_key)
    }


def _within_tolerance(printed: ResultTotals, computed: ResultTotals, tolerance: int) -> bool:
    return (
        abs(printed.income - computed.income) <= tolerance
        and abs(printed.expenses - computed.expenses) <= tolerance
        and abs(printed.result - computed.result) <= tolerance
    )


def check_structure(tree: PlanTree, plan_year: int) -> tuple[UnitMismatch, ...]:
    """Check that every parent unit with a result table equals the sum of its leaves.

    For every unit that has a released result table and at least one child with
    figures, compares its own rows 10, 18 and 26 against the sum of the leaves
    below it in every column printed by the unit:
    - exact (tolerance ``0``) in the plan's own year column
      (``kind == "plan"`` and ``fiscal_year == plan_year``);
    - within half a euro per leaf (``len(leaves) // 2``) in all other columns.

    Args:
        tree: Resolved :class:`PlanTree`.
        plan_year: Budget year of the plan.

    Returns:
        Tuple of :class:`UnitMismatch` entries for units that do not add up.
    """
    mismatches: list[UnitMismatch] = []
    for slug, unit in tree.units.items():
        if unit.result_figures is None:
            continue
        if not any(child in tree.has_figures for child in tree.children[slug]):
            continue

        leaves = tree.leaves_by_unit[slug]
        col_mismatches: list[ColumnMismatch] = []
        for column in sorted(unit.result_figures, key=column_sort_key):
            printed = unit.result_figures[column]
            computed, contributing_leaves = _sum_leaves_with_count(tree.units, leaves, column)
            is_plan_year_col = column.kind == "plan" and column.fiscal_year == plan_year
            tolerance = 0 if is_plan_year_col else contributing_leaves // 2
            if not _within_tolerance(printed, computed, tolerance):
                col_mismatches.append(
                    ColumnMismatch(
                        column=column,
                        printed=printed,
                        computed=computed,
                        tolerance=tolerance,
                        leaf_count=contributing_leaves,
                    )
                )
        if col_mismatches:
            mismatches.append(UnitMismatch(unit=unit, mismatches=tuple(col_mismatches)))

    return tuple(mismatches)


def derive_framework_code(
    *,
    level: str,
    key: str | None,
    printed_code: str | None,
    key_levels: Collection[str],
) -> str | None:
    """Derive a product-framework code from a unit's key when none was printed.

    Printed codes are returned unchanged. When ``printed_code`` is absent and
    ``level`` is listed in ``key_levels``, a purely numeric ``key`` of at least
    three digits becomes its first three digits joined by dots (``111`` ->
    ``1.1.1``) with any further digits appended as a fourth part (``61100`` ->
    ``6.1.1.00``).

    Args:
        level: Printed level word of the unit.
        key: Printed key of the unit, or ``None``.
        printed_code: Printed product-framework code, or ``None``.
        key_levels: Levels configured under ``[framework] key_levels``.

    Returns:
        The existing printed code, the derived framework code, or ``None``.
    """
    if printed_code:
        return printed_code
    if level not in key_levels or key is None:
        return None
    cleaned = key.strip()
    if not _DIGITS_MIN_THREE.fullmatch(cleaned):
        return None
    head = f"{cleaned[0]}.{cleaned[1]}.{cleaned[2]}"
    tail = cleaned[3:]
    return f"{head}.{tail}" if tail else head


def match_hold_backs(
    tables: Sequence[TableRef],
    hold_backs: Sequence[HoldBack],
) -> dict[int, tuple[HoldBack, ...]]:
    """Match reviewed ``[[hold_back]]`` entries against loaded plan tables.

    Args:
        tables: Loaded tables across all plans considered for release.
        hold_backs: Validated :class:`HoldBack` entries from ``corrections.toml``.

    Returns:
        Mapping from table index (into ``tables``) to the matching
        :class:`HoldBack` entries.

    Raises:
        CorrectionsError: If any hold-back entry matches no table.
    """
    if not hold_backs:
        return {}

    matched_by_index: dict[int, list[HoldBack]] = {}
    unmatched: list[HoldBack] = []
    for entry in hold_backs:
        found = False
        for index, table in enumerate(tables):
            if table.plan_year != entry.plan_year:
                continue
            if entry.statement is not None and table.statement != entry.statement:
                continue
            if entry.slug is not None:
                if table.slug != entry.slug:
                    continue
                if entry.level is not None and table.level != entry.level:
                    continue
                if entry.key is not None and table.key != entry.key:
                    continue
            elif table.level != entry.level or table.key != entry.key:
                continue
            matched_by_index.setdefault(index, []).append(entry)
            found = True
        if not found:
            unmatched.append(entry)

    if unmatched:
        names = "; ".join(entry.describe() for entry in unmatched)
        msg = f"Unknown hold_back entry in corrections.toml (matches no loaded table): {names}"
        raise CorrectionsError(msg)

    return {index: tuple(entries) for index, entries in matched_by_index.items()}


def match_refiles(
    tables: Sequence[TableRef],
    units: Sequence[UnitRef],
    refiles: Sequence[Refile],
) -> dict[int, tuple[Refile, str]]:
    """Match reviewed ``[[refile]]`` entries against loaded plan tables and target units.

    Each entry matches a budget plan's table by ``(plan_year, statement,
    pages[0] == page)`` and resolves its target unit in the same load by
    ``(level, key)`` (and ``slug`` when provided). Annual accounts are never
    refiled: a refile corrects a plan's misprinted unit heading.

    Args:
        tables: Loaded tables across all plans considered for release.
        units: Loaded units across all plans considered for release.
        refiles: Validated :class:`Refile` entries from ``corrections.toml``.

    Returns:
        Mapping from table index (into ``tables``) to ``(refile, target_unit_slug)``.

    Raises:
        CorrectionsError: If any entry matches no table, matches multiple tables,
            targets a unit that does not exist or is ambiguous in that load, or
            refiles the same table twice.
    """
    if not refiles:
        return {}

    matched: dict[int, tuple[Refile, str]] = {}
    for entry in refiles:
        table_indices = [
            index
            for index, table in enumerate(tables)
            if table.kind == "budget_plan"
            and table.plan_year == entry.plan_year
            and table.statement == entry.statement
            and bool(table.pages)
            and table.pages[0] == entry.page
        ]
        if not table_indices:
            msg = (
                "Unknown refile entry in corrections.toml (matches no loaded table): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        if len(table_indices) > 1:
            msg = (
                "Ambiguous refile entry in corrections.toml (matches multiple loaded tables): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        table_index = table_indices[0]
        if table_index in matched:
            msg = f"Duplicate refile entry in corrections.toml for same table: {entry.describe()}"
            raise CorrectionsError(msg)

        table_load = tables[table_index].load_id
        target_units = [
            unit
            for unit in units
            if unit.kind == "budget_plan"
            and unit.load_id == table_load
            and unit.plan_year == entry.plan_year
            and unit.level == entry.level
            and unit.key == entry.key
            and (entry.slug is None or unit.slug == entry.slug)
        ]
        if not target_units:
            msg = (
                "Invalid refile entry in corrections.toml (target unit does not exist in load): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        if len(target_units) > 1:
            slugs = ", ".join(unit.slug for unit in target_units)
            msg = (
                "Ambiguous refile entry in corrections.toml "
                f"(target matches multiple units: {slugs}; set 'slug' to disambiguate): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        matched[table_index] = (entry, target_units[0].slug)

    return matched


def resolve_refiled_check_status(
    statement: str,
    check_status: str,
    check_notes: str | None,
    *,
    cents: bool = False,
) -> str:
    """Resolve the effective check status of a table after refiling clears a duplicate flag.

    When a refiled table was marked ``incomplete`` solely because the reader saw
    a duplicate unit header, returns ``exact`` (no sum findings) or ``rounding``
    (all row-total findings within the model form's rounding tolerance). Any
    other problem, missing row, or out-of-tolerance finding keeps the table out
    of the release (``incomplete`` or ``failed``).
    """
    if check_status != "incomplete" or not check_notes:
        return check_status

    parts = [part.strip() for part in check_notes.split(";") if part.strip()]
    has_duplicate = any(_DUPLICATE_TABLE_PROBLEM.fullmatch(part) for part in parts)
    if not has_duplicate:
        return check_status

    remaining = [part for part in parts if not _DUPLICATE_TABLE_PROBLEM.fullmatch(part)]
    rules_by_total = {rule.total: rule for rule in RULES.get(statement, ())}
    has_rounding_finding = False

    for part in remaining:
        if _READER_PLACEMENT_NOTE.fullmatch(part):
            continue
        match = _CHECK_FINDING.fullmatch(part)
        if match is None:
            return "incomplete"
        row_no = int(match.group(1))
        printed = int(match.group(3))
        computed = int(match.group(4))
        source = match.group(5)
        if source != "rows":
            return "failed"
        rule = rules_by_total.get(row_no)
        if rule is None:
            return "failed"
        tolerance = 0 if cents else rule.tolerance
        if abs(printed - computed) > tolerance:
            return "failed"
        has_rounding_finding = True

    return "rounding" if has_rounding_finding else "exact"
