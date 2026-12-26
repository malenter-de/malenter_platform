"""Unit tests for transactional loading, idempotency, identity, Changes table and held states."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest

from event_feeds import State, reading_to_json
from termine.identity import compute_public_id
from termine.load import load_reading, load_reading_json
from termine.unfold import is_change_recent

pytestmark = pytest.mark.unit


class TestIdempotencyAndIdentity:
    """Requirements 3 & 4: transactional load, idempotent re-load and rebuild-stable public_id."""

    def test_same_reading_twice_changes_nothing_but_run_log(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t1 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        reading = termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "ALLRIS-Sitzung-401",
                    "Hauptausschuss",
                    termine_helpers.berlin_dt(2027, 1, 21, 18, 0),
                ),
                termine_helpers.make_record(
                    "ALLRIS-Sitzung-402",
                    "Bauausschuss",
                    termine_helpers.berlin_dt(2027, 2, 11, 18, 0),
                ),
            ],
            fetched_at=t1,
        )
        raw_json = reading_to_json(reading)

        r1 = load_reading_json(db, raw_json, source=src)
        assert r1.held is False
        assert r1.events_created == 2
        assert r1.occurrences_created == 2
        snap_after_first = db.snapshot_tables()

        r2 = load_reading_json(db, raw_json, source=src)
        assert r2.held is False
        assert r2.events_created == 0
        assert r2.events_updated == 0
        assert r2.occurrences_created == 0
        assert r2.occurrences_updated == 0
        assert r2.occurrences_withdrawn == 0
        assert db.snapshot_tables() == snap_after_first
        assert db.execute("SELECT count(*) FROM termine.run").fetchone() == (2,)

    def test_empty_and_reload_reproduces_identical_public_ids(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        src = termine_helpers.make_source(
            "tourismus", fmt="destination_one", default_category="veranstaltungen"
        )
        t1 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        reading = termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "e_100#2027-05-06T17:00:00+02:00",
                    "Konzert am See",
                    termine_helpers.berlin_dt(2027, 5, 6, 17, 0),
                    event_key="e_100",
                    licence="CC-BY-SA-4.0",
                ),
                termine_helpers.make_record(
                    "e_100#2027-06-03T17:00:00+02:00",
                    "Konzert am See",
                    termine_helpers.berlin_dt(2027, 6, 3, 17, 0),
                    event_key="e_100",
                    licence="CC-BY-SA-4.0",
                ),
                termine_helpers.make_record(
                    "e_200#2027-04-10",
                    "Frühlingsmarkt",
                    date(2027, 4, 10),
                    event_key="e_200",
                ),
            ],
            fetched_at=t1,
        )
        raw_json = reading_to_json(reading)

        db1 = make_termine_db()
        load_reading_json(db1, raw_json, source=src)
        ids1 = db1.execute("SELECT title, public_id FROM termine.event ORDER BY title").fetchall()

        db2 = make_termine_db()
        load_reading_json(db2, raw_json, source=src)
        ids2 = db2.execute("SELECT title, public_id FROM termine.event ORDER BY title").fetchall()

        assert ids1 == ids2
        assert len(ids1) == 2
        by_title = dict(ids1)
        assert by_title["Konzert am See"] == compute_public_id("tourismus", "e_100")
        assert isinstance(by_title["Konzert am See"], uuid.UUID)
        assert by_title["Konzert am See"].version == 5
        assert by_title["Frühlingsmarkt"] == compute_public_id("tourismus", "e_200")


class TestChangesTable:
    """Requirement 5: one explicit test per row of the 'Changes' table in the contract."""

    def test_row1_new_record_direct_vs_proposal_lane(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        direct_src = termine_helpers.make_source("neubach_rat", lane="direct")
        prop_src = termine_helpers.make_source("neubach_page", fmt="page", lane="proposal")
        rec = termine_helpers.make_record(
            "ALLRIS-Sitzung-501",
            "Gemeindevertretung",
            termine_helpers.berlin_dt(2027, 3, 10, 19, 0),
        )

        r_direct = load_reading(db, termine_helpers.make_reading([rec]), source=direct_src)
        assert r_direct.events_created == 1
        assert r_direct.occurrences_created == 1
        ev = db.execute("SELECT council_meeting, released_by FROM termine.event").fetchone()
        assert ev == ("501", "source")

        r_prop = load_reading(
            db,
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "p1", "Dorffest", termine_helpers.berlin_dt(2027, 6, 1, 15, 0)
                    )
                ]
            ),
            source=prop_src,
        )
        assert r_prop.events_created == 0
        assert r_prop.occurrences_created == 0
        assert any(f.code == "proposal_lane_deferred" for f in r_prop.findings)
        assert db.execute("SELECT count(*) FROM termine.event").fetchone() == (1,)

    def test_row2_title_time_and_place_changes_recorded_in_changed_from(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t1 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

        load_reading(
            db,
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "ALLRIS-Sitzung-601",
                        "Hauptausschuss",
                        termine_helpers.berlin_dt(2027, 1, 21, 18, 0),
                        location_text="Sitzungssaal",
                    )
                ],
                fetched_at=t1,
            ),
            source=src,
        )

        r2 = load_reading(
            db,
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "ALLRIS-Sitzung-601",
                        "Haupt- und Finanzausschuss",
                        termine_helpers.berlin_dt(2027, 1, 21, 19, 0),
                        location_text="Klönzimmer",
                    )
                ],
                fetched_at=t2,
            ),
            source=src,
        )
        assert r2.events_updated == 1
        assert r2.occurrences_updated == 1

        occ = db.execute(
            """
            SELECT original_starts_on, original_start_time, starts_on, starts_at,
                   changed_at, changed_from
            FROM termine.occurrence
            """
        ).fetchone()
        assert occ is not None
        assert occ[0] == date(2027, 1, 21)
        assert occ[1] == time(19, 0)  # the slot follows what the source lists
        assert occ[2] == date(2027, 1, 21)
        assert occ[3] == termine_helpers.berlin_dt(2027, 1, 21, 19, 0).at
        assert occ[4] == t2
        assert occ[5] == {
            "starts_on": None,
            "starts_at": "2027-01-21T18:00:00+01:00",
            "place": "Sitzungssaal",
            "title": "Hauptausschuss",
        }
        assert is_change_recent(occ[4], as_of=t2 + timedelta(days=14)) is True
        assert is_change_recent(occ[4], as_of=t2 + timedelta(days=15)) is False

    def test_row3_source_says_cancelled(self, make_termine_db: Any, termine_helpers: Any) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t1 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

        load_reading(
            db,
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "m1", "Bauausschuss", termine_helpers.berlin_dt(2027, 2, 11, 18, 0)
                    )
                ],
                fetched_at=t1,
            ),
            source=src,
        )
        load_reading(
            db,
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "m1",
                        "Bauausschuss",
                        termine_helpers.berlin_dt(2027, 2, 11, 18, 0),
                        status="cancelled",
                    )
                ],
                fetched_at=t2,
            ),
            source=src,
        )
        assert db.execute("SELECT status FROM termine.occurrence").fetchone() == ("cancelled",)

    def test_rows4_and_5_missing_once_then_under_6h_then_withdrawn_then_back_same_identity(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Missing 1x changes nothing; <6h stays confirmed; >=6h withdraws; back again confirms with same id."""
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        rec_a = termine_helpers.make_record(
            "m-a", "Ausschuss A", termine_helpers.berlin_dt(2027, 2, 10, 18, 0)
        )
        rec_b = termine_helpers.make_record(
            "m-b", "Ausschuss B", termine_helpers.berlin_dt(2027, 2, 17, 18, 0)
        )
        rec_c = termine_helpers.make_record(
            "m-c", "Ausschuss C", termine_helpers.berlin_dt(2027, 2, 24, 18, 0)
        )

        t0 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
        load_reading(
            db, termine_helpers.make_reading([rec_a, rec_b, rec_c], fetched_at=t0), source=src
        )
        orig_event = db.execute(
            "SELECT id, public_id FROM termine.event WHERE title = 'Ausschuss A'"
        ).fetchone()
        assert orig_event is not None

        t1 = t0 + timedelta(hours=3)
        r1 = load_reading(
            db, termine_helpers.make_reading([rec_b, rec_c], fetched_at=t1), source=src
        )
        assert r1.occurrences_withdrawn == 0
        assert db.execute(
            "SELECT status FROM termine.occurrence WHERE event_id = %s", (orig_event[0],)
        ).fetchone() == ("confirmed",)
        assert db.execute(
            "SELECT missing_since FROM termine.source_record WHERE key = 'm-a'"
        ).fetchone() == (t1,)

        t2 = t1 + timedelta(hours=5)
        r2 = load_reading(
            db, termine_helpers.make_reading([rec_b, rec_c], fetched_at=t2), source=src
        )
        assert r2.occurrences_withdrawn == 0
        assert db.execute(
            "SELECT status FROM termine.occurrence WHERE event_id = %s", (orig_event[0],)
        ).fetchone() == ("confirmed",)

        t3 = t1 + timedelta(hours=6)
        r3 = load_reading(
            db, termine_helpers.make_reading([rec_b, rec_c], fetched_at=t3), source=src
        )
        assert r3.occurrences_withdrawn == 1
        assert db.execute(
            "SELECT status FROM termine.occurrence WHERE event_id = %s", (orig_event[0],)
        ).fetchone() == ("withdrawn",)

        t4 = t3 + timedelta(hours=3)
        r4 = load_reading(
            db, termine_helpers.make_reading([rec_a, rec_b, rec_c], fetched_at=t4), source=src
        )
        assert r4.events_created == 0
        assert r4.occurrences_updated == 1
        back_event = db.execute(
            "SELECT id, public_id FROM termine.event WHERE title = 'Ausschuss A'"
        ).fetchone()
        assert back_event == orig_event
        assert db.execute(
            "SELECT status FROM termine.occurrence WHERE event_id = %s", (orig_event[0],)
        ).fetchone() == ("confirmed",)
        assert db.execute(
            "SELECT missing_since FROM termine.source_record WHERE key = 'm-a'"
        ).fetchone() == (None,)

    def test_row6_past_date_missing_changes_nothing(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        past_rec = termine_helpers.make_record(
            "m-past", "Vergangene Sitzung", termine_helpers.berlin_dt(2026, 12, 20, 18, 0)
        )
        future_rec = termine_helpers.make_record(
            "m-future", "Kommende Sitzung", termine_helpers.berlin_dt(2027, 2, 10, 18, 0)
        )

        t0 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
        load_reading(
            db, termine_helpers.make_reading([past_rec, future_rec], fetched_at=t0), source=src
        )

        t1 = t0 + timedelta(hours=3)
        t2 = t1 + timedelta(hours=8)
        load_reading(db, termine_helpers.make_reading([future_rec], fetched_at=t1), source=src)
        r2 = load_reading(db, termine_helpers.make_reading([future_rec], fetched_at=t2), source=src)
        assert r2.occurrences_withdrawn == 0
        assert db.execute(
            "SELECT missing_since FROM termine.source_record WHERE key = 'm-past'"
        ).fetchone() == (None,)
        past_ev_id = db.execute(
            "SELECT id FROM termine.event WHERE title = 'Vergangene Sitzung'"
        ).fetchone()
        assert past_ev_id is not None
        assert db.execute(
            "SELECT status FROM termine.occurrence WHERE event_id = %s", (past_ev_id[0],)
        ).fetchone() == ("confirmed",)

    def test_incomplete_paginated_reading_never_marks_missing_as_withdrawn(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_tribe", fmt="tribe")
        rec_a = termine_helpers.make_record(
            "t1", "Termin 1", termine_helpers.berlin_dt(2027, 2, 10, 18, 0)
        )
        rec_b = termine_helpers.make_record(
            "t2", "Termin 2", termine_helpers.berlin_dt(2027, 2, 17, 18, 0)
        )

        t0 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
        load_reading(
            db,
            termine_helpers.make_reading([rec_a, rec_b], fetched_at=t0, complete=True),
            source=src,
        )

        t1 = t0 + timedelta(hours=8)
        r = load_reading(
            db, termine_helpers.make_reading([rec_a], fetched_at=t1, complete=False), source=src
        )
        assert r.held is False
        assert any(f.code == "incomplete_reading" for f in r.findings)
        assert db.execute(
            "SELECT missing_since FROM termine.source_record WHERE key = 't2'"
        ).fetchone() == (None,)


class TestHeldReadings:
    """Requirement 6: every non-ok state and >50% missing coming dates hold and write a report."""

    @pytest.mark.parametrize(
        "bad_state",
        ["empty", "unreadable", "not_a_calendar", "refused", "unreachable"],
    )
    def test_every_non_ok_state_holds_changes_nothing_and_reports(
        self,
        make_termine_db: Any,
        termine_helpers: Any,
        bad_state: State,
    ) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t1 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
        load_reading(
            db,
            termine_helpers.make_reading(
                [
                    termine_helpers.make_record(
                        "m1", "Hauptausschuss", termine_helpers.berlin_dt(2027, 1, 21, 18, 0)
                    )
                ],
                fetched_at=t1,
            ),
            source=src,
        )
        before = db.snapshot_tables()

        t2 = t1 + timedelta(hours=3)
        bad_reading = termine_helpers.make_reading([], fetched_at=t2, state=bad_state)
        report = load_reading(db, bad_reading, source=src)

        assert report.held is True
        assert report.state == bad_state
        assert report.held_reason == f"reading state is {bad_state}"
        assert any(f.code == f"reading_{bad_state}" for f in report.findings)
        assert db.snapshot_tables() == before

        run_row = db.execute(
            "SELECT state, held, held_reason FROM termine.run ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert run_row == (bad_state, True, f"reading state is {bad_state}")

    def test_more_than_half_coming_dates_missing_holds_and_reports(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        recs = [
            termine_helpers.make_record(
                f"m{i}", f"Sitzung {i}", termine_helpers.berlin_dt(2027, 2, i, 18, 0)
            )
            for i in range(1, 5)
        ]
        t1 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
        load_reading(db, termine_helpers.make_reading(recs, fetched_at=t1), source=src)
        before = db.snapshot_tables()

        t2 = t1 + timedelta(hours=3)
        held_report = load_reading(
            db, termine_helpers.make_reading(recs[:1], fetched_at=t2), source=src
        )
        assert held_report.held is True
        assert held_report.held_reason is not None and "3/4" in held_report.held_reason
        assert any(f.code == "majority_missing" for f in held_report.findings)
        assert db.snapshot_tables() == before

        t3 = t2 + timedelta(hours=3)
        ok_report = load_reading(
            db, termine_helpers.make_reading(recs[:2], fetched_at=t3), source=src
        )
        assert ok_report.held is False


class TestSeriesUpdatesAndAtomicity:
    """Subsequent RECURRENCE-ID moves, EXDATE cancellations, and transactional rollback."""

    def test_later_recurrence_id_move_and_exdate_update_stored_series(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")
        t1 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        t2 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)

        master_v1 = termine_helpers.make_record(
            "ALLRIS-Sitzung-801",
            "Ortsbeirat",
            termine_helpers.berlin_dt(2027, 3, 4, 19, 0),
            rule="FREQ=MONTHLY;BYDAY=1TH;COUNT=3",
        )
        load_reading(db, termine_helpers.make_reading([master_v1], fetched_at=t1), source=src)

        # Reading 2: move April 1 to April 8 via RECURRENCE-ID and exclude May 6 via EXDATE.
        master_v2 = termine_helpers.make_record(
            "ALLRIS-Sitzung-801",
            "Ortsbeirat",
            termine_helpers.berlin_dt(2027, 3, 4, 19, 0),
            rule="FREQ=MONTHLY;BYDAY=1TH;COUNT=3",
            exdates=(termine_helpers.berlin_dt(2027, 5, 6, 19, 0),),
        )
        override_v2 = termine_helpers.make_record(
            "ALLRIS-Sitzung-801#2027-04-01T19:00:00+02:00",
            "Ortsbeirat",
            termine_helpers.berlin_dt(2027, 4, 8, 19, 0),
            event_key="ALLRIS-Sitzung-801",
            recurrence_id=termine_helpers.berlin_dt(2027, 4, 1, 19, 0),
        )
        r2 = load_reading(
            db, termine_helpers.make_reading([master_v2, override_v2], fetched_at=t2), source=src
        )
        assert r2.occurrences_updated == 2

        rows = db.execute(
            """
            SELECT original_starts_on, starts_on, status, changed_at, changed_from
            FROM termine.occurrence
            ORDER BY original_starts_on
            """
        ).fetchall()
        assert len(rows) == 3
        assert rows[0][:3] == (date(2027, 3, 4), date(2027, 3, 4), "confirmed")
        assert rows[1][:4] == (date(2027, 4, 1), date(2027, 4, 8), "confirmed", t2)
        assert rows[1][4]["starts_on"] == "2027-04-01"
        assert rows[2][:3] == (date(2027, 5, 6), date(2027, 5, 6), "cancelled")

    def test_mid_load_failure_rolls_back_entire_transaction(
        self,
        make_termine_db: Any,
        termine_helpers: Any,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from termine import load as load_mod

        db = make_termine_db()
        src = termine_helpers.make_source("neubach_rat")

        def _boom(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("simulated mid-load failure")

        monkeypatch.setattr(load_mod, "reconcile_event_group", _boom)
        reading = termine_helpers.make_reading(
            [
                termine_helpers.make_record(
                    "ALLRIS-Sitzung-999", "Sitzung", termine_helpers.berlin_dt(2027, 3, 1, 18, 0)
                )
            ]
        )
        with pytest.raises(RuntimeError, match="simulated mid-load failure"):
            load_reading(db, reading, source=src)

        assert db.execute("SELECT count(*) FROM termine.run").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM termine.source_record").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM termine.event").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM termine.occurrence").fetchone() == (0,)

    def test_same_reading_twice_event_in_autumn_dst_fold_changes_nothing(
        self, make_termine_db: Any, termine_helpers: Any
    ) -> None:
        """Finding 1: an event starting or ending in the repeated autumn DST hour is idempotent."""
        from zoneinfo import ZoneInfo

        from event_feeds import LocalDateTime

        berlin = ZoneInfo("Europe/Berlin")
        db = make_termine_db()
        src = termine_helpers.make_source("neubach_club", default_category="vereine")
        t1 = datetime(2027, 10, 1, 10, 0, tzinfo=UTC)
        t2 = datetime(2027, 10, 1, 16, 0, tzinfo=UTC)

        # Ends at 2027-10-31 02:00 CEST (fold=0) and another starts at 02:30 CEST (fold=0).
        ev_end_fold = termine_helpers.make_record(
            "club-herbst",
            "Tanz in den Herbst",
            LocalDateTime(at=datetime(2027, 10, 30, 20, 0, tzinfo=berlin), zone="Europe/Berlin"),
            end=LocalDateTime(
                at=datetime(2027, 10, 31, 2, 0, tzinfo=berlin, fold=0), zone="Europe/Berlin"
            ),
        )
        ev_start_fold = termine_helpers.make_record(
            "club-nacht",
            "Nachtwanderung",
            LocalDateTime(
                at=datetime(2027, 10, 31, 2, 30, tzinfo=berlin, fold=0), zone="Europe/Berlin"
            ),
            end=LocalDateTime(at=datetime(2027, 10, 31, 4, 0, tzinfo=berlin), zone="Europe/Berlin"),
        )

        r1 = load_reading(
            db,
            termine_helpers.make_reading([ev_end_fold, ev_start_fold], fetched_at=t1),
            source=src,
        )
        assert r1.events_created == 2
        snap = db.snapshot_tables()

        r2 = load_reading(
            db,
            termine_helpers.make_reading([ev_end_fold, ev_start_fold], fetched_at=t1),
            source=src,
        )
        assert r2.events_updated == 0
        assert r2.occurrences_updated == 0
        assert db.snapshot_tables() == snap

        # Even at a later fetched_at, no occurrence is marked changed.
        r3 = load_reading(
            db,
            termine_helpers.make_reading([ev_end_fold, ev_start_fold], fetched_at=t2),
            source=src,
        )
        assert r3.events_updated == 0
        assert r3.occurrences_updated == 0
        assert db.execute(
            "SELECT count(*) FROM termine.occurrence WHERE changed_at IS NOT NULL"
        ).fetchone() == (0,)
