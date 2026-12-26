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
    _write_source(src_dir, "club", "Kulturverein Neubach", 2, "veranstaltungen", released=True)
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
    (readings_dir / "club.json").write_text(
        reading_to_json(
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "c-1",
                        "Vereinsabend",
                        termine_helpers.berlin_dt(2027, 2, 8, 18, 0),
                        location_text="St.-Marien-Kirche",
                        url="https://club.neubach.example/c-1",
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

    p1_pub = compute_public_id("parish", "p-1")
    c1_pub = compute_public_id("club", "c-1")
    t1_pub = compute_public_id("tourism", "t-1")
    t2_pub = compute_public_id("tourism", "t-2")

    # 1. Load readings BEFORE matching so Release 1 publishes t-1 on its own.
    _run_cli(
        ["load", "--instance", str(inst), "--readings", str(readings_dir), "--no-match"],
        cli_database_env,
    )
    releases_dir = tmp_path / "releases"
    _run_cli(
        [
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
        cli_database_env,
    )

    # Verify malenter_api reads published.termine_* and is denied internal termine.*.
    with psycopg.connect(database_url) as conn:
        with conn.transaction():
            conn.execute("SET LOCAL ROLE malenter_api")
            assert conn.execute("SELECT count(*) FROM published.termine_date").fetchone() == (4,)
            assert conn.execute("SELECT count(*) FROM published.termine_feed").fetchone() == (4,)
            assert conn.execute("SELECT count(*) FROM published.termine_source").fetchone() == (3,)
            assert conn.execute("SELECT count(*) FROM published.termine_redirect").fetchone() == (
                0,
            )
            assert conn.execute(
                "SELECT count(*) FROM published.termine_feed_tombstone"
            ).fetchone() == (0,)
        with conn.transaction():
            conn.execute("SET LOCAL ROLE malenter_api")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("SELECT count(*) FROM termine.event")

    # 2. Match (joins t-1 -> p-1), then Release 2: tombstone written to DB for veranstaltungen.
    t1 = t0 + timedelta(minutes=30)
    _run_cli(["match", "--instance", str(inst), "--as-of", t1.isoformat()], cli_database_env)
    _run_cli(
        ["release", "--instance", str(inst), "--released-by", "Tester", "--as-of", t1.isoformat()],
        cli_database_env,
    )

    with psycopg.connect(database_url) as conn, conn.transaction():
        conn.execute("SET LOCAL ROLE malenter_api")
        latest = conn.execute(
            "SELECT release_id FROM published.release WHERE dataset_id = 'termine' "
            "ORDER BY released_at DESC, release_id DESC LIMIT 1"
        ).fetchone()
        assert latest is not None
        rel2_id = int(latest[0])
        assert conn.execute(
            "SELECT count(*) FROM published.termine_date WHERE release_id = %s", (rel2_id,)
        ).fetchone() == (3,)
        assert conn.execute(
            "SELECT joined_public_id, shown_public_id FROM published.termine_redirect "
            "WHERE release_id = %s",
            (rel2_id,),
        ).fetchall() == [(str(t1_pub), str(p1_pub))]
        assert conn.execute(
            "SELECT feed_slug, event_public_id, sequence "
            "FROM published.termine_feed_tombstone WHERE release_id = %s",
            (rel2_id,),
        ).fetchall() == [("veranstaltungen", str(t1_pub), 1)]

    # 3. Freeze JSON & publish feeds (verifies licence, not_found place, tombstone & no-op re-run).
    freeze_dir = tmp_path / "freeze"
    _run_cli(["freeze", "--out", str(freeze_dir)], cli_database_env)
    dates_doc = json.loads((freeze_dir / "api/v1/dates.json").read_text(encoding="utf-8"))
    assert len(dates_doc["dates"]) == 3
    assert "Entwurfstermin" not in (freeze_dir / "api/v1/dates.json").read_text(encoding="utf-8")
    t2_row = next(d for d in dates_doc["dates"] if d["event"] == str(t2_pub))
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
    _run_cli(
        ["publish", "--instance", str(inst), "--out", str(webroot), "--as-of", t1.isoformat()],
        cli_database_env,
    )
    assert (webroot / "index.html").read_text(encoding="utf-8") == "<html>page</html>"
    assert (webroot / f"termin/{t1_pub}.ics").is_file()
    ver_ev = {
        ev.uid: ev
        for ev in parse_with_icalendar((webroot / "abo/veranstaltungen.ics").read_bytes())
    }
    assert ver_ev[f"{t1_pub}-20270207T100000@kalender.neubach.example"].status == "CANCELLED"
    assert ver_ev[f"{t1_pub}-20270207T100000@kalender.neubach.example"].sequence == 1

    pub_noop = _run_cli(
        [
            "publish",
            "--instance",
            str(inst),
            "--out",
            str(webroot),
            "--as-of",
            (t1 + timedelta(minutes=15)).isoformat(),
        ],
        cli_database_env,
    )
    assert "uploaded=0" in pub_noop.stdout
    assert "deleted=0" in pub_noop.stdout

    # 4. Undo join in DB, Release 3 + publish: t-1 returns under own public_id with SEQUENCE 2.
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        t1_row = conn.execute(
            "SELECT id FROM termine.event WHERE public_id = %s", (t1_pub,)
        ).fetchone()
        c1_row = conn.execute(
            "SELECT id FROM termine.event WHERE public_id = %s", (c1_pub,)
        ).fetchone()
        assert t1_row is not None and c1_row is not None
        t1_id, c1_id = int(t1_row[0]), int(c1_row[0])
        set_event_join(conn, t1_id, None)
        conn.commit()

    t2 = t0 + timedelta(hours=1)
    _run_cli(
        ["release", "--instance", str(inst), "--released-by", "Tester", "--as-of", t2.isoformat()],
        cli_database_env,
    )
    _run_cli(
        ["publish", "--instance", str(inst), "--out", str(webroot), "--as-of", t2.isoformat()],
        cli_database_env,
    )
    ver_after_undo = {
        ev.uid: ev
        for ev in parse_with_icalendar((webroot / "abo/veranstaltungen.ics").read_bytes())
    }
    assert (
        ver_after_undo[f"{t1_pub}-20270207T100000@kalender.neubach.example"].status == "CONFIRMED"
    )
    assert ver_after_undo[f"{t1_pub}-20270207T100000@kalender.neubach.example"].sequence == 2

    # 5. Join t-1 into a second leader (club c-1), Release 4 + publish: redirect & tombstone update.
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        set_event_join(conn, t1_id, c1_id)
        conn.commit()

    t3 = t0 + timedelta(hours=2)
    _run_cli(
        ["release", "--instance", str(inst), "--released-by", "Tester", "--as-of", t3.isoformat()],
        cli_database_env,
    )
    _run_cli(
        ["publish", "--instance", str(inst), "--out", str(webroot), "--as-of", t3.isoformat()],
        cli_database_env,
    )
    redirect_ics = parse_with_icalendar((webroot / f"termin/{t1_pub}.ics").read_bytes())
    assert [ev.uid for ev in redirect_ics] == [f"{c1_pub}-20270208T180000@kalender.neubach.example"]
    ver_after_rejoin = {
        ev.uid: ev
        for ev in parse_with_icalendar((webroot / "abo/veranstaltungen.ics").read_bytes())
    }
    assert (
        ver_after_rejoin[f"{t1_pub}-20270207T100000@kalender.neubach.example"].status == "CANCELLED"
    )
    assert ver_after_rejoin[f"{t1_pub}-20270207T100000@kalender.neubach.example"].sequence == 3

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
    t4 = t0 + timedelta(hours=3)
    _run_cli(
        ["release", "--instance", str(inst), "--released-by", "Tester", "--as-of", t4.isoformat()],
        cli_database_env,
    )
    _run_cli(
        ["publish", "--instance", str(inst), "--out", str(webroot), "--as-of", t4.isoformat()],
        cli_database_env,
    )
    assert not (webroot / f"termin/{t2_pub}.ics").exists()
    assert not (webroot / f"termin/{t1_pub}.ics").exists()
    assert (webroot / f"termin/{c1_pub}.ics").is_file()
    ver_after_retract = {
        ev.uid: ev
        for ev in parse_with_icalendar((webroot / "abo/veranstaltungen.ics").read_bytes())
    }
    assert not [uid for uid in ver_after_retract if uid.startswith((str(t1_pub), str(t2_pub)))]
