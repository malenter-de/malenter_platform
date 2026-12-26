"""Places configuration and unit-to-place assignment for ``wahlen``.

Parses ``instances/<name>/elections/places.toml`` as specified in
``spec/draft/wahlen/README.md`` ("Units and places") and maps every polling
district (``kind == "ballot_box"``) of an election to exactly one place,
leaving ``postal`` units pooled and ``[[unresolved]]`` elections unplaced.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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
from wahlen.model import BilingualText, ElectionInput, UnitRow


class PlaceConfigError(InstanceConfigError):
    """Raised when ``places.toml`` has invalid periods or an unexplained break."""


class PlaceAssignmentError(ValueError):
    """Raised when polling districts cannot be assigned cleanly to places."""


def canonical_unit_number(number: str) -> str:
    """Normalise a district number for matching (strip leading zeros on purely numeric codes)."""
    cleaned = number.strip()
    if cleaned.isdigit():
        return str(int(cleaned))
    return cleaned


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

    @property
    def canonical_numbers(self) -> frozenset[str]:
        """Normalised unit numbers for matching across varying zero-padding."""
        return frozenset(canonical_unit_number(n) for n in self.numbers)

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


@dataclass(frozen=True)
class ResolvedPlace:
    """One place's matched polling-district units in one election."""

    place: PlaceDef
    period_index: int
    period: PlacePeriod
    units: tuple[UnitRow, ...]

    @property
    def unit_numbers(self) -> tuple[str, ...]:
        """Printed district numbers of the matched units, preserving file order."""
        return tuple(unit.number for unit in self.units)


@dataclass(frozen=True)
class ElectionPlaceResolution:
    """Unit-to-place assignment outcome for one election."""

    election_slug: str
    unresolved_reason: BilingualText | None
    places: tuple[ResolvedPlace, ...]
    pooled_postal_units: tuple[UnitRow, ...]
    unit_to_place: Mapping[str, str]


def _parse_date_field(value: Any, path: Path, field: str) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise PlaceConfigError(
                f"{path}: field {field!r} must be an ISO date YYYY-MM-DD, got {value!r}"
            ) from exc
    raise PlaceConfigError(f"{path}: field {field!r} must be a date, got {type(value).__name__}")


