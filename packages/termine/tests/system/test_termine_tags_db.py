"""PostgreSQL system tests for migration 0041 and end-to-end calendar topic tags."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from event_feeds import reading_to_json
from malenter import db
from malenter.register import register_datasets
from termine.corrections import correct_event
from termine.ics_verify import parse_with_icalendar, parse_with_wire_parser
from termine.identity import compute_public_id
from termine.match import set_event_join

pytestmark = pytest.mark.system


def _run_cli(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(
        [sys.executable, "-m", "termine", *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, (
        f"termine {args!r} failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    )
    return res


def _write_instance(tmp_path: Path) -> Path:
    inst = tmp_path / "neubach"
    src_dir = inst / "calendar" / "sources"
    src_dir.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        """
state = "SH"

[area]
ars = "990550028028"
name = "Neubach"
level = "municipality"

[portals.termine]
site = "https://kalender.neubach.example"

[datasets.termine]
title = "Termine Neubach"
description = "Öffentliche Termine in Neubach."
licence = "CC-BY-4.0"
cadence = "daily"
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "feeds.toml").write_text(
        """
[[feed]]
slug = "alles"
group = "all"
title = { de = "Alles in Neubach", en = "All in Neubach" }
description = { de = "Alle Termine.", en = "All dates." }

[[feed]]
slug = "veranstaltungen"
group = "topic"
title = { de = "Veranstaltungen", en = "Events" }
description = { de = "Veranstaltungen.", en = "Events." }
categories = ["veranstaltungen"]
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "categories.toml").write_text(
        """
[[category]]
slug = "veranstaltungen"
name = { de = "Veranstaltungen", en = "Events" }
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "tags.toml").write_text(
        """
[[tag]]
slug = "musik"
name = { de = "Musik", en = "Music" }
source_categories = ["Live Musik"]
title_parts = ["konzert"]
not_title = ["ausschuss"]

[[tag]]
slug = "kultur"
name = { de = "Kultur und Bühne", en = "Culture and stage" }
source_categories = ["Theater"]
title_parts = ["lesung"]

[[tag]]
slug = "feste"
name = { de = "Feste", en = "Festivals" }
title_words = ["sommerfest"]
""",
        encoding="utf-8",
    )
    for sid, name, rank in (
        ("club", "Kulturverein Neubach", 1),
        ("tourism", "Tourismus Neubach", 2),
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
            'feeds = ["alles", "veranstaltungen"]\n'
            'default_category = "veranstaltungen"\n\n'
            "[terms]\n"
            'licence = "none stated"\n'
            "read_on = 2026-12-25\n"
            'note = "Test."\n'
            f'note_de = "Öffentlicher Kalender von {name}."\n'
            f'note_en = "Public calendar of {name}."\n\n'
            "[release]\n"
            'by = "Tester"\n'
            "on = 2026-12-25\n",
            encoding="utf-8",
        )
    return inst


