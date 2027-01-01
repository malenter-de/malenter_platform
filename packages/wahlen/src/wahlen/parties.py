"""Party identities and option mapping for ``wahlen``.

Ships a national registry of German parties (across renames and spelling
variants) and merges instance-specific local voter groups or explicit
party-less options from ``instances/<name>/elections/parties.toml``. Any
unmapped option stops the run and names its printed label; only a ballot of persons (a
mayoral election) keeps a name without a party.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

from election_files import OptionKind
from malenter.instance import InstanceConfigError, read_toml
from wahlen._parties_parse import normalize_label as _normalize_label
from wahlen._parties_parse import parse_party_entries, validate_alias_rules
from wahlen.model import BilingualText, ContestRow, ElectionKind, OptionRow, PartyKind

_NATIONAL_PARTIES_PATH = Path(__file__).resolve().parent / "data" / "national_parties.toml"
# Ballots that name persons. Everywhere else a reader's "candidate" carries a
# party label (the first votes of a federal election), so an unknown one stops.
_PERSON_ELECTIONS: frozenset[ElectionKind] = frozenset({"mayor", "district_administrator"})
_NATIONAL_RAW: Mapping[str, Any] = tomllib.loads(_NATIONAL_PARTIES_PATH.read_text(encoding="utf-8"))
_PRINTED_SUM_GROUP_LABELS: frozenset[str] = frozenset(
    lbl.casefold() for lbl in _NATIONAL_RAW.get("printed_sum_group_labels", ())
)
_SUM_LABEL_NAMES: Mapping[str, str] = _NATIONAL_RAW.get("sum_label_names", {})


def is_person_election(kind: ElectionKind) -> bool:
    """Return True when ``kind`` is a ballot of persons (mayoral or county administrator)."""
    return kind in _PERSON_ELECTIONS


def is_printed_sum_group_label(label: str) -> bool:
    """Return True when ``label`` is a printed residual sum (e.g. Einzelbewerber, Wählergruppen)."""
    return _normalize_label(label).casefold() in _PRINTED_SUM_GROUP_LABELS


def sum_label_name(label: str) -> str:
    """Return the readable name of a printed residual sum, or ``label`` itself."""
    return _SUM_LABEL_NAMES.get(_normalize_label(label).casefold(), label)


def effective_option_kind(kind: OptionKind, printed_name: str) -> OptionKind:
    """Return ``'group'`` for residual sum labels, otherwise the option's printed kind."""
    return "group" if kind == "group" or is_printed_sum_group_label(printed_name) else kind


class PartyMappingError(ValueError):
    """Raised when one or more ballot options cannot be mapped to a party identity."""

    def __init__(
        self,
        unmapped: Sequence[str],
        *,
        election: str | None = None,
        other_state_hints: Mapping[str, tuple[str, ...]] | None = None,
        state_prefix: str | None = None,
        target_files: Sequence[str] = (),
    ) -> None:
        self.unmapped = tuple(unmapped)
        self.election = election
        self.other_state_hints: Mapping[str, tuple[str, ...]] = (
            dict(other_state_hints) if other_state_hints else {}
        )
        self.state_prefix = state_prefix
        prefix = f"{election}: " if election else ""
        names = ", ".join(repr(name) for name in self.unmapped)
        detail = ""
        if self.other_state_hints:
            files_str = (
                " or ".join(target_files)
                if target_files
                else "elections/parties.toml or data/national_parties.toml"
            )
            parts: list[str] = []
            for lbl, states in self.other_state_hints.items():
                st_str = ", ".join(repr(s) for s in states)
                if state_prefix is not None:
                    parts.append(
                        f"{lbl!r} has alias rule(s) for state(s) {st_str} only, "
                        f"not for state {state_prefix!r}"
                    )
                else:
                    parts.append(
                        f"{lbl!r} has alias rule(s) for state(s) {st_str} only "
                        "(no state given for this reading)"
                    )
            detail = f" ({'; '.join(parts)}; add a rule in {files_str})"
        super().__init__(f"{prefix}unmapped ballot option(s): {names}{detail}")


