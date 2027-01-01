"""Pure pre-aggregation and validation of elections for ``wahlen.answers``.

Turns plain ``ElectionInput`` rows into checked, pre-aggregated snapshots for
municipality totals, municipality ballot-box totals, places and units.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from election_files import ElectionKind, ResultStatus
from malenter.freeze import ProblemError
from malenter.instance import AreaConfig, ars_on_date
from wahlen.aggregate import (
    AggContest,
    AggOption,
    active_positions_map,
    aggregate_contest,
    is_leading_contest,
)
from wahlen.checks import AcceptedCheck, CheckResult, run_election_checks
from wahlen.contest_continuations import (
    ActiveContestTransition,
    BallotStructureBreak,
    ContestContinuationRegistry,
    load_contest_continuations,
)
from wahlen.council import CouncilConfig, validate_council_seats_against_elections
from wahlen.math_rules import ElectionAnomalies, inspect_anomalies, resolve_postal_basis
from wahlen.model import (
    Basis,
    BilingualText,
    ContestRow,
    ElectionInput,
    GapDef,
    ReleaseMeta,
    SeatsRow,
    UnitContestRow,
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
from wahlen.references import (
    OfficialExpectedTotal,
    PreparedReference,
    ReferenceRegistry,
    load_reference_registry,
)
from wahlen.references_compare import prepare_reference
from wahlen.seats import extract_election_seats, name_seat_groups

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

READER_NOTE_VALID_DERIVED_FROM_OPTIONS = BilingualText(
    de="Die amtliche Datei nennt keine eigene Zahl der gültigen Stimmen; die gültigen Stimmen sind die Summe der ausgezählten Wahlvorschläge.",
    en="The official file states no separate count of valid votes; the valid-vote figure is the sum of the reported options.",
)
REASON_REFERENCE_NOT_LOADED = BilingualText(
    de="Für diese Wahl liegt kein Vergleichsergebnis eines größeren Gebiets vor.",
    en="No larger-area reference result is on file for this election.",
)
REASON_REFERENCE_READ_ERROR = BilingualText(
    de="Die übergeordnete Referenzdatei konnte nicht vollständig eingelesen werden; daher wird kein Vergleichsergebnis ausgewiesen.",
    en="The larger-area reference file could not be read completely, so no comparison result is shown.",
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
    turnout_extra_refusal: BilingualText | None = None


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
    result_status: ResultStatus = "unstated"
    seats: SeatsRow | None = None
    reader_notes: tuple[BilingualText, ...] = ()
    references: tuple[PreparedReference, ...] = ()
    references_reason: BilingualText | None = None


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
    active_continuations: Mapping[ElectionKind, ActiveContestTransition] = field(
        default_factory=dict
    )
    ballot_breaks: Mapping[ElectionKind, BallotStructureBreak] = field(default_factory=dict)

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


def _resolve_effective_result_status(
    election: ElectionInput,
    checks: Sequence[CheckResult],
) -> ResultStatus:
    """Adopt 'final' from agreeing second sources only when the primary is unstated."""
    if election.result_status != "unstated":
        return election.result_status
    sec_chk = next((c for c in checks if c.name == "second_source"), None)
    if sec_chk is None or sec_chk.passed is not True:
        return "unstated"
    sec_statuses = {
        sec.result_status for sec in election.second_sources if sec.result_status != "unstated"
    }
    if sec_statuses == {"final"}:
        return "final"
    return "unstated"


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
    return "seats_only" if seats is not None else "none"


def _uc_has_vote_data(uc: UnitContestRow) -> bool:
    if any(v.votes is not None or v.printed_share is not None for v in uc.votes):
        return True
    t = uc.turnout
    return any(x is not None for x in (t.entitled, t.voters, t.invalid, t.valid))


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
            if any(
                (uc.contest_kind, uc.contest_position) == ckey and _uc_has_vote_data(uc)
                for uc in u.contests
            )
        ]
        t_with = [
            u
            for u in election.printed_totals
            if any(
                (uc.contest_kind, uc.contest_position) == ckey and _uc_has_vote_data(uc)
                for uc in u.contests
            )
        ]
        active = None if active_by_contest is None else active_by_contest.get(ckey)

        all_bb = [u for u in election.units if u.kind == "ballot_box"]
        all_parts = [u for u in election.units if u.kind == "municipality_part"]
        all_postal = [u for u in election.units if u.kind == "postal"]
        bb_units = all_bb if any(u.kind == "ballot_box" for u in u_with) else []
        part_units = all_parts if any(u.kind == "municipality_part" for u in u_with) else []
        postal_units = (
            all_postal
            if any(u.kind == "postal" for u in u_with)
            else [u for u in t_with if u.kind == "postal"]
        )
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

        res = resolve_postal_basis(
            (*bb_units, *part_units, *postal_units, *total_units),
            anomalies,
            municipality=True,
        )
        if res.units:
            result_list.append(_agg(res.units, res.basis, suppress_pct=res.suppress_percentages))
        if res.ballot_box_units:
            bb_list.append(_agg(res.ballot_box_units, "ballot_box"))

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
    reference_registry: ReferenceRegistry | None = None,
    official_totals: Mapping[tuple[str, ElectionKind, int], OfficialExpectedTotal] | None = None,
    contest_continuations: ContestContinuationRegistry | None = None,
) -> PreparedWahlenData:
    """Validate, check and pre-aggregate ``elections`` into ``PreparedWahlenData``."""
    ordered_inputs = sorted(elections, key=lambda e: (e.election_date, e.round, e.slug))
    validate_no_unexplained_election_gaps(ordered_inputs, places_config)
    ref_reg = load_reference_registry() if reference_registry is None else reference_registry

    prepared_list: list[PreparedElection] = []
    used_party_keys: set[str] = set()
    elections_with_seats: list[ElectionInput] = []

    for election in ordered_inputs:
        election_ars = ars_on_date(area, election.election_date)
        state_prefix = election_ars.strip()[:2] or None
        checks = run_election_checks(
            election,
            places_config=places_config,
            party_registry=party_registry,
            accepted_checks=accepted_checks,
            official_totals=official_totals,
            state_prefix=state_prefix,
            area_key_tried=election_ars,
        )
        active_by_contest = active_positions_map(election)
        option_party_map = party_registry.for_election(
            election.kind,
            state_prefix=state_prefix,
            election_date=election.election_date,
        ).map_contests(
            election.contests,
            election=election.slug,
            active_positions=active_by_contest,
        )
        seats = extract_election_seats(
            election,
            option_party_map,
            party_registry=party_registry,
            state_prefix=state_prefix,
        )
        if seats is not None:
            seats = name_seat_groups(seats, party_registry)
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
            p_res = resolve_postal_basis(rp.units, anomalies, municipality=False)
            p_basis = p_res.basis
            p_suppress = p_res.suppress_percentages
            p_suppress_turnout = p_res.suppress_turnout_percentages
            p_turnout_refusal = anomalies.place_turnout_extra_refusal(rp.units)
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
                    suppress_turnout_percentages=p_suppress_turnout,
                    turnout_reason=p_turnout_refusal if p_suppress_turnout else None,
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
                    turnout_extra_refusal=p_turnout_refusal,
                )
            )

        prep_units: list[tuple[UnitRow, Basis, tuple[AggContest, ...]]] = []
        for unit in election.units:
            u_res = resolve_postal_basis((unit,), anomalies, municipality=False)
            ub = u_res.basis
            u_suppress = u_res.suppress_percentages
            u_suppress_turnout = u_res.suppress_turnout_percentages
            u_turnout_refusal = anomalies.place_turnout_extra_refusal((unit,))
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
                    suppress_turnout_percentages=u_suppress_turnout,
                    turnout_reason=u_turnout_refusal if u_suppress_turnout else None,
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
        if (
            any(c.valid_derived_from_options for c in result_contests)
            and READER_NOTE_VALID_DERIVED_FROM_OPTIONS not in reader_notes
        ):
            reader_notes.append(READER_NOTE_VALID_DERIVED_FROM_OPTIONS)

        source_ids = {src.id for src in election.sources}
        source_id_by_sha = {src.sha256: src.id for src in election.sources}
        prepared_refs = tuple(
            prepare_reference(
                ref_in,
                party_registry,
                source_id=(
                    ref_in.source_key
                    if ref_in.source_key in source_ids
                    else source_id_by_sha.get(ref_in.sha256, ref_in.source_key)
                ),
                scope_notes=ref_reg.scope_notes_for(
                    ref_in.area.key, ref_in.election_kind, ref_in.election_date
                ),
            )
            for ref_in in sorted(
                election.references,
                key=lambda r: (0 if r.area.level == "country" else 1, r.area.key),
            )
        )
        if prepared_refs:
            refs_reason: BilingualText | None = None
        elif election.reference_error is not None:
            refs_reason = REASON_REFERENCE_READ_ERROR
        else:
            _, absent_reason = ref_reg.expected_for(election.kind, election_ars)
            refs_reason = absent_reason or REASON_REFERENCE_NOT_LOADED

        effective_status = _resolve_effective_result_status(election, checks)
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
                result_status=effective_status,
                seats=seats,
                reader_notes=tuple(reader_notes),
                references=prepared_refs,
                references_reason=refs_reason,
            )
        )

    if council is not None:
        validate_council_seats_against_elections(council, elections_with_seats)
        council_seats_by_slug: dict[str, SeatsRow] = {
            council.election: replace(
                council.seats_for_election(),
                source_url=council.election_notice_url or council.source_url,
            )
        }
        for earlier_item in council.earlier:
            council_seats_by_slug.setdefault(
                earlier_item.election,
                replace(earlier_item.seats, source_url=earlier_item.source_url),
            )
        for idx, pe in enumerate(prepared_list):
            if (
                pe.seats is None
                and pe.election.kind == "municipal_council"
                and pe.election.slug in council_seats_by_slug
            ):
                pub_seats = council_seats_by_slug[pe.election.slug]
                seat_keys = frozenset(
                    g.party_key for g in pub_seats.groups if g.party_key is not None
                )
                used_party_keys.update(seat_keys)
                prepared_list[idx] = replace(
                    pe,
                    seats=pub_seats,
                    active_party_keys=pe.active_party_keys | seat_keys,
                )

    cont_reg = (
        load_contest_continuations() if contest_continuations is None else contest_continuations
    )
    active_continuations, ballot_breaks = cont_reg.evaluate(prepared_list, area)
    for idx, pe in enumerate(prepared_list):
        added: list[BilingualText] = []
        tr = active_continuations.get(pe.election.kind)
        if tr is not None and (
            pe.election.slug in tr.remapped_slugs or pe.election.slug in tr.first_to_slugs
        ):
            added.append(tr.reader_note())
        brk = ballot_breaks.get(pe.election.kind)
        if brk is not None and (
            pe.election.slug in brk.before_slugs or pe.election.slug in brk.first_after_slugs
        ):
            added.append(brk.reader_note())
        new_notes = tuple(n for n in added if n not in pe.reader_notes)
        if new_notes:
            prepared_list[idx] = replace(pe, reader_notes=(*new_notes, *pe.reader_notes))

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
        active_continuations=active_continuations,
        ballot_breaks=ballot_breaks,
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
