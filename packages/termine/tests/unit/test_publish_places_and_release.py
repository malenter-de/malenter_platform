"""Unit tests for places via get_occurrence_places, [release] gating, and verification abort."""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from termine._match_views import OccurrencePlace
from termine._release_compute import (
    RawEventRow,
    RawOccurrenceRow,
    RawPlaceInfo,
    compute_published_rows,
)
from termine.ics_verify import IcsVerificationError, parse_with_icalendar
from termine.publish import build_published_files, publish_release
from termine.release import TermineReleaseResult, format_release_summary, render_license_text
from termine.upload import LocalFolderUploader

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


def test_series_places_from_get_occurrence_places_known_and_not_found(tmp_path: Path) -> None:
    """Req 11: series with one date at another known venue and one at an unknown (not_found) venue."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    club = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    ev_pub = uuid.UUID("44444444-4444-5000-8000-000000000004")

    ev = RawEventRow(
        1,
        ev_pub,
        "Chortreffen",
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
        "https://club.neubach.example/chor",
    )
    occs = {
        1: [
            RawOccurrenceRow(
                201,
                1,
                date(2027, 3, 1),
                time(19, 0),
                date(2027, 3, 1),
                datetime(2027, 3, 1, 19, 0, tzinfo=BERLIN),
                None,
                None,
                "confirmed",
                None,
                None,
            ),
            RawOccurrenceRow(
                202,
                1,
                date(2027, 3, 8),
                time(19, 0),
                date(2027, 3, 8),
                datetime(2027, 3, 8, 19, 0, tzinfo=BERLIN),
                None,
                None,
                "confirmed",
                None,
                None,
            ),
            RawOccurrenceRow(
                203,
                1,
                date(2027, 3, 15),
                time(19, 0),
                date(2027, 3, 15),
                datetime(2027, 3, 15, 19, 0, tzinfo=BERLIN),
                None,
                None,
                "confirmed",
                None,
                None,
            ),
        ]
    }
    places = {
        1: RawPlaceInfo(
            1,
            "Bürgerhaus Altbach",
            "Dorfstr. 1",
            "altbach",
            False,
            Decimal("54.170000"),
            Decimal("10.550000"),
        ),
        2: RawPlaceInfo(
            2,
            "Hafenhalle Nordsee",
            "Kai 4",
            "nordsee",
            False,
            Decimal("54.190000"),
            Decimal("10.580000"),
        ),
    }
    occ_places = {
        201: OccurrencePlace(201, 1, 1, "Bürgerhaus Altbach", False),
        202: OccurrencePlace(202, 1, 2, "Hafenhalle Nordsee", False),
        203: OccurrencePlace(203, 1, None, "Sonderort Scheune am Wald", True),
    }

    computed = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": club},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event=occs,
        places_by_id=places,
        occurrence_places=occ_places,
        joined_by_leader_pub={ev_pub: ()},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(computed, label="2026-12-26.1", released_at=T0)
    bundle = build_published_files(pub, dtstamp=T0, as_of=T0)
    dates_json = json.loads(bundle.files["api/v1/dates.json"])["dates"]
    by_day = {d["starts_on"]: d for d in dates_json}

    assert by_day["2027-03-01"]["place"] == {
        "name": "Bürgerhaus Altbach",
        "address": "Dorfstr. 1",
        "village": "altbach",
        "outside": False,
        "lat": 54.17,
        "lon": 10.55,
    }
    assert "altbach" in by_day["2027-03-01"]["feeds"]

    assert by_day["2027-03-08"]["place"] == {
        "name": "Hafenhalle Nordsee",
        "address": "Kai 4",
        "village": "nordsee",
        "outside": False,
        "lat": 54.19,
        "lon": 10.58,
    }
    assert "nordsee" in by_day["2027-03-08"]["feeds"]
    assert "altbach" not in by_day["2027-03-08"]["feeds"]

    # Date 3: not_found -> printed text ONLY, no address, no village, no GEO, no village feed.
    assert by_day["2027-03-15"]["place"] == {
        "name": "Sonderort Scheune am Wald",
        "address": None,
        "village": None,
        "outside": False,
        "lat": None,
        "lon": None,
    }
    assert "altbach" not in by_day["2027-03-15"]["feeds"]
    assert "nordsee" not in by_day["2027-03-15"]["feeds"]

    ev_ics_text = bundle.files[f"termin/{ev_pub}.ics"].decode("utf-8")
    blocks = ev_ics_text.split("BEGIN:VEVENT\r\n")[1:]
    assert len(blocks) == 3
    block_d3 = next(b for b in blocks if "20270315T190000" in b)
    assert "LOCATION:Sonderort Scheune am Wald\r\n" in block_d3
    assert "GEO:" not in block_d3
    assert "Bürgerhaus Altbach" not in block_d3


@pytest.mark.parametrize(
    ("rank", "skip_titles", "expected"),
    [
        # The organiser's or an authority's own calendar: a club's outing is a date of its own.
        (1, (), ["2027-01-16", "2027-01-23", "2027-01-30"]),
        (2, (), ["2027-01-16", "2027-01-23", "2027-01-30"]),
        # A tourist office or a collector lists what others do elsewhere.
        (3, (), ["2027-01-16"]),
        (4, (), ["2027-01-16"]),
        # A title left out by the operator goes at once, never as a cancelled date.
        (1, ("WERKSTATT  in Fernau",), ["2027-01-16", "2027-01-23"]),
    ],
)
def test_dates_outside_the_municipality(
    tmp_path: Path, rank: int, skip_titles: tuple[str, ...], expected: list[str]
) -> None:
    """Who holds a date decides whether one outside the municipality is published."""
    club = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    club = replace(club, rank=rank, quirks=replace(club.quirks, skip_titles=skip_titles))

    titles = {1: "Ausflug", 2: "Werkstatt in Fernau"}

    def event(number: int) -> RawEventRow:
        public_id = uuid.UUID(f"44444444-4444-5000-8000-0000000001{number:02d}")
        address = f"https://club.neubach.example/{number}"
        return RawEventRow(
            number, public_id, titles[number], None, "vereine", None, "feed", False, None, (), None,
            T0, None, "club", address,
        )  # fmt: skip

    def occurrence(number: int, event_id: int, day: date) -> RawOccurrenceRow:
        start = datetime(day.year, day.month, day.day, 10, 0, tzinfo=BERLIN)
        return RawOccurrenceRow(
            number, event_id, day, time(10, 0), day, start, None, None, "confirmed", None, None
        )

    events = [event(1), event(2)]
    computed = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": club},
        feeds_catalog=make_test_feeds_catalog(tmp_path),
        events=events,
        occurrences_by_event={
            1: [occurrence(301, 1, date(2027, 1, 16)), occurrence(302, 1, date(2027, 1, 23))],
            2: [occurrence(303, 2, date(2027, 1, 30))],
        },
        places_by_id={
            1: RawPlaceInfo(1, "Bürgerhaus Altbach", "Dorfstr. 1", "altbach", False, None, None),
            2: RawPlaceInfo(2, "Gemeindehaus Fernau", "Kai 4, Fernau", None, True, None, None),
        },
        occurrence_places={
            301: OccurrencePlace(301, 1, 1, "Bürgerhaus Altbach", False),
            302: OccurrencePlace(302, 1, 2, "Gemeindehaus Fernau", False),
            303: OccurrencePlace(303, 2, 2, "Gemeindehaus Fernau", False),
        },
        joined_by_leader_pub={},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(computed, label="2026-12-26.1", released_at=T0)
    files = build_published_files(pub, dtstamp=T0, as_of=T0).files
    dates = json.loads(files["api/v1/dates.json"])["dates"]
    assert [d["starts_on"] for d in dates] == expected
    assert [d["place"]["outside"] for d in dates] == [day != "2027-01-16" for day in expected]
    assert (f"termin/{events[1].public_id}.ics" in files) is ("2027-01-30" in expected)
    assert all(b"CANCELLED" not in content for content in files.values())
    sources = json.loads(files["api/v1/sources.json"])["sources"]
    assert [s["ahead"] for s in sources if s["id"] == "club"] == [len(expected)]


def test_release_gating_excludes_unreleased_and_retraction_removes_rows_and_files(
    tmp_path: Path,
) -> None:
    """Req 12: unreleased sources never reach published/files/counts; retracting removes them."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src_ok = make_test_source(
        "ok_src", "Freigegebener Verein", released=True, default_category="vereine"
    )
    pub_ok = uuid.UUID("55555555-5555-5000-8000-000000000005")
    pub_draft = uuid.UUID("66666666-6666-5000-8000-000000000006")
    events = [
        RawEventRow(
            1,
            pub_ok,
            "Vereinsfest",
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
            "ok_src",
            "https://ok.neubach.example/1",
        ),
        RawEventRow(
            2,
            pub_draft,
            "Geheimes Treffen",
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
            "draft_src",
            "https://draft.neubach.example/2",
        ),
    ]
    occs = {
        1: [
            RawOccurrenceRow(
                301,
                1,
                date(2027, 4, 1),
                time(17, 0),
                date(2027, 4, 1),
                datetime(2027, 4, 1, 17, 0, tzinfo=BERLIN),
                None,
                None,
                "confirmed",
                None,
                None,
            )
        ],
        2: [
            RawOccurrenceRow(
                302,
                2,
                date(2027, 4, 2),
                time(17, 0),
                date(2027, 4, 2),
                datetime(2027, 4, 2, 17, 0, tzinfo=BERLIN),
                None,
                None,
                "confirmed",
                None,
                None,
            )
        ],
    }

    webroot = tmp_path / "webroot"
    state_path = tmp_path / "state.json"
    uploader = LocalFolderUploader(webroot)

    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"ok_src": src_ok},
        feeds_catalog=feeds_cat,
        events=events,
        occurrences_by_event=occs,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={},
        last_good_by_source={"ok_src": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub1 = computed_to_published(comp1, label="2026-12-26.1", released_at=T0)
    assert len(pub1.dates) == 1
    assert len(pub1.sources) == 1
    assert pub1.sources[0].source_id == "ok_src"
    assert next(f for f in pub1.feeds if f.slug == "vereine").ahead == 1

    _bundle1, rep1 = publish_release(pub1, uploader, dtstamp=T0, as_of=T0, state_path=state_path)
    assert (webroot / f"termin/{pub_ok}.ics").is_file()
    assert not (webroot / f"termin/{pub_draft}.ics").exists()
    assert "draft_src" not in (webroot / "api/v1/sources.json").read_text(encoding="utf-8")
    assert "Geheimes Treffen" not in (webroot / "api/v1/dates.json").read_text(encoding="utf-8")
    assert len(rep1.uploaded) > 0

    comp2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0 + timedelta(hours=1),
        zone="Europe/Berlin",
        released_sources={},
        feeds_catalog=feeds_cat,
        events=events,
        occurrences_by_event=occs,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={},
        last_good_by_source={},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub2 = computed_to_published(
        comp2, label="2026-12-26.2", released_at=T0 + timedelta(hours=1), release_id=2
    )
    assert pub2.dates == ()
    assert pub2.sources == ()
    assert all(f.ahead == 0 for f in pub2.feeds)

    _bundle2, rep2 = publish_release(
        pub2,
        uploader,
        dtstamp=T0 + timedelta(hours=1),
        as_of=T0 + timedelta(hours=1),
        state_path=state_path,
    )
    assert f"termin/{pub_ok}.ics" in rep2.deleted
    assert not (webroot / f"termin/{pub_ok}.ics").exists()
    assert json.loads((webroot / "api/v1/dates.json").read_text(encoding="utf-8"))["dates"] == []
    assert (
        json.loads((webroot / "api/v1/sources.json").read_text(encoding="utf-8"))["sources"] == []
    )
    assert parse_with_icalendar((webroot / "abo/alles.ics").read_bytes()) == []


def test_verification_failure_prevents_any_file_from_being_uploaded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Req 5: one .ics verification failure aborts before a single file reaches the upload target."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = make_test_source("ok_src", "Verein", released=True, default_category="vereine")
    pub_id = uuid.UUID("77777777-7777-5000-8000-000000000007")
    comp = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"ok_src": src},
        feeds_catalog=feeds_cat,
        events=[
            RawEventRow(
                1,
                pub_id,
                "Treffen",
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
                "ok_src",
                "https://ok.neubach.example/1",
            )
        ],
        occurrences_by_event={
            1: [
                RawOccurrenceRow(
                    401,
                    1,
                    date(2027, 4, 1),
                    time(17, 0),
                    date(2027, 4, 1),
                    datetime(2027, 4, 1, 17, 0, tzinfo=BERLIN),
                    None,
                    None,
                    "confirmed",
                    None,
                    None,
                )
            ]
        },
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={},
        last_good_by_source={"ok_src": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(comp, label="2026-12-26.1", released_at=T0)
    webroot = tmp_path / "webroot"
    uploader = LocalFolderUploader(webroot)

    from termine import publish as publish_mod

    orig_verify = publish_mod.verify_ics_bytes

    def _fail_on_event_ics(ics_bytes: bytes, expected: Any, *, zone: str, path_label: str) -> None:
        if path_label.startswith("termin/"):
            msg = f"{path_label}: injected second-parser mismatch"
            raise IcsVerificationError(msg)
        orig_verify(ics_bytes, expected, zone=zone, path_label=path_label)

    monkeypatch.setattr(publish_mod, "verify_ics_bytes", _fail_on_event_ics)

    with pytest.raises(IcsVerificationError, match="injected second-parser mismatch"):
        publish_release(pub, uploader, dtstamp=T0, as_of=T0)

    assert not webroot.exists()


def test_license_text_and_release_summary_helpers() -> None:
    """Release LICENSE.txt notes per-row licences and release summary formats cleanly."""
    src_sa = make_test_source("sa_src", "Freie Fotos Neubach", licence="CC-BY-SA-4.0")
    lic_text = render_license_text(
        label="2026-12-26.1",
        licence="CC-BY-4.0",
        area_name="Neubach",
        ars=ARS,
        sources=(src_sa,),
        project_name="Neubach Offen",
        files=("dates.csv", "feeds.csv"),
    )
    assert "Freie Fotos Neubach" in lic_text
    assert "CC-BY-SA-4.0" in lic_text
    assert "not relicensed" in lic_text

    res = TermineReleaseResult(
        release_id=7,
        label="2026-12-26.1",
        released_at=T0,
        released_by="Tester",
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Neubach",
        dates=12,
        feeds=4,
        sources=2,
        redirects=1,
        tombstones=1,
        note=None,
        out_dir=Path("/tmp/out"),
    )
    summary = format_release_summary(res)
    assert "release 2026-12-26.1 (id 7): 12 date(s), 4 feed(s), 2 source(s)" in summary
    assert "1 redirect(s), 1 tombstone(s)" in summary
