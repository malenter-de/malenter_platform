"""Freeze every ``x-frozen: true`` read-API answer of a budget release to JSON files.

Usage::

    python -m haushalt.freeze --instance <dir> --release <label or "latest"> --out <dir> [--spec <path>]

Reads ``MALENTER_DATABASE_URL`` through :mod:`malenter.config` (never
``os.environ`` directly), queries ``published.*`` via :mod:`haushalt.answers`,
validates every generated answer against the OpenAPI 3.1 contract before
writing, and writes deterministic UTF-8 JSON with sorted keys.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import psycopg

from haushalt.answers import (
    ACCOUNTS_UNIT_SLUG,
    AccountsItemsMismatch,
    ProblemError,
    PublishedRelease,
    get_accounts,
    get_budget,
    get_lens,
    get_original_lens,
    get_original_plan,
    get_plan,
    get_tax_overview,
    get_unit,
    list_budgets,
    list_documents,
    load_release,
    require_statement_checks,
)
from haushalt.caveats import build_caveats_answer
from haushalt.income import available_income_years, build_income_answer
from haushalt.instance import InstanceConfigError, load_instance
from haushalt.schedules import build_schedules_answer
from haushalt.series import (
    ReleaseSeriesContext,
    build_comparisons_answer,
    build_flow_answer,
    build_investments_answer,
    build_series_answer,
)
from haushalt.supplements_api import build_supplements_answer
from haushalt.topics import build_topics_answer
from haushaltsrecht import StateProfile, UnknownStateError
from malenter import config, db
from malenter.freeze import (
    JSON_SCHEMA_2020_12,
    YAML_ERROR,
    ContractValidationError,
    ContractValidator,
    format_iso_utc,
    resolve_default_spec,
    write_frozen_answers,
)
from malenter.freeze import (
    load_contract_validator as _load_contract_validator,
)

DEFAULT_SPEC_PATH = Path("spec/api/haushalt.openapi.yaml")
_LOGGER = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_SPEC_PATH",
    "JSON_SCHEMA_2020_12",
    "AccountsItemsMismatch",
    "ContractValidationError",
    "ContractValidator",
    "build_frozen_answers",
    "freeze_release",
    "load_contract_validator",
    "main",
]


def _require_valid_block(
    value: object,
    *,
    address: str,
    context: str,
    valid_row_blocks: frozenset[str],
) -> None:
    if not isinstance(value, str) or value not in valid_row_blocks:
        msg = f"{address}: {context} is missing a valid statutory block (got {value!r})"
        raise ValueError(msg)


def _validate_document_correction_blocks(
    doc: Mapping[str, Any],
    *,
    address: str,
    valid_row_blocks: frozenset[str],
) -> None:
    for idx, corr in enumerate(doc.get("corrections") or ()):
        if corr.get("kind") == "amend" and corr.get("row") is not None:
            _require_valid_block(
                corr.get("block"),
                address=address,
                context=f"corrections[{idx}] (row {corr.get('row')})",
                valid_row_blocks=valid_row_blocks,
            )


def _verify_answer_blocks(
    answers: Sequence[tuple[str, str, dict[str, Any]]],
    *,
    profile: StateProfile,
) -> None:
    """Ensure every kind, table line and amend correction carries a valid statutory block."""
    valid_blocks = profile.valid_row_blocks
    for op_id, address, payload in answers:
        if op_id in ("getLens", "getOriginalLens"):
            for node in payload.get("nodes") or ():
                node_id = node.get("id")
                for field in ("kinds", "financial_kinds"):
                    for entry in node.get(field) or ():
                        _require_valid_block(
                            entry.get("block"),
                            address=address,
                            context=f"node {node_id!r} {field} row {entry.get('row')}",
                            valid_row_blocks=valid_blocks,
                        )
        elif op_id == "getAccounts":
            for field in ("result", "financial"):
                for entry in payload.get(field) or ():
                    _require_valid_block(
                        entry.get("block"),
                        address=address,
                        context=f"accounts {field} row {entry.get('row')}",
                        valid_row_blocks=valid_blocks,
                    )
            if isinstance(payload.get("document"), Mapping):
                _validate_document_correction_blocks(
                    payload["document"], address=address, valid_row_blocks=valid_blocks
                )
        elif op_id == "getUnit":
            for table in payload.get("tables") or ():
                stmt = table.get("statement")
                for line in table.get("lines") or ():
                    if line.get("row") is None:
                        continue
                    _require_valid_block(
                        line.get("block"),
                        address=address,
                        context=f"table {stmt} line row {line.get('row')}",
                        valid_row_blocks=valid_blocks,
                    )
            if isinstance(payload.get("document"), Mapping):
                _validate_document_correction_blocks(
                    payload["document"], address=address, valid_row_blocks=valid_blocks
                )
        elif op_id in ("getPlan", "getOriginalPlan"):
            if isinstance(payload.get("document"), Mapping):
                _validate_document_correction_blocks(
                    payload["document"], address=address, valid_row_blocks=valid_blocks
                )
        elif op_id == "getBudget":
            for plan in payload.get("plans") or ():
                if isinstance(plan.get("document"), Mapping):
                    _validate_document_correction_blocks(
                        plan["document"], address=address, valid_row_blocks=valid_blocks
                    )
        elif op_id == "listDocuments":
            for doc in payload.get("documents") or ():
                if isinstance(doc, Mapping):
                    _validate_document_correction_blocks(
                        doc, address=address, valid_row_blocks=valid_blocks
                    )
        elif op_id == "getIncome":
            for view_name in ("default", "planned", "plan_actual", "original_plan"):
                view_obj = payload.get(view_name)
                if not isinstance(view_obj, Mapping):
                    continue
                for kind in view_obj.get("kinds") or ():
                    _require_valid_block(
                        kind.get("block"),
                        address=address,
                        context=f"{view_name} income kind {kind.get('slug_en')!r}",
                        valid_row_blocks=valid_blocks,
                    )
                levies_obj = view_obj.get("levies")
                if isinstance(levies_obj, Mapping):
                    for blk_name in ("transfers", "interest"):
                        blk = levies_obj.get(blk_name)
                        if isinstance(blk, Mapping):
                            _require_valid_block(
                                blk.get("block"),
                                address=address,
                                context=f"{view_name} levies.{blk_name}",
                                valid_row_blocks=valid_blocks,
                            )
        elif op_id == "getTopics":
            for topic in payload.get("topics") or ():
                tid = topic.get("id")
                for yr in topic.get("years") or ():
                    fy = yr.get("fiscal_year")
                    acc = yr.get("accounts")
                    if not isinstance(acc, Mapping):
                        continue
                    for bs in acc.get("covered_block_slugs") or ():
                        _require_valid_block(
                            bs.get("block"),
                            address=address,
                            context=f"topic {tid!r} {fy} covered_block_slugs",
                            valid_row_blocks=valid_blocks,
                        )
                    for entry in acc.get("entries") or ():
                        if entry.get("block") is not None:
                            _require_valid_block(
                                entry.get("block"),
                                address=address,
                                context=f"topic {tid!r} {fy} entry {entry.get('key')!r}",
                                valid_row_blocks=valid_blocks,
                            )
                    for dropped in acc.get("dropped_original_items") or ():
                        if dropped.get("block") is not None:
                            _require_valid_block(
                                dropped.get("block"),
                                address=address,
                                context=f"topic {tid!r} {fy} dropped {dropped.get('id')!r}",
                                valid_row_blocks=valid_blocks,
                            )
        elif op_id == "getFlow":
            for view_name in ("default", "planned"):
                view_obj = payload.get(view_name)
                if not isinstance(view_obj, Mapping):
                    continue
                for list_name in (
                    "left_items",
                    "zero_income_items",
                    "unreported_income_items",
                    "right_expense_kinds",
                    "zero_expense_kinds",
                    "unreported_expense_kinds",
                ):
                    for item in view_obj.get(list_name) or ():
                        _require_valid_block(
                            item.get("block"),
                            address=address,
                            context=f"{view_name} {list_name} row {item.get('row')}",
                            valid_row_blocks=valid_blocks,
                        )
        elif op_id == "getCaveats":
            for doc in payload.get("documents") or ():
                for grp in doc.get("groups") or ():
                    for idx, corr in enumerate(grp.get("corrections") or ()):
                        if corr.get("kind") == "amend" and corr.get("row") is not None:
                            _require_valid_block(
                                corr.get("block"),
                                address=address,
                                context=f"doc {doc.get('plan_year')} group {grp.get('id')!r} [{idx}]",
                                valid_row_blocks=valid_blocks,
                            )
        elif op_id == "getSupplements":
            for plan_entry in payload.get("plans") or ():
                py = plan_entry.get("plan_year")
                for u_entry in plan_entry.get("units") or ():
                    u_slug = u_entry.get("slug")
                    for tbl in u_entry.get("tables") or ():
                        stmt = tbl.get("statement")
                        for chg in tbl.get("changes") or ():
                            _require_valid_block(
                                chg.get("block"),
                                address=address,
                                context=f"plan {py} unit {u_slug!r} {stmt} change row {chg.get('row')}",
                                valid_row_blocks=valid_blocks,
                            )
                        for drp in tbl.get("dropped_accounts") or ():
                            _require_valid_block(
                                drp.get("block"),
                                address=address,
                                context=f"plan {py} unit {u_slug!r} {stmt} dropped row {drp.get('row')}",
                                valid_row_blocks=valid_blocks,
                            )


def load_contract_validator(spec_path: Path = DEFAULT_SPEC_PATH) -> ContractValidator:
    """Parse an OpenAPI 3.1 YAML contract and build JSON Schema validators."""
    return _load_contract_validator(spec_path)


def build_frozen_answers(
    data: PublishedRelease,
    *,
    product_areas: Mapping[str, str] | None = None,
    warnings: list[AccountsItemsMismatch] | None = None,
    population_by_ars: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Build every frozen operation answer for ``data``.

    Args:
        data: In-memory release snapshot read from ``published.*``, carrying
            its :class:`~haushaltsrecht.StateProfile`.
        product_areas: Optional product-area digit-to-name table; defaults to
            ``data.profile.product_areas``.
        warnings: Optional list receiving any annual-accounts item-sum
            mismatches; when omitted, mismatches are logged as warnings.

    Returns:
        Ordered list of ``(operation_id, address, payload)`` tuples.
    """
    areas_table = dict(data.profile.product_areas) if product_areas is None else product_areas
    answers: list[tuple[str, str, dict[str, Any]]] = []
    found_warnings: list[AccountsItemsMismatch] = []

    budgets_payload = list_budgets(data)
    answers.append(("listBudgets", "/v1/budget", budgets_payload))

    units_by_year: dict[int, list[str]] = {}
    for unit in data.units:
        if unit.slug == ACCOUNTS_UNIT_SLUG:
            continue
        units_by_year.setdefault(unit.plan_year, []).append(unit.slug)
    for slugs in units_by_year.values():
        slugs.sort()

    accounts_years = sorted(
        {doc.plan_year for doc in data.documents if doc.kind == "annual_accounts"},
        reverse=True,
    )

    for entry in budgets_payload["budgets"]:
        ars = str(entry["area"]["ars"])
        budget_payload = get_budget(data, ars)
        tax_overview_payload = get_tax_overview(data, ars)
        answers.append(("getBudget", f"/v1/budget/{ars}", budget_payload))
        answers.append(("listDocuments", f"/v1/budget/{ars}/documents", list_documents(data, ars)))
        answers.append(("getTaxOverview", f"/v1/budget/{ars}/tax-overview", tax_overview_payload))

        plans_by_year: dict[int, dict[str, Any]] = {}
        task_trees: dict[int, dict[str, Any]] = {}
        dept_trees: dict[int, dict[str, Any]] = {}
        orig_plans: dict[int, dict[str, Any]] = {}
        orig_task_trees: dict[int, dict[str, Any]] = {}
        orig_dept_trees: dict[int, dict[str, Any]] = {}
        units_by_year_slug: dict[tuple[int, str], dict[str, Any]] = {}
        accounts_by_year: dict[int, dict[str, Any]] = {}
        accounts_docs_by_year: dict[int, dict[str, Any]] = {}

        for plan_year in entry["plan_years"]:
            year = int(plan_year)
            plan_payload = get_plan(data, ars, year)
            plans_by_year[year] = plan_payload
            answers.append(("getPlan", f"/v1/budget/{ars}/plans/{year}", plan_payload))

            for lens in plan_payload["lenses"]:
                lens_id = str(lens)
                lens_payload = get_lens(
                    data,
                    ars,
                    year,
                    lens_id,
                    product_areas=areas_table,
                    require_stored_checks=True,
                )
                if lens_id == "task":
                    task_trees[year] = lens_payload
                elif lens_id == "department":
                    dept_trees[year] = lens_payload
                answers.append(
                    (
                        "getLens",
                        f"/v1/budget/{ars}/plans/{year}/lenses/{lens_id}",
                        lens_payload,
                    )
                )

            if plan_payload.get("supplements"):
                orig_plan_payload = get_original_plan(data, ars, year)
                orig_plans[year] = orig_plan_payload
                answers.append(
                    (
                        "getOriginalPlan",
                        f"/v1/budget/{ars}/plans/{year}/original",
                        orig_plan_payload,
                    )
                )
                for lens in plan_payload["lenses"]:
                    lens_id = str(lens)
                    orig_lens_payload = get_original_lens(
                        data,
                        ars,
                        year,
                        lens_id,
                        product_areas=areas_table,
                        require_stored_checks=True,
                    )
                    if lens_id == "task":
                        orig_task_trees[year] = orig_lens_payload
                    elif lens_id == "department":
                        orig_dept_trees[year] = orig_lens_payload
                    answers.append(
                        (
                            "getOriginalLens",
                            f"/v1/budget/{ars}/plans/{year}/original/lenses/{lens_id}",
                            orig_lens_payload,
                        )
                    )

            for slug in units_by_year.get(year, ()):
                unit_payload = get_unit(data, ars, year, slug, product_areas=areas_table)
                units_by_year_slug[(year, slug)] = unit_payload
                answers.append(
                    (
                        "getUnit",
                        f"/v1/budget/{ars}/plans/{year}/units/{slug}",
                        unit_payload,
                    )
                )

        for fiscal_year in accounts_years:
            acc_payload = get_accounts(data, ars, fiscal_year, mismatches=found_warnings)
            accounts_by_year[fiscal_year] = acc_payload
            if isinstance(acc_payload.get("document"), Mapping):
                accounts_docs_by_year[fiscal_year] = dict(acc_payload["document"])
            answers.append(
                (
                    "getAccounts",
                    f"/v1/budget/{ars}/accounts/{fiscal_year}",
                    acc_payload,
                )
            )

        series_ctx = ReleaseSeriesContext(
            budget=budget_payload,
            plans_by_year=plans_by_year,
            task_trees=task_trees,
            dept_trees=dept_trees,
            accounts_by_year=accounts_by_year,
            accounts_docs_by_year=accounts_docs_by_year,
            tax_overview=tax_overview_payload,
        )

        answers.append(
            (
                "getTopics",
                f"/v1/budget/{ars}/topics",
                build_topics_answer(
                    data,
                    ars,
                    product_areas=areas_table,
                    require_released=True,
                    prebuilt_budget=budget_payload,
                    prebuilt_task_trees=task_trees,
                    prebuilt_accounts=accounts_by_year,
                    prebuilt_tax_overview=tax_overview_payload,
                    prebuilt_units=units_by_year_slug,
                ),
            )
        )
        series_payload = build_series_answer(
            data,
            ars,
            product_areas=areas_table,
            context=series_ctx,
        )
        answers.append(
            (
                "getSeries",
                f"/v1/budget/{ars}/series",
                series_payload,
            )
        )

        income_tax_overview = tax_overview_payload if data.tax_overview else None
        income_by_year: dict[int, dict[str, Any]] = {}
        for fiscal_year in available_income_years(data, ars):
            income_payload = build_income_answer(
                data,
                ars,
                fiscal_year,
                product_areas=areas_table,
                require_stored_checks=True,
                prebuilt_budget=budget_payload,
                prebuilt_task_trees=task_trees,
                prebuilt_accounts=accounts_by_year,
                prebuilt_tax_overview=income_tax_overview,
                prebuilt_units=units_by_year_slug,
                prebuilt_orig_task_trees=orig_task_trees,
            )
            income_by_year[fiscal_year] = income_payload
            answers.append(
                (
                    "getIncome",
                    f"/v1/budget/{ars}/income/{fiscal_year}",
                    income_payload,
                )
            )

        answers.append(
            (
                "getSupplements",
                f"/v1/budget/{ars}/supplements",
                build_supplements_answer(
                    data,
                    ars,
                    product_areas=areas_table,
                    require_stored_checks=True,
                    context=series_ctx,
                    prebuilt_units=units_by_year_slug,
                    prebuilt_income=income_by_year,
                    prebuilt_orig_plans=orig_plans,
                    prebuilt_orig_task_trees=orig_task_trees,
                    prebuilt_orig_dept_trees=orig_dept_trees,
                    prebuilt_series=series_payload,
                ),
            )
        )
        answers.append(
            (
                "getCaveats",
                f"/v1/budget/{ars}/caveats",
                build_caveats_answer(
                    data,
                    ars,
                    product_areas=areas_table,
                    require_stored_checks=True,
                    context=series_ctx,
                    prebuilt_units=units_by_year_slug,
                    prebuilt_series=series_payload,
                ),
            )
        )

        navigable_years = sorted(
            {
                int(y["fiscal_year"])
                for y in budget_payload.get("years") or ()
                if y.get("status") in ("actual", "plan")
            },
            reverse=True,
        )
        for fiscal_year in navigable_years:
            answers.append(
                (
                    "getComparisons",
                    f"/v1/budget/{ars}/comparisons/{fiscal_year}",
                    build_comparisons_answer(
                        data,
                        ars,
                        fiscal_year,
                        product_areas=areas_table,
                        require_stored_checks=True,
                        context=series_ctx,
                    ),
                )
            )
            answers.append(
                (
                    "getFlow",
                    f"/v1/budget/{ars}/flow/{fiscal_year}",
                    build_flow_answer(
                        data,
                        ars,
                        fiscal_year,
                        product_areas=areas_table,
                        require_stored_checks=True,
                        context=series_ctx,
                    ),
                )
            )
            answers.append(
                (
                    "getInvestments",
                    f"/v1/budget/{ars}/investments/{fiscal_year}",
                    build_investments_answer(
                        data,
                        ars,
                        fiscal_year,
                        product_areas=areas_table,
                        require_stored_checks=True,
                        context=series_ctx,
                    ),
                )
            )
        require_statement_checks(data)
        pop_answer = population_by_ars.get(ars) if population_by_ars is not None else None
        answers.append(
            (
                "getSchedules",
                f"/v1/budget/{ars}/schedules",
                build_schedules_answer(
                    data,
                    ars,
                    require_stored_checks=True,
                    population=pop_answer,
                ),
            )
        )

    if warnings is not None:
        warnings.extend(found_warnings)
    else:
        for mismatch in found_warnings:
            _LOGGER.warning("%s", mismatch.format_warning())

    return answers


