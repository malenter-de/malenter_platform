"""Store reference-area reader error directly on wahlen.load.

Upgrade note: existing rows receive ``reference_error = NULL``. Any election
loaded before migration 0043 whose reference archive failed to read must be
loaded again so ``wahlen.load.reference_error`` is populated and database
freezes emit the ``reference_official_total`` failure without slicing check
notes.

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0043"
down_revision: str | Sequence[str] | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE wahlen.load ADD COLUMN reference_error text",
    (
        "COMMENT ON COLUMN wahlen.load.reference_error IS "
        "'Verbatim reader error message when summing the reference area of this file "
        "failed; null when no reference reader error occurred. Rows loaded before "
        "migration 0043 carry null until the election file is loaded again.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE wahlen.load DROP COLUMN IF EXISTS reference_error",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add nullable reference_error column to wahlen.load."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop reference_error column from wahlen.load."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
