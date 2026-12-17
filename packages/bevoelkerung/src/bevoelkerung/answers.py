"""Build the frozen read-API answers for ``bevoelkerung`` from the ``published`` schema.

Each frozen operation declared in ``spec/api/bevoelkerung.openapi.yaml`` has a
corresponding function here (:func:`list_population_areas` and
:func:`get_population`). Database reads touch only ``published.release`` and
``published.bevoelkerung_population``, so they work under ``malenter_api``.

Note on ``Source`` metadata: ``spec/api/bevoelkerung.openapi.yaml`` requires a
``source`` object (``title``, ``publisher``, ``address``, ``licence``) on every
answer, while ``published.release`` and ``published.bevoelkerung_population`` do
not store source title, publisher or landing-page address and ``malenter_api``
cannot read ``core.source``. Database callers must therefore supply a
:class:`SourceInfo` explicitly (or freeze into a release folder whose sibling
``manifest.json`` carries ``source``). Knows no municipality.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import psycopg

from bevoelkerung.release import DATASET_ID, SourceInfo
from malenter.freeze import (
    ProblemError,
    ReleaseRow,
    area_dict,
    load_published_release_row,
    release_dict,
)


class MissingSourceMetadataError(ValueError):
    """Raised when ``Source`` attribution metadata is not available in ``published``."""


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


def load_source_from_manifest(
    manifest_path: Path,
    *,
    expected_release: str,
    dataset_id: str = DATASET_ID,
) -> SourceInfo | None:
    """Read ``source`` metadata from a sibling ``manifest.json`` matching ``expected_release``.

    Returns ``None`` when ``manifest_path`` does not exist or belongs to another
    dataset or release label. Raises :class:`ValueError` if a matching manifest
    is malformed.
    """
    if not manifest_path.is_file():
        return None
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"{manifest_path}: failed to read release manifest: {exc}"
        raise ValueError(msg) from exc
    if not isinstance(raw, dict):
        return None
    if raw.get("dataset") != dataset_id or raw.get("release") != expected_release:
        return None
    source_raw = raw.get("source")
    if not isinstance(source_raw, dict):
        return None
    return SourceInfo.from_dict(source_raw)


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


def load_release(
    connection: psycopg.Connection[Any],
    release: str = "latest",
    *,
    source: SourceInfo | None = None,
    dataset_id: str = DATASET_ID,
) -> PublishedPopulationRelease:
    """Read one released population snapshot from ``published.*`` alone.

    Uses only ``SELECT`` statements against ``published.release`` and
    ``published.bevoelkerung_population``, so it works under ``malenter_api``.

    Args:
        connection: Open ``psycopg`` connection.
        release: Release label (for example ``"2026-12-17.1"``) or ``"latest"``.
        source: Source attribution metadata required by
            ``spec/api/bevoelkerung.openapi.yaml``.
        dataset_id: Dataset identifier in ``published.release`` (default ``"bevoelkerung"``).

    Returns:
        A :class:`PublishedPopulationRelease` holding the release and its rows.

    Raises:
        ProblemError: If no matching release exists in ``published.release``.
        MissingSourceMetadataError: If ``source`` is not provided (because
            ``published`` tables do not carry source title, publisher or address).
    """
    with connection.cursor() as cur:
        release_obj = load_published_release_row(cur, dataset_id, release)
        if source is None:
            msg = (
                "Cannot build OpenAPI 'source' metadata from published.* alone: "
                "published.release and published.bevoelkerung_population do not store "
                "source title, publisher or address, and malenter_api cannot read core.source. "
                "Pass source metadata explicitly, freeze into <release_dir>/api beside "
                "manifest.json, or pass --instance and --source."
            )
            raise MissingSourceMetadataError(msg)
        rows = _load_population_rows(cur, release_obj.release_id)

    return PublishedPopulationRelease(release=release_obj, source=source, rows=rows)


def _resolve_release(
    source_data: PublishedPopulationRelease | psycopg.Connection[Any],
    release: str,
    source: SourceInfo | None,
) -> PublishedPopulationRelease:
    if isinstance(source_data, PublishedPopulationRelease):
        return source_data
    return load_release(source_data, release=release, source=source)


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
    source: SourceInfo | None = None,
) -> dict[str, Any]:
    """Answer ``listPopulationAreas`` (``GET /v1/population``).

    Returns areas ordered by regional key ascending, each with its official name
    and earliest/latest reference date.
    """
    data = _resolve_release(source_data, release, source)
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
    source: SourceInfo | None = None,
) -> dict[str, Any]:
    """Answer ``getPopulation`` (``GET /v1/population/{ars}``).

    Returns one entry per reference date, oldest first. Raises
    :class:`ProblemError` (status ``404``, code ``"unknown_area"``) if ``ars``
    has no released rows in this release.
    """
    data = _resolve_release(source_data, release, source)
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
