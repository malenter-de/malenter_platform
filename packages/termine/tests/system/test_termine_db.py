"""PostgreSQL system tests for ``termine`` under ``malenter_loader``.

Every test uses the shared ``database_url`` fixture (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset) and exercises live migrations,
``malenter_loader`` privileges, ``UNIQUE NULLS NOT DISTINCT``, idempotency,
rebuilds, changes, DST unfolding, corrections, privacy and CLI subprocesses.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg import sql

from event_feeds import read_bytes, reading_to_json
from malenter import db
from termine.corrections import correct_event
from termine.identity import compute_public_id
from termine.load import load_reading, load_reading_json

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
MALENTE_INSTANCE = REPO_ROOT / "instances" / "malente"


@pytest.mark.timeout(30)
def test_register_enters_termine_in_core_dataset(
    database_url: str,
    cli_database_env: dict[str, str],
) -> None:
    """``python -m malenter.register --instance instances/malente`` enters ``termine`` in ``core.dataset``."""
    db.upgrade(database_url, "head")
    proc = subprocess.run(
        [sys.executable, "-m", "malenter.register", "--instance", str(MALENTE_INSTANCE)],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT id, licence, cadence FROM core.dataset WHERE id = 'termine'"
        ).fetchone()
        assert row == ("termine", "CC-BY-4.0", "daily")


@pytest.mark.timeout(30)
def test_load_idempotency_rebuild_identity_changes_corrections_and_privacy_on_postgres(
    database_url: str,
    second_database_url: str,
    termine_helpers: Any,
) -> None:
    """Full end-to-end PostgreSQL verification under ``SET ROLE malenter_loader``."""
    db.upgrade(database_url, "head")
    db.upgrade(second_database_url, "head")

    src = termine_helpers.make_source("neubach_rat")
    t0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    rec_a = termine_helpers.make_record(
        "ALLRIS-Sitzung-401",
        "Hauptausschuss",
        termine_helpers.berlin_dt(2027, 1, 21, 18, 0),
        location_text="Sitzungssaal",
    )
    rec_b = termine_helpers.make_record(
        "ALLRIS-Sitzung-402",
        "Bauausschuss",
        date(2027, 2, 11),
        end=date(2027, 2, 12),
    )
    rec_series = termine_helpers.make_record(
        "ALLRIS-Sitzung-403",
        "Stammtisch",
        termine_helpers.berlin_dt(2027, 3, 25, 18, 0),
        end=termine_helpers.berlin_dt(2027, 3, 25, 20, 0),
        rule="FREQ=WEEKLY;BYDAY=TH;COUNT=3",
    )
    reading_1 = termine_helpers.make_reading([rec_a, rec_b, rec_series], fetched_at=t0)
    raw_1 = reading_to_json(reading_1)

    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()

        # 1. Load + idempotent reload.
        r1 = load_reading_json(conn, raw_1, source=src)
        assert r1.held is False
        assert r1.events_created == 3
        ev_snap = conn.execute(
            "SELECT id, public_id, title, updated_at FROM termine.event ORDER BY id"
        ).fetchall()
        occ_snap = conn.execute(
            "SELECT id, event_id, starts_on, starts_at, status FROM termine.occurrence ORDER BY id"
        ).fetchall()

        r2 = load_reading_json(conn, raw_1, source=src)
        assert r2.events_created == 0 and r2.events_updated == 0
        assert (
            conn.execute(
                "SELECT id, public_id, title, updated_at FROM termine.event ORDER BY id"
            ).fetchall()
            == ev_snap
        )
        assert (
            conn.execute(
                "SELECT id, event_id, starts_on, starts_at, status FROM termine.occurrence ORDER BY id"
            ).fetchall()
            == occ_snap
        )
        assert conn.execute("SELECT count(*) FROM termine.run").fetchone() == (2,)

        # 2. Verify DST 18:00 stays 18:00 across March transition in PostgreSQL timestamptz.
        berlin = ZoneInfo("Europe/Berlin")
        series_pub = compute_public_id("neubach_rat", "ALLRIS-Sitzung-403")
        series_starts = conn.execute(
            """
            SELECT o.starts_at
            FROM termine.occurrence o
            JOIN termine.event e ON e.id = o.event_id
            WHERE e.public_id = %s
            ORDER BY o.starts_on
            """,
            (series_pub,),
        ).fetchall()
        assert len(series_starts) == 3
        for (ts,) in series_starts:
            local = ts.astimezone(berlin)
            assert (local.hour, local.minute) == (18, 0)

        # 3. Verify UNIQUE NULLS NOT DISTINCT on date-only occurrence prevents duplicate null-time slot.
        b_event_id = conn.execute(
            "SELECT id FROM termine.event WHERE public_id = %s",
            (compute_public_id("neubach_rat", "ALLRIS-Sitzung-402"),),
        ).fetchone()
        assert b_event_id is not None
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute(
                """
                INSERT INTO termine.occurrence (
                    event_id, original_starts_on, original_start_time, starts_on, status
                ) VALUES (%s, '2027-02-11', NULL, '2027-02-11', 'confirmed')
                """,
                (b_event_id[0],),
            )

        # 4. Correction survives next reading.
        pub_a = compute_public_id("neubach_rat", "ALLRIS-Sitzung-401")
        correct_event(
            conn, pub_a, corrected_at=t0 + timedelta(hours=1), title="Hauptausschuss (korr.)"
        )
        rec_a_v2 = termine_helpers.make_record(
            "ALLRIS-Sitzung-401",
            "Hauptausschuss Neu",
            termine_helpers.berlin_dt(2027, 1, 21, 19, 0),
            location_text="Klönzimmer",
        )
        load_reading(
            conn,
            termine_helpers.make_reading(
                [rec_a_v2, rec_b, rec_series], fetched_at=t0 + timedelta(hours=2)
            ),
            source=src,
        )
        assert conn.execute(
            "SELECT title FROM termine.event WHERE public_id = %s", (pub_a,)
        ).fetchone() == ("Hauptausschuss (korr.)",)
        assert conn.execute(
            "SELECT title FROM termine.source_record WHERE key = 'ALLRIS-Sitzung-401'"
        ).fetchone() == ("Hauptausschuss Neu",)

        # 5. Missing in two good readings >=6h apart -> withdrawn; back -> confirmed same identity.
        t_miss1 = t0 + timedelta(hours=4)
        t_miss2 = t_miss1 + timedelta(hours=6)
        t_back = t_miss2 + timedelta(hours=2)
        load_reading(
            conn, termine_helpers.make_reading([rec_b, rec_series], fetched_at=t_miss1), source=src
        )
        assert conn.execute(
            """
            SELECT o.status FROM termine.occurrence o
            JOIN termine.event e ON e.id = o.event_id WHERE e.public_id = %s
            """,
            (pub_a,),
        ).fetchone() == ("confirmed",)
        load_reading(
            conn, termine_helpers.make_reading([rec_b, rec_series], fetched_at=t_miss2), source=src
        )
        assert conn.execute(
            """
            SELECT o.status FROM termine.occurrence o
            JOIN termine.event e ON e.id = o.event_id WHERE e.public_id = %s
            """,
            (pub_a,),
        ).fetchone() == ("withdrawn",)
        load_reading(
            conn,
            termine_helpers.make_reading([rec_a_v2, rec_b, rec_series], fetched_at=t_back),
            source=src,
        )
        assert conn.execute(
            """
            SELECT o.status FROM termine.occurrence o
            JOIN termine.event e ON e.id = o.event_id WHERE e.public_id = %s
            """,
            (pub_a,),
        ).fetchone() == ("confirmed",)

        # 6. Non-ok state holds with zero changes.
        before_hold = conn.execute(
            "SELECT id, status, starts_at FROM termine.occurrence ORDER BY id"
        ).fetchall()
        held = load_reading(
            conn,
            termine_helpers.make_reading(
                [], fetched_at=t_back + timedelta(hours=1), state="refused"
            ),
            source=src,
        )
        assert held.held is True
        assert (
            conn.execute(
                "SELECT id, status, starts_at FROM termine.occurrence ORDER BY id"
            ).fetchall()
            == before_hold
        )

        # 6b. Autumn DST repeated hour is idempotent under both UTC and Europe/Berlin session zones.
        from event_feeds import LocalDateTime

        fold_rec = termine_helpers.make_record(
            "ALLRIS-Sitzung-990",
            "Herbstsitzung",
            LocalDateTime(at=datetime(2027, 10, 30, 20, 0, tzinfo=berlin), zone="Europe/Berlin"),
            end=LocalDateTime(
                at=datetime(2027, 10, 31, 2, 0, tzinfo=berlin, fold=0), zone="Europe/Berlin"
            ),
        )
        fold_t0 = t_back + timedelta(hours=2)
        fold_reading = termine_helpers.make_reading([rec_a_v2, rec_b, fold_rec], fetched_at=fold_t0)
        load_reading(conn, fold_reading, source=src)
        for pg_zone in ("UTC", "Europe/Berlin"):
            conn.execute(f"SET TIME ZONE '{pg_zone}'")
            conn.commit()
            rep = load_reading(conn, fold_reading, source=src)
            assert rep.events_updated == 0
            assert rep.occurrences_updated == 0
        conn.execute("SET TIME ZONE 'UTC'")
        conn.commit()

    # 7. Rebuild into second empty database reproduces identical public_id for every event.
    with psycopg.connect(second_database_url) as conn2:
        conn2.execute("SET ROLE malenter_loader")
        conn2.commit()
        load_reading_json(conn2, raw_1, source=src)
        rebuilt_ids = conn2.execute(
            "SELECT public_id FROM termine.event ORDER BY public_id"
        ).fetchall()

    with psycopg.connect(database_url) as conn1:
        orig_ids = conn1.execute(
            "SELECT public_id FROM termine.event ORDER BY public_id"
        ).fetchall()
    assert rebuilt_ids == orig_ids


@pytest.mark.timeout(30)
def test_cli_load_status_and_no_contact_scan_on_postgres(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
) -> None:
    """Subprocess ``python -m termine load`` and ``status --json`` work end to end on PostgreSQL."""
    db.upgrade(database_url, "head")

    inst = tmp_path / "neubach"
    src_dir = inst / "calendar" / "sources"
    src_dir.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (src_dir / "rat.toml").write_text(
        'id = "rat"\n'
        'name = "Gemeinde Neubach"\n'
        'homepage = "https://neubach.example/"\n'
        'format = "ical"\n'
        'address = "https://neubach.example/rat.ics"\n'
        'lane = "direct"\n'
        'every = "3h"\n'
        "rank = 2\n"
        'feeds = ["alles", "rathaus"]\n'
        'default_category = "rathaus"\n\n'
        "[terms]\n"
        'licence = "none stated"\n'
        "read_on = 2026-12-25\n"
        'note = "Test."\n\n'
        "[release]\n"
        'by = "Tester"\n'
        "on = 2026-12-25\n",
        encoding="utf-8",
    )
    raw_ics = (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Neubach//DE\r\n"
        b"BEGIN:VEVENT\r\nUID:ALLRIS-Sitzung-77\r\nDTSTAMP:20261225T120000Z\r\n"
        b"DTSTART;TZID=Europe/Berlin:20270415T180000\r\n"
        b"SUMMARY:Ausschuss kontakt@neubach.example\r\n"
        b"DESCRIPTION:Interne Beschreibung +49 4523 555666\r\n"
        b"END:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    reading = read_bytes(
        raw_ics,
        fetch={
            "fetched_at": datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            "address": "https://neubach.example/rat.ics",
            "sha256": hashlib.sha256(raw_ics).hexdigest(),
            "state": "ok",
        },
        fmt="ical",
    )
    readings_dir = tmp_path / "readings"
    readings_dir.mkdir()
    (readings_dir / "rat.json").write_text(reading_to_json(reading), encoding="utf-8")

    load_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "load",
            "--instance",
            str(inst),
            "--readings",
            str(readings_dir),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert load_proc.returncode == 0, load_proc.stderr
    assert "rat" in load_proc.stdout and "applied" in load_proc.stdout

    status_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "termine",
            "status",
            "--instance",
            str(inst),
            "--json",
            "--as-of",
            "2026-12-25T14:00:00Z",
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert status_proc.returncode == 0, status_proc.stderr
    parsed = json.loads(status_proc.stdout)
    assert len(parsed) == 1
    assert parsed[0]["source_id"] == "rat"
    assert parsed[0]["ahead"] == 1
    assert parsed[0]["stale"] is False

    # Search every text/text[]/jsonb column in schema termine for description/contact leaks.
    with psycopg.connect(database_url) as conn:
        cols = conn.execute(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = 'termine'
              AND data_type IN ('text', 'ARRAY', 'jsonb', 'character')
            ORDER BY table_name, ordinal_position
            """
        ).fetchall()
        assert cols
        for table_name, col_name in cols:
            vals = conn.execute(
                sql.SQL("SELECT {}::text FROM termine.{} WHERE {} IS NOT NULL").format(
                    sql.Identifier(col_name),
                    sql.Identifier(table_name),
                    sql.Identifier(col_name),
                )
            ).fetchall()
            for (val,) in vals:
                assert "Interne Beschreibung" not in val
                assert "kontakt@neubach.example" not in val
                assert "555666" not in val
