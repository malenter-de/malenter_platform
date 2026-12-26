"""Regression tests for review 2 findings F1-F8 (red before contract & code fixes)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from event_feeds import (
    LocalDateTime,
    UnsafeXmlError,
    read_bytes,
    reading_to_json,
)
from event_feeds.__main__ import main

MARKER = "MARK_FINDING_7731"
FETCHED_AT = "2026-12-25T12:00:00+00:00"
BERLIN = ZoneInfo("Europe/Berlin")


def _rd(raw: str, fmt: str, **options: object):
    data = raw.encode("utf-8")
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


def _ics(*events: str, header: str = "") -> str:
    body = "\n".join(f"BEGIN:VEVENT\n{ev}\nEND:VEVENT" for ev in events)
    extra = f"{header}\n" if header else ""
    return f"BEGIN:VCALENDAR\nVERSION:2.0\n{extra}{body}\nEND:VCALENDAR\n"


def _rss(*items: str) -> str:
    body = "".join(f"<item>{item}</item>" for item in items)
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>T</title>{body}</channel></rss>'


def _tribe(*events: object, **top: object) -> str:
    payload: dict[str, object] = {"events": list(events), **top}
    return json.dumps(payload)


def _d1(*items: object, **top: object) -> str:
    payload: dict[str, object] = {"items": list(items), **top}
    return json.dumps(payload)


GOOD_ICS = "UID:g1\nSUMMARY:Town Walk\nDTSTART;TZID=Europe/Berlin:20270110T100000"
GOOD_TRIBE: dict[str, object] = {
    "id": 1,
    "title": "Town Walk",
    "start_date": "2027-01-10 10:00:00",
    "timezone": "Europe/Berlin",
}
GOOD_D1: dict[str, object] = {
    "id": 1,
    "title": "Town Walk",
    "timeIntervals": [{"start": "2027-01-10T10:00:00+01:00", "tz": "Europe/Berlin"}],
}


@pytest.mark.unit
class TestReview2FindingsHighAndMedium:
    """F1 through F8 from review_2.md and decisions_2.md."""

    def test_f1_bad_url_is_a_note(self) -> None:
        r = _rd(
            _tribe({**GOOD_TRIBE, "url": f"http://[{MARKER}]/"}, {**GOOD_TRIBE, "id": 2}),
            "tribe",
        )
        assert len(r.records) == 2
        assert [n.code for n in r.notes] == ["invalid_url"]
        assert MARKER not in reading_to_json(r)

        r_char = _rd(
            _tribe({**GOOD_TRIBE, "url": f"http://\u2100.{MARKER}.example/x"}),
            "tribe",
        )
        assert len(r_char.records) == 1
        assert [n.code for n in r_char.notes] == ["invalid_url"]
        assert MARKER not in reading_to_json(r_char)

    def test_f1_long_zone_is_a_note(self) -> None:
        r = _rd(
            _tribe({**GOOD_TRIBE, "timezone": MARKER * 40}, {**GOOD_TRIBE, "id": 2}),
            "tribe",
        )
        assert len(r.records) == 1
        assert [n.code for n in r.notes] == ["unknown_timezone"]
        assert MARKER not in reading_to_json(r)

    def test_f2_contact_in_location_title_category_and_url(self) -> None:
        raw_ics = _ics(
            GOOD_ICS
            + "\nLOCATION:Haus\\, Tel. +49 555 0192837\\, a.person@x.example"
            + "\nCATEGORIES:Musik\\, E-Mail: club@x.example",
            "SUMMARY:Lesung Tel. 030 / 23125123\nDTSTART;VALUE=DATE:20270201",
            "UID:only-contact@host.example\nSUMMARY:Telefon: +49 555 123456\nDTSTART;VALUE=DATE:20270202",
        )
        r = _rd(raw_ics, "ical")
        dumped = reading_to_json(r)
        assert "0192837" not in dumped
        assert "a.person@" not in dumped
        assert "club@x.example" not in dumped
        assert "23125123" not in dumped
        assert "123456" not in dumped
        assert r.records[0].location_text == "Haus"
        assert r.records[0].categories_text == ("Musik",)
        # Fallback key built from cleaned title
        assert r.records[1].title == "Lesung"
        assert r.records[1].key == "lesung|2027-02-01"
        # Title empty after removal becomes missing_title
        assert any(n.code == "contact_removed" and n.field == "location_text" for n in r.notes)
        assert any(n.code == "contact_removed" and n.field == "categories_text" for n in r.notes)
        assert any(n.code == "contact_removed" and n.field == "title" for n in r.notes)
        assert any(n.code == "missing_title" and n.record == 2 for n in r.notes)

        # UID of form id@host stays
        r_uid = _rd(
            _ics("UID:event-42@cal.neubach.example\nSUMMARY:Ok\nDTSTART;VALUE=DATE:20270301"),
            "ical",
        )
        assert r_uid.records[0].key == "event-42@cal.neubach.example"

        # URL holding an email or phone in query string is dropped with contact_removed
        r_url = _rd(
            _tribe(
                {**GOOD_TRIBE, "url": "https://neubach.example/e?mail=a.person@x.example"},
                {**GOOD_TRIBE, "id": 2, "url": "https://neubach.example/e?tel=+495550192837"},
            ),
            "tribe",
        )
        assert r_url.records[0].url is None
        assert r_url.records[1].url is None
        assert [n.code for n in r_url.notes] == ["contact_removed", "contact_removed"]
        assert "a.person@" not in reading_to_json(r_url)
        assert "0192837" not in reading_to_json(r_url)

    def test_f2_non_contact_numbers_are_not_removed(self) -> None:
        title = "Treffen 05.01.2027 09:00 - 11:00 Jahr 2027 Eintritt 10,00 €"
        location = "Rathaus, Hauptstr. 13a, Raum B 2.01, 01234 Neubach"
        r = _rd(
            _tribe(
                {
                    **GOOD_TRIBE,
                    "title": title,
                    "venue": {"venue": location},
                    "categories": [{"name": "Jahrgang 2026-2027"}, {"name": "Preis 0,50 €"}],
                }
            ),
            "tribe",
        )
        assert r.records[0].title == title
        assert r.records[0].location_text == location
        assert r.records[0].categories_text == ("Jahrgang 2026-2027", "Preis 0,50 €")
        assert not any(n.code == "contact_removed" for n in r.notes)

    def test_f3_overflow_is_a_note(self) -> None:
        r = _rd(
            _tribe(
                {**GOOD_TRIBE, "start_date": "9999-12-31T23:59:59Z", "timezone": ""}, GOOD_TRIBE
            ),
            "tribe",
        )
        assert len(r.records) == 1
        assert any(n.code == "invalid_start" and n.record == 0 for n in r.notes)

        r_dur = _rd(
            _ics(GOOD_ICS + "\nDURATION:P99999999D", GOOD_ICS.replace("g1", "g2")),
            "ical",
        )
        assert len(r_dur.records) == 2
        assert r_dur.records[0].end is None
        assert any(n.code == "invalid_end" and n.record == 0 for n in r_dur.notes)

    def test_f3_deep_json_and_lone_surrogate(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        deep = '{"events":' + "[" * 200000 + "]" * 200000 + "}"
        assert _rd(deep, "tribe").state == "not_a_calendar"
        deep_d1 = '{"items":' + "[" * 200000 + "]" * 200000 + "}"
        assert _rd(deep_d1, "destination_one").state == "not_a_calendar"

        surrogate_json = (
            '{"events":[{"id":1,"title":"Bad \\ud800 Title","start_date":"2027-01-10 10:00:00",'
            '"timezone":"Europe/Berlin"}]}'
        )
        r = _rd(surrogate_json, "tribe")
        assert r.state == "ok"
        assert "\ufffd" in r.records[0].title
        assert "\ud800" not in r.records[0].title
        assert any(n.code == "surrogate_replaced" and n.field == "title" for n in r.notes)

        # CLI must print surrogate-repaired output without UnicodeEncodeError
        p = tmp_path / "surrogate.json"
        p.write_text(surrogate_json, encoding="utf-8")
        assert main(["read", str(p), "--format", "tribe"]) == 0
        out = capsys.readouterr().out
        assert "\\ufffd" in out or "\ufffd" in out

    def test_f4_alarm_and_vtimezone_do_not_cost_the_file(self) -> None:
        r_alarm = _rd(
            _ics(GOOD_ICS + "\nBEGIN:VALARM\nTRIGGER:x\nEND:VALARM", GOOD_ICS.replace("g1", "g2")),
            "ical",
        )
        assert [rec.key for rec in r_alarm.records] == ["g1", "g2"]

        bad_vtz = "BEGIN:VTIMEZONE\nTZID:Europe/Berlin\nBEGIN:STANDARD\nDTSTART:broken\nEND:STANDARD\nEND:VTIMEZONE"
        r_vtz = _rd(_ics(GOOD_ICS, header=bad_vtz), "ical")
        assert len(r_vtz.records) == 1

    def test_f5_all_broken_is_unreadable_and_windows_zone_resolves(self) -> None:
        r_bad = _rd(_ics("UID:a\nSUMMARY:A\nDTSTART:junk"), "ical")
        assert r_bad.state == "unreadable"

        r_skip = _rd(
            _ics("UID:a\nSUMMARY:Skip Me\nDTSTART;VALUE=DATE:20270110"),
            "ical",
            quirks={"skip_titles": ["Skip Me"]},
        )
        assert r_skip.state == "empty"

        r_win = _rd(
            _ics(
                "UID:w1\nSUMMARY:Outlook Event\nDTSTART;TZID=W. Europe Standard Time:20270110T100000"
            ),
            "ical",
        )
        assert r_win.state == "ok"
        assert r_win.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 10, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert r_win.notes == ()

    def test_f6_prefix_skip_and_contact_after_rss_pattern(self) -> None:
        pattern = r"^(?P<date>[\d.]+):\s+(?P<title>.+)$"
        r = _rd(
            _rss(
                "<title>14.01.2027: ENTFÄLLT - Blutspende Tel. +49 555 987654</title>",
                "<title>15.01.2027: Ignore Me</title>",
            ),
            "rss",
            rss_title_pattern=pattern,
            quirks={"cancelled_prefixes": ["ENTFÄLLT - "], "skip_titles": ["Ignore Me"]},
        )
        assert len(r.records) == 1
        assert r.records[0].status == "cancelled"
        assert r.records[0].title == "Blutspende"
        assert any(n.code == "cancelled_prefix_stripped" for n in r.notes)
        assert any(n.code == "contact_removed" for n in r.notes)
        assert "987654" not in reading_to_json(r)

    def test_f7_xhtml_for_rss_is_page_while_entities_stay_error(self) -> None:
        xhtml = (
            '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" '
            '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">'
            "<html><body>Keine Termine</body></html>"
        )
        assert _rd(xhtml, "rss", quirks={"empty_page_text": "Keine Termine"}).state == "empty"
        assert _rd(xhtml, "rss").state == "not_a_calendar"
        assert _rd(xhtml, "rss", quirks={"refusal_texts": ["Keine Termine"]}).state == "refused"

        legacy = (
            '<!DOCTYPE html SYSTEM "about:legacy-compat"><html><body>Keine Termine</body></html>'
        )
        assert _rd(legacy, "rss", quirks={"empty_page_text": "Keine Termine"}).state == "empty"

        xxe_html = '<!DOCTYPE html [<!ENTITY x "boom">]><html><body>&x;</body></html>'
        with pytest.raises(UnsafeXmlError):
            _rd(xxe_html, "rss")

        ext_dtd = '<!DOCTYPE rss SYSTEM "https://neubach.example/feed.dtd"><rss version="2.0"><channel/></rss>'
        with pytest.raises(UnsafeXmlError):
            _rd(ext_dtd, "rss")

    def test_f8_event_key_and_stable_record_key(self) -> None:
        a = {"start": "2027-01-10T10:00:00+01:00", "tz": "Europe/Berlin"}
        b = {"start": "2027-01-11T10:00:00+01:00", "tz": "Europe/Berlin"}
        r1 = _rd(_d1({**GOOD_D1, "timeIntervals": [a]}), "destination_one")
        r2 = _rd(_d1({**GOOD_D1, "timeIntervals": [a, b]}), "destination_one")
        assert r1.records[0].key == r2.records[0].key == "1#2027-01-10T10:00:00+01:00"
        assert r1.records[0].event_key == "1"
        assert r2.records[0].event_key == "1"
        assert r2.records[1].event_key == "1"

        # iCalendar: master + RECURRENCE-ID share event_key, distinct key, no duplicate_key
        r_ical = _rd(
            _ics(
                "UID:s1\nSUMMARY:Series\nDTSTART;TZID=Europe/Berlin:20270110T100000\nRRULE:FREQ=WEEKLY",
                "UID:s1\nSUMMARY:Series Moved\nRECURRENCE-ID;TZID=Europe/Berlin:20270117T100000\n"
                "DTSTART;TZID=Europe/Berlin:20270118T110000",
            ),
            "ical",
        )
        assert r_ical.records[0].event_key == "s1"
        assert r_ical.records[0].key == "s1"
        assert r_ical.records[1].event_key == "s1"
        assert r_ical.records[1].key == "s1#2027-01-17T10:00:00+01:00"
        assert not any(n.code == "duplicate_key" for n in r_ical.notes)

        # Others: event_key equals key
        r_tribe = _rd(_tribe(GOOD_TRIBE), "tribe")
        assert r_tribe.records[0].event_key == r_tribe.records[0].key
