"""Pure shared exception types owned by :mod:`malenter`.

Kept free of database or I/O imports so pure domain modules in application
packages can subclass or raise :class:`LoadError` without pulling in
``psycopg`` or :mod:`malenter.load`.
"""

from __future__ import annotations


class LoadError(ValueError):
    """Raised when a dataset file or its metadata cannot be loaded validly."""


__all__ = ["LoadError"]
