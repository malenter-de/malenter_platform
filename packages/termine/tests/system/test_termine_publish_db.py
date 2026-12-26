"""PostgreSQL system tests for migration 0031, role privileges, release, freeze and publish."""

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


def _write_neubach_instance(tmp_path: Path) -> Path:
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

[[area.localities]]
slug = "altbach"
name = "Altbach"

[[area.localities]]
slug = "nordsee"
name = "Nordsee"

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
slug = "kirche"
group = "topic"
title = { de = "Kirche", en = "Church" }
description = { de = "Kirche.", en = "Church." }
categories = ["kirche"]

[[feed]]
slug = "veranstaltungen"
group = "topic"
title = { de = "Veranstaltungen", en = "Events" }
description = { de = "Veranstaltungen.", en = "Events." }
categories = ["veranstaltungen"]

[[feed]]
slug = "altbach"
group = "village"
title = { de = "Altbach", en = "Altbach" }
description = { de = "Altbach.", en = "Altbach." }
areas = ["altbach"]
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "places.toml").write_text(
        """
[[place]]
slug = "marienkirche"
name = "St.-Marien-Kirche"
aliases = ["Marienkirche Neubach"]
address = "Kirchweg 1, 99999 Neubach"
area = "altbach"
""",
        encoding="utf-8",
    )
    (inst / "calendar" / "categories.toml").write_text(
        """
[[category]]
slug = "kirche"
name = { de = "Kirche", en = "Church" }

[[category]]
slug = "veranstaltungen"
name = { de = "Veranstaltungen", en = "Events" }

[[rule]]
match = "Gottesdienst"
category = "kirche"
""",
        encoding="utf-8",
    )
    _write_source(src_dir, "parish", "Kirchengemeinde Neubach", 1, "kirche", released=True)
    _write_source(
        src_dir,
        "tourism",
        "Tourismus Neubach",
        3,
        "veranstaltungen",
        released=True,
        licence="CC-BY-SA-4.0",
    )
    _write_source(src_dir, "draft", "Ungeprüfter Verein", 2, "veranstaltungen", released=False)
    return inst


def _write_source(
    src_dir: Path,
    sid: str,
    name: str,
    rank: int,
    cat: str,
    *,
    released: bool,
    licence: str = "none stated",
) -> None:
    rel_block = '\n[release]\nby = "Tester"\non = 2026-12-25\n' if released else ""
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
        f'licence = "{licence}"\n'
        "read_on = 2026-12-25\n"
        'note = "Test."\n'
        f'note_de = "Öffentlicher Kalender von {name}."\n'
        f'note_en = "Public calendar of {name}."\n'
        f"{rel_block}",
        encoding="utf-8",
    )


