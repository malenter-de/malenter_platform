"""Compute read-API income answers and release-time row-sum checks for ``haushalt``.

Pure functions over an in-memory :class:`haushalt.answers.PublishedRelease`:
- Locates general-finance units under the state product framework
  (``6.1.1`` and ``6.1.2`` from :mod:`haushaltsrecht.state_forms`).
- Extracts single accounts per unit by ``(block, slug_en)`` independently in
  each unit (never applying a row number found in one unit to another unit's
  26- or 27-row form; Review 3 L1).
- Annotates every account with written-out labels, 50-character truncation
  flags, and non-cash / internal-charge marks from
  :mod:`haushaltsrecht.account_chart`.
- Identifies the district levy strictly by statutory account number
  (Kontenart ``5372`` via :func:`haushaltsrecht.account_chart.is_district_levy_account`),
  never by words in a printed label.
- Resolves supplementary-budget dropped items and preliminary-report tax
  overview fallbacks (§ 6 Abs. 1 Nr. 1 GemHVO).
- Computes the accounts-sum versus printed-row comparison stored in
  ``published.haushalt_income_check`` during :func:`haushalt.release.release`
  and returns those check results in every :func:`build_income_answer` payload.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from haushalt.caveats import figure_kind_for_column
from haushaltsrecht import StateProfile

if TYPE_CHECKING:
    from haushalt.answers import IncomeCheckRow, PublishedRelease

KIND_SLUG_TAXES = "taxes"
KIND_SLUG_OTHER_INCOME = "other-income"
KIND_SLUG_TRANSFER_EXPENSES = "grants-and-levies"
KIND_SLUG_INTEREST_PAID = "interest-paid"

_OTHER_UNITS_SENTINEL_SLUG = "__other-units__"

# Suffixes that explicitly mark a municipal correction account in German
# municipal accounting (Kontenart prefix + identical stripped base label).
_CORRECTION_LABEL_SUFFIX_RE = re.compile(
    r"\s*(?:[–—-]\s*)?"
    r"(?:EÖB[\s-]+Korrektur|Eröffnungsbilanz[\s-]+Korrektur|Korrektur|Berichtigung|Storno)\s*$",
    re.IGNORECASE,
)
_ITEM_CODE_RE = re.compile(r"^\d{4,}$")


def _collapse_ws(text: str) -> str:
    return " ".join(text.split())


def _normalized_matter_label(label: str) -> str:
    return _collapse_ws(label).casefold()


def _common_prefix_length(a: str, b: str) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def net_account_correction_pairs(
    accounts: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Net explicitly marked correction accounts against their base account (M1)."""
    entries: list[dict[str, Any]] = []
    for acc in accounts:
        if acc.get("is_row_fallback"):
            continue
        item = str(acc.get("item") or "").strip()
        label = str(acc.get("label") or "")
        display_label = acc.get("display_label")
        entries.append(
            {
                "item": item,
                "label": label,
                "display_label": None if display_label is None else str(display_label),
                "label_truncated": bool(acc.get("label_truncated", False)),
                "cash_effect": acc.get("cash_effect"),
                "cash_effect_code": acc.get("cash_effect_code"),
                "chart_source": acc.get("chart_source"),
                "amount_eur": int(acc["amount_eur"]),
                "merged_items": [item] if item else [""],
            }
        )

    consumed: set[int] = set()
    for j, corr in enumerate(entries):
        if j in consumed:
            continue
        corr_code = str(corr["item"]).strip()
        if not _ITEM_CODE_RE.match(corr_code):
            continue
        corr_label = str(corr["display_label"] or corr["label"]).strip()
        if not _CORRECTION_LABEL_SUFFIX_RE.search(corr_label):
            continue
        stripped_base = _normalized_matter_label(_CORRECTION_LABEL_SUFFIX_RE.sub("", corr_label))
        if not stripped_base:
            continue
        kontenart = corr_code[:4]

        best_idx = -1
        best_prefix = -1
        for i, cand in enumerate(entries):
            if i == j or i in consumed:
                continue
            cand_code = str(cand["item"]).strip()
            if not _ITEM_CODE_RE.match(cand_code) or cand_code[:4] != kontenart:
                continue
            cand_label = str(cand["display_label"] or cand["label"]).strip()
            if _CORRECTION_LABEL_SUFFIX_RE.search(cand_label):
                continue
            if _normalized_matter_label(cand_label) != stripped_base:
                continue
            pref_len = _common_prefix_length(cand_code, corr_code)
            if pref_len > best_prefix:
                best_prefix = pref_len
                best_idx = i

        if best_idx != -1:
            entries[best_idx]["amount_eur"] = int(entries[best_idx]["amount_eur"]) + int(
                corr["amount_eur"]
            )
            entries[best_idx]["merged_items"].append(corr_code)
            consumed.add(j)

    netted = [entry for idx, entry in enumerate(entries) if idx not in consumed]
    netted.sort(key=lambda e: (-int(e["amount_eur"]), str(e["item"]).casefold()))
    return netted


def compute_cash_effect_dominance(
    netted: Sequence[Mapping[str, Any]],
    row_total: int | None,
) -> dict[str, Any] | None:
    """Return cash-effect dominance verdict when non-cash/internal > 50 % of ``row_total``."""
    if row_total is None or row_total <= 0 or not netted:
        return None

    internal_signed = 0
    non_cash_signed = 0
    has_cash_item = False
    reason_amounts: dict[str, int] = defaultdict(int)

    for entry in netted:
        amt = int(entry["amount_eur"])
        if amt == 0:
            continue
        effect = entry.get("cash_effect")
        if effect == "internal":
            internal_signed += amt
        elif effect == "non_cash":
            non_cash_signed += amt
            code = entry.get("cash_effect_code")
            if isinstance(code, str) and code:
                reason_amounts[code] += amt
        else:
            has_cash_item = True

    internal_amount = max(0, internal_signed)
    non_cash_amount = max(0, non_cash_signed)
    total_affected = internal_amount + non_cash_amount
    if total_affected <= row_total * 0.5:
        return None

    reason_codes = [
        code
        for code, amt in sorted(reason_amounts.items(), key=lambda kv: (-kv[1], kv[0]))
        if amt > 0
    ]

    if internal_amount > row_total * 0.5:
        kind = "internal"
        is_all_non_cash = False
    elif non_cash_amount > row_total * 0.5:
        kind = "non_cash"
        is_all_non_cash = (not has_cash_item) and (non_cash_amount >= row_total - len(netted))
    else:
        kind = "mixed"
        is_all_non_cash = False

    return {
        "kind": kind,
        "internal_amount_eur": internal_amount,
        "non_cash_amount_eur": non_cash_amount,
        "total_affected_amount_eur": total_affected,
        "is_all_non_cash": is_all_non_cash,
        "reason_codes": reason_codes,
    }


def _build_course_accounts(
    accounts: Sequence[Mapping[str, Any]],
    *,
    amount_field: str = "amount_eur",
) -> list[dict[str, Any]]:
    """Aggregate per-account amounts within one year/kind for multi-year courses (M1)."""
    order: list[str] = []
    merged: dict[str, dict[str, Any]] = {}
    for acc in accounts:
        if acc.get("is_row_fallback"):
            continue
        code = str(acc.get("item") or "").strip()
        label = str(acc.get("label") or "")
        display_label = acc.get("display_label")
        display_str = None if display_label is None else str(display_label)
        effective_label = _collapse_ws(display_str or label)
        key = f"item:{code}" if code else f"lbl:{effective_label.casefold()}"
        if not key or key == "lbl:":
            continue
        amt = int(acc[amount_field])
        if key not in merged:
            order.append(key)
            merged[key] = {
                "key": key,
                "item": code,
                "label": label,
                "display_label": display_str,
                "label_truncated": bool(acc.get("label_truncated", False)),
                "amount_eur": amt,
            }
        else:
            existing = merged[key]
            existing["amount_eur"] = int(existing["amount_eur"]) + amt
            if not existing["display_label"] and display_str:
                existing["display_label"] = display_str
            if not existing["label"].strip() and label.strip():
                existing["label"] = label
            if acc.get("label_truncated"):
                existing["label_truncated"] = True
    return [merged[k] for k in order]


def _enrich_income_kind_aggregates(entry: dict[str, Any]) -> dict[str, Any]:
    """Attach pre-computed netted accounts, course accounts, dominance, and dropped total (M1)."""
    accounts = entry.get("accounts") or ()
    dropped = entry.get("dropped_original_accounts") or ()
    all_dropped = entry.get("all_dropped_original_accounts") or ()
    tax_overview_source = entry.get("tax_overview_source")

    netted = net_account_correction_pairs(accounts)
    dominance = (
        compute_cash_effect_dominance(netted, entry.get("amount_eur"))
        if entry.get("breakdown_source") == "accounts"
        else None
    )
    course_accounts = _build_course_accounts(accounts, amount_field="amount_eur")
    dropped_for_course = all_dropped if (tax_overview_source and all_dropped) else dropped
    dropped_course_accounts = _build_course_accounts(
        dropped_for_course, amount_field="original_amount_eur"
    )
    is_partial_tax_overview = bool(
        tax_overview_source and any(not a.get("is_row_fallback") for a in accounts)
    )
    dropped_total = (
        None
        if (not dropped or is_partial_tax_overview)
        else sum(int(a["original_amount_eur"]) for a in dropped)
    )

    positive_netted = [int(a["amount_eur"]) for a in netted if int(a["amount_eur"]) > 0]
    positive_netted_sum = sum(positive_netted) if positive_netted else None
    if entry.get("breakdown_source") == "accounts":
        positive_parts_sum = positive_netted_sum
    else:
        positive_parts = [int(a["amount_eur"]) for a in accounts if int(a["amount_eur"]) > 0]
        positive_parts.extend(
            int(u["amount_eur"])
            for u in (entry.get("other_units") or ())
            if int(u["amount_eur"]) > 0
        )
        unallocated = entry.get("unallocated_amount_eur")
        if isinstance(unallocated, int) and unallocated > 0:
            positive_parts.append(unallocated)
        positive_parts_sum = sum(positive_parts) if positive_parts else None
    entry["netted_accounts"] = netted
    entry["course_accounts"] = course_accounts
    entry["dropped_course_accounts"] = dropped_course_accounts
    entry["cash_effect_dominance"] = dominance
    entry["dropped_original_total_eur"] = dropped_total
    entry["positive_netted_sum_eur"] = positive_netted_sum
    entry["positive_parts_sum_eur"] = positive_parts_sum
    return entry


@dataclass(frozen=True)
class GeneralFinanceUnits:
    """Matched general-finance units under VV-Produktrahmen SH 6.1.1 and 6.1.2."""

    tax_transfer_units: tuple[Mapping[str, Any], ...]
    finance_units: tuple[Mapping[str, Any], ...]
    all_units: tuple[Mapping[str, Any], ...]


def _select_preferred_prefix_units(
    children_by_parent: Mapping[str, Sequence[Mapping[str, Any]]],
    matched: Sequence[Mapping[str, Any]],
) -> tuple[Mapping[str, Any], ...]:
    if len(matched) <= 1:
        return tuple(matched)
    matched_ids = {str(node["id"]) for node in matched}

    def _has_matched_descendant(node_id: str) -> bool:
        for child in children_by_parent.get(node_id, ()):
            cid = str(child["id"])
            if cid in matched_ids or _has_matched_descendant(cid):
                return True
        return False

    return tuple(node for node in matched if not _has_matched_descendant(str(node["id"])))


def find_general_finance_units(
    nodes: Sequence[Mapping[str, Any]],
    *,
    profile: StateProfile,
) -> GeneralFinanceUnits:
    """Locate general-finance units under the state's tax/transfer and financial-management prefixes."""
    children_by_parent: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for node in nodes:
        parent = node.get("parent")
        if parent is not None:
            children_by_parent[str(parent)].append(node)

    raw_tax_transfer: list[Mapping[str, Any]] = []
    raw_finance: list[Mapping[str, Any]] = []
    for node in nodes:
        if node.get("kind") != "unit" or not isinstance(node.get("unit"), Mapping):
            continue
        unit = node["unit"]
        code = unit.get("code") or node.get("code")
        code_str = str(code) if code is not None else None
        if profile.is_code_under_prefix(code_str, profile.general_finance_tax_transfer_prefix):
            raw_tax_transfer.append(node)
        elif profile.is_code_under_prefix(code_str, profile.general_finance_management_prefix):
            raw_finance.append(node)

    tax_transfer = _select_preferred_prefix_units(children_by_parent, raw_tax_transfer)
    finance = _select_preferred_prefix_units(children_by_parent, raw_finance)
    seen: set[str] = set()
    all_units: list[Mapping[str, Any]] = []
    for unit in (*tax_transfer, *finance):
        uid = str(unit["id"])
        if uid not in seen:
            seen.add(uid)
            all_units.append(unit)
    return GeneralFinanceUnits(
        tax_transfer_units=tax_transfer,
        finance_units=finance,
        all_units=tuple(all_units),
    )


def _find_col_index(columns: Sequence[Mapping[str, Any]], fiscal_year: int, role: str) -> int:
    for idx, col in enumerate(columns):
        if col.get("fiscal_year") == fiscal_year and col.get("role") == role:
            return idx
    return -1


def _find_figure_index(figures: Sequence[Mapping[str, Any]], fiscal_year: int, role: str) -> int:
    for idx, fig in enumerate(figures):
        if fig.get("fiscal_year") == fiscal_year and fig.get("role") == role:
            return idx
    return -1


