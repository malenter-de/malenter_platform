"""Regression tests reproducing findings from review_3.md."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from termine._match_views import JoinedEventRef
from termine._release_compute import RawEventRow, RawOccurrenceRow, compute_published_rows
from termine.ics_verify import parse_with_icalendar
from termine.publish import build_published_files

from .test_publish_joins import (
    ARS,
    BERLIN,
    DOMAIN,
    PORTAL_SITE,
    T0,
    _extract_prior_state,
    computed_to_published,
    make_test_feeds_catalog,
    make_test_source,
)

pytestmark = pytest.mark.unit


def test_joined_event_emits_cancellation_and_redirect_even_if_leader_has_no_window_date(
    tmp_path: Path,
) -> None:
    """L1: if a joined event's leader has no date in the window, keep redirect and CANCELLED tombstone."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    parish = make_test_source(
        "parish", "Kirchengemeinde Neubach", rank=1, default_category="kirche"
    )
    tourism = make_test_source(
        "tourism", "Tourismus Neubach", rank=3, default_category="veranstaltungen"
    )
    released = {"parish": parish, "tourism": tourism}

    pub_parish = uuid.UUID("81000000-0000-5000-8000-000000000001")
    pub_tourism = uuid.UUID("81000000-0000-5000-8000-000000000002")

    # Parish's only date is far outside the 18-month window (2030); Tourism's date is inside window.
    occ_parish_far = RawOccurrenceRow(
        1,
        1,
        date(2030, 5, 1),
        time(10, 0),
        date(2030, 5, 1),
        datetime(2030, 5, 1, 10, 0, tzinfo=BERLIN),
        None,
        None,
        "confirmed",
        None,
        None,
    )
    occ_tourism_in = RawOccurrenceRow(
        2,
        2,
        date(2027, 2, 7),
        time(10, 0),
        date(2027, 2, 7),
        datetime(2027, 2, 7, 10, 0, tzinfo=BERLIN),
        None,
        None,
        "confirmed",
        None,
        None,
    )

    ev_p = RawEventRow(
        1,
        pub_parish,
        "Konzert",
        None,
        "kirche",
        None,
        "feed",
        False,
        None,
        (),
        None,
        T0,
        None,
        "parish",
        "https://parish.neubach.example/1",
    )
    ev_t_unjoined = RawEventRow(
        2,
        pub_tourism,
        "Konzert",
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
        "tourism",
        "https://tourism.neubach.example/2",
    )

    # Release 1: Tourism is unjoined and published in 'veranstaltungen'.
    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources=released,
        feeds_catalog=feeds_cat,
        events=[ev_p, ev_t_unjoined],
        occurrences_by_event={1: [occ_parish_far], 2: [occ_tourism_in]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_parish: (), pub_tourism: ()},
        last_good_by_source={"parish": T0, "tourism": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub1 = computed_to_published(comp1, label="2026-12-26.1", released_at=T0, release_id=1)

    # Release 2: Tourism is joined into Parish (whose date is outside the window).
    ev_t_joined = RawEventRow(
        2,
        pub_tourism,
        "Konzert",
        None,
        "veranstaltungen",
        None,
        "feed",
        False,
        None,
        (),
        None,
        T0 + timedelta(hours=1),
        1,
        "tourism",
        "https://tourism.neubach.example/2",
    )
    p_dates, p_tombs, max_seq, f_hist = _extract_prior_state([pub1])
    comp2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0 + timedelta(hours=1),
        zone="Europe/Berlin",
        released_sources=released,
        feeds_catalog=feeds_cat,
        events=[ev_p, ev_t_joined],
        occurrences_by_event={1: [occ_parish_far], 2: [occ_tourism_in]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={
            pub_parish: (
                JoinedEventRef(2, pub_tourism, "tourism", "https://tourism.neubach.example/2"),
            )
        },
        last_good_by_source={"parish": T0 + timedelta(hours=1), "tourism": T0 + timedelta(hours=1)},
        prior_dates=p_dates,
        prior_tombstones=p_tombs,
        prior_max_sequence=max_seq,
        prior_feeds_history=f_hist,
    )
    pub2 = computed_to_published(
        comp2, label="2026-12-26.2", released_at=T0 + timedelta(hours=1), release_id=2
    )
    bundle2 = build_published_files(
        pub2, dtstamp=T0 + timedelta(hours=1), as_of=T0 + timedelta(hours=1)
    )

    dates2 = json.loads(bundle2.files["api/v1/dates.json"])
    assert dates2.get("redirects") == [{"from": str(pub_tourism), "to": str(pub_parish)}]
    ver_events = parse_with_icalendar(bundle2.files["abo/veranstaltungen.ics"])
    assert len(ver_events) == 1
    assert ver_events[0].uid == f"{pub_tourism}-20270207T100000@{DOMAIN}"
    assert ver_events[0].status == "CANCELLED"
    assert ver_events[0].sequence == 1


def test_rss_includes_newly_released_old_source_and_date_entering_new_feed(tmp_path: Path) -> None:
    """L2: a source loaded 60d ago and released today, or a date entering a new feed, appears in RSS."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    club = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_id = uuid.UUID("82000000-0000-5000-8000-000000000001")
    t_loaded = T0 - timedelta(days=60)

    ev = RawEventRow(
        1,
        pub_id,
        "Vereinsabend",
        None,
        "vereine",
        None,
        "feed",
        False,
        None,
        (),
        None,
        t_loaded,
        None,
        "club",
        "https://club.neubach.example/abend",
    )
    occ = RawOccurrenceRow(
        10,
        1,
        date(2027, 3, 10),
        time(19, 0),
        date(2027, 3, 10),
        datetime(2027, 3, 10, 19, 0, tzinfo=BERLIN),
        None,
        None,
        "confirmed",
        None,
        None,
    )

    # First release today (as_of = T0) of an event loaded 60 days ago -> new to the feed -> in RSS.
    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": club},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: [occ]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": t_loaded},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub1 = computed_to_published(comp1, label="2026-12-26.1", released_at=T0, release_id=1)
    bundle1 = build_published_files(pub1, dtstamp=T0, as_of=T0)
    rss_items = ET.fromstring(bundle1.files["abo/vereine.xml"]).findall("./channel/item")
    assert len(rss_items) == 1
    assert "Vereinsabend" in (rss_items[0].findtext("title") or "")


def test_join_bumps_shown_event_sequence_and_last_modified(tmp_path: Path) -> None:
    """L3: adding a joined source changes DESCRIPTION so shown event bumps SEQUENCE and LAST-MODIFIED."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    parish = make_test_source(
        "parish", "Kirchengemeinde Neubach", rank=1, default_category="kirche"
    )
    tourism = make_test_source(
        "tourism", "Tourismus Neubach", rank=3, default_category="veranstaltungen"
    )
    released = {"parish": parish, "tourism": tourism}

    pub_parish = uuid.UUID("83000000-0000-5000-8000-000000000001")
    pub_tourism = uuid.UUID("83000000-0000-5000-8000-000000000002")
    t_old = T0 - timedelta(days=60)
    start_dt = datetime(2027, 2, 7, 10, 0, tzinfo=BERLIN)

    ev_p = RawEventRow(
        1,
        pub_parish,
        "Orgelmusik",
        None,
        "kirche",
        None,
        "feed",
        False,
        None,
        (),
        None,
        t_old,
        None,
        "parish",
        "https://parish.neubach.example/1",
    )
    ev_t_unjoined = RawEventRow(
        2,
        pub_tourism,
        "Orgelmusik",
        None,
        "veranstaltungen",
        None,
        "feed",
        False,
        None,
        (),
        None,
        t_old,
        None,
        "tourism",
        "https://tourism.neubach.example/2",
    )
    occs = {
        1: [
            RawOccurrenceRow(
                1,
                1,
                date(2027, 2, 7),
                time(10, 0),
                date(2027, 2, 7),
                start_dt,
                None,
                None,
                "confirmed",
                None,
                None,
            )
        ],
        2: [
            RawOccurrenceRow(
                2,
                2,
                date(2027, 2, 7),
                time(10, 0),
                date(2027, 2, 7),
                start_dt,
                None,
                None,
                "confirmed",
                None,
                None,
            )
        ],
    }

    # Release 1 at t_old: unjoined.
    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=t_old,
        zone="Europe/Berlin",
        released_sources=released,
        feeds_catalog=feeds_cat,
        events=[ev_p, ev_t_unjoined],
        occurrences_by_event=occs,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_parish: (), pub_tourism: ()},
        last_good_by_source={"parish": t_old, "tourism": t_old},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub1 = computed_to_published(comp1, label="2026-10-27.1", released_at=t_old, release_id=1)
    p_row1 = next(d for d in pub1.dates if d.event_public_id == str(pub_parish))
    assert p_row1.sequence == 0
    assert p_row1.updated_at == t_old

    # Release 2 at T0: Tourism joins Parish (even if Parish's own updated_at did not move).
    ev_t_joined = RawEventRow(
        2,
        pub_tourism,
        "Orgelmusik",
        None,
        "veranstaltungen",
        None,
        "feed",
        False,
        None,
        (),
        None,
        T0,
        1,
        "tourism",
        "https://tourism.neubach.example/2",
    )
    p_dates, p_tombs, max_seq, f_hist = _extract_prior_state([pub1])
    comp2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources=released,
        feeds_catalog=feeds_cat,
        events=[ev_p, ev_t_joined],
        occurrences_by_event=occs,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={
            pub_parish: (
                JoinedEventRef(2, pub_tourism, "tourism", "https://tourism.neubach.example/2"),
            )
        },
        last_good_by_source={"parish": T0, "tourism": T0},
        prior_dates=p_dates,
        prior_tombstones=p_tombs,
        prior_max_sequence=max_seq,
        prior_feeds_history=f_hist,
    )
    pub2 = computed_to_published(comp2, label="2026-12-26.1", released_at=T0, release_id=2)
    p_row2 = next(d for d in pub2.dates if d.event_public_id == str(pub_parish))
    assert p_row2.sequence == 1
    assert p_row2.updated_at > t_old
