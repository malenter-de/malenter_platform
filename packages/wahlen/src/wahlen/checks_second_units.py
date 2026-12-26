"""Unit-group comparison and postal pairing helpers for ``wahlen.checks_second``."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from wahlen.model import ContestRow, OptionRow, UnitContestRow, UnitRow
from wahlen.parties import PartyMappingError, PartyRegistry, is_printed_sum_group_label
from wahlen.places import canonical_unit_number

TURNOUT_FIELDS: tuple[str, ...] = ("entitled", "voters", "invalid", "valid")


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


def strict_sum(values: Sequence[int | None]) -> int | None:
    """Sum integer values strictly, returning ``None`` when empty or any item is ``None``."""
    if not values or any(v is None for v in values):
        return None
    return sum(v for v in values if v is not None)


def sort_key_unit(unit: UnitRow) -> tuple[int, int, str]:
    """Stable sort key for unit numbers (numeric first, then lexicographic)."""
    canon = canonical_unit_number(unit.number)
    if canon.isdigit():
        return (0, int(canon), canon)
    return (1, 0, canon)


def norm_candidate_name(name: str) -> str:
    """Normalise a candidate's printed name for bucket matching."""
    return " ".join(name.strip().split()).casefold()


def _option_bucket(opt: OptionRow, registry: PartyRegistry, *, pool_candidate: bool) -> str:
    mapped = registry.lookup(opt)
    if mapped is not None:
        return mapped
    if opt.kind == "answer":
        return opt.printed_name.strip().casefold()
    if opt.kind == "candidate" and not pool_candidate:
        return f"candidate:{norm_candidate_name(opt.printed_name)}"
    return "other"


def extract_group_figures(
    units: Sequence[UnitRow],
    contest: ContestRow,
    registry: PartyRegistry,
    *,
    active_positions: frozenset[int] | None,
    has_group: bool,
    peer_candidate_names: frozenset[str],
) -> tuple[int | None, int | None, int | None, int | None, dict[str, int]]:
    """Aggregate turnout and option buckets over ``units`` for one side of a comparison."""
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
    entitled_src = non_postal if non_postal else matched
    entitled = strict_sum([None if uc is None else uc.turnout.entitled for _, uc in entitled_src])
    voters = strict_sum([None if uc is None else uc.turnout.voters for _, uc in matched])
    invalid = strict_sum([None if uc is None else uc.turnout.invalid for _, uc in matched])
    valid = strict_sum([None if uc is None else uc.turnout.valid for _, uc in matched])

    by_bucket_raw: dict[str, list[int | None]] = {}
    for opt in contest.options:
        opt_vals: list[int | None] = []
        for _, uc in matched:
            if uc is None:
                opt_vals.append(None)
                continue
            found = next((v.votes for v in uc.votes if v.option_position == opt.position), None)
            opt_vals.append(found)
        opt_sum = strict_sum(opt_vals)
        is_active = active_positions is None or opt.position in active_positions
        if opt_sum is None and not is_active:
            continue
        pool_cand = (
            opt.kind == "candidate"
            and has_group
            and norm_candidate_name(opt.printed_name) not in peer_candidate_names
        )
        try:
            pkey = _option_bucket(opt, registry, pool_candidate=pool_cand)
        except PartyMappingError:
            if not is_active:
                continue
            raise
        by_bucket_raw.setdefault(pkey, []).append(opt_sum)

    by_bucket: dict[str, int] = {}
    for bucket, parts in by_bucket_raw.items():
        non_null = [v for v in parts if v is not None]
        if len(non_null) == len(parts) and non_null:
            by_bucket[bucket] = sum(non_null)
    return entitled, voters, invalid, valid, by_bucket


def record_diff(
    diffs: list[SecondSourceDiff],
    *,
    label: str,
    unit_label: str,
    contest_label: str,
    field: str,
    primary: int | str,
    second: int | str,
    message: str | None = None,
) -> None:
    """Append one structured ``SecondSourceDiff`` entry to ``diffs``."""
    msg = (
        message
        if message is not None
        else f"{label} {unit_label} {contest_label} {field}: primary {primary} != second {second}"
    )
    diffs.append(
        SecondSourceDiff(
            source_id=label,
            unit=unit_label,
            contest=contest_label,
            field=field,
            primary=primary,
            second=second,
            message=msg,
        )
    )


