"""Add unit relations, whole-budget flags and refile printed code columns.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0018"
down_revision: str | Sequence[str] | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_unit ADD COLUMN is_whole_budget boolean NOT NULL DEFAULT false",
    (
        "COMMENT ON COLUMN published.haushalt_unit.is_whole_budget IS "
        "'Whether this unit represents the whole budget (overall plan table, annual accounts, or "
        "a level declared in root_levels).'"
    ),
    "ALTER TABLE published.haushalt_unit ADD COLUMN moved_to_year integer",
    (
        "COMMENT ON COLUMN published.haushalt_unit.moved_to_year IS "
        "'Fiscal year from which this unit moved to another key, from the instance''s unit moves; "
        "null unless moved.'"
    ),
    "ALTER TABLE published.haushalt_unit ADD COLUMN moved_to_key text",
    (
        "COMMENT ON COLUMN published.haushalt_unit.moved_to_key IS "
        "'Key of the unit this unit moved to, from the instance''s unit moves; null unless moved.'"
    ),
    """
    ALTER TABLE published.haushalt_unit
    ADD CONSTRAINT ck_published_haushalt_unit_moved_to CHECK (
        (moved_to_year IS NULL AND moved_to_key IS NULL)
        OR (
            moved_to_year IS NOT NULL
            AND moved_to_year >= 1900
            AND moved_to_key IS NOT NULL
            AND length(btrim(moved_to_key)) > 0
        )
    )
    """,
    """
    ALTER TABLE published.haushalt_unit
    ADD COLUMN building_for_slug text
    CONSTRAINT ck_published_haushalt_unit_building_for CHECK (
        building_for_slug IS NULL
        OR (length(btrim(building_for_slug)) > 0 AND building_for_slug <> slug)
    )
    """,
    (
        "COMMENT ON COLUMN published.haushalt_unit.building_for_slug IS "
        "'Slug of the task unit in the same plan year whose building this unit holds, from the "
        "instance''s building relations; null unless set.'"
    ),
    (
        "ALTER TABLE published.haushalt_correction "
        "ADD COLUMN unit_is_whole_budget boolean NOT NULL DEFAULT false"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_correction.unit_is_whole_budget IS "
        "'Whether the target unit represents the whole budget (overall plan table, annual "
        "accounts, or a level declared in root_levels).'"
    ),
    """
    ALTER TABLE published.haushalt_correction
    ADD COLUMN printed_code text
    CONSTRAINT ck_published_haushalt_correction_printed_code CHECK (
        printed_code IS NULL OR kind = 'refile'
    )
    """,
    (
        "COMMENT ON COLUMN published.haushalt_correction.printed_code IS "
        "'For a refile, the dotted product-framework code of the heading the page prints (for "
        "example 1.1.1); null when none or for an amend.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS printed_code",
    "ALTER TABLE published.haushalt_correction DROP COLUMN IF EXISTS unit_is_whole_budget",
    "ALTER TABLE published.haushalt_unit DROP CONSTRAINT IF EXISTS ck_published_haushalt_unit_moved_to",
    "ALTER TABLE published.haushalt_unit DROP COLUMN IF EXISTS building_for_slug",
    "ALTER TABLE published.haushalt_unit DROP COLUMN IF EXISTS moved_to_key",
    "ALTER TABLE published.haushalt_unit DROP COLUMN IF EXISTS moved_to_year",
    "ALTER TABLE published.haushalt_unit DROP COLUMN IF EXISTS is_whole_budget",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add unit relation, whole-budget and printed code columns under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop unit relation, whole-budget and printed code columns."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
