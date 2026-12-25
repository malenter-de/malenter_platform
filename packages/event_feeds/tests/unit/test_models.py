"""Unit tests for Reading frozen dataclasses, lossless JSON codec, and spec links."""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from event_feeds import (
    EventRecord,
    LocalDateTime,
    Note,
    Reading,
    ReadingValidationError,
    reading_from_dict,
    reading_from_json,
    reading_to_json,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
SAMPLE_SHA = "a" * 64


@pytest.mark.unit
class TestReadingModelsAndJson:
    """Lossless JSON round-trip and strict validation of the Reading contract."""

    def test_dataclasses_are_frozen(self) -> None:
        tz = ZoneInfo("Europe/Berlin")
        ldt = LocalDateTime(at=datetime(2027, 1, 14, 15, 0, tzinfo=tz), zone="Europe/Berlin")
        rec = EventRecord(key="k1", title="Town Meeting", start=ldt)
        note = Note(code="duplicate_key", record=0, field="key")
        reading = Reading(
            fetched_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            address="https://neubach.example/feed.ics",
            sha256=SAMPLE_SHA,
            state="ok",
            complete=True,
            records=(rec,),
            notes=(note,),
        )

        with pytest.raises(FrozenInstanceError):
            ldt.zone = "UTC"  # type: ignore[misc]
        with pytest.raises(FrozenInstanceError):
            rec.title = "Changed"  # type: ignore[misc]
        with pytest.raises(FrozenInstanceError):
            note.field = "title"  # type: ignore[misc]
        with pytest.raises(FrozenInstanceError):
            reading.complete = False  # type: ignore[misc]

    def test_lossless_json_round_trip_preserves_zones_dates_and_dst_fold(self) -> None:
        berlin = ZoneInfo("Europe/Berlin")
        ny = ZoneInfo("America/New_York")
        # Ambiguous DST fall-back hour in Europe/Berlin: 2026-10-25 02:30 CEST (+02:00) vs CET (+01:00)
        fold0 = LocalDateTime(
            at=datetime(2026, 10, 25, 2, 30, tzinfo=berlin, fold=0), zone="Europe/Berlin"
        )
        fold1 = LocalDateTime(
            at=datetime(2026, 10, 25, 2, 30, tzinfo=berlin, fold=1), zone="Europe/Berlin"
        )
        ny_time = LocalDateTime(at=datetime(2027, 3, 1, 9, 0, tzinfo=ny), zone="America/New_York")

        reading = Reading(
            fetched_at=datetime(2026, 12, 25, 12, 20, 17, tzinfo=UTC),
            address="https://neubach.example/events.ics",
            sha256=SAMPLE_SHA,
            state="ok",
            complete=False,
            records=(
                EventRecord(
                    key="ev-1",
                    title="Autumn Clock Shift",
                    start=fold0,
                    end=fold1,
                    location_text="Rathaus Neubach",
                    url="https://neubach.example/events/1",
                    categories_text=("Council", "Public"),
                    rule="FREQ=YEARLY;BYMONTH=10",
                    dates=(date(2027, 10, 31), ny_time),
                    exdates=(date(2028, 10, 29),),
                    recurrence_id=fold0,
                    status="confirmed",
                    licence="CC-BY-SA",
                ),
                EventRecord(
                    key="ev-2",
                    title="All-Day Market",
                    start=date(2027, 5, 1),
                    end=None,
                    status="unstated",
                ),
            ),
            notes=(
                Note(code="cancelled_prefix_stripped", record=0, field="title"),
                Note(code="unknown_timezone", record=None, field="file"),
            ),
        )

        encoded = reading_to_json(reading)
        decoded = reading_from_json(encoded)

        assert decoded == reading
        assert isinstance(decoded.records[0].start, LocalDateTime)
        assert isinstance(decoded.records[0].end, LocalDateTime)
        assert decoded.records[0].start.at.fold == 0
        assert decoded.records[0].end.at.fold == 1
        assert decoded.records[0].start.at.utcoffset() != decoded.records[0].end.at.utcoffset()
        assert isinstance(decoded.records[1].start, date)
        assert not isinstance(decoded.records[1].start, datetime)
        assert decoded.complete is False

    def test_unreachable_reading_allows_null_sha256(self) -> None:
        reading = Reading(
            fetched_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
            address="https://neubach.example/down.ics",
            sha256=None,
            state="unreachable",
        )
        assert reading_from_json(reading_to_json(reading)) == reading

    def test_strict_validation_rejects_malformed_payloads(self) -> None:
        base = {
            "fetched_at": "2026-12-25T12:00:00+00:00",
            "address": "https://neubach.example/cal.ics",
            "sha256": SAMPLE_SHA,
            "state": "empty",
            "complete": True,
            "records": [],
            "notes": [],
        }
        assert reading_from_dict(base).state == "empty"

        # Extra key rejected
        with pytest.raises(ReadingValidationError):
            reading_from_dict({**base, "extra": 1})

        # Missing required key rejected
        without_complete = dict(base)
        del without_complete["complete"]
        with pytest.raises(ReadingValidationError):
            reading_from_dict(without_complete)

        # Invalid state rejected
        with pytest.raises(ReadingValidationError):
            reading_from_dict({**base, "state": "broken"})

        # Naive fetched_at rejected
        with pytest.raises(ReadingValidationError):
            reading_from_dict({**base, "fetched_at": "2026-12-25T12:00:00"})

        # Bad sha256 rejected
        with pytest.raises(ReadingValidationError):
            reading_from_dict({**base, "sha256": "not-a-hash"})

        # Unknown note code rejected
        with pytest.raises(ReadingValidationError):
            reading_from_dict(
                {**base, "notes": [{"code": "free_text", "record": 0, "field": "title"}]}
            )

        # Bool as note record index rejected
        with pytest.raises(ReadingValidationError):
            reading_from_dict(
                {**base, "notes": [{"code": "duplicate_key", "record": True, "field": "key"}]}
            )

        # Invalid JSON rejected
        with pytest.raises(ReadingValidationError):
            reading_from_json("{bad json")

        # Unknown IANA zone in event start rejected
        bad_record = {
            "key": "k1",
            "event_key": "k1",
            "title": "Event",
            "start": {"at": "2027-01-10T10:00:00+01:00", "zone": "Mars/Olympus"},
            "end": None,
            "location_text": None,
            "url": None,
            "categories_text": [],
            "rule": None,
            "dates": [],
            "exdates": [],
            "recurrence_id": None,
            "status": "unstated",
            "licence": None,
        }
        with pytest.raises(ReadingValidationError):
            reading_from_json(json.dumps({**base, "state": "ok", "records": [bad_record]}))

    def test_spec_reading_contract_moved_and_linked(self) -> None:
        reading_spec = REPO_ROOT / "spec" / "readings" / "event_feeds.md"
        draft_readme = REPO_ROOT / "spec" / "draft" / "termine" / "README.md"
        assert reading_spec.is_file()
        assert "../../readings/event_feeds.md" in draft_readme.read_text(encoding="utf-8")
