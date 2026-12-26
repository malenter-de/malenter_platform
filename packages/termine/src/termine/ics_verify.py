"""Independent read-back verification of every generated ``.ics`` file.

Every ``.ics`` written by :mod:`termine.ics` is read back by:
1. ``icalendar`` (BSD-2-Clause), an independent third-party iCalendar parser;
2. :mod:`termine._ics_wire_parser`, a strict RFC 5545 wire-level parser
   enforcing CRLF line endings and the 75-octet UTF-8 folding limit;
3. ``vobject`` (Apache-2.0) whenever installed in the test or run image.

Any single discrepancy in event count, identity, start, end, status, sequence
or text fields raises :class:`IcsVerificationError` before any file of the run
is written or uploaded.
"""

from __future__ import annotations

import importlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import icalendar

from termine._ics_wire_parser import WireIcsError, parse_wire_ics
from termine.ics import IcsEventSpec, normalize_ical_text


class IcsVerificationError(ValueError):
    """Raised when an independent parser disagrees with expected ``.ics`` events."""


@dataclass(frozen=True, slots=True)
class ParsedIcsEvent:
    """Normalized event tuple produced by an independent parser for comparison."""

    uid: str
    recurrence_id: tuple[str, str] | None
    start: tuple[str, str]
    end: tuple[str, str] | None
    status: str
    sequence: int
    summary: str
    description: str
    location: str | None


def _normalize_temporal(value: date | datetime, tz: ZoneInfo) -> tuple[str, str]:
    if isinstance(value, datetime):
        aware = value.replace(tzinfo=tz) if value.tzinfo is None else value
        return ("datetime", aware.astimezone(UTC).isoformat())
    return ("date", value.isoformat())


def _expected_to_parsed(ev: IcsEventSpec, tz: ZoneInfo) -> ParsedIcsEvent:
    rec_id: tuple[str, str] | None = None
    if ev.series:
        if ev.original_start_time is not None:
            orig_dt = datetime.combine(ev.original_starts_on, ev.original_start_time, tzinfo=tz)
            rec_id = _normalize_temporal(orig_dt, tz)
        else:
            rec_id = ("date", ev.original_starts_on.isoformat())

    if ev.starts_at is not None:
        start = _normalize_temporal(ev.starts_at, tz)
        end = _normalize_temporal(ev.ends_at, tz) if ev.ends_at is not None else None
    else:
        start = ("date", ev.starts_on.isoformat())
        if ev.ends_on is not None and ev.ends_on >= ev.starts_on:
            end = ("date", (ev.ends_on + timedelta(days=1)).isoformat())
        else:
            end = None

    return ParsedIcsEvent(
        uid=ev.uid,
        recurrence_id=rec_id,
        start=start,
        end=end,
        status=ev.status.upper(),
        sequence=ev.sequence,
        summary=normalize_ical_text(ev.summary),
        description=normalize_ical_text(ev.description),
        location=(
            normalize_ical_text(ev.location.strip())
            if ev.location and ev.location.strip()
            else None
        ),
    )


def parse_with_icalendar(ics_bytes: bytes, *, zone: str = "Europe/Berlin") -> list[ParsedIcsEvent]:
    """Parse ``ics_bytes`` with the third-party ``icalendar`` library (BSD-2-Clause)."""
    tz = ZoneInfo(zone)
    try:
        cal = icalendar.Calendar.from_ical(ics_bytes)
    except Exception as exc:
        msg = f"icalendar parser failed: {exc}"
        raise IcsVerificationError(msg) from exc

    parsed: list[ParsedIcsEvent] = []
    for comp in cal.walk("VEVENT"):
        uid = str(comp.get("UID", "")).strip()
        dtstart_prop = comp.get("DTSTART")
        if dtstart_prop is None:
            msg = f"icalendar: VEVENT {uid!r} missing DTSTART"
            raise IcsVerificationError(msg)
        start = _normalize_temporal(dtstart_prop.dt, tz)
        dtend_prop = comp.get("DTEND")
        end = _normalize_temporal(dtend_prop.dt, tz) if dtend_prop is not None else None
        rec_prop = comp.get("RECURRENCE-ID")
        rec_id = _normalize_temporal(rec_prop.dt, tz) if rec_prop is not None else None
        status = str(comp.get("STATUS", "")).strip().upper()
        sequence = int(comp.get("SEQUENCE", 0))
        summary = str(comp.get("SUMMARY", ""))
        desc_prop = comp.get("DESCRIPTION")
        description = str(desc_prop) if desc_prop is not None else ""
        loc_prop = comp.get("LOCATION")
        location = str(loc_prop) if loc_prop is not None else None
        parsed.append(
            ParsedIcsEvent(
                uid=uid,
                recurrence_id=rec_id,
                start=start,
                end=end,
                status=status,
                sequence=sequence,
                summary=summary,
                description=description,
                location=location,
            )
        )
    return parsed


