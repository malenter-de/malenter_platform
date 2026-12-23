"""Shared database release primitives, licence rendering, manifest and staging helpers.

Used by dataset application packages so release
labelling, ``core.release`` / ``published.release`` rows, ``LICENSE.txt``,
``manifest.json`` and atomic release folder staging are implemented once.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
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
) -> str:
    """Render ``LICENSE.txt`` with standard header, licence metadata and two-part attribution.

    Args:
        dataset_id: Dataset identifier (for example ``"example"``).
        label: Release label (for example ``"2026-12-17.1"``).
        licence: SPDX licence identifier.
        source_credit: Body of attribution item ``1.`` (multi-line text indented by 3 spaces).
        processor_credit: Body of attribution item ``2.`` (multi-line text indented by 3 spaces).
        suggested_attribution: Suggested citation text (rendered inside double quotes).

    Returns:
        UTF-8 LF-terminated ``LICENSE.txt`` content.
    """
    licence_line, licence_url = license_title_and_url(licence)
    url_line = f"URL: {licence_url}\n" if licence_url is not None else ""
    return (
        f"Dataset: {dataset_id} (release {label})\n"
        f"Licence: {licence_line}\n"
        f"SPDX: {licence}\n"
        f"{url_line}\n"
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
    """Copy the distinct ``core.source`` rows of ``document_ids`` into ``published.source``."""
    unique_ids = sorted({int(doc_id) for doc_id in document_ids})
    if not unique_ids:
        return
    cur.execute(
        """
        INSERT INTO published.source
            (release_id, source_id, title, publisher, address, licence)
        SELECT DISTINCT
            %s,
            s.id,
            s.title,
            s.publisher,
            s.address,
            s.licence
        FROM core.document d
        JOIN core.source s ON s.id = d.source_id
        WHERE d.id = ANY(%s)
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
    except Exception:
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
) -> SourceRow:
    """Validate a ``core.source`` row for publication and return a clean :class:`SourceRow`."""
    clean_licence = "" if licence is None else licence.strip()
    if not clean_licence:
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
class TableExportSpec:
    """Declarative file-export contract for a single-table dataset release folder."""

    dataset_id: str
    table_spec_file: str
    resource_name: str
    columns: tuple[str, ...]
    normalize_row: Callable[[Sequence[Any]], tuple[Any, ...]]
    sort_key: Callable[[tuple[Any, ...]], Any]


@dataclass(frozen=True)
class PreparedTableRelease[TContext]:
    """Validated source metadata and dataset-specific context produced before DB insert."""

    source_rows: Sequence[SourceRow]
    manifest_extra: Mapping[str, Any]
    context: TContext


@dataclass(frozen=True)
class TableReleaseSpec[TPreState, TContext, TResult]:
    """Declarative description of a single-table dataset release run."""

    export: TableExportSpec
    select_loaded_sql: LiteralString
    insert_published_sql: LiteralString
    select_published_sql: LiteralString
    empty_rows_message: Callable[[str, str], str]
    prepare: Callable[[Sequence[Sequence[Any]], TPreState | None], PreparedTableRelease[TContext]]
    to_published_row: Callable[[int, Sequence[Any]], tuple[Any, ...]]
    render_license: Callable[..., str]
    build_result: Callable[..., TResult]
    before_transaction: Callable[[InstanceConfig], TPreState] | None = None
    after_insert: (
        Callable[[psycopg.Cursor[Any], int, Sequence[Sequence[Any]], TPreState | None], None] | None
    ) = None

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

        Copies the instance area's rows into ``published.*``, records
        ``core.release``, ``published.release`` and ``published.source`` rows,
        and (when ``out_dir`` is given) atomically stages and renames the
        release folder ``<out_dir>/<dataset>/<label>/`` without touching
        earlier releases.
        """
        return release_table(
            connection,
            instance,
            self,
            released_by=released_by,
            out_dir=out_dir,
            note=note,
            released_at=released_at,
            spec_tables_dir=spec_tables_dir,
        )


def populate_table_release_dir(
    target_dir: Path,
    *,
    export_spec: TableExportSpec,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    rows: Sequence[Sequence[Any]],
    license_text: str,
    manifest_extra: Mapping[str, Any],
    spec_tables_dir: Path | None = None,
) -> None:
    """Write CSV, Parquet, ``datapackage.json``, ``LICENSE.txt`` and ``manifest.json`` into ``target_dir``."""
    table_spec = load_published_table_spec(
        export_spec.table_spec_file,
        export_spec.columns,
        spec_tables_dir,
    )
    released_utc = ensure_utc(released_at)
    normalized_rows = [export_spec.normalize_row(row) for row in rows]
    ordered_rows = sorted(normalized_rows, key=export_spec.sort_key)

    csv_filename = f"{export_spec.resource_name}.csv"
    parquet_filename = f"{export_spec.resource_name}.parquet"

    write_csv(target_dir / csv_filename, export_spec.columns, ordered_rows)
    write_parquet(
        target_dir / parquet_filename,
        table_spec,
        export_spec.columns,
        ordered_rows,
    )
    (target_dir / "LICENSE.txt").write_text(license_text, encoding="utf-8", newline="\n")

    csv_bytes, csv_digest = file_digest_and_size(target_dir / csv_filename)
    licence_title, licence_url = license_title_and_url(licence)
    datapackage = build_datapackage(
        dataset_name=export_spec.dataset_id,
        version=label,
        released_at=released_utc,
        licence_id=licence,
        licence_title=licence_title,
        licence_url=licence_url,
        resources=[(export_spec.resource_name, csv_filename, table_spec, csv_bytes, csv_digest)],
    )
    write_datapackage(target_dir / "datapackage.json", datapackage)

    file_entries = build_manifest_files(
        target_dir,
        ("LICENSE.txt", "datapackage.json", csv_filename, parquet_filename),
    )
    write_manifest(
        target_dir / "manifest.json",
        dataset_id=export_spec.dataset_id,
        label=label,
        released_at=released_utc,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        files=file_entries,
        extra=manifest_extra,
    )


def stage_table_release_files(
    out_dir: Path,
    *,
    export_spec: TableExportSpec,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    rows: Sequence[Sequence[Any]],
    license_text: str,
    manifest_extra: Mapping[str, Any],
    spec_tables_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Create and populate a temporary staging folder for a single-table dataset release."""
    return stage_release_dir(
        out_dir,
        export_spec.dataset_id,
        label,
        lambda staging_dir: populate_table_release_dir(
            staging_dir,
            export_spec=export_spec,
            label=label,
            released_at=released_at,
            licence=licence,
            ars=ars,
            area_name=area_name,
            note=note,
            rows=rows,
            license_text=license_text,
            manifest_extra=manifest_extra,
            spec_tables_dir=spec_tables_dir,
        ),
    )


