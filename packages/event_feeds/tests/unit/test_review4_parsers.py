"""Red regression tests for review 4 parser, stderr, and mutant findings (H2, M2, L1-L5)."""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import sys
import traceback
import warnings
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from event_feeds import (
    EventFeedsError,
    LocalDateTime,
    Note,
    read_bytes,
    reading_to_json,
)

FETCHED_AT = "2026-12-25T12:00:00+00:00"
BERLIN = ZoneInfo("Europe/Berlin")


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


def _ics(*events: str, header: str = "") -> str:
    body = "\n".join(f"BEGIN:VEVENT\n{ev}\nEND:VEVENT" for ev in events)
    extra = f"{header}\n" if header else ""
    return f"BEGIN:VCALENDAR\nVERSION:2.0\n{extra}{body}\nEND:VCALENDAR\n"


def _rss(*items: str) -> str:
    body = "".join(f"<item>{item}</item>" for item in items)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<rss version="2.0"><channel><title>T</title>{body}</channel></rss>'
    )


def _tribe(*events: object, **top: object) -> str:
    return json.dumps({"events": list(events), **top})


def _d1(*items: object, **top: object) -> str:
    return json.dumps({"items": list(items), **top})


def _ld(obj: object) -> str:
    return f'<html><script type="application/ld+json">{json.dumps(obj)}</script></html>'


GOOD_ICS = "UID:g1\nSUMMARY:Good\nDTSTART;TZID=Europe/Berlin:20270110T100000"
GOOD_TRIBE: dict[str, object] = {
    "id": 1,
    "title": "Good",
    "start_date": "2027-01-10 10:00:00",
    "timezone": "Europe/Berlin",
}
GOOD_D1: dict[str, object] = {
    "id": 1,
    "title": "Good",
    "timeIntervals": [{"start": "2027-01-10T10:00:00+01:00", "tz": "Europe/Berlin"}],
}
GOOD_LD: dict[str, object] = {
    "@type": "Event",
    "name": "Good",
    "startDate": "2027-01-10T10:00:00+01:00",
}


