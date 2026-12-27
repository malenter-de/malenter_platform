"""Shared database release primitives, licence rendering, manifest and staging helpers.

Used by dataset application packages so release
labelling, ``core.release`` / ``published.release`` rows, ``LICENSE.txt``,
``manifest.json`` and atomic release folder staging are implemented once.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import tempfile
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, LiteralString

import psycopg
from psycopg.pq import TransactionStatus

from malenter.export import (
    TableSpec,
    build_datapackage,
    file_digest_and_size,
    load_table_spec,
    resolve_spec_tables_dir,
    write_csv,
    write_datapackage,
    write_parquet,
)
from malenter.instance import InstanceConfig, is_valid_uri

CC_BY_4_0_URL = "https://creativecommons.org/licenses/by/4.0/"
DL_DE_BY_2_0_URL = "https://www.govdata.de/dl-de/by-2-0"
# Neutral fallback when an instance omits [project] name in instance.toml;
# package code names neither a municipality nor a specific deployment.
DEFAULT_PROJECT_NAME = "this open data platform"
METADATA_RELEASE_FILES: frozenset[str] = frozenset(
    {"LICENSE.txt", "datapackage.json", "manifest.json"}
)


class ReleaseError(ValueError):
    """Raised when a release cannot be created or written validly."""


@dataclass(frozen=True)
class SourceRow:
    """One row of ``published.source`` copied from ``core.source`` at release time."""

    source_id: str
    title: str
    publisher: str
    address: str
    licence: str | None


def ensure_utc(value: datetime) -> datetime:
    """Return ``value`` as a timezone-aware UTC ``datetime``."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def validate_released_by(released_by: str) -> str:
    """Validate and trim the required ``released_by`` actor name."""
    if not isinstance(released_by, str) or not released_by.strip():
        msg = "released_by must be a non-empty string"
        raise ReleaseError(msg)
    return released_by.strip()


def require_idle_connection(connection: psycopg.Connection[Any]) -> None:
    """Ensure ``connection`` is outside an open transaction before starting a release."""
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


def license_title_and_url(licence: str) -> tuple[str, str | None]:
    """Return ``(human_title, canonical_url)`` for an SPDX licence identifier."""
    if licence == "CC-BY-4.0":
        return "Creative Commons Attribution 4.0 International (CC BY 4.0)", CC_BY_4_0_URL
    if licence == "DL-DE-BY-2.0":
        return (
            "Datenlizenz Deutschland – Namensnennung – Version 2.0 (dl-de/by-2-0)",
            DL_DE_BY_2_0_URL,
        )
    return licence, None


def render_license_text(
    *,
    dataset_id: str,
    label: str,
    licence: str,
    source_credit: str,
    processor_credit: str,
    suggested_attribution: str,
    files: Sequence[str] = (),
) -> str:
    """Render ``LICENSE.txt`` with standard header, licence metadata and two-part attribution.

    Args:
        dataset_id: Dataset identifier (for example ``"example"``).
        label: Release label (for example ``"2026-12-17.1"``).
        licence: SPDX licence identifier.
        source_credit: Body of attribution item ``1.`` (multi-line text indented by 3 spaces).
        processor_credit: Body of attribution item ``2.`` (multi-line text indented by 3 spaces).
        suggested_attribution: Suggested citation text (rendered inside double quotes).
        files: Optional sequence of declared release filenames to list in the header.

    Returns:
        UTF-8 LF-terminated ``LICENSE.txt`` content.
    """
    licence_line, licence_url = license_title_and_url(licence)
    url_line = f"URL: {licence_url}\n" if licence_url is not None else ""
    files_line = f"Files: {', '.join(files)}\n" if files else ""
    return (
        f"Dataset: {dataset_id} (release {label})\n"
        f"Licence: {licence_line}\n"
        f"SPDX: {licence}\n"
        f"{url_line}"
        f"{files_line}\n"
        "You may share and adapt this structured dataset under the licence above,\n"
        "provided you give appropriate credit to both:\n\n"
        f"1. {source_credit}\n"
        f"2. {processor_credit}\n\n"
        "Suggested attribution:\n"
        f'"{suggested_attribution}"\n'
    )


