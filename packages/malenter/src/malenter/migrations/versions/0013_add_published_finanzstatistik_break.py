"""Add published.finanzstatistik_break for documented breaks in released finance-statistics series.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Create table under malenter_owner so it is owned by it and inherits
    # its default privileges in published (malenter_release writes, malenter_api reads).
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE published.finanzstatistik_break (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        indicator text NOT NULL,
        source_key text NOT NULL,
        fiscal_year integer NOT NULL,
        kind text NOT NULL CONSTRAINT ck_finanzstatistik_break_kind CHECK (
            kind IN ('definition', 'population_basis', 'source')
        ),
        text_de text NOT NULL,
        text_en text NOT NULL,
        PRIMARY KEY (release_id, ars, indicator, source_key, fiscal_year, kind)
    )
    """,
    (
        "COMMENT ON TABLE published.finanzstatistik_break IS 'Documented breaks within a "
        "released official finance-statistics series, naming the first fiscal year on the new "
        "basis, the kind of break and a plain-language explanation in German and English. "
        "Copied when a release of `finanzstatistik` is written so that read-API answers can "
        "carry every break from `published` alone.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_break.release_id IS "
        "'The release the row belongs to.'"
    ),
    ("COMMENT ON COLUMN published.finanzstatistik_break.ars IS 'The regional key of the area.'"),
    ("COMMENT ON COLUMN published.finanzstatistik_break.indicator IS 'The indicator''s code.'"),
    (
        "COMMENT ON COLUMN published.finanzstatistik_break.source_key IS "
        "'The source''s id as the instance declares it, `sh_core_budget_debt`.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_break.fiscal_year IS "
        "'First fiscal year on the new basis.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_break.kind IS "
        "'Nature of the break: `definition`, `population_basis` or `source`.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_break.text_de IS "
        "'Plain-language explanation of the break in German.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_break.text_en IS "
        "'Plain-language explanation of the break in English.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.finanzstatistik_break",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create published.finanzstatistik_break under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop published.finanzstatistik_break."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