class DuplicatePartyMappingError(PartyMappingError):
    """Raised when two options of one contest map to the same party identity."""

    def __init__(
        self,
        party_key: str,
        first_name: str,
        second_name: str,
        *,
        contest_kind: str,
        election: str | None = None,
    ) -> None:
        self.party_key = party_key
        self.first_name = first_name
        self.second_name = second_name
        self.contest_kind = contest_kind
        self.unmapped = ()
        self.election = election
        prefix = f"{election}: " if election else ""
        ValueError.__init__(
            self,
            f"{prefix}{contest_kind}: options {first_name!r} and {second_name!r} both map to "
            f"party key {party_key!r}",
        )


@dataclass(frozen=True)
class PartyIdentity:
    """Stable party or local voter group identity across elections."""

    key: str
    short_name: str
    name: str
    kind: PartyKind
    aliases: tuple[str, ...]
    successor_of: str | None = None
    evidence: str | None = None
    is_local: bool = False

    def evidence_text(self) -> str:
        """Return explicit evidence text or a concise summary of declared aliases."""
        if self.evidence:
            return self.evidence
        if len(self.aliases) <= 1:
            return "Single printed name."
        return f"Printed names: {', '.join(self.aliases)}."

    def to_dict(self) -> dict[str, str]:
        """Serialise to the OpenAPI ``Party`` schema."""
        return {
            "key": self.key,
            "short_name": self.short_name,
            "name": self.name,
            "kind": self.kind,
        }


@dataclass(frozen=True)
class PartyAlliance:
    """Alliance of parties whose votes are summed in a reference area when multiple members stand."""

    key: str
    printed_short: str
    name: str
    members: tuple[str, ...]
    reason: BilingualText
    default_member: str | None = None
    state_members: Mapping[str, str] = field(default_factory=dict)
    levels: tuple[str, ...] = ("country",)

    def member_for_state(self, state_prefix: str) -> str | None:
        """Return the single member party standing in ``state_prefix``, or ``None``."""
        return self.state_members.get(state_prefix, self.default_member)

    def applies_to_level(self, area_level: str | None) -> bool:
        """Return whether this alliance applies to reference area level ``area_level``."""
        if not self.levels:
            return False
        return area_level is None or area_level in self.levels


@dataclass(frozen=True)
class AliasRule:
    """Date- and/or state-scoped mapping from a printed label to a party key."""

    label: str
    key: str
    from_date: date | None = None
    to_date: date | None = None
    states: tuple[str, ...] | None = None
    evidence: str | None = None
    source_path: Path | None = None

    def matches_period(self, election_date: date | None) -> bool:
        """Return whether ``election_date`` falls inside ``[from_date, to_date]``."""
        if self.from_date is None and self.to_date is None:
            return True
        if election_date is None:
            return False
        if self.from_date is not None and election_date < self.from_date:
            return False
        return self.to_date is None or election_date <= self.to_date

    def matches(
        self,
        election_date: date | None,
        *,
        state_prefix: str | None = None,
    ) -> bool:
        """Return whether this rule applies on ``election_date`` in ``state_prefix``."""
        if self.states is not None and (state_prefix is None or state_prefix not in self.states):
            return False
        return self.matches_period(election_date)


