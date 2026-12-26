"""Unit tests for time zones, UTC conversion, dates, and unknown zones (Req 5)."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from event_feeds import FetchMeta, LocalDateTime, Note, Quirks, ReadOptions, read_bytes

FETCHED = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
ADDR = "https://neubach.example/cal.ics"


def _fetch_for(data: bytes) -> FetchMeta:
    return FetchMeta(
        fetched_at=FETCHED,
        address=ADDR,
        sha256=hashlib.sha256(data).hexdigest(),
    )


@pytest.mark.unit
class TestTimesAndZones:
    """Zone preservation, UTC conversion, date-only values, and unknown zones."""

    def test_named_zone_in_file_is_kept(self) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:ny-1\n"
            b"SUMMARY:Partner Town Call\n"
            b"DTSTART;TZID=America/New_York:20270210T090000\n"
            b"DTEND;TZID=America/New_York:20270210T103000\n"
            b"END:VEVENT\nEND:VCALENDAR\n"
        )
        reading = read_bytes(
            ics,
            fetch=_fetch_for(ics),
            fmt="ical",
            options=ReadOptions(zone="Europe/Berlin"),
        )
        assert reading.state == "ok"
        rec = reading.records[0]
        assert rec.start == LocalDateTime(
            at=datetime(2027, 2, 10, 9, 0, tzinfo=ZoneInfo("America/New_York")),
            zone="America/New_York",
        )
        assert rec.end == LocalDateTime(
            at=datetime(2027, 2, 10, 10, 30, tzinfo=ZoneInfo("America/New_York")),
            zone="America/New_York",
        )

    def test_utc_converted_to_target_zone_when_quirk_off(self) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:utc-1\n"
            b"SUMMARY:Winter Walk\n"
            b"DTSTART:20270109T133000Z\n"
            b"DTEND:20270109T153000Z\n"
            b"END:VEVENT\nEND:VCALENDAR\n"
        )
        reading = read_bytes(
            ics,
            fetch=_fetch_for(ics),
            fmt="ical",
            options=ReadOptions(zone="Europe/Berlin", quirks=Quirks(utc_is_local=False)),
        )
        rec = reading.records[0]
        assert rec.start == LocalDateTime(
            at=datetime(2027, 1, 9, 14, 30, tzinfo=ZoneInfo("Europe/Berlin")),
            zone="Europe/Berlin",
        )
        assert rec.end == LocalDateTime(
            at=datetime(2027, 1, 9, 16, 30, tzinfo=ZoneInfo("Europe/Berlin")),
            zone="Europe/Berlin",
        )

    def test_date_without_time_stays_date_and_missing_end_stays_null(self) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:day-1\n"
            b"SUMMARY:Village Festival\n"
            b"DTSTART;VALUE=DATE:20270615\n"
            b"END:VEVENT\nEND:VCALENDAR\n"
        )
        reading = read_bytes(ics, fetch=_fetch_for(ics), fmt="ical")
        rec = reading.records[0]
        assert rec.start == date(2027, 6, 15)
        assert type(rec.start) is date
        assert rec.end is None

    def test_unknown_zone_becomes_note_never_guessed(self) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\n"
            b"BEGIN:VEVENT\nUID:bad-start-tz\nSUMMARY:Bad Start Zone\n"
            b"DTSTART;TZID=Mars/Olympus:20270301T100000\n"
            b"END:VEVENT\n"
            b"BEGIN:VEVENT\nUID:bad-end-tz\nSUMMARY:Bad End Zone\n"
            b"DTSTART;TZID=Europe/Berlin:20270302T100000\n"
            b"DTEND;TZID=Saturn/Titan:20270302T120000\n"
            b"END:VEVENT\n"
            b"END:VCALENDAR\n"
        )
        reading = read_bytes(ics, fetch=_fetch_for(ics), fmt="ical")
        assert reading.state == "ok"
        assert len(reading.records) == 1
        assert reading.records[0].key == "bad-end-tz"
        assert reading.records[0].end is None
        assert Note(code="unknown_timezone", record=0, field="start") in reading.notes
        assert Note(code="unknown_timezone", record=1, field="end") in reading.notes

    def test_unknown_rss_pubdate_timezone_becomes_note_never_guessed(self) -> None:
        rss = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b"<rss version='2.0'><channel><title>T</title>"
            b"<item><guid>r1</guid><title>Unknown Zone Event</title>"
            b"<pubDate>Mon, 18 Jan 2027 18:00:00 BOGUSTZ</pubDate></item>"
            b"</channel></rss>"
        )
        reading = read_bytes(rss, fetch=_fetch_for(rss), fmt="rss")
        assert reading.state == "unreadable"
        assert reading.records == ()
        assert Note(code="unknown_timezone", record=0, field="start") in reading.notes

    def test_ical_x_wr_timezone_applies_to_floating_datetimes(self) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\nX-WR-TIMEZONE:Europe/Vienna\n"
            b"BEGIN:VEVENT\nUID:f1\nSUMMARY:Floating Event\n"
            b"DTSTART:20270305T140000\nEND:VEVENT\nEND:VCALENDAR\n"
        )
        reading = read_bytes(
            ics,
            fetch=_fetch_for(ics),
            fmt="ical",
            options=ReadOptions(zone="Europe/Berlin"),
        )
        assert reading.state == "ok"
        assert reading.records[0].start == LocalDateTime(
            at=datetime(2027, 3, 5, 14, 0, tzinfo=ZoneInfo("Europe/Vienna")),
            zone="Europe/Vienna",
        )
