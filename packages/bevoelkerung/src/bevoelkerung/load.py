"""Match parsed population workbooks to an instance's area and load them transactionally.

Registers ``core.area``, ``core.source`` and ``core.document`` (kind
``population``) and writes one row per ``(area_id, reference_date)`` into
``bevoelkerung.population`` using only the privileges of ``malenter_loader``.
Re-loading the exact same file changes nothing; loading a file with a different
checksum for an already-loaded reference date replaces the row and names the
new document. Knows no municipality.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import psycopg

from bevoelkerung.instance import InstanceConfig, SourceConfig, ars_to_ags
from bevoelkerung.reader import MunicipalityPopulation, PopulationWorkbook, read_workbook

DOCUMENT_KIND = "population"
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class LoadError(ValueError):
    """Raised when a population workbook or its metadata cannot be loaded validly."""


@dataclass(frozen=True)
class PopulationLoadResult:
    """Summary of one loaded population row for one area and reference date."""

    row_id: int
    area_id: int
    source_id: str
    document_id: int
    reference_date: date
    residents: int
    male: int
    female: int
    basis: str
    action: str  # "inserted", "updated", or "unchanged"


@dataclass(frozen=True)
class _PreparedLoad:
    workbook: PopulationWorkbook
    record: MunicipalityPopulation
    official_url: str
    filename: str
    sha256: str
    file_bytes: int


def sha256_file(path: Path) -> str:
    """Return a file's SHA-256 digest as lower-case hex."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_fetched_at(value: datetime | date | str) -> datetime:
    """Parse an ISO date or timestamp into a timezone-aware ``datetime``.

    Naive dates and timestamps are interpreted in UTC.

    Args:
        value: A :class:`datetime`, :class:`date`, or ISO 8601 string.

    Returns:
        A timezone-aware :class:`datetime`.

    Raises:
        LoadError: If a string cannot be parsed as an ISO date or timestamp.
    """
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    if not isinstance(value, str) or not value.strip():
        msg = f"Invalid fetched_at value: {value!r}"
        raise LoadError(msg)
    text = value.strip()
    try:
        if ISO_DATE_PATTERN.fullmatch(text):
            parsed_date = date.fromisoformat(text)
            return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=UTC)
        parsed_dt = datetime.fromisoformat(text)
    except ValueError as exc:
        msg = f"Invalid ISO date or time for fetched_at: {value!r}"
        raise LoadError(msg) from exc
    return parsed_dt if parsed_dt.tzinfo is not None else parsed_dt.replace(tzinfo=UTC)


def match_area_record(
    workbook: PopulationWorkbook,
    *,
    ars: str,
    filename: str = "<workbook>",
) -> MunicipalityPopulation:
    """Find the unique municipality record matching an instance's 12-digit ARS.

    Args:
        workbook: Parsed population workbook.
        ars: 12-digit regional key (ARS) from ``instance.toml``.
        filename: Filename included in error messages.

    Returns:
        The unique matching :class:`MunicipalityPopulation`.

    Raises:
        LoadError: If the ARS is malformed or matches zero or multiple records.
    """
    try:
        ags = ars_to_ags(ars)
    except ValueError as exc:
        raise LoadError(str(exc)) from exc

    matches = [rec for rec in workbook.records if rec.ags == ags]
    if not matches:
        msg = (
            f"{filename} ({workbook.reference_date.isoformat()}): ARS {ars} "
            f"(derived 8-digit AGS {ags}) matched no record"
        )
        raise LoadError(msg)
    if len(matches) > 1:
        msg = (
            f"{filename} ({workbook.reference_date.isoformat()}): ARS {ars} "
            f"(derived 8-digit AGS {ags}) matched {len(matches)} records"
        )
        raise LoadError(msg)
    return matches[0]


def read_population_file(path: Path) -> tuple[PopulationWorkbook, str, int]:
    """Read a population workbook from disk and return ``(workbook, sha256, bytes)``.

    Args:
        path: Path to the ``.xlsx`` file.

    Returns:
        A tuple of the parsed :class:`PopulationWorkbook`, its lower-case
        SHA-256 hex digest, and its size in bytes.

    Raises:
        LoadError: If ``path`` does not exist or is not a regular file.
    """
    if not path.is_file():
        msg = f"Population file not found: {path}"
        raise LoadError(msg)
    file_bytes = path.stat().st_size
    digest = sha256_file(path)
    workbook = read_workbook(path)
    return workbook, digest, file_bytes


