"""Database and CLI unit tests for termine match, places, categories, joins and status."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from event_feeds import reading_to_json
from malenter.instance import AreaConfig, InstanceConfig, InstanceConfigError
from termine import cli
from termine.corrections import correct_event
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import (
    format_match_report,
    get_joined_events,
    match_instance,
    set_event_join,
)
from termine.rules import JoinInvariantError
from termine.status import format_sources_status, get_calendar_summary, get_sources_status

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)


def _write_neubach_instance(
    tmp_path: Path,
    *,
    with_places: bool = True,
    with_categories: bool = True,
) -> tuple[Path, InstanceConfig]:
    inst = tmp_path / "neubach"
    src_dir = inst / "calendar" / "sources"
    src_dir.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    for sid, name, rank, cat in (
        ("parish", "Kirchengemeinde Neubach", 1, "kirche"),
        ("tourism", "Tourismus Neubach", 3, "veranstaltungen"),
    ):
        (src_dir / f"{sid}.toml").write_text(
            f'id = "{sid}"\n'
            f'name = "{name}"\n'
            f'homepage = "https://{sid}.neubach.example/"\n'
            'format = "ical"\n'
            f'address = "https://{sid}.neubach.example/cal.ics"\n'
            'lane = "direct"\n'
            'every = "6h"\n'
            f"rank = {rank}\n"
            f'feeds = ["alles", "{cat}"]\n'
            f'default_category = "{cat}"\n\n'
            "[terms]\n"
            'licence = "none stated"\n'
            "read_on = 2026-12-25\n"
            'note = "Test."\n\n'
            "[release]\n"
            'by = "Tester"\n'
            "on = 2026-12-25\n",
            encoding="utf-8",
        )
    if with_places:
        (inst / "calendar" / "places.toml").write_text(
            "[[place]]\n"
            'slug = "marienkirche"\n'
            'name = "St.-Marien-Kirche"\n'
            'aliases = ["Marienkirche Neubach"]\n'
            'address = "Kirchweg 1, 99999 Neubach"\n'
            'area = "altbach"\n\n'
            "[[place]]\n"
            'slug = "gemeindesaal"\n'
            'name = "Gemeindesaal"\n'
            "area_open = true\n\n"
            "[[place]]\n"
            'slug = "kapelle-nord"\n'
            'name = "Kapelle Nord"\n'
            "outside = true\n",
            encoding="utf-8",
        )
    if with_categories:
        (inst / "calendar" / "categories.toml").write_text(
            "[[category]]\n"
            'slug = "kirche"\n'
            'name = { de = "Kirche", en = "Church" }\n\n'
            "[[category]]\n"
            'slug = "veranstaltungen"\n'
            'name = { de = "Veranstaltungen", en = "Events" }\n\n'
            "[[rule]]\n"
            'match = "Gottesdienst"\n'
            'category = "kirche"\n',
            encoding="utf-8",
        )
    cfg = InstanceConfig(
        root=inst,
        area=AreaConfig(ars="990550028028", name="Neubach", level="municipality"),
    )
    return inst, cfg


def test_unknown_core_area_refused_and_optional_files_work(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """Item 1: area missing from core.area is refused naming file & entry; missing files work."""
    _, cfg = _write_neubach_instance(tmp_path)
    src = termine_helpers.make_source("parish", rank=1, default_category="kirche")
    db = make_termine_db()
    with pytest.raises(InstanceConfigError, match=r"places\.toml.*marienkirche.*core\.area"):
        match_instance(db, instance=cfg, sources={"parish": src}, as_of=T0)

    # Without places.toml and categories.toml everything works as before.
    _, opt_cfg = _write_neubach_instance(tmp_path / "opt", with_places=False, with_categories=False)
    src_t = termine_helpers.make_source("tourism", rank=3, default_category="veranstaltungen")
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "p1",
                    "Konzert",
                    termine_helpers.berlin_dt(2027, 2, 1, 18, 0),
                    location_text="Festsaal",
                )
            ],
            fetched_at=T0,
        ),
        source=src,
    )
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "t1",
                    "Konzert",
                    termine_helpers.berlin_dt(2027, 2, 1, 18, 0),
                    location_text="Festsaal",
                )
            ],
            fetched_at=T0,
        ),
        source=src_t,
    )
    rep = match_instance(db, instance=opt_cfg, sources={"parish": src, "tourism": src_t}, as_of=T0)
    assert rep.shown_events == 1 and rep.joined_events == 1
    assert len(rep.unmatched_places) == 1
    assert rep.unmatched_places[0].text == "Festsaal"
    assert rep.unmatched_places[0].coming_dates == 1


def test_places_majority_override_categories_corrections_and_joined_events_api(
    tmp_path: Path, make_termine_db: Any, termine_helpers: Any
) -> None:
    """Items 2, 3, 4, 5: majority place + occurrence override, categories, corrected protection, get_joined_events."""
    _, cfg = _write_neubach_instance(tmp_path)
    src_p = termine_helpers.make_source("parish", rank=1, default_category="kirche")
    src_t = termine_helpers.make_source("tourism", rank=3, default_category="veranstaltungen")
    sources = {"parish": src_p, "tourism": src_t}

    db = make_termine_db()
    db.seed_area(level="locality", key_scheme="local", key="990550028028:altbach", name="Altbach")

    # Series of 3 dates: 2 at St.-Marien-Kirche, 1 override at Gemeindesaal.
    series_master = termine_helpers.make_record(
        "s-1",
        "Bibelkreis",
        termine_helpers.berlin_dt(2027, 2, 4, 18, 0),
        location_text="St.-Marien-Kirche",
        rule="FREQ=WEEKLY;COUNT=3",
    )
    series_override = termine_helpers.make_record(
        "s-1#2027-02-11",
        "Bibelkreis",
        termine_helpers.berlin_dt(2027, 2, 11, 18, 0),
        event_key="s-1",
        recurrence_id=termine_helpers.berlin_dt(2027, 2, 11, 18, 0),
        location_text="Gemeindesaal",
    )
    unmatched_ev = termine_helpers.make_record(
        "u-1",
        "Ausflug",
        termine_helpers.berlin_dt(2027, 2, 20, 14, 0),
        location_text="Waldlichtung Nord",
    )
    load_reading(
        db,
        termine_helpers.make_reading([series_master, series_override, unmatched_ev], fetched_at=T0),
        source=src_p,
    )

    # Tourism event with categories_text="Gottesdienst" -> category becomes "kirche",
    # and another tourism event joining Bibelkreis on 2027-02-04.
    t_cat = termine_helpers.make_record(
        "t-cat",
        "Abendandacht",
        termine_helpers.berlin_dt(2027, 2, 21, 18, 0),
        location_text="Kapelle Nord",
        categories_text=("Gottesdienst",),
        url="https://tourism.neubach.example/event/t-cat",
    )
    t_dup = termine_helpers.make_record(
        "t-dup",
        "Bibelkreis",
        termine_helpers.berlin_dt(2027, 2, 4, 18, 0),
        location_text="Marienkirche Neubach",
        url="https://tourism.neubach.example/event/t-dup",
    )
    load_reading(db, termine_helpers.make_reading([t_cat, t_dup], fetched_at=T0), source=src_t)

    # Protect u-1's category via correct_event -> must NOT be overwritten by match.
    u1_pub = compute_public_id("parish", "u-1")
    correct_event(db, u1_pub, corrected_at=T0 + timedelta(minutes=5), category="veranstaltungen")

    rep = match_instance(db, instance=cfg, sources=sources, as_of=T0)
    assert rep.open_area_places == ("gemeindesaal",)
    assert [(u.text, u.coming_dates) for u in rep.unmatched_places] == [("Waldlichtung Nord", 1)]
    assert rep.joins_created == 1

    place_ids = dict(db.execute("SELECT slug, id FROM termine.place").fetchall())
    # Protect u-1's place_id via correct_event -> must NOT be overwritten by a subsequent match.
    correct_event(
        db, u1_pub, corrected_at=T0 + timedelta(minutes=10), place_id=place_ids["gemeindesaal"]
    )
    rep_after_place_corr = match_instance(
        db, instance=cfg, sources=sources, as_of=T0 + timedelta(minutes=15)
    )
    assert rep_after_place_corr.unmatched_places == ()
    assert db.execute(
        "SELECT place_id FROM termine.event WHERE public_id = %s", (u1_pub,)
    ).fetchone() == (place_ids["gemeindesaal"],)
    s1_pub = compute_public_id("parish", "s-1")
    assert db.execute(
        "SELECT place_id FROM termine.event WHERE public_id = %s", (s1_pub,)
    ).fetchone() == (place_ids["marienkirche"],)
    occ_places = db.execute(
        """
        SELECT o.starts_on, o.place_id
        FROM termine.occurrence o JOIN termine.event e ON e.id = o.event_id
        WHERE e.public_id = %s ORDER BY o.starts_on
        """,
        (s1_pub,),
    ).fetchall()
    assert occ_places == [
        (datetime(2027, 2, 4).date(), None),
        (datetime(2027, 2, 11).date(), place_ids["gemeindesaal"]),
        (datetime(2027, 2, 18).date(), None),
    ]

    # Category mapped by rule for t-cat, protected for u-1.
    assert db.execute(
        "SELECT category FROM termine.event WHERE public_id = %s",
        (compute_public_id("tourism", "t-cat"),),
    ).fetchone() == ("kirche",)
    assert db.execute(
        "SELECT category FROM termine.event WHERE public_id = %s", (u1_pub,)
    ).fetchone() == ("veranstaltungen",)

    # Item 5: get_joined_events returns every shown event mapped to its joined events.
    joined_map = get_joined_events(db, sources=sources)
    assert set(joined_map) == {s1_pub, u1_pub, compute_public_id("tourism", "t-cat")}
    assert len(joined_map[s1_pub]) == 1
    ref = joined_map[s1_pub][0]
    assert ref.source_id == "tourism"
    assert ref.public_id == compute_public_id("tourism", "t-dup")
    assert ref.address == "https://tourism.neubach.example/event/t-dup"
    assert joined_map[u1_pub] == ()

    # Item 4: set_event_join enforces non-self and non-chain invariants; undoing sets NULL cleanly.
    s1_id = int(
        db.execute("SELECT id FROM termine.event WHERE public_id = %s", (s1_pub,)).fetchone()[0]
    )
    t_dup_id = int(
        db.execute(
            "SELECT id FROM termine.event WHERE public_id = %s",
            (compute_public_id("tourism", "t-dup"),),
        ).fetchone()[0]
    )
    u1_id = int(
        db.execute("SELECT id FROM termine.event WHERE public_id = %s", (u1_pub,)).fetchone()[0]
    )
    with pytest.raises(JoinInvariantError, match="itself"):
        set_event_join(db, s1_id, s1_id)
    with pytest.raises(JoinInvariantError, match="already joined"):
        set_event_join(db, u1_id, t_dup_id)
    with pytest.raises(JoinInvariantError, match="is joined into it"):
        set_event_join(db, s1_id, u1_id)

    set_event_join(db, t_dup_id, None, updated_at=T0 + timedelta(hours=1))
    assert db.execute(
        "SELECT joined_into FROM termine.event WHERE id = %s", (t_dup_id,)
    ).fetchone() == (None,)


def test_cli_match_dry_run_load_no_match_and_status_counts(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Items 11 & 12: --dry-run changes nothing & prints same report; load --no-match vs default; status."""
    inst, cfg = _write_neubach_instance(tmp_path)
    readings = tmp_path / "readings"
    readings.mkdir()
    (readings / "parish.json").write_text(
        reading_to_json(
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "p1",
                        "Konzert",
                        termine_helpers.berlin_dt(2027, 3, 5, 19, 0),
                        location_text="St.-Marien-Kirche",
                    ),
                    termine_helpers.make_record(
                        "p2",
                        "Wanderung",
                        termine_helpers.berlin_dt(2027, 3, 6, 10, 0),
                        location_text="Unbekannter Treffpunkt",
                    ),
                ],
                fetched_at=T0,
            )
        ),
        encoding="utf-8",
    )
    (readings / "tourism.json").write_text(
        reading_to_json(
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "t1",
                        "Konzert",
                        termine_helpers.berlin_dt(2027, 3, 5, 19, 0),
                        location_text="Marienkirche Neubach",
                    )
                ],
                fetched_at=T0,
            )
        ),
        encoding="utf-8",
    )

    db = make_termine_db()
    db.seed_area(level="locality", key_scheme="local", key="990550028028:altbach", name="Altbach")

    class _ConnCtx:
        def __enter__(self) -> Any:
            return db

        def __exit__(self, *_exc: object) -> None:
            return None

    monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://u:p@127.0.0.1/t")
    monkeypatch.setattr(psycopg, "connect", lambda *_a, **_kw: _ConnCtx())

    # 1. load --no-match loads events without running match.
    assert (
        cli.main(["load", "--instance", str(inst), "--readings", str(readings), "--no-match"]) == 0
    )
    capsys.readouterr()
    assert db.execute("SELECT count(*) FROM termine.place").fetchone() == (0,)
    assert db.execute(
        "SELECT count(*) FROM termine.event WHERE joined_into IS NOT NULL"
    ).fetchone() == (0,)

    # 2. match --dry-run changes NOTHING and prints the EXACT SAME report as live match!
    snap_before = db.snapshot_tables()
    assert cli.main(["match", "--instance", str(inst), "--dry-run", "--as-of", T0.isoformat()]) == 0
    dry_out = capsys.readouterr().out
    assert db.snapshot_tables() == snap_before

    assert cli.main(["match", "--instance", str(inst), "--as-of", T0.isoformat()]) == 0
    live_out = capsys.readouterr().out
    assert dry_out == live_out
    assert "shown=2 joined=1" in live_out
    assert "Unbekannter Treffpunkt" in live_out

    # 3. load WITHOUT --no-match runs match automatically at its end.
    assert cli.main(["load", "--instance", str(inst), "--readings", str(readings)]) == 0
    load_out = capsys.readouterr().out
    assert "match: shown=2 joined=1" in load_out

    # 4. status reports shown, joined and places_not_found in both human and JSON output.
    assert cli.main(["status", "--instance", str(inst), "--as-of", T0.isoformat()]) == 0
    status_text = capsys.readouterr().out
    assert "shown=2 joined=1 places_not_found=1" in status_text

    assert cli.main(["status", "--instance", str(inst), "--json", "--as-of", T0.isoformat()]) == 0
    status_json = {row["source_id"]: row for row in json.loads(capsys.readouterr().out)}
    assert status_json["parish"]["shown_events"] == 2
    assert status_json["parish"]["joined_events"] == 0
    assert status_json["parish"]["places_not_found"] == 1
    assert status_json["tourism"]["shown_events"] == 0
    assert status_json["tourism"]["joined_events"] == 1
    assert status_json["tourism"]["places_not_found"] == 0

    summary = get_calendar_summary(db, as_of=T0)
    assert (summary.shown_events, summary.joined_events, summary.places_not_found) == (2, 1, 1)
    assert format_match_report(
        match_instance(db, instance=cfg, sources=cli.load_all_calendar_sources(inst), as_of=T0)
    ).startswith("match: shown=2 joined=1")
    assert "total: shown=2 joined=1 places_not_found=1" in format_sources_status(
        get_sources_status(db, cli.load_all_calendar_sources(inst), as_of=T0),
        summary=summary,
    )
