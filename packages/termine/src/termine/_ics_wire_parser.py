"""Strict wire-level RFC 5545 parser checking CRLF, 75-octet folding and VEVENT fields.

Used alongside ``icalendar`` (BSD-2-Clause) during publish verification to
enforce wire-level invariants (CRLF line endings, <= 75 UTF-8 octets per
physical line, valid UTF-8 fold boundaries, exact RFC 5545 unescaping).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

MAX_WIRE_OCTETS = 75


class WireIcsError(ValueError):
    """Raised when an ``.ics`` byte stream violates RFC 5545 wire-level syntax."""


@dataclass(frozen=True, slots=True)
class WireVEvent:
    """Decoded VEVENT properties extracted directly from the RFC 5545 wire stream."""

    uid: str
    recurrence_id: date | datetime | None
    start: date | datetime
    end: date | datetime | None
    status: str
    sequence: int
    summary: str
    description: str
    location: str | None
    categories: tuple[str, ...] = ()


def _unescape_text(raw: str) -> str:
    out: list[str] = []
    i = 0
    length = len(raw)
    while i < length:
        ch = raw[i]
        if ch == "\\" and i + 1 < length:
            nxt = raw[i + 1]
            if nxt in ("n", "N"):
                out.append("\n")
            elif nxt in ("\\", ";", ","):
                out.append(nxt)
            else:
                out.append("\\")
                out.append(nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _split_unescaped_text_list(raw: str) -> tuple[str, ...]:
    """Split an RFC 5545 comma-separated TEXT list on unescaped commas and unescape items."""
    items: list[str] = []
    buf: list[str] = []
    i = 0
    length = len(raw)
    while i < length:
        ch = raw[i]
        if ch == "\\" and i + 1 < length:
            buf.append(ch)
            buf.append(raw[i + 1])
            i += 2
            continue
        if ch == ",":
            items.append(_unescape_text("".join(buf)))
            buf.clear()
            i += 1
            continue
        buf.append(ch)
        i += 1
    if buf or items:
        items.append(_unescape_text("".join(buf)))
    return tuple(items)


def _parse_dt_value(raw_val: str, params: dict[str, str], default_tz: ZoneInfo) -> date | datetime:
    val = raw_val.strip()
    if params.get("VALUE", "").upper() == "DATE" or (len(val) == 8 and val.isdigit()):
        return date(int(val[0:4]), int(val[4:6]), int(val[6:8]))
    if val.endswith("Z"):
        return datetime.strptime(val, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    tz_name = params.get("TZID")
    tz = ZoneInfo(tz_name) if tz_name else default_tz
    naive = datetime.strptime(val, "%Y%m%dT%H%M%S")
    return naive.replace(tzinfo=tz)


def _split_content_line(line: str) -> tuple[str, dict[str, str], str]:
    colon = -1
    in_quotes = False
    for idx, ch in enumerate(line):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == ":" and not in_quotes:
            colon = idx
            break
    if colon < 1:
        msg = "Malformed content line (missing ':')"
        raise WireIcsError(msg)
    head = line[:colon]
    value = line[colon + 1 :]
    parts = head.split(";")
    name = parts[0].strip().upper()
    params: dict[str, str] = {}
    for raw_param in parts[1:]:
        if "=" not in raw_param:
            msg = f"Malformed parameter on {name}"
            raise WireIcsError(msg)
        k, v = raw_param.split("=", 1)
        params[k.strip().upper()] = v.strip().strip('"')
    return (name, params, value)


def parse_wire_ics(ics_bytes: bytes, *, zone: str = "Europe/Berlin") -> tuple[WireVEvent, ...]:
    """Strictly validate RFC 5545 wire format (CRLF, <= 75 bytes/line) and parse VEVENTs."""
    try:
        text = ics_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        msg = f"ICS payload is not valid UTF-8: {exc}"
        raise WireIcsError(msg) from exc

    if not text.endswith("\r\n"):
        msg = "ICS payload must end with CRLF"
        raise WireIcsError(msg)
    without_crlf = text.replace("\r\n", "")
    if "\n" in without_crlf or "\r" in without_crlf:
        msg = "ICS payload contains bare LF or CR outside CRLF"
        raise WireIcsError(msg)

    raw_lines = text.split("\r\n")[:-1]
    unfolded: list[str] = []
    for line_no, phys in enumerate(raw_lines, start=1):
        octets = len(phys.encode("utf-8"))
        if octets > MAX_WIRE_OCTETS:
            msg = f"Line {line_no} exceeds {MAX_WIRE_OCTETS} UTF-8 octets ({octets} bytes)"
            raise WireIcsError(msg)
        if phys.startswith((" ", "\t")):
            if not unfolded:
                msg = f"Line {line_no} is a continuation line before any header"
                raise WireIcsError(msg)
            unfolded[-1] += phys[1:]
        else:
            unfolded.append(phys)

    default_tz = ZoneInfo(zone)
    stack: list[str] = []
    current: dict[str, tuple[dict[str, str], str]] | None = None
    events: list[WireVEvent] = []

    for line in unfolded:
        if not line:
            continue
        name, params, val = _split_content_line(line)
        if name == "BEGIN":
            comp = val.strip().upper()
            stack.append(comp)
            if comp == "VEVENT":
                current = {}
            continue
        if name == "END":
            comp = val.strip().upper()
            if not stack or stack[-1] != comp:
                msg = f"Mismatched END:{comp} (stack={stack})"
                raise WireIcsError(msg)
            stack.pop()
            if comp == "VEVENT":
                if current is None:
                    msg = "Unexpected END:VEVENT"
                    raise WireIcsError(msg)
                events.append(_build_wire_vevent(current, default_tz))
                current = None
            continue
        if stack and stack[-1] == "VEVENT" and current is not None:
            current[name] = (params, val)

    if stack:
        msg = f"Unclosed iCalendar component(s): {stack}"
        raise WireIcsError(msg)
    return tuple(events)


def _build_wire_vevent(
    props: dict[str, tuple[dict[str, str], str]],
    default_tz: ZoneInfo,
) -> WireVEvent:
    for req in ("UID", "DTSTART", "SUMMARY", "STATUS"):
        if req not in props:
            msg = f"VEVENT missing required property {req}"
            raise WireIcsError(msg)
    uid = props["UID"][1].strip()
    start = _parse_dt_value(props["DTSTART"][1], props["DTSTART"][0], default_tz)
    end = (
        _parse_dt_value(props["DTEND"][1], props["DTEND"][0], default_tz)
        if "DTEND" in props
        else None
    )
    rec_id = (
        _parse_dt_value(props["RECURRENCE-ID"][1], props["RECURRENCE-ID"][0], default_tz)
        if "RECURRENCE-ID" in props
        else None
    )
    status = props["STATUS"][1].strip().upper()
    seq_raw = props.get("SEQUENCE", ({}, "0"))[1].strip()
    sequence = int(seq_raw)
    summary = _unescape_text(props["SUMMARY"][1])
    description = _unescape_text(props["DESCRIPTION"][1]) if "DESCRIPTION" in props else ""
    location = _unescape_text(props["LOCATION"][1]) if "LOCATION" in props else None
    categories = (
        _split_unescaped_text_list(props["CATEGORIES"][1])
        if "CATEGORIES" in props and props["CATEGORIES"][1]
        else ()
    )
    return WireVEvent(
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
