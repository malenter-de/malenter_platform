"""Unit tests for node financial figures, financial kinds, and contract validation."""

from __future__ import annotations

import copy
import hashlib
import json
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.answers import (
    AmountRow,
    DocumentRow,
    PublishedRelease,
    ReleaseRow,
    UnitRow,
    column_role,
    get_budget,
    get_lens,
    get_plan,
    get_unit,
    list_budgets,
    list_documents,
)
from haushalt.freeze import (
    ContractValidationError,
    build_frozen_answers,
    freeze_release,
    load_contract_validator,
)
from haushalt.kinds import KindSpec, attach_kinds, form_kinds, sum_kinds, unit_kinds
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.forms import RULES, Rule

pytestmark = pytest.mark.unit


def _without_held_back_tables(value: Any) -> Any:
    """The answer as it was before later additive keys."""
    if isinstance(value, dict):
        is_kind = "feeds" in value and "row" in value
        return {
            k: _without_held_back_tables(v)
            for k, v in value.items()
            if k
            not in (
                "held_back_tables",
                "corrections",
                "accounts",
                "is_whole_budget",
                "moved_to",
                "building_for",
                "block",
                "plain_de",
                "plain_en",
                "slug_de",
                "slug_en",
                "display_label",
                "label_truncated",
                "cash_effect",
                "cash_effect_code",
                "chart_source",
                "figure_kind",
                "parts_figure_kind",
                "unit_agreement_check",
                "item_kind",
                "account",
                "product",
                "source_line",
            )
            and not (is_kind and k == "total")
        }
    if isinstance(value, list):
        return [_without_held_back_tables(v) for v in value]
    return value


def _encode(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


# Exact SHA-256 digests of every frozen file produced from ``sample_release``
# before ``Node.financial`` and ``Node.financial_kinds`` were added
# (Requirement 3 byte-for-byte baseline).
_BASELINE_FROZEN_SHA256: dict[str, str] = {
    "v1/budget.json": "a278915a62f4a7897015e08b149f3ea5696b3a09e7aead242942898c1bcffafd",
    "v1/budget/999990000000.json": (
        "e761bc298b895c8a6d25b78899d08c2df6322ab3db867ba996510b8388b7f6af"
    ),
    "v1/budget/999990000000/documents.json": (
        "d9e34599d72d9e6253ed5dfe5ff750c5b49488a2efa37ff308e001b09dbebe46"
    ),
    "v1/budget/999990000000/plans/2025.json": (
        "8118e808fcc59481eaa3a660eb827bb4e01a2d5bfce4aac8b3a0d66bd96b9b4a"
    ),
    "v1/budget/999990000000/plans/2025/lenses/department.json": (
        "d210b67e66baff123c0938776bada17005ab3d25416b32263ca84b9cbcdfe70c"
    ),
    "v1/budget/999990000000/plans/2025/lenses/task.json": (
        "18b91e2a6d3c929828b2391199788de3d453ab60a4327ae77b66d77d3d27e835"
    ),
    "v1/budget/999990000000/plans/2025/units/produktbudget-11110.json": (
        "c95a342d2bb0b04da67228b2feb7afec6bf827a1330bf4039a82a69c0a745a65"
    ),
    "v1/budget/999990000000/plans/2026.json": (
        "bc9575e0f4ed2456a21ce35bf928c9987310a187244072390e1b5cabbfd86b0b"
    ),
    "v1/budget/999990000000/plans/2026/lenses/department.json": (
        "3602a0bf134dcdf57fc7c94975b59d8d975f4a668fcfb8dadf3783c1627bfdfe"
    ),
    "v1/budget/999990000000/plans/2026/lenses/task.json": (
        "88722496fb0601f013d2827dec5ec0a2de3f2a23fbcd9156d522bfc85214fe09"
    ),
    "v1/budget/999990000000/plans/2026/units/budgetgruppe-100.json": (
        "c74733e92572210310c31fdb9dce19b5b931d9c61d966a4223ddedea84e2304c"
    ),
    "v1/budget/999990000000/plans/2026/units/budgetgruppe-500.json": (
        "5752bc253e7c8d1326975d44e7d1c8793f7ec20deee51e7fa155510468c8e25c"
    ),
    "v1/budget/999990000000/plans/2026/units/finanz-55199.json": (
        "bf8b3406464d310b153a4f318a4898b1cdd48a638f71fe3e7eb2aa5166c37ef3"
    ),
    "v1/budget/999990000000/plans/2026/units/produktbudget-11110.json": (
        "c09245d13e145687f1e5b919cda020c47b0392346e8beb584b12f41ed001fcc0"
    ),
    "v1/budget/999990000000/plans/2026/units/produktbudget-11120.json": (
        "0e84119277bd4f3a2e6597c5507e7328469667b33ac6566edd86f002f22890c7"
    ),
    "v1/budget/999990000000/plans/2026/units/produktbudget-12101.json": (
        "e11f5926909c4dab9c33f1a9920a151155edc9b105a0e8593c91e2f21af1f624"
    ),
    "v1/budget/999990000000/plans/2026/units/produktbudget-55101.json": (
        "3ec4d3918dd46bd66369b20b9aeb16ecc21b4749f60715734790614d8f453ebc"
    ),
    "v1/budget/999990000000/plans/2026/units/produktgruppe-111.json": (
        "5b6a9174ea8c6dd584fa0c9c8515b2c8ccad36ca837781f9b8d5b8acd0991491"
    ),
    "v1/budget/999990000000/plans/2026/units/sonderbudget-900.json": (
        "d0fe09e5761b0327a22ad14ffbe695260543aa79145e72a6d97783aa38197465"
    ),
}

_FINANCIAL_COLS: tuple[tuple[int, str, int | None], ...] = (
    (4, "result", 2024),
    (5, "plan", 2025),
    (6, "plan", 2026),
    (7, "commitment", None),
    (8, "plan", 2027),
)


def _make_amount(
    *,
    unit_slug: str = "produktbudget-11110",
    statement: str = "financial",
    part: int = 1,
    position: int = 1,
    row_no: int = 1,
    item_no: str | None = None,
    breakdown: bool | None = None,
    is_total: bool = False,
    label: str = "Einzahlungen",
    column_no: int = 6,
    kind: str = "plan",
    fiscal_year: int | None = 2026,
    amount_eur: int = 100,
    plan_year: int = 2026,
    check_status: str = "exact",
    sha: str = "a" * 64,
    page: int = 1,
) -> AmountRow:
    return AmountRow(
        ars="999990000000",
        plan_year=plan_year,
        statement=statement,
        unit_slug=unit_slug,
        part=part,
        position=position,
        row_no=row_no,
        item_no=item_no,
        breakdown=breakdown,
        is_total=is_total,
        account_groups=(),
        label=label,
        column_no=column_no,
        kind=kind,
        fiscal_year=fiscal_year,
        amount_eur=amount_eur,
        check_status=check_status,
        document_sha256=sha,
        page=page,
    )


def _minimal_result_table(
    *,
    unit_slug: str,
    plan_year: int = 2026,
    income: int = 200,
    expenses: int = 150,
) -> list[AmountRow]:
    cols = (
        (4, "result", plan_year - 2),
        (5, "plan", plan_year - 1),
        (6, "plan", plan_year),
        (8, "plan", plan_year + 1),
    )
    out: list[AmountRow] = []
    for pos, (row_no, is_total, label, amount) in enumerate(
        (
            (1, False, "Steuern und aehnliche Abgaben", income),
            (10, True, "Summe der Ertraege", income),
            (11, False, "Personalaufwendungen", expenses),
            (18, True, "Summe der Aufwendungen", expenses),
            (26, True, "Jahresergebnis", income - expenses),
        ),
        start=1,
    ):
        for col_no, kind, fy in cols:
            out.append(
                _make_amount(
                    unit_slug=unit_slug,
                    statement="result",
                    position=pos,
                    row_no=row_no,
                    is_total=is_total,
                    label=label,
                    column_no=col_no,
                    kind=kind,
                    fiscal_year=fy,
                    amount_eur=amount,
                    plan_year=plan_year,
                )
            )
    return out


def _full_financial_table_amounts(
    *,
    unit_slug: str,
    plan_year: int = 2026,
    part: int = 1,
    base: int = 10,
    include_financing: bool = False,
    cols: tuple[tuple[int, str, int | None], ...] = _FINANCIAL_COLS,
    check_status: str = "exact",
    label_overrides: dict[int, str] | None = None,
    blank_cells: set[tuple[int, int]] | None = None,
    total_offsets: dict[int, int] | None = None,
    include_item_on_row: int | None = None,
) -> list[AmountRow]:
    """Build a consistent financial plan table (rows 1..36, optionally 37..43)."""
    blanks = blank_cells or set()
    labels = label_overrides or {}
    offsets = total_offsets or {}
    active_rules = tuple(
        rule for rule in RULES["financial"] if not rule.optional or include_financing
    )
    total_rows = {rule.total for rule in active_rules}
    max_row = 43 if include_financing else 36

    values: dict[int, dict[int, int | None]] = {}
    for row_no in range(1, max_row + 1):
        if row_no in total_rows:
            continue
        values[row_no] = {}
        for col_no, col_kind, _fy in cols:
            if (row_no, col_no) in blanks:
                values[row_no][col_no] = None
            elif col_kind == "commitment":
                # Commitments typically appear on investing outflow rows (27..33) only.
                values[row_no][col_no] = (base * row_no) if 27 <= row_no <= 33 else None
            else:
                values[row_no][col_no] = base * row_no + col_no

    for rule in active_rules:
        values[rule.total] = {}
        for col_no, col_kind, _fy in cols:
            if col_kind == "commitment":
                # Operating totals (9, 16, 17) and investing_in (26) and financing (43) are blank
                # when no feeding row prints a commitment; investing_out (34), investing (35),
                # balance (36) reflect the printed commitments.
                present = [values[n][col_no] for n in rule.terms if values[n][col_no] is not None]
                if not present:
                    values[rule.total][col_no] = None
                    continue
            plus_sum = sum(values[n][col_no] or 0 for n in rule.plus)
            minus_sum = sum(values[n][col_no] or 0 for n in rule.minus)
            values[rule.total][col_no] = plus_sum - minus_sum + offsets.get(rule.total, 0)

    out: list[AmountRow] = []
    position = 0
    for row_no in sorted(values):
        position += 1
        row_label = labels.get(row_no, f"Finanzzeile {row_no}")
        for col_no, col_kind, fy in cols:
            amt = values[row_no][col_no]
            if amt is None:
                continue
            out.append(
                _make_amount(
                    unit_slug=unit_slug,
                    statement="financial",
                    part=part,
                    position=position,
                    row_no=row_no,
                    is_total=row_no in total_rows,
                    label=row_label,
                    column_no=col_no,
                    kind=col_kind,
                    fiscal_year=fy,
                    amount_eur=amt,
                    plan_year=plan_year,
                    check_status=check_status,
                )
            )
        if include_item_on_row == row_no:
            position += 1
            for col_no, col_kind, fy in cols:
                if col_kind == "commitment":
                    continue
                out.append(
                    _make_amount(
                        unit_slug=unit_slug,
                        statement="financial",
                        part=part,
                        position=position,
                        row_no=row_no,
                        item_no="7851000",
                        breakdown=True,
                        is_total=False,
                        label="Detailposten",
                        column_no=col_no,
                        kind=col_kind,
                        fiscal_year=fy,
                        amount_eur=999_999,
                        plan_year=plan_year,
                        check_status=check_status,
                    )
                )
    return out


def _build_financial_release() -> PublishedRelease:
    """Build a multi-unit release exercising full financial plans, borrowing, and blanks."""
    ars = "999990000000"
    sha = "a" * 64
    units = (
        # Container without its own financial plan
        UnitRow(2026, "budgetgruppe-100", "Budgetgruppe", "100", None, "Verwaltung", None),
        UnitRow(
            2026,
            "produktbudget-11110",
            "Produktbudget",
            "11110",
            "1.1.1.10",
            "Steuerung",
            "budgetgruppe-100",
        ),
        UnitRow(
            2026,
            "produktbudget-11120",
            "Produktbudget",
            "11120",
            "1.1.1.20",
            "Personal",
            "budgetgruppe-100",
        ),
        # Leaf without a financial plan (in its own area 2 so area-2 has no financial plans)
        UnitRow(2026, "produktbudget-21101", "Produktbudget", "21101", "2.1.1.01", "Schulen", None),
        # Container with its own printed financial plan above one leaf
        UnitRow(2026, "budgetgruppe-500", "Budgetgruppe", "500", None, "Bauen", None),
        UnitRow(
            2026,
            "produktbudget-55101",
            "Produktbudget",
            "55101",
            "5.5.1.01",
            "Tiefbau",
            "budgetgruppe-500",
        ),
        # General finance unit: the only unit printing rows 37..43 (borrowing and repayment)
        UnitRow(
            2026,
            "produktbudget-61100",
            "Produktbudget",
            "61100",
            "6.1.1.00",
            "Allgemeine Finanzwirtschaft",
            None,
        ),
    )

    amounts: list[AmountRow] = []
    for slug, inc, exp in (
        ("produktbudget-11110", 300, 200),
        ("produktbudget-11120", 150, 250),
        ("produktbudget-21101", 100, 400),
        ("budgetgruppe-500", 200, 500),
        ("produktbudget-55101", 200, 500),
        ("produktbudget-61100", 1000, 300),
    ):
        amounts.extend(_minimal_result_table(unit_slug=slug, income=inc, expenses=exp))

    # Leaf 11110: part 1 summary + part 2 detailed (part 2 has different values and must be ignored)
    # + breakdown item on row 27 (must not overwrite row 27).
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-11110",
            part=1,
            base=10,
            label_overrides={27: "Auszahlungen fuer Grundstuecke"},
            include_item_on_row=27,
        )
    )
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-11110",
            part=2,
            base=999,
            label_overrides={27: "Part 2 Grundstuecke"},
        )
    )
    # Leaf 11120: rounding table with valid rounding offsets within Rule.tolerance and blank row 18.
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-11120",
            part=1,
            base=20,
            check_status="rounding",
            label_overrides={27: "Auszahlungen fuer Grundstuecke"},
            blank_cells={(18, 4)},
            total_offsets={9: 3, 16: 2, 17: 1, 26: 3, 34: 3, 35: 0, 36: 1},
        )
    )
    # Container 500 prints its own financial table (deliberately different from its child 55101);
    # child 55101 has no commitment column (only cols 4, 5, 6, 8) and a different label for row 27.
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="budgetgruppe-500",
            part=1,
            base=500,
        )
    )
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-55101",
            part=1,
            base=30,
            cols=((4, "result", 2024), (5, "plan", 2025), (6, "plan", 2026), (8, "plan", 2027)),
            label_overrides={27: "Erwerb Grundstuecke"},
        )
    )
    # General finance 61100: the only unit with rows 37..43 (borrowing and repayment).
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-61100",
            part=1,
            base=40,
            include_financing=True,
        )
    )

    return PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-17.4",
            released_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Haushaltsplan 2026",
                official_url="https://example.invalid/plan_2026.pdf",
                sha256=sha,
                pages=20,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=12,
                held_back=0,
            ),
        ),
        units=units,
        amounts=tuple(amounts),
        profile=SCHLESWIG_HOLSTEIN,
    )


