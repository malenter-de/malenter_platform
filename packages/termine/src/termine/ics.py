"""Deterministic RFC 5545 iCalendar serializer with byte-based 75-octet folding.

Writes ``/abo/<feed>.ics`` and ``/termin/<public_id>.ics`` directly without
using the third-party verification parser so serialization and verification
stay strictly independent. Knows no municipality.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from termine.licences import format_licence_notice, licence_requires_notice

MAX_LINE_OCTETS = 75
_CRLF = "\r\n"


@dataclass(frozen=True, slots=True)
class SourceAttribution:
    """Name and URL of one source cited in an event's ``DESCRIPTION``."""

    id: str
    name: str
    url: str


@dataclass(frozen=True, slots=True)
class IcsEventSpec:
    """Canonical specification of one ``VEVENT`` to serialize and verify."""

    uid: str
    series: bool
    original_starts_on: date
    original_start_time: time | None
    starts_on: date
    starts_at: datetime | None
    ends_at: datetime | None
    ends_on: date | None
    status: str  # CONFIRMED | TENTATIVE | CANCELLED
    sequence: int
    last_modified: datetime
    summary: str
    location: str | None
    geo: tuple[Decimal, Decimal] | None
    categories: tuple[str, ...]
    url: str
    description: str

    @property
    def recurrence_id_key(self) -> tuple[date, time | None] | None:
        """Return the ``RECURRENCE-ID`` slot for series occurrences, else ``None``."""
        if not self.series:
            return None
        return (self.original_starts_on, self.original_start_time)


