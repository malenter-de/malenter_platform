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
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any, cast

from election_files import OptionKind
from malenter.instance import (
    InstanceConfigError,
    field_error,
    optional_non_empty_str,
    read_toml,
    require_non_empty_str,
)
from wahlen.model import BilingualText, ContestRow, ElectionKind, OptionRow, PartyKind

_NATIONAL_PARTIES_PATH = Path(__file__).resolve().parent / "data" / "national_parties.toml"
_PARTY_KINDS = frozenset({"party", "voter_group"})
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

    def __init__(self, unmapped: Sequence[str], *, election: str | None = None) -> None:
        self.unmapped = tuple(unmapped)
        self.election = election
        prefix = f"{election}: " if election else ""
        names = ", ".join(repr(name) for name in self.unmapped)
        super().__init__(f"{prefix}unmapped ballot option(s): {names}")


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
    """Date-scoped mapping from a printed label to a party key when names change hands."""

    label: str
    key: str
    from_date: date | None = None
    to_date: date | None = None
    evidence: str | None = None

    def matches(self, election_date: date) -> bool:
        """Return whether ``election_date`` falls inside ``[from_date, to_date]``."""
        if self.from_date is not None and election_date < self.from_date:
            return False
        return self.to_date is None or election_date <= self.to_date


