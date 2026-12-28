"""Add wahlen.reference_* and published.wahlen_reference* tables and official-total check.

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0041"
down_revision: str | Sequence[str] | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ELECTION_KINDS_SQL = (
    "'federal', 'european', 'state', 'district_council', 'municipal_council', "
    "'mayor', 'district_administrator', 'state_referendum', 'municipal_referendum'"
)
_CONTEST_KINDS_SQL = "'first_vote', 'second_vote', 'single', 'question'"
_RESULT_STATUSES_SQL = "'preliminary', 'final', 'corrected', 'unstated'"
_REF_BASES_SQL = "'all', 'ballot_box', 'postal'"
_OLD_CHECK_NAMES_SQL = (
    "'votes_equal_valid', 'ballots_equal_voters', 'voters_within_entitled', "
    "'units_equal_total', 'second_source', 'places_complete', "
    "'options_mapped', 'election_kind', 'transcribed_twice'"
)
_NEW_CHECK_NAMES_SQL = f"{_OLD_CHECK_NAMES_SQL}, 'reference_official_total'"

_DDL_STATEMENTS: tuple[str, ...] = (
    # Create tables under malenter_owner so wahlen.* inherits loader RW + release R
    # and published.* inherits release RW + api R + loader none.
    "SET LOCAL ROLE malenter_owner",
    f"""
    CREATE TABLE wahlen.reference_load (
        id serial NOT NULL,
        election_kind text NOT NULL CONSTRAINT ck_wahlen_ref_load_election_kind CHECK (
            election_kind IN ({_ELECTION_KINDS_SQL})
        ),
        election_date date NOT NULL,
        round smallint NOT NULL CONSTRAINT ck_wahlen_ref_load_round CHECK (round IN (1, 2)),
        area_id integer NOT NULL REFERENCES core.area (id),
        area_level text NOT NULL CONSTRAINT ck_wahlen_ref_load_area_level CHECK (
            area_level IN ('country', 'state')
        ),
        area_key text NOT NULL,
        area_name_de text NOT NULL,
        area_name_en text NOT NULL,
        document_id integer NOT NULL REFERENCES core.document (id),
        source_key text NOT NULL,
        sha256 char(64) NOT NULL,
        version integer NOT NULL CONSTRAINT ck_wahlen_ref_load_version CHECK (version >= 1),
        reader text NOT NULL,
        result_status text NOT NULL CONSTRAINT ck_wahlen_ref_load_result_status CHECK (
            result_status IN ({_RESULT_STATUSES_SQL})
        ),
        is_current boolean NOT NULL,
        loaded_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (id),
        UNIQUE (election_kind, election_date, round, area_id, document_id, version)
    )
    """,
    (
        "CREATE UNIQUE INDEX uq_wahlen_reference_load_current "
        "ON wahlen.reference_load (election_kind, election_date, round, area_id, sha256) "
        "WHERE is_current"
    ),
    f"""
    CREATE TABLE wahlen.reference_turnout (
        reference_load_id integer NOT NULL REFERENCES wahlen.reference_load (id),
        contest_kind text NOT NULL CONSTRAINT ck_wahlen_ref_turnout_contest_kind CHECK (
            contest_kind IN ({_CONTEST_KINDS_SQL})
        ),
        contest_position smallint NOT NULL CONSTRAINT ck_wahlen_ref_turnout_cpos CHECK (
            contest_position >= 1
        ),
        basis text NOT NULL CONSTRAINT ck_wahlen_ref_turnout_basis CHECK (
            basis IN ({_REF_BASES_SQL})
        ),
        districts integer NOT NULL CONSTRAINT ck_wahlen_ref_turnout_districts CHECK (districts >= 0),
        entitled integer,
        entitled_with_card integer,
        voters integer,
        voters_with_card integer,
        invalid integer,
        valid integer,
        PRIMARY KEY (reference_load_id, contest_kind, contest_position, basis),
        CONSTRAINT ck_wahlen_ref_turnout_non_negative CHECK (
            (entitled IS NULL OR entitled >= 0)
            AND (entitled_with_card IS NULL OR entitled_with_card >= 0)
            AND (voters IS NULL OR voters >= 0)
            AND (voters_with_card IS NULL OR voters_with_card >= 0)
            AND (invalid IS NULL OR invalid >= 0)
            AND (valid IS NULL OR valid >= 0)
        )
    )
    """,
    f"""
    CREATE TABLE wahlen.reference_vote (
        reference_load_id integer NOT NULL REFERENCES wahlen.reference_load (id),
        contest_kind text NOT NULL CONSTRAINT ck_wahlen_ref_vote_contest_kind CHECK (
            contest_kind IN ({_CONTEST_KINDS_SQL})
        ),
        contest_position smallint NOT NULL CONSTRAINT ck_wahlen_ref_vote_cpos CHECK (
            contest_position >= 1
        ),
        basis text NOT NULL CONSTRAINT ck_wahlen_ref_vote_basis CHECK (
            basis IN ({_REF_BASES_SQL})
        ),
        option_position smallint NOT NULL CONSTRAINT ck_wahlen_ref_vote_opos CHECK (
            option_position >= 1
        ),
        printed_name text NOT NULL,
        printed_short text,
        option_kind text NOT NULL CONSTRAINT ck_wahlen_ref_vote_option_kind CHECK (
            option_kind IN ('list', 'candidate', 'answer', 'group')
        ),
        party_key text REFERENCES wahlen.party (key),
        votes integer,
        PRIMARY KEY (reference_load_id, contest_kind, contest_position, basis, option_position)
    )
    """,
    """
    CREATE TABLE wahlen.reference_note (
        reference_load_id integer NOT NULL REFERENCES wahlen.reference_load (id),
        position integer NOT NULL CONSTRAINT ck_wahlen_ref_note_position CHECK (position >= 1),
        code text NOT NULL,
        message text NOT NULL,
        source_ref text,
        PRIMARY KEY (reference_load_id, position)
    )
    """,
    f"""
    CREATE TABLE published.wahlen_reference_turnout (
        release_id integer NOT NULL REFERENCES core.release (id),
        area_level text NOT NULL CONSTRAINT ck_pub_wahlen_ref_turnout_area_level CHECK (
            area_level IN ('country', 'state')
        ),
        area_key text NOT NULL,
        area_name_de text NOT NULL,
        area_name_en text NOT NULL,
        election_slug text NOT NULL,
        contest_kind text NOT NULL CONSTRAINT ck_pub_wahlen_ref_turnout_contest_kind CHECK (
            contest_kind IN ({_CONTEST_KINDS_SQL})
        ),
        contest_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_ref_turnout_cpos CHECK (
            contest_position >= 1
        ),
        basis text NOT NULL CONSTRAINT ck_pub_wahlen_ref_turnout_basis CHECK (
            basis IN ({_REF_BASES_SQL})
        ),
        districts integer NOT NULL CONSTRAINT ck_pub_wahlen_ref_turnout_districts CHECK (
            districts >= 0
        ),
        entitled integer,
        with_card integer,
        voters integer,
        voters_with_card integer,
        invalid integer,
        valid integer,
        source_id text NOT NULL,
        sha256 char(64) NOT NULL,
        PRIMARY KEY (release_id, area_key, election_slug, contest_kind, contest_position, basis),
        CONSTRAINT ck_pub_wahlen_ref_turnout_non_negative CHECK (
            (entitled IS NULL OR entitled >= 0)
            AND (with_card IS NULL OR with_card >= 0)
            AND (voters IS NULL OR voters >= 0)
            AND (voters_with_card IS NULL OR voters_with_card >= 0)
            AND (invalid IS NULL OR invalid >= 0)
            AND (valid IS NULL OR valid >= 0)
        )
    )
    """,
    f"""
    CREATE TABLE published.wahlen_reference (
        release_id integer NOT NULL REFERENCES core.release (id),
        area_key text NOT NULL,
        election_slug text NOT NULL,
        contest_kind text NOT NULL CONSTRAINT ck_pub_wahlen_ref_contest_kind CHECK (
            contest_kind IN ({_CONTEST_KINDS_SQL})
        ),
        contest_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_ref_cpos CHECK (
            contest_position >= 1
        ),
        basis text NOT NULL CONSTRAINT ck_pub_wahlen_ref_basis CHECK (
            basis IN ({_REF_BASES_SQL})
        ),
        option_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_ref_opos CHECK (
            option_position >= 1
        ),
        party_key text,
        alliance_key text,
        printed_short text NOT NULL,
        votes integer,
        PRIMARY KEY (
            release_id, area_key, election_slug, contest_kind, contest_position,
            basis, option_position
        ),
        CONSTRAINT ck_pub_wahlen_ref_party_xor_alliance CHECK (
            NOT (party_key IS NOT NULL AND alliance_key IS NOT NULL)
        )
    )
    """,
    "ALTER TABLE wahlen.check DROP CONSTRAINT ck_wahlen_check_name",
    (
        "ALTER TABLE wahlen.check ADD CONSTRAINT ck_wahlen_check_name "
        f"CHECK (name IN ({_NEW_CHECK_NAMES_SQL}))"
    ),
    "ALTER TABLE published.wahlen_check DROP CONSTRAINT ck_pub_wahlen_check_name",
    (
        "ALTER TABLE published.wahlen_check ADD CONSTRAINT ck_pub_wahlen_check_name "
        f"CHECK (name IN ({_NEW_CHECK_NAMES_SQL}))"
    ),
)

_WAHLEN_COMMENTS = """
reference_load :: One loaded area-total snapshot of a larger reference area (country or state) for an election, shared across all municipalities in the database.
reference_load.id :: Key of the row, written by the database.
reference_load.election_kind :: Kind of election.
reference_load.election_date :: Calendar day of the vote.
reference_load.round :: Ballot round (1 main election, 2 run-off).
reference_load.area_id :: Reference area row in `core.area`.
reference_load.area_level :: Level of the reference area.
reference_load.area_key :: Official key of the reference area.
reference_load.area_name_de :: German name of the reference area.
reference_load.area_name_en :: English name of the reference area.
reference_load.document_id :: Source archive document in `core.document`.
reference_load.source_key :: Source identifier of the load that supplied this reference total.
reference_load.sha256 :: SHA-256 hex digest of the source file summed.
reference_load.version :: Monotonic version number per election, reference area and source file.
reference_load.reader :: Reader name and version that summed the archive.
reference_load.result_status :: Result status reported by the source file.
reference_load.is_current :: True for the active reference total of this election, area and source file.
reference_load.loaded_at :: When the row was written (`default now()`).
reference_turnout :: Aggregated turnout counts per contest and counting basis (`all`, `ballot_box`, `postal`) for one loaded reference area.
reference_turnout.reference_load_id :: The reference load.
reference_turnout.contest_kind :: Contest kind.
reference_turnout.contest_position :: 1-based position of the contest on the ballot.
reference_turnout.basis :: Counting basis.
reference_turnout.districts :: Number of district rows summed into this basis.
reference_turnout.entitled :: Entitled voters (A); null when omitted in any district.
reference_turnout.entitled_with_card :: Entitled voters with a polling card (A2); null when omitted.
reference_turnout.voters :: Voters (B); null when omitted in any district.
reference_turnout.voters_with_card :: Voters with a polling card (B1); null when omitted.
reference_turnout.invalid :: Invalid ballots or votes; null when omitted in any district.
reference_turnout.valid :: Valid ballots or votes; null when omitted in any district.
reference_vote :: Raw aggregated option votes per contest and counting basis for one loaded reference area (before alliance combining).
reference_vote.reference_load_id :: The reference load.
reference_vote.contest_kind :: Contest kind.
reference_vote.contest_position :: 1-based position of the contest.
reference_vote.basis :: Counting basis.
reference_vote.option_position :: 1-based position of the option in the contest.
reference_vote.printed_name :: Name of the option as printed in the source file.
reference_vote.printed_short :: Short name as printed; null when absent.
reference_vote.option_kind :: Kind of selectable option.
reference_vote.party_key :: Stable party key in `wahlen.party`; null when unaligned.
reference_vote.votes :: Total votes across the area on this basis; null when omitted in any district.
reference_note :: Diagnostic or data-description notes recorded when summing a reference archive.
reference_note.reference_load_id :: The reference load.
reference_note.position :: 1-based order of the note.
reference_note.code :: Machine-readable note code.
reference_note.message :: Human-readable explanation.
reference_note.source_ref :: Exact line or member reference where known; null for file-wide notes.
"""

_PUB_COMMENTS = """
wahlen_reference_turnout :: Released turnout totals for a larger reference area (country or state) per election, contest and counting basis.
wahlen_reference_turnout.release_id :: The release the row belongs to.
wahlen_reference_turnout.area_level :: Level of the reference area (`country` or `state`).
wahlen_reference_turnout.area_key :: Official key of the reference area.
wahlen_reference_turnout.area_name_de :: German name of the reference area.
wahlen_reference_turnout.area_name_en :: English name of the reference area.
wahlen_reference_turnout.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_reference_turnout.contest_kind :: Contest kind.
wahlen_reference_turnout.contest_position :: 1-based position of the contest.
wahlen_reference_turnout.basis :: Counting basis.
wahlen_reference_turnout.districts :: Number of district rows summed into this basis.
wahlen_reference_turnout.entitled :: Entitled voters (A); null when unstated or omitted in any district.
wahlen_reference_turnout.with_card :: Entitled voters with a polling card (A2); null when unstated or omitted.
wahlen_reference_turnout.voters :: Voters (B); null when omitted in any district.
wahlen_reference_turnout.voters_with_card :: Voters with a polling card (B1); null when omitted.
wahlen_reference_turnout.invalid :: Invalid ballots or votes; null when omitted in any district.
wahlen_reference_turnout.valid :: Valid ballots or votes; null when omitted in any district.
wahlen_reference_turnout.source_id :: Source identifier matching `published.wahlen_source.source_id`.
wahlen_reference_turnout.sha256 :: SHA-256 hex digest of the source file summed.
wahlen_reference :: Released option and alliance vote totals for a larger reference area per election, contest and counting basis (long form).
wahlen_reference.release_id :: The release the row belongs to.
wahlen_reference.area_key :: Official key of the reference area matching `published.wahlen_reference_turnout.area_key`.
wahlen_reference.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_reference.contest_kind :: Contest kind.
wahlen_reference.contest_position :: 1-based position of the contest.
wahlen_reference.basis :: Counting basis.
wahlen_reference.option_position :: 1-based display rank within this contest and basis (most votes first).
wahlen_reference.party_key :: Stable party key; null for an alliance or party-less option.
wahlen_reference.alliance_key :: Stable alliance key when member parties are summed once; null otherwise.
wahlen_reference.printed_short :: Printed short name of the party or alliance (for example `CDU/CSU`).
wahlen_reference.votes :: Total votes across the reference area on this basis; null when omitted in any district.
"""


def _comment_statements(schema: str, block: str) -> tuple[str, ...]:
    out: list[str] = []
    for line in block.strip().splitlines():
        target, text = line.split(" :: ", 1)
        kind = "COLUMN" if "." in target else "TABLE"
        escaped = text.replace("'", "''").replace(":", r"\:")
        out.append(f"COMMENT ON {kind} {schema}.{target} IS '{escaped}'")
    return tuple(out)


UPGRADE_STATEMENTS: tuple[str, ...] = (
    *_DDL_STATEMENTS,
    *_comment_statements("wahlen", _WAHLEN_COMMENTS),
    *_comment_statements("published", _PUB_COMMENTS),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "ALTER TABLE published.wahlen_check DROP CONSTRAINT ck_pub_wahlen_check_name",
    (
        "ALTER TABLE published.wahlen_check ADD CONSTRAINT ck_pub_wahlen_check_name "
        f"CHECK (name IN ({_OLD_CHECK_NAMES_SQL}))"
    ),
    "ALTER TABLE wahlen.check DROP CONSTRAINT ck_wahlen_check_name",
    (
        "ALTER TABLE wahlen.check ADD CONSTRAINT ck_wahlen_check_name "
        f"CHECK (name IN ({_OLD_CHECK_NAMES_SQL}))"
    ),
    "DROP TABLE IF EXISTS published.wahlen_reference",
    "DROP TABLE IF EXISTS published.wahlen_reference_turnout",
    "DROP TABLE IF EXISTS wahlen.reference_note",
    "DROP TABLE IF EXISTS wahlen.reference_vote",
    "DROP TABLE IF EXISTS wahlen.reference_turnout",
    "DROP TABLE IF EXISTS wahlen.reference_load",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create wahlen.reference_* and published.wahlen_reference* tables."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop wahlen.reference_* and published.wahlen_reference* tables and restore check constraint."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
