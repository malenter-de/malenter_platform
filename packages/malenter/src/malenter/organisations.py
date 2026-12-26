"""Core organisation configuration, validation, alias matching and database storage.

Implements the ``core.organisation`` and ``core.organisation_relation`` domain
in the platform core beside ``malenter.areas``. Knows no municipality and no
specific enterprise.
"""

from __future__ import annotations

import re
import tomllib
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import psycopg

from malenter._area_keys import format_period, validate_date_range

ORGANISATION_KINDS: frozenset[str] = frozenset(
    {
        "municipality",
        "municipal_enterprise",
        "public_institution",
        "company",
        "cooperative",
        "special_purpose_association",
        "special_fund",
    }
)

ORGANISATION_RELATION_KINDS: frozenset[str] = frozenset(
    {
        "share",
        "membership",
        "successor",
    }
)

_SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_ARS_RE = re.compile(r"^[0-9]{12}$")
_LEADING_ENUM_RE = re.compile(r"^\s*\d+\s*\.?\)\s*")
_TRAILING_FOOTNOTE_RE = re.compile(r"(?:\s*(?:\*+|\d+\)))+\s*$")
_HYPHEN_WRAP_RE = re.compile(r"([A-Za-zÄÖÜäöüß])-\s+([A-Za-zÄÖÜäöüß])")
_WHITESPACE_RE = re.compile(r"\s+")

__all__ = [
    "ORGANISATION_KINDS",
    "ORGANISATION_RELATION_KINDS",
    "OrganisationEntry",
    "OrganisationError",
    "OrganisationRelationEntry",
    "OrganisationsConfig",
    "load_organisations_config",
    "match_printed_organisation",
    "normalize_printed_organisation_name",
    "periods_overlap",
    "store_organisation",
    "store_organisation_relation",
    "sync_organisations_config",
    "validate_organisations_config",
]


class OrganisationError(ValueError):
    """Raised when organisation configuration, matching or database storage is invalid."""


@dataclass(frozen=True)
class OrganisationEntry:
    """One declared period of validity of an organisation in instance configuration."""

    key: str
    kind: str
    name: str
    purpose_de: str
    purpose_en: str
    register_key: str | None = None
    seat_ars: str | None = None
    area_ars: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class OrganisationRelationEntry:
    """One declared holding, membership or succession relation between two organisations."""

    holder: str
    held: str
    kind: str
    share_pct: Decimal | None = None
    capital_eur: int | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    source_note: str | None = None
    source_document: str | None = None


@dataclass(frozen=True)
class OrganisationsConfig:
    """Validated set of organisations and relations declared by an instance."""

    organisations: tuple[OrganisationEntry, ...]
    relations: tuple[OrganisationRelationEntry, ...] = ()

    def by_key(self, key: str) -> tuple[OrganisationEntry, ...]:
        """Return every validity period declared for ``key``."""
        return tuple(entry for entry in self.organisations if entry.key == key)

    def municipality_for_ars(self, ars: str) -> OrganisationEntry | None:
        """Return the active municipality organisation tied to ``ars``, if declared."""
        matches = [
            entry
            for entry in self.organisations
            if entry.kind == "municipality" and entry.area_ars == ars
        ]
        if not matches:
            return None
        matches.sort(
            key=lambda e: (
                e.valid_to is not None,
                -(e.valid_from.toordinal() if e.valid_from is not None else 0),
            )
        )
        return matches[0]


def periods_overlap(
    start_a: date | None,
    end_a: date | None,
    start_b: date | None,
    end_b: date | None,
) -> bool:
    """Return whether two closed date intervals ``[start, end]`` share at least one day.

    ``None`` denotes an open start (``-infinity``) or open end (``+infinity``).
    """
    if start_a is not None and end_b is not None and start_a > end_b:
        return False
    return not (start_b is not None and end_a is not None and start_b > end_a)


def _date_in_period(day: date, valid_from: date | None, valid_to: date | None) -> bool:
    if valid_from is not None and day < valid_from:
        return False
    return not (valid_to is not None and day > valid_to)


def _parse_optional_date(raw: Any, label: str) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned:
            return None
        try:
            return date.fromisoformat(cleaned)
        except ValueError as exc:
            msg = f"{label} must be an ISO 8601 date (YYYY-MM-DD), got {raw!r}."
            raise OrganisationError(msg) from exc
    msg = f"{label} must be a date or ISO 8601 date string, got {type(raw).__name__}."
    raise OrganisationError(msg)


def _parse_optional_decimal(raw: Any, label: str) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        msg = f"{label} must be a decimal number, not bool."
        raise OrganisationError(msg)
    if isinstance(raw, Decimal):
        val = raw
    elif isinstance(raw, (int, float, str)):
        text = str(raw).strip().replace(",", ".")
        if not text:
            return None
        try:
            val = Decimal(text)
        except InvalidOperation as exc:
            msg = f"{label} must be a valid decimal number, got {raw!r}."
            raise OrganisationError(msg) from exc
    else:
        msg = f"{label} must be a number or decimal string, got {type(raw).__name__}."
        raise OrganisationError(msg)
    if not val.is_finite():
        msg = f"{label} must be finite, got {raw!r}."
        raise OrganisationError(msg)
    return val


def _parse_optional_int(raw: Any, label: str) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        msg = f"{label} must be an integer, got {raw!r}."
        raise OrganisationError(msg)
    return raw


