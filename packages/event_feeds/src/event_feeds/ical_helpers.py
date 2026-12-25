"""Helper functions for iCalendar fallback splitting and RRULE sanitisation."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import icalendar
from icalendar.prop import vBroken, vRecur

from event_feeds.contacts import has_contact
from event_feeds.models import EventTime, LocalDateTime, Note
from event_feeds.normalize import collapse_whitespace
from event_feeds.times import anchor_wall_time

_BEGIN_VCAL_RE = re.compile(r"(?im)^BEGIN:VCALENDAR\s*$")
_END_VCAL_RE = re.compile(r"(?im)^END:VCALENDAR\s*$")
_WEEKDAYS: tuple[str, ...] = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
# Rule parts that a start moved to another zone leaves wrong: by clock time, by day.
_CLOCK_KEYS: frozenset[str] = frozenset({"BYHOUR", "BYMINUTE"})
_DAY_KEYS: frozenset[str] = frozenset(
    {"BYMONTHDAY", "BYYEARDAY", "BYWEEKNO", "BYMONTH", "BYSETPOS"}
)

_RFC5545_RRULE_KEYS: frozenset[str] = frozenset(
    {
        "FREQ",
        "UNTIL",
        "COUNT",
        "INTERVAL",
        "BYSECOND",
        "BYMINUTE",
        "BYHOUR",
        "BYDAY",
        "BYMONTHDAY",
        "BYYEARDAY",
        "BYWEEKNO",
        "BYMONTH",
        "BYSETPOS",
        "WKST",
    }
)


def split_raw_vevents(text: str) -> tuple[bool, str | None, list[str]]:
    """Split a VCALENDAR into ``(complete_structure, cal_tzid, raw_vevent_blocks)``.

    Returns ``complete_structure=False`` when ``BEGIN:VCALENDAR`` or
    ``END:VCALENDAR`` is missing, or when any ``VEVENT`` is unclosed.
    """
    if _BEGIN_VCAL_RE.search(text) is None or _END_VCAL_RE.search(text) is None:
        return False, None, []

    cal_tzid: str | None = None
    blocks: list[str] = []
    in_vevent = False
    in_other_sub = 0
    current: list[str] = []
    for line in text.splitlines():
        is_folded = line.startswith((" ", "\t"))
        upper = "" if is_folded else line.strip().upper()
        if not in_vevent:
            if upper == "BEGIN:VEVENT":
                in_vevent = True
                current = [line]
            elif upper.startswith("BEGIN:") and upper != "BEGIN:VCALENDAR":
                in_other_sub += 1
            elif upper.startswith("END:") and upper != "END:VCALENDAR":
                in_other_sub = max(0, in_other_sub - 1)
            elif in_other_sub == 0 and upper.startswith("X-WR-TIMEZONE:"):
                cal_tzid = collapse_whitespace(line.split(":", 1)[1])
        else:
            if upper in ("BEGIN:VEVENT", "END:VCALENDAR"):
                return False, None, []
            current.append(line)
            if upper == "END:VEVENT":
                blocks.append("\r\n".join(current))
                current = []
                in_vevent = False

    if in_vevent:
        return False, None, []
    return True, cal_tzid, blocks


def has_complete_vevent_structure(text: str) -> bool:
    """Return True when VCALENDAR and every VEVENT are properly closed."""
    complete, _, _ = split_raw_vevents(text)
    return complete


def _strip_valarm_blocks(block: str) -> str:
    """Drop VALARM subcomponents (including unclosed ones) in one linear pass."""
    out: list[str] = []
    alarm_depth = 0
    for line in block.splitlines():
        upper = "" if line.startswith((" ", "\t")) else line.strip().upper()
        if upper == "BEGIN:VALARM":
            alarm_depth += 1
            continue
        if upper == "END:VALARM":
            alarm_depth = max(0, alarm_depth - 1)
            continue
        if upper == "END:VEVENT":
            alarm_depth = 0
            out.append(line)
            continue
        if alarm_depth == 0:
            out.append(line)
    return "\r\n".join(out)


def parse_single_raw_vevent(block: str) -> Any | None:
    """Parse one raw VEVENT block, retrying without VALARM subcomponents if needed."""
    wrapped = f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{block}\r\nEND:VCALENDAR\r\n".encode()
    try:
        cal = icalendar.Calendar.from_ical(wrapped)
        events = list(cal.walk("VEVENT"))
        return events[0] if events else None
    except Exception:
        cleaned = _strip_valarm_blocks(block)
        if cleaned == block:
            return None
        wrapped_clean = f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{cleaned}\r\nEND:VCALENDAR\r\n".encode()
        try:
            cal = icalendar.Calendar.from_ical(wrapped_clean)
            events = list(cal.walk("VEVENT"))
            return events[0] if events else None
        except Exception:
            return None


def _shift_rrule_for_converted_start(
    kept_parts: dict[str, Any],
    day_shift: int,
    clock_shifted: bool,
    *,
    record_idx: int,
    notes: list[Note],
) -> bool:
    """Move plain weekdays with the start; refuse a rule whose parts cannot move with it."""
    fixed = (_CLOCK_KEYS if clock_shifted else frozenset()) | (
        _DAY_KEYS if day_shift else frozenset()
    )
    if not fixed.isdisjoint(kept_parts):
        notes.append(Note(code="unsupported_rule", record=record_idx, field="rule"))
        return False
    if day_shift and "BYDAY" in kept_parts:
        raw_byday = kept_parts["BYDAY"]
        items = raw_byday if isinstance(raw_byday, list) else [raw_byday]
        shifted: list[str] = []
        for item in items:
            tok = str(item).strip().upper()
            if tok not in _WEEKDAYS:
                notes.append(Note(code="unsupported_rule", record=record_idx, field="rule"))
                return False
            shifted.append(_WEEKDAYS[(_WEEKDAYS.index(tok) + day_shift) % 7])
        kept_parts["BYDAY"] = shifted
    return True


def extract_rrule(
    ev: Any,
    *,
    start: EventTime,
    target_zone: ZoneInfo,
    utc_is_local: bool,
    record_idx: int,
    notes: list[Note],
    country: str = "DE",
    day_shift: int = 0,
    clock_shifted: bool = False,
) -> str | None:
    """Extract, sanitise, and shift an iCalendar ``RRULE`` (M3, L3, L4)."""
    raw_rrule = ev.get("RRULE")
    if raw_rrule is None:
        if any(err_prop == "RRULE" for err_prop, _ in getattr(ev, "errors", ())):
            notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None
    if isinstance(raw_rrule, list):
        if len(raw_rrule) > 1:
            for _ in range(len(raw_rrule) - 1):
                notes.append(Note(code="extra_rule_ignored", record=record_idx, field="rule"))
        candidate = raw_rrule[0] if raw_rrule else None
    else:
        candidate = raw_rrule

    if isinstance(candidate, vBroken) or not isinstance(candidate, vRecur):
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None
    if any(err_prop == "RRULE" for err_prop, _ in getattr(ev, "errors", ())):
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None

    # M3: strip non-RFC-5545 RRULE keys so arbitrary text/contacts cannot pass through.
    kept_parts: dict[str, Any] = {}
    dropped_contact = False
    dropped_unknown = False
    for key, val in candidate.items():
        upper_key = str(key).upper()
        if upper_key in _RFC5545_RRULE_KEYS:
            kept_parts[upper_key] = val
        else:
            dropped_unknown = True
            vals = val if isinstance(val, list) else [val]
            if any(has_contact(str(item), country=country) for item in vals):
                dropped_contact = True
    if dropped_contact:
        notes.append(Note(code="contact_removed", record=record_idx, field="rule"))
    elif dropped_unknown:
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))

    if "FREQ" not in kept_parts:
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None

    if not _shift_rrule_for_converted_start(
        kept_parts, day_shift, clock_shifted, record_idx=record_idx, notes=notes
    ):
        return None

    rule_obj = vRecur(kept_parts)
    if utc_is_local and "UNTIL" in rule_obj:
        until_list = rule_obj["UNTIL"]
        if isinstance(until_list, list) and until_list and isinstance(until_list[0], datetime):
            until_dt = until_list[0]
            if until_dt.tzinfo is not None and until_dt.utcoffset() == timedelta(0):
                tz = ZoneInfo(start.zone) if isinstance(start, LocalDateTime) else target_zone
                anchored = anchor_wall_time(
                    until_dt, tz, record_idx=record_idx, field="rule", notes=notes
                )
                if anchored is None:
                    return None
                rule_obj["UNTIL"] = [anchored.at.astimezone(UTC)]

    try:
        rendered = rule_obj.to_ical().decode("ascii").strip()
    except Exception:
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None
    if not rendered:
        notes.append(Note(code="invalid_rule", record=record_idx, field="rule"))
        return None
    return rendered