def _assert_financial_kinds_identity(
    nodes: list[dict[str, Any]],
    release: PublishedRelease,
    plan_year: int,
) -> None:
    """Assert Requirement 2's identity for every node and every column of a lens tree."""
    fin_parts: dict[str, dict[int, list[AmountRow]]] = defaultdict(lambda: defaultdict(list))
    for amt in release.amounts:
        if (
            amt.ars == release.release.ars
            and amt.plan_year == plan_year
            and amt.statement == "financial"
        ):
            fin_parts[amt.unit_slug][amt.part].append(amt)

    first_table_check: dict[str, str] = {}
    printed_row43_by_unit: dict[str, dict[tuple[int | None, str], int]] = {}
    for slug, parts in fin_parts.items():
        first_rows = parts[min(parts)]
        first_table_check[slug] = first_rows[0].check_status
        row43_cols: dict[tuple[int | None, str], int] = {}
        for row in first_rows:
            if row.item_no is None and row.row_no == 43:
                row43_cols[(row.fiscal_year, column_role(row.kind, row.fiscal_year, plan_year))] = (
                    row.amount_eur
                )
        if row43_cols:
            printed_row43_by_unit[slug] = row43_cols

    children_by_id: dict[str, list[str]] = defaultdict(list)
    nodes_by_id = {node["id"]: node for node in nodes}
    for node in nodes:
        if node["parent"] is not None:
            children_by_id[node["parent"]].append(node["id"])

    def _descendant_leaf_slugs(node_id: str) -> list[str]:
        node = nodes_by_id[node_id]
        unit = node["unit"]
        slug = unit["slug"] if node["kind"] == "unit" and unit is not None else None
        child_ids = children_by_id.get(node_id, [])
        child_leaves = [leaf for cid in child_ids for leaf in _descendant_leaf_slugs(cid)]
        if slug is not None and slug in first_table_check and not child_leaves:
            return [slug]
        return child_leaves

    def _rounding_bound(
        slugs: list[str],
        col_key: tuple[int | None, str],
        leaf_col_index: dict[str, dict[tuple[int | None, str], int]],
        feeds_set: set[int],
        extra_rule_steps: int = 0,
    ) -> int:
        bound = 0
        for s in slugs:
            if first_table_check[s] == "exact":
                continue
            s_col = leaf_col_index[s].get(col_key)
            if s_col is None:
                continue
            cells = sum(
                1
                for k in nodes_by_id[s]["financial_kinds"]
                if k["feeds"] in feeds_set and k["amounts"][s_col] is not None
            )
            bound += (cells + 1) // 2 + extra_rule_steps
        return bound

    for node in nodes:
        financial = node["financial"]
        fin_kinds = node["financial_kinds"]
        if not financial:
            assert fin_kinds == []
            continue

        for entry in fin_kinds:
            assert len(entry["amounts"]) == len(financial)

        unit = node["unit"]
        slug = unit["slug"] if node["kind"] == "unit" and unit is not None else None
        if slug is not None and slug in first_table_check:
            contributing_slugs = [slug]
        else:
            contributing_slugs = _descendant_leaf_slugs(node["id"])

        leaf_col_index: dict[str, dict[tuple[int | None, str], int]] = {
            s: {
                (entry["fiscal_year"], entry["role"]): idx
                for idx, entry in enumerate(nodes_by_id[s]["financial"])
            }
            for s in contributing_slugs
        }

        kinds_by_row = {k["row"]: k for k in fin_kinds}

        for col_idx, fig in enumerate(financial):
            col_key = (fig["fiscal_year"], fig["role"])

            def _sum_feeds(
                feeds: int, c_idx: int = col_idx, kinds_list: list[Any] = fin_kinds
            ) -> int:
                return sum(
                    k["amounts"][c_idx]
                    for k in kinds_list
                    if k["feeds"] == feeds and k["amounts"][c_idx] is not None
                )

            def _signed_sum(
                feeds_set: set[int],
                c_idx: int = col_idx,
                kinds_list: list[Any] = fin_kinds,
            ) -> int:
                return sum(
                    k["sign"] * k["amounts"][c_idx]
                    for k in kinds_list
                    if k["feeds"] in feeds_set and k["amounts"][c_idx] is not None
                )

            for field, feeds in (
                ("operating_in", 9),
                ("operating_out", 16),
                ("investing_in", 26),
                ("investing_out", 34),
            ):
                if fig[field] is not None:
                    tol = _rounding_bound(contributing_slugs, col_key, leaf_col_index, {feeds})
                    actual = _sum_feeds(feeds)
                    assert abs(actual - fig[field]) <= tol, (
                        f"{node['id']} col {col_idx} {field}: kinds sum {actual} != {fig[field]} (tol {tol})"
                    )

            for field, feeds_set, extra_steps in (
                ("operating", {9, 16}, 1),
                ("investing", {26, 34}, 1),
                ("balance", {9, 16, 26, 34}, 2),
            ):
                if fig[field] is not None:
                    tol = _rounding_bound(
                        contributing_slugs,
                        col_key,
                        leaf_col_index,
                        feeds_set,
                        extra_rule_steps=extra_steps,
                    )
                    actual = _signed_sum(feeds_set)
                    assert abs(actual - fig[field]) <= tol, (
                        f"{node['id']} col {col_idx} {field}: signed kinds sum {actual} != {fig[field]} (tol {tol})"
                    )

            # Financing total (row 43): sum of signed kinds with feeds == 43 matches printed row 43.
            printed_43_vals = [
                printed_row43_by_unit[s][col_key]
                for s in contributing_slugs
                if s in printed_row43_by_unit and col_key in printed_row43_by_unit[s]
            ]
            if printed_43_vals:
                tol_43 = _rounding_bound(contributing_slugs, col_key, leaf_col_index, {43})
                actual_43 = _signed_sum({43})
                expected_43 = sum(printed_43_vals)
                assert abs(actual_43 - expected_43) <= tol_43, (
                    f"{node['id']} col {col_idx} row 43: signed kinds sum {actual_43} != {expected_43} (tol {tol_43})"
                )

            # Borrowing (row 37) and repayment (row 40) match their kind entries directly.
            expected_borrowing = (
                kinds_by_row[37]["amounts"][col_idx] if 37 in kinds_by_row else None
            )
            expected_repayment = (
                kinds_by_row[40]["amounts"][col_idx] if 40 in kinds_by_row else None
            )
            assert fig["borrowing"] == expected_borrowing
            assert fig["repayment"] == expected_repayment


