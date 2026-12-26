"""Regression tests: numbers beside numbers, long links, shifted rules, backwards ends.

Telephone numbers are the Bundesnetzagentur's fiction numbers.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from event_feeds import LocalDateTime, Note, Reading, read_bytes
from event_feeds.contacts import strip_contacts, url_has_contact

BERLIN = ZoneInfo("Europe/Berlin")
PHONES = (
    "030 23125123",
    "030/23125123",
    "030-23125-123",
    "(030) 23125123",
    "(0 30) 23 12 51 23",
    "0171 3920011",
    "0171/392 00 11",
    "+49 30 23125123",
    "+49 (0)30 23125123",
    "0049 30 23125123",
)
BEFORE = (
    "Dorfstr. 5",
    "Dorfstr. 12",
    "Dorfstr. 5a",
    "Gruppe 1",
    "Nr. 3",
    "Eintritt 5,00",
    "18-20",
    "60+",
    "2027",
    "23714",
    "040 66969123",
)
AFTER = ("23714 Neubach", "040 66969123", "5 Euro", "2027")


def _rd(raw: str, fmt: str, **options: object) -> Reading:
    data = raw.encode("utf-8")
    return read_bytes(
        data,
        fetch={
            "fetched_at": "2026-12-25T12:00:00+00:00",
            "address": "https://neubach.example/feed",
            "sha256": hashlib.sha256(data).hexdigest(),
        },
        fmt=fmt,
        options=options or None,
    )


def _ics(event: str, header: str = "") -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", *([header] if header else [])]
    lines += ["BEGIN:VEVENT", *event.split("\n"), "END:VEVENT", "END:VCALENDAR", ""]
    return "\r\n".join(lines)


def _tribe(**event: object) -> str:
    base = {"id": 1, "title": "T", "start_date": "2027-01-10 10:00:00", "timezone": "Europe/Berlin"}
    return json.dumps({"events": [{**base, **event}]})


def _rss(title: str, channel: str = "") -> str:
    return (
        "<?xml version='1.0'?><rss xmlns:atom='http://www.w3.org/2005/Atom'><channel>"
        f"{channel}<item><title>{title}</title></item></channel></rss>"
    )


def _digit_groups(text: str) -> set[str]:
    return set(re.findall(r"\d{3,}", text))


@pytest.mark.parametrize("phone", PHONES)
@pytest.mark.parametrize("before", BEFORE)
def test_phone_after_another_number_is_removed(before: str, phone: str) -> None:
    cleaned, removed = strip_contacts(f"Treffen {before} {phone}")
    assert removed
    left = _digit_groups(cleaned or "") - _digit_groups(before)
    assert left == set(), cleaned


@pytest.mark.parametrize("phone", PHONES)
@pytest.mark.parametrize("after", AFTER)
def test_phone_before_another_number_is_removed(after: str, phone: str) -> None:
    cleaned, removed = strip_contacts(f"Anmeldung {phone} {after}")
    assert removed
    left = _digit_groups(cleaned or "") - _digit_groups(after)
    assert left == set(), cleaned


def test_two_phones_after_an_introducing_word_are_both_removed() -> None:
    assert strip_contacts("Kurs, Tel. 030 23125123 040 66969123") == ("Kurs", True)


def test_phone_on_its_own_line_of_a_location_is_removed() -> None:
    raw = _ics(
        "UID:1\nSUMMARY:A\nDTSTART:20270110T170000Z\n"
        "LOCATION:Gemeindehaus\\nDorfstr. 5\\n030 23125123"
    )
    reading = _rd(raw, "ical")
    assert reading.records[0].location_text == "Gemeindehaus Dorfstr. 5"
    assert reading.notes == (Note(code="contact_removed", record=0, field="location_text"),)


@pytest.mark.parametrize(
    "text",
    [
        "Am 01.02.2027 - 05.02.2027",
        "05.01. / 12.01. / 19.01.2027",
        "Vorlage 0211/2026",
        "Sitzung 5 am 07.01.2027 19.30 Uhr",
        "Gruppe 1 09:00 - 10:30",
        "Dorfstr. 5 23714 Neubach",
        "Lauf 5 10 21 km",
        "Saison 2026 2027",
    ],
)
def test_ordinary_numbers_stay(text: str) -> None:
    assert strip_contacts(text) == (text, False)


def test_paper_number_after_tel_is_a_phone() -> None:
    cleaned, removed = strip_contacts("Kurs Tel. 0211/2026")
    assert (cleaned, removed) == ("Kurs", True)


@pytest.mark.parametrize("unit", ["1./", "0", "0 ", "030 ", "+4", "(0", "0-", "1 030 23125123 "])
def test_contact_lookup_is_fast_on_the_longest_text(unit: str) -> None:
    text = (unit * 2000)[:2000]
    begin = time.process_time()
    strip_contacts(text)
    assert time.process_time() - begin < 2


def test_overlong_link_is_dropped_without_a_search() -> None:
    begin = time.process_time()
    reading = _rd(_tribe(url="https://neubach.example/?a=" + "1./" * 13_300), "tribe")
    assert time.process_time() - begin < 2
    assert reading.records[0].url is None
    assert reading.notes == (Note(code="invalid_url", record=0, field="url"),)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://wa.me/493023125123", True),
        ("https://www.wa.me/493023125123?text=Hallo", True),
        ("https://wa.me/message/ABC", False),
        ("https://neubach.example/493023125123", False),
    ],
)
def test_chat_link_with_a_number_is_a_contact(url: str, expected: bool) -> None:
    assert url_has_contact(url) is expected


@pytest.mark.parametrize(
    ("start", "header", "rule", "expected"),
    [
        ("DTSTART;TZID=UTC:20270104T233000", "", "FREQ=WEEKLY;BYDAY=MO", "FREQ=WEEKLY;BYDAY=TU"),
        (
            "DTSTART:20270104T233000",
            "X-WR-TIMEZONE:UTC",
            "FREQ=WEEKLY;BYDAY=MO",
            "FREQ=WEEKLY;BYDAY=TU",
        ),
        ("DTSTART:20270103T233000Z", "", "FREQ=WEEKLY;BYDAY=SU", "FREQ=WEEKLY;BYDAY=MO"),
        # The ordinary case: the start changes its hour and keeps its day.
        ("DTSTART:20270104T170000Z", "", "FREQ=WEEKLY;BYDAY=MO", "FREQ=WEEKLY;BYDAY=MO"),
        ("DTSTART:20270104T170000Z", "", "FREQ=MONTHLY;BYDAY=1MO", "FREQ=MONTHLY;BYDAY=1MO"),
        (
            "DTSTART;TZID=Europe/Berlin:20270104T170000",
            "",
            "FREQ=DAILY;BYHOUR=17",
            "FREQ=DAILY;BYHOUR=17",
        ),
        ("DTSTART:20270104T233000Z", "", "FREQ=MONTHLY;BYDAY=MO;BYSETPOS=1", None),
        ("DTSTART:20270131T233000Z", "", "FREQ=YEARLY;BYMONTH=1", None),
        ("DTSTART:20270131T233000Z", "", "FREQ=MONTHLY;BYMONTHDAY=31", None),
        ("DTSTART:20270131T233000Z", "", "FREQ=YEARLY;BYYEARDAY=31", None),
        ("DTSTART:20270104T233000Z", "", "FREQ=YEARLY;BYWEEKNO=1", None),
        ("DTSTART:20270110T170000Z", "", "FREQ=DAILY;BYHOUR=17", None),
    ],
)
def test_rule_beside_a_utc_start(start: str, header: str, rule: str, expected: str | None) -> None:
    reading = _rd(_ics(f"UID:1\nSUMMARY:A\n{start}\nRRULE:{rule}", header), "ical")
    assert reading.records[0].rule == expected
    note = Note(code="unsupported_rule", record=0, field="rule")
    assert reading.notes == (() if expected else (note,))


@pytest.mark.parametrize("prefix", ["", "ENTFÄLLT - "])
def test_cancelled_prefix_is_not_part_of_the_place(prefix: str) -> None:
    reading = _rd(
        _rss(f"{prefix}Neubach am 14.01.2027"),
        "rss",
        rss_title_pattern=r"^(?P<location>.+?)\s+am\s+(?P<date>\d{2}\.\d{2}\.\d{4})$",
        quirks={"cancelled_prefixes": ["ENTFÄLLT - "]},
    )
    record = reading.records[0]
    assert record.location_text == "Neubach"
    assert record.title == "Neubach am 14.01.2027"
    assert record.status == ("cancelled" if prefix else "unstated")
    assert len(reading.notes) == (1 if prefix else 0)


@pytest.mark.parametrize(
    ("raw", "fmt"),
    [
        (
            _ics(
                "UID:1\nSUMMARY:A\nDTSTART;TZID=Europe/Berlin:20270110T190000\n"
                "DTEND;TZID=Europe/Berlin:20270110T000000"
            ),
            "ical",
        ),
        (
            _ics("UID:1\nSUMMARY:A\nDTSTART;VALUE=DATE:20270110\nDTEND;VALUE=DATE:20270108"),
            "ical",
        ),
        (_tribe(end_date="2027-01-10 09:00:00"), "tribe"),
    ],
)
def test_end_before_start_is_dropped_with_a_note(raw: str, fmt: str) -> None:
    reading = _rd(raw, fmt)
    assert reading.records[0].end is None
    assert reading.notes == (Note(code="invalid_end", record=0, field="end"),)


def test_end_equal_to_start_and_whole_day_end_stay() -> None:
    same = _rd(_tribe(end_date="2027-01-10 10:00:00"), "tribe")
    assert same.records[0].end == LocalDateTime(
        at=datetime(2027, 1, 10, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
    )
    whole = _rd(_ics("UID:1\nSUMMARY:A\nDTSTART;VALUE=DATE:20270110"), "ical")
    assert whole.records[0].start == date(2027, 1, 10)
    assert same.notes == whole.notes == ()


def test_negative_duration_is_an_invalid_end() -> None:
    raw = _ics("UID:1\nSUMMARY:A\nDTSTART;TZID=Europe/Berlin:20270110T190000\nDURATION:-PT1H")
    reading = _rd(raw, "ical")
    assert reading.records[0].end is None
    assert reading.notes == (Note(code="invalid_end", record=0, field="end"),)


def test_refusal_and_empty_texts_match_across_line_breaks() -> None:
    page = "<html><body><p>Zugriff\n   verweigert</p></body></html>"
    refused = _rd(page, "jsonld", quirks={"refusal_texts": ["Zugriff verweigert"]})
    assert refused.state == "refused"
    empty = _rd(page, "jsonld", quirks={"empty_page_text": "Zugriff  verweigert"})
    assert empty.state == "empty"


@pytest.mark.parametrize(("rel", "complete"), [("next", False), ("self", True)])
def test_rss_next_page_link_makes_the_answer_incomplete(rel: str, complete: bool) -> None:
    link = f"<atom:link rel='{rel}' href='https://neubach.example/feed?p=2'/>"
    raw = _rss("Fest am 14.01.2027", link)
    reading = _rd(raw, "rss", rss_title_pattern=r"am (?P<date>\d{2}\.\d{2}\.\d{4})$")
    assert reading.state == "ok"
    assert reading.complete is complete


@pytest.mark.parametrize("container", ["mainEntity", "itemListElement", "@graph"])
def test_jsonld_events_inside_containers_are_found(container: str) -> None:
    event = {"@type": "Event", "name": "Fest", "startDate": "2027-01-10"}
    block = json.dumps({"@context": "https://schema.org", "@type": "ItemList", container: [event]})
    page = f"<html><script type='application/ld+json'>{block}</script></html>"
    assert [r.title for r in _rd(page, "jsonld").records] == ["Fest"]
