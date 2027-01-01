"""File-based entry points for loading archived election files into PostgreSQL."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

import psycopg

from malenter.instance import ars_on_date
from malenter.load import LoadError
from wahlen.instance import ElectionsInstanceConfig, load_elections_instance
from wahlen.load_source import (
    load_publisher_source,
    resolve_election_file,
    resolve_election_file_all,
)
from wahlen.verified_sources import read_verified_election_source


def _load_resolved(
    connection: psycopg.Connection[Any],
    resolved: Any,
    *,
    cfg: ElectionsInstanceConfig,
    publisher_source: Any,
    fetched_at: datetime | date | str,
    reader: str | None,
    verify_sha256: bool,
) -> Any:
    from wahlen.load import load_election_input

    election_input, actual_sha, file_bytes = read_verified_election_source(
        resolved.election_decl,
        resolved.source_decl,
        file_path=resolved.file_path,
        companion_path=resolved.companion_path,
        transcription_path=resolved.transcription_path,
        ars=ars_on_date(cfg.area, resolved.election_decl.election_date),
        area_name=cfg.area.name,
        intake_exceptions=cfg.intake_exceptions,
        verify_sha256=verify_sha256,
        party_registry=cfg.parties,
    )
    return load_election_input(
        connection,
        election_input,
        cfg=cfg,
        publisher_source=publisher_source,
        source_decl=resolved.source_decl,
        filename=resolved.file_path.name,
        sha256=actual_sha,
        file_bytes=file_bytes,
        fetched_at=fetched_at,
        reader=reader,
    )


def load_election_file(
    connection: psycopg.Connection[Any],
    *,
    instance_dir: Path,
    source_id: str,
    file_path: Path,
    fetched_at: datetime | date | str,
    companion: Path | None = None,
    election_source_id: str | None = None,
    reader: str | None = None,
    verify_sha256: bool = True,
    catalogue_dir: Path | None = None,
) -> Any:
    """Read one archived election file via the shared sandbox path and load it into PostgreSQL."""
    cfg = load_elections_instance(instance_dir, catalogue_dir=catalogue_dir)
    publisher_source = load_publisher_source(instance_dir, source_id, catalogue_dir=catalogue_dir)
    resolved = resolve_election_file(
        cfg, publisher_source, file_path, companion=companion, source_id=election_source_id
    )
    return _load_resolved(
        connection,
        resolved,
        cfg=cfg,
        publisher_source=publisher_source,
        fetched_at=fetched_at,
        reader=reader,
        verify_sha256=verify_sha256,
    )


def load_election_files(
    connection: psycopg.Connection[Any],
    *,
    instance_dir: Path,
    source_id: str,
    files: Sequence[Path],
    fetched_at: datetime | date | str,
    companion: Path | None = None,
    election_source_id: str | None = None,
    reader: str | None = None,
    verify_sha256: bool = True,
    catalogue_dir: Path | None = None,
) -> tuple[Any, ...]:
    """Load one or more election files in order, each in its own transaction."""
    if not files:
        raise LoadError("At least one election file path is required")
    if companion is not None and len(files) > 1:
        raise LoadError("--companion may only be passed when loading a single file")
    if election_source_id is not None and len(files) > 1:
        raise LoadError("--election-source may only be passed when loading a single file")
    cfg = load_elections_instance(instance_dir, catalogue_dir=catalogue_dir)
    publisher_source = load_publisher_source(instance_dir, source_id, catalogue_dir=catalogue_dir)
    results = [
        _load_resolved(
            connection,
            resolved,
            cfg=cfg,
            publisher_source=publisher_source,
            fetched_at=fetched_at,
            reader=reader,
            verify_sha256=verify_sha256,
        )
        for path in files
        for resolved in resolve_election_file_all(
            cfg, publisher_source, path, companion=companion, source_id=election_source_id
        )
    ]
    return tuple(results)
