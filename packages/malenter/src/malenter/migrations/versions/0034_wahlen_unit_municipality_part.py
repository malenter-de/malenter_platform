"""Let wahlen.unit hold the parts of a municipality that a source counts together.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0034"
down_revision: str | Sequence[str] | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE wahlen.unit DROP CONSTRAINT ck_wahlen_unit_kind",
    """
    ALTER TABLE wahlen.unit ADD CONSTRAINT ck_wahlen_unit_kind CHECK (
        kind IN ('ballot_box', 'postal', 'municipality_part', 'total')
    )
    """,
    "ALTER TABLE wahlen.unit DROP CONSTRAINT ck_wahlen_unit_kind_postal_mode",
    """
    ALTER TABLE wahlen.unit ADD CONSTRAINT ck_wahlen_unit_kind_postal_mode CHECK (
        (kind = 'ballot_box' AND (postal_mode IS NULL OR postal_mode IN ('included', 'separate')))
        OR (kind = 'postal' AND postal_mode IS NULL)
        OR kind = 'municipality_part'
        OR (kind = 'total' AND (postal_mode IS NULL OR postal_mode IN ('included', 'excluded')))
    )
    """,
    """
    COMMENT ON COLUMN wahlen.unit.area_id IS
    'The area counted: the district as it was in this election, or the municipality for a total and for a part of it that only the source''s own name describes.'
    """,
    """
    COMMENT ON COLUMN wahlen.unit.number IS
    'The number as printed; empty for a total and for a part of the municipality.'
    """,
    "RESET ROLE",
)

# Fails loudly while a part of a municipality is stored: no older kind says the same.
DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE wahlen.unit DROP CONSTRAINT ck_wahlen_unit_kind_postal_mode",
    """
    ALTER TABLE wahlen.unit ADD CONSTRAINT ck_wahlen_unit_kind_postal_mode CHECK (
        (kind = 'ballot_box' AND (postal_mode IS NULL OR postal_mode IN ('included', 'separate')))
        OR (kind = 'postal' AND postal_mode IS NULL)
        OR (kind = 'total' AND (postal_mode IS NULL OR postal_mode IN ('included', 'excluded')))
    )
    """,
    "ALTER TABLE wahlen.unit DROP CONSTRAINT ck_wahlen_unit_kind",
    """
    ALTER TABLE wahlen.unit ADD CONSTRAINT ck_wahlen_unit_kind CHECK (
        kind IN ('ballot_box', 'postal', 'total')
    )
    """,
    """
    COMMENT ON COLUMN wahlen.unit.area_id IS
    'The area counted: the district as it was in this election, or the municipality for a total.'
    """,
    "COMMENT ON COLUMN wahlen.unit.number IS 'The number as printed; empty for a total.'",
    "RESET ROLE",
)


def upgrade() -> None:
    """Allow the unit kind ``municipality_part`` with any postal mode."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Restore the three unit kinds of revision 0033."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