def _normalize_label(label: str) -> str:
    return " ".join(label.strip().split())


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

    def __post_init__(self) -> None:
        for attr in ("alliances_by_key", "member_to_alliance", "alias_rules_by_label"):
            if not isinstance(getattr(self, attr), Mapping):
                object.__setattr__(self, attr, {})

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

    def lookup(self, option: OptionRow) -> str | None:
        """Resolve ``option`` to a ``party_key``, or ``None`` if explicitly party-less.

        On a ballot of persons (``for_election`` of a mayoral election) a
        ``candidate`` the registry does not know returns ``None``: the name
        stays as printed, without a party identity.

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

        if self.election_date is not None:
            for cand in candidates:
                for rule in self.alias_rules_by_label.get(cand, ()):
                    if rule.matches(self.election_date):
                        return self._resolve_state_alliance(rule.key)

        for cand in candidates:
            if cand in self.alias_to_key:
                return self._resolve_state_alliance(self.alias_to_key[cand])
            if cand in self.unaligned_labels:
                return None

        if self.names_persons and option.kind == "candidate":
            return None

        raise PartyMappingError((option.printed_name,))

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
                except PartyMappingError:
                    if not is_active:
                        mapped[(contest.kind, contest.position, option.position)] = None
                        continue
                    if option.printed_name not in seen_unmapped:
                        seen_unmapped.add(option.printed_name)
                        unmapped.append(option.printed_name)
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
            raise PartyMappingError(unmapped, election=election)
        return mapped


def _parse_optional_date(raw: Any, path: Path, field_name: str) -> date | None:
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


def _parse_party_entries(
    raw: Mapping[str, Any],
    path: Path,
) -> tuple[list[PartyIdentity], set[str], list[PartyAlliance], list[AliasRule]]:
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
            aliases.append(_normalize_label(alias))
        successor_of = optional_non_empty_str(item, "successor_of", path, f"{prefix}.successor_of")
        evidence = optional_non_empty_str(item, "evidence", path, f"{prefix}.evidence")
        identities.append(
            PartyIdentity(
                key,
                short_name,
                name,
                cast("PartyKind", kind_raw),
                tuple(aliases),
                successor_of,
                evidence,
            )
        )

    unaligned: set[str] = set()
    no_party_raw = raw.get("no_party", [])
    if not isinstance(no_party_raw, list):
        raise field_error(path, "no_party", "must be a list of strings")
    for idx, label in enumerate(no_party_raw):
        if not isinstance(label, str) or not label.strip():
            raise field_error(path, f"no_party[{idx}]", "must be a non-empty string")
        unaligned.add(_normalize_label(label))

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
            if not (
                isinstance(st_pref, str)
                and st_pref.strip()
                and isinstance(st_mem, str)
                and st_mem.strip()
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
            PartyAlliance(
                key,
                printed_short,
                name,
                tuple(members),
                reason,
                default_member,
                state_members,
                tuple(levels_raw),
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
        label = _normalize_label(require_non_empty_str(item, "label", path, f"{prefix}.label"))
        key = require_non_empty_str(item, "key", path, f"{prefix}.key")
        from_d = _parse_optional_date(item.get("from"), path, f"{prefix}.from")
        to_d = _parse_optional_date(item.get("to"), path, f"{prefix}.to")
        if from_d is None and to_d is None:
            raise field_error(path, prefix, "must declare at least one of 'from' or 'to'")
        if from_d is not None and to_d is not None and to_d < from_d:
            raise field_error(path, f"{prefix}.to", f"({to_d}) precedes from ({from_d})")
        evidence = optional_non_empty_str(item, "evidence", path, f"{prefix}.evidence")
        alias_rules.append(
            AliasRule(label=label, key=key, from_date=from_d, to_date=to_d, evidence=evidence)
        )

    return identities, unaligned, alliances, alias_rules


def build_party_registry(
    national_parties: Sequence[PartyIdentity],
    instance_parties: Sequence[PartyIdentity] = (),
    unaligned_labels: frozenset[str] = frozenset(),
    *,
    alliances: Sequence[PartyAlliance] = (),
    alias_rules: Sequence[AliasRule] = (),
    source_path: Path | None = None,
) -> PartyRegistry:
    """Combine national and instance party identities into one ``PartyRegistry``."""
    parties_by_key: dict[str, PartyIdentity] = {}
    alias_to_key: dict[str, str] = {}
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

    rules_grouped: dict[str, list[AliasRule]] = {}
    for rule in alias_rules:
        if rule.key not in parties_by_key:
            raise InstanceConfigError(
                f"{where}: alias rule for {rule.label!r} references unknown party {rule.key!r}"
            )
        for prev in rules_grouped.get(rule.label, ()):
            starts = (
                prev.to_date is None or rule.from_date is None or rule.from_date <= prev.to_date
            )
            ends = rule.to_date is None or prev.from_date is None or prev.from_date <= rule.to_date
            if starts and ends:
                raise InstanceConfigError(
                    f"{where}: overlapping alias rules for {rule.label!r} ({prev.key!r} and {rule.key!r})"
                )
        rules_grouped.setdefault(rule.label, []).append(rule)

    return PartyRegistry(
        parties_by_key=parties_by_key,
        alias_to_key=alias_to_key,
        unaligned_labels=frozenset(_normalize_label(lbl) for lbl in unaligned_labels),
        alliances_by_key=alliances_by_key,
        member_to_alliance=member_to_alliance,
        alias_rules_by_label={lbl: tuple(rs) for lbl, rs in rules_grouped.items()},
    )


def load_national_parties() -> list[PartyIdentity]:
    """Load the national party list shipped with ``packages/wahlen``."""
    raw = tomllib.loads(_NATIONAL_PARTIES_PATH.read_text(encoding="utf-8"))
    return _parse_party_entries(raw, _NATIONAL_PARTIES_PATH)[0]


def load_party_registry(instance_parties_path: Path | None = None) -> PartyRegistry:
    """Load the national party list and merge optional instance ``parties.toml``."""
    nat_raw = tomllib.loads(_NATIONAL_PARTIES_PATH.read_text(encoding="utf-8"))
    national, unaligned, alliances, rules = _parse_party_entries(nat_raw, _NATIONAL_PARTIES_PATH)
    instance_parties: list[PartyIdentity] = []
    source_path: Path | None = None
    if instance_parties_path is not None and instance_parties_path.is_file():
        instance_parties, inst_unaligned, inst_alliances, inst_rules = _parse_party_entries(
            read_toml(instance_parties_path), instance_parties_path
        )
        unaligned |= inst_unaligned
        alliances = [*alliances, *inst_alliances]
        rules = [*rules, *inst_rules]
        source_path = instance_parties_path
    return build_party_registry(
        national,
        instance_parties,
        frozenset(unaligned),
        alliances=alliances,
        alias_rules=rules,
        source_path=source_path,
    )
