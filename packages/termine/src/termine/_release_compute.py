"""Pure release computation helpers for :mod:`termine.release`.

Transforms internal ``termine.*`` snapshots, ``get_joined_events`` and
``get_occurrence_places`` outputs, ``feeds.toml`` rules, and prior-release
state into normalized rows for all six ``published.termine_*`` tables.
Knows no municipality.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

from event_feeds.normalize import normalize_for_key
from malenter.freeze import format_iso_utc
from termine._match_views import JoinedEventRef, OccurrencePlace
from termine._release_models import (
    ComputedReleaseRows,
    PriorDateState,
    PriorTextState,
    PriorTombstoneState,
    RawEventRow,
    RawOccurrenceRow,
    RawPlaceInfo,
    date_fingerprint,
    make_slot_key,
    quantize_coord,
    source_kind_for_format,
)
from termine.checks import (
    HORIZON_MONTHS,
    LOOKBACK_DAYS,
    is_change_recent,
    is_coming_occurrence,
)
from termine.feeds import FeedsCatalog, match_occurrence_feeds
from termine.licences import (
    format_bilingual_terms,
    resolve_event_licence,
    text_permitted_for_licence,
)
from termine.sources import CalendarSource
from termine.status import STALE_AFTER_HOURS

__all__ = [
    "ComputedReleaseRows",
    "PriorDateState",
    "PriorTextState",
    "PriorTombstoneState",
    "RawEventRow",
    "RawOccurrenceRow",
    "RawPlaceInfo",
    "compute_published_rows",
    "date_fingerprint",
    "format_bilingual_terms",
    "make_slot_key",
    "quantize_coord",
    "source_kind_for_format",
]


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


# The organiser's own calendar and an authority's: a date of theirs elsewhere is theirs.
_OWN_CALENDAR_RANKS = frozenset({1, 2})


def _start_key(starts_on: date, starts_at: datetime | None) -> tuple[date, datetime | None]:
    return (starts_on, starts_at.astimezone(UTC) if starts_at is not None else None)


def _resolve_event_text(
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
    prior_texts: Mapping[str, PriorTextState] = {},
) -> ComputedReleaseRows:
    """Compute deterministic rows for all six ``published.termine_*`` tables."""
    tz = ZoneInfo(zone)
    as_of_local_date = as_of.astimezone(tz).date()
    window_start = as_of_local_date - timedelta(days=LOOKBACK_DAYS)
    window_end = as_of_local_date + relativedelta(months=HORIZON_MONTHS)
    base_site = portal_site.rstrip("/")

    # Only events belonging to released sources are eligible.
    skipped_titles = {
        source_id: {normalize_for_key(title) for title in src.quirks.skip_titles}
        for source_id, src in released_sources.items()
    }
    released_events = [
        ev
        for ev in events
        if ev.source_id in released_sources
        # Read before its title was declared: gone at once, never a "withdrawn" date.
        and normalize_for_key(ev.title) not in skipped_titles[ev.source_id]
    ]
    released_by_id = {ev.id: ev for ev in released_events}

    # If a released event points to an unreleased leader, ignore the unreleased leader
    # so nothing of the unreleased source leaks and the released event still stands.
    shown_events: list[RawEventRow] = []
    joined_events: list[RawEventRow] = []
    joined_children_by_leader: dict[int, list[RawEventRow]] = defaultdict(list)
    for ev in released_events:
        if ev.joined_into is not None and ev.joined_into in released_by_id:
            joined_events.append(ev)
            joined_children_by_leader[ev.joined_into].append(ev)
        else:
            shown_events.append(ev)

    date_rows: list[tuple[Any, ...]] = []
    text_rows: list[tuple[Any, ...]] = []
    prior_event_pubs: frozenset[str] = frozenset(pub for pub, _slot in prior_dates)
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
        resolved_text = _resolve_event_text(
            ev,
            src=src,
            source_url=source_url,
            row_licence=row_licence,
            joined_children=joined_children_by_leader.get(ev.id, ()),
            released_sources=released_sources,
        )
        prev_text = prior_texts.get(pub_str)
        cur_text_fp = (
            (resolved_text[0], resolved_text[1], resolved_text[3], resolved_text[4])
            if resolved_text is not None
            else None
        )
        prev_text_fp = (
            (prev_text.text, prev_text.source_id, prev_text.source_url, prev_text.licence)
            if prev_text is not None
            else None
        )
        text_changed = cur_text_fp != prev_text_fp
        text_updated_at = resolved_text[5] if resolved_text is not None else None
        emitted_any_date = False

        for occ in ev_occs:
            if not _in_feed_window(occ, window_start=window_start, window_end=window_end, tz=tz):
                continue
            place_name, place_addr, place_village, place_outside, place_lat, place_lon = (
                _resolve_place_fields(occurrence_places.get(occ.id), places_by_id)
            )
            if place_outside and src.rank not in _OWN_CALENDAR_RANKS:
                continue
            emitted_any_date = True
            slot_key = make_slot_key(occ.original_starts_on, occ.original_start_time)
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
                further_sources=further_list,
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
                entered_new_feed = not set(matched_feeds).issubset(prev_active.feeds)
                if (
                    prev_active.fingerprint == fp
                    and not entered_new_feed
                    and prev_active.updated_at is not None
                ):
                    eff_updated = prev_active.updated_at
                else:
                    eff_updated = max(t for t in (ev.updated_at, occ.changed_at) if t is not None)
                    if prev_active.updated_at is not None and eff_updated <= prev_active.updated_at:
                        eff_updated = as_of

                if text_changed:
                    prev_lm = max(
                        (
                            t
                            for t in (prev_active.updated_at, prev_active.text_updated_at)
                            if t is not None
                        ),
                        default=None,
                    )
                    text_cands = [t for t in (text_updated_at, ev.text_updated_at) if t is not None]
                    eff_text_updated: datetime | None = max(text_cands) if text_cands else as_of
                    if prev_lm is not None and eff_text_updated <= prev_lm:
                        eff_text_updated = as_of
                else:
                    eff_text_updated = prev_active.text_updated_at
            elif max_seq is None and pub_str in prior_event_pubs:
                # A series reaching the window's far edge: new as of the source's own change.
                eff_updated = max(t for t in (ev.updated_at, occ.changed_at) if t is not None)
                eff_text_updated = text_updated_at
            else:
                # First published, or back after a join was undone: new to a subscriber today,
                # however long ago the source changed it.
                eff_updated = max(
                    t for t in (ev.updated_at, occ.changed_at, as_of) if t is not None
                )
                eff_text_updated = text_updated_at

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
                    eff_text_updated,
                )
            )

        if emitted_any_date and resolved_text is not None:
            text_val, t_src_id, t_src_name, t_src_url, t_lic, _t_upd = resolved_text
            text_rows.append((ars, pub_str, text_val, t_src_id, t_src_name, t_src_url, t_lic))

    # Redirects & cancelled-on-join feed tombstones (only for released joined + released shown).
    redirect_rows: list[tuple[Any, ...]] = []
    tombstone_rows: list[tuple[Any, ...]] = []

    for ev in joined_events:
        assert ev.joined_into is not None
        leader = released_by_id[ev.joined_into]
        leader_pub = str(leader.public_id)
        joined_pub = str(ev.public_id)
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
                    tomb_updated = max(ev.updated_at, leader.updated_at, as_of)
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
    text_rows.sort(key=lambda r: str(r[1]))

    return ComputedReleaseRows(
        dates=tuple(date_rows),
        feeds=tuple(feed_rows),
        sources=tuple(source_rows),
        redirects=tuple(redirect_rows),
        tombstones=tuple(tombstone_rows),
        texts=tuple(text_rows),
    )
