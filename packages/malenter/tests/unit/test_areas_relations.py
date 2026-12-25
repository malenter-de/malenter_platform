"""Unit tests for ``malenter.areas.store_area_relation`` hierarchy, election and cycle guards."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from malenter.areas import (
    AREA_LEVEL_HIERARCHIES,
    AreaError,
    build_constituency_key,
    build_local_key,
    build_unit_key,
    store_area,
    store_area_relation,
)

pytestmark = pytest.mark.unit


def test_store_area_relation_enforces_hierarchy_rules_locks_reentry_and_cycle_guard(
    make_area_db: Any,
) -> None:
    """Hierarchy pairs, advisory lock order, non-overlapping re-entry and three-area cycle guard."""
    db = make_area_db()
    cur: Any = db.cursor()
    assert len(AREA_LEVEL_HIERARCHIES) == 12

    country = store_area(
        cur, level="country", key_scheme="ars", key="000000000000", name="Musterland"
    )
    state = store_area(cur, level="state", key_scheme="ars", key="980000000000", name="Nordland")
    district = store_area(
        cur, level="district", key_scheme="ars", key="980010000000", name="Kreis Nord"
    )
    muni_a = store_area(
        cur, level="municipality", key_scheme="ars", key="980010001001", name="Norddorf"
    )
    d1 = store_area(
        cur,
        level="polling_district",
        key_scheme="unit",
        key=build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1"),
        name="Bezirk 1",
    )
    fed_c1 = store_area(
        cur,
        level="federal_constituency",
        key_scheme="constituency",
        key=build_constituency_key("000000000000", "bundestagswahl-2025", "201"),
        name="Bundestagswahlkreis 201",
    )
    fed_c2 = store_area(
        cur,
        level="federal_constituency",
        key_scheme="constituency",
        key=build_constituency_key("000000000000", "bundestagswahl-2025", "202"),
        name="Bundestagswahlkreis 202",
    )
    state_c = store_area(
        cur,
        level="state_constituency",
        key_scheme="constituency",
        key=build_constituency_key("980000000000", "landtagswahl-2025", "7"),
        name="Landtagswahlkreis 7",
    )

    with pytest.raises(AreaError, match=r"Unknown relation hierarchy 'european'"):
        store_area_relation(cur, parent_id=country, child_id=state, hierarchy="european")
    with pytest.raises(AreaError, match=r"Hierarchy 'federal' does not allow"):
        store_area_relation(cur, parent_id=country, child_id=state, hierarchy="federal")
    with pytest.raises(AreaError, match=r"Hierarchy 'federal' does not allow.*state_constituency"):
        store_area_relation(cur, parent_id=state_c, child_id=muni_a, hierarchy="federal")
    with pytest.raises(AreaError, match=r"does not allow"):
        store_area_relation(cur, parent_id=d1, child_id=muni_a, hierarchy="administrative")
    with pytest.raises(AreaError, match=r"cannot be its own parent"):
        store_area_relation(cur, parent_id=muni_a, child_id=muni_a, hierarchy="administrative")

    # An administrative parent may carry any child kind, and advisory lock precedes relation reads.
    db.events.clear()
    store_area_relation(cur, parent_id=district, child_id=d1, hierarchy="administrative")
    lock_idx = next((i for i, e in enumerate(db.events) if e[0] == "lock"), None)
    rel_sql_idx = next(
        (i for i, e in enumerate(db.events) if e[0] == "sql" and "FROM core.area_relation" in e[1]),
        None,
    )
    assert lock_idx is not None and rel_sql_idx is not None and lock_idx < rel_sql_idx

    # A municipality may return to an earlier constituency after a non-overlapping break.
    store_area_relation(
        cur,
        parent_id=fed_c1,
        child_id=muni_a,
        hierarchy="federal",
        valid_from=date(2013, 1, 1),
        valid_to=date(2017, 12, 31),
    )
    with pytest.raises(AreaError, match=r"already has.*overlapping"):
        store_area_relation(
            cur,
            parent_id=fed_c2,
            child_id=muni_a,
            hierarchy="federal",
            valid_from=date(2017, 12, 31),
            valid_to=date(2024, 12, 31),
        )
    store_area_relation(
        cur,
        parent_id=fed_c2,
        child_id=muni_a,
        hierarchy="federal",
        valid_from=date(2018, 1, 1),
        valid_to=date(2024, 12, 31),
    )
    store_area_relation(
        cur,
        parent_id=fed_c1,
        child_id=muni_a,
        hierarchy="federal",
        valid_from=date(2025, 1, 1),
        valid_to=None,
    )

    # Three-area circle (loc_a -> loc_b -> loc_c -> loc_a) is refused regardless of validity.
    loc_a = store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=build_local_key("980010001001", "loc-a"),
        name="Loc A",
    )
    loc_b = store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=build_local_key("980010001001", "loc-b"),
        name="Loc B",
    )
    loc_c = store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=build_local_key("980010001001", "loc-c"),
        name="Loc C",
    )
    store_area_relation(
        cur,
        parent_id=loc_a,
        child_id=loc_b,
        hierarchy="administrative",
        valid_from=date(2000, 1, 1),
        valid_to=date(2010, 12, 31),
    )
    store_area_relation(
        cur,
        parent_id=loc_b,
        child_id=loc_c,
        hierarchy="administrative",
        valid_from=date(2000, 1, 1),
        valid_to=date(2010, 12, 31),
    )
    with pytest.raises(AreaError, match=r"would form a cycle:"):
        store_area_relation(
            cur,
            parent_id=loc_c,
            child_id=loc_a,
            hierarchy="administrative",
            valid_from=date(2011, 1, 1),
            valid_to=None,
        )


def test_store_area_relation_refuses_mismatched_elections_and_allows_municipalities(
    make_area_db: Any,
) -> None:
    """When parent and child both carry an election slug in their key, differing slugs are refused."""
    db = make_area_db()
    cur: Any = db.cursor()

    muni = store_area(
        cur, level="municipality", key_scheme="ars", key="980010001001", name="Norddorf"
    )
    fed_2021 = store_area(
        cur,
        level="federal_constituency",
        key_scheme="constituency",
        key=build_constituency_key("000000000000", "bundestagswahl-2021", "9"),
        name="Wahlkreis 9 (2021)",
    )
    unit_fed_2025 = store_area(
        cur,
        level="polling_district",
        key_scheme="unit",
        key=build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1"),
        name="Bezirk 1 (BTW 2025)",
    )
    unit_state_2022 = store_area(
        cur,
        level="polling_district",
        key_scheme="unit",
        key=build_unit_key("980010001001", "landtagswahl-2022", "polling", "1"),
        name="Bezirk 1 (LTW 2022)",
    )
    unit_fed_2021 = store_area(
        cur,
        level="polling_district",
        key_scheme="unit",
        key=build_unit_key("980010001001", "bundestagswahl-2021", "polling", "1"),
        name="Bezirk 1 (BTW 2021)",
    )

    with pytest.raises(AreaError, match=r"bundestagswahl-2021.*bundestagswahl-2025"):
        store_area_relation(cur, parent_id=fed_2021, child_id=unit_fed_2025, hierarchy="federal")

    with pytest.raises(AreaError, match=r"bundestagswahl-2021.*landtagswahl-2022"):
        store_area_relation(cur, parent_id=fed_2021, child_id=unit_state_2022, hierarchy="federal")

    # Matching election succeeds, and a municipality (carrying no election) is unaffected.
    store_area_relation(cur, parent_id=fed_2021, child_id=unit_fed_2021, hierarchy="federal")
    store_area_relation(cur, parent_id=fed_2021, child_id=muni, hierarchy="federal")
