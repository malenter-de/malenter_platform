"""Red regression tests for review findings (H2-H3, M1-M2, L1-L6)."""

from __future__ import annotations

import hashlib
import json
import random
import time
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from event_feeds import (
    HashMismatchError,
    LocalDateTime,
    Note,
    ReadingValidationError,
    read_bytes,
    read_file,
)
from event_feeds.__main__ import main
from event_feeds.contacts import url_has_contact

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


def _d1(*items: object, **top: object) -> str:
    return json.dumps({"items": list(items), **top})


def _ld(obj: object) -> str:
    return f'<html><script type="application/ld+json">{json.dumps(obj)}</script></html>'


def _tribe(*events: object, **top: object) -> str:
    return json.dumps({"events": list(events), **top})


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
class TestReview5ContactsAndParsers:
    """H2, H3, M1, M2, and L1-L6 from review_1.md."""

    @pytest.mark.parametrize(
        ("text", "forbidden"),
        [
            ("Anmeldung bis 10.03.2027 030 23125123", "23125123"),
            ("Kurs 01.02.27 0171 3920011", "3920011"),
            ("Kurs 01.02. 030 23125123", "23125123"),
            ("Kurs 18:00 030 23125123", "23125123"),
            ("Kurs 18.00 0171 3920011", "3920011"),
            ("Haus 12345 030 23125123", "23125123"),
            ("Kurs 2027 030 23125123", "23125123"),
            ("Kurs 2027-02-01 030 23125123", "23125123"),
            ("Seniorenfahrt, Anmeldung bis 10.03.2027\n030 23125123", "23125123"),
        ],
    )
    def test_h2_phone_after_date_time_year_or_postcode_is_removed(
        self, text: str, forbidden: str
    ) -> None:
        r = _rd(
            _tribe({**GOOD_TRIBE, "title": text}),
            "tribe",
        )
        assert forbidden not in r.records[0].title
        assert Note(code="contact_removed", record=0, field="title") in r.notes

    @pytest.mark.parametrize(
        "title",
        [
            "Abfahrt 08.30 - 09.30 Uhr",
            "Markt 08.00-12.00 14.00-18.00",
            "Führung 09.30 / 10.30 / 11.30 Uhr",
            "Gottesdienste 09.30, 10.30 und 11.30 Uhr",
            "Sprechzeiten 08.00-12.00, 14.00-18.00",
            "Jazz am 05. 06. 2027 um 19.30",
            "05. 06. 2027 - 07. 06. 2027",
            "Ferien 05-06-2027",
            "Ferien 05-06-2027 bis 07-06-2027",
            "Ferien 05/06/2027-07/06/2027",
            "Ferien 05.06 - 07.06.2027",
            "Turnier 05./06.06.2027 09.00-17.00",
            "Tage 03./04./05.06.2027",
            "Vorlage 0211/2026",
            "Vorlage 0211-2026",
            "Vorlage 0123/2027/1",
            "Drucksache 0345/2027",
        ],
    )
    def test_h3_times_dates_and_paper_numbers_stay(self, title: str) -> None:
        r = _rd(_ics(f"UID:1\nSUMMARY:{title}\nDTSTART;VALUE=DATE:20270110"), "ical")
        assert len(r.records) == 1
        assert r.records[0].title == title
        assert r.notes == ()

    def test_m1_yearly_by_weekday_emits_unsupported_rule(self) -> None:
        r = _rd(
            _d1(
                {
                    **GOOD_D1,
                    "timeIntervals": [
                        {
                            "start": "2027-03-04T10:00:00+01:00",
                            "tz": "Europe/Berlin",
                            "freq": "Yearly",
                            "weekdays": ["Thursday"],
                        }
                    ],
                }
            ),
            "destination_one",
        )
        assert len(r.records) == 1
        assert r.records[0].rule is None
        assert r.notes == (Note(code="unsupported_rule", record=0, field="rule"),)

    def test_m2_unclosed_alarms_do_not_hang(self) -> None:
        raw = (
            "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:1\r\nSUMMARY:Ok\r\n"
            "DTSTART:20270110T100000Z\r\n"
            + "BEGIN:VALARM\r\n" * 10_000
            + "END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        t0 = time.process_time()
        r = _rd(raw, "ical")
        elapsed = time.process_time() - t0
        assert elapsed < 2.0, f"took {elapsed:.2f}s"
        assert r.state == "ok"
        assert len(r.records) == 1

    def test_l1_uuid_and_hex_ids_in_url_query_stay(self) -> None:
        rng = random.Random(1)
        uuid_hits = [
            u
            for u in (str(uuid.UUID(int=rng.getrandbits(128), version=4)) for _ in range(10_000))
            if url_has_contact("https://neubach.example/e?id=" + u)
        ]
        assert uuid_hits == []
        hex_hits = [
            h
            for h in (f"{rng.getrandbits(128):032x}" for _ in range(10_000))
            if url_has_contact("https://neubach.example/e?id=" + h)
        ]
        assert hex_hits == []

    def test_l2_mutant_killers_for_status_times_urls_rules_reader_and_cli(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # jsonld EventCancelled and EventPostponed
        r_ld = _rd(
            _ld(
                [
                    {**GOOD_LD, "eventStatus": "https://schema.org/EventCancelled"},
                    {
                        **GOOD_LD,
                        "name": "Later",
                        "eventStatus": "https://schema.org/EventPostponed",
                    },
                ]
            ),
            "jsonld",
        )
        assert r_ld.records[0].status == "cancelled"
        assert r_ld.records[1].status == "tentative"

        # tribe postponed -> tentative
        r_tr = _rd(_tribe({**GOOD_TRIBE, "event_status": "postponed"}), "tribe")
        assert r_tr.records[0].status == "tentative"

        # UTC time beside a named zone (utc_is_local=False) converts UTC to the named zone
        r_utc_named = _rd(
            _d1(
                {
                    **GOOD_D1,
                    "timeIntervals": [
                        {"start": "2027-01-10T10:00:00Z", "tz": "Europe/Berlin"},
                    ],
                }
            ),
            "destination_one",
        )
        assert r_utc_named.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 10, 11, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )

        # Percent-encoded mail in URL path, +phone in URL path, mailto: note, and unnamed query phone
        r_urls = _rd(
            _tribe(
                {**GOOD_TRIBE, "url": "https://neubach.example/e/info%40verein.example"},
                {**GOOD_TRIBE, "id": 2, "url": "https://neubach.example/e?note=Ruf+030+23125123"},
                {**GOOD_TRIBE, "id": 3, "url": "https://neubach.example/e/+493023125123"},
                {**GOOD_TRIBE, "id": 4, "url": "mailto:info@verein.example"},
            ),
            "tribe",
        )
        assert all(rec.url is None for rec in r_urls.records)
        assert r_urls.notes == (
            Note(code="contact_removed", record=0, field="url"),
            Note(code="contact_removed", record=1, field="url"),
            Note(code="contact_removed", record=2, field="url"),
            Note(code="contact_removed", record=3, field="url"),
        )

        # Double separator collapsed after contact removal; UNTIL with utc_is_local uses start.zone
        r_sep = _rd(_tribe({**GOOD_TRIBE, "title": "Haus, 030 23125123, Weg 1"}), "tribe")
        assert r_sep.records[0].title == "Haus, Weg 1"

        r_until_tz = _rd(
            _ics(
                "UID:uz1\nSUMMARY:Ok\n"
                "DTSTART;TZID=America/New_York:20270110T100000\n"
                "RRULE:FREQ=WEEKLY;UNTIL=20270201T100000Z"
            ),
            "ical",
            quirks={"utc_is_local": True},
        )
        assert r_until_tz.records[0].rule == "FREQ=WEEKLY;UNTIL=20270201T150000Z"

        # Foreign RRULE part without contact emits invalid_rule
        r_rule = _rd(
            _ics(
                "UID:r1\nSUMMARY:Ok\nDTSTART;TZID=Europe/Berlin:20270110T100000\n"
                "RRULE:FREQ=WEEKLY;X-CUSTOM=foo"
            ),
            "ical",
        )
        assert r_rule.records[0].rule == "FREQ=WEEKLY"
        assert r_rule.notes == (Note(code="invalid_rule", record=0, field="rule"),)

        # Missing sha256 when fetch state is ok raises HashMismatchError
        with pytest.raises(HashMismatchError):
            read_bytes(
                b"BEGIN:VCALENDAR\nEND:VCALENDAR\n",
                fetch={"fetched_at": FETCHED_AT, "address": "a", "sha256": None},
                fmt="ical",
            )

        # read_file validates produced JSON via reading_from_json
        from event_feeds import reader as reader_mod

        ics_path = tmp_path / "ok.ics"
        ics_bytes = _ics("UID:1\nSUMMARY:Ok\nDTSTART;VALUE=DATE:20270110").encode("utf-8")
        ics_path.write_bytes(ics_bytes)
        with monkeypatch.context() as mp:
            mp.setattr(reader_mod, "reading_to_json", lambda _r: "{}")
            with pytest.raises(ReadingValidationError):
                read_file(
                    ics_path,
                    {
                        "fetched_at": FETCHED_AT,
                        "address": "a",
                        "sha256": hashlib.sha256(ics_bytes).hexdigest(),
                    },
                    "ical",
                )

        # CLI OSError and unexpected Exception branches emit fixed messages without leaking path/error
        rc_missing = main(["read", str(tmp_path / "SECRET_MISSING.ics"), "--format", "ical"])
        err_missing = capsys.readouterr().err
        assert rc_missing == 1
        assert err_missing.strip() == "error: could not open input file"
        assert "SECRET_MISSING" not in err_missing

        from event_feeds import __main__ as cli_mod

        with monkeypatch.context() as mp:
            mp.setattr(
                cli_mod,
                "read_file",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("SECRET_CLI_CRASH")),
            )
            rc_boom = main(["read", str(ics_path), "--format", "ical"])
            err_boom = capsys.readouterr().err
        assert rc_boom == 1
        assert err_boom.strip() == "error: unexpected error while reading calendar file"
        assert "SECRET_CLI_CRASH" not in err_boom

        # Latin-1 JSON-LD emits encoding_replaced; non-fallback X-WR-TIMEZONE applies to floating time
        latin_ld = (
            '<html><script type="application/ld+json">'
            '{"@type":"Event","name":"Bürgerfest","startDate":"2027-05-01"}'
            "</script></html>"
        ).encode("latin-1")
        r_lat_ld = _rd(latin_ld, "jsonld")
        assert Note(code="encoding_replaced", record=None, field="file") in r_lat_ld.notes

        r_xwr = _rd(
            _ics(
                "UID:x1\nSUMMARY:Float\nDTSTART:20270110T100000",
                header="X-WR-TIMEZONE:America/New_York",
            ),
            "ical",
        )
        assert isinstance(r_xwr.records[0].start, LocalDateTime)
        assert r_xwr.records[0].start.zone == "America/New_York"

        # destination.one: overall > count marks incomplete; exdates on multi-interval without rule emit invalid_exdate
        r_d1_inc = _rd(_d1(GOOD_D1, count=1, overallcount=5), "destination_one")
        assert r_d1_inc.complete is False

        r_d1_ex = _rd(
            _d1(
                {
                    **GOOD_D1,
                    "timeIntervalExceptions": ["2027-01-12"],
                    "timeIntervals": [
                        {"start": "2027-01-10T10:00:00+01:00", "tz": "Europe/Berlin"},
                        {"start": "2027-01-11T10:00:00+01:00", "tz": "Europe/Berlin"},
                    ],
                }
            ),
            "destination_one",
        )
        assert all(rec.exdates == () for rec in r_d1_ex.records)
        assert Note(code="invalid_exdate", record=0, field="exdates") in r_d1_ex.notes

        # skip_titles matches after contact removal
        r_skip_after = _rd(
            _ics("UID:s1\nSUMMARY:Skip Me Tel. 030 23125123\nDTSTART;VALUE=DATE:20270110"),
            "ical",
            quirks={"skip_titles": ["Skip Me"]},
        )
        assert r_skip_after.state == "empty"

    def test_l3_ical_duration_in_days_counts_calendar_days_across_dst(self) -> None:
        r = _rd(
            _ics(
                "UID:d1\nSUMMARY:Weekend\nDTSTART;TZID=Europe/Berlin:20270327T100000\nDURATION:P1D"
            ),
            "ical",
        )
        assert r.records[0].end == LocalDateTime(
            at=datetime(2027, 3, 28, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )

    def test_l4_ical_utc_start_day_shift_adjusts_byday(self) -> None:
        # 2027-01-04 is Monday 23:30 UTC == Tuesday 2027-01-05 00:30 Europe/Berlin.
        r = _rd(
            _ics(
                "UID:u1\nSUMMARY:Late Night\nDTSTART:20270104T233000Z\nRRULE:FREQ=WEEKLY;BYDAY=MO"
            ),
            "ical",
        )
        assert r.records[0].start == LocalDateTime(
            at=datetime(2027, 1, 5, 0, 30, tzinfo=BERLIN), zone="Europe/Berlin"
        )
        assert r.records[0].rule == "FREQ=WEEKLY;BYDAY=TU"
        assert r.notes == ()

        # Ordinal BYDAY across a UTC day boundary cannot be shifted unambiguously.
        r_ord = _rd(
            _ics(
                "UID:u2\nSUMMARY:Monthly Late\n"
                "DTSTART:20270104T233000Z\n"
                "RRULE:FREQ=MONTHLY;BYDAY=1MO"
            ),
            "ical",
        )
        assert r_ord.records[0].rule is None
        assert Note(code="unsupported_rule", record=0, field="rule") in r_ord.notes

    def test_l5_ical_exdate_with_one_broken_entry_keeps_valid_dates(self) -> None:
        r = _rd(
            _ics(
                "UID:e1\nSUMMARY:Series\n"
                "DTSTART;TZID=Europe/Berlin:20270110T100000\n"
                "RRULE:FREQ=WEEKLY\n"
                "EXDATE;TZID=Europe/Berlin:20270117T100000,not-a-date,20270124T100000"
            ),
            "ical",
        )
        assert r.records[0].exdates == (
            LocalDateTime(at=datetime(2027, 1, 17, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"),
            LocalDateTime(at=datetime(2027, 1, 24, 10, 0, tzinfo=BERLIN), zone="Europe/Berlin"),
        )
        assert r.notes == (Note(code="invalid_exdate", record=0, field="exdates"),)

    @pytest.mark.parametrize(
        ("text", "forbidden"),
        [
            ("Kochkurs Tel 3818 / 3819", "3819"),
            ("Kochkurs Tel. 38 18", "38 18"),
            ("Kochkurs Tel. 2032-0", "2032"),
        ],
    )
    def test_l6_local_tel_grouped_extension_and_pair_removed(
        self, text: str, forbidden: str
    ) -> None:
        r = _rd(_ics(f"UID:1\nSUMMARY:{text}\nDTSTART;VALUE=DATE:20270110"), "ical")
        assert forbidden not in r.records[0].title
        assert Note(code="contact_removed", record=0, field="title") in r.notes
