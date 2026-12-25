"""Regression tests for review_3 findings 1 (fold change), 2, 3, 5 and 7."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from event_feeds import LocalDateTime
from termine.load import load_reading

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")


class TestReview3Regressions:
    """Failing-first reproductions for review_3 code findings."""

    def test_fold0_to_fold1_instant_shift_in_autumn_dst_hour_is_detected(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Moving from 02:30 CEST (fold=0) to 02:30 CET (fold=1) is a real 1h change."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_club", default_category="vereine")
        t1 = datetime(2027, 10, 1, 10, 0, tzinfo=UTC)
        t2 = datetime(2027, 10, 2, 10, 0, tzinfo=UTC)

        # Start at 02:30 CEST (+02:00, fold=0), end at 02:30 CET (+01:00, fold=1) -> valid 1h duration.
        rec_fold0 = termine_helpers.make_record(
            "club-watch",
            "Zeitumstellung",
            LocalDateTime(
                at=datetime(2027, 10, 31, 2, 30, tzinfo=BERLIN, fold=0), zone="Europe/Berlin"
            ),
            end=LocalDateTime(
                at=datetime(2027, 10, 31, 2, 30, tzinfo=BERLIN, fold=1), zone="Europe/Berlin"
            ),
        )
        r1 = load_reading(db, termine_helpers.make_reading([rec_fold0], fetched_at=t1), source=src)
        assert not any(f.code == "end_equals_start" for f in r1.findings)
        occ1 = db.execute("SELECT starts_at, ends_at FROM termine.occurrence").fetchone()
        assert occ1 is not None
        assert occ1[1] is not None

        rec_fold1 = termine_helpers.make_record(
            "club-watch",
            "Zeitumstellung",
            LocalDateTime(
                at=datetime(2027, 10, 31, 2, 30, tzinfo=BERLIN, fold=1), zone="Europe/Berlin"
            ),
            end=LocalDateTime(
                at=datetime(2027, 10, 31, 3, 30, tzinfo=BERLIN), zone="Europe/Berlin"
            ),
        )
        r2 = load_reading(db, termine_helpers.make_reading([rec_fold1], fetched_at=t2), source=src)
        assert r2.occurrences_updated == 1

    def test_second_change_within_14_days_preserves_first_change(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Finding 2: a room change 1 day after a time change keeps both old values in changed_from."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        t1 = t0 + timedelta(days=1)
        t2 = t1 + timedelta(days=1)
        t3 = t2 + timedelta(days=20)

        rec_v0 = termine_helpers.make_record(
            "ALLRIS-Sitzung-201",
            "Finanzausschuss",
            termine_helpers.berlin_dt(2027, 2, 10, 18, 0),
            location_text="Saal A",
        )
        load_reading(db, termine_helpers.make_reading([rec_v0], fetched_at=t0), source=src)

        # Day 1: time moves 18:00 -> 19:00.
        rec_v1 = termine_helpers.make_record(
            "ALLRIS-Sitzung-201",
            "Finanzausschuss",
            termine_helpers.berlin_dt(2027, 2, 10, 19, 0),
            location_text="Saal A",
        )
        load_reading(db, termine_helpers.make_reading([rec_v1], fetched_at=t1), source=src)

        # Day 2 (within 14 days): only room changes Saal A -> Saal B.
        rec_v2 = termine_helpers.make_record(
            "ALLRIS-Sitzung-201",
            "Finanzausschuss",
            termine_helpers.berlin_dt(2027, 2, 10, 19, 0),
            location_text="Saal B",
        )
        load_reading(db, termine_helpers.make_reading([rec_v2], fetched_at=t2), source=src)

        row_t2 = db.execute("SELECT changed_at, changed_from FROM termine.occurrence").fetchone()
        assert row_t2 is not None
        assert row_t2[0] == t2
        assert row_t2[1]["place"] == "Saal A"
        assert row_t2[1]["starts_at"] is not None
        assert row_t2[1]["starts_at"].endswith("T18:00:00+01:00")

        # Day 22 (>14 days after t2): title change drops expired old time/place values.
        rec_v3 = termine_helpers.make_record(
            "ALLRIS-Sitzung-201",
            "Haupt- und Finanzausschuss",
            termine_helpers.berlin_dt(2027, 2, 10, 19, 0),
            location_text="Saal B",
        )
        load_reading(db, termine_helpers.make_reading([rec_v3], fetched_at=t3), source=src)
        row_t3 = db.execute("SELECT changed_from FROM termine.occurrence").fetchone()
        assert row_t3 is not None
        assert row_t3[0]["title"] == "Finanzausschuss"
        assert row_t3[0]["starts_at"] is None
        assert row_t3[0]["place"] is None

    def test_exdate_on_moved_series_cancels_immediately_instead_of_withdrawing(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Finding 3: EXDATE for a Friday on a series moved from Thursday cancels at once."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_club", default_category="vereine")
        t0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        t1 = t0 + timedelta(hours=3)
        t2 = t1 + timedelta(hours=3)

        rec_thu = termine_helpers.make_record(
            "club-weekly",
            "Training",
            termine_helpers.berlin_dt(2027, 1, 7, 18, 0),
            rule="FREQ=WEEKLY;BYDAY=TH;COUNT=4",
        )
        load_reading(db, termine_helpers.make_reading([rec_thu], fetched_at=t0), source=src)

        rec_fri = termine_helpers.make_record(
            "club-weekly",
            "Training",
            termine_helpers.berlin_dt(2027, 1, 8, 18, 0),
            rule="FREQ=WEEKLY;BYDAY=FR;COUNT=4",
        )
        load_reading(db, termine_helpers.make_reading([rec_fri], fetched_at=t1), source=src)

        rec_fri_ex = termine_helpers.make_record(
            "club-weekly",
            "Training",
            termine_helpers.berlin_dt(2027, 1, 8, 18, 0),
            rule="FREQ=WEEKLY;BYDAY=FR;COUNT=4",
            exdates=(termine_helpers.berlin_dt(2027, 1, 15, 18, 0),),
        )
        r2 = load_reading(db, termine_helpers.make_reading([rec_fri_ex], fetched_at=t2), source=src)
        assert r2.held is False
        assert r2.occurrences_withdrawn == 0
        row = db.execute(
            "SELECT status FROM termine.occurrence WHERE starts_on = %s",
            (date(2027, 1, 15),),
        ).fetchone()
        assert row == ("cancelled",)

    def test_blank_title_never_becomes_event_title(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Finding 5: blank-title records neither seed nor overwrite termine.event.title."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        t1 = t0 + timedelta(hours=3)

        # (a) Blank-title master + titled RECURRENCE-ID override -> event uses override's title.
        blank_master = termine_helpers.make_record(
            "ALLRIS-Sitzung-501",
            "   ",
            termine_helpers.berlin_dt(2027, 2, 4, 18, 0),
            rule="FREQ=MONTHLY;BYDAY=1TH;COUNT=2",
        )
        titled_override = termine_helpers.make_record(
            "ALLRIS-Sitzung-501#2027-03-04T18:00:00+01:00",
            "Ortsbeirat",
            termine_helpers.berlin_dt(2027, 3, 4, 19, 0),
            event_key="ALLRIS-Sitzung-501",
            recurrence_id=termine_helpers.berlin_dt(2027, 3, 4, 18, 0),
        )
        r0 = load_reading(
            db,
            termine_helpers.make_reading([blank_master, titled_override], fetched_at=t0),
            source=src,
        )
        assert any(f.code == "missing_title" for f in r0.findings)
        assert db.execute(
            "SELECT title FROM termine.event WHERE council_meeting = '501'"
        ).fetchone() == ("Ortsbeirat",)

        # (b) Existing titled event whose record turns blank keeps its original title.
        valid_rec = termine_helpers.make_record(
            "ALLRIS-Sitzung-502",
            "Bauausschuss",
            termine_helpers.berlin_dt(2027, 2, 11, 18, 0),
        )
        anchor = termine_helpers.make_record(
            "ALLRIS-Sitzung-503",
            "Hauptausschuss",
            termine_helpers.berlin_dt(2027, 2, 18, 18, 0),
        )
        load_reading(
            db,
            termine_helpers.make_reading(
                [blank_master, titled_override, valid_rec, anchor], fetched_at=t0
            ),
            source=src,
        )
        blank_502 = termine_helpers.make_record(
            "ALLRIS-Sitzung-502",
            "   ",
            termine_helpers.berlin_dt(2027, 2, 11, 18, 0),
        )
        r1 = load_reading(
            db,
            termine_helpers.make_reading(
                [blank_master, titled_override, blank_502, anchor], fetched_at=t1
            ),
            source=src,
        )
        assert any(f.code == "missing_title" for f in r1.findings)
        assert db.execute(
            "SELECT title FROM termine.event WHERE council_meeting = '502'"
        ).fetchone() == ("Bauausschuss",)

    def test_direct_source_without_release_is_held(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Finding 7: a lane='direct' source with no [release] check is held before creating events."""
        db = make_termine_db()
        unchecked = replace(termine_helpers.make_source("neubach_rat"), release=None)
        t0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)

        rec = termine_helpers.make_record(
            "ALLRIS-Sitzung-601",
            "Gemeindevertretung",
            termine_helpers.berlin_dt(2027, 2, 15, 18, 0),
        )
        report = load_reading(
            db, termine_helpers.make_reading([rec], fetched_at=t0), source=unchecked
        )
        assert report.held is True
        assert any(f.code == "unreleased_direct_source" for f in report.findings)
        assert db.execute("SELECT count(*) FROM termine.event").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM termine.occurrence").fetchone() == (0,)
