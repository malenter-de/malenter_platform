"""Offline unit tests killing every surviving M1 mutant from review_3.md."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import icalendar
import pytest

from termine import cli
from termine._match_views import JoinedEventRef
from termine._release_compute import (
    ComputedReleaseRows,
    RawEventRow,
    RawOccurrenceRow,
    compute_published_rows,
)
from termine.feeds import FeedsCatalog, load_feeds_file
from termine.ics_verify import parse_with_icalendar
from termine.publish import build_published_files

from .test_publish_joins import (
    ARS,
    BERLIN,
    PORTAL_SITE,
    T0,
    _extract_prior_state,
    computed_to_published,
    make_test_feeds_catalog,
    make_test_source,
)
from .test_review1_fixes import _FakePublishedConnection

pytestmark = pytest.mark.unit


def _ev(
    ev_id: int,
    pub_id: uuid.UUID,
    title: str,
    *,
    source_id: str,
    category: str = "veranstaltungen",
    licence: str | None = None,
    joined_into: int | None = None,
    council_meeting: str | None = None,
    source_url: str | None = None,
) -> RawEventRow:
    return RawEventRow(
        ev_id,
        pub_id,
        title,
        None,
        category,
        None,
        "feed",
        False,
        council_meeting,
        (),
        licence,
        T0,
        joined_into,
        source_id,
        source_url or f"https://{source_id}.neubach.example/{ev_id}",
    )


def _occ(occ_id: int, ev_id: int, day: date, hour: int = 18) -> RawOccurrenceRow:
    return RawOccurrenceRow(
        occ_id,
        ev_id,
        day,
        time(hour, 0),
        day,
        datetime(day.year, day.month, day.day, hour, 0, tzinfo=BERLIN),
        None,
        None,
        "confirmed",
        None,
        None,
    )


def _compute(
    *,
    feeds_cat: FeedsCatalog,
    sources: dict[str, Any],
    events: list[RawEventRow],
    occs: dict[int, list[RawOccurrenceRow]],
    joined: dict[uuid.UUID, tuple[JoinedEventRef, ...]] | None = None,
    as_of: datetime = T0,
    prior: tuple[Any, Any, Any, Any] | None = None,
) -> ComputedReleaseRows:
    p_dates, p_tombs, max_seq, f_hist = prior or ({}, {}, {}, {})
    return compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=as_of,
        zone="Europe/Berlin",
        released_sources=sources,
        feeds_catalog=feeds_cat,
        events=events,
        occurrences_by_event=occs,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub=joined or {},
        last_good_by_source=dict.fromkeys(sources, as_of),
        prior_dates=p_dates,
        prior_tombstones=p_tombs,
        prior_max_sequence=max_seq,
        prior_feeds_history=f_hist,
    )


def test_published_rows_and_feeds_preserve_every_research_note_licence(tmp_path: Path) -> None:
    """M1 mutant p: every licence from the research note survives into dates.json and .ics."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    cases: tuple[tuple[str, str, str | None, bool], ...] = (
        ("src_sa", "CC-BY-SA-4.0", "CC-BY-SA-4.0", True),
        ("src_ncnd", "CC-BY-NC-ND-4.0", "CC-BY-NC-ND-4.0", True),
        ("src_by", "CC-BY-4.0", "CC-BY-4.0", True),
        ("src_dl", "DL-DE-BY-2.0", "DL-DE-BY-2.0", True),
        ("src_odbl", "ODbL-1.0", "ODbL-1.0", True),
        ("src_cc0", "CC0-1.0", "CC0-1.0", False),
        ("src_none", "none stated", None, False),
    )
    sources = {sid: make_test_source(sid, f"Quelle {sid}", licence=lic) for sid, lic, _, _ in cases}
    events: list[RawEventRow] = []
    occs: dict[int, list[RawOccurrenceRow]] = {}
    pub_by_sid: dict[str, uuid.UUID] = {}
    for idx, (sid, _raw_lic, _exp, _notice) in enumerate(cases, start=1):
        pub_id = uuid.UUID(f"86000000-0000-5000-8000-00000000000{idx}")
        pub_by_sid[sid] = pub_id
        events.append(_ev(idx, pub_id, f"Termin {sid}", source_id=sid))
        occs[idx] = [_occ(idx, idx, date(2027, 4, idx))]

    comp = _compute(
        feeds_cat=feeds_cat,
        sources=sources,
        events=events,
        occs=occs,
        joined=dict.fromkeys(pub_by_sid.values(), ()),
    )
    pub = computed_to_published(comp, label="2026-12-26.1", released_at=T0, release_id=1)
    bundle = build_published_files(pub, dtstamp=T0, as_of=T0)

    dates_doc = json.loads(bundle.files["api/v1/dates.json"].decode("utf-8"))
    by_pub = {row["event"]: row for row in dates_doc["dates"]}
    ics_by_uid = {ev.uid: ev for ev in parse_with_icalendar(bundle.files["abo/alles.ics"])}

    for sid, _raw_lic, exp_spdx, expect_notice in cases:
        pub_str = str(pub_by_sid[sid])
        assert by_pub[pub_str]["licence"] == exp_spdx
        desc = ics_by_uid[f"{pub_str}@kalender.neubach.example"].description
        if expect_notice:
            assert exp_spdx is not None
            assert exp_spdx in desc
        else:
            assert "Lizenz:" not in desc