def next_release_label(
    cur: psycopg.Cursor[Any],
    dataset_id: str,
    release_date: str,
) -> str:
    """Compute the next ``YYYY-MM-DD.<n>`` release label for ``dataset_id``."""
    prefix = f"{release_date}."
    rows = cur.execute(
        """
        SELECT label
        FROM core.release
        WHERE dataset_id = %s AND label LIKE %s
        """,
        (dataset_id, f"{prefix}%"),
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


def fetch_dataset_licence(
    cur: psycopg.Cursor[Any],
    dataset_id: str,
    instance_root: Path,
    *,
    register_command: str,
) -> str:
    """Read ``core.dataset.licence`` for ``dataset_id``, failing clearly if unregistered."""
    row = cur.execute(
        "SELECT licence FROM core.dataset WHERE id = %s",
        (dataset_id,),
    ).fetchone()
    if row is None:
        msg = (
            f"Dataset {dataset_id!r} is not registered in core.dataset; "
            f"register it first with `{register_command} --instance {instance_root}` "
            "(requires the database owner's rights)."
        )
        raise ReleaseError(msg)
    return str(row[0])


def fetch_area_name(cur: psycopg.Cursor[Any], ars: str, fallback_name: str) -> str:
    """Look up the current official area name in ``core.area``, falling back to config."""
    row = cur.execute(
        """
        SELECT name
        FROM core.area
        WHERE ars = %s
        ORDER BY valid_to IS NULL DESC, id ASC
        LIMIT 1
        """,
        (ars,),
    ).fetchone()
    return str(row[0]) if row is not None else fallback_name


def insert_release_rows(
    cur: psycopg.Cursor[Any],
    *,
    dataset_id: str,
    label: str,
    released_at: datetime,
    released_by: str,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
) -> int:
    """Insert matching rows into ``core.release`` and ``published.release`` and return ``release_id``."""
    rel_row = cur.execute(
        """
        INSERT INTO core.release (dataset_id, label, released_at, released_by, note)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (dataset_id, label, released_at, released_by, note),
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
            dataset_id,
            label,
            released_at,
            licence,
            ars,
            area_name,
            note,
        ),
    )
    return release_id


def insert_release_sources(
    cur: psycopg.Cursor[Any],
    release_id: int,
    sources: Sequence[SourceRow],
) -> None:
    """Write one row per source into ``published.source`` for ``release_id``."""
    by_id: dict[str, SourceRow] = {}
    for src in sources:
        existing = by_id.get(src.source_id)
        if existing is not None and existing != src:
            msg = f"Conflicting metadata for source {src.source_id!r} in release {release_id}"
            raise ReleaseError(msg)
        by_id[src.source_id] = src
    if not by_id:
        return
    rows = [
        (
            release_id,
            src.source_id,
            src.title,
            src.publisher,
            src.address,
            src.licence,
        )
        for src in (by_id[key] for key in sorted(by_id))
    ]
    cur.executemany(
        """
        INSERT INTO published.source
            (release_id, source_id, title, publisher, address, licence)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        rows,
    )


def insert_release_sources_for_documents(
    cur: psycopg.Cursor[Any],
    release_id: int,
    document_ids: Sequence[int],
) -> None:
    """Copy the distinct ``core.source`` rows of ``document_ids`` into ``published.source``.

    Prefers the source recorded for the releasing dataset in
    ``core.dataset_document_source`` and falls back to ``core.document.source_id``
    so a shared file loaded first by another dataset still cites the releasing
    dataset's own source.
    """
    unique_ids = sorted({int(doc_id) for doc_id in document_ids})
    if not unique_ids:
        return
    cur.execute(
        """
        INSERT INTO published.source
            (release_id, source_id, title, publisher, address, licence)
        SELECT DISTINCT
            r.id,
            s.id,
            s.title,
            s.publisher,
            s.address,
            s.licence
        FROM core.document d
        JOIN core.source s ON TRUE
        JOIN core.release r ON r.id = %s
        LEFT JOIN core.dataset_document_source ds
          ON ds.document_id = d.id AND ds.dataset_id = r.dataset_id
        WHERE d.id = ANY(%s)
          AND s.id = COALESCE(ds.source_id, d.source_id)
        """,
        (release_id, unique_ids),
    )


def build_manifest_files(target_dir: Path, filenames: Sequence[str]) -> list[dict[str, Any]]:
    """Compute sorted ``{"path", "bytes", "sha256"}`` manifest entries for ``filenames``."""
    entries: list[dict[str, Any]] = []
    for filename in sorted(filenames):
        file_bytes, digest = file_digest_and_size(target_dir / filename)
        entries.append({"path": filename, "bytes": file_bytes, "sha256": digest})
    return entries


def write_manifest(
    path: Path,
    *,
    dataset_id: str,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    files: Sequence[Mapping[str, Any]],
    extra: Mapping[str, Any] | None = None,
) -> None:
    """Write ``manifest.json`` with deterministic UTF-8 LF-terminated JSON."""
    manifest: dict[str, Any] = {
        "dataset": dataset_id,
        "release": label,
        "released_at": ensure_utc(released_at).isoformat(),
        "licence": licence,
        "area": {"ars": ars, "name": area_name},
        "note": note,
        "files": list(files),
    }
    if extra is not None:
        reserved = sorted(key for key in extra if key in manifest)
        if reserved:
            msg = f"manifest extra cannot overwrite core manifest key(s): {', '.join(reserved)}"
            raise ReleaseError(msg)
        for key, value in extra.items():
            manifest[key] = value
    path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def stage_release_dir(
    out_dir: Path,
    dataset_id: str,
    label: str,
    populate: Callable[[Path], None],
) -> tuple[Path, Path]:
    """Create a temporary staging folder under ``<out_dir>/<dataset_id>/`` and populate it.

    Refuses to proceed if ``<out_dir>/<dataset_id>/<label>`` already exists and
    removes the staging folder if ``populate`` raises.
    """
    dataset_dir = out_dir / dataset_id
    release_dir = dataset_dir / label
    if release_dir.exists():
        msg = f"Release output directory already exists: {release_dir}"
        raise ReleaseError(msg)

    dataset_dir.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(prefix=f".{label}.tmp-", dir=dataset_dir))
    try:
        populate(staging_dir)
    except BaseException:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    return staging_dir, release_dir


