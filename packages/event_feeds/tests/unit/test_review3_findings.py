"""Red regression tests for review 3 findings (H1, M1-M4, L1-L8)."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from event_feeds import LocalDateTime, Note, read_bytes, reading_to_json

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


def _ics(*events: str) -> str:
    body = "\n".join(f"BEGIN:VEVENT\n{ev}\nEND:VEVENT" for ev in events)
    return f"BEGIN:VCALENDAR\nVERSION:2.0\n{body}\nEND:VCALENDAR\n"


def _rss(*items: str) -> str:
    body = "".join(f"<item>{item}</item>" for item in items)
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>T</title>{body}</channel></rss>'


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
class TestReview3HighAndMedium:
    """H1 and M1-M4 from review_1.md."""

    @pytest.mark.parametrize(
        "fragment",
        [
            "Haus 030 23125123, Neubach",
            "(030) 23125123, Hof",
            "0171 3920011, Hof",
            "Karten 030 23125123: Abendkasse",
            "Info:030 23125123",
            "030 23 12 51 23",
            "0152 28 81 73 86",
            "info@dörfer.example",
        ],
    )
    def test_h1_contact_leaves_title_with_punctuation_groups_and_umlaut_domain(
        self, fragment: str
    ) -> None:
        r = _rd(_tribe({**GOOD_TRIBE, "title": f"Kurs {fragment}"}), "tribe")
        dumped = reading_to_json(r)
        assert "23125123" not in dumped
        assert "3920011" not in dumped
        assert "51 23" not in dumped
        assert "73 86" not in dumped
        assert "info@" not in dumped
        assert Note(code="contact_removed", record=0, field="title") in r.notes

    def test_h1_phone_in_venue_name_before_comma_removed_in_all_formats(self) -> None:
        r_tribe = _rd(
            _tribe({**GOOD_TRIBE, "venue": {"venue": "Haus 030 23125123", "address": "Weg 1"}}),
            "tribe",
        )
        assert "23125123" not in reading_to_json(r_tribe)
        assert r_tribe.records[0].location_text == "Haus, Weg 1"
        assert Note(code="contact_removed", record=0, field="location_text") in r_tribe.notes

        r_d1 = _rd(
            _d1({**GOOD_D1, "name": "Haus 030 23125123", "street": "Weg 1", "city": "Neubach"}),
            "destination_one",
        )
        assert "23125123" not in reading_to_json(r_d1)
        assert r_d1.records[0].location_text == "Haus, Weg 1, Neubach"
        assert Note(code="contact_removed", record=0, field="location_text") in r_d1.notes

        r_ld = _rd(
            _ld(
                {
                    **GOOD_LD,
                    "location": {"@type": "Place", "name": "Haus 030 23125123", "address": "Weg 1"},
                }
            ),
            "jsonld",
        )
        assert "23125123" not in reading_to_json(r_ld)
        assert r_ld.records[0].location_text == "Haus, Weg 1"
        assert Note(code="contact_removed", record=0, field="location_text") in r_ld.notes

        pat = r"^(?P<location>.+?)\s+am\s+(?P<date>\d{2}\.\d{2}\.\d{4})$"
        r_rss = _rd(
            _rss("<title>Haus 030 23125123 am 14.01.2027</title>"),
            "rss",
            rss_title_pattern=pat,
        )
        assert "23125123" not in reading_to_json(r_rss)
        assert r_rss.records[0].location_text == "Haus"
        assert Note(code="contact_removed", record=0, field="location_text") in r_rss.notes

    @pytest.mark.parametrize(
        "title",
        [
            "Sitzung 03/2027",
            "Ausgabe 02-2027",
            "Drucksache 012/2027",
            "Raum 012-345",
            "Kultur mobil 2027",
            "Bürgerbus Mobil 14.01.2027",
        ],
    )
    def test_m1_dates_years_and_rooms_stay_untouched(self, title: str) -> None:
        r = _rd(_tribe({**GOOD_TRIBE, "title": title}), "tribe")
        assert r.records[0].title == title
        assert r.notes == ()

    @pytest.mark.parametrize(
        "url",
        [
            "https://neubach.example/event/a/2027-01-27/1/",
            "https://neubach.example/2027/05/1234-konzert",
            "https://neubach.example/termine/05/2027/",
            "https://neubach.example/event?id=0012345678",
        ],
    )
    def test_m1_dated_and_numeric_id_links_stay_untouched(self, url: str) -> None:
        r = _rd(_tribe({**GOOD_TRIBE, "url": url}), "tribe")
        assert r.records[0].url == url
        assert r.notes == ()

    def test_m2_truncated_ical_is_not_calendar_never_ok_or_empty(self) -> None:
        two = _ics(GOOD_ICS, GOOD_ICS.replace("UID:g1", "UID:g2").replace("Good", "Second"))
        cut_second = two[: two.index("SUMMARY:Second") + 5]
        r_second = _rd(cut_second, "ical")
        assert r_second.state == "not_a_calendar"
        assert r_second.records == ()

        one = _ics(GOOD_ICS)
        cut_first = one[: one.index("SUMMARY") + 5]
        r_first = _rd(cut_first, "ical")
        assert r_first.state == "not_a_calendar"
        assert r_first.records == ()

    def test_m3_licence_key_and_rule_hold_no_contact(self) -> None:
        r_lic = _rd(
            _d1(
                {
                    **GOOD_D1,
                    "attributes": [
                        {
                            "key": "license",
                            "value": "CC-BY, Foto a.person@x.example +49 555 0192837",
                        }
                    ],
                }
            ),
            "destination_one",
        )
        dumped_lic = reading_to_json(r_lic)
        assert "a.person@" not in dumped_lic
        assert "0192837" not in dumped_lic
        assert Note(code="contact_removed", record=0, field="licence") in r_lic.notes

        r_ld_key = _rd(_ld({**GOOD_LD, "@id": "mailto:a.person@x.example"}), "jsonld")
        assert "a.person@" not in reading_to_json(r_ld_key)
        assert Note(code="contact_removed", record=0, field="key") in r_ld_key.notes

        r_rss_key = _rd(
            _rss(
                "<guid>tel:+495550192837</guid><title>Good</title>"
                "<pubDate>Mon, 18 Jan 2027 18:00:00 +0000</pubDate>"
            ),
            "rss",
        )
        assert "0192837" not in reading_to_json(r_rss_key)
        assert Note(code="contact_removed", record=0, field="key") in r_rss_key.notes

        r_rule = _rd(_ics(GOOD_ICS + "\nRRULE:FREQ=WEEKLY;X-FOO=a.person@x.example"), "ical")
        assert "a.person@" not in reading_to_json(r_rule)
        assert r_rule.records[0].rule == "FREQ=WEEKLY"
        assert Note(code="contact_removed", record=0, field="rule") in r_rule.notes

    def test_m4_per_field_notes_and_missing_mutant_killers(self) -> None:
        # ical: invalid_status, invalid_recurrence_id, whole-day DURATION inclusive, broken VALARM keeps BOTH events
        next_ev = "UID:g2\nSUMMARY:Next\nDTSTART;TZID=Europe/Berlin:20270111T100000"
        r_st = _rd(_ics(GOOD_ICS + "\nSTATUS:BOGUS", next_ev), "ical")
        assert [r.key for r in r_st.records] == ["g1", "g2"]
        assert r_st.notes == (Note(code="invalid_status", record=0, field="status"),)

        r_rid = _rd(_ics(GOOD_ICS + "\nRECURRENCE-ID:bad", next_ev), "ical")
        assert [r.key for r in r_rid.records] == ["g1", "g2"]
        assert r_rid.notes == (Note(code="invalid_recurrence_id", record=0, field="recurrence_id"),)

        r_wdur = _rd(
            _ics("UID:wd\nSUMMARY:Three Days\nDTSTART;VALUE=DATE:20270501\nDURATION:P3D"),
            "ical",
        )
        assert r_wdur.records[0].start == date(2027, 5, 1)
        assert r_wdur.records[0].end == date(2027, 5, 3)

        r_alarm = _rd(_ics(GOOD_ICS + "\nBEGIN:VALARM\nTRIGGER:x\nEND:VALARM", next_ev), "ical")
        assert [r.key for r in r_alarm.records] == ["g1", "g2"]

        # jsonld: invalid_status and invalid_end exact notes
        r_ld_st = _rd(
            _ld([{**GOOD_LD, "eventStatus": "Bogus"}, {**GOOD_LD, "name": "Two"}]), "jsonld"
        )
        assert len(r_ld_st.records) == 2
        assert r_ld_st.notes == (Note(code="invalid_status", record=0, field="status"),)

        r_ld_end = _rd(_ld([{**GOOD_LD, "endDate": "bad"}, {**GOOD_LD, "name": "Two"}]), "jsonld")
        assert len(r_ld_end.records) == 2
        assert r_ld_end.notes == (Note(code="invalid_end", record=0, field="end"),)

        # destination_one: invalid_end and invalid weekdays exact notes
        r_d1_end = _rd(
            _d1(
                {
                    **GOOD_D1,
                    "timeIntervals": [
                        {"start": "2027-01-10T10:00:00+01:00", "end": "bad", "tz": "Europe/Berlin"}
                    ],
                },
                {**GOOD_D1, "id": 2},
            ),
            "destination_one",
        )
        assert len(r_d1_end.records) == 2
        assert r_d1_end.notes == (Note(code="invalid_end", record=0, field="end"),)

        r_d1_wd = _rd(
            _d1(
                {
                    **GOOD_D1,
                    "timeIntervals": [
                        {
                            "start": "2027-01-10T10:00:00+01:00",
                            "tz": "Europe/Berlin",
                            "freq": "Weekly",
                            "weekdays": ["Funday"],
                        }
                    ],
                }
            ),
            "destination_one",
        )
        assert r_d1_wd.records[0].rule is None
        assert r_d1_wd.notes == (Note(code="invalid_rule", record=0, field="rule"),)

        # tribe: non-object event and unexpected per-event exception both emit exact note
        r_tr_skip = _rd(_tribe("not-a-dict", GOOD_TRIBE), "tribe")
        assert len(r_tr_skip.records) == 1
        assert r_tr_skip.notes == (Note(code="event_skipped_invalid", record=0, field="event"),)

    def test_m4_unexpected_per_event_exception_emits_event_skipped_invalid(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from event_feeds import tribe as tribe_mod

        orig = tribe_mod._parse_tribe_event

        def _boom(item: object, **kwargs: object):
            if kwargs.get("idx") == 0:
                raise RuntimeError("SECRET_BOOM_MARKER")
            return orig(item, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(tribe_mod, "_parse_tribe_event", _boom)
        r = _rd(_tribe(GOOD_TRIBE, {**GOOD_TRIBE, "id": 2}), "tribe")
        assert len(r.records) == 1
        assert r.records[0].key == "2"
        assert r.notes == (Note(code="event_skipped_invalid", record=0, field="event"),)
        assert "SECRET_BOOM_MARKER" not in reading_to_json(r)


@pytest.mark.unit
class TestReview3LowFindings:
    """L1 through L8 from review_1.md."""

    def test_l1_repeated_ical_properties_are_not_python_repr(self) -> None:
        r = _rd(
            _ics(GOOD_ICS + "\nSUMMARY:Second\nLOCATION:Hall A\nLOCATION:Hall B\nUID:g2"),
            "ical",
        )
        dumped = reading_to_json(r)
        assert "vText" not in dumped
        assert r.records[0].title == "Good"
        assert r.records[0].location_text == "Hall A"
        assert r.records[0].key == "g1"
        assert Note(code="duplicate_property", record=0, field="title") in r.notes
        assert Note(code="duplicate_property", record=0, field="location_text") in r.notes
        assert Note(code="duplicate_property", record=0, field="key") in r.notes

    def test_l2_duration_across_spring_dst_keeps_event_with_elapsed_time(self) -> None:
        r1 = _rd(
            _ics(
                "UID:d1\nSUMMARY:Night\nDTSTART;TZID=Europe/Berlin:20270328T013000\nDURATION:PT1H"
            ),
            "ical",
        )
        assert len(r1.records) == 1
        assert r1.records[0].end == LocalDateTime(
            at=datetime(2027, 3, 28, 3, 30, tzinfo=BERLIN), zone="Europe/Berlin"
        )

        r2 = _rd(
            _ics(
                "UID:d2\nSUMMARY:Shift\nDTSTART;TZID=Europe/Berlin:20270327T220000\nDURATION:PT8H"
            ),
            "ical",
        )
        assert len(r2.records) == 1
        assert r2.records[0].end == LocalDateTime(
            at=datetime(2027, 3, 28, 7, 0, tzinfo=BERLIN), zone="Europe/Berlin"
        )

    def test_l3_json_with_utf8_bom_is_read(self) -> None:
        assert _rd("\ufeff" + _tribe(GOOD_TRIBE), "tribe").state == "ok"
        assert _rd("\ufeff" + _d1(GOOD_D1), "destination_one").state == "ok"

    def test_l4_non_ascii_digit_count_does_not_crash(self) -> None:
        r = _rd(json.dumps({"events": [GOOD_TRIBE], "total": "\u00b2"}), "tribe")
        assert r.state == "ok"
        assert len(r.records) == 1

    def test_l5_namespaced_media_title_and_atom_link_do_not_shadow_rss_elements(self) -> None:
        raw = _rss(
            '<media:title xmlns:media="http://search.yahoo.com/mrss/">Bild</media:title>'
            '<atom:link xmlns:atom="http://www.w3.org/2005/Atom" href="https://neubach.example/self"/>'
            "<title>Real Event</title>"
            "<link>https://neubach.example/event</link>"
            "<pubDate>Mon, 18 Jan 2027 18:00:00 +0000</pubDate>"
        )
        r = _rd(raw, "rss")
        assert r.records[0].title == "Real Event"
        assert r.records[0].url == "https://neubach.example/event"

    def test_l6_refusal_and_empty_markers_match_html_and_json_escapes(self) -> None:
        html_escaped = "<html><body>Zugriff f&uuml;r Bots verweigert</body></html>"
        assert (
            _rd(
                html_escaped, "jsonld", quirks={"refusal_texts": ["Zugriff für Bots verweigert"]}
            ).state
            == "refused"
        )
        json_escaped = r'{"error": "Zugriff f\u00fcr Bots verweigert"}'
        assert (
            _rd(
                json_escaped, "tribe", quirks={"refusal_texts": ["Zugriff für Bots verweigert"]}
            ).state
            == "refused"
        )

    def test_l7_recurrence_range_and_exrule_emit_notes(self) -> None:
        r = _rd(
            _ics(
                "UID:rx\nSUMMARY:Series\nDTSTART;TZID=Europe/Berlin:20270110T100000\n"
                "RECURRENCE-ID;TZID=Europe/Berlin;RANGE=THISANDFUTURE:20270110T100000\n"
                "EXRULE:FREQ=MONTHLY"
            ),
            "ical",
        )
        assert Note(code="unsupported_recurrence_range", record=0, field="recurrence_id") in r.notes
        assert Note(code="unsupported_exrule", record=0, field="rule") in r.notes

    def test_l8_latin1_ical_emits_encoding_replaced_note(self) -> None:
        raw_latin1 = (
            "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:l1\n"
            "SUMMARY:Bürgerfest\nDTSTART;VALUE=DATE:20270501\nEND:VEVENT\nEND:VCALENDAR\n"
        ).encode("latin-1")
        r = _rd(raw_latin1, "ical")
        assert r.state == "ok"
        assert Note(code="encoding_replaced", record=None, field="file") in r.notes
