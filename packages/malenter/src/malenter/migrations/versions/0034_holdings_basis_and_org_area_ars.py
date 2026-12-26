"""Add basis_inferred to holdings facts and area_ars to core.organisation.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-26

Upgrades both a database already at revision 0033 (before ``basis_inferred``
existed) and a fresh database upgraded from base:

- Appends ``basis_inferred boolean NOT NULL DEFAULT false`` to
  ``beteiligungen.holding_fact`` and ``published.beteiligungen_fact``
  (matching the end of each table's contract).
- Appends ``area_ars char(12)`` to ``core.organisation``, backfills existing
  municipality rows from ``core.area``, and relaxes
  ``ck_organisation_municipality_area`` so a co-holder municipality keeps its
  12-digit ARS without forcing a foreign row into ``core.area`` under an
  organisation alias.
"""

from __future__ import annotations

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    # beteiligungen.holding_fact: basis_inferred
    "ALTER TABLE beteiligungen.holding_fact ADD COLUMN IF NOT EXISTS basis_inferred boolean NOT NULL DEFAULT false",
    "COMMENT ON COLUMN beteiligungen.holding_fact.basis_inferred IS 'True when `basis` was inferred from document context or the year lag of an unlabelled column rather than printed explicitly on the table or fixed by annual accounts.'",
    "COMMENT ON TABLE beteiligungen.sum_check IS 'Recomputed arithmetic check on a printed sum or roll-forward inside a statutory holdings overview (for example Gesamt I / Gesamt II in GemHVO § 6 Abs. 1 Nr. 17, loan roll-forward in Nr. 15, or capital share ratio in Nr. 13 / annex 4.4), stored per loaded document. For Gesamt I and Gesamt II the reader recomputes the sum from all printed sub-category rows (which are not stored individually as facts) and the release compares printed_value against computed_value within tolerance; share_capital and loan_rollforward are recomputed from stored facts in the release.'",
    # published.beteiligungen_fact: basis_inferred
    "ALTER TABLE published.beteiligungen_fact ADD COLUMN IF NOT EXISTS basis_inferred boolean NOT NULL DEFAULT false",
    "COMMENT ON COLUMN published.beteiligungen_fact.selected IS 'True for the single reading selected to be shown for `(organisation_key, holder_key, fiscal_year, metric, basis)` (a printed basis label beats an inferred one, then the later document wins); false for earlier or superseded readings kept for transparency.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.basis_inferred IS 'True when `basis` was inferred from document context or the year lag of an unlabelled column rather than printed explicitly on the table or fixed by annual accounts.'",
    "COMMENT ON TABLE published.beteiligungen_check IS 'Release-time checks for the dataset `beteiligungen`: printed-sum checks verified from `beteiligungen.sum_check` (`share_capital` and `loan_rollforward` recomputed from stored facts in `release()`; `total_debt_i` and `total_debt_ii`, i.e. Gesamt I and Gesamt II, recomputed by the reader from the printed sub-category rows and compared against tolerance in `release()`) plus cross-document conflict checks recorded whenever multiple readings exist for the same yearly fact. Stored in a table of its own so the read API carries every check result directly from `published`.'",
    # core.organisation: area_ars + co-holder municipality constraint
    "ALTER TABLE core.organisation ADD COLUMN IF NOT EXISTS area_ars char(12)",
    """
    UPDATE core.organisation AS o
    SET area_ars = a.ars
    FROM core.area AS a
    WHERE o.area_id = a.id
      AND o.kind = 'municipality'
      AND o.area_ars IS NULL
    """,
    "ALTER TABLE core.organisation DROP CONSTRAINT IF EXISTS ck_organisation_municipality_area",
    """
    ALTER TABLE core.organisation
    ADD CONSTRAINT ck_organisation_municipality_area CHECK (
        (kind = 'municipality' AND (area_id IS NOT NULL OR area_ars IS NOT NULL))
        OR (kind <> 'municipality' AND area_id IS NULL AND area_ars IS NULL)
    )
    """,
    r"""
    ALTER TABLE core.organisation
    ADD CONSTRAINT ck_organisation_area_ars_format CHECK (
        area_ars IS NULL OR area_ars ~ '^[0-9]{12}$'
    )
    """,
    "COMMENT ON COLUMN core.organisation.area_id IS 'Area represented by this organisation in `core.area` when `kind` is `municipality` and that area exists in `core.area`; null for other kinds or for a co-holder municipality not yet seeded in `core.area`.'",
    "COMMENT ON COLUMN core.organisation.area_ars IS '12-digit regional key (ARS) of the municipality when `kind` is `municipality`; null for every other kind. Keeps a co-holder municipality''s ARS without inserting a foreign row into `core.area`.'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE core.organisation DROP CONSTRAINT IF EXISTS ck_organisation_area_ars_format",
    "ALTER TABLE core.organisation DROP CONSTRAINT IF EXISTS ck_organisation_municipality_area",
    "ALTER TABLE core.organisation DROP COLUMN IF EXISTS area_ars",
    """
    ALTER TABLE core.organisation
    ADD CONSTRAINT ck_organisation_municipality_area CHECK (
        (kind = 'municipality' AND area_id IS NOT NULL)
        OR (kind <> 'municipality' AND area_id IS NULL)
    )
    """,
    "COMMENT ON COLUMN core.organisation.area_id IS 'Area represented by this organisation when `kind` is `municipality`; null for every other kind. Ties a municipality organisation to its row in `core.area`.'",
    "ALTER TABLE published.beteiligungen_fact DROP COLUMN IF EXISTS basis_inferred",
    "COMMENT ON COLUMN published.beteiligungen_fact.selected IS 'True for the single reading selected to be shown for `(organisation_key, holder_key, fiscal_year, metric, basis)` (later actual or later plan wins); false for earlier or superseded readings kept for transparency.'",
    "COMMENT ON TABLE published.beteiligungen_check IS 'Release-time checks for the dataset `beteiligungen`: recomputed printed sums copied from `beteiligungen.sum_check` and cross-document conflict checks recorded whenever multiple documents report the same yearly fact. Stored in a table of its own so the read API carries every check result directly from `published`.'",
    "ALTER TABLE beteiligungen.holding_fact DROP COLUMN IF EXISTS basis_inferred",
    "COMMENT ON TABLE beteiligungen.sum_check IS 'Recomputed arithmetic check on a printed sum or roll-forward inside a statutory holdings overview (for example Gesamt I / Gesamt II in GemHVO § 6 Abs. 1 Nr. 17, loan roll-forward in Nr. 15, or capital share ratio in Nr. 13 / annex 4.4), stored per loaded document.'",
    "RESET ROLE",
)


def upgrade() -> None:
    """Apply revision 0034."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert revision 0034."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