def test_unreleased_joins_leak_nothing_in_either_direction(tmp_path: Path) -> None:
    """M1 mutants h & s: unreleased joined source leaks nothing; released child of unreleased leader stays published."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    parish = make_test_source("parish", "Kirchengemeinde Neubach", default_category="kirche")
    tourism = make_test_source("tourism", "Tourismus Neubach", default_category="veranstaltungen")

    pub_leader = uuid.UUID("87000000-0000-5000-8000-000000000001")
    pub_unrel_joined = uuid.UUID("87000000-0000-5000-8000-000000000002")
    pub_unrel_leader = uuid.UUID("87000000-0000-5000-8000-000000000003")
    pub_rel_child = uuid.UUID("87000000-0000-5000-8000-000000000004")

    comp = _compute(
        feeds_cat=feeds_cat,
        sources={"parish": parish, "tourism": tourism},
        events=[
            _ev(1, pub_leader, "Offener Gottesdienst", source_id="parish", category="kirche"),
            _ev(
                2,
                pub_unrel_joined,
                "Geheimer Entwurf",
                source_id="draft_a",
                joined_into=1,
                source_url="https://draft-a.neubach.example/secret-2",
            ),
            _ev(
                3,
                pub_unrel_leader,
                "Geheimer Anfuehrer",
                source_id="draft_b",
                source_url="https://draft-b.neubach.example/secret-3",
            ),
            _ev(4, pub_rel_child, "Freigegebenes Konzert", source_id="tourism", joined_into=3),
        ],
        occs={
            1: [_occ(1, 1, date(2027, 4, 10))],
            2: [_occ(2, 2, date(2027, 4, 10))],
            3: [_occ(3, 3, date(2027, 4, 11))],
            4: [_occ(4, 4, date(2027, 4, 11))],
        },
        joined={
            pub_leader: (
                JoinedEventRef(
                    2, pub_unrel_joined, "draft_a", "https://draft-a.neubach.example/secret-2"
                ),
            ),
            pub_unrel_leader: (
                JoinedEventRef(4, pub_rel_child, "tourism", "https://tourism.neubach.example/4"),
            ),
        },
    )
    pub = computed_to_published(comp, label="2026-12-26.1", released_at=T0, release_id=1)
    bundle = build_published_files(pub, dtstamp=T0, as_of=T0)

    dates_doc = json.loads(bundle.files["api/v1/dates.json"].decode("utf-8"))
    assert {row["event"] for row in dates_doc["dates"]} == {str(pub_leader), str(pub_rel_child)}
    leader_row = next(row for row in dates_doc["dates"] if row["event"] == str(pub_leader))
    assert leader_row["further_sources"] == []
    assert "redirects" not in dates_doc
    assert f"termin/{pub_rel_child}.ics" in bundle.files

    forbidden = (
        str(pub_unrel_joined),
        str(pub_unrel_leader),
        "draft_a",
        "draft_b",
        "draft-a.neubach.example",
        "draft-b.neubach.example",
        "Geheimer Entwurf",
        "Geheimer Anfuehrer",
    )
    for rel_path, raw in bundle.files.items():
        text = raw.decode("utf-8")
        for token in forbidden:
            assert token not in text, f"Unreleased token {token!r} leaked into {rel_path}"


def test_feed_window_edges_keep_minus_60d_to_plus_18m_only(tmp_path: Path) -> None:
    """M1 mutant d: only occurrences inside [as_of - 60 days, as_of + 18 months] enter feeds."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    club = make_test_source("club", "Kulturverein Neubach")
    pub_id = uuid.UUID("88000000-0000-5000-8000-000000000001")
    as_of = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    comp = _compute(
        feeds_cat=feeds_cat,
        sources={"club": club},
        events=[_ev(1, pub_id, "Fensterprobe", source_id="club")],
        occs={
            1: [
                _occ(1, 1, date(2026, 10, 26)),  # -61 days (outside)
                _occ(2, 1, date(2026, 10, 27)),  # -60 days (inside)
                _occ(3, 1, date(2028, 6, 26)),  # +18 months (inside)
                _occ(4, 1, date(2028, 6, 27)),  # +18 months + 1 day (outside)
            ]
        },
        joined={pub_id: ()},
        as_of=as_of,
    )
    pub = computed_to_published(comp, label="2026-12-26.1", released_at=as_of, release_id=1)
    bundle = build_published_files(pub, dtstamp=as_of, as_of=as_of)

    dates_doc = json.loads(bundle.files["api/v1/dates.json"].decode("utf-8"))
    assert [row["starts_on"] for row in dates_doc["dates"]] == ["2026-10-27", "2028-06-26"]
    assert len(parse_with_icalendar(bundle.files["abo/alles.ics"])) == 2


