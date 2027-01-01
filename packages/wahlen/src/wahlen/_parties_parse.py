"""TOML parsing helpers for ``wahlen.parties``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from malenter.instance import (
    InstanceConfigError,
    field_error,
    optional_non_empty_str,
    require_non_empty_str,
)
from wahlen._state_keys import (
    contradicts_shared_states,
    format_states_label,
    parse_optional_states,
    same_scope_state_overlap,
)
from wahlen.model import BilingualText, PartyKind

if TYPE_CHECKING:
    from wahlen.parties import AliasRule, PartyAlliance, PartyIdentity

_PARTY_KINDS = frozenset({"party", "voter_group"})


def normalize_label(label: str) -> str:
    """Collapse surrounding and interior whitespace in a printed party label."""
    return " ".join(label.strip().split())


def parse_optional_date(raw: Any, path: Path, field_name: str) -> date | None:
    """Parse an optional ISO date or TOML date value."""
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError as exc:
            raise field_error(path, field_name, f"must be YYYY-MM-DD, got {raw!r}") from exc
    raise field_error(path, field_name, f"must be a date, got {type(raw).__name__}")


def parse_party_entries(
    raw: Mapping[str, Any],
    path: Path,
    *,
    identity_cls: type[PartyIdentity],
    alliance_cls: type[PartyAlliance],
    rule_cls: type[AliasRule],
) -> tuple[list[PartyIdentity], set[str], list[PartyAlliance], list[AliasRule]]:
    """Parse ``parties``, ``no_party``, ``alliances`` and ``alias_rules`` from a TOML table."""
    entries_raw = raw.get("parties")
    if entries_raw is None:
        entries_raw = raw.get("party", [])
    if not isinstance(entries_raw, list):
        raise field_error(path, "parties", "must be a list of tables")

    identities: list[PartyIdentity] = []
    for idx, item in enumerate(entries_raw):
        prefix = f"parties[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, prefix, "must be a table")
        key = require_non_empty_str(item, "key", path, f"{prefix}.key")
        short_name = require_non_empty_str(item, "short_name", path, f"{prefix}.short_name")
        name = require_non_empty_str(item, "name", path, f"{prefix}.name")
        kind_raw = require_non_empty_str(item, "kind", path, f"{prefix}.kind")
        if kind_raw not in _PARTY_KINDS:
            raise field_error(
                path,
                f"{prefix}.kind",
                f"must be one of {sorted(_PARTY_KINDS)}, got {kind_raw!r}",
            )
        aliases_raw = item.get("aliases", [short_name])
        if not isinstance(aliases_raw, list) or not aliases_raw:
            raise field_error(path, f"{prefix}.aliases", "must be a non-empty list of strings")
        aliases: list[str] = []
        for a_idx, alias in enumerate(aliases_raw):
            if not isinstance(alias, str) or not alias.strip():
                raise field_error(path, f"{prefix}.aliases[{a_idx}]", "must be a non-empty string")
            aliases.append(normalize_label(alias))
        successor_of = optional_non_empty_str(item, "successor_of", path, f"{prefix}.successor_of")
        evidence = optional_non_empty_str(item, "evidence", path, f"{prefix}.evidence")
        identities.append(
            identity_cls(
                key=key,
                short_name=short_name,
                name=name,
                kind=cast("PartyKind", kind_raw),
                aliases=tuple(aliases),
                successor_of=successor_of,
                evidence=evidence,
            )
        )

    unaligned: set[str] = set()
    no_party_raw = raw.get("no_party", [])
    if not isinstance(no_party_raw, list):
        raise field_error(path, "no_party", "must be a list of strings")
    for idx, label in enumerate(no_party_raw):
        if not isinstance(label, str) or not label.strip():
            raise field_error(path, f"no_party[{idx}]", "must be a non-empty string")
        unaligned.add(normalize_label(label))

    alliances: list[PartyAlliance] = []
    alliances_raw = raw.get("alliances", [])
    if not isinstance(alliances_raw, list):
        raise field_error(path, "alliances", "must be a list of tables")
    for idx, item in enumerate(alliances_raw):
        prefix = f"alliances[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, prefix, "must be a table")
        key = require_non_empty_str(item, "key", path, f"{prefix}.key")
        printed_short = require_non_empty_str(
            item, "printed_short", path, f"{prefix}.printed_short"
        )
        name = require_non_empty_str(item, "name", path, f"{prefix}.name")
        members_raw = item.get("members")
        if not isinstance(members_raw, list) or len(members_raw) < 2:
            raise field_error(
                path, f"{prefix}.members", "must be a list of at least two party keys"
            )
        members: list[str] = []
        for m_idx, member in enumerate(members_raw):
            if not isinstance(member, str) or not member.strip():
                raise field_error(path, f"{prefix}.members[{m_idx}]", "must be a non-empty string")
            members.append(member.strip())
        if len(set(members)) != len(members):
            raise field_error(path, f"{prefix}.members", "must not contain duplicate party keys")
        reason_raw = item.get("reason")
        if not isinstance(reason_raw, Mapping):
            raise field_error(path, f"{prefix}.reason", "must be a table with 'de' and 'en'")
        reason = BilingualText(
            de=require_non_empty_str(reason_raw, "de", path, f"{prefix}.reason.de"),
            en=require_non_empty_str(reason_raw, "en", path, f"{prefix}.reason.en"),
        )
        default_member = optional_non_empty_str(
            item, "default_member", path, f"{prefix}.default_member"
        )
        state_members_raw = item.get("state_members", {})
        if not isinstance(state_members_raw, Mapping):
            raise field_error(path, f"{prefix}.state_members", "must be a table")
        state_members: dict[str, str] = {}
        for st_pref, st_mem in state_members_raw.items():
            if (
                not isinstance(st_pref, str)
                or not st_pref.strip()
                or not isinstance(st_mem, str)
                or not st_mem.strip()
            ):
                raise field_error(
                    path, f"{prefix}.state_members", "keys and values must be non-empty strings"
                )
            state_members[st_pref.strip()] = st_mem.strip()
        levels_raw = item.get("levels", ["country"])
        if not isinstance(levels_raw, list) or not all(
            isinstance(lvl, str) and lvl in ("country", "state") for lvl in levels_raw
        ):
            raise field_error(path, f"{prefix}.levels", "must be a list of 'country'/'state'")
        alliances.append(
            alliance_cls(
                key=key,
                printed_short=printed_short,
                name=name,
                members=tuple(members),
                reason=reason,
                default_member=default_member,
                state_members=state_members,
                levels=tuple(levels_raw),
            )
        )

    alias_rules: list[AliasRule] = []
    rules_raw = raw.get("alias_rules", [])
    if not isinstance(rules_raw, list):
        raise field_error(path, "alias_rules", "must be a list of tables")
    for idx, item in enumerate(rules_raw):
        prefix = f"alias_rules[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, prefix, "must be a table")
        label = normalize_label(require_non_empty_str(item, "label", path, f"{prefix}.label"))
        key = require_non_empty_str(item, "key", path, f"{prefix}.key")
        from_d = parse_optional_date(item.get("from"), path, f"{prefix}.from")
        to_d = parse_optional_date(item.get("to"), path, f"{prefix}.to")
        states = parse_optional_states(item.get("states"), path, f"{prefix}.states")
        if from_d is None and to_d is None and states is None:
            raise field_error(
                path, prefix, "must declare at least one of 'from', 'to', or 'states'"
            )
        if from_d is not None and to_d is not None and to_d < from_d:
            raise field_error(path, f"{prefix}.to", f"({to_d}) precedes from ({from_d})")
        evidence = optional_non_empty_str(item, "evidence", path, f"{prefix}.evidence")
        alias_rules.append(
            rule_cls(
                label=label,
                key=key,
                from_date=from_d,
                to_date=to_d,
                states=states,
                evidence=evidence,
                source_path=path,
            )
        )

    return identities, unaligned, alliances, alias_rules


def _periods_overlap(first: AliasRule, second: AliasRule) -> bool:
    starts = first.to_date is None or second.from_date is None or second.from_date <= first.to_date
    ends = second.to_date is None or first.from_date is None or first.from_date <= second.to_date
    return starts and ends


def validate_alias_rules(
    shared_rules: Sequence[AliasRule],
    instance_rules: Sequence[AliasRule],
    *,
    parties_by_key: Mapping[str, PartyIdentity],
    national_alias_to_key: Mapping[str, str],
    instance_alias_to_key: Mapping[str, str] = {},
    shared_unaligned_labels: AbstractSet[str] = frozenset(),
    instance_unaligned_labels: AbstractSet[str] = frozenset(),
    allowed_instance_states: AbstractSet[str] | None,
    default_path: Path,
) -> dict[str, tuple[AliasRule, ...]]:
    """Validate shared and instance ``[[alias_rules]]`` and group them by label."""
    shared_grouped: dict[str, list[AliasRule]] = {}
    for rule in shared_rules:
        where = rule.source_path if rule.source_path is not None else default_path
        if rule.key not in parties_by_key:
            raise InstanceConfigError(
                f"{where}: alias rule for {rule.label!r} references unknown party {rule.key!r}"
            )
        for prev in shared_grouped.get(rule.label, ()):
            if not _periods_overlap(prev, rule):
                continue
            overlap = same_scope_state_overlap(prev.states, rule.states)
            if overlap is not None:
                st_desc = format_states_label(overlap or None)
                raise InstanceConfigError(
                    f"{where}: overlapping alias rules for {rule.label!r} ({st_desc}: "
                    f"{prev.key!r} and {rule.key!r})"
                )
        shared_grouped.setdefault(rule.label, []).append(rule)

    inst_states_tuple = (
        tuple(sorted(allowed_instance_states)) if allowed_instance_states is not None else None
    )
    for label, inst_key in instance_alias_to_key.items():
        if label in shared_unaligned_labels:
            st_desc = format_states_label(inst_states_tuple)
            raise InstanceConfigError(
                f"{default_path}: party alias {label!r} ({st_desc}) contradicts shared "
                "no_party label"
            )
        for prev in shared_grouped.get(label, ()):
            overlap = contradicts_shared_states(prev.states, inst_states_tuple)
            if overlap is not None:
                st_desc = format_states_label(overlap or prev.states or inst_states_tuple)
                raise InstanceConfigError(
                    f"{default_path}: party alias {label!r} ({st_desc}) contradicts shared "
                    f"alias rule ({prev.key!r} vs {inst_key!r})"
                )
    for label in sorted(instance_unaligned_labels):
        if label in national_alias_to_key:
            st_desc = format_states_label(inst_states_tuple)
            raise InstanceConfigError(
                f"{default_path}: no_party label {label!r} ({st_desc}) contradicts shared "
                f"alias mapping to {national_alias_to_key[label]!r}"
            )
        for prev in shared_grouped.get(label, ()):
            overlap = contradicts_shared_states(prev.states, inst_states_tuple)
            if overlap is not None:
                st_desc = format_states_label(overlap or prev.states or inst_states_tuple)
                raise InstanceConfigError(
                    f"{default_path}: no_party label {label!r} ({st_desc}) contradicts shared "
                    f"alias rule mapping to {prev.key!r}"
                )

    inst_grouped: dict[str, list[AliasRule]] = {}
    for rule in instance_rules:
        where = rule.source_path if rule.source_path is not None else default_path
        if rule.key not in parties_by_key:
            raise InstanceConfigError(
                f"{where}: alias rule for {rule.label!r} references unknown party {rule.key!r}"
            )
        if allowed_instance_states is not None and rule.states is None:
            raise InstanceConfigError(
                f"{where}: instance alias rule for {rule.label!r} must declare 'states' "
                f"for its own state(s) {sorted(allowed_instance_states)}"
            )
        if allowed_instance_states is not None and rule.states is not None:
            for st in rule.states:
                if st not in allowed_instance_states:
                    raise InstanceConfigError(
                        f"{where}: alias rule for {rule.label!r} names state {st!r}, "
                        f"outside instance state(s) {sorted(allowed_instance_states)}"
                    )
        if rule.label in shared_unaligned_labels:
            st_desc = format_states_label(rule.states)
            raise InstanceConfigError(
                f"{where}: alias rule for {rule.label!r} ({st_desc}) contradicts shared "
                "no_party label"
            )
        if rule.label in national_alias_to_key:
            st_desc = format_states_label(rule.states)
            shared_key = national_alias_to_key[rule.label]
            if rule.key == shared_key:
                raise InstanceConfigError(
                    f"{where}: alias rule for {rule.label!r} ({st_desc}) is already declared "
                    f"in the shared file for {shared_key!r}; remove the duplicate entry"
                )
            raise InstanceConfigError(
                f"{where}: alias rule for {rule.label!r} ({st_desc}) contradicts shared alias "
                f"mapping to {shared_key!r}"
            )
        for prev in shared_grouped.get(rule.label, ()):
            if not _periods_overlap(prev, rule):
                continue
            overlap = contradicts_shared_states(prev.states, rule.states)
            if overlap is not None:
                st_desc = format_states_label(overlap or rule.states or prev.states)
                if rule.key == prev.key:
                    raise InstanceConfigError(
                        f"{where}: alias rule for {rule.label!r} ({st_desc}) is already declared "
                        f"in the shared file for {prev.key!r}; remove the duplicate entry"
                    )
                raise InstanceConfigError(
                    f"{where}: alias rule for {rule.label!r} ({st_desc}) contradicts shared "
                    f"alias rule ({prev.key!r} vs {rule.key!r})"
                )
        for prev in inst_grouped.get(rule.label, ()):
            if not _periods_overlap(prev, rule):
                continue
            overlap = same_scope_state_overlap(prev.states, rule.states)
            if overlap is not None:
                st_desc = format_states_label(overlap or None)
                raise InstanceConfigError(
                    f"{where}: overlapping alias rules for {rule.label!r} ({st_desc}: "
                    f"{prev.key!r} and {rule.key!r})"
                )
        inst_grouped.setdefault(rule.label, []).append(rule)

    combined: dict[str, tuple[AliasRule, ...]] = {}
    for label in dict.fromkeys((*shared_grouped, *inst_grouped)):
        combined[label] = (*shared_grouped.get(label, ()), *inst_grouped.get(label, ()))
    return combined
