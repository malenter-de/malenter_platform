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
    Refile,
    load_corrections,
    load_instance,
)
from haushalt.load import MappedReading, MappedTable, MappedUnit, map_reading, read_pdf
from haushalt.release import _evaluate_plans, _LoadedPlan, write_release_files
from haushalt.structure import derive_framework_code
from malenter.freeze import ReleaseRow

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]
_BUDGET_PLAN_PDF_PATTERN = re.compile(r"^haushaltsplan_(\d{4})\.pdf$", re.IGNORECASE)


def _find_instance_with_corrections() -> Path:
    """Return the single instance directory under ``instances/`` carrying ``corrections.toml``."""
    instances_root = REPO_ROOT / "instances"
    matches = [
        inst_dir
        for inst_dir in sorted(instances_root.iterdir())
        if (inst_dir / "instance.toml").is_file() and (inst_dir / "corrections.toml").is_file()
    ]
    assert len(matches) == 1, f"Expected 1 instance with corrections.toml, got {matches}"
    return matches[0]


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


class _MappedLoadCursor:
    """In-memory cursor serving ``_evaluate_plans`` directly from mapped PDF readings."""

    def __init__(self, loads: dict[int, MappedReading]) -> None:
        self._units_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._table_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._has_cents: set[int] = set()
        self._figure_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._table_line_join_rows: dict[int, list[tuple[Any, ...]]] = {}
        self.mapped_table_by_id: dict[int, tuple[MappedTable, MappedUnit]] = {}
        self._rows: list[tuple[Any, ...]] = []

        next_unit_id = 1
        next_table_id = 1
        next_line_id = 1
        for load_id, mapped in loads.items():
            unit_ids_by_index: dict[int, int] = {}
            unit_rows: list[tuple[Any, ...]] = []
            for idx, unit in enumerate(mapped.units):
                uid = next_unit_id
                next_unit_id += 1
                unit_ids_by_index[idx] = uid
                parent_id = (
                    None if unit.parent_index is None else unit_ids_by_index[unit.parent_index]
                )
                unit_rows.append(
                    (uid, unit.slug, unit.level, unit.key, unit.code, unit.name, parent_id)
                )
            self._units_rows[load_id] = unit_rows

            table_rows: list[tuple[Any, ...]] = []
            for table in mapped.tables:
                tid = next_table_id
                next_table_id += 1
                uid = unit_ids_by_index[table.unit_index]
                self.mapped_table_by_id[tid] = (table, mapped.units[table.unit_index])
                table_rows.append(
                    (
                        tid,
                        uid,
                        table.statement,
                        table.part,
                        table.check_status,
                        table.check_notes,
                        list(table.pages),
                    )
                )
                figs: list[tuple[Any, ...]] = []
                join_rows: list[tuple[Any, ...]] = []
                for line in table.lines:
                    lid = next_line_id
                    next_line_id += 1
                    if not line.amounts:
                        join_rows.append(
                            (
                                tid,
                                lid,
                                line.position,
                                line.row_no,
                                line.item_no,
                                line.breakdown,
                                line.is_total,
                                list(line.account_groups),
                                line.label,
                                line.page,
                                None,
                                None,
                                None,
                                None,
                            )
                        )
                    for amount in line.amounts:
                        if amount.amount_cents is not None:
                            self._has_cents.add(tid)
                        join_rows.append(
                            (
                                tid,
                                lid,
                                line.position,
                                line.row_no,
                                line.item_no,
                                line.breakdown,
                                line.is_total,
                                list(line.account_groups),
                                line.label,
                                line.page,
                                amount.column_no,
                                amount.kind,
                                amount.fiscal_year,
                                amount.amount_eur,
                            )
                        )
                        if line.item_no is None and line.row_no in (10, 17, 18, 22, 26):
                            figs.append(
                                (
                                    tid,
                                    line.row_no,
                                    amount.kind,
                                    amount.fiscal_year,
                                    amount.amount_eur,
                                )
                            )
                self._figure_rows[tid] = figs
                self._table_line_join_rows[tid] = join_rows
            table_rows.sort(key=lambda row: (row[1], row[2], row[3], row[0]))
            self._table_rows[load_id] = table_rows

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> _MappedLoadCursor:
        sql = " ".join(query.split())
        if "FROM haushalt.unit" in sql:
            self._rows = list(self._units_rows[int(params[0])])
        elif "FROM haushalt.plan_table" in sql:
            self._rows = list(self._table_rows[int(params[0])])
        elif "a.amount_cents IS NOT NULL" in sql:
            tid = int(params[0])
            self._rows = [(1,)] if tid in self._has_cents else []
        elif "LEFT JOIN haushalt.amount" in sql:
            tids = [int(tid) for tid in params[0]]
            out: list[tuple[Any, ...]] = []
            for tid in tids:
                out.extend(self._table_line_join_rows.get(tid, ()))
            self._rows = out
        elif "l.row_no IN (10, 17, 18, 22, 26)" in sql:
            tids = [int(tid) for tid in params[0]]
            out = []
            for tid in tids:
                out.extend(self._figure_rows.get(tid, ()))
            self._rows = out
        else:
            msg = f"Unexpected query in _MappedLoadCursor: {sql}"
            raise AssertionError(msg)
        return self

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


