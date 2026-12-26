"""Single-date checks and domain constants for calendar occurrences.

Implements the single-date checks of ``docs/ideas/calendar.md`` ("What is
checked"): title, expected timezone (``Europe/Berlin`` by default), source,
start strictly before end, start within two years, and end no more than 30 days
after start.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

from event_feeds import EventTime, LocalDateTime

OccurrenceStatus = Literal["confirmed", "tentative", "cancelled", "withdrawn"]

HORIZON_MONTHS = 18
LOOKBACK_DAYS = 60
MAX_END_DAYS = 30
MAX_FUTURE_YEARS = 2
MAX_PAST_YEARS = 2
CHANGE_DISPLAY_DAYS = 14
WITHDRAW_AFTER_HOURS = 6
MAX_SERIES_OCCURRENCES = 2000
MAX_TIMES_PER_DAY = 24
MIN_MISSING_TO_HOLD = 3


@dataclass(frozen=True, slots=True)
class CheckFinding:
    """One structured diagnostic report item produced during validation or loading."""

    code: str
    source_id: str
    record_key: str | None
    message: str
    drops_listed_date: bool = False
    """The source lists the date and it is left out: it is reported, never called missing."""


@dataclass(frozen=True, slots=True)
class UnfoldedOccurrence:
    """One checked, unfolded single date ready to store in ``termine.occurrence``."""

    original_starts_on: date
    original_start_time: time | None
    starts_on: date
    starts_at: datetime | None
    ends_at: datetime | None
    ends_on: date | None
    status: OccurrenceStatus
    location_text: str | None
    record_key: str
    title: str

    @property
    def slot_key(self) -> tuple[date, time | None]:
        """The unique ``(original_starts_on, original_start_time)`` key within an event."""
        return (self.original_starts_on, self.original_start_time)


def map_record_status(status: str) -> OccurrenceStatus:
    """Map an ``event_feeds`` record status to a ``termine.occurrence.status`` code."""
    if status == "cancelled":
        return "cancelled"
    if status == "tentative":
        return "tentative"
    return "confirmed"


def is_coming_occurrence(
    starts_on: date,
    starts_at: datetime | None,
    *,
    as_of: datetime,
    zone: str = "Europe/Berlin",
) -> bool:
    """Return whether an occurrence still lies ahead relative to ``as_of``."""
    if starts_at is not None:
        return starts_at.astimezone(UTC) >= as_of.astimezone(UTC)
    as_of_local_date = as_of.astimezone(ZoneInfo(zone)).date()
    return starts_on >= as_of_local_date


def is_change_recent(changed_at: datetime | None, *, as_of: datetime) -> bool:
    """Return whether a recorded change falls within the 14-day display window."""
    if changed_at is None:
        return False
    delta = as_of - changed_at
    return timedelta(0) <= delta <= timedelta(days=CHANGE_DISPLAY_DAYS)


def check_end_against_start(
    start: EventTime,
    end: EventTime | None,
    *,
    source_id: str,
    record_key: str,
    zone: str,
    findings: list[CheckFinding],
) -> tuple[timedelta | None, int | None]:
    """Validate ``end`` against ``start``; returns ``(timed_duration, whole_day_span)``."""
    if end is None:
        return (None, None)

    if isinstance(start, LocalDateTime) and isinstance(end, LocalDateTime):
        if end.zone != zone:
            findings.append(
                CheckFinding(
                    code="wrong_timezone",
                    source_id=source_id,
                    record_key=record_key,
                    message=(
                        f"end timezone {end.zone!r} does not match expected {zone!r}; end dropped"
                    ),
                )
            )
            return (None, None)
        start_utc = start.at.astimezone(UTC)
        end_utc = end.at.astimezone(UTC)
        if end_utc <= start_utc:
            code = "end_equals_start" if end_utc == start_utc else "end_before_start"
            findings.append(
                CheckFinding(
                    code=code,
                    source_id=source_id,
                    record_key=record_key,
                    message="end does not lie after start; end dropped",
                )
            )
            return (None, None)
        duration = end_utc - start_utc
        if duration > timedelta(days=MAX_END_DAYS):
            findings.append(
                CheckFinding(
                    code="end_too_far",
                    source_id=source_id,
                    record_key=record_key,
                    message=f"end exceeds {MAX_END_DAYS} days after start; end dropped",
                )
            )
            return (None, None)
        return (duration, None)

    if not isinstance(start, LocalDateTime) and not isinstance(end, LocalDateTime):
        if end < start:
            findings.append(
                CheckFinding(
                    code="end_before_start",
                    source_id=source_id,
                    record_key=record_key,
                    message="end date lies before start date; end dropped",
                )
            )
            return (None, None)
        span = (end - start).days
        if span > MAX_END_DAYS:
            findings.append(
                CheckFinding(
                    code="end_too_far",
                    source_id=source_id,
                    record_key=record_key,
                    message=f"end exceeds {MAX_END_DAYS} days after start; end dropped",
                )
            )
            return (None, None)
        return (None, span if span > 0 else None)

    findings.append(
        CheckFinding(
            code="end_type_mismatch",
            source_id=source_id,
            record_key=record_key,
            message="start and end mix date-only and timed values; end dropped",
        )
    )
    return (None, None)


def is_within_two_years(
    starts_on: date,
    starts_at: datetime | None,
    *,
    as_of: datetime,
    tz: ZoneInfo,
    source_id: str,
    record_key: str,
    findings: list[CheckFinding],
) -> bool:
    """Return whether ``(starts_on, starts_at)`` lies within two years of ``as_of``."""
    as_of_local = as_of.astimezone(tz)
    upper_dt = as_of_local + relativedelta(years=MAX_FUTURE_YEARS)
    lower_dt = as_of_local - relativedelta(years=MAX_PAST_YEARS)
    if starts_at is not None:
        start_utc = starts_at.astimezone(UTC)
        if start_utc > upper_dt.astimezone(UTC):
            findings.append(
                CheckFinding(
                    code="start_beyond_two_years",
                    source_id=source_id,
                    record_key=record_key,
                    message=(
                        f"start {starts_on.isoformat()} lies more than "
                        f"{MAX_FUTURE_YEARS} years ahead; date dropped"
                    ),
                    drops_listed_date=True,
                )
            )
            return False
        if start_utc < lower_dt.astimezone(UTC):
            findings.append(
                CheckFinding(
                    code="start_too_old",
                    source_id=source_id,
                    record_key=record_key,
                    message=(
                        f"start {starts_on.isoformat()} lies more than "
                        f"{MAX_PAST_YEARS} years in the past; date dropped"
                    ),
                )
            )
            return False
        return True

    if starts_on > upper_dt.date():
        findings.append(
            CheckFinding(
                code="start_beyond_two_years",
                source_id=source_id,
                record_key=record_key,
                message=(
                    f"start {starts_on.isoformat()} lies more than "
                    f"{MAX_FUTURE_YEARS} years ahead; date dropped"
                ),
                drops_listed_date=True,
            )
        )
        return False
    if starts_on < lower_dt.date():
        findings.append(
            CheckFinding(
                code="start_too_old",
                source_id=source_id,
                record_key=record_key,
                message=(
                    f"start {starts_on.isoformat()} lies more than "
                    f"{MAX_PAST_YEARS} years in the past; date dropped"
                ),
            )
        )
        return False
    return True
