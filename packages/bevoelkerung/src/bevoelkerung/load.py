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

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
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
    WorkbookError,
)
from malenter.intake import IntakeException
from malenter.load import (
    ISO_DATE_PATTERN,
    SHA256_PATTERN,
    LoadError,
    ensure_area,
    ensure_document,
    ensure_source,
    parse_fetched_at,
    sha256_file,
    validate_file_meta,
)
from malenter.sandbox import run_reader_in_sandbox

__all__ = [
    "DOCUMENT_KIND",
    "ISO_DATE_PATTERN",
    "SHA256_PATTERN",
    "LoadError",
    "PopulationLoadResult",
    "load_files",
    "load_population",
    "load_prepared",
    "load_timeline",
    "match_area_record",
    "parse_fetched_at",
    "prepare_files",
    "read_population_file",
    "read_timeline_file",
    "sha256_file",
    "verify_overlap",
    "verify_timeline_area",
]

DOCUMENT_KIND = "population"
_TIMELINE_RANGE_RE = re.compile(r"\((\d{4})-(\d{4})\)\s*$")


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


def read_population_file(
    path: Path,
    *,
    intake_exceptions: Sequence[IntakeException] = (),
) -> tuple[PopulationWorkbook, str, int]:
    """Read a population workbook in the sandbox and return ``(workbook, sha256, bytes)``.

    Args:
        path: Path to the ``.xlsx`` file.
        intake_exceptions: Optional reviewed SHA-256 intake exceptions from
            ``instance.toml``.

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
    workbook = run_reader_in_sandbox(
        path,
        "bevoelkerung.reader:read_workbook",
        PopulationWorkbook,
        kind="xlsx",
        exceptions=intake_exceptions,
        error_types=(WorkbookError,),
    )
    return workbook, digest, file_bytes


def read_timeline_file(
    path: Path,
    *,
    intake_exceptions: Sequence[IntakeException] = (),
) -> tuple[PopulationTimeline, str, int]:
    """Read a population time-series CSV in the sandbox and return ``(timeline, sha256, bytes)``.

    Args:
        path: Path to the CSV file.
        intake_exceptions: Optional reviewed SHA-256 intake exceptions from
            ``instance.toml``.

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
    timeline = run_reader_in_sandbox(
        path,
        "bevoelkerung.reader:read_timeline_csv",
        PopulationTimeline,
        kind="csv",
        exceptions=intake_exceptions,
        error_types=(WorkbookError,),
    )
    return timeline, digest, file_bytes


def _prepare_load(
    workbook: PopulationWorkbook,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    filename: str,
    sha256: str,
    file_bytes: int,
) -> _PreparedLoad:
    clean_name = validate_file_meta(filename, sha256, file_bytes)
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
    clean_name = validate_file_meta(filename, sha256, file_bytes)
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


def _parse_timeline_end_year(title: str | None) -> int | None:
    """Return the end year from a timeline document title suffix ``(YYYY-YYYY)``, or None."""
    if not title:
        return None
    match = _TIMELINE_RANGE_RE.search(title.strip())
    if match is None:
        return None
    return int(match.group(2))


