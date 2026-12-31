"""Unit tests for Alembic migration 0049 (municipality-scoped parties and load integrity)."""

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


def _extract_check_expr(statements: tuple[str, ...], constraint_name: str) -> str:
    marker = f"ADD CONSTRAINT {constraint_name} CHECK "
    for stmt in statements:
        if marker in stmt:
            return stmt.split(marker, 1)[1].strip()
    raise AssertionError(f"CHECK constraint {constraint_name} not found in 0049 statements")


def test_migration_0049_check_and_fk_expressions_block_cross_municipality_null_owner() -> None:
    """Execute 0049's actual CHECK and FK expressions in SQLite to verify zero NULL bypass."""
    mod = _load_migration_0049()
    stmts = mod.UPGRADE_STATEMENTS
    ck_owner = _extract_check_expr(stmts, "ck_wahlen_party_owner_local")
    ck_self = _extract_check_expr(stmts, "ck_wahlen_party_successor_not_self")
    ck_succ = _extract_check_expr(stmts, "ck_wahlen_party_successor_scope")
    ck_opt = _extract_check_expr(stmts, "ck_wahlen_option_party_scope")
    ck_vote = _extract_check_expr(stmts, "ck_wahlen_vote_has_value")

    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(
        f"""
        CREATE TABLE party (
            id INTEGER PRIMARY KEY,
            owner_area_id INTEGER,
            is_local INTEGER NOT NULL,
            key TEXT NOT NULL,
            successor_of_id INTEGER,
            successor_is_local INTEGER,
            successor_owner_area_id INTEGER,
            UNIQUE (id, is_local),
            UNIQUE (id, owner_area_id),
            CHECK {ck_owner},
            CHECK {ck_self},
            CHECK {ck_succ},
            FOREIGN KEY (successor_of_id, successor_is_local) REFERENCES party (id, is_local),
            FOREIGN KEY (successor_of_id, successor_owner_area_id) REFERENCES party (id, owner_area_id)
        );
        CREATE TABLE opt (
            id INTEGER PRIMARY KEY,
            municipality_id INTEGER NOT NULL,
            party_id INTEGER,
            party_is_local INTEGER,
            party_owner_area_id INTEGER,
            CHECK {ck_opt},
            FOREIGN KEY (party_id, party_is_local) REFERENCES party (id, is_local),
            FOREIGN KEY (party_id, party_owner_area_id) REFERENCES party (id, owner_area_id)
        );
        CREATE TABLE vote (
            id INTEGER PRIMARY KEY,
            votes INTEGER,
            printed_share REAL,
            CHECK {ck_vote}
        );
        """
    )
    # Valid baseline parties: nationwide (id=1), local A (id=2, owner=10), local B (id=3, owner=20).
    con.execute("INSERT INTO party VALUES (1, NULL, 0, 'cdu', NULL, NULL, NULL)")
    con.execute("INSERT INTO party VALUES (2, 10, 1, 'bl', NULL, NULL, NULL)")
    con.execute("INSERT INTO party VALUES (3, 20, 1, 'bl', NULL, NULL, NULL)")
    # Valid successors: local continues national, local continues same-owner local.
    con.execute("INSERT INTO party VALUES (4, 10, 1, 'bl-nat', 1, 0, NULL)")
    con.execute("INSERT INTO party VALUES (5, 10, 1, 'bl-next', 2, 1, 10)")
    # Valid options: unmapped, national, own local.
    con.execute("INSERT INTO opt VALUES (1, 10, NULL, NULL, NULL)")
    con.execute("INSERT INTO opt VALUES (2, 10, 1, 0, NULL)")
    con.execute("INSERT INTO opt VALUES (3, 10, 2, 1, 10)")

    # Every invalid option combination (including party_is_local=1 with NULL owner!) must fail.
    for idx, bad_opt in enumerate(
        (
            (10, 3, 1, 20),  # foreign owner
            (10, 3, 1, 10),  # forged owner mismatching party row
            (10, 3, 0, None),  # forged national flag on local party
            (10, 3, 1, None),  # NULL owner hole with MATCH SIMPLE + NULL CHECK!
            (10, 1, 1, 10),  # forged local flag on national party
            (10, 1, 0, 10),  # national party with non-NULL owner
            (10, None, 1, None),  # party_id NULL with non-NULL scope
        ),
        start=100,
    ):
        with pytest.raises(sqlite3.IntegrityError, match="constraint failed"):
            con.execute("INSERT INTO opt VALUES (?, ?, ?, ?, ?)", (idx, *bad_opt))

    # Every invalid successor combination (including successor_is_local=1 with NULL owner!) must fail.
    for idx, bad_party in enumerate(
        (
            (10, 1, "bad1", 3, 1, 20),  # local A continues local B (foreign owner)
            (10, 1, "bad2", 3, 1, 10),  # local A continues local B (forged owner)
            (10, 1, "bad3", 3, 0, None),  # local A continues local B (forged national)
            (10, 1, "bad4", 3, 1, None),  # NULL owner hole!
            (None, 0, "bad5", 2, 1, 10),  # national continues local
            (None, 0, "bad6", 2, 0, None),  # national continues local (forged national)
            (None, 0, "bad7", 2, 1, None),  # national continues local (NULL owner)
        ),
        start=200,
    ):
        with pytest.raises(sqlite3.IntegrityError, match="constraint failed"):
            con.execute("INSERT INTO party VALUES (?, ?, ?, ?, ?, ?, ?)", (idx, *bad_party))

    # Empty vote refused; either votes or printed_share accepted.
    con.execute("INSERT INTO vote VALUES (1, 10, NULL)")
    con.execute("INSERT INTO vote VALUES (2, NULL, 12.5)")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO vote VALUES (3, NULL, NULL)")


