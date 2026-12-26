"""Regression tests for review_3.md findings L6, L7, M1 and L4."""

from __future__ import annotations

import importlib
import json
import uuid
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig, InstanceConfig
from termine._match_views import get_joined_events, get_occurrence_places
from termine._release_compute import (
    RawEventRow,
    RawOccurrenceRow,
    RawPlaceInfo,
    compute_published_rows,
)
from termine.ics_verify import IcsVerificationError
from termine.identity import compute_public_id
from termine.load import load_reading
from termine.match import match_instance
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


def test_verification_catches_broken_row_to_ics_status_mapping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L6: read-back verification must compare parsed .ics against PublishedDateRow, not just IcsEventSpec."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    club = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_id = uuid.UUID("84000000-0000-5000-8000-000000000001")

    ev = RawEventRow(
        1,
        pub_id,
        "Abgesagte Lesung",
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
        "https://club.neubach.example/lesung",
    )
    occ = RawOccurrenceRow(
        1,
        1,
        date(2027, 4, 1),
        time(18, 0),
        date(2027, 4, 1),
        datetime(2027, 4, 1, 18, 0, tzinfo=BERLIN),
        None,
        None,
        "withdrawn",
        None,
        None,
    )
    comp = compute_published_rows(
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
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(comp, label="2026-12-26.1", released_at=T0, release_id=1)

    publish_mod = importlib.import_module("termine.publish")
    monkeypatch.setattr(publish_mod, "ical_status_for_occurrence", lambda _status: "CONFIRMED")

    with pytest.raises(IcsVerificationError, match=r"status|mismatch|CANCELLED"):
        build_published_files(pub, dtstamp=T0, as_of=T0)


def test_real_get_joined_events_and_get_occurrence_places_drive_publishing(
    tmp_path: Path,
    make_termine_db: Any,
    termine_helpers: Any,
) -> None:
    """L4 offline: real match_instance, get_joined_events and get_occurrence_places feed publish."""
    inst = tmp_path / "neubach"
    (inst / "calendar").mkdir(parents=True)
    (inst / "calendar" / "places.toml").write_text(
        '[[place]]\nslug = "marienkirche"\nname = "St.-Marien-Kirche"\n'
        'aliases = ["Marienkirche Neubach"]\naddress = "Kirchweg 1, 99999 Neubach"\n'
        'area = "altbach"\n',
        encoding="utf-8",
    )
    (inst / "calendar" / "categories.toml").write_text(
        '[[category]]\nslug = "kirche"\nname = { de = "Kirche", en = "Church" }\n'
        '[[category]]\nslug = "veranstaltungen"\nname = { de = "Veranstaltungen", en = "Events" }\n',
        encoding="utf-8",
    )
    feeds_cat = make_test_feeds_catalog(tmp_path)
    cfg = InstanceConfig(
        root=inst,
        area=AreaConfig(ars=ARS, name="Neubach", level="municipality"),
    )

    db = make_termine_db()
    with db.cursor() as cur:
        cur.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name) VALUES (%s, %s, %s, %s, %s)",
            ("municipality", "ars", ARS, ARS, "Neubach"),
        )
        cur.execute(
            "INSERT INTO core.area (level, key_scheme, key, name) VALUES (%s, %s, %s, %s)",
            ("locality", "local", f"{ARS}:altbach", "Altbach"),
        )

    parish = make_test_source(
        "parish", "Kirchengemeinde Neubach", default_category="kirche", feeds=("alles", "kirche")
    )
    tourism = make_test_source(
        "tourism",
        "Tourismus Neubach",
        default_category="veranstaltungen",
        feeds=("alles", "veranstaltungen"),
    )
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "p-1",
                    "Sonntagsgottesdienst",
                    termine_helpers.berlin_dt(2027, 4, 4, 10, 0),
                    location_text="St.-Marien-Kirche",
                    url="https://parish.neubach.example/p-1",
                ),
                termine_helpers.make_record(
                    "p-2",
                    "Chorprobe",
                    termine_helpers.berlin_dt(2027, 4, 5, 19, 0),
                    location_text="St.-Marien-Kirche",
                    url="https://parish.neubach.example/p-2",
                    rule="FREQ=WEEKLY;COUNT=2",
                ),
                termine_helpers.make_record(
                    "p-2#2027-04-12",
                    "Chorprobe",
                    termine_helpers.berlin_dt(2027, 4, 12, 19, 0),
                    event_key="p-2",
                    location_text="Unbekannter Steg",
                    url="https://parish.neubach.example/p-2",
                    recurrence_id=termine_helpers.berlin_dt(2027, 4, 12, 19, 0),
                ),
            ],
            fetched_at=T0,
        ),
        source=parish,
    )
    load_reading(
        db,
        termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "t-1",
                    "Sonntagsgottesdienst!",
                    termine_helpers.berlin_dt(2027, 4, 4, 10, 0),
                    location_text="Marienkirche Neubach",
                    url="https://tourism.neubach.example/t-1",
                )
            ],
            fetched_at=T0,
        ),
        source=tourism,
    )
    all_sources = {"parish": parish, "tourism": tourism}
    assert match_instance(db, instance=cfg, sources=all_sources, as_of=T0).joins_created == 1

    joined_map = get_joined_events(db, sources=all_sources)
    occ_places = get_occurrence_places(db, zone="Europe/Berlin")

    p1_pub = compute_public_id("parish", "p-1")
    t1_pub = compute_public_id("tourism", "t-1")
    assert [ref.public_id for ref in joined_map[p1_pub]] == [t1_pub]
    assert any(op.not_found and op.printed_text == "Unbekannter Steg" for op in occ_places.values())
    assert any(not op.not_found and op.place_id is not None for op in occ_places.values())

    with db.cursor() as cur:
        ev_rows = cur.execute(
            "SELECT e.id, e.public_id, e.title, e.summary, e.category, e.origin, "
            "e.read_by_model, e.council_meeting, e.corrected, e.licence, e.updated_at, "
            "e.joined_into, sr.source_id, sr.url "
            "FROM termine.event e "
            "JOIN termine.event_record er ON er.event_id = e.id AND er.leads = 1 "
            "JOIN termine.source_record sr ON sr.id = er.record_id "
            "ORDER BY e.id"
        ).fetchall()
        occ_rows = cur.execute(
            "SELECT id, event_id, original_starts_on, original_start_time, starts_on, "
            "starts_at, ends_at, ends_on, status, changed_at, changed_from "
            "FROM termine.occurrence ORDER BY id"
        ).fetchall()
        place_rows = cur.execute(
            "SELECT p.id, p.name, p.address, p.outside, a.key "
            "FROM termine.place p LEFT JOIN core.area a ON a.id = p.area_id"
        ).fetchall()

    raw_events = [
        RawEventRow(
            int(r[0]),
            r[1],
            str(r[2]),
            r[3],
            str(r[4]),
            None,
            str(r[5]),
            bool(r[6]),
            r[7],
            tuple(r[8] or ()),
            r[9],
            r[10],
            int(r[11]) if r[11] is not None else None,
            str(r[12]),
            r[13],
        )
        for r in ev_rows
    ]
    raw_occs: dict[int, list[RawOccurrenceRow]] = {}
    for r in occ_rows:
        raw_occs.setdefault(int(r[1]), []).append(
            RawOccurrenceRow(
                int(r[0]), int(r[1]), r[2], r[3], r[4], r[5], r[6], r[7], str(r[8]), r[9], r[10]
            )
        )
    places_by_id = {
        int(r[0]): RawPlaceInfo(
            int(r[0]),
            str(r[1]),
            r[2],
            str(r[4]).rsplit(":", 1)[-1] if r[4] is not None else None,
            bool(r[3]),
            None,
            None,
        )
        for r in place_rows
    }

    comp = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources=all_sources,
        feeds_catalog=feeds_cat,
        events=raw_events,
        occurrences_by_event=raw_occs,
        places_by_id=places_by_id,
        occurrence_places=occ_places,
        joined_by_leader_pub=joined_map,
        last_good_by_source={"parish": T0, "tourism": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(comp, label="2026-12-26.1", released_at=T0, release_id=1)
    bundle = build_published_files(pub, dtstamp=T0, as_of=T0)

    dates_doc = json.loads(bundle.files["api/v1/dates.json"].decode("utf-8"))
    assert len(dates_doc["dates"]) == 3
    assert dates_doc["redirects"] == [{"from": str(t1_pub), "to": str(p1_pub)}]
    by_day = {row["starts_on"]: row for row in dates_doc["dates"]}
    assert by_day["2027-04-04"]["place"]["name"] == "St.-Marien-Kirche"
    assert by_day["2027-04-04"]["place"]["village"] == "altbach"
    assert "altbach" in by_day["2027-04-04"]["feeds"]
    assert by_day["2027-04-04"]["further_sources"] == [
        {
            "id": "tourism",
            "name": "Tourismus Neubach",
            "url": "https://tourism.neubach.example/t-1",
        }
    ]
    assert by_day["2027-04-05"]["place"]["name"] == "St.-Marien-Kirche"
    assert "altbach" in by_day["2027-04-05"]["feeds"]
    assert by_day["2027-04-12"]["place"] == {
        "name": "Unbekannter Steg",
        "address": None,
        "village": None,
        "outside": False,
        "lat": None,
        "lon": None,
    }
    assert "altbach" not in by_day["2027-04-12"]["feeds"]
    assert f"termin/{t1_pub}.ics" in bundle.files
