"""Party identities and option mapping for ``wahlen``.

Ships a national registry of German parties (across renames and spelling
variants) and merges instance-specific local voter groups or explicit
party-less options from ``instances/<name>/elections/parties.toml``. Any
unmapped option stops the run and names its printed label.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from malenter.instance import (
    InstanceConfigError,
    field_error,
    read_toml,
    require_non_empty_str,
)
from wahlen.model import ContestRow, OptionRow, PartyKind

_NATIONAL_PARTIES_PATH = Path(__file__).resolve().parent / "data" / "national_parties.toml"
_PARTY_KINDS = frozenset({"party", "voter_group"})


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

    def to_dict(self) -> dict[str, str]:
        """Serialise to the OpenAPI ``Party`` schema."""
        return {
            "key": self.key,
            "short_name": self.short_name,
            "name": self.name,
            "kind": self.kind,
        }


def _normalize_label(label: str) -> str:
    return " ".join(label.strip().split())


@dataclass(frozen=True)
class PartyRegistry:
    """Resolved lookup table from printed option names to party identities."""

    parties_by_key: Mapping[str, PartyIdentity]
    alias_to_key: Mapping[str, str]
    unaligned_labels: frozenset[str] = frozenset()

    def lookup(self, option: OptionRow) -> str | None:
        """Resolve ``option`` to a ``party_key``, or ``None`` if explicitly party-less.

        Raises:
            PartyMappingError: If ``option`` is a ``list`` or ``candidate`` whose
                printed name is neither in the registry nor explicitly listed as
                party-less.
        """
        if option.kind in ("group", "answer"):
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

        raise PartyMappingError((option.printed_name,))

    def map_contests(
        self,
        contests: Sequence[ContestRow],
        *,
        election: str | None = None,
    ) -> dict[tuple[str, int, int], str | None]:
        """Map every option of ``contests`` keyed by ``(contest.kind, contest.position, opt.position)``.

        Collects all unmapped printed names before raising ``PartyMappingError``.
        """
        mapped: dict[tuple[str, int, int], str | None] = {}
        unmapped: list[str] = []
        seen_unmapped: set[str] = set()
        for contest in contests:
            seen_keys: dict[str, str] = {}
            for option in contest.options:
                try:
                    party_key = self.lookup(option)
                except PartyMappingError:
                    if option.printed_name not in seen_unmapped:
                        seen_unmapped.add(option.printed_name)
                        unmapped.append(option.printed_name)
                    continue
                if party_key is not None:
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
) -> tuple[list[PartyIdentity], set[str]]:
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
        identities.append(
            PartyIdentity(
                key=key,
                short_name=short_name,
                name=name,
                kind=cast("PartyKind", kind_raw),
                aliases=tuple(aliases),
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

    return identities, unaligned


def build_party_registry(
    national_parties: Sequence[PartyIdentity],
    instance_parties: Sequence[PartyIdentity] = (),
    unaligned_labels: frozenset[str] = frozenset(),
    *,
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

    return PartyRegistry(
        parties_by_key=parties_by_key,
        alias_to_key=alias_to_key,
        unaligned_labels=frozenset(_normalize_label(lbl) for lbl in unaligned_labels),
    )


def load_national_parties() -> list[PartyIdentity]:
    """Load the national party list shipped with ``packages/wahlen``."""
    raw = tomllib.loads(_NATIONAL_PARTIES_PATH.read_text(encoding="utf-8"))
    identities, _ = _parse_party_entries(raw, _NATIONAL_PARTIES_PATH)
    return identities


def load_party_registry(instance_parties_path: Path | None = None) -> PartyRegistry:
    """Load the national party list and merge optional instance ``parties.toml``."""
    national = load_national_parties()
    if instance_parties_path is None or not instance_parties_path.is_file():
        return build_party_registry(national)

    raw = read_toml(instance_parties_path)
    instance_parties, unaligned = _parse_party_entries(raw, instance_parties_path)
    return build_party_registry(
        national,
        instance_parties,
        frozenset(unaligned),
        source_path=instance_parties_path,
    )