def commit_staged_dir(
    staging_dir: Path,
    target_dir: Path,
    *,
    label: str,
    release_id: int,
) -> Path:
    """Atomically rename ``staging_dir`` to ``target_dir`` after a committed DB release.

    If the rename fails, preserves ``staging_dir`` and raises :class:`ReleaseError`
    naming both the committed release and the preserved staging directory.
    """
    try:
        staging_dir.rename(target_dir)
    except OSError as exc:
        msg = (
            f"Release {label} committed to the database (id {release_id}), "
            f"but moving staged files from {staging_dir} to {target_dir} failed: {exc}. "
            f"Staged files were kept at {staging_dir}."
        )
        raise ReleaseError(msg) from exc
    return target_dir


def validate_source_row(
    *,
    source_id: str,
    title: str,
    publisher: str,
    address: str,
    licence: str | None,
    require_licence: bool = True,
) -> SourceRow:
    """Validate a ``core.source`` row for publication and return a clean :class:`SourceRow`."""
    clean_licence: str | None = None if licence is None else (licence.strip() or None)
    if require_licence and not clean_licence:
        msg = (
            f"Source {source_id!r} has no licence in core.source; "
            "declare 'licence' on the source before releasing."
        )
        raise ReleaseError(msg)
    clean_title = title.strip()
    clean_publisher = publisher.strip()
    clean_address = address.strip()
    for field_name, value in (
        ("title", clean_title),
        ("publisher", clean_publisher),
        ("address", clean_address),
    ):
        if not value:
            msg = f"Source {source_id!r} has an empty {field_name} in core.source"
            raise ReleaseError(msg)
    if not is_valid_uri(clean_address):
        msg = (
            f"Source {source_id!r} address {clean_address!r} is not a valid URI "
            "(required by the read-API contract)."
        )
        raise ReleaseError(msg)
    return SourceRow(
        source_id=source_id,
        title=clean_title,
        publisher=clean_publisher,
        address=clean_address,
        licence=clean_licence,
    )


def load_published_table_spec(
    table_spec_file: str,
    columns: tuple[str, ...],
    spec_tables_dir: Path | None = None,
) -> TableSpec:
    """Load and verify a published table YAML declaration against ``columns``."""
    try:
        tables_dir = resolve_spec_tables_dir(spec_tables_dir, sentinel=table_spec_file)
        spec = load_table_spec(tables_dir / table_spec_file)
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise ReleaseError(str(exc)) from exc

    spec_columns = tuple(col.name for col in spec.columns)
    if spec_columns != columns:
        msg = (
            f"Table declaration {table_spec_file} columns {spec_columns} "
            f"do not match export columns {columns}"
        )
        raise ReleaseError(msg)
    return spec


@dataclass(frozen=True)
class TableReference:
    """Declared internal reference from one table to another within the same release.

    Every non-null tuple of ``columns`` in the declaring table must match a
    published row's ``target_columns`` in ``target_table`` of the same release.
    """

    columns: tuple[str, ...]
    target_table: str
    target_columns: tuple[str, ...]


@dataclass(frozen=True)
class ReleaseTableExport:
    """Declarative file-export contract for one published table in a release folder."""

    name: str
    table_spec_file: str
    file: str
    columns: tuple[str, ...]
    key: tuple[str, ...]
    normalize_row: Callable[[Sequence[Any]], tuple[Any, ...]]
    sort_key: Callable[[tuple[Any, ...]], Any]
    parquet: bool = False
    allow_empty: bool = False
    references: tuple[TableReference, ...] = ()

    @property
    def parquet_file(self) -> str | None:
        """Companion Parquet filename when ``parquet`` is enabled, else ``None``."""
        if not self.parquet:
            return None
        return f"{Path(self.file).stem}.parquet"

    @property
    def declared_files(self) -> tuple[str, ...]:
        """Ordered filenames written for this table (CSV, plus optional Parquet)."""
        pq = self.parquet_file
        return (self.file, pq) if pq is not None else (self.file,)


