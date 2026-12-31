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


@pytest.mark.timeout(60)
def test_upgrade_0049_splits_shared_local_parties_and_downgrades_when_unique(
    database_url: str,
) -> None:
    """In-place 0048 -> 0049 assigns local owners, splits shared keys, and downgrades when unique."""
    db.upgrade(database_url, "0048")
    with psycopg.connect(database_url) as conn:
        ids = _seed_two_municipalities_at_0048(conn)
        conn.commit()

    db.upgrade(database_url, "0049")

    with psycopg.connect(database_url) as conn:
        parties = conn.execute(
            """
            SELECT p.key, p.is_local, p.owner_area_id, pred.key, pred.owner_area_id
            FROM wahlen.party p
            LEFT JOIN wahlen.party pred ON pred.id = p.successor_of_id
            ORDER BY p.key, p.owner_area_id NULLS FIRST
            """
        ).fetchall()
        assert parties == [
            ("buergerliste", True, ids["a_id"], "buergerliste-alt", ids["a_id"]),
            ("buergerliste", True, ids["b_id"], "buergerliste-alt", ids["b_id"]),
            ("buergerliste-alt", True, ids["a_id"], None, None),
            ("buergerliste-alt", True, ids["b_id"], None, None),
            ("cdu", False, None, None, None),
            ("nur-a", True, ids["a_id"], "cdu", None),
        ]

        opt_parties = conn.execute(
            """
            SELECT o.id, o.municipality_id, pt.key, pt.is_local, pt.owner_area_id
            FROM wahlen.option o
            JOIN wahlen.party pt ON pt.id = o.party_id
            ORDER BY o.id
            """
        ).fetchall()
        assert opt_parties == [
            (ids["opt_a_cdu"], ids["a_id"], "cdu", False, None),
            (ids["opt_a_bl"], ids["a_id"], "buergerliste", True, ids["a_id"]),
            (ids["opt_a_nura"], ids["a_id"], "nur-a", True, ids["a_id"]),
            (ids["opt_b_cdu"], ids["b_id"], "cdu", False, None),
            (ids["opt_b_bl"], ids["b_id"], "buergerliste", True, ids["b_id"]),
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
        restored = conn.execute(
            "SELECT key, successor_of FROM wahlen.party ORDER BY key"
        ).fetchall()
        assert restored == [
            ("buergerliste", "buergerliste-alt"),
            ("buergerliste-alt", None),
            ("cdu", None),
            ("nur-a", "cdu"),
        ]
        assert conn.execute(
            "SELECT party_key FROM wahlen.option WHERE id = %s", (ids["opt_a_bl"],)
        ).fetchone() == ("buergerliste",)


@pytest.mark.timeout(60)
def test_downgrade_0049_stops_when_two_local_parties_share_a_key(database_url: str) -> None:
    """Downgrade stops and names colliding local party keys when two municipalities share one."""
    db.upgrade(database_url, "0049")
    with psycopg.connect(database_url) as conn:
        a_id = int(
            conn.execute(
                "INSERT INTO core.area (level, key_scheme, key, ars, name) "
                "VALUES ('municipality', 'ars', '999990000111', '999990000111', 'A') RETURNING id"
            ).fetchone()[0]  # type: ignore[index]
        )
        b_id = int(
            conn.execute(
                "INSERT INTO core.area (level, key_scheme, key, ars, name) "
                "VALUES ('municipality', 'ars', '999990000222', '999990000222', 'B') RETURNING id"
            ).fetchone()[0]  # type: ignore[index]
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
            "unowned_local_party",
            "local wahlen.party rows have no election to determine owner_area_id",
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
            ref_id = int(
                conn.execute(
                    "INSERT INTO wahlen.reference_load (election_kind, election_date, round, area_id, area_level, area_key, area_name_de, area_name_en, document_id, source_key, sha256, version, reader, result_status, is_current) "
                    "VALUES ('federal', '2025-02-23', 1, %s, 'country', '900000000000', 'Land', 'Country', %s, 'ref', %s, 1, 'r', 'final', true) RETURNING id",
                    (ids["a_id"], ids["doc_a"], "c" * 64),
                ).fetchone()[0]  # type: ignore[index]
            )
            conn.execute(
                "INSERT INTO wahlen.reference_vote (reference_load_id, contest_kind, contest_position, basis, option_position, printed_name, option_kind, votes) VALUES (%s, 'second_vote', 1, 'all', 1, 'CDU', 'list', 100)",
                (ref_id,),
            )
        elif defect == "national_continues_local":
            conn.execute("UPDATE wahlen.party SET successor_of = 'buergerliste' WHERE key = 'cdu'")
        elif defect == "unowned_local_party":
            conn.execute(
                "INSERT INTO wahlen.party (key, name, short_name, kind, evidence) VALUES ('orphan-local', 'Orphan', 'OR', 'voter_group', 'Unused.')"
            )
        conn.commit()

    with pytest.raises(Exception, match=expected_msg):
        db.upgrade(database_url, "0049")


@pytest.mark.timeout(60)
def test_database_refuses_cross_municipality_and_cross_load_rows_at_0049(
    database_url: str,
) -> None:
    """At head (0049), PostgreSQL itself refuses every cross-municipality, cross-load and empty row."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        a_id = int(
            conn.execute(
                "INSERT INTO core.area (level, key_scheme, key, ars, name) VALUES ('municipality', 'ars', '999990000301', '999990000301', 'Muni A') RETURNING id"
            ).fetchone()[0]
        )  # type: ignore[index]
        b_id = int(
            conn.execute(
                "INSERT INTO core.area (level, key_scheme, key, ars, name) VALUES ('municipality', 'ars', '999990000302', '999990000302', 'Muni B') RETURNING id"
            ).fetchone()[0]
        )  # type: ignore[index]
        pa_area = int(
            conn.execute(
                "INSERT INTO core.area (level, key_scheme, key, ars, name) VALUES ('locality', 'local', '999990000301:a', NULL, 'Place A') RETURNING id"
            ).fetchone()[0]
        )  # type: ignore[index]
        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) VALUES ('s49', 'S', 'P', 'https://example.invalid')"
        )
        doc_id = int(
            conn.execute(
                "INSERT INTO core.document (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at) VALUES ('s49', 'election_results', 'D', 'https://example.invalid/d', 'd.csv', %s, 10, now()) RETURNING id",
                ("d" * 64,),
            ).fetchone()[0]
        )  # type: ignore[index]

        nat_id = int(
            conn.execute(
                "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, evidence) VALUES (NULL, false, 'cdu', 'CDU', 'CDU', 'party', 'Nat.') RETURNING id"
            ).fetchone()[0]
        )  # type: ignore[index]
        loc_a = int(
            conn.execute(
                "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, evidence) VALUES (%s, true, 'bl', 'BL A', 'BLA', 'voter_group', 'A.') RETURNING id",
                (a_id,),
            ).fetchone()[0]
        )  # type: ignore[index]
        loc_b = int(
            conn.execute(
                "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, evidence) VALUES (%s, true, 'bl', 'BL B', 'BLB', 'voter_group', 'B.') RETURNING id",
                (b_id,),
            ).fetchone()[0]
        )  # type: ignore[index]

        # Local party of A may continue nationwide party or local party of A; never local of B; national never continues local.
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
            (None, False, "bad4", loc_a, True, a_id),
            (None, False, "bad5", loc_a, False, None),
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

        el_a = int(
            conn.execute(
                "INSERT INTO wahlen.election (slug, kind, election_date, round, area_id, title, title_en, coverage) VALUES ('e1', 'municipal_council', '2021-09-12', 1, %s, 'A', 'A', 'districts') RETURNING id",
                (a_id,),
            ).fetchone()[0]
        )  # type: ignore[index]
        el_b = int(
            conn.execute(
                "INSERT INTO wahlen.election (slug, kind, election_date, round, area_id, title, title_en, coverage) VALUES ('e1', 'municipal_council', '2021-09-12', 1, %s, 'B', 'B', 'districts') RETURNING id",
                (b_id,),
            ).fetchone()[0]
        )  # type: ignore[index]
        # Election cannot run after an election of another municipality.
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "UPDATE wahlen.election SET runs_after_id = %s WHERE id = %s", (el_a, el_b)
            )

        load_sql = (
            "INSERT INTO wahlen.load (election_id, municipality_id, document_id, source_key, version, reader, role, result_status, channel, is_current) "
            "VALUES (%s, %s, %s, %s, 1, 'r', 'primary', 'final', 'official', true) RETURNING id"
        )
        load_a = _id(conn, load_sql, (el_a, a_id, doc_id, "sa"))
        load_b = _id(conn, load_sql, (el_b, b_id, doc_id, "sb"))
        con_sql = "INSERT INTO wahlen.contest (load_id, municipality_id, kind, position, leads) VALUES (%s, %s, 'single', 1, true) RETURNING id"
        con_a = _id(conn, con_sql, (load_a, a_id))
        con_b = _id(conn, con_sql, (load_b, b_id))

        # Option of A refuses local party of B under every combination of scope fields.
        for bad_opt in ((loc_b, True, b_id), (loc_b, True, a_id), (loc_b, False, None)):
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
