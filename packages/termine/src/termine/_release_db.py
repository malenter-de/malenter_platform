"""Database I/O for ``termine.release``.

Private helper module keeping :mod:`termine.release` focused on
:class:`malenter.release.DatasetReleaseSpec` wiring. Knows no municipality.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from termine._release_models import (
    ComputedReleaseRows,
    PriorDateState,
    PriorReleaseState,
    PriorTextState,
    PriorTombstoneState,
    RawEventRow,
    RawOccurrenceRow,
    RawPlaceInfo,
    date_fingerprint,
    quantize_coord,
)
from termine._release_sql import (
    DATASET_ID,
    DATE_COLUMNS,
    FEED_COLUMNS,
    REDIRECT_COLUMNS,
    SELECT_PUBLISHED_DATE_BY_KEY_SQL,
    SELECT_PUBLISHED_DATE_BY_START_SQL,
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
    normalize_date_row,
    normalize_feed_row,
    normalize_redirect_row,
    normalize_source_row,
    normalize_tag_row,
    normalize_text_row,
    normalize_tombstone_row,
)
from termine.sources import CalendarSource

__all__ = [
    "DATASET_ID",
    "DATE_COLUMNS",
    "FEED_COLUMNS",
    "REDIRECT_COLUMNS",
    "SELECT_PUBLISHED_DATE_BY_KEY_SQL",
    "SELECT_PUBLISHED_DATE_BY_START_SQL",
    "SELECT_PUBLISHED_FEED_SQL",
    "SELECT_PUBLISHED_REDIRECT_SQL",
    "SELECT_PUBLISHED_SOURCE_SQL",
    "SELECT_PUBLISHED_TAG_SQL",
    "SELECT_PUBLISHED_TEXT_SQL",
    "SELECT_PUBLISHED_TOMBSTONE_SQL",
    "SOURCE_COLUMNS",
    "TAG_COLUMNS",
    "TEXT_COLUMNS",
    "TOMBSTONE_COLUMNS",
    "insert_computed_rows",
    "load_internal_state",
    "load_prior_release_state",
    "normalize_date_row",
    "normalize_feed_row",
    "normalize_redirect_row",
    "normalize_source_row",
    "normalize_tag_row",
    "normalize_text_row",
    "normalize_tombstone_row",
]


def load_internal_state(
    cur: psycopg.Cursor[Any],
    released_sources: Mapping[str, CalendarSource],
) -> tuple[
    list[RawEventRow],
    dict[int, list[RawOccurrenceRow]],
    dict[int, RawPlaceInfo],
    dict[str, datetime | None],
]:
    """Read internal ``termine.*`` rows needed by ``compute_published_rows``."""
    ev_rows = cur.execute(
        "SELECT DISTINCT ON (e.id) e.id, e.public_id, e.title, e.summary, e.category, "
        "org.name, e.origin, e.read_by_model, e.council_meeting, e.corrected, e.licence, "
        "e.updated_at, e.joined_into, sr.source_id, sr.url, e.text, e.text_updated_at, e.tags "
        "FROM termine.event e "
        "JOIN termine.event_record er ON er.event_id = e.id "
        "JOIN termine.source_record sr ON sr.id = er.record_id "
        "LEFT JOIN termine.organiser org ON org.id = e.organiser_id "
        "ORDER BY e.id ASC, er.leads DESC, sr.id ASC"
    ).fetchall()
    events = [
        RawEventRow(
            id=int(r[0]),
            public_id=r[1] if isinstance(r[1], uuid.UUID) else uuid.UUID(str(r[1])),
            title=str(r[2]),
            summary=None if r[3] is None else str(r[3]),
            category=str(r[4]),
            organiser=None if r[5] is None else str(r[5]),
            origin=str(r[6]),
            read_by_model=bool(r[7]),
            council_meeting=None if r[8] is None else str(r[8]),
            corrected=tuple(str(c) for c in (r[9] or ())),
            licence=None if r[10] is None else str(r[10]),
            updated_at=r[11],
            joined_into=None if r[12] is None else int(r[12]),
            source_id=str(r[13]),
            source_url=None if r[14] is None else str(r[14]),
            text=None if r[15] is None else str(r[15]),
            text_updated_at=r[16] if len(r) > 16 else None,
            tags=tuple(str(t) for t in (r[17] or ())) if len(r) > 17 else (),
        )
        for r in ev_rows
    ]

    occ_rows = cur.execute(
        """
        SELECT
            id, event_id, original_starts_on, original_start_time,
            starts_on, starts_at, ends_at, ends_on,
            status, changed_at, changed_from
        FROM termine.occurrence
        ORDER BY event_id ASC, id ASC
        """
    ).fetchall()
    occs_by_event: dict[int, list[RawOccurrenceRow]] = defaultdict(list)
    for r in occ_rows:
        occs_by_event[int(r[1])].append(
            RawOccurrenceRow(
                id=int(r[0]),
                event_id=int(r[1]),
                original_starts_on=r[2],
                original_start_time=r[3],
                starts_on=r[4],
                starts_at=r[5],
                ends_at=r[6],
                ends_on=r[7],
                status=str(r[8]),
                changed_at=r[9],
                changed_from=dict(r[10]) if isinstance(r[10], Mapping) else None,
            )
        )

    place_rows = cur.execute(
        """
        SELECT
            p.id, p.name, p.address, p.outside,
            a.key_scheme, a.key,
            CASE WHEN p.geom IS NOT NULL THEN ST_Y(p.geom) ELSE NULL END,
            CASE WHEN p.geom IS NOT NULL THEN ST_X(p.geom) ELSE NULL END
        FROM termine.place p
        LEFT JOIN core.area a ON a.id = p.area_id
        ORDER BY p.id ASC
        """
    ).fetchall()
    places_by_id: dict[int, RawPlaceInfo] = {}
    for r in place_rows:
        village: str | None = None
        if r[4] == "local" and r[5] is not None and ":" in str(r[5]):
            village = str(r[5]).split(":", 1)[1]
        places_by_id[int(r[0])] = RawPlaceInfo(
            id=int(r[0]),
            name=str(r[1]),
            address=None if r[2] is None else str(r[2]),
            village=village,
            outside=bool(r[3]),
            lat=quantize_coord(r[6]),
            lon=quantize_coord(r[7]),
        )

    last_good: dict[str, datetime | None] = {}
    for sid in sorted(released_sources):
        row = cur.execute(
            """
            SELECT fetched_at
            FROM termine.run
            WHERE source_id = %s AND state = 'ok' AND held = false
            ORDER BY fetched_at DESC, id DESC
            LIMIT 1
            """,
            (sid,),
        ).fetchone()
        last_good[sid] = row[0] if row is not None else None

    return (events, occs_by_event, places_by_id, last_good)


def load_prior_release_state(
    cur: psycopg.Cursor[Any],
    current_release_id: int,
    *,
    ars: str,
) -> PriorReleaseState:
    """Read previous ``published.termine_*`` state for ``ars`` for SEQUENCE, texts and tombstones."""
    prev_rel = cur.execute(
        """
        SELECT release_id
        FROM published.release
        WHERE dataset_id = %s AND ars = %s AND release_id <> %s
        ORDER BY released_at DESC, release_id DESC
        LIMIT 1
        """,
        (DATASET_ID, ars, current_release_id),
    ).fetchone()
    if prev_rel is None:
        return PriorReleaseState(
            dates={},
            tombstones={},
            max_sequence={},
            feeds_history={},
            texts={},
            release_feeds=None,
            all_feeds={},
        )

    prev_release_id = int(prev_rel[0])
    prior_dates: dict[tuple[str, str], PriorDateState] = {}
    for r in cur.execute(
        "SELECT event_public_id, slot_key, feeds, sequence, series, title, summary, "
        "starts_on, starts_at, ends_at, ends_on, status, place_name, place_address, "
        "place_village, place_outside, place_lat, place_lon, category, organiser, "
        "source_url, licence, updated_at, further_sources, text_updated_at, regular "
        "FROM published.termine_date WHERE release_id = %s",
        (prev_release_id,),
    ).fetchall():
        key = (str(r[0]), str(r[1]))
        raw_fs = r[23] if len(r) > 23 else ()
        fs_list = json.loads(raw_fs) if isinstance(raw_fs, str) else (raw_fs or ())
        fp = date_fingerprint(
            title=str(r[5]),
            summary=None if r[6] is None else str(r[6]),
            starts_on=r[7],
            starts_at=r[8],
            ends_at=r[9],
            ends_on=r[10],
            status=str(r[11]),
            place_name=None if r[12] is None else str(r[12]),
            place_address=None if r[13] is None else str(r[13]),
            place_village=None if r[14] is None else str(r[14]),
            place_outside=None if r[15] is None else bool(r[15]),
            place_lat=None if r[16] is None else quantize_coord(Decimal(str(r[16]))),
            place_lon=None if r[17] is None else quantize_coord(Decimal(str(r[17]))),
            category=str(r[18]),
            organiser=None if r[19] is None else str(r[19]),
            source_url=str(r[20]),
            licence=None if r[21] is None else str(r[21]),
            further_sources=fs_list,
        )
        prior_dates[key] = PriorDateState(
            event_public_id=key[0],
            slot_key=key[1],
            feeds=tuple(str(f) for f in (r[2] or ())),
            sequence=int(r[3]),
            fingerprint=fp,
            updated_at=r[22] if len(r) > 22 else None,
            text_updated_at=r[24] if len(r) > 24 else None,
            regular=None if len(r) <= 25 or r[25] is None else bool(r[25]),
        )

    prior_tombstones: dict[tuple[str, str, str], PriorTombstoneState] = {}
    for r in cur.execute(
        """
        SELECT feed_slug, event_public_id, slot_key, shown_public_id, sequence, updated_at
        FROM published.termine_feed_tombstone
        WHERE release_id = %s
        """,
        (prev_release_id,),
    ).fetchall():
        tkey = (str(r[0]), str(r[1]), str(r[2]))
        prior_tombstones[tkey] = PriorTombstoneState(
            feed_slug=tkey[0],
            event_public_id=tkey[1],
            slot_key=tkey[2],
            shown_public_id=str(r[3]),
            sequence=int(r[4]),
            updated_at=r[5],
        )

    max_seq: dict[tuple[str, str], int] = {}
    feeds_hist: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in cur.execute(
        """
        SELECT event_public_id, slot_key, max(sequence)
        FROM published.termine_date
        WHERE ars = %s AND release_id <> %s
        GROUP BY event_public_id, slot_key
        """,
        (ars, current_release_id),
    ).fetchall():
        key = (str(r[0]), str(r[1]))
        max_seq[key] = max(max_seq.get(key, -1), int(r[2]))
    for r in cur.execute(
        """
        SELECT event_public_id, slot_key, max(sequence)
        FROM published.termine_feed_tombstone
        WHERE ars = %s AND release_id <> %s
        GROUP BY event_public_id, slot_key
        """,
        (ars, current_release_id),
    ).fetchall():
        key = (str(r[0]), str(r[1]))
        max_seq[key] = max(max_seq.get(key, -1), int(r[2]))
    all_feeds: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in cur.execute(
        """
        SELECT DISTINCT event_public_id, slot_key, unnest(feeds)
        FROM published.termine_date
        WHERE ars = %s AND release_id <> %s
        """,
        (ars, current_release_id),
    ).fetchall():
        all_feeds[(str(r[0]), str(r[1]))].add(str(r[2]))
    for key, st in prior_dates.items():
        feeds_hist[key].update(st.feeds)
        all_feeds[key].update(st.feeds)
    for (f_slug, pub_id, slot_key), _tb in prior_tombstones.items():
        feeds_hist[(pub_id, slot_key)].add(f_slug)
        all_feeds[(pub_id, slot_key)].add(f_slug)

    prior_release_feeds = frozenset(
        str(r[0])
        for r in cur.execute(
            "SELECT slug FROM published.termine_feed WHERE release_id = %s",
            (prev_release_id,),
        ).fetchall()
    )

    prior_texts: dict[str, PriorTextState] = {}
    for r in cur.execute(
        """
        SELECT event_public_id, text, source_id, source_url, licence
        FROM published.termine_text
        WHERE release_id = %s
        """,
        (prev_release_id,),
    ).fetchall():
        pub_id = str(r[0])
        prior_texts[pub_id] = PriorTextState(
            event_public_id=pub_id,
            text=str(r[1]),
            source_id=str(r[2]),
            source_url=str(r[3]),
            licence=None if r[4] is None else str(r[4]),
        )

    return PriorReleaseState(
        dates=prior_dates,
        tombstones=prior_tombstones,
        max_sequence=max_seq,
        feeds_history={k: frozenset(v) for k, v in feeds_hist.items()},
        texts=prior_texts,
        release_feeds=prior_release_feeds or None,
        all_feeds={k: frozenset(v) for k, v in all_feeds.items()},
    )


def insert_computed_rows(
    cur: psycopg.Cursor[Any],
    release_id: int,
    computed: ComputedReleaseRows,
) -> None:
    """Insert computed snapshot rows into all seven ``published.termine_*`` tables."""
    if computed.dates:
        cur.executemany(
            """
            INSERT INTO published.termine_date (
                release_id, ars, event_public_id, slot_key,
                original_starts_on, original_start_time, title, summary,
                starts_on, starts_at, ends_at, ends_on, series, status,
                place_name, place_address, place_village, place_outside,
                place_lat, place_lon, category, organiser, feeds,
                source_id, source_name, source_url, further_sources,
                change, corrected, read_by_model, licence,
                council_meeting_source, council_meeting_number, sequence,
                updated_at, text_updated_at, tags, regular
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            [
                (
                    release_id,
                    *row[:25],
                    Jsonb(row[25]),
                    Jsonb(row[26]) if row[26] is not None else None,
                    *row[27:],
                )
                for row in computed.dates
            ],
        )
    if computed.feeds:
        cur.executemany(
            """
            INSERT INTO published.termine_feed (
                release_id, ars, position, slug, title_de, title_en,
                description_de, description_en, feed_group, ics_url, rss_url, ahead
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [(release_id, *row) for row in computed.feeds],
        )
    if computed.sources:
        cur.executemany(
            """
            INSERT INTO published.termine_source (
                release_id, ars, source_id, name, homepage, kind, licence,
                terms_de, terms_en, last_good_reading, stale, ahead
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [(release_id, *row) for row in computed.sources],
        )
    if computed.redirects:
        cur.executemany(
            """
            INSERT INTO published.termine_redirect (
                release_id, ars, joined_public_id, shown_public_id, source_id
            ) VALUES (%s, %s, %s, %s, %s)
            """,
            [(release_id, *row) for row in computed.redirects],
        )
    if computed.tombstones:
        cur.executemany(
            """
            INSERT INTO published.termine_feed_tombstone (
                release_id, ars, feed_slug, event_public_id, slot_key,
                original_starts_on, original_start_time, starts_on, starts_at,
                ends_at, ends_on, series, title, shown_public_id,
                source_id, source_name, source_url, sequence, updated_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )
            """,
            [(release_id, *row) for row in computed.tombstones],
        )
    if computed.texts:
        cur.executemany(
            """
            INSERT INTO published.termine_text (
                release_id, ars, event_public_id, text,
                source_id, source_name, source_url, licence
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [(release_id, *row) for row in computed.texts],
        )
    if computed.tags:
        cur.executemany(
            """
            INSERT INTO published.termine_tag (
                release_id, ars, position, slug, name_de, name_en
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            [(release_id, *row) for row in computed.tags],
        )
