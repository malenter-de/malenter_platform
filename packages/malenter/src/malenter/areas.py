"""Area key builders, lookup, storage and hierarchy relation guards for ``core.area*``.

Provides composed keys for electoral constituencies and voting units, lookup by
``(key_scheme, key)`` with optional point-in-time filtering, transactional
storage of an area with its parent, and hierarchy/overlap/cycle validation for
``core.area_relation``. Knows no municipality.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Final

import psycopg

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

AREA_KEY_SCHEMES: Final[frozenset[str]] = frozenset({"ars", "ags", "constituency", "unit", "local"})

RELATION_HIERARCHIES: Final[frozenset[str]] = frozenset(
    {"administrative", "federal", "european", "state", "district", "municipal"}
)

ELECTORAL_NO_ARS_LEVELS: Final[frozenset[str]] = frozenset(
    {
        "federal_constituency",
        "state_constituency",
        "district_constituency",
        "municipal_ward",
        "polling_district",
        "postal_district",
    }
)

UNIT_LEVELS: Final[frozenset[str]] = frozenset({"polling_district", "postal_district"})

_DISTRICT_AND_BELOW_ELECTORAL_PAIRS: Final[frozenset[tuple[str, str]]] = frozenset(
    {
        ("district", "amt"),
        ("district", "municipality"),
        ("district", "polling_district"),
        ("district", "postal_district"),
        ("amt", "municipality"),
        ("amt", "polling_district"),
        ("amt", "postal_district"),
        ("municipality", "polling_district"),
        ("municipality", "postal_district"),
    }
)


def _constituency_children(
    constituency_level: str, *, include_district: bool
) -> set[tuple[str, str]]:
    children = {"amt", "municipality", "polling_district", "postal_district"}
    if include_district:
        children.add("district")
    return {(constituency_level, child) for child in children}


ALLOWED_RELATION_PAIRS: Final[dict[str, frozenset[tuple[str, str]]]] = {
    "administrative": frozenset(
        {
            ("country", "state"),
            ("state", "district"),
            ("state", "municipality"),
            ("district", "amt"),
            ("district", "municipality"),
            ("district", "postal_district"),
            ("amt", "municipality"),
            ("amt", "polling_district"),
            ("amt", "postal_district"),
            ("municipality", "locality"),
            ("municipality", "polling_district"),
            ("municipality", "postal_district"),
            ("locality", "locality"),
            ("locality", "polling_district"),
            ("locality", "postal_district"),
        }
    ),
    "federal": frozenset(
        {
            ("country", "state"),
            ("country", "federal_constituency"),
            ("state", "federal_constituency"),
            *_constituency_children("federal_constituency", include_district=True),
            *_DISTRICT_AND_BELOW_ELECTORAL_PAIRS,
        }
    ),
    "european": frozenset(
        {
            ("country", "state"),
            ("state", "district"),
            ("state", "municipality"),
            *_DISTRICT_AND_BELOW_ELECTORAL_PAIRS,
        }
    ),
    "state": frozenset(
        {
            ("state", "state_constituency"),
            *_constituency_children("state_constituency", include_district=True),
            *_DISTRICT_AND_BELOW_ELECTORAL_PAIRS,
        }
    ),
    "district": frozenset(
        {
            ("district", "district_constituency"),
            ("district", "amt"),
            ("district", "municipality"),
            ("district", "postal_district"),
            *_constituency_children("district_constituency", include_district=False),
            ("amt", "municipality"),
            ("amt", "polling_district"),
            ("amt", "postal_district"),
            ("municipality", "polling_district"),
            ("municipality", "postal_district"),
        }
    ),
    "municipal": frozenset(
        {
            ("amt", "municipality"),
            ("amt", "postal_district"),
            ("municipality", "municipal_ward"),
            ("municipality", "polling_district"),
            ("municipality", "postal_district"),
            ("municipal_ward", "polling_district"),
            ("municipal_ward", "postal_district"),
        }
    ),
}


class _InheritValidity:
    """Sentinel indicating a relation inherits the child area's validity dates."""


_INHERIT_VALIDITY: Final[_InheritValidity] = _InheritValidity()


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
    """Ensure a composed-key part is non-empty, trimmed, and free of ``:``."""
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


