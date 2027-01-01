"""Add nullable ``kind`` to ``published.wahlen_election_note`` and fix ``wahlen.load`` comments.

Revision ID: 0050
Revises: 0049
Create Date: 2027-01-01

Adds the trailing nullable column ``kind`` to ``published.wahlen_election_note``
with a CHECK constraint restricting non-null values to the closed list
``('reading', 'valid_votes_summed', 'provenance')`` so earlier releases keep
``NULL`` while new releases write every note's kind. Also updates the column
comments of ``wahlen.load.source_title`` and ``wahlen.load.official_url`` to
reflect declarations in the shared source catalogue as well as an instance's
``elections/sources.toml``.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0050"
down_revision: str | Sequence[str] | None = "0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOTE_KIND_COMMENT = (
    "Kind of note matching `ElectionDetail.notes[].kind` "
    "(`reading`, `valid_votes_summed`, `provenance`); "
    "null in database rows written before migration `0050`."
)
_LOAD_TITLE_COMMENT_0050 = (
    "Document title declared in the shared source catalogue or this "
    "municipality''s `elections/sources.toml` for this load."
)
_LOAD_URL_COMMENT_0050 = (
    "Official publisher URL declared in the shared source catalogue or this "
    "municipality''s `elections/sources.toml` for this load."
)
_LOAD_TITLE_COMMENT_0049 = (
    "Document title declared by this municipality in `elections/sources.toml` for this load."
)
_LOAD_URL_COMMENT_0049 = "Official publisher URL declared by this municipality in `elections/sources.toml` for this load."

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.wahlen_election_note ADD COLUMN IF NOT EXISTS kind text",
    (
        "ALTER TABLE published.wahlen_election_note "
        "ADD CONSTRAINT ck_pub_wahlen_enote_kind "
        "CHECK (kind IS NULL OR kind IN ('reading', 'valid_votes_summed', 'provenance'))"
    ),
    f"COMMENT ON COLUMN published.wahlen_election_note.kind IS '{_NOTE_KIND_COMMENT}'",
    f"COMMENT ON COLUMN wahlen.load.source_title IS '{_LOAD_TITLE_COMMENT_0050}'",
    f"COMMENT ON COLUMN wahlen.load.official_url IS '{_LOAD_URL_COMMENT_0050}'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.wahlen_election_note DROP CONSTRAINT IF EXISTS ck_pub_wahlen_enote_kind",
    "ALTER TABLE published.wahlen_election_note DROP COLUMN IF EXISTS kind",
    f"COMMENT ON COLUMN wahlen.load.source_title IS '{_LOAD_TITLE_COMMENT_0049}'",
    f"COMMENT ON COLUMN wahlen.load.official_url IS '{_LOAD_URL_COMMENT_0049}'",
    "RESET ROLE",
)


def upgrade() -> None:
    """Add ``published.wahlen_election_note.kind`` and update ``wahlen.load`` comments."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop ``published.wahlen_election_note.kind`` and restore 0049 ``wahlen.load`` comments."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
