"""Data and mapping checks for ``wahlen``.

Implements the checks declared in ``spec/release/wahlen/README.md`` and
``spec/api/wahlen.openapi.yaml`` that federal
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
from typing import Literal

from election_files import ElectionKind
from wahlen import model as _wahlen_model
from wahlen.aggregate import active_positions_map
from wahlen.checks_reasons import reason_accepted_failure
from wahlen.checks_reference import (
    REFERENCE_READ_ERROR_PREFIX,
    ReferenceOfficialCheckOutcome,
    ReferenceOfficialDiff,
    evaluate_reference_official_totals,
)
from wahlen.checks_second import SecondSourceCheckOutcome, SecondSourceDiff, evaluate_second_sources
from wahlen.math_rules import ElectionAnomalies, inspect_anomalies
from wahlen.model import BilingualText, ContestRow, ElectionInput, UnitContestRow, UnitRow
from wahlen.parties import PartyMappingError, PartyRegistry
from wahlen.places import PlaceAssignmentError, PlacesConfig, resolve_election_places
from wahlen.references import OfficialExpectedTotal

CheckStatus = Literal["passed", "partial", "failed", "not_compared"]


@dataclass(frozen=True)
class AcceptedDifference:
    """One explicit difference declared in ``checks.toml`` for a figure comparison."""

    unit: str
    contest: str
    field: str
    primary: int | str
    second: int | str
    source: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class AcceptedCheck:
    """Instance declaration accepting a known red check with a stated reason.

    ``reason`` is a text for readers, so it is written in both languages.
    """

    election: str
    check: str
    reason: BilingualText
    differences: tuple[AcceptedDifference, ...] = ()

    @property
    def states_reason(self) -> bool:
        """Whether both languages carry a reason; without one nothing is accepted."""
        return bool(self.reason.de.strip() and self.reason.en.strip())


@dataclass(frozen=True)
class CheckResult:
    """Outcome of one check for one election."""

    name: str
    passed: bool | None
    note: str | None = None
    status: CheckStatus | None = None
    reason: BilingualText | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialise to the OpenAPI ``ElectionDetail.checks[]`` element."""
        out: dict[str, object] = {
            "name": self.name,
            "passed": self.passed,
            "note": self.note,
        }
        if self.status is not None:
            out["status"] = self.status
        if self.reason is not None:
            out["reason"] = self.reason.to_dict()
        return out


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
        return CheckResult(name="votes_equal_valid", passed=False, note="; ".join(mismatches))
    return CheckResult(name="votes_equal_valid", passed=True, note=None)


def _check_ballots_equal_voters(election: ElectionInput) -> CheckResult | None:
    compared_any = False
    mismatches: list[str] = []
    vpv_by_contest = {(c.kind, c.position): c.votes_per_voter for c in election.contests}
    for unit in (*election.units, *election.printed_totals):
        for uc in unit.contests:
            t = uc.turnout
            if t.voters is None or t.valid is None or t.invalid is None:
                continue
            compared_any = True
            vpv = vpv_by_contest.get((uc.contest_kind, uc.contest_position))
            if vpv is not None and vpv > 1:
                if t.invalid > t.voters or t.valid > (t.voters - t.invalid) * vpv:
                    mismatches.append(
                        f"unit {unit.number or 'total'} ({unit.source_ref}) {uc.contest_kind}: "
                        f"valid votes ({t.valid}) exceed ({t.voters} - {t.invalid}) * {vpv}"
                    )
            elif t.valid + t.invalid != t.voters:
                mismatches.append(
                    f"unit {unit.number or 'total'} ({unit.source_ref}) {uc.contest_kind}: "
                    f"valid ({t.valid}) + invalid ({t.invalid}) != voters ({t.voters})"
                )
    if not compared_any:
        return None
    if mismatches:
        return CheckResult(name="ballots_equal_voters", passed=False, note="; ".join(mismatches))
    return CheckResult(name="ballots_equal_voters", passed=True, note=None)


def _check_voters_within_entitled(
    election: ElectionInput,
    anomalies: ElectionAnomalies,
) -> CheckResult | None:
    compared_any = False
    mismatches: list[str] = []
    for unit in (*election.units, *election.printed_totals):
        if unit.kind == "postal":
            continue
        if anomalies.unit_collects_other_postal(unit.source_ref):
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
        return CheckResult(name="voters_within_entitled", passed=False, note="; ".join(mismatches))
    return CheckResult(name="voters_within_entitled", passed=True, note=None)