def build_constituency_key(election: str, scope: str, number: str) -> str:
    """Build a ``constituency`` key ``<election>:<scope>:<number>``.

    Refuses any empty, untrimmed, or ``:``-containing part with :class:`AreaError`.
    """
    return ":".join(
        (
            _validate_key_part("election", election),
            _validate_key_part("scope", scope),
            _validate_key_part("number", number),
        )
    )


def build_unit_key(
    election: str,
    scope: str,
    kind: str,
    number: str,
    *,
    disambiguator: str | None = None,
) -> str:
    """Build a ``unit`` key ``<election>:<scope>:<kind>:<number>[:<disambiguator>]``.

    ``kind`` must be ``"polling_district"`` or ``"postal_district"``. Refuses any
    empty, untrimmed, or ``:``-containing part with :class:`AreaError`.
    """
    clean_election = _validate_key_part("election", election)
    clean_scope = _validate_key_part("scope", scope)
    clean_kind = _validate_key_part("kind", kind)
    if clean_kind not in UNIT_LEVELS:
        allowed = ", ".join(sorted(UNIT_LEVELS))
        msg = f"Unit key kind must be one of ({allowed}), got {clean_kind!r}."
        raise AreaError(msg)
    clean_number = _validate_key_part("number", number)
    parts = [clean_election, clean_scope, clean_kind, clean_number]
    if disambiguator is not None:
        parts.append(_validate_key_part("disambiguator", disambiguator))
    return ":".join(parts)


def _validate_date_range(valid_from: date | None, valid_to: date | None, context: str) -> None:
    if valid_from is not None and valid_to is not None and valid_from > valid_to:
        msg = f"{context}: valid_from ({valid_from}) must not be after valid_to ({valid_to})."
        raise AreaError(msg)


def _format_period(valid_from: date | None, valid_to: date | None) -> str:
    start = valid_from.isoformat() if valid_from is not None else "open"
    end = valid_to.isoformat() if valid_to is not None else "open"
    return f"{start}..{end}"


def find_area(
    cur: psycopg.Cursor[Any],
    *,
    key_scheme: str,
    key: str,
    on_date: date | None = None,
) -> AreaRecord | None:
    """Find an area by ``(key_scheme, key)``, optionally valid on ``on_date``.

    When ``on_date`` is omitted, prefers a currently valid row (``valid_to IS
    NULL``), then the latest ``valid_from``, then the lowest ``id``. When
    ``on_date`` is given, returns a row whose inclusive ``[valid_from,
    valid_to]`` period contains ``on_date`` (treating ``NULL`` as unbounded).
    """
    if key_scheme not in AREA_KEY_SCHEMES:
        allowed = ", ".join(sorted(AREA_KEY_SCHEMES))
        msg = f"Unknown key_scheme {key_scheme!r}; expected one of ({allowed})."
        raise AreaError(msg)
    if not isinstance(key, str) or not key.strip():
        msg = "Area lookup key must not be empty."
        raise AreaError(msg)

    if on_date is None:
        row = cur.execute(
            """
            SELECT id, level, key_scheme, key, ars, name, valid_from, valid_to
            FROM core.area
            WHERE key_scheme = %s AND key = %s
            ORDER BY valid_to IS NULL DESC, valid_from DESC NULLS LAST, id ASC
            LIMIT 1
            """,
            (key_scheme, key),
        ).fetchone()
    else:
        row = cur.execute(
            """
            SELECT id, level, key_scheme, key, ars, name, valid_from, valid_to
            FROM core.area
            WHERE key_scheme = %s
              AND key = %s
              AND (valid_from IS NULL OR valid_from <= %s)
              AND (valid_to IS NULL OR valid_to >= %s)
            ORDER BY valid_from DESC NULLS LAST, valid_to IS NULL DESC, id ASC
            LIMIT 1
            """,
            (key_scheme, key, on_date, on_date),
        ).fetchone()

    if row is None:
        return None
    return AreaRecord(
        id=int(row[0]),
        level=str(row[1]),
        key_scheme=str(row[2]),
        key=str(row[3]),
        ars=str(row[4]) if row[4] is not None else None,
        name=str(row[5]),
        valid_from=row[6],
        valid_to=row[7],
    )


