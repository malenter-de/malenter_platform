"""Grant malenter_loader INSERT on core.area and USAGE, SELECT on its sequence.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "GRANT INSERT ON TABLE core.area TO malenter_loader",
    "GRANT USAGE, SELECT ON SEQUENCE core.area_id_seq TO malenter_loader",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "REVOKE USAGE, SELECT ON SEQUENCE core.area_id_seq FROM malenter_loader",
    "REVOKE INSERT ON TABLE core.area FROM malenter_loader",
)


def upgrade() -> None:
    """Allow malenter_loader to seed missing rows in core.area."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revoke malenter_loader write rights on core.area and its sequence."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