@dataclass(frozen=True)
class ReleaseTableSpec:
    """Declarative database and file-export contract for one table in a release."""

    export: ReleaseTableExport
    select_loaded_sql: LiteralString
    insert_published_sql: LiteralString
    select_published_sql: LiteralString
    to_published_row: Callable[[int, Sequence[Any]], tuple[Any, ...]]
    empty_rows_message: Callable[[str, str], str] | None = None
    select_loaded_params: Callable[[InstanceConfig, Any], tuple[Any, ...]] | None = None


@dataclass(frozen=True)
class PreparedDatasetRelease[TContext]:
    """Validated source metadata and dataset-specific context produced before DB insert."""

    source_rows: Sequence[SourceRow]
    manifest_extra: Mapping[str, Any]
    context: TContext


@dataclass(frozen=True)
class DatasetReleaseSpec[TPreState, TContext, TResult]:
    """Declarative description of a transactional release of one or more tables."""

    dataset_id: str
    tables: tuple[ReleaseTableSpec, ...]
    prepare: Callable[
        [Mapping[str, Sequence[Sequence[Any]]], TPreState | None],
        PreparedDatasetRelease[TContext],
    ]
    render_license: Callable[..., str]
    build_result: Callable[..., TResult]
    before_transaction: Callable[[InstanceConfig], TPreState] | None = None
    after_insert: (
        Callable[
            [
                psycopg.Cursor[Any],
                int,
                Mapping[str, Sequence[Sequence[Any]]],
                TPreState | None,
            ],
            None,
        ]
        | None
    ) = None
    after_stage: Callable[[Path, TPreState | None], None] | None = None

    def release(
        self,
        connection: psycopg.Connection[Any],
        instance: InstanceConfig,
        *,
        released_by: str,
        out_dir: Path | None = None,
        note: str | None = None,
        released_at: datetime | None = None,
        spec_tables_dir: Path | None = None,
    ) -> TResult:
        """Run one transactional release under ``SET LOCAL ROLE malenter_release``.

        Copies every declared table's rows into ``published.*`` in order,
        verifies emptiness rules, key uniqueness, total sort order and internal
        references before commit, records ``core.release``,
        ``published.release`` and ``published.source``, and (when ``out_dir``
        is given) atomically stages and renames ``<out_dir>/<dataset>/<label>/``.
        """
        return release_dataset(
            connection,
            instance,
            self,
            released_by=released_by,
            out_dir=out_dir,
            note=note,
            released_at=released_at,
            spec_tables_dir=spec_tables_dir,
        )


def _validate_declared_csv_filename(table_name: str, filename: str) -> None:
    if (
        not filename
        or Path(filename).name != filename
        or "/" in filename
        or "\\" in filename
        or ".." in filename
        or not filename.endswith(".csv")
        or len(filename) <= 4
    ):
        msg = (
            f"Table {table_name!r} declares invalid CSV filename {filename!r}; "
            "expected a plain '<name>.csv' filename."
        )
        raise ReleaseError(msg)


def _validate_table_exports(
    exports: Sequence[ReleaseTableExport],
    spec_tables_dir: Path | None = None,
) -> dict[str, TableSpec]:
    """Validate table declarations, filenames, keys, specs and references."""
    if not exports:
        msg = "Release must declare at least one table"
        raise ReleaseError(msg)

    by_name: dict[str, ReleaseTableExport] = {}
    seen_files: dict[str, str] = {}
    table_specs: dict[str, TableSpec] = {}

    for export in exports:
        if not export.name.strip():
            msg = "Declared release table name must be a non-empty string"
            raise ReleaseError(msg)
        if export.name in by_name:
            msg = f"Duplicate declared table name in release: {export.name!r}"
            raise ReleaseError(msg)
        _validate_declared_csv_filename(export.name, export.file)

        for fname in export.declared_files:
            if fname in METADATA_RELEASE_FILES:
                msg = f"Table {export.name!r} file {fname!r} collides with a reserved metadata file"
                raise ReleaseError(msg)
            owner = seen_files.get(fname)
            if owner is not None:
                msg = f"File {fname!r} is declared by both {owner!r} and {export.name!r}"
                raise ReleaseError(msg)
            seen_files[fname] = export.name

        spec = load_published_table_spec(export.table_spec_file, export.columns, spec_tables_dir)
        col_set = set(export.columns)
        if not export.key:
            msg = f"Table {export.name!r} must declare a non-empty key"
            raise ReleaseError(msg)
        if len(set(export.key)) != len(export.key):
            msg = f"Table {export.name!r} key {export.key} contains duplicate columns"
            raise ReleaseError(msg)
        unknown_key_cols = [c for c in export.key if c not in col_set]
        if unknown_key_cols:
            msg = f"Table {export.name!r} key references unknown column(s): {unknown_key_cols}"
            raise ReleaseError(msg)
        if spec.primary_key and export.key != spec.primary_key:
            msg = (
                f"Table {export.name!r} key {export.key} does not match "
                f"{export.table_spec_file} primary_key {spec.primary_key}"
            )
            raise ReleaseError(msg)

        by_name[export.name] = export
        table_specs[export.name] = spec

    for export in exports:
        src_cols = set(export.columns)
        for ref in export.references:
            if not ref.columns:
                msg = f"Table {export.name!r} declares a reference with no columns"
                raise ReleaseError(msg)
            if len(ref.columns) != len(ref.target_columns):
                msg = (
                    f"Table {export.name!r} reference columns {ref.columns} do not match "
                    f"target columns {ref.target_columns} on {ref.target_table!r}"
                )
                raise ReleaseError(msg)
            missing_src = [c for c in ref.columns if c not in src_cols]
            if missing_src:
                msg = f"Table {export.name!r} reference uses unknown column(s) {missing_src}"
                raise ReleaseError(msg)
            target = by_name.get(ref.target_table)
            if target is None:
                msg = f"Table {export.name!r} references undeclared table {ref.target_table!r}"
                raise ReleaseError(msg)
            target_cols = set(target.columns)
            missing_tgt = [c for c in ref.target_columns if c not in target_cols]
            if missing_tgt:
                msg = (
                    f"Table {export.name!r} reference targets unknown column(s) "
                    f"{missing_tgt} on table {ref.target_table!r}"
                )
                raise ReleaseError(msg)

    return table_specs


