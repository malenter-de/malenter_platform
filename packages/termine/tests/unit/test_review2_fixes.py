"""Reproducing tests for review 2 findings F1, F2, F3 and F4."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from malenter.instance import AreaConfig, InstanceConfig, InstanceConfigError, LocalityConfig
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import get_occurrence_places, match_instance
from termine.rules import MatchEvent, MatchOccurrence, decide_matches
from termine.status import get_calendar_summary

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
BERLIN = ZoneInfo("Europe/Berlin")

_KIRCHE = '[[place]]\nslug = "kirche"\nname = "Kirche"\narea_open = true\n'
_SAAL = '[[place]]\nslug = "saal"\nname = "Saal"\narea_open = true\n'


def _cfg(
    root: Path,
    places_toml: str,
    *,
    area_name: str = "Neubach",
    localities: tuple[LocalityConfig, ...] = (),
) -> InstanceConfig:
    (root / "calendar").mkdir(parents=True, exist_ok=True)
    (root / "calendar" / "places.toml").write_text(places_toml, encoding="utf-8")
    return InstanceConfig(
        root=root,
        area=AreaConfig(ars="990550028028", name=area_name, level="municipality"),
        localities=localities,
    )


def _series_with_override(h: Any, override_loc: str) -> list[Any]:
    dt = h.berlin_dt
    return [
        h.make_record(
            "s",
            "Chor",
            dt(2027, 2, 4, 18),
            location_text="Kirche",
            rule="FREQ=WEEKLY;COUNT=4",
        ),
        h.make_record(
            "s#1",
            "Chor",
            dt(2027, 2, 11, 18),
            event_key="s",
            recurrence_id=dt(2027, 2, 11, 18),
            location_text=override_loc,
        ),
    ]


def _saal_occ(db: Any) -> Any:
    return next(v for v in get_occurrence_places(db).values() if v.printed_text == "Saal")


def test_f1_removed_place_is_not_found_and_not_shown_as_event_place(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F1: removing a venue from places.toml marks it not_found in get_occurrence_places."""
    h, db = termine_helpers, make_termine_db()
    src = h.make_source("club")
    load_reading(db, h.make_reading(_series_with_override(h, "Saal"), fetched_at=T0), source=src)
    match_instance(db, instance=_cfg(tmp_path, _KIRCHE + _SAAL), sources={"club": src}, as_of=T0)
    rep = match_instance(db, instance=_cfg(tmp_path, _KIRCHE), sources={"club": src}, as_of=T0)
    assert [u.text for u in rep.unmatched_places] == ["Saal"]
    got = _saal_occ(db)
    assert (got.place_id, got.not_found) == (None, True)


