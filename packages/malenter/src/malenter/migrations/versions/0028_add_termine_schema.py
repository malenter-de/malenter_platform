"""Add termine schema, calendar tables and narrow role privileges.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0028"
down_revision: str | Sequence[str] | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Create the domain schema, lock out PUBLIC, assign ownership to malenter_owner,
    # grant schema USAGE and bind default privileges to malenter_owner before creating
    # tables so both current and future tables inherit the exact narrow role grants.
    "CREATE SCHEMA termine",
    "REVOKE ALL ON SCHEMA termine FROM PUBLIC",
    "ALTER SCHEMA termine OWNER TO malenter_owner",
    "GRANT USAGE ON SCHEMA termine TO malenter_loader",
    "GRANT USAGE ON SCHEMA termine TO malenter_release",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA termine "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA termine "
        "GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA termine "
        "GRANT SELECT ON TABLES TO malenter_release"
    ),
    # Create tables under malenter_owner so they are owned by it and inherit
    # its default privileges in termine.
    "SET LOCAL ROLE malenter_owner",
    # termine.run
    """
    CREATE TABLE termine.run (
        id serial NOT NULL,
        source_id text NOT NULL REFERENCES core.source (id),
        fetched_at timestamptz NOT NULL,
        state text NOT NULL CONSTRAINT ck_termine_run_state CHECK (
            state IN ('ok', 'empty', 'unreadable', 'not_a_calendar', 'refused', 'unreachable')
        ),
        http_status smallint,
        records integer NOT NULL,
        ahead integer NOT NULL,
        held boolean NOT NULL,
        held_reason text,
        raw_sha256 char(64),
        PRIMARY KEY (id)
    )
    """,
    "COMMENT ON TABLE termine.run IS 'One reading of one source, good or not.'",
    "COMMENT ON COLUMN termine.run.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN termine.run.source_id IS 'The source that was read.'",
    "COMMENT ON COLUMN termine.run.fetched_at IS 'When the answer came.'",
    "COMMENT ON COLUMN termine.run.state IS 'What the answer was.'",
    (
        "COMMENT ON COLUMN termine.run.http_status IS "
        "'The status of the answer; null when there was none.'"
    ),
    "COMMENT ON COLUMN termine.run.records IS 'Events in the answer.'",
    "COMMENT ON COLUMN termine.run.ahead IS 'Single dates in it that lie ahead.'",
    (
        "COMMENT ON COLUMN termine.run.held IS "
        "'True when the reading was not applied because it failed a check.'"
    ),
    ("COMMENT ON COLUMN termine.run.held_reason IS 'The check that held it; null unless `held`.'"),
    "COMMENT ON COLUMN termine.run.raw_sha256 IS 'Hash of the answer as it came.'",
    # termine.place
    """
    CREATE TABLE termine.place (
        id serial NOT NULL,
        slug text NOT NULL,
        name text NOT NULL,
        aliases text[] NOT NULL,
        address text,
        area_id integer REFERENCES core.area (id),
        outside boolean NOT NULL,
        geom geometry(Point, 4326),
        PRIMARY KEY (id),
        UNIQUE (slug)
    )
    """,
    (
        "COMMENT ON TABLE termine.place IS "
        "'A place where events are held, loaded from the instance''s `places.toml`.'"
    ),
    "COMMENT ON COLUMN termine.place.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN termine.place.slug IS 'Stable key in the instance''s file.'",
    "COMMENT ON COLUMN termine.place.name IS 'The name shown.'",
    (
        "COMMENT ON COLUMN termine.place.aliases IS "
        "'Other ways the sources write it, compared after normalising.'"
    ),
    "COMMENT ON COLUMN termine.place.address IS 'Street and town.'",
    (
        "COMMENT ON COLUMN termine.place.area_id IS "
        "'The village or part of town; null for a place outside the municipality.'"
    ),
    (
        "COMMENT ON COLUMN termine.place.outside IS "
        "'True when it lies outside the municipality, which is then said.'"
    ),
    "COMMENT ON COLUMN termine.place.geom IS 'Its position, where known.'",
    # termine.organiser
    """
    CREATE TABLE termine.organiser (
        id serial NOT NULL,
        slug text NOT NULL,
        name text NOT NULL,
        kind text NOT NULL CONSTRAINT ck_termine_organiser_kind CHECK (
            kind IN ('public_body', 'club', 'church', 'party', 'business', 'other')
        ),
        website text,
        organisation_id integer,
        PRIMARY KEY (id),
        UNIQUE (slug)
    )
    """,
    (
        "COMMENT ON TABLE termine.organiser IS "
        "'Who holds events: a body, a club, a parish, a business. Never a private "
        "person, and no contact details but the public website.'"
    ),
    "COMMENT ON COLUMN termine.organiser.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN termine.organiser.slug IS 'Stable key.'",
    "COMMENT ON COLUMN termine.organiser.name IS 'The name shown.'",
    (
        "COMMENT ON COLUMN termine.organiser.kind IS "
        "'What it is; `party` covers voter groups as well.'"
    ),
    "COMMENT ON COLUMN termine.organiser.website IS 'Its public website.'",
    (
        "COMMENT ON COLUMN termine.organiser.organisation_id IS "
        "'Its row in the core''s organisations, once they exist and where it has one.'"
    ),
    # termine.source_record
    """
    CREATE TABLE termine.source_record (
        id serial NOT NULL,
        source_id text NOT NULL REFERENCES core.source (id),
        key text NOT NULL,
        title text NOT NULL,
        location_text text,
        url text,
        starts jsonb NOT NULL,
        categories_text text[],
        status text NOT NULL CONSTRAINT ck_termine_source_record_status CHECK (
            status IN ('confirmed', 'cancelled', 'tentative', 'unstated')
        ),
        licence text,
        content_sha256 char(64) NOT NULL,
        first_seen_run_id integer NOT NULL REFERENCES termine.run (id),
        last_seen_run_id integer NOT NULL REFERENCES termine.run (id),
        missing_since timestamptz,
        PRIMARY KEY (id),
        UNIQUE (source_id, key)
    )
    """,
    (
        "COMMENT ON TABLE termine.source_record IS "
        "'One event as one source describes it, in the state of the last good "
        "reading. Never edited by hand: corrections belong to `termine.event`.'"
    ),
    "COMMENT ON COLUMN termine.source_record.id IS 'Key of the row, written by the database.'",
    (
        "COMMENT ON COLUMN termine.source_record.source_id IS "
        "'The source, by its row in `core.source`.'"
    ),
    (
        "COMMENT ON COLUMN termine.source_record.key IS "
        "'The source''s own key of the event, or the one built from title and start.'"
    ),
    "COMMENT ON COLUMN termine.source_record.title IS 'The title as the source prints it.'",
    (
        "COMMENT ON COLUMN termine.source_record.location_text IS "
        "'The place as the source prints it.'"
    ),
    "COMMENT ON COLUMN termine.source_record.url IS 'The source''s own page of this event.'",
    (
        "COMMENT ON COLUMN termine.source_record.starts IS "
        "'Start, end, zone, rule and listed dates as read; unfolded into `termine.occurrence`.'"
    ),
    "COMMENT ON COLUMN termine.source_record.categories_text IS 'The source''s own categories.'",
    "COMMENT ON COLUMN termine.source_record.status IS 'What the source says about the event.'",
    (
        "COMMENT ON COLUMN termine.source_record.licence IS "
        "'The licence the source gives this event; null where it gives none.'"
    ),
    (
        "COMMENT ON COLUMN termine.source_record.content_sha256 IS "
        "'Hash over the compared fields, without what differs on every fetch.'"
    ),
    (
        "COMMENT ON COLUMN termine.source_record.first_seen_run_id IS "
        "'The reading in which the event first appeared.'"
    ),
    (
        "COMMENT ON COLUMN termine.source_record.last_seen_run_id IS "
        "'The last good reading that held it.'"
    ),
    (
        "COMMENT ON COLUMN termine.source_record.missing_since IS "
        "'First good reading without it; null while the source lists it.'"
    ),
    # termine.event
    """
    CREATE TABLE termine.event (
        id serial NOT NULL,
        public_id uuid NOT NULL,
        title text NOT NULL,
        summary text,
        category text NOT NULL,
        organiser_id integer REFERENCES termine.organiser (id),
        place_id integer REFERENCES termine.place (id),
        origin text NOT NULL CONSTRAINT ck_termine_event_origin CHECK (
            origin IN ('feed', 'page', 'submission', 'manual')
        ),
        read_by_model boolean NOT NULL,
        released_by text NOT NULL CONSTRAINT ck_termine_event_released_by CHECK (
            released_by IN ('source', 'person', 'agent')
        ),
        council_meeting text,
        corrected text[] NOT NULL,
        licence text,
        updated_at timestamptz NOT NULL,
        PRIMARY KEY (id),
        UNIQUE (public_id)
    )
    """,
    (
        "COMMENT ON TABLE termine.event IS "
        "'One event as the calendar shows it: made from one or more records of "
        "sources, or from an accepted proposal.'"
    ),
    "COMMENT ON COLUMN termine.event.id IS 'Key of the row, written by the database.'",
    (
        "COMMENT ON COLUMN termine.event.public_id IS "
        "'The lasting identifier in feeds and addresses, computed from source and key.'"
    ),
    "COMMENT ON COLUMN termine.event.title IS 'The title shown.'",
    "COMMENT ON COLUMN termine.event.summary IS 'A short text of our own; never the source''s.'",
    (
        "COMMENT ON COLUMN termine.event.category IS "
        "'The one category that decides its feeds, from the instance''s list.'"
    ),
    (
        "COMMENT ON COLUMN termine.event.organiser_id IS "
        "'Who holds it; null when no source says so.'"
    ),
    (
        "COMMENT ON COLUMN termine.event.place_id IS "
        "'Where it usually takes place; a single date may differ.'"
    ),
    "COMMENT ON COLUMN termine.event.origin IS 'How it came in.'",
    (
        "COMMENT ON COLUMN termine.event.read_by_model IS "
        "'True when a model read it; shown on the page.'"
    ),
    (
        "COMMENT ON COLUMN termine.event.released_by IS "
        "'`source`: a calendar kept by its organiser, which needs no release. "
        "`person`, `agent`: who released the proposal it came from.'"
    ),
    (
        "COMMENT ON COLUMN termine.event.council_meeting IS "
        "'The number the council system gives the meeting, unique within the "
        "source that leads the event; null for any other event.'"
    ),
    (
        "COMMENT ON COLUMN termine.event.corrected IS "
        "'Fields a person set against the leading source; empty for none.'"
    ),
    (
        "COMMENT ON COLUMN termine.event.licence IS "
        "'Licence that has to be passed on with it; null for the platform''s own.'"
    ),
    (
        "COMMENT ON COLUMN termine.event.updated_at IS "
        "'Last change a reader can see; `LAST-MODIFIED` in the feed.'"
    ),
    # termine.occurrence
    """
    CREATE TABLE termine.occurrence (
        id serial NOT NULL,
        event_id integer NOT NULL REFERENCES termine.event (id),
        original_starts_on date NOT NULL,
        original_start_time time,
        starts_on date NOT NULL,
        starts_at timestamptz,
        ends_at timestamptz,
        ends_on date,
        place_id integer REFERENCES termine.place (id),
        status text NOT NULL CONSTRAINT ck_termine_occurrence_status CHECK (
            status IN ('confirmed', 'tentative', 'cancelled', 'withdrawn')
        ),
        changed_at timestamptz,
        changed_from jsonb,
        missing_since timestamptz,
        PRIMARY KEY (id),
        CONSTRAINT uq_termine_occurrence_event_original
            UNIQUE NULLS NOT DISTINCT (event_id, original_starts_on, original_start_time)
    )
    """,
    (
        "COMMENT ON TABLE termine.occurrence IS "
        "'One single date of an event. Two dates without a time on one day are the "
        "same date: the unique key treats nulls as equal (`NULLS NOT DISTINCT`).'"
    ),
    "COMMENT ON COLUMN termine.occurrence.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN termine.occurrence.event_id IS 'The event.'",
    (
        "COMMENT ON COLUMN termine.occurrence.original_starts_on IS "
        "'The day the source lists it under; stays when this date alone is moved, "
        "follows when the whole series shifts.'"
    ),
    (
        "COMMENT ON COLUMN termine.occurrence.original_start_time IS "
        "'The time the source lists it under, by the same rule; null for a date "
        "without a time.'"
    ),
    "COMMENT ON COLUMN termine.occurrence.starts_on IS 'The day, local.'",
    (
        "COMMENT ON COLUMN termine.occurrence.starts_at IS "
        "'The moment it begins; null for a date without a time.'"
    ),
    (
        "COMMENT ON COLUMN termine.occurrence.ends_at IS "
        "'The moment it ends; null when unknown or only a default of the source.'"
    ),
    (
        "COMMENT ON COLUMN termine.occurrence.ends_on IS "
        "'Last day, included, of a date without times that takes several days.'"
    ),
    (
        "COMMENT ON COLUMN termine.occurrence.place_id IS "
        "'The place of this date where it differs from the event''s.'"
    ),
    (
        "COMMENT ON COLUMN termine.occurrence.status IS "
        "'`withdrawn`: the source no longer lists it and does not say why.'"
    ),
    (
        "COMMENT ON COLUMN termine.occurrence.changed_at IS "
        "'Last change of time or place; null when it never changed.'"
    ),
    "COMMENT ON COLUMN termine.occurrence.changed_from IS 'The values before that change.'",
    (
        "COMMENT ON COLUMN termine.occurrence.missing_since IS "
        "'First good reading without this date; null while the source lists it.'"
    ),
    # termine.event_record
    """
    CREATE TABLE termine.event_record (
        event_id integer NOT NULL REFERENCES termine.event (id),
        record_id integer NOT NULL REFERENCES termine.source_record (id),
        leads boolean NOT NULL,
        matched_by text NOT NULL CONSTRAINT ck_termine_event_record_matched_by CHECK (
            matched_by IN ('founder', 'rule', 'person')
        ),
        PRIMARY KEY (event_id, record_id),
        UNIQUE (record_id)
    )
    """,
    (
        "COMMENT ON TABLE termine.event_record IS "
        "'Which records of which sources stand behind an event.'"
    ),
    "COMMENT ON COLUMN termine.event_record.event_id IS 'The event.'",
    "COMMENT ON COLUMN termine.event_record.record_id IS 'The record.'",
    (
        "COMMENT ON COLUMN termine.event_record.leads IS "
        "'True for the one record whose values are shown.'"
    ),
    (
        "COMMENT ON COLUMN termine.event_record.matched_by IS "
        "'`founder`: the event was made from it. `rule`: same start, same place, "
        "same normalised title. `person`: joined in the console.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP TABLE IF EXISTS termine.event_record",
    "DROP TABLE IF EXISTS termine.occurrence",
    "DROP TABLE IF EXISTS termine.event",
    "DROP TABLE IF EXISTS termine.source_record",
    "DROP TABLE IF EXISTS termine.organiser",
    "DROP TABLE IF EXISTS termine.place",
    "DROP TABLE IF EXISTS termine.run",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA termine "
        "REVOKE SELECT ON TABLES FROM malenter_release"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA termine "
        "REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA termine "
        "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader"
    ),
    "DROP SCHEMA IF EXISTS termine",
)


def upgrade() -> None:
    """Create the termine schema, calendar tables and narrow role grants."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the termine tables, revoke default privileges and drop schema termine."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
