"""Build the frozen read-API answers for ``bevoelkerung`` from the ``published`` schema.

Each frozen operation declared in ``spec/api/bevoelkerung.openapi.yaml`` has a
corresponding function here (:func:`list_population_areas` and
:func:`get_population`). Database reads touch only ``published.release``,
``published.source`` and ``published.bevoelkerung_population``, so they work
under ``malenter_api``. Knows no municipality.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

import psycopg

from bevoelkerung.release import DATASET_ID, SourceInfo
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


@dataclass(frozen=True)
class PopulationRow:
    """One row of ``published.bevoelkerung_population``."""

    ars: str
    area_name: str
    reference_date: date
    residents: int
    male: int | None
    female: int | None
    basis: str | None
    official_url: str
    sha256: str
    source_id: str | None = None


@dataclass(frozen=True)
class PublishedPopulationRelease:
    """In-memory snapshot of one population release read from ``published.*``."""

    release: ReleaseRow
    source: SourceInfo
    rows: tuple[PopulationRow, ...]
    sources: tuple[SourceInfo, ...] = ()


def _load_population_rows(
    cur: psycopg.Cursor[Any],
    release_id: int,
) -> tuple[PopulationRow, ...]:
    raw_rows = cur.execute(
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
    return tuple(
        PopulationRow(
            ars=str(row[0]).strip(),
            area_name=str(row[1]),
            reference_date=row[2] if isinstance(row[2], date) else date.fromisoformat(str(row[2])),
            residents=int(row[3]),
            male=None if row[4] is None else int(row[4]),
            female=None if row[5] is None else int(row[5]),
            basis=None if row[6] is None else str(row[6]),
            official_url=str(row[7]),
            sha256=str(row[8]).strip(),
            source_id=None if len(row) <= 9 or row[9] is None else str(row[9]).strip(),
        )
        for row in raw_rows
    )


def _select_population_sources(
    cur: psycopg.Cursor[Any],
    release_obj: ReleaseRow,
    rows: tuple[PopulationRow, ...],
) -> tuple[SourceInfo, tuple[SourceInfo, ...]]:
    raw_sources = load_validated_published_sources(
        cur,
        release_obj,
        (row.source_id for row in rows if row.source_id is not None),
    )
    sources = tuple(
        SourceInfo(
            id=src.source_id,
            title=src.title,
            publisher=src.publisher,
            address=src.address,
            licence=src.licence or "",
        )
        for src in raw_sources
    )
    sources_by_id = {src.id: src for src in sources if src.id is not None}
    primary = sources[0]
    dated_with_source = [row for row in rows if row.source_id is not None]
    if dated_with_source:
        latest_row = max(dated_with_source, key=lambda item: (item.reference_date, item.ars))
        if latest_row.source_id is not None:
            primary = sources_by_id[latest_row.source_id]
    return primary, sources


def load_release(
    connection: psycopg.Connection[Any],
    release: str = "latest",
    *,
    dataset_id: str = DATASET_ID,
) -> PublishedPopulationRelease:
    """Read one released population snapshot from ``published.*`` alone.

    Uses only ``SELECT`` statements against ``published.release``,
    ``published.source`` and ``published.bevoelkerung_population``, so it works
    under ``malenter_api``.

    Args:
        connection: Open ``psycopg`` connection.
        release: Release label (for example ``"2026-12-17.1"``) or ``"latest"``.
        dataset_id: Dataset identifier in ``published.release`` (default ``"bevoelkerung"``).

    Returns:
        A :class:`PublishedPopulationRelease` holding the release, its source(s) and its rows.

    Raises:
        ProblemError: If no matching release exists in ``published.release``.
        ValueError: If ``published.source`` is empty, lacks a licence, or omits a
            source referenced by the released rows.
    """
    with connection.cursor() as cur:
        release_obj = load_published_release_row(cur, dataset_id, release)
        rows = _load_population_rows(cur, release_obj.release_id)
        primary_source, sources = _select_population_sources(cur, release_obj, rows)

    return PublishedPopulationRelease(
        release=release_obj,
        source=primary_source,
        rows=rows,
        sources=sources,
    )


def _ordered_release_sources(data: PublishedPopulationRelease) -> tuple[SourceInfo, ...]:
    if data.sources:
        return tuple(sorted(data.sources, key=lambda src: (src.id or "", src.title)))
    if data.source.id:
        return (data.source,)
    return ()


def list_population_areas(
    source_data: PublishedPopulationRelease | psycopg.Connection[Any],
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``listPopulationAreas`` (``GET /v1/population``)."""
    data = resolve_published_release(source_data, PublishedPopulationRelease, load_release, release)
    by_area = group_rows_by_area(
        data.rows, get_ars=lambda item: item.ars, sort_key=lambda item: item.reference_date
    )
    ordered_sources = _ordered_release_sources(data)

    areas: list[dict[str, Any]] = []
    for ars in sorted(by_area):
        area_rows = by_area[ars]
        areas.append(
            {
                "ars": ars,
                "name": area_rows[-1].area_name,
                "first_date": area_rows[0].reference_date.isoformat(),
                "last_date": area_rows[-1].reference_date.isoformat(),
            }
        )

    payload: dict[str, Any] = {
        "release": release_dict(data.release),
        "source": data.source.to_dict(),
        "areas": areas,
    }
    if ordered_sources and all(src.id for src in ordered_sources):
        payload["sources"] = [src.to_entry_dict() for src in ordered_sources]
    return payload


