"""Unit tests for corrections, no-description/no-contact guarantee, and CLI commands."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from event_feeds import ReadingValidationError, read_bytes, reading_to_json
from termine import cli
from termine.corrections import CorrectionError, clear_event_correction, correct_event
from termine.identity import compute_public_id
from termine.load import load_reading, load_reading_json, load_readings_folder
from termine.sources import load_all_calendar_sources
from termine.status import format_sources_status, get_sources_status, statuses_to_json

pytestmark = pytest.mark.unit


class TestCorrections:
    """Requirement 9: event corrections stand beside source values and survive next reading."""

    def test_correction_survives_next_reading_while_source_record_stays_authentic(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t1 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        t3 = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        t4 = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)

        load_reading(
            db,
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "ALLRIS-Sitzung-701",
                        "Hauptauschuss",
                        termine_helpers.berlin_dt(2027, 2, 10, 18, 0),
                    )
                ],
                fetched_at=t1,
            ),
            source=src,
        )
        pub_id = compute_public_id("neubach_rat", "ALLRIS-Sitzung-701")

        corrected = correct_event(
            db,
            pub_id,
            corrected_at=t2,
            title="Hauptausschuss",
            summary="Öffentliche Sitzung zum Haushalt.",
        )
        assert corrected.title == "Hauptausschuss"
        assert corrected.summary == "Öffentliche Sitzung zum Haushalt."
        assert corrected.corrected == ("summary", "title")
        assert db.execute("SELECT title FROM termine.source_record").fetchone() == (
            "Hauptauschuss",
        )

        load_reading(
            db,
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "ALLRIS-Sitzung-701",
                        "Hauptauschuss (Entwurf)",
                        termine_helpers.berlin_dt(2027, 2, 10, 19, 0),
                    )
                ],
                fetched_at=t3,
            ),
            source=src,
        )
        assert db.execute("SELECT title FROM termine.source_record").fetchone() == (
            "Hauptauschuss (Entwurf)",
        )
        ev = db.execute(
            "SELECT title, summary, corrected FROM termine.event WHERE public_id = %s",
            (pub_id,),
        ).fetchone()
        assert ev == ("Hauptausschuss", "Öffentliche Sitzung zum Haushalt.", ["summary", "title"])
        assert db.execute("SELECT starts_at FROM termine.occurrence").fetchone() == (
            termine_helpers.berlin_dt(2027, 2, 10, 19, 0).at,
        )

        remaining = clear_event_correction(db, pub_id, ["title"], updated_at=t4)
        assert remaining == ("summary",)
        load_reading(
            db,
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "ALLRIS-Sitzung-701",
                        "Hauptausschuss Neubach",
                        termine_helpers.berlin_dt(2027, 2, 10, 19, 0),
                    )
                ],
                fetched_at=t4 + timedelta(hours=1),
            ),
            source=src,
        )
        assert db.execute(
            "SELECT title FROM termine.event WHERE public_id = %s", (pub_id,)
        ).fetchone() == ("Hauptausschuss Neubach",)

    def test_correction_validation_errors(self, make_termine_db: Any) -> None:
        db = make_termine_db()
        pub_id = compute_public_id("neubach_rat", "missing")
        with pytest.raises(CorrectionError, match="at least one field"):
            correct_event(db, pub_id)
        with pytest.raises(CorrectionError, match="Event not found"):
            correct_event(db, pub_id, title="Neu")
        with pytest.raises(CorrectionError, match="unknown correctable field"):
            clear_event_correction(db, pub_id, ["bogus"])


class TestNoDescriptionAndNoContact:
    """Requirement 10: no record holds any description or contact in any text column."""

    def test_loaded_tables_hold_no_description_and_no_contact_in_any_text_column(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        raw_ics = (
            "BEGIN:VCALENDAR\r\n"
            "VERSION:2.0\r\n"
            "PRODID:-//Neubach//DE\r\n"
            "BEGIN:VEVENT\r\n"
            "UID:ALLRIS-Sitzung-901\r\n"
            "DTSTAMP:20261225T120000Z\r\n"
            "DTSTART;TZID=Europe/Berlin:20270215T180000\r\n"
            "DTEND;TZID=Europe/Berlin:20270215T200000\r\n"
            "SUMMARY:Bürgerversammlung Anmeldung info@neubach.example Tel. 04523 998877\r\n"
            "LOCATION:Rathaus Neubach kontakt@neubach.example\r\n"
            "DESCRIPTION:Geheime Beschreibung mit Privatnummer +49 170 1234567\r\n"
            "ORGANIZER;CN=Erika Beispiel:mailto:erika@neubach.example\r\n"
            "ATTENDEE;CN=Max Muster:mailto:max@neubach.example\r\n"
            "CONTACT:buero@neubach.example\r\n"
            "URL:https://neubach.example/sitzung/901\r\n"
            "END:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        ).encode()

        fetched = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        reading = read_bytes(
            raw_ics,
            fetch={
                "fetched_at": fetched,
                "address": "https://neubach.example/cal.ics",
                "sha256": hashlib.sha256(raw_ics).hexdigest(),
                "state": "ok",
            },
            fmt="ical",
        )
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        load_reading_json(db, reading_to_json(reading), source=src)

        forbidden_tokens = (
            "Geheime Beschreibung",
            "info@neubach.example",
            "kontakt@neubach.example",
            "erika@neubach.example",
            "max@neubach.example",
            "buero@neubach.example",
            "998877",
            "1234567",
            "Erika Beispiel",
            "Max Muster",
        )
        all_texts = db.all_text_values()
        assert all_texts, "expected stored text columns to inspect"
        for tbl, col, value in all_texts:
            for token in forbidden_tokens:
                assert token not in value, f"Forbidden token {token!r} leaked into {tbl}.{col}"

    def test_reading_json_with_description_or_contact_field_is_rejected(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        good = json.loads(
            reading_to_json(
                termine_helpers.make_reading(
                    [
                        termine_helpers.make_record(
                            "k1", "Termin", termine_helpers.berlin_dt(2027, 2, 1, 18, 0)
                        )
                    ]
                )
            )
        )
        good["records"][0]["description"] = "Should never be accepted"
        with pytest.raises(ReadingValidationError):
            load_reading_json(db, json.dumps(good), source=src)


class TestFolderLoadStatusAndCli:
    """Requirement 11: commands to load a folder of readings and show source status."""

    def _seed_instance(self, tmp_path: Path) -> tuple[Path, Path]:
        inst = tmp_path / "neubach"
        src_dir = inst / "calendar" / "sources"
        src_dir.mkdir(parents=True)
        (inst / "instance.toml").write_text(
            '[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
            encoding="utf-8",
        )
        for sid, name in (("rat", "Gemeinde Neubach"), ("verein", "Sportverein Neubach")):
            (src_dir / f"{sid}.toml").write_text(
                f'id = "{sid}"\n'
                f'name = "{name}"\n'
                'homepage = "https://neubach.example/"\n'
                'format = "ical"\n'
                f'address = "https://neubach.example/{sid}.ics"\n'
                'lane = "direct"\n'
                'every = "6h"\n'
                "rank = 1\n"
                'feeds = ["alles"]\n'
                'default_category = "vereine"\n\n'
                "[terms]\n"
                'licence = "none stated"\n'
                "read_on = 2026-12-25\n"
                'note = "Test."\n\n'
                "[release]\n"
                'by = "Tester"\n'
                "on = 2026-12-25\n",
                encoding="utf-8",
            )
        readings_dir = tmp_path / "readings"
        readings_dir.mkdir()
        return inst, readings_dir

    def test_load_folder_and_status_report(
        self, tmp_path: Path, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        inst, readings_dir = self._seed_instance(tmp_path)
        sources = load_all_calendar_sources(inst)
        db = make_termine_db()

        t1 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 25, 16, 0, tzinfo=UTC)
        rat_dir = readings_dir / "rat"
        rat_dir.mkdir()
        (rat_dir / "b_earlier.json").write_text(
            reading_to_json(
                termine_helpers.make_reading(
                    [
                        termine_helpers.make_record(
                            "ALLRIS-Sitzung-1",
                            "Ausschuss",
                            termine_helpers.berlin_dt(2027, 2, 1, 18, 0),
                        )
                    ],
                    fetched_at=t1,
                )
            ),
            encoding="utf-8",
        )
        (rat_dir / "a_later.json").write_text(
            reading_to_json(
                termine_helpers.make_reading(
                    [
                        termine_helpers.make_record(
                            "ALLRIS-Sitzung-1",
                            "Ausschuss",
                            termine_helpers.berlin_dt(2027, 2, 1, 19, 0),
                        )
                    ],
                    fetched_at=t2,
                )
            ),
            encoding="utf-8",
        )

        reports = load_readings_folder(db, readings_dir, sources=sources)
        assert len(reports) == 2
        assert reports[0].fetched_at == t1
        assert reports[1].fetched_at == t2
        assert reports[1].occurrences_updated == 1

        statuses = get_sources_status(db, sources, as_of=t2 + timedelta(hours=1))
        by_id = {st.source_id: st for st in statuses}
        assert by_id["rat"].last_state == "ok"
        assert by_id["rat"].stale is False
        assert by_id["rat"].ahead == 1
        assert by_id["verein"].last_state is None
        assert by_id["verein"].stale is True

        stale_statuses = get_sources_status(db, sources, as_of=t2 + timedelta(hours=49))
        assert {st.source_id: st.stale for st in stale_statuses} == {"rat": True, "verein": True}

        table = format_sources_status(statuses)
        assert "rat" in table and "verein" in table and "never" in table
        parsed_json = json.loads(statuses_to_json(statuses))
        assert [row["source_id"] for row in parsed_json] == ["rat", "verein"]

    def test_cli_load_and_status_commands(
        self,
        tmp_path: Path,
        make_termine_db: Any,
        termine_helpers: Any,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        inst, readings_dir = self._seed_instance(tmp_path)
        t1 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        (readings_dir / "rat.json").write_text(
            reading_to_json(
                termine_helpers.make_reading(
                    [
                        termine_helpers.make_record(
                            "ALLRIS-Sitzung-9",
                            "Finanzausschuss",
                            termine_helpers.berlin_dt(2027, 3, 5, 18, 0),
                        )
                    ],
                    fetched_at=t1,
                )
            ),
            encoding="utf-8",
        )

        db = make_termine_db()

        class _ConnCtx:
            def __enter__(self) -> Any:
                return db

            def __exit__(self, *_exc: object) -> None:
                return None

        monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://u:p@127.0.0.1/t")
        monkeypatch.setattr(psycopg, "connect", lambda *_a, **_kw: _ConnCtx())

        rc_load = cli.main(["load", "--instance", str(inst), "--readings", str(readings_dir)])
        assert rc_load == 0
        out_load = capsys.readouterr().out
        assert "rat" in out_load and "applied" in out_load

        rc_status = cli.main(
            ["status", "--instance", str(inst), "--json", "--as-of", "2026-12-25T12:00:00Z"]
        )
        assert rc_status == 0
        payload: list[dict[str, Any]] = json.loads(capsys.readouterr().out)
        by_id = {row["source_id"]: row for row in payload}
        assert by_id["rat"]["ahead"] == 1
        assert by_id["rat"]["stale"] is False
        assert by_id["verein"]["last_state"] is None