@dataclass(frozen=True)
class PartyRegistry:
    """Resolved lookup table from printed option names to party identities."""

    parties_by_key: Mapping[str, PartyIdentity]
    alias_to_key: Mapping[str, str]
    unaligned_labels: frozenset[str] = frozenset()
    names_persons: bool = False
    alliances_by_key: Mapping[str, PartyAlliance] = field(default_factory=dict)
    member_to_alliance: Mapping[str, PartyAlliance] = field(default_factory=dict)
    alias_rules_by_label: Mapping[str, tuple[AliasRule, ...]] = field(default_factory=dict)
    state_prefix: str | None = None
    election_date: date | None = None
    instance_parties_path: Path | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.alliances_by_key, Mapping):
            object.__setattr__(self, "alliances_by_key", {})
        if not isinstance(self.member_to_alliance, Mapping):
            object.__setattr__(self, "member_to_alliance", {})
        if not isinstance(self.alias_rules_by_label, Mapping):
            object.__setattr__(self, "alias_rules_by_label", {})

    def alliance_for_party(self, party_key: str) -> PartyAlliance | None:
        """Return the alliance containing ``party_key``, or ``None``."""
        return self.member_to_alliance.get(party_key)

    def for_election(
        self,
        kind: ElectionKind,
        *,
        state_prefix: str | None = None,
        election_date: date | None = None,
    ) -> PartyRegistry:
        """Return the registry scoped to ``kind``, optional ``state_prefix`` and ``election_date``."""
        return replace(
            self,
            names_persons=kind in _PERSON_ELECTIONS,
            state_prefix=state_prefix,
            election_date=election_date,
        )

    def _resolve_state_alliance(self, key: str) -> str:
        if self.state_prefix is None:
            return key
        alliance = self.alliances_by_key.get(key)
        if alliance is None:
            return key
        member = alliance.member_for_state(self.state_prefix)
        return member if member is not None else key

    def _target_files(self) -> tuple[str, ...]:
        if self.instance_parties_path is not None:
            return (str(self.instance_parties_path), "data/national_parties.toml")
        return ("elections/parties.toml", "data/national_parties.toml")

    def _other_state_rules(self, candidates: Sequence[str]) -> dict[str, tuple[str, ...]]:
        hints: dict[str, tuple[str, ...]] = {}
        for cand in candidates:
            states: set[str] = set()
            for rule in self.alias_rules_by_label.get(cand, ()):
                if rule.states is None or not rule.matches_period(self.election_date):
                    continue
                if self.state_prefix is None or self.state_prefix not in rule.states:
                    states.update(rule.states)
            if states:
                hints[cand] = tuple(sorted(states))
        return hints

    def lookup(self, option: OptionRow) -> str | None:
        """Resolve ``option`` to a ``party_key``, or ``None`` if explicitly party-less.

        A state-scoped ``AliasRule`` takes precedence over an unscoped one when
        both match; a reading without a state (``state_prefix=None``) matches no
        rule that names ``states``. On a ballot of persons (``for_election`` of
        a mayoral election) a ``candidate`` the registry does not know returns
        ``None``: the name stays as printed, without a party identity.

        Raises:
            PartyMappingError: If the printed name is neither in the registry
                nor explicitly listed as party-less.
        """
        if option.kind in ("group", "answer") or is_printed_sum_group_label(option.printed_name):
            return None

        candidates = [_normalize_label(option.printed_name)]
        if option.printed_short is not None:
            short_norm = _normalize_label(option.printed_short)
            if short_norm not in candidates:
                candidates.append(short_norm)

        # Candidate order: full printed name before short label. Within one
        # candidate, state-scoped alias rules precede unscoped rules, which
        # precede flat aliases and explicit party-less labels.
        for cand in candidates:
            for require_states in (True, False):
                for rule in self.alias_rules_by_label.get(cand, ()):
                    if (rule.states is not None) != require_states:
                        continue
                    if rule.matches(self.election_date, state_prefix=self.state_prefix):
                        return self._resolve_state_alliance(rule.key)
            if cand in self.alias_to_key:
                return self._resolve_state_alliance(self.alias_to_key[cand])
            if cand in self.unaligned_labels:
                return None

        if self.names_persons and option.kind == "candidate":
            return None

        other_hints = self._other_state_rules(candidates)
        raise PartyMappingError(
            (option.printed_name,),
            other_state_hints=other_hints or None,
            state_prefix=self.state_prefix,
            target_files=self._target_files(),
        )

    def map_contests(
        self,
        contests: Sequence[ContestRow],
        *,
        election: str | None = None,
        active_positions: Mapping[tuple[str, int], frozenset[int]] | None = None,
    ) -> dict[tuple[str, int, int], str | None]:
        """Map every option of ``contests`` keyed by ``(contest.kind, contest.position, opt.position)``.

        When ``active_positions`` is provided, options absent from a contest's
        active set (e.g. all-zero local voter groups from other municipalities in
        a statewide workbook) are looked up best-effort so known national parties
        stay declared while unrelated foreign local groups do not stop the run.
        Every active option (or every option when ``active_positions`` is ``None``)
        must map cleanly or ``PartyMappingError`` is raised.
        """
        mapped: dict[tuple[str, int, int], str | None] = {}
        unmapped: list[str] = []
        seen_unmapped: set[str] = set()
        other_state_hints: dict[str, tuple[str, ...]] = {}
        for contest in contests:
            seen_keys: dict[str, str] = {}
            active_for_contest = (
                None
                if active_positions is None
                else active_positions.get((contest.kind, contest.position))
            )
            for option in contest.options:
                is_active = active_for_contest is None or option.position in active_for_contest
                try:
                    party_key = self.lookup(option)
                except PartyMappingError as exc:
                    if not is_active:
                        mapped[(contest.kind, contest.position, option.position)] = None
                        continue
                    if option.printed_name not in seen_unmapped:
                        seen_unmapped.add(option.printed_name)
                        unmapped.append(option.printed_name)
                    if exc.other_state_hints:
                        other_state_hints.update(exc.other_state_hints)
                    continue
                if party_key is not None and is_active:
                    prev_name = seen_keys.get(party_key)
                    if prev_name is not None:
                        raise DuplicatePartyMappingError(
                            party_key,
                            prev_name,
                            option.printed_name,
                            contest_kind=contest.kind,
                            election=election,
                        )
                    seen_keys[party_key] = option.printed_name
                mapped[(contest.kind, contest.position, option.position)] = party_key
        if unmapped:
            raise PartyMappingError(
                unmapped,
                election=election,
                other_state_hints=other_state_hints or None,
                state_prefix=self.state_prefix,
                target_files=self._target_files(),
            )
        return mapped


