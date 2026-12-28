"""Precomputed caveat answers, figure kinds, correction groups and release checks.

Single backend source of truth for:

- canonical ``figure_kind`` classification (``planned``, ``preliminary_result``,
  ``annual_accounts``, ``financial_planning``) derived strictly from source
  document kind and column role (never from the fiscal year);
- canonical short-form euro rounding rule (``short_form_bucket`` and
  ``changes_short_form``) matching ``spec/api/haushalt.openapi.yaml``;
- per-measure printed vs shown correction impacts across all result and
  financial summary measures for every lens node, unit, annual accounts
  document, and multi-year series year;
- refile cancellation (a table moved between two units changes those two units
  and their distinct ancestors, never a total holding both);
- unused-row isolation (amends on cash/closing/memo rows not used by any
  figure are answered with document and unit only, never with totals);
- explicit ``[[correction_group]]`` grouping and automatic same-delta grouping;
- named withheld tables (``HeldBackTable``) per document, unit, lens node, and
  series year, plus release-time checks persisted in
  ``published.haushalt_caveat_check``.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Any

from haushalt.account_figures import PUBLISHED_KIND as ACCOUNT_FIGURES_KIND
from haushaltsrecht import StateProfile

# Blocks and memo rows that no summary or kind figure uses (answered with document & unit only).
_UNUSED_ROW_BLOCKS: frozenset[str] = frozenset({"cash", "closing"})

CAVEATS_REFREEZE_HINT = (
    "This release predates published.haushalt_caveat_check. "
    "Re-run `just budget-release` and `just budget-freeze` before freezing or building."
)


def figure_kind_for_column(doc_kind: str, role: str) -> str:
    """Return canonical ``FigureKind`` strictly from source document kind and column role.

    Never inspects the fiscal year.

    Args:
        doc_kind: Source document kind (``annual_accounts``, ``accounts``,
            ``budget_plan``, ``supplementary_budget``, or ``plan``).
        role: Column role (``actual``, ``plan``, ``previous_plan``,
            ``updated_plan``, ``planning``, or ``commitment``).

    Returns:
        One of ``planned``, ``preliminary_result``, ``annual_accounts``,
        or ``financial_planning``.

    Raises:
        ValueError: If ``doc_kind`` or ``role`` is unsupported.
    """
    if role == "planning":
        return "financial_planning"
    if role in ("plan", "previous_plan", "updated_plan", "commitment", "carryover"):
        return "planned"
    if role == "actual":
        if doc_kind in ("annual_accounts", "accounts"):
            return "annual_accounts"
        if doc_kind in ("budget_plan", "supplementary_budget", "plan"):
            return "preliminary_result"
        msg = f"Unsupported document kind {doc_kind!r} for role 'actual'"
        raise ValueError(msg)
    msg = f"Unsupported column role {role!r} for document kind {doc_kind!r}"
    raise ValueError(msg)


def short_form_bucket(amount_eur: int | None) -> tuple[str, int] | None:
    """Map an integer euro amount to its canonical short-form display bucket.

    Matches the short-form rounding rule defined once in
    ``spec/api/haushalt.openapi.yaml`` and implemented by ``formatEuroShort``:

    - ``None`` -> ``None``
    - ``|x| < 10_000`` -> ``("exact", x)``
    - ``10_000 <= |x| < 999_500`` -> ``("thousand", sign * half_away(|x| / 1_000))``
    - ``999_500 <= |x| < 999_950_000`` -> ``("million", sign * half_away(|x| / 100_000))``
    - ``|x| >= 999_950_000`` -> ``("billion", sign * half_away(|x| / 100_000_000))``
    """
    if amount_eur is None:
        return None
    value = int(amount_eur)
    if value == 0:
        return ("exact", 0)
    sign = -1 if value < 0 else 1
    abs_val = abs(value)
    if abs_val < 10_000:
        return ("exact", value)
    if abs_val >= 1_000_000_000 or (abs_val + 50_000) // 100_000 >= 10_000:
        return ("billion", sign * ((abs_val + 50_000_000) // 100_000_000))
    if abs_val >= 1_000_000 or (abs_val + 500) // 1_000 >= 1_000:
        return ("million", sign * ((abs_val + 50_000) // 100_000))
    return ("thousand", sign * ((abs_val + 500) // 1_000))


def changes_short_form(printed_eur: int | None, shown_eur: int | None) -> bool:
    """Return True iff ``printed_eur`` and ``shown_eur`` format differently in short form."""
    return short_form_bucket(printed_eur) != short_form_bucket(shown_eur)


def is_unused_row_correction(corr: Mapping[str, Any], *, profile: StateProfile) -> bool:
    """Return True when an ``amend`` targets a row that no summary or kind figure uses."""
    if corr.get("kind") != "amend":
        return False
    block = corr.get("block")
    if isinstance(block, str) and block in _UNUSED_ROW_BLOCKS:
        return True
    if corr.get("statement") == "result":
        unit = corr.get("unit")
        is_whole = isinstance(unit, Mapping) and unit.get("is_whole_budget") is True
        row_no = corr.get("row")
        if (
            not is_whole
            and row_no == profile.partial_result.of_which_discretionary
            and corr.get("total") is not True
        ):
            return True
    return False


def column_kind_matches_role(column_kind: str | None, role: str) -> bool:
    """Return True when a correction's ``column_kind`` matches a budget column ``role``."""
    if column_kind == "result":
        return role == "actual"
    if column_kind == "plan":
        return role in ("previous_plan", "plan", "planning", "updated_plan")
    if column_kind == "commitment":
        return role == "commitment"
    return False


def correction_touches_column(corr: Mapping[str, Any], fiscal_year: int | None, role: str) -> bool:
    """Return True when a correction applies to ``(fiscal_year, role)``."""
    if corr.get("kind") in ("refile", "zero_table"):
        return True
    if role == "commitment":
        return corr.get("column_kind") == "commitment"
    return corr.get("fiscal_year") == fiscal_year and column_kind_matches_role(
        corr.get("column_kind"), role
    )


def correction_affects_total(corr: Mapping[str, Any], total: str) -> bool:
    """Return True when a result-statement correction can affect ``income``, ``expenses``, or ``result``."""
    if corr.get("statement") != "result":
        return False
    if corr.get("kind") in ("refile", "zero_table") or corr.get("row") is None:
        return True
    block = corr.get("block")
    if block == "ordinary_income":
        return total in ("income", "result")
    if block == "ordinary_expenses":
        return total in ("expenses", "result")
    return total == "result"


def _summary_row_to_measure(
    statement: str,
    row_no: int | None,
    *,
    is_overall: bool,
    is_extended_partial: bool,
    profile: StateProfile,
) -> str | None:
    """Map a summary row number to its ``CaveatMeasure`` name using ``profile``."""
    if row_no is None:
        return None
    if statement == "result":
        if is_overall:
            form = profile.overall_result
        elif is_extended_partial:
            form = profile.partial_result_27
        else:
            form = profile.partial_result
        for field_name, form_row in form.summary_fields:
            if row_no == form_row:
                return field_name
        return None
    if statement == "financial":
        fin_form = profile.overall_financial if is_overall else profile.partial_financial
        for field_name, form_row in fin_form.summary_fields:
            if row_no == form_row:
                return field_name
        return None
    return None


def _financing_item_measure(item_no: str | None, *, profile: StateProfile) -> str | None:
    """Return ``borrowing`` or ``repayment`` when ``item_no`` belongs to a financing account group."""
    if not item_no:
        return None
    cleaned = item_no.strip()
    for group_prefix, target_row in profile.financing_account_groups.items():
        if cleaned.startswith(group_prefix):
            if target_row == profile.partial_financial.borrowing:
                return "borrowing"
            if target_row == profile.partial_financial.repayment:
                return "repayment"
    return None


def _is_overall_form_level(level: str | None) -> bool:
    return level in ("Gesamthaushalt", "Jahresabschluss")


def resolve_refile_from_slug(
    corr: Mapping[str, Any],
    units_meta: Mapping[str, Mapping[str, Any]],
) -> str | None:
    """Resolve the source unit slug of a ``refile`` correction.

    Uses ``printed_unit.slug`` when present (populated from ``RefiledTable.from_unit_slug``
    since migration 0023); falls back to matching ``(level, key, name)`` across the
    plan's units for older or synthetic fixtures.
    """
    if corr.get("kind") != "refile":
        return None
    printed = corr.get("printed_unit")
    if not isinstance(printed, Mapping):
        return None
    explicit = printed.get("slug")
    if isinstance(explicit, str) and explicit:
        return explicit
    p_level = printed.get("level")
    p_key = printed.get("key")
    p_name = printed.get("name")
    matches: list[str] = []
    for slug, u in units_meta.items():
        if u.get("level") != p_level:
            continue
        u_key = u.get("key")
        if p_key is not None and u_key is not None:
            if u_key == p_key:
                matches.append(slug)
        elif u.get("name") == p_name:
            matches.append(slug)
    return matches[0] if len(matches) == 1 else None


@dataclass(frozen=True)
class _LensGraph:
    lens: str
    nodes: tuple[Mapping[str, Any], ...]
    by_id: Mapping[str, Mapping[str, Any]]
    children_by_parent: Mapping[str, tuple[Mapping[str, Any], ...]]
    unit_node_by_slug: Mapping[str, Mapping[str, Any]]
    contributing_leaves: Mapping[str, frozenset[str]]


def build_lens_graph(tree: Mapping[str, Any] | None) -> _LensGraph | None:
    if not isinstance(tree, Mapping):
        return None
    nodes_raw = tree.get("nodes") or ()
    nodes = tuple(n for n in nodes_raw if isinstance(n, Mapping))
    if not nodes:
        return None
    by_id = {str(n["id"]): n for n in nodes}
    children_map: dict[str, list[Mapping[str, Any]]] = {}
    unit_by_slug: dict[str, Mapping[str, Any]] = {}
    for n in nodes:
        parent = n.get("parent")
        if parent is not None:
            children_map.setdefault(str(parent), []).append(n)
        unit = n.get("unit")
        if n.get("kind") == "unit" and isinstance(unit, Mapping) and unit.get("slug"):
            unit_by_slug[str(unit["slug"])] = n
    children_by_parent = {k: tuple(v) for k, v in children_map.items()}
    lens = str(tree.get("lens") or "task")

    def _feeds_parent(node: Mapping[str, Any]) -> bool:
        if node.get("kind") != "unit":
            return False
        unit = node.get("unit")
        if isinstance(unit, Mapping) and unit.get("is_whole_budget") is True:
            return False
        if lens == "department":
            return len(children_by_parent.get(str(node["id"]), ())) == 0
        return True

    leaves_cache: dict[str, frozenset[str]] = {}

    def _leaves(node_id: str) -> frozenset[str]:
        if node_id in leaves_cache:
            return leaves_cache[node_id]
        node = by_id[node_id]
        if node.get("kind") == "unit":
            unit = node.get("unit")
            slug = str(unit["slug"]) if isinstance(unit, Mapping) and unit.get("slug") else None
            kids = children_by_parent.get(node_id, ())
            if kids:
                collected: set[str] = set()
                for child in kids:
                    collected.update(_leaves(str(child["id"])))
                res = frozenset(collected)
            else:
                res = frozenset({slug}) if slug and _feeds_parent(node) else frozenset()
            leaves_cache[node_id] = res
            return res
        collected = set()
        for child in children_by_parent.get(node_id, ()):
            collected.update(_leaves(str(child["id"])))
        res = frozenset(collected)
        leaves_cache[node_id] = res
        return res

    for nid in by_id:
        _leaves(nid)

    return _LensGraph(
        lens=lens,
        nodes=nodes,
        by_id=by_id,
        children_by_parent=children_by_parent,
        unit_node_by_slug=unit_by_slug,
        contributing_leaves=leaves_cache,
    )


def _node_is_descendant_of(graph: _LensGraph, node_id: str, ancestor_id: str) -> bool:
    cur: str | None = node_id
    while cur is not None:
        if cur == ancestor_id:
            return True
        node = graph.by_id.get(cur)
        if node is None:
            return False
        parent = node.get("parent")
        cur = None if parent is None else str(parent)
    return False