def _assert_ordered_sort_key(table_name: str, key: Any) -> None:
    if isinstance(key, float) and math.isnan(key):
        msg = f"Table {table_name!r} sort_key contains NaN and is not a total order"
        raise ReleaseError(msg)
    if isinstance(key, Decimal) and key.is_nan():
        msg = f"Table {table_name!r} sort_key contains NaN and is not a total order"
        raise ReleaseError(msg)
    if isinstance(key, (tuple, list)):
        for item in key:
            _assert_ordered_sort_key(table_name, item)


def _validate_and_order_table_rows(
    export: ReleaseTableExport,
    rows: Sequence[Sequence[Any]],
) -> list[tuple[Any, ...]]:
    """Normalize, check emptiness, unique key and total sort order for one table."""
    normalized = [export.normalize_row(row) for row in rows]
    expected_width = len(export.columns)
    for row_index, row in enumerate(normalized):
        if len(row) != expected_width:
            msg = (
                f"Table {export.name!r} row {row_index} has {len(row)} values, "
                f"expected {expected_width}"
            )
            raise ReleaseError(msg)

    if not normalized:
        if not export.allow_empty:
            msg = f"Table {export.name!r} has no rows and does not allow an empty table"
            raise ReleaseError(msg)
        return []

    key_indices = tuple(export.columns.index(col) for col in export.key)
    seen_keys: set[tuple[Any, ...]] = set()
    for row in normalized:
        row_key = tuple(row[idx] for idx in key_indices)
        if row_key in seen_keys:
            col_desc = export.key[0] if len(export.key) == 1 else ", ".join(export.key)
            val_desc = repr(row_key[0]) if len(row_key) == 1 else repr(row_key)
            msg = f"Table {export.name!r} has duplicate key on ({col_desc}): {val_desc}"
            raise ReleaseError(msg)
        seen_keys.add(row_key)

    keyed: list[tuple[Any, tuple[Any, ...]]] = []
    for row in normalized:
        sk = export.sort_key(row)
        _assert_ordered_sort_key(export.name, sk)
        keyed.append((sk, row))
    try:
        keyed.sort(key=lambda pair: pair[0])
    except TypeError as exc:
        msg = f"Table {export.name!r} sort_key is not totally ordered: {exc}"
        raise ReleaseError(msg) from exc

    for idx in range(1, len(keyed)):
        prev_key = keyed[idx - 1][0]
        cur_key = keyed[idx][0]
        try:
            strictly_ordered = bool(prev_key < cur_key) and not bool(cur_key < prev_key)
        except TypeError as exc:
            msg = f"Table {export.name!r} sort_key is not totally ordered: {exc}"
            raise ReleaseError(msg) from exc
        if not strictly_ordered:
            if prev_key == cur_key:
                msg = (
                    f"Table {export.name!r} row order is not total: duplicate sort key {cur_key!r}"
                )
            else:
                msg = (
                    f"Table {export.name!r} row order is not total: "
                    f"sort keys {prev_key!r} and {cur_key!r} are not comparable"
                )
            raise ReleaseError(msg)

    return [row for _, row in keyed]


