"""Cross-source and reference check orchestration for :mod:`wahlen.load`."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import psycopg

from malenter.instance import ars_on_date
from malenter.load import LoadError
from wahlen._db_read_ref import read_references_for_election
from wahlen.checks import CheckFailureError, CheckResult, run_election_checks
from wahlen.db_read import read_load_as_election_input
from wahlen.instance import ElectionsInstanceConfig, ElectionSourceDecl
from wahlen.model import ElectionInput
from wahlen.parties import PartyMappingError
from wahlen.places import PlaceAssignmentError
from wahlen.verified_sources import merge_election_references, source_filename_label


def run_checked(
    election_input: ElectionInput,
    *,
    filename: str,
    cfg: ElectionsInstanceConfig,
) -> tuple[CheckResult, ...]:
    """Run every check on ``election_input`` and translate check failures into ``LoadError``."""
    election_ars = ars_on_date(cfg.area, election_input.election_date)
    try:
        return run_election_checks(
            election_input,
            places_config=cfg.places,
            party_registry=cfg.parties,
            accepted_checks=cfg.accepted_checks,
            state_prefix=election_ars.strip()[:2] or None,
            area_key_tried=election_ars,
            filename=filename,
        )
    except (CheckFailureError, PlaceAssignmentError, PartyMappingError) as exc:
        raise LoadError(f"{filename}: {exc}") from exc


def _stored_refs_for_load(
    cur: psycopg.Cursor[Any],
    *,
    election_input: ElectionInput,
    source_key: str,
    source_sha256: str,
    reference_error: str | None,
    cfg: ElectionsInstanceConfig,
) -> tuple[tuple[Any, ...], str | None]:
    if reference_error is not None:
        return (), reference_error
    raw_refs = read_references_for_election(
        cur,
        election_kind=election_input.kind,
        election_date=election_input.election_date,
        round_no=election_input.round,
        ars=ars_on_date(cfg.area, election_input.election_date),
        source_sha256=source_sha256,
    )
    decl_fn = next(
        (
            source_filename_label(s)
            for e in cfg.elections
            if e.slug == election_input.slug
            for s in e.sources
            if s.meta.id == source_key
        ),
        None,
    )
    refs = tuple(
        replace(
            ref,
            source_key=source_key,
            filename=decl_fn if decl_fn is not None else ref.filename,
        )
        for ref in raw_refs
    )
    return refs, None


def check_cross_sources(
    cur: psycopg.Cursor[Any],
    *,
    election_id: int,
    incoming: ElectionInput,
    source_decl: ElectionSourceDecl,
    filename: str,
    cfg: ElectionsInstanceConfig,
) -> tuple[tuple[CheckResult, ...], list[tuple[int, CheckResult]]]:
    """Run checks on ``incoming`` plus cross-source checks against stored current loads.

    Returns ``(checks_for_this_load, peer_updates)`` where ``peer_updates``
    lists ``(peer_load_id, check)`` to persist on counterpart loads once this
    load is inserted.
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

        ref_rows = cur.execute(
            """
            SELECT l.id, l.source_key, d.sha256, l.reference_error
            FROM wahlen.load l
            JOIN core.document d ON d.id = l.document_id
            WHERE l.election_id = %s
              AND l.role = 'reference'
              AND l.is_current
              AND l.source_key <> %s
            ORDER BY l.source_key ASC
            """,
            (election_id, source_key),
        ).fetchall()
        ref_ids = [int(r[0]) for r in ref_rows]

        combined = incoming
        if second_ids:
            second_inputs = tuple(
                read_load_as_election_input(cur, load_id=sid) for sid in second_ids
            )
            combined = replace(combined, second_sources=second_inputs)
        if ref_rows:
            ref_sources = [
                _stored_refs_for_load(
                    cur,
                    election_input=incoming,
                    source_key=str(r[1]),
                    source_sha256=str(r[2]).strip(),
                    reference_error=None if r[3] is None else str(r[3]),
                    cfg=cfg,
                )
                for r in ref_rows
            ]
            combined_refs, official_checks, combined_err = merge_election_references(
                incoming.references,
                incoming.reference_error,
                ref_sources,
            )
            combined = replace(
                combined,
                references=combined_refs,
                official_reference_checks=official_checks,
                reference_error=combined_err,
            )

        checks = run_checked(combined, filename=filename, cfg=cfg)
        peer_updates: list[tuple[int, CheckResult]] = []
        sec_check = next((c for c in checks if c.name == "second_source"), None)
        if sec_check is not None:
            peer_updates.extend((sid, sec_check) for sid in second_ids)
        ref_check = next((c for c in checks if c.name == "reference_official_total"), None)
        if ref_check is not None:
            peer_updates.extend((rid, ref_check) for rid in ref_ids)
        return checks, peer_updates

    if role == "reference":
        primary_row = cur.execute(
            """
            SELECT l.id, l.source_key, d.sha256, l.reference_error
            FROM wahlen.load l
            JOIN core.document d ON d.id = l.document_id
            WHERE l.election_id = %s
              AND l.role = 'primary'
              AND l.is_current
              AND l.source_key <> %s
            """,
            (election_id, source_key),
        ).fetchone()
        if primary_row is None:
            return run_checked(incoming, filename=filename, cfg=cfg), []

        primary_id = int(primary_row[0])
        primary_input = read_load_as_election_input(cur, load_id=primary_id)
        primary_refs, primary_err = _stored_refs_for_load(
            cur,
            election_input=primary_input,
            source_key=str(primary_row[1]),
            source_sha256=str(primary_row[2]).strip(),
            reference_error=None if primary_row[3] is None else str(primary_row[3]),
            cfg=cfg,
        )
        other_ref_rows = cur.execute(
            """
            SELECT l.id, l.source_key, d.sha256, l.reference_error
            FROM wahlen.load l
            JOIN core.document d ON d.id = l.document_id
            WHERE l.election_id = %s
              AND l.role = 'reference'
              AND l.is_current
              AND l.source_key <> %s
            ORDER BY l.source_key ASC
            """,
            (election_id, source_key),
        ).fetchall()
        other_ref_sources = [
            _stored_refs_for_load(
                cur,
                election_input=primary_input,
                source_key=str(r[1]),
                source_sha256=str(r[2]).strip(),
                reference_error=None if r[3] is None else str(r[3]),
                cfg=cfg,
            )
            for r in other_ref_rows
        ]
        combined_refs, official_checks, combined_err = merge_election_references(
            primary_refs,
            primary_err,
            [*other_ref_sources, (incoming.references, incoming.reference_error)],
        )
        combined_primary = replace(
            primary_input,
            references=combined_refs,
            official_reference_checks=official_checks,
            reference_error=combined_err,
        )
        combined_checks = run_checked(combined_primary, filename=filename, cfg=cfg)
        ref_check = next((c for c in combined_checks if c.name == "reference_official_total"), None)
        if ref_check is None:
            return (), []
        peer_updates = [(primary_id, ref_check), *((int(r[0]), ref_check) for r in other_ref_rows)]
        return (ref_check,), peer_updates

    # Incoming role == "second_source": check its own integrity first.
    own_checks = list(run_checked(incoming, filename=filename, cfg=cfg))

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
    combined_checks = run_checked(combined_primary, filename=filename, cfg=cfg)
    sec_check = next((c for c in combined_checks if c.name == "second_source"), None)
    if sec_check is None:
        return tuple(own_checks), []

    own_checks = [c for c in own_checks if c.name != "second_source"]
    own_checks.append(sec_check)
    return tuple(own_checks), [(primary_id, sec_check)]


__all__ = ["check_cross_sources", "run_checked"]
