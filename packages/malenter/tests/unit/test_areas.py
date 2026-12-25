"""Unit tests for ``malenter.areas`` executing its real SQL via SQLite 3."""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from typing import Any

import pytest

from malenter import areas as areas_mod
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

_CAST_RE = re.compile(r"::(?:date|integer|text)\b")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _pg_to_sqlite(query: str) -> str:
    """Translate PostgreSQL schema/placeholder/array syntax while keeping all SQL logic intact."""
    sql = query.replace("core.area_relation", "core_area_relation")
    sql = sql.replace("core.area_level", "core_area_level")
    sql = sql.replace("core.area", "core_area")
    sql = _CAST_RE.sub("", sql)
    sql = sql.replace("%s", "?")
    sql = sql.replace("ARRAY[?]", "',' || ? || ','")
    sql = sql.replace("a.path || r.parent_id", "a.path || r.parent_id || ','")
    sql = sql.replace(
        "NOT (r.parent_id = ANY(a.path))",
        "instr(a.path, ',' || r.parent_id || ',') = 0",
    )
    return sql


def _bind_param(val: Any) -> Any:
    return val.isoformat() if isinstance(val, date) else val


def _convert_row(row: tuple[Any, ...], is_recursive_path: bool) -> tuple[Any, ...]:
    if is_recursive_path and len(row) == 1 and isinstance(row[0], str):
        return ([int(tok) for tok in row[0].strip(",").split(",")],)
    out: list[Any] = []
    for item in row:
        if isinstance(item, str) and _ISO_DATE_RE.fullmatch(item):
            out.append(date.fromisoformat(item))
        else:
            out.append(item)
    return tuple(out)


class _SqliteAreaDB:
    """In-memory SQLite 3 database executing ``areas.py`` SQL directly."""

    def __init__(self) -> None:
        self._conn = sqlite3.connect(":memory:", isolation_level=None)
        self.events: list[tuple[str, Any]] = []
        self._sp_counter = 0

        def _hashtext(text: str) -> int:
            return hash(text) & 0x7FFFFFFF

        def _advisory_xact_lock(k1: int, k2: int) -> None:
            self.events.append(("lock", (k1, k2)))

        self._conn.create_function("hashtext", 1, _hashtext)
        self._conn.create_function("pg_advisory_xact_lock", 2, _advisory_xact_lock)
        self._conn.executescript(
            """
            CREATE TABLE core_area (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL,
                ars TEXT,
                name TEXT NOT NULL,
                valid_from TEXT,
                valid_to TEXT,
                geom TEXT,
                key_scheme TEXT NOT NULL,
                key TEXT NOT NULL
            );
            CREATE TABLE core_area_relation (
                parent_id INTEGER NOT NULL,
                child_id INTEGER NOT NULL,
                hierarchy TEXT NOT NULL,
                valid_from TEXT,
                valid_to TEXT
            );
            """
        )

    def cursor(self) -> _SqliteAreaCursor:
        return _SqliteAreaCursor(self)

    def area_count(self) -> int:
        row = self._conn.execute("SELECT count(*) FROM core_area").fetchone()
        assert row is not None
        return int(row[0])

    def relation_count(self) -> int:
        row = self._conn.execute("SELECT count(*) FROM core_area_relation").fetchone()
        assert row is not None
        return int(row[0])

    @contextmanager
    def transaction(self) -> Any:
        self._sp_counter += 1
        sp = f"sp_{self._sp_counter}"
        self._conn.execute(f"SAVEPOINT {sp}")
        try:
            yield None
        except BaseException:
            self._conn.execute(f"ROLLBACK TO SAVEPOINT {sp}")
            self._conn.execute(f"RELEASE SAVEPOINT {sp}")
            raise
        else:
            self._conn.execute(f"RELEASE SAVEPOINT {sp}")


class _SqliteAreaCursor:
    def __init__(self, db: _SqliteAreaDB) -> None:
        self._db = db
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _SqliteAreaCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> _SqliteAreaCursor:
        compact = " ".join(query.split())
        self._db.events.append(("sql", compact))
        sql = _pg_to_sqlite(query)
        bound = tuple(_bind_param(p) for p in params)
        cur = self._db._conn.execute(sql, bound)
        is_recursive = "WITH RECURSIVE" in compact.upper()
        self._rows = [_convert_row(r, is_recursive) for r in cur.fetchall()]
        return self


