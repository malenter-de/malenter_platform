"""Unit tests for ``haushalt.structure`` on small hand-made budget plans."""

from __future__ import annotations

import pytest

from haushalt.instance import Amend, Assign, CorrectionsError, HoldBack, Refile
from haushalt.structure import (
    ColumnKey,
    PlanUnit,
    ResultTotals,
    TableAmount,
    TableLine,
    TableRef,
    UnitRef,
    apply_amends_to_table,
    build_plan_tree,
    check_structure,
    derive_framework_code,
    match_amends,
    match_assigns,
    match_hold_backs,
    match_refiles,
    plan_totals,
    resolve_refiled_check_status,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit

COL_ACTUAL = ColumnKey("result", 2024)
COL_PREV = ColumnKey("plan", 2025)
COL_PLAN = ColumnKey("plan", 2026)
COL_NEXT = ColumnKey("plan", 2027)


def _figs(
    income: int,
    expenses: int,
    *,
    col: ColumnKey = COL_PLAN,
) -> dict[ColumnKey, ResultTotals]:
    return {col: ResultTotals(income=income, expenses=expenses, result=income - expenses)}


def test_printed_parents_take_precedence_and_build_multi_level_chain() -> None:
    units = [
        PlanUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None, _figs(300, 200)),
        PlanUnit("amt-12", "Sachgebietsbudget", "12", None, "Hauptamt", None, None),
        PlanUnit(
            "gruppe-1201",
            "Budgetgruppe",
            "1201",
            None,
            "Steuerung",
            printed_parent_slug="amt-12",
            result_figures=_figs(300, 200),
        ),
        # Even though key "120101" starts with "12", printed parent is "gruppe-1201".
        PlanUnit(
            "produkt-120101",
            "Produktbudget",
            "120101",
            "1.1.1.20",
            "Personal",
            printed_parent_slug="gruppe-1201",
            result_figures=_figs(100, 80),
        ),
        # Printed parent overrides an unrelated key prefix ("12").
        PlanUnit(
            "produkt-129999",
            "Produktbudget",
            "129999",
            None,
            "IT",
            printed_parent_slug="gruppe-1201",
            result_figures=_figs(200, 120),
        ),
    ]

    tree = build_plan_tree(units, root_levels=("Gesamtbudget",))
    assert tree.root_slug == "gesamtbudget"
    assert tree.parent == {
        "gesamtbudget": None,
        "amt-12": "gesamtbudget",
        "gruppe-1201": "amt-12",
        "produkt-120101": "gruppe-1201",
        "produkt-129999": "gruppe-1201",
    }
    assert tree.leaves == ("produkt-120101", "produkt-129999")
    assert tree.has_figures == frozenset(tree.units)
    assert check_structure(tree, 2026) == ()
    assert plan_totals(tree) == {COL_PLAN: ResultTotals(income=300, expenses=200, result=100)}


def test_key_prefixes_choose_longest_proper_unparented_prefix() -> None:
    units = [
        PlanUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None, _figs(500, 350)),
        PlanUnit("dept-12", "Sachbereich", "12", None, "Amt 12", None, _figs(400, 300)),
        PlanUnit("group-1201", "Budgetgruppe", "1201", None, "Gruppe 1201", None, _figs(400, 300)),
        PlanUnit("prod-120101", "Produkt", "120101", None, "P1", None, _figs(150, 100)),
        PlanUnit("prod-120102", "Produkt", "120102", None, "P2", None, _figs(250, 200)),
        # Unit WITH a printed parent whose key is "551": must NOT be picked as prefix parent
        # for an unparented unit "55101".
        PlanUnit("other-parent", "Sachbereich", "99", None, "Amt 99", None, None),
        PlanUnit(
            "printed-551",
            "Produktgruppe",
            "551",
            None,
            "Gruen",
            printed_parent_slug="other-parent",
            result_figures=_figs(40, 20),
        ),
        PlanUnit("unparented-55101", "Produkt", "55101", None, "Park", None, _figs(60, 30)),
    ]

    tree = build_plan_tree(units, root_levels=("Gesamtbudget",))
    assert tree.parent["dept-12"] == "gesamtbudget"
    assert tree.parent["group-1201"] == "dept-12"
    assert tree.parent["prod-120101"] == "group-1201"
    assert tree.parent["prod-120102"] == "group-1201"
    assert tree.parent["printed-551"] == "other-parent"
    # "printed-551" has a printed parent, so "unparented-55101" skips it and attaches to root.
    assert tree.parent["unparented-55101"] == "gesamtbudget"
    assert tree.leaves == ("prod-120101", "prod-120102", "printed-551", "unparented-55101")
    assert check_structure(tree, 2026) == ()
    assert plan_totals(tree) == {COL_PLAN: ResultTotals(income=500, expenses=350, result=150)}


def test_custom_root_levels_and_plan_without_root() -> None:
    units = [
        PlanUnit("kern", "Kernhaushalt", None, None, "Kern", None, _figs(200, 150)),
        PlanUnit("pg-111", "Produktgruppe", "111", None, "A", None, _figs(120, 90)),
        PlanUnit("pg-222", "Produktgruppe", "222", None, "B", None, _figs(80, 60)),
    ]

    # Default empty root_levels=() finds no root -> all three stay top-level.
    tree_no_root = build_plan_tree(units)
    assert tree_no_root.root_slug is None
    assert tree_no_root.parent == {"kern": None, "pg-111": None, "pg-222": None}
    assert tree_no_root.top_level == ("kern", "pg-111", "pg-222")

    # Custom root_levels=("Kernhaushalt",) attaches pg-111 and pg-222 below "kern".
    tree_with_root = build_plan_tree(units, root_levels=("Kernhaushalt",))
    assert tree_with_root.root_slug == "kern"
    assert tree_with_root.parent == {"kern": None, "pg-111": "kern", "pg-222": "kern"}
    assert tree_with_root.leaves == ("pg-111", "pg-222")
    assert check_structure(tree_with_root, 2026) == ()


def test_overall_unit_wraps_custom_root_level_without_double_counting() -> None:
    """When both overall and custom whole-budget partial roots exist, one root nests the other."""
    # Even when the partial root appears before the overall unit in input order,
    # root_levels priority puts the overall unit at the top and nests the partial root under it.
    units = [
        PlanUnit("kern-0", "Kernhaushalt", "0", None, "Kernhaushalt", None, _figs(200, 150)),
        PlanUnit(
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            None,
            _figs(250, 200),
        ),
        PlanUnit("pg-111", "Produktgruppe", "111", None, "A", None, _figs(120, 90)),
        PlanUnit("pg-222", "Produktgruppe", "222", None, "B", None, _figs(80, 60)),
    ]

    tree = build_plan_tree(units, root_levels=("Gesamthaushalt", "Kernhaushalt"))
    assert tree.root_slug == "gesamthaushalt"
    assert tree.top_level == ("gesamthaushalt",)
    assert tree.parent == {
        "gesamthaushalt": None,
        "kern-0": "gesamthaushalt",
        "pg-111": "kern-0",
        "pg-222": "kern-0",
    }
    assert tree.leaves == ("pg-111", "pg-222")
    assert plan_totals(tree) == {COL_PLAN: ResultTotals(income=200, expenses=150, result=50)}

    # Kernhaushalt matches the leaves, but Gesamthaushalt is off by +50 EUR and must fail.
    mismatches = check_structure(tree, 2026)
    assert [m.unit.slug for m in mismatches] == ["gesamthaushalt"]
    assert mismatches[0].mismatches[0].printed == ResultTotals(income=250, expenses=200, result=50)
    assert mismatches[0].mismatches[0].computed == ResultTotals(income=200, expenses=150, result=50)


