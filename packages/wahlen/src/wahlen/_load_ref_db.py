"""Database persistence for ``wahlen.reference_*`` shared across municipalities.

Writes each :class:`wahlen.references.ReferenceTotalInput` inside the owning
election's transaction under ``SET LOCAL ROLE malenter_loader``. Reference
totals belong to ``(election_kind, election_date, round, area_id, sha256)``
rather than to a municipality, so a second municipality loading the same
archive reuses the existing current ``wahlen.reference_load`` row untouched
while another municipality on a different archive edition or file format stays
isolated.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import psycopg

from malenter.areas import store_area
from wahlen._db_read_ref import read_reference_load
from wahlen.load_source import default_reader_label
from wahlen.references import ReferenceTotalInput, load_reference_registry

_DEFAULT_REF_READER = default_reader_label("area_totals")


def _canonical_reference_payload(ref: ReferenceTotalInput) -> dict[str, Any]:
    return {
        "area_level": ref.area.level,
        "area_key": ref.area.key,
        "area_name_de": ref.area.name.de,
        "area_name_en": ref.area.name.en,
        "result_status": ref.result_status,
        "contests": [
            (
                c.contest_kind,
                c.contest_position,
                [
                    (
                        b.basis,
                        b.districts,
                        b.entitled,
                        b.entitled_with_card,
                        b.voters,
                        b.voters_with_card,
                        b.invalid,
                        b.valid,
                        [
                            (
                                o.option_position,
                                o.option_kind,
                                o.printed_name,
                                o.printed_short,
                                o.votes,
                            )
                            for o in sorted(b.options, key=lambda x: x.option_position)
                        ],
                    )
                    for b in sorted(c.bases, key=lambda x: x.basis)
                ],
            )
            for c in sorted(ref.contests, key=lambda x: (x.contest_kind, x.contest_position))
        ],
        "notes": sorted(
            (
                n.code,
                n.message,
                n.source_ref,
                n.partner_area,
                n.partner_number,
                n.amount,
                n.contest,
            )
            for n in ref.notes
        ),
    }


def same_reference_payload(existing: ReferenceTotalInput, incoming: ReferenceTotalInput) -> bool:
    """Return True when two reference inputs carry identical semantic payloads."""
    return _canonical_reference_payload(existing) == _canonical_reference_payload(incoming)


def write_references_to_db(
    cur: psycopg.Cursor[Any],
    *,
    references: Sequence[ReferenceTotalInput],
    document_id: int,
) -> tuple[int, ...]:
    """Persist ``references`` into ``wahlen.reference_*``, reusing identical current rows."""
    ref_reg = load_reference_registry()
    written_ids: list[int] = []
    for ref in references:
        ref_reader = ref.reader or _DEFAULT_REF_READER
        ref_area_id = store_area(
            cur,
            level=ref.area.level,
            key_scheme="ars",
            key=ref.area.key,
            name=ref_reg.canonical_name_for(ref.area),
        )
        current_row = cur.execute(
            """
            SELECT id, sha256, reader, result_status
            FROM wahlen.reference_load
            WHERE election_kind = %s
              AND election_date = %s
              AND round = %s
              AND area_id = %s
              AND sha256 = %s
              AND is_current
            FOR UPDATE
            """,
            (ref.election_kind, ref.election_date, ref.round, ref_area_id, ref.sha256),
        ).fetchone()
        if (
            current_row is not None
            and str(current_row[1]).strip() == ref.sha256
            and str(current_row[2]) == ref_reader
            and str(current_row[3]) == ref.result_status
        ):
            existing_id = int(current_row[0])
            existing_ref = read_reference_load(cur, reference_load_id=existing_id)
            if same_reference_payload(existing_ref, ref):
                written_ids.append(existing_id)
                continue

        ver_row = cur.execute(
            """
            SELECT COALESCE(MAX(version), 0)
            FROM wahlen.reference_load
            WHERE election_kind = %s
              AND election_date = %s
              AND round = %s
              AND area_id = %s
              AND sha256 = %s
            """,
            (ref.election_kind, ref.election_date, ref.round, ref_area_id, ref.sha256),
        ).fetchone()
        next_version = int(ver_row[0]) + 1 if ver_row is not None else 1

        cur.execute(
            """
            UPDATE wahlen.reference_load
            SET is_current = false
            WHERE election_kind = %s
              AND election_date = %s
              AND round = %s
              AND area_id = %s
              AND sha256 = %s
              AND is_current
            """,
            (ref.election_kind, ref.election_date, ref.round, ref_area_id, ref.sha256),
        )

        inserted = cur.execute(
            """
            INSERT INTO wahlen.reference_load (
                election_kind, election_date, round, area_id,
                area_level, area_key, area_name_de, area_name_en,
                document_id, source_key, sha256, version, reader,
                result_status, is_current
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true)
            RETURNING id
            """,
            (
                ref.election_kind,
                ref.election_date,
                ref.round,
                ref_area_id,
                ref.area.level,
                ref.area.key,
                ref.area.name.de,
                ref.area.name.en,
                document_id,
                ref.source_key,
                ref.sha256,
                next_version,
                ref_reader,
                ref.result_status,
            ),
        ).fetchone()
        if inserted is None:
            raise RuntimeError(
                f"INSERT INTO wahlen.reference_load failed for "
                f"{ref.election_kind}/{ref.election_date}/{ref.area.key}"
            )
        ref_load_id = int(inserted[0])

        turnout_rows: list[tuple[Any, ...]] = []
        vote_rows: list[tuple[Any, ...]] = []
        for contest in ref.contests:
            for basis in contest.bases:
                turnout_rows.append(
                    (
                        ref_load_id,
                        contest.contest_kind,
                        contest.contest_position,
                        basis.basis,
                        basis.districts,
                        basis.entitled,
                        basis.entitled_with_card,
                        basis.voters,
                        basis.voters_with_card,
                        basis.invalid,
                        basis.valid,
                    )
                )
                for opt in basis.options:
                    vote_rows.append(
                        (
                            ref_load_id,
                            contest.contest_kind,
                            contest.contest_position,
                            basis.basis,
                            opt.option_position,
                            opt.option_kind,
                            opt.printed_name,
                            opt.printed_short,
                            opt.votes,
                        )
                    )
        if turnout_rows:
            cur.executemany(
                """
                INSERT INTO wahlen.reference_turnout (
                    reference_load_id, contest_kind, contest_position, basis,
                    districts, entitled, entitled_with_card,
                    voters, voters_with_card, invalid, valid
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                turnout_rows,
            )
        if vote_rows:
            cur.executemany(
                """
                INSERT INTO wahlen.reference_vote (
                    reference_load_id, contest_kind, contest_position, basis,
                    option_position, option_kind, printed_name, printed_short,
                    votes
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                vote_rows,
            )
        if ref.notes:
            cur.executemany(
                """
                INSERT INTO wahlen.reference_note (
                    reference_load_id, position, code, message, source_ref,
                    partner_area, partner_number, amount, contest
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        ref_load_id,
                        idx,
                        n.code,
                        n.message,
                        n.source_ref,
                        n.partner_area,
                        n.partner_number,
                        n.amount,
                        n.contest,
                    )
                    for idx, n in enumerate(ref.notes, start=1)
                ],
            )
        written_ids.append(ref_load_id)
    return tuple(written_ids)


__all__ = ["same_reference_payload", "write_references_to_db"]
