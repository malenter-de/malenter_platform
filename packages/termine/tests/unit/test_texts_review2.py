"""Unit tests for review_2 findings M3, L2 and L3 in termine publishing."""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from event_feeds.text_clean import clean_event_text
from termine._release_compute import (
    PriorDateState,
    RawEventRow,
    RawOccurrenceRow,
    compute_published_rows,
    date_fingerprint,
)
from termine.answers import PublishedTextRow, list_dates
from termine.ics_verify import parse_with_icalendar
from termine.publish import build_published_files

from .test_publish_joins import (
    ARS,
    BERLIN,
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


def test_m3_may_excerpt_false_for_nd_and_unrecognised_licences_in_dates_json(
    tmp_path: Path,
) -> None:
    """M3: dates.json carries may_excerpt=false for -ND and unrecognised licences, true otherwise."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = replace(
        make_test_source("tour", "Tourismus", default_category="veranstaltungen"), texts=True
    )
    cases = (
        (1, uuid.UUID("11111111-1111-5000-8000-000000000101"), None, True),
        (2, uuid.UUID("11111111-1111-5000-8000-000000000102"), "CC-BY-SA-4.0", True),
        (3, uuid.UUID("11111111-1111-5000-8000-000000000103"), "CC-BY-NC-ND-4.0", False),
        (4, uuid.UUID("11111111-1111-5000-8000-000000000104"), "CC BY-ND 3.0 DE", False),
        (5, uuid.UUID("11111111-1111-5000-8000-000000000105"), "Eigene Lizenz 1.0", False),
    )
    events = [
        RawEventRow(
            eid,
            pid,
            f"Termin {eid}",
            None,
            "veranstaltungen",
            None,
            "feed",
            False,
            None,
            (),
            lic,
            T0,
            None,
            "tour",
            f"https://tour.neubach.example/{eid}",
            f"Unveränderter Text {eid}.",
        )
        for eid, pid, lic, _want in cases
    ]
    occs = {
        eid: [
            RawOccurrenceRow(
                100 + eid,
                eid,
                date(2027, 3, eid),
                time(18, 0),
                date(2027, 3, eid),
                _dt(2027, 3, eid, 18),
                None,
                None,
                "confirmed",
                None,
                None,
            )
        ]
        for eid, *_ in cases
    }
    computed = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"tour": src},
        feeds_catalog=feeds_cat,
        events=events,
        occurrences_by_event=occs,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pid: () for _, pid, _, _ in cases},
        last_good_by_source={"tour": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(computed, label="2026-12-26.1", released_at=T0)
    dates_doc = list_dates(pub)
    by_event = {t["event"]: t for t in dates_doc["texts"]}
    for _eid, pid, _lic, want in cases:
        assert by_event[str(pid)]["may_excerpt"] is want

    # Validates against OpenAPI spec cleanly.
    build_published_files(pub, dtstamp=T0, as_of=T0, zone="Europe/Berlin", spec_path=OPENAPI_PATH)


def test_l2_first_load_and_text_change_do_not_pull_old_date_into_rss(tmp_path: Path) -> None:
    """L2: a text-only change on a >30d-old event brings no item into RSS while LAST-MODIFIED moves."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = replace(make_test_source("club", "Kulturverein", default_category="vereine"), texts=True)
    pub_id = uuid.UUID("77777777-7777-5000-8000-000000000007")
    old_ts = T0 - timedelta(days=45)
    t_text = T0 + timedelta(hours=2)

    occ = RawOccurrenceRow(
        71,
        1,
        date(2027, 3, 10),
        time(19, 0),
        date(2027, 3, 10),
        _dt(2027, 3, 10, 19),
        None,
        None,
        "confirmed",
        None,
        None,
    )
    ev_old = RawEventRow(
        1,
        pub_id,
        "Frühlingslesung",
        None,
        "vereine",
        None,
        "feed",
        False,
        None,
        (),
        None,
        old_ts,
        None,
        "club",
        "https://club.neubach.example/7",
        None,
    )
    fp = date_fingerprint(
        title="Frühlingslesung",
        summary=None,
        starts_on=date(2027, 3, 10),
        starts_at=_dt(2027, 3, 10, 19),
        ends_at=None,
        ends_on=None,
        status="confirmed",
        place_name=None,
        place_address=None,
        place_village=None,
        place_outside=None,
        place_lat=None,
        place_lon=None,
        category="vereine",
        organiser=None,
        source_url="https://club.neubach.example/7",
        licence=None,
        further_sources=(),
    )
    slot_key = "2027-03-10T19:00:00"
    prior_dates = {
        (str(pub_id), slot_key): PriorDateState(
            event_public_id=str(pub_id),
            slot_key=slot_key,
            feeds=("alles", "vereine"),
            sequence=0,
            fingerprint=fp,
            updated_at=old_ts,
        )
    }

    # First load with texts: text added at t_text while updated_at stays old_ts (>30d ago).
    ev_with_text = replace(ev_old, text="Erster Beschreibungstext.", text_updated_at=t_text)
    computed = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=t_text,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev_with_text],
        occurrences_by_event={1: [occ]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": t_text},
        prior_dates=prior_dates,
        prior_tombstones={},
        prior_max_sequence={(str(pub_id), slot_key): 0},
        prior_feeds_history={(str(pub_id), slot_key): frozenset({"alles", "vereine"})},
        prior_texts={},
    )
    pub = computed_to_published(computed, label="2026-12-26.2", released_at=t_text)
    bundle = build_published_files(
        pub, dtstamp=t_text, as_of=t_text, zone="Europe/Berlin", spec_path=OPENAPI_PATH
    )
    rss_root = ET.fromstring(bundle.files["abo/alles.xml"])
    assert rss_root.findall("./channel/item") == []

    ics_events = parse_with_icalendar(bundle.files["abo/alles.ics"])
    assert ics_events[0].sequence == 0
    assert (
        f"LAST-MODIFIED:{t_text.strftime('%Y%m%dT%H%M%SZ')}".encode()
        in bundle.files["abo/alles.ics"]
    )


