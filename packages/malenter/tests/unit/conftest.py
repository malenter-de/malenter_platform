"""Shared SQLite 3 test harness fixture for ``malenter.areas`` unit tests."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date
from typing import Any

import pytest

_CAST_RE = re.compile(r"::(?:date|integer|text)\b")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _pg_to_sqlite(query: str) -> str:
    """Translate PostgreSQL schema, cast, placeholder and recursive array syntax for SQLite."""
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


class SqliteAreaDB:
    """In-memory SQLite 3 database executing ``areas.py`` and ``ensure_area`` SQL directly."""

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

    def cursor(self) -> SqliteAreaCursor:
        return SqliteAreaCursor(self)

    def insert_raw_area(
        self,
        *,
        level: str,
        key_scheme: str,
        key: str,
        ars: str | None,
        name: str,
        valid_from: date | None = None,
        valid_to: date | None = None,
    ) -> int:
        row = self._conn.execute(
            """
            INSERT INTO core_area (level, key_scheme, key, ars, name, valid_from, valid_to)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                level,
                key_scheme,
                key,
                ars,
                name,
                _bind_param(valid_from),
                _bind_param(valid_to),
            ),
        ).fetchone()
        assert row is not None
        return int(row[0])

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


class SqliteAreaCursor:
    """psycopg-compatible cursor wrapper backed by :class:`SqliteAreaDB`."""

    def __init__(self, db: SqliteAreaDB) -> None:
        self._db = db
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> SqliteAreaCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> SqliteAreaCursor:
        compact = " ".join(query.split())
        self._db.events.append(("sql", compact))
        sql = _pg_to_sqlite(query)
        bound = tuple(_bind_param(p) for p in params)
        cur = self._db._conn.execute(sql, bound)
        is_recursive = "WITH RECURSIVE" in compact.upper()
        self._rows = [_convert_row(r, is_recursive) for r in cur.fetchall()]
        return self


@pytest.fixture
def make_area_db() -> Callable[[], SqliteAreaDB]:
    """Return a factory creating fresh in-memory SQLite 3 area databases."""
    return SqliteAreaDB
