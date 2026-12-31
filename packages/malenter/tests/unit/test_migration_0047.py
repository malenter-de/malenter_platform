"""Unit tests for Alembic migration 0047 (structured fields on wahlen note tables)."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest
import yaml

from malenter import db

pytestmark = pytest.mark.unit

NEW_NOTE_COLUMNS = ["partner_area", "partner_number", "amount", "contest"]


def test_migration_0047_adds_structured_note_columns_and_downgrades_cleanly(
    spec_tables_dir: Path,
) -> None:
    """Revision 0047 adds nullable fact columns to wahlen.note and wahlen.reference_note."""
    for table_file in ("wahlen.note.yaml", "wahlen.reference_note.yaml"):
        cols = [
            c["name"]
            for c in yaml.safe_load((spec_tables_dir / table_file).read_text("utf-8"))["columns"]
        ]
        assert cols[-4:] == NEW_NOTE_COLUMNS

    up_buf = io.StringIO()
    with contextlib.redirect_stdout(up_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0046:0047", sql=True)
    up_sql = up_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner;" in up_sql
    for table in ("wahlen.note", "wahlen.reference_note"):
        for col in NEW_NOTE_COLUMNS:
            assert f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} " in up_sql
    assert "GRANT " not in up_sql
    assert "REVOKE " not in up_sql
    assert "RESET ROLE;" in up_sql

    down_buf = io.StringIO()
    with contextlib.redirect_stdout(down_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0047:0046", sql=True)
    down_sql = down_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner;" in down_sql
    for table in ("wahlen.note", "wahlen.reference_note"):
        for col in NEW_NOTE_COLUMNS:
            assert f"ALTER TABLE {table} DROP COLUMN IF EXISTS {col};" in down_sql
    assert "RESET ROLE;" in down_sql
