"""Release loaded finance-statistics rows into ``published.finanzstatistik_indicator`` and write files.

Runs inside a single database transaction using only the privileges of
``malenter_release``, copies the instance's area's rows from
``finanzstatistik.indicator`` into ``published.finanzstatistik_indicator`` under
a new release of the dataset ``finanzstatistik``, records one ``published.source``
row per source used, and atomically writes the release folder
``<out>/finanzstatistik/<label>/``. Knows no municipality.
"""

from __future__ import annotations

import shutil
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import psycopg

from finanzstatistik.compare import verify_tax_rate_agreement
from finanzstatistik.indicators import UnknownIndicatorError, require_indicator
from finanzstatistik.instance import (
    InstanceConfig,
    InstanceConfigError,
    SourceConfig,
    load_all_sources,
)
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

DATASET_ID = "finanzstatistik"
PUBLISHED_TABLE_SPEC = "published.finanzstatistik_indicator.yaml"
_VALUE_QUANT = Decimal("0.01")

INDICATOR_COLUMNS: tuple[str, ...] = (
    "ars",
    "area_name",
    "fiscal_year",
    "indicator",
    "value",
    "unit",
    "source_key",
    "source_title",
    "publisher",
    "licence",
    "official_url",
    "sha256",
    "page",
)


@dataclass(frozen=True)
class SourceInfo:
    """Published source attribution metadata for a finance-statistics release."""

    key: str
    title: str
    publisher: str
    address: str
    licence: str

    def to_dict(self) -> dict[str, str]:
        """Serialise source metadata for ``manifest.json`` and API answers."""
        return {
            "key": self.key,
            "title": self.title,
            "publisher": self.publisher,
            "address": self.address,
            "licence": self.licence,
        }


@dataclass(frozen=True)
class FinanceStatsReleaseResult:
    """Summary of one finance-statistics :func:`release` run."""

    release_id: int
    label: str
    released_at: datetime
    released_by: str
    licence: str
    ars: str
    area_name: str
    sources: tuple[SourceInfo, ...]
    rows: int
    first_year: int
    last_year: int
    note: str | None
    out_dir: Path | None


def _normalize_decimal_value(raw: Any) -> Decimal:
    if isinstance(raw, bool) or not isinstance(raw, (Decimal, int)):
        msg = f"Indicator value must be a Decimal or int, got {raw!r}"
        raise ReleaseError(msg)
    dec_val = Decimal(raw) if isinstance(raw, int) else raw
    if not dec_val.is_finite():
        msg = f"Indicator value must be finite, got {raw!r}"
        raise ReleaseError(msg)
    try:
        quantized = dec_val.quantize(_VALUE_QUANT)
    except InvalidOperation as exc:
        msg = f"Indicator value {raw!r} cannot be quantized to numeric(18,2)"
        raise ReleaseError(msg) from exc
    if quantized != dec_val:
        msg = f"Indicator value {raw!r} exceeds two decimal places"
        raise ReleaseError(msg)
    return quantized


def render_license_text(
    *,
    label: str,
    licence: str,
    area_name: str,
    ars: str,
    sources: Sequence[SourceInfo],
    project_name: str | None = None,
) -> str:
    """Render ``LICENSE.txt`` naming every source and crediting each as its licence requires.

    Sources under ``CC0-1.0`` need no attribution and are marked accordingly while
    still being named for provenance.
    """
    ordered_sources = tuple(sorted(sources, key=lambda src: src.key))
    if not ordered_sources:
        msg = "Cannot render LICENSE.txt without at least one source"
        raise ReleaseError(msg)

    project_label = project_name or DEFAULT_PROJECT_NAME
    source_lines: list[str] = ["Sources of the figures:"]
    no_attribution_licences = frozenset({"CC0-1.0", "CC-PDM-1.0"})
    for src in ordered_sources:
        if src.licence == "CC0-1.0":
            note = "public domain dedication, no attribution required; named here for provenance"
        elif src.licence == "CC-PDM-1.0":
            note = "public domain mark, no attribution required; named here for provenance"
        else:
            note = "attribution required"
        source_lines.append(
            f"   - {src.publisher}, {src.title} ({src.address}, {src.licence} — {note})."
        )
    source_lines.append(
        "   Each row in indicators.csv carries its own source's licence, the publisher's official"
    )
    source_lines.append(
        "   URL and the SHA-256 of the file that was read; original files are not redistributed"
    )
    source_lines.append("   in this release.")

    credited_sources = [
        src for src in ordered_sources if src.licence not in no_attribution_licences
    ]
    attribution_sources = credited_sources or list(ordered_sources)
    source_citations = "; ".join(
        f"{src.publisher} — {src.title} ({src.licence})" for src in attribution_sources
    )

    return _render_shared_license_text(
        dataset_id=DATASET_ID,
        label=label,
        licence=licence,
        source_credit="\n".join(source_lines),
        processor_credit=(
            f"Structured and released by: {project_label}, which extracted the rows for\n"
            f"   {area_name} (ARS {ars}) from the official statistical files and verified their sums."
        ),
        suggested_attribution=(
            f"Official finance statistics: {source_citations};\n"
            f"structured dataset released by {project_label}, release {label}."
        ),
    )