def _fin_spec(row: int, sign: int, feeds: int) -> KindSpec:
    meta = SCHLESWIG_HOLSTEIN.require_row_spec("financial", row)
    return KindSpec(
        row=row,
        sign=sign,  # type: ignore[arg-type]
        feeds=feeds,
        block=meta.block,
        total=meta.is_total,
        plain_de=meta.plain_de,
        plain_en=meta.plain_en,
        slug_de=meta.slug_de,
        slug_en=meta.slug_en,
    )


def _fin_kind_dict(
    row: int,
    label: str,
    sign: int,
    feeds: int,
    amounts: list[int | None],
) -> dict[str, Any]:
    meta = SCHLESWIG_HOLSTEIN.require_row_spec("financial", row)
    return {
        "row": row,
        "label": label,
        "sign": sign,
        "feeds": feeds,
        "block": meta.block,
        "total": meta.is_total,
        "plain_de": meta.plain_de,
        "plain_en": meta.plain_en,
        "slug_de": meta.slug_de,
        "slug_en": meta.slug_en,
        "amounts": amounts,
    }


def test_form_kinds_derives_financial_form_including_optional_financing_block() -> None:
    specs = form_kinds(statement="financial", profile=SCHLESWIG_HOLSTEIN)
    expected = (
        *(_fin_spec(r, 1, 9) for r in range(1, 9)),
        *(_fin_spec(r, -1, 16) for r in range(10, 16)),
        *(_fin_spec(r, 1, 26) for r in range(18, 26)),
        *(_fin_spec(r, -1, 34) for r in range(27, 34)),
        *(_fin_spec(r, 1, 43) for r in (37, 38, 39)),
        *(_fin_spec(r, -1, 43) for r in (40, 41, 42)),
    )
    assert specs == expected
    assert len(specs) == 35

    rows = {spec.row for spec in specs}
    assert rows.isdisjoint({9, 16, 17, 26, 34, 35, 36, 43})

    # Disconnected cycle alongside a valid root must still be rejected.
    with pytest.raises(ValueError, match="Cycle"):
        form_kinds((Rule(10, (1,)), Rule(20, (30,)), Rule(30, (20,))), profile=SCHLESWIG_HOLSTEIN)


def test_unit_kinds_and_sum_kinds_serve_financial_statement_with_commitments(
    haushalt_openapi_spec: Path,
) -> None:
    rows = [
        _make_amount(
            position=1,
            row_no=1,
            label="Steuern",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=50,
        ),
        _make_amount(
            position=2,
            row_no=9,
            is_total=True,
            label="Summe Einzahlungen",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=50,
        ),
        _make_amount(
            position=3,
            row_no=27,
            label="Grundstuecke",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=200,
        ),
        _make_amount(
            position=3,
            row_no=27,
            label="Grundstuecke",
            column_no=7,
            kind="commitment",
            fiscal_year=None,
            amount_eur=750,
        ),
        _make_amount(
            position=3,
            row_no=27,
            label="Grundstuecke",
            column_no=8,
            kind="plan",
            fiscal_year=2027,
            amount_eur=300,
        ),
        # Breakdown item on row 27 must be ignored.
        _make_amount(
            position=4,
            row_no=27,
            item_no="7851000",
            breakdown=True,
            label="Posten",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=999,
        ),
        # Financing rows 37 and 40.
        _make_amount(
            position=5,
            row_no=37,
            label="Kreditaufnahmen",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=5000,
        ),
        _make_amount(
            position=6,
            row_no=40,
            label="Tilgung",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=1200,
        ),
        # Part 2 must be ignored in favour of part 1.
        _make_amount(
            part=2,
            position=1,
            row_no=27,
            label="Part 2",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=8888,
        ),
        # Result statement must be ignored.
        _make_amount(
            statement="result",
            position=1,
            row_no=1,
            label="Ergebniszeile",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=7777,
        ),
    ]

    result = unit_kinds(rows, statement="financial", profile=SCHLESWIG_HOLSTEIN)
    assert result == [
        _fin_kind_dict(1, "Steuern", 1, 9, [50, None, None]),
        _fin_kind_dict(27, "Grundstuecke", -1, 34, [200, 750, 300]),
        _fin_kind_dict(37, "Kreditaufnahmen", 1, 43, [5000, None, None]),
        _fin_kind_dict(40, "Tilgung", -1, 43, [1200, None, None]),
    ]

    validator = load_contract_validator(haushalt_openapi_spec)
    for entry in result:
        validator.validate_component("KindFigures", "/test/financial_unit_kinds", entry)

    # sum_kinds aligns nullable commitment columns cleanly with non-null fiscal-year columns.
    cols_a: list[tuple[int | None, str]] = [
        (2026, "plan"),
        (None, "commitment"),
        (2027, "planning"),
    ]
    cols_b: list[tuple[int | None, str]] = [(2026, "plan"), (2027, "planning")]
    leaf_b = [_fin_kind_dict(27, "Grundstuecke", -1, 34, [100, 50])]
    summed = sum_kinds(
        [result, leaf_b],
        leaf_columns=[cols_a, cols_b],
        target_columns=cols_a,
        profile=SCHLESWIG_HOLSTEIN,
    )
    by_row = {entry["row"]: entry for entry in summed}
    assert by_row[27]["amounts"] == [300, 750, 350]
    assert by_row[37]["amounts"] == [5000, None, None]