def write_table_release_files(
    out_dir: Path,
    *,
    export_spec: TableExportSpec,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    rows: Sequence[Sequence[Any]],
    license_text: str,
    manifest_extra: Mapping[str, Any],
    spec_tables_dir: Path | None = None,
) -> Path:
    """Atomically write a single-table dataset's release folder under ``<out_dir>/<dataset>/<label>/``."""
    staging_dir, release_dir = stage_table_release_files(
        out_dir,
        export_spec=export_spec,
        label=label,
        released_at=released_at,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        rows=rows,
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


def release_table[TPreState, TContext, TResult](
    connection: psycopg.Connection[Any],
    instance: InstanceConfig,
    spec: TableReleaseSpec[TPreState, TContext, TResult],
    *,
    released_by: str,
    out_dir: Path | None = None,
    note: str | None = None,
    released_at: datetime | None = None,
    spec_tables_dir: Path | None = None,
) -> TResult:
    """Run one transactional single-table dataset release under ``malenter_release``."""
    actor = validate_released_by(released_by)
    require_idle_connection(connection)
    pre_state: TPreState | None = (
        spec.before_transaction(instance) if spec.before_transaction is not None else None
    )

    local_timestamp = datetime.now().astimezone() if released_at is None else released_at
    label_date = local_timestamp.date().isoformat()
    timestamp = ensure_utc(local_timestamp)

    dataset_id = spec.export.dataset_id
    staging_dir: Path | None = None
    target_dir: Path | None = None
    try:
        with connection.transaction(), connection.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_release")
            licence = fetch_dataset_licence(
                cur,
                dataset_id,
                instance.root,
                register_command="python -m malenter.register",
            )
            area_name = fetch_area_name(cur, instance.area.ars, instance.area.name)

            loaded_rows = cur.execute(
                spec.select_loaded_sql,
                (instance.area.ars,),
            ).fetchall()

            if not loaded_rows:
                raise ReleaseError(spec.empty_rows_message(instance.area.ars, area_name))

            prepared = spec.prepare(loaded_rows, pre_state)

            label = next_release_label(cur, dataset_id, label_date)
            release_id = insert_release_rows(
                cur,
                dataset_id=dataset_id,
                label=label,
                released_at=timestamp,
                released_by=actor,
                licence=licence,
                ars=instance.area.ars,
                area_name=area_name,
                note=note,
            )
            insert_release_sources(cur, release_id, prepared.source_rows)

            rows_to_insert = [spec.to_published_row(release_id, row) for row in loaded_rows]
            cur.executemany(spec.insert_published_sql, rows_to_insert)

            if spec.after_insert is not None:
                spec.after_insert(cur, release_id, loaded_rows, pre_state)

            if out_dir is not None:
                published_rows = cur.execute(
                    spec.select_published_sql,
                    (release_id,),
                ).fetchall()
                export_rows = [spec.export.normalize_row(row) for row in published_rows]
                license_text = spec.render_license(
                    label=label,
                    licence=licence,
                    area_name=area_name,
                    ars=instance.area.ars,
                    context=prepared.context,
                    project_name=instance.project_name,
                )
                staging_dir, target_dir = stage_table_release_files(
                    out_dir,
                    export_spec=spec.export,
                    label=label,
                    released_at=timestamp,
                    licence=licence,
                    ars=instance.area.ars,
                    area_name=area_name,
                    note=note,
                    rows=export_rows,
                    license_text=license_text,
                    manifest_extra=prepared.manifest_extra,
                    spec_tables_dir=spec_tables_dir,
                )
    except Exception:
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
        rows=len(loaded_rows),
        note=note,
        out_dir=written_dir,
        context=prepared.context,
    )


def format_table_release_summary(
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
    """Format a human-readable operator summary of one single-table dataset release run."""
    dest = f" -> {out_dir}" if out_dir is not None else ""
    return (
        f"release {label} (id {release_id}): "
        f"{rows} row(s) ({span_start} to {span_end}, "
        f"{source_count} source(s)) for {area_name} ({ars}){dest}"
    )