def scope_node_result_corrections(
    corrs: Sequence[Mapping[str, Any]],
    graph: _LensGraph | None,
    node_id: str,
    *,
    fiscal_year: int | None,
    role: str,
    units_meta: Mapping[str, Mapping[str, Any]] | None = None,
    refile_from_by_pos: Mapping[int, str | None] | None = None,
    total: str | None = None,
    include_moved_away_refile_on_unit: bool = False,
    units_with_own_result: AbstractSet[str] | None = None,
    profile: StateProfile,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Single source of truth for scoping result corrections to a lens node and column.

    Returns ``(direct_corrections, descendant_corrections, descendant_unit_slugs)``.
    """
    if role == "commitment" or fiscal_year is None:
        return [], [], []

    resolved_units: Mapping[str, Mapping[str, Any]]
    if units_meta is not None:
        resolved_units = units_meta
    elif graph is not None:
        resolved_units = {
            slug: un["unit"]
            for slug, un in graph.unit_node_by_slug.items()
            if isinstance(un.get("unit"), Mapping)
        }
    else:
        resolved_units = {}

    def _from_slug(idx: int, c: Mapping[str, Any]) -> str | None:
        if refile_from_by_pos is not None and idx in refile_from_by_pos:
            return refile_from_by_pos[idx]
        return resolve_refile_from_slug(c, resolved_units)

    matching: list[tuple[int, dict[str, Any]]] = [
        (idx, dict(c))
        for idx, c in enumerate(corrs)
        if c.get("statement") == "result"
        and not is_unused_row_correction(c, profile=profile)
        and correction_touches_column(c, fiscal_year, role)
        and (total is None or correction_affects_total(c, total))
    ]
    if not matching:
        return [], [], []

    if graph is None:
        if node_id != "root":
            return [], [], []
        return [c for _, c in matching if c.get("kind") != "refile"], [], []

    node = graph.by_id.get(node_id)
    if node is None:
        return [], [], []

    n_kind = str(node["kind"])
    u_obj = node.get("unit")
    u_slug = str(u_obj["slug"]) if isinstance(u_obj, Mapping) and u_obj.get("slug") else None
    is_root = node_id == "root"
    has_children = bool(graph.children_by_parent.get(node_id))
    contributing = (
        frozenset({u_slug})
        if n_kind == "unit" and u_slug is not None and not has_children
        else graph.contributing_leaves.get(node_id, frozenset())
    )

    direct_corrs: list[dict[str, Any]] = []
    if n_kind == "unit" and u_slug is not None:
        for idx, c in matching:
            to_slug = str((c.get("unit") or {}).get("slug") or "")
            if to_slug == u_slug or (
                include_moved_away_refile_on_unit
                and c.get("kind") == "refile"
                and _from_slug(idx, c) == u_slug
            ):
                direct_corrs.append(c)
    elif is_root:
        direct_corrs = [
            c for _, c in matching if (c.get("unit") or {}).get("is_whole_budget") is True
        ]

    # A leaf unit, or a parent unit that prints its own result table (answers.py:2816),
    # displays its own printed figures rather than a sum of children. Only a parent unit
    # explicitly known to lack an own result table aggregates children like a group/area.
    if n_kind == "unit" and (
        not has_children
        or units_with_own_result is None
        or (u_slug is not None and u_slug in units_with_own_result)
    ):
        return direct_corrs, [], []

    desc_corrs: list[dict[str, Any]] = []
    desc_slugs: list[str] = []
    seen_ds: set[str] = set()
    for idx, c in matching:
        c_unit = c.get("unit") or {}
        if c_unit.get("is_whole_budget") is True:
            continue
        c_slug = str(c_unit.get("slug") or "")
        if u_slug is not None and c_slug == u_slug:
            continue
        if c.get("kind") == "zero_table":
            # A zeroed table only affects its own unit; parent/area/root printed totals
            # already exclude the misprinted whole-budget duplicate.
            continue
        if c.get("kind") == "refile":
            if refile_cancels_in_node_tree(
                c,
                by_id=graph.by_id,
                unit_node_by_slug=graph.unit_node_by_slug,
                node_id=node_id,
            ):
                continue
            from_slug = _from_slug(idx, c)
            matched_slugs: list[str] = []
            for ref_slug in (c_slug, from_slug):
                if not ref_slug or ref_slug == u_slug:
                    continue
                ref_node = graph.unit_node_by_slug.get(ref_slug)
                if ref_node is not None and _node_is_descendant_of(
                    graph, str(ref_node["id"]), node_id
                ):
                    matched_slugs.append(ref_slug)
            if not matched_slugs:
                continue
            desc_corrs.append(c)
            for ms in matched_slugs:
                if ms not in seen_ds:
                    seen_ds.add(ms)
                    desc_slugs.append(ms)
            continue
        if c_slug not in contributing:
            continue
        desc_corrs.append(c)
        if c_slug not in seen_ds:
            seen_ds.add(c_slug)
            desc_slugs.append(c_slug)

    return direct_corrs, desc_corrs, desc_slugs


def scope_node_financial_corrections(
    corrs: Sequence[Mapping[str, Any]],
    graph: _LensGraph | None,
    node_id: str,
    *,
    fiscal_year: int | None,
    role: str,
    fin_contributing: AbstractSet[str],
    fin_has_own: bool,
    is_whole_node: bool,
    units_meta: Mapping[str, Mapping[str, Any]] | None = None,
    refile_from_by_pos: Mapping[int, str | None] | None = None,
    profile: StateProfile,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Single source of truth for scoping financial corrections to a lens node and column.

    Walks ``fin_contributing`` (the exact same financial leaf set as
    ``_attach_financial``) so off-tree financial leaves are included and financial
    totals — including ``root`` when no overall financial plan is released — still
    name the misprints of their parts.
    """
    resolved_units: Mapping[str, Mapping[str, Any]]
    if units_meta is not None:
        resolved_units = units_meta
    elif graph is not None:
        resolved_units = {
            slug: un["unit"]
            for slug, un in graph.unit_node_by_slug.items()
            if isinstance(un.get("unit"), Mapping)
        }
    else:
        resolved_units = {}

    def _from_slug(idx: int, c: Mapping[str, Any]) -> str | None:
        if refile_from_by_pos is not None and idx in refile_from_by_pos:
            return refile_from_by_pos[idx]
        return resolve_refile_from_slug(c, resolved_units)

    matching: list[tuple[int, dict[str, Any]]] = [
        (idx, dict(c))
        for idx, c in enumerate(corrs)
        if c.get("statement") == "financial"
        and not is_unused_row_correction(c, profile=profile)
        and correction_touches_column(c, fiscal_year, role)
    ]
    if not matching:
        return [], [], []

    if graph is None:
        if node_id != "root":
            return [], [], []
        return [c for _, c in matching if c.get("kind") != "refile"], [], []

    node = graph.by_id.get(node_id)
    if node is None:
        return [], [], []

    n_kind = str(node["kind"])
    u_obj = node.get("unit")
    u_slug = str(u_obj["slug"]) if isinstance(u_obj, Mapping) and u_obj.get("slug") else None
    is_root = node_id == "root"

    direct_corrs: list[dict[str, Any]] = []
    if is_root:
        direct_corrs = [
            c for _, c in matching if (c.get("unit") or {}).get("is_whole_budget") is True
        ]
    elif n_kind == "unit" and u_slug is not None:
        direct_corrs = [
            c for _, c in matching if str((c.get("unit") or {}).get("slug") or "") == u_slug
        ]

    # A unit printing its own financial table shows its own figures rather than a sum of parts.
    if n_kind == "unit" and fin_has_own and not is_whole_node:
        return direct_corrs, [], []

    desc_corrs: list[dict[str, Any]] = []
    desc_slugs: list[str] = []
    seen_ds: set[str] = set()
    for idx, c in matching:
        c_unit = c.get("unit") or {}
        if c_unit.get("is_whole_budget") is True:
            continue
        c_slug = str(c_unit.get("slug") or "")
        if u_slug is not None and c_slug == u_slug:
            continue
        if c.get("kind") == "zero_table":
            # A zeroed table only affects its own unit; parent/area/root printed totals
            # already exclude the misprinted whole-budget duplicate.
            continue
        if c.get("kind") == "refile":
            if refile_cancels_in_node_tree(
                c,
                by_id=graph.by_id,
                unit_node_by_slug=graph.unit_node_by_slug,
                node_id=node_id,
            ):
                continue
            from_slug = _from_slug(idx, c)
            matched_slugs: list[str] = []
            for ref_slug in (c_slug, from_slug):
                if not ref_slug or ref_slug == u_slug:
                    continue
                ref_node = graph.unit_node_by_slug.get(ref_slug)
                if ref_slug in fin_contributing or (
                    ref_node is not None
                    and _node_is_descendant_of(graph, str(ref_node["id"]), node_id)
                ):
                    matched_slugs.append(ref_slug)
            if not matched_slugs:
                continue
            desc_corrs.append(c)
            for ms in matched_slugs:
                if ms not in seen_ds:
                    seen_ds.add(ms)
                    desc_slugs.append(ms)
            continue
        if c_slug not in fin_contributing:
            continue
        desc_corrs.append(c)
        if c_slug not in seen_ds:
            seen_ds.add(c_slug)
            desc_slugs.append(c_slug)

    return direct_corrs, desc_corrs, desc_slugs


def refile_cancels_in_node_tree(
    corr: Mapping[str, Any],
    *,
    by_id: Mapping[str, Mapping[str, Any]],
    unit_node_by_slug: Mapping[str, Mapping[str, Any]],
    node_id: str,
) -> bool:
    """Return True when a ``refile`` moves a table between two units both strictly inside ``node_id``."""
    if corr.get("kind") != "refile":
        return False
    node = by_id.get(node_id)
    if node is None:
        return False
    units_meta = {
        slug: un["unit"]
        for slug, un in unit_node_by_slug.items()
        if isinstance(un.get("unit"), Mapping)
    }
    to_slug = str((corr.get("unit") or {}).get("slug") or "")
    from_slug = resolve_refile_from_slug(corr, units_meta)
    if not to_slug or not from_slug or to_slug == from_slug:
        return False
    to_node = unit_node_by_slug.get(to_slug)
    from_node = unit_node_by_slug.get(from_slug)
    if to_node is None or from_node is None:
        return False
    if str(to_node["id"]) == node_id or str(from_node["id"]) == node_id:
        return False
    if node_id == "root":
        return True

    def _is_under(start_id: str) -> bool:
        cur: str | None = start_id
        seen: set[str] = set()
        while cur is not None and cur not in seen:
            if cur == node_id:
                return True
            seen.add(cur)
            n = by_id.get(cur)
            if n is None:
                return False
            parent = n.get("parent")
            cur = None if parent is None else str(parent)
        return False

    return _is_under(str(to_node["id"])) and _is_under(str(from_node["id"]))


def _auto_group_english_row_label(rep: Mapping[str, Any], *, profile: StateProfile) -> str | None:
    """Build an English row description for an auto- or singleton-grouped amend."""
    row_no = rep.get("row")
    if row_no is None:
        return None
    stmt = str(rep.get("statement") or "result")
    u_obj = rep.get("unit") or {}
    is_overall = bool(u_obj.get("is_whole_budget")) or _is_overall_form_level(u_obj.get("level"))
    item_no = None if rep.get("item") is None else str(rep["item"])
    try:
        spec = profile.require_row_spec(
            stmt,
            int(row_no),
            overall=is_overall,
            extended=False,
            item=item_no,
        )
        return spec.plain_en
    except KeyError, ValueError:
        try:
            spec = profile.require_row_spec(
                stmt,
                int(row_no),
                overall=is_overall,
                extended=True,
                item=item_no,
            )
            return spec.plain_en
        except KeyError, ValueError:
            return f"Row {int(row_no)}"


def _assign_document_groups(
    corrections: Sequence[Mapping[str, Any]],
    *,
    doc_sha256: str,
    profile: StateProfile,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Group one document's corrections into ``CorrectionGroupSummary`` objects.

    Returns ``(enriched_corrections, raw_group_entries)`` where every correction
    carries a non-empty ``group_id`` and each group entry preserves deterministic
    document order.
    """
    # 1. Count auto-group candidates among ungrouped amends sharing
    #    (unit_slug, statement, part, fiscal_year, column_kind, abs_diff).
    auto_buckets: dict[tuple[str, str, int, int | None, str | None, int], list[int]] = {}
    for idx, corr in enumerate(corrections):
        if corr.get("group_id"):
            continue
        if corr.get("kind") != "amend":
            continue
        p_eur = corr.get("printed_eur")
        c_eur = corr.get("corrected_eur")
        if p_eur is None or c_eur is None:
            continue
        abs_diff = abs(int(c_eur) - int(p_eur))
        if abs_diff <= 0:
            continue
        u_slug = str((corr.get("unit") or {}).get("slug") or "")
        key = (
            u_slug,
            str(corr.get("statement") or ""),
            int(corr.get("part") or 1),
            None if corr.get("fiscal_year") is None else int(corr["fiscal_year"]),
            None if corr.get("column_kind") is None else str(corr["column_kind"]),
            abs_diff,
        )
        auto_buckets.setdefault(key, []).append(idx)

    auto_gid_by_idx: dict[int, str] = {}
    for key, indices in auto_buckets.items():
        if len(indices) >= 2:
            u_slug, stmt, part, fy, col_kind, abs_diff = key
            col_tag = f"{fy or 'none'}-{col_kind or 'none'}"
            gid = f"auto-{u_slug}-{stmt}-{part}-{col_tag}-{abs_diff}"
            for i in indices:
                auto_gid_by_idx[i] = gid

    enriched: list[dict[str, Any]] = []
    group_order: list[str] = []
    group_members: dict[str, list[dict[str, Any]]] = {}
    group_explicit: dict[str, bool] = {}

    for pos, corr in enumerate(corrections, start=1):
        entry = dict(corr)
        explicit_gid = entry.get("group_id")
        if isinstance(explicit_gid, str) and explicit_gid.strip():
            gid = explicit_gid.strip()
            is_explicit = True
        elif (pos - 1) in auto_gid_by_idx:
            gid = auto_gid_by_idx[pos - 1]
            is_explicit = False
        else:
            gid = f"single-{doc_sha256[:8]}-{pos}"
            is_explicit = False
        entry["group_id"] = gid
        enriched.append(entry)
        if gid not in group_members:
            group_order.append(gid)
            group_members[gid] = []
            group_explicit[gid] = is_explicit
        group_members[gid].append(entry)

    groups: list[dict[str, Any]] = []
    for gid in group_order:
        members = group_members[gid]
        is_explicit = group_explicit[gid]
        first = members[0]
        if is_explicit and first.get("group_title") and first.get("group_reason"):
            title_de = str(first["group_title"])
            title_en = None if first.get("group_title_en") is None else str(first["group_title_en"])
            reason_de = str(first["group_reason"])
            reason_en = (
                None if first.get("group_reason_en") is None else str(first["group_reason_en"])
            )
        else:
            # Prefer a total row as the representative entry for auto/singleton groups.
            rep = next((m for m in members if m.get("total") is True), first)
            unit_name = str((rep.get("unit") or {}).get("name") or "").strip()
            if rep.get("kind") == "refile":
                title_de = f"Zugeordnete Tabelle: {unit_name}"
                title_en = f"Refiled table: {unit_name}"
            elif rep.get("kind") == "zero_table":
                # German portal heading when a zero_table entry is not in an explicit group.
                title_de = f"Auf 0 € gesetzte Tabelle: {unit_name}"
                title_en = f"Zeroed table: {unit_name}"
            else:
                lbl = str(rep.get("label") or "").strip()
                title_de = f"{unit_name}: {lbl}" if lbl else unit_name
                row_en = _auto_group_english_row_label(rep, profile=profile)
                if row_en and unit_name:
                    title_en = f"{unit_name}: {row_en}"
                elif row_en:
                    title_en = row_en
                else:
                    title_en = f"{unit_name}: Correction" if unit_name else "Correction"
            reason_de = str(rep.get("note") or "").strip()
            raw_note_en = rep.get("note_en")
            reason_en = (
                str(raw_note_en).strip()
                if isinstance(raw_note_en, str) and raw_note_en.strip()
                else None
            )
        groups.append(
            {
                "id": gid,
                "title_de": title_de,
                "title_en": title_en,
                "reason_de": reason_de,
                "reason_en": reason_en,
                "explicit": is_explicit,
                "changes_any_total": False,
                "unused_rows_only": all(
                    is_unused_row_correction(m, profile=profile) for m in members
                ),
                "corrections": members,
            }
        )
    return enriched, groups


def _extract_unit_shown_figures(
    unit_detail: Mapping[str, Any] | None,
    node: Mapping[str, Any] | None,
    *,
    profile: StateProfile,
) -> tuple[
    dict[tuple[int | None, str], dict[str, int | None]],
    dict[tuple[int | None, str], dict[str, int | None]],
    bool,
    dict[str, int],
    set[tuple[tuple[int | None, str], str]],
    set[tuple[tuple[int | None, str], str]],
]:
    """Extract per-column shown result and financial summary measures for one unit.

    Uses the first part present per statement (``min(part)``), matching
    ``haushalt.answers._build_plan_context``.

    Returns ``(result_by_col, financial_by_col, is_extended_partial_result,
    first_part_by_statement, explicit_fin_measures, supplement_replaced_measures)``.
    """
    res_by_col: dict[tuple[int | None, str], dict[str, int | None]] = {}
    fin_by_col: dict[tuple[int | None, str], dict[str, int | None]] = {}
    first_part_by_stmt: dict[str, int] = {}
    explicit_fin_measures: set[tuple[tuple[int | None, str], str]] = set()
    supp_replaced_measures: set[tuple[tuple[int | None, str], str]] = set()
    is_extended_partial = False
    result_measures = profile.result_summary_field_names
    financial_measures = profile.financial_summary_field_names

    if isinstance(node, Mapping):
        for fig in node.get("figures") or ():
            if not isinstance(fig, Mapping):
                continue
            key = (
                None if fig.get("fiscal_year") is None else int(fig["fiscal_year"]),
                str(fig["role"]),
            )
            res_by_col[key] = {
                m: (None if fig.get(m) is None else int(fig[m])) for m in result_measures
            }
            first_part_by_stmt.setdefault("result", 1)
            rep = fig.get("replaced")
            if isinstance(rep, Mapping):
                for m in result_measures:
                    cur_v = res_by_col[key][m]
                    orig_v = None if rep.get(m) is None else int(rep[m])
                    if orig_v != cur_v:
                        supp_replaced_measures.add((key, m))
        for fin in node.get("financial") or ():
            if not isinstance(fin, Mapping):
                continue
            key = (
                None if fin.get("fiscal_year") is None else int(fin["fiscal_year"]),
                str(fin["role"]),
            )
            fin_by_col[key] = {
                m: (None if fin.get(m) is None else int(fin[m])) for m in financial_measures
            }
            first_part_by_stmt.setdefault("financial", 1)
            rep = fin.get("replaced")
            if isinstance(rep, Mapping):
                for m in financial_measures:
                    cur_v = fin_by_col[key][m]
                    orig_v = None if rep.get(m) is None else int(rep[m])
                    if orig_v != cur_v:
                        supp_replaced_measures.add((key, m))

    if isinstance(unit_detail, Mapping):
        unit_obj = unit_detail.get("unit") or {}
        is_overall = bool(unit_obj.get("is_whole_budget")) or _is_overall_form_level(
            unit_obj.get("level")
        )
        tables = [t for t in (unit_detail.get("tables") or ()) if isinstance(t, Mapping)]
        # When unit detail tables are present, they are the authoritative record of
        # which statements this unit holds; pick the first part present per statement
        # (matching `answers._build_plan_context`).
        first_part_by_stmt = {}
        for tbl in tables:
            stmt = str(tbl.get("statement") or "")
            if not stmt:
                continue
            part = int(tbl.get("part") or 1)
            prev_min = first_part_by_stmt.get(stmt)
            if prev_min is None or part < prev_min:
                first_part_by_stmt[stmt] = part
        for tbl in tables:
            stmt = str(tbl.get("statement") or "")
            part = int(tbl.get("part") or 1)
            if first_part_by_stmt.get(stmt) != part:
                continue
            lines = [ln for ln in (tbl.get("lines") or ()) if isinstance(ln, Mapping)]
            if (
                stmt == "result"
                and not is_overall
                and any(
                    ln.get("item") is None and ln.get("row") == profile.partial_result_27.last_row
                    for ln in lines
                )
            ):
                is_extended_partial = True
        # Authoritative first-part table rows override lens-node figures when present on the unit.
        for tbl in tables:
            stmt = str(tbl.get("statement") or "")
            part = int(tbl.get("part") or 1)
            if first_part_by_stmt.get(stmt) != part:
                continue
            target_map = res_by_col if stmt == "result" else fin_by_col
            cols = [c for c in (tbl.get("columns") or ()) if isinstance(c, Mapping)]
            lines = [ln for ln in (tbl.get("lines") or ()) if isinstance(ln, Mapping)]
            measures = result_measures if stmt == "result" else financial_measures
            for col_idx, col in enumerate(cols):
                role = str(col["role"])
                if stmt == "result" and role == "commitment":
                    continue
                fy = None if col.get("fiscal_year") is None else int(col["fiscal_year"])
                key = (fy, role)
                vals: dict[str, int | None] = dict.fromkeys(measures)
                for ln in lines:
                    if ln.get("item") is not None:
                        continue
                    row_no = None if ln.get("row") is None else int(ln["row"])
                    m_name = _summary_row_to_measure(
                        stmt,
                        row_no,
                        is_overall=is_overall,
                        is_extended_partial=is_extended_partial,
                        profile=profile,
                    )
                    if m_name is None:
                        continue
                    amts = ln.get("amounts") or ()
                    val_int = (
                        int(amts[col_idx])
                        if col_idx < len(amts) and amts[col_idx] is not None
                        else None
                    )
                    if val_int is not None:
                        vals[m_name] = val_int
                        if stmt == "financial":
                            explicit_fin_measures.add((key, m_name))
                    rep_list = ln.get("replaced") or ()
                    rep = rep_list[col_idx] if col_idx < len(rep_list) else None
                    if isinstance(rep, Mapping):
                        orig_v = None if rep.get("amount_eur") is None else int(rep["amount_eur"])
                        if orig_v != val_int:
                            supp_replaced_measures.add((key, m_name))
                target_map[key] = vals

    return (
        res_by_col,
        fin_by_col,
        is_extended_partial,
        first_part_by_stmt,
        explicit_fin_measures,
        supp_replaced_measures,
    )


def _held_back_summary_for_doc(doc: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(doc, Mapping):
        return {"total_count": 0, "result_count": 0, "financial_count": 0, "tables": []}
    hb_count = int(doc.get("held_back") or 0)
    raw_tables = doc.get("held_back_tables")
    tables = (
        [dict(t) for t in raw_tables if isinstance(t, Mapping)]
        if isinstance(raw_tables, Sequence)
        else []
    )
    if hb_count <= 0 and not tables:
        return {"total_count": 0, "result_count": 0, "financial_count": 0, "tables": []}
    if not tables:
        return {
            "total_count": hb_count,
            "result_count": hb_count,
            "financial_count": 0,
            "tables": [],
        }
    res_count = sum(1 for t in tables if t.get("statement") == "result")
    fin_count = sum(1 for t in tables if t.get("statement") == "financial")
    return {
        "total_count": len(tables),
        "result_count": res_count,
        "financial_count": fin_count,
        "tables": tables,
    }


def _roles_match_basis(a: str, b: str) -> bool:
    if a == "actual" or b == "actual":
        return a == "actual" and b == "actual"
    a_plan = a in ("plan", "previous_plan")
    b_plan = b in ("plan", "previous_plan")
    if a_plan or b_plan:
        return a_plan and b_plan
    return a == b


def whole_result_held_back_count(doc: Mapping[str, Any] | None) -> int:
    """Return the count of held-back result tables on ``doc`` (falling back to ``held_back``)."""
    return _held_back_summary_for_doc(doc)["result_count"]


def is_plan_column_confirmed_complete(
    budget: Mapping[str, Any], plan_year: int, fiscal_year: int, role: str
) -> bool:
    """Return True when ``plan_year``'s root totals for ``(fiscal_year, role)`` are confirmed complete."""
    plans = [p for p in (budget.get("plans") or ()) if isinstance(p, Mapping)]
    plan = next((p for p in plans if int(p["plan_year"]) == plan_year), None)
    if plan is None:
        return False
    hb = _held_back_summary_for_doc(plan.get("document"))
    if hb["result_count"] == 0:
        return True
    col_totals = next(
        (
            t
            for t in (plan.get("totals") or ())
            if isinstance(t, Mapping)
            and t.get("fiscal_year") == fiscal_year
            and t.get("role") == role
        ),
        None,
    )
    if col_totals is None or col_totals.get("expenses") is None:
        return False
    for other in plans:
        if int(other["plan_year"]) == plan_year:
            continue
        if _held_back_summary_for_doc(other.get("document"))["result_count"] > 0:
            continue
        for t in other.get("totals") or ():
            if (
                isinstance(t, Mapping)
                and t.get("fiscal_year") == fiscal_year
                and _roles_match_basis(str(t.get("role") or ""), role)
                and t.get("income") == col_totals.get("income")
                and t.get("expenses") == col_totals.get("expenses")
                and t.get("result") == col_totals.get("result")
            ):
                return True
    if role == "actual":
        fy = next(
            (y for y in (budget.get("years") or ()) if int(y["fiscal_year"]) == fiscal_year),
            None,
        )
        acc = (fy.get("accounts") or {}).get("totals") if isinstance(fy, Mapping) else None
        if (
            isinstance(acc, Mapping)
            and acc.get("income") == col_totals.get("income")
            and acc.get("expenses") == col_totals.get("expenses")
            and acc.get("result") == col_totals.get("result")
        ):
            return True
    return False


def _held_back_unit_belongs_under_node(
    slug: str,
    graph: _LensGraph,
    node_id: str,
    *,
    unit_details_by_slug: Mapping[str, Mapping[str, Any] | None] | None = None,
    units_by_slug: Mapping[str, Any] | None = None,
) -> bool:
    """Return True when held-back unit ``slug`` sits under ``node_id`` in ``graph``.

    Handles both units present in ``graph.unit_node_by_slug`` and withheld-only units
    omitted from the lens tree because they carry no released figures (Review 1 M3).
    """
    unit_node = graph.unit_node_by_slug.get(slug)
    if unit_node is not None:
        return _node_is_descendant_of(graph, str(unit_node["id"]), node_id)

    u_detail = unit_details_by_slug.get(slug) if unit_details_by_slug else None
    u_meta = units_by_slug.get(slug) if units_by_slug else None

    if graph.lens == "department":
        if isinstance(u_detail, Mapping):
            trails = u_detail.get("trails")
            dept_trail = trails.get("department") if isinstance(trails, Mapping) else None
            if isinstance(dept_trail, Sequence):
                return any(
                    isinstance(step, Mapping) and str(step.get("id")) == node_id
                    for step in dept_trail
                )
        if units_by_slug and u_meta is not None:
            cur: str | None = slug
            seen: set[str] = set()
            while cur is not None and cur not in seen:
                if cur == node_id:
                    return True
                seen.add(cur)
                obj = units_by_slug.get(cur)
                if obj is None:
                    break
                cur = (
                    obj.get("parent_slug")
                    if isinstance(obj, Mapping)
                    else getattr(obj, "parent_slug", None)
                )
        return False

    # Task lens: match withheld-only units against area/group framework code prefixes (or unassigned).
    u_code: str | None = None
    has_children = False
    if isinstance(u_detail, Mapping):
        u_obj = u_detail.get("unit")
        if isinstance(u_obj, Mapping) and u_obj.get("code"):
            u_code = str(u_obj["code"])
        has_children = bool(u_detail.get("children"))
    elif u_meta is not None:
        raw_code = (
            u_meta.get("code") if isinstance(u_meta, Mapping) else getattr(u_meta, "code", None)
        )
        if raw_code:
            u_code = str(raw_code)
        if units_by_slug:
            has_children = any(
                (
                    v.get("parent_slug")
                    if isinstance(v, Mapping)
                    else getattr(v, "parent_slug", None)
                )
                == slug
                for v in units_by_slug.values()
            )

    target = graph.by_id.get(node_id)
    if target is None:
        return False
    t_kind = str(target.get("kind") or "")
    t_code = target.get("code")
    if t_kind in ("area", "group") and t_code and u_code:
        tc = str(t_code).strip().rstrip(".")
        uc = u_code.strip().rstrip(".")
        return uc == tc or uc.startswith(f"{tc}.")
    return node_id == "unassigned" and not u_code and not has_children


def node_held_back_tables(
    doc: Mapping[str, Any] | None,
    graph: _LensGraph | None,
    node_id: str,
    *,
    budget: Mapping[str, Any],
    plan_year: int,
    fiscal_year: int,
    role: str,
    unit_details_by_slug: Mapping[str, Mapping[str, Any] | None] | None = None,
    units_by_slug: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Single source of truth for withheld tables affecting ``node_id`` in ``(fiscal_year, role)``."""
    hb = _held_back_summary_for_doc(doc)
    all_res = [t for t in hb["tables"] if t.get("statement") == "result"]
    all_fin = [t for t in hb["tables"] if t.get("statement") == "financial"]
    if node_id == "root":
        has_res_hb = hb["result_count"] > 0
        confirmed = has_res_hb and is_plan_column_confirmed_complete(
            budget, plan_year, fiscal_year, role
        )
        return {
            "result_count": 0 if confirmed else hb["result_count"],
            "result_tables": [] if confirmed else all_res,
            "financial_tables": all_fin,
            "result_confirmed_complete": confirmed,
        }
    if graph is None:
        return {
            "result_count": 0,
            "result_tables": [],
            "financial_tables": [],
            "result_confirmed_complete": False,
        }
    matched_res = [
        tbl
        for tbl in all_res
        if _held_back_unit_belongs_under_node(
            str((tbl.get("unit") or {}).get("slug") or ""),
            graph,
            node_id,
            unit_details_by_slug=unit_details_by_slug,
            units_by_slug=units_by_slug,
        )
    ]
    matched_fin = [
        tbl
        for tbl in all_fin
        if _held_back_unit_belongs_under_node(
            str((tbl.get("unit") or {}).get("slug") or ""),
            graph,
            node_id,
            unit_details_by_slug=unit_details_by_slug,
            units_by_slug=units_by_slug,
        )
    ]
    # Legacy fixture fallback when doc has held_back > 0 but omits held_back_tables altogether.
    legacy_res_count = (
        hb["result_count"] if not hb["tables"] and hb["result_count"] > 0 else len(matched_res)
    )
    return {
        "result_count": legacy_res_count,
        "result_tables": matched_res,
        "financial_tables": matched_fin,
        "result_confirmed_complete": False,
    }


def _compute_measure_impact(
    measure: str,
    *,
    printed_eur: int | None,
    shown_eur: int | None,
    group_ids: Sequence[str],
    sum_of_printed_parts_eur: int | None = None,
) -> dict[str, Any] | None:
    baseline = sum_of_printed_parts_eur if sum_of_printed_parts_eur is not None else printed_eur
    if baseline == shown_eur:
        return None
    diff_eur = (shown_eur or 0) - (baseline or 0)
    if diff_eur == 0:
        return None
    unique_gids: list[str] = []
    seen: set[str] = set()
    for gid in group_ids:
        if gid not in seen:
            seen.add(gid)
            unique_gids.append(gid)
    return {
        "measure": measure,
        "printed_eur": printed_eur,
        "sum_of_printed_parts_eur": sum_of_printed_parts_eur,
        "shown_eur": shown_eur,
        "diff_eur": diff_eur,
        "changes_short_form": changes_short_form(baseline, shown_eur),
        "group_ids": unique_gids,
    }


def _build_plan_caveats(
    *,
    plan_year: int,
    plan_payload: Mapping[str, Any],
    budget: Mapping[str, Any],
    task_tree: Mapping[str, Any] | None,
    dept_tree: Mapping[str, Any] | None,
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
    prebuilt_financial_leaves: Collection[str] | None = None,
    prebuilt_own_financial_slugs: Collection[str] | None = None,
    prebuilt_unit_parent_by_slug: Mapping[str, str | None] | None = None,
    profile: StateProfile,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build ``(caveat_plan, caveat_doc, caveat_check_dict)`` for one released budget plan."""
    result_measures = profile.result_summary_field_names
    financial_measures = profile.financial_summary_field_names
    all_measures = profile.all_summary_field_names
    doc = plan_payload.get("document") or {}
    doc_sha = str(doc.get("sha256") or "")
    raw_corrs = [c for c in (doc.get("corrections") or ()) if isinstance(c, Mapping)]
    enriched_corrs, groups = _assign_document_groups(raw_corrs, doc_sha256=doc_sha, profile=profile)
    group_by_id = {g["id"]: g for g in groups}

    task_graph = build_lens_graph(task_tree)
    dept_graph = build_lens_graph(dept_tree)
    graphs: dict[str, _LensGraph] = {}
    if task_graph is not None:
        graphs["task"] = task_graph
    if dept_graph is not None:
        graphs["department"] = dept_graph

    # Collect every known unit slug & metadata across both lenses, corrections, and held-back tables.
    units_meta: dict[str, dict[str, Any]] = {}
    unit_nodes: dict[str, Mapping[str, Any]] = {}
    for g in graphs.values():
        for slug, node in g.unit_node_by_slug.items():
            u = node.get("unit")
            if isinstance(u, Mapping):
                units_meta[slug] = dict(u)
            unit_nodes.setdefault(slug, node)
    for c in enriched_corrs:
        u = c.get("unit")
        if isinstance(u, Mapping) and u.get("slug"):
            slug = str(u["slug"])
            units_meta.setdefault(slug, dict(u))
    hb_summary = _held_back_summary_for_doc(doc)
    for ht in hb_summary["tables"]:
        u = ht.get("unit")
        if isinstance(u, Mapping) and u.get("slug"):
            slug = str(u["slug"])
            units_meta.setdefault(slug, dict(u))

    # Resolve refile source slugs once.
    refile_from_by_pos: dict[int, str | None] = {}
    for idx, c in enumerate(enriched_corrs):
        if c.get("kind") == "refile":
            refile_from_by_pos[idx] = resolve_refile_from_slug(c, units_meta)

    # Load unit details for units touched by corrections/refiles/held-back, whole-budget units,
    # and non-leaf parent units (H1: need to know whether a parent unit has an own table per statement).
    touched_unit_slugs: set[str] = set()
    for idx, c in enumerate(enriched_corrs):
        to_slug = str((c.get("unit") or {}).get("slug") or "")
        if to_slug:
            touched_unit_slugs.add(to_slug)
        from_slug = refile_from_by_pos.get(idx)
        if from_slug:
            touched_unit_slugs.add(from_slug)
    for ht in hb_summary["tables"]:
        u_slug = str((ht.get("unit") or {}).get("slug") or "")
        if u_slug:
            touched_unit_slugs.add(u_slug)

    overall_slugs = {
        slug
        for slug, meta in units_meta.items()
        if meta.get("is_whole_budget") is True or _is_overall_form_level(meta.get("level"))
    }
    parent_unit_slugs: set[str] = set()
    for g in graphs.values():
        for node in g.nodes:
            if node.get("kind") != "unit":
                continue
            nid = str(node["id"])
            if g.children_by_parent.get(nid):
                u_obj = node.get("unit")
                if isinstance(u_obj, Mapping) and u_obj.get("slug"):
                    parent_unit_slugs.add(str(u_obj["slug"]))

    loaded_unit_slugs = touched_unit_slugs | overall_slugs | parent_unit_slugs
    unit_details: dict[str, Mapping[str, Any] | None] = {}
    for slug in sorted(loaded_unit_slugs):
        unit_details[slug] = load_unit(plan_year, slug)

    # Extract shown figures and table layout per loaded unit.
    unit_res_shown: dict[str, dict[tuple[int | None, str], dict[str, int | None]]] = {}
    unit_fin_shown: dict[str, dict[tuple[int | None, str], dict[str, int | None]]] = {}
    unit_ext_partial: dict[str, bool] = {}
    unit_existing_stmts: dict[str, set[str]] = {}
    unit_first_part: dict[str, dict[str, int]] = {}
    unit_explicit_fin_measures: dict[str, set[tuple[tuple[int | None, str], str]]] = {}
    unit_supp_replaced: dict[str, set[tuple[tuple[int | None, str], str]]] = {}
    for slug in sorted(loaded_unit_slugs):
        r_map, f_map, ext_p, first_parts, exp_fin, supp_rep = _extract_unit_shown_figures(
            unit_details.get(slug), unit_nodes.get(slug), profile=profile
        )
        unit_res_shown[slug] = r_map
        unit_fin_shown[slug] = f_map
        unit_ext_partial[slug] = ext_p
        unit_first_part[slug] = first_parts
        unit_existing_stmts[slug] = set(first_parts)
        unit_explicit_fin_measures[slug] = exp_fin
        unit_supp_replaced[slug] = supp_rep

    # Track whole-budget measures replaced by a supplementary budget (Review 1 H2).
    root_supp_replaced: set[tuple[tuple[int | None, str], str]] = set()
    for tot in plan_payload.get("totals") or ():
        if not isinstance(tot, Mapping):
            continue
        rep = tot.get("replaced")
        if not isinstance(rep, Mapping):
            continue
        col_k = (
            None if tot.get("fiscal_year") is None else int(tot["fiscal_year"]),
            str(tot["role"]),
        )
        for m in result_measures:
            cur_v = None if tot.get(m) is None else int(tot[m])
            orig_v = None if rep.get(m) is None else int(rep[m])
            if orig_v != cur_v:
                root_supp_replaced.add((col_k, m))
    for g in graphs.values():
        root_node = g.by_id.get("root")
        if not isinstance(root_node, Mapping):
            continue
        for fig_key, m_list in (("figures", result_measures), ("financial", financial_measures)):
            for entry in root_node.get(fig_key) or ():
                if not isinstance(entry, Mapping):
                    continue
                rep = entry.get("replaced")
                if not isinstance(rep, Mapping):
                    continue
                col_k = (
                    None if entry.get("fiscal_year") is None else int(entry["fiscal_year"]),
                    str(entry["role"]),
                )
                for m in m_list:
                    cur_v = None if entry.get(m) is None else int(entry[m])
                    orig_v = None if rep.get(m) is None else int(rep[m])
                    if orig_v != cur_v:
                        root_supp_replaced.add((col_k, m))

    # Columns of the plan (result columns + any financial-only commitment column).
    plan_columns_raw: list[tuple[int | None, str]] = []
    seen_cols: set[tuple[int | None, str]] = set()
    for col in plan_payload.get("columns") or ():
        if not isinstance(col, Mapping):
            continue
        key = (
            None if col.get("fiscal_year") is None else int(col["fiscal_year"]),
            str(col["role"]),
        )
        if key not in seen_cols:
            seen_cols.add(key)
            plan_columns_raw.append(key)
    for c in enriched_corrs:
        if c.get("column_kind") == "commitment":
            key = (None, "commitment")
            if key not in seen_cols:
                seen_cols.add(key)
                plan_columns_raw.append(key)

    caveat_columns = [
        {
            "fiscal_year": fy,
            "role": role,
            "figure_kind": figure_kind_for_column("budget_plan", role),
        }
        for fy, role in plan_columns_raw
    ]

    # What the corrections change in a set of units S, per column and measure:
    #   amend_delta(u) = corrected - printed, over the summary-row amends of u's part-1 table
    #   a part-1 refile moves v_shown = v_printed + amend_delta(to) from `from_slug` to `to_slug`
    #   delta(S) = sum of amend_delta(u) for u in S
    #            + v_printed of each refile into S from outside
    #            - v_printed of each refile out of S
    # A refile inside S cancels and leaves only the amend of the moved table.
    amend_delta: dict[tuple[str, tuple[int | None, str], str], int] = {}
    amend_exact_printed: dict[tuple[str, tuple[int | None, str], str], int | None] = {}
    amend_exact_corrected: dict[tuple[str, tuple[int | None, str], str], int | None] = {}
    amend_exact_count: dict[tuple[str, tuple[int | None, str], str], int] = {}
    amend_groups: dict[tuple[str, tuple[int | None, str], str], list[str]] = {}
    # Also track which amend corrections directly hit a summary measure row (for total_changing_corrections).
    summary_amend_corrs: dict[tuple[str, tuple[int | None, str], str], list[dict[str, Any]]] = {}

    for c in enriched_corrs:
        if c.get("kind") != "amend" or is_unused_row_correction(c, profile=profile):
            continue
        u_obj = c.get("unit") or {}
        u_slug = str(u_obj.get("slug") or "")
        if not u_slug:
            continue
        stmt = str(c.get("statement") or "")
        part = int(c.get("part") or 1)
        expected_part = unit_first_part.get(u_slug, {}).get(stmt, 1)
        if part != expected_part:
            continue
        is_overall = bool(u_obj.get("is_whole_budget")) or _is_overall_form_level(
            u_obj.get("level")
        )
        row_no = None if c.get("row") is None else int(c["row"])
        item_no = None if c.get("item") is None else str(c["item"])
        if item_no is None:
            measure = _summary_row_to_measure(
                stmt,
                row_no,
                is_overall=is_overall,
                is_extended_partial=unit_ext_partial.get(u_slug, False),
                profile=profile,
            )
        elif stmt == "financial" and row_no == profile.partial_financial.balance:
            # Review 1 M1: account-line amends only feed borrowing/repayment when part 1 omits
            # the explicit financing row (mirroring haushalt.kinds.supplemental_financing_rows).
            measure = _financing_item_measure(item_no, profile=profile)
        else:
            measure = None
        if measure is None:
            continue
        p_eur = c.get("printed_eur")
        c_eur = c.get("corrected_eur")
        if p_eur == c_eur:
            continue
        delta = (0 if c_eur is None else int(c_eur)) - (0 if p_eur is None else int(p_eur))
        for col in plan_columns_raw:
            if not correction_touches_column(c, col[0], col[1]):
                continue
            # Review 1 M1: if part 1 prints an explicit financing row for this column, never add item delta.
            if item_no is not None and (col, measure) in unit_explicit_fin_measures.get(
                u_slug, set()
            ):
                continue
            # Review 1 H2: if a supplement replaced this figure in force, the base misprint is superseded.
            if (col, measure) in unit_supp_replaced.get(u_slug, set()):
                continue
            if is_overall and (col, measure) in root_supp_replaced:
                continue
            k = (u_slug, col, measure)
            amend_delta[k] = amend_delta.get(k, 0) + delta
            if item_no is None:
                amend_exact_printed[k] = None if p_eur is None else int(p_eur)
                amend_exact_corrected[k] = None if c_eur is None else int(c_eur)
                amend_exact_count[k] = amend_exact_count.get(k, 0) + 1
            amend_groups.setdefault(k, []).append(str(c["group_id"]))
            summary_amend_corrs.setdefault(k, []).append(c)

    # Collect first-part refiles and zero_table corrections.
    part1_refiles: list[tuple[dict[str, Any], str, str | None, str]] = []
    part1_zero_tables: dict[tuple[str, str], dict[str, Any]] = {}
    for idx, c in enumerate(enriched_corrs):
        if c.get("kind") == "zero_table":
            z_slug = str((c.get("unit") or {}).get("slug") or "")
            z_stmt = str(c.get("statement") or "")
            expected_part = unit_first_part.get(z_slug, {}).get(z_stmt, 1)
            if z_slug and int(c.get("part") or 1) == expected_part:
                part1_zero_tables[(z_slug, z_stmt)] = c
            continue
        if c.get("kind") != "refile":
            continue
        to_slug = str((c.get("unit") or {}).get("slug") or "")
        from_slug = refile_from_by_pos.get(idx)
        stmt = str(c.get("statement") or "")
        expected_part = unit_first_part.get(to_slug, {}).get(stmt, 1)
        if int(c.get("part") or 1) != expected_part:
            continue
        if to_slug:
            part1_refiles.append((c, to_slug, from_slug, stmt))

    def _unit_shown_val(u_slug: str, col: tuple[int | None, str], measure: str) -> int | None:
        if measure in result_measures:
            return unit_res_shown.get(u_slug, {}).get(col, {}).get(measure)
        return unit_fin_shown.get(u_slug, {}).get(col, {}).get(measure)

    def _refile_printed_val(to_slug: str, col: tuple[int | None, str], measure: str) -> int | None:
        if (col, measure) in unit_supp_replaced.get(to_slug, set()):
            return None
        k = (to_slug, col, measure)
        if amend_exact_count.get(k, 0) == 1:
            return amend_exact_printed[k]
        v_shown = _unit_shown_val(to_slug, col, measure)
        if v_shown is None:
            return None
        return v_shown - amend_delta.get(k, 0)

    def _part_delta_and_groups(
        unit_slugs: frozenset[str],
        col: tuple[int | None, str],
        measure: str,
        *,
        is_root: bool,
        graph: _LensGraph | None,
        node_id: str | None,
    ) -> tuple[int, list[str], list[dict[str, Any]]]:
        """Compute delta, group_ids, and corrections summed over contributing leaves and boundary refiles."""
        stmt = "result" if measure in result_measures else "financial"
        delta = 0
        gids: list[str] = []
        local_corrs: list[dict[str, Any]] = []
        for u_slug in sorted(unit_slugs):
            k = (u_slug, col, measure)
            if k in amend_delta:
                delta += amend_delta[k]
                gids.extend(amend_groups.get(k, ()))
                local_corrs.extend(summary_amend_corrs.get(k, ()))
        for ref_c, to_slug, from_slug, ref_stmt in part1_refiles:
            if ref_stmt != stmt:
                continue
            if (
                graph is not None
                and node_id is not None
                and refile_cancels_in_node_tree(
                    ref_c,
                    by_id=graph.by_id,
                    unit_node_by_slug=graph.unit_node_by_slug,
                    node_id=node_id,
                )
            ):
                continue
            if graph is not None and node_id is not None:
                to_node = graph.unit_node_by_slug.get(to_slug)
                from_node = (
                    graph.unit_node_by_slug.get(from_slug) if from_slug is not None else None
                )
                to_in = (to_slug in unit_slugs) or (
                    to_node is not None
                    and _node_is_descendant_of(graph, str(to_node["id"]), node_id)
                )
                from_in = (from_slug is not None and from_slug in unit_slugs) or (
                    from_node is not None
                    and _node_is_descendant_of(graph, str(from_node["id"]), node_id)
                )
            else:
                to_in = to_slug in unit_slugs
                from_in = from_slug is not None and from_slug in unit_slugs
            if to_in and from_in:
                continue
            if is_root and to_in and from_slug is not None and from_slug in units_meta:
                continue
            v_pr = _refile_printed_val(to_slug, col, measure)
            if v_pr is None:
                continue
            if to_in and not from_in:
                delta += v_pr
                gids.append(str(ref_c["group_id"]))
                local_corrs.append(ref_c)
            elif from_in and not to_in:
                delta -= v_pr
                gids.append(str(ref_c["group_id"]))
                local_corrs.append(ref_c)
        return delta, gids, local_corrs

    def _compute_own_unit_measure_impact(
        u_slug: str,
        col: tuple[int | None, str],
        measure: str,
        shown_val: int | None,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """Compute impact for a single unit whose own table (or sole refiled table) defines ``measure``."""
        stmt = "result" if measure in result_measures else "financial"
        k = (u_slug, col, measure)
        gids: list[str] = []
        local_corrs: list[dict[str, Any]] = []

        # 0. Check proven zero_table replacing this unit's entire table with 0 EUR.
        zero_corr = part1_zero_tables.get((u_slug, stmt))
        if zero_corr is not None:
            printed_val: int | None = None
            raw_totals = zero_corr.get("printed_totals")
            if isinstance(raw_totals, Sequence):
                for pt in raw_totals:
                    if not isinstance(pt, Mapping):
                        continue
                    pt_kind = pt.get("kind")
                    pt_fy = pt.get("fiscal_year")
                    if col[1] == "commitment":
                        if pt_kind != "commitment":
                            continue
                    elif pt_fy != col[0] or not column_kind_matches_role(
                        None if pt_kind is None else str(pt_kind), col[1]
                    ):
                        continue
                    raw_m = pt.get(f"{measure}_eur")
                    if isinstance(raw_m, int) and not isinstance(raw_m, bool):
                        printed_val = raw_m
                    break
            impact = _compute_measure_impact(
                measure,
                printed_eur=printed_val,
                sum_of_printed_parts_eur=None,
                shown_eur=shown_val,
                group_ids=[str(zero_corr["group_id"])],
            )
            return impact, [zero_corr]

        # 1. Check refiles moving a part-1 table INTO this unit.
        moved_in = [
            ref_c
            for ref_c, to_slug, _from_slug, ref_stmt in part1_refiles
            if ref_stmt == stmt and to_slug == u_slug
        ]
        if moved_in:
            gids.extend(str(rc["group_id"]) for rc in moved_in)
            local_corrs.extend(moved_in)
            if k in amend_groups:
                gids.extend(amend_groups[k])
                local_corrs.extend(summary_amend_corrs.get(k, ()))
            impact = _compute_measure_impact(
                measure,
                printed_eur=None,
                sum_of_printed_parts_eur=None,
                shown_eur=shown_val,
                group_ids=gids,
            )
            return impact, local_corrs

        # 2. Check refiles moving part-1 table(s) AWAY from this unit.
        moved_out_vals: list[int] = []
        moved_out_corrs: list[dict[str, Any]] = []
        for ref_c, to_slug, from_slug, ref_stmt in part1_refiles:
            if ref_stmt != stmt or from_slug != u_slug or to_slug == u_slug:
                continue
            v_pr = _refile_printed_val(to_slug, col, measure)
            if v_pr is None:
                continue
            moved_out_vals.append(v_pr)
            moved_out_corrs.append(ref_c)
        if moved_out_vals:
            gids.extend(str(rc["group_id"]) for rc in moved_out_corrs)
            local_corrs.extend(moved_out_corrs)
            if k in amend_groups:
                gids.extend(amend_groups[k])
                local_corrs.extend(summary_amend_corrs.get(k, ()))
            has_own_stmt = stmt in unit_existing_stmts.get(u_slug, set())
            if not has_own_stmt and shown_val is None:
                if len(moved_out_vals) == 1:
                    impact = _compute_measure_impact(
                        measure,
                        printed_eur=moved_out_vals[0],
                        sum_of_printed_parts_eur=None,
                        shown_eur=None,
                        group_ids=gids,
                    )
                else:
                    impact = _compute_measure_impact(
                        measure,
                        printed_eur=None,
                        sum_of_printed_parts_eur=sum(moved_out_vals),
                        shown_eur=None,
                        group_ids=gids,
                    )
                return impact, local_corrs
            # Unit kept its own table AND misplaced page(s) repeated its heading: no single cell prints the sum.
            if amend_exact_count.get(k, 0) == 1:
                own_printed = amend_exact_printed[k]
            elif shown_val is not None:
                own_printed = shown_val - amend_delta.get(k, 0)
            else:
                own_printed = None
            sum_parts = (own_printed or 0) + sum(moved_out_vals)
            impact = _compute_measure_impact(
                measure,
                printed_eur=None,
                sum_of_printed_parts_eur=sum_parts,
                shown_eur=shown_val,
                group_ids=gids,
            )
            return impact, local_corrs

        # 3. Direct summary-row amend on this unit's own part-1 table.
        if k in amend_delta:
            gids.extend(amend_groups.get(k, ()))
            local_corrs.extend(summary_amend_corrs.get(k, ()))
            eff_shown = shown_val
            if eff_shown is None and amend_exact_count.get(k, 0) == 1:
                eff_shown = amend_exact_corrected[k]
            if amend_exact_count.get(k, 0) == 1 and len(summary_amend_corrs.get(k, ())) == 1:
                impact = _compute_measure_impact(
                    measure,
                    printed_eur=amend_exact_printed[k],
                    sum_of_printed_parts_eur=None,
                    shown_eur=eff_shown,
                    group_ids=gids,
                )
            else:
                sum_parts = None if eff_shown is None else eff_shown - amend_delta[k]
                impact = _compute_measure_impact(
                    measure,
                    printed_eur=None,
                    sum_of_printed_parts_eur=sum_parts,
                    shown_eur=eff_shown,
                    group_ids=gids,
                )
            return impact, local_corrs

        return None, []

    def _compute_whole_budget_measure_impact(
        col: tuple[int | None, str],
        measure: str,
        shown_val: int | None,
        *,
        contributing: frozenset[str],
        graph: _LensGraph | None,
        node_id: str | None,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """Compute C1-compliant impact for the whole budget (``root`` or overall-plan unit node)."""
        stmt = "result" if measure in result_measures else "financial"

        # 1. Own correction on an overall-budget unit (e.g. Gesamtergebnisplan or Gesamtfinanzplan row amend).
        if (col, measure) in root_supp_replaced:
            return None, []
        for ov_slug in sorted(overall_slugs):
            k = (ov_slug, col, measure)
            if k not in amend_delta:
                continue
            gids = list(amend_groups.get(k, ()))
            local_corrs = list(summary_amend_corrs.get(k, ()))
            eff_shown = shown_val
            if eff_shown is None and amend_exact_count.get(k, 0) == 1:
                eff_shown = amend_exact_corrected[k]
            if amend_exact_count.get(k, 0) == 1 and len(local_corrs) == 1:
                impact = _compute_measure_impact(
                    measure,
                    printed_eur=amend_exact_printed[k],
                    sum_of_printed_parts_eur=None,
                    shown_eur=eff_shown,
                    group_ids=gids,
                )
            else:
                sum_parts = None if eff_shown is None else eff_shown - amend_delta[k]
                impact = _compute_measure_impact(
                    measure,
                    printed_eur=None,
                    sum_of_printed_parts_eur=sum_parts,
                    shown_eur=eff_shown,
                    group_ids=gids,
                )
            return impact, local_corrs

        # 2. Released overall table for `stmt` with no own amend on (col, measure):
        #    compare its own printed cell against `shown_val`. Equal -> no measure!
        for ov_slug in sorted(overall_slugs):
            if stmt in unit_existing_stmts.get(ov_slug, set()):
                own_printed = _unit_shown_val(ov_slug, col, measure)
                if own_printed is None or shown_val is None or own_printed == shown_val:
                    return None, []
                part_delta, part_gids, part_corrs = _part_delta_and_groups(
                    contributing,
                    col,
                    measure,
                    is_root=True,
                    graph=graph,
                    node_id=node_id,
                )
                if part_delta == 0 or not part_gids:
                    return None, []
                impact = _compute_measure_impact(
                    measure,
                    printed_eur=own_printed,
                    sum_of_printed_parts_eur=None,
                    shown_eur=shown_val,
                    group_ids=part_gids,
                )
                return impact, part_corrs

        # 3. Overall table for `stmt` is NOT in the release (e.g. overall financial plan):
        #    never invent a whole-budget printed cell from partial plans.
        if stmt == "financial" or overall_slugs:
            return None, []

        # 4. Synthetic plan with no overall unit at all: root is purely a sum of children.
        part_delta, part_gids, part_corrs = _part_delta_and_groups(
            contributing,
            col,
            measure,
            is_root=True,
            graph=graph,
            node_id=node_id,
        )
        if part_delta == 0 or not part_gids:
            return None, []
        sum_parts = None if shown_val is None else shown_val - part_delta
        impact = _compute_measure_impact(
            measure,
            printed_eur=None,
            sum_of_printed_parts_eur=sum_parts,
            shown_eur=shown_val,
            group_ids=part_gids,
        )
        return impact, part_corrs

    def _compute_node_impacts(
        *,
        col: tuple[int | None, str],
        shown_by_measure: Mapping[str, int | None],
        is_whole: bool,
        unit_slug: str | None,
        has_children: bool,
        contributing: frozenset[str],
        financial_contributing: frozenset[str] | None = None,
        fin_has_own: bool | None = None,
        graph: _LensGraph | None,
        node_id: str | None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Compute ``(measures_list, total_changing_corrs)`` for a unit or lens node in one column."""
        impacts: list[dict[str, Any]] = []
        changing_corrs: list[dict[str, Any]] = []
        seen_corr_ids: set[int] = set()
        eff_fin_contributing = (
            contributing if financial_contributing is None else financial_contributing
        )

        def _add_corr(c_obj: dict[str, Any]) -> None:
            oid = id(c_obj)
            if oid not in seen_corr_ids:
                seen_corr_ids.add(oid)
                changing_corrs.append(c_obj)

        for measure in all_measures:
            if col[1] == "commitment" and measure in result_measures:
                continue
            stmt = "result" if measure in result_measures else "financial"
            stmt_contributing = contributing if stmt == "result" else eff_fin_contributing
            shown_val = shown_by_measure.get(measure)
            impact: dict[str, Any] | None = None
            local_corrs: list[dict[str, Any]] = []

            if is_whole:
                impact, local_corrs = _compute_whole_budget_measure_impact(
                    col,
                    measure,
                    shown_val,
                    contributing=stmt_contributing,
                    graph=graph,
                    node_id=node_id,
                )
            elif stmt == "financial" and unit_slug is not None and fin_has_own is not None:
                if fin_has_own or not eff_fin_contributing:
                    impact, local_corrs = _compute_own_unit_measure_impact(
                        unit_slug, col, measure, shown_val
                    )
                else:
                    delta, gids, local_corrs = _part_delta_and_groups(
                        eff_fin_contributing,
                        col,
                        measure,
                        is_root=False,
                        graph=graph,
                        node_id=node_id,
                    )
                    if delta != 0 and gids:
                        sum_parts = None if shown_val is None else shown_val - delta
                        impact = _compute_measure_impact(
                            measure,
                            printed_eur=None,
                            sum_of_printed_parts_eur=sum_parts,
                            shown_eur=shown_val,
                            group_ids=gids,
                        )
            elif unit_slug is not None and (
                not has_children or stmt in unit_existing_stmts.get(unit_slug, set())
            ):
                impact, local_corrs = _compute_own_unit_measure_impact(
                    unit_slug, col, measure, shown_val
                )
            else:
                # Group, area, or parent unit without an own table for `stmt` (H1):
                # figures are the sum of contributing leaves; never claim a printed cell.
                delta, gids, local_corrs = _part_delta_and_groups(
                    stmt_contributing,
                    col,
                    measure,
                    is_root=False,
                    graph=graph,
                    node_id=node_id,
                )
                if delta != 0 and gids:
                    sum_parts = None if shown_val is None else shown_val - delta
                    impact = _compute_measure_impact(
                        measure,
                        printed_eur=None,
                        sum_of_printed_parts_eur=sum_parts,
                        shown_eur=shown_val,
                        group_ids=gids,
                    )

            if impact is not None:
                impacts.append(impact)
                for gid in impact["group_ids"]:
                    if gid in group_by_id:
                        group_by_id[gid]["changes_any_total"] = True
                for lc in local_corrs:
                    _add_corr(lc)

        return impacts, changing_corrs

    # 1. Build per-unit caveats for all touched units (and any unit with corrections or held-back).
    caveat_units: list[dict[str, Any]] = []
    for slug in sorted(touched_unit_slugs):
        u_meta = units_meta.get(slug, {})
        is_whole = bool(u_meta.get("is_whole_budget")) or _is_overall_form_level(
            u_meta.get("level")
        )
        # Per-table corrections on this unit.
        by_table: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for c in enriched_corrs:
            if str((c.get("unit") or {}).get("slug") or "") == slug:
                t_key = (str(c["statement"]), int(c["part"]))
                by_table.setdefault(t_key, []).append(c)
        tables_out = [
            {
                "statement": stmt,
                "part": part,
                "corrections": corrs_list,
                "unused_row_corrections": [
                    c for c in corrs_list if is_unused_row_correction(c, profile=profile)
                ],
            }
            for (stmt, part), corrs_list in sorted(by_table.items())
        ]

        # Moved-away refiles: refiles whose printed_unit matches this unit when this unit lacks that statement.
        existing_stmts = unit_existing_stmts.get(slug, set())
        moved_away: list[dict[str, Any]] = []
        for idx, c in enumerate(enriched_corrs):
            if c.get("kind") != "refile":
                continue
            to_slug = str((c.get("unit") or {}).get("slug") or "")
            if to_slug == slug:
                continue
            if str(c.get("statement") or "") in existing_stmts:
                continue
            if refile_from_by_pos.get(idx) == slug:
                moved_away.append(c)

        # Per-column measures & result_corrections.
        unit_cols_out: list[dict[str, Any]] = []
        for fy, role in plan_columns_raw:
            col = (fy, role)
            shown_map: dict[str, int | None] = {}
            for m in result_measures:
                shown_map[m] = _unit_shown_val(slug, col, m)
            for m in financial_measures:
                shown_map[m] = _unit_shown_val(slug, col, m)
            impacts, _ = _compute_node_impacts(
                col=col,
                shown_by_measure=shown_map,
                is_whole=False,
                unit_slug=slug,
                has_children=False,
                contributing=frozenset({slug}),
                graph=None,
                node_id=None,
            )
            res_corrs = [
                c
                for c in enriched_corrs
                if str((c.get("unit") or {}).get("slug") or "") == slug
                and c.get("statement") == "result"
                and correction_touches_column(c, fy, role)
                and not is_unused_row_correction(c, profile=profile)
            ]
            fin_corrs = [
                c
                for c in enriched_corrs
                if str((c.get("unit") or {}).get("slug") or "") == slug
                and c.get("statement") == "financial"
                and correction_touches_column(c, fy, role)
                and not is_unused_row_correction(c, profile=profile)
            ]
            col_gids: list[str] = []
            seen_g: set[str] = set()
            for imp in impacts:
                for gid in imp["group_ids"]:
                    if gid not in seen_g:
                        seen_g.add(gid)
                        col_gids.append(gid)
            for rc in (*res_corrs, *fin_corrs):
                gid = str(rc["group_id"])
                if gid not in seen_g:
                    seen_g.add(gid)
                    col_gids.append(gid)
            if impacts or res_corrs or fin_corrs:
                unit_cols_out.append(
                    {
                        "fiscal_year": fy,
                        "role": role,
                        "figure_kind": figure_kind_for_column("budget_plan", role),
                        "measures": impacts,
                        "any_short_form_changed": any(
                            imp["changes_short_form"]
                            for imp in impacts
                            if imp["measure"] in result_measures
                        ),
                        "group_ids": col_gids,
                        "result_corrections": res_corrs,
                        "financial_corrections": fin_corrs,
                    }
                )

        hb_res = [
            t
            for t in hb_summary["tables"]
            if t.get("statement") == "result"
            and str((t.get("unit") or {}).get("slug") or "") == slug
        ]
        hb_fin = [
            t
            for t in hb_summary["tables"]
            if t.get("statement") == "financial"
            and str((t.get("unit") or {}).get("slug") or "") == slug
        ]
        if tables_out or unit_cols_out or moved_away or hb_res or hb_fin:
            caveat_units.append(
                {
                    "slug": slug,
                    "is_whole_budget": is_whole,
                    "tables": tables_out,
                    "columns": unit_cols_out,
                    "moved_away_refiles": moved_away,
                    "held_back_result_tables": hb_res,
                    "held_back_financial_tables": hb_fin,
                }
            )

    # 2. Build per-lens, per-node, per-column caveats.
    # M1 / Review 1 L-4: share `compute_financial_leaves` and `extra_financial_leaves_by_node`
    # directly with `haushalt.answers` (and accept precomputed plan-context leaves when built
    # from PublishedRelease) so caveat financial leaf sets can never drift from `_attach_financial`.
    from haushalt.answers import compute_financial_leaves, extra_financial_leaves_by_node
    from haushalt.kinds import resolve_statement_leaves

    hier_graph = dept_graph if dept_graph is not None else task_graph
    unit_parent_by_slug: dict[str, str | None] = {}
    unit_code_by_slug: dict[str, str | None] = {}
    own_fin_slugs: set[str] = (
        set(prebuilt_own_financial_slugs)
        if prebuilt_own_financial_slugs is not None
        else {s for s, stmts in unit_existing_stmts.items() if "financial" in stmts}
    )
    if hier_graph is not None:
        for slug, unode in hier_graph.unit_node_by_slug.items():
            parent_id = unode.get("parent")
            parent_node = hier_graph.by_id.get(str(parent_id)) if parent_id is not None else None
            p_unit = parent_node.get("unit") if isinstance(parent_node, Mapping) else None
            parent_slug = (
                str(p_unit["slug"])
                if isinstance(parent_node, Mapping)
                and parent_node.get("kind") == "unit"
                and isinstance(p_unit, Mapping)
                and p_unit.get("slug")
                else None
            )
            unit_parent_by_slug[slug] = parent_slug
            u_meta_node = unode.get("unit")
            raw_code = u_meta_node.get("code") if isinstance(u_meta_node, Mapping) else None
            unit_code_by_slug[slug] = None if raw_code is None else str(raw_code)
            if (
                prebuilt_own_financial_slugs is None
                and slug not in unit_existing_stmts
                and bool(unode.get("financial"))
            ):
                own_fin_slugs.add(slug)

    if prebuilt_unit_parent_by_slug is not None:
        for slug, p_slug in prebuilt_unit_parent_by_slug.items():
            unit_parent_by_slug[slug] = p_slug

    children_slugs_by_parent: dict[str | None, list[str]] = {}
    for slug, p_slug in unit_parent_by_slug.items():
        if p_slug is not None:
            children_slugs_by_parent.setdefault(p_slug, []).append(slug)

    plan_financial_leaves = (
        frozenset(prebuilt_financial_leaves)
        if prebuilt_financial_leaves is not None
        else compute_financial_leaves(unit_parent_by_slug, own_fin_slugs)
    )

    lenses_out: dict[str, list[dict[str, Any]]] = {}
    root_res_affected = 0
    root_res_short = 0
    root_fin_affected = 0
    root_fin_short = 0
    confirmed_complete_cols: list[dict[str, Any]] = []
    seen_confirmed: set[tuple[int, str]] = set()
    counted_root = False

    for lens_name in ("task", "department"):
        graph = graphs.get(lens_name)
        if graph is None:
            continue
        extra_fin_leaves = (
            extra_financial_leaves_by_node(
                graph.nodes,
                unit_parent_by_slug=unit_parent_by_slug,
                unit_code_by_slug=unit_code_by_slug,
                children_slugs_by_parent=children_slugs_by_parent,
                financial_leaves=plan_financial_leaves,
                profile=profile,
            )
            if lens_name == "task" and hier_graph is not None
            else None
        )
        fin_tree = resolve_statement_leaves(
            graph.nodes,
            own_fin_slugs,
            leaf_units=plan_financial_leaves if lens_name == "task" else None,
            extra_leaves=extra_fin_leaves,
        )
        lens_nodes_out: list[dict[str, Any]] = []
        for node in graph.nodes:
            nid = str(node["id"])
            n_kind = str(node["kind"])
            u_obj = node.get("unit")
            u_slug = (
                str(u_obj["slug"]) if isinstance(u_obj, Mapping) and u_obj.get("slug") else None
            )
            is_root = nid == "root"
            is_whole_node = is_root or (u_slug is not None and u_slug in overall_slugs)
            has_children = bool(graph.children_by_parent.get(nid))

            # Extract node's own shown result & financial figures by column.
            node_res_by_col: dict[tuple[int, str], dict[str, int | None]] = {}
            for fig in node.get("figures") or ():
                if not isinstance(fig, Mapping) or fig.get("fiscal_year") is None:
                    continue
                k_col = (int(fig["fiscal_year"]), str(fig["role"]))
                node_res_by_col[k_col] = {
                    m: (None if fig.get(m) is None else int(fig[m])) for m in result_measures
                }
            node_fin_by_col: dict[tuple[int | None, str], dict[str, int | None]] = {}
            for fin in node.get("financial") or ():
                if not isinstance(fin, Mapping):
                    continue
                k_col = (
                    None if fin.get("fiscal_year") is None else int(fin["fiscal_year"]),
                    str(fin["role"]),
                )
                node_fin_by_col[k_col] = {
                    m: (None if fin.get(m) is None else int(fin[m])) for m in financial_measures
                }

            contributing = (
                frozenset({u_slug})
                if n_kind == "unit" and u_slug is not None and not has_children
                else graph.contributing_leaves.get(nid, frozenset())
            )
            fin_has_own = fin_tree.has_own[nid]
            fin_contributing = (
                frozenset({u_slug})
                if fin_has_own and u_slug is not None and not is_whole_node
                else frozenset(fin_tree.descendant_leaves[nid])
            )

            # Moved-away refiles for a leaf unit node without result figures.
            node_moved_away: list[dict[str, Any]] = []
            if n_kind == "unit" and u_slug is not None and not has_children and not node_res_by_col:
                for idx, c in enumerate(enriched_corrs):
                    if c.get("kind") != "refile" or c.get("statement") != "result":
                        continue
                    if str((c.get("unit") or {}).get("slug") or "") == u_slug:
                        continue
                    if refile_from_by_pos.get(idx) == u_slug:
                        node_moved_away.append(c)

            node_cols_out: list[dict[str, Any]] = []
            for fy, role in plan_columns_raw:
                col_key: tuple[int | None, str] = (fy, role)
                is_commitment_col = fy is None or role == "commitment"
                shown_map: dict[str, int | None] = {}
                r_src = {} if is_commitment_col else node_res_by_col.get((fy, role), {})
                f_src = node_fin_by_col.get(col_key, {})
                for m in result_measures:
                    shown_map[m] = r_src.get(m)
                for m in financial_measures:
                    shown_map[m] = f_src.get(m)

                impacts, _ = _compute_node_impacts(
                    col=col_key,
                    shown_by_measure=shown_map,
                    is_whole=is_whole_node,
                    unit_slug=u_slug,
                    has_children=has_children,
                    contributing=contributing,
                    financial_contributing=fin_contributing,
                    fin_has_own=fin_has_own,
                    graph=graph,
                    node_id=nid,
                )

                direct_corrs, desc_corrs, desc_slugs = scope_node_result_corrections(
                    enriched_corrs,
                    graph,
                    nid,
                    fiscal_year=fy,
                    role=role,
                    units_meta=units_meta,
                    refile_from_by_pos=refile_from_by_pos,
                    units_with_own_result={
                        s for s, stmts in unit_existing_stmts.items() if "result" in stmts
                    },
                    profile=profile,
                )
                fin_direct_corrs, fin_desc_corrs, fin_desc_slugs = scope_node_financial_corrections(
                    enriched_corrs,
                    graph,
                    nid,
                    fiscal_year=fy,
                    role=role,
                    fin_contributing=fin_contributing,
                    fin_has_own=fin_has_own,
                    is_whole_node=is_whole_node,
                    units_meta=units_meta,
                    refile_from_by_pos=refile_from_by_pos,
                    profile=profile,
                )

                hb_raw = (
                    {
                        "result_tables": [],
                        "financial_tables": [],
                        "result_confirmed_complete": False,
                    }
                    if is_commitment_col or fy is None
                    else node_held_back_tables(
                        doc,
                        graph,
                        nid,
                        budget=budget,
                        plan_year=plan_year,
                        fiscal_year=fy,
                        role=role,
                        unit_details_by_slug=unit_details,
                    )
                )
                hb_node = {
                    "result_tables": hb_raw["result_tables"],
                    "financial_tables": hb_raw["financial_tables"],
                    "result_confirmed_complete": hb_raw["result_confirmed_complete"],
                }
                if (
                    is_root
                    and fy is not None
                    and hb_node["result_confirmed_complete"]
                    and (fy, role) not in seen_confirmed
                ):
                    seen_confirmed.add((fy, role))
                    confirmed_complete_cols.append({"fiscal_year": fy, "role": role})

                if is_root and not counted_root:
                    for imp in impacts:
                        if imp["measure"] in result_measures:
                            root_res_affected += 1
                            if imp["changes_short_form"]:
                                root_res_short += 1
                        else:
                            root_fin_affected += 1
                            if imp["changes_short_form"]:
                                root_fin_short += 1

                col_gids: list[str] = []
                seen_g: set[str] = set()
                for imp in impacts:
                    for gid in imp["group_ids"]:
                        if gid not in seen_g:
                            seen_g.add(gid)
                            col_gids.append(gid)
                for dc in (*direct_corrs, *fin_direct_corrs, *fin_desc_corrs):
                    gid = str(dc["group_id"])
                    if gid not in seen_g:
                        seen_g.add(gid)
                        col_gids.append(gid)

                has_any_caveat = bool(
                    impacts
                    or direct_corrs
                    or desc_corrs
                    or fin_direct_corrs
                    or fin_desc_corrs
                    or hb_node["result_tables"]
                    or hb_node["financial_tables"]
                    or hb_node["result_confirmed_complete"]
                )
                if has_any_caveat:
                    node_cols_out.append(
                        {
                            "fiscal_year": fy,
                            "role": role,
                            "figure_kind": figure_kind_for_column("budget_plan", role),
                            "measures": impacts,
                            "any_short_form_changed": any(
                                imp["changes_short_form"]
                                for imp in impacts
                                if imp["measure"] in result_measures
                            ),
                            "group_ids": col_gids,
                            "direct_corrections": direct_corrs,
                            "descendant_corrections": desc_corrs,
                            "descendant_unit_slugs": desc_slugs,
                            "financial_direct_corrections": fin_direct_corrs,
                            "financial_descendant_corrections": fin_desc_corrs,
                            "financial_descendant_unit_slugs": fin_desc_slugs,
                            "held_back": hb_node,
                        }
                    )

            if is_root:
                counted_root = True
            if node_cols_out or node_moved_away:
                lens_nodes_out.append(
                    {
                        "id": nid,
                        "kind": n_kind,
                        "unit_slug": u_slug,
                        "columns": node_cols_out,
                        "moved_away_refiles": node_moved_away,
                    }
                )
        lenses_out[lens_name] = lens_nodes_out

    unused_corrs = [c for c in enriched_corrs if is_unused_row_correction(c, profile=profile)]
    status = "checked" if (enriched_corrs or hb_summary["total_count"] > 0) else "none"
    check_dict = {
        "sha256": doc_sha,
        "doc_kind": "budget_plan",
        "plan_year": plan_year,
        "status": status,
        "total_corrections_count": len(enriched_corrs),
        "group_count": len(groups),
        "root_result_affected_count": root_res_affected,
        "root_result_short_changed_count": root_res_short,
        "root_financial_affected_count": root_fin_affected,
        "root_financial_short_changed_count": root_fin_short,
        "unused_row_corrections_count": len(unused_corrs),
        "held_back_result_count": hb_summary["result_count"],
        "held_back_financial_count": hb_summary["financial_count"],
        "confirmed_complete_columns": confirmed_complete_cols,
    }
    caveat_doc: dict[str, Any] = {
        "sha256": doc_sha,
        "plan_year": plan_year,
        "kind": "budget_plan",
        "supplement": None,
        "correction_count": len(enriched_corrs),
        "corrections": enriched_corrs,
        "groups": groups,
        "unused_row_corrections": unused_corrs,
        "held_back": hb_summary,
        "check": check_dict,
    }
    if isinstance(plan_payload.get("cash_check"), Mapping):
        caveat_doc["cash_check"] = dict(plan_payload["cash_check"])
    caveat_plan = {
        "plan_year": plan_year,
        "document_sha256": doc_sha,
        "columns": caveat_columns,
        "lenses": lenses_out,
        "units": caveat_units,
    }
    return caveat_plan, caveat_doc, check_dict


def _build_accounts_caveats(
    *,
    fiscal_year: int,
    accounts_payload: Mapping[str, Any],
    task_tree: Mapping[str, Any] | None,
    dept_tree: Mapping[str, Any] | None = None,
    unit_parent_by_slug: Mapping[str, str | None] | None = None,
    profile: StateProfile,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build ``(caveat_accounts, caveat_doc, caveat_check_dict)`` for one annual accounts doc."""
    result_measures = profile.result_summary_field_names
    financial_measures = profile.financial_summary_field_names
    all_measures = profile.all_summary_field_names
    doc = accounts_payload.get("document") or {}
    doc_sha = str(doc.get("sha256") or "")
    raw_corrs = [c for c in (doc.get("corrections") or ()) if isinstance(c, Mapping)]
    enriched_corrs, groups = _assign_document_groups(raw_corrs, doc_sha256=doc_sha, profile=profile)
    group_by_id = {g["id"]: g for g in groups}
    hb_summary = _held_back_summary_for_doc(doc)

    cols_raw = [c for c in (accounts_payload.get("columns") or ()) if isinstance(c, Mapping)]
    caveat_columns = [
        {
            "fiscal_year": None if c.get("fiscal_year") is None else int(c["fiscal_year"]),
            "role": str(c["role"]),
            "figure_kind": figure_kind_for_column("annual_accounts", str(c["role"])),
        }
        for c in cols_raw
    ]

    # Shown closing-year actual figures from accounts totals / financial.
    shown_by_measure: dict[str, int | None] = dict.fromkeys(all_measures)
    actual_idx = next(
        (
            i
            for i, c in enumerate(cols_raw)
            if c.get("fiscal_year") == fiscal_year and c.get("role") == "actual"
        ),
        None,
    )
    if actual_idx is not None:
        for stmt, form in (
            ("result", profile.overall_result),
            ("financial", profile.overall_financial),
        ):
            for entry in accounts_payload.get(stmt) or ():
                if not isinstance(entry, Mapping):
                    continue
                row_no = None if entry.get("row") is None else int(entry["row"])
                amts = entry.get("amounts") or ()
                if actual_idx >= len(amts) or amts[actual_idx] is None:
                    continue
                for m_name, form_row in form.summary_fields:
                    if row_no == form_row:
                        shown_by_measure[m_name] = int(amts[actual_idx])

    def _is_whole_accounts_corr(c: Mapping[str, Any]) -> bool:
        u_obj = c.get("unit")
        if not isinstance(u_obj, Mapping):
            return True
        if u_obj.get("is_whole_budget") is True:
            return True
        if u_obj.get("is_whole_budget") is False:
            return _is_overall_form_level(u_obj.get("level"))
        return _is_overall_form_level(u_obj.get("level")) or not u_obj.get("slug")

    # Compute per-measure impacts for the closing year actual column (L1: whole-budget amends only).
    amend_delta: dict[str, int] = {}
    amend_exact_printed: dict[str, int | None] = {}
    amend_exact_count: dict[str, int] = {}
    amend_gids: dict[str, list[str]] = {}
    for c in enriched_corrs:
        if c.get("kind") != "amend" or is_unused_row_correction(c, profile=profile):
            continue
        if not _is_whole_accounts_corr(c):
            continue
        if not correction_touches_column(c, fiscal_year, "actual"):
            continue
        if c.get("item") is not None:
            continue
        stmt = str(c.get("statement") or "")
        row_no = None if c.get("row") is None else int(c["row"])
        measure = _summary_row_to_measure(
            stmt, row_no, is_overall=True, is_extended_partial=False, profile=profile
        )
        if measure is None:
            continue
        p_eur = c.get("printed_eur")
        c_eur = c.get("corrected_eur")
        if p_eur == c_eur:
            continue
        delta = (0 if c_eur is None else int(c_eur)) - (0 if p_eur is None else int(p_eur))
        amend_delta[measure] = amend_delta.get(measure, 0) + delta
        amend_exact_printed[measure] = None if p_eur is None else int(p_eur)
        amend_exact_count[measure] = amend_exact_count.get(measure, 0) + 1
        amend_gids.setdefault(measure, []).append(str(c["group_id"]))

    impacts: list[dict[str, Any]] = []
    for measure in all_measures:
        delta = amend_delta.get(measure, 0)
        if delta == 0:
            continue
        shown_val = shown_by_measure.get(measure)
        if amend_exact_count.get(measure, 0) == 1:
            impact = _compute_measure_impact(
                measure,
                printed_eur=amend_exact_printed[measure],
                sum_of_printed_parts_eur=None,
                shown_eur=shown_val,
                group_ids=amend_gids.get(measure, ()),
            )
        else:
            sum_parts = None if shown_val is None else shown_val - delta
            impact = _compute_measure_impact(
                measure,
                printed_eur=None,
                sum_of_printed_parts_eur=sum_parts,
                shown_eur=shown_val,
                group_ids=amend_gids.get(measure, ()),
            )
        if impact is not None:
            impacts.append(impact)
            for gid in impact["group_ids"]:
                if gid in group_by_id:
                    group_by_id[gid]["changes_any_total"] = True

    direct_corrs: list[dict[str, Any]] = []
    by_unit: dict[str, list[dict[str, Any]]] = {}
    for c in enriched_corrs:
        if c.get("statement") != "result" or is_unused_row_correction(c, profile=profile):
            continue
        if not correction_touches_column(c, fiscal_year, "actual"):
            continue
        c_slug = str((c.get("unit") or {}).get("slug") or "")
        if _is_whole_accounts_corr(c):
            direct_corrs.append(c)
        elif c_slug:
            by_unit.setdefault(c_slug, []).append(c)

    unit_corrs_out = [
        {"unit_slug": slug, "corrections": clist} for slug, clist in sorted(by_unit.items())
    ]

    # L1 / Review 1 M-1: scope annual-accounts unit corrections to nodes holding the unit
    # via the unit hierarchy (not only direct lens-tree leaves), and always include root.
    resolved_parents: dict[str, str | None] = {}
    dept_graph = build_lens_graph(dept_tree)
    if dept_graph is not None:
        for u_slug, unode in dept_graph.unit_node_by_slug.items():
            p_id = unode.get("parent")
            p_node = dept_graph.by_id.get(str(p_id)) if p_id is not None else None
            p_unit = p_node.get("unit") if isinstance(p_node, Mapping) else None
            p_slug = (
                str(p_unit["slug"])
                if isinstance(p_node, Mapping)
                and p_node.get("kind") == "unit"
                and isinstance(p_unit, Mapping)
                and p_unit.get("slug")
                else None
            )
            resolved_parents[u_slug] = p_slug
    if unit_parent_by_slug is not None:
        for u_slug, p_slug in unit_parent_by_slug.items():
            resolved_parents[u_slug] = p_slug

    acc_lenses_out: dict[str, list[dict[str, Any]]] = {}
    for lens_name, tree_obj in (("task", task_tree), ("department", dept_tree)):
        g = build_lens_graph(tree_obj)
        if g is None:
            continue
        root_id = (
            "root"
            if "root" in g.by_id
            else next((str(n["id"]) for n in g.nodes if n.get("kind") == "root"), None)
        )
        # Resolve each unit slug to the nearest unit-hierarchy ancestor present in this lens.
        matched_node_by_slug: dict[str, str | None] = {}
        for slug in by_unit:
            cur: str | None = slug
            seen: set[str] = set()
            found_id: str | None = None
            while cur is not None and cur not in seen:
                seen.add(cur)
                unode = g.unit_node_by_slug.get(cur)
                if unode is not None:
                    found_id = str(unode["id"])
                    break
                cur = resolved_parents.get(cur)
            matched_node_by_slug[slug] = found_id

        scoped_nodes: list[dict[str, Any]] = []
        if by_unit:
            for node in g.nodes:
                nid = str(node["id"])
                is_root_node = root_id is not None and nid == root_id
                matched_slugs: list[str] = []
                matched_corrs: list[dict[str, Any]] = []
                for slug in sorted(by_unit):
                    target_id = matched_node_by_slug[slug]
                    if is_root_node or (
                        target_id is not None and _node_is_descendant_of(g, target_id, nid)
                    ):
                        matched_slugs.append(slug)
                        matched_corrs.extend(by_unit[slug])
                if matched_slugs:
                    scoped_nodes.append(
                        {
                            "id": nid,
                            "unit_slugs": matched_slugs,
                            "corrections": matched_corrs,
                        }
                    )
        acc_lenses_out[lens_name] = scoped_nodes

    hb_res = [t for t in hb_summary["tables"] if t.get("statement") == "result"]
    hb_fin = [t for t in hb_summary["tables"] if t.get("statement") == "financial"]
    unused_corrs = [c for c in enriched_corrs if is_unused_row_correction(c, profile=profile)]

    res_aff = sum(1 for i in impacts if i["measure"] in result_measures)
    res_short = sum(
        1 for i in impacts if i["measure"] in result_measures and i["changes_short_form"]
    )
    fin_aff = sum(1 for i in impacts if i["measure"] in financial_measures)
    fin_short = sum(
        1 for i in impacts if i["measure"] in financial_measures and i["changes_short_form"]
    )
    status = "checked" if (enriched_corrs or hb_summary["total_count"] > 0) else "none"
    check_dict = {
        "sha256": doc_sha,
        "doc_kind": "annual_accounts",
        "plan_year": fiscal_year,
        "status": status,
        "total_corrections_count": len(enriched_corrs),
        "group_count": len(groups),
        "root_result_affected_count": res_aff,
        "root_result_short_changed_count": res_short,
        "root_financial_affected_count": fin_aff,
        "root_financial_short_changed_count": fin_short,
        "unused_row_corrections_count": len(unused_corrs),
        "held_back_result_count": hb_summary["result_count"],
        "held_back_financial_count": hb_summary["financial_count"],
        "confirmed_complete_columns": [],
    }
    caveat_doc: dict[str, Any] = {
        "sha256": doc_sha,
        "plan_year": fiscal_year,
        "kind": "annual_accounts",
        "supplement": None,
        "correction_count": len(enriched_corrs),
        "corrections": enriched_corrs,
        "groups": groups,
        "unused_row_corrections": unused_corrs,
        "held_back": hb_summary,
        "check": check_dict,
    }
    if isinstance(accounts_payload.get("cash_check"), Mapping):
        caveat_doc["cash_check"] = dict(accounts_payload["cash_check"])
    acc_gids: list[str] = []
    seen_g: set[str] = set()
    for imp in impacts:
        for gid in imp["group_ids"]:
            if gid not in seen_g:
                seen_g.add(gid)
                acc_gids.append(gid)
    for dc in direct_corrs:
        gid = str(dc["group_id"])
        if gid not in seen_g:
            seen_g.add(gid)
            acc_gids.append(gid)
    caveat_acc = {
        "fiscal_year": fiscal_year,
        "document_sha256": doc_sha,
        "figure_kind": "annual_accounts",
        "columns": caveat_columns,
        "measures": impacts,
        "any_short_form_changed": any(
            i["changes_short_form"] for i in impacts if i["measure"] in result_measures
        ),
        "group_ids": acc_gids,
        "direct_corrections": direct_corrs,
        "unit_corrections": unit_corrs_out,
        "lenses": acc_lenses_out,
        "held_back_result_tables": hb_res,
        "held_back_financial_tables": hb_fin,
    }
    return caveat_acc, caveat_doc, check_dict


def _build_series_caveats(
    *,
    series_payload: Mapping[str, Any],
    caveat_plans_by_year: Mapping[int, Mapping[str, Any]],
    caveat_accounts_by_year: Mapping[int, Mapping[str, Any]],
    profile: StateProfile,
) -> list[dict[str, Any]]:
    """Build per-node, per-year ``CaveatSeriesNode`` entries aligned with ``getSeries``."""
    result_measures = profile.result_summary_field_names
    # Index plan task-lens node columns by (plan_year, node_id, fiscal_year, role).
    plan_node_col: dict[tuple[int, str, int, str], Mapping[str, Any]] = {}
    for py, cp in caveat_plans_by_year.items():
        for node in (cp.get("lenses") or {}).get("task") or ():
            nid = str(node["id"])
            for col in node.get("columns") or ():
                if col.get("fiscal_year") is None:
                    continue
                plan_node_col[(py, nid, int(col["fiscal_year"]), str(col["role"]))] = col

    def _point_for_measure(
        node_id: str,
        fy: int,
        measure_entry: Mapping[str, Any] | None,
    ) -> dict[str, Any] | None:
        if not isinstance(measure_entry, Mapping):
            return None
        src_kind = str(measure_entry["source_kind"])
        src_py = int(measure_entry["source_plan_year"])
        role = str(measure_entry["column_role"])
        src_sha = (
            None
            if measure_entry.get("source_sha256") is None
            else str(measure_entry["source_sha256"])
        )
        fk = figure_kind_for_column(src_kind, role)

        if src_kind == "accounts":
            acc = caveat_accounts_by_year.get(fy)
            if acc is None:
                return {
                    "figure_kind": fk,
                    "source_kind": "accounts",
                    "source_plan_year": src_py,
                    "column_role": role,
                    "source_sha256": src_sha,
                    "measures": [],
                    "any_short_form_changed": False,
                    "group_ids": [],
                    "total_changing_corrections": [],
                    "held_back_tables": [],
                    "held_back_confirmed_complete": False,
                }
            res_measures = [
                m for m in (acc.get("measures") or ()) if m.get("measure") in result_measures
            ]
            m_gids: list[str] = []
            seen_g: set[str] = set()
            for m in res_measures:
                for gid in m.get("group_ids") or ():
                    if gid not in seen_g:
                        seen_g.add(gid)
                        m_gids.append(gid)
            wanted_gids = set(m_gids)
            changing_corrs = [
                c
                for c in (acc.get("direct_corrections") or ())
                if c.get("group_id") in wanted_gids
                and c.get("statement") == "result"
                and correction_touches_column(c, fy, "actual")
            ]
            return {
                "figure_kind": fk,
                "source_kind": "accounts",
                "source_plan_year": src_py,
                "column_role": role,
                "source_sha256": src_sha or acc.get("document_sha256"),
                "measures": res_measures,
                "any_short_form_changed": any(m["changes_short_form"] for m in res_measures),
                "group_ids": m_gids,
                "total_changing_corrections": changing_corrs,
                "held_back_tables": list(acc.get("held_back_result_tables") or ()),
                "held_back_confirmed_complete": False,
            }

        col_obj = plan_node_col.get((src_py, node_id, fy, role))
        if col_obj is None:
            return {
                "figure_kind": fk,
                "source_kind": "plan",
                "source_plan_year": src_py,
                "column_role": role,
                "source_sha256": src_sha,
                "measures": [],
                "any_short_form_changed": False,
                "group_ids": [],
                "total_changing_corrections": [],
                "held_back_tables": [],
                "held_back_confirmed_complete": False,
            }
        res_measures = [
            m for m in (col_obj.get("measures") or ()) if m.get("measure") in result_measures
        ]
        m_gids = []
        seen_g = set()
        for m in res_measures:
            for gid in m.get("group_ids") or ():
                if gid not in seen_g:
                    seen_g.add(gid)
                    m_gids.append(gid)
        plan_sha = src_sha or str(
            (caveat_plans_by_year.get(src_py) or {}).get("document_sha256") or ""
        )
        # L3: scope total_changing_corrections strictly to members belonging to this node.
        wanted_gids = set(m_gids)
        scoped_candidates = [
            *(col_obj.get("direct_corrections") or ()),
            *(col_obj.get("descendant_corrections") or ()),
        ]
        changing_corrs: list[dict[str, Any]] = []
        seen_c_ids: set[int] = set()
        for c in scoped_candidates:
            if (
                c.get("group_id") in wanted_gids
                and c.get("statement") == "result"
                and correction_touches_column(c, fy, role)
                and not is_unused_row_correction(c, profile=profile)
                and id(c) not in seen_c_ids
            ):
                seen_c_ids.add(id(c))
                changing_corrs.append(c)
        hb_obj = col_obj.get("held_back") or {}
        return {
            "figure_kind": fk,
            "source_kind": "plan",
            "source_plan_year": src_py,
            "column_role": role,
            "source_sha256": plan_sha or None,
            "measures": res_measures,
            "any_short_form_changed": any(m["changes_short_form"] for m in res_measures),
            "group_ids": m_gids,
            "total_changing_corrections": changing_corrs,
            "held_back_tables": list(hb_obj.get("result_tables") or ()),
            "held_back_confirmed_complete": bool(hb_obj.get("result_confirmed_complete")),
        }

    out_nodes: list[dict[str, Any]] = []
    for node in series_payload.get("nodes") or ():
        if not isinstance(node, Mapping):
            continue
        nid = str(node["id"])
        n_kind = str(node["kind"])
        years_out: list[dict[str, Any]] = []
        for yr in node.get("years") or ():
            if not isinstance(yr, Mapping):
                continue
            fy = int(yr["fiscal_year"])
            years_out.append(
                {
                    "fiscal_year": fy,
                    "actual": _point_for_measure(nid, fy, yr.get("actual")),
                    "planned": _point_for_measure(nid, fy, yr.get("planned")),
                    "planning": _point_for_measure(nid, fy, yr.get("planning")),
                }
            )
        out_nodes.append({"id": nid, "kind": n_kind, "years": years_out})
    return out_nodes


def _check_row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "sha256": row.sha256,
        "doc_kind": row.doc_kind,
        "plan_year": row.plan_year,
        "status": row.status,
        "total_corrections_count": row.total_corrections_count,
        "group_count": row.group_count,
        "root_result_affected_count": row.root_result_affected_count,
        "root_result_short_changed_count": row.root_result_short_changed_count,
        "root_financial_affected_count": row.root_financial_affected_count,
        "root_financial_short_changed_count": row.root_financial_short_changed_count,
        "unused_row_corrections_count": row.unused_row_corrections_count,
        "held_back_result_count": row.held_back_result_count,
        "held_back_financial_count": row.held_back_financial_count,
        "confirmed_complete_columns": [dict(c) for c in row.confirmed_complete_columns],
    }


def _normalize_check_for_compare(chk: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize a caveat check dict for equality comparison against stored release rows."""
    out = dict(chk)
    out["confirmed_complete_columns"] = sorted(
        (
            {"fiscal_year": int(c["fiscal_year"]), "role": str(c["role"])}
            for c in (chk.get("confirmed_complete_columns") or ())
        ),
        key=lambda c: (c["fiscal_year"], c["role"]),
    )
    return out


def _resolve_stored_check(
    *,
    release: Mapping[str, Any],
    doc_kind: str,
    plan_year: int,
    sha: str,
    computed_chk: dict[str, Any],
    stored_checks: Mapping[Any, Any] | None,
    require_stored_checks: bool,
) -> dict[str, Any]:
    """Verify and return the stored caveat check row, or raise on missing/stale checks (L1)."""
    from haushalt.answers import ProblemError

    stored_entry = None
    if stored_checks is not None:
        stored_entry = stored_checks.get((plan_year, sha))
        if stored_entry is None:
            stored_entry = stored_checks.get(sha)
    if stored_entry is not None:
        chk_dict = _check_row_to_dict(stored_entry)
        if require_stored_checks and _normalize_check_for_compare(
            chk_dict
        ) != _normalize_check_for_compare(computed_chk):
            raise ProblemError(
                status=500,
                code="stale_caveat_checks",
                title="Stale release caveat checks",
                detail=(
                    f"Release {release.get('label')!r} stored published.haushalt_caveat_check "
                    f"row for {doc_kind} {plan_year} ({sha[:12]}) disagrees with the released data. "
                    f"{CAVEATS_REFREEZE_HINT}"
                ),
            )
        return chk_dict
    if require_stored_checks:
        raise ProblemError(
            status=500,
            code="missing_caveat_checks",
            title="Missing release caveat checks",
            detail=(
                f"Release {release.get('label')!r} has no published.haushalt_caveat_check "
                f"row for {doc_kind} {plan_year} ({sha[:12]}). {CAVEATS_REFREEZE_HINT}"
            ),
        )
    return computed_chk


def build_caveats_answer_from_loaders(
    *,
    release: Mapping[str, Any],
    area: Mapping[str, Any],
    budget: Mapping[str, Any],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    dept_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    accounts_by_year: Mapping[int, Mapping[str, Any]],
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
    series_payload: Mapping[str, Any],
    extra_documents: Sequence[Mapping[str, Any]] | None = None,
    stored_checks: Mapping[Any, Any] | None = None,
    require_stored_checks: bool = False,
    unit_parent_by_plan_year: Mapping[int, Mapping[str, str | None]] | None = None,
    financial_leaves_by_plan_year: Mapping[int, Collection[str]] | None = None,
    own_financial_slugs_by_plan_year: Mapping[int, Collection[str]] | None = None,
    cash_checks_by_sha: Mapping[Any, Mapping[str, Any]] | None = None,
    profile: StateProfile,
) -> dict[str, Any]:
    """Assemble ``GET /v1/budget/{ars}/caveats`` from prebuilt answers and loaders."""
    caveat_plans: list[dict[str, Any]] = []
    caveat_plans_by_year: dict[int, dict[str, Any]] = {}
    caveat_docs: list[dict[str, Any]] = []
    caveat_docs_by_key: dict[tuple[int, str], dict[str, Any]] = {}
    checks_out: list[dict[str, Any]] = []

    def _lookup_cash_check(py: int, sha: str) -> Mapping[str, Any] | None:
        if cash_checks_by_sha is None:
            return None
        found = cash_checks_by_sha.get((py, sha))
        if found is None:
            found = cash_checks_by_sha.get(sha)
        return found

    for py in sorted(plans_by_year, reverse=True):
        c_plan, c_doc, computed_chk = _build_plan_caveats(
            plan_year=py,
            plan_payload=plans_by_year[py],
            budget=budget,
            task_tree=task_trees_by_plan_year.get(py),
            dept_tree=dept_trees_by_plan_year.get(py),
            load_unit=load_unit,
            prebuilt_financial_leaves=(
                financial_leaves_by_plan_year.get(py)
                if financial_leaves_by_plan_year is not None
                else None
            ),
            prebuilt_own_financial_slugs=(
                own_financial_slugs_by_plan_year.get(py)
                if own_financial_slugs_by_plan_year is not None
                else None
            ),
            prebuilt_unit_parent_by_slug=(
                unit_parent_by_plan_year.get(py) if unit_parent_by_plan_year is not None else None
            ),
            profile=profile,
        )
        sha = c_doc["sha256"]
        chk_dict = _resolve_stored_check(
            release=release,
            doc_kind="budget_plan",
            plan_year=py,
            sha=sha,
            computed_chk=computed_chk,
            stored_checks=stored_checks,
            require_stored_checks=require_stored_checks,
        )
        c_doc["check"] = chk_dict
        cash_chk = _lookup_cash_check(py, sha)
        if cash_chk is not None:
            c_doc["cash_check"] = dict(cash_chk)
        caveat_plans.append(c_plan)
        caveat_plans_by_year[py] = c_plan
        caveat_docs.append(c_doc)
        caveat_docs_by_key[(py, sha)] = c_doc
        checks_out.append(chk_dict)

    caveat_accounts: list[dict[str, Any]] = []
    caveat_accounts_by_year: dict[int, dict[str, Any]] = {}
    for fy in sorted(accounts_by_year, reverse=True):
        # Task tree for matching unit-level accounts corrections (prefer the year's best plan).
        fy_entry = next(
            (y for y in (budget.get("years") or ()) if int(y["fiscal_year"]) == fy), None
        )
        best_py = (
            int(fy_entry["best"]["plan_year"])
            if isinstance(fy_entry, Mapping) and isinstance(fy_entry.get("best"), Mapping)
            else None
        )
        c_acc, c_doc, computed_chk = _build_accounts_caveats(
            fiscal_year=fy,
            accounts_payload=accounts_by_year[fy],
            task_tree=task_trees_by_plan_year.get(best_py) if best_py is not None else None,
            dept_tree=dept_trees_by_plan_year.get(best_py) if best_py is not None else None,
            unit_parent_by_slug=(
                unit_parent_by_plan_year.get(best_py)
                if unit_parent_by_plan_year is not None and best_py is not None
                else None
            ),
            profile=profile,
        )
        sha = c_doc["sha256"]
        chk_dict = _resolve_stored_check(
            release=release,
            doc_kind="annual_accounts",
            plan_year=fy,
            sha=sha,
            computed_chk=computed_chk,
            stored_checks=stored_checks,
            require_stored_checks=require_stored_checks,
        )
        c_doc["check"] = chk_dict
        cash_chk = _lookup_cash_check(fy, sha)
        if cash_chk is not None:
            c_doc["cash_check"] = dict(cash_chk)
        caveat_accounts.append(c_acc)
        caveat_accounts_by_year[fy] = c_acc
        caveat_docs.append(c_doc)
        caveat_docs_by_key[(fy, sha)] = c_doc
        checks_out.append(chk_dict)

    # Also cover supplementary budgets and any other released documents not already in plans/accounts.
    for raw_doc in extra_documents or ():
        if not isinstance(raw_doc, Mapping):
            continue
        sha = str(raw_doc.get("sha256") or "")
        py = int(raw_doc.get("plan_year") or 0)
        if not sha or (py, sha) in caveat_docs_by_key:
            continue
        doc_kind = str(raw_doc.get("kind") or "supplementary_budget")
        if doc_kind == ACCOUNT_FIGURES_KIND:
            # A portal answer adds accounts to checked rows; it has no printed row to correct.
            continue
        supp_num = raw_doc.get("supplement")
        raw_corrs = [c for c in (raw_doc.get("corrections") or ()) if isinstance(c, Mapping)]
        enriched_corrs, groups = _assign_document_groups(raw_corrs, doc_sha256=sha, profile=profile)
        hb_summary = _held_back_summary_for_doc(raw_doc)
        unused_corrs = [c for c in enriched_corrs if is_unused_row_correction(c, profile=profile)]
        status = "checked" if (enriched_corrs or hb_summary["total_count"] > 0) else "none"
        computed_chk = {
            "sha256": sha,
            "doc_kind": doc_kind,
            "plan_year": py,
            "status": status,
            "total_corrections_count": len(enriched_corrs),
            "group_count": len(groups),
            "root_result_affected_count": 0,
            "root_result_short_changed_count": 0,
            "root_financial_affected_count": 0,
            "root_financial_short_changed_count": 0,
            "unused_row_corrections_count": len(unused_corrs),
            "held_back_result_count": hb_summary["result_count"],
            "held_back_financial_count": hb_summary["financial_count"],
            "confirmed_complete_columns": [],
        }
        chk_dict = _resolve_stored_check(
            release=release,
            doc_kind=doc_kind,
            plan_year=py,
            sha=sha,
            computed_chk=computed_chk,
            stored_checks=stored_checks,
            require_stored_checks=require_stored_checks,
        )
        c_doc = {
            "sha256": sha,
            "plan_year": py,
            "kind": doc_kind,
            "supplement": None if supp_num is None else int(supp_num),
            "correction_count": len(enriched_corrs),
            "corrections": enriched_corrs,
            "groups": groups,
            "unused_row_corrections": unused_corrs,
            "held_back": hb_summary,
            "check": chk_dict,
        }
        caveat_docs.append(c_doc)
        caveat_docs_by_key[(py, sha)] = c_doc
        checks_out.append(chk_dict)

    series_nodes = _build_series_caveats(
        series_payload=series_payload,
        caveat_plans_by_year=caveat_plans_by_year,
        caveat_accounts_by_year=caveat_accounts_by_year,
        profile=profile,
    )

    return {
        "release": dict(release),
        "area": dict(area),
        "checks": checks_out,
        "documents": caveat_docs,
        "plans": caveat_plans,
        "accounts": caveat_accounts,
        "series": series_nodes,
    }


def compute_caveat_checks(
    data: Any,
    *,
    product_areas: Mapping[str, str] | None = None,
    context: Any | None = None,
) -> tuple[Any, ...]:
    """Compute ``CaveatCheckRow`` records for every released base document during release."""
    from haushalt.answers import (
        CaveatCheckRow,
        ProblemError,
        get_accounts,
        get_budget,
        get_lens,
        get_plan,
        get_unit,
        list_documents,
    )
    from haushalt.series import ReleaseSeriesContext, build_series_answer

    ars = data.release.ars
    areas_table = dict(data.profile.product_areas) if product_areas is None else product_areas
    if context is not None:
        budget = context.budget
        plans_by_year = context.plans_by_year
        task_trees = context.task_trees
        dept_trees = context.dept_trees
        accounts_by_year = context.accounts_by_year
        ctx = context
    else:
        budget = get_budget(data, ars)
        plans_by_year = {}
        task_trees = {}
        dept_trees = {}
        for p_entry in budget.get("plans") or ():
            py = int(p_entry["plan_year"])
            plan_payload = get_plan(data, ars, py)
            plans_by_year[py] = plan_payload
            for lens in plan_payload.get("lenses") or ():
                if lens == "task":
                    task_trees[py] = get_lens(data, ars, py, "task", product_areas=areas_table)
                elif lens == "department":
                    dept_trees[py] = get_lens(
                        data, ars, py, "department", product_areas=areas_table
                    )

        accounts_years = sorted(
            {doc.plan_year for doc in data.documents if doc.kind == "annual_accounts"},
            reverse=True,
        )
        accounts_by_year = {}
        accounts_docs_by_year: dict[int, dict[str, Any]] = {}
        for fy in accounts_years:
            acc_payload = get_accounts(data, ars, fy)
            accounts_by_year[fy] = acc_payload
            if isinstance(acc_payload.get("document"), Mapping):
                accounts_docs_by_year[fy] = dict(acc_payload["document"])

        ctx = ReleaseSeriesContext(
            budget=budget,
            plans_by_year=plans_by_year,
            task_trees=task_trees,
            dept_trees=dept_trees,
            accounts_by_year=accounts_by_year,
            accounts_docs_by_year=accounts_docs_by_year,
        )
    series_payload = build_series_answer(data, ars, product_areas=areas_table, context=ctx)

    unit_cache: dict[tuple[int, str], Mapping[str, Any] | None] = {}

    def _load_unit(py: int, slug: str) -> Mapping[str, Any] | None:
        key = (py, slug)
        if key not in unit_cache:
            try:
                unit_cache[key] = get_unit(data, ars, py, slug, product_areas=areas_table)
            except ProblemError as exc:
                if exc.status != 404:
                    raise
                unit_cache[key] = None
        return unit_cache[key]

    from haushalt.answers import _get_plan_context

    unit_parent_by_py: dict[int, dict[str, str | None]] = {}
    for u_row in data.units:
        unit_parent_by_py.setdefault(u_row.plan_year, {})[u_row.slug] = u_row.parent_slug
    fin_leaves_by_py: dict[int, frozenset[str]] = {}
    own_fin_by_py: dict[int, frozenset[str]] = {}
    for py in plans_by_year:
        p_ctx = _get_plan_context(data, py)
        fin_leaves_by_py[py] = p_ctx.financial_leaves
        own_fin_by_py[py] = frozenset(p_ctx.own_financial)

    extra_docs = list_documents(data, ars).get("documents") or ()
    payload = build_caveats_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year=task_trees,
        dept_trees_by_plan_year=dept_trees,
        accounts_by_year=accounts_by_year,
        load_unit=_load_unit,
        series_payload=series_payload,
        extra_documents=extra_docs,
        stored_checks=None,
        require_stored_checks=False,
        unit_parent_by_plan_year=unit_parent_by_py,
        financial_leaves_by_plan_year=fin_leaves_by_py,
        own_financial_slugs_by_plan_year=own_fin_by_py,
        profile=data.profile,
    )

    rows: list[Any] = []
    for chk in payload["checks"]:
        rows.append(
            CaveatCheckRow(
                ars=ars,
                sha256=str(chk["sha256"]),
                doc_kind=str(chk["doc_kind"]),
                plan_year=int(chk["plan_year"]),
                status=str(chk["status"]),
                total_corrections_count=int(chk["total_corrections_count"]),
                group_count=int(chk["group_count"]),
                root_result_affected_count=int(chk["root_result_affected_count"]),
                root_result_short_changed_count=int(chk["root_result_short_changed_count"]),
                root_financial_affected_count=int(chk["root_financial_affected_count"]),
                root_financial_short_changed_count=int(chk["root_financial_short_changed_count"]),
                unused_row_corrections_count=int(chk["unused_row_corrections_count"]),
                held_back_result_count=int(chk["held_back_result_count"]),
                held_back_financial_count=int(chk["held_back_financial_count"]),
                confirmed_complete_columns=tuple(
                    dict(c) for c in (chk.get("confirmed_complete_columns") or ())
                ),
            )
        )
    return tuple(rows)


def build_caveats_answer(
    data: Any,
    ars: str,
    *,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
    context: Any | None = None,
    prebuilt_units: Mapping[tuple[int, str], Mapping[str, Any]] | None = None,
    prebuilt_series: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build ``GET /v1/budget/{ars}/caveats`` from a loaded :class:`PublishedRelease`."""
    from haushalt.answers import (
        ProblemError,
        _require_area,
        get_accounts,
        get_budget,
        get_lens,
        get_plan,
        get_unit,
        list_documents,
    )
    from haushalt.series import ReleaseSeriesContext, build_series_answer

    _require_area(data, ars)
    areas_table = dict(data.profile.product_areas) if product_areas is None else product_areas
    if context is not None:
        budget = context.budget
        plans_by_year = context.plans_by_year
        task_trees = context.task_trees
        dept_trees = context.dept_trees
        accounts_by_year = context.accounts_by_year
    else:
        budget = get_budget(data, ars)
        plans_by_year = {}
        task_trees = {}
        dept_trees = {}
        for p_entry in budget.get("plans") or ():
            py = int(p_entry["plan_year"])
            plan_payload = get_plan(data, ars, py)
            plans_by_year[py] = plan_payload
            for lens in plan_payload.get("lenses") or ():
                if lens == "task":
                    task_trees[py] = get_lens(data, ars, py, "task", product_areas=areas_table)
                elif lens == "department":
                    dept_trees[py] = get_lens(
                        data, ars, py, "department", product_areas=areas_table
                    )
        accounts_years = sorted(
            {doc.plan_year for doc in data.documents if doc.kind == "annual_accounts"},
            reverse=True,
        )
        accounts_by_year = {fy: get_accounts(data, ars, fy) for fy in accounts_years}
        context = ReleaseSeriesContext(
            budget=budget,
            plans_by_year=plans_by_year,
            task_trees=task_trees,
            dept_trees=dept_trees,
            accounts_by_year=accounts_by_year,
            accounts_docs_by_year={
                fy: dict(acc["document"])
                for fy, acc in accounts_by_year.items()
                if isinstance(acc.get("document"), Mapping)
            },
        )

    series_payload = (
        prebuilt_series
        if prebuilt_series is not None
        else build_series_answer(data, ars, product_areas=areas_table, context=context)
    )

    unit_cache: dict[tuple[int, str], Mapping[str, Any] | None] = {}

    def _load_unit(py: int, slug: str) -> Mapping[str, Any] | None:
        key = (py, slug)
        if prebuilt_units is not None and key in prebuilt_units:
            return prebuilt_units[key]
        if key not in unit_cache:
            try:
                unit_cache[key] = get_unit(data, ars, py, slug, product_areas=areas_table)
            except ProblemError as exc:
                if exc.status != 404:
                    raise
                unit_cache[key] = None
        return unit_cache[key]

    from haushalt.answers import _get_plan_context

    unit_parent_by_py: dict[int, dict[str, str | None]] = {}
    for u_row in data.units:
        unit_parent_by_py.setdefault(u_row.plan_year, {})[u_row.slug] = u_row.parent_slug
    fin_leaves_by_py: dict[int, frozenset[str]] = {}
    own_fin_by_py: dict[int, frozenset[str]] = {}
    for py in plans_by_year:
        p_ctx = _get_plan_context(data, py)
        fin_leaves_by_py[py] = p_ctx.financial_leaves
        own_fin_by_py[py] = frozenset(p_ctx.own_financial)

    stored_map = (
        {(row.plan_year, row.sha256): row for row in data.caveat_checks if row.ars == ars}
        if data.caveat_checks
        else None
    )
    cash_map = (
        {(row.plan_year, row.sha256): row.to_api_dict() for row in data.cash_checks}
        if data.cash_checks
        else None
    )
    extra_docs = list_documents(data, ars).get("documents") or ()
    return build_caveats_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year=task_trees,
        dept_trees_by_plan_year=dept_trees,
        accounts_by_year=accounts_by_year,
        load_unit=_load_unit,
        series_payload=series_payload,
        extra_documents=extra_docs,
        stored_checks=stored_map,
        require_stored_checks=require_stored_checks,
        unit_parent_by_plan_year=unit_parent_by_py,
        financial_leaves_by_plan_year=fin_leaves_by_py,
        own_financial_slugs_by_plan_year=own_fin_by_py,
        cash_checks_by_sha=cash_map,
        profile=data.profile,
    )