def _replay_wahlen_migrations_schema() -> dict[str, dict[str, Any]]:
    """Replay CREATE/ALTER TABLE DDL from migrations 0001..head for wahlen and published.wahlen_*."""
    migrations_dir = MIGRATION_0049_PATH.parent
    tables: dict[str, dict[str, Any]] = {}

    def _split_top_level(text: str) -> list[str]:
        parts: list[str] = []
        depth = 0
        start = 0
        in_sq = False
        for i, ch in enumerate(text):
            if ch == "'" and (i == 0 or text[i - 1] != "\\"):
                in_sq = not in_sq
            elif not in_sq:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                elif ch == "," and depth == 0:
                    parts.append(text[start:i].strip())
                    start = i + 1
        tail = text[start:].strip()
        if tail:
            parts.append(tail)
        return parts

    for path in sorted(migrations_dir.glob("[0-9][0-9][0-9][0-9]_*.py")):
        spec = importlib.util.spec_from_file_location(f"_replay_{path.stem}", path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        stmts: list[str] = []
        for attr in ("UPGRADE_STATEMENTS", "STATEMENTS"):
            if hasattr(mod, attr):
                stmts.extend(getattr(mod, attr))
        for raw_stmt in stmts:
            s = " ".join(raw_stmt.split())
            m_create = re.match(
                r"CREATE TABLE (?:IF NOT EXISTS )?((?:wahlen|published)\.wahlen\w*|\bwahlen\.\w+)\s*\((.*)\)$",
                s,
                flags=re.IGNORECASE,
            )
            if m_create:
                tbl = m_create.group(1)
                cols: list[str] = []
                fks: dict[str, tuple[tuple[str, ...], str, tuple[str, ...]]] = {}
                for item in _split_top_level(m_create.group(2)):
                    up = item.upper()
                    if up.startswith(
                        ("PRIMARY KEY", "UNIQUE", "CHECK", "CONSTRAINT", "FOREIGN KEY")
                    ):
                        m_fk = re.search(
                            r"(?:CONSTRAINT\s+(\w+)\s+)?FOREIGN KEY\s*\(([^)]+)\)\s*REFERENCES\s+(\w+\.\w+)\s*\(([^)]+)\)",
                            item,
                            flags=re.IGNORECASE,
                        )
                        if m_fk:
                            lcols = tuple(c.strip() for c in m_fk.group(2).split(","))
                            rcols = tuple(c.strip() for c in m_fk.group(4).split(","))
                            cname = m_fk.group(1) or f"{tbl.split('.')[1]}_{'_'.join(lcols)}_fkey"
                            fks[cname] = (lcols, m_fk.group(3), rcols)
                        continue
                    col_name = item.split()[0]
                    cols.append(col_name)
                    m_ref = re.search(r"REFERENCES\s+(\w+\.\w+)\s*\(([^)]+)\)", item, re.IGNORECASE)
                    if m_ref:
                        cname = f"{tbl.split('.')[1]}_{col_name}_fkey"
                        fks[cname] = ((col_name,), m_ref.group(1), (m_ref.group(2).strip(),))
                tables[tbl] = {"columns": cols, "fks": fks}
                continue

            m_alt = re.match(
                r"ALTER TABLE ((?:wahlen|published)\.\w+)\s+(.+)$", s, flags=re.IGNORECASE
            )
            if not m_alt or m_alt.group(1) not in tables:
                continue
            tbl = m_alt.group(1)
            action = m_alt.group(2)
            m_add_col = re.match(r"ADD COLUMN (?:IF NOT EXISTS )?(\w+)\s+(.+)$", action, re.I)
            if m_add_col:
                col_name = m_add_col.group(1)
                tables[tbl]["columns"].append(col_name)
                m_ref = re.search(
                    r"REFERENCES\s+(\w+\.\w+)\s*\(([^)]+)\)", m_add_col.group(2), re.IGNORECASE
                )
                if m_ref:
                    cname = f"{tbl.split('.')[1]}_{col_name}_fkey"
                    tables[tbl]["fks"][cname] = (
                        (col_name,),
                        m_ref.group(1),
                        (m_ref.group(2).strip(),),
                    )
                continue
            m_drop_col = re.match(r"DROP COLUMN (?:IF EXISTS )?(\w+)", action, re.I)
            if m_drop_col:
                col_name = m_drop_col.group(1)
                tables[tbl]["columns"] = [c for c in tables[tbl]["columns"] if c != col_name]
                tables[tbl]["fks"] = {
                    k: v for k, v in tables[tbl]["fks"].items() if col_name not in v[0]
                }
                continue
            m_drop_con = re.match(r"DROP CONSTRAINT (?:IF EXISTS )?(\w+)", action, re.I)
            if m_drop_con:
                tables[tbl]["fks"].pop(m_drop_con.group(1), None)
                continue
            m_add_fk = re.match(
                r"ADD CONSTRAINT (\w+) FOREIGN KEY\s*\(([^)]+)\)\s*REFERENCES\s+(\w+\.\w+)\s*\(([^)]+)\)",
                action,
                re.I,
            )
            if m_add_fk:
                lcols = tuple(c.strip() for c in m_add_fk.group(2).split(","))
                rcols = tuple(c.strip() for c in m_add_fk.group(4).split(","))
                tables[tbl]["fks"][m_add_fk.group(1)] = (lcols, m_add_fk.group(3), rcols)
    return tables


def test_migration_0049_replayed_schema_matches_table_specs_column_order_and_fks(
    spec_tables_dir: Path,
) -> None:
    """Replayed PostgreSQL attnum column order and single/composite FKs match spec/tables/*.yaml."""
    replayed = _replay_wahlen_migrations_schema()
    for path in sorted(spec_tables_dir.glob("*wahlen*.yaml")):
        spec = yaml.safe_load(path.read_text(encoding="utf-8"))
        tbl = spec["table"]
        assert tbl in replayed, f"{tbl} missing from replayed migrations"
        spec_cols = [c["name"] for c in spec["columns"]]
        assert replayed[tbl]["columns"] == spec_cols, (
            f"{tbl}: attnum column order {replayed[tbl]['columns']} != spec {spec_cols}"
        )

        expected_fks: list[tuple[tuple[str, ...], str, tuple[str, ...]]] = []
        for col in spec["columns"]:
            if "references" in col:
                ref_schema, ref_tbl, ref_col = col["references"].split(".")
                expected_fks.append(((col["name"],), f"{ref_schema}.{ref_tbl}", (ref_col,)))
        for fk in spec.get("foreign_keys", []):
            expected_fks.append((tuple(fk["columns"]), fk["references"], tuple(fk["ref_columns"])))
        actual_fks = sorted(replayed[tbl]["fks"].values())
        assert actual_fks == sorted(expected_fks), (
            f"{tbl}: replayed FKs {actual_fks} != spec FKs {sorted(expected_fks)}"
        )


def test_migration_0049_deletes_unreferenced_local_parties_instead_of_stopping() -> None:
    """Unused local parties left after a 0048 key rename are removed cleanly during upgrade."""
    up_sql = _render_sql("up")
    assert "DELETE FROM wahlen.party" in up_sql
    assert "local wahlen.party rows have no election to determine owner_area_id" not in up_sql


def test_migration_0049_preflight_names_every_published_fk_violation() -> None:
    """Preflight checks cover every new published.wahlen_* foreign key and name offending rows."""
    mod = _load_migration_0049()
    up_sql = _render_sql("up")
    for tbl, name, defn in mod._PUBLISHED_CONSTRAINTS:
        if not defn.startswith("FOREIGN KEY"):
            continue
        assert f"Cannot upgrade migration 0049: {tbl} violates {name}" in up_sql, (
            f"Missing preflight check naming {tbl} / {name}"
        )
