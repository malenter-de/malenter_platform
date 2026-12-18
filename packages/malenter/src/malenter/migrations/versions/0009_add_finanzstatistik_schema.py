"""Add finanzstatistik schema, indicator tables and role privileges.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Create the domain schema, lock out PUBLIC, assign ownership to malenter_owner,
    # grant schema USAGE and bind default privileges to malenter_owner before creating
    # tables so both current and future tables inherit the exact role grants.
    "CREATE SCHEMA finanzstatistik",
    "REVOKE ALL ON SCHEMA finanzstatistik FROM PUBLIC",
    "ALTER SCHEMA finanzstatistik OWNER TO malenter_owner",
    "GRANT USAGE ON SCHEMA finanzstatistik TO malenter_loader",
    "GRANT USAGE ON SCHEMA finanzstatistik TO malenter_release",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA finanzstatistik "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA finanzstatistik "
        "GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA finanzstatistik "
        "GRANT SELECT ON TABLES TO malenter_release"
    ),
    # Create tables under malenter_owner so they are owned by it and inherit
    # its default privileges in both finanzstatistik and published.
    "SET LOCAL ROLE malenter_owner",
    # finanzstatistik.indicator
    """
    CREATE TABLE finanzstatistik.indicator (
        id serial NOT NULL,
        area_id integer NOT NULL REFERENCES core.area (id),
        fiscal_year integer NOT NULL,
        indicator text NOT NULL,
        value numeric(18,2) NOT NULL,
        unit text NOT NULL,
        source_id text NOT NULL REFERENCES core.source (id),
        document_id integer NOT NULL REFERENCES core.document (id),
        loaded_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (id),
        UNIQUE (area_id, fiscal_year, indicator, source_id)
    )
    """,
    (
        "COMMENT ON TABLE finanzstatistik.indicator IS 'One figure of the official finance "
        "statistics about an area and a fiscal year, as a statistical publication states it: "
        "debt of the core budget, revenue and spending per resident, tax rates. One row per "
        "area, year, indicator and source; a later edition of the same source for the same "
        "year replaces the row and names its own document. These figures are derived by others "
        "from the municipality''s accounts; they are a second view beside the budget, never "
        "mixed into it. Loaded by the package `finanzstatistik` from a file of a source the "
        "instance declares.'"
    ),
    (
        "COMMENT ON COLUMN finanzstatistik.indicator.id IS "
        "'Key of the row, written by the database.'"
    ),
    "COMMENT ON COLUMN finanzstatistik.indicator.area_id IS 'The area the figure is about.'",
    (
        "COMMENT ON COLUMN finanzstatistik.indicator.fiscal_year IS "
        "'The year the figure is about, `2024`; for a stock such as debt, its state on "
        "31 December of that year.'"
    ),
    (
        "COMMENT ON COLUMN finanzstatistik.indicator.indicator IS "
        "'The indicator''s code from the platform''s list of finance indicators "
        "(`packages/finanzstatistik`, documented in its guide), `debt_core_total`.'"
    ),
    (
        "COMMENT ON COLUMN finanzstatistik.indicator.value IS "
        "'The figure as the source states it, in `unit`.'"
    ),
    (
        "COMMENT ON COLUMN finanzstatistik.indicator.unit IS "
        "'`EUR`, `EUR_per_resident` or `percent`.'"
    ),
    (
        "COMMENT ON COLUMN finanzstatistik.indicator.source_id IS "
        "'The statistical publication the figure comes from.'"
    ),
    (
        "COMMENT ON COLUMN finanzstatistik.indicator.document_id IS "
        "'The file the row was read from.'"
    ),
    "COMMENT ON COLUMN finanzstatistik.indicator.loaded_at IS 'When the row was written.'",
    # published.finanzstatistik_indicator
    """
    CREATE TABLE published.finanzstatistik_indicator (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        area_name text NOT NULL,
        fiscal_year integer NOT NULL,
        indicator text NOT NULL,
        value numeric(18,2) NOT NULL,
        unit text NOT NULL,
        source_key text NOT NULL,
        source_title text NOT NULL,
        publisher text NOT NULL,
        licence text NOT NULL,
        official_url text NOT NULL,
        sha256 char(64) NOT NULL,
        PRIMARY KEY (release_id, ars, fiscal_year, indicator, source_key)
    )
    """,
    (
        "COMMENT ON TABLE published.finanzstatistik_indicator IS 'The released figures of the "
        "official finance statistics: the rows of `finanzstatistik.indicator` of one release "
        "of the dataset `finanzstatistik`, with what a reader needs to cite them. Joined with "
        "the budget and the population by the regional key and the year.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.ars IS "
        "'The regional key of the area.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.area_name IS "
        "'That area''s official name.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.fiscal_year IS "
        "'The year the figure is about.'"
    ),
    ("COMMENT ON COLUMN published.finanzstatistik_indicator.indicator IS 'The indicator''s code.'"),
    ("COMMENT ON COLUMN published.finanzstatistik_indicator.value IS 'The figure, in `unit`.'"),
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.unit IS "
        "'`EUR`, `EUR_per_resident` or `percent`.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.source_key IS "
        "'The source''s id as the instance declares it, `sh_core_budget_debt`.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.source_title IS "
        "'The publication''s title, for citing.'"
    ),
    "COMMENT ON COLUMN published.finanzstatistik_indicator.publisher IS 'Who publishes it.'",
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.licence IS "
        "'Its licence, as an SPDX id.'"
    ),
    (
        "COMMENT ON COLUMN published.finanzstatistik_indicator.official_url IS "
        "'The publisher''s own address of the file the figure was read from.'"
    ),
    "COMMENT ON COLUMN published.finanzstatistik_indicator.sha256 IS 'SHA-256 of that file.'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP TABLE IF EXISTS published.finanzstatistik_indicator",
    "DROP TABLE IF EXISTS finanzstatistik.indicator",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA finanzstatistik "
        "REVOKE SELECT ON TABLES FROM malenter_release"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA finanzstatistik "
        "REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA finanzstatistik "
        "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader"
    ),
    "DROP SCHEMA IF EXISTS finanzstatistik",
)


def upgrade() -> None:
    """Create the finanzstatistik schema, indicator tables and role grants."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the indicator tables, revoke default privileges and drop schema finanzstatistik."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
