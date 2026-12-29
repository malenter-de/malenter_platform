"""Unit-by-unit and party-by-party ``second_source`` check for ``wahlen``.

Compares every declared second official source against the primary election
reading:
- contests are matched by ``(kind, position)``;
- counting basis is decided by ``wahlen.math_rules.resolve_postal_basis``, the
  same function used for municipality and place answers;
- unit by unit whenever both sides carry per-district units on the same unit
  basis (matching ballot boxes by canonical unit number and postal districts by
  canonical number, sorted ordinal when counts match, or pooled sum);
- party by party (mapped ``party_key`` values, answer labels for ``question``
  contests, named independent/mayoral candidates individually unless pooled
  against a residual ``group`` column), skipping inactive unmapped zero-vote
  foreign groups and strictly treating ``None`` as missing rather than zero;
- duplicate canonical district numbers on either side are reported as red;
- when compared figures agree but parties, turnout figures, or the district
  level were omitted, ``passed`` stays ``True``, ``status`` is ``"partial"``,
  and ``note`` / bilingual ``reason`` name the omitted figures, the omitted
  level and every omitted party with a vote in a compared area. A party without
  one that an incomplete source lacks is not named: a statewide table carries
  columns for parties that did not stand in the area;
- every unshared contest on either side and every skipped source/contest is
  preserved as ``not_compared`` with its diagnostic note and bilingual reason;
- every single mismatch is returned as a structured ``SecondSourceDiff`` without
  silent truncation.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from wahlen.aggregate import active_positions_map
from wahlen.checks_reasons import (
    join_bilingual_reasons,
    reason_absent_in_primary,
    reason_absent_in_second,
    reason_contest_position_mismatch,
    reason_different_basis,
    reason_joint_postal,
    reason_municipality_total_only,
    reason_no_comparable_figures,
    reason_no_shared_contest,
    reason_omitted_items,
    reason_postal_total_only,
    reason_unknown_basis,
)
from wahlen.checks_second_units import (
    TURNOUT_FIELDS,
    SecondSourceDiff,
    check_duplicate_unit_numbers,
    compare_unit_groups,
    format_omitted_note,
    pair_postal_units,
    record_diff,
)
from wahlen.math_rules import inspect_anomalies, resolve_postal_basis
from wahlen.model import Basis, BilingualText, ContestRow, ElectionInput, UnitRow
from wahlen.parties import PartyRegistry
from wahlen.places import canonical_unit_number


@dataclass(frozen=True)
class SecondSourceCheckOutcome:
    """Outcome of comparing all declared second sources of an election."""

    passed: bool | None
    status: str | None
    note: str | None
    reason: BilingualText | None = None
    diffs: tuple[SecondSourceDiff, ...] = ()
    uncompared: tuple[str, ...] = ()


def _contest_basis_and_units(
    election: ElectionInput,
    contest: ContestRow,
) -> tuple[Basis, bool, list[UnitRow], list[UnitRow], list[UnitRow], tuple[UnitRow, ...]]:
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
    part_units = [u for u in u_with if u.kind == "municipality_part"]
    postal_units = [u for u in u_with if u.kind == "postal"] or [
        u for u in t_with if u.kind == "postal"
    ]
    total_units = [u for u in (*u_with, *t_with) if u.kind == "total"]

    blocked = anomalies.has_joint_postal or anomalies.municipality_withholds_percentages
    resolved = resolve_postal_basis(
        (*bb_units, *part_units, *postal_units, *total_units),
        anomalies,
        municipality=True,
    )
    return resolved.basis, blocked, bb_units, part_units, postal_units, resolved.units


def evaluate_second_sources(
    election: ElectionInput,
    registry: PartyRegistry,
) -> SecondSourceCheckOutcome | None:
    """Compare every declared second source unit-by-unit and party-by-party."""
    if not election.second_sources:
        return None

    diffs: list[SecondSourceDiff] = []
    uncompared_reasons: list[str] = []
    partial_notes: list[str] = []
    uncompared_bilingual: list[BilingualText] = []
    partial_bilingual: list[BilingualText] = []

    primary_by_key = {(c.kind, c.position): c for c in election.contests}
    p_kind_counts: Counter[str] = Counter(c.kind for c in election.contests)
    p_active_map = active_positions_map(election)

    for idx, second in enumerate(election.second_sources, start=1):
        label = second.sources[0].id if second.sources else f"second_source[{idx}]"
        second_by_key = {(c.kind, c.position): c for c in second.contests}
        s_kind_counts: Counter[str] = Counter(c.kind for c in second.contests)
        s_active_map = active_positions_map(second)

        def _contest_label(
            ckey: tuple[str, int],
            _pk: Counter[str] = p_kind_counts,
            _sk: Counter[str] = s_kind_counts,
        ) -> str:
            kind, pos = ckey
            return f"{kind}#{pos}" if max(_pk[kind], _sk[kind]) > 1 else kind

        shared_keys = sorted(set(primary_by_key) & set(second_by_key))
        missing_in_second = sorted(set(primary_by_key) - set(second_by_key))
        extra_in_second = sorted(set(second_by_key) - set(primary_by_key))

        missing_kinds = {k for k, _ in missing_in_second}
        extra_kinds = {k for k, _ in extra_in_second}
        pos_mismatch_kinds = sorted(missing_kinds & extra_kinds)
        for kind in pos_mismatch_kinds:
            p_pos = [pos for k, pos in missing_in_second if k == kind]
            s_pos = [pos for k, pos in extra_in_second if k == kind]
            uncompared_reasons.append(
                f"{label} {kind}: contest position differs (primary {p_pos} vs second {s_pos})"
            )
            uncompared_bilingual.append(reason_contest_position_mismatch(kind, p_pos, s_pos))

        if not shared_keys:
            if not pos_mismatch_kinds:
                uncompared_reasons.append(f"{label}: no shared contest kind")
                uncompared_bilingual.append(reason_no_shared_contest())
            continue

        for missing_key in missing_in_second:
            if missing_key[0] in pos_mismatch_kinds:
                continue
            uncompared_reasons.append(
                f"{label} {_contest_label(missing_key)}: absent in second source"
            )
            uncompared_bilingual.append(reason_absent_in_second(missing_key[0]))

        for extra_key in extra_in_second:
            if extra_key[0] in pos_mismatch_kinds:
                continue
            uncompared_reasons.append(
                f"{label} {_contest_label(extra_key)}: absent in primary source"
            )
            uncompared_bilingual.append(reason_absent_in_primary(extra_key[0]))

        for ckey in shared_keys:
            c_kind = ckey[0]
            c_label = _contest_label(ckey)
            p_contest = primary_by_key[ckey]
            s_contest = second_by_key[ckey]
            p_active = None if p_active_map is None else p_active_map.get(ckey)
            s_active = None if s_active_map is None else s_active_map.get(ckey)
            p_basis, p_blocked, p_bb, _p_part, p_postal, p_resolved = _contest_basis_and_units(
                election, p_contest
            )
            s_basis, s_blocked, s_bb, s_part, s_postal, s_resolved = _contest_basis_and_units(
                second, s_contest
            )
            if p_blocked or s_blocked:
                uncompared_reasons.append(
                    f"{label} {c_label}: joint or cross-municipality postal district"
                )
                uncompared_bilingual.append(reason_joint_postal(c_kind))
                continue
            # When the primary source proves postal votes are included inside each
            # polling district (basis="all", no separate postal units) and a local
            # second source (such as a county PC-Wahl page without a B2b column)
            # carries unstated-postal polling districts or municipality parts with no
            # separate postal units, compare every district (or the municipality sum)
            # directly so any discrepancy is caught instead of skipped.
            local_included_cross = (
                p_basis == "all"
                and bool(p_bb)
                and not p_postal
                and s_basis == "unknown"
                and not s_postal
                and (bool(s_bb) or bool(s_part))
                and all(u.postal_mode is None for u in (*s_bb, *s_part))
                and all(u.kind != "total" for u in s_resolved)
            )
            if not local_included_cross:
                if p_basis == "unknown" or s_basis == "unknown":
                    uncompared_reasons.append(f"{label} {c_label}: counting basis is unknown")
                    uncompared_bilingual.append(reason_unknown_basis(c_kind))
                    continue
                if p_basis != s_basis:
                    uncompared_reasons.append(
                        f"{label} {c_label}: different counting basis "
                        f"(primary {p_basis} vs second {s_basis})"
                    )
                    uncompared_bilingual.append(reason_different_basis(c_kind, p_basis, s_basis))
                    continue

            p_bb_modes = {u.postal_mode for u in p_bb}
            s_bb_modes = {u.postal_mode for u in s_bb}
            can_compare_units = (
                bool(p_bb) and bool(s_bb) and (p_bb_modes == s_bb_modes or local_included_cross)
            )
            compared_contest = False
            omitted_fields: set[str] = set()
            omitted_parties: set[str] = set()
            level_notes: list[str] = []
            level_bilingual: list[BilingualText] = []

            if can_compare_units:
                has_p_dup = check_duplicate_unit_numbers(
                    p_bb, side="primary", label=label, contest_label=c_label, diffs=diffs
                )
                has_s_dup = check_duplicate_unit_numbers(
                    s_bb, side="second", label=label, contest_label=c_label, diffs=diffs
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
                        record_diff(
                            diffs,
                            label=label,
                            unit_label="units",
                            contest_label=c_label,
                            field="unit_set",
                            primary=",".join(only_p) or "none",
                            second=",".join(only_s) or "none",
                            message=(
                                f"{label} {c_label}: polling district sets differ "
                                f"(only primary: {only_p or 'none'}; only second: {only_s or 'none'})"
                            ),
                        )
                    for canon in sorted(
                        set(p_bb_map) & set(s_bb_map),
                        key=lambda c: (0, int(c)) if c.isdigit() else (1, c),
                    ):
                        if compare_unit_groups(
                            label=label,
                            unit_label=f"unit {canon}",
                            contest_label=c_label,
                            p_units=[p_bb_map[canon]],
                            p_contest=p_contest,
                            p_active=p_active,
                            s_units=[s_bb_map[canon]],
                            s_contest=s_contest,
                            s_active=s_active,
                            registry=registry,
                            diffs=diffs,
                            omitted_fields=omitted_fields,
                            omitted_parties=omitted_parties,
                        ):
                            compared_contest = True
                    if p_basis == "all":
                        postal_pairs, postal_pooled = pair_postal_units(p_postal, s_postal)
                        if postal_pooled:
                            level_notes.append(
                                f"{label} {c_label}: postal districts compared as total only"
                            )
                            level_bilingual.append(reason_postal_total_only(c_kind))
                        for p_label, pu_group, su_group in postal_pairs:
                            if compare_unit_groups(
                                label=label,
                                unit_label=p_label,
                                contest_label=c_label,
                                p_units=pu_group,
                                p_contest=p_contest,
                                p_active=p_active,
                                s_units=su_group,
                                s_contest=s_contest,
                                s_active=s_active,
                                registry=registry,
                                diffs=diffs,
                                omitted_fields=omitted_fields,
                                omitted_parties=omitted_parties,
                            ):
                                compared_contest = True
            else:
                if p_bb or s_bb:
                    level_notes.append(
                        f"{label} {c_label}: compared at municipality total only "
                        "(polling districts not compared)"
                    )
                    level_bilingual.append(reason_municipality_total_only(c_kind))
                if compare_unit_groups(
                    label=label,
                    unit_label="total",
                    contest_label=c_label,
                    p_units=p_resolved,
                    p_contest=p_contest,
                    p_active=p_active,
                    s_units=s_resolved,
                    s_contest=s_contest,
                    s_active=s_active,
                    registry=registry,
                    diffs=diffs,
                    omitted_fields=omitted_fields,
                    omitted_parties=omitted_parties,
                ):
                    compared_contest = True

            if not compared_contest:
                uncompared_reasons.append(f"{label} {c_label}: no comparable figures")
                uncompared_bilingual.append(reason_no_comparable_figures(c_kind))
            else:
                partial_notes.extend(level_notes)
                partial_bilingual.extend(level_bilingual)
                ordered_fields = [f for f in TURNOUT_FIELDS if f in omitted_fields]
                sorted_parties = sorted(omitted_parties)
                omitted_note = format_omitted_note(label, c_label, ordered_fields, sorted_parties)
                if omitted_note is not None:
                    partial_notes.append(omitted_note)
                omitted_bi = reason_omitted_items(c_kind, ordered_fields, sorted_parties)
                if omitted_bi is not None:
                    partial_bilingual.append(omitted_bi)

    all_bilingual = join_bilingual_reasons([*uncompared_bilingual, *partial_bilingual])
    if diffs:
        extra = [*uncompared_reasons, *partial_notes]
        note = "; ".join(d.message for d in diffs)
        if extra:
            note = f"{note}; not compared: {'; '.join(extra)}"
        return SecondSourceCheckOutcome(
            passed=False,
            status=None,
            note=note,
            reason=all_bilingual,
            diffs=tuple(diffs),
            uncompared=tuple(extra),
        )
    if uncompared_reasons:
        extra = [*uncompared_reasons, *partial_notes]
        return SecondSourceCheckOutcome(
            passed=None,
            status="not_compared",
            note=f"not compared: {'; '.join(extra)}",
            reason=all_bilingual,
            uncompared=tuple(extra),
        )
    if partial_notes:
        return SecondSourceCheckOutcome(
            passed=True,
            status="partial",
            note="; ".join(partial_notes),
            reason=all_bilingual,
            uncompared=tuple(partial_notes),
        )
    return SecondSourceCheckOutcome(passed=True, status=None, note=None, reason=None)


__all__ = ["SecondSourceCheckOutcome", "SecondSourceDiff", "evaluate_second_sources"]
