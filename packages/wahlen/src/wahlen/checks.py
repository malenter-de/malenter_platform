"""Data and mapping checks for ``wahlen``.

Implements the checks declared in ``spec/draft/wahlen/README.md`` that federal
and compatible readings allow:
- ``votes_equal_valid``
- ``ballots_equal_voters``
- ``voters_within_entitled``
- ``units_equal_total`` (when printed totals and units share a contest)
- ``second_source`` (when a second official source is supplied)
- ``places_complete``
- ``options_mapped``

Any red check stops the run unless the instance names ``(election, check)``
with a non-empty reason; even when accepted, ``passed`` remains ``False`` in
the answer with the reason attached.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from wahlen.math_rules import inspect_anomalies
from wahlen.model import ContestRow, ElectionInput, UnitRow
from wahlen.parties import PartyMappingError, PartyRegistry
from wahlen.places import PlaceAssignmentError, PlacesConfig, resolve_election_places


@dataclass(frozen=True)
class AcceptedCheck:
    """Instance declaration accepting a known red check with a stated reason."""

    election: str
    check: str
    reason: str


@dataclass(frozen=True)
class CheckResult:
    """Outcome of one check for one election."""

    name: str
    passed: bool
    note: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialise to the OpenAPI ``ElectionDetail.checks[]`` element."""
        return {
            "name": self.name,
            "passed": self.passed,
            "note": self.note,
        }


class CheckFailureError(ValueError):
    """Raised when one or more unaccepted checks fail for an election."""

    def __init__(self, election: str, failures: Sequence[CheckResult]) -> None:
        self.election = election
        self.failures = tuple(failures)
        summary = "; ".join(f"{f.name}: {f.note or 'failed'}" for f in self.failures)
        super().__init__(f"{election}: check(s) failed: {summary}")


def _check_votes_equal_valid(election: ElectionInput) -> CheckResult:
    mismatches: list[str] = []
    for unit in (*election.units, *election.printed_totals):
        for uc in unit.contests:
            if uc.turnout.valid is None:
                continue
            if not uc.votes:
                continue
            if all(v.votes is None for v in uc.votes):
                continue
            total_votes = sum(v.votes for v in uc.votes if v.votes is not None)
            if total_votes != uc.turnout.valid:
                mismatches.append(
                    f"unit {unit.number or 'total'} ({unit.source_ref}) {uc.contest_kind}: "
                    f"option sum {total_votes} != valid {uc.turnout.valid}"
                )
    if mismatches:
        return CheckResult(name="votes_equal_valid", passed=False, note="; ".join(mismatches[:5]))
    return CheckResult(name="votes_equal_valid", passed=True, note=None)


def _check_ballots_equal_voters(election: ElectionInput) -> CheckResult:
    mismatches: list[str] = []
    for unit in (*election.units, *election.printed_totals):
        for uc in unit.contests:
            t = uc.turnout
            if t.voters is None or t.valid is None or t.invalid is None:
                continue
            if t.valid + t.invalid != t.voters:
                mismatches.append(
                    f"unit {unit.number or 'total'} ({unit.source_ref}) {uc.contest_kind}: "
                    f"valid ({t.valid}) + invalid ({t.invalid}) != voters ({t.voters})"
                )
    if mismatches:
        return CheckResult(
            name="ballots_equal_voters", passed=False, note="; ".join(mismatches[:5])
        )
    return CheckResult(name="ballots_equal_voters", passed=True, note=None)


def _check_voters_within_entitled(election: ElectionInput) -> CheckResult:
    mismatches: list[str] = []
    for unit in (*election.units, *election.printed_totals):
        if unit.kind == "postal":
            continue
        for uc in unit.contests:
            t = uc.turnout
            if t.voters is None or t.entitled is None:
                continue
            if t.voters > t.entitled:
                mismatches.append(
                    f"unit {unit.number or 'total'} ({unit.source_ref}) {uc.contest_kind}: "
                    f"voters ({t.voters}) > entitled ({t.entitled})"
                )
    if mismatches:
        return CheckResult(
            name="voters_within_entitled", passed=False, note="; ".join(mismatches[:5])
        )
    return CheckResult(name="voters_within_entitled", passed=True, note=None)