def test_joined_tombstone_expires_when_date_leaves_feed_window(tmp_path: Path) -> None:
    """M1 mutant i: a joined-event cancellation disappears once its date is older than 60 days."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    parish = make_test_source(
        "parish", "Kirchengemeinde Neubach", default_category="kirche", feeds=("alles", "kirche")
    )
    tourism = make_test_source(
        "tourism",
        "Tourismus Neubach",
        default_category="veranstaltungen",
        feeds=("alles", "veranstaltungen"),
    )
    pub_p = uuid.UUID("89000000-0000-5000-8000-000000000001")
    pub_t = uuid.UUID("89000000-0000-5000-8000-000000000002")
    day = date(2026, 12, 30)

    ev_p = _ev(1, pub_p, "Neujahrskonzert", source_id="parish", category="kirche")
    ev_t_solo = _ev(2, pub_t, "Neujahrskonzert!", source_id="tourism")
    ev_t_joined = _ev(2, pub_t, "Neujahrskonzert!", source_id="tourism", joined_into=1)
    occs = {1: [_occ(1, 1, day)], 2: [_occ(2, 2, day)]}
    sources = {"parish": parish, "tourism": tourism}
    joined_ref = {
        pub_p: (JoinedEventRef(2, pub_t, "tourism", "https://tourism.neubach.example/2"),)
    }

    pub1 = computed_to_published(
        _compute(
            feeds_cat=feeds_cat,
            sources=sources,
            events=[ev_p, ev_t_solo],
            occs=occs,
            joined={pub_p: (), pub_t: ()},
        ),
        label="2026-12-26.1",
        released_at=T0,
        release_id=1,
    )
    t1 = T0 + timedelta(hours=1)
    pub2 = computed_to_published(
        _compute(
            feeds_cat=feeds_cat,
            sources=sources,
            events=[ev_p, ev_t_joined],
            occs=occs,
            joined=joined_ref,
            as_of=t1,
            prior=_extract_prior_state([pub1]),
        ),
        label="2026-12-26.2",
        released_at=t1,
        release_id=2,
    )
    assert len(pub2.tombstones) == 1

    # Advance clock to 61 days after 2026-12-30 (2027-03-01): tombstone leaves window.
    t_expired = datetime(2027, 3, 1, 10, 0, tzinfo=UTC)
    pub3 = computed_to_published(
        _compute(
            feeds_cat=feeds_cat,
            sources=sources,
            events=[ev_p, ev_t_joined],
            occs=occs,
            joined=joined_ref,
            as_of=t_expired,
            prior=_extract_prior_state([pub1, pub2]),
        ),
        label="2027-03-01.1",
        released_at=t_expired,
        release_id=3,
    )
    assert pub3.tombstones == ()
    bundle3 = build_published_files(pub3, dtstamp=t_expired, as_of=t_expired)
    assert parse_with_icalendar(bundle3.files["abo/veranstaltungen.ics"]) == []


def test_cli_publish_deletes_removed_feed_and_removed_redirect_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M1 mutants e & f: removing a feed and a redirect deletes abo/<feed>.{ics,xml} and termin/<joined>.ics."""
    v1_path = tmp_path / "feeds_v1.toml"
    v1_path.write_text(
        '[[feed]]\nslug = "alles"\ngroup = "all"\n'
        'title = { de = "Alles", en = "All" }\ndescription = { de = "A", en = "A" }\n\n'
        '[[feed]]\nslug = "sonder"\ngroup = "topic"\n'
        'title = { de = "Sonder", en = "Special" }\ndescription = { de = "S", en = "S" }\n'
        'categories = ["veranstaltungen"]\n',
        encoding="utf-8",
    )
    v2_path = tmp_path / "feeds_v2.toml"
    v2_path.write_text(
        '[[feed]]\nslug = "alles"\ngroup = "all"\n'
        'title = { de = "Alles", en = "All" }\ndescription = { de = "A", en = "A" }\n',
        encoding="utf-8",
    )
    parish = make_test_source("parish", "Kirchengemeinde", feeds=("alles",))
    tourism = make_test_source("tourism", "Tourismus", feeds=("alles", "sonder"))
    pub_leader = uuid.UUID("8a000000-0000-5000-8000-000000000001")
    pub_joined = uuid.UUID("8a000000-0000-5000-8000-000000000002")
    ev_l = _ev(1, pub_leader, "Markt", source_id="parish")
    ev_j = _ev(2, pub_joined, "Markt!", source_id="tourism", joined_into=1)
    occs = {1: [_occ(1, 1, date(2027, 4, 15))], 2: [_occ(2, 2, date(2027, 4, 15))]}

    comp1 = _compute(
        feeds_cat=load_feeds_file(v1_path),
        sources={"parish": parish, "tourism": tourism},
        events=[ev_l, ev_j],
        occs=occs,
        joined={
            pub_leader: (
                JoinedEventRef(2, pub_joined, "tourism", "https://tourism.neubach.example/2"),
            )
        },
    )
    comp2 = _compute(
        feeds_cat=load_feeds_file(v2_path),
        sources={"parish": parish},
        events=[ev_l],
        occs={1: occs[1]},
        joined={pub_leader: ()},
        as_of=T0 + timedelta(hours=1),
    )

    releases: list[tuple[int, str, datetime, str, ComputedReleaseRows]] = [
        (1, "2026-12-26.1", T0, ARS, comp1)
    ]
    monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://fake/test")
    monkeypatch.setattr(cli.db, "psycopg_url", lambda url: url)
    monkeypatch.setattr(cli.psycopg, "connect", lambda _url: _FakePublishedConnection(releases))

    webroot = tmp_path / "webroot"
    assert cli.main(["publish", "--out", str(webroot), "--as-of", T0.isoformat()]) == 0
    assert (webroot / "abo/sonder.ics").is_file()
    assert (webroot / "abo/sonder.xml").is_file()
    assert (webroot / f"termin/{pub_joined}.ics").is_file()

    releases.append((2, "2026-12-26.2", T0 + timedelta(hours=1), ARS, comp2))
    assert (
        cli.main(
            ["publish", "--out", str(webroot), "--as-of", (T0 + timedelta(hours=1)).isoformat()]
        )
        == 0
    )
    assert not (webroot / "abo/sonder.ics").exists()
    assert not (webroot / "abo/sonder.xml").exists()
    assert not (webroot / f"termin/{pub_joined}.ics").exists()
    assert (webroot / f"termin/{pub_leader}.ics").is_file()


