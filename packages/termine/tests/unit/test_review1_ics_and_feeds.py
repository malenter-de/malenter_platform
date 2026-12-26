"""Regression tests for review_1.md findings L3, L4, L5 (and L7 added next)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import pytest

from malenter.instance import AreaConfig, InstanceConfig, InstanceConfigError
from termine._release_compute import RawEventRow, RawOccurrenceRow, compute_published_rows
from termine.feeds import validate_feeds_against_instance
from termine.ics import (
    IcsEventSpec,
    SourceAttribution,
    build_event_description,
    render_ics_calendar,
    render_vtimezone,
)
from termine.ics_verify import parse_with_icalendar, verify_ics_bytes
from termine.rss import RssDateItem, render_feed_rss

from .test_publish_joins import (
    ARS,
    PORTAL_SITE,
    make_test_feeds_catalog,
    make_test_source,
)

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
NEW_YORK = ZoneInfo("America/New_York")
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)


def test_cr_crlf_and_autumn_dst_fold1_pass_independent_verification() -> None:
    """L3: bare CR / CRLF in texts and 02:30 CET (fold=1) on autumn DST fallback verify cleanly."""
    # Case 1: bare CR and CRLF in title, location, and description.
    spec_cr = IcsEventSpec(
        uid="60000000-0000-5000-8000-000000000001@kalender.neubach.example",
        series=False,
        original_starts_on=date(2027, 5, 1),
        original_start_time=time(10, 0),
        starts_on=date(2027, 5, 1),
        starts_at=datetime(2027, 5, 1, 10, 0, tzinfo=BERLIN),
        ends_at=datetime(2027, 5, 1, 12, 0, tzinfo=BERLIN),
        ends_on=None,
        status="CONFIRMED",
        sequence=0,
        last_modified=T0,
        summary="Maifest\rNeubach\r\nTeil 1",
        location="Marktplatz 1\r\nAltbach\rHalle",
        geo=None,
        categories=("veranstaltungen",),
        url="https://kalender.neubach.example/termin/60000000-0000-5000-8000-000000000001/",
        description="Zeile 1\r\nZeile 2\rZeile 3",
    )
    ics_cr = render_ics_calendar(
        cal_name="Alles", domain="kalender.neubach.example", events=[spec_cr], dtstamp=T0
    )
    verify_ics_bytes(ics_cr, [spec_cr], path_label="abo/cr.ics")

    # Case 2: autumn DST fallback on 2027-10-31 in Europe/Berlin:
    # 02:30 CEST (fold=0, +02:00 -> 00:30Z) and 02:30 CET (fold=1, +01:00 -> 01:30Z).
    dst_fold0 = datetime(2027, 10, 31, 2, 30, tzinfo=BERLIN, fold=0)
    dst_fold1 = datetime(2027, 10, 31, 2, 30, tzinfo=BERLIN, fold=1)
    assert dst_fold0.astimezone(UTC).hour == 0
    assert dst_fold1.astimezone(UTC).hour == 1

    spec_dst0 = IcsEventSpec(
        uid="60000000-0000-5000-8000-000000000002@kalender.neubach.example",
        series=False,
        original_starts_on=date(2027, 10, 31),
        original_start_time=time(2, 30),
        starts_on=date(2027, 10, 31),
        starts_at=dst_fold0,
        ends_at=datetime(2027, 10, 31, 3, 30, tzinfo=BERLIN),
        ends_on=None,
        status="CONFIRMED",
        sequence=0,
        last_modified=T0,
        summary="Nachtschicht Sommerzeit",
        location=None,
        geo=None,
        categories=("veranstaltungen",),
        url="https://kalender.neubach.example/termin/60000000-0000-5000-8000-000000000002/",
        description="Erste 02:30 Uhr",
    )
    spec_dst1 = IcsEventSpec(
        uid="60000000-0000-5000-8000-000000000003@kalender.neubach.example",
        series=False,
        original_starts_on=date(2027, 10, 31),
        original_start_time=time(2, 30),
        starts_on=date(2027, 10, 31),
        starts_at=dst_fold1,
        ends_at=datetime(2027, 10, 31, 3, 30, tzinfo=BERLIN),
        ends_on=None,
        status="CONFIRMED",
        sequence=0,
        last_modified=T0,
        summary="Nachtschicht Winterzeit",
        location=None,
        geo=None,
        categories=("veranstaltungen",),
        url="https://kalender.neubach.example/termin/60000000-0000-5000-8000-000000000003/",
        description="Zweite 02:30 Uhr",
    )
    ics_dst = render_ics_calendar(
        cal_name="Alles",
        domain="kalender.neubach.example",
        events=[spec_dst0, spec_dst1],
        dtstamp=T0,
    )
    verify_ics_bytes(ics_dst, [spec_dst0, spec_dst1], path_label="abo/dst.ics")
    parsed = {ev.uid: ev for ev in parse_with_icalendar(ics_dst)}
    assert parsed[spec_dst0.uid].start == ("datetime", "2027-10-31T00:30:00+00:00")
    assert parsed[spec_dst1.uid].start == ("datetime", "2027-10-31T01:30:00+00:00")


def test_ics_and_rss_reader_texts_are_bilingual_de_and_en() -> None:
    """L4: reader-facing labels in .ics DESCRIPTION and RSS items carry German and English."""
    desc = build_event_description(
        summary=None,
        status="confirmed",
        source=SourceAttribution("muni", "Gemeinde Neubach", "https://muni.neubach.example/1"),
        further_sources=(
            SourceAttribution("club", "Kulturverein Neubach", "https://club.neubach.example/1"),
        ),
        licence="CC-BY-SA-4.0",
        change={"starts_on": "2027-04-01", "starts_at": "18:00", "place": "Altes Haus"},
        portal_event_url="https://kalender.neubach.example/termin/1/",
    )
    assert "Quelle / Source:" in desc
    assert "Weitere Quelle / Further source:" in desc
    assert "Geändert:" in desc and "Changed:" in desc
    assert "Lizenz / Licence:" in desc

    cancelled_item = RssDateItem(
        event_public_id="60000000-0000-5000-8000-000000000010",
        slot_key="2027-04-01T18:00:00",
        title="Bürgerversammlung",
        summary=None,
        starts_on=date(2027, 4, 1),
        starts_at=datetime(2027, 4, 1, 18, 0, tzinfo=BERLIN),
        ends_at=None,
        ends_on=None,
        status="cancelled",
        place_name="Rathaus",
        place_address="Marktplatz 1",
        category="rathaus",
        source=SourceAttribution("muni", "Gemeinde Neubach", "https://muni.neubach.example/1"),
        further_sources=(
            SourceAttribution("club", "Kulturverein Neubach", "https://club.neubach.example/1"),
        ),
        licence="CC-BY-SA-4.0",
        sequence=1,
        updated_at=T0 - timedelta(days=1),
    )
    withdrawn_item = RssDateItem(
        event_public_id="60000000-0000-5000-8000-000000000011",
        slot_key="2027-04-02T18:00:00",
        title="Markt",
        summary=None,
        starts_on=date(2027, 4, 2),
        starts_at=datetime(2027, 4, 2, 18, 0, tzinfo=BERLIN),
        ends_at=None,
        ends_on=None,
        status="withdrawn",
        place_name=None,
        place_address=None,
        category="veranstaltungen",
        source=SourceAttribution("muni", "Gemeinde Neubach", "https://muni.neubach.example/2"),
        further_sources=(),
        licence=None,
        sequence=1,
        updated_at=T0 - timedelta(days=2),
    )
    xml_bytes = render_feed_rss(
        slug="alles",
        title="Alles in Neubach",
        description="Alle Termine.",
        portal_site="https://kalender.neubach.example",
        items=[cancelled_item, withdrawn_item],
        as_of=T0,
    )
    root = ET.fromstring(xml_bytes)
    items = root.findall("./channel/item")
    assert len(items) == 2
    t_cancel = items[0].findtext("title") or ""
    d_cancel = items[0].findtext("description") or ""
    assert "Abgesagt" in t_cancel and "Cancelled" in t_cancel
    assert "Termin / Date:" in d_cancel
    assert "Ort / Place:" in d_cancel
    assert "Quelle / Source:" in d_cancel
    assert "Weitere Quelle / Further source:" in d_cancel
    assert "Lizenz / Licence:" in d_cancel
    assert "abgesagt" in d_cancel.lower() and "cancelled" in d_cancel.lower()

    t_withdrawn = items[1].findtext("title") or ""
    d_withdrawn = items[1].findtext("description") or ""
    assert "Nicht mehr in der Quelle" in t_withdrawn and "No longer listed" in t_withdrawn
    assert "Steht nicht mehr in der Quelle" in d_withdrawn
    assert "No longer listed by the source" in d_withdrawn


def test_vtimezone_emits_dst_transitions_for_non_berlin_zones() -> None:
    """L5: render_vtimezone emits real DAYLIGHT/STANDARD transitions for any DST IANA zone."""
    london = "\n".join(render_vtimezone("Europe/London"))
    assert "BEGIN:DAYLIGHT" in london
    assert "TZOFFSETTO:+0100" in london
    assert "BEGIN:STANDARD" in london
    assert "TZOFFSETTO:+0000" in london

    ny = "\n".join(render_vtimezone("America/New_York"))
    assert "BEGIN:DAYLIGHT" in ny
    assert "TZOFFSETTO:-0400" in ny
    assert "BEGIN:STANDARD" in ny
    assert "TZOFFSETTO:-0500" in ny

    utc_tz = "\n".join(render_vtimezone("UTC"))
    assert "BEGIN:STANDARD" in utc_tz
    assert "TZOFFSETTO:+0000" in utc_tz
    assert "BEGIN:DAYLIGHT" not in utc_tz

    # Winter and summer events in America/New_York round-trip accurately through both parsers.
    winter = IcsEventSpec(
        uid="60000000-0000-5000-8000-000000000020@kalender.neubach.example",
        series=False,
        original_starts_on=date(2027, 1, 15),
        original_start_time=time(10, 0),
        starts_on=date(2027, 1, 15),
        starts_at=datetime(2027, 1, 15, 10, 0, tzinfo=NEW_YORK),
        ends_at=datetime(2027, 1, 15, 11, 0, tzinfo=NEW_YORK),
        ends_on=None,
        status="CONFIRMED",
        sequence=0,
        last_modified=T0,
        summary="Winter meeting",
        location=None,
        geo=None,
        categories=("rathaus",),
        url="https://kalender.neubach.example/termin/w/",
        description="Winter",
    )
    summer = IcsEventSpec(
        uid="60000000-0000-5000-8000-000000000021@kalender.neubach.example",
        series=False,
        original_starts_on=date(2027, 7, 15),
        original_start_time=time(10, 0),
        starts_on=date(2027, 7, 15),
        starts_at=datetime(2027, 7, 15, 10, 0, tzinfo=NEW_YORK),
        ends_at=datetime(2027, 7, 15, 11, 0, tzinfo=NEW_YORK),
        ends_on=None,
        status="CONFIRMED",
        sequence=0,
        last_modified=T0,
        summary="Summer meeting",
        location=None,
        geo=None,
        categories=("rathaus",),
        url="https://kalender.neubach.example/termin/s/",
        description="Summer",
    )
    ics_ny = render_ics_calendar(
        cal_name="NY",
        domain="kalender.neubach.example",
        events=[winter, summer],
        dtstamp=T0,
        zone="America/New_York",
    )
    verify_ics_bytes(ics_ny, [winter, summer], zone="America/New_York", path_label="abo/ny.ics")


def test_source_feeds_exclude_district_source_from_all_feed_even_when_reclassified(
    tmp_path: Path,
) -> None:
    """L7: a source omitting 'alles' from its feeds list never enters group='all' feeds."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    district = make_test_source(
        "kreis_rat",
        "Kreis Neubach – Kreistag",
        default_category="kreistag",
        feeds=("kreistag",),
    )
    pub_id = uuid.UUID("60000000-0000-5000-8000-000000000099")
    # Even if a category rule mapped this district date to 'vereine', it must NOT enter 'alles'.
    ev = RawEventRow(
        1,
        pub_id,
        "Ausschuss für Vereine",
        None,
        "vereine",
        None,
        "feed",
        False,
        "KT/2027/01",
        (),
        None,
        T0,
        None,
        "kreis_rat",
        "https://kreis_rat.neubach.example/1",
    )
    occ = RawOccurrenceRow(
        901,
        1,
        date(2027, 4, 10),
        time(17, 0),
        date(2027, 4, 10),
        datetime(2027, 4, 10, 17, 0, tzinfo=BERLIN),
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
        released_sources={"kreis_rat": district},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: [occ]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"kreis_rat": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    assert len(computed.dates) == 1
    assert "alles" not in computed.dates[0][21]

    # Contradictory source declaration (feeds=('kreistag',) with default_category='vereine') fails validation.
    contradictory = make_test_source(
        "bad_src",
        "Widersprüchliche Quelle",
        default_category="vereine",
        feeds=("kreistag",),
    )
    inst_cfg = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars=ARS, name="Neubach", level="municipality"),
    )
    with pytest.raises(InstanceConfigError, match="default_category"):
        validate_feeds_against_instance(
            feeds_cat, instance=inst_cfg, sources={"bad_src": contradictory}
        )