def test_composed_key_builders_match_corrected_draft_and_refuse_invalid_parts() -> None:
    """Finding 1 + Req 6: unit, constituency and local key builders follow c565d469."""
    build_local_key = getattr(areas_mod, "build_local_key")  # noqa: B009

    assert (
        build_constituency_key("980000000000", "landtagswahl-2025", "17")
        == "980000000000:landtagswahl-2025:17"
    )
    assert (
        build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
        == "980010001001:bundestagswahl-2025:polling:1"
    )
    assert (
        build_unit_key("990020002002", "bundestagswahl-1987", "polling", "100000", occurrence=2)
        == "990020002002:bundestagswahl-1987:polling:100000:2"
    )
    assert (
        build_unit_key("980010001000", "bundestagswahl-2025", "postal", "901")
        == "980010001000:bundestagswahl-2025:postal:901"
    )
    assert build_local_key("980010001001", "timmdorf") == "980010001001:timmdorf"

    for bad_args in (
        ("", "bundestagswahl-2025", "9"),
        ("98000000000", "bundestagswahl-2025", "9"),
        ("98:000000000", "bundestagswahl-2025", "9"),
        ("980000000000", "", "9"),
        ("980000000000", "btw:25", "9"),
        ("980000000000", "bundestagswahl-2025", ""),
        ("980000000000", "bundestagswahl-2025", "9:1"),
    ):
        with pytest.raises(AreaError, match=r"\.$"):
            build_constituency_key(*bad_args)

    for bad_kwargs in (
        {"ars": "", "election": "btw25", "kind": "polling", "number": "1"},
        {"ars": "980010001001", "election": "btw:25", "kind": "polling", "number": "1"},
        {"ars": "980010001001", "election": "btw25", "kind": "polling_district", "number": "1"},
        {"ars": "980010001001", "election": "btw25", "kind": "polling", "number": ""},
        {"ars": "980010001001", "election": "btw25", "kind": "polling", "number": "1:2"},
        {
            "ars": "980010001001",
            "election": "btw25",
            "kind": "polling",
            "number": "1",
            "occurrence": 1,
        },
        {
            "ars": "980010001001",
            "election": "btw25",
            "kind": "polling",
            "number": "1",
            "occurrence": 0,
        },
    ):
        with pytest.raises(AreaError, match=r"\.$"):
            build_unit_key(**bad_kwargs)

    for bad_local in (
        ("", "village"),
        ("98001", "village"),
        ("980010001001", ""),
        ("980010001001", "a:b"),
    ):
        with pytest.raises(AreaError, match=r"\.$"):
            build_local_key(*bad_local)


def test_store_area_validates_composed_key_shapes_and_level_agreement() -> None:
    """Finding 3: store_area refuses malformed composed keys and polling/postal level mismatch."""
    db = _SqliteAreaDB()
    cur: Any = db.cursor()

    with pytest.raises(AreaError, match=r"\.$"):
        store_area(cur, level="polling_district", key_scheme="unit", key="1", name="Bad unit")

    polling_k = build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
    with pytest.raises(AreaError, match=r"\.$"):
        store_area(
            cur,
            level="postal_district",
            key_scheme="unit",
            key=polling_k,
            name="Mismatched level",
        )

    with pytest.raises(AreaError, match=r"\.$"):
        store_area(
            cur,
            level="federal_constituency",
            key_scheme="constituency",
            key="17",
            name="Bad constituency",
        )

    with pytest.raises(AreaError, match=r"\.$"):
        store_area(
            cur,
            level="locality",
            key_scheme="local",
            key="timmdorf",
            name="Missing ARS prefix",
        )


def test_ensure_area_keeps_preference_order_and_sets_ars_scheme() -> None:
    db = _SqliteAreaDB()
    cur: Any = db.cursor()
    cfg = AreaConfig(ars="980010001001", name="Norddorf", level="municipality")
    first_id = ensure_area(cur, cfg)
    row = find_area(cur, key_scheme="ars", key="980010001001")
    assert row is not None and row.id == first_id and row.ars == "980010001001"
    assert ensure_area(cur, cfg) == first_id
    assert db.area_count() == 1

    db2 = _SqliteAreaDB()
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


def test_find_area_by_scheme_key_and_on_date_executes_real_sql() -> None:
    db = _SqliteAreaDB()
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
        find_area(cur, key_scheme="ags", key="98001001")
    with pytest.raises(AreaError, match="must not be empty"):
        find_area(cur, key_scheme="local", key="   ")


