"""Deterministic RSS 2.0 serializer for ``/abo/<feed>.xml`` (last 30 days).

Emits items added or changed within the last 30 days for one feed, ordered
newest update first, with deterministic XML output (no wall-clock build time
so unchanged runs produce identical bytes). Knows no municipality.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from termine.ics import SourceAttribution
from termine.licences import format_licence_notice, licence_requires_notice

RSS_LOOKBACK_DAYS = 30
_ATOM_NS = "http://www.w3.org/2005/Atom"


class RssVerificationError(ValueError):
    """Raised when a rendered RSS 2.0 XML file fails XML read-back verification."""


@dataclass(frozen=True, slots=True)
class RssDateItem:
    """One published date candidate for a feed's RSS 2.0 news stream."""

    event_public_id: str
    slot_key: str
    title: str
    summary: str | None
    starts_on: date
    starts_at: datetime | None
    ends_at: datetime | None
    ends_on: date | None
    status: str
    place_name: str | None
    place_address: str | None
    category: str
    source: SourceAttribution
    further_sources: tuple[SourceAttribution, ...]
    licence: str | None
    sequence: int
    updated_at: datetime
    text: str | None = None
    text_source: SourceAttribution | None = None
    text_licence: str | None = None


def _format_when(item: RssDateItem, tz: ZoneInfo) -> str:
    if item.starts_at is not None:
        local_start = item.starts_at.astimezone(tz)
        when = local_start.strftime("%Y-%m-%d %H:%M")
        if item.ends_at is not None:
            local_end = item.ends_at.astimezone(tz)
            if local_end.date() == local_start.date():
                when += f"–{local_end.strftime('%H:%M')}"
            else:
                when += f" – {local_end.strftime('%Y-%m-%d %H:%M')}"
        return when
    if item.ends_on is not None and item.ends_on > item.starts_on:
        return f"{item.starts_on.isoformat()} – {item.ends_on.isoformat()}"
    return item.starts_on.isoformat()


def _item_title(item: RssDateItem, tz: ZoneInfo) -> str:
    # Reader-facing German/English status prefixes per calendar contract (spec/termine.md).
    prefix = ""
    if item.status == "cancelled":
        prefix = "[Abgesagt / Cancelled] "
    elif item.status == "withdrawn":
        prefix = "[Nicht mehr in der Quelle / No longer listed] "
    return f"{prefix}{_format_when(item, tz)} – {item.title}"


def _item_description(item: RssDateItem, tz: ZoneInfo) -> str:
    # Reader-facing German/English labels per calendar contract (spec/termine.md).
    lines: list[str] = [f"Termin / Date: {_format_when(item, tz)}"]
    if item.summary and item.summary.strip():
        lines.append(item.summary.strip())
    if item.status == "withdrawn":
        lines.append(
            "Hinweis: Steht nicht mehr in der Quelle. / Note: No longer listed by the source."
        )
    elif item.status == "cancelled":
        lines.append("Hinweis: Dieser Termin wurde abgesagt. / Note: This date has been cancelled.")
    if item.place_name:
        place_line = (
            f"{item.place_name}, {item.place_address}" if item.place_address else item.place_name
        )
        lines.append(f"Ort / Place: {place_line}")
    if item.text and item.text.strip():
        lines.append("")
        lines.append(item.text.strip())
        lines.append("")
    lines.append(f"Quelle / Source: {item.source.name} ({item.source.url})")
    for extra in item.further_sources:
        lines.append(f"Weitere Quelle / Further source: {extra.name} ({extra.url})")
    if (
        item.text
        and item.text.strip()
        and item.text_source is not None
        and item.text_source.id != item.source.id
    ):
        lines.append(f"Text: {item.text_source.name} ({item.text_source.url})")
    if licence_requires_notice(item.licence) and item.licence is not None:
        lines.append(format_licence_notice(item.licence))
    if (
        item.text
        and item.text.strip()
        and item.text_licence is not None
        and item.text_licence != item.licence
        and licence_requires_notice(item.text_licence)
    ):
        lines.append(f"Text-{format_licence_notice(item.text_licence)}")
    return "\n".join(lines)


def _format_rfc2822_utc(dt: datetime) -> str:
    utc_dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return format_datetime(utc_dt, usegmt=True)


def render_feed_rss(
    *,
    slug: str,
    title: str,
    description: str,
    portal_site: str,
    items: Sequence[RssDateItem],
    as_of: datetime,
    zone: str = "Europe/Berlin",
) -> bytes:
    """Serialize an RSS 2.0 XML document for additions/changes in the last 30 days."""
    tz = ZoneInfo(zone)
    cutoff = as_of.astimezone(UTC) - timedelta(days=RSS_LOOKBACK_DAYS)
    recent = [item for item in items if item.updated_at.astimezone(UTC) >= cutoff]
    recent.sort(
        key=lambda item: (
            -item.updated_at.astimezone(UTC).timestamp(),
            item.starts_on,
            item.starts_at.astimezone(UTC) if item.starts_at else datetime.min.replace(tzinfo=UTC),
            item.event_public_id,
            item.slot_key,
        )
    )

    ET.register_namespace("atom", _ATOM_NS)
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    base = portal_site.rstrip("/")
    rss_url = f"{base}/abo/{slug}.xml"

    ET.SubElement(channel, "title").text = title
    ET.SubElement(channel, "link").text = f"{base}/"
    ET.SubElement(
        channel,
        f"{{{_ATOM_NS}}}link",
        {"href": rss_url, "rel": "self", "type": "application/rss+xml"},
    )
    ET.SubElement(channel, "description").text = description
    ET.SubElement(channel, "language").text = "de"
    if recent:
        latest_update = max(item.updated_at.astimezone(UTC) for item in recent)
        ET.SubElement(channel, "lastBuildDate").text = _format_rfc2822_utc(latest_update)

    for item in recent:
        entry = ET.SubElement(channel, "item")
        ET.SubElement(entry, "title").text = _item_title(item, tz)
        ET.SubElement(entry, "link").text = f"{base}/termin/{item.event_public_id}/"
        guid = ET.SubElement(entry, "guid", {"isPermaLink": "false"})
        guid.text = f"{item.event_public_id}#{item.slot_key}#{item.sequence}"
        ET.SubElement(entry, "pubDate").text = _format_rfc2822_utc(item.updated_at)
        ET.SubElement(entry, "description").text = _item_description(item, tz)
        ET.SubElement(entry, "category").text = item.category

    ET.indent(rss, space="  ")
    xml_bytes = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return xml_bytes + b"\n"


def verify_rss_bytes(rss_bytes: bytes, *, path_label: str = "<rss>") -> None:
    """Parse rendered RSS XML back with ElementTree so malformed XML can never be published."""
    try:
        root = ET.fromstring(rss_bytes)
    except ET.ParseError as exc:
        msg = f"{path_label}: rendered RSS is not well-formed XML"
        raise RssVerificationError(msg) from exc
    if root.tag != "rss" or root.find("channel") is None:
        msg = f"{path_label}: rendered RSS is missing <rss><channel>"
        raise RssVerificationError(msg)
