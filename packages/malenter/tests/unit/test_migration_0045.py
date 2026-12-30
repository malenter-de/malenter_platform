"""Unit tests for Alembic migration 0045 (wahlen reference ``unknown`` basis)."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest
import yaml

from malenter import db

pytestmark = pytest.mark.unit


def test_migration_0045_widens_and_narrows_reference_basis_constraints(
    spec_tables_dir: Path,
) -> None:
    """Revision 0045 allows basis='unknown' on all four reference tables matching spec/tables."""
    for fname in (
        "wahlen.reference_turnout.yaml",
        "wahlen.reference_vote.yaml",
        "published.wahlen_reference_turnout.yaml",
        "published.wahlen_reference.yaml",
    ):
        spec = yaml.safe_load((spec_tables_dir / fname).read_text("utf-8"))
        cols = {c["name"]: c for c in spec["columns"]}
        assert cols["basis"]["codes"] == ["all", "ballot_box", "postal", "unknown"], fname

    up_buf = io.StringIO()
    with contextlib.redirect_stdout(up_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0044:0045", sql=True)
    up_sql = up_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner;" in up_sql
    for cname in (
        "ck_wahlen_ref_turnout_basis",
        "ck_wahlen_ref_vote_basis",
        "ck_pub_wahlen_ref_turnout_basis",
        "ck_pub_wahlen_ref_basis",
    ):
        assert (
            f"ADD CONSTRAINT {cname} CHECK (basis IN ('all', 'ballot_box', 'postal', 'unknown'))"
            in up_sql
        )
    assert "RESET ROLE;" in up_sql

    down_buf = io.StringIO()
    with contextlib.redirect_stdout(down_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0045:0044", sql=True)
    down_sql = down_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner;" in down_sql
    assert "DELETE FROM published.wahlen_reference WHERE basis = 'unknown';" in down_sql
    assert "DELETE FROM wahlen.reference_turnout WHERE basis = 'unknown';" in down_sql
    assert "CHECK (basis IN ('all', 'ballot_box', 'postal'))" in down_sql
    assert "RESET ROLE;" in down_sql
