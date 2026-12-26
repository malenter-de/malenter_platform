"""Pure pre-aggregation and validation of elections for ``wahlen.answers``.

Turns plain ``ElectionInput`` rows into checked, pre-aggregated snapshots for
municipality totals, municipality ballot-box totals, places and units.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from malenter.freeze import ProblemError
from malenter.instance import AreaConfig
from wahlen.aggregate import (
    AggContest,
    AggOption,
    active_positions_map,
    aggregate_contest,
    is_leading_contest,
)
from wahlen.checks import AcceptedCheck, CheckResult, run_election_checks
from wahlen.council import CouncilConfig, validate_council_seats_against_elections
from wahlen.math_rules import ElectionAnomalies, inspect_anomalies, unit_basis
from wahlen.model import (
    Basis,
    BilingualText,
    ContestRow,
    ElectionInput,
    GapDef,
    ReleaseMeta,
    SeatsRow,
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
from wahlen.records import ComingConfig
from wahlen.seats import extract_election_seats

CoverageKind = Literal["districts", "municipality", "seats_only", "share_only", "none"]

CONTEST_SORT: Mapping[str, int] = {
    "second_vote": 0,
    "single": 1,
    "question": 2,
    "first_vote": 3,
}

_DEFAULT_COUNTY_NOTE_TEMPLATE = (
    "Dieses Ergebnis zeigt den Anteil der Gemeinde {area} an der Kreistagswahl. "
    "Die Sitze im Kreistag werden im gesamten Kreis vergeben und hier nicht ausgewiesen.",
    "This result shows {area}'s share of the county council election. "
    "County council seats are decided across the whole county and are not shown here.",
)


@dataclass(frozen=True)
class PreparedPlace:
    """Pre-aggregated place result inside one election."""

    place: PlaceDef
    period_index: int
    period: PlacePeriod
    evidence: BilingualText
    basis: Basis
    unit_numbers: tuple[str, ...]
    contests: tuple[AggContest, ...]
    counted_with_other: bool
    extra_refusal: BilingualText | None = None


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
    seats: SeatsRow | None = None
    reader_notes: tuple[BilingualText, ...] = ()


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
    coming: ComingConfig | None = None
    council: CouncilConfig | None = None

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


def _determine_coverage(election: ElectionInput, *, seats: SeatsRow | None) -> CoverageKind:
    if any(u.kind == "ballot_box" for u in election.units):
        return "districts"
    all_units = (*election.units, *election.printed_totals)
    if not all_units:
        return "seats_only" if seats is not None else "none"
    if any(v.votes is not None for u in all_units for uc in u.contests for v in uc.votes):
        return "municipality"
    if any(v.printed_share is not None for u in all_units for uc in u.contests for v in uc.votes):
        return "share_only"
    return "none"


def _municipality_contests_for_election(
    election: ElectionInput,
    anomalies: ElectionAnomalies,
    option_party_map: Mapping[tuple[str, int, int], str | None],
    active_by_contest: Mapping[tuple[str, int], frozenset[int]] | None,
) -> tuple[tuple[AggContest, ...], tuple[AggContest, ...]]:
    sorted_contests = sorted(
        election.contests,
        key=lambda c: (CONTEST_SORT.get(c.kind, 99), c.position),
    )
    result_list: list[AggContest] = []
    bb_list: list[AggContest] = []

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
        active = None if active_by_contest is None else active_by_contest.get(ckey)

        all_bb = [u for u in election.units if u.kind == "ballot_box"]
        all_postal = [u for u in election.units if u.kind == "postal"]
        bb_units = all_bb if any(u.kind == "ballot_box" for u in u_with) else []
        postal_units = all_postal if any(u.kind == "postal" for u in u_with) else []
        total_units = [u for u in (*u_with, *t_with) if u.kind == "total"]

        def _agg(
            units: Sequence[UnitRow],
            basis: Basis,
            *,
            suppress_pct: bool = False,
            _contest: ContestRow = contest,
            _leads: bool = leads,
            _active: frozenset[int] | None = active,
        ) -> AggContest:
            return aggregate_contest(
                _contest,
                units,
                basis=basis,
                leads=_leads,
                option_party_map=option_party_map,
                active_positions=_active,
                suppress_percentages=suppress_pct,
            )

        if anomalies.has_collects_other_postal:
            src_units = bb_units or (total_units[:1] if total_units else postal_units)
            if src_units:
                result_list.append(_agg(src_units, "unknown", suppress_pct=True))
            continue

        if anomalies.has_other_municipality_postal:
            if bb_units:
                result_list.append(_agg(bb_units, "without_postal", suppress_pct=True))
                bb_list.append(_agg(bb_units, "ballot_box"))
            elif total_units:
                result_list.append(_agg([total_units[0]], "unknown", suppress_pct=True))
            elif postal_units:
                result_list.append(_agg(postal_units, "unknown", suppress_pct=True))
            continue

        if bb_units:
            modes = {u.postal_mode for u in bb_units}
            if modes == {"included"} and not postal_units and not anomalies.has_joint_postal:
                result_list.append(_agg(bb_units, "all"))
            elif postal_units and not anomalies.has_joint_postal:
                result_list.append(_agg([*bb_units, *postal_units], "all"))
                bb_list.append(_agg(bb_units, "ballot_box"))
            else:
                result_list.append(_agg(bb_units, "without_postal"))
                bb_list.append(_agg(bb_units, "ballot_box"))
        elif total_units:
            primary_total = total_units[0]
            if (
                primary_total.postal_mode == "excluded"
                and postal_units
                and not anomalies.has_joint_postal
            ):
                result_list.append(_agg([primary_total, *postal_units], "all"))
                bb_list.append(_agg([primary_total], "ballot_box"))
            else:
                result_list.append(_agg([primary_total], unit_basis(primary_total)))
        elif postal_units:
            result_list.append(_agg(postal_units, "postal"))

    return tuple(result_list), tuple(bb_list)


def prepare_wahlen_data(
    *,
    release: ReleaseMeta,
    area: AreaConfig,
    elections: Sequence[ElectionInput],
    places_config: PlacesConfig,
    party_registry: PartyRegistry,
    gaps: Sequence[GapDef] = (),
    accepted_checks: Sequence[AcceptedCheck] = (),
    coming: ComingConfig | None = None,
    council: CouncilConfig | None = None,
) -> PreparedWahlenData:
    """Validate, check and pre-aggregate ``elections`` into ``PreparedWahlenData``."""
    ordered_inputs = sorted(elections, key=lambda e: (e.election_date, e.round, e.slug))
    validate_no_unexplained_election_gaps(ordered_inputs, places_config)

    prepared_list: list[PreparedElection] = []
    used_party_keys: set[str] = set()
    elections_with_seats: list[ElectionInput] = []

    for election in ordered_inputs:
        checks = run_election_checks(
            election,
            places_config=places_config,
            party_registry=party_registry,
            accepted_checks=accepted_checks,
        )
        active_by_contest = active_positions_map(election)
        option_party_map = party_registry.map_contests(
            election.contests,
            election=election.slug,
            active_positions=active_by_contest,
        )
        seats = extract_election_seats(election, option_party_map)
        if seats is not None and election.seats is None:
            elections_with_seats.append(replace(election, seats=seats))
        else:
            elections_with_seats.append(election)

        resolution = resolve_election_places(election, places_config)
        anomalies = inspect_anomalies(election.notes, election.units)
        result_contests, bb_contests = _municipality_contests_for_election(
            election, anomalies, option_party_map, active_by_contest
        )
        sorted_contests = sorted(
            election.contests,
            key=lambda c: (CONTEST_SORT.get(c.kind, 99), c.position),
        )

        prep_places: list[PreparedPlace] = []
        for rp in resolution.places:
            p_suppress = anomalies.place_collects_other_postal(rp.units)
            if p_suppress:
                p_basis: Basis = "unknown"
            else:
                p_bases = {unit_basis(u) for u in rp.units}
                p_basis = next(iter(p_bases)) if len(p_bases) == 1 else "unknown"
            p_contests = tuple(
                aggregate_contest(
                    contest,
                    rp.units,
                    basis=p_basis,
                    leads=is_leading_contest(contest, election.contests),
                    option_party_map=option_party_map,
                    active_positions=(
                        None
                        if active_by_contest is None
                        else active_by_contest.get((contest.kind, contest.position))
                    ),
                    suppress_percentages=p_suppress,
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
                    extra_refusal=anomalies.place_extra_refusal(rp.units),
                )
            )

        prep_units: list[tuple[UnitRow, Basis, tuple[AggContest, ...]]] = []
        for unit in election.units:
            u_suppress = anomalies.unit_collects_other_postal(unit.source_ref)
            ub: Basis = "unknown" if u_suppress else unit_basis(unit)
            u_contests = tuple(
                aggregate_contest(
                    contest,
                    [unit],
                    basis=ub,
                    leads=is_leading_contest(contest, election.contests),
                    option_party_map=option_party_map,
                    active_positions=(
                        None
                        if active_by_contest is None
                        else active_by_contest.get((contest.kind, contest.position))
                    ),
                    suppress_percentages=u_suppress,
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
        if seats is not None:
            el_party_keys |= frozenset(g.party_key for g in seats.groups if g.party_key is not None)
        used_party_keys.update(el_party_keys)

        reader_notes = list(election.reader_notes)
        if election.kind == "district_council" and not reader_notes:
            reader_notes.append(
                BilingualText(
                    de=_DEFAULT_COUNTY_NOTE_TEMPLATE[0].format(area=area.name),
                    en=_DEFAULT_COUNTY_NOTE_TEMPLATE[1].format(area=area.name),
                )
            )
        for anom_note in anomalies.reader_notes():
            if anom_note not in reader_notes:
                reader_notes.append(anom_note)

        prepared_list.append(
            PreparedElection(
                election=election,
                coverage=_determine_coverage(election, seats=seats),
                anomalies=anomalies,
                checks=checks,
                resolution=resolution,
                result_contests=result_contests,
                ballot_box_contests=bb_contests,
                places=tuple(prep_places),
                units=tuple(prep_units),
                active_party_keys=el_party_keys,
                seats=seats,
                reader_notes=tuple(reader_notes),
            )
        )

    if council is not None:
        validate_council_seats_against_elections(council, elections_with_seats)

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
        coming=coming,
        council=council,
    )


__all__ = [
    "CONTEST_SORT",
    "AggContest",
    "AggOption",
    "CoverageKind",
    "PreparedElection",
    "PreparedPlace",
    "PreparedWahlenData",
    "is_leading_contest",
    "prepare_wahlen_data",
]
