"""Add nullable note_en columns to published.haushalt_correction and published.haushalt_held_back.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_correction ADD COLUMN note_en text",
    (
        "COMMENT ON COLUMN published.haushalt_correction.note_en IS "
        "'Plain-language English explanation for readers saying why the correction was made; "
        "null when none was provided.'"
    ),
    "ALTER TABLE published.haushalt_held_back ADD COLUMN note_en text",
    (
        "COMMENT ON COLUMN published.haushalt_held_back.note_en IS "
        "'Plain-language English explanation for readers saying why the table was not released; "
        "null when none was provided.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_held_back DROP COLUMN IF EXISTS note_en",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS note_en",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add nullable note_en columns under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop note_en columns from published.haushalt_correction and published.haushalt_held_back."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
