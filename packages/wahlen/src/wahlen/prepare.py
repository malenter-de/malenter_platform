"""Pure pre-aggregation and validation of elections for ``wahlen.answers``.

Turns plain ``ElectionInput`` rows into checked, pre-aggregated snapshots for
municipality totals, municipality ballot-box totals, places and units.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from election_files import ContestKind
from malenter.freeze import ProblemError
from malenter.instance import AreaConfig
from wahlen.checks import AcceptedCheck, CheckResult, run_election_checks
from wahlen.math_rules import (
    ElectionAnomalies,
    inspect_anomalies,
    round_decimal_str,
    round_percent,
    unit_basis,
)
from wahlen.model import (
    Basis,
    ContestRow,
    ElectionInput,
    GapDef,
    OptionRow,
    ReleaseMeta,
    UnitRow,
)
from wahlen.parties import PartyIdentity, PartyRegistry
from wahlen.places import (
    ElectionPlaceResolution,
    PlaceDef,
    PlacePeriod,
    PlacesConfig,
    resolve_election_places,
    validate_no_unexplained_election_gaps,
)

CoverageKind = Literal["districts", "municipality", "seats_only", "share_only", "none"]

CONTEST_SORT: Mapping[str, int] = {
    "second_vote": 0,
    "single": 1,
    "question": 2,
    "first_vote": 3,
}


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


@dataclass(frozen=True)
class PreparedPlace:
    """Pre-aggregated place result inside one election."""

    place: PlaceDef
    period_index: int
    period: PlacePeriod
    evidence: str
    basis: Basis
    unit_numbers: tuple[str, ...]
    contests: tuple[AggContest, ...]
    counted_with_other: bool


@dataclass(frozen=True)
class PreparedElection:
    """Checked and pre-aggregated results of one election."""

    election: ElectionInput
    coverage: CoverageKind
    anomalies: ElectionAnomalies
    checks: tuple[CheckResult, ...]
    resolution: ElectionPlaceResolution
    result_contests: tuple[AggContest, ...]
    ballot_box_contests: tuple[AggContest, ...]
    places: tuple[PreparedPlace, ...]
    units: tuple[tuple[UnitRow, Basis, tuple[AggContest, ...]], ...]
    active_party_keys: frozenset[str]


@dataclass(frozen=True)
class PreparedWahlenData:
    """Validated, checked in-memory election dataset ready for answer generation."""

    release: ReleaseMeta
    area: AreaConfig
    elections: tuple[PreparedElection, ...]
    elections_by_slug: Mapping[str, PreparedElection]
    places_config: PlacesConfig
    party_registry: PartyRegistry
    gaps: tuple[GapDef, ...]
    parties_used: tuple[PartyIdentity, ...]

    def require_area(self, ars: str) -> AreaConfig:
        """Return ``self.area`` if ``ars`` matches, else raise ``ProblemError``."""
        if ars != self.area.ars:
            raise ProblemError(
                code="unknown_area",
                title="Unknown area",
                detail=f"No election results exist for area {ars!r}.",
                allowed=(self.area.ars,),
            )
        return self.area


def is_leading_contest(contest: ContestRow, all_contests: Sequence[ContestRow]) -> bool:
    """Return whether ``contest`` is the leading contest of its election."""
    kinds = {c.kind for c in all_contests}
    if "second_vote" in kinds:
        return contest.kind == "second_vote"
    if "single" in kinds:
        return contest.kind == "single"
    if "question" in kinds:
        return contest.kind == "question"
    return contest.position == min(c.position for c in all_contests)


def _sum_strict(values: Sequence[int | None]) -> int | None:
    if not values or any(v is None for v in values):
        return None
    return sum(v for v in values if v is not None)


def _build_turnout_dict(
    *,
    basis: Basis,
    entitled: int | None,
    with_card: int | None,
    voters: int | None,
    invalid: int | None,
    valid: int | None,
) -> dict[str, Any]:
    if basis == "postal":
        eff_entitled = None if entitled in (None, 0) else entitled
        eff_with_card = None if with_card in (None, 0) else with_card
    else:
        eff_entitled = entitled
        eff_with_card = with_card

    turnout_pct = round_percent(voters, eff_entitled) if basis == "all" else None
    bb_pct = round_percent(voters, eff_entitled) if basis == "ballot_box" else None
    card_pct = (
        round_percent(eff_with_card, eff_entitled)
        if basis != "postal" and eff_with_card is not None
        else None
    )
    return {
        "basis": basis,
        "entitled": eff_entitled,
        "voters": voters,
        "turnout_percent": turnout_pct,
        "ballot_box_percent": bb_pct,
        "with_card": eff_with_card,
        "with_card_percent": card_pct,
        "invalid": invalid,
        "valid": valid,
    }


def _aggregate_contest(
    contest: ContestRow,
    units: Sequence[UnitRow],
    *,
    basis: Basis,
    leads: bool,
    option_party_map: Mapping[tuple[str, int, int], str | None],
    active_positions: frozenset[int] | None = None,
) -> AggContest:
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

    entitled = _sum_strict([None if uc is None else uc.turnout.entitled for _, uc in entitled_src])
    with_card = _sum_strict(
        [None if uc is None else uc.turnout.entitled_with_card for _, uc in entitled_src]
    )
    voters = _sum_strict([None if uc is None else uc.turnout.voters for _, uc in matched])
    invalid = _sum_strict([None if uc is None else uc.turnout.invalid for _, uc in matched])
    valid = _sum_strict([None if uc is None else uc.turnout.valid for _, uc in matched])

    turnout_dict = _build_turnout_dict(
        basis=basis,
        entitled=entitled,
        with_card=with_card,
        voters=voters,
        invalid=invalid,
        valid=valid,
    )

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

    agg_options: list[AggOption] = []
    declared_pkeys: set[str] = set()
    for opt in contest.options:
        pkey = option_party_map[(contest.kind, contest.position, opt.position)]
        if pkey is not None:
            declared_pkeys.add(pkey)
        if active_positions is not None and opt.position not in active_positions:
            continue
        opt_votes = _sum_strict(unit_votes_by_opt[opt.position])
        if opt_votes is not None:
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
    )


def _determine_coverage(election: ElectionInput) -> CoverageKind:
    if any(u.kind == "ballot_box" for u in election.units):
        return "districts"
    all_units = (*election.units, *election.printed_totals)
    if not all_units:
        return "none"
    if any(v.votes is not None for u in all_units for uc in u.contests for v in uc.votes):
        return "municipality"
    if any(v.printed_share is not None for u in all_units for uc in u.contests for v in uc.votes):
        return "share_only"
    return "none"


def _active_option_positions(
    contest: ContestRow,
    all_units: Sequence[UnitRow],
) -> frozenset[int]:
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
    has_share: set[int] = set()
    for uc in matched_ucs:
        for v in uc.votes:
            if v.votes is not None:
                totals[v.option_position] = totals.get(v.option_position, 0) + v.votes
                seen_counts[v.option_position] = seen_counts.get(v.option_position, 0) + 1
            elif v.printed_share is not None:
                has_share.add(v.option_position)
    return (
        frozenset(pos for pos, val in totals.items() if val != 0)
        | frozenset(pos for pos, cnt in seen_counts.items() if 0 < cnt < unit_count)
        | frozenset(has_share)
    )


def _municipality_contests_for_election(
    election: ElectionInput,
    anomalies: ElectionAnomalies,
    option_party_map: Mapping[tuple[str, int, int], str | None],
) -> tuple[
    tuple[AggContest, ...], tuple[AggContest, ...], dict[tuple[ContestKind, int], frozenset[int]]
]:
    sorted_contests = sorted(
        election.contests,
        key=lambda c: (CONTEST_SORT.get(c.kind, 99), c.position),
    )
    result_list: list[AggContest] = []
    bb_list: list[AggContest] = []
    active_by_contest: dict[tuple[ContestKind, int], frozenset[int]] = {}

    for contest in sorted_contests:
        ckey = (contest.kind, contest.position)
        leads = is_leading_contest(contest, election.contests)
        u_with = [
            u
            for u in election.units
            if any((uc.contest_kind, uc.contest_position) == ckey for uc in u.contests)
        ]
        t_with = [
            u
            for u in election.printed_totals
            if any((uc.contest_kind, uc.contest_position) == ckey for uc in u.contests)
        ]
        active = _active_option_positions(contest, (*u_with, *t_with))
        active_by_contest[ckey] = active

        all_bb = [u for u in election.units if u.kind == "ballot_box"]
        all_postal = [u for u in election.units if u.kind == "postal"]
        bb_units = all_bb if any(u.kind == "ballot_box" for u in u_with) else []
        postal_units = all_postal if any(u.kind == "postal" for u in u_with) else []
        total_units = [u for u in (*u_with, *t_with) if u.kind == "total"]

        if bb_units:
            modes = {u.postal_mode for u in bb_units}
            if modes == {"included"} and not postal_units and not anomalies.has_joint_postal:
                result_list.append(
                    _aggregate_contest(
                        contest,
                        bb_units,
                        basis="all",
                        leads=leads,
                        option_party_map=option_party_map,
                        active_positions=active,
                    )
                )
            elif postal_units and not anomalies.has_joint_postal:
                result_list.append(
                    _aggregate_contest(
                        contest,
                        [*bb_units, *postal_units],
                        basis="all",
                        leads=leads,
                        option_party_map=option_party_map,
                        active_positions=active,
                    )
                )
                bb_list.append(
                    _aggregate_contest(
                        contest,
                        bb_units,
                        basis="ballot_box",
                        leads=leads,
                        option_party_map=option_party_map,
                        active_positions=active,
                    )
                )
            else:
                result_list.append(
                    _aggregate_contest(
                        contest,
                        bb_units,
                        basis="without_postal",
                        leads=leads,
                        option_party_map=option_party_map,
                        active_positions=active,
                    )
                )
                bb_list.append(
                    _aggregate_contest(
                        contest,
                        bb_units,
                        basis="ballot_box",
                        leads=leads,
                        option_party_map=option_party_map,
                        active_positions=active,
                    )
                )
        elif total_units:
            primary_total = total_units[0]
            if (
                primary_total.postal_mode == "excluded"
                and postal_units
                and not anomalies.has_joint_postal
            ):
                result_list.append(
                    _aggregate_contest(
                        contest,
                        [primary_total, *postal_units],
                        basis="all",
                        leads=leads,
                        option_party_map=option_party_map,
                        active_positions=active,
                    )
                )
                bb_list.append(
                    _aggregate_contest(
                        contest,
                        [primary_total],
                        basis="ballot_box",
                        leads=leads,
                        option_party_map=option_party_map,
                        active_positions=active,
                    )
                )
            else:
                result_list.append(
                    _aggregate_contest(
                        contest,
                        [primary_total],
                        basis=unit_basis(primary_total),
                        leads=leads,
                        option_party_map=option_party_map,
                        active_positions=active,
                    )
                )
        elif postal_units:
            result_list.append(
                _aggregate_contest(
                    contest,
                    postal_units,
                    basis="postal",
                    leads=leads,
                    option_party_map=option_party_map,
                    active_positions=active,
                )
            )

    return tuple(result_list), tuple(bb_list), active_by_contest


def prepare_wahlen_data(
    *,
    release: ReleaseMeta,
    area: AreaConfig,
    elections: Sequence[ElectionInput],
    places_config: PlacesConfig,
    party_registry: PartyRegistry,
    gaps: Sequence[GapDef] = (),
    accepted_checks: Sequence[AcceptedCheck] = (),
) -> PreparedWahlenData:
    """Validate, check and pre-aggregate ``elections`` into ``PreparedWahlenData``."""
    ordered_inputs = sorted(elections, key=lambda e: (e.election_date, e.round, e.slug))
    validate_no_unexplained_election_gaps(ordered_inputs, places_config)

    prepared_list: list[PreparedElection] = []
    used_party_keys: set[str] = set()

    for election in ordered_inputs:
        checks = run_election_checks(
            election,
            places_config=places_config,
            party_registry=party_registry,
            accepted_checks=accepted_checks,
        )
        option_party_map = party_registry.map_contests(election.contests, election=election.slug)
        resolution = resolve_election_places(election, places_config)
        anomalies = inspect_anomalies(election.notes, election.units)
        result_contests, bb_contests, active_by_contest = _municipality_contests_for_election(
            election, anomalies, option_party_map
        )
        sorted_contests = sorted(
            election.contests,
            key=lambda c: (CONTEST_SORT.get(c.kind, 99), c.position),
        )

        prep_places: list[PreparedPlace] = []
        for rp in resolution.places:
            p_bases = {unit_basis(u) for u in rp.units}
            p_basis: Basis = next(iter(p_bases)) if len(p_bases) == 1 else "unknown"
            p_contests = tuple(
                _aggregate_contest(
                    contest,
                    rp.units,
                    basis=p_basis,
                    leads=is_leading_contest(contest, election.contests),
                    option_party_map=option_party_map,
                    active_positions=active_by_contest[(contest.kind, contest.position)],
                )
                for contest in sorted_contests
                if any(
                    (uc.contest_kind, uc.contest_position) == (contest.kind, contest.position)
                    for u in rp.units
                    for uc in u.contests
                )
            )
            prep_places.append(
                PreparedPlace(
                    place=rp.place,
                    period_index=rp.period_index,
                    period=rp.period,
                    evidence=rp.period.evidence,
                    basis=p_basis,
                    unit_numbers=rp.unit_numbers,
                    contests=p_contests,
                    counted_with_other=anomalies.place_counted_with_other(rp.units),
                )
            )

        prep_units: list[tuple[UnitRow, Basis, tuple[AggContest, ...]]] = []
        for unit in election.units:
            ub = unit_basis(unit)
            u_contests = tuple(
                _aggregate_contest(
                    contest,
                    [unit],
                    basis=ub,
                    leads=is_leading_contest(contest, election.contests),
                    option_party_map=option_party_map,
                    active_positions=active_by_contest[(contest.kind, contest.position)],
                )
                for contest in sorted_contests
                if any(
                    (uc.contest_kind, uc.contest_position) == (contest.kind, contest.position)
                    for uc in unit.contests
                )
            )
            prep_units.append((unit, ub, u_contests))

        el_party_keys = frozenset(
            opt.party_key for c in result_contests for opt in c.options if opt.party_key is not None
        )
        used_party_keys.update(el_party_keys)

        prepared_list.append(
            PreparedElection(
                election=election,
                coverage=_determine_coverage(election),
                anomalies=anomalies,
                checks=checks,
                resolution=resolution,
                result_contests=result_contests,
                ballot_box_contests=bb_contests,
                places=tuple(prep_places),
                units=tuple(prep_units),
                active_party_keys=el_party_keys,
            )
        )

    parties_used = tuple(
        party_registry.parties_by_key[k]
        for k in sorted(used_party_keys)
        if k in party_registry.parties_by_key
    )
    sorted_gaps = tuple(sorted(gaps, key=lambda g: (g.from_date, g.kind, g.to_date)))

    return PreparedWahlenData(
        release=release,
        area=area,
        elections=tuple(prepared_list),
        elections_by_slug={pe.election.slug: pe for pe in prepared_list},
        places_config=places_config,
        party_registry=party_registry,
        gaps=sorted_gaps,
        parties_used=parties_used,
    )
