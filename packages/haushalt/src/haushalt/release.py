"""Release checked budget plans into ``published.*`` and write the dataset files.

Command-line interface::

    python -m haushalt.release --instance <dir> --out <dir> --released-by <name> [--note <text>]

The database connection URL is read from :mod:`malenter.config`
(``MALENTER_DATABASE_URL``). The database release runs in a single transaction
using only the privileges of ``malenter_release``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.pq import TransactionStatus

from haushalt.export import (
    PUBLISHED_TABLES,
    TableSpec,
    build_datapackage,
    load_table_spec,
    resolve_spec_tables_dir,
    write_amounts_parquet,
    write_datapackage,
)
from haushalt.instance import (
    CorrectionsError,
    HoldBack,
    InstanceConfig,
    InstanceConfigError,
    load_corrections,
    load_instance,
)
from haushalt.structure import (
    ColumnKey,
    PlanTree,
    PlanUnit,
    ResultTotals,
    TableRef,
    UnitMismatch,
    build_plan_tree,
    check_structure,
    derive_framework_code,
    match_hold_backs,
    plan_totals,
)
from malenter import config, db

DATASET_ID = "haushalt"
ALLOWED_CHECK_STATUSES = frozenset({"exact", "rounding"})
CC_BY_4_0_URL = "https://creativecommons.org/licenses/by/4.0/"
# Neutral fallback when an instance omits [project] name in instance.toml;
# package code names neither a municipality nor a specific deployment.
DEFAULT_PROJECT_NAME = "this open data platform"

AMOUNTS_COLUMNS: tuple[str, ...] = (
    "ars",
    "plan_year",
    "statement",
    "unit_slug",
    "part",
    "position",
    "row_no",
    "item_no",
    "breakdown",
    "is_total",
    "account_groups",
    "label",
    "column_no",
    "kind",
    "fiscal_year",
    "amount_eur",
    "check_status",
    "document_sha256",
    "page",
)

UNITS_COLUMNS: tuple[str, ...] = (
    "plan_year",
    "slug",
    "level",
    "key",
    "code",
    "name",
    "parent_slug",
)

DOCUMENTS_COLUMNS: tuple[str, ...] = (
    "plan_year",
    "kind",
    "title",
    "official_url",
    "sha256",
    "pages",
    "fetched_at",
    "tables",
    "held_back",
)


class ReleaseError(ValueError):
    """Raised when a release cannot be created or written validly."""


def _is_plan_year_column(column: ColumnKey, plan_year: int) -> bool:
    return column.kind == "plan" and column.fiscal_year == plan_year


def _split_structure_mismatches(
    mismatches: Sequence[UnitMismatch],
    plan_year: int,
) -> tuple[tuple[UnitMismatch, ...], tuple[UnitMismatch, ...]]:
    """Split unit mismatches into blocking plan-year mismatches and other-year differences."""
    blocking: list[UnitMismatch] = []
    other_year: list[UnitMismatch] = []
    for unit_err in mismatches:
        plan_cols = tuple(
            col_err
            for col_err in unit_err.mismatches
            if _is_plan_year_column(col_err.column, plan_year)
        )
        other_cols = tuple(
            col_err
            for col_err in unit_err.mismatches
            if not _is_plan_year_column(col_err.column, plan_year)
        )
        if plan_cols:
            blocking.append(UnitMismatch(unit=unit_err.unit, mismatches=plan_cols))
        if other_cols:
            other_year.append(UnitMismatch(unit=unit_err.unit, mismatches=other_cols))
    return tuple(blocking), tuple(other_year)


def blocks_release(
    mismatches: tuple[UnitMismatch, ...], plan_year: int
) -> tuple[UnitMismatch, ...]:
    """Return the mismatches that keep a plan out of a release.

    Only the column of the plan's own year decides. In the columns of other
    years a parent may differ from its leaves without a fault: the
    municipality moves units between departments, and a plan prints its
    earlier years under the structure of its own year for the units but not
    always for their totals. Those differences are reported, not judged.
    """
    return tuple(
        mismatch
        for mismatch in mismatches
        if any(_is_plan_year_column(column.column, plan_year) for column in mismatch.mismatches)
    )


@dataclass(frozen=True)
class HeldBackTable:
    """One loaded table omitted from a release together with its reason."""

    unit_slug: str
    level: str
    key: str | None
    statement: str
    part: int
    reason: str
    plan_year: int | None = None
    unit_name: str = ""

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this held-back table entry for ``manifest.json``."""
        entry: dict[str, Any] = {}
        if self.plan_year is not None:
            entry["plan_year"] = self.plan_year
        entry["unit"] = {
            "slug": self.unit_slug,
            "level": self.level,
            "key": self.key,
            "name": self.unit_name,
        }
        entry["statement"] = self.statement
        entry["part"] = self.part
        entry["reason"] = self.reason
        return entry


