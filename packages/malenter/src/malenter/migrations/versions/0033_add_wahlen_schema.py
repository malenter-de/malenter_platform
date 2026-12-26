"""Add wahlen schema, internal election tables, constraints and narrow role grants.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0033"
down_revision: str | Sequence[str] | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DDL_STATEMENTS: tuple[str, ...] = (
    # Create schema, lock out PUBLIC, assign ownership to malenter_owner, grant
    # schema USAGE and bind default privileges to malenter_owner before tables.
    "CREATE SCHEMA wahlen",
    "REVOKE ALL ON SCHEMA wahlen FROM PUBLIC",
    "ALTER SCHEMA wahlen OWNER TO malenter_owner",
    "GRANT USAGE ON SCHEMA wahlen TO malenter_loader",
    "GRANT USAGE ON SCHEMA wahlen TO malenter_release",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA wahlen "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA wahlen "
        "GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA wahlen "
        "GRANT SELECT ON TABLES TO malenter_release"
    ),
    "SET LOCAL ROLE malenter_owner",
    """
    CREATE TABLE wahlen.election (
        id serial NOT NULL,
        slug text NOT NULL,
        kind text NOT NULL CONSTRAINT ck_wahlen_election_kind CHECK (
            kind IN (
                'federal', 'european', 'state', 'district_council',
                'municipal_council', 'mayor', 'district_administrator',
                'state_referendum', 'municipal_referendum'
            )
        ),
        election_date date NOT NULL,
        round smallint NOT NULL CONSTRAINT ck_wahlen_election_round CHECK (round IN (1, 2)),
        area_id integer NOT NULL REFERENCES core.area (id),
        title text NOT NULL,
        title_en text NOT NULL,
        note_de text,
        note_en text,
        coverage text NOT NULL CONSTRAINT ck_wahlen_election_coverage CHECK (
            coverage IN ('districts', 'municipality', 'seats_only', 'share_only', 'none')
        ),
        runs_after_id integer REFERENCES wahlen.election (id),
        PRIMARY KEY (id),
        UNIQUE (slug, area_id),
        UNIQUE (kind, election_date, round, area_id),
        CONSTRAINT ck_wahlen_election_note_pair CHECK (
            (note_de IS NULL AND note_en IS NULL)
            OR (
                note_de IS NOT NULL AND btrim(note_de) <> ''
                AND note_en IS NOT NULL AND btrim(note_en) <> ''
            )
        ),
        CONSTRAINT ck_wahlen_election_runs_after_not_self CHECK (
            runs_after_id IS NULL OR runs_after_id <> id
        )
    )
    """,
    """
    CREATE TABLE wahlen.party (
        key text NOT NULL,
        name text NOT NULL,
        short_name text NOT NULL,
        kind text NOT NULL CONSTRAINT ck_wahlen_party_kind CHECK (
            kind IN ('party', 'voter_group')
        ),
        successor_of text REFERENCES wahlen.party (key),
        evidence text NOT NULL,
        PRIMARY KEY (key),
        CONSTRAINT ck_wahlen_party_successor_not_self CHECK (
            successor_of IS NULL OR successor_of <> key
        )
    )
    """,
    """
    CREATE TABLE wahlen.load (
        id serial NOT NULL,
        election_id integer NOT NULL REFERENCES wahlen.election (id),
        document_id integer NOT NULL REFERENCES core.document (id),
        source_key text NOT NULL,
        version integer NOT NULL CONSTRAINT ck_wahlen_load_version CHECK (version >= 1),
        reader text NOT NULL,
        role text NOT NULL CONSTRAINT ck_wahlen_load_role CHECK (
            role IN ('primary', 'second_source')
        ),
        result_status text NOT NULL CONSTRAINT ck_wahlen_load_result_status CHECK (
            result_status IN ('preliminary', 'final', 'corrected', 'unstated')
        ),
        channel text NOT NULL CONSTRAINT ck_wahlen_load_channel CHECK (
            channel IN ('official', 'archived', 'mirror', 'transcribed')
        ),
        licence text,
        is_current boolean NOT NULL,
        loaded_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (id),
        UNIQUE (election_id, document_id, version)
    )
    """,
    (
        "CREATE UNIQUE INDEX uq_wahlen_load_current_primary "
        "ON wahlen.load (election_id) WHERE role = 'primary' AND is_current"
    ),
    (
        "CREATE UNIQUE INDEX uq_wahlen_load_current_source "
        "ON wahlen.load (election_id, source_key) WHERE is_current"
    ),
    """
    CREATE TABLE wahlen.note (
        id serial NOT NULL,
        load_id integer NOT NULL REFERENCES wahlen.load (id),
        position integer NOT NULL CONSTRAINT ck_wahlen_note_position CHECK (position >= 1),
        code text NOT NULL,
        message text NOT NULL,
        source_ref text,
        PRIMARY KEY (id),
        UNIQUE (load_id, position)
    )
    """,
    """
    CREATE TABLE wahlen.contest (
        id serial NOT NULL,
        load_id integer NOT NULL REFERENCES wahlen.load (id),
        kind text NOT NULL CONSTRAINT ck_wahlen_contest_kind CHECK (
            kind IN ('first_vote', 'second_vote', 'single', 'question')
        ),
        position smallint NOT NULL CONSTRAINT ck_wahlen_contest_position CHECK (position >= 1),
        votes_per_voter smallint CONSTRAINT ck_wahlen_contest_votes_per_voter CHECK (
            votes_per_voter IS NULL OR votes_per_voter >= 1
        ),
        question text,
        leads boolean NOT NULL,
        regular_seats smallint CONSTRAINT ck_wahlen_contest_regular_seats CHECK (
            regular_seats IS NULL OR regular_seats >= 0
        ),
        awarded_seats smallint CONSTRAINT ck_wahlen_contest_awarded_seats CHECK (
            awarded_seats IS NULL OR awarded_seats >= 0
        ),
        PRIMARY KEY (id),
        UNIQUE (load_id, kind, position)
    )
    """,
    "CREATE UNIQUE INDEX uq_wahlen_contest_leads ON wahlen.contest (load_id) WHERE leads",
    """
    CREATE TABLE wahlen.option (
        id serial NOT NULL,
        contest_id integer NOT NULL REFERENCES wahlen.contest (id),
        position smallint NOT NULL CONSTRAINT ck_wahlen_option_position CHECK (position >= 1),
        kind text NOT NULL CONSTRAINT ck_wahlen_option_kind CHECK (
            kind IN ('list', 'candidate', 'answer', 'group')
        ),
        printed_name text NOT NULL,
        printed_short text,
        source_column text NOT NULL,
        party_key text REFERENCES wahlen.party (key),
        PRIMARY KEY (id),
        UNIQUE (contest_id, position)
    )
    """,
    """
    CREATE TABLE wahlen.unit (
        id serial NOT NULL,
        load_id integer NOT NULL REFERENCES wahlen.load (id),
        area_id integer NOT NULL REFERENCES core.area (id),
        position integer NOT NULL CONSTRAINT ck_wahlen_unit_position CHECK (position >= 1),
        is_printed_total boolean NOT NULL,
        area_key text NOT NULL,
        kind text NOT NULL CONSTRAINT ck_wahlen_unit_kind CHECK (
            kind IN ('ballot_box', 'postal', 'total')
        ),
        postal_mode text CONSTRAINT ck_wahlen_unit_postal_mode CHECK (
            postal_mode IS NULL OR postal_mode IN ('included', 'separate', 'excluded')
        ),
        election_kind text CONSTRAINT ck_wahlen_unit_election_kind CHECK (
            election_kind IS NULL OR election_kind IN (
                'federal', 'european', 'state', 'district_council',
                'municipal_council', 'mayor', 'district_administrator',
                'state_referendum', 'municipal_referendum'
            )
        ),
        number text NOT NULL,
        printed_name text,
        source_ref text NOT NULL,
        PRIMARY KEY (id),
        UNIQUE (load_id, position),
        UNIQUE (load_id, is_printed_total, source_ref),
        CONSTRAINT ck_wahlen_unit_kind_postal_mode CHECK (
            (kind = 'ballot_box' AND (postal_mode IS NULL OR postal_mode IN ('included', 'separate')))
            OR (kind = 'postal' AND postal_mode IS NULL)
            OR (kind = 'total' AND (postal_mode IS NULL OR postal_mode IN ('included', 'excluded')))
        )
    )
    """,
    """
    CREATE TABLE wahlen.turnout (
        unit_id integer NOT NULL REFERENCES wahlen.unit (id),
        contest_id integer NOT NULL REFERENCES wahlen.contest (id),
        entitled integer,
        entitled_without_card integer,
        entitled_with_card integer,
        entitled_added integer,
        voters integer,
        voters_without_card integer,
        voters_with_card integer,
        voters_ballot_box_with_card integer,
        voters_postal integer,
        invalid integer,
        valid integer,
        PRIMARY KEY (unit_id, contest_id),
        CONSTRAINT ck_wahlen_turnout_non_negative CHECK (
            (entitled IS NULL OR entitled >= 0)
            AND (entitled_without_card IS NULL OR entitled_without_card >= 0)
            AND (entitled_with_card IS NULL OR entitled_with_card >= 0)
            AND (entitled_added IS NULL OR entitled_added >= 0)
            AND (voters IS NULL OR voters >= 0)
            AND (voters_without_card IS NULL OR voters_without_card >= 0)
            AND (voters_with_card IS NULL OR voters_with_card >= 0)
            AND (voters_ballot_box_with_card IS NULL OR voters_ballot_box_with_card >= 0)
            AND (voters_postal IS NULL OR voters_postal >= 0)
            AND (invalid IS NULL OR invalid >= 0)
            AND (valid IS NULL OR valid >= 0)
        )
    )
    """,
    """
    CREATE TABLE wahlen.vote (
        unit_id integer NOT NULL REFERENCES wahlen.unit (id),
        option_id integer NOT NULL REFERENCES wahlen.option (id),
        votes integer,
        printed_share numeric CONSTRAINT ck_wahlen_vote_printed_share CHECK (
            printed_share IS NULL OR (printed_share >= 0 AND printed_share <= 100)
        ),
        negative_note_id integer REFERENCES wahlen.note (id),
        PRIMARY KEY (unit_id, option_id),
        CONSTRAINT ck_wahlen_vote_non_negative CHECK (
            votes IS NULL OR votes >= 0 OR negative_note_id IS NOT NULL
        ),
        CONSTRAINT ck_wahlen_vote_note_only_negative CHECK (
            negative_note_id IS NULL OR votes < 0
        )
    )
    """,
    """
    CREATE FUNCTION wahlen.check_vote_negative_note() RETURNS trigger
    LANGUAGE plpgsql AS $$
    DECLARE
        unit_load_id integer;
        note_load_id integer;
        note_code text;
    BEGIN
        IF NEW.negative_note_id IS NULL THEN
            RETURN NEW;
        END IF;
        SELECT load_id INTO unit_load_id FROM wahlen.unit WHERE id = NEW.unit_id;
        SELECT load_id, code INTO note_load_id, note_code
        FROM wahlen.note
        WHERE id = NEW.negative_note_id;
        IF note_load_id IS NULL OR note_load_id <> unit_load_id OR note_code <> 'negative_vote_count' THEN
            RAISE EXCEPTION
                'Negative vote count on unit % requires a negative_vote_count note of the same reading (got note %, code %)',
                NEW.unit_id, NEW.negative_note_id, note_code
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    """
    CREATE TRIGGER trg_wahlen_vote_negative_note
    BEFORE INSERT OR UPDATE ON wahlen.vote
    FOR EACH ROW
    EXECUTE FUNCTION wahlen.check_vote_negative_note()
    """,
    """
    CREATE TABLE wahlen.seat (
        load_id integer NOT NULL REFERENCES wahlen.load (id),
        option_id integer NOT NULL REFERENCES wahlen.option (id),
        unit_id integer REFERENCES wahlen.unit (id),
        seats smallint,
        direct_seats smallint,
        women smallint,
        men smallint,
        PRIMARY KEY (load_id, option_id),
        CONSTRAINT ck_wahlen_seat_non_negative CHECK (
            (seats IS NULL OR seats >= 0)
            AND (direct_seats IS NULL OR direct_seats >= 0)
            AND (women IS NULL OR women >= 0)
            AND (men IS NULL OR men >= 0)
        ),
        CONSTRAINT ck_wahlen_seat_non_empty CHECK (
            seats IS NOT NULL
            OR direct_seats IS NOT NULL
            OR women IS NOT NULL
            OR men IS NOT NULL
        )
    )
    """,
    """
    CREATE TABLE wahlen.place (
        id serial NOT NULL,
        municipality_id integer NOT NULL REFERENCES core.area (id),
        area_id integer NOT NULL REFERENCES core.area (id),
        slug text NOT NULL,
        name text NOT NULL,
        position smallint NOT NULL CONSTRAINT ck_wahlen_place_position CHECK (position >= 1),
        PRIMARY KEY (id),
        UNIQUE (municipality_id, slug),
        UNIQUE (area_id)
    )
    """,
    """
    CREATE TABLE wahlen.place_unit (
        place_id integer NOT NULL REFERENCES wahlen.place (id),
        unit_id integer NOT NULL REFERENCES wahlen.unit (id),
        comparable boolean NOT NULL,
        break_reason_de text,
        break_reason_en text,
        evidence text NOT NULL,
        evidence_en text NOT NULL,
        PRIMARY KEY (place_id, unit_id),
        UNIQUE (unit_id),
        CONSTRAINT ck_wahlen_place_unit_break_reason CHECK (
            (comparable AND break_reason_de IS NULL AND break_reason_en IS NULL)
            OR (
                NOT comparable
                AND break_reason_de IS NOT NULL AND btrim(break_reason_de) <> ''
                AND break_reason_en IS NOT NULL AND btrim(break_reason_en) <> ''
            )
        )
    )
    """,
    """
    CREATE TABLE wahlen.check (
        id serial NOT NULL,
        load_id integer NOT NULL REFERENCES wahlen.load (id),
        name text NOT NULL CONSTRAINT ck_wahlen_check_name CHECK (
            name IN (
                'votes_equal_valid', 'ballots_equal_voters', 'voters_within_entitled',
                'units_equal_total', 'second_source', 'places_complete',
                'options_mapped', 'election_kind', 'transcribed_twice'
            )
        ),
        passed boolean,
        status text NOT NULL CONSTRAINT ck_wahlen_check_status CHECK (
            status IN ('passed', 'failed', 'not_compared')
        ),
        accepted boolean NOT NULL,
        accepted_reason text,
        note text,
        PRIMARY KEY (id),
        UNIQUE (load_id, name),
        CONSTRAINT ck_wahlen_check_status_passed CHECK (
            (status = 'passed' AND passed IS TRUE)
            OR (status = 'failed' AND passed IS FALSE)
            OR (status = 'not_compared' AND passed IS NULL)
        ),
        CONSTRAINT ck_wahlen_check_accepted_reason CHECK (
            (NOT accepted AND accepted_reason IS NULL)
            OR (
                accepted
                AND status = 'failed'
                AND accepted_reason IS NOT NULL
                AND btrim(accepted_reason) <> ''
            )
        )
    )
    """,
)

