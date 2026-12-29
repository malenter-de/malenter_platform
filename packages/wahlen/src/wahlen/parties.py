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
_PRINTED_SUM_GROUP_LABELS = frozenset(
    {
        "einzelbewerber",
        "einzelbewerber/-in",
        "einzelbewerber/-innen",
        "einzelbewerber/in",
        "einzelbewerber:in",
        "einzelbewerber:innen",
        "einzelbewerber/einzelbewerberinnen",
        "wählergruppen",
    }
)


def is_person_election(kind: ElectionKind) -> bool:
    """Return True when ``kind`` is a ballot of persons (mayoral or county administrator)."""
    return kind in _PERSON_ELECTIONS


def is_printed_sum_group_label(label: str) -> bool:
    """Return True when ``label`` is a printed residual sum (e.g. Einzelbewerber, Wählergruppen)."""
    return _normalize_label(label).casefold() in _PRINTED_SUM_GROUP_LABELS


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

    def __post_init__(self) -> None:
        if not isinstance(self.alliances_by_key, Mapping):
            object.__setattr__(self, "alliances_by_key", {})
        if not isinstance(self.member_to_alliance, Mapping):
            object.__setattr__(self, "member_to_alliance", {})

    def alliance_for_party(self, party_key: str) -> PartyAlliance | None:
        """Return the alliance containing ``party_key``, or ``None``."""
        return self.member_to_alliance.get(party_key)

    def for_election(self, kind: ElectionKind) -> PartyRegistry:
        """Return the registry as it applies to an election of ``kind``."""
        return replace(self, names_persons=kind in _PERSON_ELECTIONS)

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

        for cand in candidates:
            if cand in self.alias_to_key:
                return self.alias_to_key[cand]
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


def _parse_party_entries(
    raw: Mapping[str, Any],
    path: Path,
) -> tuple[list[PartyIdentity], set[str], list[PartyAlliance]]:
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
        alliances.append(
            PartyAlliance(
                key=key,
                printed_short=printed_short,
                name=name,
                members=tuple(members),
                reason=reason,
            )
        )

    return identities, unaligned, alliances


def build_party_registry(
    national_parties: Sequence[PartyIdentity],
    instance_parties: Sequence[PartyIdentity] = (),
    unaligned_labels: frozenset[str] = frozenset(),
    *,
    alliances: Sequence[PartyAlliance] = (),
    source_path: Path | None = None,
) -> PartyRegistry:
    """Combine national and instance party identities into one ``PartyRegistry``."""
    parties_by_key: dict[str, PartyIdentity] = {}
    alias_to_key: dict[str, str] = {}
    where = source_path if source_path is not None else _NATIONAL_PARTIES_PATH

    for identity in (*national_parties, *instance_parties):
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
        alliances_by_key[alliance.key] = alliance

    return PartyRegistry(
        parties_by_key=parties_by_key,
        alias_to_key=alias_to_key,
        unaligned_labels=frozenset(_normalize_label(lbl) for lbl in unaligned_labels),
        alliances_by_key=alliances_by_key,
        member_to_alliance=member_to_alliance,
    )


def load_national_parties() -> list[PartyIdentity]:
    """Load the national party list shipped with ``packages/wahlen``."""
    raw = tomllib.loads(_NATIONAL_PARTIES_PATH.read_text(encoding="utf-8"))
    identities, _, _ = _parse_party_entries(raw, _NATIONAL_PARTIES_PATH)
    return identities


def load_party_registry(instance_parties_path: Path | None = None) -> PartyRegistry:
    """Load the national party list and merge optional instance ``parties.toml``."""
    nat_raw = tomllib.loads(_NATIONAL_PARTIES_PATH.read_text(encoding="utf-8"))
    national, nat_unaligned, nat_alliances = _parse_party_entries(nat_raw, _NATIONAL_PARTIES_PATH)
    if instance_parties_path is None or not instance_parties_path.is_file():
        return build_party_registry(
            national,
            unaligned_labels=frozenset(nat_unaligned),
            alliances=nat_alliances,
        )

    raw = read_toml(instance_parties_path)
    instance_parties, unaligned, inst_alliances = _parse_party_entries(raw, instance_parties_path)
    return build_party_registry(
        national,
        instance_parties,
        frozenset(nat_unaligned | unaligned),
        alliances=(*nat_alliances, *inst_alliances),
        source_path=instance_parties_path,
    )
