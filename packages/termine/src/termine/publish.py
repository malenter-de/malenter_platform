"""Build, validate, independently verify and publish every calendar feed and JSON file.

Reads exclusively from a :class:`PublishedTermineRelease` (loaded from
``published.*`` under ``malenter_api`` rights), builds every file listed in
``spec/termine.md`` ("The feeds"), validates JSON against
``spec/api/termine.openapi.yaml``, reads back every ``.ics`` with independent
parsers (aborting before handing on any file on a single discrepancy), and
hands the verified bundle to a :class:`FileUploader`.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from malenter.freeze import ContractValidator, resolve_published_release
from termine.answers import (
    PublishedDateRow,
    PublishedTagRow,
    PublishedTermineRelease,
    PublishedTextRow,
    PublishedTombstoneRow,
    list_dates,
    list_feeds,
    list_sources,
    load_previously_published_paths,
    load_release,
)
from termine.freeze import load_contract_validator
from termine.ics import (
    IcsEventSpec,
    SourceAttribution,
    build_event_description,
    date_uid,
    ical_status_for_occurrence,
    render_ics_calendar,
)
from termine.ics_verify import verify_ics_against_published_rows, verify_ics_bytes
from termine.rss import RssDateItem, render_feed_rss, verify_rss_bytes
from termine.upload import FileUploader, UploadReport, sync_published_files


@dataclass(frozen=True)
class PublishedBundle:
    """Verified map of contract-relative paths to UTF-8 file bytes."""

    files: dict[str, bytes]
    feed_count: int
    event_file_count: int
    redirect_file_count: int


def _location_for_ics(row: PublishedDateRow) -> str | None:
    if row.place_name is None:
        return None
    if row.place_address:
        return f"{row.place_name}, {row.place_address}"
    return row.place_name


def _date_row_to_ics_spec(
    row: PublishedDateRow,
    *,
    portal_site: str,
    portal_domain: str,
    text_row: PublishedTextRow | None = None,
    tag_name_de_by_slug: Mapping[str, str] = {},
) -> IcsEventSpec:
    portal_event_url = f"{portal_site}/termin/{row.event_public_id}/"
    # Council meetings link to the council system's address (agenda publication status is not
    # tracked by the calendar dataset); every other event links to its portal page.
    event_url = row.source_url if row.council_meeting_number is not None else portal_event_url
    source_attr = SourceAttribution(id=row.source_id, name=row.source_name, url=row.source_url)
    further = tuple(
        SourceAttribution(id=fs["id"], name=fs["name"], url=fs["url"]) for fs in row.further_sources
    )
    geo = (
        (row.place_lat, row.place_lon)
        if row.place_lat is not None and row.place_lon is not None
        else None
    )
    text_source = (
        SourceAttribution(id=text_row.source_id, name=text_row.source_name, url=text_row.source_url)
        if text_row is not None
        else None
    )
    description = build_event_description(
        summary=row.summary,
        status=row.status,
        source=source_attr,
        further_sources=further,
        licence=row.licence,
        change=row.change,
        portal_event_url=portal_event_url,
        text=text_row.text if text_row is not None else None,
        text_source=text_source,
        text_licence=text_row.licence if text_row is not None else None,
    )
    effective_last_modified = (
        max(row.updated_at, row.text_updated_at)
        if row.text_updated_at is not None
        else row.updated_at
    )
    ics_categories = tuple(
        dict.fromkeys(
            [
                row.category,
                *(tag_name_de_by_slug[slug] for slug in row.tags if slug in tag_name_de_by_slug),
            ]
        )
    )
    return IcsEventSpec(
        uid=date_uid(
            row.event_public_id, row.original_starts_on, row.original_start_time, portal_domain
        ),
        starts_on=row.starts_on,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        ends_on=row.ends_on,
        status=ical_status_for_occurrence(row.status),
        sequence=row.sequence,
        last_modified=effective_last_modified,
        summary=row.title,
        location=_location_for_ics(row),
        geo=geo,
        categories=ics_categories,
        url=event_url,
        description=description,
    )


def _tombstone_to_ics_spec(
    row: PublishedTombstoneRow,
    *,
    portal_site: str,
    portal_domain: str,
) -> IcsEventSpec:
    shown_url = f"{portal_site}/termin/{row.shown_public_id}/"
    source_attr = SourceAttribution(id=row.source_id, name=row.source_name, url=row.source_url)
    description = build_event_description(
        summary=None,
        status="cancelled",
        source=source_attr,
        merged_into_url=shown_url,
    )
    return IcsEventSpec(
        uid=date_uid(
            row.event_public_id, row.original_starts_on, row.original_start_time, portal_domain
        ),
        starts_on=row.starts_on,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        ends_on=row.ends_on,
        status="CANCELLED",
        sequence=row.sequence,
        last_modified=row.updated_at,
        summary=row.title,
        location=None,
        geo=None,
        categories=(),
        url=shown_url,
        description=description,
    )


def _date_row_to_rss_item(
    row: PublishedDateRow,
    *,
    text_row: PublishedTextRow | None = None,
) -> RssDateItem:
    text_source = (
        SourceAttribution(id=text_row.source_id, name=text_row.source_name, url=text_row.source_url)
        if text_row is not None
        else None
    )
    return RssDateItem(
        event_public_id=row.event_public_id,
        slot_key=row.slot_key,
        title=row.title,
        summary=row.summary,
        starts_on=row.starts_on,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        ends_on=row.ends_on,
        status=row.status,
        place_name=row.place_name,
        place_address=row.place_address,
        category=row.category,
        source=SourceAttribution(id=row.source_id, name=row.source_name, url=row.source_url),
        further_sources=tuple(
            SourceAttribution(id=fs["id"], name=fs["name"], url=fs["url"])
            for fs in row.further_sources
        ),
        licence=row.licence,
        sequence=row.sequence,
        updated_at=row.updated_at,
        text=text_row.text if text_row is not None else None,
        text_source=text_source,
        text_licence=text_row.licence if text_row is not None else None,
    )


def _encode_json(payload: dict[str, object]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode(
        "utf-8"
    )


def build_published_files(
    data: PublishedTermineRelease,
    *,
    dtstamp: datetime | None = None,
    as_of: datetime | None = None,
    zone: str = "Europe/Berlin",
    spec_path: Path | None = None,
    validator: ContractValidator | None = None,
) -> PublishedBundle:
    """Render, OpenAPI-validate and independently verify every file of the calendar.

    Verifies EVERY generated ``.ics`` file with :func:`verify_ics_bytes` before
    returning; a single verification failure raises and returns nothing.
    """
    effective_validator = load_contract_validator(spec_path) if validator is None else validator
    stamp = dtstamp if dtstamp is not None else datetime.now(UTC)
    ref_time = (
        as_of
        if as_of is not None
        else (
            data.release.released_at
            if isinstance(data.release.released_at, datetime)
            else datetime.fromisoformat(str(data.release.released_at))
        )
    )
    portal_site = data.portal_site
    portal_domain = data.portal_domain

    files: dict[str, bytes] = {}

    # 1. JSON files validated against spec/api/termine.openapi.yaml.
    json_payloads = (
        ("listDates", "/api/v1/dates.json", list_dates(data)),
        ("listFeeds", "/api/v1/feeds.json", list_feeds(data)),
        ("listSources", "/api/v1/sources.json", list_sources(data)),
    )
    for op_id, address, payload in json_payloads:
        effective_validator.validate(op_id, address, payload)
        files[address.lstrip("/")] = _encode_json(payload)

    # Index dates by feed and by shown event, plus tombstones by feed, texts by event, tags by slug.
    texts_by_event: dict[str, PublishedTextRow] = {t.event_public_id: t for t in data.texts}
    tags_by_slug: dict[str, PublishedTagRow] = {tag.slug: tag for tag in data.tags}
    tag_name_de_by_slug: dict[str, str] = {tag.slug: tag.name_de for tag in data.tags}
    dates_by_feed: dict[str, list[PublishedDateRow]] = defaultdict(list)
    dates_by_event: dict[str, list[PublishedDateRow]] = defaultdict(list)
    for row in data.dates:
        dates_by_event[row.event_public_id].append(row)
        for slug in row.feeds:
            dates_by_feed[slug].append(row)

    tombstones_by_feed: dict[str, list[PublishedTombstoneRow]] = defaultdict(list)
    for tb in data.tombstones:
        tombstones_by_feed[tb.feed_slug].append(tb)

    # 2. Per-feed .ics and .xml files.
    ics_to_verify: list[
        tuple[
            str,
            bytes,
            list[IcsEventSpec],
            list[PublishedDateRow],
            list[PublishedTombstoneRow],
        ]
    ] = []
    for feed in sorted(data.feeds, key=lambda f: (f.position, f.slug)):
        feed_dates = dates_by_feed.get(feed.slug, [])
        feed_tombs = tombstones_by_feed.get(feed.slug, [])
        specs: list[IcsEventSpec] = [
            _date_row_to_ics_spec(
                row,
                portal_site=portal_site,
                portal_domain=portal_domain,
                text_row=texts_by_event.get(row.event_public_id),
                tag_name_de_by_slug=tag_name_de_by_slug,
            )
            for row in feed_dates
        ]
        specs.extend(
            _tombstone_to_ics_spec(tb, portal_site=portal_site, portal_domain=portal_domain)
            for tb in feed_tombs
        )
        specs.sort(
            key=lambda s: (
                s.starts_on,
                s.starts_at.astimezone(UTC) if s.starts_at else datetime.min.replace(tzinfo=UTC),
                s.uid,
            )
        )
        ics_path = f"abo/{feed.slug}.ics"
        bilingual_desc = (
            feed.description_de
            if feed.description_de == feed.description_en
            else f"{feed.description_de} / {feed.description_en}"
        )
        # German title is the local primary calendar sidebar label; X-WR-CALDESC carries DE + EN.
        ics_bytes = render_ics_calendar(
            cal_name=feed.title_de,
            cal_desc=bilingual_desc,
            domain=portal_domain,
            events=specs,
            dtstamp=stamp,
            zone=zone,
        )
        ics_to_verify.append((ics_path, ics_bytes, specs, feed_dates, feed_tombs))
        files[ics_path] = ics_bytes

        rss_path = f"abo/{feed.slug}.xml"
        rss_items = [
            _date_row_to_rss_item(row, text_row=texts_by_event.get(row.event_public_id))
            for row in feed_dates
        ]
        rss_bytes = render_feed_rss(
            slug=feed.slug,
            title=feed.title_de,
            description=bilingual_desc,
            portal_site=portal_site,
            items=rss_items,
            as_of=ref_time,
            zone=zone,
        )
        verify_rss_bytes(rss_bytes, path_label=rss_path)
        files[rss_path] = rss_bytes

    # 3. Single-event .ics files for shown events and redirect aliases for joined events.
    event_ics_by_pub: dict[str, tuple[bytes, list[IcsEventSpec], list[PublishedDateRow]]] = {}
    for event_pub in sorted(dates_by_event):
        ev_rows = dates_by_event[event_pub]
        ev_specs = [
            _date_row_to_ics_spec(
                row,
                portal_site=portal_site,
                portal_domain=portal_domain,
                text_row=texts_by_event.get(row.event_public_id),
                tag_name_de_by_slug=tag_name_de_by_slug,
            )
            for row in ev_rows
        ]
        ev_specs.sort(
            key=lambda s: (
                s.starts_on,
                s.starts_at.astimezone(UTC) if s.starts_at else datetime.min.replace(tzinfo=UTC),
                s.uid,
            )
        )
        ev_bytes = render_ics_calendar(
            cal_name=ev_rows[0].title,
            domain=portal_domain,
            events=ev_specs,
            dtstamp=stamp,
            zone=zone,
        )
        ev_path = f"termin/{event_pub}.ics"
        ics_to_verify.append((ev_path, ev_bytes, ev_specs, ev_rows, []))
        files[ev_path] = ev_bytes
        event_ics_by_pub[event_pub] = (ev_bytes, ev_specs, ev_rows)

    redirect_count = 0
    for red in sorted(data.redirects, key=lambda r: r.joined_public_id):
        shown_entry = event_ics_by_pub.get(red.shown_public_id)
        if shown_entry is None:
            continue
        shown_bytes, shown_specs, shown_rows = shown_entry
        red_path = f"termin/{red.joined_public_id}.ics"
        # The joined event's address serves the shown event's dates under their own UIDs.
        ics_to_verify.append((red_path, shown_bytes, shown_specs, shown_rows, []))
        files[red_path] = shown_bytes
        redirect_count += 1

    # 4. Read back EVERY .ics with independent parsers BEFORE handing any file on.
    for path_label, ics_bytes, specs, date_rows, tombstone_rows in ics_to_verify:
        verify_ics_bytes(ics_bytes, specs, zone=zone, path_label=path_label)
        verify_ics_against_published_rows(
            ics_bytes,
            date_rows=date_rows,
            tombstone_rows=tombstone_rows,
            texts_by_event=texts_by_event,
            tags_by_slug=tags_by_slug,
            portal_domain=portal_domain,
            zone=zone,
            path_label=path_label,
        )

    return PublishedBundle(
        files=files,
        feed_count=len(data.feeds),
        event_file_count=len(dates_by_event),
        redirect_file_count=redirect_count,
    )


def publish_release(
    source_data: PublishedTermineRelease | psycopg.Connection[Any],
    uploader: FileUploader,
    *,
    release: str = "latest",
    ars: str | None = None,
    dtstamp: datetime | None = None,
    as_of: datetime | None = None,
    zone: str = "Europe/Berlin",
    spec_path: Path | None = None,
    state_path: Path | None = None,
    previously_managed: Collection[str] | None = None,
) -> tuple[PublishedBundle, UploadReport]:
    """Load (if needed), build, verify and upload a published calendar release.

    When reading from a database connection, pass ``ars`` (for example via
    ``--instance`` on the CLI) in shared multi-municipality databases so the
    release for that municipality is selected rather than whichever municipality
    released last. What this program wrote before, and may therefore delete, is
    what the file at ``state_path`` names; without one it is derived from every
    other ``published.termine_*`` release of ``ars``. An explicit
    ``previously_managed`` set is added to either.
    """
    data = resolve_published_release(
        source_data,
        PublishedTermineRelease,
        lambda conn, rel: load_release(conn, rel, ars=ars),
        release,
    )
    effective_prior: set[str] | None = (
        set(previously_managed) if previously_managed is not None else None
    )
    state_known = state_path is not None and state_path.is_file()
    if not isinstance(source_data, PublishedTermineRelease) and not state_known:
        db_prior = load_previously_published_paths(
            source_data,
            ars=data.release.ars,
            current_release_id=data.release.release_id,
        )
        effective_prior = (effective_prior or set()) | set(db_prior)
    bundle = build_published_files(
        data,
        dtstamp=dtstamp,
        as_of=as_of,
        zone=zone,
        spec_path=spec_path,
    )
    report = sync_published_files(
        bundle.files,
        uploader,
        state_path=state_path,
        previously_managed=effective_prior,
    )
    return (bundle, report)
