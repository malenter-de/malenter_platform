"""Derive and aggregate result-plan kinds of income and expense from the model form.

Pure functions with no database dependency. Which rows of a result plan are
kinds, how each enters the final result (``sign``), and which total row it is
summed into first (``feeds``) are derived directly from
:data:`budget_pdf.forms.RULES`.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from budget_pdf.forms import RULES, Rule

Sign = Literal[1, -1]


class AmountLike(Protocol):
    """Minimal row interface required to extract a unit's result-plan kinds."""

    @property
    def ars(self) -> str: ...

    @property
    def plan_year(self) -> int: ...

    @property
    def statement(self) -> str: ...

    @property
    def unit_slug(self) -> str: ...

    @property
    def part(self) -> int: ...

    @property
    def position(self) -> int: ...

    @property
    def row_no(self) -> int: ...

    @property
    def item_no(self) -> str | None: ...

    @property
    def label(self) -> str: ...

    @property
    def column_no(self) -> int: ...

    @property
    def fiscal_year(self) -> int | None: ...

    @property
    def amount_eur(self) -> int: ...


@dataclass(frozen=True)
class KindSpec:
    """One non-total row of a model form and how it enters the form's final total.

    Attributes:
        row: Row number in the model form.
        sign: Contribution to the form's last total (``1`` raises it, ``-1`` lowers it).
        feeds: First total row number this row is summed into.
    """

    row: int
    sign: Sign
    feeds: int


def form_kinds(rules: Sequence[Rule] | None = None) -> tuple[KindSpec, ...]:
    """Derive every kind row's ``sign`` and ``feeds`` from a form's total rules.

    Expands the form's last total rule recursively: a row subtracted once has
    ``sign = -1``, subtracted twice ``sign = 1``, and ``feeds`` is the total
    row whose rule directly adds or subtracts the row. Total rows themselves
    and rows not named by any rule (such as "of which" rows) are excluded.

    Args:
        rules: Sequence of form rules whose last element is the form's final
            total. Defaults to ``budget_pdf.forms.RULES["result"]``.

    Returns:
        Derived :class:`KindSpec` entries in the form's ascending row order.

    Raises:
        ValueError: If two rules define the same total row, the rules contain
            a cycle, or a non-total row enters the final total more than once.
    """
    active_rules = RULES["result"] if rules is None else tuple(rules)
    if not active_rules:
        return ()

    rules_by_total: dict[int, Rule] = {}
    for rule in active_rules:
        if rule.total in rules_by_total:
            msg = f"Duplicate form rule for total row {rule.total}"
            raise ValueError(msg)
        rules_by_total[rule.total] = rule

    derived: dict[int, KindSpec] = {}
    visiting: set[int] = set()

    def _expand(total_row: int, current_sign: Sign) -> None:
        if total_row in visiting:
            msg = f"Cycle in form rules involving total row {total_row}"
            raise ValueError(msg)
        visiting.add(total_row)
        rule = rules_by_total[total_row]

        signed_terms: tuple[tuple[int, Sign], ...] = (
            *((term, 1) for term in rule.plus),
            *((term, -1) for term in rule.minus),
        )
        for term, delta in signed_terms:
            next_sign: Sign = 1 if current_sign * delta > 0 else -1
            if term in rules_by_total:
                _expand(term, next_sign)
            else:
                if term in derived:
                    msg = f"Non-total row {term} enters final total more than once"
                    raise ValueError(msg)
                derived[term] = KindSpec(row=term, sign=next_sign, feeds=total_row)

        visiting.remove(total_row)

    _expand(active_rules[-1].total, 1)
    return tuple(derived[row] for row in sorted(derived))


def _select_first_result_rows(rows: Sequence[AmountLike]) -> tuple[AmountLike, ...]:
    """Return the rows of the smallest ``part`` with ``statement == 'result'``."""
    by_part: dict[int, list[AmountLike]] = defaultdict(list)
    for row in rows:
        if row.statement == "result":
            by_part[row.part].append(row)
    if not by_part:
        return ()
    return tuple(by_part[min(by_part)])


def _unit_kinds_from_specs(
    first_result_rows: Sequence[AmountLike],
    specs: Sequence[KindSpec],
) -> list[dict[str, Any]]:
    if not first_result_rows or not specs:
        return []

    col_nos = sorted({row.column_no for row in first_result_rows if row.fiscal_year is not None})
    if not col_nos:
        return []

    specs_by_row = {spec.row: spec for spec in specs}
    amounts_by_row: dict[int, dict[int, int]] = defaultdict(dict)
    label_by_row: dict[int, str] = {}

    ordered_rows = sorted(first_result_rows, key=lambda r: (r.position, r.column_no))
    for row in ordered_rows:
        if row.item_no is not None or row.fiscal_year is None:
            continue
        if row.row_no not in specs_by_row:
            continue
        amounts_by_row[row.row_no][row.column_no] = row.amount_eur
        label_by_row.setdefault(row.row_no, row.label)

    kinds: list[dict[str, Any]] = []
    for spec in specs:
        col_amounts = amounts_by_row.get(spec.row)
        if col_amounts is None:
            continue
        kinds.append(
            {
                "row": spec.row,
                "label": label_by_row[spec.row],
                "sign": spec.sign,
                "feeds": spec.feeds,
                "amounts": [col_amounts.get(col_no) for col_no in col_nos],
            }
        )
    return kinds


