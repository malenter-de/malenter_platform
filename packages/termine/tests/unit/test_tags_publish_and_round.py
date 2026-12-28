"""Unit tests for releasing, publishing, `.ics` CATEGORIES and round triggers for tags."""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from event_feeds import reading_to_json
from malenter.freeze import ReleaseRow
from termine._match_views import JoinedEventRef, OccurrencePlace
from termine._release_compute import (
    PriorDateState,
    RawEventRow,
    RawOccurrenceRow,
    compute_published_rows,
    date_fingerprint,
)
from termine._release_models import ComputedReleaseRows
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
from termine.config import FetchSettings
from termine.corrections import correct_event
from termine.feeds import load_feeds_file
from termine.ics_verify import parse_with_icalendar, parse_with_wire_parser
from termine.identity import compute_public_id
from termine.publish import build_published_files
from termine.round import format_round_report, run_round
from termine.sources import CalendarSource, SourceRelease, SourceTerms
from termine.tags import load_tags_file

from .._round_fixtures import FakeReleaseStore, write_round_instance

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
ARS = "990550028028"
PORTAL_SITE = "https://kalender.neubach.example"
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
T1 = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)


def _source(sid: str, name: str, cat: str, *, rank: int = 1) -> CalendarSource:
    return CalendarSource(
        id=sid,
        name=name,
        homepage=f"https://{sid}.neubach.example/",
        format="ical",
        address=f"https://{sid}.neubach.example/cal.ics",
        lane="direct",
        every="6h",
        rank=rank,
        feeds=("alles", cat),
        default_category=cat,
        terms_info=SourceTerms(
            licence="none stated",
            read_on=date(2026, 12, 25),
            note="Test.",
            note_de=f"Kalender von {name}.",
            note_en=f"Calendar of {name}.",
        ),
        toml_path=Path(f"/virtual/{sid}.toml"),
        release=SourceRelease(by="Tester", on=date(2026, 12, 25)),
    )