def _find_kind_by_slug(
    kinds: Sequence[Mapping[str, Any]] | None,
    slug_en: str,
    block: str | None = None,
) -> Mapping[str, Any] | None:
    if not kinds:
        return None
    for kind in kinds:
        if kind.get("slug_en") == slug_en and (block is None or kind.get("block") == block):
            return kind
    return None


def _get_node_kind_amount(
    node: Mapping[str, Any],
    slug_en: str,
    block: str,
    fiscal_year: int,
    role: str,
) -> int | None:
    col_idx = _find_figure_index(node.get("figures") or (), fiscal_year, role)
    if col_idx == -1:
        return None
    kind = _find_kind_by_slug(node.get("kinds"), slug_en, block)
    if kind is None:
        return None
    amounts = kind.get("amounts") or ()
    if col_idx >= len(amounts) or amounts[col_idx] is None:
        return None
    return int(amounts[col_idx])


def _get_node_interest_paid(
    node: Mapping[str, Any],
    fiscal_year: int,
    role: str,
) -> int | None:
    col_idx = _find_figure_index(node.get("figures") or (), fiscal_year, role)
    if col_idx == -1:
        return None
    kinds = node.get("kinds") or ()
    match = _find_kind_by_slug(kinds, KIND_SLUG_INTEREST_PAID, "financial")
    if match is None:
        match = next(
            (k for k in kinds if k.get("block") == "financial" and k.get("sign") == -1),
            None,
        )
    if match is None:
        return None
    amounts = match.get("amounts") or ()
    if col_idx >= len(amounts) or amounts[col_idx] is None:
        return None
    return int(amounts[col_idx])


def _pick_unit_result_table_for_slug(
    detail: Mapping[str, Any],
    target_block: str,
    target_slug_en: str,
) -> tuple[Mapping[str, Any], int] | None:
    """Find THIS unit's preferred result table and row number for ``(target_block, target_slug_en)``.

    Resolves the form row independently per unit so mixed 26-row and 27-row
    units never bleed row numbers across units (Review 3 L1).
    """
    result_tables = [t for t in detail.get("tables") or () if t.get("statement") == "result"]
    # Priority 1: table with breakdown item lines matching (block, slug_en).
    for tbl in result_tables:
        for line in tbl.get("lines") or ():
            if (
                line.get("block") == target_block
                and line.get("slug_en") == target_slug_en
                and line.get("item") is not None
                and line.get("breakdown") is not False
            ):
                return tbl, int(line["row"])
    # Priority 2: detailed table containing any line matching (block, slug_en).
    for tbl in result_tables:
        if not tbl.get("detailed"):
            continue
        for line in tbl.get("lines") or ():
            if line.get("block") == target_block and line.get("slug_en") == target_slug_en:
                return tbl, int(line["row"])
    # Priority 3: any result table containing (block, slug_en).
    for tbl in result_tables:
        for line in tbl.get("lines") or ():
            if line.get("block") == target_block and line.get("slug_en") == target_slug_en:
                return tbl, int(line["row"])
    return None


def _find_unit_row_header(
    detail: Mapping[str, Any],
    preferred_table: Mapping[str, Any],
    row_no: int,
    fiscal_year: int,
    role: str,
) -> tuple[Mapping[str, Any], Mapping[str, Any], int] | None:
    result_tables = [
        preferred_table,
        *(
            t
            for t in detail.get("tables") or ()
            if t is not preferred_table and t.get("statement") == "result"
        ),
    ]
    fallback: tuple[Mapping[str, Any], Mapping[str, Any], int] | None = None
    for tbl in result_tables:
        col_idx = _find_col_index(tbl.get("columns") or (), fiscal_year, role)
        if col_idx == -1:
            continue
        for line in tbl.get("lines") or ():
            if line.get("row") == row_no and line.get("item") is None:
                amounts = line.get("amounts") or ()
                if col_idx < len(amounts) and amounts[col_idx] is not None:
                    return line, tbl, col_idx
                if fallback is None:
                    fallback = (line, tbl, col_idx)
    return fallback


def _find_supplement_tax_overview_obs(
    val: Mapping[str, Any] | None,
    target_plan_year: int,
) -> Mapping[str, Any] | None:
    if val is None:
        return None
    best: Mapping[str, Any] | None = None
    candidates: list[Mapping[str, Any]] = [val, *(val.get("others") or ())]
    for obs in candidates:
        if (
            obs.get("source_kind") != "supplementary_budget"
            or obs.get("supplement") is None
            or obs.get("kind") != "plan"
            or obs.get("source_plan_year") != target_plan_year
            or obs.get("document_sha256") is None
            or obs.get("page") is None
        ):
            continue
        if best is None or int(obs["supplement"]) > int(best["supplement"]):
            best = obs
    return best


def _resolve_unit_account_label(
    unit_details: Sequence[tuple[Mapping[str, Any], int]],
    account_code: str | None,
    fallback_label: str,
) -> str:
    code = (account_code or "").strip()
    if not code:
        return fallback_label
    for detail, row_no in unit_details:
        for tbl in detail.get("tables") or ():
            if tbl.get("statement") != "result":
                continue
            for line in tbl.get("lines") or ():
                if line.get("row") != row_no:
                    continue
                item = line.get("item")
                if item is None or str(item).strip() != code:
                    continue
                lbl = str(line.get("label") or "").strip()
                if lbl:
                    return lbl
    return fallback_label


def _sum_printed_unit_row_total(
    unit_rows: Sequence[tuple[Mapping[str, Any], Mapping[str, Any], int]],
    fiscal_year: int,
    role: str,
) -> tuple[int | None, str | None, list[int]]:
    row_label: str | None = None
    printed_sum = 0
    has_printed = False
    pages: set[int] = set()
    for detail, preferred_tbl, row_no in unit_rows:
        hdr = _find_unit_row_header(detail, preferred_tbl, row_no, fiscal_year, role)
        if hdr is None:
            continue
        hdr_line, _, hdr_col_idx = hdr
        if row_label is None:
            row_label = str(hdr_line.get("label") or "")
        amounts = hdr_line.get("amounts") or ()
        if hdr_col_idx < len(amounts) and amounts[hdr_col_idx] is not None:
            has_printed = True
            printed_sum += int(amounts[hdr_col_idx])
            page = hdr_line.get("page")
            if isinstance(page, int) and page > 0:
                pages.add(page)
    return (printed_sum if has_printed else None), row_label, sorted(pages)


def _max_row_replaced_supplement(
    unit_rows: Sequence[tuple[Mapping[str, Any], Mapping[str, Any], int]],
    fiscal_year: int,
    role: str,
) -> int | None:
    max_supp: int | None = None
    for detail, _, row_no in unit_rows:
        for tbl in detail.get("tables") or ():
            if tbl.get("statement") != "result":
                continue
            col_idx = _find_col_index(tbl.get("columns") or (), fiscal_year, role)
            if col_idx == -1:
                continue
            for line in tbl.get("lines") or ():
                if line.get("row") != row_no:
                    continue
                replaced = line.get("replaced") or ()
                rep = replaced[col_idx] if col_idx < len(replaced) else None
                if isinstance(rep, Mapping) and rep.get("supplement") is not None:
                    s_num = int(rep["supplement"])
                    if max_supp is None or s_num > max_supp:
                        max_supp = s_num
    return max_supp


def _make_account_dict(
    *,
    unit_slug: str | None,
    unit_code: str | None,
    unit_name: str | None,
    row: int,
    item: str,
    label: str,
    amount_eur: int,
    page: int,
    is_row_fallback: bool = False,
    updated_plan_eur: int | None = None,
    diff_eur: int | None = None,
    profile: StateProfile,
) -> dict[str, Any]:
    fmt = profile.format_account_label(item or None, label)
    out: dict[str, Any] = {
        "unit_slug": unit_slug,
        "unit_code": unit_code,
        "unit_name": unit_name,
        "row": row,
        "item": item,
        "label": label,
        "display_label": fmt.display_label,
        "label_truncated": fmt.label_truncated,
        "cash_effect": fmt.cash_effect,
        "cash_effect_code": fmt.cash_effect_code,
        "chart_source": fmt.chart_source,
        "amount_eur": amount_eur,
        "page": page,
        "is_row_fallback": is_row_fallback,
    }
    if updated_plan_eur is not None:
        out["updated_plan_eur"] = updated_plan_eur
    if diff_eur is not None:
        out["diff_eur"] = diff_eur
    return out


def _make_dropped_dict(
    *,
    unit_slug: str,
    unit_code: str | None,
    unit_name: str,
    row: int,
    item: str,
    label: str,
    original_amount_eur: int,
    page: int | None,
    profile: StateProfile,
) -> dict[str, Any]:
    fmt = profile.format_account_label(item or None, label)
    return {
        "unit_slug": unit_slug,
        "unit_code": unit_code,
        "unit_name": unit_name,
        "row": row,
        "item": item,
        "label": label,
        "display_label": fmt.display_label,
        "label_truncated": fmt.label_truncated,
        "cash_effect": fmt.cash_effect,
        "cash_effect_code": fmt.cash_effect_code,
        "chart_source": fmt.chart_source,
        "original_amount_eur": original_amount_eur,
        "page": page if (isinstance(page, int) and page >= 1) else None,
    }


def _compute_row_check(
    *,
    accounts_sum_eur: int | None,
    printed_row_eur: int | None,
    unreported_count: int,
    non_fallback_count: int,
    tax_overview_source: Mapping[str, Any] | None,
    is_actual_column: bool = False,
) -> dict[str, Any]:
    if accounts_sum_eur is None or printed_row_eur is None:
        return {
            "status": "unverified",
            "accounts_sum_eur": accounts_sum_eur,
            "printed_row_eur": printed_row_eur,
            "gap_eur": None,
            "unreported_count": unreported_count,
        }
    gap = printed_row_eur - accounts_sum_eur
    if gap == 0:
        status = "exact"
    elif (
        tax_overview_source is not None
        and abs(gap) <= non_fallback_count * int(tax_overview_source["precision_eur"])
    ) or (is_actual_column and abs(gap) * 2 <= max(1, non_fallback_count)):
        status = "rounding"
    else:
        status = "mismatch"
    return {
        "status": status,
        "accounts_sum_eur": accounts_sum_eur,
        "printed_row_eur": printed_row_eur,
        "gap_eur": gap,
        "unreported_count": unreported_count,
    }


def _apply_stored_check(
    computed: dict[str, Any],
    stored_checks: Mapping[tuple[int, str, str, str], IncomeCheckRow],
    key: tuple[int, str, str, str],
    *,
    require_stored: bool = False,
) -> dict[str, Any]:
    stored = stored_checks.get(key)
    if stored is None:
        if require_stored:
            msg = (
                f"Missing stored income row-sum check in published.haushalt_income_check "
                f"for {key}; run `haushalt release` again before `haushalt freeze`."
            )
            raise ValueError(msg)
        return computed
    return {
        "status": stored.status,
        "accounts_sum_eur": stored.accounts_sum_eur,
        "printed_row_eur": stored.printed_row_eur,
        "gap_eur": stored.gap_eur,
        "unreported_count": stored.unreported_count,
    }


@dataclass(frozen=True)
class _ExtractedUnitBlock:
    row: int | None
    row_label: str | None
    accounts: tuple[dict[str, Any], ...]
    dropped_original_accounts: tuple[dict[str, Any], ...]
    all_dropped_original_accounts: tuple[dict[str, Any], ...]
    dropped_supplement_number: int | None
    breakdown_source: str
    check: dict[str, Any]
    sources: tuple[dict[str, Any], ...]
    tax_overview_source: dict[str, Any] | None


@dataclass(frozen=True)
class AcceptedTaxOverviewFallback:
    """Single canonical result of preliminary-report tax-overview row acceptance (L1)."""

    kind: str  # "full" | "partial"
    row_no: int
    row_label: str | None
    printed_row_sum: int
    unit_pages: list[int]
    lines: tuple[tuple[Mapping[str, Any], Mapping[str, Any]], ...]
    all_lines_count: int
    matched_sum: int
    remainder_amount: int
    meta: dict[str, Any]