def _release_label_sort_key(label: str) -> tuple[str, int]:
    """Sort release labels ``YYYY-MM-DD.N`` numerically by counter, newest last."""
    date_part, sep, counter = label.rpartition(".")
    if sep and counter.isdigit():
        return (date_part, int(counter))
    return (label, 0)


def _find_latest_population_file(root_dir: Path, ars: str) -> Path | None:
    """Locate ``v1/population/<ars>.json`` directly or under ``<root>/bevoelkerung/<latest>/api``."""
    direct = root_dir / "v1" / "population" / f"{ars}.json"
    if direct.is_file():
        return direct
    bev_dir = root_dir / "bevoelkerung"
    if bev_dir.is_dir():
        candidates = [
            (p.name, p / "api" / "v1" / "population" / f"{ars}.json")
            for p in bev_dir.iterdir()
            if p.is_dir() and (p / "api" / "v1" / "population" / f"{ars}.json").is_file()
        ]
        if candidates:
            candidates.sort(key=lambda item: _release_label_sort_key(item[0]))
            return candidates[-1][1]
    return None


def _load_frozen_population(
    api_dir: Path | None,
    ars: str,
    *,
    out_dir: Path | None = None,
) -> Mapping[str, Any] | None:
    search_roots: list[Path] = []
    if api_dir is not None:
        search_roots.append(api_dir)
    if out_dir is not None:
        if out_dir not in search_roots:
            search_roots.append(out_dir)
        # Sibling release root when out_dir is <out>/haushalt/<label>/api
        if out_dir.name == "api" and len(out_dir.parents) >= 3:
            sibling_root = out_dir.parents[2]
            if sibling_root not in search_roots:
                search_roots.append(sibling_root)
    for root in search_roots:
        pop_path = _find_latest_population_file(root, ars)
        if pop_path is not None:
            parsed = json.loads(pop_path.read_text(encoding="utf-8"))
            if isinstance(parsed, Mapping):
                return parsed
    return None


