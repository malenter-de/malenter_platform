"""Add published.haushalt_correction: applied amends and refiles per released document.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Create table under malenter_owner so it is owned by it and inherits
    # its default privileges in published (malenter_release writes, malenter_api reads).
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.haushalt_correction (
        release_id integer NOT NULL REFERENCES core.release (id),
        sha256 char(64) NOT NULL,
        position integer NOT NULL,
        kind text NOT NULL CONSTRAINT ck_haushalt_correction_kind CHECK (
            kind IN ('amend', 'refile')
        ),
        unit_slug text NOT NULL,
        unit_level text NOT NULL,
        unit_key text,
        unit_name text NOT NULL,
        statement text NOT NULL CONSTRAINT ck_haushalt_correction_statement CHECK (
            statement IN ('result', 'financial')
        ),
        part integer NOT NULL,
        page integer NOT NULL,
        printed_level text,
        printed_key text,
        printed_name text,
        row_no integer,
        item_no text,
        label text,
        column_no integer,
        fiscal_year integer,
        column_kind text CONSTRAINT ck_haushalt_correction_column_kind CHECK (
            column_kind IS NULL OR column_kind IN ('result', 'plan', 'commitment')
        ),
        printed_eur bigint,
        corrected_eur bigint,
        note text NOT NULL,
        PRIMARY KEY (release_id, sha256, position)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_correction IS 'Applied amends and refiles of a "
        "released document, one row per amended cell or refiled table, copied when the release "
        "is written so that read-API answers can name every correction without reading anything "
        "but `published`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.sha256 IS "
        "'SHA-256 of the document the correction applies to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.position IS "
        "'Deterministic 1-based order of the correction within the document.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.kind IS "
        "'Kind of correction applied: `amend` (one printed amount corrected) or `refile` "
        "(one table filed under another unit).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.unit_slug IS "
        "'The unit''s slug in the release (the unit the figures are shown under).'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.unit_level IS "
        "'The unit''s level word as printed.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.unit_key IS "
        "'The unit''s own key as printed; null where it prints none.'"
    ),
    ("COMMENT ON COLUMN published.haushalt_correction.unit_name IS 'The unit''s name as printed.'"),
    (
        "COMMENT ON COLUMN published.haushalt_correction.statement IS "
        "'Which statement the table is: `result` or `financial`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.part IS "
        "'The table''s part in the release, 1 unless the unit prints its statement in parts.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.page IS "
        "'PDF page the corrected figure or misprinted heading stands on, counted from 1.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.printed_level IS "
        "'For a `refile`, the level word the page prints; null for an `amend`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.printed_key IS "
        "'For a `refile`, the unit key the page prints; null where it prints none or for an `amend`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.printed_name IS "
        "'For a `refile`, the unit name the page prints; null for an `amend`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.row_no IS "
        "'For an `amend`, the model form''s row number; null for a `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.item_no IS "
        "'For an `amend` on an item below a row, its printed number; null for a row itself or a `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.label IS "
        "'For an `amend`, the line''s printed label; null for a `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.column_no IS "
        "'For an `amend`, the column''s printed number; null for a `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.fiscal_year IS "
        "'For an `amend`, the fiscal year the column is for; null for a commitment column or a `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.column_kind IS "
        "'For an `amend`, what the column holds (`result`, `plan` or `commitment`); null for a `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.printed_eur IS "
        "'For an `amend`, the amount as printed in whole euros; null where the cell is blank or for a `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.corrected_eur IS "
        "'For an `amend`, the corrected amount shown in the release in whole euros; null for a `refile`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.note IS "
        "'Plain-language explanation for readers saying why the correction was made.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.haushalt_correction",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.haushalt_correction under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.haushalt_correction."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