def test_unit_whose_only_children_have_no_result_table_is_the_leaf() -> None:
    units = [
        PlanUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None, _figs(300, 210)),
        PlanUnit("gruppe-11", "Budgetgruppe", "11", None, "Steuerung", None, _figs(300, 210)),
        # Children with no released result table (for instance financial-only or failed/held back).
        PlanUnit("prod-111", "Produkt", "111", None, "Finanz-only A", "gruppe-11", None),
        PlanUnit("prod-112", "Produkt", "112", None, "Finanz-only B", "gruppe-11", None),
        # Unrelated branch with no result tables anywhere.
        PlanUnit("empty-parent", "Budgetgruppe", "99", None, "Leer", None, None),
        PlanUnit("empty-child", "Produkt", "991", None, "Leer Kind", "empty-parent", None),
    ]

    tree = build_plan_tree(units, root_levels=("Gesamtbudget",))
    assert tree.has_figures == frozenset({"gesamtbudget", "gruppe-11"})
    assert "prod-111" not in tree.has_figures
    assert "prod-112" not in tree.has_figures
    assert "empty-parent" not in tree.has_figures
    assert "empty-child" not in tree.has_figures
    # gruppe-11 has no children with figures, so gruppe-11 itself is the leaf.
    assert tree.leaves_by_unit["gruppe-11"] == ("gruppe-11",)
    assert tree.leaves == ("gruppe-11",)
    assert check_structure(tree, 2026) == ()
    assert plan_totals(tree) == {COL_PLAN: ResultTotals(income=300, expenses=210, result=90)}


def test_structure_check_reports_parent_that_does_not_add_up_with_both_figures() -> None:
    units = [
        PlanUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None, _figs(300, 200)),
        PlanUnit("pg-111", "Produktgruppe", "111", None, "A", None, _figs(100, 80)),
        # Off by 1 EUR in expenses (and therefore result) in plan year 2026.
        PlanUnit("pg-222", "Produktgruppe", "222", None, "B", None, _figs(200, 121)),
    ]

    tree = build_plan_tree(units, root_levels=("Gesamtbudget",))
    mismatches = check_structure(tree, 2026)
    assert len(mismatches) == 1
    mismatch = mismatches[0]
    assert mismatch.unit.slug == "gesamtbudget"
    assert len(mismatch.mismatches) == 1
    col_err = mismatch.mismatches[0]
    assert col_err.column == COL_PLAN
    assert col_err.printed == ResultTotals(income=300, expenses=200, result=100)
    assert col_err.computed == ResultTotals(income=300, expenses=201, result=99)
    assert col_err.tolerance == 0
    assert col_err.leaf_count == 2


def test_structure_check_tolerance_in_other_columns_and_exact_in_plan_year() -> None:
    # 4 leaves -> tolerance is 4 // 2 == 2 EUR in non-plan-year columns, 0 EUR in plan year 2026.
    leaf_figs = {
        COL_ACTUAL: ResultTotals(income=100, expenses=60, result=40),
        COL_PREV: ResultTotals(income=110, expenses=70, result=40),
        COL_PLAN: ResultTotals(income=120, expenses=80, result=40),
        COL_NEXT: ResultTotals(income=130, expenses=90, result=40),
    }

    def make_tree(
        parent_figs: dict[ColumnKey, ResultTotals], leaf_count: int = 4
    ) -> list[PlanUnit]:
        units = [
            PlanUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None, parent_figs),
        ]
        for idx in range(1, leaf_count + 1):
            units.append(
                PlanUnit(
                    f"pg-{idx}00",
                    "Produktgruppe",
                    f"{idx}00",
                    None,
                    f"P{idx}",
                    None,
                    leaf_figs,
                )
            )
        return units

    # Diff of +2 EUR in actual/prev/next (within 4 // 2 == 2) and 0 in plan year -> passes.
    passing_parent = {
        COL_ACTUAL: ResultTotals(income=402, expenses=238, result=162),
        COL_PREV: ResultTotals(income=439, expenses=281, result=158),
        COL_PLAN: ResultTotals(income=480, expenses=320, result=160),
        COL_NEXT: ResultTotals(income=522, expenses=360, result=162),
    }
    assert (
        check_structure(
            build_plan_tree(make_tree(passing_parent, 4), root_levels=("Gesamtbudget",)),
            2026,
        )
        == ()
    )

    # Diff of +3 EUR in actual (exceeds 4 // 2 == 2) -> fails on COL_ACTUAL only.
    failing_actual = dict(passing_parent)
    failing_actual[COL_ACTUAL] = ResultTotals(income=403, expenses=240, result=160)
    mismatches = check_structure(
        build_plan_tree(make_tree(failing_actual, 4), root_levels=("Gesamtbudget",)), 2026
    )
    assert len(mismatches) == 1
    assert [m.column for m in mismatches[0].mismatches] == [COL_ACTUAL]
    assert mismatches[0].mismatches[0].tolerance == 2

    # Diff of +1 EUR in plan year 2026 even with 4 leaves -> fails (exact required).
    failing_plan = dict(passing_parent)
    failing_plan[COL_PLAN] = ResultTotals(income=481, expenses=320, result=160)
    plan_mismatches = check_structure(
        build_plan_tree(make_tree(failing_plan, 4), root_levels=("Gesamtbudget",)), 2026
    )
    assert len(plan_mismatches) == 1
    assert [m.column for m in plan_mismatches[0].mismatches] == [COL_PLAN]
    assert plan_mismatches[0].mismatches[0].tolerance == 0

    # With 1 leaf -> tolerance in other columns is 1 // 2 == 0, so +1 EUR fails.
    one_leaf_parent = {
        COL_ACTUAL: ResultTotals(income=101, expenses=60, result=40),
        COL_PLAN: ResultTotals(income=120, expenses=80, result=40),
    }
    one_leaf_mismatches = check_structure(
        build_plan_tree(make_tree(one_leaf_parent, 1), root_levels=("Gesamtbudget",)), 2026
    )
    assert len(one_leaf_mismatches) == 1
    assert one_leaf_mismatches[0].mismatches[0].column == COL_ACTUAL
    assert one_leaf_mismatches[0].mismatches[0].tolerance == 0

    # With 3 leaves -> tolerance is 3 // 2 == 1: +1 passes, +2 fails.
    three_ok = {
        COL_ACTUAL: ResultTotals(income=301, expenses=179, result=121),
        COL_PLAN: ResultTotals(income=360, expenses=240, result=120),
    }
    assert (
        check_structure(
            build_plan_tree(make_tree(three_ok, 3), root_levels=("Gesamtbudget",)), 2026
        )
        == ()
    )
    three_bad = {
        COL_ACTUAL: ResultTotals(income=302, expenses=180, result=120),
        COL_PLAN: ResultTotals(income=360, expenses=240, result=120),
    }
    three_mismatches = check_structure(
        build_plan_tree(make_tree(three_bad, 3), root_levels=("Gesamtbudget",)), 2026
    )
    assert len(three_mismatches) == 1
    assert three_mismatches[0].mismatches[0].tolerance == 1


