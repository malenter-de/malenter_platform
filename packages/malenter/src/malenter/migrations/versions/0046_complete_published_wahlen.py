"""Complete published.wahlen_* for gaps, direct votes, comparability notes and earlier councils.

Adds:
- ``contest`` on ``published.wahlen_gap`` (null when a gap applies to all contests).
- ``places_unresolved_reason_{de,en}`` and ``references_reason_{de,en}`` on
  ``published.wahlen_election``.
- ``note_{de,en}`` on ``published.wahlen_source``.
- ``source_url`` on ``published.wahlen_seat``.
- ``reason_{de,en}`` on ``published.wahlen_reference_turnout``.
- Direct-vote tables: ``published.wahlen_direct_vote``,
  ``published.wahlen_direct_vote_option``, ``published.wahlen_direct_vote_result``,
  ``published.wahlen_direct_vote_count``, ``published.wahlen_direct_vote_rule``.
- Council and election-note tables: ``published.wahlen_council_earlier``,
  ``published.wahlen_council_change``, ``published.wahlen_council_elsewhere``,
  ``published.wahlen_election_note``.

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0046"
down_revision: str | Sequence[str] | None = "0045"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONTEST_KINDS_SQL = "'first_vote', 'second_vote', 'single', 'question'"


def _pair_check(col_de: str, col_en: str) -> str:
    return (
        f"({col_de} IS NULL AND {col_en} IS NULL) OR "
        f"({col_de} IS NOT NULL AND btrim({col_de}) <> '' "
        f"AND {col_en} IS NOT NULL AND btrim({col_en}) <> '')"
    )


_DDL_STATEMENTS: tuple[str, ...] = (
    # Run under malenter_owner so new published.* tables inherit default privileges:
    # malenter_release SELECT/INSERT/UPDATE/DELETE, malenter_api SELECT, malenter_loader none.
    "SET LOCAL ROLE malenter_owner",
    (
        "ALTER TABLE published.wahlen_gap ADD COLUMN IF NOT EXISTS contest text "
        f"CONSTRAINT ck_pub_wahlen_gap_contest CHECK (contest IS NULL OR contest IN ({_CONTEST_KINDS_SQL}))"
    ),
    "ALTER TABLE published.wahlen_election ADD COLUMN IF NOT EXISTS places_unresolved_reason_de text",
    "ALTER TABLE published.wahlen_election ADD COLUMN IF NOT EXISTS places_unresolved_reason_en text",
    (
        "ALTER TABLE published.wahlen_election "
        "ADD CONSTRAINT ck_pub_wahlen_election_places_unresolved_pair "
        f"CHECK ({_pair_check('places_unresolved_reason_de', 'places_unresolved_reason_en')})"
    ),
    "ALTER TABLE published.wahlen_election ADD COLUMN IF NOT EXISTS references_reason_de text",
    "ALTER TABLE published.wahlen_election ADD COLUMN IF NOT EXISTS references_reason_en text",
    (
        "ALTER TABLE published.wahlen_election "
        "ADD CONSTRAINT ck_pub_wahlen_election_references_reason_pair "
        f"CHECK ({_pair_check('references_reason_de', 'references_reason_en')})"
    ),
    "ALTER TABLE published.wahlen_source ADD COLUMN IF NOT EXISTS note_de text",
    "ALTER TABLE published.wahlen_source ADD COLUMN IF NOT EXISTS note_en text",
    (
        "ALTER TABLE published.wahlen_source "
        "ADD CONSTRAINT ck_pub_wahlen_source_note_pair "
        f"CHECK ({_pair_check('note_de', 'note_en')})"
    ),
    "ALTER TABLE published.wahlen_seat ADD COLUMN IF NOT EXISTS source_url text",
    "ALTER TABLE published.wahlen_reference_turnout ADD COLUMN IF NOT EXISTS reason_de text",
    "ALTER TABLE published.wahlen_reference_turnout ADD COLUMN IF NOT EXISTS reason_en text",
    (
        "ALTER TABLE published.wahlen_reference_turnout "
        "ADD CONSTRAINT ck_pub_wahlen_ref_turnout_reason_pair "
        f"CHECK ({_pair_check('reason_de', 'reason_en')})"
    ),
    f"""
    CREATE TABLE published.wahlen_direct_vote (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        position integer NOT NULL CONSTRAINT ck_pub_wahlen_direct_vote_position CHECK (position >= 1),
        kind text NOT NULL CONSTRAINT ck_pub_wahlen_direct_vote_kind CHECK (
            kind IN ('municipal_referendum', 'state_referendum', 'petition')
        ),
        scope text CONSTRAINT ck_pub_wahlen_direct_vote_scope CHECK (
            scope IS NULL OR scope IN ('municipality', 'state')
        ),
        year smallint NOT NULL CONSTRAINT ck_pub_wahlen_direct_vote_year CHECK (year >= 1900),
        vote_date date,
        title_de text NOT NULL,
        title_en text NOT NULL,
        question_note_de text,
        question_note_en text,
        outcome text NOT NULL CONSTRAINT ck_pub_wahlen_direct_vote_outcome CHECK (
            outcome IN ('accepted', 'rejected', 'quorum_missed', 'unknown', 'inadmissible')
        ),
        note_de text,
        note_en text,
        source_url text,
        source_title_de text,
        source_title_en text,
        checked_on date,
        PRIMARY KEY (release_id, ars, position),
        CONSTRAINT ck_pub_wahlen_direct_vote_question_pair CHECK ({_pair_check("question_note_de", "question_note_en")}),
        CONSTRAINT ck_pub_wahlen_direct_vote_note_pair CHECK ({_pair_check("note_de", "note_en")}),
        CONSTRAINT ck_pub_wahlen_direct_vote_source_pair CHECK (
            (source_url IS NULL AND source_title_de IS NULL AND source_title_en IS NULL)
            OR (
                source_url IS NOT NULL
                AND source_title_de IS NOT NULL AND btrim(source_title_de) <> ''
                AND source_title_en IS NOT NULL AND btrim(source_title_en) <> ''
            )
        ),
        CONSTRAINT ck_pub_wahlen_direct_vote_kind_shape CHECK (
            (
                kind = 'municipal_referendum'
                AND scope IS NOT NULL AND scope = 'municipality'
                AND vote_date IS NOT NULL
                AND outcome <> 'inadmissible'
                AND question_note_de IS NOT NULL
                AND checked_on IS NOT NULL
            )
            OR (
                kind = 'state_referendum'
                AND scope IS NOT NULL AND scope = 'state'
                AND vote_date IS NOT NULL
                AND outcome <> 'inadmissible'
                AND question_note_de IS NOT NULL
                AND checked_on IS NOT NULL
            )
            OR (
                kind = 'petition'
                AND scope IS NULL
                AND outcome = 'inadmissible'
                AND question_note_de IS NULL
                AND note_de IS NOT NULL
                AND source_url IS NOT NULL
            )
        ),
        CONSTRAINT ck_pub_wahlen_direct_vote_unknown_source CHECK (
            source_url IS NOT NULL OR (outcome = 'unknown' AND note_de IS NOT NULL)
        )
    )
    """,
    """
    CREATE TABLE published.wahlen_direct_vote_option (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        direct_vote_position integer NOT NULL CONSTRAINT ck_pub_wahlen_dv_opt_vpos CHECK (direct_vote_position >= 1),
        option_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_dv_opt_opos CHECK (option_position >= 1),
        name_de text NOT NULL,
        name_en text NOT NULL,
        text_de text NOT NULL,
        text_en text NOT NULL,
        PRIMARY KEY (release_id, ars, direct_vote_position, option_position)
    )
    """,
    """
    CREATE TABLE published.wahlen_direct_vote_result (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        direct_vote_position integer NOT NULL CONSTRAINT ck_pub_wahlen_dv_res_vpos CHECK (direct_vote_position >= 1),
        result_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_dv_res_rpos CHECK (result_position >= 1),
        area_level text NOT NULL CONSTRAINT ck_pub_wahlen_dv_res_area_level CHECK (
            area_level IN ('municipality', 'county', 'state')
        ),
        area_name_de text NOT NULL,
        area_name_en text NOT NULL,
        entitled integer,
        voters integer,
        invalid integer,
        valid integer,
        source_url text NOT NULL,
        source_title_de text NOT NULL,
        source_title_en text NOT NULL,
        source_ref text NOT NULL,
        PRIMARY KEY (release_id, ars, direct_vote_position, result_position),
        CONSTRAINT ck_pub_wahlen_dv_res_non_negative CHECK (
            (entitled IS NULL OR entitled >= 0)
            AND (voters IS NULL OR voters >= 0)
            AND (invalid IS NULL OR invalid >= 0)
            AND (valid IS NULL OR valid >= 0)
        )
    )
    """,
    """
    CREATE TABLE published.wahlen_direct_vote_count (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        direct_vote_position integer NOT NULL CONSTRAINT ck_pub_wahlen_dv_cnt_vpos CHECK (direct_vote_position >= 1),
        result_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_dv_cnt_rpos CHECK (result_position >= 1),
        option_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_dv_cnt_opos CHECK (option_position >= 1),
        votes integer CONSTRAINT ck_pub_wahlen_dv_cnt_votes CHECK (votes IS NULL OR votes >= 0),
        PRIMARY KEY (release_id, ars, direct_vote_position, result_position, option_position)
    )
    """,
    """
    CREATE TABLE published.wahlen_direct_vote_rule (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        rule_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_dv_rule_rpos CHECK (rule_position >= 1),
        step_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_dv_rule_spos CHECK (step_position >= 1),
        level text NOT NULL CONSTRAINT ck_pub_wahlen_dv_rule_level CHECK (
            level IN ('municipality', 'state')
        ),
        title_de text NOT NULL,
        title_en text NOT NULL,
        step_de text NOT NULL,
        step_en text NOT NULL,
        source_url text NOT NULL,
        source_title_de text NOT NULL,
        source_title_en text NOT NULL,
        as_of date NOT NULL,
        checked_on date NOT NULL,
        PRIMARY KEY (release_id, ars, rule_position, step_position)
    )
    """,
    """
    CREATE TABLE published.wahlen_council_earlier (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        election_slug text NOT NULL,
        election_date date NOT NULL,
        group_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_ce_gpos CHECK (group_position >= 1),
        regular_seats smallint CONSTRAINT ck_pub_wahlen_ce_regular CHECK (regular_seats IS NULL OR regular_seats >= 0),
        total_seats smallint NOT NULL CONSTRAINT ck_pub_wahlen_ce_total CHECK (total_seats >= 1),
        group_name text NOT NULL,
        party_key text,
        seats smallint NOT NULL CONSTRAINT ck_pub_wahlen_ce_seats CHECK (seats >= 1),
        direct_seats smallint CONSTRAINT ck_pub_wahlen_ce_direct CHECK (direct_seats IS NULL OR direct_seats >= 0),
        women smallint CONSTRAINT ck_pub_wahlen_ce_women CHECK (women IS NULL OR women >= 0),
        men smallint CONSTRAINT ck_pub_wahlen_ce_men CHECK (men IS NULL OR men >= 0),
        source_url text NOT NULL,
        PRIMARY KEY (release_id, ars, election_slug, group_position)
    )
    """,
    f"""
    CREATE TABLE published.wahlen_council_change (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        position smallint NOT NULL CONSTRAINT ck_pub_wahlen_cc_pos CHECK (position >= 1),
        election_slug text NOT NULL,
        change_date date,
        group_name text NOT NULL,
        source_url text,
        note_de text,
        note_en text,
        PRIMARY KEY (release_id, ars, position),
        CONSTRAINT ck_pub_wahlen_cc_date_url_pair CHECK (
            (change_date IS NULL AND source_url IS NULL)
            OR (change_date IS NOT NULL AND source_url IS NOT NULL)
        ),
        CONSTRAINT ck_pub_wahlen_cc_note_pair CHECK ({_pair_check("note_de", "note_en")}),
        CONSTRAINT ck_pub_wahlen_cc_date_or_note CHECK (change_date IS NOT NULL OR note_de IS NOT NULL)
    )
    """,
    """
    CREATE TABLE published.wahlen_council_elsewhere (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        level text NOT NULL CONSTRAINT ck_pub_wahlen_cel_level CHECK (
            level IN ('district', 'state', 'federal', 'european')
        ),
        title_de text NOT NULL,
        title_en text NOT NULL,
        url text NOT NULL,
        PRIMARY KEY (release_id, ars, level)
    )
    """,
    """
    CREATE TABLE published.wahlen_election_note (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        election_slug text NOT NULL,
        position smallint NOT NULL CONSTRAINT ck_pub_wahlen_enote_pos CHECK (position >= 1),
        note_de text NOT NULL,
        note_en text NOT NULL,
        PRIMARY KEY (release_id, ars, election_slug, position)
    )
    """,
)

_COMMENTS_BLOCK = """
wahlen_unit.place_comparable :: Whether the place assignment is comparable with the preceding election of the same kind; null when `place_slug` is null. Covers changed boundaries only; other reasons for a break stand in the place's answer.
wahlen_gap.contest :: Contest affected by this gap; null when the gap applies to all contests of the election or for releases written before migration 0046.
wahlen_election.places_unresolved_reason_de :: German reason why polling districts of this election cannot be assigned to places; null when places are resolved, no polling districts exist, or for releases written before migration 0046.
wahlen_election.places_unresolved_reason_en :: English reason why polling districts of this election cannot be assigned to places; null when places are resolved, no polling districts exist, or for releases written before migration 0046.
wahlen_election.references_reason_de :: German explanation why no larger-area reference result is shown for this election; null when reference results exist or for releases written before migration 0046.
wahlen_election.references_reason_en :: English explanation why no larger-area reference result is shown for this election; null when reference results exist or for releases written before migration 0046.
wahlen_source.note_de :: Optional German provenance note on this source file; null when none applies or for releases written before migration 0046.
wahlen_source.note_en :: Optional English provenance note on this source file; null when none applies or for releases written before migration 0046.
wahlen_seat.source_url :: Official election notice or council URL when seats were backfilled from `council.toml`; null when seats came from an election result file (primary or agreeing second source) or for releases written before migration 0046.
wahlen_reference_turnout.reason_de :: Optional German note explaining an alliance sum or comparability caveat for this reference area; null when none applies or for releases written before migration 0046.
wahlen_reference_turnout.reason_en :: Optional English note explaining an alliance sum or comparability caveat for this reference area; null when none applies or for releases written before migration 0046.
wahlen_direct_vote :: One municipal or state referendum or inadmissible petition read from the instance's checked `votes.toml` at release time.
wahlen_direct_vote.release_id :: The release the row belongs to.
wahlen_direct_vote.ars :: The municipality's 12-digit regional key.
wahlen_direct_vote.position :: 1-based deterministic order matching `direct-votes.json` (referendums newest first, then petitions newest first).
wahlen_direct_vote.kind :: Kind of direct vote or petition.
wahlen_direct_vote.scope :: Scope of a referendum (`municipality` or `state`); null for petitions.
wahlen_direct_vote.year :: Calendar year of the referendum or petition decision.
wahlen_direct_vote.vote_date :: Calendar day of the referendum or petition decision; null for a petition with year only.
wahlen_direct_vote.title_de :: German title of the referendum or petition.
wahlen_direct_vote.title_en :: English title of the referendum or petition.
wahlen_direct_vote.question_note_de :: One-sentence German summary of what the vote was about; null for petitions.
wahlen_direct_vote.question_note_en :: One-sentence English summary of what the vote was about; null for petitions.
wahlen_direct_vote.outcome :: Outcome or status of the referendum, or `inadmissible` for a petition.
wahlen_direct_vote.note_de :: Optional German explanatory note (required for petitions and referendums without an official source); null when none applies.
wahlen_direct_vote.note_en :: Optional English explanatory note (required for petitions and referendums without an official source); null when none applies.
wahlen_direct_vote.source_url :: Official source page URL; null when no official source exists.
wahlen_direct_vote.source_title_de :: German title of the official source; null when `source_url` is null.
wahlen_direct_vote.source_title_en :: English title of the official source; null when `source_url` is null.
wahlen_direct_vote.checked_on :: Calendar day a person last checked `source_url`; null when omitted on a petition.
wahlen_direct_vote_option :: One selectable ballot choice of a direct vote from `votes.toml`.
wahlen_direct_vote_option.release_id :: The release the row belongs to.
wahlen_direct_vote_option.ars :: The municipality's 12-digit regional key.
wahlen_direct_vote_option.direct_vote_position :: Position matching `published.wahlen_direct_vote.position`.
wahlen_direct_vote_option.option_position :: 1-based printed order of the choice on the ballot.
wahlen_direct_vote_option.name_de :: German label of the choice.
wahlen_direct_vote_option.name_en :: English label of the choice.
wahlen_direct_vote_option.text_de :: German wording or explanation of the choice.
wahlen_direct_vote_option.text_en :: English wording or explanation of the choice.
wahlen_direct_vote_result :: Official turnout counts and source for one counted area of a direct vote from `votes.toml`. County or state figures belong to that named area, never to the municipality.
wahlen_direct_vote_result.release_id :: The release the row belongs to.
wahlen_direct_vote_result.ars :: The municipality's 12-digit regional key.
wahlen_direct_vote_result.direct_vote_position :: Position matching `published.wahlen_direct_vote.position`.
wahlen_direct_vote_result.result_position :: 1-based order of the counted area within this direct vote.
wahlen_direct_vote_result.area_level :: Administrative level of the counted area.
wahlen_direct_vote_result.area_name_de :: German name of the counted area.
wahlen_direct_vote_result.area_name_en :: English name of the counted area.
wahlen_direct_vote_result.entitled :: Entitled voters as printed; null when unstated.
wahlen_direct_vote_result.voters :: Voters as printed; null when unstated.
wahlen_direct_vote_result.invalid :: Invalid ballots as printed; null when unstated.
wahlen_direct_vote_result.valid :: Valid ballots as printed; null when unstated.
wahlen_direct_vote_result.source_url :: Official publication URL for this area's figures.
wahlen_direct_vote_result.source_title_de :: German title of the official publication.
wahlen_direct_vote_result.source_title_en :: English title of the official publication.
wahlen_direct_vote_result.source_ref :: Exact page or table reference in the official publication.
wahlen_direct_vote_count :: Printed vote count per ballot option inside one counted area result of a direct vote.
wahlen_direct_vote_count.release_id :: The release the row belongs to.
wahlen_direct_vote_count.ars :: The municipality's 12-digit regional key.
wahlen_direct_vote_count.direct_vote_position :: Position matching `published.wahlen_direct_vote.position`.
wahlen_direct_vote_count.result_position :: Area result position matching `published.wahlen_direct_vote_result.result_position`.
wahlen_direct_vote_count.option_position :: Ballot option position matching `published.wahlen_direct_vote_option.option_position`.
wahlen_direct_vote_count.votes :: Votes as printed for this option in this area; null when unstated.
wahlen_direct_vote_rule :: One procedural step explaining how a municipal or state referendum comes about, read from `votes.toml`.
wahlen_direct_vote_rule.release_id :: The release the row belongs to.
wahlen_direct_vote_rule.ars :: The municipality's 12-digit regional key.
wahlen_direct_vote_rule.rule_position :: 1-based order of the rule in `votes.toml`.
wahlen_direct_vote_rule.step_position :: 1-based order of the step within the rule.
wahlen_direct_vote_rule.level :: Administrative level governed by the rule.
wahlen_direct_vote_rule.title_de :: German heading of the rule.
wahlen_direct_vote_rule.title_en :: English heading of the rule.
wahlen_direct_vote_rule.step_de :: German text of this procedural step.
wahlen_direct_vote_rule.step_en :: English text of this procedural step.
wahlen_direct_vote_rule.source_url :: Official page or statute explaining the procedure.
wahlen_direct_vote_rule.source_title_de :: German title of the official source.
wahlen_direct_vote_rule.source_title_en :: English title of the official source.
wahlen_direct_vote_rule.as_of :: Date stated by the official source itself.
wahlen_direct_vote_rule.checked_on :: Calendar day a person last checked `source_url`.
wahlen_council_earlier :: One political group's seats in an earlier municipal council term, matching `council.json` (`earlier[]`), including terms declared only in `council.toml`.
wahlen_council_earlier.release_id :: The release the row belongs to.
wahlen_council_earlier.ars :: The municipality's 12-digit regional key.
wahlen_council_earlier.election_slug :: Election slug of the earlier municipal council term.
wahlen_council_earlier.election_date :: Calendar day of that municipal council election.
wahlen_council_earlier.group_position :: 1-based display order of the group within that council term.
wahlen_council_earlier.regular_seats :: Regular statutory seats of the council as printed; null when unstated.
wahlen_council_earlier.total_seats :: Total seats awarded in that council term.
wahlen_council_earlier.group_name :: Political group name as printed or recorded.
wahlen_council_earlier.party_key :: Stable party or voter-group key; null for unseparated sum groups.
wahlen_council_earlier.seats :: Total seats won by this group.
wahlen_council_earlier.direct_seats :: Direct ward seats won by this group; null when unstated.
wahlen_council_earlier.women :: Seats held by women as printed; null when unstated.
wahlen_council_earlier.men :: Seats held by men as printed; null when unstated.
wahlen_council_earlier.source_url :: Official election notice or result publication URL backing this council term.
wahlen_council_change :: One seat change since the current municipal council election read from `council.toml`. Never names a former member or a departure reason.
wahlen_council_change.release_id :: The release the row belongs to.
wahlen_council_change.ars :: The municipality's 12-digit regional key.
wahlen_council_change.position :: 1-based order matching `council.json` (`changes[]`, dated newest first then undated).
wahlen_council_change.election_slug :: Election slug of the current council term.
wahlen_council_change.change_date :: Official notice date of the seat change; null when no notice is at hand.
wahlen_council_change.group_name :: Political group whose seat changed hands.
wahlen_council_change.source_url :: Official notice URL backing `change_date`; null when `change_date` is null.
wahlen_council_change.note_de :: Optional German note (required when `change_date` is null); null when none applies.
wahlen_council_change.note_en :: Optional English note (required when `change_date` is null); null when none applies.
wahlen_council_elsewhere :: Official seat-distribution link for another level of representation read from `council.toml`.
wahlen_council_elsewhere.release_id :: The release the row belongs to.
wahlen_council_elsewhere.ars :: The municipality's 12-digit regional key.
wahlen_council_elsewhere.level :: Level of representation linked.
wahlen_council_elsewhere.title_de :: German name of the body.
wahlen_council_elsewhere.title_en :: English name of the body.
wahlen_council_elsewhere.url :: Official page URL showing the body's seat distribution.
wahlen_election_note :: One reader-facing bilingual note shown on an election answer (`ElectionDetail.notes[]`), covering scope, statutory rules, contest continuations and source or comparability caveats.
wahlen_election_note.release_id :: The release the row belongs to.
wahlen_election_note.ars :: The municipality's 12-digit regional key.
wahlen_election_note.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_election_note.position :: 1-based order of the note matching `ElectionDetail.notes[]`.
wahlen_election_note.note_de :: German text of the reader-facing note.
wahlen_election_note.note_en :: English text of the reader-facing note.
"""


def _comment_statements() -> tuple[str, ...]:
    out: list[str] = []
    for line in _COMMENTS_BLOCK.strip().splitlines():
        target, text = line.split(" :: ", 1)
        kind = "COLUMN" if "." in target else "TABLE"
        escaped = text.replace("'", "''").replace(":", r"\:")
        out.append(f"COMMENT ON {kind} published.{target} IS '{escaped}'")
    return tuple(out)


UPGRADE_STATEMENTS: tuple[str, ...] = (*_DDL_STATEMENTS, *_comment_statements(), "RESET ROLE")

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.wahlen_election_note",
    "DROP TABLE IF EXISTS published.wahlen_council_elsewhere",
    "DROP TABLE IF EXISTS published.wahlen_council_change",
    "DROP TABLE IF EXISTS published.wahlen_council_earlier",
    "DROP TABLE IF EXISTS published.wahlen_direct_vote_rule",
    "DROP TABLE IF EXISTS published.wahlen_direct_vote_count",
    "DROP TABLE IF EXISTS published.wahlen_direct_vote_result",
    "DROP TABLE IF EXISTS published.wahlen_direct_vote_option",
    "DROP TABLE IF EXISTS published.wahlen_direct_vote",
    "ALTER TABLE published.wahlen_reference_turnout DROP CONSTRAINT IF EXISTS ck_pub_wahlen_ref_turnout_reason_pair",
    "ALTER TABLE published.wahlen_reference_turnout DROP COLUMN IF EXISTS reason_en",
    "ALTER TABLE published.wahlen_reference_turnout DROP COLUMN IF EXISTS reason_de",
    "ALTER TABLE published.wahlen_seat DROP COLUMN IF EXISTS source_url",
    "ALTER TABLE published.wahlen_source DROP CONSTRAINT IF EXISTS ck_pub_wahlen_source_note_pair",
    "ALTER TABLE published.wahlen_source DROP COLUMN IF EXISTS note_en",
    "ALTER TABLE published.wahlen_source DROP COLUMN IF EXISTS note_de",
    "ALTER TABLE published.wahlen_election DROP CONSTRAINT IF EXISTS ck_pub_wahlen_election_references_reason_pair",
    "ALTER TABLE published.wahlen_election DROP COLUMN IF EXISTS references_reason_en",
    "ALTER TABLE published.wahlen_election DROP COLUMN IF EXISTS references_reason_de",
    "ALTER TABLE published.wahlen_election DROP CONSTRAINT IF EXISTS ck_pub_wahlen_election_places_unresolved_pair",
    "ALTER TABLE published.wahlen_election DROP COLUMN IF EXISTS places_unresolved_reason_en",
    "ALTER TABLE published.wahlen_election DROP COLUMN IF EXISTS places_unresolved_reason_de",
    "ALTER TABLE published.wahlen_gap DROP CONSTRAINT IF EXISTS ck_pub_wahlen_gap_contest",
    "ALTER TABLE published.wahlen_gap DROP COLUMN IF EXISTS contest",
    (
        "COMMENT ON COLUMN published.wahlen_unit.place_comparable IS "
        "'Whether the place assignment is comparable with the preceding election "
        "of the same kind; null when `place_slug` is null.'"
    ),
    "RESET ROLE",
)


def upgrade() -> None:
    """Extend published.wahlen_* with gap contests, direct votes, notes and council tables."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the tables and trailing columns added in revision 0046."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
