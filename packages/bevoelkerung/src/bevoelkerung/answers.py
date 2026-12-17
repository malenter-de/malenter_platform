"""Build the frozen read-API answers for ``bevoelkerung`` from the ``published`` schema.

Each frozen operation declared in ``spec/api/bevoelkerung.openapi.yaml`` has a
corresponding function here (:func:`list_population_areas` and
:func:`get_population`). Database reads touch only ``published.release``,
``published.source`` and ``published.bevoelkerung_population``, so they work
under ``malenter_api``. Knows no municipality.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

import psycopg

from bevoelkerung.release import DATASET_ID, SourceInfo
from malenter.freeze import (
    ProblemError,
    ReleaseRow,
    area_dict,
    load_published_release_row,
    load_published_release_sources,
    release_dict,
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


@dataclass(frozen=True)
class PublishedPopulationRelease:
    """In-memory snapshot of one population release read from ``published.*``."""

    release: ReleaseRow
    source: SourceInfo
    rows: tuple[PopulationRow, ...]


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
            sha256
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
        )
        for row in raw_rows
    )


def _load_single_published_source(
    cur: psycopg.Cursor[Any],
    release_obj: ReleaseRow,
) -> SourceInfo:
    sources = load_published_release_sources(cur, release_obj.release_id)
    if len(sources) != 1:
        msg = (
            f"Release {release_obj.label!r} (id {release_obj.release_id}) has "
            f"{len(sources)} row(s) in published.source; expected exactly 1."
        )
        raise ValueError(msg)
    src = sources[0]
    if not src.licence:
        msg = (
            f"Release {release_obj.label!r} source {src.source_id!r} in published.source "
            "has no licence."
        )
        raise ValueError(msg)
    return SourceInfo(
        title=src.title,
        publisher=src.publisher,
        address=src.address,
        licence=src.licence,
    )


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
        A :class:`PublishedPopulationRelease` holding the release, its source and its rows.

    Raises:
        ProblemError: If no matching release exists in ``published.release``.
        ValueError: If ``published.source`` does not hold exactly one licensed source
            for the release.
    """
    with connection.cursor() as cur:
        release_obj = load_published_release_row(cur, dataset_id, release)
        source = _load_single_published_source(cur, release_obj)
        rows = _load_population_rows(cur, release_obj.release_id)

    return PublishedPopulationRelease(release=release_obj, source=source, rows=rows)


def _resolve_release(
    source_data: PublishedPopulationRelease | psycopg.Connection[Any],
    release: str,
) -> PublishedPopulationRelease:
    if isinstance(source_data, PublishedPopulationRelease):
        return source_data
    return load_release(source_data, release=release)


def _group_rows_by_area(
    data: PublishedPopulationRelease,
) -> dict[str, list[PopulationRow]]:
    grouped: dict[str, list[PopulationRow]] = defaultdict(list)
    for row in data.rows:
        grouped[row.ars].append(row)
    for area_rows in grouped.values():
        area_rows.sort(key=lambda item: item.reference_date)
    return dict(grouped)


def list_population_areas(
    source_data: PublishedPopulationRelease | psycopg.Connection[Any],
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``listPopulationAreas`` (``GET /v1/population``).

    Returns areas ordered by regional key ascending, each with its latest
    official name and earliest/latest reference date.
    """
    data = _resolve_release(source_data, release)
    by_area = _group_rows_by_area(data)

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

    return {
        "release": release_dict(data.release),
        "source": data.source.to_dict(),
        "areas": areas,
    }


def get_population(
    source_data: PublishedPopulationRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``getPopulation`` (``GET /v1/population/{ars}``).

    Returns one entry per reference date, oldest first. Raises
    :class:`ProblemError` (status ``404``, code ``"unknown_area"``) if ``ars``
    has no released rows in this release.
    """
    data = _resolve_release(source_data, release)
    by_area = _group_rows_by_area(data)
    area_rows = by_area.get(ars)
    if not area_rows:
        raise ProblemError(
            code="unknown_area",
            title="Unknown area",
            detail=f"No population figures are released for area {ars!r}.",
            allowed=tuple(sorted(by_area)),
            status=404,
        )

    figures = [
        {
            "reference_date": row.reference_date.isoformat(),
            "residents": row.residents,
            "male": row.male,
            "female": row.female,
            "basis": row.basis,
            "official_url": row.official_url,
            "sha256": row.sha256,
        }
        for row in area_rows
    ]

    return {
        "release": release_dict(data.release),
        "source": data.source.to_dict(),
        "area": area_dict(ars, area_rows[-1].area_name),
        "figures": figures,
    }