@pytest.mark.timeout(60)
def test_termine_tags_match_correct_release_and_publish_on_postgres(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """Migration 0041 stores, releases, freezes and publishes tags with stable LAST-MODIFIED/SEQUENCE."""
    db.upgrade(database_url, "head")
    inst_dir = _write_instance(tmp_path)
    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    t1 = t0 + timedelta(hours=2)
    t2 = t1 + timedelta(hours=2)

    readings = tmp_path / "readings"
    readings.mkdir()
    r_club = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "club-1",
                "Sommerfest am Teich",
                termine_helpers.berlin_dt(2027, 2, 10, 15, 0),
                url="https://club.neubach.example/1",
            ),
            termine_helpers.make_record(
                "club-2",
                "Autorenlesung im Saal",
                termine_helpers.berlin_dt(2027, 2, 12, 19, 0),
                url="https://club.neubach.example/2",
            ),
        ],
        fetched_at=t0,
        address="https://club.neubach.example/cal.ics",
    )
    r_tourism = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "tour-1",
                "Sommerfest am Teich",
                termine_helpers.berlin_dt(2027, 2, 10, 15, 0),
                url="https://tourism.neubach.example/1",
                categories_text=("Live Musik",),
            ),
        ],
        fetched_at=t0,
        address="https://tourism.neubach.example/cal.ics",
    )
    (readings / "club.json").write_text(reading_to_json(r_club), encoding="utf-8")
    (readings / "tourism.json").write_text(reading_to_json(r_tourism), encoding="utf-8")

    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        register_datasets(conn, inst_dir)
        conn.commit()

    load_res = _run_cli(
        ["load", "--instance", str(inst_dir), "--readings", str(readings)], cli_database_env
    )
    assert "tags: with_tags=2 without_tags=0" in load_res.stdout

    pub_club1 = compute_public_id("club", "club-1")
    pub_club2 = compute_public_id("club", "club-2")
    pub_tour1 = compute_public_id("tourism", "tour-1")

    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        ids = {
            str(public_id): event_id
            for public_id, event_id in conn.execute("SELECT public_id, id FROM termine.event")
        }
        # Ensure join exists (load already joined equal titles; idempotent if already joined).
        set_event_join(conn, ids[str(pub_tour1)], ids[str(pub_club1)], updated_at=t0)
        conn.commit()
        tags_c1 = conn.execute(
            "SELECT tags FROM termine.event WHERE public_id = %s", (pub_club1,)
        ).fetchone()
        assert tags_c1 == (["musik", "feste"],)

    rel_out = tmp_path / "releases"
    _run_cli(
        [
            "release",
            "--instance",
            str(inst_dir),
            "--released-by",
            "Tester",
            "--out",
            str(rel_out),
            "--as-of",
            t1.isoformat(),
        ],
        cli_database_env,
    )
    pub_out = tmp_path / "webroot"
    _run_cli(
        [
            "publish",
            "--instance",
            str(inst_dir),
            "--out",
            str(pub_out),
            "--as-of",
            t1.isoformat(),
        ],
        cli_database_env,
    )

    dates_doc1 = json.loads((pub_out / "api/v1/dates.json").read_text(encoding="utf-8"))
    assert [t["slug"] for t in dates_doc1["tags"]] == ["musik", "kultur", "feste"]
    by_event1 = {d["event"]: d for d in dates_doc1["dates"]}
    assert by_event1[str(pub_club1)]["tags"] == ["musik", "feste"]
    assert by_event1[str(pub_club2)]["tags"] == ["kultur"]

    ics1 = (pub_out / "abo/alles.ics").read_bytes()
    ical1 = {ev.uid.split("-", 5)[0]: ev for ev in parse_with_icalendar(ics1)}
    wire1 = {ev.uid.split("-", 5)[0]: ev for ev in parse_with_wire_parser(ics1)}
    assert any(ev.categories == ("veranstaltungen", "Musik", "Feste") for ev in ical1.values())
    assert any(ev.categories == ("veranstaltungen", "Kultur und Bühne") for ev in wire1.values())
    assert all(ev.sequence == 0 for ev in ical1.values())

    # Apply a tag-only correction on club-2, release again, and verify updated_at & SEQUENCE stay!
    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        correct_event(conn, pub_club2, tags=["musik", "kultur"], corrected_at=t2)
        conn.commit()

    _run_cli(
        [
            "release",
            "--instance",
            str(inst_dir),
            "--released-by",
            "Tester",
            "--out",
            str(rel_out),
            "--as-of",
            t2.isoformat(),
        ],
        cli_database_env,
    )
    _run_cli(
        [
            "publish",
            "--instance",
            str(inst_dir),
            "--out",
            str(pub_out),
            "--as-of",
            t2.isoformat(),
        ],
        cli_database_env,
    )
    dates_doc2 = json.loads((pub_out / "api/v1/dates.json").read_text(encoding="utf-8"))
    by_event2 = {d["event"]: d for d in dates_doc2["dates"]}
    assert by_event2[str(pub_club2)]["tags"] == ["musik", "kultur"]
    assert by_event2[str(pub_club2)]["updated_at"] == by_event1[str(pub_club2)]["updated_at"]

    ics2 = (pub_out / "abo/alles.ics").read_bytes()
    ical2 = parse_with_icalendar(ics2)
    assert all(ev.sequence == 0 for ev in ical2)
    assert any(ev.categories == ("veranstaltungen", "Musik", "Kultur und Bühne") for ev in ical2)
