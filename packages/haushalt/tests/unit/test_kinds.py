"""Unit tests for ``haushalt.kinds`` and ``get_lens`` kind breakdowns."""

from __future__ import annotations

import copy
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from budget_pdf.forms import RULES, Rule
from haushalt.answers import (
    AmountRow,
    DocumentRow,
    PublishedRelease,
    ReleaseRow,
    UnitRow,
    get_budget,
    get_lens,
    get_plan,
    get_unit,
    list_budgets,
    list_documents,
)
from haushalt.freeze import build_frozen_answers, load_contract_validator
from haushalt.kinds import KindSpec, attach_kinds, form_kinds, sum_kinds, unit_kinds

pytestmark = pytest.mark.unit


def _make_amount(
    *,
    unit_slug: str = "produktbudget-11110",
    statement: str = "result",
    part: int = 1,
    position: int = 1,
    row_no: int = 1,
    item_no: str | None = None,
    breakdown: bool | None = None,
    is_total: bool = False,
    label: str = "Steuern und aehnliche Abgaben",
    column_no: int = 3,
    kind: str = "plan",
    fiscal_year: int | None = 2026,
    amount_eur: int = 100,
    plan_year: int = 2026,
    check_status: str = "exact",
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
        document_sha256="a" * 64,
        page=1,
    )


def _full_result_table_amounts(
    *,
    unit_slug: str,
    plan_year: int = 2026,
    base: int = 10,
    check_status: str = "exact",
    label_overrides: dict[int, str] | None = None,
    blank_cells: set[tuple[int, int]] | None = None,
    total_offsets: dict[int, int] | None = None,
) -> list[AmountRow]:
    """Build a full 26-row result table across two fiscal-year columns."""
    cols = (
        (1, "result", plan_year - 2),
        (3, "plan", plan_year),
    )
    blanks = blank_cells or set()
    labels = label_overrides or {}
    offsets = total_offsets or {}
    rules = RULES["result"]
    total_rows = {rule.total for rule in rules}

    # Populate every non-total row (1..26 minus totals, including row 17).
    values: dict[int, dict[int, int | None]] = {}
    for row_no in range(1, max(total_rows) + 1):
        if row_no in total_rows:
            continue
        values[row_no] = {}
        for col_no, _kind, _fy in cols:
            if (row_no, col_no) in blanks:
                values[row_no][col_no] = None
            else:
                values[row_no][col_no] = base * row_no + col_no

    # Compute totals from RULES["result"], applying optional rounding/broken offsets.
    for rule in rules:
        values[rule.total] = {}
        for col_no, _kind, _fy in cols:
            plus_sum = sum(values[n][col_no] or 0 for n in rule.plus)
            minus_sum = sum(values[n][col_no] or 0 for n in rule.minus)
            values[rule.total][col_no] = plus_sum - minus_sum + offsets.get(rule.total, 0)

    out: list[AmountRow] = []
    position = 0
    for row_no in sorted(values):
        position += 1
        row_label = labels.get(row_no, f"Zeile {row_no}")
        for col_no, col_kind, fy in cols:
            amt = values[row_no][col_no]
            if amt is None:
                continue
            out.append(
                _make_amount(
                    unit_slug=unit_slug,
                    plan_year=plan_year,
                    position=position,
                    row_no=row_no,
                    is_total=row_no in total_rows,
                    label=row_label,
                    column_no=col_no,
                    kind=col_kind,
                    fiscal_year=fy,
                    amount_eur=amt,
                    check_status=check_status,
                )
            )
    return out


