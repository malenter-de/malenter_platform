"""Archive-gated integration test: 2020 and 2022 plans through the release structure check.

Reads the archived 2020 and 2022 budget plan PDFs without a database, maps them
with ``haushalt.load.map_reading``, applies the instance's ``corrections.toml``
(including ``[[refile]]`` and ``[[amend]]`` entries), and runs
``haushalt.release._evaluate_plans`` end to end. Skipped cleanly when
``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.instance import (
    Amend,
    HoldBack,
    InstanceConfig,
    Refile,
    load_corrections,
    load_instance,
)
from haushalt.load import MappedReading, map_reading, read_pdf
from haushalt.release import _evaluate_plans, _LoadedPlan, blocks_release
from haushalt.structure import ResultTotals
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.integration


@pytest.mark.timeout(60)
def test_older_plans_2020_and_2022_through_release_structure_check(
    archive: Path,
    instance_with_corrections: Path,
    mapped_load_cursor: Callable[[dict[int, MappedReading]], Any],
    restrict_instance_plan_years: Callable[[InstanceConfig, Collection[int]], InstanceConfig],
) -> None:
    """2020 and 2022 both pass _evaluate_plans with 0 held-back tables and exact amend cell diffs."""
    instance = load_instance(instance_with_corrections)
    corrections = load_corrections(instance_with_corrections)

    pdf_2020 = archive / "Finanzen" / "haushaltsplan_2020.pdf"
    pdf_2022 = archive / "Finanzen" / "Haushaltsplan_2022.pdf"
    assert pdf_2020.is_file(), f"Missing archived 2020 plan at {pdf_2020}"
    assert pdf_2022.is_file(), f"Missing archived 2022 plan at {pdf_2022}"

    reading_2020, digest_2020, _ = read_pdf(pdf_2020, profile=SCHLESWIG_HOLSTEIN)
    reading_2022, digest_2022, _ = read_pdf(pdf_2022, profile=SCHLESWIG_HOLSTEIN)
    mapped_2020 = map_reading(reading_2020, profile=SCHLESWIG_HOLSTEIN)
    mapped_2022 = map_reading(reading_2022, profile=SCHLESWIG_HOLSTEIN)

    loaded_years = {2020, 2022}
    hold_backs = tuple(
        c for c in corrections if isinstance(c, HoldBack) and c.plan_year in loaded_years
    )
    refiles = tuple(c for c in corrections if isinstance(c, Refile) and c.plan_year in loaded_years)
    amends = tuple(c for c in corrections if isinstance(c, Amend) and c.plan_year in loaded_years)

    now = datetime(2026, 12, 18, tzinfo=UTC)
    plans = [
        _LoadedPlan(
            load_id=1,
            document_id=1,
            area_id=1,
            plan_year=2020,
            kind="budget_plan",
            title="Haushaltsplan 2020",
            official_url="https://example.invalid/2020.pdf",
            sha256=digest_2020,
            pages=reading_2020.pages,
            fetched_at=now,
        ),
        _LoadedPlan(
            load_id=2,
            document_id=2,
            area_id=1,
            plan_year=2022,
            kind="budget_plan",
            title="Haushaltsplan 2022",
            official_url="https://example.invalid/2022.pdf",
            sha256=digest_2022,
            pages=reading_2022.pages,
            fetched_at=now,
        ),
    ]
    cursor = mapped_load_cursor({1: mapped_2020, 2: mapped_2022})

    evaluated = _evaluate_plans(
        cursor,  # type: ignore[arg-type]
        plans,
        restrict_instance_plan_years(instance, loaded_years),
        hold_backs,
        refiles,
        amends,
    )
    by_year = {item.loaded.plan_year: item for item in evaluated}

    # --- 2020: passes completely with 0 held-back tables and green structure check ---
    ev_2020 = by_year[2020]
    assert ev_2020.summary.released is True
    assert ev_2020.summary.rejection_reason is None
    assert ev_2020.summary.held_back_tables == ()
    assert blocks_release(ev_2020.summary.structure_mismatches, 2020) == ()
    assert ev_2020.summary.structure_mismatches == ()
    assert ev_2020.summary.plan_year_totals == ResultTotals(
        income=18_160_540,
        expenses=20_751_880,
        result=-2_795_540,
    )
    amends_2020 = [a for a in amends if a.plan_year == 2020]
    assert len(ev_2020.summary.amended_cells) == len(amends_2020) == 26

    # --- 2022: passes completely with 3 refiles, 10 amends on SB 3 result, and 0 held-back ---
    ev_2022 = by_year[2022]
    assert ev_2022.summary.released is True
    assert ev_2022.summary.rejection_reason is None
    assert ev_2022.summary.held_back_tables == ()
    assert blocks_release(ev_2022.summary.structure_mismatches, 2022) == ()
    assert [(r.page, r.to_unit_slug) for r in ev_2022.summary.refiled_tables] == [
        (105, "1-12-produktgruppe-122"),
        (230, "produktgruppe-546"),
        (236, "3-57-produktgruppe-573"),
    ]
    assert ev_2022.summary.plan_year_totals == ResultTotals(
        income=22_001_300,
        expenses=25_426_700,
        result=-3_637_700,
    )
    amends_2022 = [a for a in amends if a.plan_year == 2022]
    assert len(ev_2022.summary.amended_cells) == len(amends_2022) == 10

    # --- Verify every single amend changed exactly its own cell and nothing else ---
    for year, ev in ((2020, ev_2020), (2022, ev_2022)):
        actual_diffs: set[tuple[str, str, int, int, str | None, int, int | None, int]] = set()
        for tid, override in ev.table_overrides.items():
            if override.amended_lines is None:
                continue
            orig_table = cursor.mapped_table_by_id[tid]
            assert len(override.amended_lines) == len(orig_table.lines)
            for orig_line, new_line in zip(orig_table.lines, override.amended_lines, strict=True):
                assert (orig_line.row_no, orig_line.item_no, orig_line.page) == (
                    new_line.row_no,
                    new_line.item_no,
                    new_line.page,
                )
                orig_by_col = {a.column_no: a.amount_eur for a in orig_line.amounts}
                new_by_col = {a.column_no: a.amount_eur for a in new_line.amounts}
                for col_no in sorted(set(orig_by_col) | set(new_by_col)):
                    old_val = orig_by_col.get(col_no)
                    new_val = new_by_col.get(col_no)
                    assert new_val is not None
                    if old_val != new_val:
                        actual_diffs.add(
                            (
                                override.unit_slug,
                                override.statement,
                                new_line.page,
                                new_line.row_no,
                                new_line.item_no,
                                col_no,
                                old_val,
                                new_val,
                            )
                        )
        expected_diffs = {
            (
                cell.unit_slug,
                cell.statement,
                cell.page,
                cell.row,
                cell.item,
                cell.column,
                cell.printed,
                cell.corrected,
            )
            for cell in ev.summary.amended_cells
        }
        assert actual_diffs == expected_diffs, f"Plan {year}: amended cell diff mismatch"