def test_get_lens_financial_and_financial_kinds_on_full_fixture(
    haushalt_openapi_spec: Path,
) -> None:
    rel = _build_financial_release()
    ars = rel.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    dept = get_lens(rel, ars, 2026, "department")
    task = get_lens(rel, ars, 2026, "task")
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/department", dept)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/task", task)

    _assert_financial_kinds_identity(dept["nodes"], rel, 2026)
    _assert_financial_kinds_identity(task["nodes"], rel, 2026)

    dept_by_id = {n["id"]: n for n in dept["nodes"]}
    task_by_id = {n["id"]: n for n in task["nodes"]}

    # Root carries columns in printed order with commitment in its middle position (col 7).
    expected_cols = [
        (2024, "actual"),
        (2025, "previous_plan"),
        (2026, "plan"),
        (None, "commitment"),
        (2027, "planning"),
    ]
    assert [(f["fiscal_year"], f["role"]) for f in task_by_id["root"]["financial"]] == expected_cols
    assert dept_by_id["root"]["financial"] == task_by_id["root"]["financial"]
    assert dept_by_id["root"]["financial_kinds"] == task_by_id["root"]["financial_kinds"]

    # Unit without a financial plan and nodes with none below carry empty lists.
    assert dept_by_id["produktbudget-21101"]["financial"] == []
    assert dept_by_id["produktbudget-21101"]["financial_kinds"] == []
    assert task_by_id["area-2"]["financial"] == []
    assert task_by_id["area-2"]["financial_kinds"] == []
    assert task_by_id["group-2-1-1"]["financial"] == []
    assert task_by_id["group-2-1-1"]["financial_kinds"] == []

    # Part 1 wins over part 2 on produktbudget-11110, and breakdown items are excluded.
    u11110_fin_2026 = task_by_id["produktbudget-11110"]["financial"][2]
    assert u11110_fin_2026["investing_out"] == sum(10 * r + 6 for r in range(27, 34))
    u11110_row27 = next(
        k for k in task_by_id["produktbudget-11110"]["financial_kinds"] if k["row"] == 27
    )
    assert u11110_row27["label"] == "Auszahlungen fuer Grundstuecke"
    assert u11110_row27["amounts"][2] == 10 * 27 + 6
    assert u11110_row27["amounts"][3] == 10 * 27

    # Container budgetgruppe-500 carries its own printed table (base=500), while root sums its
    # leaf produktbudget-55101 (base=30) without double-counting the container.
    assert dept_by_id["budgetgruppe-500"]["financial"][2]["investing_out"] == sum(
        500 * r + 6 for r in range(27, 34)
    )
    assert dept_by_id["produktbudget-55101"]["financial"][2]["investing_out"] == sum(
        30 * r + 6 for r in range(27, 34)
    )
    assert [
        (f["fiscal_year"], f["role"]) for f in dept_by_id["produktbudget-55101"]["financial"]
    ] == [
        (2024, "actual"),
        (2025, "previous_plan"),
        (2026, "plan"),
        (2027, "planning"),
    ]
    # Root 2026 investing_out = leaves 11110 (base 10) + 11120 (base 20, +3 offset) + 55101 (base 30) + 61100 (base 40)
    expected_root_inv_out = (
        sum(10 * r + 6 for r in range(27, 34))
        + sum(20 * r + 6 for r in range(27, 34))
        + 3
        + sum(30 * r + 6 for r in range(27, 34))
        + sum(40 * r + 6 for r in range(27, 34))
    )
    assert task_by_id["root"]["financial"][2]["investing_out"] == expected_root_inv_out

    # Borrowing (row 37) and repayment (row 40) are non-null only on 61100 and its ancestors.
    for node_id in (
        "produktbudget-11110",
        "produktbudget-11120",
        "group-1-1-1",
        "area-1",
        "area-5",
    ):
        for col_entry in task_by_id[node_id]["financial"]:
            assert col_entry["borrowing"] is None
            assert col_entry["repayment"] is None
        assert all(k["feeds"] != 43 for k in task_by_id[node_id]["financial_kinds"])

    for node_id in ("produktbudget-61100", "group-6-1-1", "area-6", "root"):
        fin_2026 = task_by_id[node_id]["financial"][2]
        assert fin_2026["borrowing"] == 40 * 37 + 6
        assert fin_2026["repayment"] == 40 * 40 + 6
        # Commitment column has no borrowing/repayment printed -> None.
        assert task_by_id[node_id]["financial"][3]["borrowing"] is None
        assert task_by_id[node_id]["financial"][3]["repayment"] is None

    # Most frequent label wins on root for row 27 (2x "Auszahlungen fuer Grundstuecke" vs 1x each others).
    root_row27 = next(k for k in task_by_id["root"]["financial_kinds"] if k["row"] == 27)
    assert root_row27["label"] == "Auszahlungen fuer Grundstuecke"

    # Every frozen answer for this release validates against the OpenAPI contract.
    from dataclasses import replace

    from haushalt.answers import compute_lens_unit_checks
    from haushalt.caveats import compute_caveat_checks
    from haushalt.income import compute_income_checks
    from haushalt.schedules import reconcile_schedules
    from haushalt.series import (
        compute_flow_checks,
        compute_investment_checks,
        compute_result_checks,
    )
    from haushalt.statement_checks import (
        compute_accounts_column_checks,
        compute_cash_checks,
    )
    from haushalt.supplements_api import compute_supplement_checks

    rel_checked = replace(
        rel,
        income_checks=compute_income_checks(rel),
        flow_checks=compute_flow_checks(rel),
        investment_checks=compute_investment_checks(rel),
        result_checks=compute_result_checks(rel),
        supplement_checks=compute_supplement_checks(rel),
        caveat_checks=compute_caveat_checks(rel),
        lens_unit_checks=compute_lens_unit_checks(rel),
        cash_checks=compute_cash_checks(rel),
        accounts_column_checks=compute_accounts_column_checks(rel),
        schedule_checks=reconcile_schedules((), profile=rel.profile).checks,
    )
    for op_id, address, payload in build_frozen_answers(rel_checked):
        validator.validate(op_id, address, payload)


def test_financial_identity_helper_rejects_discrepancy_beyond_rounding() -> None:
    rel = _build_financial_release()
    ars = rel.release.ars
    nodes = get_lens(rel, ars, 2026, "task")["nodes"]
    group_node = next(n for n in nodes if n["id"] == "group-1-1-1")
    group_node["financial"][2]["investing_out"] += 10
    with pytest.raises(AssertionError, match="investing_out"):
        _assert_financial_kinds_identity(nodes, rel, 2026)


def test_financial_identity_helper_checks_financing_total_row_43() -> None:
    """L2: flipping the sign of a financing kind (rows 37..42) must fail against printed row 43."""
    rel = _build_financial_release()
    ars = rel.release.ars
    nodes = get_lens(rel, ars, 2026, "task")["nodes"]
    fin_node = next(n for n in nodes if n["id"] == "produktbudget-61100")
    row38 = next(k for k in fin_node["financial_kinds"] if k["row"] == 38)
    row38["sign"] = -1
    with pytest.raises(AssertionError, match="row 43"):
        _assert_financial_kinds_identity(nodes, rel, 2026)