def _assert_kinds_identity(
    nodes: list[dict[str, Any]],
    release: PublishedRelease,
    plan_year: int,
) -> None:
    """Assert requirement 2's identity on every node and every column of a lens tree."""
    income_row = RULES["result"][0].total
    expenses_row = RULES["result"][1].total

    # Collect each unit's first result table check status and printed kind rows per column.
    result_parts: dict[str, dict[int, list[AmountRow]]] = defaultdict(lambda: defaultdict(list))
    for amt in release.amounts:
        if (
            amt.ars == release.release.ars
            and amt.plan_year == plan_year
            and amt.statement == "result"
        ):
            result_parts[amt.unit_slug][amt.part].append(amt)

    first_table_check: dict[str, str] = {}
    for slug, parts in result_parts.items():
        first_rows = parts[min(parts)]
        first_table_check[slug] = first_rows[0].check_status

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

    for node in nodes:
        figures = node["figures"]
        kinds = node["kinds"]
        if not figures:
            assert kinds == []
            continue

        for entry in kinds:
            assert len(entry["amounts"]) == len(figures)

        unit = node["unit"]
        slug = unit["slug"] if node["kind"] == "unit" and unit is not None else None
        if slug is not None and slug in first_table_check:
            contributing_slugs = [slug]
        else:
            contributing_slugs = _descendant_leaf_slugs(node["id"])

        all_exact = bool(contributing_slugs) and all(
            first_table_check[s] == "exact" for s in contributing_slugs
        )
        leaf_col_index: dict[str, dict[tuple[int, str], int]] = {
            s: {
                (entry["fiscal_year"], entry["role"]): idx
                for idx, entry in enumerate(nodes_by_id[s]["figures"])
            }
            for s in contributing_slugs
        }

        for col_idx, fig in enumerate(figures):
            col_key = (fig["fiscal_year"], fig["role"])
            inc_sum = sum(
                k["amounts"][col_idx]
                for k in kinds
                if k["feeds"] == income_row and k["amounts"][col_idx] is not None
            )
            exp_sum = sum(
                k["amounts"][col_idx]
                for k in kinds
                if k["feeds"] == expenses_row and k["amounts"][col_idx] is not None
            )
            res_sum = sum(
                k["sign"] * k["amounts"][col_idx]
                for k in kinds
                if k["amounts"][col_idx] is not None
            )

            inc_cells = 0
            exp_cells = 0
            all_cells = 0
            for s in contributing_slugs:
                s_col = leaf_col_index[s].get(col_key)
                if s_col is None:
                    continue
                for k in nodes_by_id[s]["kinds"]:
                    if k["amounts"][s_col] is None:
                        continue
                    all_cells += 1
                    if k["feeds"] == income_row:
                        inc_cells += 1
                    elif k["feeds"] == expenses_row:
                        exp_cells += 1

            if fig["income"] is not None:
                inc_tol = 0.0 if all_exact else 0.5 * inc_cells
                assert abs(inc_sum - fig["income"]) <= inc_tol, (
                    f"{node['id']} col {col_idx}: income kinds sum {inc_sum} != {fig['income']}"
                )
            if fig["expenses"] is not None:
                exp_tol = 0.0 if all_exact else 0.5 * exp_cells
                assert abs(exp_sum - fig["expenses"]) <= exp_tol, (
                    f"{node['id']} col {col_idx}: expenses kinds sum {exp_sum} != {fig['expenses']}"
                )
            if fig["result"] is not None:
                res_tol = 0.0 if all_exact else 0.5 * all_cells
                assert abs(res_sum - fig["result"]) <= res_tol, (
                    f"{node['id']} col {col_idx}: signed kinds sum {res_sum} != {fig['result']}"
                )


def test_form_kinds_pins_result_form_values() -> None:
    specs = form_kinds()
    expected = (
        *(KindSpec(row=r, sign=1, feeds=10) for r in range(1, 10)),
        *(KindSpec(row=r, sign=-1, feeds=18) for r in range(11, 17)),
        KindSpec(row=20, sign=1, feeds=22),
        KindSpec(row=21, sign=-1, feeds=22),
        KindSpec(row=24, sign=1, feeds=26),
        KindSpec(row=25, sign=-1, feeds=26),
    )
    assert specs == expected

    rows = {spec.row for spec in specs}
    assert 17 not in rows
    assert rows.isdisjoint({10, 18, 19, 22, 23, 26})


