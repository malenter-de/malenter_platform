"""Unit tests for tag edge cases: undeclared slugs at release/publish and correction/source guards."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from malenter.freeze import ReleaseRow
from termine._release_fields import resolve_event_tags
from termine._release_models import RawEventRow
from termine.answers import (
    PublishedDateRow,
    PublishedFeedRow,
    PublishedSourceRow,
    PublishedTagRow,
    PublishedTermineRelease,
    list_dates,
)
from termine.ics_verify import parse_with_icalendar, parse_with_wire_parser
from termine.publish import build_published_files
from termine.tags import load_tags_file

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
ARS = "990550028028"
PORTAL_SITE = "https://kalender.neubach.example"
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)


def _sample_tags_catalog(tmp_path: Path):
    p = tmp_path / "tags.toml"
    p.write_text(
        """
[[tag]]
slug = "musik"
name = { de = "Musik", en = "Music" }
title_parts = ["konzert"]

[[tag]]
slug = "kino"
name = { de = "Kino", en = "Cinema" }
title_parts = ["kino"]
""",
        encoding="utf-8",
    )
    return load_tags_file(p)


def _raw_event(
    ev_id: int,
    *,
    tags: tuple[str, ...] = (),
    corrected: tuple[str, ...] = (),
    joined_into: int | None = None,
    source_id: str = "club",
) -> RawEventRow:
    return RawEventRow(
        id=ev_id,
        public_id=uuid.uuid5(uuid.NAMESPACE_DNS, f"{source_id}-{ev_id}"),
        title="Abend im Dorfhaus",
        summary=None,
        category="veranstaltungen",
        organiser=None,
        origin="feed",
        read_by_model=False,
        council_meeting=None,
        corrected=corrected,
        licence=None,
        updated_at=T0,
        joined_into=joined_into,
        source_id=source_id,
        source_url=f"https://{source_id}.neubach.example/{ev_id}",
        tags=tags,
    )


def _published_release_with_tags(
    *,
    row_tags: tuple[str, ...],
    declared_tags: tuple[PublishedTagRow, ...],
) -> PublishedTermineRelease:
    pub_id = str(uuid.UUID("44444444-4444-5444-8444-444444444444"))
    date_row = PublishedDateRow(
        ars=ARS,
        event_public_id=pub_id,
        slot_key="2027-03-10T19:00",
        original_starts_on=date(2027, 3, 10),
        original_start_time=time(19, 0),
        title="Abend im Dorfhaus",
        summary=None,
        starts_on=date(2027, 3, 10),
        starts_at=datetime(2027, 3, 10, 19, 0, tzinfo=BERLIN),
        ends_at=None,
        ends_on=None,
        series=False,
        status="confirmed",
        place_name=None,
        place_address=None,
        place_village=None,
        place_outside=None,
        place_lat=None,
        place_lon=None,
        category="veranstaltungen",
        organiser=None,
        feeds=("alles",),
        source_id="club",
        source_name="Kulturverein Neubach",
        source_url="https://club.neubach.example/1",
        further_sources=(),
        change=None,
        corrected=("tags",),
        read_by_model=False,
        licence=None,
        council_meeting_source=None,
        council_meeting_number=None,
        sequence=0,
        updated_at=T0,
        text_updated_at=None,
        tags=row_tags,
    )
    feed_row = PublishedFeedRow(
        ars=ARS,
        position=0,
        slug="alles",
        title_de="Alles in Neubach",
        title_en="All in Neubach",
        description_de="Alle Termine.",
        description_en="All dates.",
        feed_group="all",
        ics_url=f"{PORTAL_SITE}/abo/alles.ics",
        rss_url=f"{PORTAL_SITE}/abo/alles.xml",
        ahead=1,
    )
    source_row = PublishedSourceRow(
        ars=ARS,
        source_id="club",
        name="Kulturverein Neubach",
        homepage="https://club.neubach.example/",
        kind="calendar",
        licence=None,
        terms_de="Kalender des Kulturvereins.",
        terms_en="Calendar of the club.",
        last_good_reading=T0,
        stale=False,
        ahead=1,
    )
    return PublishedTermineRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="termine",
            label="2026-12-26.1",
            released_at=T0,
            licence="CC-BY-4.0",
            ars=ARS,
            area_name="Neubach",
        ),
        dates=(date_row,),
        feeds=(feed_row,),
        sources=(source_row,),
        redirects=(),
        tombstones=(),
        texts=(),
        tags=declared_tags,
    )


def test_l2_undeclared_tag_slugs_omitted_from_release_api_and_ics(tmp_path: Path) -> None:
    """L2: a tag slug removed from tags.toml is never emitted unnamed in release, dates.json or .ics."""
    catalog = _sample_tags_catalog(tmp_path)
    ev = _raw_event(1, tags=("musik", "altes-thema"), corrected=("tags",))

    # Release computation drops undeclared slugs and returns () without tags.toml.
    assert resolve_event_tags(ev, joined_children=(), tags_catalog=catalog) == ("musik",)
    assert resolve_event_tags(ev, joined_children=(), tags_catalog=None) == ()

    # Even if a published row carries a stale slug missing from data.tags, API and .ics omit it.
    declared = (PublishedTagRow(ARS, 0, "musik", "Musik", "Music"),)
    rel = _published_release_with_tags(row_tags=("musik", "altes-thema"), declared_tags=declared)
    dates_doc = list_dates(rel)
    assert dates_doc["dates"][0]["tags"] == ["musik"]

    bundle = build_published_files(rel, dtstamp=T0, as_of=T0)
    ics_bytes = bundle.files["abo/alles.ics"]
    assert parse_with_icalendar(ics_bytes)[0].categories == ("veranstaltungen", "Musik")
    assert parse_with_wire_parser(ics_bytes)[0].categories == ("veranstaltungen", "Musik")
    bundle_dates = json.loads(bundle.files["api/v1/dates.json"].decode("utf-8"))
    assert bundle_dates["dates"][0]["tags"] == ["musik"]

    # When data.tags is empty, neither dates.json nor .ics emits unnamed slugs.
    rel_empty_cat = _published_release_with_tags(row_tags=("altes-thema",), declared_tags=())
    doc_empty = list_dates(rel_empty_cat)
    assert "tags" not in doc_empty
    assert "tags" not in doc_empty["dates"][0]
    bundle_empty = build_published_files(rel_empty_cat, dtstamp=T0, as_of=T0)
    assert parse_with_icalendar(bundle_empty.files["abo/alles.ics"])[0].categories == (
        "veranstaltungen",
    )
    assert parse_with_wire_parser(bundle_empty.files["abo/alles.ics"])[0].categories == (
        "veranstaltungen",
    )