def resolve_tax_overview_row_fallback(
    *,
    tax_overview: Mapping[str, Any] | None,
    matched_unit_rows: Sequence[tuple[Mapping[str, Any], Mapping[str, Any], int]],
    fiscal_year: int,
    role: str,
    plan_year: int,
    section: str | None = None,
) -> AcceptedTaxOverviewFallback | None:
    """Single canonical acceptance check for preliminary-report tax-overview fallback (L1).

    Shared by :mod:`haushalt.income` and :mod:`haushalt.topics` so the rules
    deciding when a supplementary budget's preliminary report may stand in for
    dropped single accounts exist once across the entire repository.
    """
    if tax_overview is None or role != "plan" or not matched_unit_rows:
        return None
    budget_rows = {row_no for _, _, row_no in matched_unit_rows}
    if len(budget_rows) != 1:
        return None
    row_no = next(iter(budget_rows))
    max_supp = _max_row_replaced_supplement(matched_unit_rows, fiscal_year, role)
    printed_row_sum, printed_label, unit_pages = _sum_printed_unit_row_total(
        matched_unit_rows, fiscal_year, role
    )

    unit_slugs = sorted(
        {
            str(det["unit"]["slug"])
            for det, _, _ in matched_unit_rows
            if isinstance(det.get("unit"), Mapping) and det["unit"].get("slug")
        }
    )

    def _build_known_accounts(
        pairs: Sequence[tuple[Mapping[str, Any], Mapping[str, Any]]],
    ) -> list[dict[str, Any]]:
        seen: dict[str, int] = {}
        for ln, obs in pairs:
            acct = ln.get("account")
            if acct:
                code = str(acct).strip()
                if code:
                    seen[code] = int(obs["amount_eur"])
        return [{"item": code, "amount_eur": amt} for code, amt in sorted(seen.items())]

    # 1. Try full-row acceptance (e.g. taxes, levies).
    matching_full: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    for line in tax_overview.get("lines") or ():
        if line.get("total") or line.get("budget_row") != row_no:
            continue
        if section is not None and line.get("section") != section:
            continue
        val = next(
            (v for v in line.get("values") or () if v.get("fiscal_year") == fiscal_year),
            None,
        )
        obs = _find_supplement_tax_overview_obs(val, plan_year)
        if obs is not None:
            matching_full.append((line, obs))

    if matching_full and not (
        max_supp is not None and any(int(obs["supplement"]) < max_supp for _, obs in matching_full)
    ):
        first_obs = matching_full[0][1]
        precision_eur = int(first_obs["precision_eur"])
        full_sum = sum(int(obs["amount_eur"]) for _, obs in matching_full)
        if (
            printed_row_sum is not None
            and abs(printed_row_sum - full_sum) <= len(matching_full) * precision_eur
        ):
            tov_meta: dict[str, Any] = {
                "supplement": int(first_obs["supplement"]),
                "source_plan_year": int(first_obs["source_plan_year"]),
                "page": int(first_obs["page"]),
                "precision_eur": precision_eur,
                "document_sha256": str(first_obs["document_sha256"]),
                "known_accounts": _build_known_accounts(matching_full),
                "unit_slugs": unit_slugs,
            }
            non_zero_lines = tuple(
                (ln, obs) for ln, obs in matching_full if int(obs["amount_eur"]) != 0
            )
            return AcceptedTaxOverviewFallback(
                kind="full",
                row_no=row_no,
                row_label=printed_label,
                printed_row_sum=printed_row_sum,
                unit_pages=unit_pages,
                lines=non_zero_lines,
                all_lines_count=len(matching_full),
                matched_sum=full_sum,
                remainder_amount=0,
                meta=tov_meta,
            )

    # 2. Try partial-row acceptance (e.g. key grants + unmapped catch-all remainder).
    unit_item_codes: set[str] = set()
    for detail, _, rno in matched_unit_rows:
        for tbl in detail.get("tables") or ():
            if tbl.get("statement") != "result":
                continue
            if _find_col_index(tbl.get("columns") or (), fiscal_year, role) == -1:
                continue
            for line in tbl.get("lines") or ():
                if (
                    line.get("row") == rno
                    and line.get("item") is not None
                    and line.get("breakdown") is not False
                ):
                    code = str(line["item"]).strip()
                    if code:
                        unit_item_codes.add(code)
    if not unit_item_codes or printed_row_sum is None:
        return None

    has_unmapped = False
    matching_partial: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    for line in tax_overview.get("lines") or ():
        if line.get("total") or line.get("budget_row") != row_no:
            continue
        if section is not None and line.get("section") != section:
            continue
        val = next(
            (v for v in line.get("values") or () if v.get("fiscal_year") == fiscal_year),
            None,
        )
        obs = _find_supplement_tax_overview_obs(val, plan_year)
        if obs is None:
            continue
        if max_supp is not None and int(obs["supplement"]) < max_supp:
            continue
        acct = line.get("account")
        if not acct:
            if int(obs["amount_eur"]) != 0:
                has_unmapped = True
            continue
        if str(acct).strip() not in unit_item_codes:
            continue
        matching_partial.append((line, obs))

    if not has_unmapped or not matching_partial:
        return None

    first_obs = matching_partial[0][1]
    precision_eur = int(first_obs["precision_eur"])
    matched_sum = sum(int(obs["amount_eur"]) for _, obs in matching_partial)
    if matched_sum > printed_row_sum + len(matching_partial) * precision_eur:
        return None

    raw_remainder = printed_row_sum - matched_sum
    remainder_amount = raw_remainder if raw_remainder > len(matching_partial) * precision_eur else 0
    tov_meta = {
        "supplement": int(first_obs["supplement"]),
        "source_plan_year": int(first_obs["source_plan_year"]),
        "page": int(first_obs["page"]),
        "precision_eur": precision_eur,
        "document_sha256": str(first_obs["document_sha256"]),
        "known_accounts": _build_known_accounts(matching_partial),
        "unit_slugs": unit_slugs,
    }
    non_zero_lines = tuple((ln, obs) for ln, obs in matching_partial if int(obs["amount_eur"]) != 0)
    return AcceptedTaxOverviewFallback(
        kind="partial",
        row_no=row_no,
        row_label=printed_label,
        printed_row_sum=printed_row_sum,
        unit_pages=unit_pages,
        lines=non_zero_lines,
        all_lines_count=len(matching_partial),
        matched_sum=matched_sum,
        remainder_amount=remainder_amount,
        meta=tov_meta,
    )


_HYPHEN_CONJ_RE = re.compile(r"([^\W\d_])-(und|oder)\b")
_PAREN_SPACE_RE = re.compile(r"([^\W\d_])\((?![ens]\)|er\)|innen\))")
_MULTI_SPACE_RE = re.compile(r"\s{2,}")


def normalize_printed_label(raw: str) -> str:
    """Normalize missing spaces carried over from printed product-framework and account names."""
    text = raw.strip()
    if not text:
        return ""
    text = _HYPHEN_CONJ_RE.sub(r"\1- \2", text)
    text = _PAREN_SPACE_RE.sub(r"\1 (", text)
    return _MULTI_SPACE_RE.sub(" ", text).strip()


def chart_format_for_account_line(
    item_code: str,
    label: str,
    display_label: Any = None,
    label_truncated: Any = None,
    *,
    profile: StateProfile,
) -> tuple[str | None, bool]:
    """Return ``(display_label, label_truncated)``, reusing pre-formatted values or falling back to the chart."""
    if (
        isinstance(display_label, str)
        and display_label.strip()
        and isinstance(label_truncated, bool)
    ):
        return (display_label, label_truncated)
    fmt = profile.format_account_label(item_code or None, label)
    return (fmt.display_label, fmt.label_truncated)


def build_account_lines_supplement_notice(
    *,
    details_by_slug: Mapping[str, Mapping[str, Any]],
    unit_slugs: Sequence[str],
    fiscal_year: int,
    role: str,
    plan_year: int,
    tax_overview: Mapping[str, Any] | None = None,
    block_slug_filter: Sequence[tuple[str, str]] | None = None,
    row_filter: Collection[int] | None = None,
    item_filter: Callable[[Mapping[str, Any]], bool] | None = None,
    known_tov_by_row: Mapping[int, Mapping[str, tuple[int, int]]] | None = None,
    profile: StateProfile,
) -> dict[str, Any] | None:
    """Single canonical account-lines supplement notice builder shared by income and topic answers (Review 2 M1).

    Applies one set of rules across both ``getIncome`` and ``getTopics``:
    - filters lines by ``(block, slug_en)`` (or fallback ``row`` numbers);
    - detects dropped-item rows and distinguishes preliminary-report-filled rows
      via :func:`resolve_tax_overview_row_fallback`;
    - keeps exact printed row-total changes when a dropped row is filled by
      rounded preliminary-report items (when the caller covers the whole row);
    - omits unchanged lines, dropped 0 EUR accounts, and differences within the
      preliminary report's rounding precision;
    - deduplicates identical ``(slug, row, item, label, original, in_force)``
      entries printed in both a unit's overview and detailed table while keeping
      distinct changes across table parts.
    """
    allowed_bs = set(block_slug_filter or ())
    allowed_rows = {int(r) for r in (row_filter or ())}
    scope_details = [details_by_slug[s] for s in unit_slugs if s in details_by_slug]

    def _line_matches_filter(line: Mapping[str, Any]) -> bool:
        if allowed_bs:
            return (line.get("block"), line.get("slug_en")) in allowed_bs
        if allowed_rows:
            return int(line["row"]) in allowed_rows
        return True

    tov_cache: dict[int, dict[str, tuple[int, int]]] = {}

    def _known_tov_accounts(row_no: int) -> dict[str, tuple[int, int]]:
        if known_tov_by_row is not None:
            return dict(known_tov_by_row.get(row_no) or {})
        if row_no in tov_cache:
            return tov_cache[row_no]
        if tax_overview is None or role != "plan":
            tov_cache[row_no] = {}
            return {}
        matched_rows: list[tuple[Mapping[str, Any], Mapping[str, Any], int]] = []
        for det in scope_details:
            for tbl in det.get("tables") or ():
                if tbl.get("statement") != "result":
                    continue
                if any(
                    ln.get("row") == row_no
                    and ln.get("item") is not None
                    and ln.get("breakdown") is not False
                    for ln in tbl.get("lines") or ()
                ):
                    matched_rows.append((det, tbl, row_no))
                    break
        acc = resolve_tax_overview_row_fallback(
            tax_overview=tax_overview,
            matched_unit_rows=matched_rows,
            fiscal_year=fiscal_year,
            role=role,
            plan_year=plan_year,
        )
        if acc is None:
            tov_cache[row_no] = {}
            return {}
        prec = int(acc.meta["precision_eur"])
        mapping = {
            str(ka["item"]).strip(): (int(ka["amount_eur"]), prec)
            for ka in acc.meta.get("known_accounts") or ()
        }
        tov_cache[row_no] = mapping
        return mapping

    changes_acc: list[dict[str, Any]] = []
    supp_pages_acc: list[int | None] = []
    orig_pages_acc: list[int | None] = []
    any_derived_acc = False
    all_derived_acc = True
    top_rep_acc: Mapping[str, Any] | None = None
    seen_keys: set[tuple[Any, ...]] = set()
    dropped_rows_map: dict[str, dict[str, Any]] = {}

    def _rec_rep(rep: Mapping[str, Any]) -> None:
        nonlocal top_rep_acc, any_derived_acc, all_derived_acc
        if top_rep_acc is None or int(rep["supplement"]) > int(top_rep_acc["supplement"]):
            top_rep_acc = rep
        is_der = bool(rep.get("derived"))
        if is_der:
            any_derived_acc = True
        else:
            all_derived_acc = False
            supp_pages_acc.append(
                None if rep.get("supplement_page") is None else int(rep["supplement_page"])
            )
        orig_pages_acc.append(None if rep.get("page") is None else int(rep["page"]))

    dropped_unit_rows: set[str] = set()
    tov_filled_unit_rows: set[str] = set()
    row_all_items_match: dict[str, bool] = {}

    for slug in unit_slugs:
        det = details_by_slug.get(slug)
        if det is None:
            continue
        items_by_row: dict[int, dict[str, Any]] = {}
        for tbl in det.get("tables") or ():
            if tbl.get("statement") != "result":
                continue
            c_idx = _find_col_index(tbl.get("columns") or (), fiscal_year, role)
            if c_idx == -1:
                continue
            for ln in tbl.get("lines") or ():
                if ln.get("item") is None or ln.get("breakdown") is False:
                    continue
                if not _line_matches_filter(ln):
                    continue
                rno = int(ln["row"])
                info = items_by_row.setdefault(
                    rno,
                    {
                        "has_reported": False,
                        "dropped_reps": [],
                        "all_match": True,
                        "has_any": False,
                    },
                )
                info["has_any"] = True
                if item_filter is not None and not item_filter(ln):
                    info["all_match"] = False
                amts = ln.get("amounts") or ()
                in_f = amts[c_idx] if c_idx < len(amts) else None
                if in_f is not None:
                    info["has_reported"] = True
                else:
                    reps = ln.get("replaced") or ()
                    rp = reps[c_idx] if c_idx < len(reps) else None
                    if isinstance(rp, Mapping):
                        info["dropped_reps"].append(rp)

        for rno, info in items_by_row.items():
            ur_key = f"{slug}:{rno}"
            row_all_items_match[ur_key] = bool(info["has_any"] and info["all_match"])
            if not info["has_reported"] and info["dropped_reps"]:
                if role == "plan" and _known_tov_accounts(rno):
                    tov_filled_unit_rows.add(ur_key)
                    continue
                dropped_unit_rows.add(ur_key)
                hdr_line = next(
                    (
                        ln
                        for tbl in det.get("tables") or ()
                        if tbl.get("statement") == "result"
                        for ln in tbl.get("lines") or ()
                        if ln.get("row") == rno and ln.get("item") is None
                    ),
                    None,
                )
                dropped_rows_map[ur_key] = {
                    "row": rno,
                    "label": normalize_printed_label(str(hdr_line.get("label") or ""))
                    if hdr_line
                    else "",
                    "plain_de": hdr_line.get("plain_de") if hdr_line else None,
                    "plain_en": hdr_line.get("plain_en") if hdr_line else None,
                }
                for rp in info["dropped_reps"]:
                    _rec_rep(rp)

    for slug in unit_slugs:
        det = details_by_slug.get(slug)
        if det is None:
            continue
        for tbl in det.get("tables") or ():
            if tbl.get("statement") != "result":
                continue
            c_idx = _find_col_index(tbl.get("columns") or (), fiscal_year, role)
            if c_idx == -1:
                continue
            for ln in tbl.get("lines") or ():
                if not _line_matches_filter(ln):
                    continue
                rno = int(ln["row"])
                ur_key = f"{slug}:{rno}"
                row_dropped = ur_key in dropped_unit_rows
                include_ov_hdr = (
                    ln.get("item") is None
                    and ur_key in tov_filled_unit_rows
                    and row_all_items_match.get(ur_key, False)
                )
                if ln.get("item") is not None and row_dropped:
                    continue
                if (
                    not row_dropped
                    and item_filter is not None
                    and not include_ov_hdr
                    and (
                        ln.get("item") is None
                        or ln.get("breakdown") is False
                        or not item_filter(ln)
                    )
                ):
                    continue
                reps = ln.get("replaced") or ()
                rep = reps[c_idx] if c_idx < len(reps) else None
                if not isinstance(rep, Mapping):
                    continue
                amts = ln.get("amounts") or ()
                in_f = amts[c_idx] if c_idx < len(amts) else None
                in_f_val = None if in_f is None else int(in_f)
                is_tov_rounded = False
                tov_prec = 1
                if in_f_val is None and ln.get("item") is not None and role == "plan":
                    hit = _known_tov_accounts(rno).get(str(ln["item"]).strip())
                    if hit is not None:
                        in_f_val, tov_prec = hit
                        is_tov_rounded = True
                orig_val = None if rep.get("amount_eur") is None else int(rep["amount_eur"])
                if in_f_val == orig_val:
                    continue
                if in_f_val is None and orig_val == 0:
                    continue
                if (
                    is_tov_rounded
                    and in_f_val is not None
                    and orig_val is not None
                    and abs(in_f_val - orig_val) <= tov_prec
                ):
                    continue
                dedup_key = (
                    slug,
                    rno,
                    ln.get("item") or "",
                    ln.get("label") or "",
                    orig_val,
                    in_f_val,
                )
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                _rec_rep(rep)
                ln_item = None if ln.get("item") is None else str(ln["item"]).strip()
                ln_lbl = str(ln.get("label") or "")
                disp_lbl, is_trunc = chart_format_for_account_line(
                    ln_item or "",
                    ln_lbl,
                    ln.get("display_label"),
                    ln.get("label_truncated"),
                    profile=profile,
                )
                changes_acc.append(
                    {
                        "item": ln_item,
                        "label": normalize_printed_label(ln_lbl),
                        "display_label": disp_lbl,
                        "label_truncated": is_trunc,
                        "is_interest_fallback_label": False,
                        "in_force_eur": in_f_val,
                        "original_eur": orig_val,
                        "derived": bool(rep.get("derived")),
                        "is_tax_overview_rounded": is_tov_rounded,
                    }
                )

    if (not changes_acc and not dropped_rows_map) or top_rep_acc is None:
        return None
    return {
        "kind": "account_lines",
        "supplement_number": int(top_rep_acc["supplement"]),
        "supplement_document_sha256": (
            str(top_rep_acc["supplement_document_sha256"])
            if top_rep_acc.get("supplement_document_sha256")
            else None
        ),
        "any_derived": any_derived_acc,
        "all_derived": all_derived_acc,
        "supplement_pages": supp_pages_acc,
        "original_pages": orig_pages_acc,
        "has_tax_overview_filled_rows": len(tov_filled_unit_rows) > 0,
        "dropped_rows": list(dropped_rows_map.values()),
        "changes": changes_acc,
    }