def compare_unit_groups(
    *,
    label: str,
    unit_label: str,
    contest_label: str,
    p_units: Sequence[UnitRow],
    p_contest: ContestRow,
    p_active: frozenset[int] | None,
    s_units: Sequence[UnitRow],
    s_contest: ContestRow,
    s_active: frozenset[int] | None,
    registry: PartyRegistry,
    diffs: list[SecondSourceDiff],
    omitted_fields: set[str],
    omitted_parties: set[str],
) -> bool:
    """Compare turnout and option vote totals for one aligned unit group."""
    has_group = any(
        o.kind == "group" or is_printed_sum_group_label(o.printed_name)
        for o in (*p_contest.options, *s_contest.options)
    )
    p_cand_names = frozenset(
        norm_candidate_name(o.printed_name) for o in p_contest.options if o.kind == "candidate"
    )
    s_cand_names = frozenset(
        norm_candidate_name(o.printed_name) for o in s_contest.options if o.kind == "candidate"
    )
    p_ent, p_vot, p_inv, p_val, p_votes = extract_group_figures(
        p_units,
        p_contest,
        registry,
        active_positions=p_active,
        has_group=has_group,
        peer_candidate_names=s_cand_names,
    )
    s_ent, s_vot, s_inv, s_val, s_votes = extract_group_figures(
        s_units,
        s_contest,
        registry,
        active_positions=s_active,
        has_group=has_group,
        peer_candidate_names=p_cand_names,
    )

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
                record_diff(
                    diffs,
                    label=label,
                    unit_label=unit_label,
                    contest_label=contest_label,
                    field=field_name,
                    primary=pv,
                    second=sv,
                )
        elif (pv is None) != (sv is None):
            omitted_fields.add(field_name)

    p_complete = p_val is not None and bool(p_votes) and sum(p_votes.values()) == p_val
    s_complete = s_val is not None and bool(s_votes) and sum(s_votes.values()) == s_val
    for key in sorted(set(p_votes) | set(s_votes)):
        in_p = key in p_votes
        in_s = key in s_votes
        if in_p and in_s:
            compared = True
            if p_votes[key] != s_votes[key]:
                record_diff(
                    diffs,
                    label=label,
                    unit_label=unit_label,
                    contest_label=contest_label,
                    field=key,
                    primary=p_votes[key],
                    second=s_votes[key],
                )
        elif in_p:
            if s_complete:
                if p_votes[key] != 0:
                    compared = True
                    record_diff(
                        diffs,
                        label=label,
                        unit_label=unit_label,
                        contest_label=contest_label,
                        field=key,
                        primary=p_votes[key],
                        second=0,
                    )
            elif p_votes[key] != 0:
                omitted_parties.add(key)
        elif in_s:
            if p_complete:
                if s_votes[key] != 0:
                    compared = True
                    record_diff(
                        diffs,
                        label=label,
                        unit_label=unit_label,
                        contest_label=contest_label,
                        field=key,
                        primary=0,
                        second=s_votes[key],
                    )
            elif s_votes[key] != 0:
                omitted_parties.add(key)
    return compared


def pair_postal_units(
    p_postal: Sequence[UnitRow],
    s_postal: Sequence[UnitRow],
) -> tuple[list[tuple[str, list[UnitRow], list[UnitRow]]], bool]:
    """Pair postal districts by number, by sorted ordinal, or as one pooled sum."""
    if not p_postal and not s_postal:
        return [], False
    p_by_c = {canonical_unit_number(u.number): u for u in p_postal}
    s_by_c = {canonical_unit_number(u.number): u for u in s_postal}
    if len(p_by_c) == len(p_postal) and len(s_by_c) == len(s_postal) and set(p_by_c) == set(s_by_c):
        pairs = [
            (f"postal {canon}", [p_by_c[canon]], [s_by_c[canon]])
            for canon in sorted(p_by_c, key=lambda c: (0, int(c)) if c.isdigit() else (1, c))
        ]
        return pairs, False
    if len(p_postal) == len(s_postal):
        p_sorted = sorted(p_postal, key=sort_key_unit)
        s_sorted = sorted(s_postal, key=sort_key_unit)
        pairs = [
            (f"postal {pu.number}/{su.number}", [pu], [su])
            for pu, su in zip(p_sorted, s_sorted, strict=True)
        ]
        return pairs, False
    return [("postal total", list(p_postal), list(s_postal))], True


def check_duplicate_unit_numbers(
    units: Sequence[UnitRow],
    *,
    side: str,
    label: str,
    contest_label: str,
    diffs: list[SecondSourceDiff],
) -> bool:
    """Record a red diff for any repeated canonical polling-district number."""
    counts = Counter(canonical_unit_number(u.number) for u in units)
    dups = sorted(k for k, cnt in counts.items() if cnt > 1)
    for canon in dups:
        record_diff(
            diffs,
            label=label,
            unit_label=f"unit {canon}",
            contest_label=contest_label,
            field="duplicate_unit",
            primary=counts[canon] if side == "primary" else 1,
            second=counts[canon] if side == "second" else 1,
            message=(
                f"{label} {contest_label}: duplicate polling district number {canon!r} "
                f"({counts[canon]} rows) in {side} source"
            ),
        )
    return bool(dups)


def format_omitted_note(
    label: str,
    contest_label: str,
    ordered_fields: Sequence[str],
    sorted_parties: Sequence[str],
) -> str | None:
    """Format diagnostic note naming omitted turnout fields and/or options."""
    parts: list[str] = []
    if ordered_fields:
        parts.append("figures: " + ", ".join(ordered_fields))
    if sorted_parties:
        parts.append("parties: " + ", ".join(sorted_parties))
    if not parts:
        return None
    return f"{label} {contest_label}: not compared ({'; '.join(parts)})"


__all__ = [
    "TURNOUT_FIELDS",
    "SecondSourceDiff",
    "check_duplicate_unit_numbers",
    "compare_unit_groups",
    "extract_group_figures",
    "format_omitted_note",
    "norm_candidate_name",
    "pair_postal_units",
    "record_diff",
    "sort_key_unit",
    "strict_sum",
]
