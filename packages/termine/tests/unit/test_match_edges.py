"""Edges of ``match`` and ``load``: missing files, dates without a place, and the time of writing."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from event_feeds import reading_to_json
from malenter.instance import AreaConfig, InstanceConfig, InstanceConfigError
from termine import cli
from termine.corrections import correct_event
from termine.load import load_reading
from termine.match import match_instance

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
ARS = "990550028028"
KIRCHE = '[[place]]\nslug = "kirche"\nname = "Kirche"\narea_open = true\n'
SAAL = '[[place]]\nslug = "saal"\nname = "Saal"\narea_open = true\n'


def _instance(root: Path, places: str | None = KIRCHE) -> InstanceConfig:
    (root / "calendar").mkdir(parents=True, exist_ok=True)
    if places is not None:
        (root / "calendar" / "places.toml").write_text(places, encoding="utf-8")
    return InstanceConfig(root=root, area=AreaConfig(ars=ARS, name="Neubach", level="municipality"))


def _load(h: Any, db: Any, src: Any, *records: Any, at: datetime = T0) -> None:
    load_reading(db, h.make_reading(list(records), fetched_at=at), source=src)


def _cli_load_args(
    tmp_path: Path, db: Any, h: Any, monkeypatch: pytest.MonkeyPatch, places: str | None
) -> list[str]:
    inst = tmp_path / "neubach"
    (inst / "calendar" / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{ARS}"\nname = "Neubach"\nlevel = "municipality"\n', encoding="utf-8"
    )
    (inst / "calendar" / "sources" / "parish.toml").write_text(
        """id = "parish"
name = "Parish"
homepage = "https://parish.example/"
format = "ical"
address = "https://parish.example/c.ics"
lane = "direct"
every = "6h"
rank = 1
feeds = ["alles", "kirche"]
default_category = "kirche"

[terms]
licence = "none stated"
read_on = 2026-12-25
note = "Test."

[release]
by = "Tester"
on = 2026-12-25
""",
        encoding="utf-8",
    )
    if places is not None:
        (inst / "calendar" / "places.toml").write_text(places, encoding="utf-8")
    readings = tmp_path / "readings"
    readings.mkdir()
    reading = h.make_reading(
        [h.make_record("p", "Chor", h.berlin_dt(2027, 2, 4, 18))], fetched_at=T0
    )
    (readings / "parish.json").write_text(reading_to_json(reading), encoding="utf-8")

    class _ConnCtx:
        def __enter__(self) -> Any:
            return db

        def __exit__(self, *_exc: object) -> None:
            return None

    monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://u:p@127.0.0.1/t")
    monkeypatch.setattr(psycopg, "connect", lambda *_a, **_k: _ConnCtx())
    return ["load", "--instance", str(inst), "--readings", str(readings)]


def test_load_without_places_file_accepts_another_area_name(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without ``places.toml`` no area is seeded, so the name in ``core.area`` is not compared."""
    db = make_termine_db()
    db.seed_area(level="municipality", key_scheme="ars", key=ARS, ars=ARS, name="Gemeinde Neubach")
    assert cli.main(_cli_load_args(tmp_path, db, termine_helpers, monkeypatch, None)) == 0