def _parse_bilingual_text(raw: Any, path: Path, field: str) -> BilingualText:
    if not isinstance(raw, Mapping):
        raise PlaceConfigError(f"{path}: field {field!r} must be a table with 'de' and 'en'")
    de = require_non_empty_str(raw, "de", path, f"{field}.de")
    en = require_non_empty_str(raw, "en", path, f"{field}.en")
    return BilingualText(de=de, en=en)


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
                date, date | None, tuple[str, ...], BilingualText, bool | None, BilingualText | None
            ]
        ] = []
        raw_overrides: list[
            tuple[str, tuple[str, ...], BilingualText, bool | None, BilingualText | None]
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
            if not isinstance(numbers_raw, list) or not numbers_raw:
                raise PlaceConfigError(
                    f"{path}: {u_prefix}.numbers must be a non-empty list of unit numbers"
                )
            numbers: list[str] = []
            for n_idx, num in enumerate(numbers_raw):
                if not isinstance(num, str) or not num.strip():
                    raise PlaceConfigError(
                        f"{path}: {u_prefix}.numbers[{n_idx}] must be a non-empty string"
                    )
                numbers.append(num.strip())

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
                raw_overrides.append((el_slug, tuple(numbers), evidence, comp_raw, break_reason))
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
                (from_date, to_date, tuple(numbers), evidence, comp_raw, break_reason)
            )

        parsed_periods.sort(key=lambda item: item[0])
        periods: list[PlacePeriod] = []
        last_idx = len(parsed_periods) - 1
        for idx, (from_d, to_d, nums, evidence, comp_raw, break_reason) in enumerate(
            parsed_periods
        ):
            is_last = idx == last_idx
            unit_label = ", ".join(nums)
            if not is_last:
                next_from, _, next_nums, _, _, _ = parsed_periods[idx + 1]
                if to_d is None or to_d >= next_from:
                    raise PlaceConfigError(
                        f"{path}: place {slug!r} units [{unit_label}] overlap next period "
                        f"units [{', '.join(next_nums)}] starting {next_from.isoformat()}"
                    )
                comparable = bool(comp_raw) if comp_raw is not None else False
                if not comparable and break_reason is None:
                    raise PlaceConfigError(
                        f"{path}: place {slug!r} units [{unit_label}] -> [{', '.join(next_nums)}] "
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
                )
            )

        election_overrides: dict[str, PlacePeriod] = {}
        for el_slug, nums, evidence, comp_raw, break_reason in raw_overrides:
            override_canons = frozenset(canonical_unit_number(n) for n in nums)
            differs_from_periods = any(p.canonical_numbers != override_canons for p in periods)
            if comp_raw is False and break_reason is None:
                raise PlaceConfigError(
                    f"{path}: place {slug!r} override for {el_slug!r} sets "
                    "comparable_with_next = false without a break_reason"
                )
            if comp_raw is None:
                if break_reason is not None:
                    comparable = False
                elif differs_from_periods:
                    raise PlaceConfigError(
                        f"{path}: place {slug!r} override for {el_slug!r} (units [{', '.join(nums)}]) "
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


def resolve_election_places(
    election: ElectionInput,
    config: PlacesConfig,
) -> ElectionPlaceResolution:
    """Assign every ``ballot_box`` unit of ``election`` to a place.

    Raises:
        PlaceAssignmentError: Naming the offending unit if any polling district
            maps to two places, maps to no place in a non-unresolved election,
            or falls into an unexplained gap between periods.
    """
    pooled_postal = tuple(u for u in election.units if u.kind == "postal")
    ballot_boxes = tuple(u for u in election.units if u.kind == "ballot_box")

    unresolved_reason = config.unresolved_map().get(election.slug)
    if unresolved_reason is not None:
        return ElectionPlaceResolution(
            election_slug=election.slug,
            unresolved_reason=unresolved_reason,
            places=(),
            pooled_postal_units=pooled_postal,
            unit_to_place={},
        )

    if not ballot_boxes:
        return ElectionPlaceResolution(
            election_slug=election.slug,
            unresolved_reason=None,
            places=(),
            pooled_postal_units=pooled_postal,
            unit_to_place={},
        )

    active_by_place: list[tuple[PlaceDef, int, PlacePeriod]] = []
    for place in config.places:
        found = place.period_for(election.election_date, election_slug=election.slug)
        if found is not None:
            active_by_place.append((place, found[0], found[1]))

    seen_bb_numbers: dict[str, UnitRow] = {}
    for unit in ballot_boxes:
        canon = canonical_unit_number(unit.number)
        prev_unit = seen_bb_numbers.get(canon)
        if prev_unit is not None:
            raise PlaceAssignmentError(
                f"{election.slug}: duplicate polling district number {unit.number!r} "
                f"({prev_unit.source_ref} and {unit.source_ref}) cannot be assigned unambiguously"
            )
        seen_bb_numbers[canon] = unit

    matched_units: dict[str, list[UnitRow]] = {p.slug: [] for p, _, _ in active_by_place}
    unit_to_place: dict[str, str] = {}

    for unit in ballot_boxes:
        canon = canonical_unit_number(unit.number)
        owners = [
            place.slug for place, _, period in active_by_place if canon in period.canonical_numbers
        ]
        if len(owners) > 1:
            raise PlaceAssignmentError(
                f"{election.slug}: unit {unit.number!r} ({unit.source_ref}) belongs to "
                f"multiple places: {', '.join(owners)}"
            )
        if not owners:
            raise PlaceAssignmentError(
                f"{election.slug}: unit {unit.number!r} ({unit.source_ref}) belongs to no place "
                "and the election is not listed as unresolved"
            )
        owner = owners[0]
        matched_units[owner].append(unit)
        unit_to_place[unit.source_ref] = owner

    present_canons = {canonical_unit_number(u.number) for u in ballot_boxes}
    for place, _, period in active_by_place:
        missing = [
            num for num in period.numbers if canonical_unit_number(num) not in present_canons
        ]
        if missing:
            missing_str = ", ".join(repr(n) for n in missing)
            raise PlaceAssignmentError(
                f"{election.slug}: place {place.slug!r} declares polling district(s) "
                f"{missing_str} which are absent from the election file"
            )

    resolved_places: list[ResolvedPlace] = []
    for place, period_idx, period in active_by_place:
        units_for_place = tuple(matched_units[place.slug])
        if not units_for_place:
            continue
        resolved_places.append(
            ResolvedPlace(
                place=place,
                period_index=period_idx,
                period=period,
                units=units_for_place,
            )
        )

    return ElectionPlaceResolution(
        election_slug=election.slug,
        unresolved_reason=None,
        places=tuple(resolved_places),
        pooled_postal_units=pooled_postal,
        unit_to_place=unit_to_place,
    )


def _period_slot(
    place: PlaceDef,
    period_idx: int,
    period: PlacePeriod | None,
    election_date: date | None,
) -> int:
    if period is not None and period.election is not None and election_date is not None:
        for idx, p in enumerate(place.periods):
            if p.covers(election_date):
                return 2 * idx
        if not place.periods:
            return 0
        slot = -1
        for idx, p in enumerate(place.periods):
            if (p.to_date is not None and p.to_date < election_date) or (
                p.from_date is not None and p.from_date <= election_date
            ):
                slot = 2 * idx + 1
        return slot
    return 2 * period_idx


def place_break_between(
    place: PlaceDef,
    prev_period_idx: int,
    curr_period_idx: int,
    *,
    prev_period: PlacePeriod | None = None,
    curr_period: PlacePeriod | None = None,
    prev_date: date | None = None,
    curr_date: date | None = None,
) -> BilingualText | None:
    """Return the first ``break_reason`` across ``prev`` -> ``curr``, or ``None``."""
    default_reason = BilingualText(
        de="Gebiets- oder Wahlbezirkszuschnitt zwischen den Wahlen geändert.",
        en="District composition changed between elections.",
    )
    if (
        prev_period is not None
        and prev_period.election is not None
        and not prev_period.comparable_with_next
    ):
        return prev_period.break_reason or default_reason
    if (
        curr_period is not None
        and curr_period.election is not None
        and not curr_period.comparable_with_next
    ):
        return curr_period.break_reason or default_reason
    prev_slot = _period_slot(place, prev_period_idx, prev_period, prev_date)
    curr_slot = _period_slot(place, curr_period_idx, curr_period, curr_date)
    if curr_slot <= prev_slot:
        return None
    for idx, period in enumerate(place.periods):
        if prev_slot <= 2 * idx < curr_slot and not period.comparable_with_next:
            return period.break_reason or default_reason
    return None


def validate_no_unexplained_election_gaps(
    elections: Sequence[ElectionInput],
    config: PlacesConfig,
) -> None:
    """Verify no resolved election sits in an unexplained gap between two periods of a place."""
    unresolved = config.unresolved_map()
    for election in elections:
        if election.slug in unresolved:
            continue
        if not any(u.kind == "ballot_box" for u in election.units):
            continue
        for place in config.places:
            if place.period_for(election.election_date, election_slug=election.slug) is not None:
                continue
            for idx in range(len(place.periods) - 1):
                prev_p = place.periods[idx]
                next_p = place.periods[idx + 1]
                if (
                    prev_p.to_date is not None
                    and next_p.from_date is not None
                    and prev_p.to_date < election.election_date < next_p.from_date
                    and prev_p.break_reason is None
                ):
                    nums = ", ".join(prev_p.numbers)
                    raise PlaceAssignmentError(
                        f"{election.slug}: place {place.slug!r} (units [{nums}]) has an "
                        f"unexplained gap covering {election.election_date.isoformat()}"
                    )
