"""Release-time cash roll-forward and annual-accounts column population checks.

Both checks are pure functions of released rows and the state profile. They
name no municipality, year, page, or form row number.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from haushalt.load import ACCOUNTS_UNIT, OVERALL_PLAN_UNIT
from haushaltsrecht import StateProfile


@dataclass(frozen=True)
class CashCheckRow:
    """One row of ``published.haushalt_cash_check``."""

    sha256: str
    doc_kind: str
    plan_year: int
    status: str
    rolls_forward: bool
    opening_unpopulated: bool
    columns: tuple[dict[str, Any], ...]
    breaks: tuple[dict[str, Any], ...]

    def to_api_dict(self) -> dict[str, Any]:
        """Serialise into the OpenAPI ``CashCheck`` object."""
        return {
            "status": self.status,
            "rolls_forward": self.rolls_forward,
            "opening_unpopulated": self.opening_unpopulated,
            "columns": [dict(c) for c in self.columns],
            "breaks": [dict(b) for b in self.breaks],
        }


@dataclass(frozen=True)
class AccountsColumnCheckRow:
    """One row of ``published.haushalt_accounts_column_check``."""

    fiscal_year: int
    column_no: int
    column_fiscal_year: int | None
    role: str
    cell_count: int
    nonzero_count: int
    filled: bool
    reason: str | None

    def to_api_dict(self) -> dict[str, Any]:
        """Serialise into the OpenAPI ``AccountsColumnCheck`` object."""
        return {
            "column": self.column_no,
            "fiscal_year": self.column_fiscal_year,
            "role": self.role,
            "cell_count": self.cell_count,
            "nonzero_count": self.nonzero_count,
            "filled": self.filled,
            "reason": self.reason,
        }


def _accounts_column_role(kind: str) -> str | None:
    if kind == "result":
        return "actual"
    if kind == "plan":
        return "updated_plan"
    if kind == "carryover":
        return "carryover"
    return None


def _plan_column_role(kind: str, fiscal_year: int | None, plan_year: int) -> str:
    if kind == "result":
        return "actual"
    if kind == "commitment":
        return "commitment"
    if kind == "carryover":
        return "carryover"
    if fiscal_year is None or fiscal_year == plan_year:
        return "plan"
    if fiscal_year < plan_year:
        return "previous_plan"
    return "planning"


def evaluate_accounts_column_counts(
    *,
    closing_year: int,
    col_max_no: Mapping[tuple[int | None, str], int],
    col_counts: Mapping[tuple[int | None, str], int],
    col_nonzero: Mapping[tuple[int | None, str], int],
) -> tuple[AccountsColumnCheckRow, ...]:
    """Evaluate column population for one annual-accounts document from semantic counts.

    Shared by :func:`compute_accounts_column_checks` and fixture generation so the
    unfilled-column rule lives in one place.
    """
    has_nonzero_closing = any(
        role == "actual" and col_fy == closing_year and col_nonzero.get((col_fy, role), 0) > 0
        for (col_fy, role) in col_max_no
    )
    results: list[AccountsColumnCheckRow] = []
    for sem_key in sorted(
        col_max_no,
        key=lambda k: (col_max_no[k], k[0] is None, k[0] or 0, k[1]),
    ):
        col_fy, role = sem_key
        col_no = col_max_no[sem_key]
        cell_count = col_counts.get(sem_key, 0)
        nonzero_count = col_nonzero.get(sem_key, 0)
        unfilled = (
            role == "actual"
            and col_fy != closing_year
            and cell_count > 0
            and nonzero_count == 0
            and has_nonzero_closing
        )
        results.append(
            AccountsColumnCheckRow(
                fiscal_year=closing_year,
                column_no=col_no,
                column_fiscal_year=col_fy,
                role=role,
                cell_count=cell_count,
                nonzero_count=nonzero_count,
                filled=not unfilled,
                reason=(
                    "Previous-year result column contains only zeros beside a non-zero "
                    "closing result; left unfilled in the source document"
                    if unfilled
                    else None
                ),
            )
        )
    return tuple(results)


def compute_accounts_column_checks(
    release: Any = None,
    *,
    documents: Sequence[Any] | None = None,
    amounts: Sequence[Any] | None = None,
) -> tuple[AccountsColumnCheckRow, ...]:
    """Check every column of every released annual accounts document for population.

    Rule (never by year): a non-closing ``actual`` (``kind == "result"``) column
    whose released cells are all zero beside a non-zero closing-year ``actual``
    column is marked ``filled = False`` because the column was left unfilled in
    the source document rather than carrying real zeros.
    """
    if release is not None:
        documents = release.documents if documents is None else documents
        amounts = release.amounts if amounts is None else amounts
    assert documents is not None and amounts is not None
    accounts_docs = [doc for doc in documents if doc.kind == "annual_accounts"]
    if not accounts_docs:
        return ()

    amounts_by_doc: dict[str, list[Any]] = defaultdict(list)
    for amt in amounts:
        amounts_by_doc[amt.document_sha256].append(amt)

    results: list[AccountsColumnCheckRow] = []
    for doc in sorted(accounts_docs, key=lambda d: (d.plan_year, d.sha256)):
        doc_amounts = amounts_by_doc.get(doc.sha256, [])
        # Group by semantic column (fiscal_year, role) — matching get_accounts's
        # _collect_statement_columns(..., by_key_max=True) — because annual accounts
        # tables in one document can assign different printed column_no values to the
        # same semantic column (e.g. JA 2019: col 4 is Plan 2019 on p. 93 and
        # Result 2018 on p. 94 / Finanzrechnung).
        col_max_no: dict[tuple[int | None, str], int] = {}
        col_counts: dict[tuple[int | None, str], int] = defaultdict(int)
        col_nonzero: dict[tuple[int | None, str], int] = defaultdict(int)
        for amt in doc_amounts:
            role = _accounts_column_role(amt.kind)
            if role is None:
                continue
            sem_key = (amt.fiscal_year, role)
            prev_no = col_max_no.get(sem_key)
            if prev_no is None or amt.column_no > prev_no:
                col_max_no[sem_key] = amt.column_no
            col_counts[sem_key] += 1
            is_nonzero = (
                amt.amount_cents != 0
                if getattr(amt, "amount_cents", None) is not None
                else amt.amount_eur != 0
            )
            if is_nonzero:
                col_nonzero[sem_key] += 1

        results.extend(
            evaluate_accounts_column_counts(
                closing_year=doc.plan_year,
                col_max_no=col_max_no,
                col_counts=col_counts,
                col_nonzero=col_nonzero,
            )
        )
    return tuple(results)


def compute_cash_checks(
    release: Any = None,
    *,
    documents: Sequence[Any] | None = None,
    units: Sequence[Any] | None = None,
    amounts: Sequence[Any] | None = None,
    accounts_column_checks: Sequence[AccountsColumnCheckRow] | None = None,
    supplement_overall: Sequence[Any] | None = None,
    profile: StateProfile | None = None,
) -> tuple[CashCheckRow, ...]:
    """Compute release-time cash roll-forward and post-supplement basis checks per base document.

    Covers every released ``budget_plan`` and ``annual_accounts`` document.
    Checks closing[y] == opening[y+1] (within 1 EUR rounding for whole-EUR plans,
    exact cents for cent-precision accounts), flags unpopulated opening cash
    (all zero openings beside non-zero closing/change), and marks unsupplemented
    planning years after a supplemented year as ``basis = "original_plan"``.
    """
    if release is not None:
        documents = release.documents if documents is None else documents
        units = release.units if units is None else units
        amounts = release.amounts if amounts is None else amounts
        profile = release.profile if profile is None else profile
        if supplement_overall is None:
            supplement_overall = getattr(release, "supplement_overall", ())
        if accounts_column_checks is None:
            accounts_column_checks = (
                release.accounts_column_checks
                if release.accounts_column_checks
                else compute_accounts_column_checks(documents=documents, amounts=amounts)
            )
    assert (
        documents is not None and units is not None and amounts is not None and profile is not None
    )
    if accounts_column_checks is None:
        accounts_column_checks = ()
    if supplement_overall is None:
        supplement_overall = ()
    base_docs = [doc for doc in documents if doc.kind in ("budget_plan", "annual_accounts")]
    if not base_docs:
        return ()

    supp_overall_years_by_plan: dict[int, set[int]] = defaultdict(set)
    for srow in supplement_overall:
        if (
            getattr(srow, "statement", None) == "financial"
            and getattr(srow, "kind", None) == "plan"
            and getattr(srow, "fiscal_year", None) is not None
        ):
            supp_overall_years_by_plan[int(srow.plan_year)].add(int(srow.fiscal_year))

    unit_level_by_key: dict[tuple[int, str], str] = {(u.plan_year, u.slug): u.level for u in units}
    unfilled_acc_cols: set[tuple[int, int | None, str]] = {
        (chk.fiscal_year, chk.column_fiscal_year, chk.role)
        for chk in accounts_column_checks
        if not chk.filled
    }

    # Group amounts belonging to each base document's overall financial statement.
    # Remember: supplemented cells carry document_sha256 == supplement's sha256,
    # so we index by (plan_year, is_accounts) instead of only base document_sha256!
    fin_rows_by_doc: dict[tuple[int, str], list[Any]] = defaultdict(list)
    for amt in amounts:
        if amt.statement != "financial" or amt.item_no is not None or amt.part != 1:
            continue
        level = unit_level_by_key.get((amt.plan_year, amt.unit_slug))
        if level == OVERALL_PLAN_UNIT.level:
            fin_rows_by_doc[(amt.plan_year, "budget_plan")].append(amt)
        elif level == ACCOUNTS_UNIT.level:
            fin_rows_by_doc[(amt.plan_year, "annual_accounts")].append(amt)

    results: list[CashCheckRow] = []
    for doc in sorted(base_docs, key=lambda d: (d.plan_year, d.kind, d.sha256)):
        form = (
            profile.accounts_financial
            if doc.kind == "annual_accounts"
            else profile.overall_financial
        )
        open_row = form.cash_opening
        close_row = form.cash_closing
        change_row = form.cash_change
        doc_rows = fin_rows_by_doc.get((doc.plan_year, doc.kind), [])

        if open_row is None or close_row is None or not doc_rows:
            results.append(
                CashCheckRow(
                    sha256=doc.sha256,
                    doc_kind=doc.kind,
                    plan_year=doc.plan_year,
                    status="absent",
                    rolls_forward=False,
                    opening_unpopulated=False,
                    columns=(),
                    breaks=(),
                )
            )
            continue

        # Collect per-column cash values.
        col_data: dict[int, dict[str, Any]] = {}
        has_any_cash_row = False
        for amt in doc_rows:
            if amt.row_no not in (open_row, close_row, change_row):
                continue
            has_any_cash_row = True
            if doc.kind == "annual_accounts":
                if amt.kind != "result":
                    continue
                if (doc.plan_year, amt.fiscal_year, "actual") in unfilled_acc_cols:
                    continue
                role = "actual"
            else:
                if amt.kind not in ("result", "plan") or amt.fiscal_year is None:
                    continue
                role = _plan_column_role(amt.kind, amt.fiscal_year, doc.plan_year)

            rec = col_data.setdefault(
                amt.column_no,
                {
                    "column": amt.column_no,
                    "fiscal_year": amt.fiscal_year,
                    "role": role,
                    "opening_eur": None,
                    "closing_eur": None,
                    "change_eur": None,
                    "opening_cents": None,
                    "closing_cents": None,
                    "from_supplement": False,
                },
            )
            if getattr(amt, "supplement", None) is not None:
                rec["from_supplement"] = True
            cents = getattr(amt, "amount_cents", None)
            if amt.row_no == open_row:
                rec["opening_eur"] = amt.amount_eur
                rec["opening_cents"] = cents
            elif amt.row_no == close_row:
                rec["closing_eur"] = amt.amount_eur
                rec["closing_cents"] = cents
            elif amt.row_no == change_row:
                rec["change_eur"] = amt.amount_eur

        if not has_any_cash_row or not col_data:
            results.append(
                CashCheckRow(
                    sha256=doc.sha256,
                    doc_kind=doc.kind,
                    plan_year=doc.plan_year,
                    status="absent",
                    rolls_forward=False,
                    opening_unpopulated=False,
                    columns=(),
                    breaks=(),
                )
            )
            continue

        ordered_cols = sorted(
            col_data.values(),
            key=lambda c: (c["fiscal_year"] is None, c["fiscal_year"] or 0, c["column"]),
        )
        opening_unpopulated = all((c["opening_eur"] or 0) == 0 for c in ordered_cols) and any(
            (c["closing_eur"] or 0) != 0 or (c["change_eur"] or 0) != 0 for c in ordered_cols
        )
        # Supplemented years come from the supplement's own overall financial plan
        # (published.haushalt_supplement_overall) and the table's supplemented cells,
        # never from cash rows alone: e.g. 1. Nachtrag 2025 amends 2025 overall
        # investments/borrowing (and 2026-2027 partial investments) while leaving
        # 2025 cash rows unchanged, so 2026-2028 must still be marked original_plan.
        supp_years_set: set[int] = set()
        if doc.kind == "budget_plan":
            supp_years_set = set(supp_overall_years_by_plan.get(doc.plan_year, ()))
            if not supp_years_set:
                supp_years_set = {
                    int(amt.fiscal_year)
                    for amt in doc_rows
                    if getattr(amt, "supplement", None) is not None
                    and getattr(amt, "supplement_derived", None) is None
                    and amt.kind == "plan"
                    and amt.fiscal_year is not None
                }
            if not supp_years_set:
                supp_years_set = {
                    int(amt.fiscal_year)
                    for amt in doc_rows
                    if getattr(amt, "supplement", None) is not None
                    and amt.kind == "plan"
                    and amt.fiscal_year is not None
                }
        for rec in ordered_cols:
            if rec["fiscal_year"] in supp_years_set and rec["role"] != "actual":
                rec["from_supplement"] = True
        max_supp_year = max(supp_years_set) if supp_years_set else None

        # Assign basis per column.
        for rec in ordered_cols:
            if opening_unpopulated:
                rec["basis"] = "unpopulated"
            elif (
                max_supp_year is not None
                and not rec["from_supplement"]
                and rec["fiscal_year"] is not None
                and rec["fiscal_year"] > max_supp_year
            ):
                rec["basis"] = "original_plan"
            else:
                rec["basis"] = "in_force"
            rec["rolls_forward_from_prev"] = None

        breaks: list[dict[str, Any]] = []
        eur_tolerance = 0 if doc.kind == "annual_accounts" else 1
        for prev_rec, curr_rec in pairwise(ordered_cols):
            prev_fy = prev_rec["fiscal_year"]
            curr_fy = curr_rec["fiscal_year"]
            prev_close = prev_rec["closing_eur"]
            curr_open = curr_rec["opening_eur"]
            if (
                prev_fy is None
                or curr_fy is None
                or curr_fy != prev_fy + 1
                or prev_close is None
                or curr_open is None
            ):
                continue

            if (
                doc.kind == "annual_accounts"
                and prev_rec["closing_cents"] is not None
                and curr_rec["opening_cents"] is not None
            ):
                exact_match = prev_rec["closing_cents"] == curr_rec["opening_cents"]
            else:
                exact_match = abs(curr_open - prev_close) <= eur_tolerance
            diff_eur = curr_open - prev_close

            if opening_unpopulated:
                curr_rec["rolls_forward_from_prev"] = None
                if prev_close != curr_open:
                    breaks.append(
                        {
                            "from_year": prev_fy,
                            "to_year": curr_fy,
                            "prev_closing_eur": prev_close,
                            "next_opening_eur": curr_open,
                            "diff_eur": diff_eur,
                            "kind": "unpopulated_opening",
                        }
                    )
            elif exact_match:
                curr_rec["rolls_forward_from_prev"] = True
            elif not prev_rec["from_supplement"] and curr_rec["from_supplement"]:
                curr_rec["rolls_forward_from_prev"] = False
                breaks.append(
                    {
                        "from_year": prev_fy,
                        "to_year": curr_fy,
                        "prev_closing_eur": prev_close,
                        "next_opening_eur": curr_open,
                        "diff_eur": diff_eur,
                        "kind": "pre_supplement_opening_update",
                    }
                )
            elif prev_rec["basis"] == "in_force" and curr_rec["basis"] == "original_plan":
                curr_rec["rolls_forward_from_prev"] = False
                breaks.append(
                    {
                        "from_year": prev_fy,
                        "to_year": curr_fy,
                        "prev_closing_eur": prev_close,
                        "next_opening_eur": curr_open,
                        "diff_eur": diff_eur,
                        "kind": "post_supplement_original_basis",
                    }
                )
            else:
                curr_rec["rolls_forward_from_prev"] = False
                breaks.append(
                    {
                        "from_year": prev_fy,
                        "to_year": curr_fy,
                        "prev_closing_eur": prev_close,
                        "next_opening_eur": curr_open,
                        "diff_eur": diff_eur,
                        "kind": "roll_forward_mismatch",
                    }
                )

        has_mismatch = any(b["kind"] == "roll_forward_mismatch" for b in breaks)
        has_original_basis = any(c["basis"] == "original_plan" for c in ordered_cols)
        if opening_unpopulated or has_mismatch:
            status = "not_comparable"
            rolls_forward = False
        elif has_original_basis:
            status = "partial_original_basis"
            rolls_forward = True
        else:
            status = "ok"
            rolls_forward = True

        api_columns = tuple(
            {
                "column": rec["column"],
                "fiscal_year": rec["fiscal_year"],
                "role": rec["role"],
                "opening_eur": rec["opening_eur"],
                "closing_eur": rec["closing_eur"],
                "comparable": (
                    not opening_unpopulated
                    and not has_mismatch
                    and rec["opening_eur"] is not None
                    and rec["closing_eur"] is not None
                ),
                "basis": rec["basis"],
                "rolls_forward_from_prev": rec["rolls_forward_from_prev"],
            }
            for rec in ordered_cols
        )
        results.append(
            CashCheckRow(
                sha256=doc.sha256,
                doc_kind=doc.kind,
                plan_year=doc.plan_year,
                status=status,
                rolls_forward=rolls_forward,
                opening_unpopulated=opening_unpopulated,
                columns=api_columns,
                breaks=tuple(breaks),
            )
        )
    return tuple(results)


def cash_check_basis_by_column(
    cash_check: CashCheckRow | None,
) -> Mapping[int, str]:
    """Return ``column_no -> basis`` for a document's cash check."""
    if cash_check is None:
        return {}
    return {int(c["column"]): str(c["basis"]) for c in cash_check.columns}


def cash_check_basis_by_key(
    cash_check: CashCheckRow | None,
) -> Mapping[tuple[int | None, str], str]:
    """Return ``(fiscal_year, role) -> basis`` for a document's cash check."""
    if cash_check is None:
        return {}
    return {
        (
            None if c.get("fiscal_year") is None else int(c["fiscal_year"]),
            str(c["role"]),
        ): str(c["basis"])
        for c in cash_check.columns
    }
