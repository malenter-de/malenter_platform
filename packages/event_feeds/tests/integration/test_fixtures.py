"""Integration tests over invented fixtures of fictional municipality Neubach (Req 14)."""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from event_feeds import LocalDateTime, Note, Reading, read_file, reading_from_json

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FETCHED_AT = "2026-12-25T12:20:17+00:00"
BERLIN = ZoneInfo("Europe/Berlin")


def _read_fixture(
    name: str,
    fmt: str,
    *,
    options: dict[str, object] | None = None,
) -> tuple[Reading, str]:
    path = FIXTURES / name
    raw = path.read_bytes()
    fetch: dict[str, object] = {
        "fetched_at": FETCHED_AT,
        "address": f"https://neubach.example/fixtures/{name}",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "state": "ok",
    }
    payload = read_file(path, fetch, fmt, options or {"zone": "Europe/Berlin"})
    return reading_from_json(payload), payload


@pytest.mark.integration
class TestInventedNeubachFixtures:
    """Every trait from 'What can be subscribed to today' covered with invented fixtures."""

    def test_council_ics_allris_uid_ignore_end_cancelled_prefix_and_exceptions(self) -> None:
        reading, raw_json = _read_fixture(
            "council.ics",
            "ical",
            options={
                "zone": "Europe/Berlin",
                "quirks": {
                    "ignore_end": True,
                    "cancelled_prefixes": ["ENTFÄLLT - "],
                },
            },
        )
        assert reading.state == "ok"
        assert len(reading.records) == 4
        assert reading.records[0].key == "ALLRIS-Sitzung-401"
        assert reading.records[0].end is None
        assert reading.records[1].title == "Bauausschuss Neubach"
        assert reading.records[1].status == "cancelled"
        assert Note(code="cancelled_prefix_stripped", record=1, field="title") in reading.notes
        assert reading.records[2].rule == "FREQ=MONTHLY;BYDAY=1TH"
        assert reading.records[2].exdates == (
            LocalDateTime(at=datetime(2027, 5, 6, 19, 0, tzinfo=BERLIN), zone="Europe/Berlin"),
        )
        assert reading.records[3].recurrence_id == LocalDateTime(
            at=datetime(2027, 4, 1, 19, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert "amt@neubach.example" not in raw_json
        assert "rat@neubach.example" not in raw_json

    def test_party_utc_ics_no_uid_true_utc_and_date_only(self) -> None:
        reading, _ = _read_fixture("party_utc.ics", "ical")
        assert reading.state == "ok"
        assert len(reading.records) == 3
        assert reading.records[0].key == "rundgang durch oberneubach|2027-01-09"
        assert reading.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 9, 14, 30, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert reading.records[1].end is None
        assert reading.records[2].start == date(2027, 5, 1)

    def test_parish_ics_zero_duration_preserved(self) -> None:
        reading, _ = _read_fixture("parish.ics", "ical")
        assert reading.state == "ok"
        assert len(reading.records) == 2
        assert reading.records[0].start == reading.records[0].end
        assert reading.records[1].categories_text == ("Gottesdienste", "Regional")

    def test_village_html_when_empty_and_long_spanning_ics(self) -> None:
        as_not_cal, _ = _read_fixture("village_empty.html", "ical")
        assert as_not_cal.state == "not_a_calendar"

        as_empty, _ = _read_fixture(
            "village_empty.html",
            "ical",
            options={
                "zone": "Europe/Berlin",
                "quirks": {
                    "empty_page_text": "Es wurden keine bevorstehenden Veranstaltungen gefunden."
                },
            },
        )
        assert as_empty.state == "empty"

        reading, _ = _read_fixture("village.ics", "ical")
        assert reading.state == "ok"
        assert len(reading.records) == 2
        assert isinstance(reading.records[1].end, LocalDateTime)
        assert reading.records[1].end.at.year == 2028

    def test_club_ics_skip_titles_and_rrule(self) -> None:
        without_skip, _ = _read_fixture("club.ics", "ical")
        assert len(without_skip.records) == 3

        with_skip, _ = _read_fixture(
            "club.ics",
            "ical",
            options={"zone": "Europe/Berlin", "quirks": {"skip_titles": ["Bahn gesperrt"]}},
        )
        assert len(with_skip.records) == 2
        assert with_skip.records[0].rule == "FREQ=MONTHLY;INTERVAL=1;BYDAY=1WE"

    def test_empty_rss_and_association_local_utc_rss(self) -> None:
        empty_reading, _ = _read_fixture("empty.rss", "rss")
        assert empty_reading.state == "empty"
        assert empty_reading.records == ()

        assoc, raw_json = _read_fixture(
            "association.rss",
            "rss",
            options={"zone": "Europe/Berlin", "quirks": {"utc_is_local": True}},
        )
        assert assoc.state == "ok"
        assert len(assoc.records) == 2
        assert assoc.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 18, 18, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert assoc.records[0].end is None
        assert "erika@neubach.example" not in raw_json
        assert "123456" not in raw_json

    def test_donation_rss_with_title_pattern(self) -> None:
        pattern = (
            r"^(?P<location>.+?)\s+am\s+(?P<date>\d{2}\.\d{2}\.\d{4}),\s+"
            r"(?P<start_time>\d{2}:\d{2})\s+Uhr\s+bis\s+(?P<end_time>\d{2}:\d{2})\s+Uhr$"
        )
        reading, _raw_json = _read_fixture(
            "donation.rss",
            "rss",
            options={"zone": "Europe/Berlin", "rss": {"title_pattern": pattern}},
        )
        assert reading.state == "ok"
        assert len(reading.records) == 2
        assert reading.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 14, 15, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert reading.records[0].end == LocalDateTime(
            at=datetime(2027, 1, 14, 19, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert reading.records[0].location_text == "12345 Neubach"
        assert reading.records[0].text == "- Schulstraße 2 - Mehrzweckhalle"

    def test_tourism_destination_one_multi_interval_series_and_licences(self) -> None:
        reading, raw_json = _read_fixture("tourism.json", "destination_one")
        assert reading.state == "ok"
        assert reading.complete is True
        assert len(reading.records) == 5

        by_key = {rec.key: rec for rec in reading.records}
        assert by_key["e_2001#2027-05-06T17:00:00+02:00"].event_key == "e_2001"
        assert by_key["e_2001#2027-05-06T17:00:00+02:00"].rule == (
            "FREQ=WEEKLY;INTERVAL=2;BYDAY=TH;UNTIL=20270715T163000Z"
        )
        assert by_key["e_2001#2027-05-06T17:00:00+02:00"].licence == "CC-BY-SA"
        assert by_key["e_2002#2027-01-07T08:00:00+01:00"].event_key == "e_2002"
        assert by_key["e_2002#2027-01-07T08:00:00+01:00"].rule == "FREQ=WEEKLY;INTERVAL=1;BYDAY=TH"
        assert by_key["e_2002#2027-01-07T08:00:00+01:00"].exdates == (date(2027, 5, 6),)
        assert by_key["e_2002#2027-01-07T08:00:00+01:00"].licence == "CC-BY-NC-ND"
        assert by_key["e_2003#2027-02-25T19:30:00+01:00"].event_key == "e_2003"
        assert by_key["e_2003#2027-02-25T19:30:00+01:00"].end is None
        assert by_key["e_2003#2027-02-25T19:30:00+01:00"].licence is None
        assert "tourismus@neubach.example" not in raw_json
        assert "orga@neubach.example" not in raw_json
        # Unlabelled destination.one texts entry (no rel="details"/"teaser") is ignored.
        assert "Werbebeschreibung" not in raw_json

    def test_tribe_paginated_fixture(self) -> None:
        reading, raw_json = _read_fixture("tribe_page1.json", "tribe")
        assert reading.state == "ok"
        assert reading.complete is False
        assert len(reading.records) == 2
        assert reading.records[0].location_text == "St.-Marien-Kirche, Kirchweg 1, 12345 Neubach"
        assert reading.records[1].start == date(2027, 6, 20)
        assert reading.records[1].location_text is None
        assert "kantor@neubach.example" not in raw_json
        assert "443322" not in raw_json

    def test_heritage_jsonld_fixture(self) -> None:
        reading, raw_json = _read_fixture("heritage.html", "jsonld")
        assert reading.state == "ok"
        assert reading.complete is True
        assert len(reading.records) == 1
        rec = reading.records[0]
        assert rec.title == "Stammtisch Heimatkreis"
        assert rec.status == "confirmed"
        assert rec.end == date(2027, 1, 27)
        assert rec.location_text == "Alte Kate, Marktstr. 13, 12345 Neubach"
        assert "Max Beispiel" not in raw_json
        assert "max@neubach.example" not in raw_json
        assert "112233" not in raw_json