@dataclass(frozen=True)
class PlanReleaseSummary:
    """Outcome of checking and (if valid) releasing one loaded budget plan."""

    plan_year: int
    load_id: int
    document_sha256: str
    released: bool
    units: int
    tables_released: int
    held_back_tables: tuple[HeldBackTable, ...]
    structure_mismatches: tuple[UnitMismatch, ...]
    totals: Mapping[ColumnKey, ResultTotals]
    plan_year_totals: ResultTotals | None
    rejection_reason: str | None = None


@dataclass(frozen=True)
class ReleaseResult:
    """Summary of a :func:`release` run."""

    released: bool
    release_id: int | None
    label: str | None
    released_at: datetime | None
    released_by: str
    licence: str | None
    note: str | None
    out_dir: Path | None
    plans: tuple[PlanReleaseSummary, ...]


@dataclass(frozen=True)
class _LoadedPlan:
    load_id: int
    document_id: int
    area_id: int
    plan_year: int
    kind: str
    title: str
    official_url: str
    sha256: str
    pages: int | None
    fetched_at: datetime


@dataclass(frozen=True)
class _LoadedUnit:
    unit_id: int
    slug: str
    level: str
    key: str | None
    code: str | None
    name: str
    parent_id: int | None


@dataclass(frozen=True)
class _LoadedTable:
    table_id: int
    unit_id: int
    statement: str
    part: int
    check_status: str
    check_notes: str | None


@dataclass(frozen=True)
class _EvaluatedPlan:
    loaded: _LoadedPlan
    tree: PlanTree
    published_unit_slugs: frozenset[str]
    candidate_table_ids: tuple[int, ...]
    summary: PlanReleaseSummary


