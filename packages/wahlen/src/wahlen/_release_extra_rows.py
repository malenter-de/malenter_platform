"""Row builders for direct votes, council extras and election notes in ``wahlen.release``."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, LiteralString

import psycopg

from wahlen import _release_sql as sql
from wahlen.answers_records import (
    ordered_council_changes,
    ordered_council_earlier,
    ordered_council_elsewhere,
    ordered_direct_vote_petitions,
    ordered_direct_votes,
)
from wahlen.votes import DirectVotesConfig


def build_direct_vote_rows(
    release_id: int,
    ars: str,
    votes: DirectVotesConfig | None,
) -> tuple[
    list[tuple[Any, ...]],
    list[tuple[Any, ...]],
    list[tuple[Any, ...]],
    list[tuple[Any, ...]],
    list[tuple[Any, ...]],
]:
    """Build insert rows for all five ``published.wahlen_direct_vote*`` tables."""
    if votes is None:
        return [], [], [], [], []

    vote_rows: list[tuple[Any, ...]] = []
    option_rows: list[tuple[Any, ...]] = []
    result_rows: list[tuple[Any, ...]] = []
    count_rows: list[tuple[Any, ...]] = []
    rule_rows: list[tuple[Any, ...]] = []

    pos = 0
    for vote in ordered_direct_votes(votes):
        pos += 1
        vote_rows.append(
            (
                release_id,
                ars,
                pos,
                vote.kind,
                vote.scope,
                vote.vote_date.year,
                vote.vote_date,
                vote.title.de,
                vote.title.en,
                vote.question_note.de,
                vote.question_note.en,
                vote.outcome,
                None if vote.note is None else vote.note.de,
                None if vote.note is None else vote.note.en,
                vote.source_url,
                None if vote.source_title is None else vote.source_title.de,
                None if vote.source_title is None else vote.source_title.en,
                vote.checked_on,
            )
        )
        for opt_idx, opt in enumerate(vote.options, start=1):
            option_rows.append(
                (
                    release_id,
                    ars,
                    pos,
                    opt_idx,
                    opt.name.de,
                    opt.name.en,
                    opt.text.de,
                    opt.text.en,
                )
            )
        for res_idx, res in enumerate(vote.results, start=1):
            result_rows.append(
                (
                    release_id,
                    ars,
                    pos,
                    res_idx,
                    res.area_level,
                    res.area_name.de,
                    res.area_name.en,
                    res.entitled,
                    res.voters,
                    res.invalid,
                    res.valid,
                    res.source_url,
                    res.source_title.de,
                    res.source_title.en,
                    res.source_ref,
                )
            )
            for opt_idx in range(1, len(vote.options) + 1):
                opt_votes = None if res.votes is None else res.votes[opt_idx - 1]
                count_rows.append((release_id, ars, pos, res_idx, opt_idx, opt_votes))

    for petition in ordered_direct_vote_petitions(votes):
        pos += 1
        vote_rows.append(
            (
                release_id,
                ars,
                pos,
                "petition",
                None,
                petition.year,
                petition.petition_date,
                petition.title.de,
                petition.title.en,
                None,
                None,
                "inadmissible",
                petition.note.de,
                petition.note.en,
                petition.source_url,
                petition.source_title.de,
                petition.source_title.en,
                petition.checked_on,
            )
        )

    for rule_idx, rule in enumerate(votes.rules, start=1):
        for step_idx, step in enumerate(rule.steps, start=1):
            rule_rows.append(
                (
                    release_id,
                    ars,
                    rule_idx,
                    step_idx,
                    rule.level,
                    rule.title.de,
                    rule.title.en,
                    step.de,
                    step.en,
                    rule.source_url,
                    rule.source_title.de,
                    rule.source_title.en,
                    rule.as_of,
                    rule.checked_on,
                )
            )

    return vote_rows, option_rows, result_rows, count_rows, rule_rows


def build_council_extra_rows(
    release_id: int,
    ars: str,
    prepared_data: Any,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """Build rows for ``wahlen_council_earlier``, ``wahlen_council_change``, ``wahlen_council_elsewhere``."""
    council = prepared_data.council
    if council is None:
        return [], [], []

    earlier_rows: list[tuple[Any, ...]] = []
    for item in ordered_council_earlier(prepared_data):
        for g_idx, grp in enumerate(item.seats.groups, start=1):
            earlier_rows.append(
                (
                    release_id,
                    ars,
                    item.election,
                    item.election_date,
                    g_idx,
                    item.seats.regular,
                    item.seats.total,
                    grp.name,
                    grp.party_key,
                    grp.seats,
                    grp.direct_seats,
                    grp.women,
                    grp.men,
                    item.source_url,
                )
            )

    change_rows = [
        (
            release_id,
            ars,
            c_idx,
            council.election,
            ch.change_date,
            ch.group,
            ch.source_url,
            None if ch.note is None else ch.note.de,
            None if ch.note is None else ch.note.en,
        )
        for c_idx, ch in enumerate(ordered_council_changes(council), start=1)
    ]

    elsewhere_rows = [
        (
            release_id,
            ars,
            link.level,
            link.title.de,
            link.title.en,
            link.url,
        )
        for link in ordered_council_elsewhere(council)
    ]
    return earlier_rows, change_rows, elsewhere_rows


def build_election_note_rows(
    release_id: int,
    ars: str,
    prepared_data: Any,
) -> list[tuple[Any, ...]]:
    """Build ``published.wahlen_election_note`` rows matching ``ElectionDetail.notes[]``."""
    rows: list[tuple[Any, ...]] = []
    for pe in prepared_data.elections:
        slug = pe.election.slug
        for idx, note in enumerate(pe.reader_notes, start=1):
            rows.append((release_id, ars, slug, idx, note.de, note.en, note.kind))
    return rows


def _insert_if_any(
    cur: psycopg.Cursor[Any],
    insert_sql: LiteralString,
    rows: Sequence[Sequence[Any]],
) -> None:
    if rows:
        cur.executemany(insert_sql, rows)


def insert_extra_published_rows(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    prepared_data: Any,
    votes: DirectVotesConfig | None,
) -> None:
    """Insert direct-vote, council-extra and election-note rows into ``published.wahlen_*``."""
    dv_rows, dv_opt_rows, dv_res_rows, dv_cnt_rows, dv_rule_rows = build_direct_vote_rows(
        release_id, ars, votes
    )
    _insert_if_any(cur, sql.INSERT_DIRECT_VOTE_SQL, dv_rows)
    _insert_if_any(cur, sql.INSERT_DIRECT_VOTE_OPTION_SQL, dv_opt_rows)
    _insert_if_any(cur, sql.INSERT_DIRECT_VOTE_RESULT_SQL, dv_res_rows)
    _insert_if_any(cur, sql.INSERT_DIRECT_VOTE_COUNT_SQL, dv_cnt_rows)
    _insert_if_any(cur, sql.INSERT_DIRECT_VOTE_RULE_SQL, dv_rule_rows)

    earlier_rows, change_rows, elsewhere_rows = build_council_extra_rows(
        release_id, ars, prepared_data
    )
    _insert_if_any(cur, sql.INSERT_COUNCIL_EARLIER_SQL, earlier_rows)
    _insert_if_any(cur, sql.INSERT_COUNCIL_CHANGE_SQL, change_rows)
    _insert_if_any(cur, sql.INSERT_COUNCIL_ELSEWHERE_SQL, elsewhere_rows)
    _insert_if_any(
        cur,
        sql.INSERT_ELECTION_NOTE_SQL,
        build_election_note_rows(release_id, ars, prepared_data),
    )


def build_published_election_rows(
    release_id: int,
    raw_elections: Sequence[Sequence[Any]],
    prepared_data: Any,
) -> list[tuple[Any, ...]]:
    """Build ``published.wahlen_election`` insert tuples with unresolved/reference reasons."""
    rows: list[tuple[Any, ...]] = []
    for r in raw_elections:
        pe = prepared_data.elections_by_slug[str(r[1])]
        unres = pe.resolution.unresolved_reason
        ref_r = pe.references_reason
        rows.append(
            (
                release_id,
                str(r[0]).strip(),
                str(r[1]),
                r[2],
                r[3],
                r[4],
                r[5],
                r[6],
                r[7],
                pe.result_status,
                *r[9:],
                None if unres is None else unres.de,
                None if unres is None else unres.en,
                None if ref_r is None else ref_r.de,
                None if ref_r is None else ref_r.en,
            )
        )
    return rows
