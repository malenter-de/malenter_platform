"""Initial schemas, declared tables, views and database roles.

Revision ID: 0001
Revises:
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Extension and schemas
    "CREATE EXTENSION IF NOT EXISTS postgis",
    "CREATE SCHEMA core",
    "CREATE SCHEMA haushalt",
    "CREATE SCHEMA intake",
    "CREATE SCHEMA published",
    # core.area
    """
    CREATE TABLE core.area (
        id serial NOT NULL,
        level text NOT NULL CONSTRAINT ck_area_level CHECK (level IN ('municipality')),
        ars char(12) NOT NULL,
        name text NOT NULL,
        valid_from date,
        valid_to date,
        geom geometry(MultiPolygon, 4326),
        PRIMARY KEY (id),
        UNIQUE (ars, valid_from)
    )
    """,
    (
        "COMMENT ON TABLE core.area IS 'One area and period of validity: a municipality today, "
        'later its villages, districts and electoral areas (ARCHITECTURE.md, "Areas and levels"). '
        "Seeded from the instance''s configuration.'"
    ),
    "COMMENT ON COLUMN core.area.id IS 'Key of the row, written by the database.'",
    (
        "COMMENT ON COLUMN core.area.level IS "
        "'The kind of area. Further levels are added with the area model.'"
    ),
    (
        "COMMENT ON COLUMN core.area.ars IS "
        "'The official 12-digit regional key (Regionalschlüssel).'"
    ),
    "COMMENT ON COLUMN core.area.name IS 'The official name.'",
    (
        "COMMENT ON COLUMN core.area.valid_from IS "
        "'First day the row is valid; null when unknown or since ever.'"
    ),
    ("COMMENT ON COLUMN core.area.valid_to IS 'Last day the row is valid; null while it is.'"),
    "COMMENT ON COLUMN core.area.geom IS 'The area''s outline, where known.'",
    # core.dataset
    """
    CREATE TABLE core.dataset (
        id text NOT NULL,
        title text NOT NULL,
        description text NOT NULL,
        licence text NOT NULL,
        cadence text NOT NULL CONSTRAINT ck_dataset_cadence CHECK (
            cadence IN ('yearly', 'daily', 'hourly', 'realtime')
        ),
        PRIMARY KEY (id)
    )
    """,
    "COMMENT ON TABLE core.dataset IS 'One dataset of the catalogue.'",
    "COMMENT ON COLUMN core.dataset.id IS 'The dataset''s id (`haushalt`).'",
    "COMMENT ON COLUMN core.dataset.title IS 'Its title, in the instance''s language.'",
    "COMMENT ON COLUMN core.dataset.description IS 'What it holds and where it comes from.'",
    (
        "COMMENT ON COLUMN core.dataset.licence IS "
        "'SPDX id of the licence it is released under (`CC-BY-4.0`).'"
    ),
    "COMMENT ON COLUMN core.dataset.cadence IS 'How often it changes.'",
    # core.source
    """
    CREATE TABLE core.source (
        id text NOT NULL,
        title text NOT NULL,
        publisher text NOT NULL,
        address text NOT NULL,
        licence text,
        terms text,
        PRIMARY KEY (id)
    )
    """,
    (
        "COMMENT ON TABLE core.source IS "
        "'One source the platform reads, as its `sources/` declaration names it.'"
    ),
    (
        "COMMENT ON COLUMN core.source.id IS "
        "'The source''s id, as in `instances/<instance>/sources/<id>.toml`.'"
    ),
    "COMMENT ON COLUMN core.source.title IS 'What the source is.'",
    "COMMENT ON COLUMN core.source.publisher IS 'Who publishes it.'",
    "COMMENT ON COLUMN core.source.address IS 'Where it is read from.'",
    (
        "COMMENT ON COLUMN core.source.licence IS "
        "'The licence the publisher names; null when none is named.'"
    ),
    (
        "COMMENT ON COLUMN core.source.terms IS "
        "'What was found about the terms of use, and when it was read.'"
    ),
    # core.document
    """
    CREATE TABLE core.document (
        id serial NOT NULL,
        source_id text NOT NULL REFERENCES core.source (id),
        kind text NOT NULL,
        title text NOT NULL,
        official_url text NOT NULL,
        filename text NOT NULL,
        sha256 char(64) NOT NULL,
        bytes bigint NOT NULL,
        pages integer,
        fetched_at timestamptz NOT NULL,
        PRIMARY KEY (id),
        UNIQUE (sha256)
    )
    """,
    (
        "COMMENT ON TABLE core.document IS 'One original document a source delivered. "
        "The file itself is in the raw store and is never served; a reader is sent to "
        "`official_url`.'"
    ),
    "COMMENT ON COLUMN core.document.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN core.document.source_id IS 'The source it came from.'",
    (
        "COMMENT ON COLUMN core.document.kind IS 'What the document is, as the source''s "
        "declaration names kinds (`budget_plan`, `supplementary_budget`, ...).'"
    ),
    "COMMENT ON COLUMN core.document.title IS 'The title the publisher gives it.'",
    ("COMMENT ON COLUMN core.document.official_url IS 'The publisher''s own address of the file.'"),
    "COMMENT ON COLUMN core.document.filename IS 'The file''s name in the raw store.'",
    "COMMENT ON COLUMN core.document.sha256 IS 'SHA-256 of the file, lower-case hex.'",
    "COMMENT ON COLUMN core.document.bytes IS 'The file''s size.'",
    "COMMENT ON COLUMN core.document.pages IS 'Number of pages, for a PDF.'",
    "COMMENT ON COLUMN core.document.fetched_at IS 'When the file was fetched.'",
    # core.release
    """
    CREATE TABLE core.release (
        id serial NOT NULL,
        dataset_id text NOT NULL REFERENCES core.dataset (id),
        label text NOT NULL,
        released_at timestamptz NOT NULL,
        released_by text NOT NULL,
        note text,
        PRIMARY KEY (id),
        UNIQUE (dataset_id, label)
    )
    """,
    (
        "COMMENT ON TABLE core.release IS "
        "'One released version of a dataset. A person releases it; afterwards it never changes.'"
    ),
    "COMMENT ON COLUMN core.release.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN core.release.dataset_id IS 'The dataset released.'",
    (
        "COMMENT ON COLUMN core.release.label IS "
        "'The release''s name in paths and addresses: the date and a counter, `2026-12-17.1`.'"
    ),
    "COMMENT ON COLUMN core.release.released_at IS 'When it was released.'",
    "COMMENT ON COLUMN core.release.released_by IS 'Who released it.'",
    "COMMENT ON COLUMN core.release.note IS 'What changed against the release before.'",
    # haushalt.load
    """
    CREATE TABLE haushalt.load (
        id serial NOT NULL,
        document_id integer NOT NULL REFERENCES core.document (id),
        area_id integer NOT NULL REFERENCES core.area (id),
        plan_year integer NOT NULL,
        loaded_at timestamptz NOT NULL DEFAULT now(),
        parser text NOT NULL,
        parser_version text NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    (
        "COMMENT ON TABLE haushalt.load IS 'One reading of one budget document into the database. "
        "Rows are never overwritten: reading a document again is a new load, and the current one "
        "is the latest per document (view `haushalt.current_load`).'"
    ),
    "COMMENT ON COLUMN haushalt.load.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN haushalt.load.document_id IS 'The document read.'",
    "COMMENT ON COLUMN haushalt.load.area_id IS 'The municipality whose budget it is.'",
    "COMMENT ON COLUMN haushalt.load.plan_year IS 'The budget year the document plans.'",
    "COMMENT ON COLUMN haushalt.load.loaded_at IS 'When it was loaded (`default now()`).'",
    "COMMENT ON COLUMN haushalt.load.parser IS 'The package that read it.'",
    "COMMENT ON COLUMN haushalt.load.parser_version IS 'That package''s version.'",
    # haushalt.unit
    """
    CREATE TABLE haushalt.unit (
        id serial NOT NULL,
        load_id integer NOT NULL REFERENCES haushalt.load (id),
        slug text NOT NULL,
        level text NOT NULL,
        key text,
        code text,
        name text NOT NULL,
        parent_id integer REFERENCES haushalt.unit (id),
        PRIMARY KEY (id),
        UNIQUE (load_id, slug)
    )
    """,
    (
        "COMMENT ON TABLE haushalt.unit IS 'One budget unit as a plan prints it: a product, "
        "a budget group, a department or the whole budget. The structure belongs to its plan year; "
        "the same product may carry another key in another year, and a plan may print the same "
        "level and key below several units, so a unit is told apart by the units above it.'"
    ),
    "COMMENT ON COLUMN haushalt.unit.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN haushalt.unit.load_id IS 'The load it was read in.'",
    (
        "COMMENT ON COLUMN haushalt.unit.slug IS 'The unit in a form for addresses, unique within "
        "its plan: level and key in lower case, every run of other characters than a-z and 0-9 a "
        "hyphen (`produktbudget-120101`). Where a plan prints the same level and key below several "
        "units, the key of the unit above stands in front (`1203-produktgruppe-551`).'"
    ),
    (
        "COMMENT ON COLUMN haushalt.unit.level IS 'The level word as printed "
        "(`Produktbudget`, `Budgetgruppe`, `Sachbereichs- / Sonderbudget`).'"
    ),
    "COMMENT ON COLUMN haushalt.unit.key IS 'The unit''s own key as printed.'",
    (
        "COMMENT ON COLUMN haushalt.unit.code IS "
        "'Its code in the state''s product framework, where printed (`1.1.1.20`).'"
    ),
    "COMMENT ON COLUMN haushalt.unit.name IS 'Its name as printed.'",
    (
        "COMMENT ON COLUMN haushalt.unit.parent_id IS "
        "'The unit the page names directly above it; null at the top.'"
    ),
    # haushalt.plan_table
    """
    CREATE TABLE haushalt.plan_table (
        id serial NOT NULL,
        load_id integer NOT NULL REFERENCES haushalt.load (id),
        unit_id integer NOT NULL REFERENCES haushalt.unit (id),
        statement text NOT NULL CONSTRAINT ck_plan_table_statement CHECK (
            statement IN ('result', 'financial')
        ),
        part smallint NOT NULL,
        detailed boolean NOT NULL,
        pages integer[] NOT NULL,
        check_status text NOT NULL CONSTRAINT ck_plan_table_check_status CHECK (
            check_status IN ('exact', 'rounding', 'failed', 'incomplete')
        ),
        check_notes text,
        PRIMARY KEY (id),
        UNIQUE (load_id, unit_id, statement, part)
    )
    """,
    (
        "COMMENT ON TABLE haushalt.plan_table IS 'One partial plan of one unit: a result plan or "
        "a financial plan, over its pages. A plan may print a unit''s table twice, a summary and "
        "a detailed variant with accounts; `part` counts them in page order.'"
    ),
    "COMMENT ON COLUMN haushalt.plan_table.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN haushalt.plan_table.load_id IS 'The load it was read in.'",
    "COMMENT ON COLUMN haushalt.plan_table.unit_id IS 'The unit it belongs to.'",
    (
        "COMMENT ON COLUMN haushalt.plan_table.statement IS "
        "'Result plan (Teilergebnisplan) or financial plan (Teilfinanzplan).'"
    ),
    (
        "COMMENT ON COLUMN haushalt.plan_table.part IS "
        "'1 for the first table of this unit and statement, 2 for the next.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.plan_table.detailed IS "
        "'Whether rows are broken down into items.'"
    ),
    "COMMENT ON COLUMN haushalt.plan_table.pages IS 'The pages it stands on, counted from 1.'",
    (
        "COMMENT ON COLUMN haushalt.plan_table.check_status IS "
        "'What recomputing the printed totals found (packages/budget_pdf/README.md).'"
    ),
    (
        "COMMENT ON COLUMN haushalt.plan_table.check_notes IS "
        "'The differences and problems found, for a person.'"
    ),
    # haushalt.line
    """
    CREATE TABLE haushalt.line (
        id serial NOT NULL,
        table_id integer NOT NULL REFERENCES haushalt.plan_table (id),
        position integer NOT NULL,
        row_no integer NOT NULL,
        item_no text,
        breakdown boolean,
        is_total boolean NOT NULL,
        account_groups text[] NOT NULL,
        label text NOT NULL,
        page integer NOT NULL,
        PRIMARY KEY (id)
    )
    """,
    (
        "COMMENT ON TABLE haushalt.line IS 'One line of a partial plan: a numbered row of the "
        "model form, or an item below a row (an account, or a product in a department''s plan).'"
    ),
    "COMMENT ON COLUMN haushalt.line.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN haushalt.line.table_id IS 'The table it stands in.'",
    (
        "COMMENT ON COLUMN haushalt.line.position IS "
        "'Its place in the table, counted from 1 in reading order.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.row_no IS "
        "'The row''s number in the model form; for an item, the row it stands below.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.item_no IS 'The item''s number (an account such as "
        "`4012000`, a product such as `11184`); null for the row itself.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.line.breakdown IS 'For an item: true when the row is the sum "
        "of its items, false when the item merely follows a total row. Null for a row.'"
    ),
    ("COMMENT ON COLUMN haushalt.line.is_total IS 'Whether the row is a total of the model form.'"),
    ("COMMENT ON COLUMN haushalt.line.account_groups IS 'The account groups printed beside it.'"),
    "COMMENT ON COLUMN haushalt.line.label IS 'The label as printed.'",
    "COMMENT ON COLUMN haushalt.line.page IS 'The page it stands on.'",
    # haushalt.amount
    """
    CREATE TABLE haushalt.amount (
        line_id integer NOT NULL REFERENCES haushalt.line (id),
        column_no smallint NOT NULL,
        kind text NOT NULL CONSTRAINT ck_amount_kind CHECK (
            kind IN ('result', 'plan', 'commitment')
        ),
        fiscal_year integer,
        amount_eur bigint NOT NULL,
        PRIMARY KEY (line_id, column_no)
    )
    """,
    (
        "COMMENT ON TABLE haushalt.amount IS "
        "'One printed amount of a line, in one column of its table.'"
    ),
    "COMMENT ON COLUMN haushalt.amount.line_id IS 'The line it belongs to.'",
    "COMMENT ON COLUMN haushalt.amount.column_no IS 'The column''s printed number.'",
    (
        "COMMENT ON COLUMN haushalt.amount.kind IS 'What the column holds: an actual result, a "
        "planned amount (the budget year, the year before or a planning year), or a commitment "
        "authorisation.'"
    ),
    (
        "COMMENT ON COLUMN haushalt.amount.fiscal_year IS "
        "'The year the amount is for; null for a commitment column.'"
    ),
    ("COMMENT ON COLUMN haushalt.amount.amount_eur IS 'The amount in whole euros, as printed.'"),
    # haushalt.current_load view
    """
    CREATE VIEW haushalt.current_load AS
    SELECT DISTINCT ON (document_id)
        id,
        document_id,
        area_id,
        plan_year,
        loaded_at,
        parser,
        parser_version
    FROM haushalt.load
    ORDER BY document_id, loaded_at DESC, id DESC
    """,
    "COMMENT ON VIEW haushalt.current_load IS 'The latest load per document_id from haushalt.load.'",
    # published.release
    """
    CREATE TABLE published.release (
        release_id integer NOT NULL,
        dataset_id text NOT NULL,
        label text NOT NULL,
        released_at timestamptz NOT NULL,
        licence text NOT NULL,
        ars char(12) NOT NULL,
        area_name text NOT NULL,
        note text,
        PRIMARY KEY (release_id),
        UNIQUE (dataset_id, label)
    )
    """,
    (
        "COMMENT ON TABLE published.release IS 'The releases the API can answer from, copied from "
        "`core.release` when a release is written, so that the API reads `published` and nothing "
        "else.'"
    ),
    (
        "COMMENT ON COLUMN published.release.release_id IS "
        "'The release''s key, as in `core.release.id`.'"
    ),
    "COMMENT ON COLUMN published.release.dataset_id IS 'The dataset released (`haushalt`).'",
    (
        "COMMENT ON COLUMN published.release.label IS "
        "'The release''s name in paths and addresses, `2026-12-17.1`.'"
    ),
    "COMMENT ON COLUMN published.release.released_at IS 'When it was released.'",
    (
        "COMMENT ON COLUMN published.release.licence IS "
        "'SPDX id of the licence the data is released under.'"
    ),
    (
        "COMMENT ON COLUMN published.release.ars IS "
        "'The regional key of the municipality the release is about.'"
    ),
    ("COMMENT ON COLUMN published.release.area_name IS 'That municipality''s official name.'"),
    "COMMENT ON COLUMN published.release.note IS 'What changed against the release before.'",
    # published.haushalt_document
    """
    CREATE TABLE published.haushalt_document (
        release_id integer NOT NULL REFERENCES core.release (id),
        plan_year integer NOT NULL,
        kind text NOT NULL,
        title text NOT NULL,
        official_url text NOT NULL,
        sha256 char(64) NOT NULL,
        pages integer NOT NULL,
        fetched_at timestamptz NOT NULL,
        tables integer NOT NULL,
        held_back integer NOT NULL,
        PRIMARY KEY (release_id, sha256)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_document IS 'The documents the released amounts were "
        "read from. The platform does not hand out the files; `official_url` is the publisher''s "
        "own address.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.release_id IS "
        "'The release the row belongs to.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.plan_year IS "
        "'The budget year the document plans.'"
    ),
    "COMMENT ON COLUMN published.haushalt_document.kind IS 'What the document is.'",
    ("COMMENT ON COLUMN published.haushalt_document.title IS 'The title the publisher gives it.'"),
    (
        "COMMENT ON COLUMN published.haushalt_document.official_url IS "
        "'The publisher''s own address of the file.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.sha256 IS "
        "'SHA-256 of the file that was read.'"
    ),
    "COMMENT ON COLUMN published.haushalt_document.pages IS 'Its number of pages.'",
    "COMMENT ON COLUMN published.haushalt_document.fetched_at IS 'When the file was fetched.'",
    (
        "COMMENT ON COLUMN published.haushalt_document.tables IS "
        "'Number of tables released from it.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_document.held_back IS 'Number of tables read from "
        "it but not released because their check failed or was incomplete.'"
    ),
    # published.haushalt_unit
    """
    CREATE TABLE published.haushalt_unit (
        release_id integer NOT NULL REFERENCES core.release (id),
        plan_year integer NOT NULL,
        slug text NOT NULL,
        level text NOT NULL,
        key text,
        code text,
        name text NOT NULL,
        parent_slug text,
        PRIMARY KEY (release_id, plan_year, slug)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_unit IS "
        "'The budget units of each released plan, with their place in its structure.'"
    ),
    ("COMMENT ON COLUMN published.haushalt_unit.release_id IS 'The release the row belongs to.'"),
    "COMMENT ON COLUMN published.haushalt_unit.plan_year IS 'The budget year of the plan.'",
    (
        "COMMENT ON COLUMN published.haushalt_unit.slug IS "
        "'Level and key in a form for addresses (`haushalt.unit.slug`).'"
    ),
    "COMMENT ON COLUMN published.haushalt_unit.level IS 'The level word as printed.'",
    "COMMENT ON COLUMN published.haushalt_unit.key IS 'The unit''s own key as printed.'",
    (
        "COMMENT ON COLUMN published.haushalt_unit.code IS "
        "'Its code in the state''s product framework, where printed.'"
    ),
    "COMMENT ON COLUMN published.haushalt_unit.name IS 'Its name as printed.'",
    (
        "COMMENT ON COLUMN published.haushalt_unit.parent_slug IS "
        "'The unit directly above it; null at the top.'"
    ),
    # published.haushalt_amount
    """
    CREATE TABLE published.haushalt_amount (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        plan_year integer NOT NULL,
        statement text NOT NULL CONSTRAINT ck_haushalt_amount_statement CHECK (
            statement IN ('result', 'financial')
        ),
        unit_slug text NOT NULL,
        part smallint NOT NULL,
        position integer NOT NULL,
        row_no integer NOT NULL,
        item_no text,
        breakdown boolean,
        is_total boolean NOT NULL,
        account_groups text[] NOT NULL,
        label text NOT NULL,
        column_no smallint NOT NULL,
        kind text NOT NULL CONSTRAINT ck_haushalt_amount_kind CHECK (
            kind IN ('result', 'plan', 'commitment')
        ),
        fiscal_year integer,
        amount_eur bigint NOT NULL,
        check_status text NOT NULL CONSTRAINT ck_haushalt_amount_check_status CHECK (
            check_status IN ('exact', 'rounding')
        ),
        document_sha256 char(64) NOT NULL,
        page integer NOT NULL,
        PRIMARY KEY (release_id, plan_year, statement, unit_slug, part, position, column_no)
    )
    """,
    (
        "COMMENT ON TABLE published.haushalt_amount IS 'The released amounts of the budget, one "
        "row per amount with everything needed to read it alone. Written by the release and "
        "nothing else; holds only tables whose check is `exact` or `rounding`.'"
    ),
    ("COMMENT ON COLUMN published.haushalt_amount.release_id IS 'The release the row belongs to.'"),
    "COMMENT ON COLUMN published.haushalt_amount.ars IS 'The municipality''s regional key.'",
    (
        "COMMENT ON COLUMN published.haushalt_amount.plan_year IS "
        "'The budget year of the plan the amount is printed in.'"
    ),
    ("COMMENT ON COLUMN published.haushalt_amount.statement IS 'Result plan or financial plan.'"),
    (
        "COMMENT ON COLUMN published.haushalt_amount.unit_slug IS "
        "'The unit, as in `published.haushalt_unit`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.part IS "
        "'1 for the unit''s first table of this statement, 2 for a second, detailed one.'"
    ),
    "COMMENT ON COLUMN published.haushalt_amount.position IS 'The line''s place in its table.'",
    (
        "COMMENT ON COLUMN published.haushalt_amount.row_no IS "
        "'The row''s number in the model form; for an item, the row it stands below.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.item_no IS "
        "'The item''s number; null for the row itself.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.breakdown IS "
        "'For an item: whether the row is the sum of its items.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.is_total IS "
        "'Whether the row is a total of the model form.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.account_groups IS "
        "'The account groups printed beside the line.'"
    ),
    "COMMENT ON COLUMN published.haushalt_amount.label IS 'The label as printed.'",
    ("COMMENT ON COLUMN published.haushalt_amount.column_no IS 'The column''s printed number.'"),
    (
        "COMMENT ON COLUMN published.haushalt_amount.kind IS "
        "'Actual result, planned amount or commitment authorisation.'"
    ),
    "COMMENT ON COLUMN published.haushalt_amount.fiscal_year IS 'The year the amount is for.'",
    (
        "COMMENT ON COLUMN published.haushalt_amount.amount_eur IS "
        "'The amount in whole euros, as printed.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.check_status IS "
        "'What recomputing the table''s totals found.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.document_sha256 IS "
        "'SHA-256 of the document, as in `published.haushalt_document`.'"
    ),
    (
        "COMMENT ON COLUMN published.haushalt_amount.page IS "
        "'The page of the document the amount stands on.'"
    ),
    # Roles (NOLOGIN, created if missing)
    """
    DO $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'malenter_loader') THEN
            CREATE ROLE malenter_loader NOLOGIN;
        END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'malenter_release') THEN
            CREATE ROLE malenter_release NOLOGIN;
        END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'malenter_api') THEN
            CREATE ROLE malenter_api NOLOGIN;
        END IF;
    END
    $$
    """,
    # Revoke default PUBLIC privileges on the four schemas, any other non-system schemas
    # (public, topology, tiger, ...), and TEMPORARY on the database so malenter_api has
    # no inherited rights outside published.
    "REVOKE ALL ON SCHEMA core, haushalt, intake, published FROM PUBLIC",
    "REVOKE ALL ON ALL TABLES IN SCHEMA core, haushalt, intake, published FROM PUBLIC",
    "REVOKE ALL ON ALL SEQUENCES IN SCHEMA core, haushalt, intake, published FROM PUBLIC",
    """
    DO $$
    DECLARE
        schema_name text;
    BEGIN
        FOR schema_name IN
            SELECT nspname
            FROM pg_namespace
            WHERE nspname NOT IN ('pg_catalog', 'information_schema')
              AND left(nspname, 3) <> 'pg_'
        LOOP
            EXECUTE 'REVOKE ALL ON SCHEMA ' || quote_ident(schema_name) || ' FROM PUBLIC';
        END LOOP;
        EXECUTE 'REVOKE TEMPORARY ON DATABASE ' || quote_ident(current_database()) || ' FROM PUBLIC';
    END
    $$
    """,
    # malenter_loader: reads core (and public for PostGIS); writes core.source, core.document, haushalt, intake; no right in published
    "GRANT USAGE ON SCHEMA public TO malenter_loader",
    "GRANT USAGE ON SCHEMA core TO malenter_loader",
    "GRANT SELECT ON ALL TABLES IN SCHEMA core TO malenter_loader",
    "GRANT INSERT, UPDATE, DELETE ON TABLE core.source, core.document TO malenter_loader",
    "GRANT USAGE, SELECT ON SEQUENCE core.document_id_seq TO malenter_loader",
    "GRANT USAGE ON SCHEMA haushalt TO malenter_loader",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA haushalt TO malenter_loader",
    "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA haushalt TO malenter_loader",
    "GRANT USAGE ON SCHEMA intake TO malenter_loader",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA intake TO malenter_loader",
    "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA intake TO malenter_loader",
    # malenter_release: reads core, haushalt (and public for PostGIS); writes core.release and published
    "GRANT USAGE ON SCHEMA public TO malenter_release",
    "GRANT USAGE ON SCHEMA core TO malenter_release",
    "GRANT SELECT ON ALL TABLES IN SCHEMA core TO malenter_release",
    "GRANT INSERT, UPDATE, DELETE ON TABLE core.release TO malenter_release",
    "GRANT USAGE, SELECT ON SEQUENCE core.release_id_seq TO malenter_release",
    "GRANT USAGE ON SCHEMA haushalt TO malenter_release",
    "GRANT SELECT ON ALL TABLES IN SCHEMA haushalt TO malenter_release",
    "GRANT USAGE ON SCHEMA published TO malenter_release",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA published TO malenter_release",
    "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA published TO malenter_release",
    # malenter_api: USAGE on published and SELECT on its tables, nothing elsewhere
    "GRANT USAGE ON SCHEMA published TO malenter_api",
    "GRANT SELECT ON ALL TABLES IN SCHEMA published TO malenter_api",
    # Default privileges so tables added by later revisions inherit the schema grants
    "ALTER DEFAULT PRIVILEGES IN SCHEMA core GRANT SELECT ON TABLES TO malenter_loader, malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt GRANT SELECT ON TABLES TO malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA intake GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA intake GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published GRANT USAGE, SELECT ON SEQUENCES TO malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published GRANT SELECT ON TABLES TO malenter_api",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP VIEW IF EXISTS haushalt.current_load",
    "DROP TABLE IF EXISTS published.haushalt_amount",
    "DROP TABLE IF EXISTS published.haushalt_unit",
    "DROP TABLE IF EXISTS published.haushalt_document",
    "DROP TABLE IF EXISTS published.release",
    "DROP TABLE IF EXISTS haushalt.amount",
    "DROP TABLE IF EXISTS haushalt.line",
    "DROP TABLE IF EXISTS haushalt.plan_table",
    "DROP TABLE IF EXISTS haushalt.unit",
    "DROP TABLE IF EXISTS haushalt.load",
    "DROP TABLE IF EXISTS core.release",
    "DROP TABLE IF EXISTS core.document",
    "DROP TABLE IF EXISTS core.source",
    "DROP TABLE IF EXISTS core.dataset",
    "DROP TABLE IF EXISTS core.area",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published REVOKE SELECT ON TABLES FROM malenter_api",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA published REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA intake REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA intake REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt REVOKE SELECT ON TABLES FROM malenter_release",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA haushalt REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA core REVOKE SELECT ON TABLES FROM malenter_loader, malenter_release",
    "DROP SCHEMA IF EXISTS published",
    "DROP SCHEMA IF EXISTS intake",
    "DROP SCHEMA IF EXISTS haushalt",
    "DROP SCHEMA IF EXISTS core",
)


def upgrade() -> None:
    """Create the initial schemas, tables, view, roles and grants."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the tables, view and schemas; keep roles and the PostGIS extension."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
