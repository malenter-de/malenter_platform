"""Regression tests for review_1 findings 1, 2, 4 and 5 (series changes, ordering, override place)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from termine.load import load_reading

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")


class TestSeriesRuleChanges:
    """Findings 1 and 2: series time/weekday moves and shortened rules."""

    def test_series_time_change_updates_dates_instead_of_duplicating(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Moving a weekly series from 18:00 to 19:00 updates existing dates with changed_from."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_club", default_category="vereine")
        t1 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
        t3 = datetime(2026, 12, 26, 16, 0, tzinfo=UTC)

        rec_18 = termine_helpers.make_record(
            "club-weekly",
            "Vereinsabend",
            termine_helpers.berlin_dt(2027, 1, 7, 18, 0),
            end=termine_helpers.berlin_dt(2027, 1, 7, 20, 0),
            rule="FREQ=WEEKLY;BYDAY=TH;COUNT=4",
        )
        load_reading(db, termine_helpers.make_reading([rec_18], fetched_at=t1), source=src)

        rec_19 = termine_helpers.make_record(
            "club-weekly",
            "Vereinsabend",
            termine_helpers.berlin_dt(2027, 1, 7, 19, 0),
            end=termine_helpers.berlin_dt(2027, 1, 7, 21, 0),
            rule="FREQ=WEEKLY;BYDAY=TH;COUNT=4",
        )
        r2 = load_reading(db, termine_helpers.make_reading([rec_19], fetched_at=t2), source=src)
        assert r2.held is False
        assert r2.occurrences_created == 0
        assert r2.occurrences_updated == 4

        rows = db.execute(
            """
            SELECT original_starts_on, original_start_time, starts_on, starts_at,
                   status, changed_at, changed_from
            FROM termine.occurrence
            ORDER BY starts_on, starts_at
            """
        ).fetchall()
        assert len(rows) == 4
        for row in rows:
            assert row[1] == time(19, 0)  # the slot follows the series
            assert row[3].astimezone(BERLIN).hour == 19
            assert row[4] == "confirmed"
            assert row[5] == t2
            assert row[6] is not None
            assert row[6]["starts_at"].endswith("T18:00:00+01:00")

        # Re-loading the same 19:00 reading at a later time changes no event or occurrence.
        snap_before = db.execute(
            "SELECT id, starts_at, status, changed_at, changed_from FROM termine.occurrence ORDER BY id"
        ).fetchall()
        r3 = load_reading(db, termine_helpers.make_reading([rec_19], fetched_at=t3), source=src)
        assert r3.held is False
        assert r3.events_updated == 0
        assert r3.occurrences_created == 0
        assert r3.occurrences_updated == 0
        assert (
            db.execute(
                "SELECT id, starts_at, status, changed_at, changed_from FROM termine.occurrence ORDER BY id"
            ).fetchall()
            == snap_before
        )

    def test_series_dates_dropped_by_shortened_rule_are_withdrawn(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Dates dropped by shortening COUNT/UNTIL withdraw after two good readings >=6h apart."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_club", default_category="vereine")
        t0 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)

        rec_6 = termine_helpers.make_record(
            "club-weekly",
            "Vereinsabend",
            termine_helpers.berlin_dt(2027, 1, 7, 18, 0),
            rule="FREQ=WEEKLY;BYDAY=TH;COUNT=6",
        )
        load_reading(db, termine_helpers.make_reading([rec_6], fetched_at=t0), source=src)

        rec_4 = termine_helpers.make_record(
            "club-weekly",
            "Vereinsabend",
            termine_helpers.berlin_dt(2027, 1, 7, 18, 0),
            rule="FREQ=WEEKLY;BYDAY=TH;COUNT=4",
        )
        # 1st shortened reading: dropped dates stay confirmed and starts holds no internal keys.
        t1 = t0 + timedelta(hours=3)
        r1 = load_reading(db, termine_helpers.make_reading([rec_4], fetched_at=t1), source=src)
        assert r1.held is False
        assert r1.occurrences_withdrawn == 0
        starts_after_shorten = db.execute(
            "SELECT starts FROM termine.source_record WHERE key = 'club-weekly'"
        ).fetchone()
        assert starts_after_shorten is not None
        assert "_missing_slots" not in starts_after_shorten[0]
        statuses_1 = db.execute(
            "SELECT starts_on, status FROM termine.occurrence ORDER BY starts_on"
        ).fetchall()
        assert [s for _, s in statuses_1] == ["confirmed"] * 6

        # 2nd shortened reading only 4 hours later: still confirmed.
        t2 = t1 + timedelta(hours=4)
        r2 = load_reading(db, termine_helpers.make_reading([rec_4], fetched_at=t2), source=src)
        assert r2.occurrences_withdrawn == 0

        # 3rd shortened reading 9 hours after t1: last two dates become withdrawn.
        t3 = t1 + timedelta(hours=9)
        r3 = load_reading(db, termine_helpers.make_reading([rec_4], fetched_at=t3), source=src)
        assert r3.held is False
        assert r3.occurrences_withdrawn == 2
        statuses_3 = db.execute(
            "SELECT starts_on, status FROM termine.occurrence ORDER BY starts_on"
        ).fetchall()
        assert [s for _, s in statuses_3] == [
            "confirmed",
            "confirmed",
            "confirmed",
            "confirmed",
            "withdrawn",
            "withdrawn",
        ]

        # Extending back to COUNT=6 restores them to confirmed with the same rows.
        t4 = t3 + timedelta(hours=3)
        r4 = load_reading(db, termine_helpers.make_reading([rec_6], fetched_at=t4), source=src)
        assert r4.occurrences_created == 0
        assert r4.occurrences_updated == 2
        statuses_4 = db.execute(
            "SELECT starts_on, status FROM termine.occurrence ORDER BY starts_on"
        ).fetchall()
        assert [s for _, s in statuses_4] == ["confirmed"] * 6

    def test_series_weekday_change_does_not_hold_source_forever(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Moving a club's sole weekly series from Thursday to Friday applies instead of holding."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_club", default_category="vereine")
        t0 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)

        rec_thu = termine_helpers.make_record(
            "club-weekly",
            "Training",
            termine_helpers.berlin_dt(2027, 1, 7, 18, 0),
            rule="FREQ=WEEKLY;BYDAY=TH;COUNT=8",
        )
        load_reading(db, termine_helpers.make_reading([rec_thu], fetched_at=t0), source=src)

        rec_fri = termine_helpers.make_record(
            "club-weekly",
            "Training",
            termine_helpers.berlin_dt(2027, 1, 8, 18, 0),
            rule="FREQ=WEEKLY;BYDAY=FR;COUNT=8",
        )
        t1 = t0 + timedelta(hours=3)
        r1 = load_reading(db, termine_helpers.make_reading([rec_fri], fetched_at=t1), source=src)
        assert r1.held is False
        assert r1.occurrences_updated == 8

        rows = db.execute(
            "SELECT original_starts_on, starts_on, status, changed_from FROM termine.occurrence ORDER BY starts_on"
        ).fetchall()
        assert len(rows) == 8
        assert rows[0][0] == date(2027, 1, 8)  # the slot follows the series
        assert rows[0][1] == date(2027, 1, 8)
        assert rows[0][2] == "confirmed"
        assert rows[0][3] is not None
        assert rows[0][3]["starts_on"] == "2027-01-07"


class TestOutOfOrderReadingsAndOverridePlace:
    """Findings 4 and 5: older readings never undo newer state; place-only overrides leave a trace."""

    def test_older_reading_after_newer_does_not_undo_newer_state(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Loading an 08:00 reading after a 14:00 reading holds it and keeps the 14:00 state."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t_earlier = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
        t_later = datetime(2026, 12, 25, 14, 0, tzinfo=UTC)

        rec_19 = termine_helpers.make_record(
            "ALLRIS-Sitzung-101", "Hauptausschuss", termine_helpers.berlin_dt(2027, 1, 21, 19, 0)
        )
        load_reading(db, termine_helpers.make_reading([rec_19], fetched_at=t_later), source=src)
        snap = db.snapshot_tables()

        rec_18 = termine_helpers.make_record(
            "ALLRIS-Sitzung-101", "Hauptausschuss", termine_helpers.berlin_dt(2027, 1, 21, 18, 0)
        )
        stale_report = load_reading(
            db, termine_helpers.make_reading([rec_18], fetched_at=t_earlier), source=src
        )
        assert stale_report.held is True
        assert any(f.code == "older_than_last_applied" for f in stale_report.findings)
        assert db.snapshot_tables() == snap

    def test_override_only_place_change_of_one_series_date(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """A RECURRENCE-ID override changing only the room records changed_from['place'] and updates event."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t1 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)

        master = termine_helpers.make_record(
            "ALLRIS-Sitzung-403",
            "Ortsbeirat",
            termine_helpers.berlin_dt(2027, 3, 4, 19, 0),
            location_text="Rathaus, Sitzungssaal",
            rule="FREQ=MONTHLY;BYDAY=1TH;COUNT=3",
        )
        load_reading(db, termine_helpers.make_reading([master], fetched_at=t1), source=src)

        override_room = termine_helpers.make_record(
            "ALLRIS-Sitzung-403#2027-04-01T19:00:00+02:00",
            "Ortsbeirat",
            termine_helpers.berlin_dt(2027, 4, 1, 19, 0),
            event_key="ALLRIS-Sitzung-403",
            recurrence_id=termine_helpers.berlin_dt(2027, 4, 1, 19, 0),
            location_text="Dorfgemeinschaftshaus",
        )
        r2 = load_reading(
            db, termine_helpers.make_reading([master, override_room], fetched_at=t2), source=src
        )
        assert r2.events_updated == 1
        assert r2.occurrences_updated == 1

        apr_occ = db.execute(
            """
            SELECT changed_at, changed_from
            FROM termine.occurrence
            WHERE original_starts_on = '2027-04-01'
            """
        ).fetchone()
        assert apr_occ is not None
        assert apr_occ[0] == t2
        assert apr_occ[1] == {
            "starts_on": None,
            "starts_at": None,
            "place": "Rathaus, Sitzungssaal",
        }


