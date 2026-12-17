"""Alembic migration environment packaged inside ``malenter``."""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool

from malenter.db import ensure_platform_roles

config = context.config


def _database_url() -> str:
    url = config.attributes.get("database_url") or config.get_main_option("sqlalchemy.url")
    if not url or not isinstance(url, str):
        msg = "database_url must be provided via malenter.db.alembic_config"
        raise RuntimeError(msg)
    return url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode, emitting SQL without a live connection."""
    context.configure(
        url=_database_url(),
        target_metadata=None,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _is_upgrade_context() -> bool:
    """Return whether Alembic is executing an ``upgrade`` command."""
    migration_context = context.get_context()
    if migration_context.opts.get("dont_mutate"):
        return False
    fn = migration_context.opts.get("fn")
    return getattr(fn, "__name__", None) == "upgrade"


def run_migrations_online() -> None:
    """Run migrations in 'online' mode against a live PostgreSQL connection."""
    connectable = create_engine(_database_url(), poolclass=pool.NullPool)
    try:
        with connectable.connect() as connection:
            context.configure(connection=connection, target_metadata=None)
            if _is_upgrade_context():
                ensure_platform_roles(connection)
                connection.commit()
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
