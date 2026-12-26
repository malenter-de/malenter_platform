"""Tests for review 1 finding F11: preserve undeclared places and close mutation gaps."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from malenter.instance import AreaConfig, InstanceConfig
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import get_joined_events, match_instance
from termine.rules import MatchEvent, MatchOccurrence, decide_matches

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
BERLIN = ZoneInfo("Europe/Berlin")


def _cfg(tmp_path: Path, places_toml: str) -> InstanceConfig:
    inst = tmp_path / "neubach"
    (inst / "calendar").mkdir(parents=True, exist_ok=True)
    (inst / "calendar" / "places.toml").write_text(places_toml, encoding="utf-8")
    return InstanceConfig(
        root=inst,
        area=AreaConfig(ars="990550028028", name="Neubach", level="municipality"),
    )


def _match_ev(
    event_id: int,
    source_id: str,
    event_key: str,
    title: str,
    rank: int,
    days: list[date],
    *,
    joined: int | None = None,
) -> MatchEvent:
    return MatchEvent(
        event_id=event_id,
        public_id=compute_public_id(source_id, event_key),
        source_id=source_id,
        source_rank=rank,
        event_key=event_key,
        title=title,
        place_id=1,
        location_text="Kirche",
        council_meeting=None,
        current_joined_into=joined,
        occurrences=tuple(
            MatchOccurrence(
                id=event_id * 1000 + idx,
                original_starts_on=day,
                original_start_time=time(18, 0),
                starts_on=day,
                starts_at=datetime(day.year, day.month, day.day, 18, 0, tzinfo=BERLIN),
                status="confirmed",
            )
            for idx, day in enumerate(days)
        ),
    )


def test_f11_undeclared_place_rows_are_not_deleted(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F11: match_instance must not silently delete existing termine.place rows (with geom)."""
    cfg = _cfg(tmp_path, '[[place]]\nslug = "kirche"\nname = "Kirche"\narea_open = true\n')
    src = termine_helpers.make_source("club")
    db = make_termine_db()

    # Manually entered row not listed in places.toml and not yet referenced by an event.
    db.execute(
        "INSERT INTO termine.place (slug, name, aliases, outside, geom) "
        "VALUES (%s, %s, %s, %s, %s)",
        ("manual-bench", "Parkbank", [], False, "POINT(10.5 54.1)"),
    )
    match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)

    row = db.execute(
        "SELECT slug, geom FROM termine.place WHERE slug = %s", ("manual-bench",)
    ).fetchone()
    assert row == ("manual-bench", "POINT(10.5 54.1)")


def test_f11_event_key_breaks_leader_ties() -> None:
    """F11 / item 8: among two leaders of the same source, smaller event_key wins."""
    days = [date(2027, 2, 10)]
    events = [
        _match_ev(1, "a", "k2", "Chor", 1, days),
        _match_ev(2, "a", "k1", "Chor", 1, days),
        _match_ev(3, "b", "x", "Chor", 2, days),
    ]
    decision = decide_matches(events, as_of=T0)
    assert decision.joins == {3: 2}


def test_f11_past_child_under_coming_leader_kept_when_matching_and_undone_when_diverged() -> None:
    """F11 / item 9: past child under coming leader stays while fields match, unjoins on drift."""
    past = date(2026, 12, 1)
    coming = date(2027, 2, 10)

    kept = decide_matches(
        [
            _match_ev(1, "a", "x", "Chor", 1, [past, coming]),
            _match_ev(2, "b", "y", "Chor", 2, [past], joined=1),
        ],
        as_of=T0,
    )
    assert kept.joins == {2: 1}
    assert kept.unjoined == ()

    undone = decide_matches(
        [
            _match_ev(1, "a", "x", "Andere Probe", 1, [past, coming]),
            _match_ev(2, "b", "y", "Chor", 2, [past], joined=1),
        ],
        as_of=T0,
    )
    assert undone.joins == {}
    assert [u.event_id for u in undone.unjoined] == [2]


