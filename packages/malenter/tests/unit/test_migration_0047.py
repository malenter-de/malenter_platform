"""Unit tests for Alembic migration 0047 (structured fields on wahlen note tables)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
from pathlib import Path
from typing import Any

import pytest
import yaml

from malenter import db

pytestmark = pytest.mark.unit

NEW_NOTE_COLUMNS = ["partner_area", "partner_number", "amount", "contest"]
MIGRATION_0047_PATH = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "malenter"
    / "migrations"
    / "versions"
    / "0047_add_wahlen_note_fields.py"
)


def _load_migration_0047() -> Any:
    spec = importlib.util.spec_from_file_location("migration_0047_test", MIGRATION_0047_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migration_0047_adds_structured_note_columns_and_downgrades_cleanly(
    spec_tables_dir: Path,
) -> None:
    """Revision 0047 adds nullable fact columns, constraints, comments, backfill and downgrade."""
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
    for table, prefix in (
        ("wahlen.note", "ck_wahlen_note"),
        ("wahlen.reference_note", "ck_wahlen_ref_note"),
    ):
        for col in NEW_NOTE_COLUMNS:
            assert f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} " in up_sql
            assert f"COMMENT ON COLUMN {table}.{col} IS " in up_sql
        for ck in ("partner_area", "partner_number", "contest"):
            assert f"CONSTRAINT {prefix}_{ck} CHECK" in up_sql
    # Backfill statements populate pre-0047 rows of the three interpreted note codes.
    assert "UPDATE wahlen.note" in up_sql
    assert "code = 'merged_ballot_box'" in up_sql
    assert "UPDATE wahlen.reference_note" in up_sql
    assert "code = 'ballots_voters_mismatch'" in up_sql
    assert "code = 'municipality_level_mixed_postal'" in up_sql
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


def test_migration_0047_backfill_extracts_pre_0047_note_fields() -> None:
    """Revision 0047 backfill extracts partner, amount and contest from pre-0047 messages."""
    mod = _load_migration_0047()
    backfill = mod.backfill_note_fields_from_message

    assert backfill(
        "merged_ballot_box",
        "Ballot box 001 (code 12) was counted in 002 (990770042042)",
    ) == ("990770042042", "002", None, None)
    assert backfill(
        "merged_ballot_box",
        "Ballot box 001 (code 12) was counted elsewhere",
    ) == (None, None, None, None)
    assert backfill(
        "merged_ballot_box",
        "Polling district 001 (990770042042) was counted in 002 / 990770042042",
    ) == ("990770042042", "002", None, None)
    assert backfill(
        "merged_ballot_box",
        "Polling district 001 (990770042042) was counted in 002",
    ) == (None, "002", None, None)
    assert backfill(
        "ballots_voters_mismatch",
        "Invalid (10) + valid (10) = 20 differs from voters (100) by -80 (first_vote)",
    ) == (None, None, -80, "first_vote")
    assert backfill(
        "ballots_voters_mismatch",
        "Invalid (5) + valid (100) = 105 differs from voters (100) by +5 (second_vote)",
    ) == (None, None, 5, "second_vote")
    assert backfill(
        "municipality_level_mixed_postal",
        "Municipality-level first_vote table mixes postal-included and separate rows; "
        "ballot_box and postal totals omitted",
    ) == (None, None, None, "first_vote")
