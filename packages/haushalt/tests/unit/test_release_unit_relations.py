"""Moves and building relations whose units are loaded but held back, and how print may vary."""

from __future__ import annotations

import inspect
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from haushalt.instance import (
    AreaConfig,
    BuildingUnit,
    FrameworkConfig,
    HoldBack,
    InstanceConfig,
    InstanceConfigError,
    MovedUnit,
    UnitsConfig,
    parse_moved_note,
    resembles_moved_note,
)
from haushalt.release import (
    ReleaseResult,
    _evaluate_plans,
    _LoadedPlan,
    format_release_summary,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit

NOTE = "ab {year}: {key}"
OLD, BUILDING, TASK = "produktbudget-120201", "produktbudget-430102", "produktbudget-440101"
RELATION = (BuildingUnit(2026, BUILDING, TASK),)
MOVE = (MovedUnit(2026, OLD, 2026, "440101"),)

type Plan = tuple[_LoadedPlan, list[tuple[Any, ...]], list[tuple[Any, ...]], dict[int, list[Any]]]


def _plan(load_id: int, year: int, old_name: str | None = None) -> Plan:
    loaded = _LoadedPlan(
        load_id=load_id,
        document_id=load_id,
        area_id=1,
        plan_year=year,
        kind="budget_plan",
        title=str(year),
        official_url="https://example.invalid/plan.pdf",
        sha256=f"{load_id:064d}",
        pages=9,
        fetched_at=datetime(year, 1, 1, tzinfo=UTC),
    )
    base = load_id * 100
    units: list[tuple[Any, ...]] = [
        (base + 1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
        (
            base + 2,
            OLD,
            "Produktbudget",
            "120201",
            "4.2.4",
            old_name or f"Alt ab {year}: 440101",
            base + 1,
        ),
        (base + 3, BUILDING, "Produktbudget", "430102", "1.1.1", "Hof", base + 1),
        (base + 4, TASK, "Produktbudget", "440101", "5.7.3", "Hof", base + 1),
    ]
    tables: list[tuple[Any, ...]] = [
        (base * 10 + pos, unit[0], "result", 1, "exact", None, [pos])
        for pos, unit in enumerate(units, 1)
    ]
    figures = {table[0]: [(row, 3, "plan", year, 0) for row in (10, 18, 26)] for table in tables}
    return loaded, units, tables, figures


class _Cursor:
    """Answers the release's reads from the synthetic plans."""

    def __init__(self, plans: list[Plan]) -> None:
        self.units = {plan[0].load_id: plan[1] for plan in plans}
        self.tables = {plan[0].load_id: plan[2] for plan in plans}
        self.figures = {table: rows for plan in plans for table, rows in plan[3].items()}
        self.rows: list[Any] = []

    def execute(self, query: str, params: Any = None) -> _Cursor:
        text = " ".join(query.split())
        if "FROM haushalt.unit" in text:
            self.rows = list(self.units[params[0]])
        elif "FROM haushalt.plan_table" in text:
            self.rows = list(self.tables[params[0]])
        elif ("FROM haushalt.amount" in text and "a.plan_table_id" in text) or (
            "FROM haushalt.line" in text and "row_no IN" in text
        ):
            self.rows = list(self.figures.get(params[0], []))
        else:
            self.rows = []
        return self

    def fetchall(self) -> list[Any]:
        return self.rows

    def fetchone(self) -> Any:
        return self.rows[0] if self.rows else None


def _evaluate(
    plans: list[Plan],
    held: tuple[tuple[int, str], ...] = (),
    *,
    moved: tuple[MovedUnit, ...] = (),
    buildings: tuple[BuildingUnit, ...] = (),
    note: str | None = None,
) -> dict[int, Any]:
    instance = InstanceConfig(
        root=Path("/nowhere"),
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        framework=FrameworkConfig(moved_note=note),
        units=UnitsConfig(moved=moved, buildings=buildings),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    evaluated = _evaluate_plans(
        cast("Any", _Cursor(plans)),
        [plan[0] for plan in plans],
        instance,
        hold_backs=tuple(HoldBack(year, "Test", slug=slug) for year, slug in held),
    )
    return {plan.loaded.plan_year: plan for plan in evaluated}


@pytest.mark.parametrize("slug", [BUILDING, TASK])
def test_a_held_back_side_of_a_relation_aborts_in_its_first_plan(slug: str) -> None:
    with pytest.raises(InstanceConfigError, match=slug):
        _evaluate([_plan(1, 2026)], ((2026, slug),), buildings=RELATION)


@pytest.mark.parametrize("slug", [BUILDING, TASK])
def test_a_held_back_side_of_a_relation_warns_in_a_later_plan(slug: str) -> None:
    plans = _evaluate([_plan(1, 2026), _plan(2, 2027)], ((2027, slug),), buildings=RELATION)
    assert plans[2026].building_for_by_slug == {BUILDING: TASK}
    assert plans[2027].building_for_by_slug == {}
    [warning] = plans[2027].summary.warnings
    assert slug in warning
    assert "2027" in warning


@pytest.mark.parametrize(("slug", "named"), [(OLD, OLD), (TASK, "440101")])
def test_a_held_back_side_of_a_typed_move_aborts(slug: str, named: str) -> None:
    with pytest.raises(InstanceConfigError, match=named):
        _evaluate([_plan(1, 2026)], ((2026, slug),), moved=MOVE)


def test_a_printed_move_to_a_held_back_unit_warns_in_the_summary() -> None:
    plan = _evaluate([_plan(1, 2026)], ((2026, TASK),), note=NOTE)[2026]
    assert plan.moved_by_slug == {OLD: (2026, "440101")}
    assert len(plan.summary.warnings) == 1
    fields: dict[str, Any] = {
        name: None
        for name, param in inspect.signature(ReleaseResult).parameters.items()
        if param.default is param.empty
    }
    fields |= {"released": True, "plans": (plan.summary,)}
    summary = format_release_summary(ReleaseResult(**fields))
    assert "warnings:" in summary
    assert "Alt ab 2026: 440101" in summary


@pytest.mark.parametrize(
    "name",
    [
        "Alt ab 2026: 440101",
        "Alt ab 2026:440101",
        "Alt ab  2026 : 440101",
        "Alt (ab 2026: 440101.)",
    ],
)
def test_the_space_around_a_printed_note_may_vary(name: str) -> None:
    assert parse_moved_note(name, NOTE) == (2026, "440101")
    plan = _evaluate([_plan(1, 2026, name)], note=NOTE)[2026]
    assert plan.moved_by_slug == {OLD: (2026, "440101")}
    assert not plan.summary.warnings


def test_a_note_printed_in_another_form_is_reported_and_never_guessed() -> None:
    name = "Alt ab 2026 siehe 440101"
    assert resembles_moved_note(name, NOTE)
    plan = _evaluate([_plan(1, 2026, name)], note=NOTE)[2026]
    assert plan.moved_by_slug == {}
    [warning] = plan.summary.warnings
    assert name in warning
    assert not resembles_moved_note("Abwasser 2026", NOTE)
    assert not resembles_moved_note("Alt ab 2026: 440101", NOTE)
