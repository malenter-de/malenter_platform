"""PostgreSQL system test for migration 0047 backfill and downgrade.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against a
fresh throwaway PostgreSQL + PostGIS database under ``just test-db``.
"""

from __future__ import annotations

import psycopg
import pytest

from malenter import db

pytestmark = pytest.mark.system

_NEW_COLUMNS = ("partner_area", "partner_number", "amount", "contest")


@pytest.mark.timeout(30)
def test_upgrade_0047_backfills_pre_0047_notes_including_separator_numbers_and_downgrades(
    database_url: str,
) -> None:
    """Revision 0047 backfills old notes in wahlen.note and wahlen.reference_note and downgrades cleanly."""
    db.upgrade(database_url, "0046")

    sha = "a" * 64
    with psycopg.connect(database_url) as conn:
        muni_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name)
            VALUES ('municipality', 'ars', '990770042042', '990770042042', 'Musterhausen')
            RETURNING id
            """
        ).fetchone()
        country_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name)
            VALUES ('country', 'ars', '000000000000', '000000000000', 'Testland')
            RETURNING id
            """
        ).fetchone()
        assert muni_row is not None and country_row is not None
        muni_id, country_id = int(muni_row[0]), int(country_row[0])

        conn.execute(
            """
            INSERT INTO core.source (id, title, publisher, address)
            VALUES ('src-test', 'Test source', 'Test Office', 'https://example.invalid')
            """
        )
        doc_row = conn.execute(
            """
            INSERT INTO core.document (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at)
            VALUES ('src-test', 'election', 'BTW', 'https://example.invalid/btw.zip', 'btw.zip', %s, 1024, '2026-12-25T00:00:00Z')
            RETURNING id
            """,
            (sha,),
        ).fetchone()
        assert doc_row is not None
        doc_id = int(doc_row[0])

        el_row = conn.execute(
            """
            INSERT INTO wahlen.election (slug, kind, election_date, round, area_id, title, title_en, coverage)
            VALUES ('bundestagswahl-2025', 'federal', '2025-02-23', 1, %s, 'Bundestagswahl 2025', 'Federal election 2025', 'districts')
            RETURNING id
            """,
            (muni_id,),
        ).fetchone()
        assert el_row is not None
        el_id = int(el_row[0])

        load_row = conn.execute(
            """
            INSERT INTO wahlen.load (election_id, document_id, source_key, version, reader, role, result_status, channel, is_current)
            VALUES (%s, %s, 'bwl-btw-2025', 1, 'federal_zip 0.1.0', 'primary', 'final', 'official', true)
            RETURNING id
            """,
            (el_id, doc_id),
        ).fetchone()
        assert load_row is not None
        load_id = int(load_row[0])

        ref_row = conn.execute(
            """
            INSERT INTO wahlen.reference_load (
                election_kind, election_date, round, area_id, area_level, area_key,
                area_name_de, area_name_en, document_id, source_key, sha256, version,
                reader, result_status, is_current
            )
            VALUES (
                'federal', '2025-02-23', 1, %s, 'country', '000000000000',
                'Testland', 'Testland', %s, 'bwl-btw-2025', %s, 1,
                'federal_zip_totals 0.1.0', 'final', true
            )
            RETURNING id
            """,
            (country_id, doc_id, sha),
        ).fetchone()
        assert ref_row is not None
        ref_id = int(ref_row[0])

        # Insert pre-0047 rows (5 columns only) into wahlen.note
        note_rows = [
            (
                load_id,
                1,
                "merged_ballot_box",
                "Ballot box 001 (code 12) was counted in 002/1 (990770042042)",
                "btw.csv:line 2",
            ),
            (
                load_id,
                2,
                "merged_ballot_box",
                "Ballot box 004 (code 13) was counted elsewhere",
                "btw.csv:line 5",
            ),
            (
                load_id,
                3,
                "merged_ballot_box",
                "Polling district 005 (990770042042) was counted in 006-1 / 990770042042",
                "portal.csv:line 6",
            ),
            (
                load_id,
                4,
                "merged_ballot_box",
                "Polling district 007 (990770042042) was counted in 008/2",
                "portal.csv:line 8",
            ),
            (
                load_id,
                5,
                "ballots_voters_mismatch",
                "Invalid (10) + valid (10) = 20 differs from voters (100) by -80 (first_vote)",
                "btw.csv:line 9",
            ),
            (
                load_id,
                6,
                "municipality_level_mixed_postal",
                "Municipality-level first_vote table mixes postal-included and separate rows; "
                "ballot_box and postal totals omitted",
                "btw.csv",
            ),
            (
                load_id,
                7,
                "merged_ballot_box",
                "Polling district 009 (99077042) was counted in 99077043",
                "portal.csv:line 10",
            ),
        ]
        for row in note_rows:
            conn.execute(
                """
                INSERT INTO wahlen.note (load_id, position, code, message, source_ref)
                VALUES (%s, %s, %s, %s, %s)
                """,
                row,
            )

        # Insert pre-0047 rows into wahlen.reference_note
        ref_note_rows = [
            (
                ref_id,
                1,
                "ballots_voters_mismatch",
                "Invalid (10) + valid (10) = 20 differs from voters (100) by -80 (first_vote)",
                "btw.csv:line 9",
            ),
            (
                ref_id,
                2,
                "municipality_level_mixed_postal",
                "Municipality-level first_vote table mixes postal-included and separate rows; "
                "ballot_box and postal totals omitted",
                "btw.csv",
            ),
        ]
        for row in ref_note_rows:
            conn.execute(
                """
                INSERT INTO wahlen.reference_note (reference_load_id, position, code, message, source_ref)
                VALUES (%s, %s, %s, %s, %s)
                """,
                row,
            )
        conn.commit()

    db.upgrade(database_url, "0047")

    with psycopg.connect(database_url) as conn:
        got_notes = conn.execute(
            """
            SELECT position, code, partner_area, partner_number, amount, contest
            FROM wahlen.note
            WHERE load_id = %s
            ORDER BY position ASC
            """,
            (load_id,),
        ).fetchall()
        got_ref_notes = conn.execute(
            """
            SELECT position, code, partner_area, partner_number, amount, contest
            FROM wahlen.reference_note
            WHERE reference_load_id = %s
            ORDER BY position ASC
            """,
            (ref_id,),
        ).fetchall()

    assert got_notes == [
        (1, "merged_ballot_box", "990770042042", "002/1", None, None),
        (2, "merged_ballot_box", None, None, None, None),
        (3, "merged_ballot_box", "990770042042", "006-1", None, None),
        (4, "merged_ballot_box", None, "008/2", None, None),
        (5, "ballots_voters_mismatch", None, None, -80, "first_vote"),
        (6, "municipality_level_mixed_postal", None, None, None, "first_vote"),
        (7, "merged_ballot_box", "99077043", None, None, None),
    ]
    assert got_ref_notes == [
        (1, "ballots_voters_mismatch", None, None, -80, "first_vote"),
        (2, "municipality_level_mixed_postal", None, None, None, "first_vote"),
    ]

    db.downgrade(database_url, "0046")
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0046",)
        leftover = conn.execute(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = 'wahlen'
              AND table_name IN ('note', 'reference_note')
              AND column_name = ANY(%s)
            """,
            (list(_NEW_COLUMNS),),
        ).fetchall()
        assert leftover == []
