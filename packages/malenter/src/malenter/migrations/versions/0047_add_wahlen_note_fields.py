"""Add structured fact columns to ``wahlen.note`` and ``wahlen.reference_note``.

Adds nullable ``partner_area``, ``partner_number``, ``amount`` and ``contest``
columns so readers pass merged-district partners, ballot-vs-voter differences
and contest scopes as typed fields rather than sentences parsed by regex.
Backfills existing pre-0047 rows of ``merged_ballot_box``,
``ballots_voters_mismatch`` and ``municipality_level_mixed_postal`` from their
known pre-0047 message formats so an in-place upgrade keeps every existing
answer and comparison intact; reloading via ``just wahlen-load`` or
``just pipeline`` refreshes all other optional note fields as well.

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

# Historical pre-0047 message patterns used strictly once inside this migration
# to backfill rows stored before the structured columns existed. No colon (':')
# appears in any pattern so SQLAlchemy's text() parser never sees a bind token.
# Receiving district numbers allow separators (e.g. '002/1', '002-1') to match
# the structured partner_number field produced by current readers.
_FEDERAL_MERGED_PATTERN = (
    r"^Ballot box [^ ]+ \(code [^ ]+\) was counted in ([^ ]+) \(([0-9]{8,14})\)$"
)
_WAHLEN_SH_MERGED_PATTERN = (
    r"^Polling district [^ ]+ \([0-9]{8,14}\) was counted in ([^ ]+)( / ([0-9]{8,14}))?$"
)
_BALLOTS_AMOUNT_PATTERN = r"by ([+-][0-9]+)([^0-9]|$)"
_BALLOTS_CONTEST_PATTERN = r"\((first_vote|second_vote|single|question)\)[ ]*$"
_MIXED_POSTAL_CONTEST_PATTERN = r"(first_vote|second_vote|single|question)"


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

_BACKFILL_STATEMENTS: tuple[str, ...] = (
    (
        "UPDATE wahlen.note "
        "SET partner_number = parsed.m[1], partner_area = parsed.m[2] "
        "FROM ("
        f"SELECT id, regexp_match(btrim(message), '{_FEDERAL_MERGED_PATTERN}') AS m "
        "FROM wahlen.note WHERE code = 'merged_ballot_box' AND partner_number IS NULL"
        ") AS parsed "
        "WHERE wahlen.note.id = parsed.id AND parsed.m IS NOT NULL "
        "AND lower(parsed.m[1]) <> 'elsewhere'"
    ),
    (
        "UPDATE wahlen.note "
        "SET partner_number = CASE "
        "WHEN parsed.m[3] IS NULL AND parsed.m[1] ~ '^[0-9]{8,14}$' "
        "THEN wahlen.note.partner_number "
        "ELSE parsed.m[1] END, "
        "partner_area = COALESCE(wahlen.note.partner_area, CASE "
        "WHEN parsed.m[3] IS NOT NULL THEN parsed.m[3] "
        "WHEN parsed.m[1] ~ '^[0-9]{8,14}$' THEN parsed.m[1] "
        "ELSE NULL END) "
        "FROM ("
        f"SELECT id, regexp_match(btrim(message), '{_WAHLEN_SH_MERGED_PATTERN}') AS m "
        "FROM wahlen.note WHERE code = 'merged_ballot_box' "
        "AND partner_number IS NULL AND partner_area IS NULL"
        ") AS parsed "
        "WHERE wahlen.note.id = parsed.id AND parsed.m IS NOT NULL "
        "AND lower(parsed.m[1]) <> 'elsewhere'"
    ),
    *(
        stmt
        for table in ("wahlen.note", "wahlen.reference_note")
        for stmt in (
            (
                f"UPDATE {table} "
                "SET amount = COALESCE("
                "amount, "
                f"CAST((regexp_match(btrim(message), '{_BALLOTS_AMOUNT_PATTERN}'))[1] AS integer)"
                "), "
                "contest = COALESCE("
                "contest, "
                f"(regexp_match(btrim(message), '{_BALLOTS_CONTEST_PATTERN}'))[1]"
                ") "
                "WHERE code = 'ballots_voters_mismatch' "
                "AND (amount IS NULL OR contest IS NULL)"
            ),
            (
                f"UPDATE {table} "
                f"SET contest = (regexp_match(btrim(message), '{_MIXED_POSTAL_CONTEST_PATTERN}'))[1] "
                "WHERE code = 'municipality_level_mixed_postal' "
                "AND contest IS NULL "
                f"AND regexp_match(btrim(message), '{_MIXED_POSTAL_CONTEST_PATTERN}') IS NOT NULL"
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


UPGRADE_STATEMENTS: tuple[str, ...] = (
    *_DDL_STATEMENTS,
    *_BACKFILL_STATEMENTS,
    *_comment_statements(),
    "RESET ROLE",
)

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
    """Add and backfill structured note fact columns on ``wahlen.note`` and ``wahlen.reference_note``."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the structured note fact columns added in revision 0047."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
