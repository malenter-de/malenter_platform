"""Release loaded finance-statistics rows into ``published.finanzstatistik_indicator`` and write files.

Delegates transactional staging, ``core.release`` / ``published.release`` /
``published.source`` orchestration and file writing to :mod:`malenter.release`.
Knows no municipality.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import psycopg

from finanzstatistik.compare import verify_tax_rate_agreement
from finanzstatistik.history import compute_history_checks_from_raw
from finanzstatistik.indicators import UnknownIndicatorError, require_indicator
from finanzstatistik.instance import (
    InstanceConfig,
    InstanceConfigError,
    SourceConfig,
    load_all_sources,
)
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

_SELECT_LOADED_SQL = """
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
    LEFT JOIN core.dataset_document_source ds
           ON ds.document_id = d.id AND ds.dataset_id = 'finanzstatistik'
    JOIN core.source s ON s.id = COALESCE(ds.source_id, i.source_id)
    WHERE a.ars = %s
    ORDER BY a.ars ASC, i.fiscal_year ASC, i.indicator ASC, s.id ASC
"""

_INSERT_PUBLISHED_SQL = """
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
"""

_SELECT_PUBLISHED_SQL = """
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
"""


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


@dataclass(frozen=True)
class _FinanceStatsReleaseContext:
    sources: tuple[SourceInfo, ...]
    first_year: int
    last_year: int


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
        "   Each row in indicators.csv and indicators.parquet carries its own source's licence,"
        " the publisher's official"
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


_EXPORT_SPEC = ReleaseTableExport(
    name="indicators",
    table_spec_file=PUBLISHED_TABLE_SPEC,
    file="indicators.csv",
    columns=INDICATOR_COLUMNS,
    key=("ars", "fiscal_year", "indicator", "source_key"),
    normalize_row=_normalize_export_row,
    sort_key=lambda row: (str(row[0]), int(row[2]), str(row[3]), str(row[6])),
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
    ordered_sources = tuple(sorted(sources, key=lambda src: src.key))
    license_text = render_license_text(
        label=label,
        licence=licence,
        area_name=area_name,
        ars=ars,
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
        rows_by_table={"indicators": indicator_rows},
        license_text=license_text,
        manifest_extra={"sources": [src.to_dict() for src in ordered_sources]},
        spec_tables_dir=spec_tables_dir,
    )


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
            validated = validate_source_row(
                source_id=source_key,
                title=str(row[7]),
                publisher=str(row[8]),
                address=str(row[12]),
                licence=None if row[9] is None else str(row[9]),
            )
            assert validated.licence is not None
            sources_by_key[source_key] = SourceInfo(
                key=validated.source_id,
                title=validated.title,
                publisher=validated.publisher,
                address=validated.address,
                licence=validated.licence,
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


def _load_source_configs(instance: InstanceConfig) -> dict[str, SourceConfig]:
    try:
        return load_all_sources(instance.root)
    except InstanceConfigError as exc:
        raise ReleaseError(str(exc)) from exc


def _prepare_finance_stats_release(
    loaded_by_table: Mapping[str, Sequence[Sequence[Any]]],
    _source_configs: dict[str, SourceConfig] | None,
) -> PreparedDatasetRelease[_FinanceStatsReleaseContext]:
    loaded_rows = loaded_by_table["indicators"]
    sources = _validate_and_collect_sources(loaded_rows)
    by_indicator: dict[str, dict[int, Decimal]] = defaultdict(dict)
    for row in loaded_rows:
        by_indicator[str(row[3])][int(row[2])] = _normalize_decimal_value(row[4])
    try:
        verify_tax_rate_agreement(by_indicator)
    except ValueError as exc:
        raise ReleaseError(str(exc)) from exc

    years = [int(row[2]) for row in loaded_rows]
    source_rows = tuple(
        SourceRow(
            source_id=src.key,
            title=src.title,
            publisher=src.publisher,
            address=src.address,
            licence=src.licence,
        )
        for src in sources
    )
    return PreparedDatasetRelease(
        source_rows=source_rows,
        manifest_extra={"sources": [src.to_dict() for src in sources]},
        context=_FinanceStatsReleaseContext(
            sources=sources,
            first_year=min(years),
            last_year=max(years),
        ),
    )


def _to_published_indicator_row(release_id: int, row: Sequence[Any]) -> tuple[Any, ...]:
    return (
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


def _insert_release_breaks(
    cur: psycopg.Cursor[Any],
    release_id: int,
    loaded_by_table: Mapping[str, Sequence[Sequence[Any]]],
    source_configs: dict[str, SourceConfig] | None,
) -> None:
    loaded_rows = loaded_by_table["indicators"]
    breaks_to_insert = _collect_release_breaks(release_id, loaded_rows, source_configs or {})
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
    try:
        history_checks = compute_history_checks_from_raw(loaded_rows, breaks_to_insert)
    except ValueError as exc:
        raise ReleaseError(str(exc)) from exc
    if history_checks:
        cur.executemany(
            """
            INSERT INTO published.finanzstatistik_history_check (
                release_id,
                ars,
                status,
                indicator_count,
                primary_debt_per_resident_code,
                primary_debt_total_code,
                tax_rate_series_count,
                tax_rate_overlap_years,
                tax_rate_transition_year,
                break_count,
                non_public_only_years
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb)
            """,
            [
                (
                    release_id,
                    chk.ars,
                    chk.status,
                    chk.indicator_count,
                    chk.primary_debt_per_resident_code,
                    chk.primary_debt_total_code,
                    chk.tax_rate_series_count,
                    json.dumps(list(chk.tax_rate_overlap_years)),
                    chk.tax_rate_transition_year,
                    chk.break_count,
                    json.dumps(list(chk.non_public_only_years)),
                )
                for chk in history_checks
            ],
        )


_RELEASE_SPEC: DatasetReleaseSpec[
    dict[str, SourceConfig], _FinanceStatsReleaseContext, FinanceStatsReleaseResult
] = DatasetReleaseSpec(
    dataset_id=DATASET_ID,
    tables=(
        ReleaseTableSpec(
            export=_EXPORT_SPEC,
            select_loaded_sql=_SELECT_LOADED_SQL,
            insert_published_sql=_INSERT_PUBLISHED_SQL,
            select_published_sql=_SELECT_PUBLISHED_SQL,
            to_published_row=_to_published_indicator_row,
            empty_rows_message=lambda ars, area_name: (
                f"No finance-statistics rows are loaded for area {ars} ({area_name}); "
                "load official finance-statistics files before releasing."
            ),
        ),
    ),
    before_transaction=_load_source_configs,
    prepare=_prepare_finance_stats_release,
    after_insert=_insert_release_breaks,
    render_license=lambda *, label, licence, area_name, ars, context, project_name, **_extra: (
        render_license_text(
            label=label,
            licence=licence,
            area_name=area_name,
            ars=ars,
            sources=context.sources,
            project_name=project_name,
        )
    ),
    build_result=lambda *, release_id, label, released_at, released_by, licence, ars, area_name, row_counts, note, out_dir, context: (
        FinanceStatsReleaseResult(
            release_id=release_id,
            label=label,
            released_at=released_at,
            released_by=released_by,
            licence=licence,
            ars=ars,
            area_name=area_name,
            sources=context.sources,
            rows=row_counts["indicators"],
            first_year=context.first_year,
            last_year=context.last_year,
            note=note,
            out_dir=out_dir,
        )
    ),
)


release = _RELEASE_SPEC.release


def format_release_summary(result: FinanceStatsReleaseResult) -> str:
    """Format a human-readable operator summary of one finance-statistics release run."""
    return format_dataset_release_summary(
        label=result.label,
        release_id=result.release_id,
        rows=result.rows,
        span_start=str(result.first_year),
        span_end=str(result.last_year),
        source_count=len(result.sources),
        area_name=result.area_name,
        ars=result.ars,
        out_dir=result.out_dir,
    )
