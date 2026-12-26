"""Unit-by-unit and party-by-party ``second_source`` check for ``wahlen``.

Compares every declared second official source against the primary election
reading:
- unit by unit whenever both sides carry per-district units on the same unit
  basis (matching ballot boxes by canonical unit number and postal districts by
  canonical number, sorted ordinal when counts match, or pooled sum);
- party by party (mapped ``party_key`` values plus the residual unmapped/
  independent bucket), strictly treating ``None`` as missing rather than zero;
- duplicate canonical district numbers on either side are reported as red;
- every unshared primary contest and every skipped source/contest is preserved
  in the outcome, never discarded when another part was compared;
- every single mismatch is returned as a structured ``SecondSourceDiff`` without
  silent truncation.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from wahlen.math_rules import inspect_anomalies, unit_basis
from wahlen.model import Basis, ContestRow, ElectionInput, UnitContestRow, UnitRow
from wahlen.parties import PartyRegistry
from wahlen.places import canonical_unit_number


@dataclass(frozen=True)
class SecondSourceDiff:
    """One concrete difference found between primary and a second official source."""

    source_id: str
    unit: str
    contest: str
    field: str
    primary: int | str
    second: int | str
    message: str


@dataclass(frozen=True)
class SecondSourceCheckOutcome:
    """Outcome of comparing all declared second sources of an election."""

    passed: bool | None
    status: str | None
    note: str | None
    diffs: tuple[SecondSourceDiff, ...] = ()
    uncompared: tuple[str, ...] = ()


def _strict_sum(values: Sequence[int | None]) -> int | None:
    if not values or any(v is None for v in values):
        return None
    return sum(v for v in values if v is not None)


def _sort_key_unit(unit: UnitRow) -> tuple[int, int, str]:
    canon = canonical_unit_number(unit.number)
    if canon.isdigit():
        return (0, int(canon), canon)
    return (1, 0, canon)


def _contest_basis_and_units(
    election: ElectionInput,
    contest: ContestRow,
) -> tuple[Basis, bool, list[UnitRow], list[UnitRow], list[UnitRow]]:
    anomalies = inspect_anomalies(election.notes, election.units)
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

    blocked = anomalies.has_joint_postal or anomalies.municipality_withholds_percentages
    if bb_units:
        modes = {u.postal_mode for u in bb_units}
        if modes == {"included"} and not postal_units and not blocked:
            basis: Basis = "all"
        elif postal_units and not blocked:
            basis = "all"
        elif modes == {"separate"}:
            basis = "without_postal"
        else:
            basis = "unknown"
        return basis, blocked, bb_units, postal_units, total_units
    if total_units:
        primary_total = total_units[0]
        if primary_total.postal_mode == "excluded" and postal_units and not blocked:
            return "all", blocked, [], postal_units, [primary_total]
        return unit_basis(primary_total), blocked, [], postal_units, [primary_total]
    if postal_units:
        return "postal", blocked, [], postal_units, []
    return "unknown", blocked, [], [], []


def _extract_group_figures(
    units: Sequence[UnitRow],
    contest: ContestRow,
    registry: PartyRegistry,
) -> tuple[int | None, int | None, int | None, int | None, dict[str, int]]:
    ckey = (contest.kind, contest.position)
    matched: list[tuple[UnitRow, UnitContestRow | None]] = [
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
    entitled = _strict_sum([None if uc is None else uc.turnout.entitled for _, uc in non_postal])
    voters = _strict_sum([None if uc is None else uc.turnout.voters for _, uc in matched])
    invalid = _strict_sum([None if uc is None else uc.turnout.invalid for _, uc in matched])
    valid = _strict_sum([None if uc is None else uc.turnout.valid for _, uc in matched])

    by_bucket_raw: dict[str, list[int | None]] = {}
    for opt in contest.options:
        pkey = registry.lookup(opt) or "other"
        opt_vals: list[int | None] = []
        for _, uc in matched:
            if uc is None:
                opt_vals.append(None)
                continue
            found = next((v.votes for v in uc.votes if v.option_position == opt.position), None)
            opt_vals.append(found)
        opt_sum = _strict_sum(opt_vals)
        by_bucket_raw.setdefault(pkey, []).append(opt_sum)

    by_bucket: dict[str, int] = {}
    for bucket, parts in by_bucket_raw.items():
        non_null = [v for v in parts if v is not None]
        if len(non_null) == len(parts) and non_null:
            by_bucket[bucket] = sum(non_null)
    return entitled, voters, invalid, valid, by_bucket


def _record_diff(
    diffs: list[SecondSourceDiff],
    *,
    label: str,
    unit_label: str,
    contest_kind: str,
    field: str,
    primary: int | str,
    second: int | str,
    message: str | None = None,
) -> None:
    msg = (
        message
        if message is not None
        else f"{label} {unit_label} {contest_kind} {field}: primary {primary} != second {second}"
    )
    diffs.append(
        SecondSourceDiff(
            source_id=label,
            unit=unit_label,
            contest=contest_kind,
            field=field,
            primary=primary,
            second=second,
            message=msg,
        )
    )


def _compare_unit_groups(
    *,
    label: str,
    unit_label: str,
    contest_kind: str,
    p_units: Sequence[UnitRow],
    p_contest: ContestRow,
    s_units: Sequence[UnitRow],
    s_contest: ContestRow,
    registry: PartyRegistry,
    diffs: list[SecondSourceDiff],
) -> bool:
    p_ent, p_vot, p_inv, p_val, p_votes = _extract_group_figures(p_units, p_contest, registry)
    s_ent, s_vot, s_inv, s_val, s_votes = _extract_group_figures(s_units, s_contest, registry)

    compared = False
    for field_name, pv, sv in (
        ("entitled", p_ent, s_ent),
        ("voters", p_vot, s_vot),
        ("invalid", p_inv, s_inv),
        ("valid", p_val, s_val),
    ):
        if pv is not None and sv is not None:
            compared = True
            if pv != sv:
                _record_diff(
                    diffs,
                    label=label,
                    unit_label=unit_label,
                    contest_kind=contest_kind,
                    field=field_name,
                    primary=pv,
                    second=sv,
                )

    p_complete = p_val is not None and bool(p_votes) and sum(p_votes.values()) == p_val
    s_complete = s_val is not None and bool(s_votes) and sum(s_votes.values()) == s_val
    all_keys = sorted(set(p_votes) | set(s_votes))
    for key in all_keys:
        in_p = key in p_votes
        in_s = key in s_votes
        if in_p and in_s:
            compared = True
            if p_votes[key] != s_votes[key]:
                _record_diff(
                    diffs,
                    label=label,
                    unit_label=unit_label,
                    contest_kind=contest_kind,
                    field=key,
                    primary=p_votes[key],
                    second=s_votes[key],
                )
        elif in_p and s_complete and p_votes[key] != 0:
            compared = True
            _record_diff(
                diffs,
                label=label,
                unit_label=unit_label,
                contest_kind=contest_kind,
                field=key,
                primary=p_votes[key],
                second=0,
            )
        elif in_s and p_complete and s_votes[key] != 0:
            compared = True
            _record_diff(
                diffs,
                label=label,
                unit_label=unit_label,
                contest_kind=contest_kind,
                field=key,
                primary=0,
                second=s_votes[key],
            )
    return compared


def _pair_postal_units(
    p_postal: Sequence[UnitRow],
    s_postal: Sequence[UnitRow],
) -> list[tuple[str, Sequence[UnitRow], Sequence[UnitRow]]]:
    if not p_postal and not s_postal:
        return []
    p_by_c = {canonical_unit_number(u.number): u for u in p_postal}
    s_by_c = {canonical_unit_number(u.number): u for u in s_postal}
    if len(p_by_c) == len(p_postal) and len(s_by_c) == len(s_postal) and set(p_by_c) == set(s_by_c):
        return [
            (f"postal {canon}", [p_by_c[canon]], [s_by_c[canon]])
            for canon in sorted(p_by_c, key=lambda c: (0, int(c)) if c.isdigit() else (1, c))
        ]
    if len(p_postal) == len(s_postal):
        p_sorted = sorted(p_postal, key=_sort_key_unit)
        s_sorted = sorted(s_postal, key=_sort_key_unit)
        return [
            (f"postal {pu.number}/{su.number}", [pu], [su])
            for pu, su in zip(p_sorted, s_sorted, strict=True)
        ]
    return [("postal total", list(p_postal), list(s_postal))]


def _check_duplicate_unit_numbers(
    units: Sequence[UnitRow],
    *,
    side: str,
    label: str,
    contest_kind: str,
    diffs: list[SecondSourceDiff],
) -> bool:
    counts = Counter(canonical_unit_number(u.number) for u in units)
    dups = sorted(k for k, cnt in counts.items() if cnt > 1)
    for canon in dups:
        _record_diff(
            diffs,
            label=label,
            unit_label=f"unit {canon}",
            contest_kind=contest_kind,
            field="duplicate_unit",
            primary=counts[canon] if side == "primary" else 1,
            second=counts[canon] if side == "second" else 1,
            message=(
                f"{label} {contest_kind}: duplicate polling district number {canon!r} "
                f"({counts[canon]} rows) in {side} source"
            ),
        )
    return bool(dups)


def evaluate_second_sources(
    election: ElectionInput,
    registry: PartyRegistry,
) -> SecondSourceCheckOutcome | None:
    """Compare every declared second source unit-by-unit and party-by-party."""
    if not election.second_sources:
        return None

    diffs: list[SecondSourceDiff] = []
    uncompared_reasons: list[str] = []
    primary_by_kind = {c.kind: c for c in election.contests}

    for idx, second in enumerate(election.second_sources, start=1):
        label = second.sources[0].id if second.sources else f"second_source[{idx}]"
        second_by_kind = {c.kind: c for c in second.contests}
        shared_kinds = sorted(set(primary_by_kind) & set(second_by_kind))
        missing_in_second = sorted(set(primary_by_kind) - set(second_by_kind))

        if not shared_kinds:
            uncompared_reasons.append(f"{label}: no shared contest kind")
            continue

        for missing_kind in missing_in_second:
            uncompared_reasons.append(f"{label} {missing_kind}: absent in second source")

        for c_kind in shared_kinds:
            p_contest = primary_by_kind[c_kind]
            s_contest = second_by_kind[c_kind]
            p_basis, p_blocked, p_bb, p_postal, p_tot = _contest_basis_and_units(
                election, p_contest
            )
            s_basis, s_blocked, s_bb, s_postal, s_tot = _contest_basis_and_units(second, s_contest)
            if p_blocked or s_blocked:
                uncompared_reasons.append(
                    f"{label} {c_kind}: joint or cross-municipality postal district"
                )
                continue
            if p_basis == "unknown" or s_basis == "unknown":
                uncompared_reasons.append(f"{label} {c_kind}: counting basis is unknown")
                continue
            if p_basis != s_basis:
                uncompared_reasons.append(
                    f"{label} {c_kind}: different counting basis "
                    f"(primary {p_basis} vs second {s_basis})"
                )
                continue

            p_bb_modes = {u.postal_mode for u in p_bb}
            s_bb_modes = {u.postal_mode for u in s_bb}
            can_compare_units = bool(p_bb) and bool(s_bb) and p_bb_modes == s_bb_modes
            compared_contest = False

            if can_compare_units:
                has_p_dup = _check_duplicate_unit_numbers(
                    p_bb, side="primary", label=label, contest_kind=c_kind, diffs=diffs
                )
                has_s_dup = _check_duplicate_unit_numbers(
                    s_bb, side="second", label=label, contest_kind=c_kind, diffs=diffs
                )
                if has_p_dup or has_s_dup:
                    compared_contest = True
                else:
                    p_bb_map = {canonical_unit_number(u.number): u for u in p_bb}
                    s_bb_map = {canonical_unit_number(u.number): u for u in s_bb}
                    only_p = sorted(set(p_bb_map) - set(s_bb_map))
                    only_s = sorted(set(s_bb_map) - set(p_bb_map))
                    if only_p or only_s:
                        compared_contest = True
                        _record_diff(
                            diffs,
                            label=label,
                            unit_label="units",
                            contest_kind=c_kind,
                            field="unit_set",
                            primary=",".join(only_p) or "none",
                            second=",".join(only_s) or "none",
                            message=(
                                f"{label} {c_kind}: polling district sets differ "
                                f"(only primary: {only_p or 'none'}; only second: {only_s or 'none'})"
                            ),
                        )
                    for canon in sorted(
                        set(p_bb_map) & set(s_bb_map),
                        key=lambda c: (0, int(c)) if c.isdigit() else (1, c),
                    ):
                        if _compare_unit_groups(
                            label=label,
                            unit_label=f"unit {canon}",
                            contest_kind=c_kind,
                            p_units=[p_bb_map[canon]],
                            p_contest=p_contest,
                            s_units=[s_bb_map[canon]],
                            s_contest=s_contest,
                            registry=registry,
                            diffs=diffs,
                        ):
                            compared_contest = True
                    if p_basis == "all":
                        for p_label, pu_group, su_group in _pair_postal_units(p_postal, s_postal):
                            if _compare_unit_groups(
                                label=label,
                                unit_label=p_label,
                                contest_kind=c_kind,
                                p_units=pu_group,
                                p_contest=p_contest,
                                s_units=su_group,
                                s_contest=s_contest,
                                registry=registry,
                                diffs=diffs,
                            ):
                                compared_contest = True
            else:
                p_all = (
                    [*p_bb, *p_postal]
                    if p_bb and p_basis == "all"
                    else (p_bb or ([*p_tot, *p_postal] if p_basis == "all" else p_tot) or p_postal)
                )
                s_all = (
                    [*s_bb, *s_postal]
                    if s_bb and s_basis == "all"
                    else (s_bb or ([*s_tot, *s_postal] if s_basis == "all" else s_tot) or s_postal)
                )
                if _compare_unit_groups(
                    label=label,
                    unit_label="total",
                    contest_kind=c_kind,
                    p_units=p_all,
                    p_contest=p_contest,
                    s_units=s_all,
                    s_contest=s_contest,
                    registry=registry,
                    diffs=diffs,
                ):
                    compared_contest = True

            if not compared_contest:
                uncompared_reasons.append(f"{label} {c_kind}: no comparable figures")

    if diffs:
        note = "; ".join(d.message for d in diffs)
        if uncompared_reasons:
            note = f"{note}; not compared: {'; '.join(uncompared_reasons)}"
        return SecondSourceCheckOutcome(
            passed=False,
            status=None,
            note=note,
            diffs=tuple(diffs),
            uncompared=tuple(uncompared_reasons),
        )
    if uncompared_reasons:
        return SecondSourceCheckOutcome(
            passed=None,
            status="not_compared",
            note=f"not compared: {'; '.join(uncompared_reasons)}",
            uncompared=tuple(uncompared_reasons),
        )
    return SecondSourceCheckOutcome(passed=True, status=None, note=None)


__all__ = ["SecondSourceCheckOutcome", "SecondSourceDiff", "evaluate_second_sources"]