def test_council_meeting_ics_url_uses_source_url_while_regular_uses_portal(tmp_path: Path) -> None:
    """M1 mutant t: council meeting URL in .ics is source_url; regular event URL is portal page."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    ris = make_test_source("ris", "Ratsinformationssystem", default_category="sitzungen")
    club = make_test_source("club", "Kulturverein", default_category="veranstaltungen")
    pub_council = uuid.UUID("8b000000-0000-5000-8000-000000000001")
    pub_regular = uuid.UUID("8b000000-0000-5000-8000-000000000002")
    ris_url = "https://ris.neubach.example/si0057.asp?__ksinr=42"

    comp = _compute(
        feeds_cat=feeds_cat,
        sources={"ris": ris, "club": club},
        events=[
            _ev(
                1,
                pub_council,
                "Gemeindevertretung",
                source_id="ris",
                category="sitzungen",
                council_meeting="ALLRIS-42",
                source_url=ris_url,
            ),
            _ev(2, pub_regular, "Dorffest", source_id="club"),
        ],
        occs={1: [_occ(1, 1, date(2027, 4, 20))], 2: [_occ(2, 2, date(2027, 4, 21))]},
        joined={pub_council: (), pub_regular: ()},
    )
    pub = computed_to_published(comp, label="2026-12-26.1", released_at=T0, release_id=1)
    bundle = build_published_files(pub, dtstamp=T0, as_of=T0)

    cal = icalendar.Calendar.from_ical(bundle.files["abo/alles.ics"])
    url_by_uid = {str(comp.get("UID")): str(comp.get("URL")) for comp in cal.walk("VEVENT")}
    assert url_by_uid[f"{pub_council}@kalender.neubach.example"] == ris_url
    assert (
        url_by_uid[f"{pub_regular}@kalender.neubach.example"]
        == f"{PORTAL_SITE}/termin/{pub_regular}/"
    )
