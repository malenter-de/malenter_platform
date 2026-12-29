"""TOML configuration parser and validator for ``wahlen.places``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from malenter.instance import (
    InstanceConfigError,
    field_error,
    read_toml,
    require_non_empty_str,
)
from wahlen.model import BilingualText


class PlaceConfigError(InstanceConfigError):
    """Raised when ``places.toml`` has invalid periods or an unexplained break."""


def canonical_unit_number(number: str) -> str:
    """Normalise a district number for matching (strip leading zeros on purely numeric codes)."""
    cleaned = number.strip()
    if cleaned.isdigit():
        return str(int(cleaned))
    return cleaned


@dataclass(frozen=True)
class UnitMatch:
    """Disambiguated polling-district selector pairing a printed number with its register size."""

    number: str
    entitled: int

    @property
    def canonical_number(self) -> str:
        """Normalised district number for matching across varying zero-padding."""
        return canonical_unit_number(self.number)


@dataclass(frozen=True)
class PlacePeriod:
    """One validity period (or single-election override) of a place's polling-district numbers."""

    from_date: date | None
    to_date: date | None
    numbers: tuple[str, ...]
    evidence: BilingualText
    comparable_with_next: bool
    break_reason: BilingualText | None
    election: str | None = None
    matches: tuple[UnitMatch, ...] = ()

    @property
    def canonical_numbers(self) -> frozenset[str]:
        """Normalised unit numbers for matching across varying zero-padding."""
        return frozenset(canonical_unit_number(n) for n in self.numbers)

    @property
    def all_canonical_numbers(self) -> frozenset[str]:
        """All canonical numbers referenced by ``numbers`` and ``matches``."""
        return self.canonical_numbers | frozenset(m.canonical_number for m in self.matches)

    def covers(self, election_date: date) -> bool:
        """Return whether ``election_date`` lies within ``[from_date, to_date]``."""
        if self.from_date is None:
            return False
        if election_date < self.from_date:
            return False
        return self.to_date is None or election_date <= self.to_date


@dataclass(frozen=True)
class PlaceDef:
    """One named place and its chronological unit-number periods."""

    slug: str
    name: str
    periods: tuple[PlacePeriod, ...]
    election_overrides: Mapping[str, PlacePeriod] = field(default_factory=dict)

    def period_for(
        self,
        election_date: date,
        *,
        election_slug: str | None = None,
    ) -> tuple[int, PlacePeriod] | None:
        """Return ``(period_index, period)`` covering ``election_date`` or ``election_slug``."""
        if election_slug is not None and election_slug in self.election_overrides:
            override = self.election_overrides[election_slug]
            base_idx = 0
            for idx, period in enumerate(self.periods):
                if period.covers(election_date):
                    base_idx = idx
                    break
            return base_idx, override
        for idx, period in enumerate(self.periods):
            if period.covers(election_date):
                return idx, period
        return None


@dataclass(frozen=True)
class UnresolvedElection:
    """Election whose polling districts cannot be assigned to places."""

    election: str
    reason: BilingualText


@dataclass(frozen=True)
class PlacesConfig:
    """Validated places and unresolved-elections declaration for one instance."""

    places: tuple[PlaceDef, ...]
    unresolved: tuple[UnresolvedElection, ...]

    def unresolved_map(self) -> dict[str, BilingualText]:
        """Map unresolved election slugs to their bilingual reasons."""
        return {entry.election: entry.reason for entry in self.unresolved}

    def place_by_slug(self) -> dict[str, PlaceDef]:
        """Map place slugs to their definitions."""
        return {place.slug: place for place in self.places}


def _parse_date_field(value: Any, path: Path, field_name: str) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise PlaceConfigError(
                f"{path}: field {field_name!r} must be an ISO date YYYY-MM-DD, got {value!r}"
            ) from exc
    raise PlaceConfigError(
        f"{path}: field {field_name!r} must be a date, got {type(value).__name__}"
    )


def _parse_bilingual_text(raw: Any, path: Path, field_name: str) -> BilingualText:
    if not isinstance(raw, Mapping):
        raise PlaceConfigError(f"{path}: field {field_name!r} must be a table with 'de' and 'en'")
    de = require_non_empty_str(raw, "de", path, f"{field_name}.de")
    en = require_non_empty_str(raw, "en", path, f"{field_name}.en")
    return BilingualText(de=de, en=en)