def _parse_party_entries(
    raw: Mapping[str, Any],
    path: Path,
) -> tuple[list[PartyIdentity], set[str], list[PartyAlliance], list[AliasRule]]:
    return parse_party_entries(
        raw,
        path,
        identity_cls=PartyIdentity,
        alliance_cls=PartyAlliance,
        rule_cls=AliasRule,
    )


def build_party_registry(
    national_parties: Sequence[PartyIdentity],
    instance_parties: Sequence[PartyIdentity] = (),
    unaligned_labels: frozenset[str] = frozenset(),
    *,
    alliances: Sequence[PartyAlliance] = (),
    alias_rules: Sequence[AliasRule] = (),
    instance_alias_rules: Sequence[AliasRule] = (),
    shared_unaligned_labels: AbstractSet[str] | None = None,
    instance_unaligned_labels: AbstractSet[str] = frozenset(),
    allowed_instance_states: AbstractSet[str] | None = None,
    source_path: Path | None = None,
    instance_parties_path: Path | None = None,
) -> PartyRegistry:
    """Combine national and instance party identities into one ``PartyRegistry``."""
    parties_by_key: dict[str, PartyIdentity] = {}
    alias_to_key: dict[str, str] = {}
    national_alias_to_key: dict[str, str] = {}
    instance_alias_to_key: dict[str, str] = {}
    where = source_path if source_path is not None else _NATIONAL_PARTIES_PATH

    for is_local, group in ((False, national_parties), (True, instance_parties)):
        for raw in group:
            identity = raw if raw.is_local == is_local else replace(raw, is_local=is_local)
            if identity.key in parties_by_key:
                raise InstanceConfigError(f"{where}: duplicate party key {identity.key!r}")
            parties_by_key[identity.key] = identity
            for alias in identity.aliases:
                existing = alias_to_key.get(alias)
                if existing is not None and existing != identity.key:
                    raise InstanceConfigError(
                        f"{where}: party alias {alias!r} maps to both {existing!r} and {identity.key!r}"
                    )
                alias_to_key[alias] = identity.key
                if is_local:
                    instance_alias_to_key[alias] = identity.key
                else:
                    national_alias_to_key[alias] = identity.key

    for identity in parties_by_key.values():
        pred_key = identity.successor_of
        if pred_key is None:
            continue
        if pred_key == identity.key:
            raise InstanceConfigError(f"{where}: party {identity.key!r} cannot continue itself")
        pred = parties_by_key.get(pred_key)
        if pred is None:
            raise InstanceConfigError(
                f"{where}: party {identity.key!r} references unknown successor_of {pred_key!r}"
            )
        if not identity.is_local and pred.is_local:
            raise InstanceConfigError(
                f"{where}: nationwide party {identity.key!r} cannot continue local party {pred.key!r}"
            )
        chain = [identity.key]
        while pred is not None:
            if pred.key in chain:
                raise InstanceConfigError(
                    f"{where}: parties continue each other in a circle: "
                    f"{' -> '.join([*chain, pred.key])}"
                )
            chain.append(pred.key)
            pred = parties_by_key.get(pred.successor_of) if pred.successor_of else None

    alliances_by_key: dict[str, PartyAlliance] = {}
    member_to_alliance: dict[str, PartyAlliance] = {}
    for alliance in alliances:
        if alliance.key in alliances_by_key:
            raise InstanceConfigError(f"{where}: duplicate alliance key {alliance.key!r}")
        for member in alliance.members:
            if member not in parties_by_key:
                raise InstanceConfigError(
                    f"{where}: alliance {alliance.key!r} references unknown member {member!r}"
                )
            if member in member_to_alliance:
                raise InstanceConfigError(
                    f"{where}: party {member!r} belongs to multiple alliances"
                )
            member_to_alliance[member] = alliance
        if alliance.default_member is not None and alliance.default_member not in alliance.members:
            raise InstanceConfigError(
                f"{where}: alliance {alliance.key!r} default_member {alliance.default_member!r} is not in members"
            )
        for st_pref, st_mem in alliance.state_members.items():
            if st_mem not in alliance.members:
                raise InstanceConfigError(
                    f"{where}: alliance {alliance.key!r} state_members[{st_pref!r}] = {st_mem!r} is not in members"
                )
        alliances_by_key[alliance.key] = alliance

    resolved_shared_unaligned = (
        unaligned_labels - set(instance_unaligned_labels)
        if shared_unaligned_labels is None
        else shared_unaligned_labels
    )
    alias_rules_by_label = validate_alias_rules(
        alias_rules,
        instance_alias_rules,
        parties_by_key=parties_by_key,
        national_alias_to_key=national_alias_to_key,
        instance_alias_to_key=instance_alias_to_key,
        shared_unaligned_labels=frozenset(
            _normalize_label(lbl) for lbl in resolved_shared_unaligned
        ),
        instance_unaligned_labels=frozenset(
            _normalize_label(lbl) for lbl in instance_unaligned_labels
        ),
        allowed_instance_states=allowed_instance_states,
        default_path=where,
    )

    return PartyRegistry(
        parties_by_key=parties_by_key,
        alias_to_key=alias_to_key,
        unaligned_labels=frozenset(_normalize_label(lbl) for lbl in unaligned_labels),
        alliances_by_key=alliances_by_key,
        member_to_alliance=member_to_alliance,
        alias_rules_by_label=alias_rules_by_label,
        instance_parties_path=instance_parties_path,
    )


