"""System tests for the platform database migrations, constraints and roles.

Every test uses the ``database_url`` fixture (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset) and runs against a fresh throwaway
PostgreSQL + PostGIS database.
"""

from __future__ import annotations

import re
import secrets
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
import yaml
from alembic import command
from alembic.script import ScriptDirectory
from psycopg import sql
from sqlalchemy.engine import make_url

from malenter import config, db
from malenter.areas import build_local_key

PLATFORM_SCHEMAS = (
    "core",
    "haushalt",
    "bevoelkerung",
    "finanzstatistik",
    "beteiligungen",
    "intake",
    "published",
    "termine",
    "wahlen",
)
PLATFORM_ROLES = ("malenter_loader", "malenter_release", "malenter_api")
OWNER_ROLE = "malenter_owner"
ALL_CLUSTER_ROLES = (OWNER_ROLE, *PLATFORM_ROLES)
ALL_TABLE_PRIVILEGES = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "DELETE",
    "TRUNCATE",
    "REFERENCES",
    "TRIGGER",
)
ALL_SEQUENCE_PRIVILEGES = ("USAGE", "SELECT", "UPDATE")
ALL_SCHEMA_PRIVILEGES = ("USAGE", "CREATE")


class _RollbackSavepoint(Exception):
    """Sentinel used to roll back a valid probe INSERT inside a savepoint."""


def _load_specs(spec_tables_dir: Path) -> list[dict[str, Any]]:
    return [
        yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted(spec_tables_dir.glob("*.yaml"))
    ]


def _collapse_ws(text: str) -> str:
    return " ".join(text.split())


def _expected_format_type(declared_type: str) -> str:
    """Map a YAML column type to PostgreSQL's ``format_type()`` canonical form."""
    if declared_type == "serial":
        return "integer"
    if declared_type == "timestamptz":
        return "timestamp with time zone"
    if declared_type == "time":
        return "time without time zone"
    char_match = re.fullmatch(r"char\((\d+)\)", declared_type)
    if char_match:
        return f"character({char_match.group(1)})"
    geom_match = re.fullmatch(r"geometry\(([^,]+),\s*(\d+)\)", declared_type)
    if geom_match:
        return f"geometry({geom_match.group(1).strip()},{geom_match.group(2)})"
    return declared_type


@pytest.mark.system
@pytest.mark.timeout(30)
def test_upgrade_head_matches_every_table_declaration(
    database_url: str,
    spec_tables_dir: Path,
) -> None:
    """Requirement 8a: ``upgrade head`` matches every table declaration in ``spec/tables/``."""
    db.upgrade(database_url, "head")
    specs = _load_specs(spec_tables_dir)

    with psycopg.connect(database_url) as conn:
        ext = conn.execute("SELECT extname FROM pg_extension WHERE extname = 'postgis'").fetchone()
        assert ext is not None, "postgis extension was not created"

        schemas = {
            row[0]
            for row in conn.execute(
                "SELECT nspname FROM pg_namespace WHERE nspname = ANY(%s)",
                (list(PLATFORM_SCHEMAS),),
            ).fetchall()
        }
        assert schemas == set(PLATFORM_SCHEMAS)

        view = conn.execute(
            """
            SELECT 1
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'haushalt' AND c.relname = 'current_load' AND c.relkind = 'v'
            """
        ).fetchone()
        assert view is not None, "view haushalt.current_load was not created"

        actual_tables = {
            f"{row[0]}.{row[1]}"
            for row in conn.execute(
                """
                SELECT n.nspname, c.relname
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = ANY(%s) AND c.relkind = 'r'
                """,
                (list(PLATFORM_SCHEMAS),),
            ).fetchall()
        }
        assert actual_tables == {spec["table"] for spec in specs}

        for spec in specs:
            schema, table = spec["table"].split(".")

            table_comment = conn.execute(
                """
                SELECT obj_description(c.oid, 'pg_class')
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = %s AND c.relname = %s AND c.relkind = 'r'
                """,
                (schema, table),
            ).fetchone()
            assert table_comment is not None
            assert table_comment[0] == _collapse_ws(spec["description"]), (
                f"{spec['table']}: table comment mismatch"
            )

            col_rows = conn.execute(
                """
                SELECT
                    a.attname,
                    format_type(a.atttypid, a.atttypmod) AS formatted_type,
                    NOT a.attnotnull AS is_nullable,
                    col_description(c.oid, a.attnum) AS comment,
                    pg_get_serial_sequence(
                        quote_ident(n.nspname) || '.' || quote_ident(c.relname),
                        a.attname
                    )
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = %s
                  AND c.relname = %s
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                ORDER BY a.attnum
                """,
                (schema, table),
            ).fetchall()

            expected_cols = spec["columns"]
            assert [r[0] for r in col_rows] == [c["name"] for c in expected_cols], (
                f"{spec['table']}: column names or order mismatch"
            )
            for row, col in zip(col_rows, expected_cols, strict=True):
                col_name, fmt_type, is_nullable, col_comment, serial_seq = row
                assert fmt_type == _expected_format_type(col["type"]), (
                    f"{spec['table']}.{col_name}: expected type "
                    f"{_expected_format_type(col['type'])!r}, got {fmt_type!r}"
                )
                if col["type"] == "serial":
                    assert serial_seq is not None, (
                        f"{spec['table']}.{col_name}: serial column has no sequence"
                    )
                assert is_nullable is bool(col.get("nullable", False)), (
                    f"{spec['table']}.{col_name}: nullability mismatch"
                )
                assert col_comment == _collapse_ws(col["description"]), (
                    f"{spec['table']}.{col_name}: column comment mismatch"
                )

            pk_row = conn.execute(
                """
                SELECT array_agg(a.attname::text ORDER BY u.ord)
                FROM pg_constraint con
                JOIN pg_class c ON c.oid = con.conrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                JOIN unnest(con.conkey) WITH ORDINALITY AS u(attnum, ord) ON TRUE
                JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = u.attnum
                WHERE n.nspname = %s AND c.relname = %s AND con.contype = 'p'
                GROUP BY con.oid
                """,
                (schema, table),
            ).fetchone()
            if "primary_key" in spec:
                assert pk_row is not None
                assert list(pk_row[0]) == spec["primary_key"], (
                    f"{spec['table']}: primary key mismatch"
                )
            else:
                assert pk_row is None, f"{spec['table']}: unexpected primary key {pk_row}"

            unique_rows = conn.execute(
                """
                SELECT array_agg(a.attname::text ORDER BY u.ord)
                FROM pg_constraint con
                JOIN pg_class c ON c.oid = con.conrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                JOIN unnest(con.conkey) WITH ORDINALITY AS u(attnum, ord) ON TRUE
                JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = u.attnum
                WHERE n.nspname = %s AND c.relname = %s AND con.contype = 'u'
                GROUP BY con.oid
                """,
                (schema, table),
            ).fetchall()
            actual_uniques = sorted(tuple(r[0]) for r in unique_rows)
            expected_uniques = sorted(tuple(u) for u in spec.get("unique", []))
            assert actual_uniques == expected_uniques, f"{spec['table']}: unique keys mismatch"

            fk_rows = conn.execute(
                """
                SELECT
                    array_agg(a.attname::text ORDER BY u.ord) AS cols,
                    fn.nspname || '.' || fc.relname AS ref_table,
                    array_agg(fa.attname::text ORDER BY u.ord) AS ref_cols
                FROM pg_constraint con
                JOIN pg_class c ON c.oid = con.conrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_class fc ON fc.oid = con.confrelid
                JOIN pg_namespace fn ON fn.oid = fc.relnamespace
                JOIN unnest(con.conkey) WITH ORDINALITY AS u(attnum, ord) ON TRUE
                JOIN unnest(con.confkey) WITH ORDINALITY AS fu(attnum, ord) ON fu.ord = u.ord
                JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = u.attnum
                JOIN pg_attribute fa ON fa.attrelid = fc.oid AND fa.attnum = fu.attnum
                WHERE n.nspname = %s AND c.relname = %s AND con.contype = 'f'
                GROUP BY con.oid, fn.nspname, fc.relname
                """,
                (schema, table),
            ).fetchall()
            actual_fks = sorted((tuple(r[0]), str(r[1]), tuple(r[2])) for r in fk_rows)
            expected_fks: list[tuple[tuple[str, ...], str, tuple[str, ...]]] = []
            for c in expected_cols:
                if "references" in c:
                    ref_schema, ref_tbl, ref_col = c["references"].split(".")
                    expected_fks.append(((c["name"],), f"{ref_schema}.{ref_tbl}", (ref_col,)))
            for fk in spec.get("foreign_keys", []):
                expected_fks.append(
                    (tuple(fk["columns"]), fk["references"], tuple(fk["ref_columns"]))
                )
            assert actual_fks == sorted(expected_fks), f"{spec['table']}: foreign key mismatch"