def test_attach_kinds_financial_is_pure_and_does_not_mutate_input_nodes() -> None:
    nodes: list[dict[str, Any]] = [
        {
            "id": "root",
            "parent": None,
            "kind": "root",
            "label": "Musterstadt",
            "code": None,
            "unit": None,
            "figures": [],
            "financial": [
                {
                    "fiscal_year": 2026,
                    "role": "plan",
                    "operating_in": 50,
                    "operating_out": None,
                    "operating": 50,
                    "investing_in": None,
                    "investing_out": 20,
                    "investing": -20,
                    "balance": 30,
                    "borrowing": None,
                    "repayment": None,
                },
                {
                    "fiscal_year": None,
                    "role": "commitment",
                    "operating_in": None,
                    "operating_out": None,
                    "operating": None,
                    "investing_in": None,
                    "investing_out": 100,
                    "investing": -100,
                    "balance": -100,
                    "borrowing": None,
                    "repayment": None,
                },
            ],
        },
        {
            "id": "produktbudget-11110",
            "parent": "root",
            "kind": "unit",
            "label": "Amt A",
            "code": "1.1.1.10",
            "unit": {
                "slug": "produktbudget-11110",
                "level": "Produktbudget",
                "key": "11110",
                "code": "1.1.1.10",
                "name": "Amt A",
            },
            "figures": [],
            "financial": [
                {
                    "fiscal_year": 2026,
                    "role": "plan",
                    "operating_in": 50,
                    "operating_out": None,
                    "operating": 50,
                    "investing_in": None,
                    "investing_out": 20,
                    "investing": -20,
                    "balance": 30,
                    "borrowing": None,
                    "repayment": None,
                },
                {
                    "fiscal_year": None,
                    "role": "commitment",
                    "operating_in": None,
                    "operating_out": None,
                    "operating": None,
                    "investing_in": None,
                    "investing_out": 100,
                    "investing": -100,
                    "balance": -100,
                    "borrowing": None,
                    "repayment": None,
                },
            ],
        },
    ]
    original = copy.deepcopy(nodes)
    amounts = [
        _make_amount(
            position=1,
            row_no=1,
            label="Steuern",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=50,
        ),
        _make_amount(
            position=2,
            row_no=27,
            label="Grundstuecke",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=20,
        ),
        _make_amount(
            position=2,
            row_no=27,
            label="Grundstuecke",
            column_no=7,
            kind="commitment",
            fiscal_year=None,
            amount_eur=100,
        ),
    ]

    result = attach_kinds(
        nodes,
        amounts,
        ars="999990000000",
        plan_year=2026,
        statement="financial",
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert nodes == original
    assert all("financial_kinds" not in n for n in nodes)
    assert result[0]["financial_kinds"] == result[1]["financial_kinds"]
    assert result[1]["financial_kinds"] == [
        _fin_kind_dict(1, "Steuern", 1, 9, [50, None]),
        _fin_kind_dict(27, "Grundstuecke", -1, 34, [20, 100]),
    ]


def test_freeze_leaves_every_other_answer_and_key_byte_for_byte_unchanged(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Requirement 3: freezing sample_release keeps every file and key but financial/financial_kinds identical."""
    ars = sample_release.release.ars
    out_dir = tmp_path / "api"
    written = freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)

    actual_paths = {p.relative_to(out_dir).as_posix() for p in written}
    tax_overview_rel = f"v1/budget/{ars}/tax-overview.json"
    schedules_rel = f"v1/budget/{ars}/schedules.json"
    topics_rel = f"v1/budget/{ars}/topics.json"
    series_rel = f"v1/budget/{ars}/series.json"
    supplements_rel = f"v1/budget/{ars}/supplements.json"
    caveats_rel = f"v1/budget/{ars}/caveats.json"
    income_rels = {f"v1/budget/{ars}/income/{y}.json" for y in (2023, 2024, 2025, 2026, 2027)}
    series_year_rels = {
        f"v1/budget/{ars}/{kind}/{y}.json"
        for kind in ("comparisons", "flow", "investments")
        for y in (2023, 2024, 2025, 2026)
    }
    additive_rels = (
        {tax_overview_rel, schedules_rel, topics_rel, series_rel, supplements_rel, caveats_rel}
        | income_rels
        | series_year_rels
    )
    assert actual_paths == set(_BASELINE_FROZEN_SHA256) | additive_rels

    for path in written:
        rel = path.relative_to(out_dir).as_posix()
        if rel in additive_rels:
            continue
        # Documents later gained held_back_tables; every other key must still match.
        raw_bytes = _encode(_without_held_back_tables(json.loads(path.read_bytes())))
        if "/lenses/" in rel:
            parsed = json.loads(raw_bytes.decode("utf-8"))
            for node in parsed["nodes"]:
                assert "financial" in node
                assert "financial_kinds" in node
            stripped = {
                **parsed,
                "nodes": [
                    {k: v for k, v in node.items() if k not in ("financial", "financial_kinds")}
                    for node in parsed["nodes"]
                ],
            }
            re_encoded = (
                json.dumps(stripped, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
            ).encode("utf-8")
            assert hashlib.sha256(re_encoded).hexdigest() == _BASELINE_FROZEN_SHA256[rel], (
                f"Lens file {rel} changed keys other than financial/financial_kinds"
            )
        else:
            assert hashlib.sha256(raw_bytes).hexdigest() == _BASELINE_FROZEN_SHA256[rel], (
                f"Non-lens frozen file {rel} changed bytes"
            )

    # Confirm non-lens operations never gained financial keys.
    assert "financial" not in list_budgets(sample_release)
    assert "financial" not in get_budget(sample_release, ars)
    assert "financial" not in list_documents(sample_release, ars)
    assert "financial" not in get_plan(sample_release, ars, 2026)
    assert "financial" not in get_unit(sample_release, ars, 2026, "produktbudget-11110")

    # Confirm sample_release's financial nodes on plan 2026 and empty plan 2025:
    # task and department roots must agree, including financial-only unit finanz-55199.
    dept_2026 = {n["id"]: n for n in get_lens(sample_release, ars, 2026, "department")["nodes"]}
    task_2026 = {n["id"]: n for n in get_lens(sample_release, ars, 2026, "task")["nodes"]}
    assert dept_2026["finanz-55199"]["financial"][0]["balance"] == 250
    assert dept_2026["budgetgruppe-500"]["financial"][0]["balance"] == 250
    assert dept_2026["root"]["financial"][0]["balance"] == 70
    assert dept_2026["root"]["financial"][1]["role"] == "commitment"
    assert dept_2026["root"]["financial"][1]["balance"] == 5000
    assert task_2026["root"]["financial"] == dept_2026["root"]["financial"]
    assert task_2026["root"]["financial_kinds"] == dept_2026["root"]["financial_kinds"]
    assert task_2026["area-5"]["financial"][0]["balance"] == 250
    assert task_2026["group-5-5-1"]["financial"][0]["balance"] == 250
    assert task_2026["produktbudget-55101"]["financial"] == []

    task_2025 = get_lens(sample_release, ars, 2025, "task")
    assert all(n["financial"] == [] and n["financial_kinds"] == [] for n in task_2025["nodes"])


def test_contract_validation_and_freeze_fail_when_financial_breaks_schema(
    haushalt_openapi_spec: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Requirement 4: invalid financial / financial_kinds payloads fail contract validation."""
    rel = _build_financial_release()
    ars = rel.release.ars
    address = f"/v1/budget/{ars}/plans/2026/lenses/task"
    validator = load_contract_validator(haushalt_openapi_spec)
    valid_lens = get_lens(rel, ars, 2026, "task")

    # 1. Missing required property on FinancialFigures (borrowing).
    missing_borrowing = copy.deepcopy(valid_lens)
    del missing_borrowing["nodes"][0]["financial"][0]["borrowing"]
    with pytest.raises(ContractValidationError) as exc_missing:
        validator.validate("getLens", address, missing_borrowing)
    assert exc_missing.value.address == address
    assert "borrowing" in exc_missing.value.fault

    # 2. Extra property on FinancialFigures (additionalProperties: false).
    extra_prop = copy.deepcopy(valid_lens)
    extra_prop["nodes"][0]["financial"][0]["unexpected"] = 1
    with pytest.raises(ContractValidationError) as exc_extra:
        validator.validate("getLens", address, extra_prop)
    assert "unexpected" in exc_extra.value.fault

    # 3. Invalid role value on FinancialFigures.
    bad_role = copy.deepcopy(valid_lens)
    bad_role["nodes"][0]["financial"][0]["role"] = "forecast"
    with pytest.raises(ContractValidationError) as exc_role:
        validator.validate("getLens", address, bad_role)
    assert "role" in exc_role.value.fault

    # 4. Invalid sign enum on financial_kinds.
    bad_kind = copy.deepcopy(valid_lens)
    bad_kind["nodes"][0]["financial_kinds"][0]["sign"] = 0
    with pytest.raises(ContractValidationError) as exc_kind:
        validator.validate("getLens", address, bad_kind)
    assert "sign" in exc_kind.value.fault

    # 5. freeze_release aborts and writes nothing when get_lens returns broken financial data.
    from haushalt import freeze as freeze_mod

    monkeypatch.setattr(
        freeze_mod,
        "get_lens",
        lambda _data, _ars, _year, _lens, **_kw: missing_borrowing,
    )
    out_dir = tmp_path / "should_not_exist"
    from dataclasses import replace

    from haushalt.answers import compute_lens_unit_checks
    from haushalt.caveats import compute_caveat_checks
    from haushalt.income import compute_income_checks
    from haushalt.schedules import reconcile_schedules
    from haushalt.series import (
        compute_flow_checks,
        compute_investment_checks,
        compute_result_checks,
    )
    from haushalt.statement_checks import (
        compute_accounts_column_checks,
        compute_cash_checks,
    )
    from haushalt.supplements_api import compute_supplement_checks

    rel_checked = replace(
        rel,
        income_checks=compute_income_checks(rel),
        flow_checks=compute_flow_checks(rel),
        investment_checks=compute_investment_checks(rel),
        result_checks=compute_result_checks(rel),
        supplement_checks=compute_supplement_checks(rel),
        caveat_checks=compute_caveat_checks(rel),
        lens_unit_checks=compute_lens_unit_checks(rel),
        cash_checks=compute_cash_checks(rel),
        accounts_column_checks=compute_accounts_column_checks(rel),
        schedule_checks=reconcile_schedules((), profile=rel.profile).checks,
    )
    with pytest.raises(ContractValidationError) as exc_freeze:
        freeze_release(rel_checked, out_dir, spec_path=haushalt_openapi_spec)
    assert exc_freeze.value.address == address
    assert not out_dir.exists()


def test_financial_edge_cases_zero_borrowing_commitment_only_shifted_columns_and_immutability(
    haushalt_openapi_spec: Path,
) -> None:
    """Cover printed zero borrowing, commitment-only unit, shifted column numbers, and non-mutation."""
    ars = "999990000000"
    sha = "a" * 64
    units = (
        UnitRow(2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt A", None),
        UnitRow(2026, "produktbudget-11120", "Produktbudget", "11120", "1.1.1.20", "Amt B", None),
        UnitRow(
            2026, "produktbudget-61100", "Produktbudget", "61100", "6.1.1.00", "Finanzen", None
        ),
    )
    amounts: list[AmountRow] = []
    for slug in ("produktbudget-11110", "produktbudget-11120", "produktbudget-61100"):
        amounts.extend(_minimal_result_table(unit_slug=slug))

    # Unit 11110: no commitment column, so 2027 sits on column 7; unreferenced row 44 must be ignored.
    amounts.extend(
        [
            _make_amount(
                unit_slug="produktbudget-11110",
                position=1,
                row_no=27,
                label="Grundstuecke",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=100,
            ),
            _make_amount(
                unit_slug="produktbudget-11110",
                position=1,
                row_no=27,
                label="Grundstuecke",
                column_no=7,
                kind="plan",
                fiscal_year=2027,
                amount_eur=150,
            ),
            _make_amount(
                unit_slug="produktbudget-11110",
                position=2,
                row_no=34,
                is_total=True,
                label="Summe Auszahlungen Investitionen",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=100,
            ),
            _make_amount(
                unit_slug="produktbudget-11110",
                position=2,
                row_no=34,
                is_total=True,
                label="Summe Auszahlungen Investitionen",
                column_no=7,
                kind="plan",
                fiscal_year=2027,
                amount_eur=150,
            ),
            _make_amount(
                unit_slug="produktbudget-11110",
                position=3,
                row_no=35,
                is_total=True,
                label="Saldo Investitionen",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=-100,
            ),
            _make_amount(
                unit_slug="produktbudget-11110",
                position=3,
                row_no=35,
                is_total=True,
                label="Saldo Investitionen",
                column_no=7,
                kind="plan",
                fiscal_year=2027,
                amount_eur=-150,
            ),
            _make_amount(
                unit_slug="produktbudget-11110",
                position=4,
                row_no=36,
                is_total=True,
                label="Finanzmittelueberschuss",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=-100,
            ),
            _make_amount(
                unit_slug="produktbudget-11110",
                position=4,
                row_no=36,
                is_total=True,
                label="Finanzmittelueberschuss",
                column_no=7,
                kind="plan",
                fiscal_year=2027,
                amount_eur=-150,
            ),
            # Unreferenced row 44 must not appear in financial_kinds.
            _make_amount(
                unit_slug="produktbudget-11110",
                position=5,
                row_no=44,
                label="Nachrichtlich",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=77,
            ),
        ]
    )
    # Unit 11120: commitment column ONLY (col 7), using part=2 (only part available).
    amounts.extend(
        [
            _make_amount(
                unit_slug="produktbudget-11120",
                part=2,
                position=1,
                row_no=27,
                label="Grundstuecke",
                column_no=7,
                kind="commitment",
                fiscal_year=None,
                amount_eur=500,
            ),
            _make_amount(
                unit_slug="produktbudget-11120",
                part=2,
                position=2,
                row_no=34,
                is_total=True,
                label="Summe Auszahlungen Investitionen",
                column_no=7,
                kind="commitment",
                fiscal_year=None,
                amount_eur=500,
            ),
            _make_amount(
                unit_slug="produktbudget-11120",
                part=2,
                position=3,
                row_no=35,
                is_total=True,
                label="Saldo Investitionen",
                column_no=7,
                kind="commitment",
                fiscal_year=None,
                amount_eur=-500,
            ),
            _make_amount(
                unit_slug="produktbudget-11120",
                part=2,
                position=4,
                row_no=36,
                is_total=True,
                label="Finanzmittelueberschuss",
                column_no=7,
                kind="commitment",
                fiscal_year=None,
                amount_eur=-500,
            ),
        ]
    )
    # Unit 61100: printed 0 borrowing in 2026 (col 6), blank in 2027 (col 8), commitment on col 7.
    amounts.extend(
        [
            _make_amount(
                unit_slug="produktbudget-61100",
                position=1,
                row_no=37,
                label="Kreditaufnahmen",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=0,
            ),
            _make_amount(
                unit_slug="produktbudget-61100",
                position=2,
                row_no=40,
                label="Tilgung",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=250,
            ),
            _make_amount(
                unit_slug="produktbudget-61100",
                position=2,
                row_no=40,
                label="Tilgung",
                column_no=8,
                kind="plan",
                fiscal_year=2027,
                amount_eur=300,
            ),
            _make_amount(
                unit_slug="produktbudget-61100",
                position=3,
                row_no=43,
                is_total=True,
                label="Saldo Finanzierungstaetigkeit",
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=-250,
            ),
            _make_amount(
                unit_slug="produktbudget-61100",
                position=3,
                row_no=43,
                is_total=True,
                label="Saldo Finanzierungstaetigkeit",
                column_no=8,
                kind="plan",
                fiscal_year=2027,
                amount_eur=-300,
            ),
        ]
    )

    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-17.4",
            released_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Haushaltsplan 2026",
                official_url="https://example.invalid/plan_2026.pdf",
                sha256=sha,
                pages=5,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=6,
                held_back=0,
            ),
        ),
        units=units,
        amounts=tuple(amounts),
        profile=SCHLESWIG_HOLSTEIN,
    )

    validator = load_contract_validator(haushalt_openapi_spec)
    task = get_lens(rel, ars, 2026, "task")
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/task", task)
    _assert_financial_kinds_identity(task["nodes"], rel, 2026)

    by_id = {n["id"]: n for n in task["nodes"]}
    # Root preserves printed order: 2026 (col 6), commitment (col 7), 2027 (max col 8).
    assert [(f["fiscal_year"], f["role"]) for f in by_id["root"]["financial"]] == [
        (2026, "plan"),
        (None, "commitment"),
        (2027, "planning"),
    ]
    # Printed 0 borrowing in 2026 is preserved as 0 (not None), blank in commitment/2027 is None.
    assert [f["borrowing"] for f in by_id["root"]["financial"]] == [0, None, None]
    assert [f["repayment"] for f in by_id["root"]["financial"]] == [250, None, 300]
    # Unreferenced row 44 excluded.
    assert all(k["row"] != 44 for k in by_id["root"]["financial_kinds"])
    # Commitment-only unit (part=2) carries its single commitment column.
    assert [(f["fiscal_year"], f["role"]) for f in by_id["produktbudget-11120"]["financial"]] == [
        (None, "commitment")
    ]
    assert by_id["produktbudget-11120"]["financial"][0]["investing_out"] == 500

    # Mutating returned financial/financial_kinds does not leak into subsequent calls.
    snapshot = copy.deepcopy(task)
    task["nodes"][0]["financial"][0]["investing_out"] = 999_999
    task["nodes"][0]["financial_kinds"][0]["amounts"][0] = 999_999
    assert get_lens(rel, ars, 2026, "task") == snapshot

    # Unsupported statement names are rejected cleanly.
    bad_stmt: Any = "other"
    with pytest.raises(ValueError, match="Unsupported statement"):
        form_kinds(statement=bad_stmt, profile=SCHLESWIG_HOLSTEIN)
    with pytest.raises(ValueError, match="Unsupported statement"):
        unit_kinds([], statement=bad_stmt, profile=SCHLESWIG_HOLSTEIN)
    with pytest.raises(ValueError, match="Unsupported statement"):
        attach_kinds(
            [], [], ars=ars, plan_year=2026, statement=bad_stmt, profile=SCHLESWIG_HOLSTEIN
        )