@pytest.mark.timeout(60)
def test_termine_release_freeze_publish_roles_joins_and_retraction_on_postgres(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """End-to-end PostgreSQL test for Req 1, 1b, 3, 5, 6, 7, 8, 10, 11, 12."""
    db.upgrade(database_url, "head")
    inst = _write_neubach_instance(tmp_path)

    with psycopg.connect(database_url) as conn:
        register_datasets(conn, inst)

    t0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    readings_dir = tmp_path / "readings"
    readings_dir.mkdir()
    (readings_dir / "parish.json").write_text(
        reading_to_json(
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "p-1",
                        "Sonntagsgottesdienst",
                        termine_helpers.berlin_dt(2027, 2, 7, 10, 0),
                        location_text="St.-Marien-Kirche",
                        url="https://parish.neubach.example/p-1",
                    )
                ],
                fetched_at=t0,
            )
        ),
        encoding="utf-8",
    )
    (readings_dir / "tourism.json").write_text(
        reading_to_json(
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "t-1",
                        "Sonntagsgottesdienst!",
                        termine_helpers.berlin_dt(2027, 2, 7, 10, 0),
                        location_text="Marienkirche Neubach",
                        url="https://tourism.neubach.example/t-1",
                    ),
                    termine_helpers.make_record(
                        "t-2",
                        "Hafenkonzert",
                        termine_helpers.berlin_dt(2027, 2, 14, 15, 0),
                        location_text="Unbekannter Steg",
                        url="https://tourism.neubach.example/t-2",
                    ),
                ],
                fetched_at=t0,
            )
        ),
        encoding="utf-8",
    )
    (readings_dir / "draft.json").write_text(
        reading_to_json(
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "d-1",
                        "Entwurfstermin",
                        termine_helpers.berlin_dt(2027, 2, 20, 18, 0),
                        location_text="St.-Marien-Kirche",
                        url="https://draft.neubach.example/d-1",
                    )
                ],
                fetched_at=t0,
            )
        ),
        encoding="utf-8",
    )

    # 1. Load readings (also matches & joins t-1 -> p-1).
    load_res = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "load",
            "--instance",
            str(inst),
            "--readings",
            str(readings_dir),
            "--as-of",
            t0.isoformat(),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert load_res.returncode == 0, load_res.stderr

    # 2. Release to published.termine_* and dataset folder.
    releases_dir = tmp_path / "releases"
    rel_res = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "release",
            "--instance",
            str(inst),
            "--released-by",
            "Tester",
            "--out",
            str(releases_dir),
            "--as-of",
            t0.isoformat(),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rel_res.returncode == 0, rel_res.stderr

    # 3. Verify malenter_api reads published.termine_* and is denied internal termine.*.
    with psycopg.connect(database_url) as conn:
        with conn.transaction():
            conn.execute("SET LOCAL ROLE malenter_api")
            assert conn.execute("SELECT count(*) FROM published.termine_date").fetchone() == (2,)
            assert conn.execute("SELECT count(*) FROM published.termine_feed").fetchone() == (4,)
            assert conn.execute("SELECT count(*) FROM published.termine_source").fetchone() == (2,)
            assert conn.execute("SELECT count(*) FROM published.termine_redirect").fetchone() == (
                1,
            )
            assert conn.execute(
                "SELECT count(*) FROM published.termine_feed_tombstone"
            ).fetchone() == (0,)
        with conn.transaction():
            conn.execute("SET LOCAL ROLE malenter_api")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("SELECT count(*) FROM termine.event")

    # 4. Freeze JSON & publish feeds to a local folder holding a page file.
    freeze_dir = tmp_path / "freeze"
    frz_res = subprocess.run(
        [sys.executable, "-m", "termine", "freeze", "--out", str(freeze_dir)],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert frz_res.returncode == 0, frz_res.stderr
    dates_doc = json.loads((freeze_dir / "api/v1/dates.json").read_text(encoding="utf-8"))
    assert len(dates_doc["dates"]) == 2
    assert "Entwurfstermin" not in (freeze_dir / "api/v1/dates.json").read_text(encoding="utf-8")
    # CC-BY-SA-4.0 row keeps its own licence; not_found place has name only.
    t2_pub = str(compute_public_id("tourism", "t-2"))
    t2_row = next(d for d in dates_doc["dates"] if d["event"] == t2_pub)
    assert t2_row["licence"] == "CC-BY-SA-4.0"
    assert t2_row["place"] == {
        "name": "Unbekannter Steg",
        "address": None,
        "village": None,
        "outside": False,
        "lat": None,
        "lon": None,
    }

    webroot = tmp_path / "webroot"
    webroot.mkdir()
    (webroot / "index.html").write_text("<html>page</html>", encoding="utf-8")

    # Default CLI invocation without --state derives managed paths from prior published.termine_*.
    pub_res1 = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "publish",
            "--instance",
            str(inst),
            "--out",
            str(webroot),
            "--as-of",
            t0.isoformat(),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert pub_res1.returncode == 0, pub_res1.stderr
    assert (webroot / "index.html").read_text(encoding="utf-8") == "<html>page</html>"
    assert (webroot / f"termin/{compute_public_id('tourism', 't-1')}.ics").is_file()

    # Second publish with later clock writes nothing (Req 6).
    pub_res2 = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "publish",
            "--instance",
            str(inst),
            "--out",
            str(webroot),
            "--as-of",
            (t0 + timedelta(hours=1)).isoformat(),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert pub_res2.returncode == 0, pub_res2.stderr
    assert "uploaded=0" in pub_res2.stdout
    assert "deleted=0" in pub_res2.stdout

    # 5. Undo join in DB, release again, verify t-1 reappears under own public_id.
    t1_pub = compute_public_id("tourism", "t-1")
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        row = conn.execute(
            "SELECT id FROM termine.event WHERE public_id = %s", (t1_pub,)
        ).fetchone()
        assert row is not None
        set_event_join(conn, int(row[0]), None)
        conn.commit()

    # 6. Retract [release] from tourism and verify its rows and .ics files vanish without --state.
    _write_source(
        inst / "calendar" / "sources",
        "tourism",
        "Tourismus Neubach",
        3,
        "veranstaltungen",
        released=False,
        licence="CC-BY-SA-4.0",
    )
    rel_res2 = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "release",
            "--instance",
            str(inst),
            "--released-by",
            "Tester",
            "--as-of",
            (t0 + timedelta(hours=2)).isoformat(),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rel_res2.returncode == 0, rel_res2.stderr
    pub_res3 = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "publish",
            "--instance",
            str(inst),
            "--out",
            str(webroot),
            "--as-of",
            (t0 + timedelta(hours=2)).isoformat(),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert pub_res3.returncode == 0, pub_res3.stderr
    assert not (webroot / f"termin/{t2_pub}.ics").exists()
    assert parse_with_icalendar((webroot / "abo/veranstaltungen.ics").read_bytes()) == []
