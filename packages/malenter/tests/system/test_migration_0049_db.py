"""PostgreSQL system tests for migration 0049 upgrade, split, downgrade and DB constraints.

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


def _seed_two_municipalities_at_0048(conn: psycopg.Connection[Any]) -> dict[str, int]:
    """Seed two municipalities at revision 0048 sharing a local party key and a national party."""
    a_id = _id(
        conn,
        "INSERT INTO core.area (level, key_scheme, key, ars, name) "
        "VALUES ('municipality', 'ars', '999990000101', '999990000101', 'Musterhausen') RETURNING id",
    )
    b_id = _id(
        conn,
        "INSERT INTO core.area (level, key_scheme, key, ars, name) "
        "VALUES ('municipality', 'ars', '999990000202', '999990000202', 'Anderstadt') RETURNING id",
    )
    pa_area = _id(
        conn,
        "INSERT INTO core.area (level, key_scheme, key, ars, name) "
        "VALUES ('locality', 'local', '999990000101:nord', NULL, 'Nord') RETURNING id",
    )
    pb_area = _id(
        conn,
        "INSERT INTO core.area (level, key_scheme, key, ars, name) "
        "VALUES ('locality', 'local', '999990000202:west', NULL, 'West') RETURNING id",
    )
    conn.execute(
        "INSERT INTO core.source (id, title, publisher, address) "
        "VALUES ('src-49', 'Wahlen', 'Wahlamt', 'https://example.invalid/49')"
    )
    doc_sql = (
        "INSERT INTO core.document (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at) "
        "VALUES ('src-49', 'election_results', %s, %s, %s, %s, 100, now()) RETURNING id"
    )
    doc_a = _id(conn, doc_sql, ("A", "https://example.invalid/a.csv", "a.csv", "a" * 64))
    doc_b = _id(conn, doc_sql, ("B", "https://example.invalid/b.csv", "b.csv", "b" * 64))

    # Parties at 0048: nationwide 'cdu', shared local chain 'buergerliste-alt' <- 'buergerliste', A-only 'nur-a' <- 'cdu'.
    conn.execute(
        "INSERT INTO wahlen.party (key, name, short_name, kind, successor_of, evidence) VALUES "
        "('cdu', 'CDU', 'CDU', 'party', NULL, 'National.'), "
        "('buergerliste-alt', 'Bürgerliste Alt', 'BLA', 'voter_group', NULL, 'Predecessor.'), "
        "('buergerliste', 'Bürgerliste', 'BL', 'voter_group', 'buergerliste-alt', 'Shared local key.'), "
        "('nur-a', 'Nur A', 'NA', 'voter_group', 'cdu', 'Only A.')"
    )

    el_sql = (
        "INSERT INTO wahlen.election (slug, kind, election_date, round, area_id, title, title_en, coverage, runs_after_id) "
        "VALUES (%s, 'municipal_council', %s, 1, %s, %s, %s, 'districts', %s) RETURNING id"
    )
    el_a1 = _id(conn, el_sql, ("grw-2016", "2016-09-11", a_id, "GRW 2016", "Council 2016", None))
    el_a2 = _id(conn, el_sql, ("grw-2021", "2021-09-12", a_id, "GRW 2021", "Council 2021", el_a1))
    el_b1 = _id(conn, el_sql, ("grw-2021", "2021-09-12", b_id, "GRW 2021", "Council 2021", None))
    load_sql = (
        "INSERT INTO wahlen.load (election_id, document_id, source_key, version, reader, role, result_status, channel, is_current) "
        "VALUES (%s, %s, %s, 1, 'r 0.1', 'primary', 'final', 'official', true) RETURNING id"
    )
    load_a = _id(conn, load_sql, (el_a2, doc_a, "src-a"))
    load_b = _id(conn, load_sql, (el_b1, doc_b, "src-b"))
    con_sql = "INSERT INTO wahlen.contest (load_id, kind, position, leads) VALUES (%s, 'single', 1, true) RETURNING id"
    con_a = _id(conn, con_sql, (load_a,))
    con_b = _id(conn, con_sql, (load_b,))
    opt_sql = (
        "INSERT INTO wahlen.option (contest_id, position, kind, printed_name, source_column, party_key) "
        "VALUES (%s, %s, 'list', %s, %s, %s) RETURNING id"
    )
    opt_a_cdu = _id(conn, opt_sql, (con_a, 1, "CDU", "CDU", "cdu"))
    opt_a_bl = _id(conn, opt_sql, (con_a, 2, "BL", "BL", "buergerliste"))
    opt_a_nura = _id(conn, opt_sql, (con_a, 3, "NA", "NA", "nur-a"))
    opt_b_cdu = _id(conn, opt_sql, (con_b, 1, "CDU", "CDU", "cdu"))
    opt_b_bl = _id(conn, opt_sql, (con_b, 2, "BL", "BL", "buergerliste"))
    unit_sql = (
        "INSERT INTO wahlen.unit (load_id, area_id, position, is_printed_total, area_key, kind, number, source_ref) "
        "VALUES (%s, %s, 1, false, %s, 'ballot_box', '001', 'line 1') RETURNING id"
    )
    unit_a = _id(conn, unit_sql, (load_a, a_id, "999990000101"))
    unit_b = _id(conn, unit_sql, (load_b, b_id, "999990000202"))
    conn.execute(
        "INSERT INTO wahlen.turnout (unit_id, contest_id, entitled, voters, invalid, valid) "
        "VALUES (%s, %s, 100, 80, 0, 80), (%s, %s, 90, 70, 0, 70)",
        (unit_a, con_a, unit_b, con_b),
    )
    conn.execute(
        "INSERT INTO wahlen.vote (unit_id, option_id, votes, printed_share) VALUES "
        "(%s, %s, 40, NULL), (%s, %s, 30, NULL), (%s, %s, NULL, 12.5), (%s, %s, 50, NULL), (%s, %s, 20, NULL)",
        (
            unit_a,
            opt_a_cdu,
            unit_a,
            opt_a_bl,
            unit_a,
            opt_a_nura,
            unit_b,
            opt_b_cdu,
            unit_b,
            opt_b_bl,
        ),
    )
    conn.execute(
        "INSERT INTO wahlen.seat (load_id, option_id, unit_id, seats) VALUES (%s, %s, %s, 5), (%s, %s, NULL, 3)",
        (load_a, opt_a_bl, unit_a, load_b, opt_b_bl),
    )
    place_sql = "INSERT INTO wahlen.place (municipality_id, area_id, slug, name, position) VALUES (%s, %s, %s, %s, 1) RETURNING id"
    place_a = _id(conn, place_sql, (a_id, pa_area, "nord", "Nord"))
    place_b = _id(conn, place_sql, (b_id, pb_area, "west", "West"))
    conn.execute(
        "INSERT INTO wahlen.place_unit (place_id, unit_id, comparable, evidence, evidence_en) "
        "VALUES (%s, %s, true, 'Register.', 'Register.'), (%s, %s, true, 'Register.', 'Register.')",
        (place_a, unit_a, place_b, unit_b),
    )
    return {
        "a_id": a_id,
        "b_id": b_id,
        "el_a1": el_a1,
        "el_a2": el_a2,
        "el_b1": el_b1,
        "load_a": load_a,
        "load_b": load_b,
        "con_a": con_a,
        "con_b": con_b,
        "opt_a_cdu": opt_a_cdu,
        "opt_a_bl": opt_a_bl,
        "opt_a_nura": opt_a_nura,
        "opt_b_cdu": opt_b_cdu,
        "opt_b_bl": opt_b_bl,
        "unit_a": unit_a,
        "unit_b": unit_b,
        "place_a": place_a,
        "place_b": place_b,
        "doc_a": doc_a,
    }


def _snapshot_wahlen_0048_columns(
    conn: psycopg.Connection[Any],
) -> dict[str, list[tuple[Any, ...]]]:
    """Read all pre-0049 columns of every filled wahlen table for upgrade/downgrade parity."""
    return {
        "election": conn.execute(
            "SELECT id, slug, kind, election_date, round, area_id, title, title_en, coverage, runs_after_id "
            "FROM wahlen.election ORDER BY id"
        ).fetchall(),
        "load": conn.execute(
            "SELECT id, election_id, document_id, source_key, version, reader, role, result_status, channel, is_current "
            "FROM wahlen.load ORDER BY id"
        ).fetchall(),
        "contest": conn.execute(
            "SELECT id, load_id, kind, position, leads FROM wahlen.contest ORDER BY id"
        ).fetchall(),
        "unit": conn.execute(
            "SELECT id, load_id, area_id, position, is_printed_total, area_key, kind, number, source_ref "
            "FROM wahlen.unit ORDER BY id"
        ).fetchall(),
        "turnout": conn.execute(
            "SELECT unit_id, contest_id, entitled, voters, invalid, valid "
            "FROM wahlen.turnout ORDER BY unit_id, contest_id"
        ).fetchall(),
        "vote": conn.execute(
            "SELECT unit_id, option_id, votes, printed_share FROM wahlen.vote ORDER BY unit_id, option_id"
        ).fetchall(),
        "seat": conn.execute(
            "SELECT load_id, option_id, unit_id, seats FROM wahlen.seat ORDER BY load_id, option_id"
        ).fetchall(),
        "place": conn.execute(
            "SELECT id, municipality_id, area_id, slug, name, position FROM wahlen.place ORDER BY id"
        ).fetchall(),
        "place_unit": conn.execute(
            "SELECT place_id, unit_id, comparable, evidence, evidence_en "
            "FROM wahlen.place_unit ORDER BY place_id, unit_id"
        ).fetchall(),
    }


@pytest.mark.timeout(60)
def test_upgrade_0049_splits_shared_local_parties_and_downgrades_when_unique(
    database_url: str,
) -> None:
    """In-place 0048 -> 0049 preserves every filled table, drops unused renamed keys, splits shared keys, and downgrades."""
    db.upgrade(database_url, "0048")
    with psycopg.connect(database_url) as conn:
        ids = _seed_two_municipalities_at_0048(conn)
        # Simulate an unused local party left behind after a 0048 key rename + reload.
        conn.execute(
            "INSERT INTO wahlen.party (key, name, short_name, kind, evidence) "
            "VALUES ('renamed-old', 'Renamed Old', 'RO', 'voter_group', 'Unused after rename.')"
        )
        before = _snapshot_wahlen_0048_columns(conn)
        before_options = conn.execute(
            "SELECT id, contest_id, position, kind, printed_name, source_column, party_key "
            "FROM wahlen.option ORDER BY id"
        ).fetchall()
        conn.commit()

    db.upgrade(database_url, "0049")

    with psycopg.connect(database_url) as conn:
        assert _snapshot_wahlen_0048_columns(conn) == before
        # Verify backfilled load_id, municipality_id and per-load source metadata across all tables.
        assert conn.execute(
            "SELECT id, municipality_id, source_id, source_title, official_url FROM wahlen.load ORDER BY id"
        ).fetchall() == [
            (ids["load_a"], ids["a_id"], "src-49", "A", "https://example.invalid/a.csv"),
            (ids["load_b"], ids["b_id"], "src-49", "B", "https://example.invalid/b.csv"),
        ]
        assert conn.execute(
            "SELECT id, municipality_id FROM wahlen.contest ORDER BY id"
        ).fetchall() == [
            (ids["con_a"], ids["a_id"]),
            (ids["con_b"], ids["b_id"]),
        ]
        assert conn.execute(
            "SELECT id, municipality_id FROM wahlen.unit ORDER BY id"
        ).fetchall() == [
            (ids["unit_a"], ids["a_id"]),
            (ids["unit_b"], ids["b_id"]),
        ]
        assert conn.execute(
            "SELECT unit_id, load_id FROM wahlen.turnout ORDER BY unit_id"
        ).fetchall() == [
            (ids["unit_a"], ids["load_a"]),
            (ids["unit_b"], ids["load_b"]),
        ]
        assert conn.execute(
            "SELECT DISTINCT load_id FROM wahlen.vote WHERE unit_id = %s", (ids["unit_a"],)
        ).fetchall() == [(ids["load_a"],)]
        assert conn.execute(
            "SELECT place_id, municipality_id FROM wahlen.place_unit ORDER BY place_id"
        ).fetchall() == [(ids["place_a"], ids["a_id"]), (ids["place_b"], ids["b_id"])]

        # Unused 'renamed-old' was deleted; split rows kept name, short_name, kind and evidence intact.
        parties = conn.execute(
            """
            SELECT p.key, p.name, p.short_name, p.kind, p.evidence, p.is_local, p.owner_area_id,
                   pred.key, pred.owner_area_id
            FROM wahlen.party p
            LEFT JOIN wahlen.party pred ON pred.id = p.successor_of_id
            ORDER BY p.key, p.owner_area_id NULLS FIRST
            """
        ).fetchall()
        assert parties == [
            (
                "buergerliste",
                "Bürgerliste",
                "BL",
                "voter_group",
                "Shared local key.",
                True,
                ids["a_id"],
                "buergerliste-alt",
                ids["a_id"],
            ),
            (
                "buergerliste",
                "Bürgerliste",
                "BL",
                "voter_group",
                "Shared local key.",
                True,
                ids["b_id"],
                "buergerliste-alt",
                ids["b_id"],
            ),
            (
                "buergerliste-alt",
                "Bürgerliste Alt",
                "BLA",
                "voter_group",
                "Predecessor.",
                True,
                ids["a_id"],
                None,
                None,
            ),
            (
                "buergerliste-alt",
                "Bürgerliste Alt",
                "BLA",
                "voter_group",
                "Predecessor.",
                True,
                ids["b_id"],
                None,
                None,
            ),
            ("cdu", "CDU", "CDU", "party", "National.", False, None, None, None),
            ("nur-a", "Nur A", "NA", "voter_group", "Only A.", True, ids["a_id"], "cdu", None),
        ]

        opt_after = conn.execute(
            """
            SELECT o.id, o.contest_id, o.position, o.kind, o.printed_name, o.source_column, pt.key
            FROM wahlen.option o
            JOIN wahlen.party pt ON pt.id = o.party_id
            ORDER BY o.id
            """
        ).fetchall()
        assert opt_after == before_options
        assert conn.execute(
            "SELECT o.id, o.load_id, o.municipality_id, o.party_is_local, o.party_owner_area_id "
            "FROM wahlen.option o ORDER BY o.id"
        ).fetchall() == [
            (ids["opt_a_cdu"], ids["load_a"], ids["a_id"], False, None),
            (ids["opt_a_bl"], ids["load_a"], ids["a_id"], True, ids["a_id"]),
            (ids["opt_a_nura"], ids["load_a"], ids["a_id"], True, ids["a_id"]),
            (ids["opt_b_cdu"], ids["load_b"], ids["b_id"], False, None),
            (ids["opt_b_bl"], ids["load_b"], ids["b_id"], True, ids["b_id"]),
        ]

        # Remove municipality B's duplicate local party keys so downgrade to 0048 can succeed.
        conn.execute(
            "UPDATE wahlen.option SET party_id = NULL, party_is_local = NULL, party_owner_area_id = NULL WHERE id = %s",
            (ids["opt_b_bl"],),
        )
        conn.execute("DELETE FROM wahlen.party WHERE owner_area_id = %s", (ids["b_id"],))
        conn.commit()

    db.downgrade(database_url, "0048")
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0048",)
        assert _snapshot_wahlen_0048_columns(conn) == before
        restored = conn.execute(
            "SELECT key, name, short_name, kind, successor_of, evidence FROM wahlen.party ORDER BY key"
        ).fetchall()
        assert restored == [
            (
                "buergerliste",
                "Bürgerliste",
                "BL",
                "voter_group",
                "buergerliste-alt",
                "Shared local key.",
            ),
            ("buergerliste-alt", "Bürgerliste Alt", "BLA", "voter_group", None, "Predecessor."),
            ("cdu", "CDU", "CDU", "party", None, "National."),
            ("nur-a", "Nur A", "NA", "voter_group", "cdu", "Only A."),
        ]
        restored_opts = conn.execute(
            "SELECT id, contest_id, position, kind, printed_name, source_column, party_key "
            "FROM wahlen.option ORDER BY id"
        ).fetchall()
        expected_opts = [
            (*row[:6], None if row[0] == ids["opt_b_bl"] else row[6]) for row in before_options
        ]
        assert restored_opts == expected_opts


@pytest.mark.timeout(60)
def test_downgrade_0049_stops_when_two_local_parties_share_a_key(database_url: str) -> None:
    """Downgrade stops and names colliding local party keys when two municipalities share one."""
    db.upgrade(database_url, "0049")
    with psycopg.connect(database_url) as conn:
        a_id = _id(
            conn,
            "INSERT INTO core.area (level, key_scheme, key, ars, name) VALUES ('municipality', 'ars', '999990000111', '999990000111', 'A') RETURNING id",
        )
        b_id = _id(
            conn,
            "INSERT INTO core.area (level, key_scheme, key, ars, name) VALUES ('municipality', 'ars', '999990000222', '999990000222', 'B') RETURNING id",
        )
        conn.execute(
            "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, evidence) VALUES "
            "(%s, true, 'buergerliste', 'Bürgerliste A', 'BLA', 'voter_group', 'A.'), "
            "(%s, true, 'buergerliste', 'Bürgerliste B', 'BLB', 'voter_group', 'B.')",
            (a_id, b_id),
        )
        conn.commit()

    with pytest.raises(Exception, match=r"buergerliste.*Bürgerliste A.*Bürgerliste B"):
        db.downgrade(database_url, "0048")


@pytest.mark.timeout(60)
@pytest.mark.parametrize(
    ("defect", "expected_msg"),
    [
        ("cross_muni_runs_after", "runs_after_id crosses municipalities"),
        ("cross_load_turnout", "wahlen.turnout joins unit and contest of different loads"),
        ("cross_load_vote", "wahlen.vote joins unit and option of different loads"),
        ("empty_vote", "wahlen.vote rows have neither votes nor printed_share"),
        ("cross_load_seat", "wahlen.seat joins option or unit of another load"),
        ("cross_muni_place_unit", "wahlen.place_unit holds a unit of another municipality"),
        (
            "orphan_reference_vote",
            "wahlen.reference_vote rows lack a matching wahlen.reference_turnout row",
        ),
        ("national_continues_local", "nationwide wahlen.party rows continue a local party"),
        (
            "published_orphan_option",
            "published.wahlen_option violates fk_pub_wahlen_option_election",
        ),
    ],
)
def test_upgrade_0049_refuses_violating_pre_0049_rows_naming_them(
    database_url: str,
    defect: str,
    expected_msg: str,
) -> None:
    """Every pre-0049 row breaking a new rule stops migration 0049 with a clear message."""
    db.upgrade(database_url, "0048")
    with psycopg.connect(database_url) as conn:
        ids = _seed_two_municipalities_at_0048(conn)
        if defect == "cross_muni_runs_after":
            conn.execute(
                "UPDATE wahlen.election SET runs_after_id = %s WHERE id = %s",
                (ids["el_a1"], ids["el_b1"]),
            )
        elif defect == "cross_load_turnout":
            conn.execute(
                "INSERT INTO wahlen.turnout (unit_id, contest_id) VALUES (%s, %s)",
                (ids["unit_a"], ids["con_b"]),
            )
        elif defect == "cross_load_vote":
            conn.execute(
                "INSERT INTO wahlen.vote (unit_id, option_id, votes) VALUES (%s, %s, 5)",
                (ids["unit_a"], ids["opt_b_cdu"]),
            )
        elif defect == "empty_vote":
            conn.execute(
                "UPDATE wahlen.vote SET votes = NULL, printed_share = NULL WHERE unit_id = %s AND option_id = %s",
                (ids["unit_a"], ids["opt_a_cdu"]),
            )
        elif defect == "cross_load_seat":
            conn.execute(
                "INSERT INTO wahlen.seat (load_id, option_id, seats) VALUES (%s, %s, 2)",
                (ids["load_a"], ids["opt_b_cdu"]),
            )
        elif defect == "cross_muni_place_unit":
            conn.execute("DELETE FROM wahlen.place_unit WHERE unit_id = %s", (ids["unit_b"],))
            conn.execute(
                "INSERT INTO wahlen.place_unit (place_id, unit_id, comparable, evidence, evidence_en) VALUES (%s, %s, true, 'E.', 'E.')",
                (ids["place_a"], ids["unit_b"]),
            )
        elif defect == "orphan_reference_vote":
            ref_id = _id(
                conn,
                "INSERT INTO wahlen.reference_load (election_kind, election_date, round, area_id, area_level, area_key, area_name_de, area_name_en, document_id, source_key, sha256, version, reader, result_status, is_current) VALUES ('federal', '2025-02-23', 1, %s, 'country', '900000000000', 'Land', 'Country', %s, 'ref', %s, 1, 'r', 'final', true) RETURNING id",
                (ids["a_id"], ids["doc_a"], "c" * 64),
            )
            conn.execute(
                "INSERT INTO wahlen.reference_vote (reference_load_id, contest_kind, contest_position, basis, option_position, printed_name, option_kind, votes) VALUES (%s, 'second_vote', 1, 'all', 1, 'CDU', 'list', 100)",
                (ref_id,),
            )
        elif defect == "national_continues_local":
            conn.execute("UPDATE wahlen.party SET successor_of = 'buergerliste' WHERE key = 'cdu'")
        elif defect == "published_orphan_option":
            conn.execute(
                "INSERT INTO core.dataset (id, title, description, licence, cadence) VALUES ('wahlen', 'W', 'D', 'CC-BY-4.0', 'yearly') ON CONFLICT (id) DO NOTHING"
            )
            rel_id = _id(
                conn,
                "INSERT INTO core.release (dataset_id, label, released_at, released_by) VALUES ('wahlen', '2026-12-30.1', now(), 'test') RETURNING id",
            )
            conn.execute(
                "INSERT INTO published.wahlen_option (release_id, ars, election_slug, contest_kind, contest_position, contest_leads, option_position, option_kind, printed_name, source_column) VALUES (%s, '999990000101', 'missing-el', 'single', 1, true, 1, 'list', 'CDU', 'CDU')",
                (rel_id,),
            )
        conn.commit()

    with pytest.raises(Exception, match=expected_msg):
        db.upgrade(database_url, "0049")


@pytest.mark.timeout(60)
def test_upgrade_after_a_downgrade_to_0047_keeps_no_check_without_its_source(
    database_url: str,
) -> None:
    """0048's downgrade removes the checks of the reference sources it removes, so 0049 applies again."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        conn.execute(
            "INSERT INTO core.dataset (id, title, description, licence, cadence) "
            "VALUES ('wahlen', 'W', 'D', 'CC-BY-4.0', 'yearly') ON CONFLICT (id) DO NOTHING"
        )
        rel = _id(
            conn,
            "INSERT INTO core.release (dataset_id, label, released_at, released_by) "
            "VALUES ('wahlen', '2026-12-30.1', now(), 'test') RETURNING id",
        )
        conn.execute(
            "INSERT INTO published.wahlen_election (release_id, ars, slug, kind, title, title_en, election_date, "
            "round, coverage, result_status, primary_source_id) VALUES "
            "(%s, '999990000101', 'btw', 'federal', 'T', 'T', '2025-02-23', 1, 'districts', 'final', 'main')",
            (rel,),
        )
        for source_id, role in (("main", "primary"), ("ref", "reference")):
            conn.execute(
                "INSERT INTO published.wahlen_source (release_id, ars, election_slug, source_id, core_source_id, "
                "role, publisher, title, official_url, sha256, retrieved_on, channel, result_status, reader, load_version) "
                "VALUES (%s, '999990000101', 'btw', %s, 'src', %s, 'P', 'T', 'https://example.invalid/x', %s, "
                "'2026-12-30', 'official', 'final', 'r 1', 1)",
                (rel, source_id, role, "a" * 64),
            )
            conn.execute(
                "INSERT INTO published.wahlen_check (release_id, ars, election_slug, source_id, "
                "name, passed, status, accepted) VALUES (%s, '999990000101', 'btw', %s, 'second_source', true, 'passed', false)",
                (rel, source_id),
            )
        conn.commit()

    db.downgrade(database_url, "0047")
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        rows = conn.execute("SELECT source_id FROM published.wahlen_check").fetchall()
    assert rows == [("main",)]
