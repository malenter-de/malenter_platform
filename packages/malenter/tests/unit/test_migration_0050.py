"""Unit tests for Alembic migration 0050 (``published.wahlen_election_note.kind`` and load comments)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest
import yaml

from malenter import db

pytestmark = pytest.mark.unit

MIGRATION_0050_PATH = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "malenter"
    / "migrations"
    / "versions"
    / "0050_add_wahlen_election_note_kind.py"
)


def _load_migration_0050() -> Any:
    spec = importlib.util.spec_from_file_location("migration_0050_test", MIGRATION_0050_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _render_sql(direction: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        if direction == "up":
            db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0049:0050", sql=True)
        else:
            db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0050:0049", sql=True)
    return buf.getvalue()


def test_migration_0050_adds_note_kind_last_and_updates_load_comments(
    spec_tables_dir: Path,
) -> None:
    """Revision 0050 adds nullable ``kind`` last on ``wahlen_election_note`` and updates load comments."""
    note_spec = yaml.safe_load(
        (spec_tables_dir / "published.wahlen_election_note.yaml").read_text("utf-8")
    )
    cols = note_spec["columns"]
    assert [c["name"] for c in cols] == [
        "release_id",
        "ars",
        "election_slug",
        "position",
        "note_de",
        "note_en",
        "kind",
    ]
    kind_col = cols[-1]
    assert kind_col["nullable"] is True
    assert kind_col["codes"] == ["reading", "valid_votes_summed", "provenance"]
    assert "0050" in kind_col["description"]

    load_spec = yaml.safe_load((spec_tables_dir / "wahlen.load.yaml").read_text("utf-8"))
    load_cols = {c["name"]: c["description"] for c in load_spec["columns"]}
    for col_name in ("source_title", "official_url"):
        desc = " ".join(load_cols[col_name].split())
        assert "shared source catalogue" in desc
        assert "declared by this municipality in `elections/sources.toml`" not in desc

    up_sql = _render_sql("up")
    assert "SET LOCAL ROLE malenter_owner;" in up_sql
    assert (
        "ALTER TABLE published.wahlen_election_note ADD COLUMN IF NOT EXISTS kind text;" in up_sql
    )
    assert "ADD CONSTRAINT ck_pub_wahlen_enote_kind CHECK (" in up_sql
    assert "COMMENT ON COLUMN published.wahlen_election_note.kind IS" in up_sql
    assert "COMMENT ON COLUMN wahlen.load.source_title IS" in up_sql
    assert "COMMENT ON COLUMN wahlen.load.official_url IS" in up_sql
    assert "GRANT " not in up_sql
    assert "REVOKE " not in up_sql
    assert up_sql.index("SET LOCAL ROLE malenter_owner;") < up_sql.index("ADD COLUMN IF NOT EXISTS")
    assert up_sql.index("COMMENT ON COLUMN wahlen.load.official_url IS") < up_sql.rindex(
        "RESET ROLE;"
    )

    down_sql = _render_sql("down")
    assert "SET LOCAL ROLE malenter_owner;" in down_sql
    assert "DROP CONSTRAINT IF EXISTS ck_pub_wahlen_enote_kind;" in down_sql
    assert "DROP COLUMN IF EXISTS kind;" in down_sql
    assert "declared by this municipality in `elections/sources.toml`" in down_sql
    assert "RESET ROLE;" in down_sql


def test_migration_0050_check_constraint_allows_null_and_declared_kinds_only() -> None:
    """Execute 0050's actual CHECK expression in SQLite to verify NULL + closed list."""
    mod = _load_migration_0050()
    check_expr = None
    for stmt in mod.UPGRADE_STATEMENTS:
        m = re.search(r"ADD CONSTRAINT ck_pub_wahlen_enote_kind CHECK \((.+)\)$", stmt)
        if m:
            check_expr = m.group(1)
            break
    assert check_expr is not None, "ck_pub_wahlen_enote_kind CHECK not found in 0050"

    con = sqlite3.connect(":memory:")
    con.execute(f"CREATE TABLE enote (id integer primary key, kind text, CHECK ({check_expr}))")
    for idx, val in enumerate((None, "reading", "valid_votes_summed", "provenance"), start=1):
        con.execute("INSERT INTO enote (id, kind) VALUES (?, ?)", (idx, val))
    for bad in ("", "other", "footnote", "READING"):
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("INSERT INTO enote (id, kind) VALUES (99, ?)", (bad,))
    con.close()