def _validate_release_references(
    exports: Sequence[ReleaseTableExport],
    table_specs: Mapping[str, TableSpec],
    rows_by_table: Mapping[str, Sequence[tuple[Any, ...]]],
) -> None:
    """Verify every declared intra-release reference against this release's published rows."""
    by_name = {export.name: export for export in exports}
    for export in exports:
        if not export.references:
            continue
        nullable_by_col = {col.name: col.nullable for col in table_specs[export.name].columns}
        for ref in export.references:
            target = by_name[ref.target_table]
            src_indices = tuple(export.columns.index(col) for col in ref.columns)
            tgt_indices = tuple(target.columns.index(col) for col in ref.target_columns)
            target_values = {
                tuple(row[idx] for idx in tgt_indices) for row in rows_by_table[ref.target_table]
            }
            col_desc = ref.columns[0] if len(ref.columns) == 1 else f"({', '.join(ref.columns)})"
            tgt_col_desc = (
                ref.target_columns[0]
                if len(ref.target_columns) == 1
                else f"({', '.join(ref.target_columns)})"
            )
            for row in rows_by_table[export.name]:
                src_value = tuple(row[idx] for idx in src_indices)
                if any(val is None for val in src_value):
                    for col_name, val in zip(ref.columns, src_value, strict=True):
                        if val is None and not nullable_by_col[col_name]:
                            msg = (
                                f"Table {export.name!r} column {col_name!r} has null value None "
                                f"for non-nullable reference to {ref.target_table!r} ({tgt_col_desc})"
                            )
                            raise ReleaseError(msg)
                    continue
                if src_value not in target_values:
                    val_desc = repr(src_value[0]) if len(src_value) == 1 else repr(src_value)
                    msg = (
                        f"Table {export.name!r} column {col_desc} value {val_desc} "
                        f"references no row in {ref.target_table!r} ({tgt_col_desc}) "
                        "of this release"
                    )
                    raise ReleaseError(msg)


def verify_release_dir_files(target_dir: Path, expected_files: Collection[str]) -> None:
    """Raise :class:`ReleaseError` if ``target_dir`` contains undeclared or missing entries."""
    expected = set(expected_files)
    actual: set[str] = set()
    for entry in sorted(target_dir.iterdir()):
        actual.add(f"{entry.name}/" if entry.is_dir() else entry.name)

    undeclared = sorted(actual - expected)
    if undeclared:
        msg = f"Release folder {target_dir} contains undeclared file(s): {', '.join(undeclared)}"
        raise ReleaseError(msg)

    missing = sorted(expected - actual)
    if missing:
        msg = f"Release folder {target_dir} is missing declared file(s): {', '.join(missing)}"
        raise ReleaseError(msg)


def declared_release_data_files(exports: Sequence[ReleaseTableExport]) -> tuple[str, ...]:
    """Return all declared table filenames (CSV and optional Parquet) in table order."""
    files: list[str] = []
    for export in exports:
        files.extend(export.declared_files)
    return tuple(files)


def _license_names_file(license_text: str, filename: str) -> bool:
    pattern = rf"(?<![\w./\\-]){re.escape(filename)}(?!(?:[\w/\\-]|\.(?:[\w-])))"
    return re.search(pattern, license_text) is not None


def _verify_license_lists_table_files(
    license_text: str,
    exports: Sequence[ReleaseTableExport],
) -> None:
    missing = [
        filename
        for filename in declared_release_data_files(exports)
        if not _license_names_file(license_text, filename)
    ]
    if missing:
        msg = f"LICENSE.txt does not list declared release file(s): {', '.join(missing)}"
        raise ReleaseError(msg)


def _write_validated_release_dir(
    target_dir: Path,
    *,
    dataset_id: str,
    exports: Sequence[ReleaseTableExport],
    table_specs: Mapping[str, TableSpec],
    ordered_by_table: Mapping[str, Sequence[tuple[Any, ...]]],
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    license_text: str,
    manifest_extra: Mapping[str, Any],
) -> None:
    """Write already validated and ordered release rows and metadata to ``target_dir``."""
    _verify_license_lists_table_files(license_text, exports)

    released_utc = ensure_utc(released_at)
    csv_resources: list[tuple[str, str, TableSpec, int, str]] = []
    manifest_filenames: list[str] = ["LICENSE.txt", "datapackage.json"]

    for export in exports:
        table_spec = table_specs[export.name]
        ordered_rows = ordered_by_table[export.name]
        csv_path = target_dir / export.file
        write_csv(csv_path, export.columns, ordered_rows, spec=table_spec)
        csv_bytes, csv_digest = file_digest_and_size(csv_path)
        csv_resources.append((export.name, export.file, table_spec, csv_bytes, csv_digest))
        manifest_filenames.append(export.file)

        pq_name = export.parquet_file
        if pq_name is not None:
            write_parquet(target_dir / pq_name, table_spec, export.columns, ordered_rows)
            manifest_filenames.append(pq_name)

    (target_dir / "LICENSE.txt").write_text(license_text, encoding="utf-8", newline="\n")

    licence_title, licence_url = license_title_and_url(licence)
    datapackage = build_datapackage(
        dataset_name=dataset_id,
        version=label,
        released_at=released_utc,
        licence_id=licence,
        licence_title=licence_title,
        licence_url=licence_url,
        resources=csv_resources,
    )
    write_datapackage(target_dir / "datapackage.json", datapackage)

    verify_release_dir_files(target_dir, manifest_filenames)
    file_entries = build_manifest_files(target_dir, manifest_filenames)
    write_manifest(
        target_dir / "manifest.json",
        dataset_id=dataset_id,
        label=label,
        released_at=released_utc,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        files=file_entries,
        extra=manifest_extra,
    )
    verify_release_dir_files(target_dir, (*manifest_filenames, "manifest.json"))


