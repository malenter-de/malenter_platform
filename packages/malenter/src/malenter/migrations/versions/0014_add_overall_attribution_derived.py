"""Allow overall_attribution in published.haushalt_amount.supplement_derived.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT ck_haushalt_amount_supplement_derived",
    """
    ALTER TABLE published.haushalt_amount
    ADD CONSTRAINT ck_haushalt_amount_supplement_derived CHECK (
        supplement_derived IS NULL
        OR supplement_derived IN ('partial_delta', 'upper_sum', 'overall_attribution')
    )
    """,
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT ck_haushalt_amount_page_present",
    """
    ALTER TABLE published.haushalt_amount
    ADD CONSTRAINT ck_haushalt_amount_page_present CHECK (
        page IS NOT NULL OR supplement_derived IN ('upper_sum', 'overall_attribution')
    )
    """,
    (
        "COMMENT ON COLUMN published.haushalt_amount.page IS "
        "'The page of the document the amount stands on; null for upper-unit sums computed "
        "from descendant leaves in force (supplement_derived = ''upper_sum'') or overall "
        "financing rows attributed to the unique financing leaf "
        "(supplement_derived = ''overall_attribution'').'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.supplement_derived IS "
        "'How a supplemented figure in force was derived when not printed verbatim on a "
        "supplement page: `partial_delta` when a reviewed partial supplement unit applied "
        "its change to a combined plan unit, `upper_sum` when an upper unit was summed from "
        "its leaves in force, `overall_attribution` when an overall financial-plan financing "
        "row was attributed to the sole financial leaf carrying financing activity; null for "
        "verbatim printed figures.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT ck_haushalt_amount_page_present",
    """
    ALTER TABLE published.haushalt_amount
    ADD CONSTRAINT ck_haushalt_amount_page_present CHECK (
        page IS NOT NULL OR supplement_derived = 'upper_sum'
    )
    """,
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT ck_haushalt_amount_supplement_derived",
    """
    ALTER TABLE published.haushalt_amount
    ADD CONSTRAINT ck_haushalt_amount_supplement_derived CHECK (
        supplement_derived IS NULL OR supplement_derived IN ('partial_delta', 'upper_sum')
    )
    """,
    (
        "COMMENT ON COLUMN published.haushalt_amount.page IS "
        "'The page of the document the amount stands on; null for upper-unit sums computed "
        "from descendant leaves in force (supplement_derived = ''upper_sum'').'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.supplement_derived IS "
        "'How a supplemented figure in force was derived when not printed verbatim on a "
        "supplement page: `partial_delta` when a reviewed partial supplement unit applied "
        "its change to a combined plan unit, `upper_sum` when an upper unit was summed from "
        "its leaves in force; null for verbatim printed figures.'"
    ),
    "RESET ROLE",
)


def upgrade() -> None:
    """Allow overall_attribution with null page on published.haushalt_amount."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Restore 0011 constraints on published.haushalt_amount."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
