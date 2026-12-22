"""Add nullable source_id column to published.bevoelkerung_population.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.bevoelkerung_population ADD COLUMN source_id text",
    (
        "COMMENT ON COLUMN published.bevoelkerung_population.source_id IS "
        "'Identifier of the source the row was read from, matching "
        "`published.source.source_id`; null on releases cut before migration 0013.'"
    ),
    (
        "COMMENT ON COLUMN bevoelkerung.population.basis IS "
        "'The census the figure is continued from, as the source states it "
        "(`Volkszählung 1987`, `Zensus 2011`, `Zensus 2022`); figures on different "
        "censuses are not one series.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    (
        "COMMENT ON COLUMN bevoelkerung.population.basis IS "
        "'The census the figure is continued from, as the source states it "
        "(`Zensus 2011`, `Zensus 2022`); figures on different censuses are not one series.'"
    ),
    "ALTER TABLE published.bevoelkerung_population DROP COLUMN IF EXISTS source_id",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add nullable source_id column to published.bevoelkerung_population under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop source_id column from published.bevoelkerung_population."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