def escape_ical_text(value: str) -> str:
    """Escape a TEXT property value according to RFC 5545 section 3.3.11."""
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    return (
        normalized.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def fold_ical_line(line: str, max_octets: int = MAX_LINE_OCTETS) -> str:
    """Fold one logical iCalendar line to at most ``max_octets`` UTF-8 bytes per line.

    Folds strictly on UTF-8 byte counts (never characters) and never splits a
    multi-byte UTF-8 sequence across a fold boundary. Continuation lines start
    with a single ASCII space (0x20), counted toward ``max_octets``.
    """
    if max_octets < 5:
        msg = f"max_octets must be >= 5, got {max_octets}"
        raise ValueError(msg)
    if len(line.encode("utf-8")) <= max_octets:
        return line

    chunks: list[str] = []
    current_chars: list[str] = []
    current_bytes = 0
    limit = max_octets

    for ch in line:
        ch_bytes = len(ch.encode("utf-8"))
        if current_chars and current_bytes + ch_bytes > limit:
            chunks.append("".join(current_chars))
            current_chars = [ch]
            current_bytes = ch_bytes
            limit = max_octets - 1  # Leading space on continuation line uses 1 octet.
        else:
            current_chars.append(ch)
            current_bytes += ch_bytes

    if current_chars:
        chunks.append("".join(current_chars))

    return f"{_CRLF} ".join(chunks)


def format_utc_timestamp(dt: datetime) -> str:
    """Format an aware datetime as RFC 5545 UTC timestamp ``YYYYMMDDTHHMMSSZ``."""
    utc_dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return utc_dt.strftime("%Y%m%dT%H%M%SZ")


def format_local_datetime(dt: datetime, tz: ZoneInfo) -> str:
    """Format an aware datetime in ``tz`` as ``YYYYMMDDTHHMMSS``."""
    local = dt.astimezone(tz) if dt.tzinfo is not None else dt.replace(tzinfo=tz)
    return local.strftime("%Y%m%dT%H%M%S")


def format_date_value(day: date) -> str:
    """Format a civil date as ``YYYYMMDD``."""
    return day.strftime("%Y%m%d")


def _format_utc_offset(offset: timedelta | None) -> str:
    total_seconds = int(offset.total_seconds()) if offset is not None else 0
    sign = "+" if total_seconds >= 0 else "-"
    abs_sec = abs(total_seconds)
    hours, rem = divmod(abs_sec, 3600)
    minutes = rem // 60
    return f"{sign}{hours:02d}{minutes:02d}"


def render_vtimezone(zone: str = "Europe/Berlin") -> list[str]:
    """Return RFC 5545 ``VTIMEZONE`` lines for ``zone``."""
    if zone == "Europe/Berlin":
        return [
            "BEGIN:VTIMEZONE",
            "TZID:Europe/Berlin",
            "X-LIC-LOCATION:Europe/Berlin",
            "BEGIN:DAYLIGHT",
            "TZOFFSETFROM:+0100",
            "TZOFFSETTO:+0200",
            "TZNAME:CEST",
            "DTSTART:19700329T020000",
            "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU",
            "END:DAYLIGHT",
            "BEGIN:STANDARD",
            "TZOFFSETFROM:+0200",
            "TZOFFSETTO:+0100",
            "TZNAME:CET",
            "DTSTART:19701025T030000",
            "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU",
            "END:STANDARD",
            "END:VTIMEZONE",
        ]

    tz = ZoneInfo(zone)
    sample = datetime(2026, 1, 15, 12, 0, tzinfo=tz)
    offset_str = _format_utc_offset(sample.utcoffset())
    tzname = sample.tzname() or "LOCAL"
    return [
        "BEGIN:VTIMEZONE",
        f"TZID:{zone}",
        "BEGIN:STANDARD",
        f"TZOFFSETFROM:{offset_str}",
        f"TZOFFSETTO:{offset_str}",
        f"TZNAME:{tzname}",
        "DTSTART:19700101T000000",
        "END:STANDARD",
        "END:VTIMEZONE",
    ]


def build_event_description(
    *,
    summary: str | None,
    status: str,
    source: SourceAttribution,
    further_sources: Sequence[SourceAttribution] = (),
    licence: str | None = None,
    change: dict[str, object] | None = None,
    merged_into_url: str | None = None,
    portal_event_url: str | None = None,
) -> str:
    """Build our own ``DESCRIPTION`` text (never copying third-party descriptions)."""
    parts: list[str] = []
    if summary and summary.strip():
        parts.append(summary.strip())
    if merged_into_url is not None:
        parts.append(
            f"Hinweis: Dieser Termin wurde mit einem anderen Eintrag zusammengeführt "
            f"({merged_into_url}). / Note: Merged with another entry ({merged_into_url})."
        )
    elif status == "withdrawn":
        parts.append(
            "Hinweis: Steht nicht mehr in der Quelle. / Note: No longer listed by the source."
        )
    if change:
        change_bits: list[str] = []
        if change.get("starts_on"):
            change_bits.append(f"Datum vorher {change['starts_on']}")
        if change.get("starts_at"):
            change_bits.append(f"Uhrzeit vorher {change['starts_at']}")
        if change.get("place"):
            change_bits.append(f"Ort vorher {change['place']}")
        if change_bits:
            parts.append("Geändert: " + ", ".join(change_bits) + ".")
    parts.append(f"Quelle: {source.name} ({source.url})")
    for extra in further_sources:
        parts.append(f"Weitere Quelle: {extra.name} ({extra.url})")
    if portal_event_url is not None and merged_into_url is None:
        parts.append(f"Details: {portal_event_url}")
    if licence_requires_notice(licence) and licence is not None:
        parts.append(format_licence_notice(licence))
    return "\n".join(parts)


def ical_status_for_occurrence(status: str) -> str:
    """Map published occurrence status to RFC 5545 ``STATUS``."""
    if status in ("cancelled", "withdrawn"):
        return "CANCELLED"
    if status == "tentative":
        return "TENTATIVE"
    return "CONFIRMED"


def _render_vevent(ev: IcsEventSpec, *, dtstamp_str: str, tz: ZoneInfo, zone: str) -> list[str]:
    lines: list[str] = [
        "BEGIN:VEVENT",
        f"UID:{ev.uid}",
        f"DTSTAMP:{dtstamp_str}",
        f"LAST-MODIFIED:{format_utc_timestamp(ev.last_modified)}",
        f"SEQUENCE:{ev.sequence}",
    ]
    if ev.series:
        if ev.original_start_time is not None:
            orig_dt = datetime.combine(ev.original_starts_on, ev.original_start_time)
            lines.append(f"RECURRENCE-ID;TZID={zone}:{orig_dt.strftime('%Y%m%dT%H%M%S')}")
        else:
            lines.append(f"RECURRENCE-ID;VALUE=DATE:{format_date_value(ev.original_starts_on)}")

    if ev.starts_at is not None:
        lines.append(f"DTSTART;TZID={zone}:{format_local_datetime(ev.starts_at, tz)}")
        if ev.ends_at is not None:
            lines.append(f"DTEND;TZID={zone}:{format_local_datetime(ev.ends_at, tz)}")
    else:
        lines.append(f"DTSTART;VALUE=DATE:{format_date_value(ev.starts_on)}")
        if ev.ends_on is not None and ev.ends_on >= ev.starts_on:
            # RFC 5545 section 3.6.1: VALUE=DATE DTEND is non-inclusive.
            exclusive_end = ev.ends_on + timedelta(days=1)
            lines.append(f"DTEND;VALUE=DATE:{format_date_value(exclusive_end)}")

    lines.append(f"SUMMARY:{escape_ical_text(ev.summary)}")
    if ev.location is not None and ev.location.strip():
        lines.append(f"LOCATION:{escape_ical_text(ev.location.strip())}")
    if ev.geo is not None:
        lat_str = format(ev.geo[0].normalize(), "f")
        lon_str = format(ev.geo[1].normalize(), "f")
        lines.append(f"GEO:{lat_str};{lon_str}")
    lines.append(f"STATUS:{ev.status}")
    if ev.categories:
        escaped_cats = ",".join(escape_ical_text(c) for c in ev.categories)
        lines.append(f"CATEGORIES:{escaped_cats}")
    if ev.url:
        lines.append(f"URL:{ev.url}")
    if ev.description:
        lines.append(f"DESCRIPTION:{escape_ical_text(ev.description)}")
    lines.append("END:VEVENT")
    return lines


def render_ics_calendar(
    *,
    cal_name: str,
    domain: str,
    events: Sequence[IcsEventSpec],
    dtstamp: datetime,
    zone: str = "Europe/Berlin",
    prodid: str | None = None,
) -> bytes:
    """Serialize a complete RFC 5545 ``VCALENDAR`` to UTF-8 bytes with CRLF and 75-byte folding."""
    tz = ZoneInfo(zone)
    dtstamp_str = format_utc_timestamp(dtstamp)
    effective_prodid = prodid or f"-//{domain}//termine//EN"

    logical_lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{effective_prodid}",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{escape_ical_text(cal_name)}",
        f"X-WR-TIMEZONE:{zone}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
        *render_vtimezone(zone),
    ]
    for ev in events:
        logical_lines.extend(_render_vevent(ev, dtstamp_str=dtstamp_str, tz=tz, zone=zone))
    logical_lines.append("END:VCALENDAR")

    folded = [fold_ical_line(line) for line in logical_lines]
    return (_CRLF.join(folded) + _CRLF).encode("utf-8")


def strip_dtstamp(ics_bytes: bytes) -> bytes:
    """Return ``ics_bytes`` with every ``DTSTAMP`` property line removed for change comparison."""
    text = ics_bytes.decode("utf-8")
    raw_lines = text.split(_CRLF)
    kept: list[str] = []
    skip_continuations = False
    for line in raw_lines:
        if skip_continuations and (line.startswith(" ") or line.startswith("\t")):
            continue
        skip_continuations = False
        upper = line.upper()
        if upper.startswith(("DTSTAMP:", "DTSTAMP;")):
            skip_continuations = True
            continue
        kept.append(line)
    return _CRLF.join(kept).encode("utf-8")
