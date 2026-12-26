"""Data and mapping checks for ``wahlen``.

Implements the checks declared in ``spec/draft/wahlen/README.md`` that federal
and compatible readings allow:
- ``votes_equal_valid``
- ``ballots_equal_voters``
- ``voters_within_entitled``
- ``units_equal_total`` (when printed totals and units share a comparable contest)
- ``second_source`` (when one or more second official sources share a comparable contest)
- ``places_complete``
- ``options_mapped``

A check that compared nothing is omitted rather than published as passed.
Any red check stops the run unless the instance names ``(election, check)``
with a non-empty reason; even when accepted, ``passed`` remains ``False`` in
the answer with the reason attached.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from wahlen.math_rules import inspect_anomalies, unit_basis
from wahlen.model import Basis, ContestRow, ElectionInput, UnitContestRow, UnitRow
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


def _check_votes_equal_valid(election: ElectionInput) -> CheckResult | None:
    compared_any = False
    mismatches: list[str] = []
    for unit in (*election.units, *election.printed_totals):
        for uc in unit.contests:
            if uc.turnout.valid is None or not uc.votes:
                continue
            if all(v.votes is None for v in uc.votes):
                continue
            compared_any = True
            total_votes = sum(v.votes for v in uc.votes if v.votes is not None)
            if total_votes != uc.turnout.valid:
                mismatches.append(
                    f"unit {unit.number or 'total'} ({unit.source_ref}) {uc.contest_kind}: "
                    f"option sum {total_votes} != valid {uc.turnout.valid}"
                )
    if not compared_any:
        return None
    if mismatches:
        return CheckResult(name="votes_equal_valid", passed=False, note="; ".join(mismatches[:5]))
    return CheckResult(name="votes_equal_valid", passed=True, note=None)


def _check_ballots_equal_voters(election: ElectionInput) -> CheckResult | None:
    compared_any = False
    mismatches: list[str] = []
    for unit in (*election.units, *election.printed_totals):
        for uc in unit.contests:
            t = uc.turnout
            if t.voters is None or t.valid is None or t.invalid is None:
                continue
            compared_any = True
            if t.valid + t.invalid != t.voters:
                mismatches.append(
                    f"unit {unit.number or 'total'} ({unit.source_ref}) {uc.contest_kind}: "
                    f"valid ({t.valid}) + invalid ({t.invalid}) != voters ({t.voters})"
                )
    if not compared_any:
        return None
    if mismatches:
        return CheckResult(
            name="ballots_equal_voters", passed=False, note="; ".join(mismatches[:5])
        )
    return CheckResult(name="ballots_equal_voters", passed=True, note=None)


def _check_voters_within_entitled(election: ElectionInput) -> CheckResult | None:
    compared_any = False
    mismatches: list[str] = []
    for unit in (*election.units, *election.printed_totals):
        if unit.kind == "postal":
            continue
        for uc in unit.contests:
            t = uc.turnout
            if t.voters is None or t.entitled is None:
                continue
            compared_any = True
            if t.voters > t.entitled:
                mismatches.append(
                    f"unit {unit.number or 'total'} ({unit.source_ref}) {uc.contest_kind}: "
                    f"voters ({t.voters}) > entitled ({t.entitled})"
                )
    if not compared_any:
        return None
    if mismatches:
        return CheckResult(
            name="voters_within_entitled", passed=False, note="; ".join(mismatches[:5])
        )
    return CheckResult(name="voters_within_entitled", passed=True, note=None)


def _strict_sum_opt(values: Sequence[int | None]) -> int | None:
    if not values or any(v is None for v in values):
        return None
    return sum(v for v in values if v is not None)


def _contest_unit_sums(
    units: Sequence[UnitRow],
    contest: ContestRow,
) -> tuple[int | None, int | None, int | None, dict[int, int | None]]:
    ckey = (contest.kind, contest.position)
    matched: list[tuple[UnitRow, UnitContestRow | None]] = [
        (
            unit,
            next(
                (uc for uc in unit.contests if (uc.contest_kind, uc.contest_position) == ckey), None
            ),
        )
        for unit in units
    ]
    non_postal = [(u, uc) for u, uc in matched if u.kind != "postal"]
    entitled = _strict_sum_opt(
        [None if uc is None else uc.turnout.entitled for _, uc in non_postal]
    )
    voters = _strict_sum_opt([None if uc is None else uc.turnout.voters for _, uc in matched])
    valid = _strict_sum_opt([None if uc is None else uc.turnout.valid for _, uc in matched])
    by_opt: dict[int, int | None] = {}
    for opt in contest.options:
        opt_vals: list[int | None] = []
        for _, uc in matched:
            if uc is None:
                opt_vals.append(None)
                continue
            found = next((v.votes for v in uc.votes if v.option_position == opt.position), None)
            opt_vals.append(found)
        by_opt[opt.position] = _strict_sum_opt(opt_vals)
    return entitled, voters, valid, by_opt


def _check_units_equal_total(election: ElectionInput) -> CheckResult | None:
    if not election.printed_totals or not election.units:
        return None
    anomalies = inspect_anomalies(election.notes, election.units)
    compared_any = False
    mismatches: list[str] = []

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
                continue
            if anomalies.has_joint_postal and total_unit.postal_mode == "included":
                continue

            if total_unit.postal_mode == "included":
                subset = matching_units
            elif total_unit.postal_mode == "excluded":
                subset = [u for u in matching_units if u.kind != "postal"]
            else:
                continue

            contest = next(c for c in election.contests if (c.kind, c.position) == contest_key)
            sum_ent, sum_vot, sum_val, sum_opts = _contest_unit_sums(subset, contest)
            if total_uc.turnout.entitled is not None and sum_ent is not None:
                compared_any = True
                if sum_ent != total_uc.turnout.entitled:
                    mismatches.append(
                        f"{total_uc.contest_kind} entitled: units {sum_ent} != total {total_uc.turnout.entitled}"
                    )
            if total_uc.turnout.voters is not None and sum_vot is not None:
                compared_any = True
                if sum_vot != total_uc.turnout.voters:
                    mismatches.append(
                        f"{total_uc.contest_kind} voters: units {sum_vot} != total {total_uc.turnout.voters}"
                    )
            if total_uc.turnout.valid is not None and sum_val is not None:
                compared_any = True
                if sum_val != total_uc.turnout.valid:
                    mismatches.append(
                        f"{total_uc.contest_kind} valid: units {sum_val} != total {total_uc.turnout.valid}"
                    )
            for vote in total_uc.votes:
                unit_opt_sum = sum_opts.get(vote.option_position)
                if vote.votes is not None and unit_opt_sum is not None:
                    compared_any = True
                    if unit_opt_sum != vote.votes:
                        mismatches.append(
                            f"{total_uc.contest_kind} option {vote.option_position}: "
                            f"units {unit_opt_sum} != total {vote.votes}"
                        )

    if not compared_any:
        return None
    if mismatches:
        return CheckResult(name="units_equal_total", passed=False, note="; ".join(mismatches[:5]))
    return CheckResult(name="units_equal_total", passed=True, note=None)


def _effective_contest_summary(
    election: ElectionInput,
    registry: PartyRegistry,
) -> dict[str, tuple[Basis, bool, int | None, int | None, int | None, dict[str, int]]]:
    anomalies = inspect_anomalies(election.notes, election.units)
    summary: dict[str, tuple[Basis, bool, int | None, int | None, int | None, dict[str, int]]] = {}
    for contest in election.contests:
        ckey = (contest.kind, contest.position)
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
        bb_units = [u for u in u_with if u.kind == "ballot_box"]
        postal_units = [u for u in u_with if u.kind == "postal"]
        total_units = [u for u in (*u_with, *t_with) if u.kind == "total"]

        if bb_units:
            modes = {u.postal_mode for u in bb_units}
            if modes == {"included"} and not postal_units and not anomalies.has_joint_postal:
                source_units = bb_units
                basis: Basis = "all"
            elif postal_units and not anomalies.has_joint_postal:
                source_units = [*bb_units, *postal_units]
                basis = "all"
            else:
                source_units = bb_units
                basis = "without_postal"
        elif total_units:
            primary_total = total_units[0]
            if (
                primary_total.postal_mode == "excluded"
                and postal_units
                and not anomalies.has_joint_postal
            ):
                source_units = [primary_total, *postal_units]
                basis = "all"
            else:
                source_units = [primary_total]
                basis = unit_basis(primary_total)
        elif postal_units:
            source_units = postal_units
            basis = "postal"
        else:
            continue

        matched = [
            (
                u,
                next(
                    (uc for uc in u.contests if (uc.contest_kind, uc.contest_position) == ckey),
                    None,
                ),
            )
            for u in source_units
        ]
        non_postal = [(u, uc) for u, uc in matched if u.kind != "postal"]
        entitled = _strict_sum_opt(
            [None if uc is None else uc.turnout.entitled for _, uc in non_postal]
        )
        voters = _strict_sum_opt([None if uc is None else uc.turnout.voters for _, uc in matched])
        valid = _strict_sum_opt([None if uc is None else uc.turnout.valid for _, uc in matched])

        votes_by_party: dict[str, int] = {}
        for opt in contest.options:
            opt_vals: list[int | None] = []
            for _, uc in matched:
                if uc is None:
                    opt_vals.append(None)
                    continue
                found = next((v.votes for v in uc.votes if v.option_position == opt.position), None)
                opt_vals.append(found)
            opt_sum = _strict_sum_opt(opt_vals)
            if opt_sum is None:
                continue
            pkey = registry.lookup(opt) or f"__unmapped__:{opt.printed_name}"
            votes_by_party[pkey] = votes_by_party.get(pkey, 0) + opt_sum

        summary[contest.kind] = (
            basis,
            anomalies.has_joint_postal,
            entitled,
            voters,
            valid,
            votes_by_party,
        )
    return summary


def _check_second_sources(
    election: ElectionInput,
    registry: PartyRegistry,
) -> CheckResult | None:
    if not election.second_sources:
        return None
    primary_sum = _effective_contest_summary(election, registry)
    compared_any = False
    mismatches: list[str] = []

    for idx, second in enumerate(election.second_sources, start=1):
        second_sum = _effective_contest_summary(second, registry)
        label = second.sources[0].id if second.sources else f"second_source[{idx}]"
        for c_kind in sorted(set(primary_sum) | set(second_sum)):
            if c_kind not in primary_sum or c_kind not in second_sum:
                continue
            p_basis, p_jp, p_ent, p_vot, p_val, p_votes = primary_sum[c_kind]
            s_basis, s_jp, s_ent, s_vot, s_val, s_votes = second_sum[c_kind]
            if p_basis == "unknown" or s_basis == "unknown" or p_jp or s_jp or p_basis != s_basis:
                continue
            has_ent_cmp = p_ent is not None and s_ent is not None
            has_vot_cmp = p_vot is not None and s_vot is not None
            has_val_cmp = p_val is not None and s_val is not None
            shared_keys = sorted(set(p_votes) & set(s_votes))
            has_votes_cmp = bool(shared_keys)
            if not (has_ent_cmp or has_vot_cmp or has_val_cmp or has_votes_cmp):
                continue
            compared_any = True
            if has_ent_cmp and p_ent != s_ent:
                mismatches.append(f"{label} {c_kind} entitled: primary {p_ent} != second {s_ent}")
            if has_vot_cmp and p_vot != s_vot:
                mismatches.append(f"{label} {c_kind} voters: primary {p_vot} != second {s_vot}")
            if has_val_cmp and p_val != s_val:
                mismatches.append(f"{label} {c_kind} valid: primary {p_val} != second {s_val}")
            if has_votes_cmp:
                diff_keys = [k for k in shared_keys if p_votes[k] != s_votes[k]]
                if diff_keys:
                    mismatches.append(
                        f"{label} {c_kind} votes differ for {', '.join(diff_keys[:5])}"
                    )

    if not compared_any:
        return None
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

    Structural errors (unmapped ballot option, unknown note code, unit in two
    places or missing from places) raise directly. Red data checks raise
    ``CheckFailureError`` unless listed in ``accepted_checks`` with a non-empty
    reason. Checks that had nothing comparable to verify are omitted.
    """
    inspect_anomalies(election.notes, election.units)
    party_registry.map_contests(election.contests, election=election.slug)
    resolve_election_places(election, places_config)

    accepted_map: Mapping[str, str] = {
        acc.check: acc.reason
        for acc in accepted_checks
        if acc.election == election.slug and acc.reason.strip()
    }

    raw_results: list[CheckResult] = []
    for maybe in (
        _check_votes_equal_valid(election),
        _check_ballots_equal_voters(election),
        _check_voters_within_entitled(election),
        _check_units_equal_total(election),
        _check_second_sources(election, party_registry),
    ):
        if maybe is not None:
            raw_results.append(maybe)

    if any(u.kind == "ballot_box" for u in election.units):
        raw_results.append(CheckResult(name="places_complete", passed=True, note=None))
    if any(c.options for c in election.contests):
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
