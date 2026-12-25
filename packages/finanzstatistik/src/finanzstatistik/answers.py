"""Build the frozen read-API answers for ``finanzstatistik`` from the ``published`` schema.

Each frozen operation declared in ``spec/api/finanzstatistik.openapi.yaml`` has
a corresponding function here (:func:`list_finance_stats_areas` and
:func:`get_finance_stats`). Database reads touch only ``published.release``,
``published.source``, ``published.finanzstatistik_indicator``,
``published.finanzstatistik_break`` and
``published.finanzstatistik_history_check``, so they work under
``malenter_api``. Knows no municipality.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, cast

import psycopg

from finanzstatistik.history import (
    HistoryCheckRow,
    PreparedSeriesInfo,
    SeriesPointInput,
    build_area_history,
    build_series_points_and_summary,
    build_source_files_by_key,
)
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
    group_rows_by_area,
    load_published_release_row,
    load_validated_published_sources,
    release_dict,
    resolve_published_release,
)

_CATALOGUE_ORDER: dict[str, int] = {ind.code: idx for idx, ind in enumerate(INDICATORS)}
_REFREEZE_HINT = (
    "Run `just finance-stats-release` and `just finance-stats-freeze` again "
    "to release and freeze with published.finanzstatistik_history_check."
)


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
    history_checks: tuple[HistoryCheckRow, ...] = ()


def _parse_int_json_tuple(raw: Any) -> tuple[int, ...]:
    if raw is None:
        return ()
    parsed = json.loads(raw) if isinstance(raw, str) else raw
    return tuple(sorted(int(x) for x in parsed))


def _load_history_check_rows(
    cur: psycopg.Cursor[Any],
    release_id: int,
) -> tuple[HistoryCheckRow, ...]:
    raw_rows = cur.execute(
        """
        SELECT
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
        FROM published.finanzstatistik_history_check
        WHERE release_id = %s
        ORDER BY ars ASC
        """,
        (release_id,),
    ).fetchall()
    parsed: list[HistoryCheckRow] = []
    for row in raw_rows:
        raw_status = str(row[1])
        if raw_status == "ok":
            status_val: str = "ok"
        elif raw_status == "empty":
            status_val = "empty"
        else:
            msg = (
                f"Invalid history check status {raw_status!r} "
                "in published.finanzstatistik_history_check"
            )
            raise ValueError(msg)
        parsed.append(
            HistoryCheckRow(
                ars=str(row[0]).strip(),
                status="ok" if status_val == "ok" else "empty",
                indicator_count=int(row[2]),
                primary_debt_per_resident_code=None if row[3] is None else str(row[3]),
                primary_debt_total_code=None if row[4] is None else str(row[4]),
                tax_rate_series_count=int(row[5]),
                tax_rate_overlap_years=_parse_int_json_tuple(row[6]),
                tax_rate_transition_year=None if row[7] is None else int(row[7]),
                break_count=int(row[8]),
                non_public_only_years=_parse_int_json_tuple(row[9]),
            )
        )
    return tuple(parsed)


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
        raw_sources = load_validated_published_sources(
            cur,
            release_obj,
            (row.source_key for row in rows),
        )
        sources = tuple(
            SourceInfo(
                key=src.source_id,
                title=src.title,
                publisher=src.publisher,
                address=src.address,
                licence=src.licence or "",
            )
            for src in raw_sources
        )
        breaks = _load_break_rows(cur, release_obj.release_id)
        history_checks = _load_history_check_rows(cur, release_obj.release_id)

    return PublishedFinanceStatsRelease(
        release=release_obj,
        sources=sources,
        rows=rows,
        breaks=breaks,
        history_checks=history_checks,
    )


def list_finance_stats_areas(
    source_data: PublishedFinanceStatsRelease | psycopg.Connection[Any],
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``listFinanceStatsAreas`` (``GET /v1/finance-stats``)."""
    data = resolve_published_release(
        source_data, PublishedFinanceStatsRelease, load_release, release
    )
    by_area = group_rows_by_area(
        data.rows,
        get_ars=lambda item: item.ars,
        sort_key=lambda item: (item.fiscal_year, item.indicator, item.source_key),
    )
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
    require_stored_checks: bool = False,
) -> dict[str, Any]:
    """Answer ``getFinanceStats`` (``GET /v1/finance-stats/{ars}``)."""
    data = resolve_published_release(
        source_data, PublishedFinanceStatsRelease, load_release, release
    )
    by_area = group_rows_by_area(
        data.rows,
        get_ars=lambda item: item.ars,
        sort_key=lambda item: (item.fiscal_year, item.indicator, item.source_key),
    )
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

    prepared_series: list[PreparedSeriesInfo] = []
    raw_series_entries: list[tuple[tuple[str, str], dict[str, Any]]] = []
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

        point_inputs = tuple(
            SeriesPointInput(
                fiscal_year=row.fiscal_year,
                value=row.value,
                source_key=source_key,
                source_role=meta.source_role,
                page=row.page,
                official_url=row.official_url,
                sha256=row.sha256,
            )
            for row in series_rows
        )
        series_breaks_dicts = [
            item.to_dict()
            for item in sorted(
                grouped_breaks.get((code, source_key), ()),
                key=lambda item: (item.fiscal_year, item.kind),
            )
        ]
        series_values, series_summary = build_series_points_and_summary(
            point_inputs, series_breaks_dicts, meta.unit
        )

        prepared_series.append(
            PreparedSeriesInfo(
                code=meta.code,
                source_key=source_key,
                unit=meta.unit,
                subject=meta.subject,
                side=meta.side,
                primary_rank=meta.primary_rank,
                source_role=meta.source_role,
                is_change=meta.is_change,
                key_indicator_order=meta.key_indicator_order,
                label_de=meta.label_de,
                label_en=meta.label_en,
                points=point_inputs,
                breaks=tuple(series_breaks_dicts),
                summary=series_summary,
            )
        )

        series_entry: dict[str, Any] = {
            "code": meta.code,
            "label_de": meta.label_de,
            "label_en": meta.label_en,
            "unit": meta.unit,
            "source_key": source_key,
            "source_wording": meta.source_wording,
            "subject": meta.subject,
            "side": meta.side,
            "is_primary": False,
            "source_role": meta.source_role,
            "is_change": meta.is_change,
            "key_indicator_order": meta.key_indicator_order,
            "all_zero": all(row.value == 0 for row in series_rows),
            "values": series_values,
            "summary": series_summary,
        }
        if series_breaks_dicts:
            series_entry["breaks"] = series_breaks_dicts
        raw_series_entries.append(((code, source_key), series_entry))

    history_dict, is_primary_map, computed_check = build_area_history(ars, prepared_series)

    stored_by_ars = {chk.ars: chk for chk in data.history_checks}
    stored_check = stored_by_ars.get(ars)
    if require_stored_checks:
        if stored_check is None:
            raise ProblemError(
                code="missing_history_checks",
                title="Missing finance-statistics history checks",
                detail=(
                    f"Release {data.release.label!r} lacks published.finanzstatistik_history_check "
                    f"for area {ars!r}. {_REFREEZE_HINT}"
                ),
            )
        if stored_check != computed_check:
            raise ProblemError(
                code="stale_history_checks",
                title="Stale finance-statistics history checks",
                detail=(
                    f"Release {data.release.label!r} stored published.finanzstatistik_history_check "
                    f"differs from current history answers for area {ars!r}. {_REFREEZE_HINT}"
                ),
            )
    if stored_check is not None:
        history_dict["check"] = stored_check.to_dict()

    indicators: list[dict[str, Any]] = []
    for pair_key, series_entry in raw_series_entries:
        series_entry["is_primary"] = is_primary_map.get(pair_key, False)
        indicators.append(series_entry)

    files_by_source = build_source_files_by_key(area_rows)
    area_sources: list[dict[str, Any]] = []
    for key in sorted(used_source_keys):
        src_dict: dict[str, Any] = dict(sources_by_key[key].to_dict())
        src_files = files_by_source.get(key)
        if src_files:
            src_dict["files"] = src_files
        area_sources.append(src_dict)

    return {
        "release": release_dict(data.release),
        "sources": area_sources,
        "area": area_dict(ars, area_rows[-1].area_name),
        "indicators": indicators,
        "history": history_dict,
    }
