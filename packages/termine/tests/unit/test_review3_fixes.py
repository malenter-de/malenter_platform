"""Reproducing tests for review findings F1, F2, F3, F4 and F5."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

import termine.match as termine_match
from malenter.instance import AreaConfig, InstanceConfig
from termine.corrections import correct_event
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import get_occurrence_places, match_instance
from termine.rules import MatchEvent, MatchOccurrence, decide_matches
from termine.status import (
    format_sources_status,
    get_calendar_summary,
    get_sources_status,
    statuses_to_json,
)

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
BERLIN = ZoneInfo("Europe/Berlin")

_KIRCHE = '[[place]]\nslug = "kirche"\nname = "Kirche"\narea_open = true\n'
_SAAL = '[[place]]\nslug = "saal"\nname = "Saal"\narea_open = true\n'


def _cfg(root: Path, places_toml: str) -> InstanceConfig:
    (root / "calendar").mkdir(parents=True, exist_ok=True)
    (root / "calendar" / "places.toml").write_text(places_toml, encoding="utf-8")
    return InstanceConfig(
        root=root,
        area=AreaConfig(ars="990550028028", name="Neubach", level="municipality"),
    )


def _load_one(
    h: Any,
    db: Any,
    src: Any,
    key: str,
    title: str,
    dt: Any,
    loc: str,
    *,
    at: datetime = T0,
    **kwargs: Any,
) -> None:
    load_reading(
        db,
        h.make_reading(
            [h.make_record(key, title, dt, location_text=loc, **kwargs)],
            fetched_at=at,
        ),
        source=src,
    )


def test_f1_event_corrected_to_no_place_stays_none_on_every_date(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F1: correcting event.place_id to None keeps every matching date at None (not Kirche)."""
    h, db = termine_helpers, make_termine_db()
    src = h.make_source("club")
    cfg = _cfg(tmp_path, _KIRCHE)

    # Single-date event corrected to place_id=None.
    _load_one(h, db, src, "a", "Chor", h.berlin_dt(2027, 2, 4, 18), "Kirche")
    match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)
    pub_a = compute_public_id("club", "a")
    correct_event(db, pub_a, place_id=None, corrected_at=T0)
    match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)

    assert db.execute("SELECT place_id FROM termine.occurrence").fetchall() == [(None,)]
    occ_places = list(get_occurrence_places(db).values())
    assert [(v.place_id, v.not_found) for v in occ_places] == [(None, False)]

    # Series corrected to place_id=None: even before match runs again, get_occurrence_places is None.
    db2 = make_termine_db()
    _load_one(
        h,
        db2,
        src,
        "s",
        "Probe",
        h.berlin_dt(2027, 2, 4, 18),
        "Kirche",
        rule="FREQ=WEEKLY;COUNT=3",
    )
    match_instance(db2, instance=cfg, sources={"club": src}, as_of=T0)
    correct_event(db2, compute_public_id("club", "s"), place_id=None, corrected_at=T0)
    assert {v.place_id for v in get_occurrence_places(db2).values()} == {None}
    assert {v.not_found for v in get_occurrence_places(db2).values()} == {False}