def test_form_kinds_changes_with_form_rules_including_double_subtraction() -> None:
    # Row 10 = +1 + 4 - 2; Row 20 = +5 - 10 = +5 - 1 - 4 + 2; row 3 is unreferenced.
    custom_rules = (
        Rule(10, (1, 4), (2,)),
        Rule(20, (5,), (10,)),
    )
    assert form_kinds(custom_rules) == (
        KindSpec(row=1, sign=-1, feeds=10),
        KindSpec(row=2, sign=1, feeds=10),
        KindSpec(row=4, sign=-1, feeds=10),
        KindSpec(row=5, sign=1, feeds=20),
    )

    # Passing the changed form to unit_kinds changes the derived kinds, signs and feeds.
    sample_rows = [
        _make_amount(position=1, row_no=1, label="Zeile 1", amount_eur=10),
        _make_amount(position=2, row_no=2, label="Zeile 2", amount_eur=20),
        _make_amount(position=3, row_no=3, label="Davon Zeile 3", amount_eur=5),
        _make_amount(position=4, row_no=4, label="Zeile 4", amount_eur=40),
        _make_amount(position=5, row_no=5, label="Zeile 5", amount_eur=50),
        _make_amount(position=6, row_no=10, is_total=True, label="Summe 10", amount_eur=30),
        _make_amount(position=7, row_no=20, is_total=True, label="Summe 20", amount_eur=20),
    ]
    assert unit_kinds(sample_rows, rules=custom_rules) == [
        {"row": 1, "label": "Zeile 1", "sign": -1, "feeds": 10, "amounts": [10]},
        {"row": 2, "label": "Zeile 2", "sign": 1, "feeds": 10, "amounts": [20]},
        {"row": 4, "label": "Zeile 4", "sign": -1, "feeds": 10, "amounts": [40]},
        {"row": 5, "label": "Zeile 5", "sign": 1, "feeds": 20, "amounts": [50]},
    ]


def test_form_kinds_rejects_invalid_rules_and_handles_empty() -> None:
    assert form_kinds(()) == ()

    with pytest.raises(ValueError, match="Duplicate"):
        form_kinds((Rule(10, (1,)), Rule(10, (2,))))

    with pytest.raises(ValueError, match="Cycle"):
        form_kinds((Rule(10, (20,)), Rule(20, (10,))))

    with pytest.raises(ValueError, match="more than once"):
        form_kinds((Rule(10, (1,)), Rule(20, (10, 1))))


def test_unit_kinds_uses_first_result_table_excludes_totals_items_row17_and_commitments(
    haushalt_openapi_spec: Path,
) -> None:
    rows = [
        # Out of order on purpose, spanning all four result blocks + row 17 + totals + items.
        _make_amount(
            position=10,
            row_no=25,
            label="Aufwendungen aus internen Leistungsbeziehungen",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=15,
        ),
        _make_amount(
            position=9,
            row_no=24,
            label="Ertraege aus internen Leistungsbeziehungen",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=40,
        ),
        _make_amount(
            position=8,
            row_no=21,
            label="Zinsen und aehnliche Aufwendungen",
            column_no=1,
            kind="result",
            fiscal_year=2024,
            amount_eur=7,
        ),
        _make_amount(
            position=8,
            row_no=21,
            label="Zinsen und aehnliche Aufwendungen",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=12,
        ),
        _make_amount(
            position=7,
            row_no=20,
            label="Finanzertraege",
            column_no=1,
            kind="result",
            fiscal_year=2024,
            amount_eur=3,
        ),
        _make_amount(
            position=7,
            row_no=20,
            label="Finanzertraege",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=30,
        ),
        # Row 17 ("davon Verfuegungsmittel") is not in any rule and must not appear as a kind.
        _make_amount(
            position=6,
            row_no=17,
            label="davon Verfuegungsmittel",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=9,
        ),
        _make_amount(
            position=5,
            row_no=11,
            label="Personalaufwendungen",
            column_no=1,
            kind="result",
            fiscal_year=2024,
            amount_eur=80,
        ),
        _make_amount(
            position=5,
            row_no=11,
            label="Personalaufwendungen",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=120,
        ),
        # Breakdown item under row 1 must not overwrite row 1.
        _make_amount(
            position=2,
            row_no=1,
            item_no="4012000",
            breakdown=True,
            label="Gewerbesteuer",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=999,
        ),
        _make_amount(
            position=1,
            row_no=1,
            label="Steuern und aehnliche Abgaben",
            column_no=1,
            kind="result",
            fiscal_year=2024,
            amount_eur=100,
        ),
        _make_amount(
            position=1,
            row_no=1,
            label="Steuern und aehnliche Abgaben",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=200,
        ),
        # Totals and commitment column must be excluded.
        _make_amount(
            position=3,
            row_no=10,
            is_total=True,
            label="Summe der Ertraege",
            column_no=1,
            kind="result",
            fiscal_year=2024,
            amount_eur=100,
        ),
        _make_amount(
            position=3,
            row_no=10,
            is_total=True,
            label="Summe der Ertraege",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=200,
        ),
        _make_amount(
            position=11,
            row_no=18,
            is_total=True,
            label="Summe der Aufwendungen",
            column_no=5,
            kind="commitment",
            fiscal_year=None,
            amount_eur=500,
        ),
        # Second result table (part=2) must be ignored in favour of part=1.
        _make_amount(
            part=2,
            position=1,
            row_no=1,
            label="Part 2 label",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=7777,
        ),
        # Financial table must be ignored.
        _make_amount(
            statement="financial",
            part=1,
            position=1,
            row_no=2,
            label="Finanzzeile",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=8888,
        ),
    ]

    result = unit_kinds(rows)
    assert result == [
        {
            "row": 1,
            "label": "Steuern und aehnliche Abgaben",
            "sign": 1,
            "feeds": 10,
            "amounts": [100, 200],
        },
        {
            "row": 11,
            "label": "Personalaufwendungen",
            "sign": -1,
            "feeds": 18,
            "amounts": [80, 120],
        },
        {
            "row": 20,
            "label": "Finanzertraege",
            "sign": 1,
            "feeds": 22,
            "amounts": [3, 30],
        },
        {
            "row": 21,
            "label": "Zinsen und aehnliche Aufwendungen",
            "sign": -1,
            "feeds": 22,
            "amounts": [7, 12],
        },
        {
            "row": 24,
            "label": "Ertraege aus internen Leistungsbeziehungen",
            "sign": 1,
            "feeds": 26,
            "amounts": [None, 40],
        },
        {
            "row": 25,
            "label": "Aufwendungen aus internen Leistungsbeziehungen",
            "sign": -1,
            "feeds": 26,
            "amounts": [None, 15],
        },
    ]

    validator = load_contract_validator(haushalt_openapi_spec)
    for entry in result:
        validator.validate_component("KindFigures", "/test/unit_kinds", entry)


