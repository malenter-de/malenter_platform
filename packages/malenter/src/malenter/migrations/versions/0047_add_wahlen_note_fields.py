"""Add structured fact columns to ``wahlen.note`` and ``wahlen.reference_note``.

Adds nullable ``partner_area``, ``partner_number``, ``amount`` and ``contest``
columns so readers pass merged-district partners, ballot-vs-voter differences
and contest scopes as typed fields rather than sentences parsed by regex.
Existing rows without these fields keep ``NULL`` and stay readable.

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0047"
down_revision: str | Sequence[str] | None = "0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONTEST_KINDS_SQL = "'first_vote', 'second_vote', 'single', 'question'"

_TABLES: tuple[tuple[str, str], ...] = (
    ("wahlen.note", "ck_wahlen_note"),
    ("wahlen.reference_note", "ck_wahlen_ref_note"),
)

_DDL_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    *(
        stmt
        for table, prefix in _TABLES
        for stmt in (
            (
                f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS partner_area text "
                f"CONSTRAINT {prefix}_partner_area CHECK ("
                "partner_area IS NULL OR btrim(partner_area) <> '')"
            ),
            (
                f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS partner_number text "
                f"CONSTRAINT {prefix}_partner_number CHECK ("
                "partner_number IS NULL OR btrim(partner_number) <> '')"
            ),
            f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS amount integer",
            (
                f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS contest text "
                f"CONSTRAINT {prefix}_contest CHECK ("
                f"contest IS NULL OR contest IN ({_CONTEST_KINDS_SQL}))"
            ),
        )
    ),
)

_COMMENTS_BLOCK = """
note.partner_area :: Official area key of a single partner unit referenced by the note (for example the receiving area of a merged ballot box); null when not applicable or in rows written before migration 0047.
note.partner_number :: Unit number of a single partner unit referenced by the note (for example the receiving district of a merged ballot box); null when not applicable or in rows written before migration 0047.
note.amount :: Signed integer count or difference carried by the note (for example ballot-vs-voter difference or negative vote count); null when not applicable or in rows written before migration 0047.
note.contest :: Ballot contest affected by the note (`first_vote`, `second_vote`, `single`, `question`); null when file-wide, not applicable, or in rows written before migration 0047.
reference_note.partner_area :: Official area key of a single partner unit referenced by the note; null when not applicable or in rows written before migration 0047.
reference_note.partner_number :: Unit number of a single partner unit referenced by the note; null when not applicable or in rows written before migration 0047.
reference_note.amount :: Signed integer count or difference carried by the note (for example invalid + valid minus voters in `ballots_voters_mismatch`); null when not applicable or in rows written before migration 0047.
reference_note.contest :: Ballot contest affected by the note (`first_vote`, `second_vote`, `single`, `question`); null when file-wide, not applicable, or in rows written before migration 0047.
"""


def _comment_statements() -> tuple[str, ...]:
    out: list[str] = []
    for line in _COMMENTS_BLOCK.strip().splitlines():
        target, text = line.split(" :: ", 1)
        escaped = text.replace("'", "''").replace(":", r"\:")
        out.append(f"COMMENT ON COLUMN wahlen.{target} IS '{escaped}'")
    return tuple(out)


UPGRADE_STATEMENTS: tuple[str, ...] = (*_DDL_STATEMENTS, *_comment_statements(), "RESET ROLE")

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    *(
        stmt
        for table, prefix in reversed(_TABLES)
        for stmt in (
            f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {prefix}_contest",
            f"ALTER TABLE {table} DROP COLUMN IF EXISTS contest",
            f"ALTER TABLE {table} DROP COLUMN IF EXISTS amount",
            f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {prefix}_partner_number",
            f"ALTER TABLE {table} DROP COLUMN IF EXISTS partner_number",
            f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {prefix}_partner_area",
            f"ALTER TABLE {table} DROP COLUMN IF EXISTS partner_area",
        )
    ),
    "RESET ROLE",
)


def upgrade() -> None:
    """Add structured note fact columns to ``wahlen.note`` and ``wahlen.reference_note``."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the structured note fact columns added in revision 0047."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