@pytest.mark.system
@pytest.mark.timeout(30)
def test_current_load_view_returns_latest_load_per_document(database_url: str) -> None:
    """View ``haushalt.current_load`` selects only the latest load per ``document_id``."""
    db.upgrade(database_url, "head")

    with psycopg.connect(database_url) as conn:
        area_row = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('municipality', 'ars', '999990000001', '999990000001', 'Test') RETURNING id"
        ).fetchone()
        assert area_row is not None
        area_id = area_row[0]

        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) "
            "VALUES ('src1', 'Source', 'Publisher', 'https://example.org/')"
        )
        doc1_row = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at)
            VALUES
                ('src1', 'budget_plan', 'Plan 1', 'https://example.org/1.pdf', '1.pdf', %s, 100, now())
            RETURNING id
            """,
            ("a" * 64,),
        ).fetchone()
        doc2_row = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at)
            VALUES
                ('src1', 'budget_plan', 'Plan 2', 'https://example.org/2.pdf', '2.pdf', %s, 200, now())
            RETURNING id
            """,
            ("b" * 64,),
        ).fetchone()
        assert doc1_row is not None and doc2_row is not None
        doc1_id, doc2_id = doc1_row[0], doc2_row[0]

        # Insert the newer loaded_at first (lower id) and the older loaded_at second (higher id)
        # so a view ordered by id alone cannot pass.
        doc1_latest_row = conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, loaded_at, parser, parser_version)
            VALUES (%s, %s, 2025, '2026-06-01T00:00:00Z', 'budget_pdf', '0.2.0')
            RETURNING id
            """,
            (doc1_id, area_id),
        ).fetchone()
        doc1_earlier_row = conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, loaded_at, parser, parser_version)
            VALUES (%s, %s, 2025, '2026-01-01T00:00:00Z', 'budget_pdf', '0.1.0')
            RETURNING id
            """,
            (doc1_id, area_id),
        ).fetchone()
        doc2_latest_row = conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2026, 'budget_pdf', '0.2.0')
            RETURNING id
            """,
            (doc2_id, area_id),
        ).fetchone()
        assert doc1_latest_row is not None and doc1_earlier_row is not None
        assert doc2_latest_row is not None
        assert doc1_latest_row[0] < doc1_earlier_row[0]

        current_rows = conn.execute(
            "SELECT document_id, id FROM haushalt.current_load ORDER BY document_id"
        ).fetchall()
        assert current_rows == [
            (doc1_id, doc1_latest_row[0]),
            (doc2_id, doc2_latest_row[0]),
        ]


@pytest.mark.system
@pytest.mark.timeout(30)
def test_codes_columns_accept_declared_values_and_refuse_invalid(
    database_url: str,
    spec_tables_dir: Path,
) -> None:
    """Requirement 8b: every ``codes`` column accepts each declared code and rejects others."""
    db.upgrade(database_url, "head")
    specs = _load_specs(spec_tables_dir)

    declared_code_columns: dict[tuple[str, str], list[str]] = {}
    for spec in specs:
        for col in spec["columns"]:
            if "codes" in col:
                declared_code_columns[(spec["table"], col["name"])] = list(col["codes"])

    with psycopg.connect(database_url) as conn:
        # Seed minimal parent rows for foreign keys.
        area_id = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('municipality', 'ars', '999990000001', '999990000001', 'Seed Area') "
            "RETURNING id"
        ).fetchone()
        assert area_id is not None

        child_area_id = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('locality', 'local', %s, NULL, 'Probe Locality') "
            "RETURNING id",
            (build_local_key("999990000001", "probe-locality"),),
        ).fetchone()
        assert child_area_id is not None

        conn.execute(
            "INSERT INTO core.dataset (id, title, description, licence, cadence) "
            "VALUES ('haushalt', 'Budget', 'Desc', 'CC-BY-4.0', 'yearly')"
        )
        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) "
            "VALUES ('src', 'Source', 'Publisher', 'https://example.org/')"
        )
        doc_id = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at)
            VALUES
                ('src', 'budget_plan', 'Plan', 'https://example.org/p.pdf', 'p.pdf', %s, 100, now())
            RETURNING id
            """,
            ("0" * 64,),
        ).fetchone()
        release_id = conn.execute(
            """
            INSERT INTO core.release (dataset_id, label, released_at, released_by)
            VALUES ('haushalt', '2026-12-17.1', now(), 'tester')
            RETURNING id
            """
        ).fetchone()
        assert doc_id is not None and release_id is not None

        load_id = conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2026, 'budget_pdf', '0.1.0')
            RETURNING id
            """,
            (doc_id[0], area_id[0]),
        ).fetchone()
        assert load_id is not None

        unit_id = conn.execute(
            """
            INSERT INTO haushalt.unit (load_id, slug, level, name)
            VALUES (%s, 'unit-1', 'Produktbudget', 'Unit 1')
            RETURNING id
            """,
            (load_id[0],),
        ).fetchone()
        assert unit_id is not None

        tax_overview_table_id = conn.execute(
            """
            INSERT INTO haushalt.tax_overview_table (load_id, page, unit_eur, check_status)
            VALUES (%s, 12, 1000, 'exact')
            RETURNING id
            """,
            (load_id[0],),
        ).fetchone()
        assert tax_overview_table_id is not None

        schedule_table_id = conn.execute(
            """
            INSERT INTO haushalt.schedule_table
                (load_id, schedule, legal_reference, title, pages, check_status)
            VALUES (%s, 'loans_nr2', '§ 6 Abs. 1 Nr. 2 GemHVO-Doppik SH', 'Probe', ARRAY[10], 'exact')
            RETURNING id
            """,
            (load_id[0],),
        ).fetchone()
        assert schedule_table_id is not None

        schedule_row_id = conn.execute(
            """
            INSERT INTO haushalt.schedule_row
                (schedule_table_id, position, row_key, printed_label, is_total, page)
            VALUES (%s, 1, 'year_2025', 'Soll - 2025', false, 10)
            RETURNING id
            """,
            (schedule_table_id[0],),
        ).fetchone()
        assert schedule_row_id is not None

        plan_table_id = conn.execute(
            """
            INSERT INTO haushalt.plan_table
                (load_id, unit_id, statement, part, detailed, pages, check_status)
            VALUES (%s, %s, 'result', 1, false, ARRAY[1], 'exact')
            RETURNING id
            """,
            (load_id[0], unit_id[0]),
        ).fetchone()
        assert plan_table_id is not None

        line_id = conn.execute(
            """
            INSERT INTO haushalt.line
                (table_id, position, row_no, is_total, account_groups, label, page)
            VALUES (%s, 1, 1, false, ARRAY['40']::text[], 'Line 1', 1)
            RETURNING id
            """,
            (plan_table_id[0],),
        ).fetchone()
        assert line_id is not None

        termine_run_id = conn.execute(
            """
            INSERT INTO termine.run
                (source_id, fetched_at, state, records, ahead, held)
            VALUES ('src', now(), 'ok', 1, 1, false)
            RETURNING id
            """
        ).fetchone()
        assert termine_run_id is not None

        termine_record_id = conn.execute(
            """
            INSERT INTO termine.source_record (
                source_id, key, title, starts, status, content_sha256,
                first_seen_run_id, last_seen_run_id
            ) VALUES (
                'src', 'probe-rec', 'Probe Event', '{}'::jsonb, 'confirmed', %s, %s, %s
            )
            RETURNING id
            """,
            ("0" * 64, termine_run_id[0], termine_run_id[0]),
        ).fetchone()
        assert termine_record_id is not None

        termine_event_id = conn.execute(
            """
            INSERT INTO termine.event (
                public_id, title, category, origin, read_by_model,
                released_by, corrected, updated_at
            ) VALUES (
                '00000000-0000-5000-8000-000000000001'::uuid,
                'Probe Event', 'vereine', 'feed', false, 'source', ARRAY[]::text[], now()
            )
            RETURNING id
            """
        ).fetchone()
        assert termine_event_id is not None

        org_muni_id = conn.execute(
            """
            INSERT INTO core.organisation
                (owner_area_id, key, kind, name, purpose_de, purpose_en, seat_area_id, area_id, area_ars)
            VALUES (
                %s, 'probe-muni', 'municipality', 'Probe Municipality',
                'Selbstverwaltung.', 'Self-government.', %s, %s, '999990000001'
            )
            RETURNING id
            """,
            (area_id[0], area_id[0], area_id[0]),
        ).fetchone()
        assert org_muni_id is not None

        org_co_id = conn.execute(
            """
            INSERT INTO core.organisation
                (owner_area_id, key, kind, name, purpose_de, purpose_en, seat_area_id, area_id)
            VALUES (
                %s, 'probe-co', 'company', 'Probe GmbH',
                'Versorgung.', 'Utilities.', %s, NULL
            )
            RETURNING id
            """,
            (area_id[0], area_id[0]),
        ).fetchone()
        assert org_co_id is not None

        wahlen_election_id = conn.execute(
            """
            INSERT INTO wahlen.election (
                slug, kind, election_date, round, area_id, title, title_en, coverage
            ) VALUES (
                'probe-election-2025', 'federal', '2025-02-23', 1, %s,
                'Bundestagswahl 2025', 'Federal Election 2025', 'districts'
            )
            RETURNING id
            """,
            (area_id[0],),
        ).fetchone()
        assert wahlen_election_id is not None

        wahlen_load_id = conn.execute(
            """
            INSERT INTO wahlen.load (
                election_id, municipality_id, source_id, source_title, official_url, fetched_at,
                document_id, source_key, version, reader,
                role, result_status, channel, is_current
            ) VALUES (
                %s, %s, 'src', 'Probe', 'https://example.org/p', now(),
                %s, 'probe-src', 1, 'federal_zip 0.1.0',
                'primary', 'final', 'official', true
            )
            RETURNING id
            """,
            (wahlen_election_id[0], area_id[0], doc_id[0]),
        ).fetchone()
        assert wahlen_load_id is not None

        wahlen_contest_id = conn.execute(
            """
            INSERT INTO wahlen.contest (load_id, municipality_id, kind, position, leads)
            VALUES (%s, %s, 'second_vote', 1, true)
            RETURNING id
            """,
            (wahlen_load_id[0], area_id[0]),
        ).fetchone()
        assert wahlen_contest_id is not None

        wahlen_ref_load_id = conn.execute(
            """
            INSERT INTO wahlen.reference_load (
                election_kind, election_date, round, area_id, area_level, area_key,
                area_name_de, area_name_en, document_id, source_key, sha256,
                version, reader, result_status, is_current
            ) VALUES (
                'federal', '2025-02-23', 1, %s, 'country', '900000000000',
                'Musterland', 'Sampleland', %s, 'probe-ref',
                'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
                1, 'federal_totals 0.1.0', 'final', true
            )
            RETURNING id
            """,
            (area_id[0], doc_id[0]),
        ).fetchone()
        assert wahlen_ref_load_id is not None

        # Seed parent rows required by composite FKs added in revision 0049.
        for ck in ("first_vote", "second_vote", "single", "question"):
            conn.execute(
                """
                INSERT INTO wahlen.reference_turnout (
                    reference_load_id, contest_kind, contest_position, basis, districts
                ) VALUES (%s, %s, 11, 'all', 1)
                """,
                (wahlen_ref_load_id[0], ck),
            )
            conn.execute(
                """
                INSERT INTO published.wahlen_reference_turnout (
                    release_id, area_level, area_key, area_name_de, area_name_en,
                    election_slug, contest_kind, contest_position, basis, districts,
                    source_id, sha256
                ) VALUES (
                    %s, 'country', '900000000000', 'Musterland', 'Sampleland',
                    'probe-election-2025', %s, 11, 'all', 1,
                    'probe-src', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
                )
                """,
                (release_id[0], ck),
            )
        for ref_basis in ("all", "ballot_box", "postal", "unknown"):
            conn.execute(
                """
                INSERT INTO wahlen.reference_turnout (
                    reference_load_id, contest_kind, contest_position, basis, districts
                ) VALUES (%s, 'second_vote', 12, %s, 1)
                """,
                (wahlen_ref_load_id[0], ref_basis),
            )
            conn.execute(
                """
                INSERT INTO published.wahlen_reference_turnout (
                    release_id, area_level, area_key, area_name_de, area_name_en,
                    election_slug, contest_kind, contest_position, basis, districts,
                    source_id, sha256
                ) VALUES (
                    %s, 'country', '900000000000', 'Musterland', 'Sampleland',
                    'probe-election-2025', 'second_vote', 12, %s, 1,
                    'probe-src', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
                )
                """,
                (release_id[0], ref_basis),
            )
        conn.execute(
            """
            INSERT INTO wahlen.reference_turnout (
                reference_load_id, contest_kind, contest_position, basis, districts
            ) VALUES (%s, 'second_vote', 13, 'all', 1)
            """,
            (wahlen_ref_load_id[0],),
        )
        conn.execute(
            """
            INSERT INTO published.wahlen_election (
                release_id, ars, slug, kind, election_date, round,
                title, title_en, coverage, result_status, primary_source_id
            ) VALUES (
                %s, '999990000001', 'probe-el', 'federal', '2025-02-23', 1,
                'Wahl', 'Election', 'districts', 'final', 'src-1'
            )
            """,
            (release_id[0],),
        )
        conn.execute(
            """
            INSERT INTO published.wahlen_unit (
                release_id, ars, election_slug, unit_key, area_key,
                unit_position, is_printed_total, kind, postal_mode, source_ref
            ) VALUES (
                %s, '999990000001', 'probe-el', 'uk-seed', '999990000001',
                10, false, 'ballot_box', NULL, 'line 10'
            )
            """,
            (release_id[0],),
        )
        for ck in ("first_vote", "second_vote", "single", "question"):
            conn.execute(
                """
                INSERT INTO published.wahlen_option (
                    release_id, ars, election_slug, contest_kind, contest_position,
                    contest_leads, option_position, option_kind, printed_name, source_column
                ) VALUES (
                    %s, '999990000001', 'probe-el', %s, 10,
                    false, 1, 'list', 'CDU', 'CDU'
                )
                """,
                (release_id[0], ck),
            )
        conn.execute(
            """
            INSERT INTO published.wahlen_source (
                release_id, ars, election_slug, source_id, core_source_id,
                role, publisher, title, official_url, sha256, retrieved_on,
                channel, result_status, reader, load_version
            ) VALUES (
                %s, '999990000001', 'probe-el', 'src-1', 'core-src',
                'primary', 'Pub', 'Title', 'https://example.invalid', %s, '2026-12-25',
                'official', 'final', 'federal_zip 0.1.0', 1
            )
            """,
            (release_id[0], "0" * 64),
        )
        conn.execute(
            """
            INSERT INTO published.wahlen_direct_vote (
                release_id, ars, position, kind, scope, year, vote_date,
                title_de, title_en, question_note_de, question_note_en,
                outcome, note_de, note_en, source_url,
                source_title_de, source_title_en, checked_on
            ) VALUES (
                %s, '999990000001', 10, 'municipal_referendum', 'municipality', 2020, '2020-01-01',
                'Titel', 'Title', 'Frage', 'Question',
                'accepted', 'Hinweis', 'Note', 'https://example.invalid',
                'Quelle', 'Source', '2026-12-25'
            )
            """,
            (release_id[0],),
        )

        probes: dict[tuple[str, str], Callable[[psycopg.Connection[Any], str], None]] = {
            ("core.area_level", "hierarchy"): lambda c, val: (
                c.execute(
                    "INSERT INTO core.area_level (code, hierarchy, description) "
                    "VALUES ('probe_level', %s, 'Probe level.')",
                    (val,),
                ),
                None,
            )[1],
            ("core.area", "key_scheme"): lambda c, val: (
                c.execute(
                    "INSERT INTO core.area (level, key_scheme, key, ars, name) "
                    "VALUES (%s, %s, %s, %s, 'Probe')",
                    (
                        ("municipality", val, "999999999999", "999999999999")
                        if val == "ars"
                        else ("locality", val, "probe-key", None)
                    ),
                ),
                None,
            )[1],
            ("core.area_relation", "hierarchy"): lambda c, val: (
                c.execute(
                    "INSERT INTO core.area_relation (parent_id, child_id, hierarchy) "
                    "VALUES (%s, %s, %s)",
                    (area_id[0], child_area_id[0], val),
                ),
                None,
            )[1],
            ("core.dataset", "cadence"): lambda c, val: (
                c.execute(
                    "INSERT INTO core.dataset (id, title, description, licence, cadence) "
                    "VALUES ('probe_ds', 'T', 'D', 'CC-BY-4.0', %s)",
                    (val,),
                ),
                None,
            )[1],
            ("haushalt.plan_table", "statement"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.plan_table "
                    "(load_id, unit_id, statement, part, detailed, pages, check_status) "
                    "VALUES (%s, %s, %s, 99, false, ARRAY[1], 'exact')",
                    (load_id[0], unit_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.plan_table", "check_status"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.plan_table "
                    "(load_id, unit_id, statement, part, detailed, pages, check_status) "
                    "VALUES (%s, %s, 'result', 99, false, ARRAY[1], %s)",
                    (load_id[0], unit_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.line", "item_kind"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.line "
                    "(table_id, position, row_no, item_no, item_kind, account, product, "
                    "is_total, account_groups, label, page) "
                    "VALUES (%s, 99, 1, '4012000', %s, %s, %s, false, ARRAY[]::text[], 'Item', 1)",
                    (
                        plan_table_id[0],
                        val,
                        "4012000" if val == "account" else None,
                        "11120" if val == "product" else None,
                    ),
                ),
                None,
            )[1],
            ("haushalt.amount", "kind"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.amount (line_id, column_no, kind, amount_eur) "
                    "VALUES (%s, 1, %s, 100)",
                    (line_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.amount", "supplement_part"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.amount "
                    "(line_id, column_no, kind, amount_eur, supplement_part) "
                    "VALUES (%s, 2, 'plan', 100, %s)",
                    (line_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.schedule_table", "check_status"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.schedule_table "
                    "(load_id, schedule, legal_reference, title, pages, check_status) "
                    "VALUES (%s, 'probe_sched', '§ 6', 'Probe', ARRAY[1], %s)",
                    (load_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.schedule_amount", "column_meaning"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.schedule_amount "
                    "(schedule_row_id, column_meaning, amount, unit, basis, page) "
                    "VALUES (%s, %s, 100, 'EUR', 'plan', 10)",
                    (schedule_row_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.schedule_amount", "unit"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.schedule_amount "
                    "(schedule_row_id, column_meaning, amount, unit, basis, page) "
                    "VALUES (%s, 'closing_stock', 100, %s, 'plan', 10)",
                    (schedule_row_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.schedule_amount", "basis"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.schedule_amount "
                    "(schedule_row_id, column_meaning, amount, unit, basis, page) "
                    "VALUES (%s, 'closing_stock', 100, 'EUR', %s, 10)",
                    (schedule_row_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.schedule_sum_check", "check_kind"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.schedule_sum_check "
                    "(schedule_table_id, check_kind, subject, printed_value, computed_value, tolerance, status, page) "
                    "VALUES (%s, %s, 'probe', 100, 100, 0, 'exact', 10)",
                    (schedule_table_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.schedule_sum_check", "status"): lambda c, val: (
                c.execute(
                    "INSERT INTO haushalt.schedule_sum_check "
                    "(schedule_table_id, check_kind, subject, printed_value, computed_value, tolerance, status, page) "
                    "VALUES (%s, 'rollforward', 'probe', 100, 100, 0, %s, 10)",
                    (schedule_table_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_schedule", "source_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule (
                        release_id, ars, position, schedule, legal_reference, title,
                        source_kind, source_plan_year, document_sha256,
                        pages, check_status
                    ) VALUES (
                        %s, '999990000001', 1, 'loans_nr2', '§ 6', 'Probe',
                        %s, 2026, %s, ARRAY[10], 'exact'
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_schedule", "check_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule (
                        release_id, ars, position, schedule, legal_reference, title,
                        source_kind, source_plan_year, document_sha256,
                        pages, check_status
                    ) VALUES (
                        %s, '999990000001', 1, 'loans_nr2', '§ 6', 'Probe',
                        'budget_plan', 2026, %s, ARRAY[10], %s
                    )
                    """,
                    (release_id[0], "0" * 64, val),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_row", "source_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_row (
                        release_id, ars, position, schedule, source_kind, source_plan_year,
                        document_sha256, row_order, row_key, printed_label, is_total, page
                    ) VALUES (
                        %s, '999990000001', 1, 'loans_nr2', %s, 2026,
                        %s, 1, 'year_2025', 'Soll - 2025', false, 10
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_amount", "source_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_amount (
                        release_id, ars, position, schedule, row_key, printed_label,
                        column_meaning, amount, unit, basis, source_kind, source_plan_year,
                        document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 1, 'loans_nr2', 'year_2025', 'Soll - 2025',
                        'closing_stock', 100, 'EUR', 'plan', %s, 2026, %s, 10
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_amount", "column_meaning"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_amount (
                        release_id, ars, position, schedule, row_key, printed_label,
                        column_meaning, amount, unit, basis, source_kind, source_plan_year,
                        document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 1, 'loans_nr2', 'year_2025', 'Soll - 2025',
                        %s, 100, 'EUR', 'plan', 'budget_plan', 2026, %s, 10
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_amount", "unit"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_amount (
                        release_id, ars, position, schedule, row_key, printed_label,
                        column_meaning, amount, unit, basis, source_kind, source_plan_year,
                        document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 1, 'loans_nr2', 'year_2025', 'Soll - 2025',
                        'closing_stock', 100, %s, 'plan', 'budget_plan', 2026, %s, 10
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_amount", "basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_amount (
                        release_id, ars, position, schedule, row_key, printed_label,
                        column_meaning, amount, unit, basis, source_kind, source_plan_year,
                        document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 1, 'loans_nr2', 'year_2025', 'Soll - 2025',
                        'closing_stock', 100, 'EUR', %s, 'budget_plan', 2026, %s, 10
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_check", "check_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_check (
                        release_id, ars, position, schedule, check_kind,
                        subject, status, unit, source_kind
                    ) VALUES (
                        %s, '999990000001', 1, 'loans_nr2', %s,
                        'probe', 'ok', 'EUR', 'budget_plan'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_check (
                        release_id, ars, position, schedule, check_kind,
                        subject, status, unit, source_kind
                    ) VALUES (
                        %s, '999990000001', 2, 'loans_nr2', 'printed_sum',
                        'probe', %s, 'EUR', 'budget_plan'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_check", "unit"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_check (
                        release_id, ars, position, schedule, check_kind,
                        subject, status, unit, source_kind
                    ) VALUES (
                        %s, '999990000001', 3, 'loans_nr2', 'printed_sum',
                        'probe', 'ok', %s, 'budget_plan'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_check", "source_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_check (
                        release_id, ars, position, schedule, check_kind,
                        subject, status, unit, source_kind
                    ) VALUES (
                        %s, '999990000001', 4, 'loans_nr2', 'printed_sum',
                        'probe', 'ok', 'EUR', %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_check", "observed_basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_check (
                        release_id, ars, position, schedule, check_kind,
                        subject, status, unit, observed_basis
                    ) VALUES (
                        %s, '999990000001', 5, 'loans_nr2', 'cross_document_stock',
                        'probe', 'ok', 'EUR', %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_schedule_check", "expected_basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_schedule_check (
                        release_id, ars, position, schedule, check_kind,
                        subject, status, unit, expected_basis
                    ) VALUES (
                        %s, '999990000001', 6, 'loans_nr2', 'cross_document_stock',
                        'probe', 'ok', 'EUR', %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_amount", "statement"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_amount (
                        release_id, ars, plan_year, statement, unit_slug, part, position,
                        row_no, is_total, account_groups, label, column_no, kind,
                        amount_eur, check_status, document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 2026, %s, 'unit-1', 1, 1,
                        1, false, ARRAY['40']::text[], 'Row', 1, 'plan',
                        100, 'exact', %s, 1
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_amount", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_amount (
                        release_id, ars, plan_year, statement, unit_slug, part, position,
                        row_no, is_total, account_groups, label, column_no, kind,
                        amount_eur, check_status, document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 2026, 'result', 'unit-1', 1, 1,
                        1, false, ARRAY['40']::text[], 'Row', 1, %s,
                        100, 'exact', %s, 1
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_amount", "check_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_amount (
                        release_id, ars, plan_year, statement, unit_slug, part, position,
                        row_no, is_total, account_groups, label, column_no, kind,
                        amount_eur, check_status, document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 2026, 'result', 'unit-1', 1, 1,
                        1, false, ARRAY['40']::text[], 'Row', 1, 'plan',
                        100, %s, %s, 1
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_amount", "supplement_derived"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_amount (
                        release_id, ars, plan_year, statement, unit_slug, part, position,
                        row_no, is_total, account_groups, label, column_no, kind,
                        amount_eur, check_status, document_sha256, page, supplement_derived
                    ) VALUES (
                        %s, '999990000001', 2026, 'result', 'unit-1', 1, 1,
                        1, false, ARRAY['40']::text[], 'Row', 1, 'plan',
                        100, 'exact', %s, 1, %s
                    )
                    """,
                    (release_id[0], "0" * 64, val),
                ),
                None,
            )[1],
            ("published.haushalt_amount", "item_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_amount (
                        release_id, ars, plan_year, statement, unit_slug, part, position,
                        row_no, item_no, item_kind, account, product, is_total,
                        account_groups, label, column_no, kind,
                        amount_eur, check_status, document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 2026, 'result', 'unit-1', 1, 99,
                        1, '4012000', %s, %s, %s, false,
                        ARRAY['40']::text[], 'Item', 1, 'plan',
                        100, 'exact', %s, 1
                    )
                    """,
                    (
                        release_id[0],
                        val,
                        "4012000" if val == "account" else None,
                        "11120" if val == "product" else None,
                        "0" * 64,
                    ),
                ),
                None,
            )[1],
            ("published.haushalt_dropped_item", "statement"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_dropped_item (
                        release_id, ars, plan_year, statement, unit_slug, part, position,
                        row_no, item_no, item_kind, account, breakdown, is_total, account_groups,
                        label, column_no, kind, amount_eur, check_status, document_sha256, page,
                        supplement, supplement_document_sha256, supplement_page
                    ) VALUES (
                        %s, '999990000001', 2026, %s, 'unit-1', 1, 2,
                        1, '4012000', 'account', '4012000', true, false, ARRAY['40']::text[],
                        'Item', 6, 'plan', 100, 'exact', %s, 10,
                        1, %s, 4
                    )
                    """,
                    (release_id[0], val, "0" * 64, "1" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_dropped_item", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_dropped_item (
                        release_id, ars, plan_year, statement, unit_slug, part, position,
                        row_no, item_no, item_kind, account, breakdown, is_total, account_groups,
                        label, column_no, kind, amount_eur, check_status, document_sha256, page,
                        supplement, supplement_document_sha256, supplement_page
                    ) VALUES (
                        %s, '999990000001', 2026, 'result', 'unit-1', 1, 2,
                        1, '4012000', 'account', '4012000', true, false, ARRAY['40']::text[],
                        'Item', 6, %s, 100, 'exact', %s, 10,
                        1, %s, 4
                    )
                    """,
                    (release_id[0], val, "0" * 64, "1" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_dropped_item", "check_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_dropped_item (
                        release_id, ars, plan_year, statement, unit_slug, part, position,
                        row_no, item_no, item_kind, account, breakdown, is_total, account_groups,
                        label, column_no, kind, amount_eur, check_status, document_sha256, page,
                        supplement, supplement_document_sha256, supplement_page
                    ) VALUES (
                        %s, '999990000001', 2026, 'result', 'unit-1', 1, 2,
                        1, '4012000', 'account', '4012000', true, false, ARRAY['40']::text[],
                        'Item', 6, 'plan', 100, %s, %s, 10,
                        1, %s, 4
                    )
                    """,
                    (release_id[0], val, "0" * 64, "1" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_dropped_item", "item_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_dropped_item (
                        release_id, ars, plan_year, statement, unit_slug, part, position,
                        row_no, item_no, item_kind, account, product, breakdown, is_total,
                        account_groups, label, column_no, kind, amount_eur, check_status,
                        document_sha256, page, supplement, supplement_document_sha256,
                        supplement_page
                    ) VALUES (
                        %s, '999990000001', 2026, 'result', 'unit-1', 1, 2,
                        1, '4012000', %s, %s, %s, true, false,
                        ARRAY['40']::text[], 'Item', 6, 'plan', 100, 'exact',
                        %s, 10, 1, %s, 4
                    )
                    """,
                    (
                        release_id[0],
                        val,
                        "4012000" if val == "account" else None,
                        "11120" if val == "product" else None,
                        "0" * 64,
                        "1" * 64,
                    ),
                ),
                None,
            )[1],
            ("published.haushalt_supplement_overall", "statement"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_supplement_overall (
                        release_id, ars, plan_year, statement, supplement, row_no,
                        column_no, kind, fiscal_year, amount_eur, document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 2026, %s, 1, 10,
                        7, 'plan', 2026, 100, %s, 26
                    )
                    """,
                    (release_id[0], val, "1" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_supplement_overall", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_supplement_overall (
                        release_id, ars, plan_year, statement, supplement, row_no,
                        column_no, kind, fiscal_year, amount_eur, document_sha256, page
                    ) VALUES (
                        %s, '999990000001', 2026, 'result', 1, 10,
                        7, %s, 2026, 100, %s, 26
                    )
                    """,
                    (release_id[0], val, "1" * 64),
                ),
                None,
            )[1],
            ("haushalt.tax_overview_table", "check_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO haushalt.tax_overview_table (
                        load_id, page, unit_eur, check_status
                    ) VALUES (%s, 99, 1000, %s)
                    """,
                    (load_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.tax_overview_amount", "section"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO haushalt.tax_overview_amount (
                        table_id, position, line_code, section, is_total, label,
                        column_pos, fiscal_year, printed_kind, amount_eur
                    ) VALUES (
                        %s, 1, 'grundsteuer_b', %s, false, 'Grundsteuer B',
                        1, 2026, 'plan', 2470000
                    )
                    """,
                    (tax_overview_table_id[0], val),
                ),
                None,
            )[1],
            ("haushalt.tax_overview_amount", "printed_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO haushalt.tax_overview_amount (
                        table_id, position, line_code, section, is_total, label,
                        column_pos, fiscal_year, printed_kind, amount_eur
                    ) VALUES (
                        %s, 1, 'grundsteuer_b', 'revenue', false, 'Grundsteuer B',
                        1, 2026, %s, 2470000
                    )
                    """,
                    (tax_overview_table_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_tax_overview", "section"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_tax_overview (
                        release_id, ars, position, line_code, section, is_total, label,
                        fiscal_year, kind, amount_eur, precision_eur, source_kind,
                        source_plan_year, document_sha256, page, selected
                    ) VALUES (
                        %s, '999990000001', 1, 'grundsteuer_b', %s, false, 'Grundsteuer B',
                        2026, 'plan', 2470000, 1000, 'budget_plan',
                        2026, %s, 29, true
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_tax_overview", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_tax_overview (
                        release_id, ars, position, line_code, section, is_total, label,
                        fiscal_year, kind, amount_eur, precision_eur, source_kind,
                        source_plan_year, document_sha256, page, selected
                    ) VALUES (
                        %s, '999990000001', 1, 'grundsteuer_b', 'revenue', false, 'Grundsteuer B',
                        2026, %s, 2470000, 1000, 'budget_plan',
                        2026, %s, 29, true
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_tax_overview", "source_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_tax_overview (
                        release_id, ars, position, line_code, section, is_total, label,
                        fiscal_year, kind, amount_eur, precision_eur, source_kind,
                        source_plan_year, document_sha256, page, calculated_sources, selected
                    ) VALUES (
                        %s, '999990000001', 1, 'grundsteuer_b', 'revenue', false, 'Grundsteuer B',
                        2026, 'plan', 2470000, 1000, %s,
                        2026, %s, %s, %s, true
                    )
                    """,
                    # A calculated value names its sources instead of a document and page.
                    (release_id[0], val, None, None, "synthetic")
                    if val == "calculated"
                    else (release_id[0], val, "0" * 64, 29, None),
                ),
                None,
            )[1],
            ("published.haushalt_tax_overview_correction", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_tax_overview_correction (
                        release_id, ars, position, kind, fiscal_year, source_plan_year,
                        document_sha256, page, printed_head, resolved_kind, note
                    ) VALUES (
                        %s, '999990000001', 1, %s, 2024, 2026,
                        %s, 12, 'Ergebnis', 'plan', 'Hinweis'
                    )
                    """,
                    (release_id[0], val, "1" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_tax_overview_correction", "resolved_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_tax_overview_correction (
                        release_id, ars, position, kind, fiscal_year, source_plan_year,
                        document_sha256, page, printed_head, resolved_kind, note
                    ) VALUES (
                        %s, '999990000001', 1, 'column_head', 2024, 2026,
                        %s, 12, 'Ergebnis', %s, 'Hinweis'
                    )
                    """,
                    (release_id[0], "1" * 64, val),
                ),
                None,
            )[1],
            ("published.haushalt_accounts_check", "check_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_accounts_check (
                        release_id, fiscal_year, check_kind, other_year, other_sha256,
                        income_diff, expenses_diff, result_diff, unit
                    ) VALUES (
                        %s, 2024, %s, 2023, %s,
                        0, 0, 0, 'cents'
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.haushalt_accounts_check", "unit"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_accounts_check (
                        release_id, fiscal_year, check_kind, other_year, other_sha256,
                        income_diff, expenses_diff, result_diff, unit
                    ) VALUES (
                        %s, 2024, 'previous_year', 2023, %s,
                        0, 0, 0, %s
                    )
                    """,
                    (release_id[0], "0" * 64, val),
                ),
                None,
            )[1],
            ("published.haushalt_income_check", "view_basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_income_check (
                        release_id, ars, fiscal_year, view_basis, section, slug_en,
                        status, accounts_sum_eur, printed_row_eur, gap_eur, unreported_count
                    ) VALUES (
                        %s, '999990000001', 2024, %s, 'income_kind', 'taxes',
                        'exact', 100, 100, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_income_check", "section"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_income_check (
                        release_id, ars, fiscal_year, view_basis, section, slug_en,
                        status, accounts_sum_eur, printed_row_eur, gap_eur, unreported_count
                    ) VALUES (
                        %s, '999990000001', 2024, 'default', %s, 'taxes',
                        'exact', 100, 100, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_income_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_income_check (
                        release_id, ars, fiscal_year, view_basis, section, slug_en,
                        status, accounts_sum_eur, printed_row_eur, gap_eur, unreported_count
                    ) VALUES (
                        %s, '999990000001', 2024, 'default', 'income_kind', 'taxes',
                        %s, 100, 100, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_topic", "measure"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_topic (
                        release_id, ars, topic_id, position, name_de, name_en, measure
                    ) VALUES (
                        %s, '999990000001', 'sample-topic', 0, 'Thema', 'Topic', %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_question_slot", "slot"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_question_slot (
                        release_id, ars, slot, topic_id, codes
                    ) VALUES (
                        %s, '999990000001', %s, NULL, ARRAY['1.1.1']
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_flow_check", "view_basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_flow_check (
                        release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
                        column_role, status, root_income_eur, income_sum_eur, income_gap_eur,
                        income_tolerance_eur, root_expenses_eur, expenses_sum_eur, expenses_gap_eur,
                        expenses_tolerance_eur
                    ) VALUES (
                        %s, '999990000001', 2024, %s, 'plan', 2024,
                        'plan', 'ok', 100, 100, 0, 0, 100, 100, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_flow_check", "source_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_flow_check (
                        release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
                        column_role, status, root_income_eur, income_sum_eur, income_gap_eur,
                        income_tolerance_eur, root_expenses_eur, expenses_sum_eur, expenses_gap_eur,
                        expenses_tolerance_eur
                    ) VALUES (
                        %s, '999990000001', 2024, 'default', %s, 2024,
                        'plan', 'ok', 100, 100, 0, 0, 100, 100, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_flow_check", "column_role"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_flow_check (
                        release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
                        column_role, status, root_income_eur, income_sum_eur, income_gap_eur,
                        income_tolerance_eur, root_expenses_eur, expenses_sum_eur, expenses_gap_eur,
                        expenses_tolerance_eur
                    ) VALUES (
                        %s, '999990000001', 2024, 'default', 'plan', 2024,
                        %s, 'ok', 100, 100, 0, 0, 100, 100, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_flow_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_flow_check (
                        release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
                        column_role, status, root_income_eur, income_sum_eur, income_gap_eur,
                        income_tolerance_eur, root_expenses_eur, expenses_sum_eur, expenses_gap_eur,
                        expenses_tolerance_eur
                    ) VALUES (
                        %s, '999990000001', 2024, 'default', 'plan', 2024,
                        'plan', %s, 100, 100, 0, 0, 100, 100, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_investment_check", "view_basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_investment_check (
                        release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
                        column_role, is_accounts_fallback, status, units_sum_eur, root_total_eur,
                        undistributed_eur, gap_eur, unit_count
                    ) VALUES (
                        %s, '999990000001', 2024, %s, 'plan', 2024,
                        'plan', false, 'exact', 100, 100, NULL, 0, 1
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_investment_check", "source_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_investment_check (
                        release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
                        column_role, is_accounts_fallback, status, units_sum_eur, root_total_eur,
                        undistributed_eur, gap_eur, unit_count
                    ) VALUES (
                        %s, '999990000001', 2024, 'default', %s, 2024,
                        'plan', false, 'exact', 100, 100, NULL, 0, 1
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_investment_check", "column_role"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_investment_check (
                        release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
                        column_role, is_accounts_fallback, status, units_sum_eur, root_total_eur,
                        undistributed_eur, gap_eur, unit_count
                    ) VALUES (
                        %s, '999990000001', 2024, 'default', 'plan', 2024,
                        %s, false, 'exact', 100, 100, NULL, 0, 1
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_investment_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_investment_check (
                        release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
                        column_role, is_accounts_fallback, status, units_sum_eur, root_total_eur,
                        undistributed_eur, gap_eur, unit_count
                    ) VALUES (
                        %s, '999990000001', 2024, 'default', 'plan', 2024,
                        'plan', false, %s, 100, 100, NULL, 0, 1
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_result_check", "view_basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_result_check (
                        release_id, ars, fiscal_year, view_basis, source_plan_year, column_role
                    ) VALUES (
                        %s, '999990000001', 2024, %s, 2024, 'plan'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_result_check", "column_role"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_result_check (
                        release_id, ars, fiscal_year, view_basis, source_plan_year, column_role
                    ) VALUES (
                        %s, '999990000001', 2024, 'default', 2024, %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_supplement_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_supplement_check (
                        release_id, ars, plan_year, supplement_count, status,
                        result_overall_status, financial_overall_status, commitment_status,
                        changed_units_count, derived_units_count, changed_tables_count,
                        dropped_items_count, tax_overview_changed_count, tax_overview_unchanged_count
                    ) VALUES (
                        %s, '999990000001', 2026, 1, %s,
                        'verified', 'verified', 'unchanged',
                        1, 0, 1, 0, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_supplement_check", "result_overall_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_supplement_check (
                        release_id, ars, plan_year, supplement_count, status,
                        result_overall_status, financial_overall_status, commitment_status,
                        changed_units_count, derived_units_count, changed_tables_count,
                        dropped_items_count, tax_overview_changed_count, tax_overview_unchanged_count
                    ) VALUES (
                        %s, '999990000001', 2026, 1, 'verified',
                        %s, 'verified', 'unchanged',
                        1, 0, 1, 0, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_supplement_check", "financial_overall_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_supplement_check (
                        release_id, ars, plan_year, supplement_count, status,
                        result_overall_status, financial_overall_status, commitment_status,
                        changed_units_count, derived_units_count, changed_tables_count,
                        dropped_items_count, tax_overview_changed_count, tax_overview_unchanged_count
                    ) VALUES (
                        %s, '999990000001', 2026, 1, 'verified',
                        'verified', %s, 'unchanged',
                        1, 0, 1, 0, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_supplement_check", "commitment_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_supplement_check (
                        release_id, ars, plan_year, supplement_count, status,
                        result_overall_status, financial_overall_status, commitment_status,
                        changed_units_count, derived_units_count, changed_tables_count,
                        dropped_items_count, tax_overview_changed_count, tax_overview_unchanged_count
                    ) VALUES (
                        %s, '999990000001', 2026, 1, 'verified',
                        'verified', 'verified', %s,
                        1, 0, 1, 0, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_caveat_check", "doc_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_caveat_check (
                        release_id, ars, sha256, doc_kind, plan_year, status,
                        total_corrections_count, group_count,
                        root_result_affected_count, root_result_short_changed_count,
                        root_financial_affected_count, root_financial_short_changed_count,
                        unused_row_corrections_count,
                        held_back_result_count, held_back_financial_count
                    ) VALUES (
                        %s, '999990000001', %s, %s, 2024, 'checked',
                        4, 1, 2, 0, 0, 0, 0, 0, 0
                    )
                    """,
                    (release_id[0], "a" * 64, val),
                ),
                None,
            )[1],
            ("published.haushalt_caveat_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_caveat_check (
                        release_id, ars, sha256, doc_kind, plan_year, status,
                        total_corrections_count, group_count,
                        root_result_affected_count, root_result_short_changed_count,
                        root_financial_affected_count, root_financial_short_changed_count,
                        unused_row_corrections_count,
                        held_back_result_count, held_back_financial_count
                    ) VALUES (
                        %s, '999990000001', %s, 'budget_plan', 2024, %s,
                        4, 1, 2, 0, 0, 0, 0, 0, 0
                    )
                    """,
                    (release_id[0], "b" * 64, val),
                ),
                None,
            )[1],
            ("published.haushalt_correction", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_correction (
                        release_id, plan_year, sha256, position, kind,
                        unit_slug, unit_level, unit_name, statement, part, page, note
                    ) VALUES (
                        %s, 2026, %s, 1, %s,
                        'unit-1', 'Produktgruppe', 'Unit 1', 'result', 1, 10, 'Hinweis'
                    )
                    """,
                    (release_id[0], "0" * 64, val),
                ),
                None,
            )[1],
            ("published.haushalt_correction", "statement"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_correction (
                        release_id, plan_year, sha256, position, kind,
                        unit_slug, unit_level, unit_name, statement, part, page, note
                    ) VALUES (
                        %s, 2026, %s, 1, 'refile',
                        'unit-1', 'Produktgruppe', 'Unit 1', %s, 1, 10, 'Hinweis'
                    )
                    """,
                    (release_id[0], "0" * 64, val),
                ),
                None,
            )[1],
            ("published.haushalt_correction", "column_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_correction (
                        release_id, plan_year, sha256, position, kind,
                        unit_slug, unit_level, unit_name, statement, part, page,
                        row_no, label, column_no, column_kind, corrected_eur, note
                    ) VALUES (
                        %s, 2026, %s, 1, 'amend',
                        'unit-1', 'Produktgruppe', 'Unit 1', 'result', 1, 10,
                        1, 'Zeile 1', 6, %s, 100, 'Hinweis'
                    )
                    """,
                    (release_id[0], "0" * 64, val),
                ),
                None,
            )[1],
            ("published.finanzstatistik_break", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.finanzstatistik_break (
                        release_id, ars, indicator, source_key, fiscal_year, kind, text_de, text_en
                    ) VALUES (
                        %s, '999990000001', 'debt_core_total', 'src', 2010, %s,
                        'Hinweis auf Bruch.', 'Note on series break.'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.finanzstatistik_history_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.finanzstatistik_history_check (
                        release_id, ars, status, indicator_count,
                        tax_rate_series_count, break_count
                    ) VALUES (
                        %s, '999990000001', %s, 1, 0, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_lens_unit_check", "view"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_lens_unit_check (
                        release_id, ars, plan_year, view, status,
                        shared_unit_count, financial_unit_count
                    ) VALUES (
                        %s, '999990000001', 2024, %s, 'ok', 1, 1
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_lens_unit_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_lens_unit_check (
                        release_id, ars, plan_year, view, status,
                        shared_unit_count, financial_unit_count
                    ) VALUES (
                        %s, '999990000001', 2024, 'in_force', %s, 1, 1
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_cash_check", "doc_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_cash_check (
                        release_id, ars, sha256, doc_kind, plan_year,
                        status, rolls_forward, opening_unpopulated
                    ) VALUES (
                        %s, '999990000001', repeat('c', 64), %s, 2024,
                        'ok', true, false
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_cash_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_cash_check (
                        release_id, ars, sha256, doc_kind, plan_year,
                        status, rolls_forward, opening_unpopulated
                    ) VALUES (
                        %s, '999990000001', repeat('d', 64), 'budget_plan', 2024,
                        %s, true, false
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.haushalt_accounts_column_check", "role"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.haushalt_accounts_column_check (
                        release_id, ars, fiscal_year, column_no, column_fiscal_year,
                        role, cell_count, nonzero_count, filled
                    ) VALUES (
                        %s, '999990000001', 2024, 4, 2023,
                        %s, 10, 5, true
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("termine.run", "state"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO termine.run (source_id, fetched_at, state, records, ahead, held)
                    VALUES ('src', now(), %s, 0, 0, false)
                    """,
                    (val,),
                ),
                None,
            )[1],
            ("termine.source_record", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO termine.source_record (
                        source_id, key, title, starts, status, content_sha256,
                        first_seen_run_id, last_seen_run_id
                    ) VALUES (
                        'src', 'probe-status-rec', 'Probe', '{}'::jsonb, %s, %s, %s, %s
                    )
                    """,
                    (val, "1" * 64, termine_run_id[0], termine_run_id[0]),
                ),
                None,
            )[1],
            ("termine.event", "origin"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO termine.event (
                        public_id, title, category, origin, read_by_model,
                        released_by, corrected, updated_at
                    ) VALUES (
                        '00000000-0000-5000-8000-000000000002'::uuid,
                        'Probe', 'vereine', %s, false, 'source', ARRAY[]::text[], now()
                    )
                    """,
                    (val,),
                ),
                None,
            )[1],
            ("termine.event", "released_by"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO termine.event (
                        public_id, title, category, origin, read_by_model,
                        released_by, corrected, updated_at
                    ) VALUES (
                        '00000000-0000-5000-8000-000000000003'::uuid,
                        'Probe', 'vereine', 'feed', false, %s, ARRAY[]::text[], now()
                    )
                    """,
                    (val,),
                ),
                None,
            )[1],
            ("termine.occurrence", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO termine.occurrence (
                        event_id, original_starts_on, starts_on, status
                    ) VALUES (%s, '2027-01-10', '2027-01-10', %s)
                    """,
                    (termine_event_id[0], val),
                ),
                None,
            )[1],
            ("termine.event_record", "matched_by"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO termine.event_record (event_id, record_id, leads, matched_by)
                    VALUES (%s, %s, true, %s)
                    """,
                    (termine_event_id[0], termine_record_id[0], val),
                ),
                None,
            )[1],
            ("termine.organiser", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO termine.organiser (slug, name, kind)
                    VALUES ('probe-org', 'Probe Org', %s)
                    """,
                    (val,),
                ),
                None,
            )[1],
            ("published.termine_date", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.termine_date (
                        release_id, ars, event_public_id, slot_key, original_starts_on,
                        title, starts_on, series, status, category, feeds,
                        source_id, source_name, source_url, further_sources,
                        corrected, read_by_model, sequence, updated_at
                    ) VALUES (
                        %s, '999990000001', '00000000-0000-5000-8000-000000000010',
                        '2027-01-10', '2027-01-10', 'Probe', '2027-01-10', false, %s,
                        'vereine', ARRAY['alles']::text[], 'src', 'Source',
                        'https://example.invalid/', '[]'::jsonb, ARRAY[]::text[],
                        false, 0, now()
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.termine_feed", "feed_group"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.termine_feed (
                        release_id, ars, position, slug, title_de, title_en,
                        description_de, description_en, feed_group, ics_url, rss_url, ahead
                    ) VALUES (
                        %s, '999990000001', 0, 'alles', 'Alles', 'All',
                        'Alle Termine', 'All dates', %s,
                        'https://example.invalid/abo/alles.ics',
                        'https://example.invalid/abo/alles.xml', 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.termine_source", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.termine_source (
                        release_id, ars, source_id, name, homepage, kind,
                        terms_de, terms_en, stale, ahead
                    ) VALUES (
                        %s, '999990000001', 'src', 'Source', 'https://example.invalid/',
                        %s, 'Hinweis', 'Note', false, 0
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.election", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.election (
                        slug, kind, election_date, round, area_id, title, title_en, coverage
                    ) VALUES (
                        'probe-kind', %s, '2025-03-01', 1, %s, 'Wahl', 'Election', 'districts'
                    )
                    """,
                    (val, area_id[0]),
                ),
                None,
            )[1],
            ("wahlen.election", "coverage"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.election (
                        slug, kind, election_date, round, area_id, title, title_en, coverage
                    ) VALUES (
                        'probe-cov', 'federal', '2025-03-02', 1, %s, 'Wahl', 'Election', %s
                    )
                    """,
                    (area_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.party", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, evidence)
                    VALUES (NULL, false, 'probe-party', 'Probe Partei', 'PP', %s, 'Single printed name.')
                    """,
                    (val,),
                ),
                None,
            )[1],
            ("wahlen.load", "role"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.load (
                        election_id, municipality_id, source_id, source_title, official_url, fetched_at,
                        document_id, source_key, version, reader,
                        role, result_status, channel, is_current
                    ) VALUES (
                        %s, %s, 'src', 'Probe', 'https://example.org/p', now(),
                        %s, 'probe-role', 2, 'federal_zip 0.1.0',
                        %s, 'final', 'official', false
                    )
                    """,
                    (wahlen_election_id[0], area_id[0], doc_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.load", "result_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.load (
                        election_id, municipality_id, source_id, source_title, official_url, fetched_at,
                        document_id, source_key, version, reader,
                        role, result_status, channel, is_current
                    ) VALUES (
                        %s, %s, 'src', 'Probe', 'https://example.org/p', now(),
                        %s, 'probe-status', 3, 'federal_zip 0.1.0',
                        'second_source', %s, 'official', false
                    )
                    """,
                    (wahlen_election_id[0], area_id[0], doc_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.load", "channel"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.load (
                        election_id, municipality_id, source_id, source_title, official_url, fetched_at,
                        document_id, source_key, version, reader,
                        role, result_status, channel, is_current
                    ) VALUES (
                        %s, %s, 'src', 'Probe', 'https://example.org/p', now(),
                        %s, 'probe-channel', 4, 'federal_zip 0.1.0',
                        'second_source', 'final', %s, false
                    )
                    """,
                    (wahlen_election_id[0], area_id[0], doc_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.contest", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.contest (load_id, municipality_id, kind, position, leads)
                    VALUES (%s, %s, %s, 2, false)
                    """,
                    (wahlen_load_id[0], area_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.option", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.option (
                        contest_id, load_id, municipality_id, position, kind, printed_name, source_column
                    ) VALUES (%s, %s, %s, 1, %s, 'Option A', 'Option A')
                    """,
                    (wahlen_contest_id[0], wahlen_load_id[0], area_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.unit", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.unit (
                        load_id, municipality_id, area_id, position, is_printed_total, area_key,
                        kind, postal_mode, number, source_ref
                    ) VALUES (
                        %s, %s, %s, 1, false, '999990000001',
                        %s, NULL, '001', 'line 1'
                    )
                    """,
                    (wahlen_load_id[0], area_id[0], area_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.unit", "postal_mode"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.unit (
                        load_id, municipality_id, area_id, position, is_printed_total, area_key,
                        kind, postal_mode, number, source_ref
                    ) VALUES (
                        %s, %s, %s, 2, %s, '999990000001',
                        %s, %s, '002', 'line 2'
                    )
                    """,
                    (
                        wahlen_load_id[0],
                        area_id[0],
                        area_id[0],
                        val == "excluded",
                        "total" if val == "excluded" else "ballot_box",
                        val,
                    ),
                ),
                None,
            )[1],
            ("wahlen.unit", "election_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.unit (
                        load_id, municipality_id, area_id, position, is_printed_total, area_key,
                        kind, postal_mode, election_kind, number, source_ref
                    ) VALUES (
                        %s, %s, %s, 3, false, '999990000001',
                        'ballot_box', 'separate', %s, '003', 'line 3'
                    )
                    """,
                    (wahlen_load_id[0], area_id[0], area_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.check", "name"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.check (load_id, name, passed, status, accepted)
                    VALUES (%s, %s, true, 'passed', false)
                    """,
                    (wahlen_load_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.note", "contest"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.note (load_id, position, code, message, contest)
                    VALUES (%s, 99, 'ballots_voters_mismatch', 'probe', %s)
                    """,
                    (wahlen_load_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.reference_note", "contest"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.reference_note (
                        reference_load_id, position, code, message, contest
                    ) VALUES (%s, 99, 'ballots_voters_mismatch', 'probe', %s)
                    """,
                    (wahlen_ref_load_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_election", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_election (
                        release_id, ars, slug, kind, election_date, round,
                        title, title_en, coverage, result_status, primary_source_id
                    ) VALUES (
                        %s, '999990000001', 'probe-kind', %s, '2025-03-01', 1,
                        'Wahl', 'Election', 'districts', 'final', 'src-1'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_election", "coverage"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_election (
                        release_id, ars, slug, kind, election_date, round,
                        title, title_en, coverage, result_status, primary_source_id
                    ) VALUES (
                        %s, '999990000001', 'probe-cov', 'federal', '2025-03-01', 1,
                        'Wahl', 'Election', %s, 'final', 'src-1'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_election", "result_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_election (
                        release_id, ars, slug, kind, election_date, round,
                        title, title_en, coverage, result_status, primary_source_id
                    ) VALUES (
                        %s, '999990000001', 'probe-status', 'federal', '2025-03-01', 1,
                        'Wahl', 'Election', 'districts', %s, 'src-1'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_option", "contest_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_option (
                        release_id, ars, election_slug, contest_kind, contest_position,
                        contest_leads, option_position, option_kind, printed_name, source_column
                    ) VALUES (
                        %s, '999990000001', 'probe-el', %s, 1,
                        true, 1, 'list', 'CDU', 'CDU'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_option", "option_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_option (
                        release_id, ars, election_slug, contest_kind, contest_position,
                        contest_leads, option_position, option_kind, printed_name, source_column
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 'single', 1,
                        true, 1, %s, 'CDU', 'CDU'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_option", "party_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_option (
                        release_id, ars, election_slug, contest_kind, contest_position,
                        contest_leads, option_position, option_kind, printed_name,
                        source_column, party_kind
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 'single', 1,
                        true, 1, 'list', 'CDU', 'CDU', %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_unit", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_unit (
                        release_id, ars, election_slug, unit_key, area_key,
                        unit_position, is_printed_total, kind, postal_mode, source_ref
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 'uk-1', '999990000001',
                        1, false, %s, NULL, 'line 1'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_unit", "postal_mode"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_unit (
                        release_id, ars, election_slug, unit_key, area_key,
                        unit_position, is_printed_total, kind, postal_mode, source_ref
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 'uk-2', '999990000001',
                        2, %s, %s, %s, 'line 2'
                    )
                    """,
                    (
                        release_id[0],
                        val == "excluded",
                        "total" if val == "excluded" else "ballot_box",
                        val,
                    ),
                ),
                None,
            )[1],
            ("published.wahlen_turnout", "contest_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_turnout (
                        release_id, ars, election_slug, unit_key, contest_kind, contest_position
                    ) VALUES (%s, '999990000001', 'probe-el', 'uk-seed', %s, 1)
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_vote", "contest_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_vote (
                        release_id, ars, election_slug, unit_key,
                        contest_kind, contest_position, option_position, votes
                    ) VALUES (%s, '999990000001', 'probe-el', 'uk-seed', %s, 10, 1, 10)
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_seat", "contest_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_seat (
                        release_id, ars, election_slug, contest_kind,
                        contest_position, option_position, seats
                    ) VALUES (%s, '999990000001', 'probe-el', %s, 10, 1, 5)
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_gap", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_gap (
                        release_id, ars, position, kind, from_date, to_date,
                        missing, note_de, note_en
                    ) VALUES (
                        %s, '999990000001', 1, %s, '2020-01-01', '2020-01-01',
                        'everything', 'Hinweis', 'Note'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_gap", "missing"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_gap (
                        release_id, ars, position, kind, from_date, to_date,
                        missing, note_de, note_en
                    ) VALUES (
                        %s, '999990000001', 2, 'federal', '2020-01-01', '2020-01-01',
                        %s, 'Hinweis', 'Note'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_gap", "contest"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_gap (
                        release_id, ars, position, kind, from_date, to_date,
                        missing, note_de, note_en, contest
                    ) VALUES (
                        %s, '999990000001', 3, 'federal', '2020-01-01', '2020-01-01',
                        'votes', 'Hinweis', 'Note', %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_election_note", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_election_note (
                        release_id, ars, election_slug, position, note_de, note_en, kind
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 1, 'Hinweis', 'Note', %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_direct_vote", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_direct_vote (
                        release_id, ars, position, kind, scope, year, vote_date,
                        title_de, title_en, question_note_de, question_note_en,
                        outcome, note_de, note_en, source_url,
                        source_title_de, source_title_en, checked_on
                    ) VALUES (
                        %s, '999990000001', 1, %s, %s, 2020, %s,
                        'Titel', 'Title', %s, %s,
                        %s, 'Hinweis', 'Note', 'https://example.invalid',
                        'Quelle', 'Source', %s
                    )
                    """,
                    (
                        release_id[0],
                        val,
                        None
                        if val == "petition"
                        else ("state" if val == "state_referendum" else "municipality"),
                        None if val == "petition" else "2020-01-01",
                        None if val == "petition" else "Frage",
                        None if val == "petition" else "Question",
                        "inadmissible" if val == "petition" else "accepted",
                        None if val == "petition" else "2026-12-25",
                    ),
                ),
                None,
            )[1],
            ("published.wahlen_direct_vote", "scope"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_direct_vote (
                        release_id, ars, position, kind, scope, year, vote_date,
                        title_de, title_en, question_note_de, question_note_en,
                        outcome, note_de, note_en, source_url,
                        source_title_de, source_title_en, checked_on
                    ) VALUES (
                        %s, '999990000001', 2, %s, %s, 2020, '2020-01-01',
                        'Titel', 'Title', 'Frage', 'Question',
                        'accepted', 'Hinweis', 'Note', 'https://example.invalid',
                        'Quelle', 'Source', '2026-12-25'
                    )
                    """,
                    (
                        release_id[0],
                        "state_referendum" if val == "state" else "municipal_referendum",
                        val,
                    ),
                ),
                None,
            )[1],
            ("published.wahlen_direct_vote", "outcome"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_direct_vote (
                        release_id, ars, position, kind, scope, year, vote_date,
                        title_de, title_en, question_note_de, question_note_en,
                        outcome, note_de, note_en, source_url,
                        source_title_de, source_title_en, checked_on
                    ) VALUES (
                        %s, '999990000001', 3, %s, %s, 2020, %s,
                        'Titel', 'Title', %s, %s,
                        %s, 'Hinweis', 'Note', 'https://example.invalid',
                        'Quelle', 'Source', %s
                    )
                    """,
                    (
                        release_id[0],
                        "petition" if val == "inadmissible" else "municipal_referendum",
                        None if val == "inadmissible" else "municipality",
                        None if val == "inadmissible" else "2020-01-01",
                        None if val == "inadmissible" else "Frage",
                        None if val == "inadmissible" else "Question",
                        val,
                        None if val == "inadmissible" else "2026-12-25",
                    ),
                ),
                None,
            )[1],
            ("published.wahlen_direct_vote_result", "area_level"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_direct_vote_result (
                        release_id, ars, direct_vote_position, result_position,
                        area_level, area_name_de, area_name_en,
                        source_url, source_title_de, source_title_en, source_ref
                    ) VALUES (
                        %s, '999990000001', 10, 1,
                        %s, 'Gebiet', 'Area',
                        'https://example.invalid', 'Quelle', 'Source', 'S. 1'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_direct_vote_rule", "level"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_direct_vote_rule (
                        release_id, ars, rule_position, step_position,
                        level, title_de, title_en, step_de, step_en,
                        source_url, source_title_de, source_title_en,
                        as_of, checked_on
                    ) VALUES (
                        %s, '999990000001', 1, 1,
                        %s, 'Regel', 'Rule', 'Schritt', 'Step',
                        'https://example.invalid', 'Quelle', 'Source',
                        '2025-01-01', '2026-12-25'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_council_elsewhere", "level"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_council_elsewhere (
                        release_id, ars, level, title_de, title_en, url
                    ) VALUES (
                        %s, '999990000001', %s, 'Gremium', 'Body', 'https://example.invalid'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_date", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_date (
                        release_id, ars, position, kind, title_de, title_en,
                        certainty, year, when_de, when_en, source_url, checked_on
                    ) VALUES (
                        %s, '999990000001', 1, %s, 'Wahl', 'Election',
                        'announced', 2028, '2028', '2028',
                        'https://example.invalid', '2026-12-25'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_date", "certainty"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_date (
                        release_id, ars, position, kind, title_de, title_en,
                        certainty, year, when_de, when_en, source_url, checked_on
                    ) VALUES (
                        %s, '999990000001', 2, 'federal', 'Wahl', 'Election',
                        %s, 2028, '2028', '2028',
                        'https://example.invalid', '2026-12-25'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_source", "role"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_source (
                        release_id, ars, election_slug, source_id, core_source_id,
                        role, publisher, title, official_url, sha256, retrieved_on,
                        channel, result_status, reader, load_version
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 'src-role', 'core-src',
                        %s, 'Pub', 'Title', 'https://example.invalid', %s, '2026-12-25',
                        'official', 'final', 'federal_zip 0.1.0', 1
                    )
                    """,
                    (release_id[0], val, "0" * 64),
                ),
                None,
            )[1],
            ("published.wahlen_source", "channel"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_source (
                        release_id, ars, election_slug, source_id, core_source_id,
                        role, publisher, title, official_url, sha256, retrieved_on,
                        channel, result_status, reader, load_version
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 'src-ch', 'core-src',
                        'primary', 'Pub', 'Title', 'https://example.invalid', %s, '2026-12-25',
                        %s, 'final', 'federal_zip 0.1.0', 1
                    )
                    """,
                    (release_id[0], "0" * 64, val),
                ),
                None,
            )[1],
            ("published.wahlen_source", "result_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_source (
                        release_id, ars, election_slug, source_id, core_source_id,
                        role, publisher, title, official_url, sha256, retrieved_on,
                        channel, result_status, reader, load_version
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 'src-st', 'core-src',
                        'primary', 'Pub', 'Title', 'https://example.invalid', %s, '2026-12-25',
                        'official', %s, 'federal_zip 0.1.0', 1
                    )
                    """,
                    (release_id[0], "0" * 64, val),
                ),
                None,
            )[1],
            ("published.wahlen_check", "name"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_check (
                        release_id, ars, election_slug, source_id, name,
                        passed, status, accepted
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 'src-1', %s,
                        true, 'passed', false
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_check (
                        release_id, ars, election_slug, source_id, name,
                        passed, status, accepted
                    ) VALUES (
                        %s, '999990000001', 'probe-el', 'src-1', 'votes_equal_valid',
                        %s, %s, false
                    )
                    """,
                    (
                        release_id[0],
                        True if val == "passed" else (False if val == "failed" else None),
                        val,
                    ),
                ),
                None,
            )[1],
            ("wahlen.check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.check (load_id, name, passed, status, accepted)
                    VALUES (%s, 'votes_equal_valid', %s, %s, false)
                    """,
                    (
                        wahlen_load_id[0],
                        True if val == "passed" else (False if val == "failed" else None),
                        val,
                    ),
                ),
                None,
            )[1],
            ("wahlen.reference_load", "election_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.reference_load (
                        election_kind, election_date, round, area_id, area_level, area_key,
                        area_name_de, area_name_en, document_id, source_key, sha256,
                        version, reader, result_status, is_current
                    ) VALUES (
                        %s, '2025-02-24', 1, %s, 'country', '900000000000',
                        'Musterland', 'Sampleland', %s, 'probe-ref-kind',
                        'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
                        1, 'federal_totals 0.1.0', 'final', false
                    )
                    """,
                    (val, area_id[0], doc_id[0]),
                ),
                None,
            )[1],
            ("wahlen.reference_load", "area_level"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.reference_load (
                        election_kind, election_date, round, area_id, area_level, area_key,
                        area_name_de, area_name_en, document_id, source_key, sha256,
                        version, reader, result_status, is_current
                    ) VALUES (
                        'federal', '2025-02-25', 1, %s, %s, '900000000000',
                        'Musterland', 'Sampleland', %s, 'probe-ref-lvl',
                        'cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc',
                        1, 'federal_totals 0.1.0', 'final', false
                    )
                    """,
                    (area_id[0], val, doc_id[0]),
                ),
                None,
            )[1],
            ("wahlen.reference_load", "result_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.reference_load (
                        election_kind, election_date, round, area_id, area_level, area_key,
                        area_name_de, area_name_en, document_id, source_key, sha256,
                        version, reader, result_status, is_current
                    ) VALUES (
                        'federal', '2025-02-26', 1, %s, 'country', '900000000000',
                        'Musterland', 'Sampleland', %s, 'probe-ref-stat',
                        'dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd',
                        1, 'federal_totals 0.1.0', %s, false
                    )
                    """,
                    (area_id[0], doc_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.reference_turnout", "contest_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.reference_turnout (
                        reference_load_id, contest_kind, contest_position, basis, districts
                    ) VALUES (%s, %s, 1, 'all', 1)
                    """,
                    (wahlen_ref_load_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.reference_turnout", "basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.reference_turnout (
                        reference_load_id, contest_kind, contest_position, basis, districts
                    ) VALUES (%s, 'second_vote', 2, %s, 1)
                    """,
                    (wahlen_ref_load_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.reference_vote", "contest_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.reference_vote (
                        reference_load_id, contest_kind, contest_position, basis,
                        option_position, printed_name, option_kind, votes
                    ) VALUES (%s, %s, 11, 'all', 1, 'Option', 'list', 10)
                    """,
                    (wahlen_ref_load_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.reference_vote", "basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.reference_vote (
                        reference_load_id, contest_kind, contest_position, basis,
                        option_position, printed_name, option_kind, votes
                    ) VALUES (%s, 'second_vote', 12, %s, 1, 'Option', 'list', 10)
                    """,
                    (wahlen_ref_load_id[0], val),
                ),
                None,
            )[1],
            ("wahlen.reference_vote", "option_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO wahlen.reference_vote (
                        reference_load_id, contest_kind, contest_position, basis,
                        option_position, printed_name, option_kind, votes
                    ) VALUES (%s, 'second_vote', 13, 'all', 1, 'Option', %s, 10)
                    """,
                    (wahlen_ref_load_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_reference_turnout", "area_level"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_reference_turnout (
                        release_id, area_level, area_key, area_name_de, area_name_en,
                        election_slug, contest_kind, contest_position, basis, districts,
                        source_id, sha256
                    ) VALUES (
                        %s, %s, '900000000000', 'Musterland', 'Sampleland',
                        'probe-election-2025', 'second_vote', 1, 'all', 1,
                        'probe-src', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_reference_turnout", "contest_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_reference_turnout (
                        release_id, area_level, area_key, area_name_de, area_name_en,
                        election_slug, contest_kind, contest_position, basis, districts,
                        source_id, sha256
                    ) VALUES (
                        %s, 'country', '900000000000', 'Musterland', 'Sampleland',
                        'probe-election-2025', %s, 2, 'all', 1,
                        'probe-src', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_reference_turnout", "basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_reference_turnout (
                        release_id, area_level, area_key, area_name_de, area_name_en,
                        election_slug, contest_kind, contest_position, basis, districts,
                        source_id, sha256
                    ) VALUES (
                        %s, 'country', '900000000000', 'Musterland', 'Sampleland',
                        'probe-election-2025', 'second_vote', 3, %s, 1,
                        'probe-src', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_reference", "contest_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_reference (
                        release_id, area_key, election_slug, contest_kind, contest_position,
                        basis, option_position, printed_short, votes
                    ) VALUES (
                        %s, '900000000000', 'probe-election-2025', %s, 11,
                        'all', 1, 'Opt', 10
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.wahlen_reference", "basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.wahlen_reference (
                        release_id, area_key, election_slug, contest_kind, contest_position,
                        basis, option_position, printed_short, votes
                    ) VALUES (
                        %s, '900000000000', 'probe-election-2025', 'second_vote', 12,
                        %s, 1, 'Opt', 10
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("core.organisation", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO core.organisation (
                        owner_area_id, key, kind, name, purpose_de, purpose_en,
                        seat_area_id, area_id, area_ars
                    ) VALUES (
                        %s, 'probe-kind', %s, 'Probe Org', 'Zweck.', 'Purpose.', %s, %s, %s
                    )
                    """,
                    (
                        area_id[0],
                        val,
                        area_id[0],
                        area_id[0] if val == "municipality" else None,
                        "999990000001" if val == "municipality" else None,
                    ),
                ),
                None,
            )[1],
            ("core.organisation_relation", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO core.organisation_relation (
                        owner_area_id, holder_id, held_id, kind, share_pct
                    ) VALUES (%s, %s, %s, %s, 50.0000)
                    """,
                    (area_id[0], org_muni_id[0], org_co_id[0], val),
                ),
                None,
            )[1],
            ("published.organisation", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.organisation (
                        release_id, key, kind, kind_label_de, kind_label_en,
                        name, purpose_de, purpose_en
                    ) VALUES (
                        %s, 'probe-pub-org', %s, 'Label DE', 'Label EN',
                        'Probe Org', 'Zweck.', 'Purpose.'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.organisation_relation", "kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.organisation_relation (
                        release_id, holder_key, held_key, kind
                    ) VALUES (%s, 'probe-muni', 'probe-co', %s)
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("beteiligungen.holding_fact", "metric"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO beteiligungen.holding_fact (
                        area_id, organisation_id, fiscal_year, metric, basis,
                        value, unit, overview, printed_name, source_id,
                        document_id, document_year, document_kind, page
                    ) VALUES (
                        %s, %s, 2025, %s, 'actual', 1000, 'EUR',
                        'nr13_overview', 'Probe GmbH', 'src', %s, 2026, 'budget_plan', 58
                    )
                    """,
                    (area_id[0], org_co_id[0], val, doc_id[0]),
                ),
                None,
            )[1],
            ("beteiligungen.holding_fact", "basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO beteiligungen.holding_fact (
                        area_id, organisation_id, fiscal_year, metric, basis,
                        value, unit, overview, printed_name, source_id,
                        document_id, document_year, document_kind, page
                    ) VALUES (
                        %s, %s, 2025, 'capital', %s, 1000, 'EUR',
                        'nr13_overview', 'Probe GmbH', 'src', %s, 2026, 'budget_plan', 58
                    )
                    """,
                    (area_id[0], org_co_id[0], val, doc_id[0]),
                ),
                None,
            )[1],
            ("beteiligungen.holding_fact", "unit"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO beteiligungen.holding_fact (
                        area_id, organisation_id, fiscal_year, metric, basis,
                        value, unit, overview, printed_name, source_id,
                        document_id, document_year, document_kind, page
                    ) VALUES (
                        %s, %s, 2025, 'capital', 'actual', 1000, %s,
                        'nr13_overview', 'Probe GmbH', 'src', %s, 2026, 'budget_plan', 58
                    )
                    """,
                    (area_id[0], org_co_id[0], val, doc_id[0]),
                ),
                None,
            )[1],
            ("beteiligungen.holding_fact", "overview"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO beteiligungen.holding_fact (
                        area_id, organisation_id, fiscal_year, metric, basis,
                        value, unit, overview, printed_name, source_id,
                        document_id, document_year, document_kind, page
                    ) VALUES (
                        %s, %s, 2025, 'capital', 'actual', 1000, 'EUR',
                        %s, 'Probe GmbH', 'src', %s, 2026, 'budget_plan', 58
                    )
                    """,
                    (area_id[0], org_co_id[0], val, doc_id[0]),
                ),
                None,
            )[1],
            ("beteiligungen.holding_fact", "document_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO beteiligungen.holding_fact (
                        area_id, organisation_id, fiscal_year, metric, basis,
                        value, unit, overview, printed_name, source_id,
                        document_id, document_year, document_kind, page
                    ) VALUES (
                        %s, %s, 2025, 'capital', 'actual', 1000, 'EUR',
                        'nr13_overview', 'Probe GmbH', 'src', %s, 2026, %s, 58
                    )
                    """,
                    (area_id[0], org_co_id[0], doc_id[0], val),
                ),
                None,
            )[1],
            ("beteiligungen.sum_check", "overview"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO beteiligungen.sum_check (
                        area_id, document_id, overview, check_kind, subject,
                        printed_value, computed_value, tolerance, status, page
                    ) VALUES (
                        %s, %s, %s, 'total_debt_i', '2026', 100, 100, 0, 'exact', 74
                    )
                    """,
                    (area_id[0], doc_id[0], val),
                ),
                None,
            )[1],
            ("beteiligungen.sum_check", "check_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO beteiligungen.sum_check (
                        area_id, document_id, overview, check_kind, subject,
                        printed_value, computed_value, tolerance, status, page
                    ) VALUES (
                        %s, %s, 'nr17_total_debt', %s, '2026', 100, 100, 0, 'exact', 74
                    )
                    """,
                    (area_id[0], doc_id[0], val),
                ),
                None,
            )[1],
            ("beteiligungen.sum_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO beteiligungen.sum_check (
                        area_id, document_id, overview, check_kind, subject,
                        printed_value, computed_value, tolerance, status, page
                    ) VALUES (
                        %s, %s, 'nr17_total_debt', 'total_debt_i', '2026',
                        100, 100, 0, %s, 74
                    )
                    """,
                    (area_id[0], doc_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_fact", "metric"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_fact (
                        release_id, ars, area_name, organisation_key, fiscal_year,
                        metric, basis, value, unit, overview, printed_name,
                        document_year, document_kind, document_title, official_url,
                        document_sha256, page, selected, conflict_status
                    ) VALUES (
                        %s, '999990000001', 'Seed Area', 'probe-co', 2025,
                        %s, 'actual', 1000, 'EUR', 'nr13_overview', 'Probe GmbH',
                        2026, 'budget_plan', 'Plan 2026', 'https://example.invalid/p.pdf',
                        repeat('a', 64), 58, true, 'single'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_fact", "basis"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_fact (
                        release_id, ars, area_name, organisation_key, fiscal_year,
                        metric, basis, value, unit, overview, printed_name,
                        document_year, document_kind, document_title, official_url,
                        document_sha256, page, selected, conflict_status
                    ) VALUES (
                        %s, '999990000001', 'Seed Area', 'probe-co', 2025,
                        'capital', %s, 1000, 'EUR', 'nr13_overview', 'Probe GmbH',
                        2026, 'budget_plan', 'Plan 2026', 'https://example.invalid/p.pdf',
                        repeat('a', 64), 58, true, 'single'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_fact", "unit"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_fact (
                        release_id, ars, area_name, organisation_key, fiscal_year,
                        metric, basis, value, unit, overview, printed_name,
                        document_year, document_kind, document_title, official_url,
                        document_sha256, page, selected, conflict_status
                    ) VALUES (
                        %s, '999990000001', 'Seed Area', 'probe-co', 2025,
                        'capital', 'actual', 1000, %s, 'nr13_overview', 'Probe GmbH',
                        2026, 'budget_plan', 'Plan 2026', 'https://example.invalid/p.pdf',
                        repeat('a', 64), 58, true, 'single'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_fact", "overview"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_fact (
                        release_id, ars, area_name, organisation_key, fiscal_year,
                        metric, basis, value, unit, overview, printed_name,
                        document_year, document_kind, document_title, official_url,
                        document_sha256, page, selected, conflict_status
                    ) VALUES (
                        %s, '999990000001', 'Seed Area', 'probe-co', 2025,
                        'capital', 'actual', 1000, 'EUR', %s, 'Probe GmbH',
                        2026, 'budget_plan', 'Plan 2026', 'https://example.invalid/p.pdf',
                        repeat('a', 64), 58, true, 'single'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_fact", "document_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_fact (
                        release_id, ars, area_name, organisation_key, fiscal_year,
                        metric, basis, value, unit, overview, printed_name,
                        document_year, document_kind, document_title, official_url,
                        document_sha256, page, selected, conflict_status
                    ) VALUES (
                        %s, '999990000001', 'Seed Area', 'probe-co', 2025,
                        'capital', 'actual', 1000, 'EUR', 'nr13_overview', 'Probe GmbH',
                        2026, %s, 'Plan 2026', 'https://example.invalid/p.pdf',
                        repeat('a', 64), 58, true, 'single'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_fact", "conflict_status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_fact (
                        release_id, ars, area_name, organisation_key, fiscal_year,
                        metric, basis, value, unit, overview, printed_name,
                        document_year, document_kind, document_title, official_url,
                        document_sha256, page, selected, conflict_status
                    ) VALUES (
                        %s, '999990000001', 'Seed Area', 'probe-co', 2025,
                        'capital', 'actual', 1000, 'EUR', 'nr13_overview', 'Probe GmbH',
                        2026, 'budget_plan', 'Plan 2026', 'https://example.invalid/p.pdf',
                        repeat('a', 64), 58, true, %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_check", "check_group"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_check (
                        release_id, ars, check_group, overview, check_kind, subject, status
                    ) VALUES (
                        %s, '999990000001', %s, 'nr17_total_debt', 'total_debt_i', '2026', 'exact'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_check", "overview"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_check (
                        release_id, ars, check_group, overview, check_kind, subject, status
                    ) VALUES (
                        %s, '999990000001', 'sum', %s, 'total_debt_i', '2026', 'exact'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_check", "check_kind"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_check (
                        release_id, ars, check_group, overview, check_kind, subject, status
                    ) VALUES (
                        %s, '999990000001', 'sum', 'nr17_total_debt', %s, '2026', 'exact'
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
            ("published.beteiligungen_check", "status"): lambda c, val: (
                c.execute(
                    """
                    INSERT INTO published.beteiligungen_check (
                        release_id, ars, check_group, overview, check_kind, subject, status
                    ) VALUES (
                        %s, '999990000001', 'sum', 'nr17_total_debt', 'total_debt_i', '2026', %s
                    )
                    """,
                    (release_id[0], val),
                ),
                None,
            )[1],
        }

        assert set(probes) == set(declared_code_columns), (
            f"Probe coverage mismatch: {set(probes) ^ set(declared_code_columns)}"
        )

        for key, codes in declared_code_columns.items():
            probe = probes[key]
            for valid_code in codes:
                with pytest.raises(_RollbackSavepoint), conn.transaction():
                    probe(conn, valid_code)
                    raise _RollbackSavepoint
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                probe(conn, "__invalid_code__")


@pytest.mark.system
@pytest.mark.timeout(30)
def test_malenter_api_role_privileges(
    database_url: str,
    spec_tables_dir: Path,
) -> None:
    """Requirement 8c: ``malenter_api`` reads only ``published`` and cannot write anywhere."""
    db.upgrade(database_url, "head")
    published_tables = [
        spec["table"]
        for spec in _load_specs(spec_tables_dir)
        if spec["table"].startswith("published.")
    ]
    assert published_tables

    with psycopg.connect(database_url) as conn:
        usable_schemas = {
            row[0]
            for row in conn.execute(
                """
                SELECT nspname::text
                FROM pg_namespace
                WHERE has_schema_privilege('malenter_api', oid, 'USAGE')
                  AND nspname NOT IN ('pg_catalog', 'information_schema')
                  AND left(nspname, 3) <> 'pg_'
                """
            ).fetchall()
        }
        assert usable_schemas == {"published"}, (
            f"malenter_api must have USAGE only on published, got {sorted(usable_schemas)}"
        )

        conn.execute("SET ROLE malenter_api")
        for table in published_tables:
            schema_name, table_name = table.split(".")
            row = conn.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema_name, table_name))
            ).fetchone()
            assert row == (0,)

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("CREATE TEMP TABLE _api_probe (x integer)")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM haushalt.amount")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM bevoelkerung.population")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM finanzstatistik.indicator")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM wahlen.election")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM core.document")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM core.area_level")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM core.area")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM core.area_relation")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM core.organisation")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM core.organisation_relation")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM beteiligungen.holding_fact")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM beteiligungen.sum_check")

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """
                INSERT INTO published.release
                    (release_id, dataset_id, label, released_at, licence, ars, area_name)
                VALUES (1, 'haushalt', '2026-12-17.1', now(), 'CC-BY-4.0', '999990000001', 'Test')
                """
            )

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """
                INSERT INTO published.source
                    (release_id, source_id, title, publisher, address, licence)
                VALUES (1, 'src', 'Source', 'Publisher', 'https://example.org/', 'DL-DE-BY-2.0')
                """
            )

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """
                INSERT INTO published.bevoelkerung_population
                    (release_id, ars, area_name, reference_date, residents, official_url, sha256)
                VALUES (
                    1, '999990000001', 'Test', '2025-12-31', 1000,
                    'https://example.org/pop.xlsx', repeat('a', 64)
                )
                """
            )

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """
                INSERT INTO published.finanzstatistik_indicator
                    (
                        release_id, ars, area_name, fiscal_year, indicator, value, unit,
                        source_key, source_title, publisher, licence, official_url, sha256
                    )
                VALUES (
                    1, '999990000001', 'Test', 2024, 'debt_core_total', 1000.00, 'EUR',
                    'src', 'Source', 'Publisher', 'DL-DE-BY-2.0',
                    'https://example.org/debt.xlsx', repeat('a', 64)
                )
                """
            )


