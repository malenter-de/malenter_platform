"""Area key builders, lookup, storage and hierarchy relation guards for ``core.area*``.

Provides composed keys for electoral constituencies, voting units and local
areas, lookup by ``(key_scheme, key)`` with optional point-in-time filtering,
transactional storage of an area with its parent, and hierarchy/overlap/cycle
validation for ``core.area_relation``. Knows no municipality.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Final

import psycopg

from malenter._area_keys import (
    ADMIN_LEVEL_RANK,
    AREA_KEY_SCHEMES,
    AREA_LEVEL_HIERARCHIES,
    CONSTITUENCY_LEVELS,
    ELECTION_HIERARCHY_CHILD_LEVELS,
    ELECTION_HIERARCHY_PARENT_LEVEL,
    ELECTORAL_NO_ARS_LEVELS,
    RELATION_HIERARCHIES,
    UNIT_KIND_TO_LEVEL,
    AreaError,
    AreaRecord,
    build_constituency_key,
    build_local_key,
    build_unit_key,
    format_period,
    key_election,
    validate_area_inputs,
    validate_date_range,
)

__all__ = [
    "AREA_KEY_SCHEMES",
    "AREA_LEVEL_HIERARCHIES",
    "CONSTITUENCY_LEVELS",
    "ELECTORAL_NO_ARS_LEVELS",
    "RELATION_HIERARCHIES",
    "UNIT_KIND_TO_LEVEL",
    "AreaError",
    "AreaRecord",
    "build_constituency_key",
    "build_local_key",
    "build_unit_key",
    "find_area",
    "is_allowed_relation_pair",
    "store_area",
    "store_area_relation",
    "store_area_with_parent",
]


class _InheritValidity:
    """Sentinel indicating a relation inherits the child area's validity dates."""


_INHERIT_VALIDITY: Final[_InheritValidity] = _InheritValidity()


def is_allowed_relation_pair(hierarchy: str, parent_level: str, child_level: str) -> bool:
    """Return whether ``(parent_level, child_level)`` is permitted in ``hierarchy``.

    In ``administrative``, the parent is administrative, administrative children
    nest by rank (``country > state > district > amt > municipality > locality``)
    except that a ``locality`` may lie in a ``locality``, and any electoral
    child is permitted. In an election hierarchy, the parent is that election's
    constituency or ward and the child is a municipality, polling district, or
    postal district.
    """
    if hierarchy == "administrative":
        if parent_level not in ADMIN_LEVEL_RANK or child_level not in AREA_LEVEL_HIERARCHIES:
            return False
        if child_level in ADMIN_LEVEL_RANK:
            return (
                ADMIN_LEVEL_RANK[parent_level] < ADMIN_LEVEL_RANK[child_level]
                or parent_level == child_level == "locality"
            )
        return True
    expected_parent = ELECTION_HIERARCHY_PARENT_LEVEL.get(hierarchy)
    return (
        expected_parent is not None
        and parent_level == expected_parent
        and child_level in ELECTION_HIERARCHY_CHILD_LEVELS
    )


