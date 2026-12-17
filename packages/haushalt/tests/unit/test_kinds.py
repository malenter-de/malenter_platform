"""Unit tests for ``haushalt.kinds`` (pure form derivation and aggregation)."""

from __future__ import annotations

from pathlib import Path

import pytest

from budget_pdf.forms import Rule
from haushalt.answers import AmountRow
from haushalt.freeze import load_contract_validator
from haushalt.kinds import KindSpec, form_kinds, sum_kinds, unit_kinds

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
