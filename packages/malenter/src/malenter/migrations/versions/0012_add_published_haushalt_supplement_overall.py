"""Add published.haushalt_supplement_overall for verified whole-budget supplement pages.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-21
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.haushalt_supplement_overall (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        plan_year integer NOT NULL,
        statement text NOT NULL CONSTRAINT ck_haushalt_supplement_overall_statement CHECK (
            statement IN ('result', 'financial')
        ),
        supplement smallint NOT NULL CONSTRAINT ck_haushalt_supplement_overall_supplement CHECK (
            supplement >= 1
        ),
        row_no integer NOT NULL,
        column_no smallint NOT NULL,
        kind text NOT NULL CONSTRAINT ck_haushalt_supplement_overall_kind CHECK (
            kind IN ('result', 'plan', 'commitment', 'carryover')
        ),
        fiscal_year integer,
        amount_eur bigint NOT NULL,
        document_sha256 char(64) NOT NULL,
        page integer NOT NULL CONSTRAINT ck_haushalt_supplement_overall_page CHECK (
            page >= 1
        ),
        PRIMARY KEY (release_id, plan_year, statement, supplement, row_no, column_no)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_supplement_overall IS "
        "'Printed overall-plan rows (`new` column) from each applied supplementary "
        "budget, preserved so whole-budget totals can verify numeric equality and "
        "cite their printed supplement pages without duplicating rows in "
        "`published.haushalt_amount`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.ars IS "
        "'The municipality''s regional key.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.plan_year IS "
        "'The fiscal year of the plan that the supplementary budget amends.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.statement IS "
        "'Result or financial statement.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.supplement IS "
        "'Supplement number of the applied supplementary budget (1, 2, ...).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.row_no IS "
        "'The row''s number in the overall model form.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.column_no IS "
        "'The printed `new` column''s number in the supplementary budget.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.kind IS "
        "'Actual result, planned amount, commitment authorisation or carried-over authorisations.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.fiscal_year IS "
        "'The year the amount is for.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.amount_eur IS "
        "'The printed `new` amount in whole euros from the supplementary budget''s overall plan.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.document_sha256 IS "
        "'SHA-256 of the supplementary budget document, as in `published.haushalt_document`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_supplement_overall.page IS "
        "'The page of the supplementary budget document where this overall-plan row stands.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_supplement_overall",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.haushalt_supplement_overall under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_supplement_overall."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