def _contest_unit_sums(
    units: Sequence[UnitRow],
    contest: ContestRow,
) -> tuple[int, int, int, dict[int, int]]:
    entitled = 0
    voters = 0
    valid = 0
    by_opt: dict[int, int] = {}
    for unit in units:
        for uc in unit.contests:
            if (uc.contest_kind, uc.contest_position) != (contest.kind, contest.position):
                continue
            if unit.kind != "postal" and uc.turnout.entitled is not None:
                entitled += uc.turnout.entitled
            if uc.turnout.voters is not None:
                voters += uc.turnout.voters
            if uc.turnout.valid is not None:
                valid += uc.turnout.valid
            for vote in uc.votes:
                if vote.votes is not None:
                    by_opt[vote.option_position] = by_opt.get(vote.option_position, 0) + vote.votes
    return entitled, voters, valid, by_opt


def _check_units_equal_total(election: ElectionInput) -> CheckResult | None:
    if not election.printed_totals or not election.units:
        return None
    anomalies = inspect_anomalies(election.notes, election.units)
    compared_any = False
    mismatches: list[str] = []
    notes: list[str] = []

    for total_unit in election.printed_totals:
        if total_unit.kind != "total":
            continue
        for total_uc in total_unit.contests:
            contest_key = (total_uc.contest_kind, total_uc.contest_position)
            matching_units = [
                u
                for u in election.units
                if any((c.contest_kind, c.contest_position) == contest_key for c in u.contests)
            ]
            if not matching_units:
                continue
            if total_unit.postal_mode is None:
                notes.append(
                    f"{total_uc.contest_kind}: printed total postal_mode is null; not compared with units"
                )
                continue
            if anomalies.has_joint_postal and total_unit.postal_mode == "included":
                notes.append(
                    f"{total_uc.contest_kind}: joint postal district note present; not compared"
                )
                continue

            if total_unit.postal_mode == "included":
                subset = matching_units
            elif total_unit.postal_mode == "excluded":
                subset = [u for u in matching_units if u.kind != "postal"]
            else:
                continue

            compared_any = True
            contest = next(c for c in election.contests if (c.kind, c.position) == contest_key)
            sum_ent, sum_vot, sum_val, sum_opts = _contest_unit_sums(subset, contest)
            if total_uc.turnout.entitled is not None and sum_ent != total_uc.turnout.entitled:
                mismatches.append(
                    f"{total_uc.contest_kind} entitled: units {sum_ent} != total {total_uc.turnout.entitled}"
                )
            if total_uc.turnout.voters is not None and sum_vot != total_uc.turnout.voters:
                mismatches.append(
                    f"{total_uc.contest_kind} voters: units {sum_vot} != total {total_uc.turnout.voters}"
                )
            if total_uc.turnout.valid is not None and sum_val != total_uc.turnout.valid:
                mismatches.append(
                    f"{total_uc.contest_kind} valid: units {sum_val} != total {total_uc.turnout.valid}"
                )
            for vote in total_uc.votes:
                if vote.votes is not None and sum_opts.get(vote.option_position, 0) != vote.votes:
                    mismatches.append(
                        f"{total_uc.contest_kind} option {vote.option_position}: "
                        f"units {sum_opts.get(vote.option_position, 0)} != total {vote.votes}"
                    )

    if not compared_any and not notes:
        return None
    if mismatches:
        return CheckResult(name="units_equal_total", passed=False, note="; ".join(mismatches[:5]))
    return CheckResult(
        name="units_equal_total",
        passed=True,
        note="; ".join(notes) if notes else None,
    )


def _municipality_summary_by_party(
    election: ElectionInput,
    registry: PartyRegistry,
) -> dict[str, tuple[int | None, int | None, int | None, dict[str, int]]]:
    summary: dict[str, tuple[int | None, int | None, int | None, dict[str, int]]] = {}
    for contest in election.contests:
        ckey = (contest.kind, contest.position)
        source_units = [
            u
            for u in election.units
            if any((uc.contest_kind, uc.contest_position) == ckey for uc in u.contests)
        ]
        if not source_units:
            source_units = [
                u
                for u in election.printed_totals
                if any((uc.contest_kind, uc.contest_position) == ckey for uc in u.contests)
            ]
        if not source_units:
            continue
        entitled = 0
        voters = 0
        valid = 0
        has_ent = has_vot = has_val = False
        opt_lookup = {o.position: o for o in contest.options}
        votes_by_party: dict[str, int] = {}
        for unit in source_units:
            for uc in unit.contests:
                if (uc.contest_kind, uc.contest_position) != ckey:
                    continue
                if unit.kind != "postal" and uc.turnout.entitled is not None:
                    entitled += uc.turnout.entitled
                    has_ent = True
                if uc.turnout.voters is not None:
                    voters += uc.turnout.voters
                    has_vot = True
                if uc.turnout.valid is not None:
                    valid += uc.turnout.valid
                    has_val = True
                for vote in uc.votes:
                    if vote.votes is None:
                        continue
                    opt = opt_lookup[vote.option_position]
                    pkey = registry.lookup(opt) or f"__unmapped__:{opt.printed_name}"
                    votes_by_party[pkey] = votes_by_party.get(pkey, 0) + vote.votes
        summary[contest.kind] = (
            entitled if has_ent else None,
            voters if has_vot else None,
            valid if has_val else None,
            {k: v for k, v in votes_by_party.items() if v != 0},
        )
    return summary