def store_area(
    cur: psycopg.Cursor[Any],
    *,
    level: str,
    key_scheme: str,
    key: str,
    name: str,
    ars: str | None = None,
    valid_from: date | None = None,
    valid_to: date | None = None,
) -> int:
    """Insert an area into ``core.area`` or reuse an identical existing row.

    Calling this twice with the same ``(key_scheme, key, valid_from)`` and the
    same ``level``, ``name`` and ``valid_to`` returns the existing row's ``id``
    without inserting a second row. A known key with another ``level``, ``name``
    or ``valid_to`` raises :class:`AreaError` naming both values.
    """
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
    _validate_date_range(valid_from, valid_to, f"Area ({key_scheme!r}, {key!r})")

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

    existing = cur.execute(
        """
        SELECT id, level, name, valid_to
        FROM core.area
        WHERE key_scheme = %s
          AND key = %s
          AND valid_from IS NOT DISTINCT FROM %s
        """,
        (key_scheme, key, valid_from),
    ).fetchone()
    if existing is not None:
        existing_id = int(existing[0])
        existing_level = str(existing[1])
        existing_name = str(existing[2])
        existing_valid_to = existing[3]
        mismatches: list[str] = []
        if existing_level != level:
            mismatches.append(f"level {existing_level!r} (requested {level!r})")
        if existing_name != name:
            mismatches.append(f"name {existing_name!r} (requested {name!r})")
        if existing_valid_to != valid_to:
            mismatches.append(f"valid_to {existing_valid_to!r} (requested {valid_to!r})")
        if mismatches:
            detail = " and ".join(mismatches)
            msg = (
                f"Area ({key_scheme!r}, {key!r}, valid_from={valid_from}) already exists "
                f"with {detail}."
            )
            raise AreaError(msg)
        return existing_id

    created = cur.execute(
        """
        INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from, valid_to)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (level, key_scheme, key, resolved_ars, name, valid_from, valid_to),
    ).fetchone()
    if created is None:
        msg = "INSERT INTO core.area did not return an id."
        raise RuntimeError(msg)
    return int(created[0])


def store_area_relation(
    cur: psycopg.Cursor[Any],
    *,
    parent_id: int,
    child_id: int,
    hierarchy: str,
    valid_from: date | None = None,
    valid_to: date | None = None,
) -> None:
    """Validate and store a parent-child relation in ``core.area_relation``.

    Refuses disallowed level pairs, self-parenting, overlapping second parents
    in the same hierarchy on a common day, and cycles with :class:`AreaError`.
    Repeating the exact same relation is a no-op.
    """
    if hierarchy not in RELATION_HIERARCHIES:
        allowed = ", ".join(sorted(RELATION_HIERARCHIES))
        msg = f"Unknown relation hierarchy {hierarchy!r}; expected one of ({allowed})."
        raise AreaError(msg)
    _validate_date_range(
        valid_from, valid_to, f"Relation ({parent_id} -> {child_id}, {hierarchy!r})"
    )
    if parent_id == child_id:
        msg = f"Area {parent_id} cannot be its own parent in hierarchy {hierarchy!r}."
        raise AreaError(msg)

    rows = cur.execute(
        "SELECT id, level, key_scheme, key, name FROM core.area WHERE id IN (%s, %s)",
        (parent_id, child_id),
    ).fetchall()
    by_id = {int(r[0]): (str(r[1]), str(r[2]), str(r[3]), str(r[4])) for r in rows}
    if parent_id not in by_id:
        msg = f"Parent area id={parent_id} does not exist in core.area."
        raise AreaError(msg)
    if child_id not in by_id:
        msg = f"Child area id={child_id} does not exist in core.area."
        raise AreaError(msg)

    parent_level, _, parent_key, _ = by_id[parent_id]
    child_level, _, child_key, _ = by_id[child_id]
    if (parent_level, child_level) not in ALLOWED_RELATION_PAIRS[hierarchy]:
        msg = (
            f"Hierarchy {hierarchy!r} does not allow a {parent_level!r} area ({parent_key!r}) "
            f"as parent of a {child_level!r} area ({child_key!r})."
        )
        raise AreaError(msg)

    existing = cur.execute(
        """
        SELECT valid_from, valid_to
        FROM core.area_relation
        WHERE parent_id = %s AND child_id = %s AND hierarchy = %s
        """,
        (parent_id, child_id, hierarchy),
    ).fetchone()
    if existing is not None:
        if (existing[0], existing[1]) == (valid_from, valid_to):
            return
        msg = (
            f"Relation from {parent_key!r} to {child_key!r} in hierarchy {hierarchy!r} "
            f"already exists for {_format_period(existing[0], existing[1])} "
            f"(requested {_format_period(valid_from, valid_to)})."
        )
        raise AreaError(msg)

    overlapping = cur.execute(
        """
        SELECT r.parent_id, a.level, a.key, r.valid_from, r.valid_to
        FROM core.area_relation r
        JOIN core.area a ON a.id = r.parent_id
        WHERE r.child_id = %s
          AND r.hierarchy = %s
          AND r.parent_id <> %s
          AND (%s::date IS NULL OR r.valid_to IS NULL OR %s::date <= r.valid_to)
          AND (r.valid_from IS NULL OR %s::date IS NULL OR r.valid_from <= %s::date)
        ORDER BY r.parent_id ASC
        LIMIT 1
        """,
        (child_id, hierarchy, parent_id, valid_from, valid_from, valid_to, valid_to),
    ).fetchone()
    if overlapping is not None:
        other_parent_id, other_level, other_key, other_from, other_to = overlapping
        msg = (
            f"Area {child_key!r} (id={child_id}) already has {other_level!r} parent "
            f"{other_key!r} (id={other_parent_id}) in hierarchy {hierarchy!r} for "
            f"{_format_period(other_from, other_to)}, overlapping "
            f"{_format_period(valid_from, valid_to)} with requested parent "
            f"{parent_key!r} (id={parent_id})."
        )
        raise AreaError(msg)

    cycle_row = cur.execute(
        """
        WITH RECURSIVE ancestors(area_id, path) AS (
            SELECT %s::integer, ARRAY[%s::integer]
            UNION ALL
            SELECT r.parent_id, a.path || r.parent_id
            FROM core.area_relation r
            JOIN ancestors a ON a.area_id = r.child_id
            WHERE r.hierarchy = %s
              AND NOT (r.parent_id = ANY(a.path))
        )
        SELECT path
        FROM ancestors
        WHERE area_id = %s
        LIMIT 1
        """,
        (parent_id, parent_id, hierarchy, child_id),
    ).fetchone()
    if cycle_row is not None:
        cycle_ids = [*reversed(cycle_row[0]), child_id]
        chain = " -> ".join(str(area_id) for area_id in cycle_ids)
        msg = (
            f"Relating {parent_key!r} (id={parent_id}) as parent of {child_key!r} "
            f"(id={child_id}) in hierarchy {hierarchy!r} would form a cycle: {chain}."
        )
        raise AreaError(msg)

    cur.execute(
        """
        INSERT INTO core.area_relation (parent_id, child_id, hierarchy, valid_from, valid_to)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (parent_id, child_id, hierarchy, valid_from, valid_to),
    )