class TestMultiIntervalAndSeriesEdgeCases:
    """Regression tests for review_2 findings 1, 2, 3, 4 and 6a."""

    def test_sibling_missing_record_does_not_withdraw_new_missing_date_on_first_reading(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Finding 1: an already-missing sibling record must not withdraw another interval at once."""
        db = make_termine_db()
        src = termine_helpers.make_source(
            "neubach_tourismus", fmt="destination_one", default_category="veranstaltungen"
        )
        t0 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)

        rec_a = termine_helpers.make_record(
            "dest-1#2027-02-10T10:00:00+01:00",
            "Stadtführung",
            termine_helpers.berlin_dt(2027, 2, 10, 10, 0),
            event_key="dest-1",
        )
        rec_b = termine_helpers.make_record(
            "dest-1#2027-02-17T10:00:00+01:00",
            "Stadtführung",
            termine_helpers.berlin_dt(2027, 2, 17, 10, 0),
            event_key="dest-1",
        )
        rec_c = termine_helpers.make_record(
            "dest-1#2027-02-24T10:00:00+01:00",
            "Stadtführung",
            termine_helpers.berlin_dt(2027, 2, 24, 10, 0),
            event_key="dest-1",
        )
        # Extra anchor events keep the missing ratio below 50%.
        anchors = [
            termine_helpers.make_record(
                f"anchor-{i}",
                f"Markt {i}",
                termine_helpers.berlin_dt(2027, 3, i, 10, 0),
            )
            for i in range(1, 5)
        ]

        load_reading(
            db,
            termine_helpers.make_reading([rec_a, rec_b, rec_c, *anchors], fetched_at=t0),
            source=src,
        )

        # A vanishes at t1 (+6h) and t2 (+12h) -> A becomes withdrawn.
        t1 = t0 + timedelta(hours=6)
        t2 = t1 + timedelta(hours=6)
        r1 = load_reading(
            db, termine_helpers.make_reading([rec_b, rec_c, *anchors], fetched_at=t1), source=src
        )
        assert r1.occurrences_withdrawn == 0
        r2 = load_reading(
            db, termine_helpers.make_reading([rec_b, rec_c, *anchors], fetched_at=t2), source=src
        )
        assert r2.occurrences_withdrawn == 1

        # Three days later B vanishes for the FIRST time: B must stay confirmed!
        t3 = t2 + timedelta(days=3)
        r3 = load_reading(
            db, termine_helpers.make_reading([rec_c, *anchors], fetched_at=t3), source=src
        )
        assert r3.held is False
        assert r3.occurrences_withdrawn == 0
        statuses_t3 = dict(
            db.execute(
                """
                SELECT o.original_starts_on, o.status
                FROM termine.occurrence o
                JOIN termine.event e ON e.id = o.event_id
                WHERE e.title = 'Stadtführung'
                """
            ).fetchall()
        )
        assert statuses_t3 == {
            date(2027, 2, 10): "withdrawn",
            date(2027, 2, 17): "confirmed",
            date(2027, 2, 24): "confirmed",
        }

        # Six hours after t3, B still missing -> now B becomes withdrawn while C stays confirmed.
        t4 = t3 + timedelta(hours=6)
        r4 = load_reading(
            db, termine_helpers.make_reading([rec_c, *anchors], fetched_at=t4), source=src
        )
        assert r4.occurrences_withdrawn == 1
        statuses_t4 = dict(
            db.execute(
                """
                SELECT o.original_starts_on, o.status
                FROM termine.occurrence o
                JOIN termine.event e ON e.id = o.event_id
                WHERE e.title = 'Stadtführung'
                """
            ).fetchall()
        )
        assert statuses_t4 == {
            date(2027, 2, 10): "withdrawn",
            date(2027, 2, 17): "withdrawn",
            date(2027, 2, 24): "confirmed",
        }

    def test_series_losing_rule_withdraws_dropped_dates_and_keeps_starts_clean(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Findings 2 & 6a: dropping a series rule withdraws dropped dates without polluting starts."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_club", default_category="vereine")
        t0 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)

        series = termine_helpers.make_record(
            "club-abend",
            "Abend",
            termine_helpers.berlin_dt(2027, 1, 7, 18, 0),
            rule="FREQ=WEEKLY;BYDAY=TH;COUNT=4",
        )
        anchors = [
            termine_helpers.make_record(
                f"anchor-{i}",
                f"Termin {i}",
                termine_helpers.berlin_dt(2027, 2, i, 18, 0),
            )
            for i in range(1, 7)
        ]
        load_reading(
            db, termine_helpers.make_reading([series, *anchors], fetched_at=t0), source=src
        )

        single = termine_helpers.make_record(
            "club-abend",
            "Abend",
            termine_helpers.berlin_dt(2027, 1, 7, 18, 0),
            rule=None,
        )
        t1 = t0 + timedelta(hours=3)
        r1 = load_reading(
            db, termine_helpers.make_reading([single, *anchors], fetched_at=t1), source=src
        )
        assert r1.held is False
        assert r1.occurrences_withdrawn == 0

        # source_record.starts must never carry undeclared internal bookkeeping keys.
        starts_row = db.execute(
            "SELECT starts FROM termine.source_record WHERE key = 'club-abend'"
        ).fetchone()
        assert starts_row is not None
        assert "_missing_slots" not in starts_row[0]

        t2 = t1 + timedelta(hours=8)
        r2 = load_reading(
            db, termine_helpers.make_reading([single, *anchors], fetched_at=t2), source=src
        )
        assert r2.held is False
        assert r2.occurrences_withdrawn == 3

        statuses = db.execute(
            """
            SELECT o.original_starts_on, o.status
            FROM termine.occurrence o
            JOIN termine.event e ON e.id = o.event_id
            WHERE e.title = 'Abend'
            ORDER BY o.original_starts_on
            """
        ).fetchall()
        assert statuses == [
            (date(2027, 1, 7), "confirmed"),
            (date(2027, 1, 14), "withdrawn"),
            (date(2027, 1, 21), "withdrawn"),
            (date(2027, 1, 28), "withdrawn"),
        ]

    def test_moved_interval_of_multi_interval_event_updates_in_place(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Finding 3: moving one interval of a multi-interval event updates it with changed_from."""
        db = make_termine_db()
        src = termine_helpers.make_source(
            "neubach_tourismus", fmt="destination_one", default_category="veranstaltungen"
        )
        t0 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
        t1 = t0 + timedelta(hours=4)
        t2 = t1 + timedelta(hours=8)

        iv1_10 = termine_helpers.make_record(
            "dest-42#2027-02-10T10:00:00+01:00",
            "Kräuterwanderung",
            termine_helpers.berlin_dt(2027, 2, 10, 10, 0),
            event_key="dest-42",
        )
        iv2 = termine_helpers.make_record(
            "dest-42#2027-02-17T10:00:00+01:00",
            "Kräuterwanderung",
            termine_helpers.berlin_dt(2027, 2, 17, 10, 0),
            event_key="dest-42",
        )
        load_reading(db, termine_helpers.make_reading([iv1_10, iv2], fetched_at=t0), source=src)

        iv1_11 = termine_helpers.make_record(
            "dest-42#2027-02-10T11:00:00+01:00",
            "Kräuterwanderung",
            termine_helpers.berlin_dt(2027, 2, 10, 11, 0),
            event_key="dest-42",
        )
        r1 = load_reading(
            db, termine_helpers.make_reading([iv1_11, iv2], fetched_at=t1), source=src
        )
        assert r1.held is False
        assert r1.occurrences_created == 0
        assert r1.occurrences_updated == 1

        rows = db.execute(
            """
            SELECT original_starts_on, original_start_time, starts_at, status, changed_at, changed_from
            FROM termine.occurrence
            ORDER BY original_starts_on
            """
        ).fetchall()
        assert len(rows) == 2
        assert rows[0][0] == date(2027, 2, 10)
        assert rows[0][1] == time(11, 0)  # the slot follows what the source lists
        assert rows[0][2].astimezone(BERLIN).hour == 11
        assert rows[0][3] == "confirmed"
        assert rows[0][4] == t1
        assert rows[0][5] is not None
        assert rows[0][5]["starts_at"].endswith("T10:00:00+01:00")

        # Repeat reading 8 hours later stays at 2 confirmed rows with zero withdrawals or updates.
        r2 = load_reading(
            db, termine_helpers.make_reading([iv1_11, iv2], fetched_at=t2), source=src
        )
        assert r2.occurrences_created == 0
        assert r2.occurrences_updated == 0
        assert r2.occurrences_withdrawn == 0
        assert db.execute("SELECT count(*) FROM termine.occurrence").fetchone() == (2,)

    def test_series_time_change_does_not_duplicate_past_dates(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Finding 4: shifting a series running since before today must not duplicate past dates."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_club", default_category="vereine")
        t0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        t1 = datetime(2026, 12, 25, 14, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)

        # 4 past Thursdays (Dec 3, 10, 17, 24) + 4 coming Thursdays (Dec 31, Jan 7, 14, 21).
        rec_18 = termine_helpers.make_record(
            "club-training",
            "Training",
            termine_helpers.berlin_dt(2026, 12, 3, 18, 0),
            rule="FREQ=WEEKLY;BYDAY=TH;COUNT=8",
        )
        load_reading(db, termine_helpers.make_reading([rec_18], fetched_at=t0), source=src)
        assert db.execute("SELECT count(*) FROM termine.occurrence").fetchone() == (8,)

        rec_19 = termine_helpers.make_record(
            "club-training",
            "Training",
            termine_helpers.berlin_dt(2026, 12, 3, 19, 0),
            rule="FREQ=WEEKLY;BYDAY=TH;COUNT=8",
        )
        r1 = load_reading(db, termine_helpers.make_reading([rec_19], fetched_at=t1), source=src)
        assert r1.held is False
        assert r1.occurrences_created == 0
        assert r1.occurrences_updated == 4

        rows = db.execute(
            "SELECT starts_on, starts_at, status, changed_from FROM termine.occurrence ORDER BY starts_on, starts_at"
        ).fetchall()
        assert len(rows) == 8
        # Each of the 8 Thursdays appears exactly once: 4 past at 18:00, 4 coming at 19:00.
        assert len({r[0] for r in rows}) == 8
        past_rows = rows[:4]
        coming_rows = rows[4:]
        assert all(r[1].astimezone(BERLIN).hour == 18 and r[3] is None for r in past_rows)
        assert all(
            r[1].astimezone(BERLIN).hour == 19
            and r[3] is not None
            and r[3]["starts_at"].endswith("T18:00:00+01:00")
            for r in coming_rows
        )

        # Re-loading at t2 remains completely idempotent.
        r2 = load_reading(db, termine_helpers.make_reading([rec_19], fetched_at=t2), source=src)
        assert r2.occurrences_created == 0
        assert r2.occurrences_updated == 0
        assert db.execute("SELECT count(*) FROM termine.occurrence").fetchone() == (8,)
