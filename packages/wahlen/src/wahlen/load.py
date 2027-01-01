"""Transactional database loader for official election files into ``wahlen.*``.

Reads each file strictly through the shared sandboxed reading path in
:mod:`wahlen.verified_sources`, runs every check in :mod:`wahlen.checks` (including
cross-checks against an existing primary or second source in the database),
registers areas through :mod:`malenter.areas` and documents through
:mod:`malenter.load`, and commits one transaction per file as
``malenter_loader``. Knows no municipality.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import psycopg

from malenter.instance import ars_on_date
from malenter.load import (
    LoadError,
    ensure_area,
    ensure_document,
    ensure_source,
    parse_fetched_at,
    validate_file_meta,
)
from wahlen._db_read_ref import read_references_for_election
from wahlen._load_checks import check_cross_sources
from wahlen._load_db import (
    refresh_place_unit_comparability,
    refresh_unchanged_load_annotations,
    same_reading_payload,
    write_checks_to_db,
    write_load_payload,
)
from wahlen._load_files import (
    load_election_file as load_election_file,
)
from wahlen._load_files import (
    load_election_files as load_election_files,
)
from wahlen._load_meta import (
    refresh_runs_after_links,
    sync_places_to_db,
    upsert_election_to_db,
    upsert_parties_to_db,
)
from wahlen._load_ref_db import same_reference_payload, write_references_to_db
from wahlen._sources_parse import format_declaration_source
from wahlen.aggregate import active_positions_map
from wahlen.checks import CheckResult
from wahlen.db_read import read_load_as_election_input
from wahlen.instance import (
    ElectionsInstanceConfig,
    ElectionSourceDecl,
)
from wahlen.load_source import (
    PublisherSourceConfig,
    default_reader_label,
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

    decl_loc = format_declaration_source(source_decl.declared_in, cfg.root)
    fetched_utc_date = fetched_dt.astimezone(UTC).date()
    if fetched_utc_date != source_decl.meta.retrieved_on:
        raise LoadError(
            f"{clean_name}: --fetched-at resolves to UTC date {fetched_utc_date.isoformat()}, "
            f"which does not match retrieved_on {source_decl.meta.retrieved_on.isoformat()} "
            f"in {decl_loc} for {source_key!r}"
        )
    if publisher_source.publisher != source_decl.meta.publisher:
        raise LoadError(
            f"{clean_name}: publisher {publisher_source.publisher!r} in source "
            f"{publisher_source.id!r} does not match {source_decl.meta.publisher!r} in "
            f"{decl_loc} for {source_key!r}"
        )

    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SET LOCAL ROLE malenter_loader")

        muni_id = ensure_area(cur, cfg.area)
        ensure_source(cur, publisher_source)
        doc_kwargs: dict[str, Any] = {
            "source_id": publisher_source.id,
            "kind": DOCUMENT_KIND,
            "title": source_decl.meta.title,
            "official_url": source_decl.meta.official_url,
            "filename": clean_name,
            "sha256": sha256,
            "file_bytes": file_bytes,
            "fetched_at": fetched_dt,
        }
        document_id = ensure_document(cur, **doc_kwargs, validate_sha256=True)

        # Compute option party mapping & coverage before creating/updating election.
        election_ars = ars_on_date(cfg.area, election_input.election_date)
        state_prefix = election_ars.strip()[:2] or None
        try:
            active_by_contest = active_positions_map(election_input)
            scoped_parties = cfg.parties.for_election(
                election_input.kind,
                state_prefix=state_prefix,
                election_date=election_input.election_date,
            )
            option_party_map = scoped_parties.map_contests(
                election_input.contests,
                election=election_input.slug,
                active_positions=active_by_contest,
            )
            seats = extract_election_seats(
                election_input,
                option_party_map,
                state_prefix=state_prefix,
            )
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

        # Retire current loads whose source_key is no longer declared (catalogue or instance).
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
                   l.channel, l.licence, l.role, l.reference_error,
                   l.source_id, l.source_title, l.official_url, l.fetched_at
            FROM wahlen.load l
            JOIN core.document d ON d.id = l.document_id
            WHERE l.election_id = %s AND l.source_key = %s AND l.is_current
            FOR UPDATE OF l
            """,
            (election_id, source_key),
        ).fetchone()
        same_payload = False
        if (
            current_same is not None
            and str(current_same[4]) == sha256
            and str(current_same[2]) == reader_label
            and str(current_same[7]) == role
        ):
            if role == "reference":
                stored_refs = read_references_for_election(
                    cur,
                    election_kind=election_input.kind,
                    election_date=election_input.election_date,
                    round_no=election_input.round,
                    ars=election_ars,
                    source_sha256=sha256,
                )
                same_payload = len(stored_refs) == len(election_input.references) and all(
                    same_reference_payload(s_ref, in_ref)
                    for s_ref, in_ref in zip(stored_refs, election_input.references, strict=True)
                )
            else:
                same_payload = same_reading_payload(
                    read_load_as_election_input(cur, load_id=int(current_same[0])),
                    election_input,
                )
        is_unchanged = same_payload

        # Run every check before writing or refreshing any rows; a red unaccepted check rolls back.
        checks, peer_updates = check_cross_sources(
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
        party_refs = upsert_parties_to_db(
            cur,
            party_registry=cfg.parties,
            party_keys=used_party_keys,
            muni_id=muni_id,
        )
        write_references_to_db(cur, references=election_input.references, document_id=document_id)

        if is_unchanged and current_same is not None:
            existing_load_id = int(current_same[0])
            new_meta = (
                source_decl.meta.channel,
                source_decl.meta.licence,
                election_input.reference_error,
                publisher_source.id,
                source_decl.meta.title,
                source_decl.meta.official_url,
                fetched_dt,
            )
            stored_meta = (
                str(current_same[5]),
                current_same[6],
                current_same[8],
                str(current_same[9]),
                str(current_same[10]),
                str(current_same[11]),
                current_same[12],
            )
            if stored_meta != new_meta:
                cur.execute(
                    """
                    UPDATE wahlen.load
                    SET channel = %s, licence = %s, reference_error = %s,
                        source_id = %s, source_title = %s, official_url = %s, fetched_at = %s
                    WHERE id = %s
                    """,
                    (*new_meta, existing_load_id),
                )
            if role != "reference":
                refresh_unchanged_load_annotations(
                    cur,
                    load_id=existing_load_id,
                    muni_id=muni_id,
                    election_input=election_input,
                    place_ids=place_ids,
                    option_party_map=option_party_map,
                    party_refs=party_refs,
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
                election_id, municipality_id, source_id, source_title, official_url, fetched_at,
                document_id, source_key, version, reader,
                role, result_status, channel, licence, reference_error, is_current
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true)
            RETURNING id
            """,
            (
                election_id,
                muni_id,
                publisher_source.id,
                source_decl.meta.title,
                source_decl.meta.official_url,
                fetched_dt,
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

        if role != "reference":
            write_load_payload(
                cur,
                load_id=load_id,
                filename=clean_name,
                election_input=election_input,
                muni_id=muni_id,
                ars=cfg.area.ars,
                place_ids=place_ids,
                option_party_map=option_party_map,
                party_refs=party_refs,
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


__all__ = [
    "DOCUMENT_KIND",
    "ElectionLoadResult",
    "LoadError",
    "load_election_file",
    "load_election_files",
    "load_election_input",
]
