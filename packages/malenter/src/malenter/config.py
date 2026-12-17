"""Runtime configuration read from the process environment.

This is the only module in ``malenter`` that reads ``os.environ``; every other
function takes the resolved values as explicit arguments.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

DATABASE_URL_ENV = "MALENTER_DATABASE_URL"


class ConfigError(ValueError):
    """Raised when a required configuration variable is missing or blank."""


@dataclass(frozen=True)
class Settings:
    """Validated runtime settings for the core package."""

    database_url: str


def database_url(environ: Mapping[str, str] | None = None) -> str:
    """Return the database URL from ``MALENTER_DATABASE_URL``.

    Args:
        environ: Mapping to read from; defaults to ``os.environ``.

    Returns:
        The non-empty database URL string.

    Raises:
        ConfigError: If ``MALENTER_DATABASE_URL`` is unset or blank.
    """
    source = os.environ if environ is None else environ
    value = source.get(DATABASE_URL_ENV, "").strip()
    if not value:
        msg = (
            f"{DATABASE_URL_ENV} is not set; provide a PostgreSQL connection URL "
            "(for example postgresql+psycopg://user:password@127.0.0.1:5433/malenter)."
        )
        raise ConfigError(msg)
    return value


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read and validate all settings from the environment.

    Args:
        environ: Mapping to read from; defaults to ``os.environ``.

    Returns:
        A frozen ``Settings`` instance.
    """
    return Settings(database_url=database_url(environ))
