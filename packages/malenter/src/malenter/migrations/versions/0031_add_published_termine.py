"""Add published.termine_* tables for calendar releases, frozen API and feeds.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0031"
down_revision: str | Sequence[str] | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_REGEX = "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Create tables under malenter_owner so they inherit published default privileges:
    # malenter_release SELECT/INSERT/UPDATE/DELETE, malenter_api SELECT, malenter_loader none.
    "SET LOCAL ROLE malenter_owner",
    # published.termine_date
    f"""
    CREATE TABLE published.termine_date (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        event_public_id text NOT NULL CONSTRAINT ck_pub_termine_date_event_uuid CHECK (
            event_public_id ~ '{_UUID_REGEX}'
        ),
        slot_key text NOT NULL CONSTRAINT ck_pub_termine_date_slot_key CHECK (
            length(btrim(slot_key)) > 0
        ),
        original_starts_on date NOT NULL,
        original_start_time text,
        title text NOT NULL,
        summary text,
        starts_on date NOT NULL,
        starts_at timestamptz,
        ends_at timestamptz,
        ends_on date,
        series boolean NOT NULL,
        status text NOT NULL CONSTRAINT ck_pub_termine_date_status CHECK (
            status IN ('confirmed', 'tentative', 'cancelled', 'withdrawn')
        ),
        place_name text,
        place_address text,
        place_village text,
        place_outside boolean,
        place_lat numeric(9,6),
        place_lon numeric(9,6),
        category text NOT NULL,
        organiser text,
        feeds text[] NOT NULL,
        source_id text NOT NULL,
        source_name text NOT NULL,
        source_url text NOT NULL,
        further_sources jsonb NOT NULL DEFAULT '[]'::jsonb,
        change jsonb,
        corrected text[] NOT NULL DEFAULT '{{}}',
        read_by_model boolean NOT NULL,
        licence text,
        council_meeting_source text,
        council_meeting_number text,
        sequence integer NOT NULL CONSTRAINT ck_pub_termine_date_sequence CHECK (
            sequence >= 0
        ),
        updated_at timestamptz NOT NULL,
        PRIMARY KEY (release_id, event_public_id, slot_key)
    )
    """,
    (
        "COMMENT ON TABLE published.termine_date IS "
        "'One published single date of a shown calendar event within the feed window "
        "(60 days back to 18 months ahead), written by release and read by the API "
        "and feed publisher without touching the internal termine schema.'"
    ),
    "COMMENT ON COLUMN published.termine_date.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.termine_date.ars IS 'The municipality''s 12-digit regional key.'",
    (
        "COMMENT ON COLUMN published.termine_date.event_public_id IS "
        "'Lasting UUID of the shown event (RFC 4122 lowercase hex).'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.slot_key IS "
        "'Stable slot identifier within the event (`YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SS`).'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.original_starts_on IS "
        "'Local date the source originally listed this occurrence under (part of its UID).'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.original_start_time IS "
        "'Local wall-clock time (`HH:MM:SS`) the source originally listed this occurrence under; null for date-only occurrences.'"
    ),
    "COMMENT ON COLUMN published.termine_date.title IS 'Event title shown to readers.'",
    (
        "COMMENT ON COLUMN published.termine_date.summary IS "
        "'Short editorial text of our own; never copied from the source.'"
    ),
    "COMMENT ON COLUMN published.termine_date.starts_on IS 'Local start day.'",
    (
        "COMMENT ON COLUMN published.termine_date.starts_at IS "
        "'Start instant; null for a date without a time.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.ends_at IS "
        "'End instant when known and not a source default; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.ends_on IS "
        "'Last local day, inclusive, for multi-day dates without times.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.series IS "
        "'True when the event has more than one occurrence.'"
    ),
    "COMMENT ON COLUMN published.termine_date.status IS 'Publication status of the occurrence.'",
    (
        "COMMENT ON COLUMN published.termine_date.place_name IS "
        "'Resolved declared place name, or printed venue text when not found; null when no place is given.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.place_address IS "
        "'Street and town of a declared place; null when unknown or not found.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.place_village IS "
        "'Village slug from core.area; null when unknown, outside, or not found.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.place_outside IS "
        "'True when a declared place lies outside the municipality; false for local/open/not_found places; null when place_name is null.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.place_lat IS "
        "'WGS84 latitude of a declared place; null when unknown or not found.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.place_lon IS "
        "'WGS84 longitude of a declared place; null when unknown or not found.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.category IS "
        "'Category slug from the instance''s categories.toml.'"
    ),
    "COMMENT ON COLUMN published.termine_date.organiser IS 'Public organiser name when known.'",
    (
        "COMMENT ON COLUMN published.termine_date.feeds IS "
        "'Slugs of the feeds this occurrence belongs to, in feeds.toml order.'"
    ),
    "COMMENT ON COLUMN published.termine_date.source_id IS 'Identifier of the leading released source.'",
    "COMMENT ON COLUMN published.termine_date.source_name IS 'Display name of the leading released source.'",
    (
        "COMMENT ON COLUMN published.termine_date.source_url IS "
        "'The source''s own page for this event, or its homepage.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.further_sources IS "
        "'JSON array of `{id, name, url}` objects for released sources joined into this event.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.change IS "
        "'JSON `{at, starts_on, starts_at, place}` for changes within 14 days; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.corrected IS "
        "'Field names corrected by a person against the leading source.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.read_by_model IS "
        "'True when a model read this event from a page or picture.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.licence IS "
        "'SPDX licence identifier carried by this row; null when covered by the dataset licence.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.council_meeting_source IS "
        "'Source identifier numbering a council meeting; null for non-council events.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.council_meeting_number IS "
        "'Council system meeting number within council_meeting_source; null for non-council events.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.sequence IS "
        "'Monotonic RFC 5545 SEQUENCE counter incremented on change, withdrawal, cancellation or revive.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.updated_at IS "
        "'Last reader-visible change timestamp (`LAST-MODIFIED` in feeds).'"
    ),
    # published.termine_feed
    """
    CREATE TABLE published.termine_feed (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        position integer NOT NULL CONSTRAINT ck_pub_termine_feed_position CHECK (
            position >= 0
        ),
        slug text NOT NULL CONSTRAINT ck_pub_termine_feed_slug CHECK (
            slug ~ '^[a-z0-9][a-z0-9-]*$'
        ),
        title_de text NOT NULL,
        title_en text NOT NULL,
        description_de text NOT NULL,
        description_en text NOT NULL,
        feed_group text NOT NULL CONSTRAINT ck_pub_termine_feed_group CHECK (
            feed_group IN ('all', 'topic', 'village')
        ),
        ics_url text NOT NULL,
        rss_url text NOT NULL,
        ahead integer NOT NULL CONSTRAINT ck_pub_termine_feed_ahead CHECK (
            ahead >= 0
        ),
        PRIMARY KEY (release_id, slug)
    )
    """,
    (
        "COMMENT ON TABLE published.termine_feed IS "
        "'Published calendar subscription feeds declared in the instance''s feeds.toml, "
        "with upcoming date counts computed strictly from released sources.'"
    ),
    "COMMENT ON COLUMN published.termine_feed.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.termine_feed.ars IS 'The municipality''s 12-digit regional key.'",
    "COMMENT ON COLUMN published.termine_feed.position IS 'Zero-based display order as declared in feeds.toml.'",
    "COMMENT ON COLUMN published.termine_feed.slug IS 'Stable lowercase feed slug used in `/abo/<slug>.ics` and `/abo/<slug>.xml`.'",
    "COMMENT ON COLUMN published.termine_feed.title_de IS 'German feed title.'",
    "COMMENT ON COLUMN published.termine_feed.title_en IS 'English feed title.'",
    "COMMENT ON COLUMN published.termine_feed.description_de IS 'German feed description.'",
    "COMMENT ON COLUMN published.termine_feed.description_en IS 'English feed description.'",
    "COMMENT ON COLUMN published.termine_feed.feed_group IS 'Display group of the feed on the subscribe page.'",
    "COMMENT ON COLUMN published.termine_feed.ics_url IS 'Full HTTPS URL of the feed''s iCalendar file.'",
    "COMMENT ON COLUMN published.termine_feed.rss_url IS 'Full HTTPS URL of the feed''s RSS 2.0 file.'",
    "COMMENT ON COLUMN published.termine_feed.ahead IS 'Number of upcoming published dates in this feed.'",
    # published.termine_source
    """
    CREATE TABLE published.termine_source (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        source_id text NOT NULL,
        name text NOT NULL,
        homepage text NOT NULL,
        kind text NOT NULL CONSTRAINT ck_pub_termine_source_kind CHECK (
            kind IN ('calendar', 'page', 'submission')
        ),
        licence text,
        terms_de text NOT NULL,
        terms_en text NOT NULL,
        last_good_reading timestamptz,
        stale boolean NOT NULL,
        ahead integer NOT NULL CONSTRAINT ck_pub_termine_source_ahead CHECK (
            ahead >= 0
        ),
        PRIMARY KEY (release_id, source_id)
    )
    """,
    (
        "COMMENT ON TABLE published.termine_source IS "
        "'Released calendar sources included in this release, with bilingual terms, "
        "last good reading timestamp, staleness flag and upcoming date count.'"
    ),
    "COMMENT ON COLUMN published.termine_source.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.termine_source.ars IS 'The municipality''s 12-digit regional key.'",
    "COMMENT ON COLUMN published.termine_source.source_id IS 'Stable calendar source identifier.'",
    "COMMENT ON COLUMN published.termine_source.name IS 'Display name of the source.'",
    "COMMENT ON COLUMN published.termine_source.homepage IS 'Public homepage URL of the source.'",
    "COMMENT ON COLUMN published.termine_source.kind IS 'How dates enter from this source.'",
    (
        "COMMENT ON COLUMN published.termine_source.licence IS "
        "'Source-level SPDX licence identifier, or null when unstated or per-item.'"
    ),
    "COMMENT ON COLUMN published.termine_source.terms_de IS 'German summary of the source''s terms and check date.'",
    "COMMENT ON COLUMN published.termine_source.terms_en IS 'English summary of the source''s terms and check date.'",
    (
        "COMMENT ON COLUMN published.termine_source.last_good_reading IS "
        "'Timestamp of the newest applied ok reading for this source; null if never read well.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_source.stale IS "
        "'True when the source has not been read well for more than 48 hours.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_source.ahead IS "
        "'Number of upcoming published dates from this source.'"
    ),
    # published.termine_redirect
    f"""
    CREATE TABLE published.termine_redirect (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        joined_public_id text NOT NULL CONSTRAINT ck_pub_termine_redirect_joined_uuid CHECK (
            joined_public_id ~ '{_UUID_REGEX}'
        ),
        shown_public_id text NOT NULL CONSTRAINT ck_pub_termine_redirect_shown_uuid CHECK (
            shown_public_id ~ '{_UUID_REGEX}'
        ),
        source_id text NOT NULL,
        CONSTRAINT ck_pub_termine_redirect_not_self CHECK (
            joined_public_id <> shown_public_id
        ),
        PRIMARY KEY (release_id, joined_public_id)
    )
    """,
    (
        "COMMENT ON TABLE published.termine_redirect IS "
        "'Redirect pairs from a joined event''s lasting public_id to the shown event''s "
        "public_id, keeping `/termin/<joined>.ics` and page redirects working while "
        "excluding unreleased sources.'"
    ),
    "COMMENT ON COLUMN published.termine_redirect.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.termine_redirect.ars IS 'The municipality''s 12-digit regional key.'",
    "COMMENT ON COLUMN published.termine_redirect.joined_public_id IS 'Lasting UUID of the joined event.'",
    "COMMENT ON COLUMN published.termine_redirect.shown_public_id IS 'Lasting UUID of the shown event that replaces it.'",
    "COMMENT ON COLUMN published.termine_redirect.source_id IS 'Released source identifier of the joined event.'",
    # published.termine_feed_tombstone
    f"""
    CREATE TABLE published.termine_feed_tombstone (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        feed_slug text NOT NULL,
        event_public_id text NOT NULL CONSTRAINT ck_pub_termine_tombstone_event_uuid CHECK (
            event_public_id ~ '{_UUID_REGEX}'
        ),
        slot_key text NOT NULL CONSTRAINT ck_pub_termine_tombstone_slot_key CHECK (
            length(btrim(slot_key)) > 0
        ),
        original_starts_on date NOT NULL,
        original_start_time text,
        starts_on date NOT NULL,
        starts_at timestamptz,
        ends_at timestamptz,
        ends_on date,
        series boolean NOT NULL,
        title text NOT NULL,
        shown_public_id text NOT NULL CONSTRAINT ck_pub_termine_tombstone_shown_uuid CHECK (
            shown_public_id ~ '{_UUID_REGEX}'
        ),
        source_id text NOT NULL,
        source_name text NOT NULL,
        source_url text NOT NULL,
        sequence integer NOT NULL CONSTRAINT ck_pub_termine_tombstone_sequence CHECK (
            sequence >= 0
        ),
        updated_at timestamptz NOT NULL,
        PRIMARY KEY (release_id, feed_slug, event_public_id, slot_key)
    )
    """,
    (
        "COMMENT ON TABLE published.termine_feed_tombstone IS "
        "'Cancelled feed entries emitted for previously published occurrences that "
        "disappeared from a feed because their event was joined into a leader not "
        "present in that feed at the same start, retained while inside the feed window.'"
    ),
    "COMMENT ON COLUMN published.termine_feed_tombstone.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.ars IS 'The municipality''s 12-digit regional key.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.feed_slug IS 'Slug of the feed where the cancellation is emitted.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.event_public_id IS 'Lasting UUID of the joined event whose entry disappeared from the feed.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.slot_key IS 'Stable slot identifier within the joined event.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.original_starts_on IS 'Local date the source originally listed this occurrence under (part of its UID).'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.original_start_time IS 'Original local wall-clock time (`HH:MM:SS`), part of its UID; null for date-only occurrences.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.starts_on IS 'Local start day of the cancelled occurrence.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.starts_at IS 'Start instant; null for a date without a time.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.ends_at IS 'End instant when known; null otherwise.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.ends_on IS 'Last local day, inclusive, for multi-day dates without times.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.series IS 'True when the joined event had more than one occurrence.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.title IS 'Event title carried on the cancelled VEVENT.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.shown_public_id IS 'Lasting UUID of the shown event the joined event was merged into.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.source_id IS 'Released source identifier of the joined event.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.source_name IS 'Display name of the joined event''s source.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.source_url IS 'Source URL of the joined event.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.sequence IS 'Monotonic RFC 5545 SEQUENCE counter higher than the prior active publication.'",
    "COMMENT ON COLUMN published.termine_feed_tombstone.updated_at IS 'Timestamp when the join cancellation took effect.'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.termine_feed_tombstone",
    "DROP TABLE IF EXISTS published.termine_redirect",
    "DROP TABLE IF EXISTS published.termine_source",
    "DROP TABLE IF EXISTS published.termine_feed",
    "DROP TABLE IF EXISTS published.termine_date",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create the published.termine_* tables under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the published.termine_* tables."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
