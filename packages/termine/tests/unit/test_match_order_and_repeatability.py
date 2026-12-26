"""Red-first tests for item 8 (loading-order independence) and item 11 (repeatability & updated_at)."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig, InstanceConfig
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import match_instance

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)


def _seed_neubach_instance(tmp_path: Path) -> InstanceConfig:
    inst = tmp_path / "neubach"
    (inst / "calendar").mkdir(parents=True)
    (inst / "calendar" / "places.toml").write_text(
        "[[place]]\n"
        'slug = "marienkirche"\n'
        'name = "St.-Marien-Kirche"\n'
        'aliases = ["Marienkirche Neubach", "St.-Marien-Kirche, Kirchweg 1"]\n'
        'address = "Kirchweg 1, 99999 Neubach"\n'
        'area = "altbach"\n',
        encoding="utf-8",
    )
    (inst / "calendar" / "categories.toml").write_text(
        "[[category]]\n"
        'slug = "kirche"\n'
        'name = { de = "Kirche", en = "Church" }\n\n'
        "[[category]]\n"
        'slug = "veranstaltungen"\n'
        'name = { de = "Veranstaltungen", en = "Events" }\n\n'
        "[[category]]\n"
        'slug = "vereine"\n'
        'name = { de = "Vereine", en = "Clubs" }\n\n'
        "[[rule]]\n"
        'match = "Gottesdienst"\n'
        'category = "kirche"\n',
        encoding="utf-8",
    )
    return InstanceConfig(
        root=inst,
        area=AreaConfig(ars="990550028028", name="Neubach", level="municipality"),
    )


def test_three_sources_loaded_in_every_order_produce_identical_joins(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
) -> None:
    """Item 8: loading three sources in all 3! = 6 orders yields the exact same join graph."""
    instance = _seed_neubach_instance(tmp_path)
    src_parish = termine_helpers.make_source("parish", rank=1, default_category="kirche")
    src_muni = termine_helpers.make_source("muni", rank=2, default_category="veranstaltungen")
    src_tourism = termine_helpers.make_source("tourism", rank=3, default_category="veranstaltungen")
    sources = {s.id: s for s in (src_parish, src_muni, src_tourism)}

    readings = {
        "parish": termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "p-1",
                    "Sonntagsgottesdienst",
                    termine_helpers.berlin_dt(2027, 2, 7, 10, 0),
                    location_text="St.-Marien-Kirche",
                    categories_text=("Gottesdienst",),
                )
            ],
            fetched_at=T0,
        ),
        "muni": termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "m-1",
                    "Sonntagsgottesdienst",
                    termine_helpers.berlin_dt(2027, 2, 7, 10, 0),
                    location_text="Marienkirche Neubach",
                )
            ],
            fetched_at=T0,
        ),
        "tourism": termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "t-1",
                    "Sonntagsgottesdienst!",
                    termine_helpers.berlin_dt(2027, 2, 7, 10, 0),
                    location_text="St.-Marien-Kirche, Kirchweg 1",
                )
            ],
            fetched_at=T0,
        ),
    }

    expected_parish_pub = compute_public_id("parish", "p-1")
    expected_muni_pub = compute_public_id("muni", "m-1")
    expected_tourism_pub = compute_public_id("tourism", "t-1")
    expected_graph = {
        expected_parish_pub: None,
        expected_muni_pub: expected_parish_pub,
        expected_tourism_pub: expected_parish_pub,
    }

    results: list[dict[Any, Any]] = []
    for order in itertools.permutations(("parish", "muni", "tourism")):
        db = make_termine_db()
        db.seed_area(
            level="locality",
            key_scheme="local",
            key="990550028028:altbach",
            name="Altbach",
        )
        for sid in order:
            load_reading(db, readings[sid], source=sources[sid])
        match_instance(db, instance=instance, sources=sources, as_of=T0)
        rows = db.execute(
            """
            SELECT e.public_id, leader.public_id
            FROM termine.event e
            LEFT JOIN termine.event leader ON leader.id = e.joined_into
            ORDER BY e.public_id
            """
        ).fetchall()
        graph = {r[0]: r[1] for r in rows}
        assert graph == expected_graph, f"order {order} produced {graph}"
        results.append(graph)

    assert len(results) == 6
    assert all(g == results[0] for g in results)


def test_second_match_run_changes_nothing_including_updated_at_and_visible_changes_touch_leader(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
) -> None:
    """Item 11: repeating match is a complete no-op; visible changes update updated_at on leader too."""
    instance = _seed_neubach_instance(tmp_path)
    src_parish = termine_helpers.make_source("parish", rank=1, default_category="kirche")
    src_tourism = termine_helpers.make_source("tourism", rank=3, default_category="veranstaltungen")
    sources = {"parish": src_parish, "tourism": src_tourism}

    db = make_termine_db()
    db.seed_area(
        level="locality",
        key_scheme="local",
        key="990550028028:altbach",
        name="Altbach",
    )

    t1 = T0
    t2 = T0 + timedelta(hours=1)
    t3 = T0 + timedelta(hours=2)
    t4 = T0 + timedelta(hours=3)
    t5 = T0 + timedelta(hours=4)

    # Load parish only first and run match -> assigns place.
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "p-1",
                    "Orgelkonzert",
                    termine_helpers.berlin_dt(2027, 3, 14, 17, 0),
                    location_text="St.-Marien-Kirche",
                    categories_text=("Gottesdienst",),
                )
            ],
            fetched_at=t1,
        ),
        source=src_parish,
    )
    match_instance(db, instance=instance, sources=sources, as_of=t1, updated_at=t1)
    snap_after_first = db.snapshot_tables()

    # Second run at a later timestamp changes nothing, updated_at included.
    rep_repeat = match_instance(db, instance=instance, sources=sources, as_of=t2, updated_at=t2)
    assert rep_repeat.events_updated == 0
    assert db.snapshot_tables() == snap_after_first

    # Load matching tourism event -> joining sets updated_at on BOTH joined and leading event.
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "t-1",
                    "Orgelkonzert",
                    termine_helpers.berlin_dt(2027, 3, 14, 17, 0),
                    location_text="Marienkirche Neubach",
                )
            ],
            fetched_at=t2,
        ),
        source=src_tourism,
    )
    rep_join = match_instance(db, instance=instance, sources=sources, as_of=t3, updated_at=t3)
    assert rep_join.joins_created == 1
    parish_pub = compute_public_id("parish", "p-1")
    tourism_pub = compute_public_id("tourism", "t-1")
    updated_map = dict(db.execute("SELECT public_id, updated_at FROM termine.event").fetchall())
    assert updated_map[parish_pub] == t3
    assert updated_map[tourism_pub] == t3

    # Repeating match after the join changes nothing, updated_at included.
    snap_after_join = db.snapshot_tables()
    rep_repeat_2 = match_instance(db, instance=instance, sources=sources, as_of=t4, updated_at=t4)
    assert rep_repeat_2.events_updated == 0
    assert rep_repeat_2.joins_created == 0
    assert rep_repeat_2.joins_undone == 0
    assert db.snapshot_tables() == snap_after_join

    # Break the match (tourism moves to a different time) -> unjoin updates BOTH events' updated_at.
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "t-1",
                    "Orgelkonzert",
                    termine_helpers.berlin_dt(2027, 3, 14, 19, 0),
                    location_text="Marienkirche Neubach",
                )
            ],
            fetched_at=t4,
        ),
        source=src_tourism,
    )
    rep_unjoin = match_instance(db, instance=instance, sources=sources, as_of=t5, updated_at=t5)
    assert rep_unjoin.joins_undone == 1
    updated_after_unjoin = dict(
        db.execute("SELECT public_id, updated_at FROM termine.event").fetchall()
    )
    assert updated_after_unjoin[parish_pub] == t5
    assert updated_after_unjoin[tourism_pub] == t5