def test_unit_kinds_blank_cell_zero_and_missing_result_table() -> None:
    # Blank cell in col 1, printed 0 in col 2, printed 50 in col 3; row 2 only in commitment col.
    rows = [
        _make_amount(
            position=1,
            row_no=1,
            label="Steuern",
            column_no=2,
            kind="plan",
            fiscal_year=2025,
            amount_eur=0,
        ),
        _make_amount(
            position=1,
            row_no=1,
            label="Steuern",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=50,
        ),
        _make_amount(
            position=2,
            row_no=2,
            label="Zuwendungen",
            column_no=5,
            kind="commitment",
            fiscal_year=None,
            amount_eur=99,
        ),
        _make_amount(
            position=3,
            row_no=10,
            is_total=True,
            label="Summe",
            column_no=1,
            kind="result",
            fiscal_year=2024,
            amount_eur=0,
        ),
    ]
    assert unit_kinds(rows) == [
        {"row": 1, "label": "Steuern", "sign": 1, "feeds": 10, "amounts": [None, 0, 50]},
    ]

    # Unit without a result table (empty or financial-only) has no kinds.
    assert unit_kinds([]) == []
    assert unit_kinds([_make_amount(statement="financial", row_no=1, amount_eur=100)]) == []
    # Result table with only commitment columns has no fiscal-year columns -> no kinds.
    assert (
        unit_kinds(
            [
                _make_amount(
                    row_no=1, column_no=5, kind="commitment", fiscal_year=None, amount_eur=10
                )
            ]
        )
        == []
    )


