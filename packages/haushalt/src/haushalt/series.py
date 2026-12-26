"""Cross-year node series, comparisons, money flow and investments answers.

Pure backend computations over released ``published.*`` data and read-API
answers (no filesystem reads, no municipality names, no hardcoded years):

- ``getSeries`` (``/v1/budget/{ars}/series``): multi-year series for every
  trackable task-lens node (``root``, ``area``, ``group``) across all released
  plans, supplements, annual accounts and planning years, naming gaps, breaks,
  held-back tables, corrections, newest-year zero/missing diagnoses, child part
  trends, whole-budget multi-year investments, and explicit unit links.
- ``getComparisons`` (``/v1/budget/{ars}/comparisons/{fiscal_year}``):
  same-year other-basis and previous-year comparisons for every node under each
  lens and view (``default`` and optional ``planned``).
- ``getFlow`` (``/v1/budget/{ars}/flow/{fiscal_year}``): whole-budget money
  flow streams and release-time euro reconciliation check stored in
  ``published.haushalt_flow_check``.
- ``getInvestments`` (``/v1/budget/{ars}/investments/{fiscal_year}``):
  whole-budget financial figures, leaf investment unit breakdown, and
  release-time units-vs-root sum check stored in
  ``published.haushalt_investment_check``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from haushalt.caveats import (
    _LensGraph,
    build_lens_graph,
    correction_affects_total,
    correction_touches_column,
    figure_kind_for_column,
    is_unused_row_correction,
    node_held_back_tables,
    scope_node_result_corrections,
)
from haushalt.income import normalize_printed_label
from haushaltsrecht import StateProfile
from malenter.freeze import ProblemError

if TYPE_CHECKING:
    from haushalt.answers import (
        FlowCheckRow,
        InvestmentCheckRow,
        PublishedRelease,
        ResultCheckRow,
    )

__all__ = [
    "TREND_PART_SPARKLINE_MAX_YEARS",
    "ReleaseSeriesContext",
    "available_navigable_years",
    "build_comparisons_answer",
    "build_comparisons_answer_from_loaders",
    "build_flow_answer",
    "build_flow_answer_from_loaders",
    "build_investments_answer",
    "build_investments_answer_from_loaders",
    "build_series_answer",
    "build_series_answer_from_loaders",
    "compute_flow_checks",
    "compute_investment_checks",
    "compute_result_checks",
]

TREND_PART_SPARKLINE_MAX_YEARS = 10
_TRACKABLE_KINDS = frozenset({"root", "area", "group"})
_KIND_SLUG_OTHER_INCOME = "other-income"
_KIND_SLUG_TAXES = "taxes"
_ACTUAL_ROUNDING_TOLERANCE_EUR = 5

_TAX_OVERVIEW_SUBJECT_BY_CODE: Mapping[str, str] = {
    "grundsteuer_b": "property_tax_b",
    "gewerbesteuer": "trade_tax",
    "einkommensteuer_anteil": "income_tax",
    "umsatzsteuer_anteil": "turnover_tax",
    "schluesselzuweisungen": "key_grants",
    "kreisumlage": "district_levy",
    "gewerbesteuerumlage": "trade_tax_levy",
}
_MAIN_TAX_SUBJECTS: tuple[str, ...] = (
    "property_tax_b",
    "trade_tax",
    "income_tax",
    "turnover_tax",
)
_FINANCIAL_DIFF_FIELDS: tuple[str, ...] = (
    "investing_in",
    "investing_out",
    "investing",
    "borrowing",
    "repayment",
)
_RESULT_DIFF_MEASURES: tuple[str, ...] = ("income", "expenses", "result")

_DE_FOLD = str.maketrans(
    {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
        "Ä": "ae",
        "Ö": "oe",
        "Ü": "ue",
    }
)


def _de_sort_key(text: str) -> tuple[str, str]:
    folded = text.translate(_DE_FOLD).casefold()
    return (folded, text.casefold())


@dataclass(frozen=True)
class _LensIndex:
    lens: str
    root: Mapping[str, Any]
    by_id: Mapping[str, Mapping[str, Any]]
    children_by_parent: Mapping[str, tuple[Mapping[str, Any], ...]]
    unit_node_by_slug: Mapping[str, Mapping[str, Any]]
    graph: _LensGraph
    units_by_slug: Mapping[str, Any] | None = None
    units_with_own_result: frozenset[str] | None = None


def _index_lens_tree(
    tree: Mapping[str, Any] | None,
    *,
    units_by_slug: Mapping[str, Any] | None = None,
    units_with_own_result: frozenset[str] | None = None,
) -> _LensIndex | None:
    graph = build_lens_graph(tree)
    if graph is None:
        return None
    root = graph.by_id.get("root")
    if root is None:
        return None
    return _LensIndex(
        lens=graph.lens,
        root=root,
        by_id=graph.by_id,
        children_by_parent={k: tuple(v) for k, v in graph.children_by_parent.items()},
        unit_node_by_slug=graph.unit_node_by_slug,
        graph=graph,
        units_by_slug=units_by_slug,
        units_with_own_result=units_with_own_result,
    )


def _get_trail(index: _LensIndex, node_id: str) -> list[Mapping[str, Any]]:
    chain: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    cur = index.by_id.get(node_id)
    while cur is not None:
        cid = str(cur["id"])
        if cid in seen:
            break
        seen.add(cid)
        chain.append(cur)
        parent_id = cur.get("parent")
        cur = index.by_id.get(str(parent_id)) if parent_id is not None else None
    chain.reverse()
    return chain


def _has_children(index: _LensIndex | None, node_id: str) -> bool:
    if index is None:
        return False
    return bool(index.children_by_parent.get(node_id))


def _has_accounts_result(fy: Mapping[str, Any]) -> bool:
    acc = fy.get("accounts")
    if not isinstance(acc, Mapping):
        return False
    totals = acc.get("totals")
    if not isinstance(totals, Mapping):
        return False
    return any(totals.get(k) is not None for k in ("income", "expenses", "result"))


def _has_plan_actual_column(fy: Mapping[str, Any]) -> bool:
    best = fy.get("best")
    return isinstance(best, Mapping) and best.get("role") == "actual"


def _has_distinct_plan_root(fy: Mapping[str, Any]) -> bool:
    planned = fy.get("planned")
    if not isinstance(planned, Mapping):
        return False
    if _has_accounts_result(fy):
        return True
    best = fy.get("best")
    if not isinstance(best, Mapping):
        return False
    return int(best["plan_year"]) != int(planned["plan_year"]) or str(best["role"]) != str(
        planned["role"]
    )


def _has_distinct_plan_subpages(fy: Mapping[str, Any]) -> bool:
    planned = fy.get("planned")
    if not isinstance(planned, Mapping):
        return False
    best = fy.get("best")
    if not isinstance(best, Mapping):
        return False
    return int(best["plan_year"]) != int(planned["plan_year"]) or str(best["role"]) != str(
        planned["role"]
    )


def _has_distinct_investments_plan(fy: Mapping[str, Any]) -> bool:
    planned = fy.get("planned")
    if not isinstance(planned, Mapping):
        return False
    acc = fy.get("accounts")
    if _has_accounts_result(fy) or (isinstance(acc, Mapping) and acc.get("financial") is not None):
        return True
    best = fy.get("best")
    if not isinstance(best, Mapping):
        return False
    return int(best["plan_year"]) != int(planned["plan_year"]) or str(best["role"]) != str(
        planned["role"]
    )


def _navigable_years(budget: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return navigable fiscal years (status actual/plan), newest first."""
    years = [
        y
        for y in (budget.get("years") or ())
        if isinstance(y, Mapping) and y.get("status") in ("actual", "plan")
    ]
    years.sort(key=lambda y: int(y["fiscal_year"]), reverse=True)
    return years