@pytest.mark.unit
class TestReview4ParsersAndMutants:
    """H2, M2, L1, L2, L4, L5, and destination.one monthly-by-weekday."""

    def test_h2_zone_name_not_on_stderr_via_cli(self, tmp_path: Path) -> None:
        ics = _ics(
            "UID:1\nSUMMARY:Rat\nDTSTART;TZID=/MARKER_H2.example/GEHEIM/Europe/Berlin:20270110T100000"
        )
        p = tmp_path / "tz.ics"
        p.write_text(ics, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-m", "event_feeds", "read", str(p), "--format", "ical"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        assert proc.returncode == 0
        assert proc.stderr == ""
        assert "MARKER_H2" not in proc.stdout + proc.stderr
        assert "GEHEIM" not in proc.stdout + proc.stderr

    def test_h2_warnings_and_library_logging_silenced_in_process(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ics = _ics(
            "UID:1\nSUMMARY:Rat\nDTSTART;TZID=/MARKER_H2_PROC.example/GEHEIM/Europe/Berlin:20270110T100000"
        )
        with warnings.catch_warnings(record=True) as caught_ical:
            warnings.simplefilter("always")
            r_ical = _rd(ics, "ical")
        assert r_ical.state == "unreadable"
        assert Note(code="unknown_timezone", record=0, field="start") in r_ical.notes
        assert caught_ical == []

        with warnings.catch_warnings(record=True) as caught_bs4:
            warnings.simplefilter("always")
            r_bs4 = _rd("https://neubach.example/only-a-url", "jsonld")
        assert r_bs4.state == "not_a_calendar"
        assert caught_bs4 == []

        captured_logs: list[logging.LogRecord] = []

        class _ListHandler(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                captured_logs.append(record)

        root_logger = logging.getLogger()
        handler = _ListHandler()
        root_logger.addHandler(handler)
        try:
            import icalendar

            orig_from_ical = icalendar.Calendar.from_ical

            def _logging_from_ical(st: object, *args: object, **kwargs: object):
                logging.getLogger("icalendar.timezone").warning("LOG_SECRET_MARKER")
                return orig_from_ical(st, *args, **kwargs)

            monkeypatch.setattr(icalendar.Calendar, "from_ical", _logging_from_ical)
            _rd(_ics(GOOD_ICS), "ical")
        finally:
            root_logger.removeHandler(handler)
        assert all("LOG_SECRET_MARKER" not in rec.getMessage() for rec in captured_logs)

    def test_m2_unexpected_reader_error_has_fixed_text_and_no_chained_cause(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from event_feeds import reader as reader_mod

        def _boom(*_args: object, **_kwargs: object):
            raise RuntimeError("SECRET_READER_CRASH_99")

        monkeypatch.setattr(reader_mod, "parse_ical", _boom)
        with pytest.raises(EventFeedsError) as exc_info:
            _rd(_ics(GOOD_ICS), "ical")
        exc = exc_info.value
        assert str(exc) == "unexpected error while reading calendar file"
        assert exc.__cause__ is None
        assert exc.__suppress_context__ is True
        tb = "".join(traceback.format_exception(exc))
        assert "SECRET_READER_CRASH_99" not in tb

    def test_m2_event_skipped_invalid_in_ical_rss_d1_and_jsonld(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from event_feeds import destination_one as d1_mod
        from event_feeds import ical as ical_mod
        from event_feeds import jsonld as ld_mod
        from event_feeds import rss as rss_mod

        orig_ical = ical_mod._parse_vevent
        monkeypatch.setattr(
            ical_mod,
            "_parse_vevent",
            lambda ev, **kw: (
                (_ for _ in ()).throw(RuntimeError("SECRET_ICAL"))
                if kw.get("idx") == 0
                else orig_ical(ev, **kw)
            ),
        )
        r_ical = _rd(_ics(GOOD_ICS, GOOD_ICS.replace("g1", "g2")), "ical")
        assert [rec.key for rec in r_ical.records] == ["g2"]
        assert r_ical.notes == (Note(code="event_skipped_invalid", record=0, field="event"),)
        assert "SECRET_ICAL" not in reading_to_json(r_ical)

        orig_rss = rss_mod._parse_rss_item
        monkeypatch.setattr(
            rss_mod,
            "_parse_rss_item",
            lambda item, **kw: (
                (_ for _ in ()).throw(RuntimeError("SECRET_RSS"))
                if kw.get("idx") == 0
                else orig_rss(item, **kw)
            ),
        )
        r_rss = _rd(
            _rss(
                "<guid>r1</guid><title>One</title><pubDate>Sun, 10 Jan 2027 10:00:00 +0000</pubDate>",
                "<guid>r2</guid><title>Two</title><pubDate>Mon, 11 Jan 2027 10:00:00 +0000</pubDate>",
            ),
            "rss",
        )
        assert [rec.key for rec in r_rss.records] == ["r2"]
        assert r_rss.notes == (Note(code="event_skipped_invalid", record=0, field="event"),)
        assert "SECRET_RSS" not in reading_to_json(r_rss)

        r_d1_nonmap = _rd(_d1("not-a-mapping", GOOD_D1), "destination_one")
        assert [rec.event_key for rec in r_d1_nonmap.records] == ["1"]
        assert r_d1_nonmap.notes == (Note(code="event_skipped_invalid", record=0, field="event"),)

        orig_d1 = d1_mod._parse_d1_item
        monkeypatch.setattr(
            d1_mod,
            "_parse_d1_item",
            lambda item, **kw: (
                (_ for _ in ()).throw(RuntimeError("SECRET_D1"))
                if kw.get("idx") == 0
                else orig_d1(item, **kw)
            ),
        )
        r_d1 = _rd(_d1(GOOD_D1, {**GOOD_D1, "id": 2}), "destination_one")
        assert [rec.event_key for rec in r_d1.records] == ["2"]
        assert r_d1.notes == (Note(code="event_skipped_invalid", record=0, field="event"),)
        assert "SECRET_D1" not in reading_to_json(r_d1)

        # Fallback single-event parser returning None also emits event_skipped_invalid.
        monkeypatch.setattr(ical_mod, "parse_single_raw_vevent", lambda blk: None)
        bad_vtz = (
            "BEGIN:VTIMEZONE\nTZID:Bad\nBEGIN:STANDARD\nDTSTART:broken\nEND:STANDARD\nEND:VTIMEZONE"
        )
        r_ical_none = _rd(_ics(GOOD_ICS, header=bad_vtz), "ical")
        assert r_ical_none.state == "unreadable"
        assert r_ical_none.notes == (Note(code="event_skipped_invalid", record=0, field="event"),)

        orig_ld = ld_mod._parse_jsonld_event
        monkeypatch.setattr(
            ld_mod,
            "_parse_jsonld_event",
            lambda obj, **kw: (
                (_ for _ in ()).throw(RuntimeError("SECRET_LD"))
                if kw.get("idx") == 0
                else orig_ld(obj, **kw)
            ),
        )
        r_ld = _rd(_ld([GOOD_LD, {**GOOD_LD, "name": "Second"}]), "jsonld")
        assert [rec.title for rec in r_ld.records] == ["Second"]
        assert r_ld.notes == (Note(code="event_skipped_invalid", record=0, field="event"),)
        assert "SECRET_LD" not in reading_to_json(r_ld)

    def test_m2_jsonld_licence_url_userinfo_fallback_tz_and_unclosed_last_vevent(self) -> None:
        r_lic = _rd(
            _ld({**GOOD_LD, "license": "CC-BY, info@verein.example, 030 23125123"}),
            "jsonld",
        )
        dumped = reading_to_json(r_lic)
        assert "info@" not in dumped
        assert "23125123" not in dumped
        assert Note(code="contact_removed", record=0, field="licence") in r_lic.notes

        r_user = _rd(_tribe({**GOOD_TRIBE, "url": "https://user@neubach.example/event"}), "tribe")
        assert r_user.records[0].url is None
        assert "user@" not in reading_to_json(r_user)
        assert Note(code="invalid_url", record=0, field="url") in r_user.notes

        bad_vtz = (
            "X-WR-TIMEZONE:America/New_York\n"
            "BEGIN:VTIMEZONE\nTZID:Bad\nBEGIN:STANDARD\nDTSTART:broken\nEND:STANDARD\nEND:VTIMEZONE"
        )
        r_tz = _rd(
            _ics("UID:tz1\nSUMMARY:Floating\nDTSTART:20270110T100000", header=bad_vtz),
            "ical",
        )
        assert len(r_tz.records) == 1
        assert isinstance(r_tz.records[0].start, LocalDateTime)
        assert r_tz.records[0].start.zone == "America/New_York"

        unclosed_last = (
            "BEGIN:VCALENDAR\nVERSION:2.0\n"
            "BEGIN:VEVENT\nUID:1\nSUMMARY:A\nDTSTART:20270110T100000Z\n"
            "END:VCALENDAR\n"
        )
        assert _rd(unclosed_last, "ical").state == "not_a_calendar"

        trailing_unclosed = "BEGIN:VCALENDAR\nVERSION:2.0\nEND:VCALENDAR\nBEGIN:VEVENT\nUID:1\n"
        assert _rd(trailing_unclosed, "ical").state == "not_a_calendar"

    def test_l1_unclosed_first_vevent_makes_file_not_a_calendar(self) -> None:
        raw = (
            "BEGIN:VCALENDAR\nVERSION:2.0\n"
            "BEGIN:VEVENT\nUID:1\nSUMMARY:One\nDTSTART;TZID=Europe/Berlin:20270110T100000\n"
            "BEGIN:VEVENT\nUID:2\nSUMMARY:Two\nDTSTART;TZID=Europe/Berlin:20270110T100000\nEND:VEVENT\n"
            "BEGIN:VEVENT\nUID:3\nSUMMARY:Three\nDTSTART;TZID=Europe/Berlin:20270110T100000\nEND:VEVENT\n"
            "END:VCALENDAR\n"
        )
        r = _rd(raw, "ical")
        assert r.state == "not_a_calendar"
        assert r.records == ()

    def test_l2_unknown_xml_encoding_is_not_a_calendar(self) -> None:
        r = _rd('<?xml version="1.0" encoding="X-FOO"?><rss/>', "rss")
        assert r.state == "not_a_calendar"

    def test_l4_rss_title_end_before_start_rolls_over_up_to_12h(self) -> None:
        pat = (
            r"^(?P<title>.+?)\s+am\s+(?P<date>\d{2}\.\d{2}\.\d{4}),\s+"
            r"(?P<start_time>\d{2}:\d{2})\s*-\s*(?P<end_time>\d{2}:\d{2})\s+Uhr$"
        )
        r_ok = _rd(
            _rss(
                "<title>Nacht am 14.01.2027, 22:00 - 01:00 Uhr</title>",
                "<title>Schicht am 14.01.2027, 22:00 - 10:00 Uhr</title>",
                "<title>Lang am 14.01.2027, 22:00 - 20:00 Uhr</title>",
            ),
            "rss",
            rss_title_pattern=pat,
        )
        assert r_ok.records[0].end == LocalDateTime(
            at=datetime(2027, 1, 15, 1, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert r_ok.records[1].end == LocalDateTime(
            at=datetime(2027, 1, 15, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert r_ok.records[2].end is None
        assert r_ok.notes == (Note(code="invalid_end", record=2, field="end"),)

        pat_dates = r"^(?P<title>.+?)\s+(?P<date>\d{2}\.\d{2}\.\d{4})\s*-\s*(?P<end_date>\d{2}\.\d{2}\.\d{4})$"
        r_date = _rd(
            _rss("<title>Fehler 14.01.2027 - 13.01.2027</title>"),
            "rss",
            rss_title_pattern=pat_dates,
        )
        assert r_date.records[0].end is None
        assert r_date.notes == (Note(code="invalid_end", record=0, field="end"),)

    def test_l5_html_entities_decoded_once_in_all_formats(self) -> None:
        r_ical = _rd(
            _ics(
                "SUMMARY:Kaffee &amp; Kuchen\nLOCATION:Haus &amp; Hof\n"
                "CATEGORIES:Kunst &amp; Kultur\nDTSTART;VALUE=DATE:20270501",
                "UID:double\nSUMMARY:A &amp;amp; B\nDTSTART;VALUE=DATE:20270502",
            ),
            "ical",
        )
        assert r_ical.records[0].title == "Kaffee & Kuchen"
        assert r_ical.records[0].location_text == "Haus & Hof"
        assert r_ical.records[0].categories_text == ("Kunst & Kultur",)
        assert r_ical.records[1].title == "A &amp; B"

        r_ld = _rd(
            _ld(
                {
                    "@type": "Event",
                    "name": "Kaffee &amp; Kuchen",
                    "startDate": "2027-05-01",
                    "location": {"@type": "Place", "name": "Haus &amp; Hof"},
                    "keywords": ["Kunst &amp; Kultur"],
                }
            ),
            "jsonld",
        )
        assert r_ld.records[0].title == "Kaffee & Kuchen"
        assert r_ld.records[0].location_text == "Haus & Hof"
        assert r_ld.records[0].categories_text == ("Kunst & Kultur",)
        assert r_ld.records[0].key == r_ical.records[0].key

        r_tribe = _rd(
            _tribe(
                {
                    "title": "Kaffee &amp; Kuchen",
                    "start_date": "2027-05-01",
                    "all_day": True,
                    "venue": {"venue": "Haus &amp; Hof"},
                    "categories": [{"name": "Kunst &amp; Kultur"}],
                },
                {
                    "id": 2,
                    "title": "A &amp;amp; B",
                    "start_date": "2027-05-02",
                    "all_day": True,
                },
            ),
            "tribe",
        )
        assert r_tribe.records[0].title == "Kaffee & Kuchen"
        assert r_tribe.records[0].location_text == "Haus & Hof"
        assert r_tribe.records[0].categories_text == ("Kunst & Kultur",)
        assert r_tribe.records[0].key == r_ical.records[0].key
        assert r_tribe.records[1].title == "A &amp; B"

        r_d1 = _rd(
            _d1(
                {
                    **GOOD_D1,
                    "title": "Kaffee &amp; Kuchen",
                    "name": "Haus &amp; Hof",
                    "categories": ["Kunst &amp; Kultur"],
                }
            ),
            "destination_one",
        )
        assert r_d1.records[0].title == "Kaffee & Kuchen"
        assert r_d1.records[0].location_text == "Haus & Hof"
        assert r_d1.records[0].categories_text == ("Kunst & Kultur",)

        pat = r"^(?P<location>.+?)\s+am\s+(?P<date>\d{2}\.\d{2}\.\d{4}):\s+(?P<title>.+)$"
        r_rss = _rd(
            _rss(
                "<title><![CDATA[Haus &amp; Hof am 01.05.2027: Kaffee &amp; Kuchen]]></title>"
                "<category><![CDATA[Kunst &amp; Kultur]]></category>"
            ),
            "rss",
            rss_title_pattern=pat,
        )
        assert r_rss.records[0].title == "Kaffee & Kuchen"
        assert r_rss.records[0].location_text == "Haus & Hof"
        assert r_rss.records[0].categories_text == ("Kunst & Kultur",)

    def test_destination_one_monthly_by_weekday_emits_unsupported_rule(self) -> None:
        r = _rd(
            _d1(
                {
                    **GOOD_D1,
                    "timeIntervals": [
                        {
                            "start": "2027-01-12T10:00:00+01:00",
                            "tz": "Europe/Berlin",
                            "freq": "Monthly",
                            "weekdays": ["Tuesday"],
                        }
                    ],
                }
            ),
            "destination_one",
        )
        assert r.state == "ok"
        assert len(r.records) == 1
        assert r.records[0].rule is None
        assert r.notes == (Note(code="unsupported_rule", record=0, field="rule"),)
