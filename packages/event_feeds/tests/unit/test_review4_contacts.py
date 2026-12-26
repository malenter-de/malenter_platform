"""Red regression tests for review 4 contact and key findings (H1, H3, H4, M1)."""

from __future__ import annotations

import hashlib
import json
import random
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from event_feeds import Note, ReadOptions, read_bytes, reading_to_json
from event_feeds.normalize import clean_source_key

FETCHED_AT = "2026-12-25T12:00:00+00:00"


def _rd(raw: str | bytes, fmt: str, **options: object):
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    return read_bytes(
        data,
        fetch={
            "fetched_at": FETCHED_AT,
            "address": "https://neubach.example/feed",
            "sha256": hashlib.sha256(data).hexdigest(),
        },
        fmt=fmt,
        options=options or None,
    )


def _ics(*events: str) -> str:
    body = "\n".join(f"BEGIN:VEVENT\n{ev}\nEND:VEVENT" for ev in events)
    return f"BEGIN:VCALENDAR\nVERSION:2.0\n{body}\nEND:VCALENDAR\n"


def _rss(*items: str) -> str:
    body = "".join(f"<item>{item}</item>" for item in items)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<rss version="2.0"><channel><title>T</title>{body}</channel></rss>'
    )


def _tribe(*events: object, **top: object) -> str:
    return json.dumps({"events": list(events), **top})


GOOD_TRIBE: dict[str, object] = {
    "id": 1,
    "title": "Good",
    "start_date": "2027-01-10 10:00:00",
    "timezone": "Europe/Berlin",
}


