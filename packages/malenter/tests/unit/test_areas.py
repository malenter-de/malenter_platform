"""Unit tests for ``malenter.areas`` key builders, area storage and lookup."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from malenter.areas import (
    AreaError,
    AreaRecord,
    build_constituency_key,
    build_local_key,
    build_unit_key,
    find_area,
    store_area,
    store_area_with_parent,
)
from malenter.instance import AreaConfig
from malenter.load import ensure_area

pytestmark = pytest.mark.unit


def test_composed_key_builders_build_canonical_keys_and_refuse_invalid_parts() -> None:
    """Unit, constituency and local key builders format canonical keys and refuse bad parts."""
    assert (
        build_constituency_key("980000000000", "landtagswahl-2025", "17")
        == "980000000000:landtagswahl-2025:17"
    )
    assert (
        build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
        == "980010001001:bundestagswahl-2025:polling:1"
    )
    assert (
        build_unit_key("990020002002", "bundestagswahl-1987", "polling", "100000", occurrence=2)
        == "990020002002:bundestagswahl-1987:polling:100000:2"
    )
    assert (
        build_unit_key("980010001000", "bundestagswahl-2025", "postal", "901")
        == "980010001000:bundestagswahl-2025:postal:901"
    )
    assert build_local_key("980010001001", "ortsteil-nord") == "980010001001:ortsteil-nord"

    for bad_args in (
        ("", "bundestagswahl-2025", "9"),
        ("98000000000", "bundestagswahl-2025", "9"),
        ("98:000000000", "bundestagswahl-2025", "9"),
        ("980000000000", "", "9"),
        ("980000000000", "btw:25", "9"),
        ("980000000000", "bundestagswahl-2025", ""),
        ("980000000000", "bundestagswahl-2025", "9:1"),
    ):
        with pytest.raises(AreaError, match=r"\.$"):
            build_constituency_key(*bad_args)

    for bad_kwargs in (
        {"ars": "", "election": "btw25", "kind": "polling", "number": "1"},
        {"ars": "980010001001", "election": "btw:25", "kind": "polling", "number": "1"},
        {"ars": "980010001001", "election": "btw25", "kind": "polling_district", "number": "1"},
        {"ars": "980010001001", "election": "btw25", "kind": "polling", "number": ""},
        {"ars": "980010001001", "election": "btw25", "kind": "polling", "number": "1:2"},
        {
            "ars": "980010001001",
            "election": "btw25",
            "kind": "polling",
            "number": "1",
            "occurrence": 1,
        },
        {
            "ars": "980010001001",
            "election": "btw25",
            "kind": "polling",
            "number": "1",
            "occurrence": 0,
        },
    ):
        with pytest.raises(AreaError, match=r"\.$"):
            build_unit_key(**bad_kwargs)

    for bad_local in (
        ("", "village"),
        ("98001", "village"),
        ("980010001001", ""),
        ("980010001001", "a:b"),
    ):
        with pytest.raises(AreaError, match=r"\.$"):
            build_local_key(*bad_local)


def test_store_area_validates_composed_key_shapes_and_level_agreement(
    make_area_db: Any,
) -> None:
    """``store_area`` refuses malformed composed keys and polling/postal level mismatches."""
    db = make_area_db()
    cur: Any = db.cursor()

    with pytest.raises(AreaError, match=r"\.$"):
        store_area(cur, level="polling_district", key_scheme="unit", key="1", name="Bad unit")

    polling_k = build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
    with pytest.raises(AreaError, match=r"\.$"):
        store_area(
            cur,
            level="postal_district",
            key_scheme="unit",
            key=polling_k,
            name="Mismatched level",
        )

    with pytest.raises(AreaError, match=r"\.$"):
        store_area(
            cur,
            level="federal_constituency",
            key_scheme="constituency",
            key="17",
            name="Bad constituency",
        )

    with pytest.raises(AreaError, match=r"\.$"):
        store_area(
            cur,
            level="locality",
            key_scheme="local",
            key="ortsteil-nord",
            name="Missing ARS prefix",
        )


def test_store_area_locks_scheme_and_key_before_reading(make_area_db: Any) -> None:
    """``store_area`` takes an advisory lock on scheme and key before querying ``core.area``."""
    db = make_area_db()
    cur: Any = db.cursor()
    loc_k = build_local_key("980010001001", "ortsteil-nord")

    db.events.clear()
    store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=loc_k,
        name="Ortsteil Nord",
        valid_from=date(2020, 1, 1),
        valid_to=date(2024, 12, 31),
    )
    lock_idx = next((i for i, e in enumerate(db.events) if e[0] == "lock"), None)
    select_idx = next(
        (i for i, e in enumerate(db.events) if e[0] == "sql" and "FROM core.area" in e[1]),
        None,
    )
    assert lock_idx is not None and select_idx is not None and lock_idx < select_idx


def test_store_area_refuses_another_level_for_a_known_key(make_area_db: Any) -> None:
    """A key keeps its level in every period; only its name may change."""
    db = make_area_db()
    cur: Any = db.cursor()
    loc_k = build_local_key("980010001001", "ortsteil-nord")
    store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=loc_k,
        name="Ortsteil Nord",
        valid_from=date(2000, 1, 1),
        valid_to=date(2010, 12, 31),
    )
    with pytest.raises(AreaError, match=r"'locality'.*'amt'"):
        store_area(
            cur,
            level="amt",
            key_scheme="local",
            key=loc_k,
            name="Ortsteil Nord",
            valid_from=date(2011, 1, 1),
        )
    assert db.area_count() == 1


def test_store_area_refuses_overlapping_periods_for_one_key(make_area_db: Any) -> None:
    """Two rows of one scheme and key never share a day; ``store_area`` names both periods."""
    db = make_area_db()
    cur: Any = db.cursor()
    loc_k = build_local_key("980010001001", "ortsteil-nord")
    first_id = store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=loc_k,
        name="Ortsteil Nord",
        valid_from=date(2020, 1, 1),
        valid_to=date(2024, 12, 31),
    )

    # Overlapping boundary day (2024-12-31) is refused with both periods named.
    with pytest.raises(AreaError, match=r"2020-01-01\.\.2024-12-31.*2024-12-31\.\.2028-12-31"):
        store_area(
            cur,
            level="locality",
            key_scheme="local",
            key=loc_k,
            name="Ortsteil Nord",
            valid_from=date(2024, 12, 31),
            valid_to=date(2028, 12, 31),
        )

    # Disjoint subsequent period succeeds.
    second_id = store_area(
        cur,
        level="locality",
        key_scheme="local",
        key=loc_k,
        name="Ortsteil Nord neu",
        valid_from=date(2025, 1, 1),
        valid_to=None,
    )
    assert second_id != first_id

    # An open-ended row (NULL valid_from) conflicts with a dated row on any common day.
    unit_k = build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
    store_area(cur, level="polling_district", key_scheme="unit", key=unit_k, name="Bezirk 1")
    with pytest.raises(AreaError, match=r"open\.\.open.*2025-02-23\.\.2025-02-23"):
        store_area(
            cur,
            level="polling_district",
            key_scheme="unit",
            key=unit_k,
            name="Bezirk 1",
            valid_from=date(2025, 2, 23),
            valid_to=date(2025, 2, 23),
        )


def test_ensure_area_and_find_area_pin_tie_breaks_and_on_date_ordering(
    make_area_db: Any,
) -> None:
    """``ensure_area`` breaks open ties by ``id ASC``; ``find_area`` prefers latest ``valid_from``."""
    db = make_area_db()
    cur: Any = db.cursor()
    cfg = AreaConfig(ars="980010001001", name="Norddorf", level="municipality")
    first_id = ensure_area(cur, cfg)
    row = find_area(cur, key_scheme="ars", key="980010001001")
    assert row is not None and row.id == first_id and row.ars == "980010001001"
    assert ensure_area(cur, cfg) == first_id
    assert db.area_count() == 1

    # Open row beats closed row in ensure_area even with higher id.
    db2 = make_area_db()
    cur2: Any = db2.cursor()
    old_id = store_area(
        cur2,
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        name="Norddorf (old)",
        valid_from=date(2010, 1, 1),
        valid_to=date(2019, 12, 31),
    )
    current_id = store_area(
        cur2,
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        name="Norddorf",
        valid_from=date(2020, 1, 1),
    )
    assert old_id < current_id
    assert ensure_area(cur2, cfg) == current_id
    assert find_area(cur2, key_scheme="ars", key="980010001001") == AreaRecord(
        id=current_id,
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        ars="980010001001",
        name="Norddorf",
        valid_from=date(2020, 1, 1),
        valid_to=None,
    )
    found_old = find_area(cur2, key_scheme="ars", key="980010001001", on_date=date(2019, 12, 31))
    assert found_old is not None and found_old.id == old_id
    found_new = find_area(cur2, key_scheme="ars", key="980010001001", on_date=date(2020, 1, 1))
    assert found_new is not None and found_new.id == current_id
    assert find_area(cur2, key_scheme="ars", key="980010001001", on_date=date(2009, 12, 31)) is None

    # When two open rows exist (legacy data), ensure_area keeps id ASC while find_area prefers
    # the newer valid_from both with and without on_date.
    db3 = make_area_db()
    cur3: Any = db3.cursor()
    earlier_id = db3.insert_raw_area(
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        ars="980010001001",
        name="Norddorf legacy",
        valid_from=None,
        valid_to=None,
    )
    newer_id = db3.insert_raw_area(
        level="municipality",
        key_scheme="ars",
        key="980010001001",
        ars="980010001001",
        name="Norddorf 2021",
        valid_from=date(2021, 1, 1),
        valid_to=None,
    )
    assert earlier_id < newer_id
    assert ensure_area(cur3, cfg) == earlier_id
    found_no_date = find_area(cur3, key_scheme="ars", key="980010001001")
    assert found_no_date is not None and found_no_date.id == newer_id
    found_on_date = find_area(cur3, key_scheme="ars", key="980010001001", on_date=date(2025, 1, 1))
    assert found_on_date is not None and found_on_date.id == newer_id

    with pytest.raises(AreaError, match="Unknown key_scheme"):
        find_area(cur, key_scheme="ags", key="98001001")
    with pytest.raises(AreaError, match="must not be empty"):
        find_area(cur, key_scheme="local", key="   ")


def test_store_area_with_parent_is_transactional_idempotent_and_reports_level_and_name_conflicts(
    make_area_db: Any,
) -> None:
    """``store_area_with_parent`` rolls back on relation errors and reports name and level conflicts."""
    db = make_area_db()
    conn: Any = db
    cur: Any = db.cursor()
    district_id = store_area(
        cur, level="district", key_scheme="ars", key="980010000000", name="Kreis Nord"
    )
    muni_id = store_area(
        cur, level="municipality", key_scheme="ars", key="980010001001", name="Norddorf"
    )
    unit_k = build_unit_key("980010001001", "bundestagswahl-2025", "polling", "1")
    day = date(2025, 2, 23)
    d1 = store_area_with_parent(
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
        == d1
    )
    assert db.area_count() == 3
    assert db.relation_count() == 1

    # Known key with another name reports both existing and requested names.
    with pytest.raises(AreaError, match=r"Wahlbezirk 1.*Wahlbezirk Eins"):
        store_area_with_parent(
            conn,
            level="polling_district",
            key_scheme="unit",
            key=unit_k,
            name="Wahlbezirk Eins",
            parent_id=muni_id,
            hierarchy="administrative",
            valid_from=day,
            valid_to=day,
        )

    # Known key with another level reports both existing and requested levels.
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

    # Disallowed relation rolls back the area insert so no orphan area remains.
    bad_const_k = build_constituency_key("980000000000", "landtagswahl-2025", "12")
    with pytest.raises(AreaError, match=r"does not allow"):
        store_area_with_parent(
            conn,
            level="state_constituency",
            key_scheme="constituency",
            key=bad_const_k,
            name="Wahlkreis 12",
            parent_id=muni_id,
            hierarchy="federal",
            valid_from=day,
            valid_to=day,
        )
    assert find_area(cur, key_scheme="constituency", key=bad_const_k) is None
    assert db.area_count() == 4