def load_national_parties() -> list[PartyIdentity]:
    """Load the national party list shipped with ``packages/wahlen``."""
    raw = tomllib.loads(_NATIONAL_PARTIES_PATH.read_text(encoding="utf-8"))
    return _parse_party_entries(raw, _NATIONAL_PARTIES_PATH)[0]


def load_party_registry(
    instance_parties_path: Path | None = None,
    *,
    allowed_states: AbstractSet[str] | None = None,
) -> PartyRegistry:
    """Load the national party list and merge optional instance ``parties.toml``."""
    nat_raw = tomllib.loads(_NATIONAL_PARTIES_PATH.read_text(encoding="utf-8"))
    national, shared_unaligned, alliances, rules = _parse_party_entries(
        nat_raw, _NATIONAL_PARTIES_PATH
    )
    unaligned = set(shared_unaligned)
    instance_parties: list[PartyIdentity] = []
    inst_rules: list[AliasRule] = []
    inst_unaligned: set[str] = set()
    source_path: Path | None = None
    if instance_parties_path is not None and instance_parties_path.is_file():
        instance_parties, inst_unaligned, inst_alliances, inst_rules = _parse_party_entries(
            read_toml(instance_parties_path), instance_parties_path
        )
        unaligned |= inst_unaligned
        alliances = [*alliances, *inst_alliances]
        source_path = instance_parties_path
    return build_party_registry(
        national,
        instance_parties,
        frozenset(unaligned),
        alliances=alliances,
        alias_rules=rules,
        instance_alias_rules=inst_rules,
        shared_unaligned_labels=frozenset(shared_unaligned),
        instance_unaligned_labels=frozenset(inst_unaligned),
        allowed_instance_states=allowed_states,
        source_path=source_path,
        instance_parties_path=instance_parties_path,
    )
