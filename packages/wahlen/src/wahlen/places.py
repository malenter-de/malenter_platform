"""Places configuration and unit-to-place assignment for ``wahlen``.

Parses ``instances/<name>/elections/places.toml`` as documented in
``spec/release/wahlen/README.md`` and maps every polling
district (``kind == "ballot_box"``) of an election to exactly one place,
leaving ``postal`` units pooled and ``[[unresolved]]`` elections unplaced.
Duplicate polling-district numbers in a file can only be assigned via explicit
``match = [{ number = ..., entitled = ... }]`` selectors that uniquely identify
each district by its register size.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from wahlen._places_parse import (
    PlaceConfigError,
    PlaceDef,
    PlacePeriod,
    PlacesConfig,
    UnitMatch,
    UnresolvedElection,
    canonical_unit_number,
    load_places_config,
    parse_places_config,
)
from wahlen.model import BilingualText, ElectionInput, UnitRow


class PlaceAssignmentError(ValueError):
    """Raised when polling districts cannot be assigned cleanly to places."""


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


def _unit_entitled(unit: UnitRow) -> int | None:
    vals = {uc.turnout.entitled for uc in unit.contests if uc.turnout.entitled is not None}
    return next(iter(vals)) if len(vals) == 1 else None


def resolve_election_places(
    election: ElectionInput,
    config: PlacesConfig,
) -> ElectionPlaceResolution:
    """Assign every ``ballot_box`` unit of ``election`` to a place.

    Raises:
        PlaceAssignmentError: Naming the offending unit if any polling district
            maps to two places, maps to no place in a non-unresolved election,
            shares a duplicate number without unambiguous ``match`` selectors,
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

    canon_counts = Counter(canonical_unit_number(u.number) for u in ballot_boxes)
    dup_canons = frozenset(c for c, cnt in canon_counts.items() if cnt > 1)

    if dup_canons:
        seen_sig: dict[tuple[str, int | None], UnitRow] = {}
        for unit in ballot_boxes:
            canon = canonical_unit_number(unit.number)
            if canon not in dup_canons:
                continue
            ent = _unit_entitled(unit)
            if ent is None:
                raise PlaceAssignmentError(
                    f"{election.slug}: duplicate polling district number {unit.number!r} "
                    f"({unit.source_ref}) has no unique entitled count for disambiguation"
                )
            prev = seen_sig.get((canon, ent))
            if prev is not None:
                raise PlaceAssignmentError(
                    f"{election.slug}: duplicate polling district number {unit.number!r} "
                    f"with identical entitled count {ent} ({prev.source_ref} and {unit.source_ref}) "
                    "cannot be assigned unambiguously"
                )
            seen_sig[(canon, ent)] = unit

        for place, _, period in active_by_place:
            ambig = sorted(dup_canons & period.canonical_numbers)
            if ambig:
                raise PlaceAssignmentError(
                    f"{election.slug}: duplicate polling district number {ambig[0]!r} "
                    f"cannot be assigned unambiguously by bare 'numbers' on place {place.slug!r}; "
                    "use 'match' with 'entitled'"
                )

    matched_units: dict[str, list[UnitRow]] = {p.slug: [] for p, _, _ in active_by_place}
    unit_to_place: dict[str, str] = {}
    matched_selectors: set[tuple[str, str, int]] = set()

    for unit in ballot_boxes:
        canon = canonical_unit_number(unit.number)
        ent = _unit_entitled(unit)
        owners: list[str] = []
        for place, _, period in active_by_place:
            hit_num = canon not in dup_canons and canon in period.canonical_numbers
            hit_match = [
                m for m in period.matches if m.canonical_number == canon and m.entitled == ent
            ]
            if hit_num or hit_match:
                owners.append(place.slug)
                for m in hit_match:
                    matched_selectors.add((place.slug, m.canonical_number, m.entitled))
        if len(owners) > 1:
            raise PlaceAssignmentError(
                f"{election.slug}: unit {unit.number!r} ({unit.source_ref}) belongs to "
                f"multiple places: {', '.join(owners)}"
            )
        if not owners:
            if canon in dup_canons:
                raise PlaceAssignmentError(
                    f"{election.slug}: duplicate polling district number {unit.number!r} "
                    f"(entitled={ent}, {unit.source_ref}) cannot be assigned unambiguously"
                )
            raise PlaceAssignmentError(
                f"{election.slug}: unit {unit.number!r} ({unit.source_ref}) belongs to no place "
                "and the election is not listed as unresolved"
            )
        owner = owners[0]
        matched_units[owner].append(unit)
        unit_to_place[unit.source_ref] = owner

    present_canons = frozenset(canon_counts)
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
        missing_matches = [
            f"{m.number!r} (entitled={m.entitled})"
            for m in period.matches
            if (place.slug, m.canonical_number, m.entitled) not in matched_selectors
        ]
        if missing_matches:
            raise PlaceAssignmentError(
                f"{election.slug}: place {place.slug!r} declares polling district match(es) "
                f"{', '.join(missing_matches)} which are absent from the election file"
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


__all__ = [
    "ElectionPlaceResolution",
    "PlaceAssignmentError",
    "PlaceConfigError",
    "PlaceDef",
    "PlacePeriod",
    "PlacesConfig",
    "ResolvedPlace",
    "UnitMatch",
    "UnresolvedElection",
    "canonical_unit_number",
    "load_places_config",
    "parse_places_config",
    "place_break_between",
    "resolve_election_places",
    "validate_no_unexplained_election_gaps",
]
