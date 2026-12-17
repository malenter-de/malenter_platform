"""Add bevoelkerung schema, population tables and role privileges.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Create the domain schema, lock out PUBLIC, assign ownership to malenter_owner,
    # grant schema USAGE and bind default privileges to malenter_owner before creating
    # tables so both current and future tables inherit the exact role grants.
    "CREATE SCHEMA bevoelkerung",
    "REVOKE ALL ON SCHEMA bevoelkerung FROM PUBLIC",
    "ALTER SCHEMA bevoelkerung OWNER TO malenter_owner",
    "GRANT USAGE ON SCHEMA bevoelkerung TO malenter_loader",
    "GRANT USAGE ON SCHEMA bevoelkerung TO malenter_release",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA bevoelkerung "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA bevoelkerung "
        "GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA bevoelkerung "
        "GRANT SELECT ON TABLES TO malenter_release"
    ),
    # Create tables under malenter_owner so they are owned by it and inherit
    # its default privileges in both bevoelkerung and published.
    "SET LOCAL ROLE malenter_owner",
    # bevoelkerung.population
    """
    CREATE TABLE bevoelkerung.population (
        id serial NOT NULL,
        area_id integer NOT NULL REFERENCES core.area (id),
        reference_date date NOT NULL,
        residents integer NOT NULL,
        male integer,
        female integer,
        basis text,
        document_id integer NOT NULL REFERENCES core.document (id),
        loaded_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (id),
        UNIQUE (area_id, reference_date)
    )
    """,
    (
        "COMMENT ON TABLE bevoelkerung.population IS 'The residents of an area on a reference "
        "date, as the official statistics publish them. One row per area and date; a later "
        "edition of the statistics for the same date replaces the row and names its own document. "
        "Loaded by the package `bevoelkerung` from a file of the source the instance declares.'"
    ),
    "COMMENT ON COLUMN bevoelkerung.population.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN bevoelkerung.population.area_id IS 'The area counted.'",
    (
        "COMMENT ON COLUMN bevoelkerung.population.reference_date IS "
        "'The day the figure is of, `2025-12-31`.'"
    ),
    "COMMENT ON COLUMN bevoelkerung.population.residents IS 'Residents in total.'",
    ("COMMENT ON COLUMN bevoelkerung.population.male IS 'Of them male, where the source says.'"),
    (
        "COMMENT ON COLUMN bevoelkerung.population.female IS "
        "'Of them female, where the source says.'"
    ),
    (
        "COMMENT ON COLUMN bevoelkerung.population.basis IS 'The census the figure is continued "
        "from, as the source states it (`Zensus 2011`, `Zensus 2022`); figures on different "
        "censuses are not one series.'"
    ),
    ("COMMENT ON COLUMN bevoelkerung.population.document_id IS 'The file the row was read from.'"),
    "COMMENT ON COLUMN bevoelkerung.population.loaded_at IS 'When the row was written.'",
    # published.bevoelkerung_population
    """
    CREATE TABLE published.bevoelkerung_population (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        area_name text NOT NULL,
        reference_date date NOT NULL,
        residents integer NOT NULL,
        male integer,
        female integer,
        basis text,
        official_url text NOT NULL,
        sha256 char(64) NOT NULL,
        PRIMARY KEY (release_id, ars, reference_date)
    )
    """,
    (
        "COMMENT ON TABLE published.bevoelkerung_population IS 'The released residents of an area "
        "per reference date: the rows of `bevoelkerung.population` of one release of the dataset "
        "`bevoelkerung`, with what a reader needs to cite them. Whoever wants a figure per "
        "resident reads this table and the budget''s and joins them by the regional key and the "
        "date.'"
    ),
    (
        "COMMENT ON COLUMN published.bevoelkerung_population.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.bevoelkerung_population.ars IS "
        "'The regional key of the area counted.'"
    ),
    (
        "COMMENT ON COLUMN published.bevoelkerung_population.area_name IS "
        "'That area''s official name.'"
    ),
    (
        "COMMENT ON COLUMN published.bevoelkerung_population.reference_date IS "
        "'The day the figure is of.'"
    ),
    "COMMENT ON COLUMN published.bevoelkerung_population.residents IS 'Residents in total.'",
    (
        "COMMENT ON COLUMN published.bevoelkerung_population.male IS "
        "'Of them male, where the source says.'"
    ),
    (
        "COMMENT ON COLUMN published.bevoelkerung_population.female IS "
        "'Of them female, where the source says.'"
    ),
    (
        "COMMENT ON COLUMN published.bevoelkerung_population.basis IS "
        "'The census the figure is continued from, as the source states it.'"
    ),
    (
        "COMMENT ON COLUMN published.bevoelkerung_population.official_url IS "
        "'The publisher''s own address of the file the figure was read from.'"
    ),
    "COMMENT ON COLUMN published.bevoelkerung_population.sha256 IS 'SHA-256 of that file.'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP TABLE IF EXISTS published.bevoelkerung_population",
    "DROP TABLE IF EXISTS bevoelkerung.population",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA bevoelkerung "
        "REVOKE SELECT ON TABLES FROM malenter_release"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA bevoelkerung "
        "REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA bevoelkerung "
        "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader"
    ),
    "DROP SCHEMA IF EXISTS bevoelkerung",
)


def upgrade() -> None:
    """Create the bevoelkerung schema, population tables and role grants."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the population tables, revoke default privileges and drop schema bevoelkerung."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