def _query_other_loaded_sources(
    cur: psycopg.Cursor[Any],
    *,
    area_id: int,
    source_id: str,
) -> dict[str, int | None]:
    """Return ``{source_id: max_covered_year | None}`` for other loaded population sources.

    When every loaded document of another source carries a ``(YYYY-YYYY)`` range
    suffix in ``core.document.title`` (as ``timeline_csv`` loads write), its
    ``max_covered_year`` is the latest end year. Otherwise ``None`` means the
    source's coverage end is unknown (fail-safe: covers every year).
    """
    rows = cur.execute(
        """
        SELECT DISTINCT COALESCE(ds.source_id, d.source_id) AS eff_source_id, d.title
        FROM bevoelkerung.population p
        JOIN core.document d ON d.id = p.document_id
        LEFT JOIN core.dataset_document_source ds
               ON ds.document_id = d.id AND ds.dataset_id = 'bevoelkerung'
        WHERE p.area_id = %s AND COALESCE(ds.source_id, d.source_id) <> %s
        ORDER BY eff_source_id ASC
        """,
        (area_id, source_id),
    ).fetchall()
    coverage: dict[str, int | None] = {}
    for row in rows:
        sid = str(row[0]).strip()
        end_year = _parse_timeline_end_year(None if row[1] is None else str(row[1]))
        if sid not in coverage:
            coverage[sid] = end_year
        else:
            prev = coverage[sid]
            coverage[sid] = None if prev is None or end_year is None else max(prev, end_year)
    return coverage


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
        SELECT p.reference_date, COALESCE(ds.source_id, d.source_id)
        FROM bevoelkerung.population p
        JOIN core.document d ON d.id = p.document_id
        LEFT JOIN core.dataset_document_source ds
               ON ds.document_id = d.id AND ds.dataset_id = 'bevoelkerung'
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
    """Verify stored workbook rows within the timeline span agree with the verification CSV."""
    by_date = {fig.reference_date: fig for fig in timeline.figures}
    timeline_max_date = max(by_date)
    stored_rows = cur.execute(
        """
        SELECT p.reference_date, p.residents, p.basis
        FROM bevoelkerung.population p
        JOIN core.document d ON d.id = p.document_id
        LEFT JOIN core.dataset_document_source ds
               ON ds.document_id = d.id AND ds.dataset_id = 'bevoelkerung'
        WHERE p.area_id = %s AND COALESCE(ds.source_id, d.source_id) = %s
        ORDER BY p.reference_date ASC
        """,
        (area_id, workbook_source_id),
    ).fetchall()
    for ref_date, residents, basis in stored_rows:
        if ref_date in skip_dates:
            continue
        if ref_date > timeline_max_date:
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
    other_loaded_sources: Mapping[str, int | None] | None = None,
    verified_timeline_dates: frozenset[date] = frozenset(),
) -> PopulationLoadResult:
    def _resolve_doc_id() -> int:
        cached = doc_cache.get(prepared.sha256)
        if cached is not None:
            return cached
        doc_title = f"{source_title} ({prepared.doc_title_suffix})"
        doc_id = ensure_document(
            cur,
            source_id=source_id,
            kind=DOCUMENT_KIND,
            title=doc_title,
            official_url=prepared.official_url,
            filename=prepared.filename,
            sha256=prepared.sha256,
            file_bytes=prepared.file_bytes,
            fetched_at=fetched_at,
            dataset_id="bevoelkerung",
        )
        doc_cache[prepared.sha256] = doc_id
        return doc_id

    existing = cur.execute(
        """
        SELECT
            p.id,
            p.residents,
            p.male,
            p.female,
            p.basis,
            p.document_id,
            COALESCE(ds.source_id, d.source_id)
        FROM bevoelkerung.population p
        JOIN core.document d ON d.id = p.document_id
        LEFT JOIN core.dataset_document_source ds
               ON ds.document_id = d.id AND ds.dataset_id = 'bevoelkerung'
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
        covering_other_sources = tuple(
            sid
            for sid, max_year in (other_loaded_sources or {}).items()
            if max_year is None or prepared.reference_date.year <= max_year
        )
        if (
            covering_other_sources
            and (existing_residents != prepared.residents or existing_basis != prepared.basis)
            and prepared.reference_date not in verified_timeline_dates
        ):
            others = ", ".join(repr(sid) for sid in covering_other_sources)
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
            timeline, digest, file_bytes = read_timeline_file(
                path, intake_exceptions=instance.intake_exceptions
            )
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
            workbook, digest, file_bytes = read_population_file(
                path, intake_exceptions=instance.intake_exceptions
            )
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
        area_id = ensure_area(cur, instance.area)
        source_id = ensure_source(cur, source)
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
            else {}
        )
        verified_timeline_dates: frozenset[date] = frozenset()
        if verify_timeline is not None:
            expected_area = _resolve_timeline_area_name(instance, source, tuple(other_sources))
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
            missing_incoming = sorted(batch_dates - verified_timeline_dates)
            if missing_incoming:
                listed = ", ".join(d.isoformat() for d in missing_incoming)
                tl_label = verify_timeline_name or verify_timeline.source_name or "<timeline>"
                msg = (
                    f"Verification timeline CSV ({tl_label}) does not cover incoming workbook "
                    f"reference date(s): {listed}"
                )
                raise LoadError(msg)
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
