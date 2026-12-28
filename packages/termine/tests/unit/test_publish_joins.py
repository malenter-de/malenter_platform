"""Shared in-memory release/publish builders and Requirement 10 joined-event tests."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from malenter.freeze import ReleaseRow
from termine._match_views import JoinedEventRef, OccurrencePlace
from termine._release_compute import (
    ComputedReleaseRows,
    PriorDateState,
    PriorTombstoneState,
    RawEventRow,
    RawOccurrenceRow,
    RawPlaceInfo,
    compute_published_rows,
    date_fingerprint,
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
from termine.feeds import FeedsCatalog, load_feeds_file
from termine.ics_verify import parse_with_icalendar
from termine.publish import build_published_files
from termine.sources import CalendarSource, SourceRelease, SourceTerms

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
ARS = "990550028028"
PORTAL_SITE = "https://kalender.neubach.example"
DOMAIN = "kalender.neubach.example"


def make_test_source(
    source_id: str,
    name: str,
    *,
    released: bool = True,
    rank: int = 1,
    licence: str = "none stated",
    default_category: str = "veranstaltungen",
    feeds: tuple[str, ...] = ("alles", "veranstaltungen"),
) -> CalendarSource:
    """Build a synthetic source declaration for the invented municipality Neubach."""
    return CalendarSource(
        id=source_id,
        name=name,
        homepage=f"https://{source_id}.neubach.example/",
        format="ical",
        address=f"https://{source_id}.neubach.example/cal.ics",
        lane="direct",
        every="6h",
        rank=rank,
        feeds=feeds,
        default_category=default_category,
        terms_info=SourceTerms(
            licence=licence,
            read_on=date(2026, 12, 25),
            note=f"Internal operator note for {name}.",
            note_de=f"Öffentlicher Kalender von {name} (Fakten und Link).",
            note_en=f"Public calendar of {name} (facts and link).",
        ),
        toml_path=Path(f"/virtual/{source_id}.toml"),
        release=SourceRelease(by="Tester", on=date(2026, 12, 25)) if released else None,
    )


def make_test_feeds_catalog(tmp_path: Path) -> FeedsCatalog:
    """Write and load a minimal valid ``feeds.toml`` for Neubach."""
    p = tmp_path / "feeds.toml"
    p.write_text(
        """
[[feed]]
slug = "alles"
group = "all"
title = { de = "Alles in Neubach", en = "All in Neubach" }
description = { de = "Alle Termine.", en = "All dates." }
exclude_feeds = ["kreistag"]

[[feed]]
slug = "kirche"
group = "topic"
title = { de = "Kirche", en = "Church" }
description = { de = "Kirche.", en = "Church." }
categories = ["kirche"]

[[feed]]
slug = "veranstaltungen"
group = "topic"
title = { de = "Veranstaltungen", en = "Events" }
description = { de = "Veranstaltungen.", en = "Events." }
categories = ["veranstaltungen"]

[[feed]]
slug = "vereine"
group = "topic"
title = { de = "Vereine", en = "Clubs" }
description = { de = "Vereine.", en = "Clubs." }
categories = ["vereine"]

[[feed]]
slug = "kreistag"
group = "topic"
title = { de = "Kreistag", en = "County council" }
description = { de = "Kreistag.", en = "County council." }
categories = ["kreistag"]

[[feed]]
slug = "altbach"
group = "village"
title = { de = "Altbach", en = "Altbach" }
description = { de = "Altbach.", en = "Altbach." }
areas = ["altbach"]