def test_sum_kinds_aggregates_leaves_with_blanks_zeros_and_differing_columns() -> None:
    leaf_a = [
        {"row": 1, "label": "Steuern", "sign": 1, "feeds": 10, "amounts": [100, None, 120]},
        {"row": 11, "label": "Personal", "sign": -1, "feeds": 18, "amounts": [0, None, 200]},
    ]
    leaf_b = [
        {"row": 1, "label": "Steuern", "sign": 1, "feeds": 10, "amounts": [50, None, None]},
        {"row": 13, "label": "Sachaufwand", "sign": -1, "feeds": 18, "amounts": [None, None, 75]},
    ]
    assert sum_kinds([leaf_a, leaf_b]) == [
        {"row": 1, "label": "Steuern", "sign": 1, "feeds": 10, "amounts": [150, None, 120]},
        {"row": 11, "label": "Personal", "sign": -1, "feeds": 18, "amounts": [0, None, 200]},
        {"row": 13, "label": "Sachaufwand", "sign": -1, "feeds": 18, "amounts": [None, None, 75]},
    ]

    # Leaves with different column sets align by (fiscal_year, role).
    cols_a = [(2024, "actual"), (2025, "previous_plan"), (2026, "plan")]
    cols_b = [(2025, "previous_plan"), (2026, "plan"), (2027, "planning")]
    target = [(2024, "actual"), (2025, "previous_plan"), (2026, "plan"), (2027, "planning")]
    leaf_c = [{"row": 1, "label": "Steuern", "sign": 1, "feeds": 10, "amounts": [10, 20, 30]}]
    leaf_d = [{"row": 1, "label": "Steuern", "sign": 1, "feeds": 10, "amounts": [5, 15, 25]}]
    assert sum_kinds([leaf_c, leaf_d], leaf_columns=[cols_a, cols_b], target_columns=target) == [
        {"row": 1, "label": "Steuern", "sign": 1, "feeds": 10, "amounts": [10, 25, 45, 25]},
    ]


def test_sum_kinds_picks_most_frequent_label_and_breaks_ties_deterministically() -> None:
    leaf_1 = [
        {"row": 11, "label": "Personalaufwendungen", "sign": -1, "feeds": 18, "amounts": [10]}
    ]
    leaf_2 = [{"row": 11, "label": "Personalaufwand", "sign": -1, "feeds": 18, "amounts": [20]}]
    leaf_3 = [
        {"row": 11, "label": "Personalaufwendungen", "sign": -1, "feeds": 18, "amounts": [30]}
    ]

    for order in ([leaf_1, leaf_2, leaf_3], [leaf_2, leaf_3, leaf_1], [leaf_3, leaf_1, leaf_2]):
        result = sum_kinds(order)
        assert result == [
            {"row": 11, "label": "Personalaufwendungen", "sign": -1, "feeds": 18, "amounts": [60]}
        ]

    # 1-vs-1 tie breaks deterministically regardless of leaf ordering.
    ab = sum_kinds([leaf_1, leaf_2])
    ba = sum_kinds([leaf_2, leaf_1])
    assert ab == ba
    assert ab[0]["label"] == "Personalaufwand"


