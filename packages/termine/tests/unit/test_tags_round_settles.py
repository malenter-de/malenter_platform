"""A round after a tag correction releases once and then rests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from event_feeds import reading_to_json
from termine._release_fields import EventTagRow, split_shown_and_joined
from termine.config import FetchSettings
from termine.corrections import correct_event
from termine.identity import compute_public_id
from termine.round import run_round
from termine.sources import CalendarSource, SourceRelease

from .._round_fixtures import FakeReleaseStore, write_round_instance
from .test_publish_joins import make_test_source

pytestmark = pytest.mark.unit

SITE = "https://kalender.neubach.example"
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
MUSIC = (
    '[[tag]]\nslug = "musik"\nname = { de = "Musik", en = "Music" }\ntitle_parts = ["konzert"]\n'
)
WITH_OLD = MUSIC + (
    '\n[[tag]]\nslug = "alt"\nname = { de = "Alt", en = "Old" }\ntitle_words = ["zzz"]\n'
)


@pytest.mark.parametrize("change", ["tag removed", "file removed"])
def test_a_corrected_tag_no_longer_declared_does_not_release_every_round(
    make_termine_db: Any, termine_helpers: Any, tmp_path: Path, change: str
) -> None:
    """The slug stays on the event, is not published, and must not look like a change."""
    address = "https://parish.neubach.example/cal.ics"
    instance = write_round_instance(tmp_path, parish_url=address, portal_site=SITE)
    parish = instance / "calendar" / "sources" / "parish.toml"
    parish.write_text(
        parish.read_text(encoding="utf-8").replace('format = "ical"', 'format = "page"'),
        encoding="utf-8",
    )
    tags = instance / "calendar" / "tags.toml"
    tags.write_text(WITH_OLD, encoding="utf-8")
    readings = tmp_path / "readings"
    readings.mkdir()
    reading = termine_helpers.make_reading(
        [
            termine_helpers.make_record(
                "evt-1",
                "Konzertabend",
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

    assert releases_at(0)
    correct_event(db, compute_public_id("parish", "evt-1"), tags=["musik", "alt"], corrected_at=T0)
    assert releases_at(1)
    assert store.releases[-1].dates[0].tags == ("musik", "alt")
    assert not releases_at(2)

    if change == "tag removed":
        tags.write_text(MUSIC, encoding="utf-8")
    else:
        tags.unlink()
    assert [releases_at(hour) for hour in range(3, 6)] == [True, False, False]
    assert "alt" not in store.releases[-1].dates[0].tags


def test_a_released_event_under_an_unreleased_leader_counts_as_shown() -> None:
    """Release and change detection ask the same function, so its tag correction is seen."""

    def row(number: int, source: str, joined_into: int | None) -> EventTagRow:
        return EventTagRow(number, f"pub-{number}", "Abend", source, joined_into, (), ())

    released: dict[str, CalendarSource] = {
        sid: make_test_source(sid, sid.title()) for sid in ("club", "parish")
    }
    assert all(isinstance(src.release, SourceRelease) for src in released.values())
    shown, joined, children = split_shown_and_joined(
        [row(1, "draft", None), row(2, "club", 1), row(3, "club", None), row(4, "parish", 3)],
        released,
    )
    assert [ev.id for ev in shown] == [2, 3]
    assert [ev.id for ev in joined] == [4]
    assert {leader: [ev.id for ev in evs] for leader, evs in children.items()} == {3: [4]}
