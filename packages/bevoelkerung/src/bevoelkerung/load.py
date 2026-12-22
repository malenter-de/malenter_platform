"""Match parsed population files to an instance's area and load them transactionally.

Supports both quarterly municipal workbooks (``format = "workbook"``) and
regional-database historical time-series CSV exports (``format =
"timeline_csv"``). Registers ``core.area``, ``core.source`` and
``core.document`` (kind ``population``) and writes one row per ``(area_id,
reference_date)`` into ``bevoelkerung.population`` using only the privileges of
``malenter_loader``.

When two different sources cover the same reference date, the loader proves
that both agree on ``residents`` and ``basis`` (failing transactionally on any
disagreement), while keeping the workbook row (which carries ``male`` and
``female`` counts) over the timeline CSV row regardless of load order. Knows no
municipality.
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

from bevoelkerung.instance import (
    InstanceConfig,
    InstanceConfigError,
    SourceConfig,
    ars_to_ags,
    load_source,
)
from bevoelkerung.reader import (
    MunicipalityPopulation,
    PopulationTimeline,
    PopulationWorkbook,
    TimelineFigure,
    read_timeline_csv,
    read_workbook,
)

DOCUMENT_KIND = "population"
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class LoadError(ValueError):
    """Raised when a population file or its metadata cannot be loaded validly."""


@dataclass(frozen=True)
class PopulationLoadResult:
    """Summary of one loaded or verified population row for one area and reference date."""

    row_id: int
    area_id: int
    source_id: str
    document_id: int
    reference_date: date
    residents: int
    male: int | None
    female: int | None
    basis: str
    action: str  # "inserted", "updated", "unchanged", or "verified"


@dataclass(frozen=True)
class _PreparedLoad:
    reference_date: date
    residents: int
    male: int | None
    female: int | None
    basis: str
    official_url: str
    filename: str
    sha256: str
    file_bytes: int
    doc_title_suffix: str
    workbook: PopulationWorkbook | None = None
    record: MunicipalityPopulation | None = None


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


def verify_timeline_area(
    timeline: PopulationTimeline,
    *,
    expected_name: str,
    filename: str = "<timeline>",
) -> None:
    """Verify that a parsed time-series CSV names the expected municipality."""
    if timeline.area_name.casefold() != expected_name.strip().casefold():
        msg = f"{filename}: CSV names area {timeline.area_name!r}, expected {expected_name!r}"
        raise LoadError(msg)


def _assert_figures_agree(
    reference_date: date,
    *,
    left_label: str,
    left_residents: int,
    left_basis: str | None,
    right_label: str,
    right_residents: int,
    right_basis: str | None,
) -> None:
    """Fail with :class:`LoadError` when two sources disagree on residents or census basis."""
    if left_residents != right_residents or left_basis != right_basis:
        msg = (
            f"Cross-source population mismatch on {reference_date.isoformat()}: "
            f"{left_label} has {left_residents} residents ({left_basis!r}), "
            f"{right_label} has {right_residents} residents ({right_basis!r})"
        )
        raise LoadError(msg)


def verify_overlap(
    workbooks: Sequence[PopulationWorkbook],
    timeline: PopulationTimeline,
    *,
    ars: str,
    expected_area_name: str | None = None,
    timeline_filename: str | None = None,
) -> tuple[date, ...]:
    """Prove that overlapping years between workbooks and a time-series CSV agree identically.

    Args:
        workbooks: Parsed municipal population workbooks.
        timeline: Parsed regional-database time-series CSV.
        ars: 12-digit regional key of the instance's municipality.
        expected_area_name: Optional expected municipality name checked against
            ``timeline.area_name``.
        timeline_filename: Optional filename shown in error messages; defaults
            to ``timeline.source_name`` or ``"<timeline>"``.

    Returns:
        Sorted tuple of overlapping reference dates that agreed on both
        ``residents`` and ``basis``.

    Raises:
        LoadError: If the area name mismatches or any overlapping reference date
            disagrees on ``residents`` or ``basis``.
    """
    if expected_area_name is not None:
        verify_timeline_area(
            timeline,
            expected_name=expected_area_name,
            filename=timeline_filename or timeline.source_name or "<timeline>",
        )

    by_date: dict[date, TimelineFigure] = {fig.reference_date: fig for fig in timeline.figures}
    verified: list[date] = []

    for wb in sorted(workbooks, key=lambda item: item.reference_date):
        tl_fig = by_date.get(wb.reference_date)
        if tl_fig is None:
            continue
        wb_rec = match_area_record(wb, ars=ars)
        _assert_figures_agree(
            wb.reference_date,
            left_label="workbook",
            left_residents=wb_rec.total,
            left_basis=wb.basis,
            right_label="timeline CSV",
            right_residents=tl_fig.residents,
            right_basis=tl_fig.basis,
        )
        verified.append(wb.reference_date)

    return tuple(sorted(verified))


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


def read_timeline_file(path: Path) -> tuple[PopulationTimeline, str, int]:
    """Read a population time-series CSV from disk and return ``(timeline, sha256, bytes)``.

    Args:
        path: Path to the CSV file.

    Returns:
        A tuple of the parsed :class:`PopulationTimeline`, its lower-case
        SHA-256 hex digest, and its size in bytes.

    Raises:
        LoadError: If ``path`` does not exist or is not a regular file.
    """
    if not path.is_file():
        msg = f"Population file not found: {path}"
        raise LoadError(msg)
    file_bytes = path.stat().st_size
    digest = sha256_file(path)
    timeline = read_timeline_csv(path)
    return timeline, digest, file_bytes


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


def _validate_file_meta(filename: str, sha256: str, file_bytes: int) -> str:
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


def _prepare_load(
    workbook: PopulationWorkbook,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    filename: str,
    sha256: str,
    file_bytes: int,
) -> _PreparedLoad:
    clean_name = _validate_file_meta(filename, sha256, file_bytes)
    record = match_area_record(workbook, ars=instance.area.ars, filename=clean_name)
    official_url = source.url_for(workbook.reference_date)
    return _PreparedLoad(
        reference_date=workbook.reference_date,
        residents=record.total,
        male=record.male,
        female=record.female,
        basis=workbook.basis,
        official_url=official_url,
        filename=clean_name,
        sha256=sha256,
        file_bytes=file_bytes,
        doc_title_suffix=workbook.reference_date.isoformat(),
        workbook=workbook,
        record=record,
    )


def _prepare_timeline_load(
    timeline: PopulationTimeline,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    filename: str,
    sha256: str,
    file_bytes: int,
) -> tuple[_PreparedLoad, ...]:
    clean_name = _validate_file_meta(filename, sha256, file_bytes)
    expected_name = source.area_name or instance.area.name
    verify_timeline_area(timeline, expected_name=expected_name, filename=clean_name)
    official_url = source.url_for_export()
    first_year = timeline.figures[0].reference_date.year
    last_year = timeline.figures[-1].reference_date.year
    title_suffix = f"{first_year}-{last_year}"
    return tuple(
        _PreparedLoad(
            reference_date=fig.reference_date,
            residents=fig.residents,
            male=None,
            female=None,
            basis=fig.basis,
            official_url=official_url,
            filename=clean_name,
            sha256=sha256,
            file_bytes=file_bytes,
            doc_title_suffix=title_suffix,
        )
        for fig in timeline.figures
    )


def _has_sex_breakdown(male: int | None, female: int | None) -> bool:
    return male is not None and female is not None


def _resolve_required_workbook_dates(
    instance: InstanceConfig,
    source: SourceConfig,
) -> tuple[str | None, frozenset[date]]:
    if source.format != "timeline_csv" or source.workbook_source is None:
        return None, frozenset()
    wb_source = load_source(instance.root, source.workbook_source)
    if wb_source.format != "workbook":
        msg = (
            f"{source.toml_path}: workbook_source {source.workbook_source!r} "
            f"must have format 'workbook', got {wb_source.format!r}"
        )
        raise LoadError(msg)
    return wb_source.id, frozenset(wb_source.files)


def _query_other_loaded_sources(
    cur: psycopg.Cursor[Any],
    *,
    area_id: int,
    source_id: str,
) -> tuple[str, ...]:
    rows = cur.execute(
        """
        SELECT DISTINCT d.source_id
        FROM bevoelkerung.population p
        JOIN core.document d ON d.id = p.document_id
        WHERE p.area_id = %s AND d.source_id <> %s
        ORDER BY d.source_id ASC
        """,
        (area_id, source_id),
    ).fetchall()
    return tuple(str(row[0]).strip() for row in rows)


def _resolve_timeline_area_name(
    instance: InstanceConfig,
    source: SourceConfig,
    other_sources: Sequence[str],
) -> str:
    """Resolve the municipality name expected in a verification timeline CSV.

    Prefers the declared ``area_name`` of a loaded or companion ``timeline_csv``
    source before falling back to ``instance.area.name``.
    """
    for sid in other_sources:
        try:
            other_src = load_source(instance.root, sid)
        except InstanceConfigError:
            continue
        if other_src.format == "timeline_csv" and other_src.area_name is not None:
            return other_src.area_name

    sources_dir = instance.root / "sources"
    if sources_dir.is_dir():
        wb_keys = {source.id, source.toml_path.stem}
        for toml_path in sorted(sources_dir.glob("*.toml")):
            try:
                candidate = load_source(instance.root, toml_path.stem)
            except InstanceConfigError:
                continue
            if (
                candidate.format == "timeline_csv"
                and candidate.workbook_source in wb_keys
                and candidate.area_name is not None
            ):
                return candidate.area_name

    return instance.area.name


def _verify_required_workbooks_loaded(
    cur: psycopg.Cursor[Any],
    *,
    area_id: int,
    required_workbook_source_id: str,
    required_workbook_dates: frozenset[date],
) -> None:
    """Ensure every declared workbook reference date is already loaded from the workbook source."""
    rows = cur.execute(
        """
        SELECT p.reference_date, d.source_id
        FROM bevoelkerung.population p
        JOIN core.document d ON d.id = p.document_id
        WHERE p.area_id = %s
        ORDER BY p.reference_date ASC
        """,
        (area_id,),
    ).fetchall()
    stored_sources = {row[0]: str(row[1]).strip() for row in rows}

    missing = sorted(d for d in required_workbook_dates if d not in stored_sources)
    if missing:
        listed = ", ".join(d.isoformat() for d in missing)
        msg = (
            f"Reference date(s) {listed} are declared by workbook source "
            f"{required_workbook_source_id!r} but are not loaded in the database; "
            "load all declared workbooks first so both sources can be verified"
        )
        raise LoadError(msg)

    wrong_source = sorted(
        (d, stored_sources[d])
        for d in required_workbook_dates
        if stored_sources[d] != required_workbook_source_id
    )
    if wrong_source:
        details = ", ".join(f"{d.isoformat()} ({sid!r})" for d, sid in wrong_source)
        msg = (
            f"Reference date(s) declared by workbook source "
            f"{required_workbook_source_id!r} belong to another source in the database: "
            f"{details}; load the workbooks first so both sources can be verified"
        )
        raise LoadError(msg)


def _verify_stored_rows_against_timeline(
    cur: psycopg.Cursor[Any],
    *,
    area_id: int,
    workbook_source_id: str,
    timeline: PopulationTimeline,
    skip_dates: frozenset[date],
) -> None:
    """Verify every other stored workbook row agrees with the supplied verification timeline."""
    by_date = {fig.reference_date: fig for fig in timeline.figures}
    stored_rows = cur.execute(
        """
        SELECT p.reference_date, p.residents, p.basis
        FROM bevoelkerung.population p
        JOIN core.document d ON d.id = p.document_id
        WHERE p.area_id = %s AND d.source_id = %s
        ORDER BY p.reference_date ASC
        """,
        (area_id, workbook_source_id),
    ).fetchall()
    for ref_date, residents, basis in stored_rows:
        if ref_date in skip_dates:
            continue
        tl_fig = by_date.get(ref_date)
        if tl_fig is None:
            msg = (
                f"Verification timeline CSV does not cover stored workbook reference date "
                f"{ref_date.isoformat()} for source {workbook_source_id!r}"
            )
            raise LoadError(msg)
        _assert_figures_agree(
            ref_date,
            left_label="stored workbook row",
            left_residents=int(residents),
            left_basis=None if basis is None else str(basis),
            right_label="verification timeline CSV",
            right_residents=tl_fig.residents,
            right_basis=tl_fig.basis,
        )


def _upsert_population(
    cur: psycopg.Cursor[Any],
    *,
    area_id: int,
    source_id: str,
    source_title: str,
    prepared: _PreparedLoad,
    fetched_at: datetime,
    doc_cache: dict[str, int],
    other_loaded_sources: tuple[str, ...] = (),
    verified_timeline_dates: frozenset[date] = frozenset(),
) -> PopulationLoadResult:
    def _resolve_doc_id() -> int:
        cached = doc_cache.get(prepared.sha256)
        if cached is not None:
            return cached
        doc_title = f"{source_title} ({prepared.doc_title_suffix})"
        doc_id = _ensure_document(
            cur,
            source_id=source_id,
            title=doc_title,
            official_url=prepared.official_url,
            filename=prepared.filename,
            sha256=prepared.sha256,
            file_bytes=prepared.file_bytes,
            fetched_at=fetched_at,
        )
        doc_cache[prepared.sha256] = doc_id
        return doc_id

    existing = cur.execute(
        """
        SELECT p.id, p.residents, p.male, p.female, p.basis, p.document_id, d.source_id
        FROM bevoelkerung.population p
        JOIN core.document d ON d.id = p.document_id
        WHERE p.area_id = %s AND p.reference_date = %s
        FOR UPDATE OF p
        """,
        (area_id, prepared.reference_date),
    ).fetchone()

    if existing is None:
        document_id = _resolve_doc_id()
        inserted = cur.execute(
            """
            INSERT INTO bevoelkerung.population
                (area_id, reference_date, residents, male, female, basis, document_id, loaded_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, now())
            RETURNING id
            """,
            (
                area_id,
                prepared.reference_date,
                prepared.residents,
                prepared.male,
                prepared.female,
                prepared.basis,
                document_id,
            ),
        ).fetchone()
        if inserted is None:
            msg = "INSERT INTO bevoelkerung.population did not return an id"
            raise RuntimeError(msg)
        return PopulationLoadResult(
            row_id=int(inserted[0]),
            area_id=area_id,
            source_id=source_id,
            document_id=document_id,
            reference_date=prepared.reference_date,
            residents=prepared.residents,
            male=prepared.male,
            female=prepared.female,
            basis=prepared.basis,
            action="inserted",
        )

    row_id = int(existing[0])
    existing_residents = int(existing[1])
    existing_male = None if existing[2] is None else int(existing[2])
    existing_female = None if existing[3] is None else int(existing[3])
    existing_basis = None if existing[4] is None else str(existing[4])
    existing_doc_id = int(existing[5])
    existing_source_id = str(existing[6]).strip()

    if existing_source_id == source_id:
        document_id = _resolve_doc_id()
        if existing_doc_id == document_id:
            return PopulationLoadResult(
                row_id=row_id,
                area_id=area_id,
                source_id=source_id,
                document_id=document_id,
                reference_date=prepared.reference_date,
                residents=prepared.residents,
                male=prepared.male,
                female=prepared.female,
                basis=prepared.basis,
                action="unchanged",
            )
        if (
            other_loaded_sources
            and (existing_residents != prepared.residents or existing_basis != prepared.basis)
            and prepared.reference_date not in verified_timeline_dates
        ):
            others = ", ".join(repr(sid) for sid in other_loaded_sources)
            msg = (
                f"Cannot change {prepared.reference_date.isoformat()} from "
                f"{existing_residents} residents ({existing_basis!r}) to "
                f"{prepared.residents} residents ({prepared.basis!r}) for source {source_id!r} "
                f"while other population source(s) ({others}) are loaded for this area; "
                "pass an updated timeline CSV via --verify-timeline to prove both sources agree"
            )
            raise LoadError(msg)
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
            (
                prepared.residents,
                prepared.male,
                prepared.female,
                prepared.basis,
                document_id,
                row_id,
            ),
        )
        return PopulationLoadResult(
            row_id=row_id,
            area_id=area_id,
            source_id=source_id,
            document_id=document_id,
            reference_date=prepared.reference_date,
            residents=prepared.residents,
            male=prepared.male,
            female=prepared.female,
            basis=prepared.basis,
            action="updated",
        )

    # Cross-source overlap: both sources must agree identically on residents and basis.
    _assert_figures_agree(
        prepared.reference_date,
        left_label=f"existing source {existing_source_id!r}",
        left_residents=existing_residents,
        left_basis=existing_basis,
        right_label=f"incoming source {source_id!r} ({prepared.filename})",
        right_residents=prepared.residents,
        right_basis=prepared.basis,
    )

    # A workbook row (with male/female breakdown) takes precedence over a timeline CSV row.
    if _has_sex_breakdown(prepared.male, prepared.female) and not _has_sex_breakdown(
        existing_male, existing_female
    ):
        document_id = _resolve_doc_id()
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
            (
                prepared.residents,
                prepared.male,
                prepared.female,
                prepared.basis,
                document_id,
                row_id,
            ),
        )
        return PopulationLoadResult(
            row_id=row_id,
            area_id=area_id,
            source_id=source_id,
            document_id=document_id,
            reference_date=prepared.reference_date,
            residents=prepared.residents,
            male=prepared.male,
            female=prepared.female,
            basis=prepared.basis,
            action="updated",
        )

    # Otherwise keep the existing row untouched and report it as verified.
    return PopulationLoadResult(
        row_id=row_id,
        area_id=area_id,
        source_id=existing_source_id,
        document_id=existing_doc_id,
        reference_date=prepared.reference_date,
        residents=existing_residents,
        male=existing_male,
        female=existing_female,
        basis=existing_basis or prepared.basis,
        action="verified",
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
    verify_timeline: PopulationTimeline | None = None,
    verify_timeline_name: str | None = None,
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
        verify_timeline: Optional updated :class:`PopulationTimeline` required
            when a corrected workbook changes ``residents`` or ``basis`` while
            another population source is already loaded for the area.
        verify_timeline_name: Optional filename of ``verify_timeline`` for error messages.

    Returns:
        A :class:`PopulationLoadResult` describing what was inserted, updated,
        unchanged or verified.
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
    results = load_prepared(
        connection,
        (prepared,),
        instance=instance,
        source=source,
        fetched_at=fetched_dt,
        verify_timeline=verify_timeline,
        verify_timeline_name=verify_timeline_name,
    )
    return results[0]


def load_timeline(
    connection: psycopg.Connection[Any],
    timeline: PopulationTimeline,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    filename: str,
    sha256: str,
    file_bytes: int,
    fetched_at: datetime | date | str,
) -> tuple[PopulationLoadResult, ...]:
    """Write one parsed population time-series CSV into PostgreSQL as ``malenter_loader``.

    Overlapping dates already loaded from a workbook source are verified for
    identical ``residents`` and ``basis`` and left untouched; non-overlapping
    dates are inserted with ``male = NULL`` and ``female = NULL``. When
    ``source.workbook_source`` is declared, every reference date listed in that
    workbook source must already be loaded in the database so agreement is
    proven before any historical row is committed.
    """
    fetched_dt = parse_fetched_at(fetched_at)
    prepared_items = _prepare_timeline_load(
        timeline,
        instance=instance,
        source=source,
        filename=filename,
        sha256=sha256,
        file_bytes=file_bytes,
    )
    return load_prepared(
        connection,
        prepared_items,
        instance=instance,
        source=source,
        fetched_at=fetched_dt,
    )


def prepare_files(
    paths: Sequence[Path],
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> tuple[_PreparedLoad, ...]:
    """Read and validate one or more population files before touching the database."""
    if not paths:
        msg = "At least one population file is required"
        raise LoadError(msg)

    prepared_items: list[_PreparedLoad] = []
    if source.format == "timeline_csv":
        seen_dates: dict[date, str] = {}
        for path in paths:
            timeline, digest, file_bytes = read_timeline_file(path)
            batch = _prepare_timeline_load(
                timeline,
                instance=instance,
                source=source,
                filename=path.name,
                sha256=digest,
                file_bytes=file_bytes,
            )
            for item in batch:
                if item.reference_date in seen_dates:
                    msg = (
                        f"Duplicate reference date {item.reference_date.isoformat()} across "
                        f"files {seen_dates[item.reference_date]!r} and {path.name!r}"
                    )
                    raise LoadError(msg)
                seen_dates[item.reference_date] = path.name
            prepared_items.extend(batch)
    else:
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
    verify_timeline: PopulationTimeline | None = None,
    verify_timeline_name: str | None = None,
) -> tuple[PopulationLoadResult, ...]:
    """Write already-validated population rows in one transaction as ``malenter_loader``."""
    if not prepared_items:
        msg = "At least one population file is required"
        raise LoadError(msg)
    fetched_dt = parse_fetched_at(fetched_at)
    batch_dates = frozenset(item.reference_date for item in prepared_items)

    required_wb_source_id, required_wb_dates = _resolve_required_workbook_dates(instance, source)
    if required_wb_source_id is not None and required_wb_dates:
        missing_in_csv = sorted(required_wb_dates - batch_dates)
        if missing_in_csv:
            listed = ", ".join(d.isoformat() for d in missing_in_csv)
            msg = (
                f"Time-series CSV for source {source.id!r} does not cover reference date(s) "
                f"declared by workbook source {required_wb_source_id!r}: {listed}; "
                "all declared workbook years must appear in the CSV so overlap can be proven"
            )
            raise LoadError(msg)

    if verify_timeline is not None and source.format != "workbook":
        msg = "verify_timeline is only supported when loading a 'workbook' source"
        raise LoadError(msg)

    results: list[PopulationLoadResult] = []
    doc_cache: dict[str, int] = {}

    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SET LOCAL ROLE malenter_loader")
        area_id = _ensure_area(cur, instance)
        source_id = _ensure_source(cur, source)
        if required_wb_source_id is not None and required_wb_dates:
            _verify_required_workbooks_loaded(
                cur,
                area_id=area_id,
                required_workbook_source_id=required_wb_source_id,
                required_workbook_dates=required_wb_dates,
            )
        other_sources = (
            _query_other_loaded_sources(cur, area_id=area_id, source_id=source_id)
            if source.format == "workbook"
            else ()
        )
        verified_timeline_dates: frozenset[date] = frozenset()
        if verify_timeline is not None:
            expected_area = _resolve_timeline_area_name(instance, source, other_sources)
            workbooks = [item.workbook for item in prepared_items if item.workbook is not None]
            verified_timeline_dates = frozenset(
                verify_overlap(
                    workbooks,
                    verify_timeline,
                    ars=instance.area.ars,
                    expected_area_name=expected_area,
                    timeline_filename=verify_timeline_name,
                )
            )
            _verify_stored_rows_against_timeline(
                cur,
                area_id=area_id,
                workbook_source_id=source_id,
                timeline=verify_timeline,
                skip_dates=batch_dates,
            )
        for prepared in prepared_items:
            results.append(
                _upsert_population(
                    cur,
                    area_id=area_id,
                    source_id=source_id,
                    source_title=source.title,
                    prepared=prepared,
                    fetched_at=fetched_dt,
                    doc_cache=doc_cache,
                    other_loaded_sources=other_sources,
                    verified_timeline_dates=verified_timeline_dates,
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
    verify_timeline: PopulationTimeline | None = None,
    verify_timeline_name: str | None = None,
) -> tuple[PopulationLoadResult, ...]:
    """Read, validate and load one or more population files in one transaction.

    Every file is read and matched against the instance's area and source URL
    declaration before the transaction opens, so a single bad file leaves the
    database untouched.

    Args:
        connection: Open ``psycopg`` connection allowed to ``SET LOCAL ROLE malenter_loader``.
        paths: One or more ``.xlsx`` workbooks (``format = "workbook"``) or
            regional-database CSV exports (``format = "timeline_csv"``).
        instance: Validated instance configuration.
        source: Validated population source declaration.
        fetched_at: ISO date/timestamp, :class:`date`, or :class:`datetime`.
        verify_timeline: Optional updated :class:`PopulationTimeline` required
            when a corrected workbook changes ``residents`` or ``basis`` while
            another population source is already loaded for the area.
        verify_timeline_name: Optional filename of ``verify_timeline`` for error messages.

    Returns:
        Tuple of :class:`PopulationLoadResult` in prepared order.

    Raises:
        LoadError: If ``paths`` is empty or any file fails validation or
            cross-source overlap verification.
    """
    fetched_dt = parse_fetched_at(fetched_at)
    prepared_items = prepare_files(paths, instance=instance, source=source)
    return load_prepared(
        connection,
        prepared_items,
        instance=instance,
        source=source,
        fetched_at=fetched_dt,
        verify_timeline=verify_timeline,
        verify_timeline_name=verify_timeline_name,
    )
