"""Regression tests reproducing findings from review_2.md."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from malenter.instance import load_instance
from malenter.register import load_instance_datasets
from termine._release_compute import RawEventRow, RawOccurrenceRow, compute_published_rows
from termine.catalog import load_optional_categories, validate_source_categories
from termine.feeds import load_feeds, validate_feeds_against_instance
from termine.publish import build_published_files
from termine.sources import load_all_calendar_sources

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

pytestmark = pytest.mark.unit

TERMINE_TESTS_ROOT = Path(__file__).resolve().parents[1]
SYSTEM_TESTS_DIR = TERMINE_TESTS_ROOT / "system"


def test_termine_system_tests_collect_cleanly_and_publish_fixture_validates(
    tmp_path: Path,
) -> None:
    """H1: every system test in packages/termine/tests/system must import and collect cleanly."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", str(SYSTEM_TESTS_DIR)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"System test collection failed:\n{proc.stdout}\n{proc.stderr}"

    # Also verify the synthetic instance created by test_termine_publish_db passes full validation.
    mod_path = SYSTEM_TESTS_DIR / "test_termine_publish_db.py"
    spec = importlib.util.spec_from_file_location("_termine_publish_db_check", mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    inst_dir = mod._write_neubach_instance(tmp_path)
    instance = load_instance(inst_dir)
    datasets = load_instance_datasets(inst_dir)
    assert any(ds.id == "termine" for ds in datasets)
    sources = load_all_calendar_sources(inst_dir)
    categories = load_optional_categories(inst_dir)
    validate_source_categories(sources, categories)
    feeds = load_feeds(inst_dir)
    validate_feeds_against_instance(
        feeds, instance=instance, categories=categories, sources=sources
    )


def test_rss_only_includes_moved_sibling_not_untouched_series_dates(tmp_path: Path) -> None:
    """M1: moving one date of a series must not put untouched sibling dates into RSS."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_id = uuid.UUID("71000000-0000-5000-8000-000000000001")
    t_old = T0 - timedelta(days=90)
    t_change = T0 - timedelta(days=1)

    ev_old = RawEventRow(
        1,
        pub_id,
        "Chorprobe",
        None,
        "vereine",
        None,
        "feed",
        False,
        None,
        (),
        None,
        t_old,
        None,
        "club",
        "https://club.neubach.example/chor",
    )
    days = [date(2027, 2, 1), date(2027, 2, 8), date(2027, 2, 15), date(2027, 2, 22)]
    occs_r1 = [
        RawOccurrenceRow(
            10 + i,
            1,
            d,
            time(19, 0),
            d,
            datetime(d.year, d.month, d.day, 19, 0, tzinfo=BERLIN),
            None,
            None,
            "confirmed",
            None,
            None,
        )
        for i, d in enumerate(days)
    ]

    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=t_old,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev_old],
        occurrences_by_event={1: occs_r1},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": t_old},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub1 = computed_to_published(comp1, label="2026-09-27.1", released_at=t_old, release_id=1)

    # Release 2: loader bumped ev.updated_at because occurrence #2 (2027-02-08) moved to 20:00.
    ev_r2 = RawEventRow(
        1,
        pub_id,
        "Chorprobe",
        None,
        "vereine",
        None,
        "feed",
        False,
        None,
        (),
        None,
        t_change,
        None,
        "club",
        "https://club.neubach.example/chor",
    )
    occs_r2 = [
        occs_r1[0],
        RawOccurrenceRow(
            11,
            1,
            days[1],
            time(19, 0),
            days[1],
            datetime(2027, 2, 8, 20, 0, tzinfo=BERLIN),
            None,
            None,
            "confirmed",
            t_change,
            {"starts_at": "2027-02-08T19:00:00+01:00"},
        ),
        occs_r1[2],
        occs_r1[3],
    ]
    p_dates, p_tombs, max_seq, f_hist = _extract_prior_state([pub1])
    comp2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev_r2],
        occurrences_by_event={1: occs_r2},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": T0},
        prior_dates=p_dates,
        prior_tombstones=p_tombs,
        prior_max_sequence=max_seq,
        prior_feeds_history=f_hist,
    )
    pub2 = computed_to_published(comp2, label="2026-12-26.1", released_at=T0, release_id=2)
    bundle2 = build_published_files(pub2, dtstamp=T0, as_of=T0)

    rss_items = ET.fromstring(bundle2.files["abo/vereine.xml"]).findall("./channel/item")
    assert len(rss_items) == 1, f"RSS lists {len(rss_items)} items for one moved date"
    assert "2027-02-08" in (rss_items[0].findtext("title") or "")

    # Untouched siblings must keep their old updated_at in dates.json.
    dates_by_day = {
        d["starts_on"]: d["updated_at"]
        for d in json.loads(bundle2.files["api/v1/dates.json"])["dates"]
    }
    assert dates_by_day["2027-02-01"].startswith("2026-09-27")
    assert dates_by_day["2027-02-08"].startswith("2026-12-25")


def test_rss_only_includes_newly_unfolded_date_not_existing_series_dates(tmp_path: Path) -> None:
    """M1: unfolding a new occurrence at the horizon must emit only the new date in RSS."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_id = uuid.UUID("71000000-0000-5000-8000-000000000002")
    t_old = T0 - timedelta(days=90)

    ev_old = RawEventRow(
        1,
        pub_id,
        "Lauftreff",
        None,
        "vereine",
        None,
        "feed",
        False,
        None,
        (),
        None,
        t_old,
        None,
        "club",
        "https://club.neubach.example/lauf",
    )
    days = [date(2027, 2, 1), date(2027, 2, 8), date(2027, 2, 15), date(2027, 2, 22)]
    occs_r1 = [
        RawOccurrenceRow(
            20 + i,
            1,
            d,
            time(18, 0),
            d,
            datetime(d.year, d.month, d.day, 18, 0, tzinfo=BERLIN),
            None,
            None,
            "confirmed",
            None,
            None,
        )
        for i, d in enumerate(days)
    ]
    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=t_old,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev_old],
        occurrences_by_event={1: occs_r1},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": t_old},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub1 = computed_to_published(comp1, label="2026-09-27.1", released_at=t_old, release_id=1)

    # Release 2: a 5th date unfolds (2027-03-01), bumping ev.updated_at to T0.
    ev_r2 = RawEventRow(
        1,
        pub_id,
        "Lauftreff",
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
        "https://club.neubach.example/lauf",
    )
    occ_new = RawOccurrenceRow(
        24,
        1,
        date(2027, 3, 1),
        time(18, 0),
        date(2027, 3, 1),
        datetime(2027, 3, 1, 18, 0, tzinfo=BERLIN),
        None,
        None,
        "confirmed",
        None,
        None,
    )
    p_dates, p_tombs, max_seq, f_hist = _extract_prior_state([pub1])
    comp2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev_r2],
        occurrences_by_event={1: [*occs_r1, occ_new]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": T0},
        prior_dates=p_dates,
        prior_tombstones=p_tombs,
        prior_max_sequence=max_seq,
        prior_feeds_history=f_hist,
    )
    pub2 = computed_to_published(comp2, label="2026-12-26.1", released_at=T0, release_id=2)
    bundle2 = build_published_files(pub2, dtstamp=T0, as_of=T0)

    rss_items = ET.fromstring(bundle2.files["abo/vereine.xml"]).findall("./channel/item")
    assert len(rss_items) == 1, f"RSS lists {len(rss_items)} items for one newly unfolded date"
    assert "2027-03-01" in (rss_items[0].findtext("title") or "")


