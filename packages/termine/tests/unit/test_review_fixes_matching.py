"""Reproducing tests for review 1 findings F4, F6, F7, F8 and F13 (matching and updated_at)."""

from __future__ import annotations

import time as clock
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
import pytest

from event_feeds import reading_to_json
from malenter.instance import AreaConfig, InstanceConfig
from termine import cli
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import match_instance, set_event_join
from termine.rules import MatchEvent, MatchOccurrence, decide_matches

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
BERLIN = ZoneInfo("Europe/Berlin")

_TWO_PLACES = (
    '[[place]]\nslug = "kirche"\nname = "Kirche"\narea_open = true\n\n'
    '[[place]]\nslug = "saal"\nname = "Saal"\narea_open = true\n'
)


def _neubach_cfg(tmp_path: Path, places_toml: str = _TWO_PLACES) -> InstanceConfig:
    inst = tmp_path / "neubach"
    (inst / "calendar").mkdir(parents=True)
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
    place_id: int = 1,
    council: str | None = None,
    joined: int | None = None,
) -> MatchEvent:
    return MatchEvent(
        event_id=event_id,
        public_id=compute_public_id(source_id, event_key),
        source_id=source_id,
        source_rank=rank,
        event_key=event_key,
        title=title,
        place_id=place_id,
        location_text="Kirche",
        council_meeting=council,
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


def _wire_cli_db(monkeypatch: pytest.MonkeyPatch, db: Any) -> None:
    class _Ctx:
        def __enter__(self) -> Any:
            return db

        def __exit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://u:p@127.0.0.1/t")
    monkeypatch.setattr(psycopg, "connect", lambda *_a, **_k: _Ctx())


def _write_neubach_cli_instance(root: Path, source_ids: tuple[str, ...]) -> None:
    (root / "calendar" / "sources").mkdir(parents=True)
    (root / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (root / "calendar" / "places.toml").write_text(_TWO_PLACES, encoding="utf-8")
    for rank, sid in enumerate(source_ids, start=1):
        (root / "calendar" / "sources" / f"{sid}.toml").write_text(
            f'id = "{sid}"\n'
            f'name = "Neubach {sid}"\n'
            'format = "ical"\n'
            f'homepage = "https://neubach.example/{sid}"\n'
            f'address = "https://neubach.example/{sid}.ics"\n'
            'lane = "direct"\n'
            'every = "6h"\n'
            f"rank = {rank}\n"
            'feeds = ["alles", "kultur"]\n'
            'default_category = "kultur"\n'
            "\n[terms]\n"
            'licence = "CC-BY-4.0"\n'
            "read_on = 2026-12-25\n"
            'note = "Test source"\n'
            "\n[release]\n"
            'by = "Tester"\n'
            "on = 2026-12-25\n"
            "\n[original]\n"
            "public = false\n",
            encoding="utf-8",
        )


def test_f4_updated_at_never_goes_back(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F4: matching with an older timestamp must not move event.updated_at backwards."""
    h = termine_helpers
    cfg = _neubach_cfg(tmp_path)
    src_a = h.make_source("a", rank=1)
    src_b = h.make_source("b", rank=3)
    sources = {"a": src_a, "b": src_b}
    db = make_termine_db()

    rec_a = h.make_record("a1", "Konzert", h.berlin_dt(2027, 2, 4, 18), location_text="Kirche")
    rec_b = h.make_record("b1", "Konzert", h.berlin_dt(2027, 2, 4, 18), location_text="Kirche")

    late = T0 + timedelta(hours=5)
    load_reading(db, h.make_reading([rec_a], fetched_at=late), source=src_a)
    match_instance(db, instance=cfg, sources=sources, as_of=late)

    # Loading an older saved reading of source b joins b into a, touching a.
    load_reading(db, h.make_reading([rec_b], fetched_at=T0), source=src_b)
    match_instance(db, instance=cfg, sources=sources, as_of=T0)

    pub_a = compute_public_id("a", "a1")
    row_a = db.execute(
        "SELECT id, updated_at FROM termine.event WHERE public_id = %s", (pub_a,)
    ).fetchone()
    assert row_a is not None
    assert row_a[1] >= late

    # Direct set_event_join with an older timestamp also must not move updated_at backwards.
    pub_b = compute_public_id("b", "b1")
    row_b = db.execute("SELECT id FROM termine.event WHERE public_id = %s", (pub_b,)).fetchone()
    assert row_b is not None
    set_event_join(db, int(row_b[0]), None, updated_at=T0 - timedelta(hours=1))
    after_unjoin = db.execute(
        "SELECT updated_at FROM termine.event WHERE public_id = %s", (pub_a,)
    ).fetchone()
    assert after_unjoin is not None
    assert after_unjoin[0] >= late


def test_f4_cli_load_ignores_held_reading_fetched_at(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F4: cli load passes the latest applied fetched_at to match, ignoring held readings."""
    h = termine_helpers
    inst_dir = tmp_path / "neubach"
    _write_neubach_cli_instance(inst_dir, ("a", "b"))
    readings_dir = tmp_path / "readings"
    readings_dir.mkdir()

    t_applied = datetime(2027, 1, 10, 10, 0, tzinfo=UTC)
    t_held = datetime(2027, 1, 20, 10, 0, tzinfo=UTC)

    reading_a = h.make_reading(
        [h.make_record("a1", "Konzert", h.berlin_dt(2027, 2, 4, 18), location_text="Kirche")],
        fetched_at=t_applied,
        state="ok",
    )
    reading_b = h.make_reading([], fetched_at=t_held, state="unreachable")
    (readings_dir / "a.json").write_text(reading_to_json(reading_a), encoding="utf-8")
    (readings_dir / "b.json").write_text(reading_to_json(reading_b), encoding="utf-8")

    db = make_termine_db()
    _wire_cli_db(monkeypatch, db)

    seen_as_of: list[datetime | None] = []
    real_match = cli.match_instance

    def _spy_match(*args: Any, **kwargs: Any) -> Any:
        seen_as_of.append(kwargs.get("as_of"))
        return real_match(*args, **kwargs)

    monkeypatch.setattr(cli, "match_instance", _spy_match)
    code = cli.main(["load", "--instance", str(inst_dir), "--readings", str(readings_dir)])
    assert code == 0
    assert seen_as_of == [t_applied]


def test_f6_two_council_meetings_not_merged_through_third() -> None:
    """F6: two council meetings cannot both join the same third-party leader."""
    days = [date(2027, 2, 10)]
    events = [
        _match_ev(1, "portal", "x", "Hauptausschuss", 1, days),
        _match_ev(2, "rat_a", "ALLRIS-Sitzung-1", "Hauptausschuss", 2, days, council="1"),
        _match_ev(3, "rat_b", "ALLRIS-Sitzung-2", "Hauptausschuss", 2, days, council="2"),
    ]
    joins = decide_matches(events, as_of=T0).joins
    assert not (2 in joins and 3 in joins and joins[2] == joins[3]), joins


def test_f7_past_joined_event_follows_leader_to_better_source() -> None:
    """F7: a past child follows its leader when that leader joins a better source."""
    past = date(2026, 12, 1)
    coming = date(2027, 2, 10)
    events = [
        _match_ev(1, "best", "x", "Chor", 1, [past, coming]),
        _match_ev(2, "old", "y", "Chor", 2, [past, coming]),
        _match_ev(3, "third", "z", "Chor", 3, [past], joined=2),
    ]
    decision = decide_matches(events, as_of=T0)
    assert decision.joins == {2: 1, 3: 1}, (decision.joins, decision.unjoined)


def test_f8_repointed_join_is_reported(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F8: replacing an existing join reports the undone previous join and counts it."""
    days = [date(2027, 2, 10)]
    events = [
        _match_ev(1, "a", "x", "Neuer Titel", 1, days),
        _match_ev(2, "b", "y", "Chor", 2, days),
        _match_ev(3, "c", "z", "Chor", 3, days, joined=1),
    ]
    decision = decide_matches(events, as_of=T0)
    assert decision.joins == {3: 2}
    assert [u.event_id for u in decision.unjoined] == [3]
    assert decision.unjoined[0].previous_leader_id == 1

    # Also verify database report counters for a repointed join.
    h = termine_helpers
    cfg = _neubach_cfg(tmp_path)
    src_a = h.make_source("a", rank=1)
    src_b = h.make_source("b", rank=2)
    src_c = h.make_source("c", rank=3)
    sources = {"a": src_a, "b": src_b, "c": src_c}
    db = make_termine_db()

    dt = h.berlin_dt(2027, 2, 10, 18)
    load_reading(
        db,
        h.make_reading([h.make_record("x", "Chor", dt, location_text="Kirche")], fetched_at=T0),
        source=src_a,
    )
    load_reading(
        db,
        h.make_reading([h.make_record("y", "Chor", dt, location_text="Kirche")], fetched_at=T0),
        source=src_b,
    )
    load_reading(
        db,
        h.make_reading([h.make_record("z", "Chor", dt, location_text="Kirche")], fetched_at=T0),
        source=src_c,
    )
    match_instance(db, instance=cfg, sources=sources, as_of=T0)

    t1 = T0 + timedelta(hours=7)
    load_reading(
        db,
        h.make_reading(
            [h.make_record("x", "Neuer Titel", dt, location_text="Kirche")], fetched_at=t1
        ),
        source=src_a,
    )
    rep = match_instance(db, instance=cfg, sources=sources, as_of=t1)
    assert rep.joins_undone == 2
    assert rep.joins_created == 1
    assert len(rep.unjoined) == 2


def test_f13_matching_many_events_is_linear_not_quadratic() -> None:
    """F13: matching 800 events x 50 dates stays linear and avoids quadratic date scans."""
    days = [date(2027, 1, 1) + timedelta(days=7 * n) for n in range(50)]

    # 800 events across distinct venues: O(n^2) matching took >13s before indexing; now <0.05s CPU.
    spread_events = [
        _match_ev(i, f"s{i % 5}", f"k{i}", f"T{i}", 1 + i % 4, days, place_id=i)
        for i in range(1, 801)
    ]
    started = clock.process_time()
    decide_matches(spread_events, as_of=T0)
    took_spread = clock.process_time() - started
    assert took_spread < 0.5, f"800 events x 50 dates took {took_spread:.2f}s CPU (expected < 0.5s)"

    # 250 events sharing one venue (25k likely pairs): took ~4s before indexing; now ~0.12s CPU.
    same_place_events = [
        _match_ev(i, f"s{i % 5}", f"k{i}", f"T{i}", 1 + i % 4, days) for i in range(1, 251)
    ]
    started = clock.process_time()
    decide_matches(same_place_events, as_of=T0)
    took_same = clock.process_time() - started
    assert took_same < 0.8, f"250 same-place events took {took_same:.2f}s CPU (expected < 0.8s)"