def populate_dataset_release_dir(
    target_dir: Path,
    *,
    dataset_id: str,
    exports: Sequence[ReleaseTableExport],
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    rows_by_table: Mapping[str, Sequence[Sequence[Any]]],
    license_text: str,
    manifest_extra: Mapping[str, Any],
    spec_tables_dir: Path | None = None,
) -> None:
    """Write all declared table files, ``datapackage.json``, ``LICENSE.txt`` and ``manifest.json``."""
    table_specs = _validate_table_exports(exports, spec_tables_dir)
    _verify_license_lists_table_files(license_text, exports)
    declared_names = {export.name for export in exports}
    given_names = set(rows_by_table.keys())
    if given_names != declared_names:
        missing_tables = sorted(declared_names - given_names)
        extra_tables = sorted(given_names - declared_names)
        msg = (
            f"Dataset {dataset_id!r} release rows do not match declared tables "
            f"(missing={missing_tables}, extra={extra_tables})"
        )
        raise ReleaseError(msg)

    ordered_by_table: dict[str, list[tuple[Any, ...]]] = {
        export.name: _validate_and_order_table_rows(export, rows_by_table[export.name])
        for export in exports
    }
    _validate_release_references(exports, table_specs, ordered_by_table)

    _write_validated_release_dir(
        target_dir,
        dataset_id=dataset_id,
        exports=exports,
        table_specs=table_specs,
        ordered_by_table=ordered_by_table,
        label=label,
        released_at=released_at,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        license_text=license_text,
        manifest_extra=manifest_extra,
    )