def test_build_plan_tree_rejects_duplicate_slugs_missing_parent_and_cycles() -> None:
    with pytest.raises(ValueError, match="Duplicate unit slug"):
        build_plan_tree(
            [
                PlanUnit("dup", "Produkt", "111"),
                PlanUnit("dup", "Produkt", "112"),
            ]
        )

    with pytest.raises(ValueError, match="ghost-parent"):
        build_plan_tree([PlanUnit("child", "Produkt", "111", printed_parent_slug="ghost-parent")])

    with pytest.raises(ValueError, match="Cycle"):
        build_plan_tree(
            [
                PlanUnit("a", "Produkt", "111", printed_parent_slug="b"),
                PlanUnit("b", "Produkt", "112", printed_parent_slug="a"),
            ]
        )


@pytest.mark.parametrize(
    ("level", "key", "printed_code", "key_levels", "expected"),
    [
        ("Produktgruppe", "111", None, ("Produktgruppe", "Produkt"), "1.1.1"),
        ("Produkt", "61100", None, ("Produktgruppe", "Produkt"), "6.1.1.00"),
        ("Produkt", "1110", None, ("Produktgruppe", "Produkt"), "1.1.1.0"),
        # Printed codes are never changed, even if level is in key_levels.
        ("Produkt", "61100", "1.1.1.20", ("Produktgruppe", "Produkt"), "1.1.1.20"),
        ("Budgetgruppe", "1203", "5.5.1", ("Produktgruppe", "Produkt"), "5.5.1"),
        # Level not in key_levels -> stays None.
        ("Budgetgruppe", "1203", None, ("Produktgruppe", "Produkt"), None),
        ("Produktgruppe", "111", None, (), None),
        # Missing or empty keys -> stays None.
        ("Produkt", None, None, ("Produkt",), None),
        ("Produkt", "", None, ("Produkt",), None),
        # Area ranges on container units stay valid when printed.
        ("Produktbereich", "21-24", "2.1-2.4", ("Produktgruppe", "Produkt"), "2.1-2.4"),
    ],
)
def test_derive_framework_code_rules(
    level: str,
    key: str | None,
    printed_code: str | None,
    key_levels: tuple[str, ...],
    expected: str | None,
) -> None:
    assert (
        derive_framework_code(
            level=level,
            key=key,
            printed_code=printed_code,
            key_levels=key_levels,
            profile=SCHLESWIG_HOLSTEIN,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("level", "key", "printed_code"),
    [
        ("Produkt", "11240201", None),
        ("Produkt", "010101", None),
        ("Produkt", "12", None),
        ("Produkt", "11A", None),
        ("Produkt", "711", None),
        ("Produktbudget", "120101", "1.1.2.40201"),
        ("Produktbudget", "120101", "0.1.0.101"),
        ("Produktbudget", "120101", "1.26.0"),
        ("Produktbudget", "120101", "9.1.1"),
    ],
)
def test_derive_framework_code_rejects_foreign_or_invalid_codes_with_code_and_unit(
    level: str,
    key: str | None,
    printed_code: str | None,
) -> None:
    from haushaltsrecht import InvalidFrameworkCodeError

    bad_value = printed_code if printed_code is not None else (key or "")
    with pytest.raises(InvalidFrameworkCodeError) as exc_info:
        derive_framework_code(
            level=level,
            key=key,
            printed_code=printed_code,
            key_levels=("Produktgruppe", "Produkt"),
            unit="produkt-foreign-1",
            profile=SCHLESWIG_HOLSTEIN,
        )
    message = str(exc_info.value)
    assert repr(bad_value) in message
    assert "produkt-foreign-1" in message


def test_match_hold_backs_matches_specific_and_all_statements_and_rejects_unknowns() -> None:
    tables = [
        TableRef(plan_year=2026, level="Produktgruppe", key="551", statement="result"),
        TableRef(plan_year=2026, level="Produktgruppe", key="551", statement="financial"),
        TableRef(plan_year=2026, level="Produktbudget", key="120101", statement="result"),
        TableRef(plan_year=2025, level="Produktbudget", key="120101", statement="result"),
    ]

    hb_specific = HoldBack(
        plan_year=2026,
        level="Produktgruppe",
        key="551",
        statement="financial",
        reason="Broken financial column",
    )
    hb_both = HoldBack(
        plan_year=2025,
        level="Produktbudget",
        key="120101",
        statement=None,
        reason="Superseded page",
    )
    matched = match_hold_backs(tables, (hb_specific, hb_both))
    assert matched == {1: (hb_specific,), 3: (hb_both,)}

    # Omitting statement holds back both result and financial of 2026 Produktgruppe 551.
    hb_all_551 = HoldBack(
        plan_year=2026,
        level="Produktgruppe",
        key="551",
        statement=None,
        reason="Wrongly attributed",
    )
    assert match_hold_backs(tables, (hb_all_551,)) == {0: (hb_all_551,), 1: (hb_all_551,)}

    # Unknown year, level, key or statement must raise CorrectionsError naming the entry.
    for unknown in (
        HoldBack(plan_year=2024, level="Produktgruppe", key="551", reason="bad year"),
        HoldBack(plan_year=2026, level="UnknownLevel", key="551", reason="bad level"),
        HoldBack(plan_year=2026, level="Produktgruppe", key="999", reason="bad key"),
        HoldBack(
            plan_year=2026,
            level="Produktbudget",
            key="120101",
            statement="financial",
            reason="no financial table",
        ),
    ):
        with pytest.raises(CorrectionsError) as exc_info:
            match_hold_backs(tables, (unknown,))
        assert unknown.describe() in str(exc_info.value)


def test_match_hold_backs_matches_keyless_unit_only_when_key_is_none() -> None:
    tables = [
        TableRef(plan_year=2026, level="Gesamtbudget", key=None, statement="result"),
        TableRef(plan_year=2026, level="Gesamtbudget", key="1", statement="result"),
        TableRef(plan_year=2026, level="Produktgruppe", key="551", statement="result"),
    ]
    hb = HoldBack(
        plan_year=2026,
        level="Gesamtbudget",
        key=None,
        reason="Misread overall budget table",
    )
    assert match_hold_backs(tables, (hb,)) == {0: (hb,)}


def test_match_hold_backs_singles_out_one_of_two_units_sharing_level_and_key_by_slug() -> None:
    tables = [
        TableRef(
            plan_year=2026,
            level="Produktgruppe",
            key="551",
            statement="result",
            slug="1203-produktgruppe-551",
        ),
        TableRef(
            plan_year=2026,
            level="Produktgruppe",
            key="551",
            statement="result",
            slug="1204-produktgruppe-551",
        ),
    ]
    hb_slug_only = HoldBack(
        plan_year=2026,
        slug="1203-produktgruppe-551",
        reason="Only 1203 table is wrong",
    )
    assert match_hold_backs(tables, (hb_slug_only,)) == {0: (hb_slug_only,)}

    hb_with_level_key = HoldBack(
        plan_year=2026,
        level="Produktgruppe",
        key="551",
        slug="1204-produktgruppe-551",
        reason="Only 1204 table is wrong",
    )
    assert match_hold_backs(tables, (hb_with_level_key,)) == {1: (hb_with_level_key,)}

    unknown = HoldBack(plan_year=2026, slug="9999-produktgruppe-551", reason="missing")
    with pytest.raises(CorrectionsError) as exc_info:
        match_hold_backs(tables, (unknown,))
    assert unknown.describe() in str(exc_info.value)


def test_structure_check_tolerance_counts_only_leaves_that_print_the_column() -> None:
    """Only leaves that actually print a column contribute to its half-euro-per-leaf tolerance."""
    with_actual = {
        COL_ACTUAL: ResultTotals(income=100, expenses=60, result=40),
        COL_PLAN: ResultTotals(income=120, expenses=80, result=40),
    }
    plan_only = {
        COL_PLAN: ResultTotals(income=120, expenses=80, result=40),
    }

    def build_units(actual_income: int) -> list[PlanUnit]:
        units = [
            PlanUnit(
                "gesamtbudget",
                "Gesamtbudget",
                None,
                None,
                "Gesamt",
                None,
                {
                    COL_ACTUAL: ResultTotals(income=actual_income, expenses=240, result=160),
                    COL_PLAN: ResultTotals(income=1200, expenses=800, result=400),
                },
            )
        ]
        for idx in range(1, 5):
            units.append(
                PlanUnit(
                    f"pg-old-{idx}",
                    "Produktgruppe",
                    f"10{idx}",
                    None,
                    f"Old {idx}",
                    None,
                    with_actual,
                )
            )
        for idx in range(1, 7):
            units.append(
                PlanUnit(
                    f"pg-new-{idx}",
                    "Produktgruppe",
                    f"20{idx}",
                    None,
                    f"New {idx}",
                    None,
                    plan_only,
                )
            )
        return units

    # 4 contributing leaves -> tolerance is 4 // 2 == 2 EUR: +2 passes, +3 fails.
    assert (
        check_structure(build_plan_tree(build_units(402), root_levels=("Gesamtbudget",)), 2026)
        == ()
    )

    mismatches = check_structure(
        build_plan_tree(build_units(403), root_levels=("Gesamtbudget",)), 2026
    )
    assert len(mismatches) == 1
    assert len(mismatches[0].mismatches) == 1
    col_err = mismatches[0].mismatches[0]
    assert col_err.column == COL_ACTUAL
    assert col_err.tolerance == 2
    assert col_err.leaf_count == 4


def test_match_refiles_resolves_table_and_target_unit_and_rejects_errors() -> None:
    units = [
        UnitRef(plan_year=2022, level="Produktgruppe", key="111", slug="1-11-produktgruppe-111"),
        UnitRef(plan_year=2022, level="Produktgruppe", key="122", slug="1-12-produktgruppe-122"),
        UnitRef(plan_year=2022, level="Produktgruppe", key="122", slug="3-12-produktgruppe-122"),
        UnitRef(plan_year=2022, level="Produktgruppe", key="537", slug="produktgruppe-537"),
        UnitRef(plan_year=2022, level="Produktgruppe", key="546", slug="produktgruppe-546"),
    ]
    tables = [
        TableRef(
            plan_year=2022,
            level="Produktgruppe",
            key="111",
            statement="result",
            slug="1-11-produktgruppe-111",
            pages=(102,),
        ),
        TableRef(
            plan_year=2022,
            level="Produktgruppe",
            key="111",
            statement="result",
            slug="1-11-produktgruppe-111",
            pages=(105,),
        ),
        TableRef(
            plan_year=2022,
            level="Produktgruppe",
            key="537",
            statement="result",
            slug="produktgruppe-537",
            pages=(230,),
        ),
    ]

    refile_disambiguated = Refile(
        plan_year=2022,
        page=105,
        statement="result",
        level="Produktgruppe",
        key="122",
        slug="1-12-produktgruppe-122",
        reason="Printed heading 1.1.1 belongs to 1.2.2",
        note="Seite 105 gehoert zu 1.2.2.",
    )
    refile_unique = Refile(
        plan_year=2022,
        page=230,
        statement="result",
        level="Produktgruppe",
        key="546",
        reason="Printed heading 5.3.7 belongs to 5.4.6",
        note="Seite 230 gehoert zu 5.4.6.",
    )
    matched = match_refiles(tables, units, (refile_disambiguated, refile_unique))
    assert matched == {
        1: (refile_disambiguated, "1-12-produktgruppe-122"),
        2: (refile_unique, "produktgruppe-546"),
    }

    # Entry matching no loaded table fails naming the entry.
    no_table = Refile(
        plan_year=2022,
        page=999,
        statement="result",
        level="Produktgruppe",
        key="546",
        reason="missing page",
        note="Fehlende Seite.",
    )
    with pytest.raises(CorrectionsError) as exc_no_table:
        match_refiles(tables, units, (no_table,))
    assert no_table.describe() in str(exc_no_table.value)

    # Target unit that does not exist in that load fails naming the entry.
    no_target = Refile(
        plan_year=2022,
        page=230,
        statement="result",
        level="Produktgruppe",
        key="999",
        reason="missing unit",
        note="Fehlende Einheit.",
    )
    with pytest.raises(CorrectionsError) as exc_no_target:
        match_refiles(tables, units, (no_target,))
    assert no_target.describe() in str(exc_no_target.value)

    # Ambiguous target (two units share level+key without slug) fails naming the entry.
    ambiguous = Refile(
        plan_year=2022,
        page=105,
        statement="result",
        level="Produktgruppe",
        key="122",
        reason="two 122 units",
        note="Zwei Einheiten.",
    )
    with pytest.raises(CorrectionsError) as exc_ambiguous:
        match_refiles(tables, units, (ambiguous,))
    assert ambiguous.describe() in str(exc_ambiguous.value)


def test_resolve_refiled_check_status_clears_duplicate_only_when_own_sums_check() -> None:
    # Duplicate problem + placed-by-label notes only -> exact.
    assert (
        resolve_refiled_check_status(
            "result",
            "incomplete",
            "page 105: duplicate result table for Produktgruppe 111 (already on page 102); "
            "page 105: row 10 placed by label; page 105: row 26 placed by label",
            profile=SCHLESWIG_HOLSTEIN,
        )
        == "exact"
    )
    # Duplicate problem + rounding differences within model-form tolerance -> rounding.
    assert (
        resolve_refiled_check_status(
            "result",
            "incomplete",
            "page 236: duplicate result table for Produktgruppe 537 (already on page 227); "
            "page 236: row 18 placed by label; "
            "row 18 column 4: printed 18640, computed 18639 (rows); "
            "row 19 column 4: printed -10797, computed -10798 (rows)",
            profile=SCHLESWIG_HOLSTEIN,
        )
        == "rounding"
    )
    # Duplicate problem + finding exceeding tolerance -> failed (held back).
    assert (
        resolve_refiled_check_status(
            "result",
            "incomplete",
            "page 236: duplicate result table for Produktgruppe 537 (already on page 227); "
            "row 19 column 4: printed -10797, computed -10700 (rows)",
            profile=SCHLESWIG_HOLSTEIN,
        )
        == "failed"
    )
    # Cent-precision table has zero tolerance, so a 1-cent difference stays failed.
    assert (
        resolve_refiled_check_status(
            "result",
            "incomplete",
            "page 236: duplicate result table for Produktgruppe 537 (already on page 227); "
            "row 18 column 4: printed 18640, computed 18639 (rows)",
            cents=True,
            profile=SCHLESWIG_HOLSTEIN,
        )
        == "failed"
    )
    # Duplicate problem alongside another real problem -> stays incomplete.
    assert (
        resolve_refiled_check_status(
            "result",
            "incomplete",
            "page 233: duplicate result table for Produktgruppe 553 (already on page 100); "
            "rows [13] for row 18",
            profile=SCHLESWIG_HOLSTEIN,
        )
        == "incomplete"
    )
    # Non-duplicate incomplete stays incomplete; failed stays failed; exact stays exact.
    assert (
        resolve_refiled_check_status(
            "result", "incomplete", "rows [13] for row 18", profile=SCHLESWIG_HOLSTEIN
        )
        == "incomplete"
    )
    assert (
        resolve_refiled_check_status(
            "result",
            "failed",
            "row 26 column 6: printed 1, computed 2 (rows)",
            profile=SCHLESWIG_HOLSTEIN,
        )
        == "failed"
    )
    assert (
        resolve_refiled_check_status("result", "exact", None, profile=SCHLESWIG_HOLSTEIN) == "exact"
    )


def test_match_refiles_considers_budget_plans_only_and_resolves_target_in_same_load() -> None:
    """An annual accounts load of the same year neither matches nor supplies a target."""
    refile = Refile(
        plan_year=2022,
        page=105,
        statement="result",
        level="Produktgruppe",
        key="122",
        reason="Printed heading 1.1.1 belongs to 1.2.2",
        note="Seite 105 gehoert zu 1.2.2.",
    )
    plan_table = TableRef(
        plan_year=2022,
        level="Produktgruppe",
        key="111",
        statement="result",
        slug="produktgruppe-111",
        pages=(105,),
        load_id=18,
    )
    accounts_table = TableRef(
        plan_year=2022,
        level="Gesamthaushalt",
        key=None,
        statement="result",
        slug="gesamthaushalt",
        pages=(105,),
        load_id=13,
        kind="annual_accounts",
    )
    plan_unit = UnitRef(
        plan_year=2022, level="Produktgruppe", key="122", slug="produktgruppe-122", load_id=18
    )
    accounts_unit = UnitRef(
        plan_year=2022,
        level="Produktgruppe",
        key="122",
        slug="accounts-122",
        load_id=13,
        kind="annual_accounts",
    )

    # Same page in the accounts load: no ambiguity, the plan's table matches.
    matched = match_refiles([accounts_table, plan_table], [accounts_unit, plan_unit], (refile,))
    assert matched == {1: (refile, "produktgruppe-122")}

    # Only the accounts table is on that page: the entry matches nothing.
    with pytest.raises(CorrectionsError, match="matches no loaded table"):
        match_refiles([accounts_table], [accounts_unit, plan_unit], (refile,))

    # The target exists only in another load: the entry names itself, no KeyError.
    with pytest.raises(CorrectionsError, match="target unit does not exist"):
        match_refiles([plan_table], [accounts_unit], (refile,))


def _minimal_partial_result_lines(
    *,
    row24_val: int | None = 0,
    row25_val: int = 300,
    row26_val: int = 14300,
    page: int = 235,
    item_on_row1: tuple[str, int] | None = None,
) -> list[TableLine]:
    """Build a complete partial result table (rows 1..26) for column 6 (plan 2020)."""
    values: dict[int, int | None] = dict.fromkeys(range(1, 27), 0)
    values[4] = 36000
    values[10] = 36000
    values[11] = 21400
    values[18] = 21400
    values[19] = 14600
    values[23] = 14600
    values[24] = row24_val
    values[25] = row25_val
    values[26] = row26_val

    lines: list[TableLine] = []
    pos = 1
    for rno in range(1, 27):
        val = values[rno]
        amts = () if val is None else (TableAmount(6, "plan", 2020, val),)
        lines.append(
            TableLine(
                line_id=100 + pos,
                position=pos,
                row_no=rno,
                item_no=None,
                breakdown=None,
                is_total=rno in (10, 18, 19, 22, 23, 26),
                account_groups=(),
                label=f"Zeile {rno}",
                page=page,
                amounts=amts,
            )
        )
        pos += 1
        if rno == 1 and item_on_row1 is not None:
            item_no, item_val = item_on_row1
            lines.append(
                TableLine(
                    line_id=100 + pos,
                    position=pos,
                    row_no=1,
                    item_no=item_no,
                    breakdown=True,
                    is_total=False,
                    account_groups=(),
                    label=f"Konto {item_no}",
                    page=page,
                    amounts=(TableAmount(6, "plan", 2020, item_val),),
                )
            )
            pos += 1
    return lines


def test_match_amends_matches_table_and_rejects_missing_or_ambiguous() -> None:
    tables = [
        TableRef(
            plan_year=2020,
            level="Gesamthaushalt",
            key=None,
            statement="financial",
            slug="gesamthaushalt",
            pages=(93, 94, 95),
        ),
        TableRef(
            plan_year=2020,
            level="Produktgruppe",
            key="573",
            statement="result",
            slug="1-57-produktgruppe-573",
            pages=(200,),
        ),
        TableRef(
            plan_year=2020,
            level="Produktgruppe",
            key="573",
            statement="result",
            slug="3-57-produktgruppe-573",
            pages=(200,),
        ),
        TableRef(
            plan_year=2020,
            level="Gesamthaushalt",
            key=None,
            statement="financial",
            slug="jahresabschluss",
            pages=(95,),
            kind="annual_accounts",
        ),
    ]
    a_overall = Amend(
        plan_year=2020,
        statement="financial",
        level="Gesamthaushalt",
        key=None,
        page=95,
        row=45,
        column=6,
        printed=None,
        corrected=-1759218,
        note="Anfangsbestand ergaenzt.",
    )
    a_slug = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="573",
        slug="3-57-produktgruppe-573",
        page=200,
        row=1,
        column=6,
        printed=100,
        corrected=0,
        note="Korrektur.",
    )
    matched = match_amends(tables, (a_overall, a_slug))
    assert matched == {0: (a_overall,), 2: (a_slug,)}

    missing_table = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="999",
        page=235,
        row=24,
        column=6,
        printed=-300,
        corrected=0,
        note="Fehlt.",
    )
    with pytest.raises(CorrectionsError) as exc_missing:
        match_amends(tables, (missing_table,))
    assert missing_table.describe() in str(exc_missing.value)

    ambiguous = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="573",
        page=200,
        row=1,
        column=6,
        printed=100,
        corrected=0,
        note="Mehrdeutig.",
    )
    with pytest.raises(CorrectionsError) as exc_amb:
        match_amends(tables, (ambiguous,))
    assert ambiguous.describe() in str(exc_amb.value)
    assert "slug" in str(exc_amb.value)