def store_area_with_parent(
    conn: psycopg.Connection[Any],
    *,
    level: str,
    key_scheme: str,
    key: str,
    name: str,
    parent_id: int,
    hierarchy: str,
    ars: str | None = None,
    valid_from: date | None = None,
    valid_to: date | None = None,
    relation_valid_from: date | _InheritValidity | None = _INHERIT_VALIDITY,
    relation_valid_to: date | _InheritValidity | None = _INHERIT_VALIDITY,
) -> int:
    """Store an area and its parent relation in a single database transaction.

    Rolls back the area insert if storing the relation fails. Calling twice with
    the same arguments makes no second row and returns the same id.
    """
    rel_from = (
        valid_from if isinstance(relation_valid_from, _InheritValidity) else relation_valid_from
    )
    rel_to = valid_to if isinstance(relation_valid_to, _InheritValidity) else relation_valid_to
    with conn.transaction(), conn.cursor() as cur:
        area_id = store_area(
            cur,
            level=level,
            key_scheme=key_scheme,
            key=key,
            name=name,
            ars=ars,
            valid_from=valid_from,
            valid_to=valid_to,
        )
        store_area_relation(
            cur,
            parent_id=parent_id,
            child_id=area_id,
            hierarchy=hierarchy,
            valid_from=rel_from,
            valid_to=rel_to,
        )
    return area_id