def stage_dataset_release_files(
    out_dir: Path,
    *,
    dataset_id: str,
    exports: Sequence[ReleaseTableExport],
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    rows_by_table: Mapping[str, Sequence[Sequence[Any]]],
    license_text: str,
    manifest_extra: Mapping[str, Any],
    spec_tables_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Create and populate a temporary staging folder for a dataset release."""
    return stage_release_dir(
        out_dir,
        dataset_id,
        label,
        lambda staging_dir: populate_dataset_release_dir(
            staging_dir,
            dataset_id=dataset_id,
            exports=exports,
            label=label,
            released_at=released_at,
            licence=licence,
            ars=ars,
            area_name=area_name,
            note=note,
            rows_by_table=rows_by_table,
            license_text=license_text,
            manifest_extra=manifest_extra,
            spec_tables_dir=spec_tables_dir,
        ),
    )


def write_dataset_release_files(
    out_dir: Path,
    *,
    dataset_id: str,
    exports: Sequence[ReleaseTableExport],
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    rows_by_table: Mapping[str, Sequence[Sequence[Any]]],
    license_text: str,
    manifest_extra: Mapping[str, Any],
    spec_tables_dir: Path | None = None,
) -> Path:
    """Atomically write a dataset's release folder under ``<out_dir>/<dataset>/<label>/``."""
    staging_dir, release_dir = stage_dataset_release_files(
        out_dir,
        dataset_id=dataset_id,
        exports=exports,
        label=label,
        released_at=released_at,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        rows_by_table=rows_by_table,
        license_text=license_text,
        manifest_extra=manifest_extra,
        spec_tables_dir=spec_tables_dir,
    )
    try:
        staging_dir.rename(release_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    return release_dir


def release_dataset[TPreState, TContext, TResult](
    connection: psycopg.Connection[Any],
    instance: InstanceConfig,
    spec: DatasetReleaseSpec[TPreState, TContext, TResult],
    *,
    released_by: str,
    out_dir: Path | None = None,
    note: str | None = None,
    released_at: datetime | None = None,
    spec_tables_dir: Path | None = None,
) -> TResult:
    """Run one transactional multi-table dataset release under ``malenter_release``."""
    actor = validate_released_by(released_by)
    require_idle_connection(connection)
    exports = tuple(table.export for table in spec.tables)
    table_specs = _validate_table_exports(exports, spec_tables_dir)
    pre_state: TPreState | None = (
        spec.before_transaction(instance) if spec.before_transaction is not None else None
    )

    local_timestamp = datetime.now().astimezone() if released_at is None else released_at
    label_date = local_timestamp.date().isoformat()
    timestamp = ensure_utc(local_timestamp)

    staging_dir: Path | None = None
    target_dir: Path | None = None
    row_counts: dict[str, int] = {}
    try:
        with connection.transaction(), connection.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_release")
            licence = fetch_dataset_licence(
                cur,
                spec.dataset_id,
                instance.root,
                register_command="python -m malenter.register",
            )
            area_name = fetch_area_name(cur, instance.area.ars, instance.area.name)

            loaded_by_table: dict[str, list[Sequence[Any]]] = {}
            for table in spec.tables:
                params = (
                    table.select_loaded_params(instance, pre_state)
                    if table.select_loaded_params is not None
                    else (instance.area.ars,)
                )
                loaded_rows = cur.execute(table.select_loaded_sql, params).fetchall()
                if not loaded_rows and not table.export.allow_empty:
                    msg = (
                        table.empty_rows_message(instance.area.ars, area_name)
                        if table.empty_rows_message is not None
                        else (
                            f"Table {table.export.name!r} of dataset {spec.dataset_id!r} "
                            f"has no loaded rows for area {instance.area.ars} ({area_name}) "
                            "and does not allow an empty table."
                        )
                    )
                    raise ReleaseError(msg)
                loaded_by_table[table.export.name] = loaded_rows

            prepared = spec.prepare(loaded_by_table, pre_state)

            label = next_release_label(cur, spec.dataset_id, label_date)
            release_id = insert_release_rows(
                cur,
                dataset_id=spec.dataset_id,
                label=label,
                released_at=timestamp,
                released_by=actor,
                licence=licence,
                ars=instance.area.ars,
                area_name=area_name,
                note=note,
            )
            insert_release_sources(cur, release_id, prepared.source_rows)

            for table in spec.tables:
                rows_to_insert = [
                    table.to_published_row(release_id, row)
                    for row in loaded_by_table[table.export.name]
                ]
                if rows_to_insert:
                    cur.executemany(table.insert_published_sql, rows_to_insert)

            if spec.after_insert is not None:
                spec.after_insert(cur, release_id, loaded_by_table, pre_state)

            published_by_table: dict[str, list[tuple[Any, ...]]] = {}
            for table in spec.tables:
                raw_published = cur.execute(table.select_published_sql, (release_id,)).fetchall()
                ordered = _validate_and_order_table_rows(table.export, raw_published)
                published_by_table[table.export.name] = ordered
                row_counts[table.export.name] = len(ordered)

            _validate_release_references(exports, table_specs, published_by_table)

            if out_dir is not None:
                data_files = declared_release_data_files(exports)
                license_text = spec.render_license(
                    label=label,
                    licence=licence,
                    area_name=area_name,
                    ars=instance.area.ars,
                    context=prepared.context,
                    project_name=instance.project_name,
                    files=data_files,
                )

                def _populate_staging(sdir: Path) -> None:
                    _write_validated_release_dir(
                        sdir,
                        dataset_id=spec.dataset_id,
                        exports=exports,
                        table_specs=table_specs,
                        ordered_by_table=published_by_table,
                        label=label,
                        released_at=timestamp,
                        licence=licence,
                        ars=instance.area.ars,
                        area_name=area_name,
                        note=note,
                        license_text=license_text,
                        manifest_extra=prepared.manifest_extra,
                    )
                    if spec.after_stage is not None:
                        spec.after_stage(sdir, pre_state)

                staging_dir, target_dir = stage_release_dir(
                    out_dir,
                    spec.dataset_id,
                    label,
                    _populate_staging,
                )
    except BaseException:
        if staging_dir is not None:
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    written_dir: Path | None = None
    if staging_dir is not None and target_dir is not None:
        written_dir = commit_staged_dir(
            staging_dir,
            target_dir,
            label=label,
            release_id=release_id,
        )

    return spec.build_result(
        release_id=release_id,
        label=label,
        released_at=timestamp,
        released_by=actor,
        licence=licence,
        ars=instance.area.ars,
        area_name=area_name,
        row_counts=row_counts,
        note=note,
        out_dir=written_dir,
        context=prepared.context,
    )


def format_dataset_release_summary(
    *,
    label: str,
    release_id: int,
    rows: int,
    span_start: str,
    span_end: str,
    source_count: int,
    area_name: str,
    ars: str,
    out_dir: Path | None,
) -> str:
    """Format a human-readable operator summary of one dataset release run."""
    dest = f" -> {out_dir}" if out_dir is not None else ""
    return (
        f"release {label} (id {release_id}): "
        f"{rows} row(s) ({span_start} to {span_end}, "
        f"{source_count} source(s)) for {area_name} ({ars}){dest}"
    )
