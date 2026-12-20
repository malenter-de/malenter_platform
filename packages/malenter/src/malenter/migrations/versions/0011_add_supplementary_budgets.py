"""Add supplementary budget columns to internal and published budget tables.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    # core.document: date listed by the source (e.g. HTTP Last-Modified / notice date).
    "ALTER TABLE core.document ADD COLUMN source_date date",
    (
        "COMMENT ON COLUMN core.document.source_date IS "
        "'Date listed by the source for the document (for example from HTTP Last-Modified); "
        "null when unknown.'"
    ),
    # haushalt.load: supplement number and reference to the amended plan load.
    """
    ALTER TABLE haushalt.load
    ADD COLUMN supplement smallint CONSTRAINT ck_load_supplement CHECK (
        supplement IS NULL OR supplement >= 1
    )
    """,
    "ALTER TABLE haushalt.load ADD COLUMN amends_load_id integer REFERENCES haushalt.load (id)",
    """
    ALTER TABLE haushalt.load
    ADD CONSTRAINT ck_load_amends_pair CHECK (
        (supplement IS NULL) = (amends_load_id IS NULL)
        AND (amends_load_id IS NULL OR amends_load_id <> id)
    )
    """,
    (
        "COMMENT ON COLUMN haushalt.load.supplement IS "
        "'Supplement number for a supplementary budget (1, 2, ...); null for a yearly plan "
        "or annual accounts.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.load.amends_load_id IS "
        "'The load of the yearly plan that this supplementary budget amends; null for "
        "non-supplements.'"
    ),
    # Update haushalt.current_load view to expose supplement and amends_load_id.
    """
    CREATE OR REPLACE VIEW haushalt.current_load AS
    SELECT DISTINCT ON (document_id)
        id,
        document_id,
        area_id,
        plan_year,
        loaded_at,
        parser,
        parser_version,
        supplement,
        amends_load_id
    FROM haushalt.load
    ORDER BY document_id, loaded_at DESC, id DESC
    """,
    # haushalt.amount: column role inside a supplementary budget.
    """
    ALTER TABLE haushalt.amount
    ADD COLUMN supplement_part text CONSTRAINT ck_amount_supplement_part CHECK (
        supplement_part IS NULL
        OR supplement_part IN ('previous', 'more', 'less', 'new', 'change')
    )
    """,
    (
        "COMMENT ON COLUMN haushalt.amount.supplement_part IS "
        "'Role of the column in a supplementary budget (`previous`, `more`, `less`, `new`, "
        "`change`); null for yearly plans and annual accounts.'"
    ),
    # published.haushalt_document: supplement number and source date.
    """
    ALTER TABLE published.haushalt_document
    ADD COLUMN supplement smallint CONSTRAINT ck_haushalt_document_supplement CHECK (
        supplement IS NULL OR supplement >= 1
    )
    """,
    "ALTER TABLE published.haushalt_document ADD COLUMN source_date date",
    (
        "COMMENT ON COLUMN published.haushalt_document.supplement IS "
        "'Supplement number for an applied supplementary budget (1, 2, ...); null for a "
        "yearly plan or annual accounts.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.source_date IS "
        "'Date the source lists for the document (for example the official notice date); "
        "null when unknown.'"
    ),
    # published.haushalt_amount: supplement number, replaced amount provenance, derivation marker.
    "ALTER TABLE published.haushalt_amount ALTER COLUMN page DROP NOT NULL",
    (
        "COMMENT ON COLUMN published.haushalt_amount.page IS "
        "'The page of the document the amount stands on; null for upper-unit sums computed "
        "from descendant leaves in force (supplement_derived = ''upper_sum'').'"
    ),
    """
    ALTER TABLE published.haushalt_amount
    ADD COLUMN supplement smallint CONSTRAINT ck_haushalt_amount_supplement CHECK (
        supplement IS NULL OR supplement >= 1
    )
    """,
    "ALTER TABLE published.haushalt_amount ADD COLUMN replaced_amount_eur bigint",
    "ALTER TABLE published.haushalt_amount ADD COLUMN replaced_document_sha256 char(64)",
    "ALTER TABLE published.haushalt_amount ADD COLUMN replaced_page integer",
    """
    ALTER TABLE published.haushalt_amount
    ADD COLUMN supplement_derived text CONSTRAINT ck_haushalt_amount_supplement_derived CHECK (
        supplement_derived IS NULL OR supplement_derived IN ('partial_delta', 'upper_sum')
    )
    """,
    """
    ALTER TABLE published.haushalt_amount
    ADD CONSTRAINT ck_haushalt_amount_page_present CHECK (
        page IS NOT NULL OR supplement_derived = 'upper_sum'
    )
    """,
    (
        "COMMENT ON COLUMN published.haushalt_amount.supplement IS "
        "'Supplement number that set this amount in force (1, 2, ...); null when unchanged "
        "from the plan as first decided or for annual accounts.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.replaced_amount_eur IS "
        "'Amount in whole euros from the plan as first decided that the supplement replaced; "
        "null when unchanged or not amended by a supplement.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.replaced_document_sha256 IS "
        "'SHA-256 of the plan document as first decided whose amount was replaced; null when "
        "unchanged or not amended by a supplement.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.replaced_page IS "
        "'Page in the plan document as first decided where the replaced amount stood; null "
        "when unchanged or not amended by a supplement.'"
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

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_amount DROP CONSTRAINT IF EXISTS ck_haushalt_amount_page_present",
    "ALTER TABLE published.haushalt_amount DROP COLUMN IF EXISTS supplement_derived",
    "ALTER TABLE published.haushalt_amount ALTER COLUMN page SET NOT NULL",
    (
        "COMMENT ON COLUMN published.haushalt_amount.page IS "
        "'The page of the document the amount stands on.'"
    ),
    "ALTER TABLE published.haushalt_amount DROP COLUMN IF EXISTS replaced_page",
    "ALTER TABLE published.haushalt_amount DROP COLUMN IF EXISTS replaced_document_sha256",
    "ALTER TABLE published.haushalt_amount DROP COLUMN IF EXISTS replaced_amount_eur",
    "ALTER TABLE published.haushalt_amount DROP COLUMN IF EXISTS supplement",
    "ALTER TABLE published.haushalt_document DROP COLUMN IF EXISTS source_date",
    "ALTER TABLE published.haushalt_document DROP COLUMN IF EXISTS supplement",
    "ALTER TABLE haushalt.amount DROP COLUMN IF EXISTS supplement_part",
    "DROP VIEW IF EXISTS haushalt.current_load",
    """
    CREATE VIEW haushalt.current_load AS
    SELECT DISTINCT ON (document_id)
        id,
        document_id,
        area_id,
        plan_year,
        loaded_at,
        parser,
        parser_version
    FROM haushalt.load
    ORDER BY document_id, loaded_at DESC, id DESC
    """,
    "COMMENT ON VIEW haushalt.current_load IS 'The latest load per document_id from haushalt.load.'",
    "ALTER TABLE haushalt.load DROP CONSTRAINT IF EXISTS ck_load_amends_pair",
    "ALTER TABLE haushalt.load DROP COLUMN IF EXISTS amends_load_id",
    "ALTER TABLE haushalt.load DROP COLUMN IF EXISTS supplement",
    "ALTER TABLE core.document DROP COLUMN IF EXISTS source_date",
    "RESET ROLE",
)


def upgrade() -> None:
    """Apply supplementary budget schema additions under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert supplementary budget schema additions."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