def _check_mixed_election_kinds(election: ElectionInput) -> CheckResult | None:
    mismatches = [
        f"unit {u.number or 'total'} ({u.source_ref}) has election_kind={u.election_kind!r}, "
        f"expected {election.kind!r}"
        for u in (*election.units, *election.printed_totals)
        if u.election_kind is not None and u.election_kind != election.kind
    ]
    if mismatches:
        return CheckResult(
            name="election_kind",
            passed=False,
            note="; ".join(mismatches),
        )
    return None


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
            if (
                anomalies.has_joint_postal or anomalies.municipality_withholds_percentages
            ) and total_unit.postal_mode == "included":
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
        return CheckResult(name="units_equal_total", passed=False, note="; ".join(mismatches))
    return CheckResult(name="units_equal_total", passed=True, note=None)


def _diff_matches_acceptance(
    diff: SecondSourceDiff | ReferenceOfficialDiff,
    acc: AcceptedDifference,
) -> bool:
    acc_unit = acc.unit.strip()
    if diff.unit not in (acc_unit, f"unit {acc_unit}"):
        return False
    if diff.contest != acc.contest or diff.field != acc.field:
        return False
    if diff.primary != acc.primary or diff.second != acc.second:
        return False
    return acc.source is None or acc.source == diff.source_id


def _apply_diff_acceptance(
    result: CheckResult,
    acceptances: Sequence[AcceptedCheck],
    diffs: Sequence[SecondSourceDiff | ReferenceOfficialDiff],
    *,
    can_match: bool,
    require_declared: bool,
    extra_reason: BilingualText | None,
) -> tuple[CheckResult, bool]:
    """Evaluate a per-difference acceptance; return ``(final_result, is_blocking)``."""
    declared = [d for acc in acceptances for d in acc.differences]
    unaccepted = (
        [d for d in diffs if not any(_diff_matches_acceptance(d, acc_d) for acc_d in declared)]
        if can_match
        else []
    )
    if acceptances and declared and can_match and not unaccepted:
        reasons = tuple(dict.fromkeys(acc.reason for acc in acceptances))
        stated = BilingualText(
            de="; ".join(r.de for r in reasons), en="; ".join(r.en for r in reasons)
        )
        note = f"{result.note} (accepted: {stated.en})" if result.note else f"accepted: {stated.en}"
        return (
            CheckResult(
                name=result.name,
                passed=False,
                note=note,
                status="failed",
                reason=reason_accepted_failure(stated, extra=extra_reason),
            ),
            False,
        )
    if require_declared and acceptances and not declared:
        extra = "acceptance must declare every differing (unit, contest, field, primary, second)"
        note = f"{result.note} ({extra})" if result.note else extra
        return CheckResult(name=result.name, passed=False, note=note), True
    if can_match and unaccepted and len(unaccepted) < len(diffs):
        extra = "unaccepted: " + "; ".join(d.message for d in unaccepted)
        note = f"{result.note} ({extra})" if result.note else extra
        return CheckResult(name=result.name, passed=False, note=note), True
    return result, True


def _check_second_sources(
    election: ElectionInput,
    registry: PartyRegistry,
) -> tuple[CheckResult | None, SecondSourceCheckOutcome | None]:
    outcome = evaluate_second_sources(election, registry)
    if outcome is None:
        return None, None
    status: CheckStatus | None = (
        "not_compared"
        if outcome.status == "not_compared"
        else "partial"
        if outcome.status == "partial"
        else None
    )
    return (
        CheckResult(
            name="second_source",
            passed=outcome.passed,
            note=outcome.note,
            status=status,
            reason=outcome.reason,
        ),
        outcome,
    )


def _check_reference_official_total(
    election: ElectionInput,
    party_registry: PartyRegistry,
    official_totals: Mapping[tuple[str, ElectionKind, int], OfficialExpectedTotal] | None = None,
) -> tuple[CheckResult | None, ReferenceOfficialCheckOutcome | None]:
    if election.reference_error is not None:
        return (
            CheckResult(
                name="reference_official_total",
                passed=False,
                note=f"{REFERENCE_READ_ERROR_PREFIX}{election.reference_error}",
                status="failed",
            ),
            None,
        )
    outcome = evaluate_reference_official_totals(
        election.references,
        party_registry=party_registry,
        official_totals=official_totals,
        official_references=election.official_reference_checks,
    )
    if outcome is None:
        return None, None
    status: CheckStatus | None = (
        "not_compared"
        if outcome.status == "not_compared"
        else "partial"
        if outcome.status == "partial"
        else None
    )
    return (
        CheckResult(
            name="reference_official_total",
            passed=outcome.passed,
            note=outcome.note,
            status=status,
            reason=outcome.reason,
        ),
        outcome,
    )


def _derive_state_prefix(election: ElectionInput) -> str | None:
    for unit in (*election.units, *election.printed_totals):
        clean_key = unit.area_key.strip()
        if (
            len(clean_key) >= 2
            and clean_key[:2].isdigit()
            and any(ch != "0" for ch in clean_key[:2])
        ):
            return clean_key[:2]
    return None


