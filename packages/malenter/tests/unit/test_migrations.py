"""Unit tests for the Alembic migration environment in ``malenter.migrations.env``."""

from __future__ import annotations

from types import TracebackType
from typing import Any

import pytest
import sqlalchemy
from alembic.runtime.environment import EnvironmentContext
from sqlalchemy.dialects import postgresql

from malenter import db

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
