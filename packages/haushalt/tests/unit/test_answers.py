"""Unit tests for ``haushalt.answers`` on in-memory rows (no database)."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from haushalt.answers import (
    AmountRow,
    ProblemError,
    PublishedRelease,
    UnitRow,
    column_role,
    get_budget,
    get_lens,
    get_plan,
    get_unit,
    list_budgets,
    list_documents,
    load_release,
)
from haushalt.freeze import load_contract_validator
from haushaltsrecht import SCHLESWIG_HOLSTEIN, load_product_areas

pytestmark = pytest.mark.unit

NODE_ID_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _assert_tree_invariants(nodes: list[dict[str, Any]], plan_year: int) -> None:
    """Assert root-first, parents-before-children, unique valid ids, and child sums."""
    assert nodes, "Lens tree must contain at least the root node"
    assert nodes[0]["id"] == "root"
    assert nodes[0]["parent"] is None
    assert nodes[0]["kind"] == "root"

    seen_ids: set[str] = set()
    index_by_id: dict[str, int] = {}
    children_by_parent: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for idx, node in enumerate(nodes):
        node_id = node["id"]
        assert NODE_ID_PATTERN.fullmatch(node_id), f"Invalid node id {node_id!r}"
        assert node_id not in seen_ids, f"Duplicate node id {node_id!r}"
        seen_ids.add(node_id)
        index_by_id[node_id] = idx
        parent_id = node["parent"]
        if parent_id is not None:
            assert parent_id in index_by_id, f"Parent {parent_id!r} must appear before {node_id!r}"
            children_by_parent[parent_id].append(node)

    # Every sibling list is ordered by plan-year expenses descending, then label.
    for parent_id, children in children_by_parent.items():
        keys = []
        for child in children:
            plan_exp = next(
                (
                    entry["expenses"]
                    for entry in child["figures"]
                    if entry["role"] == "plan" and entry["fiscal_year"] == plan_year
                ),
                None,
            )
            keys.append(
                (1, 0, child["label"].casefold())
                if plan_exp is None
                else (0, -plan_exp, child["label"].casefold())
            )
        assert keys == sorted(keys), f"Siblings of {parent_id!r} out of order"

    # Every node with children has figures equal to the sum of its children's figures.
    nodes_by_id = {node["id"]: node for node in nodes}
    for parent_id, children in children_by_parent.items():
        parent_figures = nodes_by_id[parent_id]["figures"]
        child_maps = [
            {(f["fiscal_year"], f["role"]): f for f in child["figures"]}
            for child in children
            if child["figures"]
        ]
        for entry in parent_figures:
            key = (entry["fiscal_year"], entry["role"])
            for field in ("income", "expenses", "result"):
                expected = sum(
                    child_map[key][field]
                    for child_map in child_maps
                    if key in child_map and child_map[key][field] is not None
                )
                assert entry[field] == expected, (
                    f"Node {parent_id!r} {key} {field}={entry[field]} != sum(children)={expected}"
                )


def test_column_role_mapping() -> None:
    assert column_role("result", 2024, 2026) == "actual"
    assert column_role("plan", 2025, 2026) == "previous_plan"
    assert column_role("plan", 2026, 2026) == "plan"
    assert column_role("plan", 2027, 2026) == "planning"
    assert column_role("commitment", None, 2026) == "commitment"

    with pytest.raises(ValueError, match="fiscal_year"):
        column_role("plan", None, 2026)
    with pytest.raises(ValueError, match="Unsupported"):
        column_role("other", 2026, 2026)


def _held_back_tuples(release: PublishedRelease) -> list[tuple[Any, ...]]:
    return [
        (
            d.plan_year,
            d.sha256,
            h.unit_slug,
            h.level,
            h.key,
            h.unit_name,
            h.statement,
            h.part,
            h.reason,
            h.note_en,
        )
        for d in release.documents
        for h in d.held_back_tables
    ]


def test_list_budgets_get_budget_and_list_documents(sample_release: PublishedRelease) -> None:
    ars = sample_release.release.ars

    budgets = list_budgets(sample_release)
    assert budgets["release"]["label"] == "2026-12-17.1"
    assert budgets["release"]["licence"] == "CC-BY-4.0"
    assert budgets["budgets"] == [
        {"area": {"ars": ars, "name": "Musterstadt"}, "plan_years": [2026, 2025]}
    ]

    budget = get_budget(sample_release, ars)
    assert [plan["plan_year"] for plan in budget["plans"]] == [2026, 2025]
    assert budget["plans"][0]["units"] == 9
    assert budget["plans"][1]["units"] == 1

    docs = list_documents(sample_release, ars)
    assert [doc["plan_year"] for doc in docs["documents"]] == [2026, 2025]
    assert docs["documents"][0]["held_back"] == 1
    assert docs["documents"][0]["held_back_tables"] == [
        {
            "unit": {
                "slug": "produkt-99901",
                "level": "Produkt",
                "key": "99901",
                "name": "Sonderposten",
            },
            "statement": "financial",
            "part": 1,
            "reason": "check incomplete (row 43 could not be checked)",
        }
    ]
    assert docs["documents"][1]["held_back_tables"] == []


def test_plan_totals_and_figures_rules(sample_release: PublishedRelease) -> None:
    ars = sample_release.release.ars
    plan = get_plan(sample_release, ars, 2026)

    assert plan["units"] == 9
    assert plan["lenses"] == ["task", "department"]
    assert [(col["column"], col["role"], col["fiscal_year"]) for col in plan["columns"]] == [
        (1, "actual", 2024),
        (2, "previous_plan", 2025),
        (3, "plan", 2026),
        (4, "planning", 2027),
    ]
    # Sum of the 5 leaves only (budgetgruppe-500 has its own result table above leaf 55101
    # and must not be double-counted; extra item on row 26 of 11110 must not overwrite row 26).
    assert plan["totals"] == [
        {
            "fiscal_year": 2024,
            "role": "actual",
            "figure_kind": "preliminary_result",
            "income": 1390,
            "expenses": 1050,
            "result": 340,
        },
        {
            "fiscal_year": 2025,
            "role": "previous_plan",
            "figure_kind": "planned",
            "income": 1470,
            "expenses": 1120,
            "result": 350,
        },
        {
            "fiscal_year": 2026,
            "role": "plan",
            "figure_kind": "planned",
            "income": 1550,
            "expenses": 1670,
            "result": -120,
        },
        {
            "fiscal_year": 2027,
            "role": "planning",
            "figure_kind": "financial_planning",
            "income": 1630,
            "expenses": 1730,
            "result": -100,
        },
    ]


def test_department_lens_structure_ordering_and_sums(sample_release: PublishedRelease) -> None:
    ars = sample_release.release.ars
    tree = get_lens(sample_release, ars, 2026, "department")
    nodes = tree["nodes"]

    _assert_tree_invariants(nodes, plan_year=2026)

    # Top-level units ordered by 2026 expenses: 100 (950), 500 (600), 900 (120).
    top_children = [n["id"] for n in nodes if n["parent"] == "root"]
    assert top_children == ["budgetgruppe-100", "budgetgruppe-500", "sonderbudget-900"]

    # Inside budgetgruppe-100 (no result table): produktgruppe-111 (800) before 12101 (150).
    bg100_children = [n["id"] for n in nodes if n["parent"] == "budgetgruppe-100"]
    assert bg100_children == ["produktgruppe-111", "produktbudget-12101"]

    # Inside produktgruppe-111 (no result table): 11120 (500) before 11110 (300).
    pg111_children = [n["id"] for n in nodes if n["parent"] == "produktgruppe-111"]
    assert pg111_children == ["produktbudget-11120", "produktbudget-11110"]

    # Financial-only unit has empty figures and appears after siblings with result figures.
    by_id = {node["id"]: node for node in nodes}
    assert by_id["finanz-55199"]["figures"] == []
    assert [n["id"] for n in nodes if n["parent"] == "budgetgruppe-500"] == [
        "produktbudget-55101",
        "finanz-55199",
    ]
    # Parent without result table sums its descendant leaves.
    assert by_id["budgetgruppe-100"]["figures"][2] == {
        "fiscal_year": 2026,
        "role": "plan",
        "figure_kind": "planned",
        "income": 400,
        "expenses": 950,
        "result": -550,
    }


def test_task_lens_areas_groups_unassigned_labels_and_sums(
    sample_release: PublishedRelease,
) -> None:
    ars = sample_release.release.ars
    plan = get_plan(sample_release, ars, 2026)

    # Default empty product_areas.toml -> fallback "Produktbereich <digit>".
    tree = get_lens(sample_release, ars, 2026, "task")
    nodes = tree["nodes"]
    _assert_tree_invariants(nodes, plan_year=2026)

    by_id = {node["id"]: node for node in nodes}
    assert by_id["root"]["figures"] == plan["totals"]

    # Only leaves appear as unit nodes (5 leaves, not container units or financial-only unit).
    unit_nodes = [node for node in nodes if node["kind"] == "unit"]
    assert {node["id"] for node in unit_nodes} == {
        "produktbudget-11110",
        "produktbudget-11120",
        "produktbudget-12101",
        "produktbudget-55101",
        "sonderbudget-900",
    }

    # Top level under root: area-1 (950), area-5 (600), unassigned (120).
    assert [n["id"] for n in nodes if n["parent"] == "root"] == [
        "area-1",
        "area-5",
        "unassigned",
    ]
    assert by_id["area-1"]["label"] == "Zentrale Verwaltung"
    assert by_id["area-1"]["code"] == "1"
    assert by_id["area-5"]["label"] == "Gestaltung der Umwelt"
    assert by_id["area-5"]["code"] == "5"
    assert by_id["unassigned"]["kind"] == "unassigned"
    assert by_id["unassigned"]["code"] is None

    # Group 1.1.1 inherits the single matching unit's name ("Innere Verwaltung"),
    # holds two leaves ordered by 2026 expenses descending (11120: 500, 11110: 300).
    assert by_id["group-1-1-1"]["label"] == "Innere Verwaltung"
    assert by_id["group-1-1-1"]["code"] == "1.1.1"
    assert [n["id"] for n in nodes if n["parent"] == "group-1-1-1"] == [
        "produktbudget-11120",
        "produktbudget-11110",
    ]
    # Group 1.2.1 has no unit with exact code "1.2.1" -> fallback "Produktgruppe 1.2.1".
    assert by_id["group-1-2-1"]["label"] == "Produktgruppe 1.2.1"
    # Leaf without code hangs below unassigned.
    assert [n["id"] for n in nodes if n["parent"] == "unassigned"] == ["sonderbudget-900"]

    # Custom product_areas table overrides matching digits while keeping fallback for others.
    labelled = get_lens(sample_release, ars, 2026, "task", product_areas={"1": "Innere Verwaltung"})
    labelled_by_id = {node["id"]: node for node in labelled["nodes"]}
    assert labelled_by_id["area-1"]["label"] == "Innere Verwaltung"
    assert labelled_by_id["area-5"]["label"] == "Produktbereich 5"


def test_task_lens_ambiguous_group_code_falls_back(sample_release: PublishedRelease) -> None:
    """When two units share a group code with different names, fall back to Produktgruppe <code>."""
    extra_unit = UnitRow(
        plan_year=2026,
        slug="produktgruppe-111-alt",
        level="Produktgruppe",
        key="111-alt",
        code="1.1.1",
        name="Andere Bezeichnung",
        parent_slug="budgetgruppe-100",
    )
    ambiguous = replace(sample_release, units=(*sample_release.units, extra_unit))
    tree = get_lens(ambiguous, ambiguous.release.ars, 2026, "task")
    by_id = {node["id"]: node for node in tree["nodes"]}
    assert by_id["group-1-1-1"]["label"] == "Produktgruppe 1.1.1"


def test_get_unit_trails_children_and_tables(sample_release: PublishedRelease) -> None:
    ars = sample_release.release.ars

    # Coded leaf: full task trail (root -> area -> group -> unit) and department trail.
    leaf = get_unit(sample_release, ars, 2026, "produktbudget-11110")
    assert [node["id"] for node in leaf["trails"]["task"]] == [
        "root",
        "area-1",
        "group-1-1-1",
        "produktbudget-11110",
    ]
    assert [node["id"] for node in leaf["trails"]["department"]] == [
        "root",
        "budgetgruppe-100",
        "produktgruppe-111",
        "produktbudget-11110",
    ]
    assert leaf["children"] == []

    # Tables: result part 1 (summary), result part 2 (detailed), financial part 1 (with VE + null).
    assert [(t["statement"], t["part"], t["detailed"], t["check"]) for t in leaf["tables"]] == [
        ("result", 1, False, "exact"),
        ("result", 2, True, "exact"),
        ("financial", 1, False, "rounding"),
    ]
    fin_table = leaf["tables"][2]
    assert [
        (c["column"], c["kind"], c["role"], c["fiscal_year"]) for c in fin_table["columns"]
    ] == [
        (3, "plan", "plan", 2026),
        (5, "commitment", "commitment", None),
    ]
    # Row 1 has no commitment amount -> null in the commitment column.
    assert fin_table["lines"][0]["amounts"] == [120, None]
    assert fin_table["lines"][1]["amounts"] == [-180, 5000]

    # Result part 1 extra item has null for blank cells in columns 1, 2, 4.
    extra_line = leaf["tables"][0]["lines"][-1]
    assert extra_line["item"] == "3161000"
    assert extra_line["breakdown"] is False
    assert extra_line["amounts"] == [None, None, 9999, None]

    # Unassigned leaf: task trail is root -> unassigned -> unit.
    unassigned = get_unit(sample_release, ars, 2026, "sonderbudget-900")
    assert [node["id"] for node in unassigned["trails"]["task"]] == [
        "root",
        "unassigned",
        "sonderbudget-900",
    ]

    # Non-leaf container unit: task trail is root -> unit; children ordered by 2026 expenses.
    container = get_unit(sample_release, ars, 2026, "budgetgruppe-100")
    assert [node["id"] for node in container["trails"]["task"]] == ["root", "budgetgruppe-100"]
    assert [child["slug"] for child in container["children"]] == [
        "produktgruppe-111",
        "produktbudget-12101",
    ]
    assert container["tables"] == []

    # Financial-only unit (not a leaf): task trail is root -> unit.
    fin_only = get_unit(sample_release, ars, 2026, "finanz-55199")
    assert [node["id"] for node in fin_only["trails"]["task"]] == ["root", "finanz-55199"]


def test_problem_errors_carry_code_allowed_and_validate(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    ars = sample_release.release.ars
    validator = load_contract_validator(haushalt_openapi_spec)

    with pytest.raises(ProblemError) as area_err:
        get_budget(sample_release, "000000000000")
    assert area_err.value.code == "unknown_area"
    assert area_err.value.status == 404
    assert area_err.value.allowed == (ars,)
    validator.validate_component("Problem", "/v1/budget/000000000000", area_err.value.to_dict())

    with pytest.raises(ProblemError) as year_err:
        get_plan(sample_release, ars, 2019)
    assert year_err.value.code == "unknown_plan_year"
    assert year_err.value.allowed == ("2026", "2025")
    validator.validate_component(
        "Problem", f"/v1/budget/{ars}/plans/2019", year_err.value.to_dict()
    )

    with pytest.raises(ProblemError) as lens_err:
        get_lens(sample_release, ars, 2026, "other")
    assert lens_err.value.code == "unknown_lens"
    assert lens_err.value.allowed == ("task", "department")
    validator.validate_component(
        "Problem", f"/v1/budget/{ars}/plans/2026/lenses/other", lens_err.value.to_dict()
    )

    with pytest.raises(ProblemError) as unit_err:
        get_unit(sample_release, ars, 2026, "does-not-exist")
    assert unit_err.value.code == "unknown_unit"
    assert "produktbudget-11110" in unit_err.value.allowed
    validator.validate_component(
        "Problem",
        f"/v1/budget/{ars}/plans/2026/units/does-not-exist",
        unit_err.value.to_dict(),
    )


def test_load_product_areas_ships_the_six_areas_and_reads_tables(tmp_path: Path) -> None:
    shipped = load_product_areas()
    assert sorted(shipped) == ["1", "2", "3", "4", "5", "6"]
    assert shipped["6"] == "Zentrale Finanzleistungen"

    sectioned = tmp_path / "sectioned.toml"
    sectioned.write_text('[areas]\n"1" = "Innere Verwaltung"\n', encoding="utf-8")
    assert load_product_areas(sectioned) == {"1": "Innere Verwaltung"}

    flat = tmp_path / "flat.toml"
    flat.write_text('"5" = "Gestaltung der Umwelt"\n', encoding="utf-8")
    assert load_product_areas(flat) == {"5": "Gestaltung der Umwelt"}


def test_task_lens_omits_unassigned_when_every_leaf_has_a_code(
    sample_release: PublishedRelease,
) -> None:
    tree = get_lens(sample_release, sample_release.release.ars, 2025, "task")
    _assert_tree_invariants(tree["nodes"], plan_year=2025)
    assert all(node["kind"] != "unassigned" for node in tree["nodes"])


def test_sibling_tie_break_by_label_and_result_commitment_column_exclusion(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    ars = sample_release.release.ars
    # Add a commitment column on a result table and a second 2025 leaf with equal expenses (200)
    # whose label ("Abfallwirtschaft") sorts before "Steuerung".
    extra_unit = UnitRow(
        plan_year=2025,
        slug="produktbudget-11105",
        level="Produktbudget",
        key="11105",
        code="1.1.1.05",
        name="Abfallwirtschaft",
        parent_slug=None,
    )
    extra_amounts = [
        AmountRow(
            ars=ars,
            plan_year=2025,
            statement="result",
            unit_slug="produktbudget-11105",
            part=1,
            position=3,
            row_no=26,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Jahresergebnis",
            column_no=3,
            kind="plan",
            fiscal_year=2025,
            amount_eur=-100,
            check_status="exact",
            document_sha256="b" * 64,
            page=3,
        ),
        AmountRow(
            ars=ars,
            plan_year=2025,
            statement="result",
            unit_slug="produktbudget-11105",
            part=1,
            position=1,
            row_no=10,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Summe der Ertraege",
            column_no=3,
            kind="plan",
            fiscal_year=2025,
            amount_eur=100,
            check_status="exact",
            document_sha256="b" * 64,
            page=3,
        ),
        AmountRow(
            ars=ars,
            plan_year=2025,
            statement="result",
            unit_slug="produktbudget-11105",
            part=1,
            position=2,
            row_no=18,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Summe der Aufwendungen",
            column_no=3,
            kind="plan",
            fiscal_year=2025,
            amount_eur=200,
            check_status="exact",
            document_sha256="b" * 64,
            page=3,
        ),
        AmountRow(
            ars=ars,
            plan_year=2025,
            statement="result",
            unit_slug="produktbudget-11105",
            part=1,
            position=2,
            row_no=18,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Summe der Aufwendungen",
            column_no=5,
            kind="commitment",
            fiscal_year=None,
            amount_eur=500,
            check_status="exact",
            document_sha256="b" * 64,
            page=3,
        ),
    ]
    extended = replace(
        sample_release,
        units=(*sample_release.units, extra_unit),
        amounts=(*sample_release.amounts, *extra_amounts),
    )

    plan = get_plan(extended, ars, 2025)
    # Commitment column is in Plan.columns, excluded from ResultFigures totals.
    assert any(
        col["role"] == "commitment" and col["fiscal_year"] is None for col in plan["columns"]
    )
    assert all(fig["role"] != "commitment" for fig in plan["totals"])

    # Siblings with equal 2025 expenses (200) sort by label: Abfallwirtschaft before Steuerung.
    dept = get_lens(extended, ars, 2025, "department")
    assert [n["id"] for n in dept["nodes"] if n["parent"] == "root"] == [
        "produktbudget-11105",
        "produktbudget-11110",
    ]

    # Lines of produktbudget-11105 are sorted by position (1, 2, 3) despite out-of-order input.
    unit_detail = get_unit(extended, ars, 2025, "produktbudget-11105")
    assert [line["row"] for line in unit_detail["tables"][0]["lines"]] == [10, 18, 26]
    assert unit_detail["tables"][0]["lines"][0]["amounts"] == [100, None]
    assert unit_detail["tables"][0]["lines"][1]["amounts"] == [200, 500]

    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getPlan", f"/v1/budget/{ars}/plans/2025", plan)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2025/lenses/department", dept)
    validator.validate(
        "getUnit", f"/v1/budget/{ars}/plans/2025/units/produktbudget-11105", unit_detail
    )


def test_load_release_queries_only_published_and_raises_unknown_release(
    sample_release: PublishedRelease,
) -> None:
    """Verify ``load_release`` queries only ``published.*`` tables and handles missing labels."""
    executed_sql: list[str] = []

    class FakeCursor:
        def __init__(self, responses: list[Any]) -> None:
            self._responses = list(responses)
            self._current: Any = None

        def __enter__(self) -> FakeCursor:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> FakeCursor:
            executed_sql.append(query)
            self._current = self._responses.pop(0)
            return self

        def fetchone(self) -> Any:
            return self._current

        def fetchall(self) -> Any:
            return self._current

    class FakeConnection:
        def __init__(self, responses: list[Any]) -> None:
            self._responses = responses

        def cursor(self) -> FakeCursor:
            return FakeCursor(self._responses)

    rel = sample_release.release
    conn_ok: Any = FakeConnection(
        [
            (
                rel.release_id,
                rel.dataset_id,
                rel.label,
                rel.released_at,
                rel.licence,
                f"{rel.ars}   ",  # padded char(12)
                rel.area_name,
                rel.note,
            ),
            [
                (
                    d.plan_year,
                    d.kind,
                    d.title,
                    d.official_url,
                    d.sha256,
                    d.pages,
                    d.fetched_at,
                    d.tables,
                    d.held_back,
                )
                for d in sample_release.documents
            ],
            _held_back_tuples(sample_release),
            [],
            [
                (
                    u.plan_year,
                    u.slug,
                    u.level,
                    u.key,
                    u.code,
                    u.name,
                    u.parent_slug,
                    u.is_whole_budget,
                    u.moved_to_year,
                    u.moved_to_key,
                    u.building_for_slug,
                )
                for u in sample_release.units
            ],
            [
                (
                    a.ars,
                    a.plan_year,
                    a.statement,
                    a.unit_slug,
                    a.part,
                    a.position,
                    a.row_no,
                    a.item_no,
                    a.breakdown,
                    a.is_total,
                    list(a.account_groups),
                    a.label,
                    a.column_no,
                    a.kind,
                    a.fiscal_year,
                    a.amount_eur,
                    a.check_status,
                    a.document_sha256,
                    a.page,
                )
                for a in sample_release.amounts
            ],
            [],
            [],
            [
                (
                    f"{c.ars} ",
                    c.fiscal_year,
                    c.view_basis,
                    c.section,
                    c.slug_en,
                    c.status,
                    c.accounts_sum_eur,
                    c.printed_row_eur,
                    c.gap_eur,
                    c.unreported_count,
                )
                for c in sample_release.income_checks
            ],
            [
                (
                    f"{c.ars} ",
                    c.fiscal_year,
                    c.view_basis,
                    c.source_kind,
                    c.source_plan_year,
                    c.column_role,
                    c.status,
                    c.root_income_eur,
                    c.income_sum_eur,
                    c.income_gap_eur,
                    c.income_tolerance_eur,
                    c.root_expenses_eur,
                    c.expenses_sum_eur,
                    c.expenses_gap_eur,
                    c.expenses_tolerance_eur,
                )
                for c in sample_release.flow_checks
            ],
            [
                (
                    f"{c.ars} ",
                    c.fiscal_year,
                    c.view_basis,
                    c.source_kind,
                    c.source_plan_year,
                    c.column_role,
                    c.is_accounts_fallback,
                    c.status,
                    c.units_sum_eur,
                    c.root_total_eur,
                    c.undistributed_eur,
                    c.gap_eur,
                    c.unit_count,
                    list(c.whole_budget_diffs),
                )
                for c in sample_release.investment_checks
            ],
            [
                (
                    f"{c.ars} ",
                    c.fiscal_year,
                    c.view_basis,
                    c.source_plan_year,
                    c.column_role,
                    list(c.whole_budget_diffs),
                )
                for c in sample_release.result_checks
            ],
            [
                (
                    f"{c.ars} ",
                    c.plan_year,
                    c.supplement_count,
                    c.status,
                    c.result_overall_status,
                    c.financial_overall_status,
                    c.commitment_status,
                    c.changed_units_count,
                    c.derived_units_count,
                    c.changed_tables_count,
                    c.dropped_items_count,
                    c.tax_overview_changed_count,
                    c.tax_overview_unchanged_count,
                )
                for c in sample_release.supplement_checks
            ],
            [
                (
                    f"{c.ars} ",
                    f"{c.sha256} ",
                    c.doc_kind,
                    c.plan_year,
                    c.status,
                    c.total_corrections_count,
                    c.group_count,
                    c.root_result_affected_count,
                    c.root_result_short_changed_count,
                    c.root_financial_affected_count,
                    c.root_financial_short_changed_count,
                    c.unused_row_corrections_count,
                    c.held_back_result_count,
                    c.held_back_financial_count,
                    list(c.confirmed_complete_columns),
                )
                for c in sample_release.caveat_checks
            ],
            [
                (
                    f"{c.ars} ",
                    c.plan_year,
                    c.view,
                    c.status,
                    c.shared_unit_count,
                    c.financial_unit_count,
                )
                for c in sample_release.lens_unit_checks
            ],
            [
                (
                    f"{c.sha256} ",
                    c.doc_kind,
                    c.plan_year,
                    c.status,
                    c.rolls_forward,
                    c.opening_unpopulated,
                    list(c.columns),
                    list(c.breaks),
                )
                for c in sample_release.cash_checks
            ],
            [
                (
                    c.fiscal_year,
                    c.column_no,
                    c.column_fiscal_year,
                    c.role,
                    c.cell_count,
                    c.nonzero_count,
                    c.filled,
                    c.reason,
                )
                for c in sample_release.accounts_column_checks
            ],
            (0,),
            [],
            [],
            [
                (
                    t.position,
                    t.schedule,
                    t.legal_reference,
                    t.title,
                    t.source_kind,
                    t.source_plan_year,
                    t.source_supplement,
                    t.document_sha256,
                    list(t.pages),
                    list(t.source_lines),
                    t.unit_eur,
                    t.is_empty_notice,
                    t.empty_notice_text,
                    t.check_status,
                    t.check_notes,
                    dict(t.footnotes) if t.footnotes else None,
                )
                for t in sample_release.schedule_tables
            ],
            [
                (
                    r.position,
                    r.schedule,
                    r.source_kind,
                    r.source_plan_year,
                    r.source_supplement,
                    r.document_sha256,
                    r.row_order,
                    r.row_key,
                    r.printed_label,
                    r.section,
                    r.is_total,
                    r.page,
                    r.source_line,
                )
                for r in sample_release.schedule_rows
            ],
            [
                (
                    a.position,
                    a.schedule,
                    a.row_key,
                    a.printed_label,
                    a.section,
                    a.is_total,
                    a.column_meaning,
                    a.basis,
                    a.basis_inferred,
                    a.fiscal_year,
                    a.as_of_date,
                    a.maturity_year,
                    a.maturity_open_ended,
                    a.amount,
                    a.unit,
                    a.precision_eur,
                    a.source_kind,
                    a.source_plan_year,
                    a.source_supplement,
                    a.document_sha256,
                    a.page,
                    a.source_line,
                    a.selected,
                    a.footnote,
                )
                for a in sample_release.schedule_amounts
            ],
            [
                (
                    c.position,
                    c.schedule,
                    c.check_kind,
                    c.subject,
                    c.fiscal_year,
                    c.as_of_date,
                    c.status,
                    c.expected_amount,
                    c.observed_amount,
                    c.diff_amount,
                    c.tolerance,
                    c.unit,
                    c.source_kind,
                    c.source_plan_year,
                    c.source_supplement,
                    c.document_sha256,
                    c.page,
                    c.source_line,
                    c.other_schedule,
                    c.other_document_sha256,
                    c.other_page,
                    c.observed_basis,
                    c.expected_basis,
                    c.note,
                    c.note_en,
                )
                for c in sample_release.schedule_checks
            ],
        ]
    )
    loaded = load_release(conn_ok, release="latest", profile=SCHLESWIG_HOLSTEIN)
    assert loaded == sample_release
    assert len(executed_sql) == 24
    for query in executed_sql:
        assert "FROM published." in query
        assert "core." not in query
        assert "haushalt." not in query

    # Missing release label raises ProblemError with available labels.
    conn_missing: Any = FakeConnection([None, [("2026-12-17.1",), ("2026-12-10.1",)]])
    with pytest.raises(ProblemError) as err:
        load_release(conn_missing, release="2099-01-01.1", profile=SCHLESWIG_HOLSTEIN)
    assert err.value.code == "unknown_release"
    assert err.value.allowed == ("2026-12-17.1", "2026-12-10.1")


def test_first_result_table_part_wins_over_detailed_part_2(
    sample_release: PublishedRelease,
) -> None:
    """Figures and plan totals must come from part 1 even when part 2 prints different row-18 values."""
    ars = sample_release.release.ars
    tweaked_amounts = tuple(
        replace(row, amount_eur=row.amount_eur + 500)
        if (
            row.plan_year == 2026
            and row.unit_slug == "produktbudget-11110"
            and row.statement == "result"
            and row.part == 2
            and row.row_no == 18
            and row.item_no is None
        )
        else row
        for row in sample_release.amounts
    )
    modified = replace(sample_release, amounts=tweaked_amounts)

    assert get_plan(modified, ars, 2026)["totals"] == get_plan(sample_release, ars, 2026)["totals"]

    for lens in ("department", "task"):
        tree = get_lens(modified, ars, 2026, lens)
        by_id = {node["id"]: node for node in tree["nodes"]}
        plan_fig = next(
            f for f in by_id["produktbudget-11110"]["figures"] if f["fiscal_year"] == 2026
        )
        assert plan_fig["expenses"] == 300

    detail = get_unit(modified, ars, 2026, "produktbudget-11110")
    part1_row18 = next(
        line for line in detail["tables"][0]["lines"] if line["row"] == 18 and line["item"] is None
    )
    part2_row18 = next(
        line for line in detail["tables"][1]["lines"] if line["row"] == 18 and line["item"] is None
    )
    assert part1_row18["amounts"][2] == 300
    assert part2_row18["amounts"][2] == 800


def test_department_lens_keeps_printed_parent_and_leaf_sum_root_when_they_differ(
    sample_release: PublishedRelease,
) -> None:
    """When a printed parent differs from its leaves in a non-plan year, keep printed unit and leaf-sum root."""
    ars = sample_release.release.ars
    tweaked_amounts = tuple(
        replace(row, amount_eur=row.amount_eur + 1)
        if (
            row.plan_year == 2026
            and row.unit_slug == "budgetgruppe-500"
            and row.statement == "result"
            and row.row_no == 18
            and row.fiscal_year == 2024
        )
        else row
        for row in sample_release.amounts
    )
    modified = replace(sample_release, amounts=tweaked_amounts)

    plan = get_plan(modified, ars, 2026)
    dept = get_lens(modified, ars, 2026, "department")
    task = get_lens(modified, ars, 2026, "task")

    _assert_tree_invariants(task["nodes"], plan_year=2026)

    dept_by_id = {node["id"]: node for node in dept["nodes"]}
    task_by_id = {node["id"]: node for node in task["nodes"]}

    # Root stays equal to Plan.totals and the task lens root (sum of leaves = 1050 in 2024).
    assert dept_by_id["root"]["figures"] == plan["totals"] == task_by_id["root"]["figures"]
    root_2024 = next(f for f in dept_by_id["root"]["figures"] if f["fiscal_year"] == 2024)
    assert root_2024["expenses"] == 1050

    # Printed parent keeps its own printed 2024 expenses (251) while its leaf keeps 250.
    parent_2024 = next(
        f for f in dept_by_id["budgetgruppe-500"]["figures"] if f["fiscal_year"] == 2024
    )
    leaf_2024 = next(
        f for f in dept_by_id["produktbudget-55101"]["figures"] if f["fiscal_year"] == 2024
    )
    assert parent_2024["expenses"] == 251
    assert leaf_2024["expenses"] == 250


def test_task_lens_places_one_and_two_part_codes_directly_under_their_area(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Leaves with 1- or 2-part framework codes belong under their product area, not unassigned."""
    ars = sample_release.release.ars
    sha_2026 = sample_release.documents[0].sha256

    extra_units = (
        UnitRow(2026, "bereich-12", "Produktbereich", "12", "1.2", "Sicherheit", None),
        UnitRow(2026, "bereich-3", "Produktbereich", "3", "3", "Soziales", None),
    )
    extra_amounts = [
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="result",
            unit_slug=slug,
            part=1,
            position=pos,
            row_no=row_no,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label=f"Row {row_no}",
            column_no=3,
            kind="plan",
            fiscal_year=2026,
            amount_eur=val,
            check_status="exact",
            document_sha256=sha_2026,
            page=11,
        )
        for slug, (inc, exp, res) in (("bereich-12", (30, 70, -40)), ("bereich-3", (10, 40, -30)))
        for pos, (row_no, val) in enumerate(((10, inc), (18, exp), (26, res)), start=1)
    ]
    extended = replace(
        sample_release,
        units=(*sample_release.units, *extra_units),
        amounts=(*sample_release.amounts, *extra_amounts),
    )

    tree = get_lens(extended, ars, 2026, "task")
    _assert_tree_invariants(tree["nodes"], plan_year=2026)
    by_id = {node["id"]: node for node in tree["nodes"]}

    assert by_id["bereich-12"]["parent"] == "area-1"
    assert by_id["bereich-3"]["parent"] == "area-3"
    assert by_id["area-3"]["parent"] == "root"
    assert by_id["area-3"]["code"] == "3"

    # Area 1 plan-year expenses increase from 950 to 1020 (+70).
    area1_2026 = next(f for f in by_id["area-1"]["figures"] if f["fiscal_year"] == 2026)
    assert area1_2026["expenses"] == 1020

    # Unassigned still holds only the codeless sonderbudget-900.
    unassigned_kids = [n["id"] for n in tree["nodes"] if n["parent"] == "unassigned"]
    assert unassigned_kids == ["sonderbudget-900"]

    unit_12 = get_unit(extended, ars, 2026, "bereich-12")
    assert [n["id"] for n in unit_12["trails"]["task"]] == ["root", "area-1", "bereich-12"]
    unit_3 = get_unit(extended, ars, 2026, "bereich-3")
    assert [n["id"] for n in unit_3["trails"]["task"]] == ["root", "area-3", "bereich-3"]

    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/task", tree)
    validator.validate("getUnit", f"/v1/budget/{ars}/plans/2026/units/bereich-12", unit_12)
    validator.validate("getUnit", f"/v1/budget/{ars}/plans/2026/units/bereich-3", unit_3)


