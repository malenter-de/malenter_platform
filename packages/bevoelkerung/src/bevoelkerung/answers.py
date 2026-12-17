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

from bevoelkerung.release import DATASET_ID, SourceInfo, render_license_text
from malenter.export import file_digest_and_size
from malenter.freeze import (
    ProblemError,
    ReleaseRow,
    area_dict,
    format_iso_utc,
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


_PROCESSOR_PREFIX = "\n2. Structured and released by: "
_PROCESSOR_SUFFIX = ", which extracted the rows for\n"


def _extract_project_name(license_text: str) -> str | None:
    """Extract the processor/project label from a rendered population ``LICENSE.txt``."""
    start = license_text.find(_PROCESSOR_PREFIX)
    if start == -1:
        return None
    name_start = start + len(_PROCESSOR_PREFIX)
    end = license_text.find(_PROCESSOR_SUFFIX, name_start)
    if end == -1:
        return None
    extracted = license_text[name_start:end]
    return extracted or None


def _verify_manifest_file_hashes(
    manifest_dir: Path,
    raw_files: Any,
    manifest_path: Path,
) -> dict[str, Path]:
    """Verify byte sizes and SHA-256 hashes of release files beside ``manifest.json``."""
    verified: dict[str, Path] = {}
    if not isinstance(raw_files, list) or not raw_files:
        msg = f"{manifest_path}: field 'files' must be a non-empty list"
        raise ValueError(msg)
    for entry in raw_files:
        if not isinstance(entry, dict):
            msg = f"{manifest_path}: each entry in 'files' must be an object"
            raise ValueError(msg)
        rel_name = entry.get("path")
        expected_bytes = entry.get("bytes")
        expected_sha = entry.get("sha256")
        if not isinstance(rel_name, str) or not rel_name:
            msg = f"{manifest_path}: file entry is missing a non-empty 'path'"
            raise ValueError(msg)
        rel_path = Path(rel_name)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            msg = f"{manifest_path}: file path {rel_name!r} escapes the release directory"
            raise ValueError(msg)
        if (
            isinstance(expected_bytes, bool)
            or not isinstance(expected_bytes, int)
            or not isinstance(expected_sha, str)
            or len(expected_sha) != 64
        ):
            msg = f"{manifest_path}: file entry {rel_name!r} has invalid 'bytes' or 'sha256'"
            raise ValueError(msg)
        file_path = manifest_dir / rel_path
        if not file_path.is_file():
            msg = f"{manifest_path}: listed release file {rel_name!r} is missing"
            raise ValueError(msg)
        actual_bytes, actual_sha = file_digest_and_size(file_path)
        if actual_bytes != expected_bytes or actual_sha != expected_sha:
            msg = (
                f"{manifest_path}: file {rel_name!r} does not match manifest checksum "
                f"(expected {expected_bytes} bytes / {expected_sha}, "
                f"got {actual_bytes} bytes / {actual_sha})"
            )
            raise ValueError(msg)
        verified[rel_name] = file_path
    return verified


def load_source_from_manifest(
    manifest_path: Path,
    *,
    expected_release: ReleaseRow,
    dataset_id: str = DATASET_ID,
) -> SourceInfo | None:
    """Read and verify ``source`` metadata from a release's ``manifest.json``.

    Binds the manifest against ``expected_release`` (dataset, label, UTC
    ``released_at``, licence and area), checks the recorded checksums of sibling
    release files, and compares ``LICENSE.txt`` byte for byte against
    :func:`bevoelkerung.release.render_license_text` for the manifest's source
    so an edited manifest or mismatched release is rejected.

    Returns ``None`` only when ``manifest_path`` does not exist. Raises
    :class:`ValueError` if ``manifest_path`` exists but disagrees with
    ``expected_release`` or its release files.
    """
    if not manifest_path.is_file():
        return None
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"{manifest_path}: failed to read release manifest: {exc}"
        raise ValueError(msg) from exc
    if not isinstance(raw, dict):
        msg = f"{manifest_path}: expected a JSON object at top level"
        raise ValueError(msg)

    if raw.get("dataset") != dataset_id or raw.get("dataset") != expected_release.dataset_id:
        msg = (
            f"{manifest_path}: manifest dataset {raw.get('dataset')!r} "
            f"does not match release dataset {expected_release.dataset_id!r}"
        )
        raise ValueError(msg)
    if raw.get("release") != expected_release.label:
        msg = (
            f"{manifest_path}: manifest release {raw.get('release')!r} "
            f"does not match requested release {expected_release.label!r}"
        )
        raise ValueError(msg)

    raw_released_at = raw.get("released_at")
    if not isinstance(raw_released_at, str):
        msg = f"{manifest_path}: manifest 'released_at' is missing or not a string"
        raise ValueError(msg)
    try:
        manifest_ts = format_iso_utc(raw_released_at)
    except ValueError as exc:
        msg = f"{manifest_path}: invalid 'released_at' timestamp {raw_released_at!r}"
        raise ValueError(msg) from exc
    expected_ts = format_iso_utc(expected_release.released_at)
    if manifest_ts != expected_ts:
        msg = (
            f"{manifest_path}: manifest released_at {manifest_ts!r} "
            f"does not match published.release {expected_ts!r}"
        )
        raise ValueError(msg)

    if raw.get("licence") != expected_release.licence:
        msg = (
            f"{manifest_path}: manifest licence {raw.get('licence')!r} "
            f"does not match published.release {expected_release.licence!r}"
        )
        raise ValueError(msg)

    expected_area = {"ars": expected_release.ars, "name": expected_release.area_name}
    if raw.get("area") != expected_area:
        msg = (
            f"{manifest_path}: manifest area {raw.get('area')!r} "
            f"does not match published.release {expected_area!r}"
        )
        raise ValueError(msg)

    source_raw = raw.get("source")
    if not isinstance(source_raw, dict):
        msg = f"{manifest_path}: manifest is missing a 'source' object"
        raise ValueError(msg)
    source = SourceInfo.from_dict(source_raw)

    verified_files = _verify_manifest_file_hashes(
        manifest_path.parent, raw.get("files"), manifest_path
    )
    license_path = verified_files.get("LICENSE.txt")
    if license_path is None:
        msg = f"{manifest_path}: manifest 'files' must list LICENSE.txt"
        raise ValueError(msg)
    license_bytes = license_path.read_bytes()
    try:
        license_text = license_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        msg = f"{manifest_path}: LICENSE.txt is not valid UTF-8"
        raise ValueError(msg) from exc
    expected_license_bytes = render_license_text(
        label=expected_release.label,
        licence=expected_release.licence,
        area_name=expected_release.area_name,
        ars=expected_release.ars,
        source=source,
        project_name=_extract_project_name(license_text),
    ).encode("utf-8")
    if license_bytes != expected_license_bytes:
        msg = (
            f"{manifest_path}: manifest source attribution does not match "
            "LICENSE.txt in the release directory byte for byte"
        )
        raise ValueError(msg)

    return source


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
                "manifest.json, or pass --manifest <release_dir>/manifest.json."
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
