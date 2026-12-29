"""Transactional database loader for official election files into ``wahlen.*``.

Reads each file strictly through the shared sandboxed reading path in
:mod:`wahlen.freeze`, runs every check in :mod:`wahlen.checks` (including
cross-checks against an existing primary or second source in the database),
registers areas through :mod:`malenter.areas` and documents through
:mod:`malenter.load`, and commits one transaction per file as
``malenter_loader``. Knows no municipality.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import psycopg

from malenter.load import (
    LoadError,
    ensure_area,
    ensure_document,
    ensure_source,
    parse_fetched_at,
    validate_file_meta,
)
from wahlen._load_db import (
    refresh_place_unit_comparability,
    refresh_unchanged_load_annotations,
    same_reading_payload,
    write_checks_to_db,
    write_load_payload,
)
from wahlen._load_meta import (
    refresh_runs_after_links,
    sync_places_to_db,
    upsert_election_to_db,
    upsert_parties_to_db,
)
from wahlen._load_ref_db import write_references_to_db
from wahlen.aggregate import active_positions_map
from wahlen.checks import CheckFailureError, CheckResult, run_election_checks
from wahlen.db_read import read_load_as_election_input
from wahlen.freeze import read_verified_election_source
from wahlen.instance import (
    ElectionsInstanceConfig,
    ElectionSourceDecl,
    load_elections_instance,
)
from wahlen.load_source import (
    PublisherSourceConfig,
    default_reader_label,
    load_publisher_source,
    resolve_election_file,
)
from wahlen.model import ElectionInput
from wahlen.parties import PartyMappingError
from wahlen.places import PlaceAssignmentError, resolve_election_places
from wahlen.prepare import _determine_coverage
from wahlen.seats import extract_election_seats

DOCUMENT_KIND = "election_results"


@dataclass(frozen=True)
class ElectionLoadResult:
    """Summary of one election file load attempt."""

    election_slug: str
    source_key: str
    role: str
    load_id: int
    version: int
    document_id: int
    area_id: int
    action: str  # "inserted", "updated", or "unchanged"
    checks: tuple[CheckResult, ...]


def _run_checked(
    election_input: ElectionInput,
    *,
    filename: str,
    cfg: ElectionsInstanceConfig,
) -> tuple[CheckResult, ...]:
    try:
        return run_election_checks(
            election_input,
            places_config=cfg.places,
            party_registry=cfg.parties,
            accepted_checks=cfg.accepted_checks,
        )
    except (CheckFailureError, PlaceAssignmentError, PartyMappingError) as exc:
        raise LoadError(f"{filename}: {exc}") from exc


def _check_cross_sources(
    cur: psycopg.Cursor[Any],
    *,
    election_id: int,
    incoming: ElectionInput,
    source_decl: ElectionSourceDecl,
    filename: str,
    cfg: ElectionsInstanceConfig,
) -> tuple[tuple[CheckResult, ...], list[tuple[int, CheckResult]]]:
    """Run checks on ``incoming`` plus any cross-source check against stored current loads.

    Returns ``(checks_for_this_load, peer_second_source_updates)`` where
    ``peer_second_source_updates`` lists ``(peer_load_id, second_source_check)``
    to persist on the counterpart load once this load is inserted.
    """
    role = source_decl.meta.role
    source_key = source_decl.meta.id

    if role == "primary":
        second_rows = cur.execute(
            """
            SELECT id
            FROM wahlen.load
            WHERE election_id = %s
              AND role = 'second_source'
              AND is_current
              AND source_key <> %s
            ORDER BY id ASC
            """,
            (election_id, source_key),
        ).fetchall()
        second_ids = [int(r[0]) for r in second_rows]
        if not second_ids:
            return _run_checked(incoming, filename=filename, cfg=cfg), []

        second_inputs = tuple(read_load_as_election_input(cur, load_id=sid) for sid in second_ids)
        combined = replace(incoming, second_sources=second_inputs)
        checks = _run_checked(combined, filename=filename, cfg=cfg)
        sec_check = next((c for c in checks if c.name == "second_source"), None)
        peer_updates = [(sid, sec_check) for sid in second_ids] if sec_check is not None else []
        return checks, peer_updates

    # Incoming role == "second_source": check its own integrity first.
    own_checks = list(_run_checked(incoming, filename=filename, cfg=cfg))

    primary_row = cur.execute(
        """
        SELECT id
        FROM wahlen.load
        WHERE election_id = %s AND role = 'primary' AND is_current AND source_key <> %s
        """,
        (election_id, source_key),
    ).fetchone()
    if primary_row is None:
        return tuple(own_checks), []

    primary_id = int(primary_row[0])
    primary_input = read_load_as_election_input(cur, load_id=primary_id)

    # Combine with any other already-current second sources (excluding older version of self).
    other_second_rows = cur.execute(
        """
        SELECT id
        FROM wahlen.load
        WHERE election_id = %s
          AND role = 'second_source'
          AND is_current
          AND source_key <> %s
        ORDER BY id ASC
        """,
        (election_id, source_key),
    ).fetchall()
    other_seconds = [read_load_as_election_input(cur, load_id=int(r[0])) for r in other_second_rows]
    combined_primary = replace(primary_input, second_sources=(*other_seconds, incoming))
    combined_checks = _run_checked(combined_primary, filename=filename, cfg=cfg)
    sec_check = next((c for c in combined_checks if c.name == "second_source"), None)
    if sec_check is None:
        return tuple(own_checks), []

    own_checks = [c for c in own_checks if c.name != "second_source"]
    own_checks.append(sec_check)
    return tuple(own_checks), [(primary_id, sec_check)]


def load_election_input(
    connection: psycopg.Connection[Any],
    election_input: ElectionInput,
    *,
    cfg: ElectionsInstanceConfig,
    publisher_source: PublisherSourceConfig,
    source_decl: ElectionSourceDecl,
    filename: str,
    sha256: str,
    file_bytes: int,
    fetched_at: datetime | date | str,
    reader: str | None = None,
) -> ElectionLoadResult:
    """Validate, check and write one ``ElectionInput`` into PostgreSQL in one transaction.

    Runs inside ``SET LOCAL ROLE malenter_loader``. A reload that
    would store what is stored returns ``action = "unchanged"`` and adds no
    version; it refreshes the source's facts, places and checks. Any other
    reading creates ``version = max + 1`` as current and keeps all earlier
    loads untouched.
    """
    clean_name = validate_file_meta(filename, sha256, file_bytes)
    fetched_dt = parse_fetched_at(fetched_at)
    reader_label = reader if reader is not None else default_reader_label(source_decl.format)
    role = source_decl.meta.role
    source_key = source_decl.meta.id

    fetched_utc_date = fetched_dt.astimezone(UTC).date()
    if fetched_utc_date != source_decl.meta.retrieved_on:
        raise LoadError(
            f"{clean_name}: --fetched-at resolves to UTC date {fetched_utc_date.isoformat()}, "
            f"which does not match retrieved_on {source_decl.meta.retrieved_on.isoformat()} "
            f"in elections/sources.toml for {source_key!r}"
        )
    if publisher_source.publisher != source_decl.meta.publisher:
        raise LoadError(
            f"{clean_name}: publisher {publisher_source.publisher!r} in source "
            f"{publisher_source.id!r} does not match {source_decl.meta.publisher!r} in "
            f"elections/sources.toml for {source_key!r}"
        )

    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SET LOCAL ROLE malenter_loader")

        muni_id = ensure_area(cur, cfg.area)
        ensure_source(cur, publisher_source)
        document_id = ensure_document(
            cur,
            source_id=publisher_source.id,
            kind=DOCUMENT_KIND,
            title=source_decl.meta.title,
            official_url=source_decl.meta.official_url,
            filename=clean_name,
            sha256=sha256,
            file_bytes=file_bytes,
            fetched_at=fetched_dt,
            update_official_url=True,
            validate_sha256=True,
        )
        # ensure_document checks update_official_url and update_title in separate branches,
        # so follow up with update_title=True to propagate title corrections too.
        ensure_document(
            cur,
            source_id=publisher_source.id,
            kind=DOCUMENT_KIND,
            title=source_decl.meta.title,
            official_url=source_decl.meta.official_url,
            filename=clean_name,
            sha256=sha256,
            file_bytes=file_bytes,
            fetched_at=fetched_dt,
            update_title=True,
        )
        cur.execute(
            "UPDATE core.document SET fetched_at = %s WHERE id = %s",
            (fetched_dt, document_id),
        )

        # Compute option party mapping & coverage before creating/updating election.
        try:
            active_by_contest = active_positions_map(election_input)
            option_party_map = cfg.parties.for_election(election_input.kind).map_contests(
                election_input.contests,
                election=election_input.slug,
                active_positions=active_by_contest,
            )
            seats = extract_election_seats(election_input, option_party_map)
        except (PartyMappingError, ValueError) as exc:
            raise LoadError(f"{clean_name}: {exc}") from exc

        coverage = _determine_coverage(election_input, seats=seats) if role == "primary" else "none"
        election_id = upsert_election_to_db(
            cur,
            election_input=election_input,
            muni_id=muni_id,
            coverage=coverage,
            update_coverage=(role == "primary"),
        )
        prev_by_id = refresh_runs_after_links(
            cur,
            muni_id=muni_id,
            kind=election_input.kind,
            gaps=cfg.gaps,
            declared_slugs=[d.slug for d in cfg.elections],
        )
        prev_election = prev_by_id.get(election_id)

        # Retire current loads whose source_key was dropped from elections/sources.toml.
        elec_decl = next((e for e in cfg.elections if e.slug == election_input.slug), None)
        if elec_decl is not None:
            keep_keys = sorted({*(s.meta.id for s in elec_decl.sources), source_key})
            cur.execute(
                """
                UPDATE wahlen.load
                SET is_current = false
                WHERE election_id = %s AND is_current AND NOT (source_key = ANY(%s))
                """,
                (election_id, keep_keys),
            )

        # Idempotency check: same SHA-256, reader and role -> keep payload, re-check & sync metadata.
        current_same = cur.execute(
            """
            SELECT l.id, l.version, l.reader, l.document_id, d.sha256,
                   l.channel, l.licence, l.role, l.reference_error
            FROM wahlen.load l
            JOIN core.document d ON d.id = l.document_id
            WHERE l.election_id = %s AND l.source_key = %s AND l.is_current
            FOR UPDATE OF l
            """,
            (election_id, source_key),
        ).fetchone()
        is_unchanged = (
            current_same is not None
            and str(current_same[4]) == sha256
            and str(current_same[2]) == reader_label
            and str(current_same[7]) == role
            and same_reading_payload(
                read_load_as_election_input(cur, load_id=int(current_same[0])),
                election_input,
            )
        )

        # Run every check before writing or refreshing any rows; a red unaccepted check rolls back.
        checks, peer_updates = _check_cross_sources(
            cur,
            election_id=election_id,
            incoming=election_input,
            source_decl=source_decl,
            filename=clean_name,
            cfg=cfg,
        )
        try:
            resolution = resolve_election_places(election_input, cfg.places)
        except PlaceAssignmentError as exc:
            raise LoadError(f"{clean_name}: {exc}") from exc

        place_ids = sync_places_to_db(
            cur,
            muni_id=muni_id,
            ars=cfg.area.ars,
            places_config=cfg.places,
        )
        used_party_keys = {k for k in option_party_map.values() if k is not None}
        upsert_parties_to_db(cur, party_registry=cfg.parties, party_keys=used_party_keys)
        write_references_to_db(cur, references=election_input.references, document_id=document_id)

        if is_unchanged and current_same is not None:
            existing_load_id = int(current_same[0])
            if (str(current_same[5]), current_same[6], current_same[8]) != (
                source_decl.meta.channel,
                source_decl.meta.licence,
                election_input.reference_error,
            ):
                cur.execute(
                    """
                    UPDATE wahlen.load
                    SET channel = %s, licence = %s, reference_error = %s
                    WHERE id = %s
                    """,
                    (
                        source_decl.meta.channel,
                        source_decl.meta.licence,
                        election_input.reference_error,
                        existing_load_id,
                    ),
                )
            refresh_unchanged_load_annotations(
                cur,
                load_id=existing_load_id,
                election_input=election_input,
                place_ids=place_ids,
                option_party_map=option_party_map,
                resolution=resolution,
                prev_election=prev_election,
            )
            refresh_place_unit_comparability(
                cur,
                muni_id=muni_id,
                kind=election_input.kind,
                places_config=cfg.places,
                prev_by_id=prev_by_id,
            )
            write_checks_to_db(
                cur,
                load_id=existing_load_id,
                checks=checks,
                accepted_checks=cfg.accepted_checks,
                election_slug=election_input.slug,
                prune_missing=True,
            )
            for peer_id, sec_check in peer_updates:
                write_checks_to_db(
                    cur,
                    load_id=peer_id,
                    checks=(sec_check,),
                    accepted_checks=cfg.accepted_checks,
                    election_slug=election_input.slug,
                )
            return ElectionLoadResult(
                election_slug=election_input.slug,
                source_key=source_key,
                role=role,
                load_id=existing_load_id,
                version=int(current_same[1]),
                document_id=int(current_same[3]),
                area_id=muni_id,
                action="unchanged",
                checks=checks,
            )

        # Version bump & supersede prior current load while keeping earlier rows intact.
        ver_row = cur.execute(
            """
            SELECT COALESCE(MAX(version), 0)
            FROM wahlen.load
            WHERE election_id = %s AND (source_key = %s OR document_id = %s)
            """,
            (election_id, source_key, document_id),
        ).fetchone()
        next_version = int(ver_row[0]) + 1 if ver_row is not None else 1
        had_prior = current_same is not None

        if role == "primary":
            prior_prim = cur.execute(
                """
                UPDATE wahlen.load
                SET is_current = false
                WHERE election_id = %s AND (source_key = %s OR role = 'primary') AND is_current
                RETURNING id
                """,
                (election_id, source_key),
            ).fetchall()
            had_prior = had_prior or bool(prior_prim)
        else:
            cur.execute(
                """
                UPDATE wahlen.load
                SET is_current = false
                WHERE election_id = %s AND source_key = %s AND is_current
                """,
                (election_id, source_key),
            )

        load_row = cur.execute(
            """
            INSERT INTO wahlen.load (
                election_id, document_id, source_key, version, reader,
                role, result_status, channel, licence, reference_error, is_current
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true)
            RETURNING id
            """,
            (
                election_id,
                document_id,
                source_key,
                next_version,
                reader_label,
                role,
                election_input.result_status,
                source_decl.meta.channel,
                source_decl.meta.licence,
                election_input.reference_error,
            ),
        ).fetchone()
        if load_row is None:
            raise RuntimeError(f"INSERT INTO wahlen.load failed for {election_input.slug!r}")
        load_id = int(load_row[0])

        write_load_payload(
            cur,
            load_id=load_id,
            filename=clean_name,
            election_input=election_input,
            muni_id=muni_id,
            ars=cfg.area.ars,
            place_ids=place_ids,
            option_party_map=option_party_map,
            resolution=resolution,
            prev_election=prev_election,
        )
        refresh_place_unit_comparability(
            cur,
            muni_id=muni_id,
            kind=election_input.kind,
            places_config=cfg.places,
            prev_by_id=prev_by_id,
        )
        write_checks_to_db(
            cur,
            load_id=load_id,
            checks=checks,
            accepted_checks=cfg.accepted_checks,
            election_slug=election_input.slug,
        )
        for peer_id, sec_check in peer_updates:
            write_checks_to_db(
                cur,
                load_id=peer_id,
                checks=(sec_check,),
                accepted_checks=cfg.accepted_checks,
                election_slug=election_input.slug,
            )

        return ElectionLoadResult(
            election_slug=election_input.slug,
            source_key=source_key,
            role=role,
            load_id=load_id,
            version=next_version,
            document_id=document_id,
            area_id=muni_id,
            action="updated" if had_prior else "inserted",
            checks=checks,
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
) -> ElectionLoadResult:
    """Read one archived election file via the shared sandbox path and load it into PostgreSQL."""
    cfg = load_elections_instance(instance_dir)
    publisher_source = load_publisher_source(instance_dir, source_id)
    resolved = resolve_election_file(
        cfg,
        publisher_source,
        file_path,
        companion=companion,
        source_id=election_source_id,
    )
    election_input, actual_sha, file_bytes = read_verified_election_source(
        resolved.election_decl,
        resolved.source_decl,
        file_path=resolved.file_path,
        companion_path=resolved.companion_path,
        ars=cfg.area.ars,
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
) -> tuple[ElectionLoadResult, ...]:
    """Load one or more election files in order, each in its own transaction."""
    if not files:
        raise LoadError("At least one election file path is required")
    if companion is not None and len(files) > 1:
        raise LoadError("--companion may only be passed when loading a single file")
    if election_source_id is not None and len(files) > 1:
        raise LoadError("--election-source may only be passed when loading a single file")
    return tuple(
        load_election_file(
            connection,
            instance_dir=instance_dir,
            source_id=source_id,
            file_path=path,
            fetched_at=fetched_at,
            companion=companion,
            election_source_id=election_source_id,
            reader=reader,
            verify_sha256=verify_sha256,
        )
        for path in files
    )


__all__ = [
    "DOCUMENT_KIND",
    "ElectionLoadResult",
    "LoadError",
    "load_election_file",
    "load_election_files",
    "load_election_input",
]
