"""A round releases once for regular-flag changes (and pre-regular rows) and then rests."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from event_feeds import reading_to_json
from termine.config import FetchSettings
from termine.round import run_round

from .._round_fixtures import FakeReleaseStore, write_round_instance

pytestmark = pytest.mark.unit

SITE = "https://kalender.neubach.example"
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)


def _setup_round(tmp_path: Path) -> tuple[Path, Path, str]:
    address = "https://parish.neubach.example/cal.ics"
    instance = write_round_instance(tmp_path, parish_url=address, portal_site=SITE)
    parish = instance / "calendar" / "sources" / "parish.toml"
    parish.write_text(
        parish.read_text(encoding="utf-8")
        .replace('format = "ical"', 'format = "page"')
        .replace(
            'feeds = ["alles", "kirche"]', 'feeds = ["alles", "ohne-regelmaessiges", "kirche"]'
        ),
        encoding="utf-8",
    )
    feeds_toml = instance / "calendar" / "feeds.toml"
    feeds_toml.write_text(
        feeds_toml.read_text(encoding="utf-8").replace(
            'slug = "rathaus"',
            'slug = "ohne-regelmaessiges"\n'
            'group = "all"\n'
            'title = { de = "Alles ohne Regelmäßiges", en = "All but the regular dates" }\n'
            'description = { de = "Ohne wöchentliche Reihen.", en = "Without weekly series." }\n'
            "regular = false\n\n"
            "[[feed]]\n"
            'slug = "rathaus"',
        ),
        encoding="utf-8",
    )
    readings = tmp_path / "readings"
    readings.mkdir()
    return instance, readings, address


def test_first_round_after_pre_regular_release_releases_once_then_rests(
    make_termine_db: Any, termine_helpers: Any, tmp_path: Path
) -> None:
    """Requirement 16: stored rows lacking regular trigger one release; next two rounds rest."""
    instance, readings, address = _setup_round(tmp_path)
    reading = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "evt-1",
                "Abendandacht",
                termine_helpers.berlin_dt(2027, 4, 10, 19, 0),
                location_text="Gemeindehaus",
            )
        ],
        fetched_at=T0,
        address=address,
    )
    (readings / "parish.json").write_text(reading_to_json(reading), encoding="utf-8")
    db = make_termine_db()
    store = FakeReleaseStore(SITE)

    def releases_at(hour: int) -> bool:
        report = run_round(
            db,
            instance_dir=instance,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "originals",
            readings_dir=readings,
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0 + timedelta(hours=hour),
            fetch_settings_override=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)"
            ),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        return report.release_created is not None

    # Initial load + release, then rest.
    assert [releases_at(h) for h in range(3)] == [True, False, False]

    # Simulate a stored release created before migration 0043 (regular = None on stored rows).
    latest = store.releases[-1]
    store.releases[-1] = replace(
        latest,
        dates=tuple(replace(d, regular=None) for d in latest.dates),
    )

    # First round after upgrade releases once; the next two rest!
    assert [releases_at(h) for h in range(3, 6)] == [True, False, False]
    assert all(d.regular is False for d in store.releases[-1].dates)


def test_becoming_and_ceasing_regular_each_release_once_then_rest(
    make_termine_db: Any, termine_helpers: Any, tmp_path: Path
) -> None:
    """Requirement 16: adding an 8th date (regular) and cancelling back to 6 each release once, then rest."""
    instance, readings, address = _setup_round(tmp_path)
    db = make_termine_db()
    store = FakeReleaseStore(SITE)

    def write_weekly(count: int, fetched_at: datetime, *, cancelled_tail: int = 0) -> None:
        base = datetime(2027, 4, 8, 10, 0)
        recs = []
        for i in range(count):
            d = base + timedelta(days=7 * i)
            st = "cancelled" if i >= count - cancelled_tail else "confirmed"
            recs.append(
                termine_helpers.make_record(
                    f"weekly#{i}",
                    "Wochenmarkt Neubach",
                    termine_helpers.berlin_dt(d.year, d.month, d.day, 10, 0),
                    event_key="weekly",
                    location_text="Gemeindehaus",
                    status=st,
                )
            )
        reading = termine_helpers.make_reading(recs, fetched_at=fetched_at, address=address)
        (readings / "parish.json").write_text(reading_to_json(reading), encoding="utf-8")

    def releases_at(hour: int) -> bool:
        report = run_round(
            db,
            instance_dir=instance,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "originals",
            readings_dir=readings,
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0 + timedelta(hours=hour),
            fetch_settings_override=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)"
            ),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        return report.release_created is not None

    # 7 weekly dates -> not regular, releases once then rests.
    write_weekly(7, T0)
    assert [releases_at(h) for h in range(3)] == [True, False, False]
    assert all(d.regular is False for d in store.releases[-1].dates)
    assert all("ohne-regelmaessiges" in d.feeds for d in store.releases[-1].dates)

    # 8th weekly date arrives -> becomes regular, releases once then rests.
    write_weekly(8, T0 + timedelta(hours=3))
    assert [releases_at(h) for h in range(3, 6)] == [True, False, False]
    assert all(d.regular is True for d in store.releases[-1].dates)
    assert all("ohne-regelmaessiges" not in d.feeds for d in store.releases[-1].dates)

    # 2 dates cancelled -> drops to 6 active -> stops being regular, releases once then rests.
    write_weekly(8, T0 + timedelta(hours=6), cancelled_tail=2)
    assert [releases_at(h) for h in range(6, 9)] == [True, False, False]
    assert all(d.regular is False for d in store.releases[-1].dates)
    assert all("ohne-regelmaessiges" in d.feeds for d in store.releases[-1].dates)


def test_inverted_regular_flag_alone_triggers_one_release_then_rests(
    make_termine_db: Any, termine_helpers: Any, tmp_path: Path
) -> None:
    """L4: a stored release whose regular flag disagrees with the DB triggers one release even when feeds match the inverted flag."""
    instance, readings, address = _setup_round(tmp_path)
    reading = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "evt-1",
                "Abendandacht",
                termine_helpers.berlin_dt(2027, 4, 10, 19, 0),
                location_text="Gemeindehaus",
            )
        ],
        fetched_at=T0,
        address=address,
    )
    (readings / "parish.json").write_text(reading_to_json(reading), encoding="utf-8")
    db = make_termine_db()
    store = FakeReleaseStore(SITE)

    def releases_at(hour: int) -> bool:
        report = run_round(
            db,
            instance_dir=instance,
            state_dir=tmp_path / "state",
            originals_dir=tmp_path / "originals",
            readings_dir=readings,
            dry_run=True,
            dry_run_out=tmp_path / "out",
            as_of=T0 + timedelta(hours=hour),
            fetch_settings_override=FetchSettings(
                user_agent="Mozilla/5.0 (compatible; source-watcher/1.0)"
            ),
            release_fn=store.do_release,
            latest_release_loader=store.load_latest,
        )
        return report.release_created is not None

    assert [releases_at(h) for h in range(3)] == [True, False, False]

    # Flip regular to True AND drop ohne-regelmaessiges so feed matching agrees with the inverted flag;
    # only the DB-vs-published regular-flag check in detect_changes_for_release can catch this.
    latest = store.releases[-1]
    store.releases[-1] = replace(
        latest,
        dates=tuple(
            replace(
                d,
                regular=True,
                feeds=tuple(f for f in d.feeds if f != "ohne-regelmaessiges"),
            )
            for d in latest.dates
        ),
    )

    assert [releases_at(h) for h in range(3, 6)] == [True, False, False]
    assert all(d.regular is False for d in store.releases[-1].dates)
    assert all("ohne-regelmaessiges" in d.feeds for d in store.releases[-1].dates)


def test_round_changes_imports_directly_without_circular_import() -> None:
    """L6: ``termine._round_changes`` must be importable directly in a fresh interpreter."""
    proc = subprocess.run(
        [sys.executable, "-c", "import termine._round_changes"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