def find_area(
    cur: psycopg.Cursor[Any],
    *,
    key_scheme: str,
    key: str,
    on_date: date | None = None,
) -> AreaRecord | None:
    """Find an area by ``(key_scheme, key)``, optionally valid on ``on_date``.

    Unlike :func:`malenter.load.ensure_area` (which breaks ties among open rows
    by ``id ASC``), ``find_area`` prefers the latest ``valid_from``
    (``valid_from DESC NULLS LAST``) before falling back to ``id ASC``, both
    with and without ``on_date``.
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

    Acquires a transaction-scoped advisory lock on ``(key_scheme, key)`` first,
    then refuses any second row of the same scheme and key that shares a day or
    has another level.
    """
    resolved_ars = validate_area_inputs(
        level=level,
        key_scheme=key_scheme,
        key=key,
        name=name,
        ars=ars,
        valid_from=valid_from,
        valid_to=valid_to,
    )
    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtext('core.area'), hashtext(%s))",
        (f"{key_scheme}:{key}",),
    )

    existing = cur.execute(
        """
        SELECT id, level, name, valid_to
        FROM core.area
        WHERE key_scheme = %s AND key = %s AND valid_from IS NOT DISTINCT FROM %s
        """,
        (key_scheme, key, valid_from),
    ).fetchone()
    if existing is not None:
        existing_id, existing_level, existing_name, existing_valid_to = (
            int(existing[0]),
            str(existing[1]),
            str(existing[2]),
            existing[3],
        )
        mismatches: list[str] = []
        if existing_level != level:
            mismatches.append(f"level {existing_level!r} (requested {level!r})")
        if existing_name != name:
            mismatches.append(f"name {existing_name!r} (requested {name!r})")
        if existing_valid_to != valid_to:
            mismatches.append(f"valid_to {existing_valid_to!r} (requested {valid_to!r})")
        if mismatches:
            msg = (
                f"Area ({key_scheme!r}, {key!r}, valid_from={valid_from}) already exists "
                f"with {' and '.join(mismatches)}."
            )
            raise AreaError(msg)
        return existing_id

    other_level = cur.execute(
        """
        SELECT id, level
        FROM core.area
        WHERE key_scheme = %s AND key = %s AND level <> %s
        ORDER BY id ASC
        LIMIT 1
        """,
        (key_scheme, key, level),
    ).fetchone()
    if other_level is not None:
        msg = (
            f"Area ({key_scheme!r}, {key!r}) already exists as id={int(other_level[0])} with "
            f"level {str(other_level[1])!r}; a key keeps its level, requested {level!r}."
        )
        raise AreaError(msg)

    overlapping = cur.execute(
        """
        SELECT id, valid_from, valid_to
        FROM core.area
        WHERE key_scheme = %s
          AND key = %s
          AND valid_from IS DISTINCT FROM %s
          AND (%s::date IS NULL OR valid_to IS NULL OR %s::date <= valid_to)
          AND (valid_from IS NULL OR %s::date IS NULL OR valid_from <= %s::date)
        ORDER BY valid_from ASC NULLS FIRST, id ASC
        LIMIT 1
        """,
        (key_scheme, key, valid_from, valid_from, valid_from, valid_to, valid_to),
    ).fetchone()
    if overlapping is not None:
        other_id, other_from, other_to = int(overlapping[0]), overlapping[1], overlapping[2]
        msg = (
            f"Area ({key_scheme!r}, {key!r}) already exists as id={other_id} for "
            f"{format_period(other_from, other_to)}, overlapping requested period "
            f"{format_period(valid_from, valid_to)}."
        )
        raise AreaError(msg)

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

    Refuses disallowed level pairs (see :func:`is_allowed_relation_pair`),
    differing elections when parent and child keys both carry one, a second
    parent in ``hierarchy`` on a common day, and any cycle in ``hierarchy``
    whatever its validity periods are.
    """
    if hierarchy not in RELATION_HIERARCHIES:
        allowed = ", ".join(sorted(RELATION_HIERARCHIES))
        msg = f"Unknown relation hierarchy {hierarchy!r}; expected one of ({allowed})."
        raise AreaError(msg)
    validate_date_range(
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

    parent_level, parent_scheme, parent_key, _ = by_id[parent_id]
    child_level, child_scheme, child_key, _ = by_id[child_id]
    if not is_allowed_relation_pair(hierarchy, parent_level, child_level):
        msg = (
            f"Hierarchy {hierarchy!r} does not allow a {parent_level!r} area ({parent_key!r}) "
            f"as parent of a {child_level!r} area ({child_key!r})."
        )
        raise AreaError(msg)

    parent_election = key_election(parent_scheme, parent_key)
    child_election = key_election(child_scheme, child_key)
    if (
        parent_election is not None
        and child_election is not None
        and parent_election != child_election
    ):
        msg = (
            f"Parent {parent_key!r} belongs to election {parent_election!r}, "
            f"which differs from child {child_key!r}'s election {child_election!r}."
        )
        raise AreaError(msg)

    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtext('core.area_relation'), hashtext(%s))",
        (hierarchy,),
    )

    existing = cur.execute(
        """
        SELECT valid_from, valid_to
        FROM core.area_relation
        WHERE parent_id = %s
          AND child_id = %s
          AND hierarchy = %s
          AND valid_from IS NOT DISTINCT FROM %s
        """,
        (parent_id, child_id, hierarchy, valid_from),
    ).fetchone()
    if existing is not None:
        if (existing[0], existing[1]) == (valid_from, valid_to):
            return
        msg = (
            f"Relation from {parent_key!r} to {child_key!r} in hierarchy {hierarchy!r} "
            f"already exists for {format_period(existing[0], existing[1])} "
            f"(requested {format_period(valid_from, valid_to)})."
        )
        raise AreaError(msg)

    overlapping = cur.execute(
        """
        SELECT r.parent_id, a.level, a.key, r.valid_from, r.valid_to
        FROM core.area_relation r
        JOIN core.area a ON a.id = r.parent_id
        WHERE r.child_id = %s
          AND r.hierarchy = %s
          AND NOT (r.parent_id = %s AND r.valid_from IS NOT DISTINCT FROM %s)
          AND (%s::date IS NULL OR r.valid_to IS NULL OR %s::date <= r.valid_to)
          AND (r.valid_from IS NULL OR %s::date IS NULL OR r.valid_from <= %s::date)
        ORDER BY r.parent_id ASC, r.valid_from ASC NULLS FIRST
        LIMIT 1
        """,
        (
            child_id,
            hierarchy,
            parent_id,
            valid_from,
            valid_from,
            valid_from,
            valid_to,
            valid_to,
        ),
    ).fetchone()
    if overlapping is not None:
        other_parent_id, other_level, other_key, other_from, other_to = overlapping
        msg = (
            f"Area {child_key!r} (id={child_id}) already has {other_level!r} parent "
            f"{other_key!r} (id={other_parent_id}) in hierarchy {hierarchy!r} for "
            f"{format_period(other_from, other_to)}, overlapping "
            f"{format_period(valid_from, valid_to)} with requested parent "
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
    """Store an area and its parent relation in a single database transaction."""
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
