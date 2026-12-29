"""Unit tests for M2: ceasing to be regular keeps updated_at/LAST-MODIFIED and avoids RSS noise."""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, date, timedelta
from pathlib import Path

import pytest

from termine._release_compute import RawEventRow, compute_published_rows
from termine.ics_verify import parse_with_icalendar
from termine.publish import build_published_files

from .test_regular_events import (
    ARS,
    PORTAL_SITE,
    T0,
    T1,
    _extract_prior,
    _occ,
    _source,
    _to_published,
    _write_feeds,
)

pytestmark = pytest.mark.unit

T_LATER = T0 + timedelta(days=40)


def _rss_item_count(xml_bytes: bytes) -> int:
    root = ET.fromstring(xml_bytes)
    return len(root.findall("./channel/item"))


def _event(pub_id: uuid.UUID) -> RawEventRow:
    return RawEventRow(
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


def test_ceasing_regular_after_leaving_keeps_updated_at_and_avoids_rss_flood(
    tmp_path: Path,
) -> None:
    """M2 (7 -> 8 -> 6): untouched slots keep updated_at/LAST-MODIFIED and stay out of alles.xml."""
    feeds_cat = _write_feeds(tmp_path, with_without_regular=True)
    src = _source("club", "Kulturverein Neubach", "veranstaltungen")
    pub_id = uuid.UUID("55555555-5555-5555-8555-555555555555")
    ev = _event(pub_id)
    base = date(2027, 3, 4)

    # Release 1 (T0): 7 weekly dates -> not regular, in ohne-regelmaessiges.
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

    # Release 2 (T1): 8th weekly date arrives -> becomes regular, leaves ohne-regelmaessiges.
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
    b2_later = build_published_files(pub2, dtstamp=T_LATER, as_of=T_LATER)
    assert _rss_item_count(b2_later.files["abo/alles.xml"]) == 0

    # Release 3 (T_LATER, 40 days later): 2 tail dates cancelled -> 6 active -> stops being regular.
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
        as_of=T_LATER,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: occs_r3},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": T_LATER},
        prior_dates=p_dates,
        prior_tombstones={},
        prior_max_sequence=max_seq,
        prior_feeds_history=f_hist,
        prior_release_feeds=p_rel_feeds,
        prior_all_feeds=p_all_feeds,
    )
    pub3 = _to_published(comp3, released_at=T_LATER, release_id=3)
    b3 = build_published_files(pub3, dtstamp=T_LATER, as_of=T_LATER)

    untouched = [d for d in pub3.dates if d.status == "confirmed"]
    assert len(untouched) == 6
    assert all(d.updated_at == T0 for d in untouched)
    assert all(d.sequence == 1 for d in untouched)

    # Only the 2 cancelled dates are recent news in alles.xml; the 6 untouched dates are not!
    assert _rss_item_count(b3.files["abo/alles.xml"]) == 2
    alles_ics = parse_with_icalendar(b3.files["abo/alles.ics"])
    confirmed_ics = [item for item in alles_ics if item.status == "CONFIRMED"]
    assert len(confirmed_ics) == 6
    assert all(item.last_modified == T0.astimezone(UTC) for item in confirmed_ics)


def test_ceasing_regular_first_entry_keeps_sequence_and_updated_at(tmp_path: Path) -> None:
    """M2 (8 -> 6, never in ohne-regelmaessiges before): untouched slots keep SEQUENCE 0 and updated_at."""
    feeds_cat = _write_feeds(tmp_path, with_without_regular=True)
    src = _source("club", "Kulturverein Neubach", "veranstaltungen")
    pub_id = uuid.UUID("66666666-6666-5666-8666-666666666666")
    ev = _event(pub_id)
    base = date(2027, 3, 4)

    # Release 1 (T0): 8 weekly dates -> regular from the start, never in ohne-regelmaessiges.
    occs_r1 = [_occ(10 + i, 1, base + timedelta(days=7 * i), 17, 0) for i in range(8)]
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

    # Release 2 (T_LATER): 2 tail dates cancelled -> 6 active -> enters ohne-regelmaessiges for the first time.
    occs_r2 = [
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
    p_dates, max_seq, f_hist, p_rel_feeds, p_all_feeds = _extract_prior([pub1])
    comp2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T_LATER,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: occs_r2},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": T_LATER},
        prior_dates=p_dates,
        prior_tombstones={},
        prior_max_sequence=max_seq,
        prior_feeds_history=f_hist,
        prior_release_feeds=p_rel_feeds,
        prior_all_feeds=p_all_feeds,
    )
    pub2 = _to_published(comp2, released_at=T_LATER, release_id=2)
    b2 = build_published_files(pub2, dtstamp=T_LATER, as_of=T_LATER)

    untouched = [d for d in pub2.dates if d.status == "confirmed"]
    assert len(untouched) == 6
    assert all(d.sequence == 0 for d in untouched)
    assert all(d.updated_at == T0 for d in untouched)
    assert _rss_item_count(b2.files["abo/alles.xml"]) == 2
