"""Add plain event description texts to termine and published.termine_text.

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0040"
down_revision: str | Sequence[str] | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_REGEX = "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Run under malenter_owner so published.termine_text is owned by malenter_owner
    # and inherits published default privileges (malenter_release RW, malenter_api SELECT).
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE termine.source_record ADD COLUMN text text",
    (
        "COMMENT ON COLUMN termine.source_record.text IS "
        "'Plain description text from the source when `texts = true` and permitted "
        "by licence; null otherwise.'"
    ),
    "ALTER TABLE termine.event ADD COLUMN text text",
    (
        "COMMENT ON COLUMN termine.event.text IS "
        "'Plain description text from the leading source when `texts = true` and "
        "permitted by licence; null otherwise.'"
    ),
    "ALTER TABLE termine.event ADD COLUMN text_updated_at timestamptz",
    (
        "COMMENT ON COLUMN termine.event.text_updated_at IS "
        "'Last change of the description text alone; moves `LAST-MODIFIED` in `.ics` "
        "without affecting RSS `pubDate`.'"
    ),
    "ALTER TABLE published.termine_date ADD COLUMN text_updated_at timestamptz",
    (
        "COMMENT ON COLUMN published.termine_date.updated_at IS "
        "'Last reader-visible non-text change timestamp (drives RSS 30-day window and `pubDate`).'"
    ),
    (
        "COMMENT ON COLUMN published.termine_date.text_updated_at IS "
        "'Last change of the event''s description text alone; raises `.ics` `LAST-MODIFIED` "
        "without affecting RSS `pubDate` or `SEQUENCE`.'"
    ),
    f"""
    CREATE TABLE published.termine_text (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        event_public_id text NOT NULL CONSTRAINT ck_pub_termine_text_event_uuid CHECK (
            event_public_id ~ '{_UUID_REGEX}'
        ),
        text text NOT NULL CONSTRAINT ck_pub_termine_text_non_empty CHECK (
            length(btrim(text)) > 0
        ),
        source_id text NOT NULL,
        source_name text NOT NULL,
        source_url text NOT NULL,
        licence text,
        PRIMARY KEY (release_id, event_public_id)
    )
    """,
    (
        "COMMENT ON TABLE published.termine_text IS "
        "'Plain description text of a shown calendar event within the feed window, "
        "stored once per event (not per occurrence) with its attributing source and "
        "record licence, written by release and read by the API and feed publisher "
        "without touching the internal termine schema.'"
    ),
    "COMMENT ON COLUMN published.termine_text.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.termine_text.ars IS 'The municipality''s 12-digit regional key.'",
    (
        "COMMENT ON COLUMN published.termine_text.event_public_id IS "
        "'Lasting UUID of the shown event (RFC 4122 lowercase hex).'"
    ),
    (
        "COMMENT ON COLUMN published.termine_text.text IS "
        "'Plain description text without markup or contacts; paragraphs separated by blank lines.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_text.source_id IS "
        "'Identifier of the released source the text came from (leading or first further source).'"
    ),
    (
        "COMMENT ON COLUMN published.termine_text.source_name IS "
        "'Display name of the source the text came from.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_text.source_url IS "
        "'The source''s own page for this event, or its homepage.'"
    ),
    (
        "COMMENT ON COLUMN published.termine_text.licence IS "
        "'SPDX licence identifier of the record the text came from; null when none is stated.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.termine_text",
    (
        "COMMENT ON COLUMN published.termine_date.updated_at IS "
        "'Last reader-visible change timestamp (`LAST-MODIFIED` in feeds).'"
    ),
    "ALTER TABLE published.termine_date DROP COLUMN IF EXISTS text_updated_at",
    "ALTER TABLE termine.event DROP COLUMN IF EXISTS text_updated_at",
    "ALTER TABLE termine.event DROP COLUMN IF EXISTS text",
    "ALTER TABLE termine.source_record DROP COLUMN IF EXISTS text",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add text columns to termine tables and create published.termine_text."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.termine_text and remove text columns from termine tables."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
