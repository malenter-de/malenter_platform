"""Allow ``basis = 'unknown'`` on wahlen reference tables.

Printed higher-area summary tables whose report makes no statement on postal
voting carry ``basis = 'unknown'`` so they are stored faithfully and never
mistaken for a comparable ``all`` basis.

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0045"
down_revision: str | Sequence[str] | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_REF_BASES_SQL = "'all', 'ballot_box', 'postal'"
_NEW_REF_BASES_SQL = "'all', 'ballot_box', 'postal', 'unknown'"

_TABLES_AND_CONSTRAINTS: tuple[tuple[str, str], ...] = (
    ("wahlen.reference_turnout", "ck_wahlen_ref_turnout_basis"),
    ("wahlen.reference_vote", "ck_wahlen_ref_vote_basis"),
    ("published.wahlen_reference_turnout", "ck_pub_wahlen_ref_turnout_basis"),
    ("published.wahlen_reference", "ck_pub_wahlen_ref_basis"),
)

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    *(
        stmt
        for table, cname in _TABLES_AND_CONSTRAINTS
        for stmt in (
            f"ALTER TABLE {table} DROP CONSTRAINT {cname}",
            f"ALTER TABLE {table} ADD CONSTRAINT {cname} CHECK (basis IN ({_NEW_REF_BASES_SQL}))",
        )
    ),
    (
        "COMMENT ON TABLE wahlen.reference_turnout IS "
        "'Aggregated turnout counts per contest and counting basis "
        "(`all`, `ballot_box`, `postal`, `unknown`) for one loaded reference area.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    *(
        f"DELETE FROM {table} WHERE basis = 'unknown'"
        for table, _ in reversed(_TABLES_AND_CONSTRAINTS)
    ),
    *(
        stmt
        for table, cname in reversed(_TABLES_AND_CONSTRAINTS)
        for stmt in (
            f"ALTER TABLE {table} DROP CONSTRAINT {cname}",
            f"ALTER TABLE {table} ADD CONSTRAINT {cname} CHECK (basis IN ({_OLD_REF_BASES_SQL}))",
        )
    ),
    (
        "COMMENT ON TABLE wahlen.reference_turnout IS "
        "'Aggregated turnout counts per contest and counting basis "
        "(`all`, `ballot_box`, `postal`) for one loaded reference area.'"
    ),
    "RESET ROLE",
)


def upgrade() -> None:
    """Widen reference basis CHECK constraints to accept ``unknown``."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Narrow reference basis CHECK constraints back to all/ballot_box/postal."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
