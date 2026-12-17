"""Add published.haushalt_held_back: the tables a release did not release, and why.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Create table under malenter_owner so it is owned by it and inherits
    # its default privileges in published (malenter_release writes, malenter_api reads).
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.haushalt_held_back (
        release_id integer NOT NULL REFERENCES core.release (id),
        sha256 char(64) NOT NULL,
        unit_slug text NOT NULL,
        level text NOT NULL,
        key text,
        unit_name text NOT NULL,
        statement text NOT NULL,
        part integer NOT NULL,
        reason text NOT NULL,
        PRIMARY KEY (release_id, sha256, unit_slug, statement, part)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_held_back IS 'The tables read from a document but "
        "not released, one row each, with the unit they belong to and the reason, copied when the "
        "release is written, so that an answer can name them without reading anything but "
        "`published`.'"
    ),
    "COMMENT ON COLUMN published.haushalt_held_back.release_id IS 'The release the row belongs to.'",
    (
        "COMMENT ON COLUMN published.haushalt_held_back.sha256 IS "
        "'SHA-256 of the document the table was read from.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_held_back.unit_slug IS "
        "'The unit''s slug in the release, `budgetgruppe-3103`.'"
    ),
    "COMMENT ON COLUMN published.haushalt_held_back.level IS 'The unit''s level word as printed.'",
    (
        "COMMENT ON COLUMN published.haushalt_held_back.key IS "
        "'The unit''s own key as printed; null where it prints none.'"
    ),
    "COMMENT ON COLUMN published.haushalt_held_back.unit_name IS 'The unit''s name as printed.'",
    (
        "COMMENT ON COLUMN published.haushalt_held_back.statement IS "
        "'Which statement the table is: `result` or `financial`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_held_back.part IS "
        "'The table''s part, 1 unless the unit prints its statement in parts.'"
    ),
    "COMMENT ON COLUMN published.haushalt_held_back.reason IS 'Why the table was not released.'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = ("DROP TABLE IF EXISTS published.haushalt_held_back",)


def upgrade() -> None:
    """Create published.haushalt_held_back under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_held_back."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
