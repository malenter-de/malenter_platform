"""Derive and aggregate result-plan and financial-plan kinds from the model forms.

Pure functions with no database dependency. Which rows of a statement are kinds,
how each enters the form's totals (``sign``), and which total row it is summed
into first (``feeds``) are derived directly from :data:`haushaltsrecht.forms.RULES`.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from haushaltsrecht import RowBlock, Rule, StateProfile

Sign = Literal[1, -1]
Statement = Literal["result", "financial"]
ColumnKey = tuple[int | None, str]

_VALID_STATEMENTS: frozenset[str] = frozenset(("result", "financial"))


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
    def row_no(self) -> int | None: ...

    @property
    def item_no(self) -> str | None: ...

    @property
    def breakdown(self) -> bool | None: ...

    @property
    def label(self) -> str: ...

    @property
    def column_no(self) -> int: ...

    @property
    def kind(self) -> str: ...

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
        block: Named statement block derived from :mod:`haushaltsrecht.state_forms`.
        total: Whether the row is a statutory total or balance line (always False for kinds).
        plain_de: Plain-language German display name.
        plain_en: Plain-language English display name.
        slug_de: Stable German URL path segment.
        slug_en: Stable English URL path segment.
    """

    row: int
    sign: Sign
    feeds: int
    block: RowBlock
    total: bool
    plain_de: str
    plain_en: str
    slug_de: str
    slug_en: str


@dataclass(frozen=True)
class StatementLeaves:
    """Resolved statement ownership and descendant leaves for every node of a lens tree.

    Attributes:
        has_own: Mapping from node id to whether that node is a unit with its
            own table of the statement.
        descendant_leaves: Mapping from node id to the tuple of descendant leaf
            unit slugs that contribute to its aggregate (its own unit slug when
            it is a leaf).
    """

    has_own: Mapping[str, bool]
    descendant_leaves: Mapping[str, tuple[str, ...]]


def resolve_statement_leaves(
    nodes: Sequence[Mapping[str, Any]],
    units_with_statement: Collection[str],
    *,
    leaf_units: Collection[str] | None = None,
    extra_leaves: Mapping[str, Sequence[str]] | None = None,
) -> StatementLeaves:
    """Walk a lens tree bottom-up to identify statement-owning units and leaves.

    A unit node is a leaf for a statement when it has its own table of that
    statement (and, when ``leaf_units`` is given, belongs to the plan's
    statement leaves) and no descendant below it contributes a leaf. Ancestors
    above units (and container units without their own table) aggregate the
    exact leaf unit slugs below them — including any off-tree leaves attributed
    via ``extra_leaves`` — never double-counting an intermediate unit that
    prints its own table.

    Args:
        nodes: Lens-tree node mappings with ``id``, ``parent``, ``kind`` and ``unit``.
        units_with_statement: Unit slugs that have a released table for the statement.
        leaf_units: Optional explicit set of plan-wide leaf unit slugs for the
            statement. When provided, an on-tree unit with its own table still
            keeps ``has_own = True`` (so it prints its own table) but only enters
            ancestor sums if its slug is in ``leaf_units``.
        extra_leaves: Optional mapping from host node id to off-tree leaf unit
            slugs attributed to that node (and its ancestors).

    Returns:
        Resolved :class:`StatementLeaves` for every node in ``nodes``, with
        ``descendant_leaves`` holding leaf unit slugs.

    Raises:
        ValueError: If ``nodes`` contains a parent cycle.
    """
    nodes_by_id: dict[str, Mapping[str, Any]] = {str(node["id"]): node for node in nodes}
    children_by_id: dict[str, list[str]] = defaultdict(list)
    for node in nodes:
        parent_id = node["parent"]
        if parent_id is not None:
            children_by_id[str(parent_id)].append(str(node["id"]))

    visiting: set[str] = set()
    visited: set[str] = set()
    has_figs: dict[str, bool] = {}
    has_own: dict[str, bool] = {}
    descendant_leaves: dict[str, tuple[str, ...]] = {}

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
        own = slug is not None and slug in units_with_statement
        eligible_leaf = own if leaf_units is None else (slug is not None and slug in leaf_units)
        extra = tuple(extra_leaves.get(node_id, ())) if extra_leaves is not None else ()
        child_has = any(has_figs[cid] for cid in child_ids)
        has_own[node_id] = own
        has_figs[node_id] = eligible_leaf or child_has or bool(extra)
        is_leaf = eligible_leaf and not child_has and not extra

        if is_leaf and slug is not None:
            descendant_leaves[node_id] = (slug,)
        else:
            leaves: list[str] = []
            for cid in child_ids:
                leaves.extend(descendant_leaves[cid])
            leaves.extend(extra)
            descendant_leaves[node_id] = tuple(leaves)

        visiting.remove(node_id)
        visited.add(node_id)

    for node in nodes:
        _visit(str(node["id"]))

    return StatementLeaves(has_own=has_own, descendant_leaves=descendant_leaves)


def _require_statement(statement: str) -> Statement:
    if statement not in _VALID_STATEMENTS:
        msg = f"Unsupported statement {statement!r}: expected 'result' or 'financial'"
        raise ValueError(msg)
    return "result" if statement == "result" else "financial"


