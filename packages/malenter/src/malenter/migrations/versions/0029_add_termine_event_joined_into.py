"""Add termine.event.joined_into and align event/event_record/place comments.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0029"
down_revision: str | Sequence[str] | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE termine.event ADD COLUMN joined_into integer REFERENCES termine.event (id)",
    (
        "ALTER TABLE termine.event "
        "ADD CONSTRAINT ck_termine_event_joined_into_not_self "
        "CHECK (joined_into IS NULL OR joined_into <> id)"
    ),
    (
        "CREATE INDEX ix_termine_event_joined_into "
        "ON termine.event (joined_into) WHERE joined_into IS NOT NULL"
    ),
    (
        "COMMENT ON TABLE termine.event IS "
        "'One event as a single source describes it (or from an accepted proposal). "
        "When two sources report the same event, each keeps its own row and the "
        "subordinate row references the shown event via `joined_into`.'"
    ),
    (
        "COMMENT ON COLUMN termine.event.joined_into IS "
        "'Event shown in this event''s place when two sources report the same event; "
        "null for a shown event. Never references itself or an event that is itself joined.'"
    ),
    (
        "COMMENT ON TABLE termine.event_record IS "
        "'Which records of the event''s own source stand behind it "
        "(for example master and moved-date override records).'"
    ),
    (
        "COMMENT ON COLUMN termine.event_record.leads IS "
        "'True for the one record of the event''s source whose values populate the event.'"
    ),
    (
        "COMMENT ON COLUMN termine.event_record.matched_by IS "
        "'How this record was linked to its event within one source: `founder` "
        "(the record that founded the event), `rule` (linked by a rule within the source), "
        "`person` (linked in the console).'"
    ),
    (
        "COMMENT ON COLUMN termine.place.area_id IS "
        "'The village or part of town; null for a place outside the municipality or "
        "whose village is not established yet.'"
    ),
    "ALTER TABLE termine.place ADD COLUMN declared boolean NOT NULL DEFAULT true",
    (
        "COMMENT ON COLUMN termine.place.declared IS "
        "'True while this place is declared in the instance''s `places.toml`; "
        "false once removed from the file so lookups ignore the kept row.'"
    ),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP INDEX IF EXISTS termine.ix_termine_event_joined_into",
    "ALTER TABLE termine.event DROP CONSTRAINT IF EXISTS ck_termine_event_joined_into_not_self",
    "ALTER TABLE termine.event DROP COLUMN IF EXISTS joined_into",
    "ALTER TABLE termine.place DROP COLUMN IF EXISTS declared",
    (
        "COMMENT ON TABLE termine.event IS "
        "'One event as the calendar shows it: made from one or more records of "
        "sources, or from an accepted proposal.'"
    ),
    (
        "COMMENT ON TABLE termine.event_record IS "
        "'Which records of which sources stand behind an event.'"
    ),
    (
        "COMMENT ON COLUMN termine.event_record.leads IS "
        "'True for the one record whose values are shown.'"
    ),
    (
        "COMMENT ON COLUMN termine.event_record.matched_by IS "
        "'`founder`: the event was made from it. `rule`: same start, same place, "
        "same normalised title. `person`: joined in the console.'"
    ),
    (
        "COMMENT ON COLUMN termine.place.area_id IS "
        "'The village or part of town; null for a place outside the municipality.'"
    ),
    "RESET ROLE",
)


def upgrade() -> None:
    """Add termine.event.joined_into, self-join check, index and updated comments."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Remove termine.event.joined_into and restore revision 0028 comments."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