def _published_unit_slugs(tree: PlanTree, released_unit_slugs: set[str]) -> frozenset[str]:
    """Return every unit slug to publish: units with figures, units with any released table, and their tree ancestors."""
    selected = set(tree.has_figures) | released_unit_slugs
    for slug in list(selected):
        ancestor = tree.parent[slug]
        while ancestor is not None and ancestor not in selected:
            selected.add(ancestor)
            ancestor = tree.parent[ancestor]
    return frozenset(selected)


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _format_csv_cell(value: Any) -> str:
    """Format one value according to ``spec/release/haushalt/README.md``."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return " ".join(str(item) for item in value)
    if isinstance(value, datetime):
        return _ensure_utc(value).isoformat()
    return str(value)


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=",", lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_format_csv_cell(value) for value in row])


def _file_digest_and_size(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _license_title_and_url(licence: str) -> tuple[str, str | None]:
    if licence == "CC-BY-4.0":
        return "Creative Commons Attribution 4.0 International (CC BY 4.0)", CC_BY_4_0_URL
    return licence, None


def render_license_text(
    *,
    label: str,
    licence: str,
    area_name: str,
    ars: str,
    project_name: str | None = None,
) -> str:
    """Render ``LICENSE.txt`` with CC BY 4.0 terms and two-part attribution guidance."""
    project_label = project_name or DEFAULT_PROJECT_NAME
    licence_line, licence_url = _license_title_and_url(licence)
    url_line = f"URL: {licence_url}\n" if licence_url is not None else ""
    return (
        f"Dataset: {DATASET_ID} (release {label})\n"
        f"Licence: {licence_line}\n"
        f"SPDX: {licence}\n"
        f"{url_line}\n"
        "You may share and adapt this structured dataset under the licence above,\n"
        "provided you give appropriate credit to both:\n\n"
        f"1. Source of the figures: {area_name} (ARS {ars}), publisher of the official\n"
        "   budget documents listed in documents.csv (each entry names the publisher's\n"
        "   official URL and the SHA-256 of the file that was read; original documents\n"
        "   are not redistributed in this release).\n"
        f"2. Read and checked by: {project_label}, which extracted the structured\n"
        "   tables from the official budget plans and verified their totals.\n\n"
        "Suggested attribution:\n"
        f'"Budget figures: {area_name} (official budget plans); structured dataset\n'
        f'read and checked by {project_label}, release {label}, {licence}."\n'
    )


def _load_published_table_specs(
    spec_tables_dir: Path | None,
) -> dict[str, TableSpec]:
    expected_columns_by_resource: dict[str, tuple[str, ...]] = {
        "amounts": AMOUNTS_COLUMNS,
        "units": UNITS_COLUMNS,
        "documents": DOCUMENTS_COLUMNS,
    }
    try:
        tables_dir = resolve_spec_tables_dir(spec_tables_dir)
        specs: dict[str, TableSpec] = {}
        for resource_name, _csv_name, spec_filename in PUBLISHED_TABLES:
            spec = load_table_spec(tables_dir / spec_filename)
            spec_columns = tuple(col.name for col in spec.columns)
            expected = expected_columns_by_resource[resource_name]
            if spec_columns != expected:
                msg = (
                    f"Table declaration {spec_filename} columns {spec_columns} "
                    f"do not match export columns {expected}"
                )
                raise ReleaseError(msg)
            specs[resource_name] = spec
    except ReleaseError:
        raise
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise ReleaseError(str(exc)) from exc
    return specs


def _populate_release_dir(
    target_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    amounts_rows: Sequence[Sequence[Any]],
    units_rows: Sequence[Sequence[Any]],
    documents_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    held_back: Sequence[HeldBackTable] = (),
    spec_tables_dir: Path | None = None,
) -> None:
    table_specs = _load_published_table_specs(spec_tables_dir)
    released_utc = _ensure_utc(released_at)

    _write_csv(target_dir / "amounts.csv", AMOUNTS_COLUMNS, amounts_rows)
    _write_csv(target_dir / "units.csv", UNITS_COLUMNS, units_rows)
    _write_csv(target_dir / "documents.csv", DOCUMENTS_COLUMNS, documents_rows)

    write_amounts_parquet(
        target_dir / "amounts.parquet",
        table_specs["amounts"],
        AMOUNTS_COLUMNS,
        amounts_rows,
    )

    license_text = render_license_text(
        label=label,
        licence=licence,
        area_name=area_name,
        ars=ars,
        project_name=project_name,
    )
    (target_dir / "LICENSE.txt").write_text(license_text, encoding="utf-8", newline="\n")

    csv_resources: list[tuple[str, str, TableSpec, int, str]] = []
    for resource_name, csv_filename, _spec_filename in PUBLISHED_TABLES:
        csv_bytes, csv_digest = _file_digest_and_size(target_dir / csv_filename)
        csv_resources.append(
            (resource_name, csv_filename, table_specs[resource_name], csv_bytes, csv_digest)
        )

    licence_title, licence_url = _license_title_and_url(licence)
    datapackage = build_datapackage(
        dataset_name=DATASET_ID,
        version=label,
        released_at=released_utc,
        licence_id=licence,
        licence_title=licence_title,
        licence_url=licence_url,
        resources=csv_resources,
    )
    write_datapackage(target_dir / "datapackage.json", datapackage)

    file_entries: list[dict[str, Any]] = []
    for filename in sorted(
        (
            "LICENSE.txt",
            "amounts.csv",
            "amounts.parquet",
            "datapackage.json",
            "documents.csv",
            "units.csv",
        )
    ):
        file_bytes, digest = _file_digest_and_size(target_dir / filename)
        file_entries.append({"path": filename, "bytes": file_bytes, "sha256": digest})

    ordered_held_back = sorted(
        held_back,
        key=lambda item: (item.plan_year or 0, item.unit_slug, item.statement, item.part),
    )
    manifest = {
        "dataset": DATASET_ID,
        "release": label,
        "released_at": released_utc.isoformat(),
        "licence": licence,
        "area": {"ars": ars, "name": area_name},
        "note": note,
        "files": file_entries,
        "held_back": [item.to_manifest_dict() for item in ordered_held_back],
    }
    (target_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _stage_release_files(
    out_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    amounts_rows: Sequence[Sequence[Any]],
    units_rows: Sequence[Sequence[Any]],
    documents_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    held_back: Sequence[HeldBackTable] = (),
    spec_tables_dir: Path | None = None,
) -> tuple[Path, Path]:
    dataset_dir = out_dir / DATASET_ID
    release_dir = dataset_dir / label
    if release_dir.exists():
        msg = f"Release output directory already exists: {release_dir}"
        raise ReleaseError(msg)

    dataset_dir.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(prefix=f".{label}.tmp-", dir=dataset_dir))
    try:
        _populate_release_dir(
            staging_dir,
            label=label,
            released_at=released_at,
            licence=licence,
            ars=ars,
            area_name=area_name,
            note=note,
            amounts_rows=amounts_rows,
            units_rows=units_rows,
            documents_rows=documents_rows,
            project_name=project_name,
            held_back=held_back,
            spec_tables_dir=spec_tables_dir,
        )
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    return staging_dir, release_dir


def write_release_files(
    out_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    amounts_rows: Sequence[Sequence[Any]],
    units_rows: Sequence[Sequence[Any]],
    documents_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    held_back: Sequence[HeldBackTable] = (),
    spec_tables_dir: Path | None = None,
) -> Path:
    """Write the release dataset files, ``datapackage.json``, ``LICENSE.txt`` and ``manifest.json``.

    Writes ``amounts.csv``, ``amounts.parquet``, ``units.csv``, ``documents.csv``,
    ``datapackage.json``, ``LICENSE.txt`` and ``manifest.json`` into a temporary
    staging directory under ``<out_dir>/haushalt/`` and atomically renames it to
    ``<out_dir>/haushalt/<label>/``, refusing to overwrite an existing release
    directory.

    Returns:
        Path to the created release directory ``<out_dir>/haushalt/<label>``.
    """
    staging_dir, release_dir = _stage_release_files(
        out_dir,
        label=label,
        released_at=released_at,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        amounts_rows=amounts_rows,
        units_rows=units_rows,
        documents_rows=documents_rows,
        project_name=project_name,
        held_back=held_back,
        spec_tables_dir=spec_tables_dir,
    )
    try:
        staging_dir.rename(release_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    return release_dir


def _next_release_label(cur: psycopg.Cursor[Any], release_date: str) -> str:
    prefix = f"{release_date}."
    rows = cur.execute(
        """
        SELECT label
        FROM core.release
        WHERE dataset_id = %s AND label LIKE %s
        """,
        (DATASET_ID, f"{prefix}%"),
    ).fetchall()
    counters: list[int] = []
    for (label_value,) in rows:
        label_str = str(label_value)
        if label_str.startswith(prefix):
            suffix = label_str[len(prefix) :]
            if suffix.isascii() and suffix.isdigit():
                counters.append(int(suffix))
    next_counter = max(counters, default=0) + 1
    return f"{prefix}{next_counter}"


def _fetch_dataset_licence(cur: psycopg.Cursor[Any], instance_root: Path) -> str:
    row = cur.execute(
        "SELECT licence FROM core.dataset WHERE id = %s",
        (DATASET_ID,),
    ).fetchone()
    if row is None:
        msg = (
            f"Dataset {DATASET_ID!r} is not registered in core.dataset; "
            f"register it first with `python -m haushalt.register --instance {instance_root}` "
            "(requires the database owner's rights)."
        )
        raise ReleaseError(msg)
    return str(row[0])


def _fetch_area_name(cur: psycopg.Cursor[Any], instance: InstanceConfig) -> str:
    row = cur.execute(
        """
        SELECT name
        FROM core.area
        WHERE ars = %s
        ORDER BY valid_to IS NULL DESC, id ASC
        LIMIT 1
        """,
        (instance.area.ars,),
    ).fetchone()
    return str(row[0]) if row is not None else instance.area.name


def _fetch_current_plans(cur: psycopg.Cursor[Any], ars: str) -> list[_LoadedPlan]:
    rows = cur.execute(
        """
        SELECT DISTINCT ON (cl.plan_year)
            cl.id,
            cl.document_id,
            cl.area_id,
            cl.plan_year,
            d.kind,
            d.title,
            d.official_url,
            d.sha256,
            d.pages,
            d.fetched_at
        FROM haushalt.current_load cl
        JOIN core.area a ON a.id = cl.area_id
        JOIN core.document d ON d.id = cl.document_id
        WHERE a.ars = %s
        ORDER BY cl.plan_year ASC, cl.loaded_at DESC, cl.id DESC
        """,
        (ars,),
    ).fetchall()
    return [
        _LoadedPlan(
            load_id=int(row[0]),
            document_id=int(row[1]),
            area_id=int(row[2]),
            plan_year=int(row[3]),
            kind=str(row[4]),
            title=str(row[5]),
            official_url=str(row[6]),
            sha256=str(row[7]).strip(),
            pages=None if row[8] is None else int(row[8]),
            fetched_at=_ensure_utc(row[9]),
        )
        for row in rows
    ]


def _fetch_load_units(cur: psycopg.Cursor[Any], load_id: int) -> list[_LoadedUnit]:
    rows = cur.execute(
        """
        SELECT id, slug, level, key, code, name, parent_id
        FROM haushalt.unit
        WHERE load_id = %s
        ORDER BY id ASC
        """,
        (load_id,),
    ).fetchall()
    return [
        _LoadedUnit(
            unit_id=int(row[0]),
            slug=str(row[1]),
            level=str(row[2]),
            key=None if row[3] is None else str(row[3]),
            code=None if row[4] is None else str(row[4]),
            name=str(row[5]),
            parent_id=None if row[6] is None else int(row[6]),
        )
        for row in rows
    ]


def _fetch_load_tables(cur: psycopg.Cursor[Any], load_id: int) -> list[_LoadedTable]:
    rows = cur.execute(
        """
        SELECT id, unit_id, statement, part, check_status, check_notes
        FROM haushalt.plan_table
        WHERE load_id = %s
        ORDER BY unit_id ASC, statement ASC, part ASC, id ASC
        """,
        (load_id,),
    ).fetchall()
    return [
        _LoadedTable(
            table_id=int(row[0]),
            unit_id=int(row[1]),
            statement=str(row[2]),
            part=int(row[3]),
            check_status=str(row[4]),
            check_notes=None if row[5] is None else str(row[5]),
        )
        for row in rows
    ]


def _fetch_result_figures(
    cur: psycopg.Cursor[Any],
    table_ids: Sequence[int],
) -> dict[int, dict[ColumnKey, ResultTotals]]:
    if not table_ids:
        return {}
    rows = cur.execute(
        """
        SELECT l.table_id, l.row_no, a.kind, a.fiscal_year, a.amount_eur
        FROM haushalt.line l
        JOIN haushalt.amount a ON a.line_id = l.id
        WHERE l.table_id = ANY(%s)
          AND l.item_no IS NULL
          AND l.row_no IN (10, 18, 26)
        ORDER BY l.table_id ASC, a.column_no ASC, l.row_no ASC
        """,
        (list(table_ids),),
    ).fetchall()

    raw_by_table: dict[int, dict[ColumnKey, dict[int, int]]] = {
        table_id: {} for table_id in table_ids
    }
    for table_id, row_no, kind, fiscal_year, amount_eur in rows:
        col = ColumnKey(
            kind=str(kind),
            fiscal_year=None if fiscal_year is None else int(fiscal_year),
        )
        raw_by_table[int(table_id)].setdefault(col, {})[int(row_no)] = int(amount_eur)

    return {
        table_id: {
            col: ResultTotals(
                income=by_row.get(10, 0),
                expenses=by_row.get(18, 0),
                result=by_row.get(26, 0),
            )
            for col, by_row in cols.items()
        }
        for table_id, cols in raw_by_table.items()
    }


def _evaluate_plans(
    cur: psycopg.Cursor[Any],
    plans: Sequence[_LoadedPlan],
    instance: InstanceConfig,
    hold_backs: Sequence[HoldBack],
) -> list[_EvaluatedPlan]:
    units_by_load: dict[int, list[_LoadedUnit]] = {}
    tables_by_load: dict[int, list[_LoadedTable]] = {}
    all_refs: list[TableRef] = []
    ref_index_by_table_id: dict[int, int] = {}

    for plan in plans:
        units = _fetch_load_units(cur, plan.load_id)
        tables = _fetch_load_tables(cur, plan.load_id)
        units_by_load[plan.load_id] = units
        tables_by_load[plan.load_id] = tables
        unit_by_id = {unit.unit_id: unit for unit in units}
        for table in tables:
            unit = unit_by_id[table.unit_id]
            ref_index_by_table_id[table.table_id] = len(all_refs)
            all_refs.append(
                TableRef(
                    plan_year=plan.plan_year,
                    level=unit.level,
                    key=unit.key,
                    statement=table.statement,
                    slug=unit.slug,
                )
            )

    # Validates every hold_back entry against all loaded tables; raises CorrectionsError if unknown.
    matched_hold_backs = match_hold_backs(all_refs, hold_backs)

    evaluated: list[_EvaluatedPlan] = []
    for plan in plans:
        units = units_by_load[plan.load_id]
        tables = tables_by_load[plan.load_id]
        unit_by_id = {unit.unit_id: unit for unit in units}
        slug_by_id = {unit.unit_id: unit.slug for unit in units}

        candidate_tables: list[_LoadedTable] = []
        held_back_records: list[HeldBackTable] = []

        for table in tables:
            unit = unit_by_id[table.unit_id]
            ref_idx = ref_index_by_table_id[table.table_id]
            hb_entries = matched_hold_backs.get(ref_idx)
            if hb_entries:
                reason = "; ".join(entry.reason for entry in hb_entries)
                held_back_records.append(
                    HeldBackTable(
                        unit_slug=unit.slug,
                        level=unit.level,
                        key=unit.key,
                        statement=table.statement,
                        part=table.part,
                        reason=reason,
                        plan_year=plan.plan_year,
                        unit_name=unit.name,
                    )
                )
                continue
            if table.check_status not in ALLOWED_CHECK_STATUSES:
                reason = (
                    f"check {table.check_status} ({table.check_notes})"
                    if table.check_notes
                    else f"check {table.check_status}"
                )
                held_back_records.append(
                    HeldBackTable(
                        unit_slug=unit.slug,
                        level=unit.level,
                        key=unit.key,
                        statement=table.statement,
                        part=table.part,
                        reason=reason,
                        plan_year=plan.plan_year,
                        unit_name=unit.name,
                    )
                )
                continue
            candidate_tables.append(table)

        # First candidate result table (lowest part) per unit provides rows 10, 18, 26.
        primary_result_table_by_unit: dict[int, int] = {}
        for table in candidate_tables:
            if table.statement == "result" and table.unit_id not in primary_result_table_by_unit:
                primary_result_table_by_unit[table.unit_id] = table.table_id

        figures_by_table = _fetch_result_figures(cur, list(primary_result_table_by_unit.values()))
        plan_units = [
            PlanUnit(
                slug=unit.slug,
                level=unit.level,
                key=unit.key,
                code=unit.code,
                name=unit.name,
                printed_parent_slug=None if unit.parent_id is None else slug_by_id[unit.parent_id],
                result_figures=figures_by_table[primary_result_table_by_unit[unit.unit_id]]
                if unit.unit_id in primary_result_table_by_unit
                else None,
            )
            for unit in units
        ]

        tree = build_plan_tree(plan_units, root_levels=instance.root_levels)
        mismatches = check_structure(tree, plan.plan_year)
        totals = plan_totals(tree)
        plan_year_total = totals.get(ColumnKey(kind="plan", fiscal_year=plan.plan_year))
        released_table_unit_slugs = {slug_by_id[table.unit_id] for table in candidate_tables}
        published_slugs = _published_unit_slugs(tree, released_table_unit_slugs)

        if not candidate_tables:
            plan_released = False
            rejection_reason: str | None = "no releasable tables"
        elif blocks_release(mismatches, plan.plan_year):
            plan_released = False
            rejection_reason = "structure check failed"
        else:
            plan_released = True
            rejection_reason = None

        summary = PlanReleaseSummary(
            plan_year=plan.plan_year,
            load_id=plan.load_id,
            document_sha256=plan.sha256,
            released=plan_released,
            units=len(published_slugs),
            tables_released=len(candidate_tables) if plan_released else 0,
            held_back_tables=tuple(held_back_records),
            structure_mismatches=mismatches,
            totals=totals,
            plan_year_totals=plan_year_total,
            rejection_reason=rejection_reason,
        )
        evaluated.append(
            _EvaluatedPlan(
                loaded=plan,
                tree=tree,
                published_unit_slugs=published_slugs,
                candidate_table_ids=tuple(table.table_id for table in candidate_tables),
                summary=summary,
            )
        )

    return evaluated


def _insert_published_plan(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    instance: InstanceConfig,
    evaluated: _EvaluatedPlan,
) -> None:
    loaded = evaluated.loaded
    if loaded.pages is None:
        msg = f"Document {loaded.sha256} for plan {loaded.plan_year} has null page count"
        raise ReleaseError(msg)

    cur.execute(
        """
        INSERT INTO published.haushalt_document (
            release_id, plan_year, kind, title, official_url,
            sha256, pages, fetched_at, tables, held_back
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            release_id,
            loaded.plan_year,
            loaded.kind,
            loaded.title,
            loaded.official_url,
            loaded.sha256,
            loaded.pages,
            loaded.fetched_at,
            len(evaluated.candidate_table_ids),
            len(evaluated.summary.held_back_tables),
        ),
    )

    unit_rows = [
        (
            release_id,
            loaded.plan_year,
            unit.slug,
            unit.level,
            unit.key,
            derive_framework_code(
                level=unit.level,
                key=unit.key,
                printed_code=unit.code,
                key_levels=instance.framework.key_levels,
            ),
            unit.name,
            evaluated.tree.parent[unit.slug],
        )
        for unit in evaluated.tree.units.values()
        if unit.slug in evaluated.published_unit_slugs
    ]
    if unit_rows:
        cur.executemany(
            """
            INSERT INTO published.haushalt_unit
                (release_id, plan_year, slug, level, key, code, name, parent_slug)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            unit_rows,
        )

    if evaluated.candidate_table_ids:
        cur.execute(
            """
            INSERT INTO published.haushalt_amount (
                release_id,
                ars,
                plan_year,
                statement,
                unit_slug,
                part,
                position,
                row_no,
                item_no,
                breakdown,
                is_total,
                account_groups,
                label,
                column_no,
                kind,
                fiscal_year,
                amount_eur,
                check_status,
                document_sha256,
                page
            )
            SELECT
                %s,
                %s,
                %s,
                pt.statement,
                u.slug,
                pt.part,
                l.position,
                l.row_no,
                l.item_no,
                l.breakdown,
                l.is_total,
                l.account_groups,
                l.label,
                a.column_no,
                a.kind,
                a.fiscal_year,
                a.amount_eur,
                pt.check_status,
                %s,
                l.page
            FROM haushalt.plan_table pt
            JOIN haushalt.unit u ON u.id = pt.unit_id
            JOIN haushalt.line l ON l.table_id = pt.id
            JOIN haushalt.amount a ON a.line_id = l.id
            WHERE pt.id = ANY(%s)
            ORDER BY pt.statement, u.slug, pt.part, l.position, a.column_no
            """,
            (
                release_id,
                ars,
                loaded.plan_year,
                loaded.sha256,
                list(evaluated.candidate_table_ids),
            ),
        )


def _fetch_published_export_rows(
    cur: psycopg.Cursor[Any],
    release_id: int,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    amounts = cur.execute(
        """
        SELECT
            ars, plan_year, statement, unit_slug, part, position, row_no,
            item_no, breakdown, is_total, account_groups, label, column_no,
            kind, fiscal_year, amount_eur, check_status, document_sha256, page
        FROM published.haushalt_amount
        WHERE release_id = %s
        ORDER BY plan_year, statement, unit_slug, part, position, column_no
        """,
        (release_id,),
    ).fetchall()

    units = cur.execute(
        """
        SELECT plan_year, slug, level, key, code, name, parent_slug
        FROM published.haushalt_unit
        WHERE release_id = %s
        ORDER BY plan_year, slug
        """,
        (release_id,),
    ).fetchall()

    documents = cur.execute(
        """
        SELECT plan_year, kind, title, official_url, sha256, pages, fetched_at, tables, held_back
        FROM published.haushalt_document
        WHERE release_id = %s
        ORDER BY plan_year, sha256
        """,
        (release_id,),
    ).fetchall()

    return list(amounts), list(units), list(documents)


def release(
    connection: psycopg.Connection[Any],
    instance: InstanceConfig,
    *,
    released_by: str,
    out_dir: Path | None = None,
    note: str | None = None,
    released_at: datetime | None = None,
    corrections: Sequence[HoldBack] | None = None,
    spec_tables_dir: Path | None = None,
) -> ReleaseResult:
    """Release checked budget plans into ``published.*`` and optionally write dataset files.

    Runs inside a single database transaction using only the rights of
    ``malenter_release``. For each loaded plan year of ``instance.area.ars``,
    selects the latest current load, filters out ``failed`` / ``incomplete``
    tables and reviewed ``[[hold_back]]`` entries, verifies the unit hierarchy
    totals, and publishes every passing plan under a new ``core.release``.

    Plans whose structure check fails are left out and reported with their
    offending units. When no plan passes, nothing is written to the database
    or to ``out_dir``.

    Args:
        connection: Open ``psycopg`` connection (with ``malenter_release`` rights).
        instance: Validated instance configuration.
        released_by: Name of the person releasing this version (must be non-empty).
        out_dir: Optional output root directory; dataset files go into
            ``<out_dir>/haushalt/<label>/`` when provided.
        note: Optional release note recorded in ``core.release`` and ``published.release``.
        released_at: Optional release timestamp; defaults to current UTC time.
        corrections: Optional reviewed hold-back entries; defaults to reading
            ``<instance.root>/corrections.toml``.

    Returns:
        A :class:`ReleaseResult` detailing the release and per-plan outcomes.

    Raises:
        CorrectionsError: If ``corrections.toml`` is malformed or names an unknown table.
        ReleaseError: If ``core.dataset`` lacks ``'haushalt'``, an output folder
            already exists, or required release metadata is invalid.
    """
    if not isinstance(released_by, str) or not released_by.strip():
        msg = "released_by must be a non-empty string"
        raise ReleaseError(msg)
    actor = released_by.strip()

    conn_info = getattr(connection, "info", None)
    if conn_info is not None and conn_info.transaction_status != TransactionStatus.IDLE:
        status_name = getattr(
            conn_info.transaction_status,
            "name",
            str(conn_info.transaction_status),
        )
        msg = (
            "release() requires an idle connection outside an open transaction "
            f"(got transaction status {status_name}); commit or roll back before calling release()"
        )
        raise ReleaseError(msg)

    local_timestamp = datetime.now().astimezone() if released_at is None else released_at
    label_date = local_timestamp.date().isoformat()
    timestamp = _ensure_utc(local_timestamp)
    hold_backs = load_corrections(instance.root) if corrections is None else tuple(corrections)

    staging_dir: Path | None = None
    target_dir: Path | None = None
    try:
        with connection.transaction(), connection.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_release")
            licence = _fetch_dataset_licence(cur, instance.root)
            area_name = _fetch_area_name(cur, instance)
            loaded_plans = _fetch_current_plans(cur, instance.area.ars)
            evaluated = _evaluate_plans(cur, loaded_plans, instance, hold_backs)
            passing = [item for item in evaluated if item.summary.released]
            summaries = tuple(item.summary for item in evaluated)

            if not passing:
                return ReleaseResult(
                    released=False,
                    release_id=None,
                    label=None,
                    released_at=None,
                    released_by=actor,
                    licence=licence,
                    note=note,
                    out_dir=None,
                    plans=summaries,
                )

            label = _next_release_label(cur, label_date)
            rel_row = cur.execute(
                """
                INSERT INTO core.release (dataset_id, label, released_at, released_by, note)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (DATASET_ID, label, timestamp, actor, note),
            ).fetchone()
            if rel_row is None:
                msg = "INSERT INTO core.release did not return an id"
                raise RuntimeError(msg)
            release_id = int(rel_row[0])

            cur.execute(
                """
                INSERT INTO published.release
                    (release_id, dataset_id, label, released_at, licence, ars, area_name, note)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    release_id,
                    DATASET_ID,
                    label,
                    timestamp,
                    licence,
                    instance.area.ars,
                    area_name,
                    note,
                ),
            )

            for item in passing:
                _insert_published_plan(
                    cur,
                    release_id=release_id,
                    ars=instance.area.ars,
                    instance=instance,
                    evaluated=item,
                )

            if out_dir is not None:
                amounts_rows, units_rows, documents_rows = _fetch_published_export_rows(
                    cur, release_id
                )
                released_held_back = [
                    held for item in passing for held in item.summary.held_back_tables
                ]
                staging_dir, target_dir = _stage_release_files(
                    out_dir,
                    label=label,
                    released_at=timestamp,
                    licence=licence,
                    ars=instance.area.ars,
                    area_name=area_name,
                    note=note,
                    amounts_rows=amounts_rows,
                    units_rows=units_rows,
                    documents_rows=documents_rows,
                    project_name=instance.project_name,
                    held_back=released_held_back,
                    spec_tables_dir=spec_tables_dir,
                )
    except Exception:
        if staging_dir is not None:
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    written_dir: Path | None = None
    if staging_dir is not None and target_dir is not None:
        try:
            staging_dir.rename(target_dir)
        except OSError as exc:
            msg = (
                f"Release {label} committed to the database (id {release_id}), "
                f"but moving staged files from {staging_dir} to {target_dir} failed: {exc}. "
                f"Staged files were kept at {staging_dir}."
            )
            raise ReleaseError(msg) from exc
        written_dir = target_dir

    return ReleaseResult(
        released=True,
        release_id=release_id,
        label=label,
        released_at=timestamp,
        released_by=actor,
        licence=licence,
        note=note,
        out_dir=written_dir,
        plans=summaries,
    )


def _format_mismatch_lines(mismatches: Sequence[UnitMismatch]) -> list[str]:
    lines: list[str] = []
    for unit_err in mismatches:
        key_part = f" {unit_err.unit.key}" if unit_err.unit.key else ""
        for col_err in unit_err.mismatches:
            col_year = (
                "" if col_err.column.fiscal_year is None else f" {col_err.column.fiscal_year}"
            )
            lines.append(
                f"    - {unit_err.unit.level}{key_part} ({unit_err.unit.slug}) "
                f"[{col_err.column.kind}{col_year}]: "
                f"printed (income={col_err.printed.income}, "
                f"expenses={col_err.printed.expenses}, "
                f"result={col_err.printed.result}), "
                f"leaves (income={col_err.computed.income}, "
                f"expenses={col_err.computed.expenses}, "
                f"result={col_err.computed.result}), "
                f"tolerance {col_err.tolerance} EUR ({col_err.leaf_count} leaves)"
            )
    return lines


def format_release_summary(result: ReleaseResult) -> str:
    """Format a human-readable operator summary of one release run."""
    lines: list[str] = []
    released_count = sum(1 for plan in result.plans if plan.released)
    if result.released and result.label is not None:
        dest = f" -> {result.out_dir}" if result.out_dir is not None else ""
        lines.append(
            f"release {result.label} (id {result.release_id}): "
            f"{released_count} of {len(result.plans)} plan(s) released{dest}"
        )
    else:
        lines.append(f"no release written: 0 of {len(result.plans)} plan(s) released")

    for plan in result.plans:
        status = "released" if plan.released else f"not released ({plan.rejection_reason})"
        blocking, other_year = _split_structure_mismatches(
            plan.structure_mismatches, plan.plan_year
        )
        verdict = "ok" if not blocking else f"failed ({len(blocking)} unit(s) off)"
        lines.append(
            f"plan {plan.plan_year} [{status}]: {plan.units} units, "
            f"{plan.tables_released} tables released, {len(plan.held_back_tables)} held back, "
            f"structure check: {verdict}"
        )
        if plan.plan_year_totals is not None:
            totals = plan.plan_year_totals
            lines.append(
                f"  totals {plan.plan_year}: income {totals.income} EUR, "
                f"expenses {totals.expenses} EUR, result {totals.result} EUR"
            )
        else:
            lines.append(f"  totals {plan.plan_year}: none")

        if plan.held_back_tables:
            lines.append("  held back:")
            for held in plan.held_back_tables:
                key_part = f" {held.key}" if held.key else ""
                lines.append(
                    f"    - {held.level}{key_part} ({held.statement} part {held.part}): "
                    f"{held.reason}"
                )

        if blocking:
            lines.append(f"  blocking structure mismatches ({len(blocking)} unit(s)):")
            lines.extend(_format_mismatch_lines(blocking))

        if other_year:
            lines.append(
                f"  other-year structure differences ({len(other_year)} unit(s), not blocking):"
            )
            lines.extend(_format_mismatch_lines(other_year))

    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m haushalt.release",
        description="Release checked budget plans into published and write the dataset files.",
    )
    parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml and optional corrections.toml).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output root directory; dataset files are written into <out>/haushalt/<label>/.",
    )
    parser.add_argument(
        "--note",
        default=None,
        help="Optional release note describing what changed since the previous release.",
    )
    parser.add_argument(
        "--released-by",
        required=True,
        help="Name of the person releasing this version (recorded in core.release).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m haushalt.release`` CLI.

    Args:
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` when at least one plan was released, ``1`` otherwise or on error.
    """
    args = _build_parser().parse_args(argv)
    try:
        actor = args.released_by.strip()
        if not actor:
            msg = "released_by must be a non-empty string"
            raise ReleaseError(msg)
        instance = load_instance(args.instance)
        corrections = load_corrections(args.instance)
        url = config.database_url()
        conninfo = db.psycopg_url(url)
        with psycopg.connect(conninfo) as conn:
            result = release(
                conn,
                instance,
                out_dir=args.out,
                note=args.note,
                released_by=actor,
                corrections=corrections,
            )
    except (
        config.ConfigError,
        InstanceConfigError,
        CorrectionsError,
        ReleaseError,
        psycopg.Error,
        OSError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(format_release_summary(result))
    return 0 if result.released else 1


if __name__ == "__main__":
    raise SystemExit(main())
