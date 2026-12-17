"""Release loaded population figures into ``published.bevoelkerung_population`` and write dataset files.

Runs inside a single database transaction using only the privileges of
``malenter_release``, copies the instance's area's rows from
``bevoelkerung.population`` into ``published.bevoelkerung_population`` under a
new release of the dataset ``bevoelkerung``, and atomically writes the release
folder ``<out>/bevoelkerung/<label>/``. Knows no municipality.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping, Sequence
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
)


@dataclass(frozen=True)
class SourceInfo:
    """Published source attribution metadata for a population release."""

    title: str
    publisher: str
    address: str
    licence: str

    def to_dict(self) -> dict[str, str]:
        """Serialise source metadata for ``manifest.json`` and API answers."""
        return {
            "title": self.title,
            "publisher": self.publisher,
            "address": self.address,
            "licence": self.licence,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> SourceInfo:
        """Parse and validate a ``Source`` mapping."""
        fields: dict[str, str] = {}
        for key in ("title", "publisher", "address", "licence"):
            value = raw.get(key)
            if not isinstance(value, str) or not value.strip():
                msg = f"source.{key} must be a non-empty string"
                raise ValueError(msg)
            fields[key] = value.strip()
        return cls(
            title=fields["title"],
            publisher=fields["publisher"],
            address=fields["address"],
            licence=fields["licence"],
        )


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


def render_license_text(
    *,
    label: str,
    licence: str,
    area_name: str,
    ars: str,
    source: SourceInfo,
    project_name: str | None = None,
) -> str:
    """Render ``LICENSE.txt`` naming the publisher to be credited under the source's licence."""
    project_label = project_name or DEFAULT_PROJECT_NAME
    return _render_shared_license_text(
        dataset_id=DATASET_ID,
        label=label,
        licence=licence,
        source_credit=(
            f"Source of the figures: {source.publisher}, {source.title} "
            f"({source.address}, {source.licence}).\n"
            "   Each row in population.csv names the publisher's official URL and the SHA-256\n"
            "   of the workbook that was read; original files are not redistributed in this release."
        ),
        processor_credit=(
            f"Structured and released by: {project_label}, which extracted the rows for\n"
            f"   {area_name} (ARS {ars}) from the official workbooks and verified their totals."
        ),
        suggested_attribution=(
            f"Population figures: {source.publisher} — {source.title} ({source.licence});\n"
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


def _populate_release_dir(
    target_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    source: SourceInfo,
    note: str | None,
    population_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    spec_tables_dir: Path | None = None,
) -> None:
    table_spec = _load_population_table_spec(spec_tables_dir)
    released_utc = ensure_utc(released_at)
    ordered_rows = sorted(
        population_rows,
        key=lambda row: (str(row[0]), row[2]) if len(row) >= 3 else ("", date.min),
    )

    write_csv(target_dir / "population.csv", POPULATION_COLUMNS, ordered_rows)
    write_parquet(
        target_dir / "population.parquet",
        table_spec,
        POPULATION_COLUMNS,
        ordered_rows,
    )

    license_text = render_license_text(
        label=label,
        licence=licence,
        area_name=area_name,
        ars=ars,
        source=source,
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
        extra={"source": source.to_dict()},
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


def _normalize_export_row(row: Sequence[Any]) -> tuple[Any, ...]:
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
    )


def _resolve_single_source(loaded_rows: Sequence[Sequence[Any]]) -> tuple[str, SourceInfo]:
    sources_by_id: dict[str, SourceInfo] = {}
    for row in loaded_rows:
        source_id = str(row[9])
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
            sources_by_id[source_id] = SourceInfo(
                title=title,
                publisher=publisher,
                address=address,
                licence=source_licence,
            )
    if len(sources_by_id) > 1:
        ids = ", ".join(sorted(sources_by_id))
        msg = (
            f"Loaded population rows reference multiple sources ({ids}); "
            "a single release expects one source."
        )
        raise ReleaseError(msg)
    source_id, source = next(iter(sources_by_id.items()))
    if not is_valid_uri(source.address):
        msg = (
            f"Source {source_id!r} address {source.address!r} is not a valid URI "
            "(required by the read-API contract)."
        )
        raise ReleaseError(msg)
    for row in loaded_rows:
        official_url = str(row[7])
        if not is_valid_uri(official_url):
            msg = (
                f"Document official_url {official_url!r} for reference_date {row[2]} "
                "is not a valid URI (required by the read-API contract)."
            )
            raise ReleaseError(msg)
    return source_id, source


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
    ``core.release`` and ``published.release``, leaving all earlier releases
    untouched. Raises :class:`ReleaseError` if no rows are loaded for the area.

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
            no population rows exist for the instance's area, multiple sources
            conflict, or the output directory already exists.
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
                    "load population workbooks before releasing."
                )
                raise ReleaseError(msg)

            source_id, source = _resolve_single_source(loaded_rows)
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
                        source_id=source_id,
                        title=source.title,
                        publisher=source.publisher,
                        address=source.address,
                        licence=source.licence,
                    )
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
                    sha256
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                        sha256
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
                    source=source,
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
        source=source,
        rows=len(loaded_rows),
        first_date=first_date,
        last_date=last_date,
        note=note,
        out_dir=written_dir,
    )


def format_release_summary(result: PopulationReleaseResult) -> str:
    """Format a human-readable operator summary of one population release run."""
    dest = f" -> {result.out_dir}" if result.out_dir is not None else ""
    return (
        f"release {result.label} (id {result.release_id}): "
        f"{result.rows} row(s) ({result.first_date.isoformat()} to {result.last_date.isoformat()}) "
        f"for {result.area_name} ({result.ars}){dest}"
    )
