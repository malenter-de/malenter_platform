"""Independent read-back verification of every generated ``.ics`` file.

Every ``.ics`` written by :mod:`termine.ics` is read back by two independent
parsers:
1. ``icalendar`` (BSD-2-Clause), an independent third-party iCalendar parser;
2. :mod:`termine._ics_wire_parser`, a strict RFC 5545 wire-level parser
   enforcing CRLF line endings and the 75-octet UTF-8 folding limit.

Any single discrepancy in event count, identity, start, end, status, sequence
or text fields raises :class:`IcsVerificationError` before any file of the run
is written or uploaded.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import icalendar

from termine._ics_wire_parser import WireIcsError, parse_wire_ics
from termine.answers import (
    PublishedDateRow,
    PublishedTagRow,
    PublishedTextRow,
    PublishedTombstoneRow,
)
from termine.ics import IcsEventSpec, normalize_ical_text

_RAW_STATUS_TO_ICAL: dict[str, str] = {
    "confirmed": "CONFIRMED",
    "tentative": "TENTATIVE",
    "cancelled": "CANCELLED",
    "withdrawn": "CANCELLED",
}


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
    categories: tuple[str, ...] = ()


def _normalize_temporal(value: date | datetime, tz: ZoneInfo) -> tuple[str, str]:
    if isinstance(value, datetime):
        # iCalendar knows whole seconds only; a source may list a fraction of one.
        whole = value.replace(microsecond=0)
        aware = whole.replace(tzinfo=tz) if whole.tzinfo is None else whole
        return ("datetime", aware.astimezone(UTC).isoformat())
    return ("date", value.isoformat())


def _expected_to_parsed(ev: IcsEventSpec, tz: ZoneInfo) -> ParsedIcsEvent:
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
        recurrence_id=None,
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
        categories=tuple(normalize_ical_text(c) for c in ev.categories),
    )


def _extract_icalendar_categories(raw_prop: object) -> tuple[str, ...]:
    if raw_prop is None:
        return ()
    entries = raw_prop if isinstance(raw_prop, list) else [raw_prop]
    cats: list[str] = []
    for item in entries:
        item_cats = getattr(item, "cats", None)
        if item_cats is not None:
            cats.extend(str(c) for c in item_cats)
        else:
            cats.append(str(item))
    return tuple(cats)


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
        categories = _extract_icalendar_categories(comp.get("CATEGORIES"))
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
                categories=categories,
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
            categories=ev.categories,
        )
        for ev in wire_events
    ]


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
    """Verify ``ics_bytes`` against ``expected`` using both independent parsers."""
    tz = ZoneInfo(zone)
    expected_norm = [_expected_to_parsed(ev, tz) for ev in expected]

    ical_parsed = parse_with_icalendar(ics_bytes, zone=zone)
    _compare_parsed("icalendar", ical_parsed, expected_norm, path_label)

    wire_parsed = parse_with_wire_parser(ics_bytes, zone=zone)
    _compare_parsed("wire-rfc5545", wire_parsed, expected_norm, path_label)


@dataclass(frozen=True, slots=True)
class _RowExpectedEvent:
    """Published-row projection compared independently against parsed ``.ics`` events."""

    uid: str
    recurrence_id: tuple[str, str] | None
    start: tuple[str, str]
    end: tuple[str, str] | None
    status: str
    sequence: int
    summary: str
    location: str | None
    categories: tuple[str, ...] = ()


def _row_uid(
    public_id: str, original_starts_on: date, original_start_time: time | None, domain: str
) -> str:
    # Written out again on purpose: a defect in termine.ics.date_uid must show here.
    slot = original_starts_on.isoformat().replace("-", "")
    if original_start_time is not None:
        slot = f"{slot}T{original_start_time.isoformat('seconds').replace(':', '')}"
    return f"{public_id}-{slot}@{domain}"


def _row_temporal_fields(
    *,
    starts_on: date,
    starts_at: datetime | None,
    ends_at: datetime | None,
    ends_on: date | None,
    tz: ZoneInfo,
) -> tuple[tuple[str, str], tuple[str, str] | None]:
    if starts_at is not None:
        start = _normalize_temporal(starts_at, tz)
        end = _normalize_temporal(ends_at, tz) if ends_at is not None else None
    else:
        start = ("date", starts_on.isoformat())
        if ends_on is not None and ends_on >= starts_on:
            end = ("date", (ends_on + timedelta(days=1)).isoformat())
        else:
            end = None
    return (start, end)


def _published_date_to_expected(
    row: PublishedDateRow,
    *,
    portal_domain: str,
    tz: ZoneInfo,
    path_label: str,
    tags_by_slug: Mapping[str, PublishedTagRow] | None = None,
) -> _RowExpectedEvent:
    ical_status = _RAW_STATUS_TO_ICAL.get(row.status)
    if ical_status is None:
        msg = f"{path_label}: unknown published status {row.status!r} for {row.event_public_id!r}"
        raise IcsVerificationError(msg)
    start, end = _row_temporal_fields(
        starts_on=row.starts_on,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        ends_on=row.ends_on,
        tz=tz,
    )
    location: str | None = None
    if row.place_name is not None:
        raw_loc = (
            f"{row.place_name}, {row.place_address}" if row.place_address else row.place_name
        ).strip()
        location = normalize_ical_text(raw_loc) if raw_loc else None
    tag_labels = [
        tags_by_slug[slug].name_de
        for slug in row.tags
        if tags_by_slug is not None and slug in tags_by_slug
    ]
    categories = tuple(normalize_ical_text(c) for c in dict.fromkeys([row.category, *tag_labels]))
    return _RowExpectedEvent(
        uid=_row_uid(
            row.event_public_id, row.original_starts_on, row.original_start_time, portal_domain
        ),
        recurrence_id=None,
        start=start,
        end=end,
        status=ical_status,
        sequence=row.sequence,
        summary=normalize_ical_text(row.title),
        location=location,
        categories=categories,
    )


def _published_tombstone_to_expected(
    row: PublishedTombstoneRow,
    *,
    portal_domain: str,
    tz: ZoneInfo,
) -> _RowExpectedEvent:
    start, end = _row_temporal_fields(
        starts_on=row.starts_on,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        ends_on=row.ends_on,
        tz=tz,
    )
    return _RowExpectedEvent(
        uid=_row_uid(
            row.event_public_id, row.original_starts_on, row.original_start_time, portal_domain
        ),
        recurrence_id=None,
        start=start,
        end=end,
        status="CANCELLED",
        sequence=row.sequence,
        summary=normalize_ical_text(row.title),
        location=None,
    )


def _compare_parsed_to_rows(
    parser_name: str,
    actual: Sequence[ParsedIcsEvent],
    expected: Sequence[_RowExpectedEvent],
    path_label: str,
) -> None:
    if len(actual) != len(expected):
        msg = (
            f"{path_label}: {parser_name} read {len(actual)} VEVENT(s), "
            f"published rows expect {len(expected)}"
        )
        raise IcsVerificationError(msg)

    projected = [
        _RowExpectedEvent(
            uid=ev.uid,
            recurrence_id=ev.recurrence_id,
            start=ev.start,
            end=ev.end,
            status=ev.status,
            sequence=ev.sequence,
            summary=ev.summary,
            location=ev.location,
            categories=ev.categories,
        )
        for ev in actual
    ]

    def _key(item: _RowExpectedEvent) -> tuple[str, tuple[str, str] | None, tuple[str, str]]:
        return (item.uid, item.recurrence_id, item.start)

    for act, exp in zip(sorted(projected, key=_key), sorted(expected, key=_key), strict=True):
        if act != exp:
            msg = (
                f"{path_label}: {parser_name} published-row mismatch on UID={exp.uid!r}: "
                f"actual={act!r} != expected={exp!r}"
            )
            raise IcsVerificationError(msg)


def verify_ics_against_published_rows(
    ics_bytes: bytes,
    *,
    date_rows: Sequence[PublishedDateRow],
    tombstone_rows: Sequence[PublishedTombstoneRow],
    texts_by_event: Mapping[str, PublishedTextRow] | None = None,
    tags_by_slug: Mapping[str, PublishedTagRow] | None = None,
    portal_domain: str,
    zone: str = "Europe/Berlin",
    path_label: str = "<ics>",
) -> None:
    """Independently cross-check ``ics_bytes`` directly against raw ``published.*`` rows.

    Does not depend on ``termine.publish`` or ``termine.ics.ical_status_for_occurrence``,
    so a mapping defect between ``PublishedDateRow`` and ``IcsEventSpec`` is caught before
    any file of the run is handed on.
    """
    tz = ZoneInfo(zone)
    expected = [
        _published_date_to_expected(
            row,
            portal_domain=portal_domain,
            tz=tz,
            path_label=path_label,
            tags_by_slug=tags_by_slug,
        )
        for row in date_rows
    ]
    expected.extend(
        _published_tombstone_to_expected(row, portal_domain=portal_domain, tz=tz)
        for row in tombstone_rows
    )
    expected_text_by_uid: dict[str, str] = {}
    if texts_by_event:
        for row in date_rows:
            txt = texts_by_event.get(row.event_public_id)
            if txt is not None:
                uid = _row_uid(
                    row.event_public_id,
                    row.original_starts_on,
                    row.original_start_time,
                    portal_domain,
                )
                expected_text_by_uid[uid] = normalize_ical_text(txt.text.strip())

    ical_parsed = parse_with_icalendar(ics_bytes, zone=zone)
    _compare_parsed_to_rows("icalendar", ical_parsed, expected, path_label)

    wire_parsed = parse_with_wire_parser(ics_bytes, zone=zone)
    _compare_parsed_to_rows("wire-rfc5545", wire_parsed, expected, path_label)

    if expected_text_by_uid:
        for parser_name, parsed_events in (
            ("icalendar", ical_parsed),
            ("wire-rfc5545", wire_parsed),
        ):
            for ev in parsed_events:
                want_text = expected_text_by_uid.get(ev.uid)
                if want_text and want_text not in ev.description:
                    msg = (
                        f"{path_label}: {parser_name} missing published event text "
                        f"in DESCRIPTION for UID={ev.uid!r}"
                    )
                    raise IcsVerificationError(msg)
