"""Unit tests for tag edge cases: undeclared slugs at release/publish and correction/source guards."""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from malenter.freeze import ReleaseRow
from malenter.instance import load_instance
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
from termine.corrections import CorrectionError, correct_event
from termine.ics_verify import parse_with_icalendar, parse_with_wire_parser
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import match_instance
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


def test_l1_release_fields_corrected_leader_ignores_joined_child_tags(tmp_path: Path) -> None:
    """L1: resolve_event_tags keeps a corrected leader's tags and ignores joined child tags."""
    catalog = _sample_tags_catalog(tmp_path)
    leader_corrected = _raw_event(1, tags=("kino",), corrected=("tags",), source_id="club")
    child = _raw_event(2, tags=("musik",), joined_into=1, source_id="tour")

    assert resolve_event_tags(leader_corrected, joined_children=(child,), tags_catalog=catalog) == (
        "kino",
    )

    leader_uncorrected = _raw_event(1, tags=("kino",), corrected=(), source_id="club")
    assert resolve_event_tags(
        leader_uncorrected, joined_children=(child,), tags_catalog=catalog
    ) == ("musik", "kino")


def _write_l1_instance(tmp_path: Path) -> Path:
    inst = tmp_path / "neubach"
    cal = inst / "calendar"
    cal.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        'state = "SH"\n\n[area]\nars = "990550028028"\nname = "Neubach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (cal / "categories.toml").write_text(
        """
[[category]]
slug = "veranstaltungen"
name = { de = "Veranstaltungen", en = "Events" }

[[category]]
slug = "vereine"
name = { de = "Vereine", en = "Clubs" }
""",
        encoding="utf-8",
    )
    (cal / "tags.toml").write_text(
        """
[[tag]]
slug = "musik"
name = { de = "Musik", en = "Music" }
source_categories = ["Live Musik"]
title_parts = ["konzert"]

[[tag]]
slug = "kino"
name = { de = "Kino", en = "Cinema" }
source_categories = ["Kino"]
title_parts = ["kino"]
""",
        encoding="utf-8",
    )
    return inst


def test_l1_unreleased_joined_source_tags_never_leak_and_unknown_correction_rejected(
    make_termine_db: Any,
    termine_helpers: Any,
    tmp_path: Path,
) -> None:
    """L1: unreleased joined sources never leak tags into released leaders; unknown catalog tags fail."""
    inst = _write_l1_instance(tmp_path)
    cfg = load_instance(inst)
    catalog = load_tags_file(inst / "calendar" / "tags.toml")
    db = make_termine_db()

    src_club = termine_helpers.make_source("club", rank=1, default_category="vereine")
    src_draft = replace(
        termine_helpers.make_source("draft_src", rank=4, default_category="veranstaltungen"),
        lane="review",
        release=None,
    )
    sources = {"club": src_club, "draft_src": src_draft}

    dt1 = termine_helpers.berlin_dt(2027, 3, 10, 19, 0)
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "c-1",
                    "Abend am See",
                    dt1,
                    location_text="Dorfhaus Neubach",
                    categories_text=("Live Musik",),
                ),
            ],
            fetched_at=T0,
            address=src_club.address,
        ),
        source=src_club,
    )
    # Unreleased draft_src joins the same event with a distinct label ("Kino").
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "d-1",
                    "Abend am See",
                    dt1,
                    location_text="Dorfhaus Neubach",
                    categories_text=("Kino",),
                ),
            ],
            fetched_at=T0,
            address=src_draft.address,
        ),
        source=src_draft,
    )

    rep = match_instance(db, instance=cfg, sources=sources, as_of=T0, updated_at=T0)
    assert rep.joined_events == 1

    pub_c1 = compute_public_id("club", "c-1")
    row = db.execute("SELECT tags FROM termine.event WHERE public_id = %s", (pub_c1,)).fetchone()
    assert row is not None
    # Only the released leader's "musik" tag applies; draft_src's "kino" MUST NOT leak!
    assert tuple(row[0]) == ("musik",)

    # L1: correct_event with tags_catalog rejects undeclared slugs loudly.
    with pytest.raises(CorrectionError, match="unbekannt") as exc_info:
        correct_event(db, pub_c1, tags=["unbekannt"], tags_catalog=catalog)
    assert "tags.toml" in str(exc_info.value)


def test_l1_concurrent_tag_correction_survives_match_writeback(
    make_termine_db: Any,
    termine_helpers: Any,
    tmp_path: Path,
) -> None:
    """L1: a tag correction applied while match runs is not overwritten by match's write-back."""
    inst = _write_l1_instance(tmp_path)
    cfg = load_instance(inst)
    db = make_termine_db()

    src_club = termine_helpers.make_source("club", rank=1, default_category="vereine")
    sources = {"club": src_club}

    dt1 = termine_helpers.berlin_dt(2027, 3, 10, 19, 0)
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "c-1",
                    "Abendkonzert im Dorfhaus",
                    dt1,
                    location_text="Dorfhaus Neubach",
                ),
            ],
            fetched_at=T0,
            address=src_club.address,
        ),
        source=src_club,
    )
    pub_c1 = compute_public_id("club", "c-1")

    # Intercept match's live_corrected SELECT to simulate an operator correcting tags mid-run.
    injected = False

    class _RaceCursorProxy:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def execute(self, sql: str, params: Any = ()) -> Any:
            nonlocal injected
            if not injected and "SELECT corrected FROM termine.event WHERE id = %s" in sql:
                injected = True
                self._inner.execute(
                    "UPDATE termine.event SET tags = %s, corrected = %s WHERE public_id = %s",
                    (["kino"], ["tags"], pub_c1),
                )
            return self._inner.execute(sql, params)

        def __enter__(self) -> Any:
            self._inner.__enter__()
            return self

        def __exit__(self, *args: Any) -> Any:
            return self._inner.__exit__(*args)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

    orig_cursor = db.cursor
    db.cursor = lambda: _RaceCursorProxy(orig_cursor())  # type: ignore[method-assign]
    try:
        match_instance(db, instance=cfg, sources=sources, as_of=T0, updated_at=T0)
    finally:
        db.cursor = orig_cursor  # type: ignore[method-assign]

    assert injected is True
    row = db.execute(
        "SELECT tags, corrected FROM termine.event WHERE public_id = %s", (pub_c1,)
    ).fetchone()
    assert row is not None
    # Match wanted ("musik",), but the concurrent correction ("kino",) MUST win!
    assert tuple(row[0]) == ("kino",)
    assert "tags" in row[1]