def test_task_lens_includes_container_financial_plan_and_agrees_with_department_root(
    haushalt_openapi_spec: Path,
) -> None:
    """H1 scenario 2: a container printing the sole financial plan of its subtree reaches task root."""
    base = _build_financial_release()
    ars = base.release.ars
    # Remove produktbudget-55101's financial plan so container budgetgruppe-500 is the financial leaf.
    trimmed_amounts = tuple(
        row
        for row in base.amounts
        if not (row.unit_slug == "produktbudget-55101" and row.statement == "financial")
    )
    rel = replace(base, amounts=trimmed_amounts)
    validator = load_contract_validator(haushalt_openapi_spec)

    dept = get_lens(rel, ars, 2026, "department")
    task = get_lens(rel, ars, 2026, "task")
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/department", dept)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/task", task)

    dept_by_id = {n["id"]: n for n in dept["nodes"]}
    task_by_id = {n["id"]: n for n in task["nodes"]}

    # Both roots must agree on financial and financial_kinds.
    assert task_by_id["root"]["financial"] == dept_by_id["root"]["financial"]
    assert task_by_id["root"]["financial_kinds"] == dept_by_id["root"]["financial_kinds"]

    # Container budgetgruppe-500's financial plan lands on group-5-5-1 and area-5,
    # while unit produktbudget-55101 (no financial plan of its own) stays empty.
    assert task_by_id["produktbudget-55101"]["financial"] == []
    assert task_by_id["produktbudget-55101"]["financial_kinds"] == []
    assert task_by_id["group-5-5-1"]["financial"] == dept_by_id["budgetgruppe-500"]["financial"]
    assert task_by_id["area-5"]["financial"] == dept_by_id["budgetgruppe-500"]["financial"]
    assert (
        task_by_id["area-5"]["financial_kinds"] == dept_by_id["budgetgruppe-500"]["financial_kinds"]
    )

    # Task-lens node set is unchanged (no synthetic unit node added for budgetgruppe-500).
    assert "budgetgruppe-500" not in task_by_id


def test_task_lens_handles_financial_child_under_result_leaf_and_unmatched_area(
    haushalt_openapi_spec: Path,
) -> None:
    """H1 edge cases: financial-only child under a result leaf is not double-counted; unmatched area reaches root."""
    base = _build_financial_release()
    ars = base.release.ars

    # 1. Add a financial-only child under result leaf produktbudget-11110 (which ALSO prints a
    #    financial plan) so the child becomes the financial leaf and 11110 must not be double-counted.
    # 2. Add a financial-only unit in area 4 (no area-4 node exists in task lens).
    # 3. Add a codeless financial-only unit (no unassigned node exists in task lens).
    extra_units = (
        UnitRow(
            2026,
            "finanz-11110-sub",
            "Produktbudget",
            "11110s",
            "1.1.1.10",
            "Steuerung Investition",
            "produktbudget-11110",
        ),
        UnitRow(
            2026,
            "finanz-41101",
            "Produktbudget",
            "41101",
            "4.1.1.01",
            "Kultur Investition",
            None,
        ),
        UnitRow(
            2026,
            "finanz-999",
            "Sonderbudget",
            "999",
            None,
            "Sonderinvestition",
            None,
        ),
    )
    extra_amounts = (
        *_full_financial_table_amounts(unit_slug="finanz-11110-sub", base=7),
        *_full_financial_table_amounts(unit_slug="finanz-41101", base=13),
        *_full_financial_table_amounts(unit_slug="finanz-999", base=17),
    )
    rel = replace(
        base,
        units=(*base.units, *extra_units),
        amounts=(*base.amounts, *extra_amounts),
    )
    validator = load_contract_validator(haushalt_openapi_spec)

    dept = get_lens(rel, ars, 2026, "department")
    task = get_lens(rel, ars, 2026, "task")
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/department", dept)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/task", task)

    dept_by_id = {n["id"]: n for n in dept["nodes"]}
    task_by_id = {n["id"]: n for n in task["nodes"]}

    # Unit 11110 still shows its own printed financial table (base 10) in both lenses.
    assert (
        task_by_id["produktbudget-11110"]["financial"]
        == (dept_by_id["produktbudget-11110"]["financial"])
    )
    # Roots agree in every column (finanz-11110-sub replaces 11110 as leaf, no double counting;
    # finanz-41101 and finanz-999 both reach root).
    assert task_by_id["root"]["financial"] == dept_by_id["root"]["financial"]
    assert task_by_id["root"]["financial_kinds"] == dept_by_id["root"]["financial_kinds"]


