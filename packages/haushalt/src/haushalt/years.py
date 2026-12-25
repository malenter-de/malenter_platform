"""Resolve each fiscal year's best and planned figure across released plans.

Pure function with no database dependency. Implements the selection order
declared by ``FiscalYear`` and ``YearSource`` in
``spec/api/haushalt.openapi.yaml``:

- ``best``: the actual result (``actual``) from the newest released plan that
  prints one; otherwise the year's own plan (``plan``); otherwise the plan as
  the newest later plan repeats it (``previous_plan``); otherwise the financial
  planning (``planning``) of the newest plan that reaches the year.
- ``status``: ``actual``, ``plan`` (for ``plan`` or ``previous_plan``), or
  ``planning`` accordingly.
- ``planned``: the same order without ``actual`` and without ``planning``, or
  ``None`` where neither exists.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from haushalt.caveats import figure_kind_for_column

_BEST_PRIORITY: Mapping[str, int] = {
    "actual": 0,
    "plan": 1,
    "previous_plan": 2,
    "planning": 3,
}

_PLANNED_PRIORITY: Mapping[str, int] = {
    "plan": 0,
    "previous_plan": 1,
}

_STATUS_BY_ROLE: Mapping[str, str] = {
    "actual": "actual",
    "plan": "plan",
    "previous_plan": "plan",
    "planning": "planning",
}


@dataclass(frozen=True)
class _YearCandidate:
    plan_year: int
    fiscal_year: int
    role: str
    totals: Mapping[str, Any]
    supplement: int | None = None


def _year_source_dict(candidate: _YearCandidate) -> dict[str, Any]:
    totals = candidate.totals
    fk = figure_kind_for_column("budget_plan", candidate.role)
    totals_dict: dict[str, Any] = {
        "fiscal_year": candidate.fiscal_year,
        "role": candidate.role,
        "figure_kind": fk,
        "income": None if totals["income"] is None else int(totals["income"]),
        "expenses": None if totals["expenses"] is None else int(totals["expenses"]),
        "result": None if totals["result"] is None else int(totals["result"]),
    }
    replaced = totals.get("replaced")
    if isinstance(replaced, Mapping):
        totals_dict["replaced"] = dict(replaced)
    out: dict[str, Any] = {
        "plan_year": candidate.plan_year,
        "role": candidate.role,
        "figure_kind": fk,
        "totals": totals_dict,
    }
    if candidate.supplement is not None:
        out["supplement"] = candidate.supplement
    return out


def fiscal_years(
    plans: Sequence[Mapping[str, Any]],
    *,
    accounts: Mapping[int, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build ``Budget.years`` entries from released plans' column totals and annual accounts.

    Each element of ``plans`` is a mapping carrying ``plan_year`` (``int``) and
    ``totals`` (a sequence of ``ResultFigures``-shaped mappings, such as the
    ``plans`` list built for ``getBudget``). Commitment columns (``role ==
    "commitment"``) and columns without a ``fiscal_year`` are ignored.

    When ``accounts`` maps a fiscal year to its released ``AccountsSummary``,
    ``FiscalYear.accounts`` carries that summary, and ``FiscalYear.status`` is
    upgraded to ``"actual"`` when ``accounts.totals`` carries at least one
    non-null result figure (so a financial-only accounts release whose result
    statement was held back does not mislabel a plan as actual); otherwise
    ``accounts`` is ``None``.

    Args:
        plans: Released plans of one area in any order, each with
            ``plan_year`` and ``totals``.
        accounts: Optional mapping from fiscal year to ``AccountsSummary``
            dictionary for years with released annual accounts.

    Returns:
        List of ``FiscalYear`` dictionaries ordered by ``fiscal_year``
        ascending (oldest first).

    Raises:
        ValueError: If two plans share a ``plan_year``, a plan has duplicate
            ``(fiscal_year, role)`` columns, a column carries an unsupported
            ``role``, or a ``plan`` column's ``fiscal_year`` does not equal its
            ``plan_year``.
    """
    seen_plan_years: set[int] = set()
    candidates_by_year: dict[int, list[_YearCandidate]] = defaultdict(list)

    for plan in plans:
        plan_year = int(plan["plan_year"])
        if plan_year in seen_plan_years:
            msg = f"Duplicate plan_year {plan_year}"
            raise ValueError(msg)
        seen_plan_years.add(plan_year)

        plan_supplements = plan.get("supplements") or ()
        max_plan_supp = max((int(s["number"]) for s in plan_supplements), default=None)
        seen_plan_cols: set[tuple[int, str]] = set()
        for column in plan["totals"]:
            role = str(column["role"])
            if role == "commitment":
                continue
            if role not in _BEST_PRIORITY:
                msg = f"Unsupported column role {role!r} in plan {plan_year}"
                raise ValueError(msg)

            raw_fy = column.get("fiscal_year")
            if raw_fy is None:
                continue
            fy = int(raw_fy)

            if role == "plan" and fy != plan_year:
                msg = f"Plan {plan_year} has role 'plan' for mismatched fiscal_year {fy}"
                raise ValueError(msg)

            col_key = (fy, role)
            if col_key in seen_plan_cols:
                msg = f"Duplicate column ({fy}, {role!r}) in plan {plan_year}"
                raise ValueError(msg)
            seen_plan_cols.add(col_key)

            replaced = column.get("replaced")
            col_supp: int | None = None
            if isinstance(replaced, Mapping) and replaced.get("supplement") is not None:
                col_supp = int(replaced["supplement"])
            elif role == "plan" and max_plan_supp is not None:
                col_supp = max_plan_supp

            candidates_by_year[fy].append(
                _YearCandidate(
                    plan_year=plan_year,
                    fiscal_year=fy,
                    role=role,
                    totals=column,
                    supplement=col_supp,
                )
            )

    result: list[dict[str, Any]] = []
    for fy in sorted(candidates_by_year):
        candidates = candidates_by_year[fy]
        best = min(candidates, key=lambda c: (_BEST_PRIORITY[c.role], -c.plan_year))
        planned_candidates = [c for c in candidates if c.role in _PLANNED_PRIORITY]
        planned = (
            min(planned_candidates, key=lambda c: (_PLANNED_PRIORITY[c.role], -c.plan_year))
            if planned_candidates
            else None
        )
        acc_summary = None if accounts is None else accounts.get(fy)
        acc_totals = None if acc_summary is None else acc_summary.get("totals")
        has_accounts_result = isinstance(acc_totals, Mapping) and any(
            acc_totals.get(key) is not None for key in ("income", "expenses", "result")
        )
        status = "actual" if has_accounts_result else _STATUS_BY_ROLE[best.role]
        parts_fk = figure_kind_for_column("budget_plan", best.role)
        best_fk = "annual_accounts" if has_accounts_result else parts_fk
        result.append(
            {
                "fiscal_year": fy,
                "status": status,
                "figure_kind": best_fk,
                "parts_figure_kind": parts_fk,
                "best": _year_source_dict(best),
                "planned": None if planned is None else _year_source_dict(planned),
                "accounts": None if acc_summary is None else dict(acc_summary),
            }
        )
    return result