def test_get_lens_attaches_kinds_satisfies_identity_and_validates_sample_release(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    ars = sample_release.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    for plan_year in (2026, 2025):
        for lens in ("task", "department"):
            tree = get_lens(sample_release, ars, plan_year, lens)
            validator.validate(
                "getLens",
                f"/v1/budget/{ars}/plans/{plan_year}/lenses/{lens}",
                tree,
            )
            for node in tree["nodes"]:
                assert "kinds" in node
            _assert_kinds_identity(tree["nodes"], sample_release, plan_year)

    # Check specific node semantics on plan 2026.
    dept_by_id = {n["id"]: n for n in get_lens(sample_release, ars, 2026, "department")["nodes"]}
    task_by_id = {n["id"]: n for n in get_lens(sample_release, ars, 2026, "task")["nodes"]}

    # Financial-only unit has no result table -> empty kinds.
    assert dept_by_id["finanz-55199"]["kinds"] == []

    # Container unit without its own result table sums its descendant leaves.
    assert dept_by_id["budgetgruppe-100"]["kinds"] == [
        {
            "row": 1,
            "label": "Steuern und aehnliche Abgaben",
            "sign": 1,
            "feeds": 10,
            "amounts": [350, 375, 400, 425],
        },
        {
            "row": 11,
            "label": "Personalaufwendungen",
            "sign": -1,
            "feeds": 18,
            "amounts": [700, 750, 950, 980],
        },
    ]

    # Root in both lenses agrees (no double-counting of budgetgruppe-500).
    assert dept_by_id["root"]["kinds"] == task_by_id["root"]["kinds"]
    assert task_by_id["group-1-1-1"]["kinds"] == dept_by_id["produktgruppe-111"]["kinds"]

    # Every other frozen operation is unchanged and validates against the contract.
    assert "kinds" not in list_budgets(sample_release)
    assert "kinds" not in get_budget(sample_release, ars)
    assert "kinds" not in list_documents(sample_release, ars)
    assert "kinds" not in get_plan(sample_release, ars, 2026)
    assert "kinds" not in get_unit(sample_release, ars, 2026, "produktbudget-11110")

    for op_id, address, payload in build_frozen_answers(sample_release):
        validator.validate(op_id, address, payload)


def test_get_lens_full_form_identity_with_blanks_differing_labels_and_rounding(
    haushalt_openapi_spec: Path,
) -> None:
    ars = "999990000000"
    sha = "a" * 64
    release_base = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-17.1",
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
                tables=3,
                held_back=0,
            ),
        ),
        units=(
            UnitRow(
                2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt A", None
            ),
            UnitRow(
                2026, "produktbudget-11120", "Produktbudget", "11120", "1.1.1.20", "Amt B", None
            ),
            UnitRow(
                2026, "produktbudget-11130", "Produktbudget", "11130", "1.1.1.30", "Amt C", None
            ),
        ),
        amounts=(),
    )

    # Three leaves in the same group: full 19-row form, row 20 blank in col 1 for all three,
    # differing labels for row 11 (2 vs 1), and one rounding table within half a euro per term.
    amounts = (
        *_full_result_table_amounts(
            unit_slug="produktbudget-11110",
            base=10,
            check_status="exact",
            label_overrides={11: "Personalaufwendungen"},
            blank_cells={(20, 1)},
        ),
        *_full_result_table_amounts(
            unit_slug="produktbudget-11120",
            base=20,
            check_status="exact",
            label_overrides={11: "Personalaufwendungen"},
            blank_cells={(20, 1)},
        ),
        *_full_result_table_amounts(
            unit_slug="produktbudget-11130",
            base=30,
            check_status="rounding",
            label_overrides={11: "Personalaufwand"},
            blank_cells={(20, 1)},
            # Within half a euro per term: 9 income rows (+4), 6 expense rows (+2), result (+2).
            total_offsets={10: 4, 18: 2, 26: 2},
        ),
    )
    rel = replace(release_base, amounts=amounts)
    validator = load_contract_validator(haushalt_openapi_spec)

    for lens in ("task", "department"):
        tree = get_lens(rel, ars, 2026, lens)
        validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/{lens}", tree)
        _assert_kinds_identity(tree["nodes"], rel, 2026)

    task_by_id = {n["id"]: n for n in get_lens(rel, ars, 2026, "task")["nodes"]}
    group_kinds = {k["row"]: k for k in task_by_id["group-1-1-1"]["kinds"]}
    assert len(group_kinds) == 19
    assert 17 not in group_kinds
    # Most frequent label wins across the three leaves (2x Personalaufwendungen vs 1x Personalaufwand).
    assert group_kinds[11]["label"] == "Personalaufwendungen"
    # Blank in col 1 for every leaf -> None in col 0, sum in col 1.
    assert group_kinds[20]["amounts"][0] is None
    assert group_kinds[20]["amounts"][1] == (10 * 20 + 3) + (20 * 20 + 3) + (30 * 20 + 3)


def test_get_lens_keeps_unadjusted_kinds_when_identity_breaks_beyond_rounding(
    haushalt_openapi_spec: Path,
) -> None:
    ars = "999990000000"
    sha = "a" * 64
    # Printed totals (row 10 and row 26) are off by +500 EUR, far beyond rounding.
    broken_amounts = tuple(
        _full_result_table_amounts(
            unit_slug="produktbudget-11110",
            base=10,
            check_status="rounding",
            total_offsets={10: 500, 26: 500},
        )
    )
    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-17.1",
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
                pages=2,
                fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
                tables=1,
                held_back=0,
            ),
        ),
        units=(
            UnitRow(
                2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt A", None
            ),
        ),
        amounts=broken_amounts,
    )

    tree = get_lens(rel, ars, 2026, "department")
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/department", tree)

    unit_node = next(n for n in tree["nodes"] if n["id"] == "produktbudget-11110")
    income_sum = sum(k["amounts"][1] for k in unit_node["kinds"] if k["feeds"] == 10)
    # Neither the kind amounts nor the printed figure were adjusted to hide the 500 EUR gap.
    assert unit_node["figures"][1]["income"] - income_sum == 500
    assert unit_node["kinds"][0]["amounts"][1] == 10 * 1 + 3


