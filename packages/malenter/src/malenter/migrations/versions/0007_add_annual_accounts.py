"""Add annual accounts support: carryover kind, exact cents, and cross-document checks.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Run DDL under malenter_owner so new tables are owned by it and inherit
    # its default privileges in published (malenter_release writes, malenter_api reads).
    "SET LOCAL ROLE malenter_owner",
    # haushalt.amount: widen kind for carryover and store exact printed cents for annual accounts.
    "ALTER TABLE haushalt.amount DROP CONSTRAINT ck_amount_kind",
    """
    ALTER TABLE haushalt.amount
    ADD CONSTRAINT ck_amount_kind CHECK (
        kind IN ('result', 'plan', 'commitment', 'carryover')
    )
    """,
    "ALTER TABLE haushalt.amount ADD COLUMN amount_cents bigint",
    # published.haushalt_amount: widen kind for carryover.
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT ck_haushalt_amount_kind",
    """
    ALTER TABLE published.haushalt_amount
    ADD CONSTRAINT ck_haushalt_amount_kind CHECK (
        kind IN ('result', 'plan', 'commitment', 'carryover')
    )
    """,
    # published.haushalt_accounts_check: cross-document checks for released annual accounts.
    """
    CREATE TABLE published.haushalt_accounts_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        fiscal_year integer NOT NULL,
        check_kind text NOT NULL CONSTRAINT ck_haushalt_accounts_check_kind CHECK (
            check_kind IN ('previous_year', 'plan_comparison')
        ),
        other_year integer NOT NULL,
        other_sha256 char(64) NOT NULL,
        income_diff bigint NOT NULL,
        expenses_diff bigint NOT NULL,
        result_diff bigint NOT NULL,
        unit text NOT NULL CONSTRAINT ck_haushalt_accounts_check_unit CHECK (
            unit IN ('cents', 'eur')
        ),
        PRIMARY KEY (release_id, fiscal_year, check_kind, other_year, other_sha256)
    )
    """,
    # Updated comments for widened tables and columns.
    (
        "COMMENT ON COLUMN haushalt.load.plan_year IS "
        "'The fiscal year the document plans or closes.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.amount.kind IS 'What the column holds: an actual result, a "
        "planned amount (the budget year, the year before, a planning year or an updated plan), a "
        "commitment authorisation, or carried-over authorisations.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.amount.amount_eur IS 'The amount in whole euros (as printed "
        "for plans; rounded half away from zero from cents for annual accounts).'"
    ),
    (
        "COMMENT ON COLUMN haushalt.amount.amount_cents IS "
        "'The printed amount in cents for annual accounts; null for whole-euro plans.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.plan_year IS "
        "'The fiscal year the document plans or closes.'"
    ),
    (
        "COMMENT ON TABLE published.haushalt_unit IS 'The budget units of each released plan or "
        "annual accounts document, with their place in its structure.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_unit.plan_year IS "
        "'The fiscal year of the plan or annual accounts document.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.plan_year IS "
        "'The fiscal year of the plan or annual accounts document the amount is printed in.'"
    ),
    "COMMENT ON COLUMN published.haushalt_amount.statement IS 'Result or financial statement.'",
    (
        "COMMENT ON COLUMN published.haushalt_amount.kind IS "
        "'Actual result, planned amount, commitment authorisation or carried-over authorisations.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.amount_eur IS 'The amount in whole euros "
        "(as printed for plans; rounded half away from zero from cents for annual accounts).'"
    ),
    # Comments for published.haushalt_accounts_check.
    (
        "COMMENT ON TABLE published.haushalt_accounts_check IS 'Cross-document checks computed "
        "for each released annual accounts document during a release: previous-year chain in "
        "cents against earlier accounts, and differences in whole euros against plans printing "
        "that year''s previous-year result.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_check.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_check.fiscal_year IS "
        "'The fiscal year the checked annual accounts close.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_check.check_kind IS "
        "'Which cross-document check: `previous_year` or `plan_comparison`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_check.other_year IS "
        "'The fiscal year of the compared document (the prior closing year or the plan year).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_check.other_sha256 IS "
        "'SHA-256 of the compared document, as in `published.haushalt_document`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_check.income_diff IS "
        "'Signed difference in ordinary income (other minus accounts, or accounts previous-year "
        "column minus earlier accounts).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_check.expenses_diff IS "
        "'Signed difference in ordinary expenses (other minus accounts, or accounts "
        "previous-year column minus earlier accounts).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_check.result_diff IS "
        "'Signed difference in annual result (other minus accounts, or accounts previous-year "
        "column minus earlier accounts).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_accounts_check.unit IS "
        "'Unit of the stored differences: `cents` for previous-year checks, `eur` for plan "
        "comparisons.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_accounts_check",
    "DELETE FROM published.haushalt_amount WHERE kind = 'carryover'",
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT ck_haushalt_amount_kind",
    """
    ALTER TABLE published.haushalt_amount
    ADD CONSTRAINT ck_haushalt_amount_kind CHECK (
        kind IN ('result', 'plan', 'commitment')
    )
    """,
    "DELETE FROM haushalt.amount WHERE kind = 'carryover'",
    "ALTER TABLE haushalt.amount DROP COLUMN IF EXISTS amount_cents",
    "ALTER TABLE haushalt.amount DROP CONSTRAINT ck_amount_kind",
    """
    ALTER TABLE haushalt.amount
    ADD CONSTRAINT ck_amount_kind CHECK (
        kind IN ('result', 'plan', 'commitment')
    )
    """,
    "RESET ROLE",
)


def upgrade() -> None:
    """Apply annual accounts schema additions under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert annual accounts schema additions."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