def run_election_checks(
    election: ElectionInput,
    *,
    places_config: PlacesConfig,
    party_registry: PartyRegistry,
    accepted_checks: Sequence[AcceptedCheck] = (),
    official_totals: Mapping[tuple[str, ElectionKind, int], OfficialExpectedTotal] | None = None,
    state_prefix: str | None = None,
    area_key_tried: str | None = None,
    filename: str | None = None,
) -> tuple[CheckResult, ...]:
    """Run every applicable check on ``election`` and enforce acceptance rules.

    Structural errors (unmapped ballot option, unknown note code, unit in two
    places or missing from places) raise directly. Red data checks raise
    ``CheckFailureError`` unless listed in ``accepted_checks`` with a non-empty
    reason. For ``second_source``, every differing ``(unit, contest, field,
    primary, second)`` must be named explicitly in ``differences``; any
    undeclared difference keeps the check blocking. Declared second sources
    that could not be compared are emitted with ``passed=None`` and
    ``status='not_compared'``.
    """
    _wahlen_model.raise_if_election_key_not_found(election, key=area_key_tried, filename=filename)
    anomalies = inspect_anomalies(election.notes, election.units)
    eff_state = state_prefix if state_prefix is not None else _derive_state_prefix(election)
    scoped_registry = party_registry.for_election(
        election.kind,
        state_prefix=eff_state,
        election_date=election.election_date,
    )
    scoped_registry.map_contests(
        election.contests,
        election=election.slug,
        active_positions=active_positions_map(election),
    )
    resolution = resolve_election_places(election, places_config)

    matching_accepted = [
        acc for acc in accepted_checks if acc.election == election.slug and acc.states_reason
    ]
    accepted_map: Mapping[str, BilingualText] = {acc.check: acc.reason for acc in matching_accepted}
    second_acceptances = [acc for acc in matching_accepted if acc.check == "second_source"]
    ref_acceptances = [acc for acc in matching_accepted if acc.check == "reference_official_total"]

    second_result, second_outcome = _check_second_sources(election, scoped_registry)
    ref_result, ref_outcome = _check_reference_official_total(
        election, party_registry, official_totals
    )
    raw_results: list[CheckResult] = []
    for maybe in (
        _check_mixed_election_kinds(election),
        _check_votes_equal_valid(election),
        _check_ballots_equal_voters(election),
        _check_voters_within_entitled(election, anomalies),
        _check_units_equal_total(election),
        second_result,
        ref_result,
    ):
        if maybe is not None:
            raw_results.append(maybe)

    if any(u.kind == "ballot_box" for u in election.units) and resolution.unresolved_reason is None:
        raw_results.append(CheckResult(name="places_complete", passed=True, note=None))
    if any(c.options for c in election.contests):
        raw_results.append(CheckResult(name="options_mapped", passed=True, note=None))

    final_results: list[CheckResult] = []
    blocking_failures: list[CheckResult] = []
    for result in raw_results:
        if result.passed is not False:
            final_results.append(result)
            continue
        if result.name == "second_source" and second_outcome is not None:
            res_out, blocking = _apply_diff_acceptance(
                result,
                second_acceptances,
                second_outcome.diffs,
                can_match=True,
                require_declared=True,
                extra_reason=second_outcome.reason,
            )
            final_results.append(res_out)
            if blocking:
                blocking_failures.append(res_out)
            continue

        # An instance that declares an official table of its own can name every difference to it.
        if result.name == "reference_official_total" and (
            election.official_reference_checks or any(acc.differences for acc in ref_acceptances)
        ):
            can_match = (
                ref_outcome is not None
                and not ref_outcome.has_non_diff_failure
                and bool(ref_outcome.diffs)
            )
            res_out, blocking = _apply_diff_acceptance(
                result,
                ref_acceptances,
                () if ref_outcome is None else ref_outcome.diffs,
                can_match=can_match,
                require_declared=True,
                extra_reason=result.reason,
            )
            final_results.append(res_out)
            if blocking:
                blocking_failures.append(res_out)
            continue

        accepted_reason = accepted_map.get(result.name)
        if accepted_reason is not None:
            combined_note = (
                f"{result.note} (accepted: {accepted_reason.en})"
                if result.note
                else f"accepted: {accepted_reason.en}"
            )
            final_results.append(
                CheckResult(
                    name=result.name,
                    passed=False,
                    note=combined_note,
                    status="failed",
                    reason=reason_accepted_failure(accepted_reason, extra=result.reason),
                )
            )
        else:
            final_results.append(result)
            blocking_failures.append(result)

    if blocking_failures:
        raise CheckFailureError(election.slug, blocking_failures)

    return tuple(final_results)


__all__ = [
    "AcceptedCheck",
    "AcceptedDifference",
    "CheckFailureError",
    "CheckResult",
    "PartyMappingError",
    "PlaceAssignmentError",
    "run_election_checks",
]
