"""Pure release computation helpers for :mod:`termine.release`.

Transforms internal ``termine.*`` snapshots, ``get_joined_events`` and
``get_occurrence_places`` outputs, ``feeds.toml`` rules, and prior-release
state into normalized rows for all five ``published.termine_*`` tables.
Knows no municipality.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

from malenter.freeze import format_iso_utc
from termine._match_views import JoinedEventRef, OccurrencePlace
from termine.checks import (
    HORIZON_MONTHS,
    LOOKBACK_DAYS,
    is_change_recent,
    is_coming_occurrence,
)
from termine.feeds import FeedsCatalog, match_occurrence_feeds
from termine.licences import resolve_event_licence
from termine.sources import CalendarSource
from termine.status import STALE_AFTER_HOURS

_COORD_QUANT = Decimal("0.000001")


@dataclass(frozen=True, slots=True)
class RawPlaceInfo:
    """Declared place row joined with optional locality slug and coordinates."""

    id: int
    name: str
    address: str | None
    village: str | None
    outside: bool
    lat: Decimal | None
    lon: Decimal | None


@dataclass(frozen=True, slots=True)
class RawEventRow:
    """Internal ``termine.event`` row with its leading source metadata."""

    id: int
    public_id: uuid.UUID
    title: str
    summary: str | None
    category: str
    organiser: str | None
    origin: str
    read_by_model: bool
    council_meeting: str | None
    corrected: tuple[str, ...]
    licence: str | None
    updated_at: datetime
    joined_into: int | None
    source_id: str
    source_url: str | None
    first_seen_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RawOccurrenceRow:
    """Internal ``termine.occurrence`` row."""

    id: int
    event_id: int
    original_starts_on: date
    original_start_time: time | None
    starts_on: date
    starts_at: datetime | None
    ends_at: datetime | None
    ends_on: date | None
    status: str
    changed_at: datetime | None
    changed_from: Mapping[str, Any] | None


@dataclass(frozen=True, slots=True)
class PriorDateState:
    """Snapshot of a previously published occurrence for monotonic ``SEQUENCE`` and tombstones."""

    event_public_id: str
    slot_key: str
    feeds: tuple[str, ...]
    sequence: int
    fingerprint: tuple[Any, ...]
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class PriorTombstoneState:
    """Snapshot of a previously published feed tombstone."""

    feed_slug: str
    event_public_id: str
    slot_key: str
    shown_public_id: str
    sequence: int
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ComputedReleaseRows:
    """Computed rows for every ``published.termine_*`` table."""

    dates: tuple[tuple[Any, ...], ...]
    feeds: tuple[tuple[Any, ...], ...]
    sources: tuple[tuple[Any, ...], ...]
    redirects: tuple[tuple[Any, ...], ...]
    tombstones: tuple[tuple[Any, ...], ...]


def make_slot_key(original_starts_on: date, original_start_time: time | None) -> str:
    """Format the non-null slot key ``YYYY-MM-DD`` or ``YYYY-MM-DDTHH:MM:SS``."""
    if original_start_time is None:
        return original_starts_on.isoformat()
    return f"{original_starts_on.isoformat()}T{original_start_time.strftime('%H:%M:%S')}"


def quantize_coord(value: float | Decimal | None) -> Decimal | None:
    """Round a WGS84 coordinate to 6 decimal places for ``numeric(9,6)``."""
    if value is None:
        return None
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(_COORD_QUANT)


def format_bilingual_terms(source: CalendarSource) -> tuple[str, str]:
    """Build German and English source-terms notes from ``source.terms_info``."""
    info = source.terms_info
    date_iso = info.read_on.isoformat()
    de = info.note_de if info.note_de else f"{info.note} (geprüft am {date_iso})"
    en = info.note_en if info.note_en else f"{info.note} (checked {date_iso})"
    return (de, en)


def source_kind_for_format(fmt: str) -> str:
    """Map a calendar source's ``format`` to the OpenAPI ``Source.kind`` enum."""
    if fmt == "page":
        return "page"
    return "calendar"


def date_fingerprint(
    *,
    title: str,
    summary: str | None,
    starts_on: date,
    starts_at: datetime | None,
    ends_at: datetime | None,
    ends_on: date | None,
    series: bool = False,
    status: str,
    place_name: str | None,
    place_address: str | None,
    place_village: str | None,
    place_outside: bool | None,
    place_lat: Decimal | None,
    place_lon: Decimal | None,
    category: str,
    organiser: str | None,
    source_url: str,
    licence: str | None,
) -> tuple[Any, ...]:
    """Compute a comparable tuple of reader-visible fields that bump ``SEQUENCE`` on change."""
    return (
        title,
        summary,
        starts_on,
        starts_at.astimezone(UTC) if starts_at is not None else None,
        ends_at.astimezone(UTC) if ends_at is not None else None,
        ends_on,
        series,
        status,
        place_name,
        place_address,
        place_village,
        place_outside,
        place_lat,
        place_lon,
        category,
        organiser,
        source_url,
        licence,
    )


