"""PostgreSQL system tests for head-schema municipality and load constraints on ``wahlen.*``.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against a
fresh throwaway PostgreSQL + PostGIS database under ``just test-db``.
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest

from malenter import db

pytestmark = pytest.mark.system


def _id(conn: psycopg.Connection[Any], sql: str, params: tuple[Any, ...] = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    assert row is not None
    return int(row[0])


@pytest.mark.timeout(60)
def test_database_refuses_cross_municipality_and_cross_load_rows_at_0049(
    database_url: str,
) -> None:
    """At head (0049), PostgreSQL itself refuses every cross-municipality, cross-load and empty row."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        a_id = _id(
            conn,
            "INSERT INTO core.area (level, key_scheme, key, ars, name) VALUES ('municipality', 'ars', '999990000301', '999990000301', 'Muni A') RETURNING id",
        )
        b_id = _id(
            conn,
            "INSERT INTO core.area (level, key_scheme, key, ars, name) VALUES ('municipality', 'ars', '999990000302', '999990000302', 'Muni B') RETURNING id",
        )
        pa_area = _id(
            conn,
            "INSERT INTO core.area (level, key_scheme, key, ars, name) VALUES ('locality', 'local', '999990000301:a', NULL, 'Place A') RETURNING id",
        )
        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) VALUES ('s49', 'S', 'P', 'https://example.invalid')"
        )
        doc_id = _id(
            conn,
            "INSERT INTO core.document (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at) VALUES ('s49', 'election_results', 'D', 'https://example.invalid/d', 'd.csv', %s, 10, now()) RETURNING id",
            ("d" * 64,),
        )

        nat_id = _id(
            conn,
            "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, evidence) VALUES (NULL, false, 'cdu', 'CDU', 'CDU', 'party', 'Nat.') RETURNING id",
        )
        loc_a = _id(
            conn,
            "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, evidence) VALUES (%s, true, 'bl', 'BL A', 'BLA', 'voter_group', 'A.') RETURNING id",
            (a_id,),
        )
        loc_b = _id(
            conn,
            "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, evidence) VALUES (%s, true, 'bl', 'BL B', 'BLB', 'voter_group', 'B.') RETURNING id",
            (b_id,),
        )

        # Local party of A may continue nationwide party or local party of A; never local of B (incl. NULL owner); national never continues local.
        conn.execute(
            "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, successor_of_id, successor_is_local, successor_owner_area_id, evidence) VALUES (%s, true, 'bl-from-nat', 'From Nat', 'FN', 'voter_group', %s, false, NULL, 'Ok.')",
            (a_id, nat_id),
        )
        conn.execute(
            "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, successor_of_id, successor_is_local, successor_owner_area_id, evidence) VALUES (%s, true, 'bl-from-a', 'From A', 'FA', 'voter_group', %s, true, %s, 'Ok.')",
            (a_id, loc_a, a_id),
        )
        for bad_succ in (
            (a_id, True, "bad1", loc_b, True, b_id),
            (a_id, True, "bad2", loc_b, True, a_id),
            (a_id, True, "bad3", loc_b, False, None),
            (a_id, True, "bad4", loc_b, True, None),
            (None, False, "bad5", loc_a, True, a_id),
            (None, False, "bad6", loc_a, False, None),
            (None, False, "bad7", loc_a, True, None),
        ):
            with (
                pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.ForeignKeyViolation)),
                conn.transaction(),
            ):
                conn.execute(
                    "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, successor_of_id, successor_is_local, successor_owner_area_id, evidence) "
                    "VALUES (%s, %s, %s, 'Bad', 'B', 'voter_group', %s, %s, %s, 'Bad.')",
                    bad_succ,
                )

        el_a = _id(
            conn,
            "INSERT INTO wahlen.election (slug, kind, election_date, round, area_id, title, title_en, coverage) VALUES ('e1', 'municipal_council', '2021-09-12', 1, %s, 'A', 'A', 'districts') RETURNING id",
            (a_id,),
        )
        el_b = _id(
            conn,
            "INSERT INTO wahlen.election (slug, kind, election_date, round, area_id, title, title_en, coverage) VALUES ('e1', 'municipal_council', '2021-09-12', 1, %s, 'B', 'B', 'districts') RETURNING id",
            (b_id,),
        )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "UPDATE wahlen.election SET runs_after_id = %s WHERE id = %s", (el_a, el_b)
            )

        load_sql = (
            "INSERT INTO wahlen.load (election_id, municipality_id, source_id, source_title, official_url, fetched_at, document_id, source_key, version, reader, role, result_status, channel, is_current) "
            "VALUES (%s, %s, 's49', 'D', 'https://example.invalid/d', now(), %s, %s, 1, 'r', 'primary', 'final', 'official', true) RETURNING id"
        )
        load_a = _id(conn, load_sql, (el_a, a_id, doc_id, "sa"))
        load_b = _id(conn, load_sql, (el_b, b_id, doc_id, "sb"))
        con_sql = "INSERT INTO wahlen.contest (load_id, municipality_id, kind, position, leads) VALUES (%s, %s, 'single', 1, true) RETURNING id"
        con_a = _id(conn, con_sql, (load_a, a_id))
        con_b = _id(conn, con_sql, (load_b, b_id))

        # Option of A refuses local party of B under every combination of scope fields (incl. NULL owner).
        for bad_opt in (
            (loc_b, True, b_id),
            (loc_b, True, a_id),
            (loc_b, False, None),
            (loc_b, True, None),
        ):
            with (
                pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.ForeignKeyViolation)),
                conn.transaction(),
            ):
                conn.execute(
                    "INSERT INTO wahlen.option (contest_id, load_id, municipality_id, position, kind, printed_name, source_column, party_id, party_is_local, party_owner_area_id) "
                    "VALUES (%s, %s, %s, 9, 'list', 'X', 'X', %s, %s, %s)",
                    (con_a, load_a, a_id, *bad_opt),
                )

        opt_sql = (
            "INSERT INTO wahlen.option (contest_id, load_id, municipality_id, position, kind, printed_name, source_column, party_id, party_is_local, party_owner_area_id) "
            "VALUES (%s, %s, %s, 1, 'list', %s, %s, %s, true, %s) RETURNING id"
        )
        opt_a = _id(conn, opt_sql, (con_a, load_a, a_id, "BLA", "BLA", loc_a, a_id))
        opt_b = _id(conn, opt_sql, (con_b, load_b, b_id, "BLB", "BLB", loc_b, b_id))
        unit_sql = (
            "INSERT INTO wahlen.unit (load_id, municipality_id, area_id, position, is_printed_total, area_key, kind, number, source_ref) "
            "VALUES (%s, %s, %s, 1, false, %s, 'ballot_box', '001', 'l1') RETURNING id"
        )
        unit_a = _id(conn, unit_sql, (load_a, a_id, a_id, "999990000301"))
        unit_b = _id(conn, unit_sql, (load_b, b_id, b_id, "999990000302"))
        place_a = _id(
            conn,
            "INSERT INTO wahlen.place (municipality_id, area_id, slug, name, position) VALUES (%s, %s, 'pa', 'Place A', 1) RETURNING id",
            (a_id, pa_area),
        )

        # Cross-load turnout, vote, seat; empty vote; cross-municipality place_unit.
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.turnout (load_id, unit_id, contest_id) VALUES (%s, %s, %s)",
                (load_a, unit_a, con_b),
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes) VALUES (%s, %s, %s, 10)",
                (load_a, unit_a, opt_b),
            )
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes, printed_share) VALUES (%s, %s, %s, NULL, NULL)",
                (load_a, unit_a, opt_a),
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.seat (load_id, option_id, seats) VALUES (%s, %s, 3)",
                (load_a, opt_b),
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.seat (load_id, option_id, unit_id, seats) VALUES (%s, %s, %s, 3)",
                (load_a, opt_a, unit_b),
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.place_unit (municipality_id, place_id, unit_id, comparable, evidence, evidence_en) VALUES (%s, %s, %s, true, 'E.', 'E.')",
                (a_id, place_a, unit_b),
            )
        # Orphan wahlen.reference_vote without reference_turnout.
        ref_id = _id(
            conn,
            "INSERT INTO wahlen.reference_load (election_kind, election_date, round, area_id, area_level, area_key, area_name_de, area_name_en, document_id, source_key, sha256, version, reader, result_status, is_current) "
            "VALUES ('federal', '2025-02-23', 1, %s, 'country', '900000000000', 'L', 'C', %s, 'r', %s, 1, 'r', 'final', true) RETURNING id",
            (a_id, doc_id, "e" * 64),
        )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.reference_vote (reference_load_id, contest_kind, contest_position, basis, option_position, printed_name, option_kind, votes) VALUES (%s, 'second_vote', 1, 'all', 1, 'CDU', 'list', 10)",
                (ref_id,),
            )

        # Existing trigger on negative votes keeps its CheckViolation behaviour.
        other_note = _id(
            conn,
            "INSERT INTO wahlen.note (load_id, position, code, message) VALUES (%s, 1, 'source_remark', 'Not negative') RETURNING id",
            (load_a,),
        )
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes, negative_note_id) VALUES (%s, %s, %s, -1, %s)",
                (load_a, unit_a, opt_a, other_note),
            )
        neg_note = _id(
            conn,
            "INSERT INTO wahlen.note (load_id, position, code, message) VALUES (%s, 2, 'negative_vote_count', 'Printed -1') RETURNING id",
            (load_a,),
        )
        conn.execute(
            "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes, negative_note_id) VALUES (%s, %s, %s, -1, %s)",
            (load_a, unit_a, opt_a, neg_note),
        )

        # Published tables refuse orphan direct-vote children, orphan references, and empty votes.
        conn.execute(
            "INSERT INTO core.dataset (id, title, description, licence, cadence) "
            "VALUES ('wahlen', 'W', 'D', 'CC-BY-4.0', 'yearly') ON CONFLICT (id) DO NOTHING"
        )
        rel_id = _id(
            conn,
            "INSERT INTO core.release (dataset_id, label, released_at, released_by) VALUES ('wahlen', '2026-12-31.1', now(), 'test') RETURNING id",
        )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO published.wahlen_reference (release_id, area_key, election_slug, contest_kind, contest_position, basis, option_position, printed_short, votes) VALUES (%s, '900000000000', 'e1', 'second_vote', 1, 'all', 1, 'CDU', 10)",
                (rel_id,),
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO published.wahlen_direct_vote_option (release_id, ars, direct_vote_position, option_position, name_de, name_en, text_de, text_en) VALUES (%s, '999990000301', 1, 1, 'Ja', 'Yes', 'Ja', 'Yes')",
                (rel_id,),
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO published.wahlen_direct_vote_count (release_id, ars, direct_vote_position, result_position, option_position, votes) VALUES (%s, '999990000301', 1, 1, 1, 50)",
                (rel_id,),
            )
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO published.wahlen_vote (release_id, ars, election_slug, unit_key, contest_kind, contest_position, option_position, votes, printed_share) VALUES (%s, '999990000301', 'e1', 'u1', 'single', 1, 1, NULL, NULL)",
                (rel_id,),
            )