def _try_tax_overview_fallback(
    *,
    tax_overview: Mapping[str, Any] | None,
    unit_nodes: Sequence[Mapping[str, Any]],
    matched_unit_rows: Sequence[tuple[Mapping[str, Any], Mapping[str, Any], int]],
    fiscal_year: int,
    role: str,
    plan_year: int,
    dropped_original_accounts: Sequence[dict[str, Any]],
    dropped_supplement_number: int | None,
    existing_row_label: str | None,
    profile: StateProfile,
) -> _ExtractedUnitBlock | None:
    accepted = resolve_tax_overview_row_fallback(
        tax_overview=tax_overview,
        matched_unit_rows=matched_unit_rows,
        fiscal_year=fiscal_year,
        role=role,
        plan_year=plan_year,
    )
    if accepted is None:
        return None

    row_no = accepted.row_no
    first_unit = unit_nodes[0] if unit_nodes else None
    first_detail = matched_unit_rows[0][0]
    first_unit_meta = first_detail.get("unit") or {}
    first_slug = str(first_unit_meta.get("slug") or "")
    first_code_raw = first_unit_meta.get("code") or (first_unit.get("code") if first_unit else None)
    first_code = None if first_code_raw is None else str(first_code_raw)
    first_name = str(first_unit_meta.get("name") or (first_unit.get("label") if first_unit else ""))
    details_with_rows = [(d, r) for d, _, r in matched_unit_rows]
    tov_meta = accepted.meta
    sources = (
        (
            {
                "slug": first_slug,
                "code": first_code,
                "name": first_name,
                "pages": accepted.unit_pages,
            },
        )
        if first_slug
        else ()
    )

    if accepted.kind == "full":
        non_zero_accounts = [
            _make_account_dict(
                unit_slug=first_slug,
                unit_code=first_code,
                unit_name=first_name,
                row=row_no,
                item=str(line.get("account") or ""),
                label=_resolve_unit_account_label(
                    details_with_rows, line.get("account"), str(line.get("label_de") or "")
                ),
                amount_eur=int(obs["amount_eur"]),
                page=int(obs["page"]),
                profile=profile,
            )
            for line, obs in accepted.lines
        ]
        non_zero_accounts.sort(key=lambda a: (-int(a["amount_eur"]), str(a["label"]).casefold()))
        check = _compute_row_check(
            accounts_sum_eur=accepted.matched_sum,
            printed_row_eur=accepted.printed_row_sum,
            unreported_count=0,
            non_fallback_count=accepted.all_lines_count,
            tax_overview_source=tov_meta,
        )
        return _ExtractedUnitBlock(
            row=row_no,
            row_label=accepted.row_label or existing_row_label,
            accounts=tuple(non_zero_accounts),
            dropped_original_accounts=(),
            all_dropped_original_accounts=(),
            dropped_supplement_number=None,
            breakdown_source="tax_overview",
            check=check,
            sources=sources,
            tax_overview_source=tov_meta,
        )

    matched_codes = {str(a["item"]).strip() for a in tov_meta.get("known_accounts") or ()}
    partial_accounts = [
        _make_account_dict(
            unit_slug=first_slug,
            unit_code=first_code,
            unit_name=first_name,
            row=row_no,
            item=str(line.get("account") or ""),
            label=_resolve_unit_account_label(
                details_with_rows, line.get("account"), str(line.get("label_de") or "")
            ),
            amount_eur=int(obs["amount_eur"]),
            page=int(obs["page"]),
            profile=profile,
        )
        for line, obs in accepted.lines
    ]
    partial_accounts.sort(key=lambda a: (-int(a["amount_eur"]), str(a["label"]).casefold()))
    if accepted.remainder_amount > 0:
        partial_accounts.append(
            _make_account_dict(
                unit_slug=first_slug,
                unit_code=first_code,
                unit_name=first_name,
                row=row_no,
                item="",
                label=accepted.row_label or "",
                amount_eur=accepted.remainder_amount,
                page=accepted.unit_pages[0] if accepted.unit_pages else 0,
                is_row_fallback=True,
                profile=profile,
            )
        )
    all_dropped_sorted = sorted(
        dropped_original_accounts,
        key=lambda a: (-int(a["original_amount_eur"]), str(a["item"]).casefold()),
    )
    remaining_dropped = [
        a for a in all_dropped_sorted if str(a["item"]).strip() not in matched_codes
    ]
    partial_sum = sum(int(a["amount_eur"]) for a in partial_accounts) if partial_accounts else None
    check = _compute_row_check(
        accounts_sum_eur=partial_sum,
        printed_row_eur=accepted.printed_row_sum,
        unreported_count=0,
        non_fallback_count=sum(1 for a in partial_accounts if not a["is_row_fallback"]),
        tax_overview_source=tov_meta,
    )
    return _ExtractedUnitBlock(
        row=row_no,
        row_label=accepted.row_label or existing_row_label,
        accounts=tuple(partial_accounts),
        dropped_original_accounts=tuple(remaining_dropped),
        all_dropped_original_accounts=tuple(all_dropped_sorted),
        dropped_supplement_number=dropped_supplement_number,
        breakdown_source="tax_overview",
        check=check,
        sources=sources,
        tax_overview_source=tov_meta,
    )


