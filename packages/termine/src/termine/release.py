"""Transactional release for ``termine`` via :mod:`malenter.release`.

Copies only sources carrying a ``[release]`` entry into ``published.termine_*``
under ``SET LOCAL ROLE malenter_release``, calling
:func:`termine.match.get_joined_events` and
:func:`termine.match.get_occurrence_places` directly inside the release
transaction, and writes dataset files via :class:`malenter.release.DatasetReleaseSpec`.
Knows no municipality.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from malenter.instance import InstanceConfig
from malenter.release import (
    DEFAULT_PROJECT_NAME,
    DatasetReleaseSpec,
    PreparedDatasetRelease,
    ReleaseError,
    ReleaseTableExport,
    ReleaseTableSpec,
    SourceRow,
    ensure_utc,
)
from malenter.release import (
    render_license_text as _render_shared_license_text,
)
from termine._match_views import get_joined_events, get_occurrence_places
from termine._release_compute import compute_published_rows, format_bilingual_terms
from termine._release_db import (
    DATASET_ID,
    DATE_COLUMNS,
    FEED_COLUMNS,
    REDIRECT_COLUMNS,
    SELECT_PUBLISHED_DATE_BY_KEY_SQL,
    SELECT_PUBLISHED_FEED_SQL,
    SELECT_PUBLISHED_REDIRECT_SQL,
    SELECT_PUBLISHED_SOURCE_SQL,
    SELECT_PUBLISHED_TAG_SQL,
    SELECT_PUBLISHED_TEXT_SQL,
    SELECT_PUBLISHED_TOMBSTONE_SQL,
    SOURCE_COLUMNS,
    TAG_COLUMNS,
    TEXT_COLUMNS,
    TOMBSTONE_COLUMNS,
    insert_computed_rows,
    load_internal_state,
    load_prior_release_state,
    normalize_date_row,
    normalize_feed_row,
    normalize_redirect_row,
    normalize_source_row,
    normalize_tag_row,
    normalize_text_row,
    normalize_tombstone_row,
)
from termine.catalog import load_optional_categories, validate_source_categories
from termine.feeds import (
    FeedsCatalog,
    load_feeds,
    load_termine_portal_site,
    validate_feeds_against_instance,
)
from termine.sources import CalendarSource, load_all_calendar_sources
from termine.tags import TagsCatalog, load_optional_tags, validate_tags_against_categories

_EMPTY_SELECT_SQL = "SELECT 1 WHERE false"


@dataclass(frozen=True)
class TermineReleaseResult:
    """Summary of one ``termine`` release run."""

    release_id: int
    label: str
    released_at: datetime
    released_by: str
    licence: str
    ars: str
    area_name: str
    dates: int
    feeds: int
    sources: int
    redirects: int
    tombstones: int
    note: str | None
    out_dir: Path | None
    texts: int = 0
    tags: int = 0
    regular_events: int = 0
    regular_dates: int = 0


@dataclass
class _ReleasePreState:
    instance: InstanceConfig
    released_sources: dict[str, CalendarSource]
    feeds_catalog: FeedsCatalog
    portal_site: str
    portal_domain: str
    as_of: datetime
    zone: str
    tags_catalog: TagsCatalog | None = None
    regular_events: int = 0
    regular_dates: int = 0


def render_license_text(
    *,
    label: str,
    licence: str,
    area_name: str,
    ars: str,
    sources: Sequence[CalendarSource],
    project_name: str | None = None,
    files: Sequence[str] = (),
) -> str:
    """Render ``LICENSE.txt`` naming every released source and per-row licence rule."""
    project_label = project_name or DEFAULT_PROJECT_NAME
    if sources:
        lines = ["Released calendar sources included in this snapshot:"]
        for src in sorted(sources, key=lambda s: s.id):
            lic = src.licence or "facts only (no source licence stated)"
            lines.append(f"   - {src.name} ({src.homepage}, {lic}).")
        lines.append(
            "   Rows whose `licence` column names their own licence (for example CC-BY-SA-4.0 or"
        )
        lines.append(
            "   CC-BY-NC-ND-4.0) keep that licence and are not relicensed under the dataset licence."
        )
        source_credit = "\n".join(lines)
    else:
        source_credit = "No calendar sources carried a [release] entry in this release."

    return _render_shared_license_text(
        dataset_id=DATASET_ID,
        label=label,
        licence=licence,
        source_credit=source_credit,
        processor_credit=(f"Compiled and checked by: {project_label} for {area_name} (ARS {ars})."),
        suggested_attribution=(
            f"Calendar data for {area_name} compiled by {project_label}, release {label}; "
            "each row names its announcing source and any per-row licence."
        ),
        files=files,
    )


_EXPORTS: tuple[ReleaseTableExport, ...] = (
    ReleaseTableExport(
        name="dates",
        table_spec_file="published.termine_date.yaml",
        file="dates.csv",
        columns=DATE_COLUMNS,
        key=("event_public_id", "slot_key"),
        normalize_row=normalize_date_row,
        sort_key=lambda r: (str(r[1]), str(r[2])),
        parquet=True,
        allow_empty=True,
    ),
    ReleaseTableExport(
        name="feeds",
        table_spec_file="published.termine_feed.yaml",
        file="feeds.csv",
        columns=FEED_COLUMNS,
        key=("slug",),
        normalize_row=normalize_feed_row,
        sort_key=lambda r: (int(r[1]), str(r[2])),
        parquet=True,
        allow_empty=True,
    ),
    ReleaseTableExport(
        name="sources",
        table_spec_file="published.termine_source.yaml",
        file="sources.csv",
        columns=SOURCE_COLUMNS,
        key=("source_id",),
        normalize_row=normalize_source_row,
        sort_key=lambda r: str(r[1]),
        parquet=True,
        allow_empty=True,
    ),
    ReleaseTableExport(
        name="redirects",
        table_spec_file="published.termine_redirect.yaml",
        file="redirects.csv",
        columns=REDIRECT_COLUMNS,
        key=("joined_public_id",),
        normalize_row=normalize_redirect_row,
        sort_key=lambda r: str(r[1]),
        parquet=True,
        allow_empty=True,
    ),
    ReleaseTableExport(
        name="feed_tombstones",
        table_spec_file="published.termine_feed_tombstone.yaml",
        file="feed_tombstones.csv",
        columns=TOMBSTONE_COLUMNS,
        key=("feed_slug", "event_public_id", "slot_key"),
        normalize_row=normalize_tombstone_row,
        sort_key=lambda r: (str(r[1]), str(r[2]), str(r[3])),
        parquet=True,
        allow_empty=True,
    ),
    ReleaseTableExport(
        name="texts",
        table_spec_file="published.termine_text.yaml",
        file="texts.csv",
        columns=TEXT_COLUMNS,
        key=("event_public_id",),
        normalize_row=normalize_text_row,
        sort_key=lambda r: str(r[1]),
        parquet=True,
        allow_empty=True,
    ),
    ReleaseTableExport(
        name="tags",
        table_spec_file="published.termine_tag.yaml",
        file="tags.csv",
        columns=TAG_COLUMNS,
        key=("slug",),
        normalize_row=normalize_tag_row,
        sort_key=lambda r: (int(r[1]), str(r[2])),
        parquet=True,
        allow_empty=True,
    ),
)


def _build_release_spec(
    *,
    as_of: datetime,
    zone: str,
) -> DatasetReleaseSpec[_ReleasePreState, tuple[CalendarSource, ...], TermineReleaseResult]:
    def before_transaction(instance: InstanceConfig) -> _ReleasePreState:
        all_sources = load_all_calendar_sources(instance.root)
        categories = load_optional_categories(instance.root)
        tags_catalog = load_optional_tags(instance.root)
        validate_source_categories(all_sources, categories)
        validate_tags_against_categories(tags_catalog, categories)
        feeds_catalog = load_feeds(instance.root)
        validate_feeds_against_instance(
            feeds_catalog,
            instance=instance,
            categories=categories,
            sources=all_sources,
        )
        portal_site, portal_domain = load_termine_portal_site(instance.root)
        released_sources = {sid: src for sid, src in all_sources.items() if src.release is not None}
        for src in released_sources.values():
            try:
                format_bilingual_terms(src)
            except ValueError as exc:
                raise ReleaseError(str(exc)) from exc
        return _ReleasePreState(
            instance=instance,
            released_sources=released_sources,
            feeds_catalog=feeds_catalog,
            portal_site=portal_site,
            portal_domain=portal_domain,
            as_of=as_of,
            zone=zone,
            tags_catalog=tags_catalog,
        )

    def prepare(
        _loaded: Mapping[str, Sequence[Sequence[Any]]],
        pre_state: _ReleasePreState | None,
    ) -> PreparedDatasetRelease[tuple[CalendarSource, ...]]:
        assert pre_state is not None
        ordered_sources = tuple(
            pre_state.released_sources[sid] for sid in sorted(pre_state.released_sources)
        )
        source_rows = tuple(
            SourceRow(
                source_id=src.id,
                title=src.title,
                publisher=src.publisher,
                address=src.address,
                licence=src.licence,
            )
            for src in ordered_sources
        )
        manifest_extra = {
            "portal_site": pre_state.portal_site,
            "sources": [
                {
                    "id": src.id,
                    "name": src.name,
                    "homepage": src.homepage,
                    "licence": src.licence,
                }
                for src in ordered_sources
            ],
        }
        return PreparedDatasetRelease(
            source_rows=source_rows,
            manifest_extra=manifest_extra,
            context=ordered_sources,
        )

    regular_counts: list[int] = [0, 0]

    def after_insert(
        cur: psycopg.Cursor[Any],
        release_id: int,
        _loaded: Mapping[str, Sequence[Sequence[Any]]],
        pre_state: _ReleasePreState | None,
    ) -> None:
        assert pre_state is not None
        events, occs_by_event, places_by_id, last_good = load_internal_state(
            cur, pre_state.released_sources
        )
        # Call the two authoritative termine query views inside the release transaction.
        joined_map = get_joined_events(cur.connection, sources=pre_state.released_sources)
        occ_places = get_occurrence_places(cur.connection, zone=pre_state.zone)
        prior = load_prior_release_state(cur, release_id, ars=pre_state.instance.area.ars)
        computed = compute_published_rows(
            ars=pre_state.instance.area.ars,
            portal_site=pre_state.portal_site,
            as_of=pre_state.as_of,
            zone=pre_state.zone,
            released_sources=pre_state.released_sources,
            feeds_catalog=pre_state.feeds_catalog,
            events=events,
            occurrences_by_event=occs_by_event,
            places_by_id=places_by_id,
            occurrence_places=occ_places,
            joined_by_leader_pub=joined_map,
            last_good_by_source=last_good,
            prior_dates=prior.dates,
            prior_tombstones=prior.tombstones,
            prior_max_sequence=prior.max_sequence,
            prior_feeds_history=prior.feeds_history,
            prior_texts=prior.texts,
            tags_catalog=pre_state.tags_catalog,
            prior_release_feeds=prior.release_feeds,
            prior_all_feeds=prior.all_feeds,
        )
        pre_state.regular_events = computed.regular_events
        pre_state.regular_dates = computed.regular_dates
        regular_counts[0] = computed.regular_events
        regular_counts[1] = computed.regular_dates
        insert_computed_rows(cur, release_id, computed)

    tables = (
        ReleaseTableSpec(
            export=_EXPORTS[0],
            select_loaded_sql=_EMPTY_SELECT_SQL,
            insert_published_sql="SELECT 1",
            select_published_sql=SELECT_PUBLISHED_DATE_BY_KEY_SQL,
            to_published_row=lambda rel_id, row: (rel_id, *row),
            select_loaded_params=lambda _inst, _pre: (),
        ),
        ReleaseTableSpec(
            export=_EXPORTS[1],
            select_loaded_sql=_EMPTY_SELECT_SQL,
            insert_published_sql="SELECT 1",
            select_published_sql=SELECT_PUBLISHED_FEED_SQL,
            to_published_row=lambda rel_id, row: (rel_id, *row),
            select_loaded_params=lambda _inst, _pre: (),
        ),
        ReleaseTableSpec(
            export=_EXPORTS[2],
            select_loaded_sql=_EMPTY_SELECT_SQL,
            insert_published_sql="SELECT 1",
            select_published_sql=SELECT_PUBLISHED_SOURCE_SQL,
            to_published_row=lambda rel_id, row: (rel_id, *row),
            select_loaded_params=lambda _inst, _pre: (),
        ),
        ReleaseTableSpec(
            export=_EXPORTS[3],
            select_loaded_sql=_EMPTY_SELECT_SQL,
            insert_published_sql="SELECT 1",
            select_published_sql=SELECT_PUBLISHED_REDIRECT_SQL,
            to_published_row=lambda rel_id, row: (rel_id, *row),
            select_loaded_params=lambda _inst, _pre: (),
        ),
        ReleaseTableSpec(
            export=_EXPORTS[4],
            select_loaded_sql=_EMPTY_SELECT_SQL,
            insert_published_sql="SELECT 1",
            select_published_sql=SELECT_PUBLISHED_TOMBSTONE_SQL,
            to_published_row=lambda rel_id, row: (rel_id, *row),
            select_loaded_params=lambda _inst, _pre: (),
        ),
        ReleaseTableSpec(
            export=_EXPORTS[5],
            select_loaded_sql=_EMPTY_SELECT_SQL,
            insert_published_sql="SELECT 1",
            select_published_sql=SELECT_PUBLISHED_TEXT_SQL,
            to_published_row=lambda rel_id, row: (rel_id, *row),
            select_loaded_params=lambda _inst, _pre: (),
        ),
        ReleaseTableSpec(
            export=_EXPORTS[6],
            select_loaded_sql=_EMPTY_SELECT_SQL,
            insert_published_sql="SELECT 1",
            select_published_sql=SELECT_PUBLISHED_TAG_SQL,
            to_published_row=lambda rel_id, row: (rel_id, *row),
            select_loaded_params=lambda _inst, _pre: (),
        ),
    )

    return DatasetReleaseSpec(
        dataset_id=DATASET_ID,
        tables=tables,
        prepare=prepare,
        render_license=lambda *, label, licence, area_name, ars, context, project_name, files: (
            render_license_text(
                label=label,
                licence=licence,
                area_name=area_name,
                ars=ars,
                sources=context,
                project_name=project_name,
                files=files,
            )
        ),
        build_result=lambda *, release_id, label, released_at, released_by, licence, ars, area_name, row_counts, note, out_dir, context: (
            TermineReleaseResult(
                release_id=release_id,
                label=label,
                released_at=released_at,
                released_by=released_by,
                licence=licence,
                ars=ars,
                area_name=area_name,
                dates=row_counts["dates"],
                feeds=row_counts["feeds"],
                sources=row_counts["sources"],
                redirects=row_counts["redirects"],
                tombstones=row_counts["feed_tombstones"],
                note=note,
                out_dir=out_dir,
                texts=row_counts["texts"],
                tags=row_counts["tags"],
                regular_events=regular_counts[0],
                regular_dates=regular_counts[1],
            )
        ),
        before_transaction=before_transaction,
        after_insert=after_insert,
    )


def release(
    connection: psycopg.Connection[Any],
    instance: InstanceConfig,
    *,
    released_by: str,
    out_dir: Path | None = None,
    note: str | None = None,
    released_at: datetime | None = None,
    as_of: datetime | None = None,
    zone: str = "Europe/Berlin",
    spec_tables_dir: Path | None = None,
) -> TermineReleaseResult:
    """Run one transactional ``termine`` release via :mod:`malenter.release`."""
    effective_released_at = released_at if released_at is not None else datetime.now(UTC)
    effective_as_of = ensure_utc(as_of if as_of is not None else effective_released_at)
    spec = _build_release_spec(as_of=effective_as_of, zone=zone)
    return spec.release(
        connection,
        instance,
        released_by=released_by,
        out_dir=out_dir,
        note=note,
        released_at=effective_released_at,
        spec_tables_dir=spec_tables_dir,
    )


def format_release_summary(result: TermineReleaseResult) -> str:
    """Format an operator-readable summary matching ``malenter.pipeline`` expectations."""
    dest = f" -> {result.out_dir}" if result.out_dir is not None else ""
    return (
        f"release {result.label} (id {result.release_id}): "
        f"{result.dates} date(s), {result.feeds} feed(s), {result.sources} source(s), "
        f"{result.redirects} redirect(s), {result.tombstones} tombstone(s), "
        f"{result.texts} text(s), {result.tags} tag(s), "
        f"{result.regular_events} regular event(s), {result.regular_dates} regular date(s) "
        f"for {result.area_name} ({result.ars}){dest}"
    )
