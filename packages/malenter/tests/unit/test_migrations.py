"""Unit tests for the Alembic migration environment in ``malenter.migrations.env``."""

from __future__ import annotations

import importlib.util
import inspect
import subprocess
import time
from pathlib import Path
from types import TracebackType
from typing import Any

import psycopg
import pytest
import sqlalchemy
from alembic.runtime.environment import EnvironmentContext
from sqlalchemy.dialects import postgresql

from malenter import config, db

FAKE_URL = "postgresql://user:pass@127.0.0.1:5433/malenter"
EXPECTED_CLUSTER_ROLES = (
    "malenter_owner",
    "malenter_loader",
    "malenter_release",
    "malenter_api",
)


class _RecordingTransaction:
    def __init__(self, events: list[tuple[str, Any]]) -> None:
        self._events = events

    def __enter__(self) -> _RecordingTransaction:
        self._events.append(("begin", None))
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._events.append(("tx_exit", exc_type is None))

    def commit(self) -> None:
        self._events.append(("tx_commit", None))

    def rollback(self) -> None:
        self._events.append(("tx_rollback", None))


class _RecordingConnection:
    def __init__(self, events: list[tuple[str, Any]]) -> None:
        self.dialect = postgresql.dialect()
        self._events = events
        self._tx: _RecordingTransaction | None = None

    def __enter__(self) -> _RecordingConnection:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    def in_transaction(self) -> bool:
        return self._tx is not None

    def get_transaction(self) -> _RecordingTransaction | None:
        return self._tx

    def begin(self) -> _RecordingTransaction:
        self._tx = _RecordingTransaction(self._events)
        return self._tx

    def execute(self, statement: Any, *_args: Any, **_kwargs: Any) -> None:
        if self._tx is None:
            self._tx = _RecordingTransaction(self._events)
        self._events.append(("execute", str(statement)))

    def commit(self) -> None:
        self._tx = None
        self._events.append(("commit", None))

    def rollback(self) -> None:
        self._tx = None
        self._events.append(("rollback", None))


class _RecordingEngine:
    def __init__(self, events: list[tuple[str, Any]]) -> None:
        self._events = events
        self.disposed = False

    def connect(self) -> _RecordingConnection:
        return _RecordingConnection(self._events)

    def dispose(self) -> None:
        self.disposed = True


def _patch_online_env(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[tuple[str, Any]], _RecordingEngine]:
    events: list[tuple[str, Any]] = []
    engine = _RecordingEngine(events)

    def _fake_create_engine(*_args: Any, **_kwargs: Any) -> _RecordingEngine:
        return engine

    def _fake_run_migrations(self: EnvironmentContext, **_kwargs: Any) -> None:
        events.append(("run_migrations", None))

    monkeypatch.setattr(sqlalchemy, "create_engine", _fake_create_engine)
    monkeypatch.setattr(EnvironmentContext, "run_migrations", _fake_run_migrations)
    return events, engine


@pytest.mark.unit
def test_online_upgrade_ensures_platform_roles_race_safely_before_running_migrations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Online ``upgrade`` pre-creates cluster roles with a race guard before ``0001`` runs."""
    events, engine = _patch_online_env(monkeypatch)

    db.upgrade(FAKE_URL, "head")

    assert engine.disposed
    run_idx = [i for i, (kind, _) in enumerate(events) if kind == "run_migrations"]
    assert len(run_idx) == 1
    before_migrations = events[: run_idx[0]]

    sql_before = [payload for kind, payload in before_migrations if kind == "execute"]
    assert sql_before, "online upgrade must ensure cluster-wide roles before running migrations"

    combined = "\n".join(sql_before)
    for role in EXPECTED_CLUSTER_ROLES:
        assert f"CREATE ROLE {role} NOLOGIN" in combined, (
            f"missing race-safe CREATE ROLE for {role}"
        )
    assert "duplicate_object" in combined
    assert "unique_violation" in combined

    # Roles must be committed in their own transaction before the migration transaction starts.
    commit_indices = [i for i, (kind, _) in enumerate(before_migrations) if kind == "commit"]
    last_exec_idx = max(i for i, (kind, _) in enumerate(before_migrations) if kind == "execute")
    assert any(idx > last_exec_idx for idx in commit_indices), (
        "pre-created roles must be committed before context.run_migrations() starts"
    )


@pytest.mark.unit
def test_online_downgrade_and_current_do_not_create_roles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Online ``downgrade`` and ``current`` must not issue ``CREATE ROLE`` statements."""
    events_down, _ = _patch_online_env(monkeypatch)
    db.downgrade(FAKE_URL, "base")
    assert not any(kind == "execute" and "CREATE ROLE" in payload for kind, payload in events_down)

    events_cur, _ = _patch_online_env(monkeypatch)
    db.current(FAKE_URL)
    assert not any(kind == "execute" and "CREATE ROLE" in payload for kind, payload in events_cur)


