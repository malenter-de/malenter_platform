"""Pure budget-plan hierarchy, structure check, framework code and hold-back matching.

Every function in this module is pure and operates on in-memory dataclasses without
touching a database or the filesystem.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from haushalt.instance import (
    Amend,
    Assign,
    BuildingUnit,
    CorrectionsError,
    HoldBack,
    InstanceConfigError,
    MovedUnit,
    Refile,
    ZeroTable,
    parse_moved_note,
    resembles_moved_note,
)
from haushaltsrecht import InvalidFrameworkCodeError, StateProfile
from malenter.reading import OVERALL_UNIT, SUBROW, Column, Item, Row, SubRow, Table
from malenter.statement_checks import check as check_table

_DUPLICATE_TABLE_PROBLEM = re.compile(
    r"^page \d+: duplicate (?:result|financial) table for .+ \(already on page \d+\)$"
)
_READER_PLACEMENT_NOTE = re.compile(r"^page \d+: row \d+ (?:placed by label|printed as .+)$")
_CHECK_FINDING = re.compile(
    r"^row (\d+) column (\d+): printed (-?\d+), computed (-?\d+) \((rows|items|subrows|comparison|supplement)\)$"
)
_VERDICT_MISSING = re.compile(
    r"^(?:column \d+ for row \d+[a-f]?|rows \[.*\] for row \d+[a-f]?|"
    r"comparison, plan or actual column|unknown supplementary columns)$"
)
_MISSING_ROW_COL_PROBLEM = re.compile(r"^row (\d+): no amount in column \[([\d,\s]+)\]$")
_MISSING_SUBROW_COL_PROBLEM = re.compile(r"^row (\d+[a-f]): no amount in column \[([\d,\s]+)\]$")
_AMEND_COLUMN_KINDS = frozenset({"result", "plan", "commitment"})
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UnitMoveMatch:
    """Resolved forwarding target for one loaded budget-plan unit."""

    year: int
    key: str
    explicit: bool


@dataclass(frozen=True)
class MovedUnitMatches:
    """Result of resolving explicit ``[[units.moved]]`` and printed ``moved_note`` entries."""

    by_index: Mapping[int, UnitMoveMatch]
    warnings: tuple[tuple[int, str], ...] = ()


@dataclass(frozen=True)
class BuildingUnitMatches:
    """Result of resolving ``[[units.buildings]]`` entries across loaded budget plans."""

    by_index: Mapping[int, BuildingUnit]
    warnings: tuple[tuple[int, str], ...] = ()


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
    """Identifies one loaded unit for reviewed ``[[refile]]`` and ``[[assign]]`` resolution."""

    plan_year: int
    level: str
    key: str | None
    slug: str
    load_id: int | None = None
    kind: str = "budget_plan"
    code: str | None = None
    name: str = ""


def _resolve_root_chain(units: Sequence[PlanUnit], root_levels: Collection[str]) -> tuple[str, ...]:
    if not root_levels:
        return ()
    priority = {level: idx for idx, level in enumerate(root_levels)}
    candidates = [
        (priority[unit.level], pos, unit.slug)
        for pos, unit in enumerate(units)
        if unit.printed_parent_slug is None and unit.level in priority
    ]
    candidates.sort()
    return tuple(slug for _, _, slug in candidates)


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
    root_levels: Collection[str] = (),
) -> PlanTree:
    """Build the single unit tree for one plan and identify units with figures and leaves.

    Parent resolution rule per unit:
    1. If the unit's page names a direct parent (``printed_parent_slug``), use it.
    2. Otherwise, unparented units whose ``level`` is in ``root_levels`` form the
       plan's root chain ordered by ``root_levels`` priority (ties broken by input
       order): the first is the plan's single ``root_slug`` (parent ``None``), and
       any further whole-budget unit (such as a partial root below an overall
       ``Ergebnisplan``) nests directly under the preceding one.
    3. Otherwise, choose the unit of the same plan (itself without a printed parent
       and not in the root chain) whose ``key`` is the longest proper prefix of
       this unit's ``key``.
    4. Failing that, attach to the innermost unit of the root chain if one exists,
       otherwise ``None``.

    A unit "has figures" when it has a released result table or a unit below it
    has figures. The leaves below a unit are the leaves of its children that have
    figures, or the unit itself when no child has figures and it has a result table.

    Args:
        units: Distinct units of one plan (order preserved for deterministic output).
        root_levels: Ordered level names designating the plan's root unit(s)
            (declared by the instance; empty means no designated root level).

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

    root_chain = _resolve_root_chain(units, root_levels)
    root_slug = root_chain[0] if root_chain else None
    attachment_root = root_chain[-1] if root_chain else None
    root_parent: dict[str, str | None] = {
        slug: (None if idx == 0 else root_chain[idx - 1]) for idx, slug in enumerate(root_chain)
    }
    root_chain_set = frozenset(root_chain)
    unparented_candidates = [
        unit
        for unit in units
        if unit.printed_parent_slug is None and unit.slug not in root_chain_set and unit.key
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
        if unit.slug in root_parent:
            parent[unit.slug] = root_parent[unit.slug]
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
        parent[unit.slug] = best.slug if best is not None else attachment_root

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
    unit: str | None = None,
    profile: StateProfile,
) -> str | None:
    """Derive and validate a product-framework code from a unit's code or key.

    A printed code is validated against ``profile`` (allowing area ranges such
    as ``2.1-2.4`` on container units) and returned unchanged. When
    ``printed_code`` is absent and ``level`` is listed in ``key_levels``, a
    non-empty ``key`` is formatted via ``profile.format_framework_code``. Any
    code or key that does not fit the state's framework raises
    :class:`haushaltsrecht.InvalidFrameworkCodeError` naming both the code and
    the unit, never silently cutting it.

    Args:
        level: Printed level word of the unit.
        key: Printed key of the unit, or ``None``.
        printed_code: Printed product-framework code, or ``None``.
        key_levels: Levels configured under ``[framework] key_levels``.
        unit: Optional human-readable unit identifier (for example slug) named
            in error messages.
        profile: Statutory state budget profile.

    Returns:
        The validated printed code, the derived framework code, or ``None``.
    """
    unit_label = unit or (f"{level} {key}" if key else level)
    if printed_code is not None and printed_code.strip():
        return profile.validate_framework_code(
            printed_code,
            unit=unit_label,
            allow_area_range=True,
        )
    if level not in key_levels or key is None or not key.strip():
        return None
    return profile.format_framework_code(key, unit=unit_label)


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


