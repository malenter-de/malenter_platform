"""Unit tests for regular-event classification, feeds.toml regular=false, byte-parity and SEQUENCE."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from malenter.freeze import ReleaseRow
from malenter.instance import InstanceConfigError
from termine._match_views import OccurrencePlace
from termine._release_compute import (
    ComputedReleaseRows,
    PriorDateState,
    RawEventRow,
    RawOccurrenceRow,
    compute_published_rows,
    date_fingerprint,
)
from termine._release_fields import (
    REGULAR_MAX_MEDIAN_GAP_DAYS,
    REGULAR_MIN_DATES,
    OccurrenceDateRow,
    is_regular_event,
)
from termine.answers import (
    PublishedDateRow,
    PublishedFeedRow,
    PublishedRedirectRow,
    PublishedSourceRow,
    PublishedTagRow,
    PublishedTermineRelease,
    PublishedTextRow,
    PublishedTombstoneRow,
)
from termine.feeds import load_feeds_file, match_occurrence_feeds
from termine.ics_verify import parse_with_icalendar, parse_with_wire_parser
from termine.publish import build_published_files
from termine.release import TermineReleaseResult, format_release_summary
from termine.sources import CalendarSource, SourceRelease, SourceTerms

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
ARS = "990550028028"
PORTAL_SITE = "https://kalender.neubach.example"
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
T1 = T0 + timedelta(days=2)
T2 = T1 + timedelta(days=2)


def _source(
    sid: str,
    name: str,
    cat: str,
    *,
    feeds: tuple[str, ...] = ("alles", "ohne-regelmaessiges", "veranstaltungen"),
    rank: int = 1,
) -> CalendarSource:
    return CalendarSource(
        id=sid,
        name=name,
        homepage=f"https://{sid}.neubach.example/",
        format="ical",
        address=f"https://{sid}.neubach.example/cal.ics",
        lane="direct",
        every="6h",
        rank=rank,
        feeds=feeds,
        default_category=cat,
        terms_info=SourceTerms(
            licence="none stated",
            read_on=date(2026, 12, 25),
            note="Test.",
            note_de=f"Öffentlicher Kalender von {name}.",
            note_en=f"Public calendar of {name}.",
        ),
        toml_path=Path(f"/virtual/{sid}.toml"),
        release=SourceRelease(by="Tester", on=date(2026, 12, 25)),
    )


def _occ(
    occ_id: int,
    event_id: int,
    day: date,
    hour: int = 10,
    minute: int = 0,
    *,
    status: str = "confirmed",
) -> RawOccurrenceRow:
    return RawOccurrenceRow(
        id=occ_id,
        event_id=event_id,
        original_starts_on=day,
        original_start_time=time(hour, minute),
        starts_on=day,
        starts_at=datetime(day.year, day.month, day.day, hour, minute, tzinfo=BERLIN),
        ends_at=datetime(day.year, day.month, day.day, hour + 1, minute, tzinfo=BERLIN),
        ends_on=None,
        status=status,
        changed_at=None,
        changed_from=None,
    )


def _to_published(
    computed: ComputedReleaseRows, *, released_at: datetime, release_id: int
) -> PublishedTermineRelease:
    dates = tuple(
        PublishedDateRow(
            ars=r[0],
            event_public_id=r[1],
            slot_key=r[2],
            original_starts_on=r[3],
            original_start_time=time.fromisoformat(r[4]) if r[4] is not None else None,
            title=r[5],
            summary=r[6],
            starts_on=r[7],
            starts_at=r[8],
            ends_at=r[9],
            ends_on=r[10],
            series=r[11],
            status=r[12],
            place_name=r[13],
            place_address=r[14],
            place_village=r[15],
            place_outside=r[16],
            place_lat=r[17],
            place_lon=r[18],
            category=r[19],
            organiser=r[20],
            feeds=tuple(r[21]),
            source_id=r[22],
            source_name=r[23],
            source_url=r[24],
            further_sources=tuple(r[25]),
            change=r[26],
            corrected=tuple(r[27]),
            read_by_model=r[28],
            licence=r[29],
            council_meeting_source=r[30],
            council_meeting_number=r[31],
            sequence=r[32],
            updated_at=r[33],
            text_updated_at=r[34],
            tags=tuple(r[35]),
            regular=r[36],
        )
        for r in computed.dates
    )
    return PublishedTermineRelease(
        release=ReleaseRow(
            release_id=release_id,
            dataset_id="termine",
            label=f"2026-12-26.{release_id}",
            released_at=released_at,
            licence="CC-BY-4.0",
            ars=ARS,
            area_name="Neubach",
        ),
        dates=dates,
        feeds=tuple(PublishedFeedRow(*r) for r in computed.feeds),
        sources=tuple(PublishedSourceRow(*r) for r in computed.sources),
        redirects=tuple(PublishedRedirectRow(*r) for r in computed.redirects),
        tombstones=tuple(
            PublishedTombstoneRow(
                *r[:5],
                time.fromisoformat(r[5]) if r[5] is not None else None,
                *r[6:],
            )
            for r in computed.tombstones
        ),
        texts=tuple(PublishedTextRow(*r) for r in computed.texts),
        tags=tuple(PublishedTagRow(*r) for r in computed.tags),
    )


def _extract_prior(
    history: list[PublishedTermineRelease],
) -> tuple[
    dict[tuple[str, str], PriorDateState],
    dict[tuple[str, str], int],
    dict[tuple[str, str], frozenset[str]],
    frozenset[str],
    dict[tuple[str, str], frozenset[str]],
]:
    latest = history[-1]
    prior_dates: dict[tuple[str, str], PriorDateState] = {}
    for d in latest.dates:
        key = (d.event_public_id, d.slot_key)
        fp = date_fingerprint(
            title=d.title,
            summary=d.summary,
            starts_on=d.starts_on,
            starts_at=d.starts_at,
            ends_at=d.ends_at,
            ends_on=d.ends_on,
            status=d.status,
            place_name=d.place_name,
            place_address=d.place_address,
            place_village=d.place_village,
            place_outside=d.place_outside,
            place_lat=d.place_lat,
            place_lon=d.place_lon,
            category=d.category,
            organiser=d.organiser,
            source_url=d.source_url,
            licence=d.licence,
            further_sources=d.further_sources,
        )
        prior_dates[key] = PriorDateState(
            event_public_id=d.event_public_id,
            slot_key=d.slot_key,
            feeds=d.feeds,
            sequence=d.sequence,
            fingerprint=fp,
            updated_at=d.updated_at,
            text_updated_at=d.text_updated_at,
        )
    max_seq: dict[tuple[str, str], int] = {}
    all_feeds: dict[tuple[str, str], set[str]] = {}
    for rel in history:
        for d in rel.dates:
            key = (d.event_public_id, d.slot_key)
            max_seq[key] = max(max_seq.get(key, -1), d.sequence)
            all_feeds.setdefault(key, set()).update(d.feeds)
    feeds_hist = {k: frozenset(v.feeds) for k, v in prior_dates.items()}
    release_feeds = frozenset(f.slug for f in latest.feeds)
    return (
        prior_dates,
        max_seq,
        feeds_hist,
        release_feeds,
        {k: frozenset(v) for k, v in all_feeds.items()},
    )


def _write_feeds(tmp_path: Path, *, with_without_regular: bool) -> Any:
    extra = (
        """
