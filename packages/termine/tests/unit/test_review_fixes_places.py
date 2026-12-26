"""Reproducing tests for review 1 findings F2, F3, F5 and F9 (places, occurrences, status)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig, InstanceConfig
from termine import match as termine_match
from termine.corrections import correct_event
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import match_instance
from termine.status import get_calendar_summary

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)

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


def _pid(db: Any, slug: str) -> int:
    row = db.execute("SELECT id FROM termine.place WHERE slug = %s", (slug,)).fetchone()
    assert row is not None
    return int(row[0])


def _occ_places(db: Any, pub: Any) -> dict[date, int | None]:
    rows = db.execute(
        "SELECT o.starts_on, o.place_id FROM termine.occurrence o "
        "JOIN termine.event e ON e.id = o.event_id WHERE e.public_id = %s ORDER BY o.starts_on",
        (pub,),
    ).fetchall()
    return dict(rows)


def _series_records(h: Any, *, override_loc: str | None) -> list[Any]:
    recs = [
        h.make_record(
            "s",
            "Chor",
            h.berlin_dt(2027, 2, 4, 18),
            location_text="Kirche",
            rule="FREQ=WEEKLY;COUNT=4",
        )
    ]
    if override_loc is not None:
        recs.append(
            h.make_record(
                "s#2027-02-11",
                "Chor",
                h.berlin_dt(2027, 2, 11, 18),
                event_key="s",
                recurrence_id=h.berlin_dt(2027, 2, 11, 18),
                location_text=override_loc,
            )
        )
    return recs


def test_f2_dropped_override_returns_date_to_series_place(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F2: once a source drops a single-date exception, the date returns to the series place."""
    h = termine_helpers
    cfg = _neubach_cfg(tmp_path)
    src = h.make_source("club")
    db = make_termine_db()

    load_reading(
        db, h.make_reading(_series_records(h, override_loc="Saal"), fetched_at=T0), source=src
    )
    match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)
    pub = compute_public_id("club", "s")
    assert _occ_places(db, pub)[date(2027, 2, 11)] == _pid(db, "saal")

    for hours in (7, 14, 21):
        t = T0 + timedelta(hours=hours)
        load_reading(
            db, h.make_reading(_series_records(h, override_loc=None), fetched_at=t), source=src
        )
        match_instance(db, instance=cfg, sources={"club": src}, as_of=t)

    assert _occ_places(db, pub)[date(2027, 2, 11)] is None


def test_f3_unknown_place_of_single_date_distinguished_from_event_place(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F3: te-publish can distinguish a single date at an unknown venue from the event's venue."""
    h = termine_helpers
    cfg = _neubach_cfg(tmp_path)
    src = h.make_source("club")
    db = make_termine_db()

    load_reading(
        db,
        h.make_reading(_series_records(h, override_loc="Waldlichtung"), fetched_at=T0),
        source=src,
    )
    rep = match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)
    assert [u.text for u in rep.unmatched_places] == ["Waldlichtung"]

    get_occ_places = getattr(termine_match, "get_occurrence_places", None)
    assert callable(get_occ_places), "termine.match.get_occurrence_places must exist for te-publish"

    occ_rows = db.execute(
        "SELECT id, starts_on FROM termine.occurrence ORDER BY starts_on"
    ).fetchall()
    by_day = {row[1]: int(row[0]) for row in occ_rows}
    resolved = get_occ_places(db)
    known = resolved[by_day[date(2027, 2, 4)]]
    unknown = resolved[by_day[date(2027, 2, 11)]]

    assert known.place_id == _pid(db, "kirche")
    assert known.not_found is False
    assert unknown.place_id is None
    assert unknown.printed_text == "Waldlichtung"
    assert unknown.not_found is True


def test_f5_corrected_event_place_keeps_single_date_exceptions(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F5: correcting event.place_id still lets a single date with another text get its own place."""
    h = termine_helpers
    cfg = _neubach_cfg(tmp_path)
    src = h.make_source("club")
    db = make_termine_db()

    load_reading(
        db, h.make_reading(_series_records(h, override_loc=None), fetched_at=T0), source=src
    )
    match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)
    pub = compute_public_id("club", "s")
    correct_event(db, pub, corrected_at=T0, place_id=_pid(db, "kirche"))

    t = T0 + timedelta(hours=7)
    load_reading(
        db, h.make_reading(_series_records(h, override_loc="Saal"), fetched_at=t), source=src
    )
    match_instance(db, instance=cfg, sources={"club": src}, as_of=t)
    assert _occ_places(db, pub)[date(2027, 2, 11)] == _pid(db, "saal")
    assert _occ_places(db, pub)[date(2027, 2, 4)] is None


def test_f9_status_does_not_report_known_places_as_not_found_after_no_match(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """F9: status checks termine.place before marking an unmatched event's place as not found."""
    h = termine_helpers
    cfg = _neubach_cfg(tmp_path)
    src = h.make_source("club")
    db = make_termine_db()

    match_instance(db, instance=cfg, sources={"club": src}, as_of=T0)
    load_reading(
        db, h.make_reading(_series_records(h, override_loc=None), fetched_at=T0), source=src
    )
    assert get_calendar_summary(db, as_of=T0).places_not_found == 0
