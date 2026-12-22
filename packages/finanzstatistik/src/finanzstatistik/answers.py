"""Build the frozen read-API answers for ``finanzstatistik`` from the ``published`` schema.

Each frozen operation declared in ``spec/api/finanzstatistik.openapi.yaml`` has
a corresponding function here (:func:`list_finance_stats_areas` and
:func:`get_finance_stats`). Database reads touch only ``published.release``,
``published.source``, ``published.finanzstatistik_indicator`` and
``published.finanzstatistik_break``, so they work under ``malenter_api``. Knows
no municipality.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, cast

import psycopg

from finanzstatistik.indicators import (
    ALLOWED_BREAK_KINDS,
    INDICATORS,
    BreakKind,
    require_indicator,
)
from finanzstatistik.release import DATASET_ID, SourceInfo
from malenter.freeze import (
    ProblemError,
    ReleaseRow,
    area_dict,
    load_published_release_row,
    load_published_release_sources,
    release_dict,
)

_CATALOGUE_ORDER: dict[str, int] = {ind.code: idx for idx, ind in enumerate(INDICATORS)}


@dataclass(frozen=True)
class IndicatorRow:
    """One row of ``published.finanzstatistik_indicator``."""

    ars: str
    area_name: str
    fiscal_year: int
    indicator: str
    value: Decimal
    unit: str
    source_key: str
    source_title: str
    publisher: str
    licence: str
    official_url: str
    sha256: str
    page: int | None = None


@dataclass(frozen=True)
class SeriesBreakRow:
    """One row of ``published.finanzstatistik_break``."""

    ars: str
    indicator: str
    source_key: str
    fiscal_year: int
    kind: BreakKind
    text_de: str
    text_en: str

    def to_dict(self) -> dict[str, Any]:
        """Serialise one break for the read-API ``SeriesBreak`` schema."""
        return {
            "fiscal_year": self.fiscal_year,
            "kind": self.kind,
            "text_de": self.text_de,
            "text_en": self.text_en,
        }


@dataclass(frozen=True)
class PublishedFinanceStatsRelease:
    """In-memory snapshot of one finance-statistics release read from ``published.*``."""

    release: ReleaseRow
    sources: tuple[SourceInfo, ...]
    rows: tuple[IndicatorRow, ...]
    breaks: tuple[SeriesBreakRow, ...] = ()


def _decimal_to_json_number(value: Decimal) -> float:
    return 0.0 if value == 0 else float(value)


def _load_indicator_rows(
    cur: psycopg.Cursor[Any],
    release_id: int,
) -> tuple[IndicatorRow, ...]:
    raw_rows = cur.execute(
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
    return tuple(
        IndicatorRow(
            ars=str(row[0]).strip(),
            area_name=str(row[1]),
            fiscal_year=int(row[2]),
            indicator=str(row[3]),
            value=row[4] if isinstance(row[4], Decimal) else Decimal(str(row[4])),
            unit=str(row[5]),
            source_key=str(row[6]).strip(),
            source_title=str(row[7]),
            publisher=str(row[8]),
            licence=str(row[9]),
            official_url=str(row[10]),
            sha256=str(row[11]).strip(),
            page=None if len(row) <= 12 or row[12] is None else int(row[12]),
        )
        for row in raw_rows
    )


def _load_break_rows(
    cur: psycopg.Cursor[Any],
    release_id: int,
) -> tuple[SeriesBreakRow, ...]:
    raw_rows = cur.execute(
        """
        SELECT
            ars,
            indicator,
            source_key,
            fiscal_year,
            kind,
            text_de,
            text_en
        FROM published.finanzstatistik_break
        WHERE release_id = %s
        ORDER BY ars ASC, indicator ASC, source_key ASC, fiscal_year ASC, kind ASC
        """,
        (release_id,),
    ).fetchall()
    parsed: list[SeriesBreakRow] = []
    for row in raw_rows:
        raw_kind = str(row[4])
        if raw_kind not in ALLOWED_BREAK_KINDS:
            msg = f"Invalid break kind {raw_kind!r} in published.finanzstatistik_break"
            raise ValueError(msg)
        parsed.append(
            SeriesBreakRow(
                ars=str(row[0]).strip(),
                indicator=str(row[1]),
                source_key=str(row[2]).strip(),
                fiscal_year=int(row[3]),
                kind=cast("BreakKind", raw_kind),
                text_de=str(row[5]),
                text_en=str(row[6]),
            )
        )
    return tuple(parsed)


def _load_published_sources(
    cur: psycopg.Cursor[Any],
    release_obj: ReleaseRow,
    rows: tuple[IndicatorRow, ...],
) -> tuple[SourceInfo, ...]:
    raw_sources = load_published_release_sources(cur, release_obj.release_id)
    if not raw_sources:
        msg = (
            f"Release {release_obj.label!r} (id {release_obj.release_id}) has "
            "no rows in published.source; expected at least 1."
        )
        raise ValueError(msg)

    sources: list[SourceInfo] = []
    for src in raw_sources:
        if not src.licence:
            msg = (
                f"Release {release_obj.label!r} source {src.source_id!r} in published.source "
                "has no licence."
            )
            raise ValueError(msg)
        sources.append(
            SourceInfo(
                key=src.source_id,
                title=src.title,
                publisher=src.publisher,
                address=src.address,
                licence=src.licence,
            )
        )

    known_keys = {src.key for src in sources}
    missing_keys = sorted({row.source_key for row in rows if row.source_key not in known_keys})
    if missing_keys:
        msg = (
            f"Release {release_obj.label!r} references source(s) {missing_keys} missing from "
            "published.source."
        )
        raise ValueError(msg)

    return tuple(sources)


def load_release(
    connection: psycopg.Connection[Any],
    release: str = "latest",
    *,
    dataset_id: str = DATASET_ID,
) -> PublishedFinanceStatsRelease:
    """Read one released finance-statistics snapshot from ``published.*`` alone.

    Uses only ``SELECT`` statements against ``published.release``,
    ``published.source``, ``published.finanzstatistik_indicator`` and
    ``published.finanzstatistik_break``, so it works under ``malenter_api``.

    Args:
        connection: Open ``psycopg`` connection.
        release: Release label (for example ``"2026-12-18.1"``) or ``"latest"``.
        dataset_id: Dataset identifier in ``published.release`` (default ``"finanzstatistik"``).

    Returns:
        A :class:`PublishedFinanceStatsRelease` holding the release, its sources,
        its indicator rows and its declared series breaks.

    Raises:
        ProblemError: If no matching release exists in ``published.release``.
        ValueError: If ``published.source`` is empty, lacks a licence, or omits a
            source referenced by the released rows.
    """
    with connection.cursor() as cur:
        release_obj = load_published_release_row(cur, dataset_id, release)
        rows = _load_indicator_rows(cur, release_obj.release_id)
        sources = _load_published_sources(cur, release_obj, rows)
        breaks = _load_break_rows(cur, release_obj.release_id)

    return PublishedFinanceStatsRelease(
        release=release_obj,
        sources=sources,
        rows=rows,
        breaks=breaks,
    )


def _resolve_release(
    source_data: PublishedFinanceStatsRelease | psycopg.Connection[Any],
    release: str,
) -> PublishedFinanceStatsRelease:
    if isinstance(source_data, PublishedFinanceStatsRelease):
        return source_data
    return load_release(source_data, release=release)


def _group_rows_by_area(
    data: PublishedFinanceStatsRelease,
) -> dict[str, list[IndicatorRow]]:
    grouped: dict[str, list[IndicatorRow]] = defaultdict(list)
    for row in data.rows:
        grouped[row.ars].append(row)
    for area_rows in grouped.values():
        area_rows.sort(key=lambda item: (item.fiscal_year, item.indicator, item.source_key))
    return dict(grouped)


def list_finance_stats_areas(
    source_data: PublishedFinanceStatsRelease | psycopg.Connection[Any],
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``listFinanceStatsAreas`` (``GET /v1/finance-stats``).

    Returns areas ordered by regional key ascending, each with its latest
    official name and the fiscal years covered.
    """
    data = _resolve_release(source_data, release)
    by_area = _group_rows_by_area(data)
    ordered_sources = sorted(data.sources, key=lambda src: src.key)

    areas: list[dict[str, Any]] = []
    for ars in sorted(by_area):
        area_rows = by_area[ars]
        years = sorted({row.fiscal_year for row in area_rows})
        areas.append(
            {
                "ars": ars,
                "name": area_rows[-1].area_name,
                "first_year": years[0],
                "last_year": years[-1],
                "years": years,
            }
        )

    return {
        "release": release_dict(data.release),
        "sources": [src.to_dict() for src in ordered_sources],
        "areas": areas,
    }


