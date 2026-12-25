"""Archive-gated integration test: verify ``[framework] moved_note`` matches explicit moves.

Reads the archived Malente budget plans (2020–2026) and verifies that deriving
``moved_to`` from ``[framework] moved_note = "ab {year}: {key}"`` yields the
exact same 7 moved units in 2026 (and 0 in 2020–2025) as explicit
``[[units.moved]]`` entries, with zero warnings, and that every
``[[units.buildings]]`` entry resolves cleanly on 2026. Skipped when
``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from haushalt.instance import MovedUnit, load_instance
from haushalt.load import map_reading, read_pdf
from haushalt.structure import UnitRef, match_unit_buildings, match_unit_moves
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.integration

_PLAN_PDF_RE = re.compile(r"^haushaltsplan_(\d{4})\.pdf$", re.IGNORECASE)

_EXPECTED_2026_MOVES: tuple[MovedUnit, ...] = (
    MovedUnit(plan_year=2026, slug="produktbudget-120103", year=2026, key="530101"),
    MovedUnit(plan_year=2026, slug="produktbudget-120201", year=2026, key="440104"),
    MovedUnit(plan_year=2026, slug="produktbudget-120301", year=2026, key="410304"),
    MovedUnit(plan_year=2026, slug="produktbudget-120401", year=2026, key="440102"),
    MovedUnit(plan_year=2026, slug="produktbudget-120402", year=2026, key="440103"),
    MovedUnit(plan_year=2026, slug="produktbudget-210901", year=2026, key="332002"),
    MovedUnit(plan_year=2026, slug="produktbudget-310701", year=2026, key="332001"),
)


@pytest.mark.timeout(240)
def test_archived_plans_moved_note_matches_explicit_moves_and_buildings_resolve(
    archive: Path,
    instance_with_corrections: Path,
) -> None:
    """Printed ``moved_note`` over 2020-2026 equals the 7 explicit 2026 moves with 0 warnings."""
    instance = load_instance(instance_with_corrections)
    assert instance.framework.moved_note is not None
    assert instance.units.moved == ()

    finanzen = archive / "Finanzen"
    pdfs_by_year: dict[int, Path] = {}
    for candidate in sorted(finanzen.iterdir()):
        match = _PLAN_PDF_RE.fullmatch(candidate.name)
        if match is not None:
            pdfs_by_year[int(match.group(1))] = candidate

    units: list[UnitRef] = []
    for load_id, year in enumerate(range(2020, 2027), start=1):
        assert year in pdfs_by_year, f"Missing archived plan PDF for {year}"
        reading, _digest, _size = read_pdf(pdfs_by_year[year], profile=SCHLESWIG_HOLSTEIN)
        mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
        for u in mapped.units:
            units.append(
                UnitRef(
                    plan_year=year,
                    level=u.level,
                    key=u.key,
                    slug=u.slug,
                    load_id=load_id,
                    kind="budget_plan",
                    code=u.code,
                    name=u.name,
                )
            )

    derived = match_unit_moves(units, (), moved_note=instance.framework.moved_note)
    explicit = match_unit_moves(units, _EXPECTED_2026_MOVES, moved_note=None)

    assert derived.warnings == ()
    derived_map = {
        (units[idx].plan_year, units[idx].slug): (m.year, m.key)
        for idx, m in derived.by_index.items()
    }
    explicit_map = {
        (units[idx].plan_year, units[idx].slug): (m.year, m.key)
        for idx, m in explicit.by_index.items()
    }
    assert derived_map == explicit_map
    assert len(derived_map) == 7

    buildings = match_unit_buildings(units, instance.units.buildings)
    assert buildings.warnings == ()
    assert len(buildings.by_index) == len(instance.units.buildings)
