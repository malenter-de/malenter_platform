"""Add published.wahlen_* tables for released election datasets.

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0037"
down_revision: str | Sequence[str] | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ELECTION_KINDS_SQL = (
    "'federal', 'european', 'state', 'district_council', 'municipal_council', "
    "'mayor', 'district_administrator', 'state_referendum', 'municipal_referendum'"
)
_CONTEST_KINDS_SQL = "'first_vote', 'second_vote', 'single', 'question'"
_RESULT_STATUSES_SQL = "'preliminary', 'final', 'corrected', 'unstated'"
_CHECK_NAMES_SQL = (
    "'votes_equal_valid', 'ballots_equal_voters', 'voters_within_entitled', "
    "'units_equal_total', 'second_source', 'places_complete', "
    "'options_mapped', 'election_kind', 'transcribed_twice'"
)

_DDL_STATEMENTS: tuple[str, ...] = (
    # Create tables under malenter_owner so they inherit published default privileges:
    # malenter_release SELECT/INSERT/UPDATE/DELETE, malenter_api SELECT, malenter_loader none.
    "SET LOCAL ROLE malenter_owner",
    f"""
    CREATE TABLE published.wahlen_election (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        slug text NOT NULL,
        kind text NOT NULL CONSTRAINT ck_pub_wahlen_election_kind CHECK (kind IN ({_ELECTION_KINDS_SQL})),
        election_date date NOT NULL,
        round smallint NOT NULL CONSTRAINT ck_pub_wahlen_election_round CHECK (round IN (1, 2)),
        title text NOT NULL,
        title_en text NOT NULL,
        coverage text NOT NULL CONSTRAINT ck_pub_wahlen_election_coverage CHECK (coverage IN ('districts', 'municipality', 'seats_only', 'share_only', 'none')),
        result_status text NOT NULL CONSTRAINT ck_pub_wahlen_election_result_status CHECK (result_status IN ({_RESULT_STATUSES_SQL})),
        runs_after_slug text,
        primary_source_id text NOT NULL,
        note_de text,
        note_en text,
        PRIMARY KEY (release_id, ars, slug),
        CONSTRAINT ck_pub_wahlen_election_note_pair CHECK (
            (note_de IS NULL AND note_en IS NULL)
            OR (note_de IS NOT NULL AND btrim(note_de) <> '' AND note_en IS NOT NULL AND btrim(note_en) <> '')
        )
    )
    """,
    f"""
    CREATE TABLE published.wahlen_option (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        election_slug text NOT NULL,
        contest_kind text NOT NULL CONSTRAINT ck_pub_wahlen_option_contest_kind CHECK (contest_kind IN ({_CONTEST_KINDS_SQL})),
        contest_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_option_cpos CHECK (contest_position >= 1),
        contest_leads boolean NOT NULL,
        votes_per_voter smallint CONSTRAINT ck_pub_wahlen_option_vpv CHECK (votes_per_voter IS NULL OR votes_per_voter >= 1),
        question text,
        option_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_option_opos CHECK (option_position >= 1),
        option_kind text NOT NULL CONSTRAINT ck_pub_wahlen_option_kind CHECK (option_kind IN ('list', 'candidate', 'answer', 'group')),
        printed_name text NOT NULL,
        printed_short text,
        source_column text NOT NULL,
        party_key text,
        party_name text,
        party_short_name text,
        party_kind text CONSTRAINT ck_pub_wahlen_option_party_kind CHECK (party_kind IS NULL OR party_kind IN ('party', 'voter_group')),
        party_successor_of text,
        PRIMARY KEY (release_id, ars, election_slug, contest_kind, contest_position, option_position)
    )
    """,
    """
    CREATE TABLE published.wahlen_place (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        place_slug text NOT NULL,
        area_key text NOT NULL,
        name text NOT NULL,
        position smallint NOT NULL CONSTRAINT ck_pub_wahlen_place_position CHECK (position >= 1),
        PRIMARY KEY (release_id, ars, place_slug)
    )
    """,
    """
    CREATE TABLE published.wahlen_unit (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        election_slug text NOT NULL,
        unit_key text NOT NULL,
        area_key text NOT NULL,
        unit_position integer NOT NULL CONSTRAINT ck_pub_wahlen_unit_position CHECK (unit_position >= 1),
        is_printed_total boolean NOT NULL,
        kind text NOT NULL CONSTRAINT ck_pub_wahlen_unit_kind CHECK (kind IN ('ballot_box', 'postal', 'municipality_part', 'total')),
        postal_mode text CONSTRAINT ck_pub_wahlen_unit_postal_mode CHECK (postal_mode IS NULL OR postal_mode IN ('included', 'separate', 'excluded')),
        number text,
        printed_name text,
        place_slug text,
        place_comparable boolean,
        place_break_reason_de text,
        place_break_reason_en text,
        place_evidence_de text,
        place_evidence_en text,
        source_ref text NOT NULL,
        PRIMARY KEY (release_id, ars, election_slug, unit_key),
        CONSTRAINT ck_pub_wahlen_unit_kind_postal_mode CHECK (
            (kind = 'ballot_box' AND (postal_mode IS NULL OR postal_mode IN ('included', 'separate')))
            OR (kind = 'postal' AND postal_mode IS NULL)
            OR kind = 'municipality_part'
            OR (kind = 'total' AND (postal_mode IS NULL OR postal_mode IN ('included', 'excluded')))
        )
    )
    """,
    f"""
    CREATE TABLE published.wahlen_turnout (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        election_slug text NOT NULL,
        unit_key text NOT NULL,
        contest_kind text NOT NULL CONSTRAINT ck_pub_wahlen_turnout_contest_kind CHECK (contest_kind IN ({_CONTEST_KINDS_SQL})),
        contest_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_turnout_cpos CHECK (contest_position >= 1),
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
        PRIMARY KEY (release_id, ars, election_slug, unit_key, contest_kind, contest_position),
        CONSTRAINT ck_pub_wahlen_turnout_non_negative CHECK (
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
    f"""
    CREATE TABLE published.wahlen_vote (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        election_slug text NOT NULL,
        unit_key text NOT NULL,
        contest_kind text NOT NULL CONSTRAINT ck_pub_wahlen_vote_contest_kind CHECK (contest_kind IN ({_CONTEST_KINDS_SQL})),
        contest_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_vote_cpos CHECK (contest_position >= 1),
        option_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_vote_opos CHECK (option_position >= 1),
        votes integer,
        printed_share numeric(9,6) CONSTRAINT ck_pub_wahlen_vote_printed_share CHECK (printed_share IS NULL OR (printed_share >= 0 AND printed_share <= 100)),
        negative_note text,
        PRIMARY KEY (release_id, ars, election_slug, unit_key, contest_kind, contest_position, option_position),
        CONSTRAINT ck_pub_wahlen_vote_non_negative CHECK (votes IS NULL OR votes >= 0 OR negative_note IS NOT NULL),
        CONSTRAINT ck_pub_wahlen_vote_note_only_negative CHECK (negative_note IS NULL OR votes < 0)
    )
    """,
    f"""
    CREATE TABLE published.wahlen_seat (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        election_slug text NOT NULL,
        contest_kind text NOT NULL CONSTRAINT ck_pub_wahlen_seat_contest_kind CHECK (contest_kind IN ({_CONTEST_KINDS_SQL})),
        contest_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_seat_cpos CHECK (contest_position >= 1),
        option_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_seat_opos CHECK (option_position >= 1),
        unit_key text,
        regular_seats smallint,
        awarded_seats smallint,
        seats smallint,
        direct_seats smallint,
        women smallint,
        men smallint,
        PRIMARY KEY (release_id, ars, election_slug, contest_kind, contest_position, option_position),
        CONSTRAINT ck_pub_wahlen_seat_non_negative CHECK (
            (regular_seats IS NULL OR regular_seats >= 0)
            AND (awarded_seats IS NULL OR awarded_seats >= 0)
            AND (seats IS NULL OR seats >= 0)
            AND (direct_seats IS NULL OR direct_seats >= 0)
            AND (women IS NULL OR women >= 0)
            AND (men IS NULL OR men >= 0)
        ),
        CONSTRAINT ck_pub_wahlen_seat_non_empty CHECK (
            seats IS NOT NULL OR direct_seats IS NOT NULL OR women IS NOT NULL OR men IS NOT NULL
        )
    )
    """,
    f"""
    CREATE TABLE published.wahlen_gap (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        position integer NOT NULL CONSTRAINT ck_pub_wahlen_gap_position CHECK (position >= 1),
        kind text NOT NULL CONSTRAINT ck_pub_wahlen_gap_kind CHECK (
            kind IN ({_ELECTION_KINDS_SQL})
        ),
        from_date date NOT NULL,
        to_date date NOT NULL,
        missing text NOT NULL CONSTRAINT ck_pub_wahlen_gap_missing CHECK (
            missing IN ('everything', 'votes', 'districts', 'places')
        ),
        note_de text NOT NULL,
        note_en text NOT NULL,
        PRIMARY KEY (release_id, ars, position),
        CONSTRAINT ck_pub_wahlen_gap_dates CHECK (to_date >= from_date)
    )
    """,
    f"""
    CREATE TABLE published.wahlen_date (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        position integer NOT NULL CONSTRAINT ck_pub_wahlen_date_position CHECK (position >= 1),
        kind text NOT NULL CONSTRAINT ck_pub_wahlen_date_kind CHECK (
            kind IN ({_ELECTION_KINDS_SQL})
        ),
        title_de text NOT NULL,
        title_en text NOT NULL,
        certainty text NOT NULL CONSTRAINT ck_pub_wahlen_date_certainty CHECK (
            certainty IN ('fixed', 'window', 'calculated', 'announced')
        ),
        year smallint NOT NULL CONSTRAINT ck_pub_wahlen_date_year CHECK (year >= 1900),
        when_de text NOT NULL,
        when_en text NOT NULL,
        from_date date,
        to_date date,
        note_de text,
        note_en text,
        source_url text NOT NULL,
        checked_on date NOT NULL,
        PRIMARY KEY (release_id, ars, position),
        CONSTRAINT ck_pub_wahlen_date_range CHECK (
            (from_date IS NULL AND to_date IS NULL)
            OR (from_date IS NOT NULL AND to_date IS NOT NULL AND to_date >= from_date)
        )
    )
    """,
    """
    CREATE TABLE published.wahlen_council (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        seat_position smallint NOT NULL CONSTRAINT ck_pub_wahlen_council_pos CHECK (
            seat_position >= 1
        ),
        election_slug text NOT NULL,
        as_of date NOT NULL,
        group_name text NOT NULL,
        party_key text,
        member_name text NOT NULL,
        role_de text,
        role_en text,
        since date,
        since_url text,
        profile_url text,
        source_url text NOT NULL,
        PRIMARY KEY (release_id, ars, seat_position),
        CONSTRAINT ck_pub_wahlen_council_since_pair CHECK (
            (since IS NULL AND since_url IS NULL)
            OR (since IS NOT NULL AND since_url IS NOT NULL)
        ),
        CONSTRAINT ck_pub_wahlen_council_role_pair CHECK (
            (role_de IS NULL AND role_en IS NULL)
            OR (role_de IS NOT NULL AND role_en IS NOT NULL)
        )
    )
    """,
    f"""
    CREATE TABLE published.wahlen_source (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        election_slug text NOT NULL,
        source_id text NOT NULL,
        core_source_id text NOT NULL,
        role text NOT NULL CONSTRAINT ck_pub_wahlen_source_role CHECK (role IN ('primary', 'second_source')),
        publisher text NOT NULL,
        title text NOT NULL,
        official_url text NOT NULL,
        sha256 char(64) NOT NULL,
        retrieved_on date NOT NULL,
        licence text,
        channel text NOT NULL CONSTRAINT ck_pub_wahlen_source_channel CHECK (channel IN ('official', 'archived', 'mirror', 'transcribed')),
        result_status text NOT NULL CONSTRAINT ck_pub_wahlen_source_result_status CHECK (result_status IN ({_RESULT_STATUSES_SQL})),
        reader text NOT NULL,
        load_version integer NOT NULL CONSTRAINT ck_pub_wahlen_source_version CHECK (load_version >= 1),
        PRIMARY KEY (release_id, ars, election_slug, source_id)
    )
    """,
    f"""
    CREATE TABLE published.wahlen_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        election_slug text NOT NULL,
        source_id text NOT NULL,
        name text NOT NULL CONSTRAINT ck_pub_wahlen_check_name CHECK (
            name IN ({_CHECK_NAMES_SQL})
        ),
        passed boolean,
        status text NOT NULL CONSTRAINT ck_pub_wahlen_check_status CHECK (
            status IN ('passed', 'failed', 'not_compared')
        ),
        accepted boolean NOT NULL,
        accepted_reason text,
        note text,
        PRIMARY KEY (release_id, ars, election_slug, source_id, name),
        CONSTRAINT ck_pub_wahlen_check_status_passed CHECK (
            (status = 'passed' AND passed IS TRUE)
            OR (status = 'failed' AND passed IS FALSE)
            OR (status = 'not_compared' AND passed IS NULL)
        ),
        CONSTRAINT ck_pub_wahlen_check_accepted_reason CHECK (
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
wahlen_election :: One released election or direct vote for a municipality, with coverage, result status, comparison predecessor and primary source reference.
wahlen_election.release_id :: The release the row belongs to.
wahlen_election.ars :: The municipality's 12-digit regional key.
wahlen_election.slug :: Stable address slug of the election, for example `bundestagswahl-2025`.
wahlen_election.kind :: Kind of election or direct vote.
wahlen_election.election_date :: Calendar day of the vote.
wahlen_election.round :: Ballot round (`1` for the main election, `2` for a run-off).
wahlen_election.title :: Official German name of the election.
wahlen_election.title_en :: English name of the election shown in answers.
wahlen_election.coverage :: Finest spatial and content coverage available in this release.
wahlen_election.result_status :: Effective result status matching `api/` (adopts `final` from an agreeing second source when the primary is `unstated`; per-file status is in `published.wahlen_source`).
wahlen_election.runs_after_slug :: Slug of the preceding election of the same kind used for comparisons; null for the first election or when a documented gap intervenes.
wahlen_election.primary_source_id :: Identifier of the primary source file matching `published.wahlen_source.source_id`.
wahlen_election.note_de :: Optional reader-facing German note on this election; null when none applies.
wahlen_election.note_en :: Optional reader-facing English note on this election; null when none applies.
wahlen_option :: One selectable ballot option of a contest in a released election, with its printed labels and mapped party or voter-group identity.
wahlen_option.release_id :: The release the row belongs to.
wahlen_option.ars :: The municipality's 12-digit regional key.
wahlen_option.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_option.contest_kind :: Contest kind on the ballot (`single` when a voter has one ballot without first and second vote).
wahlen_option.contest_position :: 1-based position of the contest on the ballot.
wahlen_option.contest_leads :: True for the contest shown first for this election (for example the second vote in a parliament election).
wahlen_option.votes_per_voter :: Votes per voter in this contest; null when unstated by the source.
wahlen_option.question :: Referendum question as printed on the ballot; null for elections without a question.
wahlen_option.option_position :: 1-based position of the option on the ballot or in the source file.
wahlen_option.option_kind :: Kind of selectable option (`group` for a printed sum such as `Wählergruppen`).
wahlen_option.printed_name :: Name of the list, candidate, answer or group as printed in the source (for a mayoral candidate, the printed name and nothing more).
wahlen_option.printed_short :: Short name as printed in the source; null when the source prints no short name.
wahlen_option.source_column :: Exact column heading or label as printed in the source file.
wahlen_option.party_key :: Stable party or voter-group identity key over time; null for an independent candidate, referendum answer or printed sum group.
wahlen_option.party_name :: Current or last official name of the mapped party identity; null when `party_key` is null.
wahlen_option.party_short_name :: Current or last short name of the mapped party identity; null when `party_key` is null.
wahlen_option.party_kind :: Whether the mapped identity is a party or a local voter group; null when `party_key` is null.
wahlen_option.party_successor_of :: Predecessor party key where kept apart; null when none applies or when `party_key` is null.
wahlen_place :: One reader-facing place of a municipality stable across elections, with its `core.area` local key and display order.
wahlen_place.release_id :: The release the row belongs to.
wahlen_place.ars :: The municipality's 12-digit regional key.
wahlen_place.place_slug :: Stable lowercase slug of the place used in portal addresses.
wahlen_place.area_key :: Natural `local` key in `core.area` (`<ars>:<place_slug>`).
wahlen_place.name :: Display name of the place as residents know it.
wahlen_place.position :: 1-based display order of the place in lists.
wahlen_unit :: One counted unit of a released election (polling district, postal district, municipality part or printed total) together with its place assignment and comparability notes.
wahlen_unit.release_id :: The release the row belongs to.
wahlen_unit.ars :: The municipality's 12-digit regional key.
wahlen_unit.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_unit.unit_key :: Stable natural key of the unit within this release (`<ars>:<slug>:<polling|postal>:<number>[:occ]` for districts, `<ars>:<slug>:part:<n>` for municipality parts, `<ars>:<slug>:total[:occ]` for printed totals).
wahlen_unit.area_key :: Natural key in `core.area` (`<ars>:<slug>:<polling|postal>:<number>[:occ]` for districts, `<ars>` for municipality parts and printed totals).
wahlen_unit.unit_position :: 1-based order of the unit in the primary reading.
wahlen_unit.is_printed_total :: True when the source printed this row as a total rather than a district.
wahlen_unit.kind :: Kind of counted unit.
wahlen_unit.postal_mode :: How postal votes relate to this unit; null for postal units and when the source does not state postal coverage.
wahlen_unit.number :: Unit number as printed in the source; null for a municipality part or a printed total without a number.
wahlen_unit.printed_name :: Unit name or polling room as printed in the source; null when unstated.
wahlen_unit.place_slug :: Place slug matching `published.wahlen_place.place_slug`; null for postal units, municipality parts, printed totals or elections declared unresolved for places.
wahlen_unit.place_comparable :: Whether the place assignment is comparable with the preceding election of the same kind; null when `place_slug` is null.
wahlen_unit.place_break_reason_de :: German explanation why the place is not comparable with the preceding election; null when comparable or when `place_slug` is null.
wahlen_unit.place_break_reason_en :: English explanation why the place is not comparable with the preceding election; null when comparable or when `place_slug` is null.
wahlen_unit.place_evidence_de :: German statement of the evidence backing the unit-to-place assignment; null when `place_slug` is null.
wahlen_unit.place_evidence_en :: English statement of the evidence backing the unit-to-place assignment; null when `place_slug` is null.
wahlen_unit.source_ref :: Exact line, row or page reference inside the primary source file.
wahlen_turnout :: Entitled voters, voters, invalid and valid counts per unit and contest in a released election. Unstated figures are null, never zero.
wahlen_turnout.release_id :: The release the row belongs to.
wahlen_turnout.ars :: The municipality's 12-digit regional key.
wahlen_turnout.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_turnout.unit_key :: Unit key matching `published.wahlen_unit.unit_key`.
wahlen_turnout.contest_kind :: Contest kind matching `published.wahlen_option.contest_kind`.
wahlen_turnout.contest_position :: 1-based position of the contest on the ballot.
wahlen_turnout.entitled :: Entitled voters (A); null when unstated by the source (for example postal districts).
wahlen_turnout.entitled_without_card :: Entitled voters without a polling card (A1); null when unstated.
wahlen_turnout.entitled_with_card :: Entitled voters with a polling card (Wahlschein, A2); null when unstated.
wahlen_turnout.entitled_added :: Entitled voters outside the register (A3); null when unstated.
wahlen_turnout.voters :: Voters (B); null when unstated.
wahlen_turnout.voters_without_card :: Ballot-box voters without a polling card (state B1); null when unstated.
wahlen_turnout.voters_with_card :: Voters with a polling card (federal B1); null when unstated.
wahlen_turnout.voters_ballot_box_with_card :: Ballot-box voters with a polling card (state B2a); null when unstated.
wahlen_turnout.voters_postal :: Postal voters counted in this unit (state B2b); null when unstated.
wahlen_turnout.invalid :: Invalid ballots or votes (C); null when unstated.
wahlen_turnout.valid :: Valid ballots or votes (D); null when unstated.
wahlen_vote :: Votes or printed share for one option in one unit and contest of a released election. An option that did not stand in a unit has no row; one that stood and got nothing has 0.
wahlen_vote.release_id :: The release the row belongs to.
wahlen_vote.ars :: The municipality's 12-digit regional key.
wahlen_vote.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_vote.unit_key :: Unit key matching `published.wahlen_unit.unit_key`.
wahlen_vote.contest_kind :: Contest kind matching `published.wahlen_option.contest_kind`.
wahlen_vote.contest_position :: 1-based position of the contest on the ballot.
wahlen_vote.option_position :: 1-based position of the option matching `published.wahlen_option.option_position`.
wahlen_vote.votes :: Votes as printed; null when the source gives a share only. Negative only when backed by `negative_note`.
wahlen_vote.printed_share :: Share as printed by the source when vote counts are absent; null whenever vote counts are given.
wahlen_vote.negative_note :: Message of the `negative_vote_count` reader note when `votes` is negative as printed; null for every non-negative or null count.
wahlen_seat :: Official seat allocation per election, contest and option in a released election. Exists without votes where sources print seats only.
wahlen_seat.release_id :: The release the row belongs to.
wahlen_seat.ars :: The municipality's 12-digit regional key.
wahlen_seat.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_seat.contest_kind :: Contest kind carrying the seat allocation.
wahlen_seat.contest_position :: 1-based position of the contest on the ballot.
wahlen_seat.option_position :: 1-based position of the option matching `published.wahlen_option.option_position`.
wahlen_seat.unit_key :: Unit key whose contest printed the seat table; null for seats-only readings without units.
wahlen_seat.regular_seats :: Regular statutory seats of the body as printed in the source; null when unstated.
wahlen_seat.awarded_seats :: Total seats awarded in this election as printed in the source; null when unstated.
wahlen_seat.seats :: Total seats won by this option as printed; null when the source prints only women and men or direct seats without a total column.
wahlen_seat.direct_seats :: Direct ward seats won by this option as printed; null when unstated.
wahlen_seat.women :: Seats held by women as printed; null when unstated.
wahlen_seat.men :: Seats held by men as printed; null when unstated.
wahlen_gap :: One documented data gap read from the instance's checked `gaps.toml` at release time, naming what is missing and why.
wahlen_gap.release_id :: The release the row belongs to.
wahlen_gap.ars :: The municipality's 12-digit regional key.
wahlen_gap.position :: 1-based deterministic order of the gap entry in the release.
wahlen_gap.kind :: Kind of election concerned.
wahlen_gap.from_date :: First election day covered by the gap.
wahlen_gap.to_date :: Last election day covered by the gap.
wahlen_gap.missing :: What is missing (`places` when districts exist but cannot be assigned to places).
wahlen_gap.note_de :: German explanation of what is known, what is missing and who was asked.
wahlen_gap.note_en :: English explanation of what is known, what is missing and who was asked.
wahlen_date :: One coming election read from the instance's checked `coming.toml` at release time, omitting dates already due on or before the release date.
wahlen_date.release_id :: The release the row belongs to.
wahlen_date.ars :: The municipality's 12-digit regional key.
wahlen_date.position :: 1-based chronological order matching the frozen coming-elections answer.
wahlen_date.kind :: Kind of coming election.
wahlen_date.title_de :: German title of the coming election.
wahlen_date.title_en :: English title of the coming election.
wahlen_date.certainty :: How certain the date is (`fixed` one day, `window` legal period, `calculated` from a term, `announced` year only).
wahlen_date.year :: Expected calendar year of the election.
wahlen_date.when_de :: German reader-facing timing phrase.
wahlen_date.when_en :: English reader-facing timing phrase.
wahlen_date.from_date :: Election day or start of the legal window; null when `certainty` is `announced`.
wahlen_date.to_date :: Election day or end of the legal window; null when `certainty` is `announced`.
wahlen_date.note_de :: Optional German explanatory note on the date; null when none applies.
wahlen_date.note_en :: Optional English explanatory note on the date; null when none applies.
wahlen_date.source_url :: Official page or statute the date follows from.
wahlen_date.checked_on :: Calendar day a person last checked `source_url`.
wahlen_council :: One seat of today's municipal council read from the instance's checked `council.toml` at release time. Holds public office data only: names, groups, offices and official links, never address, phone number or e-mail.
wahlen_council.release_id :: The release the row belongs to.
wahlen_council.ars :: The municipality's 12-digit regional key.
wahlen_council.seat_position :: 1-based position of the seat in the current council list.
wahlen_council.election_slug :: Slug of the municipal election this council came from.
wahlen_council.as_of :: Calendar day this council composition was checked.
wahlen_council.group_name :: Political group the member sits with.
wahlen_council.party_key :: Stable party or voter-group key of the group; null when unmapped.
wahlen_council.member_name :: Public name of the sitting council member as printed in official notices; never an address, telephone number or e-mail address.
wahlen_council.role_de :: German public office held in the council; null for ordinary seats.
wahlen_council.role_en :: English public office held in the council; null for ordinary seats.
wahlen_council.since :: Date of the election or official notice naming the member; null when no notice date is at hand.
wahlen_council.since_url :: Official notice URL backing `since`; null when `since` is null.
wahlen_council.profile_url :: Member's public page in the council's information system; null when none exists.
wahlen_council.source_url :: Official member-list URL checked on `as_of`.
wahlen_source :: One official election file read into this release (primary or independent second source), with publisher, address, SHA-256, retrieval date, licence and channel.
wahlen_source.release_id :: The release the row belongs to.
wahlen_source.ars :: The municipality's 12-digit regional key.
wahlen_source.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_source.source_id :: Stable per-file source identifier from the instance declaration.
wahlen_source.core_source_id :: Publisher source identifier matching `published.source.source_id`.
wahlen_source.role :: Whether this file supplied the released figures or served as a second-source check.
wahlen_source.publisher :: Name of the official publisher or returning officer.
wahlen_source.title :: Title of the official file read.
wahlen_source.official_url :: Publisher's own address of the file read; original files are not redistributed.
wahlen_source.sha256 :: SHA-256 hex digest of the archived file read.
wahlen_source.retrieved_on :: UTC calendar date the file was fetched from the publisher.
wahlen_source.licence :: SPDX licence identifier or declared terms of this file; null when unstated by the publisher.
wahlen_source.channel :: How the file was obtained (`official` publisher URL, web `archived` copy, `mirror` copy, or twice-checked `transcribed` scan).
wahlen_source.result_status :: Result status reported by this reading.
wahlen_source.reader :: Reader name and version that produced this reading.
wahlen_source.load_version :: Monotonic load version number from `wahlen.load`.
wahlen_check :: Outcome of one data, mapping or cross-source check recorded on a released election reading. Any accepted failed check carries its stated reason.
wahlen_check.release_id :: The release the row belongs to.
wahlen_check.ars :: The municipality's 12-digit regional key.
wahlen_check.election_slug :: Election slug matching `published.wahlen_election.slug`.
wahlen_check.source_id :: Source identifier matching `published.wahlen_source.source_id`.
wahlen_check.name :: Name of the check.
wahlen_check.passed :: True when passed, false when failed, null when not compared.
wahlen_check.status :: Explicit outcome of the check; a comparison made only in part counts as passed, the note says what was left out.
wahlen_check.accepted :: True when a failed check was accepted by the instance with a stated reason.
wahlen_check.accepted_reason :: Instance's stated reason when `accepted` is true; null otherwise.
wahlen_check.note :: Diagnostic details, mismatches or omitted comparisons; null when none.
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
    "DROP TABLE IF EXISTS published.wahlen_check",
    "DROP TABLE IF EXISTS published.wahlen_source",
    "DROP TABLE IF EXISTS published.wahlen_council",
    "DROP TABLE IF EXISTS published.wahlen_date",
    "DROP TABLE IF EXISTS published.wahlen_gap",
    "DROP TABLE IF EXISTS published.wahlen_seat",
    "DROP TABLE IF EXISTS published.wahlen_vote",
    "DROP TABLE IF EXISTS published.wahlen_turnout",
    "DROP TABLE IF EXISTS published.wahlen_unit",
    "DROP TABLE IF EXISTS published.wahlen_place",
    "DROP TABLE IF EXISTS published.wahlen_option",
    "DROP TABLE IF EXISTS published.wahlen_election",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create the published.wahlen_* tables under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the published.wahlen_* tables."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
