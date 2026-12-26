"""PostgreSQL system tests for migration 0029 and ``termine match`` under ``malenter_loader``."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from event_feeds import reading_to_json
from malenter import db
from malenter.areas import build_local_key, store_area
from malenter.instance import AreaConfig, InstanceConfig
from termine.identity import compute_public_id
from termine.match import get_joined_events, match_instance, set_event_join
from termine.rules import JoinInvariantError
from termine.sources import load_all_calendar_sources

pytestmark = pytest.mark.system


@pytest.mark.timeout(30)
def test_match_places_categories_joins_invariants_and_cli_on_postgres(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    termine_helpers: Any,
) -> None:
    """Migration 0029 + match/load/dry-run/status/repeatability/invariants on PostgreSQL."""
    db.upgrade(database_url, "head")

    inst = tmp_path / "neubach"
    src_dir = inst / "calendar" / "sources"
    src_dir.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    for sid, name, rank, cat in (
        ("parish", "Kirchengemeinde Neubach", 1, "kirche"),
        ("muni", "Gemeinde Neubach", 2, "veranstaltungen"),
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
    (inst / "calendar" / "places.toml").write_text(
        "[[place]]\n"
        'slug = "marienkirche"\n'
        'name = "St.-Marien-Kirche"\n'
        'aliases = ["Marienkirche Neubach"]\n'
        'address = "Kirchweg 1, 99999 Neubach"\n'
        'area = "altbach"\n',
        encoding="utf-8",
    )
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

    t0 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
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
                        categories_text=("Gottesdienst",),
                        url="https://tourism.neubach.example/t-1",
                    )
                ],
                fetched_at=t0,
            )
        ),
        encoding="utf-8",
    )

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        with conn.transaction(), conn.cursor() as cur:
            store_area(
                cur,
                level="locality",
                key_scheme="local",
                key=build_local_key("990550028028", "altbach"),
                name="Altbach",
            )
        conn.commit()

    # Load with --no-match, verify dry-run changes nothing, then run match via CLI.
    load_nm = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "load",
            "--instance",
            str(inst),
            "--readings",
            str(readings_dir),
            "--no-match",
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert load_nm.returncode == 0, load_nm.stderr

    dry_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "match",
            "--instance",
            str(inst),
            "--dry-run",
            "--as-of",
            t0.isoformat(),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_proc.returncode == 0, dry_proc.stderr
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM termine.place").fetchone() == (0,)

    live_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "match",
            "--instance",
            str(inst),
            "--as-of",
            t0.isoformat(),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert live_proc.returncode == 0, live_proc.stderr
    assert dry_proc.stdout == live_proc.stdout

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()

        before_snap = conn.execute(
            "SELECT id, public_id, place_id, category, joined_into, updated_at "
            "FROM termine.event ORDER BY id"
        ).fetchall()
        instance_cfg = InstanceConfig(
            root=inst,
            area=AreaConfig(ars="990550028028", name="Neubach", level="municipality"),
        )
        sources = load_all_calendar_sources(inst)
        rep2 = match_instance(
            conn,
            instance=instance_cfg,
            sources=sources,
            as_of=t0 + timedelta(hours=1),
            updated_at=t0 + timedelta(hours=1),
        )
        assert rep2.events_updated == 0
        assert (
            conn.execute(
                "SELECT id, public_id, place_id, category, joined_into, updated_at "
                "FROM termine.event ORDER BY id"
            ).fetchall()
            == before_snap
        )

        # Verify PostgreSQL CHECK constraint refuses self-join directly.
        p1_pub = compute_public_id("parish", "p-1")
        t1_pub = compute_public_id("tourism", "t-1")
        p1_id = conn.execute(
            "SELECT id FROM termine.event WHERE public_id = %s", (p1_pub,)
        ).fetchone()
        assert p1_id is not None
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "UPDATE termine.event SET joined_into = %s WHERE id = %s",
                (p1_id[0], p1_id[0]),
            )

        # Verify get_joined_events and set_event_join chain guard on PostgreSQL.
        joined_map = get_joined_events(conn, sources=sources)
        assert list(joined_map) == [p1_pub]
        assert len(joined_map[p1_pub]) == 1
        assert joined_map[p1_pub][0].public_id == t1_pub
        assert joined_map[p1_pub][0].source_id == "tourism"
        assert joined_map[p1_pub][0].address == "https://tourism.neubach.example/t-1"

        t1_id = joined_map[p1_pub][0].event_id
        with pytest.raises(JoinInvariantError):
            set_event_join(conn, p1_id[0], t1_id)

    status_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "status",
            "--instance",
            str(inst),
            "--as-of",
            t0.isoformat(),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert status_proc.returncode == 0, status_proc.stderr
    assert "shown=1 joined=1 places_not_found=0" in status_proc.stdout