def _load_indicator_table_spec(spec_tables_dir: Path | None) -> TableSpec:
    try:
        tables_dir = resolve_spec_tables_dir(spec_tables_dir, sentinel=PUBLISHED_TABLE_SPEC)
        spec = load_table_spec(tables_dir / PUBLISHED_TABLE_SPEC)
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise ReleaseError(str(exc)) from exc

    spec_columns = tuple(col.name for col in spec.columns)
    if spec_columns != INDICATOR_COLUMNS:
        msg = (
            f"Table declaration {PUBLISHED_TABLE_SPEC} columns {spec_columns} "
            f"do not match export columns {INDICATOR_COLUMNS}"
        )
        raise ReleaseError(msg)
    return spec


def _normalize_optional_page(raw: Any) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        msg = f"Indicator page must be a positive integer or None, got {raw!r}"
        raise ReleaseError(msg)
    return raw


def _normalize_export_row(row: Sequence[Any]) -> tuple[Any, ...]:
    raw_page = row[12] if len(row) > 12 else None
    return (
        str(row[0]).strip(),
        str(row[1]),
        int(row[2]),
        str(row[3]),
        _normalize_decimal_value(row[4]),
        str(row[5]),
        str(row[6]),
        str(row[7]),
        str(row[8]),
        str(row[9]),
        str(row[10]),
        str(row[11]).strip(),
        _normalize_optional_page(raw_page),
    )