def _in_feed_window(
    occ: RawOccurrenceRow,
    *,
    window_start: date,
    window_end: date,
    tz: ZoneInfo,
) -> bool:
    eff_end = occ.starts_on
    if occ.ends_on is not None and occ.ends_on > eff_end:
        eff_end = occ.ends_on
    elif occ.ends_at is not None:
        end_local = occ.ends_at.astimezone(tz).date()
        if end_local > eff_end:
            eff_end = end_local
    return occ.starts_on <= window_end and eff_end >= window_start


def _format_change_payload(
    occ: RawOccurrenceRow,
    *,
    as_of: datetime,
) -> dict[str, Any] | None:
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


def _resolve_place_fields(
    occ_place: OccurrencePlace | None,
    places_by_id: Mapping[int, RawPlaceInfo],
) -> tuple[str | None, str | None, str | None, bool | None, Decimal | None, Decimal | None]:
    """Map ``get_occurrence_places`` output strictly per Requirement 11."""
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


def _start_key(starts_on: date, starts_at: datetime | None) -> tuple[date, datetime | None]:
    return (starts_on, starts_at.astimezone(UTC) if starts_at is not None else None)


def compute_published_rows(
    *,
    ars: str,
    portal_site: str,
    as_of: datetime,
    zone: str,
    released_sources: Mapping[str, CalendarSource],
    feeds_catalog: FeedsCatalog,
    events: Sequence[RawEventRow],
    occurrences_by_event: Mapping[int, Sequence[RawOccurrenceRow]],
    places_by_id: Mapping[int, RawPlaceInfo],
    occurrence_places: Mapping[int, OccurrencePlace],
    joined_by_leader_pub: Mapping[uuid.UUID, Sequence[JoinedEventRef]],
    last_good_by_source: Mapping[str, datetime | None],
    prior_dates: Mapping[tuple[str, str], PriorDateState],
    prior_tombstones: Mapping[tuple[str, str, str], PriorTombstoneState],
    prior_max_sequence: Mapping[tuple[str, str], int],
    prior_feeds_history: Mapping[tuple[str, str], frozenset[str]],
) -> ComputedReleaseRows:
    """Compute deterministic rows for all five ``published.termine_*`` tables."""
    tz = ZoneInfo(zone)
    as_of_local_date = as_of.astimezone(tz).date()
    window_start = as_of_local_date - timedelta(days=LOOKBACK_DAYS)
    window_end = as_of_local_date + relativedelta(months=HORIZON_MONTHS)
    base_site = portal_site.rstrip("/")

    # Only events belonging to released sources are eligible.
    released_events = [ev for ev in events if ev.source_id in released_sources]
    released_by_id = {ev.id: ev for ev in released_events}

    # If a released event points to an unreleased leader, ignore the unreleased leader
    # so nothing of the unreleased source leaks and the released event still stands.
    shown_events: list[RawEventRow] = []
    joined_events: list[RawEventRow] = []
    for ev in released_events:
        if ev.joined_into is not None and ev.joined_into in released_by_id:
            joined_events.append(ev)
        else:
            shown_events.append(ev)

    date_rows: list[tuple[Any, ...]] = []
    prior_event_pubs: frozenset[str] = frozenset(pub for pub, _slot in prior_dates)
    published_shown_pubs: set[str] = set()
    # Map (shown_pub, feed_slug) -> set of start keys for suppressing duplicate join cancellations.
    shown_starts_in_feed: dict[tuple[str, str], set[tuple[date, datetime | None]]] = defaultdict(
        set
    )
    feed_ahead_counts: dict[str, int] = defaultdict(int)
    source_ahead_counts: dict[str, int] = defaultdict(int)

    for ev in shown_events:
        src = released_sources[ev.source_id]
        ev_occs = list(occurrences_by_event.get(ev.id, ()))
        is_series = len(ev_occs) > 1
        pub_str = str(ev.public_id)
        source_url = ev.source_url or src.homepage
        row_licence = resolve_event_licence(ev.licence, src.licence)

        # Build further_sources strictly from get_joined_events filtered to released sources.
        further_seen: set[tuple[str, str]] = set()
        further_list: list[dict[str, str]] = []
        for ref in joined_by_leader_pub.get(ev.public_id, ()):
            if ref.source_id not in released_sources:
                continue
            j_src = released_sources[ref.source_id]
            j_url = ref.address or j_src.homepage
            dedup_key = (j_src.id, j_url)
            if dedup_key in further_seen:
                continue
            further_seen.add(dedup_key)
            further_list.append({"id": j_src.id, "name": j_src.name, "url": j_url})
        further_list.sort(key=lambda item: (item["id"], item["url"]))

        council_source = src.id if ev.council_meeting is not None else None
        council_number = ev.council_meeting
        sibling_triggered_bump = any(
            o.changed_at is not None
            and o.changed_at.astimezone(UTC) >= ev.updated_at.astimezone(UTC)
            for o in ev_occs
        )

        for occ in ev_occs:
            if not _in_feed_window(occ, window_start=window_start, window_end=window_end, tz=tz):
                continue
            slot_key = make_slot_key(occ.original_starts_on, occ.original_start_time)
            place_name, place_addr, place_village, place_outside, place_lat, place_lon = (
                _resolve_place_fields(occurrence_places.get(occ.id), places_by_id)
            )
            matched_feeds = match_occurrence_feeds(
                feeds_catalog,
                category=ev.category,
                village=place_village,
                source_id=src.id,
                source_feeds=src.feeds,
            )
            change_payload = _format_change_payload(occ, as_of=as_of)

            fp = date_fingerprint(
                title=ev.title,
                summary=ev.summary,
                starts_on=occ.starts_on,
                starts_at=occ.starts_at,
                ends_at=occ.ends_at,
                ends_on=occ.ends_on,
                series=is_series,
                status=occ.status,
                place_name=place_name,
                place_address=place_addr,
                place_village=place_village,
                place_outside=place_outside,
                place_lat=place_lat,
                place_lon=place_lon,
                category=ev.category,
                organiser=ev.organiser,
                source_url=source_url,
                licence=row_licence,
            )
            key = (pub_str, slot_key)
            prev_active = prior_dates.get(key)
            max_seq = prior_max_sequence.get(key)
            if prev_active is not None:
                seq = (
                    prev_active.sequence
                    if prev_active.fingerprint == fp
                    else max(prev_active.sequence, max_seq if max_seq is not None else 0) + 1
                )
            elif max_seq is not None:
                # Re-appeared after being absent/tombstoned (e.g., join undone): bump SEQUENCE.
                seq = max_seq + 1
            elif occ.status in ("withdrawn", "cancelled") or occ.changed_at is not None:
                seq = 1
            else:
                seq = 0

            if prev_active is not None:
                if prev_active.fingerprint == fp and prev_active.updated_at is not None:
                    # Untouched occurrence keeps its prior updated_at so RSS stays quiet for siblings.
                    eff_updated = prev_active.updated_at
                else:
                    eff_updated = ev.updated_at
                    if occ.changed_at is not None and occ.changed_at > eff_updated:
                        eff_updated = occ.changed_at
                    if prev_active.updated_at is not None and eff_updated <= prev_active.updated_at:
                        eff_updated = as_of
            elif pub_str in prior_event_pubs:
                # Newly added/unfolded occurrence of an already-published event.
                eff_updated = ev.updated_at
                if occ.changed_at is not None and occ.changed_at > eff_updated:
                    eff_updated = occ.changed_at
            else:
                # First publication of this event: avoid attributing a sibling's change to untouched dates.
                if occ.changed_at is not None:
                    eff_updated = occ.changed_at
                elif ev.first_seen_at is not None and sibling_triggered_bump:
                    eff_updated = ev.first_seen_at
                else:
                    eff_updated = ev.updated_at

            published_shown_pubs.add(pub_str)
            sk = _start_key(occ.starts_on, occ.starts_at)
            for f_slug in matched_feeds:
                shown_starts_in_feed[(pub_str, f_slug)].add(sk)

            is_coming_active = occ.status in ("confirmed", "tentative") and is_coming_occurrence(
                occ.starts_on, occ.starts_at, as_of=as_of, zone=zone
            )
            if is_coming_active:
                source_ahead_counts[src.id] += 1
                for f_slug in matched_feeds:
                    feed_ahead_counts[f_slug] += 1

            orig_time_str = (
                occ.original_start_time.strftime("%H:%M:%S")
                if occ.original_start_time is not None
                else None
            )
            date_rows.append(
                (
                    ars,
                    pub_str,
                    slot_key,
                    occ.original_starts_on,
                    orig_time_str,
                    ev.title,
                    ev.summary,
                    occ.starts_on,
                    occ.starts_at,
                    occ.ends_at,
                    occ.ends_on,
                    is_series,
                    occ.status,
                    place_name,
                    place_addr,
                    place_village,
                    place_outside,
                    place_lat,
                    place_lon,
                    ev.category,
                    ev.organiser,
                    list(matched_feeds),
                    src.id,
                    src.name,
                    source_url,
                    further_list,
                    change_payload,
                    list(ev.corrected),
                    ev.read_by_model,
                    row_licence,
                    council_source,
                    council_number,
                    seq,
                    eff_updated,
                )
            )

    # Redirects & cancelled-on-join feed tombstones (only for released joined + released shown).
    redirect_rows: list[tuple[Any, ...]] = []
    tombstone_rows: list[tuple[Any, ...]] = []

    for ev in joined_events:
        assert ev.joined_into is not None
        leader = released_by_id[ev.joined_into]
        leader_pub = str(leader.public_id)
        joined_pub = str(ev.public_id)
        if leader_pub not in published_shown_pubs:
            continue
        redirect_rows.append((ars, joined_pub, leader_pub, ev.source_id))

        j_src = released_sources[ev.source_id]
        j_url = ev.source_url or j_src.homepage
        ev_occs = list(occurrences_by_event.get(ev.id, ()))
        is_series = len(ev_occs) > 1

        for occ in ev_occs:
            if not _in_feed_window(occ, window_start=window_start, window_end=window_end, tz=tz):
                continue
            slot_key = make_slot_key(occ.original_starts_on, occ.original_start_time)
            prior_feeds = prior_feeds_history.get((joined_pub, slot_key), frozenset())
            if not prior_feeds:
                continue
            sk = _start_key(occ.starts_on, occ.starts_at)
            orig_time_str = (
                occ.original_start_time.strftime("%H:%M:%S")
                if occ.original_start_time is not None
                else None
            )
            max_seq = prior_max_sequence.get((joined_pub, slot_key), 0)
            for f_slug in sorted(prior_feeds):
                if f_slug not in feeds_catalog.slugs:
                    continue
                if sk in shown_starts_in_feed.get((leader_pub, f_slug), set()):
                    # Suppress duplicate STATUS:CANCELLED when the shown event is in this
                    # same feed with the exact same start.
                    continue
                prev_tomb = prior_tombstones.get((f_slug, joined_pub, slot_key))
                if prev_tomb is not None and prev_tomb.shown_public_id == leader_pub:
                    seq = prev_tomb.sequence
                    tomb_updated = prev_tomb.updated_at
                else:
                    seq = max_seq + 1
                    tomb_updated = max(ev.updated_at, leader.updated_at)
                tombstone_rows.append(
                    (
                        ars,
                        f_slug,
                        joined_pub,
                        slot_key,
                        occ.original_starts_on,
                        orig_time_str,
                        occ.starts_on,
                        occ.starts_at,
                        occ.ends_at,
                        occ.ends_on,
                        is_series,
                        ev.title,
                        leader_pub,
                        j_src.id,
                        j_src.name,
                        j_url,
                        seq,
                        tomb_updated,
                    )
                )

    feed_rows: list[tuple[Any, ...]] = [
        (
            ars,
            feed.position,
            feed.slug,
            feed.title_de,
            feed.title_en,
            feed.description_de,
            feed.description_en,
            feed.group,
            f"{base_site}/abo/{feed.slug}.ics",
            f"{base_site}/abo/{feed.slug}.xml",
            feed_ahead_counts.get(feed.slug, 0),
        )
        for feed in feeds_catalog.feeds
    ]

    stale_limit = timedelta(hours=STALE_AFTER_HOURS)
    source_rows: list[tuple[Any, ...]] = []
    for source_id in sorted(released_sources):
        src = released_sources[source_id]
        terms_de, terms_en = format_bilingual_terms(src)
        last_good = last_good_by_source.get(source_id)
        stale = last_good is None or (as_of - last_good) > stale_limit
        source_rows.append(
            (
                ars,
                src.id,
                src.name,
                src.homepage,
                source_kind_for_format(src.format),
                src.licence,
                terms_de,
                terms_en,
                last_good,
                stale,
                source_ahead_counts.get(src.id, 0),
            )
        )

    date_rows.sort(key=lambda r: (str(r[1]), str(r[2])))
    feed_rows.sort(key=lambda r: (int(r[1]), str(r[2])))
    source_rows.sort(key=lambda r: str(r[1]))
    redirect_rows.sort(key=lambda r: str(r[1]))
    tombstone_rows.sort(key=lambda r: (str(r[1]), str(r[2]), str(r[3])))

    return ComputedReleaseRows(
        dates=tuple(date_rows),
        feeds=tuple(feed_rows),
        sources=tuple(source_rows),
        redirects=tuple(redirect_rows),
        tombstones=tuple(tombstone_rows),
    )