def test_f1_status_agrees_with_match_after_place_removed(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F1: status and match report the same unmatched count after a venue leaves places.toml."""
    h, db = termine_helpers, make_termine_db()
    src = h.make_source("club")
    load_reading(db, h.make_reading(_series_with_override(h, "Saal"), fetched_at=T0), source=src)
    match_instance(db, instance=_cfg(tmp_path, _KIRCHE + _SAAL), sources={"club": src}, as_of=T0)
    rep = match_instance(db, instance=_cfg(tmp_path, _KIRCHE), sources={"club": src}, as_of=T0)
    assert get_calendar_summary(db, as_of=T0).places_not_found == len(rep.unmatched_places)


def test_f1_loaded_but_unmatched_exception_resolves_to_declared_place(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F1: a new single-date exception at a declared venue resolves before match runs."""
    h, db = termine_helpers, make_termine_db()
    src = h.make_source("club")
    load_reading(db, h.make_reading(_series_with_override(h, "Kirche"), fetched_at=T0), source=src)
    match_instance(db, instance=_cfg(tmp_path, _KIRCHE + _SAAL), sources={"club": src}, as_of=T0)
    load_reading(
        db,
        h.make_reading(_series_with_override(h, "Saal"), fetched_at=T0 + timedelta(hours=6)),
        source=src,
    )
    saal_row = db.execute("SELECT id FROM termine.place WHERE slug = %s", ("saal",)).fetchone()
    assert saal_row is not None
    got = _saal_occ(db)
    assert (got.place_id, got.not_found) == (int(saal_row[0]), False)


def _mk_occ(occ_id: int, day: date, orig: date | None = None) -> MatchOccurrence:
    return MatchOccurrence(
        id=occ_id,
        original_starts_on=orig or day,
        original_start_time=time(18, 0),
        starts_on=day,
        starts_at=datetime(day.year, day.month, day.day, 18, 0, tzinfo=BERLIN),
        status="confirmed",
    )


def _mk_ev(
    event_id: int,
    source_id: str,
    rank: int,
    title: str,
    occs: list[MatchOccurrence],
    joined: int | None = None,
) -> MatchEvent:
    return MatchEvent(
        event_id=event_id,
        public_id=compute_public_id(source_id, "k"),
        source_id=source_id,
        source_rank=rank,
        event_key="k",
        title=title,
        place_id=1,
        location_text="Kirche",
        council_meeting=None,
        current_joined_into=joined,
        occurrences=tuple(occs),
    )


def test_f2_second_run_changes_nothing_when_past_child_unjoins() -> None:
    """F2: an undone past child participates as leader in run 1 so run 2 is a no-op."""
    dec, jan, feb = date(2026, 12, 10), date(2027, 1, 7), date(2027, 2, 4)
    events = [
        _mk_ev(1, "a", 1, "Neuer Titel", [_mk_occ(1, dec), _mk_occ(2, jan), _mk_occ(3, feb)]),
        _mk_ev(2, "b", 2, "Konzert", [_mk_occ(4, dec, orig=jan)], joined=1),
        _mk_ev(3, "c", 3, "Konzert", [_mk_occ(5, jan)], joined=1),
    ]
    one = decide_matches(events, as_of=T0)
    two = decide_matches(
        [replace(e, current_joined_into=one.joins.get(e.event_id)) for e in events],
        as_of=T0,
    )
    assert one.joins == {3: 2}
    assert two.joins == one.joins


def test_f3_loader_never_moves_event_updated_at_backwards(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F3: loading an older reading after a later match keeps event.updated_at monotonic."""
    h, db = termine_helpers, make_termine_db()
    src = h.make_source("club")
    cfg = _cfg(tmp_path, _KIRCHE)
    dt = h.berlin_dt

    # Initial load at T0, then match at T0 + 7h (sets event.updated_at to T0 + 7h).
    load_reading(
        db,
        h.make_reading(
            [
                h.make_record("a", "Chor", dt(2027, 2, 4, 18), location_text="Kirche"),
                h.make_record("b", "Lesung", dt(2027, 2, 5, 18), location_text="Kirche"),
            ],
            fetched_at=T0,
        ),
        source=src,
    )
    t_match = T0 + timedelta(hours=7)
    match_instance(db, instance=cfg, sources={"club": src}, as_of=t_match)

    # Reading fetched 10 minutes before match changes title on 'a' and time on 'b'.
    t_earlier = T0 + timedelta(hours=6, minutes=50)
    load_reading(
        db,
        h.make_reading(
            [
                h.make_record("a", "Chor neu", dt(2027, 2, 4, 18), location_text="Kirche"),
                h.make_record("b", "Lesung", dt(2027, 2, 5, 19), location_text="Kirche"),
            ],
            fetched_at=t_earlier,
        ),
        source=src,
    )

    pub_a = compute_public_id("club", "a")
    pub_b = compute_public_id("club", "b")
    ts_a = db.execute(
        "SELECT updated_at FROM termine.event WHERE public_id = %s", (pub_a,)
    ).fetchone()
    ts_b = db.execute(
        "SELECT updated_at FROM termine.event WHERE public_id = %s", (pub_b,)
    ).fetchone()
    assert ts_a is not None and ts_a[0] >= t_match
    assert ts_b is not None and ts_b[0] >= t_match

    # Reading's own timestamps stay untouched (still t_earlier).
    run_row = db.execute(
        "SELECT id, fetched_at FROM termine.run ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert run_row is not None and run_row[1] == t_earlier
    rec_row = db.execute(
        "SELECT last_seen_run_id FROM termine.source_record WHERE key = %s", ("a",)
    ).fetchone()
    assert rec_row is not None and rec_row[0] == run_row[0]


def test_f4_dry_run_matches_live_error_for_renamed_locality_and_municipality(
    tmp_path: Path, make_termine_db: Any
) -> None:
    """F4: dry-run and live match raise the same InstanceConfigError naming instance.toml."""
    db = make_termine_db()
    cfg_initial = _cfg(
        tmp_path,
        _KIRCHE,
        area_name="Neubach",
        localities=(LocalityConfig(slug="altbach", name="Altbach"),),
    )
    match_instance(db, instance=cfg_initial, sources={}, as_of=T0)

    # Renamed locality: both dry-run and live must fail with the exact same error.
    cfg_renamed_loc = _cfg(
        tmp_path,
        _KIRCHE,
        area_name="Neubach",
        localities=(LocalityConfig(slug="altbach", name="Altbach und Au"),),
    )
    with pytest.raises(InstanceConfigError, match=r"instance\.toml.*altbach") as dry_loc_exc:
        match_instance(db, instance=cfg_renamed_loc, sources={}, as_of=T0, dry_run=True)
    with pytest.raises(InstanceConfigError, match=r"instance\.toml.*altbach") as live_loc_exc:
        match_instance(db, instance=cfg_renamed_loc, sources={}, as_of=T0, dry_run=False)
    assert str(dry_loc_exc.value) == str(live_loc_exc.value)

    # Renamed municipality: both dry-run and live must fail with the exact same error.
    cfg_renamed_muni = _cfg(
        tmp_path,
        _KIRCHE,
        area_name="Neubach am See",
        localities=(LocalityConfig(slug="altbach", name="Altbach"),),
    )
    with pytest.raises(InstanceConfigError, match=r"instance\.toml.*area") as dry_muni_exc:
        match_instance(db, instance=cfg_renamed_muni, sources={}, as_of=T0, dry_run=True)
    with pytest.raises(InstanceConfigError, match=r"instance\.toml.*area") as live_muni_exc:
        match_instance(db, instance=cfg_renamed_muni, sources={}, as_of=T0, dry_run=False)
    assert str(dry_muni_exc.value) == str(live_muni_exc.value)


def test_f5_refused_third_party_council_join_appears_in_likely_duplicates() -> None:
    """F5: a council join refused because a third-party leader holds another meeting is listed."""
    day = date(2027, 2, 10)
    portal = _mk_ev(1, "portal", 1, "Hauptausschuss", [_mk_occ(1, day)])
    rat_a = replace(
        _mk_ev(2, "rat_a", 2, "Hauptausschuss", [_mk_occ(2, day)]),
        event_key="ALLRIS-Sitzung-1",
        council_meeting="1",
    )
    rat_b = replace(
        _mk_ev(3, "rat_b", 2, "Hauptausschuss", [_mk_occ(3, day)]),
        event_key="ALLRIS-Sitzung-2",
        council_meeting="2",
    )

    decision = decide_matches([portal, rat_a, rat_b], as_of=T0)
    assert decision.joins == {2: 1}
    assert len(decision.likely_duplicates) == 1
    dup = decision.likely_duplicates[0]
    assert (dup.leader_event_id, dup.other_event_id, dup.day) == (1, 3, day)
    assert dup.differs == ("council_conflict",)
    assert "council" in dup.detail

    # Two council meetings compared alone stay unlisted.
    alone = decide_matches([rat_a, rat_b], as_of=T0)
    assert alone.joins == {}
    assert alone.likely_duplicates == ()

    # Two events of one source stay unlisted.
    same_src = decide_matches(
        [
            _mk_ev(1, "club", 1, "Chor", [_mk_occ(1, day)]),
            replace(_mk_ev(2, "club", 1, "Chor", [_mk_occ(2, day)]), event_key="k2"),
        ],
        as_of=T0,
    )
    assert same_src.joins == {}
    assert same_src.likely_duplicates == ()
