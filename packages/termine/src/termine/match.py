"""Transactional place sync, category assignment and cross-source matching for ``termine``.

Runs items 1 to 11 in one transaction (with ``dry_run=True`` issuing zero
database writes while printing the exact same report), checks ``joined_into``
invariants, and re-exports :func:`get_joined_events` for ``te-publish``.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from malenter.instance import InstanceConfig
from termine._match_store import (
    DbEvent,
    DbSourceRecord,
    apply_checked_join,
    event_key_from_records,
    load_db_state,
    occurrence_location_texts,
    resolve_occurrence_place,
    set_event_join,
    sync_places,
)
from termine._match_views import (
    JoinedEventRef,
    OccurrencePlace,
    get_joined_events,
    get_occurrence_places,
)
from termine._store import touch_event_updated_at
from termine.catalog import (
    CategoriesCatalog,
    PlacesCatalog,
    choose_event_place,
    load_optional_categories,
    load_optional_places,
    resolve_category,
    resolve_place_text,
    validate_source_categories,
)
from termine.checks import is_coming_occurrence
from termine.normalize import normalize_place
from termine.rules import (
    LikelyDuplicate,
    MatchEvent,
    MatchOccurrence,
    UnjoinEvent,
    decide_matches,
)
from termine.sources import CalendarSource
from termine.tags import (
    TagsCatalog,
    evaluate_event_tags,
    load_optional_tags,
    validate_tags_against_categories,
)

__all__ = [
    "JoinedEventRef",
    "MatchReport",
    "OccurrencePlace",
    "UnmatchedPlace",
    "format_match_report",
    "get_joined_events",
    "get_occurrence_places",
    "match_instance",
    "set_event_join",
]


@dataclass(frozen=True, slots=True)
class UnmatchedPlace:
    """One printed place text not found in ``termine.place``, with its coming-date count."""

    text: str
    normalized: str
    coming_dates: int


@dataclass(frozen=True, slots=True)
class MatchReport:
    """Summary and diagnostic lists produced by one ``termine match`` run."""

    dry_run: bool
    places_loaded: int
    places_changed: int
    events_updated: int
    joins_created: int
    joins_undone: int
    shown_events: int
    joined_events: int
    open_area_places: tuple[str, ...]
    unmatched_places: tuple[UnmatchedPlace, ...]
    unjoined: tuple[UnjoinEvent, ...]
    likely_duplicates: tuple[LikelyDuplicate, ...]
    tags_changed: int = 0
    events_with_tags: int = 0
    events_without_tags: int = 0
    tag_hits: tuple[tuple[str, int], ...] = ()


def _compute_event_tags(
    db_events: list[DbEvent],
    records_by_event: Mapping[int, list[DbSourceRecord]],
    new_event_category: Mapping[int, str],
    joins: Mapping[int, int],
    *,
    sources: Mapping[str, CalendarSource],
    tags_catalog: TagsCatalog | None,
) -> tuple[dict[int, tuple[str, ...]], int, int, int, tuple[tuple[str, int], ...]]:
    """Compute per-event tags (combining joined sources on leaders) and privacy-safe counts."""
    own_tags: dict[int, tuple[str, ...]] = {}
    source_id_by_event: dict[int, str | None] = {}
    for ev in db_events:
        recs = records_by_event.get(ev.id, [])
        leading_rec = next((r for r in recs if r.leads), recs[0]) if recs else None
        source_id_by_event[ev.id] = leading_rec.source_id if leading_rec is not None else None
        if "tags" in ev.corrected:
            own_tags[ev.id] = ev.tags
        else:
            src_cats = [cat for rec in recs for cat in rec.categories_text]
            own_tags[ev.id] = evaluate_event_tags(
                tags_catalog,
                title=ev.title,
                category=new_event_category[ev.id],
                source_categories=src_cats,
            )

    children_by_leader: dict[int, list[int]] = defaultdict(list)
    for child_id, leader_id in joins.items():
        children_by_leader[leader_id].append(child_id)

    resolved: dict[int, tuple[str, ...]] = {}
    for ev in db_events:
        if "tags" in ev.corrected:
            resolved[ev.id] = ev.tags
            continue
        if ev.id in joins:
            resolved[ev.id] = own_tags[ev.id]
            continue
        leader_sid = source_id_by_event.get(ev.id)
        leader_src = sources.get(leader_sid) if leader_sid is not None else None
        leader_released = leader_src is not None and leader_src.release is not None
        combined = list(own_tags[ev.id])
        for child_id in children_by_leader.get(ev.id, ()):
            child_sid = source_id_by_event.get(child_id)
            child_src = sources.get(child_sid) if child_sid is not None else None
            if leader_released and (child_src is None or child_src.release is None):
                continue
            combined.extend(own_tags[child_id])
        if tags_catalog is not None:
            resolved[ev.id] = tags_catalog.order_slugs(combined)
        else:
            resolved[ev.id] = tuple(dict.fromkeys(combined))

    tags_changed = sum(1 for ev in db_events if resolved[ev.id] != ev.tags)
    shown_events = [ev for ev in db_events if ev.id not in joins]
    events_with_tags = sum(1 for ev in shown_events if resolved[ev.id])
    events_without_tags = len(shown_events) - events_with_tags
    hit_counter: Counter[str] = Counter()
    for ev in shown_events:
        hit_counter.update(resolved[ev.id])

    tag_hits_list: list[tuple[str, int]] = []
    declared_slugs: set[str] = set()
    if tags_catalog is not None:
        for decl in tags_catalog.tags:
            declared_slugs.add(decl.slug)
            tag_hits_list.append((decl.slug, hit_counter.get(decl.slug, 0)))
    for extra_slug in sorted(set(hit_counter) - declared_slugs):
        tag_hits_list.append((extra_slug, hit_counter[extra_slug]))

    return (
        resolved,
        tags_changed,
        events_with_tags,
        events_without_tags,
        tuple(tag_hits_list),
    )


def match_instance(
    conn: psycopg.Connection[Any],
    *,
    instance: InstanceConfig,
    sources: Mapping[str, CalendarSource],
    places: PlacesCatalog | None = None,
    categories: CategoriesCatalog | None = None,
    tags: TagsCatalog | None = None,
    as_of: datetime | None = None,
    updated_at: datetime | None = None,
    zone: str = "Europe/Berlin",
    dry_run: bool = False,
) -> MatchReport:
    """Run places, categories, cross-source matching and tag assignment in one transaction.

    When ``dry_run=True``, executes zero database writes and returns the exact
    same :class:`MatchReport` a live run would produce.
    """
    places_catalog = places if places is not None else load_optional_places(instance.root)
    categories_catalog = (
        categories if categories is not None else load_optional_categories(instance.root)
    )
    tags_catalog = tags if tags is not None else load_optional_tags(instance.root)
    validate_source_categories(sources, categories_catalog)
    validate_tags_against_categories(tags_catalog, categories_catalog)

    ref_time = as_of if as_of is not None else datetime.now(UTC)
    if ref_time.tzinfo is None or ref_time.utcoffset() is None:
        msg = "as_of must be a timezone-aware datetime"
        raise ValueError(msg)
    write_ts = updated_at if updated_at is not None else ref_time
    if write_ts.tzinfo is None or write_ts.utcoffset() is None:
        msg = "updated_at must be a timezone-aware datetime"
        raise ValueError(msg)
    tz = ZoneInfo(zone)

    with conn.transaction(), conn.cursor() as cur:
        place_lookup, pid_to_slug, visibly_changed_pids, places_changed = sync_places(
            cur,
            instance=instance,
            places_catalog=places_catalog,
            dry_run=dry_run,
        )
        db_events, records_by_event, occs_by_event = load_db_state(cur, for_update=not dry_run)

        new_event_place: dict[int, int | None] = {}
        new_occ_place: dict[int, int | None] = {}
        occ_not_found: dict[int, bool] = {}
        new_event_category: dict[int, str] = {}
        occ_loc_by_event: dict[int, dict[int, str | None]] = {}
        visible_changed_events: set[int] = set()

        for ev in db_events:
            recs = records_by_event.get(ev.id, [])
            occs = occs_by_event.get(ev.id, [])
            loc_map = occurrence_location_texts(recs, occs, tz=tz)
            occ_loc_by_event[ev.id] = loc_map
            leading_rec = next((r for r in recs if r.leads), recs[0]) if recs else None
            leading_text = leading_rec.location_text if leading_rec is not None else None
            place_corrected = "place_id" in ev.corrected

            # Item 2 & 3: places via the shared resolve_occurrence_place rule.
            # An event without a source record (from a proposal) prints no place
            # that could replace the one it was released with.
            if not recs or (places_catalog is None and not place_lookup):
                ev_place = ev.place_id
                new_event_place[ev.id] = ev_place
                for occ in occs:
                    new_occ_place[occ.id] = occ.place_id
                    _, is_missing = resolve_occurrence_place(
                        printed_text=loc_map.get(occ.id),
                        event_place_id=ev_place,
                        event_printed_text=leading_text,
                        event_place_corrected=place_corrected,
                        place_lookup=place_lookup,
                    )
                    occ_not_found[occ.id] = is_missing
            elif place_corrected:
                ev_place = ev.place_id
                new_event_place[ev.id] = ev_place
                for occ in occs:
                    resolved_pid, is_missing = resolve_occurrence_place(
                        printed_text=loc_map.get(occ.id),
                        event_place_id=ev_place,
                        event_printed_text=leading_text,
                        event_place_corrected=True,
                        place_lookup=place_lookup,
                    )
                    occ_not_found[occ.id] = is_missing
                    desired_occ_pid = (
                        resolved_pid
                        if resolved_pid is not None and resolved_pid != ev_place
                        else None
                    )
                    new_occ_place[occ.id] = desired_occ_pid
                    if desired_occ_pid != occ.place_id:
                        visible_changed_events.add(ev.id)
            else:
                leading_place = resolve_place_text(leading_text, place_lookup)
                # A date that prints no place is at the event's place, so it has no say in it.
                resolved_per_occ = [
                    resolve_place_text(text, place_lookup)
                    for text in (loc_map.get(occ.id) for occ in occs)
                    if normalize_place(text or "")
                ]
                ev_place = choose_event_place(
                    resolved_per_occ,
                    leading_place=leading_place,
                    tie_key=lambda pid: pid_to_slug.get(pid, str(pid)),
                )
                new_event_place[ev.id] = ev_place
                if ev_place != ev.place_id:
                    visible_changed_events.add(ev.id)
                for occ in occs:
                    resolved_pid, is_missing = resolve_occurrence_place(
                        printed_text=loc_map.get(occ.id),
                        event_place_id=ev_place,
                        event_printed_text=leading_text,
                        event_place_corrected=False,
                        place_lookup=place_lookup,
                    )
                    occ_not_found[occ.id] = is_missing
                    desired_occ_pid = (
                        resolved_pid
                        if resolved_pid is not None and resolved_pid != ev_place
                        else None
                    )
                    new_occ_place[occ.id] = desired_occ_pid
                    if desired_occ_pid != occ.place_id:
                        visible_changed_events.add(ev.id)

            used_pids = {new_event_place[ev.id]} | {new_occ_place[o.id] for o in occs}
            if any(pid in visibly_changed_pids for pid in used_pids if pid is not None):
                visible_changed_events.add(ev.id)

            # Item 3: categories (skip if event.category is protected by corrected).
            if "category" in ev.corrected or not recs:
                new_event_category[ev.id] = ev.category
            else:
                leading_rec = next((r for r in recs if r.leads), recs[0])
                src = sources.get(leading_rec.source_id)
                default_cat = src.default_category if src is not None else ev.category
                rules = categories_catalog.rules if categories_catalog is not None else ()
                desired_cat = resolve_category(
                    leading_rec.categories_text,
                    default_category=default_cat,
                    rules=rules,
                )
                new_event_category[ev.id] = desired_cat
                if desired_cat != ev.category:
                    visible_changed_events.add(ev.id)

        match_events: list[MatchEvent] = []
        for ev in db_events:
            recs = records_by_event.get(ev.id, [])
            if not recs:
                continue
            leading_rec = next((r for r in recs if r.leads), recs[0])
            src = sources.get(leading_rec.source_id)
            rank = src.rank if src is not None else 4
            match_occs = tuple(
                MatchOccurrence(
                    id=o.id,
                    original_starts_on=o.original_starts_on,
                    original_start_time=o.original_start_time,
                    starts_on=o.starts_on,
                    starts_at=o.starts_at,
                    status=o.status,
                )
                for o in occs_by_event.get(ev.id, [])
            )
            match_events.append(
                MatchEvent(
                    event_id=ev.id,
                    public_id=ev.public_id,
                    source_id=leading_rec.source_id,
                    source_rank=rank,
                    event_key=event_key_from_records(recs),
                    title=ev.title,
                    place_id=new_event_place[ev.id],
                    location_text=leading_rec.location_text,
                    council_meeting=ev.council_meeting,
                    current_joined_into=ev.joined_into,
                    occurrences=match_occs,
                )
            )

        decision = decide_matches(match_events, as_of=ref_time, zone=zone)
        new_event_tags, tags_changed, events_with_tags, events_without_tags, tag_hits = (
            _compute_event_tags(
                db_events,
                records_by_event,
                new_event_category,
                decision.joins,
                sources=sources,
                tags_catalog=tags_catalog,
            )
        )

        joins_created = 0
        joins_undone = 0
        to_clear: list[int] = []
        to_set: list[tuple[int, int]] = []
        for ev in db_events:
            old_target = ev.joined_into
            new_target = decision.joins.get(ev.id)
            if old_target == new_target:
                continue
            visible_changed_events.add(ev.id)
            if old_target is not None:
                visible_changed_events.add(old_target)
                to_clear.append(ev.id)
                joins_undone += 1
            if new_target is not None:
                visible_changed_events.add(new_target)
                to_set.append((ev.id, new_target))
                joins_created += 1

        # Unmatched printed places across shown events' coming dates (status != withdrawn).
        unmatched_counts: dict[str, int] = defaultdict(int)
        unmatched_sample: dict[str, str] = {}
        for ev in db_events:
            if ev.id in decision.joins:
                continue
            loc_map = occ_loc_by_event.get(ev.id, {})
            for occ in occs_by_event.get(ev.id, []):
                if occ.status == "withdrawn":
                    continue
                if not is_coming_occurrence(
                    occ.starts_on, occ.starts_at, as_of=ref_time, zone=zone
                ):
                    continue
                if not occ_not_found.get(occ.id, False):
                    continue
                printed = loc_map.get(occ.id)
                if not printed:
                    continue
                norm = normalize_place(printed)
                if not norm:
                    continue
                unmatched_counts[norm] += 1
                unmatched_sample.setdefault(norm, printed)

        unmatched_places = tuple(
            UnmatchedPlace(text=unmatched_sample[norm], normalized=norm, coming_dates=count)
            for norm, count in sorted(unmatched_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        )
        open_area_places = (
            tuple(p.slug for p in places_catalog.places if p.area_open)
            if places_catalog is not None
            else ()
        )

        if not dry_run:
            for ev in db_events:
                desired_pid = new_event_place[ev.id]
                desired_cat = new_event_category[ev.id]
                desired_tags = new_event_tags[ev.id]
                pid_changed = desired_pid != ev.place_id
                cat_changed = desired_cat != ev.category
                ev_tags_changed = desired_tags != ev.tags
                live_corrected: frozenset[str] = ev.corrected
                if pid_changed or cat_changed or ev_tags_changed:
                    corr_row = cur.execute(
                        "SELECT corrected FROM termine.event WHERE id = %s",
                        (ev.id,),
                    ).fetchone()
                    if corr_row is not None:
                        live_corrected = frozenset(str(c) for c in (corr_row[0] or ()))
                if pid_changed and "place_id" not in live_corrected:
                    cur.execute(
                        "UPDATE termine.event SET place_id = %s WHERE id = %s",
                        (desired_pid, ev.id),
                    )
                if cat_changed and "category" not in live_corrected:
                    cur.execute(
                        "UPDATE termine.event SET category = %s WHERE id = %s",
                        (desired_cat, ev.id),
                    )
                if ev_tags_changed and "tags" not in live_corrected:
                    cur.execute(
                        "UPDATE termine.event SET tags = %s WHERE id = %s",
                        (list(desired_tags), ev.id),
                    )
                if not (pid_changed and "place_id" in live_corrected):
                    for occ in occs_by_event.get(ev.id, []):
                        desired_occ_pid = new_occ_place[occ.id]
                        if desired_occ_pid != occ.place_id:
                            cur.execute(
                                "UPDATE termine.occurrence SET place_id = %s WHERE id = %s",
                                (desired_occ_pid, occ.id),
                            )

            for ev_id in to_clear:
                cur.execute("UPDATE termine.event SET joined_into = NULL WHERE id = %s", (ev_id,))
            for ev_id, target_id in to_set:
                apply_checked_join(cur, ev_id, target_id)

            ev_by_id = {ev.id: ev for ev in db_events}
            for ev_id in sorted(visible_changed_events):
                touch_event_updated_at(cur, ev_id, write_ts, existing=ev_by_id[ev_id].updated_at)

        joined_count = len(decision.joins)
        shown_count = len(db_events) - joined_count

    return MatchReport(
        dry_run=dry_run,
        places_loaded=len(places_catalog.places) if places_catalog is not None else 0,
        places_changed=places_changed,
        events_updated=len(visible_changed_events),
        joins_created=joins_created,
        joins_undone=joins_undone,
        shown_events=shown_count,
        joined_events=joined_count,
        open_area_places=open_area_places,
        unmatched_places=unmatched_places,
        unjoined=decision.unjoined,
        likely_duplicates=decision.likely_duplicates,
        tags_changed=tags_changed,
        events_with_tags=events_with_tags,
        events_without_tags=events_without_tags,
        tag_hits=tag_hits,
    )


def format_match_report(report: MatchReport) -> str:
    """Format a :class:`MatchReport` as concise operator-readable lines."""
    lines = [
        f"match: shown={report.shown_events} joined={report.joined_events} "
        f"(+{report.joins_created}/-{report.joins_undone}) "
        f"events_updated={report.events_updated} places={report.places_loaded} "
        f"unmatched_places={len(report.unmatched_places)} "
        f"likely_duplicates={len(report.likely_duplicates)}"
    ]
    if report.tag_hits or report.events_with_tags or report.events_without_tags:
        hits_part = (
            " hits=" + ", ".join(f"{slug}={count}" for slug, count in report.tag_hits)
            if report.tag_hits
            else ""
        )
        lines.append(
            f"tags: with_tags={report.events_with_tags} "
            f"without_tags={report.events_without_tags}{hits_part}"
        )
    if report.open_area_places:
        lines.append(
            f"  open area places ({len(report.open_area_places)}): "
            + ", ".join(report.open_area_places)
        )
    for place in report.unmatched_places:
        lines.append(f"  place not found ({place.coming_dates} coming): {place.text}")
    for undone in report.unjoined:
        lines.append(
            f"  unjoined {undone.source_id} {undone.public_id} ({undone.title!r}) "
            f"from {undone.previous_leader_public_id}"
        )
    for dup in report.likely_duplicates:
        lines.append(
            f"  likely duplicate on {dup.day.isoformat()} ({dup.detail}): "
            f"{dup.leader_source_id} {dup.leader_public_id} ({dup.leader_title!r}) vs "
            f"{dup.other_source_id} {dup.other_public_id} ({dup.other_title!r})"
        )
    return "\n".join(lines)