@pytest.mark.system
@pytest.mark.timeout(30)
def test_loader_and_release_role_privileges(database_url: str) -> None:
    """Requirement 8d: ``malenter_loader`` cannot write ``published``; ``malenter_release`` can."""
    db.upgrade(database_url, "head")

    with psycopg.connect(database_url) as conn:
        area_row = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('municipality', 'ars', '999990000001', '999990000001', 'Test Area') "
            "RETURNING id"
        ).fetchone()
        conn.execute(
            "INSERT INTO core.dataset (id, title, description, licence, cadence) "
            "VALUES ('haushalt', 'Budget', 'Desc', 'CC-BY-4.0', 'yearly')"
        )
        assert area_row is not None
        area_id = area_row[0]

        conn.execute("SET ROLE malenter_loader")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """
                INSERT INTO published.release
                    (release_id, dataset_id, label, released_at, licence, ars, area_name)
                VALUES (1, 'haushalt', '2026-12-17.1', now(), 'CC-BY-4.0', '999990000001', 'Test')
                """
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM published.release")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM published.source")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM published.bevoelkerung_population")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT count(*) FROM published.finanzstatistik_indicator")

        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) "
            "VALUES ('src', 'Source', 'Publisher', 'https://example.org/')"
        )
        doc_row = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at)
            VALUES
                ('src', 'budget_plan', 'Plan', 'https://example.org/p.pdf', 'p.pdf', %s, 100, now())
            RETURNING id
            """,
            ("c" * 64,),
        ).fetchone()
        assert doc_row is not None
        conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2026, 'budget_pdf', '0.1.0')
            """,
            (doc_row[0], area_id),
        )
        assert conn.execute("SELECT count(*) FROM haushalt.current_load").fetchone() == (1,)
        conn.execute(
            """
            INSERT INTO bevoelkerung.population
                (area_id, reference_date, residents, male, female, basis, document_id, loaded_at)
            VALUES (%s, '2025-12-31', 1000, 490, 510, 'Zensus 2022', %s, now())
            """,
            (area_id, doc_row[0]),
        )
        assert conn.execute("SELECT count(*) FROM bevoelkerung.population").fetchone() == (1,)
        conn.execute(
            """
            INSERT INTO finanzstatistik.indicator
                (area_id, fiscal_year, indicator, value, unit, source_id, document_id, loaded_at)
            VALUES (%s, 2024, 'debt_core_total', 1000.00, 'EUR', 'src', %s, now())
            """,
            (area_id, doc_row[0]),
        )
        assert conn.execute("SELECT count(*) FROM finanzstatistik.indicator").fetchone() == (1,)

        # Loader reads all three core area tables, inserts into core.area and core.area_relation,
        # and cannot update or delete any of them or insert into core.area_level.
        assert conn.execute("SELECT count(*) FROM core.area_level").fetchone() == (12,)
        assert conn.execute("SELECT count(*) FROM core.area").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM core.area_relation").fetchone() == (0,)
        child_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name)
            VALUES ('locality', 'local', %s, NULL, 'Village A')
            RETURNING id
            """,
            (build_local_key("999990000001", "village-a"),),
        ).fetchone()
        assert child_row is not None
        child_area_id = int(child_row[0])
        conn.execute(
            """
            INSERT INTO core.area_relation (parent_id, child_id, hierarchy)
            VALUES (%s, %s, 'administrative')
            """,
            (area_id, child_area_id),
        )
        assert conn.execute("SELECT count(*) FROM core.area_relation").fetchone() == (1,)

        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                "INSERT INTO core.area_level (code, hierarchy, description) "
                "VALUES ('custom', 'administrative', 'Disallowed')"
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("UPDATE core.area_level SET description = 'x' WHERE code = 'municipality'")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("DELETE FROM core.area_level WHERE code = 'municipality'")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("UPDATE core.area SET name = 'Mutated' WHERE id = %s", (child_area_id,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("DELETE FROM core.area WHERE id = %s", (child_area_id,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                "UPDATE core.area_relation SET valid_from = '2025-01-01' WHERE child_id = %s",
                (child_area_id,),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("DELETE FROM core.area_relation WHERE child_id = %s", (child_area_id,))

        conn.execute("RESET ROLE")
        conn.execute("SET ROLE malenter_release")

        assert conn.execute("SELECT count(*) FROM core.area_level").fetchone() == (12,)
        assert conn.execute("SELECT count(*) FROM core.area").fetchone() == (2,)
        assert conn.execute("SELECT count(*) FROM core.area_relation").fetchone() == (1,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                "INSERT INTO core.area_level (code, hierarchy, description) "
                "VALUES ('custom', 'administrative', 'Disallowed')"
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                "INSERT INTO core.area (level, key_scheme, key, ars, name) "
                "VALUES ('locality', 'local', %s, NULL, 'Village B')",
                (build_local_key("999990000001", "village-b"),),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                "INSERT INTO core.area_relation (parent_id, child_id, hierarchy) "
                "VALUES (%s, %s, 'federal')",
                (area_id, child_area_id),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("UPDATE core.area SET name = 'Mutated' WHERE id = %s", (child_area_id,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("DELETE FROM core.area_relation WHERE child_id = %s", (child_area_id,))

        assert conn.execute("SELECT count(*) FROM haushalt.current_load").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM bevoelkerung.population").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM finanzstatistik.indicator").fetchone() == (1,)
        rel_row = conn.execute(
            """
            INSERT INTO core.release (dataset_id, label, released_at, released_by)
            VALUES ('haushalt', '2026-12-17.1', now(), 'releaser')
            RETURNING id
            """
        ).fetchone()
        assert rel_row is not None
        rel_id = rel_row[0]

        conn.execute(
            """
            INSERT INTO published.release
                (release_id, dataset_id, label, released_at, licence, ars, area_name)
            VALUES (%s, 'haushalt', '2026-12-17.1', now(), 'CC-BY-4.0', '999990000001', 'Test Area')
            """,
            (rel_id,),
        )
        conn.execute(
            """
            INSERT INTO published.source
                (release_id, source_id, title, publisher, address, licence)
            VALUES (%s, 'src', 'Source', 'Publisher', 'https://example.org/', 'CC-BY-4.0')
            """,
            (rel_id,),
        )
        conn.execute(
            """
            INSERT INTO published.haushalt_document
                (release_id, plan_year, kind, title, official_url, sha256, pages, fetched_at, tables, held_back)
            VALUES
                (%s, 2026, 'budget_plan', 'Plan', 'https://example.org/p.pdf', %s, 10, now(), 1, 0)
            """,
            (rel_id, "c" * 64),
        )
        conn.execute(
            """
            INSERT INTO published.bevoelkerung_population
                (release_id, ars, area_name, reference_date, residents, male, female, basis, official_url, sha256)
            VALUES
                (%s, '999990000001', 'Test Area', '2025-12-31', 1000, 490, 510, 'Zensus 2022', 'https://example.org/p.xlsx', %s)
            """,
            (rel_id, "c" * 64),
        )
        conn.execute(
            """
            INSERT INTO published.finanzstatistik_indicator
                (
                    release_id, ars, area_name, fiscal_year, indicator, value, unit,
                    source_key, source_title, publisher, licence, official_url, sha256
                )
            VALUES (
                %s, '999990000001', 'Test Area', 2024, 'debt_core_total', 1000.00, 'EUR',
                'src', 'Source', 'Publisher', 'DL-DE-BY-2.0', 'https://example.org/d.xlsx', %s
            )
            """,
            (rel_id, "c" * 64),
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """
                INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
                VALUES (%s, %s, 2026, 'budget_pdf', '0.1.0')
                """,
                (doc_row[0], area_id),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """
                INSERT INTO bevoelkerung.population
                    (area_id, reference_date, residents, document_id, loaded_at)
                VALUES (%s, '2024-12-31', 990, %s, now())
                """,
                (area_id, doc_row[0]),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute(
                """
                INSERT INTO finanzstatistik.indicator
                    (area_id, fiscal_year, indicator, value, unit, source_id, document_id, loaded_at)
                VALUES (%s, 2023, 'debt_core_total', 900.00, 'EUR', 'src', %s, now())
                """,
                (area_id, doc_row[0]),
            )


@pytest.mark.system
@pytest.mark.timeout(30)
def test_role_privileges_match_contract_for_every_relation_and_future_tables(
    database_url: str,
    role_privilege_contract: Any,
) -> None:
    """Requirement 5 + L1 + default privileges: pin every right of all three roles table by table."""
    db.upgrade(database_url, "head")

    def expected_future_table_privs(role: str, schema: str) -> set[str]:
        write = {"SELECT", "INSERT", "UPDATE", "DELETE"}
        if role == "malenter_loader":
            if schema in {"haushalt", "bevoelkerung", "finanzstatistik", "beteiligungen", "intake"}:
                return write
            return {"SELECT"} if schema == "core" else set()
        if role == "malenter_release":
            if schema == "published":
                return write
            return (
                {"SELECT"}
                if schema
                in {"core", "haushalt", "bevoelkerung", "finanzstatistik", "beteiligungen"}
                else set()
            )
        if role == "malenter_api":
            return {"SELECT"} if schema == "published" else set()
        return set()

    with psycopg.connect(database_url) as conn:
        # 1. Pin schema privileges (USAGE, CREATE) across every non-system schema.
        non_system_schemas = conn.execute(
            """
            SELECT oid, nspname::text
            FROM pg_namespace
            WHERE nspname NOT IN ('pg_catalog', 'information_schema')
              AND left(nspname, 3) <> 'pg_'
            ORDER BY nspname
            """
        ).fetchall()
        actual_schema_names = {name for _, name in non_system_schemas}
        assert set(role_privilege_contract.schemas).issubset(actual_schema_names)
        for oid, schema_name in non_system_schemas:
            schema_contract = role_privilege_contract.schemas.get(schema_name, {})
            for role in role_privilege_contract.roles:
                want = schema_contract.get(role, frozenset())
                for priv in ALL_SCHEMA_PRIVILEGES:
                    row = conn.execute(
                        "SELECT has_schema_privilege(%s, %s::oid, %s)",
                        (role, oid, priv),
                    ).fetchone()
                    assert row is not None
                    assert row[0] is (priv in want), (
                        f"{role} {priv} on schema {schema_name}: "
                        f"expected {priv in want}, got {row[0]}"
                    )

        # 2. Pin every table and view in the four platform schemas against the explicit matrix.
        relations = conn.execute(
            """
            SELECT c.oid, n.nspname::text, c.relname::text
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = ANY(%s) AND c.relkind IN ('r', 'v')
            ORDER BY n.nspname, c.relname
            """,
            (list(PLATFORM_SCHEMAS),),
        ).fetchall()
        actual_relations = {f"{schema}.{name}": oid for oid, schema, name in relations}
        assert set(actual_relations) == set(role_privilege_contract.relations), (
            "Relation set drifted from pinned privilege contract: "
            f"{set(actual_relations) ^ set(role_privilege_contract.relations)}"
        )

        for fqname, oid in sorted(actual_relations.items()):
            rel_contract = role_privilege_contract.relations[fqname]
            for role in role_privilege_contract.roles:
                want = rel_contract[role]
                for priv in ALL_TABLE_PRIVILEGES:
                    row = conn.execute(
                        "SELECT has_table_privilege(%s, %s::oid, %s)",
                        (role, oid, priv),
                    ).fetchone()
                    assert row is not None
                    assert row[0] is (priv in want), (
                        f"{role} {priv} on {fqname}: expected {priv in want}, got {row[0]}"
                    )

        # 3. Pin every sequence in the four platform schemas against the explicit matrix.
        sequences = conn.execute(
            """
            SELECT c.oid, n.nspname::text, c.relname::text
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = ANY(%s) AND c.relkind = 'S'
            ORDER BY n.nspname, c.relname
            """,
            (list(PLATFORM_SCHEMAS),),
        ).fetchall()
        actual_sequences = {f"{schema}.{name}": oid for oid, schema, name in sequences}
        assert set(actual_sequences) == set(role_privilege_contract.sequences), (
            "Sequence set drifted from pinned privilege contract: "
            f"{set(actual_sequences) ^ set(role_privilege_contract.sequences)}"
        )

        for fqname, oid in sorted(actual_sequences.items()):
            seq_contract = role_privilege_contract.sequences[fqname]
            for role in role_privilege_contract.roles:
                want = seq_contract[role]
                for priv in ALL_SEQUENCE_PRIVILEGES:
                    row = conn.execute(
                        "SELECT has_sequence_privilege(%s, %s::oid, %s)",
                        (role, oid, priv),
                    ).fetchone()
                    assert row is not None
                    assert row[0] is (priv in want), (
                        f"{role} {priv} on sequence {fqname}: expected {priv in want}, got {row[0]}"
                    )

        # Verify malenter_owner exists as NOLOGIN and owns the four schemas and all relations.
        owner_row = conn.execute(
            "SELECT rolcanlogin FROM pg_roles WHERE rolname = %s",
            (OWNER_ROLE,),
        ).fetchone()
        assert owner_row == (False,), f"{OWNER_ROLE} must exist as a NOLOGIN role"

        schema_owners = {
            row[0]: row[1]
            for row in conn.execute(
                """
                SELECT nspname::text, pg_get_userbyid(nspowner)::text
                FROM pg_namespace
                WHERE nspname = ANY(%s)
                """,
                (list(PLATFORM_SCHEMAS),),
            ).fetchall()
        }
        assert schema_owners == dict.fromkeys(PLATFORM_SCHEMAS, OWNER_ROLE)

        relation_owners = {
            f"{row[0]}.{row[1]}": row[2]
            for row in conn.execute(
                """
                SELECT n.nspname::text, c.relname::text, pg_get_userbyid(c.relowner)::text
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = ANY(%s) AND c.relkind IN ('r', 'v')
                """,
                (list(PLATFORM_SCHEMAS),),
            ).fetchall()
        }
        assert all(owner == OWNER_ROLE for owner in relation_owners.values()), (
            f"All platform relations must be owned by {OWNER_ROLE}: {relation_owners}"
        )

        # Verify ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner applies when a
        # *different* superuser assumes malenter_owner to create future tables.
        probe_admin = f"malenter_probe_su_{secrets.token_hex(4)}"
        with pytest.raises(_RollbackSavepoint), conn.transaction():
            conn.execute(sql.SQL("CREATE ROLE {} SUPERUSER").format(sql.Identifier(probe_admin)))
            conn.execute(
                sql.SQL("SET LOCAL SESSION AUTHORIZATION {}").format(sql.Identifier(probe_admin))
            )
            conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(OWNER_ROLE)))
            conn.execute("CREATE TABLE core._future_probe (id integer PRIMARY KEY)")
            conn.execute("CREATE TABLE haushalt._future_probe (id serial PRIMARY KEY)")
            conn.execute("CREATE TABLE bevoelkerung._future_probe (id serial PRIMARY KEY)")
            conn.execute("CREATE TABLE finanzstatistik._future_probe (id serial PRIMARY KEY)")
            conn.execute("CREATE TABLE beteiligungen._future_probe (id serial PRIMARY KEY)")
            conn.execute("CREATE TABLE intake._future_probe (id serial PRIMARY KEY, note text)")
            conn.execute("CREATE TABLE published._future_probe (id serial PRIMARY KEY)")
            conn.execute("RESET ROLE")

            probe_tables = (
                ("core", "_future_probe"),
                ("haushalt", "_future_probe"),
                ("bevoelkerung", "_future_probe"),
                ("finanzstatistik", "_future_probe"),
                ("beteiligungen", "_future_probe"),
                ("intake", "_future_probe"),
                ("published", "_future_probe"),
            )
            for role in PLATFORM_ROLES:
                for schema, name in probe_tables:
                    want = expected_future_table_privs(role, schema)
                    for priv in ALL_TABLE_PRIVILEGES:
                        row = conn.execute(
                            "SELECT has_table_privilege(%s, %s, %s)",
                            (role, f"{schema}.{name}", priv),
                        ).fetchone()
                        assert row is not None
                        assert row[0] is (priv in want), (
                            f"default privilege {role} {priv} on {schema}.{name}: "
                            f"expected {priv in want}, got {row[0]}"
                        )

            expected_seq_privs: dict[tuple[str, str], set[str]] = {
                ("malenter_loader", "haushalt._future_probe_id_seq"): {"USAGE", "SELECT"},
                ("malenter_loader", "bevoelkerung._future_probe_id_seq"): {"USAGE", "SELECT"},
                ("malenter_loader", "finanzstatistik._future_probe_id_seq"): {"USAGE", "SELECT"},
                ("malenter_loader", "beteiligungen._future_probe_id_seq"): {"USAGE", "SELECT"},
                ("malenter_loader", "intake._future_probe_id_seq"): {"USAGE", "SELECT"},
                ("malenter_release", "published._future_probe_id_seq"): {"USAGE", "SELECT"},
            }
            for seq in (
                "haushalt._future_probe_id_seq",
                "bevoelkerung._future_probe_id_seq",
                "finanzstatistik._future_probe_id_seq",
                "beteiligungen._future_probe_id_seq",
                "intake._future_probe_id_seq",
                "published._future_probe_id_seq",
            ):
                for role in PLATFORM_ROLES:
                    want_seq = expected_seq_privs.get((role, seq), set())
                    for priv in ALL_SEQUENCE_PRIVILEGES:
                        row = conn.execute(
                            "SELECT has_sequence_privilege(%s, %s, %s)",
                            (role, seq, priv),
                        ).fetchone()
                        assert row is not None
                        assert row[0] is (priv in want_seq), (
                            f"default sequence privilege {role} {priv} on {seq}: "
                            f"expected {priv in want_seq}, got {row[0]}"
                        )
            raise _RollbackSavepoint


def _normalized_public_acl(conn: psycopg.Connection[Any]) -> list[tuple[Any, ...]]:
    return conn.execute(
        """
        SELECT (a).grantor, (a).grantee, (a).privilege_type, (a).is_grantable
        FROM (
            SELECT aclexplode(COALESCE(nspacl, acldefault('n', nspowner))) AS a
            FROM pg_namespace
            WHERE nspname = 'public'
        ) s
        ORDER BY 1, 2, 3, 4
        """
    ).fetchall()


def _normalized_database_acl(conn: psycopg.Connection[Any]) -> list[tuple[Any, ...]]:
    return conn.execute(
        """
        SELECT (a).grantor, (a).grantee, (a).privilege_type, (a).is_grantable
        FROM (
            SELECT aclexplode(COALESCE(datacl, acldefault('d', datdba))) AS a
            FROM pg_database
            WHERE datname = current_database()
        ) s
        ORDER BY 1, 2, 3, 4
        """
    ).fetchall()


@pytest.mark.system
@pytest.mark.timeout(30)
def test_downgrade_base_and_reupgrade_head(
    database_url: str,
    spec_tables_dir: Path,
) -> None:
    """Requirement 8e + Finding 1: ``downgrade base`` restores ``public`` and DB ACLs, keeps roles/PostGIS."""
    with psycopg.connect(database_url) as conn:
        public_acl_before = _normalized_public_acl(conn)
        db_acl_before = _normalized_database_acl(conn)

    db.upgrade(database_url, "head")
    db.downgrade(database_url, "base")

    with psycopg.connect(database_url) as conn:
        remaining_schemas = conn.execute(
            "SELECT nspname FROM pg_namespace WHERE nspname = ANY(%s)",
            (list(PLATFORM_SCHEMAS),),
        ).fetchall()
        assert remaining_schemas == []

        roles = {
            row[0]: row[1]
            for row in conn.execute(
                "SELECT rolname, rolcanlogin FROM pg_roles WHERE rolname = ANY(%s)",
                (list(ALL_CLUSTER_ROLES),),
            ).fetchall()
        }
        assert roles == dict.fromkeys(ALL_CLUSTER_ROLES, False)

        ext = conn.execute("SELECT extname FROM pg_extension WHERE extname = 'postgis'").fetchone()
        assert ext is not None

        assert _normalized_public_acl(conn) == public_acl_before
        assert _normalized_database_acl(conn) == db_acl_before

    db.upgrade(database_url, "head")
    # Also verify a one-step downgrade (0003 -> 0002) and re-upgrade restores PUBLIC revocations.
    db.downgrade(database_url, "0002")
    db.upgrade(database_url, "head")

    expected_tables = {spec["table"] for spec in _load_specs(spec_tables_dir)}
    with psycopg.connect(database_url) as conn:
        actual_tables = {
            f"{row[0]}.{row[1]}"
            for row in conn.execute(
                """
                SELECT n.nspname, c.relname
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = ANY(%s) AND c.relkind = 'r'
                """,
                (list(PLATFORM_SCHEMAS),),
            ).fetchall()
        }
        assert actual_tables == expected_tables
        api_public = conn.execute(
            "SELECT has_schema_privilege('malenter_api', 'public', 'USAGE')"
        ).fetchone()
        assert api_public == (False,)


@pytest.mark.system
@pytest.mark.timeout(30)
def test_cli_upgrade_and_current(cli_database_env: dict[str, str]) -> None:
    """``python -m malenter db upgrade`` and ``db current`` work end-to-end."""
    upgrade = subprocess.run(
        [sys.executable, "-m", "malenter", "db", "upgrade"],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert upgrade.returncode == 0, upgrade.stderr

    current = subprocess.run(
        [sys.executable, "-m", "malenter", "db", "current"],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert current.returncode == 0, current.stderr
    assert "(head)" in current.stdout


@pytest.mark.system
@pytest.mark.timeout(30)
def test_concurrent_first_migrations_do_not_collide(
    cli_database_env: dict[str, str],
    second_database_url: str,
) -> None:
    """Two simultaneous first upgrades in separate processes must not collide on ``CREATE ROLE``."""
    url_a = cli_database_env[config.DATABASE_URL_ENV]
    url_b = second_database_url

    # Drop cluster-wide platform roles when no other database references them so
    # both subprocesses actually race from a cluster without the roles.
    with psycopg.connect(url_a, autocommit=True) as conn:
        try:
            conn.execute(
                "DROP ROLE IF EXISTS malenter_owner, malenter_loader, malenter_release, malenter_api"
            )
        except psycopg.errors.DependentObjectsStillExist:
            pytest.skip("Platform roles are still referenced by another database in the cluster")

    env_a = dict(cli_database_env)
    env_b = {**cli_database_env, config.DATABASE_URL_ENV: url_b}
    cmd = [sys.executable, "-m", "malenter", "db", "upgrade"]

    proc_a = subprocess.Popen(
        cmd,
        env=env_a,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    proc_b = subprocess.Popen(
        cmd,
        env=env_b,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    _, err_a = proc_a.communicate(timeout=25)
    _, err_b = proc_b.communicate(timeout=25)
    assert proc_a.returncode == 0, err_a
    assert proc_b.returncode == 0, err_b

    for url in (url_a, url_b):
        with psycopg.connect(url) as conn:
            row = conn.execute("SELECT to_regclass('core.area')").fetchone()
            assert row is not None and row[0] == "core.area"
            roles = {
                r[0]: r[1]
                for r in conn.execute(
                    "SELECT rolname, rolcanlogin FROM pg_roles WHERE rolname = ANY(%s)",
                    (list(ALL_CLUSTER_ROLES),),
                ).fetchall()
            }
            assert roles == dict.fromkeys(ALL_CLUSTER_ROLES, False)


def _write_owner_switch_probe_migration(migrations_copy: Path) -> tuple[str, str, str]:
    """Append a throwaway owner-switch probe revision immediately above current ``head``."""
    head_rev = ScriptDirectory(str(migrations_copy)).get_current_head()
    assert head_rev is not None, "Expected a single linear migration head"
    next_rev = f"{int(head_rev) + 1:04d}"
    probe_table = f"_probe_{next_rev}"
    probe_rev = migrations_copy / "versions" / f"{next_rev}_probe_owner_switch.py"
    probe_rev.write_text(
        f'''"""Throwaway probe revision testing SET LOCAL ROLE malenter_owner and RESET ROLE."""
from __future__ import annotations

from alembic import op

revision = "{next_rev}"
down_revision = "{head_rev}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL ROLE malenter_owner")
    op.execute("CREATE TABLE published.{probe_table} (id serial PRIMARY KEY)")
    op.execute("CREATE TABLE bevoelkerung.{probe_table} (id serial PRIMARY KEY)")
    op.execute("CREATE TABLE finanzstatistik.{probe_table} (id serial PRIMARY KEY)")
    op.execute("CREATE TABLE intake.{probe_table} (id serial PRIMARY KEY)")
    op.execute("RESET ROLE")


def downgrade() -> None:
    op.execute("SET LOCAL ROLE malenter_owner")
    op.execute("DROP TABLE IF EXISTS intake.{probe_table}")
    op.execute("DROP TABLE IF EXISTS finanzstatistik.{probe_table}")
    op.execute("DROP TABLE IF EXISTS bevoelkerung.{probe_table}")
    op.execute("DROP TABLE IF EXISTS published.{probe_table}")
    op.execute("RESET ROLE")
''',
        encoding="utf-8",
    )
    return head_rev, next_rev, probe_table


@pytest.mark.system
@pytest.mark.timeout(30)
def test_later_revision_under_second_superuser_applies_owner_default_privileges(
    database_url: str,
    tmp_path: Path,
) -> None:
    """A post-0003 revision run through Alembic by another superuser updates ``alembic_version`` and inherits grants."""
    db.upgrade(database_url, "head")

    migrations_copy = tmp_path / "migrations"
    shutil.copytree(db.migrations_dir(), migrations_copy)
    head_rev, next_rev, probe_table = _write_owner_switch_probe_migration(migrations_copy)

    second_su = f"malenter_probe_su_{secrets.token_hex(4)}"
    second_pw = secrets.token_hex(16)
    second_url = (
        make_url(db.psycopg_url(database_url))
        .set(username=second_su, password=second_pw)
        .render_as_string(hide_password=False)
    )

    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN SUPERUSER PASSWORD {}").format(
                sql.Identifier(second_su),
                sql.Literal(second_pw),
            )
        )

    try:
        cfg = db.alembic_config(second_url)
        cfg.set_main_option("script_location", str(migrations_copy))
        command.upgrade(cfg, "head")

        with psycopg.connect(database_url) as conn:
            ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            assert ver == (next_rev,)

            owners = {
                f"{r[0]}.{r[1]}": r[2]
                for r in conn.execute(
                    """
                    SELECT n.nspname::text, c.relname::text, pg_get_userbyid(c.relowner)::text
                    FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE c.relname = %s AND c.relkind = 'r'
                    """,
                    (probe_table,),
                ).fetchall()
            }
            assert owners == {
                f"published.{probe_table}": OWNER_ROLE,
                f"bevoelkerung.{probe_table}": OWNER_ROLE,
                f"finanzstatistik.{probe_table}": OWNER_ROLE,
                f"intake.{probe_table}": OWNER_ROLE,
            }

            assert conn.execute(
                "SELECT has_table_privilege('malenter_api', %s, 'SELECT')",
                (f"published.{probe_table}",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_api', %s, 'INSERT')",
                (f"published.{probe_table}",),
            ).fetchone() == (False,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_api', %s, 'SELECT')",
                (f"bevoelkerung.{probe_table}",),
            ).fetchone() == (False,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_api', %s, 'SELECT')",
                (f"finanzstatistik.{probe_table}",),
            ).fetchone() == (False,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_api', %s, 'SELECT')",
                (f"intake.{probe_table}",),
            ).fetchone() == (False,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_release', %s, 'INSERT')",
                (f"published.{probe_table}",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_sequence_privilege('malenter_release', %s, 'USAGE')",
                (f"published.{probe_table}_id_seq",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_release', %s, 'SELECT')",
                (f"bevoelkerung.{probe_table}",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_release', %s, 'INSERT')",
                (f"bevoelkerung.{probe_table}",),
            ).fetchone() == (False,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_loader', %s, 'INSERT')",
                (f"bevoelkerung.{probe_table}",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_sequence_privilege('malenter_loader', %s, 'USAGE')",
                (f"bevoelkerung.{probe_table}_id_seq",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_release', %s, 'SELECT')",
                (f"finanzstatistik.{probe_table}",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_release', %s, 'INSERT')",
                (f"finanzstatistik.{probe_table}",),
            ).fetchone() == (False,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_loader', %s, 'INSERT')",
                (f"finanzstatistik.{probe_table}",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_sequence_privilege('malenter_loader', %s, 'USAGE')",
                (f"finanzstatistik.{probe_table}_id_seq",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_loader', %s, 'INSERT')",
                (f"intake.{probe_table}",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_sequence_privilege('malenter_loader', %s, 'USAGE')",
                (f"intake.{probe_table}_id_seq",),
            ).fetchone() == (True,)
            assert conn.execute(
                "SELECT has_table_privilege('malenter_loader', %s, 'SELECT')",
                (f"published.{probe_table}",),
            ).fetchone() == (False,)

            # Creating a table as the migrating superuser without switching to malenter_owner
            # must not inherit default privileges (unscoped 0001 default privileges were revoked).
            with pytest.raises(_RollbackSavepoint), conn.transaction():
                conn.execute("CREATE TABLE published._probe_no_owner_switch (id integer)")
                assert conn.execute(
                    "SELECT has_table_privilege('malenter_api', 'published._probe_no_owner_switch', 'SELECT')"
                ).fetchone() == (False,)
                raise _RollbackSavepoint

        command.downgrade(cfg, head_rev)
    finally:
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(second_su)))


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0011_downgrade_refuses_when_supplement_exists(
    database_url: str,
) -> None:
    """Review 3 L3: downgrading 0011 refuses with a clear message whenever any supplementary load or release exists."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        area_row = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('municipality', 'ars', '999990000001', '999990000001', 'Musterstadt') "
            "RETURNING id"
        ).fetchone()
        assert area_row is not None
        area_id = int(area_row[0])
        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) "
            "VALUES ('src', 'Source', 'Town', 'https://example.invalid/')"
        )
        plan_doc = conn.execute(
            "INSERT INTO core.document (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at) "
            "VALUES ('src', 'budget_plan', 'Plan 2026', 'https://example.invalid/p.pdf', 'p.pdf', %s, 100, now()) RETURNING id",
            ("1" * 64,),
        ).fetchone()
        supp_doc = conn.execute(
            "INSERT INTO core.document (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at) "
            "VALUES ('src', 'supplementary_budget', '1. Nachtrag 2026', 'https://example.invalid/s.pdf', 's.pdf', %s, 100, now()) RETURNING id",
            ("2" * 64,),
        ).fetchone()
        assert plan_doc is not None and supp_doc is not None
        plan_load = conn.execute(
            "INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version) "
            "VALUES (%s, %s, 2026, 'budget_pdf', '0.2.0') RETURNING id",
            (int(plan_doc[0]), area_id),
        ).fetchone()
        assert plan_load is not None
        conn.execute(
            "INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version, supplement, amends_load_id) "
            "VALUES (%s, %s, 2026, 'budget_pdf', '0.2.0', 1, %s)",
            (int(supp_doc[0]), area_id, int(plan_load[0])),
        )
        conn.commit()

    with pytest.raises(Exception, match="Cannot downgrade migration 0011"):
        db.downgrade(database_url, "0010")

    # Verify the database stays at 0011 with the supplement load untouched.
    with psycopg.connect(database_url) as conn:
        cnt = conn.execute(
            "SELECT count(*) FROM haushalt.load WHERE supplement IS NOT NULL"
        ).fetchone()
        assert cnt == (1,)


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0024_supplement_check_tax_overview_verdicts_jsonb(
    database_url: str,
) -> None:
    """Review 2 M2: published.haushalt_supplement_check stores and returns tax_overview_verdicts JSONB."""
    import json

    db.upgrade(database_url, "head")
    verdict = {
        "unit_slug": "produktbudget-61100",
        "statement": "result",
        "part": 1,
        "row": 1,
        "item": "4013000",
        "fiscal_year": 2026,
        "within_precision": True,
    }
    with psycopg.connect(database_url) as conn:
        conn.execute(
            """
            INSERT INTO core.dataset (id, title, description, licence, cadence)
            VALUES ('haushalt', 'Haushalt', 'Test', 'CC-BY-4.0', 'yearly')
            ON CONFLICT (id) DO NOTHING
            """
        )
        rel_row = conn.execute(
            """
            INSERT INTO core.release (dataset_id, label, released_at, released_by)
            VALUES ('haushalt', '2026-12-24.1', now(), 'test')
            RETURNING id
            """
        ).fetchone()
        assert rel_row is not None
        rel_id = int(rel_row[0])
        conn.execute(
            """
            INSERT INTO published.haushalt_supplement_check (
                release_id, ars, plan_year, supplement_count, status,
                result_overall_status, financial_overall_status, commitment_status,
                changed_units_count, derived_units_count, changed_tables_count,
                dropped_items_count, tax_overview_changed_count,
                tax_overview_unchanged_count, tax_overview_verdicts
            ) VALUES (
                %s, '999990000001', 2026, 1, 'verified',
                'verified', 'verified', 'unchanged',
                1, 0, 1, 1, 0, 1, %s::jsonb
            )
            """,
            (rel_id, json.dumps([verdict])),
        )
        conn.execute(
            """
            INSERT INTO published.haushalt_supplement_check (
                release_id, ars, plan_year, supplement_count, status,
                result_overall_status, financial_overall_status, commitment_status,
                changed_units_count, derived_units_count, changed_tables_count,
                dropped_items_count, tax_overview_changed_count, tax_overview_unchanged_count
            ) VALUES (
                %s, '999990000001', 2025, 0, 'none',
                'none', 'none', 'none',
                0, 0, 0, 0, 0, 0
            )
            """,
            (rel_id,),
        )
        conn.commit()
        rows = conn.execute(
            """
            SELECT plan_year, tax_overview_verdicts
            FROM published.haushalt_supplement_check
            WHERE release_id = %s
            ORDER BY plan_year ASC
            """,
            (rel_id,),
        ).fetchall()
        assert rows == [(2025, []), (2026, [verdict])]
        with pytest.raises(psycopg.errors.NotNullViolation):
            conn.execute(
                """
                INSERT INTO published.haushalt_supplement_check (
                    release_id, ars, plan_year, supplement_count, status,
                    result_overall_status, financial_overall_status, commitment_status,
                    changed_units_count, derived_units_count, changed_tables_count,
                    dropped_items_count, tax_overview_changed_count,
                    tax_overview_unchanged_count, tax_overview_verdicts
                ) VALUES (
                    %s, '999990000001', 2024, 1, 'verified',
                    'verified', 'verified', 'unchanged',
                    1, 0, 1, 0, 0, 0, NULL
                )
                """,
                (rel_id,),
            )
        conn.rollback()


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0025_caveat_check_and_group_columns(database_url: str) -> None:
    """Revision 0025 stores caveat checks with JSONB confirmed_complete_columns and group columns."""
    import json

    db.upgrade(database_url, "head")
    confirmed = [{"fiscal_year": 2024, "role": "previous_plan"}]
    with psycopg.connect(database_url) as conn:
        conn.execute(
            """
            INSERT INTO core.dataset (id, title, description, licence, cadence)
            VALUES ('haushalt', 'Haushalt', 'Test', 'CC-BY-4.0', 'yearly')
            ON CONFLICT (id) DO NOTHING
            """
        )
        rel_row = conn.execute(
            """
            INSERT INTO core.release (dataset_id, label, released_at, released_by)
            VALUES ('haushalt', '2026-12-24.2', now(), 'test')
            RETURNING id
            """
        ).fetchone()
        assert rel_row is not None
        rel_id = int(rel_row[0])
        conn.execute(
            """
            INSERT INTO published.haushalt_caveat_check (
                release_id, ars, sha256, doc_kind, plan_year, status,
                total_corrections_count, group_count,
                root_result_affected_count, root_result_short_changed_count,
                root_financial_affected_count, root_financial_short_changed_count,
                unused_row_corrections_count,
                held_back_result_count, held_back_financial_count,
                confirmed_complete_columns
            ) VALUES (
                %s, '999990000001', %s, 'budget_plan', 2025, 'checked',
                0, 0, 0, 0, 0, 0, 0, 2, 2, %s::jsonb
            )
            """,
            (rel_id, "c" * 64, json.dumps(confirmed)),
        )
        conn.commit()
        row = conn.execute(
            """
            SELECT plan_year, confirmed_complete_columns
            FROM published.haushalt_caveat_check
            WHERE release_id = %s
            """,
            (rel_id,),
        ).fetchone()
        assert row == (2025, confirmed)


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0032_two_year_current_load_and_item_kind_backfill(database_url: str) -> None:
    """Revision 0032 backfills internal and published tables and supports two-year documents."""
    db.upgrade(database_url, "0031")
    with psycopg.connect(database_url) as conn:
        area_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from)
            VALUES ('municipality', 'ars', '999990000001', '999990000001', 'Teststadt', '2020-01-01')
            RETURNING id
            """
        ).fetchone()
        assert area_row is not None
        area_id = int(area_row[0])
        conn.execute(
            """
            INSERT INTO core.dataset (id, title, description, licence, cadence)
            VALUES ('haushalt', 'Haushalt', 'Budget', 'CC-BY-4.0', 'yearly')
            """
        )
        conn.execute(
            """
            INSERT INTO core.source (id, title, publisher, address)
            VALUES ('s1', 'Budget', 'Teststadt', 'https://example.invalid/budget')
            """
        )
        doc_row = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, pages, fetched_at)
            VALUES
                ('s1', 'budget_plan', 'Haushaltsplan 2026', 'https://example.invalid/p26.pdf',
                 'p26.pdf', %s, 100, 10, now())
            RETURNING id
            """,
            ("d" * 64,),
        ).fetchone()
        assert doc_row is not None
        doc_id = int(doc_row[0])
        l1 = conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2026, 'budget_pdf', '0.2.0')
            RETURNING id
            """,
            (doc_id, area_id),
        ).fetchone()
        assert l1 is not None
        u1 = conn.execute(
            """
            INSERT INTO haushalt.unit (load_id, slug, level, key, code, name)
            VALUES (%s, 'produkt-11120', 'Produkt', '11120', '1.1.1.20', 'Hauptamt')
            RETURNING id
            """,
            (l1[0],),
        ).fetchone()
        assert u1 is not None
        pt1 = conn.execute(
            """
            INSERT INTO haushalt.plan_table
                (load_id, unit_id, statement, part, detailed, pages, check_status)
            VALUES (%s, %s, 'result', 1, true, ARRAY[1], 'exact')
            RETURNING id
            """,
            (l1[0], u1[0]),
        ).fetchone()
        assert pt1 is not None
        conn.cursor().executemany(
            """
            INSERT INTO haushalt.line
                (table_id, position, row_no, item_no, breakdown, is_total, account_groups, label, page)
            VALUES (%s, %s, %s, %s, %s, %s, ARRAY[]::text[], %s, 1)
            """,
            [
                (pt1[0], 1, 1, None, None, False, "Steuern"),
                (pt1[0], 2, 1, "4012000", True, False, "Grundsteuer B"),
                (pt1[0], 3, 1, "11120", True, False, "Hauptamt"),
                (pt1[0], 4, 35, "35a", False, False, "Einzahlungen"),
            ],
        )
        # Seed a full release at 0031 (LOW-2): document, amounts, dropped item,
        # held-back table, correction, cash_check, and caveat_check.
        rel_row = conn.execute(
            """
            INSERT INTO core.release (dataset_id, label, released_at, released_by, note)
            VALUES ('haushalt', '2026-12-25.1', now(), 'test', 'pre-0032 release')
            RETURNING id
            """
        ).fetchone()
        assert rel_row is not None
        rel_id = int(rel_row[0])
        conn.execute(
            """
            INSERT INTO published.release
                (release_id, dataset_id, label, released_at, licence, ars, area_name)
            VALUES
                (%s, 'haushalt', '2026-12-25.1', now(), 'CC-BY-4.0', '999990000001', 'Teststadt')
            """,
            (rel_id,),
        )
        conn.execute(
            """
            INSERT INTO published.haushalt_document
                (release_id, plan_year, kind, title, official_url, sha256, pages,
                 fetched_at, tables, held_back)
            VALUES (%s, 2026, 'budget_plan', 'Haushaltsplan 2026', 'https://example.invalid/p26.pdf',
                    %s, 10, now(), 1, 1)
            """,
            (rel_id, "d" * 64),
        )
        conn.cursor().executemany(
            """
            INSERT INTO published.haushalt_amount
                (release_id, ars, plan_year, statement, unit_slug, part, position, row_no,
                 item_no, breakdown, is_total, account_groups, label, column_no, kind,
                 fiscal_year, amount_eur, check_status, document_sha256, page)
            VALUES (%s, '999990000001', 2026, 'result', 'produkt-11120', 1, %s, %s,
                    %s, %s, false, ARRAY[]::text[], %s, 1, 'plan', 2026, 100, 'exact', %s, 1)
            """,
            [
                (rel_id, 1, 1, None, None, "Steuern", "d" * 64),
                (rel_id, 2, 1, "4012000", True, "Grundsteuer B", "d" * 64),
                (rel_id, 3, 1, "11120", True, "Hauptamt", "d" * 64),
                (rel_id, 4, 35, "35a", False, "Einzahlungen", "d" * 64),
            ],
        )
        conn.execute(
            """
            INSERT INTO published.haushalt_dropped_item
                (release_id, ars, plan_year, statement, unit_slug, part, position, row_no,
                 item_no, breakdown, is_total, account_groups, label, column_no, kind,
                 fiscal_year, amount_eur, check_status, document_sha256, page,
                 supplement, supplement_document_sha256, supplement_page)
            VALUES (%s, '999990000001', 2026, 'result', 'produkt-11120', 1, 2, 1,
                    '4012000', true, false, ARRAY[]::text[], 'Grundsteuer B', 1, 'plan',
                    2026, 100, 'exact', %s, 1, 1, %s, 2)
            """,
            (rel_id, "d" * 64, "c" * 64),
        )
        conn.execute(
            """
            INSERT INTO published.haushalt_held_back
                (release_id, sha256, unit_slug, level, key, unit_name, statement, part, reason)
            VALUES (%s, %s, 'produkt-11120', 'Produkt', '11120', 'Hauptamt', 'financial', 1, 'Test')
            """,
            (rel_id, "d" * 64),
        )
        conn.execute(
            """
            INSERT INTO published.haushalt_correction
                (release_id, sha256, position, kind, unit_slug, unit_level, unit_name,
                 statement, part, page, note)
            VALUES (%s, %s, 1, 'amend', 'produkt-11120', 'Produkt', 'Hauptamt',
                    'result', 1, 1, 'Korrektur')
            """,
            (rel_id, "d" * 64),
        )
        conn.commit()

    db.upgrade(database_url, "0032")
    with psycopg.connect(database_url) as conn:
        # 1. Verify internal haushalt.line backfill.
        lines = conn.execute(
            """
            SELECT position, item_no, item_kind, account, product
            FROM haushalt.line
            WHERE table_id = %s
            ORDER BY position
            """,
            (pt1[0],),
        ).fetchall()
        assert lines == [
            (1, None, None, None, None),
            (2, "4012000", "account", "4012000", None),
            (3, "11120", "product", None, "11120"),
            (4, "35a", "subrow", None, None),
        ]
        # 2. Verify published.haushalt_amount backfill (LOW-2).
        pub_amounts = conn.execute(
            """
            SELECT position, item_no, item_kind, account, product
            FROM published.haushalt_amount
            WHERE release_id = %s
            ORDER BY position
            """,
            (rel_id,),
        ).fetchall()
        assert pub_amounts == [
            (1, None, None, None, None),
            (2, "4012000", "account", "4012000", None),
            (3, "11120", "product", None, "11120"),
            (4, "35a", "subrow", None, None),
        ]
        # 3. Verify published.haushalt_dropped_item backfill (LOW-2).
        pub_dropped = conn.execute(
            """
            SELECT item_no, item_kind, account, product
            FROM published.haushalt_dropped_item
            WHERE release_id = %s
            """,
            (rel_id,),
        ).fetchall()
        assert pub_dropped == [("4012000", "account", "4012000", None)]
        # 4. Verify plan_year backfill on held_back and correction (LOW-2).
        assert conn.execute(
            "SELECT plan_year, sha256 FROM published.haushalt_held_back WHERE release_id = %s",
            (rel_id,),
        ).fetchall() == [(2026, "d" * 64)]
        assert conn.execute(
            "SELECT plan_year, sha256 FROM published.haushalt_correction WHERE release_id = %s",
            (rel_id,),
        ).fetchall() == [(2026, "d" * 64)]

        # 5. After 0032, a two-year document keeps both plan years in haushalt.current_load.
        doc2 = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, pages, fetched_at)
            VALUES
                ('s1', 'budget_plan', 'Doppelhaushalt 2026/2027', 'https://example.invalid/d.pdf',
                 'd.pdf', %s, 100, 10, now())
            RETURNING id
            """,
            ("f" * 64,),
        ).fetchone()
        assert doc2 is not None
        l26 = conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2026, 'budget_pdf', '0.2.0')
            RETURNING id
            """,
            (doc2[0], area_id),
        ).fetchone()
        l27 = conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2027, 'budget_pdf', '0.2.0')
            RETURNING id
            """,
            (doc2[0], area_id),
        ).fetchone()
        assert l26 is not None and l27 is not None
        cur_loads = conn.execute(
            "SELECT plan_year, id FROM haushalt.current_load WHERE document_id = %s ORDER BY plan_year",
            (doc2[0],),
        ).fetchall()
        assert cur_loads == [(2026, l26[0]), (2027, l27[0])]
        # Remove the post-0032 second-year load before testing the 0031 downgrade + re-upgrade
        # roundtrip, since 0032's MED-1 guard intentionally refuses pre-0032 multi-year documents.
        conn.execute("DELETE FROM haushalt.load WHERE id = %s", (l27[0],))
        conn.commit()

    db.downgrade(database_url, "0031")
    db.upgrade(database_url, "0032")


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0032_aborts_on_preexisting_multi_year_document_loads(database_url: str) -> None:
    """MED-1: upgrading 0031->0032 refuses to silently revive a pre-0032 wrong-year load."""
    db.upgrade(database_url, "0031")
    with psycopg.connect(database_url) as conn:
        area_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from)
            VALUES ('municipality', 'ars', '999990000003', '999990000003', 'Teststadt', '2020-01-01')
            RETURNING id
            """
        ).fetchone()
        assert area_row is not None
        conn.execute(
            """
            INSERT INTO core.source (id, title, publisher, address)
            VALUES ('s3', 'Budget', 'Teststadt', 'https://example.invalid/budget3')
            """
        )
        doc_row = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, pages, fetched_at)
            VALUES
                ('s3', 'budget_plan', 'Haushaltsplan 2026', 'https://example.invalid/p26.pdf',
                 'Haushaltsplan_2026.pdf', %s, 100, 10, now())
            RETURNING id
            """,
            ("a" * 64,),
        ).fetchone()
        assert doc_row is not None
        wrong = conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2025, 'budget_pdf', '0.2.0')
            RETURNING id
            """,
            (doc_row[0], area_row[0]),
        ).fetchone()
        assert wrong is not None
        # A real load has units, a parent among them, tables, lines and amounts.
        parent = conn.execute(
            """
            INSERT INTO haushalt.unit (load_id, slug, level, key, code, name)
            VALUES (%s, 'produktbereich-11', 'Produktbereich', '11', '1.1', 'Verwaltung')
            RETURNING id
            """,
            (wrong[0],),
        ).fetchone()
        assert parent is not None
        unit = conn.execute(
            """
            INSERT INTO haushalt.unit (load_id, parent_id, slug, level, key, code, name)
            VALUES (%s, %s, 'produkt-11120', 'Produkt', '11120', '1.1.1.20', 'Hauptamt')
            RETURNING id
            """,
            (wrong[0], parent[0]),
        ).fetchone()
        assert unit is not None
        table = conn.execute(
            """
            INSERT INTO haushalt.plan_table
                (load_id, unit_id, statement, part, detailed, pages, check_status)
            VALUES (%s, %s, 'result', 1, true, ARRAY[1], 'exact')
            RETURNING id
            """,
            (wrong[0], unit[0]),
        ).fetchone()
        assert table is not None
        line = conn.execute(
            """
            INSERT INTO haushalt.line
                (table_id, position, row_no, item_no, breakdown, is_total, account_groups, label, page)
            VALUES (%s, 1, 1, '4011000', true, false, ARRAY[]::text[], 'Grundsteuer A', 1)
            RETURNING id
            """,
            (table[0],),
        ).fetchone()
        assert line is not None
        conn.execute(
            """
            INSERT INTO haushalt.amount (line_id, column_no, kind, fiscal_year, amount_eur)
            VALUES (%s, 1, 'plan', 2025, 100)
            """,
            (line[0],),
        )
        conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2026, 'budget_pdf', '0.2.0')
            """,
            (doc_row[0], area_row[0]),
        )
        conn.commit()

    with pytest.raises(Exception, match="Haushaltsplan_2026\\.pdf"):
        db.upgrade(database_url, "0032")

    # The cleanup docs/development/database.md prescribes, statement by statement.
    guide = (Path(__file__).resolve().parents[4] / "docs/development/database.md").read_text(
        encoding="utf-8"
    )
    block = guide.split("<!-- wrong-year-load:begin -->")[1].split("<!-- wrong-year-load:end -->")[
        0
    ]
    sql = block.split("```sql")[1].split("```")[0].replace(":load_id", str(wrong[0]))
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(sql)
        left = conn.execute("SELECT plan_year FROM haushalt.load").fetchall()
    assert left == [(2026,)]
    db.upgrade(database_url, "0032")


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0032_fails_with_sentence_on_undecidable_item_no(database_url: str) -> None:
    """Revision 0032 aborts with a clear sentence if an existing item_no cannot be classified."""
    db.upgrade(database_url, "0031")
    with psycopg.connect(database_url) as conn:
        area_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from)
            VALUES ('municipality', 'ars', '999990000002', '999990000002', 'Teststadt', '2020-01-01')
            RETURNING id
            """
        ).fetchone()
        assert area_row is not None
        conn.execute(
            """
            INSERT INTO core.source (id, title, publisher, address)
            VALUES ('s2', 'Budget', 'Teststadt', 'https://example.invalid/budget2')
            """
        )
        doc_row = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, pages, fetched_at)
            VALUES
                ('s2', 'budget_plan', 'Plan 2026', 'https://example.invalid/p.pdf',
                 'p.pdf', %s, 100, 10, now())
            RETURNING id
            """,
            ("e" * 64,),
        ).fetchone()
        assert doc_row is not None
        l1 = conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2026, 'budget_pdf', '0.2.0')
            RETURNING id
            """,
            (doc_row[0], area_row[0]),
        ).fetchone()
        assert l1 is not None
        u1 = conn.execute(
            """
            INSERT INTO haushalt.unit (load_id, slug, level, key, code, name)
            VALUES (%s, 'produkt-11120', 'Produkt', '11120', '1.1.1.20', 'Hauptamt')
            RETURNING id
            """,
            (l1[0],),
        ).fetchone()
        assert u1 is not None
        pt1 = conn.execute(
            """
            INSERT INTO haushalt.plan_table
                (load_id, unit_id, statement, part, detailed, pages, check_status)
            VALUES (%s, %s, 'result', 1, true, ARRAY[1], 'exact')
            RETURNING id
            """,
            (l1[0], u1[0]),
        ).fetchone()
        assert pt1 is not None
        conn.execute(
            """
            INSERT INTO haushalt.line
                (table_id, position, row_no, item_no, breakdown, is_total, account_groups, label, page)
            VALUES (%s, 1, 1, '123456', true, false, ARRAY[]::text[], 'Mystery', 1)
            """,
            (pt1[0],),
        )
        conn.commit()

    with pytest.raises(Exception, match="cannot decide item_kind"):
        db.upgrade(database_url, "0032")


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0033_wahlen_upgrade_downgrade_empty_and_filled(database_url: str) -> None:
    """Revision 0033 upgrades cleanly from 0032 and downgrades cleanly on empty and filled DBs."""
    # 1. Empty database: 0032 -> 0033 -> 0032 -> 0033
    db.upgrade(database_url, "0032")
    db.upgrade(database_url, "0033")
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'wahlen'").fetchone() == (
            1,
        )
    db.downgrade(database_url, "0032")
    with psycopg.connect(database_url) as conn:
        assert (
            conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'wahlen'").fetchone() is None
        )
    db.upgrade(database_url, "0033")

    # 2. Filled database: populate every wahlen.* table, then downgrade cleanly to 0032 and back.
    with psycopg.connect(database_url) as conn:
        muni_id = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('municipality', 'ars', '999990000010', '999990000010', 'Testgemeinde') "
            "RETURNING id"
        ).fetchone()
        assert muni_id is not None
        place_area_id = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('locality', 'local', %s, NULL, 'Norddorf') RETURNING id",
            (build_local_key("999990000010", "norddorf"),),
        ).fetchone()
        assert place_area_id is not None
        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) "
            "VALUES ('w-src', 'Elections', 'State', 'https://example.invalid/w')"
        )
        doc_id = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at)
            VALUES
                ('w-src', 'election_results', 'BTW 2025', 'https://example.invalid/btw.zip',
                 'btw.zip', %s, 100, now())
            RETURNING id
            """,
            ("a" * 64,),
        ).fetchone()
        assert doc_id is not None
        elec_id = conn.execute(
            """
            INSERT INTO wahlen.election (
                slug, kind, election_date, round, area_id, title, title_en, coverage
            ) VALUES (
                'bundestagswahl-2025', 'federal', '2025-02-23', 1, %s,
                'Bundestagswahl 2025', 'Federal Election 2025', 'districts'
            ) RETURNING id
            """,
            (muni_id[0],),
        ).fetchone()
        assert elec_id is not None
        conn.execute(
            """
            INSERT INTO wahlen.party (key, name, short_name, kind, evidence)
            VALUES ('partei-a', 'Partei A', 'PA', 'party', 'Single printed name.')
            """
        )
        load_id = conn.execute(
            """
            INSERT INTO wahlen.load (
                election_id, document_id, source_key, version, reader,
                role, result_status, channel, is_current
            ) VALUES (
                %s, %s, 'src-btw-2025', 1, 'federal_zip 0.1.0',
                'primary', 'final', 'official', true
            ) RETURNING id
            """,
            (elec_id[0], doc_id[0]),
        ).fetchone()
        assert load_id is not None
        note_id = conn.execute(
            """
            INSERT INTO wahlen.note (load_id, position, code, message, source_ref)
            VALUES (%s, 1, 'negative_vote_count', 'Printed -1', 'line 2')
            RETURNING id
            """,
            (load_id[0],),
        ).fetchone()
        assert note_id is not None
        contest_id = conn.execute(
            """
            INSERT INTO wahlen.contest (
                load_id, kind, position, votes_per_voter, leads, regular_seats, awarded_seats
            ) VALUES (%s, 'second_vote', 1, 1, true, 19, 19)
            RETURNING id
            """,
            (load_id[0],),
        ).fetchone()
        assert contest_id is not None
        option_id = conn.execute(
            """
            INSERT INTO wahlen.option (
                contest_id, position, kind, printed_name, printed_short, source_column, party_key
            ) VALUES (%s, 1, 'list', 'Partei A', 'PA', 'PA', 'partei-a')
            RETURNING id
            """,
            (contest_id[0],),
        ).fetchone()
        assert option_id is not None
        unit_id = conn.execute(
            """
            INSERT INTO wahlen.unit (
                load_id, area_id, position, is_printed_total, area_key,
                kind, postal_mode, number, printed_name, source_ref
            ) VALUES (
                %s, %s, 1, false, '999990000010',
                'ballot_box', 'separate', '001', 'Dorfgemeinschaftshaus', 'line 2'
            ) RETURNING id
            """,
            (load_id[0], muni_id[0]),
        ).fetchone()
        assert unit_id is not None
        conn.execute(
            """
            INSERT INTO wahlen.turnout (unit_id, contest_id, entitled, voters, invalid, valid)
            VALUES (%s, %s, 100, 80, 1, 79)
            """,
            (unit_id[0], contest_id[0]),
        )
        conn.execute(
            """
            INSERT INTO wahlen.vote (unit_id, option_id, votes, negative_note_id)
            VALUES (%s, %s, -1, %s)
            """,
            (unit_id[0], option_id[0], note_id[0]),
        )
        conn.execute(
            """
            INSERT INTO wahlen.seat (load_id, option_id, unit_id, seats, women, men)
            VALUES (%s, %s, %s, 5, 2, 3)
            """,
            (load_id[0], option_id[0], unit_id[0]),
        )
        place_id = conn.execute(
            """
            INSERT INTO wahlen.place (municipality_id, area_id, slug, name, position)
            VALUES (%s, %s, 'norddorf', 'Norddorf', 1)
            RETURNING id
            """,
            (muni_id[0], place_area_id[0]),
        ).fetchone()
        assert place_id is not None
        conn.execute(
            """
            INSERT INTO wahlen.place_unit (
                place_id, unit_id, comparable, break_reason_de, break_reason_en,
                evidence, evidence_en
            ) VALUES (
                %s, %s, false, 'Neuer Zuschnitt.', 'Redrawn boundary.',
                'Wahlbezirksverzeichnis', 'Polling district directory'
            )
            """,
            (place_id[0], unit_id[0]),
        )
        conn.execute(
            """
            INSERT INTO wahlen.check (
                load_id, name, passed, status, accepted, accepted_reason, note
            ) VALUES (
                %s, 'votes_equal_valid', false, 'failed', true,
                'Source prints -1 in one cell.', 'unit 001'
            )
            """,
            (load_id[0],),
        )
        conn.commit()

    db.downgrade(database_url, "0032")
    with psycopg.connect(database_url) as conn:
        assert (
            conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'wahlen'").fetchone() is None
        )
    db.upgrade(database_url, "0033")
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM wahlen.election").fetchone() == (0,)


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0033_wahlen_constraints_enforced(database_url: str) -> None:
    """Revision 0033 enforces single primary load, negative-vote note, break reasons and checks."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        muni_id = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('municipality', 'ars', '999990000011', '999990000011', 'Testort') RETURNING id"
        ).fetchone()
        p1_area = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('locality', 'local', %s, NULL, 'Ort A') RETURNING id",
            (build_local_key("999990000011", "ort-a"),),
        ).fetchone()
        p2_area = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('locality', 'local', %s, NULL, 'Ort B') RETURNING id",
            (build_local_key("999990000011", "ort-b"),),
        ).fetchone()
        assert muni_id is not None and p1_area is not None and p2_area is not None

        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) "
            "VALUES ('w-c', 'Elections', 'State', 'https://example.invalid/wc')"
        )
        doc_id = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at)
            VALUES ('w-c', 'election_results', 'E', 'https://example.invalid/e.csv',
                    'e.csv', %s, 50, now()) RETURNING id
            """,
            ("b" * 64,),
        ).fetchone()
        assert doc_id is not None
        elec_id = conn.execute(
            """
            INSERT INTO wahlen.election
                (slug, kind, election_date, round, area_id, title, title_en, coverage)
            VALUES ('e-2025', 'federal', '2025-02-23', 1, %s, 'Wahl', 'Election', 'districts')
            RETURNING id
            """,
            (muni_id[0],),
        ).fetchone()
        assert elec_id is not None
        load_id = conn.execute(
            """
            INSERT INTO wahlen.load
                (election_id, municipality_id, source_id, source_title, official_url, fetched_at,
                 document_id, source_key, version, reader,
                 role, result_status, channel, is_current)
            VALUES (%s, %s, 'w-c', 'E', 'https://example.invalid/wc', now(),
                    %s, 'src-1', 1, 'federal_zip 0.1.0', 'primary', 'final', 'official', true)
            RETURNING id
            """,
            (elec_id[0], muni_id[0], doc_id[0]),
        ).fetchone()
        assert load_id is not None

        # Only one current primary load per election.
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute(
                """
                INSERT INTO wahlen.load
                    (election_id, municipality_id, source_id, source_title, official_url, fetched_at,
                     document_id, source_key, version, reader,
                     role, result_status, channel, is_current)
                VALUES (%s, %s, 'w-c', 'E', 'https://example.invalid/wc', now(),
                        %s, 'src-2', 2, 'federal_zip 0.1.0',
                        'primary', 'final', 'official', true)
                """,
                (elec_id[0], muni_id[0], doc_id[0]),
            )

        # A current second_source alongside the current primary is allowed.
        second_load_id = conn.execute(
            """
            INSERT INTO wahlen.load
                (election_id, municipality_id, source_id, source_title, official_url, fetched_at,
                 document_id, source_key, version, reader,
                 role, result_status, channel, is_current)
            VALUES (%s, %s, 'w-c', 'E', 'https://example.invalid/wc', now(),
                    %s, 'src-2', 2, 'wahlen_sh 0.1.0',
                    'second_source', 'final', 'official', true)
            RETURNING id
            """,
            (elec_id[0], muni_id[0], doc_id[0]),
        ).fetchone()
        assert second_load_id is not None

        contest_id = conn.execute(
            "INSERT INTO wahlen.contest (load_id, municipality_id, kind, position, leads) "
            "VALUES (%s, %s, 'second_vote', 1, true) RETURNING id",
            (load_id[0], muni_id[0]),
        ).fetchone()
        assert contest_id is not None
        option_id = conn.execute(
            "INSERT INTO wahlen.option "
            "(contest_id, load_id, municipality_id, position, kind, printed_name, source_column) "
            "VALUES (%s, %s, %s, 1, 'list', 'A', 'A') RETURNING id",
            (contest_id[0], load_id[0], muni_id[0]),
        ).fetchone()
        unit_id = conn.execute(
            """
            INSERT INTO wahlen.unit
                (load_id, municipality_id, area_id, position, is_printed_total, area_key,
                 kind, postal_mode, number, source_ref)
            VALUES (%s, %s, %s, 1, false, '999990000011', 'ballot_box', 'separate', '001', 'line 1')
            RETURNING id
            """,
            (load_id[0], muni_id[0], muni_id[0]),
        ).fetchone()
        assert option_id is not None and unit_id is not None

        # Negative vote without note is rejected.
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes) "
                "VALUES (%s, %s, %s, -3)",
                (load_id[0], unit_id[0], option_id[0]),
            )

        # Negative vote with non-negative_vote_count note is rejected by trigger.
        other_note = conn.execute(
            "INSERT INTO wahlen.note (load_id, position, code, message) "
            "VALUES (%s, 1, 'source_remark', 'Other') RETURNING id",
            (load_id[0],),
        ).fetchone()
        assert other_note is not None
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes, negative_note_id) "
                "VALUES (%s, %s, %s, -3, %s)",
                (load_id[0], unit_id[0], option_id[0], other_note[0]),
            )

        # Negative vote with negative_vote_count note from another load is rejected by trigger.
        foreign_note = conn.execute(
            "INSERT INTO wahlen.note (load_id, position, code, message) "
            "VALUES (%s, 1, 'negative_vote_count', 'Foreign') RETURNING id",
            (second_load_id[0],),
        ).fetchone()
        assert foreign_note is not None
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes, negative_note_id) "
                "VALUES (%s, %s, %s, -3, %s)",
                (load_id[0], unit_id[0], option_id[0], foreign_note[0]),
            )

        # Negative vote with negative_vote_count note from the same load succeeds.
        neg_note = conn.execute(
            "INSERT INTO wahlen.note (load_id, position, code, message) "
            "VALUES (%s, 2, 'negative_vote_count', 'Source prints -3') RETURNING id",
            (load_id[0],),
        ).fetchone()
        assert neg_note is not None
        conn.execute(
            "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes, negative_note_id) "
            "VALUES (%s, %s, %s, -3, %s)",
            (load_id[0], unit_id[0], option_id[0], neg_note[0]),
        )

        # A place break requires both German and English reasons; a unit belongs to at most one place.
        place_a = conn.execute(
            "INSERT INTO wahlen.place (municipality_id, area_id, slug, name, position) "
            "VALUES (%s, %s, 'ort-a', 'Ort A', 1) RETURNING id",
            (muni_id[0], p1_area[0]),
        ).fetchone()
        place_b = conn.execute(
            "INSERT INTO wahlen.place (municipality_id, area_id, slug, name, position) "
            "VALUES (%s, %s, 'ort-b', 'Ort B', 2) RETURNING id",
            (muni_id[0], p2_area[0]),
        ).fetchone()
        assert place_a is not None and place_b is not None

        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.place_unit "
                "(municipality_id, place_id, unit_id, comparable, break_reason_de, evidence, evidence_en) "
                "VALUES (%s, %s, %s, false, 'Nur deutsch', 'Nachweis', 'Evidence')",
                (muni_id[0], place_a[0], unit_id[0]),
            )

        conn.execute(
            "INSERT INTO wahlen.place_unit "
            "(municipality_id, place_id, unit_id, comparable, evidence, evidence_en) "
            "VALUES (%s, %s, %s, true, 'Nachweis', 'Evidence')",
            (muni_id[0], place_a[0], unit_id[0]),
        )
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.place_unit "
                "(municipality_id, place_id, unit_id, comparable, evidence, evidence_en) "
                "VALUES (%s, %s, %s, true, 'Nachweis', 'Evidence')",
                (muni_id[0], place_b[0], unit_id[0]),
            )

        # Accepted check requires status = 'failed' and a non-empty accepted_reason.
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.check (load_id, name, passed, status, accepted) "
                "VALUES (%s, 'second_source', false, 'failed', true)",
                (load_id[0],),
            )
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.check "
                "(load_id, name, passed, status, accepted, accepted_reason) "
                "VALUES (%s, 'second_source', true, 'passed', true, 'Not failed')",
                (load_id[0],),
            )


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0034_wahlen_unit_holds_a_part_of_the_municipality(database_url: str) -> None:
    """Revision 0034 takes ``municipality_part``; its downgrade refuses while one is stored."""
    db.upgrade(database_url, "0034")
    unit = (
        "INSERT INTO wahlen.unit (load_id, area_id, position, is_printed_total, area_key, "
        "kind, postal_mode, number, printed_name, source_ref) "
        "SELECT l.id, e.area_id, %s, false, '999990000012', %s, %s, '', 'Testort WK 1 bis 4', %s "
        "FROM wahlen.load l JOIN wahlen.election e ON e.id = l.election_id"
    )
    with psycopg.connect(database_url) as conn:
        conn.execute(
            """
            WITH a AS (
                INSERT INTO core.area (level, key_scheme, key, ars, name)
                VALUES ('municipality', 'ars', '999990000012', '999990000012', 'Testort')
                RETURNING id
            ), s AS (
                INSERT INTO core.source (id, title, publisher, address)
                VALUES ('w-p', 'Elections', 'State', 'https://example.invalid/wp') RETURNING id
            ), d AS (
                INSERT INTO core.document
                    (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at)
                SELECT s.id, 'election_results', 'E', 'https://example.invalid/p.html',
                       'p.html', repeat('c', 64), 50, now() FROM s RETURNING id
            ), e AS (
                INSERT INTO wahlen.election
                    (area_id, slug, kind, election_date, round, title, title_en, coverage)
                SELECT a.id, 'kw-2013', 'district_council', '2013-05-26', 1, 'K', 'C',
                       'municipality' FROM a RETURNING id
            )
            INSERT INTO wahlen.load
                (election_id, document_id, source_key, version, is_current, role, reader,
                 result_status, licence, channel)
            SELECT e.id, d.id, 'p', 1, true, 'primary', 'r', 'final', 'other-closed', 'official'
            FROM e, d
            """
        )
        for pos, mode in enumerate((None, "included", "separate", "excluded"), start=1):
            conn.execute(unit, (pos, "municipality_part", mode, f"row {pos}"))
        conn.commit()
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(unit, (9, "postal", "included", "row 9"))
        conn.rollback()

    with pytest.raises(Exception, match="ck_wahlen_unit_kind"):
        db.downgrade(database_url, "0033")
    with psycopg.connect(database_url) as conn:
        conn.execute("DELETE FROM wahlen.unit")
        conn.commit()
    db.downgrade(database_url, "0033")
    db.upgrade(database_url, "0034")