def _extract_unit_block_accounts(
    *,
    units: Sequence[Mapping[str, Any]],
    details_by_slug: Mapping[str, Mapping[str, Any]],
    target_block: str,
    target_slug_en: str,
    fiscal_year: int,
    role: str,
    plan_year: int,
    tax_overview: Mapping[str, Any] | None = None,
    profile: StateProfile,
) -> _ExtractedUnitBlock:
    """Extract account lines matching ``(target_block, target_slug_en)`` per unit (L1-safe)."""
    accounts: list[dict[str, Any]] = []
    row_fallbacks: list[dict[str, Any]] = []
    dropped_original: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    printed_row_values: list[int] = []
    all_have_printed_row = True
    unreported_count = 0
    dropped_supp_num: int | None = None
    row_label: str | None = None
    representative_row: int | None = None
    matched_unit_rows: list[tuple[Mapping[str, Any], Mapping[str, Any], int]] = []

    for unit_node in units:
        unit_obj = unit_node.get("unit")
        if not isinstance(unit_obj, Mapping):
            continue
        slug = str(unit_obj.get("slug") or "")
        if not slug:
            continue
        detail = details_by_slug.get(slug)
        if detail is None:
            continue

        picked = _pick_unit_result_table_for_slug(detail, target_block, target_slug_en)
        if picked is None:
            continue
        table, unit_row = picked
        if representative_row is None:
            representative_row = unit_row
        matched_unit_rows.append((detail, table, unit_row))

        col_idx = _find_col_index(table.get("columns") or (), fiscal_year, role)
        if col_idx == -1:
            continue

        item_lines = [
            line
            for line in table.get("lines") or ()
            if line.get("row") == unit_row
            and line.get("item") is not None
            and line.get("breakdown") is not False
        ]
        if not item_lines:
            continue

        row_hdr = _find_unit_row_header(detail, table, unit_row, fiscal_year, role)
        row_hdr_line = row_hdr[0] if row_hdr is not None else None
        if row_hdr_line is not None and row_label is None:
            row_label = str(row_hdr_line.get("label") or "")

        unit_meta = detail.get("unit") or {}
        u_slug = str(unit_meta.get("slug") or slug)
        u_code_raw = unit_meta.get("code") or unit_node.get("code")
        u_code = None if u_code_raw is None else str(u_code_raw)
        u_name = str(unit_meta.get("name") or unit_node.get("label") or "")

        has_any_reported = any(
            col_idx < len(line.get("amounts") or ()) and (line["amounts"][col_idx] is not None)
            for line in item_lines
        )

        if not has_any_reported:
            dropped_lines = [
                line
                for line in item_lines
                if col_idx < len(line.get("replaced") or ())
                and (line["replaced"][col_idx] is not None)
            ]
            if not dropped_lines:
                unreported_count += len(item_lines)
                continue

            row_in_force: int | None = None
            row_rep: Mapping[str, Any] | None = None
            if row_hdr is not None:
                hdr_line, _, hdr_col_idx = row_hdr
                hdr_amounts = hdr_line.get("amounts") or ()
                if hdr_col_idx < len(hdr_amounts) and hdr_amounts[hdr_col_idx] is not None:
                    row_in_force = int(hdr_amounts[hdr_col_idx])
                hdr_replaced = hdr_line.get("replaced") or ()
                if hdr_col_idx < len(hdr_replaced):
                    row_rep = hdr_replaced[hdr_col_idx]
            row_original = (
                int(row_rep["amount_eur"])
                if isinstance(row_rep, Mapping) and row_rep.get("amount_eur") is not None
                else row_in_force
            )

            orig_non_zero: list[dict[str, Any]] = []
            row_supp_num = (
                int(row_rep["supplement"])
                if isinstance(row_rep, Mapping) and row_rep.get("supplement") is not None
                else None
            )
            for line in item_lines:
                rep_list = line.get("replaced") or ()
                rep = rep_list[col_idx] if col_idx < len(rep_list) else None
                if isinstance(rep, Mapping) and rep.get("supplement") is not None:
                    s_num = int(rep["supplement"])
                    if row_supp_num is None or s_num > row_supp_num:
                        row_supp_num = s_num
                orig_amt = (
                    int(rep["amount_eur"])
                    if isinstance(rep, Mapping) and rep.get("amount_eur") is not None
                    else None
                )
                if orig_amt is not None and orig_amt != 0:
                    rep_page = rep.get("page") if isinstance(rep, Mapping) else None
                    line_page = rep_page if rep_page is not None else line.get("page")
                    orig_non_zero.append(
                        _make_dropped_dict(
                            unit_slug=u_slug,
                            unit_code=u_code,
                            unit_name=u_name,
                            row=unit_row,
                            item=str(line.get("item") or ""),
                            label=str(line.get("label") or ""),
                            original_amount_eur=orig_amt,
                            page=int(line_page) if isinstance(line_page, int) else None,
                            profile=profile,
                        )
                    )

            orig_sum = sum(int(x["original_amount_eur"]) for x in orig_non_zero)
            covers_in_full = (
                bool(orig_non_zero)
                and row_original is not None
                and orig_sum == row_original
                and row_in_force is not None
            )
            if covers_in_full and row_hdr_line is not None and row_in_force is not None:
                if row_supp_num is not None and (
                    dropped_supp_num is None or row_supp_num > dropped_supp_num
                ):
                    dropped_supp_num = row_supp_num
                hdr_page_raw = row_hdr_line.get("page")
                hdr_page = int(hdr_page_raw) if isinstance(hdr_page_raw, int) else 0
                row_fallbacks.append(
                    _make_account_dict(
                        unit_slug=u_slug,
                        unit_code=u_code,
                        unit_name=u_name,
                        row=unit_row,
                        item="",
                        label=str(row_hdr_line.get("label") or ""),
                        amount_eur=row_in_force,
                        page=hdr_page,
                        is_row_fallback=True,
                        profile=profile,
                    )
                )
                dropped_original.extend(orig_non_zero)
                printed_row_values.append(row_in_force)
                src_entry: dict[str, Any] = {
                    "slug": u_slug,
                    "code": u_code,
                    "name": u_name,
                    "pages": [hdr_page] if hdr_page > 0 else [],
                }
                if hdr_page_raw is None:
                    src_entry["has_null_page"] = True
                sources.append(src_entry)
            continue

        unit_pages: set[int] = set()
        unit_has_reported = False
        unit_has_null_page = False
        for line in item_lines:
            amounts = line.get("amounts") or ()
            amt = amounts[col_idx] if col_idx < len(amounts) else None
            if amt is None:
                unreported_count += 1
                continue
            unit_has_reported = True
            page_raw = line.get("page")
            if page_raw is None:
                unit_has_null_page = True
                line_page = 0
            else:
                line_page = int(page_raw)
                if line_page > 0:
                    unit_pages.add(line_page)
            accounts.append(
                _make_account_dict(
                    unit_slug=u_slug,
                    unit_code=u_code,
                    unit_name=u_name,
                    row=unit_row,
                    item=str(line.get("item") or ""),
                    label=str(line.get("label") or ""),
                    amount_eur=int(amt),
                    page=line_page,
                    profile=profile,
                )
            )

        if unit_has_reported:
            unit_row_amt: int | None = None
            if row_hdr is not None:
                hdr_line, _, hdr_col_idx = row_hdr
                hdr_amounts = hdr_line.get("amounts") or ()
                if hdr_col_idx < len(hdr_amounts) and hdr_amounts[hdr_col_idx] is not None:
                    unit_row_amt = int(hdr_amounts[hdr_col_idx])
            if unit_row_amt is not None:
                printed_row_values.append(unit_row_amt)
            else:
                all_have_printed_row = False
            src_entry = {
                "slug": u_slug,
                "code": u_code,
                "name": u_name,
                "pages": sorted(unit_pages),
            }
            if unit_has_null_page:
                src_entry["has_null_page"] = True
            sources.append(src_entry)

    accounts.sort(key=lambda a: (-int(a["amount_eur"]), str(a["item"]).casefold()))
    if not accounts and tax_overview is not None:
        tov_result = _try_tax_overview_fallback(
            tax_overview=tax_overview,
            unit_nodes=units,
            matched_unit_rows=matched_unit_rows,
            fiscal_year=fiscal_year,
            role=role,
            plan_year=plan_year,
            dropped_original_accounts=dropped_original,
            dropped_supplement_number=dropped_supp_num,
            existing_row_label=row_label,
            profile=profile,
        )
        if tov_result is not None:
            return tov_result

    row_fallbacks.sort(key=lambda a: (-int(a["amount_eur"]), str(a["unit_slug"]).casefold()))
    dropped_original.sort(key=lambda a: (-int(a["original_amount_eur"]), str(a["item"]).casefold()))
    effective = [*accounts, *row_fallbacks]
    accounts_sum = sum(int(a["amount_eur"]) for a in effective) if effective else None
    printed_sum = sum(printed_row_values) if (printed_row_values and all_have_printed_row) else None
    breakdown_source = (
        "unit_accounts" if accounts else ("row_fallback" if row_fallbacks else "none")
    )
    check = _compute_row_check(
        accounts_sum_eur=accounts_sum,
        printed_row_eur=printed_sum,
        unreported_count=unreported_count,
        non_fallback_count=len(accounts),
        tax_overview_source=None,
        is_actual_column=(role == "actual"),
    )
    return _ExtractedUnitBlock(
        row=representative_row,
        row_label=row_label,
        accounts=tuple(effective),
        dropped_original_accounts=tuple(dropped_original),
        all_dropped_original_accounts=tuple(dropped_original),
        dropped_supplement_number=dropped_supp_num,
        breakdown_source=breakdown_source,
        check=check,
        sources=tuple(sources),
        tax_overview_source=None,
    )


def _extract_other_contributing_units(
    nodes: Sequence[Mapping[str, Any]],
    exclude_units: Sequence[Mapping[str, Any]],
    slug_en: str,
    fiscal_year: int,
    role: str,
) -> list[dict[str, Any]]:
    children_by_parent: dict[str, list[str]] = defaultdict(list)
    for node in nodes:
        parent = node.get("parent")
        if parent is not None:
            children_by_parent[str(parent)].append(str(node["id"]))
    exclude_ids = {str(u["id"]) for u in exclude_units}
    entries: list[dict[str, Any]] = []
    for node in nodes:
        if node.get("kind") != "unit" or not isinstance(node.get("unit"), Mapping):
            continue
        nid = str(node["id"])
        if nid in exclude_ids or children_by_parent.get(nid):
            continue
        amt = _get_node_kind_amount(node, slug_en, "ordinary_income", fiscal_year, role)
        if amt is None or amt == 0:
            continue
        unit = node["unit"]
        code_raw = unit.get("code") or node.get("code")
        entries.append(
            {
                "unit_slug": str(unit["slug"]),
                "unit_code": None if code_raw is None else str(code_raw),
                "unit_name": str(unit["name"]),
                "amount_eur": amt,
            }
        )
    entries.sort(key=lambda e: (-int(e["amount_eur"]), str(e["unit_name"]).casefold()))
    return entries


def _extract_whole_budget_interest(
    nodes: Sequence[Mapping[str, Any]],
    root: Mapping[str, Any],
    finance_units: Sequence[Mapping[str, Any]],
    fiscal_year: int,
    role: str,
) -> tuple[int, list[tuple[str, int]]] | None:
    root_interest = _get_node_interest_paid(root, fiscal_year, role)
    if root_interest is None or root_interest <= 0:
        return None
    children_by_parent: dict[str, list[str]] = defaultdict(list)
    for node in nodes:
        parent = node.get("parent")
        if parent is not None:
            children_by_parent[str(parent)].append(str(node["id"]))
    finance_ids = {str(u["id"]) for u in finance_units}
    other_units: list[tuple[str, int]] = []
    for node in nodes:
        if node.get("kind") != "unit":
            continue
        nid = str(node["id"])
        if nid in finance_ids or children_by_parent.get(nid):
            continue
        amt = _get_node_interest_paid(node, fiscal_year, role)
        if amt is not None and amt > 0:
            other_units.append((str(node.get("label") or ""), amt))
    other_units.sort(key=lambda pair: (-pair[1], pair[0].casefold()))
    return root_interest, other_units


def _to_levy_account(
    acc: Mapping[str, Any],
    year_taxes_eur: int | None,
    *,
    profile: StateProfile,
) -> dict[str, Any]:
    amt = int(acc["amount_eur"])
    share = amt / year_taxes_eur if (year_taxes_eur is not None and year_taxes_eur > 0) else None
    item = str(acc.get("item") or "")
    return {
        "unit_slug": str(acc.get("unit_slug") or ""),
        "unit_code": acc.get("unit_code"),
        "unit_name": str(acc.get("unit_name") or ""),
        "row": int(acc["row"]),
        "item": item,
        "label": str(acc["label"]),
        "display_label": acc["display_label"],
        "label_truncated": bool(acc["label_truncated"]),
        "cash_effect": acc["cash_effect"],
        "cash_effect_code": acc["cash_effect_code"],
        "chart_source": acc["chart_source"],
        "amount_eur": amt,
        "share_of_taxes": share,
        "is_district_levy": profile.is_district_levy_account(item),
        "page": int(acc["page"]),
        "is_other_units_summary": False,
    }


