"""Add published.source table carrying release source attribution.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Create table under malenter_owner so it is owned by it and inherits
    # its default privileges in published (malenter_release writes, malenter_api reads).
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.source (
        release_id integer NOT NULL REFERENCES core.release (id),
        source_id text NOT NULL,
        title text NOT NULL,
        publisher text NOT NULL,
        address text NOT NULL,
        licence text,
        PRIMARY KEY (release_id, source_id)
    )
    """,
    (
        "COMMENT ON TABLE published.source IS 'The sources a release drew from, copied from "
        "`core.source` when the release is written, so that an answer can name whom the figures "
        "are from without reading anything but `published`. One row per release and source.'"
    ),
    "COMMENT ON COLUMN published.source.release_id IS 'The release the row belongs to.'",
    ("COMMENT ON COLUMN published.source.source_id IS 'The source''s id, as in `core.source.id`.'"),
    "COMMENT ON COLUMN published.source.title IS 'What the source is.'",
    "COMMENT ON COLUMN published.source.publisher IS 'Who publishes it.'",
    "COMMENT ON COLUMN published.source.address IS 'Where it is read from.'",
    (
        "COMMENT ON COLUMN published.source.licence IS "
        "'The licence the publisher names; null when none is named.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = ("DROP TABLE IF EXISTS published.source",)


def upgrade() -> None:
    """Create published.source under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.source."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