@pytest.mark.system
@pytest.mark.timeout(30)
def test_migration_0039_statutory_schedules_upgrade_downgrade_empty_and_filled(
    database_url: str,
) -> None:
    """Revision 0039 upgrades cleanly from 0038 on empty and filled DBs and downgrades cleanly."""
    # 1. Empty database: 0038 -> 0039 -> 0038 -> 0039
    db.upgrade(database_url, "0038")
    db.upgrade(database_url, "0039")
    with psycopg.connect(database_url) as conn:
        for tbl in (
            ("haushalt", "schedule_table"),
            ("haushalt", "schedule_row"),
            ("haushalt", "schedule_amount"),
            ("haushalt", "schedule_sum_check"),
            ("published", "haushalt_schedule"),
            ("published", "haushalt_schedule_row"),
            ("published", "haushalt_schedule_amount"),
            ("published", "haushalt_schedule_check"),
        ):
            assert conn.execute(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = %s AND table_name = %s",
                tbl,
            ).fetchone() == (1,), tbl
    db.downgrade(database_url, "0038")

    # 2. Filled pre-0039 database: create a pre-0039 load, upgrade 0038 -> 0039, verify pre-0039
    # load stays intact with schedules_unreadable IS NULL, then populate all 8 new tables and downgrade.
    with psycopg.connect(database_url) as conn:
        area_id = conn.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('municipality', 'ars', '999990000039', '999990000039', 'Testort 0039') "
            "RETURNING id"
        ).fetchone()
        assert area_id is not None
        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) "
            "VALUES ('test-0039', 'Test 0039', 'Publisher', 'https://example.invalid/0039')"
        )
        doc_id = conn.execute(
            "INSERT INTO core.document "
            "(source_id, kind, title, official_url, filename, sha256, bytes, fetched_at) "
            "VALUES ('test-0039', 'budget_plan', 'Plan 2026', 'https://example.invalid/2026.pdf', "
            "'plan2026.pdf', %s, 100, now()) RETURNING id",
            ("a" * 64,),
        ).fetchone()
        assert doc_id is not None
        load_id = conn.execute(
            "INSERT INTO haushalt.load "
            "(document_id, area_id, plan_year, loaded_at, parser, parser_version) "
            "VALUES (%s, %s, 2026, now(), 'budget_pdf', '0.1.0') RETURNING id",
            (doc_id[0], area_id[0]),
        ).fetchone()
        assert load_id is not None
        conn.commit()

    db.upgrade(database_url, "0039")
    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT id, schedules_unreadable FROM haushalt.current_load WHERE id = %s",
            (load_id[0],),
        ).fetchone()
        assert row == (load_id[0], None)

        st_id = conn.execute(
            "INSERT INTO haushalt.schedule_table "
            "(load_id, schedule, legal_reference, title, pages, check_status) "
            "VALUES (%s, 'loans_nr2', '§ 6 Abs. 1 Nr. 2 GemHVO SH', 'Nr. 2', ARRAY[31], 'unchecked') "
            "RETURNING id",
            (load_id[0],),
        ).fetchone()
        assert st_id is not None
        sr_id = conn.execute(
            "INSERT INTO haushalt.schedule_row "
            "(schedule_table_id, position, row_key, printed_label, is_total, page) "
            "VALUES (%s, 1, 'loans_closing', NULL, false, 31) RETURNING id",
            (st_id[0],),
        ).fetchone()
        assert sr_id is not None
        conn.execute(
            "INSERT INTO haushalt.schedule_amount "
            "(schedule_row_id, column_meaning, basis, basis_inferred, fiscal_year, amount, unit, page) "
            "VALUES (%s, 'closing_stock', 'unstated', false, 2026, 1000, 'EUR', 31)",
            (sr_id[0],),
        )
        conn.execute(
            "INSERT INTO haushalt.schedule_sum_check "
            "(schedule_table_id, check_kind, subject, printed_value, computed_value, tolerance, status, page) "
            "VALUES (%s, 'rollforward', 'rollforward:2026', 1000, 1000, 1000, 'exact', 31)",
            (st_id[0],),
        )
        conn.commit()

    db.downgrade(database_url, "0038")
    db.upgrade(database_url, "0039")