def test_shifted_layouts_preserve_base_result_plan_and_keep_financial_columns(
    haushalt_openapi_spec: Path,
) -> None:
    """M1: result-plan columns/totals/figures/kinds stay byte-identical to base on shifted layouts."""
    ars = "999990000000"
    sha = "a" * 64
    units = (
        UnitRow(2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt A", None),
        UnitRow(2026, "produktbudget-11120", "Produktbudget", "11120", "1.1.1.20", "Amt B", None),
    )

    def _rows_for(
        slug: str,
        cols: tuple[tuple[int, str, int], ...],
    ) -> list[AmountRow]:
        out: list[AmountRow] = []
        for col_no, kind, fy in cols:
            for pos, (row_no, is_total, val) in enumerate(
                ((1, False, 100), (10, True, 100), (11, False, 60), (18, True, 60), (26, True, 40)),
                start=1,
            ):
                out.append(
                    _make_amount(
                        unit_slug=slug,
                        statement="result",
                        position=pos,
                        row_no=row_no,
                        is_total=is_total,
                        label=f"Ergebnis {row_no}",
                        column_no=col_no,
                        kind=kind,
                        fiscal_year=fy,
                        amount_eur=val,
                    )
                )
            for pos, (row_no, is_total, val) in enumerate(
                ((1, False, 100), (9, True, 100), (17, True, 100), (36, True, 100)),
                start=1,
            ):
                out.append(
                    _make_amount(
                        unit_slug=slug,
                        statement="financial",
                        position=pos,
                        row_no=row_no,
                        is_total=is_total,
                        label=f"Finanz {row_no}",
                        column_no=col_no,
                        kind=kind,
                        fiscal_year=fy,
                        amount_eur=val,
                    )
                )
        return out

    # Unit A omits 2025 so 2026 sits at col 5; Unit B prints 2024 (4), 2025 (5), 2026 (6).
    amounts = (
        *_rows_for("produktbudget-11110", ((4, "result", 2024), (5, "plan", 2026))),
        *_rows_for(
            "produktbudget-11120",
            ((4, "result", 2024), (5, "plan", 2025), (6, "plan", 2026)),
        ),
    )
    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-17.4",
            released_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Haushaltsplan 2026",
                official_url="https://example.invalid/plan_2026.pdf",
                sha256=sha,
                pages=4,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=4,
                held_back=0,
            ),
        ),
        units=units,
        amounts=amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )

    validator = load_contract_validator(haushalt_openapi_spec)
    plan = get_plan(rel, ars, 2026)
    tree = get_lens(rel, ars, 2026, "task")
    validator.validate("getPlan", f"/v1/budget/{ars}/plans/2026", plan)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/task", tree)
    root = tree["nodes"][0]

    # Result plan preserves the base first-seen-by-column_no rule (Requirement 3, Plan.totals out of scope).
    assert [(c["column"], c["fiscal_year"], c["role"]) for c in plan["columns"]] == [
        (4, 2024, "actual"),
        (5, 2026, "plan"),
        (6, 2026, "plan"),
    ]
    assert [(t["fiscal_year"], t["role"]) for t in plan["totals"]] == [
        (2024, "actual"),
        (2026, "plan"),
    ]
    assert [(f["fiscal_year"], f["role"]) for f in root["figures"]] == [
        (2024, "actual"),
        (2026, "plan"),
    ]
    assert [len(k["amounts"]) for k in root["kinds"]] == [2, 2]

    # Financial plan uses per-key max column_no so shifted layouts keep every column in printed order.
    assert [(f["fiscal_year"], f["role"]) for f in root["financial"]] == [
        (2024, "actual"),
        (2025, "previous_plan"),
        (2026, "plan"),
    ]


def test_unheaded_financing_items_below_row_36_populate_borrowing_and_repayment(
    haushalt_openapi_spec: Path,
) -> None:
    """Unheaded 7-digit financing accounts below row 36 populate borrowing, repayment and kinds.

    Covers both layouts seen in real municipal plans:
    - a two-part unit whose ``part=1`` summary ends at row 36 and whose ``part=2``
      detailed table prints financing accounts directly below row 36;
    - a single-part unit with no loans (keeps ``None``);
    - a parent department printing five-digit product items below row 36 (ignored,
      not mistaken for financing accounts).
    """
    ars = "999990000000"
    sha = "e" * 64
    units = (
        UnitRow(
            2026, "sachbereich-9", "Sachbereich", "9", None, "Allgemeine Finanzwirtschaft", None
        ),
        UnitRow(
            2026,
            "produktbudget-900101",
            "Produktbudget",
            "900101",
            "6.1.1.00",
            "Steuern und Zuweisungen",
            "sachbereich-9",
        ),
        UnitRow(
            2026,
            "produktbudget-900201",
            "Produktbudget",
            "900201",
            "6.1.2.00",
            "Sonstige allgemeine Finanzwirtschaft",
            "sachbereich-9",
        ),
    )

    cols = (
        (4, "result", 2024),
        (5, "plan", 2025),
        (6, "plan", 2026),
        (7, "commitment", None),
        (8, "plan", 2027),
    )
    amounts: list[AmountRow] = []

    # Minimal result plans on both leaves and the department parent.
    for slug, inc, exp in (
        ("sachbereich-9", 1_000_000, 100_000),
        ("produktbudget-900101", 900_000, 50_000),
        ("produktbudget-900201", 100_000, 50_000),
    ):
        amounts.extend(
            _minimal_result_table(
                unit_slug=slug,
                income=inc,
                expenses=exp,
            )
        )

    # Department parent: financial rows 1..36 plus five-digit product items below row 36.
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="sachbereich-9",
            base=10,
            cols=cols,
            include_financing=False,
        )
    )
    for pos, amt_2026 in ((101, 500_000), (102, 200_000)):
        for col_no, kind, fy in cols:
            amounts.append(
                _make_amount(
                    unit_slug="sachbereich-9",
                    part=1,
                    position=pos,
                    row_no=36,
                    item_no="61200",
                    breakdown=False,
                    is_total=False,
                    label="Sonstige allgemeine Finanzwirtschaft",
                    column_no=col_no,
                    kind=kind,
                    fiscal_year=fy,
                    amount_eur=amt_2026 if fy == 2026 else 0,
                )
            )

    # Tax product (no loans): rows 1..36 only.
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-900101",
            base=20,
            cols=cols,
            include_financing=False,
        )
    )

    # General finance product: part=1 summary (rows 1..36, no items) + part=2 detailed
    # (rows 1..36 + financing accounts directly below row 36 with breakdown=False).
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-900201",
            part=1,
            base=30,
            cols=cols,
            include_financing=False,
        )
    )
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-900201",
            part=2,
            base=30,
            cols=cols,
            include_financing=False,
        )
    )
    extra_items = (
        (
            "6927000",
            "Kreditaufnahme Investitionen",
            {4: 3_000, 5: 4_000, 6: 14_000, 7: 0, 8: 20_000},
        ),
        ("6937000", "Aufnahme Kassenkredite", {4: 1_500, 5: 0}),
        ("7922000", "Tilgung Kreis/Gem.", {4: 600, 5: 700, 6: 700, 7: 0, 8: 700}),
        ("7926000", "Tilgung sonst. oeff. Bereich", {4: 1_000, 5: 1_100, 6: 1_200, 7: 0, 8: 1_200}),
        ("7927000", "Tilgung Kreditinstitute", {4: 9_000, 5: 9_500, 6: 15_000, 7: 0, 8: 21_000}),
        ("7937000", "Tilgung Kassenkredite", {4: 1_500, 5: 0, 6: 0, 7: 0, 8: 0}),
    )
    for pos, (item_no, label, by_col) in enumerate(extra_items, start=101):
        for col_no, kind, fy in cols:
            if col_no not in by_col:
                continue
            amounts.append(
                _make_amount(
                    unit_slug="produktbudget-900201",
                    part=2,
                    position=pos,
                    row_no=36,
                    item_no=item_no,
                    breakdown=False,
                    is_total=False,
                    label=label,
                    column_no=col_no,
                    kind=kind,
                    fiscal_year=fy,
                    amount_eur=by_col[col_no],
                )
            )

    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-18.1",
            released_at=datetime(2026, 12, 18, 9, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Haushaltsplan 2026",
                official_url="https://example.invalid/plan_2026.pdf",
                sha256=sha,
                pages=10,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=7,
                held_back=0,
            ),
        ),
        units=units,
        amounts=tuple(amounts),
        profile=SCHLESWIG_HOLSTEIN,
    )

    validator = load_contract_validator(haushalt_openapi_spec)
    for lens in ("task", "department"):
        tree = get_lens(rel, ars, 2026, lens)
        validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/{lens}", tree)
        by_id = {node["id"]: node for node in tree["nodes"]}

        # General finance unit and root carry summed borrowing (692) and repayment (all 792).
        for node_id in ("produktbudget-900201", "root"):
            fin = by_id[node_id]["financial"]
            fin_2026 = next(f for f in fin if f["fiscal_year"] == 2026 and f["role"] == "plan")
            assert fin_2026["borrowing"] == 14_000
            assert fin_2026["repayment"] == 700 + 1_200 + 15_000
            fin_2024 = next(f for f in fin if f["fiscal_year"] == 2024 and f["role"] == "actual")
            assert fin_2024["borrowing"] == 3_000
            assert fin_2024["repayment"] == 600 + 1_000 + 9_000

            kinds_by_row = {k["row"]: k for k in by_id[node_id]["financial_kinds"]}
            assert kinds_by_row[37]["amounts"] == [3_000, 4_000, 14_000, 0, 20_000]
            assert kinds_by_row[39]["amounts"] == [1_500, 0, None, None, None]
            assert kinds_by_row[40]["amounts"] == [10_600, 11_300, 16_900, 0, 22_900]
            assert kinds_by_row[42]["amounts"] == [1_500, 0, 0, 0, 0]
            assert (kinds_by_row[37]["sign"], kinds_by_row[37]["feeds"]) == (1, 43)
            assert (kinds_by_row[40]["sign"], kinds_by_row[40]["feeds"]) == (-1, 43)

        # Sibling product without loans keeps None.
        for col in by_id["produktbudget-900101"]["financial"]:
            assert col["borrowing"] is None
            assert col["repayment"] is None
        assert not any(k["row"] >= 37 for k in by_id["produktbudget-900101"]["financial_kinds"])

    # Department parent with five-digit product items below row 36 keeps None.
    dept_by_id = {node["id"]: node for node in get_lens(rel, ars, 2026, "department")["nodes"]}
    for col in dept_by_id["sachbereich-9"]["financial"]:
        assert col["borrowing"] is None
        assert col["repayment"] is None

    # Task lens rolls up borrowing and repayment to group-6-1-2 and area-6, not group-6-1-1.
    task_by_id = {node["id"]: node for node in get_lens(rel, ars, 2026, "task")["nodes"]}
    for node_id in ("group-6-1-2", "area-6"):
        fin_2026 = next(
            f
            for f in task_by_id[node_id]["financial"]
            if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert fin_2026["borrowing"] == 14_000
        assert fin_2026["repayment"] == 16_900
    for col in task_by_id["group-6-1-1"]["financial"]:
        assert col["borrowing"] is None
        assert col["repayment"] is None


def test_single_part_detailed_unheaded_financing_items_and_explicit_part2_rows() -> None:
    """Both single-part detailed extra items (2024 layout) and explicit rows in part=2 work."""
    ars = "999990000000"
    sha = "f" * 64
    cols = ((4, "result", 2024), (5, "plan", 2025), (6, "plan", 2026))
    units = (
        UnitRow(
            2026, "produktbudget-61201", "Produktbudget", "61201", "6.1.2.01", "Darlehen A", None
        ),
        UnitRow(
            2026, "produktbudget-61202", "Produktbudget", "61202", "6.1.2.02", "Darlehen B", None
        ),
    )

    amounts: list[AmountRow] = []
    for slug in ("produktbudget-61201", "produktbudget-61202"):
        amounts.extend(_minimal_result_table(unit_slug=slug, income=100, expenses=50))

    # Unit 61201: single part (part=1 detailed) with unheaded financing accounts below row 36.
    amounts.extend(
        _full_financial_table_amounts(unit_slug="produktbudget-61201", part=1, base=10, cols=cols)
    )
    for pos, item_no, val_2026 in ((101, "6927000", 5_000), (102, "7927000", 1_200)):
        for col_no, kind, fy in cols:
            amounts.append(
                _make_amount(
                    unit_slug="produktbudget-61201",
                    part=1,
                    position=pos,
                    row_no=36,
                    item_no=item_no,
                    breakdown=False,
                    label=f"Konto {item_no}",
                    column_no=col_no,
                    kind=kind,
                    fiscal_year=fy,
                    amount_eur=val_2026 if fy == 2026 else 100,
                )
            )

    # Unit 61202: part=1 ends at row 36, part=2 prints explicit rows 37..43.
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-61202", part=1, base=20, cols=cols, include_financing=False
        )
    )
    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produktbudget-61202", part=2, base=20, cols=cols, include_financing=True
        )
    )

    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-18.1",
            released_at=datetime(2026, 12, 18, 9, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Haushaltsplan 2026",
                official_url="https://example.invalid/plan_2026.pdf",
                sha256=sha,
                pages=4,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=5,
                held_back=0,
            ),
        ),
        units=units,
        amounts=tuple(amounts),
        profile=SCHLESWIG_HOLSTEIN,
    )

    by_id = {node["id"]: node for node in get_lens(rel, ars, 2026, "department")["nodes"]}
    f1 = next(f for f in by_id["produktbudget-61201"]["financial"] if f["fiscal_year"] == 2026)
    assert (f1["borrowing"], f1["repayment"]) == (5_000, 1_200)

    f2 = next(f for f in by_id["produktbudget-61202"]["financial"] if f["fiscal_year"] == 2026)
    assert (f2["borrowing"], f2["repayment"]) == (20 * 37 + 6, 20 * 40 + 6)

    f_root = next(f for f in by_id["root"]["financial"] if f["fiscal_year"] == 2026)
    assert f_root["borrowing"] == 5_000 + (20 * 37 + 6)
    assert f_root["repayment"] == 1_200 + (20 * 40 + 6)