@pytest.mark.unit
def test_concurrent_migrations_system_test_uses_isolated_subprocesses_and_drops_roles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The concurrency system test must spawn two subprocesses rather than sharing Alembic's context."""
    db_test_path = Path(__file__).resolve().parents[1] / "system" / "test_database.py"
    spec = importlib.util.spec_from_file_location("_test_database_probe", db_test_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    url_a = "postgresql://user:pass@127.0.0.1:5433/malenter_test_a"
    url_b = "postgresql://user:pass@127.0.0.1:5433/malenter_test_b"

    in_process_engines: list[str] = []
    psycopg_queries: list[str] = []
    popen_calls: list[tuple[list[str], dict[str, str]]] = []
    lifecycle: list[tuple[str, str]] = []

    def _slow_create_engine(url: str, *_args: Any, **_kwargs: Any) -> _RecordingEngine:
        in_process_engines.append(url)
        return _RecordingEngine([])

    def _slow_run_migrations(self: EnvironmentContext, **_kwargs: Any) -> None:
        time.sleep(0.05)

    class _FakeCursor:
        def __init__(self, query: str) -> None:
            self._query = query

        def fetchone(self) -> tuple[Any, ...]:
            if "to_regclass('core.area')" in self._query:
                return ("core.area",)
            return (1,)

        def fetchall(self) -> list[tuple[Any, ...]]:
            if "pg_roles" in self._query:
                return [(role, False) for role in EXPECTED_CLUSTER_ROLES]
            return []

    class _FakePsycopgConn:
        def __enter__(self) -> _FakePsycopgConn:
            return self

        def __exit__(
            self,
            exc_type: type[BaseException] | None,
            exc: BaseException | None,
            tb: TracebackType | None,
        ) -> None:
            return None

        def execute(self, query: Any, *_args: Any, **_kwargs: Any) -> _FakeCursor:
            text_q = str(query)
            psycopg_queries.append(text_q)
            return _FakeCursor(text_q)

    class _FakePopen:
        def __init__(self, args: list[str], **kwargs: Any) -> None:
            env = dict(kwargs.get("env") or {})
            popen_calls.append((list(args), env))
            self._url = env.get(config.DATABASE_URL_ENV, "")
            lifecycle.append(("spawn", self._url))
            self.returncode = 0

        def communicate(self, timeout: float | None = None) -> tuple[str, str]:
            lifecycle.append(("wait", self._url))
            return ("", "")

    monkeypatch.setattr(sqlalchemy, "create_engine", _slow_create_engine)
    monkeypatch.setattr(EnvironmentContext, "run_migrations", _slow_run_migrations)
    monkeypatch.setattr(psycopg, "connect", lambda *_a, **_kw: _FakePsycopgConn())
    monkeypatch.setattr(subprocess, "Popen", _FakePopen)

    fn = mod.test_concurrent_first_migrations_do_not_collide
    params = list(inspect.signature(fn).parameters)
    if params == ["cli_database_env", "second_database_url"]:
        fn({config.DATABASE_URL_ENV: url_a}, url_b)
    else:
        fn(url_a, url_b)

    assert in_process_engines == [], (
        "Concurrency test must not run overlapping Alembic upgrades in-process"
    )
    assert len(popen_calls) == 2, f"Expected two subprocesses, got {len(popen_calls)}"
    assert [kind for kind, _ in lifecycle[:2]] == ["spawn", "spawn"], (
        f"Both subprocesses must start before waiting on either: {lifecycle}"
    )
    spawned_urls = {env.get(config.DATABASE_URL_ENV) for _, env in popen_calls}
    assert spawned_urls == {url_a, url_b}
    for argv, _ in popen_calls:
        assert argv[-4:] == ["-m", "malenter", "db", "upgrade"]

    drop_sql = "\n".join(q for q in psycopg_queries if "DROP ROLE" in q.upper())
    assert drop_sql, "Concurrency test must drop the cluster roles first when unreferenced"
    for role in EXPECTED_CLUSTER_ROLES:
        assert role in drop_sql


@pytest.mark.unit
def test_migration_revision_ids_are_unique_with_single_head() -> None:
    """Every Alembic migration file carries a unique revision ID forming a single linear head."""
    import ast

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    versions_dir = (
        Path(__file__).resolve().parents[2] / "src" / "malenter" / "migrations" / "versions"
    )
    revision_files: dict[str, list[str]] = {}
    for path in sorted(versions_dir.glob("*.py")):
        if path.name == "__init__.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rev_value: str | None = None
        for node in tree.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id == "revision" and isinstance(node.value, ast.Constant):
                    rev_value = str(node.value.value)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Name)
                        and target.id == "revision"
                        and isinstance(node.value, ast.Constant)
                    ):
                        rev_value = str(node.value.value)
        assert rev_value is not None, f"Missing revision constant in {path.name}"
        revision_files.setdefault(rev_value, []).append(path.name)

    duplicates = {rev: files for rev, files in revision_files.items() if len(files) > 1}
    assert not duplicates, f"Duplicate Alembic revision IDs: {duplicates}"

    cfg = Config()
    cfg.set_main_option("script_location", str(versions_dir.parent))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1, f"Expected a single Alembic head, got {heads}"