_COMMENTS_BLOCK = """
election :: One election or vote on one day in one area. Two elections on the same day are two rows; a run-off is a row of its own.
election.id :: Key of the row, written by the database.
election.slug :: Its name in addresses, `bundestagswahl-2025`.
election.kind :: What was elected or decided.
election.election_date :: The day of the vote.
election.round :: 1, or 2 for a run-off.
election.area_id :: The municipality the instance is about. The whole area that voted is the parent in the election's hierarchy.
election.title :: The official German name.
election.title_en :: The English name shown in answers.
election.note_de :: Optional election-level reader note in German; paired with `note_en`.
election.note_en :: Optional election-level reader note in English; paired with `note_de`.
election.coverage :: The finest thing known about it.
election.runs_after_id :: The election of the same kind its changes are measured against; null for the first, and where the one between is missing.
party :: A party or voter group as one identity over time, whatever name stood on the ballot. Parties known across the country come with the package, local voter groups from the instance.
party.key :: Stable key, `gruene`, `freie-waehler-malente`.
party.name :: The name in use today, or the last one.
party.short_name :: The short name in use today, or the last one.
party.kind :: What it is.
party.successor_of :: The identity it continues, where the predecessor is kept apart; a line over the years never joins the two by itself.
party.evidence :: Why several printed names are one identity, or that there was only one.
load :: One reading of one document written to the database. A corrected file or a better reader gives a new row; the one before stays.
load.id :: Key of the row, written by the database.
load.election_id :: The election the file is about.
load.document_id :: The file.
load.source_key :: Stable per-file source identifier from the instance declaration, `bwl-btw-2025`.
load.version :: 1 for the first reading of the file, then counted up.
load.reader :: The reader and its version, `federal_zip 0.1.0`.
load.role :: Whether its figures are released or serve to check the released ones.
load.result_status :: What the file says about itself.
load.channel :: `official` for the publisher's own address, `archived` for a copy of the publisher's page in a web archive, `mirror` for the publisher's file on another's site, `transcribed` for a scan copied by hand.
load.licence :: Licence of this file where known (for example `DL-DE-BY-2.0` or `other-open`); null when unstated.
load.is_current :: Whether it is the reading in use. One primary per election.
load.loaded_at :: When the row was written (`default now()`).
note :: A remark recorded by the reader for one loaded election file: source remarks, merged ballot boxes, shared postal districts, unstated postal modes, or negative printed counts.
note.id :: Key of the row, written by the database.
note.load_id :: The reading.
note.position :: Order of the note in the reading, counted from 1.
note.code :: Machine-readable note code from `spec/readings/election_files.md`.
note.message :: Human-readable remark naming the figures or units concerned.
note.source_ref :: Exact line or row reference in the file; null for file-wide notes.
contest :: One question a voter answered in a loaded election reading: the first vote, the second vote, the one vote of a simple ballot, one question of a referendum.
contest.id :: Key of the row, written by the database.
contest.load_id :: The reading.
contest.kind :: `single` where a voter has one ballot without first and second vote.
contest.position :: Order on the ballot, 1 for the first of its kind.
contest.votes_per_voter :: How many votes a voter had; null when the source does not say. Above 1 the votes of the options exceed the ballots.
contest.question :: The question as it was put; null for an election.
contest.leads :: Whether this contest is shown first: the second vote for a parliament. One per reading.
contest.regular_seats :: Regular council seats by statute as printed in the file; null when no seat table prints them.
contest.awarded_seats :: Total seats actually awarded as printed in the file; null when no seat table prints them.
option :: What could be marked in a contest - a list, a candidate, yes or no.
option.id :: Key of the row, written by the database.
option.contest_id :: The contest.
option.position :: Its place on the ballot, or in the file where the ballot is unknown.
option.kind :: What it is; `group` for a sum the source prints instead of its parts (`Wählergruppen`, `Sonstige`).
option.printed_name :: The name as the source prints it.
option.printed_short :: The short name as printed.
option.source_column :: Exact column heading or label as printed in the source file.
option.party_key :: The identity behind it; null for an independent candidate, an answer and a group. Every null is named in the check `options_mapped`.
unit :: What was counted together in one reading: a polling district, a postal district, or a total the source prints.
unit.id :: Key of the row, written by the database.
unit.load_id :: The reading.
unit.area_id :: The area counted: the district as it was in this election, or the municipality for a total.
unit.position :: Order of the unit in the reading, counted from 1.
unit.is_printed_total :: True for rows emitted in `printed_totals` of the neutral reading; false for district rows emitted in `units`.
unit.area_key :: Official municipality or higher-level area key printed in the file.
unit.kind :: What the unit is.
unit.postal_mode :: Where the postal votes of the people of this unit are: in its figures, in postal units, or missing from the source. Null for a postal unit, and where a file does not state postal coverage for a polling district or printed total.
unit.election_kind :: Unit-level election kind when a mixed file labels units individually; null when identical to the election's kind.
unit.number :: The number as printed; empty for a total.
unit.printed_name :: The name as printed, often the room. Never a key.
unit.source_ref :: Where in the file: `line 1204`, `p. 44`, `row 7`.
turnout :: Who was entitled and who voted, per unit and contest. What the source does not print is null, never 0 and never worked out.
turnout.unit_id :: The unit.
turnout.contest_id :: The contest; the invalid ballots differ between them.
turnout.entitled :: Entitled voters (A).
turnout.entitled_without_card :: Of them without a polling card (A1).
turnout.entitled_with_card :: Of them with a polling card (Wahlschein, A2), nearly all of whom vote by post.
turnout.entitled_added :: Entitled outside the register (A3).
turnout.voters :: Voters (B).
turnout.voters_without_card :: Ballot-box voters without a polling card (state B1).
turnout.voters_with_card :: Of them with a polling card (federal B1).
turnout.voters_ballot_box_with_card :: Ballot-box voters with a polling card (state B2a).
turnout.voters_postal :: Postal voters counted in this row (state B2b).
turnout.invalid :: Invalid ballots or votes (C).
turnout.valid :: Valid ballots or votes (D).
vote :: The votes for one option in one unit.
vote.unit_id :: The unit.
vote.option_id :: The option. One that did not stand in this unit has no row; one that stood and got nothing has 0.
vote.votes :: Votes as printed; null where the source gives a share only. Negative only when backed by a `negative_vote_count` note in `wahlen.note`.
vote.printed_share :: The share as printed (unbounded numeric so the printed decimal scale is kept verbatim), only where there are no votes. Every other share is worked out in the answer.
vote.negative_note_id :: The `negative_vote_count` note in `wahlen.note` explaining a negative printed vote count; null for every non-negative or null count.
seat :: Seats an election gave, per option. Exists without votes where the old reports print only these.
seat.load_id :: The reading.
seat.option_id :: The list or group.
seat.unit_id :: The unit whose contest carried the printed seat table; null for seats-only readings without units.
seat.seats :: Seats in total as printed; null when the file prints only women and men or direct seats without a total column.
seat.direct_seats :: Of them won in a ward; null when the source does not say.
seat.women :: Seats held by women as printed; null when the source does not say.
seat.men :: Seats held by men as printed; null when the source does not say.
place :: A place as residents know it, stable over the elections. Comes from the instance.
place.id :: Key of the row, written by the database.
place.municipality_id :: The municipality it is part of.
place.area_id :: The place's own `local` row in `core.area`.
place.slug :: Its name in addresses, `timmdorf`.
place.name :: Its name.
place.position :: Order in lists.
place_unit :: Which units make up a place in one election, and whether that may be compared with the election before.
place_unit.place_id :: The place.
place_unit.unit_id :: A polling district counted for it. Postal units have no place.
place_unit.comparable :: Whether the place's figures of this election and of the one before count the same people in the same way.
place_unit.break_reason_de :: Why not, for the reader; null where comparable.
place_unit.break_reason_en :: The same in English.
place_unit.evidence :: What the assignment rests on in German: a list of streets, the municipality's word, or continuity of name and size.
place_unit.evidence_en :: What the assignment rests on in English.
check :: Outcome of one data or mapping check run before committing a loaded election file. Red checks accepted by the instance carry their stated reason.
check.id :: Key of the row, written by the database.
check.load_id :: The reading checked.
check.name :: Name of the check.
check.passed :: True when passed, false when failed, null when not compared.
check.status :: Explicit outcome of the check.
check.accepted :: True when a red check was accepted by the instance with a reason.
check.accepted_reason :: The instance's stated reason when `accepted` is true; null otherwise.
check.note :: Diagnostic details, mismatches, or omitted comparisons.
"""


