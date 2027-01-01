"""Unit tests validating ``spec/tables/*.yaml`` and the packaged migration history."""

from __future__ import annotations

import ast
import contextlib
import io
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from alembic.script import ScriptDirectory

from malenter import db

TABLE_ALLOWED_KEYS = frozenset(
    {"table", "description", "primary_key", "unique", "foreign_keys", "columns"}
)
TABLE_REQUIRED_KEYS = frozenset({"table", "description", "columns"})
COLUMN_ALLOWED_KEYS = frozenset(
    {"name", "type", "nullable", "description", "unit", "codes", "references"}
)
COLUMN_REQUIRED_KEYS = frozenset({"name", "type", "description"})


def _load_specs(spec_tables_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    paths = sorted(spec_tables_dir.glob("*.yaml"))
    assert paths, f"No table declarations found in {spec_tables_dir}"
    result: list[tuple[Path, dict[str, Any]]] = []
    for path in paths:
        parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(parsed, dict), f"{path.name}: top-level document must be a mapping"
        result.append((path, parsed))
    return result


@pytest.mark.unit
def test_every_table_declaration_parses_and_uses_only_documented_keys(
    spec_tables_dir: Path,
) -> None:
    for path, spec in _load_specs(spec_tables_dir):
        keys = set(spec)
        unknown = keys - TABLE_ALLOWED_KEYS
        missing = TABLE_REQUIRED_KEYS - keys
        assert not unknown, f"{path.name}: unexpected top-level keys {sorted(unknown)}"
        assert not missing, f"{path.name}: missing required keys {sorted(missing)}"

        table_name = spec["table"]
        assert isinstance(table_name, str) and table_name.count(".") == 1, (
            f"{path.name}: table must be '<schema>.<table>', got {table_name!r}"
        )
        assert path.stem == table_name, f"{path.name}: filename stem does not match {table_name!r}"
        assert isinstance(spec["description"], str) and spec["description"].strip(), (
            f"{path.name}: description must be a non-empty string"
        )

        columns = spec["columns"]
        assert isinstance(columns, list) and columns, (
            f"{path.name}: columns must be a non-empty list"
        )
        seen_names: set[str] = set()
        for idx, col in enumerate(columns):
            assert isinstance(col, dict), f"{path.name}: column #{idx} must be a mapping"
            col_keys = set(col)
            col_unknown = col_keys - COLUMN_ALLOWED_KEYS
            col_missing = COLUMN_REQUIRED_KEYS - col_keys
            assert not col_unknown, (
                f"{path.name}: column #{idx} has unexpected keys {sorted(col_unknown)}"
            )
            assert not col_missing, (
                f"{path.name}: column #{idx} misses required keys {sorted(col_missing)}"
            )

            name = col["name"]
            assert isinstance(name, str) and name, f"{path.name}: column #{idx} has invalid name"
            assert name not in seen_names, f"{path.name}: duplicate column {name!r}"
            seen_names.add(name)

            assert isinstance(col["type"], str) and col["type"].strip()
            assert isinstance(col["description"], str) and col["description"].strip()
            if "nullable" in col:
                assert isinstance(col["nullable"], bool), (
                    f"{path.name}.{name}: nullable must be bool"
                )
            if "unit" in col:
                assert isinstance(col["unit"], str) and col["unit"].strip()
            if "codes" in col:
                codes = col["codes"]
                assert (
                    isinstance(codes, list)
                    and codes
                    and all(isinstance(c, str) and c for c in codes)
                ), f"{path.name}.{name}: codes must be a non-empty list of strings"


@pytest.mark.unit
def test_keys_and_references_name_existing_columns_and_tables(spec_tables_dir: Path) -> None:
    specs = _load_specs(spec_tables_dir)
    columns_by_table: dict[str, set[str]] = {
        spec["table"]: {col["name"] for col in spec["columns"]} for _, spec in specs
    }

    for path, spec in specs:
        table = spec["table"]
        table_cols = columns_by_table[table]

        pk = spec.get("primary_key")
        unique_keys = spec.get("unique", [])
        assert pk is not None or unique_keys, (
            f"{path.name}: table must declare primary_key or unique"
        )
        if pk is not None:
            assert isinstance(pk, list) and pk, f"{path.name}: primary_key must be non-empty"
            assert len(pk) == len(set(pk)), f"{path.name}: duplicate columns in primary_key"
            for col_name in pk:
                assert col_name in table_cols, (
                    f"{path.name}: primary_key column {col_name!r} does not exist in {table}"
                )

        for unique_key in unique_keys:
            assert isinstance(unique_key, list) and unique_key, (
                f"{path.name}: each unique key must be a non-empty list"
            )
            assert len(unique_key) == len(set(unique_key)), (
                f"{path.name}: duplicate columns in unique key {unique_key!r}"
            )
            for col_name in unique_key:
                assert col_name in table_cols, (
                    f"{path.name}: unique key column {col_name!r} does not exist in {table}"
                )

        for col in spec["columns"]:
            ref = col.get("references")
            if ref is None:
                continue
            assert isinstance(ref, str) and ref.count(".") == 2, (
                f"{path.name}.{col['name']}: references must be '<schema>.<table>.<column>'"
            )
            ref_schema, ref_table, ref_col = ref.split(".")
            target_table = f"{ref_schema}.{ref_table}"
            assert target_table in columns_by_table, (
                f"{path.name}.{col['name']}: referenced table {target_table!r} is not declared"
            )
            assert ref_col in columns_by_table[target_table], (
                f"{path.name}.{col['name']}: referenced column {ref!r} does not exist"
            )

        for idx, fk in enumerate(spec.get("foreign_keys", [])):
            assert isinstance(fk, dict), f"{path.name}: foreign_keys[{idx}] must be a mapping"
            assert set(fk) == {"columns", "references", "ref_columns"}, (
                f"{path.name}: foreign_keys[{idx}] must have keys columns, references, ref_columns"
            )
            lcols, target_table, rcols = fk["columns"], fk["references"], fk["ref_columns"]
            assert isinstance(lcols, list) and len(lcols) >= 2, (
                f"{path.name}: foreign_keys[{idx}].columns must list at least two columns"
            )
            assert isinstance(rcols, list) and len(rcols) == len(lcols), (
                f"{path.name}: foreign_keys[{idx}].ref_columns length must match columns"
            )
            assert target_table in columns_by_table, (
                f"{path.name}: foreign_keys[{idx}] references undeclared table {target_table!r}"
            )
            for col_name in lcols:
                assert col_name in table_cols, (
                    f"{path.name}: foreign_keys[{idx}] column {col_name!r} does not exist in {table}"
                )
            for col_name in rcols:
                assert col_name in columns_by_table[target_table], (
                    f"{path.name}: foreign_keys[{idx}] ref_column {col_name!r} does not exist in {target_table}"
                )


@pytest.mark.unit
def test_initial_revision_covers_every_declared_table_and_needs_no_root_ini(
    spec_tables_dir: Path,
) -> None:
    repo_root = spec_tables_dir.parents[1]
    assert not (repo_root / "alembic.ini").exists(), "alembic.ini must not exist at repository root"

    cfg = db.alembic_config("postgresql://user:pass@127.0.0.1:5433/malenter")
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1

    # Confirm the revision never reads spec/ at run time.
    rev_path = Path(script.get_revision(heads[0]).path)
    rev_source = rev_path.read_text(encoding="utf-8")
    assert "import yaml" not in rev_source
    assert "spec/tables" not in rev_source

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    upgrade_sql = upgrade_buf.getvalue()

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head:base", sql=True)
    downgrade_sql = downgrade_buf.getvalue()

    for _, spec in _load_specs(spec_tables_dir):
        table = spec["table"]
        assert f"CREATE TABLE {table} (" in upgrade_sql, (
            f"Initial revision does not create declared table {table}"
        )
        assert f"DROP TABLE IF EXISTS {table};" in downgrade_sql, (
            f"Initial revision downgrade does not drop declared table {table}"
        )

    assert "CREATE VIEW haushalt.current_load AS" in upgrade_sql
    assert "DROP VIEW IF EXISTS haushalt.current_load;" in downgrade_sql


def _strip_sql_strings(sql_text: str) -> str:
    """Replace single-quoted SQL string literals so prose commas do not false-positive."""
    return re.sub(r"'(?:''|[^'])*'", "''", sql_text)


@pytest.mark.unit
def test_sql_literals_have_no_trailing_commas_before_closing_paren() -> None:
    """PostgreSQL rejects trailing commas before ')' anywhere in its grammar."""
    trailing_comma = re.compile(r",\s*\)")

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head:base", sql=True)

    for label, sql_text in (
        ("upgrade SQL", upgrade_buf.getvalue()),
        ("downgrade SQL", downgrade_buf.getvalue()),
    ):
        assert not trailing_comma.search(_strip_sql_strings(sql_text)), (
            f"{label} contains a trailing comma before ')'"
        )

    db_test_path = Path(__file__).resolve().parents[1] / "system" / "test_database.py"
    tree = ast.parse(db_test_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "execute"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            cleaned = _strip_sql_strings(node.args[0].value)
            assert not trailing_comma.search(cleaned), (
                f"{db_test_path.name}:{node.lineno} execute() SQL contains a trailing comma before ')'"
            )


@pytest.mark.unit
def test_initial_revision_revokes_public_rights_across_non_system_schemas_and_temp() -> None:
    """``malenter_api`` must not inherit USAGE on ``public``/PostGIS schemas or TEMP rights."""
    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    upgrade_sql = upgrade_buf.getvalue()

    assert "FROM pg_namespace" in upgrade_sql
    assert "REVOKE TEMPORARY ON DATABASE" in upgrade_sql
    assert "GRANT USAGE ON SCHEMA public TO malenter_loader" in upgrade_sql
    assert "GRANT USAGE ON SCHEMA public TO malenter_release" in upgrade_sql
    assert "GRANT USAGE ON SCHEMA public TO malenter_api" not in upgrade_sql


@pytest.mark.unit
def test_package_code_and_tests_use_no_real_municipality_ars() -> None:
    """Package code and tests must not hardcode a real municipality's 12-digit ARS."""
    real_state_ars = re.compile(r"['\"](?:0[1-9]|1[0-6])\d{10}['\"]")
    package_root = Path(__file__).resolve().parents[2]
    for py_path in sorted(package_root.rglob("*.py")):
        text = py_path.read_text(encoding="utf-8")
        match = real_state_ars.search(text)
        assert match is None, (
            f"{py_path.relative_to(package_root)} contains a real-state ARS literal {match.group(0)}; "
            "use a synthetic key (for example '999990000001')"
        )


@pytest.mark.unit
def test_database_system_timeout_is_scoped_to_database_tests() -> None:
    """Every database system test carries an explicit per-test timeout mark."""
    db_test_path = Path(__file__).resolve().parents[1] / "system" / "test_database.py"
    tree = ast.parse(db_test_path.read_text(encoding="utf-8"))
    test_funcs = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    ]
    assert test_funcs
    for func in test_funcs:
        has_timeout = any(
            isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr == "timeout"
            for dec in func.decorator_list
        )
        assert has_timeout, f"{func.name} must carry @pytest.mark.timeout(...)"


@pytest.mark.unit
def test_initial_revision_sets_and_revokes_default_privileges_for_future_tables() -> None:
    """Future tables in core, haushalt, intake and published inherit role grants automatically."""
    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    upgrade_sql = upgrade_buf.getvalue()

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head:base", sql=True)
    downgrade_sql = downgrade_buf.getvalue()

    for schema in ("core", "haushalt", "intake", "published"):
        assert f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema}" in upgrade_sql
        assert f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema}" in downgrade_sql
        assert downgrade_sql.index(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema}") < (
            downgrade_sql.index(f"DROP SCHEMA IF EXISTS {schema};")
        )


@pytest.mark.unit
def test_loader_core_area_insert_grant_is_upgraded_and_revoked_on_downgrade() -> None:
    """Revision 0002 grants malenter_loader INSERT on core.area and revokes it before drop."""
    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    upgrade_sql = upgrade_buf.getvalue()

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head:base", sql=True)
    downgrade_sql = downgrade_buf.getvalue()

    assert "GRANT INSERT ON TABLE core.area TO malenter_loader;" in upgrade_sql
    assert "GRANT USAGE, SELECT ON SEQUENCE core.area_id_seq TO malenter_loader;" in upgrade_sql
    assert downgrade_sql.index("REVOKE INSERT ON TABLE core.area FROM malenter_loader;") < (
        downgrade_sql.index("DROP TABLE IF EXISTS core.area;")
    )


@pytest.mark.unit
def test_downgrade_base_restores_public_schema_and_database_temp_privileges() -> None:
    """Downgrading to base revokes platform grants on ``public`` and restores PUBLIC rights."""
    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head:base", sql=True)
    downgrade_sql = downgrade_buf.getvalue()

    assert (
        "REVOKE USAGE ON SCHEMA public FROM malenter_owner, malenter_loader, malenter_release;"
        in downgrade_sql
    )
    assert "GRANT USAGE ON SCHEMA public TO PUBLIC;" in downgrade_sql
    assert "GRANT TEMPORARY ON DATABASE " in downgrade_sql
    assert " TO PUBLIC" in downgrade_sql


@pytest.mark.unit
def test_owner_role_carries_default_privileges_and_schema_ownership(
    spec_tables_dir: Path,
) -> None:
    """Revision 0003 binds default privileges and ownership to the named ``malenter_owner`` role."""
    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    upgrade_sql = upgrade_buf.getvalue()

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head:base", sql=True)
    downgrade_sql = downgrade_buf.getvalue()

    assert "CREATE ROLE malenter_owner NOLOGIN;" in upgrade_sql
    assert "duplicate_object" in upgrade_sql
    assert "unique_violation" in upgrade_sql
    assert "GRANT USAGE ON SCHEMA public TO malenter_owner" in upgrade_sql

    for schema in (
        "core",
        "haushalt",
        "bevoelkerung",
        "finanzstatistik",
        "intake",
        "published",
        "termine",
        "wahlen",
    ):
        assert f"ALTER SCHEMA {schema} OWNER TO malenter_owner;" in upgrade_sql
        assert f"ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA {schema}" in upgrade_sql
        assert (
            f"ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA {schema}" in downgrade_sql
        )
        assert downgrade_sql.index(
            f"ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA {schema}"
        ) < downgrade_sql.index(f"DROP SCHEMA IF EXISTS {schema};")

    _, _, _, _, _, relation_owners = _evaluate_migration_privileges(
        upgrade_sql,
        ("malenter_loader", "malenter_release", "malenter_api"),
    )
    for _, spec in _load_specs(spec_tables_dir):
        table = spec["table"]
        assert relation_owners.get(table) == "malenter_owner", (
            f"Table {table} must be owned by malenter_owner, got {relation_owners.get(table)!r}"
        )
    assert relation_owners.get("haushalt.current_load") == "malenter_owner"