def test_f2_known_place_vs_unresolved_printed_place_is_listed_likely(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F2: same title and start with one declared place and one unresolved printed text is likely."""
    h, db = termine_helpers, make_termine_db()
    src_a = h.make_source("a", rank=1)
    src_b = h.make_source("b", rank=3)
    _load_one(h, db, src_a, "x", "Orgelkonzert", h.berlin_dt(2027, 2, 4, 18), "Kirche")
    _load_one(h, db, src_b, "y", "Orgelkonzert", h.berlin_dt(2027, 2, 4, 18), "Ev. Kirche Neubach")

    rep = match_instance(
        db, instance=_cfg(tmp_path, _KIRCHE), sources={"a": src_a, "b": src_b}, as_of=T0
    )
    assert rep.joined_events == 0
    assert len(rep.likely_duplicates) == 1
    dup = rep.likely_duplicates[0]
    assert dup.day == date(2027, 2, 4)
    assert dup.differs == ("place_unresolved",)
    assert "b" in dup.detail


def test_f3_concurrent_correction_during_match_is_preserved(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F3: a correction committed while match runs is not overwritten, and live match locks rows."""
    h, db = termine_helpers, make_termine_db()
    src = h.make_source("club")
    _load_one(h, db, src, "a", "Chor", h.berlin_dt(2027, 2, 4, 18), "Kirche")

    match_instance(db, instance=_cfg(tmp_path, _SAAL), sources={"club": src}, as_of=T0)
    saal_row = db.execute("SELECT id FROM termine.place WHERE slug = %s", ("saal",)).fetchone()
    assert saal_row is not None
    saal_id = int(saal_row[0])

    # Dry-run must not lock rows; live match must lock termine.event rows FOR UPDATE.
    cfg_both = _cfg(tmp_path, _KIRCHE + _SAAL)
    db.sql_log.clear()
    match_instance(db, instance=cfg_both, sources={"club": src}, as_of=T0, dry_run=True)
    assert not any("FOR UPDATE" in q for q in db.sql_log)

    orig_decide = termine_match.decide_matches

    def _concurrent_correct(*args: Any, **kwargs: Any) -> Any:
        correct_event(db, compute_public_id("club", "a"), place_id=saal_id, corrected_at=T0)
        return orig_decide(*args, **kwargs)

    db.sql_log.clear()
    monkeypatch.setattr(termine_match, "decide_matches", _concurrent_correct)
    match_instance(db, instance=cfg_both, sources={"club": src}, as_of=T0)
    monkeypatch.setattr(termine_match, "decide_matches", orig_decide)
    live_sql = list(db.sql_log)

    # Subsequent run must keep the corrected Saal place, and live match locked termine.event.
    match_instance(db, instance=cfg_both, sources={"club": src}, as_of=T0)
    assert db.execute("SELECT place_id FROM termine.event").fetchone() == (saal_id,)
    assert any("FROM termine.event" in q and "FOR UPDATE" in q for q in live_sql)


def test_f4_leader_present_slot_and_title_plus_start_differs(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F4: candidate matching leader's moved present time joins; title+start diff reports both."""
    h, db = termine_helpers, make_termine_db()
    src_a = h.make_source("a", rank=1)
    src_b = h.make_source("b", rank=3)

    # Leader series has a RECURRENCE-ID override moving Feb 11 from 18:00 to 19:00
    # (original_start_time stays 18:00 while present starts_at is 19:00); candidate lists 19:00.
    load_reading(
        db,
        h.make_reading(
            [
                h.make_record(
                    "x",
                    "Chor",
                    h.berlin_dt(2027, 2, 4, 18),
                    location_text="Kirche",
                    rule="FREQ=WEEKLY;COUNT=2",
                ),
                h.make_record(
                    "x#2027-02-11",
                    "Chor",
                    h.berlin_dt(2027, 2, 11, 19),
                    event_key="x",
                    recurrence_id=h.berlin_dt(2027, 2, 11, 18),
                    location_text="Kirche",
                ),
            ],
            fetched_at=T0,
        ),
        source=src_a,
    )
    _load_one(h, db, src_b, "y", "Chor", h.berlin_dt(2027, 2, 11, 19), "Kirche", at=T0)
    rep = match_instance(
        db, instance=_cfg(tmp_path, _KIRCHE), sources={"a": src_a, "b": src_b}, as_of=T0
    )
    assert rep.joined_events == 1

    # Same place on a shared day where BOTH title and start differ -> differs == ("title", "start").
    day = date(2027, 4, 10)
    ev1 = MatchEvent(
        event_id=1,
        public_id=compute_public_id("a", "k1"),
        source_id="a",
        source_rank=1,
        event_key="k1",
        title="Frühlingskonzert",
        place_id=1,
        location_text="Kirche",
        council_meeting=None,
        current_joined_into=None,
        occurrences=(
            MatchOccurrence(
                1, day, time(18, 0), day, datetime(2027, 4, 10, 18, 0, tzinfo=BERLIN), "confirmed"
            ),
        ),
    )
    ev2 = MatchEvent(
        event_id=2,
        public_id=compute_public_id("b", "k2"),
        source_id="b",
        source_rank=2,
        event_key="k2",
        title="Abendmusik",
        place_id=1,
        location_text="Kirche",
        council_meeting=None,
        current_joined_into=None,
        occurrences=(
            MatchOccurrence(
                2, day, time(20, 0), day, datetime(2027, 4, 10, 20, 0, tzinfo=BERLIN), "confirmed"
            ),
        ),
    )
    decision = decide_matches([ev1, ev2], as_of=T0)
    assert len(decision.likely_duplicates) == 1
    assert decision.likely_duplicates[0].differs == ("title", "start")


def test_f5_status_scans_once_and_does_not_sum_shared_unmatched_places(
    make_termine_db: Any, termine_helpers: Any
) -> None:
    """F5: get_sources_status scans once for N sources; totals do not sum shared unknown venues."""
    h, db = termine_helpers, make_termine_db()
    sources = {f"s{i}": h.make_source(f"s{i}", rank=1) for i in range(10)}
    for sid, src in sources.items():
        _load_one(h, db, src, "x", f"Event {sid}", h.berlin_dt(2027, 2, 4, 18), "Wald")

    db.sql_log.clear()
    statuses = get_sources_status(db, sources, as_of=T0)
    occ_scans = sum("FROM termine.occurrence ORDER BY" in q for q in db.sql_log)
    assert occ_scans == 1, f"expected 1 full occurrence scan for 10 sources, got {occ_scans}"

    summary = get_calendar_summary(db, as_of=T0)
    assert summary.places_not_found == 1

    # Without summary, format_sources_status must not print a bogus summed places_not_found=10.
    table_no_summary = format_sources_status(statuses)
    assert "places_not_found=10" not in table_no_summary

    # With summary, statuses_to_json includes deduplicated calendar totals.
    with_summary_json = json.loads(statuses_to_json(statuses, summary=summary))
    assert with_summary_json["total"]["places_not_found"] == 1
    assert with_summary_json["total"]["shown_events"] == 10
    assert len(with_summary_json["sources"]) == 10
