"""Shared fixtures for ``malenter`` unit and system tests."""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from sqlalchemy.engine import make_url

from malenter.config import DATABASE_URL_ENV
from malenter.db import psycopg_url

SPEC_TABLES_DIR = Path(__file__).resolve().parents[3] / "spec" / "tables"
TEST_DATABASE_URL_ENV = "MALENTER_TEST_DATABASE_URL"


@pytest.fixture
def spec_tables_dir() -> Path:
    """Return the path to ``spec/tables`` at the repository root."""
    assert SPEC_TABLES_DIR.is_dir(), f"Expected spec directory at {SPEC_TABLES_DIR}"
    return SPEC_TABLES_DIR


def _throwaway_database() -> Iterator[str]:
    """Create a throwaway PostgreSQL database for one test and drop it afterwards."""
    admin_url = os.environ.get(TEST_DATABASE_URL_ENV, "").strip()
    if not admin_url:
        pytest.skip(f"{TEST_DATABASE_URL_ENV} is not set")

    parsed = make_url(psycopg_url(admin_url))
    db_name = f"malenter_test_{secrets.token_hex(8)}"
    admin_conninfo = parsed.render_as_string(hide_password=False)
    test_conninfo = parsed.set(database=db_name).render_as_string(hide_password=False)

    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))

    try:
        yield test_conninfo
    finally:
        with psycopg.connect(admin_conninfo, autocommit=True) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(db_name))
            )


@pytest.fixture
def database_url() -> Iterator[str]:
    """Create a throwaway PostgreSQL database for one test and drop it afterwards.

    Reads ``MALENTER_TEST_DATABASE_URL`` (superuser connection URL). Skips the
    test when the variable is unset or blank.
    """
    yield from _throwaway_database()


@pytest.fixture
def second_database_url() -> Iterator[str]:
    """Create a second throwaway PostgreSQL database on the same test cluster."""
    yield from _throwaway_database()


@pytest.fixture
def cli_database_env(database_url: str) -> dict[str, str]:
    """Return a subprocess environment with ``MALENTER_DATABASE_URL`` set."""
    env = dict(os.environ)
    env[DATABASE_URL_ENV] = database_url
    return env