_CENSUS_YEAR_RE = re.compile(
    r"\b(?:zensus|volkszählung|census)\b[^0-9]{0,20}(\d{4})|\b(\d{4})\s+census\b",
    re.IGNORECASE,
)
_GERMAN_CENSUS_BASIS_RE = re.compile(r"^(?:Zensus|Volkszählung)\s+(\d{4})$", re.IGNORECASE)


def _extract_census_year(basis: str) -> int | None:
    match = _CENSUS_YEAR_RE.search(basis)
    if match is None:
        return None
    raw = match.group(1) or match.group(2)
    return int(raw) if raw is not None else None


def _census_label_en(basis: str) -> str:
    match = _GERMAN_CENSUS_BASIS_RE.match(basis.strip())
    if match is not None:
        return f"{match.group(1)} census"
    return basis.strip()


def _build_censuses(
    rows: tuple[PopulationRow, ...] | list[PopulationRow],
) -> tuple[list[dict[str, Any]], list[int]]:
    """Build ordered chronological census segments and distinct census years from sorted rows."""
    segments: list[dict[str, Any]] = []
    for row in rows:
        raw_basis = row.basis.strip() if row.basis is not None else ""
        if not raw_basis:
            continue
        ref_iso = row.reference_date.isoformat()
        ref_year = row.reference_date.year
        if segments and segments[-1]["basis"] == raw_basis:
            segments[-1]["last_date"] = ref_iso
            segments[-1]["last_year"] = ref_year
            continue
        transition_year = None if not segments else ref_year
        segments.append(
            {
                "basis": raw_basis,
                "census_year": _extract_census_year(raw_basis),
                "transition_year": transition_year,
                "first_date": ref_iso,
                "last_date": ref_iso,
                "first_year": ref_year,
                "last_year": ref_year,
                "label_de": raw_basis,
                "label_en": _census_label_en(raw_basis),
            }
        )
    census_years = sorted(
        {int(seg["census_year"]) for seg in segments if seg["census_year"] is not None}
    )
    return segments, census_years


def get_population(
    source_data: PublishedPopulationRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``getPopulation`` (``GET /v1/population/{ars}``)."""
    data = resolve_published_release(source_data, PublishedPopulationRelease, load_release, release)
    by_area = group_rows_by_area(
        data.rows, get_ars=lambda item: item.ars, sort_key=lambda item: item.reference_date
    )
    area_rows = by_area.get(ars)
    if not area_rows:
        raise ProblemError(
            code="unknown_area",
            title="Unknown area",
            detail=f"No population figures are released for area {ars!r}.",
            allowed=tuple(sorted(by_area)),
            status=404,
        )

    ordered_sources = _ordered_release_sources(data)
    sources_by_id = {src.id: src for src in ordered_sources if src.id is not None}

    used_source_ids = {row.source_id for row in area_rows if row.source_id is not None}
    missing_ids = sorted(sid for sid in used_source_ids if sid not in sources_by_id)
    if missing_ids:
        msg = f"Area {ars!r} references source(s) {missing_ids} missing from release sources."
        raise ValueError(msg)

    area_sources: tuple[SourceInfo, ...]
    if used_source_ids:
        area_sources = tuple(sources_by_id[sid] for sid in sorted(used_source_ids))
        latest_source_id = area_rows[-1].source_id
        primary_source = (
            sources_by_id[latest_source_id]
            if latest_source_id is not None and latest_source_id in sources_by_id
            else area_sources[0]
        )
    else:
        area_sources = ordered_sources
        primary_source = data.source

    figures: list[dict[str, Any]] = []
    for row in area_rows:
        fig: dict[str, Any] = {
            "reference_date": row.reference_date.isoformat(),
            "residents": row.residents,
            "male": row.male,
            "female": row.female,
            "basis": row.basis,
            "official_url": row.official_url,
            "sha256": row.sha256,
        }
        if row.source_id is not None:
            fig["source_id"] = row.source_id
        figures.append(fig)

    censuses, census_years = _build_censuses(area_rows)

    payload: dict[str, Any] = {
        "release": release_dict(data.release),
        "source": primary_source.to_dict(),
        "area": area_dict(ars, area_rows[-1].area_name),
        "figures": figures,
        "censuses": censuses,
        "census_years": census_years,
    }
    if area_sources and all(src.id for src in area_sources):
        payload["sources"] = [src.to_entry_dict() for src in area_sources]
    return payload
