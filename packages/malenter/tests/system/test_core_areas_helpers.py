"""PostgreSQL system tests for ``malenter.areas`` helpers and multi-state electoral topology.

Every test uses the ``database_url`` fixture (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset) and runs against a fresh throwaway
PostgreSQL + PostGIS database.
"""

from __future__ import annotations

import threading
import time
from datetime import date

import psycopg
import pytest

from malenter import db
from malenter.areas import (
    AreaError,
    build_constituency_key,
    build_local_key,
    build_unit_key,
    find_area,
    store_area,
    store_area_relation,
    store_area_with_parent,
)
from malenter.instance import AreaConfig
from malenter.load import ensure_area

pytestmark = pytest.mark.system


@pytest.mark.timeout(30)
def test_area_helpers_and_relation_guards_under_loader_role(database_url: str) -> None:
    """Area lookup, transactional storage and relation guards work under ``malenter_loader``."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()

        with conn.cursor() as cur:
            muni_id = ensure_area(
                cur, AreaConfig(ars="980010001001", name="Norddorf", level="municipality")
            )
            assert (
                ensure_area(
                    cur, AreaConfig(ars="980010001001", name="Norddorf", level="municipality")
                )
                == muni_id
            )
            district_id = store_area(
                cur, level="district", key_scheme="ars", key="980010000000", name="Kreis Nord"
            )
        conn.commit()

        day = date(2025, 2, 23)
        unit_k = build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
        pd_id = store_area_with_parent(
            conn,
            level="polling_district",
            key_scheme="unit",
            key=unit_k,
            name="Wahlbezirk 1",
            parent_id=muni_id,
            hierarchy="administrative",
            valid_from=day,
            valid_to=day,
        )
        assert (
            store_area_with_parent(
                conn,
                level="polling_district",
                key_scheme="unit",
                key=unit_k,
                name="Wahlbezirk 1",
                parent_id=muni_id,
                hierarchy="administrative",
                valid_from=day,
                valid_to=day,
            )
            == pd_id
        )

        # Known key with another name raises an error naming both.
        with pytest.raises(AreaError, match=r"Wahlbezirk 1.*Wahlbezirk Neu"):
            store_area_with_parent(
                conn,
                level="polling_district",
                key_scheme="unit",
                key=unit_k,
                name="Wahlbezirk Neu",
                parent_id=muni_id,
                hierarchy="administrative",
                valid_from=day,
                valid_to=day,
            )

        # Known key with another level raises an error naming both.
        loc_k = build_local_key("980010001001", "ortsteil-nord")
        store_area_with_parent(
            conn,
            level="locality",
            key_scheme="local",
            key=loc_k,
            name="Ortsteil Nord",
            parent_id=muni_id,
            hierarchy="administrative",
        )
        with pytest.raises(AreaError, match=r"locality.*amt"):
            store_area_with_parent(
                conn,
                level="amt",
                key_scheme="local",
                key=loc_k,
                name="Ortsteil Nord",
                parent_id=district_id,
                hierarchy="administrative",
            )

        # Relation failure rolls back the area insert in the same transaction.
        bad_k = build_constituency_key("980000000000", "landtagswahl-2025", "14")
        with pytest.raises(AreaError, match=r"Hierarchy 'federal' does not allow"):
            store_area_with_parent(
                conn,
                level="state_constituency",
                key_scheme="constituency",
                key=bad_k,
                name="Landtagswahlkreis 14",
                parent_id=muni_id,
                hierarchy="federal",
            )
        with conn.cursor() as cur:
            assert find_area(cur, key_scheme="constituency", key=bad_k) is None

            # Constituency in another election's hierarchy is refused.
            state_c = store_area(
                cur,
                level="state_constituency",
                key_scheme="constituency",
                key=bad_k,
                name="Landtagswahlkreis 14",
            )
            with pytest.raises(AreaError, match=r"Hierarchy 'federal' does not allow"):
                store_area_relation(cur, parent_id=state_c, child_id=muni_id, hierarchy="federal")

            # Second parent on common day is refused; returning to an earlier parent after a break succeeds.
            fc1 = store_area(
                cur,
                level="federal_constituency",
                key_scheme="constituency",
                key=build_constituency_key("000000000000", "bundestagswahl-2025", "201"),
                name="Bundestagswahlkreis 201",
            )
            fc2 = store_area(
                cur,
                level="federal_constituency",
                key_scheme="constituency",
                key=build_constituency_key("000000000000", "bundestagswahl-2025", "202"),
                name="Bundestagswahlkreis 202",
            )
            store_area_relation(
                cur,
                parent_id=fc1,
                child_id=muni_id,
                hierarchy="federal",
                valid_from=date(2013, 1, 1),
                valid_to=date(2017, 12, 31),
            )
            with pytest.raises(AreaError, match=r"already has.*overlapping"):
                store_area_relation(
                    cur,
                    parent_id=fc2,
                    child_id=muni_id,
                    hierarchy="federal",
                    valid_from=date(2017, 12, 31),
                    valid_to=date(2024, 12, 31),
                )
            store_area_relation(
                cur,
                parent_id=fc2,
                child_id=muni_id,
                hierarchy="federal",
                valid_from=date(2018, 1, 1),
                valid_to=date(2024, 12, 31),
            )
            store_area_relation(
                cur,
                parent_id=fc1,
                child_id=muni_id,
                hierarchy="federal",
                valid_from=date(2025, 1, 1),
                valid_to=None,
            )

            # Overlapping periods for one (key_scheme, key) are refused with both periods named.
            sued_k = build_local_key("980010001001", "ortsteil-sued")
            store_area(
                cur,
                level="locality",
                key_scheme="local",
                key=sued_k,
                name="Ortsteil Süd",
                valid_from=date(2020, 1, 1),
                valid_to=date(2024, 12, 31),
            )
            with pytest.raises(AreaError, match=r"2020-01-01\.\.2024-12-31.*2024-12-31\.\.open"):
                store_area(
                    cur,
                    level="locality",
                    key_scheme="local",
                    key=sued_k,
                    name="Ortsteil Süd",
                    valid_from=date(2024, 12, 31),
                )

            # Electoral parent and child from differing elections are refused with both named.
            old_poll = store_area(
                cur,
                level="polling_district",
                key_scheme="unit",
                key=build_unit_key("980010001001", "bundestagswahl-2021", "polling", "001"),
                name="Wahlbezirk 001 (2021)",
            )
            with pytest.raises(AreaError, match=r"bundestagswahl-2025.*bundestagswahl-2021"):
                store_area_relation(cur, parent_id=fc1, child_id=old_poll, hierarchy="federal")

            # Three-area circle (loc_a -> loc_b -> loc_c -> loc_a) is refused.
            loc_a = store_area(
                cur,
                level="locality",
                key_scheme="local",
                key=build_local_key("980010001001", "loc-a"),
                name="A",
            )
            loc_b = store_area(
                cur,
                level="locality",
                key_scheme="local",
                key=build_local_key("980010001001", "loc-b"),
                name="B",
            )
            loc_c = store_area(
                cur,
                level="locality",
                key_scheme="local",
                key=build_local_key("980010001001", "loc-c"),
                name="C",
            )
            store_area_relation(cur, parent_id=loc_a, child_id=loc_b, hierarchy="administrative")
            store_area_relation(cur, parent_id=loc_b, child_id=loc_c, hierarchy="administrative")
            with pytest.raises(AreaError, match=r"would form a cycle:"):
                store_area_relation(
                    cur, parent_id=loc_c, child_id=loc_a, hierarchy="administrative"
                )


@pytest.mark.timeout(30)
def test_concurrent_second_parent_relations_are_serialized(database_url: str) -> None:
    """Two concurrent transactions adding conflicting parents block on the advisory lock and fail cleanly."""
    db.upgrade(database_url, "head")
    with psycopg.connect(database_url) as setup_conn:
        setup_conn.execute("SET ROLE malenter_loader")
        setup_conn.commit()
        with setup_conn.cursor() as cur:
            muni_id = store_area(
                cur, level="municipality", key_scheme="ars", key="980010001001", name="Norddorf"
            )
            fc1 = store_area(
                cur,
                level="federal_constituency",
                key_scheme="constituency",
                key=build_constituency_key("000000000000", "bundestagswahl-2025", "201"),
                name="Wahlkreis 201",
            )
            fc2 = store_area(
                cur,
                level="federal_constituency",
                key_scheme="constituency",
                key=build_constituency_key("000000000000", "bundestagswahl-2025", "202"),
                name="Wahlkreis 202",
            )
        setup_conn.commit()

    day = date(2025, 2, 23)
    worker_pid_ready = threading.Event()
    worker_pid: list[int] = []
    worker_error: list[BaseException] = []

    def _second_writer() -> None:
        with psycopg.connect(database_url) as conn2:
            conn2.execute("SET ROLE malenter_loader")
            conn2.commit()
            worker_pid.append(conn2.info.backend_pid)
            worker_pid_ready.set()
            try:
                with conn2.transaction(), conn2.cursor() as cur2:
                    store_area_relation(
                        cur2,
                        parent_id=fc2,
                        child_id=muni_id,
                        hierarchy="federal",
                        valid_from=day,
                        valid_to=day,
                    )
            except BaseException as exc:
                worker_error.append(exc)

    with psycopg.connect(database_url) as conn1:
        conn1.execute("SET ROLE malenter_loader")
        conn1.commit()
        with conn1.cursor() as cur1:
            store_area_relation(
                cur1,
                parent_id=fc1,
                child_id=muni_id,
                hierarchy="federal",
                valid_from=day,
                valid_to=day,
            )
        t = threading.Thread(target=_second_writer)
        t.start()
        assert worker_pid_ready.wait(timeout=5)

        saw_advisory_wait = False
        deadline = time.monotonic() + 5.0
        with psycopg.connect(database_url, autocommit=True) as obs_conn:
            while time.monotonic() < deadline:
                wait_row = obs_conn.execute(
                    """
                    SELECT wait_event_type, wait_event
                    FROM pg_stat_activity
                    WHERE pid = %s
                    """,
                    (worker_pid[0],),
                ).fetchone()
                if wait_row == ("Lock", "advisory"):
                    saw_advisory_wait = True
                    break
                time.sleep(0.05)

        conn1.commit()
        t.join(timeout=10)
        assert not t.is_alive()

    assert saw_advisory_wait, "worker never blocked on the advisory lock in pg_stat_activity"
    assert len(worker_error) == 1
    assert isinstance(worker_error[0], AreaError)
    assert "already has" in str(worker_error[0])


@pytest.mark.timeout(30)
def test_two_states_invented_municipalities_electoral_topology(database_url: str) -> None:
    """Two states' municipalities, duplicate numbers, split constituencies and shared postal district."""
    db.upgrade(database_url, "head")
    day_2025 = date(2025, 2, 23)
    day_1987 = date(1987, 1, 25)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()

        with conn.cursor() as cur:
            amt_98 = store_area(
                cur, level="amt", key_scheme="ars", key="980010001000", name="Amt Nordsee"
            )
            m1 = store_area(
                cur, level="municipality", key_scheme="ars", key="980010001001", name="Norddorf"
            )
            m1b = store_area(
                cur, level="municipality", key_scheme="ars", key="980010001002", name="Ostfeld"
            )
            store_area_relation(cur, parent_id=amt_98, child_id=m1, hierarchy="administrative")
            store_area_relation(cur, parent_id=amt_98, child_id=m1b, hierarchy="administrative")

            m2 = store_area(
                cur, level="municipality", key_scheme="ars", key="990020002002", name="Suedstadt"
            )
            const_w_k = build_constituency_key("990000000000", "bundestagswahl-2025", "201")
            const_e_k = build_constituency_key("990000000000", "bundestagswahl-2025", "202")
            const_w = store_area(
                cur,
                level="federal_constituency",
                key_scheme="constituency",
                key=const_w_k,
                name="Wahlkreis Suedland-West",
                valid_from=day_2025,
                valid_to=day_2025,
            )
            const_e = store_area(
                cur,
                level="federal_constituency",
                key_scheme="constituency",
                key=const_e_k,
                name="Wahlkreis Suedland-Ost",
                valid_from=day_2025,
                valid_to=day_2025,
            )
        conn.commit()

        # 1. Both municipalities of two states have polling district 1.
        m1_d1_k = build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
        m2_d1_k = build_unit_key("990020002002", "bundestagswahl-2025", "polling", "1")
        m1_d1 = store_area_with_parent(
            conn,
            level="polling_district",
            key_scheme="unit",
            key=m1_d1_k,
            name="Norddorf Bezirk 1",
            parent_id=m1,
            hierarchy="administrative",
            valid_from=day_2025,
            valid_to=day_2025,
        )
        m2_d1 = store_area_with_parent(
            conn,
            level="polling_district",
            key_scheme="unit",
            key=m2_d1_k,
            name="Suedstadt Bezirk 1",
            parent_id=m2,
            hierarchy="administrative",
            valid_from=day_2025,
            valid_to=day_2025,
        )

        # 2. One file prints a number twice (100000 for two polling districts in M2).
        dup_a_k = build_unit_key("990020002002", "bundestagswahl-1987", "polling", "100000")
        dup_b_k = build_unit_key(
            "990020002002", "bundestagswahl-1987", "polling", "100000", occurrence=2
        )
        dup_a = store_area_with_parent(
            conn,
            level="polling_district",
            key_scheme="unit",
            key=dup_a_k,
            name="Suedstadt 1987 Bezirk 1",
            parent_id=m2,
            hierarchy="administrative",
            valid_from=day_1987,
            valid_to=day_1987,
        )
        dup_b = store_area_with_parent(
            conn,
            level="polling_district",
            key_scheme="unit",
            key=dup_b_k,
            name="Suedstadt 1987 Bezirk 10",
            parent_id=m2,
            hierarchy="administrative",
            valid_from=day_1987,
            valid_to=day_1987,
        )

        # 3. A polling and a postal district share a number (000001 in M2).
        shared_no_poll_k = build_unit_key(
            "990020002002", "bundestagswahl-2025", "polling", "000001"
        )
        shared_no_post_k = build_unit_key("990020002002", "bundestagswahl-2025", "postal", "000001")
        m2_poll_000001 = store_area_with_parent(
            conn,
            level="polling_district",
            key_scheme="unit",
            key=shared_no_poll_k,
            name="Suedstadt Urne 000001",
            parent_id=m2,
            hierarchy="administrative",
            valid_from=day_2025,
            valid_to=day_2025,
        )
        m2_post_000001 = store_area_with_parent(
            conn,
            level="postal_district",
            key_scheme="unit",
            key=shared_no_post_k,
            name="Suedstadt Briefwahl 000001",
            parent_id=m2,
            hierarchy="administrative",
            valid_from=day_2025,
            valid_to=day_2025,
        )

        # 4. M2 is cut by two constituencies: each polling district hangs on its constituency.
        with conn.cursor() as cur:
            store_area_relation(
                cur,
                parent_id=const_w,
                child_id=m2_d1,
                hierarchy="federal",
                valid_from=day_2025,
                valid_to=day_2025,
            )
            store_area_relation(
                cur,
                parent_id=const_e,
                child_id=m2_poll_000001,
                hierarchy="federal",
                valid_from=day_2025,
                valid_to=day_2025,
            )
        conn.commit()

        # 5. A postal district serves two municipalities (M1 and M1b) via their shared Amt.
        shared_postal_k = build_unit_key("980010001000", "bundestagswahl-2025", "postal", "901")
        shared_postal = store_area_with_parent(
            conn,
            level="postal_district",
            key_scheme="unit",
            key=shared_postal_k,
            name="Briefwahlbezirk Amt Nordsee 901",
            parent_id=amt_98,
            hierarchy="administrative",
            valid_from=day_2025,
            valid_to=day_2025,
        )

        with conn.cursor() as cur:
            for key_scheme, key, on_day, expected_id in (
                ("unit", m1_d1_k, day_2025, m1_d1),
                ("unit", m2_d1_k, day_2025, m2_d1),
                ("unit", dup_a_k, day_1987, dup_a),
                ("unit", dup_b_k, day_1987, dup_b),
                ("unit", shared_no_poll_k, day_2025, m2_poll_000001),
                ("unit", shared_no_post_k, day_2025, m2_post_000001),
                ("unit", shared_postal_k, day_2025, shared_postal),
                ("constituency", const_w_k, day_2025, const_w),
                ("constituency", const_e_k, day_2025, const_e),
            ):
                found = find_area(cur, key_scheme=key_scheme, key=key, on_date=on_day)
                assert found is not None and found.id == expected_id
            assert find_area(cur, key_scheme="unit", key=m1_d1_k, on_date=date(2025, 2, 24)) is None

            direct_joined = cur.execute(
                """
                SELECT child.id, muni.ars
                FROM core.area child
                JOIN core.area_relation rel
                  ON rel.child_id = child.id AND rel.hierarchy = 'administrative'
                JOIN core.area muni
                  ON muni.id = rel.parent_id AND muni.level = 'municipality'
                WHERE child.id = ANY(%s)
                ORDER BY child.id
                """,
                ([m1_d1, m2_d1, dup_a, dup_b, m2_poll_000001, m2_post_000001],),
            ).fetchall()
            assert dict(direct_joined) == {
                m1_d1: "980010001001",
                m2_d1: "990020002002",
                dup_a: "990020002002",
                dup_b: "990020002002",
                m2_poll_000001: "990020002002",
                m2_post_000001: "990020002002",
            }

            m2_constituencies = cur.execute(
                """
                SELECT DISTINCT fc.key
                FROM core.area muni
                JOIN core.area_relation r_adm
                  ON r_adm.parent_id = muni.id AND r_adm.hierarchy = 'administrative'
                JOIN core.area_relation r_fed
                  ON r_fed.child_id = r_adm.child_id AND r_fed.hierarchy = 'federal'
                JOIN core.area fc
                  ON fc.id = r_fed.parent_id AND fc.level = 'federal_constituency'
                WHERE muni.ars = '990020002002'
                ORDER BY fc.key
                """
            ).fetchall()
            assert [row[0] for row in m2_constituencies] == sorted([const_w_k, const_e_k])

            served_municipalities = cur.execute(
                """
                SELECT muni.ars
                FROM core.area postal
                JOIN core.area_relation r_postal
                  ON r_postal.child_id = postal.id AND r_postal.hierarchy = 'administrative'
                JOIN core.area_relation r_muni
                  ON r_muni.parent_id = r_postal.parent_id AND r_muni.hierarchy = 'administrative'
                JOIN core.area muni
                  ON muni.id = r_muni.child_id AND muni.level = 'municipality'
                WHERE postal.id = %s
                ORDER BY muni.ars
                """,
                (shared_postal,),
            ).fetchall()
            assert [row[0] for row in served_municipalities] == [
                "980010001001",
                "980010001002",
            ]
