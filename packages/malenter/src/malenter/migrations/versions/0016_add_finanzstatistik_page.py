"""Add nullable page column to finanzstatistik.indicator and published.finanzstatistik_indicator.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | Sequence[str] | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    ALTER TABLE finanzstatistik.indicator
    ADD COLUMN page integer
    CONSTRAINT ck_finanzstatistik_indicator_page_positive CHECK (page IS NULL OR page >= 1)
    """,
    (
        "COMMENT ON COLUMN finanzstatistik.indicator.page IS "
        "'1-based PDF page the figure was read from; null for spreadsheets, CSV exports or "
        "multi-page tables without a single page.'"
    ),
    """
    ALTER TABLE published.finanzstatistik_indicator
    ADD COLUMN page integer
    CONSTRAINT ck_published_finanzstatistik_indicator_page_positive CHECK (
        page IS NULL OR page >= 1
    )
    """,
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.page IS "
        "'1-based PDF page the figure was read from; null for spreadsheets, CSV exports or "
        "multi-page tables without a single page.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.finanzstatistik_indicator DROP COLUMN IF EXISTS page",
    "ALTER TABLE finanzstatistik.indicator DROP COLUMN IF EXISTS page",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add nullable positive page column to finance-statistics indicator tables."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop page column from finance-statistics indicator tables."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