def _load_published_population(
    conn: psycopg.Connection[Any],
    ars: str,
) -> Mapping[str, Any] | None:
    """Read the latest released ``bevoelkerung`` population for ``ars`` from ``published.*``.

    Relies on the published table contract in
    ``spec/tables/published.bevoelkerung_population.yaml`` (primary key
    ``(release_id, ars, reference_date)``) and touches only ``published.release``
    and ``published.bevoelkerung_population`` (both granted to ``malenter_api``)
    so standalone ``just budget-freeze`` can populate ``debt_per_resident``
    without importing the ``bevoelkerung`` package.
    """
    with conn.cursor() as cur:
        rel_row = cur.execute(
            """
            SELECT release_id, dataset_id, label, released_at, licence, ars, area_name, note
            FROM published.release
            WHERE dataset_id = 'bevoelkerung' AND ars = %s
            ORDER BY released_at DESC, release_id DESC
            LIMIT 1
            """,
            (ars,),
        ).fetchone()
        if rel_row is None:
            return None
        pop_release_id = int(rel_row[0])
        fig_rows = cur.execute(
            """
            SELECT reference_date, residents, basis, official_url, sha256
            FROM published.bevoelkerung_population
            WHERE release_id = %s AND ars = %s
            ORDER BY reference_date ASC
            """,
            (pop_release_id, ars),
        ).fetchall()
    if not fig_rows:
        return None
    released_at = rel_row[3]
    released_at_str = (
        format_iso_utc(released_at) if hasattr(released_at, "isoformat") else str(released_at)
    )
    return {
        "release": {
            "label": str(rel_row[2]),
            "released_at": released_at_str,
            "licence": str(rel_row[4]),
        },
        "figures": [
            {
                "reference_date": (r[0].isoformat() if hasattr(r[0], "isoformat") else str(r[0])),
                "residents": int(r[1]),
                "basis": None if r[2] is None else str(r[2]),
                "official_url": str(r[3]),
                "sha256": str(r[4]).strip(),
            }
            for r in fig_rows
        ],
    }