def test_identity_helper_rejects_error_beyond_half_euro_per_summed_cell() -> None:
    ars = "999990000000"
    sha = "a" * 64
    base_release = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-17.1",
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
                tables=3,
                held_back=0,
            ),
        ),
        units=(
            UnitRow(
                2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt A", None
            ),
            UnitRow(
                2026, "produktbudget-11120", "Produktbudget", "11120", "1.1.1.20", "Amt B", None
            ),
            UnitRow(
                2026, "produktbudget-11130", "Produktbudget", "11130", "1.1.1.30", "Amt C", None
            ),
        ),
        amounts=(),
    )

    # 3 leaves x 9 income kinds = 27 summed leaf cells -> tight bound is 13.5 EUR.
    # Each leaf stays within its own 4.5 EUR bound (+4 EUR), then we nudge the group node by +2
    # to create a 14 EUR group-level discrepancy that must fail.
    dense_amounts = (
        *_full_result_table_amounts(
            unit_slug="produktbudget-11110",
            base=10,
            check_status="rounding",
            total_offsets={10: 4, 26: 4},
        ),
        *_full_result_table_amounts(
            unit_slug="produktbudget-11120",
            base=20,
            check_status="rounding",
            total_offsets={10: 4, 26: 4},
        ),
        *_full_result_table_amounts(
            unit_slug="produktbudget-11130",
            base=30,
            check_status="rounding",
            total_offsets={10: 4, 26: 4},
        ),
    )
    dense_rel = replace(base_release, amounts=dense_amounts)
    dense_nodes = get_lens(dense_rel, ars, 2026, "task")["nodes"]
    group_node = next(n for n in dense_nodes if n["id"] == "group-1-1-1")
    group_node["figures"][1]["income"] += 2
    with pytest.raises(AssertionError, match="income kinds sum"):
        _assert_kinds_identity(dense_nodes, dense_rel, 2026)

    # Sparse group: leaf A prints only row 1 in col 3 (rows 2..9 blank -> 1 income cell),
    # leaf B prints all 9 income rows (9 cells) -> 10 summed cells -> bound is 5.0 EUR.
    # A 6 EUR discrepancy on the group node must fail.
    sparse_rel = replace(
        base_release,
        units=base_release.units[:2],
        amounts=(
            *_full_result_table_amounts(
                unit_slug="produktbudget-11110",
                base=10,
                check_status="exact",
                blank_cells={(r, 3) for r in range(2, 10)},
            ),
            *_full_result_table_amounts(
                unit_slug="produktbudget-11120",
                base=20,
                check_status="rounding",
                total_offsets={10: 4, 26: 4},
            ),
        ),
    )
    sparse_nodes = get_lens(sparse_rel, ars, 2026, "task")["nodes"]
    sparse_group = next(n for n in sparse_nodes if n["id"] == "group-1-1-1")
    sparse_group["figures"][1]["income"] += 2
    with pytest.raises(AssertionError, match="income kinds sum"):
        _assert_kinds_identity(sparse_nodes, sparse_rel, 2026)


