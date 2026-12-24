"""Add printed_unit_slug column to published.haushalt_correction for refiles.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0023"
down_revision: str | Sequence[str] | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    ALTER TABLE published.haushalt_correction
    ADD COLUMN printed_unit_slug text
    CONSTRAINT ck_published_haushalt_correction_printed_unit_slug CHECK (
        printed_unit_slug IS NULL OR kind = 'refile'
    )
    """,
    (
        "COMMENT ON COLUMN published.haushalt_correction.printed_unit_slug IS "
        "'For a refile, the slug of the unit in the same plan from which the "
        "table was moved (RefiledTable.from_unit_slug), even when that unit "
        "is not published; null for an amend or older releases.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS printed_unit_slug",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add published.haushalt_correction.printed_unit_slug under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_correction.printed_unit_slug."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
