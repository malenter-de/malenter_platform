"""Regression tests for review 2 finding F9 (mutants & per-field notes) and L1-L9."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from event_feeds import (
    LocalDateTime,
    Note,
    ReadingValidationError,
    read_bytes,
    reading_from_json,
    reading_to_json,
)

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


def _ics(*events: str) -> str:
    body = "\n".join(f"BEGIN:VEVENT\n{ev}\nEND:VEVENT" for ev in events)
    return f"BEGIN:VCALENDAR\nVERSION:2.0\n{body}\nEND:VCALENDAR\n"


def _tribe(*events: object, **top: object) -> str:
    return json.dumps({"events": list(events), **top})


def _d1(*items: object, **top: object) -> str:
    return json.dumps({"items": list(items), **top})


GOOD_TRIBE: dict[str, object] = {
    "id": 1,
    "title": "Town Walk",
    "start_date": "2027-01-10 10:00:00",
    "end_date": "2027-01-10 12:00:00",
    "timezone": "Europe/Berlin",
}


@pytest.mark.unit
class TestReview2MutantsAndLowFindings:
    """F9 mutant killers, per-field broken-event isolation, and L1-L9."""

    def test_f9_utc_is_local_in_every_format(self) -> None:
        # ical
        ics_raw = _ics("UID:1\nSUMMARY:A\nDTSTART:20270110T100000Z")
        assert _rd(ics_raw, "ical", quirks={"utc_is_local": False}).records[
            0
        ].start == LocalDateTime(
            at=datetime(2027, 1, 10, 11, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert _rd(ics_raw, "ical", quirks={"utc_is_local": True}).records[
            0
        ].start == LocalDateTime(
            at=datetime(2027, 1, 10, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )

        # tribe
        tr_raw = _tribe({**GOOD_TRIBE, "timezone": "UTC", "start_date": "2027-01-10 10:00:00"})
        assert _rd(tr_raw, "tribe", quirks={"utc_is_local": False}).records[
            0
        ].start == LocalDateTime(
            at=datetime(2027, 1, 10, 11, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert _rd(tr_raw, "tribe", quirks={"utc_is_local": True}).records[
            0
        ].start == LocalDateTime(
            at=datetime(2027, 1, 10, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )

        # destination_one
        d1_raw = _d1(
            {
                "id": 1,
                "title": "A",
                "timeIntervals": [{"start": "2027-01-10T10:00:00Z"}],
            }
        )
        assert _rd(d1_raw, "destination_one", quirks={"utc_is_local": False}).records[
            0
        ].start == LocalDateTime(
            at=datetime(2027, 1, 10, 11, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert _rd(d1_raw, "destination_one", quirks={"utc_is_local": True}).records[
            0
        ].start == LocalDateTime(
            at=datetime(2027, 1, 10, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )

        # jsonld
        ld_raw = (
            '<html><script type="application/ld+json">'
            '{"@type":"Event","name":"A","startDate":"2027-01-10T10:00:00Z"}'
            "</script></html>"
        )
        assert _rd(ld_raw, "jsonld", quirks={"utc_is_local": False}).records[
            0
        ].start == LocalDateTime(
            at=datetime(2027, 1, 10, 11, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert _rd(ld_raw, "jsonld", quirks={"utc_is_local": True}).records[
            0
        ].start == LocalDateTime(
            at=datetime(2027, 1, 10, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )

    def test_f9_ignore_end_in_every_format(self) -> None:
        # tribe
        tr_raw = _tribe(GOOD_TRIBE)
        assert _rd(tr_raw, "tribe", quirks={"ignore_end": False}).records[0].end is not None
        assert _rd(tr_raw, "tribe", quirks={"ignore_end": True}).records[0].end is None

        # destination_one
        d1_raw = _d1(
            {
                "id": 1,
                "title": "A",
                "timeIntervals": [
                    {
                        "start": "2027-01-10T10:00:00+01:00",
                        "end": "2027-01-10T12:00:00+01:00",
                        "tz": "Europe/Berlin",
                    }
                ],
            }
        )
        assert (
            _rd(d1_raw, "destination_one", quirks={"ignore_end": False}).records[0].end is not None
        )
        assert _rd(d1_raw, "destination_one", quirks={"ignore_end": True}).records[0].end is None

        # jsonld
        ld_raw = (
            '<html><script type="application/ld+json">'
            '{"@type":"Event","name":"A","startDate":"2027-01-10T10:00:00+01:00",'
            '"endDate":"2027-01-10T12:00:00+01:00"}'
            "</script></html>"
        )
        assert _rd(ld_raw, "jsonld", quirks={"ignore_end": False}).records[0].end is not None
        assert _rd(ld_raw, "jsonld", quirks={"ignore_end": True}).records[0].end is None

        # rss pattern
        rss_raw = (
            '<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
            "<item><title>14.01.2027 15:00-19:00</title></item></channel></rss>"
        )
        pat = (
            r"^(?P<date>\d{2}\.\d{2}\.\d{4}) (?P<start_time>\d{2}:\d{2})-(?P<end_time>\d{2}:\d{2})$"
        )
        assert (
            _rd(rss_raw, "rss", rss_title_pattern=pat, quirks={"ignore_end": False}).records[0].end
            is not None
        )
        assert (
            _rd(rss_raw, "rss", rss_title_pattern=pat, quirks={"ignore_end": True}).records[0].end
            is None
        )

    def test_f9_pagination_signals_independently_and_repeat_until_end_of_day(self) -> None:
        # tribe: each pagination signal independently sets complete=False
        assert _rd(_tribe(GOOD_TRIBE, total=5), "tribe").complete is False
        assert _rd(_tribe(GOOD_TRIBE, total_pages=2), "tribe").complete is False
        assert (
            _rd(_tribe(GOOD_TRIBE, next_rest_url="https://neubach.example/p2"), "tribe").complete
            is False
        )
        assert _rd(_tribe(GOOD_TRIBE, total=1, total_pages=1), "tribe").complete is True

        # destination_one: overallcount > delivered (without count)
        d1_pag = _d1(
            {
                "id": 1,
                "title": "A",
                "timeIntervals": [{"start": "2027-01-10T10:00:00+01:00", "tz": "Europe/Berlin"}],
            },
            overallcount=5,
        )
        assert _rd(d1_pag, "destination_one").complete is False

        # destination_one: date-only repeatUntil on timed event uses end-of-day (23:59:59 local)
        d1_until = _d1(
            {
                "id": 1,
                "title": "A",
                "timeIntervals": [
                    {
                        "start": "2027-01-10T10:00:00+01:00",
                        "tz": "Europe/Berlin",
                        "freq": "Weekly",
                        "interval": 1,
                        "weekdays": ["Sunday"],
                        "repeatUntil": "2027-01-31",
                    }
                ],
            }
        )
        assert _rd(d1_until, "destination_one").records[0].rule == (
            "FREQ=WEEKLY;INTERVAL=1;BYDAY=SU;UNTIL=20270131T225959Z"
        )

    def test_f9_single_broken_field_per_case_asserts_exact_note_and_keeps_next_event(self) -> None:
        # Bad URL -> invalid_url note, next event still read
        r_url = _rd(
            _tribe({**GOOD_TRIBE, "url": "ftp://neubach.example/x"}, {**GOOD_TRIBE, "id": 2}),
            "tribe",
        )
        assert len(r_url.records) == 2
        assert r_url.notes == (Note(code="invalid_url", record=0, field="url"),)

        # Bad tribe status -> invalid_status note, next event still read
        r_st = _rd(
            _tribe({**GOOD_TRIBE, "event_status": "unknown_st"}, {**GOOD_TRIBE, "id": 2}),
            "tribe",
        )
        assert len(r_st.records) == 2
        assert r_st.notes == (Note(code="invalid_status", record=0, field="status"),)

        # Bad ical DTEND, RDATE, EXDATE, RRULE — each isolated one per case
        good_ev = "UID:ok\nSUMMARY:Next\nDTSTART;TZID=Europe/Berlin:20270111T100000"
        base_ev = "UID:a\nSUMMARY:A\nDTSTART;TZID=Europe/Berlin:20270110T100000"

        r_end = _rd(_ics(base_ev + "\nDTEND:bad", good_ev), "ical")
        assert len(r_end.records) == 2
        assert r_end.notes == (Note(code="invalid_end", record=0, field="end"),)

        r_rdate = _rd(_ics(base_ev + "\nRDATE:bad", good_ev), "ical")
        assert len(r_rdate.records) == 2
        assert r_rdate.notes == (Note(code="invalid_date", record=0, field="dates"),)

        r_exdate = _rd(_ics(base_ev + "\nEXDATE:bad", good_ev), "ical")
        assert len(r_exdate.records) == 2
        assert r_exdate.notes == (Note(code="invalid_exdate", record=0, field="exdates"),)

        r_rule = _rd(_ics(base_ev + "\nRRULE:FREQ=BOGUS", good_ev), "ical")
        assert len(r_rule.records) == 2
        assert r_rule.notes == (Note(code="invalid_rule", record=0, field="rule"),)

    def test_l1_duplicate_note_names_the_source_item(self) -> None:
        r = _rd(_tribe("x", GOOD_TRIBE, GOOD_TRIBE), "tribe")
        assert [n.record for n in r.notes if n.code == "duplicate_key"] == [2]

    def test_l2_spring_gap_moved_with_note_and_mismatched_offset_refused(self) -> None:
        # 2027-03-28 02:30 does not exist in Europe/Berlin (spring DST gap 02:00 -> 03:00)
        r = _rd(_ics("UID:gap\nSUMMARY:Gap\nDTSTART;TZID=Europe/Berlin:20270328T023000"), "ical")
        assert r.state == "ok"
        assert r.records[0].start == LocalDateTime(
            at=datetime(2027, 3, 28, 3, 30, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert any(n.code == "nonexistent_local_time" and n.field == "start" for n in r.notes)
        # Round trip is lossless
        assert reading_from_json(reading_to_json(r)) == r

        # On reading back JSON, an offset that does not match the zone is refused
        bad_payload = json.loads(reading_to_json(r))
        bad_payload["records"][0]["start"] = {
            "at": "2027-01-10T10:00:00+02:00",
            "zone": "Europe/Berlin",
        }
        with pytest.raises(ReadingValidationError):
            reading_from_json(json.dumps(bad_payload))

    def test_l3_extra_rrule_and_unplaced_or_nonlist_exceptions_noted(self) -> None:
        r_rr = _rd(
            _ics(
                "UID:rr2\nSUMMARY:Two Rules\nDTSTART;TZID=Europe/Berlin:20270110T100000\n"
                "RRULE:FREQ=WEEKLY\nRRULE:FREQ=MONTHLY"
            ),
            "ical",
        )
        assert r_rr.records[0].rule == "FREQ=WEEKLY"
        assert any(n.code == "extra_rule_ignored" and n.field == "rule" for n in r_rr.notes)

        r_nonlist = _rd(
            _d1(
                {
                    "id": 1,
                    "title": "A",
                    "timeIntervalExceptions": "2027-01-15",
                    "timeIntervals": [
                        {"start": "2027-01-10T10:00:00+01:00", "tz": "Europe/Berlin"}
                    ],
                }
            ),
            "destination_one",
        )
        assert any(n.code == "invalid_exdate" and n.field == "exdates" for n in r_nonlist.notes)

        r_multi_no_rule = _rd(
            _d1(
                {
                    "id": 2,
                    "title": "B",
                    "timeIntervalExceptions": ["2027-01-15"],
                    "timeIntervals": [
                        {"start": "2027-01-10T10:00:00+01:00", "tz": "Europe/Berlin"},
                        {"start": "2027-01-17T10:00:00+01:00", "tz": "Europe/Berlin"},
                    ],
                }
            ),
            "destination_one",
        )
        assert any(
            n.code == "invalid_exdate" and n.field == "exdates" for n in r_multi_no_rule.notes
        )

    def test_l4_utc_is_local_with_named_zone_and_until(self) -> None:
        r_d1 = _rd(
            _d1(
                {
                    "id": 1,
                    "title": "A",
                    "timeIntervals": [
                        {
                            "start": "2027-01-10T10:00:00Z",
                            "tz": "Europe/Berlin",
                            "freq": "Weekly",
                            "repeatUntil": "2027-02-10T10:00:00Z",
                        }
                    ],
                }
            ),
            "destination_one",
            quirks={"utc_is_local": True},
        )
        assert r_d1.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 10, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert r_d1.records[0].rule == "FREQ=WEEKLY;UNTIL=20270210T090000Z"

        r_ical = _rd(
            _ics(
                "UID:u1\nSUMMARY:A\nDTSTART:20270110T100000Z\n"
                "RRULE:FREQ=WEEKLY;UNTIL=20270210T100000Z"
            ),
            "ical",
            quirks={"utc_is_local": True},
        )
        assert r_ical.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 10, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert r_ical.records[0].rule == "FREQ=WEEKLY;UNTIL=20270210T090000Z"

    def test_l5_broken_jsonld_block_emits_note(self) -> None:
        html_doc = (
            '<html><script type="application/ld+json">{"@type":"Event","name":"broken\nline"}</script>'
            '<script type="application/ld+json">'
            '{"@type":"Event","name":"Good","startDate":"2027-01-10"}'
            "</script></html>"
        )
        r = _rd(html_doc, "jsonld")
        assert r.state == "ok"
        assert len(r.records) == 1
        assert Note(code="invalid_jsonld_block", record=None, field="file") in r.notes

    def test_l6_rss_minus_0000_is_utc(self) -> None:
        rss_raw = (
            '<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
            "<item><guid>m1</guid><title>Event</title>"
            "<pubDate>Mon, 18 Jan 2027 18:00:00 -0000</pubDate></item></channel></rss>"
        )
        r_off = _rd(rss_raw, "rss", quirks={"utc_is_local": False})
        r_on = _rd(rss_raw, "rss", quirks={"utc_is_local": True})
        assert r_off.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 18, 19, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert r_on.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 18, 18, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )

    def test_l7_string_pagination_counts(self) -> None:
        assert _rd(_tribe(GOOD_TRIBE, total="30"), "tribe").complete is False
        assert _rd(_tribe(GOOD_TRIBE, total_pages="3"), "tribe").complete is False
        d1_str = _d1(
            {
                "id": 1,
                "title": "A",
                "timeIntervals": [{"start": "2027-01-10T10:00:00+01:00", "tz": "Europe/Berlin"}],
            },
            overallcount="30",
        )
        assert _rd(d1_str, "destination_one").complete is False

    def test_l9_whole_day_end_is_inclusive_last_day(self) -> None:
        r_one = _rd(
            _ics("UID:d1\nSUMMARY:One Day\nDTSTART;VALUE=DATE:20270501\nDTEND;VALUE=DATE:20270502"),
            "ical",
        )
        assert r_one.records[0].start == date(2027, 5, 1)
        assert r_one.records[0].end == date(2027, 5, 1)

        r_multi = _rd(
            _ics(
                "UID:d2\nSUMMARY:Three Days\nDTSTART;VALUE=DATE:20270501\nDTEND;VALUE=DATE:20270504"
            ),
            "ical",
        )
        assert r_multi.records[0].start == date(2027, 5, 1)
        assert r_multi.records[0].end == date(2027, 5, 3)