def _planning_years(budget: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return financial-planning years (status planning), oldest first."""
    years = [
        y
        for y in (budget.get("years") or ())
        if isinstance(y, Mapping) and y.get("status") == "planning"
    ]
    years.sort(key=lambda y: int(y["fiscal_year"]))
    return years


def _get_col_figure(
    figures: Sequence[Mapping[str, Any]] | None, fiscal_year: int, role: str
) -> Mapping[str, Any] | None:
    if not figures:
        return None
    for fig in figures:
        if fig.get("fiscal_year") == fiscal_year and fig.get("role") == role:
            return fig
    return None


def _get_col_figure_idx(
    figures: Sequence[Mapping[str, Any]] | None, fiscal_year: int, role: str
) -> int:
    if not figures:
        return -1
    for i, fig in enumerate(figures):
        if fig.get("fiscal_year") == fiscal_year and fig.get("role") == role:
            return i
    return -1


def _get_col_financial(
    financial: Sequence[Mapping[str, Any]] | None, fiscal_year: int, role: str
) -> Mapping[str, Any] | None:
    if not financial:
        return None
    for entry in financial:
        if entry.get("fiscal_year") == fiscal_year and entry.get("role") == role:
            return entry
    return None


def _latest_supplement_number(supplements: Sequence[Mapping[str, Any]] | None) -> int | None:
    if not supplements:
        return None
    best: int | None = None
    for s in supplements:
        n = s.get("number")
        if isinstance(n, int) and (best is None or n > best):
            best = n
    return best


def _node_column_result_held_back_tables(
    doc: Mapping[str, Any] | None,
    index: _LensIndex | None,
    node_id: str,
    budget: Mapping[str, Any],
    plan_year: int,
    fiscal_year: int,
    role: str,
) -> list[dict[str, Any]]:
    hb = node_held_back_tables(
        doc,
        None if index is None else index.graph,
        node_id,
        budget=budget,
        plan_year=plan_year,
        fiscal_year=fiscal_year,
        role=role,
        units_by_slug=None if index is None else index.units_by_slug,
    )
    return list(hb["result_tables"])


def _node_column_result_held_back_count(
    doc: Mapping[str, Any] | None,
    index: _LensIndex | None,
    node_id: str,
    budget: Mapping[str, Any],
    plan_year: int,
    fiscal_year: int,
    role: str,
) -> int:
    hb = node_held_back_tables(
        doc,
        None if index is None else index.graph,
        node_id,
        budget=budget,
        plan_year=plan_year,
        fiscal_year=fiscal_year,
        role=role,
        units_by_slug=None if index is None else index.units_by_slug,
    )
    return int(hb["result_count"])


def _doc_corrections(doc: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(doc, Mapping):
        return []
    raw = doc.get("corrections")
    if not isinstance(raw, Sequence):
        return []
    return [dict(c) for c in raw if isinstance(c, Mapping)]


def _node_result_corrections(
    doc: Mapping[str, Any] | None,
    index: _LensIndex | None,
    node_id: str,
    fiscal_year: int,
    role: str,
    total: str | None = None,
    *,
    profile: StateProfile,
) -> list[dict[str, Any]]:
    direct, desc, _ = scope_node_result_corrections(
        _doc_corrections(doc),
        None if index is None else index.graph,
        node_id,
        fiscal_year=fiscal_year,
        role=role,
        profile=profile,
        total=total,
        include_moved_away_refile_on_unit=True,
        units_with_own_result=None if index is None else index.units_with_own_result,
    )
    return [*direct, *desc]


def _accounts_result_corrections(
    doc: Mapping[str, Any] | None,
    fiscal_year: int,
    total: str | None = None,
    *,
    profile: StateProfile,
) -> list[dict[str, Any]]:
    return [
        c
        for c in _doc_corrections(doc)
        if c.get("statement") == "result"
        and not is_unused_row_correction(c, profile=profile)
        and c.get("kind") != "refile"
        and correction_touches_column(c, fiscal_year, "actual")
        and (total is None or correction_affects_total(c, total))
    ]


def _descendant_corrected_unit_slugs(
    doc: Mapping[str, Any] | None,
    index: _LensIndex | None,
    node_id: str,
    fiscal_year: int,
    role: str,
    *,
    profile: StateProfile,
) -> list[str]:
    if index is None:
        return []
    _, _, slugs = scope_node_result_corrections(
        _doc_corrections(doc),
        index.graph,
        node_id,
        fiscal_year=fiscal_year,
        role=role,
        profile=profile,
        units_with_own_result=index.units_with_own_result,
    )
    return slugs


def _find_plan_basis_column(
    columns: Sequence[Mapping[str, Any]], target_year: int, basis: str
) -> Mapping[str, Any] | None:
    if basis == "actual":
        return next(
            (
                c
                for c in columns
                if c.get("fiscal_year") == target_year and c.get("role") == "actual"
            ),
            None,
        )
    plan_col = next(
        (c for c in columns if c.get("fiscal_year") == target_year and c.get("role") == "plan"),
        None,
    )
    if plan_col is not None:
        return plan_col
    return next(
        (
            c
            for c in columns
            if c.get("fiscal_year") == target_year and c.get("role") == "previous_plan"
        ),
        None,
    )


def _sort_children_by_expenses(
    children: Sequence[Mapping[str, Any]], fiscal_year: int, role: str
) -> list[Mapping[str, Any]]:
    def _key(node: Mapping[str, Any]) -> tuple[int, int, tuple[str, str]]:
        fig = _get_col_figure(node.get("figures"), fiscal_year, role)
        exp = fig.get("expenses") if fig is not None else None
        if exp is None:
            return (1, 0, _de_sort_key(str(node.get("label") or "")))
        return (0, -int(exp), _de_sort_key(str(node.get("label") or "")))

    return sorted(children, key=_key)


def _is_other_income_kind(kind: Mapping[str, Any]) -> bool:
    return kind.get("block") == "ordinary_income" and kind.get("slug_en") == _KIND_SLUG_OTHER_INCOME


def _sort_income_kinds(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        items,
        key=lambda item: (
            1 if _is_other_income_kind(item) else 0,
            -int(item["amount_eur"]),
            int(item["row"]),
        ),
    )


def _kind_meta(kind: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "row": int(kind["row"]),
        "label": str(kind["label"]),
        "block": str(kind["block"]),
        "plain_de": kind.get("plain_de"),
        "plain_en": kind.get("plain_en"),
        "slug_de": kind.get("slug_de"),
        "slug_en": kind.get("slug_en"),
    }


# ---------------------------------------------------------------------------
# Money Flow (plan & accounts) + release-time flow checks
# ---------------------------------------------------------------------------


def _find_printed_whole_nodes(dept_index: _LensIndex | None) -> list[Mapping[str, Any]]:
    """Walk the single-child whole-budget unit chain directly below ``dept_index.root``."""
    if dept_index is None or dept_index.lens != "department":
        return []
    nodes: list[Mapping[str, Any]] = []
    current = dept_index.root
    while True:
        children = dept_index.children_by_parent.get(str(current["id"]), ())
        if len(children) != 1 or children[0].get("kind") != "unit":
            break
        nodes.append(children[0])
        current = children[0]
    return nodes


def _compute_whole_budget_result_diffs(
    dept_index: _LensIndex | None,
    fiscal_year: int,
    role: str,
) -> list[dict[str, Any]]:
    """Compare unit-sum root result totals against printed overall plan totals."""
    if dept_index is None:
        return []
    root_fig = _get_col_figure(dept_index.root.get("figures"), fiscal_year, role)
    if root_fig is None:
        return []
    printed_nodes = _find_printed_whole_nodes(dept_index)
    if not printed_nodes:
        return []
    tolerance = _ACTUAL_ROUNDING_TOLERANCE_EUR if role == "actual" else 0
    diffs: list[dict[str, Any]] = []
    for measure in _RESULT_DIFF_MEASURES:
        units_raw = root_fig.get(measure)
        if units_raw is None:
            continue
        units_val = int(units_raw)
        for node in printed_nodes:
            cand_fig = _get_col_figure(node.get("figures"), fiscal_year, role)
            cand_raw = cand_fig.get(measure) if cand_fig is not None else None
            if cand_raw is None:
                continue
            cand_val = int(cand_raw)
            delta = abs(cand_val - units_val)
            if delta > tolerance:
                diffs.append(
                    {
                        "measure": measure,
                        "units_eur": units_val,
                        "printed_eur": cand_val,
                        "diff_eur": delta,
                    }
                )
                break
    return diffs


def _compute_whole_budget_financial_diffs(
    dept_index: _LensIndex | None,
    fiscal_year: int,
    role: str,
) -> list[dict[str, Any]]:
    """Compare unit-sum root financial figures against printed overall financial plan."""
    if dept_index is None:
        return []
    root_fin = _get_col_financial(dept_index.root.get("financial"), fiscal_year, role)
    overall_fins = [
        fin
        for node in _find_printed_whole_nodes(dept_index)
        if (fin := _get_col_financial(node.get("financial"), fiscal_year, role)) is not None
    ]
    if not overall_fins:
        return []
    tolerance = _ACTUAL_ROUNDING_TOLERANCE_EUR if role == "actual" else 0
    diffs: list[dict[str, Any]] = []
    for overall_fin in overall_fins:
        candidate_diffs: list[dict[str, Any]] = []
        for field_name in _FINANCIAL_DIFF_FIELDS:
            printed_raw = overall_fin.get(field_name)
            if printed_raw is None:
                continue
            printed_val = int(printed_raw)
            units_raw = root_fin.get(field_name) if root_fin is not None else None
            if units_raw is None:
                if printed_val != 0:
                    candidate_diffs.append(
                        {
                            "field": field_name,
                            "units_eur": None,
                            "printed_eur": printed_val,
                            "diff_eur": abs(printed_val),
                        }
                    )
                continue
            units_val = int(units_raw)
            delta = abs(printed_val - units_val)
            if delta > tolerance:
                candidate_diffs.append(
                    {
                        "field": field_name,
                        "units_eur": units_val,
                        "printed_eur": printed_val,
                        "diff_eur": delta,
                    }
                )
        if candidate_diffs:
            diffs = candidate_diffs
            break
    # Drop the derived investing balance when an investing inflow/outflow diff already explains it.
    has_investing_flow_diff = any(d["field"] in ("investing_in", "investing_out") for d in diffs)
    if has_investing_flow_diff:
        diffs = [d for d in diffs if d["field"] != "investing"]
    return diffs


def _evaluate_plan_flow(
    index: _LensIndex | None,
    *,
    fiscal_year: int,
    source_plan_year: int,
    role: str,
    held_back_count: int = 0,
    held_back_tables: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Extract and strictly reconcile a plan's money flow to the euro."""
    fig_kind = figure_kind_for_column("budget_plan", role)
    hb_tables = [dict(t) for t in held_back_tables]

    def _fail(
        status: str,
        *,
        root_income: int | None = None,
        income_sum: int | None = None,
        root_expenses: int | None = None,
        expenses_sum: int | None = None,
    ) -> dict[str, Any]:
        return {
            "source_kind": "plan",
            "source_plan_year": source_plan_year,
            "column_role": role,
            "figure_kind": fig_kind,
            "held_back_count": held_back_count,
            "held_back_tables": hb_tables,
            "available": False,
            "check": {
                "status": status,
                "root_income_eur": root_income,
                "income_sum_eur": income_sum,
                "income_gap_eur": (
                    root_income - income_sum
                    if root_income is not None and income_sum is not None
                    else None
                ),
                "income_tolerance_eur": 0,
                "root_expenses_eur": root_expenses,
                "expenses_sum_eur": expenses_sum,
                "expenses_gap_eur": (
                    root_expenses - expenses_sum
                    if root_expenses is not None and expenses_sum is not None
                    else None
                ),
                "expenses_tolerance_eur": 0,
            },
            "root_income_eur": root_income,
            "root_expenses_eur": root_expenses,
            "root_result_eur": None,
            "income_sum_eur": income_sum,
            "expenses_sum_eur": expenses_sum,
            "side_total_eur": None,
            "shortfall_eur": None,
            "surplus_eur": None,
            "left_items": [],
            "zero_income_items": [],
            "unreported_income_items": [],
            "right_areas": [],
            "zero_areas": [],
            "unreported_areas": [],
            "right_expense_kinds": [],
            "zero_expense_kinds": [],
            "unreported_expense_kinds": [],
        }

    if index is None:
        return _fail("no_figures")
    root = index.root
    figures = root.get("figures") or ()
    col_idx = _get_col_figure_idx(figures, fiscal_year, role)
    if col_idx == -1:
        return _fail("no_figures")
    root_fig = figures[col_idx]
    root_income_raw = root_fig.get("income")
    root_expenses_raw = root_fig.get("expenses")
    if root_income_raw is None or root_expenses_raw is None:
        return _fail("no_figures")
    root_income = int(root_income_raw)
    root_expenses = int(root_expenses_raw)
    side_total = max(root_income, root_expenses)
    if root_income < 0 or root_expenses < 0 or side_total <= 0:
        return _fail("non_positive", root_income=root_income, root_expenses=root_expenses)

    kinds = root.get("kinds") or ()
    income_kinds = sorted(
        (k for k in kinds if k.get("block") == "ordinary_income" and int(k.get("sign") or 0) == 1),
        key=lambda k: int(k["row"]),
    )
    if not income_kinds:
        return _fail("no_kinds", root_income=root_income, root_expenses=root_expenses)

    left_items: list[dict[str, Any]] = []
    zero_income_items: list[dict[str, Any]] = []
    unreported_income_items: list[dict[str, Any]] = []
    income_sum = 0
    for kind in income_kinds:
        meta = _kind_meta(kind)
        amts = kind.get("amounts") or ()
        amt = amts[col_idx] if col_idx < len(amts) else None
        if amt is None:
            unreported_income_items.append(meta)
            continue
        amt_int = int(amt)
        if amt_int < 0:
            return _fail(
                "mismatch",
                root_income=root_income,
                income_sum=income_sum,
                root_expenses=root_expenses,
            )
        if amt_int == 0:
            zero_income_items.append({**meta, "amount_eur": 0})
            continue
        income_sum += amt_int
        left_items.append({**meta, "amount_eur": amt_int})

    if len(unreported_income_items) == len(income_kinds):
        return _fail("no_kinds", root_income=root_income, root_expenses=root_expenses)
    if income_sum != root_income:
        return _fail(
            "mismatch",
            root_income=root_income,
            income_sum=income_sum,
            root_expenses=root_expenses,
        )

    sorted_left = _sort_income_kinds(left_items)
    children = _sort_children_by_expenses(
        index.children_by_parent.get(str(root["id"]), ()), fiscal_year, role
    )
    right_areas: list[dict[str, Any]] = []
    zero_areas: list[dict[str, Any]] = []
    unreported_areas: list[str] = []
    areas_sum = 0
    for child in children:
        cid = str(child["id"])
        child_fig = _get_col_figure(child.get("figures"), fiscal_year, role)
        exp = child_fig.get("expenses") if child_fig is not None else None
        if exp is None:
            unreported_areas.append(cid)
            continue
        exp_int = int(exp)
        if exp_int < 0:
            return _fail(
                "mismatch",
                root_income=root_income,
                income_sum=income_sum,
                root_expenses=root_expenses,
                expenses_sum=areas_sum,
            )
        own_inc = child_fig.get("income") if child_fig is not None else None
        own_inc_int = int(own_inc) if own_inc is not None else None
        gen_funds = max(0, exp_int - own_inc_int) if own_inc_int is not None else None
        entry = {
            "id": cid,
            "amount_eur": exp_int,
            "own_income_eur": own_inc_int,
            "general_funds_eur": gen_funds,
        }
        if exp_int == 0:
            zero_areas.append(entry)
            continue
        areas_sum += exp_int
        right_areas.append(entry)

    if areas_sum != root_expenses:
        return _fail(
            "mismatch",
            root_income=root_income,
            income_sum=income_sum,
            root_expenses=root_expenses,
            expenses_sum=areas_sum,
        )

    shortfall = root_expenses - root_income if root_expenses > root_income else 0
    surplus = root_income - root_expenses if root_income > root_expenses else 0
    root_result = root_fig.get("result")
    return {
        "source_kind": "plan",
        "source_plan_year": source_plan_year,
        "column_role": role,
        "figure_kind": fig_kind,
        "held_back_count": held_back_count,
        "held_back_tables": hb_tables,
        "available": True,
        "check": {
            "status": "ok",
            "root_income_eur": root_income,
            "income_sum_eur": income_sum,
            "income_gap_eur": 0,
            "income_tolerance_eur": 0,
            "root_expenses_eur": root_expenses,
            "expenses_sum_eur": areas_sum,
            "expenses_gap_eur": 0,
            "expenses_tolerance_eur": 0,
        },
        "root_income_eur": root_income,
        "root_expenses_eur": root_expenses,
        "root_result_eur": int(root_result) if root_result is not None else None,
        "income_sum_eur": income_sum,
        "expenses_sum_eur": areas_sum,
        "side_total_eur": side_total,
        "shortfall_eur": shortfall,
        "surplus_eur": surplus,
        "left_items": sorted_left,
        "zero_income_items": zero_income_items,
        "unreported_income_items": unreported_income_items,
        "right_areas": right_areas,
        "zero_areas": zero_areas,
        "unreported_areas": unreported_areas,
        "right_expense_kinds": [],
        "zero_expense_kinds": [],
        "unreported_expense_kinds": [],
    }


def _evaluate_accounts_flow(
    accounts: Mapping[str, Any] | None,
    summary: Mapping[str, Any] | None,
    *,
    fiscal_year: int,
) -> dict[str, Any]:
    """Extract and reconcile an annual accounts document's money flow within rounding tolerance."""

    def _fail(
        status: str,
        *,
        root_income: int | None = None,
        income_sum: int | None = None,
        income_tol: int = 0,
        root_expenses: int | None = None,
        expenses_sum: int | None = None,
        expense_tol: int = 0,
    ) -> dict[str, Any]:
        return {
            "source_kind": "accounts",
            "source_plan_year": fiscal_year,
            "column_role": "actual",
            "figure_kind": "annual_accounts",
            "held_back_count": 0,
            "held_back_tables": [],
            "available": False,
            "check": {
                "status": status,
                "root_income_eur": root_income,
                "income_sum_eur": income_sum,
                "income_gap_eur": (
                    root_income - income_sum
                    if root_income is not None and income_sum is not None
                    else None
                ),
                "income_tolerance_eur": income_tol,
                "root_expenses_eur": root_expenses,
                "expenses_sum_eur": expenses_sum,
                "expenses_gap_eur": (
                    root_expenses - expenses_sum
                    if root_expenses is not None and expenses_sum is not None
                    else None
                ),
                "expenses_tolerance_eur": expense_tol,
            },
            "root_income_eur": root_income,
            "root_expenses_eur": root_expenses,
            "root_result_eur": None,
            "income_sum_eur": income_sum,
            "expenses_sum_eur": expenses_sum,
            "side_total_eur": None,
            "shortfall_eur": None,
            "surplus_eur": None,
            "left_items": [],
            "zero_income_items": [],
            "unreported_income_items": [],
            "right_areas": [],
            "zero_areas": [],
            "unreported_areas": [],
            "right_expense_kinds": [],
            "zero_expense_kinds": [],
            "unreported_expense_kinds": [],
        }

    if not isinstance(accounts, Mapping) or not isinstance(summary, Mapping):
        return _fail("no_figures")
    cols = accounts.get("columns") or ()
    col_idx = next(
        (
            i
            for i, c in enumerate(cols)
            if c.get("fiscal_year") == accounts.get("fiscal_year") and c.get("role") == "actual"
        ),
        -1,
    )
    if col_idx == -1:
        return _fail("no_figures")
    totals = summary.get("totals") or {}
    printed_income_raw = totals.get("income")
    printed_expenses_raw = totals.get("expenses")
    if printed_income_raw is None or printed_expenses_raw is None:
        return _fail("no_figures")
    printed_income = int(printed_income_raw)
    printed_expenses = int(printed_expenses_raw)
    if printed_income < 0 or printed_expenses < 0 or max(printed_income, printed_expenses) <= 0:
        return _fail("non_positive", root_income=printed_income, root_expenses=printed_expenses)

    result_rows = accounts.get("result") or ()
    if not result_rows:
        return _fail("no_kinds", root_income=printed_income, root_expenses=printed_expenses)
    income_kinds = sorted(
        (
            k
            for k in result_rows
            if k.get("block") == "ordinary_income" and int(k.get("sign") or 0) == 1
        ),
        key=lambda k: int(k["row"]),
    )
    expense_kinds = sorted(
        (
            k
            for k in result_rows
            if k.get("block") == "ordinary_expenses" and int(k.get("sign") or 0) == -1
        ),
        key=lambda k: int(k["row"]),
    )
    if not income_kinds or not expense_kinds:
        return _fail("no_kinds", root_income=printed_income, root_expenses=printed_expenses)

    left_items: list[dict[str, Any]] = []
    zero_income_items: list[dict[str, Any]] = []
    unreported_income_items: list[dict[str, Any]] = []
    income_sum = 0
    income_non_null = 0
    for kind in income_kinds:
        meta = _kind_meta(kind)
        amts = kind.get("amounts") or ()
        amt = amts[col_idx] if col_idx < len(amts) else None
        if amt is None:
            unreported_income_items.append(meta)
            continue
        income_non_null += 1
        amt_int = int(amt)
        if amt_int < 0:
            return _fail(
                "mismatch",
                root_income=printed_income,
                income_sum=income_sum,
                income_tol=(income_non_null + 1) // 2,
                root_expenses=printed_expenses,
            )
        if amt_int == 0:
            zero_income_items.append({**meta, "amount_eur": 0})
            continue
        income_sum += amt_int
        left_items.append({**meta, "amount_eur": amt_int})

    if len(unreported_income_items) == len(income_kinds):
        return _fail("no_kinds", root_income=printed_income, root_expenses=printed_expenses)

    right_expense_kinds: list[dict[str, Any]] = []
    zero_expense_kinds: list[dict[str, Any]] = []
    unreported_expense_kinds: list[dict[str, Any]] = []
    expenses_sum = 0
    expense_non_null = 0
    for kind in expense_kinds:
        meta = _kind_meta(kind)
        amts = kind.get("amounts") or ()
        amt = amts[col_idx] if col_idx < len(amts) else None
        if amt is None:
            unreported_expense_kinds.append(meta)
            continue
        expense_non_null += 1
        amt_int = int(amt)
        if amt_int < 0:
            return _fail(
                "mismatch",
                root_income=printed_income,
                income_sum=income_sum,
                income_tol=(income_non_null + 1) // 2,
                root_expenses=printed_expenses,
                expenses_sum=expenses_sum,
                expense_tol=(expense_non_null + 1) // 2,
            )
        if amt_int == 0:
            zero_expense_kinds.append({**meta, "amount_eur": 0})
            continue
        expenses_sum += amt_int
        right_expense_kinds.append({**meta, "amount_eur": amt_int})

    if len(unreported_expense_kinds) == len(expense_kinds):
        return _fail("no_kinds", root_income=printed_income, root_expenses=printed_expenses)

    income_tol = (income_non_null + 1) // 2
    expense_tol = (expense_non_null + 1) // 2
    if (
        abs(income_sum - printed_income) > income_tol
        or abs(expenses_sum - printed_expenses) > expense_tol
    ):
        return _fail(
            "mismatch",
            root_income=printed_income,
            income_sum=income_sum,
            income_tol=income_tol,
            root_expenses=printed_expenses,
            expenses_sum=expenses_sum,
            expense_tol=expense_tol,
        )

    side_total = max(income_sum, expenses_sum)
    if side_total <= 0:
        return _fail(
            "non_positive",
            root_income=printed_income,
            income_sum=income_sum,
            income_tol=income_tol,
            root_expenses=printed_expenses,
            expenses_sum=expenses_sum,
            expense_tol=expense_tol,
        )

    sorted_left = _sort_income_kinds(left_items)
    right_expense_kinds.sort(key=lambda item: (-int(item["amount_eur"]), int(item["row"])))
    shortfall = expenses_sum - income_sum if expenses_sum > income_sum else 0
    surplus = income_sum - expenses_sum if income_sum > expenses_sum else 0
    root_result = totals.get("result")
    return {
        "source_kind": "accounts",
        "source_plan_year": fiscal_year,
        "column_role": "actual",
        "figure_kind": "annual_accounts",
        "held_back_count": 0,
        "held_back_tables": [],
        "available": True,
        "check": {
            "status": "ok",
            "root_income_eur": printed_income,
            "income_sum_eur": income_sum,
            "income_gap_eur": printed_income - income_sum,
            "income_tolerance_eur": income_tol,
            "root_expenses_eur": printed_expenses,
            "expenses_sum_eur": expenses_sum,
            "expenses_gap_eur": printed_expenses - expenses_sum,
            "expenses_tolerance_eur": expense_tol,
        },
        "root_income_eur": printed_income,
        "root_expenses_eur": printed_expenses,
        "root_result_eur": int(root_result) if root_result is not None else None,
        "income_sum_eur": income_sum,
        "expenses_sum_eur": expenses_sum,
        "side_total_eur": side_total,
        "shortfall_eur": shortfall,
        "surplus_eur": surplus,
        "left_items": sorted_left,
        "zero_income_items": zero_income_items,
        "unreported_income_items": unreported_income_items,
        "right_areas": [],
        "zero_areas": [],
        "unreported_areas": [],
        "right_expense_kinds": right_expense_kinds,
        "zero_expense_kinds": zero_expense_kinds,
        "unreported_expense_kinds": unreported_expense_kinds,
    }


def _apply_stored_flow_check(
    view: dict[str, Any],
    *,
    release_label: str,
    fiscal_year: int,
    view_basis: str,
    stored_checks: Mapping[tuple[int, str], FlowCheckRow],
    require_stored: bool,
) -> dict[str, Any]:
    stored = stored_checks.get((fiscal_year, view_basis))
    if stored is None:
        if require_stored:
            msg = (
                f"Release {release_label!r} predates published.haushalt_flow_check "
                f"(missing {fiscal_year}/{view_basis}). Run `haushalt release` and "
                "`haushalt freeze` again."
            )
            raise ValueError(msg)
        return view
    out = dict(view)
    out["check"] = {
        "status": stored.status,
        "root_income_eur": stored.root_income_eur,
        "income_sum_eur": stored.income_sum_eur,
        "income_gap_eur": stored.income_gap_eur,
        "income_tolerance_eur": stored.income_tolerance_eur,
        "root_expenses_eur": stored.root_expenses_eur,
        "expenses_sum_eur": stored.expenses_sum_eur,
        "expenses_gap_eur": stored.expenses_gap_eur,
        "expenses_tolerance_eur": stored.expenses_tolerance_eur,
    }
    out["available"] = stored.status == "ok"
    return out


def _plan_flow_held_back_count(
    budget: Mapping[str, Any] | None,
    plans_by_year: Mapping[int, Mapping[str, Any]] | None,
    plan_year: int,
    fiscal_year: int,
    role: str,
) -> int:
    if budget is None or plans_by_year is None:
        return 0
    plan = plans_by_year.get(plan_year)
    doc = plan.get("document") if isinstance(plan, Mapping) else None
    return _node_column_result_held_back_count(
        doc, None, "root", budget, plan_year, fiscal_year, role
    )


def _plan_flow_held_back_tables(
    budget: Mapping[str, Any] | None,
    plans_by_year: Mapping[int, Mapping[str, Any]] | None,
    plan_year: int,
    fiscal_year: int,
    role: str,
) -> list[dict[str, Any]]:
    if budget is None or plans_by_year is None:
        return []
    plan = plans_by_year.get(plan_year)
    doc = plan.get("document") if isinstance(plan, Mapping) else None
    return _node_column_result_held_back_tables(
        doc, None, "root", budget, plan_year, fiscal_year, role
    )


def build_flow_answer_from_loaders(
    *,
    release: Mapping[str, Any],
    area: Mapping[str, Any],
    fiscal_year: int,
    fy_entry: Mapping[str, Any],
    accounts_payload: Mapping[str, Any] | None,
    load_task_lens: Callable[[int], Mapping[str, Any] | None],
    budget: Mapping[str, Any] | None = None,
    plans_by_year: Mapping[int, Mapping[str, Any]] | None = None,
    stored_checks: Mapping[tuple[int, str], FlowCheckRow] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Build ``MoneyFlow`` payload for ``GET /v1/budget/{ars}/flow/{fiscal_year}``."""
    checks_map = stored_checks or {}
    rel_label = str(release.get("label") or "")

    if _has_accounts_result(fy_entry) and fy_entry.get("accounts") is not None:
        default_view = _evaluate_accounts_flow(
            accounts_payload, fy_entry.get("accounts"), fiscal_year=fiscal_year
        )
    else:
        best = fy_entry["best"]
        best_py = int(best["plan_year"])
        best_role = str(best["role"])
        default_view = _evaluate_plan_flow(
            _index_lens_tree(load_task_lens(best_py)),
            fiscal_year=fiscal_year,
            source_plan_year=best_py,
            role=best_role,
            held_back_count=_plan_flow_held_back_count(
                budget, plans_by_year, best_py, fiscal_year, best_role
            ),
            held_back_tables=_plan_flow_held_back_tables(
                budget, plans_by_year, best_py, fiscal_year, best_role
            ),
        )
    default_view = _apply_stored_flow_check(
        default_view,
        release_label=rel_label,
        fiscal_year=fiscal_year,
        view_basis="default",
        stored_checks=checks_map,
        require_stored=require_stored_checks,
    )

    planned_view: dict[str, Any] | None = None
    if _has_distinct_plan_root(fy_entry):
        planned = fy_entry["planned"]
        p_py = int(planned["plan_year"])
        p_role = str(planned["role"])
        planned_view = _evaluate_plan_flow(
            _index_lens_tree(load_task_lens(p_py)),
            fiscal_year=fiscal_year,
            source_plan_year=p_py,
            role=p_role,
            held_back_count=_plan_flow_held_back_count(
                budget, plans_by_year, p_py, fiscal_year, p_role
            ),
            held_back_tables=_plan_flow_held_back_tables(
                budget, plans_by_year, p_py, fiscal_year, p_role
            ),
        )
        planned_view = _apply_stored_flow_check(
            planned_view,
            release_label=rel_label,
            fiscal_year=fiscal_year,
            view_basis="planned",
            stored_checks=checks_map,
            require_stored=require_stored_checks,
        )

    return {
        "release": dict(release),
        "area": dict(area),
        "fiscal_year": fiscal_year,
        "default": default_view,
        "planned": planned_view,
    }


# ---------------------------------------------------------------------------
# Investments (root financial resolution + leaf units sum vs root check)
# ---------------------------------------------------------------------------


def _read_unit_investing_out(node: Mapping[str, Any], fiscal_year: int, role: str) -> int | None:
    fin_list = node.get("financial") or ()
    direct = _get_col_financial(fin_list, fiscal_year, role)
    if direct is not None and direct.get("investing_out") is not None:
        return int(direct["investing_out"])
    fin_kinds = node.get("financial_kinds") or ()
    if not fin_list or not fin_kinds:
        return None
    idx = next(
        (
            i
            for i, f in enumerate(fin_list)
            if f.get("fiscal_year") == fiscal_year and f.get("role") == role
        ),
        -1,
    )
    if idx < 0:
        return None
    total = 0
    found = False
    for kind in fin_kinds:
        if kind.get("block") != "investing_out":
            continue
        amts = kind.get("amounts") or ()
        val = amts[idx] if idx < len(amts) else None
        if val is None:
            continue
        total += int(val)
        found = True
    return total if found else None


def _resolve_root_financial(
    fy_entry: Mapping[str, Any],
    view: str,
    root_node: Mapping[str, Any] | None,
    fiscal_year: int,
    role: str,
) -> tuple[dict[str, Any] | None, str, bool]:
    """Return ``(figures, source_kind, is_actual)`` matching ``resolveRootFinancial``."""
    if view == "default" and fy_entry.get("status") == "actual":
        acc = fy_entry.get("accounts")
        if isinstance(acc, Mapping) and acc.get("financial") is not None:
            return (dict(acc["financial"]), "accounts", True)
        if _has_plan_actual_column(fy_entry):
            fig = _get_col_financial(
                root_node.get("financial") if root_node is not None else None,
                fiscal_year,
                role,
            )
            return (dict(fig) if fig is not None else None, "plan", True)
        if _has_accounts_result(fy_entry):
            return (None, "accounts_held_back", True)
    fig = _get_col_financial(
        root_node.get("financial") if root_node is not None else None,
        fiscal_year,
        role,
    )
    return (dict(fig) if fig is not None else None, "plan", False)


def _evaluate_investments_view(
    fy_entry: Mapping[str, Any],
    *,
    view: str,
    fiscal_year: int,
    load_task_lens: Callable[[int], Mapping[str, Any] | None],
    load_dept_lens: Callable[[int], Mapping[str, Any] | None] | None = None,
) -> dict[str, Any]:
    src = fy_entry["planned"] if view == "planned" else fy_entry["best"]
    src_py = int(src["plan_year"])
    src_role = str(src["role"])
    index = _index_lens_tree(load_task_lens(src_py))
    root_node = index.root if index is not None else None

    figures, source_kind, is_actual = _resolve_root_financial(
        fy_entry, view, root_node, fiscal_year, src_role
    )
    whole_budget_financial_diffs = (
        _compute_whole_budget_financial_diffs(
            _index_lens_tree(load_dept_lens(src_py)), fiscal_year, src_role
        )
        if source_kind == "plan" and load_dept_lens is not None
        else []
    )
    root_total: int | None = (
        int(figures["investing_out"])
        if figures is not None and figures.get("investing_out") is not None
        else None
    )

    if source_kind == "plan":
        has_units = index is not None
        is_accounts_fallback = False
        is_provisional_plan = is_actual
        units_plan_year: int | None = src_py
        units_role: str | None = src_role
    elif source_kind == "accounts" and _has_plan_actual_column(fy_entry):
        has_units = index is not None
        is_accounts_fallback = True
        is_provisional_plan = True
        units_plan_year = src_py
        units_role = str(fy_entry["best"]["role"])
    else:
        has_units = False
        is_accounts_fallback = False
        is_provisional_plan = False
        units_plan_year = None
        units_role = None

    view_figure_kind = (
        "annual_accounts"
        if source_kind in ("accounts", "accounts_held_back")
        else figure_kind_for_column("budget_plan", src_role)
    )
    units_figure_kind = (
        None if units_role is None else figure_kind_for_column("budget_plan", units_role)
    )

    if not has_units or index is None or units_role is None:
        return {
            "source_kind": source_kind,
            "source_plan_year": units_plan_year,
            "column_role": units_role,
            "figure_kind": view_figure_kind,
            "units_figure_kind": units_figure_kind,
            "is_actual": is_actual,
            "is_accounts_fallback": is_accounts_fallback,
            "is_provisional_plan": is_provisional_plan,
            "figures": figures,
            "has_units_breakdown": False,
            "units": [],
            "display_sum_eur": 0,
            "check": {
                "status": "unverified",
                "units_sum_eur": None,
                "root_total_eur": root_total,
                "undistributed_eur": None,
                "gap_eur": None,
                "unit_count": 0,
            },
            "whole_budget_financial_diffs": whole_budget_financial_diffs,
        }

    raw_units: list[dict[str, Any]] = []
    for node in index.by_id.values():
        if node.get("kind") != "unit":
            continue
        if _has_children(index, str(node["id"])):
            continue
        amt = _read_unit_investing_out(node, fiscal_year, units_role)
        if amt is None or amt <= 0:
            continue
        trail = _get_trail(index, str(node["id"]))
        area = next((step for step in trail if step.get("kind") == "area"), None)
        unit_ref = node.get("unit")
        raw_units.append(
            {
                "id": str(node["id"]),
                "slug": str(unit_ref["slug"])
                if isinstance(unit_ref, Mapping) and unit_ref.get("slug")
                else None,
                "label": normalize_printed_label(str(node.get("label") or "")),
                "area_id": str(area["id"]) if area is not None else None,
                "area_code": str(area["code"])
                if area is not None and area.get("code") is not None
                else None,
                "area_label": normalize_printed_label(str(area["label"]))
                if area is not None
                else None,
                "amount_eur": amt,
                "is_undistributed": False,
            }
        )

    unit_count = len(raw_units)
    units_sum = sum(int(item["amount_eur"]) for item in raw_units)
    display_sum = units_sum
    undistributed_eur: int | None = None

    if (
        not is_accounts_fallback
        and root_total is not None
        and root_total > units_sum
        and units_sum > 0
    ):
        undistributed_eur = root_total - units_sum
        raw_units.append(
            {
                "id": "undistributed",
                "slug": None,
                "label": None,
                "area_id": None,
                "area_code": None,
                "area_label": None,
                "amount_eur": undistributed_eur,
                "is_undistributed": True,
            }
        )
        display_sum = root_total
        status = "undistributed"
    elif (
        not is_accounts_fallback
        and root_total is not None
        and units_sum > 0
        and root_total < units_sum
    ):
        status = "exceeds_root"
    elif (
        is_accounts_fallback
        and root_total is not None
        and units_sum > 0
        and root_total != units_sum
    ):
        status = "accounts_diff"
    elif root_total is not None and root_total == units_sum:
        status = "exact"
    else:
        status = "unverified"

    gap_eur: int | None = None
    if root_total is not None and (units_sum > 0 or root_total == 0):
        gap_eur = root_total - units_sum

    raw_units.sort(
        key=lambda item: (
            -int(item["amount_eur"]),
            1 if item["is_undistributed"] else 0,
            _de_sort_key(str(item["label"] or "")),
        )
    )

    share_base = root_total if (root_total is not None and root_total > 0) else display_sum
    units_out = [
        {
            **item,
            "share": float(item["amount_eur"]) / float(share_base) if share_base > 0 else 0.0,
        }
        for item in raw_units
    ]

    return {
        "source_kind": source_kind,
        "source_plan_year": units_plan_year,
        "column_role": units_role,
        "figure_kind": view_figure_kind,
        "units_figure_kind": units_figure_kind,
        "is_actual": is_actual,
        "is_accounts_fallback": is_accounts_fallback,
        "is_provisional_plan": is_provisional_plan,
        "figures": figures,
        "has_units_breakdown": True,
        "units": units_out,
        "display_sum_eur": display_sum,
        "check": {
            "status": status,
            "units_sum_eur": units_sum,
            "root_total_eur": root_total,
            "undistributed_eur": undistributed_eur,
            "gap_eur": gap_eur,
            "unit_count": unit_count,
        },
        "whole_budget_financial_diffs": whole_budget_financial_diffs,
    }


def _apply_stored_investment_check(
    view: dict[str, Any],
    *,
    release_label: str,
    fiscal_year: int,
    view_basis: str,
    stored_checks: Mapping[tuple[int, str], InvestmentCheckRow],
    require_stored: bool,
) -> dict[str, Any]:
    stored = stored_checks.get((fiscal_year, view_basis))
    if stored is None:
        if require_stored:
            msg = (
                f"Release {release_label!r} predates published.haushalt_investment_check "
                f"(missing {fiscal_year}/{view_basis}). Run `haushalt release` and "
                "`haushalt freeze` again."
            )
            raise ValueError(msg)
        return view
    out = dict(view)
    out["check"] = {
        "status": stored.status,
        "units_sum_eur": stored.units_sum_eur,
        "root_total_eur": stored.root_total_eur,
        "undistributed_eur": stored.undistributed_eur,
        "gap_eur": stored.gap_eur,
        "unit_count": stored.unit_count,
    }
    out["whole_budget_financial_diffs"] = [dict(d) for d in stored.whole_budget_diffs]
    return out


def build_investments_answer_from_loaders(
    *,
    release: Mapping[str, Any],
    area: Mapping[str, Any],
    fiscal_year: int,
    fy_entry: Mapping[str, Any],
    load_task_lens: Callable[[int], Mapping[str, Any] | None],
    load_dept_lens: Callable[[int], Mapping[str, Any] | None] | None = None,
    stored_checks: Mapping[tuple[int, str], InvestmentCheckRow] | None = None,
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Build ``Investments`` payload for ``GET /v1/budget/{ars}/investments/{fiscal_year}``."""
    checks_map = stored_checks or {}
    rel_label = str(release.get("label") or "")

    default_view = _evaluate_investments_view(
        fy_entry,
        view="default",
        fiscal_year=fiscal_year,
        load_task_lens=load_task_lens,
        load_dept_lens=load_dept_lens,
    )
    default_view = _apply_stored_investment_check(
        default_view,
        release_label=rel_label,
        fiscal_year=fiscal_year,
        view_basis="default",
        stored_checks=checks_map,
        require_stored=require_stored_checks,
    )

    planned_view: dict[str, Any] | None = None
    if _has_distinct_investments_plan(fy_entry):
        planned_view = _evaluate_investments_view(
            fy_entry,
            view="planned",
            fiscal_year=fiscal_year,
            load_task_lens=load_task_lens,
            load_dept_lens=load_dept_lens,
        )
        planned_view = _apply_stored_investment_check(
            planned_view,
            release_label=rel_label,
            fiscal_year=fiscal_year,
            view_basis="planned",
            stored_checks=checks_map,
            require_stored=require_stored_checks,
        )

    return {
        "release": dict(release),
        "area": dict(area),
        "fiscal_year": fiscal_year,
        "default": default_view,
        "planned": planned_view,
    }


# ---------------------------------------------------------------------------
# Per-year comparisons (same-year other-basis & year before)
# ---------------------------------------------------------------------------


def _incomparable(reason: str, *, same_basis: bool = True) -> dict[str, Any]:
    return {
        "comparable": False,
        "same_basis": same_basis,
        "reason": reason,
        "amount_eur": None,
        "diff_eur": None,
        "basis": None,
        "from_own_plan": False,
        "source_kind": None,
        "source_plan_year": None,
        "column_role": None,
        "figure_kind": None,
        "source_sha256": None,
        "held_back_count": 0,
        "held_back_tables": [],
        "corrected_count": 0,
        "corrected_doc_sha256": None,
        "corrections": [],
        "supplement_changed": False,
        "supplement_number": None,
    }


def _resolve_node_figure(
    node: Mapping[str, Any],
    *,
    page_plan_year: int,
    page_plan: Mapping[str, Any],
    page_index: _LensIndex,
    target_year: int,
    wanted_basis: str,
    budget: Mapping[str, Any],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_indexes: Mapping[int, _LensIndex],
    accounts_docs_by_year: Mapping[int, Mapping[str, Any]],
    current_expenses: int | None,
    profile: StateProfile,
    same_basis: bool = True,
) -> dict[str, Any]:
    nav_by_year = {int(y["fiscal_year"]): y for y in _navigable_years(budget)}
    node_id = str(node["id"])
    node_kind = str(node["kind"])

    # 1. Whole budget actual comes from annual accounts whenever released.
    if node_kind == "root" and wanted_basis == "actual":
        fy = nav_by_year.get(target_year)
        if fy is not None and _has_accounts_result(fy):
            acc = fy.get("accounts")
            totals = acc.get("totals") if isinstance(acc, Mapping) else None
            if isinstance(totals, Mapping) and totals.get("expenses") is not None:
                amt = int(totals["expenses"])
                acc_doc = accounts_docs_by_year.get(target_year)
                acc_corr = _accounts_result_corrections(
                    acc_doc, target_year, "expenses", profile=profile
                )
                diff = (
                    current_expenses - amt if current_expenses is not None and same_basis else None
                )
                return {
                    "comparable": True,
                    "same_basis": same_basis,
                    "reason": None,
                    "amount_eur": amt,
                    "diff_eur": diff,
                    "basis": "actual",
                    "from_own_plan": False,
                    "source_kind": "accounts",
                    "source_plan_year": target_year,
                    "column_role": "actual",
                    "figure_kind": "annual_accounts",
                    "source_sha256": (
                        str(acc["sha256"])
                        if isinstance(acc, Mapping) and acc.get("sha256")
                        else None
                    ),
                    "held_back_count": 0,
                    "held_back_tables": [],
                    "corrected_count": len(acc_corr),
                    "corrected_doc_sha256": (
                        str(acc_doc["sha256"])
                        if acc_corr and isinstance(acc_doc, Mapping) and acc_doc.get("sha256")
                        else None
                    ),
                    "corrections": acc_corr,
                    "supplement_changed": False,
                    "supplement_number": None,
                }

    # 2. Same-plan column first (covers units and department nodes too).
    own_col = _find_plan_basis_column(page_plan.get("columns") or (), target_year, wanted_basis)
    if own_col is not None:
        own_role = str(own_col["role"])
        fig = _get_col_figure(node.get("figures"), target_year, own_role)
        if fig is not None and fig.get("expenses") is not None:
            amt = int(fig["expenses"])
            page_doc = page_plan.get("document")
            own_corr = _node_result_corrections(
                page_doc, page_index, node_id, target_year, own_role, "expenses", profile=profile
            )
            rep = fig.get("replaced")
            supp_changed = isinstance(rep, Mapping) and fig.get("expenses") != rep.get("expenses")
            supp_num = (
                _latest_supplement_number(page_plan.get("supplements")) if supp_changed else None
            )
            diff = current_expenses - amt if current_expenses is not None and same_basis else None
            return {
                "comparable": True,
                "same_basis": same_basis,
                "reason": None,
                "amount_eur": amt,
                "diff_eur": diff,
                "basis": wanted_basis,
                "from_own_plan": True,
                "source_kind": "plan",
                "source_plan_year": page_plan_year,
                "column_role": own_role,
                "figure_kind": figure_kind_for_column("budget_plan", own_role),
                "source_sha256": None,
                "held_back_count": _node_column_result_held_back_count(
                    page_doc, page_index, node_id, budget, page_plan_year, target_year, own_role
                ),
                "held_back_tables": _node_column_result_held_back_tables(
                    page_doc, page_index, node_id, budget, page_plan_year, target_year, own_role
                ),
                "corrected_count": len(own_corr),
                "corrected_doc_sha256": (
                    str(page_doc["sha256"])
                    if own_corr and isinstance(page_doc, Mapping) and page_doc.get("sha256")
                    else None
                ),
                "corrections": own_corr,
                "supplement_changed": supp_changed,
                "supplement_number": supp_num,
            }
        return _incomparable("not_reported", same_basis=same_basis)

    # 3. Cross-plan match via Budget.years for trackable kinds (root, area, group).
    fy = nav_by_year.get(target_year)
    if fy is None:
        return _incomparable("no_year_in_release", same_basis=same_basis)

    target_src = (
        (fy.get("best") if _has_plan_actual_column(fy) else None)
        if wanted_basis == "actual"
        else fy.get("planned")
    )
    if not isinstance(target_src, Mapping):
        return _incomparable("no_basis_in_release", same_basis=same_basis)

    if node_kind == "unassigned":
        return _incomparable("unassigned", same_basis=same_basis)
    if node_kind not in _TRACKABLE_KINDS:
        return _incomparable("not_linked", same_basis=same_basis)

    target_py = int(target_src["plan_year"])
    target_role = str(target_src["role"])
    target_plan = plans_by_year.get(target_py)
    target_index = task_indexes.get(target_py)
    target_node = target_index.by_id.get(node_id) if target_index is not None else None
    if target_node is None or str(target_node.get("kind")) != node_kind:
        return _incomparable("missing_in_plan", same_basis=same_basis)

    fig = _get_col_figure(target_node.get("figures"), target_year, target_role)
    if fig is not None and fig.get("expenses") is not None:
        amt = int(fig["expenses"])
        target_doc = target_plan.get("document") if isinstance(target_plan, Mapping) else None
        target_corr = _node_result_corrections(
            target_doc, target_index, node_id, target_year, target_role, "expenses", profile=profile
        )
        rep = fig.get("replaced")
        supp_changed = isinstance(rep, Mapping) and fig.get("expenses") != rep.get("expenses")
        supp_num = (
            _latest_supplement_number(
                target_plan.get("supplements") if isinstance(target_plan, Mapping) else None
            )
            if supp_changed
            else None
        )
        diff = current_expenses - amt if current_expenses is not None and same_basis else None
        return {
            "comparable": True,
            "same_basis": same_basis,
            "reason": None,
            "amount_eur": amt,
            "diff_eur": diff,
            "basis": wanted_basis,
            "from_own_plan": False,
            "source_kind": "plan",
            "source_plan_year": target_py,
            "column_role": target_role,
            "figure_kind": figure_kind_for_column("budget_plan", target_role),
            "source_sha256": None,
            "held_back_count": _node_column_result_held_back_count(
                target_doc, target_index, node_id, budget, target_py, target_year, target_role
            ),
            "held_back_tables": _node_column_result_held_back_tables(
                target_doc, target_index, node_id, budget, target_py, target_year, target_role
            ),
            "corrected_count": len(target_corr),
            "corrected_doc_sha256": (
                str(target_doc["sha256"])
                if target_corr and isinstance(target_doc, Mapping) and target_doc.get("sha256")
                else None
            ),
            "corrections": target_corr,
            "supplement_changed": supp_changed,
            "supplement_number": supp_num,
        }
    return _incomparable("not_reported", same_basis=same_basis)


def _year_has_basis(
    budget: Mapping[str, Any],
    page_plan: Mapping[str, Any],
    target_year: int,
    basis: str,
    *,
    is_root: bool = False,
) -> bool:
    nav_by_year = {int(y["fiscal_year"]): y for y in _navigable_years(budget)}
    if is_root and basis == "actual":
        fy = nav_by_year.get(target_year)
        if fy is not None and _has_accounts_result(fy):
            return True
    if _find_plan_basis_column(page_plan.get("columns") or (), target_year, basis) is not None:
        return True
    fy = nav_by_year.get(target_year)
    if fy is None:
        return False
    if basis == "actual":
        return (fy.get("status") == "actual") if is_root else _has_plan_actual_column(fy)
    return fy.get("planned") is not None


def _resolve_year_before(
    node: Mapping[str, Any],
    *,
    page_plan_year: int,
    page_plan: Mapping[str, Any],
    page_index: _LensIndex,
    fiscal_year: int,
    current_basis: str,
    budget: Mapping[str, Any],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_indexes: Mapping[int, _LensIndex],
    accounts_docs_by_year: Mapping[int, Mapping[str, Any]],
    current_expenses: int | None,
    profile: StateProfile,
) -> dict[str, Any]:
    prev_year = fiscal_year - 1
    same = _resolve_node_figure(
        node,
        page_plan_year=page_plan_year,
        page_plan=page_plan,
        page_index=page_index,
        target_year=prev_year,
        wanted_basis=current_basis,
        budget=budget,
        plans_by_year=plans_by_year,
        task_indexes=task_indexes,
        accounts_docs_by_year=accounts_docs_by_year,
        current_expenses=current_expenses,
        profile=profile,
        same_basis=True,
    )
    if same["comparable"]:
        return same

    if not _year_has_basis(
        budget, page_plan, prev_year, current_basis, is_root=(node.get("kind") == "root")
    ):
        other_basis = "plan" if current_basis == "actual" else "actual"
        other = _resolve_node_figure(
            node,
            page_plan_year=page_plan_year,
            page_plan=page_plan,
            page_index=page_index,
            target_year=prev_year,
            wanted_basis=other_basis,
            budget=budget,
            plans_by_year=plans_by_year,
            task_indexes=task_indexes,
            accounts_docs_by_year=accounts_docs_by_year,
            current_expenses=current_expenses,
            profile=profile,
            same_basis=False,
        )
        if other["comparable"]:
            return other
    return same


def _build_comparison_view(
    *,
    fiscal_year: int,
    fy_entry: Mapping[str, Any],
    view: str,
    budget: Mapping[str, Any],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_indexes: Mapping[int, _LensIndex],
    dept_indexes: Mapping[int, _LensIndex],
    accounts_docs_by_year: Mapping[int, Mapping[str, Any]],
    profile: StateProfile,
) -> dict[str, Any]:
    src = fy_entry["planned"] if view == "planned" else fy_entry["best"]
    src_py = int(src["plan_year"])
    src_role = str(src["role"])
    page_plan = plans_by_year[src_py]
    page_doc = page_plan.get("document")

    has_accounts = view == "default" and _has_accounts_result(fy_entry)
    parts_actual = view == "default" and _has_plan_actual_column(fy_entry)
    parts_basis = "actual" if parts_actual else "plan"
    other_parts_basis = "plan" if parts_basis == "actual" else "actual"
    prev_year = fiscal_year - 1

    show_other_basis_col = _has_plan_actual_column(fy_entry) and fy_entry.get("planned") is not None
    prev_has_same = _year_has_basis(budget, page_plan, prev_year, parts_basis, is_root=False)
    prev_has_other = _year_has_basis(budget, page_plan, prev_year, other_parts_basis, is_root=False)
    prev_header_basis = (
        parts_basis if prev_has_same else (other_parts_basis if prev_has_other else parts_basis)
    )
    has_target_in_release = show_other_basis_col or prev_has_same or prev_has_other

    lenses_out: dict[str, Any] = {}
    for lens_name, lens_map in (("task", task_indexes), ("department", dept_indexes)):
        page_index = lens_map.get(src_py)
        if page_index is None:
            continue
        nodes_out: list[dict[str, Any]] = []
        for node in page_index.by_id.values():
            nid = str(node["id"])
            nkind = str(node["kind"])
            is_root = nkind == "root"
            use_acc_hero = (
                is_root
                and has_accounts
                and fy_entry.get("accounts") is not None
                and (lens_name == "task" or parts_actual)
            )
            if use_acc_hero:
                acc = fy_entry["accounts"]
                cur_basis = "actual"
                cur_figure_kind = "annual_accounts"
                cur_exp_raw = (acc.get("totals") or {}).get("expenses")
                cur_exp = int(cur_exp_raw) if cur_exp_raw is not None else None
                cur_hb = 0
                cur_hb_tables: list[dict[str, Any]] = []
                acc_doc = accounts_docs_by_year.get(fiscal_year)
                cur_corr = _accounts_result_corrections(
                    acc_doc, fiscal_year, "expenses", profile=profile
                )
                cur_corr_sha = (
                    str(acc_doc["sha256"])
                    if cur_corr and isinstance(acc_doc, Mapping) and acc_doc.get("sha256")
                    else None
                )
            else:
                cur_basis = "actual" if parts_actual else "plan"
                cur_figure_kind = figure_kind_for_column("budget_plan", src_role)
                cur_fig = _get_col_figure(node.get("figures"), fiscal_year, src_role)
                cur_exp = (
                    int(cur_fig["expenses"])
                    if cur_fig is not None and cur_fig.get("expenses") is not None
                    else None
                )
                cur_hb = _node_column_result_held_back_count(
                    page_doc, page_index, nid, budget, src_py, fiscal_year, src_role
                )
                cur_hb_tables = _node_column_result_held_back_tables(
                    page_doc, page_index, nid, budget, src_py, fiscal_year, src_role
                )
                cur_corr = _node_result_corrections(
                    page_doc, page_index, nid, fiscal_year, src_role, "expenses", profile=profile
                )
                cur_corr_sha = (
                    str(page_doc["sha256"])
                    if cur_corr and isinstance(page_doc, Mapping) and page_doc.get("sha256")
                    else None
                )

            other_basis = "plan" if cur_basis == "actual" else "actual"
            same_year_other = _resolve_node_figure(
                node,
                page_plan_year=src_py,
                page_plan=page_plan,
                page_index=page_index,
                target_year=fiscal_year,
                wanted_basis=other_basis,
                budget=budget,
                plans_by_year=plans_by_year,
                task_indexes=task_indexes,
                accounts_docs_by_year=accounts_docs_by_year,
                current_expenses=cur_exp,
                profile=profile,
                same_basis=True,
            )
            prev_match = _resolve_year_before(
                node,
                page_plan_year=src_py,
                page_plan=page_plan,
                page_index=page_index,
                fiscal_year=fiscal_year,
                current_basis=cur_basis,
                budget=budget,
                plans_by_year=plans_by_year,
                task_indexes=task_indexes,
                accounts_docs_by_year=accounts_docs_by_year,
                current_expenses=cur_exp,
                profile=profile,
            )
            acc_doc = accounts_docs_by_year.get(fiscal_year) if has_accounts else None
            cur_plan_all_corr = _node_result_corrections(
                page_doc, page_index, nid, fiscal_year, src_role, profile=profile
            )
            cur_plan_desc_slugs = _descendant_corrected_unit_slugs(
                page_doc, page_index, nid, fiscal_year, src_role, profile=profile
            )
            cur_acc_all_corr = (
                (
                    _accounts_result_corrections(acc_doc, fiscal_year, profile=profile)
                    if is_root
                    else _node_result_corrections(
                        acc_doc, page_index, nid, fiscal_year, "actual", profile=profile
                    )
                )
                if acc_doc is not None
                else []
            )
            cur_acc_desc_slugs = (
                _descendant_corrected_unit_slugs(
                    acc_doc, page_index, nid, fiscal_year, "actual", profile=profile
                )
                if acc_doc is not None
                else []
            )
            active_all_corr = cur_acc_all_corr if use_acc_hero else cur_plan_all_corr
            nodes_out.append(
                {
                    "id": nid,
                    "kind": nkind,
                    "current_basis": cur_basis,
                    "current_figure_kind": cur_figure_kind,
                    "current_expenses_eur": cur_exp,
                    "current_held_back_count": cur_hb,
                    "current_held_back_tables": cur_hb_tables,
                    "current_corrected_count": len(cur_corr),
                    "current_corrected_doc_sha256": cur_corr_sha,
                    "current_corrections": cur_corr,
                    "current_plan_all_result_corrections": cur_plan_all_corr,
                    "current_plan_descendant_corrected_unit_slugs": cur_plan_desc_slugs,
                    "current_accounts_all_result_corrections": cur_acc_all_corr,
                    "current_accounts_descendant_corrected_unit_slugs": cur_acc_desc_slugs,
                    "current_income_corrected": any(
                        correction_affects_total(c, "income") for c in active_all_corr
                    ),
                    "current_expenses_corrected": any(
                        correction_affects_total(c, "expenses") for c in active_all_corr
                    ),
                    "current_result_corrected": any(
                        correction_affects_total(c, "result") for c in active_all_corr
                    ),
                    "same_year_other_basis": same_year_other,
                    "prev_year": prev_match,
                }
            )
        lenses_out[lens_name] = {"nodes": nodes_out}

    whole_budget_result_diffs = _compute_whole_budget_result_diffs(
        dept_indexes.get(src_py), fiscal_year, src_role
    )
    parts_figure_kind = figure_kind_for_column("budget_plan", src_role)
    root_figure_kind = (
        "annual_accounts"
        if has_accounts and fy_entry.get("accounts") is not None
        else parts_figure_kind
    )
    return {
        "source_plan_year": src_py,
        "column_role": src_role,
        "parts_basis": parts_basis,
        "root_figure_kind": root_figure_kind,
        "parts_figure_kind": parts_figure_kind,
        "show_other_basis_col": show_other_basis_col,
        "prev_header_basis": prev_header_basis,
        "has_comparison_target_in_release": has_target_in_release,
        "whole_budget_result_diffs": whole_budget_result_diffs,
        "lenses": lenses_out,
    }


def _apply_stored_result_check(
    view: dict[str, Any],
    *,
    release_label: str,
    fiscal_year: int,
    view_basis: str,
    stored_checks: Mapping[tuple[int, str], ResultCheckRow],
    require_stored: bool,
) -> dict[str, Any]:
    stored = stored_checks.get((fiscal_year, view_basis))
    if stored is None:
        if require_stored:
            msg = (
                f"Release {release_label!r} predates published.haushalt_result_check "
                f"(missing {fiscal_year}/{view_basis}). Run `haushalt release` and "
                "`haushalt freeze` again."
            )
            raise ValueError(msg)
        return view
    out = dict(view)
    out["whole_budget_result_diffs"] = [dict(d) for d in stored.whole_budget_diffs]
    return out


def build_comparisons_answer_from_loaders(
    *,
    release: Mapping[str, Any],
    area: Mapping[str, Any],
    fiscal_year: int,
    budget: Mapping[str, Any],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    dept_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    accounts_docs_by_year: Mapping[int, Mapping[str, Any]],
    profile: StateProfile,
    stored_checks: Mapping[tuple[int, str], ResultCheckRow] | None = None,
    require_stored_checks: bool = False,
    units_by_plan_year: Mapping[int, Mapping[str, Any]] | None = None,
    units_with_own_result_by_plan_year: Mapping[int, frozenset[str]] | None = None,
) -> dict[str, Any]:
    """Build ``YearComparisons`` payload for ``GET /v1/budget/{ars}/comparisons/{fiscal_year}``."""
    fy_entry = next(
        (y for y in _navigable_years(budget) if int(y["fiscal_year"]) == fiscal_year), None
    )
    if fy_entry is None:
        allowed = [str(int(y["fiscal_year"])) for y in _navigable_years(budget)]
        raise ProblemError(
            status=404,
            code="unknown_fiscal_year",
            title="Fiscal year not found",
            detail=f"No navigable fiscal year {fiscal_year} in this release.",
            allowed=allowed,
        )

    task_indexes = {
        py: idx
        for py, tree in task_trees_by_plan_year.items()
        if (
            idx := _index_lens_tree(
                tree,
                units_by_slug=None if units_by_plan_year is None else units_by_plan_year.get(py),
                units_with_own_result=(
                    None
                    if units_with_own_result_by_plan_year is None
                    else units_with_own_result_by_plan_year.get(py)
                ),
            )
        )
        is not None
    }
    dept_indexes = {
        py: idx
        for py, tree in dept_trees_by_plan_year.items()
        if (
            idx := _index_lens_tree(
                tree,
                units_by_slug=None if units_by_plan_year is None else units_by_plan_year.get(py),
                units_with_own_result=(
                    None
                    if units_with_own_result_by_plan_year is None
                    else units_with_own_result_by_plan_year.get(py)
                ),
            )
        )
        is not None
    }

    checks_map = stored_checks or {}
    rel_label = str(release.get("label") or "")

    default_view = _build_comparison_view(
        fiscal_year=fiscal_year,
        fy_entry=fy_entry,
        view="default",
        budget=budget,
        plans_by_year=plans_by_year,
        task_indexes=task_indexes,
        dept_indexes=dept_indexes,
        accounts_docs_by_year=accounts_docs_by_year,
        profile=profile,
    )
    default_view = _apply_stored_result_check(
        default_view,
        release_label=rel_label,
        fiscal_year=fiscal_year,
        view_basis="default",
        stored_checks=checks_map,
        require_stored=require_stored_checks,
    )
    planned_view: dict[str, Any] | None = None
    if _has_distinct_plan_root(fy_entry):
        planned_view = _build_comparison_view(
            fiscal_year=fiscal_year,
            fy_entry=fy_entry,
            view="planned",
            budget=budget,
            plans_by_year=plans_by_year,
            task_indexes=task_indexes,
            dept_indexes=dept_indexes,
            accounts_docs_by_year=accounts_docs_by_year,
            profile=profile,
        )
        planned_view = _apply_stored_result_check(
            planned_view,
            release_label=rel_label,
            fiscal_year=fiscal_year,
            view_basis="planned",
            stored_checks=checks_map,
            require_stored=require_stored_checks,
        )

    return {
        "release": dict(release),
        "area": dict(area),
        "fiscal_year": fiscal_year,
        "default": default_view,
        "planned": planned_view,
    }


# ---------------------------------------------------------------------------
# Multi-year node series + investments trend + explicit unit links (getSeries)
# ---------------------------------------------------------------------------


def _collect_node_descendant_units(index: _LensIndex | None, node_id: str) -> list[dict[str, Any]]:
    if index is None or node_id not in index.by_id:
        return []
    out: list[dict[str, Any]] = []
    stack = [node_id]
    while stack:
        cur_id = stack.pop()
        node = index.by_id.get(cur_id)
        if node is None:
            continue
        unit = node.get("unit")
        if node.get("kind") == "unit" and isinstance(unit, Mapping):
            out.append(
                {
                    "slug": str(unit["slug"]),
                    "level": str(unit.get("level") or ""),
                    "key": unit.get("key"),
                    "name": str(unit.get("name") or ""),
                }
            )
        for child in index.children_by_parent.get(cur_id, ()):
            stack.append(str(child["id"]))
    return out


def _resolve_trend_level_target(
    task_indexes: Mapping[int, _LensIndex], fy: Mapping[str, Any], node_id: str
) -> dict[str, Any]:
    best = fy["best"]
    best_idx = task_indexes.get(int(best["plan_year"]))
    if (
        best_idx is not None
        and node_id in best_idx.by_id
        and (node_id == "root" or _has_children(best_idx, node_id))
    ):
        return {"fiscal_year": int(fy["fiscal_year"]), "view": "default", "is_root_fallback": False}
    planned = fy.get("planned")
    if isinstance(planned, Mapping):
        plan_idx = task_indexes.get(int(planned["plan_year"]))
        if (
            plan_idx is not None
            and node_id in plan_idx.by_id
            and (node_id == "root" or _has_children(plan_idx, node_id))
        ):
            distinct = (
                _has_distinct_plan_root(fy)
                if node_id == "root"
                else _has_distinct_plan_subpages(fy)
            )
            return {
                "fiscal_year": int(fy["fiscal_year"]),
                "view": "plan" if distinct else "default",
                "is_root_fallback": False,
            }
    return {"fiscal_year": int(fy["fiscal_year"]), "view": "default", "is_root_fallback": True}


def _compute_newest_year_status(
    *,
    budget: Mapping[str, Any],
    node_id: str,
    navigable: Sequence[Mapping[str, Any]],
    rows: Sequence[Mapping[str, Any]],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_indexes: Mapping[int, _LensIndex],
) -> dict[str, Any] | None:
    if not navigable:
        return None
    newest_fy = navigable[0]
    newest_year = int(newest_fy["fiscal_year"])
    newest_row = next(
        (r for r in rows if not r["is_planning"] and int(r["fiscal_year"]) == newest_year), None
    )

    known_units: dict[str, dict[str, Any]] = {}
    for idx in task_indexes.values():
        for u in _collect_node_descendant_units(idx, node_id):
            known_units.setdefault(u["slug"], u)

    if newest_row is not None:
        act_exp = (newest_row.get("actual") or {}).get("expenses_eur")
        pln_exp = (newest_row.get("planned") or {}).get("expenses_eur")
        primary = act_exp if act_exp is not None else pln_exp
        if primary != 0:
            return None
        if act_exp == 0:
            src_py = int(newest_fy["best"]["plan_year"])
            src_role = str(newest_fy["best"]["role"])
        else:
            planned = newest_fy.get("planned") or newest_fy["best"]
            src_py = int(planned["plan_year"])
            src_role = str(planned["role"])
        plan = plans_by_year.get(src_py)
        doc = plan.get("document") if isinstance(plan, Mapping) else None
        hb_count = _node_column_result_held_back_count(
            doc, task_indexes.get(src_py), node_id, budget, src_py, newest_year, src_role
        )
        if hb_count > 0:
            return {
                "kind": "zero_held_back",
                "fiscal_year": newest_year,
                "source_plan_year": src_py,
                "held_back_count": hb_count,
                "target_unit_name": None,
                "from_year": None,
                "last_year": None,
            }
        for c in _doc_corrections(doc):
            pu = c.get("printed_unit")
            cu = c.get("unit")
            if (
                c.get("kind") == "refile"
                and c.get("statement") == "result"
                and isinstance(pu, Mapping)
                and isinstance(cu, Mapping)
            ):
                for u in known_units.values():
                    if u["slug"] == cu.get("slug") or u["level"] != pu.get("level"):
                        continue
                    key_match = (
                        u["key"] == pu.get("key")
                        if u["key"] is not None and pu.get("key") is not None
                        else u["name"] == pu.get("name")
                    )
                    if key_match:
                        return {
                            "kind": "zero_refile",
                            "fiscal_year": newest_year,
                            "source_plan_year": src_py,
                            "held_back_count": None,
                            "target_unit_name": normalize_printed_label(str(cu.get("name") or "")),
                            "from_year": None,
                            "last_year": None,
                        }
        return {
            "kind": "zero_printed",
            "fiscal_year": newest_year,
            "source_plan_year": src_py,
            "held_back_count": None,
            "target_unit_name": None,
            "from_year": None,
            "last_year": None,
        }

    # Newest navigable year is absent from this node's trend rows.
    newest_py = int(newest_fy["best"]["plan_year"])
    newest_role = str(newest_fy["best"]["role"])
    newest_plan = plans_by_year.get(newest_py)
    newest_doc = newest_plan.get("document") if isinstance(newest_plan, Mapping) else None
    newest_idx = task_indexes.get(newest_py)
    matching_hb = any(
        isinstance(hb, Mapping)
        and hb.get("statement") == "result"
        and str((hb.get("unit") or {}).get("slug") or "") in known_units
        for hb in (
            newest_doc.get("held_back_tables") or () if isinstance(newest_doc, Mapping) else ()
        )
    )
    node_in_newest = newest_idx is not None and node_id in newest_idx.by_id
    if matching_hb or (
        node_in_newest
        and _node_column_result_held_back_count(
            newest_doc, newest_idx, node_id, budget, newest_py, newest_year, newest_role
        )
        > 0
    ):
        return {
            "kind": "missing_held_back",
            "fiscal_year": newest_year,
            "source_plan_year": newest_py,
            "held_back_count": None,
            "target_unit_name": None,
            "from_year": None,
            "last_year": None,
        }
    if node_in_newest:
        return {
            "kind": "missing_unreported",
            "fiscal_year": newest_year,
            "source_plan_year": newest_py,
            "held_back_count": None,
            "target_unit_name": None,
            "from_year": None,
            "last_year": None,
        }
    nav_rows_desc = sorted(
        (r for r in rows if not r["is_planning"]),
        key=lambda r: int(r["fiscal_year"]),
        reverse=True,
    )
    if nav_rows_desc:
        last_year = int(nav_rows_desc[0]["fiscal_year"])
        missing_years = sorted(
            int(fy["fiscal_year"]) for fy in navigable if int(fy["fiscal_year"]) > last_year
        )
        from_year = missing_years[0] if missing_years else newest_year
        if from_year < newest_year:
            return {
                "kind": "missing_from",
                "fiscal_year": newest_year,
                "source_plan_year": newest_py,
                "held_back_count": None,
                "target_unit_name": None,
                "from_year": from_year,
                "last_year": last_year,
            }
    return {
        "kind": "missing_in_plan",
        "fiscal_year": newest_year,
        "source_plan_year": newest_py,
        "held_back_count": None,
        "target_unit_name": None,
        "from_year": None,
        "last_year": None,
    }


def _compute_node_series_breaks(
    rows: Sequence[Mapping[str, Any]],
    gap_years: Sequence[int],
    newest_year_status: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Derive named structural/basis/supplement/held-back/gap breaks across a node's series."""
    breaks: list[dict[str, Any]] = []
    prev_basis: str | None = None
    prev_source_kind: str | None = None

    for row in rows:
        fy = int(row["fiscal_year"])
        best_basis = str(row["best_basis"])
        actual = row.get("actual")
        planned = row.get("planned")
        cur_source_kind = (
            str(actual["source_kind"])
            if best_basis == "actual" and isinstance(actual, Mapping)
            else "plan"
        )
        if prev_basis is not None:
            if best_basis == "planning" and prev_basis != "planning":
                breaks.append(
                    {
                        "fiscal_year": fy,
                        "kind": "planning_start",
                        "detail": f"{prev_basis}_to_planning",
                    }
                )
            elif best_basis != prev_basis or (
                best_basis == "actual"
                and prev_basis == "actual"
                and cur_source_kind != prev_source_kind
            ):
                prev_label = (
                    f"{prev_source_kind}_{prev_basis}" if prev_basis == "actual" else prev_basis
                )
                cur_label = (
                    f"{cur_source_kind}_{best_basis}" if best_basis == "actual" else best_basis
                )
                breaks.append(
                    {
                        "fiscal_year": fy,
                        "kind": "basis_change",
                        "detail": f"{prev_label}_to_{cur_label}",
                    }
                )
        if isinstance(planned, Mapping) and planned.get("supplement_changed"):
            supp_n = planned.get("supplement_number")
            breaks.append(
                {
                    "fiscal_year": fy,
                    "kind": "supplement",
                    "detail": f"supplement_{supp_n}" if supp_n is not None else "supplement",
                }
            )
        if row.get("has_held_back"):
            breaks.append({"fiscal_year": fy, "kind": "held_back", "detail": "held_back"})
        prev_basis = best_basis
        prev_source_kind = cur_source_kind

    for gy in gap_years:
        breaks.append({"fiscal_year": gy, "kind": "gap", "detail": "missing_year"})

    if newest_year_status is not None and newest_year_status.get("kind") == "zero_refile":
        breaks.append(
            {
                "fiscal_year": int(newest_year_status["fiscal_year"]),
                "kind": "refile",
                "detail": str(newest_year_status.get("target_unit_name") or "refile"),
            }
        )

    breaks.sort(key=lambda b: (int(b["fiscal_year"]), str(b["kind"]), str(b["detail"])))
    return breaks


def _printed_unit_slug(
    index: _LensIndex | None,
    printed_unit: Mapping[str, Any],
    *,
    stored_slug: str | None = None,
) -> str | None:
    """Slug of the unit a refile moved the table from, or None.

    Uses the release's stored ``printed_unit_slug`` (``RefiledTable.from_unit_slug``)
    when present: if that source unit is published in ``index``, returns its slug;
    if it was not published, returns ``None`` without falling back to heading
    matching (avoiding misattribution to another published unit with the same
    printed heading). Falls back to matching ``(level, key, name)`` uniquely only
    for older releases lacking ``printed_unit_slug``.
    """
    explicit = stored_slug if stored_slug is not None else printed_unit.get("slug")
    if isinstance(explicit, str) and explicit.strip():
        slug = explicit.strip()
        if index is None:
            return slug
        return slug if slug in index.unit_node_by_slug else None
    if index is None:
        return None

    def _heading(unit: Mapping[str, Any]) -> tuple[str, str, str]:
        name = normalize_printed_label(str(unit.get("name") or ""))
        return str(unit.get("level") or ""), str(unit.get("key") or ""), name

    wanted = _heading(printed_unit)
    slugs = [
        slug
        for slug, node in index.unit_node_by_slug.items()
        if _heading(node.get("unit") or {}) == wanted
    ]
    return slugs[0] if len(slugs) == 1 else None


def _collect_unit_links(
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_indexes: Mapping[int, _LensIndex],
    *,
    refile_source_slugs: Mapping[tuple[int, str, str, int, int | None, int | None], str]
    | None = None,
) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for py in sorted(plans_by_year, reverse=True):
        idx = task_indexes.get(py)
        if idx is not None:
            for node in idx.by_id.values():
                unit = node.get("unit")
                if not isinstance(unit, Mapping) or not unit.get("slug"):
                    continue
                slug = str(unit["slug"])
                name = normalize_printed_label(str(unit.get("name") or node.get("label") or ""))
                moved = unit.get("moved_to")
                if isinstance(moved, Mapping):
                    to_year = int(moved["year"]) if moved.get("year") is not None else None
                    to_key = str(moved["key"]) if moved.get("key") else None
                    to_slug = str(moved["slug"]) if moved.get("slug") else None
                    to_name: str | None = None
                    if to_year is not None and to_key is not None:
                        target_idx = task_indexes.get(to_year)
                        if target_idx is not None:
                            for t_node in target_idx.by_id.values():
                                t_unit = t_node.get("unit")
                                if (
                                    isinstance(t_unit, Mapping)
                                    and str(t_unit.get("key") or "") == to_key
                                ):
                                    to_slug = str(t_unit["slug"]) if t_unit.get("slug") else to_slug
                                    to_name = normalize_printed_label(
                                        str(t_unit.get("name") or t_node.get("label") or "")
                                    )
                                    break
                    key_tuple = ("moved_to", py, slug, to_year, to_key)
                    if key_tuple not in seen:
                        seen.add(key_tuple)
                        links.append(
                            {
                                "kind": "moved_to",
                                "plan_year": py,
                                "from_unit_slug": slug,
                                "from_unit_name": name,
                                "to_year": to_year,
                                "to_unit_slug": to_slug,
                                "to_key": to_key,
                                "to_unit_name": to_name,
                            }
                        )
                bldg_for = unit.get("building_for")
                if isinstance(bldg_for, str) and bldg_for:
                    target_node = idx.unit_node_by_slug.get(bldg_for)
                    target_name = (
                        normalize_printed_label(
                            str((target_node.get("unit") or {}).get("name") or target_node["label"])
                        )
                        if target_node is not None
                        else None
                    )
                    key_tuple = ("building_for", py, slug, bldg_for)
                    if key_tuple not in seen:
                        seen.add(key_tuple)
                        links.append(
                            {
                                "kind": "building_for",
                                "plan_year": py,
                                "from_unit_slug": slug,
                                "from_unit_name": name,
                                "to_year": None,
                                "to_unit_slug": bldg_for,
                                "to_key": None,
                                "to_unit_name": target_name,
                            }
                        )
        doc = plans_by_year[py].get("document")
        for c in _doc_corrections(doc):
            if c.get("kind") != "refile":
                continue
            pu = c.get("printed_unit")
            cu = c.get("unit")
            if not isinstance(pu, Mapping) or not isinstance(cu, Mapping):
                continue
            from_name = normalize_printed_label(str(pu.get("name") or ""))
            to_slug = str(cu.get("slug") or "")
            to_name = normalize_printed_label(str(cu.get("name") or ""))
            stored_src = (
                refile_source_slugs.get(
                    (
                        py,
                        to_slug,
                        str(c.get("statement") or ""),
                        int(c.get("part") or 0),
                        None if c.get("page") is None else int(c["page"]),
                        None if c.get("source_line") is None else int(c["source_line"]),
                    )
                )
                if refile_source_slugs is not None
                else None
            )
            from_slug = _printed_unit_slug(idx, pu, stored_slug=stored_src)
            key_tuple = (
                "refile",
                py,
                from_slug or str(pu.get("key") or ""),
                from_name,
                to_slug,
            )
            if key_tuple not in seen:
                seen.add(key_tuple)
                links.append(
                    {
                        "kind": "refile",
                        "plan_year": py,
                        "from_unit_slug": from_slug,
                        "from_unit_name": from_name,
                        "to_year": None,
                        "to_unit_slug": to_slug or None,
                        "to_key": str(cu["key"]) if cu.get("key") else None,
                        "to_unit_name": to_name or None,
                    }
                )
    links.sort(
        key=lambda item: (
            -int(item["plan_year"]),
            str(item["kind"]),
            str(item["from_unit_slug"] or ""),
            str(item["from_unit_name"]),
            str(item["to_unit_slug"] or ""),
        )
    )
    return links


def _build_investments_trend_years(
    budget: Mapping[str, Any],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_indexes: Mapping[int, _LensIndex],
) -> list[dict[str, Any]]:
    navigable = _navigable_years(budget)
    planning = _planning_years(budget)
    records: list[dict[str, Any]] = []

    for fy in navigable:
        fy_year = int(fy["fiscal_year"])
        best = fy["best"]
        best_py = int(best["plan_year"])
        best_role = str(best["role"])
        idx = task_indexes.get(best_py)
        root_node = idx.root if idx is not None else None
        figures, source_kind, is_actual = _resolve_root_financial(
            fy, "default", root_node, fy_year, best_role
        )
        acc = fy.get("accounts")
        source_sha = (
            str(acc["sha256"])
            if source_kind in ("accounts", "accounts_held_back")
            and isinstance(acc, Mapping)
            and acc.get("sha256")
            else None
        )
        plan = plans_by_year.get(best_py)
        supp_num = (
            _latest_supplement_number(
                plan.get("supplements") if isinstance(plan, Mapping) else None
            )
            if source_kind == "plan" and not is_actual
            else None
        )
        records.append(
            {
                "fiscal_year": fy_year,
                "status": "actual" if is_actual else "plan",
                "source_kind": source_kind,
                "source_plan_year": fy_year if source_kind != "plan" else best_py,
                "column_role": "actual" if source_kind != "plan" else best_role,
                "figure_kind": (
                    "annual_accounts"
                    if source_kind in ("accounts", "accounts_held_back")
                    else figure_kind_for_column("budget_plan", best_role)
                ),
                "is_actual": is_actual,
                "source_sha256": source_sha,
                "supplement_number": supp_num,
                "figures": figures,
            }
        )

    for fy in planning:
        fy_year = int(fy["fiscal_year"])
        best = fy["best"]
        best_py = int(best["plan_year"])
        best_role = str(best["role"])
        idx = task_indexes.get(best_py)
        root_node = idx.root if idx is not None else None
        fig = _get_col_financial(
            root_node.get("financial") if root_node is not None else None,
            fy_year,
            best_role,
        )
        records.append(
            {
                "fiscal_year": fy_year,
                "status": "planning",
                "source_kind": "plan",
                "source_plan_year": best_py,
                "column_role": best_role,
                "figure_kind": figure_kind_for_column("budget_plan", best_role),
                "is_actual": False,
                "source_sha256": None,
                "supplement_number": None,
                "figures": dict(fig) if fig is not None else None,
            }
        )

    records.sort(key=lambda r: int(r["fiscal_year"]))
    return records


def _extract_account_closing_amount(
    accounts: Mapping[str, Any], account_selector: str
) -> int | None:
    """Return closing actual EUR amount for an exact account or shorter prefix in ``accounts``."""
    cols = accounts.get("columns") or ()
    target_fy = accounts.get("fiscal_year")
    closing_idx = next(
        (
            i
            for i, col in enumerate(cols)
            if isinstance(col, Mapping)
            and col.get("fiscal_year") == target_fy
            and col.get("role") == "actual"
        ),
        None,
    )
    if closing_idx is None:
        return None
    is_prefix = 0 < len(account_selector) < 7
    total = 0
    matched = False
    for row in accounts.get("result") or ():
        if not isinstance(row, Mapping):
            continue
        for item in row.get("items") or ():
            if not isinstance(item, Mapping):
                continue
            item_code = str(item.get("item") or "")
            matches = (
                item_code.startswith(account_selector)
                if is_prefix
                else item_code == account_selector
            )
            if not matches:
                continue
            amts = item.get("amounts") or ()
            val = amts[closing_idx] if closing_idx < len(amts) else None
            if val is not None:
                if not is_prefix:
                    return int(val)
                total += int(val)
                matched = True
    return total if matched else None


def _compute_budget_history_tail(
    by_year: Mapping[int, int],
    break_years: Sequence[int],
) -> dict[str, Any]:
    """Return the contiguous unbroken tail strictly from the latest break onward."""
    if not by_year:
        return {
            "from_year": None,
            "from_amount_eur": None,
            "to_year": None,
            "to_amount_eur": None,
            "break_year": None,
            "has_span": False,
            "diff_eur": None,
        }
    years_sorted = sorted(by_year)
    first_y = years_sorted[0]
    newest_y = years_sorted[-1]
    relevant_breaks = sorted({int(b) for b in break_years if first_y < int(b) <= newest_y})
    last_break = relevant_breaks[-1] if relevant_breaks else None
    tail_years = [y for y in years_sorted if last_break is None or y >= last_break]
    if not tail_years:
        return {
            "from_year": None,
            "from_amount_eur": None,
            "to_year": newest_y,
            "to_amount_eur": int(by_year[newest_y]),
            "break_year": last_break,
            "has_span": False,
            "diff_eur": None,
        }
    from_y = tail_years[0]
    to_y = tail_years[-1]
    from_val = int(by_year[from_y])
    to_val = int(by_year[to_y])
    has_span = len(tail_years) >= 2 and from_y < to_y
    return {
        "from_year": from_y,
        "from_amount_eur": from_val,
        "to_year": to_y,
        "to_amount_eur": to_val,
        "break_year": last_break,
        "has_span": has_span,
        "diff_eur": (to_val - from_val) if has_span else None,
    }


def _find_taxes_kind_ref(
    budget: Mapping[str, Any],
    accounts_by_year: Mapping[int, Mapping[str, Any]],
    task_indexes: Mapping[int, _LensIndex],
) -> dict[str, str] | None:
    """Resolve canonical slug and display names of the ordinary-income taxes kind."""

    def _from_rows(rows: Sequence[Mapping[str, Any]] | None) -> dict[str, str] | None:
        if not rows:
            return None
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            if row.get("block") == "ordinary_income" and row.get("slug_en") == _KIND_SLUG_TAXES:
                slug_de = row.get("slug_de")
                slug_en = row.get("slug_en")
                plain_de = row.get("plain_de")
                plain_en = row.get("plain_en")
                if all(isinstance(v, str) and v for v in (slug_de, slug_en, plain_de, plain_en)):
                    return {
                        "slug_de": str(slug_de),
                        "slug_en": str(slug_en),
                        "plain_de": str(plain_de),
                        "plain_en": str(plain_en),
                    }
        return None

    navigable = _navigable_years(budget)
    if navigable:
        newest_fy = int(navigable[0]["fiscal_year"])
        acc_newest = accounts_by_year.get(newest_fy)
        if isinstance(acc_newest, Mapping):
            ref = _from_rows(acc_newest.get("result"))
            if ref is not None:
                return ref
    for fy in sorted(accounts_by_year, reverse=True):
        acc = accounts_by_year[fy]
        if isinstance(acc, Mapping):
            ref = _from_rows(acc.get("result"))
            if ref is not None:
                return ref
    for fy_entry in navigable:
        best = fy_entry.get("best")
        if isinstance(best, Mapping) and best.get("plan_year") is not None:
            idx = task_indexes.get(int(best["plan_year"]))
            if idx is not None:
                ref = _from_rows(idx.root.get("kinds"))
                if ref is not None:
                    return ref
    return None


def _build_tax_and_levy_history(
    *,
    budget: Mapping[str, Any],
    tax_overview: Mapping[str, Any] | None,
    accounts_by_year: Mapping[int, Mapping[str, Any]],
    task_indexes: Mapping[int, _LensIndex],
) -> dict[str, Any]:
    """Assemble ``BudgetTaxLevyHistory`` from released tax overviews and annual accounts."""
    breaks: list[dict[str, Any]] = (
        [dict(b) for b in (tax_overview.get("breaks") or ()) if isinstance(b, Mapping)]
        if isinstance(tax_overview, Mapping)
        else []
    )
    break_years = sorted(
        {int(b["fiscal_year"]) for b in breaks if b.get("fiscal_year") is not None}
    )

    lines_out: list[dict[str, Any]] = []
    by_subject: dict[str, dict[str, Any]] = {}
    acc_maps_by_subject: dict[str, dict[int, int]] = {}
    ov_res_maps_by_subject: dict[str, dict[int, int]] = {}
    ov_plan_maps_by_subject: dict[str, dict[int, int]] = {}

    raw_lines = (
        [ln for ln in (tax_overview.get("lines") or ()) if isinstance(ln, Mapping)]
        if isinstance(tax_overview, Mapping)
        else []
    )
    for ln in raw_lines:
        code = str(ln["code"])
        subject = _TAX_OVERVIEW_SUBJECT_BY_CODE.get(code)
        account = str(ln["account"]) if ln.get("account") else None

        ov_results: list[dict[str, Any]] = []
        ov_plans: list[dict[str, Any]] = []
        ov_res_map: dict[int, int] = {}
        ov_plan_map: dict[int, int] = {}
        for v in sorted(
            (val for val in (ln.get("values") or ()) if isinstance(val, Mapping)),
            key=lambda val: int(val["fiscal_year"]),
        ):
            fy = int(v["fiscal_year"])
            amt = int(v["amount_eur"])
            prec = int(v.get("precision_eur") or 1)
            if v.get("kind") == "plan":
                ov_plans.append(
                    {"fiscal_year": fy, "amount_eur": amt, "precision_eur": prec, "kind": "plan"}
                )
                ov_plan_map[fy] = amt
            else:
                ov_results.append(
                    {"fiscal_year": fy, "amount_eur": amt, "precision_eur": prec, "kind": "actual"}
                )
                ov_res_map[fy] = amt

        acc_results: list[dict[str, Any]] = []
        acc_map: dict[int, int] = {}
        if account:
            for fy in sorted(accounts_by_year):
                val = _extract_account_closing_amount(accounts_by_year[fy], account)
                if val is not None:
                    acc_results.append(
                        {
                            "fiscal_year": int(fy),
                            "amount_eur": int(val),
                            "precision_eur": 1,
                            "kind": "actual",
                        }
                    )
                    acc_map[int(fy)] = int(val)

        ov_only = [p for p in ov_results if int(p["fiscal_year"]) not in acc_map]
        combined_actuals = {**ov_res_map, **acc_map}
        tail = _compute_budget_history_tail(combined_actuals, break_years)

        entry = {
            "code": code,
            "subject": subject,
            "label_de": str(ln.get("label_de") or ""),
            "label_en": str(ln.get("label_en") or ""),
            "account": account,
            "overview_results": ov_results,
            "overview_plans": ov_plans,
            "accounts_results": acc_results,
            "overview_only_results": ov_only,
            "unbroken_tail": tail,
        }
        lines_out.append(entry)
        if subject is not None:
            by_subject[subject] = entry
            acc_maps_by_subject[subject] = acc_map
            ov_res_maps_by_subject[subject] = ov_res_map
            ov_plan_maps_by_subject[subject] = ov_plan_map

    # Newest annual-accounts tax ranking (descending among the 4 main municipal taxes).
    main_acc_years = [yr for subj in _MAIN_TAX_SUBJECTS for yr in acc_maps_by_subject.get(subj, {})]
    newest_accounts_tax_ranking: dict[str, Any] | None = None
    if main_acc_years:
        newest_acc_year = max(main_acc_years)
        rank_items: list[dict[str, Any]] = []
        for subj in _MAIN_TAX_SUBJECTS:
            val = acc_maps_by_subject.get(subj, {}).get(newest_acc_year)
            if val is not None:
                rank_items.append(
                    {
                        "subject": subj,
                        "code": str(by_subject[subj]["code"]),
                        "amount_eur": int(val),
                    }
                )
        rank_items.sort(key=lambda item: (-int(item["amount_eur"]), str(item["subject"])))
        if rank_items:
            newest_accounts_tax_ranking = {
                "fiscal_year": newest_acc_year,
                "items": rank_items,
            }

    # Newest planned year among the 4 main municipal taxes.
    main_plan_years = [
        yr for subj in _MAIN_TAX_SUBJECTS for yr in ov_plan_maps_by_subject.get(subj, {})
    ]
    newest_plan_tax_year = max(main_plan_years) if main_plan_years else None

    # Newest shared year between overview results and annual accounts for key grants & district levy.
    kg_ov = ov_res_maps_by_subject.get("key_grants", {})
    kg_acc = acc_maps_by_subject.get("key_grants", {})
    dl_ov = ov_res_maps_by_subject.get("district_levy", {})
    dl_acc = acc_maps_by_subject.get("district_levy", {})
    shared_ds_years = sorted(
        set(kg_ov) & set(kg_acc) & set(dl_ov) & set(dl_acc),
        reverse=True,
    )
    district_state_shared_year_diff: dict[str, Any] | None = None
    if shared_ds_years:
        yr = shared_ds_years[0]
        diff_items = [
            {
                "subject": "key_grants",
                "code": str(by_subject["key_grants"]["code"]),
                "accounts_eur": int(kg_acc[yr]),
                "overview_eur": int(kg_ov[yr]),
                "diff_eur": int(kg_acc[yr]) - int(kg_ov[yr]),
            },
            {
                "subject": "district_levy",
                "code": str(by_subject["district_levy"]["code"]),
                "accounts_eur": int(dl_acc[yr]),
                "overview_eur": int(dl_ov[yr]),
                "diff_eur": int(dl_acc[yr]) - int(dl_ov[yr]),
            },
        ]
        district_state_shared_year_diff = {"fiscal_year": yr, "items": diff_items}

    # Unbroken post-break summary for key grants & district levy (for Q4 sentence).
    kg_entry = by_subject.get("key_grants")
    dl_entry = by_subject.get("district_levy")
    district_state_summary: dict[str, Any] | None = None
    if kg_entry is not None and dl_entry is not None:
        kg_tail = kg_entry["unbroken_tail"]
        dl_tail = dl_entry["unbroken_tail"]
        if (
            kg_tail["has_span"]
            and kg_tail["from_year"] is not None
            and kg_tail["to_year"] is not None
            and dl_tail["to_year"] is not None
            and kg_tail["to_year"] == dl_tail["to_year"]
        ):
            district_state_summary = {
                "from_year": int(kg_tail["from_year"]),
                "to_year": int(kg_tail["to_year"]),
                "has_span": True,
                "key_grants_from_eur": int(kg_tail["from_amount_eur"]),
                "key_grants_to_eur": int(kg_tail["to_amount_eur"]),
                "district_levy_to_eur": int(dl_tail["to_amount_eur"]),
            }
        elif kg_tail["to_year"] is not None and dl_tail["to_year"] is not None:
            district_state_summary = {
                "from_year": None,
                "to_year": int(kg_tail["to_year"]),
                "has_span": False,
                "key_grants_from_eur": None,
                "key_grants_to_eur": int(kg_tail["to_amount_eur"]),
                "district_levy_to_eur": int(dl_tail["to_amount_eur"]),
            }

    return {
        "breaks": breaks,
        "lines": lines_out,
        "newest_accounts_tax_ranking": newest_accounts_tax_ranking,
        "newest_plan_tax_year": newest_plan_tax_year,
        "district_state_shared_year_diff": district_state_shared_year_diff,
        "district_state_summary": district_state_summary,
        "taxes_kind": _find_taxes_kind_ref(budget, accounts_by_year, task_indexes),
    }


def build_series_answer_from_loaders(
    *,
    release: Mapping[str, Any],
    area: Mapping[str, Any],
    budget: Mapping[str, Any],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    accounts_docs_by_year: Mapping[int, Mapping[str, Any]],
    profile: StateProfile,
    refile_source_slugs: Mapping[tuple[int, str, str, int, int | None, int | None], str]
    | None = None,
    units_by_plan_year: Mapping[int, Mapping[str, Any]] | None = None,
    units_with_own_result_by_plan_year: Mapping[int, frozenset[str]] | None = None,
    tax_overview: Mapping[str, Any] | None = None,
    accounts_by_year: Mapping[int, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build ``SeriesList`` payload for ``GET /v1/budget/{ars}/series``."""
    task_indexes = {
        py: idx
        for py, tree in task_trees_by_plan_year.items()
        if (
            idx := _index_lens_tree(
                tree,
                units_by_slug=None if units_by_plan_year is None else units_by_plan_year.get(py),
                units_with_own_result=(
                    None
                    if units_with_own_result_by_plan_year is None
                    else units_with_own_result_by_plan_year.get(py)
                ),
            )
        )
        is not None
    }
    plan_years_desc = sorted(
        {int(p["plan_year"]) for p in (budget.get("plans") or ())}, reverse=True
    )
    navigable = _navigable_years(budget)  # newest first
    navigable_asc = sorted(navigable, key=lambda y: int(y["fiscal_year"]))
    planning_years = _planning_years(budget)  # oldest first
    window_ten = navigable_asc[-TREND_PART_SPARKLINE_MAX_YEARS:]

    # Collect unique trackable nodes (root, area, group); newest plan wins metadata.
    meta_by_id: dict[str, dict[str, Any]] = {}
    for py in plan_years_desc:
        idx = task_indexes.get(py)
        if idx is None:
            continue
        for node in idx.by_id.values():
            nkind = str(node.get("kind") or "")
            if nkind not in _TRACKABLE_KINDS:
                continue
            nid = str(node["id"])
            if nid in meta_by_id:
                continue
            trail = [
                {
                    "id": str(step["id"]),
                    "kind": str(step["kind"]),
                    "label": normalize_printed_label(str(step.get("label") or "")),
                    "code": step.get("code"),
                }
                for step in _get_trail(idx, nid)
                if str(step.get("kind") or "") in _TRACKABLE_KINDS
            ]
            meta_by_id[nid] = {
                "id": nid,
                "kind": nkind,
                "label": normalize_printed_label(str(node.get("label") or "")),
                "code": node.get("code"),
                "newest_plan_year": py,
                "trail": trail,
            }

    def _read_task_fig(
        plan_year: int, node_id: str, node_kind: str, fiscal_year: int, role: str
    ) -> Mapping[str, Any] | None:
        idx = task_indexes.get(plan_year)
        if idx is None:
            return None
        node = idx.by_id.get(node_id)
        if node is None or str(node.get("kind")) != node_kind:
            return None
        return _get_col_figure(node.get("figures"), fiscal_year, role)

    nodes_out: list[dict[str, Any]] = []
    # Deterministic order: root first, then remaining nodes in insertion order (newest plan preorder).
    ordered_ids = sorted(
        meta_by_id,
        key=lambda nid: (
            0 if meta_by_id[nid]["kind"] == "root" else 1,
            list(meta_by_id).index(nid),
        ),
    )

    for nid in ordered_ids:
        meta = meta_by_id[nid]
        nkind = str(meta["kind"])
        show_income_and_result = nkind == "root"
        year_rows: list[dict[str, Any]] = []
        planned_result_by_year: dict[int, int] = {}
        supp_result_plan_years: set[int] = set()
        nav_present: list[int] = []

        for fy in navigable:
            fy_year = int(fy["fiscal_year"])
            root_acc = nkind == "root" and _has_accounts_result(fy)
            plan_act = _has_plan_actual_column(fy)
            best = fy["best"]
            planned = fy.get("planned")

            actual_fig = (
                _read_task_fig(int(best["plan_year"]), nid, nkind, fy_year, str(best["role"]))
                if (not root_acc and plan_act)
                else None
            )
            planned_fig = (
                _read_task_fig(int(planned["plan_year"]), nid, nkind, fy_year, str(planned["role"]))
                if isinstance(planned, Mapping)
                else None
            )
            acc = fy.get("accounts")
            acc_totals = acc.get("totals") if isinstance(acc, Mapping) else None
            actual_exp = (
                (int(acc_totals["expenses"]) if acc_totals.get("expenses") is not None else None)
                if root_acc and isinstance(acc_totals, Mapping)
                else (
                    int(actual_fig["expenses"])
                    if actual_fig is not None and actual_fig.get("expenses") is not None
                    else None
                )
            )
            planned_exp = (
                int(planned_fig["expenses"])
                if planned_fig is not None and planned_fig.get("expenses") is not None
                else None
            )
            if actual_exp is None and planned_exp is None:
                continue
            nav_present.append(fy_year)

            planned_res_raw = (
                planned_fig.get("result")
                if planned_fig is not None
                else (
                    (planned.get("totals") or {}).get("result")
                    if nkind == "root" and isinstance(planned, Mapping)
                    else None
                )
            )
            if planned_res_raw is not None:
                planned_result_by_year[fy_year] = int(planned_res_raw)

            actual_measure: dict[str, Any] | None = None
            if actual_exp is not None:
                if root_acc and isinstance(acc, Mapping) and isinstance(acc_totals, Mapping):
                    acc_doc = accounts_docs_by_year.get(fy_year)
                    acc_corr = _accounts_result_corrections(
                        acc_doc,
                        fy_year,
                        None if show_income_and_result else "expenses",
                        profile=profile,
                    )
                    best_idx = task_indexes.get(int(best["plan_year"]))
                    desc_slugs = _descendant_corrected_unit_slugs(
                        acc_doc, best_idx, nid, fy_year, "actual", profile=profile
                    )
                    doc_tot = max(len(acc_corr), len(_doc_corrections(acc_doc)))
                    actual_measure = {
                        "expenses_eur": actual_exp,
                        "income_eur": int(acc_totals["income"])
                        if acc_totals.get("income") is not None
                        else None,
                        "result_eur": int(acc_totals["result"])
                        if acc_totals.get("result") is not None
                        else None,
                        "source_kind": "accounts",
                        "source_plan_year": fy_year,
                        "column_role": "actual",
                        "figure_kind": "annual_accounts",
                        "source_sha256": (
                            str(acc["sha256"])
                            if isinstance(acc, Mapping) and acc.get("sha256")
                            else None
                        ),
                        "held_back_count": 0,
                        "held_back_tables": [],
                        "corrected_count": len(acc_corr),
                        "doc_total_corrections": doc_tot,
                        "corrections": acc_corr,
                        "expenses_corrections": [
                            c for c in acc_corr if correction_affects_total(c, "expenses")
                        ],
                        "descendant_corrected_unit_slugs": desc_slugs,
                        "supplement_changed": False,
                        "supplement_number": None,
                    }
                else:
                    act_py = int(best["plan_year"])
                    act_role = str(best["role"])
                    act_plan = plans_by_year.get(act_py)
                    act_doc = act_plan.get("document") if isinstance(act_plan, Mapping) else None
                    act_idx = task_indexes.get(act_py)
                    act_hb = _node_column_result_held_back_count(
                        act_doc, act_idx, nid, budget, act_py, fy_year, act_role
                    )
                    act_hb_tables = _node_column_result_held_back_tables(
                        act_doc, act_idx, nid, budget, act_py, fy_year, act_role
                    )
                    act_corr = _node_result_corrections(
                        act_doc,
                        act_idx,
                        nid,
                        fy_year,
                        act_role,
                        None if show_income_and_result else "expenses",
                        profile=profile,
                    )
                    desc_slugs = _descendant_corrected_unit_slugs(
                        act_doc, act_idx, nid, fy_year, act_role, profile=profile
                    )
                    doc_tot = (
                        max(len(act_corr), len(_doc_corrections(act_doc)))
                        if nkind == "root" and act_doc is not None
                        else len(act_corr)
                    )
                    act_inc_raw = (
                        actual_fig.get("income")
                        if actual_fig is not None
                        else ((best.get("totals") or {}).get("income") if nkind == "root" else None)
                    )
                    act_res_raw = (
                        actual_fig.get("result")
                        if actual_fig is not None
                        else ((best.get("totals") or {}).get("result") if nkind == "root" else None)
                    )
                    actual_measure = {
                        "expenses_eur": actual_exp,
                        "income_eur": int(act_inc_raw) if act_inc_raw is not None else None,
                        "result_eur": int(act_res_raw) if act_res_raw is not None else None,
                        "source_kind": "plan",
                        "source_plan_year": act_py,
                        "column_role": act_role,
                        "figure_kind": figure_kind_for_column("budget_plan", act_role),
                        "source_sha256": str(act_doc["sha256"])
                        if isinstance(act_doc, Mapping) and act_doc.get("sha256")
                        else None,
                        "held_back_count": act_hb,
                        "held_back_tables": act_hb_tables,
                        "corrected_count": len(act_corr),
                        "doc_total_corrections": doc_tot,
                        "corrections": act_corr,
                        "expenses_corrections": [
                            c for c in act_corr if correction_affects_total(c, "expenses")
                        ],
                        "descendant_corrected_unit_slugs": desc_slugs,
                        "supplement_changed": False,
                        "supplement_number": None,
                    }

            planned_measure: dict[str, Any] | None = None
            if planned_exp is not None and isinstance(planned, Mapping):
                p_py = int(planned["plan_year"])
                p_role = str(planned["role"])
                p_plan = plans_by_year.get(p_py)
                p_doc = p_plan.get("document") if isinstance(p_plan, Mapping) else None
                p_idx = task_indexes.get(p_py)
                p_hb = _node_column_result_held_back_count(
                    p_doc, p_idx, nid, budget, p_py, fy_year, p_role
                )
                p_hb_tables = _node_column_result_held_back_tables(
                    p_doc, p_idx, nid, budget, p_py, fy_year, p_role
                )
                p_corr = _node_result_corrections(
                    p_doc,
                    p_idx,
                    nid,
                    fy_year,
                    p_role,
                    None if show_income_and_result else "expenses",
                    profile=profile,
                )
                desc_slugs = _descendant_corrected_unit_slugs(
                    p_doc, p_idx, nid, fy_year, p_role, profile=profile
                )
                doc_tot = (
                    max(len(p_corr), len(_doc_corrections(p_doc)))
                    if nkind == "root" and p_doc is not None
                    else len(p_corr)
                )
                p_inc_raw = (
                    planned_fig.get("income")
                    if planned_fig is not None
                    else ((planned.get("totals") or {}).get("income") if nkind == "root" else None)
                )
                rep = planned_fig.get("replaced") if planned_fig is not None else None
                supp_changed = bool(
                    planned_fig is not None
                    and isinstance(rep, Mapping)
                    and (
                        planned_fig.get("expenses") != rep.get("expenses")
                        or (
                            show_income_and_result
                            and (
                                planned_fig.get("income") != rep.get("income")
                                or planned_fig.get("result") != rep.get("result")
                            )
                        )
                    )
                )
                supp_num = (
                    _latest_supplement_number(
                        p_plan.get("supplements") if isinstance(p_plan, Mapping) else None
                    )
                    if supp_changed
                    else None
                )
                if supp_num is not None:
                    supp_result_plan_years.add(p_py)
                planned_measure = {
                    "expenses_eur": planned_exp,
                    "income_eur": int(p_inc_raw) if p_inc_raw is not None else None,
                    "result_eur": int(planned_res_raw) if planned_res_raw is not None else None,
                    "source_kind": "plan",
                    "source_plan_year": p_py,
                    "column_role": p_role,
                    "figure_kind": figure_kind_for_column("budget_plan", p_role),
                    "source_sha256": str(p_doc["sha256"])
                    if isinstance(p_doc, Mapping) and p_doc.get("sha256")
                    else None,
                    "held_back_count": p_hb,
                    "held_back_tables": p_hb_tables,
                    "corrected_count": len(p_corr),
                    "doc_total_corrections": doc_tot,
                    "corrections": p_corr,
                    "expenses_corrections": [
                        c for c in p_corr if correction_affects_total(c, "expenses")
                    ],
                    "descendant_corrected_unit_slugs": desc_slugs,
                    "supplement_changed": supp_changed,
                    "supplement_number": supp_num,
                }

            best_is_actual = actual_measure is not None
            best_m = actual_measure if best_is_actual else planned_measure
            assert best_m is not None
            diff_eur = (
                actual_exp - planned_exp
                if actual_exp is not None and planned_exp is not None
                else None
            )
            has_hb = (actual_measure is not None and actual_measure["held_back_count"] > 0) or (
                planned_measure is not None and planned_measure["held_back_count"] > 0
            )
            has_corr = (actual_measure is not None and actual_measure["corrected_count"] > 0) or (
                planned_measure is not None and planned_measure["corrected_count"] > 0
            )
            year_rows.append(
                {
                    "fiscal_year": fy_year,
                    "status": str(fy["status"]),
                    "is_planning": False,
                    "actual": actual_measure,
                    "planned": planned_measure,
                    "planning": None,
                    "best_basis": "actual" if best_is_actual else "plan",
                    "figure_kind": best_m["figure_kind"],
                    "best_income_eur": best_m["income_eur"],
                    "best_expenses_eur": best_m["expenses_eur"],
                    "best_result_eur": best_m["result_eur"],
                    "diff_eur": diff_eur,
                    "has_held_back": has_hb,
                    "has_corrected": has_corr,
                    "level_target": _resolve_trend_level_target(task_indexes, fy, nid),
                }
            )

        planning_rows: list[dict[str, Any]] = []
        for fy in planning_years:
            fy_year = int(fy["fiscal_year"])
            best = fy["best"]
            p_py = int(best["plan_year"])
            p_role = str(best["role"])
            fig = _read_task_fig(p_py, nid, nkind, fy_year, p_role)
            p_exp_raw = (
                fig.get("expenses")
                if fig is not None
                else ((best.get("totals") or {}).get("expenses") if nkind == "root" else None)
            )
            if p_exp_raw is None:
                continue
            p_exp = int(p_exp_raw)
            p_inc_raw = (
                fig.get("income")
                if fig is not None
                else ((best.get("totals") or {}).get("income") if nkind == "root" else None)
            )
            p_res_raw = (
                fig.get("result")
                if fig is not None
                else ((best.get("totals") or {}).get("result") if nkind == "root" else None)
            )
            p_plan = plans_by_year.get(p_py)
            p_doc = p_plan.get("document") if isinstance(p_plan, Mapping) else None
            p_idx = task_indexes.get(p_py)
            p_hb = _node_column_result_held_back_count(
                p_doc, p_idx, nid, budget, p_py, fy_year, p_role
            )
            p_hb_tables = _node_column_result_held_back_tables(
                p_doc, p_idx, nid, budget, p_py, fy_year, p_role
            )
            p_corr = _node_result_corrections(
                p_doc,
                p_idx,
                nid,
                fy_year,
                p_role,
                None if show_income_and_result else "expenses",
                profile=profile,
            )
            doc_tot = (
                max(len(p_corr), len(_doc_corrections(p_doc)))
                if nkind == "root" and p_doc is not None
                else len(p_corr)
            )
            planning_measure = {
                "expenses_eur": p_exp,
                "income_eur": int(p_inc_raw) if p_inc_raw is not None else None,
                "result_eur": int(p_res_raw) if p_res_raw is not None else None,
                "source_kind": "plan",
                "source_plan_year": p_py,
                "column_role": p_role,
                "figure_kind": figure_kind_for_column("budget_plan", p_role),
                "source_sha256": str(p_doc["sha256"])
                if isinstance(p_doc, Mapping) and p_doc.get("sha256")
                else None,
                "held_back_count": p_hb,
                "held_back_tables": p_hb_tables,
                "corrected_count": len(p_corr),
                "doc_total_corrections": doc_tot,
                "corrections": p_corr,
                "expenses_corrections": [
                    c for c in p_corr if correction_affects_total(c, "expenses")
                ],
                "descendant_corrected_unit_slugs": [],
                "supplement_changed": False,
                "supplement_number": None,
            }
            planning_rows.append(
                {
                    "fiscal_year": fy_year,
                    "status": "planning",
                    "is_planning": True,
                    "actual": None,
                    "planned": None,
                    "planning": planning_measure,
                    "best_basis": "planning",
                    "figure_kind": planning_measure["figure_kind"],
                    "best_income_eur": planning_measure["income_eur"],
                    "best_expenses_eur": p_exp,
                    "best_result_eur": planning_measure["result_eur"],
                    "diff_eur": None,
                    "has_held_back": p_hb > 0,
                    "has_corrected": len(p_corr) > 0,
                    "level_target": None,
                }
            )

        all_rows = sorted([*year_rows, *planning_rows], key=lambda r: int(r["fiscal_year"]))
        present_years_set = {int(r["fiscal_year"]) for r in all_rows}
        gap_years = (
            [
                y
                for y in range(min(present_years_set), max(present_years_set) + 1)
                if y not in present_years_set
            ]
            if present_years_set
            else []
        )

        rows_desc = list(reversed(all_rows))
        newest_act_row = next((r for r in rows_desc if r["actual"] is not None), None)
        newest_pln_row = next((r for r in rows_desc if r["planned"] is not None), None)
        newest_actual = (
            {
                "fiscal_year": int(newest_act_row["fiscal_year"]),
                "amount_eur": int(newest_act_row["actual"]["expenses_eur"]),
                "figure_kind": newest_act_row["actual"]["figure_kind"],
                "held_back": int(newest_act_row["actual"]["held_back_count"]) > 0,
                "corrected": int(newest_act_row["actual"]["corrected_count"]) > 0,
            }
            if newest_act_row is not None
            else None
        )
        newest_plan = (
            {
                "fiscal_year": int(newest_pln_row["fiscal_year"]),
                "amount_eur": int(newest_pln_row["planned"]["expenses_eur"]),
                "figure_kind": newest_pln_row["planned"]["figure_kind"],
                "held_back": int(newest_pln_row["planned"]["held_back_count"]) > 0,
                "corrected": int(newest_pln_row["planned"]["corrected_count"]) > 0,
            }
            if newest_pln_row is not None
            else None
        )

        planning_trajectory: list[dict[str, Any]] = []
        if show_income_and_result and planning_rows:
            traj_by_year: dict[int, tuple[int, str]] = {}
            src_py = int(planning_rows[0]["planning"]["source_plan_year"])
            if src_py in planned_result_by_year:
                traj_by_year[src_py] = (planned_result_by_year[src_py], "planned")
            for pr in planning_rows:
                if pr["best_result_eur"] is not None:
                    traj_by_year[int(pr["fiscal_year"])] = (
                        int(pr["best_result_eur"]),
                        "financial_planning",
                    )
            planning_trajectory = [
                {
                    "fiscal_year": y,
                    "result_eur": traj_by_year[y][0],
                    "figure_kind": traj_by_year[y][1],
                }
                for y in sorted(traj_by_year)
            ]

        newest_year_status = _compute_newest_year_status(
            budget=budget,
            node_id=nid,
            navigable=navigable,
            rows=all_rows,
            plans_by_year=plans_by_year,
            task_indexes=task_indexes,
        )
        breaks = _compute_node_series_breaks(all_rows, gap_years, newest_year_status)

        # Direct trackable children (area / group) across all released plans.
        child_meta: dict[str, dict[str, Any]] = {}
        has_unit_children = False
        for py in plan_years_desc:
            idx = task_indexes.get(py)
            if idx is None:
                continue
            for child in idx.children_by_parent.get(nid, ()):
                ckind = str(child.get("kind") or "")
                if ckind == "unit":
                    has_unit_children = True
                    continue
                if ckind not in ("area", "group"):
                    continue
                cid = str(child["id"])
                if cid in child_meta:
                    continue
                figs = child.get("figures") or ()
                newest_col = next((f for f in figs if f.get("role") == "plan"), None) or (
                    figs[0] if figs else None
                )
                sort_amt = (
                    int(newest_col["expenses"])
                    if newest_col is not None and newest_col.get("expenses") is not None
                    else 0
                )
                child_meta[cid] = {
                    "id": cid,
                    "kind": ckind,
                    "label": normalize_printed_label(str(child.get("label") or "")),
                    "code": child.get("code"),
                    "sort_amount_eur": sort_amt,
                    "newest_plan_year": py,
                }

        parts_out: list[dict[str, Any]] = []
        for part in sorted(
            child_meta.values(),
            key=lambda p: (-int(p["sort_amount_eur"]), _de_sort_key(str(p["label"]))),
        ):
            pid = str(part["id"])
            pkind = str(part["kind"])
            p_newest_act: dict[str, Any] | None = None
            p_newest_pln: dict[str, Any] | None = None
            for fy in navigable:
                fy_year = int(fy["fiscal_year"])
                if p_newest_act is None and _has_plan_actual_column(fy):
                    b_py = int(fy["best"]["plan_year"])
                    b_role = str(fy["best"]["role"])
                    fig = _read_task_fig(b_py, pid, pkind, fy_year, b_role)
                    if fig is not None and fig.get("expenses") is not None:
                        b_plan = plans_by_year.get(b_py)
                        b_doc = b_plan.get("document") if isinstance(b_plan, Mapping) else None
                        p_newest_act = {
                            "fiscal_year": fy_year,
                            "amount_eur": int(fig["expenses"]),
                            "figure_kind": figure_kind_for_column("budget_plan", b_role),
                            "held_back": _node_column_result_held_back_count(
                                b_doc, task_indexes.get(b_py), pid, budget, b_py, fy_year, b_role
                            )
                            > 0,
                        }
                if p_newest_pln is None and isinstance(fy.get("planned"), Mapping):
                    pl = fy["planned"]
                    p_py = int(pl["plan_year"])
                    p_role = str(pl["role"])
                    fig = _read_task_fig(p_py, pid, pkind, fy_year, p_role)
                    if fig is not None and fig.get("expenses") is not None:
                        p_plan = plans_by_year.get(p_py)
                        p_doc = p_plan.get("document") if isinstance(p_plan, Mapping) else None
                        p_newest_pln = {
                            "fiscal_year": fy_year,
                            "amount_eur": int(fig["expenses"]),
                            "figure_kind": figure_kind_for_column("budget_plan", p_role),
                            "held_back": _node_column_result_held_back_count(
                                p_doc, task_indexes.get(p_py), pid, budget, p_py, fy_year, p_role
                            )
                            > 0,
                        }
                if p_newest_act is not None and p_newest_pln is not None:
                    break

            def _read_best_for_part(
                fy_obj: Mapping[str, Any], _pid: str = pid, _pkind: str = pkind
            ) -> tuple[int | None, bool, str | None]:
                y_num = int(fy_obj["fiscal_year"])
                if _has_plan_actual_column(fy_obj):
                    b_role = str(fy_obj["best"]["role"])
                    f = _read_task_fig(
                        int(fy_obj["best"]["plan_year"]),
                        _pid,
                        _pkind,
                        y_num,
                        b_role,
                    )
                    if f is not None and f.get("expenses") is not None:
                        return (
                            int(f["expenses"]),
                            True,
                            figure_kind_for_column("budget_plan", b_role),
                        )
                pl_obj = fy_obj.get("planned")
                if isinstance(pl_obj, Mapping):
                    p_role = str(pl_obj["role"])
                    f = _read_task_fig(int(pl_obj["plan_year"]), _pid, _pkind, y_num, p_role)
                    if f is not None and f.get("expenses") is not None:
                        return (
                            int(f["expenses"]),
                            False,
                            figure_kind_for_column("budget_plan", p_role),
                        )
                return (None, _has_plan_actual_column(fy_obj), None)

            window_pts = [(fy, *_read_best_for_part(fy)) for fy in window_ten]
            if all(val is None for _, val, _, _ in window_pts):
                own_present = [
                    (fy, val, is_act, fk)
                    for fy in navigable_asc
                    for val, is_act, fk in (_read_best_for_part(fy),)
                    if val is not None
                ][-TREND_PART_SPARKLINE_MAX_YEARS:]
                spark_pts = own_present
            else:
                spark_pts = window_pts

            parts_out.append(
                {
                    **part,
                    "newest_actual": p_newest_act,
                    "newest_plan": p_newest_pln,
                    "sparkline_points": [
                        {
                            "fiscal_year": int(fy["fiscal_year"]),
                            "amount_eur": val,
                            "is_actual": is_act,
                            "figure_kind": fk,
                        }
                        for fy, val, is_act, fk in spark_pts
                    ],
                }
            )

        nodes_out.append(
            {
                **meta,
                "navigable_years_present": sorted(nav_present),
                "years": all_rows,
                "gap_years": gap_years,
                "breaks": breaks,
                "newest_actual": newest_actual,
                "newest_plan": newest_plan,
                "newest_year_status": newest_year_status,
                "planning_trajectory": planning_trajectory,
                "has_any_planning": bool(planning_rows),
                "supplemented_result_plan_years": sorted(supp_result_plan_years),
                "parts": parts_out,
                "has_unit_children": has_unit_children,
            }
        )

    return {
        "release": dict(release),
        "area": dict(area),
        "nodes": nodes_out,
        "investments_years": _build_investments_trend_years(budget, plans_by_year, task_indexes),
        "unit_links": _collect_unit_links(
            plans_by_year,
            task_indexes,
            refile_source_slugs=refile_source_slugs,
        ),
        "tax_and_levy_history": _build_tax_and_levy_history(
            budget=budget,
            tax_overview=tax_overview,
            accounts_by_year=accounts_by_year or {},
            task_indexes=task_indexes,
        ),
    }


# ---------------------------------------------------------------------------
# PublishedRelease entrypoints & release-time check builders
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReleaseSeriesContext:
    """Prebuilt budget, plans, lens trees and accounts shared across one freeze or release."""

    budget: Mapping[str, Any]
    plans_by_year: Mapping[int, Mapping[str, Any]]
    task_trees: Mapping[int, Mapping[str, Any]]
    dept_trees: Mapping[int, Mapping[str, Any]]
    accounts_by_year: Mapping[int, Mapping[str, Any]]
    accounts_docs_by_year: Mapping[int, Mapping[str, Any]]
    tax_overview: Mapping[str, Any] | None = None


def _load_release_context(
    data: PublishedRelease,
    ars: str,
    *,
    product_areas: Mapping[str, str] | None = None,
    include_department: bool = False,
) -> ReleaseSeriesContext:
    from haushalt.answers import get_accounts, get_budget, get_lens, get_plan

    budget = get_budget(data, ars)
    plans_by_year: dict[int, dict[str, Any]] = {}
    task_trees: dict[int, dict[str, Any]] = {}
    dept_trees: dict[int, dict[str, Any]] = {}
    for p_entry in budget.get("plans") or ():
        py = int(p_entry["plan_year"])
        plan = get_plan(data, ars, py)
        plans_by_year[py] = plan
        lenses = plan.get("lenses") or ()
        if "task" in lenses:
            task_trees[py] = get_lens(data, ars, py, "task", product_areas=product_areas)
        if include_department and "department" in lenses:
            dept_trees[py] = get_lens(data, ars, py, "department", product_areas=product_areas)

    accounts_by_year: dict[int, dict[str, Any]] = {}
    accounts_docs_by_year: dict[int, dict[str, Any]] = {}
    for fy in _navigable_years(budget):
        fy_year = int(fy["fiscal_year"])
        if _has_accounts_result(fy):
            acc = get_accounts(data, ars, fy_year, mismatches=[])
            accounts_by_year[fy_year] = acc
            if isinstance(acc.get("document"), Mapping):
                accounts_docs_by_year[fy_year] = dict(acc["document"])

    return ReleaseSeriesContext(
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees=task_trees,
        dept_trees=dept_trees,
        accounts_by_year=accounts_by_year,
        accounts_docs_by_year=accounts_docs_by_year,
    )


def available_navigable_years(data: PublishedRelease, ars: str) -> tuple[int, ...]:
    """Return every navigable fiscal year (status actual/plan) in ``data`` for ``ars``, ascending."""
    from haushalt.answers import get_budget

    budget = get_budget(data, ars)
    return tuple(sorted(int(fy["fiscal_year"]) for fy in _navigable_years(budget)))


def compute_flow_checks(
    data: PublishedRelease,
    *,
    product_areas: Mapping[str, str] | None = None,
    context: ReleaseSeriesContext | None = None,
) -> tuple[FlowCheckRow, ...]:
    """Compute every ``published.haushalt_flow_check`` row for ``data`` during release."""
    from haushalt.answers import FlowCheckRow, _area_dict, _release_dict

    ars = data.release.ars
    ctx = context or _load_release_context(data, ars, product_areas=product_areas)
    rel = _release_dict(data.release)
    area = _area_dict(data.release)
    rows: list[FlowCheckRow] = []

    for fy in sorted(_navigable_years(ctx.budget), key=lambda y: int(y["fiscal_year"])):
        fy_year = int(fy["fiscal_year"])
        ans = build_flow_answer_from_loaders(
            release=rel,
            area=area,
            fiscal_year=fy_year,
            fy_entry=fy,
            accounts_payload=ctx.accounts_by_year.get(fy_year),
            load_task_lens=ctx.task_trees.get,
            budget=ctx.budget,
            plans_by_year=ctx.plans_by_year,
            stored_checks={},
            require_stored_checks=False,
        )
        for view_basis in ("default", "planned"):
            v = ans.get(view_basis)
            if not isinstance(v, Mapping):
                continue
            chk = v["check"]
            rows.append(
                FlowCheckRow(
                    ars=ars,
                    fiscal_year=fy_year,
                    view_basis=view_basis,
                    source_kind=str(v["source_kind"]),
                    source_plan_year=int(v["source_plan_year"]),
                    column_role=str(v["column_role"]),
                    status=str(chk["status"]),
                    root_income_eur=chk["root_income_eur"],
                    income_sum_eur=chk["income_sum_eur"],
                    income_gap_eur=chk["income_gap_eur"],
                    income_tolerance_eur=int(chk["income_tolerance_eur"]),
                    root_expenses_eur=chk["root_expenses_eur"],
                    expenses_sum_eur=chk["expenses_sum_eur"],
                    expenses_gap_eur=chk["expenses_gap_eur"],
                    expenses_tolerance_eur=int(chk["expenses_tolerance_eur"]),
                )
            )
    return tuple(rows)


def compute_investment_checks(
    data: PublishedRelease,
    *,
    product_areas: Mapping[str, str] | None = None,
    context: ReleaseSeriesContext | None = None,
) -> tuple[InvestmentCheckRow, ...]:
    """Compute every ``published.haushalt_investment_check`` row for ``data`` during release."""
    from haushalt.answers import InvestmentCheckRow, _area_dict, _release_dict

    ars = data.release.ars
    ctx = context or _load_release_context(
        data, ars, product_areas=product_areas, include_department=True
    )
    rel = _release_dict(data.release)
    area = _area_dict(data.release)
    rows: list[InvestmentCheckRow] = []

    for fy in sorted(_navigable_years(ctx.budget), key=lambda y: int(y["fiscal_year"])):
        fy_year = int(fy["fiscal_year"])
        ans = build_investments_answer_from_loaders(
            release=rel,
            area=area,
            fiscal_year=fy_year,
            fy_entry=fy,
            load_task_lens=ctx.task_trees.get,
            load_dept_lens=ctx.dept_trees.get,
            stored_checks={},
            require_stored_checks=False,
        )
        for view_basis in ("default", "planned"):
            v = ans.get(view_basis)
            if not isinstance(v, Mapping):
                continue
            chk = v["check"]
            rows.append(
                InvestmentCheckRow(
                    ars=ars,
                    fiscal_year=fy_year,
                    view_basis=view_basis,
                    source_kind=str(v["source_kind"]),
                    source_plan_year=v["source_plan_year"],
                    column_role=v["column_role"],
                    is_accounts_fallback=bool(v["is_accounts_fallback"]),
                    status=str(chk["status"]),
                    units_sum_eur=chk["units_sum_eur"],
                    root_total_eur=chk["root_total_eur"],
                    undistributed_eur=chk["undistributed_eur"],
                    gap_eur=chk["gap_eur"],
                    unit_count=int(chk["unit_count"]),
                    whole_budget_diffs=tuple(
                        dict(d) for d in v.get("whole_budget_financial_diffs") or ()
                    ),
                )
            )
    return tuple(rows)


def compute_result_checks(
    data: PublishedRelease,
    *,
    product_areas: Mapping[str, str] | None = None,
    context: ReleaseSeriesContext | None = None,
) -> tuple[ResultCheckRow, ...]:
    """Compute every ``published.haushalt_result_check`` row for ``data`` during release."""
    from haushalt.answers import ResultCheckRow

    ars = data.release.ars
    ctx = context or _load_release_context(
        data, ars, product_areas=product_areas, include_department=True
    )
    dept_indexes = {
        py: idx
        for py, tree in ctx.dept_trees.items()
        if (idx := _index_lens_tree(tree)) is not None
    }
    rows: list[ResultCheckRow] = []

    for fy in sorted(_navigable_years(ctx.budget), key=lambda y: int(y["fiscal_year"])):
        fy_year = int(fy["fiscal_year"])
        views: list[str] = ["default"]
        if _has_distinct_plan_root(fy):
            views.append("planned")
        for view_basis in views:
            src = fy["planned"] if view_basis == "planned" else fy["best"]
            src_py = int(src["plan_year"])
            src_role = str(src["role"])
            diffs = _compute_whole_budget_result_diffs(dept_indexes.get(src_py), fy_year, src_role)
            rows.append(
                ResultCheckRow(
                    ars=ars,
                    fiscal_year=fy_year,
                    view_basis=view_basis,
                    source_plan_year=src_py,
                    column_role=src_role,
                    whole_budget_diffs=tuple(dict(d) for d in diffs),
                )
            )
    return tuple(rows)


def _units_by_plan_year(data: PublishedRelease) -> dict[int, dict[str, Any]]:
    by_py: dict[int, dict[str, Any]] = {}
    for u in data.units:
        by_py.setdefault(int(u.plan_year), {})[u.slug] = u
    return by_py


def _units_with_own_result_by_plan_year(data: PublishedRelease) -> dict[int, frozenset[str]]:
    by_py: dict[int, set[str]] = {}
    for row in data.amounts:
        if row.statement == "result":
            by_py.setdefault(int(row.plan_year), set()).add(row.unit_slug)
    return {py: frozenset(slugs) for py, slugs in by_py.items()}


def build_series_answer(
    data: PublishedRelease,
    ars: str,
    *,
    product_areas: Mapping[str, str] | None = None,
    context: ReleaseSeriesContext | None = None,
) -> dict[str, Any]:
    """Build ``SeriesList`` payload from ``PublishedRelease``."""
    from haushalt.answers import _area_dict, _release_dict, get_tax_overview

    ctx = context or _load_release_context(data, ars, product_areas=product_areas)
    tax_overview = ctx.tax_overview if ctx.tax_overview is not None else get_tax_overview(data, ars)
    refile_source_slugs = {
        (
            doc.plan_year,
            corr.unit_slug,
            corr.statement,
            corr.part,
            corr.page,
            corr.source_line,
        ): corr.printed_unit_slug
        for doc in data.documents
        if doc.kind == "budget_plan"
        for corr in doc.corrections
        if corr.kind == "refile"
        and corr.printed_unit_slug is not None
        and (corr.page is not None or corr.source_line is not None)
    }
    return build_series_answer_from_loaders(
        release=_release_dict(data.release),
        area=_area_dict(data.release),
        budget=ctx.budget,
        plans_by_year=ctx.plans_by_year,
        task_trees_by_plan_year=ctx.task_trees,
        accounts_docs_by_year=ctx.accounts_docs_by_year,
        profile=data.profile,
        refile_source_slugs=refile_source_slugs,
        units_by_plan_year=_units_by_plan_year(data),
        units_with_own_result_by_plan_year=_units_with_own_result_by_plan_year(data),
        tax_overview=tax_overview,
        accounts_by_year=ctx.accounts_by_year,
    )


def build_comparisons_answer(
    data: PublishedRelease,
    ars: str,
    fiscal_year: int,
    *,
    product_areas: Mapping[str, str] | None = None,
    use_stored_checks: bool = True,
    require_stored_checks: bool = False,
    context: ReleaseSeriesContext | None = None,
) -> dict[str, Any]:
    """Build ``YearComparisons`` payload from ``PublishedRelease``."""
    from haushalt.answers import _area_dict, _release_dict

    ctx = context or _load_release_context(
        data, ars, product_areas=product_areas, include_department=True
    )
    stored = (
        {(c.fiscal_year, c.view_basis): c for c in data.result_checks if c.ars == ars}
        if use_stored_checks
        else {}
    )
    return build_comparisons_answer_from_loaders(
        release=_release_dict(data.release),
        area=_area_dict(data.release),
        fiscal_year=fiscal_year,
        budget=ctx.budget,
        plans_by_year=ctx.plans_by_year,
        task_trees_by_plan_year=ctx.task_trees,
        dept_trees_by_plan_year=ctx.dept_trees,
        accounts_docs_by_year=ctx.accounts_docs_by_year,
        profile=data.profile,
        stored_checks=stored,
        require_stored_checks=require_stored_checks and use_stored_checks,
        units_by_plan_year=_units_by_plan_year(data),
        units_with_own_result_by_plan_year=_units_with_own_result_by_plan_year(data),
    )


def build_flow_answer(
    data: PublishedRelease,
    ars: str,
    fiscal_year: int,
    *,
    product_areas: Mapping[str, str] | None = None,
    use_stored_checks: bool = True,
    require_stored_checks: bool = False,
    context: ReleaseSeriesContext | None = None,
) -> dict[str, Any]:
    """Build ``MoneyFlow`` payload from ``PublishedRelease``."""
    from haushalt.answers import _area_dict, _release_dict

    ctx = context or _load_release_context(data, ars, product_areas=product_areas)
    fy_entry = next(
        (y for y in _navigable_years(ctx.budget) if int(y["fiscal_year"]) == fiscal_year), None
    )
    if fy_entry is None:
        allowed = [str(int(y["fiscal_year"])) for y in _navigable_years(ctx.budget)]
        raise ProblemError(
            status=404,
            code="unknown_fiscal_year",
            title="Fiscal year not found",
            detail=f"No navigable fiscal year {fiscal_year} in this release.",
            allowed=allowed,
        )
    stored = (
        {(c.fiscal_year, c.view_basis): c for c in data.flow_checks if c.ars == ars}
        if use_stored_checks
        else {}
    )
    return build_flow_answer_from_loaders(
        release=_release_dict(data.release),
        area=_area_dict(data.release),
        fiscal_year=fiscal_year,
        fy_entry=fy_entry,
        accounts_payload=ctx.accounts_by_year.get(fiscal_year),
        load_task_lens=ctx.task_trees.get,
        budget=ctx.budget,
        plans_by_year=ctx.plans_by_year,
        stored_checks=stored,
        require_stored_checks=require_stored_checks and use_stored_checks,
    )


def build_investments_answer(
    data: PublishedRelease,
    ars: str,
    fiscal_year: int,
    *,
    product_areas: Mapping[str, str] | None = None,
    use_stored_checks: bool = True,
    require_stored_checks: bool = False,
    context: ReleaseSeriesContext | None = None,
) -> dict[str, Any]:
    """Build ``Investments`` payload from ``PublishedRelease``."""
    from haushalt.answers import _area_dict, _release_dict

    ctx = context or _load_release_context(
        data, ars, product_areas=product_areas, include_department=True
    )
    fy_entry = next(
        (y for y in _navigable_years(ctx.budget) if int(y["fiscal_year"]) == fiscal_year), None
    )
    if fy_entry is None:
        allowed = [str(int(y["fiscal_year"])) for y in _navigable_years(ctx.budget)]
        raise ProblemError(
            status=404,
            code="unknown_fiscal_year",
            title="Fiscal year not found",
            detail=f"No navigable fiscal year {fiscal_year} in this release.",
            allowed=allowed,
        )
    stored = (
        {(c.fiscal_year, c.view_basis): c for c in data.investment_checks if c.ars == ars}
        if use_stored_checks
        else {}
    )
    return build_investments_answer_from_loaders(
        release=_release_dict(data.release),
        area=_area_dict(data.release),
        fiscal_year=fiscal_year,
        fy_entry=fy_entry,
        load_task_lens=ctx.task_trees.get,
        load_dept_lens=ctx.dept_trees.get,
        stored_checks=stored,
        require_stored_checks=require_stored_checks and use_stored_checks,
    )