def _ensure_area(cur: psycopg.Cursor[Any], instance: InstanceConfig) -> int:
    area = instance.area
    existing = cur.execute(
        """
        SELECT id
        FROM core.area
        WHERE ars = %s
        ORDER BY valid_to IS NULL DESC, id ASC
        LIMIT 1
        """,
        (area.ars,),
    ).fetchone()
    if existing is not None:
        return int(existing[0])
    created = cur.execute(
        """
        INSERT INTO core.area (level, ars, name)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (area.level, area.ars, area.name),
    ).fetchone()
    if created is None:
        msg = "INSERT INTO core.area did not return an id"
        raise RuntimeError(msg)
    return int(created[0])


def _ensure_source(cur: psycopg.Cursor[Any], source: SourceConfig) -> str:
    cur.execute(
        """
        INSERT INTO core.source (id, title, publisher, address, licence, terms)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET title = EXCLUDED.title,
            publisher = EXCLUDED.publisher,
            address = EXCLUDED.address,
            licence = EXCLUDED.licence,
            terms = EXCLUDED.terms
        WHERE (
            core.source.title,
            core.source.publisher,
            core.source.address,
            core.source.licence,
            core.source.terms
        ) IS DISTINCT FROM (
            EXCLUDED.title,
            EXCLUDED.publisher,
            EXCLUDED.address,
            EXCLUDED.licence,
            EXCLUDED.terms
        )
        """,
        (source.id, source.title, source.publisher, source.address, source.licence, source.terms),
    )
    return source.id


def _ensure_document(
    cur: psycopg.Cursor[Any],
    *,
    source_id: str,
    title: str,
    official_url: str,
    filename: str,
    sha256: str,
    file_bytes: int,
    fetched_at: datetime,
) -> int:
    existing = cur.execute(
        "SELECT id FROM core.document WHERE sha256 = %s",
        (sha256,),
    ).fetchone()
    if existing is not None:
        return int(existing[0])
    created = cur.execute(
        """
        INSERT INTO core.document
            (source_id, kind, title, official_url, filename, sha256, bytes, pages, fetched_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, %s)
        RETURNING id
        """,
        (source_id, DOCUMENT_KIND, title, official_url, filename, sha256, file_bytes, fetched_at),
    ).fetchone()
    if created is None:
        msg = "INSERT INTO core.document did not return an id"
        raise RuntimeError(msg)
    return int(created[0])


def _prepare_load(
    workbook: PopulationWorkbook,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    filename: str,
    sha256: str,
    file_bytes: int,
) -> _PreparedLoad:
    if not SHA256_PATTERN.fullmatch(sha256):
        msg = f"sha256 must be 64 lower-case hex characters, got {sha256!r}"
        raise LoadError(msg)
    if isinstance(file_bytes, bool) or not isinstance(file_bytes, int) or file_bytes < 0:
        msg = f"file_bytes must be a non-negative integer, got {file_bytes!r}"
        raise LoadError(msg)
    if not filename or not filename.strip():
        msg = "filename must be a non-empty string"
        raise LoadError(msg)

    record = match_area_record(workbook, ars=instance.area.ars, filename=filename)
    official_url = source.url_for(workbook.reference_date)
    return _PreparedLoad(
        workbook=workbook,
        record=record,
        official_url=official_url,
        filename=filename.strip(),
        sha256=sha256,
        file_bytes=file_bytes,
    )


def _upsert_population(
    cur: psycopg.Cursor[Any],
    *,
    area_id: int,
    source_id: str,
    source_title: str,
    prepared: _PreparedLoad,
    fetched_at: datetime,
) -> PopulationLoadResult:
    wb = prepared.workbook
    rec = prepared.record
    doc_title = f"{source_title} ({wb.reference_date.isoformat()})"
    document_id = _ensure_document(
        cur,
        source_id=source_id,
        title=doc_title,
        official_url=prepared.official_url,
        filename=prepared.filename,
        sha256=prepared.sha256,
        file_bytes=prepared.file_bytes,
        fetched_at=fetched_at,
    )

    existing = cur.execute(
        """
        SELECT id, document_id
        FROM bevoelkerung.population
        WHERE area_id = %s AND reference_date = %s
        FOR UPDATE
        """,
        (area_id, wb.reference_date),
    ).fetchone()

    if existing is None:
        inserted = cur.execute(
            """
            INSERT INTO bevoelkerung.population
                (area_id, reference_date, residents, male, female, basis, document_id, loaded_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, now())
            RETURNING id
            """,
            (area_id, wb.reference_date, rec.total, rec.male, rec.female, wb.basis, document_id),
        ).fetchone()
        if inserted is None:
            msg = "INSERT INTO bevoelkerung.population did not return an id"
            raise RuntimeError(msg)
        row_id = int(inserted[0])
        action = "inserted"
    elif int(existing[1]) == document_id:
        row_id = int(existing[0])
        action = "unchanged"
    else:
        row_id = int(existing[0])
        cur.execute(
            """
            UPDATE bevoelkerung.population
            SET residents = %s,
                male = %s,
                female = %s,
                basis = %s,
                document_id = %s,
                loaded_at = now()
            WHERE id = %s
            """,
            (rec.total, rec.male, rec.female, wb.basis, document_id, row_id),
        )
        action = "updated"

    return PopulationLoadResult(
        row_id=row_id,
        area_id=area_id,
        source_id=source_id,
        document_id=document_id,
        reference_date=wb.reference_date,
        residents=rec.total,
        male=rec.male,
        female=rec.female,
        basis=wb.basis,
        action=action,
    )


def load_population(
    connection: psycopg.Connection[Any],
    workbook: PopulationWorkbook,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    filename: str,
    sha256: str,
    file_bytes: int,
    fetched_at: datetime | date | str,
) -> PopulationLoadResult:
    """Write one parsed population workbook into PostgreSQL as ``malenter_loader``.

    Args:
        connection: Open ``psycopg`` connection allowed to ``SET LOCAL ROLE malenter_loader``.
        workbook: Parsed population workbook.
        instance: Validated instance configuration.
        source: Validated population source declaration.
        filename: Original workbook filename.
        sha256: Lower-case 64-character hex SHA-256 of the file.
        file_bytes: File size in bytes.
        fetched_at: ISO date/timestamp, :class:`date`, or :class:`datetime`.

    Returns:
        A :class:`PopulationLoadResult` describing what was inserted, updated or unchanged.
    """
    fetched_dt = parse_fetched_at(fetched_at)
    prepared = _prepare_load(
        workbook,
        instance=instance,
        source=source,
        filename=filename,
        sha256=sha256,
        file_bytes=file_bytes,
    )

    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SET LOCAL ROLE malenter_loader")
        area_id = _ensure_area(cur, instance)
        source_id = _ensure_source(cur, source)
        return _upsert_population(
            cur,
            area_id=area_id,
            source_id=source_id,
            source_title=source.title,
            prepared=prepared,
            fetched_at=fetched_dt,
        )


def prepare_files(
    paths: Sequence[Path],
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> tuple[_PreparedLoad, ...]:
    """Read and validate one or more population workbooks before touching the database."""
    if not paths:
        msg = "At least one population workbook file is required"
        raise LoadError(msg)

    prepared_items: list[_PreparedLoad] = []
    for path in paths:
        workbook, digest, file_bytes = read_population_file(path)
        prepared_items.append(
            _prepare_load(
                workbook,
                instance=instance,
                source=source,
                filename=path.name,
                sha256=digest,
                file_bytes=file_bytes,
            )
        )
    return tuple(prepared_items)


def load_prepared(
    connection: psycopg.Connection[Any],
    prepared_items: Sequence[_PreparedLoad],
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    fetched_at: datetime | date | str,
) -> tuple[PopulationLoadResult, ...]:
    """Write already-validated population workbooks in one transaction as ``malenter_loader``."""
    if not prepared_items:
        msg = "At least one population workbook file is required"
        raise LoadError(msg)
    fetched_dt = parse_fetched_at(fetched_at)

    results: list[PopulationLoadResult] = []
    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SET LOCAL ROLE malenter_loader")
        area_id = _ensure_area(cur, instance)
        source_id = _ensure_source(cur, source)
        for prepared in prepared_items:
            results.append(
                _upsert_population(
                    cur,
                    area_id=area_id,
                    source_id=source_id,
                    source_title=source.title,
                    prepared=prepared,
                    fetched_at=fetched_dt,
                )
            )
    return tuple(results)


def load_files(
    connection: psycopg.Connection[Any],
    paths: Sequence[Path],
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    fetched_at: datetime | date | str,
) -> tuple[PopulationLoadResult, ...]:
    """Read, validate and load one or more population workbooks in one transaction.

    Every file is read and matched against the instance's area and source URL
    table before the transaction opens, so a single bad file leaves the database
    untouched.

    Args:
        connection: Open ``psycopg`` connection allowed to ``SET LOCAL ROLE malenter_loader``.
        paths: One or more ``.xlsx`` workbook paths.
        instance: Validated instance configuration.
        source: Validated population source declaration.
        fetched_at: ISO date/timestamp, :class:`date`, or :class:`datetime`.

    Returns:
        Tuple of :class:`PopulationLoadResult` in the order of ``paths``.

    Raises:
        LoadError: If ``paths`` is empty or any file fails validation.
    """
    fetched_dt = parse_fetched_at(fetched_at)
    prepared_items = prepare_files(paths, instance=instance, source=source)
    return load_prepared(
        connection,
        prepared_items,
        instance=instance,
        source=source,
        fetched_at=fetched_dt,
    )