def _build_district_state_levies(
    *,
    gf_units: GeneralFinanceUnits,
    details_by_slug: Mapping[str, Mapping[str, Any]],
    nodes: Sequence[Mapping[str, Any]],
    root: Mapping[str, Any],
    fiscal_year: int,
    role: str,
    plan_year: int,
    year_taxes_eur: int | None,
    provisional_source_plan_year: int | None,
    tax_overview: Mapping[str, Any] | None,
    view_basis: str,
    stored_checks: Mapping[tuple[int, str, str, str], IncomeCheckRow],
    require_stored_checks: bool = False,
    profile: StateProfile,
) -> dict[str, Any] | None:
    if not gf_units.all_units:
        return None

    raw_transfers = _extract_unit_block_accounts(
        units=gf_units.all_units,
        details_by_slug=details_by_slug,
        target_block="ordinary_expenses",
        target_slug_en=KIND_SLUG_TRANSFER_EXPENSES,
        fiscal_year=fiscal_year,
        role=role,
        plan_year=plan_year,
        tax_overview=tax_overview,
        profile=profile,
    )
    transfer_accounts = [
        _to_levy_account(a, year_taxes_eur, profile=profile) for a in raw_transfers.accounts
    ]
    transfer_sources = list(raw_transfers.sources)
    transfer_row = raw_transfers.row
    transfer_row_label = raw_transfers.row_label
    transfer_check_computed = raw_transfers.check
    transfers_from_row_line_only = bool(raw_transfers.accounts) and all(
        a.get("is_row_fallback") for a in raw_transfers.accounts
    )

    if (
        not transfer_accounts
        and int(raw_transfers.check["unreported_count"]) == 0
        and gf_units.all_units
    ):
        row_only_transfers: list[dict[str, Any]] = []
        row_only_t_sources: list[dict[str, Any]] = []
        for unit_node in gf_units.all_units:
            unit_obj = unit_node.get("unit")
            if not isinstance(unit_obj, Mapping):
                continue
            slug = str(unit_obj.get("slug") or "")
            detail = details_by_slug.get(slug)
            if detail is None:
                continue
            picked = _pick_unit_result_table_for_slug(
                detail, "ordinary_expenses", KIND_SLUG_TRANSFER_EXPENSES
            )
            if picked is None:
                continue
            table, unit_row = picked
            col_idx = _find_col_index(table.get("columns") or (), fiscal_year, role)
            if col_idx == -1:
                continue
            row_line = next(
                (
                    ln
                    for ln in table.get("lines") or ()
                    if ln.get("row") == unit_row and ln.get("item") is None
                ),
                None,
            )
            if row_line is None:
                continue
            amounts = row_line.get("amounts") or ()
            if col_idx >= len(amounts) or amounts[col_idx] is None:
                continue
            amt = int(amounts[col_idx])
            if amt == 0:
                continue
            if transfer_row is None:
                transfer_row = unit_row
            if transfer_row_label is None:
                transfer_row_label = str(row_line.get("label") or "")
            unit_meta = detail.get("unit") or {}
            u_slug = str(unit_meta.get("slug") or slug)
            u_code_raw = unit_meta.get("code") or unit_node.get("code")
            u_code = None if u_code_raw is None else str(u_code_raw)
            u_name = str(unit_meta.get("name") or unit_node.get("label") or "")
            line_page_raw = row_line.get("page")
            line_page = int(line_page_raw) if isinstance(line_page_raw, int) else 0
            row_only_transfers.append(
                _to_levy_account(
                    _make_account_dict(
                        unit_slug=u_slug,
                        unit_code=u_code,
                        unit_name=u_name,
                        row=unit_row,
                        item="",
                        label=str(row_line.get("label") or ""),
                        amount_eur=amt,
                        page=line_page,
                        is_row_fallback=True,
                        profile=profile,
                    ),
                    year_taxes_eur,
                    profile=profile,
                )
            )
            row_only_t_sources.append(
                {
                    "slug": u_slug,
                    "code": u_code,
                    "name": u_name,
                    "pages": [line_page] if line_page > 0 else [],
                }
            )
        if row_only_transfers:
            transfer_accounts = row_only_transfers
            transfer_sources = row_only_t_sources
            t_sum = sum(int(a["amount_eur"]) for a in transfer_accounts)
            transfer_check_computed = _compute_row_check(
                accounts_sum_eur=None,
                printed_row_eur=t_sum,
                unreported_count=0,
                non_fallback_count=0,
                tax_overview_source=None,
            )
            transfers_from_row_line_only = True

    transfers_block: dict[str, Any] = {
        "row": transfer_row,
        "row_label": transfer_row_label,
        "block": "ordinary_expenses",
        "slug_en": KIND_SLUG_TRANSFER_EXPENSES,
        "accounts": transfer_accounts,
        "total_eur": None,
        "check": transfer_check_computed,
        "sources": transfer_sources,
        "from_row_line_only": transfers_from_row_line_only,
        "whole_budget_included": None,
        "tax_overview_source": raw_transfers.tax_overview_source,
        "dropped_original_accounts": list(
            raw_transfers.all_dropped_original_accounts or raw_transfers.dropped_original_accounts
        ),
    }

    raw_interest = _extract_unit_block_accounts(
        units=gf_units.finance_units,
        details_by_slug=details_by_slug,
        target_block="financial",
        target_slug_en=KIND_SLUG_INTEREST_PAID,
        fiscal_year=fiscal_year,
        role=role,
        plan_year=plan_year,
        tax_overview=None,
        profile=profile,
    )
    interest_accounts = [
        _to_levy_account(a, year_taxes_eur, profile=profile) for a in raw_interest.accounts
    ]
    interest_check = raw_interest.check
    interest_sources = list(raw_interest.sources)
    interest_row = raw_interest.row
    interest_row_label = raw_interest.row_label
    from_row_line_only = False

    # Fallback when 6.1.2 prints interest paid as a single row without sub-accounts.
    if (
        not interest_accounts
        and int(raw_interest.check["unreported_count"]) == 0
        and gf_units.finance_units
    ):
        row_only_entries: list[dict[str, Any]] = []
        row_only_sources: list[dict[str, Any]] = []
        for unit_node in gf_units.finance_units:
            unit_obj = unit_node.get("unit")
            if not isinstance(unit_obj, Mapping):
                continue
            slug = str(unit_obj.get("slug") or "")
            detail = details_by_slug.get(slug)
            if detail is None:
                continue
            picked = _pick_unit_result_table_for_slug(detail, "financial", KIND_SLUG_INTEREST_PAID)
            if picked is None:
                continue
            table, unit_row = picked
            col_idx = _find_col_index(table.get("columns") or (), fiscal_year, role)
            if col_idx == -1:
                continue
            row_line = next(
                (
                    ln
                    for ln in table.get("lines") or ()
                    if ln.get("row") == unit_row and ln.get("item") is None
                ),
                None,
            )
            if row_line is None:
                continue
            amounts = row_line.get("amounts") or ()
            if col_idx >= len(amounts) or amounts[col_idx] is None:
                continue
            amt = int(amounts[col_idx])
            if amt == 0:
                continue
            if interest_row is None:
                interest_row = unit_row
            if interest_row_label is None:
                interest_row_label = str(row_line.get("label") or "")
            unit_meta = detail.get("unit") or {}
            u_slug = str(unit_meta.get("slug") or slug)
            u_code_raw = unit_meta.get("code") or unit_node.get("code")
            u_code = None if u_code_raw is None else str(u_code_raw)
            u_name = str(unit_meta.get("name") or unit_node.get("label") or "")
            page_raw = row_line.get("page")
            row_page = int(page_raw) if isinstance(page_raw, int) else 0
            acc_dict = _make_account_dict(
                unit_slug=u_slug,
                unit_code=u_code,
                unit_name=u_name,
                row=unit_row,
                item="",
                label=str(row_line.get("label") or ""),
                amount_eur=amt,
                page=row_page,
                profile=profile,
            )
            row_only_entries.append(_to_levy_account(acc_dict, year_taxes_eur, profile=profile))
            src_e: dict[str, Any] = {
                "slug": u_slug,
                "code": u_code,
                "name": u_name,
                "pages": [row_page] if row_page > 0 else [],
            }
            if page_raw is None:
                src_e["has_null_page"] = True
            row_only_sources.append(src_e)
        if row_only_entries:
            row_only_entries.sort(key=lambda a: -int(a["amount_eur"]))
            row_only_sum = sum(int(a["amount_eur"]) for a in row_only_entries)
            interest_accounts = row_only_entries
            interest_sources = row_only_sources
            interest_check = {
                "status": "unverified",
                "accounts_sum_eur": None,
                "printed_row_eur": row_only_sum,
                "gap_eur": None,
                "unreported_count": 0,
            }
            from_row_line_only = True

    if (
        not transfer_accounts
        and not interest_accounts
        and not transfers_block["dropped_original_accounts"]
    ):
        return None

    interest_check = _apply_stored_check(
        interest_check,
        stored_checks,
        (fiscal_year, view_basis, "interest", KIND_SLUG_INTEREST_PAID),
        require_stored=require_stored_checks,
    )
    interest_total: int | None = (
        interest_check["printed_row_eur"]
        if from_row_line_only
        else interest_check["accounts_sum_eur"]
    )
    whole_budget_included: bool | None = None
    whole_interest = _extract_whole_budget_interest(
        nodes, root, gf_units.finance_units, fiscal_year, role
    )
    if interest_accounts and interest_total is not None and whole_interest is not None:
        whole_total, other_units = whole_interest
        diff = whole_total - interest_total
        if diff > 0:
            other_sum = sum(amt for _, amt in other_units)
            other_matches_diff = bool(other_units) and abs(other_sum - diff) <= max(
                1, len(other_units)
            )
            share_diff = (
                diff / year_taxes_eur
                if (year_taxes_eur is not None and year_taxes_eur > 0)
                else None
            )
            summary_entry: dict[str, Any] = {
                "unit_slug": _OTHER_UNITS_SENTINEL_SLUG,
                "unit_code": None,
                "unit_name": "",
                "row": interest_row or 0,
                "item": "",
                "label": "",
                "display_label": None,
                "label_truncated": False,
                "cash_effect": None,
                "cash_effect_code": None,
                "chart_source": None,
                "amount_eur": diff,
                "share_of_taxes": share_diff,
                "is_district_levy": False,
                "page": 0,
                "is_other_units_summary": True,
                "other_unit_count": len(other_units) if other_matches_diff else 0,
            }
            if other_matches_diff and len(other_units) == 1:
                summary_entry["other_unit_single_name"] = other_units[0][0]
            interest_accounts.append(summary_entry)
            interest_total = whole_total
            whole_budget_included = True
        elif diff == 0 and interest_total > 0:
            whole_budget_included = True
    elif interest_accounts:
        whole_budget_included = False

    interest_block: dict[str, Any] = {
        "row": interest_row,
        "row_label": interest_row_label,
        "block": "financial",
        "slug_en": KIND_SLUG_INTEREST_PAID,
        "accounts": interest_accounts,
        "total_eur": interest_total,
        "check": interest_check,
        "sources": interest_sources,
        "from_row_line_only": from_row_line_only,
        "whole_budget_included": whole_budget_included,
        "tax_overview_source": None,
        "dropped_original_accounts": list(
            raw_interest.all_dropped_original_accounts or raw_interest.dropped_original_accounts
        ),
    }

    transfer_check = _apply_stored_check(
        transfer_check_computed,
        stored_checks,
        (fiscal_year, view_basis, "transfers", KIND_SLUG_TRANSFER_EXPENSES),
        require_stored=require_stored_checks,
    )
    transfers_block["check"] = transfer_check
    transfers_block["total_eur"] = (
        transfer_check["printed_row_eur"]
        if (
            (raw_transfers.tax_overview_source is not None or transfers_from_row_line_only)
            and transfer_check["printed_row_eur"] is not None
        )
        else transfer_check["accounts_sum_eur"]
    )
    interest_block["check"] = interest_check

    district_levy = next((acc for acc in transfer_accounts if acc["is_district_levy"]), None)
    return {
        "year_taxes_eur": year_taxes_eur,
        "transfers": transfers_block,
        "interest": interest_block,
        "district_levy": district_levy,
        "provisional_source_plan_year": provisional_source_plan_year,
    }


