"""Supplementary-budget before/after read-API answers and release-time checks.

Computes per-plan, per-unit, per-table, per-node and multi-year before-and-after
supplementary-budget comparisons for ``GET /v1/budget/{ars}/supplements``,
including dropped single accounts, preliminary-report rounding-precision checks,
and printed provenance pages, as well as the release-time verification rows
stored in ``published.haushalt_supplement_check``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from haushalt.caveats import figure_kind_for_column
from haushalt.income import (
    available_income_years,
    build_income_answer,
    chart_format_for_account_line,
    normalize_printed_label,
)
from haushalt.load import OVERALL_PLAN_UNIT
from haushalt.series import (
    ReleaseSeriesContext,
    build_series_answer,
    build_series_answer_from_loaders,
)
from haushaltsrecht import StateProfile

if TYPE_CHECKING:
    from haushalt.answers import PublishedRelease, SupplementCheckRow

__all__ = [
    "build_supplements_answer",
    "build_supplements_answer_from_loaders",
    "compute_supplement_checks",
]

SIGNED_TOTAL_BLOCKS: frozenset[str] = frozenset(
    {
        "ordinary_result",
        "financial",
        "result_before_internal",
        "result",
        "closing",
        "operating",
        "investing",
        "third_party_funds",
        "balance",
        "financing",
        "cash",
    }
)

_RESULT_SPECS: tuple[tuple[str, bool], ...] = (
    ("income", False),
    ("expenses", False),
    ("result", True),
)

_FINANCIAL_OVERALL_SPECS: tuple[tuple[str, bool], ...] = (
    ("operating_in", False),
    ("operating_out", False),
    ("operating", True),
    ("investing_in", False),
    ("investing_out", False),
    ("investing", True),
    ("balance", True),
    ("borrowing", False),
    ("repayment", False),
)

_FINANCIAL_NOTICE_SPECS: tuple[tuple[str, bool], ...] = (
    ("investing_in", False),
    ("investing_out", False),
    ("investing", True),
    ("borrowing", False),
    ("repayment", False),
)

_UNIT_FINANCIAL_SPECS: tuple[tuple[str, bool], ...] = (
    ("investing_out", False),
    ("investing_in", False),
    ("borrowing", False),
    ("repayment", False),
)


def _single_page_or_none(pages: Sequence[int | None]) -> int | None:
    valid = {int(p) for p in pages if p is not None and int(p) > 0}
    return next(iter(valid)) if len(valid) == 1 else None


def _find_supp_ref(
    supplements: Sequence[Mapping[str, Any]],
    number: int | None = None,
    sha256: str | None = None,
) -> Mapping[str, Any] | None:
    if not supplements:
        return None
    if sha256:
        for ref in supplements:
            if ref.get("sha256") == sha256:
                return ref
    if number is not None:
        for ref in supplements:
            if int(ref["number"]) == int(number):
                return ref
    return max(supplements, key=lambda r: int(r["number"]))


def _find_figure(
    figures: Sequence[Mapping[str, Any]] | None,
    fiscal_year: int | None,
    role: str,
) -> Mapping[str, Any] | None:
    for fig in figures or ():
        if fig.get("fiscal_year") == fiscal_year and fig.get("role") == role:
            return fig
    return None


def _find_figure_index(
    figures: Sequence[Mapping[str, Any]] | None,
    fiscal_year: int | None,
    role: str,
) -> int:
    for idx, fig in enumerate(figures or ()):
        if fig.get("fiscal_year") == fiscal_year and fig.get("role") == role:
            return idx
    return -1


def _has_accounts_result(fy_entry: Mapping[str, Any]) -> bool:
    acc = fy_entry.get("accounts")
    if not isinstance(acc, Mapping):
        return False
    totals = acc.get("totals")
    if not isinstance(totals, Mapping):
        return False
    return any(totals.get(k) is not None for k in ("income", "expenses", "result"))


def _has_plan_actual_column(fy_entry: Mapping[str, Any]) -> bool:
    best = fy_entry.get("best")
    return isinstance(best, Mapping) and best.get("role") == "actual"


def _is_accounts_only_actual(fy_entry: Mapping[str, Any]) -> bool:
    return _has_accounts_result(fy_entry) and not _has_plan_actual_column(fy_entry)


def _index_tree(
    tree: Mapping[str, Any] | None,
) -> tuple[
    Mapping[str, Any] | None,
    dict[str, Mapping[str, Any]],
    dict[str, list[Mapping[str, Any]]],
    dict[str, Mapping[str, Any]],
]:
    if not isinstance(tree, Mapping):
        return None, {}, {}, {}
    nodes = list(tree.get("nodes") or ())
    by_id: dict[str, Mapping[str, Any]] = {}
    children_by_parent: dict[str, list[Mapping[str, Any]]] = {}
    unit_by_slug: dict[str, Mapping[str, Any]] = {}
    root: Mapping[str, Any] | None = None
    for node in nodes:
        nid = str(node["id"])
        by_id[nid] = node
        parent = node.get("parent")
        if parent is None:
            if root is None:
                root = node
        else:
            children_by_parent.setdefault(str(parent), []).append(node)
        unit = node.get("unit")
        if node.get("kind") == "unit" and isinstance(unit, Mapping) and unit.get("slug"):
            unit_by_slug[str(unit["slug"])] = node
    return root, by_id, children_by_parent, unit_by_slug


def _task_area_code(
    by_id: Mapping[str, Mapping[str, Any]],
    node_id: str,
) -> str | None:
    chain: list[Mapping[str, Any]] = []
    cur = by_id.get(node_id)
    while cur is not None:
        chain.append(cur)
        parent = cur.get("parent")
        cur = by_id.get(str(parent)) if parent is not None else None
    chain.reverse()
    if len(chain) < 2:
        return None
    raw_code = chain[1].get("code")
    if raw_code is None:
        return None
    stripped = str(raw_code).strip()
    return stripped or None


def _is_within_tax_overview_precision(
    in_force_eur: int,
    original_eur: int,
    precision_eur: int,
) -> bool:
    """Return True when a rounded preliminary-report figure agrees within rounding precision."""
    return precision_eur > 1 and abs(in_force_eur - original_eur) <= precision_eur


def _index_known_tax_overview_accounts_by_row(
    income_view: Mapping[str, Any] | None,
    *,
    unit_slug: str | None = None,
) -> dict[int, dict[str, tuple[int, int]]]:
    """Index backend-accepted preliminary-report tax-overview accounts by result row."""
    by_row: dict[int, dict[str, tuple[int, int]]] = {}
    if not isinstance(income_view, Mapping):
        return by_row

    def _ingest(row_no: int, src: Mapping[str, Any] | None) -> None:
        if not isinstance(src, Mapping):
            return
        known = src.get("known_accounts") or ()
        if not known:
            return
        if unit_slug is not None:
            slugs = src.get("unit_slugs") or ()
            if unit_slug not in slugs:
                return
        prec = int(src["precision_eur"])
        row_map = by_row.setdefault(row_no, {})
        for acc in known:
            row_map[str(acc["item"]).strip()] = (int(acc["amount_eur"]), prec)

    for kind in income_view.get("kinds") or ():
        _ingest(int(kind["row"]), kind.get("tax_overview_source"))
    levies = income_view.get("levies")
    if isinstance(levies, Mapping):
        transfers = levies.get("transfers")
        if isinstance(transfers, Mapping) and transfers.get("row") is not None:
            _ingest(int(transfers["row"]), transfers.get("tax_overview_source"))
    return by_row


def _build_comparison_row(
    *,
    key: str,
    original_eur: int | None,
    in_force_eur: int | None,
    signed: bool,
    derived: bool,
    original_page: int | None = None,
    supplement_page: int | None = None,
    original_source_line: int | None = None,
    supplement_source_line: int | None = None,
) -> dict[str, Any]:
    diff_eur = (
        None if original_eur is None or in_force_eur is None else int(in_force_eur - original_eur)
    )
    diff_share = (
        None
        if (diff_eur is None or original_eur is None or original_eur == 0 or signed)
        else float(diff_eur / abs(original_eur))
    )
    row: dict[str, Any] = {
        "key": key,
        "original_eur": original_eur,
        "in_force_eur": in_force_eur,
        "diff_eur": diff_eur,
        "diff_share": diff_share,
        "changed": original_eur != in_force_eur,
        "signed": signed,
        "derived": derived,
        "original_page": original_page,
        "supplement_page": None if derived else supplement_page,
    }
    if original_source_line is not None:
        row["original_source_line"] = original_source_line
    if not derived and supplement_source_line is not None:
        row["supplement_source_line"] = supplement_source_line
    return row


def _extract_unit_metric_evidence(
    detail: Mapping[str, Any] | None,
    *,
    plan_year: int,
    is_whole_budget: bool = False,
    profile: StateProfile,
) -> dict[str, tuple[int | None, int | None, int | None, int | None]]:
    """Extract per-metric ``(orig_page, supp_page, orig_line, supp_line)`` from a unit detail."""
    if not isinstance(detail, Mapping):
        return {}

    overall_result_key_by_row = {row: key for key, row in profile.overall_result.summary_fields}
    partial_result_key_by_row = {row: key for key, row in profile.partial_result.summary_fields}
    partial_result_27_key_by_row = {
        row: key for key, row in profile.partial_result_27.summary_fields
    }
    financial_key_by_row = {row: key for key, row in profile.partial_financial.summary_fields}

    orig_pages_by_key: dict[str, list[int]] = {}
    supp_pages_by_key: dict[str, list[int]] = {}
    orig_lines_by_key: dict[str, list[int]] = {}
    supp_lines_by_key: dict[str, list[int]] = {}

    for tbl in detail.get("tables") or ():
        stmt = str(tbl.get("statement") or "")
        cols = list(tbl.get("columns") or ())
        lines = list(tbl.get("lines") or ())
        plan_col_idx: int | None = None
        comm_col_idx: int | None = None
        for idx, col in enumerate(cols):
            role = str(col.get("role") or "")
            fy = None if col.get("fiscal_year") is None else int(col["fiscal_year"])
            if role == "plan" and fy == plan_year and plan_col_idx is None:
                plan_col_idx = idx
            elif role == "commitment" and fy is None and comm_col_idx is None:
                comm_col_idx = idx

        result_key_by_row: Mapping[int, str]
        if stmt == "result":
            if is_whole_budget:
                result_key_by_row = overall_result_key_by_row
            else:
                is_partial_27 = any(
                    int(ln["row"]) == profile.partial_result_27.last_row and ln.get("item") is None
                    for ln in lines
                )
                result_key_by_row = (
                    partial_result_27_key_by_row if is_partial_27 else partial_result_key_by_row
                )
        else:
            result_key_by_row = {}

        for ln in lines:
            row_no = int(ln["row"])
            raw_item = ln.get("item")
            item_str = None if raw_item is None else str(raw_item).strip()
            line_page = None if ln.get("page") is None else int(ln["page"])
            line_sl = None if ln.get("source_line") is None else int(ln["source_line"])
            reps = ln.get("replaced") or ()

            def _record(
                m_key: str,
                col_idx: int,
                _reps: Sequence[Any] = reps,
                _line_page: int | None = line_page,
                _line_sl: int | None = line_sl,
            ) -> None:
                rep = _reps[col_idx] if col_idx < len(_reps) else None
                if isinstance(rep, Mapping):
                    op = rep.get("page")
                    orig_p = _line_page if op is None else int(op)
                    sp = rep.get("supplement_page")
                    supp_p = None if bool(rep.get("derived")) or sp is None else int(sp)
                    osl = rep.get("source_line")
                    orig_sl = _line_sl if osl is None else int(osl)
                    ssl = rep.get("supplement_source_line")
                    supp_sl = None if bool(rep.get("derived")) or ssl is None else int(ssl)
                else:
                    orig_p = _line_page
                    supp_p = None
                    orig_sl = _line_sl
                    supp_sl = None
                if orig_p is not None:
                    orig_pages_by_key.setdefault(m_key, []).append(orig_p)
                if supp_p is not None:
                    supp_pages_by_key.setdefault(m_key, []).append(supp_p)
                if orig_sl is not None:
                    orig_lines_by_key.setdefault(m_key, []).append(orig_sl)
                if supp_sl is not None:
                    supp_lines_by_key.setdefault(m_key, []).append(supp_sl)

            if stmt == "result" and plan_col_idx is not None and item_str is None:
                m_key = result_key_by_row.get(row_no)
                if m_key is not None:
                    _record(m_key, plan_col_idx)
            elif stmt == "financial":
                if item_str is None:
                    m_key = financial_key_by_row.get(row_no)
                    if m_key is not None and plan_col_idx is not None:
                        _record(m_key, plan_col_idx)
                    if (
                        row_no == profile.partial_financial.investing_out
                        and comm_col_idx is not None
                    ):
                        _record("commitment", comm_col_idx)
                elif plan_col_idx is not None:
                    fin_row = profile.financing_row_for_account(item_str)
                    if fin_row is not None:
                        m_key = financial_key_by_row.get(fin_row)
                        if m_key is not None:
                            _record(m_key, plan_col_idx)

    out: dict[str, tuple[int | None, int | None, int | None, int | None]] = {}
    all_keys = (
        set(orig_pages_by_key)
        | set(supp_pages_by_key)
        | set(orig_lines_by_key)
        | set(supp_lines_by_key)
    )
    for key in all_keys:
        ops = orig_pages_by_key.get(key)
        sps = supp_pages_by_key.get(key)
        ols = orig_lines_by_key.get(key)
        sls = supp_lines_by_key.get(key)
        out[key] = (
            min(ops) if ops else None,
            min(sps) if sps else None,
            min(ols) if ols else None,
            min(sls) if sls else None,
        )
    return out


def _extract_unit_metric_pages(
    detail: Mapping[str, Any] | None,
    *,
    plan_year: int,
    is_whole_budget: bool = False,
    profile: StateProfile,
) -> dict[str, tuple[int | None, int | None]]:
    """Extract per-metric ``(original_page, supplement_page)`` from all tables of a unit detail."""
    evidence = _extract_unit_metric_evidence(
        detail,
        plan_year=plan_year,
        is_whole_budget=is_whole_budget,
        profile=profile,
    )
    return {key: (orig_p, supp_p) for key, (orig_p, supp_p, _osl, _ssl) in evidence.items()}


def _make_named_change(
    *,
    key: str,
    label: str,
    measure_key: str | None,
    node_id: str | None,
    row: int | None,
    block: str | None,
    original_eur: int | None,
    in_force_eur: int | None,
    signed: bool,
    derived: bool,
    rep: Mapping[str, Any],
) -> dict[str, Any]:
    diff_eur = (
        None if original_eur is None or in_force_eur is None else int(in_force_eur - original_eur)
    )
    if diff_eur is not None:
        abs_delta = abs(diff_eur)
    elif in_force_eur is not None:
        abs_delta = abs(in_force_eur)
    elif original_eur is not None:
        abs_delta = abs(original_eur)
    else:
        abs_delta = 0
    supp_page = (
        None if derived or rep.get("supplement_page") is None else int(rep["supplement_page"])
    )
    orig_page = None if rep.get("page") is None else int(rep["page"])
    return {
        "key": key,
        "label": label,
        "measure_key": measure_key,
        "node_id": node_id,
        "row": row,
        "block": block,
        "original_eur": original_eur,
        "in_force_eur": in_force_eur,
        "diff_eur": diff_eur,
        "abs_delta_eur": abs_delta,
        "signed": signed,
        "derived": derived,
        "supplement_number": int(rep["supplement"]),
        "supplement_document_sha256": (
            None
            if not rep.get("supplement_document_sha256")
            else str(rep["supplement_document_sha256"])
        ),
        "supplement_page": supp_page,
        "original_page": orig_page,
    }


def _finalize_change_group(
    changes: Sequence[dict[str, Any]],
    *,
    reps: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    if not changes or not reps:
        return None
    top_rep = max(reps, key=lambda r: int(r["supplement"]))
    any_derived = any(bool(r.get("derived")) for r in reps)
    all_derived = all(bool(r.get("derived")) for r in reps)
    supp_pages = [
        None
        if bool(r.get("derived")) or r.get("supplement_page") is None
        else int(r["supplement_page"])
        for r in reps
    ]
    orig_pages = [None if r.get("page") is None else int(r["page"]) for r in reps]
    return {
        "supplement_number": int(top_rep["supplement"]),
        "supplement_document_sha256": (
            None
            if not top_rep.get("supplement_document_sha256")
            else str(top_rep["supplement_document_sha256"])
        ),
        "any_derived": any_derived,
        "all_derived": all_derived,
        "supplement_page": None if all_derived else _single_page_or_none(supp_pages),
        "original_page": _single_page_or_none(orig_pages),
        "changes": list(changes),
    }


def _build_kinds_change_group(
    kinds: Sequence[Mapping[str, Any]] | None,
    col_idx: int,
    *,
    blocks_filter: frozenset[str] | None = None,
) -> dict[str, Any] | None:
    if not kinds or col_idx < 0:
        return None
    changes: list[dict[str, Any]] = []
    reps: list[Mapping[str, Any]] = []
    for kind in kinds:
        blk = kind.get("block")
        if blocks_filter is not None and blk not in blocks_filter:
            continue
        rep_list = kind.get("replaced") or ()
        rep = rep_list[col_idx] if col_idx < len(rep_list) else None
        if not isinstance(rep, Mapping):
            continue
        amounts = kind.get("amounts") or ()
        in_force = amounts[col_idx] if col_idx < len(amounts) else None
        in_force_val = None if in_force is None else int(in_force)
        orig_val = None if rep.get("amount_eur") is None else int(rep["amount_eur"])
        if in_force_val == orig_val:
            continue
        reps.append(rep)
        changes.append(
            _make_named_change(
                key=str(kind["row"]),
                label=normalize_printed_label(str(kind.get("label") or "")),
                measure_key=None,
                node_id=None,
                row=int(kind["row"]),
                block=None if blk is None else str(blk),
                original_eur=orig_val,
                in_force_eur=in_force_val,
                signed=False,
                derived=bool(rep.get("derived")),
                rep=rep,
            )
        )
    return _finalize_change_group(changes, reps=reps)


def _build_unit_detail_supplements(
    *,
    slug: str,
    unit_node: Mapping[str, Any] | None,
    detail: Mapping[str, Any] | None,
    plan_year: int,
    known_tov_by_row: Mapping[int, Mapping[str, tuple[int, int]]],
    stored_tov_verdicts: Mapping[tuple[str, str, int, int, str, int], bool] | None = None,
    out_tov_verdicts: list[dict[str, Any]] | None = None,
    profile: StateProfile,
) -> tuple[dict[str, Any] | None, int, int, int, int]:
    """Compute per-unit chart changes, per-table line changes and dropped accounts.

    Returns ``(unit_detail_or_none, changed_tables_count, dropped_items_count,
    tov_changed_count, tov_unchanged_count)``.
    """
    node_figures = list((unit_node or {}).get("figures") or ())
    chart_changes_list: list[dict[str, Any]] = []
    chart_reps: list[Mapping[str, Any]] = []
    for fig in node_figures:
        rep = fig.get("replaced")
        if not isinstance(rep, Mapping):
            continue
        fy = int(fig["fiscal_year"])
        fig_role = str(fig.get("role") or "plan")
        fig_fk = figure_kind_for_column("budget_plan", fig_role)
        is_der = bool(rep.get("derived"))
        supp_page = (
            None if is_der or rep.get("supplement_page") is None else int(rep["supplement_page"])
        )
        orig_page = None if rep.get("page") is None else int(rep["page"])
        supp_sha = (
            None
            if not rep.get("supplement_document_sha256")
            else str(rep["supplement_document_sha256"])
        )
        added = False
        for key in ("income", "expenses"):
            cur_v = None if fig.get(key) is None else int(fig[key])
            orig_v = None if rep.get(key) is None else int(rep[key])
            if cur_v == orig_v:
                continue
            added = True
            diff_v = None if cur_v is None or orig_v is None else cur_v - orig_v
            abs_d = (
                abs(diff_v)
                if diff_v is not None
                else abs(cur_v if cur_v is not None else (orig_v or 0))
            )
            chart_changes_list.append(
                {
                    "measure_key": key,
                    "fiscal_year": fy,
                    "figure_kind": fig_fk,
                    "original_eur": orig_v,
                    "in_force_eur": cur_v,
                    "diff_eur": diff_v,
                    "abs_delta_eur": abs_d,
                    "derived": is_der,
                    "supplement_number": int(rep["supplement"]),
                    "supplement_document_sha256": supp_sha,
                    "supplement_page": supp_page,
                    "original_page": orig_page,
                }
            )
        if added:
            chart_reps.append(rep)

    chart_changes: dict[str, Any] | None = None
    if chart_changes_list and chart_reps:
        top_rep = max(chart_reps, key=lambda r: int(r["supplement"]))
        any_der = any(bool(r.get("derived")) for r in chart_reps)
        all_der = all(bool(r.get("derived")) for r in chart_reps)
        chart_changes = {
            "supplement_number": int(top_rep["supplement"]),
            "supplement_document_sha256": (
                None
                if not top_rep.get("supplement_document_sha256")
                else str(top_rep["supplement_document_sha256"])
            ),
            "any_derived": any_der,
            "all_derived": all_der,
            "supplement_page": (
                None
                if all_der
                else _single_page_or_none(
                    [
                        None
                        if bool(r.get("derived")) or r.get("supplement_page") is None
                        else int(r["supplement_page"])
                        for r in chart_reps
                    ]
                )
            ),
            "original_page": _single_page_or_none(
                [None if r.get("page") is None else int(r["page"]) for r in chart_reps]
            ),
            "changes": chart_changes_list,
        }

    tables_out: list[dict[str, Any]] = []
    dropped_count = 0
    tov_changed_count = 0
    tov_unchanged_count = 0
    any_line_derived = False

    if isinstance(detail, Mapping):
        for table in detail.get("tables") or ():
            stmt = str(table["statement"])
            part = int(table.get("part") or 1)
            cols = list(table.get("columns") or ())
            line_changes: list[dict[str, Any]] = []
            dropped_accounts: list[dict[str, Any]] = []
            table_change_reps: list[Mapping[str, Any]] = []
            table_all_reps: list[Mapping[str, Any]] = []

            for line in table.get("lines") or ():
                rep_list = line.get("replaced") or ()
                if not rep_list:
                    continue
                for r in rep_list:
                    if isinstance(r, Mapping) and bool(r.get("derived")):
                        any_line_derived = True
                amounts = line.get("amounts") or ()
                row_no = int(line["row"])
                block = str(line["block"])
                raw_item = line.get("item")
                item_str = None if raw_item is None else str(raw_item).strip()
                raw_label = str(line.get("label") or "")
                disp_label, is_trunc = chart_format_for_account_line(
                    item_str or "",
                    raw_label,
                    line.get("display_label"),
                    line.get("label_truncated"),
                    profile=profile,
                )
                is_total = bool(line.get("total"))
                is_signed = is_total and block in SIGNED_TOTAL_BLOCKS

                for col_idx, rep in enumerate(rep_list):
                    if not isinstance(rep, Mapping):
                        continue
                    if col_idx >= len(cols):
                        continue
                    col = cols[col_idx]
                    col_role = str(col["role"])
                    col_fy = None if col.get("fiscal_year") is None else int(col["fiscal_year"])
                    raw_in_force = amounts[col_idx] if col_idx < len(amounts) else None
                    raw_in_force_val = None if raw_in_force is None else int(raw_in_force)
                    orig_val = None if rep.get("amount_eur") is None else int(rep["amount_eur"])
                    is_der = bool(rep.get("derived"))
                    supp_num = int(rep["supplement"])
                    supp_sha = (
                        None
                        if not rep.get("supplement_document_sha256")
                        else str(rep["supplement_document_sha256"])
                    )
                    supp_page = (
                        None
                        if is_der or rep.get("supplement_page") is None
                        else int(rep["supplement_page"])
                    )
                    orig_page = None if rep.get("page") is None else int(rep["page"])

                    in_force_val = raw_in_force_val
                    is_tov_rounded = False
                    tov_amount: int | None = None
                    tov_prec: int | None = None
                    within_prec = False

                    if (
                        raw_in_force_val is None
                        and item_str is not None
                        and stmt == "result"
                        and col_role == "plan"
                        and col_fy == plan_year
                    ):
                        hit = known_tov_by_row.get(row_no, {}).get(item_str)
                        if hit is not None:
                            tov_amount, tov_prec = hit
                            in_force_val = tov_amount
                            is_tov_rounded = True
                            if orig_val is not None:
                                verdict_key = (slug, stmt, part, row_no, item_str, col_fy)
                                if stored_tov_verdicts is not None:
                                    if verdict_key not in stored_tov_verdicts:
                                        msg = (
                                            f"Missing stored tax-overview verdict for {verdict_key!r}. "
                                            "Run `haushalt release` and `haushalt freeze` again."
                                        )
                                        raise ValueError(msg)
                                    within_prec = bool(stored_tov_verdicts[verdict_key])
                                else:
                                    within_prec = _is_within_tax_overview_precision(
                                        tov_amount, orig_val, tov_prec
                                    )
                                    if out_tov_verdicts is not None:
                                        out_tov_verdicts.append(
                                            {
                                                "unit_slug": slug,
                                                "statement": stmt,
                                                "part": part,
                                                "row": row_no,
                                                "item": item_str,
                                                "fiscal_year": col_fy,
                                                "within_precision": within_prec,
                                            }
                                        )

                    if raw_in_force_val is None and item_str is not None and orig_val != 0:
                        table_all_reps.append(rep)
                        dropped_count += 1
                        if is_tov_rounded:
                            if within_prec:
                                tov_unchanged_count += 1
                            elif tov_amount != orig_val:
                                tov_changed_count += 1
                        dropped_accounts.append(
                            {
                                "row": row_no,
                                "block": block,
                                "item": item_str,
                                "label": raw_label,
                                "display_label": disp_label,
                                "label_truncated": is_trunc,
                                "fiscal_year": col_fy,
                                "role": col_role,
                                "figure_kind": figure_kind_for_column("budget_plan", col_role),
                                "original_eur": orig_val,
                                "original_page": orig_page,
                                "supplement_number": supp_num,
                                "supplement_document_sha256": supp_sha,
                                "supplement_page": supp_page,
                                "tax_overview_replaced": is_tov_rounded,
                                "tax_overview_amount_eur": tov_amount,
                                "tax_overview_precision_eur": tov_prec,
                                "within_tax_overview_precision": within_prec,
                            }
                        )

                    if in_force_val == orig_val:
                        continue
                    if in_force_val is None and orig_val == 0:
                        continue
                    if is_tov_rounded and within_prec:
                        continue

                    # An account line from a budget portal has no printed page: it says
                    # nothing about how the table's own figures were printed or derived.
                    if item_str is None or is_der or supp_page is not None:
                        table_change_reps.append(rep)
                    table_all_reps.append(rep)
                    diff_val = (
                        None
                        if in_force_val is None or orig_val is None
                        else in_force_val - orig_val
                    )
                    abs_delta = (
                        abs(diff_val)
                        if diff_val is not None
                        else abs(in_force_val if in_force_val is not None else (orig_val or 0))
                    )
                    line_changes.append(
                        {
                            "row": row_no,
                            "block": block,
                            "item": item_str,
                            "label": raw_label,
                            "display_label": disp_label,
                            "label_truncated": is_trunc,
                            "total": is_total,
                            "signed": is_signed,
                            "fiscal_year": col_fy,
                            "role": col_role,
                            "figure_kind": figure_kind_for_column("budget_plan", col_role),
                            "original_eur": orig_val,
                            "in_force_eur": in_force_val,
                            "diff_eur": diff_val,
                            "abs_delta_eur": abs_delta,
                            "dropped": in_force_val is None and orig_val is not None,
                            "derived": is_der,
                            "is_tax_overview_rounded": is_tov_rounded,
                            "supplement_number": supp_num,
                            "supplement_document_sha256": supp_sha,
                            "supplement_page": supp_page,
                            "original_page": orig_page,
                        }
                    )

            if line_changes or dropped_accounts:
                reps_for_meta = table_change_reps or table_all_reps
                top_rep = max(reps_for_meta, key=lambda r: int(r["supplement"]))
                any_der = any(bool(r.get("derived")) for r in reps_for_meta)
                all_der = all(bool(r.get("derived")) for r in reps_for_meta)
                tables_out.append(
                    {
                        "statement": stmt,
                        "part": part,
                        "supplement_number": int(top_rep["supplement"]),
                        "supplement_document_sha256": (
                            None
                            if not top_rep.get("supplement_document_sha256")
                            else str(top_rep["supplement_document_sha256"])
                        ),
                        "any_derived": any_der,
                        "all_derived": all_der,
                        "supplement_page": (
                            None
                            if all_der
                            else _single_page_or_none(
                                [
                                    None
                                    if bool(r.get("derived")) or r.get("supplement_page") is None
                                    else int(r["supplement_page"])
                                    for r in reps_for_meta
                                ]
                            )
                        ),
                        "original_page": _single_page_or_none(
                            [
                                None if r.get("page") is None else int(r["page"])
                                for r in reps_for_meta
                            ]
                        ),
                        "changes": line_changes,
                        "dropped_accounts": dropped_accounts,
                    }
                )

    has_any_derived = any_line_derived or any(
        bool((fig.get("replaced") or {}).get("derived")) for fig in node_figures
    )
    if not has_any_derived and chart_changes is None and not tables_out:
        return None, 0, dropped_count, tov_changed_count, tov_unchanged_count

    unit_name = ""
    if isinstance(detail, Mapping) and isinstance(detail.get("unit"), Mapping):
        unit_name = normalize_printed_label(str(detail["unit"].get("name") or ""))
    elif isinstance(unit_node, Mapping):
        u_obj = unit_node.get("unit")
        unit_name = normalize_printed_label(
            str(
                (u_obj.get("name") if isinstance(u_obj, Mapping) else None)
                or unit_node.get("label")
                or ""
            )
        )

    return (
        {
            "slug": slug,
            "name": unit_name,
            "has_any_derived": has_any_derived,
            "chart_changes": chart_changes,
            "tables": tables_out,
        },
        len(tables_out),
        dropped_count,
        tov_changed_count,
        tov_unchanged_count,
    )


def _build_node_column_changes(
    *,
    lens: str,
    tree: Mapping[str, Any] | None,
) -> tuple[list[dict[str, Any]], set[tuple[int, str]]]:
    """Compute per-node, per-column supplement change groups for one lens."""
    if not isinstance(tree, Mapping):
        return [], set()
    root, _by_id, children_by_parent, unit_by_slug = _index_tree(tree)
    out: list[dict[str, Any]] = []
    result_changed_cols: set[tuple[int, str]] = set()

    for node in tree.get("nodes") or ():
        nid = str(node["id"])
        figures = list(node.get("figures") or ())
        financial = list(node.get("financial") or ())

        col_keys_ordered: list[tuple[int, str]] = []
        seen_cols: set[tuple[int, str]] = set()
        for fig in figures:
            fy = fig.get("fiscal_year")
            if fy is not None:
                ck = (int(fy), str(fig["role"]))
                if ck not in seen_cols:
                    seen_cols.add(ck)
                    col_keys_ordered.append(ck)
        for fin in financial:
            fy = fin.get("fiscal_year")
            if fy is not None:
                ck = (int(fy), str(fin["role"]))
                if ck not in seen_cols:
                    seen_cols.add(ck)
                    col_keys_ordered.append(ck)

        children = children_by_parent.get(nid, [])
        is_task_root = lens == "task" and root is not None and nid == str(root["id"])

        for fy, role in col_keys_ordered:
            fig_idx = _find_figure_index(figures, fy, role)
            fig = figures[fig_idx] if fig_idx >= 0 else None
            fin_idx = _find_figure_index(financial, fy, role)
            fin = financial[fin_idx] if fin_idx >= 0 else None

            # 1. result_totals
            result_totals: dict[str, Any] | None = None
            if fig is not None and isinstance(fig.get("replaced"), Mapping):
                rep = fig["replaced"]
                res_changes: list[dict[str, Any]] = []
                for key, signed in _RESULT_SPECS:
                    cur_v = None if fig.get(key) is None else int(fig[key])
                    orig_v = None if rep.get(key) is None else int(rep[key])
                    if cur_v != orig_v:
                        res_changes.append(
                            _make_named_change(
                                key=key,
                                label=key,
                                measure_key=key,
                                node_id=None,
                                row=None,
                                block=None,
                                original_eur=orig_v,
                                in_force_eur=cur_v,
                                signed=signed,
                                derived=bool(rep.get("derived")),
                                rep=rep,
                            )
                        )
                if res_changes:
                    result_changed_cols.add((fy, role))
                    result_totals = _finalize_change_group(res_changes, reps=[rep])

            # 2. financial_totals
            financial_totals: dict[str, Any] | None = None
            if fin is not None and isinstance(fin.get("replaced"), Mapping):
                frep = fin["replaced"]
                fin_changes: list[dict[str, Any]] = []
                for key, signed in _FINANCIAL_NOTICE_SPECS:
                    cur_v = None if fin.get(key) is None else int(fin[key])
                    orig_v = None if frep.get(key) is None else int(frep[key])
                    if cur_v != orig_v:
                        fin_changes.append(
                            _make_named_change(
                                key=key,
                                label=key,
                                measure_key=key,
                                node_id=None,
                                row=None,
                                block=None,
                                original_eur=orig_v,
                                in_force_eur=cur_v,
                                signed=signed,
                                derived=bool(frep.get("derived")),
                                rep=frep,
                            )
                        )
                if fin_changes:
                    financial_totals = _finalize_change_group(fin_changes, reps=[frep])

            # 3. children_expenses
            child_changes: list[dict[str, Any]] = []
            child_reps: list[Mapping[str, Any]] = []
            for child in children:
                cfig = _find_figure(child.get("figures"), fy, role)
                crep = cfig.get("replaced") if cfig is not None else None
                if cfig is None or not isinstance(crep, Mapping):
                    continue
                cur_exp = None if cfig.get("expenses") is None else int(cfig["expenses"])
                orig_exp = None if crep.get("expenses") is None else int(crep["expenses"])
                if cur_exp == orig_exp:
                    continue
                child_reps.append(crep)
                child_changes.append(
                    _make_named_change(
                        key=str(child["id"]),
                        label=normalize_printed_label(str(child.get("label") or "")),
                        measure_key=None,
                        node_id=str(child["id"]),
                        row=None,
                        block=None,
                        original_eur=orig_exp,
                        in_force_eur=cur_exp,
                        signed=False,
                        derived=bool(crep.get("derived")),
                        rep=crep,
                    )
                )
            children_expenses = _finalize_change_group(child_changes, reps=child_reps)

            # 4. result_kinds, ordinary_income_kinds, ordinary_expenses_kinds
            result_kinds = _build_kinds_change_group(node.get("kinds"), fig_idx)
            ordinary_income_kinds = _build_kinds_change_group(
                node.get("kinds"), fig_idx, blocks_filter=frozenset({"ordinary_income"})
            )
            ordinary_expenses_kinds = _build_kinds_change_group(
                node.get("kinds"), fig_idx, blocks_filter=frozenset({"ordinary_expenses"})
            )

            # 5. financial_kinds
            financial_kinds = _build_kinds_change_group(node.get("financial_kinds"), fin_idx)

            # 6. investment_units (only on task root)
            investment_units: dict[str, Any] | None = None
            if is_task_root:
                iu_changes: list[dict[str, Any]] = []
                iu_reps: list[Mapping[str, Any]] = []
                for u_slug, u_node in unit_by_slug.items():
                    ufin = _find_figure(u_node.get("financial"), fy, role)
                    urep = ufin.get("replaced") if ufin is not None else None
                    if ufin is None or not isinstance(urep, Mapping):
                        continue
                    cur_io = (
                        None if ufin.get("investing_out") is None else int(ufin["investing_out"])
                    )
                    orig_io = (
                        None if urep.get("investing_out") is None else int(urep["investing_out"])
                    )
                    if cur_io == orig_io:
                        continue
                    iu_reps.append(urep)
                    iu_changes.append(
                        _make_named_change(
                            key=u_slug,
                            label=normalize_printed_label(str(u_node.get("label") or "")),
                            measure_key=None,
                            node_id=str(u_node["id"]),
                            row=None,
                            block=None,
                            original_eur=orig_io,
                            in_force_eur=cur_io,
                            signed=False,
                            derived=bool(urep.get("derived")),
                            rep=urep,
                        )
                    )
                investment_units = _finalize_change_group(iu_changes, reps=iu_reps)

            if any(
                x is not None
                for x in (
                    result_totals,
                    financial_totals,
                    children_expenses,
                    result_kinds,
                    ordinary_income_kinds,
                    ordinary_expenses_kinds,
                    financial_kinds,
                    investment_units,
                )
            ):
                out.append(
                    {
                        "lens": lens,
                        "node_id": nid,
                        "fiscal_year": fy,
                        "role": role,
                        "figure_kind": figure_kind_for_column("budget_plan", role),
                        "result_totals": result_totals,
                        "financial_totals": financial_totals,
                        "children_expenses": children_expenses,
                        "result_kinds": result_kinds,
                        "ordinary_income_kinds": ordinary_income_kinds,
                        "ordinary_expenses_kinds": ordinary_expenses_kinds,
                        "financial_kinds": financial_kinds,
                        "investment_units": investment_units,
                    }
                )

    return out, result_changed_cols


def _make_multi_year_entry(
    *,
    fiscal_year: int,
    plan_year: int,
    figure_kind: str,
    rep: Mapping[str, Any],
    measure_key: str | None,
    original_eur: int | None,
    in_force_eur: int | None,
    signed: bool = False,
    item: str | None = None,
    label: str | None = None,
    display_label: str | None = None,
    label_truncated: bool = False,
    is_tax_overview_rounded: bool = False,
) -> dict[str, Any]:
    is_der = bool(rep.get("derived"))
    diff_eur = (
        None if original_eur is None or in_force_eur is None else int(in_force_eur - original_eur)
    )
    return {
        "fiscal_year": fiscal_year,
        "plan_year": plan_year,
        "figure_kind": figure_kind,
        "supplement_number": int(rep["supplement"]),
        "supplement_document_sha256": (
            None
            if not rep.get("supplement_document_sha256")
            else str(rep["supplement_document_sha256"])
        ),
        "measure_key": measure_key,
        "item": item,
        "label": label,
        "display_label": display_label,
        "label_truncated": label_truncated,
        "original_eur": original_eur,
        "in_force_eur": in_force_eur,
        "diff_eur": diff_eur,
        "signed": signed,
        "derived": is_der,
        "is_tax_overview_rounded": is_tax_overview_rounded,
        "supplement_page": (
            None if is_der or rep.get("supplement_page") is None else int(rep["supplement_page"])
        ),
        "original_page": None if rep.get("page") is None else int(rep["page"]),
    }


def _check_dict_from_row(row: SupplementCheckRow) -> dict[str, Any]:
    return {
        "plan_year": row.plan_year,
        "supplement_count": row.supplement_count,
        "status": row.status,
        "result_overall_status": row.result_overall_status,
        "financial_overall_status": row.financial_overall_status,
        "commitment_status": row.commitment_status,
        "changed_units_count": row.changed_units_count,
        "derived_units_count": row.derived_units_count,
        "changed_tables_count": row.changed_tables_count,
        "dropped_items_count": row.dropped_items_count,
        "tax_overview_changed_count": row.tax_overview_changed_count,
        "tax_overview_unchanged_count": row.tax_overview_unchanged_count,
    }


def _compute_plan_supplement_summary(
    *,
    plan_year: int,
    plan: Mapping[str, Any],
    original_plan: Mapping[str, Any] | None,
    task_tree: Mapping[str, Any] | None,
    original_task_tree: Mapping[str, Any] | None,
    dept_tree: Mapping[str, Any] | None,
    original_dept_tree: Mapping[str, Any] | None,
    income_for_plan_year: Mapping[str, Any] | None,
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
    overall_supp_pages: Mapping[
        tuple[str, int, str, tuple[int | None, str], int],
        int | tuple[int | None, int | None],
    ]
    | None = None,
    stored_tov_verdicts: Mapping[tuple[str, str, int, int, str, int], bool] | None = None,
    out_tov_verdicts: list[dict[str, Any]] | None = None,
    profile: StateProfile,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Compute one plan year's SupplementPlanSummary (or None) and its SupplementCheckSummary dict."""
    raw_supps = sorted(
        (dict(s) for s in (plan.get("supplements") or ())),
        key=lambda s: int(s["number"]),
    )
    if not raw_supps:
        return None, {
            "plan_year": plan_year,
            "supplement_count": 0,
            "status": "none",
            "result_overall_status": "none",
            "financial_overall_status": "none",
            "commitment_status": "none",
            "changed_units_count": 0,
            "derived_units_count": 0,
            "changed_tables_count": 0,
            "dropped_items_count": 0,
            "tax_overview_changed_count": 0,
            "tax_overview_unchanged_count": 0,
        }

    latest_supp = raw_supps[-1]

    # Index lens trees early so overall-unit table pages are available for section rows too.
    task_root, task_by_id, _task_ch, task_units = _index_tree(task_tree)
    orig_task_root, _ot_by_id, _ot_ch, orig_task_units = _index_tree(original_task_tree)
    dept_root, _dept_by_id, _dept_ch, dept_units = _index_tree(dept_tree)
    orig_dept_root, _od_by_id, _od_ch, orig_dept_units = _index_tree(original_dept_tree)

    overall_unit_slug: str | None = None
    overall_unit_uses_muster_1 = False
    for slug, u_node in (*dept_units.items(), *task_units.items()):
        u_obj = u_node.get("unit")
        if isinstance(u_obj, Mapping) and (
            bool(u_obj.get("is_whole_budget")) or u_obj.get("level") == OVERALL_PLAN_UNIT.level
        ):
            overall_unit_slug = slug
            overall_unit_uses_muster_1 = u_obj.get("level") == OVERALL_PLAN_UNIT.level
            break
    overall_detail = load_unit(plan_year, overall_unit_slug) if overall_unit_slug else None
    overall_result_row_by_key = dict(profile.overall_result.summary_fields)
    financial_row_by_key = dict(profile.partial_financial.summary_fields)
    overall_unit_pages = _extract_unit_metric_evidence(
        overall_detail,
        plan_year=plan_year,
        is_whole_budget=overall_unit_uses_muster_1,
        profile=profile,
    )

    def _overall_row_pages(
        *,
        statement: str,
        key: str,
        col_key: tuple[int | None, str],
        derived: bool,
        supp_ref: Mapping[str, Any],
        section_orig_page: int | None,
        section_supp_page: int | None,
        section_orig_line: int | None = None,
        section_supp_line: int | None = None,
    ) -> tuple[int | None, int | None, int | None, int | None]:
        tbl_orig, tbl_supp, tbl_orig_sl, tbl_supp_sl = overall_unit_pages.get(
            key, (None, None, None, None)
        )
        orig_p = tbl_orig if tbl_orig is not None else section_orig_page
        orig_sl = (
            (tbl_orig_sl if tbl_orig_sl is not None else section_orig_line)
            if orig_p is None
            else None
        )
        if derived:
            return orig_p, None, orig_sl, None
        supp_p: int | None = None
        supp_sl: int | None = None
        if overall_supp_pages is not None:
            supp_no = int(supp_ref["number"])
            supp_sha = str(supp_ref["sha256"])
            candidate_rows: tuple[int, ...] = ()
            if statement == "result":
                if key in overall_result_row_by_key:
                    candidate_rows = (overall_result_row_by_key[key],)
            elif statement == "financial":
                if key == "commitment":
                    candidate_rows = (profile.partial_financial.investing_out,)
                elif key in financial_row_by_key:
                    candidate_rows = (financial_row_by_key[key],)
            for rno in candidate_rows:
                hit = overall_supp_pages.get((statement, supp_no, supp_sha, col_key, rno))
                if hit is not None:
                    if isinstance(hit, tuple):
                        supp_p, supp_sl = hit
                    else:
                        supp_p = hit
                    break
        if supp_p is None and supp_sl is None:
            supp_p = tbl_supp if tbl_supp is not None else section_supp_page
            supp_sl = (
                (tbl_supp_sl if tbl_supp_sl is not None else section_supp_line)
                if supp_p is None
                else None
            )
        return orig_p, supp_p, orig_sl, supp_sl

    # 1. Overall result totals
    in_force_total = _find_figure(plan.get("totals"), plan_year, "plan")
    orig_total = (
        _find_figure(original_plan.get("totals"), plan_year, "plan")
        if isinstance(original_plan, Mapping)
        else None
    )
    rep_total = in_force_total.get("replaced") if in_force_total else None
    rep_total_map = rep_total if isinstance(rep_total, Mapping) else None
    res_derived = bool(rep_total_map.get("derived")) if rep_total_map else False
    res_supp_ref = (
        _find_supp_ref(
            raw_supps,
            None if rep_total_map is None else rep_total_map.get("supplement"),
            None if rep_total_map is None else rep_total_map.get("supplement_document_sha256"),
        )
        or latest_supp
    )
    res_section_supp_page = (
        None
        if res_derived or rep_total_map is None or rep_total_map.get("supplement_page") is None
        else int(rep_total_map["supplement_page"])
    )
    res_section_orig_page = (
        None
        if rep_total_map is None or rep_total_map.get("page") is None
        else int(rep_total_map["page"])
    )

    res_section_supp_line = (
        None
        if res_derived
        or rep_total_map is None
        or rep_total_map.get("supplement_source_line") is None
        else int(rep_total_map["supplement_source_line"])
    )
    res_section_orig_line = (
        None
        if rep_total_map is None or rep_total_map.get("source_line") is None
        else int(rep_total_map["source_line"])
    )

    result_rows: list[dict[str, Any]] = []
    for key, signed in _RESULT_SPECS:
        cur_v = (
            None
            if in_force_total is None or in_force_total.get(key) is None
            else int(in_force_total[key])
        )
        if orig_total is not None:
            orig_v = None if orig_total.get(key) is None else int(orig_total[key])
        elif rep_total_map is not None:
            orig_v = None if rep_total_map.get(key) is None else int(rep_total_map[key])
        else:
            orig_v = None
        row_orig_p, row_supp_p, row_orig_sl, row_supp_sl = _overall_row_pages(
            statement="result",
            key=key,
            col_key=(plan_year, "plan"),
            derived=res_derived,
            supp_ref=res_supp_ref,
            section_orig_page=res_section_orig_page,
            section_supp_page=res_section_supp_page,
            section_orig_line=res_section_orig_line,
            section_supp_line=res_section_supp_line,
        )
        result_rows.append(
            _build_comparison_row(
                key=key,
                original_eur=orig_v,
                in_force_eur=cur_v,
                signed=signed,
                derived=res_derived,
                original_page=row_orig_p,
                supplement_page=row_supp_p,
                original_source_line=row_orig_sl,
                supplement_source_line=row_supp_sl,
            )
        )

    result_totals: dict[str, Any] = {
        "figure_kind": figure_kind_for_column("budget_plan", "plan"),
        "derived": res_derived,
        "supplement_number": int(res_supp_ref["number"]),
        "supplement_document_sha256": str(res_supp_ref["sha256"]),
        "supplement_page": res_section_supp_page,
        "original_page": res_section_orig_page,
        "rows": result_rows,
    }
    if res_section_supp_line is not None:
        result_totals["supplement_source_line"] = res_section_supp_line
    if res_section_orig_line is not None:
        result_totals["original_source_line"] = res_section_orig_line

    # 2. Overall financial totals & commitments
    root_node = task_root or dept_root
    orig_root_node = orig_task_root or orig_dept_root

    in_force_fin = _find_figure(
        root_node.get("financial") if root_node else None, plan_year, "plan"
    )
    orig_fin = _find_figure(
        orig_root_node.get("financial") if orig_root_node else None, plan_year, "plan"
    )
    rep_fin = in_force_fin.get("replaced") if in_force_fin else None
    rep_fin_map = rep_fin if isinstance(rep_fin, Mapping) else None
    fin_derived = bool(rep_fin_map.get("derived")) if rep_fin_map else False
    fin_supp_ref = (
        _find_supp_ref(
            raw_supps,
            None if rep_fin_map is None else rep_fin_map.get("supplement"),
            None if rep_fin_map is None else rep_fin_map.get("supplement_document_sha256"),
        )
        or latest_supp
    )
    fin_section_supp_page = (
        None
        if fin_derived or rep_fin_map is None or rep_fin_map.get("supplement_page") is None
        else int(rep_fin_map["supplement_page"])
    )
    fin_section_orig_page = (
        None if rep_fin_map is None or rep_fin_map.get("page") is None else int(rep_fin_map["page"])
    )
    fin_section_supp_line = (
        None
        if fin_derived or rep_fin_map is None or rep_fin_map.get("supplement_source_line") is None
        else int(rep_fin_map["supplement_source_line"])
    )
    fin_section_orig_line = (
        None
        if rep_fin_map is None or rep_fin_map.get("source_line") is None
        else int(rep_fin_map["source_line"])
    )

    financial_rows: list[dict[str, Any]] = []
    if in_force_fin is not None or orig_fin is not None:
        for key, signed in _FINANCIAL_OVERALL_SPECS:
            cur_v = (
                None
                if in_force_fin is None or in_force_fin.get(key) is None
                else int(in_force_fin[key])
            )
            if orig_fin is not None:
                orig_v = None if orig_fin.get(key) is None else int(orig_fin[key])
            elif rep_fin_map is not None:
                orig_v = None if rep_fin_map.get(key) is None else int(rep_fin_map[key])
            else:
                orig_v = None
            if cur_v is None and orig_v is None:
                continue
            row_orig_p, row_supp_p, row_orig_sl, row_supp_sl = _overall_row_pages(
                statement="financial",
                key=key,
                col_key=(plan_year, "plan"),
                derived=fin_derived,
                supp_ref=fin_supp_ref,
                section_orig_page=fin_section_orig_page,
                section_supp_page=fin_section_supp_page,
                section_orig_line=fin_section_orig_line,
                section_supp_line=fin_section_supp_line,
            )
            financial_rows.append(
                _build_comparison_row(
                    key=key,
                    original_eur=orig_v,
                    in_force_eur=cur_v,
                    signed=signed,
                    derived=fin_derived,
                    original_page=row_orig_p,
                    supplement_page=row_supp_p,
                    original_source_line=row_orig_sl,
                    supplement_source_line=row_supp_sl,
                )
            )

    financial_totals: dict[str, Any] | None = None
    if financial_rows:
        financial_totals = {
            "figure_kind": figure_kind_for_column("budget_plan", "plan"),
            "derived": fin_derived,
            "supplement_number": int(fin_supp_ref["number"]),
            "supplement_document_sha256": str(fin_supp_ref["sha256"]),
            "supplement_page": fin_section_supp_page,
            "original_page": fin_section_orig_page,
            "rows": financial_rows,
        }
        if fin_section_supp_line is not None:
            financial_totals["supplement_source_line"] = fin_section_supp_line
        if fin_section_orig_line is not None:
            financial_totals["original_source_line"] = fin_section_orig_line

    in_force_comm = _find_figure(
        root_node.get("financial") if root_node else None, None, "commitment"
    )
    orig_comm = _find_figure(
        orig_root_node.get("financial") if orig_root_node else None, None, "commitment"
    )
    rep_comm = in_force_comm.get("replaced") if in_force_comm else None
    rep_comm_map = rep_comm if isinstance(rep_comm, Mapping) else None
    comm_cur = (
        None
        if in_force_comm is None or in_force_comm.get("investing_out") is None
        else int(in_force_comm["investing_out"])
    )
    if orig_comm is not None:
        comm_orig = (
            None if orig_comm.get("investing_out") is None else int(orig_comm["investing_out"])
        )
    elif rep_comm_map is not None:
        comm_orig = (
            None
            if rep_comm_map.get("investing_out") is None
            else int(rep_comm_map["investing_out"])
        )
    else:
        comm_orig = None
    comm_derived = bool(rep_comm_map.get("derived")) if rep_comm_map else False
    commitment: dict[str, Any] | None = None
    if comm_cur is not None and comm_orig != comm_cur:
        comm_supp_ref = (
            _find_supp_ref(
                raw_supps,
                None if rep_comm_map is None else rep_comm_map.get("supplement"),
                None if rep_comm_map is None else rep_comm_map.get("supplement_document_sha256"),
            )
            or latest_supp
        )
        comm_section_supp_page = (
            None
            if comm_derived or rep_comm_map is None or rep_comm_map.get("supplement_page") is None
            else int(rep_comm_map["supplement_page"])
        )
        comm_section_orig_page = (
            None
            if rep_comm_map is None or rep_comm_map.get("page") is None
            else int(rep_comm_map["page"])
        )
        comm_section_supp_line = (
            None
            if comm_derived
            or rep_comm_map is None
            or rep_comm_map.get("supplement_source_line") is None
            else int(rep_comm_map["supplement_source_line"])
        )
        comm_section_orig_line = (
            None
            if rep_comm_map is None or rep_comm_map.get("source_line") is None
            else int(rep_comm_map["source_line"])
        )
        comm_row_orig_p, comm_row_supp_p, comm_row_orig_sl, comm_row_supp_sl = _overall_row_pages(
            statement="financial",
            key="commitment",
            col_key=(None, "commitment"),
            derived=comm_derived,
            supp_ref=comm_supp_ref,
            section_orig_page=comm_section_orig_page,
            section_supp_page=comm_section_supp_page,
            section_orig_line=comm_section_orig_line,
            section_supp_line=comm_section_supp_line,
        )
        commitment = {
            "figure_kind": figure_kind_for_column("budget_plan", "commitment"),
            "derived": comm_derived,
            "supplement_number": int(comm_supp_ref["number"]),
            "supplement_document_sha256": str(comm_supp_ref["sha256"]),
            "supplement_page": comm_section_supp_page,
            "original_page": comm_section_orig_page,
            "row": _build_comparison_row(
                key="commitment",
                original_eur=comm_orig,
                in_force_eur=comm_cur,
                signed=False,
                derived=comm_derived,
                original_page=comm_row_orig_p,
                supplement_page=comm_row_supp_p,
                original_source_line=comm_row_orig_sl,
                supplement_source_line=comm_row_supp_sl,
            ),
        }
        if comm_section_supp_line is not None:
            commitment["supplement_source_line"] = comm_section_supp_line
        if comm_section_orig_line is not None:
            commitment["original_source_line"] = comm_section_orig_line

    result_changed = any(r["changed"] for r in result_rows)
    financial_changed = any(r["changed"] for r in financial_rows)
    investments_changed = any(
        r["changed"] and r["key"] in ("investing_in", "investing_out", "investing")
        for r in financial_rows
    )
    loans_changed = any(
        r["changed"] and r["key"] in ("borrowing", "repayment") for r in financial_rows
    )
    commitments_changed = commitment is not None and bool(commitment["row"]["changed"])

    # 3. Collect deduplicated units across task + department lenses
    units_registry: dict[
        str, tuple[Mapping[str, Any], Mapping[str, Any] | None, bool, str | None]
    ] = {}
    for slug, u_node in task_units.items():
        if slug not in units_registry:
            units_registry[slug] = (
                u_node,
                orig_task_units.get(slug),
                True,
                _task_area_code(task_by_id, str(u_node["id"])),
            )
    for slug, u_node in dept_units.items():
        if slug not in units_registry:
            units_registry[slug] = (
                u_node,
                orig_dept_units.get(slug),
                False,
                None,
            )

    unit_details_cache: dict[str, Mapping[str, Any] | None] = {}
    if overall_unit_slug is not None:
        unit_details_cache[overall_unit_slug] = overall_detail

    def _get_unit_detail(slug: str) -> Mapping[str, Any] | None:
        if slug not in unit_details_cache:
            unit_details_cache[slug] = load_unit(plan_year, slug)
        return unit_details_cache[slug]

    changed_units: list[dict[str, Any]] = []
    for slug, (u_node, orig_u_node, in_task_lens, area_code) in units_registry.items():
        res_fig = _find_figure(u_node.get("figures"), plan_year, "plan")
        orig_res_fig = (
            _find_figure(orig_u_node.get("figures"), plan_year, "plan")
            if orig_u_node is not None
            else None
        )
        res_rep = res_fig.get("replaced") if res_fig else None
        res_rep_map = res_rep if isinstance(res_rep, Mapping) else None

        fin_fig = _find_figure(u_node.get("financial"), plan_year, "plan")
        orig_fin_fig = (
            _find_figure(orig_u_node.get("financial"), plan_year, "plan")
            if orig_u_node is not None
            else None
        )
        fin_rep = fin_fig.get("replaced") if fin_fig else None
        fin_rep_map = fin_rep if isinstance(fin_rep, Mapping) else None

        comm_fig = _find_figure(u_node.get("financial"), None, "commitment")
        orig_comm_fig = (
            _find_figure(orig_u_node.get("financial"), None, "commitment")
            if orig_u_node is not None
            else None
        )
        comm_rep = comm_fig.get("replaced") if comm_fig else None
        comm_rep_map = comm_rep if isinstance(comm_rep, Mapping) else None

        u_obj_meta = u_node.get("unit")
        is_overall_form_unit = (
            isinstance(u_obj_meta, Mapping) and u_obj_meta.get("level") == OVERALL_PLAN_UNIT.level
        )
        u_detail_for_pages = _get_unit_detail(slug)
        u_metric_pages = _extract_unit_metric_evidence(
            u_detail_for_pages,
            plan_year=plan_year,
            is_whole_budget=is_overall_form_unit,
            profile=profile,
        )

        u_changes: list[dict[str, Any]] = []

        def _add_metric(
            measure_key: str,
            orig_val: int | None,
            cur_val: int | None,
            signed: bool,
            derived: bool,
            rep_map: Mapping[str, Any] | None,
            _u_changes: list[dict[str, Any]] = u_changes,
            _u_metric_pages: Mapping[
                str, tuple[int | None, int | None, int | None, int | None]
            ] = u_metric_pages,
            _is_whole_budget: bool = slug == overall_unit_slug,
        ) -> None:
            if orig_val == cur_val:
                return
            diff_val = None if orig_val is None or cur_val is None else cur_val - orig_val
            tbl_orig_p, tbl_supp_p, _tbl_orig_sl, _tbl_supp_sl = _u_metric_pages.get(
                measure_key, (None, None, None, None)
            )
            rep_orig_p = (
                None if rep_map is None or rep_map.get("page") is None else int(rep_map["page"])
            )
            rep_supp_p = (
                None
                if derived or rep_map is None or rep_map.get("supplement_page") is None
                else int(rep_map["supplement_page"])
            )
            orig_p = tbl_orig_p if tbl_orig_p is not None else rep_orig_p
            supp_p = None if derived else (tbl_supp_p if tbl_supp_p is not None else rep_supp_p)
            if _is_whole_budget:
                # The unit repeats the overall plan's rows, so it names their pages too.
                is_commitment = measure_key == "commitment"
                orig_p, supp_p, _orig_sl, _supp_sl = _overall_row_pages(
                    statement=(
                        "result" if measure_key in overall_result_row_by_key else "financial"
                    ),
                    key=measure_key,
                    col_key=(None, "commitment") if is_commitment else (plan_year, "plan"),
                    derived=derived,
                    supp_ref=_find_supp_ref(
                        raw_supps,
                        None if rep_map is None else rep_map.get("supplement"),
                        None if rep_map is None else rep_map.get("supplement_document_sha256"),
                    )
                    or latest_supp,
                    section_orig_page=rep_orig_p,
                    section_supp_page=rep_supp_p,
                )
            _u_changes.append(
                {
                    "measure_key": measure_key,
                    "original_eur": orig_val,
                    "in_force_eur": cur_val,
                    "diff_eur": diff_val,
                    "signed": signed,
                    "derived": derived,
                    "original_page": orig_p,
                    "supplement_page": supp_p,
                }
            )

        if res_fig is not None and (orig_res_fig is not None or res_rep_map is not None):
            d_res = bool(res_rep_map.get("derived")) if res_rep_map else False
            for m_key, m_signed in (("expenses", False), ("income", False), ("result", True)):
                cur_m = None if res_fig.get(m_key) is None else int(res_fig[m_key])
                if orig_res_fig is not None:
                    orig_m = None if orig_res_fig.get(m_key) is None else int(orig_res_fig[m_key])
                else:
                    orig_m = (
                        None
                        if res_rep_map is None or res_rep_map.get(m_key) is None
                        else int(res_rep_map[m_key])
                    )
                _add_metric(m_key, orig_m, cur_m, m_signed, d_res, res_rep_map)

        if fin_fig is not None and (orig_fin_fig is not None or fin_rep_map is not None):
            d_fin = bool(fin_rep_map.get("derived")) if fin_rep_map else False
            for m_key, m_signed in _UNIT_FINANCIAL_SPECS:
                cur_m = None if fin_fig.get(m_key) is None else int(fin_fig[m_key])
                if orig_fin_fig is not None:
                    orig_m = None if orig_fin_fig.get(m_key) is None else int(orig_fin_fig[m_key])
                else:
                    orig_m = (
                        None
                        if fin_rep_map is None or fin_rep_map.get(m_key) is None
                        else int(fin_rep_map[m_key])
                    )
                _add_metric(m_key, orig_m, cur_m, m_signed, d_fin, fin_rep_map)

        if comm_fig is not None and (orig_comm_fig is not None or comm_rep_map is not None):
            cur_cm = (
                None if comm_fig.get("investing_out") is None else int(comm_fig["investing_out"])
            )
            if orig_comm_fig is not None:
                orig_cm = (
                    None
                    if orig_comm_fig.get("investing_out") is None
                    else int(orig_comm_fig["investing_out"])
                )
            else:
                orig_cm = (
                    None
                    if comm_rep_map is None or comm_rep_map.get("investing_out") is None
                    else int(comm_rep_map["investing_out"])
                )
            _add_metric(
                "commitment",
                orig_cm,
                cur_cm,
                False,
                bool(comm_rep_map.get("derived")) if comm_rep_map else False,
                comm_rep_map,
            )

        if not u_changes:
            continue

        max_abs = max((abs(c["diff_eur"]) if c["diff_eur"] is not None else 0) for c in u_changes)
        is_u_derived = all(c["derived"] for c in u_changes)
        supp_page = (
            None
            if is_u_derived
            else _single_page_or_none(
                [
                    None
                    if r is None or r.get("supplement_page") is None
                    else int(r["supplement_page"])
                    for r in (res_rep_map, fin_rep_map, comm_rep_map)
                ]
            )
        )
        orig_page = _single_page_or_none(
            [
                None if r is None or r.get("page") is None else int(r["page"])
                for r in (res_rep_map, fin_rep_map, comm_rep_map)
            ]
        )
        u_supp_num = (
            (res_rep_map.get("supplement") if res_rep_map else None)
            or (fin_rep_map.get("supplement") if fin_rep_map else None)
            or (comm_rep_map.get("supplement") if comm_rep_map else None)
        )
        u_supp_sha = (
            (res_rep_map.get("supplement_document_sha256") if res_rep_map else None)
            or (fin_rep_map.get("supplement_document_sha256") if fin_rep_map else None)
            or (comm_rep_map.get("supplement_document_sha256") if comm_rep_map else None)
        )
        u_supp_ref = _find_supp_ref(raw_supps, u_supp_num, u_supp_sha) or latest_supp
        u_obj = u_node.get("unit")
        u_name = normalize_printed_label(
            str(
                (u_obj.get("name") if isinstance(u_obj, Mapping) else None)
                or u_node.get("label")
                or ""
            )
        )

        changed_units.append(
            {
                "slug": slug,
                "name": u_name,
                "in_task_lens": in_task_lens,
                "task_area_code": area_code,
                "max_abs_delta_eur": max_abs,
                "derived": is_u_derived,
                "supplement_number": int(u_supp_ref["number"]),
                "supplement_document_sha256": str(u_supp_ref["sha256"]),
                "supplement_page": supp_page,
                "original_page": orig_page,
                "changes": u_changes,
            }
        )

    changed_units.sort(
        key=lambda u: (-int(u["max_abs_delta_eur"]), str(u["name"]).casefold(), str(u["slug"]))
    )

    # 4. Per-unit table changes, dropped accounts & chart changes
    income_view_for_plan = (
        (income_for_plan_year.get("planned") or income_for_plan_year.get("default"))
        if isinstance(income_for_plan_year, Mapping)
        else None
    )
    unit_details_out: list[dict[str, Any]] = []
    total_changed_tables = 0
    total_dropped_items = 0
    total_tov_changed = 0
    total_tov_unchanged = 0
    for slug in sorted(units_registry):
        u_node = units_registry[slug][0]
        detail = _get_unit_detail(slug)
        known_tov = _index_known_tax_overview_accounts_by_row(income_view_for_plan, unit_slug=slug)
        u_detail, tbl_cnt, drop_cnt, tov_chg, tov_unchg = _build_unit_detail_supplements(
            slug=slug,
            unit_node=u_node,
            detail=detail,
            plan_year=plan_year,
            known_tov_by_row=known_tov,
            stored_tov_verdicts=stored_tov_verdicts,
            out_tov_verdicts=out_tov_verdicts,
            profile=profile,
        )
        total_changed_tables += tbl_cnt
        total_dropped_items += drop_cnt
        total_tov_changed += tov_chg
        total_tov_unchanged += tov_unchg
        if u_detail is not None:
            unit_details_out.append(u_detail)

    # 5. Per-lens node column changes
    node_changes: list[dict[str, Any]] = []
    result_changed_cols: set[tuple[int, str]] = set()
    for lens_name, tree in (("task", task_tree), ("department", dept_tree)):
        nc, rc = _build_node_column_changes(lens=lens_name, tree=tree)
        node_changes.extend(nc)
        result_changed_cols.update(rc)

    # 6. Check summary
    res_status = "unchanged" if not result_changed else ("derived" if res_derived else "verified")
    fin_status = (
        "unchanged" if not financial_changed else ("derived" if fin_derived else "verified")
    )
    comm_status = (
        "unchanged" if not commitments_changed else ("derived" if comm_derived else "verified")
    )
    derived_units_count = sum(1 for u in changed_units if u["derived"])
    overall_status = (
        "derived"
        if ("derived" in (res_status, fin_status, comm_status) or derived_units_count > 0)
        else "verified"
    )
    check_summary = {
        "plan_year": plan_year,
        "supplement_count": len(raw_supps),
        "status": overall_status,
        "result_overall_status": res_status,
        "financial_overall_status": fin_status,
        "commitment_status": comm_status,
        "changed_units_count": len(changed_units),
        "derived_units_count": derived_units_count,
        "changed_tables_count": total_changed_tables,
        "dropped_items_count": total_dropped_items,
        "tax_overview_changed_count": total_tov_changed,
        "tax_overview_unchanged_count": total_tov_unchanged,
    }

    plan_summary = {
        "plan_year": plan_year,
        "figure_kind": figure_kind_for_column("budget_plan", "plan"),
        "original_document": dict(plan["document"]),
        "supplements": raw_supps,
        "latest_supplement": latest_supp,
        "check": check_summary,
        "result_changed": result_changed,
        "financial_changed": financial_changed,
        "investments_changed": investments_changed,
        "loans_changed": loans_changed,
        "commitments_changed": commitments_changed,
        "result_totals": result_totals,
        "financial_totals": financial_totals,
        "commitment": commitment,
        "changed_units": changed_units,
        "result_changed_columns": [
            {
                "fiscal_year": fy,
                "role": role,
                "figure_kind": figure_kind_for_column("budget_plan", role),
            }
            for fy, role in sorted(result_changed_cols)
        ],
        "units": unit_details_out,
        "node_changes": node_changes,
    }
    return plan_summary, check_summary