def match_assigns(
    units: Sequence[UnitRef],
    assigns: Sequence[Assign],
    *,
    key_levels: Collection[str] = (),
    profile: StateProfile,
) -> dict[int, Assign]:
    """Match reviewed ``[[assign]]`` entries against loaded budget-plan units.

    Each entry matches exactly one non-accounts plan unit by ``plan_year`` and
    either ``slug`` (optionally constrained by ``level``/``key``) or
    ``(level, key)``. Fails strictly if no unit matches, multiple units match,
    the code is malformed, two entries target the same unit, or the unit
    already carries a valid printed or key-derived framework code. A unit whose
    printed code or ``key_levels`` key does not fit the state's framework may
    be repaired by an ``[[assign]]`` entry.

    Args:
        units: Loaded units across all plans considered for release.
        assigns: Validated :class:`Assign` entries from ``corrections.toml``.
        key_levels: Levels configured under ``[framework] key_levels`` whose
            keys already derive a framework code automatically.
        profile: Statutory state budget profile.

    Returns:
        Mapping from unit index (into ``units``) to its matching :class:`Assign`.

    Raises:
        CorrectionsError: If any entry is invalid, unknown, ambiguous,
            duplicated, or targets a unit that already has a framework code.
    """
    if not assigns:
        return {}

    valid_areas = profile.product_area_codes
    printed_group_names: dict[str, set[str]] = {}
    for unit in units:
        if unit.kind == "annual_accounts":
            continue
        try:
            eff_code = derive_framework_code(
                level=unit.level,
                key=unit.key,
                printed_code=unit.code,
                key_levels=key_levels,
                unit=unit.slug,
                profile=profile,
            )
        except InvalidFrameworkCodeError:
            eff_code = None
        if eff_code and profile.is_product_group_code(eff_code) and unit.name.strip():
            printed_group_names.setdefault(eff_code, set()).add(unit.name.strip())

    matched: dict[int, Assign] = {}
    for entry in assigns:
        if not profile.product_framework.code_pattern.fullmatch(entry.code):
            msg = (
                "Invalid assign entry in corrections.toml "
                f"(code {entry.code!r} is not a valid product framework code): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        area = entry.code.split(".", 1)[0]
        if area not in valid_areas:
            allowed_areas = ", ".join(sorted(valid_areas))
            msg = (
                "Invalid assign entry in corrections.toml "
                f"(code {entry.code!r} names unknown product area {area!r}; "
                f"allowed: {allowed_areas}): {entry.describe()}"
            )
            raise CorrectionsError(msg)

        unit_indices: list[int] = []
        for index, unit in enumerate(units):
            if unit.kind == "annual_accounts" or unit.plan_year != entry.plan_year:
                continue
            if entry.slug is not None:
                if unit.slug != entry.slug:
                    continue
                if entry.level is not None and unit.level != entry.level:
                    continue
                if entry.key is not None and unit.key != entry.key:
                    continue
            elif unit.level != entry.level or unit.key != entry.key:
                continue
            unit_indices.append(index)

        if not unit_indices:
            msg = (
                "Unknown assign entry in corrections.toml (matches no loaded unit): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        if len(unit_indices) > 1:
            slugs = ", ".join(units[idx].slug for idx in unit_indices)
            msg = (
                "Ambiguous assign entry in corrections.toml "
                f"(matches multiple units: {slugs}; set 'slug' to disambiguate): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)

        unit_index = unit_indices[0]
        target = units[unit_index]
        if unit_index in matched:
            msg = (
                "Duplicate assign entry in corrections.toml for same unit "
                f"{target.slug!r}: {entry.describe()}"
            )
            raise CorrectionsError(msg)

        if target.code and target.code.strip():
            try:
                valid_printed = profile.validate_framework_code(
                    target.code,
                    unit=target.slug,
                    allow_area_range=True,
                )
            except InvalidFrameworkCodeError:
                valid_printed = None
            if valid_printed is not None:
                msg = (
                    "Invalid assign entry in corrections.toml "
                    f"(unit {target.slug!r} already prints framework code {target.code!r}): "
                    f"{entry.describe()}"
                )
                raise CorrectionsError(msg)

        try:
            derived = derive_framework_code(
                level=target.level,
                key=target.key,
                printed_code=None,
                key_levels=key_levels,
                unit=target.slug,
                profile=profile,
            )
        except InvalidFrameworkCodeError:
            derived = None
        if derived is not None:
            msg = (
                "Invalid assign entry in corrections.toml "
                f"(unit {target.slug!r} already derives framework code {derived!r} "
                f"from its key): {entry.describe()}"
            )
            raise CorrectionsError(msg)

        if profile.is_product_group_code(entry.code):
            existing_names = printed_group_names.get(entry.code)
            if existing_names and target.name.strip() not in existing_names:
                names_str = ", ".join(repr(name) for name in sorted(existing_names))
                msg = (
                    "Invalid assign entry in corrections.toml "
                    f"(assigning 3-part group code {entry.code!r} to unit {target.slug!r} "
                    f"named {target.name!r} would conflict with printed framework group name "
                    f"{names_str}; assign a 4-part product code such as '{entry.code}.00' "
                    f"instead): {entry.describe()}"
                )
                raise CorrectionsError(msg)

        matched[unit_index] = entry

    return matched


def match_unit_moves(
    units: Sequence[UnitRef],
    moves: Sequence[MovedUnit],
    *,
    moved_note: str | None = None,
) -> MovedUnitMatches:
    """Resolve moved-unit targets from explicit ``[[units.moved]]`` and printed ``moved_note``.

    Explicit ``[[units.moved]]`` entries win over printed notes and abort the
    release if ``slug`` matches no unit of ``plan_year`` or if destination
    ``key`` matches no unit of a loaded ``year`` plan. Printed notes derived
    from ``moved_note`` (for every plan year) warn without aborting when the
    named destination ``key`` does not match any unit of a loaded ``year`` plan.

    Raises:
        InstanceConfigError: If an explicit ``[[units.moved]]`` entry matches no
            budget-plan unit of its ``plan_year``, matches multiple units,
            duplicates another entry, or names a destination ``key`` missing
            from a loaded ``year`` plan.
    """
    loaded_plan_years = {unit.plan_year for unit in units if unit.kind != "annual_accounts"}
    warnings: list[tuple[int, str]] = []

    matched: dict[int, UnitMoveMatch] = {}
    for entry in moves:
        unit_indices = [
            index
            for index, unit in enumerate(units)
            if unit.kind != "annual_accounts"
            and unit.plan_year == entry.plan_year
            and unit.slug == entry.slug
        ]
        if not unit_indices:
            msg = (
                "Unknown units.moved entry in instance.toml "
                f"(matches no unit of plan {entry.plan_year}): {entry.describe()}"
            )
            raise InstanceConfigError(msg)
        if len(unit_indices) > 1:
            msg = (
                "Ambiguous units.moved entry in instance.toml "
                f"(matches multiple units of plan {entry.plan_year}): {entry.describe()}"
            )
            raise InstanceConfigError(msg)
        if entry.year in loaded_plan_years:
            has_target = any(
                unit.kind != "annual_accounts"
                and unit.plan_year == entry.year
                and unit.key == entry.key
                and (entry.year != entry.plan_year or unit.slug != entry.slug)
                for unit in units
            )
            if not has_target:
                msg = (
                    "Unknown units.moved entry in instance.toml "
                    f"(destination key {entry.key!r} matches no unit of plan {entry.year}): "
                    f"{entry.describe()}"
                )
                raise InstanceConfigError(msg)
        unit_index = unit_indices[0]
        if unit_index in matched:
            msg = f"Duplicate units.moved entry in instance.toml: {entry.describe()}"
            raise InstanceConfigError(msg)
        matched[unit_index] = UnitMoveMatch(year=entry.year, key=entry.key, explicit=True)

    if moved_note is not None:
        for index, unit in enumerate(units):
            if unit.kind == "annual_accounts" or index in matched:
                continue
            parsed = parse_moved_note(unit.name, moved_note)
            if parsed is None:
                if resembles_moved_note(unit.name, moved_note):
                    msg = (
                        f"Unit {unit.name!r} ({unit.slug}, plan {unit.plan_year}) seems to print a "
                        f"move note, but not as {moved_note!r}: no move is recorded"
                    )
                    logger.warning("%s", msg)
                    warnings.append((unit.plan_year, msg))
                continue
            target_year, target_key = parsed
            matched[index] = UnitMoveMatch(year=target_year, key=target_key, explicit=False)
            if target_year in loaded_plan_years:
                has_target = any(
                    other.kind != "annual_accounts"
                    and other.plan_year == target_year
                    and other.key == target_key
                    and (target_year != unit.plan_year or other.slug != unit.slug)
                    for other in units
                )
                if not has_target:
                    msg = (
                        f"Printed move note on unit {unit.name!r} ({unit.slug}, plan "
                        f"{unit.plan_year}) points to key {target_key!r} in plan {target_year}, "
                        "which matches no unit of that plan"
                    )
                    logger.warning("%s", msg)
                    warnings.append((unit.plan_year, msg))

    return MovedUnitMatches(by_index=matched, warnings=tuple(warnings))


def _active_building_entry(
    ordered_entries: Sequence[BuildingUnit], plan_year: int
) -> BuildingUnit | None:
    """Return the active building relation for ``plan_year`` from entries sorted by ``from_plan_year``."""
    active: BuildingUnit | None = None
    for entry in ordered_entries:
        if entry.from_plan_year <= plan_year:
            active = entry
        else:
            break
    if active is None:
        return None
    if active.to_plan_year is not None and plan_year > active.to_plan_year:
        return None
    return active


def match_unit_buildings(
    units: Sequence[UnitRef],
    buildings: Sequence[BuildingUnit],
) -> BuildingUnitMatches:
    """Match ``[[units.buildings]]`` entries across loaded budget plans.

    Each entry holds from ``from_plan_year`` onward until ``to_plan_year``
    (inclusive) or until another entry for the same ``building_slug`` starts at
    a later ``from_plan_year``.

    In ``from_plan_year`` itself (or if an entry matches no loaded plan year at
    all), an unmatched ``building_slug`` or ``task_slug`` aborts the release
    with :class:`InstanceConfigError`. In any later active plan year, a missing
    slug emits a warning naming the entry and plan year without aborting.
    """
    if not buildings:
        return BuildingUnitMatches(by_index={})

    for entry in buildings:
        if entry.building_slug == entry.task_slug:
            msg = (
                "Invalid units.buildings entry in instance.toml "
                f"(building_slug and task_slug must differ): {entry.describe()}"
            )
            raise InstanceConfigError(msg)

    by_bldg_slug: dict[str, list[BuildingUnit]] = {}
    for entry in buildings:
        by_bldg_slug.setdefault(entry.building_slug, []).append(entry)
    for entries in by_bldg_slug.values():
        entries.sort(key=lambda item: item.from_plan_year)

    loaded_plan_years = sorted({unit.plan_year for unit in units if unit.kind != "annual_accounts"})
    unit_indices_by_year_slug: dict[tuple[int, str], list[int]] = {}
    for index, unit in enumerate(units):
        if unit.kind == "annual_accounts":
            continue
        unit_indices_by_year_slug.setdefault((unit.plan_year, unit.slug), []).append(index)

    matched: dict[int, BuildingUnit] = {}
    warnings: list[tuple[int, str]] = []

    for bldg_slug, ordered in by_bldg_slug.items():
        active_by_entry: dict[BuildingUnit, list[int]] = {entry: [] for entry in ordered}
        for plan_year in loaded_plan_years:
            active = _active_building_entry(ordered, plan_year)
            if active is not None:
                active_by_entry[active].append(plan_year)

        for entry in ordered:
            active_years = active_by_entry[entry]
            if not active_years:
                msg = (
                    "Unknown units.buildings entry in instance.toml "
                    f"(matches no loaded plan year): {entry.describe()}"
                )
                raise InstanceConfigError(msg)

            for plan_year in active_years:
                is_start_year = plan_year == entry.from_plan_year
                bldg_indices = unit_indices_by_year_slug.get((plan_year, bldg_slug), [])
                task_indices = unit_indices_by_year_slug.get((plan_year, entry.task_slug), [])

                if not bldg_indices:
                    if is_start_year:
                        msg = (
                            "Unknown units.buildings entry in instance.toml "
                            f"(building_slug matches no unit of plan {plan_year}): "
                            f"{entry.describe()}"
                        )
                        raise InstanceConfigError(msg)
                    msg = (
                        f"Inherited units.buildings entry ({entry.describe()}) skipped in "
                        f"plan {plan_year}: building_slug {bldg_slug!r} not found"
                    )
                    logger.warning("%s", msg)
                    warnings.append((plan_year, msg))
                    continue
                if len(bldg_indices) > 1:
                    msg = (
                        "Ambiguous units.buildings entry in instance.toml "
                        f"(building_slug matches multiple units of plan {plan_year}): "
                        f"{entry.describe()}"
                    )
                    raise InstanceConfigError(msg)
                if not task_indices:
                    if is_start_year:
                        msg = (
                            "Unknown units.buildings entry in instance.toml "
                            f"(task_slug matches no unit of plan {plan_year}): {entry.describe()}"
                        )
                        raise InstanceConfigError(msg)
                    msg = (
                        f"Inherited units.buildings entry ({entry.describe()}) skipped in "
                        f"plan {plan_year}: task_slug {entry.task_slug!r} not found"
                    )
                    logger.warning("%s", msg)
                    warnings.append((plan_year, msg))
                    continue

                building_index = bldg_indices[0]
                if building_index in matched:
                    msg = f"Duplicate units.buildings entry in instance.toml: {entry.describe()}"
                    raise InstanceConfigError(msg)
                matched[building_index] = entry

    return BuildingUnitMatches(by_index=matched, warnings=tuple(warnings))


def resolve_refiled_check_status(
    statement: str,
    check_status: str,
    check_notes: str | None,
    *,
    cents: bool = False,
    profile: StateProfile,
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
    rules_by_total = {rule.total: rule for rule in profile.form_rules.get(statement, ())}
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


@dataclass(frozen=True)
class TableAmount:
    """One loaded amount cell of a table (whole euros)."""

    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int


@dataclass(frozen=True)
class TableLine:
    """One loaded line of a table together with its loaded amounts."""

    line_id: int
    position: int
    row_no: int | None
    item_no: str | None
    breakdown: bool | None
    is_total: bool
    account_groups: tuple[str, ...]
    label: str
    page: int | None
    amounts: tuple[TableAmount, ...]
    item_kind: str | None = None
    account: str | None = None
    product: str | None = None
    source_line: int | None = None


@dataclass(frozen=True)
class AppliedTableAmend:
    """One validated amend resolved against its loaded line and column metadata."""

    amend: Amend
    line_id: int
    label: str
    column_kind: str
    fiscal_year: int | None


@dataclass(frozen=True)
class AmendedTableResult:
    """Outcome of applying amends to one table and re-checking it via ``malenter.statement_checks.check``."""

    lines: tuple[TableLine, ...]
    applied: tuple[AppliedTableAmend, ...]
    check_status: str


def match_amends(
    tables: Sequence[TableRef],
    amends: Sequence[Amend],
    *,
    overall_level: str | None = None,
) -> dict[int, tuple[Amend, ...]]:
    """Match reviewed ``[[amend]]`` entries against loaded budget-plan tables.

    Each entry matches a non-accounts plan table by ``(plan_year, statement,
    level, key)``, optional ``slug`` for disambiguation, and ``page in pages``.

    Args:
        tables: Loaded tables across all plans considered for release (after
            refiles have moved tables to their effective units).
        amends: Validated :class:`Amend` entries from ``corrections.toml``.
        overall_level: Optional level name used for overall plan tables; when an
            amend targets this level for a loaded plan that contains no table at
            this level, the error names the stale load instead of blaming the
            correction entry.

    Returns:
        Mapping from table index (into ``tables``) to the matching
        :class:`Amend` entries in their input order.

    Raises:
        CorrectionsError: If any entry matches no table or matches multiple
            tables ambiguously.
    """
    if not amends:
        return {}

    matched_by_index: dict[int, list[Amend]] = {}
    for entry in amends:
        table_indices = [
            index
            for index, table in enumerate(tables)
            if table.kind != "annual_accounts"
            and table.plan_year == entry.plan_year
            and table.statement == entry.statement
            and table.level == entry.level
            and table.key == entry.key
            and (entry.slug is None or table.slug == entry.slug)
            and entry.page in table.pages
        ]
        if not table_indices:
            if (
                overall_level is not None
                and entry.level == overall_level
                and any(
                    table.kind != "annual_accounts" and table.plan_year == entry.plan_year
                    for table in tables
                )
                and not any(
                    table.kind != "annual_accounts"
                    and table.plan_year == entry.plan_year
                    and table.level == overall_level
                    and table.statement == entry.statement
                    for table in tables
                )
            ):
                msg = (
                    f"Stale load for plan {entry.plan_year}: loaded tables lack the overall "
                    f"{overall_level!r} {entry.statement} table (reload the plan PDF with the "
                    f"current budget_pdf reader before releasing): {entry.describe()}"
                )
                raise CorrectionsError(msg)
            msg = (
                "Unknown amend entry in corrections.toml (matches no loaded table): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        if len(table_indices) > 1:
            slugs = ", ".join(tables[idx].slug or "<unknown>" for idx in table_indices)
            msg = (
                "Ambiguous amend entry in corrections.toml "
                f"(matches multiple loaded tables: {slugs}; set 'slug' to disambiguate): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        matched_by_index.setdefault(table_indices[0], []).append(entry)

    return {index: tuple(entries) for index, entries in matched_by_index.items()}


def _unresolved_table_problems(
    check_notes: str | None,
    *,
    rows: Mapping[int, Row],
    subrows: Mapping[str, SubRow],
    refiled: bool,
) -> list[str]:
    """Extract non-arithmetic reader problems that remain after refiling and amending."""
    if not check_notes:
        return []

    problems: list[str] = []
    for raw_part in check_notes.split(";"):
        part = raw_part.strip()
        if not part:
            continue
        if (
            _CHECK_FINDING.fullmatch(part)
            or _VERDICT_MISSING.fullmatch(part)
            or _READER_PLACEMENT_NOTE.fullmatch(part)
        ):
            continue
        if refiled and _DUPLICATE_TABLE_PROBLEM.fullmatch(part):
            continue
        row_missing = _MISSING_ROW_COL_PROBLEM.fullmatch(part)
        if row_missing is not None:
            row_no = int(row_missing.group(1))
            cols = [int(tok.strip()) for tok in row_missing.group(2).split(",") if tok.strip()]
            present = rows[row_no].amounts if row_no in rows else {}
            still_missing = [col for col in cols if col not in present]
            if still_missing:
                problems.append(f"row {row_no}: no amount in column {still_missing}")
            continue
        sub_missing = _MISSING_SUBROW_COL_PROBLEM.fullmatch(part)
        if sub_missing is not None:
            sub_code = sub_missing.group(1)
            cols = [int(tok.strip()) for tok in sub_missing.group(2).split(",") if tok.strip()]
            present = subrows[sub_code].amounts if sub_code in subrows else {}
            still_missing = [col for col in cols if col not in present]
            if still_missing:
                problems.append(f"row {sub_code}: no amount in column {still_missing}")
            continue
        problems.append(part)
    return problems


def apply_amends_to_table(
    *,
    statement: str,
    plan_year: int,
    overall: bool,
    pages: tuple[int, ...],
    check_notes: str | None,
    lines: Sequence[TableLine],
    amends: Sequence[Amend],
    refiled: bool = False,
    profile: StateProfile,
) -> AmendedTableResult:
    """Validate and apply ``[[amend]]`` entries to one table and re-check its totals.

    Every entry is verified against the loaded lines, columns and reader-extracted
    ``printed`` amount before updating the table in memory. The amended table is
    then checked with :func:`malenter.statement_checks.check` on the core
    :mod:`malenter.reading` format; if the resulting verdict is not ``exact`` or
    ``rounding``, raises :class:`CorrectionsError` naming the entries so an
    amend can never release a table whose sums still do not hold.

    Args:
        statement: ``"result"`` or ``"financial"``.
        plan_year: Budget year of the plan.
        overall: Whether the table uses overall model-form rules (``Gesamthaushalt``).
        pages: PDF pages spanned by the table.
        check_notes: Reader ``check_notes`` stored on ``haushalt.plan_table``.
        lines: Complete loaded lines and amounts of the table.
        amends: Reviewed :class:`Amend` entries targeting this table.
        refiled: Whether this table was also refiled in the same release.

    Returns:
        :class:`AmendedTableResult` with amended lines, resolved amend records,
        and the new check status (``"exact"`` or ``"rounding"``).

    Raises:
        CorrectionsError: If any amend targets a missing/ambiguous line or
            unknown column, duplicates a cell, mismatches ``printed``, or leaves
            the table failing or incomplete under
            :func:`malenter.statement_checks.check`.
    """
    columns_by_no: dict[int, tuple[str, int | None]] = {}
    for line in lines:
        for amt in line.amounts:
            columns_by_no.setdefault(amt.column_no, (amt.kind, amt.fiscal_year))

    amounts_by_line: dict[int, dict[int, TableAmount]] = {
        line.line_id: {amt.column_no: amt for amt in line.amounts} for line in lines
    }

    applied: list[AppliedTableAmend] = []
    seen_cells: set[tuple[int, int]] = set()
    for entry in amends:
        matching_lines = [
            line
            for line in lines
            if line.row_no == entry.row and line.item_no == entry.item and line.page == entry.page
        ]
        if not matching_lines:
            msg = (
                "Invalid amend entry in corrections.toml (no matching line in table): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        if len(matching_lines) > 1:
            msg = (
                "Ambiguous amend entry in corrections.toml (matches multiple lines in table): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        target_line = matching_lines[0]

        if entry.column not in columns_by_no:
            msg = (
                f"Invalid amend entry in corrections.toml (column {entry.column} does not exist "
                f"in table): {entry.describe()}"
            )
            raise CorrectionsError(msg)
        col_kind, col_year = columns_by_no[entry.column]
        if col_kind not in _AMEND_COLUMN_KINDS:
            msg = (
                f"Invalid amend entry in corrections.toml (column {entry.column} has unsupported "
                f"kind {col_kind!r}): {entry.describe()}"
            )
            raise CorrectionsError(msg)

        cell_key = (target_line.line_id, entry.column)
        if cell_key in seen_cells:
            msg = f"Duplicate amend entry in corrections.toml for same cell: {entry.describe()}"
            raise CorrectionsError(msg)
        seen_cells.add(cell_key)

        existing = amounts_by_line[target_line.line_id].get(entry.column)
        if entry.printed is None:
            if existing is not None:
                msg = (
                    "Stale amend entry in corrections.toml "
                    f"(expected empty cell, but reader read {existing.amount_eur} EUR): "
                    f"{entry.describe()}"
                )
                raise CorrectionsError(msg)
        else:
            if existing is None:
                msg = (
                    "Stale amend entry in corrections.toml "
                    f"(expected printed {entry.printed} EUR, but cell is empty): "
                    f"{entry.describe()}"
                )
                raise CorrectionsError(msg)
            if existing.amount_eur != entry.printed:
                msg = (
                    "Stale amend entry in corrections.toml "
                    f"(expected printed {entry.printed} EUR, but reader read "
                    f"{existing.amount_eur} EUR): {entry.describe()}"
                )
                raise CorrectionsError(msg)

        amounts_by_line[target_line.line_id][entry.column] = TableAmount(
            column_no=entry.column,
            kind=col_kind,
            fiscal_year=col_year,
            amount_eur=entry.corrected,
        )
        applied.append(
            AppliedTableAmend(
                amend=entry,
                line_id=target_line.line_id,
                label=target_line.label,
                column_kind=col_kind,
                fiscal_year=col_year,
            )
        )

    updated_lines = tuple(
        TableLine(
            line_id=line.line_id,
            position=line.position,
            row_no=line.row_no,
            item_no=line.item_no,
            breakdown=line.breakdown,
            is_total=line.is_total,
            account_groups=line.account_groups,
            label=line.label,
            page=line.page,
            amounts=tuple(
                amounts_by_line[line.line_id][col_no]
                for col_no in sorted(amounts_by_line[line.line_id])
            ),
            item_kind=line.item_kind,
            account=line.account,
            product=line.product,
            source_line=line.source_line,
        )
        for line in lines
    )

    core_columns = [
        Column(col_no, kind, fy) for col_no, (kind, fy) in sorted(columns_by_no.items())
    ]
    core_rows: dict[int, Row] = {}
    core_subrows: dict[str, SubRow] = {}
    core_extra: list[Item] = []

    for line in updated_lines:
        if line.item_no is None and line.row_no is not None:
            core_rows[line.row_no] = Row(
                number=line.row_no,
                page=line.page,
                groups=list(line.account_groups),
                words=[line.label] if line.label else [],
                amounts={amt.column_no: amt.amount_eur for amt in line.amounts},
                source_line=line.source_line,
            )
    for line in updated_lines:
        if line.item_no is None:
            continue
        if line.breakdown is True and line.row_no is not None and line.row_no in core_rows:
            core_rows[line.row_no].items.append(
                Item(
                    number=line.item_no,
                    row=line.row_no,
                    page=line.page,
                    groups=list(line.account_groups),
                    words=[line.label] if line.label else [],
                    amounts={amt.column_no: amt.amount_eur for amt in line.amounts},
                    source_line=line.source_line,
                    item_kind=line.item_kind,
                    account=line.account,
                    product=line.product,
                )
            )
        elif line.breakdown is False and SUBROW.fullmatch(line.item_no):
            core_subrows[line.item_no] = SubRow(
                code=line.item_no,
                page=line.page,
                groups=list(line.account_groups),
                words=[line.label] if line.label else [],
                amounts={amt.column_no: amt.amount_eur for amt in line.amounts},
                source_line=line.source_line,
            )
        else:
            core_extra.append(
                Item(
                    number=line.item_no,
                    row=line.row_no,
                    page=line.page,
                    groups=list(line.account_groups),
                    words=[line.label] if line.label else [],
                    amounts={amt.column_no: amt.amount_eur for amt in line.amounts},
                    source_line=line.source_line,
                    item_kind=line.item_kind,
                    account=line.account,
                    product=line.product,
                )
            )

    unresolved_problems = _unresolved_table_problems(
        check_notes,
        rows=core_rows,
        subrows=core_subrows,
        refiled=refiled,
    )
    core_table = Table(
        statement=statement,
        year=plan_year,
        unit=OVERALL_UNIT,
        parents=[],
        columns=core_columns,
        rows=core_rows,
        pages=list(pages),
        extra=core_extra,
        problems=unresolved_problems,
        overall=overall,
        accounts=False,
        cents=False,
        bare_plan=True,
        subrows=core_subrows,
    )
    verdict = check_table(core_table, profile=profile)
    if verdict.status not in ("exact", "rounding"):
        details: list[str] = [*unresolved_problems, *verdict.missing]
        details.extend(
            f"row {finding.row} column {finding.column}: "
            f"printed {finding.printed}, computed {finding.computed} ({finding.source})"
            for finding in verdict.findings
            if not finding.rounding
        )
        detail_str = "; ".join(details) if details else verdict.status
        entries_str = "; ".join(entry.describe() for entry in amends)
        msg = (
            f"Amended table still {verdict.status} after applying amends ({detail_str}): "
            f"{entries_str}"
        )
        raise CorrectionsError(msg)

    return AmendedTableResult(
        lines=updated_lines,
        applied=tuple(applied),
        check_status=verdict.status,
    )


@dataclass(frozen=True)
class ZeroedTableResult:
    """Outcome of proving and zero-replacing one table under ``[[zero_table]]``."""

    entry: ZeroTable
    lines: tuple[TableLine, ...]
    check_status: str
    printed_totals: tuple[dict[str, Any], ...]
    overview_proved_columns: tuple[int | None, ...]


def match_zero_tables(
    tables: Sequence[TableRef],
    zero_tables: Sequence[ZeroTable],
) -> dict[int, ZeroTable]:
    """Match reviewed ``[[zero_table]]`` entries against loaded plan tables.

    Args:
        tables: Loaded tables across all plans considered for release.
        zero_tables: Validated :class:`ZeroTable` entries from ``corrections.toml``.

    Returns:
        Mapping from table index (into ``tables``) to its matching :class:`ZeroTable`.

    Raises:
        CorrectionsError: If any entry matches zero or more than one table, or if
            two entries target the same table, or if ``pages`` does not match the
            table's printed pages.
    """
    if not zero_tables:
        return {}

    matched: dict[int, ZeroTable] = {}
    for entry in zero_tables:
        hits: list[int] = []
        for index, table in enumerate(tables):
            if table.plan_year != entry.plan_year or table.statement != entry.statement:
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
            if tuple(table.pages) != entry.pages:
                continue
            hits.append(index)
        if not hits:
            msg = (
                "Unknown zero_table entry in corrections.toml (matches no loaded table): "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        if len(hits) > 1:
            msg = (
                f"Ambiguous zero_table entry in corrections.toml (matches {len(hits)} tables; "
                f"add slug to disambiguate): {entry.describe()}"
            )
            raise CorrectionsError(msg)
        idx = hits[0]
        if idx in matched:
            msg = (
                "Duplicate zero_table entries target the same table in corrections.toml: "
                f"{entry.describe()}"
            )
            raise CorrectionsError(msg)
        matched[idx] = entry
    return matched


def _row_amounts_by_col_key(
    lines: Sequence[TableLine],
) -> tuple[
    dict[int, dict[tuple[str, int | None], int]],
    dict[str, dict[tuple[str, int | None], int]],
]:
    """Index row amounts and subrow amounts by ``(kind, fiscal_year)``."""
    rows: dict[int, dict[tuple[str, int | None], int]] = {}
    subrows: dict[str, dict[tuple[str, int | None], int]] = {}
    for line in lines:
        if line.item_no is not None:
            if SUBROW.fullmatch(line.item_no):
                subrows[line.item_no] = {
                    (amt.kind, amt.fiscal_year): amt.amount_eur for amt in line.amounts
                }
            continue
        if line.row_no is None:
            continue
        rows[line.row_no] = {(amt.kind, amt.fiscal_year): amt.amount_eur for amt in line.amounts}
    return rows, subrows


def _build_zero_table_printed_totals(
    lines: Sequence[TableLine],
    *,
    statement: str,
    profile: StateProfile,
) -> tuple[dict[str, Any], ...]:
    """Capture per-column headline printed totals before zeroing a table."""
    row_lines: dict[int, dict[int, int]] = {}
    cols_meta: dict[int, tuple[str, int | None]] = {}
    for line in lines:
        if line.item_no is not None or line.row_no is None:
            continue
        row_lines[line.row_no] = {amt.column_no: amt.amount_eur for amt in line.amounts}
        for amt in line.amounts:
            cols_meta.setdefault(amt.column_no, (amt.kind, amt.fiscal_year))

    if statement == "result":
        form = profile.partial_result_form(
            extended=profile.is_extended_partial_result(set(row_lines))
        )
        summary_fields = form.summary_fields
    else:
        summary_fields = profile.partial_financial.summary_fields

    totals: list[dict[str, Any]] = []
    for col_no in sorted(cols_meta):
        kind, fiscal_year = cols_meta[col_no]
        entry: dict[str, Any] = {
            "column": col_no,
            "kind": kind,
            "fiscal_year": fiscal_year,
        }
        for field_name, row_no in summary_fields:
            if row_no in row_lines and col_no in row_lines[row_no]:
                entry[f"{field_name}_eur"] = row_lines[row_no][col_no]
        totals.append(entry)
    return tuple(totals)


def prove_and_zero_table(
    *,
    entry: ZeroTable,
    target_lines: Sequence[TableLine],
    overall_lines: Sequence[TableLine] | None,
    parent_lines: Sequence[TableLine] | None,
    sibling_lines_list: Sequence[Sequence[TableLine]],
    profile: StateProfile,
) -> ZeroedTableResult:
    """Prove both halves of a ``[[zero_table]]`` correction and return zeroed lines.

    Both halves must hold before the release accepts the correction:
    1. Every mapped row of the printed table equals the overall plan in every
       column the overall plan prints (accounting for whole-only balance
       sub-rows on the financial balance row).
    2. The parent unit minus its other non-zeroed children equals 0 in every
       row and plan/commitment column; any historical ``result`` column not
       proven by the parent sum requires ``overview_pages`` in the entry.

    Raises:
        CorrectionsError: If either proof half fails.
    """
    if entry.printed_source != "overall":
        msg = (
            f"zero_table proof failed ({entry.describe()}): unsupported printed_source "
            f"{entry.printed_source!r}"
        )
        raise CorrectionsError(msg)
    if overall_lines is None:
        msg = (
            f"zero_table proof failed ({entry.describe()}): plan {entry.plan_year} has no "
            f"overall {entry.statement} plan to compare the printed table against"
        )
        raise CorrectionsError(msg)
    if parent_lines is None:
        msg = (
            f"zero_table proof failed ({entry.describe()}): target unit has no parent "
            f"{entry.statement} table to prove zero residual"
        )
        raise CorrectionsError(msg)

    target_rows, _ = _row_amounts_by_col_key(target_lines)
    overall_rows, overall_subrows = _row_amounts_by_col_key(overall_lines)
    target_col_keys: set[tuple[str, int | None]] = {
        ck for row_map in target_rows.values() for ck in row_map
    }
    overall_col_keys: set[tuple[str, int | None]] = {
        ck for row_map in overall_rows.values() for ck in row_map
    }
    shared_col_keys = sorted(
        target_col_keys & overall_col_keys,
        key=lambda ck: (ck[1] is None, ck[1] or 0, ck[0]),
    )
    if not shared_col_keys:
        msg = (
            f"zero_table proof failed ({entry.describe()}): printed table shares no columns "
            f"with the overall {entry.statement} plan"
        )
        raise CorrectionsError(msg)

    # A year the overall plan prints and the table lacks would otherwise go uncompared.
    lacking = sorted(
        {ck for row_map in overall_rows.values() for ck, value in row_map.items() if value != 0}
        - target_col_keys,
        key=lambda ck: (ck[1] is None, ck[1] or 0, ck[0]),
    )
    if lacking:
        columns = ", ".join(f"{kind} {fiscal_year}" for kind, fiscal_year in lacking)
        msg = (
            f"zero_table proof failed ({entry.describe()}): the printed table lacks the "
            f"overall {entry.statement} plan's columns {columns}"
        )
        raise CorrectionsError(msg)

    # Half 1: every cell of the printed table matches the overall plan on mapped rows
    # and shared columns; any non-zero cell in an unmapped row or unshared column fails
    # (except commitment authorisations on partial financial plans, which Muster 2 omits
    # and Half 2 proves against the parent).
    for rn, col_map in sorted(target_rows.items()):
        for ck, t_val in sorted(
            col_map.items(), key=lambda x: (x[0][1] is None, x[0][1] or 0, x[0][0])
        ):
            if ck not in overall_col_keys and t_val != 0:
                if entry.statement == "financial" and ck[0] == "commitment":
                    continue
                msg = (
                    f"zero_table proof failed ({entry.describe()}): printed row {rn} "
                    f"column {ck} ({t_val}) is absent from the overall {entry.statement} plan"
                )
                raise CorrectionsError(msg)

    if entry.statement == "result":
        extended = profile.is_extended_partial_result(set(target_rows))
        partial_form = profile.partial_result_27 if extended else profile.partial_result
        row_map = (
            profile.overall_to_partial_result_rows_27
            if extended
            else profile.overall_to_partial_result_rows_26
        )
        partial_to_overall = {partial_rn: overall_rn for overall_rn, partial_rn in row_map.items()}
        partial_to_overall[partial_form.result] = profile.overall_result.result
        overall_to_partial = {
            overall_rn: partial_rn for partial_rn, overall_rn in partial_to_overall.items()
        }
        internal_rows = {partial_form.internal_income, partial_form.internal_expenses}
        for partial_rn, col_map in sorted(target_rows.items()):
            overall_rn = partial_to_overall.get(partial_rn)
            for ck, t_val in sorted(
                col_map.items(), key=lambda x: (x[0][1] is None, x[0][1] or 0, x[0][0])
            ):
                if ck not in overall_col_keys:
                    continue
                if partial_rn in internal_rows:
                    ilb_in = target_rows.get(partial_form.internal_income, {}).get(ck, 0)
                    ilb_out = target_rows.get(partial_form.internal_expenses, {}).get(ck, 0)
                    if ilb_in != ilb_out:
                        msg = (
                            f"zero_table proof failed ({entry.describe()}): printed internal "
                            f"transfers on rows {partial_form.internal_income}/"
                            f"{partial_form.internal_expenses} column {ck} do not net to 0 "
                            f"({ilb_in} vs {ilb_out})"
                        )
                        raise CorrectionsError(msg)
                    continue
                if (
                    overall_rn is None
                    or overall_rn not in overall_rows
                    or ck not in overall_rows[overall_rn]
                ):
                    if t_val != 0:
                        msg = (
                            f"zero_table proof failed ({entry.describe()}): printed row "
                            f"{partial_rn} column {ck} ({t_val}) has no counterpart in the "
                            "overall result plan"
                        )
                        raise CorrectionsError(msg)
                    continue
                o_val = overall_rows[overall_rn][ck]
                if t_val != o_val:
                    msg = (
                        f"zero_table proof failed ({entry.describe()}): printed row {partial_rn} "
                        f"column {ck} ({t_val}) does not match overall row {overall_rn} ({o_val})"
                    )
                    raise CorrectionsError(msg)
        # Reverse check: every mapped non-zero cell in the overall result plan must be present
        # in the printed partial table (only rows absent from the partial form are excused).
        for overall_rn, partial_rn in sorted(overall_to_partial.items()):
            ov_col_map = overall_rows.get(overall_rn)
            if not ov_col_map:
                continue
            for ck in sorted(shared_col_keys, key=lambda c: (c[1] is None, c[1] or 0, c[0])):
                o_val = ov_col_map.get(ck)
                if o_val is None or o_val == 0:
                    continue
                if partial_rn not in target_rows or ck not in target_rows[partial_rn]:
                    msg = (
                        f"zero_table proof failed ({entry.describe()}): overall result row "
                        f"{overall_rn} column {ck} ({o_val}) is missing from printed row "
                        f"{partial_rn}"
                    )
                    raise CorrectionsError(msg)
    else:
        bal_row = profile.overall_financial.balance
        balance_subrows = profile.overall_financial.whole_only_balance_subrows
        for rn, col_map in sorted(target_rows.items()):
            for ck, t_val in sorted(
                col_map.items(), key=lambda x: (x[0][1] is None, x[0][1] or 0, x[0][0])
            ):
                if ck not in overall_col_keys:
                    continue
                if rn not in overall_rows or ck not in overall_rows[rn]:
                    if t_val != 0:
                        msg = (
                            f"zero_table proof failed ({entry.describe()}): printed row {rn} "
                            f"column {ck} ({t_val}) has no counterpart in the overall financial plan"
                        )
                        raise CorrectionsError(msg)
                    continue
                expected = overall_rows[rn][ck]
                if rn == bal_row:
                    expected -= sum(
                        overall_subrows.get(sr, {}).get(ck, 0) for sr in balance_subrows
                    )
                if t_val != expected:
                    msg = (
                        f"zero_table proof failed ({entry.describe()}): printed row {rn} "
                        f"column {ck} ({t_val}) does not match overall plan ({expected})"
                    )
                    raise CorrectionsError(msg)
        # Reverse check: every non-zero cell in the overall financial plan within the statutory
        # partial form rows up to the balance row (operating + investing + balance) must be present.
        partial_balance = profile.partial_financial.balance
        for rn in profile.partial_financial.summable_rows:
            if rn > partial_balance:
                continue
            ov_col_map = overall_rows.get(rn)
            if not ov_col_map:
                continue
            for ck in sorted(shared_col_keys, key=lambda c: (c[1] is None, c[1] or 0, c[0])):
                if ck not in ov_col_map:
                    continue
                expected = ov_col_map[ck]
                if rn == bal_row:
                    expected -= sum(
                        overall_subrows.get(sr, {}).get(ck, 0) for sr in balance_subrows
                    )
                if expected == 0:
                    continue
                if rn not in target_rows or ck not in target_rows[rn]:
                    msg = (
                        f"zero_table proof failed ({entry.describe()}): overall financial row "
                        f"{rn} column {ck} ({expected}) is missing from printed table"
                    )
                    raise CorrectionsError(msg)

    # Half 2: parent less other non-zeroed children equals 0 in every row and column.
    # Every row printed by the target or the parent is checked; a non-zero row or column
    # absent from the parent is never skipped silently.
    parent_rows, _ = _row_amounts_by_col_key(parent_lines)
    sibling_row_maps = [_row_amounts_by_col_key(sib)[0] for sib in sibling_lines_list]
    all_checked_rows = sorted(set(parent_rows) | set(target_rows))
    overview_proved_cols: list[int | None] = []
    for ck in sorted(target_col_keys, key=lambda c: (c[1] is None, c[1] or 0, c[0])):
        kind, fiscal_year = ck
        mismatches: list[tuple[int, int | None, int]] = []
        for rn in all_checked_rows:
            p_cols = parent_rows.get(rn, {})
            sib_sum = sum(sib.get(rn, {}).get(ck, 0) for sib in sibling_row_maps)
            t_val = target_rows.get(rn, {}).get(ck, 0)
            if ck not in p_cols:
                if t_val != 0 or sib_sum != 0:
                    mismatches.append((rn, None, sib_sum))
                continue
            p_val = p_cols[ck]
            if p_val != sib_sum:
                mismatches.append((rn, p_val, sib_sum))
        if mismatches:
            rn, p_val, sib_sum = mismatches[0]
            p_desc = "missing from parent" if p_val is None else f"parent {p_val}"
            if kind == "result":
                if not entry.overview_pages:
                    msg = (
                        f"zero_table proof failed ({entry.describe()}): parent less other children "
                        f"leaves non-zero residual in historical result column {fiscal_year} "
                        f"(row {rn}: {p_desc} vs other children {sib_sum}) and no "
                        f"overview_pages are given to prove zero"
                    )
                    raise CorrectionsError(msg)
                overview_proved_cols.append(fiscal_year)
            else:
                msg = (
                    f"zero_table proof failed ({entry.describe()}): parent less other children "
                    f"leaves non-zero residual in column {ck} (row {rn}: {p_desc} vs "
                    f"other children {sib_sum})"
                )
                raise CorrectionsError(msg)

    printed_totals = _build_zero_table_printed_totals(
        target_lines, statement=entry.statement, profile=profile
    )
    zeroed_lines = tuple(
        TableLine(
            line_id=line.line_id,
            position=line.position,
            row_no=line.row_no,
            item_no=line.item_no,
            breakdown=line.breakdown,
            is_total=line.is_total,
            account_groups=line.account_groups,
            label=line.label,
            page=line.page,
            amounts=tuple(
                TableAmount(
                    column_no=amt.column_no,
                    kind=amt.kind,
                    fiscal_year=amt.fiscal_year,
                    amount_eur=0,
                )
                for amt in line.amounts
            ),
            item_kind=line.item_kind,
            account=line.account,
            product=line.product,
            source_line=line.source_line,
        )
        for line in target_lines
    )
    return ZeroedTableResult(
        entry=entry,
        lines=zeroed_lines,
        check_status="exact",
        printed_totals=printed_totals,
        overview_proved_columns=tuple(overview_proved_cols),
    )
