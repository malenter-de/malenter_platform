"""Unit tests for releasing, freezing, serving and feeding event description texts."""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from malenter.freeze import load_contract_validator
from termine._match_views import JoinedEventRef
from termine._release_compute import (
    PriorDateState,
    PriorTextState,
    RawEventRow,
    RawOccurrenceRow,
    compute_published_rows,
    date_fingerprint,
)
from termine.answers import list_dates
from termine.freeze import freeze_release
from termine.ics_verify import parse_with_icalendar, verify_ics_against_published_rows
from termine.publish import build_published_files

from .test_publish_joins import (
    ARS,
    BERLIN,
    DOMAIN,
    PORTAL_SITE,
    T0,
    computed_to_published,
    make_test_feeds_catalog,
    make_test_source,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = REPO_ROOT / "spec" / "api" / "termine.openapi.yaml"


def _dt(y: int, m: int, d: int, h: int) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=BERLIN)


def test_joined_event_uses_leader_text_or_falls_back_to_first_further_source(
    tmp_path: Path,
) -> None:
    """Requirements 6, 7 & 8: leading text wins; else first further source with its licence."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src_leader = replace(
        make_test_source("a_verein", "Verein Neubach", default_category="vereine"),
        texts=True,
    )
    src_b = replace(
        make_test_source("b_kirche", "Kirche Neubach", default_category="kirche"),
        texts=False,
    )
    src_c = replace(
        make_test_source(
            "c_tour",
            "Tourismus Neubach",
            default_category="veranstaltungen",
            licence="CC-BY-SA-4.0",
        ),
        texts=True,
    )
    released = {"a_verein": src_leader, "b_kirche": src_b, "c_tour": src_c}

    pub_lead_with = uuid.UUID("11111111-1111-5000-8000-000000000001")
    pub_lead_none = uuid.UUID("22222222-2222-5000-8000-000000000002")
    pub_child_b = uuid.UUID("33333333-3333-5000-8000-000000000003")
    pub_child_c = uuid.UUID("44444444-4444-5000-8000-000000000004")

    events = [
        RawEventRow(
            1,
            pub_lead_with,
            "Frühlingskonzert",
            None,
            "vereine",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            None,
            "a_verein",
            "https://a_verein.neubach.example/1",
            "Text vom Verein selbst.",
        ),
        RawEventRow(
            2,
            pub_lead_none,
            "Hafenfest Neubach",
            None,
            "vereine",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            None,
            "a_verein",
            "https://a_verein.neubach.example/2",
            None,
        ),
        RawEventRow(
            3,
            pub_child_b,
            "Hafenfest (Kirche)",
            None,
            "kirche",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            2,
            "b_kirche",
            "https://b_kirche.neubach.example/2",
            "Text von deaktivierter Quelle.",
        ),
        RawEventRow(
            4,
            pub_child_c,
            "Hafenfest (Tourismus)",
            None,
            "veranstaltungen",
            None,
            "feed",
            False,
            None,
            (),
            "CC-BY-SA-4.0",
            T0,
            2,
            "c_tour",
            "https://c_tour.neubach.example/2",
            "Buntes Programm am Hafen.\n\nEintritt frei.",
        ),
    ]
    occs = {
        1: [
            RawOccurrenceRow(
                11,
                1,
                date(2027, 2, 10),
                time(18, 0),
                date(2027, 2, 10),
                _dt(2027, 2, 10, 18),
                _dt(2027, 2, 10, 20),
                None,
                "confirmed",
                None,
                None,
            )
        ],
        2: [
            RawOccurrenceRow(
                21,
                2,
                date(2027, 2, 15),
                time(14, 0),
                date(2027, 2, 15),
                _dt(2027, 2, 15, 14),
                _dt(2027, 2, 15, 19),
                None,
                "confirmed",
                None,
                None,
            )
        ],
        3: [],
        4: [],
    }
    computed = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources=released,
        feeds_catalog=feeds_cat,
        events=events,
        occurrences_by_event=occs,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={
            pub_lead_with: (),
            pub_lead_none: (
                JoinedEventRef(3, pub_child_b, "b_kirche", "https://b_kirche.neubach.example/2"),
                JoinedEventRef(4, pub_child_c, "c_tour", "https://c_tour.neubach.example/2"),
            ),
        },
        last_good_by_source={"a_verein": T0, "b_kirche": T0, "c_tour": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(computed, label="2026-12-26.1", released_at=T0)
    dates_doc = list_dates(pub)
    assert "texts" in dates_doc
    by_event = {t["event"]: t for t in dates_doc["texts"]}
    assert by_event[str(pub_lead_with)] == {
        "event": str(pub_lead_with),
        "text": "Text vom Verein selbst.",
        "source": {
            "id": "a_verein",
            "name": "Verein Neubach",
            "url": "https://a_verein.neubach.example/1",
        },
        "licence": None,
        "may_excerpt": True,
    }
    assert by_event[str(pub_lead_none)] == {
        "event": str(pub_lead_none),
        "text": "Buntes Programm am Hafen.\n\nEintritt frei.",
        "source": {
            "id": "c_tour",
            "name": "Tourismus Neubach",
            "url": "https://c_tour.neubach.example/2",
        },
        "licence": "CC-BY-SA-4.0",
        "may_excerpt": True,
    }

    # Frozen JSON validates against OpenAPI; old answer without "texts" also validates!
    freeze_dir = tmp_path / "frozen"
    freeze_release(pub, out_dir=freeze_dir, spec_path=OPENAPI_PATH)
    without_texts = dict(dates_doc)
    without_texts.pop("texts")
    load_contract_validator(OPENAPI_PATH).validate("listDates", "/v1/dates.json", without_texts)

    # Feeds (.ics and RSS) place the description text BEFORE our own lines and pass 2nd parser.
    bundle = build_published_files(
        pub,
        dtstamp=T0,
        as_of=T0,
        zone="Europe/Berlin",
        spec_path=OPENAPI_PATH,
    )
    ics_bytes = bundle.files["abo/alles.ics"]
    verify_ics_against_published_rows(
        ics_bytes,
        date_rows=pub.dates,
        tombstone_rows=pub.tombstones,
        texts_by_event={t.event_public_id: t for t in pub.texts},
        portal_domain=DOMAIN,
    )
    parsed = parse_with_icalendar(ics_bytes)
    by_summary = {ev.summary: ev.description for ev in parsed}
    hafen_desc = by_summary["Hafenfest Neubach"]
    assert hafen_desc.startswith("Buntes Programm am Hafen.\n\nEintritt frei.\n\n")
    assert hafen_desc.index("Buntes Programm am Hafen.") < hafen_desc.index("Quelle / Source:")
    assert "Text: Tourismus Neubach" in hafen_desc
    assert "CC-BY-SA-4.0" in hafen_desc

    rss_root = ET.fromstring(bundle.files["abo/alles.xml"])
    rss_by_title = {
        (item.findtext("title") or ""): (item.findtext("description") or "")
        for item in rss_root.findall("./channel/item")
    }
    rss_hafen = next(v for k, v in rss_by_title.items() if "Hafenfest Neubach" in k)
    assert "Buntes Programm am Hafen.\n\nEintritt frei." in rss_hafen
    assert rss_hafen.index("Buntes Programm am Hafen.") < rss_hafen.index("Quelle / Source:")
    assert "Text: Tourismus Neubach" in rss_hafen
    assert "CC-BY-SA-4.0" in rss_hafen


def test_text_change_updates_last_modified_without_bumping_sequence_or_marking_changed(
    tmp_path: Path,
) -> None:
    """Requirement 6: changed text advances updated_at/LAST-MODIFIED, never SEQUENCE or change."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = replace(make_test_source("club", "Kulturverein", default_category="vereine"), texts=True)
    pub_id = uuid.UUID("55555555-5555-5000-8000-000000000005")
    t1 = T0 + timedelta(hours=1)
    t2 = T0 + timedelta(hours=3)

    occ = RawOccurrenceRow(
        51,
        1,
        date(2027, 3, 1),
        time(19, 0),
        date(2027, 3, 1),
        _dt(2027, 3, 1, 19),
        None,
        None,
        "confirmed",
        None,
        None,
    )
    ev1 = RawEventRow(
        1,
        pub_id,
        "Lesung",
        None,
        "vereine",
        None,
        "feed",
        False,
        None,
        (),
        None,
        T0,
        None,
        "club",
        "https://club.neubach.example/5",
        None,
    )
    c0 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev1],
        occurrences_by_event={1: [occ]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    p0 = computed_to_published(c0, label="2026-12-26.1", released_at=T0)
    assert "texts" not in list_dates(p0)
    d0 = p0.dates[0]
    assert d0.sequence == 0

    fp0 = date_fingerprint(
        title=d0.title,
        summary=d0.summary,
        starts_on=d0.starts_on,
        starts_at=d0.starts_at,
        ends_at=d0.ends_at,
        ends_on=d0.ends_on,
        status=d0.status,
        place_name=d0.place_name,
        place_address=d0.place_address,
        place_village=d0.place_village,
        place_outside=d0.place_outside,
        place_lat=d0.place_lat,
        place_lon=d0.place_lon,
        category=d0.category,
        organiser=d0.organiser,
        source_url=d0.source_url,
        licence=d0.licence,
        further_sources=d0.further_sources,
    )
    prior_dates = {
        (d0.event_public_id, d0.slot_key): PriorDateState(
            event_public_id=d0.event_public_id,
            slot_key=d0.slot_key,
            feeds=d0.feeds,
            sequence=d0.sequence,
            fingerprint=fp0,
            updated_at=d0.updated_at,
        )
    }

    # First release adding text: text_updated_at advances (LAST-MODIFIED), updated_at & RSS stay fixed.
    ev2 = replace(ev1, text="Erste Beschreibung.", text_updated_at=t1)
    c1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=t1,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev2],
        occurrences_by_event={1: [occ]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": t1},
        prior_dates=prior_dates,
        prior_tombstones={},
        prior_max_sequence={(d0.event_public_id, d0.slot_key): 0},
        prior_feeds_history={(d0.event_public_id, d0.slot_key): frozenset(d0.feeds)},
        prior_texts={},
    )
    p1 = computed_to_published(c1, label="2026-12-26.2", released_at=t1)
    d1 = p1.dates[0]
    assert d1.sequence == 0
    assert d1.change is None
    assert d1.updated_at == d0.updated_at
    assert d1.text_updated_at == t1

    # RSS feed must NOT gain the date or change its pubDate when only text changes (L2).
    b0 = build_published_files(
        p0, dtstamp=T0, as_of=T0, zone="Europe/Berlin", spec_path=OPENAPI_PATH
    )
    b1 = build_published_files(
        p1, dtstamp=t1, as_of=t1, zone="Europe/Berlin", spec_path=OPENAPI_PATH
    )
    rss0 = ET.fromstring(b0.files["abo/alles.xml"])
    rss1 = ET.fromstring(b1.files["abo/alles.xml"])
    assert [i.findtext("pubDate") for i in rss1.findall("./channel/item")] == [
        i.findtext("pubDate") for i in rss0.findall("./channel/item")
    ]
    # Meanwhile .ics LAST-MODIFIED advances to t1 while SEQUENCE remains 0.
    ics1 = parse_with_icalendar(b1.files["abo/alles.ics"])
    assert ics1[0].sequence == 0
    assert f"LAST-MODIFIED:{t1.strftime('%Y%m%dT%H%M%SZ')}".encode() in b1.files["abo/alles.ics"]

    # Second release changing text: updated_at advances again, SEQUENCE still 0.
    prior_dates_1 = {
        (d1.event_public_id, d1.slot_key): PriorDateState(
            event_public_id=d1.event_public_id,
            slot_key=d1.slot_key,
            feeds=d1.feeds,
            sequence=d1.sequence,
            fingerprint=fp0,
            updated_at=d1.updated_at,
        )
    }
    prior_texts_1 = {
        str(pub_id): PriorTextState(
            event_public_id=str(pub_id),
            text="Erste Beschreibung.",
            source_id="club",
            source_url="https://club.neubach.example/5",
            licence=None,
        )
    }
    ev3 = replace(ev1, text="Geänderte Beschreibung mit Ümlauten.", text_updated_at=t2)
    c2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=t2,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev3],
        occurrences_by_event={1: [occ]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": t2},
        prior_dates=prior_dates_1,
        prior_tombstones={},
        prior_max_sequence={(d1.event_public_id, d1.slot_key): 0},
        prior_feeds_history={(d1.event_public_id, d1.slot_key): frozenset(d1.feeds)},
        prior_texts=prior_texts_1,
    )
    p2 = computed_to_published(c2, label="2026-12-26.3", released_at=t2)
    d2 = p2.dates[0]
    assert d2.sequence == 0
    assert d2.change is None
    assert d2.updated_at == d0.updated_at
    assert d2.text_updated_at == t2
    b2 = build_published_files(
        p2, dtstamp=t2, as_of=t2, zone="Europe/Berlin", spec_path=OPENAPI_PATH
    )
    rss2 = ET.fromstring(b2.files["abo/alles.xml"])
    assert [i.findtext("pubDate") for i in rss2.findall("./channel/item")] == [
        i.findtext("pubDate") for i in rss0.findall("./channel/item")
    ]
    ics2 = parse_with_icalendar(b2.files["abo/alles.ics"])
    assert ics2[0].sequence == 0
    assert f"LAST-MODIFIED:{t2.strftime('%Y%m%dT%H%M%SZ')}".encode() in b2.files["abo/alles.ics"]


