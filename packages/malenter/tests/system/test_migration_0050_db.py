"""PostgreSQL system tests for migration 0050 upgrade, CHECK constraint and downgrade.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against a
fresh throwaway PostgreSQL + PostGIS database under ``just test-db``.
"""

from __future__ import annotations

import psycopg
import pytest

from malenter import db

pytestmark = pytest.mark.system


@pytest.mark.timeout(60)
def test_migration_0050_preserves_null_enforces_kind_updates_comments_and_downgrades(
    database_url: str,
) -> None:
    """0049 -> 0050 keeps existing note rows with NULL kind, enforces closed list, updates comments and downgrades."""
    db.upgrade(database_url, "0049")
    with psycopg.connect(database_url) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("SET LOCAL ROLE malenter_owner")
        cur.execute(
            "INSERT INTO core.dataset (id, title, description, licence, cadence) "
            "VALUES ('wahlen', 'Wahlen', 'Elections dataset', 'CC-BY-4.0', 'yearly') "
            "ON CONFLICT (id) DO NOTHING"
        )
        rel_row = cur.execute(
            "INSERT INTO core.release (dataset_id, label, released_at, released_by) "
            "VALUES ('wahlen', '2026-12-30.1', now(), 'test-0050') RETURNING id"
        ).fetchone()
        assert rel_row is not None
        release_id = int(rel_row[0])
        cur.execute(
            "INSERT INTO published.wahlen_election ("
            "release_id, ars, slug, kind, election_date, round, "
            "title, title_en, coverage, result_status, primary_source_id"
            ") VALUES ("
            "%s, '999990000101', 'btw-2025', 'federal', '2025-02-23', 1, "
            "'Bundestagswahl 2025', 'Federal election 2025', 'districts', 'final', 'src-1'"
            ")",
            (release_id,),
        )
        cur.execute(
            "INSERT INTO published.wahlen_election_note ("
            "release_id, ars, election_slug, position, note_de, note_en"
            ") VALUES (%s, '999990000101', 'btw-2025', 1, 'Alter Hinweis.', 'Old note.')",
            (release_id,),
        )

    db.upgrade(database_url, "0050")
    with psycopg.connect(database_url) as conn:
        # 1. Existing pre-0050 row retains NULL kind.
        row = conn.execute(
            "SELECT kind FROM published.wahlen_election_note "
            "WHERE release_id = %s AND position = 1",
            (release_id,),
        ).fetchone()
        assert row == (None,)

        # 2. All three allowed kinds insert cleanly; unknown kind fails CHECK.
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_owner")
            for pos, kind in enumerate(("reading", "valid_votes_summed", "provenance"), start=2):
                cur.execute(
                    "INSERT INTO published.wahlen_election_note ("
                    "release_id, ars, election_slug, position, note_de, note_en, kind"
                    ") VALUES (%s, '999990000101', 'btw-2025', %s, 'De.', 'En.', %s)",
                    (release_id, pos, kind),
                )
        with (
            pytest.raises(psycopg.errors.CheckViolation),
            conn.transaction(),
            conn.cursor() as cur,
        ):
            cur.execute("SET LOCAL ROLE malenter_owner")
            cur.execute(
                "INSERT INTO published.wahlen_election_note ("
                "release_id, ars, election_slug, position, note_de, note_en, kind"
                ") VALUES (%s, '999990000101', 'btw-2025', 99, 'De.', 'En.', 'unknown')",
                (release_id,),
            )

        # 3. wahlen.load comments name the shared source catalogue.
        for col in ("source_title", "official_url"):
            c_row = conn.execute(
                "SELECT col_description('wahlen.load'::regclass, "
                "(SELECT attnum FROM pg_attribute "
                "WHERE attrelid = 'wahlen.load'::regclass AND attname = %s))",
                (col,),
            ).fetchone()
            assert c_row is not None and "shared source catalogue" in str(c_row[0])

    # 4. Downgrade to 0049 drops kind and restores 0049 comments; re-upgrade to head succeeds.
    db.downgrade(database_url, "0049")
    with psycopg.connect(database_url) as conn:
        col_row = conn.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = 'published' AND table_name = 'wahlen_election_note' "
            "AND column_name = 'kind'"
        ).fetchone()
        assert col_row is None
        for col in ("source_title", "official_url"):
            c_row = conn.execute(
                "SELECT col_description('wahlen.load'::regclass, "
                "(SELECT attnum FROM pg_attribute "
                "WHERE attrelid = 'wahlen.load'::regclass AND attname = %s))",
                (col,),
            ).fetchone()
            assert (
                c_row is not None
                and "declared by this municipality in `elections/sources.toml`" in str(c_row[0])
            )

    db.upgrade(database_url, "head")