def test_branch_unit_with_financial_child_matches_across_task_and_department_lenses() -> None:
    """Req 7: a branch unit whose child carries the financial plan answers identical figures in both lenses."""
    ars = "999990000000"
    sha = "a" * 64
    cols: tuple[tuple[int, str, int | None], ...] = (
        (1, "result", 2022),
        (2, "plan", 2023),
        (3, "plan", 2024),
    )
    units = (
        UnitRow(2024, "bereich-6", "Sachbereich", "6", None, "Allgemeine Finanzen", None),
        UnitRow(
            2024,
            "gruppe-6101",
            "Budgetgruppe",
            "6101",
            "6.1.1",
            "Allgemeine Finanzwirtschaft",
            "bereich-6",
        ),
        UnitRow(
            2024,
            "produkt-610101",
            "Produktbudget",
            "610101",
            "6.1.1.00",
            "Steuern und Kredite",
            "gruppe-6101",
        ),
    )
    amounts: list[AmountRow] = []
    # Branch unit carries the result table (so it is a result leaf in the task lens),
    # while its child unit carries the sole financial plan (no result table of its own).
    for row_no, is_total, label, val in (
        (1, False, "Steuern", 400_000),
        (10, True, "Ordentliche Ertraege", 400_000),
        (11, False, "Personalaufwendungen", 100_000),
        (18, True, "Ordentliche Aufwendungen", 100_000),
        (26, True, "Jahresergebnis", 300_000),
    ):
        for col_no, kind, fy in cols:
            amounts.append(
                AmountRow(
                    ars=ars,
                    plan_year=2024,
                    statement="result",
                    unit_slug="gruppe-6101",
                    part=1,
                    position=row_no,
                    row_no=row_no,
                    item_no=None,
                    breakdown=None,
                    is_total=is_total,
                    account_groups=(),
                    label=label,
                    column_no=col_no,
                    kind=kind,
                    fiscal_year=fy,
                    amount_eur=val,
                    check_status="exact",
                    document_sha256=sha,
                    page=10,
                )
            )

    amounts.extend(
        _full_financial_table_amounts(
            unit_slug="produkt-610101",
            part=1,
            base=100,
            cols=cols,
            include_financing=True,
            plan_year=2024,
        )
    )

    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-25.1",
            released_at=datetime(2026, 12, 25, 9, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
        ),
        documents=(
            DocumentRow(
                plan_year=2024,
                kind="budget_plan",
                title="Haushaltsplan 2024",
                official_url="https://example.invalid/plan_2024.pdf",
                sha256=sha,
                pages=20,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=2,
                held_back=0,
            ),
        ),
        units=units,
        amounts=tuple(amounts),
        profile=SCHLESWIG_HOLSTEIN,
    )

    task_by_id = {n["id"]: n for n in get_lens(rel, ars, 2024, "task")["nodes"]}
    dept_by_id = {n["id"]: n for n in get_lens(rel, ars, 2024, "department")["nodes"]}

    assert "gruppe-6101" in task_by_id
    assert "gruppe-6101" in dept_by_id
    assert len(dept_by_id["gruppe-6101"]["financial"]) == len(cols)
    assert task_by_id["gruppe-6101"]["financial"] == dept_by_id["gruppe-6101"]["financial"]
    assert (
        task_by_id["gruppe-6101"]["financial_kinds"] == dept_by_id["gruppe-6101"]["financial_kinds"]
    )
    # Group, area, and root agree with department root (no double counting).
    assert task_by_id["group-6-1-1"]["financial"] == dept_by_id["gruppe-6101"]["financial"]
    assert task_by_id["root"]["financial"] == dept_by_id["root"]["financial"]


def test_lens_unit_agreement_check_refuses_disagreement_and_missing_or_stale_stored_rows(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Req 7: release-time check refuses any cross-lens disagreement; freeze refuses missing/stale rows."""
    from haushalt.answers import (
        LensUnitCheckRow,
        ProblemError,
        verify_plan_lens_unit_agreement,
    )

    ars = sample_release.release.ars
    task_nodes = copy.deepcopy(get_lens(sample_release, ars, 2026, "task")["nodes"])
    dept_nodes = copy.deepcopy(get_lens(sample_release, ars, 2026, "department")["nodes"])

    # Clean release agrees across both lenses.
    check_row = verify_plan_lens_unit_agreement(task_nodes, dept_nodes, ars=ars, plan_year=2026)
    assert check_row.status == "ok"
    assert check_row.shared_unit_count > 0

    # Tampering one shared unit's financial figures in the task lens refuses release.
    tampered_task = copy.deepcopy(task_nodes)
    unit_node = next(n for n in tampered_task if n["id"] == "produktbudget-11110")
    unit_node["financial"] = []
    with pytest.raises(ValueError, match="produktbudget-11110"):
        verify_plan_lens_unit_agreement(tampered_task, dept_nodes, ars=ars, plan_year=2026)

    # Missing stored check aborts get_lens(require_stored_checks=True) and freeze_release.
    missing = replace(sample_release, lens_unit_checks=())
    with pytest.raises(ProblemError) as exc_missing:
        get_lens(missing, ars, 2026, "task", require_stored_checks=True)
    assert exc_missing.value.code == "missing_lens_unit_checks"
    assert "release and freeze" in exc_missing.value.detail

    out_dir = tmp_path / "should_not_exist"
    with pytest.raises(ProblemError) as exc_freeze_missing:
        freeze_release(missing, out_dir, spec_path=haushalt_openapi_spec)
    assert exc_freeze_missing.value.code == "missing_lens_unit_checks"
    assert not out_dir.exists()

    # Stale stored check aborts get_lens(require_stored_checks=True) and freeze_release.
    stale_row = LensUnitCheckRow(
        ars=ars,
        plan_year=2026,
        status="ok",
        shared_unit_count=999,
        financial_unit_count=0,
    )
    stale = replace(
        sample_release,
        lens_unit_checks=tuple(
            stale_row if c.plan_year == 2026 else c for c in sample_release.lens_unit_checks
        ),
    )
    with pytest.raises(ProblemError) as exc_stale:
        get_lens(stale, ars, 2026, "task", require_stored_checks=True)
    assert exc_stale.value.code == "stale_lens_unit_checks"
    assert "release and freeze" in exc_stale.value.detail
