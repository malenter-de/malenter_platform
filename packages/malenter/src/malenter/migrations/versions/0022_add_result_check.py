"""Add published.haushalt_result_check table for whole-budget result diffs.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0022"
down_revision: str | Sequence[str] | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.haushalt_result_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        fiscal_year integer NOT NULL,
        view_basis text NOT NULL CONSTRAINT ck_pub_result_check_basis CHECK (
            view_basis IN ('default', 'planned')
        ),
        source_plan_year integer NOT NULL,
        column_role text NOT NULL CONSTRAINT ck_pub_result_check_role CHECK (
            column_role IN ('actual', 'previous_plan', 'plan', 'planning')
        ),
        whole_budget_diffs jsonb NOT NULL DEFAULT '[]'::jsonb,
        PRIMARY KEY (release_id, ars, fiscal_year, view_basis)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_result_check IS "
        "'Whole-budget printed-overall vs unit-sum result plan checks computed "
        "during a release for each navigable fiscal year''s default and planned "
        "views, so read-API comparisons answers report the release''s stored "
        "result directly without recomputing at freeze time.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_result_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_result_check.ars IS 'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_result_check.fiscal_year IS "
        "'The fiscal year the result-plan check belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_result_check.view_basis IS "
        "'Which view was checked: `default` or `planned`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_result_check.source_plan_year IS "
        "'Plan year of the source budget plan whose overall result plan was compared against its units.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_result_check.column_role IS "
        "'Column role checked in the source plan: `actual`, `previous_plan`, `plan`, or `planning`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_result_check.whole_budget_diffs IS "
        "'JSON array of printed-overall vs unit-sum result figure differences (income, expenses, result) exceeding rounding tolerance.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_result_check",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.haushalt_result_check under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_result_check."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
