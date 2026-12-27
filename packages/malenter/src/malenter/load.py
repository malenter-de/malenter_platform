"""Shared loading helpers: file hashing, timestamps, and ``core.*`` upserts.

Used by dataset application packages so file SHA-256 hashing, ``fetched_at``
parsing, file metadata validation, and ``core.area`` / ``core.source`` /
``core.document`` registration exist once. Knows no municipality.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Protocol

import psycopg

from malenter.areas import build_local_key, find_area, store_area, store_area_relation
from malenter.instance import ISO_DATE_PATTERN, AreaConfig, InstanceConfig, field_error

SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class LoadError(ValueError):
    """Raised when a dataset file or its metadata cannot be loaded validly."""


class SourceMetadata(Protocol):
    """Structural interface for a source configuration stored in ``core.source``."""

    @property
    def id(self) -> str:
        """Stable source identifier."""
        ...

    @property
    def title(self) -> str:
        """Human-readable source title."""
        ...

    @property
    def publisher(self) -> str:
        """Publishing organisation."""
        ...

    @property
    def address(self) -> str:
        """Publisher landing or source address."""
        ...

    @property
    def licence(self) -> str | None:
        """Optional SPDX licence identifier."""
        ...

    @property
    def terms(self) -> str | None:
        """Optional terms-of-use note or URL."""
        ...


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


def validate_file_meta(filename: str, sha256: str, file_bytes: int) -> str:
    """Validate document filename, SHA-256 hex digest and byte size."""
    if not SHA256_PATTERN.fullmatch(sha256):
        msg = f"sha256 must be 64 lower-case hex characters, got {sha256!r}"
        raise LoadError(msg)
    if isinstance(file_bytes, bool) or not isinstance(file_bytes, int) or file_bytes < 0:
        msg = f"file_bytes must be a non-negative integer, got {file_bytes!r}"
        raise LoadError(msg)
    if not filename or not filename.strip():
        msg = "filename must be a non-empty string"
        raise LoadError(msg)
    return filename.strip()


def ensure_area(cur: psycopg.Cursor[Any], area: AreaConfig) -> int:
    """Look up ``area.ars`` in ``core.area`` or insert a new row, returning ``id``."""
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
        INSERT INTO core.area (level, key_scheme, key, ars, name)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (area.level, "ars", area.ars, area.ars, area.name),
    ).fetchone()
    if created is None:
        msg = "INSERT INTO core.area did not return an id"
        raise RuntimeError(msg)
    return int(created[0])


def validate_instance_areas(cur: psycopg.Cursor[Any], instance: InstanceConfig) -> None:
    """Verify declared ``[area]`` and ``[[area.localities]]`` do not conflict with ``core.area``.

    Read-only so ``--dry-run`` and live runs fail with the exact same
    :class:`malenter.instance.InstanceConfigError` naming ``instance.toml`` and
    the conflicting entry.
    """
    instance_toml = instance.root / "instance.toml"
    existing_muni = find_area(cur, key_scheme="ars", key=instance.area.ars)
    if existing_muni is not None and (
        existing_muni.name != instance.area.name or existing_muni.level != instance.area.level
    ):
        raise field_error(
            instance_toml,
            "area",
            (
                f"municipality {instance.area.ars!r} already exists in core.area "
                f"as {existing_muni.name!r} (level={existing_muni.level!r}), "
                f"not {instance.area.name!r} (level={instance.area.level!r})"
            ),
        )
    for loc in instance.localities:
        loc_key = build_local_key(instance.area.ars, loc.slug)
        existing_loc = find_area(cur, key_scheme="local", key=loc_key)
        if existing_loc is not None and (
            existing_loc.name != loc.name or existing_loc.level != "locality"
        ):
            raise field_error(
                instance_toml,
                f"area.localities ({loc.slug!r})",
                (
                    f"locality {loc.slug!r} ({loc_key!r}) already exists in core.area "
                    f"as {existing_loc.name!r} (level={existing_loc.level!r}), "
                    f"not {loc.name!r}"
                ),
            )


def ensure_instance_areas(cur: psycopg.Cursor[Any], instance: InstanceConfig) -> int:
    """Seed ``instance.area`` and any declared ``instance.localities`` into ``core.area*``.

    Idempotent under ``malenter_loader`` (which holds ``SELECT`` and ``INSERT``
    on ``core.area`` and ``core.area_relation``). Returns the municipality's
    ``core.area.id``.
    """
    validate_instance_areas(cur, instance)
    muni_id = ensure_area(cur, instance.area)
    for loc in instance.localities:
        loc_key = build_local_key(instance.area.ars, loc.slug)
        loc_id = store_area(
            cur,
            level="locality",
            key_scheme="local",
            key=loc_key,
            name=loc.name,
        )
        store_area_relation(
            cur,
            parent_id=muni_id,
            child_id=loc_id,
            hierarchy="administrative",
        )
    return muni_id


def ensure_source(cur: psycopg.Cursor[Any], source: SourceMetadata) -> str:
    """Insert or update ``source`` in ``core.source``, returning ``source.id``."""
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


def _record_dataset_document_source(
    cur: psycopg.Cursor[Any],
    *,
    document_id: int,
    dataset_id: str | None,
    source_id: str,
) -> None:
    if dataset_id is None:
        return
    cur.execute(
        """
        INSERT INTO core.dataset_document_source (document_id, dataset_id, source_id)
        VALUES (%s, %s, %s)
        ON CONFLICT (document_id, dataset_id) DO UPDATE
        SET source_id = EXCLUDED.source_id
        WHERE core.dataset_document_source.source_id IS DISTINCT FROM EXCLUDED.source_id
        """,
        (document_id, dataset_id, source_id),
    )


def ensure_document(
    cur: psycopg.Cursor[Any],
    *,
    source_id: str,
    kind: str,
    title: str,
    official_url: str,
    filename: str,
    sha256: str,
    file_bytes: int,
    fetched_at: datetime,
    pages: int | None = None,
    source_date: date | None = None,
    source_lines: int | None = None,
    update_title: bool = False,
    update_official_url: bool = False,
    validate_sha256: bool = False,
    dataset_id: str | None = None,
) -> int:
    """Look up or insert a document by ``sha256`` in ``core.document``, returning ``id``.

    Args:
        cur: Open ``psycopg`` cursor.
        source_id: Owning source identifier in ``core.source``.
        kind: Document kind (for example ``"population"``, ``"finance_statistics"``,
            ``"budget_plan"``).
        title: Human-readable document title.
        official_url: Publisher's official URL for this file.
        filename: Original filename without directory path.
        sha256: Lower-case 64-character hex SHA-256 digest.
        file_bytes: File size in bytes.
        fetched_at: Timezone-aware fetch timestamp.
        pages: Optional page count (``None`` writes ``NULL``).
        source_date: Optional publisher document date (written when provided or
            when ``update_title`` is enabled).
        source_lines: Optional line count for line-based source files
            (``None`` writes ``NULL``).
        update_title: When ``True``, updates an existing document's ``title``
            and ``source_date`` if they changed.
        update_official_url: When ``True``, verifies that a differing
            ``official_url`` belongs to the same ``source_id`` and updates it
            (raising :class:`LoadError` if another source owns the hash).
        validate_sha256: When ``True``, validates ``sha256`` against
            :data:`SHA256_PATTERN` before querying.
        dataset_id: Optional dataset identifier under which this document is
            being loaded. When set, records ``(document_id, dataset_id, source_id)``
            in ``core.dataset_document_source`` so each dataset's release cites
            its own source even when another dataset loaded the file first.

    Returns:
        The ``core.document.id`` primary key.
    """
    if validate_sha256 and not SHA256_PATTERN.fullmatch(sha256):
        msg = f"sha256 must be 64 lower-case hex characters, got {sha256!r}"
        raise LoadError(msg)

    if update_official_url:
        existing = cur.execute(
            "SELECT id, source_id, official_url FROM core.document WHERE sha256 = %s",
            (sha256,),
        ).fetchone()
        if existing is not None:
            existing_id, existing_source_id, existing_url = (
                int(existing[0]),
                str(existing[1]),
                str(existing[2]),
            )
            if existing_url != official_url:
                if existing_source_id != source_id:
                    msg = (
                        f"File {filename!r} (sha256={sha256}) is already registered under source "
                        f"{existing_source_id!r} with differing official_url {existing_url!r} "
                        f"(incoming {official_url!r})"
                    )
                    raise LoadError(msg)
                cur.execute(
                    "UPDATE core.document SET official_url = %s WHERE id = %s",
                    (official_url, existing_id),
                )
            _record_dataset_document_source(
                cur, document_id=existing_id, dataset_id=dataset_id, source_id=source_id
            )
            return existing_id
    elif update_title:
        existing = cur.execute(
            "SELECT id, title, source_date FROM core.document WHERE sha256 = %s",
            (sha256,),
        ).fetchone()
        if existing is not None:
            doc_id = int(existing[0])
            if len(existing) < 2 or existing[1] != title:
                cur.execute(
                    "UPDATE core.document SET title = %s WHERE id = %s",
                    (title, doc_id),
                )
            if source_date is not None and (len(existing) < 3 or existing[2] != source_date):
                cur.execute(
                    "UPDATE core.document SET source_date = %s WHERE id = %s",
                    (source_date, doc_id),
                )
            if source_lines is not None:
                cur.execute(
                    "UPDATE core.document SET source_lines = %s WHERE id = %s",
                    (source_lines, doc_id),
                )
            _record_dataset_document_source(
                cur, document_id=doc_id, dataset_id=dataset_id, source_id=source_id
            )
            return doc_id
    else:
        existing = cur.execute(
            "SELECT id FROM core.document WHERE sha256 = %s",
            (sha256,),
        ).fetchone()
        if existing is not None:
            doc_id = int(existing[0])
            _record_dataset_document_source(
                cur, document_id=doc_id, dataset_id=dataset_id, source_id=source_id
            )
            return doc_id

    if pages is None and source_date is None and source_lines is None and not update_title:
        created = cur.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, pages, fetched_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, %s)
            RETURNING id
            """,
            (source_id, kind, title, official_url, filename, sha256, file_bytes, fetched_at),
        ).fetchone()
    elif source_lines is None:
        created = cur.execute(
            """
            INSERT INTO core.document
                (
                    source_id, kind, title, official_url, filename,
                    sha256, bytes, pages, fetched_at, source_date
                )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                source_id,
                kind,
                title,
                official_url,
                filename,
                sha256,
                file_bytes,
                pages,
                fetched_at,
                source_date,
            ),
        ).fetchone()
    else:
        created = cur.execute(
            """
            INSERT INTO core.document
                (
                    source_id, kind, title, official_url, filename,
                    sha256, bytes, pages, fetched_at, source_date, source_lines
                )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                source_id,
                kind,
                title,
                official_url,
                filename,
                sha256,
                file_bytes,
                pages,
                fetched_at,
                source_date,
                source_lines,
            ),
        ).fetchone()

    if created is None:
        msg = "INSERT INTO core.document did not return an id"
        raise RuntimeError(msg)
    created_id = int(created[0])
    _record_dataset_document_source(
        cur, document_id=created_id, dataset_id=dataset_id, source_id=source_id
    )
    return created_id