def get_finance_stats(
    source_data: PublishedFinanceStatsRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``getFinanceStats`` (``GET /v1/finance-stats/{ars}``).

    Returns the release, the cited sources, the area and one entry per
    indicator (with German/English labels, unit, source key, source wording,
    optional document-proven ``breaks`` and ascending fiscal-year values,
    omitting years without a value). Raises :class:`ProblemError` (status
    ``404``, code ``"unknown_area"``) if ``ars`` has no released rows in this
    release.
    """
    data = _resolve_release(source_data, release)
    by_area = _group_rows_by_area(data)
    area_rows = by_area.get(ars)
    if not area_rows:
        raise ProblemError(
            code="unknown_area",
            title="Unknown area",
            detail=f"No official finance-statistics figures are released for area {ars!r}.",
            allowed=tuple(sorted(by_area)),
            status=404,
        )

    sources_by_key = {src.key: src for src in data.sources}
    grouped_series: dict[tuple[str, str], list[IndicatorRow]] = defaultdict(list)
    used_source_keys: set[str] = set()
    for row in area_rows:
        if row.source_key not in sources_by_key:
            msg = (
                f"Area {ars!r} row for indicator {row.indicator!r} references source "
                f"{row.source_key!r} missing from release sources."
            )
            raise ValueError(msg)
        grouped_series[(row.indicator, row.source_key)].append(row)
        used_source_keys.add(row.source_key)

    grouped_breaks: dict[tuple[str, str], list[SeriesBreakRow]] = defaultdict(list)
    for brk in data.breaks:
        if brk.ars == ars:
            grouped_breaks[(brk.indicator, brk.source_key)].append(brk)

    ordered_keys = sorted(
        grouped_series,
        key=lambda pair: (_CATALOGUE_ORDER.get(pair[0], len(INDICATORS)), pair[0], pair[1]),
    )

    indicators: list[dict[str, Any]] = []
    for code, source_key in ordered_keys:
        meta = require_indicator(code)
        series_rows = sorted(grouped_series[(code, source_key)], key=lambda r: r.fiscal_year)
        for row in series_rows:
            if row.unit != meta.unit:
                msg = (
                    f"Released row for {code!r} ({row.fiscal_year}) has unit {row.unit!r}, "
                    f"expected {meta.unit!r}."
                )
                raise ValueError(msg)

        series_values: list[dict[str, Any]] = []
        for row in series_rows:
            point: dict[str, Any] = {
                "fiscal_year": row.fiscal_year,
                "value": _decimal_to_json_number(row.value),
            }
            if row.page is not None:
                point["page"] = row.page
            series_values.append(point)

        series_entry: dict[str, Any] = {
            "code": meta.code,
            "label_de": meta.label_de,
            "label_en": meta.label_en,
            "unit": meta.unit,
            "source_key": source_key,
            "source_wording": meta.source_wording,
            "values": series_values,
        }
        series_breaks = sorted(
            grouped_breaks.get((code, source_key), ()),
            key=lambda item: (item.fiscal_year, item.kind),
        )
        if series_breaks:
            series_entry["breaks"] = [item.to_dict() for item in series_breaks]
        indicators.append(series_entry)

    area_sources = [sources_by_key[key].to_dict() for key in sorted(used_source_keys)]

    return {
        "release": release_dict(data.release),
        "sources": area_sources,
        "area": area_dict(ars, area_rows[-1].area_name),
        "indicators": indicators,
    }