def test_attach_kinds_is_pure_and_does_not_mutate_input_nodes() -> None:
    nodes: list[dict[str, Any]] = [
        {
            "id": "root",
            "parent": None,
            "kind": "root",
            "label": "Musterstadt",
            "code": None,
            "unit": None,
            "figures": [
                {"fiscal_year": 2026, "role": "plan", "income": 100, "expenses": 40, "result": 60}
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
            "figures": [
                {"fiscal_year": 2026, "role": "plan", "income": 100, "expenses": 40, "result": 60}
            ],
        },
    ]
    original = copy.deepcopy(nodes)
    amounts = [
        _make_amount(position=1, row_no=1, label="Steuern", amount_eur=100),
        _make_amount(position=2, row_no=10, is_total=True, label="Summe Ertraege", amount_eur=100),
        _make_amount(position=3, row_no=11, label="Personal", amount_eur=40),
        _make_amount(
            position=4, row_no=18, is_total=True, label="Summe Aufwendungen", amount_eur=40
        ),
        _make_amount(position=5, row_no=26, is_total=True, label="Jahresergebnis", amount_eur=60),
    ]

    result = attach_kinds(nodes, amounts, ars="999990000000", plan_year=2026)
    assert nodes == original
    assert all("kinds" not in node for node in nodes)
    assert isinstance(result, list)
    assert [n["id"] for n in result] == ["root", "produktbudget-11110"]
    assert result[0]["kinds"] == result[1]["kinds"]
    assert [k["amounts"] for k in result[1]["kinds"]] == [[100], [40]]


def test_get_lens_uses_first_result_table_and_container_own_table(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    def _single_col_table(
        slug: str,
        part: int,
        inc: int,
        exp: int,
        *,
        inc_label: str = "Steuern und aehnliche Abgaben",
        exp_label: str = "Personalaufwendungen",
    ) -> list[AmountRow]:
        return [
            _make_amount(
                unit_slug=slug, part=part, position=1, row_no=1, label=inc_label, amount_eur=inc
            ),
            _make_amount(
                unit_slug=slug,
                part=part,
                position=2,
                row_no=10,
                is_total=True,
                label="Summe der Ertraege",
                amount_eur=inc,
            ),
            _make_amount(
                unit_slug=slug, part=part, position=3, row_no=11, label=exp_label, amount_eur=exp
            ),
            _make_amount(
                unit_slug=slug,
                part=part,
                position=4,
                row_no=18,
                is_total=True,
                label="Summe der Aufwendungen",
                amount_eur=exp,
            ),
            _make_amount(
                unit_slug=slug,
                part=part,
                position=5,
                row_no=26,
                is_total=True,
                label="Jahresergebnis",
                amount_eur=inc - exp,
            ),
        ]

    ars = sample_release.release.ars
    baseline_root = next(
        n for n in get_lens(sample_release, ars, 2026, "department")["nodes"] if n["id"] == "root"
    )
    baseline_2026_inc = baseline_root["kinds"][0]["amounts"][2]
    baseline_2026_exp = baseline_root["kinds"][1]["amounts"][2]

    extra_units = (
        UnitRow(2026, "budgetgruppe-700", "Budgetgruppe", "700", None, "Container", None),
        UnitRow(
            2026,
            "produktbudget-70001",
            "Produktbudget",
            "70001",
            "1.1.1.70",
            "Kind",
            "budgetgruppe-700",
        ),
    )
    extra_amounts = (
        # Container's own table deliberately differs from its child's table.
        *_single_col_table("budgetgruppe-700", 1, 1000, 400),
        # Child's first result table (part=1) vs a different detailed second table (part=2).
        *_single_col_table("produktbudget-70001", 1, 10, 4),
        *_single_col_table(
            "produktbudget-70001",
            2,
            77,
            33,
            inc_label="Part 2 Steuern",
            exp_label="Part 2 Personal",
        ),
    )
    extended = replace(
        sample_release,
        units=(*sample_release.units, *extra_units),
        amounts=(*sample_release.amounts, *extra_amounts),
    )

    validator = load_contract_validator(haushalt_openapi_spec)
    dept_tree = get_lens(extended, ars, 2026, "department")
    task_tree = get_lens(extended, ars, 2026, "task")
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/department", dept_tree)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/task", task_tree)
    _assert_kinds_identity(dept_tree["nodes"], extended, 2026)
    _assert_kinds_identity(task_tree["nodes"], extended, 2026)

    dept_by_id = {n["id"]: n for n in dept_tree["nodes"]}
    task_by_id = {n["id"]: n for n in task_tree["nodes"]}

    # Container with its own table carries its own table's kinds, not its child's.
    assert [k["amounts"] for k in dept_by_id["budgetgruppe-700"]["kinds"]] == [[1000], [400]]
    # Child carries part 1 (not part 2) in both lenses.
    assert [k["amounts"] for k in dept_by_id["produktbudget-70001"]["kinds"]] == [[10], [4]]
    assert [k["label"] for k in dept_by_id["produktbudget-70001"]["kinds"]] == [
        "Steuern und aehnliche Abgaben",
        "Personalaufwendungen",
    ]
    assert task_by_id["produktbudget-70001"]["kinds"] == dept_by_id["produktbudget-70001"]["kinds"]
    # Root sums the child leaf (+10 / +4), not the container (+1000 / +400).
    assert dept_by_id["root"]["kinds"] == task_by_id["root"]["kinds"]
    assert dept_by_id["root"]["kinds"][0]["amounts"][2] == baseline_2026_inc + 10
    assert dept_by_id["root"]["kinds"][1]["amounts"][2] == baseline_2026_exp + 4