def form_kinds(
    rules: Sequence[Rule] | None = None,
    *,
    statement: Statement = "result",
    overall: bool = False,
    extended: bool = False,
    profile: StateProfile,
) -> tuple[KindSpec, ...]:
    """Derive every kind row's ``sign``, ``feeds`` and statutory semantics from a form's rules.

    Expands every top-level total rule (every total not referenced by another
    rule, such as row 26 of the result plan or rows 36 and 43 of the financial
    plan) recursively: a row subtracted once has ``sign = -1``, subtracted twice
    ``sign = 1``, and ``feeds`` is the total row whose rule directly adds or
    subtracts the row. Each row's ``block``, ``total``, plain German/English
    names and URL slugs are taken from ``profile``; a row without a statutory
    block raises :class:`ValueError`. Total rows themselves and rows not named
    by any rule (such as "of which" rows) are excluded.

    Args:
        rules: Sequence of form rules overriding ``profile.form_rules[statement]``.
        statement: Statement whose model form to read when ``rules`` is ``None``
            (``"result"`` or ``"financial"``).
        overall: True for Muster 1/2 overall plans and §§ 45/46 annual accounts;
            inferred when ``rules`` is ``profile.overall_result_base_rules``.
        extended: True for the 27-row Muster 3 partial result variant; inferred
            when ``rules`` is ``profile.partial_result_27_rules``.
        profile: Statutory state budget profile.

    Returns:
        Derived :class:`KindSpec` entries in the form's ascending row order.

    Raises:
        ValueError: If ``statement`` is unsupported, two rules define the same
            total row, the rules contain a cycle, a non-total row enters a
            top-level total more than once, or a row has no statutory block.
    """
    valid_statement = _require_statement(statement)
    is_overall = overall or (rules is profile.overall_result_base_rules)
    is_extended = extended or (rules is profile.partial_result_27_rules)
    if rules is None:
        if valid_statement == "result" and is_overall:
            active_rules: tuple[Rule, ...] = profile.overall_result_base_rules
        elif valid_statement == "result" and is_extended:
            active_rules = profile.partial_result_27_rules
        else:
            active_rules = profile.form_rules.get(valid_statement, ())
    else:
        active_rules = tuple(rules)
    if not active_rules:
        return ()

    rules_by_total: dict[int, Rule] = {}
    for rule in active_rules:
        if rule.total in rules_by_total:
            msg = f"Duplicate form rule for total row {rule.total}"
            raise ValueError(msg)
        rules_by_total[rule.total] = rule

    referenced_totals = {
        term for rule in active_rules for term in rule.terms if term in rules_by_total
    }
    root_totals = [rule.total for rule in active_rules if rule.total not in referenced_totals]
    if not root_totals:
        msg = f"Cycle in form rules involving total row {active_rules[0].total}"
        raise ValueError(msg)

    derived: dict[int, KindSpec] = {}
    visiting: set[int] = set()
    expanded_totals: set[int] = set()

    def _expand(total_row: int, current_sign: Sign) -> None:
        if total_row in visiting:
            msg = f"Cycle in form rules involving total row {total_row}"
            raise ValueError(msg)
        visiting.add(total_row)
        expanded_totals.add(total_row)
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
                meta = profile.require_row_spec(
                    valid_statement,
                    term,
                    overall=is_overall,
                    extended=is_extended,
                )
                derived[term] = KindSpec(
                    row=term,
                    sign=next_sign,
                    feeds=total_row,
                    block=meta.block,
                    total=meta.is_total,
                    plain_de=meta.plain_de,
                    plain_en=meta.plain_en,
                    slug_de=meta.slug_de,
                    slug_en=meta.slug_en,
                )

        visiting.remove(total_row)

    for root_total in root_totals:
        _expand(root_total, 1)

    unvisited = [rule.total for rule in active_rules if rule.total not in expanded_totals]
    if unvisited:
        msg = f"Cycle in form rules involving total row {unvisited[0]}"
        raise ValueError(msg)

    return tuple(derived[row] for row in sorted(derived))


def _select_first_statement_rows(
    rows: Sequence[AmountLike],
    statement: Statement = "result",
) -> tuple[AmountLike, ...]:
    """Return the rows of the smallest ``part`` matching ``statement``."""
    by_part: dict[int, list[AmountLike]] = defaultdict(list)
    for row in rows:
        if row.statement == statement:
            by_part[row.part].append(row)
    if not by_part:
        return ()
    return tuple(by_part[min(by_part)])


