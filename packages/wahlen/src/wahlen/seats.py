"""Official seat-table extraction for ``wahlen``.

Reads printed seat allocations from ``ElectionInput`` (for example municipal
council result tables carrying regular seats, awarded seats, and women/men
counts) without ever computing seats from vote counts. County elections never
publish county seats in municipality answers.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from wahlen.aggregate import active_positions_map
from wahlen.model import (
    ContestRow,
    ElectionInput,
    SeatAllocationRow,
    SeatGroupRow,
    SeatsRow,
    compute_majority,
)
from wahlen.parties import PartyRegistry, sum_label_name


def _find_printed_seat_allocation(
    election: ElectionInput,
) -> tuple[ContestRow, SeatAllocationRow] | None:
    contests_by_key = {(c.kind, c.position): c for c in election.contests}
    for unit in (*election.printed_totals, *election.units):
        for uc in unit.contests:
            if uc.seats is not None:
                contest = contests_by_key[(uc.contest_kind, uc.contest_position)]
                return contest, uc.seats
    return None


def name_seat_groups(seats: SeatsRow, party_registry: PartyRegistry) -> SeatsRow:
    """Return ``seats`` with the names readers know: the party's short name, or a sum's full word.

    Old reports print ``GRUENE``, ``F.D.P.`` or ``WAEHLERGRUPP.``; the print stays in the stored
    reading, and one council beside the next names the same group the same way.
    """
    groups = tuple(
        replace(group, name=party_registry.parties_by_key[group.party_key].short_name)
        if group.party_key is not None and group.party_key in party_registry.parties_by_key
        else replace(group, name=sum_label_name(group.name))
        for group in seats.groups
    )
    return replace(seats, groups=groups)


def extract_election_seats(
    election: ElectionInput,
    option_party_map: Mapping[tuple[str, int, int], str | None],
    *,
    party_registry: PartyRegistry | None = None,
    state_prefix: str | None = None,
) -> SeatsRow | None:
    """Return official ``SeatsRow`` for ``election``, or ``None`` when none is printed.

    - County council elections (``district_council``) never emit county seats.
    - Explicit ``election.seats`` (e.g. from curated records) is returned as is.
    - If the primary source carries no printed seat table, falls back to the
      first verified ``second_source`` that prints one.
    - Printed ``SeatAllocationRow`` tables preserve ``regular``, ``direct_seats``,
      ``women`` and ``men`` verbatim. Where a table prints ``women`` and ``men``
      without a redundant group total column, the group's seat count is
      ``women + men`` only when both are non-null and the sum across groups
      matches printed ``awarded``; seats are never computed from vote counts.
    """
    if election.kind == "district_council":
        return None
    if election.seats is not None:
        return election.seats

    effective_map = option_party_map
    found = _find_printed_seat_allocation(election)
    if found is None and party_registry is not None:
        for second in election.second_sources:
            second_found = _find_printed_seat_allocation(second)
            if second_found is not None:
                found = second_found
                effective_map = party_registry.for_election(
                    election.kind,
                    state_prefix=state_prefix,
                    election_date=election.election_date,
                ).map_contests(
                    second.contests,
                    election=election.slug,
                    active_positions=active_positions_map(second),
                )
                break
    if found is None:
        return None
    contest, alloc = found
    opt_by_pos = {o.position: o for o in contest.options}

    groups: list[SeatGroupRow] = []
    derived_from_gender = False
    for opt_seat in alloc.options:
        if opt_seat.seats is not None:
            seat_count = opt_seat.seats
        elif opt_seat.women is not None and opt_seat.men is not None:
            derived_from_gender = True
            seat_count = opt_seat.women + opt_seat.men
        elif opt_seat.women is not None or opt_seat.men is not None:
            msg = (
                f"{election.slug}: option {opt_seat.option_position} prints only one of "
                "women/men without a group seat total"
            )
            raise ValueError(msg)
        else:
            continue
        if seat_count == 0:
            continue
        opt = opt_by_pos[opt_seat.option_position]
        pkey = effective_map.get((contest.kind, contest.position, opt.position))
        groups.append(
            SeatGroupRow(
                name=opt.printed_name,
                party_key=pkey,
                seats=seat_count,
                direct_seats=opt_seat.direct_seats,
                women=opt_seat.women,
                men=opt_seat.men,
            )
        )

    if not groups:
        return None

    summed = sum(g.seats for g in groups)
    if alloc.awarded is not None:
        if summed != alloc.awarded:
            msg = (
                f"{election.slug}: printed seat groups sum to {summed}, "
                f"which does not equal printed awarded seats {alloc.awarded}"
            )
            raise ValueError(msg)
        total = alloc.awarded
    elif derived_from_gender:
        msg = (
            f"{election.slug}: cannot publish seats derived from women + men "
            "without a printed awarded seat total to verify the sum"
        )
        raise ValueError(msg)
    else:
        total = summed

    groups.sort(key=lambda g: (-g.seats, g.name.casefold(), g.name))
    return SeatsRow(
        total=total,
        majority=compute_majority(total),
        groups=tuple(groups),
        regular=alloc.regular,
    )