def _populate_release_dir(
    target_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    sources: Sequence[SourceInfo],
    note: str | None,
    indicator_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    spec_tables_dir: Path | None = None,
) -> None:
    table_spec = _load_indicator_table_spec(spec_tables_dir)
    released_utc = ensure_utc(released_at)
    ordered_sources = tuple(sorted(sources, key=lambda src: src.key))
    normalized_rows = [_normalize_export_row(row) for row in indicator_rows]
    ordered_rows = sorted(
        normalized_rows,
        key=lambda row: (str(row[0]), int(row[2]), str(row[3]), str(row[6])),
    )

    write_csv(target_dir / "indicators.csv", INDICATOR_COLUMNS, ordered_rows)
    write_parquet(
        target_dir / "indicators.parquet",
        table_spec,
        INDICATOR_COLUMNS,
        ordered_rows,
    )

    license_text = render_license_text(
        label=label,
        licence=licence,
        area_name=area_name,
        ars=ars,
        sources=ordered_sources,
        project_name=project_name,
    )
    (target_dir / "LICENSE.txt").write_text(license_text, encoding="utf-8", newline="\n")

    csv_bytes, csv_digest = file_digest_and_size(target_dir / "indicators.csv")
    licence_title, licence_url = license_title_and_url(licence)
    datapackage = build_datapackage(
        dataset_name=DATASET_ID,
        version=label,
        released_at=released_utc,
        licence_id=licence,
        licence_title=licence_title,
        licence_url=licence_url,
        resources=[("indicators", "indicators.csv", table_spec, csv_bytes, csv_digest)],
    )
    write_datapackage(target_dir / "datapackage.json", datapackage)

    file_entries = build_manifest_files(
        target_dir,
        (
            "LICENSE.txt",
            "datapackage.json",
            "indicators.csv",
            "indicators.parquet",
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
        extra={"sources": [src.to_dict() for src in ordered_sources]},
    )


def _stage_release_files(
    out_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    sources: Sequence[SourceInfo],
    note: str | None,
    indicator_rows: Sequence[Sequence[Any]],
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
            sources=sources,
            note=note,
            indicator_rows=indicator_rows,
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
    sources: Sequence[SourceInfo],
    note: str | None,
    indicator_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    spec_tables_dir: Path | None = None,
) -> Path:
    """Write the release dataset files, ``datapackage.json``, ``LICENSE.txt`` and ``manifest.json``.

    Atomically populates a staging folder under ``<out_dir>/finanzstatistik/``
    and renames it to ``<out_dir>/finanzstatistik/<label>/``, refusing to
    overwrite an existing release folder.
    """
    staging_dir, release_dir = _stage_release_files(
        out_dir,
        label=label,
        released_at=released_at,
        licence=licence,
        ars=ars,
        area_name=area_name,
        sources=sources,
        note=note,
        indicator_rows=indicator_rows,
        project_name=project_name,
        spec_tables_dir=spec_tables_dir,
    )
    try:
        staging_dir.rename(release_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    return release_dir


def _validate_and_collect_sources(loaded_rows: Sequence[Sequence[Any]]) -> tuple[SourceInfo, ...]:
    sources_by_key: dict[str, SourceInfo] = {}
    for row in loaded_rows:
        fiscal_year = int(row[2])
        indicator_code = str(row[3])
        unit = str(row[5])
        try:
            catalogue_ind = require_indicator(indicator_code)
        except UnknownIndicatorError as exc:
            raise ReleaseError(str(exc)) from exc
        if catalogue_ind.unit != unit:
            msg = (
                f"Indicator {indicator_code!r} for fiscal year {fiscal_year} has unit {unit!r}, "
                f"expected {catalogue_ind.unit!r}"
            )
            raise ReleaseError(msg)

        source_key = str(row[6]).strip()
        if source_key not in sources_by_key:
            title = str(row[7]).strip()
            publisher = str(row[8]).strip()
            source_licence = "" if row[9] is None else str(row[9]).strip()
            address = str(row[12]).strip()
            if not source_licence:
                msg = (
                    f"Source {source_key!r} has no licence in core.source; "
                    "declare 'licence' on the source before releasing."
                )
                raise ReleaseError(msg)
            for field_name, value in (
                ("title", title),
                ("publisher", publisher),
                ("address", address),
            ):
                if not value:
                    msg = f"Source {source_key!r} has an empty {field_name} in core.source"
                    raise ReleaseError(msg)
            if not is_valid_uri(address):
                msg = (
                    f"Source {source_key!r} address {address!r} is not a valid URI "
                    "(required by the read-API contract)."
                )
                raise ReleaseError(msg)
            sources_by_key[source_key] = SourceInfo(
                key=source_key,
                title=title,
                publisher=publisher,
                address=address,
                licence=source_licence,
            )

        official_url = str(row[10])
        if not is_valid_uri(official_url):
            msg = (
                f"Document official_url {official_url!r} for indicator {indicator_code!r} "
                f"({fiscal_year}) is not a valid URI (required by the read-API contract)."
            )
            raise ReleaseError(msg)

    return tuple(sources_by_key[key] for key in sorted(sources_by_key))


def _collect_release_breaks(
    release_id: int,
    loaded_rows: Sequence[Sequence[Any]],
    source_configs: Mapping[str, SourceConfig],
) -> list[tuple[int, str, str, str, int, str, str, str]]:
    """Collect declared series breaks whose fiscal year falls inside a released series.

    A break at ``fiscal_year`` marks a change between an earlier year and
    ``fiscal_year``, so it applies to a released ``(ars, indicator, source_key)``
    series only when ``first_year < fiscal_year <= last_year``.
    """
    series_years: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for row in loaded_rows:
        ars = str(row[0]).strip()
        fiscal_year = int(row[2])
        indicator = str(row[3])
        source_key = str(row[6]).strip()
        series_years[(ars, indicator, source_key)].append(fiscal_year)

    break_rows: list[tuple[int, str, str, str, int, str, str, str]] = []
    for (ars, indicator, source_key), years in sorted(series_years.items()):
        cfg = source_configs.get(source_key)
        if cfg is None or not cfg.breaks:
            continue
        first_year = min(years)
        last_year = max(years)
        for brk in cfg.breaks:
            if indicator not in brk.indicators:
                continue
            if first_year < brk.fiscal_year <= last_year:
                break_rows.append(
                    (
                        release_id,
                        ars,
                        indicator,
                        source_key,
                        brk.fiscal_year,
                        brk.kind,
                        brk.text_de,
                        brk.text_en,
                    )
                )
    break_rows.sort(key=lambda item: (item[1], item[2], item[3], item[4], item[5]))
    return break_rows


def release(
    connection: psycopg.Connection[Any],
    instance: InstanceConfig,
    *,
    released_by: str,
    out_dir: Path | None = None,
    note: str | None = None,
    released_at: datetime | None = None,
    spec_tables_dir: Path | None = None,
) -> FinanceStatsReleaseResult:
    """Release loaded finance-statistics rows into ``published`` and write dataset files.

    Runs inside a single database transaction under ``SET LOCAL ROLE
    malenter_release``. Copies every row of ``finanzstatistik.indicator`` for
    ``instance.area.ars`` into ``published.finanzstatistik_indicator`` under a
    new ``core.release`` and ``published.release``, records every source used in
    ``published.source``, and leaves all earlier releases untouched. Raises
    :class:`ReleaseError` if no rows are loaded for the area.

    Args:
        connection: Open idle ``psycopg`` connection allowed to assume ``malenter_release``.
        instance: Validated instance configuration.
        released_by: Name of the person releasing this version (must be non-empty).
        out_dir: Optional output root directory; files land in
            ``<out_dir>/finanzstatistik/<label>/``.
        note: Optional release note recorded in ``core.release`` and ``published.release``.
        released_at: Optional release timestamp; defaults to the current local time.
        spec_tables_dir: Optional explicit path to ``spec/tables``.

    Returns:
        A :class:`FinanceStatsReleaseResult` describing the committed release.

    Raises:
        ReleaseError: If ``finanzstatistik`` is not registered in ``core.dataset``,
            no rows exist for the instance's area, a source lacks a licence or
            valid URI, an indicator is unknown, or the output directory exists.
    """
    actor = validate_released_by(released_by)
    require_idle_connection(connection)
    try:
        source_configs = load_all_sources(instance.root)
    except InstanceConfigError as exc:
        raise ReleaseError(str(exc)) from exc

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
                    i.fiscal_year,
                    i.indicator,
                    i.value,
                    i.unit,
                    s.id,
                    s.title,
                    s.publisher,
                    s.licence,
                    d.official_url,
                    d.sha256,
                    s.address,
                    i.page
                FROM finanzstatistik.indicator i
                JOIN core.area a ON a.id = i.area_id
                JOIN core.document d ON d.id = i.document_id
                JOIN core.source s ON s.id = i.source_id
                WHERE a.ars = %s
                ORDER BY a.ars ASC, i.fiscal_year ASC, i.indicator ASC, s.id ASC
                """,
                (instance.area.ars,),
            ).fetchall()

            if not loaded_rows:
                msg = (
                    f"No finance-statistics rows are loaded for area "
                    f"{instance.area.ars} ({area_name}); "
                    "load official finance-statistics files before releasing."
                )
                raise ReleaseError(msg)

            sources = _validate_and_collect_sources(loaded_rows)
            by_indicator: dict[str, dict[int, Decimal]] = defaultdict(dict)
            for row in loaded_rows:
                by_indicator[str(row[3])][int(row[2])] = _normalize_decimal_value(row[4])
            try:
                verify_tax_rate_agreement(by_indicator)
            except ValueError as exc:
                raise ReleaseError(str(exc)) from exc
            years = [int(row[2]) for row in loaded_rows]
            first_year = min(years)
            last_year = max(years)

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
                        source_id=src.key,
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
                    int(row[2]),
                    str(row[3]),
                    _normalize_decimal_value(row[4]),
                    str(row[5]),
                    str(row[6]).strip(),
                    str(row[7]).strip(),
                    str(row[8]).strip(),
                    str(row[9]).strip(),
                    str(row[10]),
                    str(row[11]).strip(),
                    _normalize_optional_page(row[13] if len(row) > 13 else None),
                )
                for row in loaded_rows
            ]
            cur.executemany(
                """
                INSERT INTO published.finanzstatistik_indicator (
                    release_id,
                    ars,
                    area_name,
                    fiscal_year,
                    indicator,
                    value,
                    unit,
                    source_key,
                    source_title,
                    publisher,
                    licence,
                    official_url,
                    sha256,
                    page
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                rows_to_insert,
            )

            breaks_to_insert = _collect_release_breaks(release_id, loaded_rows, source_configs)
            if breaks_to_insert:
                cur.executemany(
                    """
                    INSERT INTO published.finanzstatistik_break (
                        release_id,
                        ars,
                        indicator,
                        source_key,
                        fiscal_year,
                        kind,
                        text_de,
                        text_en
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    breaks_to_insert,
                )

            if out_dir is not None:
                published_rows = cur.execute(
                    """
                    SELECT
                        ars,
                        area_name,
                        fiscal_year,
                        indicator,
                        value,
                        unit,
                        source_key,
                        source_title,
                        publisher,
                        licence,
                        official_url,
                        sha256,
                        page
                    FROM published.finanzstatistik_indicator
                    WHERE release_id = %s
                    ORDER BY ars ASC, fiscal_year ASC, indicator ASC, source_key ASC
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
                    sources=sources,
                    note=note,
                    indicator_rows=export_rows,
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

    return FinanceStatsReleaseResult(
        release_id=release_id,
        label=label,
        released_at=timestamp,
        released_by=actor,
        licence=licence,
        ars=instance.area.ars,
        area_name=area_name,
        sources=sources,
        rows=len(loaded_rows),
        first_year=first_year,
        last_year=last_year,
        note=note,
        out_dir=written_dir,
    )


def format_release_summary(result: FinanceStatsReleaseResult) -> str:
    """Format a human-readable operator summary of one finance-statistics release run."""
    dest = f" -> {result.out_dir}" if result.out_dir is not None else ""
    return (
        f"release {result.label} (id {result.release_id}): "
        f"{result.rows} row(s) ({result.first_year} to {result.last_year}, "
        f"{len(result.sources)} source(s)) for {result.area_name} ({result.ars}){dest}"
    )
