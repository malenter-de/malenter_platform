"""Add malenter_owner role, bind default privileges to it, and restore ACLs on downgrade.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Named owner role for the four platform schemas and their default privileges
    # (NOLOGIN, safe against concurrent first migrations on the same cluster).
    """
    DO $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'malenter_owner') THEN
            BEGIN
                CREATE ROLE malenter_owner NOLOGIN;
            EXCEPTION
                WHEN duplicate_object OR unique_violation THEN
                    NULL;
            END;
        END IF;
    END
    $$
    """,
    # Ensure database-wide PUBLIC revocations and public USAGE grants are active
    # (making downgrade 0002 -> upgrade 0003 idempotent as well as base -> head).
    """
    DO $$
    DECLARE
        schema_name text;
    BEGIN
        FOR schema_name IN
            SELECT nspname
            FROM pg_namespace
            WHERE nspname NOT IN ('pg_catalog', 'information_schema')
              AND left(nspname, 3) <> 'pg_'
        LOOP
            EXECUTE 'REVOKE ALL ON SCHEMA ' || quote_ident(schema_name) || ' FROM PUBLIC';
        END LOOP;
        EXECUTE 'REVOKE TEMPORARY ON DATABASE ' || quote_ident(current_database()) || ' FROM PUBLIC';
    END
    $$
    """,
    "GRANT USAGE ON SCHEMA public TO malenter_owner, malenter_loader, malenter_release",
    # Transfer ownership of the four platform schemas, all tables (and their owned
    # serial sequences), and the current_load view to malenter_owner.
    "ALTER SCHEMA core OWNER TO malenter_owner",
    "ALTER SCHEMA haushalt OWNER TO malenter_owner",
    "ALTER SCHEMA intake OWNER TO malenter_owner",
    "ALTER SCHEMA published OWNER TO malenter_owner",
    "ALTER TABLE core.area OWNER TO malenter_owner",
    "ALTER TABLE core.dataset OWNER TO malenter_owner",
    "ALTER TABLE core.source OWNER TO malenter_owner",
    "ALTER TABLE core.document OWNER TO malenter_owner",
    "ALTER TABLE core.release OWNER TO malenter_owner",
    "ALTER TABLE haushalt.load OWNER TO malenter_owner",
    "ALTER TABLE haushalt.unit OWNER TO malenter_owner",
    "ALTER TABLE haushalt.plan_table OWNER TO malenter_owner",
    "ALTER TABLE haushalt.line OWNER TO malenter_owner",
    "ALTER TABLE haushalt.amount OWNER TO malenter_owner",
    "ALTER VIEW haushalt.current_load OWNER TO malenter_owner",
    "ALTER TABLE published.release OWNER TO malenter_owner",
    "ALTER TABLE published.haushalt_document OWNER TO malenter_owner",
    "ALTER TABLE published.haushalt_unit OWNER TO malenter_owner",
    "ALTER TABLE published.haushalt_amount OWNER TO malenter_owner",
    # Replace revision 0001's unscoped (CURRENT_USER) default privileges with
    # default privileges bound explicitly to malenter_owner.
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published REVOKE SELECT ON TABLES FROM malenter_api",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA intake REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA intake REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt REVOKE SELECT ON TABLES FROM malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA core REVOKE SELECT ON TABLES FROM malenter_loader, malenter_release",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA core GRANT SELECT ON TABLES TO malenter_loader, malenter_release",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA haushalt GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA haushalt GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA haushalt GRANT SELECT ON TABLES TO malenter_release",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA intake GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA intake GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA published GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_release",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA published GRANT USAGE, SELECT ON SEQUENCES TO malenter_release",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA published GRANT SELECT ON TABLES TO malenter_api",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    # Revoke malenter_owner default privileges before revision 0001 drops the schemas.
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA published REVOKE SELECT ON TABLES FROM malenter_api",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA published REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_release",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA published REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_release",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA intake REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA intake REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA haushalt REVOKE SELECT ON TABLES FROM malenter_release",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA haushalt REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA haushalt REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA core REVOKE SELECT ON TABLES FROM malenter_loader, malenter_release",
    # Restore revision 0001's CURRENT_USER default privileges (which 0001's downgrade revokes on downgrade base).
    "ALTER DEFAULT PRIVILEGES IN SCHEMA core GRANT SELECT ON TABLES TO malenter_loader, malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt GRANT SELECT ON TABLES TO malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA intake GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA intake GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published GRANT USAGE, SELECT ON SEQUENCES TO malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published GRANT SELECT ON TABLES TO malenter_api",
    # Return ownership of all platform schemas, tables and view to CURRENT_USER.
    """
    DO $$
    DECLARE
        owner_ident text := quote_ident(current_user);
    BEGIN
        EXECUTE 'ALTER TABLE published.haushalt_amount OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE published.haushalt_unit OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE published.haushalt_document OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE published.release OWNER TO ' || owner_ident;
        EXECUTE 'ALTER VIEW haushalt.current_load OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE haushalt.amount OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE haushalt.line OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE haushalt.plan_table OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE haushalt.unit OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE haushalt.load OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE core.release OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE core.document OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE core.source OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE core.dataset OWNER TO ' || owner_ident;
        EXECUTE 'ALTER TABLE core.area OWNER TO ' || owner_ident;
        EXECUTE 'ALTER SCHEMA published OWNER TO ' || owner_ident;
        EXECUTE 'ALTER SCHEMA intake OWNER TO ' || owner_ident;
        EXECUTE 'ALTER SCHEMA haushalt OWNER TO ' || owner_ident;
        EXECUTE 'ALTER SCHEMA core OWNER TO ' || owner_ident;
    END
    $$
    """,
    # Undo the database-wide privilege changes outside the four platform schemas so
    # retiring the platform from a database leaves no platform grants on public and
    # restores PostgreSQL's default PUBLIC access to public and TEMPORARY.
    "REVOKE USAGE ON SCHEMA public FROM malenter_owner, malenter_loader, malenter_release",
    "GRANT USAGE ON SCHEMA public TO PUBLIC",
    """
    DO $$
    BEGIN
        EXECUTE 'GRANT TEMPORARY ON DATABASE ' || quote_ident(current_database()) || ' TO PUBLIC';
    END
    $$
    """,
)


def upgrade() -> None:
    """Create malenter_owner, transfer platform ownership, and scope default privileges to it."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revoke malenter_owner default privileges, return ownership, and restore default public/TEMPORARY ACLs.

    Because revision 0001 is immutable, this downgrade is where PostgreSQL's
    default ``PUBLIC`` grants (``USAGE`` on ``public`` and ``TEMPORARY`` on the
    database) are restored — prior ACLs are not snapshotted and other schemas
    (such as ``topology`` or ``tiger``) are not touched. Stopping at revision
    ``0002`` after downgrading from ``0003`` therefore leaves ``PUBLIC`` (and
    ``malenter_api``) with ``USAGE`` on ``public`` and ``TEMPORARY`` until
    re-upgraded to ``0003``.
    """
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
