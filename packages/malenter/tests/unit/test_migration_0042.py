"""Unit tests for Alembic migration 0042 (published.termine_date.regular)."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest
import yaml

from malenter import db

pytestmark = pytest.mark.unit


def test_migration_0042_adds_and_drops_published_termine_date_regular(
    spec_tables_dir: Path,
) -> None:
    """Revision 0042 adds nullable boolean regular matching published.termine_date.yaml."""
    spec = yaml.safe_load((spec_tables_dir / "published.termine_date.yaml").read_text("utf-8"))
    cols = {c["name"]: c for c in spec["columns"]}
    assert "regular" in cols
    assert cols["regular"]["type"] == "boolean"
    assert cols["regular"].get("nullable") is True

    up_buf = io.StringIO()
    with contextlib.redirect_stdout(up_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0041:0042", sql=True)
    up_sql = up_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner;" in up_sql
    assert "ALTER TABLE published.termine_date ADD COLUMN regular boolean;" in up_sql
    assert cols["regular"]["description"] in up_sql
    assert "RESET ROLE;" in up_sql

    down_buf = io.StringIO()
    with contextlib.redirect_stdout(down_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0042:0041", sql=True)
    down_sql = down_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner;" in down_sql
    assert "ALTER TABLE published.termine_date DROP COLUMN IF EXISTS regular;" in down_sql
    assert "RESET ROLE;" in down_sql