def _split_sql_statements(sql_text: str) -> list[str]:
    """Split offline migration SQL into top-level statements, keeping ``$$`` blocks intact."""
    statements: list[str] = []
    current: list[str] = []
    in_dollar = False
    in_single = False
    i = 0
    length = len(sql_text)
    while i < length:
        ch = sql_text[i]
        if not in_single and sql_text[i : i + 2] == "$$":
            in_dollar = not in_dollar
            current.append("$$")
            i += 2
            continue
        if not in_dollar and ch == "'":
            current.append(ch)
            if in_single and i + 1 < length and sql_text[i + 1] == "'":
                current.append("'")
                i += 2
                continue
            in_single = not in_single
            i += 1
            continue
        if not in_dollar and not in_single and ch == ";":
            stmt = "".join(current).strip()
            if stmt:
                statements.append(stmt)
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


_ALL_TABLE_PRIVS = frozenset(
    {"SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"}
)
_ALL_SEQUENCE_PRIVS = frozenset({"USAGE", "SELECT", "UPDATE"})
_ALL_SCHEMA_PRIVS = frozenset({"USAGE", "CREATE"})


# Exact whitespace-normalised DO blocks known to exist in revisions 0001 and 0003.
# Any new DO block in a later revision fails the offline privilege check until audited.
def _normalize_sql_ws(sql_text: str) -> str:
    return " ".join(sql_text.split())


_ALLOWED_UPGRADE_DO_BLOCKS = frozenset(
    _normalize_sql_ws(block)
    for block in (
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'malenter_loader') THEN
                CREATE ROLE malenter_loader NOLOGIN;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'malenter_release') THEN
                CREATE ROLE malenter_release NOLOGIN;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'malenter_api') THEN
                CREATE ROLE malenter_api NOLOGIN;
            END IF;
        END
        $$
        """,
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'malenter_owner') THEN
                BEGIN
                    CREATE ROLE malenter_owner NOLOGIN;
                EXCEPTION
                    WHEN duplicate_object OR unique_violation THEN
                        NULL;
                END;
            END IF;
        END
        $$
        """,
        """
        DO $$
        DECLARE
            schema_name text;
        BEGIN
            FOR schema_name IN
                SELECT nspname
                FROM pg_namespace
                WHERE nspname NOT IN ('pg_catalog', 'information_schema')
                  AND left(nspname, 3) <> 'pg_'
            LOOP
                EXECUTE 'REVOKE ALL ON SCHEMA ' || quote_ident(schema_name) || ' FROM PUBLIC';
            END LOOP;
            EXECUTE 'REVOKE TEMPORARY ON DATABASE ' || quote_ident(current_database()) || ' FROM PUBLIC';
        END
        $$
        """,
        """
        DO $$
        DECLARE
            short_ars_summary text;
            dup_summary text;
        BEGIN
            SELECT string_agg(
                format('(id=%s, ars=%L)', id, ars::text),
                ', '
                ORDER BY id
            )
            INTO short_ars_summary
            FROM core.area
            WHERE char_length(ars::text) <> 12;

            IF short_ars_summary IS NOT NULL THEN
                RAISE EXCEPTION
                    'Cannot upgrade migration 0027: core.area rows have an ars shorter than 12 characters: %.',
                    short_ars_summary;
            END IF;

            SELECT string_agg(
                format(
                    '(ars=%s, valid_from=%s, ids=[%s])',
                    ars,
                    COALESCE(valid_from::text, 'NULL'),
                    ids
                ),
                ', '
                ORDER BY ars, valid_from NULLS FIRST
            )
            INTO dup_summary
            FROM (
                SELECT
                    ars,
                    valid_from,
                    string_agg(id::text, ',' ORDER BY id) AS ids
                FROM core.area
                GROUP BY ars, valid_from
                HAVING count(*) > 1
            ) AS duplicates;

            IF dup_summary IS NOT NULL THEN
                RAISE EXCEPTION
                    'Cannot upgrade migration 0027: duplicate core.area rows share (ars, valid_from): %.',
                    dup_summary;
            END IF;
        END
        $$
        """,
        """
        DO $$
        DECLARE
            bad_count integer;
            sample_val text;
        BEGIN
            SELECT count(*), min(item_no) INTO bad_count, sample_val
            FROM haushalt.line
            WHERE item_no IS NOT NULL AND item_kind IS NULL;
            IF bad_count > 0 THEN
                RAISE EXCEPTION
                    'Migration 0032 cannot decide item_kind for % row(s) in haushalt.line (sample item_no=%): expected a 7-digit account, 5-digit product, or model-form sub-row code',
                    bad_count, sample_val;
            END IF;
        END $$
        """,
        """
        DO $$
        DECLARE
            bad_count integer;
            sample_val text;
        BEGIN
            SELECT count(*), min(item_no) INTO bad_count, sample_val
            FROM published.haushalt_amount
            WHERE item_no IS NOT NULL AND item_kind IS NULL;
            IF bad_count > 0 THEN
                RAISE EXCEPTION
                    'Migration 0032 cannot decide item_kind for % row(s) in published.haushalt_amount (sample item_no=%): expected a 7-digit account, 5-digit product, or model-form sub-row code',
                    bad_count, sample_val;
            END IF;
        END $$
        """,
        """
        DO $$
        DECLARE
            bad_count integer;
            sample_val text;
        BEGIN
            SELECT count(*), min(item_no) INTO bad_count, sample_val
            FROM published.haushalt_dropped_item
            WHERE item_kind IS NULL;
            IF bad_count > 0 THEN
                RAISE EXCEPTION
                    'Migration 0032 cannot decide item_kind for % row(s) in published.haushalt_dropped_item (sample item_no=%): expected a 7-digit account, 5-digit product, or model-form sub-row code',
                    bad_count, sample_val;
            END IF;
        END $$
        """,
        """
        DO $$
        DECLARE
            missing_count integer;
        BEGIN
            SELECT count(*) INTO missing_count
            FROM published.haushalt_held_back
            WHERE plan_year IS NULL;
            IF missing_count > 0 THEN
                RAISE EXCEPTION
                    'Migration 0032 cannot backfill plan_year for % row(s) in published.haushalt_held_back without a matching published.haushalt_document row',
                    missing_count;
            END IF;
        END $$
        """,
        """
        DO $$
        DECLARE
            bad_count integer;
            sample_file text;
            sample_sha text;
            sample_years text;
        BEGIN
            WITH multi_year AS (
                SELECT
                    l.document_id,
                    d.filename,
                    d.sha256,
                    string_agg(DISTINCT l.plan_year::text, ', ' ORDER BY l.plan_year::text) AS years
                FROM haushalt.load l
                JOIN core.document d ON d.id = l.document_id
                GROUP BY l.document_id, d.filename, d.sha256
                HAVING count(DISTINCT l.plan_year) > 1
            )
            SELECT count(*), min(filename), min(sha256), min(years)
            INTO bad_count, sample_file, sample_sha, sample_years
            FROM multi_year;
            IF bad_count > 0 THEN
                RAISE EXCEPTION
                    'Migration 0032 cannot switch haushalt.current_load to (document_id, plan_year): % existing document(s) carry loads under multiple plan years (sample filename=%, sha256=%, plan_years=%). Prior to 0032 each load held the whole document, so older plan-year loads were superseded and must be cleaned up before upgrading',
                    bad_count, sample_file, sample_sha, sample_years;
            END IF;
        END $$
        """,
        """
        DO $$
        DECLARE
            missing_count integer;
        BEGIN
            SELECT count(*) INTO missing_count
            FROM published.haushalt_correction
            WHERE plan_year IS NULL;
            IF missing_count > 0 THEN
                RAISE EXCEPTION
                    'Migration 0032 cannot backfill plan_year for % row(s) in published.haushalt_correction without a matching published.haushalt_document row',
                    missing_count;
            END IF;
        END $$
        """,
        """
        DO $$
        DECLARE
            bad text;
        BEGIN
            SELECT string_agg(
                format('(election_id=%s, slug=%L, area_id=%s, runs_after_id=%s, prev_area_id=%s)',
                       e.id, e.slug, e.area_id, e.runs_after_id, prev.area_id),
                ', ' ORDER BY e.id
            ) INTO bad
            FROM wahlen.election e
            JOIN wahlen.election prev ON prev.id = e.runs_after_id
            WHERE prev.area_id <> e.area_id;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.election runs_after_id crosses municipalities: %.', bad;
            END IF;

            SELECT string_agg(
                format('(unit_id=%s, unit_load_id=%s, contest_id=%s, contest_load_id=%s)',
                       t.unit_id, u.load_id, t.contest_id, c.load_id),
                ', ' ORDER BY t.unit_id, t.contest_id
            ) INTO bad
            FROM wahlen.turnout t
            JOIN wahlen.unit u ON u.id = t.unit_id
            JOIN wahlen.contest c ON c.id = t.contest_id
            WHERE u.load_id <> c.load_id;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.turnout joins unit and contest of different loads: %.', bad;
            END IF;

            SELECT string_agg(
                format('(unit_id=%s, unit_load_id=%s, option_id=%s, option_load_id=%s)',
                       v.unit_id, u.load_id, v.option_id, c.load_id),
                ', ' ORDER BY v.unit_id, v.option_id
            ) INTO bad
            FROM wahlen.vote v
            JOIN wahlen.unit u ON u.id = v.unit_id
            JOIN wahlen.option o ON o.id = v.option_id
            JOIN wahlen.contest c ON c.id = o.contest_id
            WHERE u.load_id <> c.load_id;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.vote joins unit and option of different loads: %.', bad;
            END IF;

            SELECT string_agg(format('(unit_id=%s, option_id=%s)', unit_id, option_id), ', ' ORDER BY unit_id, option_id)
            INTO bad
            FROM wahlen.vote
            WHERE votes IS NULL AND printed_share IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.vote rows have neither votes nor printed_share: %.', bad;
            END IF;

            SELECT string_agg(
                format('(load_id=%s, option_id=%s, option_load_id=%s, unit_id=%s, unit_load_id=%s)',
                       s.load_id, s.option_id, c.load_id, COALESCE(s.unit_id::text, 'NULL'), COALESCE(u.load_id::text, 'NULL')),
                ', ' ORDER BY s.load_id, s.option_id
            ) INTO bad
            FROM wahlen.seat s
            JOIN wahlen.option o ON o.id = s.option_id
            JOIN wahlen.contest c ON c.id = o.contest_id
            LEFT JOIN wahlen.unit u ON u.id = s.unit_id
            WHERE s.load_id <> c.load_id OR (s.unit_id IS NOT NULL AND s.load_id <> u.load_id);
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.seat joins option or unit of another load: %.', bad;
            END IF;

            SELECT string_agg(
                format('(place_id=%s, place_municipality_id=%s, unit_id=%s, unit_municipality_id=%s)',
                       pu.place_id, p.municipality_id, pu.unit_id, e.area_id),
                ', ' ORDER BY pu.place_id, pu.unit_id
            ) INTO bad
            FROM wahlen.place_unit pu
            JOIN wahlen.place p ON p.id = pu.place_id
            JOIN wahlen.unit u ON u.id = pu.unit_id
            JOIN wahlen.load l ON l.id = u.load_id
            JOIN wahlen.election e ON e.id = l.election_id
            WHERE p.municipality_id <> e.area_id;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.place_unit holds a unit of another municipality: %.', bad;
            END IF;

            SELECT string_agg(
                format('(reference_load_id=%s, contest_kind=%L, contest_position=%s, basis=%L, option_position=%s)',
                       rv.reference_load_id, rv.contest_kind, rv.contest_position, rv.basis, rv.option_position),
                ', ' ORDER BY rv.reference_load_id, rv.contest_kind, rv.contest_position, rv.basis, rv.option_position
            ) INTO bad
            FROM wahlen.reference_vote rv
            LEFT JOIN wahlen.reference_turnout rt
              ON rt.reference_load_id = rv.reference_load_id
             AND rt.contest_kind = rv.contest_kind
             AND rt.contest_position = rv.contest_position
             AND rt.basis = rv.basis
            WHERE rt.reference_load_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.reference_vote rows lack a matching wahlen.reference_turnout row: %.', bad;
            END IF;
        END
        $$
        """,
        """
        DO $$
        DECLARE
            bad text;
        BEGIN
            SELECT string_agg(format('(release_id=%s, ars=%L, slug=%L)', release_id, ars, slug), ', ' ORDER BY release_id, ars, slug)
            INTO bad FROM published.wahlen_election WHERE runs_after_slug = slug;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_election violates ck_pub_wahlen_election_runs_after_not_self: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%L, election_slug=%L, unit_key=%L, contest_kind=%L, contest_position=%s, option_position=%s)',
                   release_id, ars, election_slug, unit_key, contest_kind, contest_position, option_position), ', '
                   ORDER BY release_id, ars, election_slug, unit_key, contest_kind, contest_position, option_position)
            INTO bad FROM published.wahlen_vote WHERE votes IS NULL AND printed_share IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_vote rows have neither votes nor printed_share: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, runs_after_slug=%s)', c.release_id, c.ars, c.runs_after_slug), ', ' ORDER BY c.release_id, c.ars, c.runs_after_slug)
            INTO bad FROM published.wahlen_election c LEFT JOIN published.wahlen_election p ON p.release_id = c.release_id AND p.ars = c.ars AND p.slug = c.runs_after_slug
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.runs_after_slug IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_election violates fk_pub_wahlen_election_runs_after: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s)', c.release_id, c.ars, c.election_slug), ', ' ORDER BY c.release_id, c.ars, c.election_slug)
            INTO bad FROM published.wahlen_option c LEFT JOIN published.wahlen_election p ON p.release_id = c.release_id AND p.ars = c.ars AND p.slug = c.election_slug
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_option violates fk_pub_wahlen_option_election: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s)', c.release_id, c.ars, c.election_slug), ', ' ORDER BY c.release_id, c.ars, c.election_slug)
            INTO bad FROM published.wahlen_election_note c LEFT JOIN published.wahlen_election p ON p.release_id = c.release_id AND p.ars = c.ars AND p.slug = c.election_slug
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_election_note violates fk_pub_wahlen_enote_election: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s)', c.release_id, c.ars, c.election_slug), ', ' ORDER BY c.release_id, c.ars, c.election_slug)
            INTO bad FROM published.wahlen_unit c LEFT JOIN published.wahlen_election p ON p.release_id = c.release_id AND p.ars = c.ars AND p.slug = c.election_slug
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_unit violates fk_pub_wahlen_unit_election: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, place_slug=%s)', c.release_id, c.ars, c.place_slug), ', ' ORDER BY c.release_id, c.ars, c.place_slug)
            INTO bad FROM published.wahlen_unit c LEFT JOIN published.wahlen_place p ON p.release_id = c.release_id AND p.ars = c.ars AND p.place_slug = c.place_slug
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.place_slug IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_unit violates fk_pub_wahlen_unit_place: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s, unit_key=%s)', c.release_id, c.ars, c.election_slug, c.unit_key), ', ' ORDER BY c.release_id, c.ars, c.election_slug, c.unit_key)
            INTO bad FROM published.wahlen_turnout c LEFT JOIN published.wahlen_unit p ON p.release_id = c.release_id AND p.ars = c.ars AND p.election_slug = c.election_slug AND p.unit_key = c.unit_key
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND c.unit_key IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_turnout violates fk_pub_wahlen_turnout_unit: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s, unit_key=%s)', c.release_id, c.ars, c.election_slug, c.unit_key), ', ' ORDER BY c.release_id, c.ars, c.election_slug, c.unit_key)
            INTO bad FROM published.wahlen_vote c LEFT JOIN published.wahlen_unit p ON p.release_id = c.release_id AND p.ars = c.ars AND p.election_slug = c.election_slug AND p.unit_key = c.unit_key
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND c.unit_key IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_vote violates fk_pub_wahlen_vote_unit: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s, contest_kind=%s, contest_position=%s, option_position=%s)', c.release_id, c.ars, c.election_slug, c.contest_kind, c.contest_position, c.option_position), ', ' ORDER BY c.release_id, c.ars, c.election_slug, c.contest_kind, c.contest_position, c.option_position)
            INTO bad FROM published.wahlen_vote c LEFT JOIN published.wahlen_option p ON p.release_id = c.release_id AND p.ars = c.ars AND p.election_slug = c.election_slug AND p.contest_kind = c.contest_kind AND p.contest_position = c.contest_position AND p.option_position = c.option_position
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND c.contest_kind IS NOT NULL AND c.contest_position IS NOT NULL AND c.option_position IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_vote violates fk_pub_wahlen_vote_option: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s, contest_kind=%s, contest_position=%s, option_position=%s)', c.release_id, c.ars, c.election_slug, c.contest_kind, c.contest_position, c.option_position), ', ' ORDER BY c.release_id, c.ars, c.election_slug, c.contest_kind, c.contest_position, c.option_position)
            INTO bad FROM published.wahlen_seat c LEFT JOIN published.wahlen_option p ON p.release_id = c.release_id AND p.ars = c.ars AND p.election_slug = c.election_slug AND p.contest_kind = c.contest_kind AND p.contest_position = c.contest_position AND p.option_position = c.option_position
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND c.contest_kind IS NOT NULL AND c.contest_position IS NOT NULL AND c.option_position IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_seat violates fk_pub_wahlen_seat_option: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s, unit_key=%s)', c.release_id, c.ars, c.election_slug, c.unit_key), ', ' ORDER BY c.release_id, c.ars, c.election_slug, c.unit_key)
            INTO bad FROM published.wahlen_seat c LEFT JOIN published.wahlen_unit p ON p.release_id = c.release_id AND p.ars = c.ars AND p.election_slug = c.election_slug AND p.unit_key = c.unit_key
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND c.unit_key IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_seat violates fk_pub_wahlen_seat_unit: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s)', c.release_id, c.ars, c.election_slug), ', ' ORDER BY c.release_id, c.ars, c.election_slug)
            INTO bad FROM published.wahlen_source c LEFT JOIN published.wahlen_election p ON p.release_id = c.release_id AND p.ars = c.ars AND p.slug = c.election_slug
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_source violates fk_pub_wahlen_source_election: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, election_slug=%s, source_id=%s)', c.release_id, c.ars, c.election_slug, c.source_id), ', ' ORDER BY c.release_id, c.ars, c.election_slug, c.source_id)
            INTO bad FROM published.wahlen_check c LEFT JOIN published.wahlen_source p ON p.release_id = c.release_id AND p.ars = c.ars AND p.election_slug = c.election_slug AND p.source_id = c.source_id
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.election_slug IS NOT NULL AND c.source_id IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_check violates fk_pub_wahlen_check_source: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, area_key=%s, election_slug=%s, contest_kind=%s, contest_position=%s, basis=%s)', c.release_id, c.area_key, c.election_slug, c.contest_kind, c.contest_position, c.basis), ', ' ORDER BY c.release_id, c.area_key, c.election_slug, c.contest_kind, c.contest_position, c.basis)
            INTO bad FROM published.wahlen_reference c LEFT JOIN published.wahlen_reference_turnout p ON p.release_id = c.release_id AND p.area_key = c.area_key AND p.election_slug = c.election_slug AND p.contest_kind = c.contest_kind AND p.contest_position = c.contest_position AND p.basis = c.basis
            WHERE c.release_id IS NOT NULL AND c.area_key IS NOT NULL AND c.election_slug IS NOT NULL AND c.contest_kind IS NOT NULL AND c.contest_position IS NOT NULL AND c.basis IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_reference violates fk_pub_wahlen_ref_turnout: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, direct_vote_position=%s)', c.release_id, c.ars, c.direct_vote_position), ', ' ORDER BY c.release_id, c.ars, c.direct_vote_position)
            INTO bad FROM published.wahlen_direct_vote_option c LEFT JOIN published.wahlen_direct_vote p ON p.release_id = c.release_id AND p.ars = c.ars AND p.position = c.direct_vote_position
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.direct_vote_position IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_direct_vote_option violates fk_pub_wahlen_dv_opt_vote: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, direct_vote_position=%s)', c.release_id, c.ars, c.direct_vote_position), ', ' ORDER BY c.release_id, c.ars, c.direct_vote_position)
            INTO bad FROM published.wahlen_direct_vote_result c LEFT JOIN published.wahlen_direct_vote p ON p.release_id = c.release_id AND p.ars = c.ars AND p.position = c.direct_vote_position
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.direct_vote_position IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_direct_vote_result violates fk_pub_wahlen_dv_res_vote: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, direct_vote_position=%s, result_position=%s)', c.release_id, c.ars, c.direct_vote_position, c.result_position), ', ' ORDER BY c.release_id, c.ars, c.direct_vote_position, c.result_position)
            INTO bad FROM published.wahlen_direct_vote_count c LEFT JOIN published.wahlen_direct_vote_result p ON p.release_id = c.release_id AND p.ars = c.ars AND p.direct_vote_position = c.direct_vote_position AND p.result_position = c.result_position
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.direct_vote_position IS NOT NULL AND c.result_position IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_direct_vote_count violates fk_pub_wahlen_dv_cnt_res: %.', bad;
            END IF;
            SELECT string_agg(format('(release_id=%s, ars=%s, direct_vote_position=%s, option_position=%s)', c.release_id, c.ars, c.direct_vote_position, c.option_position), ', ' ORDER BY c.release_id, c.ars, c.direct_vote_position, c.option_position)
            INTO bad FROM published.wahlen_direct_vote_count c LEFT JOIN published.wahlen_direct_vote_option p ON p.release_id = c.release_id AND p.ars = c.ars AND p.direct_vote_position = c.direct_vote_position AND p.option_position = c.option_position
            WHERE c.release_id IS NOT NULL AND c.ars IS NOT NULL AND c.direct_vote_position IS NOT NULL AND c.option_position IS NOT NULL AND p.release_id IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_direct_vote_count violates fk_pub_wahlen_dv_cnt_opt: %.', bad;
            END IF;
        END
        $$
        """,
        """
        DO $$
        DECLARE
            bad text;
        BEGIN
            SELECT string_agg(format('(key=%L, successor_of=%L)', p.key, p.successor_of), ', ' ORDER BY p.key)
            INTO bad
            FROM wahlen.party p
            JOIN wahlen.party pred ON pred.key = p.successor_of
            WHERE p.is_local IS FALSE AND pred.is_local IS NULL;
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot upgrade migration 0049: nationwide wahlen.party rows continue a local party: %.', bad;
            END IF;
        END
        $$
        """,
    )
)


