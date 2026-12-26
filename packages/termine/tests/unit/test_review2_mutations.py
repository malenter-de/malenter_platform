"""Domain tests closing all 12 mutation gaps from review 2 F7 (mut2.py)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from malenter.instance import AreaConfig, InstanceConfig
from termine._match_store import DbOccurrence, DbSourceRecord, occurrence_location_texts
from termine.corrections import correct_event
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
_CATEGORIES = (
    '[[category]]\nslug = "kirche"\nname = { de = "Kirche", en = "Church" }\n\n'
    '[[category]]\nslug = "veranstaltungen"\nname = { de = "Veranstaltungen", en = "Events" }\n\n'
    '[[rule]]\nmatch = "Gottesdienst"\ncategory = "kirche"\n'
)


def _cfg(
    root: Path,
    *,
    places_toml: str | None = None,
    categories_toml: str | None = None,
) -> InstanceConfig:
    cal = root / "calendar"
    cal.mkdir(parents=True, exist_ok=True)
    places_path = cal / "places.toml"
    cats_path = cal / "categories.toml"
    if places_toml is not None:
        places_path.write_text(places_toml, encoding="utf-8")
    elif places_path.exists():
        places_path.unlink()
    if categories_toml is not None:
        cats_path.write_text(categories_toml, encoding="utf-8")
    elif cats_path.exists():
        cats_path.unlink()
    return InstanceConfig(
        root=root,
        area=AreaConfig(ars="990550028028", name="Neubach", level="municipality"),
    )


def _mk_ev(
    event_id: int,
    source_id: str,
    event_key: str,
    title: str,
    rank: int,
    days: list[date],
    *,
    place_id: int | None = 1,
    location_text: str | None = "Kirche",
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
        location_text=location_text,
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


def test_assigning_event_place_and_changing_category_each_update_updated_at(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """Item 11: assigning event.place_id or changing event.category updates updated_at."""
    h, db = termine_helpers, make_termine_db()
    src = h.make_source("tourism", default_category="veranstaltungen")
    load_reading(
        db,
        h.make_reading(
            [
                h.make_record(
                    "e1",
                    "Konzert",
                    h.berlin_dt(2027, 2, 4, 18),
                    location_text="Kirche",
                    categories_text=("Gottesdienst",),
                )
            ],
            fetched_at=T0,
        ),
        source=src,
    )
    pub = compute_public_id("tourism", "e1")

    # Step 1: adding places.toml assigns event.place_id only -> must bump updated_at.
    t1 = T0 + timedelta(hours=2)
    rep1 = match_instance(
        db, instance=_cfg(tmp_path, places_toml=_KIRCHE), sources={"tourism": src}, as_of=t1
    )
    assert rep1.events_updated == 1
    row1 = db.execute(
        "SELECT updated_at FROM termine.event WHERE public_id = %s", (pub,)
    ).fetchone()
    assert row1 is not None and row1[0] == t1

    # Step 2: adding categories.toml changes event.category only -> must bump updated_at.
    t2 = T0 + timedelta(hours=4)
    rep2 = match_instance(
        db,
        instance=_cfg(tmp_path, places_toml=_KIRCHE, categories_toml=_CATEGORIES),
        sources={"tourism": src},
        as_of=t2,
    )
    assert rep2.events_updated == 1
    row2 = db.execute(
        "SELECT category, updated_at FROM termine.event WHERE public_id = %s", (pub,)
    ).fetchone()
    assert row2 == ("kirche", t2)


def test_likely_duplicates_exclude_council_pairs_and_same_source_in_all_branches() -> None:
    """Items 7 & 10: council pairs and same-source pairs are never listed in any likely branch."""
    day = [date(2027, 2, 10)]

    # Branch 1 (same place, differing titles): two council systems stay unlisted.
    council_diff_title = decide_matches(
        [
            _mk_ev(1, "rat_a", "ALLRIS-Sitzung-1", "Hauptausschuss", 2, day, council="1"),
            _mk_ev(2, "rat_b", "ALLRIS-Sitzung-2", "Finanzausschuss", 2, day, council="2"),
        ],
        as_of=T0,
    )
    assert council_diff_title.likely_duplicates == ()

    # Branch 2 (same title & start, place missing on one side): two council systems stay unlisted.
    council_missing_place = decide_matches(
        [
            _mk_ev(1, "rat_a", "ALLRIS-Sitzung-1", "Hauptausschuss", 2, day, council="1"),
            _mk_ev(
                2,
                "rat_b",
                "ALLRIS-Sitzung-2",
                "Hauptausschuss",
                2,
                day,
                place_id=None,
                location_text=None,
                council="2",
            ),
        ],
        as_of=T0,
    )
    assert council_missing_place.likely_duplicates == ()

    # Branch 2 (same title & start, place missing on one side): same source stays unlisted.
    same_source_missing_place = decide_matches(
        [
            _mk_ev(1, "club", "k1", "Chor", 2, day, place_id=1, location_text="Kirche"),
            _mk_ev(2, "club", "k2", "Chor", 2, day, place_id=None, location_text=None),
        ],
        as_of=T0,
    )
    assert same_source_missing_place.likely_duplicates == ()


def test_past_child_unjoins_on_council_conflict_place_drift_or_uncovered_dates() -> None:
    """Items 9 & 10: past child unjoins if leader gains council conflict, moves place or lacks dates."""
    past = date(2026, 12, 1)
    coming = date(2027, 2, 10)

    # 1. Leader already took another council meeting -> past council child must unjoin.
    council_res = decide_matches(
        [
            _mk_ev(1, "portal", "p", "Hauptausschuss", 1, [past, coming]),
            _mk_ev(
                2, "rat_a", "ALLRIS-Sitzung-1", "Hauptausschuss", 2, [past, coming], council="1"
            ),
            _mk_ev(
                3, "rat_b", "ALLRIS-Sitzung-2", "Hauptausschuss", 3, [past], council="2", joined=1
            ),
        ],
        as_of=T0,
    )
    assert council_res.joins == {2: 1}
    assert [u.event_id for u in council_res.unjoined] == [3]

    # 2. Leader's place changed -> past child must unjoin.
    place_res = decide_matches(
        [
            _mk_ev(1, "a", "x", "Chor", 1, [past, coming], place_id=2, location_text="Saal"),
            _mk_ev(2, "b", "y", "Chor", 2, [past], place_id=1, location_text="Kirche", joined=1),
        ],
        as_of=T0,
    )
    assert place_res.joins == {}
    assert [u.event_id for u in place_res.unjoined] == [2]

    # 3. Leader joins better source that lacks the past child's date -> past child must unjoin.
    uncovered_res = decide_matches(
        [
            _mk_ev(1, "best", "x", "Chor", 1, [coming]),
            _mk_ev(2, "old", "y", "Chor", 2, [past, coming]),
            _mk_ev(3, "third", "z", "Chor", 3, [past], joined=2),
        ],
        as_of=T0,
    )
    assert uncovered_res.joins == {2: 1}
    assert [u.event_id for u in uncovered_res.unjoined] == [3]


def test_withdrawn_and_joined_unmatched_dates_excluded_from_reports_and_status(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """Items 2 & 12: withdrawn dates and joined events are not counted in unmatched places."""
    h, db = termine_helpers, make_termine_db()
    dt = h.berlin_dt
    cfg = _cfg(tmp_path, places_toml=_KIRCHE)

    # Part A: withdrawn date at an unknown venue is not reported as unmatched.
    src_w = h.make_source("solo", rank=2)
    filler = [
        h.make_record(f"f{i}", f"F{i}", dt(2027, 3, i, 18), location_text="Kirche")
        for i in range(1, 6)
    ]
    gone = h.make_record("gone", "Ausflug", dt(2027, 2, 10, 18), location_text="Waldlichtung")
    load_reading(db, h.make_reading([gone, *filler], fetched_at=T0), source=src_w)
    load_reading(db, h.make_reading(filler, fetched_at=T0 + timedelta(hours=1)), source=src_w)
    t_withdrawn = T0 + timedelta(hours=8)
    load_reading(db, h.make_reading(filler, fetched_at=t_withdrawn), source=src_w)

    rep_w = match_instance(db, instance=cfg, sources={"solo": src_w}, as_of=t_withdrawn)
    assert rep_w.unmatched_places == ()
    assert get_calendar_summary(db, as_of=t_withdrawn).places_not_found == 0

    # Part B: a joined event's unknown single-date override is ignored by match and status.
    src_a = h.make_source("a", rank=1)
    src_b = h.make_source("b", rank=3)
    sources = {"solo": src_w, "a": src_a, "b": src_b}
    load_reading(
        db,
        h.make_reading(
            [
                h.make_record(
                    "s",
                    "Chor",
                    dt(2027, 2, 4, 18),
                    location_text="Kirche",
                    rule="FREQ=WEEKLY;COUNT=4",
                )
            ],
            fetched_at=t_withdrawn,
        ),
        source=src_a,
    )
    load_reading(
        db,
        h.make_reading(
            [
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
                    location_text="Nebenraum",
                ),
            ],
            fetched_at=t_withdrawn,
        ),
        source=src_b,
    )
    rep_j = match_instance(db, instance=cfg, sources=sources, as_of=t_withdrawn)
    assert rep_j.joined_events == 1
    assert rep_j.unmatched_places == ()
    assert get_calendar_summary(db, as_of=t_withdrawn).places_not_found == 0


def test_moved_sibling_record_keeps_its_own_venue_and_corrected_unknown_place_resolves(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """Items 2 & 3: moved sibling record matches current slot; corrected unknown text keeps place."""
    h, db = termine_helpers, make_termine_db()
    dt = h.berlin_dt
    src = h.make_source("club")
    cfg = _cfg(tmp_path, places_toml=_KIRCHE + _SAAL)

    # Two sibling records under one event_key; second moves from 18:00 to 19:00 while at Saal.
    load_reading(
        db,
        h.make_reading(
            [
                h.make_record(
                    "fest#1", "Fest", dt(2027, 2, 4, 18), event_key="fest", location_text="Kirche"
                ),
                h.make_record(
                    "fest#2", "Fest", dt(2027, 2, 11, 18), event_key="fest", location_text="Saal"
                ),
            ],
            fetched_at=T0,
        ),
        source=src,
    )
    load_reading(
        db,
        h.make_reading(
            [
                h.make_record(
                    "fest#1", "Fest", dt(2027, 2, 4, 18), event_key="fest", location_text="Kirche"
                ),
                h.make_record(
                    "fest#2", "Fest", dt(2027, 2, 11, 19), event_key="fest", location_text="Saal"
                ),
            ],
            fetched_at=T0 + timedelta(hours=6),
        ),
        source=src,
    )
    # Also load an event whose leading text is unknown, then correct its event.place_id to Kirche.
    load_reading(
        db,
        h.make_reading(
            [h.make_record("corr", "Vortrag", dt(2027, 2, 20, 18), location_text="Alte Kapelle")],
            fetched_at=T0 + timedelta(hours=6),
        ),
        source=src,
    )
    match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)
    kirche_row = db.execute("SELECT id FROM termine.place WHERE slug = %s", ("kirche",)).fetchone()
    saal_row = db.execute("SELECT id FROM termine.place WHERE slug = %s", ("saal",)).fetchone()
    assert kirche_row is not None and saal_row is not None
    kirche_id, saal_id = int(kirche_row[0]), int(saal_row[0])

    pub_corr = compute_public_id("club", "corr")
    correct_event(db, pub_corr, corrected_at=T0 + timedelta(hours=7), place_id=kirche_id)

    occ_places = get_occurrence_places(db)
    saal_matches = [v for v in occ_places.values() if v.printed_text == "Saal"]
    assert len(saal_matches) == 1
    assert (saal_matches[0].place_id, saal_matches[0].not_found) == (saal_id, False)

    corr_matches = [v for v in occ_places.values() if v.printed_text == "Alte Kapelle"]
    assert len(corr_matches) == 1
    assert (corr_matches[0].place_id, corr_matches[0].not_found) == (kirche_id, False)
    assert get_calendar_summary(db, as_of=T0).places_not_found == 0

    # When an occurrence's original slot differs from its present slot, a sibling single-date
    # record at the present slot still supplies that occurrence's printed location.
    recs = [
        DbSourceRecord(
            id=1,
            source_id="club",
            key="fest#1",
            location_text="Kirche",
            starts={"start": {"at": "2027-02-04T18:00:00+01:00"}},
            categories_text=(),
            leads=True,
            last_seen_run_id=1,
        ),
        DbSourceRecord(
            id=2,
            source_id="club",
            key="fest#2",
            location_text="Saal",
            starts={"start": {"at": "2027-02-11T19:00:00+01:00"}},
            categories_text=(),
            leads=False,
            last_seen_run_id=1,
        ),
    ]
    moved_occ = DbOccurrence(
        id=20,
        event_id=1,
        original_starts_on=date(2027, 2, 11),
        original_start_time=time(18, 0),
        starts_on=date(2027, 2, 11),
        starts_at=datetime(2027, 2, 11, 19, 0, tzinfo=BERLIN),
        place_id=None,
        status="confirmed",
    )
    assert occurrence_location_texts(recs, [moved_occ], tz=BERLIN) == {20: "Saal"}