def _check_second_source(
    election: ElectionInput,
    registry: PartyRegistry,
) -> CheckResult | None:
    if election.second_source is None:
        return None
    primary_sum = _municipality_summary_by_party(election, registry)
    second_sum = _municipality_summary_by_party(election.second_source, registry)
    mismatches: list[str] = []
    for c_kind in sorted(set(primary_sum) | set(second_sum)):
        if c_kind not in primary_sum or c_kind not in second_sum:
            mismatches.append(f"contest {c_kind} missing in one source")
            continue
        p_ent, p_vot, p_val, p_votes = primary_sum[c_kind]
        s_ent, s_vot, s_val, s_votes = second_sum[c_kind]
        if p_ent != s_ent:
            mismatches.append(f"{c_kind} entitled: primary {p_ent} != second {s_ent}")
        if p_vot != s_vot:
            mismatches.append(f"{c_kind} voters: primary {p_vot} != second {s_vot}")
        if p_val != s_val:
            mismatches.append(f"{c_kind} valid: primary {p_val} != second {s_val}")
        if p_votes != s_votes:
            diff_keys = sorted(
                k for k in set(p_votes) | set(s_votes) if p_votes.get(k) != s_votes.get(k)
            )
            mismatches.append(f"{c_kind} votes differ for {', '.join(diff_keys[:5])}")
    if mismatches:
        return CheckResult(name="second_source", passed=False, note="; ".join(mismatches[:5]))
    return CheckResult(name="second_source", passed=True, note=None)


def run_election_checks(
    election: ElectionInput,
    *,
    places_config: PlacesConfig,
    party_registry: PartyRegistry,
    accepted_checks: Sequence[AcceptedCheck] = (),
) -> tuple[CheckResult, ...]:
    """Run every applicable check on ``election`` and enforce acceptance rules.

    Structural errors (unmapped ballot option, unit in two places or missing
    from places) raise ``PartyMappingError`` or ``PlaceAssignmentError`` directly.
    Red data checks raise ``CheckFailureError`` unless listed in
    ``accepted_checks`` with a non-empty reason.
    """
    # Structural checks first: unmapped options and place errors must always stop
    # with their specific error naming the option or unit.
    party_registry.map_contests(election.contests, election=election.slug)
    resolve_election_places(election, places_config)

    accepted_map: Mapping[str, str] = {
        acc.check: acc.reason
        for acc in accepted_checks
        if acc.election == election.slug and acc.reason.strip()
    }

    raw_results: list[CheckResult] = [
        _check_votes_equal_valid(election),
        _check_ballots_equal_voters(election),
        _check_voters_within_entitled(election),
    ]
    units_total = _check_units_equal_total(election)
    if units_total is not None:
        raw_results.append(units_total)
    second_src = _check_second_source(election, party_registry)
    if second_src is not None:
        raw_results.append(second_src)
    raw_results.append(CheckResult(name="places_complete", passed=True, note=None))
    raw_results.append(CheckResult(name="options_mapped", passed=True, note=None))

    final_results: list[CheckResult] = []
    blocking_failures: list[CheckResult] = []
    for result in raw_results:
        if result.passed:
            final_results.append(result)
            continue
        accepted_reason = accepted_map.get(result.name)
        if accepted_reason is not None:
            combined_note = (
                f"{result.note} (accepted: {accepted_reason})"
                if result.note
                else f"accepted: {accepted_reason}"
            )
            final_results.append(CheckResult(name=result.name, passed=False, note=combined_note))
        else:
            final_results.append(result)
            blocking_failures.append(result)

    if blocking_failures:
        raise CheckFailureError(election.slug, blocking_failures)

    return tuple(final_results)


__all__ = [
    "AcceptedCheck",
    "CheckFailureError",
    "CheckResult",
    "PartyMappingError",
    "PlaceAssignmentError",
    "run_election_checks",
]