def _to_published(
    computed: ComputedReleaseRows, *, released_at: datetime = T0, release_id: int = 1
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


def _feeds_catalog(tmp_path: Path) -> Any:
    p = tmp_path / "feeds.toml"
    p.write_text(
        """
[[feed]]
slug = "alles"
group = "all"
title = { de = "Alles in Neubach", en = "All in Neubach" }
description = { de = "Alle Termine.", en = "All dates." }

[[feed]]
slug = "veranstaltungen"
group = "topic"
title = { de = "Veranstaltungen", en = "Events" }
description = { de = "Veranstaltungen.", en = "Events." }
categories = ["veranstaltungen"]
""",
        encoding="utf-8",
    )
    return load_feeds_file(p)


def _tags_catalog(tmp_path: Path) -> Any:
    p = tmp_path / "tags.toml"
    p.write_text(
        """
[[tag]]
slug = "musik"
name = { de = "Musik", en = "Music" }
title_parts = ["konzert"]

[[tag]]
slug = "kultur"
name = { de = "Kultur und Bühne", en = "Culture and stage" }
title_parts = ["theater"]

[[tag]]
slug = "feste"
name = { de = "Feste", en = "Festivals" }
title_words = ["sommerfest"]
""",
        encoding="utf-8",
    )
    return load_tags_file(p)


def test_publish_dates_json_and_ics_categories_and_tag_change_stability(tmp_path: Path) -> None:
    """Published dates.json carries ordered tags + catalog; .ics CATEGORIES holds category + German tag names; tag-only changes keep updated_at, LAST-MODIFIED and SEQUENCE."""
    feeds_cat = _feeds_catalog(tmp_path)
    tags_cat = _tags_catalog(tmp_path)
    src_a = _source("club", "Kulturverein Neubach", "veranstaltungen", rank=1)
    src_b = _source("tour", "Tourismus Neubach", "veranstaltungen", rank=2)
    sources = {"club": src_a, "tour": src_b}

    pub_a = uuid.UUID("11111111-1111-5111-8111-111111111111")
    pub_b = uuid.UUID("22222222-2222-5222-8222-222222222222")
    start_dt = datetime(2027, 2, 10, 19, 0, tzinfo=BERLIN)

    ev_a = RawEventRow(
        id=1,
        public_id=pub_a,
        title="Sommerfest mit Konzert",
        summary=None,
        category="veranstaltungen",
        organiser=None,
        origin="feed",
        read_by_model=False,
        council_meeting=None,
        corrected=(),
        licence=None,
        updated_at=T0,
        joined_into=None,
        source_id="club",
        source_url="https://club.neubach.example/1",
        tags=("feste",),
    )
    ev_b = RawEventRow(
        id=2,
        public_id=pub_b,
        title="Sommerfest mit Konzert",
        summary=None,
        category="veranstaltungen",
        organiser=None,
        origin="feed",
        read_by_model=False,
        council_meeting=None,
        corrected=(),
        licence=None,
        updated_at=T0,
        joined_into=1,
        source_id="tour",
        source_url="https://tour.neubach.example/2",
        tags=("musik",),
    )
    occ_a = RawOccurrenceRow(
        id=10,
        event_id=1,
        original_starts_on=date(2027, 2, 10),
        original_start_time=time(19, 0),
        starts_on=date(2027, 2, 10),
        starts_at=start_dt,
        ends_at=None,
        ends_on=None,
        status="confirmed",
        changed_at=None,
        changed_from=None,
    )

    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources=sources,
        feeds_catalog=feeds_cat,
        events=[ev_a, ev_b],
        occurrences_by_event={1: [occ_a], 2: []},
        places_by_id={},
        occurrence_places={10: OccurrencePlace(10, 1, None, None, False)},
        joined_by_leader_pub={
            pub_a: [JoinedEventRef(2, pub_b, "tour", "https://tour.neubach.example/2")]
        },
        last_good_by_source={"club": T0, "tour": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
        tags_catalog=tags_cat,
    )
    pub1 = _to_published(comp1, released_at=T0, release_id=1)
    bundle1 = build_published_files(pub1, dtstamp=T0, as_of=T0)

    dates_doc1 = json.loads(bundle1.files["api/v1/dates.json"].decode("utf-8"))
    # Top-level tags list in tags.toml order with bilingual names.
    assert dates_doc1["tags"] == [
        {"slug": "musik", "name": {"de": "Musik", "en": "Music"}},
        {"slug": "kultur", "name": {"de": "Kultur und Bühne", "en": "Culture and stage"}},
        {"slug": "feste", "name": {"de": "Feste", "en": "Festivals"}},
    ]
    # Per-date tags combine leader + joined child in tags.toml order: musik before feste!
    assert len(dates_doc1["dates"]) == 1
    assert dates_doc1["dates"][0]["tags"] == ["musik", "feste"]

    # .ics CATEGORIES holds category + German names of tags, verified by both independent parsers!
    ics_bytes1 = bundle1.files["abo/alles.ics"]
    ical_ev1 = parse_with_icalendar(ics_bytes1)[0]
    wire_ev1 = parse_with_wire_parser(ics_bytes1)[0]
    assert ical_ev1.categories == ("veranstaltungen", "Musik", "Feste")
    assert wire_ev1.categories == ("veranstaltungen", "Musik", "Feste")
    assert b"LAST-MODIFIED:20261226T100000Z" in ics_bytes1
    assert ical_ev1.sequence == 0

    # Release 2: ONLY tags change (adding "kultur"), nothing else changes.
    # updated_at, LAST-MODIFIED and SEQUENCE MUST stay identical!
    r0 = comp1.dates[0]
    fp0 = date_fingerprint(
        title=ev_a.title,
        summary=None,
        starts_on=occ_a.starts_on,
        starts_at=occ_a.starts_at,
        ends_at=None,
        ends_on=None,
        status="confirmed",
        place_name=None,
        place_address=None,
        place_village=None,
        place_outside=None,
        place_lat=None,
        place_lon=None,
        category=ev_a.category,
        organiser=None,
        source_url="https://club.neubach.example/1",
        licence=None,
        further_sources=[
            {"id": "tour", "name": "Tourismus Neubach", "url": "https://tour.neubach.example/2"}
        ],
    )
    prior_state = {
        (str(pub_a), str(r0[2])): PriorDateState(
            event_public_id=str(pub_a),
            slot_key=str(r0[2]),
            feeds=tuple(r0[21]),
            sequence=int(r0[32]),
            fingerprint=fp0,
            updated_at=r0[33],
            text_updated_at=r0[34],
        )
    }
    ev_a_retagged = replace(ev_a, tags=("kultur", "feste"))
    comp2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T1,
        zone="Europe/Berlin",
        released_sources=sources,
        feeds_catalog=feeds_cat,
        events=[ev_a_retagged, ev_b],
        occurrences_by_event={1: [occ_a], 2: []},
        places_by_id={},
        occurrence_places={10: OccurrencePlace(10, 1, None, None, False)},
        joined_by_leader_pub={
            pub_a: [JoinedEventRef(2, pub_b, "tour", "https://tour.neubach.example/2")]
        },
        last_good_by_source={"club": T1, "tour": T1},
        prior_dates=prior_state,
        prior_tombstones={},
        prior_max_sequence={(str(pub_a), str(r0[2])): 0},
        prior_feeds_history={(str(pub_a), str(r0[2])): frozenset(r0[21])},
        tags_catalog=tags_cat,
    )
    pub2 = _to_published(comp2, released_at=T1, release_id=2)
    bundle2 = build_published_files(pub2, dtstamp=T1, as_of=T1)

    dates_doc2 = json.loads(bundle2.files["api/v1/dates.json"].decode("utf-8"))
    assert dates_doc2["dates"][0]["tags"] == ["musik", "kultur", "feste"]
    assert dates_doc2["dates"][0]["updated_at"] == dates_doc1["dates"][0]["updated_at"]

    ics_bytes2 = bundle2.files["abo/alles.ics"]
    ical_ev2 = parse_with_icalendar(ics_bytes2)[0]
    assert ical_ev2.categories == ("veranstaltungen", "Musik", "Kultur und Bühne", "Feste")
    assert ical_ev2.sequence == 0
    assert b"LAST-MODIFIED:20261226T100000Z" in ics_bytes2
    # RSS feed pubDate stays unchanged too.
    assert bundle2.files["abo/alles.xml"] == bundle1.files["abo/alles.xml"]


