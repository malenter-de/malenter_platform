"""Connection state helper shared by :mod:`termine._round_helpers` and :mod:`termine._round_changes`."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.pq import TransactionStatus

__all__ = ["ensure_idle_connection"]


def ensure_idle_connection(conn: psycopg.Connection[Any]) -> None:
    """Close any open read-only psycopg transaction so the connection is IDLE."""
    conn_info = getattr(conn, "info", None)
    if conn_info is not None and conn_info.transaction_status != TransactionStatus.IDLE:
        conn.rollback()
