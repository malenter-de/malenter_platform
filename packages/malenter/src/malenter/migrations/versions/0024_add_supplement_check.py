"""Add published.haushalt_supplement_check table for release-time supplement checks.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0024"
down_revision: str | Sequence[str] | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.haushalt_supplement_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        plan_year integer NOT NULL,
        supplement_count integer NOT NULL CONSTRAINT ck_pub_supp_check_count CHECK (
            supplement_count >= 0
        ),
        status text NOT NULL CONSTRAINT ck_pub_supp_check_status CHECK (
            status IN ('none', 'verified', 'derived')
        ),
        result_overall_status text NOT NULL CONSTRAINT ck_pub_supp_check_res_status CHECK (
            result_overall_status IN ('none', 'unchanged', 'verified', 'derived')
        ),
        financial_overall_status text NOT NULL CONSTRAINT ck_pub_supp_check_fin_status CHECK (
            financial_overall_status IN ('none', 'unchanged', 'verified', 'derived')
        ),
        commitment_status text NOT NULL CONSTRAINT ck_pub_supp_check_comm_status CHECK (
            commitment_status IN ('none', 'unchanged', 'verified', 'derived')
        ),
        changed_units_count integer NOT NULL CONSTRAINT ck_pub_supp_check_changed_units CHECK (
            changed_units_count >= 0
        ),
        derived_units_count integer NOT NULL CONSTRAINT ck_pub_supp_check_derived_units CHECK (
            derived_units_count >= 0
        ),
        changed_tables_count integer NOT NULL CONSTRAINT ck_pub_supp_check_changed_tables CHECK (
            changed_tables_count >= 0
        ),
        dropped_items_count integer NOT NULL CONSTRAINT ck_pub_supp_check_dropped_items CHECK (
            dropped_items_count >= 0
        ),
        tax_overview_changed_count integer NOT NULL CONSTRAINT ck_pub_supp_check_tov_changed CHECK (
            tax_overview_changed_count >= 0
        ),
        tax_overview_unchanged_count integer NOT NULL CONSTRAINT ck_pub_supp_check_tov_unchanged CHECK (
            tax_overview_unchanged_count >= 0
        ),
        tax_overview_verdicts jsonb NOT NULL DEFAULT '[]'::jsonb,
        PRIMARY KEY (release_id, ars, plan_year)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_supplement_check IS "
        "'Release-time supplementary-budget verification checks per released plan "
        "year: whole-budget printed-overall vs derived status, changed unit and "
        "table counts, dropped single-account counts, and preliminary-report "
        "rounding-precision check outcomes.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.plan_year IS "
        "'The budget plan year checked during release.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.supplement_count IS "
        "'Number of supplementary budgets applied to this plan year (0 when unsupplemented).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.status IS "
        "'Overall verification status: `none`, `verified`, or `derived`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.result_overall_status IS "
        "'Whole-budget result-plan verification status: `none`, `unchanged`, `verified`, or `derived`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.financial_overall_status IS "
        "'Whole-budget financial-plan verification status: `none`, `unchanged`, `verified`, or `derived`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.commitment_status IS "
        "'Whole-budget commitment-authorisations verification status: `none`, `unchanged`, `verified`, or `derived`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.changed_units_count IS "
        "'Count of budget units whose plan-year result, financial or commitment figures changed.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.derived_units_count IS "
        "'Count of changed units whose changed figures are all derived rather than printed in the supplement.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.changed_tables_count IS "
        "'Count of unit tables carrying at least one supplement line change or dropped account.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.dropped_items_count IS "
        "'Count of single accounts printed in the original plan that the supplement dropped.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.tax_overview_changed_count IS "
        "'Count of dropped accounts filled from the preliminary-report tax overview whose rounded figure differs beyond rounding precision.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.tax_overview_unchanged_count IS "
        "'Count of dropped accounts filled from the preliminary-report tax overview that agree with the exact original within rounding precision.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_check.tax_overview_verdicts IS "
        "'Per-account release-time rounding-precision verdicts for dropped accounts filled from the preliminary-report tax overview.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_supplement_check",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.haushalt_supplement_check under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_supplement_check."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
