"""Archive-gated integration proof for D1 (2023) and D2 (2020) corrections.

Reads the archived 2020 and 2023 budget plans without a database, evaluates them
through ``haushalt.release._evaluate_plans`` with the instance's
``corrections.toml``, and verifies that:
- D1: amending the duplicate 2023-2026 and commitment columns of the fire
  brigade's former financial plan (3103-produktgruppe-126, pp. 189-190) to 0
  makes the sum of 2023 financial leaf units equal the printed overall
  financial plan (p. 100) for every summable row in 2023 to 2026 while keeping
  its 2021 actual investment payments (562,428 EUR) and 2021 leaf sums intact;
- D2: amending the misbooked internal charge in 2020 makes the sum of leaf
  units' internal income and expenses equal the printed overall result plan
  (p. 92) for 2019 and 2020.

Skipped cleanly when ``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

from collections import defaultdict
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
from haushalt.proof.printed import printed_table
from haushalt.proof.tables import find_tables
from haushalt.proof.text import pdf_pages
from haushalt.release import _evaluate_plans, _LoadedPlan, blocks_release
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.integration

_SUMMABLE_FIN_ROWS = tuple(str(r) for r in range(1, 37))


def _leaf_financial_sums(
    evaluated: Any,
    cursor: Any,
) -> dict[tuple[str, int], int]:
    """Sum released primary financial leaf tables by (row_no, fiscal_year)."""
    parents_with_fin: set[str] = set()
    fin_tables_by_slug: dict[str, list[tuple[int, Any]]] = defaultdict(list)
    for tid in evaluated.candidate_table_ids:
        table = cursor.mapped_table_by_id[tid]
        if table.statement != "financial":
            continue
        override = evaluated.table_overrides.get(tid)
        slug = (
            override.unit_slug if override is not None else cursor.mapped_unit_by_table_id[tid].slug
        )
        fin_tables_by_slug[slug].append((tid, table))

    for slug in fin_tables_by_slug:
        parent = evaluated.tree.parent.get(slug)
        while parent is not None:
            parents_with_fin.add(parent)
            parent = evaluated.tree.parent.get(parent)

    totals: dict[tuple[str, int], int] = defaultdict(int)
    for slug, tables in fin_tables_by_slug.items():
        if slug in parents_with_fin:
            continue
        primary_tid, primary_table = min(tables, key=lambda pair: pair[1].part)
        override = evaluated.table_overrides.get(primary_tid)
        lines = (
            override.amended_lines
            if override is not None and override.amended_lines is not None
            else primary_table.lines
        )
        for line in lines:
            if line.item_no is not None:
                continue
            for amt in line.amounts:
                if amt.fiscal_year is not None:
                    totals[(str(line.row_no), amt.fiscal_year)] += amt.amount_eur
    return dict(totals)


@pytest.mark.timeout(60)
def test_d1_2023_leaf_financial_sums_equal_printed_overall_plan(
    archive: Path,
    instance_with_corrections: Path,
    mapped_load_cursor: Callable[[dict[int, MappedReading]], Any],
    restrict_instance_plan_years: Callable[[InstanceConfig, Collection[int]], InstanceConfig],
) -> None:
    """D1: 2023-2026 leaf sums equal p. 100 while 2021 fire-brigade payments stay released."""
    instance = load_instance(instance_with_corrections)
    corrections = load_corrections(instance_with_corrections, instance=instance)

    pdf_2023 = archive / "Finanzen" / "Haushaltsplan_2023.pdf"
    assert pdf_2023.is_file(), f"Missing archived 2023 plan at {pdf_2023}"

    reading, digest, _ = read_pdf(pdf_2023, profile=SCHLESWIG_HOLSTEIN)
    mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
    hold_backs = tuple(c for c in corrections if isinstance(c, HoldBack) and c.plan_year == 2023)
    refiles = tuple(c for c in corrections if isinstance(c, Refile) and c.plan_year == 2023)
    amends = tuple(c for c in corrections if isinstance(c, Amend) and c.plan_year == 2023)

    now = datetime(2026, 12, 22, tzinfo=UTC)
    plans = [
        _LoadedPlan(
            load_id=1,
            document_id=1,
            area_id=1,
            plan_year=2023,
            kind="budget_plan",
            title="Haushaltsplan 2023",
            official_url="https://example.invalid/2023.pdf",
            sha256=digest,
            pages=reading.pages,
            fetched_at=now,
        ),
    ]
    cursor = mapped_load_cursor({1: mapped})
    [ev] = _evaluate_plans(
        cursor,  # type: ignore[arg-type]
        plans,
        restrict_instance_plan_years(instance, {2023}),
        hold_backs,
        refiles,
        amends,
    )

    assert ev.summary.released is True
    assert blocks_release(ev.summary.structure_mismatches, 2023) == ()

    # The fire brigade's 2021 actual investment payments (562,428 EUR) stay released.
    fire_2021_inv_out: int | None = None
    for tid in ev.candidate_table_ids:
        table = cursor.mapped_table_by_id[tid]
        if table.statement != "financial":
            continue
        override = ev.table_overrides.get(tid)
        slug = (
            override.unit_slug if override is not None else cursor.mapped_unit_by_table_id[tid].slug
        )
        if slug != "3103-produktgruppe-126":
            continue
        lines = (
            override.amended_lines
            if override is not None and override.amended_lines is not None
            else table.lines
        )
        for line in lines:
            if line.row_no == 34 and line.item_no is None:
                for amt in line.amounts:
                    if amt.fiscal_year == 2021:
                        fire_2021_inv_out = amt.amount_eur
    assert fire_2021_inv_out == 562_428
    assert ev.summary.held_back_tables == ()

    leaf_sums = _leaf_financial_sums(ev, cursor)

    # Read the printed overall financial plan directly via the independent proof reader.
    pages = pdf_pages(pdf_2023)
    overall_fin = next(
        t
        for t in find_tables(pages, instance.root_levels, profile=SCHLESWIG_HOLSTEIN)
        if t.statement == "financial"
    )
    printed = printed_table(overall_fin, profile=SCHLESWIG_HOLSTEIN)

    for row in _SUMMABLE_FIN_ROWS:
        expected_2021 = printed.cell(row, 2021)
        if expected_2021 is None:
            continue
        if row == "36":
            expected_2021 -= (printed.cell("35c", 2021) or 0) + (printed.cell("35e", 2021) or 0)
        actual_2021 = leaf_sums.get((row, 2021), 0)
        assert abs(actual_2021 - expected_2021) <= 3, (
            f"Plan 2023 financial row {row} year 2021: "
            f"leaf sum {actual_2021} differs from printed {expected_2021} beyond rounding"
        )

    for year in (2023, 2024, 2025, 2026):
        for row in _SUMMABLE_FIN_ROWS:
            expected = printed.cell(row, year)
            if expected is None:
                continue
            assert leaf_sums.get((row, year), 0) == expected, (
                f"Plan 2023 financial row {row} year {year}: "
                f"leaf sum {leaf_sums.get((row, year), 0)} != printed {expected}"
            )

    # Review 2 F1 & F2: verify D1 amend notes against 8101's actual printed amounts,
    # document year scope (statute p. 3 and overview p. 73 cover 2023 only), and conciseness.
    fin_8101: dict[tuple[int, int], int] = {}
    for table in mapped.tables:
        if (
            table.statement == "financial"
            and mapped.units[table.unit_index].slug == "8101-produktgruppe-126"
        ):
            for line in table.lines:
                if line.item_no is None:
                    for amt in line.amounts:
                        fin_8101[(line.row_no, amt.column_no)] = amt.amount_eur

    d1_amends = [
        a for a in amends if a.slug == "3103-produktgruppe-126" and a.statement == "financial"
    ]
    assert len(d1_amends) == 56
    for amend in d1_amends:
        note_de = amend.note.lower()
        note_en = (amend.note_en or "").lower()
        if "doppelt" in note_de or "second time" in note_en or "duplicate" in note_en:
            val_8101 = fin_8101.get((amend.row, amend.column), 0)
            assert val_8101 == amend.printed, (
                f"D1 row {amend.row} col {amend.column}: note claims duplicate of 8101, "
                f"but 3103 prints {amend.printed} while 8101 prints {val_8101}"
            )
        if amend.column in (8, 9, 10):
            for forbidden in ("haushaltssatzung", "statute", "s. 73", "p. 73"):
                assert forbidden not in note_de and forbidden not in note_en, (
                    f"D1 row {amend.row} col {amend.column} (2024-2026) must not cite {forbidden!r}"
                )
    assert sum(len(a.note) for a in d1_amends) <= 6_000
    assert sum(len(a.note_en or "") for a in d1_amends) <= 6_000


@pytest.mark.timeout(60)
def test_d2_2020_internal_charges_match_printed_overall_result_plan(
    archive: Path,
    instance_with_corrections: Path,
    mapped_load_cursor: Callable[[dict[int, MappedReading]], Any],
    restrict_instance_plan_years: Callable[[InstanceConfig, Collection[int]], InstanceConfig],
) -> None:
    """D2: after amending 4-51-produktgruppe-511 p. 257, 2020 leaf internal charges match p. 92."""
    instance = load_instance(instance_with_corrections)
    corrections = load_corrections(instance_with_corrections, instance=instance)

    pdf_2020 = archive / "Finanzen" / "haushaltsplan_2020.pdf"
    assert pdf_2020.is_file(), f"Missing archived 2020 plan at {pdf_2020}"

    reading, digest, _ = read_pdf(pdf_2020, profile=SCHLESWIG_HOLSTEIN)
    mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
    hold_backs = tuple(c for c in corrections if isinstance(c, HoldBack) and c.plan_year == 2020)
    refiles = tuple(c for c in corrections if isinstance(c, Refile) and c.plan_year == 2020)
    amends = tuple(c for c in corrections if isinstance(c, Amend) and c.plan_year == 2020)

    now = datetime(2026, 12, 22, tzinfo=UTC)
    plans = [
        _LoadedPlan(
            load_id=1,
            document_id=1,
            area_id=1,
            plan_year=2020,
            kind="budget_plan",
            title="Haushaltsplan 2020",
            official_url="https://example.invalid/2020.pdf",
            sha256=digest,
            pages=reading.pages,
            fetched_at=now,
        ),
    ]
    cursor = mapped_load_cursor({1: mapped})
    [ev] = _evaluate_plans(
        cursor,  # type: ignore[arg-type]
        plans,
        restrict_instance_plan_years(instance, {2020}),
        hold_backs,
        refiles,
        amends,
    )

    assert ev.summary.released is True
    assert ev.summary.structure_mismatches == ()

    # Sum rows 24 (internal_in) and 25 (internal_out) across all result leaf units.
    internal_in: dict[int, int] = defaultdict(int)
    internal_out: dict[int, int] = defaultdict(int)
    for tid in ev.candidate_table_ids:
        table = cursor.mapped_table_by_id[tid]
        if table.statement != "result":
            continue
        override = ev.table_overrides.get(tid)
        slug = (
            override.unit_slug if override is not None else cursor.mapped_unit_by_table_id[tid].slug
        )
        if slug not in ev.tree.leaves:
            continue
        lines = (
            override.amended_lines
            if override is not None and override.amended_lines is not None
            else table.lines
        )
        for line in lines:
            if line.item_no is not None:
                continue
            for amt in line.amounts:
                if amt.fiscal_year is None:
                    continue
                if line.row_no == 24:
                    internal_in[amt.fiscal_year] += amt.amount_eur
                elif line.row_no == 25:
                    internal_out[amt.fiscal_year] += amt.amount_eur

    # Verify against the printed overall result plan (p. 92).
    pages = pdf_pages(pdf_2020)
    overall_res = next(
        t
        for t in find_tables(pages, instance.root_levels, profile=SCHLESWIG_HOLSTEIN)
        if t.statement == "result"
    )
    printed = printed_table(overall_res, profile=SCHLESWIG_HOLSTEIN)

    for year in (2019, 2020):
        assert internal_in[year] == printed.cell("internal_in", year)
        assert internal_out[year] == printed.cell("internal_out", year)