[[feed]]
slug = "ohne-regelmaessiges"
group = "all"
title = { de = "Alles ohne Regelmäßiges", en = "All but the regular dates" }
description = { de = "Alle Termine ohne wöchentliche Reihen.", en = "All dates excluding weekly series." }
regular = false
"""
        if with_without_regular
        else ""
    )
    p = tmp_path / ("feeds_with.toml" if with_without_regular else "feeds_without.toml")
    p.write_text(
        f"""
[[feed]]
slug = "alles"
group = "all"
title = {{ de = "Alles in Neubach", en = "All in Neubach" }}
description = {{ de = "Alle Termine.", en = "All dates." }}
{extra}
[[feed]]
slug = "veranstaltungen"
group = "topic"
title = {{ de = "Veranstaltungen", en = "Events" }}
description = {{ de = "Veranstaltungen.", en = "Events." }}
categories = ["veranstaltungen"]
""",
        encoding="utf-8",
    )
    return load_feeds_file(p)


class TestRegularEventRule:
    """Requirement 1 & 15: named constants, counting past dates, ignoring cancelled/withdrawn, same-day dedup."""

    def test_named_constants_and_invented_municipality_series(self) -> None:
        assert REGULAR_MIN_DATES == 8
        assert REGULAR_MAX_MEDIAN_GAP_DAYS == 8

        start = date(2027, 1, 7)  # Thursday
        # Weekly market (12 Thursdays) -> regular.
        market = [
            OccurrenceDateRow(1, start + timedelta(days=7 * i), "confirmed") for i in range(12)
        ]
        assert is_regular_event(market) is True

        # Tour on two weekdays (Wed + Sat for 6 weeks = 12 dates) -> regular.
        wed = date(2027, 1, 6)
        tour = []
        for w in range(6):
            tour.append(OccurrenceDateRow(2, wed + timedelta(days=7 * w), "confirmed"))
            tour.append(OccurrenceDateRow(2, wed + timedelta(days=7 * w + 3), "confirmed"))
        assert is_regular_event(tour) is True

        # Fortnightly course (12 dates, 14-day gaps) -> NOT regular.
        fortnightly = [
            OccurrenceDateRow(3, start + timedelta(days=14 * i), "confirmed") for i in range(12)
        ]
        assert is_regular_event(fortnightly) is False

        # Monthly club evening (12 dates ~30 days apart) -> NOT regular.
        monthly = [OccurrenceDateRow(4, date(2027, m, 15), "confirmed") for m in range(1, 13)]
        assert is_regular_event(monthly) is False

        # Single church service (1 date) and short series (7 weekly dates) -> NOT regular.
        assert is_regular_event([OccurrenceDateRow(5, start, "confirmed")]) is False
        assert (
            is_regular_event(
                [OccurrenceDateRow(5, start + timedelta(days=7 * i), "confirmed") for i in range(7)]
            )
            is False
        )

        # Running-out series (6 past dates + 3 future dates = 9 weekly dates) -> regular.
        past_start = date(2026, 11, 12)
        running_out = [
            OccurrenceDateRow(6, past_start + timedelta(days=7 * i), "confirmed") for i in range(9)
        ]
        assert is_regular_event(running_out) is True

    def test_cancelled_withdrawn_same_day_and_median_boundaries(self) -> None:
        base = date(2027, 1, 7)
        # 7 confirmed + 3 cancelled/withdrawn -> only 7 active days -> NOT regular.
        mixed = [
            OccurrenceDateRow(1, base + timedelta(days=7 * i), "confirmed") for i in range(7)
        ] + [
            OccurrenceDateRow(1, base + timedelta(days=7 * 7), "cancelled"),
            OccurrenceDateRow(1, base + timedelta(days=7 * 8), "withdrawn"),
            OccurrenceDateRow(1, base + timedelta(days=7 * 9), "cancelled"),
        ]
        assert is_regular_event(mixed) is False

        # Two dates on one day count as one day: 2 sessions/day on 4 days = 4 days < 8 -> NOT regular.
        double_days = [
            OccurrenceDateRow(2, base + timedelta(days=7 * i), "confirmed")
            for i in range(4)
            for _ in range(2)
        ]
        assert is_regular_event(double_days) is False

        # Two sessions per fortnight must NOT lower median gap below 14 -> NOT regular.
        double_fortnight = [
            OccurrenceDateRow(3, base + timedelta(days=14 * i), "confirmed")
            for i in range(8)
            for _ in range(2)
        ]
        assert is_regular_event(double_fortnight) is False

        # Even gap count median boundary: [7,7,7,7,9,9,9,9] -> median 8.0 -> regular;
        # [7,7,7,7,10,10,10,10] -> median 8.5 -> NOT regular.
        days_ok = [base]
        for g in (7, 7, 7, 7, 9, 9, 9, 9):
            days_ok.append(days_ok[-1] + timedelta(days=g))
        assert is_regular_event([OccurrenceDateRow(4, d, "confirmed") for d in days_ok]) is True

        days_far = [base]
        for g in (7, 7, 7, 7, 10, 10, 10, 10):
            days_far.append(days_far[-1] + timedelta(days=g))
        assert is_regular_event([OccurrenceDateRow(5, d, "confirmed") for d in days_far]) is False


class TestFeedsRegularConfig:
    """Requirement 12: feeds.toml optional regular = false strictly validated."""

    @pytest.mark.parametrize("bad_value", ['"false"', "0", "1", "[]"])
    def test_rejects_non_boolean_regular_key(self, tmp_path: Path, bad_value: str) -> None:
        p = tmp_path / "feeds.toml"
        p.write_text(
            f"""
