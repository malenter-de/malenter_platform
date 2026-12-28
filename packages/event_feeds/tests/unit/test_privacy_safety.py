"""Unit tests for privacy (Req 10) and untrusted input safety (Req 12)."""

from __future__ import annotations

import hashlib
import json
import traceback
from datetime import UTC, datetime
from pathlib import Path

import pytest

from event_feeds import (
    EventFeedsError,
    FetchMeta,
    ReadOptions,
    SizeLimitError,
    UnsafeXmlError,
    read_bytes,
    read_file,
    reading_to_json,
)

FETCHED = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
ADDR = "https://neubach.example/feed"


def _fetch(data: bytes) -> FetchMeta:
    return FetchMeta(fetched_at=FETCHED, address=ADDR, sha256=hashlib.sha256(data).hexdigest())


@pytest.mark.unit
class TestPrivacyAndNoQuotedContent:
    """Req 10: no organiser, contact, mail, phone, or quoted file content; text strips contacts."""

    def test_no_organiser_contact_mail_or_phone_reaches_reading(self) -> None:
        desc_tok = "DESC_MARKER_ALPHA"
        org_tok = "ORGANISER_MARKER_BETA"
        contact_tok = "CONTACT_MARKER_GAMMA"
        mail_tok = "secret.person@neubach.example"
        phone_tok = "+49 555 0192837"
        forbidden = (org_tok, contact_tok, mail_tok, phone_tok)

        ical_raw = (
            f"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:p1\n"
            f"SUMMARY:Public Concert\nDTSTART;VALUE=DATE:20270501\n"
            f"DESCRIPTION:{desc_tok} {mail_tok} {phone_tok}\n"
            f"ORGANIZER;CN={org_tok}:mailto:{mail_tok}\n"
            f"ATTENDEE;CN={contact_tok}:mailto:{mail_tok}\n"
            f"CONTACT:{contact_tok}, {phone_tok}\n"
            f"URL:mailto:{mail_tok}\n"
            f"END:VEVENT\nEND:VCALENDAR\n"
        ).encode()

        rss_raw = (
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f"<rss version='2.0'><channel><title>Feed</title>"
            f"<managingEditor>{mail_tok} ({org_tok})</managingEditor>"
            f"<item><guid>p2</guid><title>Public Concert</title>"
            f"<pubDate>Sat, 01 May 2027 18:00:00 +0000</pubDate>"
            f"<description>{desc_tok} {phone_tok} {mail_tok}</description>"
            f"<author>{mail_tok} ({org_tok})</author>"
            f"<link>mailto:{mail_tok}</link>"
            f"</item></channel></rss>"
        ).encode()

        tribe_raw = json.dumps(
            {
                "total": 1,
                "total_pages": 1,
                "events": [
                    {
                        "id": 1,
                        "title": "Public Concert",
                        "description": f"{desc_tok} {mail_tok}",
                        "excerpt": f"{contact_tok} {phone_tok}",
                        "start_date": "2027-05-01 18:00:00",
                        "timezone": "Europe/Berlin",
                        "url": f"tel:{phone_tok}",
                        "venue": {
                            "venue": "Town Hall",
                            "phone": phone_tok,
                            "website": f"mailto:{mail_tok}",
                        },
                        "organizer": [
                            {
                                "organizer": org_tok,
                                "email": mail_tok,
                                "phone": phone_tok,
                            }
                        ],
                    }
                ],
            }
        ).encode()

        d1_raw = json.dumps(
            {
                "count": 1,
                "overallcount": 1,
                "items": [
                    {
                        "id": 1,
                        "title": "Public Concert",
                        "name": "Town Hall",
                        "texts": [
                            {
                                "rel": "details",
                                "type": "text/plain",
                                "value": f"{desc_tok} {phone_tok}",
                            }
                        ],
                        "author": org_tok,
                        "email": mail_tok,
                        "phone": phone_tok,
                        "fax": phone_tok,
                        "web": f"mailto:{mail_tok}",
                        "addresses": [
                            {
                                "rel": "organizer",
                                "name": org_tok,
                                "email": mail_tok,
                                "phone": phone_tok,
                            },
                            {
                                "rel": "contact_person",
                                "name": contact_tok,
                                "email": mail_tok,
                                "phone": phone_tok,
                            },
                        ],
                        "timeIntervals": [
                            {"start": "2027-05-01T18:00:00+02:00", "tz": "Europe/Berlin"}
                        ],
                    }
                ],
            }
        ).encode()

        jsonld_raw = (
            "<!doctype html><html><head><script type='application/ld+json'>"
            + json.dumps(
                {
                    "@context": "https://schema.org",
                    "@type": "Event",
                    "name": "Public Concert",
                    "startDate": "2027-05-01T18:00:00+02:00",
                    "description": f"{desc_tok} {phone_tok}",
                    "organizer": {"@type": "Person", "name": org_tok, "email": mail_tok},
                    "contactPoint": {
                        "telephone": phone_tok,
                        "email": mail_tok,
                        "name": contact_tok,
                    },
                    "email": mail_tok,
                    "telephone": phone_tok,
                    "url": f"mailto:{mail_tok}",
                    "location": {
                        "@type": "Place",
                        "name": "Town Hall",
                        "telephone": phone_tok,
                        "email": mail_tok,
                    },
                }
            )
            + "</script></head></html>"
        ).encode()

        for fmt, raw in (
            ("ical", ical_raw),
            ("rss", rss_raw),
            ("tribe", tribe_raw),
            ("destination_one", d1_raw),
            ("jsonld", jsonld_raw),
        ):
            reading = read_bytes(raw, fetch=_fetch(raw), fmt=fmt)
            assert reading.state == "ok", f"unexpected state for {fmt}"
            assert reading.records[0].text == f"{desc_tok} [Kontakt: siehe Quelle]", fmt
            dumped = reading_to_json(reading)
            for token in forbidden:
                assert token not in dumped, f"leaked {token!r} in {fmt}"

    def test_broken_fields_never_leak_marker_word_in_json_stdout_stderr_or_traceback(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        marker = "UNIQUE_BROKEN_MARKER_9911"

        cases: list[tuple[str, bytes]] = [
            (
                "ical",
                (
                    f"BEGIN:VCALENDAR\nVERSION:2.0\n"
                    f"BEGIN:VEVENT\nUID:b1\nSUMMARY:Event\n"
                    f"DTSTART;TZID=Zone/{marker}:20270110T100000\n"
                    f"END:VEVENT\n"
                    f"BEGIN:VEVENT\nUID:b2\nSUMMARY:Event2\n"
                    f"DTSTART:20270110T100000Z\n"
                    f"DTEND:{marker}\n"
                    f"RRULE:FREQ={marker}\n"
                    f"RDATE:{marker}\n"
                    f"EXDATE:{marker}\n"
                    f"RECURRENCE-ID:{marker}\n"
                    f"STATUS:{marker}\n"
                    f"URL:javascript:{marker}\n"
                    f"END:VEVENT\nEND:VCALENDAR\n"
                ).encode(),
            ),
            (
                "ical",
                f"BROKEN_WHOLE_FILE_{marker}".encode(),
            ),
            (
                "rss",
                (
                    f'<?xml version="1.0"?><rss version="2.0"><channel>'
                    f"<item><title>Event</title><pubDate>{marker}</pubDate>"
                    f"<link>ftp://{marker}</link></item>"
                    f"</channel></rss>"
                ).encode(),
            ),
            (
                "rss",
                f"<rss><broken>{marker}".encode(),
            ),
            (
                "tribe",
                json.dumps(
                    {
                        "events": [
                            {
                                "title": "Event",
                                "start_date": marker,
                                "end_date": marker,
                                "timezone": f"Bad/{marker}",
                                "event_status": marker,
                                "url": f"mailto:{marker}@neubach.example",
                            },
                            {
                                "title": "Event2",
                                "start_date": "2027-01-10 10:00:00",
                                "timezone": f"Bad/{marker}",
                            },
                        ]
                    }
                ).encode(),
            ),
            (
                "destination_one",
                json.dumps(
                    {
                        "items": [
                            {
                                "title": "Event",
                                "web": f"tel:{marker}",
                                "timeIntervalExceptions": [marker],
                                "timeIntervals": [
                                    {
                                        "start": "2027-01-10T10:00:00+01:00",
                                        "end": marker,
                                        "tz": "Europe/Berlin",
                                        "freq": marker,
                                    },
                                    {
                                        "start": "2027-01-11T10:00:00+01:00",
                                        "tz": f"Bad/{marker}",
                                    },
                                ],
                            }
                        ]
                    }
                ).encode(),
            ),
            (
                "jsonld",
                (
                    f'<html><script type="application/ld+json">'
                    f'{{"@type":"Event","name":"Event","startDate":"2027-01-10","endDate":"{marker}",'
                    f'"eventStatus":"{marker}","url":"ftp://{marker}"}}'
                    f"</script></html>"
                ).encode(),
            ),
            (
                "rss",
                f'<?xml version="1.0"?><!DOCTYPE {marker} [<!ENTITY x "{marker}">]><rss/>'.encode(),
            ),
        ]

        for fmt, raw in cases:
            try:
                reading = read_bytes(raw, fetch=_fetch(raw), fmt=fmt)
                dumped = reading_to_json(reading)
                assert marker not in dumped
            except EventFeedsError as exc:
                tb = "".join(traceback.format_exception(exc))
                assert marker not in str(exc)
                assert marker not in tb

        captured = capsys.readouterr()
        assert marker not in captured.out
        assert marker not in captured.err


@pytest.mark.unit
class TestUntrustedInputSafety:
    """Req 12: XML without external entities / entity expansion, and size limits."""

    def test_xml_external_entity_is_refused(self, tmp_path: Path) -> None:
        secret_file = tmp_path / "secret.txt"
        secret_file.write_text("XXE_SECRET_DATA", encoding="utf-8")
        xxe_rss = (
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<!DOCTYPE rss [<!ENTITY xxe SYSTEM "{secret_file.as_uri()}">]>'
            f"<rss version='2.0'><channel><item><title>&xxe;</title>"
            f"<pubDate>Mon, 18 Jan 2027 18:00:00 +0000</pubDate></item></channel></rss>"
        ).encode()

        with pytest.raises(UnsafeXmlError) as exc_info:
            read_bytes(xxe_rss, fetch=_fetch(xxe_rss), fmt="rss")
        assert "XXE_SECRET_DATA" not in str(exc_info.value)

    def test_xml_entity_expansion_billion_laughs_is_refused(self) -> None:
        bomb = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b"<!DOCTYPE lolz ["
            b' <!ENTITY lol "lol">'
            b' <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">'
            b' <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">'
            b' <!ENTITY lol4 "&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;">'
            b"]>"
            b"<rss version='2.0'><channel><item><title>&lol4;</title></item></channel></rss>"
        )
        with pytest.raises(UnsafeXmlError):
            read_bytes(bomb, fetch=_fetch(bomb), fmt="rss")

    def test_size_limit_refuses_before_parsing(self, tmp_path: Path) -> None:
        # Even an XXE payload above max_bytes must fail with SizeLimitError before XML parsing.
        oversized = (
            b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><rss>' + b"x" * 300 + b"</rss>"
        )
        with pytest.raises(SizeLimitError):
            read_bytes(
                oversized,
                fetch=_fetch(oversized),
                fmt="rss",
                options=ReadOptions(max_bytes=100),
            )

        path = tmp_path / "big.rss"
        path.write_bytes(oversized)
        with pytest.raises(SizeLimitError):
            read_file(
                path,
                {
                    "fetched_at": FETCHED.isoformat(),
                    "address": ADDR,
                    "sha256": hashlib.sha256(oversized).hexdigest(),
                    "state": "ok",
                },
                "rss",
                {"max_bytes": 100},
            )