def _parse_matches(raw: Any, path: Path, prefix: str) -> tuple[UnitMatch, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise PlaceConfigError(f"{path}: {prefix}.match must be a list of tables")
    out: list[UnitMatch] = []
    seen: set[tuple[str, int]] = set()
    for m_idx, item in enumerate(raw):
        mp = f"{prefix}.match[{m_idx}]"
        if not isinstance(item, Mapping):
            raise PlaceConfigError(f"{path}: {mp} must be a table")
        num = require_non_empty_str(item, "number", path, f"{mp}.number")
        ent = item.get("entitled")
        if isinstance(ent, bool) or not isinstance(ent, int) or ent < 0:
            raise PlaceConfigError(f"{path}: {mp}.entitled must be a non-negative integer")
        sig = (canonical_unit_number(num), ent)
        if sig in seen:
            raise PlaceConfigError(
                f"{path}: {mp} duplicates match ({num!r}, entitled={ent}) in {prefix}"
            )
        seen.add(sig)
        out.append(UnitMatch(number=num, entitled=ent))
    return tuple(out)


def _format_unit_label(numbers: tuple[str, ...], matches: tuple[UnitMatch, ...]) -> str:
    parts = list(numbers)
    parts.extend(f"{m.number} (entitled={m.entitled})" for m in matches)
    return ", ".join(parts)


def parse_places_config(raw: Mapping[str, Any], path: Path) -> PlacesConfig:
    """Validate a parsed ``places.toml`` mapping into ``PlacesConfig``."""
    raw_places = raw.get("place", [])
    if not isinstance(raw_places, list):
        raise PlaceConfigError(f"{path}: 'place' must be a list of tables")

    places: list[PlaceDef] = []
    seen_slugs: set[str] = set()

    for p_idx, p_raw in enumerate(raw_places):
        p_prefix = f"place[{p_idx}]"
        if not isinstance(p_raw, Mapping):
            raise PlaceConfigError(f"{path}: {p_prefix} must be a table")
        slug = require_non_empty_str(p_raw, "slug", path, f"{p_prefix}.slug")
        if slug in seen_slugs:
            raise PlaceConfigError(f"{path}: duplicate place slug {slug!r}")
        seen_slugs.add(slug)
        name = require_non_empty_str(p_raw, "name", path, f"{p_prefix}.name")

        raw_units = p_raw.get("units")
        if not isinstance(raw_units, list) or not raw_units:
            raise PlaceConfigError(
                f"{path}: place {slug!r} must declare at least one [[place.units]] period"
            )

        parsed_periods: list[
            tuple[
                date,
                date | None,
                tuple[str, ...],
                tuple[UnitMatch, ...],
                BilingualText,
                bool | None,
                BilingualText | None,
            ]
        ] = []
        raw_overrides: list[
            tuple[
                str,
                tuple[str, ...],
                tuple[UnitMatch, ...],
                BilingualText,
                bool | None,
                BilingualText | None,
            ]
        ] = []
        seen_override_slugs: set[str] = set()

        for u_idx, u_raw in enumerate(raw_units):
            u_prefix = f"place[{slug}].units[{u_idx}]"
            if not isinstance(u_raw, Mapping):
                raise PlaceConfigError(f"{path}: {u_prefix} must be a table")
            has_election = "election" in u_raw and u_raw["election"] is not None
            has_elections = "elections" in u_raw and u_raw["elections"] is not None
            if has_election and has_elections:
                raise PlaceConfigError(
                    f"{path}: {u_prefix} cannot declare both 'election' and 'elections'"
                )
            if not has_election and not has_elections:
                raise PlaceConfigError(
                    f"{path}: {u_prefix} must declare either 'election' or 'elections'"
                )

            numbers_raw = u_raw.get("numbers")
            numbers: list[str] = []
            if numbers_raw is not None:
                if not isinstance(numbers_raw, list):
                    raise PlaceConfigError(
                        f"{path}: {u_prefix}.numbers must be a list of unit numbers"
                    )
                for n_idx, num in enumerate(numbers_raw):
                    if not isinstance(num, str) or not num.strip():
                        raise PlaceConfigError(
                            f"{path}: {u_prefix}.numbers[{n_idx}] must be a non-empty string"
                        )
                    numbers.append(num.strip())

            matches = _parse_matches(u_raw.get("match"), path, u_prefix)
            if not numbers and not matches:
                raise PlaceConfigError(
                    f"{path}: {u_prefix} must declare a non-empty 'numbers' or 'match' list"
                )

            evidence = _parse_bilingual_text(u_raw.get("evidence"), path, f"{u_prefix}.evidence")
            comp_raw = u_raw.get("comparable_with_next")
            if comp_raw is not None and not isinstance(comp_raw, bool):
                raise PlaceConfigError(f"{path}: {u_prefix}.comparable_with_next must be a boolean")
            break_reason = (
                _parse_bilingual_text(u_raw["break_reason"], path, f"{u_prefix}.break_reason")
                if "break_reason" in u_raw and u_raw["break_reason"] is not None
                else None
            )

            if has_election:
                el_slug = require_non_empty_str(u_raw, "election", path, f"{u_prefix}.election")
                if el_slug in seen_override_slugs:
                    raise PlaceConfigError(
                        f"{path}: place {slug!r} has duplicate override for election {el_slug!r}"
                    )
                seen_override_slugs.add(el_slug)
                raw_overrides.append(
                    (el_slug, tuple(numbers), matches, evidence, comp_raw, break_reason)
                )
                continue

            elections_tbl = u_raw.get("elections")
            if not isinstance(elections_tbl, Mapping):
                raise PlaceConfigError(f"{path}: {u_prefix}.elections must be a table")
            if "from" not in elections_tbl:
                raise field_error(path, f"{u_prefix}.elections.from", "is missing")
            from_date = _parse_date_field(elections_tbl["from"], path, f"{u_prefix}.elections.from")
            to_date = (
                _parse_date_field(elections_tbl["to"], path, f"{u_prefix}.elections.to")
                if "to" in elections_tbl and elections_tbl["to"] is not None
                else None
            )
            if to_date is not None and to_date < from_date:
                raise PlaceConfigError(
                    f"{path}: {u_prefix} has elections.to ({to_date}) before elections.from ({from_date})"
                )
            parsed_periods.append(
                (from_date, to_date, tuple(numbers), matches, evidence, comp_raw, break_reason)
            )

        parsed_periods.sort(key=lambda item: item[0])
        periods: list[PlacePeriod] = []
        last_idx = len(parsed_periods) - 1
        for idx, (from_d, to_d, nums, matches, evidence, comp_raw, break_reason) in enumerate(
            parsed_periods
        ):
            is_last = idx == last_idx
            unit_label = _format_unit_label(nums, matches)
            if not is_last:
                next_from, _, next_nums, next_matches, _, _, _ = parsed_periods[idx + 1]
                if to_d is None or to_d >= next_from:
                    next_label = _format_unit_label(next_nums, next_matches)
                    raise PlaceConfigError(
                        f"{path}: place {slug!r} units [{unit_label}] overlap next period "
                        f"units [{next_label}] starting {next_from.isoformat()}"
                    )
                comparable = bool(comp_raw) if comp_raw is not None else False
                if not comparable and break_reason is None:
                    next_label = _format_unit_label(next_nums, next_matches)
                    raise PlaceConfigError(
                        f"{path}: place {slug!r} units [{unit_label}] -> [{next_label}] "
                        "has an unexplained break: set comparable_with_next = true or provide break_reason"
                    )
            else:
                if comp_raw is False and break_reason is None:
                    raise PlaceConfigError(
                        f"{path}: place {slug!r} units [{unit_label}] sets comparable_with_next = false "
                        "without a break_reason"
                    )
                comparable = True if comp_raw is None else comp_raw

            periods.append(
                PlacePeriod(
                    from_date=from_d,
                    to_date=to_d,
                    numbers=nums,
                    evidence=evidence,
                    comparable_with_next=comparable,
                    break_reason=break_reason,
                    matches=matches,
                )
            )

        election_overrides: dict[str, PlacePeriod] = {}
        for el_slug, nums, matches, evidence, comp_raw, break_reason in raw_overrides:
            override_canons = frozenset(canonical_unit_number(n) for n in nums) | frozenset(
                m.canonical_number for m in matches
            )
            differs_from_periods = any(p.all_canonical_numbers != override_canons for p in periods)
            if comp_raw is False and break_reason is None:
                raise PlaceConfigError(
                    f"{path}: place {slug!r} override for {el_slug!r} sets "
                    "comparable_with_next = false without a break_reason"
                )
            if comp_raw is None:
                if break_reason is not None:
                    comparable = False
                elif differs_from_periods:
                    unit_label = _format_unit_label(nums, matches)
                    raise PlaceConfigError(
                        f"{path}: place {slug!r} override for {el_slug!r} (units [{unit_label}]) "
                        "has an unexplained break: set comparable_with_next = true or provide break_reason"
                    )
                else:
                    comparable = True
            else:
                comparable = comp_raw
            election_overrides[el_slug] = PlacePeriod(
                from_date=None,
                to_date=None,
                numbers=nums,
                evidence=evidence,
                comparable_with_next=comparable,
                break_reason=break_reason,
                election=el_slug,
                matches=matches,
            )

        places.append(
            PlaceDef(
                slug=slug,
                name=name,
                periods=tuple(periods),
                election_overrides=election_overrides,
            )
        )

    raw_unresolved = raw.get("unresolved", [])
    if not isinstance(raw_unresolved, list):
        raise PlaceConfigError(f"{path}: 'unresolved' must be a list of tables")
    unresolved: list[UnresolvedElection] = []
    seen_unresolved: set[str] = set()
    for u_idx, item in enumerate(raw_unresolved):
        prefix = f"unresolved[{u_idx}]"
        if not isinstance(item, Mapping):
            raise PlaceConfigError(f"{path}: {prefix} must be a table")
        election_slug = require_non_empty_str(item, "election", path, f"{prefix}.election")
        if election_slug in seen_unresolved:
            raise PlaceConfigError(f"{path}: duplicate unresolved entry for {election_slug!r}")
        seen_unresolved.add(election_slug)
        reason = _parse_bilingual_text(item.get("reason"), path, f"{prefix}.reason")
        unresolved.append(UnresolvedElection(election=election_slug, reason=reason))

    return PlacesConfig(places=tuple(places), unresolved=tuple(unresolved))


def load_places_config(path: Path) -> PlacesConfig:
    """Read and validate ``places.toml`` from ``path``."""
    return parse_places_config(read_toml(path), path)
