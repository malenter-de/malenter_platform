"""Read shared reference-area totals back from PostgreSQL ``wahlen.reference_*``."""

from __future__ import annotations

from datetime import date
from typing import Any, cast

import psycopg

from election_files import (
    AreaTotalsBasis,
    ContestKind,
    ElectionKind,
    OptionKind,
    ResultStatus,
)
from wahlen.model import BilingualText, NoteRow
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceAreaLevel,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

_BASIS_ORDER = {"all": 0, "ballot_box": 1, "postal": 2, "unknown": 3}


def read_reference_load(
    cur: psycopg.Cursor[Any],
    *,
    reference_load_id: int,
) -> ReferenceTotalInput:
    """Reconstruct one :class:`ReferenceTotalInput` from ``wahlen.reference_*``."""
    head = cur.execute(
        """
        SELECT rl.election_kind, rl.election_date, rl.round,
               rl.area_level, rl.area_key, rl.area_name_de, rl.area_name_en,
               rl.source_key, rl.sha256, rl.reader, rl.result_status, d.filename
        FROM wahlen.reference_load rl
        LEFT JOIN core.document d ON d.id = rl.document_id
        WHERE rl.id = %s
        """,
        (reference_load_id,),
    ).fetchone()
    if head is None:
        raise ValueError(f"wahlen.reference_load id={reference_load_id} not found")

    election_kind = cast("ElectionKind", str(head[0]))
    election_date = head[1] if isinstance(head[1], date) else date.fromisoformat(str(head[1]))
    round_no = int(head[2])
    area_level = cast("ReferenceAreaLevel", str(head[3]))
    area_key = str(head[4])
    area_prefix = None if area_level == "country" else area_key[:2]
    area = ReferenceAreaDef(
        level=area_level,
        key=area_key,
        name=BilingualText(de=str(head[5]), en=str(head[6])),
        prefix=area_prefix,
    )
    source_key = str(head[7])
    sha256 = str(head[8]).strip()
    reader = str(head[9])
    result_status = cast("ResultStatus", str(head[10]))
    filename = None if len(head) <= 11 or head[11] is None else str(head[11])

    turnout_rows = cur.execute(
        """
        SELECT contest_kind, contest_position, basis, districts,
               entitled, entitled_with_card, voters, voters_with_card,
               invalid, valid
        FROM wahlen.reference_turnout
        WHERE reference_load_id = %s
        ORDER BY contest_position ASC, contest_kind ASC, basis ASC
        """,
        (reference_load_id,),
    ).fetchall()

    vote_rows = cur.execute(
        """
        SELECT contest_kind, contest_position, basis, option_position,
               option_kind, printed_name, printed_short, votes
        FROM wahlen.reference_vote
        WHERE reference_load_id = %s
        ORDER BY contest_position ASC, contest_kind ASC, basis ASC, option_position ASC
        """,
        (reference_load_id,),
    ).fetchall()

    votes_by_key: dict[tuple[ContestKind, int, AreaTotalsBasis], list[ReferenceOptionInput]] = {}
    for vr in vote_rows:
        vkey = (
            cast("ContestKind", str(vr[0])),
            int(vr[1]),
            cast("AreaTotalsBasis", str(vr[2])),
        )
        votes_by_key.setdefault(vkey, []).append(
            ReferenceOptionInput(
                option_position=int(vr[3]),
                option_kind=cast("OptionKind", str(vr[4])),
                printed_name=str(vr[5]),
                printed_short=None if vr[6] is None else str(vr[6]),
                votes=None if vr[7] is None else int(vr[7]),
            )
        )

    bases_by_contest: dict[tuple[ContestKind, int], list[ReferenceBasisInput]] = {}
    for tr in turnout_rows:
        ckind = cast("ContestKind", str(tr[0]))
        cpos = int(tr[1])
        basis = cast("AreaTotalsBasis", str(tr[2]))
        opts = tuple(votes_by_key.get((ckind, cpos, basis), ()))
        bases_by_contest.setdefault((ckind, cpos), []).append(
            ReferenceBasisInput(
                basis=basis,
                districts=int(tr[3]),
                entitled=None if tr[4] is None else int(tr[4]),
                entitled_with_card=None if tr[5] is None else int(tr[5]),
                voters=None if tr[6] is None else int(tr[6]),
                voters_with_card=None if tr[7] is None else int(tr[7]),
                invalid=None if tr[8] is None else int(tr[8]),
                valid=None if tr[9] is None else int(tr[9]),
                options=opts,
            )
        )

    contests: list[ReferenceContestInput] = []
    for (ckind, cpos), blist in sorted(
        bases_by_contest.items(), key=lambda item: (item[0][1], item[0][0])
    ):
        blist.sort(key=lambda b: _BASIS_ORDER.get(b.basis, 99))
        contests.append(
            ReferenceContestInput(
                contest_kind=ckind,
                contest_position=cpos,
                bases=tuple(blist),
            )
        )

    note_rows = cur.execute(
        """
        SELECT code, message, source_ref, partner_area, partner_number, amount, contest
        FROM wahlen.reference_note
        WHERE reference_load_id = %s
        ORDER BY position ASC
        """,
        (reference_load_id,),
    ).fetchall()
    notes = tuple(
        NoteRow(
            code=str(nr[0]),
            message=str(nr[1]),
            source_ref=None if nr[2] is None else str(nr[2]),
            partner_area=None if len(nr) <= 3 or nr[3] is None else str(nr[3]),
            partner_number=None if len(nr) <= 4 or nr[4] is None else str(nr[4]),
            amount=None if len(nr) <= 5 or nr[5] is None else int(nr[5]),
            contest=None if len(nr) <= 6 or nr[6] is None else cast("ContestKind", str(nr[6])),
        )
        for nr in note_rows
    )

    return ReferenceTotalInput(
        area=area,
        election_kind=election_kind,
        election_date=election_date,
        round=round_no,
        source_key=source_key,
        sha256=sha256,
        result_status=result_status,
        contests=tuple(contests),
        notes=notes,
        reader=reader,
        filename=filename,
    )


def read_references_for_election(
    cur: psycopg.Cursor[Any],
    *,
    election_kind: ElectionKind,
    election_date: date,
    round_no: int,
    ars: str,
    source_sha256: str,
) -> tuple[ReferenceTotalInput, ...]:
    """Read current shared reference totals matching ``(election, ars, source_sha256)``."""
    state_prefix = ars.strip()[:2]
    rows = cur.execute(
        """
        SELECT id
        FROM wahlen.reference_load
        WHERE election_kind = %s
          AND election_date = %s
          AND round = %s
          AND sha256 = %s
          AND is_current
          AND (area_level = 'country' OR LEFT(area_key, 2) = %s)
        ORDER BY CASE WHEN area_level = 'country' THEN 0 ELSE 1 END, area_key ASC
        """,
        (election_kind, election_date, round_no, source_sha256, state_prefix),
    ).fetchall()
    return tuple(read_reference_load(cur, reference_load_id=int(r[0])) for r in rows)


__all__ = ["read_reference_load", "read_references_for_election"]
