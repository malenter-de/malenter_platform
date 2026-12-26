"""Transactional loader for municipal organisations and statutory holdings overviews.

Runs the configured pure holdings overview reader inside :mod:`malenter.sandbox`
(never importing ``budget_pdf`` or ``haushalt`` directly), synchronises
``core.organisation`` and ``core.organisation_relation`` from the instance's
``organisations.toml``, matches every printed name to a declared organisation
(aborting the load on any unmatched name), and stores yearly facts and
recomputed printed-sum checks in ``beteiligungen.holding_fact`` and
``beteiligungen.sum_check``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg

from beteiligungen.instance import (
    HoldingsSourceConfig,
    InstanceConfig,
    OrganisationsConfig,
    load_instance_state,
    load_organisations_config,
)
from malenter.holdings_reading import HoldingsFact, HoldingsReading, HoldingsSumCheck
from malenter.intake import IntakeException
from malenter.load import (
    LoadError,
    ensure_area,
    ensure_document,
    ensure_source,
    parse_fetched_at,
    sha256_file,
    validate_file_meta,
    validate_instance_areas,
)
from malenter.organisations import (
    OrganisationError,
    match_printed_organisation,
    sync_organisations_config,
)
from malenter.sandbox import run_reader_in_sandbox

__all__ = [
    "HoldingsLoadResult",
    "PreparedHoldingsFile",
    "ResolvedHoldingFact",
    "load_holdings_reading",
    "load_prepared",
    "prepare_files",
    "prepare_holdings_file",
    "resolve_reading_organisations",
]


@dataclass(frozen=True)
class PreparedHoldingsFile:
    """Sandboxed reading plus verified file metadata ready for transactional loading."""

    path: Path
    filename: str
    sha256: str
    file_bytes: int
    official_url: str
    document_title: str
    reading: HoldingsReading


@dataclass(frozen=True)
class ResolvedHoldingFact:
    """One ``HoldingsFact`` resolved to its declared ``core.organisation`` key(s)."""

    organisation_key: str
    holder_key: str | None
    fact: HoldingsFact


@dataclass(frozen=True)
class HoldingsLoadResult:
    """Summary of one loaded holdings overview document."""

    filename: str
    document_id: int
    document_kind: str
    document_year: int
    action: str
    organisations_synced: int
    relations_synced: int
    facts_loaded: int
    sum_checks_loaded: int
    skipped_pages: tuple[tuple[int, str], ...] = ()


def resolve_reading_organisations(
    reading: HoldingsReading,
    org_config: OrganisationsConfig,
    *,
    reporting_municipality_key: str,
) -> tuple[tuple[ResolvedHoldingFact, ...], tuple[HoldingsSumCheck, ...]]:
    """Match every printed organisation name in ``reading`` to ``org_config``.

    Raises :class:`LoadError` naming every unmatched printed name, its overview
    and page/line, so no partial document is ever written to the database.
    """
    resolved: list[ResolvedHoldingFact] = []
    unmatched: list[str] = []

    for fact in reading.facts:
        if fact.is_municipality_total:
            org_key = reporting_municipality_key
            holder_key = None
        else:
            try:
                matched = match_printed_organisation(
                    org_config, fact.printed_name, fiscal_year=fact.fiscal_year
                )
            except OrganisationError:
                where = f"page {fact.page}" if fact.page is not None else f"line {fact.source_line}"
                unmatched.append(
                    f"{fact.printed_name!r} ({fact.overview}, {where}, "
                    f"year {fact.fiscal_year}, metric {fact.metric})"
                )
                continue
            org_key = matched.key
            holder_key = reporting_municipality_key if fact.holder_specific else None
        resolved.append(
            ResolvedHoldingFact(
                organisation_key=org_key,
                holder_key=holder_key,
                fact=fact,
            )
        )

    if unmatched:
        # Deduplicate while keeping order for a clear, actionable operator message
        seen_names: list[str] = []
        for entry in unmatched:
            if entry not in seen_names:
                seen_names.append(entry)
        details = "; ".join(seen_names[:10])
        suffix = f" (and {len(seen_names) - 10} more)" if len(seen_names) > 10 else ""
        msg = (
            f"Unmatched printed organisation name(s) in holdings overview "
            f"({reading.document_kind} {reading.document_year}): {details}{suffix}. "
            "Declare every organisation and its printed alias(es) in organisations.toml before loading."
        )
        raise LoadError(msg)

    return tuple(resolved), reading.sum_checks


def prepare_holdings_file(
    path: Path,
    *,
    source: HoldingsSourceConfig,
    document_kind: str,
    document_year: int,
    state: str,
    intake_exceptions: Sequence[IntakeException] = (),
) -> PreparedHoldingsFile:
    """Read one holdings PDF inside ``malenter.sandbox`` and return its neutral reading."""
    if not path.is_file():
        msg = f"Holdings document not found: {path}"
        raise LoadError(msg)
    sha256 = sha256_file(path)
    file_bytes = path.stat().st_size
    filename = validate_file_meta(path.name, sha256, file_bytes)

    doc_meta = source.documents_by_filename.get(filename)
    if source.documents_by_filename:
        if doc_meta is None:
            msg = (
                f"Holdings document {filename!r} is not declared in [[load.documents]] of "
                f"source {source.id!r}; declare it before loading."
            )
            raise LoadError(msg)
        if (doc_meta.kind is not None and doc_meta.kind != document_kind) or (
            doc_meta.year is not None and doc_meta.year != document_year
        ):
            msg = (
                f"Holdings document {filename!r} is declared as {doc_meta.kind} "
                f"{doc_meta.year} in source {source.id!r}, not {document_kind} {document_year}."
            )
            raise LoadError(msg)

    reading = run_reader_in_sandbox(
        path,
        target=source.reader_target,
        return_type=HoldingsReading,
        kind="pdf",
        kwargs={
            "document_kind": document_kind,
            "document_year": document_year,
            "state": state,
        },
        exceptions=intake_exceptions,
    )
    official_url = doc_meta.official_url if doc_meta is not None else source.address
    document_title = (
        doc_meta.title
        if doc_meta is not None
        else f"{source.title} ({document_kind} {document_year})"
    )
    return PreparedHoldingsFile(
        path=path,
        filename=filename,
        sha256=sha256,
        file_bytes=file_bytes,
        official_url=official_url,
        document_title=document_title,
        reading=reading,
    )


def prepare_files(
    paths: Sequence[Path],
    *,
    instance: InstanceConfig,
    source: HoldingsSourceConfig,
    document_kind: str,
    document_year: int,
) -> list[PreparedHoldingsFile]:
    """Prepare one or more holdings overview files through the safe-intake sandbox."""
    state = load_instance_state(instance.root)
    return [
        prepare_holdings_file(
            path,
            source=source,
            document_kind=document_kind,
            document_year=document_year,
            state=state,
            intake_exceptions=instance.intake_exceptions,
        )
        for path in paths
    ]


def _pick_org_row_id(
    ids_by_key: dict[str, list[tuple[date | None, date | None, int]]],
    key: str,
    fiscal_year: int,
) -> int:
    """Pick the ``core.organisation.id`` active for ``fiscal_year`` (or the latest period)."""
    periods = ids_by_key.get(key)
    if not periods:
        msg = f"Organisation {key!r} is missing from synced core.organisation rows."
        raise LoadError(msg)
    year_start = date(fiscal_year, 1, 1)
    year_end = date(fiscal_year, 12, 31)
    for vf, vt, oid in periods:
        if (vf is None or vf <= year_end) and (vt is None or vt >= year_start):
            return oid
    return periods[-1][2]


def _load_org_periods_by_key(
    cur: psycopg.Cursor[Any],
    *,
    owner_area_id: int,
    keys: Sequence[str],
) -> dict[str, list[tuple[date | None, date | None, int]]]:
    rows = cur.execute(
        """
        SELECT key, valid_from, valid_to, id
        FROM core.organisation
        WHERE owner_area_id = %s AND key = ANY(%s)
        ORDER BY key ASC, valid_from ASC NULLS FIRST, id ASC
        """,
        (owner_area_id, list(keys)),
    ).fetchall()
    result: dict[str, list[tuple[date | None, date | None, int]]] = {}
    for key, vf, vt, oid in rows:
        result.setdefault(str(key), []).append((vf, vt, int(oid)))
    return result


def load_holdings_reading(
    connection: psycopg.Connection[Any],
    *,
    instance: InstanceConfig,
    org_config: OrganisationsConfig,
    source: HoldingsSourceConfig,
    reading: HoldingsReading,
    filename: str,
    sha256: str,
    file_bytes: int,
    fetched_at: datetime | date | str,
    official_url: str,
    document_title: str,
    dry_run: bool = False,
) -> HoldingsLoadResult:
    """Load one :class:`HoldingsReading` transactionally under ``malenter_loader``."""
    clean_filename = validate_file_meta(filename, sha256, file_bytes)
    fetched_dt = parse_fetched_at(fetched_at)
    reporting_muni = org_config.municipality_for_ars(instance.area.ars)
    if reporting_muni is None:
        msg = (
            f"organisations.toml declares no municipality organisation with "
            f"area_ars={instance.area.ars!r}; add the reporting municipality before loading."
        )
        raise LoadError(msg)
    reporting_muni_key = reporting_muni.key

    # Resolve and validate every printed name BEFORE opening a write transaction
    resolved_facts, sum_checks = resolve_reading_organisations(
        reading, org_config, reporting_municipality_key=reporting_muni_key
    )
    if not resolved_facts and not sum_checks:
        msg = (
            f"Holdings document {clean_filename!r} ({reading.document_kind} "
            f"{reading.document_year}) yielded zero holdings facts and zero sum checks "
            f"(skipped={len(reading.skipped)} page(s)); inspect the document or remove it "
            "from the holdings source declaration."
        )
        raise LoadError(msg)

    # Refuse duplicate facts or sum checks within one document before opening a transaction
    seen_resolved_facts: set[tuple[Any, ...]] = set()
    for item in resolved_facts:
        f = item.fact
        fkey = (
            item.organisation_key,
            item.holder_key,
            f.fiscal_year,
            f.metric,
            f.basis,
            f.overview,
        )
        if fkey in seen_resolved_facts:
            loc = f"page {f.page}" if f.page is not None else f"line {f.source_line}"
            msg = (
                f"Duplicate holding fact in {clean_filename} ({reading.document_kind} "
                f"{reading.document_year}, {loc}): organisation={item.organisation_key!r}, "
                f"holder={item.holder_key!r}, year={f.fiscal_year}, metric={f.metric!r}, "
                f"basis={f.basis!r}, overview={f.overview!r}."
            )
            raise LoadError(msg)
        seen_resolved_facts.add(fkey)

    seen_reading_checks: set[tuple[str, str, str]] = set()
    for chk in sum_checks:
        ckey_r = (chk.overview, chk.check_kind, chk.subject)
        if ckey_r in seen_reading_checks:
            loc = f"page {chk.page}" if chk.page is not None else f"line {chk.source_line}"
            msg = (
                f"Duplicate sum check in {clean_filename} ({reading.document_kind} "
                f"{reading.document_year}, {loc}): overview={chk.overview!r}, "
                f"check_kind={chk.check_kind!r}, subject={chk.subject!r}."
            )
            raise LoadError(msg)
        seen_reading_checks.add(ckey_r)

    if dry_run:
        with connection.cursor() as cur:
            validate_instance_areas(cur, instance)
        return HoldingsLoadResult(
            filename=clean_filename,
            document_id=0,
            document_kind=reading.document_kind,
            document_year=reading.document_year,
            action="dry-run",
            organisations_synced=len(org_config.organisations),
            relations_synced=len(org_config.relations),
            facts_loaded=len(resolved_facts),
            sum_checks_loaded=len(sum_checks),
            skipped_pages=reading.skipped,
        )

    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SET LOCAL ROLE malenter_loader")
        validate_instance_areas(cur, instance)
        area_id = ensure_area(cur, instance.area)
        area_id_by_ars: dict[str, int] = {instance.area.ars: area_id}
        referenced_ars = sorted(
            {
                ars
                for org in org_config.organisations
                for ars in (org.area_ars, org.seat_ars)
                if ars is not None and ars not in area_id_by_ars
            }
        )
        if referenced_ars:
            area_rows = cur.execute(
                """
                SELECT ars, id
                FROM core.area
                WHERE ars = ANY(%s)
                ORDER BY valid_to IS NULL DESC, id ASC
                """,
                (referenced_ars,),
            ).fetchall()
            for ars_val, aid in area_rows:
                ars_key = str(ars_val).strip()
                if ars_key not in area_id_by_ars:
                    area_id_by_ars[ars_key] = int(aid)
        ensure_source(cur, source)
        document_id = ensure_document(
            cur,
            source_id=source.id,
            kind=reading.document_kind,
            title=document_title,
            official_url=official_url,
            filename=clean_filename,
            sha256=sha256,
            file_bytes=file_bytes,
            fetched_at=fetched_dt,
            pages=reading.pages or None,
            source_date=None,
            source_lines=reading.source_lines or None,
            dataset_id="beteiligungen",
        )

        rel_doc_filenames = sorted(
            {rel.source_document for rel in org_config.relations if rel.source_document is not None}
        )
        doc_ids_by_filename: dict[str, int] = {clean_filename: document_id}
        if rel_doc_filenames:
            doc_rows = cur.execute(
                """
                SELECT d.filename, d.id
                FROM core.document d
                WHERE d.filename = ANY(%s)
                  AND (
                      d.source_id = %s
                      OR EXISTS (
                          SELECT 1
                          FROM core.dataset_document_source ds
                          WHERE ds.document_id = d.id AND ds.source_id = %s
                      )
                      OR EXISTS (
                          SELECT 1
                          FROM beteiligungen.holding_fact f
                          WHERE f.document_id = d.id AND f.area_id = %s
                      )
                  )
                ORDER BY d.id ASC
                """,
                (rel_doc_filenames, source.id, source.id, area_id),
            ).fetchall()
            for fname, did in doc_rows:
                doc_ids_by_filename[str(fname)] = int(did)

        org_ids = sync_organisations_config(
            cur,
            org_config,
            owner_area_id=area_id,
            area_id_by_ars=area_id_by_ars,
            document_ids_by_filename=doc_ids_by_filename,
        )
        rel_count = len(org_config.relations)

        # Replace any prior facts/checks for this exact document_id so reloads are idempotent
        prev_fact_row = cur.execute(
            "SELECT COUNT(*) FROM beteiligungen.holding_fact WHERE document_id = %s",
            (document_id,),
        ).fetchone()
        prev_check_row = cur.execute(
            "SELECT COUNT(*) FROM beteiligungen.sum_check WHERE document_id = %s",
            (document_id,),
        ).fetchone()
        had_prior = (prev_fact_row is not None and int(prev_fact_row[0]) > 0) or (
            prev_check_row is not None and int(prev_check_row[0]) > 0
        )
        if had_prior:
            cur.execute(
                "DELETE FROM beteiligungen.holding_fact WHERE document_id = %s",
                (document_id,),
            )
            cur.execute(
                "DELETE FROM beteiligungen.sum_check WHERE document_id = %s",
                (document_id,),
            )

        configured_org_ids = set(org_ids.values())
        distinct_keys = sorted({k for k, _vf in org_ids})
        all_periods_by_key = _load_org_periods_by_key(
            cur, owner_area_id=area_id, keys=distinct_keys
        )
        periods_by_key = {
            key: [p for p in periods if p[2] in configured_org_ids]
            for key, periods in all_periods_by_key.items()
        }

        fact_rows: list[tuple[Any, ...]] = []
        seen_fact_keys: set[tuple[Any, ...]] = set()
        for item in resolved_facts:
            f = item.fact
            org_id = _pick_org_row_id(periods_by_key, item.organisation_key, f.fiscal_year)
            holder_id = (
                _pick_org_row_id(periods_by_key, item.holder_key, f.fiscal_year)
                if item.holder_key is not None
                else None
            )
            dedup_key = (
                document_id,
                org_id,
                holder_id,
                f.fiscal_year,
                f.metric,
                f.basis,
                f.overview,
            )
            if dedup_key in seen_fact_keys:
                msg = (
                    f"Duplicate holding fact key for {clean_filename}: "
                    f"organisation_id={org_id}, year={f.fiscal_year}, metric={f.metric!r}, "
                    f"basis={f.basis!r}, overview={f.overview!r}."
                )
                raise LoadError(msg)
            seen_fact_keys.add(dedup_key)
            fact_rows.append(
                (
                    document_id,
                    source.id,
                    reading.document_year,
                    reading.document_kind,
                    area_id,
                    org_id,
                    holder_id,
                    f.fiscal_year,
                    f.metric,
                    f.basis,
                    Decimal(f.value),
                    f.unit,
                    f.precision_eur,
                    f.overview,
                    f.printed_name,
                    f.page,
                    f.source_line,
                    f.basis_inferred,
                    f.footnote,
                )
            )

        if fact_rows:
            cur.executemany(
                """
                INSERT INTO beteiligungen.holding_fact (
                    document_id,
                    source_id,
                    document_year,
                    document_kind,
                    area_id,
                    organisation_id,
                    holder_organisation_id,
                    fiscal_year,
                    metric,
                    basis,
                    value,
                    unit,
                    precision_eur,
                    overview,
                    printed_name,
                    page,
                    source_line,
                    basis_inferred,
                    footnote
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                fact_rows,
            )

        check_rows: list[tuple[Any, ...]] = []
        seen_check_keys: set[tuple[Any, ...]] = set()
        for chk in sum_checks:
            ckey = (document_id, chk.overview, chk.check_kind, chk.subject)
            if ckey in seen_check_keys:
                msg = (
                    f"Duplicate sum check key for {clean_filename}: "
                    f"overview={chk.overview!r}, check_kind={chk.check_kind!r}, "
                    f"subject={chk.subject!r}."
                )
                raise LoadError(msg)
            seen_check_keys.add(ckey)
            check_rows.append(
                (
                    document_id,
                    area_id,
                    chk.overview,
                    chk.check_kind,
                    chk.subject,
                    chk.fiscal_year,
                    Decimal(chk.printed_value),
                    Decimal(chk.computed_value),
                    Decimal(chk.tolerance),
                    chk.status,
                    chk.page,
                    chk.source_line,
                    chk.note,
                )
            )
        if check_rows:
            cur.executemany(
                """
                INSERT INTO beteiligungen.sum_check (
                    document_id,
                    area_id,
                    overview,
                    check_kind,
                    subject,
                    fiscal_year,
                    printed_value,
                    computed_value,
                    tolerance,
                    status,
                    page,
                    source_line,
                    note
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                check_rows,
            )

    return HoldingsLoadResult(
        filename=clean_filename,
        document_id=document_id,
        document_kind=reading.document_kind,
        document_year=reading.document_year,
        action="reloaded" if had_prior else "loaded",
        organisations_synced=len(org_config.organisations),
        relations_synced=rel_count,
        facts_loaded=len(fact_rows),
        sum_checks_loaded=len(check_rows),
        skipped_pages=reading.skipped,
    )


def load_prepared(
    connection: psycopg.Connection[Any],
    prepared_files: Sequence[PreparedHoldingsFile],
    *,
    instance: InstanceConfig,
    source: HoldingsSourceConfig,
    fetched_at: datetime | date | str,
    dry_run: bool = False,
) -> list[HoldingsLoadResult]:
    """Load a sequence of :class:`PreparedHoldingsFile` objects into the database."""
    org_config = load_organisations_config(instance.root / "organisations.toml")
    return [
        load_holdings_reading(
            connection,
            instance=instance,
            org_config=org_config,
            source=source,
            reading=item.reading,
            filename=item.filename,
            sha256=item.sha256,
            file_bytes=item.file_bytes,
            fetched_at=fetched_at,
            official_url=item.official_url,
            document_title=item.document_title,
            dry_run=dry_run,
        )
        for item in prepared_files
    ]
