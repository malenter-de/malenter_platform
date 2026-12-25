"""PostgreSQL system tests for migration 0027 and ``core.area*`` database constraints.

Every test uses the ``database_url`` fixture (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset) and runs against a fresh throwaway
PostgreSQL + PostGIS database.
"""

from __future__ import annotations

from datetime import date

import psycopg
import pytest

from malenter import db
from malenter.areas import (
    AREA_LEVEL_HIERARCHIES,
    build_local_key,
    build_unit_key,
    store_area,
    store_area_relation,
)

pytestmark = pytest.mark.system


@pytest.mark.timeout(30)
def test_core_area_levels_seeded_with_hierarchies(database_url: str) -> None:
    """Requirement 1: migration 0027 seeds every declared area level with its hierarchy."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            "SELECT code, hierarchy, description FROM core.area_level ORDER BY code"
        ).fetchall()
    seeded = {str(code): str(hierarchy) for code, hierarchy, _ in rows}
    assert seeded == AREA_LEVEL_HIERARCHIES
    assert all(isinstance(desc, str) and desc.strip().endswith(".") for _, _, desc in rows)


@pytest.mark.timeout(30)
def test_upgrade_0027_preserves_existing_municipality_rows(database_url: str) -> None:
    """Requirement 2a: existing core.area rows keep id, ars and values and gain key_scheme/key."""
    db.upgrade(database_url, "0026")
    with psycopg.connect(database_url) as conn:
        r1 = conn.execute(
            """
            INSERT INTO core.area (level, ars, name, valid_from, valid_to)
            VALUES ('municipality', '980010001001', 'Norddorf', NULL, NULL)
            RETURNING id
            """
        ).fetchone()
        r2 = conn.execute(
            """
            INSERT INTO core.area (level, ars, name, valid_from, valid_to)
            VALUES ('municipality', '990020002002', 'Suedstadt', '2020-01-01', '2024-12-31')
            RETURNING id
            """
        ).fetchone()
        conn.commit()
    assert r1 is not None and r2 is not None
    id1, id2 = int(r1[0]), int(r2[0])

    db.upgrade(database_url, "0027")
    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            """
            SELECT id, level, key_scheme, key, ars, name, valid_from, valid_to
            FROM core.area
            ORDER BY id ASC
            """
        ).fetchall()
    assert rows == [
        (id1, "municipality", "ars", "980010001001", "980010001001", "Norddorf", None, None),
        (
            id2,
            "municipality",
            "ars",
            "990020002002",
            "990020002002",
            "Suedstadt",
            date(2020, 1, 1),
            date(2024, 12, 31),
        ),
    ]


@pytest.mark.timeout(30)
def test_upgrade_0027_refuses_duplicate_ars_with_null_valid_from(database_url: str) -> None:
    """Requirement 2b: upgrade refuses with a sentence naming duplicate (ars, NULL) rows."""
    db.upgrade(database_url, "0026")
    with psycopg.connect(database_url) as conn:
        first = conn.execute(
            """
            INSERT INTO core.area (level, ars, name, valid_from)
            VALUES ('municipality', '980010001001', 'Norddorf A', NULL)
            RETURNING id
            """
        ).fetchone()
        second = conn.execute(
            """
            INSERT INTO core.area (level, ars, name, valid_from)
            VALUES ('municipality', '980010001001', 'Norddorf B', NULL)
            RETURNING id
            """
        ).fetchone()
        conn.commit()
    assert first is not None and second is not None
    id1, id2 = int(first[0]), int(second[0])

    with pytest.raises(
        Exception,
        match=rf"Cannot upgrade migration 0027.*980010001001.*{id1},{id2}",
    ):
        db.upgrade(database_url, "0027")

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0026",)
        cnt = conn.execute("SELECT count(*) FROM core.area WHERE ars = '980010001001'").fetchone()
        assert cnt == (2,)


@pytest.mark.timeout(30)
def test_upgrade_0027_refuses_short_ars_with_sentence(database_url: str) -> None:
    """Upgrade refuses an existing ARS shorter than 12 characters with a clear sentence."""
    db.upgrade(database_url, "0026")
    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            """
            INSERT INTO core.area (level, ars, name)
            VALUES ('municipality', '98055', 'Short ARS Town')
            RETURNING id
            """
        ).fetchone()
        conn.commit()
    assert row is not None
    short_id = int(row[0])

    with pytest.raises(
        Exception,
        match=rf"Cannot upgrade migration 0027.*shorter than 12 characters.*id={short_id}.*98055",
    ):
        db.upgrade(database_url, "0027")

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0026",)
        assert conn.execute("SELECT count(*) FROM core.area").fetchone() == (1,)


@pytest.mark.timeout(30)
def test_downgrade_0027_refuses_other_areas_or_relations_and_succeeds_for_municipalities(
    database_url: str,
) -> None:
    """Requirement 3: downgrade refuses non-municipalities/relations and succeeds on filled datasets."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        muni_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name)
            VALUES ('municipality', 'ars', '980010001001', '980010001001', 'Norddorf')
            RETURNING id
            """
        ).fetchone()
        assert muni_row is not None
        muni_id = int(muni_row[0])

        conn.execute(
            "INSERT INTO core.source (id, title, publisher, address) "
            "VALUES ('src', 'Source', 'Office', 'https://example.invalid/')"
        )
        doc_row = conn.execute(
            """
            INSERT INTO core.document
                (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at)
            VALUES
                ('src', 'budget_plan', 'Plan', 'https://example.invalid/p.pdf', 'p.pdf', %s, 100, now())
            RETURNING id
            """,
            ("a" * 64,),
        ).fetchone()
        assert doc_row is not None
        doc_id = int(doc_row[0])

        conn.execute(
            """
            INSERT INTO haushalt.load (document_id, area_id, plan_year, parser, parser_version)
            VALUES (%s, %s, 2026, 'budget_pdf', '0.2.0')
            """,
            (doc_id, muni_id),
        )
        conn.execute(
            """
            INSERT INTO bevoelkerung.population
                (area_id, reference_date, residents, document_id, loaded_at)
            VALUES (%s, '2025-12-31', 4200, %s, now())
            """,
            (muni_id, doc_id),
        )
        conn.execute(
            """
            INSERT INTO finanzstatistik.indicator
                (area_id, fiscal_year, indicator, value, unit, source_id, document_id, loaded_at)
            VALUES (%s, 2024, 'debt_core_total', 1000.00, 'EUR', 'src', %s, now())
            """,
            (muni_id, doc_id),
        )

        unit_k = build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
        with conn.cursor() as cur:
            pd_id = store_area(
                cur,
                level="polling_district",
                key_scheme="unit",
                key=unit_k,
                name="Wahlbezirk 1",
                valid_from=date(2025, 2, 23),
                valid_to=date(2025, 2, 23),
            )
            store_area_relation(
                cur,
                parent_id=muni_id,
                child_id=pd_id,
                hierarchy="administrative",
                valid_from=date(2025, 2, 23),
                valid_to=date(2025, 2, 23),
            )
        conn.commit()

    with pytest.raises(Exception, match=r"Cannot downgrade migration 0027.*core\.area_relation"):
        db.downgrade(database_url, "0026")

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM core.area_relation").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM core.area").fetchone() == (2,)
        conn.execute("DELETE FROM core.area_relation")
        conn.commit()

    with pytest.raises(Exception, match=r"Cannot downgrade migration 0027.*non-municipality"):
        db.downgrade(database_url, "0026")

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM core.area").fetchone() == (2,)
        conn.execute("DELETE FROM core.area WHERE id = %s", (pd_id,))
        conn.commit()

    db.downgrade(database_url, "0026")
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0026",)
        assert conn.execute("SELECT id, ars, name FROM core.area").fetchall() == [
            (muni_id, "980010001001", "Norddorf")
        ]
        assert conn.execute("SELECT area_id FROM haushalt.load").fetchall() == [(muni_id,)]
        assert conn.execute("SELECT area_id FROM bevoelkerung.population").fetchall() == [
            (muni_id,)
        ]
        assert conn.execute("SELECT area_id FROM finanzstatistik.indicator").fetchall() == [
            (muni_id,)
        ]

    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0027",)
        assert conn.execute(
            "SELECT id, level, key_scheme, key, ars, name FROM core.area"
        ).fetchall() == [
            (muni_id, "municipality", "ars", "980010001001", "980010001001", "Norddorf")
        ]
        assert conn.execute("SELECT count(*) FROM core.area_level").fetchone() == (12,)
        assert conn.execute("SELECT area_id FROM haushalt.load").fetchall() == [(muni_id,)]
        assert conn.execute("SELECT area_id FROM bevoelkerung.population").fetchall() == [
            (muni_id,)
        ]
        assert conn.execute("SELECT area_id FROM finanzstatistik.indicator").fetchall() == [
            (muni_id,)
        ]


@pytest.mark.timeout(30)
def test_core_area_database_constraints_enforced_by_postgres(database_url: str) -> None:
    """PostgreSQL enforces area uniqueness, ARS coupling, level rules, non-empty keys and ranges."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        muni_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from)
            VALUES ('municipality', 'ars', '980010001001', '980010001001', 'Norddorf', NULL)
            RETURNING id
            """
        ).fetchone()
        assert muni_row is not None
        muni_id = int(muni_row[0])

        # UNIQUE NULLS NOT DISTINCT rejects duplicate with valid_from IS NULL.
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute(
                """
                INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from)
                VALUES ('municipality', 'ars', '980010001001', '980010001001', 'Norddorf dup', NULL)
                """
            )

        # Distinct valid_from is accepted; duplicate non-null valid_from is rejected.
        conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from)
            VALUES ('municipality', 'ars', '980010001001', '980010001001', 'Norddorf 2025', '2025-01-01')
            """
        )
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute(
                """
                INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from)
                VALUES ('municipality', 'ars', '980010001001', '980010001001', 'Norddorf 2025 dup', '2025-01-01')
                """
            )

        # ars set iff key_scheme = 'ars' and equal to key; no 'ags' scheme; municipality requires ars.
        for sql_stmt in (
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('state', 'ars', '980000000000', NULL, 'Missing ARS')",
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('state', 'ars', '980000000000', '990000000000', 'Mismatched ARS')",
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('locality', 'local', '980010001001:village', '980010001001', 'Unexpected ARS')",
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('municipality', 'local', '980010001001:no-ars', NULL, 'No ARS Muni')",
            "INSERT INTO core.area (level, key_scheme, key, ars, name) "
            "VALUES ('locality', 'ags', '98001001', NULL, 'Disallowed AGS scheme')",
        ):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(sql_stmt)

        # Polling district, postal district, ward and constituencies must have no ars.
        for electoral_level in (
            "polling_district",
            "postal_district",
            "municipal_ward",
            "federal_constituency",
            "state_constituency",
            "district_constituency",
        ):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(
                    """
                    INSERT INTO core.area (level, key_scheme, key, ars, name)
                    VALUES (%s, 'ars', '980010001099', '980010001099', 'Electoral with ARS')
                    """,
                    (electoral_level,),
                )

        # Empty, space-only, tab-only and newline-only keys are all refused.
        for bad_key in ("", "   ", "\t", "\n"):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(
                    """
                    INSERT INTO core.area (level, key_scheme, key, ars, name)
                    VALUES ('locality', 'local', %s, NULL, 'Empty key')
                    """,
                    (bad_key,),
                )

        # valid_from > valid_to refused on core.area and core.area_relation; no self-parent;
        # no 'european' hierarchy; UNIQUE NULLS NOT DISTINCT on core.area_relation.
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                """
                INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from, valid_to)
                VALUES ('locality', 'local', %s, NULL, 'Inverted', '2025-05-02', '2025-05-01')
                """,
                (build_local_key("980010001001", "inverted"),),
            )
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                """
                INSERT INTO core.area_relation (parent_id, child_id, hierarchy)
                VALUES (%s, %s, 'administrative')
                """,
                (muni_id, muni_id),
            )
        loc_row = conn.execute(
            """
            INSERT INTO core.area (level, key_scheme, key, ars, name)
            VALUES ('locality', 'local', %s, NULL, 'Loc 1')
            RETURNING id
            """,
            (build_local_key("980010001001", "loc-1"),),
        ).fetchone()
        assert loc_row is not None
        loc_id = int(loc_row[0])
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                """
                INSERT INTO core.area_relation (parent_id, child_id, hierarchy, valid_from, valid_to)
                VALUES (%s, %s, 'administrative', '2025-05-02', '2025-05-01')
                """,
                (muni_id, loc_id),
            )
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                """
                INSERT INTO core.area_relation (parent_id, child_id, hierarchy)
                VALUES (%s, %s, 'european')
                """,
                (muni_id, loc_id),
            )
        conn.execute(
            """
            INSERT INTO core.area_relation (parent_id, child_id, hierarchy, valid_from)
            VALUES (%s, %s, 'administrative', NULL)
            """,
            (muni_id, loc_id),
        )
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute(
                """
                INSERT INTO core.area_relation (parent_id, child_id, hierarchy, valid_from)
                VALUES (%s, %s, 'administrative', NULL)
                """,
                (muni_id, loc_id),
            )
