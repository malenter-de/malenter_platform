"""Internal metadata/area SQL write helpers for the transactional ``wahlen`` loader.

Handles ``core.area``, ``core.area_relation``, ``wahlen.place``,
``wahlen.party`` and ``wahlen.election`` inside the caller's
``SET LOCAL ROLE malenter_loader`` transaction.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any

import psycopg

from election_files import ElectionKind
from malenter.areas import (
    build_local_key,
    build_unit_key,
    find_area,
    store_area,
    store_area_relation,
)
from wahlen.math_rules import gap_between
from wahlen.model import ElectionInput, GapDef, UnitRow
from wahlen.parties import PartyIdentity, PartyRegistry
from wahlen.places import PlacesConfig


def sync_places_to_db(
    cur: psycopg.Cursor[Any],
    *,
    muni_id: int,
    ars: str,
    places_config: PlacesConfig,
) -> dict[str, int]:
    """Ensure every declared place in ``core.area``, ``core.area_relation`` and ``wahlen.place``."""
    place_ids: dict[str, int] = {}
    for pos, place in enumerate(places_config.places, start=1):
        local_key = build_local_key(ars, place.slug)
        existing = find_area(cur, key_scheme="local", key=local_key)
        if existing is not None:
            place_area_id = existing.id
        else:
            place_area_id = store_area(
                cur,
                level="locality",
                key_scheme="local",
                key=local_key,
                name=place.name,
            )
        store_area_relation(
            cur,
            parent_id=muni_id,
            child_id=place_area_id,
            hierarchy="administrative",
        )
        row = cur.execute(
            """
            INSERT INTO wahlen.place (municipality_id, area_id, slug, name, position)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (municipality_id, slug) DO UPDATE
            SET name = EXCLUDED.name,
                position = EXCLUDED.position
            RETURNING id
            """,
            (muni_id, place_area_id, place.slug, place.name, pos),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"Failed to upsert wahlen.place for {place.slug!r}")
        place_ids[place.slug] = int(row[0])
    return place_ids


def _order_parties_for_fk(
    registry: PartyRegistry,
    keys: Iterable[str],
) -> list[PartyIdentity]:
    needed: set[str] = set()
    stack = list(keys)
    while stack:
        key = stack.pop()
        if key in needed:
            continue
        identity = registry.parties_by_key.get(key)
        if identity is None:
            continue
        needed.add(key)
        if identity.successor_of is not None:
            stack.append(identity.successor_of)

    ordered: list[PartyIdentity] = []
    emitted: set[str] = set()

    def _visit(key: str) -> None:
        if key in emitted:
            return
        ident = registry.parties_by_key[key]
        if ident.successor_of is not None and ident.successor_of in needed:
            _visit(ident.successor_of)
        emitted.add(key)
        ordered.append(ident)

    for key in sorted(needed):
        _visit(key)
    return ordered


def upsert_parties_to_db(
    cur: psycopg.Cursor[Any],
    *,
    party_registry: PartyRegistry,
    party_keys: Iterable[str],
    muni_id: int,
) -> dict[str, tuple[int, bool, int | None]]:
    """Upsert referenced party identities into ``wahlen.party`` and return ``(id, is_local, owner)``."""
    refs: dict[str, tuple[int, bool, int | None]] = {}
    for ident in _order_parties_for_fk(party_registry, party_keys):
        is_local = ident.is_local
        owner_area_id = muni_id if is_local else None
        if ident.successor_of is not None:
            pred_id, pred_is_local, pred_owner_area_id = refs[ident.successor_of]
        else:
            pred_id, pred_is_local, pred_owner_area_id = None, None, None
        row = cur.execute(
            """
            INSERT INTO wahlen.party (
                owner_area_id, is_local, key, name, short_name, kind,
                successor_of_id, successor_is_local, successor_owner_area_id, evidence
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT ON CONSTRAINT uq_wahlen_party_owner_key DO UPDATE
            SET name = EXCLUDED.name,
                short_name = EXCLUDED.short_name,
                kind = EXCLUDED.kind,
                successor_of_id = EXCLUDED.successor_of_id,
                successor_is_local = EXCLUDED.successor_is_local,
                successor_owner_area_id = EXCLUDED.successor_owner_area_id,
                evidence = EXCLUDED.evidence
            RETURNING id
            """,
            (
                owner_area_id,
                is_local,
                ident.key,
                ident.name,
                ident.short_name,
                ident.kind,
                pred_id,
                pred_is_local,
                pred_owner_area_id,
                ident.evidence_text(),
            ),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"Failed to upsert wahlen.party for {ident.key!r}")
        refs[ident.key] = (int(row[0]), is_local, owner_area_id)
    return refs


def upsert_election_to_db(
    cur: psycopg.Cursor[Any],
    *,
    election_input: ElectionInput,
    muni_id: int,
    coverage: str,
    update_coverage: bool,
) -> int:
    """Insert or update one ``wahlen.election`` row and return its id."""
    note_de = election_input.reader_notes[0].de if election_input.reader_notes else None
    note_en = election_input.reader_notes[0].en if election_input.reader_notes else None
    existing = cur.execute(
        """
        SELECT id, coverage
        FROM wahlen.election
        WHERE slug = %s AND area_id = %s
        FOR UPDATE
        """,
        (election_input.slug, muni_id),
    ).fetchone()
    if existing is None:
        inserted = cur.execute(
            """
            INSERT INTO wahlen.election (
                slug, kind, election_date, round, area_id,
                title, title_en, note_de, note_en, coverage
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                election_input.slug,
                election_input.kind,
                election_input.election_date,
                election_input.round,
                muni_id,
                election_input.title.de,
                election_input.title.en,
                note_de,
                note_en,
                coverage,
            ),
        ).fetchone()
        if inserted is None:
            raise RuntimeError(f"Failed to insert wahlen.election for {election_input.slug!r}")
        return int(inserted[0])

    elec_id = int(existing[0])
    new_coverage = coverage if update_coverage else str(existing[1])
    cur.execute(
        """
        UPDATE wahlen.election
        SET kind = %s,
            election_date = %s,
            round = %s,
            title = %s,
            title_en = %s,
            note_de = %s,
            note_en = %s,
            coverage = %s
        WHERE id = %s
        """,
        (
            election_input.kind,
            election_input.election_date,
            election_input.round,
            election_input.title.de,
            election_input.title.en,
            note_de,
            note_en,
            new_coverage,
            elec_id,
        ),
    )
    return elec_id


