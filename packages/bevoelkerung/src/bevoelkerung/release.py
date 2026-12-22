"""Release loaded population figures into ``published.bevoelkerung_population`` and write dataset files.

Runs inside a single database transaction using only the privileges of
``malenter_release``, copies the instance's area's rows from
``bevoelkerung.population`` into ``published.bevoelkerung_population`` under a
new release of the dataset ``bevoelkerung``, records every source used in
``published.source``, and atomically writes the release folder
``<out>/bevoelkerung/<label>/``. Knows no municipality.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import psycopg

from bevoelkerung.instance import InstanceConfig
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
from malenter.freeze import is_valid_uri
from malenter.release import (
    DEFAULT_PROJECT_NAME,
    ReleaseError,
    SourceRow,
    build_manifest_files,
    commit_staged_dir,
    ensure_utc,
    fetch_area_name,
    fetch_dataset_licence,
    insert_release_rows,
    insert_release_sources,
    license_title_and_url,
    next_release_label,
    require_idle_connection,
    stage_release_dir,
    validate_released_by,
    write_manifest,
)
from malenter.release import (
    render_license_text as _render_shared_license_text,
)

DATASET_ID = "bevoelkerung"
PUBLISHED_TABLE_SPEC = "published.bevoelkerung_population.yaml"

POPULATION_COLUMNS: tuple[str, ...] = (
    "ars",
    "area_name",
    "reference_date",
    "residents",
    "male",
    "female",
    "basis",
    "official_url",
    "sha256",
    "source_id",
)


@dataclass(frozen=True)
class SourceInfo:
    """Published source attribution metadata for a population release."""

    title: str
    publisher: str
    address: str
    licence: str
    id: str | None = None

    def to_dict(self) -> dict[str, str]:
        """Serialise singular source metadata for ``manifest.json`` and API answers."""
        return {
            "title": self.title,
            "publisher": self.publisher,
            "address": self.address,
            "licence": self.licence,
        }

    def to_entry_dict(self) -> dict[str, str]:
        """Serialise identified source metadata for ``sources`` lists."""
        if not self.id:
            msg = f"SourceInfo {self.title!r} has no id; cannot serialise as SourceEntry"
            raise ValueError(msg)
        return {
            "id": self.id,
            "title": self.title,
            "publisher": self.publisher,
            "address": self.address,
            "licence": self.licence,
        }


@dataclass(frozen=True)
class PopulationReleaseResult:
    """Summary of one population :func:`release` run."""

    release_id: int
    label: str
    released_at: datetime
    released_by: str
    licence: str
    ars: str
    area_name: str
    source: SourceInfo
    rows: int
    first_date: date
    last_date: date
    note: str | None
    out_dir: Path | None
    sources: tuple[SourceInfo, ...] = ()


def render_license_text(
    *,
    label: str,
    licence: str,
    area_name: str,
    ars: str,
    source: SourceInfo,
    sources: Sequence[SourceInfo] = (),
    project_name: str | None = None,
) -> str:
    """Render ``LICENSE.txt`` naming every publisher and source credited in the release."""
    project_label = project_name or DEFAULT_PROJECT_NAME
    ordered_sources = (
        tuple(sorted(sources, key=lambda src: (src.id or "", src.title))) if sources else (source,)
    )
    if len(ordered_sources) == 1:
        only = ordered_sources[0]
        source_credit = (
            f"Source of the figures: {only.publisher}, {only.title} "
            f"({only.address}, {only.licence}).\n"
            "   Each row in population.csv names the publisher's official URL and the SHA-256\n"
            "   of the file that was read; original files are not redistributed in this release."
        )
        suggested_sources = f"{only.publisher} — {only.title} ({only.licence})"
    else:
        lines = ["Sources of the figures:"]
        for src in ordered_sources:
            lines.append(f"   - {src.publisher}, {src.title} ({src.address}, {src.licence}).")
        lines.append(
            "   Each row in population.csv names its source_id, the publisher's official URL and"
        )
        lines.append(
            "   the SHA-256 of the file that was read; original files are not redistributed in"
        )
        lines.append("   this release.")
        source_credit = "\n".join(lines)
        suggested_sources = "; ".join(
            f"{src.publisher} — {src.title} ({src.licence})" for src in ordered_sources
        )

    return _render_shared_license_text(
        dataset_id=DATASET_ID,
        label=label,
        licence=licence,
        source_credit=source_credit,
        processor_credit=(
            f"Structured and released by: {project_label}, which extracted the rows for\n"
            f"   {area_name} (ARS {ars}) from the official statistical files and verified their totals."
        ),
        suggested_attribution=(
            f"Population figures: {suggested_sources};\n"
            f"structured dataset released by {project_label}, release {label}."
        ),
    )


def _load_population_table_spec(spec_tables_dir: Path | None) -> TableSpec:
    try:
        tables_dir = resolve_spec_tables_dir(spec_tables_dir, sentinel=PUBLISHED_TABLE_SPEC)
        spec = load_table_spec(tables_dir / PUBLISHED_TABLE_SPEC)
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise ReleaseError(str(exc)) from exc

    spec_columns = tuple(col.name for col in spec.columns)
    if spec_columns != POPULATION_COLUMNS:
        msg = (
            f"Table declaration {PUBLISHED_TABLE_SPEC} columns {spec_columns} "
            f"do not match export columns {POPULATION_COLUMNS}"
        )
        raise ReleaseError(msg)
    return spec


def _normalize_export_row(row: Sequence[Any]) -> tuple[Any, ...]:
    raw_source_id = row[9] if len(row) > 9 else None
    source_id = None if raw_source_id is None else str(raw_source_id).strip()
    return (
        str(row[0]).strip(),
        str(row[1]),
        row[2],
        int(row[3]),
        None if row[4] is None else int(row[4]),
        None if row[5] is None else int(row[5]),
        None if row[6] is None else str(row[6]),
        str(row[7]),
        str(row[8]).strip(),
        source_id,
    )


def _populate_release_dir(
    target_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    source: SourceInfo,
    sources: Sequence[SourceInfo] = (),
    note: str | None,
    population_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    spec_tables_dir: Path | None = None,
) -> None:
    table_spec = _load_population_table_spec(spec_tables_dir)
    released_utc = ensure_utc(released_at)
    normalized_rows = [_normalize_export_row(row) for row in population_rows]
    ordered_rows = sorted(
        normalized_rows,
        key=lambda row: (str(row[0]), row[2]) if len(row) >= 3 else ("", date.min),
    )

    write_csv(target_dir / "population.csv", POPULATION_COLUMNS, ordered_rows)
    write_parquet(
        target_dir / "population.parquet",
        table_spec,
        POPULATION_COLUMNS,
        ordered_rows,
    )

    ordered_sources = (
        tuple(sorted(sources, key=lambda src: (src.id or "", src.title)))
        if sources
        else ((source,) if source.id else ())
    )

    license_text = render_license_text(
        label=label,
        licence=licence,
        area_name=area_name,
        ars=ars,
        source=source,
        sources=ordered_sources,
        project_name=project_name,
    )
    (target_dir / "LICENSE.txt").write_text(license_text, encoding="utf-8", newline="\n")

    csv_bytes, csv_digest = file_digest_and_size(target_dir / "population.csv")
    licence_title, licence_url = license_title_and_url(licence)
    datapackage = build_datapackage(
        dataset_name=DATASET_ID,
        version=label,
        released_at=released_utc,
        licence_id=licence,
        licence_title=licence_title,
        licence_url=licence_url,
        resources=[("population", "population.csv", table_spec, csv_bytes, csv_digest)],
    )
    write_datapackage(target_dir / "datapackage.json", datapackage)

    file_entries = build_manifest_files(
        target_dir,
        (
            "LICENSE.txt",
            "datapackage.json",
            "population.csv",
            "population.parquet",
        ),
    )
    manifest_extra: dict[str, Any] = {"source": source.to_dict()}
    if ordered_sources and all(src.id for src in ordered_sources):
        manifest_extra["sources"] = [src.to_entry_dict() for src in ordered_sources]
    write_manifest(
        target_dir / "manifest.json",
        dataset_id=DATASET_ID,
        label=label,
        released_at=released_utc,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        files=file_entries,
        extra=manifest_extra,
    )


def _stage_release_files(
    out_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    source: SourceInfo,
    sources: Sequence[SourceInfo] = (),
    note: str | None,
    population_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    spec_tables_dir: Path | None = None,
) -> tuple[Path, Path]:
    return stage_release_dir(
        out_dir,
        DATASET_ID,
        label,
        lambda staging_dir: _populate_release_dir(
            staging_dir,
            label=label,
            released_at=released_at,
            licence=licence,
            ars=ars,
            area_name=area_name,
            source=source,
            sources=sources,
            note=note,
            population_rows=population_rows,
            project_name=project_name,
            spec_tables_dir=spec_tables_dir,
        ),
    )


def write_release_files(
    out_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    source: SourceInfo,
    note: str | None,
    population_rows: Sequence[Sequence[Any]],
    sources: Sequence[SourceInfo] = (),
    project_name: str | None = None,
    spec_tables_dir: Path | None = None,
) -> Path:
    """Write the release dataset files, ``datapackage.json``, ``LICENSE.txt`` and ``manifest.json``.

    Atomically populates a staging folder under ``<out_dir>/bevoelkerung/`` and
    renames it to ``<out_dir>/bevoelkerung/<label>/``, refusing to overwrite an
    existing release folder.
    """
    staging_dir, release_dir = _stage_release_files(
        out_dir,
        label=label,
        released_at=released_at,
        licence=licence,
        ars=ars,
        area_name=area_name,
        source=source,
        sources=sources,
        note=note,
        population_rows=population_rows,
        project_name=project_name,
        spec_tables_dir=spec_tables_dir,
    )
    try:
        staging_dir.rename(release_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    return release_dir


def _resolve_sources(
    loaded_rows: Sequence[Sequence[Any]],
) -> tuple[SourceInfo, tuple[SourceInfo, ...]]:
    sources_by_id: dict[str, SourceInfo] = {}
    latest_date: date | None = None
    latest_source_id: str | None = None

    for row in loaded_rows:
        source_id = str(row[9]).strip()
        if source_id not in sources_by_id:
            source_licence = "" if row[13] is None else str(row[13]).strip()
            if not source_licence:
                msg = (
                    f"Source {source_id!r} has no licence in core.source; "
                    "declare 'licence' on the source before releasing."
                )
                raise ReleaseError(msg)
            title = str(row[10]).strip()
            publisher = str(row[11]).strip()
            address = str(row[12]).strip()
            for field_name, value in (
                ("title", title),
                ("publisher", publisher),
                ("address", address),
            ):
                if not value:
                    msg = f"Source {source_id!r} has an empty {field_name} in core.source"
                    raise ReleaseError(msg)
            if not is_valid_uri(address):
                msg = (
                    f"Source {source_id!r} address {address!r} is not a valid URI "
                    "(required by the read-API contract)."
                )
                raise ReleaseError(msg)
            sources_by_id[source_id] = SourceInfo(
                id=source_id,
                title=title,
                publisher=publisher,
                address=address,
                licence=source_licence,
            )

        official_url = str(row[7])
        if not is_valid_uri(official_url):
            msg = (
                f"Document official_url {official_url!r} for reference_date {row[2]} "
                "is not a valid URI (required by the read-API contract)."
            )
            raise ReleaseError(msg)

        ref_date = row[2]
        if latest_date is None or ref_date >= latest_date:
            latest_date = ref_date
            latest_source_id = source_id

    ordered_sources = tuple(sources_by_id[key] for key in sorted(sources_by_id))
    assert latest_source_id is not None
    primary_source = sources_by_id[latest_source_id]
    return primary_source, ordered_sources


def release(
    connection: psycopg.Connection[Any],
    instance: InstanceConfig,
    *,
    released_by: str,
    out_dir: Path | None = None,
    note: str | None = None,
    released_at: datetime | None = None,
    spec_tables_dir: Path | None = None,
) -> PopulationReleaseResult:
    """Release loaded population rows into ``published.bevoelkerung_population`` and write files.

    Runs inside a single database transaction under ``SET LOCAL ROLE
    malenter_release``. Copies every row of ``bevoelkerung.population`` for
    ``instance.area.ars`` into ``published.bevoelkerung_population`` under a new
    ``core.release`` and ``published.release``, records every source used in
    ``published.source``, and leaves all earlier releases untouched. Raises
    :class:`ReleaseError` if no rows are loaded for the area.

    Args:
        connection: Open idle ``psycopg`` connection allowed to assume ``malenter_release``.
        instance: Validated instance configuration.
        released_by: Name of the person releasing this version (must be non-empty).
        out_dir: Optional output root directory; files land in
            ``<out_dir>/bevoelkerung/<label>/``.
        note: Optional release note recorded in ``core.release`` and ``published.release``.
        released_at: Optional release timestamp; defaults to the current local time.
        spec_tables_dir: Optional explicit path to ``spec/tables``.

    Returns:
        A :class:`PopulationReleaseResult` describing the committed release.

    Raises:
        ReleaseError: If ``bevoelkerung`` is not registered in ``core.dataset``,
            no population rows exist for the instance's area, a source lacks a
            licence or valid URI, or the output directory already exists.
    """
    actor = validate_released_by(released_by)
    require_idle_connection(connection)

    local_timestamp = datetime.now().astimezone() if released_at is None else released_at
    label_date = local_timestamp.date().isoformat()
    timestamp = ensure_utc(local_timestamp)

    staging_dir: Path | None = None
    target_dir: Path | None = None
    try:
        with connection.transaction(), connection.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_release")
            licence = fetch_dataset_licence(
                cur,
                DATASET_ID,
                instance.root,
                register_command="python -m malenter.register",
            )
            area_name = fetch_area_name(cur, instance.area.ars, instance.area.name)

            loaded_rows = cur.execute(
                """
                SELECT
                    a.ars,
                    a.name,
                    p.reference_date,
                    p.residents,
                    p.male,
                    p.female,
                    p.basis,
                    d.official_url,
                    d.sha256,
                    s.id,
                    s.title,
                    s.publisher,
                    s.address,
                    s.licence
                FROM bevoelkerung.population p
                JOIN core.area a ON a.id = p.area_id
                JOIN core.document d ON d.id = p.document_id
                JOIN core.source s ON s.id = d.source_id
                WHERE a.ars = %s
                ORDER BY p.reference_date ASC
                """,
                (instance.area.ars,),
            ).fetchall()

            if not loaded_rows:
                msg = (
                    f"No population rows are loaded for area {instance.area.ars} ({area_name}); "
                    "load population files before releasing."
                )
                raise ReleaseError(msg)

            primary_source, sources = _resolve_sources(loaded_rows)
            dates = [row[2] for row in loaded_rows]
            first_date: date = min(dates)
            last_date: date = max(dates)

            label = next_release_label(cur, DATASET_ID, label_date)
            release_id = insert_release_rows(
                cur,
                dataset_id=DATASET_ID,
                label=label,
                released_at=timestamp,
                released_by=actor,
                licence=licence,
                ars=instance.area.ars,
                area_name=area_name,
                note=note,
            )
            insert_release_sources(
                cur,
                release_id,
                [
                    SourceRow(
                        source_id=src.id or "",
                        title=src.title,
                        publisher=src.publisher,
                        address=src.address,
                        licence=src.licence,
                    )
                    for src in sources
                ],
            )

            rows_to_insert = [
                (
                    release_id,
                    str(row[0]).strip(),
                    str(row[1]),
                    row[2],
                    int(row[3]),
                    None if row[4] is None else int(row[4]),
                    None if row[5] is None else int(row[5]),
                    None if row[6] is None else str(row[6]),
                    str(row[7]),
                    str(row[8]).strip(),
                    str(row[9]).strip(),
                )
                for row in loaded_rows
            ]
            cur.executemany(
                """
                INSERT INTO published.bevoelkerung_population (
                    release_id,
                    ars,
                    area_name,
                    reference_date,
                    residents,
                    male,
                    female,
                    basis,
                    official_url,
                    sha256,
                    source_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                rows_to_insert,
            )

            if out_dir is not None:
                published_rows = cur.execute(
                    """
                    SELECT
                        ars,
                        area_name,
                        reference_date,
                        residents,
                        male,
                        female,
                        basis,
                        official_url,
                        sha256,
                        source_id
                    FROM published.bevoelkerung_population
                    WHERE release_id = %s
                    ORDER BY ars ASC, reference_date ASC
                    """,
                    (release_id,),
                ).fetchall()
                export_rows = [_normalize_export_row(row) for row in published_rows]
                staging_dir, target_dir = _stage_release_files(
                    out_dir,
                    label=label,
                    released_at=timestamp,
                    licence=licence,
                    ars=instance.area.ars,
                    area_name=area_name,
                    source=primary_source,
                    sources=sources,
                    note=note,
                    population_rows=export_rows,
                    project_name=instance.project_name,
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

    return PopulationReleaseResult(
        release_id=release_id,
        label=label,
        released_at=timestamp,
        released_by=actor,
        licence=licence,
        ars=instance.area.ars,
        area_name=area_name,
        source=primary_source,
        rows=len(loaded_rows),
        first_date=first_date,
        last_date=last_date,
        note=note,
        out_dir=written_dir,
        sources=sources,
    )


def format_release_summary(result: PopulationReleaseResult) -> str:
    """Format a human-readable operator summary of one population release run."""
    dest = f" -> {result.out_dir}" if result.out_dir is not None else ""
    source_count = len(result.sources) if result.sources else 1
    return (
        f"release {result.label} (id {result.release_id}): "
        f"{result.rows} row(s) ({result.first_date.isoformat()} to {result.last_date.isoformat()}, "
        f"{source_count} source(s)) for {result.area_name} ({result.ars}){dest}"
    )