def unit_kinds(
    unit_rows: Sequence[AmountLike],
    *,
    rules: Sequence[Rule] | None = None,
) -> list[dict[str, Any]]:
    """Build ``KindFigures`` entries for a single unit from its first result table.

    Selects the unit's first result table (smallest ``part`` with
    ``statement == "result"``), ignores item lines and columns without a
    ``fiscal_year``, and returns one entry per printed kind row in the model
    form's order. Returns an empty list for a unit without a result table.

    Args:
        unit_rows: Amount rows for one unit (either all its rows or already
            filtered to its first result table).
        rules: Optional form rules overriding ``budget_pdf.forms.RULES["result"]``.

    Returns:
        List of ``KindFigures`` dictionaries matching the OpenAPI contract.
    """
    first_rows = _select_first_result_rows(unit_rows)
    if not first_rows:
        return []
    return _unit_kinds_from_specs(first_rows, form_kinds(rules))


def sum_kinds(
    leaf_kinds: Sequence[Sequence[Mapping[str, Any]]],
    *,
    leaf_columns: Sequence[Sequence[tuple[int, str]]] | None = None,
    target_columns: Sequence[tuple[int, str]] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate ``KindFigures`` across the leaves below a tree node.

    Sums each kind row's amounts column by column across the leaves, yielding
    ``None`` in a column where no leaf prints that row. Where leaves print
    different labels for the same row, chooses the most frequent label (breaking
    ties alphabetically for determinism).

    Args:
        leaf_kinds: One sequence of ``KindFigures`` dictionaries per leaf.
        leaf_columns: Optional sequence of ``(fiscal_year, role)`` column keys
            per leaf, aligned with each leaf's ``figures``. When omitted, all
            non-empty leaves must share the same positional columns.
        target_columns: Optional ``(fiscal_year, role)`` column keys for the
            returned node, aligned with the node's ``figures``. Required when
            ``leaf_columns`` is provided.

    Returns:
        List of aggregated ``KindFigures`` dictionaries in ascending row order.

    Raises:
        ValueError: If column metadata is inconsistent or two leaves disagree
            on ``(sign, feeds)`` for the same row.
    """
    if (leaf_columns is None) != (target_columns is None):
        msg = "leaf_columns and target_columns must either both be provided or both be omitted"
        raise ValueError(msg)

    if not leaf_kinds:
        return []

    if leaf_columns is not None and target_columns is not None:
        if len(leaf_columns) != len(leaf_kinds):
            msg = "leaf_columns length must match leaf_kinds length"
            raise ValueError(msg)
        return _sum_kinds_by_key(leaf_kinds, leaf_columns, target_columns)

    return _sum_kinds_positional(leaf_kinds)


def _sum_kinds_positional(
    leaf_kinds: Sequence[Sequence[Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    col_count: int | None = None
    for entries in leaf_kinds:
        for entry in entries:
            length = len(entry["amounts"])
            if col_count is None:
                col_count = length
            elif length != col_count:
                msg = f"Inconsistent kind amount lengths across leaves: {col_count} vs {length}"
                raise ValueError(msg)
    if col_count is None:
        return []

    synthetic_cols = tuple((idx, "col") for idx in range(col_count))
    return _sum_kinds_by_key(
        leaf_kinds,
        [synthetic_cols for _ in leaf_kinds],
        synthetic_cols,
    )


def _sum_kinds_by_key(
    leaf_kinds: Sequence[Sequence[Mapping[str, Any]]],
    leaf_columns: Sequence[Sequence[tuple[int, str]]],
    target_columns: Sequence[tuple[int, str]],
) -> list[dict[str, Any]]:
    if not target_columns:
        return []

    meta_by_row: dict[int, tuple[int, int]] = {}
    label_counts: dict[int, Counter[str]] = defaultdict(Counter)
    values_by_row_col: dict[int, dict[tuple[int, str], list[int]]] = defaultdict(
        lambda: defaultdict(list)
    )

    for entries, cols in zip(leaf_kinds, leaf_columns, strict=True):
        for entry in entries:
            row_no = int(entry["row"])
            sign = int(entry["sign"])
            feeds = int(entry["feeds"])
            label = str(entry["label"])
            amounts = entry["amounts"]
            if len(amounts) != len(cols):
                msg = (
                    f"Kind row {row_no} has {len(amounts)} amounts but leaf has {len(cols)} columns"
                )
                raise ValueError(msg)

            existing = meta_by_row.get(row_no)
            pair = (sign, feeds)
            if existing is None:
                meta_by_row[row_no] = pair
            elif existing != pair:
                msg = f"Conflicting (sign, feeds) for row {row_no}: {existing} vs {pair}"
                raise ValueError(msg)

            label_counts[row_no][label] += 1
            for col_key, amount in zip(cols, amounts, strict=True):
                if amount is not None:
                    values_by_row_col[row_no][col_key].append(int(amount))

    aggregated: list[dict[str, Any]] = []
    for row_no in sorted(meta_by_row):
        sign, feeds = meta_by_row[row_no]
        label = min(
            label_counts[row_no].items(),
            key=lambda item: (-item[1], item[0]),
        )[0]
        row_cols = values_by_row_col[row_no]
        amounts_out = [
            sum(row_cols[col_key]) if row_cols.get(col_key) else None for col_key in target_columns
        ]
        aggregated.append(
            {
                "row": row_no,
                "label": label,
                "sign": sign,
                "feeds": feeds,
                "amounts": amounts_out,
            }
        )
    return aggregated


def _figure_columns(figures: Sequence[Mapping[str, Any]]) -> tuple[tuple[int, str], ...]:
    return tuple((int(entry["fiscal_year"]), str(entry["role"])) for entry in figures)


def attach_kinds(
    nodes: Sequence[Mapping[str, Any]],
    amounts: Sequence[AmountLike],
    *,
    ars: str,
    plan_year: int,
    rules: Sequence[Rule] | None = None,
) -> list[dict[str, Any]]:
    """Return a copy of a lens tree with ``kinds`` attached to every node.

    Pure function: leaves the input ``nodes`` sequence and its node mappings
    untouched. A unit node with its own result table carries the kinds of its
    first result table. A node above units (root, area, group, unassigned, or
    a container unit without its own result table) sums the kinds of the exact
    leaves below it that its ``figures`` sum. A unit without a result table
    and without descendant leaves carries an empty list.

    Args:
        nodes: Lens-tree node mappings produced by ``get_lens``.
        amounts: Released amount rows (typically ``PublishedRelease.amounts``).
        ars: Municipality regional key of the release.
        plan_year: Plan year of the lens tree.
        rules: Optional form rules overriding ``budget_pdf.forms.RULES["result"]``.

    Returns:
        New list of node dictionaries in the same order as ``nodes``, each
        carrying a ``kinds`` entry.
    """
    specs = form_kinds(rules)

    result_parts_by_unit: dict[str, dict[int, list[AmountLike]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in amounts:
        if row.ars == ars and row.plan_year == plan_year and row.statement == "result":
            result_parts_by_unit[row.unit_slug][row.part].append(row)

    first_result_by_unit: dict[str, tuple[AmountLike, ...]] = {
        slug: tuple(parts[min(parts)]) for slug, parts in result_parts_by_unit.items()
    }

    nodes_by_id: dict[str, Mapping[str, Any]] = {str(node["id"]): node for node in nodes}
    children_by_id: dict[str, list[str]] = defaultdict(list)
    for node in nodes:
        parent_id = node["parent"]
        if parent_id is not None:
            children_by_id[str(parent_id)].append(str(node["id"]))

    visiting: set[str] = set()
    visited: set[str] = set()
    has_figs: dict[str, bool] = {}
    descendant_leaves: dict[str, tuple[str, ...]] = {}
    kinds_by_id: dict[str, list[dict[str, Any]]] = {}

    def _visit(node_id: str) -> None:
        if node_id in visited:
            return
        if node_id in visiting:
            msg = f"Cycle detected in lens tree involving node {node_id!r}"
            raise ValueError(msg)
        visiting.add(node_id)

        child_ids = children_by_id.get(node_id, [])
        for cid in child_ids:
            _visit(cid)

        node = nodes_by_id[node_id]
        unit = node["unit"]
        slug = str(unit["slug"]) if node["kind"] == "unit" and unit is not None else None
        has_own_result = slug is not None and slug in first_result_by_unit
        child_has_figs = any(has_figs[cid] for cid in child_ids)
        has_figs[node_id] = has_own_result or child_has_figs
        is_leaf = has_own_result and not child_has_figs

        if is_leaf:
            descendant_leaves[node_id] = (node_id,)
        else:
            leaves: list[str] = []
            for cid in child_ids:
                leaves.extend(descendant_leaves[cid])
            descendant_leaves[node_id] = tuple(leaves)

        if slug is not None and slug in first_result_by_unit:
            kinds_by_id[node_id] = _unit_kinds_from_specs(first_result_by_unit[slug], specs)
        elif descendant_leaves[node_id]:
            leaf_ids = descendant_leaves[node_id]
            kinds_by_id[node_id] = sum_kinds(
                [kinds_by_id[leaf_id] for leaf_id in leaf_ids],
                leaf_columns=[
                    _figure_columns(nodes_by_id[leaf_id]["figures"]) for leaf_id in leaf_ids
                ],
                target_columns=_figure_columns(node["figures"]),
            )
        else:
            kinds_by_id[node_id] = []

        visiting.remove(node_id)
        visited.add(node_id)

    for node in nodes:
        _visit(str(node["id"]))

    return [{**node, "kinds": kinds_by_id[str(node["id"])]} for node in nodes]
