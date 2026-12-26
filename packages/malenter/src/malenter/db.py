"""Database migration helpers built on Alembic.

Every function takes ``database_url`` as an explicit argument; environment
variables are read in :mod:`malenter.config` alone.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from alembic.config import Config
    from sqlalchemy.engine import Connection

PLATFORM_ROLES: tuple[str, ...] = (
    "malenter_owner",
    "malenter_loader",
    "malenter_release",
    "malenter_api",
)


def role_creation_sql(role: str) -> str:
    """Return a race-safe PostgreSQL statement creating one ``NOLOGIN`` platform role.

    Catches both ``duplicate_object`` (the role was already committed) and
    ``unique_violation`` (a concurrent migration inserted the same role into
    ``pg_authid`` and committed first).

    Args:
        role: One of :data:`PLATFORM_ROLES`.

    Returns:
        A PostgreSQL ``DO`` block creating the role if absent.

    Raises:
        ValueError: If ``role`` is not in :data:`PLATFORM_ROLES`.
    """
    if role not in PLATFORM_ROLES:
        msg = f"Unknown platform role: {role!r}"
        raise ValueError(msg)
    return (
        "DO $$\n"
        "BEGIN\n"
        f"    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN\n"
        "        BEGIN\n"
        f"            CREATE ROLE {role} NOLOGIN;\n"
        "        EXCEPTION\n"
        "            WHEN duplicate_object OR unique_violation THEN\n"
        "                NULL;\n"
        "        END;\n"
        "    END IF;\n"
        "END\n"
        "$$"
    )


def ensure_platform_roles(connection: Connection) -> None:
    """Create missing cluster-wide platform roles safely on ``connection``.

    Intended to be called and committed before revision ``0001`` runs so two
    first migrations on one PostgreSQL cluster never collide on
    ``pg_authid_rolname_index``.

    Args:
        connection: Open SQLAlchemy connection to the target PostgreSQL cluster.
    """
    from sqlalchemy import text

    for role in PLATFORM_ROLES:
        connection.execute(text(role_creation_sql(role)))


def migrations_dir() -> Path:
    """Return the directory holding the packaged Alembic migration scripts."""
    return Path(__file__).resolve().parent / "migrations"


def sqlalchemy_url(database_url: str) -> str:
    """Normalise a PostgreSQL URL to use the psycopg v3 SQLAlchemy dialect.

    Args:
        database_url: A PostgreSQL connection URL (``postgresql://``,
            ``postgres://``, or ``postgresql+psycopg://``).

    Returns:
        A SQLAlchemy URL string with the ``postgresql+psycopg`` driver when a
        plain PostgreSQL scheme was given, otherwise unchanged.
    """
    from sqlalchemy.engine import make_url

    url = make_url(database_url)
    if url.drivername in {"postgresql", "postgres"}:
        url = url.set(drivername="postgresql+psycopg")
    return url.render_as_string(hide_password=False)


def psycopg_url(database_url: str) -> str:
    """Normalise a PostgreSQL URL for direct ``psycopg.connect()`` calls.

    Args:
        database_url: A PostgreSQL connection URL (``postgresql://``,
            ``postgres://``, or ``postgresql+psycopg://``).

    Returns:
        A libpq-compatible ``postgresql://`` URL string.
    """
    from sqlalchemy.engine import make_url

    url = make_url(database_url)
    if url.drivername in {"postgresql+psycopg", "postgres"}:
        url = url.set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


def alembic_config(database_url: str) -> Config:
    """Build an Alembic configuration pointing at the packaged migrations.

    Runs without an ``alembic.ini`` file at the repository root. The database
    URL is passed through ``Config.attributes`` so passwords containing ``%``
    never go through ``ConfigParser`` interpolation.

    Args:
        database_url: PostgreSQL connection URL for the target database.

    Returns:
        A configured :class:`alembic.config.Config` instance.
    """
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(migrations_dir()))
    cfg.attributes["database_url"] = sqlalchemy_url(database_url)
    return cfg


def upgrade(database_url: str, revision: str = "head", *, sql: bool = False) -> None:
    """Upgrade the database schema to ``revision``.

    Args:
        database_url: PostgreSQL connection URL for the target database.
        revision: Target Alembic revision identifier (default ``"head"``).
        sql: Emit DDL to stdout without connecting (Alembic offline mode).
    """
    from alembic import command

    command.upgrade(alembic_config(database_url), revision, sql=sql)


def downgrade(database_url: str, revision: str, *, sql: bool = False) -> None:
    """Downgrade the database schema to ``revision``.

    Args:
        database_url: PostgreSQL connection URL for the target database.
        revision: Target Alembic revision identifier (explicit; no default).
        sql: Emit DDL to stdout without connecting (Alembic offline mode).
    """
    from alembic import command

    command.downgrade(alembic_config(database_url), revision, sql=sql)


def current(database_url: str, *, verbose: bool = False) -> None:
    """Print the database's current Alembic revision to stdout.

    Args:
        database_url: PostgreSQL connection URL for the target database.
        verbose: Include revision metadata in the output.
    """
    from alembic import command

    command.current(alembic_config(database_url), verbose=verbose)