def supplemental_financing_rows(
    unit_rows: Sequence[AmountLike],
    *,
    profile: StateProfile,
) -> dict[int, tuple[str, dict[tuple[str, int | None], int]]]:
    """Extract financing rows 37..42 from a unit's financial tables where part 1 omits them.

    Inspects the unit's financial parts in ascending ``part`` order and fills any
    ``(row_no, (kind, fiscal_year))`` cell in rows 37..42 that part 1 does not
    print explicitly (for example, when a supplementary budget prints explicit
    rows 37..42 for the budget year while earlier/later columns remain listed
    only as extra items below row 36):

    1. If a later part prints explicit financing rows (37..42, ``item_no is None``),
       returns those missing cells keyed by ``(kind, fiscal_year)``.
    2. Otherwise, if any part lists six-to-eight-digit statutory financing account
       items directly below row 36 (``row_no == profile.partial_financial.balance``,
       ``breakdown is False``, matched by ``profile.financing_row_for_account``),
       sums those items per mapped row (37..42) and ``(kind, fiscal_year)`` from
       the first such part for columns not already explicit on part 1, labelled
       with ``profile.financing_row_labels``.

    Args:
        unit_rows: Amount rows for one unit across all parts.
        profile: Statutory state budget profile.

    Returns:
        Mapping from financing row number to ``(label, {(kind, fiscal_year): amount})``.
    """
    by_part: dict[int, list[AmountLike]] = defaultdict(list)
    for row in unit_rows:
        if row.statement == "financial":
            by_part[row.part].append(row)
    if not by_part:
        return {}

    financing_labels = profile.financing_row_labels
    parts = sorted(by_part)
    first_rows = by_part[parts[0]]
    explicit_first: set[tuple[int, tuple[str, int | None]]] = {
        (row.row_no, (row.kind, row.fiscal_year))
        for row in first_rows
        if row.item_no is None and row.row_no is not None and row.row_no in financing_labels
    }
    first_cols: set[tuple[str, int | None]] = {(row.kind, row.fiscal_year) for row in first_rows}
    if explicit_first and all(
        any((rn, col) in explicit_first for rn in financing_labels) for col in first_cols
    ):
        return {}

    for part in parts[1:]:
        explicit_amounts: dict[int, dict[tuple[str, int | None], int]] = defaultdict(dict)
        explicit_labels: dict[int, str] = {}
        for row in sorted(by_part[part], key=lambda r: (r.position, r.column_no)):
            if row.item_no is None and row.row_no is not None and row.row_no in financing_labels:
                col_key = (row.kind, row.fiscal_year)
                if (row.row_no, col_key) in explicit_first:
                    continue
                explicit_amounts[row.row_no][col_key] = row.amount_eur
                explicit_labels.setdefault(row.row_no, row.label)
        if explicit_amounts:
            return {
                row_no: (explicit_labels[row_no], dict(col_map))
                for row_no, col_map in explicit_amounts.items()
            }

    for part in parts:
        summed: dict[int, dict[tuple[str, int | None], int]] = defaultdict(lambda: defaultdict(int))
        for row in by_part[part]:
            if (
                row.row_no != profile.partial_financial.balance
                or row.item_no is None
                or row.breakdown is not False
            ):
                continue
            mapped_row = profile.financing_row_for_account(row.item_no)
            if mapped_row is None:
                continue
            col_key = (row.kind, row.fiscal_year)
            if (mapped_row, col_key) in explicit_first:
                continue
            summed[mapped_row][col_key] += row.amount_eur
        if summed:
            return {
                row_no: (financing_labels[row_no], dict(col_map))
                for row_no, col_map in summed.items()
            }

    return {}


def _row_replaced_dict(row: AmountLike) -> dict[str, Any] | None:
    supp = getattr(row, "supplement", None)
    if supp is None:
        return None
    orig_sha = getattr(row, "replaced_document_sha256", None)
    supp_sha = getattr(row, "document_sha256", None)
    if orig_sha is None or supp_sha is None:
        return None
    derived = getattr(row, "supplement_derived", None)
    out: dict[str, Any] = {
        "amount_eur": getattr(row, "replaced_amount_eur", None),
        "document_sha256": str(orig_sha),
        "page": getattr(row, "replaced_page", None),
        "supplement": int(supp),
        "supplement_document_sha256": str(supp_sha),
        "supplement_page": (
            None if derived in ("upper_sum", "overall_attribution") else getattr(row, "page", None)
        ),
    }
    if derived is not None:
        out["derived"] = True
    return out


def _unit_kinds_from_specs(
    first_rows: Sequence[AmountLike],
    specs: Sequence[KindSpec],
    *,
    include_commitment: bool = False,
    supplemental: Mapping[int, tuple[str, Mapping[tuple[str, int | None], int]]] | None = None,
) -> list[dict[str, Any]]:
    if not first_rows or not specs:
        return []

    col_key_by_no: dict[int, tuple[str, int | None]] = {}
    for row in first_rows:
        if not include_commitment and row.fiscal_year is None:
            continue
        col_key_by_no.setdefault(row.column_no, (row.kind, row.fiscal_year))
    col_nos = sorted(col_key_by_no)
    if not col_nos:
        return []

    specs_by_row = {spec.row: spec for spec in specs}
    amounts_by_row: dict[int, dict[int, int]] = defaultdict(dict)
    replaced_by_row: dict[int, dict[int, dict[str, Any]]] = defaultdict(dict)
    label_by_row: dict[int, str] = {}

    ordered_rows = sorted(first_rows, key=lambda r: (r.position, r.column_no))
    for row in ordered_rows:
        if row.item_no is not None:
            continue
        if not include_commitment and row.fiscal_year is None:
            continue
        if row.row_no is None or row.row_no not in specs_by_row:
            continue
        amounts_by_row[row.row_no][row.column_no] = row.amount_eur
        rep = _row_replaced_dict(row)
        if rep is not None:
            replaced_by_row[row.row_no][row.column_no] = rep
        label_by_row.setdefault(row.row_no, row.label)

    if supplemental:
        for row_no, (supp_label, by_key) in supplemental.items():
            if row_no not in specs_by_row:
                continue
            existing_cols = amounts_by_row.get(row_no, {})
            mapped_cols: dict[int, int] = dict(existing_cols)
            added_any = False
            for col_no in col_nos:
                if col_no in mapped_cols:
                    continue
                val = by_key.get(col_key_by_no[col_no])
                if val is not None:
                    mapped_cols[col_no] = val
                    added_any = True
            if added_any:
                amounts_by_row[row_no] = mapped_cols
                label_by_row.setdefault(row_no, supp_label)

    kinds: list[dict[str, Any]] = []
    for spec in specs:
        col_amounts = amounts_by_row.get(spec.row)
        if col_amounts is None:
            continue
        entry: dict[str, Any] = {
            "row": spec.row,
            "label": label_by_row[spec.row],
            "sign": spec.sign,
            "feeds": spec.feeds,
            "block": spec.block,
            "total": spec.total,
            "plain_de": spec.plain_de,
            "plain_en": spec.plain_en,
            "slug_de": spec.slug_de,
            "slug_en": spec.slug_en,
            "amounts": [col_amounts.get(col_no) for col_no in col_nos],
        }
        col_replaced = replaced_by_row.get(spec.row)
        if col_replaced:
            entry["replaced"] = [col_replaced.get(col_no) for col_no in col_nos]
        kinds.append(entry)
    return kinds


