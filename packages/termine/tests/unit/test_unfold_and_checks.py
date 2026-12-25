"""Unit tests for series unfolding, DST stability, exceptions, overrides and single-date checks."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from event_feeds import LocalDateTime
from termine.unfold import unfold_event_group

pytestmark = pytest.mark.unit

AS_OF = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


class TestSeriesUnfolding:
    """Requirement 7: 18-month unfolding, EXDATE, RECURRENCE-ID and DST wall-clock preservation."""

    def test_weekly_series_unfolds_for_18_months_and_keeps_18_00_across_dst(
        self, termine_helpers: Any
    ) -> None:
        """18:00 stays 18:00 local across spring (+01->+02) and autumn (+02->+01) DST changes."""
        rec = termine_helpers.make_record(
            "club-weekly",
            "Vereinsabend",
            termine_helpers.berlin_dt(2027, 1, 7, 18, 0),
            end=termine_helpers.berlin_dt(2027, 1, 7, 20, 0),
            rule="FREQ=WEEKLY;BYDAY=TH",
        )
        occs, findings, _ = unfold_event_group([rec], source_id="club", as_of=AS_OF)

        assert findings == []
        # 2027-01-07 through 2028-06-25 is ~77 Thursdays.
        assert 74 <= len(occs) <= 78
        assert occs[0].starts_on == date(2027, 1, 7)
        assert occs[-1].starts_on <= date(2028, 6, 25)
        assert occs[-1].starts_on >= date(2028, 6, 15)

        # Verify wall-clock 18:00–20:00 in Europe/Berlin on BOTH sides of spring & autumn DST.
        berlin = ZoneInfo("Europe/Berlin")
        winter_before = next(o for o in occs if o.starts_on == date(2027, 3, 25))
        summer_after = next(o for o in occs if o.starts_on == date(2027, 4, 1))
        summer_late = next(o for o in occs if o.starts_on == date(2027, 10, 28))
        winter_after = next(o for o in occs if o.starts_on == date(2027, 11, 4))

        for occ, expected_offset in (
            (winter_before, timedelta(hours=1)),
            (summer_after, timedelta(hours=2)),
            (summer_late, timedelta(hours=2)),
            (winter_after, timedelta(hours=1)),
        ):
            assert occ.starts_at is not None and occ.ends_at is not None
            local_start = occ.starts_at.astimezone(berlin)
            local_end = occ.ends_at.astimezone(berlin)
            assert (local_start.hour, local_start.minute) == (18, 0)
            assert (local_end.hour, local_end.minute) == (20, 0)
            assert local_start.utcoffset() == expected_offset
            assert local_end.utcoffset() == expected_offset

    def test_exdate_and_recurrence_id_override_are_kept(self, termine_helpers: Any) -> None:
        """EXDATE drops excluded dates; RECURRENCE-ID moves one occurrence while keeping original slot."""
        master = termine_helpers.make_record(
            "ALLRIS-Sitzung-403",
            "Ortsbeirat Oberneubach",
            termine_helpers.berlin_dt(2027, 3, 4, 19, 0),
            rule="FREQ=MONTHLY;BYDAY=1TH;COUNT=4",
            exdates=(termine_helpers.berlin_dt(2027, 5, 6, 19, 0),),
        )
        moved = termine_helpers.make_record(
            "ALLRIS-Sitzung-403#2027-04-01T19:00:00+02:00",
            "Ortsbeirat Oberneubach (verlegt)",
            termine_helpers.berlin_dt(2027, 4, 8, 19, 0),
            event_key="ALLRIS-Sitzung-403",
            recurrence_id=termine_helpers.berlin_dt(2027, 4, 1, 19, 0),
            location_text="Dorfgemeinschaftshaus",
        )
        occs, findings, excluded = unfold_event_group([master, moved], source_id="rat", as_of=AS_OF)
        assert findings == []
        assert (date(2027, 5, 6), time(19, 0)) in excluded

        # Expected 3 occurrences: Mar 4, Apr 1->Apr 8 (moved), Jun 3 (May 6 excluded).
        assert [o.starts_on for o in occs] == [
            date(2027, 3, 4),
            date(2027, 4, 8),
            date(2027, 6, 3),
        ]
        moved_occ = occs[1]
        assert moved_occ.original_starts_on == date(2027, 4, 1)
        assert moved_occ.original_start_time == time(19, 0)
        assert moved_occ.starts_on == date(2027, 4, 8)
        assert moved_occ.location_text == "Dorfgemeinschaftshaus"

    def test_date_only_exdate_excludes_timed_series_occurrence_and_until_utc_works(
        self, termine_helpers: Any
    ) -> None:
        """destination.one-style date-only EXDATE and UTC UNTIL work on timed series."""
        rec = termine_helpers.make_record(
            "e_2002#2027-04-22T08:00:00+02:00",
            "Wochenmarkt",
            termine_helpers.berlin_dt(2027, 4, 22, 8, 0),
            end=termine_helpers.berlin_dt(2027, 4, 22, 13, 0),
            event_key="e_2002",
            rule="FREQ=WEEKLY;INTERVAL=1;BYDAY=TH;UNTIL=20270513T160000Z",
            exdates=(date(2027, 5, 6),),
        )
        occs, findings, _ = unfold_event_group([rec], source_id="tourismus", as_of=AS_OF)
        assert findings == []
        assert [o.starts_on for o in occs] == [
            date(2027, 4, 22),
            date(2027, 4, 29),
            date(2027, 5, 13),
        ]

    def test_rdate_and_multiday_whole_day_series(self, termine_helpers: Any) -> None:
        """RDATE adds explicit extra dates; whole-day multi-day events set inclusive ends_on."""
        rec = termine_helpers.make_record(
            "festival",
            "Dorffest",
            date(2027, 7, 2),
            end=date(2027, 7, 4),
            dates=(date(2027, 8, 13),),
        )
        occs, findings, _ = unfold_event_group([rec], source_id="dorf", as_of=AS_OF)
        assert findings == []
        assert len(occs) == 2
        assert occs[0].starts_on == date(2027, 7, 2)
        assert occs[0].ends_on == date(2027, 7, 4)
        assert occs[0].starts_at is None
        assert occs[1].starts_on == date(2027, 8, 13)
        assert occs[1].ends_on == date(2027, 8, 15)


class TestSingleDateChecks:
    """Requirement 8: every single-date check from 'What is checked' reports and acts as specified."""

    def test_empty_title_drops_date_and_reports(self, termine_helpers: Any) -> None:
        rec = termine_helpers.make_record("k1", "   ", termine_helpers.berlin_dt(2027, 2, 1, 18, 0))
        occs, findings, _ = unfold_event_group([rec], source_id="src", as_of=AS_OF)
        assert occs == []
        assert [f.code for f in findings] == ["missing_title"]

    def test_missing_source_drops_date_and_reports(self, termine_helpers: Any) -> None:
        rec = termine_helpers.make_record(
            "k1", "Sitzung", termine_helpers.berlin_dt(2027, 2, 1, 18, 0)
        )
        occs, findings, _ = unfold_event_group([rec], source_id="", as_of=AS_OF)
        assert occs == []
        assert [f.code for f in findings] == ["missing_source"]

    def test_wrong_timezone_drops_date_and_reports(self, termine_helpers: Any) -> None:
        ny_tz = ZoneInfo("America/New_York")
        ny_start = LocalDateTime(
            at=datetime(2027, 2, 1, 18, 0, tzinfo=ny_tz), zone="America/New_York"
        )
        rec = termine_helpers.make_record("k-ny", "Remote Talk", ny_start)
        occs, findings, _ = unfold_event_group([rec], source_id="src", as_of=AS_OF)
        assert occs == []
        assert [f.code for f in findings] == ["wrong_timezone"]

    def test_end_before_start_drops_only_end_and_reports(self, termine_helpers: Any) -> None:
        rec = termine_helpers.make_record(
            "k-back",
            "Konzert",
            termine_helpers.berlin_dt(2027, 2, 1, 20, 0),
            end=termine_helpers.berlin_dt(2027, 2, 1, 18, 0),
        )
        occs, findings, _ = unfold_event_group([rec], source_id="src", as_of=AS_OF)
        assert len(occs) == 1
        assert occs[0].ends_at is None
        assert [f.code for f in findings] == ["end_before_start"]

    def test_end_equal_to_start_drops_only_end_and_reports(self, termine_helpers: Any) -> None:
        """Parish-style services where DTEND == DTSTART keep the date and drop the end time."""
        rec = termine_helpers.make_record(
            "k-zero",
            "Gottesdienst",
            termine_helpers.berlin_dt(2027, 2, 7, 10, 0),
            end=termine_helpers.berlin_dt(2027, 2, 7, 10, 0),
        )
        occs, findings, _ = unfold_event_group([rec], source_id="kirche", as_of=AS_OF)
        assert len(occs) == 1
        assert occs[0].ends_at is None
        assert [f.code for f in findings] == ["end_equals_start"]

    def test_start_beyond_two_years_drops_date_and_reports(self, termine_helpers: Any) -> None:
        rec = termine_helpers.make_record(
            "k-far", "Zukunft", termine_helpers.berlin_dt(2029, 3, 1, 18, 0)
        )
        occs, findings, _ = unfold_event_group([rec], source_id="src", as_of=AS_OF)
        assert occs == []
        assert [f.code for f in findings] == ["start_beyond_two_years"]

    def test_start_more_than_two_years_past_drops_date_and_reports(
        self, termine_helpers: Any
    ) -> None:
        rec = termine_helpers.make_record(
            "k-old", "Archiv", termine_helpers.berlin_dt(2024, 1, 1, 18, 0)
        )
        occs, findings, _ = unfold_event_group([rec], source_id="src", as_of=AS_OF)
        assert occs == []
        assert [f.code for f in findings] == ["start_too_old"]

    def test_end_over_30_days_after_start_drops_only_end_and_reports(
        self, termine_helpers: Any
    ) -> None:
        """Wrong-year or multi-month entries keep the start and drop the end with a report."""
        rec_timed = termine_helpers.make_record(
            "k-year-typo",
            "Jahreshauptversammlung",
            termine_helpers.berlin_dt(2027, 3, 12, 19, 0),
            end=termine_helpers.berlin_dt(2028, 3, 12, 21, 0),
        )
        occs_t, findings_t, _ = unfold_event_group([rec_timed], source_id="dorf", as_of=AS_OF)
        assert len(occs_t) == 1
        assert occs_t[0].ends_at is None
        assert [f.code for f in findings_t] == ["end_too_far"]

        rec_date = termine_helpers.make_record(
            "k-eleven-months",
            "Monatstreffen",
            date(2027, 1, 15),
            end=date(2027, 12, 15),
        )
        occs_d, findings_d, _ = unfold_event_group([rec_date], source_id="dorf", as_of=AS_OF)
        assert len(occs_d) == 1
        assert occs_d[0].ends_on is None
        assert [f.code for f in findings_d] == ["end_too_far"]
