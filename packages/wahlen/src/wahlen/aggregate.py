"""Contest aggregation helpers shared by ``wahlen.prepare`` and ``wahlen.checks``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from wahlen._glance_rules import turnout_of_100
from wahlen.math_rules import round_decimal_str, round_percent
from wahlen.model import Basis, BilingualText, ContestRow, ElectionInput, OptionRow, UnitRow


@dataclass(frozen=True)
class AggOption:
    """Aggregated option result inside a contest snapshot."""

    option: OptionRow
    party_key: str | None
    votes: int | None
    share_percent: float | None


@dataclass(frozen=True)
class AggContest:
    """Aggregated contest turnout and option votes on one counting basis."""

    contest: ContestRow
    leads: bool
    basis: Basis
    turnout: dict[str, Any]
    valid: int | None
    options: tuple[AggOption, ...]
    by_party: Mapping[str, AggOption]
    declared_party_keys: frozenset[str] = frozenset()
    declared_printed_names: frozenset[str] = frozenset()
    valid_derived_from_options: bool = False


def is_leading_contest(contest: ContestRow, all_contests: Sequence[ContestRow]) -> bool:
    """Return whether ``contest`` is the single leading contest of its election."""
    for preferred in ("second_vote", "single", "question"):
        matching = [c for c in all_contests if c.kind == preferred]
        if matching:
            return contest.kind == preferred and contest.position == min(
                c.position for c in matching
            )
    return contest.position == min(c.position for c in all_contests)


def sum_strict(values: Sequence[int | None]) -> int | None:
    """Sum integer values strictly, returning ``None`` if empty or any element is ``None``."""
    if not values or any(v is None for v in values):
        return None
    return sum(v for v in values if v is not None)


def active_positions_map(election: ElectionInput) -> dict[tuple[str, int], frozenset[int]] | None:
    """Return active option positions per contest, or ``None`` when no units exist."""
    all_units = (*election.units, *election.printed_totals)
    if not all_units:
        return None
    result: dict[tuple[str, int], frozenset[int]] = {}
    for contest in election.contests:
        ckey = (contest.kind, contest.position)
        matched_ucs = [
            uc
            for unit in all_units
            for uc in unit.contests
            if (uc.contest_kind, uc.contest_position) == ckey
        ]
        unit_count = len(matched_ucs)
        totals: dict[int, int] = {}
        seen_counts: dict[int, int] = {}
        has_extra: set[int] = set()
        for uc in matched_ucs:
            for v in uc.votes:
                if v.votes is not None:
                    totals[v.option_position] = totals.get(v.option_position, 0) + v.votes
                    seen_counts[v.option_position] = seen_counts.get(v.option_position, 0) + 1
                elif v.printed_share is not None:
                    has_extra.add(v.option_position)
            if uc.seats is not None:
                for so in uc.seats.options:
                    if any((x or 0) > 0 for x in (so.seats, so.direct_seats, so.women, so.men)):
                        has_extra.add(so.option_position)
        result[ckey] = (
            frozenset(pos for pos, val in totals.items() if val != 0)
            | frozenset(pos for pos, cnt in seen_counts.items() if 0 < cnt < unit_count)
            | frozenset(has_extra)
        )
    return result


def _build_turnout_dict(
    *,
    basis: Basis,
    entitled: int | None,
    with_card: int | None,
    voters: int | None,
    invalid: int | None,
    valid: int | None,
    suppress_percentages: bool = False,
    suppress_turnout_only: bool = False,
    turnout_reason: BilingualText | None = None,
) -> dict[str, Any]:
    if basis == "postal":
        eff_entitled = None if entitled in (None, 0) else entitled
        eff_with_card = None if with_card in (None, 0) else with_card
    else:
        eff_entitled = entitled
        eff_with_card = with_card

    if suppress_percentages:
        turnout_pct = None
        bb_pct = None
        card_pct = None
    else:
        turnout_pct = (
            None
            if suppress_turnout_only
            else (round_percent(voters, eff_entitled) if basis == "all" else None)
        )
        bb_pct = (
            None
            if suppress_turnout_only
            else (round_percent(voters, eff_entitled) if basis == "ballot_box" else None)
        )
        card_pct = (
            round_percent(eff_with_card, eff_entitled)
            if basis != "postal" and eff_with_card is not None
            else None
        )
    out: dict[str, Any] = {
        "basis": basis,
        "entitled": eff_entitled,
        "voters": voters,
        "turnout_percent": turnout_pct,
        "turnout_of_100": turnout_of_100(
            {
                "basis": basis,
                "entitled": eff_entitled,
                "voters": voters,
                "turnout_percent": turnout_pct,
            }
        ),
        "ballot_box_percent": bb_pct,
        "with_card": eff_with_card,
        "with_card_percent": card_pct,
        "invalid": invalid,
        "valid": valid,
    }
    if turnout_reason is not None and turnout_pct is None and bb_pct is None:
        out["turnout_reason"] = turnout_reason.to_dict()
    return out


def aggregate_contest(
    contest: ContestRow,
    units: Sequence[UnitRow],
    *,
    basis: Basis,
    leads: bool,
    option_party_map: Mapping[tuple[str, int, int], str | None],
    active_positions: frozenset[int] | None = None,
    suppress_percentages: bool = False,
    suppress_turnout_percentages: bool = False,
    turnout_reason: BilingualText | None = None,
) -> AggContest:
    """Aggregate one contest over ``units`` on ``basis``."""
    ckey = (contest.kind, contest.position)
    matched = [
        (
            unit,
            next(
                (uc for uc in unit.contests if (uc.contest_kind, uc.contest_position) == ckey),
                None,
            ),
        )
        for unit in units
    ]
    non_postal = [(u, uc) for u, uc in matched if u.kind != "postal"]
    entitled_src = non_postal if non_postal else matched

    entitled = sum_strict([None if uc is None else uc.turnout.entitled for _, uc in entitled_src])
    with_card = sum_strict(
        [None if uc is None else uc.turnout.entitled_with_card for _, uc in entitled_src]
    )
    voters = sum_strict([None if uc is None else uc.turnout.voters for _, uc in matched])
    invalid = sum_strict([None if uc is None else uc.turnout.invalid for _, uc in matched])
    valid = sum_strict([None if uc is None else uc.turnout.valid for _, uc in matched])

    unit_votes_by_opt: dict[int, list[int | None]] = {opt.position: [] for opt in contest.options}
    printed_shares: dict[int, str] = {}
    for _, uc in matched:
        by_pos = {} if uc is None else {v.option_position: v for v in uc.votes}
        for opt in contest.options:
            vote_row = by_pos.get(opt.position)
            if vote_row is None:
                unit_votes_by_opt[opt.position].append(None)
            elif vote_row.votes is not None:
                unit_votes_by_opt[opt.position].append(vote_row.votes)
            else:
                unit_votes_by_opt[opt.position].append(None)
                if vote_row.printed_share is not None and len(matched) == 1:
                    printed_shares[opt.position] = vote_row.printed_share

    # Sources such as PC-Wahl arrays do not store a separate valid-votes column
    # (their rendering scripts sum all option votes). When no unit prints valid
    # votes, every option has a complete integer count, and votes_per_voter <= 1,
    # sum the option votes so shares and valid totals match the official page.
    valid_derived = False
    if (
        valid is None
        and matched
        and contest.options
        and contest.votes_per_voter in (None, 1)
        and all(uc is not None and uc.turnout.valid is None for _, uc in matched)
    ):
        opt_totals = [sum_strict(unit_votes_by_opt[opt.position]) for opt in contest.options]
        if all(total is not None for total in opt_totals):
            derived_valid = sum(total for total in opt_totals if total is not None)
            if voters is None or derived_valid <= voters:
                valid = derived_valid
                valid_derived = True

    turnout_dict = _build_turnout_dict(
        basis=basis,
        entitled=entitled,
        with_card=with_card,
        voters=voters,
        invalid=invalid,
        valid=valid,
        suppress_percentages=suppress_percentages,
        suppress_turnout_only=suppress_turnout_percentages,
        turnout_reason=turnout_reason,
    )

    agg_options: list[AggOption] = []
    declared_pkeys: set[str] = set()
    declared_pnames: set[str] = set()
    for opt in contest.options:
        pkey = option_party_map[(contest.kind, contest.position, opt.position)]
        if pkey is not None:
            declared_pkeys.add(pkey)
        else:
            declared_pnames.add(opt.printed_name.strip().casefold())
        if active_positions is not None and opt.position not in active_positions:
            continue
        opt_votes = sum_strict(unit_votes_by_opt[opt.position])
        if suppress_percentages:
            share = None
        elif opt_votes is not None:
            share = round_percent(opt_votes, valid)
        elif opt.position in printed_shares:
            share = round_decimal_str(printed_shares[opt.position])
        else:
            share = None
        agg_options.append(
            AggOption(option=opt, party_key=pkey, votes=opt_votes, share_percent=share)
        )

    agg_options.sort(
        key=lambda o: (
            -(o.votes if o.votes is not None else -1),
            o.option.printed_name.casefold(),
            o.option.printed_name,
        )
    )
    by_party = {o.party_key: o for o in agg_options if o.party_key is not None}
    return AggContest(
        contest=contest,
        leads=leads,
        basis=basis,
        turnout=turnout_dict,
        valid=valid,
        options=tuple(agg_options),
        by_party=by_party,
        declared_party_keys=frozenset(declared_pkeys),
        declared_printed_names=frozenset(declared_pnames),
        valid_derived_from_options=valid_derived,
    )


__all__ = [
    "AggContest",
    "AggOption",
    "active_positions_map",
    "aggregate_contest",
    "is_leading_contest",
    "sum_strict",
]
