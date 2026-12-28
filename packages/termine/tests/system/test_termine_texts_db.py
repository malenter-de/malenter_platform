"""PostgreSQL system tests for migration 0040 and end-to-end event texts."""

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
from termine.ics_verify import parse_with_icalendar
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
slug = "vereine"
group = "topic"
title = { de = "Vereine", en = "Clubs" }
description = { de = "Vereine.", en = "Clubs." }
categories = ["vereine"]
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "categories.toml").write_text(
        """
[[category]]
slug = "vereine"
name = { de = "Vereine", en = "Clubs" }
""",
        encoding="utf-8",
    )
    for sid, name, rank, texts_flag, lic in (
        ("club", "Kulturverein Neubach", 1, True, "none stated"),
        ("council", "Gemeinde Neubach", 1, False, "none stated"),
        ("tourism", "Tourismus Neubach", 2, True, "CC-BY-SA-4.0"),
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
            'feeds = ["alles", "vereine"]\n'
            'default_category = "vereine"\n'
            f"texts = {'true' if texts_flag else 'false'}\n\n"
            "[terms]\n"
            f'licence = "{lic}"\n'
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
def test_termine_texts_load_join_release_and_publish_on_postgres(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """Migration 0040 stores, releases, freezes and publishes texts with joined fallback."""
    db.upgrade(database_url, "head")
    inst_dir = _write_instance(tmp_path)
    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    t1 = t0 + timedelta(hours=2)

    readings = tmp_path / "readings"
    readings.mkdir()
    r_club = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "club-1",
                "Dorffest Neubach",
                termine_helpers.berlin_dt(2027, 2, 10, 15, 0),
                url="https://club.neubach.example/1",
            )
        ],
        fetched_at=t0,
        address="https://club.neubach.example/cal.ics",
    )
    r_council = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "rat-1",
                "Sitzung Rat",
                termine_helpers.berlin_dt(2027, 2, 11, 19, 0),
                url="https://council.neubach.example/1",
            )
        ],
        fetched_at=t0,
        address="https://council.neubach.example/cal.ics",
    )
    r_tourism = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "tour-1",
                "Dorffest Neubach (Tourismus)",
                termine_helpers.berlin_dt(2027, 2, 10, 15, 0),
                url="https://tourism.neubach.example/1",
                licence="CC-BY-SA-4.0",
            )
        ],
        fetched_at=t0,
        address="https://tourism.neubach.example/cal.ics",
    )
    # Attach texts on reading JSONs: council has texts=false so its text must stay out.
    from dataclasses import replace

    r_council = replace(
        r_council,
        records=(replace(r_council.records[0], text="Nicht uebernehmen."),),
    )
    r_tourism = replace(
        r_tourism,
        records=(
            replace(r_tourism.records[0], text="Musik und Kuchen am Markt.\n\nEintritt frei."),
        ),
    )
    (readings / "club.json").write_text(reading_to_json(r_club), encoding="utf-8")
    (readings / "council.json").write_text(reading_to_json(r_council), encoding="utf-8")
    (readings / "tourism.json").write_text(reading_to_json(r_tourism), encoding="utf-8")

    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        register_datasets(conn, inst_dir)
        conn.commit()

    _run_cli(["load", "--instance", str(inst_dir), "--readings", str(readings)], cli_database_env)

    pub_club = compute_public_id("club", "club-1")
    pub_tour = compute_public_id("tourism", "tour-1")
    with psycopg.connect(db.psycopg_url(database_url)) as conn:
        ids = {
            str(public_id): event_id
            for public_id, event_id in conn.execute("SELECT public_id, id FROM termine.event")
        }
        set_event_join(conn, ids[str(pub_tour)], ids[str(pub_club)], updated_at=t0)
        conn.commit()
        council_text = conn.execute(
            "SELECT text FROM termine.event WHERE title = 'Sitzung Rat'"
        ).fetchone()
        assert council_text == (None,)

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
    dates_doc = json.loads((pub_out / "api/v1/dates.json").read_text(encoding="utf-8"))
    assert len(dates_doc["texts"]) == 1
    assert dates_doc["texts"][0]["event"] == str(pub_club)
    assert dates_doc["texts"][0]["source"]["id"] == "tourism"
    assert dates_doc["texts"][0]["licence"] == "CC-BY-SA-4.0"
    assert dates_doc["texts"][0]["may_excerpt"] is True

    parsed = parse_with_icalendar((pub_out / "abo/alles.ics").read_bytes())
    descs = [ev.description for ev in parsed]
    assert any("Musik und Kuchen am Markt." in d for d in descs)
    assert all("Nicht uebernehmen" not in d for d in descs)