[[feed]]
slug = "ohne-regelmaessiges"
group = "all"
title = {{ de = "Ohne", en = "Without" }}
description = {{ de = "Ohne.", en = "Without." }}
regular = {bad_value}
""",
            encoding="utf-8",
        )
        with pytest.raises(InstanceConfigError, match="regular"):
            load_feeds_file(p)

    def test_regular_false_excludes_regular_occurrences_only(self, tmp_path: Path) -> None:
        feeds_cat = _write_feeds(tmp_path, with_without_regular=True)
        assert feeds_cat.by_slug()["alles"].regular is True
        assert feeds_cat.by_slug()["ohne-regelmaessiges"].regular is False
        assert match_occurrence_feeds(
            feeds_cat,
            category="veranstaltungen",
            village=None,
            source_id="club",
            source_feeds=("alles", "ohne-regelmaessiges", "veranstaltungen"),
            regular=False,
        ) == ("alles", "ohne-regelmaessiges", "veranstaltungen")
        assert match_occurrence_feeds(
            feeds_cat,
            category="veranstaltungen",
            village=None,
            source_id="club",
            source_feeds=("alles", "ohne-regelmaessiges", "veranstaltungen"),
            regular=True,
        ) == ("alles", "veranstaltungen")


class TestReleasePublishRegular:
    """Requirements 1, 2, 3, 13, 14, 15: byte-identical other feeds, leave without CANCELLED, return with higher SEQUENCE."""

    def test_other_feeds_stay_byte_identical_and_release_report_has_counts_no_titles(
        self, tmp_path: Path
    ) -> None:
        feeds_before = _write_feeds(tmp_path, with_without_regular=False)
        feeds_after = _write_feeds(tmp_path, with_without_regular=True)
        src_before = _source(
            "club",
            "Kulturverein Neubach",
            "veranstaltungen",
            feeds=("alles", "veranstaltungen"),
        )
        src_after = _source(
            "club",
            "Kulturverein Neubach",
            "veranstaltungen",
            feeds=("alles", "ohne-regelmaessiges", "veranstaltungen"),
        )
        pub_market = uuid.UUID("11111111-1111-5111-8111-111111111111")
        pub_course = uuid.UUID("22222222-2222-5222-8222-222222222222")
        pub_running_out = uuid.UUID("33333333-3333-5333-8333-333333333333")
        ev_market = RawEventRow(
            1,
            pub_market,
            "Wochenmarkt Neubach",
            None,
            "veranstaltungen",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            None,
            "club",
            "https://club.neubach.example/markt",
        )
        ev_course = RawEventRow(
            2,
            pub_course,
            "Töpferkurs vierzehntägig",
            None,
            "veranstaltungen",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            None,
            "club",
            "https://club.neubach.example/kurs",
        )
        ev_runout = RawEventRow(
            3,
            pub_running_out,
            "Winterführung am See",
            None,
            "veranstaltungen",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            None,
            "club",
            "https://club.neubach.example/winter",
        )
        # Market: 10 future Thursdays (1 cancelled, 9 confirmed -> regular; cancelled row also regular=True).
        market_occs = [
            _occ(
                100 + i,
                1,
                date(2027, 1, 7) + timedelta(days=7 * i),
                8,
                0,
                status="cancelled" if i == 1 else "confirmed",
            )
            for i in range(10)
        ]
        # Fortnightly course: 10 dates -> NOT regular.
        course_occs = [
            _occ(200 + i, 2, date(2027, 1, 8) + timedelta(days=14 * i), 18, 0) for i in range(10)
        ]
        # Running-out series: 7 past dates (before lookback) + 2 future dates -> 9 active -> regular!
        runout_occs = [
            _occ(300 + i, 3, date(2026, 11, 5) + timedelta(days=7 * i), 14, 30) for i in range(9)
        ]
        events = [ev_market, ev_course, ev_runout]
        occs_by_event = {1: market_occs, 2: course_occs, 3: runout_occs}
        occ_places = {
            o.id: OccurrencePlace(o.id, o.event_id, None, "Marktplatz", True)
            for occs in occs_by_event.values()
            for o in occs
        }

        comp1 = compute_published_rows(
            ars=ARS,
            portal_site=PORTAL_SITE,
            as_of=T0,
            zone="Europe/Berlin",
            released_sources={"club": src_before},
            feeds_catalog=feeds_before,
            events=events,
            occurrences_by_event=occs_by_event,
            places_by_id={},
            occurrence_places=occ_places,
            joined_by_leader_pub={pub_market: (), pub_course: (), pub_running_out: ()},
            last_good_by_source={"club": T0},
            prior_dates={},
            prior_tombstones={},
            prior_max_sequence={},
            prior_feeds_history={},
        )
        pub1 = _to_published(comp1, released_at=T0, release_id=1)
        bundle1 = build_published_files(pub1, dtstamp=T0, as_of=T0)

        # Release 2 adds ohne-regelmaessiges feed: alles and veranstaltungen stay byte-identical!
        p_dates, max_seq, f_hist, p_rel_feeds, p_all_feeds = _extract_prior([pub1])
        comp2 = compute_published_rows(
            ars=ARS,
            portal_site=PORTAL_SITE,
            as_of=T1,
            zone="Europe/Berlin",
            released_sources={"club": src_after},
            feeds_catalog=feeds_after,
            events=events,
            occurrences_by_event=occs_by_event,
            places_by_id={},
            occurrence_places=occ_places,
            joined_by_leader_pub={pub_market: (), pub_course: (), pub_running_out: ()},
            last_good_by_source={"club": T1},
            prior_dates=p_dates,
            prior_tombstones={},
            prior_max_sequence=max_seq,
            prior_feeds_history=f_hist,
            prior_release_feeds=p_rel_feeds,
            prior_all_feeds=p_all_feeds,
        )
        pub2 = _to_published(comp2, released_at=T1, release_id=2)
        bundle2 = build_published_files(pub2, dtstamp=T0, as_of=T0)

        for unchanged_path in (
            "abo/alles.ics",
            "abo/alles.xml",
            "abo/veranstaltungen.ics",
            "abo/veranstaltungen.xml",
            f"termin/{pub_market}.ics",
            f"termin/{pub_course}.ics",
            f"termin/{pub_running_out}.ics",
        ):
            assert bundle2.files[unchanged_path] == bundle1.files[unchanged_path], unchanged_path

        # ohne-regelmaessiges holds ONLY the non-regular fortnightly course!
        ohne_evs = parse_with_icalendar(bundle2.files["abo/ohne-regelmaessiges.ics"])
        assert len(ohne_evs) == 10
        assert all(ev.uid.startswith(f"{pub_course}-") for ev in ohne_evs)

        # dates.json carries regular=True on all market (incl. cancelled) & running-out dates, False on course.
        dates_doc = json.loads(bundle2.files["api/v1/dates.json"])
        by_ev: dict[str, set[bool]] = {}
        for item in dates_doc["dates"]:
            by_ev.setdefault(item["event"], set()).add(item["regular"])
        assert by_ev[str(pub_market)] == {True}
        assert by_ev[str(pub_running_out)] == {True}
        assert by_ev[str(pub_course)] == {False}

        # Release summary counts regular events and their published dates, never titles.
        assert comp2.regular_events == 2
        assert comp2.regular_dates == 10 + 9
        summary = format_release_summary(
            TermineReleaseResult(
                release_id=2,
                label="2026-12-26.2",
                released_at=T1,
                released_by="Tester",
                licence="CC-BY-4.0",
                ars=ARS,
                area_name="Neubach",
                dates=len(comp2.dates),
                feeds=len(comp2.feeds),
                sources=len(comp2.sources),
                redirects=0,
                tombstones=0,
                note=None,
                out_dir=None,
                regular_events=comp2.regular_events,
                regular_dates=comp2.regular_dates,
            )
        )
        assert "2 regular event(s), 19 regular date(s)" in summary
        for title in ("Wochenmarkt Neubach", "Töpferkurs", "Winterführung"):
            assert title not in summary

    def test_becoming_regular_leaves_feed_without_cancelled_and_returning_bumps_sequence(
        self, tmp_path: Path
    ) -> None:
        """Requirement 14 & 2: leave without STATUS:CANCELLED; keep SEQUENCE/LAST-MODIFIED on alles; return with higher SEQUENCE."""
        feeds_cat = _write_feeds(tmp_path, with_without_regular=True)
        src = _source("club", "Kulturverein Neubach", "veranstaltungen")
        pub_id = uuid.UUID("44444444-4444-5444-8444-444444444444")
        ev = RawEventRow(
            1,
            pub_id,
            "Abendspaziergang am See",
            None,
            "veranstaltungen",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            None,
            "club",
            "https://club.neubach.example/spaziergang",
        )
        base = date(2027, 2, 4)

        # Release 1: 7 weekly dates -> NOT regular -> in ohne-regelmaessiges with SEQUENCE:0.
        occs_r1 = [_occ(10 + i, 1, base + timedelta(days=7 * i), 17, 0) for i in range(7)]
        comp1 = compute_published_rows(
            ars=ARS,
            portal_site=PORTAL_SITE,
            as_of=T0,
            zone="Europe/Berlin",
            released_sources={"club": src},
            feeds_catalog=feeds_cat,
            events=[ev],
            occurrences_by_event={1: occs_r1},
            places_by_id={},
            occurrence_places={},
            joined_by_leader_pub={pub_id: ()},
            last_good_by_source={"club": T0},
            prior_dates={},
            prior_tombstones={},
            prior_max_sequence={},
            prior_feeds_history={},
        )
        pub1 = _to_published(comp1, released_at=T0, release_id=1)
        b1 = build_published_files(pub1, dtstamp=T0, as_of=T0)
        ohne1 = parse_with_icalendar(b1.files["abo/ohne-regelmaessiges.ics"])
        assert len(ohne1) == 7
        assert all(item.sequence == 0 and item.status == "CONFIRMED" for item in ohne1)

        # Release 2: 8th date added -> BECOMES regular -> leaves ohne-regelmaessiges WITHOUT STATUS:CANCELLED!
        # Existing 7 dates in alles keep SEQUENCE:0 and original updated_at.
        occs_r2 = [_occ(10 + i, 1, base + timedelta(days=7 * i), 17, 0) for i in range(8)]
        p_dates, max_seq, f_hist, p_rel_feeds, p_all_feeds = _extract_prior([pub1])
        comp2 = compute_published_rows(
            ars=ARS,
            portal_site=PORTAL_SITE,
            as_of=T1,
            zone="Europe/Berlin",
            released_sources={"club": src},
            feeds_catalog=feeds_cat,
            events=[ev],
            occurrences_by_event={1: occs_r2},
            places_by_id={},
            occurrence_places={},
            joined_by_leader_pub={pub_id: ()},
            last_good_by_source={"club": T1},
            prior_dates=p_dates,
            prior_tombstones={},
            prior_max_sequence=max_seq,
            prior_feeds_history=f_hist,
            prior_release_feeds=p_rel_feeds,
            prior_all_feeds=p_all_feeds,
        )
        pub2 = _to_published(comp2, released_at=T1, release_id=2)
        b2 = build_published_files(pub2, dtstamp=T1, as_of=T1)
        assert parse_with_icalendar(b2.files["abo/ohne-regelmaessiges.ics"]) == []
        assert parse_with_wire_parser(b2.files["abo/ohne-regelmaessiges.ics"]) == []
        assert b"STATUS:CANCELLED" not in b2.files["abo/ohne-regelmaessiges.ics"]
        assert pub2.tombstones == ()

        r1_updated = {d.slot_key: d.updated_at for d in pub1.dates}
        for d in pub2.dates:
            assert d.regular is True
            if d.slot_key in r1_updated:
                assert d.sequence == 0
                assert d.updated_at == r1_updated[d.slot_key]

        # Release 3: 2 later dates cancelled -> only 6 active dates left -> STOPS being regular ->
        # slots 0..5 return to ohne-regelmaessiges with a HIGHER SEQUENCE (1 > 0)!
        occs_r3 = [
            _occ(
                10 + i,
                1,
                base + timedelta(days=7 * i),
                17,
                0,
                status="cancelled" if i >= 6 else "confirmed",
            )
            for i in range(8)
        ]
        p_dates, max_seq, f_hist, p_rel_feeds, p_all_feeds = _extract_prior([pub1, pub2])
        comp3 = compute_published_rows(
            ars=ARS,
            portal_site=PORTAL_SITE,
            as_of=T2,
            zone="Europe/Berlin",
            released_sources={"club": src},
            feeds_catalog=feeds_cat,
            events=[ev],
            occurrences_by_event={1: occs_r3},
            places_by_id={},
            occurrence_places={},
            joined_by_leader_pub={pub_id: ()},
            last_good_by_source={"club": T2},
            prior_dates=p_dates,
            prior_tombstones={},
            prior_max_sequence=max_seq,
            prior_feeds_history=f_hist,
            prior_release_feeds=p_rel_feeds,
            prior_all_feeds=p_all_feeds,
        )
        pub3 = _to_published(comp3, released_at=T2, release_id=3)
        b3 = build_published_files(pub3, dtstamp=T2, as_of=T2)
        ohne3 = parse_with_icalendar(b3.files["abo/ohne-regelmaessiges.ics"])
        assert len(ohne3) == 8
        confirmed_back = [item for item in ohne3 if item.status == "CONFIRMED"]
        assert len(confirmed_back) == 6
        assert all(item.sequence == 1 for item in confirmed_back)
        assert all(d.regular is False for d in pub3.dates)