def test_build_frozen_answers_reuses_plan_context_once_per_plan_year(
    sample_release: PublishedRelease,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Freezing all answers for a release must build each plan's context only once, not per unit."""
    from haushalt import answers as answers_mod
    from haushalt.freeze import build_frozen_answers

    calls: list[int] = []
    original = answers_mod._build_plan_context

    def counting_build(data: PublishedRelease, plan_year: int) -> Any:
        calls.append(plan_year)
        return original(data, plan_year)

    monkeypatch.setattr(answers_mod, "_build_plan_context", counting_build)
    answers = build_frozen_answers(sample_release)

    assert len(answers) == 42
    assert sorted(calls) == [2025, 2026]


def test_live_connection_queries_skip_unneeded_tables_and_scope_amounts_by_plan_year(
    sample_release: PublishedRelease,
) -> None:
    """Per-request connection calls avoid reading unused tables or other plan years' amounts."""
    ars = sample_release.release.ars
    rel = sample_release.release
    rel_row = (
        rel.release_id,
        rel.dataset_id,
        rel.label,
        rel.released_at,
        rel.licence,
        rel.ars,
        rel.area_name,
        rel.note,
    )
    doc_rows = [
        (
            d.plan_year,
            d.kind,
            d.title,
            d.official_url,
            d.sha256,
            d.pages,
            d.fetched_at,
            d.tables,
            d.held_back,
        )
        for d in sample_release.documents
    ]
    unit_rows = [
        (
            u.plan_year,
            u.slug,
            u.level,
            u.key,
            u.code,
            u.name,
            u.parent_slug,
            u.is_whole_budget,
            u.moved_to_year,
            u.moved_to_key,
            u.building_for_slug,
        )
        for u in sample_release.units
    ]
    amount_rows_2026 = [
        (
            a.ars,
            a.plan_year,
            a.statement,
            a.unit_slug,
            a.part,
            a.position,
            a.row_no,
            a.item_no,
            a.breakdown,
            a.is_total,
            list(a.account_groups),
            a.label,
            a.column_no,
            a.kind,
            a.fiscal_year,
            a.amount_eur,
            a.check_status,
            a.document_sha256,
            a.page,
        )
        for a in sample_release.amounts
        if a.plan_year == 2026
    ]

    class _RecordingCursor:
        def __init__(self, log: list[tuple[str, tuple[Any, ...]]]) -> None:
            self._log = log
            self._one: Any = None
            self._all: Any = []

        def __enter__(self) -> _RecordingCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _RecordingCursor:
            compact = " ".join(query.split())
            self._log.append((compact, params))
            if "FROM published.release" in compact:
                self._one = rel_row
            elif "FROM published.haushalt_document" in compact:
                self._all = doc_rows
            elif "FROM published.haushalt_held_back" in compact:
                self._all = _held_back_tuples(sample_release)
            elif "FROM published.haushalt_correction" in compact:
                self._all = []
            elif "FROM published.haushalt_unit" in compact:
                self._all = unit_rows
            elif "FROM published.haushalt_lens_unit_check" in compact:
                if "plan_year = %s" in compact:
                    target_year = int(params[1])
                    self._all = [
                        (
                            c.ars,
                            c.plan_year,
                            c.view,
                            c.status,
                            c.shared_unit_count,
                            c.financial_unit_count,
                        )
                        for c in sample_release.lens_unit_checks
                        if c.plan_year == target_year
                    ]
                else:
                    self._all = [
                        (
                            c.ars,
                            c.plan_year,
                            c.view,
                            c.status,
                            c.shared_unit_count,
                            c.financial_unit_count,
                        )
                        for c in sample_release.lens_unit_checks
                    ]
            elif "FROM published.haushalt_cash_check" in compact:
                self._all = [
                    (
                        c.sha256,
                        c.doc_kind,
                        c.plan_year,
                        c.status,
                        c.rolls_forward,
                        c.opening_unpopulated,
                        list(c.columns),
                        list(c.breaks),
                    )
                    for c in sample_release.cash_checks
                ]
            elif "FROM published.haushalt_accounts_column_check" in compact:
                self._all = [
                    (
                        c.fiscal_year,
                        c.column_no,
                        c.column_fiscal_year,
                        c.role,
                        c.cell_count,
                        c.nonzero_count,
                        c.filled,
                        c.reason,
                    )
                    for c in sample_release.accounts_column_checks
                ]
            elif "FROM published.haushalt_amount" in compact:
                self._all = amount_rows_2026
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> Any:
            return self._all

    class _RecordingConn:
        def __init__(self) -> None:
            self.log: list[tuple[str, tuple[Any, ...]]] = []

        def cursor(self) -> _RecordingCursor:
            return _RecordingCursor(self.log)

    conn_list: Any = _RecordingConn()
    assert list_budgets(conn_list, profile=SCHLESWIG_HOLSTEIN) == list_budgets(sample_release)
    assert all("haushalt_amount" not in q and "haushalt_unit" not in q for q, _ in conn_list.log)

    conn_docs: Any = _RecordingConn()
    assert list_documents(conn_docs, ars, profile=SCHLESWIG_HOLSTEIN) == list_documents(
        sample_release, ars
    )
    assert all("haushalt_amount" not in q and "haushalt_unit" not in q for q, _ in conn_docs.log)

    conn_unit: Any = _RecordingConn()
    assert get_unit(
        conn_unit, ars, 2026, "produktbudget-11110", profile=SCHLESWIG_HOLSTEIN
    ) == get_unit(sample_release, ars, 2026, "produktbudget-11110")
    amount_queries = [(q, p) for q, p in conn_unit.log if "published.haushalt_amount" in q]
    assert len(amount_queries) == 1
    assert "plan_year = %s" in amount_queries[0][0]
    assert 2026 in amount_queries[0][1]


def test_answers_do_not_share_mutable_state_between_calls(
    sample_release: PublishedRelease,
) -> None:
    """Mutating a returned answer dict must never affect subsequent calls on the same release."""
    import copy

    ars = sample_release.release.ars
    plan_before = copy.deepcopy(get_plan(sample_release, ars, 2026))
    dept_before = copy.deepcopy(get_lens(sample_release, ars, 2026, "department"))
    task_before = copy.deepcopy(get_lens(sample_release, ars, 2026, "task"))
    budget_before = copy.deepcopy(get_budget(sample_release, ars))

    plan_mutated = get_plan(sample_release, ars, 2026)
    plan_mutated["totals"][0]["expenses"] = 999_999
    plan_mutated["totals"][0]["injected"] = True

    dept_mutated = get_lens(sample_release, ars, 2026, "department")
    sonder = next(node for node in dept_mutated["nodes"] if node["id"] == "sonderbudget-900")
    for fig in sonder["figures"]:
        if fig["fiscal_year"] == 2026:
            fig["expenses"] = 999_999

    assert get_plan(sample_release, ars, 2026) == plan_before
    assert get_lens(sample_release, ars, 2026, "department") == dept_before
    assert get_lens(sample_release, ars, 2026, "task") == task_before
    assert get_budget(sample_release, ars) == budget_before


def test_scoped_connection_queries_match_in_memory_and_borrow_cross_year_group_names(
    sample_release: PublishedRelease,
) -> None:
    """Scoped plan-year DB loads must match in-memory answers, including cross-year group labels."""
    ars = sample_release.release.ars
    rel = sample_release.release
    rel_row = (
        rel.release_id,
        rel.dataset_id,
        rel.label,
        rel.released_at,
        rel.licence,
        rel.ars,
        rel.area_name,
        rel.note,
    )
    doc_rows = [
        (
            d.plan_year,
            d.kind,
            d.title,
            d.official_url,
            d.sha256,
            d.pages,
            d.fetched_at,
            d.tables,
            d.held_back,
        )
        for d in sample_release.documents
    ]
    unit_rows = [
        (
            u.plan_year,
            u.slug,
            u.level,
            u.key,
            u.code,
            u.name,
            u.parent_slug,
            u.is_whole_budget,
            u.moved_to_year,
            u.moved_to_key,
            u.building_for_slug,
        )
        for u in sample_release.units
    ]

    def _amount_tuple(a: AmountRow) -> tuple[Any, ...]:
        return (
            a.ars,
            a.plan_year,
            a.statement,
            a.unit_slug,
            a.part,
            a.position,
            a.row_no,
            a.item_no,
            a.breakdown,
            a.is_total,
            list(a.account_groups),
            a.label,
            a.column_no,
            a.kind,
            a.fiscal_year,
            a.amount_eur,
            a.check_status,
            a.document_sha256,
            a.page,
        )

    class _YearFilteringCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: Any = []

        def __enter__(self) -> _YearFilteringCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _YearFilteringCursor:
            compact = " ".join(query.split())
            if "FROM published.release" in compact:
                self._one = rel_row
            elif "FROM published.haushalt_document" in compact:
                self._all = doc_rows
            elif "FROM published.haushalt_held_back" in compact:
                self._all = _held_back_tuples(sample_release)
            elif "FROM published.haushalt_correction" in compact:
                self._all = []
            elif "FROM published.haushalt_unit" in compact:
                self._all = unit_rows
            elif "FROM published.haushalt_lens_unit_check" in compact:
                if "plan_year = %s" in compact:
                    target_year = int(params[1])
                    self._all = [
                        (
                            c.ars,
                            c.plan_year,
                            c.view,
                            c.status,
                            c.shared_unit_count,
                            c.financial_unit_count,
                        )
                        for c in sample_release.lens_unit_checks
                        if c.plan_year == target_year
                    ]
                else:
                    self._all = [
                        (
                            c.ars,
                            c.plan_year,
                            c.view,
                            c.status,
                            c.shared_unit_count,
                            c.financial_unit_count,
                        )
                        for c in sample_release.lens_unit_checks
                    ]
            elif "FROM published.haushalt_cash_check" in compact:
                self._all = [
                    (
                        c.sha256,
                        c.doc_kind,
                        c.plan_year,
                        c.status,
                        c.rolls_forward,
                        c.opening_unpopulated,
                        list(c.columns),
                        list(c.breaks),
                    )
                    for c in sample_release.cash_checks
                ]
            elif "FROM published.haushalt_accounts_column_check" in compact:
                self._all = [
                    (
                        c.fiscal_year,
                        c.column_no,
                        c.column_fiscal_year,
                        c.role,
                        c.cell_count,
                        c.nonzero_count,
                        c.filled,
                        c.reason,
                    )
                    for c in sample_release.accounts_column_checks
                ]
            elif "FROM published.haushalt_amount" in compact:
                if "plan_year = %s" in compact:
                    target_year = int(params[1])
                    self._all = [
                        _amount_tuple(a)
                        for a in sample_release.amounts
                        if a.plan_year == target_year
                    ]
                else:
                    self._all = [_amount_tuple(a) for a in sample_release.amounts]
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> Any:
            return self._all

    class _YearFilteringConn:
        def cursor(self) -> _YearFilteringCursor:
            return _YearFilteringCursor()

    conn: Any = _YearFilteringConn()
    assert get_plan(conn, ars, 2025, profile=SCHLESWIG_HOLSTEIN) == get_plan(
        sample_release, ars, 2025
    )
    task_2025 = get_lens(conn, ars, 2025, "task", profile=SCHLESWIG_HOLSTEIN)
    assert task_2025 == get_lens(sample_release, ars, 2025, "task")
    # Plan 2025 has no group-1.1.1 unit of its own; it must still borrow 2026's label.
    by_id = {node["id"]: node for node in task_2025["nodes"]}
    assert by_id["group-1-1-1"]["label"] == "Innere Verwaltung"
    assert get_lens(conn, ars, 2025, "department", profile=SCHLESWIG_HOLSTEIN) == get_lens(
        sample_release, ars, 2025, "department"
    )
    assert get_unit(conn, ars, 2025, "produktbudget-11110", profile=SCHLESWIG_HOLSTEIN) == get_unit(
        sample_release, ars, 2025, "produktbudget-11110"
    )


def test_build_frozen_answers_handles_large_release_with_exact_totals(
    sample_release: PublishedRelease,
) -> None:
    """Freezing 300 units (~12,000 amounts) completes rapidly and computes exact totals."""
    from haushalt.freeze import build_frozen_answers

    ars = sample_release.release.ars
    doc = sample_release.documents[0]
    unit_count = 300
    units: list[UnitRow] = []
    amounts: list[AmountRow] = []
    for idx in range(1, unit_count + 1):
        slug = f"produktbudget-{idx:05d}"
        area_digit = ((idx - 1) % 6) + 1
        group_digit = ((idx - 1) // 60) + 1
        prod_num = (idx - 1) % 60
        code = f"{area_digit}.1.{group_digit}.{prod_num:02d}"
        units.append(
            UnitRow(2026, slug, "Produktbudget", f"{idx:05d}", code, f"Einheit {idx}", None)
        )
        for col_no, (kind, fy) in enumerate(
            (("result", 2024), ("plan", 2025), ("plan", 2026), ("plan", 2027)), start=1
        ):
            for pos, (row_no, is_total, val) in enumerate(
                (
                    (1, False, 100),
                    (2, False, 50),
                    (3, False, 50),
                    (10, True, 200),
                    (11, False, 120),
                    (12, False, 80),
                    (13, False, 50),
                    (18, True, 250),
                    (19, True, -50),
                    (26, True, -50),
                ),
                start=1,
            ):
                amounts.append(
                    AmountRow(
                        ars=ars,
                        plan_year=2026,
                        statement="result",
                        unit_slug=slug,
                        part=1,
                        position=pos,
                        row_no=row_no,
                        item_no=None,
                        breakdown=None,
                        is_total=is_total,
                        account_groups=(),
                        label=f"Zeile {row_no}",
                        column_no=col_no,
                        kind=kind,
                        fiscal_year=fy,
                        amount_eur=val,
                        check_status="exact",
                        document_sha256=doc.sha256,
                        page=idx,
                    )
                )

    from haushalt.answers import compute_lens_unit_checks
    from haushalt.caveats import compute_caveat_checks
    from haushalt.income import compute_income_checks
    from haushalt.series import (
        compute_flow_checks,
        compute_investment_checks,
        compute_result_checks,
    )
    from haushalt.supplements_api import compute_supplement_checks

    large = replace(
        sample_release,
        documents=(doc,),
        units=tuple(units),
        amounts=tuple(amounts),
    )
    large = replace(
        large,
        income_checks=compute_income_checks(large),
        flow_checks=compute_flow_checks(large),
        investment_checks=compute_investment_checks(large),
        result_checks=compute_result_checks(large),
        supplement_checks=compute_supplement_checks(large),
        caveat_checks=compute_caveat_checks(large),
        lens_unit_checks=compute_lens_unit_checks(large),
    )
    answers = build_frozen_answers(large)
    # 1 listBudgets + 1 getBudget + 1 listDocuments + 1 getTaxOverview + 1 getSchedules + 1 getTopics
    # + 1 getSeries + 1 getSupplements + 1 getCaveats + 1 getPlan + 2 getLens + 300 getUnit
    # + 4 getIncome (2024..2027) + 3*3 comparisons/flow/investments (2024..2026) = 325
    assert len(answers) == 25 + unit_count
    plan_payload = next(payload for op, _addr, payload in answers if op == "getPlan")
    plan_2026 = next(t for t in plan_payload["totals"] if t["fiscal_year"] == 2026)
    assert plan_2026 == {
        "fiscal_year": 2026,
        "role": "plan",
        "figure_kind": "planned",
        "income": 200 * unit_count,
        "expenses": 250 * unit_count,
        "result": -50 * unit_count,
    }


def test_get_lens_department_reads_overall_gesamthaushalt_figures_and_kinds(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Department lens reads Muster 1 rows (10/17/22) for Gesamthaushalt and emits contract-valid kinds."""
    from haushalt.freeze import load_contract_validator

    ars = sample_release.release.ars
    doc = sample_release.documents[0]
    units = (
        UnitRow(2026, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
        UnitRow(
            2026,
            "budgetgruppe-1001",
            "Budgetgruppe",
            "1001",
            "1.1.1",
            "Verwaltung",
            "gesamthaushalt",
        ),
    )
    overall_lines = (
        (1, False, "Steuern", 1000),
        (10, True, "Ertraege", 1000),
        (11, False, "Personalaufwendungen", 700),
        (17, True, "Aufwendungen", 700),
        (18, True, "Ergebnis der laufenden Verwaltungstaetigkeit", 300),
        (19, False, "Finanzertraege", 10),
        (20, False, "Zinsen", 60),
        (21, True, "Finanzergebnis", -50),
        (22, True, "Jahresergebnis", 250),
    )
    partial_lines = (
        (1, False, "Steuern", 1000),
        (10, True, "Ertraege", 1000),
        (11, False, "Personalaufwendungen", 700),
        (18, True, "Aufwendungen", 700),
        (19, True, "Ergebnis der laufenden Verwaltungstaetigkeit", 300),
        (20, False, "Finanzertraege", 10),
        (21, False, "Zinsen", 60),
        (22, True, "Finanzergebnis", -50),
        (23, True, "Ergebnis vor ILV", 250),
        (24, False, "Interne Ertraege", 0),
        (25, False, "Interne Aufwendungen", 0),
        (26, True, "Ergebnis", 250),
    )
    amounts = tuple(
        AmountRow(
            ars=ars,
            plan_year=2026,
            statement="result",
            unit_slug=slug,
            part=1,
            position=pos,
            row_no=row_no,
            item_no=None,
            breakdown=None,
            is_total=is_total,
            account_groups=(),
            label=label,
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=val,
            check_status="exact",
            document_sha256=doc.sha256,
            page=page,
        )
        for slug, page, lines in (
            ("gesamthaushalt", 10, overall_lines),
            ("budgetgruppe-1001", 20, partial_lines),
        )
        for pos, (row_no, is_total, label, val) in enumerate(lines, start=1)
    )
    rel = replace(sample_release, documents=(doc,), units=units, amounts=amounts)

    dept = get_lens(rel, ars, 2026, "department")
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/department", dept)

    by_id = {n["id"]: n for n in dept["nodes"]}
    assert by_id["gesamthaushalt"]["figures"] == [
        {
            "fiscal_year": 2026,
            "role": "plan",
            "figure_kind": "planned",
            "income": 1000,
            "expenses": 700,
            "result": 250,
        }
    ]
    overall_kinds = by_id["gesamthaushalt"]["kinds"]
    assert overall_kinds, "Gesamthaushalt must carry non-empty leaf-derived kinds"
    assert overall_kinds == by_id["root"]["kinds"]
    assert {k["feeds"] for k in overall_kinds} <= {10, 18, 22, 26}
    by_row = {k["row"]: k for k in overall_kinds}
    assert by_row[1]["feeds"] == 10
    assert by_row[1]["sign"] == 1
    assert by_row[1]["amounts"] == [1000]
    assert by_row[11]["feeds"] == 18
    assert by_row[11]["sign"] == -1
    assert by_row[11]["amounts"] == [700]
    assert by_row[20]["feeds"] == 22
    assert by_row[20]["amounts"] == [10]
    assert by_row[21]["feeds"] == 22
    assert by_row[21]["amounts"] == [60]
    assert sum(k["amounts"][0] for k in overall_kinds if k["feeds"] == 10) == 1000
    assert sum(k["amounts"][0] for k in overall_kinds if k["feeds"] == 18) == 700
    assert sum(k["sign"] * k["amounts"][0] for k in overall_kinds) == 250


def test_task_lens_uses_state_forms_product_framework_group_depth(
    sample_release: PublishedRelease,
) -> None:
    """Task-lens grouping and area labels follow ``PublishedRelease.profile``."""
    from haushaltsrecht import SCHLESWIG_HOLSTEIN

    assert SCHLESWIG_HOLSTEIN.parse_framework_code("1.1.1.20") == ("1", "1.1.1")
    assert SCHLESWIG_HOLSTEIN.parse_framework_code("1.2") == ("1", None)

    custom_profile = replace(
        SCHLESWIG_HOLSTEIN,
        product_framework=replace(SCHLESWIG_HOLSTEIN.product_framework, group_part_count=2),
        product_areas={**SCHLESWIG_HOLSTEIN.product_areas, "1": "Custom Area One"},
    )
    assert custom_profile.parse_framework_code("1.1.1.20") == ("1", "1.1")
    assert custom_profile.parse_framework_code("1.2") == ("1", "1.2")

    custom_release = replace(sample_release, profile=custom_profile)
    tree = get_lens(custom_release, custom_release.release.ars, 2026, "task")
    by_id = {node["id"]: node for node in tree["nodes"]}
    assert "group-1-1" in by_id
    assert "group-1-1-1" not in by_id
    assert by_id["produktbudget-11110"]["parent"] == "group-1-1"
    assert by_id["area-1"]["label"] == "Custom Area One"


def test_answers_emit_moved_to_building_for_is_whole_budget_and_printed_code(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Frozen API answers surface moved_to, building_for, is_whole_budget and printed_unit.code."""
    from haushalt.answers import CorrectionRow

    validator = load_contract_validator(haushalt_openapi_spec)
    ars = sample_release.release.ars
    updated_units = tuple(
        replace(u, moved_to_year=2026, moved_to_key="11120")
        if u.plan_year == 2026 and u.slug == "produktbudget-11110"
        else replace(u, building_for_slug="produktbudget-55101")
        if u.plan_year == 2026 and u.slug == "produktbudget-12101"
        else replace(u, is_whole_budget=True)
        if u.plan_year == 2026 and u.slug == "budgetgruppe-100"
        else u
        for u in sample_release.units
    )
    refile_corr = CorrectionRow(
        kind="refile",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=105,
        printed_level="Produktgruppe",
        printed_key="111",
        printed_name="Verwaltung",
        row_no=None,
        item_no=None,
        label=None,
        column_no=None,
        fiscal_year=None,
        column_kind=None,
        printed_eur=None,
        corrected_eur=None,
        note="Falscher Kopf.",
        unit_is_whole_budget=False,
        printed_code="1.1.1",
    )
    overall_amend = CorrectionRow(
        kind="amend",
        unit_slug="gesamthaushalt",
        unit_level="Gesamthaushalt",
        unit_key=None,
        unit_name="Gesamthaushalt",
        statement="result",
        part=1,
        page=12,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=1,
        item_no=None,
        label="Steuern",
        column_no=3,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=100,
        corrected_eur=200,
        note="Gesamtplan korrigiert.",
        unit_is_whole_budget=True,
    )
    updated_docs = (
        replace(sample_release.documents[0], corrections=(refile_corr, overall_amend)),
        *sample_release.documents[1:],
    )
    enriched = replace(sample_release, units=updated_units, documents=updated_docs)

    task_tree = get_lens(enriched, ars, 2026, "task")
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/task", task_tree)
    task_by_id = {n["id"]: n for n in task_tree["nodes"]}
    assert task_by_id["root"]["is_whole_budget"] is True
    assert task_by_id["area-1"]["is_whole_budget"] is False
    assert task_by_id["produktbudget-11110"]["unit"]["moved_to"] == {
        "year": 2026,
        "key": "11120",
    }
    assert task_by_id["produktbudget-12101"]["unit"]["building_for"] == "produktbudget-55101"
    assert "moved_to" not in task_by_id["produktbudget-55101"]["unit"]
    assert "building_for" not in task_by_id["produktbudget-55101"]["unit"]

    dept_tree = get_lens(enriched, ars, 2026, "department")
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/department", dept_tree)
    dept_by_id = {n["id"]: n for n in dept_tree["nodes"]}
    assert dept_by_id["budgetgruppe-100"]["is_whole_budget"] is True
    assert dept_by_id["budgetgruppe-100"]["unit"]["is_whole_budget"] is True

    unit_detail = get_unit(enriched, ars, 2026, "produktbudget-11110")
    validator.validate(
        "getUnit", f"/v1/budget/{ars}/plans/2026/units/produktbudget-11110", unit_detail
    )
    assert unit_detail["unit"]["moved_to"] == {"year": 2026, "key": "11120"}

    docs_payload = list_documents(enriched, ars)
    validator.validate("listDocuments", f"/v1/budget/{ars}/documents", docs_payload)
    corrs = docs_payload["documents"][0]["corrections"]
    assert corrs[0]["printed_unit"]["code"] == "1.1.1"
    assert corrs[0]["unit"]["is_whole_budget"] is False
    assert corrs[1]["unit"]["is_whole_budget"] is True


def test_accounts_unit_and_correction_flagged_whole_budget_consistently() -> None:
    """Review 1 L3: Jahresabschluss counts as whole budget in answers.py too, matching release.py."""
    from haushalt.answers import CorrectionRow, UnitRow, _correction_dict, _unit_ref_dict
    from haushalt.load import ACCOUNTS_UNIT

    acc_unit = UnitRow(
        plan_year=2025,
        slug="jahresabschluss",
        level=ACCOUNTS_UNIT.level,
        key=None,
        code=None,
        name=ACCOUNTS_UNIT.name,
        parent_slug=None,
        is_whole_budget=False,
    )
    assert _unit_ref_dict(acc_unit)["is_whole_budget"] is True

    acc_corr = CorrectionRow(
        kind="amend",
        unit_slug="jahresabschluss",
        unit_level=ACCOUNTS_UNIT.level,
        unit_key=None,
        unit_name=ACCOUNTS_UNIT.name,
        statement="result",
        part=1,
        page=4,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=1,
        item_no=None,
        label="Steuern",
        column_no=3,
        fiscal_year=2025,
        column_kind="result",
        printed_eur=100,
        corrected_eur=200,
        note="Korrektur Jahresabschluss.",
        unit_is_whole_budget=False,
    )
    assert _correction_dict(acc_corr, profile=SCHLESWIG_HOLSTEIN)["unit"]["is_whole_budget"] is True


def test_load_release_scoped_fails_loudly_on_truncated_unit_or_correction_rows(
    sample_release: PublishedRelease,
) -> None:
    """Review 1 L6: missing columns in a SELECT row must raise instead of defaulting silently."""
    from haushalt.answers import _load_release_scoped

    rel = sample_release.release
    rel_row = (
        rel.release_id,
        rel.dataset_id,
        rel.label,
        rel.released_at,
        rel.licence,
        rel.ars,
        rel.area_name,
        rel.note,
    )
    doc = sample_release.documents[0]
    doc_rows = [
        (
            doc.plan_year,
            doc.kind,
            doc.title,
            doc.official_url,
            doc.sha256,
            doc.pages,
            doc.fetched_at,
            doc.tables,
            doc.held_back,
            doc.supplement,
            doc.source_date,
        )
    ]

    class _ShortUnitCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: Any = []

        def __enter__(self) -> _ShortUnitCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: tuple[Any, ...] = ()) -> _ShortUnitCursor:
            compact = " ".join(query.split())
            if "FROM published.release" in compact:
                self._one = rel_row
            elif "FROM published.haushalt_document" in compact:
                self._all = doc_rows
            elif "FROM published.haushalt_unit" in compact:
                # Truncated 7-column unit row (missing migration 0018 columns).
                u = sample_release.units[0]
                self._all = [(u.plan_year, u.slug, u.level, u.key, u.code, u.name, u.parent_slug)]
            else:
                self._all = []
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> Any:
            return self._all

    class _ShortUnitConn:
        def cursor(self) -> _ShortUnitCursor:
            return _ShortUnitCursor()

    with pytest.raises(IndexError):
        _load_release_scoped(
            _ShortUnitConn(),  # type: ignore[arg-type]
            include_units=True,
            include_amounts=False,
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_is_whole_budget_node_uses_whole_budget_flag_for_root_level_unit() -> None:
    """Review 2 L4: _is_whole_budget_node follows is_whole_budget, including root_levels units."""
    from haushalt.answers import _is_whole_budget_node

    root_level_unit_node = {
        "id": "gesamtbudget-0",
        "kind": "unit",
        "is_whole_budget": True,
        "unit": {
            "slug": "gesamtbudget-0",
            "level": "Gesamtbudget",
            "key": "0",
            "name": "Gesamtbudget",
            "is_whole_budget": True,
        },
    }
    ordinary_unit_node = {
        "id": "produktbudget-11101",
        "kind": "unit",
        "is_whole_budget": False,
        "unit": {
            "slug": "produktbudget-11101",
            "level": "Produktbudget",
            "key": "11101",
            "name": "Gremien",
            "is_whole_budget": False,
        },
    }
    assert _is_whole_budget_node(root_level_unit_node) is True
    assert _is_whole_budget_node(ordinary_unit_node) is False


def test_27_row_partial_unit_lens_and_corrections_agree_on_row_meaning(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 M2: 27-row partial units get 27-row meaning in lens, unit tables, and corrections."""
    from haushalt.answers import CorrectionRow

    ars = sample_release.release.ars
    plan_doc = next(
        d for d in sample_release.documents if d.plan_year == 2026 and d.kind == "budget_plan"
    )
    slug = "produktbudget-27001"
    unit = UnitRow(
        plan_year=2026,
        slug=slug,
        level="Produktbudget",
        key="27001",
        code="1.1.1.27",
        name="Unit with 27 rows",
        parent_slug=None,
    )

    def _row(row_no: int, label: str, amount: int, *, is_total: bool = False) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=2026,
            statement="result",
            unit_slug=slug,
            part=1,
            position=row_no,
            row_no=row_no,
            item_no=None,
            breakdown=None,
            is_total=is_total,
            account_groups=(),
            label=label,
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=amount,
            document_sha256=plan_doc.sha256,
            page=42,
            check_status="exact",
        )

    rows_27 = (
        _row(1, "Steuern und ähnliche Abgaben", 1000),
        _row(10, "Summe ordentliche Erträge", 1000, is_total=True),
        _row(11, "Personalaufwendungen", 400),
        _row(18, "Globale Minderaufwendungen", 50),
        _row(19, "Summe ordentliche Aufwendungen", 350, is_total=True),
        _row(20, "Ergebnis der laufenden Verwaltungstätigkeit", 650, is_total=True),
        _row(21, "Finanzerträge", 30),
        _row(22, "Zinsen und sonstige Finanzaufwendungen", 10),
        _row(23, "Finanzergebnis", 20, is_total=True),
        _row(24, "Ordentliches Ergebnis vor internen Leistungsbeziehungen", 670, is_total=True),
        _row(25, "Erträge aus internen Leistungsbeziehungen", 40),
        _row(26, "Aufwendungen aus internen Leistungsbeziehungen", 15),
        _row(27, "Jahresergebnis", 695, is_total=True),
    )
    corr_row18 = CorrectionRow(
        kind="amend",
        unit_slug=slug,
        unit_level="Produktbudget",
        unit_key="27001",
        unit_name="Unit with 27 rows",
        statement="result",
        part=1,
        page=42,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=18,
        item_no=None,
        label="Globale Minderaufwendungen",
        column_no=1,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=40,
        corrected_eur=50,
        note="Korrektur globale Minderaufwendungen.",
    )
    corr_row20 = CorrectionRow(
        kind="amend",
        unit_slug=slug,
        unit_level="Produktbudget",
        unit_key="27001",
        unit_name="Unit with 27 rows",
        statement="result",
        part=1,
        page=42,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=20,
        item_no=None,
        label="Ergebnis der laufenden Verwaltungstätigkeit",
        column_no=1,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=640,
        corrected_eur=650,
        note="Korrektur ordentliches Ergebnis.",
    )
    updated_docs = tuple(
        replace(d, corrections=(*d.corrections, corr_row18, corr_row20))
        if d.sha256 == plan_doc.sha256
        else d
        for d in sample_release.documents
    )
    rel = replace(
        sample_release,
        documents=updated_docs,
        units=(*sample_release.units, unit),
        amounts=(*sample_release.amounts, *rows_27),
    )

    unit_ans = get_unit(rel, ars, 2026, slug)
    lens_ans = get_lens(rel, ars, 2026, "task")
    plan_ans = get_plan(rel, ars, 2026)
    budget_ans = get_budget(rel, ars)
    docs_ans = list_documents(rel, ars)

    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getLens", f"/v1/budget/{ars}/plans/2026/lenses/task", lens_ans)

    unit_lines = {ln["row"]: ln for ln in unit_ans["tables"][0]["lines"]}
    lens_node = next(n for n in lens_ans["nodes"] if n["unit"] and n["unit"]["slug"] == slug)
    lens_kinds = {k["row"]: k for k in lens_node["kinds"]}

    # Unit table and lens must agree on every non-total row in the 27-row form.
    assert unit_lines[20]["block"] == "ordinary_result"
    assert 20 not in lens_kinds
    assert {k["feeds"] for k in lens_node["kinds"]} == {10, 19, 23, 27}
    for rno in (18, 21, 22, 25, 26):
        assert lens_kinds[rno]["block"] == unit_lines[rno]["block"]
        assert lens_kinds[rno]["slug_en"] == unit_lines[rno]["slug_en"]

    # Corrections on rows 18 and 20 must carry the 27-row table's block and total across every endpoint.
    for endpoint_name, corrections in (
        ("get_unit", unit_ans["document"]["corrections"]),
        ("get_plan", plan_ans["document"]["corrections"]),
        (
            "get_budget",
            next(
                p["document"]["corrections"] for p in budget_ans["plans"] if p["plan_year"] == 2026
            ),
        ),
        (
            "list_documents",
            next(d["corrections"] for d in docs_ans["documents"] if d["sha256"] == plan_doc.sha256),
        ),
    ):
        c18 = next(c for c in corrections if c["unit"]["slug"] == slug and c["row"] == 18)
        c20 = next(c for c in corrections if c["unit"]["slug"] == slug and c["row"] == 20)
        assert c18["block"] == "ordinary_expenses", endpoint_name
        assert c18["total"] is False, endpoint_name
        assert c20["block"] == "ordinary_result", endpoint_name
        assert c20["total"] is True, endpoint_name


@pytest.mark.parametrize("row_no", [18, 22, 24, 25, 26])
def test_root_level_unit_correction_uses_partial_form_matching_table_line(
    sample_release: PublishedRelease,
    row_no: int,
) -> None:
    """Review 2 M1: an instance root_level (e.g. Gesamtbudget) prints a 26-row partial table;
    amend corrections on it must match the table line's form rather than Muster 1 overall."""
    from haushalt.answers import CorrectionRow

    ars = sample_release.release.ars
    plan_doc = next(
        d for d in sample_release.documents if d.plan_year == 2026 and d.kind == "budget_plan"
    )
    slug = "gesamtbudget-0"
    unit = UnitRow(
        plan_year=2026,
        slug=slug,
        level="Gesamtbudget",
        key="0",
        code=None,
        name="Gesamtbudget",
        parent_slug=None,
        is_whole_budget=True,
    )

    def _row(rno: int, label: str, amount: int, *, is_total: bool = False) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=2026,
            statement="result",
            unit_slug=slug,
            part=1,
            position=rno,
            row_no=rno,
            item_no=None,
            breakdown=None,
            is_total=is_total,
            account_groups=(),
            label=label,
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=amount,
            document_sha256=plan_doc.sha256,
            page=5,
            check_status="exact",
        )

    rows_26 = (
        _row(1, "Steuern und ähnliche Abgaben", 1000),
        _row(10, "Summe ordentliche Erträge", 1000, is_total=True),
        _row(11, "Personalaufwendungen", 400),
        _row(18, "Summe ordentliche Aufwendungen", 400, is_total=True),
        _row(19, "Ergebnis der laufenden Verwaltungstätigkeit", 600, is_total=True),
        _row(20, "Finanzerträge", 30),
        _row(21, "Zinsen und sonstige Finanzaufwendungen", 10),
        _row(22, "Finanzergebnis", 20, is_total=True),
        _row(23, "Ordentliches Ergebnis vor internen Leistungsbeziehungen", 620, is_total=True),
        _row(24, "Erträge aus internen Leistungsbeziehungen", 40),
        _row(25, "Aufwendungen aus internen Leistungsbeziehungen", 15),
        _row(26, "Jahresergebnis", 645, is_total=True),
    )
    row_labels = {r.row_no: r.label for r in rows_26}
    corr = CorrectionRow(
        kind="amend",
        unit_slug=slug,
        unit_level="Gesamtbudget",
        unit_key="0",
        unit_name="Gesamtbudget",
        statement="result",
        part=1,
        page=5,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=row_no,
        item_no=None,
        label=row_labels[row_no],
        column_no=1,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=100,
        corrected_eur=110,
        note=f"Korrektur Zeile {row_no}.",
        unit_is_whole_budget=True,
    )
    updated_docs = tuple(
        replace(d, corrections=(*d.corrections, corr)) if d.sha256 == plan_doc.sha256 else d
        for d in sample_release.documents
    )
    rel = replace(
        sample_release,
        documents=updated_docs,
        units=(*sample_release.units, unit),
        amounts=(*sample_release.amounts, *rows_26),
    )

    unit_ans = get_unit(rel, ars, 2026, slug)
    table_line = next(ln for ln in unit_ans["tables"][0]["lines"] if ln["row"] == row_no)
    api_corr = next(
        c
        for c in unit_ans["document"]["corrections"]
        if c["unit"]["slug"] == slug and c["row"] == row_no
    )
    assert api_corr["unit"]["is_whole_budget"] is True
    assert api_corr["block"] == table_line["block"]
    assert api_corr["total"] == table_line["total"]


@pytest.mark.parametrize("row_no", [23, 24, 25])
def test_overall_25_row_correction_matches_table_line_with_generic_labels(
    sample_release: PublishedRelease,
    row_no: int,
) -> None:
    """Review 3 L3: amend corrections on a 25-row overall table match their table line even with generic labels."""
    from haushalt.answers import CorrectionRow

    ars = sample_release.release.ars
    plan_doc = next(
        d for d in sample_release.documents if d.plan_year == 2026 and d.kind == "budget_plan"
    )
    slug = "gesamthaushalt-overall25"
    unit = UnitRow(
        plan_year=2026,
        slug=slug,
        level="Gesamthaushalt",
        key=None,
        code=None,
        name="Gesamthaushalt",
        parent_slug=None,
        is_whole_budget=True,
    )

    def _row(
        rno: int,
        label: str,
        amount: int,
        *,
        is_total: bool = False,
        groups: tuple[str, ...] = (),
    ) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=2026,
            statement="result",
            unit_slug=slug,
            part=1,
            position=rno,
            row_no=rno,
            item_no=None,
            breakdown=None,
            is_total=is_total,
            account_groups=groups,
            label=label,
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=amount,
            document_sha256=plan_doc.sha256,
            page=4,
            check_status="exact",
        )

    rows_25 = (
        _row(1, "Steuern", 1000),
        _row(10, "Summe ordentliche Erträge", 1000, is_total=True),
        _row(11, "Personalaufwendungen", 800),
        _row(17, "Summe ordentliche Aufwendungen", 800, is_total=True),
        _row(22, "Jahresergebnis", 200, is_total=True),
        _row(23, "Kürzung", 20, groups=("59",)),
        _row(24, "Rücklage", 10, groups=("49",)),
        _row(25, "Endergebnis", 190, is_total=True),
    )
    row_labels = {r.row_no: r.label for r in rows_25}
    corr = CorrectionRow(
        kind="amend",
        unit_slug=slug,
        unit_level="Gesamthaushalt",
        unit_key=None,
        unit_name="Gesamthaushalt",
        statement="result",
        part=1,
        page=4,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=row_no,
        item_no=None,
        label=row_labels[row_no],
        column_no=1,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=10,
        corrected_eur=20,
        note=f"Korrektur Zeile {row_no}.",
        unit_is_whole_budget=True,
    )
    updated_docs = tuple(
        replace(d, corrections=(*d.corrections, corr)) if d.sha256 == plan_doc.sha256 else d
        for d in sample_release.documents
    )
    rel = replace(
        sample_release,
        documents=updated_docs,
        units=(*sample_release.units, unit),
        amounts=(*sample_release.amounts, *rows_25),
    )

    unit_ans = get_unit(rel, ars, 2026, slug)
    table_line = next(ln for ln in unit_ans["tables"][0]["lines"] if ln["row"] == row_no)
    api_corr = next(
        c
        for c in unit_ans["document"]["corrections"]
        if c["unit"]["slug"] == slug and c["row"] == row_no
    )
    assert api_corr["block"] == table_line["block"] == "closing"
    assert api_corr["total"] == table_line["total"]


def test_financial_third_party_funds_subrows_35a_to_35c_have_own_block_and_names(
    sample_release: PublishedRelease,
) -> None:
    """Review 3 L4: sub-rows 35a to 35c carry third_party_funds block and own names, not row 35."""
    ars = sample_release.release.ars
    plan_doc = next(
        d for d in sample_release.documents if d.plan_year == 2026 and d.kind == "budget_plan"
    )
    slug = "gesamthaushalt-fin35"
    unit = UnitRow(
        plan_year=2026,
        slug=slug,
        level="Gesamthaushalt",
        key=None,
        code=None,
        name="Gesamthaushalt",
        parent_slug=None,
        is_whole_budget=True,
    )

    def _fin(
        pos: int,
        rno: int,
        item: str | None,
        label: str,
        amount: int,
        *,
        is_total: bool = False,
    ) -> AmountRow:
        return AmountRow(
            ars=ars,
            plan_year=2026,
            statement="financial",
            unit_slug=slug,
            part=1,
            position=pos,
            row_no=rno,
            item_no=item,
            breakdown=False if item is not None else None,
            is_total=is_total,
            account_groups=(),
            label=label,
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=amount,
            document_sha256=plan_doc.sha256,
            page=6,
            check_status="exact",
        )

    fin_rows = (
        _fin(1, 35, None, "Saldo aus Investitionstätigkeit", -100, is_total=True),
        _fin(2, 35, "35a", "Einzahlungen aus fremden Finanzmitteln", 40),
        _fin(3, 35, "35b", "Auszahlungen aus fremden Finanzmitteln", 10),
        _fin(4, 35, "35c", "Saldo aus fremden Finanzmitteln", 30, is_total=True),
        _fin(5, 36, None, "Finanzmittelüberschuss/-fehlbetrag", -70, is_total=True),
    )
    rel = replace(
        sample_release,
        units=(*sample_release.units, unit),
        amounts=(*sample_release.amounts, *fin_rows),
    )

    unit_ans = get_unit(rel, ars, 2026, slug)
    by_key = {(ln["row"], ln["item"]): ln for ln in unit_ans["tables"][0]["lines"]}
    assert by_key[(35, None)]["block"] == "investing"
    assert by_key[(35, None)]["plain_de"] == "Saldo Investitionen"
    for code, expected_total in (("35a", False), ("35b", False), ("35c", True)):
        line = by_key[(35, code)]
        assert line["block"] == "third_party_funds"
        assert line["total"] is expected_total
        assert line["plain_de"] != "Saldo Investitionen"
        assert line["plain_en"] != "Investing cash balance"
        assert line["slug_en"] != "investing-balance"
    assert len({by_key[(35, c)]["slug_en"] for c in ("35a", "35b", "35c")}) == 3


def test_review1_l5_gen_fixture_income_writes_schema_valid_lens_unit_check_when_unvalidated(
    tmp_path: Path,
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 L-5: gen-fixture-income.py validate=False writes schema-exact LensUnitCheck keys."""
    import importlib.util
    import json
    import shutil

    repo_root = Path(__file__).resolve().parents[4]
    script_path = repo_root / "web" / "haushalt" / "scripts" / "gen-fixture-income.py"
    fixture_api = repo_root / "web" / "haushalt" / "tests" / "fixture" / "api"
    copy_api = tmp_path / "api"
    shutil.copytree(fixture_api, copy_api)

    # Deliberately tamper one unit's financial list in task.json so verify_plan_lens_unit_agreement raises.
    task_file = (
        copy_api / "v1" / "budget" / "999990000000" / "plans" / "2026" / "lenses" / "task.json"
    )
    task_json = json.loads(task_file.read_text(encoding="utf-8"))
    for node in task_json["nodes"]:
        if node.get("kind") == "unit" and node.get("financial"):
            node["financial"] = []
            break
    task_json.pop("unit_agreement_check", None)
    task_file.write_text(json.dumps(task_json, indent=2), encoding="utf-8")

    spec = importlib.util.spec_from_file_location("gen_fixture_income_l5", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.enrich_api_dir(
        copy_api,
        validate=False,
        instance_file=repo_root / "web" / "haushalt" / "tests" / "fixture" / "instance.toml",
    )

    rebuilt_task = json.loads(task_file.read_text(encoding="utf-8"))
    chk = rebuilt_task["unit_agreement_check"]
    assert set(chk) == {"plan_year", "status", "shared_unit_count", "financial_unit_count"}
    assert chk["plan_year"] == 2026
    assert chk["status"] == "ok"
    assert isinstance(chk["shared_unit_count"], int) and chk["shared_unit_count"] > 0
    assert isinstance(chk["financial_unit_count"], int)

    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getLens", "/v1/budget/999990000000/plans/2026/lenses/task", rebuilt_task)


def test_published_area_range_code_freezes_as_unassigned_without_raising(
    sample_release: PublishedRelease,
) -> None:
    """L1: an area-range code accepted at release (e.g. 2.1-2.4) must not crash answers/freeze."""
    from haushalt.structure import derive_framework_code

    ars = sample_release.release.ars
    # Confirm release accepts the area range via derive_framework_code.
    derived = derive_framework_code(
        level="Produktbereich",
        key="21-24",
        printed_code="2.1-2.4",
        key_levels=(),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert derived == "2.1-2.4"

    # Give one leaf unit of plan 2026 that published range code.
    target_slug = "produktbudget-11110"
    patched_units = tuple(
        replace(u, code="2.1-2.4") if u.plan_year == 2026 and u.slug == target_slug else u
        for u in sample_release.units
    )
    rel = replace(sample_release, units=patched_units)

    lens = get_lens(rel, ars, 2026, "task")
    by_id = {node["id"]: node for node in lens["nodes"]}
    assert by_id[target_slug]["parent"] == "unassigned"

    unit_doc = get_unit(rel, ars, 2026, target_slug)
    assert [step["id"] for step in unit_doc["trails"]["task"]] == [
        "root",
        "unassigned",
        target_slug,
    ]


def test_answers_reads_product_areas_and_row_labels_from_handed_profile(
    sample_release: PublishedRelease,
) -> None:
    """M1/L6: get_lens and get_unit reflect product areas and row metadata from release.profile."""
    ars = sample_release.release.ars
    row1 = SCHLESWIG_HOLSTEIN.partial_result_row_specs[1]
    custom_profile = replace(
        SCHLESWIG_HOLSTEIN,
        product_areas={**SCHLESWIG_HOLSTEIN.product_areas, "1": "Musterbereich Eins"},
        partial_result_row_specs={
            **SCHLESWIG_HOLSTEIN.partial_result_row_specs,
            1: replace(row1, plain_de="Muster-Steuern"),
        },
    )
    custom_rel = replace(sample_release, profile=custom_profile)

    lens = get_lens(custom_rel, ars, 2026, "task")
    area_1 = next(n for n in lens["nodes"] if n["id"] == "area-1")
    assert "Musterbereich Eins" in area_1["label"]

    target_slug = next(
        u.slug
        for u in custom_rel.units
        if u.plan_year == 2026
        and u.code
        and not u.is_whole_budget
        and any(
            a.plan_year == 2026
            and a.unit_slug == u.slug
            and a.statement == "result"
            and a.row_no == 1
            for a in custom_rel.amounts
        )
    )
    unit_doc = get_unit(custom_rel, ars, 2026, target_slug)
    result_table = next(t for t in unit_doc["tables"] if t["statement"] == "result")
    line_1 = next(ln for ln in result_table["lines"] if ln["row"] == 1)
    assert line_1["plain_de"] == "Muster-Steuern"
