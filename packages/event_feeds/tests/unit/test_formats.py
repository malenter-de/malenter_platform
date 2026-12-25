"""Unit tests for every format module, repetition, keys, pagination, and page error."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from event_feeds import (
    FetchMeta,
    LocalDateTime,
    Note,
    OptionsError,
    ReadOptions,
    UnsupportedFormatError,
    read_bytes,
)

FETCHED = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
ADDR = "https://neubach.example/feed"
BERLIN = ZoneInfo("Europe/Berlin")


def _fetch(data: bytes) -> FetchMeta:
    return FetchMeta(fetched_at=FETCHED, address=ADDR, sha256=hashlib.sha256(data).hexdigest())


@pytest.mark.unit
class TestFormatsAndContracts:
    """Format-specific parsing, repetition preservation, keys, and pagination."""

    def test_page_format_raises_clear_unsupported_error(self) -> None:
        raw = b"<html><body>Plain page</body></html>"
        with pytest.raises(UnsupportedFormatError, match="page"):
            read_bytes(raw, fetch=_fetch(raw), fmt="page")

    def test_unknown_format_raises_unsupported_error(self) -> None:
        raw = b"{}"
        with pytest.raises(UnsupportedFormatError):
            read_bytes(raw, fetch=_fetch(raw), fmt="csv")

    def test_ical_repetition_exceptions_override_status_and_duplicate_keys(self) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\n"
            b"BEGIN:VEVENT\nUID:series-1\nSUMMARY:Monthly Council\n"
            b"DTSTART;TZID=Europe/Berlin:20270106T180000\n"
            b"DURATION:PT2H\n"
            b"RRULE:FREQ=MONTHLY;INTERVAL=1;BYDAY=1WE\n"
            b"RDATE;TZID=Europe/Berlin:20270120T180000\n"
            b"EXDATE;TZID=Europe/Berlin:20270203T180000\n"
            b"STATUS:CONFIRMED\nCATEGORIES:Council,Public\n"
            b"LOCATION:Town Hall\nURL:https://neubach.example/council\n"
            b"END:VEVENT\n"
            b"BEGIN:VEVENT\nUID:series-1\nSUMMARY:Monthly Council (Moved)\n"
            b"RECURRENCE-ID;TZID=Europe/Berlin:20270303T180000\n"
            b"DTSTART;TZID=Europe/Berlin:20270304T190000\n"
            b"STATUS:TENTATIVE\n"
            b"END:VEVENT\n"
            b"BEGIN:VEVENT\nUID:dup-1\nSUMMARY:First Dup\n"
            b"DTSTART;VALUE=DATE:20270401\nSTATUS:CANCELLED\nEND:VEVENT\n"
            b"BEGIN:VEVENT\nUID:dup-1\nSUMMARY:Second Dup\n"
            b"DTSTART;VALUE=DATE:20270402\nEND:VEVENT\n"
            b"BEGIN:VEVENT\nSUMMARY:No UID Event\n"
            b"DTSTART;VALUE=DATE:20270501\nEND:VEVENT\n"
            b"BEGIN:VEVENT\nUID:broken-1\nSUMMARY:Broken Date\n"
            b"DTSTART:not-a-date\nEND:VEVENT\n"
            b"END:VCALENDAR\n"
        )
        reading = read_bytes(ics, fetch=_fetch(ics), fmt="ical")
        assert reading.state == "ok"
        assert reading.complete is True
        assert len(reading.records) == 5

        master = reading.records[0]
        assert master.rule == "FREQ=MONTHLY;INTERVAL=1;BYDAY=1WE"
        assert master.dates == (
            LocalDateTime(at=datetime(2027, 1, 20, 18, 0, tzinfo=BERLIN), zone="Europe/Berlin"),
        )
        assert master.exdates == (
            LocalDateTime(at=datetime(2027, 2, 3, 18, 0, tzinfo=BERLIN), zone="Europe/Berlin"),
        )
        assert master.end == LocalDateTime(
            at=datetime(2027, 1, 6, 20, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert master.status == "confirmed"
        assert master.categories_text == ("Council", "Public")

        override = reading.records[1]
        assert override.event_key == "series-1"
        assert override.key == "series-1#2027-03-03T18:00:00+01:00"
        assert override.recurrence_id == LocalDateTime(
            at=datetime(2027, 3, 3, 18, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert override.status == "tentative"

        # Both duplicate-key records stay with a note; master+override did not emit duplicate_key
        assert reading.records[2].key == "dup-1"
        assert reading.records[2].status == "cancelled"
        assert reading.records[3].key == "dup-1"
        assert reading.records[3].status == "unstated"
        assert reading.records[4].key == "no uid event|2027-05-01"
        assert Note(code="duplicate_key", record=3, field="key") in reading.notes
        assert Note(code="invalid_start", record=5, field="start") in reading.notes

    def test_rss_title_pattern_option_and_invalid_pattern(self) -> None:
        rss = (
            b'<?xml version="1.0" encoding="UTF-8"?>\n'
            b"<rss version='2.0'><channel><title>Donations</title>"
            b"<item><guid>d-1</guid><link>https://neubach.example/d/1</link>"
            b"<title>12345 Neubach am 14.01.2027, 15:00 Uhr bis 19:00 Uhr</title></item>"
            b"<item><guid>d-2</guid><title>No date in this title</title></item>"
            b"</channel></rss>"
        )
        pattern = (
            r"^(?P<location>.+?)\s+am\s+(?P<date>\d{2}\.\d{2}\.\d{4}),\s+"
            r"(?P<start_time>\d{2}:\d{2})\s+Uhr\s+bis\s+(?P<end_time>\d{2}:\d{2})\s+Uhr$"
        )
        reading = read_bytes(
            rss,
            fetch=_fetch(rss),
            fmt="rss",
            options=ReadOptions(zone="Europe/Berlin", rss_title_pattern=pattern),
        )
        assert reading.state == "ok"
        assert len(reading.records) == 1
        rec = reading.records[0]
        assert rec.key == "d-1"
        assert rec.location_text == "12345 Neubach"
        assert rec.start == LocalDateTime(
            at=datetime(2027, 1, 14, 15, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert rec.end == LocalDateTime(
            at=datetime(2027, 1, 14, 19, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert Note(code="date_pattern_no_match", record=1, field="title") in reading.notes

        with pytest.raises(OptionsError):
            read_bytes(
                rss,
                fetch=_fetch(rss),
                fmt="rss",
                options=ReadOptions(rss_title_pattern="[unclosed"),
            )

    def test_tribe_pagination_all_day_and_venue_shapes(self) -> None:
        payload = {
            "total": 12,
            "total_pages": 3,
            "next_rest_url": "https://neubach.example/wp-json/tribe/events/v1/events?page=2",
            "events": [
                {
                    "id": 10,
                    "global_id": "neubach.example?id=10",
                    "title": "Spring &amp; Market",
                    "url": "https://neubach.example/event/spring-market/",
                    "start_date": "2027-04-10 00:00:00",
                    "end_date": "2027-04-10 23:59:59",
                    "all_day": True,
                    "timezone": "Europe/Berlin",
                    "venue": {
                        "venue": "Marktplatz",
                        "address": "Hauptstr. 1",
                        "zip": "12345",
                        "city": "Neubach",
                    },
                    "categories": [{"name": "Markets"}],
                    "status": "publish",
                },
                {
                    "id": 11,
                    "title": "Evening Lecture",
                    "start_date": "2027-04-12 19:00:00",
                    "end_date": "2027-04-12 21:00:00",
                    "all_day": False,
                    "timezone": "Europe/Berlin",
                    "venue": [],
                    "event_status": "canceled",
                },
                "not-an-object",
            ],
        }
        raw = json.dumps(payload).encode("utf-8")
        reading = read_bytes(raw, fetch=_fetch(raw), fmt="tribe")
        assert reading.state == "ok"
        assert reading.complete is False
        assert len(reading.records) == 2
        assert reading.records[0].title == "Spring & Market"
        assert reading.records[0].start == date(2027, 4, 10)
        assert reading.records[0].end == date(2027, 4, 10)
        assert reading.records[0].location_text == "Marktplatz, Hauptstr. 1, 12345 Neubach"
        assert reading.records[0].status == "unstated"
        assert reading.records[1].key == "11"
        assert reading.records[1].location_text is None
        assert reading.records[1].status == "cancelled"
        assert Note(code="event_skipped_invalid", record=2, field="event") in reading.notes

    def test_destination_one_rules_hide_end_licence_exceptions_and_pagination(self) -> None:
        payload = {
            "status": "OK",
            "count": 1,
            "overallcount": 5,
            "items": [
                {
                    "id": 42,
                    "global_id": "e_42",
                    "title": "Weekly Market",
                    "name": "Marktplatz",
                    "street": "Am Markt 1",
                    "zip": "12345",
                    "city": "Neubach",
                    "web": "https://neubach.example/market",
                    "categories": ["Markets"],
                    "attributes": [{"key": "license", "value": "CC-BY-SA"}],
                    "timeIntervalExceptions": ["2027-05-06"],
                    "timeIntervals": [
                        {
                            "start": "2027-04-01T08:00:00+02:00",
                            "end": "2027-04-01T12:00:00+02:00",
                            "tz": "Europe/Berlin",
                            "freq": "Weekly",
                            "interval": 2,
                            "weekdays": ["Thursday", "Saturday"],
                            "repeatUntil": "2027-06-30T12:00:00+02:00",
                        },
                        {
                            "start": "2027-07-10T18:00:00+02:00",
                            "end": "2027-07-10T23:59:00+02:00",
                            "tz": "Europe/Berlin",
                            "hideEnd": True,
                        },
                    ],
                }
            ],
        }
        raw = json.dumps(payload).encode("utf-8")
        reading = read_bytes(raw, fetch=_fetch(raw), fmt="destination_one")
        assert reading.state == "ok"
        assert reading.complete is False
        assert len(reading.records) == 2

        series_rec = reading.records[0]
        assert series_rec.rule == "FREQ=WEEKLY;INTERVAL=2;BYDAY=TH,SA;UNTIL=20270630T100000Z"
        assert series_rec.exdates == (date(2027, 5, 6),)
        assert series_rec.licence == "CC-BY-SA"
        assert series_rec.location_text == "Marktplatz, Am Markt 1, 12345 Neubach"

        single_rec = reading.records[1]
        assert single_rec.rule is None
        assert single_rec.end is None

    def test_jsonld_graph_event_subtypes_and_partial_failure(self) -> None:
        html_doc = (
            b"<!doctype html><html><head>"
            b'<script type="application/ld+json">'
            b'{"@context":"https://schema.org","@graph":['
            b'{"@type":"Organization","name":"Neubach"},'
            b'{"@type":"MusicEvent","name":"Summer Concert","eventStatus":"https://schema.org/EventScheduled",'
            b'"startDate":"2027-07-05T19:30:00+02:00","endDate":"2027-07-05",'
            b'"location":{"@type":"Place","name":"Park Stage","address":{"@type":"PostalAddress",'
            b'"streetAddress":"Parkweg 2","postalCode":"12345","addressLocality":"Neubach"}},'
            b'"url":"https://neubach.example/concert","license":"CC-BY-4.0"},'
            b'{"@type":"Event","name":"Broken Event","startDate":"not-a-date"}'
            b"]}</script></head><body>Hello</body></html>"
        )
        reading = read_bytes(html_doc, fetch=_fetch(html_doc), fmt="jsonld")
        assert reading.state == "ok"
        assert len(reading.records) == 1
        rec = reading.records[0]
        assert rec.key == "summer concert|2027-07-05"
        assert rec.status == "confirmed"
        assert rec.end == date(2027, 7, 5)
        assert rec.location_text == "Park Stage, Parkweg 2, 12345 Neubach"
        assert rec.licence == "CC-BY-4.0"
        assert Note(code="invalid_start", record=1, field="start") in reading.notes

    def test_empty_calendars_and_broken_files(self) -> None:
        empty_ics = b"BEGIN:VCALENDAR\nVERSION:2.0\nEND:VCALENDAR\n"
        assert read_bytes(empty_ics, fetch=_fetch(empty_ics), fmt="ical").state == "empty"

        empty_rss = (
            b'<?xml version="1.0"?><rss version="2.0"><channel><title>E</title></channel></rss>'
        )
        assert read_bytes(empty_rss, fetch=_fetch(empty_rss), fmt="rss").state == "empty"

        empty_tribe = b'{"events": [], "total": 0, "total_pages": 0}'
        assert read_bytes(empty_tribe, fetch=_fetch(empty_tribe), fmt="tribe").state == "empty"

        empty_d1 = b'{"items": [], "count": 0, "overallcount": 0}'
        assert read_bytes(empty_d1, fetch=_fetch(empty_d1), fmt="destination_one").state == "empty"

        garbage = b"<html><body>Not a calendar</body></html>"
        for fmt in ("ical", "rss", "tribe", "destination_one", "jsonld"):
            assert read_bytes(garbage, fetch=_fetch(garbage), fmt=fmt).state == "not_a_calendar"