def test_broken_places_file_stops_load_before_anything_is_stored(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = make_termine_db()
    args = _cli_load_args(tmp_path, db, termine_helpers, monkeypatch, '[[place]]\nslug = "x"\n')
    assert cli.main(args) == 1
    assert db.execute("SELECT count(*) FROM termine.run").fetchone()[0] == 0


def test_event_without_source_record_keeps_its_places(tmp_path: Path, make_termine_db: Any) -> None:
    """An event from a proposal has no printed place that could replace the released one."""
    db = make_termine_db()
    inst = _instance(tmp_path, KIRCHE + SAAL)
    match_instance(db, instance=inst, sources={}, as_of=T0)
    pids = dict(db.execute("SELECT slug, id FROM termine.place").fetchall())
    event_id = db.execute(
        "INSERT INTO termine.event (public_id, title, category, place_id, origin, read_by_model, "
        "released_by, corrected, updated_at) "
        "VALUES (%s, 'Fest', 'vereine', %s, 'submission', false, 'person', %s, %s) RETURNING id",
        (uuid.uuid4(), pids["kirche"], [], T0),
    ).fetchone()[0]
    db.execute(
        "INSERT INTO termine.occurrence (event_id, original_starts_on, starts_on, "
        "status, place_id) VALUES (%s, '2027-02-04', '2027-02-04', 'confirmed', %s)",
        (event_id, pids["saal"]),
    )
    report = match_instance(db, instance=inst, sources={}, as_of=T0 + timedelta(hours=1))
    assert report.events_updated == 0
    assert db.execute("SELECT place_id FROM termine.event").fetchone()[0] == pids["kirche"]
    assert db.execute("SELECT place_id FROM termine.occurrence").fetchone()[0] == pids["saal"]


def test_date_without_printed_place_has_no_say_in_the_events_place(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    h, db = termine_helpers, make_termine_db()
    parish, tourism = h.make_source("parish", rank=1), h.make_source("tourism", rank=3)
    moved = h.make_record(
        "s#2",
        "Chor",
        h.berlin_dt(2027, 2, 11, 19),
        event_key="s",
        recurrence_id=h.berlin_dt(2027, 2, 11, 18),
        location_text=None,
    )
    series = h.make_record(
        "s",
        "Chor",
        h.berlin_dt(2027, 2, 4, 18),
        location_text="Kirche",
        rule="FREQ=WEEKLY;COUNT=2",
    )
    _load(h, db, parish, series, moved)
    _load(
        h,
        db,
        tourism,
        h.make_record("t", "Chor", h.berlin_dt(2027, 2, 4, 18), location_text="Kirche"),
    )
    report = match_instance(
        db,
        instance=_instance(tmp_path),
        sources={"parish": parish, "tourism": tourism},
        as_of=T0,
    )
    assert report.joined_events == 1


def test_match_command_writes_the_real_time_not_as_of(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--as-of`` judges which dates are coming; it is not the time of the change."""
    db = make_termine_db()
    load_args = _cli_load_args(tmp_path, db, termine_helpers, monkeypatch, KIRCHE)
    assert cli.main([*load_args, "--no-match"]) == 0
    db.execute("UPDATE termine.event SET category = 'vereine'")
    before = datetime.now(UTC)
    args = ["match", "--instance", load_args[2], "--as-of", "2027-01-31T00:00:00+00:00"]
    assert cli.main(args) == 0
    category, updated_at = db.execute("SELECT category, updated_at FROM termine.event").fetchone()
    assert category == "kirche"
    assert before <= updated_at <= datetime.now(UTC)


def test_two_events_of_one_source_may_join_the_same_leader(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """Only council meetings are kept apart under a shared leader."""
    h, db = termine_helpers, make_termine_db()
    parish, tourism = h.make_source("parish", rank=1), h.make_source("tourism", rank=3)
    dates = [h.berlin_dt(2027, 2, 4, 18), h.berlin_dt(2027, 2, 11, 18)]
    _load(
        h,
        db,
        parish,
        h.make_record("s", "Chor", dates[0], location_text="Kirche", rule="FREQ=WEEKLY;COUNT=2"),
    )
    singles = [
        h.make_record(f"t{i}", "Chor", d, location_text="Kirche") for i, d in enumerate(dates)
    ]
    _load(h, db, tourism, *singles)
    report = match_instance(
        db,
        instance=_instance(tmp_path),
        sources={"parish": parish, "tourism": tourism},
        as_of=T0,
    )
    assert (report.shown_events, report.joined_events) == (1, 2)


def test_undeclared_default_category_is_refused(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    inst = _instance(tmp_path)
    (inst.root / "calendar" / "categories.toml").write_text(
        '[[category]]\nslug = "kirche"\nname = { de = "Kirche", en = "Church" }\n', encoding="utf-8"
    )
    src = termine_helpers.make_source("club", default_category="sport")
    with pytest.raises(InstanceConfigError, match="sport"):
        match_instance(make_termine_db(), instance=inst, sources={"club": src}, as_of=T0)


def test_place_put_back_into_the_file_is_declared_again(
    tmp_path: Path, make_termine_db: Any
) -> None:
    db = make_termine_db()
    for text, declared in ((KIRCHE + SAAL, 1), (KIRCHE, 0), (KIRCHE + SAAL, 1)):
        match_instance(db, instance=_instance(tmp_path, text), sources={}, as_of=T0)
        row = db.execute("SELECT declared FROM termine.place WHERE slug = 'saal'").fetchone()
        assert row[0] == declared


def test_corrected_category_leaves_updated_at_alone(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    h, db = termine_helpers, make_termine_db()
    src = h.make_source("club", default_category="vereine")
    _load(h, db, src, h.make_record("s", "Chor", h.berlin_dt(2027, 2, 4, 18)))
    public_id = db.execute("SELECT public_id FROM termine.event").fetchone()[0]
    correct_event(db, public_id, category="kirche", corrected_at=T0)
    report = match_instance(
        db,
        instance=_instance(tmp_path),
        sources={"club": src},
        as_of=T0 + timedelta(hours=1),
    )
    assert report.events_updated == 0
    row = db.execute("SELECT category, updated_at FROM termine.event").fetchone()
    assert row == ("kirche", T0)
