"""Unit tests for ``malenter.areas`` key builders, lookup, storage and relation guards."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from typing import Any

import pytest

from malenter.areas import (
    AREA_LEVEL_HIERARCHIES,
    AreaError,
    AreaRecord,
    build_constituency_key,
    build_unit_key,
    find_area,
    store_area,
    store_area_relation,
    store_area_with_parent,
)
from malenter.instance import AreaConfig
from malenter.load import ensure_area

pytestmark = pytest.mark.unit


class _InMemoryAreaDB:
    """Minimal transactional in-memory simulator for ``core.area`` and ``core.area_relation``."""

    def __init__(self) -> None:
        self.areas: dict[int, dict[str, Any]] = {}
        self.relations: list[dict[str, Any]] = []
        self._next_id = 1

    def cursor(self) -> _InMemoryAreaCursor:
        return _InMemoryAreaCursor(self)

    @contextmanager
    def transaction(self) -> Any:
        areas_snap = {k: dict(v) for k, v in self.areas.items()}
        rels_snap = [dict(r) for r in self.relations]
        next_id_snap = self._next_id
        try:
            yield None
        except BaseException:
            self.areas = areas_snap
            self.relations = rels_snap
            self._next_id = next_id_snap
            raise


class _InMemoryAreaCursor:
    def __init__(self, db: _InMemoryAreaDB) -> None:
        self._db = db
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _InMemoryAreaCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> _InMemoryAreaCursor:
        q = " ".join(query.split())
        self._rows = []

        if q.startswith("SELECT id FROM core.area WHERE ars = %s"):
            ars = params[0]
            matches = [a for a in self._db.areas.values() if a["ars"] == ars]
            matches.sort(key=lambda a: (a["valid_to"] is not None, a["id"]))
            self._rows = [(a["id"],) for a in matches[:1]]
            return self

        if q.startswith("SELECT id, level, key_scheme, key, ars, name, valid_from, valid_to"):
            if len(params) == 2:
                scheme, key = params
                matches = [
                    a
                    for a in self._db.areas.values()
                    if a["key_scheme"] == scheme and a["key"] == key
                ]
                matches.sort(
                    key=lambda a: (
                        a["valid_to"] is not None,
                        a["valid_from"] is None,
                        -(a["valid_from"].toordinal()) if a["valid_from"] is not None else 0,
                        a["id"],
                    )
                )
            else:
                scheme, key, on_day, _ = params
                matches = [
                    a
                    for a in self._db.areas.values()
                    if a["key_scheme"] == scheme
                    and a["key"] == key
                    and (a["valid_from"] is None or a["valid_from"] <= on_day)
                    and (a["valid_to"] is None or a["valid_to"] >= on_day)
                ]
                matches.sort(
                    key=lambda a: (
                        a["valid_from"] is None,
                        -(a["valid_from"].toordinal()) if a["valid_from"] is not None else 0,
                        a["valid_to"] is not None,
                        a["id"],
                    )
                )
            self._rows = [
                (
                    a["id"],
                    a["level"],
                    a["key_scheme"],
                    a["key"],
                    a["ars"],
                    a["name"],
                    a["valid_from"],
                    a["valid_to"],
                )
                for a in matches[:1]
            ]
            return self

        if q.startswith("SELECT id, level, name, valid_to FROM core.area"):
            scheme, key, valid_from = params
            for a in self._db.areas.values():
                if a["key_scheme"] == scheme and a["key"] == key and a["valid_from"] == valid_from:
                    self._rows = [(a["id"], a["level"], a["name"], a["valid_to"])]
                    break
            return self

        if q.startswith("INSERT INTO core.area (level, key_scheme, key, ars, name)"):
            level, scheme, key, ars, name = params
            aid = self._db._next_id
            self._db._next_id += 1
            self._db.areas[aid] = {
                "id": aid,
                "level": level,
                "key_scheme": scheme,
                "key": key,
                "ars": ars,
                "name": name,
                "valid_from": None,
                "valid_to": None,
            }
            self._rows = [(aid,)]
            return self

        if q.startswith(
            "INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from, valid_to)"
        ):
            level, scheme, key, ars, name, valid_from, valid_to = params
            aid = self._db._next_id
            self._db._next_id += 1
            self._db.areas[aid] = {
                "id": aid,
                "level": level,
                "key_scheme": scheme,
                "key": key,
                "ars": ars,
                "name": name,
                "valid_from": valid_from,
                "valid_to": valid_to,
            }
            self._rows = [(aid,)]
            return self

        if q.startswith("SELECT id, level, key_scheme, key, name FROM core.area WHERE id IN"):
            ids = set(params)
            self._rows = [
                (a["id"], a["level"], a["key_scheme"], a["key"], a["name"])
                for a in self._db.areas.values()
                if a["id"] in ids
            ]
            return self

        if q.startswith("SELECT valid_from, valid_to FROM core.area_relation"):
            parent_id, child_id, hierarchy = params
            for rel in self._db.relations:
                if (
                    rel["parent_id"] == parent_id
                    and rel["child_id"] == child_id
                    and rel["hierarchy"] == hierarchy
                ):
                    self._rows = [(rel["valid_from"], rel["valid_to"])]
                    break
            return self

        if q.startswith("SELECT r.parent_id, a.level, a.key, r.valid_from, r.valid_to"):
            child_id, hierarchy, parent_id, req_from, _, req_to, _ = params
            hits = []
            for rel in self._db.relations:
                if (
                    rel["child_id"] == child_id
                    and rel["hierarchy"] == hierarchy
                    and rel["parent_id"] != parent_id
                ):
                    r_from, r_to = rel["valid_from"], rel["valid_to"]
                    if (req_from is None or r_to is None or req_from <= r_to) and (
                        r_from is None or req_to is None or r_from <= req_to
                    ):
                        parent = self._db.areas[rel["parent_id"]]
                        hits.append((parent["id"], parent["level"], parent["key"], r_from, r_to))
            hits.sort(key=lambda row: row[0])
            self._rows = hits[:1]
            return self

        if q.startswith("WITH RECURSIVE ancestors(area_id, path)"):
            start_parent_id, _, hierarchy, target_child_id = params
            queue: list[tuple[int, list[int]]] = [(start_parent_id, [start_parent_id])]
            while queue:
                curr, path = queue.pop(0)
                if curr == target_child_id:
                    self._rows = [(path,)]
                    return self
                for rel in self._db.relations:
                    if rel["hierarchy"] == hierarchy and rel["child_id"] == curr:
                        nxt = rel["parent_id"]
                        if nxt not in path:
                            queue.append((nxt, [*path, nxt]))
            return self

        if q.startswith("INSERT INTO core.area_relation"):
            parent_id, child_id, hierarchy, valid_from, valid_to = params
            self._db.relations.append(
                {
                    "parent_id": parent_id,
                    "child_id": child_id,
                    "hierarchy": hierarchy,
                    "valid_from": valid_from,
                    "valid_to": valid_to,
                }
            )
            return self

        raise AssertionError(f"Unexpected SQL in test simulator: {q}")


def test_composed_key_builders_build_expected_forms_and_refuse_invalid_parts() -> None:
    assert build_constituency_key("bundestagswahl-2025", "DE", "9") == "bundestagswahl-2025:DE:9"
    assert (
        build_unit_key("bundestagswahl-2025", "980010001001", "polling_district", "1")
        == "bundestagswahl-2025:980010001001:polling_district:1"
    )
    assert (
        build_unit_key(
            "bundestagswahl-1987",
            "990020002002",
            "polling_district",
            "100000",
            disambiguator="2",
        )
        == "bundestagswahl-1987:990020002002:polling_district:100000:2"
    )
    assert (
        build_unit_key("bundestagswahl-2025", "980010001000", "postal_district", "901")
        == "bundestagswahl-2025:980010001000:postal_district:901"
    )

    for bad_args in (
        ("", "DE", "9"),
        ("   ", "DE", "9"),
        ("btw:25", "DE", "9"),
        ("bundestagswahl-2025", "", "9"),
        ("bundestagswahl-2025", "DE:1", "9"),
        ("bundestagswahl-2025", "DE", ""),
        ("bundestagswahl-2025", "DE", "9:1"),
        ("bundestagswahl-2025", " DE ", "9"),
    ):
        with pytest.raises(AreaError, match=r"\.$"):
            build_constituency_key(*bad_args)

    for bad_kwargs in (
        {"election": "", "scope": "980010001001", "kind": "polling_district", "number": "1"},
        {"election": "btw:25", "scope": "980010001001", "kind": "polling_district", "number": "1"},
        {"election": "btw25", "scope": "", "kind": "polling_district", "number": "1"},
        {"election": "btw25", "scope": "98:01", "kind": "polling_district", "number": "1"},
        {"election": "btw25", "scope": "980010001001", "kind": "municipality", "number": "1"},
        {"election": "btw25", "scope": "980010001001", "kind": "polling_district", "number": ""},
        {"election": "btw25", "scope": "980010001001", "kind": "polling_district", "number": "1:2"},
        {
            "election": "btw25",
            "scope": "980010001001",
            "kind": "polling_district",
            "number": "1",
            "disambiguator": "",
        },
        {
            "election": "btw25",
            "scope": "980010001001",
            "kind": "polling_district",
            "number": "1",
            "disambiguator": "a:b",
        },
    ):
        with pytest.raises(AreaError, match=r"\.$"):
            build_unit_key(**bad_kwargs)


def test_ensure_area_keeps_preference_order_and_sets_ars_scheme() -> None:
    db = _InMemoryAreaDB()
    cur: Any = db.cursor()
    cfg = AreaConfig(ars="980010001001", name="Norddorf", level="municipality")
    first_id = ensure_area(cur, cfg)
    assert db.areas[first_id]["key_scheme"] == "ars"
    assert db.areas[first_id]["key"] == "980010001001"
    assert db.areas[first_id]["ars"] == "980010001001"
    assert ensure_area(cur, cfg) == first_id
    assert len(db.areas) == 1

    # Preference order: open valid_to beats closed valid_to, even with higher id.
    db2 = _InMemoryAreaDB()
    cur2: Any = db2.cursor()
    old_id = store_area(
        cur2,
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        name="Norddorf (old)",
        valid_from=date(2010, 1, 1),
        valid_to=date(2019, 12, 31),
    )
    current_id = store_area(
        cur2,
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        name="Norddorf",
        valid_from=date(2020, 1, 1),
    )
    assert old_id < current_id
    assert ensure_area(cur2, cfg) == current_id


def test_find_area_by_scheme_key_and_on_date() -> None:
    db = _InMemoryAreaDB()
    cur: Any = db.cursor()
    old_id = store_area(
        cur,
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        name="Norddorf alt",
        valid_from=date(2010, 1, 1),
        valid_to=date(2020, 12, 31),
    )
    new_id = store_area(
        cur,
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        name="Norddorf",
        valid_from=date(2021, 1, 1),
    )
    assert find_area(cur, key_scheme="ars", key="980010001001") == AreaRecord(
        id=new_id,
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        ars="980010001001",
        name="Norddorf",
        valid_from=date(2021, 1, 1),
        valid_to=None,
    )
    found_old = find_area(cur, key_scheme="ars", key="980010001001", on_date=date(2020, 12, 31))
    assert found_old is not None and found_old.id == old_id
    found_new = find_area(cur, key_scheme="ars", key="980010001001", on_date=date(2021, 1, 1))
    assert found_new is not None and found_new.id == new_id
    assert find_area(cur, key_scheme="ars", key="980010001001", on_date=date(2009, 12, 31)) is None

    with pytest.raises(AreaError, match="Unknown key_scheme"):
        find_area(cur, key_scheme="unknown", key="x")
    with pytest.raises(AreaError, match="must not be empty"):
        find_area(cur, key_scheme="local", key="   ")


def test_store_area_with_parent_is_transactional_idempotent_and_reports_conflicts() -> None:
    db = _InMemoryAreaDB()
    conn: Any = db
    cur: Any = db.cursor()
    muni_id = store_area(
        cur,
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        name="Norddorf",
    )
    unit_k = build_unit_key("bundestagswahl-2025", "980010001001", "polling_district", "1")
    day = date(2025, 2, 23)
    d1 = store_area_with_parent(
        conn,
        level="polling_district",
        key_scheme="unit",
        key=unit_k,
        name="Wahlbezirk 1",
        parent_id=muni_id,
        hierarchy="administrative",
        valid_from=day,
        valid_to=day,
    )
    # Twice the same makes no second row.
    d1_again = store_area_with_parent(
        conn,
        level="polling_district",
        key_scheme="unit",
        key=unit_k,
        name="Wahlbezirk 1",
        parent_id=muni_id,
        hierarchy="administrative",
        valid_from=day,
        valid_to=day,
    )
    assert d1_again == d1
    assert len(db.areas) == 2
    assert len(db.relations) == 1

    # Known key with another name says both.
    with pytest.raises(AreaError, match=r"Wahlbezirk 1.*Wahlbezirk Eins"):
        store_area_with_parent(
            conn,
            level="polling_district",
            key_scheme="unit",
            key=unit_k,
            name="Wahlbezirk Eins",
            parent_id=muni_id,
            hierarchy="administrative",
            valid_from=day,
            valid_to=day,
        )

    # Known key with another level says both.
    with pytest.raises(AreaError, match=r"polling_district.*postal_district"):
        store_area_with_parent(
            conn,
            level="postal_district",
            key_scheme="unit",
            key=unit_k,
            name="Wahlbezirk 1",
            parent_id=muni_id,
            hierarchy="administrative",
            valid_from=day,
            valid_to=day,
        )

    # Invalid relation rolls back the area insert so no orphan row remains.
    bad_const_k = build_constituency_key("landtagswahl-2025", "98", "12")
    with pytest.raises(AreaError, match=r"does not allow"):
        store_area_with_parent(
            conn,
            level="state_constituency",
            key_scheme="constituency",
            key=bad_const_k,
            name="Wahlkreis 12",
            parent_id=muni_id,
            hierarchy="federal",
            valid_from=day,
            valid_to=day,
        )
    assert find_area(cur, key_scheme="constituency", key=bad_const_k) is None
    assert len(db.areas) == 2


def test_store_area_relation_refuses_disallowed_pairs_overlaps_and_three_area_cycle() -> None:
    db = _InMemoryAreaDB()
    cur: Any = db.cursor()
    assert len(AREA_LEVEL_HIERARCHIES) == 12

    muni_a = store_area(
        cur, level="municipality", key_scheme="ars", key="980010001001", name="Norddorf"
    )
    muni_b = store_area(
        cur, level="municipality", key_scheme="ars", key="990020002002", name="Suedstadt"
    )
    state_const = store_area(
        cur,
        level="state_constituency",
        key_scheme="constituency",
        key=build_constituency_key("landtagswahl-2025", "98", "7"),
        name="Landtagswahlkreis 7",
    )
    fed_const_1 = store_area(
        cur,
        level="federal_constituency",
        key_scheme="constituency",
        key=build_constituency_key("bundestagswahl-2025", "DE", "201"),
        name="Bundestagswahlkreis 201",
    )
    fed_const_2 = store_area(
        cur,
        level="federal_constituency",
        key_scheme="constituency",
        key=build_constituency_key("bundestagswahl-2025", "DE", "202"),
        name="Bundestagswahlkreis 202",
    )
    d1 = store_area(
        cur,
        level="polling_district",
        key_scheme="unit",
        key=build_unit_key("bundestagswahl-2025", "980010001001", "polling_district", "1"),
        name="Bezirk 1",
    )

    # Constituency in the hierarchy of another election is refused with a sentence.
    with pytest.raises(AreaError, match=r"Hierarchy 'federal' does not allow.*state_constituency"):
        store_area_relation(cur, parent_id=state_const, child_id=muni_a, hierarchy="federal")

    # Inverted pair is refused.
    with pytest.raises(AreaError, match=r"does not allow"):
        store_area_relation(cur, parent_id=d1, child_id=muni_a, hierarchy="administrative")

    # Self-parent is refused.
    with pytest.raises(AreaError, match=r"cannot be its own parent"):
        store_area_relation(cur, parent_id=muni_a, child_id=muni_a, hierarchy="administrative")

    # Second parent in the same hierarchy on a common day is refused; disjoint period succeeds.
    store_area_relation(
        cur,
        parent_id=fed_const_1,
        child_id=muni_a,
        hierarchy="federal",
        valid_from=date(2021, 1, 1),
        valid_to=date(2024, 12, 31),
    )
    with pytest.raises(AreaError, match=r"already has.*overlapping"):
        store_area_relation(
            cur,
            parent_id=fed_const_2,
            child_id=muni_a,
            hierarchy="federal",
            valid_from=date(2024, 12, 31),
            valid_to=date(2028, 12, 31),
        )
    store_area_relation(
        cur,
        parent_id=fed_const_2,
        child_id=muni_a,
        hierarchy="federal",
        valid_from=date(2025, 1, 1),
        valid_to=date(2028, 12, 31),
    )

    # Three-area circle (loc_a -> loc_b -> loc_c -> loc_a) is refused with a sentence.
    loc_a = store_area(cur, level="locality", key_scheme="local", key="98:loc-a", name="Loc A")
    loc_b = store_area(cur, level="locality", key_scheme="local", key="98:loc-b", name="Loc B")
    loc_c = store_area(cur, level="locality", key_scheme="local", key="98:loc-c", name="Loc C")
    store_area_relation(cur, parent_id=loc_a, child_id=loc_b, hierarchy="administrative")
    store_area_relation(cur, parent_id=loc_b, child_id=loc_c, hierarchy="administrative")
    with pytest.raises(AreaError, match=r"would form a cycle:"):
        store_area_relation(cur, parent_id=loc_c, child_id=loc_a, hierarchy="administrative")

    # Municipality B can still hold a valid relation independently.
    store_area_relation(cur, parent_id=fed_const_2, child_id=muni_b, hierarchy="federal")