@pytest.mark.timeout(480)
def test_archived_plans_have_empty_unassigned_and_continuous_1_2_6_series(
    archive: Path,
    tmp_path: Path,
) -> None:
    """Every released plan 2020-2026 has no unassigned leaves and a complete 1.2.6 series 2019-2026."""
    instance_dir = _find_instance_with_corrections()
    instance = load_instance(instance_dir)
    corrections = load_corrections(instance_dir)

    pdfs_by_year = _discover_archived_plan_pdfs(archive)
    expected_plan_years = list(range(2020, 2027))
    for year in expected_plan_years:
        assert year in pdfs_by_year, f"Missing archived plan PDF for {year}"

    hold_backs = tuple(c for c in corrections if isinstance(c, HoldBack))
    refiles = tuple(c for c in corrections if isinstance(c, Refile))
    amends = tuple(c for c in corrections if isinstance(c, Amend))
    assigns = tuple(c for c in corrections if isinstance(c, Assign))
    assert assigns, "Expected reviewed [[assign]] entries in corrections.toml"

    now = datetime(2026, 12, 18, tzinfo=UTC)
    loads: dict[int, MappedReading] = {}
    plans: list[_LoadedPlan] = []
    for load_id, year in enumerate(expected_plan_years, start=1):
        reading, digest, _ = read_pdf(pdfs_by_year[year])
        loads[load_id] = map_reading(reading)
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

    cursor = _MappedLoadCursor(loads)
    evaluated = _evaluate_plans(
        cursor,  # type: ignore[arg-type]
        plans,
        instance,
        hold_backs,
        refiles,
        amends,
        assigns,
    )
    assert all(ev.summary.released for ev in evaluated)

    applied_assigns = [asgn for ev in evaluated for asgn in ev.summary.assigned_codes]
    assert len(applied_assigns) == len(assigns)

    # Build PublishedRelease using the exact same code-resolution logic as _insert_published_plan.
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
            )
        )
        for u in ev.tree.units.values():
            if u.slug not in ev.published_unit_slugs:
                continue
            code = (
                ev.assigned_codes_by_slug[u.slug]
                if u.slug in ev.assigned_codes_by_slug
                else derive_framework_code(
                    level=u.level,
                    key=u.key,
                    printed_code=u.code,
                    key_levels=instance.framework.key_levels,
                )
            )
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
            orig_table, orig_unit = cursor.mapped_table_by_id[tid]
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
    )

    task_nodes_by_plan: dict[int, dict[str, dict[str, Any]]] = {}
    for ev in evaluated:
        year = ev.loaded.plan_year
        task_lens = get_lens(published, instance.area.ars, year, "task")
        dept_lens = get_lens(published, instance.area.ars, year, "department")
        by_id = {node["id"]: node for node in task_lens["nodes"]}
        task_nodes_by_plan[year] = by_id

        # 1. No unassigned leaves remain in any released plan (2020-2026).
        assert "unassigned" not in by_id, f"Plan {year} still has unassigned node"

        # 2. Task and department roots agree to the euro in every column.
        assert task_lens["nodes"][0]["figures"] == dept_lens["nodes"][0]["figures"]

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