@pytest.mark.parametrize(
    "raw",
    [
        "normal",
        "a\u2028b",
        "a\x85b",
        "a\u2029b",
        "pfad C:\\neu\\;x\\,y \\\\n",
        "a\ufffeb",
        "a\uffffb",
        "a\x9cb",
        "zwj \U0001f468\u200d\U0001f469",
        "BEGIN:VEVENT\nEND:VEVENT",
        "x ]]> y",
        "a\x1cb",
        ' "q"; ^n',
        "tab\tx",
        "nfd u\u0308 x",
        "a\u00adb",
        "END:VCALENDAR",
        "%0A &amp;amp; ;",
    ],
)
def test_l3_odd_characters_publish_valid_ics_and_rss(raw: str, tmp_path: Path) -> None:
    """L3: odd-but-legal and XML-forbidden characters from the reader always publish valid RSS & ICS."""
    text = clean_event_text(raw, record_idx=0, notes=[])
    assert text
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = replace(make_test_source("club", "Kulturverein", default_category="vereine"), texts=True)
    pid = uuid.UUID("66666666-6666-5000-8000-000000000006")
    ev = RawEventRow(
        1,
        pid,
        "Fest",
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
        text,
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
        joined_by_leader_pub={pid: ()},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(computed, label="2026-12-26.1", released_at=T0)
    bundle = build_published_files(
        pub, dtstamp=T0, as_of=T0, zone="Europe/Berlin", spec_path=OPENAPI_PATH
    )
    ET.fromstring(bundle.files["abo/alles.xml"])


def test_l3_build_published_files_refuses_malformed_rss_xml(tmp_path: Path) -> None:
    """L3: build_published_files parses every rendered RSS back as XML and raises on illegal XML chars."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = replace(make_test_source("club", "Kulturverein", default_category="vereine"), texts=True)
    pid = uuid.UUID("66666666-6666-5000-8000-000000000099")
    ev = RawEventRow(
        1,
        pid,
        "Fest",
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
        "https://club.neubach.example/99",
        "Sauber.",
    )
    occ = RawOccurrenceRow(
        91,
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
        joined_by_leader_pub={pid: ()},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(computed, label="2026-12-26.1", released_at=T0)
    # Bypass the reader and inject a forbidden XML 1.0 U+FFFE directly into PublishedTextRow.
    corrupt_pub = replace(
        pub,
        texts=(
            PublishedTextRow(
                ars=ARS,
                event_public_id=str(pid),
                text="Kaputt\ufffeXML",
                source_id="club",
                source_name="Kulturverein",
                source_url="https://club.neubach.example/99",
                licence=None,
            ),
        ),
    )
    with pytest.raises(ValueError):
        build_published_files(
            corrupt_pub, dtstamp=T0, as_of=T0, zone="Europe/Berlin", spec_path=OPENAPI_PATH
        )
