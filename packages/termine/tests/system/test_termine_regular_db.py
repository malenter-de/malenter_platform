"""PostgreSQL system tests for migration 0042 and end-to-end regular calendar events."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from event_feeds import reading_to_json
from malenter import db
from malenter.register import register_datasets
from termine.ics_verify import parse_with_icalendar, parse_with_wire_parser
from termine.identity import compute_public_id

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
slug = "ohne-regelmaessiges"
group = "all"
title = { de = "Alles ohne Regelmäßiges", en = "All but the regular dates" }
description = { de = "Alle Termine ohne wöchentliche Reihen.", en = "All dates excluding weekly series." }
regular = false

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
    (src_dir / "club.toml").write_text(
        'id = "club"\n'
        'name = "Kulturverein Neubach"\n'
        'homepage = "https://club.neubach.example/"\n'
        'format = "ical"\n'
        'address = "https://club.neubach.example/cal.ics"\n'
        'lane = "direct"\n'
        'every = "6h"\n'
        "rank = 1\n"
        'feeds = ["alles", "ohne-regelmaessiges", "veranstaltungen"]\n'
        'default_category = "veranstaltungen"\n\n'
        "[terms]\n"
        'licence = "none stated"\n'
        "read_on = 2026-12-25\n"
        'note = "Test."\n'
        'note_de = "Öffentlicher Kalender des Kulturvereins Neubach."\n'
        'note_en = "Public calendar of Kulturverein Neubach."\n\n'
        "[release]\n"
        'by = "Tester"\n'
        "on = 2026-12-25\n",
        encoding="utf-8",
    )
    return inst


@pytest.mark.timeout(60)
def test_termine_regular_release_leave_and_return_on_postgres(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """Migration 0042 stores regular flag, leaves ohne-regelmaessiges without CANCELLED, and returns with higher SEQUENCE."""
    db.upgrade(database_url, "head")
    inst_dir = _write_instance(tmp_path)
    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    t1 = t0 + timedelta(days=1)
    t2 = t1 + timedelta(days=1)
    base = date(2027, 2, 4)

    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        register_datasets(conn, inst_dir)
        conn.commit()

    readings = tmp_path / "readings"
    readings.mkdir()

    def write_reading(count: int, fetched_at: datetime, *, cancelled_tail: int = 0) -> None:
        recs = [
            termine_helpers.make_record(
                f"walk#{i}",
                "See-Spaziergang",
                termine_helpers.berlin_dt(
                    (base + timedelta(days=7 * i)).year,
                    (base + timedelta(days=7 * i)).month,
                    (base + timedelta(days=7 * i)).day,
                    15,
                    0,
                ),
                event_key="walk",
                status="cancelled" if i >= count - cancelled_tail else "confirmed",
            )
            for i in range(count)
        ]
        recs.append(
            termine_helpers.make_record(
                "single-1",
                "Neujahrskonzert",
                termine_helpers.berlin_dt(2027, 2, 10, 19, 0),
                event_key="single-1",
            )
        )
        reading = termine_helpers.make_reading(
            recs, fetched_at=fetched_at, address="https://club.neubach.example/cal.ics"
        )
        (readings / "club.json").write_text(reading_to_json(reading), encoding="utf-8")

    pub_walk = str(compute_public_id("club", "walk"))
    rel_out = tmp_path / "releases"
    pub_out = tmp_path / "webroot"

    # Round 1: 7 weekly dates -> NOT regular -> present in ohne-regelmaessiges with SEQUENCE:0.
    write_reading(7, t0)
    _run_cli(["load", "--instance", str(inst_dir), "--readings", str(readings)], cli_database_env)
    rel1 = _run_cli(
        [
            "release",
            "--instance",
            str(inst_dir),
            "--released-by",
            "Tester",
            "--out",
            str(rel_out),
            "--as-of",
            t0.isoformat(),
        ],
        cli_database_env,
    )
    assert "0 regular event(s), 0 regular date(s)" in rel1.stdout
    _run_cli(
        ["publish", "--instance", str(inst_dir), "--out", str(pub_out), "--as-of", t0.isoformat()],
        cli_database_env,
    )
    ohne1 = parse_with_icalendar((pub_out / "abo/ohne-regelmaessiges.ics").read_bytes())
    walk_in_ohne1 = [ev for ev in ohne1 if ev.uid.startswith(f"{pub_walk}-")]
    assert len(walk_in_ohne1) == 7
    assert all(ev.sequence == 0 for ev in walk_in_ohne1)

    # Round 2: 8th weekly date -> regular -> leaves ohne-regelmaessiges WITHOUT STATUS:CANCELLED!
    write_reading(8, t1)
    _run_cli(["load", "--instance", str(inst_dir), "--readings", str(readings)], cli_database_env)
    rel2 = _run_cli(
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
    assert "1 regular event(s), 8 regular date(s)" in rel2.stdout
    assert "See-Spaziergang" not in rel2.stdout
    _run_cli(
        ["publish", "--instance", str(inst_dir), "--out", str(pub_out), "--as-of", t1.isoformat()],
        cli_database_env,
    )
    ohne2_bytes = (pub_out / "abo/ohne-regelmaessiges.ics").read_bytes()
    assert b"STATUS:CANCELLED" not in ohne2_bytes
    walk_in_ohne2 = [
        ev for ev in parse_with_wire_parser(ohne2_bytes) if ev.uid.startswith(f"{pub_walk}-")
    ]
    assert walk_in_ohne2 == []
    dates2 = json.loads((pub_out / "api/v1/dates.json").read_text(encoding="utf-8"))
    assert all(d["regular"] is True for d in dates2["dates"] if d["event"] == pub_walk)

    # Round 3: 2 dates cancelled -> drops to 6 active -> returns to ohne-regelmaessiges with SEQUENCE:1!
    write_reading(8, t2, cancelled_tail=2)
    _run_cli(["load", "--instance", str(inst_dir), "--readings", str(readings)], cli_database_env)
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
        ["publish", "--instance", str(inst_dir), "--out", str(pub_out), "--as-of", t2.isoformat()],
        cli_database_env,
    )
    ohne3 = parse_with_icalendar((pub_out / "abo/ohne-regelmaessiges.ics").read_bytes())
    walk_confirmed3 = [
        ev for ev in ohne3 if ev.uid.startswith(f"{pub_walk}-") and ev.status == "CONFIRMED"
    ]
    assert len(walk_confirmed3) == 6
    assert all(ev.sequence == 1 for ev in walk_confirmed3)
