"""Archive-gated integration proof: reviewed [[assign]] entries across all released plans.

Reads every archived budget plan PDF (2020 to 2026) without a database, runs
``haushalt.release._evaluate_plans`` with the instance's ``corrections.toml``
(including ``[[hold_back]]``, ``[[refile]]``, ``[[amend]]`` and ``[[assign]]``),
verifies ``manifest.json`` against ``spec/release/haushalt/manifest.schema.json``,
and proves through ``haushalt.answers`` that:
- every released plan's task lens has an empty (absent) ``unassigned`` node;
- the ``1.2.6`` product-group series has a positive figure for every fiscal year
  from 2019 to 2026 via ``get_budget()["years"]`` as well as in each plan's own
  plan-year column.

Skipped cleanly when ``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from haushalt.answers import (
    AmountRow,
    DocumentRow,
    PublishedRelease,
    UnitRow,
    get_budget,
    get_lens,
    get_unit,
)
from haushalt.instance import (
    Amend,
    Assign,
    HoldBack,
    InstanceConfig,
    Refile,
    ZeroTable,
    load_corrections,
    load_instance,
)
from haushalt.load import MappedReading, map_reading, read_pdf
from haushalt.release import (
    _evaluate_plans,
    _LoadedPlan,
    blocks_release,
    resolve_unit_code,
    write_release_files,
)
from haushalt.structure import ResultTotals
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.freeze import ReleaseRow

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]
_BUDGET_PLAN_PDF_PATTERN = re.compile(r"^haushaltsplan_(\d{4})\.pdf$", re.IGNORECASE)


def _discover_archived_plan_pdfs(archive: Path) -> dict[int, Path]:
    """Discover archived yearly budget plan PDFs keyed by plan year."""
    finanzen = archive / "Finanzen"
    assert finanzen.is_dir(), f"Missing Finanzen directory under archive {archive}"
    found: dict[int, Path] = {}
    for candidate in sorted(finanzen.iterdir()):
        if not candidate.is_file():
            continue
        match = _BUDGET_PLAN_PDF_PATTERN.fullmatch(candidate.name)
        if match is not None:
            year = int(match.group(1))
            assert year not in found, f"Duplicate archived budget plan for {year}"
            found[year] = candidate
    return found


@pytest.mark.timeout(480)
def test_archived_plans_have_empty_unassigned_and_continuous_1_2_6_series(
    archive: Path,
    tmp_path: Path,
    instance_with_corrections: Path,
    mapped_load_cursor: Callable[[dict[int, MappedReading]], Any],
    restrict_instance_plan_years: Callable[[InstanceConfig, Collection[int]], InstanceConfig],
) -> None:
    """Every released plan 2020-2026 has no unassigned leaves and a complete 1.2.6 series 2019-2026."""
    instance = load_instance(instance_with_corrections)
    corrections = load_corrections(instance_with_corrections)

    pdfs_by_year = _discover_archived_plan_pdfs(archive)
    expected_plan_years = list(range(2020, 2027))
    for year in expected_plan_years:
        assert year in pdfs_by_year, f"Missing archived plan PDF for {year}"

    hold_backs = tuple(c for c in corrections if isinstance(c, HoldBack))
    refiles = tuple(c for c in corrections if isinstance(c, Refile))
    amends = tuple(c for c in corrections if isinstance(c, Amend))
    assigns = tuple(c for c in corrections if isinstance(c, Assign))
    zero_tables = tuple(c for c in corrections if isinstance(c, ZeroTable))
    assert assigns, "Expected reviewed [[assign]] entries in corrections.toml"

    now = datetime(2026, 12, 18, tzinfo=UTC)
    loads: dict[int, MappedReading] = {}
    plans: list[_LoadedPlan] = []
    for load_id, year in enumerate(expected_plan_years, start=1):
        reading, digest, _ = read_pdf(pdfs_by_year[year], profile=SCHLESWIG_HOLSTEIN)
        loads[load_id] = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
        plans.append(
            _LoadedPlan(
                load_id=load_id,
                document_id=load_id,
                area_id=1,
                plan_year=year,
                kind="budget_plan",
                title=f"Haushaltsplan {year}",
                official_url=f"https://example.invalid/{year}.pdf",
                sha256=digest,
                pages=reading.pages,
                fetched_at=now,
            )
        )

    cursor = mapped_load_cursor(loads)
    evaluated = _evaluate_plans(
        cursor,  # type: ignore[arg-type]
        plans,
        instance,
        hold_backs,
        refiles,
        amends,
        assigns,
        zero_tables=zero_tables,
    )
    assert all(ev.summary.released for ev in evaluated)
    assert all(ev.tree.root_slug == "gesamthaushalt" for ev in evaluated), (
        "Every archived plan (2020-2026) must carry Gesamthaushalt as its single verified root"
    )
    ev_2021 = next(ev for ev in evaluated if ev.loaded.plan_year == 2021)
    assert ev_2021.tree.top_level == ("gesamthaushalt",)
    assert ev_2021.tree.parent["gesamtbudget-0"] == "gesamthaushalt"

    ev_2024 = next(ev for ev in evaluated if ev.loaded.plan_year == 2024)
    assert ev_2024.summary.plan_year_totals == ResultTotals(
        income=27_161_900,
        expenses=30_151_800,
        result=-3_382_900,
    )
    assert len(ev_2024.summary.amended_cells) == 64
    assert {c.unit_slug for c in ev_2024.summary.amended_cells} == {
        "gesamthaushalt",
        "sachbereichs-sonderbudget-3",
        "budgetgruppe-3303",
    }

    # Without the 2024 overall amends, Plan 2024 must be rejected by the overall-vs-leaves check.
    plan_2024 = next(p for p in plans if p.plan_year == 2024)
    [unamended_2024] = _evaluate_plans(
        mapped_load_cursor({plan_2024.load_id: loads[plan_2024.load_id]}),  # type: ignore[arg-type]
        [plan_2024],
        restrict_instance_plan_years(instance, {2024}),
        hold_backs=(),
    )
    assert unamended_2024.summary.released is False
    assert unamended_2024.summary.rejection_reason == "structure check failed"
    blocking_2024 = blocks_release(unamended_2024.summary.structure_mismatches, 2024)
    assert [m.unit.slug for m in blocking_2024] == ["gesamthaushalt"]

    applied_assigns = [asgn for ev in evaluated for asgn in ev.summary.assigned_codes]
    assert len(applied_assigns) == len(assigns)

    # Build PublishedRelease using release.resolve_unit_code (same helper as _insert_published_plan).
    docs: list[DocumentRow] = []
    units: list[UnitRow] = []
    amounts: list[AmountRow] = []
    doc_export_rows: list[tuple[Any, ...]] = []
    unit_export_rows: list[tuple[Any, ...]] = []

    for ev in evaluated:
        y = ev.loaded.plan_year
        docs.append(
            DocumentRow(
                plan_year=y,
                kind=ev.loaded.kind,
                title=ev.loaded.title,
                official_url=ev.loaded.official_url,
                sha256=ev.loaded.sha256,
                pages=ev.loaded.pages or 0,
                fetched_at=now,
                tables=len(ev.candidate_table_ids),
                held_back=len(ev.summary.held_back_tables),
            )
        )
        doc_export_rows.append(
            (
                y,
                ev.loaded.kind,
                ev.loaded.title,
                ev.loaded.official_url,
                ev.loaded.sha256,
                ev.loaded.pages or 0,
                now,
                len(ev.candidate_table_ids),
                len(ev.summary.held_back_tables),
                None,
                None,
            )
        )
        for u in ev.tree.units.values():
            if u.slug not in ev.published_unit_slugs:
                continue
            code = resolve_unit_code(u, instance, ev.assigned_codes_by_slug)
            parent_slug = ev.tree.parent[u.slug]
            units.append(
                UnitRow(
                    plan_year=y,
                    slug=u.slug,
                    level=u.level,
                    key=u.key,
                    code=code,
                    name=u.name,
                    parent_slug=parent_slug,
                )
            )
            unit_export_rows.append((y, u.slug, u.level, u.key, code, u.name, parent_slug))

        for tid in ev.candidate_table_ids:
            orig_table = cursor.mapped_table_by_id[tid]
            orig_unit = cursor.mapped_unit_by_table_id[tid]
            ov = ev.table_overrides.get(tid)
            u_slug = ov.unit_slug if ov is not None else orig_unit.slug
            part = ov.part if ov is not None else orig_table.part
            cstatus = ov.check_status if ov is not None else orig_table.check_status
            lines = (
                ov.amended_lines
                if (ov is not None and ov.amended_lines is not None)
                else orig_table.lines
            )
            for ln in lines:
                for amt in ln.amounts:
                    amounts.append(
                        AmountRow(
                            ars=instance.area.ars,
                            plan_year=y,
                            statement=orig_table.statement,
                            unit_slug=u_slug,
                            part=part,
                            position=ln.position,
                            row_no=ln.row_no,
                            item_no=ln.item_no,
                            breakdown=ln.breakdown,
                            is_total=ln.is_total,
                            account_groups=tuple(ln.account_groups),
                            label=ln.label,
                            column_no=amt.column_no,
                            kind=amt.kind,
                            fiscal_year=amt.fiscal_year,
                            amount_eur=amt.amount_eur,
                            check_status=cstatus,
                            document_sha256=ev.loaded.sha256,
                            page=ln.page,
                        )
                    )

    # Verify manifest.json carries every applied assignment and matches manifest.schema.json.
    release_dir = write_release_files(
        tmp_path,
        label="2026-12-18.1",
        released_at=now,
        licence="CC-BY-4.0",
        ars=instance.area.ars,
        area_name=instance.area.name,
        note="Archive proof with framework-code assignments",
        amounts_rows=[],
        units_rows=sorted(unit_export_rows, key=lambda r: (r[0], r[1])),
        documents_rows=sorted(doc_export_rows, key=lambda r: (r[0], r[4])),
        project_name=instance.project_name,
        held_back=[h for ev in evaluated for h in ev.summary.held_back_tables],
        refiled=[r for ev in evaluated for r in ev.summary.refiled_tables],
        amended=[a for ev in evaluated for a in ev.summary.amended_cells],
        assigned=applied_assigns,
    )
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    schema = json.loads(
        (REPO_ROOT / "spec" / "release" / "haushalt" / "manifest.schema.json").read_text(
            encoding="utf-8"
        )
    )
    jsonschema.Draft202012Validator(schema).validate(manifest)
    assert len(manifest["assigned"]) == len(assigns)

    published = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-18.1",
            released_at=now,
            licence="CC-BY-4.0",
            ars=instance.area.ars,
            area_name=instance.area.name,
            note=None,
        ),
        documents=tuple(docs),
        units=tuple(units),
        amounts=tuple(amounts),
        profile=SCHLESWIG_HOLSTEIN,
    )

    task_nodes_by_plan: dict[int, dict[str, dict[str, Any]]] = {}
    for ev in evaluated:
        year = ev.loaded.plan_year
        task_lens = get_lens(published, instance.area.ars, year, "task")
        by_id = {node["id"]: node for node in task_lens["nodes"]}
        task_nodes_by_plan[year] = by_id

        # 1. No unassigned leaves remain in any released plan (2020-2026).
        assert "unassigned" not in by_id, f"Plan {year} still has unassigned node"

        # 2. The task lens's top-level children (product areas plus any unassigned node) sum to
        # the root node's figures to the euro in every column.
        top_children = [node for node in task_lens["nodes"] if node["parent"] == "root"]
        assert top_children, f"Plan {year} task lens has no top-level children"
        child_figs_by_col: dict[tuple[int | None, str], list[dict[str, Any]]] = {}
        for child in top_children:
            for fig in child["figures"]:
                col_key = (fig["fiscal_year"], fig["role"])
                child_figs_by_col.setdefault(col_key, []).append(fig)
        for root_fig in by_id["root"]["figures"]:
            col_key = (root_fig["fiscal_year"], root_fig["role"])
            matching = child_figs_by_col.get(col_key, [])
            for field in ("income", "expenses", "result"):
                non_null = [entry[field] for entry in matching if entry[field] is not None]
                expected = sum(non_null) if non_null else None
                assert expected == root_fig[field], (
                    f"Plan {year} {col_key} {field}: "
                    f"task areas sum {expected} != root {root_fig[field]}"
                )

        # 3. Product group 1.2.6 exists, keeps its framework label "Brandschutz", and has positive
        # plan-year expenses in every plan.
        assert "group-1-2-6" in by_id, f"Plan {year} is missing group-1-2-6"
        assert by_id["group-1-2-6"]["label"] == "Brandschutz", (
            f"Plan {year} group-1-2-6 label changed to {by_id['group-1-2-6']['label']!r}"
        )
        own_plan_fig = next(
            (
                fig
                for fig in by_id["group-1-2-6"]["figures"]
                if fig["fiscal_year"] == year and fig["role"] == "plan"
            ),
            None,
        )
        assert own_plan_fig is not None, f"Plan {year} group-1-2-6 missing own-year plan column"
        assert own_plan_fig["expenses"] is not None and own_plan_fig["expenses"] > 0

        # 4. Every assigned unit sits under its assigned group in both task lens and unit trail.
        for asgn in ev.summary.assigned_codes:
            parts = asgn.code.split(".")
            area_id = f"area-{parts[0]}"
            group_id = f"group-{'-'.join(parts[:3])}"
            assert by_id[asgn.unit_slug]["parent"] == group_id
            detail = get_unit(published, instance.area.ars, year, asgn.unit_slug)
            assert [step["id"] for step in detail["trails"]["task"]] == [
                "root",
                area_id,
                group_id,
                asgn.unit_slug,
            ]

    # 5. The multi-year 1.2.6 series (via get_budget().years) has a positive figure for 2019..2026.
    budget = get_budget(published, instance.area.ars)
    years_by_fy = {entry["fiscal_year"]: entry for entry in budget["years"]}
    for fy in range(2019, 2027):
        assert fy in years_by_fy, f"Fiscal year {fy} missing from get_budget().years"
        best = years_by_fy[fy]["best"]
        best_plan = int(best["plan_year"])
        best_role = str(best["role"])
        group_126 = task_nodes_by_plan[best_plan].get("group-1-2-6")
        assert group_126 is not None, f"group-1-2-6 missing in best plan {best_plan} for fy {fy}"
        matched_fig = next(
            (
                fig
                for fig in group_126["figures"]
                if fig["fiscal_year"] == fy and fig["role"] == best_role
            ),
            None,
        )
        assert matched_fig is not None, (
            f"group-1-2-6 in plan {best_plan} missing ({fy}, {best_role})"
        )
        assert matched_fig["expenses"] is not None and matched_fig["expenses"] > 0, (
            f"group-1-2-6 has non-positive expenses for fy {fy}: {matched_fig}"
        )

    # 6. Cross-plan equality on assigned years: plan N's own-year plan column for group-1-2-6
    # equals plan N+1's previous_plan column to the euro (catches double counting).
    assigned_years = sorted({asgn.plan_year for asgn in assigns})
    checked_pairs = 0
    for year in assigned_years:
        next_year = year + 1
        if next_year not in task_nodes_by_plan:
            continue
        plan_fig = next(
            (
                fig
                for fig in task_nodes_by_plan[year]["group-1-2-6"]["figures"]
                if fig["fiscal_year"] == year and fig["role"] == "plan"
            ),
            None,
        )
        prev_plan_fig = next(
            (
                fig
                for fig in task_nodes_by_plan[next_year]["group-1-2-6"]["figures"]
                if fig["fiscal_year"] == year and fig["role"] == "previous_plan"
            ),
            None,
        )
        assert plan_fig is not None, f"Plan {year} group-1-2-6 missing plan column"
        assert prev_plan_fig is not None, (
            f"Plan {next_year} group-1-2-6 missing previous_plan column for {year}"
        )
        assert (plan_fig["income"], plan_fig["expenses"], plan_fig["result"]) == (
            prev_plan_fig["income"],
            prev_plan_fig["expenses"],
            prev_plan_fig["result"],
        ), (
            f"group-1-2-6 mismatch between plan {year} ({plan_fig}) and "
            f"plan {next_year} previous_plan ({prev_plan_fig})"
        )
        checked_pairs += 1
    assert checked_pairs >= 2, (
        f"Expected at least 2 consecutive assigned plan pairs, checked {checked_pairs}"
    )