def unit_kinds(
    unit_rows: Sequence[AmountLike],
    *,
    statement: Statement = "result",
    rules: Sequence[Rule] | None = None,
    profile: StateProfile,
) -> list[dict[str, Any]]:
    """Build ``KindFigures`` entries for a single unit from its first table of ``statement``.

    Selects the unit's first table (smallest ``part`` matching ``statement``),
    ignores item lines, skips commitment columns without a ``fiscal_year`` for
    ``"result"`` (keeping them in printed order for ``"financial"``), and returns
    one entry per printed kind row in the model form's order. For ``"financial"``
    tables that omit rows 37..43, supplements rows 37..42 from any explicit later
    part or unheaded statutory financing account items printed below row 36.
    Returns an empty list for a unit without a table of ``statement``.

    Args:
        unit_rows: Amount rows for one unit (either all its rows or already
            filtered to its first table of ``statement``).
        statement: Statement to extract (``"result"`` or ``"financial"``).
        rules: Optional form rules overriding ``profile.form_rules[statement]``.
        profile: Statutory state budget profile.

    Returns:
        List of ``KindFigures`` dictionaries matching the OpenAPI contract.
    """
    valid_statement = _require_statement(statement)
    first_rows = _select_first_statement_rows(unit_rows, valid_statement)
    if not first_rows:
        return []
    extended = (
        rules is None
        and valid_statement == "result"
        and profile.is_extended_partial_result(
            {r.row_no for r in first_rows if r.item_no is None and r.row_no is not None}
        )
    )
    return _unit_kinds_from_specs(
        first_rows,
        form_kinds(rules, statement=valid_statement, extended=extended, profile=profile),
        include_commitment=(valid_statement == "financial"),
        supplemental=(
            supplemental_financing_rows(unit_rows, profile=profile)
            if valid_statement == "financial"
            else None
        ),
    )