def freeze_release(
    source: PublishedRelease | psycopg.Connection[Any],
    out_dir: Path,
    *,
    release: str = "latest",
    spec_path: Path = DEFAULT_SPEC_PATH,
    product_areas: Mapping[str, str] | None = None,
    warnings: list[AccountsItemsMismatch] | None = None,
    profile: StateProfile | None = None,
    population_api_dir: Path | None = None,
    population_by_ars: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[Path]:
    """Validate and write every frozen answer of a release to ``out_dir``.

    Every answer is validated against ``spec_path`` before any file is written.
    If any answer fails validation, :class:`ContractValidationError` is raised
    naming the address and fault and nothing is written. Any annual-accounts
    row whose items fail the sum check has ``items`` omitted and is reported on
    ``stderr`` (and appended to ``warnings`` when provided).

    Args:
        source: Either an in-memory :class:`PublishedRelease` or an open
            ``psycopg`` connection.
        out_dir: Output root directory (files land at ``<out_dir>/<address>.json``).
        release: Release label or ``"latest"`` (used when ``source`` is a connection).
        spec_path: Path to the OpenAPI 3.1 contract YAML file.
        product_areas: Optional product-area digit-to-name mapping.
        warnings: Optional list receiving any annual-accounts item-sum mismatches.
        profile: Statutory state budget profile; required when ``source`` is a
            database connection (an in-memory :class:`PublishedRelease` carries
            its own profile).

    Returns:
        List of written JSON file paths in deterministic order.
    """
    validator = load_contract_validator(spec_path)
    if isinstance(source, PublishedRelease):
        data = source
    else:
        if profile is None:
            msg = "profile is required when freezing a release from a database connection"
            raise ValueError(msg)
        data = load_release(source, release=release, profile=profile)
    found_warnings: list[AccountsItemsMismatch] = []
    pop_map: dict[str, Mapping[str, Any]] = (
        dict(population_by_ars) if population_by_ars is not None else {}
    )
    if data.release.ars not in pop_map:
        loaded_pop = _load_frozen_population(population_api_dir, data.release.ars, out_dir=out_dir)
        if loaded_pop is None and not isinstance(source, PublishedRelease):
            loaded_pop = _load_published_population(source, data.release.ars)
        if loaded_pop is not None:
            pop_map[data.release.ars] = loaded_pop
        elif data.schedule_amounts:
            print(
                f"warning: no released population answer for {data.release.ars}; "
                "debt_per_resident series will be empty",
                file=sys.stderr,
            )
    answers = build_frozen_answers(
        data,
        product_areas=product_areas,
        warnings=found_warnings,
        population_by_ars=pop_map or None,
    )
    _verify_answer_blocks(answers, profile=data.profile)
    written = write_frozen_answers(
        answers,
        out_dir,
        validator=validator,
        prune_subdir=Path("v1/budget"),
    )
    if warnings is not None:
        warnings.extend(found_warnings)
    for mismatch in found_warnings:
        print(f"warning: {mismatch.format_warning()}", file=sys.stderr)
    return written


def _resolve_default_spec(spec_arg: Path | None) -> Path:
    return resolve_default_spec(spec_arg, DEFAULT_SPEC_PATH)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m haushalt.freeze",
        description="Write frozen budget read-API answers as validated UTF-8 JSON files.",
    )
    parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Instance directory whose instance.toml selects the state profile.",
    )
    parser.add_argument(
        "--release",
        required=True,
        help='Release label (for example "2026-12-17.1") or "latest".',
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output directory for the frozen JSON files.",
    )
    parser.add_argument(
        "--spec",
        type=Path,
        default=None,
        help=f"Path to the OpenAPI contract (default: {DEFAULT_SPEC_PATH}).",
    )
    parser.add_argument(
        "--population-api-dir",
        type=Path,
        default=None,
        help="Optional frozen API directory holding v1/population/<ars>.json for debt per resident.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m haushalt.freeze`` CLI.

    Args:
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success, ``1`` on any configuration, database or validation error.
    """
    args = _build_parser().parse_args(argv)
    try:
        profile = load_instance(args.instance).profile
        spec_path = _resolve_default_spec(args.spec)
        # Validate the spec path early before opening a database connection.
        load_contract_validator(spec_path)

        url = config.database_url()
        conninfo = db.psycopg_url(url)
        with psycopg.connect(conninfo) as conn:
            written = freeze_release(
                conn,
                args.out,
                release=args.release,
                spec_path=spec_path,
                profile=profile,
                population_api_dir=args.population_api_dir,
            )
    except (
        config.ConfigError,
        InstanceConfigError,
        UnknownStateError,
        ProblemError,
        ContractValidationError,
        psycopg.Error,
        OSError,
        ValueError,
        YAML_ERROR,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"wrote {len(written)} files to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
