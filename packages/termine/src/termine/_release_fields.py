"""Pure field-resolution helpers for :mod:`termine._release_compute`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from malenter.freeze import format_iso_utc
from termine._match_views import OccurrencePlace
from termine._release_models import RawEventRow, RawOccurrenceRow, RawPlaceInfo
from termine.checks import is_change_recent
from termine.licences import resolve_event_licence, text_permitted_for_licence
from termine.sources import CalendarSource
from termine.tags import TagsCatalog


def in_feed_window(
    occ: RawOccurrenceRow,
    *,
    window_start: date,
    window_end: date,
    tz: ZoneInfo,
) -> bool:
    """Return True when ``occ`` overlaps ``[window_start, window_end]``."""
    eff_end = occ.starts_on
    if occ.ends_on is not None and occ.ends_on > eff_end:
        eff_end = occ.ends_on
    elif occ.ends_at is not None:
        end_local = occ.ends_at.astimezone(tz).date()
        if end_local > eff_end:
            eff_end = end_local
    return occ.starts_on <= window_end and eff_end >= window_start


def format_change_payload(
    occ: RawOccurrenceRow,
    *,
    as_of: datetime,
) -> dict[str, Any] | None:
    """Format the 14-day change payload for ``published.termine_date.change``."""
    if not is_change_recent(occ.changed_at, as_of=as_of):
        return None
    if not isinstance(occ.changed_from, Mapping) or occ.changed_at is None:
        return None
    starts_on = occ.changed_from.get("starts_on")
    starts_at = occ.changed_from.get("starts_at")
    place = occ.changed_from.get("place")
    if starts_on is None and starts_at is None and place is None:
        return None
    return {
        "at": format_iso_utc(occ.changed_at),
        "starts_on": str(starts_on) if starts_on is not None else None,
        "starts_at": str(starts_at) if starts_at is not None else None,
        "place": str(place) if place is not None else None,
    }


def resolve_place_fields(
    occ_place: OccurrencePlace | None,
    places_by_id: Mapping[int, RawPlaceInfo],
) -> tuple[str | None, str | None, str | None, bool | None, Decimal | None, Decimal | None]:
    """Map ``get_occurrence_places`` output strictly per contract."""
    if occ_place is None:
        return (None, None, None, None, None, None)
    if occ_place.not_found:
        printed = (occ_place.printed_text or "").strip() or None
        if printed is None:
            return (None, None, None, None, None, None)
        # Printed text only: no address, no village, no GEO, never the event's place.
        return (printed, None, None, False, None, None)
    if occ_place.place_id is not None and occ_place.place_id in places_by_id:
        pl = places_by_id[occ_place.place_id]
        village = None if pl.outside else pl.village
        return (pl.name, pl.address, village, pl.outside, pl.lat, pl.lon)
    return (None, None, None, None, None, None)


def start_key(starts_on: date, starts_at: datetime | None) -> tuple[date, datetime | None]:
    """Return a canonical comparable start key for duplicate-cancellation suppression."""
    return (starts_on, starts_at.astimezone(UTC) if starts_at is not None else None)


def resolve_event_text(
    ev: RawEventRow,
    *,
    src: CalendarSource,
    source_url: str,
    row_licence: str | None,
    joined_children: Sequence[RawEventRow],
    released_sources: Mapping[str, CalendarSource],
) -> tuple[str, str, str, str, str | None, datetime] | None:
    """Resolve ``(text, source_id, source_name, source_url, licence, updated_at)`` for a shown event.

    Uses the leading source's text when enabled and permitted; otherwise falls
    back to the first joined released source (in ``further_sources`` order)
    that carries a permitted text.
    """
    if src.texts:
        lead_text = text_permitted_for_licence(ev.text, licence=row_licence)
        if lead_text is not None:
            return (
                lead_text,
                src.id,
                src.name,
                source_url,
                row_licence,
                ev.text_updated_at or ev.updated_at,
            )

    ordered_children = sorted(
        joined_children,
        key=lambda j_ev: (
            j_ev.source_id,
            j_ev.source_url or released_sources[j_ev.source_id].homepage,
            str(j_ev.public_id),
        ),
    )
    for j_ev in ordered_children:
        j_src = released_sources.get(j_ev.source_id)
        if j_src is None or not j_src.texts:
            continue
        j_lic = resolve_event_licence(j_ev.licence, j_src.licence)
        j_text = text_permitted_for_licence(j_ev.text, licence=j_lic)
        if j_text is not None:
            j_url = j_ev.source_url or j_src.homepage
            return (
                j_text,
                j_src.id,
                j_src.name,
                j_url,
                j_lic,
                j_ev.text_updated_at or j_ev.updated_at,
            )
    return None


def resolve_event_tags(
    ev: RawEventRow,
    *,
    joined_children: Sequence[RawEventRow],
    tags_catalog: TagsCatalog | None,
) -> tuple[str, ...]:
    """Return ordered declared tag slugs for a shown event, omitting undeclared slugs."""
    if tags_catalog is None:
        return ()
    if "tags" in ev.corrected:
        combined: list[str] = list(ev.tags)
    else:
        combined = list(ev.tags)
        for child in joined_children:
            combined.extend(child.tags)
    declared = tags_catalog.slugs
    return tags_catalog.order_slugs(slug for slug in combined if slug in declared)
