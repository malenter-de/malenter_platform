"""Unit tests for all 7 quirks: each tested ON and OFF, plus refusal precedence (Req 8 & 11)."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from event_feeds import FetchMeta, LocalDateTime, Note, Quirks, ReadOptions, read_bytes

FETCHED = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
ADDR = "https://neubach.example/feed"
BERLIN = ZoneInfo("Europe/Berlin")


def _fetch(data: bytes) -> FetchMeta:
    return FetchMeta(fetched_at=FETCHED, address=ADDR, sha256=hashlib.sha256(data).hexdigest())


@pytest.mark.unit
class TestQuirksOnAndOff:
    """Every quirk behaves distinctly when enabled vs disabled."""

    def test_utc_is_local_on_and_off(self) -> None:
        rss = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b"<rss version='2.0'><channel><title>Club</title>"
            b"<item><guid>u-1</guid><title>Film Night</title>"
            b"<pubDate>Mon, 18 Jan 2027 18:00:00 +0000</pubDate></item>"
            b"</channel></rss>"
        )
        off = read_bytes(
            rss,
            fetch=_fetch(rss),
            fmt="rss",
            options=ReadOptions(zone="Europe/Berlin", quirks=Quirks(utc_is_local=False)),
        )
        on = read_bytes(
            rss,
            fetch=_fetch(rss),
            fmt="rss",
            options=ReadOptions(zone="Europe/Berlin", quirks=Quirks(utc_is_local=True)),
        )
        assert off.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 18, 19, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert on.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 18, 18, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )

    def test_midnight_is_untimed_on_and_off(self) -> None:
        def event(uid: str, start: str, extra: str = "") -> str:
            return (
                f"BEGIN:VEVENT\nUID:{uid}\nSUMMARY:Village meeting\n"
                f"DTSTART;TZID=Europe/Berlin:{start}\n{extra}END:VEVENT\n"
            )

        ics = (
            "BEGIN:VCALENDAR\nVERSION:2.0\n"
            + event("mn-1", "20270201T000000", "DTEND;TZID=Europe/Berlin:20270201T040000\n")
            + event("mn-2", "20270202T000100")
            + event("mn-3", "20270203T000000", "RRULE:FREQ=WEEKLY;COUNT=3\n")
            + "END:VCALENDAR\n"
        ).encode()

        def starts(on: bool) -> dict[str, tuple[object, object]]:
            reading = read_bytes(
                ics,
                fetch=_fetch(ics),
                fmt="ical",
                options=ReadOptions(quirks=Quirks(midnight_is_untimed=on)),
            )
            return {rec.key: (rec.start, rec.end) for rec in reading.records}

        def at(*parts: int) -> LocalDateTime:
            return LocalDateTime(at=datetime(*parts, tzinfo=BERLIN), zone="Europe/Berlin")

        off, on = starts(False), starts(True)
        assert off["mn-1"] == (at(2027, 2, 1, 0, 0), at(2027, 2, 1, 4, 0))
        assert on["mn-1"] == (date(2027, 2, 1), None)
        # One minute past midnight is a time, and a series is matched by its times.
        assert on["mn-2"] == off["mn-2"] == (at(2027, 2, 2, 0, 1), None)
        assert on["mn-3"] == off["mn-3"] == (at(2027, 2, 3, 0, 0), None)

    def test_ignore_end_on_and_off(self) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:ie-1\n"
            b"SUMMARY:Council Session\n"
            b"DTSTART;TZID=Europe/Berlin:20270201T180000\n"
            b"DTEND;TZID=Europe/Berlin:20270201T220000\n"
            b"END:VEVENT\nEND:VCALENDAR\n"
        )
        off = read_bytes(
            ics,
            fetch=_fetch(ics),
            fmt="ical",
            options=ReadOptions(quirks=Quirks(ignore_end=False)),
        )
        on = read_bytes(
            ics,
            fetch=_fetch(ics),
            fmt="ical",
            options=ReadOptions(quirks=Quirks(ignore_end=True)),
        )
        assert off.records[0].end == LocalDateTime(
            at=datetime(2027, 2, 1, 22, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert on.records[0].end is None

    def test_empty_page_text_on_and_off(self) -> None:
        html_empty = b"<!DOCTYPE html><html><body>Keine kommenden Veranstaltungen</body></html>"
        for fmt in ("ical", "rss", "tribe", "destination_one", "jsonld"):
            off = read_bytes(
                html_empty,
                fetch=_fetch(html_empty),
                fmt=fmt,
                options=ReadOptions(quirks=Quirks(empty_page_text="")),
            )
            on = read_bytes(
                html_empty,
                fetch=_fetch(html_empty),
                fmt=fmt,
                options=ReadOptions(
                    quirks=Quirks(empty_page_text="Keine kommenden Veranstaltungen")
                ),
            )
            assert off.state == "not_a_calendar"
            assert on.state == "empty"

    def test_refusal_texts_on_and_off_in_every_format_and_wins_over_empty_page_text(self) -> None:
        both_html = (
            b"<!DOCTYPE html><html><body>"
            b"Access Denied by Firewall. Keine kommenden Veranstaltungen."
            b'<script type="application/ld+json">'
            b'{"@type":"Event","name":"Should Not Read","startDate":"2027-01-10"}'
            b"</script></body></html>"
        )
        for fmt in ("ical", "rss", "tribe", "destination_one", "jsonld"):
            off = read_bytes(
                both_html,
                fetch=_fetch(both_html),
                fmt=fmt,
                options=ReadOptions(
                    quirks=Quirks(
                        empty_page_text="Keine kommenden Veranstaltungen",
                        refusal_texts=(),
                    )
                ),
            )
            on = read_bytes(
                both_html,
                fetch=_fetch(both_html),
                fmt=fmt,
                options=ReadOptions(
                    quirks=Quirks(
                        empty_page_text="Keine kommenden Veranstaltungen",
                        refusal_texts=("Access Denied by Firewall",),
                    )
                ),
            )
            expected_off = "ok" if fmt == "jsonld" else "empty"
            assert off.state == expected_off
            assert on.state == "refused"
            assert on.records == ()

    def test_skip_titles_on_and_off(self) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\n"
            b"BEGIN:VEVENT\nUID:s1\nSUMMARY:Bahn gesperrt\nDTSTART;VALUE=DATE:20270301\nEND:VEVENT\n"
            b"BEGIN:VEVENT\nUID:s2\nSUMMARY:Open Race\nDTSTART;VALUE=DATE:20270302\nEND:VEVENT\n"
            b"END:VCALENDAR\n"
        )
        off = read_bytes(
            ics,
            fetch=_fetch(ics),
            fmt="ical",
            options=ReadOptions(quirks=Quirks(skip_titles=())),
        )
        on = read_bytes(
            ics,
            fetch=_fetch(ics),
            fmt="ical",
            options=ReadOptions(quirks=Quirks(skip_titles=("Bahn gesperrt",))),
        )
        assert [r.title for r in off.records] == ["Bahn gesperrt", "Open Race"]
        assert [r.title for r in on.records] == ["Open Race"]

    def test_cancelled_prefixes_on_and_off(self) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\n"
            b"BEGIN:VEVENT\nUID:c1\nSUMMARY:ENTF\xc3\x84LLT - Finance Committee\n"
            b"DTSTART;TZID=Europe/Berlin:20270310T180000\nEND:VEVENT\n"
            b"END:VCALENDAR\n"
        )
        off = read_bytes(
            ics,
            fetch=_fetch(ics),
            fmt="ical",
            options=ReadOptions(quirks=Quirks(cancelled_prefixes=())),
        )
        on = read_bytes(
            ics,
            fetch=_fetch(ics),
            fmt="ical",
            options=ReadOptions(quirks=Quirks(cancelled_prefixes=("ENTFÄLLT - ",))),
        )
        assert off.records[0].title == "ENTFÄLLT - Finance Committee"
        assert off.records[0].status == "unstated"
        assert off.notes == ()

        assert on.records[0].title == "Finance Committee"
        assert on.records[0].status == "cancelled"
        assert Note(code="cancelled_prefix_stripped", record=0, field="title") in on.notes