def _expand_privs(priv_text: str, full_set: frozenset[str]) -> set[str]:
    result: set[str] = set()
    for raw in priv_text.split(","):
        token = " ".join(raw.upper().split())
        if not token:
            continue
        if token in {"ALL", "ALL PRIVILEGES"}:
            result.update(full_set)
        else:
            result.add(token)
    return result


def _resolve_grantees(grantees_text: str, roles: tuple[str, ...]) -> list[str]:
    """Expand grantees, treating ``PUBLIC`` as every platform role and rejecting unknown roles."""
    role_set = set(roles)
    resolved: list[str] = []
    for raw in grantees_text.split(","):
        name = raw.strip()
        if not name:
            continue
        if name.upper() == "PUBLIC":
            resolved.extend(roles)
        elif name in role_set:
            resolved.append(name)
        elif name == "malenter_owner":
            continue
        else:
            raise AssertionError(f"Unrecognised privilege grantee {name!r} in {grantees_text!r}")
    return resolved


def _evaluate_migration_privileges(
    upgrade_sql: str,
    roles: tuple[str, ...],
) -> tuple[
    dict[str, dict[str, frozenset[str]]],
    dict[str, dict[str, frozenset[str]]],
    dict[str, dict[str, frozenset[str]]],
    dict[tuple[str, str], dict[str, frozenset[str]]],
    dict[tuple[str, str], dict[str, frozenset[str]]],
    dict[str, str],
]:
    """Replay offline upgrade DDL and compute relation, sequence, schema, default privileges and owners."""
    relations: dict[str, dict[str, set[str]]] = {}
    relation_owners: dict[str, str] = {}
    sequences: dict[str, dict[str, set[str]]] = {}
    schemas: dict[str, dict[str, set[str]]] = {
        "public": {r: set() for r in roles},
    }
    default_tables: dict[tuple[str, str], dict[str, set[str]]] = {}
    default_sequences: dict[tuple[str, str], dict[str, set[str]]] = {}

    active_role = "__migrator__"

    create_schema_re = re.compile(r"^CREATE\s+SCHEMA\s+([a-z_][a-z0-9_]*)$", re.IGNORECASE)
    create_table_re = re.compile(
        r"^CREATE\s+TABLE\s+([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\s*\((.*)\)$",
        re.IGNORECASE | re.DOTALL,
    )
    serial_col_re = re.compile(r"^\s*([a-z_][a-z0-9_]*)\s+serial\b", re.IGNORECASE | re.MULTILINE)
    create_view_re = re.compile(
        r"^CREATE\s+VIEW\s+([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\s+AS\b",
        re.IGNORECASE,
    )
    set_role_re = re.compile(
        r"^SET\s+(?:LOCAL\s+|SESSION\s+)?ROLE\s+([a-z_][a-z0-9_]*)$",
        re.IGNORECASE,
    )
    reset_role_re = re.compile(r"^RESET\s+ROLE$", re.IGNORECASE)
    acl_re = re.compile(
        r"^(GRANT|REVOKE)\s+([A-Z,\s]+?)\s+ON\s+"
        r"(SCHEMA|TABLE|SEQUENCE|ALL\s+TABLES\s+IN\s+SCHEMA|ALL\s+SEQUENCES\s+IN\s+SCHEMA)\s+"
        r"(.+?)\s+(?:TO|FROM)\s+(.+)$",
        re.IGNORECASE,
    )
    default_priv_re = re.compile(
        r"^ALTER\s+DEFAULT\s+PRIVILEGES\s+"
        r"(?:FOR\s+(?:ROLE|USER)\s+([a-z_][a-z0-9_]*)\s+)?"
        r"IN\s+SCHEMA\s+([a-z_][a-z0-9_]*)\s+"
        r"(GRANT|REVOKE)\s+([A-Z,\s]+?)\s+ON\s+(TABLES|SEQUENCES)\s+"
        r"(?:TO|FROM)\s+(.+)$",
        re.IGNORECASE,
    )
    alter_owner_re = re.compile(
        r"^ALTER\s+(SCHEMA|TABLE|VIEW|SEQUENCE)\s+(\S+)\s+OWNER\s+TO\s+([a-z_][a-z0-9_]*)$",
        re.IGNORECASE,
    )
    alter_add_serial_re = re.compile(
        r"^ALTER\s+TABLE\s+([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\s+"
        r"ADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-z_][a-z0-9_]*)\s+serial\b",
        re.IGNORECASE,
    )

    for raw_stmt in _split_sql_statements(upgrade_sql):
        lines = [line for line in raw_stmt.splitlines() if not line.lstrip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if not stmt:
            continue
        compact = " ".join(stmt.split())
        upper = compact.upper()

        if match := set_role_re.match(compact):
            active_role = match.group(1)
            continue
        if reset_role_re.match(compact):
            active_role = "__migrator__"
            continue

        if match := create_schema_re.match(compact):
            schemas.setdefault(match.group(1), {r: set() for r in roles})
            continue

        if match := create_table_re.match(stmt):
            schema_name, table_name, body = match.groups()
            fqname = f"{schema_name}.{table_name}"
            inherited_table = default_tables.get((active_role, schema_name), {})
            relations[fqname] = {r: set(inherited_table.get(r, set())) for r in roles}
            relation_owners[fqname] = active_role
            inherited_seq = default_sequences.get((active_role, schema_name), {})
            for col_match in serial_col_re.finditer(body):
                seq_fqname = f"{schema_name}.{table_name}_{col_match.group(1)}_seq"
                sequences[seq_fqname] = {r: set(inherited_seq.get(r, set())) for r in roles}
            continue

        if match := create_view_re.match(compact):
            schema_name, view_name = match.groups()
            fqname = f"{schema_name}.{view_name}"
            inherited_table = default_tables.get((active_role, schema_name), {})
            relations[fqname] = {r: set(inherited_table.get(r, set())) for r in roles}
            relation_owners[fqname] = active_role
            continue

        if match := alter_add_serial_re.match(compact):
            schema_name, table_name, col_name = match.groups()
            seq_fqname = f"{schema_name}.{table_name}_{col_name}_seq"
            inherited_seq = default_sequences.get((active_role, schema_name), {})
            sequences[seq_fqname] = {r: set(inherited_seq.get(r, set())) for r in roles}
            continue

        if upper.startswith("DO "):
            assert compact in _ALLOWED_UPGRADE_DO_BLOCKS, (
                f"Unallowlisted DO block in upgrade SQL: {compact}"
            )
            continue

        if upper.startswith(("ALTER ROLE ", "ALTER USER ")):
            raise AssertionError(f"Role-altering statement forbidden in privilege check: {compact}")

        if owner_match := alter_owner_re.match(compact):
            obj_kind, obj_name, new_owner = owner_match.groups()
            assert new_owner == "malenter_owner", (
                f"Unexpected object owner {new_owner!r} in {compact}"
            )
            if obj_kind.upper() in {"TABLE", "VIEW"}:
                relation_owners[obj_name] = new_owner
            continue
        if " OWNER TO " in upper:
            raise AssertionError(f"Unparsed OWNER TO statement: {compact}")

        if upper.startswith("ALTER DEFAULT PRIVILEGES"):
            dp_match = default_priv_re.match(compact)
            assert dp_match is not None, f"Unparsed ALTER DEFAULT PRIVILEGES statement: {compact}"
            for_role, schema_name, action, priv_text, obj_kind, grantees_text = dp_match.groups()
            target_owner = for_role or active_role
            grantees = _resolve_grantees(grantees_text, roles)
            if obj_kind.upper() == "TABLES":
                privs = _expand_privs(priv_text, _ALL_TABLE_PRIVS)
                store = default_tables
            else:
                privs = _expand_privs(priv_text, _ALL_SEQUENCE_PRIVS)
                store = default_sequences
            bucket = store.setdefault((target_owner, schema_name), {r: set() for r in roles})
            for grantee in grantees:
                if action.upper() == "GRANT":
                    bucket[grantee].update(privs)
                else:
                    bucket[grantee].difference_update(privs)
            if not any(bucket.values()):
                del store[(target_owner, schema_name)]
            continue

        if not (upper.startswith("GRANT ") or upper.startswith("REVOKE ")):
            continue

        acl_match = acl_re.match(compact)
        assert acl_match is not None, f"Unrecognised privilege statement: {compact}"

        action, priv_text, target_kind, targets_text, grantees_text = acl_match.groups()
        grantees = _resolve_grantees(grantees_text, roles)
        if not grantees:
            continue

        kind = " ".join(target_kind.upper().split())
        targets = [t.strip() for t in targets_text.split(",") if t.strip()]

        if kind == "SCHEMA":
            privs = _expand_privs(priv_text, _ALL_SCHEMA_PRIVS)
            buckets = [schemas.setdefault(t, {r: set() for r in roles}) for t in targets]
        elif kind == "TABLE":
            privs = _expand_privs(priv_text, _ALL_TABLE_PRIVS)
            buckets = [relations[t] for t in targets]
        elif kind == "SEQUENCE":
            privs = _expand_privs(priv_text, _ALL_SEQUENCE_PRIVS)
            buckets = [sequences[t] for t in targets]
        elif kind == "ALL TABLES IN SCHEMA":
            privs = _expand_privs(priv_text, _ALL_TABLE_PRIVS)
            buckets = [
                priv_map for fq, priv_map in relations.items() if fq.split(".")[0] in targets
            ]
        elif kind == "ALL SEQUENCES IN SCHEMA":
            privs = _expand_privs(priv_text, _ALL_SEQUENCE_PRIVS)
            buckets = [
                priv_map for fq, priv_map in sequences.items() if fq.split(".")[0] in targets
            ]
        else:
            raise AssertionError(f"Unhandled privilege target kind {kind!r}: {compact}")

        for bucket in buckets:
            for grantee in grantees:
                if action.upper() == "GRANT":
                    bucket[grantee].update(privs)
                else:
                    bucket[grantee].difference_update(privs)

    return (
        {fq: {r: frozenset(p) for r, p in m.items()} for fq, m in relations.items()},
        {fq: {r: frozenset(p) for r, p in m.items()} for fq, m in sequences.items()},
        {s: {r: frozenset(p) for r, p in m.items()} for s, m in schemas.items()},
        {k: {r: frozenset(p) for r, p in m.items()} for k, m in default_tables.items()},
        {k: {r: frozenset(p) for r, p in m.items()} for k, m in default_sequences.items()},
        dict(relation_owners),
    )


def _assert_sql_matches_privilege_contract(
    upgrade_sql: str,
    role_privilege_contract: Any,
) -> None:
    (
        actual_relations,
        actual_sequences,
        actual_schemas,
        actual_default_tables,
        actual_default_sequences,
        _,
    ) = _evaluate_migration_privileges(
        upgrade_sql,
        role_privilege_contract.roles,
    )
    assert actual_relations == role_privilege_contract.relations
    assert actual_sequences == role_privilege_contract.sequences
    assert actual_schemas == role_privilege_contract.schemas
    assert actual_default_tables == role_privilege_contract.default_tables
    assert actual_default_sequences == role_privilege_contract.default_sequences


@pytest.mark.unit
def test_migration_history_matches_pinned_table_by_table_role_privilege_contract(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Offline DDL replay pins every right of all three roles table by table."""
    declared_tables = {spec["table"] for _, spec in _load_specs(spec_tables_dir)}
    assert declared_tables.issubset(role_privilege_contract.relations), (
        f"Declared tables missing from privilege contract: "
        f"{sorted(declared_tables - set(role_privilege_contract.relations))}"
    )

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    _assert_sql_matches_privilege_contract(upgrade_buf.getvalue(), role_privilege_contract)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("case_name", "extra_sql"),
    [
        ("direct table grant", "GRANT UPDATE ON TABLE core.area TO malenter_loader;"),
        ("schema grant to PUBLIC", "GRANT USAGE ON SCHEMA core TO PUBLIC;"),
        ("table grant to PUBLIC", "GRANT SELECT ON TABLE core.area TO PUBLIC;"),
        (
            "schema-wide table grant to PUBLIC",
            "GRANT SELECT ON ALL TABLES IN SCHEMA core, haushalt TO PUBLIC;",
        ),
        (
            "widened default privileges",
            "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA core "
            "GRANT INSERT ON TABLES TO malenter_api;",
        ),
        ("changed table owner", "ALTER TABLE core.area OWNER TO malenter_api;"),
        (
            "DO block granting to PUBLIC",
            "DO $$ BEGIN EXECUTE 'GRANT SELECT ON TABLE core.area TO PUBLIC'; END $$;",
        ),
        ("ALTER ROLE escalation", "ALTER ROLE malenter_api SUPERUSER;"),
        ("role membership grant", "GRANT malenter_loader TO malenter_api;"),
        (
            "unlisted table created under owner",
            "SET LOCAL ROLE malenter_owner; "
            "CREATE TABLE core.unlisted (id serial PRIMARY KEY); "
            "RESET ROLE;",
        ),
    ],
)
def test_privilege_replay_catches_all_widening_vectors(
    role_privilege_contract: Any,
    case_name: str,
    extra_sql: str,
) -> None:
    """The offline privilege replay must fail on every way a later revision can widen rights."""
    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    mutated_sql = f"{upgrade_buf.getvalue()}\n{extra_sql}\n"
    with pytest.raises(AssertionError, match=r".+"):
        _assert_sql_matches_privilege_contract(mutated_sql, role_privilege_contract)


@pytest.mark.unit
def test_privilege_replay_applies_default_privileges_to_tables_created_after_0003(
    role_privilege_contract: Any,
) -> None:
    """Tables and serial sequences created under ``malenter_owner`` inherit its default grants."""
    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    with_new_table = (
        f"{upgrade_buf.getvalue()}\n"
        "SET LOCAL ROLE malenter_owner;\n"
        "CREATE TABLE published.future_item (id serial PRIMARY KEY);\n"
        "RESET ROLE;\n"
    )
    relations, sequences, _, _, _, _ = _evaluate_migration_privileges(
        with_new_table,
        role_privilege_contract.roles,
    )
    assert relations["published.future_item"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }
    assert sequences["published.future_item_id_seq"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"USAGE", "SELECT"}),
        "malenter_api": frozenset(),
    }


def _assert_post_0003_relation_ddl_switches_owner(upgrade_sql: str) -> None:
    """Verify every revision after 0003 wraps platform relation DDL in SET LOCAL ROLE + RESET ROLE."""
    platform_create_re = re.compile(
        r"^CREATE\s+(?:TABLE|VIEW|SEQUENCE)\s+(?:IF\s+NOT\s+EXISTS\s+)?"
        r"(core|haushalt|bevoelkerung|finanzstatistik|intake|published|termine|wahlen)\.",
        re.IGNORECASE,
    )
    set_owner_re = re.compile(
        r"^SET\s+LOCAL\s+ROLE\s+malenter_owner$",
        re.IGNORECASE,
    )
    reset_role_re = re.compile(r"^RESET\s+ROLE$", re.IGNORECASE)
    version_update_re = re.compile(r"^UPDATE\s+alembic_version\b", re.IGNORECASE)
    rev_header_re = re.compile(r"^--\s*Running\s+upgrade\s+\S*\s*->\s*(\S+)", re.MULTILINE)

    in_post_0003 = False
    current_rev = ""
    as_owner = False

    for raw_stmt in _split_sql_statements(upgrade_sql):
        if rev_match := rev_header_re.search(raw_stmt):
            current_rev = rev_match.group(1)
            in_post_0003 = current_rev not in {"0001", "0002", "0003"}
        lines = [line for line in raw_stmt.splitlines() if not line.lstrip().startswith("--")]
        stmt = " ".join("\n".join(lines).split())
        if not stmt or not in_post_0003:
            continue

        if set_owner_re.match(stmt):
            as_owner = True
            continue
        if reset_role_re.match(stmt):
            as_owner = False
            continue
        if platform_create_re.match(stmt):
            assert as_owner, (
                f"Revision {current_rev} creates a platform relation without "
                f"SET LOCAL ROLE malenter_owner: {stmt}"
            )
            continue
        if version_update_re.match(stmt):
            assert not as_owner, (
                f"Revision {current_rev} did not RESET ROLE before updating alembic_version"
            )

    assert not as_owner, (
        f"Revision {current_rev} left SET LOCAL ROLE malenter_owner active without RESET ROLE"
    )


@pytest.mark.unit
def test_revisions_after_0003_creating_relations_switch_to_owner_and_reset() -> None:
    """Any post-0003 revision creating relations must switch to ``malenter_owner`` and reset."""
    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    _assert_post_0003_relation_ddl_switches_owner(upgrade_buf.getvalue())

    compliant_0004 = """
    -- Running upgrade 0003 -> 0004
    SET LOCAL ROLE malenter_owner;
    CREATE TABLE published.example (id serial PRIMARY KEY);
    RESET ROLE;
    UPDATE alembic_version SET version_num='0004' WHERE alembic_version.version_num = '0003';
    """
    _assert_post_0003_relation_ddl_switches_owner(compliant_0004)

    missing_set_role = """
    -- Running upgrade 0003 -> 0004
    CREATE TABLE published.example (id serial PRIMARY KEY);
    UPDATE alembic_version SET version_num='0004' WHERE alembic_version.version_num = '0003';
    """
    with pytest.raises(AssertionError, match="SET LOCAL ROLE malenter_owner"):
        _assert_post_0003_relation_ddl_switches_owner(missing_set_role)

    missing_reset_role = """
    -- Running upgrade 0003 -> 0004
    SET LOCAL ROLE malenter_owner;
    CREATE TABLE published.example (id serial PRIMARY KEY);
    UPDATE alembic_version SET version_num='0004' WHERE alembic_version.version_num = '0003';
    """
    with pytest.raises(AssertionError, match="RESET ROLE"):
        _assert_post_0003_relation_ddl_switches_owner(missing_reset_role)


@pytest.mark.unit
def test_migration_comments_match_every_declared_table_and_column(
    spec_tables_dir: Path,
) -> None:
    """Offline upgrade SQL carries exact ``COMMENT ON`` descriptions for every table and column."""
    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    table_comment_re = re.compile(
        r"^COMMENT\s+ON\s+TABLE\s+(\S+)\s+IS\s+'((?:''|[^'])*)'$",
        re.IGNORECASE | re.DOTALL,
    )
    col_comment_re = re.compile(
        r"^COMMENT\s+ON\s+COLUMN\s+(\S+)\s+IS\s+'((?:''|[^'])*)'$",
        re.IGNORECASE | re.DOTALL,
    )
    table_comments: dict[str, str] = {}
    col_comments: dict[str, str] = {}
    for raw_stmt in _split_sql_statements(upgrade_buf.getvalue()):
        lines = [line for line in raw_stmt.splitlines() if not line.lstrip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if match := table_comment_re.match(stmt):
            table_comments[match.group(1)] = match.group(2).replace("''", "'")
        elif match := col_comment_re.match(stmt):
            col_comments[match.group(1)] = match.group(2).replace("''", "'")

    for _, spec in _load_specs(spec_tables_dir):
        table = spec["table"]
        expected_table = " ".join(spec["description"].split())
        assert table_comments.get(table) == expected_table, f"{table}: COMMENT ON TABLE mismatch"
        for col in spec["columns"]:
            fqcol = f"{table}.{col['name']}"
            expected_col = " ".join(col["description"].split())
            assert col_comments.get(fqcol) == expected_col, f"{fqcol}: COMMENT ON COLUMN mismatch"


@pytest.mark.unit
def test_annual_accounts_migration_adds_carryover_cents_and_checks_table(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0007 specs and replayed privileges declare carryover, cents, and checks table."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}

    haushalt_amount_cols = {c["name"]: c for c in specs_by_table["haushalt.amount"]["columns"]}
    assert "carryover" in haushalt_amount_cols["kind"]["codes"]
    assert haushalt_amount_cols["amount_cents"]["type"] == "bigint"
    assert haushalt_amount_cols["amount_cents"]["nullable"] is True

    published_amount_cols = {
        c["name"]: c for c in specs_by_table["published.haushalt_amount"]["columns"]
    }
    assert "carryover" in published_amount_cols["kind"]["codes"]
    assert "published.haushalt_accounts_check" in specs_by_table

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["published.haushalt_accounts_check"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }


@pytest.mark.unit
def test_corrections_migration_adds_published_haushalt_correction_with_expected_privileges(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0008 declares published.haushalt_correction with release write and API read."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.haushalt_correction" in specs_by_table
    cols = {c["name"]: c for c in specs_by_table["published.haushalt_correction"]["columns"]}
    assert cols["kind"]["codes"] == ["amend", "refile", "zero_table"]
    assert cols["statement"]["codes"] == ["result", "financial"]
    assert cols["column_kind"]["codes"] == ["result", "plan", "commitment"]
    assert cols["column_kind"]["nullable"] is True
    assert cols["printed_eur"]["nullable"] is True
    assert cols["corrected_eur"]["nullable"] is True

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["published.haushalt_correction"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }


@pytest.mark.unit
def test_migration_0007_downgrade_switches_owner_and_deletes_carryover_before_narrowing() -> None:
    """Revision 0007 downgrade runs under malenter_owner and purges carryover rows before CHECK."""
    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0007:0006", sql=True)

    stmts = [
        " ".join(
            line.strip()
            for line in raw.splitlines()
            if line.strip() and not line.lstrip().startswith("--")
        )
        for raw in _split_sql_statements(downgrade_buf.getvalue())
    ]
    body = [
        s for s in stmts if s and not s.startswith(("BEGIN", "COMMIT", "UPDATE alembic_version"))
    ]

    assert body[0].upper() == "SET LOCAL ROLE MALENTER_OWNER"
    assert body[-1].upper() == "RESET ROLE"

    del_pub = next(
        (
            i
            for i, s in enumerate(body)
            if "DELETE FROM published.haushalt_amount" in s and "'carryover'" in s
        ),
        None,
    )
    add_pub = next(
        (
            i
            for i, s in enumerate(body)
            if "ALTER TABLE published.haushalt_amount ADD CONSTRAINT ck_haushalt_amount_kind" in s
        ),
        None,
    )
    assert del_pub is not None and add_pub is not None and del_pub < add_pub

    del_int = next(
        (
            i
            for i, s in enumerate(body)
            if "DELETE FROM haushalt.amount" in s and "'carryover'" in s
        ),
        None,
    )
    add_int = next(
        (
            i
            for i, s in enumerate(body)
            if "ALTER TABLE haushalt.amount ADD CONSTRAINT ck_amount_kind" in s
        ),
        None,
    )
    assert del_int is not None and add_int is not None and del_int < add_int


@pytest.mark.unit
def test_database_system_test_probes_cover_every_declared_code_column(
    spec_tables_dir: Path,
) -> None:
    """Every ``codes`` column in ``spec/tables/`` has a CHECK probe in ``test_database.py``."""
    import ast

    declared = {
        (spec["table"], col["name"])
        for _, spec in _load_specs(spec_tables_dir)
        for col in spec["columns"]
        if "codes" in col
    }
    sys_test = Path(__file__).resolve().parents[1] / "system" / "test_database.py"
    tree = ast.parse(sys_test.read_text(encoding="utf-8"))
    probe_keys: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.FunctionDef)
            and node.name == "test_codes_columns_accept_declared_values_and_refuse_invalid"
        ):
            for child in ast.walk(node):
                if (
                    isinstance(child, ast.AnnAssign)
                    and isinstance(child.target, ast.Name)
                    and child.target.id == "probes"
                    and isinstance(child.value, ast.Dict)
                ):
                    for key_node in child.value.keys:
                        if (
                            isinstance(key_node, ast.Tuple)
                            and len(key_node.elts) == 2
                            and all(
                                isinstance(e, ast.Constant) and isinstance(e.value, str)
                                for e in key_node.elts
                            )
                        ):
                            t_node, c_node = key_node.elts
                            assert isinstance(t_node, ast.Constant)
                            assert isinstance(c_node, ast.Constant)
                            probe_keys.add((str(t_node.value), str(c_node.value)))

    assert probe_keys == declared, f"Probe coverage mismatch: {probe_keys ^ declared}"


@pytest.mark.unit
def test_owner_switch_probe_migration_chains_cleanly_from_current_head(tmp_path: Path) -> None:
    """The owner-switch DB probe revision must derive a fresh id above current ``head``."""
    import importlib.util
    import shutil
    import warnings

    from alembic import command
    from alembic.script import ScriptDirectory

    real_head = ScriptDirectory(str(db.migrations_dir())).get_current_head()
    assert real_head is not None

    sys_test_path = Path(__file__).resolve().parents[1] / "system" / "test_database.py"
    source_text = sys_test_path.read_text(encoding="utf-8")
    # Must never hardcode the already-occupied revision id as the throwaway probe.
    assert f"{real_head}_probe_owner_switch.py" not in source_text

    spec = importlib.util.spec_from_file_location("_sys_test_database", sys_test_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    migrations_copy = tmp_path / "migrations"
    shutil.copytree(db.migrations_dir(), migrations_copy)
    head_rev, next_rev, probe_table = mod._write_owner_switch_probe_migration(migrations_copy)
    assert head_rev == real_head
    assert next_rev == f"{int(real_head) + 1:04d}"
    assert probe_table == f"_probe_{next_rev}"

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        script = ScriptDirectory(str(migrations_copy))
        heads = script.get_heads()
        rev = script.get_revision(next_rev)
    assert not [w for w in caught if "present more than once" in str(w.message)]
    assert heads == [next_rev]
    assert rev is not None and rev.down_revision == real_head

    # Offline upgrade and one-step downgrade from the probe head must both succeed cleanly.
    cfg = db.alembic_config("postgresql://user:pass@127.0.0.1:5433/malenter")
    cfg.set_main_option("script_location", str(migrations_copy))
    up_buf = io.StringIO()
    with contextlib.redirect_stdout(up_buf):
        command.upgrade(cfg, f"{real_head}:{next_rev}", sql=True)
    assert f"CREATE TABLE published.{probe_table}" in up_buf.getvalue()

    down_buf = io.StringIO()
    with contextlib.redirect_stdout(down_buf):
        command.downgrade(cfg, f"{next_rev}:{real_head}", sql=True)
    assert f"DROP TABLE IF EXISTS published.{probe_table}" in down_buf.getvalue()


@pytest.mark.unit
def test_foreign_key_column_types_match_referenced_columns(spec_tables_dir: Path) -> None:
    """Every foreign key column's declared type must be compatible with its target column."""
    specs = _load_specs(spec_tables_dir)
    col_types: dict[tuple[str, str], str] = {
        (spec["table"], col["name"]): col["type"] for _, spec in specs for col in spec["columns"]
    }

    def _canonical_fk_type(declared: str) -> str:
        return "integer" if declared == "serial" else declared

    for path, spec in specs:
        for col in spec["columns"]:
            ref = col.get("references")
            if ref is None:
                continue
            ref_schema, ref_table, ref_col = ref.split(".")
            target_type = col_types[(f"{ref_schema}.{ref_table}", ref_col)]
            assert _canonical_fk_type(col["type"]) == _canonical_fk_type(target_type), (
                f"{path.name}.{col['name']}: type {col['type']!r} is incompatible with "
                f"referenced column {ref} ({target_type!r})"
            )


@pytest.mark.unit
def test_finanzstatistik_migration_adds_schema_tables_and_expected_privileges(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0009 declares finanzstatistik.indicator and published.finanzstatistik_indicator."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "finanzstatistik.indicator" in specs_by_table
    assert "published.finanzstatistik_indicator" in specs_by_table

    ind_cols = {c["name"]: c for c in specs_by_table["finanzstatistik.indicator"]["columns"]}
    assert ind_cols["value"]["type"] == "numeric(18,2)"
    assert ind_cols["source_id"]["type"] == "text"
    assert ind_cols["source_id"]["references"] == "core.source.id"

    pub_cols = {
        c["name"]: c for c in specs_by_table["published.finanzstatistik_indicator"]["columns"]
    }
    assert pub_cols["value"]["type"] == "numeric(18,2)"
    assert pub_cols["ars"]["type"] == "char(12)"
    assert pub_cols["sha256"]["type"] == "char(64)"

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, sequences, schemas, default_tables, default_sequences, owners = (
        _evaluate_migration_privileges(
            upgrade_buf.getvalue(),
            role_privilege_contract.roles,
        )
    )
    assert schemas["finanzstatistik"] == {
        "malenter_loader": frozenset({"USAGE"}),
        "malenter_release": frozenset({"USAGE"}),
        "malenter_api": frozenset(),
    }
    assert relations["finanzstatistik.indicator"] == {
        "malenter_loader": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_release": frozenset({"SELECT"}),
        "malenter_api": frozenset(),
    }
    assert sequences["finanzstatistik.indicator_id_seq"] == {
        "malenter_loader": frozenset({"USAGE", "SELECT"}),
        "malenter_release": frozenset(),
        "malenter_api": frozenset(),
    }
    assert relations["published.finanzstatistik_indicator"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }
    assert default_tables[("malenter_owner", "finanzstatistik")] == {
        "malenter_loader": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_release": frozenset({"SELECT"}),
        "malenter_api": frozenset(),
    }
    assert default_sequences[("malenter_owner", "finanzstatistik")] == {
        "malenter_loader": frozenset({"USAGE", "SELECT"}),
        "malenter_release": frozenset(),
        "malenter_api": frozenset(),
    }
    assert owners["finanzstatistik.indicator"] == "malenter_owner"
    assert owners["published.finanzstatistik_indicator"] == "malenter_owner"


@pytest.mark.unit
def test_note_en_migration_adds_nullable_columns_and_preserves_privileges(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0010 adds nullable note_en to published.haushalt_correction and haushalt_held_back."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    corr_cols = {c["name"]: c for c in specs_by_table["published.haushalt_correction"]["columns"]}
    assert corr_cols["note_en"]["type"] == "text"
    assert corr_cols["note_en"]["nullable"] is True

    held_cols = {c["name"]: c for c in specs_by_table["published.haushalt_held_back"]["columns"]}
    assert held_cols["note_en"]["type"] == "text"
    assert held_cols["note_en"]["nullable"] is True

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["published.haushalt_correction"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }
    assert relations["published.haushalt_held_back"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0010:0009", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "ALTER TABLE published.haushalt_held_back DROP COLUMN IF EXISTS note_en" in downgrade_sql
    assert (
        "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS note_en" in downgrade_sql
    )
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_supplement_overall_migration_adds_table_with_expected_privileges_and_downgrade(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0012 adds published.haushalt_supplement_overall with release write and API read."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.haushalt_supplement_overall" in specs_by_table
    cols = {
        c["name"]: c for c in specs_by_table["published.haushalt_supplement_overall"]["columns"]
    }
    assert cols["statement"]["codes"] == ["result", "financial"]
    assert cols["kind"]["codes"] == ["result", "plan", "commitment", "carryover"]
    assert cols["fiscal_year"]["nullable"] is True
    assert cols["page"]["type"] == "integer"
    assert cols["amount_eur"]["type"] == "bigint"

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, owners = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["published.haushalt_supplement_overall"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }
    assert owners["published.haushalt_supplement_overall"] == "malenter_owner"

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0012:0011", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_supplement_overall" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_population_source_id_migration_adds_nullable_column_and_preserves_privileges(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0013 adds nullable source_id to published.bevoelkerung_population."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    pop_cols = {
        c["name"]: c for c in specs_by_table["published.bevoelkerung_population"]["columns"]
    }
    assert pop_cols["source_id"]["type"] == "text"
    assert pop_cols["source_id"]["nullable"] is True

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["published.bevoelkerung_population"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0013:0012", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert (
        "ALTER TABLE published.bevoelkerung_population DROP COLUMN IF EXISTS source_id"
        in downgrade_sql
    )
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_overall_attribution_migration_updates_constraints_and_downgrade(
    spec_tables_dir: Path,
) -> None:
    """Revision 0014 allows supplement_derived='overall_attribution' with null page and downgrades cleanly."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    cols = {c["name"]: c for c in specs_by_table["published.haushalt_amount"]["columns"]}
    assert cols["supplement_derived"]["codes"] == [
        "partial_delta",
        "upper_sum",
        "overall_attribution",
    ]

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0013:0014", sql=True)
    upgrade_sql = upgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in upgrade_sql
    assert "overall_attribution" in upgrade_sql
    assert "ck_haushalt_amount_supplement_derived" in upgrade_sql
    assert "ck_haushalt_amount_page_present" in upgrade_sql
    assert "RESET ROLE" in upgrade_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0014:0013", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "ck_haushalt_amount_supplement_derived" in downgrade_sql
    assert "ck_haushalt_amount_page_present" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_finanzstatistik_break_migration_adds_table_with_expected_privileges_and_downgrade(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0015 adds published.finanzstatistik_break with release write and API read."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.finanzstatistik_break" in specs_by_table
    cols = {c["name"]: c for c in specs_by_table["published.finanzstatistik_break"]["columns"]}
    assert cols["kind"]["codes"] == ["definition", "population_basis", "source"]
    assert cols["ars"]["type"] == "char(12)"
    assert cols["fiscal_year"]["type"] == "integer"

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, owners = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["published.finanzstatistik_break"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }
    assert owners["published.finanzstatistik_break"] == "malenter_owner"

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0015:0014", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.finanzstatistik_break" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_finanzstatistik_page_migration_adds_nullable_column_and_downgrade(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0016 adds nullable positive page to finance-statistics indicator tables."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    for table_name in ("finanzstatistik.indicator", "published.finanzstatistik_indicator"):
        cols = {c["name"]: c for c in specs_by_table[table_name]["columns"]}
        assert cols["page"]["type"] == "integer"
        assert cols["page"]["nullable"] is True

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["finanzstatistik.indicator"] == {
        "malenter_loader": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_release": frozenset({"SELECT"}),
        "malenter_api": frozenset(),
    }
    assert relations["published.finanzstatistik_indicator"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0015:0016", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "ck_finanzstatistik_indicator_page_positive" in step_sql
    assert "ck_published_finanzstatistik_indicator_page_positive" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0016:0015", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "ALTER TABLE published.finanzstatistik_indicator DROP COLUMN IF EXISTS page" in (
        downgrade_sql
    )
    assert "ALTER TABLE finanzstatistik.indicator DROP COLUMN IF EXISTS page" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_tax_overview_migration_adds_tables_with_expected_privileges_and_downgrade(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0017 adds tax-overview tables in haushalt and published with expected grants."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    for table_name in (
        "haushalt.tax_overview_table",
        "haushalt.tax_overview_amount",
        "published.haushalt_tax_overview",
        "published.haushalt_tax_overview_correction",
    ):
        assert table_name in specs_by_table

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, sequences, _, _, _, owners = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    for table_name in ("haushalt.tax_overview_table", "haushalt.tax_overview_amount"):
        assert relations[table_name] == {
            "malenter_loader": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
            "malenter_release": frozenset({"SELECT"}),
            "malenter_api": frozenset(),
        }
        assert owners[table_name] == "malenter_owner"
    assert sequences["haushalt.tax_overview_table_id_seq"] == {
        "malenter_loader": frozenset({"USAGE", "SELECT"}),
        "malenter_release": frozenset(),
        "malenter_api": frozenset(),
    }
    for table_name in (
        "published.haushalt_tax_overview",
        "published.haushalt_tax_overview_correction",
    ):
        assert relations[table_name] == {
            "malenter_loader": frozenset(),
            "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
            "malenter_api": frozenset({"SELECT"}),
        }
        assert owners[table_name] == "malenter_owner"

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0016:0017", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "CREATE TABLE haushalt.tax_overview_table" in step_sql
    assert "CREATE TABLE published.haushalt_tax_overview" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0017:0016", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_tax_overview_correction" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_tax_overview" in downgrade_sql
    assert "DROP TABLE IF EXISTS haushalt.tax_overview_amount" in downgrade_sql
    assert "DROP TABLE IF EXISTS haushalt.tax_overview_table" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_unit_relations_and_correction_metadata_migration_0018(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0018 appends unit relation, whole-budget and printed_code columns cleanly."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    unit_cols = [c["name"] for c in specs_by_table["published.haushalt_unit"]["columns"]]
    assert unit_cols[-4:] == [
        "is_whole_budget",
        "moved_to_year",
        "moved_to_key",
        "building_for_slug",
    ]
    corr_cols = [c["name"] for c in specs_by_table["published.haushalt_correction"]["columns"]]
    assert {"unit_is_whole_budget", "printed_code"}.issubset(corr_cols)

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    for table_name in ("published.haushalt_unit", "published.haushalt_correction"):
        assert relations[table_name] == {
            "malenter_loader": frozenset(),
            "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
            "malenter_api": frozenset({"SELECT"}),
        }

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0017:0018", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "ck_published_haushalt_unit_moved_to" in step_sql
    assert "ck_published_haushalt_unit_building_for" in step_sql
    assert "ck_published_haushalt_correction_printed_code" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0018:0017", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS printed_code" in (
        downgrade_sql
    )
    assert "ALTER TABLE published.haushalt_unit DROP COLUMN IF EXISTS building_for_slug" in (
        downgrade_sql
    )
    assert "ALTER TABLE published.haushalt_unit DROP COLUMN IF EXISTS is_whole_budget" in (
        downgrade_sql
    )
    assert "RESET ROLE" in downgrade_sql


def test_migration_0020_creates_published_topics_tables_and_privileges(
    role_privilege_contract: Any,
    spec_tables_dir: Path,
) -> None:
    """Revision 0020 adds published.haushalt_topic_release and published.haushalt_topic."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.haushalt_topic_release" in specs_by_table
    assert "published.haushalt_topic" in specs_by_table
    assert "published.haushalt_question_slot" in specs_by_table

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    for table_name in (
        "published.haushalt_topic_release",
        "published.haushalt_topic",
        "published.haushalt_question_slot",
    ):
        assert relations[table_name] == {
            "malenter_loader": frozenset(),
            "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
            "malenter_api": frozenset({"SELECT"}),
        }

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0019:0020", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "CREATE TABLE published.haushalt_topic_release" in step_sql
    assert "CREATE TABLE published.haushalt_topic" in step_sql
    assert "CREATE TABLE published.haushalt_question_slot" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0020:0019", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_question_slot" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_topic" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_topic_release" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


def test_migration_0021_creates_flow_and_investment_check_tables_and_privileges(
    role_privilege_contract: Any,
    spec_tables_dir: Path,
) -> None:
    """Revision 0021 adds published.haushalt_flow_check and published.haushalt_investment_check."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.haushalt_flow_check" in specs_by_table
    assert "published.haushalt_investment_check" in specs_by_table

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    for table_name in (
        "published.haushalt_flow_check",
        "published.haushalt_investment_check",
    ):
        assert relations[table_name] == {
            "malenter_loader": frozenset(),
            "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
            "malenter_api": frozenset({"SELECT"}),
        }

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0020:0021", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "CREATE TABLE published.haushalt_flow_check" in step_sql
    assert "CREATE TABLE published.haushalt_investment_check" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0021:0020", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_investment_check" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_flow_check" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


def test_migration_0022_creates_result_check_table_and_privileges(
    role_privilege_contract: Any,
    spec_tables_dir: Path,
) -> None:
    """Revision 0022 adds published.haushalt_result_check."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.haushalt_result_check" in specs_by_table

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["published.haushalt_result_check"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0021:0022", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "CREATE TABLE published.haushalt_result_check" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0022:0021", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_result_check" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


def test_migration_0023_adds_refile_printed_unit_slug(
    spec_tables_dir: Path,
) -> None:
    """Revision 0023 adds printed_unit_slug on published.haushalt_correction."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    corr_cols = {c["name"] for c in specs_by_table["published.haushalt_correction"]["columns"]}
    assert "printed_unit_slug" in corr_cols

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0022:0023", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "ADD COLUMN printed_unit_slug text" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0023:0022", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP COLUMN IF EXISTS printed_unit_slug" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


def test_migration_0024_creates_supplement_check_table_and_privileges(
    role_privilege_contract: Any,
    spec_tables_dir: Path,
) -> None:
    """Revision 0024 adds published.haushalt_supplement_check."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.haushalt_supplement_check" in specs_by_table
    supp_cols = {
        col["name"]: col for col in specs_by_table["published.haushalt_supplement_check"]["columns"]
    }
    assert supp_cols["tax_overview_verdicts"]["type"] == "jsonb"
    assert supp_cols["tax_overview_verdicts"].get("nullable", False) is False

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["published.haushalt_supplement_check"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0023:0024", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "CREATE TABLE published.haushalt_supplement_check" in step_sql
    assert "tax_overview_verdicts jsonb NOT NULL DEFAULT '[]'::jsonb" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0024:0023", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_supplement_check" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


def test_migration_0025_creates_caveat_check_and_group_columns(
    role_privilege_contract: Any,
    spec_tables_dir: Path,
) -> None:
    """Revision 0025 adds published.haushalt_caveat_check and correction group columns."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.haushalt_caveat_check" in specs_by_table
    caveat_cols = {
        col["name"]: col for col in specs_by_table["published.haushalt_caveat_check"]["columns"]
    }
    assert caveat_cols["confirmed_complete_columns"]["type"] == "jsonb"
    assert caveat_cols["confirmed_complete_columns"].get("nullable", False) is False

    corr_cols = {col["name"] for col in specs_by_table["published.haushalt_correction"]["columns"]}
    assert {
        "group_id",
        "group_title",
        "group_title_en",
        "group_reason",
        "group_reason_en",
    }.issubset(corr_cols)

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["published.haushalt_caveat_check"] == {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0024:0025", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "CREATE TABLE published.haushalt_caveat_check" in step_sql
    assert "ADD COLUMN group_id text" in step_sql
    assert "confirmed_complete_columns jsonb NOT NULL DEFAULT '[]'::jsonb" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0025:0024", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_caveat_check" in downgrade_sql
    assert "DROP COLUMN IF EXISTS group_id" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


def test_migration_0026_creates_history_and_lens_unit_checks(
    role_privilege_contract: Any,
    spec_tables_dir: Path,
) -> None:
    """Revision 0026 adds published.finanzstatistik_history_check and published.haushalt_lens_unit_check."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.finanzstatistik_history_check" in specs_by_table
    assert "published.haushalt_lens_unit_check" in specs_by_table

    hist_cols = {
        col["name"]: col
        for col in specs_by_table["published.finanzstatistik_history_check"]["columns"]
    }
    assert hist_cols["tax_rate_overlap_years"]["type"] == "jsonb"
    assert hist_cols["non_public_only_years"]["type"] == "jsonb"

    lens_cols = {
        col["name"]: col for col in specs_by_table["published.haushalt_lens_unit_check"]["columns"]
    }
    assert lens_cols["view"]["codes"] == ["in_force", "original"]
    assert lens_cols["status"]["codes"] == ["ok"]
    assert lens_cols["shared_unit_count"]["type"] == "integer"

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    expected_privs = {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }
    assert relations["published.finanzstatistik_history_check"] == expected_privs
    assert relations["published.haushalt_lens_unit_check"] == expected_privs

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0025:0026", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "CREATE TABLE published.finanzstatistik_history_check" in step_sql
    assert "CREATE TABLE published.haushalt_lens_unit_check" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0026:0025", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_lens_unit_check" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.finanzstatistik_history_check" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_migration_0027_adds_area_levels_relations_and_preserves_privileges(
    role_privilege_contract: Any,
    spec_tables_dir: Path,
) -> None:
    """Revision 0027 adds core.area_level and core.area_relation with narrow loader grants."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "core.area_level" in specs_by_table
    assert "core.area_relation" in specs_by_table

    area_cols = {col["name"]: col for col in specs_by_table["core.area"]["columns"]}
    assert area_cols["level"]["references"] == "core.area_level.code"
    assert area_cols["ars"]["nullable"] is True
    assert area_cols["key_scheme"]["codes"] == ["ars", "constituency", "unit", "local"]
    assert specs_by_table["core.area"]["unique"] == [["key_scheme", "key", "valid_from"]]

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, owners = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    assert relations["core.area_level"] == {
        "malenter_loader": frozenset({"SELECT"}),
        "malenter_release": frozenset({"SELECT"}),
        "malenter_api": frozenset(),
    }
    assert relations["core.area"] == {
        "malenter_loader": frozenset({"SELECT", "INSERT"}),
        "malenter_release": frozenset({"SELECT"}),
        "malenter_api": frozenset(),
    }
    assert relations["core.area_relation"] == {
        "malenter_loader": frozenset({"SELECT", "INSERT"}),
        "malenter_release": frozenset({"SELECT"}),
        "malenter_api": frozenset(),
    }
    assert owners["core.area_level"] == "malenter_owner"
    assert owners["core.area_relation"] == "malenter_owner"

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0026:0027", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "CREATE TABLE core.area_level" in step_sql
    assert "CREATE TABLE core.area_relation" in step_sql
    assert "UNIQUE NULLS NOT DISTINCT (key_scheme, key, valid_from)" in step_sql
    assert "ck_area_ars_key_consistency" in step_sql
    assert "ck_area_level_ars" in step_sql
    assert "ck_area_key_non_empty" in step_sql
    assert "ck_area_valid_range" in step_sql
    assert "ck_area_relation_no_self_parent" in step_sql
    assert "ck_area_relation_valid_range" in step_sql
    assert "GRANT INSERT ON TABLE core.area_relation TO malenter_loader" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0027:0026", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "Cannot downgrade migration 0027" in downgrade_sql
    assert "REVOKE INSERT ON TABLE core.area_relation FROM malenter_loader" in downgrade_sql
    assert "DROP TABLE IF EXISTS core.area_relation" in downgrade_sql
    assert "DROP TABLE IF EXISTS core.area_level" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_migration_0027_declares_area_schemes_relation_uniqueness_and_guards(
    spec_tables_dir: Path,
) -> None:
    """Migration 0027 declares the four area schemes, relation unique key, non-whitespace and short-ARS guards."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    area_cols = {col["name"]: col for col in specs_by_table["core.area"]["columns"]}
    assert area_cols["key_scheme"]["codes"] == ["ars", "constituency", "unit", "local"]

    rel_spec = specs_by_table["core.area_relation"]
    assert "primary_key" not in rel_spec
    assert rel_spec["unique"] == [["parent_id", "child_id", "hierarchy", "valid_from"]]
    rel_cols = {col["name"]: col for col in rel_spec["columns"]}
    assert rel_cols["hierarchy"]["codes"] == [
        "administrative",
        "federal",
        "state",
        "district",
        "municipal",
    ]

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0026:0027", sql=True)
    step_sql = step_buf.getvalue()
    assert "UNIQUE NULLS NOT DISTINCT (parent_id, child_id, hierarchy, valid_from)" in step_sql
    assert "'ags'" not in step_sql
    assert "'european'" not in step_sql
    assert "key ~ '\\S'" in step_sql
    assert "char_length(ars::text) <> 12" in step_sql


@pytest.mark.unit
def test_migration_0028_adds_termine_schema_tables_and_expected_privileges(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0028 adds the termine schema and its seven tables with narrow role rights."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    expected_tables = (
        "termine.run",
        "termine.place",
        "termine.organiser",
        "termine.source_record",
        "termine.event",
        "termine.occurrence",
        "termine.event_record",
    )
    for table_name in expected_tables:
        assert table_name in specs_by_table

    run_cols = {c["name"]: c for c in specs_by_table["termine.run"]["columns"]}
    assert run_cols["state"]["codes"] == [
        "ok",
        "empty",
        "unreadable",
        "not_a_calendar",
        "refused",
        "unreachable",
    ]
    occ_spec = specs_by_table["termine.occurrence"]
    assert occ_spec["unique"] == [["event_id", "original_starts_on", "original_start_time"]]

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, sequences, schemas, default_tables, default_sequences, owners = (
        _evaluate_migration_privileges(
            upgrade_buf.getvalue(),
            role_privilege_contract.roles,
        )
    )
    assert schemas["termine"] == {
        "malenter_loader": frozenset({"USAGE"}),
        "malenter_release": frozenset({"USAGE"}),
        "malenter_api": frozenset(),
    }
    for table_name in expected_tables:
        assert relations[table_name] == {
            "malenter_loader": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
            "malenter_release": frozenset({"SELECT"}),
            "malenter_api": frozenset(),
        }
        assert owners[table_name] == "malenter_owner"
    for seq_name in (
        "termine.run_id_seq",
        "termine.place_id_seq",
        "termine.organiser_id_seq",
        "termine.source_record_id_seq",
        "termine.event_id_seq",
        "termine.occurrence_id_seq",
    ):
        assert sequences[seq_name] == {
            "malenter_loader": frozenset({"USAGE", "SELECT"}),
            "malenter_release": frozenset(),
            "malenter_api": frozenset(),
        }
    assert default_tables[("malenter_owner", "termine")] == {
        "malenter_loader": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_release": frozenset({"SELECT"}),
        "malenter_api": frozenset(),
    }
    assert default_sequences[("malenter_owner", "termine")] == {
        "malenter_loader": frozenset({"USAGE", "SELECT"}),
        "malenter_release": frozenset(),
        "malenter_api": frozenset(),
    }

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0027:0028", sql=True)
    step_sql = step_buf.getvalue()
    assert "CREATE SCHEMA termine" in step_sql
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert (
        "UNIQUE NULLS NOT DISTINCT (event_id, original_starts_on, original_start_time)" in step_sql
    )
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0028:0027", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    for table_name in reversed(expected_tables):
        assert f"DROP TABLE IF EXISTS {table_name}" in downgrade_sql
    assert "DROP SCHEMA IF EXISTS termine" in downgrade_sql


@pytest.mark.unit
def test_migration_0029_creates_all_statements_checks_and_load_diagnostics(
    role_privilege_contract: Any,
    spec_tables_dir: Path,
) -> None:
    """Revision 0029 adds load diagnostics, zero_table metadata, cash check and accounts column check."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "published.haushalt_cash_check" in specs_by_table
    assert "published.haushalt_accounts_column_check" in specs_by_table

    cash_cols = {
        col["name"]: col for col in specs_by_table["published.haushalt_cash_check"]["columns"]
    }
    assert cash_cols["doc_kind"]["codes"] == ["budget_plan", "annual_accounts"]
    assert cash_cols["status"]["codes"] == [
        "ok",
        "not_comparable",
        "partial_original_basis",
        "absent",
    ]
    assert cash_cols["columns"]["type"] == "jsonb"
    assert cash_cols["breaks"]["type"] == "jsonb"

    col_chk_cols = {
        col["name"]: col
        for col in specs_by_table["published.haushalt_accounts_column_check"]["columns"]
    }
    assert col_chk_cols["role"]["codes"] == ["actual", "updated_plan", "carryover"]
    assert col_chk_cols["filled"]["type"] == "boolean"

    corr_cols = {
        col["name"]: col for col in specs_by_table["published.haushalt_correction"]["columns"]
    }
    assert "zero_table" in corr_cols["kind"]["codes"]
    assert corr_cols["printed_totals"]["type"] == "jsonb"

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, _ = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    expected_privs = {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }
    assert relations["published.haushalt_cash_check"] == expected_privs
    assert relations["published.haushalt_accounts_column_check"] == expected_privs

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0028:0029", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "CREATE TABLE published.haushalt_cash_check" in step_sql
    assert "CREATE TABLE published.haushalt_accounts_column_check" in step_sql
    assert "ADD COLUMN tax_overview_unreadable" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0029:0028", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_accounts_column_check" in downgrade_sql
    assert "DROP TABLE IF EXISTS published.haushalt_cash_check" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_migration_0030_adds_termine_event_joined_into_and_updates_comments(
    spec_tables_dir: Path,
) -> None:
    """Revision 0030 adds termine.event.joined_into, non-self check and single-source comments."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    event_cols = [c["name"] for c in specs_by_table["termine.event"]["columns"]]
    assert "joined_into" in event_cols
    assert event_cols.index("joined_into") < event_cols.index("text")
    joined_col = next(
        c for c in specs_by_table["termine.event"]["columns"] if c["name"] == "joined_into"
    )
    assert joined_col["type"] == "integer"
    assert joined_col["nullable"] is True
    assert joined_col["references"] == "termine.event.id"

    place_cols = [c["name"] for c in specs_by_table["termine.place"]["columns"]]
    assert place_cols[-1] == "declared"
    declared_col = next(
        c for c in specs_by_table["termine.place"]["columns"] if c["name"] == "declared"
    )
    assert declared_col["type"] == "boolean"
    assert declared_col.get("nullable", False) is False

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0029:0030", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert (
        "ALTER TABLE termine.event ADD COLUMN joined_into integer REFERENCES termine.event (id)"
        in step_sql
    )
    assert "ck_termine_event_joined_into_not_self" in step_sql
    assert "joined_into IS NULL OR joined_into <> id" in step_sql
    assert "CREATE INDEX ix_termine_event_joined_into" in step_sql
    assert "ALTER TABLE termine.place ADD COLUMN declared boolean NOT NULL DEFAULT true" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0030:0029", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "DROP INDEX IF EXISTS termine.ix_termine_event_joined_into" in downgrade_sql
    assert (
        "ALTER TABLE termine.event DROP CONSTRAINT IF EXISTS ck_termine_event_joined_into_not_self"
        in downgrade_sql
    )
    assert "ALTER TABLE termine.event DROP COLUMN IF EXISTS joined_into" in downgrade_sql
    assert "ALTER TABLE termine.place DROP COLUMN IF EXISTS declared" in downgrade_sql


@pytest.mark.unit
def test_migration_0031_creates_published_termine_tables_and_privileges(
    role_privilege_contract: Any,
    spec_tables_dir: Path,
) -> None:
    """Revision 0031 adds published.termine_* tables readable by malenter_api only in published."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    expected_tables = (
        "published.termine_date",
        "published.termine_feed",
        "published.termine_source",
        "published.termine_redirect",
        "published.termine_feed_tombstone",
    )
    for table_name in expected_tables:
        assert table_name in specs_by_table

    date_cols = {c["name"]: c for c in specs_by_table["published.termine_date"]["columns"]}
    assert date_cols["status"]["codes"] == ["confirmed", "tentative", "cancelled", "withdrawn"]
    assert date_cols["further_sources"]["type"] == "jsonb"
    feed_cols = {c["name"]: c for c in specs_by_table["published.termine_feed"]["columns"]}
    assert feed_cols["feed_group"]["codes"] == ["all", "topic", "village"]
    src_cols = {c["name"]: c for c in specs_by_table["published.termine_source"]["columns"]}
    assert src_cols["kind"]["codes"] == ["calendar", "page", "submission"]

    upgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(upgrade_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)

    relations, _, _, _, _, owners = _evaluate_migration_privileges(
        upgrade_buf.getvalue(),
        role_privilege_contract.roles,
    )
    expected_privs = {
        "malenter_loader": frozenset(),
        "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_api": frozenset({"SELECT"}),
    }
    for table_name in expected_tables:
        assert relations[table_name] == expected_privs
        assert owners[table_name] == "malenter_owner"

    # Confirm malenter_api still has zero access to any internal termine.* table.
    for table_name, privs in relations.items():
        if table_name.startswith("termine."):
            assert privs["malenter_api"] == frozenset()

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0030:0031", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    for table_name in expected_tables:
        assert f"CREATE TABLE {table_name}" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0031:0030", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    for table_name in expected_tables:
        assert f"DROP TABLE IF EXISTS {table_name}" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_migration_0032_adds_evidence_item_kinds_form_free_and_two_year_keys(
    spec_tables_dir: Path,
) -> None:
    """Revision 0032 adds line evidence, item_kind/account/product, form-free statuses, and two-year keys."""
    specs_by_table = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}

    line_cols = {col["name"]: col for col in specs_by_table["haushalt.line"]["columns"]}
    assert line_cols["row_no"].get("nullable") is True
    assert line_cols["page"].get("nullable") is True
    assert line_cols["source_line"]["type"] == "integer"
    assert line_cols["item_kind"]["codes"] == ["account", "product", "subrow"]
    assert line_cols["account"]["type"] == "text"
    assert line_cols["product"]["type"] == "text"

    pt_cols = {col["name"]: col for col in specs_by_table["haushalt.plan_table"]["columns"]}
    assert pt_cols["source_lines"]["type"] == "integer[]"
    assert pt_cols["form_free"]["type"] == "boolean"
    assert set(pt_cols["check_status"]["codes"]) == {
        "exact",
        "rounding",
        "sums_only",
        "unchecked",
        "failed",
        "incomplete",
    }

    amt_cols = {col["name"]: col for col in specs_by_table["published.haushalt_amount"]["columns"]}
    assert amt_cols["row_no"].get("nullable") is True
    assert amt_cols["item_kind"]["codes"] == ["account", "product", "subrow"]
    assert amt_cols["source_line"]["type"] == "integer"
    assert amt_cols["replaced_source_line"]["type"] == "integer"
    assert set(amt_cols["check_status"]["codes"]) == {"exact", "rounding", "sums_only", "unchecked"}

    assert specs_by_table["published.haushalt_document"]["primary_key"] == [
        "release_id",
        "plan_year",
        "sha256",
    ]
    assert specs_by_table["published.haushalt_cash_check"]["primary_key"] == [
        "release_id",
        "ars",
        "plan_year",
        "sha256",
    ]
    assert specs_by_table["published.haushalt_caveat_check"]["primary_key"] == [
        "release_id",
        "ars",
        "plan_year",
        "sha256",
    ]
    assert specs_by_table["published.haushalt_held_back"]["primary_key"] == [
        "release_id",
        "plan_year",
        "sha256",
        "unit_slug",
        "statement",
        "part",
    ]
    assert specs_by_table["published.haushalt_correction"]["primary_key"] == [
        "release_id",
        "plan_year",
        "sha256",
        "position",
    ]

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0031:0032", sql=True)
    step_sql = step_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in step_sql
    assert "SELECT DISTINCT ON (document_id, plan_year)" in step_sql
    assert "ADD COLUMN item_kind text" in step_sql
    assert "Migration 0032 cannot decide item_kind" in step_sql
    assert "ck_line_evidence_xor" in step_sql
    assert "sums_only" in step_sql
    assert "unchecked" in step_sql
    assert "ADD PRIMARY KEY (release_id, plan_year, sha256)" in step_sql
    assert "RESET ROLE" in step_sql

    downgrade_buf = io.StringIO()
    with contextlib.redirect_stdout(downgrade_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0032:0031", sql=True)
    downgrade_sql = downgrade_buf.getvalue()
    assert "SET LOCAL ROLE malenter_owner" in downgrade_sql
    assert "SELECT DISTINCT ON (document_id)" in downgrade_sql
    assert "DROP COLUMN IF EXISTS item_kind" in downgrade_sql
    assert "RESET ROLE" in downgrade_sql


@pytest.mark.unit
def test_med1_migration_0032_guards_against_preexisting_multi_year_document_loads() -> None:
    """MED-1: migration 0032 must refuse to silently revive superseded wrong-year loads."""
    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0031:0032", sql=True)
    step_sql = step_buf.getvalue()

    assert "count(DISTINCT l.plan_year) > 1" in step_sql
    assert "Migration 0032 cannot switch haushalt.current_load" in step_sql
    assert step_sql.index("Migration 0032 cannot switch haushalt.current_load") < (
        step_sql.index("SELECT DISTINCT ON (document_id, plan_year)")
    )


def _schema_columns_from_sql(sql_text: str) -> dict[str, dict[str, bool]]:
    """Replay CREATE/ALTER TABLE DDL into ``{table: {col: required_on_insert}}``.

    ``required_on_insert`` is True when the column is NOT NULL, not SERIAL,
    and has no DEFAULT.
    """
    tables: dict[str, dict[str, bool]] = {}
    create_re = re.compile(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-z_]+\.[a-z_]+)\s*\((.*)\)\s*$",
        re.IGNORECASE | re.DOTALL,
    )
    alter_re = re.compile(
        r"ALTER\s+TABLE\s+([a-z_]+\.[a-z_]+)\s+(.*)\s*$",
        re.IGNORECASE | re.DOTALL,
    )

    def _split_top_level_commas(body: str) -> list[str]:
        parts: list[str] = []
        depth = 0
        in_quote = False
        start = 0
        idx = 0
        while idx < len(body):
            ch = body[idx]
            if ch == "'":
                if in_quote and idx + 1 < len(body) and body[idx + 1] == "'":
                    idx += 2
                    continue
                in_quote = not in_quote
            elif not in_quote:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth = max(0, depth - 1)
                elif ch == "," and depth == 0:
                    parts.append(body[start:idx].strip())
                    start = idx + 1
            idx += 1
        tail = body[start:].strip()
        if tail:
            parts.append(tail)
        return parts

    def _col_required(col_def: str) -> bool:
        upper = col_def.upper()
        if "SERIAL" in upper or "GENERATED " in upper or " DEFAULT " in upper:
            return False
        return " NOT NULL" in upper or " PRIMARY KEY" in upper

    for raw_stmt in _split_sql_statements(sql_text):
        stmt = re.sub(r"--[^\n]*", "", raw_stmt).strip()
        m_create = create_re.match(stmt)
        if m_create:
            tname = m_create.group(1).lower()
            cols: dict[str, bool] = {}
            pk_cols: set[str] = set()
            for item in _split_top_level_commas(m_create.group(2)):
                u = item.upper()
                if u.startswith(
                    ("CONSTRAINT ", "UNIQUE ", "UNIQUE(", "CHECK ", "CHECK(", "FOREIGN KEY")
                ):
                    continue
                if u.startswith("PRIMARY KEY"):
                    pk_m = re.search(r"\(([^)]+)\)", item)
                    if pk_m:
                        pk_cols.update(c.strip().lower() for c in pk_m.group(1).split(","))
                    continue
                tokens = item.split()
                if not tokens:
                    continue
                cname = tokens[0].strip('"').lower()
                cols[cname] = _col_required(item)
            for pk in pk_cols:
                if pk in cols and "SERIAL" not in m_create.group(2).upper().split(pk.upper())[0]:
                    # Keep serial columns optional; mark non-serial PK columns required if no default.
                    pass
            tables[tname] = cols
            continue

        m_alter = alter_re.match(stmt)
        if m_alter:
            tname = m_alter.group(1).lower()
            if tname not in tables:
                continue
            for clause in _split_top_level_commas(m_alter.group(2)):
                u = clause.upper()
                add_m = re.match(
                    r"ADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-z_][a-z0-9_]*)\s+(.*)$",
                    clause,
                    re.IGNORECASE | re.DOTALL,
                )
                if add_m:
                    cname = add_m.group(1).lower()
                    tables[tname][cname] = _col_required(add_m.group(2))
                    continue
                drop_m = re.match(
                    r"DROP\s+COLUMN\s+(?:IF\s+EXISTS\s+)?([a-z_][a-z0-9_]*)",
                    clause,
                    re.IGNORECASE,
                )
                if drop_m:
                    tables[tname].pop(drop_m.group(1).lower(), None)
                    continue
                set_nn = re.match(
                    r"ALTER\s+COLUMN\s+([a-z_][a-z0-9_]*)\s+SET\s+NOT\s+NULL",
                    clause,
                    re.IGNORECASE,
                )
                if set_nn:
                    cname = set_nn.group(1).lower()
                    if cname in tables[tname]:
                        tables[tname][cname] = True
                    continue
                drop_nn = re.match(
                    r"ALTER\s+COLUMN\s+([a-z_][a-z0-9_]*)\s+DROP\s+NOT\s+NULL",
                    clause,
                    re.IGNORECASE,
                )
                if drop_nn:
                    cname = drop_nn.group(1).lower()
                    if cname in tables[tname]:
                        tables[tname][cname] = False
                    continue
                if "DROP DEFAULT" in u:
                    dd_m = re.match(
                        r"ALTER\s+COLUMN\s+([a-z_][a-z0-9_]*)\s+DROP\s+DEFAULT",
                        clause,
                        re.IGNORECASE,
                    )
                    if dd_m and dd_m.group(1).lower() in tables[tname]:
                        tables[tname][dd_m.group(1).lower()] = True
    return tables


@pytest.mark.unit
def test_med1_r3_migration_0032_system_test_inserts_match_table_schemas() -> None:
    """MED-1: every seeding INSERT in the 0032 system tests must match real 0031/0032 table columns."""
    import ast

    buf_29 = io.StringIO()
    with contextlib.redirect_stdout(buf_29):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "base:0031", sql=True)
    schema_29 = _schema_columns_from_sql(buf_29.getvalue())

    buf_30 = io.StringIO()
    with contextlib.redirect_stdout(buf_30):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "base:0032", sql=True)
    schema_30 = _schema_columns_from_sql(buf_30.getvalue())

    sys_test_path = (
        Path(__file__).resolve().parents[4] / "packages/malenter/tests/system/test_database.py"
    )
    source = sys_test_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    insert_re = re.compile(
        r"INSERT\s+INTO\s+([a-z_]+\.[a-z_]+)\s*\(([^)]+)\)",
        re.IGNORECASE | re.DOTALL,
    )

    errors: list[str] = []
    target_funcs = {
        "test_migration_0032_two_year_current_load_and_item_kind_backfill",
        "test_migration_0032_aborts_on_preexisting_multi_year_document_loads",
        "test_migration_0032_fails_with_sentence_on_undecidable_item_no",
    }
    found_funcs: set[str] = set()
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name not in target_funcs:
            continue
        found_funcs.add(node.name)
        ordered_consts: list[tuple[int, str]] = []
        upgrade_30_line: int | None = None
        for sub in ast.walk(node):
            if (
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Attribute)
                and sub.func.attr == "upgrade"
                and len(sub.args) >= 2
                and isinstance(sub.args[1], ast.Constant)
                and sub.args[1].value == "0032"
                and (upgrade_30_line is None or sub.lineno < upgrade_30_line)
            ):
                upgrade_30_line = sub.lineno
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                ordered_consts.append((sub.lineno, sub.value))
        for lineno, text in sorted(ordered_consts):
            m = insert_re.search(text)
            if not m:
                continue
            tname = m.group(1).lower()
            given_cols = [c.strip().lower() for c in m.group(2).split(",")]
            active_schema = (
                schema_30
                if (upgrade_30_line is not None and lineno > upgrade_30_line)
                else schema_29
            )
            rev_label = (
                "0032" if (upgrade_30_line is not None and lineno > upgrade_30_line) else "0031"
            )
            if tname not in active_schema:
                errors.append(f"{node.name}:{lineno}: unknown table {tname} at {rev_label}")
                continue
            table_cols = active_schema[tname]
            for col in given_cols:
                if col not in table_cols:
                    errors.append(
                        f"{node.name}:{lineno}: unknown column {tname}.{col} at {rev_label}"
                    )
            missing_req = sorted(
                col for col, req in table_cols.items() if req and col not in given_cols
            )
            if missing_req:
                errors.append(
                    f"{node.name}:{lineno}: {tname} missing NOT NULL column(s) at {rev_label}: "
                    f"{', '.join(missing_req)}"
                )

        if node.name == "test_migration_0032_two_year_current_load_and_item_kind_backfill":
            # Downgrading to 0031 and re-upgrading to 0032 while a two-year document has both
            # 2026 and 2027 loads would trip the MED-1 pre-0032 multi-year guard.
            fn_src = ast.get_source_segment(source, node) or ""
            idx_2yr = fn_src.find("2027")
            idx_down = fn_src.find('downgrade(database_url, "0031")')
            if idx_2yr != -1 and idx_down > idx_2yr and "DELETE FROM haushalt.load" not in fn_src:
                errors.append(
                    f"{node.name}: downgrades to 0031 and re-upgrades to 0032 while two-year "
                    "document loads still exist (would trip MED-1 multi-year guard)"
                )

    assert found_funcs == target_funcs
    assert not errors, "\n".join(errors)


@pytest.mark.unit
def test_low3_and_low5_r3_migration_0032_evidence_and_document_source_lines(
    spec_tables_dir: Path,
) -> None:
    """LOW-3 & LOW-5 (r3): core.document stores source_lines; all published evidence tables support source_line."""
    specs = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}

    doc_cols = {c["name"]: c for c in specs["core.document"]["columns"]}
    assert "source_lines" in doc_cols
    assert doc_cols["source_lines"].get("nullable") is True

    supp_ov_cols = {c["name"]: c for c in specs["published.haushalt_supplement_overall"]["columns"]}
    assert supp_ov_cols["page"].get("nullable") is True
    assert "source_line" in supp_ov_cols
    assert supp_ov_cols["source_line"].get("nullable") is True

    corr_cols = {c["name"]: c for c in specs["published.haushalt_correction"]["columns"]}
    assert corr_cols["page"].get("nullable") is True
    assert "source_line" in corr_cols
    assert corr_cols["source_line"].get("nullable") is True

    tax_cols = {c["name"]: c for c in specs["published.haushalt_tax_overview"]["columns"]}
    assert "source_line" in tax_cols
    assert tax_cols["source_line"].get("nullable") is True

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0031:0032", sql=True)
    step_sql = step_buf.getvalue()
    assert "ALTER TABLE core.document ADD COLUMN source_lines integer" in step_sql
    assert (
        "ALTER TABLE published.haushalt_supplement_overall ALTER COLUMN page DROP NOT NULL"
        in step_sql
    )
    assert "ALTER TABLE published.haushalt_correction ALTER COLUMN page DROP NOT NULL" in step_sql
    assert "ALTER TABLE published.haushalt_tax_overview ADD COLUMN source_line integer" in step_sql


@pytest.mark.unit
def test_migration_0035_adds_organisations_holdings_and_privileges(
    spec_tables_dir: Path,
) -> None:
    """Migration 0035 creates core.organisation*, beteiligungen.* and published counterparts cleanly."""
    specs = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    expected_tables = (
        "core.organisation",
        "core.organisation_relation",
        "published.organisation",
        "published.organisation_relation",
        "beteiligungen.holding_fact",
        "beteiligungen.sum_check",
        "published.beteiligungen_fact",
        "published.beteiligungen_check",
    )
    for table in expected_tables:
        assert table in specs

    step_buf = io.StringIO()
    with contextlib.redirect_stdout(step_buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0034:0035", sql=True)
    step_sql = step_buf.getvalue()
    assert "CREATE SCHEMA beteiligungen" in step_sql
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE core.organisation TO malenter_loader" in step_sql
    assert (
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE core.organisation_relation TO malenter_loader"
        in step_sql
    )
    for table in expected_tables:
        assert f"CREATE TABLE {table}" in step_sql

    down_buf = io.StringIO()
    with contextlib.redirect_stdout(down_buf):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0035:0034", sql=True)
    down_sql = down_buf.getvalue()
    assert "DROP SCHEMA IF EXISTS beteiligungen" in down_sql
    for table in expected_tables:
        assert f"DROP TABLE IF EXISTS {table}" in down_sql


@pytest.mark.unit
def test_db3_med1_all_system_test_inserts_match_head_table_schemas() -> None:
    """DB-3 / MED-1: every INSERT in packages/*/tests/system/*.py supplies all NOT NULL columns at head."""
    import ast

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "base:head", sql=True)
    head_schema = _schema_columns_from_sql(buf.getvalue())

    repo_root = Path(__file__).resolve().parents[4]
    insert_re = re.compile(
        r"INSERT\s+INTO\s+([a-z_]+\.[a-z_]+)\s*\(([^)]+)\)",
        re.IGNORECASE | re.DOTALL,
    )
    # Functions explicitly testing older pre-head schemas (covered by their own schema test)
    # or intentionally crafting invalid INSERTs to assert NOT NULL/CHECK violations.
    skip_funcs = {
        "test_migration_0032_two_year_current_load_and_item_kind_backfill",
        "test_migration_0032_aborts_on_preexisting_multi_year_document_loads",
        "test_migration_0032_fails_with_sentence_on_undecidable_item_no",
        "test_migration_0033_wahlen_upgrade_downgrade_empty_and_filled",
        "test_migration_0034_wahlen_unit_holds_a_part_of_the_municipality",
        "test_upgrade_0047_backfills_pre_0047_notes_including_separator_numbers_and_downgrades",
        "_seed_two_municipalities_at_0048",
        "test_upgrade_0049_splits_shared_local_parties_and_downgrades_when_unique",
        "test_upgrade_0049_refuses_violating_pre_0049_rows_naming_them",
        "test_downgrade_0049_stops_when_two_local_parties_share_a_key",
        "test_load_rejects_oversized_or_bad_inputs",
    }

    errors: list[str] = []
    for sys_path in sorted(repo_root.glob("packages/*/tests/system/*.py")):
        if sys_path.name == "test_core_areas_migration.py":
            continue
        rel_path = sys_path.relative_to(repo_root)
        tree = ast.parse(sys_path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or node.name in skip_funcs:
                continue
            for sub in ast.walk(node):
                if not (isinstance(sub, ast.Constant) and isinstance(sub.value, str)):
                    continue
                for m in insert_re.finditer(sub.value):
                    tname = m.group(1).lower()
                    if tname not in head_schema:
                        continue
                    given_cols = [c.strip().lower() for c in m.group(2).split(",")]
                    table_cols = head_schema[tname]
                    unknown = [c for c in given_cols if c not in table_cols]
                    if unknown:
                        errors.append(
                            f"{rel_path}:{sub.lineno} ({node.name}): unknown column(s) on {tname}: "
                            f"{', '.join(unknown)}"
                        )
                    missing_req = sorted(
                        col for col, req in table_cols.items() if req and col not in given_cols
                    )
                    if missing_req:
                        errors.append(
                            f"{rel_path}:{sub.lineno} ({node.name}): {tname} missing NOT NULL "
                            f"column(s): {', '.join(missing_req)}"
                        )

    assert not errors, "\n".join(errors)


@pytest.mark.unit
def test_db2_beteiligungen_system_test_commits_before_release() -> None:
    """DB-2: test_beteiligungen_db.py leaves the connection idle (commits) before calling release()."""
    sys_test = (
        Path(__file__).resolve().parents[4]
        / "packages/beteiligungen/tests/system/test_beteiligungen_db.py"
    )
    src = sys_test.read_text(encoding="utf-8")
    idx_select = src.find("SELECT source_date FROM core.document")
    idx_release = src.find("rel_result = release(")
    assert idx_select != -1 and idx_release > idx_select
    between = src[idx_select:idx_release]
    assert "conn.commit()" in between, (
        "test_beteiligungen_db.py runs a bare SELECT on conn without conn.commit() before release()"
    )


@pytest.mark.unit
def test_rv1_low1_med1_migration_0036_adds_basis_inferred_and_org_area_ars(
    spec_tables_dir: Path,
) -> None:
    """LOW-1 & MED-1: 0035 stays at its applied DDL; 0036 adds basis_inferred and core.organisation.area_ars."""
    specs = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    org_cols = [c["name"] for c in specs["core.organisation"]["columns"]]
    assert org_cols[-1] == "area_ars"

    buf_35 = io.StringIO()
    with contextlib.redirect_stdout(buf_35):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0034:0035", sql=True)
    sql_35 = buf_35.getvalue()
    assert "basis_inferred" not in sql_35, (
        "Migration 0035 must stay at its applied 533d0920 schema; basis_inferred belongs in 0036"
    )

    buf_36 = io.StringIO()
    with contextlib.redirect_stdout(buf_36):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0035:0036", sql=True)
    sql_36 = buf_36.getvalue()
    assert (
        "ALTER TABLE beteiligungen.holding_fact ADD COLUMN IF NOT EXISTS basis_inferred" in sql_36
    )
    assert (
        "ALTER TABLE published.beteiligungen_fact ADD COLUMN IF NOT EXISTS basis_inferred" in sql_36
    )
    assert "ALTER TABLE core.organisation ADD COLUMN IF NOT EXISTS area_ars char(12)" in sql_36
    assert "ck_organisation_municipality_area" in sql_36

    down_36 = io.StringIO()
    with contextlib.redirect_stdout(down_36):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0036:0035", sql=True)
    down_sql = down_36.getvalue()
    assert "DROP COLUMN IF EXISTS area_ars" in down_sql
    assert "DROP COLUMN IF EXISTS basis_inferred" in down_sql


@pytest.mark.unit
def test_migration_0033_creates_wahlen_schema_tables_constraints_and_privileges(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0033 creates all 13 wahlen tables, constraints, trigger and narrow role grants."""
    specs = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    wahlen_tables = [
        "wahlen.check",
        "wahlen.contest",
        "wahlen.election",
        "wahlen.load",
        "wahlen.note",
        "wahlen.option",
        "wahlen.party",
        "wahlen.place",
        "wahlen.place_unit",
        "wahlen.seat",
        "wahlen.turnout",
        "wahlen.unit",
        "wahlen.vote",
    ]
    assert set(wahlen_tables).issubset(specs)

    step_up = io.StringIO()
    with contextlib.redirect_stdout(step_up):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0032:0033", sql=True)
    up_sql = step_up.getvalue()

    step_down = io.StringIO()
    with contextlib.redirect_stdout(step_down):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0033:0032", sql=True)
    down_sql = step_down.getvalue()

    assert "CREATE SCHEMA wahlen;" in up_sql
    assert "REVOKE ALL ON SCHEMA wahlen FROM PUBLIC;" in up_sql
    assert "ALTER SCHEMA wahlen OWNER TO malenter_owner;" in up_sql
    assert "uq_wahlen_load_current_primary" in up_sql
    assert "uq_wahlen_load_current_source" in up_sql
    assert "uq_wahlen_contest_leads" in up_sql
    assert "ck_wahlen_vote_non_negative" in up_sql
    assert "trg_wahlen_vote_negative_note" in up_sql
    assert "ck_wahlen_place_unit_break_reason" in up_sql
    assert "ck_wahlen_check_accepted_reason" in up_sql
    assert "DROP TRIGGER IF EXISTS trg_wahlen_vote_negative_note ON wahlen.vote;" in down_sql
    assert "DROP FUNCTION IF EXISTS wahlen.check_vote_negative_note();" in down_sql
    assert "DROP SCHEMA IF EXISTS wahlen;" in down_sql

    full_up = io.StringIO()
    with contextlib.redirect_stdout(full_up):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    relations, sequences, schemas, _, _, owners = _evaluate_migration_privileges(
        full_up.getvalue(),
        role_privilege_contract.roles,
    )
    assert schemas["wahlen"] == {
        "malenter_loader": frozenset({"USAGE"}),
        "malenter_release": frozenset({"USAGE"}),
        "malenter_api": frozenset(),
    }
    for table in wahlen_tables:
        assert owners.get(table) == "malenter_owner"
        assert relations[table] == {
            "malenter_loader": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
            "malenter_release": frozenset({"SELECT"}),
            "malenter_api": frozenset(),
        }
    for seq in (
        "wahlen.check_id_seq",
        "wahlen.contest_id_seq",
        "wahlen.election_id_seq",
        "wahlen.load_id_seq",
        "wahlen.note_id_seq",
        "wahlen.option_id_seq",
        "wahlen.place_id_seq",
        "wahlen.unit_id_seq",
    ):
        assert sequences[seq] == {
            "malenter_loader": frozenset({"USAGE", "SELECT"}),
            "malenter_release": frozenset(),
            "malenter_api": frozenset(),
        }


@pytest.mark.unit
def test_migration_0037_creates_published_wahlen_tables_and_privileges(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0037 creates all 12 published.wahlen_* tables under malenter_owner."""
    specs = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    pub_tables = [
        "published.wahlen_check",
        "published.wahlen_council",
        "published.wahlen_date",
        "published.wahlen_election",
        "published.wahlen_gap",
        "published.wahlen_option",
        "published.wahlen_place",
        "published.wahlen_seat",
        "published.wahlen_source",
        "published.wahlen_turnout",
        "published.wahlen_unit",
        "published.wahlen_vote",
    ]
    assert set(pub_tables).issubset(specs)

    step_up = io.StringIO()
    with contextlib.redirect_stdout(step_up):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0036:0037", sql=True)
    up_sql = step_up.getvalue()

    step_down = io.StringIO()
    with contextlib.redirect_stdout(step_down):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0037:0036", sql=True)
    down_sql = step_down.getvalue()

    assert "SET LOCAL ROLE malenter_owner;" in up_sql
    assert "RESET ROLE;" in up_sql
    for table in pub_tables:
        assert f"CREATE TABLE {table} (" in up_sql
        assert f"DROP TABLE IF EXISTS {table};" in down_sql

    full_up = io.StringIO()
    with contextlib.redirect_stdout(full_up):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    relations, _, _, _, _, owners = _evaluate_migration_privileges(
        full_up.getvalue(),
        role_privilege_contract.roles,
    )
    for table in pub_tables:
        assert owners.get(table) == "malenter_owner"
        assert relations[table] == {
            "malenter_loader": frozenset(),
            "malenter_release": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
            "malenter_api": frozenset({"SELECT"}),
        }


@pytest.mark.unit
def test_migration_0038_adds_unstated_footnotes_notes_and_dataset_document_source(
    spec_tables_dir: Path,
    role_privilege_contract: Any,
) -> None:
    """Revision 0038 widens basis with unstated, adds footnote/note and core.dataset_document_source."""
    specs = {spec["table"]: spec for _, spec in _load_specs(spec_tables_dir)}
    assert "core.dataset_document_source" in specs
    hf_cols = [c["name"] for c in specs["beteiligungen.holding_fact"]["columns"]]
    assert hf_cols[-1] == "footnote"
    pf_cols = [c["name"] for c in specs["published.beteiligungen_fact"]["columns"]]
    assert pf_cols[-2:] == ["footnote", "note"]

    buf_38 = io.StringIO()
    with contextlib.redirect_stdout(buf_38):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0037:0038", sql=True)
    sql_38 = buf_38.getvalue()
    assert "CREATE TABLE core.dataset_document_source" in sql_38
    assert "'unstated'" in sql_38
    assert "ALTER TABLE beteiligungen.holding_fact ADD COLUMN IF NOT EXISTS footnote text" in sql_38
    assert (
        "ALTER TABLE published.beteiligungen_fact ADD COLUMN IF NOT EXISTS footnote text" in sql_38
    )
    assert "ALTER TABLE published.beteiligungen_fact ADD COLUMN IF NOT EXISTS note text" in sql_38

    down_38 = io.StringIO()
    with contextlib.redirect_stdout(down_38):
        db.downgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "0038:0037", sql=True)
    down_sql = down_38.getvalue()
    assert "DROP TABLE IF EXISTS core.dataset_document_source" in down_sql
    assert "DROP COLUMN IF EXISTS footnote" in down_sql
    assert "DROP COLUMN IF EXISTS note" in down_sql

    full_up = io.StringIO()
    with contextlib.redirect_stdout(full_up):
        db.upgrade("postgresql://user:pass@127.0.0.1:5433/malenter", "head", sql=True)
    relations, _, _, _, _, owners = _evaluate_migration_privileges(
        full_up.getvalue(),
        role_privilege_contract.roles,
    )
    assert owners.get("core.dataset_document_source") == "malenter_owner"
    assert relations["core.dataset_document_source"] == {
        "malenter_loader": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        "malenter_release": frozenset({"SELECT"}),
        "malenter_api": frozenset(),
    }
