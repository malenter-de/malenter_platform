"""Internal payload/check SQL write helpers for the transactional ``wahlen`` loader."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import psycopg

from election_files import ElectionKind
from malenter.load import LoadError
from wahlen._load_meta import has_own_area, resolve_unit_area_id
from wahlen.aggregate import is_leading_contest
from wahlen.checks import AcceptedCheck, CheckResult
from wahlen.model import ElectionInput, UnitRow
from wahlen.places import ElectionPlaceResolution, PlaceDef, PlacesConfig, place_break_between


def _seat_totals_by_contest(
    election_input: ElectionInput,
) -> dict[tuple[str, int], tuple[int | None, int | None]]:
    totals: dict[tuple[str, int], tuple[int | None, int | None]] = {}
    for unit in (*election_input.printed_totals, *election_input.units):
        for uc in unit.contests:
            if uc.seats is not None:
                totals[(uc.contest_kind, uc.contest_position)] = (
                    uc.seats.regular,
                    uc.seats.awarded,
                )
    if not totals and election_input.seats is not None:
        for contest in election_input.contests:
            if is_leading_contest(contest, election_input.contests):
                totals[(contest.kind, contest.position)] = (
                    election_input.seats.regular,
                    election_input.seats.total,
                )
                break
    return totals


def _place_comparability_for(
    place: PlaceDef,
    period_idx: int,
    election_slug: str,
    election_date: date,
    prev_election: tuple[int, str, date] | None,
) -> tuple[bool, str | None, str | None]:
    curr_period = place.period_for(election_date, election_slug=election_slug)
    if curr_period is None:
        return True, None, None
    _, period = curr_period
    if prev_election is not None:
        _, prev_slug, prev_date = prev_election
        prev_found = place.period_for(prev_date, election_slug=prev_slug)
        if prev_found is not None:
            prev_idx, prev_period = prev_found
            br = place_break_between(
                place,
                prev_idx,
                period_idx,
                prev_period=prev_period,
                curr_period=period,
                prev_date=prev_date,
                curr_date=election_date,
            )
            if br is not None:
                return False, br.de, br.en
    elif period.election is not None and not period.comparable_with_next and period.break_reason:
        return False, period.break_reason.de, period.break_reason.en
    return True, None, None


def _place_comparability(
    place: PlaceDef,
    period_idx: int,
    election_input: ElectionInput,
    prev_election: tuple[int, str, date] | None,
) -> tuple[bool, str | None, str | None]:
    return _place_comparability_for(
        place,
        period_idx,
        election_input.slug,
        election_input.election_date,
        prev_election,
    )


def refresh_place_unit_comparability(
    cur: psycopg.Cursor[Any],
    *,
    muni_id: int,
    kind: ElectionKind,
    places_config: PlacesConfig,
    prev_by_id: Mapping[int, tuple[int, str, date] | None],
) -> None:
    """Recompute ``wahlen.place_unit`` comparability across all elections of ``(muni_id, kind)``."""
    rows = cur.execute(
        """
        SELECT id, slug, election_date, round
        FROM wahlen.election
        WHERE area_id = %s AND kind = %s
        ORDER BY election_date ASC, round ASC, slug ASC
        """,
        (muni_id, kind),
    ).fetchall()
    for row in rows:
        eid = int(row[0])
        eslug = str(row[1])
        edate: date = row[2]
        prev_el = prev_by_id.get(eid)
        for place in places_config.places:
            found = place.period_for(edate, election_slug=eslug)
            if found is None:
                continue
            period_idx, _ = found
            comp, br_de, br_en = _place_comparability_for(place, period_idx, eslug, edate, prev_el)
            cur.execute(
                """
                UPDATE wahlen.place_unit
                SET comparable = %s,
                    break_reason_de = %s,
                    break_reason_en = %s
                WHERE place_id IN (
                    SELECT id FROM wahlen.place WHERE municipality_id = %s AND slug = %s
                )
                  AND unit_id IN (
                      SELECT u.id
                      FROM wahlen.unit u
                      JOIN wahlen.load l ON l.id = u.load_id
                      WHERE l.election_id = %s
                  )
                """,
                (comp, br_de, br_en, muni_id, place.slug, eid),
            )


def write_load_payload(
    cur: psycopg.Cursor[Any],
    *,
    load_id: int,
    filename: str,
    election_input: ElectionInput,
    muni_id: int,
    ars: str,
    place_ids: Mapping[str, int],
    option_party_map: Mapping[tuple[str, int, int], str | None],
    party_refs: Mapping[str, tuple[int, bool, int | None]],
    resolution: ElectionPlaceResolution,
    prev_election: tuple[int, str, date] | None,
) -> None:
    """Write notes, contests, options, units, turnout, votes, seats and place_unit rows."""
    neg_note_by_ref: dict[str | None, int] = {}
    for pos, note in enumerate(election_input.notes, start=1):
        nrow = cur.execute(
            """
            INSERT INTO wahlen.note (
                load_id, position, code, message, source_ref,
                partner_area, partner_number, amount, contest
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                load_id,
                pos,
                note.code,
                note.message,
                note.source_ref,
                note.partner_area,
                note.partner_number,
                note.amount,
                note.contest,
            ),
        ).fetchone()
        if nrow is None:
            raise RuntimeError("INSERT INTO wahlen.note did not return an id")
        nid = int(nrow[0])
        if note.code == "negative_vote_count":
            neg_note_by_ref.setdefault(note.source_ref, nid)

    seat_totals = _seat_totals_by_contest(election_input)
    contest_ids: dict[tuple[str, int], int] = {}
    option_ids: dict[tuple[str, int, int], int] = {}
    for contest in election_input.contests:
        ckey = (contest.kind, contest.position)
        reg_seats, aw_seats = seat_totals.get(ckey, (None, None))
        leads = is_leading_contest(contest, election_input.contests)
        crow = cur.execute(
            """
            INSERT INTO wahlen.contest (
                load_id, municipality_id, kind, position, votes_per_voter, question,
                leads, regular_seats, awarded_seats
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                load_id,
                muni_id,
                contest.kind,
                contest.position,
                contest.votes_per_voter,
                contest.question,
                leads,
                reg_seats,
                aw_seats,
            ),
        ).fetchone()
        if crow is None:
            raise RuntimeError(f"INSERT INTO wahlen.contest failed for {ckey!r}")
        cid = int(crow[0])
        contest_ids[ckey] = cid

        for opt in contest.options:
            pkey = option_party_map.get((contest.kind, contest.position, opt.position))
            pid, p_local, p_owner = party_refs[pkey] if pkey is not None else (None, None, None)
            orow = cur.execute(
                """
                INSERT INTO wahlen.option (
                    contest_id, load_id, municipality_id, position, kind, printed_name,
                    printed_short, source_column, party_id, party_is_local, party_owner_area_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    cid,
                    load_id,
                    muni_id,
                    opt.position,
                    opt.kind,
                    opt.printed_name,
                    opt.printed_short,
                    opt.source_column,
                    pid,
                    p_local,
                    p_owner,
                ),
            ).fetchone()
            if orow is None:
                raise RuntimeError(f"INSERT INTO wahlen.option failed for {opt.position}")
            option_ids[(contest.kind, contest.position, opt.position)] = int(orow[0])

    unit_id_by_ref: dict[str, int] = {}
    occ_counts: dict[tuple[str, str], int] = {}
    wrote_unit_seats = False
    all_units: list[tuple[bool, UnitRow]] = [
        *((False, u) for u in election_input.units),
        *((True, u) for u in election_input.printed_totals),
    ]
    for pos, (is_total, unit) in enumerate(all_units, start=1):
        occ: int | None = None
        if has_own_area(unit.kind, unit.number):
            uk = ("polling" if unit.kind == "ballot_box" else "postal", unit.number)
            seen = occ_counts.get(uk, 0) + 1
            occ_counts[uk] = seen
            occ = seen if seen >= 2 else None

        unit_area_id = resolve_unit_area_id(
            cur,
            muni_id=muni_id,
            ars=ars,
            election_slug=election_input.slug,
            election_date=election_input.election_date,
            unit=unit,
            occurrence=occ,
        )
        urow = cur.execute(
            """
            INSERT INTO wahlen.unit (
                load_id, municipality_id, area_id, position, is_printed_total, area_key,
                kind, postal_mode, election_kind, number, printed_name, source_ref
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                load_id,
                muni_id,
                unit_area_id,
                pos,
                is_total,
                unit.area_key,
                unit.kind,
                unit.postal_mode,
                unit.election_kind,
                unit.number,
                unit.printed_name,
                unit.source_ref,
            ),
        ).fetchone()
        if urow is None:
            raise RuntimeError(f"INSERT INTO wahlen.unit failed for {unit.source_ref!r}")
        uid = int(urow[0])
        if not is_total:
            unit_id_by_ref[unit.source_ref] = uid

        for uc in unit.contests:
            cid = contest_ids[(uc.contest_kind, uc.contest_position)]
            t = uc.turnout
            cur.execute(
                """
                INSERT INTO wahlen.turnout (
                    load_id, unit_id, contest_id, entitled, entitled_without_card, entitled_with_card,
                    entitled_added, voters, voters_without_card, voters_with_card,
                    voters_ballot_box_with_card, voters_postal, invalid, valid
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    load_id,
                    uid,
                    cid,
                    t.entitled,
                    t.entitled_without_card,
                    t.entitled_with_card,
                    t.entitled_added,
                    t.voters,
                    t.voters_without_card,
                    t.voters_with_card,
                    t.voters_ballot_box_with_card,
                    t.voters_postal,
                    t.invalid,
                    t.valid,
                ),
            )
            for vote in uc.votes:
                oid = option_ids[(uc.contest_kind, uc.contest_position, vote.option_position)]
                neg_note_id: int | None = None
                if vote.votes is not None and vote.votes < 0:
                    neg_note_id = neg_note_by_ref.get(unit.source_ref) or neg_note_by_ref.get(None)
                    if neg_note_id is None:
                        raise LoadError(
                            f"{filename}: unit {unit.number or 'total'} ({unit.source_ref}) "
                            f"{uc.contest_kind} option {vote.option_position} has negative vote "
                            f"count {vote.votes} without a matching negative_vote_count note"
                        )
                share_val = None if vote.printed_share is None else Decimal(vote.printed_share)
                cur.execute(
                    """
                    INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes, printed_share, negative_note_id)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (load_id, uid, oid, vote.votes, share_val, neg_note_id),
                )
            if uc.seats is not None:
                for oseat in uc.seats.options:
                    if (
                        oseat.seats is None
                        and oseat.direct_seats is None
                        and oseat.women is None
                        and oseat.men is None
                    ):
                        continue
                    oid = option_ids[(uc.contest_kind, uc.contest_position, oseat.option_position)]
                    cur.execute(
                        """
                        INSERT INTO wahlen.seat (
                            load_id, option_id, unit_id, seats, direct_seats, women, men
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            load_id,
                            oid,
                            uid,
                            oseat.seats,
                            oseat.direct_seats,
                            oseat.women,
                            oseat.men,
                        ),
                    )
                    wrote_unit_seats = True

    if election_input.seats is not None and not wrote_unit_seats:
        lead_contest = next(
            (c for c in election_input.contests if is_leading_contest(c, election_input.contests)),
            None,
        )
        if lead_contest is not None:
            opt_by_party: dict[str, int] = {}
            opt_by_name: dict[str, int] = {}
            for opt in lead_contest.options:
                oid = option_ids[(lead_contest.kind, lead_contest.position, opt.position)]
                pkey = option_party_map.get(
                    (lead_contest.kind, lead_contest.position, opt.position)
                )
                if pkey is not None:
                    opt_by_party.setdefault(pkey, oid)
                opt_by_name.setdefault(opt.printed_name, oid)
                if opt.printed_short:
                    opt_by_name.setdefault(opt.printed_short, oid)
            for grp in election_input.seats.groups:
                matched_oid = opt_by_party.get(grp.party_key) if grp.party_key is not None else None
                if matched_oid is None:
                    matched_oid = opt_by_name.get(grp.name)
                if matched_oid is None:
                    raise LoadError(
                        f"{filename}: seat group {grp.name!r} has no matching option "
                        f"in leading contest ({lead_contest.kind}, {lead_contest.position})"
                    )
                cur.execute(
                    """
                    INSERT INTO wahlen.seat (
                        load_id, option_id, unit_id, seats, direct_seats, women, men
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        load_id,
                        matched_oid,
                        None,
                        grp.seats,
                        grp.direct_seats,
                        grp.women,
                        grp.men,
                    ),
                )

    for rp in resolution.places:
        pid = place_ids[rp.place.slug]
        comparable, br_de, br_en = _place_comparability(
            rp.place, rp.period_index, election_input, prev_election
        )
        for unit in rp.units:
            uid = unit_id_by_ref[unit.source_ref]
            cur.execute(
                """
                INSERT INTO wahlen.place_unit (
                    municipality_id, place_id, unit_id, comparable, break_reason_de,
                    break_reason_en, evidence, evidence_en
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    muni_id,
                    pid,
                    uid,
                    comparable,
                    br_de,
                    br_en,
                    rp.period.evidence.de,
                    rp.period.evidence.en,
                ),
            )


