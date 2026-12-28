"""Unit tests for per-source event texts in read, collect_job, licences, identity and load."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from event_feeds import Note, read_bytes, reading_from_json, reading_to_json
from malenter import sandbox
from malenter.instance import AreaConfig, InstanceConfig
from termine import collect_job
from termine.fetch_state import FetchRecord, FetchStateStore, save_fetch_state, write_fetch_record
from termine.identity import compute_content_sha256
from termine.licences import (
    CONTACT_PLACEHOLDER,
    is_no_derivatives_licence,
    resolve_record_text,
    text_permitted_for_licence,
)
from termine.load import load_reading
from termine.read import read_fetched_folder

pytestmark = pytest.mark.unit


def _t(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=UTC)


class TestTextsPerSourceAndIdentity:
    """Requirements 4 & 6: texts=false default leaves DB, hash and read output text-free."""

    def test_texts_false_stores_no_text_and_excludes_text_from_content_hash(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src_off = termine_helpers.make_source("neubach_rat")
        assert src_off.texts is False

        rec_a = replace(
            termine_helpers.make_record(
                "r-1",
                "Sitzung Hauptausschuss",
                termine_helpers.berlin_dt(2027, 4, 10, 19, 0),
            ),
            text="Beschreibung eins.",
        )
        rec_b = replace(rec_a, text="Völlig andere Beschreibung.")

        assert compute_content_sha256(rec_a) == compute_content_sha256(rec_b)
        assert compute_content_sha256(rec_a, include_text=True, text=rec_a.text) != (
            compute_content_sha256(rec_b, include_text=True, text=rec_b.text)
        )

        r1 = load_reading(
            db, termine_helpers.make_reading([rec_a], fetched_at=_t(25)), source=src_off
        )
        assert r1.events_created == 1
        assert db.execute("SELECT text FROM termine.source_record").fetchone() == (None,)
        assert db.execute("SELECT text FROM termine.event").fetchone() == (None,)

        snap_updated = db.execute("SELECT updated_at FROM termine.event").fetchone()
        r2 = load_reading(
            db, termine_helpers.make_reading([rec_b], fetched_at=_t(26)), source=src_off
        )
        assert r2.events_updated == 0
        # Source record text stays NULL; updated_at on event stays untouched.
        assert db.execute("SELECT text FROM termine.event").fetchone() == (None,)
        assert db.execute("SELECT updated_at FROM termine.event").fetchone() == snap_updated

    def test_texts_true_stores_and_updates_without_marking_changed(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src_off = termine_helpers.make_source("neubach_club", default_category="vereine")
        src_on = replace(src_off, texts=True)

        # Initial load before texts existed (or with texts=false).
        rec_no_text = termine_helpers.make_record(
            "c-1",
            "Konzert am See",
            termine_helpers.berlin_dt(2027, 5, 10, 18, 0),
        )
        load_reading(
            db, termine_helpers.make_reading([rec_no_text], fetched_at=_t(25)), source=src_off
        )
        occ_before = db.execute(
            "SELECT changed_at, changed_from FROM termine.occurrence"
        ).fetchone()
        assert occ_before == (None, None)

        # First load with texts enabled must NOT mark dates as changed ("Geändert"),
        # must report events_updated == 1 so rounds know to release, and must leave
        # updated_at untouched (only text_updated_at advances).
        rec_t1 = replace(rec_no_text, text="Kammermusik bei Sonnenuntergang.")
        r_first = load_reading(
            db, termine_helpers.make_reading([rec_t1], fetched_at=_t(26)), source=src_on
        )
        assert r_first.events_updated == 1
        assert db.execute("SELECT text FROM termine.event").fetchone() == (
            "Kammermusik bei Sonnenuntergang.",
        )
        assert db.execute("SELECT text FROM termine.source_record").fetchone() == (
            "Kammermusik bei Sonnenuntergang.",
        )
        assert db.execute("SELECT updated_at, text_updated_at FROM termine.event").fetchone() == (
            _t(25),
            _t(26),
        )
        assert db.execute("SELECT changed_at, changed_from FROM termine.occurrence").fetchone() == (
            None,
            None,
        )

        # Changing the text later updates text_updated_at without setting changed_from or moving updated_at.
        rec_t2 = replace(rec_no_text, text="Kammermusik mit neuem Programm.")
        r_second = load_reading(
            db, termine_helpers.make_reading([rec_t2], fetched_at=_t(27)), source=src_on
        )
        assert r_second.events_updated == 1
        assert db.execute("SELECT text FROM termine.event").fetchone() == (
            "Kammermusik mit neuem Programm.",
        )
        assert db.execute("SELECT updated_at, text_updated_at FROM termine.event").fetchone() == (
            _t(25),
            _t(27),
        )
        assert db.execute("SELECT changed_at, changed_from FROM termine.occurrence").fetchone() == (
            None,
            None,
        )

    def test_read_step_strips_text_when_texts_false_and_keeps_when_true(
        self, tmp_path: Path, termine_helpers: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ok_bwrap, _ = sandbox.bwrap_available()
        if not ok_bwrap:
            monkeypatch.setattr(sandbox, "_find_bwrap", lambda: "fake-bwrap")
            monkeypatch.setattr(
                sandbox,
                "build_bwrap_command",
                lambda input_path, inner_command, **_kw: (list(inner_command), str(input_path)),
            )
        ics = (
            b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//EN\r\n"
            b"BEGIN:VEVENT\r\nUID:u-1\r\nSUMMARY:Sitzung\r\n"
            b"DTSTART;TZID=Europe/Berlin:20270501T190000\r\n"
            b"DESCRIPTION:Geheimer Beschreibungstext.\r\n"
            b"END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        sha = hashlib.sha256(ics).hexdigest()
        inst = InstanceConfig(
            root=tmp_path,
            area=AreaConfig(ars="990550028028", name="Neubach", level="municipality"),
        )

        for sid, enabled in (("rat_off", False), ("club_on", True)):
            fetched_dir = tmp_path / f"fetched_{sid}"
            out_dir = tmp_path / f"out_{sid}"
            fetched_dir.mkdir()
            (fetched_dir / f"{sid}.ics").write_bytes(ics)
            src = replace(termine_helpers.make_source(sid), texts=enabled)
            write_fetch_record(
                fetched_dir,
                FetchRecord(
                    source_id=sid,
                    fetched_at=_t(25),
                    address=src.address,
                    sha256=sha,
                    state="ok",
                    http_status=200,
                    etag=None,
                    last_modified=None,
                    file=f"{sid}.ics",
                ),
            )
            res = read_fetched_folder(fetched_dir, out_dir, instance=inst, sources={sid: src})
            assert len(res.outcomes) == 1
            raw_json = (out_dir / f"{sid}.json").read_text(encoding="utf-8")
            reading = reading_from_json(raw_json)
            if enabled:
                assert reading.records[0].text == "Geheimer Beschreibungstext."
            else:
                assert reading.records[0].text is None
                assert "Geheimer Beschreibungstext" not in raw_json

    def test_collect_job_handover_refuses_text_on_texts_false_source(
        self, tmp_path: Path, termine_helpers: Any
    ) -> None:
        src = replace(
            termine_helpers.make_source("rat_public"),
            texts=False,
        )
        readings_dir = tmp_path / "readings"
        readings_dir.mkdir()
        rec = replace(
            termine_helpers.make_record(
                "r-1", "Sitzung", termine_helpers.berlin_dt(2027, 5, 1, 18, 0)
            ),
            text="Verbotener Text",
        )
        reading = termine_helpers.make_reading([rec], address=src.address, fetched_at=_t(25))
        (readings_dir / "rat_public.json").write_text(reading_to_json(reading), encoding="utf-8")
        state_path = tmp_path / "state.json"
        save_fetch_state(state_path, FetchStateStore())
        report_path = tmp_path / "report.json"
        report_path.write_text(
            json.dumps(
                {
                    "fetched_at": _t(25).isoformat(),
                    "outcomes": [
                        {
                            "source_id": "rat_public",
                            "action": "fetched",
                            "state": "ok",
                            "http_status": 200,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(collect_job.CollectJobError):
            collect_job.package_handover(
                eligible={"rat_public": src},
                readings_dir=readings_dir,
                state_path=state_path,
                fetch_report_path=report_path,
                handover_dir=tmp_path / "handover",
            )


class TestNoDerivativesLicenceRule:
    """Requirement 5: under -ND licences, text is kept whole & unchanged or dropped."""

    def test_nd_detection_and_helper(self) -> None:
        # Every -ND spelling, version, jurisdiction, URL form, AND any unrecognised stated licence fails closed.
        for strict_lic in (
            "CC-BY-ND-4.0",
            "CC-BY-NC-ND-4.0",
            "CC BY-ND 4.0",
            "CC BY-NC-ND 3.0",
            "CC BY-ND 3.0 DE",
            "CC-BY-NC-ND 4.0 International",
            "cc by nd 3.0",
            "CC BY 4.0 ND",
            "CC BY-SA 4.0 ND",
            "https://creativecommons.org/licenses/by/4.0/nd/",
            "https://creativecommons.org/licenses/by-nc-nd/3.0/de/",
            "https://creativecommons.org/licenses/by-nd/4.0",
            "https://creativecommons.org/licenses/by-nd/4.0/deed.de",
            "https://creativecommons.org/licenses/by-nc-nd/4.0/",
            "All Rights Reserved",
            "Custom Club Licence 1.0",
        ):
            assert is_no_derivatives_licence(strict_lic) is True, strict_lic

        for permissive_lic in (
            None,
            "none stated",
            "per-item",
            "CC-BY-4.0",
            "CC-BY-SA-4.0",
            "CC BY 3.0 DE",
            "CC BY-SA 4.0 International",
            "https://creativecommons.org/licenses/by-sa/4.0/deed.de",
            "https://creativecommons.org/licenses/by/3.0/de",
            "CC0-1.0",
            "CC-PDM-1.0",
            "DL-DE-BY-2.0",
            "ODbL-1.0",
        ):
            assert is_no_derivatives_licence(permissive_lic) is False, permissive_lic

        assert (
            text_permitted_for_licence("Klarer Text.", licence="CC-BY-NC-ND-4.0") == "Klarer Text."
        )
        assert (
            text_permitted_for_licence(
                f"Fragen an {CONTACT_PLACEHOLDER}.", licence="CC-BY-NC-ND-4.0"
            )
            is None
        )
        assert (
            text_permitted_for_licence("Langer Text…", licence="CC-BY-ND-4.0", truncated=True)
            is None
        )
        assert (
            text_permitted_for_licence(
                f"Fragen an {CONTACT_PLACEHOLDER}.", licence="Custom Club Licence 1.0"
            )
            is None
        )
        assert (
            text_permitted_for_licence(
                f"Fragen an {CONTACT_PLACEHOLDER}.", licence="CC-BY-SA-4.0", contact_removed=True
            )
            == f"Fragen an {CONTACT_PLACEHOLDER}."
        )

    @pytest.mark.parametrize(
        "licence",
        [
            "CC BY-ND 4.0",
            "CC BY-NC-ND 3.0",
            "CC BY-ND 3.0 DE",
            "CC-BY-NC-ND 4.0 International",
            "https://creativecommons.org/licenses/by-nc-nd/3.0/de/",
            "https://creativecommons.org/licenses/by-nd/4.0",
            "https://creativecommons.org/licenses/by-nd/4.0/deed.de",
            "Unbekannte Lizenz 2.0",
        ],
    )
    @pytest.mark.parametrize(
        "value",
        [
            "Fragen an info@neubach.example.",
            "Fragen an <info@neubach.example> bitte.",
            "Wort " * 1200,
        ],
    )
    def test_h2_nd_and_unrecognised_licences_drop_changed_text_end_to_end(
        self, licence: str, value: str, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        raw = json.dumps(
            {
                "count": 1,
                "items": [
                    {
                        "global_id": "a",
                        "title": "Lesung",
                        "license": licence,
                        "timeIntervals": [{"start": "2027-06-01T18:00:00+02:00"}],
                        "texts": [{"rel": "details", "type": "text/plain", "value": value}],
                    }
                ],
            }
        ).encode("utf-8")
        reading = read_bytes(
            raw,
            fetch={
                "fetched_at": _t(25),
                "address": "https://tour.neubach.example/feed.json",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "state": "ok",
            },
            fmt="destination_one",
            options={"zone": "Europe/Berlin"},
        )
        src = replace(
            termine_helpers.make_source(
                "tour", fmt="destination_one", default_category="veranstaltungen"
            ),
            texts=True,
        )
        db = make_termine_db()
        load_reading(db, reading, source=src)
        got = db.execute("SELECT licence, text FROM termine.event").fetchone()
        assert got[1] is None, (got[0], got[1])

    def test_nd_from_html_kept_when_unmodified_but_dropped_on_contact_or_truncation(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        # HTML-to-plain conversion is NOT a modification under -ND; contact removal & truncation ARE.
        long_word = "Wort " * 1200  # > 5000 chars -> truncated
        payload = json.dumps(
            {
                "count": 3,
                "items": [
                    {
                        "global_id": "nd_clean",
                        "title": "Lesung am See",
                        "license": "CC-BY-NC-ND-4.0",
                        "timeIntervals": [{"start": "2027-06-01T18:00:00+02:00"}],
                        "texts": [
                            {
                                "rel": "details",
                                "type": "text/html",
                                "value": "<p>Ein <b>schöner</b> Abend.</p><p>Eintritt frei.</p>",
                            }
                        ],
                    },
                    {
                        "global_id": "nd_contact",
                        "title": "Führung mit Anmeldung",
                        "license": "CC-BY-NC-ND-4.0",
                        "timeIntervals": [{"start": "2027-06-02T18:00:00+02:00"}],
                        "texts": [
                            {
                                "rel": "details",
                                "type": "text/plain",
                                "value": "Anmeldung per Mail an info@neubach.example.",
                            }
                        ],
                    },
                    {
                        "global_id": "nd_long",
                        "title": "Großes Programm",
                        "license": "CC-BY-ND-4.0",
                        "timeIntervals": [{"start": "2027-06-03T18:00:00+02:00"}],
                        "texts": [{"rel": "details", "type": "text/plain", "value": long_word}],
                    },
                ],
            }
        ).encode("utf-8")
        reading = read_bytes(
            payload,
            fetch={
                "fetched_at": _t(25),
                "address": "https://tour.neubach.example/feed.json",
                "sha256": hashlib.sha256(payload).hexdigest(),
                "state": "ok",
            },
            fmt="destination_one",
            options={"zone": "Europe/Berlin"},
        )
        assert reading.state == "ok"
        assert len(reading.records) == 3

        src = replace(
            termine_helpers.make_source(
                "tour", fmt="destination_one", default_category="veranstaltungen"
            ),
            texts=True,
        )
        db = make_termine_db()
        load_reading(db, reading, source=src)

        rows = dict(db.execute("SELECT title, text FROM termine.event").fetchall())
        assert rows["Lesung am See"] == "Ein schöner Abend.\n\nEintritt frei."
        assert rows["Führung mit Anmeldung"] is None
        assert rows["Großes Programm"] is None

    def test_clean_nd_text_survives_the_note_of_another_item(self, termine_helpers: Any) -> None:
        """One record per interval: the item number of a note is not the record's position."""

        def item(key: str, licence: str, value: str, days: tuple[int, ...]) -> dict[str, Any]:
            return {
                "global_id": key,
                "title": f"Termin {key}",
                "license": licence,
                "timeIntervals": [{"start": f"2027-06-{day:02d}T18:00:00+02:00"} for day in days],
                "texts": [{"rel": "details", "type": "text/plain", "value": value}],
            }

        items = [
            item("a", "CC-BY-SA-4.0", "Schöner Abend.", (1, 2)),
            item("b", "CC-BY-NC-ND-4.0", "Ganzer Text.", (3,)),
            item("c", "CC-BY-SA-4.0", "Mail an info@neubach.example", (4,)),
            item("d", "CC-BY-NC-ND-4.0", "Mail an info@neubach.example", (5,)),
        ]
        raw = json.dumps({"count": 4, "overallcount": 4, "items": items}).encode()
        reading = read_bytes(
            raw,
            fetch={
                "fetched_at": datetime(2026, 12, 25, tzinfo=UTC),
                "address": "https://tourismus.neubach.example/feed.json",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "state": "ok",
            },
            fmt="destination_one",
            options={"zone": "Europe/Berlin"},
        )
        src = replace(termine_helpers.make_source("tour", fmt="destination_one"), texts=True)
        got = [resolve_record_text(r, source=src, notes=reading.notes) for r in reading.records]
        assert got[2] == "Ganzer Text."
        assert got[4] is None

    def test_resolve_record_text_honours_source_level_nd_licence(
        self, termine_helpers: Any
    ) -> None:
        base = termine_helpers.make_source("club")
        src = replace(
            base,
            texts=True,
            terms_info=replace(base.terms_info, licence="CC-BY-ND-4.0"),
        )
        rec = replace(
            termine_helpers.make_record("k1", "Konzert", date(2027, 6, 1)),
            text="Gekürzter Text…",
        )
        notes = (Note(code="text_truncated", record=0, field="text"),)
        assert resolve_record_text(rec, source=src, notes=notes) is None
        assert resolve_record_text(rec, source=src, notes=()) == "Gekürzter Text…"