def _comment_statements() -> tuple[str, ...]:
    out: list[str] = []
    for line in _COMMENTS_BLOCK.strip().splitlines():
        target, text = line.split(" :: ", 1)
        kind = "COLUMN" if "." in target else "TABLE"
        escaped = text.replace("'", "''")
        out.append(f"COMMENT ON {kind} wahlen.{target} IS '{escaped}'")
    return tuple(out)


UPGRADE_STATEMENTS: tuple[str, ...] = (*_DDL_STATEMENTS, *_comment_statements(), "RESET ROLE")

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP TABLE IF EXISTS wahlen.check",
    "DROP TABLE IF EXISTS wahlen.place_unit",
    "DROP TABLE IF EXISTS wahlen.place",
    "DROP TABLE IF EXISTS wahlen.seat",
    "DROP TRIGGER IF EXISTS trg_wahlen_vote_negative_note ON wahlen.vote",
    "DROP TABLE IF EXISTS wahlen.vote",
    "DROP FUNCTION IF EXISTS wahlen.check_vote_negative_note()",
    "DROP TABLE IF EXISTS wahlen.turnout",
    "DROP TABLE IF EXISTS wahlen.unit",
    "DROP TABLE IF EXISTS wahlen.option",
    "DROP TABLE IF EXISTS wahlen.contest",
    "DROP TABLE IF EXISTS wahlen.note",
    "DROP TABLE IF EXISTS wahlen.load",
    "DROP TABLE IF EXISTS wahlen.party",
    "DROP TABLE IF EXISTS wahlen.election",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA wahlen "
        "REVOKE SELECT ON TABLES FROM malenter_release"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA wahlen "
        "REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA wahlen "
        "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader"
    ),
    "DROP SCHEMA IF EXISTS wahlen",
)


def upgrade() -> None:
    """Create the wahlen schema, internal election tables and narrow role grants."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the wahlen tables, revoke default privileges and drop schema wahlen."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
