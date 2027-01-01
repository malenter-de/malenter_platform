"""TOML parsing and overlap/contradiction validation for ``wahlen.contest_continuations``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from election_files import ContestKind, ElectionKind
from election_files.reading import CONTEST_KINDS, ELECTION_KINDS
from malenter.instance import InstanceConfigError, field_error, require_non_empty_str
from wahlen._state_keys import (
    contradicts_shared_states,
    format_states_label,
    parse_optional_states,
    same_scope_state_overlap,
)

if TYPE_CHECKING:
    from wahlen.contest_continuations import ContestContinuation


def parse_continuation_rules(
    raw: Mapping[str, Any],
    path: Path,
    *,
    rule_cls: type[ContestContinuation],
    require_states: bool = False,
) -> list[ContestContinuation]:
    """Parse ``[[contest_continuation]]`` entries from a decoded TOML mapping."""
    items = raw.get("contest_continuation", [])
    if not isinstance(items, list):
        raise field_error(path, "contest_continuation", "must be a list of tables")
    rules: list[ContestContinuation] = []
    for idx, item in enumerate(items):
        p = f"contest_continuation[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, p, "must be a table")
        ek_raw = require_non_empty_str(item, "election_kind", path, f"{p}.election_kind")
        if ek_raw not in ELECTION_KINDS:
            raise field_error(path, f"{p}.election_kind", f"unknown election kind {ek_raw!r}")
        from_raw = require_non_empty_str(item, "from_contest", path, f"{p}.from_contest")
        if from_raw not in CONTEST_KINDS:
            raise field_error(path, f"{p}.from_contest", f"unknown contest kind {from_raw!r}")
        to_raw = require_non_empty_str(item, "to_contest", path, f"{p}.to_contest")
        if to_raw not in CONTEST_KINDS:
            raise field_error(path, f"{p}.to_contest", f"unknown contest kind {to_raw!r}")
        if from_raw == to_raw:
            raise field_error(path, p, "from_contest and to_contest must differ")
        states = parse_optional_states(item.get("states"), path, f"{p}.states")
        if require_states and states is None:
            raise field_error(
                path,
                f"{p}.states",
                f"instance contest_continuation for {ek_raw!r} must declare 'states'",
            )
        evidence = require_non_empty_str(item, "evidence", path, f"{p}.evidence")
        rules.append(
            rule_cls(
                election_kind=cast("ElectionKind", ek_raw),
                from_contest=cast("ContestKind", from_raw),
                to_contest=cast("ContestKind", to_raw),
                evidence=evidence,
                states=states,
                source_path=path,
            )
        )
    return rules


def validate_contest_continuations(
    shared_rules: Sequence[ContestContinuation],
    instance_rules: Sequence[ContestContinuation],
    *,
    allowed_instance_states: AbstractSet[str] | None,
    fallback_path: Path,
) -> dict[ElectionKind, tuple[ContestContinuation, ...]]:
    """Validate and merge shared and instance continuation rules keyed by election kind."""
    shared_by_kind: dict[ElectionKind, list[ContestContinuation]] = {}
    for rule in shared_rules:
        where = rule.source_path if rule.source_path is not None else fallback_path
        for prev in shared_by_kind.get(rule.election_kind, ()):
            if prev.from_contest != rule.from_contest:
                continue
            overlap = same_scope_state_overlap(prev.states, rule.states)
            if overlap is not None:
                st_desc = format_states_label(overlap or None)
                raise InstanceConfigError(
                    f"{where}: overlapping contest_continuation for {rule.election_kind!r} "
                    f"({st_desc}: {prev.from_contest!r} -> {prev.to_contest!r} and "
                    f"{rule.from_contest!r} -> {rule.to_contest!r})"
                )
        shared_by_kind.setdefault(rule.election_kind, []).append(rule)

    inst_by_kind: dict[ElectionKind, list[ContestContinuation]] = {}
    for rule in instance_rules:
        where = rule.source_path if rule.source_path is not None else fallback_path
        if rule.states is None:
            raise InstanceConfigError(
                f"{where}: instance contest_continuation for {rule.election_kind!r} "
                "must declare 'states' for its own state"
            )
        if allowed_instance_states is not None:
            for st in rule.states:
                if st not in allowed_instance_states:
                    raise InstanceConfigError(
                        f"{where}: contest_continuation for {rule.election_kind!r} names state "
                        f"{st!r}, outside instance state(s) {sorted(allowed_instance_states)}"
                    )
        for prev in shared_by_kind.get(rule.election_kind, ()):
            if prev.from_contest != rule.from_contest:
                continue
            overlap = contradicts_shared_states(prev.states, rule.states)
            if overlap is not None:
                st_desc = format_states_label(overlap or rule.states)
                if rule.to_contest == prev.to_contest:
                    raise InstanceConfigError(
                        f"{where}: contest_continuation for {rule.election_kind!r} ({st_desc}: "
                        f"{rule.from_contest!r} -> {rule.to_contest!r}) is already declared in the "
                        "shared file; remove the duplicate entry"
                    )
                raise InstanceConfigError(
                    f"{where}: contest_continuation for {rule.election_kind!r} ({st_desc}) "
                    f"contradicts shared rule ({prev.from_contest!r} -> {prev.to_contest!r} "
                    f"vs {rule.from_contest!r} -> {rule.to_contest!r})"
                )
        for prev in inst_by_kind.get(rule.election_kind, ()):
            if prev.from_contest != rule.from_contest:
                continue
            overlap = same_scope_state_overlap(prev.states, rule.states)
            if overlap is not None:
                st_desc = format_states_label(overlap or None)
                raise InstanceConfigError(
                    f"{where}: overlapping contest_continuation for {rule.election_kind!r} "
                    f"({st_desc}: {prev.from_contest!r} -> {prev.to_contest!r} and "
                    f"{rule.from_contest!r} -> {rule.to_contest!r})"
                )
        inst_by_kind.setdefault(rule.election_kind, []).append(rule)

    combined: dict[ElectionKind, tuple[ContestContinuation, ...]] = {}
    for ek in dict.fromkeys((*shared_by_kind, *inst_by_kind)):
        combined[ek] = (*shared_by_kind.get(ek, ()), *inst_by_kind.get(ek, ()))
    return combined


__all__ = ["parse_continuation_rules", "validate_contest_continuations"]
