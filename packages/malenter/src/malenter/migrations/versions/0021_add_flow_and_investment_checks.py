"""Add published.haushalt_flow_check and published.haushalt_investment_check tables.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0021"
down_revision: str | Sequence[str] | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.haushalt_flow_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        fiscal_year integer NOT NULL,
        view_basis text NOT NULL CONSTRAINT ck_pub_flow_check_basis CHECK (
            view_basis IN ('default', 'planned')
        ),
        source_kind text NOT NULL CONSTRAINT ck_pub_flow_check_source_kind CHECK (
            source_kind IN ('plan', 'accounts')
        ),
        source_plan_year integer NOT NULL,
        column_role text NOT NULL CONSTRAINT ck_pub_flow_check_role CHECK (
            column_role IN ('actual', 'previous_plan', 'plan', 'planning')
        ),
        status text NOT NULL CONSTRAINT ck_pub_flow_check_status CHECK (
            status IN ('ok', 'no_figures', 'no_kinds', 'non_positive', 'mismatch')
        ),
        root_income_eur bigint,
        income_sum_eur bigint,
        income_gap_eur bigint,
        income_tolerance_eur integer NOT NULL CONSTRAINT ck_pub_flow_check_inc_tol CHECK (
            income_tolerance_eur >= 0
        ),
        root_expenses_eur bigint,
        expenses_sum_eur bigint,
        expenses_gap_eur bigint,
        expenses_tolerance_eur integer NOT NULL CONSTRAINT ck_pub_flow_check_exp_tol CHECK (
            expenses_tolerance_eur >= 0
        ),
        PRIMARY KEY (release_id, ars, fiscal_year, view_basis)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_flow_check IS "
        "'Money-flow euro reconciliation checks computed during a release for each "
        "navigable fiscal year''s default and planned views, so read-API money-flow "
        "answers report the release''s check result directly without re-checking in "
        "the client.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    ("COMMENT ON COLUMN published.haushalt_flow_check.ars IS 'The municipality''s regional key.'"),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.fiscal_year IS "
        "'The fiscal year the money-flow check belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.view_basis IS "
        "'Which view was checked: `default` or `planned`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.source_kind IS "
        "'Whether the checked money flow came from a budget `plan` or `accounts` (annual accounts).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.source_plan_year IS "
        "'Plan year of the source budget plan, or fiscal year of the annual accounts.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.column_role IS "
        "'Column role checked in the source document: `actual`, `previous_plan`, `plan`, or `planning`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.status IS "
        "'Reconciliation outcome: `ok` (within tolerance), `no_figures`, `no_kinds`, `non_positive`, or `mismatch`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.root_income_eur IS "
        "'Printed or root ordinary income total in whole euros; null when absent.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.income_sum_eur IS "
        "'Sum of reported positive ordinary income kinds in whole euros; null when unavailable.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.income_gap_eur IS "
        "'Signed difference `root_income_eur - income_sum_eur` in whole euros; null when either sum is missing.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.income_tolerance_eur IS "
        "'Allowed whole-euro rounding tolerance on the income side (0 for plans; floor((n+1)/2) for annual accounts).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.root_expenses_eur IS "
        "'Printed or root ordinary expenses total in whole euros; null when absent.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.expenses_sum_eur IS "
        "'Sum of task-lens root areas (for plans) or positive ordinary expense kinds (for accounts) in whole euros; null when unavailable.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.expenses_gap_eur IS "
        "'Signed difference `root_expenses_eur - expenses_sum_eur` in whole euros; null when either sum is missing.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_flow_check.expenses_tolerance_eur IS "
        "'Allowed whole-euro rounding tolerance on the expenses side (0 for plans; floor((n+1)/2) for annual accounts).'"
    ),
    """
    CREATE TABLE published.haushalt_investment_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        fiscal_year integer NOT NULL,
        view_basis text NOT NULL CONSTRAINT ck_pub_inv_check_basis CHECK (
            view_basis IN ('default', 'planned')
        ),
        source_kind text NOT NULL CONSTRAINT ck_pub_inv_check_source_kind CHECK (
            source_kind IN ('plan', 'accounts', 'accounts_held_back')
        ),
        source_plan_year integer,
        column_role text CONSTRAINT ck_pub_inv_check_role CHECK (
            column_role IS NULL OR column_role IN ('actual', 'previous_plan', 'plan', 'planning')
        ),
        is_accounts_fallback boolean NOT NULL,
        status text NOT NULL CONSTRAINT ck_pub_inv_check_status CHECK (
            status IN ('exact', 'undistributed', 'exceeds_root', 'accounts_diff', 'unverified')
        ),
        units_sum_eur bigint,
        root_total_eur bigint,
        undistributed_eur bigint,
        gap_eur bigint,
        unit_count integer NOT NULL CONSTRAINT ck_pub_inv_check_unit_count CHECK (
            unit_count >= 0
        ),
        whole_budget_diffs jsonb NOT NULL DEFAULT '[]'::jsonb,
        PRIMARY KEY (release_id, ars, fiscal_year, view_basis)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_investment_check IS "
        "'Investment-unit sum against whole-budget root checks computed during a "
        "release for each navigable fiscal year''s default and planned views, so "
        "read-API investments answers report the release''s check result directly "
        "without summing units in the client.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.fiscal_year IS "
        "'The fiscal year the investments check belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.view_basis IS "
        "'Which view was checked: `default` or `planned`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.source_kind IS "
        "'Source of the whole-budget financial totals: `plan`, `accounts`, or `accounts_held_back`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.source_plan_year IS "
        "'Source plan year carrying the leaf-unit investment breakdown; null when no unit breakdown applies.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.column_role IS "
        "'Column role checked in the source plan: `actual`, `previous_plan`, `plan`, or `planning`; null when absent.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.is_accounts_fallback IS "
        "'True when whole-budget totals come from annual accounts while leaf units fall back to a plan''s provisional actual column.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.status IS "
        "'Check outcome: `exact`, `undistributed` (root exceeds units sum), `exceeds_root` (units sum exceeds plan root), `accounts_diff` (accounts total differs from plan units sum), or `unverified`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.units_sum_eur IS "
        "'Sum of leaf units with positive investment payments in whole euros; null when no unit breakdown applies.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.root_total_eur IS "
        "'Whole-budget investment payments total (accounts or plan root) in whole euros; null when absent.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.undistributed_eur IS "
        "'Positive residual `root_total_eur - units_sum_eur` added on plan views when root exceeds leaf units; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.gap_eur IS "
        "'Signed difference `root_total_eur - units_sum_eur` in whole euros when both totals are reported and units_sum_eur > 0; null otherwise.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.unit_count IS "
        "'Number of positive leaf units contributing to `units_sum_eur` (excluding any undistributed residual).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_investment_check.whole_budget_diffs IS "
        "'JSON array of printed-overall vs unit-sum financial figure differences (for example loans printed only in the overall plan) exceeding rounding tolerance.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_investment_check",
    "DROP TABLE IF EXISTS published.haushalt_flow_check",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.haushalt_flow_check and published.haushalt_investment_check under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_investment_check and published.haushalt_flow_check."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