def test_publish_without_tags_omits_optional_tags_fields(tmp_path: Path) -> None:
    """Without tags.toml, dates.json omits both top-level and per-date optional tags and validates."""
    feeds_cat = _feeds_catalog(tmp_path)
    src = _source("club", "Kulturverein Neubach", "veranstaltungen")
    pub_id = uuid.UUID("33333333-3333-5333-8333-333333333333")
    ev = RawEventRow(
        id=1,
        public_id=pub_id,
        title="Dorftreffen",
        summary=None,
        category="veranstaltungen",
        organiser=None,
        origin="feed",
        read_by_model=False,
        council_meeting=None,
        corrected=(),
        licence=None,
        updated_at=T0,
        joined_into=None,
        source_id="club",
        source_url="https://club.neubach.example/1",
    )
    occ = RawOccurrenceRow(
        id=1,
        event_id=1,
        original_starts_on=date(2027, 2, 10),
        original_start_time=time(19, 0),
        starts_on=date(2027, 2, 10),
        starts_at=datetime(2027, 2, 10, 19, 0, tzinfo=BERLIN),
        ends_at=None,
        ends_on=None,
        status="confirmed",
        changed_at=None,
        changed_from=None,
    )
    comp = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: [occ]},
        places_by_id={},
        occurrence_places={1: OccurrencePlace(1, 1, None, None, False)},
        joined_by_leader_pub={},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
        tags_catalog=None,
    )
    bundle = build_published_files(_to_published(comp), dtstamp=T0, as_of=T0)
    dates_doc = json.loads(bundle.files["api/v1/dates.json"].decode("utf-8"))
    assert "tags" not in dates_doc
    assert "tags" not in dates_doc["dates"][0]


