"""Unit tests verifying ``published.source`` writes across datasets, including ``haushalt``."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.instance import load_instance as load_budget_instance
from haushalt.release import release as release_budget
from malenter.release import (
    ReleaseError,
    SourceRow,
    insert_release_sources,
    insert_release_sources_for_documents,
)

pytestmark = pytest.mark.unit


def _create_budget_instance(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "instance.toml").write_text(
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n\n'
            "[area]\n"
            'ars = "999990000000"\n'
            'name = "Musterstadt"\n'
            'level = "municipality"\n\n'
            "[framework]\n"
            'key_levels = ["Produktgruppe", "Produkt"]\n\n'
            "[project]\n"
            'name = "Musterstadt Open Data"\n'
        ),
        encoding="utf-8",
    )
    return root


def test_budget_release_writes_published_source_for_released_documents(tmp_path: Path) -> None:
    """Budget ``release()`` copies sources of released documents into ``published.source`` (M1)."""
    instance = load_budget_instance(_create_budget_instance(tmp_path / "instance"))
    fetched = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    released = datetime(2026, 12, 17, 13, 0, tzinfo=UTC)
    sha = "a" * 64

    class _FakeCur:
        def __init__(self, *, passing: bool) -> None:
            self.passing = passing
            self.source_inserts: list[tuple[str, Any]] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            if q.startswith("INSERT INTO core.release"):
                self._one = (3,)
            elif q.startswith("INSERT INTO published.source"):
                self.source_inserts.append((q, params))
            elif q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("CC-BY-4.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "DISTINCT ON (pt.statement" in q:
                self._all = []  # no budget-portal answers are loaded
            elif "FROM haushalt.current_load" in q:
                self._all = (
                    [
                        (
                            10,
                            42,
                            1,
                            2026,
                            "budget_plan",
                            "Plan 2026",
                            "https://example.invalid/2026.pdf",
                            sha,
                            5,
                            fetched,
                        )
                    ]
                    if self.passing
                    else []
                )
            elif "FROM haushalt.unit" in q:
                self._all = [(1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamt", None)]
            elif "FROM haushalt.plan_table" in q:
                self._all = [(100, 1, "result", 1, "exact", None)]
            elif "FROM haushalt.line" in q:
                self._all = [
                    (100, 10, "plan", 2026, 500),
                    (100, 18, "plan", 2026, 400),
                    (100, 26, "plan", 2026, 100),
                ]
            elif "FROM core.release" in q or "FROM haushalt.tax_overview" in q:
                self._all = []
            return self

        def executemany(self, _query: str, _params: Any) -> None:
            return None

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def __init__(self, *, passing: bool) -> None:
            self.cur = _FakeCur(passing=passing)

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCur:
            return self.cur

    ok_conn: Any = _FakeConn(passing=True)
    res = release_budget(
        ok_conn,
        instance,
        released_by="releaser",
        released_at=released,
        corrections=(),
    )
    assert res.released is True
    assert res.release_id == 3
    assert len(ok_conn.cur.source_inserts) == 1
    sql_text, params = ok_conn.cur.source_inserts[0]
    assert "FROM core.document" in sql_text
    assert "JOIN core.source" in sql_text
    assert params == (3, [42])

    empty_conn: Any = _FakeConn(passing=False)
    empty_res = release_budget(
        empty_conn,
        instance,
        released_by="releaser",
        released_at=released,
        corrections=(),
    )
    assert empty_res.released is False
    assert empty_conn.cur.source_inserts == []


def test_insert_release_sources_rejects_conflicting_duplicate_and_skips_empty() -> None:
    """Conflicting duplicate ``source_id`` raises ``ReleaseError``; empty inputs execute nothing."""

    class _StrictCur:
        def __init__(self) -> None:
            self.called = False

        def execute(self, _query: str, _params: Any = None) -> _StrictCur:
            self.called = True
            return self

        def executemany(self, _query: str, _params: Any) -> None:
            self.called = True

    cur: Any = _StrictCur()
    insert_release_sources(cur, 1, [])
    insert_release_sources_for_documents(cur, 1, [])
    assert cur.called is False

    src_1 = SourceRow(
        source_id="src_a",
        title="Title 1",
        publisher="Publisher",
        address="https://example.invalid",
        licence=None,
    )
    src_2 = SourceRow(
        source_id="src_a",
        title="Title 2",
        publisher="Publisher",
        address="https://example.invalid",
        licence=None,
    )
    with pytest.raises(ReleaseError, match=r"src_a"):
        insert_release_sources(cur, 1, [src_1, src_2])
    assert cur.called is False