def test_store_area_with_parent_is_transactional_idempotent_and_reports_conflicts() -> None:
    db = _SqliteAreaDB()
    conn: Any = db
    cur: Any = db.cursor()
    muni_id = store_area(
        cur, level="municipality", key_scheme="ars", key="980010001001", name="Norddorf"
    )
    unit_k = build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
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
    assert (
        store_area_with_parent(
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
        == d1
    )
    assert db.area_count() == 2
    assert db.relation_count() == 1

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

    bad_const_k = build_constituency_key("980000000000", "landtagswahl-2025", "12")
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
    assert db.area_count() == 2


def test_store_area_relation_follows_c565d469_rules_locks_and_allows_reentry() -> None:
    """Findings 1, 2, 6: hierarchy rules, advisory lock, returning to same parent, 3-area cycle."""
    build_local_key = getattr(areas_mod, "build_local_key")  # noqa: B009
    db = _SqliteAreaDB()
    cur: Any = db.cursor()
    assert len(AREA_LEVEL_HIERARCHIES) == 12

    country = store_area(
        cur, level="country", key_scheme="ars", key="000000000000", name="Musterland"
    )
    state = store_area(cur, level="state", key_scheme="ars", key="980000000000", name="Nordland")
    district = store_area(
        cur, level="district", key_scheme="ars", key="980010000000", name="Kreis Nord"
    )
    muni_a = store_area(
        cur, level="municipality", key_scheme="ars", key="980010001001", name="Norddorf"
    )
    d1 = store_area(
        cur,
        level="polling_district",
        key_scheme="unit",
        key=build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1"),
        name="Bezirk 1",
    )
    fed_c1 = store_area(
        cur,
        level="federal_constituency",
        key_scheme="constituency",
        key=build_constituency_key("000000000000", "bundestagswahl-2025", "201"),
        name="Bundestagswahlkreis 201",
    )
    fed_c2 = store_area(
        cur,
        level="federal_constituency",
        key_scheme="constituency",
        key=build_constituency_key("000000000000", "bundestagswahl-2025", "202"),
        name="Bundestagswahlkreis 202",
    )
    state_c = store_area(
        cur,
        level="state_constituency",
        key_scheme="constituency",
        key=build_constituency_key("980000000000", "landtagswahl-2025", "7"),
        name="Landtagswahlkreis 7",
    )

    # Finding 1: european is no longer a hierarchy; country->state is disallowed in federal;
    # district->polling_district is allowed in administrative.
    with pytest.raises(AreaError, match=r"Unknown relation hierarchy 'european'"):
        store_area_relation(cur, parent_id=country, child_id=state, hierarchy="european")
    with pytest.raises(AreaError, match=r"Hierarchy 'federal' does not allow"):
        store_area_relation(cur, parent_id=country, child_id=state, hierarchy="federal")
    with pytest.raises(AreaError, match=r"Hierarchy 'federal' does not allow.*state_constituency"):
        store_area_relation(cur, parent_id=state_c, child_id=muni_a, hierarchy="federal")
    with pytest.raises(AreaError, match=r"does not allow"):
        store_area_relation(cur, parent_id=d1, child_id=muni_a, hierarchy="administrative")
    with pytest.raises(AreaError, match=r"cannot be its own parent"):
        store_area_relation(cur, parent_id=muni_a, child_id=muni_a, hierarchy="administrative")

    db.events.clear()
    store_area_relation(cur, parent_id=district, child_id=d1, hierarchy="administrative")
    # Finding 6: pg_advisory_xact_lock must run before checking core.area_relation.
    lock_idx = next((i for i, e in enumerate(db.events) if e[0] == "lock"), None)
    rel_sql_idx = next(
        (i for i, e in enumerate(db.events) if e[0] == "sql" and "FROM core.area_relation" in e[1]),
        None,
    )
    assert lock_idx is not None and rel_sql_idx is not None and lock_idx < rel_sql_idx

    # Finding 1: a municipality may return to the same constituency after a non-overlapping break.
    store_area_relation(
        cur,
        parent_id=fed_c1,
        child_id=muni_a,
        hierarchy="federal",
        valid_from=date(2013, 1, 1),
        valid_to=date(2017, 12, 31),
    )
    with pytest.raises(AreaError, match=r"already has.*overlapping"):
        store_area_relation(
            cur,
            parent_id=fed_c2,
            child_id=muni_a,
            hierarchy="federal",
            valid_from=date(2017, 12, 31),
            valid_to=date(2024, 12, 31),
        )
    store_area_relation(
        cur,
        parent_id=fed_c2,
        child_id=muni_a,
        hierarchy="federal",
        valid_from=date(2018, 1, 1),
        valid_to=date(2024, 12, 31),
    )
    store_area_relation(
        cur,
        parent_id=fed_c1,
        child_id=muni_a,
        hierarchy="federal",
        valid_from=date(2025, 1, 1),
        valid_to=None,
    )

    # Three-area circle (loc_a -> loc_b -> loc_c -> loc_a) is refused via real WITH RECURSIVE SQL.
    loc_a = store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=build_local_key("980010001001", "loc-a"),
        name="Loc A",
    )
    loc_b = store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=build_local_key("980010001001", "loc-b"),
        name="Loc B",
    )
    loc_c = store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=build_local_key("980010001001", "loc-c"),
        name="Loc C",
    )
    store_area_relation(cur, parent_id=loc_a, child_id=loc_b, hierarchy="administrative")
    store_area_relation(cur, parent_id=loc_b, child_id=loc_c, hierarchy="administrative")
    with pytest.raises(AreaError, match=r"would form a cycle:"):
        store_area_relation(cur, parent_id=loc_c, child_id=loc_a, hierarchy="administrative")
