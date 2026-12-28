"""Column lists, SQL queries and export-row normalizers for ``termine.release``.

Private helper module keeping :mod:`termine._release_db` focused on database
I/O. Knows no municipality.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Any, LiteralString

from termine._release_models import quantize_coord

DATASET_ID = "termine"

DATE_COLUMNS: tuple[str, ...] = (
    "ars",
    "event_public_id",
    "slot_key",
    "original_starts_on",
    "original_start_time",
    "title",
    "summary",
    "starts_on",
    "starts_at",
    "ends_at",
    "ends_on",
    "series",
    "status",
    "place_name",
    "place_address",
    "place_village",
    "place_outside",
    "place_lat",
    "place_lon",
    "category",
    "organiser",
    "feeds",
    "source_id",
    "source_name",
    "source_url",
    "further_sources",
    "change",
    "corrected",
    "read_by_model",
    "licence",
    "council_meeting_source",
    "council_meeting_number",
    "sequence",
    "updated_at",
    "text_updated_at",
    "tags",
    "regular",
)
FEED_COLUMNS: tuple[str, ...] = (
    "ars",
    "position",
    "slug",
    "title_de",
    "title_en",
    "description_de",
    "description_en",
    "feed_group",
    "ics_url",
    "rss_url",
    "ahead",
)
SOURCE_COLUMNS: tuple[str, ...] = (
    "ars",
    "source_id",
    "name",
    "homepage",
    "kind",
    "licence",
    "terms_de",
    "terms_en",
    "last_good_reading",
    "stale",
    "ahead",
)
REDIRECT_COLUMNS: tuple[str, ...] = ("ars", "joined_public_id", "shown_public_id", "source_id")
TOMBSTONE_COLUMNS: tuple[str, ...] = (
    "ars",
    "feed_slug",
    "event_public_id",
    "slot_key",
    "original_starts_on",
    "original_start_time",
    "starts_on",
    "starts_at",
    "ends_at",
    "ends_on",
    "series",
    "title",
    "shown_public_id",
    "source_id",
    "source_name",
    "source_url",
    "sequence",
    "updated_at",
)
TEXT_COLUMNS: tuple[str, ...] = (
    "ars",
    "event_public_id",
    "text",
    "source_id",
    "source_name",
    "source_url",
    "licence",
)
TAG_COLUMNS: tuple[str, ...] = (
    "ars",
    "position",
    "slug",
    "name_de",
    "name_en",
)

SELECT_PUBLISHED_DATE_BY_KEY_SQL: LiteralString = (
    "SELECT ars, event_public_id, slot_key, original_starts_on, original_start_time, "
    "title, summary, starts_on, starts_at, ends_at, ends_on, series, status, "
    "place_name, place_address, place_village, place_outside, place_lat, place_lon, "
    "category, organiser, feeds, source_id, source_name, source_url, further_sources, "
    "change, corrected, read_by_model, licence, council_meeting_source, "
    "council_meeting_number, sequence, updated_at, text_updated_at, tags, regular "
    "FROM published.termine_date WHERE release_id = %s "
    "ORDER BY event_public_id ASC, slot_key ASC"
)
SELECT_PUBLISHED_DATE_BY_START_SQL: LiteralString = (
    "SELECT ars, event_public_id, slot_key, original_starts_on, original_start_time, "
    "title, summary, starts_on, starts_at, ends_at, ends_on, series, status, "
    "place_name, place_address, place_village, place_outside, place_lat, place_lon, "
    "category, organiser, feeds, source_id, source_name, source_url, further_sources, "
    "change, corrected, read_by_model, licence, council_meeting_source, "
    "council_meeting_number, sequence, updated_at, text_updated_at, tags, regular "
    "FROM published.termine_date WHERE release_id = %s "
    "ORDER BY starts_on ASC, starts_at ASC NULLS FIRST, event_public_id ASC, slot_key ASC"
)
SELECT_PUBLISHED_FEED_SQL: LiteralString = (
    "SELECT ars, position, slug, title_de, title_en, description_de, description_en, "
    "feed_group, ics_url, rss_url, ahead "
    "FROM published.termine_feed WHERE release_id = %s ORDER BY position ASC, slug ASC"
)
SELECT_PUBLISHED_SOURCE_SQL: LiteralString = (
    "SELECT ars, source_id, name, homepage, kind, licence, terms_de, terms_en, "
    "last_good_reading, stale, ahead "
    "FROM published.termine_source WHERE release_id = %s ORDER BY source_id ASC"
)
SELECT_PUBLISHED_REDIRECT_SQL: LiteralString = (
    "SELECT ars, joined_public_id, shown_public_id, source_id "
    "FROM published.termine_redirect WHERE release_id = %s ORDER BY joined_public_id ASC"
)
SELECT_PUBLISHED_TOMBSTONE_SQL: LiteralString = (
    "SELECT ars, feed_slug, event_public_id, slot_key, original_starts_on, "
    "original_start_time, starts_on, starts_at, ends_at, ends_on, series, title, "
    "shown_public_id, source_id, source_name, source_url, sequence, updated_at "
    "FROM published.termine_feed_tombstone WHERE release_id = %s "
    "ORDER BY feed_slug ASC, event_public_id ASC, slot_key ASC"
)
SELECT_PUBLISHED_TEXT_SQL: LiteralString = (
    "SELECT ars, event_public_id, text, source_id, source_name, source_url, licence "
    "FROM published.termine_text WHERE release_id = %s "
    "ORDER BY event_public_id ASC"
)
SELECT_PUBLISHED_TAG_SQL: LiteralString = (
    "SELECT ars, position, slug, name_de, name_en "
    "FROM published.termine_tag WHERE release_id = %s "
    "ORDER BY position ASC, slug ASC"
)


def _json_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def normalize_date_row(row: Sequence[Any]) -> tuple[Any, ...]:
    """Normalize a ``published.termine_date`` row for CSV/Parquet export."""
    return (
        str(row[0]).strip(),
        str(row[1]),
        str(row[2]),
        row[3],
        None if row[4] is None else str(row[4]),
        str(row[5]),
        None if row[6] is None else str(row[6]),
        row[7],
        row[8],
        row[9],
        row[10],
        bool(row[11]),
        str(row[12]),
        None if row[13] is None else str(row[13]),
        None if row[14] is None else str(row[14]),
        None if row[15] is None else str(row[15]),
        None if row[16] is None else bool(row[16]),
        None if row[17] is None else quantize_coord(Decimal(str(row[17]))),
        None if row[18] is None else quantize_coord(Decimal(str(row[18]))),
        str(row[19]),
        None if row[20] is None else str(row[20]),
        list(row[21]) if row[21] is not None else [],
        str(row[22]),
        str(row[23]),
        str(row[24]),
        _json_str(row[25]) or "[]",
        _json_str(row[26]),
        list(row[27]) if row[27] is not None else [],
        bool(row[28]),
        None if row[29] is None else str(row[29]),
        None if row[30] is None else str(row[30]),
        None if row[31] is None else str(row[31]),
        int(row[32]),
        row[33],
        row[34] if len(row) > 34 else None,
        list(row[35]) if len(row) > 35 and row[35] is not None else [],
        None if len(row) <= 36 or row[36] is None else bool(row[36]),
    )


def normalize_feed_row(row: Sequence[Any]) -> tuple[Any, ...]:
    """Normalize a ``published.termine_feed`` row for CSV/Parquet export."""
    return (
        str(row[0]).strip(),
        int(row[1]),
        str(row[2]),
        str(row[3]),
        str(row[4]),
        str(row[5]),
        str(row[6]),
        str(row[7]),
        str(row[8]),
        str(row[9]),
        int(row[10]),
    )


def normalize_source_row(row: Sequence[Any]) -> tuple[Any, ...]:
    """Normalize a ``published.termine_source`` row for CSV/Parquet export."""
    return (
        str(row[0]).strip(),
        str(row[1]),
        str(row[2]),
        str(row[3]),
        str(row[4]),
        None if row[5] is None else str(row[5]),
        str(row[6]),
        str(row[7]),
        row[8],
        bool(row[9]),
        int(row[10]),
    )


def normalize_redirect_row(row: Sequence[Any]) -> tuple[Any, ...]:
    """Normalize a ``published.termine_redirect`` row for CSV/Parquet export."""
    return (str(row[0]).strip(), str(row[1]), str(row[2]), str(row[3]))


def normalize_tombstone_row(row: Sequence[Any]) -> tuple[Any, ...]:
    """Normalize a ``published.termine_feed_tombstone`` row for CSV/Parquet export."""
    return (
        str(row[0]).strip(),
        str(row[1]),
        str(row[2]),
        str(row[3]),
        row[4],
        None if row[5] is None else str(row[5]),
        row[6],
        row[7],
        row[8],
        row[9],
        bool(row[10]),
        str(row[11]),
        str(row[12]),
        str(row[13]),
        str(row[14]),
        str(row[15]),
        int(row[16]),
        row[17],
    )


def normalize_text_row(row: Sequence[Any]) -> tuple[Any, ...]:
    """Normalize a ``published.termine_text`` row for CSV/Parquet export."""
    return (
        str(row[0]).strip(),
        str(row[1]),
        str(row[2]),
        str(row[3]),
        str(row[4]),
        str(row[5]),
        None if row[6] is None else str(row[6]),
    )


def normalize_tag_row(row: Sequence[Any]) -> tuple[Any, ...]:
    """Normalize a ``published.termine_tag`` row for CSV/Parquet export."""
    return (
        str(row[0]).strip(),
        int(row[1]),
        str(row[2]),
        str(row[3]),
        str(row[4]),
    )
