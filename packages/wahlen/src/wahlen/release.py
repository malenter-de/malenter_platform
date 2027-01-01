"""Transactional release for ``wahlen`` via :mod:`malenter.release`.

Publishes checked current election readings from ``wahlen.*`` together with the
instance's checked records (``gaps.toml``, ``coming.toml``, ``council.toml``,
``votes.toml``) into ``published.wahlen_*`` under
``SET LOCAL ROLE malenter_release``, writes the twenty-three CSVs, Parquet
files for ``turnout`` and ``votes``, ``datapackage.json``, ``LICENSE.txt``,
``manifest.json``, and validated frozen read-API answers under ``api/``
matching file-based freeze byte for byte. Knows no municipality.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, LiteralString

import psycopg

from malenter.freeze import (
    ContractValidationError,
    ContractValidator,
    format_iso_utc,
    load_contract_validator,
    resolve_default_spec,
    write_frozen_answers,
)
from malenter.instance import InstanceConfig
from malenter.release import (
    DatasetReleaseSpec,
    PreparedDatasetRelease,
    ReleaseError,
    ReleaseTableSpec,
    ensure_utc,
)
from wahlen import _release_sql as sql
from wahlen._freeze_refs import source_filename_label
from wahlen._release_extra_rows import (
    build_published_election_rows,
    insert_extra_published_rows,
)
from wahlen._release_rows import (
    PublisherLicenseSummary,
    build_council_backfilled_seat_rows,
    build_council_rows,
    build_date_rows,
    build_gap_rows,
    build_reference_rows,
    build_unit_keys,
    collect_publisher_sources,
    render_wahlen_license,
    to_published_vote_row,
    utc_date,
    verify_stored_checks_passed,
)
from wahlen._release_spec import DATASET_ID, RELEASE_EXPORTS
from wahlen._release_verify import (
    compute_active_positions_by_slug,
    filter_active_release_rows,
    verify_accepted_reasons_current,
    verify_declared_elections_loaded,
    verify_declared_sources_loaded,
    verify_declared_votes_per_voter,
    verify_loaded_matches_instance,
)
from wahlen.answers import prepare_wahlen_data
from wahlen.answers_records import format_omitted_coming_notice
from wahlen.checks import CheckFailureError
from wahlen.db_read import read_election_inputs_from_db
from wahlen.freeze import DEFAULT_SPEC_PATH, build_frozen_answers
from wahlen.instance import ElectionsInstanceConfig, load_elections_instance
from wahlen.model import BilingualText, ElectionNote, ElectionNoteKind, ReleaseMeta
from wahlen.parties import PartyMappingError
from wahlen.places import PlaceAssignmentError

_EXPORTS_BY_NAME = {exp.name: exp for exp in RELEASE_EXPORTS}


_POST_INSERT_TABLES: tuple[tuple[str, LiteralString, LiteralString], ...] = (
    ("votes", sql.INSERT_VOTE_SQL, sql.SELECT_PUB_VOTE_SQL),
    ("seats", sql.INSERT_SEAT_SQL, sql.SELECT_PUB_SEAT_SQL),
    ("gaps", sql.INSERT_GAP_SQL, sql.SELECT_PUB_GAP_SQL),
    ("dates", sql.INSERT_DATE_SQL, sql.SELECT_PUB_DATE_SQL),
    ("council", sql.INSERT_COUNCIL_SQL, sql.SELECT_PUB_COUNCIL_SQL),
)
_TAIL_EMPTY_TABLES: tuple[tuple[str, LiteralString, LiteralString], ...] = (
    ("reference_turnout", sql.INSERT_REFERENCE_TURNOUT_SQL, sql.SELECT_PUB_REFERENCE_TURNOUT_SQL),
    ("references", sql.INSERT_REFERENCE_SQL, sql.SELECT_PUB_REFERENCE_SQL),
    ("direct_votes", sql.INSERT_DIRECT_VOTE_SQL, sql.SELECT_PUB_DIRECT_VOTE_SQL),
    (
        "direct_vote_options",
        sql.INSERT_DIRECT_VOTE_OPTION_SQL,
        sql.SELECT_PUB_DIRECT_VOTE_OPTION_SQL,
    ),
    (
        "direct_vote_results",
        sql.INSERT_DIRECT_VOTE_RESULT_SQL,
        sql.SELECT_PUB_DIRECT_VOTE_RESULT_SQL,
    ),
    ("direct_vote_counts", sql.INSERT_DIRECT_VOTE_COUNT_SQL, sql.SELECT_PUB_DIRECT_VOTE_COUNT_SQL),
    ("direct_vote_rules", sql.INSERT_DIRECT_VOTE_RULE_SQL, sql.SELECT_PUB_DIRECT_VOTE_RULE_SQL),
    ("council_earlier", sql.INSERT_COUNCIL_EARLIER_SQL, sql.SELECT_PUB_COUNCIL_EARLIER_SQL),
    ("council_changes", sql.INSERT_COUNCIL_CHANGE_SQL, sql.SELECT_PUB_COUNCIL_CHANGE_SQL),
    ("council_elsewhere", sql.INSERT_COUNCIL_ELSEWHERE_SQL, sql.SELECT_PUB_COUNCIL_ELSEWHERE_SQL),
    ("election_notes", sql.INSERT_ELECTION_NOTE_SQL, sql.SELECT_PUB_ELECTION_NOTE_SQL),
)


def _empty_table_spec(
    name: str,
    insert_sql: LiteralString,
    select_pub_sql: LiteralString,
) -> ReleaseTableSpec:
    return ReleaseTableSpec(
        export=_EXPORTS_BY_NAME[name],
        select_loaded_sql=sql.EMPTY_SELECT_SQL,
        insert_published_sql=insert_sql,
        select_published_sql=select_pub_sql,
        to_published_row=lambda rid, r: (rid, *r),
        select_loaded_params=lambda _inst, _pre: (),
    )


def _insert_if_any(
    cur: psycopg.Cursor[Any],
    insert_sql: LiteralString,
    rows: Sequence[Sequence[Any]],
) -> None:
    if rows:
        cur.executemany(insert_sql, rows)


@dataclass(frozen=True)
class WahlenReleaseResult:
    """Summary of one transactional ``wahlen`` release run."""

    release_id: int
    label: str
    released_at: datetime
    released_by: str
    licence: str
    ars: str
    area_name: str
    row_counts: Mapping[str, int]
    api_files: int
    publishers: tuple[PublisherLicenseSummary, ...]
    note: str | None
    out_dir: Path | None


@dataclass
class _WahlenPreState:
    cfg: ElectionsInstanceConfig
    declared_slugs: list[str]
    declared_place_slugs: list[str]
    declared_source_keys: list[str]
    declared_order: dict[str, tuple[str, ...]]
    source_notes: dict[str, ElectionNote | BilingualText]
    election_note_kinds: dict[str, ElectionNoteKind]
    validator: ContractValidator
    unit_keys: dict[int, str] = field(default_factory=dict)
    answers: tuple[tuple[str, str, Mapping[str, Any]], ...] = ()
    api_file_count: int = 0
    omitted_coming_notice: str | None = None


def _build_release_spec(
    *,
    spec_path: Path | None,
    catalogue_dir: Path | None = None,
) -> tuple[
    DatasetReleaseSpec[_WahlenPreState, tuple[PublisherLicenseSummary, ...], WahlenReleaseResult],
    list[_WahlenPreState],
]:
    state_box: list[_WahlenPreState] = []

    def before_transaction(instance: InstanceConfig) -> _WahlenPreState:
        cfg = load_elections_instance(instance.root, catalogue_dir=catalogue_dir)
        effective_spec = resolve_default_spec(spec_path, DEFAULT_SPEC_PATH)
        validator = load_contract_validator(effective_spec)
        slugs = [d.slug for d in cfg.elections]
        place_slugs = [p.slug for p in cfg.places.places]
        source_keys = [s.meta.id for d in cfg.elections for s in d.sources]
        order_map = {d.slug: tuple(s.meta.id for s in d.sources) for d in cfg.elections}
        source_notes = {
            s.meta.id: s.meta.note
            for d in cfg.elections
            for s in d.sources
            if s.meta.note is not None
        }
        election_note_kinds = {d.slug: d.note.kind for d in cfg.elections if d.note is not None}
        pre = _WahlenPreState(
            cfg=cfg,
            declared_slugs=slugs,
            declared_place_slugs=place_slugs,
            declared_source_keys=source_keys,
            declared_order=order_map,
            source_notes=source_notes,
            election_note_kinds=election_note_kinds,
            validator=validator,
        )
        state_box.clear()
        state_box.append(pre)
        return pre

    def prepare(
        loaded_by_table: Mapping[str, Sequence[Sequence[Any]]],
        pre_state: _WahlenPreState | None,
    ) -> PreparedDatasetRelease[tuple[PublisherLicenseSummary, ...]]:
        assert pre_state is not None
        verify_declared_sources_loaded(
            cfg=pre_state.cfg,
            loaded_sources=loaded_by_table["sources"],
            catalogue_dir=catalogue_dir,
        )
        verify_stored_checks_passed(loaded_by_table["checks"])
        verify_accepted_reasons_current(cfg=pre_state.cfg, check_rows=loaded_by_table["checks"])
        source_rows, publishers = collect_publisher_sources(loaded_by_table["sources"])
        pre_state.unit_keys = build_unit_keys(loaded_by_table["units"])
        return PreparedDatasetRelease(
            source_rows=source_rows,
            manifest_extra={"sources": [pub.to_manifest_dict() for pub in publishers]},
            context=publishers,
        )

    def after_insert(
        cur: psycopg.Cursor[Any],
        release_id: int,
        loaded_by_table: Mapping[str, Sequence[Sequence[Any]]],
        pre_state: _WahlenPreState | None,
    ) -> None:
        assert pre_state is not None
        rel_row = cur.execute(
            "SELECT label, released_at, licence FROM published.release WHERE release_id = %s",
            (release_id,),
        ).fetchone()
        if rel_row is None:
            raise ReleaseError(f"published.release row missing for release_id={release_id}")
        label = str(rel_row[0])
        rel_at = ensure_utc(rel_row[1])
        licence = str(rel_row[2])
        as_of_date = rel_at.date()
        cfg = pre_state.cfg
        ars = cfg.area.ars

        q_params = (ars, pre_state.declared_slugs)
        raw_elections = cur.execute(sql.SELECT_LOADED_ELECTIONS_SQL, q_params).fetchall()
        if not raw_elections:
            raise ReleaseError(
                f"No loaded primary elections found for area {ars} ({cfg.area.name}); "
                "load election files before releasing."
            )
        verify_declared_elections_loaded(cfg=cfg, loaded_elections=raw_elections)

        _insert_if_any(cur, sql.INSERT_GAP_SQL, build_gap_rows(release_id, ars, cfg.gaps))

        date_rows, omitted = build_date_rows(release_id, ars, cfg.coming, as_of=as_of_date)
        _insert_if_any(cur, sql.INSERT_DATE_SQL, date_rows)
        if omitted:
            pre_state.omitted_coming_notice = format_omitted_coming_notice(omitted, as_of_date)

        _insert_if_any(
            cur, sql.INSERT_COUNCIL_SQL, build_council_rows(release_id, ars, cfg.council)
        )

        declared_filenames = {
            s.meta.id: source_filename_label(s) for d in cfg.elections for s in d.sources
        }
        inputs = read_election_inputs_from_db(
            cur.connection,
            ars=ars,
            area=cfg.area,
            source_order=pre_state.declared_order,
            source_filenames=declared_filenames,
            source_notes=pre_state.source_notes,
            election_note_kinds=pre_state.election_note_kinds,
        )
        if not inputs:
            raise ReleaseError(f"No loaded primary elections found in database for ARS {ars!r}.")

        verify_declared_votes_per_voter(cfg=cfg, inputs=inputs)

        active_by_slug = compute_active_positions_by_slug(inputs)
        raw_options = cur.execute(sql.SELECT_LOADED_OPTIONS_SQL, q_params).fetchall()
        raw_votes = cur.execute(sql.SELECT_LOADED_VOTES_SQL, q_params).fetchall()
        raw_seats = cur.execute(sql.SELECT_LOADED_SEATS_SQL, q_params).fetchall()
        active_options, active_votes, active_seats = filter_active_release_rows(
            active_by_slug=active_by_slug,
            options_rows=raw_options,
            votes_rows=raw_votes,
            seats_rows=raw_seats,
        )
        if not active_options:
            raise ReleaseError(f"No active ballot options found for area {ars}; cannot release.")

        verify_loaded_matches_instance(
            cfg=cfg,
            inputs=inputs,
            loaded_by_table={
                **loaded_by_table,
                "elections": raw_elections,
                "options": active_options,
            },
            active_by_slug=active_by_slug,
        )

        release_meta = ReleaseMeta(
            label=label,
            released_at=format_iso_utc(rel_at),
            licence=licence,
        )
        try:
            prepared_data = prepare_wahlen_data(
                release=release_meta,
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
            answers = build_frozen_answers(prepared_data, votes=cfg.votes)
            for op_id, address, payload in answers:
                pre_state.validator.validate(op_id, address, payload)
        except (
            CheckFailureError,
            ContractValidationError,
            PartyMappingError,
            PlaceAssignmentError,
            ValueError,
        ) as exc:
            raise ReleaseError(str(exc)) from exc

        pre_state.answers = tuple(answers)
        pre_state.api_file_count = len(answers)

        cur.executemany(
            sql.INSERT_ELECTION_SQL,
            build_published_election_rows(release_id, raw_elections, prepared_data),
        )
        cur.executemany(
            sql.INSERT_OPTION_SQL,
            [(release_id, str(r[0]).strip(), *r[1:]) for r in active_options],
        )
        _insert_if_any(
            cur,
            sql.INSERT_VOTE_SQL,
            [to_published_vote_row(release_id, r, pre_state.unit_keys) for r in active_votes],
        )
        seat_insert_rows = [
            (
                release_id,
                str(r[1]).strip(),
                str(r[2]),
                str(r[3]),
                int(r[4]),
                int(r[5]),
                _opt_unit_key(r[0]),
                *r[6:12],
                None,
            )
            for r in active_seats
        ]
        seat_insert_rows.extend(
            build_council_backfilled_seat_rows(
                release_id,
                ars,
                prepared_data,
                active_options,
                frozenset(str(r[2]) for r in active_seats),
            )
        )
        _insert_if_any(cur, sql.INSERT_SEAT_SQL, seat_insert_rows)

        ref_turnout_rows, ref_opt_rows = build_reference_rows(release_id, prepared_data)
        _insert_if_any(cur, sql.INSERT_REFERENCE_TURNOUT_SQL, ref_turnout_rows)
        _insert_if_any(cur, sql.INSERT_REFERENCE_SQL, ref_opt_rows)
        insert_extra_published_rows(
            cur,
            release_id=release_id,
            ars=ars,
            prepared_data=prepared_data,
            votes=cfg.votes,
        )

    def after_stage(staging_dir: Path, pre_state: _WahlenPreState | None) -> None:
        assert pre_state is not None
        write_frozen_answers(
            pre_state.answers,
            staging_dir / "api",
            validator=pre_state.validator,
        )

    def _unit_key(uid: Any) -> str:
        return state_box[0].unit_keys[int(uid)]

    def _opt_unit_key(uid: Any) -> str | None:
        return None if uid is None else state_box[0].unit_keys[int(uid)]

    def _source_note(source_id: str) -> tuple[str | None, str | None]:
        note = state_box[0].source_notes.get(source_id)
        return (None, None) if note is None else (note.de, note.en)

    tables = (
        _empty_table_spec("elections", sql.INSERT_ELECTION_SQL, sql.SELECT_PUB_ELECTION_SQL),
        _empty_table_spec("options", sql.INSERT_OPTION_SQL, sql.SELECT_PUB_OPTION_SQL),
        ReleaseTableSpec(
            export=_EXPORTS_BY_NAME["places"],
            select_loaded_sql=sql.SELECT_LOADED_PLACES_SQL,
            insert_published_sql=sql.INSERT_PLACE_SQL,
            select_published_sql=sql.SELECT_PUB_PLACE_SQL,
            to_published_row=lambda rid, r: (rid, str(r[0]).strip(), *r[1:]),
            select_loaded_params=lambda inst, pre: (
                inst.area.ars,
                pre.declared_place_slugs if pre else [],
            ),
        ),
        ReleaseTableSpec(
            export=_EXPORTS_BY_NAME["units"],
            select_loaded_sql=sql.SELECT_LOADED_UNITS_SQL,
            insert_published_sql=sql.INSERT_UNIT_SQL,
            select_published_sql=sql.SELECT_PUB_UNIT_SQL,
            to_published_row=lambda rid, r: (
                rid,
                str(r[1]).strip(),
                str(r[2]),
                _unit_key(r[0]),
                str(r[3]),
                int(r[4]),
                bool(r[5]),
                str(r[6]),
                r[7],
                None if r[8] is None or str(r[8]) == "" else str(r[8]),
                *r[9:17],
            ),
            select_loaded_params=lambda inst, pre: (
                inst.area.ars,
                pre.declared_slugs if pre else [],
            ),
        ),
        ReleaseTableSpec(
            export=_EXPORTS_BY_NAME["turnout"],
            select_loaded_sql=sql.SELECT_LOADED_TURNOUT_SQL,
            insert_published_sql=sql.INSERT_TURNOUT_SQL,
            select_published_sql=sql.SELECT_PUB_TURNOUT_SQL,
            to_published_row=lambda rid, r: (
                rid,
                str(r[1]).strip(),
                str(r[2]),
                _unit_key(r[0]),
                *r[3:16],
            ),
            select_loaded_params=lambda inst, pre: (
                inst.area.ars,
                pre.declared_slugs if pre else [],
            ),
        ),
        *(_empty_table_spec(*spec_args) for spec_args in _POST_INSERT_TABLES),
        ReleaseTableSpec(
            export=_EXPORTS_BY_NAME["sources"],
            select_loaded_sql=sql.SELECT_LOADED_SOURCES_SQL,
            insert_published_sql=sql.INSERT_SOURCE_SQL,
            select_published_sql=sql.SELECT_PUB_SOURCE_SQL,
            to_published_row=lambda rid, r: (
                rid,
                str(r[0]).strip(),
                str(r[1]),
                str(r[2]),
                str(r[3]),
                str(r[4]),
                str(r[5]),
                str(r[6]),
                str(r[7]),
                str(r[8]).strip(),
                utc_date(r[9]),
                r[10],
                str(r[11]),
                str(r[12]),
                str(r[13]),
                int(r[14]),
                *_source_note(str(r[2])),
            ),
            select_loaded_params=lambda inst, pre: (
                inst.area.ars,
                pre.declared_slugs if pre else [],
                pre.declared_source_keys if pre else [],
            ),
        ),
        ReleaseTableSpec(
            export=_EXPORTS_BY_NAME["checks"],
            select_loaded_sql=sql.SELECT_LOADED_CHECKS_SQL,
            insert_published_sql=sql.INSERT_CHECK_SQL,
            select_published_sql=sql.SELECT_PUB_CHECK_SQL,
            to_published_row=lambda rid, r: (rid, str(r[0]).strip(), *r[1:9]),
            select_loaded_params=lambda inst, pre: (
                inst.area.ars,
                pre.declared_slugs if pre else [],
                pre.declared_source_keys if pre else [],
            ),
        ),
        *(_empty_table_spec(*spec_args) for spec_args in _TAIL_EMPTY_TABLES),
    )

    spec = DatasetReleaseSpec(
        dataset_id=DATASET_ID,
        tables=tables,
        prepare=prepare,
        render_license=lambda *, label, licence, area_name, ars, context, project_name, files: (
            render_wahlen_license(
                label=label,
                licence=licence,
                area_name=area_name,
                ars=ars,
                publishers=context,
                project_name=project_name,
                files=files,
            )
        ),
        build_result=lambda *, release_id, label, released_at, released_by, licence, ars, area_name, row_counts, note, out_dir, context: (
            WahlenReleaseResult(
                release_id=release_id,
                label=label,
                released_at=released_at,
                released_by=released_by,
                licence=licence,
                ars=ars,
                area_name=area_name,
                row_counts=dict(row_counts),
                api_files=state_box[0].api_file_count,
                publishers=context,
                note=note,
                out_dir=out_dir,
            )
        ),
        before_transaction=before_transaction,
        after_insert=after_insert,
        after_stage=after_stage,
    )
    return spec, state_box


def release(
    connection: psycopg.Connection[Any],
    instance: InstanceConfig,
    *,
    released_by: str,
    out_dir: Path | None = None,
    note: str | None = None,
    released_at: datetime | None = None,
    spec_path: Path | None = None,
    spec_tables_dir: Path | None = None,
    catalogue_dir: Path | None = None,
) -> WahlenReleaseResult:
    """Run one transactional ``wahlen`` release via :mod:`malenter.release`."""
    spec, state_box = _build_release_spec(spec_path=spec_path, catalogue_dir=catalogue_dir)
    result = spec.release(
        connection,
        instance,
        released_by=released_by,
        out_dir=out_dir,
        note=note,
        released_at=released_at,
        spec_tables_dir=spec_tables_dir,
    )
    if state_box and state_box[0].omitted_coming_notice is not None:
        print(state_box[0].omitted_coming_notice, file=sys.stderr)
    return result


def format_wahlen_release_summary(result: WahlenReleaseResult) -> str:
    """Format an operator summary matching ``malenter.pipeline`` label detection."""
    dest = f" -> {result.out_dir}" if result.out_dir is not None else ""
    counts = result.row_counts
    return (
        f"release {result.label} (id {result.release_id}): "
        f"{counts.get('elections', 0)} election(s), {counts.get('units', 0)} unit(s), "
        f"{counts.get('votes', 0)} vote row(s), {counts.get('sources', 0)} source(s), "
        f"{result.api_files} api file(s) for {result.area_name} ({result.ars}){dest}"
    )


__all__ = [
    "DATASET_ID",
    "PublisherLicenseSummary",
    "WahlenReleaseResult",
    "format_wahlen_release_summary",
    "release",
]
