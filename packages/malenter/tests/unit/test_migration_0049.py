"""Unit tests for Alembic migration 0049 (municipality-scoped parties and load integrity)."""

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

MIGRATION_0049_PATH = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "malenter"
    / "migrations"
    / "versions"
    / "0049_scope_wahlen_parties_and_loads.py"
)


def _load_migration_0049() -> Any:
    spec = importlib.util.spec_from_file_location("migration_0049_test", MIGRATION_0049_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _render_sql(direction: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        if direction == "up":
            db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0048:0049", sql=True)
        else:
            db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0049:0048", sql=True)
    return buf.getvalue()


def test_migration_0049_scopes_parties_and_enforces_composite_fks(
    spec_tables_dir: Path,
) -> None:
    """Revision 0049 adds owner_area_id/is_local on party, load/municipality FKs and checks."""
    party_spec = yaml.safe_load((spec_tables_dir / "wahlen.party.yaml").read_text("utf-8"))
    assert party_spec["primary_key"] == ["id"]
    party_cols = [c["name"] for c in party_spec["columns"]]
    assert {
        "id",
        "owner_area_id",
        "is_local",
        "successor_of_id",
        "successor_is_local",
        "successor_owner_area_id",
    } <= set(party_cols)
    assert "successor_of" not in party_cols

    option_spec = yaml.safe_load((spec_tables_dir / "wahlen.option.yaml").read_text("utf-8"))
    option_cols = [c["name"] for c in option_spec["columns"]]
    assert {
        "load_id",
        "municipality_id",
        "party_id",
        "party_is_local",
        "party_owner_area_id",
    } <= set(option_cols)
    assert "party_key" not in option_cols

    up_sql = _render_sql("up")
    assert "SET LOCAL ROLE malenter_owner;" in up_sql
    assert "RESET ROLE;" in up_sql
    assert "GRANT " not in up_sql
    assert "REVOKE " not in up_sql
    # Existing negative-vote trigger stays untouched.
    assert "trg_wahlen_vote_negative_note" not in up_sql
    assert "check_vote_negative_note" not in up_sql

    for required in (
        "fk_wahlen_election_runs_after_same_area",
        "fk_wahlen_load_election_area",
        "fk_wahlen_contest_load_municipality",
        "fk_wahlen_unit_load_municipality",
        "fk_wahlen_option_contest_load_municipality",
        "fk_wahlen_turnout_unit_load",
        "fk_wahlen_turnout_contest_load",
        "fk_wahlen_vote_unit_load",
        "fk_wahlen_vote_option_load",
        "ck_wahlen_vote_has_value",
        "fk_wahlen_seat_option_load",
        "fk_wahlen_seat_unit_load",
        "fk_wahlen_place_unit_place_municipality",
        "fk_wahlen_place_unit_unit_municipality",
        "fk_wahlen_ref_vote_turnout",
        "uq_wahlen_party_owner_key",
        "ck_wahlen_party_owner_local",
        "ck_wahlen_party_successor_scope",
        "fk_wahlen_party_successor_local",
        "fk_wahlen_party_successor_owner",
        "ck_wahlen_option_party_scope",
        "fk_wahlen_option_party_local",
        "fk_wahlen_option_party_owner",
        "fk_pub_wahlen_election_runs_after",
        "fk_pub_wahlen_option_election",
        "fk_pub_wahlen_enote_election",
        "fk_pub_wahlen_unit_election",
        "fk_pub_wahlen_unit_place",
        "fk_pub_wahlen_turnout_unit",
        "fk_pub_wahlen_vote_unit",
        "fk_pub_wahlen_vote_option",
        "ck_pub_wahlen_vote_has_value",
        "fk_pub_wahlen_seat_option",
        "fk_pub_wahlen_seat_unit",
        "fk_pub_wahlen_source_election",
        "fk_pub_wahlen_check_source",
        "fk_pub_wahlen_ref_turnout",
        "fk_pub_wahlen_dv_opt_vote",
        "fk_pub_wahlen_dv_res_vote",
        "fk_pub_wahlen_dv_cnt_res",
        "fk_pub_wahlen_dv_cnt_opt",
    ):
        assert required in up_sql, f"Missing constraint {required} in 0049 upgrade SQL"

    # Pre-flight validation guards name every rule broken by pre-0049 rows.
    for guard_text in (
        "wahlen.election runs_after_id crosses municipalities",
        "wahlen.turnout joins unit and contest of different loads",
        "wahlen.vote joins unit and option of different loads",
        "wahlen.vote rows have neither votes nor printed_share",
        "wahlen.seat joins option or unit of another load",
        "wahlen.place_unit holds a unit of another municipality",
        "wahlen.reference_vote rows lack a matching wahlen.reference_turnout row",
        "nationwide wahlen.party rows continue a local party",
        "local wahlen.party rows have no election to determine owner_area_id",
    ):
        assert guard_text in up_sql, f"Missing pre-flight error message {guard_text!r}"

    # No stray SQLAlchemy :bind tokens inside DO blocks (::type casts are fine).
    for do_block in re.findall(r"DO \$\$.*?\$\$", up_sql, flags=re.DOTALL):
        stripped = do_block.replace("::", "")
        assert re.search(r":[a-zA-Z_]", stripped) is None, f"Unescaped bind token in {do_block}"


def test_migration_0049_downgrade_stops_on_duplicate_party_keys_and_restores_0048() -> None:
    """Revision 0049 downgrade checks for shared local party keys and restores 0048 cleanly."""
    down_sql = _render_sql("down")
    assert "SET LOCAL ROLE malenter_owner;" in down_sql
    assert "RESET ROLE;" in down_sql
    assert "Cannot downgrade migration 0049: multiple wahlen.party rows share one key" in down_sql
    assert "ADD CONSTRAINT party_pkey PRIMARY KEY (key)" in down_sql
    assert (
        "ADD CONSTRAINT option_party_key_fkey FOREIGN KEY (party_key) REFERENCES wahlen.party (key)"
        in down_sql
    )
    assert "DROP COLUMN municipality_id;" in down_sql
    assert "DROP COLUMN load_id;" in down_sql
    assert "DROP COLUMN id;" in down_sql
    assert "trg_wahlen_vote_negative_note" not in down_sql

    mod = _load_migration_0049()
    assert len(mod._NATIONAL_PARTY_KEYS) == len(set(mod._NATIONAL_PARTY_KEYS))
    assert "cdu" in mod._NATIONAL_PARTY_KEYS
    assert "letzte-generation" in mod._NATIONAL_PARTY_KEYS