def test_f11_place_metadata_change_touches_updated_at(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F11 / item 11: updating visible metadata of a place updates event.updated_at."""
    h = termine_helpers
    cfg = _cfg(
        tmp_path,
        '[[place]]\nslug = "kirche"\nname = "Kirche"\naddress = "Weg 1"\narea_open = true\n',
    )
    src = h.make_source("club")
    db = make_termine_db()

    load_reading(
        db,
        h.make_reading(
            [h.make_record("e1", "Chor", h.berlin_dt(2027, 2, 4, 18), location_text="Kirche")],
            fetched_at=T0,
        ),
        source=src,
    )
    match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)

    t1 = T0 + timedelta(hours=3)
    cfg = _cfg(
        tmp_path,
        '[[place]]\nslug = "kirche"\nname = "Kirche"\naddress = "Weg 2"\narea_open = true\n',
    )
    rep = match_instance(db, instance=cfg, sources={"club": src}, as_of=t1)
    assert rep.places_changed == 1
    assert rep.events_updated == 1

    pub = compute_public_id("club", "e1")
    row = db.execute("SELECT updated_at FROM termine.event WHERE public_id = %s", (pub,)).fetchone()
    assert row is not None and row[0] == t1


def test_f11_single_date_place_change_touches_updated_at(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F11 / item 11: resolving a single occurrence's place_id touches event.updated_at."""
    h = termine_helpers
    cfg = _cfg(tmp_path, '[[place]]\nslug = "kirche"\nname = "Kirche"\narea_open = true\n')
    src = h.make_source("club")
    db = make_termine_db()

    records = [
        h.make_record(
            "s",
            "Chor",
            h.berlin_dt(2027, 2, 4, 18),
            location_text="Kirche",
            rule="FREQ=WEEKLY;COUNT=4",
        ),
        h.make_record(
            "s#2027-02-11",
            "Chor",
            h.berlin_dt(2027, 2, 11, 18),
            event_key="s",
            recurrence_id=h.berlin_dt(2027, 2, 11, 18),
            location_text="Saal",
        ),
    ]
    load_reading(db, h.make_reading(records, fetched_at=T0), source=src)
    match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)

    # Adding Saal changes only occurrence.place_id (event.place_id remains kirche).
    t1 = T0 + timedelta(hours=3)
    cfg = _cfg(
        tmp_path,
        '[[place]]\nslug = "kirche"\nname = "Kirche"\narea_open = true\n\n'
        '[[place]]\nslug = "saal"\nname = "Saal"\narea_open = true\n',
    )
    rep = match_instance(db, instance=cfg, sources={"club": src}, as_of=t1)
    assert rep.events_updated == 1
    pub = compute_public_id("club", "s")
    row = db.execute("SELECT updated_at FROM termine.event WHERE public_id = %s", (pub,)).fetchone()
    assert row is not None and row[0] == t1


def test_f11_get_joined_events_falls_back_to_source_homepage(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F11: get_joined_events uses source.homepage when source_record.url is None."""
    h = termine_helpers
    cfg = _cfg(tmp_path, '[[place]]\nslug = "kirche"\nname = "Kirche"\narea_open = true\n')
    src_a = h.make_source("a", rank=1)
    src_b = h.make_source("b", rank=3)
    sources = {"a": src_a, "b": src_b}
    db = make_termine_db()

    dt = h.berlin_dt(2027, 2, 4, 18)
    load_reading(
        db,
        h.make_reading([h.make_record("a1", "Chor", dt, location_text="Kirche")], fetched_at=T0),
        source=src_a,
    )
    load_reading(
        db,
        h.make_reading(
            [h.make_record("b1", "Chor", dt, location_text="Kirche", url=None)],
            fetched_at=T0,
        ),
        source=src_b,
    )
    match_instance(db, instance=cfg, sources=sources, as_of=T0)

    pub_a = compute_public_id("a", "a1")
    joined = get_joined_events(db, sources=sources)
    refs = joined[pub_a]
    assert len(refs) == 1
    assert refs[0].address == src_b.homepage
