"""Unit tests for Alembic migration 0047 (structured fields on wahlen note tables)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import re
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


def _render_sql(direction: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        if direction == "up":
            db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0046:0047", sql=True)
        else:
            db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0047:0046", sql=True)
    return buf.getvalue()


def test_migration_0047_adds_structured_note_columns_and_downgrades_cleanly(
    spec_tables_dir: Path,
) -> None:
    """Revision 0047 adds nullable fact columns, constraints, comments and downgrades cleanly."""
    for table_file in ("wahlen.note.yaml", "wahlen.reference_note.yaml"):
        cols = [
            c["name"]
            for c in yaml.safe_load((spec_tables_dir / table_file).read_text("utf-8"))["columns"]
        ]
        assert cols[-4:] == NEW_NOTE_COLUMNS

    up_sql = _render_sql("up")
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
    assert "GRANT " not in up_sql
    assert "REVOKE " not in up_sql
    assert "RESET ROLE;" in up_sql

    down_sql = _render_sql("down")
    assert "SET LOCAL ROLE malenter_owner;" in down_sql
    for table in ("wahlen.note", "wahlen.reference_note"):
        for col in NEW_NOTE_COLUMNS:
            assert f"ALTER TABLE {table} DROP COLUMN IF EXISTS {col};" in down_sql
    assert "RESET ROLE;" in down_sql


def test_migration_0047_has_no_python_backfill_copy_and_pins_every_sql_assignment() -> None:
    """Revision 0047 carries SQL only (no Python copy) and every UPDATE assigns the exact regex group."""
    mod = _load_migration_0047()
    assert not hasattr(mod, "backfill_note_fields_from_message"), (
        "Migration 0047 must not keep a parallel Python copy of its SQL backfill"
    )

    up_sql = _render_sql("up")
    updates = [" ".join(stmt.split()) for stmt in up_sql.split(";") if "UPDATE wahlen." in stmt]
    assert len(updates) == 6, f"Expected 6 backfill UPDATE statements, found {len(updates)}"

    # 1. wahlen.note merged_ballot_box (federal format): m[1] -> partner_number, m[2] -> partner_area
    fed_stmt = next(s for s in updates if "Ballot box " in s)
    assert fed_stmt.startswith("UPDATE wahlen.note SET ")
    assert "code = 'merged_ballot_box'" in fed_stmt
    assert "partner_number = parsed.m[1]" in fed_stmt
    assert "partner_area = parsed.m[2]" in fed_stmt
    assert "lower(parsed.m[1]) <> 'elsewhere'" in fed_stmt
    fed_pat_m = re.search(r"regexp_match\(btrim\(message\), '([^']+)'\)", fed_stmt)
    assert fed_pat_m is not None
    fed_re = re.compile(fed_pat_m.group(1))
    m_plain = fed_re.fullmatch("Ballot box 001 (code 12) was counted in 002 (990770042042)")
    assert m_plain is not None and m_plain.group(1) == "002" and m_plain.group(2) == "990770042042"
    m_sep = fed_re.fullmatch("Ballot box 001 (code 12) was counted in 002/1 (990770042042)")
    assert m_sep is not None and m_sep.group(1) == "002/1" and m_sep.group(2) == "990770042042"
    assert fed_re.fullmatch("Ballot box 001 (code 12) was counted elsewhere") is None

    # 2. wahlen.note merged_ballot_box (wahlen-sh format):
    #    - "<unit> / <ags>" -> partner_number=m[1], partner_area=m[3]
    #    - lone "<ags>" (8-14 digits) -> partner_number stays NULL, partner_area=m[1]
    #    - lone "<unit>" -> partner_number=m[1], partner_area stays NULL
    wsh_stmt = next(s for s in updates if "Polling district " in s)
    assert wsh_stmt.startswith("UPDATE wahlen.note SET ")
    assert "code = 'merged_ballot_box'" in wsh_stmt
    assert "lower(parsed.m[1]) <> 'elsewhere'" in wsh_stmt
    assert (
        "partner_number = CASE WHEN parsed.m[3] IS NULL AND parsed.m[1] ~ '^[0-9]{8,14}$' "
        "THEN wahlen.note.partner_number ELSE parsed.m[1] END"
    ) in wsh_stmt
    assert (
        "partner_area = COALESCE(wahlen.note.partner_area, CASE "
        "WHEN parsed.m[3] IS NOT NULL THEN parsed.m[3] "
        "WHEN parsed.m[1] ~ '^[0-9]{8,14}$' THEN parsed.m[1] "
        "ELSE NULL END)"
    ) in wsh_stmt
    wsh_pat_m = re.search(r"regexp_match\(btrim\(message\), '([^']+)'\)", wsh_stmt)
    assert wsh_pat_m is not None
    wsh_re = re.compile(wsh_pat_m.group(1))
    area_key_re = re.compile(r"^[0-9]{8,14}$")

    def _apply_wsh_sql(message: str) -> tuple[str | None, str | None]:
        match = wsh_re.search(message.strip())
        if match is None or match.group(1).lower() == "elsewhere":
            return None, None
        m1, m3 = match.group(1), match.group(3)
        if m3 is not None:
            return m3, m1
        if area_key_re.fullmatch(m1):
            return m1, None
        return None, m1

    assert _apply_wsh_sql(
        "Polling district 001 (990770042042) was counted in 002-1 / 990770042042"
    ) == ("990770042042", "002-1")
    assert _apply_wsh_sql("Polling district 001 (990770042042) was counted in 003/2") == (
        None,
        "003/2",
    )
    assert _apply_wsh_sql("Polling district 001 (99077042) was counted in 99077043") == (
        "99077043",
        None,
    )
    assert _apply_wsh_sql("Polling district 001 (99077042) was counted elsewhere") == (None, None)

    # 3 & 4. ballots_voters_mismatch and municipality_level_mixed_postal on BOTH tables
    for table in ("wahlen.note", "wahlen.reference_note"):
        mm_stmt = next(
            s
            for s in updates
            if s.startswith(f"UPDATE {table} SET ") and "code = 'ballots_voters_mismatch'" in s
        )
        amt_m = re.search(
            r"amount = COALESCE\(amount, CAST\(\(regexp_match\(btrim\(message\), '([^']+)'\)\)\[1\] AS integer\)\)",
            mm_stmt,
        )
        assert amt_m is not None, f"{table}: amount assignment drifted: {mm_stmt}"
        amt_re = re.compile(amt_m.group(1))
        m_neg = amt_re.search(
            "Invalid (10) + valid (10) = 20 differs from voters (100) by -80 (first_vote)"
        )
        assert m_neg is not None and int(m_neg.group(1)) == -80
        m_pos = amt_re.search(
            "Invalid (5) + valid (100) = 105 differs from voters (100) by +5 (second_vote)"
        )
        assert m_pos is not None and int(m_pos.group(1)) == 5

        ct_m = re.search(
            r"contest = COALESCE\(contest, \(regexp_match\(btrim\(message\), '([^']+)'\)\)\[1\]\)",
            mm_stmt,
        )
        assert ct_m is not None, f"{table}: contest assignment drifted: {mm_stmt}"
        ct_re = re.compile(ct_m.group(1))
        m_ct = ct_re.search(
            "Invalid (10) + valid (10) = 20 differs from voters (100) by -80 (first_vote)"
        )
        assert m_ct is not None and m_ct.group(1) == "first_vote"

        mx_stmt = next(
            s
            for s in updates
            if s.startswith(f"UPDATE {table} SET ")
            and "code = 'municipality_level_mixed_postal'" in s
        )
        mx_m = re.search(
            r"SET contest = \(regexp_match\(btrim\(message\), '([^']+)'\)\)\[1\]",
            mx_stmt,
        )
        assert mx_m is not None, f"{table}: mixed_postal contest assignment drifted: {mx_stmt}"
        mx_re = re.compile(mx_m.group(1))
        m_mx = mx_re.search(
            "Municipality-level first_vote table mixes postal-included and separate rows; "
            "ballot_box and postal totals omitted"
        )
        assert m_mx is not None and m_mx.group(1) == "first_vote"
