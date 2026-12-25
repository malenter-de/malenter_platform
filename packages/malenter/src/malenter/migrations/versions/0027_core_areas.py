"""Add core.area_level, core.area_relation and multi-scheme keys on core.area.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0027"
down_revision: str | Sequence[str] | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    # core.area_level
    """
    CREATE TABLE core.area_level (
        code text NOT NULL,
        hierarchy text NOT NULL CONSTRAINT ck_area_level_hierarchy CHECK (
            hierarchy IN ('administrative', 'electoral')
        ),
        description text NOT NULL,
        PRIMARY KEY (code)
    )
    """,
    (
        "COMMENT ON TABLE core.area_level IS "
        '\'The kinds of area the platform knows (ARCHITECTURE.md, "Areas and levels"). '
        "A code list, filled by the migration; an instance adds none.'"
    ),
    (
        "COMMENT ON COLUMN core.area_level.code IS "
        "'`country`, `state`, `district`, `amt`, `municipality`, `locality`, "
        "`federal_constituency`, `state_constituency`, `district_constituency`, "
        "`municipal_ward`, `polling_district`, `postal_district`.'"
    ),
    "COMMENT ON COLUMN core.area_level.hierarchy IS 'The hierarchy the kind belongs to.'",
    (
        "COMMENT ON COLUMN core.area_level.description IS "
        "'What an area of this kind is, in one sentence.'"
    ),
    """
    INSERT INTO core.area_level (code, hierarchy, description) VALUES
        ('country', 'administrative', 'A country at the top of the administrative hierarchy.'),
        ('state', 'administrative', 'A federal state (Land) within a country.'),
        ('district', 'administrative', 'A county or independent city (Kreis or kreisfreie Stadt) within a state.'),
        ('amt', 'administrative', 'A municipal association (Amt or Gemeindeverband) grouping municipalities within a district.'),
        ('municipality', 'administrative', 'A municipality (Gemeinde) with its own council and budget.'),
        ('locality', 'administrative', 'A village, district or named locality (Ortsteil) within a municipality.'),
        ('federal_constituency', 'electoral', 'A constituency (Wahlkreis) for a federal parliament election.'),
        ('state_constituency', 'electoral', 'A constituency (Wahlkreis) for a state parliament election.'),
        ('district_constituency', 'electoral', 'A constituency (Wahlkreis) for a county council election.'),
        ('municipal_ward', 'electoral', 'A ward (Wahlkreis) for a municipal council election.'),
        ('polling_district', 'electoral', 'A polling district (Urnenwahlbezirk) where voters cast ballots in person.'),
        ('postal_district', 'electoral', 'A postal voting district (Briefwahlbezirk) where postal ballots are counted.')
    """,
    # Fail with a sentence naming duplicate rows if two existing core.area rows share (ars, valid_from),
    # treating NULL valid_from as a value. Nothing is merged or deleted.
    """
    DO $$
    DECLARE
        dup_summary text;
    BEGIN
        SELECT string_agg(
            format(
                '(ars=%s, valid_from=%s, ids=[%s])',
                ars,
                COALESCE(valid_from::text, 'NULL'),
                ids
            ),
            ', '
            ORDER BY ars, valid_from NULLS FIRST
        )
        INTO dup_summary
        FROM (
            SELECT
                ars,
                valid_from,
                string_agg(id::text, ',' ORDER BY id) AS ids
            FROM core.area
            GROUP BY ars, valid_from
            HAVING count(*) > 1
        ) AS duplicates;

        IF dup_summary IS NOT NULL THEN
            RAISE EXCEPTION
                'Cannot upgrade migration 0027: duplicate core.area rows share (ars, valid_from): %.',
                dup_summary;
        END IF;
    END
    $$
    """,
    # core.area: append key_scheme and key, backfill existing rows, and tighten constraints
    "ALTER TABLE core.area ADD COLUMN key_scheme text",
    "ALTER TABLE core.area ADD COLUMN key text",
    "UPDATE core.area SET key_scheme = 'ars', key = ars::text",
    "ALTER TABLE core.area ALTER COLUMN key_scheme SET NOT NULL",
    "ALTER TABLE core.area ALTER COLUMN key SET NOT NULL",
    "ALTER TABLE core.area ALTER COLUMN ars DROP NOT NULL",
    "ALTER TABLE core.area DROP CONSTRAINT IF EXISTS ck_area_level",
    "ALTER TABLE core.area DROP CONSTRAINT IF EXISTS area_ars_valid_from_key",
    (
        "ALTER TABLE core.area ADD CONSTRAINT fk_area_level "
        "FOREIGN KEY (level) REFERENCES core.area_level (code)"
    ),
    """
    ALTER TABLE core.area
    ADD CONSTRAINT ck_area_key_scheme CHECK (
        key_scheme IN ('ars', 'ags', 'constituency', 'unit', 'local')
    )
    """,
    "ALTER TABLE core.area ADD CONSTRAINT ck_area_key_non_empty CHECK (btrim(key) <> '')",
    """
    ALTER TABLE core.area
    ADD CONSTRAINT ck_area_ars_key_consistency CHECK (
        (key_scheme = 'ars' AND ars IS NOT NULL AND key = ars::text AND char_length(key) = 12)
        OR (key_scheme <> 'ars' AND ars IS NULL)
    )
    """,
    """
    ALTER TABLE core.area
    ADD CONSTRAINT ck_area_level_ars CHECK (
        (level <> 'municipality' OR ars IS NOT NULL)
        AND (
            level NOT IN (
                'federal_constituency',
                'state_constituency',
                'district_constituency',
                'municipal_ward',
                'polling_district',
                'postal_district'
            )
            OR ars IS NULL
        )
    )
    """,
    """
    ALTER TABLE core.area
    ADD CONSTRAINT ck_area_valid_range CHECK (
        valid_from IS NULL OR valid_to IS NULL OR valid_from <= valid_to
    )
    """,
    """
    ALTER TABLE core.area
    ADD CONSTRAINT uq_area_key_scheme_key_valid_from
    UNIQUE NULLS NOT DISTINCT (key_scheme, key, valid_from)
    """,
    (
        "COMMENT ON TABLE core.area IS "
        "'One area and period of validity: the level is a reference to "
        "`core.area_level`, and the key may be another than the regional key. "
        "The unique key treats an empty `valid_from` as a value (`UNIQUE NULLS NOT "
        "DISTINCT`), because it names the area wherever the row''s number does not "
        "hold: in another database, a file, an answer.'"
    ),
    "COMMENT ON COLUMN core.area.level IS 'The kind of area.'",
    (
        "COMMENT ON COLUMN core.area.ars IS "
        "'The 12-digit regional key; null for an area that has none. Every "
        "existing row keeps its own.'"
    ),
    ("COMMENT ON COLUMN core.area.name IS 'The official name, or the name printed for the unit.'"),
    ("COMMENT ON COLUMN core.area.geom IS 'The area''s outline, where an official one is known.'"),
    (
        "COMMENT ON COLUMN core.area.key_scheme IS "
        "'What `key` is: `ars`, `ags`, `constituency` (the number its election "
        "gives it), `unit` (the number of a polling or postal district within "
        "one election), `local` (a slug of the instance''s own).'"
    ),
    (
        "COMMENT ON COLUMN core.area.key IS "
        "'The key in its scheme. A `unit` or `constituency` key carries the "
        "election''s slug in front, because the number alone means another area "
        "every few years. Existing rows get their `ars`.'"
    ),
    # core.area_relation
    """
    CREATE TABLE core.area_relation (
        parent_id integer NOT NULL REFERENCES core.area (id),
        child_id integer NOT NULL REFERENCES core.area (id),
        hierarchy text NOT NULL CONSTRAINT ck_area_relation_hierarchy CHECK (
            hierarchy IN ('administrative', 'federal', 'european', 'state', 'district', 'municipal')
        ),
        valid_from date,
        valid_to date,
        PRIMARY KEY (parent_id, child_id, hierarchy),
        CONSTRAINT ck_area_relation_no_self_parent CHECK (parent_id <> child_id),
        CONSTRAINT ck_area_relation_valid_range CHECK (
            valid_from IS NULL OR valid_to IS NULL OR valid_from <= valid_to
        )
    )
    """,
    (
        "COMMENT ON TABLE core.area_relation IS "
        "'One area lies in another within one named hierarchy and for a time. A "
        "polling district lies in the municipality, a municipality in its "
        "constituency. What merely overlaps has no row.'"
    ),
    "COMMENT ON COLUMN core.area_relation.parent_id IS 'The larger area.'",
    "COMMENT ON COLUMN core.area_relation.child_id IS 'The area within it.'",
    (
        "COMMENT ON COLUMN core.area_relation.hierarchy IS "
        "'`administrative`, or the kind of election whose division it is.'"
    ),
    (
        "COMMENT ON COLUMN core.area_relation.valid_from IS "
        "'First day; null when unknown or since ever.'"
    ),
    "COMMENT ON COLUMN core.area_relation.valid_to IS 'Last day; null while it holds.'",
    # Narrow grant: malenter_loader may insert into core.area_relation (SELECT is inherited).
    "GRANT INSERT ON TABLE core.area_relation TO malenter_loader",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    """
    DO $$
    DECLARE
        rel_count integer;
        non_muni_count integer;
        non_muni_levels text;
    BEGIN
        SELECT count(*) INTO rel_count
        FROM core.area_relation;
        IF rel_count > 0 THEN
            RAISE EXCEPTION
                'Cannot downgrade migration 0027: % row(s) still exist in core.area_relation.',
                rel_count;
        END IF;

        SELECT
            count(*),
            string_agg(DISTINCT level, ', ' ORDER BY level)
        INTO non_muni_count, non_muni_levels
        FROM core.area
        WHERE level <> 'municipality' OR key_scheme <> 'ars' OR ars IS NULL;
        IF non_muni_count > 0 THEN
            RAISE EXCEPTION
                'Cannot downgrade migration 0027: % non-municipality row(s) exist in core.area (levels: %).',
                non_muni_count,
                non_muni_levels;
        END IF;
    END
    $$
    """,
    "REVOKE INSERT ON TABLE core.area_relation FROM malenter_loader",
    "DROP TABLE IF EXISTS core.area_relation",
    "ALTER TABLE core.area DROP CONSTRAINT IF EXISTS uq_area_key_scheme_key_valid_from",
    "ALTER TABLE core.area DROP CONSTRAINT IF EXISTS ck_area_valid_range",
    "ALTER TABLE core.area DROP CONSTRAINT IF EXISTS ck_area_level_ars",
    "ALTER TABLE core.area DROP CONSTRAINT IF EXISTS ck_area_ars_key_consistency",
    "ALTER TABLE core.area DROP CONSTRAINT IF EXISTS ck_area_key_non_empty",
    "ALTER TABLE core.area DROP CONSTRAINT IF EXISTS ck_area_key_scheme",
    "ALTER TABLE core.area DROP CONSTRAINT IF EXISTS fk_area_level",
    "ALTER TABLE core.area ALTER COLUMN ars SET NOT NULL",
    "ALTER TABLE core.area ADD CONSTRAINT ck_area_level CHECK (level IN ('municipality'))",
    "ALTER TABLE core.area ADD CONSTRAINT area_ars_valid_from_key UNIQUE (ars, valid_from)",
    "ALTER TABLE core.area DROP COLUMN IF EXISTS key",
    "ALTER TABLE core.area DROP COLUMN IF EXISTS key_scheme",
    (
        "COMMENT ON TABLE core.area IS 'One area and period of validity: a municipality today, "
        'later its villages, districts and electoral areas (ARCHITECTURE.md, "Areas and levels"). '
        "Seeded from the instance''s configuration.'"
    ),
    (
        "COMMENT ON COLUMN core.area.level IS "
        "'The kind of area. Further levels are added with the area model.'"
    ),
    (
        "COMMENT ON COLUMN core.area.ars IS "
        "'The official 12-digit regional key (Regionalschlüssel).'"
    ),
    "COMMENT ON COLUMN core.area.name IS 'The official name.'",
    "COMMENT ON COLUMN core.area.geom IS 'The area''s outline, where known.'",
    "DROP TABLE IF EXISTS core.area_level",
    "RESET ROLE",
)


def upgrade() -> None:
    """Create core.area_level and core.area_relation and extend core.area under malenter_owner."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert core.area_relation, core.area extensions and core.area_level when only municipalities exist."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
