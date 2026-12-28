"""Add regular-event flag to published.termine_date.

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0042"
down_revision: str | Sequence[str] | None = "0041"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Run under malenter_owner so ownership and default privileges stay intact.
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.termine_date ADD COLUMN regular boolean",
    (
        "COMMENT ON COLUMN published.termine_date.regular IS "
        "'True when the shown event is regular (at least 8 active distinct days and a "
        "median gap of at most 8 days); false otherwise; null on releases created before "
        "this column existed.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.termine_date DROP COLUMN IF EXISTS regular",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add nullable regular boolean column to published.termine_date."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Remove regular column from published.termine_date."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
