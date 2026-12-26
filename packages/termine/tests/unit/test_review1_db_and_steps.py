"""Regression tests reproducing review_1 findings C1, C2, M6 and L4."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
from psycopg.pq import TransactionStatus

from malenter.release import require_idle_connection
from termine.answers import load_release
from termine.config import FetchSettings
from termine.round import (
    STEP_EXIT_CODES,
    RoundLockError,
    RoundStepError,
    run_round,
)

from .._http_test_server import LocalHttpServer, MockResponse, create_test_certs
from .._round_fixtures import (
    FakeReleaseStore,
    enable_worker_without_bwrap_if_needed,
    make_ics_body,
    write_round_instance,
)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


class _TxTrackingCursor:
    def __init__(self, parent: _TxTrackingConn, inner: Any) -> None:
        self._parent = parent
        self._inner = inner

    def __enter__(self) -> _TxTrackingCursor:
        self._inner.__enter__()
        return self

    def __exit__(self, *exc: object) -> None:
        self._inner.__exit__(*exc)

    def execute(self, query: str, params: Any = ()) -> _TxTrackingCursor:
        self._parent._mark_intrans()
        compact = " ".join(query.split())
        if "pg_try_advisory_lock" in compact:
            key = int(params[0])
            if key in self._parent._shared_locks and key not in self._parent._owned_locks:
                self._override_rows = [(False,)]
            else:
                self._parent._shared_locks.add(key)
                self._parent._owned_locks.add(key)
                self._override_rows = [(True,)]
            return self
        if "pg_advisory_unlock" in compact:
            key = int(params[0])
            self._parent._owned_locks.discard(key)
            self._parent._shared_locks.discard(key)
            self._override_rows = [(True,)]
            return self
        self._override_rows = None
        sql = query.replace("published.release", "published_release")
        self._inner.execute(sql, params)
        return self

    def fetchone(self) -> Any:
        if self._override_rows is not None:
            return self._override_rows[0] if self._override_rows else None
        return self._inner.fetchone()

    def fetchall(self) -> list[Any]:
        if self._override_rows is not None:
            return list(self._override_rows)
        return list(self._inner.fetchall())


class _TxTrackingConn:
    """Wraps SqliteTermineDB with psycopg's IDLE/INTRANS state machine and advisory locks."""

    def __init__(self, inner_db: Any, shared_locks: set[int] | None = None) -> None:
        self._db = inner_db
        self._shared_locks: set[int] = shared_locks if shared_locks is not None else set()
        self._owned_locks: set[int] = set()
        self._in_tx_ctx = False
        self.info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        self._db._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS published_release (
                release_id INTEGER PRIMARY KEY AUTOINCREMENT,
                dataset_id TEXT NOT NULL,
                label TEXT NOT NULL,
                released_at TEXT NOT NULL,
                licence TEXT NOT NULL,
                ars TEXT NOT NULL,
                area_name TEXT NOT NULL,
                note TEXT
            )
            """
        )

    def _mark_intrans(self) -> None:
        self.info.transaction_status = TransactionStatus.INTRANS

    def cursor(self) -> _TxTrackingCursor:
        return _TxTrackingCursor(self, self._db.cursor())

    def execute(self, query: str, params: Any = ()) -> _TxTrackingCursor:
        return self.cursor().execute(query, params)

    def commit(self) -> None:
        self.info.transaction_status = TransactionStatus.IDLE

    def rollback(self) -> None:
        self.info.transaction_status = TransactionStatus.IDLE

    @contextmanager
    def transaction(self) -> Any:
        prev = self._in_tx_ctx
        self._in_tx_ctx = True
        try:
            with self._db.transaction():
                yield None
        finally:
            self._in_tx_ctx = prev
            if not prev:
                self.info.transaction_status = TransactionStatus.IDLE


def test_c1_release_receives_idle_psycopg_connection(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C1: SELECTs before release() must not leave psycopg INTRANS when release() checks IDLE."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("C1 Termin")

    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as src_srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{src_srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        conn = _TxTrackingConn(make_termine_db())
        fake_store = FakeReleaseStore("https://kalender.neubach.example")

        def release_checking_idle(c: Any, *a: Any, **kw: Any) -> Any:
            require_idle_connection(c)
            return fake_store.do_release(c, *a, **kw)

        rep = run_round(
            conn,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "dry",
            as_of=datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
            fetch_verify=src_srv.client_ssl_context(),
            fetch_settings_override=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
            ),
            release_fn=release_checking_idle,
            latest_release_loader=fake_store.load_latest,
        )
        assert rep.release_created is not None


def test_c2_first_round_catches_problem_error_when_no_release_exists(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C2: a fresh database with zero published.release rows must succeed on its first round."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("C2 Termin")

    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as src_srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{src_srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        conn = _TxTrackingConn(make_termine_db())
        fake_store = FakeReleaseStore("https://kalender.neubach.example")

        def release_then_record(c: Any, *a: Any, **kw: Any) -> Any:
            require_idle_connection(c)
            res = fake_store.do_release(c, *a, **kw)
            # After release, make load_release return the fake snapshot on subsequent lookup.
            return res

        # Use real try_load_latest_release (via default loader) until first release exists.
        calls = {"n": 0}
        from termine._round_helpers import try_load_latest_release

        def real_then_fake_loader(c: Any, ars: str) -> Any:
            calls["n"] += 1
            if calls["n"] == 1:
                # Calls real load_release -> raises ProblemError("unknown_release") on empty table!
                return try_load_latest_release(c, ars=ars)
            return fake_store.load_latest(c, ars)

        # Verify real load_release itself raises ProblemError on the empty table.
        with pytest.raises(LookupError):
            load_release(conn, "latest", ars="990550028028")  # type: ignore[arg-type]
        conn.rollback()

        rep = run_round(
            conn,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "orig",
            dry_run=True,
            dry_run_out=tmp_path / "dry",
            as_of=datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
            fetch_verify=src_srv.client_ssl_context(),
            fetch_settings_override=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
            ),
            release_fn=release_then_record,
            latest_release_loader=real_then_fake_loader,
        )
        assert rep.release_created is not None


def test_m6_db_error_between_match_and_release_gets_named_step_exit_code(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M6: a database failure during release lookup/change check must raise RoundStepError, not exit 1."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("M6 Termin")

    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as src_srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{src_srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        conn = _TxTrackingConn(make_termine_db())

        def broken_loader(_c: Any, _ars: str) -> Any:
            raise psycopg.OperationalError("server closed the connection unexpectedly")

        with pytest.raises(RoundStepError) as exc_info:
            run_round(
                conn,  # type: ignore[arg-type]
                instance_dir=inst,
                state_dir=tmp_path / "state",
                originals_dir=tmp_path / "orig",
                dry_run=True,
                dry_run_out=tmp_path / "dry",
                as_of=datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
                fetch_verify=src_srv.client_ssl_context(),
                fetch_settings_override=FetchSettings(
                    user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
                ),
                latest_release_loader=broken_loader,
            )
        assert exc_info.value.step == "release"
        assert exc_info.value.exit_code == STEP_EXIT_CODES["release"]


def test_l4_two_rounds_with_different_state_dirs_on_one_database_collide(
    tmp_path: Path,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L4: a DB advisory lock keeps two rounds apart even when started with different --state-dir."""
    enable_worker_without_bwrap_if_needed(monkeypatch)
    certs = create_test_certs(tmp_path / "certs")
    body = make_ics_body("L4 Termin")

    with LocalHttpServer(lambda _r: MockResponse(200, body), certs=certs) as src_srv:
        inst = write_round_instance(
            tmp_path,
            parish_url=f"{src_srv.base_url}/parish.ics",
            portal_site="https://kalender.neubach.example",
        )
        shared_locks: set[int] = set()
        raw_db = make_termine_db()
        conn1 = _TxTrackingConn(raw_db, shared_locks=shared_locks)
        conn2 = _TxTrackingConn(raw_db, shared_locks=shared_locks)
        fake_store = FakeReleaseStore("https://kalender.neubach.example")
        second_blocked = {"raised": False}

        def release_with_concurrent_round(c: Any, *a: Any, **kw: Any) -> Any:
            # While Round 1 is inside release, Round 2 starts with a DIFFERENT state_dir!
            try:
                run_round(
                    conn2,  # type: ignore[arg-type]
                    instance_dir=inst,
                    state_dir=tmp_path / "state_other",
                    originals_dir=tmp_path / "orig_other",
                    dry_run=True,
                    dry_run_out=tmp_path / "dry_other",
                    as_of=datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
                    fetch_verify=src_srv.client_ssl_context(),
                    fetch_settings_override=FetchSettings(
                        user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
                    ),
                    release_fn=fake_store.do_release,
                    latest_release_loader=fake_store.load_latest,
                )
            except RoundLockError:
                second_blocked["raised"] = True
            return fake_store.do_release(c, *a, **kw)

        run_round(
            conn1,  # type: ignore[arg-type]
            instance_dir=inst,
            state_dir=tmp_path / "state_one",
            originals_dir=tmp_path / "orig_one",
            dry_run=True,
            dry_run_out=tmp_path / "dry_one",
            as_of=datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
            fetch_verify=src_srv.client_ssl_context(),
            fetch_settings_override=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)", delay_seconds=0.0
            ),
            release_fn=release_with_concurrent_round,
            latest_release_loader=fake_store.load_latest,
        )
        assert second_blocked["raised"] is True