def test_apply_amends_to_table_validates_line_column_printed_duplicates_and_arithmetic() -> None:
    lines = _minimal_partial_result_lines(row24_val=-300, row25_val=300, row26_val=14300)

    # Valid amend fixes row 24 (-300 -> 0), making row 26 exact.
    good = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=24,
        column=6,
        printed=-300,
        corrected=0,
        note="Zeile 24 korrigiert.",
    )
    res = apply_amends_to_table(
        statement="result",
        plan_year=2020,
        overall=False,
        pages=(235,),
        check_notes="row 26 column 6: printed 14300, computed 14000 (rows)",
        lines=lines,
        amends=(good,),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert res.check_status == "exact"
    assert len(res.applied) == 1
    assert res.applied[0].label == "Zeile 24"
    assert res.applied[0].column_kind == "plan"
    assert res.applied[0].fiscal_year == 2020
    amended_row24 = next(ln for ln in res.lines if ln.row_no == 24)
    assert amended_row24.amounts == (TableAmount(6, "plan", 2020, 0),)

    # Missing line fails naming the entry.
    bad_line = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=99,
        column=6,
        printed=0,
        corrected=1,
        note="Fehlende Zeile.",
    )
    with pytest.raises(CorrectionsError) as exc_line:
        apply_amends_to_table(
            statement="result",
            plan_year=2020,
            overall=False,
            pages=(235,),
            check_notes=None,
            lines=lines,
            amends=(bad_line,),
            profile=SCHLESWIG_HOLSTEIN,
        )
    assert bad_line.describe() in str(exc_line.value)

    # Unknown column fails naming the entry.
    bad_col = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=24,
        column=9,
        printed=-300,
        corrected=0,
        note="Fehlende Spalte.",
    )
    with pytest.raises(CorrectionsError) as exc_col:
        apply_amends_to_table(
            statement="result",
            plan_year=2020,
            overall=False,
            pages=(235,),
            check_notes=None,
            lines=lines,
            amends=(bad_col,),
            profile=SCHLESWIG_HOLSTEIN,
        )
    assert bad_col.describe() in str(exc_col.value)

    # Stale printed value fails naming the entry.
    stale_val = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=24,
        column=6,
        printed=-200,
        corrected=0,
        note="Veraltet.",
    )
    with pytest.raises(CorrectionsError) as exc_stale:
        apply_amends_to_table(
            statement="result",
            plan_year=2020,
            overall=False,
            pages=(235,),
            check_notes=None,
            lines=lines,
            amends=(stale_val,),
            profile=SCHLESWIG_HOLSTEIN,
        )
    assert stale_val.describe() in str(exc_stale.value)
    assert "-300" in str(exc_stale.value)

    # Omitted printed where cell is non-empty fails.
    stale_blank = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=24,
        column=6,
        printed=None,
        corrected=0,
        note="Zelle nicht leer.",
    )
    with pytest.raises(CorrectionsError) as exc_blank:
        apply_amends_to_table(
            statement="result",
            plan_year=2020,
            overall=False,
            pages=(235,),
            check_notes=None,
            lines=lines,
            amends=(stale_blank,),
            profile=SCHLESWIG_HOLSTEIN,
        )
    assert stale_blank.describe() in str(exc_blank.value)

    # Printed present where cell is empty fails.
    lines_empty24 = _minimal_partial_result_lines(row24_val=None, row25_val=300, row26_val=14300)
    stale_nonblank = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=24,
        column=6,
        printed=-300,
        corrected=0,
        note="Zelle ist leer.",
    )
    with pytest.raises(CorrectionsError) as exc_nb:
        apply_amends_to_table(
            statement="result",
            plan_year=2020,
            overall=False,
            pages=(235,),
            check_notes=None,
            lines=lines_empty24,
            amends=(stale_nonblank,),
            profile=SCHLESWIG_HOLSTEIN,
        )
    assert stale_nonblank.describe() in str(exc_nb.value)

    # Two entries for the same cell fail naming the entry.
    dup = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        slug="produktgruppe-546",
        page=235,
        row=24,
        column=6,
        printed=-300,
        corrected=0,
        note="Doppelt.",
    )
    with pytest.raises(CorrectionsError) as exc_dup:
        apply_amends_to_table(
            statement="result",
            plan_year=2020,
            overall=False,
            pages=(235,),
            check_notes=None,
            lines=lines,
            amends=(good, dup),
            profile=SCHLESWIG_HOLSTEIN,
        )
    assert dup.describe() in str(exc_dup.value)

    # Amend whose sums still fail aborts naming the entry.
    still_wrong = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=24,
        column=6,
        printed=-300,
        corrected=500,
        note="Falscher Betrag.",
    )
    with pytest.raises(CorrectionsError) as exc_arith:
        apply_amends_to_table(
            statement="result",
            plan_year=2020,
            overall=False,
            pages=(235,),
            check_notes=None,
            lines=lines,
            amends=(still_wrong,),
            profile=SCHLESWIG_HOLSTEIN,
        )
    assert still_wrong.describe() in str(exc_arith.value)
    assert "failed" in str(exc_arith.value)

    # Amend on an item below a row works and re-checks item sum against the row.
    lines_with_item = _minimal_partial_result_lines(
        row24_val=0, row25_val=300, row26_val=14300, item_on_row1=("4562000", 500)
    )
    fix_item = Amend(
        plan_year=2020,
        statement="result",
        level="Produktgruppe",
        key="546",
        page=235,
        row=1,
        item="4562000",
        column=6,
        printed=500,
        corrected=0,
        note="Konto korrigiert.",
    )
    item_res = apply_amends_to_table(
        statement="result",
        plan_year=2020,
        overall=False,
        pages=(235,),
        check_notes="row 1 column 6: printed 0, computed 500 (items)",
        lines=lines_with_item,
        amends=(fix_item,),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert item_res.check_status == "exact"
    assert item_res.applied[0].label == "Konto 4562000"


def test_match_assigns_resolves_and_validates_strictly() -> None:
    units = (
        UnitRef(2026, "Produktbudget", "910101", "produktbudget-910101", load_id=1, code=None),
        UnitRef(2025, "Budgetgruppe", "9101", "budgetgruppe-9101", load_id=2, code=None),
        UnitRef(2024, "Sonderbudget", None, "sonderbudget", load_id=3, code=None),
        UnitRef(2026, "Budgetgruppe", "100", "1-budgetgruppe-100", load_id=1, code=None),
        UnitRef(2026, "Budgetgruppe", "100", "2-budgetgruppe-100", load_id=1, code=None),
        UnitRef(2026, "Produktbudget", "120101", "produktbudget-120101", load_id=1, code="1.1.1"),
        UnitRef(2023, "Produktgruppe", "126", "produktgruppe-126", load_id=4, code=None),
        UnitRef(
            2025,
            "Jahresabschluss",
            None,
            "jahresabschluss",
            load_id=5,
            kind="annual_accounts",
            code=None,
        ),
    )

    by_slug = Assign(plan_year=2026, slug="produktbudget-910101", code="1.2.6", reason="by slug")
    by_level_key = Assign(
        plan_year=2025, level="Budgetgruppe", key="9101", code="1.2.6", reason="by level+key"
    )
    by_keyless = Assign(plan_year=2024, level="Sonderbudget", code="1.2", reason="keyless")
    disambiguated = Assign(
        plan_year=2026,
        level="Budgetgruppe",
        key="100",
        slug="2-budgetgruppe-100",
        code="1.1.1",
        reason="disambiguated",
    )

    matched = match_assigns(
        units,
        (by_slug, by_level_key, by_keyless, disambiguated),
        key_levels=("Produktgruppe",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert matched == {
        0: by_slug,
        1: by_level_key,
        2: by_keyless,
        4: disambiguated,
    }
    assert match_assigns(units, (), profile=SCHLESWIG_HOLSTEIN) == {}

    # Unknown unit fails naming the entry.
    missing = Assign(plan_year=2026, slug="no-such-unit", code="1.2.6", reason="missing")
    with pytest.raises(CorrectionsError) as exc_missing:
        match_assigns(units, (missing,), profile=SCHLESWIG_HOLSTEIN)
    assert missing.describe() in str(exc_missing.value)
    assert "matches no loaded unit" in str(exc_missing.value)

    # Annual accounts unit is never matched.
    accounts_entry = Assign(plan_year=2025, slug="jahresabschluss", code="1.1.1", reason="accounts")
    with pytest.raises(CorrectionsError) as exc_acc:
        match_assigns(units, (accounts_entry,), profile=SCHLESWIG_HOLSTEIN)
    assert accounts_entry.describe() in str(exc_acc.value)

    # Ambiguous (level, key) fails listing both slugs and naming the entry.
    ambiguous = Assign(plan_year=2026, level="Budgetgruppe", key="100", code="1.1.1", reason="amb")
    with pytest.raises(CorrectionsError) as exc_amb:
        match_assigns(units, (ambiguous,), profile=SCHLESWIG_HOLSTEIN)
    assert "1-budgetgruppe-100" in str(exc_amb.value)
    assert "2-budgetgruppe-100" in str(exc_amb.value)
    assert ambiguous.describe() in str(exc_amb.value)

    # Unit that already prints a code fails naming the entry and existing code.
    already_printed = Assign(
        plan_year=2026, slug="produktbudget-120101", code="1.2.6", reason="override"
    )
    with pytest.raises(CorrectionsError) as exc_printed:
        match_assigns(units, (already_printed,), profile=SCHLESWIG_HOLSTEIN)
    assert "already prints framework code '1.1.1'" in str(exc_printed.value)
    assert already_printed.describe() in str(exc_printed.value)

    # Unit that already derives a code from key_levels fails naming the entry and derived code.
    already_derived = Assign(
        plan_year=2023, level="Produktgruppe", key="126", code="1.2.6", reason="derived"
    )
    with pytest.raises(CorrectionsError) as exc_derived:
        match_assigns(
            units, (already_derived,), key_levels=("Produktgruppe",), profile=SCHLESWIG_HOLSTEIN
        )
    assert "already derives framework code '1.2.6'" in str(exc_derived.value)
    assert already_derived.describe() in str(exc_derived.value)

    # Two entries resolving to the same unit via different selectors fail naming the entry.
    dup_by_lk = Assign(
        plan_year=2026, level="Produktbudget", key="910101", code="1.2.8", reason="dup"
    )
    with pytest.raises(CorrectionsError) as exc_dup:
        match_assigns(units, (by_slug, dup_by_lk), profile=SCHLESWIG_HOLSTEIN)
    assert "Duplicate assign" in str(exc_dup.value)
    assert dup_by_lk.describe() in str(exc_dup.value)

    # Programmatically constructed invalid code fails naming the entry.
    bad_code = Assign(plan_year=2026, slug="produktbudget-910101", code="bad", reason="invalid")
    with pytest.raises(CorrectionsError) as exc_code:
        match_assigns(units, (bad_code,), profile=SCHLESWIG_HOLSTEIN)
    assert "not a valid product framework code" in str(exc_code.value)
    assert bad_code.describe() in str(exc_code.value)

    # Programmatically constructed unknown framework area fails naming the entry.
    bad_area = Assign(plan_year=2026, slug="produktbudget-910101", code="9.9.9", reason="area 9")
    with pytest.raises(CorrectionsError) as exc_area:
        match_assigns(units, (bad_area,), profile=SCHLESWIG_HOLSTEIN)
    assert "unknown product area" in str(exc_area.value)
    assert bad_area.describe() in str(exc_area.value)


def test_match_unit_moves_and_buildings_reject_unmatched_entries() -> None:
    """``match_unit_moves`` and ``match_unit_buildings`` fail naming any unmatched start-year entry."""
    from haushalt.instance import BuildingUnit, InstanceConfigError, MovedUnit
    from haushalt.structure import UnitMoveMatch, match_unit_buildings, match_unit_moves

    units = (
        UnitRef(2026, "Produktbudget", "120201", "produktbudget-120201", 1, "budget_plan"),
        UnitRef(2026, "Produktbudget", "430102", "produktbudget-430102", 1, "budget_plan"),
        UnitRef(2026, "Produktbudget", "440101", "produktbudget-440101", 1, "budget_plan"),
        UnitRef(2025, "Jahresabschluss", None, "jahresabschluss", 2, "annual_accounts"),
    )

    good_move = MovedUnit(plan_year=2026, slug="produktbudget-120201", year=2026, key="440101")
    move_res = match_unit_moves(units, (good_move,))
    assert move_res.by_index == {0: UnitMoveMatch(year=2026, key="440101", explicit=True)}
    assert move_res.warnings == ()

    missing_move = MovedUnit(plan_year=2026, slug="produktbudget-999999", year=2026, key="440104")
    with pytest.raises(InstanceConfigError) as exc_move:
        match_unit_moves(units, (missing_move,))
    assert missing_move.describe() in str(exc_move.value)

    good_bldg = BuildingUnit(
        from_plan_year=2026,
        building_slug="produktbudget-430102",
        task_slug="produktbudget-440101",
    )
    bldg_res = match_unit_buildings(units, (good_bldg,))
    assert bldg_res.by_index == {1: good_bldg}
    assert bldg_res.warnings == ()

    missing_bldg = BuildingUnit(
        from_plan_year=2026,
        building_slug="produktbudget-missing",
        task_slug="produktbudget-440101",
    )
    with pytest.raises(InstanceConfigError) as exc_b1:
        match_unit_buildings(units, (missing_bldg,))
    assert missing_bldg.describe() in str(exc_b1.value)

    missing_task = BuildingUnit(
        from_plan_year=2026,
        building_slug="produktbudget-430102",
        task_slug="produktbudget-missing",
    )
    with pytest.raises(InstanceConfigError) as exc_b2:
        match_unit_buildings(units, (missing_task,))
    assert missing_task.describe() in str(exc_b2.value)


def test_match_unit_moves_rejects_unmatched_destination_key_in_loaded_year() -> None:
    """Review 1 M1: explicit destination key in a loaded plan year must match a unit of that year."""
    from haushalt.instance import InstanceConfigError, MovedUnit
    from haushalt.structure import UnitMoveMatch, match_unit_moves

    units = (
        UnitRef(2026, "Produktbudget", "120103", "produktbudget-120103", 1, "budget_plan"),
        UnitRef(2026, "Produktbudget", "530101", "produktbudget-530101", 1, "budget_plan"),
    )

    # Wrong destination key "530110" in loaded plan year 2026 must abort naming the entry.
    bad_target = MovedUnit(plan_year=2026, slug="produktbudget-120103", year=2026, key="530110")
    with pytest.raises(InstanceConfigError) as exc_info:
        match_unit_moves(units, (bad_target,))
    assert "530110" in str(exc_info.value)
    assert bad_target.describe() in str(exc_info.value)

    # A move into a future year not among loaded plans cannot be checked yet and stays allowed.
    future_move = MovedUnit(plan_year=2026, slug="produktbudget-120103", year=2027, key="999999")
    assert match_unit_moves(units, (future_move,)).by_index == {
        0: UnitMoveMatch(year=2027, key="999999", explicit=True)
    }


def test_match_unit_moves_derives_from_moved_note_overrides_and_warns_without_abort(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Director Reqs 1-2: printed moved_note derives moves, explicit wins, missing target warns."""
    import logging

    from haushalt.instance import MovedUnit
    from haushalt.structure import UnitMoveMatch, match_unit_moves

    units = (
        UnitRef(
            2026,
            "Produktbudget",
            "120201",
            "produktbudget-120201",
            1,
            "budget_plan",
            name="Strandbad am Dieksee ab 2026: 440104",
        ),
        UnitRef(
            2026,
            "Produktbudget",
            "440104",
            "produktbudget-440104",
            1,
            "budget_plan",
            name="Strandbad am Dieksee",
        ),
        UnitRef(
            2026,
            "Produktbudget",
            "120999",
            "produktbudget-120999",
            1,
            "budget_plan",
            name="Fehldruck ab 2026: 888888",
        ),
    )

    with caplog.at_level(logging.WARNING, logger="haushalt.structure"):
        res = match_unit_moves(units, (), moved_note="ab {year}: {key}")

    assert res.by_index == {
        0: UnitMoveMatch(year=2026, key="440104", explicit=False),
        2: UnitMoveMatch(year=2026, key="888888", explicit=False),
    }
    assert len(res.warnings) == 1
    assert res.warnings[0][0] == 2026
    assert "Fehldruck ab 2026: 888888" in res.warnings[0][1]
    assert "888888" in res.warnings[0][1]

    # Explicit [[units.moved]] overrides a misprinted note cleanly with zero warnings.
    override = MovedUnit(plan_year=2026, slug="produktbudget-120999", year=2026, key="440104")
    res_override = match_unit_moves(units, (override,), moved_note="ab {year}: {key}")
    assert res_override.by_index[2] == UnitMoveMatch(year=2026, key="440104", explicit=True)
    assert res_override.warnings == ()


def test_match_unit_buildings_honors_to_plan_year_and_later_superseding_entry() -> None:
    """Director Req 3: building relation ends at to_plan_year or when superseded by a later entry."""
    from haushalt.instance import BuildingUnit
    from haushalt.structure import match_unit_buildings

    units = (
        UnitRef(2026, "Produktbudget", "430102", "produktbudget-430102", 1, "budget_plan"),
        UnitRef(2026, "Produktbudget", "440101", "produktbudget-440101", 1, "budget_plan"),
        UnitRef(2027, "Produktbudget", "430102", "produktbudget-430102", 2, "budget_plan"),
        UnitRef(2027, "Produktbudget", "440101", "produktbudget-440101", 2, "budget_plan"),
        UnitRef(2027, "Produktbudget", "440199", "produktbudget-440199", 2, "budget_plan"),
        UnitRef(2028, "Produktbudget", "430102", "produktbudget-430102", 3, "budget_plan"),
        UnitRef(2028, "Produktbudget", "440199", "produktbudget-440199", 3, "budget_plan"),
    )

    # Superseding entry in 2027 replaces 2026 entry without needing to_plan_year on 2026.
    b2026 = BuildingUnit(2026, "produktbudget-430102", "produktbudget-440101")
    b2027 = BuildingUnit(2027, "produktbudget-430102", "produktbudget-440199", to_plan_year=2027)
    res = match_unit_buildings(units, (b2026, b2027))
    assert res.by_index == {0: b2026, 2: b2027}
    assert (
        5 not in res.by_index
    )  # Ended after to_plan_year=2027 -> no match and no warning in 2028.
    assert res.warnings == ()


def test_resolve_refiled_check_status_accepts_profile_parameter() -> None:
    """M1: resolve_refiled_check_status reads its handed StateProfile rather than SH globals."""
    import inspect
    from dataclasses import replace

    from haushalt.structure import resolve_refiled_check_status
    from haushaltsrecht import SCHLESWIG_HOLSTEIN, Rule

    params = inspect.signature(resolve_refiled_check_status).parameters
    assert "profile" in params
    assert params["profile"].default is inspect.Parameter.empty

    # Under SH, row 10 has 9 summands (tolerance 4), so diff=3 after clearing the duplicate
    # problem resolves to "rounding". Under a custom profile whose form_rules give row 10 only
    # 2 summands (tolerance 1), the same note resolves to "failed".
    note = (
        "page 12: duplicate result table for Produktbudget 11110 (already on page 5); "
        "row 10 column 6: printed 100, computed 97 (rows)"
    )
    assert (
        resolve_refiled_check_status("result", "incomplete", note, profile=SCHLESWIG_HOLSTEIN)
        == "rounding"
    )
    custom_profile = replace(
        SCHLESWIG_HOLSTEIN,
        form_rules={
            **SCHLESWIG_HOLSTEIN.form_rules,
            "result": (Rule(total=10, plus=(1, 2)),),
        },
    )
    assert (
        resolve_refiled_check_status("result", "incomplete", note, profile=custom_profile)
        == "failed"
    )


@pytest.mark.parametrize("bad_key", ["12", "A1", "7110", "111201"])
def test_match_assigns_repairs_unfit_key_in_key_level(bad_key: str) -> None:
    """L1: corrections.toml [[assign]] can repair a key-level unit whose key does not fit."""
    units = (
        UnitRef(
            2027,
            "Produkt",
            bad_key,
            f"produkt-{bad_key.lower()}",
            load_id=1,
            code=None,
        ),
    )
    assign = Assign(
        plan_year=2027,
        slug=f"produkt-{bad_key.lower()}",
        code="1.1.1",
        reason="misprinted product key in 2027 plan",
    )
    matched = match_assigns(units, (assign,), key_levels=("Produkt",), profile=SCHLESWIG_HOLSTEIN)
    assert matched == {0: assign}


@pytest.mark.parametrize("bad_code", ["7.1", "1.26.0", "1.1.1.20.1"])
def test_match_assigns_repairs_unfit_printed_code(bad_code: str) -> None:
    """L1: corrections.toml [[assign]] can repair a unit whose printed code does not fit."""
    units = (
        UnitRef(
            2027,
            "Produktbudget",
            "1",
            "produktbudget-1",
            load_id=1,
            code=bad_code,
        ),
    )
    assign = Assign(
        plan_year=2027,
        slug="produktbudget-1",
        code="1.1.1.20",
        reason="misprinted framework code in 2027 plan",
    )
    matched = match_assigns(units, (assign,), key_levels=(), profile=SCHLESWIG_HOLSTEIN)
    assert matched == {0: assign}