def _compute_multi_year_sections(
    *,
    budget: Mapping[str, Any],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    series_payload: Mapping[str, Any],
    income_by_year: Mapping[int, Mapping[str, Any]],
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
    stored_tov_verdicts_by_plan_year: Mapping[
        int, Mapping[tuple[str, str, int, int, str, int], bool]
    ]
    | None = None,
    profile: StateProfile,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute overview_years, trend_nodes, and income_kind_years multi-year entries."""
    plan_summary_by_year: dict[int, Mapping[str, Any]] = {
        int(p["plan_year"]): p for p in budget.get("plans") or ()
    }
    supplemented_years = {py for py, p in plans_by_year.items() if p.get("supplements")} | {
        py for py, p in plan_summary_by_year.items() if p.get("supplements")
    }

    years_list = list(budget.get("years") or ())

    # 1. overview_years (Home.astro)
    overview_years: list[dict[str, Any]] = []
    for fy_entry in years_list:
        if _has_accounts_result(fy_entry) or _has_plan_actual_column(fy_entry):
            continue
        best = fy_entry.get("best")
        if not isinstance(best, Mapping):
            continue
        py = int(best["plan_year"])
        if py not in supplemented_years:
            continue
        totals = best.get("totals")
        if not isinstance(totals, Mapping):
            continue
        rep = totals.get("replaced")
        if not isinstance(rep, Mapping):
            continue
        cur_exp = None if totals.get("expenses") is None else int(totals["expenses"])
        orig_exp = None if rep.get("expenses") is None else int(rep["expenses"])
        if cur_exp == orig_exp:
            continue
        overview_years.append(
            _make_multi_year_entry(
                fiscal_year=int(fy_entry["fiscal_year"]),
                plan_year=py,
                figure_kind=figure_kind_for_column("budget_plan", str(best.get("role") or "plan")),
                rep=rep,
                measure_key=None,
                original_eur=orig_exp,
                in_force_eur=cur_exp,
            )
        )

    # 2. trend_nodes (TrendNode.astro)
    task_indexes: dict[int, tuple[Mapping[str, Any] | None, dict[str, Mapping[str, Any]]]] = {}
    for py, tree in task_trees_by_plan_year.items():
        root_n, by_id_n, _, _ = _index_tree(tree)
        task_indexes[py] = (root_n, by_id_n)

    inv_trend_by_year: dict[int, Mapping[str, Any]] = {
        int(entry["fiscal_year"]): entry for entry in series_payload.get("investments_years") or ()
    }

    trend_nodes: list[dict[str, Any]] = []
    for node_series in series_payload.get("nodes") or ():
        nid = str(node_series["id"])
        is_root = str(node_series.get("kind")) == "root"
        result_entries: list[dict[str, Any]] = []
        investment_entries: list[dict[str, Any]] = []
        seen_keys: set[tuple[int, int, str]] = set()

        for fy_entry in years_list:
            fy = int(fy_entry["fiscal_year"])
            best = fy_entry["best"]
            planned = fy_entry.get("planned")
            if is_root:
                sources: list[Mapping[str, Any]] = []
                if not _has_accounts_result(fy_entry):
                    sources.append(best)
                if isinstance(planned, Mapping) and (
                    _has_accounts_result(fy_entry)
                    or int(planned["plan_year"]) != int(best["plan_year"])
                    or str(planned["role"]) != str(best["role"])
                ):
                    sources.append(planned)
            else:
                sources = [
                    best
                    if not _is_accounts_only_actual(fy_entry)
                    else (planned if isinstance(planned, Mapping) else best)
                ]

            for src in sources:
                src_py = int(src["plan_year"])
                src_role = str(src["role"])
                if src_py not in supplemented_years or src_py not in task_indexes:
                    continue
                root_n, by_id_n = task_indexes[src_py]
                target = root_n if is_root else by_id_n.get(nid)
                if target is None:
                    continue
                fig = _find_figure(target.get("figures"), fy, src_role)
                rep = fig.get("replaced") if fig is not None else None
                if fig is None or not isinstance(rep, Mapping):
                    continue
                dedup_key = (fy, src_py, src_role)
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                if is_root:
                    for m_key, m_signed in _RESULT_SPECS:
                        cur_v = None if fig.get(m_key) is None else int(fig[m_key])
                        orig_v = None if rep.get(m_key) is None else int(rep[m_key])
                        if cur_v != orig_v:
                            result_entries.append(
                                _make_multi_year_entry(
                                    fiscal_year=fy,
                                    plan_year=src_py,
                                    figure_kind=figure_kind_for_column("budget_plan", src_role),
                                    rep=rep,
                                    measure_key=m_key,
                                    original_eur=orig_v,
                                    in_force_eur=cur_v,
                                    signed=m_signed,
                                )
                            )
                else:
                    cur_e = None if fig.get("expenses") is None else int(fig["expenses"])
                    orig_e = None if rep.get("expenses") is None else int(rep["expenses"])
                    if cur_e != orig_e:
                        result_entries.append(
                            _make_multi_year_entry(
                                fiscal_year=fy,
                                plan_year=src_py,
                                figure_kind=figure_kind_for_column("budget_plan", src_role),
                                rep=rep,
                                measure_key=None,
                                original_eur=orig_e,
                                in_force_eur=cur_e,
                            )
                        )

            if is_root:
                best_py = int(best["plan_year"])
                if best_py in supplemented_years and best_py in task_indexes:
                    inv_entry = inv_trend_by_year.get(fy)
                    fin = (
                        inv_entry.get("figures")
                        if isinstance(inv_entry, Mapping)
                        and (
                            inv_entry.get("status") == "planning"
                            or (
                                inv_entry.get("source_kind") == "plan"
                                and not bool(inv_entry.get("is_actual"))
                            )
                        )
                        else None
                    )
                    frep = fin.get("replaced") if isinstance(fin, Mapping) else None
                    if isinstance(fin, Mapping) and isinstance(frep, Mapping):
                        inv_fk = (
                            str(inv_entry["figure_kind"])
                            if isinstance(inv_entry, Mapping) and inv_entry.get("figure_kind")
                            else figure_kind_for_column(
                                "budget_plan",
                                "planning"
                                if isinstance(inv_entry, Mapping)
                                and inv_entry.get("status") == "planning"
                                else "plan",
                            )
                        )
                        for m_key in ("investing_out", "borrowing"):
                            cur_v = None if fin.get(m_key) is None else int(fin[m_key])
                            orig_v = None if frep.get(m_key) is None else int(frep[m_key])
                            if cur_v != orig_v:
                                investment_entries.append(
                                    _make_multi_year_entry(
                                        fiscal_year=fy,
                                        plan_year=best_py,
                                        figure_kind=inv_fk,
                                        rep=frep,
                                        measure_key=m_key,
                                        original_eur=orig_v,
                                        in_force_eur=cur_v,
                                    )
                                )

        if result_entries or investment_entries:
            trend_nodes.append(
                {
                    "node_id": nid,
                    "result_entries": result_entries,
                    "investment_entries": investment_entries,
                }
            )

    # 3. income_kind_years (IncomeKind.astro)
    row_slug_pairs: dict[int, str] = {}
    for inc_payload in income_by_year.values():
        def_view = inc_payload.get("default")
        if isinstance(def_view, Mapping):
            for kind in def_view.get("kinds") or ():
                rno = int(kind["row"])
                if rno not in row_slug_pairs and kind.get("slug_en"):
                    row_slug_pairs[rno] = str(kind["slug_en"])

    navigable_years = [
        fy_entry for fy_entry in years_list if fy_entry.get("status") in ("actual", "plan")
    ]
    income_kind_years: list[dict[str, Any]] = []
    for row_no in sorted(row_slug_pairs):
        slug_en = row_slug_pairs[row_no]
        entries: list[dict[str, Any]] = []
        for fy_entry in navigable_years:
            if _has_accounts_result(fy_entry) or _has_plan_actual_column(fy_entry):
                continue
            best = fy_entry.get("best")
            if not isinstance(best, Mapping) or best.get("role") != "plan":
                continue
            py = int(best["plan_year"])
            if py not in supplemented_years:
                continue
            fy = int(fy_entry["fiscal_year"])
            fy_income = income_by_year.get(fy)
            if not isinstance(fy_income, Mapping):
                continue
            def_view = fy_income.get("default")
            if not isinstance(def_view, Mapping):
                continue
            gf_slugs = list(def_view.get("general_finance_unit_slugs") or ())
            if not gf_slugs:
                continue
            known_for_row = _index_known_tax_overview_accounts_by_row(def_view).get(row_no, {})
            for gf_slug in gf_slugs:
                detail = load_unit(py, str(gf_slug))
                if not isinstance(detail, Mapping):
                    continue
                for tbl in detail.get("tables") or ():
                    if tbl.get("statement") != "result":
                        continue
                    cols = list(tbl.get("columns") or ())
                    lines = list(tbl.get("lines") or ())
                    for col_idx, col in enumerate(cols):
                        if col.get("role") != "plan" or col.get("fiscal_year") != fy:
                            continue
                        row_item_lines = [
                            ln
                            for ln in lines
                            if int(ln["row"]) == row_no
                            and ln.get("item") is not None
                            and ln.get("breakdown") is not False
                        ]
                        row_items_all_dropped = (
                            len(row_item_lines) > 0
                            and all(
                                (
                                    ln.get("amounts")[col_idx]
                                    if col_idx < len(ln.get("amounts") or ())
                                    else None
                                )
                                is None
                                for ln in row_item_lines
                            )
                            and any(
                                (
                                    ln.get("replaced")[col_idx]
                                    if col_idx < len(ln.get("replaced") or ())
                                    else None
                                )
                                is not None
                                for ln in row_item_lines
                            )
                        )
                        for ln in lines:
                            if int(ln["row"]) != row_no:
                                continue
                            reps = ln.get("replaced") or ()
                            rep = reps[col_idx] if col_idx < len(reps) else None
                            if not isinstance(rep, Mapping):
                                continue
                            amts = ln.get("amounts") or ()
                            raw_in_force = amts[col_idx] if col_idx < len(amts) else None
                            in_force_val = None if raw_in_force is None else int(raw_in_force)
                            orig_val = (
                                None if rep.get("amount_eur") is None else int(rep["amount_eur"])
                            )
                            is_tov_rounded = False
                            tov_prec = 1
                            raw_item = ln.get("item")
                            item_str = None if raw_item is None else str(raw_item).strip()
                            if in_force_val is None and item_str is not None and known_for_row:
                                hit = known_for_row.get(item_str)
                                if hit is not None:
                                    in_force_val, tov_prec = hit
                                    is_tov_rounded = True
                            if (
                                row_items_all_dropped
                                and item_str is not None
                                and in_force_val is None
                            ):
                                continue
                            if in_force_val == orig_val:
                                continue
                            if in_force_val is None and orig_val == 0:
                                continue
                            if is_tov_rounded and in_force_val is not None and orig_val is not None:
                                py_verdicts = (
                                    None
                                    if stored_tov_verdicts_by_plan_year is None
                                    else stored_tov_verdicts_by_plan_year.get(py)
                                )
                                if py_verdicts is not None and item_str is not None:
                                    vkey = (
                                        str(gf_slug),
                                        "result",
                                        int(tbl.get("part") or 1),
                                        row_no,
                                        item_str,
                                        fy,
                                    )
                                    if vkey not in py_verdicts:
                                        msg = (
                                            f"Missing stored tax-overview verdict for {vkey!r}. "
                                            "Run `haushalt release` and `haushalt freeze` again."
                                        )
                                        raise ValueError(msg)
                                    if py_verdicts[vkey]:
                                        continue
                                elif _is_within_tax_overview_precision(
                                    in_force_val, orig_val, tov_prec
                                ):
                                    continue
                            raw_label = str(ln.get("label") or "")
                            disp_label, is_trunc = chart_format_for_account_line(
                                item_str or "",
                                raw_label,
                                ln.get("display_label"),
                                ln.get("label_truncated"),
                                profile=profile,
                            )
                            entries.append(
                                _make_multi_year_entry(
                                    fiscal_year=fy,
                                    plan_year=py,
                                    figure_kind=figure_kind_for_column("budget_plan", "plan"),
                                    rep=rep,
                                    measure_key=None,
                                    original_eur=orig_val,
                                    in_force_eur=in_force_val,
                                    item=item_str,
                                    label=raw_label,
                                    display_label=disp_label,
                                    label_truncated=is_trunc,
                                    is_tax_overview_rounded=is_tov_rounded,
                                )
                            )
        if entries:
            income_kind_years.append(
                {
                    "row": row_no,
                    "slug_en": slug_en,
                    "entries": entries,
                }
            )

    return overview_years, trend_nodes, income_kind_years


def _index_stored_tov_verdicts(
    row: SupplementCheckRow,
) -> dict[tuple[str, str, int, int, str, int], bool]:
    return {
        (
            str(v["unit_slug"]),
            str(v["statement"]),
            int(v["part"]),
            int(v["row"]),
            str(v["item"]),
            int(v["fiscal_year"]),
        ): bool(v["within_precision"])
        for v in row.tax_overview_verdicts
    }


def build_supplements_answer_from_loaders(
    *,
    release: Mapping[str, Any],
    area: Mapping[str, Any],
    budget: Mapping[str, Any],
    plans_by_year: Mapping[int, Mapping[str, Any]],
    task_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    dept_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    orig_plans_by_year: Mapping[int, Mapping[str, Any]],
    orig_task_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    orig_dept_trees_by_plan_year: Mapping[int, Mapping[str, Any]],
    income_by_year: Mapping[int, Mapping[str, Any]],
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
    series_payload: Mapping[str, Any] | None = None,
    accounts_docs_by_year: Mapping[int, Mapping[str, Any]] | None = None,
    stored_checks: Mapping[int, SupplementCheckRow] | None = None,
    require_stored_checks: bool = False,
    overall_supp_pages_by_year: Mapping[
        int,
        Mapping[
            tuple[str, int, str, tuple[int | None, str], int],
            int | tuple[int | None, int | None],
        ],
    ]
    | None = None,
    profile: StateProfile,
) -> dict[str, Any]:
    """Assemble ``GET /v1/budget/{ars}/supplements`` from preloaded read-API structures."""
    release_label = str(release.get("label") or "")
    plan_years_desc = sorted(
        {int(p["plan_year"]) for p in budget.get("plans") or ()},
        reverse=True,
    )

    checks_out: list[dict[str, Any]] = []
    plans_out: list[dict[str, Any]] = []
    stored_tov_by_year: dict[int, dict[tuple[str, str, int, int, str, int], bool]] = {}

    for py in plan_years_desc:
        plan = plans_by_year.get(py)
        if plan is None:
            continue
        stored = None if stored_checks is None else stored_checks.get(py)
        if require_stored_checks and stored is None:
            msg = (
                f"Release {release_label!r} predates published.haushalt_supplement_check "
                f"(missing check for plan year {py}). "
                "Run `haushalt release` and `haushalt freeze` again."
            )
            raise ValueError(msg)
        stored_tov_map: dict[tuple[str, str, int, int, str, int], bool] | None = None
        if stored is not None:
            stored_tov_map = _index_stored_tov_verdicts(stored)
            stored_tov_by_year[py] = stored_tov_map

        plan_summary, computed_check = _compute_plan_supplement_summary(
            plan_year=py,
            plan=plan,
            original_plan=orig_plans_by_year.get(py),
            task_tree=task_trees_by_plan_year.get(py),
            original_task_tree=orig_task_trees_by_plan_year.get(py),
            dept_tree=dept_trees_by_plan_year.get(py),
            original_dept_tree=orig_dept_trees_by_plan_year.get(py),
            income_for_plan_year=income_by_year.get(py),
            load_unit=load_unit,
            overall_supp_pages=(
                None if overall_supp_pages_by_year is None else overall_supp_pages_by_year.get(py)
            ),
            stored_tov_verdicts=stored_tov_map,
            profile=profile,
        )
        if stored is not None:
            stored_dict = _check_dict_from_row(stored)
            if require_stored_checks and computed_check != stored_dict:
                mismatches = [
                    f"{k}: stored={stored_dict.get(k)!r} vs computed={computed_check.get(k)!r}"
                    for k in sorted(set(stored_dict) | set(computed_check))
                    if stored_dict.get(k) != computed_check.get(k)
                ]
                msg = (
                    f"Release {release_label!r} stored supplement check for plan year {py} "
                    f"contradicts the computed answer ({', '.join(mismatches)}). "
                    "Run `haushalt release` and `haushalt freeze` again."
                )
                raise ValueError(msg)
            final_check = stored_dict
        else:
            final_check = computed_check
        checks_out.append(final_check)
        if plan_summary is not None:
            plan_summary["check"] = final_check
            plans_out.append(plan_summary)

    effective_series = (
        series_payload
        if series_payload is not None
        else build_series_answer_from_loaders(
            release=release,
            area=area,
            budget=budget,
            plans_by_year=plans_by_year,
            task_trees_by_plan_year=task_trees_by_plan_year,
            accounts_docs_by_year=accounts_docs_by_year or {},
            profile=profile,
        )
    )

    overview_years, trend_nodes, income_kind_years = _compute_multi_year_sections(
        budget=budget,
        plans_by_year=plans_by_year,
        task_trees_by_plan_year=task_trees_by_plan_year,
        series_payload=effective_series,
        income_by_year=income_by_year,
        load_unit=load_unit,
        stored_tov_verdicts_by_plan_year=stored_tov_by_year or None,
        profile=profile,
    )

    return {
        "release": dict(release),
        "area": dict(area),
        "checks": checks_out,
        "plans": plans_out,
        "overview_years": overview_years,
        "trend_nodes": trend_nodes,
        "income_kind_years": income_kind_years,
    }


def _collect_release_inputs(
    data: PublishedRelease,
    ars: str,
    *,
    product_areas: Mapping[str, str] | None = None,
    context: ReleaseSeriesContext | None = None,
    prebuilt_units: Mapping[tuple[int, str], Mapping[str, Any]] | None = None,
    prebuilt_income: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_orig_plans: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_orig_task_trees: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_orig_dept_trees: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_series: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    from haushalt.answers import (
        ProblemError,
        column_role,
        get_accounts,
        get_budget,
        get_lens,
        get_original_lens,
        get_original_plan,
        get_plan,
        get_tax_overview,
        get_unit,
    )

    areas_table = dict(data.profile.product_areas) if product_areas is None else product_areas
    budget = context.budget if context is not None else get_budget(data, ars)
    plans_by_year: dict[int, Mapping[str, Any]] = (
        dict(context.plans_by_year) if context is not None else {}
    )
    task_trees: dict[int, Mapping[str, Any]] = (
        dict(context.task_trees) if context is not None else {}
    )
    dept_trees: dict[int, Mapping[str, Any]] = (
        dict(context.dept_trees) if context is not None else {}
    )
    orig_plans: dict[int, Mapping[str, Any]] = (
        dict(prebuilt_orig_plans) if prebuilt_orig_plans is not None else {}
    )
    orig_task_trees: dict[int, Mapping[str, Any]] = (
        dict(prebuilt_orig_task_trees) if prebuilt_orig_task_trees is not None else {}
    )
    orig_dept_trees: dict[int, Mapping[str, Any]] = (
        dict(prebuilt_orig_dept_trees) if prebuilt_orig_dept_trees is not None else {}
    )
    accounts_by_year: dict[int, Mapping[str, Any]] = (
        dict(context.accounts_by_year) if context is not None else {}
    )
    accounts_docs_by_year: dict[int, Mapping[str, Any]] = (
        dict(context.accounts_docs_by_year) if context is not None else {}
    )
    unit_cache: dict[tuple[int, str], Mapping[str, Any] | None] = (
        dict(prebuilt_units) if prebuilt_units is not None else {}
    )

    for plan_entry in budget.get("plans") or ():
        py = int(plan_entry["plan_year"])
        if py not in plans_by_year:
            plans_by_year[py] = get_plan(data, ars, py)
        plan_doc = plans_by_year[py]
        lenses = list(plan_doc.get("lenses") or ())
        if "task" in lenses and py not in task_trees:
            task_trees[py] = get_lens(data, ars, py, "task", product_areas=areas_table)
        if "department" in lenses and py not in dept_trees:
            dept_trees[py] = get_lens(data, ars, py, "department", product_areas=areas_table)
        if plan_doc.get("supplements"):
            if py not in orig_plans:
                orig_plans[py] = get_original_plan(data, ars, py)
            if "task" in lenses and py not in orig_task_trees:
                orig_task_trees[py] = get_original_lens(
                    data, ars, py, "task", product_areas=areas_table
                )
            if "department" in lenses and py not in orig_dept_trees:
                orig_dept_trees[py] = get_original_lens(
                    data, ars, py, "department", product_areas=areas_table
                )

    if context is None:
        acc_years = sorted(
            {doc.plan_year for doc in data.documents if doc.kind == "annual_accounts"}
        )
        for fy in acc_years:
            if fy not in accounts_by_year:
                acc = get_accounts(data, ars, fy)
                accounts_by_year[fy] = acc
                if isinstance(acc.get("document"), Mapping):
                    accounts_docs_by_year[fy] = dict(acc["document"])

    def _load_unit(py: int, slug: str) -> Mapping[str, Any] | None:
        key = (py, slug)
        if key not in unit_cache:
            try:
                unit_cache[key] = get_unit(data, ars, py, slug, product_areas=areas_table)
            except ProblemError:
                unit_cache[key] = None
        return unit_cache[key]

    income_by_year: dict[int, Mapping[str, Any]] = (
        dict(prebuilt_income) if prebuilt_income is not None else {}
    )
    if prebuilt_income is None:
        tax_ov = get_tax_overview(data, ars) if data.tax_overview else None
        for fy in available_income_years(data, ars):
            income_by_year[fy] = build_income_answer(
                data,
                ars,
                fy,
                product_areas=areas_table,
                require_stored_checks=False,
                prebuilt_budget=budget,
                prebuilt_task_trees=task_trees,
                prebuilt_accounts=accounts_by_year,
                prebuilt_tax_overview=tax_ov,
                prebuilt_units={k: v for k, v in unit_cache.items() if v is not None},
                prebuilt_orig_task_trees=orig_task_trees,
            )

    series_payload = (
        prebuilt_series
        if prebuilt_series is not None
        else build_series_answer(
            data,
            ars,
            product_areas=areas_table,
            context=ReleaseSeriesContext(
                budget=budget,
                plans_by_year=plans_by_year,
                task_trees=task_trees,
                dept_trees=dept_trees,
                accounts_by_year=accounts_by_year,
                accounts_docs_by_year=accounts_docs_by_year,
            ),
        )
    )

    overall_supp_pages_by_year: dict[
        int, dict[tuple[str, int, str, tuple[int | None, str], int], tuple[int | None, int | None]]
    ] = {}
    for ov_row in data.supplement_overall:
        if ov_row.ars != ars or (ov_row.page is None and ov_row.source_line is None):
            continue
        ov_role = column_role(ov_row.kind, ov_row.fiscal_year, ov_row.plan_year)
        ov_fy = None if ov_row.kind == "commitment" else ov_row.fiscal_year
        overall_supp_pages_by_year.setdefault(ov_row.plan_year, {})[
            (
                ov_row.statement,
                ov_row.supplement,
                ov_row.document_sha256,
                (ov_fy, ov_role),
                ov_row.row_no,
            )
        ] = (ov_row.page, ov_row.source_line)

    return {
        "budget": budget,
        "plans_by_year": plans_by_year,
        "task_trees": task_trees,
        "dept_trees": dept_trees,
        "orig_plans": orig_plans,
        "orig_task_trees": orig_task_trees,
        "orig_dept_trees": orig_dept_trees,
        "income_by_year": income_by_year,
        "load_unit": _load_unit,
        "series_payload": series_payload,
        "accounts_docs_by_year": accounts_docs_by_year,
        "overall_supp_pages_by_year": overall_supp_pages_by_year,
    }


def compute_supplement_checks(
    data: PublishedRelease,
    *,
    product_areas: Mapping[str, str] | None = None,
    context: ReleaseSeriesContext | None = None,
) -> tuple[SupplementCheckRow, ...]:
    """Compute every ``published.haushalt_supplement_check`` row for ``data`` during release."""
    from haushalt.answers import SupplementCheckRow

    ars = data.release.ars
    inputs = _collect_release_inputs(
        data,
        ars,
        product_areas=product_areas,
        context=context,
    )
    budget = inputs["budget"]
    plans_by_year = inputs["plans_by_year"]
    rows: list[SupplementCheckRow] = []
    for plan_entry in sorted(
        budget.get("plans") or (), key=lambda p: int(p["plan_year"]), reverse=True
    ):
        py = int(plan_entry["plan_year"])
        plan = plans_by_year.get(py)
        if plan is None:
            continue
        verdicts: list[dict[str, Any]] = []
        _, chk = _compute_plan_supplement_summary(
            plan_year=py,
            plan=plan,
            original_plan=inputs["orig_plans"].get(py),
            task_tree=inputs["task_trees"].get(py),
            original_task_tree=inputs["orig_task_trees"].get(py),
            dept_tree=inputs["dept_trees"].get(py),
            original_dept_tree=inputs["orig_dept_trees"].get(py),
            income_for_plan_year=inputs["income_by_year"].get(py),
            load_unit=inputs["load_unit"],
            overall_supp_pages=inputs["overall_supp_pages_by_year"].get(py),
            out_tov_verdicts=verdicts,
            profile=data.profile,
        )
        rows.append(
            SupplementCheckRow(
                ars=ars,
                plan_year=int(chk["plan_year"]),
                supplement_count=int(chk["supplement_count"]),
                status=str(chk["status"]),
                result_overall_status=str(chk["result_overall_status"]),
                financial_overall_status=str(chk["financial_overall_status"]),
                commitment_status=str(chk["commitment_status"]),
                changed_units_count=int(chk["changed_units_count"]),
                derived_units_count=int(chk["derived_units_count"]),
                changed_tables_count=int(chk["changed_tables_count"]),
                dropped_items_count=int(chk["dropped_items_count"]),
                tax_overview_changed_count=int(chk["tax_overview_changed_count"]),
                tax_overview_unchanged_count=int(chk["tax_overview_unchanged_count"]),
                tax_overview_verdicts=tuple(verdicts),
            )
        )
    return tuple(rows)


def build_supplements_answer(
    data: PublishedRelease,
    ars: str,
    *,
    product_areas: Mapping[str, str] | None = None,
    require_stored_checks: bool = False,
    context: ReleaseSeriesContext | None = None,
    prebuilt_units: Mapping[tuple[int, str], Mapping[str, Any]] | None = None,
    prebuilt_income: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_orig_plans: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_orig_task_trees: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_orig_dept_trees: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_series: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build ``GET /v1/budget/{ars}/supplements`` from a :class:`PublishedRelease`."""
    inputs = _collect_release_inputs(
        data,
        ars,
        product_areas=product_areas,
        context=context,
        prebuilt_units=prebuilt_units,
        prebuilt_income=prebuilt_income,
        prebuilt_orig_plans=prebuilt_orig_plans,
        prebuilt_orig_task_trees=prebuilt_orig_task_trees,
        prebuilt_orig_dept_trees=prebuilt_orig_dept_trees,
        prebuilt_series=prebuilt_series,
    )
    budget = inputs["budget"]
    stored_checks = {c.plan_year: c for c in data.supplement_checks if c.ars == ars}
    return build_supplements_answer_from_loaders(
        release=budget["release"],
        area=budget["area"],
        budget=budget,
        plans_by_year=inputs["plans_by_year"],
        task_trees_by_plan_year=inputs["task_trees"],
        dept_trees_by_plan_year=inputs["dept_trees"],
        orig_plans_by_year=inputs["orig_plans"],
        orig_task_trees_by_plan_year=inputs["orig_task_trees"],
        orig_dept_trees_by_plan_year=inputs["orig_dept_trees"],
        income_by_year=inputs["income_by_year"],
        load_unit=inputs["load_unit"],
        series_payload=inputs["series_payload"],
        accounts_docs_by_year=inputs["accounts_docs_by_year"],
        stored_checks=stored_checks,
        require_stored_checks=require_stored_checks,
        overall_supp_pages_by_year=inputs["overall_supp_pages_by_year"],
        profile=data.profile,
    )