def sum_kinds(
    leaf_kinds: Sequence[Sequence[Mapping[str, Any]]],
    *,
    leaf_columns: Sequence[Sequence[ColumnKey]] | None = None,
    target_columns: Sequence[ColumnKey] | None = None,
    profile: StateProfile,
) -> list[dict[str, Any]]:
    """Aggregate ``KindFigures`` across the leaves below a tree node.

    Sums each kind row's amounts column by column across the leaves, yielding
    ``None`` in a column where no leaf prints that row. Where leaves print
    different labels for the same row, chooses the most frequent label (breaking
    ties alphabetically for determinism).

    Args:
        leaf_kinds: One sequence of ``KindFigures`` dictionaries per leaf.
        leaf_columns: Optional sequence of ``(fiscal_year, role)`` column keys
            per leaf, aligned with each leaf's figures (``fiscal_year`` may be
            ``None`` for a commitment column). When omitted, all non-empty
            leaves must share the same positional columns.
        target_columns: Optional ``(fiscal_year, role)`` column keys for the
            returned node, aligned with the node's figures. Required when
            ``leaf_columns`` is provided.
        profile: Statutory state budget profile.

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
        return _sum_kinds_by_key(leaf_kinds, leaf_columns, target_columns, profile=profile)

    return _sum_kinds_positional(leaf_kinds, profile=profile)


def _sum_kinds_positional(
    leaf_kinds: Sequence[Sequence[Mapping[str, Any]]],
    *,
    profile: StateProfile,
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

    synthetic_cols: tuple[ColumnKey, ...] = tuple((idx, "col") for idx in range(col_count))
    return _sum_kinds_by_key(
        leaf_kinds,
        [synthetic_cols for _ in leaf_kinds],
        synthetic_cols,
        profile=profile,
    )


def _sum_kinds_by_key(
    leaf_kinds: Sequence[Sequence[Mapping[str, Any]]],
    leaf_columns: Sequence[Sequence[ColumnKey]],
    target_columns: Sequence[ColumnKey],
    *,
    profile: StateProfile,
) -> list[dict[str, Any]]:
    if not target_columns:
        return []

    # Key kinds by semantic meaning (block, slug_en) so mixed 26-row and 27-row
    # partial-plan leaves sum the same economic kind instead of colliding on
    # shifted form row numbers (Review 1 M2).
    meta_by_key: dict[tuple[str, str], tuple[int, bool, str, str, str]] = {}
    row_feeds_by_key: dict[tuple[str, str], set[tuple[int, int]]] = defaultdict(set)
    label_counts: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    values_by_key_col: dict[tuple[str, str], dict[ColumnKey, list[int]]] = defaultdict(
        lambda: defaultdict(list)
    )
    orig_values_by_key_col: dict[tuple[str, str], dict[ColumnKey, list[int]]] = defaultdict(
        lambda: defaultdict(list)
    )
    replaced_meta_by_key_col: dict[tuple[str, str], dict[ColumnKey, list[Mapping[str, Any]]]] = (
        defaultdict(lambda: defaultdict(list))
    )

    for entries, cols in zip(leaf_kinds, leaf_columns, strict=True):
        for entry in entries:
            row_no = int(entry["row"])
            sign = int(entry["sign"])
            feeds = int(entry["feeds"])
            raw_block = entry.get("block")
            if not isinstance(raw_block, str) or raw_block not in profile.valid_row_blocks:
                msg = f"Kind row {row_no} is missing a valid statutory block: {raw_block!r}"
                raise ValueError(msg)
            total = bool(entry.get("total", False))
            plain_de = str(entry["plain_de"])
            plain_en = str(entry["plain_en"])
            slug_de = str(entry["slug_de"])
            slug_en = str(entry["slug_en"])
            label = str(entry["label"])
            amounts = entry["amounts"]
            replaced_list = entry.get("replaced")
            if len(amounts) != len(cols):
                msg = (
                    f"Kind row {row_no} has {len(amounts)} amounts but leaf has {len(cols)} columns"
                )
                raise ValueError(msg)

            sem_key = (raw_block, slug_en)
            existing = meta_by_key.get(sem_key)
            meta_tuple = (sign, total, plain_de, plain_en, slug_de)
            if existing is None:
                meta_by_key[sem_key] = meta_tuple
            elif existing != meta_tuple:
                msg = f"Conflicting metadata for {sem_key}: {existing} vs {meta_tuple}"
                raise ValueError(msg)

            row_feeds_by_key[sem_key].add((row_no, feeds))
            label_counts[sem_key][label] += 1
            for idx, (col_key, amount) in enumerate(zip(cols, amounts, strict=True)):
                rep = (
                    replaced_list[idx]
                    if replaced_list is not None and idx < len(replaced_list)
                    else None
                )
                if amount is not None:
                    values_by_key_col[sem_key][col_key].append(int(amount))
                if rep is not None:
                    replaced_meta_by_key_col[sem_key][col_key].append(rep)
                    orig_val = rep.get("amount_eur")
                    if orig_val is not None:
                        orig_values_by_key_col[sem_key][col_key].append(int(orig_val))
                elif amount is not None:
                    orig_values_by_key_col[sem_key][col_key].append(int(amount))

    # Choose (row_no, feeds) for each semantic key. Homogeneous leaves (all 26-row
    # or all 27-row) keep their exact form row numbers; mixed 26/27 leaves
    # normalise shared result kinds onto the canonical 26-row partial form so row
    # numbers never collide.
    has_mixed_rows = any(len(pairs) > 1 for pairs in row_feeds_by_key.values())
    if not has_mixed_rows:
        seen_rows: set[int] = set()
        for pairs in row_feeds_by_key.values():
            rno = next(iter(pairs))[0]
            if rno in seen_rows:
                has_mixed_rows = True
                break
            seen_rows.add(rno)

    canonical_partial: dict[tuple[str, str], tuple[int, int]] = (
        {
            (s.block, s.slug_en): (s.row, s.feeds)
            for s in form_kinds(None, profile=profile, statement="result")
        }
        if has_mixed_rows
        else {}
    )

    resolved_row_feeds: dict[tuple[str, str], tuple[int, int]] = {}
    for sem_key, pairs in row_feeds_by_key.items():
        if not has_mixed_rows:
            resolved_row_feeds[sem_key] = next(iter(pairs))
        elif sem_key in canonical_partial:
            resolved_row_feeds[sem_key] = canonical_partial[sem_key]
        else:
            resolved_row_feeds[sem_key] = min(pairs)

    aggregated: list[dict[str, Any]] = []
    for sem_key in sorted(meta_by_key, key=lambda k: (resolved_row_feeds[k][0], k)):
        block, slug_en = sem_key
        sign, total, plain_de, plain_en, slug_de = meta_by_key[sem_key]
        row_no, feeds = resolved_row_feeds[sem_key]
        label = min(
            label_counts[sem_key].items(),
            key=lambda item: (-item[1], item[0]),
        )[0]
        row_cols = values_by_key_col[sem_key]
        orig_cols = orig_values_by_key_col[sem_key]
        rep_cols = replaced_meta_by_key_col[sem_key]
        amounts_out = [
            sum(row_cols[col_key]) if row_cols.get(col_key) else None for col_key in target_columns
        ]
        replaced_out: list[dict[str, Any] | None] = []
        any_replaced = False
        for col_key, cur_amt in zip(target_columns, amounts_out, strict=True):
            reps = rep_cols.get(col_key)
            if not reps:
                replaced_out.append(None)
                continue
            orig_sum = sum(orig_cols[col_key]) if orig_cols.get(col_key) else None
            if orig_sum == cur_amt:
                replaced_out.append(None)
                continue
            top_rep = max(reps, key=lambda r: int(r["supplement"]))
            orig_pages = {r["page"] for r in reps if r.get("page") is not None}
            supp_pages = {
                r["supplement_page"] for r in reps if r.get("supplement_page") is not None
            }
            any_replaced = True
            rep_entry: dict[str, Any] = {
                "amount_eur": orig_sum,
                "document_sha256": str(top_rep["document_sha256"]),
                "page": next(iter(orig_pages)) if len(reps) == 1 and len(orig_pages) == 1 else None,
                "supplement": int(top_rep["supplement"]),
                "supplement_document_sha256": str(top_rep["supplement_document_sha256"]),
                "supplement_page": (
                    next(iter(supp_pages)) if len(reps) == 1 and len(supp_pages) == 1 else None
                ),
            }
            if any(r.get("derived") is True for r in reps):
                rep_entry["derived"] = True
            replaced_out.append(rep_entry)
        entry_out: dict[str, Any] = {
            "row": row_no,
            "label": label,
            "sign": sign,
            "feeds": feeds,
            "block": block,
            "total": total,
            "plain_de": plain_de,
            "plain_en": plain_en,
            "slug_de": slug_de,
            "slug_en": slug_en,
            "amounts": amounts_out,
        }
        if any_replaced:
            entry_out["replaced"] = replaced_out
        aggregated.append(entry_out)
    return aggregated


def _figure_columns(figures: Sequence[Mapping[str, Any]]) -> tuple[ColumnKey, ...]:
    return tuple(
        (None if entry["fiscal_year"] is None else int(entry["fiscal_year"]), str(entry["role"]))
        for entry in figures
    )


def _column_role_for_row(
    kind: str,
    fiscal_year: int | None,
    plan_year: int,
    *,
    accounts: bool,
) -> str:
    if kind == "result":
        return "actual"
    if kind == "commitment":
        return "commitment"
    if kind == "carryover":
        return "carryover"
    if accounts:
        return "updated_plan"
    if fiscal_year is None or fiscal_year == plan_year:
        return "plan"
    if fiscal_year < plan_year:
        return "previous_plan"
    return "planning"


def financial_subrow_kinds(
    rows: Sequence[AmountLike],
    *,
    target_columns: Sequence[ColumnKey],
    plan_year: int,
    profile: StateProfile,
    accounts: bool = False,
) -> list[dict[str, Any]]:
    """Build ``KindFigures`` entries for statutory financial sub-rows (e.g. ``35a``–``35f``).

    Reads the sub-row triplets and metadata strictly from ``profile``
    (``financial_subrow_triplets_accounts`` or ``financial_subrow_triplets_plan``
    and ``financial_subrow_specs``). When a triplet declares ``signed=True``
    (annual accounts, where outflow sub-row ``35b`` is printed negative),
    normalises the outflow to positive magnitude matching every ``sign=-1`` row.
    """
    if not rows or not target_columns:
        return []
    subrow_specs = profile.financial_subrow_specs
    triplets = (
        profile.financial_subrow_triplets_accounts
        if accounts
        else profile.financial_subrow_triplets_plan
    )
    balance_row = (
        profile.accounts_financial.balance if accounts else profile.overall_financial.balance
    )

    by_code: dict[str, dict[ColumnKey, int]] = defaultdict(dict)
    replaced_by_code: dict[str, dict[ColumnKey, dict[str, Any]]] = defaultdict(dict)
    label_by_code: dict[str, str] = {}
    row_no_by_code: dict[str, int] = {}
    for row in sorted(rows, key=lambda r: (r.position, r.column_no)):
        code = row.item_no
        if code is None or code not in subrow_specs or row.row_no is None:
            continue
        role = _column_role_for_row(row.kind, row.fiscal_year, plan_year, accounts=accounts)
        col_key: ColumnKey = (row.fiscal_year, role)
        by_code[code][col_key] = row.amount_eur
        rep = _row_replaced_dict(row)
        if rep is not None:
            replaced_by_code[code][col_key] = rep
        label_by_code.setdefault(code, row.label)
        row_no_by_code.setdefault(code, row.row_no)

    if not by_code:
        return []

    out: list[dict[str, Any]] = []
    for in_code, out_code, bal_code, signed in triplets:
        for code, sign, negate in (
            (in_code, 1, False),
            (out_code, -1, signed),
            (bal_code, 1, False),
        ):
            col_map = by_code.get(code)
            if not col_map:
                continue
            spec = subrow_specs[code]
            amounts: list[int | None] = []
            for col_key in target_columns:
                raw_val = col_map.get(col_key)
                if raw_val is None:
                    amounts.append(None)
                else:
                    amounts.append(-raw_val if negate else raw_val)
            entry: dict[str, Any] = {
                "row": row_no_by_code[code],
                "subrow": code,
                "label": label_by_code[code],
                "sign": sign,
                "feeds": balance_row,
                "block": spec.block,
                "total": spec.is_total,
                "plain_de": spec.plain_de,
                "plain_en": spec.plain_en,
                "slug_de": spec.slug_de,
                "slug_en": spec.slug_en,
                "amounts": amounts,
            }
            rep_map = replaced_by_code.get(code)
            if rep_map:
                rep_list = [rep_map.get(col_key) for col_key in target_columns]
                if any(r is not None for r in rep_list):
                    entry["replaced"] = rep_list
            out.append(entry)
    return out


def _insert_subrows_before_balance(
    base_kinds: Sequence[dict[str, Any]],
    subrow_entries: Sequence[dict[str, Any]],
    *,
    balance_row: int,
) -> list[dict[str, Any]]:
    """Insert financial sub-rows right before the balance row (preserving form order)."""
    if not subrow_entries:
        return list(base_kinds)
    result: list[dict[str, Any]] = []
    inserted = False
    for entry in base_kinds:
        if not inserted and int(entry["row"]) >= balance_row:
            result.extend(subrow_entries)
            inserted = True
        result.append(entry)
    if not inserted:
        result.extend(subrow_entries)
    return result


def attach_kinds(
    nodes: Sequence[Mapping[str, Any]],
    amounts: Sequence[AmountLike],
    *,
    ars: str,
    plan_year: int,
    statement: Statement = "result",
    rules: Sequence[Rule] | None = None,
    leaf_units: Collection[str] | None = None,
    extra_leaves: Mapping[str, Sequence[str]] | None = None,
    extra_leaf_columns: Mapping[str, Sequence[ColumnKey]] | None = None,
    overall_levels: Collection[str] = (),
    profile: StateProfile,
) -> list[dict[str, Any]]:
    """Return a copy of a lens tree with ``kinds`` or ``financial_kinds`` attached.

    Pure function: leaves the input ``nodes`` sequence and its node mappings
    untouched. A unit node with its own table of ``statement`` carries the kinds
    of its first table. A node above units (root, area, group, unassigned, or a
    container unit without its own table) sums the kinds of the exact leaves
    below it that its figures sum. A unit without a table and without descendant
    leaves carries an empty list.

    Args:
        nodes: Lens-tree node mappings produced by ``get_lens``.
        amounts: Released amount rows (typically ``PublishedRelease.amounts``).
        ars: Municipality regional key of the release.
        plan_year: Plan year of the lens tree.
        statement: Statement to attach: ``"result"`` attaches ``kinds`` aligned
            to ``figures``; ``"financial"`` attaches ``financial_kinds`` aligned
            to ``financial``.
        rules: Optional form rules overriding ``profile.form_rules[statement]``.
        leaf_units: Optional explicit set of plan-wide leaf unit slugs for
            ``statement`` (passed through to :func:`resolve_statement_leaves`).
        extra_leaves: Optional mapping from host node id to off-tree leaf unit
            slugs attributed to that node (and its ancestors).
        extra_leaf_columns: Optional ``(fiscal_year, role)`` column keys per
            off-tree leaf unit slug referenced in ``extra_leaves``.
        overall_levels: Unit level words whose own result tables use the overall
            result form rather than the partial result form.
        profile: Statutory state budget profile.

    Returns:
        New list of node dictionaries in the same order as ``nodes``, each
        carrying a ``kinds`` (or ``financial_kinds``) entry.
    """
    valid_statement = _require_statement(statement)
    specs = form_kinds(rules, statement=valid_statement, profile=profile)
    extended_specs = (
        form_kinds(None, statement="result", extended=True, profile=profile)
        if valid_statement == "result" and rules is None
        else specs
    )
    overall_specs = (
        form_kinds(
            profile.overall_result_base_rules,
            statement="result",
            overall=True,
            profile=profile,
        )
        if valid_statement == "result" and rules is None and overall_levels
        else specs
    )
    overall_level_set = frozenset(overall_levels)
    include_commitment = valid_statement == "financial"
    figures_key = "figures" if valid_statement == "result" else "financial"
    kinds_key = "kinds" if valid_statement == "result" else "financial_kinds"

    rows_by_unit: dict[str, list[AmountLike]] = defaultdict(list)
    for row in amounts:
        if row.ars == ars and row.plan_year == plan_year and row.statement == valid_statement:
            rows_by_unit[row.unit_slug].append(row)

    first_rows_by_unit: dict[str, tuple[AmountLike, ...]] = {}
    for slug, unit_rows in rows_by_unit.items():
        first_rows = _select_first_statement_rows(unit_rows, valid_statement)
        if first_rows:
            first_rows_by_unit[slug] = first_rows

    tree = resolve_statement_leaves(
        nodes,
        first_rows_by_unit,
        leaf_units=leaf_units,
        extra_leaves=extra_leaves,
    )
    unit_node_by_slug: dict[str, Mapping[str, Any]] = {
        str(node["unit"]["slug"]): node
        for node in nodes
        if node["kind"] == "unit" and node["unit"] is not None
    }
    unit_kinds_by_slug: dict[str, list[dict[str, Any]]] = {}

    def _get_unit_kinds(slug: str, *, overall: bool = False) -> list[dict[str, Any]]:
        if not overall:
            cached = unit_kinds_by_slug.get(slug)
            if cached is not None:
                return cached
        unit_first_rows = first_rows_by_unit[slug]
        if overall:
            chosen_specs = overall_specs
        elif (
            valid_statement == "result"
            and rules is None
            and profile.is_extended_partial_result(
                {r.row_no for r in unit_first_rows if r.item_no is None and r.row_no is not None}
            )
        ):
            chosen_specs = extended_specs
        else:
            chosen_specs = specs
        computed = _unit_kinds_from_specs(
            unit_first_rows,
            chosen_specs,
            include_commitment=include_commitment,
            supplemental=(
                supplemental_financing_rows(rows_by_unit[slug], profile=profile)
                if valid_statement == "financial"
                else None
            ),
        )
        if not overall:
            unit_kinds_by_slug[slug] = computed
        return computed

    def _get_leaf_columns(slug: str) -> tuple[ColumnKey, ...]:
        if extra_leaf_columns is not None and slug in extra_leaf_columns:
            return tuple(extra_leaf_columns[slug])
        return _figure_columns(unit_node_by_slug[slug][figures_key])

    # Locate any overall financial table carrying statutory sub-rows (e.g. 35a-35f)
    # so they reach both the overall-plan node and the root node's financial_kinds.
    overall_fin_subrow_source: tuple[AmountLike, ...] = ()
    if valid_statement == "financial":
        subrow_codes = profile.financial_subrow_specs
        for _slug, unit_first in first_rows_by_unit.items():
            if any(r.item_no in subrow_codes for r in unit_first):
                overall_fin_subrow_source = unit_first
                break

    kinds_by_id: dict[str, list[dict[str, Any]]] = {}
    for node in nodes:
        node_id = str(node["id"])
        unit = node["unit"]
        is_overall_result = (
            valid_statement == "result"
            and node["kind"] == "unit"
            and unit is not None
            and unit["level"] in overall_level_set
        )
        is_overall_fin = (
            valid_statement == "financial"
            and node["kind"] == "unit"
            and unit is not None
            and unit["level"] in overall_level_set
        )
        if is_overall_result and tree.descendant_leaves[node_id]:
            leaf_slugs = tree.descendant_leaves[node_id]
            kinds_by_id[node_id] = sum_kinds(
                [_get_unit_kinds(leaf_slug) for leaf_slug in leaf_slugs],
                leaf_columns=[_get_leaf_columns(leaf_slug) for leaf_slug in leaf_slugs],
                target_columns=_figure_columns(node[figures_key]),
                profile=profile,
            )
        elif tree.has_own[node_id]:
            slug = str(node["unit"]["slug"])
            computed_kinds = _get_unit_kinds(slug, overall=is_overall_result)
            target_cols = _figure_columns(node[figures_key])
            # M4: if the node's financial figures gained leaf-summed commitment columns
            # absent from its own printed financial table, splice those commitment columns
            # into financial_kinds in exact target_cols order so lengths always align.
            if (
                valid_statement == "financial"
                and computed_kinds
                and len(computed_kinds[0]["amounts"]) < len(target_cols)
                and tree.descendant_leaves[node_id]
            ):
                own_col_by_no: dict[int, tuple[str, int | None]] = {}
                for r in first_rows_by_unit[slug]:
                    if not include_commitment and r.fiscal_year is None:
                        continue
                    own_col_by_no.setdefault(r.column_no, (r.kind, r.fiscal_year))
                own_col_keys = [
                    (fy, _column_role_for_row(kind, fy, plan_year, accounts=False))
                    for _cno, (kind, fy) in sorted(own_col_by_no.items())
                ]
                missing_comm = [
                    ck for ck in target_cols if ck[1] == "commitment" and ck not in own_col_keys
                ]
                if missing_comm:
                    leaf_slugs = tree.descendant_leaves[node_id]
                    comm_kinds = sum_kinds(
                        [_get_unit_kinds(leaf_slug) for leaf_slug in leaf_slugs],
                        leaf_columns=[_get_leaf_columns(leaf_slug) for leaf_slug in leaf_slugs],
                        target_columns=missing_comm,
                        profile=profile,
                    )
                    comm_by_row = {int(k["row"]): k for k in comm_kinds}
                    own_idx_by_key = {ck: i for i, ck in enumerate(own_col_keys)}
                    comm_idx_by_key = {ck: i for i, ck in enumerate(missing_comm)}
                    merged_kinds: list[dict[str, Any]] = []
                    for entry in computed_kinds:
                        rn = int(entry["row"])
                        c_entry = comm_by_row.get(rn)
                        new_amts: list[int | None] = []
                        new_reps: list[dict[str, Any] | None] = []
                        own_reps = entry.get("replaced")
                        c_reps = c_entry.get("replaced") if c_entry is not None else None
                        for ck in target_cols:
                            if ck in own_idx_by_key:
                                oi = own_idx_by_key[ck]
                                new_amts.append(entry["amounts"][oi])
                                new_reps.append(own_reps[oi] if own_reps is not None else None)
                            elif ck in comm_idx_by_key and c_entry is not None:
                                ci = comm_idx_by_key[ck]
                                new_amts.append(c_entry["amounts"][ci])
                                rep = c_reps[ci] if c_reps is not None else None
                                if rep is not None:
                                    rep = {**rep, "derived": True, "supplement_page": None}
                                new_reps.append(rep)
                            else:
                                new_amts.append(None)
                                new_reps.append(None)
                        merged_entry = {**entry, "amounts": new_amts}
                        if any(r is not None for r in new_reps):
                            merged_entry["replaced"] = new_reps
                        else:
                            merged_entry.pop("replaced", None)
                        merged_kinds.append(merged_entry)
                    computed_kinds = merged_kinds
            if valid_statement == "financial" and (
                is_overall_fin
                or any(
                    r.item_no in profile.financial_subrow_specs for r in first_rows_by_unit[slug]
                )
            ):
                subrows = financial_subrow_kinds(
                    first_rows_by_unit[slug],
                    target_columns=target_cols,
                    plan_year=plan_year,
                    profile=profile,
                    accounts=False,
                )
                computed_kinds = _insert_subrows_before_balance(
                    computed_kinds, subrows, balance_row=profile.overall_financial.balance
                )
            kinds_by_id[node_id] = computed_kinds
        elif tree.descendant_leaves[node_id]:
            leaf_slugs = tree.descendant_leaves[node_id]
            summed_kinds = sum_kinds(
                [_get_unit_kinds(leaf_slug) for leaf_slug in leaf_slugs],
                leaf_columns=[_get_leaf_columns(leaf_slug) for leaf_slug in leaf_slugs],
                target_columns=_figure_columns(node[figures_key]),
                profile=profile,
            )
            if valid_statement == "financial" and node_id == "root" and overall_fin_subrow_source:
                subrows = financial_subrow_kinds(
                    overall_fin_subrow_source,
                    target_columns=_figure_columns(node[figures_key]),
                    plan_year=plan_year,
                    profile=profile,
                    accounts=False,
                )
                summed_kinds = _insert_subrows_before_balance(
                    summed_kinds, subrows, balance_row=profile.overall_financial.balance
                )
            kinds_by_id[node_id] = summed_kinds
        else:
            kinds_by_id[node_id] = []

    return [{**node, kinds_key: kinds_by_id[str(node["id"])]} for node in nodes]