def test_round_triggers_new_release_on_tags_toml_or_tag_correction_alone(
    make_termine_db: Any,
    termine_helpers: Any,
    tmp_path: Path,
) -> None:
    """Changing tags.toml alone (or correcting an event's tags) triggers a new release in round, while round report stays title-free."""
    inst_dir = write_round_instance(
        tmp_path,
        parish_url="https://parish.neubach.example/cal.ics",
        portal_site=PORTAL_SITE,
    )
    (inst_dir / "calendar" / "tags.toml").write_text(
        """
[[tag]]
slug = "musik"
name = { de = "Musik", en = "Music" }
title_parts = ["konzert"]
""",
        encoding="utf-8",
    )
    readings_dir = tmp_path / "readings"
    readings_dir.mkdir()
    r_parish = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "evt-1",
                "Geheimer Konzertabend im Gemeindehaus",
                termine_helpers.berlin_dt(2027, 4, 10, 19, 0),
                location_text="Gemeindehaus",
            ),
            termine_helpers.make_record(
                "evt-2",
                "Geheime Versammlung im Gemeindehaus",
                termine_helpers.berlin_dt(2027, 4, 12, 18, 0),
                location_text="Gemeindehaus",
            ),
        ],
        fetched_at=T0,
        address="https://parish.neubach.example/cal.ics",
    )
    (readings_dir / "parish.json").write_text(reading_to_json(r_parish), encoding="utf-8")
    # Make parish format="page" so fetch leaves it out (no network needed) while --readings loads it.
    parish_toml = inst_dir / "calendar" / "sources" / "parish.toml"
    parish_toml.write_text(
        parish_toml.read_text(encoding="utf-8").replace('format = "ical"', 'format = "page"'),
        encoding="utf-8",
    )

    db = make_termine_db()
    store = FakeReleaseStore(PORTAL_SITE)
    fetch_cfg = FetchSettings(user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)")
    state_dir = tmp_path / "state"
    originals_dir = tmp_path / "originals"
    out_dir = tmp_path / "dry-out"

    # Round 1: initial load + match + release.
    rep1 = run_round(
        db,
        instance_dir=inst_dir,
        state_dir=state_dir,
        originals_dir=originals_dir,
        readings_dir=readings_dir,
        dry_run=True,
        dry_run_out=out_dir,
        as_of=T0,
        fetch_settings_override=fetch_cfg,
        release_fn=store.do_release,
        latest_release_loader=store.load_latest,
    )
    assert rep1.release_created is not None
    assert rep1.events_with_tags == 1
    assert rep1.events_without_tags == 1
    assert rep1.tag_hits == (("musik", 1),)
    rep1_text = format_round_report(rep1)
    assert "tags: with_tags=1 without_tags=1 (musik=1)" in rep1_text
    assert "Geheimer Konzertabend" not in rep1_text
    assert "Geheime Versammlung" not in rep1_text

    # Round 2: nothing changed -> no new release!
    t2 = T0 + timedelta(hours=1)
    rep2 = run_round(
        db,
        instance_dir=inst_dir,
        state_dir=state_dir,
        originals_dir=originals_dir,
        readings_dir=readings_dir,
        dry_run=True,
        dry_run_out=out_dir,
        as_of=t2,
        fetch_settings_override=fetch_cfg,
        release_fn=store.do_release,
        latest_release_loader=store.load_latest,
    )
    assert rep2.release_created is None
    assert rep2.release_skipped is True

    # Round 3: edit tags.toml ONLY (add second tag) -> MUST create a new release!
    t3 = T0 + timedelta(hours=2)
    (inst_dir / "calendar" / "tags.toml").write_text(
        """
[[tag]]
slug = "musik"
name = { de = "Musik", en = "Music" }
title_parts = ["konzert"]

[[tag]]
slug = "treffen"
name = { de = "Treffen", en = "Meetings" }
title_words = ["versammlung"]
""",
        encoding="utf-8",
    )
    rep3 = run_round(
        db,
        instance_dir=inst_dir,
        state_dir=state_dir,
        originals_dir=originals_dir,
        readings_dir=readings_dir,
        dry_run=True,
        dry_run_out=out_dir,
        as_of=t3,
        fetch_settings_override=fetch_cfg,
        release_fn=store.do_release,
        latest_release_loader=store.load_latest,
    )
    assert rep3.release_created is not None
    assert rep3.events_with_tags == 2
    assert rep3.events_without_tags == 0
    assert rep3.tag_hits == (("musik", 1), ("treffen", 1))
    dates_out = json.loads((out_dir / "api/v1/dates.json").read_text(encoding="utf-8"))
    assert [t["slug"] for t in dates_out["tags"]] == ["musik", "treffen"]

    # Round 4: manual tag correction alone (without touching updated_at) -> MUST create a new release!
    t4 = T0 + timedelta(hours=3)
    pub_evt1 = compute_public_id("parish", "evt-1")
    correct_event(db, pub_evt1, tags=["musik", "treffen"], corrected_at=t4)
    rep4 = run_round(
        db,
        instance_dir=inst_dir,
        state_dir=state_dir,
        originals_dir=originals_dir,
        readings_dir=readings_dir,
        dry_run=True,
        dry_run_out=out_dir,
        as_of=t4,
        fetch_settings_override=fetch_cfg,
        release_fn=store.do_release,
        latest_release_loader=store.load_latest,
    )
    assert rep4.release_created is not None
    dates_out4 = json.loads((out_dir / "api/v1/dates.json").read_text(encoding="utf-8"))
    evt1_doc = next(d for d in dates_out4["dates"] if d["event"] == str(pub_evt1))
    assert evt1_doc["tags"] == ["musik", "treffen"]
