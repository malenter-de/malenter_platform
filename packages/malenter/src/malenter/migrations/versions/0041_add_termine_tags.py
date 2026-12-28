"""Add topic tags to termine.event, published.termine_date and published.termine_tag.

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0041"
down_revision: str | Sequence[str] | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SLUG_REGEX = "^[a-z0-9][a-z0-9-]*$"

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Run under malenter_owner so published.termine_tag is owned by malenter_owner
    # and inherits published default privileges (malenter_release RW, malenter_api SELECT).
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE termine.event ADD COLUMN tags text[] NOT NULL DEFAULT '{}'",
    (
        "COMMENT ON COLUMN termine.event.tags IS "
        "'Tag slugs assigned from tags.toml rules or editorial correction, "
        "in tags.toml order; empty when none.'"
    ),
    "ALTER TABLE published.termine_date ADD COLUMN tags text[] NOT NULL DEFAULT '{}'",
    (
        "COMMENT ON COLUMN published.termine_date.tags IS "
        "'Declared tag slugs from tags.toml assigned to this event, in tags.toml order; "
        "empty when none. Undeclared editorial slugs are omitted from published rows.'"
    ),
    f"""
    CREATE TABLE published.termine_tag (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        position integer NOT NULL CONSTRAINT ck_pub_termine_tag_position CHECK (
            position >= 0
        ),
        slug text NOT NULL CONSTRAINT ck_pub_termine_tag_slug CHECK (
            slug ~ '{_SLUG_REGEX}'
        ),
        name_de text NOT NULL CONSTRAINT ck_pub_termine_tag_name_de CHECK (
            length(btrim(name_de)) > 0
        ),
        name_en text NOT NULL CONSTRAINT ck_pub_termine_tag_name_en CHECK (
            length(btrim(name_en)) > 0
        ),
        PRIMARY KEY (release_id, slug),
        UNIQUE (release_id, position)
    )
    """,
    (
        "COMMENT ON TABLE published.termine_tag IS "
        "'One declared topic tag from tags.toml with its bilingual name and file order "
        "for a calendar release, written by release and read by the API and feed "
        "publisher without touching the internal termine schema.'"
    ),
    "COMMENT ON COLUMN published.termine_tag.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.termine_tag.ars IS 'The municipality''s 12-digit regional key.'",
    (
        "COMMENT ON COLUMN published.termine_tag.position IS "
        "'Zero-based declaration order from tags.toml.'"
    ),
    ("COMMENT ON COLUMN published.termine_tag.slug IS 'Stable tag slug (`^[a-z0-9][a-z0-9-]*$`).'"),
    "COMMENT ON COLUMN published.termine_tag.name_de IS 'German display name of the tag.'",
    "COMMENT ON COLUMN published.termine_tag.name_en IS 'English display name of the tag.'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.termine_tag",
    "ALTER TABLE published.termine_date DROP COLUMN IF EXISTS tags",
    "ALTER TABLE termine.event DROP COLUMN IF EXISTS tags",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add tags columns to termine/published tables and create published.termine_tag."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.termine_tag and remove tags columns."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
