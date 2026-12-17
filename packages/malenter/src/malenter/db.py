"""Database migration helpers built on Alembic.

Every function takes ``database_url`` as an explicit argument; environment
variables are read in :mod:`malenter.config` alone.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url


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
    command.upgrade(alembic_config(database_url), revision, sql=sql)


def downgrade(database_url: str, revision: str, *, sql: bool = False) -> None:
    """Downgrade the database schema to ``revision``.

    Args:
        database_url: PostgreSQL connection URL for the target database.
        revision: Target Alembic revision identifier (explicit; no default).
        sql: Emit DDL to stdout without connecting (Alembic offline mode).
    """
    command.downgrade(alembic_config(database_url), revision, sql=sql)


def current(database_url: str, *, verbose: bool = False) -> None:
    """Print the database's current Alembic revision to stdout.

    Args:
        database_url: PostgreSQL connection URL for the target database.
        verbose: Include revision metadata in the output.
    """
    command.current(alembic_config(database_url), verbose=verbose)
