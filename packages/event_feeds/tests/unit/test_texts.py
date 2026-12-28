"""Unit tests for event description texts: formats, HTML stripping, contacts and truncation."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import pytest

from event_feeds import (
    FetchMeta,
    Note,
    read_bytes,
    reading_from_dict,
    reading_from_json,
    reading_to_dict,
    reading_to_json,
)
from event_feeds.text_clean import CONTACT_PLACEHOLDER, MAX_EVENT_TEXT_LENGTH, clean_event_text

pytestmark = pytest.mark.unit

FETCHED = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
ADDR = "https://neubach.example/feed"


def _fetch(data: bytes) -> FetchMeta:
    return FetchMeta(fetched_at=FETCHED, address=ADDR, sha256=hashlib.sha256(data).hexdigest())


class TestFormatTextExtraction:
    """Req 1: every format fills records[].text and old readings without text still load."""

    def test_ical_description_extracted_as_plain_text(self) -> None:
        raw = (
            "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:t1\n"
            "SUMMARY:Sommerfest\nDTSTART:20270615T150000Z\n"
            "DESCRIPTION:Musik im Garten.\\n\\n\\nEintritt 5\\,00 €.\n"
            "END:VEVENT\nEND:VCALENDAR\n"
        ).encode()
        reading = read_bytes(raw, fetch=_fetch(raw), fmt="ical")
        assert reading.state == "ok"
        assert reading.records[0].text == "Musik im Garten.\n\nEintritt 5,00 €."

    def test_destination_one_texts_priority_and_html_fallback(self) -> None:
        raw = json.dumps(
            {
                "count": 4,
                "overallcount": 4,
                "items": [
                    {
                        "id": 1,
                        "title": "Details Plain Wins",
                        "texts": [
                            {"rel": "directions", "type": "text/plain", "value": "Anfahrt Nord"},
                            {"rel": "teaser", "type": "text/plain", "value": "Teaser Plain"},
                            {"rel": "details", "type": "text/html", "value": "<p>Details HTML</p>"},
                            {"rel": "details", "type": "text/plain", "value": "Details Plain"},
                        ],
                        "timeIntervals": [{"start": "2027-06-15T15:00:00+02:00"}],
                    },
                    {
                        "id": 2,
                        "title": "Teaser Plain Over Details HTML",
                        "texts": [
                            {"rel": "details", "type": "text/html", "value": "<p>Details HTML</p>"},
                            {"rel": "teaser", "type": "text/plain", "value": "Teaser Plain"},
                        ],
                        "timeIntervals": [{"start": "2027-06-16T15:00:00+02:00"}],
                    },
                    {
                        "id": 3,
                        "title": "Details HTML When No Plain Exists",
                        "texts": [
                            {"rel": "teaser", "type": "text/html", "value": "<p>Teaser HTML</p>"},
                            {
                                "rel": "details",
                                "type": "text/html",
                                "value": "<p>Absatz eins</p><p>Absatz zwei</p>",
                            },
                        ],
                        "timeIntervals": [{"start": "2027-06-17T15:00:00+02:00"}],
                    },
                    {
                        "id": 4,
                        "title": "Teaser HTML Fallback",
                        "texts": [
                            {"rel": "details", "type": "text/plain", "value": "   "},
                            {"rel": "teaser", "type": "text/html", "value": "<p>Nur Teaser</p>"},
                        ],
                        "timeIntervals": [{"start": "2027-06-18T15:00:00+02:00"}],
                    },
                ],
            }
        ).encode()
        reading = read_bytes(raw, fetch=_fetch(raw), fmt="destination_one")
        assert reading.state == "ok"
        assert [r.text for r in reading.records] == [
            "Details Plain",
            "Teaser Plain",
            "Absatz eins\n\nAbsatz zwei",
            "Nur Teaser",
        ]

    def test_rss_tribe_and_jsonld_extract_description(self) -> None:
        rss_raw = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b"<rss version='2.0'><channel><title>Club</title>"
            b"<item><guid>r1</guid><title>Lesung</title>"
            b"<pubDate>Tue, 15 Jun 2027 18:00:00 +0000</pubDate>"
            b"<description><![CDATA[<p>Erster Absatz</p><p>Zweiter Absatz</p>]]></description>"
            b"</item></channel></rss>"
        )
        tribe_raw = json.dumps(
            {
                "events": [
                    {
                        "id": 10,
                        "title": "Konzert",
                        "start_date": "2027-06-15 19:00:00",
                        "timezone": "Europe/Berlin",
                        "description": "<p>Chorprobe<br>im Saal</p><ul><li>Sopran</li><li>Alt</li></ul>",
                    }
                ]
            }
        ).encode()
        jsonld_raw = (
            "<!doctype html><html><script type='application/ld+json'>"
            + json.dumps(
                {
                    "@context": "https://schema.org",
                    "@type": "Event",
                    "name": "Führung",
                    "startDate": "2027-06-15T14:00:00+02:00",
                    "description": "Treffpunkt am Tor &amp; Rundgang.",
                }
            )
            + "</script></html>"
        ).encode()

        rss_r = read_bytes(rss_raw, fetch=_fetch(rss_raw), fmt="rss")
        tribe_r = read_bytes(tribe_raw, fetch=_fetch(tribe_raw), fmt="tribe")
        jsonld_r = read_bytes(jsonld_raw, fetch=_fetch(jsonld_raw), fmt="jsonld")

        assert rss_r.records[0].text == "Erster Absatz\n\nZweiter Absatz"
        assert tribe_r.records[0].text == "Chorprobe\nim Saal\n\nSopran\nAlt"
        assert jsonld_r.records[0].text == "Treffpunkt am Tor & Rundgang."

    def test_old_reading_without_text_field_loads_as_none_and_roundtrips(self) -> None:
        raw = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:legacy-1\n"
            b"SUMMARY:Markt\nDTSTART;VALUE=DATE:20270615\nEND:VEVENT\nEND:VCALENDAR\n"
        )
        reading = read_bytes(raw, fetch=_fetch(raw), fmt="ical")
        payload = reading_to_dict(reading)
        # Simulate a reading written before records[].text existed.
        del payload["records"][0]["text"]
        decoded = reading_from_dict(payload)
        assert decoded.records[0].text is None

        # Round-tripping with text preserves it losslessly.
        raw_with = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:new-1\n"
            b"SUMMARY:Markt\nDTSTART;VALUE=DATE:20270615\n"
            b"DESCRIPTION:Frisches Obst.\nEND:VEVENT\nEND:VCALENDAR\n"
        )
        reading_with = read_bytes(raw_with, fetch=_fetch(raw_with), fmt="ical")
        reparsed = reading_from_json(reading_to_json(reading_with))
        assert reparsed == reading_with
        assert reparsed.records[0].text == "Frisches Obst."


class TestPlainTextSanitization:
    """Req 2: HTML stripping, single entity decode, line normalization, 5,000-char word cut."""

    def test_strips_script_style_event_handlers_javascript_nested_broken_and_numeric_entities(
        self,
    ) -> None:
        cases = [
            ("<p>Hallo <b>Welt</b></p>", "Hallo Welt"),
            ("<script>alert('xss')</script>Sichtbar<style>.a{display:none}</style>", "Sichtbar"),
            ("Bild <img src=x onerror=alert(1)> Text", "Bild Text"),
            ("Offen <img src=x onerror=alert(1)", "Offen"),
            ('Link <a href="javascript:alert(1)">Klick</a> hier', "Link Klick hier"),
            ("<scr<script>ipt>alert(1)</script>Ende", "ipt>alert(1)Ende"),
            ("<<script>alert(1)</script>script>bad()</script>", None),
            (
                "&#60;script&#62;alert(1)&#60;/script&#62;Umlaut &#228; &#xF6; &#8211;",
                "Umlaut ä ö –",
            ),
            ("&#x3C;img src=x onerror=alert(1)&#x3E;Sicher", "Sicher"),
            ("&amp;lt;b&amp;gt;A &amp; B&amp;lt;/b&amp;gt;", "&lt;b&gt;A & B&lt;/b&gt;"),
            ("<!-- Kommentar -->Hallo", "Hallo"),
            ("2 < 3 und 5 > 4", "2 < 3 und 5 > 4"),
            ("   \n\n  <p>  </p> <script>x</script>  ", None),
        ]
        for raw, expected in cases:
            notes: list[Note] = []
            got = clean_event_text(raw, record_idx=0, notes=notes)
            assert got == expected, f"raw={raw!r} -> got={got!r}, expected={expected!r}"
            if got is not None:
                assert "<script" not in got.lower()
                assert "<style" not in got.lower()
                assert "onerror=" not in got.lower()
                assert "javascript:" not in got.lower()

    def test_paragraphs_br_lists_trim_lines_and_collapse_blank_lines(self) -> None:
        raw = "  <p>  Erster   Absatz  </p>\n\n\n\n<p>Zeile 1<br/>Zeile 2</p><ul><li>Punkt A</li><li>Punkt B</li></ul>  "
        notes: list[Note] = []
        got = clean_event_text(raw, record_idx=0, notes=notes)
        assert got == "Erster Absatz\n\nZeile 1\nZeile 2\n\nPunkt A\nPunkt B"
        assert notes == []

    def test_truncates_at_word_boundary_to_5000_chars_with_ellipsis_and_note(self) -> None:
        # 600 repetitions of "Veranstaltung " = 8,400 characters.
        long_text = " ".join(["Veranstaltung"] * 600)
        notes: list[Note] = []
        got = clean_event_text(long_text, record_idx=2, notes=notes)
        assert got is not None
        assert len(got) <= MAX_EVENT_TEXT_LENGTH
        assert got.endswith("Veranstaltung…")
        assert Note(code="text_truncated", record=2, field="text") in notes

        # Exactly 5,000 characters is NOT truncated.
        exact = "a" * MAX_EVENT_TEXT_LENGTH
        exact_notes: list[Note] = []
        assert clean_event_text(exact, record_idx=0, notes=exact_notes) == exact
        assert exact_notes == []

        # Single continuous word > 5,000 chars still respects the 5,000-char limit.
        unbroken = "x" * 5100
        unbroken_notes: list[Note] = []
        got_unbroken = clean_event_text(unbroken, record_idx=1, notes=unbroken_notes)
        assert got_unbroken is not None
        assert len(got_unbroken) == MAX_EVENT_TEXT_LENGTH
        assert got_unbroken.endswith("…")
        assert Note(code="text_truncated", record=1, field="text") in unbroken_notes


class TestContactReplacementInTexts:
    """Req 3: contacts replaced visibly, neighbouring marks collapsed, dates/times/prices/years kept."""

    def test_replaces_contacts_and_collapses_neighbouring_marks(self) -> None:
        raw = (
            "Anmeldung per E-Mail: verein@neubach.example oder Tel. 04523 123456.\n"
            "Auch per Fax: 04523 654321, info(at)neubach(punkt)example.\n\n"
            "Zweiter Absatz mit eigener Rückfrage: +49 4523 998877."
        )
        notes: list[Note] = []
        got = clean_event_text(raw, record_idx=0, notes=notes)
        assert got is not None
        assert "verein@neubach.example" not in got
        assert "info(at)neubach" not in got
        assert "123456" not in got
        assert "654321" not in got
        assert "998877" not in got
        assert CONTACT_PLACEHOLDER in got
        assert f"{CONTACT_PLACEHOLDER} oder {CONTACT_PLACEHOLDER}" not in got
        assert f"{CONTACT_PLACEHOLDER}, {CONTACT_PLACEHOLDER}" not in got
        assert "Zweiter Absatz mit eigener Rückfrage: [Kontakt: siehe Quelle]." in got
        assert Note(code="contact_removed", record=0, field="text") in notes

    def test_preserves_dates_times_prices_and_years(self) -> None:
        raw = (
            "Am 15.05.2027 und 2027-05-16 von 18:30 bis 21.00 Uhr.\n"
            "Eintritt: 12,50 € (ermäßigt 8,00 EUR, Kinder 0,50 Euro, Kombi 10,00–25,00 €).\n"
            "Seit 1998 im Rahmen der Reihe 2026/2027."
        )
        notes: list[Note] = []
        got = clean_event_text(raw, record_idx=0, notes=notes)
        assert got == raw
        assert notes == []

    def test_truncation_never_splits_contact_placeholder(self) -> None:
        prefix = "Wort " * 997  # ~4985 chars
        raw = f"{prefix}info@neubach.example und noch mehr Text danach"
        notes: list[Note] = []
        got = clean_event_text(raw, record_idx=0, notes=notes)
        assert got is not None
        assert len(got) <= MAX_EVENT_TEXT_LENGTH
        assert "[Kontakt:" not in got or CONTACT_PLACEHOLDER in got
        assert Note(code="contact_removed", record=0, field="text") in notes
        assert Note(code="text_truncated", record=0, field="text") in notes