def _require_non_empty_text(raw: Any, label: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        msg = f"{label} must be a non-empty string."
        raise OrganisationError(msg)
    return raw.strip()


def _optional_text(raw: Any, label: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        msg = f"{label} must be a string, got {type(raw).__name__}."
        raise OrganisationError(msg)
    cleaned = raw.strip()
    return cleaned if cleaned else None


def normalize_printed_organisation_name(raw: str) -> str:
    """Normalize a printed organisation name from a statutory overview for matching.

    Strips leading item numbers (``1)``, ``2.)``), trailing footnote markers
    (``*``, ``**``, ``1)``), rejoins hyphenated line wraps, collapses whitespace
    and folds case (``casefold``).
    """
    text = raw.strip()
    text = _LEADING_ENUM_RE.sub("", text)
    text = _TRAILING_FOOTNOTE_RE.sub("", text)
    text = _HYPHEN_WRAP_RE.sub(r"\1\2", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    # Re-strip trailing footnote marker if a line-wrap preceded it.
    text = _TRAILING_FOOTNOTE_RE.sub("", text).strip()
    return text.casefold()


_SHARE_SUM_LIMIT = Decimal("100.01")
_TOP_LEVEL_KEYS = frozenset({"organisations", "relations"})
_ORG_KEYS = frozenset(
    {
        "key",
        "kind",
        "name",
        "purpose_de",
        "purpose_en",
        "register_key",
        "seat_ars",
        "area_ars",
        "valid_from",
        "valid_to",
        "aliases",
    }
)
_REL_KEYS = frozenset(
    {
        "holder",
        "held",
        "kind",
        "share_pct",
        "capital_eur",
        "valid_from",
        "valid_to",
        "source_note",
        "source",
        "source_document",
    }
)


def _validate_successor_acyclic(relations: Sequence[OrganisationRelationEntry]) -> None:
    """Refuse any directed cycle in ``successor`` relations."""
    adj: dict[str, list[str]] = defaultdict(list)
    for rel in relations:
        if rel.kind == "successor":
            adj[rel.holder].append(rel.held)

    state: dict[str, int] = {}  # 0/absent=unvisited, 1=visiting, 2=done

    def _dfs(node: str, trail: list[str]) -> None:
        state[node] = 1
        trail.append(node)
        for nxt in adj.get(node, ()):
            st = state.get(nxt, 0)
            if st == 1:
                cycle_start = trail.index(nxt)
                cycle = " -> ".join([*trail[cycle_start:], nxt])
                msg = f"Successor relations form a cycle: {cycle}."
                raise OrganisationError(msg)
            if st == 0:
                _dfs(nxt, trail)
        trail.pop()
        state[node] = 2

    for key in sorted(adj):
        if state.get(key, 0) == 0:
            _dfs(key, [])


def _validate_share_sums(relations: Sequence[OrganisationRelationEntry]) -> None:
    """Ensure the sum of overlapping ``share`` relations for every held org never exceeds 100 % (with 0.01 % rounding tolerance)."""
    by_held: dict[str, list[OrganisationRelationEntry]] = {}
    for rel in relations:
        if rel.kind == "share" and rel.share_pct is not None:
            by_held.setdefault(rel.held, []).append(rel)

    for held_key, entries in sorted(by_held.items()):
        # Collect every date where the active set of share relations can change.
        # For closed intervals [s, e], the active set can change at s and at e + 1 day,
        # plus we sample before the earliest finite start to cover open-started intervals.
        boundary_dates: set[date] = set()
        for rel in entries:
            if rel.valid_from is not None:
                boundary_dates.add(rel.valid_from)
            if rel.valid_to is not None:
                boundary_dates.add(rel.valid_to)
                if rel.valid_to < date.max:
                    boundary_dates.add(rel.valid_to + timedelta(days=1))
        probe_dates: list[date] = sorted(boundary_dates)
        if probe_dates:
            earliest = probe_dates[0]
            if earliest > date.min:
                probe_dates.insert(0, earliest - timedelta(days=1))
            latest = probe_dates[-1]
            if latest < date.max:
                probe_dates.append(latest + timedelta(days=1))
        else:
            # All relations are open-ended on both sides; any single date tests them all.
            probe_dates = [date(2000, 1, 1)]

        for probe in probe_dates:
            active = [
                rel for rel in entries if _date_in_period(probe, rel.valid_from, rel.valid_to)
            ]
            total = sum((rel.share_pct for rel in active if rel.share_pct is not None), Decimal(0))
            if total > _SHARE_SUM_LIMIT:
                holders_desc = ", ".join(
                    f"{rel.holder} ({rel.share_pct}%)"
                    for rel in sorted(active, key=lambda r: r.holder)
                )
                msg = (
                    f"Share relations for organisation {held_key!r} sum to {total}% "
                    f"(above 100%) on {probe.isoformat()}: {holders_desc}."
                )
                raise OrganisationError(msg)


def validate_organisations_config(config: OrganisationsConfig) -> OrganisationsConfig:
    """Validate every organisation and relation rule; raise :class:`OrganisationError` on fault."""
    by_key: dict[str, list[OrganisationEntry]] = {}
    alias_owners: dict[str, list[OrganisationEntry]] = {}

    for idx, org in enumerate(config.organisations, start=1):
        label = f"organisations[{idx}] ({org.key!r})"
        if not isinstance(org.key, str) or not _SLUG_RE.fullmatch(org.key):
            msg = (
                f"Organisation entry #{idx} has invalid key {org.key!r}; expected lowercase "
                "ASCII slug matching ^[a-z0-9]+(-[a-z0-9]+)*$."
            )
            raise OrganisationError(msg)
        if org.kind not in ORGANISATION_KINDS:
            allowed = ", ".join(sorted(ORGANISATION_KINDS))
            msg = (
                f"Organisation {org.key!r} has unknown kind {org.kind!r}; "
                f"expected one of ({allowed})."
            )
            raise OrganisationError(msg)
        if not org.name.strip():
            msg = f"Organisation {org.key!r} must have a non-empty name."
            raise OrganisationError(msg)
        if not org.purpose_de.strip():
            msg = f"Organisation {org.key!r} must have a non-empty German purpose (purpose_de)."
            raise OrganisationError(msg)
        if not org.purpose_en.strip():
            msg = f"Organisation {org.key!r} must have a non-empty English purpose (purpose_en)."
            raise OrganisationError(msg)
        if org.seat_ars is not None and not _ARS_RE.fullmatch(org.seat_ars):
            msg = f"Organisation {org.key!r} has invalid seat_ars {org.seat_ars!r}; expected 12 digits."
            raise OrganisationError(msg)
        if org.area_ars is not None and not _ARS_RE.fullmatch(org.area_ars):
            msg = f"Organisation {org.key!r} has invalid area_ars {org.area_ars!r}; expected 12 digits."
            raise OrganisationError(msg)
        if org.kind == "municipality" and org.area_ars is None:
            msg = f"Municipality organisation {org.key!r} must declare area_ars (12-digit regional key)."
            raise OrganisationError(msg)
        if org.kind != "municipality" and org.area_ars is not None:
            msg = (
                f"Organisation {org.key!r} has kind {org.kind!r} and must not set area_ars "
                "(only municipalities tie directly to an area; use seat_ars for the seat)."
            )
            raise OrganisationError(msg)
        try:
            validate_date_range(org.valid_from, org.valid_to, label)
        except ValueError as exc:
            raise OrganisationError(str(exc)) from exc

        for prior in by_key.get(org.key, ()):
            if periods_overlap(prior.valid_from, prior.valid_to, org.valid_from, org.valid_to):
                msg = (
                    f"Organisation {org.key!r} has overlapping validity periods: "
                    f"{format_period(prior.valid_from, prior.valid_to)} and "
                    f"{format_period(org.valid_from, org.valid_to)}."
                )
                raise OrganisationError(msg)
        by_key.setdefault(org.key, []).append(org)

        for raw_alias in (org.name, *org.aliases):
            norm = normalize_printed_organisation_name(raw_alias)
            if not norm:
                msg = f"Organisation {org.key!r} declares an empty alias {raw_alias!r}."
                raise OrganisationError(msg)
            for prior_org in alias_owners.get(norm, ()):
                if prior_org.key != org.key and periods_overlap(
                    prior_org.valid_from, prior_org.valid_to, org.valid_from, org.valid_to
                ):
                    msg = (
                        f"Printed name alias {raw_alias!r} is claimed by both {prior_org.key!r} "
                        f"and {org.key!r} in overlapping periods."
                    )
                    raise OrganisationError(msg)
            alias_owners.setdefault(norm, []).append(org)

    known_keys = set(by_key)
    seen_relations: dict[tuple[str, str, str], list[OrganisationRelationEntry]] = {}
    for idx, rel in enumerate(config.relations, start=1):
        if rel.holder not in known_keys:
            msg = (
                f"Relation #{idx} names holder {rel.holder!r}, which does not exist in "
                "the instance's organisations configuration."
            )
            raise OrganisationError(msg)
        if rel.held not in known_keys:
            msg = (
                f"Relation #{idx} names held organisation {rel.held!r}, which does not exist in "
                "the instance's organisations configuration."
            )
            raise OrganisationError(msg)
        if rel.holder == rel.held:
            msg = (
                f"Relation #{idx} relates organisation {rel.holder!r} to itself "
                f"({rel.kind!r}), which is forbidden."
            )
            raise OrganisationError(msg)
        if rel.kind not in ORGANISATION_RELATION_KINDS:
            allowed = ", ".join(sorted(ORGANISATION_RELATION_KINDS))
            msg = (
                f"Relation ({rel.holder!r} -> {rel.held!r}) has unknown kind {rel.kind!r}; "
                f"expected one of ({allowed})."
            )
            raise OrganisationError(msg)
        if rel.share_pct is not None and (
            rel.share_pct < Decimal(0) or rel.share_pct > Decimal("100")
        ):
            msg = (
                f"Relation ({rel.holder!r} -> {rel.held!r}) has share_pct {rel.share_pct}%; "
                "share must lie between 0% and 100%."
            )
            raise OrganisationError(msg)
        if rel.capital_eur is not None and rel.capital_eur < 0:
            msg = (
                f"Relation ({rel.holder!r} -> {rel.held!r}) has negative capital_eur "
                f"{rel.capital_eur}; capital_eur must be >= 0."
            )
            raise OrganisationError(msg)
        try:
            validate_date_range(
                rel.valid_from,
                rel.valid_to,
                f"Relation ({rel.holder!r} -> {rel.held!r}, {rel.kind!r})",
            )
        except ValueError as exc:
            raise OrganisationError(str(exc)) from exc

        holder_periods = by_key[rel.holder]
        held_periods = by_key[rel.held]
        if rel.kind == "successor":
            # Successor (held) must be active during the succession relation.
            if not any(
                periods_overlap(o.valid_from, o.valid_to, rel.valid_from, rel.valid_to)
                for o in held_periods
            ):
                msg = (
                    f"Successor relation ({rel.holder!r} -> {rel.held!r}) period "
                    f"{format_period(rel.valid_from, rel.valid_to)} lies outside the validity "
                    f"periods of successor {rel.held!r}."
                )
                raise OrganisationError(msg)
        else:
            if not any(
                periods_overlap(o.valid_from, o.valid_to, rel.valid_from, rel.valid_to)
                for o in holder_periods
            ):
                msg = (
                    f"Relation ({rel.holder!r} -> {rel.held!r}, {rel.kind!r}) period "
                    f"{format_period(rel.valid_from, rel.valid_to)} lies outside the validity "
                    f"periods of holder {rel.holder!r}."
                )
                raise OrganisationError(msg)
            if not any(
                periods_overlap(o.valid_from, o.valid_to, rel.valid_from, rel.valid_to)
                for o in held_periods
            ):
                msg = (
                    f"Relation ({rel.holder!r} -> {rel.held!r}, {rel.kind!r}) period "
                    f"{format_period(rel.valid_from, rel.valid_to)} lies outside the validity "
                    f"periods of held organisation {rel.held!r}."
                )
                raise OrganisationError(msg)

        rel_key = (rel.holder, rel.held, rel.kind)
        for prior_rel in seen_relations.get(rel_key, ()):
            if periods_overlap(
                prior_rel.valid_from, prior_rel.valid_to, rel.valid_from, rel.valid_to
            ):
                msg = (
                    f"Relation ({rel.holder!r} -> {rel.held!r}, {rel.kind!r}) has overlapping "
                    f"validity periods: {format_period(prior_rel.valid_from, prior_rel.valid_to)} "
                    f"and {format_period(rel.valid_from, rel.valid_to)}."
                )
                raise OrganisationError(msg)
        seen_relations.setdefault(rel_key, []).append(rel)

    _validate_successor_acyclic(config.relations)
    _validate_share_sums(config.relations)
    return config


def load_organisations_config(path: Path) -> OrganisationsConfig:
    """Read and validate an instance's ``organisations.toml`` configuration file."""
    if not path.is_file():
        msg = f"Organisations configuration file does not exist: {path}."
        raise OrganisationError(msg)
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        msg = f"Could not parse organisations configuration {path}: {exc}"
        raise OrganisationError(msg) from exc

    unknown_top = sorted(set(raw.keys()) - _TOP_LEVEL_KEYS)
    if unknown_top:
        msg = f"{path}: unknown key(s) at top level: {', '.join(unknown_top)}."
        raise OrganisationError(msg)

    raw_orgs = raw.get("organisations", [])
    if not isinstance(raw_orgs, list):
        msg = f"{path}: 'organisations' must be an array of tables ([[organisations]])."
        raise OrganisationError(msg)
    raw_rels = raw.get("relations", [])
    if not isinstance(raw_rels, list):
        msg = f"{path}: 'relations' must be an array of tables ([[relations]])."
        raise OrganisationError(msg)

    organisations: list[OrganisationEntry] = []
    for idx, entry in enumerate(raw_orgs, start=1):
        if not isinstance(entry, Mapping):
            msg = f"{path}: organisations[{idx}] must be a table."
            raise OrganisationError(msg)
        unknown_org = sorted(set(entry.keys()) - _ORG_KEYS)
        if unknown_org:
            msg = f"{path}: organisations[{idx}] has unknown key(s): {', '.join(unknown_org)}."
            raise OrganisationError(msg)
        key = _require_non_empty_text(entry.get("key"), f"{path}: organisations[{idx}].key")
        kind = _require_non_empty_text(entry.get("kind"), f"{path}: organisations[{idx}].kind")
        name = _require_non_empty_text(entry.get("name"), f"{path}: organisations[{idx}].name")
        purpose_de = _require_non_empty_text(
            entry.get("purpose_de"), f"{path}: organisations[{idx}].purpose_de"
        )
        purpose_en = _require_non_empty_text(
            entry.get("purpose_en"), f"{path}: organisations[{idx}].purpose_en"
        )
        register_key = _optional_text(
            entry.get("register_key"), f"{path}: organisations[{idx}].register_key"
        )
        seat_ars = _optional_text(entry.get("seat_ars"), f"{path}: organisations[{idx}].seat_ars")
        area_ars = _optional_text(entry.get("area_ars"), f"{path}: organisations[{idx}].area_ars")
        if kind == "municipality" and area_ars is None and seat_ars is not None:
            area_ars = seat_ars
        if kind == "municipality" and seat_ars is None and area_ars is not None:
            seat_ars = area_ars
        valid_from = _parse_optional_date(
            entry.get("valid_from"), f"{path}: organisations[{idx}].valid_from"
        )
        valid_to = _parse_optional_date(
            entry.get("valid_to"), f"{path}: organisations[{idx}].valid_to"
        )
        raw_aliases = entry.get("aliases", [])
        if not isinstance(raw_aliases, list) or not all(isinstance(a, str) for a in raw_aliases):
            msg = f"{path}: organisations[{idx}].aliases must be a list of strings."
            raise OrganisationError(msg)
        aliases = tuple(a.strip() for a in raw_aliases if a.strip())
        organisations.append(
            OrganisationEntry(
                key=key,
                kind=kind,
                name=name,
                purpose_de=purpose_de,
                purpose_en=purpose_en,
                register_key=register_key,
                seat_ars=seat_ars,
                area_ars=area_ars,
                valid_from=valid_from,
                valid_to=valid_to,
                aliases=aliases,
            )
        )

    relations: list[OrganisationRelationEntry] = []
    for idx, entry in enumerate(raw_rels, start=1):
        if not isinstance(entry, Mapping):
            msg = f"{path}: relations[{idx}] must be a table."
            raise OrganisationError(msg)
        unknown_rel = sorted(set(entry.keys()) - _REL_KEYS)
        if unknown_rel:
            msg = f"{path}: relations[{idx}] has unknown key(s): {', '.join(unknown_rel)}."
            raise OrganisationError(msg)
        holder = _require_non_empty_text(entry.get("holder"), f"{path}: relations[{idx}].holder")
        held = _require_non_empty_text(entry.get("held"), f"{path}: relations[{idx}].held")
        kind = _require_non_empty_text(entry.get("kind"), f"{path}: relations[{idx}].kind")
        share_pct = _parse_optional_decimal(
            entry.get("share_pct"), f"{path}: relations[{idx}].share_pct"
        )
        capital_eur = _parse_optional_int(
            entry.get("capital_eur"), f"{path}: relations[{idx}].capital_eur"
        )
        valid_from = _parse_optional_date(
            entry.get("valid_from"), f"{path}: relations[{idx}].valid_from"
        )
        valid_to = _parse_optional_date(entry.get("valid_to"), f"{path}: relations[{idx}].valid_to")
        source_note = _optional_text(
            entry.get("source_note") if "source_note" in entry else entry.get("source"),
            f"{path}: relations[{idx}].source_note",
        )
        source_document = _optional_text(
            entry.get("source_document"),
            f"{path}: relations[{idx}].source_document",
        )
        relations.append(
            OrganisationRelationEntry(
                holder=holder,
                held=held,
                kind=kind,
                share_pct=share_pct,
                capital_eur=capital_eur,
                valid_from=valid_from,
                valid_to=valid_to,
                source_note=source_note,
                source_document=source_document,
            )
        )

    return validate_organisations_config(
        OrganisationsConfig(
            organisations=tuple(organisations),
            relations=tuple(relations),
        )
    )


def match_printed_organisation(
    config: OrganisationsConfig,
    printed_name: str,
    *,
    fiscal_year: int | None = None,
) -> OrganisationEntry:
    """Match a document's printed organisation name to one configured organisation.

    Raises:
        OrganisationError: With a clear sentence when no configured organisation
            matches or when the printed name matches more than one organisation.
    """
    norm = normalize_printed_organisation_name(printed_name)
    if not norm:
        msg = "Cannot match an empty printed organisation name."
        raise OrganisationError(msg)

    matched: list[OrganisationEntry] = []
    for org in config.organisations:
        candidates = {normalize_printed_organisation_name(a) for a in (org.name, *org.aliases)}
        if norm in candidates:
            matched.append(org)

    if not matched:
        msg = (
            f"Printed organisation name {printed_name!r} (normalized {norm!r}) matches no "
            "organisation in the instance's organisations.toml configuration."
        )
        raise OrganisationError(msg)

    if fiscal_year is not None and len(matched) > 1:
        year_start = date(fiscal_year, 1, 1)
        year_end = date(fiscal_year, 12, 31)
        in_year = [
            org
            for org in matched
            if periods_overlap(org.valid_from, org.valid_to, year_start, year_end)
        ]
        if in_year:
            matched = in_year

    distinct_keys = {org.key for org in matched}
    if len(distinct_keys) > 1:
        names = ", ".join(sorted(distinct_keys))
        msg = f"Printed organisation name {printed_name!r} matches multiple organisations: {names}."
        raise OrganisationError(msg)

    # Prefer the latest period for the matched key.
    matched.sort(
        key=lambda o: (
            o.valid_to is not None,
            -(o.valid_from.toordinal() if o.valid_from is not None else 0),
        )
    )
    return matched[0]


def store_organisation(
    cur: psycopg.Cursor[Any],
    *,
    owner_area_id: int,
    key: str,
    kind: str,
    name: str,
    purpose_de: str,
    purpose_en: str,
    register_key: str | None = None,
    seat_area_id: int | None = None,
    area_id: int | None = None,
    area_ars: str | None = None,
    valid_from: date | None = None,
    valid_to: date | None = None,
) -> int:
    """Insert or update an organisation period in ``core.organisation`` for ``owner_area_id``."""
    if not _SLUG_RE.fullmatch(key):
        msg = f"Invalid organisation key {key!r}; expected lowercase ASCII slug."
        raise OrganisationError(msg)
    if kind not in ORGANISATION_KINDS:
        allowed = ", ".join(sorted(ORGANISATION_KINDS))
        msg = f"Unknown organisation kind {kind!r}; expected one of ({allowed})."
        raise OrganisationError(msg)
    if not name.strip() or not purpose_de.strip() or not purpose_en.strip():
        msg = f"Organisation {key!r} requires non-empty name, purpose_de and purpose_en."
        raise OrganisationError(msg)
    if area_ars is not None and not _ARS_RE.fullmatch(area_ars):
        msg = f"Organisation {key!r} has invalid 12-digit area_ars {area_ars!r}."
        raise OrganisationError(msg)
    if kind == "municipality" and area_id is None and area_ars is None:
        msg = f"Municipality organisation {key!r} requires area_id or area_ars."
        raise OrganisationError(msg)
    if kind != "municipality" and (area_id is not None or area_ars is not None):
        msg = f"Organisation {key!r} with kind {kind!r} must have area_id=None and area_ars=None."
        raise OrganisationError(msg)
    try:
        validate_date_range(valid_from, valid_to, f"Organisation {key!r}")
    except ValueError as exc:
        raise OrganisationError(str(exc)) from exc

    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtext('core.organisation'), hashtext(%s))",
        (f"{owner_area_id}:{key}",),
    )
    existing = cur.execute(
        """
        SELECT id, register_key, kind, name, purpose_de, purpose_en,
               seat_area_id, area_id, area_ars, valid_to
        FROM core.organisation
        WHERE owner_area_id = %s AND key = %s AND valid_from IS NOT DISTINCT FROM %s
        """,
        (owner_area_id, key, valid_from),
    ).fetchone()
    if existing is not None:
        existing_id = int(existing[0])
        expected = (
            register_key,
            kind,
            name,
            purpose_de,
            purpose_en,
            seat_area_id,
            area_id,
            area_ars,
            valid_to,
        )
        actual = (
            existing[1],
            existing[2],
            existing[3],
            existing[4],
            existing[5],
            existing[6],
            existing[7],
            None if existing[8] is None else str(existing[8]).strip(),
            existing[9],
        )
        if actual == expected:
            return existing_id
        overlapping = cur.execute(
            """
            SELECT id, valid_from, valid_to
            FROM core.organisation
            WHERE owner_area_id = %s
              AND key = %s
              AND valid_from IS DISTINCT FROM %s
              AND (%s::date IS NULL OR valid_to IS NULL OR %s::date <= valid_to)
              AND (valid_from IS NULL OR %s::date IS NULL OR valid_from <= %s::date)
            ORDER BY valid_from ASC NULLS FIRST, id ASC
            LIMIT 1
            """,
            (owner_area_id, key, valid_from, valid_from, valid_from, valid_to, valid_to),
        ).fetchone()
        if overlapping is not None:
            msg = (
                f"Organisation {key!r} already exists as id={int(overlapping[0])} for "
                f"{format_period(overlapping[1], overlapping[2])}, overlapping requested period "
                f"{format_period(valid_from, valid_to)}."
            )
            raise OrganisationError(msg)
        cur.execute(
            """
            UPDATE core.organisation
            SET register_key = %s,
                kind = %s,
                name = %s,
                purpose_de = %s,
                purpose_en = %s,
                seat_area_id = %s,
                area_id = %s,
                area_ars = %s,
                valid_to = %s
            WHERE id = %s
            """,
            (
                register_key,
                kind,
                name,
                purpose_de,
                purpose_en,
                seat_area_id,
                area_id,
                area_ars,
                valid_to,
                existing_id,
            ),
        )
        return existing_id

    overlapping = cur.execute(
        """
        SELECT id, valid_from, valid_to
        FROM core.organisation
        WHERE owner_area_id = %s
          AND key = %s
          AND valid_from IS DISTINCT FROM %s
          AND (%s::date IS NULL OR valid_to IS NULL OR %s::date <= valid_to)
          AND (valid_from IS NULL OR %s::date IS NULL OR valid_from <= %s::date)
        ORDER BY valid_from ASC NULLS FIRST, id ASC
        LIMIT 1
        """,
        (owner_area_id, key, valid_from, valid_from, valid_from, valid_to, valid_to),
    ).fetchone()
    if overlapping is not None:
        msg = (
            f"Organisation {key!r} already exists as id={int(overlapping[0])} for "
            f"{format_period(overlapping[1], overlapping[2])}, overlapping requested period "
            f"{format_period(valid_from, valid_to)}."
        )
        raise OrganisationError(msg)

    row = cur.execute(
        """
        INSERT INTO core.organisation (
            owner_area_id, key, register_key, kind, name, purpose_de, purpose_en,
            seat_area_id, area_id, area_ars, valid_from, valid_to
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            owner_area_id,
            key,
            register_key,
            kind,
            name,
            purpose_de,
            purpose_en,
            seat_area_id,
            area_id,
            area_ars,
            valid_from,
            valid_to,
        ),
    ).fetchone()
    if row is None:
        msg = "INSERT INTO core.organisation did not return an id."
        raise RuntimeError(msg)
    return int(row[0])


def _validate_db_share_sums_for_held(
    cur: psycopg.Cursor[Any],
    *,
    owner_area_id: int,
    held_id: int,
    held_key: str,
    exclude_relation_id: int | None = None,
    candidate: OrganisationRelationEntry | None = None,
) -> None:
    if exclude_relation_id is not None:
        existing_shares = cur.execute(
            """
            SELECT r.holder_id, o.key, r.share_pct, r.valid_from, r.valid_to
            FROM core.organisation_relation r
            JOIN core.organisation o ON o.id = r.holder_id
            WHERE r.owner_area_id = %s AND r.held_id = %s
              AND r.kind = 'share' AND r.share_pct IS NOT NULL
              AND r.id <> %s
            """,
            (owner_area_id, held_id, exclude_relation_id),
        ).fetchall()
    else:
        existing_shares = cur.execute(
            """
            SELECT r.holder_id, o.key, r.share_pct, r.valid_from, r.valid_to
            FROM core.organisation_relation r
            JOIN core.organisation o ON o.id = r.holder_id
            WHERE r.owner_area_id = %s AND r.held_id = %s
              AND r.kind = 'share' AND r.share_pct IS NOT NULL
            """,
            (owner_area_id, held_id),
        ).fetchall()
    combined = [
        OrganisationRelationEntry(
            holder=str(r[1]),
            held=held_key,
            kind="share",
            share_pct=Decimal(str(r[2])),
            valid_from=r[3],
            valid_to=r[4],
        )
        for r in existing_shares
    ]
    if candidate is not None:
        combined.append(candidate)
    _validate_share_sums(combined)


def store_organisation_relation(
    cur: psycopg.Cursor[Any],
    *,
    owner_area_id: int,
    holder_id: int,
    held_id: int,
    kind: str,
    share_pct: Decimal | None = None,
    capital_eur: int | None = None,
    valid_from: date | None = None,
    valid_to: date | None = None,
    document_id: int | None = None,
    source_note: str | None = None,
    validate_share_sum: bool = True,
) -> int:
    """Validate and insert or update an organisation relation, refusing overlaps or share > 100 %."""
    if kind not in ORGANISATION_RELATION_KINDS:
        allowed = ", ".join(sorted(ORGANISATION_RELATION_KINDS))
        msg = f"Unknown relation kind {kind!r}; expected one of ({allowed})."
        raise OrganisationError(msg)
    if holder_id == held_id:
        msg = f"Organisation id={holder_id} cannot relate to itself ({kind!r})."
        raise OrganisationError(msg)
    if share_pct is not None and (share_pct < Decimal(0) or share_pct > Decimal("100")):
        msg = f"Relation share_pct must be between 0% and 100%, got {share_pct}%."
        raise OrganisationError(msg)
    try:
        validate_date_range(valid_from, valid_to, f"Relation ({holder_id} -> {held_id}, {kind!r})")
    except ValueError as exc:
        raise OrganisationError(str(exc)) from exc

    rows = cur.execute(
        "SELECT id, key FROM core.organisation WHERE id IN (%s, %s)",
        (holder_id, held_id),
    ).fetchall()
    by_id = {int(r[0]): str(r[1]) for r in rows}
    if holder_id not in by_id:
        msg = f"Holder organisation id={holder_id} does not exist in core.organisation."
        raise OrganisationError(msg)
    if held_id not in by_id:
        msg = f"Held organisation id={held_id} does not exist in core.organisation."
        raise OrganisationError(msg)

    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtext('core.organisation_relation'), hashtext(%s))",
        (f"{owner_area_id}:{held_id}",),
    )

    existing = cur.execute(
        """
        SELECT id, share_pct, capital_eur, valid_to, document_id, source_note
        FROM core.organisation_relation
        WHERE owner_area_id = %s AND holder_id = %s AND held_id = %s AND kind = %s
          AND valid_from IS NOT DISTINCT FROM %s
        """,
        (owner_area_id, holder_id, held_id, kind, valid_from),
    ).fetchone()
    if existing is not None:
        existing_id = int(existing[0])
        if (
            existing[1] == share_pct
            and existing[2] == capital_eur
            and existing[3] == valid_to
            and existing[4] == document_id
            and existing[5] == source_note
        ):
            return existing_id
        overlapping = cur.execute(
            """
            SELECT id, valid_from, valid_to
            FROM core.organisation_relation
            WHERE owner_area_id = %s AND holder_id = %s AND held_id = %s AND kind = %s
              AND valid_from IS DISTINCT FROM %s
              AND (%s::date IS NULL OR valid_to IS NULL OR %s::date <= valid_to)
              AND (valid_from IS NULL OR %s::date IS NULL OR valid_from <= %s::date)
            LIMIT 1
            """,
            (
                owner_area_id,
                holder_id,
                held_id,
                kind,
                valid_from,
                valid_from,
                valid_from,
                valid_to,
                valid_to,
            ),
        ).fetchone()
        if overlapping is not None:
            msg = (
                f"Relation ({by_id[holder_id]!r} -> {by_id[held_id]!r}, {kind!r}) already exists for "
                f"{format_period(overlapping[1], overlapping[2])}, overlapping requested period "
                f"{format_period(valid_from, valid_to)}."
            )
            raise OrganisationError(msg)
        if validate_share_sum and kind == "share" and share_pct is not None:
            _validate_db_share_sums_for_held(
                cur,
                owner_area_id=owner_area_id,
                held_id=held_id,
                held_key=by_id[held_id],
                exclude_relation_id=existing_id,
                candidate=OrganisationRelationEntry(
                    holder=by_id[holder_id],
                    held=by_id[held_id],
                    kind="share",
                    share_pct=share_pct,
                    valid_from=valid_from,
                    valid_to=valid_to,
                ),
            )
        cur.execute(
            """
            UPDATE core.organisation_relation
            SET share_pct = %s,
                capital_eur = %s,
                valid_to = %s,
                document_id = %s,
                source_note = %s
            WHERE id = %s
            """,
            (share_pct, capital_eur, valid_to, document_id, source_note, existing_id),
        )
        return existing_id

    overlapping = cur.execute(
        """
        SELECT id, valid_from, valid_to
        FROM core.organisation_relation
        WHERE owner_area_id = %s AND holder_id = %s AND held_id = %s AND kind = %s
          AND valid_from IS DISTINCT FROM %s
          AND (%s::date IS NULL OR valid_to IS NULL OR %s::date <= valid_to)
          AND (valid_from IS NULL OR %s::date IS NULL OR valid_from <= %s::date)
        LIMIT 1
        """,
        (
            owner_area_id,
            holder_id,
            held_id,
            kind,
            valid_from,
            valid_from,
            valid_from,
            valid_to,
            valid_to,
        ),
    ).fetchone()
    if overlapping is not None:
        msg = (
            f"Relation ({by_id[holder_id]!r} -> {by_id[held_id]!r}, {kind!r}) already exists for "
            f"{format_period(overlapping[1], overlapping[2])}, overlapping requested period "
            f"{format_period(valid_from, valid_to)}."
        )
        raise OrganisationError(msg)

    if validate_share_sum and kind == "share" and share_pct is not None:
        _validate_db_share_sums_for_held(
            cur,
            owner_area_id=owner_area_id,
            held_id=held_id,
            held_key=by_id[held_id],
            candidate=OrganisationRelationEntry(
                holder=by_id[holder_id],
                held=by_id[held_id],
                kind="share",
                share_pct=share_pct,
                valid_from=valid_from,
                valid_to=valid_to,
            ),
        )

    row = cur.execute(
        """
        INSERT INTO core.organisation_relation (
            owner_area_id, holder_id, held_id, kind, share_pct, capital_eur,
            valid_from, valid_to, document_id, source_note
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            owner_area_id,
            holder_id,
            held_id,
            kind,
            share_pct,
            capital_eur,
            valid_from,
            valid_to,
            document_id,
            source_note,
        ),
    ).fetchone()
    if row is None:
        msg = "INSERT INTO core.organisation_relation did not return an id."
        raise RuntimeError(msg)
    return int(row[0])


def sync_organisations_config(
    cur: psycopg.Cursor[Any],
    config: OrganisationsConfig,
    *,
    owner_area_id: int,
    area_id_by_ars: Mapping[str, int],
    document_id: int | None = None,
    document_ids_by_filename: Mapping[str, int] | None = None,
) -> dict[tuple[str, date | None], int]:
    """Validate and reconcile every organisation and relation of ``owner_area_id`` from ``config``."""
    validate_organisations_config(config)
    org_ids: dict[tuple[str, date | None], int] = {}
    latest_id_by_key: dict[str, int] = {}

    by_key: dict[str, list[OrganisationEntry]] = defaultdict(list)
    for org in config.organisations:
        by_key[org.key].append(org)

    for key, entries in by_key.items():
        cur.execute(
            "SELECT pg_advisory_xact_lock(hashtext('core.organisation'), hashtext(%s))",
            (f"{owner_area_id}:{key}",),
        )
        existing_rows = cur.execute(
            """
            SELECT id, valid_from, valid_to
            FROM core.organisation
            WHERE owner_area_id = %s AND key = %s
            ORDER BY valid_from ASC NULLS FIRST, id ASC
            """,
            (owner_area_id, key),
        ).fetchall()
        configured_vfs = {e.valid_from for e in entries}
        existing_by_vf: dict[date | None, int] = {r[1]: int(r[0]) for r in existing_rows}
        stale_rows = [r for r in existing_rows if r[1] not in configured_vfs]
        stale_iter = iter(stale_rows)

        # Plan in-place updates (exact valid_from matches and re-dated stale rows) vs new inserts.
        # validate_organisations_config() already verified that all configured entries for `key`
        # are pairwise non-overlapping; applying updates in place avoids transient overlap errors
        # when a split/conversion date moves earlier or later across two adjacent periods.
        planned_updates: list[tuple[int, OrganisationEntry, int | None, int | None]] = []
        planned_inserts: list[tuple[OrganisationEntry, int | None, int | None]] = []

        for org in entries:
            seat_id = area_id_by_ars.get(org.seat_ars) if org.seat_ars is not None else None
            area_id = area_id_by_ars.get(org.area_ars) if org.area_ars is not None else None
            if org.kind == "municipality" and org.area_ars is None and area_id is None:
                msg = f"Municipality organisation {org.key!r} must declare a 12-digit area_ars."
                raise OrganisationError(msg)
            matched_id = existing_by_vf.get(org.valid_from)
            if matched_id is not None:
                planned_updates.append((matched_id, org, seat_id, area_id))
            else:
                reusable_row = next(stale_iter, None)
                if reusable_row is not None:
                    planned_updates.append((int(reusable_row[0]), org, seat_id, area_id))
                else:
                    planned_inserts.append((org, seat_id, area_id))

        # Apply all in-place updates first (no unique-key collision because reused rows change
        # from a valid_from outside configured_vfs to a valid_from outside existing_by_vf).
        for target_id, org, seat_id, area_id in planned_updates:
            cur.execute(
                """
                UPDATE core.organisation
                SET register_key = %s,
                    kind = %s,
                    name = %s,
                    purpose_de = %s,
                    purpose_en = %s,
                    seat_area_id = %s,
                    area_id = %s,
                    area_ars = %s,
                    valid_from = %s,
                    valid_to = %s
                WHERE id = %s
                """,
                (
                    org.register_key,
                    org.kind,
                    org.name,
                    org.purpose_de,
                    org.purpose_en,
                    seat_id,
                    area_id,
                    org.area_ars if org.kind == "municipality" else None,
                    org.valid_from,
                    org.valid_to,
                    target_id,
                ),
            )
            org_ids[(org.key, org.valid_from)] = target_id
            latest_id_by_key[org.key] = target_id

        # Insert any brand-new periods after all existing periods have been adjusted.
        for org, seat_id, area_id in planned_inserts:
            oid = store_organisation(
                cur,
                owner_area_id=owner_area_id,
                key=org.key,
                register_key=org.register_key,
                kind=org.kind,
                name=org.name,
                purpose_de=org.purpose_de,
                purpose_en=org.purpose_en,
                seat_area_id=seat_id,
                area_id=area_id,
                area_ars=org.area_ars if org.kind == "municipality" else None,
                valid_from=org.valid_from,
                valid_to=org.valid_to,
            )
            org_ids[(org.key, org.valid_from)] = oid
            latest_id_by_key[org.key] = oid

    def _pick_org_id(
        candidates: list[OrganisationEntry],
        key: str,
        rel_from: date | None,
        rel_to: date | None,
    ) -> int:
        for cand in candidates:
            if periods_overlap(cand.valid_from, cand.valid_to, rel_from, rel_to):
                return org_ids[(cand.key, cand.valid_from)]
        return latest_id_by_key[key]

    resolved_rels: list[tuple[int, int, OrganisationRelationEntry, int | None]] = []
    desired_rel_keys: set[tuple[int, int, str, date | None]] = set()
    for rel in config.relations:
        holder_candidates = [o for o in config.organisations if o.key == rel.holder]
        held_candidates = [o for o in config.organisations if o.key == rel.held]
        holder_id = _pick_org_id(holder_candidates, rel.holder, rel.valid_from, rel.valid_to)
        held_id = _pick_org_id(held_candidates, rel.held, rel.valid_from, rel.valid_to)
        rel_doc_id = (
            (document_ids_by_filename or {}).get(rel.source_document)
            if rel.source_document is not None
            else document_id
        )
        resolved_rels.append((holder_id, held_id, rel, rel_doc_id))
        desired_rel_keys.add((holder_id, held_id, rel.kind, rel.valid_from))

    # Reconcile core.organisation_relation for this instance: delete relations removed or re-dated
    # from organisations.toml before upserting declared ones (never touching other instances).
    existing_rels = cur.execute(
        """
        SELECT id, holder_id, held_id, kind, valid_from
        FROM core.organisation_relation
        WHERE owner_area_id = %s
        """,
        (owner_area_id,),
    ).fetchall()
    keep_rel_ids = [
        int(r[0])
        for r in existing_rels
        if (int(r[1]), int(r[2]), str(r[3]), r[4]) in desired_rel_keys
    ]
    if existing_rels:
        if keep_rel_ids:
            cur.execute(
                """
                DELETE FROM core.organisation_relation
                WHERE owner_area_id = %s AND NOT (id = ANY(%s))
                """,
                (owner_area_id, keep_rel_ids),
            )
        else:
            cur.execute(
                "DELETE FROM core.organisation_relation WHERE owner_area_id = %s",
                (owner_area_id,),
            )

    touched_share_held: dict[int, str] = {}
    for holder_id, held_id, rel, rel_doc_id in resolved_rels:
        store_organisation_relation(
            cur,
            owner_area_id=owner_area_id,
            holder_id=holder_id,
            held_id=held_id,
            kind=rel.kind,
            share_pct=rel.share_pct,
            capital_eur=rel.capital_eur,
            valid_from=rel.valid_from,
            valid_to=rel.valid_to,
            document_id=rel_doc_id,
            source_note=rel.source_note,
            validate_share_sum=False,
        )
        if rel.kind == "share" and rel.share_pct is not None:
            touched_share_held[held_id] = rel.held

    for held_id, held_key in touched_share_held.items():
        _validate_db_share_sums_for_held(
            cur,
            owner_area_id=owner_area_id,
            held_id=held_id,
            held_key=held_key,
        )

    return org_ids
