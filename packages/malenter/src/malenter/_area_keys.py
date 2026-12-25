"""Pure key builders, constants and input validators for ``malenter.areas``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Final

from malenter.instance import ARS_PATTERN

AREA_LEVEL_HIERARCHIES: Final[dict[str, str]] = {
    "country": "administrative",
    "state": "administrative",
    "district": "administrative",
    "amt": "administrative",
    "municipality": "administrative",
    "locality": "administrative",
    "federal_constituency": "electoral",
    "state_constituency": "electoral",
    "district_constituency": "electoral",
    "municipal_ward": "electoral",
    "polling_district": "electoral",
    "postal_district": "electoral",
}

AREA_KEY_SCHEMES: Final[frozenset[str]] = frozenset({"ars", "constituency", "unit", "local"})
RELATION_HIERARCHIES: Final[frozenset[str]] = frozenset(
    {"administrative", "federal", "state", "district", "municipal"}
)
ELECTORAL_NO_ARS_LEVELS: Final[frozenset[str]] = frozenset(
    level for level, hier in AREA_LEVEL_HIERARCHIES.items() if hier == "electoral"
)
CONSTITUENCY_LEVELS: Final[frozenset[str]] = frozenset(
    {"federal_constituency", "state_constituency", "district_constituency", "municipal_ward"}
)
UNIT_KIND_TO_LEVEL: Final[dict[str, str]] = {
    "polling": "polling_district",
    "postal": "postal_district",
}
ADMIN_LEVEL_RANK: Final[dict[str, int]] = {
    "country": 0,
    "state": 1,
    "district": 2,
    "amt": 3,
    "municipality": 4,
    "locality": 5,
}
ELECTION_HIERARCHY_PARENT_LEVEL: Final[dict[str, str]] = {
    "federal": "federal_constituency",
    "state": "state_constituency",
    "district": "district_constituency",
    "municipal": "municipal_ward",
}
ELECTION_HIERARCHY_CHILD_LEVELS: Final[frozenset[str]] = frozenset(
    {"municipality", "polling_district", "postal_district"}
)


class AreaError(ValueError):
    """Raised when an area key, attribute, or hierarchy relation is invalid."""


@dataclass(frozen=True)
class AreaRecord:
    """One row from ``core.area``."""

    id: int
    level: str
    key_scheme: str
    key: str
    ars: str | None
    name: str
    valid_from: date | None
    valid_to: date | None


def _validate_key_part(part_name: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        msg = f"Composed key part {part_name!r} must not be empty."
        raise AreaError(msg)
    if value != value.strip():
        msg = f"Composed key part {part_name!r} must not have leading or trailing whitespace."
        raise AreaError(msg)
    if ":" in value:
        msg = f"Composed key part {part_name!r} must not contain ':': got {value!r}."
        raise AreaError(msg)
    return value


def _validate_ars_part(part_name: str, value: str) -> str:
    clean = _validate_key_part(part_name, value)
    if not clean.isascii() or not ARS_PATTERN.fullmatch(clean):
        msg = f"Composed key part {part_name!r} must be a 12-digit ARS, got {clean!r}."
        raise AreaError(msg)
    return clean


def build_constituency_key(ars: str, election: str, number: str) -> str:
    """Build a ``constituency`` key ``<ars>:<election>:<number>``."""
    return ":".join(
        (
            _validate_ars_part("ars", ars),
            _validate_key_part("election", election),
            _validate_key_part("number", number),
        )
    )


def build_unit_key(
    ars: str,
    election: str,
    kind: str,
    number: str,
    *,
    occurrence: int | None = None,
) -> str:
    """Build a ``unit`` key ``<ars>:<election>:<polling|postal>:<number>[:<occurrence>]``."""
    clean_ars = _validate_ars_part("ars", ars)
    clean_election = _validate_key_part("election", election)
    clean_kind = _validate_key_part("kind", kind)
    if clean_kind not in UNIT_KIND_TO_LEVEL:
        allowed = ", ".join(sorted(UNIT_KIND_TO_LEVEL))
        msg = f"Unit key kind must be one of ({allowed}), got {clean_kind!r}."
        raise AreaError(msg)
    parts = [clean_ars, clean_election, clean_kind, _validate_key_part("number", number)]
    if occurrence is not None:
        if isinstance(occurrence, bool) or not isinstance(occurrence, int) or occurrence < 2:
            msg = (
                "Unit key occurrence suffix must be an integer >= 2 "
                f"(omit it for the first occurrence), got {occurrence!r}."
            )
            raise AreaError(msg)
        parts.append(str(occurrence))
    return ":".join(parts)


def build_local_key(ars: str, slug: str) -> str:
    """Build a ``local`` key ``<ars>:<slug>``."""
    return ":".join((_validate_ars_part("ars", ars), _validate_key_part("slug", slug)))


def key_election(key_scheme: str, key: str) -> str | None:
    """Return the election slug carried by a ``constituency`` or ``unit`` key, else ``None``."""
    if key_scheme in ("constituency", "unit"):
        parts = key.split(":")
        return parts[1] if len(parts) >= 3 else None
    return None


def validate_composed_key_and_level(level: str, key_scheme: str, key: str) -> None:
    """Validate structure and level compatibility for non-ARS composed keys."""
    parts = key.split(":")
    if key_scheme == "unit":
        if len(parts) not in (4, 5):
            msg = (
                "Unit key must have form '<ars>:<election>:<polling|postal>:<number>' "
                f"(with optional ':<occurrence>' >= 2), got {key!r}."
            )
            raise AreaError(msg)
        occ: int | None = None
        if len(parts) == 5:
            raw_occ = parts[4]
            if not raw_occ.isascii() or not raw_occ.isdigit() or raw_occ.startswith("0"):
                msg = (
                    f"Unit key occurrence suffix must be a canonical integer >= 2, got {raw_occ!r}."
                )
                raise AreaError(msg)
            occ = int(raw_occ)
        build_unit_key(parts[0], parts[1], parts[2], parts[3], occurrence=occ)
        expected_level = UNIT_KIND_TO_LEVEL[parts[2]]
        if level != expected_level:
            msg = (
                f"Unit key {key!r} carries kind {parts[2]!r} and requires level "
                f"{expected_level!r}, not {level!r}."
            )
            raise AreaError(msg)
        return

    if key_scheme == "constituency":
        if len(parts) != 3:
            msg = f"Constituency key must have form '<ars>:<election>:<number>', got {key!r}."
            raise AreaError(msg)
        build_constituency_key(parts[0], parts[1], parts[2])
        if level not in CONSTITUENCY_LEVELS:
            allowed = ", ".join(sorted(CONSTITUENCY_LEVELS))
            msg = (
                f"Constituency key {key!r} requires a constituency or ward level "
                f"({allowed}), not {level!r}."
            )
            raise AreaError(msg)
        return

    if key_scheme == "local":
        if len(parts) != 2:
            msg = f"Local key must have form '<ars>:<slug>', got {key!r}."
            raise AreaError(msg)
        build_local_key(parts[0], parts[1])
        if level in ELECTORAL_NO_ARS_LEVELS:
            msg = f"Electoral level {level!r} cannot use key_scheme 'local' ({key!r})."
            raise AreaError(msg)


def validate_date_range(valid_from: date | None, valid_to: date | None, context: str) -> None:
    """Reject a validity range whose start lies after its end."""
    if valid_from is not None and valid_to is not None and valid_from > valid_to:
        msg = f"{context}: valid_from ({valid_from}) must not be after valid_to ({valid_to})."
        raise AreaError(msg)


def format_period(valid_from: date | None, valid_to: date | None) -> str:
    """Format a nullable ``[valid_from, valid_to]`` period for diagnostics."""
    start = valid_from.isoformat() if valid_from is not None else "open"
    end = valid_to.isoformat() if valid_to is not None else "open"
    return f"{start}..{end}"


def validate_area_inputs(
    *,
    level: str,
    key_scheme: str,
    key: str,
    name: str,
    ars: str | None,
    valid_from: date | None,
    valid_to: date | None,
) -> str | None:
    """Validate ``store_area`` inputs and return the resolved ``ars`` column value."""
    if level not in AREA_LEVEL_HIERARCHIES:
        allowed = ", ".join(sorted(AREA_LEVEL_HIERARCHIES))
        msg = f"Unknown area level {level!r}; expected one of ({allowed})."
        raise AreaError(msg)
    if key_scheme not in AREA_KEY_SCHEMES:
        allowed = ", ".join(sorted(AREA_KEY_SCHEMES))
        msg = f"Unknown key_scheme {key_scheme!r}; expected one of ({allowed})."
        raise AreaError(msg)
    if not isinstance(key, str) or not key.strip():
        msg = "Area key must not be empty."
        raise AreaError(msg)
    if not isinstance(name, str) or not name.strip():
        msg = "Area name must not be empty."
        raise AreaError(msg)
    validate_date_range(valid_from, valid_to, f"Area ({key_scheme!r}, {key!r})")

    resolved_ars: str | None
    if key_scheme == "ars":
        resolved_ars = key if ars is None else ars
        if not resolved_ars.isascii() or not ARS_PATTERN.fullmatch(resolved_ars):
            msg = f"An 'ars' key must be 12 ASCII digits, got {resolved_ars!r}."
            raise AreaError(msg)
        if resolved_ars != key:
            msg = f"For key_scheme 'ars', ars ({resolved_ars!r}) must equal key ({key!r})."
            raise AreaError(msg)
    else:
        if ars is not None:
            msg = f"Area with key_scheme {key_scheme!r} must not carry an ars ({ars!r})."
            raise AreaError(msg)
        resolved_ars = None

    if level == "municipality" and resolved_ars is None:
        msg = f"A municipality area ({key!r}) must carry a 12-digit ars."
        raise AreaError(msg)
    if level in ELECTORAL_NO_ARS_LEVELS and resolved_ars is not None:
        msg = f"An area of level {level!r} ({key!r}) must not carry an ars."
        raise AreaError(msg)
    if key_scheme != "ars":
        validate_composed_key_and_level(level, key_scheme, key)
    return resolved_ars