def _sort_income_kinds(raw_kinds: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    positive = [k for k in raw_kinds if k["amount_eur"] is not None and int(k["amount_eur"]) > 0]
    negative = [k for k in raw_kinds if k["amount_eur"] is not None and int(k["amount_eur"]) < 0]
    zeros = [k for k in raw_kinds if k["amount_eur"] is not None and int(k["amount_eur"]) == 0]
    unreported = [k for k in raw_kinds if k["amount_eur"] is None]

    positive.sort(
        key=lambda k: (
            1 if k["slug_en"] == KIND_SLUG_OTHER_INCOME else 0,
            -int(k["amount_eur"]),
            int(k["row"]),
        )
    )
    negative.sort(key=lambda k: (int(k["amount_eur"]), int(k["row"])))
    zeros.sort(key=lambda k: int(k["row"]))
    unreported.sort(key=lambda k: int(k["row"]))
    return [*positive, *negative, *zeros, *unreported]


def _build_plan_income_view(
    *,
    fiscal_year: int,
    plan_year: int,
    role: str,
    view_basis: str,
    tax_overview: Mapping[str, Any] | None,
    stored_checks: Mapping[tuple[int, str, str, str], IncomeCheckRow],
    load_task_lens: Callable[[int], Mapping[str, Any] | None],
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
    require_stored_checks: bool = False,
    profile: StateProfile,
) -> dict[str, Any]:
    tree = load_task_lens(plan_year)
    if tree is None:
        return {
            "source_basis": "plan",
            "source_plan_year": plan_year,
            "column_role": role,
            "figure_kind": figure_kind_for_column("budget_plan", role),
            "is_accounts_only": False,
            "printed_total_eur": None,
            "total_reported_eur": None,
            "positive_kinds_sum_eur": None,
            "kinds": [],
            "drilldown_slugs_en": [],
            "general_finance_unit_slugs": [],
            "levies": None,
        }
    nodes = tree["nodes"]
    root = next(n for n in nodes if n["kind"] == "root")
    col_idx = _find_figure_index(root.get("figures") or (), fiscal_year, role)

    gf_units = find_general_finance_units(nodes, profile=profile)
    gf_slugs = [
        str(u["unit"]["slug"])
        for u in gf_units.all_units
        if isinstance(u.get("unit"), Mapping) and u["unit"].get("slug")
    ]
    details_by_slug: dict[str, Mapping[str, Any]] = {}
    for slug in gf_slugs:
        detail = load_unit(plan_year, slug)
        if detail is not None:
            details_by_slug[slug] = detail

    root_kinds = [
        k
        for k in (root.get("kinds") or ())
        if k.get("block") == "ordinary_income" and k.get("sign") == 1
    ]
    root_kinds.sort(key=lambda k: int(k["row"]))

    printed_total = (
        root["figures"][col_idx].get("income")
        if col_idx != -1 and col_idx < len(root.get("figures") or ())
        else None
    )

    built_kinds: list[dict[str, Any]] = []
    reported_amounts: list[int] = []
    for k in root_kinds:
        amounts = k.get("amounts") or ()
        amt = (
            int(amounts[col_idx])
            if col_idx != -1 and col_idx < len(amounts) and amounts[col_idx] is not None
            else None
        )
        if amt is not None:
            reported_amounts.append(amt)

        slug_en = str(k["slug_en"])
        extracted = _extract_unit_block_accounts(
            units=gf_units.all_units,
            details_by_slug=details_by_slug,
            target_block="ordinary_income",
            target_slug_en=slug_en,
            fiscal_year=fiscal_year,
            role=role,
            plan_year=plan_year,
            tax_overview=tax_overview,
            profile=profile,
        )
        other_units = _extract_other_contributing_units(
            nodes, gf_units.all_units, slug_en, fiscal_year, role
        )
        other_units_sum = sum(int(u["amount_eur"]) for u in other_units)
        check = _apply_stored_check(
            extracted.check,
            stored_checks,
            (fiscal_year, view_basis, "income_kind", slug_en),
            require_stored=require_stored_checks,
        )
        central_sum = (
            int(check["printed_row_eur"])
            if extracted.tax_overview_source is not None and check["printed_row_eur"] is not None
            else int(check["accounts_sum_eur"] or 0)
        )
        expected_allocated = central_sum + other_units_sum
        unallocated = (
            amt - expected_allocated if (amt is not None and amt > expected_allocated) else None
        )
        has_drilldown = amt is not None and amt > 0 and len(extracted.accounts) > 0

        kind_payload = _enrich_income_kind_aggregates(
            {
                "row": int(k["row"]),
                "label": str(k["label"]),
                "sign": int(k["sign"]),
                "block": str(k["block"]),
                "total": bool(k["total"]),
                "plain_de": str(k["plain_de"]),
                "plain_en": str(k["plain_en"]),
                "slug_de": str(k["slug_de"]),
                "slug_en": slug_en,
                "amount_eur": amt,
                "has_drilldown": has_drilldown,
                "breakdown_source": extracted.breakdown_source,
                "accounts": list(extracted.accounts),
                "other_units": other_units,
                "other_units_sum_eur": other_units_sum,
                "unallocated_amount_eur": unallocated,
                "dropped_original_accounts": list(extracted.dropped_original_accounts),
                "all_dropped_original_accounts": list(extracted.all_dropped_original_accounts),
                "dropped_supplement_number": extracted.dropped_supplement_number,
                "check": check,
                "sources": list(extracted.sources),
                "tax_overview_source": extracted.tax_overview_source,
            }
        )
        kind_parts_supp = (
            build_account_lines_supplement_notice(
                details_by_slug=details_by_slug,
                unit_slugs=gf_slugs,
                fiscal_year=fiscal_year,
                role=role,
                plan_year=plan_year,
                tax_overview=tax_overview,
                block_slug_filter=((str(k["block"]), slug_en),),
                profile=profile,
            )
            if gf_slugs
            else None
        )
        if kind_parts_supp is not None:
            kind_payload["parts_supplement"] = kind_parts_supp
        built_kinds.append(kind_payload)

    sorted_kinds = _sort_income_kinds(built_kinds)
    year_taxes = _get_node_kind_amount(root, KIND_SLUG_TAXES, "ordinary_income", fiscal_year, role)
    levies = _build_district_state_levies(
        gf_units=gf_units,
        details_by_slug=details_by_slug,
        nodes=nodes,
        root=root,
        fiscal_year=fiscal_year,
        role=role,
        plan_year=plan_year,
        year_taxes_eur=year_taxes,
        provisional_source_plan_year=None,
        tax_overview=tax_overview,
        view_basis=view_basis,
        stored_checks=stored_checks,
        require_stored_checks=require_stored_checks,
        profile=profile,
    )
    if levies is not None and gf_slugs:
        levies_parts_supp = build_account_lines_supplement_notice(
            details_by_slug=details_by_slug,
            unit_slugs=gf_slugs,
            fiscal_year=fiscal_year,
            role=role,
            plan_year=plan_year,
            tax_overview=tax_overview,
            block_slug_filter=(
                ("ordinary_expenses", KIND_SLUG_TRANSFER_EXPENSES),
                ("financial", KIND_SLUG_INTEREST_PAID),
            ),
            profile=profile,
        )
        if levies_parts_supp is not None:
            levies["parts_supplement"] = levies_parts_supp
    drilldown_slugs = [k["slug_en"] for k in sorted_kinds if k["has_drilldown"]]
    pos_kinds = [
        int(k["amount_eur"])
        for k in sorted_kinds
        if k["amount_eur"] is not None and int(k["amount_eur"]) > 0
    ]
    return {
        "source_basis": "plan",
        "source_plan_year": plan_year,
        "column_role": role,
        "figure_kind": figure_kind_for_column("budget_plan", role),
        "is_accounts_only": False,
        "printed_total_eur": None if printed_total is None else int(printed_total),
        "total_reported_eur": sum(reported_amounts) if reported_amounts else None,
        "positive_kinds_sum_eur": sum(pos_kinds) if pos_kinds else None,
        "kinds": sorted_kinds,
        "drilldown_slugs_en": drilldown_slugs,
        "general_finance_unit_slugs": gf_slugs,
        "levies": levies,
    }


def _build_accounts_income_view(
    *,
    fiscal_year: int,
    accounts_payload: Mapping[str, Any],
    accounts_summary: Mapping[str, Any] | None,
    plan_actual_year: int | None,
    tax_overview: Mapping[str, Any] | None,
    stored_checks: Mapping[tuple[int, str, str, str], IncomeCheckRow],
    load_task_lens: Callable[[int], Mapping[str, Any] | None],
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
    require_stored_checks: bool = False,
    profile: StateProfile,
) -> dict[str, Any]:
    columns = accounts_payload.get("columns") or ()
    actual_idx = _find_col_index(columns, fiscal_year, "actual")
    updated_plan_idx = _find_col_index(columns, fiscal_year, "updated_plan")
    is_accounts_only = plan_actual_year is None

    # Optional plan-actual companion when a later plan also prints an actual column.
    plan_nodes: Sequence[Mapping[str, Any]] = ()
    plan_root: Mapping[str, Any] | None = None
    gf_units = GeneralFinanceUnits((), (), ())
    gf_slugs: list[str] = []
    details_by_slug: dict[str, Mapping[str, Any]] = {}
    if plan_actual_year is not None:
        tree = load_task_lens(plan_actual_year)
        if tree is not None:
            plan_nodes = tree["nodes"]
            plan_root = next(n for n in plan_nodes if n["kind"] == "root")
            gf_units = find_general_finance_units(plan_nodes, profile=profile)
            gf_slugs = [
                str(u["unit"]["slug"])
                for u in gf_units.all_units
                if isinstance(u.get("unit"), Mapping) and u["unit"].get("slug")
            ]
            for slug in gf_slugs:
                detail = load_unit(plan_actual_year, slug)
                if detail is not None:
                    details_by_slug[slug] = detail

    acc_kinds = [
        k
        for k in (accounts_payload.get("result") or ())
        if k.get("block") == "ordinary_income" and k.get("sign") == 1
    ]
    acc_kinds.sort(key=lambda k: int(k["row"]))

    totals_obj = accounts_summary.get("totals") if isinstance(accounts_summary, Mapping) else None
    printed_total = totals_obj.get("income") if isinstance(totals_obj, Mapping) else None

    built_kinds: list[dict[str, Any]] = []
    reported_amounts: list[int] = []
    for k in acc_kinds:
        amounts = k.get("amounts") or ()
        amt = (
            int(amounts[actual_idx])
            if actual_idx != -1 and actual_idx < len(amounts) and amounts[actual_idx] is not None
            else None
        )
        if amt is not None:
            reported_amounts.append(amt)

        slug_en = str(k["slug_en"])
        acc_items_raw = k.get("items") or ()
        plan_row_amt = (
            _get_node_kind_amount(plan_root, slug_en, "ordinary_income", fiscal_year, "actual")
            if plan_root is not None
            else None
        )

        if acc_items_raw:
            acc_accounts: list[dict[str, Any]] = []
            unreported = 0
            for it in acc_items_raw:
                it_amts = it.get("amounts") or ()
                it_actual = (
                    int(it_amts[actual_idx])
                    if actual_idx != -1
                    and actual_idx < len(it_amts)
                    and it_amts[actual_idx] is not None
                    else None
                )
                it_plan = (
                    int(it_amts[updated_plan_idx])
                    if updated_plan_idx != -1
                    and updated_plan_idx < len(it_amts)
                    and it_amts[updated_plan_idx] is not None
                    else None
                )
                if it_actual is None:
                    unreported += 1
                    continue
                it_diff = (it_actual - it_plan) if it_plan is not None else None
                acc_accounts.append(
                    _make_account_dict(
                        unit_slug=None,
                        unit_code=None,
                        unit_name=None,
                        row=int(k["row"]),
                        item=str(it["item"]),
                        label=str(it["label"]),
                        amount_eur=it_actual,
                        page=int(it["page"]),
                        updated_plan_eur=it_plan,
                        diff_eur=it_diff,
                        profile=profile,
                    )
                )
            acc_accounts.sort(
                key=lambda a: (
                    -int(a["amount_eur"]),
                    -(
                        int(a["updated_plan_eur"])
                        if a.get("updated_plan_eur") is not None
                        else -(10**18)
                    ),
                    str(a["item"]).casefold(),
                )
            )
            acc_sum = sum(int(a["amount_eur"]) for a in acc_accounts) if acc_accounts else None
            updated_plan_row_eur = (
                int(amounts[updated_plan_idx])
                if updated_plan_idx != -1
                and updated_plan_idx < len(amounts)
                and amounts[updated_plan_idx] is not None
                else None
            )
            plan_item_vals = [
                int(a["updated_plan_eur"])
                for a in acc_accounts
                if a.get("updated_plan_eur") is not None
            ]
            updated_plan_accounts_sum_eur = sum(plan_item_vals) if plan_item_vals else None
            check = _apply_stored_check(
                _compute_row_check(
                    accounts_sum_eur=acc_sum,
                    printed_row_eur=amt,
                    unreported_count=unreported,
                    non_fallback_count=len(acc_accounts),
                    tax_overview_source=None,
                    is_actual_column=True,
                ),
                stored_checks,
                (fiscal_year, "default", "income_kind", slug_en),
                require_stored=require_stored_checks,
            )
            has_nonzero_item = any(int(a["amount_eur"]) != 0 for a in acc_accounts)
            has_drilldown = bool(acc_accounts) and (
                (amt is not None and amt != 0) or has_nonzero_item
            )
            entry: dict[str, Any] = {
                "row": int(k["row"]),
                "label": str(k["label"]),
                "sign": int(k["sign"]),
                "block": str(k["block"]),
                "total": bool(k["total"]),
                "plain_de": str(k["plain_de"]),
                "plain_en": str(k["plain_en"]),
                "slug_de": str(k["slug_de"]),
                "slug_en": slug_en,
                "amount_eur": amt,
                "has_drilldown": has_drilldown,
                "breakdown_source": "accounts",
                "accounts": acc_accounts,
                "other_units": [],
                "other_units_sum_eur": 0,
                "unallocated_amount_eur": None,
                "dropped_original_accounts": [],
                "all_dropped_original_accounts": [],
                "dropped_supplement_number": None,
                "check": check,
                "sources": [],
                "tax_overview_source": None,
                "updated_plan_row_eur": updated_plan_row_eur,
                "updated_plan_accounts_sum_eur": updated_plan_accounts_sum_eur,
            }
            if plan_row_amt is not None:
                entry["plan_amount_eur"] = plan_row_amt
            built_kinds.append(_enrich_income_kind_aggregates(entry))
            continue

        if plan_actual_year is not None and plan_root is not None:
            extracted = _extract_unit_block_accounts(
                units=gf_units.all_units,
                details_by_slug=details_by_slug,
                target_block="ordinary_income",
                target_slug_en=slug_en,
                fiscal_year=fiscal_year,
                role="actual",
                plan_year=plan_actual_year,
                tax_overview=tax_overview,
                profile=profile,
            )
            other_units = _extract_other_contributing_units(
                plan_nodes, gf_units.all_units, slug_en, fiscal_year, "actual"
            )
            other_units_sum = sum(int(u["amount_eur"]) for u in other_units)
            check = _apply_stored_check(
                extracted.check,
                stored_checks,
                (fiscal_year, "default", "income_kind", slug_en),
                require_stored=require_stored_checks,
            )
            base_whole = plan_row_amt if plan_row_amt is not None else amt
            central_sum = int(check["accounts_sum_eur"] or 0)
            expected_allocated = central_sum + other_units_sum
            unallocated = (
                base_whole - expected_allocated
                if (base_whole is not None and base_whole > expected_allocated)
                else None
            )
            has_drilldown = amt is not None and amt > 0 and len(extracted.accounts) > 0
            entry = {
                "row": int(k["row"]),
                "label": str(k["label"]),
                "sign": int(k["sign"]),
                "block": str(k["block"]),
                "total": bool(k["total"]),
                "plain_de": str(k["plain_de"]),
                "plain_en": str(k["plain_en"]),
                "slug_de": str(k["slug_de"]),
                "slug_en": slug_en,
                "amount_eur": amt,
                "has_drilldown": has_drilldown,
                "breakdown_source": extracted.breakdown_source,
                "accounts": list(extracted.accounts),
                "other_units": other_units,
                "other_units_sum_eur": other_units_sum,
                "unallocated_amount_eur": unallocated,
                "dropped_original_accounts": list(extracted.dropped_original_accounts),
                "all_dropped_original_accounts": list(extracted.all_dropped_original_accounts),
                "dropped_supplement_number": extracted.dropped_supplement_number,
                "check": check,
                "sources": list(extracted.sources),
                "tax_overview_source": extracted.tax_overview_source,
            }
            if plan_row_amt is not None:
                entry["plan_amount_eur"] = plan_row_amt
            built_kinds.append(_enrich_income_kind_aggregates(entry))
            continue

        empty_check = _apply_stored_check(
            {
                "status": "unverified",
                "accounts_sum_eur": None,
                "printed_row_eur": amt,
                "gap_eur": None,
                "unreported_count": 0,
            },
            stored_checks,
            (fiscal_year, "default", "income_kind", slug_en),
            require_stored=require_stored_checks,
        )
        built_kinds.append(
            _enrich_income_kind_aggregates(
                {
                    "row": int(k["row"]),
                    "label": str(k["label"]),
                    "sign": int(k["sign"]),
                    "block": str(k["block"]),
                    "total": bool(k["total"]),
                    "plain_de": str(k["plain_de"]),
                    "plain_en": str(k["plain_en"]),
                    "slug_de": str(k["slug_de"]),
                    "slug_en": slug_en,
                    "amount_eur": amt,
                    "has_drilldown": False,
                    "breakdown_source": "none",
                    "accounts": [],
                    "other_units": [],
                    "other_units_sum_eur": 0,
                    "unallocated_amount_eur": None,
                    "dropped_original_accounts": [],
                    "all_dropped_original_accounts": [],
                    "dropped_supplement_number": None,
                    "check": empty_check,
                    "sources": [],
                    "tax_overview_source": None,
                }
            )
        )

    sorted_kinds = _sort_income_kinds(built_kinds)
    levies: dict[str, Any] | None = None
    if plan_actual_year is not None and plan_root is not None:
        year_taxes = _get_node_kind_amount(
            plan_root, KIND_SLUG_TAXES, "ordinary_income", fiscal_year, "actual"
        )
        if year_taxes is None:
            tax_entry = next((k for k in sorted_kinds if k["slug_en"] == KIND_SLUG_TAXES), None)
            year_taxes = tax_entry["amount_eur"] if tax_entry is not None else None
        levies = _build_district_state_levies(
            gf_units=gf_units,
            details_by_slug=details_by_slug,
            nodes=plan_nodes,
            root=plan_root,
            fiscal_year=fiscal_year,
            role="actual",
            plan_year=plan_actual_year,
            year_taxes_eur=year_taxes,
            provisional_source_plan_year=plan_actual_year,
            tax_overview=tax_overview,
            view_basis="default",
            stored_checks=stored_checks,
            require_stored_checks=require_stored_checks,
            profile=profile,
        )

    drilldown_slugs = [k["slug_en"] for k in sorted_kinds if k["has_drilldown"]]
    pos_kinds = [
        int(k["amount_eur"])
        for k in sorted_kinds
        if k["amount_eur"] is not None and int(k["amount_eur"]) > 0
    ]
    return {
        "source_basis": "accounts",
        "source_plan_year": plan_actual_year,
        "column_role": "actual",
        "figure_kind": "annual_accounts",
        "is_accounts_only": is_accounts_only,
        "printed_total_eur": None if printed_total is None else int(printed_total),
        "total_reported_eur": sum(reported_amounts) if reported_amounts else None,
        "positive_kinds_sum_eur": sum(pos_kinds) if pos_kinds else None,
        "kinds": sorted_kinds,
        "drilldown_slugs_en": drilldown_slugs,
        "general_finance_unit_slugs": gf_slugs,
        "levies": levies,
    }


def available_income_years(data: PublishedRelease, ars: str) -> tuple[int, ...]:
    """Return all fiscal years for which ``getIncome`` is defined, ascending."""
    from haushalt.answers import get_budget

    budget = get_budget(data, ars)
    years = {int(fy["fiscal_year"]) for fy in budget.get("years") or ()}
    for doc in data.documents:
        if doc.kind == "annual_accounts":
            years.add(doc.plan_year)
    return tuple(sorted(years))


def build_income_answer_from_loaders(
    *,
    release: Mapping[str, Any],
    area: Mapping[str, Any],
    fiscal_year: int,
    fy_entry: Mapping[str, Any] | None,
    accounts_payload: Mapping[str, Any] | None,
    tax_overview: Mapping[str, Any] | None,
    stored_checks: Mapping[tuple[int, str, str, str], IncomeCheckRow],
    load_task_lens: Callable[[int], Mapping[str, Any] | None],
    load_unit: Callable[[int, str], Mapping[str, Any] | None],
    require_stored_checks: bool = False,
    original_plan_spec: tuple[int, str] | None = None,
    load_original_task_lens: Callable[[int], Mapping[str, Any] | None] | None = None,
    load_original_unit: Callable[[int, str], Mapping[str, Any] | None] | None = None,
    profile: StateProfile,
) -> dict[str, Any]:
    """Assemble an ``Income`` payload from generic JSON loaders (DB snapshot or frozen dir)."""
    acc_summary = fy_entry.get("accounts") if fy_entry is not None else None
    has_acc_result = accounts_payload is not None and (
        fy_entry is None
        or (
            isinstance(acc_summary, Mapping)
            and isinstance(acc_summary.get("totals"), Mapping)
            and any(
                acc_summary["totals"].get(k) is not None for k in ("income", "expenses", "result")
            )
        )
    )

    plan_actual_view: dict[str, Any] | None = None
    if has_acc_result:
        assert accounts_payload is not None
        best_obj = fy_entry.get("best") if fy_entry is not None else None
        plan_actual_year = (
            int(best_obj["plan_year"])
            if isinstance(best_obj, Mapping) and best_obj.get("role") == "actual"
            else None
        )
        default_view = _build_accounts_income_view(
            fiscal_year=fiscal_year,
            accounts_payload=accounts_payload,
            accounts_summary=acc_summary,
            plan_actual_year=plan_actual_year,
            tax_overview=tax_overview,
            stored_checks=stored_checks,
            load_task_lens=load_task_lens,
            load_unit=load_unit,
            require_stored_checks=require_stored_checks,
            profile=profile,
        )
        if plan_actual_year is not None:
            plan_actual_view = _build_plan_income_view(
                fiscal_year=fiscal_year,
                plan_year=plan_actual_year,
                role="actual",
                view_basis="plan_actual",
                tax_overview=tax_overview,
                stored_checks=stored_checks,
                load_task_lens=load_task_lens,
                load_unit=load_unit,
                require_stored_checks=require_stored_checks,
                profile=profile,
            )
    else:
        assert fy_entry is not None
        best_obj = fy_entry["best"]
        default_view = _build_plan_income_view(
            fiscal_year=fiscal_year,
            plan_year=int(best_obj["plan_year"]),
            role=str(best_obj["role"]),
            view_basis="default",
            tax_overview=tax_overview,
            stored_checks=stored_checks,
            load_task_lens=load_task_lens,
            load_unit=load_unit,
            require_stored_checks=require_stored_checks,
            profile=profile,
        )

    planned_view: dict[str, Any] | None = None
    planned_obj = fy_entry.get("planned") if fy_entry is not None else None
    if isinstance(planned_obj, Mapping):
        p_year = int(planned_obj["plan_year"])
        p_role = str(planned_obj["role"])
        same_as_default = (
            default_view["source_basis"] == "plan"
            and default_view["source_plan_year"] == p_year
            and default_view["column_role"] == p_role
        )
        if not same_as_default:
            planned_view = _build_plan_income_view(
                fiscal_year=fiscal_year,
                plan_year=p_year,
                role=p_role,
                view_basis="planned",
                tax_overview=tax_overview,
                stored_checks=stored_checks,
                load_task_lens=load_task_lens,
                load_unit=load_unit,
                require_stored_checks=require_stored_checks,
                profile=profile,
            )

    original_plan_view: dict[str, Any] | None = None
    if (
        original_plan_spec is not None
        and load_original_task_lens is not None
        and load_original_unit is not None
    ):
        orig_py, orig_role = original_plan_spec
        original_plan_view = _build_plan_income_view(
            fiscal_year=fiscal_year,
            plan_year=orig_py,
            role=orig_role,
            view_basis="original_plan",
            tax_overview=None,
            stored_checks=stored_checks,
            load_task_lens=load_original_task_lens,
            load_unit=load_original_unit,
            require_stored_checks=require_stored_checks,
            profile=profile,
        )

    return {
        "release": dict(release),
        "area": dict(area),
        "fiscal_year": fiscal_year,
        "default": default_view,
        "planned": planned_view,
        "plan_actual": plan_actual_view,
        "original_plan": original_plan_view,
    }


def build_income_answer(
    data: PublishedRelease,
    ars: str,
    fiscal_year: int,
    *,
    product_areas: Mapping[str, str] | None = None,
    use_stored_checks: bool = True,
    require_stored_checks: bool = False,
    prebuilt_budget: Mapping[str, Any] | None = None,
    prebuilt_task_trees: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_accounts: Mapping[int, Mapping[str, Any]] | None = None,
    prebuilt_tax_overview: Mapping[str, Any] | None = None,
    prebuilt_units: Mapping[tuple[int, str], Mapping[str, Any]] | None = None,
    prebuilt_orig_task_trees: Mapping[int, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the ``Income`` payload for ``GET /v1/budget/{ars}/income/{fiscal_year}``."""
    from haushalt.answers import (
        _area_dict,
        _original_release_view,
        _release_dict,
        get_accounts,
        get_budget,
        get_lens,
        get_plan,
        get_tax_overview,
        get_unit,
    )
    from malenter.freeze import ProblemError

    budget = prebuilt_budget if prebuilt_budget is not None else get_budget(data, ars)
    fy_by_year = {int(fy["fiscal_year"]): fy for fy in budget.get("years") or ()}
    acc_years = {doc.plan_year for doc in data.documents if doc.kind == "annual_accounts"}
    all_years = sorted(set(fy_by_year) | acc_years)
    if fiscal_year not in all_years:
        raise ProblemError(
            code="unknown_income_year",
            title="Unknown income fiscal year",
            detail=f"Fiscal year {fiscal_year} is not present in this release.",
            allowed=tuple(str(y) for y in all_years),
            status=404,
        )

    tax_overview = (
        prebuilt_tax_overview
        if prebuilt_tax_overview is not None
        else (get_tax_overview(data, ars) if data.tax_overview else None)
    )
    stored_checks: dict[tuple[int, str, str, str], IncomeCheckRow] = {}
    if use_stored_checks:
        for row in data.income_checks:
            if row.ars == ars and row.fiscal_year == fiscal_year:
                stored_checks[(row.fiscal_year, row.view_basis, row.section, row.slug_en)] = row

    def _load_task_lens(py: int) -> Mapping[str, Any] | None:
        if prebuilt_task_trees is not None:
            return prebuilt_task_trees.get(py)
        plan = get_plan(data, ars, py)
        if "task" not in plan.get("lenses", ()):
            return None
        return get_lens(data, ars, py, "task", product_areas=product_areas)

    def _load_unit(py: int, slug: str) -> Mapping[str, Any] | None:
        if prebuilt_units is not None and (py, slug) in prebuilt_units:
            return prebuilt_units[(py, slug)]
        return get_unit(data, ars, py, slug, product_areas=product_areas)

    fy_entry = fy_by_year.get(fiscal_year)
    supp_plan_years = {doc.plan_year for doc in data.documents if doc.supplement is not None}
    original_plan_spec: tuple[int, str] | None = None
    orig_release_cache: dict[int, PublishedRelease] = {}
    if fy_entry is not None and supp_plan_years:
        acc_summary = fy_entry.get("accounts")
        has_acc = fiscal_year in acc_years and (
            isinstance(acc_summary, Mapping)
            and isinstance(acc_summary.get("totals"), Mapping)
            and any(
                acc_summary["totals"].get(k) is not None for k in ("income", "expenses", "result")
            )
        )
        candidate = fy_entry.get("planned") if has_acc else fy_entry.get("best")
        if isinstance(candidate, Mapping):
            cand_py = int(candidate["plan_year"])
            if cand_py in supp_plan_years:
                original_plan_spec = (cand_py, str(candidate["role"]))

    def _orig_data(py: int) -> PublishedRelease:
        if py not in orig_release_cache:
            orig_release_cache[py] = _original_release_view(data, py, restore_dropped_items=True)
        return orig_release_cache[py]

    def _load_original_task_lens(py: int) -> Mapping[str, Any] | None:
        if prebuilt_orig_task_trees is not None and py in prebuilt_orig_task_trees:
            return prebuilt_orig_task_trees[py]
        orig_data = _orig_data(py)
        plan = get_plan(orig_data, ars, py)
        if "task" not in plan.get("lenses", ()):
            return None
        return get_lens(orig_data, ars, py, "task", product_areas=product_areas)

    def _load_original_unit(py: int, slug: str) -> Mapping[str, Any] | None:
        return get_unit(_orig_data(py), ars, py, slug, product_areas=product_areas)

    accounts_payload = (
        prebuilt_accounts.get(fiscal_year)
        if prebuilt_accounts is not None
        else (get_accounts(data, ars, fiscal_year) if fiscal_year in acc_years else None)
    )
    return build_income_answer_from_loaders(
        release=_release_dict(data.release),
        area=_area_dict(data.release),
        fiscal_year=fiscal_year,
        fy_entry=fy_entry,
        accounts_payload=accounts_payload,
        tax_overview=tax_overview,
        stored_checks=stored_checks,
        load_task_lens=_load_task_lens,
        load_unit=_load_unit,
        require_stored_checks=require_stored_checks and use_stored_checks,
        original_plan_spec=original_plan_spec,
        load_original_task_lens=_load_original_task_lens if original_plan_spec else None,
        load_original_unit=_load_original_unit if original_plan_spec else None,
        profile=data.profile,
    )


def compute_income_checks(
    data: PublishedRelease,
    *,
    product_areas: Mapping[str, str] | None = None,
) -> tuple[IncomeCheckRow, ...]:
    """Compute every ``published.haushalt_income_check`` row for ``data`` during release."""
    from haushalt.answers import IncomeCheckRow

    ars = data.release.ars
    rows: list[IncomeCheckRow] = []

    def _collect_view(fiscal_year: int, view_basis: str, view: Mapping[str, Any]) -> None:
        for kind in view.get("kinds") or ():
            chk = kind["check"]
            rows.append(
                IncomeCheckRow(
                    ars=ars,
                    fiscal_year=fiscal_year,
                    view_basis=view_basis,
                    section="income_kind",
                    slug_en=str(kind["slug_en"]),
                    status=str(chk["status"]),
                    accounts_sum_eur=chk["accounts_sum_eur"],
                    printed_row_eur=chk["printed_row_eur"],
                    gap_eur=chk["gap_eur"],
                    unreported_count=int(chk["unreported_count"]),
                )
            )
        levies = view.get("levies")
        if isinstance(levies, Mapping):
            for section in ("transfers", "interest"):
                blk = levies.get(section)
                if not isinstance(blk, Mapping):
                    continue
                chk = blk["check"]
                rows.append(
                    IncomeCheckRow(
                        ars=ars,
                        fiscal_year=fiscal_year,
                        view_basis=view_basis,
                        section=section,
                        slug_en=str(blk["slug_en"]),
                        status=str(chk["status"]),
                        accounts_sum_eur=chk["accounts_sum_eur"],
                        printed_row_eur=chk["printed_row_eur"],
                        gap_eur=chk["gap_eur"],
                        unreported_count=int(chk["unreported_count"]),
                    )
                )

    for fy in available_income_years(data, ars):
        answer = build_income_answer(
            data,
            ars,
            fy,
            product_areas=product_areas,
            use_stored_checks=False,
        )
        _collect_view(fy, "default", answer["default"])
        if answer["planned"] is not None:
            _collect_view(fy, "planned", answer["planned"])
        if answer.get("plan_actual") is not None:
            _collect_view(fy, "plan_actual", answer["plan_actual"])
        if answer.get("original_plan") is not None:
            _collect_view(fy, "original_plan", answer["original_plan"])

    rows.sort(key=lambda r: (r.fiscal_year, r.view_basis, r.section, r.slug_en))
    return tuple(rows)
