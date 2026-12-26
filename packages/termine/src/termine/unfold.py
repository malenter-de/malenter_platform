"""DST-safe RFC 5545 series unfolding for calendar event groups.

Unfolds recurrence rules into single occurrences for 18 months ahead (60 days
back for long-running series), keeping wall-clock times stable across summer
and winter time changes, honouring ``EXDATE`` exceptions and ``RECURRENCE-ID``
single moved or cancelled dates.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta
from dateutil.rrule import rrulestr

from event_feeds import EventRecord, EventTime, LocalDateTime
from termine.checks import (
    CHANGE_DISPLAY_DAYS,
    HORIZON_MONTHS,
    LOOKBACK_DAYS,
    MAX_END_DAYS,
    MAX_FUTURE_YEARS,
    MAX_PAST_YEARS,
    MAX_SERIES_OCCURRENCES,
    MAX_TIMES_PER_DAY,
    WITHDRAW_AFTER_HOURS,
    CheckFinding,
    OccurrenceStatus,
    UnfoldedOccurrence,
    check_end_against_start,
    is_change_recent,
    is_coming_occurrence,
    is_within_two_years,
    map_record_status,
)

__all__ = [
    "CHANGE_DISPLAY_DAYS",
    "HORIZON_MONTHS",
    "LOOKBACK_DAYS",
    "MAX_END_DAYS",
    "MAX_FUTURE_YEARS",
    "MAX_PAST_YEARS",
    "MAX_SERIES_OCCURRENCES",
    "WITHDRAW_AFTER_HOURS",
    "CheckFinding",
    "OccurrenceStatus",
    "UnfoldedOccurrence",
    "is_change_recent",
    "is_coming_occurrence",
    "map_record_status",
    "unfold_event_group",
]

_UNTIL_RE = re.compile(r"(^|;)UNTIL=([^;]+)", re.IGNORECASE)
_SUBDAILY_FREQ_RE = re.compile(r"(^|;)FREQ=(SECONDLY|MINUTELY|HOURLY)(;|$)", re.IGNORECASE)


def _anchor_wall_clock(naive: datetime, tz: ZoneInfo) -> datetime:
    """Attach ``tz`` to a naive wall-clock time, advancing across spring DST gaps per RFC 5545."""
    candidate = naive.replace(tzinfo=tz, fold=0)
    roundtripped = candidate.astimezone(UTC).astimezone(tz)
    if roundtripped.replace(tzinfo=None) != naive:
        return roundtripped
    return candidate


def _split_event_time(value: EventTime) -> tuple[date, time | None, datetime | None]:
    if isinstance(value, LocalDateTime):
        return (value.at.date(), value.at.time().replace(tzinfo=None), value.at)
    return (value, None, None)


def _normalize_rrule_until(rule: str, *, tz: ZoneInfo, is_date_only: bool) -> str:
    """Rewrite RFC 5545 ``UNTIL`` into naive local wall-clock form for naive ``dtstart``."""

    def _replace(match: re.Match[str]) -> str:
        prefix = match.group(1)
        token = match.group(2).strip()
        if re.fullmatch(r"\d{8}T\d{6}Z", token, re.IGNORECASE):
            utc_dt = datetime.strptime(token.upper(), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
            local_naive = utc_dt.astimezone(tz).replace(tzinfo=None)
            if is_date_only:
                return f"{prefix}UNTIL={local_naive.strftime('%Y%m%d')}T235959"
            return f"{prefix}UNTIL={local_naive.strftime('%Y%m%dT%H%M%S')}"
        if re.fullmatch(r"\d{8}", token):
            return f"{prefix}UNTIL={token}T235959"
        return f"{prefix}UNTIL={token}"

    return _UNTIL_RE.sub(_replace, rule)


def _times_per_day(rule: str) -> int:
    """How many times a day ``BYHOUR``, ``BYMINUTE`` and ``BYSECOND`` name together."""
    times = 1
    for part in rule.upper().split(";"):
        name, _, values = part.partition("=")
        if name.strip() in ("BYHOUR", "BYMINUTE", "BYSECOND"):
            times *= values.count(",") + 1
    return times


def _is_excluded(
    occ_date: date,
    occ_at: datetime | None,
    exdates: tuple[EventTime, ...],
) -> bool:
    for ex in exdates:
        if isinstance(ex, LocalDateTime):
            if occ_at is not None and ex.at.astimezone(UTC) == occ_at.astimezone(UTC):
                return True
        elif ex == occ_date:
            return True
    return False


def _expand_rule_starts(
    record: EventRecord,
    *,
    as_of: datetime,
    tz: ZoneInfo,
    source_id: str,
    findings: list[CheckFinding],
) -> list[EventTime]:
    """Expand ``record.rule`` across ``[as_of - 60d, as_of + 18m]`` in local wall-clock time."""
    assert record.rule is not None
    if _SUBDAILY_FREQ_RE.search(record.rule):
        findings.append(
            CheckFinding(
                code="unsupported_rule",
                source_id=source_id,
                record_key=record.key,
                message="sub-daily recurrence rules are not unfolded; keeping listed start only",
            )
        )
        return [record.start]

    if _times_per_day(record.rule) > MAX_TIMES_PER_DAY:
        findings.append(
            CheckFinding(
                code="unsupported_rule",
                source_id=source_id,
                record_key=record.key,
                message=(
                    f"recurrence rule names more than {MAX_TIMES_PER_DAY} times a day; "
                    "keeping listed start only"
                ),
            )
        )
        return [record.start]

    is_date_only = not isinstance(record.start, LocalDateTime)
    if isinstance(record.start, LocalDateTime):
        dtstart_naive = record.start.at.replace(tzinfo=None)
    else:
        dtstart_naive = datetime(record.start.year, record.start.month, record.start.day)

    as_of_local = as_of.astimezone(tz).replace(tzinfo=None)
    window_start = as_of_local - timedelta(days=LOOKBACK_DAYS)
    window_end = as_of_local + relativedelta(months=HORIZON_MONTHS)
    if is_date_only:
        window_start = datetime(window_start.year, window_start.month, window_start.day)
        window_end = datetime(window_end.year, window_end.month, window_end.day, 23, 59, 59)

    norm_rule = _normalize_rrule_until(record.rule, tz=tz, is_date_only=is_date_only)
    try:
        rule_obj = rrulestr(norm_rule, dtstart=dtstart_naive)
    except (ValueError, TypeError) as exc:
        findings.append(
            CheckFinding(
                code="invalid_rule",
                source_id=source_id,
                record_key=record.key,
                message=f"could not expand recurrence rule ({exc}); keeping listed start only",
            )
        )
        return [record.start]

    after = max(dtstart_naive, window_start)
    raw_hits = [] if after > window_end else list(rule_obj.between(after, window_end, inc=True))
    if len(raw_hits) > MAX_SERIES_OCCURRENCES:
        findings.append(
            CheckFinding(
                code="unsupported_rule",
                source_id=source_id,
                record_key=record.key,
                message=f"recurrence rule exceeded {MAX_SERIES_OCCURRENCES} occurrences; truncated",
            )
        )
        raw_hits = raw_hits[:MAX_SERIES_OCCURRENCES]

    expanded: list[EventTime] = []
    for hit in raw_hits:
        if is_date_only:
            expanded.append(hit.date())
        else:
            anchored = _anchor_wall_clock(hit, tz)
            expanded.append(LocalDateTime(at=anchored, zone=tz.key))
    return expanded


def _build_occurrence_from_time(
    occ_time: EventTime,
    *,
    original: EventTime,
    timed_duration: timedelta | None,
    day_span: int | None,
    status: OccurrenceStatus,
    location_text: str | None,
    record_key: str,
    title: str,
    tz: ZoneInfo,
) -> UnfoldedOccurrence:
    orig_date, orig_time, _ = _split_event_time(original)
    start_date, _, start_at = _split_event_time(occ_time)
    ends_at: datetime | None = None
    ends_on: date | None = None
    if start_at is not None and timed_duration is not None:
        ends_at = (start_at.astimezone(UTC) + timed_duration).astimezone(tz)
    elif start_at is None and day_span is not None and day_span > 0:
        ends_on = start_date + timedelta(days=day_span)
    return UnfoldedOccurrence(
        original_starts_on=orig_date,
        original_start_time=orig_time,
        starts_on=start_date,
        starts_at=start_at,
        ends_at=ends_at,
        ends_on=ends_on,
        status=status,
        location_text=location_text,
        record_key=record_key,
        title=title,
    )


def unfold_event_group(
    records: Sequence[EventRecord],
    *,
    source_id: str,
    as_of: datetime,
    zone: str = "Europe/Berlin",
) -> tuple[list[UnfoldedOccurrence], list[CheckFinding], set[tuple[date, time | None]]]:
    """Validate and unfold all records belonging to one ``event_key``.

    Returns:
        A 3-tuple of ``(occurrences, findings, excluded_slots)``.
    """
    findings: list[CheckFinding] = []
    if not source_id or not source_id.strip():
        findings.append(
            CheckFinding(
                code="missing_source",
                source_id="",
                record_key=records[0].key if records else None,
                message="source id is missing; event dropped",
            )
        )
        return ([], findings, set())

    tz = ZoneInfo(zone)
    by_slot: dict[tuple[date, time | None], UnfoldedOccurrence] = {}
    excluded_slots: set[tuple[date, time | None]] = set()

    masters = [rec for rec in records if rec.recurrence_id is None]
    overrides = [rec for rec in records if rec.recurrence_id is not None]

    for rec in masters:
        if not rec.title.strip():
            findings.append(
                CheckFinding(
                    code="missing_title",
                    source_id=source_id,
                    record_key=rec.key,
                    message="record has an empty title; date dropped",
                    drops_listed_date=True,
                )
            )
            continue
        if isinstance(rec.start, LocalDateTime) and rec.start.zone != zone:
            findings.append(
                CheckFinding(
                    code="wrong_timezone",
                    source_id=source_id,
                    record_key=rec.key,
                    message=(
                        f"start timezone {rec.start.zone!r} does not match expected "
                        f"{zone!r}; date dropped"
                    ),
                    drops_listed_date=True,
                )
            )
            continue

        timed_duration, day_span = check_end_against_start(
            rec.start,
            rec.end,
            source_id=source_id,
            record_key=rec.key,
            zone=zone,
            findings=findings,
        )

        for ex in rec.exdates:
            ex_date, ex_time, _ = _split_event_time(ex)
            if ex_time is None and isinstance(rec.start, LocalDateTime):
                excluded_slots.add((ex_date, rec.start.at.time().replace(tzinfo=None)))
            else:
                excluded_slots.add((ex_date, ex_time))

        if rec.rule is not None:
            candidate_times = _expand_rule_starts(
                rec, as_of=as_of, tz=tz, source_id=source_id, findings=findings
            )
        else:
            candidate_times = [rec.start]

        for extra in rec.dates:
            if isinstance(extra, LocalDateTime) and extra.zone != zone:
                findings.append(
                    CheckFinding(
                        code="wrong_timezone",
                        source_id=source_id,
                        record_key=rec.key,
                        message=(
                            f"listed RDATE timezone {extra.zone!r} does not match {zone!r}; dropped"
                        ),
                        drops_listed_date=True,
                    )
                )
                continue
            candidate_times.append(extra)

        status = map_record_status(rec.status)
        for cand in candidate_times:
            occ_date, occ_time, occ_at = _split_event_time(cand)
            if _is_excluded(occ_date, occ_at, rec.exdates):
                excluded_slots.add((occ_date, occ_time))
                continue
            if not is_within_two_years(
                occ_date,
                occ_at,
                as_of=as_of,
                tz=tz,
                source_id=source_id,
                record_key=rec.key,
                findings=findings,
            ):
                continue
            occ = _build_occurrence_from_time(
                cand,
                original=cand,
                timed_duration=timed_duration,
                day_span=day_span,
                status=status,
                location_text=rec.location_text,
                record_key=rec.key,
                title=rec.title,
                tz=tz,
            )
            by_slot[occ.slot_key] = occ

    for rec in overrides:
        assert rec.recurrence_id is not None
        if not rec.title.strip():
            findings.append(
                CheckFinding(
                    code="missing_title",
                    source_id=source_id,
                    record_key=rec.key,
                    message="override record has an empty title; date dropped",
                    drops_listed_date=True,
                )
            )
            continue
        if isinstance(rec.start, LocalDateTime) and rec.start.zone != zone:
            findings.append(
                CheckFinding(
                    code="wrong_timezone",
                    source_id=source_id,
                    record_key=rec.key,
                    message=(
                        f"start timezone {rec.start.zone!r} does not match expected "
                        f"{zone!r}; date dropped"
                    ),
                    drops_listed_date=True,
                )
            )
            continue
        if isinstance(rec.recurrence_id, LocalDateTime) and rec.recurrence_id.zone != zone:
            findings.append(
                CheckFinding(
                    code="wrong_timezone",
                    source_id=source_id,
                    record_key=rec.key,
                    message=(
                        f"recurrence_id timezone {rec.recurrence_id.zone!r} does not match "
                        f"expected {zone!r}; date dropped"
                    ),
                    drops_listed_date=True,
                )
            )
            continue

        timed_duration, day_span = check_end_against_start(
            rec.start,
            rec.end,
            source_id=source_id,
            record_key=rec.key,
            zone=zone,
            findings=findings,
        )
        start_date, _, start_at = _split_event_time(rec.start)
        if not is_within_two_years(
            start_date,
            start_at,
            as_of=as_of,
            tz=tz,
            source_id=source_id,
            record_key=rec.key,
            findings=findings,
        ):
            continue

        occ = _build_occurrence_from_time(
            rec.start,
            original=rec.recurrence_id,
            timed_duration=timed_duration,
            day_span=day_span,
            status=map_record_status(rec.status),
            location_text=rec.location_text,
            record_key=rec.key,
            title=rec.title,
            tz=tz,
        )
        by_slot[occ.slot_key] = occ
        excluded_slots.discard(occ.slot_key)

    ordered = sorted(
        by_slot.values(),
        key=lambda o: (o.starts_on, o.starts_at or datetime.min.replace(tzinfo=UTC), o.slot_key),
    )
    return (ordered, findings, excluded_slots)
