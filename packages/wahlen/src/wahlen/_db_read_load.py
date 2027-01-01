"""Internal single-load reconstruction from PostgreSQL ``wahlen.*`` tables."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

import psycopg

from election_files import (
    ContestKind,
    ElectionKind,
    OptionKind,
    PostalMode,
    ResultStatus,
    UnitKind,
)
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    ElectionNote,
    ElectionNoteKind,
    NoteRow,
    OptionRow,
    OptionSeatRow,
    SeatAllocationRow,
    SeatGroupRow,
    SeatsRow,
    SourceChannel,
    SourceMeta,
    SourceRole,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
    compute_majority,
)


def _format_printed_share(value: Decimal | str | None) -> str | None:
    if value is None:
        return None
    return format(value, "f") if isinstance(value, Decimal) else str(value)


def _date_from_timestamp(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).date() if value.tzinfo is not None else value.date()
    return value


def read_single_load(
    cur: psycopg.Cursor[Any],
    *,
    load_id: int,
    slug: str,
    kind: ElectionKind,
    election_date: Any,
    round_no: int,
    title: BilingualText,
    reader_notes: tuple[ElectionNote, ...],
) -> tuple[ElectionInput, SourceMeta]:
    """Reconstruct one ``wahlen.load`` row and its full graph into ``(ElectionInput, SourceMeta)``."""
    load_row = cur.execute(
        """
        SELECT l.source_key, l.role, l.result_status, l.channel, l.licence,
               s.publisher, l.source_title, l.official_url, d.sha256, l.fetched_at,
               l.reference_error
        FROM wahlen.load l
        JOIN core.document d ON d.id = l.document_id
        JOIN core.source s ON s.id = l.source_id
        WHERE l.id = %s
        """,
        (load_id,),
    ).fetchone()
    if load_row is None:
        raise ValueError(f"wahlen.load id={load_id} not found")

    source_meta = SourceMeta(
        id=str(load_row[0]),
        publisher=str(load_row[5]),
        title=str(load_row[6]),
        official_url=str(load_row[7]),
        sha256=str(load_row[8]),
        retrieved_on=_date_from_timestamp(load_row[9]),
        licence=None if load_row[4] is None else str(load_row[4]),
        channel=cast("SourceChannel", str(load_row[3])),
        role=cast("SourceRole", str(load_row[1])),
    )
    result_status = cast("ResultStatus", str(load_row[2]))
    reference_error = None if len(load_row) <= 10 or load_row[10] is None else str(load_row[10])

    note_rows = cur.execute(
        """
        SELECT code, message, source_ref, partner_area, partner_number, amount, contest
        FROM wahlen.note
        WHERE load_id = %s
        ORDER BY position ASC
        """,
        (load_id,),
    ).fetchall()
    notes = tuple(
        NoteRow(
            code=str(r[0]),
            message=str(r[1]),
            source_ref=None if r[2] is None else str(r[2]),
            partner_area=None if len(r) <= 3 or r[3] is None else str(r[3]),
            partner_number=None if len(r) <= 4 or r[4] is None else str(r[4]),
            amount=None if len(r) <= 5 or r[5] is None else int(r[5]),
            contest=None if len(r) <= 6 or r[6] is None else cast("ContestKind", str(r[6])),
        )
        for r in note_rows
    )

    contest_rows = cur.execute(
        """
        SELECT id, kind, position, votes_per_voter, question, regular_seats, awarded_seats
        FROM wahlen.contest
        WHERE load_id = %s
        ORDER BY id ASC
        """,
        (load_id,),
    ).fetchall()
    contest_meta_by_id: dict[int, tuple[ContestKind, int, int | None, int | None]] = {}
    contest_order: dict[int, int] = {}
    option_rows_by_contest: dict[int, list[OptionRow]] = {}
    option_meta_by_id: dict[int, tuple[int, int, str, str | None]] = {}

    if contest_rows:
        contest_ids = [int(r[0]) for r in contest_rows]
        opt_rows = cur.execute(
            """
            SELECT o.id, o.contest_id, o.position, o.kind, o.printed_name, o.printed_short,
                   o.source_column, pt.key
            FROM wahlen.option o
            LEFT JOIN wahlen.party pt ON pt.id = o.party_id
            WHERE o.contest_id = ANY(%s)
            ORDER BY o.contest_id ASC, o.position ASC
            """,
            (contest_ids,),
        ).fetchall()
        for r in opt_rows:
            opt_id, cid, pos = int(r[0]), int(r[1]), int(r[2])
            option_rows_by_contest.setdefault(cid, []).append(
                OptionRow(
                    position=pos,
                    kind=cast("OptionKind", str(r[3])),
                    printed_name=str(r[4]),
                    printed_short=None if r[5] is None else str(r[5]),
                    source_column=str(r[6]),
                )
            )
            option_meta_by_id[opt_id] = (cid, pos, str(r[4]), None if r[7] is None else str(r[7]))

    contests: list[ContestRow] = []
    for idx, r in enumerate(contest_rows):
        cid = int(r[0])
        ckind = cast("ContestKind", str(r[1]))
        cpos = int(r[2])
        contest_meta_by_id[cid] = (
            ckind,
            cpos,
            None if r[5] is None else int(r[5]),
            None if r[6] is None else int(r[6]),
        )
        contest_order[cid] = idx
        contests.append(
            ContestRow(
                kind=ckind,
                position=cpos,
                options=tuple(option_rows_by_contest.get(cid, ())),
                votes_per_voter=None if r[3] is None else int(r[3]),
                question=None if r[4] is None else str(r[4]),
            )
        )

    unit_rows = cur.execute(
        """
        SELECT id, is_printed_total, area_key, kind, postal_mode,
               election_kind, number, printed_name, source_ref
        FROM wahlen.unit
        WHERE load_id = %s
        ORDER BY position ASC
        """,
        (load_id,),
    ).fetchall()
    unit_ids = [int(r[0]) for r in unit_rows]

    turnout_by_uc: dict[tuple[int, int], TurnoutRow] = {}
    votes_by_uc: dict[tuple[int, int], list[VoteRow]] = {}
    unit_contests_present: dict[int, set[int]] = {}

    if unit_ids:
        t_rows = cur.execute(
            """
            SELECT unit_id, contest_id, entitled, entitled_without_card, entitled_with_card,
                   entitled_added, voters, voters_without_card, voters_with_card,
                   voters_ballot_box_with_card, voters_postal, invalid, valid
            FROM wahlen.turnout
            WHERE unit_id = ANY(%s)
            """,
            (unit_ids,),
        ).fetchall()
        for r in t_rows:
            uid, cid = int(r[0]), int(r[1])
            turnout_by_uc[(uid, cid)] = TurnoutRow(
                entitled=None if r[2] is None else int(r[2]),
                entitled_without_card=None if r[3] is None else int(r[3]),
                entitled_with_card=None if r[4] is None else int(r[4]),
                entitled_added=None if r[5] is None else int(r[5]),
                voters=None if r[6] is None else int(r[6]),
                voters_without_card=None if r[7] is None else int(r[7]),
                voters_with_card=None if r[8] is None else int(r[8]),
                voters_ballot_box_with_card=None if r[9] is None else int(r[9]),
                voters_postal=None if r[10] is None else int(r[10]),
                invalid=None if r[11] is None else int(r[11]),
                valid=None if r[12] is None else int(r[12]),
            )
            unit_contests_present.setdefault(uid, set()).add(cid)

        v_rows = cur.execute(
            """
            SELECT v.unit_id, o.contest_id, o.position, v.votes, v.printed_share
            FROM wahlen.vote v
            JOIN wahlen.option o ON o.id = v.option_id
            WHERE v.unit_id = ANY(%s)
            ORDER BY v.unit_id ASC, o.contest_id ASC, o.position ASC
            """,
            (unit_ids,),
        ).fetchall()
        for r in v_rows:
            uid, cid, pos = int(r[0]), int(r[1]), int(r[2])
            votes_by_uc.setdefault((uid, cid), []).append(
                VoteRow(
                    option_position=pos,
                    votes=None if r[3] is None else int(r[3]),
                    printed_share=_format_printed_share(r[4]),
                )
            )
            unit_contests_present.setdefault(uid, set()).add(cid)

    seat_rows = cur.execute(
        """
        SELECT s.option_id, s.unit_id, s.seats, s.direct_seats, s.women, s.men
        FROM wahlen.seat s
        JOIN wahlen.option o ON o.id = s.option_id
        WHERE s.load_id = %s
        ORDER BY o.contest_id ASC, o.position ASC
        """,
        (load_id,),
    ).fetchall()
    seats_by_uc: dict[tuple[int, int], list[OptionSeatRow]] = {}
    standalone_groups: list[SeatGroupRow] = []
    standalone_regular: int | None = None
    standalone_awarded: int | None = None

    for r in seat_rows:
        opt_id = int(r[0])
        cid, pos, printed_name, party_key = option_meta_by_id[opt_id]
        seats_val = None if r[2] is None else int(r[2])
        direct_val = None if r[3] is None else int(r[3])
        women_val = None if r[4] is None else int(r[4])
        men_val = None if r[5] is None else int(r[5])
        if r[1] is not None:
            uid = int(r[1])
            seats_by_uc.setdefault((uid, cid), []).append(
                OptionSeatRow(
                    option_position=pos,
                    seats=seats_val,
                    direct_seats=direct_val,
                    women=women_val,
                    men=men_val,
                )
            )
            unit_contests_present.setdefault(uid, set()).add(cid)
        elif seats_val is not None:
            _, _, reg_s, aw_s = contest_meta_by_id[cid]
            standalone_regular, standalone_awarded = reg_s, aw_s
            standalone_groups.append(
                SeatGroupRow(
                    name=printed_name,
                    party_key=party_key,
                    seats=seats_val,
                    direct_seats=direct_val,
                    women=women_val,
                    men=men_val,
                )
            )

    units: list[UnitRow] = []
    printed_totals: list[UnitRow] = []
    for r in unit_rows:
        uid = int(r[0])
        is_printed_total = bool(r[1])
        cids = sorted(unit_contests_present.get(uid, ()), key=lambda c: contest_order[c])
        unit_contests: list[UnitContestRow] = []
        for cid in cids:
            ckind, cpos, reg_seats, aw_seats = contest_meta_by_id[cid]
            opt_seats = seats_by_uc.get((uid, cid))
            seat_alloc = (
                SeatAllocationRow(regular=reg_seats, awarded=aw_seats, options=tuple(opt_seats))
                if opt_seats is not None
                else None
            )
            unit_contests.append(
                UnitContestRow(
                    contest_kind=ckind,
                    contest_position=cpos,
                    turnout=turnout_by_uc.get((uid, cid), TurnoutRow()),
                    votes=tuple(votes_by_uc.get((uid, cid), ())),
                    seats=seat_alloc,
                )
            )
        u_row = UnitRow(
            area_key=str(r[2]),
            number=str(r[6]),
            printed_name=None if r[7] is None else str(r[7]),
            kind=cast("UnitKind", str(r[3])),
            postal_mode=None if r[4] is None else cast("PostalMode", str(r[4])),
            source_ref=str(r[8]),
            election_kind=None if r[5] is None else cast("ElectionKind", str(r[5])),
            contests=tuple(unit_contests),
        )
        if is_printed_total:
            printed_totals.append(u_row)
        else:
            units.append(u_row)

    election_seats: SeatsRow | None = None
    if standalone_groups:
        total_seats = (
            standalone_awarded
            if standalone_awarded is not None
            else sum(g.seats for g in standalone_groups)
        )
        standalone_groups.sort(key=lambda g: (-g.seats, g.name.casefold(), g.name))
        election_seats = SeatsRow(
            total=total_seats,
            majority=compute_majority(total_seats),
            groups=tuple(standalone_groups),
            regular=standalone_regular,
        )

    election_input = ElectionInput(
        slug=slug,
        kind=kind,
        election_date=election_date,
        round=round_no,
        title=title,
        result_status=result_status,
        contests=tuple(contests),
        units=tuple(units),
        printed_totals=tuple(printed_totals),
        notes=notes,
        sources=(source_meta,),
        seats=election_seats,
        reader_notes=reader_notes,
        reference_error=reference_error,
    )
    return election_input, source_meta


def read_load_as_election_input(
    cur: psycopg.Cursor[Any],
    *,
    load_id: int,
    election_note_kind: ElectionNoteKind = "reading",
) -> ElectionInput:
    """Read one ``wahlen.load`` row and its full graph into an ``ElectionInput``."""
    row = cur.execute(
        """
        SELECT e.slug, e.kind, e.election_date, e.round,
               e.title, e.title_en, e.note_de, e.note_en
        FROM wahlen.load l
        JOIN wahlen.election e ON e.id = l.election_id
        WHERE l.id = %s
        """,
        (load_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"wahlen.load id={load_id} not found")
    title = BilingualText(de=str(row[4]), en=str(row[5]))
    reader_notes = (
        (ElectionNote(de=str(row[6]), en=str(row[7]), kind=election_note_kind),)
        if row[6] is not None and row[7] is not None
        else ()
    )
    election_input, _ = read_single_load(
        cur,
        load_id=load_id,
        slug=str(row[0]),
        kind=cast("ElectionKind", str(row[1])),
        election_date=row[2],
        round_no=int(row[3]),
        title=title,
        reader_notes=reader_notes,
    )
    return election_input