def test_rss_first_release_excludes_untouched_siblings_when_first_seen_is_old(
    tmp_path: Path,
) -> None:
    """M1: on a first release, a series read 90d ago with 1 moved date emits only that 1 date in RSS."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_id = uuid.UUID("71000000-0000-5000-8000-000000000003")
    t_old = T0 - timedelta(days=90)
    t_change = T0 - timedelta(days=1)

    ev = RawEventRow(
        1,
        pub_id,
        "Orchesterprobe",
        None,
        "vereine",
        None,
        "feed",
        False,
        None,
        (),
        None,
        t_change,
        None,
        "club",
        "https://club.neubach.example/orchester",
        first_seen_at=t_old,
    )
    days = [date(2027, 2, 1), date(2027, 2, 8), date(2027, 2, 15), date(2027, 2, 22)]
    occs = [
        RawOccurrenceRow(
            30 + i,
            1,
            d,
            time(19, 0),
            d,
            datetime(d.year, d.month, d.day, 20 if i == 1 else 19, 0, tzinfo=BERLIN),
            None,
            None,
            "confirmed",
            t_change if i == 1 else None,
            {"starts_at": "2027-02-08T19:00:00+01:00"} if i == 1 else None,
        )
        for i, d in enumerate(days)
    ]
    comp = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: occs},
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
    bundle = build_published_files(pub, dtstamp=T0, as_of=T0)
    rss_items = ET.fromstring(bundle.files["abo/vereine.xml"]).findall("./channel/item")
    assert len(rss_items) == 1
    assert "2027-02-08" in (rss_items[0].findtext("title") or "")