def refresh_runs_after_links(
    cur: psycopg.Cursor[Any],
    *,
    muni_id: int,
    kind: ElectionKind,
    gaps: Sequence[GapDef],
    declared_slugs: Sequence[str] | None = None,
) -> dict[int, tuple[int, str, date] | None]:
    """Recompute ``wahlen.election.runs_after_id`` for declared elections of ``(muni_id, kind)``."""
    rows = cur.execute(
        """
        SELECT id, slug, election_date, round
        FROM wahlen.election
        WHERE area_id = %s AND kind = %s
        ORDER BY election_date ASC, round ASC, slug ASC
        """,
        (muni_id, kind),
    ).fetchall()
    declared_set = set(declared_slugs) if declared_slugs is not None else None
    prev_by_id: dict[int, tuple[int, str, date] | None] = {}
    prev_entry: tuple[int, str, date] | None = None
    for row in rows:
        eid = int(row[0])
        slug = str(row[1])
        el_date: date = row[2]
        if declared_set is not None and slug not in declared_set:
            cur.execute(
                "UPDATE wahlen.election SET runs_after_id = %s WHERE id = %s",
                (None, eid),
            )
            prev_by_id[eid] = None
            continue
        runs_after_id: int | None = None
        if prev_entry is not None:
            prev_id, _, prev_date = prev_entry
            if gap_between(gaps, kind, prev_date, el_date, place_level=False) is None:
                runs_after_id = prev_id
        cur.execute(
            "UPDATE wahlen.election SET runs_after_id = %s WHERE id = %s",
            (runs_after_id, eid),
        )
        prev_by_id[eid] = prev_entry if runs_after_id is not None else None
        prev_entry = (eid, slug, el_date)
    return prev_by_id


def has_own_area(kind: str, number: str) -> bool:
    """Whether a unit is a district with an area of its own.

    A total, a part of the municipality and a row the file prints for the whole
    municipality without a district number (its postal votes, say) are the
    municipality itself.
    """
    return kind not in ("total", "municipality_part") and bool(number.strip())


def resolve_unit_area_id(
    cur: psycopg.Cursor[Any],
    *,
    muni_id: int,
    ars: str,
    election_slug: str,
    election_date: date,
    unit: UnitRow,
    occurrence: int | None,
) -> int:
    """Resolve or store ``core.area`` + ``core.area_relation`` for one counted unit."""
    if not has_own_area(unit.kind, unit.number):
        return muni_id

    unit_kind = "polling" if unit.kind == "ballot_box" else "postal"
    level = "polling_district" if unit.kind == "ballot_box" else "postal_district"
    unit_key = build_unit_key(ars, election_slug, unit_kind, unit.number, occurrence=occurrence)

    existing = find_area(cur, key_scheme="unit", key=unit_key, on_date=election_date)
    if existing is not None:
        unit_area_id = existing.id
    else:
        default_name = (
            f"Wahlbezirk {unit.number}"
            if unit.kind == "ballot_box"
            else f"Briefwahlbezirk {unit.number}"
        )
        area_name = unit.printed_name or default_name
        unit_area_id = store_area(
            cur,
            level=level,
            key_scheme="unit",
            key=unit_key,
            name=area_name,
            valid_from=election_date,
            valid_to=election_date,
        )

    store_area_relation(
        cur,
        parent_id=muni_id,
        child_id=unit_area_id,
        hierarchy="administrative",
        valid_from=election_date,
        valid_to=election_date,
    )
    return unit_area_id