[[feed]]
slug = "nordsee"
group = "village"
title = { de = "Nordsee", en = "Nordsee" }
description = { de = "Nordsee.", en = "Nordsee." }
areas = ["nordsee"]
""",
        encoding="utf-8",
    )
    return load_feeds_file(p)


def computed_to_published(
    computed: ComputedReleaseRows,
    *,
    label: str,
    released_at: datetime,
    release_id: int = 1,
) -> PublishedTermineRelease:
    """Convert pure ``ComputedReleaseRows`` into a ``PublishedTermineRelease``."""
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
            text_updated_at=r[34] if len(r) > 34 else None,
            tags=tuple(r[35]) if len(r) > 35 and r[35] is not None else (),
        )
        for r in computed.dates
    )
    feeds = tuple(PublishedFeedRow(*r) for r in computed.feeds)
    sources = tuple(PublishedSourceRow(*r) for r in computed.sources)
    redirects = tuple(PublishedRedirectRow(*r) for r in computed.redirects)
    tombstones = tuple(
        PublishedTombstoneRow(
            ars=r[0],
            feed_slug=r[1],
            event_public_id=r[2],
            slot_key=r[3],
            original_starts_on=r[4],
            original_start_time=time.fromisoformat(r[5]) if r[5] is not None else None,
            starts_on=r[6],
            starts_at=r[7],
            ends_at=r[8],
            ends_on=r[9],
            series=r[10],
            title=r[11],
            shown_public_id=r[12],
            source_id=r[13],
            source_name=r[14],
            source_url=r[15],
            sequence=r[16],
            updated_at=r[17],
        )
        for r in computed.tombstones
    )
    return PublishedTermineRelease(
        release=ReleaseRow(
            release_id=release_id,
            dataset_id="termine",
            label=label,
            released_at=released_at,
            licence="CC-BY-4.0",
            ars=ARS,
            area_name="Neubach",
        ),
        dates=dates,
        feeds=feeds,
        sources=sources,
        redirects=redirects,
        tombstones=tombstones,
        texts=tuple(PublishedTextRow(*r) for r in computed.texts),
        tags=tuple(PublishedTagRow(*r) for r in computed.tags),
    )


def _extract_prior_state(
    history: list[PublishedTermineRelease],
) -> tuple[
    dict[tuple[str, str], PriorDateState],
    dict[tuple[str, str, str], PriorTombstoneState],
    dict[tuple[str, str], int],
    dict[tuple[str, str], frozenset[str]],
]:
    if not history:
        return ({}, {}, {}, {})
    latest = history[-1]
    prior_dates: dict[tuple[str, str], PriorDateState] = {}
    for d in latest.dates:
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
        prior_dates[(d.event_public_id, d.slot_key)] = PriorDateState(
            event_public_id=d.event_public_id,
            slot_key=d.slot_key,
            feeds=d.feeds,
            sequence=d.sequence,
            fingerprint=fp,
            updated_at=d.updated_at,
        )
    prior_tombstones = {
        (tb.feed_slug, tb.event_public_id, tb.slot_key): PriorTombstoneState(
            feed_slug=tb.feed_slug,
            event_public_id=tb.event_public_id,
            slot_key=tb.slot_key,
            shown_public_id=tb.shown_public_id,
            sequence=tb.sequence,
            updated_at=tb.updated_at,
        )
        for tb in latest.tombstones
    }
    max_seq: dict[tuple[str, str], int] = {}
    feeds_hist: dict[tuple[str, str], set[str]] = {}
    for rel in history:
        for d in rel.dates:
            k = (d.event_public_id, d.slot_key)
            max_seq[k] = max(max_seq.get(k, -1), d.sequence)
        for tb in rel.tombstones:
            k = (tb.event_public_id, tb.slot_key)
            max_seq[k] = max(max_seq.get(k, -1), tb.sequence)
    for k, st in prior_dates.items():
        feeds_hist.setdefault(k, set()).update(st.feeds)
    for (f_slug, pub, slot), _tb in prior_tombstones.items():
        feeds_hist.setdefault((pub, slot), set()).add(f_slug)
    return (
        prior_dates,
        prior_tombstones,
        max_seq,
        {k: frozenset(v) for k, v in feeds_hist.items()},
    )


def test_joined_events_lifecycle_join_undo_and_join_into_another_leader(tmp_path: Path) -> None:
    """Req 10: join, feed cancellation (suppressed in shared feed), undo with higher SEQUENCE, re-join."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    parish = make_test_source(
        "parish", "Kirchengemeinde Neubach", rank=1, default_category="kirche"
    )
    tourism = make_test_source(
        "tourism", "Tourismus Neubach", rank=3, default_category="veranstaltungen"
    )
    club = make_test_source("club", "Kulturverein Neubach", rank=1, default_category="vereine")
    released = {"parish": parish, "tourism": tourism, "club": club}

    pub_parish = uuid.UUID("11111111-1111-5000-8000-000000000001")
    pub_tourism = uuid.UUID("22222222-2222-5000-8000-000000000002")
    pub_club = uuid.UUID("33333333-3333-5000-8000-000000000003")

    start_dt = datetime(2027, 2, 7, 10, 0, tzinfo=BERLIN)
    occs = {
        1: [
            RawOccurrenceRow(
                101,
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
                102,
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
        3: [
            RawOccurrenceRow(
                103,
                3,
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
    occ_places = {
        101: OccurrencePlace(101, 1, 1, "Marienkirche", False),
        102: OccurrencePlace(102, 2, 1, "Marienkirche", False),
        103: OccurrencePlace(103, 3, 1, "Marienkirche", False),
    }
    places = {
        1: RawPlaceInfo(
            1,
            "St.-Marien-Kirche",
            "Kirchweg 1",
            "altbach",
            False,
            Decimal("54.170000"),
            Decimal("10.550000"),
        )
    }
    last_good = {"parish": T0, "tourism": T0, "club": T0}

    def run_step(
        history: list[PublishedTermineRelease],
        events: list[RawEventRow],
        joined_map: dict[uuid.UUID, tuple[JoinedEventRef, ...]],
        step_idx: int,
    ) -> tuple[PublishedTermineRelease, dict[str, bytes]]:
        p_dates, p_tombs, max_seq, f_hist = _extract_prior_state(history)
        ts = T0 + timedelta(hours=step_idx)
        comp = compute_published_rows(
            ars=ARS,
            portal_site=PORTAL_SITE,
            as_of=ts,
            zone="Europe/Berlin",
            released_sources=released,
            feeds_catalog=feeds_cat,
            events=events,
            occurrences_by_event=occs,
            places_by_id=places,
            occurrence_places=occ_places,
            joined_by_leader_pub=joined_map,
            last_good_by_source=last_good,
            prior_dates=p_dates,
            prior_tombstones=p_tombs,
            prior_max_sequence=max_seq,
            prior_feeds_history=f_hist,
        )
        pub = computed_to_published(
            comp, label=f"2026-12-26.{step_idx}", released_at=ts, release_id=step_idx
        )
        bundle = build_published_files(pub, dtstamp=ts, as_of=ts)
        history.append(pub)
        return (pub, bundle.files)

    history: list[PublishedTermineRelease] = []

    # Step 1: Parish & Tourism both unjoined.
    ev_p = RawEventRow(
        1,
        pub_parish,
        "Orgelkonzert",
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
    ev_t = RawEventRow(
        2,
        pub_tourism,
        "Orgelkonzert",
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
    _pub1, files1 = run_step(history, [ev_p, ev_t], {pub_parish: (), pub_tourism: ()}, 1)
    assert len(json.loads(files1["api/v1/dates.json"])["dates"]) == 2
    ver_events_1 = parse_with_icalendar(files1["abo/veranstaltungen.ics"])
    assert [e.uid for e in ver_events_1] == [f"{pub_tourism}-20270207T100000@{DOMAIN}"]
    assert ver_events_1[0].sequence == 0
    assert ver_events_1[0].status == "CONFIRMED"

    # Step 2: Join Tourism (id=2) into Parish (id=1).
    ev_t_joined = RawEventRow(
        2,
        pub_tourism,
        "Orgelkonzert",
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
    joined_2 = {
        pub_parish: (
            JoinedEventRef(2, pub_tourism, "tourism", "https://tourism.neubach.example/2"),
        )
    }
    _pub2, files2 = run_step(history, [ev_p, ev_t_joined], joined_2, 2)

    dates2 = json.loads(files2["api/v1/dates.json"])
    assert [d["event"] for d in dates2["dates"]] == [str(pub_parish)]
    assert dates2["dates"][0]["further_sources"] == [
        {"id": "tourism", "name": "Tourismus Neubach", "url": "https://tourism.neubach.example/2"}
    ]
    assert dates2["redirects"] == [{"from": str(pub_tourism), "to": str(pub_parish)}]

    joined_ics = parse_with_icalendar(files2[f"termin/{pub_tourism}.ics"])
    assert len(joined_ics) == 1
    assert joined_ics[0].uid == f"{pub_parish}-20270207T100000@{DOMAIN}"
    assert "Tourismus Neubach" in joined_ics[0].description
    assert "https://tourism.neubach.example/2" in joined_ics[0].description

    # In 'veranstaltungen' (where Parish is absent), Tourism goes out as CANCELLED with SEQUENCE=1.
    ver_events_2 = parse_with_icalendar(files2["abo/veranstaltungen.ics"])
    assert len(ver_events_2) == 1
    assert ver_events_2[0].uid == f"{pub_tourism}-20270207T100000@{DOMAIN}"
    assert ver_events_2[0].status == "CANCELLED"
    assert ver_events_2[0].sequence == 1

    # In 'alles' (where Parish IS present with same start), duplicate CANCELLED is suppressed.
    alles_events_2 = parse_with_icalendar(files2["abo/alles.ics"])
    assert [e.uid for e in alles_events_2] == [f"{pub_parish}-20270207T100000@{DOMAIN}"]

    # Step 3: Undo join -> both publish again under own public_id; Tourism revives with SEQUENCE=2.
    _pub3, files3 = run_step(history, [ev_p, ev_t], {pub_parish: (), pub_tourism: ()}, 3)
    dates3 = json.loads(files3["api/v1/dates.json"])
    assert {d["event"] for d in dates3["dates"]} == {str(pub_parish), str(pub_tourism)}
    assert "redirects" not in dates3
    ver_events_3 = parse_with_icalendar(files3["abo/veranstaltungen.ics"])
    assert len(ver_events_3) == 1
    assert ver_events_3[0].uid == f"{pub_tourism}-20270207T100000@{DOMAIN}"
    assert ver_events_3[0].status == "CONFIRMED"
    assert ver_events_3[0].sequence == 2

    # Step 4: Join Tourism into another leader (Club, id=3, category 'vereine').
    ev_c = RawEventRow(
        3,
        pub_club,
        "Orgelkonzert",
        None,
        "vereine",
        None,
        "feed",
        False,
        None,
        (),
        None,
        T0 + timedelta(hours=4),
        None,
        "club",
        "https://club.neubach.example/3",
    )
    ev_t_to_club = RawEventRow(
        2,
        pub_tourism,
        "Orgelkonzert",
        None,
        "veranstaltungen",
        None,
        "feed",
        False,
        None,
        (),
        None,
        T0 + timedelta(hours=4),
        3,
        "tourism",
        "https://tourism.neubach.example/2",
    )
    joined_4 = {
        pub_parish: (),
        pub_club: (JoinedEventRef(2, pub_tourism, "tourism", "https://tourism.neubach.example/2"),),
    }
    _pub4, files4 = run_step(history, [ev_p, ev_c, ev_t_to_club], joined_4, 4)
    dates4 = json.loads(files4["api/v1/dates.json"])
    assert dates4["redirects"] == [{"from": str(pub_tourism), "to": str(pub_club)}]
    by_ev4 = {d["event"]: d for d in dates4["dates"]}
    assert by_ev4[str(pub_parish)]["further_sources"] == []
    assert by_ev4[str(pub_club)]["further_sources"] == [
        {"id": "tourism", "name": "Tourismus Neubach", "url": "https://tourism.neubach.example/2"}
    ]
    redirected_ics4 = parse_with_icalendar(files4[f"termin/{pub_tourism}.ics"])
    assert redirected_ics4[0].uid == f"{pub_club}-20270207T100000@{DOMAIN}"
    ver_events_4 = parse_with_icalendar(files4["abo/veranstaltungen.ics"])
    assert ver_events_4[0].uid == f"{pub_tourism}-20270207T100000@{DOMAIN}"
    assert ver_events_4[0].status == "CANCELLED"
    assert ver_events_4[0].sequence == 3