def test_long_utf8_text_in_ics_verifies_with_independent_parser(tmp_path: Path) -> None:
    """Requirement 8: 5,000-char UTF-8 text folds cleanly and passes the second iCalendar parser."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = replace(make_test_source("club", "Kulturverein", default_category="vereine"), texts=True)
    pub_id = uuid.UUID("66666666-6666-5000-8000-000000000006")
    long_text = ("Übung am See; Musik, Spaß & Klänge.\n\n" * 130).strip()[:4990]
    ev = RawEventRow(
        1,
        pub_id,
        "Langes Fest",
        None,
        "vereine",
        None,
        "feed",
        False,
        None,
        (),
        None,
        T0,
        None,
        "club",
        "https://club.neubach.example/6",
        long_text,
    )
    occ = RawOccurrenceRow(
        61,
        1,
        date(2027, 3, 5),
        time(17, 0),
        date(2027, 3, 5),
        _dt(2027, 3, 5, 17),
        None,
        None,
        "confirmed",
        None,
        None,
    )
    computed = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: [occ]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(computed, label="2026-12-26.1", released_at=T0)
    bundle = build_published_files(
        pub,
        dtstamp=T0,
        as_of=T0,
        zone="Europe/Berlin",
        spec_path=OPENAPI_PATH,
    )
    ics_bytes = bundle.files["abo/alles.ics"]
    verify_ics_against_published_rows(
        ics_bytes,
        date_rows=pub.dates,
        tombstone_rows=pub.tombstones,
        texts_by_event={t.event_public_id: t for t in pub.texts},
        portal_domain=DOMAIN,
    )
