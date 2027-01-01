"""Read loaded elections back from PostgreSQL ``wahlen.*`` into ``ElectionInput``.

Reconstructs plain frozen ``ElectionInput`` structures (preserving ``None``
distinct from ``0``, absent options distinct from zero-vote rows, printed
shares, official seat tables, notes and second sources) and freezes validated
JSON answers through the exact same answer layer as :mod:`wahlen.freeze`.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

import psycopg

from election_files import ElectionKind
from malenter.areas import find_area
from malenter.freeze import (
    format_iso_utc,
    load_contract_validator,
    resolve_default_spec,
    write_frozen_answers,
)
from malenter.instance import AreaConfig, ars_on_date
from wahlen._db_read_load import read_load_as_election_input, read_single_load
from wahlen._db_read_ref import read_references_for_election
from wahlen.answers import (
    _ELECTION_KIND_ORDER,
    DEFAULT_SPEC_PATH,
    PRUNE_SUBDIR,
    build_frozen_answers,
    prepare_wahlen_data,
)
from wahlen.answers_records import (
    format_omitted_coming_notice,
    release_date_from_meta,
    split_coming_elections,
)
from wahlen.checks import CheckStatus
from wahlen.instance import load_elections_instance
from wahlen.model import (
    BilingualText,
    ElectionInput,
    ElectionNote,
    ElectionNoteKind,
    ReleaseMeta,
    SourceMeta,
)
from wahlen.verified_sources import merge_election_references, source_filename_label


@dataclass(frozen=True)
class StoredCheckRow:
    """One row read back from ``wahlen.check``."""

    name: str
    passed: bool | None
    status: CheckStatus
    accepted: bool
    accepted_reason: str | None
    note: str | None


def read_checks_from_db(
    cur: psycopg.Cursor[Any],
    *,
    load_id: int,
) -> tuple[StoredCheckRow, ...]:
    """Read all stored check outcomes for one ``wahlen.load.id``."""
    rows = cur.execute(
        """
        SELECT name, passed, status, accepted, accepted_reason, note
        FROM wahlen.check
        WHERE load_id = %s
        ORDER BY id ASC
        """,
        (load_id,),
    ).fetchall()
    return tuple(
        StoredCheckRow(
            name=str(r[0]),
            passed=None if r[1] is None else bool(r[1]),
            status=cast("CheckStatus", str(r[2])),
            accepted=bool(r[3]),
            accepted_reason=None if r[4] is None else str(r[4]),
            note=None if r[5] is None else str(r[5]),
        )
        for r in rows
    )


def read_election_inputs_from_db(
    connection: psycopg.Connection[Any],
    *,
    ars: str,
    area: AreaConfig | None = None,
    election_slugs: Sequence[str] | None = None,
    source_order: Mapping[str, Sequence[str]] | None = None,
    source_filenames: Mapping[str, str] | None = None,
    source_notes: Mapping[str, ElectionNote | BilingualText] | None = None,
    election_note_kinds: Mapping[str, ElectionNoteKind] | None = None,
) -> tuple[ElectionInput, ...]:
    """Read every current primary election (with current second sources) for ``ars``."""
    with connection.cursor() as cur:
        area_row = find_area(cur, key_scheme="ars", key=ars)
        if area_row is None:
            return ()

        effective_slugs: tuple[str, ...] | None = (
            tuple(election_slugs) if election_slugs is not None else None
        )
        if source_order is not None:
            if not source_order:
                return ()
            if effective_slugs is None:
                effective_slugs = tuple(source_order)
            else:
                effective_slugs = tuple(s for s in effective_slugs if s in source_order)
                if not effective_slugs:
                    return ()

        if effective_slugs is not None:
            elec_rows = cur.execute(
                """
                SELECT id, slug, kind, election_date, round,
                       title, title_en, note_de, note_en
                FROM wahlen.election
                WHERE area_id = %s AND slug = ANY(%s)
                ORDER BY election_date ASC, round ASC, slug ASC
                """,
                (area_row.id, list(effective_slugs)),
            ).fetchall()
        else:
            elec_rows = cur.execute(
                """
                SELECT id, slug, kind, election_date, round,
                       title, title_en, note_de, note_en
                FROM wahlen.election
                WHERE area_id = %s
                ORDER BY election_date ASC, round ASC, slug ASC
                """,
                (area_row.id,),
            ).fetchall()

        results: list[ElectionInput] = []
        for erow in elec_rows:
            elec_id = int(erow[0])
            slug = str(erow[1])
            kind = cast("ElectionKind", str(erow[2]))
            el_date = erow[3]
            round_no = int(erow[4])
            title = BilingualText(de=str(erow[5]), en=str(erow[6]))
            note_kind: ElectionNoteKind = (
                election_note_kinds.get(slug, "reading")
                if election_note_kinds is not None
                else "reading"
            )
            reader_notes = (
                (ElectionNote(de=str(erow[7]), en=str(erow[8]), kind=note_kind),)
                if erow[7] is not None and erow[8] is not None
                else ()
            )

            load_rows = cur.execute(
                """
                SELECT id, role, source_key
                FROM wahlen.load
                WHERE election_id = %s AND is_current
                ORDER BY CASE role
                    WHEN 'primary' THEN 0
                    WHEN 'second_source' THEN 1
                    ELSE 2
                END, source_key ASC
                """,
                (elec_id,),
            ).fetchall()
            primary_ids = [int(r[0]) for r in load_rows if str(r[1]) == "primary"]
            second_pairs = [
                (int(r[0]), str(r[2])) for r in load_rows if str(r[1]) == "second_source"
            ]
            ref_pairs = [(int(r[0]), str(r[2])) for r in load_rows if str(r[1]) == "reference"]
            if source_order is not None and slug in source_order:
                declared = {k: idx for idx, k in enumerate(source_order[slug])}
                second_pairs = [pair for pair in second_pairs if pair[1] in declared]
                second_pairs.sort(key=lambda pair: (declared[pair[1]], pair[1]))
                ref_pairs = [pair for pair in ref_pairs if pair[1] in declared]
                ref_pairs.sort(key=lambda pair: (declared[pair[1]], pair[1]))
            second_ids = [pair[0] for pair in second_pairs]
            ref_ids = [pair[0] for pair in ref_pairs]
            if not primary_ids:
                continue

            primary_in, primary_meta = read_single_load(
                cur,
                load_id=primary_ids[0],
                slug=slug,
                kind=kind,
                election_date=el_date,
                round_no=round_no,
                title=title,
                reader_notes=reader_notes,
            )
            if source_notes and primary_meta.id in source_notes:
                primary_meta = replace(primary_meta, note=source_notes[primary_meta.id])
            second_inputs: list[ElectionInput] = []
            second_metas: list[SourceMeta] = []
            for sid in second_ids:
                sec_in, sec_meta = read_single_load(
                    cur,
                    load_id=sid,
                    slug=slug,
                    kind=kind,
                    election_date=el_date,
                    round_no=round_no,
                    title=title,
                    reader_notes=reader_notes,
                )
                if source_notes and sec_meta.id in source_notes:
                    sec_meta = replace(sec_meta, note=source_notes[sec_meta.id])
                    sec_in = replace(sec_in, sources=(sec_meta,))
                second_inputs.append(sec_in)
                second_metas.append(sec_meta)

            def _refs_for_meta(
                meta: SourceMeta,
                err: str | None,
                *,
                _kind: ElectionKind = kind,
                _el_date: Any = el_date,
                _round_no: int = round_no,
            ) -> tuple[tuple[Any, ...], str | None]:
                if err is not None:
                    return (), err
                ref_ars = ars_on_date(area, _el_date) if area is not None else ars
                raw_refs = read_references_for_election(
                    cur,
                    election_kind=_kind,
                    election_date=_el_date,
                    round_no=_round_no,
                    ars=ref_ars,
                    source_sha256=meta.sha256,
                )
                declared_filename = (
                    source_filenames.get(meta.id) if source_filenames is not None else None
                )
                return (
                    tuple(
                        replace(
                            ref,
                            source_key=meta.id,
                            filename=(
                                declared_filename if declared_filename is not None else ref.filename
                            ),
                        )
                        for ref in raw_refs
                    ),
                    None,
                )

            primary_refs, primary_ref_err = _refs_for_meta(primary_meta, primary_in.reference_error)
            ref_metas: list[SourceMeta] = []
            ref_sources: list[tuple[tuple[Any, ...], str | None]] = []
            for rid in ref_ids:
                ref_in_holder, ref_meta = read_single_load(
                    cur,
                    load_id=rid,
                    slug=slug,
                    kind=kind,
                    election_date=el_date,
                    round_no=round_no,
                    title=title,
                    reader_notes=reader_notes,
                )
                if source_notes and ref_meta.id in source_notes:
                    ref_meta = replace(ref_meta, note=source_notes[ref_meta.id])
                ref_metas.append(ref_meta)
                ref_sources.append(_refs_for_meta(ref_meta, ref_in_holder.reference_error))

            refs, official_checks, reference_error = merge_election_references(
                primary_refs,
                primary_ref_err,
                ref_sources,
            )

            results.append(
                ElectionInput(
                    slug=primary_in.slug,
                    kind=primary_in.kind,
                    election_date=primary_in.election_date,
                    round=primary_in.round,
                    title=primary_in.title,
                    result_status=primary_in.result_status,
                    contests=primary_in.contests,
                    units=primary_in.units,
                    printed_totals=primary_in.printed_totals,
                    notes=primary_in.notes,
                    sources=(primary_meta, *second_metas, *ref_metas),
                    second_sources=tuple(second_inputs),
                    seats=primary_in.seats,
                    reader_notes=primary_in.reader_notes,
                    references=refs,
                    official_reference_checks=official_checks,
                    reference_error=reference_error,
                )
            )
        return tuple(results)


def freeze_from_db(
    connection: psycopg.Connection[Any],
    instance_dir: Path,
    out_dir: Path,
    *,
    spec_path: Path | None = None,
    release_label: str | None = None,
    released_at: str | None = None,
    catalogue_dir: Path | None = None,
) -> list[Path]:
    """Read loaded elections from PostgreSQL and write validated frozen JSON answers."""
    cfg = load_elections_instance(instance_dir, catalogue_dir=catalogue_dir)
    declared_order = {d.slug: tuple(s.meta.id for s in d.sources) for d in cfg.elections}
    declared_filenames = {
        s.meta.id: source_filename_label(s) for d in cfg.elections for s in d.sources
    }
    declared_notes = {
        s.meta.id: s.meta.note for d in cfg.elections for s in d.sources if s.meta.note is not None
    }
    declared_note_kinds = {d.slug: d.note.kind for d in cfg.elections if d.note is not None}
    inputs = read_election_inputs_from_db(
        connection,
        ars=cfg.area.ars,
        area=cfg.area,
        source_order=declared_order,
        source_filenames=declared_filenames,
        source_notes=declared_notes,
        election_note_kinds=declared_note_kinds,
    )
    if not inputs:
        raise ValueError(f"No loaded primary elections found in database for ARS {cfg.area.ars!r}")

    latest_date = max(src.retrieved_on for elec in inputs for src in elec.sources)
    label = release_label if release_label is not None else f"{latest_date.isoformat()}.1"
    timestamp = (
        format_iso_utc(released_at)
        if released_at is not None
        else f"{latest_date.isoformat()}T00:00:00Z"
    )
    release = ReleaseMeta(label=label, released_at=timestamp, licence=cfg.licence)
    data = prepare_wahlen_data(
        release=release,
        area=cfg.area,
        elections=inputs,
        places_config=cfg.places,
        party_registry=cfg.parties,
        gaps=cfg.gaps,
        accepted_checks=cfg.accepted_checks,
        coming=cfg.coming,
        council=cfg.council,
        contest_continuations=cfg.contest_continuations,
    )
    effective_spec = resolve_default_spec(spec_path, DEFAULT_SPEC_PATH)
    validator = load_contract_validator(effective_spec)
    answers = build_frozen_answers(data, votes=cfg.votes)
    written = write_frozen_answers(
        answers,
        out_dir,
        validator=validator,
        prune_subdir=PRUNE_SUBDIR,
    )
    if data.coming is not None:
        as_of = release_date_from_meta(data.release)
        _, omitted = split_coming_elections(data.coming, as_of, kind_order=_ELECTION_KIND_ORDER)
        if omitted:
            print(format_omitted_coming_notice(omitted, as_of), file=sys.stderr)
    return written


__all__ = [
    "StoredCheckRow",
    "freeze_from_db",
    "read_checks_from_db",
    "read_election_inputs_from_db",
    "read_load_as_election_input",
]
