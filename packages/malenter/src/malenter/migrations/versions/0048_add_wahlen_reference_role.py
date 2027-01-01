"""Allow ``role = 'reference'`` on ``wahlen.load`` and ``published.wahlen_source``.

Reference-only sources (such as national final-result archives supplying or
cross-checking country totals without municipal polling districts) carry
``role = 'reference'`` alongside ``primary`` and ``second_source``.

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0048"
down_revision: str | Sequence[str] | None = "0047"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_ROLES_SQL = "'primary', 'second_source'"
_NEW_ROLES_SQL = "'primary', 'second_source', 'reference'"

_TABLES_AND_CONSTRAINTS: tuple[tuple[str, str], ...] = (
    ("wahlen.load", "ck_wahlen_load_role"),
    ("published.wahlen_source", "ck_pub_wahlen_source_role"),
)

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    *(
        stmt
        for table, cname in _TABLES_AND_CONSTRAINTS
        for stmt in (
            f"ALTER TABLE {table} DROP CONSTRAINT {cname}",
            f"ALTER TABLE {table} ADD CONSTRAINT {cname} CHECK (role IN ({_NEW_ROLES_SQL}))",
        )
    ),
    (
        "COMMENT ON COLUMN wahlen.load.role IS "
        "'Whether its figures are released (`primary`), serve as a municipal second "
        "source (`second_source`), or supply or cross-check a larger reference area (`reference`).'"
    ),
    (
        "COMMENT ON TABLE published.wahlen_source IS "
        "'One official election file read into this release (primary, independent second "
        "source, or larger-area reference table), with publisher, address, SHA-256, "
        "retrieval date, licence and channel.'"
    ),
    (
        "COMMENT ON COLUMN published.wahlen_source.role IS "
        "'Whether this file supplied the released figures (`primary`), served as a "
        "second-source check (`second_source`), or supplied or cross-checked a larger "
        "reference area (`reference`).'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    (
        "DELETE FROM published.wahlen_check c USING published.wahlen_source s "
        "WHERE s.role = 'reference' AND s.release_id = c.release_id AND s.ars = c.ars "
        "AND s.election_slug = c.election_slug AND s.source_id = c.source_id"
    ),
    "DELETE FROM published.wahlen_source WHERE role = 'reference'",
    (
        "DELETE FROM wahlen.check "
        "WHERE load_id IN (SELECT id FROM wahlen.load WHERE role = 'reference')"
    ),
    "DELETE FROM wahlen.load WHERE role = 'reference'",
    *(
        stmt
        for table, cname in reversed(_TABLES_AND_CONSTRAINTS)
        for stmt in (
            f"ALTER TABLE {table} DROP CONSTRAINT {cname}",
            f"ALTER TABLE {table} ADD CONSTRAINT {cname} CHECK (role IN ({_OLD_ROLES_SQL}))",
        )
    ),
    (
        "COMMENT ON COLUMN wahlen.load.role IS "
        "'Whether its figures are released or serve to check the released ones.'"
    ),
    (
        "COMMENT ON TABLE published.wahlen_source IS "
        "'One official election file read into this release (primary or independent "
        "second source), with publisher, address, SHA-256, retrieval date, licence and channel.'"
    ),
    (
        "COMMENT ON COLUMN published.wahlen_source.role IS "
        "'Whether this file supplied the released figures or served as a second-source check.'"
    ),
    "RESET ROLE",
)


def upgrade() -> None:
    """Allow ``role = 'reference'`` on wahlen load and published source tables."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Restore ``role IN ('primary', 'second_source')`` on wahlen load and source tables."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
