"""Unit tests for Alembic migration 0046 (published.wahlen_* completeness)."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest
import yaml

from malenter import db

pytestmark = pytest.mark.unit

NEW_PUBLISHED_TABLES = (
    "published.wahlen_direct_vote",
    "published.wahlen_direct_vote_option",
    "published.wahlen_direct_vote_result",
    "published.wahlen_direct_vote_count",
    "published.wahlen_direct_vote_rule",
    "published.wahlen_council_earlier",
    "published.wahlen_council_change",
    "published.wahlen_council_elsewhere",
    "published.wahlen_election_note",
)


def test_migration_0046_extends_published_wahlen_and_downgrades_cleanly(
    spec_tables_dir: Path,
) -> None:
    """Revision 0046 adds gap.contest, trailing comparability columns, and the nine published tables."""
    # Verify new columns come last in each altered spec/tables file.
    gap_cols = [
        c["name"]
        for c in yaml.safe_load((spec_tables_dir / "published.wahlen_gap.yaml").read_text("utf-8"))[
            "columns"
        ]
    ]
    assert gap_cols[-1] == "contest"

    elec_cols = [
        c["name"]
        for c in yaml.safe_load(
            (spec_tables_dir / "published.wahlen_election.yaml").read_text("utf-8")
        )["columns"]
    ]
    assert elec_cols[-4:] == [
        "places_unresolved_reason_de",
        "places_unresolved_reason_en",
        "references_reason_de",
        "references_reason_en",
    ]

    src_cols = [
        c["name"]
        for c in yaml.safe_load(
            (spec_tables_dir / "published.wahlen_source.yaml").read_text("utf-8")
        )["columns"]
    ]
    assert src_cols[-2:] == ["note_de", "note_en"]

    seat_cols = [
        c["name"]
        for c in yaml.safe_load(
            (spec_tables_dir / "published.wahlen_seat.yaml").read_text("utf-8")
        )["columns"]
    ]
    assert seat_cols[-1] == "source_url"

    ref_t_cols = [
        c["name"]
        for c in yaml.safe_load(
            (spec_tables_dir / "published.wahlen_reference_turnout.yaml").read_text("utf-8")
        )["columns"]
    ]
    assert ref_t_cols[-2:] == ["reason_de", "reason_en"]

    up_buf = io.StringIO()
    with contextlib.redirect_stdout(up_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0045:0046", sql=True)
    up_sql = up_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner;" in up_sql
    assert "ALTER TABLE published.wahlen_gap ADD COLUMN IF NOT EXISTS contest text" in up_sql
    for table in NEW_PUBLISHED_TABLES:
        assert f"CREATE TABLE {table} (" in up_sql
        assert up_sql.index("SET LOCAL ROLE malenter_owner;") < up_sql.index(
            f"CREATE TABLE {table} ("
        )
        assert up_sql.index(f"CREATE TABLE {table} (") < up_sql.rindex("RESET ROLE;")
    # Role malenter_api reads nothing internal: no CREATE TABLE outside published.*
    assert "CREATE TABLE wahlen." not in up_sql
    assert "CREATE TABLE core." not in up_sql
    # The default privileges of the owner decide who reads: the migration changes none of them.
    assert "GRANT " not in up_sql
    assert "REVOKE " not in up_sql

    down_buf = io.StringIO()
    with contextlib.redirect_stdout(down_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0046:0045", sql=True)
    down_sql = down_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner;" in down_sql
    for table in NEW_PUBLISHED_TABLES:
        assert f"DROP TABLE IF EXISTS {table};" in down_sql
    assert "ALTER TABLE published.wahlen_gap DROP COLUMN IF EXISTS contest;" in down_sql
    assert "ALTER TABLE published.wahlen_seat DROP COLUMN IF EXISTS source_url;" in down_sql
    assert "RESET ROLE;" in down_sql