def parse_with_wire_parser(
    ics_bytes: bytes, *, zone: str = "Europe/Berlin"
) -> list[ParsedIcsEvent]:
    """Parse ``ics_bytes`` with the strict RFC 5545 wire-level parser."""
    tz = ZoneInfo(zone)
    try:
        wire_events = parse_wire_ics(ics_bytes, zone=zone)
    except WireIcsError as exc:
        msg = f"wire RFC 5545 parser failed: {exc}"
        raise IcsVerificationError(msg) from exc

    return [
        ParsedIcsEvent(
            uid=ev.uid,
            recurrence_id=(
                _normalize_temporal(ev.recurrence_id, tz) if ev.recurrence_id is not None else None
            ),
            start=_normalize_temporal(ev.start, tz),
            end=_normalize_temporal(ev.end, tz) if ev.end is not None else None,
            status=ev.status,
            sequence=ev.sequence,
            summary=ev.summary,
            description=ev.description,
            location=ev.location,
        )
        for ev in wire_events
    ]


def parse_with_vobject_if_available(
    ics_bytes: bytes, *, zone: str = "Europe/Berlin"
) -> list[ParsedIcsEvent] | None:
    """Parse ``ics_bytes`` with ``vobject`` (Apache-2.0) when installed in the runtime image."""
    try:
        vobject: Any = importlib.import_module("vobject")
    except ModuleNotFoundError:
        return None

    tz = ZoneInfo(zone)
    try:
        cal = vobject.readOne(ics_bytes.decode("utf-8"))
    except Exception as exc:
        msg = f"vobject parser failed: {exc}"
        raise IcsVerificationError(msg) from exc

    vevents = list(getattr(cal, "vevent_list", ()))
    parsed: list[ParsedIcsEvent] = []
    for ev in vevents:
        uid = str(ev.uid.value).strip()
        start = _normalize_temporal(ev.dtstart.value, tz)
        end = _normalize_temporal(ev.dtend.value, tz) if hasattr(ev, "dtend") else None
        rec_id = (
            _normalize_temporal(ev.recurrence_id.value, tz)
            if hasattr(ev, "recurrence_id")
            else None
        )
        status = str(ev.status.value).strip().upper() if hasattr(ev, "status") else ""
        sequence = int(ev.sequence.value) if hasattr(ev, "sequence") else 0
        summary = str(ev.summary.value) if hasattr(ev, "summary") else ""
        description = str(ev.description.value) if hasattr(ev, "description") else ""
        location = str(ev.location.value) if hasattr(ev, "location") else None
        parsed.append(
            ParsedIcsEvent(
                uid=uid,
                recurrence_id=rec_id,
                start=start,
                end=end,
                status=status,
                sequence=sequence,
                summary=summary,
                description=description,
                location=location,
            )
        )
    return parsed


def _compare_parsed(
    parser_name: str,
    actual: Sequence[ParsedIcsEvent],
    expected: Sequence[ParsedIcsEvent],
    path_label: str,
) -> None:
    if len(actual) != len(expected):
        msg = f"{path_label}: {parser_name} read {len(actual)} VEVENT(s), expected {len(expected)}"
        raise IcsVerificationError(msg)

    def _key(item: ParsedIcsEvent) -> tuple[str, tuple[str, str] | None, tuple[str, str]]:
        return (item.uid, item.recurrence_id, item.start)

    for act, exp in zip(sorted(actual, key=_key), sorted(expected, key=_key), strict=True):
        if act != exp:
            msg = (
                f"{path_label}: {parser_name} mismatch on UID={exp.uid!r}: "
                f"actual={act!r} != expected={exp!r}"
            )
            raise IcsVerificationError(msg)


def verify_ics_bytes(
    ics_bytes: bytes,
    expected: Sequence[IcsEventSpec],
    *,
    zone: str = "Europe/Berlin",
    path_label: str = "<ics>",
) -> None:
    """Verify ``ics_bytes`` against ``expected`` using all active independent parsers."""
    tz = ZoneInfo(zone)
    expected_norm = [_expected_to_parsed(ev, tz) for ev in expected]

    ical_parsed = parse_with_icalendar(ics_bytes, zone=zone)
    _compare_parsed("icalendar", ical_parsed, expected_norm, path_label)

    wire_parsed = parse_with_wire_parser(ics_bytes, zone=zone)
    _compare_parsed("wire-rfc5545", wire_parsed, expected_norm, path_label)

    vobj_parsed = parse_with_vobject_if_available(ics_bytes, zone=zone)
    if vobj_parsed is not None:
        _compare_parsed("vobject", vobj_parsed, expected_norm, path_label)
