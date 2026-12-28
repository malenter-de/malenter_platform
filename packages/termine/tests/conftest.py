"""Shared fixtures and an in-memory SQLite 3 test database for ``termine`` tests.

Re-exports ``database_url`` and ``cli_database_env`` from
``packages/malenter/tests/conftest.py`` for PostgreSQL system tests, and
provides :class:`SqliteTermineDB` executing the real SQL of ``termine`` in
memory for fast offline unit and integration tests.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sqlite3
import uuid
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, time
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from psycopg.types.json import Jsonb

from event_feeds import EventRecord, EventTime, LocalDateTime, Reading, State, Status
from termine.sources import CalendarSource, SourceOriginal, SourceRelease, SourceTerms

PACKAGES_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = PACKAGES_DIR.parent
BERLIN = ZoneInfo("Europe/Berlin")


def _load_sibling_conftest(package: str) -> ModuleType:
    path = PACKAGES_DIR / package / "tests" / "conftest.py"
    name = f"_shared_{package}_conftest"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"Could not load shared test module from {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_malenter_conftest = _load_sibling_conftest("malenter")
database_url = _malenter_conftest.database_url
second_database_url = _malenter_conftest.second_database_url
cli_database_env = _malenter_conftest.cli_database_env

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}:\d{2}(?:\.\d+)?$")
_DT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

_TABLE_RENAMES: tuple[tuple[str, str], ...] = (
    ("core.area_relation", "core_area_relation"),
    ("core.area", "core_area"),
    ("core.source", "core_source"),
    ("termine.source_record", "termine_source_record"),
    ("termine.event_record", "termine_event_record"),
    ("termine.occurrence", "termine_occurrence"),
    ("termine.organiser", "termine_organiser"),
    ("termine.place", "termine_place"),
    ("termine.event", "termine_event"),
    ("termine.run", "termine_run"),
)


def _translate_sql(query: str) -> str:
    """Translate ``termine``/``core.source`` PostgreSQL SQL to SQLite 3 syntax."""
    sql = query
    # Handle core.source UPSERT WHERE (...) IS DISTINCT FROM (...) for SQLite.
    if "ON CONFLICT (id) DO UPDATE" in sql and "IS DISTINCT FROM" in sql:
        sql = sql.split("WHERE (", 1)[0]
    for pg_name, sq_name in _TABLE_RENAMES:
        sql = sql.replace(pg_name, sq_name)
    sql = re.sub(r"\bIS\s+NOT\s+DISTINCT\s+FROM\b", "IS", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bIS\s+DISTINCT\s+FROM\b", "IS NOT", sql, flags=re.IGNORECASE)
    sql = re.sub(r"::(?:date|integer|text)\b", "", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bFOR\s+UPDATE\b", "", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\btrue\b", "1", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bfalse\b", "0", sql, flags=re.IGNORECASE)
    sql = sql.replace("%s", "?")
    return sql


def _bind_value(val: Any) -> Any:
    if isinstance(val, Jsonb):
        return json.dumps(val.obj, ensure_ascii=False, sort_keys=True)
    if isinstance(val, uuid.UUID):
        return str(val)
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, time):
        return val.isoformat()
    if isinstance(val, list):
        return json.dumps(val, ensure_ascii=False)
    if isinstance(val, bool):
        return int(val)
    return val


def _decode_cell(val: Any, col_name: str) -> Any:
    if val is None:
        return None
    if col_name in ("held", "leads", "read_by_model", "outside", "declared") and isinstance(
        val, int
    ):
        return bool(val)
    if col_name in ("starts", "changed_from") and isinstance(val, str):
        return json.loads(val)
    if col_name in ("corrected", "categories_text", "aliases", "tags") and isinstance(val, str):
        return json.loads(val)
    if col_name == "public_id" and isinstance(val, str) and _UUID_RE.fullmatch(val):
        return uuid.UUID(val)
    if isinstance(val, str):
        if _DT_RE.fullmatch(val):
            return datetime.fromisoformat(val)
        if _DATE_RE.fullmatch(val):
            return date.fromisoformat(val)
        if _TIME_RE.fullmatch(val):
            return time.fromisoformat(val)
    return val


class SqliteTermineDB:
    """In-memory SQLite 3 database executing ``termine`` SQL with transactions and constraints."""

    def __init__(self) -> None:
        self._conn = sqlite3.connect(":memory:", isolation_level=None)
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._sp = 0
        self.sql_log: list[str] = []
        self._conn.executescript(
            """
            CREATE TABLE core_area (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL,
                key_scheme TEXT NOT NULL,
                key TEXT NOT NULL,
                ars TEXT,
                name TEXT NOT NULL,
                valid_from TEXT,
                valid_to TEXT,
                geom TEXT
            );
            CREATE TABLE core_area_relation (
                parent_id INTEGER NOT NULL REFERENCES core_area(id),
                child_id INTEGER NOT NULL REFERENCES core_area(id),
                hierarchy TEXT NOT NULL,
                valid_from TEXT,
                valid_to TEXT
            );
            CREATE TABLE core_source (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                publisher TEXT NOT NULL,
                address TEXT NOT NULL,
                licence TEXT,
                terms TEXT
            );
            CREATE TABLE termine_run (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL REFERENCES core_source(id),
                fetched_at TEXT NOT NULL,
                state TEXT NOT NULL CHECK (
                    state IN ('ok', 'empty', 'unreadable', 'not_a_calendar', 'refused', 'unreachable')
                ),
                http_status INTEGER,
                records INTEGER NOT NULL,
                ahead INTEGER NOT NULL,
                held INTEGER NOT NULL,
                held_reason TEXT,
                raw_sha256 TEXT
            );
            CREATE TABLE termine_place (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                aliases TEXT NOT NULL,
                address TEXT,
                area_id INTEGER,
                outside INTEGER NOT NULL,
                geom TEXT,
                declared INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE termine_organiser (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (
                    kind IN ('public_body', 'club', 'church', 'party', 'business', 'other')
                ),
                website TEXT,
                organisation_id INTEGER
            );
            CREATE TABLE termine_source_record (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL REFERENCES core_source(id),
                key TEXT NOT NULL,
                title TEXT NOT NULL,
                location_text TEXT,
                url TEXT,
                starts TEXT NOT NULL,
                categories_text TEXT,
                status TEXT NOT NULL CHECK (
                    status IN ('confirmed', 'cancelled', 'tentative', 'unstated')
                ),
                licence TEXT,
                text TEXT,
                content_sha256 TEXT NOT NULL,
                first_seen_run_id INTEGER NOT NULL REFERENCES termine_run(id),
                last_seen_run_id INTEGER NOT NULL REFERENCES termine_run(id),
                missing_since TEXT,
                UNIQUE (source_id, key)
            );
            CREATE TABLE termine_event (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                public_id TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                summary TEXT,
                text TEXT,
                category TEXT NOT NULL,
                organiser_id INTEGER REFERENCES termine_organiser(id),
                place_id INTEGER REFERENCES termine_place(id),
                origin TEXT NOT NULL CHECK (
                    origin IN ('feed', 'page', 'submission', 'manual')
                ),
                read_by_model INTEGER NOT NULL,
                released_by TEXT NOT NULL CHECK (
                    released_by IN ('source', 'person', 'agent')
                ),
                council_meeting TEXT,
                corrected TEXT NOT NULL,
                licence TEXT,
                updated_at TEXT NOT NULL,
                text_updated_at TEXT,
                tags TEXT NOT NULL DEFAULT '[]',
                joined_into INTEGER REFERENCES termine_event(id),
                CHECK (joined_into IS NULL OR joined_into <> id)
            );
            CREATE TABLE termine_occurrence (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL REFERENCES termine_event(id),
                original_starts_on TEXT NOT NULL,
                original_start_time TEXT,
                starts_on TEXT NOT NULL,
                starts_at TEXT,
                ends_at TEXT,
                ends_on TEXT,
                place_id INTEGER REFERENCES termine_place(id),
                status TEXT NOT NULL CHECK (
                    status IN ('confirmed', 'tentative', 'cancelled', 'withdrawn')
                ),
                changed_at TEXT,
                changed_from TEXT,
                missing_since TEXT
            );
            CREATE UNIQUE INDEX uq_termine_occ_slot
                ON termine_occurrence (event_id, original_starts_on, COALESCE(original_start_time, ''));
            CREATE TABLE termine_event_record (
                event_id INTEGER NOT NULL REFERENCES termine_event(id),
                record_id INTEGER NOT NULL UNIQUE REFERENCES termine_source_record(id),
                leads INTEGER NOT NULL,
                matched_by TEXT NOT NULL CHECK (matched_by IN ('founder', 'rule', 'person')),
                PRIMARY KEY (event_id, record_id)
            );
            """
        )

    def cursor(self) -> SqliteTermineCursor:
        return SqliteTermineCursor(self)

    def execute(self, query: str, params: Sequence[Any] = ()) -> SqliteTermineCursor:
        return self.cursor().execute(query, params)

    @contextmanager
    def transaction(self) -> Any:
        self._sp += 1
        sp = f"sp_{self._sp}"
        self._conn.execute(f"SAVEPOINT {sp}")
        try:
            yield None
        except BaseException:
            self._conn.execute(f"ROLLBACK TO SAVEPOINT {sp}")
            self._conn.execute(f"RELEASE SAVEPOINT {sp}")
            raise
        else:
            self._conn.execute(f"RELEASE SAVEPOINT {sp}")

    def seed_area(
        self,
        *,
        level: str,
        key_scheme: str,
        key: str,
        name: str,
        ars: str | None = None,
    ) -> int:
        """Insert a row into ``core_area`` and return its generated id."""
        cur = self._conn.execute(
            """
            INSERT INTO core_area (level, key_scheme, key, ars, name)
            VALUES (?, ?, ?, ?, ?)
            RETURNING id
            """,
            (level, key_scheme, key, ars, name),
        )
        row = cur.fetchone()
        assert row is not None
        return int(row[0])

    def snapshot_tables(self) -> dict[str, list[tuple[Any, ...]]]:
        """Return raw rows of every ``termine_*`` table (excluding ``termine_run``)."""
        out: dict[str, list[tuple[Any, ...]]] = {}
        for tbl in (
            "termine_place",
            "termine_source_record",
            "termine_event",
            "termine_occurrence",
            "termine_event_record",
        ):
            out[tbl] = self._conn.execute(f"SELECT * FROM {tbl} ORDER BY 1").fetchall()
        return out

    def all_text_values(self) -> list[tuple[str, str, str]]:
        """Collect every non-null text/json value across every ``termine_*`` table."""
        found: list[tuple[str, str, str]] = []
        for tbl in (
            "termine_run",
            "termine_source_record",
            "termine_event",
            "termine_occurrence",
            "termine_event_record",
            "termine_place",
            "termine_organiser",
        ):
            cur = self._conn.execute(f"SELECT * FROM {tbl}")
            cols = [desc[0] for desc in cur.description]
            for row in cur.fetchall():
                for col, val in zip(cols, row, strict=True):
                    if isinstance(val, str):
                        found.append((tbl, col, val))
        return found


class SqliteTermineCursor:
    """psycopg-compatible cursor backed by :class:`SqliteTermineDB`."""

    def __init__(self, db: SqliteTermineDB) -> None:
        self._db = db
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> SqliteTermineCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, query: str, params: Sequence[Any] = ()) -> SqliteTermineCursor:
        compact = " ".join(query.split())
        self._db.sql_log.append(compact)
        if "pg_advisory_xact_lock" in compact:
            self._rows = []
            return self
        if "pg_try_advisory_lock" in compact or "pg_advisory_unlock" in compact:
            self._rows = [(True,)]
            return self
        if "WITH RECURSIVE ancestors" in compact and "core.area_relation" in compact:
            # Check for hierarchy cycles in Python on SQLite (PostgreSQL uses ARRAY/ANY).
            parent_id, _, hierarchy, child_id = params
            visited: set[int] = set()
            stack: list[tuple[int, list[int]]] = [(int(parent_id), [int(parent_id)])]
            found_path: list[int] | None = None
            while stack:
                cur_id, path = stack.pop()
                if cur_id == int(child_id):
                    found_path = path
                    break
                if cur_id in visited:
                    continue
                visited.add(cur_id)
                for (next_parent,) in self._db._conn.execute(
                    "SELECT parent_id FROM core_area_relation WHERE child_id = ? AND hierarchy = ?",
                    (cur_id, str(hierarchy)),
                ).fetchall():
                    if int(next_parent) not in path:
                        stack.append((int(next_parent), [*path, int(next_parent)]))
            self._rows = [(found_path,)] if found_path is not None else []
            return self
        sql = _translate_sql(query)
        bound = tuple(_bind_value(p) for p in params)
        cur = self._db._conn.execute(sql, bound)
        if cur.description is None:
            self._rows = []
        else:
            col_names = [desc[0] for desc in cur.description]
            self._rows = [
                tuple(_decode_cell(v, c) for v, c in zip(row, col_names, strict=True))
                for row in cur.fetchall()
            ]
        return self

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


@pytest.fixture
def make_termine_db() -> Callable[[], SqliteTermineDB]:
    """Return a factory creating fresh in-memory SQLite 3 ``termine`` databases."""
    return SqliteTermineDB


@pytest.fixture
def termine_helpers() -> Any:
    """Return synthetic Neubach source, record, reading and datetime builders."""
    from types import SimpleNamespace

    return SimpleNamespace(
        berlin_dt=berlin_dt,
        make_source=make_source,
        make_record=make_record,
        make_reading=make_reading,
    )


def make_source(
    source_id: str = "neubach_rat",
    *,
    name: str = "Gemeinde Neubach – Sitzungskalender",
    fmt: str = "ical",
    lane: str = "direct",
    rank: int = 2,
    default_category: str = "rathaus",
    public_original: bool = False,
    toml_path: Path | None = None,
) -> CalendarSource:
    """Build a valid synthetic :class:`CalendarSource` for invented municipality Neubach."""
    return CalendarSource(
        id=source_id,
        name=name,
        homepage="https://neubach.example/",
        format=fmt,  # type: ignore[arg-type]
        address=f"https://neubach.example/feeds/{source_id}",
        lane=lane,  # type: ignore[arg-type]
        every="6h",
        rank=rank,
        feeds=("alles", default_category),
        default_category=default_category,
        terms_info=SourceTerms(
            licence="none stated",
            read_on=date(2026, 12, 25),
            note="Synthetic test calendar for Neubach.",
        ),
        toml_path=toml_path or Path(f"instances/neubach/calendar/sources/{source_id}.toml"),
        release=SourceRelease(by="Tester", on=date(2026, 12, 25)),
        original=SourceOriginal(
            public=public_original,
            checked_by_hand_on=date(2026, 12, 25),
        ),
    )


def berlin_dt(
    year: int, month: int, day: int, hour: int, minute: int = 0, second: int = 0
) -> LocalDateTime:
    """Construct a :class:`LocalDateTime` anchored in ``Europe/Berlin``."""
    return LocalDateTime(
        at=datetime(year, month, day, hour, minute, second, tzinfo=BERLIN),
        zone="Europe/Berlin",
    )


def make_record(
    key: str,
    title: str,
    start: EventTime,
    *,
    event_key: str = "",
    end: EventTime | None = None,
    location_text: str | None = "Rathaus Neubach",
    url: str | None = "https://neubach.example/termin/1",
    categories_text: tuple[str, ...] = (),
    rule: str | None = None,
    dates: tuple[EventTime, ...] = (),
    exdates: tuple[EventTime, ...] = (),
    recurrence_id: EventTime | None = None,
    status: Status = "confirmed",
    licence: str | None = None,
) -> EventRecord:
    """Build an ``event_feeds.EventRecord`` with sensible defaults for tests."""
    return EventRecord(
        key=key,
        event_key=event_key or key,
        title=title,
        start=start,
        end=end,
        location_text=location_text,
        url=url,
        categories_text=categories_text,
        rule=rule,
        dates=dates,
        exdates=exdates,
        recurrence_id=recurrence_id,
        status=status,
        licence=licence,
    )


def make_reading(
    records: Sequence[EventRecord] = (),
    *,
    fetched_at: datetime | None = None,
    state: State = "ok",
    complete: bool = True,
    address: str = "https://neubach.example/feeds/cal.ics",
    sha256: str | None = "a" * 64,
) -> Reading:
    """Build an ``event_feeds.Reading`` for tests."""
    return Reading(
        fetched_at=fetched_at or datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        address=address,
        sha256=sha256 if state != "unreachable" else None,
        state=state,
        complete=complete,
        records=tuple(records),
        notes=(),
    )
