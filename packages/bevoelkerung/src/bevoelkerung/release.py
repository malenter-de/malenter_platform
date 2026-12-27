"""Release loaded population figures into ``published.bevoelkerung_population`` and write dataset files.

Delegates transactional staging, ``core.release`` / ``published.release`` /
``published.source`` orchestration and file writing to :mod:`malenter.release`.
Knows no municipality.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from malenter.freeze import is_valid_uri
from malenter.release import (
    DEFAULT_PROJECT_NAME,
    DatasetReleaseSpec,
    PreparedDatasetRelease,
    ReleaseError,
    ReleaseTableExport,
    ReleaseTableSpec,
    SourceRow,
    format_dataset_release_summary,
    validate_source_row,
    write_dataset_release_files,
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

_SELECT_LOADED_SQL = """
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
    LEFT JOIN core.dataset_document_source ds
           ON ds.document_id = d.id AND ds.dataset_id = 'bevoelkerung'
    JOIN core.source s ON s.id = COALESCE(ds.source_id, d.source_id)
    WHERE a.ars = %s
    ORDER BY p.reference_date ASC
"""

_INSERT_PUBLISHED_SQL = """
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
"""

_SELECT_PUBLISHED_SQL = """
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
"""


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


@dataclass(frozen=True)
class _PopulationReleaseContext:
    primary_source: SourceInfo
    sources: tuple[SourceInfo, ...]
    first_date: date
    last_date: date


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
            "   Each row in population.csv and population.parquet names the publisher's official"
            " URL and the SHA-256\n"
            "   of the file that was read; original files are not redistributed in this release."
        )
        suggested_sources = f"{only.publisher} — {only.title} ({only.licence})"
    else:
        lines = ["Sources of the figures:"]
        for src in ordered_sources:
            lines.append(f"   - {src.publisher}, {src.title} ({src.address}, {src.licence}).")
        lines.append(
            "   Each row in population.csv and population.parquet names its source_id,"
            " the publisher's official URL and"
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


def _ordered_manifest_sources(
    source: SourceInfo,
    sources: Sequence[SourceInfo],
) -> tuple[SourceInfo, ...]:
    if sources:
        return tuple(sorted(sources, key=lambda src: (src.id or "", src.title)))
    return (source,) if source.id else ()


def _manifest_extra(source: SourceInfo, sources: Sequence[SourceInfo]) -> dict[str, Any]:
    ordered = _ordered_manifest_sources(source, sources)
    extra: dict[str, Any] = {"source": source.to_dict()}
    if ordered and all(src.id for src in ordered):
        extra["sources"] = [src.to_entry_dict() for src in ordered]
    return extra


_EXPORT_SPEC = ReleaseTableExport(
    name="population",
    table_spec_file=PUBLISHED_TABLE_SPEC,
    file="population.csv",
    columns=POPULATION_COLUMNS,
    key=("ars", "reference_date"),
    normalize_row=_normalize_export_row,
    sort_key=lambda row: (str(row[0]), row[2]) if len(row) >= 3 else ("", date.min),
    parquet=True,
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
    ordered_sources = _ordered_manifest_sources(source, sources)
    license_text = render_license_text(
        label=label,
        licence=licence,
        area_name=area_name,
        ars=ars,
        source=source,
        sources=ordered_sources,
        project_name=project_name,
    )
    return write_dataset_release_files(
        out_dir,
        dataset_id=DATASET_ID,
        exports=(_EXPORT_SPEC,),
        label=label,
        released_at=released_at,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        rows_by_table={"population": population_rows},
        license_text=license_text,
        manifest_extra=_manifest_extra(source, sources),
        spec_tables_dir=spec_tables_dir,
    )


def _resolve_sources(
    loaded_rows: Sequence[Sequence[Any]],
) -> tuple[SourceInfo, tuple[SourceInfo, ...]]:
    sources_by_id: dict[str, SourceInfo] = {}
    latest_date: date | None = None
    latest_source_id: str | None = None

    for row in loaded_rows:
        source_id = str(row[9]).strip()
        if source_id not in sources_by_id:
            validated = validate_source_row(
                source_id=source_id,
                title=str(row[10]),
                publisher=str(row[11]),
                address=str(row[12]),
                licence=None if row[13] is None else str(row[13]),
            )
            assert validated.licence is not None
            sources_by_id[source_id] = SourceInfo(
                id=validated.source_id,
                title=validated.title,
                publisher=validated.publisher,
                address=validated.address,
                licence=validated.licence,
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
    return sources_by_id[latest_source_id], ordered_sources


def _prepare_population_release(
    loaded_by_table: Mapping[str, Sequence[Sequence[Any]]],
    _pre_state: None,
) -> PreparedDatasetRelease[_PopulationReleaseContext]:
    loaded_rows = loaded_by_table["population"]
    primary_source, sources = _resolve_sources(loaded_rows)
    dates = [row[2] for row in loaded_rows]
    source_rows = tuple(
        SourceRow(
            source_id=src.id or "",
            title=src.title,
            publisher=src.publisher,
            address=src.address,
            licence=src.licence,
        )
        for src in sources
    )
    return PreparedDatasetRelease(
        source_rows=source_rows,
        manifest_extra=_manifest_extra(primary_source, sources),
        context=_PopulationReleaseContext(
            primary_source=primary_source,
            sources=sources,
            first_date=min(dates),
            last_date=max(dates),
        ),
    )


def _to_published_row(release_id: int, row: Sequence[Any]) -> tuple[Any, ...]:
    return (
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


_RELEASE_SPEC: DatasetReleaseSpec[None, _PopulationReleaseContext, PopulationReleaseResult] = (
    DatasetReleaseSpec(
        dataset_id=DATASET_ID,
        tables=(
            ReleaseTableSpec(
                export=_EXPORT_SPEC,
                select_loaded_sql=_SELECT_LOADED_SQL,
                insert_published_sql=_INSERT_PUBLISHED_SQL,
                select_published_sql=_SELECT_PUBLISHED_SQL,
                to_published_row=_to_published_row,
                empty_rows_message=lambda ars, area_name: (
                    f"No population rows are loaded for area {ars} ({area_name}); "
                    "load population files before releasing."
                ),
            ),
        ),
        prepare=_prepare_population_release,
        render_license=lambda *, label, licence, area_name, ars, context, project_name, **_extra: (
            render_license_text(
                label=label,
                licence=licence,
                area_name=area_name,
                ars=ars,
                source=context.primary_source,
                sources=context.sources,
                project_name=project_name,
            )
        ),
        build_result=lambda *, release_id, label, released_at, released_by, licence, ars, area_name, row_counts, note, out_dir, context: (
            PopulationReleaseResult(
                release_id=release_id,
                label=label,
                released_at=released_at,
                released_by=released_by,
                licence=licence,
                ars=ars,
                area_name=area_name,
                source=context.primary_source,
                rows=row_counts["population"],
                first_date=context.first_date,
                last_date=context.last_date,
                note=note,
                out_dir=out_dir,
                sources=context.sources,
            )
        ),
    )
)


release = _RELEASE_SPEC.release


def format_release_summary(result: PopulationReleaseResult) -> str:
    """Format a human-readable operator summary of one population release run."""
    return format_dataset_release_summary(
        label=result.label,
        release_id=result.release_id,
        rows=result.rows,
        span_start=result.first_date.isoformat(),
        span_end=result.last_date.isoformat(),
        source_count=len(result.sources) if result.sources else 1,
        area_name=result.area_name,
        ars=result.ars,
        out_dir=result.out_dir,
    )
