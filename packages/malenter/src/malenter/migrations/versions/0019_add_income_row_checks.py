"""Add published.haushalt_income_check table for release-time income row-sum checks.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | Sequence[str] | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.haushalt_income_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        fiscal_year integer NOT NULL,
        view_basis text NOT NULL CONSTRAINT ck_pub_income_check_basis CHECK (
            view_basis IN ('default', 'planned', 'plan_actual', 'original_plan')
        ),
        section text NOT NULL CONSTRAINT ck_pub_income_check_section CHECK (
            section IN ('income_kind', 'transfers', 'interest')
        ),
        slug_en text NOT NULL CONSTRAINT ck_pub_income_check_slug CHECK (
            length(btrim(slug_en)) > 0
        ),
        status text NOT NULL CONSTRAINT ck_pub_income_check_status CHECK (
            status IN ('exact', 'rounding', 'mismatch', 'unverified')
        ),
        accounts_sum_eur bigint,
        printed_row_eur bigint,
        gap_eur bigint,
        unreported_count integer NOT NULL CONSTRAINT ck_pub_income_check_unreported CHECK (
            unreported_count >= 0
        ),
        PRIMARY KEY (release_id, ars, fiscal_year, view_basis, section, slug_en)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_income_check IS "
        "'Accounts-sum versus printed-row checks computed during a release for each "
        "fiscal year''s income kinds and district/state levy blocks (transfers and "
        "interest), so read-API income answers report the release''s check result "
        "directly without re-summing in the client.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.fiscal_year IS "
        "'The fiscal year the income check belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.view_basis IS "
        "'Which income view was checked: `default`, `planned`, `plan_actual`, or `original_plan`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.section IS "
        "'Which section of the income answer was checked: `income_kind`, `transfers`, or `interest`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.slug_en IS "
        "'Canonical English semantic slug of the checked kind or levy block "
        "(for example `taxes`, `transfers`, `grants-and-levies`, `interest-paid`).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.status IS "
        "'Comparison outcome: `exact` (zero gap), `rounding` (within rounding tolerance), "
        "`mismatch` (difference beyond rounding), or `unverified` (either sum missing).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.accounts_sum_eur IS "
        "'Sum of the reported account lines (or row-fallback entries) in whole euros; "
        "null when none are reported.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.printed_row_eur IS "
        "'Printed row total across the contributing units (or annual accounts row) in whole euros; "
        "null when absent.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.gap_eur IS "
        "'Signed difference `printed_row_eur - accounts_sum_eur` in whole euros; "
        "null when either sum is missing.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_income_check.unreported_count IS "
        "'Number of account lines in the contributing units whose cell is blank (null) in this column.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_income_check",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.haushalt_income_check under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_income_check."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