def refresh_unchanged_load_annotations(
    cur: psycopg.Cursor[Any],
    *,
    load_id: int,
    muni_id: int,
    election_input: ElectionInput,
    place_ids: Mapping[str, int],
    option_party_map: Mapping[tuple[str, int, int], str | None],
    party_refs: Mapping[str, tuple[int, bool, int | None]],
    resolution: ElectionPlaceResolution,
    prev_election: tuple[int, str, date] | None,
) -> None:
    """Refresh instance-derived ``option.party_id`` and ``place_unit`` rows for an unchanged load."""
    opt_rows = cur.execute(
        """
        SELECT c.kind, c.position, o.position, o.id, o.party_id, o.party_is_local, o.party_owner_area_id
        FROM wahlen.option o
        JOIN wahlen.contest c ON c.id = o.contest_id
        WHERE c.load_id = %s
        """,
        (load_id,),
    ).fetchall()
    for row in opt_rows:
        ckind, cpos, opos, oid = str(row[0]), int(row[1]), int(row[2]), int(row[3])
        existing_ref = (row[4], row[5], row[6])
        new_key = option_party_map.get((ckind, cpos, opos))
        new_ref = party_refs[new_key] if new_key is not None else (None, None, None)
        if new_ref != existing_ref:
            cur.execute(
                "UPDATE wahlen.option SET party_id = %s, party_is_local = %s, party_owner_area_id = %s WHERE id = %s",
                (*new_ref, oid),
            )

    cur.execute(
        "DELETE FROM wahlen.place_unit WHERE unit_id IN (SELECT id FROM wahlen.unit WHERE load_id = %s)",
        (load_id,),
    )
    unit_rows = cur.execute(
        "SELECT id, source_ref FROM wahlen.unit WHERE load_id = %s AND NOT is_printed_total",
        (load_id,),
    ).fetchall()
    unit_id_by_ref = {str(r[1]): int(r[0]) for r in unit_rows}
    for rp in resolution.places:
        pid = place_ids[rp.place.slug]
        comparable, br_de, br_en = _place_comparability(
            rp.place, rp.period_index, election_input, prev_election
        )
        for unit in rp.units:
            uid = unit_id_by_ref[unit.source_ref]
            cur.execute(
                """
                INSERT INTO wahlen.place_unit (
                    municipality_id, place_id, unit_id, comparable, break_reason_de,
                    break_reason_en, evidence, evidence_en
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    muni_id,
                    pid,
                    uid,
                    comparable,
                    br_de,
                    br_en,
                    rp.period.evidence.de,
                    rp.period.evidence.en,
                ),
            )


def same_reading_payload(stored: ElectionInput, incoming: ElectionInput) -> bool:
    """Return whether stored and incoming readings match in every stored payload field."""
    return (
        stored.result_status == incoming.result_status
        and stored.contests == incoming.contests
        and stored.units == incoming.units
        and stored.printed_totals == incoming.printed_totals
        and stored.notes == incoming.notes
        and stored.seats == incoming.seats
    )


def accepted_reason_for(
    accepted_checks: Sequence[AcceptedCheck], *, election_slug: str, check_name: str
) -> str:
    """Return the reason ``checks.toml`` states for one accepted failure, as stored at load.

    The table has one text column: both languages go into it, ``German | English``.
    """
    reasons = dict.fromkeys(
        f"{acc.reason.de.strip()} | {acc.reason.en.strip()}"
        for acc in accepted_checks
        if acc.election == election_slug and acc.check == check_name and acc.states_reason
    )
    return "; ".join(reasons) or "accepted by instance"


def write_checks_to_db(
    cur: psycopg.Cursor[Any],
    *,
    load_id: int,
    checks: Sequence[CheckResult],
    accepted_checks: Sequence[AcceptedCheck],
    election_slug: str,
    prune_missing: bool = False,
) -> None:
    """Upsert check results for ``load_id`` into ``wahlen.check``."""
    if prune_missing:
        keep_names = [chk.name for chk in checks]
        if keep_names:
            cur.execute(
                "DELETE FROM wahlen.check WHERE load_id = %s AND NOT (name = ANY(%s))",
                (load_id, keep_names),
            )
        else:
            cur.execute("DELETE FROM wahlen.check WHERE load_id = %s", (load_id,))

    for chk in checks:
        if chk.passed is True:
            status = "passed"
            accepted = False
            accepted_reason = None
        elif chk.passed is False:
            status = "failed"
            accepted = True
            accepted_reason = accepted_reason_for(
                accepted_checks, election_slug=election_slug, check_name=chk.name
            )
        else:
            status = "not_compared"
            accepted = False
            accepted_reason = None

        cur.execute(
            """
            INSERT INTO wahlen.check (
                load_id, name, passed, status, accepted, accepted_reason, note
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (load_id, name) DO UPDATE
            SET passed = EXCLUDED.passed,
                status = EXCLUDED.status,
                accepted = EXCLUDED.accepted,
                accepted_reason = EXCLUDED.accepted_reason,
                note = EXCLUDED.note
            """,
            (load_id, chk.name, chk.passed, status, accepted, accepted_reason, chk.note),
        )