@pytest.mark.unit
class TestReview4ContactsAndKeys:
    """H1, H3, H4, and M1 from review_4.md and decisions_4.md."""

    def test_h1_small_file_does_not_hang(self, tmp_path: Path) -> None:
        ics = _ics(
            "UID:1\nSUMMARY:Treff ("
            + "und " * 40
            + "x) Tel. 030 23125123\nDTSTART:20270110T100000Z"
        )
        p = tmp_path / "redos.ics"
        p.write_text(ics, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-m", "event_feeds", "read", str(p), "--format", "ical"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert proc.returncode == 0
        parsed = json.loads(proc.stdout)
        assert "23125123" not in parsed["records"][0]["title"]
        assert any(n["code"] == "contact_removed" for n in parsed["notes"])

    @pytest.mark.parametrize(
        ("name", "expr"),
        [
            ("letters", '"a" * 40000 + " 030 23125123"'),
            ("many", '"030 23125123 x " * 2700'),
            ("parens", '"(" + "und " * 5000 + "x) Tel. 030 23125123"'),
            ("digits", '"0" * 40000'),
            ("digsp", '"0 3 " * 10000'),
        ],
    )
    def test_h1_40k_hostile_text_under_two_seconds(self, name: str, expr: str) -> None:
        script = (
            "import time\n"
            "from event_feeds.contacts import strip_contacts\n"
            f"text = {expr}\n"
            "t0 = time.process_time()\n"
            "strip_contacts(text)\n"
            "elapsed = time.process_time() - t0\n"
            f'assert elapsed < 2.0, f"{name} took {{elapsed:.2f}}s"\n'
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr

    def test_h1_long_fields_truncated_at_2000_chars_before_contact_lookup(self) -> None:
        long_title = "A" * 2050 + " Tel. 030 23125123"
        long_loc = "B" * 2050 + " info@verein.example"
        long_cat = "C" * 2050 + " Tel. 030 23125123"
        r = _rd(
            _tribe(
                {
                    **GOOD_TRIBE,
                    "title": long_title,
                    "venue": {"venue": long_loc},
                    "categories": [{"name": long_cat}],
                }
            ),
            "tribe",
        )
        assert len(r.records) == 1
        rec = r.records[0]
        assert len(rec.title) == 2000
        assert rec.location_text is not None and len(rec.location_text) == 2000
        assert len(rec.categories_text[0]) == 2000
        assert Note(code="text_truncated", record=0, field="title") in r.notes
        assert Note(code="text_truncated", record=0, field="location_text") in r.notes
        assert Note(code="text_truncated", record=0, field="categories_text") in r.notes
        assert not any(n.code == "contact_removed" for n in r.notes)

    @pytest.mark.parametrize(
        "uid",
        [
            "46c97dae-0401-4196-b923-05e740f45048",
            "0012345678@host.example",
            "20270105-0815-1234@host.example",
            "event-0123-4567@host",
            "03023125123",
            "030-23125123",
        ],
    )
    def test_h3_uid_stays_and_series_keeps_cancelled_occurrence(self, uid: str) -> None:
        r = _rd(
            _ics(
                f"UID:{uid}\nSUMMARY:Rat\nDTSTART;TZID=Europe/Berlin:20270110T100000\nRRULE:FREQ=WEEKLY",
                f"UID:{uid}\nRECURRENCE-ID;TZID=Europe/Berlin:20270117T100000\n"
                "SUMMARY:Rat\nSTATUS:CANCELLED\nDTSTART;TZID=Europe/Berlin:20270117T100000",
            ),
            "ical",
        )
        assert [rec.event_key for rec in r.records] == [uid, uid]
        assert r.records[1].status == "cancelled"
        assert r.notes == ()

    def test_h3_ten_thousand_seeded_uuids_never_refused(self) -> None:
        rng = random.Random(20261225)
        notes: list[Note] = []
        for idx in range(10_000):
            u = str(uuid.UUID(int=rng.getrandbits(128), version=4))
            assert clean_source_key(u, allow_uid_at_host=True, record_idx=idx, notes=notes) == u
            assert clean_source_key(u, allow_uid_at_host=False, record_idx=idx, notes=notes) == u
        assert notes == []

    def test_h3_keys_refuse_mailto_tel_whole_mail_and_explicit_phone(self) -> None:
        for bad_uid in (
            "mailto:a.person@verein.example",
            "tel:+493023125123",
            "+49 30 23125123",
            "030 23125123",
            "(030) 23125123",
        ):
            r = _rd(
                _ics(f"UID:{bad_uid}\nSUMMARY:Rat\nDTSTART;VALUE=DATE:20270110"),
                "ical",
            )
            assert r.records[0].key == "rat|2027-01-10"
            assert Note(code="contact_removed", record=0, field="key") in r.notes

        r_guid_mail = _rd(
            _rss(
                "<guid>a.person@verein.example</guid><title>Rat</title>"
                "<pubDate>Sun, 10 Jan 2027 10:00:00 +0000</pubDate>"
            ),
            "rss",
        )
        assert "a.person@" not in reading_to_json(r_guid_mail)
        assert Note(code="contact_removed", record=0, field="key") in r_guid_mail.notes

        u = "46c97dae-0401-4196-b923-05e740f45048"
        r_guid_uuid = _rd(
            _rss(
                f"<guid>{u}</guid><title>Rat</title>"
                "<pubDate>Sun, 10 Jan 2027 10:00:00 +0000</pubDate>"
            ),
            "rss",
        )
        assert r_guid_uuid.records[0].key == u
        assert r_guid_uuid.notes == ()

    @pytest.mark.parametrize(
        ("text", "forbidden"),
        [
            ("Kurs Haus 030 23125123, Neubach", "23125123"),
            ("Kurs (030) 23125123, Hof", "23125123"),
            ("Kurs 0171 3920011, Hof", "3920011"),
            ("Karten 030 23125123: Abendkasse", "23125123"),
            ("Info:030 23125123", "23125123"),
            ("Kurs 030 23 12 51 23", "51 23"),
            ("Kurs 0152 28 81 73 86", "73 86"),
            ("Weihnachtsmarkt (0 30) 23 12 51 23", "51 23"),
            ("Kochkurs 0 30 23 12 51 23", "51 23"),
            ("Kochkurs Tel. 030/23125123", "23125123"),
            ("Kochkurs +49 30 23125123", "23125123"),
            ("Kochkurs +49 (0)30 23125123", "23125123"),
            ("Kochkurs 0049 30 23125123", "23125123"),
            ("Kochkurs 030-23125123", "23125123"),
            ("Kochkurs Tel.: 030 – 23125123", "23125123"),
            ("Haus 030 23125123, Weg 1, 12345 Neubach", "23125123"),
            ("Kochkurs 040 66969123", "66969123"),
            ("Kochkurs 03023125123", "03023125123"),
            ("Kochkurs Tel. 3818", "3818"),
            ("Kochkurs Telefon: 3818", "3818"),
            ("Kochkurs Fax 3818", "3818"),
            ("Kochkurs Telefax: 3818", "3818"),
            ("Kochkurs info(at)verein.example", "verein.example"),
            ("Kochkurs info[at]verein.example", "verein.example"),
            ("Kochkurs info (at) verein (dot) example", "verein"),
            ("Kochkurs info [at] verein [punkt] example", "verein"),
        ],
    )
    def test_h4_ordinary_german_contacts_leave_title(self, text: str, forbidden: str) -> None:
        r = _rd(_ics(f"UID:1\nSUMMARY:{text}\nDTSTART:20270110T100000Z"), "ical")
        assert forbidden not in r.records[0].title
        assert Note(code="contact_removed", record=0, field="title") in r.notes

    def test_h4_bare_at_word_is_not_email_and_country_option_works(self) -> None:
        r_at = _rd(_ics("UID:1\nSUMMARY:Jazz at Neubach Hall\nDTSTART:20270110T100000Z"), "ical")
        assert r_at.records[0].title == "Jazz at Neubach Hall"
        assert r_at.notes == ()

        assert ReadOptions().country == "DE"
        r_us_as_de = _rd(
            _ics("UID:1\nSUMMARY:Call (202) 456-1111\nDTSTART:20270110T100000Z"),
            "ical",
            country="DE",
        )
        assert r_us_as_de.records[0].title == "Call (202) 456-1111"
        r_us = _rd(
            _ics("UID:1\nSUMMARY:Call (202) 456-1111\nDTSTART:20270110T100000Z"),
            "ical",
            country="US",
        )
        assert "456-1111" not in r_us.records[0].title
        assert Note(code="contact_removed", record=0, field="title") in r_us.notes

    @pytest.mark.parametrize(
        "title",
        [
            "Sitzung 03/2027",
            "Ausgabe 02-2027",
            "Drucksache 012/2027",
            "Raum 012-345",
            "Kultur mobil 2027",
            "Bürgerbus Mobil 14.01.2027",
            "Beratung mobil 14.01.2027 10:00 Uhr",
            "Kultur mobil 2027/28",
            "Bücherei mobil 14.01.-16.01.2027",
            "Beratung mobil 10-12 Uhr",
            "Info-Mobil 23714 Neubach",
            "Startnummern 001-250",
            "Kurs 0123-456",
            "2027-01-14 10:00",
            "14.01.2027 18:00-20:00",
            "B 2.01",
            "0,50 €",
            "09:00 - 12:00",
            "Eintritt 12,50 / 8,00 Euro",
            "Jahrgang 1950-1960",
            "23714 Bad Neubach",
            "01.02.2027 - 05.02.2027",
            "Vorlage 2027/0123",
            "1. FC 04 gegen SV 1920",
            "Heft 2027 01 05",
            "Rückblick Tel. 2027",
        ],
    )
    def test_m1_ordinary_wording_and_date_ranges_stay(self, title: str) -> None:
        r = _rd(_ics(f"UID:1\nSUMMARY:{title}\nDTSTART:20270110T100000Z"), "ical")
        assert r.records[0].title == title
        assert r.notes == ()
