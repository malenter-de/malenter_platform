"""Add core.organisation, core.organisation_relation, beteiligungen schema and published tables.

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

UPGRADE_STATEMENTS: tuple[str, ...] = (
    # Create domain schema beteiligungen, lock out PUBLIC, assign owner, grant USAGE
    # and bind default privileges before creating tables.
    "CREATE SCHEMA beteiligungen",
    "REVOKE ALL ON SCHEMA beteiligungen FROM PUBLIC",
    "ALTER SCHEMA beteiligungen OWNER TO malenter_owner",
    "GRANT USAGE ON SCHEMA beteiligungen TO malenter_loader",
    "GRANT USAGE ON SCHEMA beteiligungen TO malenter_release",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA beteiligungen "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA beteiligungen "
        "GRANT USAGE, SELECT ON SEQUENCES TO malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA beteiligungen "
        "GRANT SELECT ON TABLES TO malenter_release"
    ),
    "SET LOCAL ROLE malenter_owner",
    # core.organisation
    r"""
    CREATE TABLE core.organisation (
        id serial NOT NULL,
        owner_area_id integer NOT NULL REFERENCES core.area (id),
        key text NOT NULL CONSTRAINT ck_organisation_key_slug CHECK (
            key ~ '^[a-z0-9]+(-[a-z0-9]+)*$'
        ),
        register_key text,
        kind text NOT NULL CONSTRAINT ck_organisation_kind CHECK (
            kind IN (
                'municipality',
                'municipal_enterprise',
                'public_institution',
                'company',
                'cooperative',
                'special_purpose_association',
                'special_fund'
            )
        ),
        name text NOT NULL CONSTRAINT ck_organisation_name_non_empty CHECK (name ~ '\S'),
        purpose_de text NOT NULL CONSTRAINT ck_organisation_purpose_de_non_empty CHECK (
            purpose_de ~ '\S'
        ),
        purpose_en text NOT NULL CONSTRAINT ck_organisation_purpose_en_non_empty CHECK (
            purpose_en ~ '\S'
        ),
        seat_area_id integer REFERENCES core.area (id),
        area_id integer REFERENCES core.area (id),
        valid_from date,
        valid_to date,
        PRIMARY KEY (id),
        CONSTRAINT uq_organisation_key_valid_from
            UNIQUE NULLS NOT DISTINCT (owner_area_id, key, valid_from),
        CONSTRAINT ck_organisation_valid_range CHECK (
            valid_from IS NULL OR valid_to IS NULL OR valid_from <= valid_to
        ),
        CONSTRAINT ck_organisation_municipality_area CHECK (
            (kind = 'municipality' AND area_id IS NOT NULL)
            OR (kind <> 'municipality' AND area_id IS NULL)
        )
    )
    """,
    "COMMENT ON TABLE core.organisation IS 'One organisation and period of validity in the core beside `core.area` (ARCHITECTURE.md, \"Organisations\"): municipalities, municipal enterprises without legal personality, institutions under public law, companies, cooperatives, special-purpose associations and special funds. Rows are scoped to the reporting instance (`owner_area_id`), and the unique key treats an empty `valid_from` as a value (`UNIQUE NULLS NOT DISTINCT`), because `(owner_area_id, key, valid_from)` names the organisation wherever the row''s surrogate id does not hold.'",
    "COMMENT ON COLUMN core.organisation.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN core.organisation.owner_area_id IS 'Reporting municipality area in `core.area` whose instance configuration owns this organisation row.'",
    "COMMENT ON COLUMN core.organisation.key IS 'Stable slug identifying the organisation within the instance (lowercase ASCII letters, digits and hyphens, for example `stadtwerke-aoer`).'",
    "COMMENT ON COLUMN core.organisation.register_key IS 'Official register court and register number where the organisation has one (for example `Amtsgericht Musterstadt, HRB 1234`); null where none applies.'",
    "COMMENT ON COLUMN core.organisation.kind IS 'State-neutral legal/organisational kind code. The label a federal state''s municipal law uses for each code lives in `haushaltsrecht`''s `StateProfile`.'",
    "COMMENT ON COLUMN core.organisation.name IS 'Official name of the organisation during this period of validity.'",
    "COMMENT ON COLUMN core.organisation.purpose_de IS 'Purpose or statutory remit of the organisation in German.'",
    "COMMENT ON COLUMN core.organisation.purpose_en IS 'Purpose or statutory remit of the organisation in English.'",
    "COMMENT ON COLUMN core.organisation.seat_area_id IS 'Area of the organisation''s seat in `core.area`, where known; null when seated outside the configured areas.'",
    "COMMENT ON COLUMN core.organisation.area_id IS 'Area represented by this organisation when `kind` is `municipality`; null for every other kind. Ties a municipality organisation to its row in `core.area`.'",
    "COMMENT ON COLUMN core.organisation.valid_from IS 'First day this period of validity holds; null when unknown or since ever.'",
    "COMMENT ON COLUMN core.organisation.valid_to IS 'Last day this period of validity holds; null while active.'",
    "GRANT SELECT, INSERT, UPDATE ON TABLE core.organisation TO malenter_loader",
    "GRANT USAGE, SELECT ON SEQUENCE core.organisation_id_seq TO malenter_loader",
    # core.organisation_relation
    """
    CREATE TABLE core.organisation_relation (
        id serial NOT NULL,
        owner_area_id integer NOT NULL REFERENCES core.area (id),
        holder_id integer NOT NULL REFERENCES core.organisation (id),
        held_id integer NOT NULL REFERENCES core.organisation (id),
        kind text NOT NULL CONSTRAINT ck_organisation_relation_kind CHECK (
            kind IN ('share', 'membership', 'successor')
        ),
        share_pct numeric(7,4) CONSTRAINT ck_organisation_relation_share_pct CHECK (
            share_pct IS NULL OR (share_pct >= 0 AND share_pct <= 100)
        ),
        capital_eur bigint,
        valid_from date,
        valid_to date,
        document_id integer REFERENCES core.document (id),
        source_note text,
        PRIMARY KEY (id),
        CONSTRAINT uq_organisation_relation_key
            UNIQUE NULLS NOT DISTINCT (owner_area_id, holder_id, held_id, kind, valid_from),
        CONSTRAINT ck_organisation_relation_no_self CHECK (holder_id <> held_id),
        CONSTRAINT ck_organisation_relation_valid_range CHECK (
            valid_from IS NULL OR valid_to IS NULL OR valid_from <= valid_to
        )
    )
    """,
    "COMMENT ON TABLE core.organisation_relation IS 'Directed relation between two organisations in `core.organisation` for a period of validity, scoped to the reporting instance (`owner_area_id`) (ARCHITECTURE.md, \"Organisations\"). Relations form a network, not a tree: an organisation may have several holders, a holding may hold subsidiaries of its own, and `successor` leads from a dissolved or transformed organisation (`holder_id`) to what followed it (`held_id`).'",
    "COMMENT ON COLUMN core.organisation_relation.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN core.organisation_relation.owner_area_id IS 'Reporting municipality area in `core.area` whose instance configuration owns this relation row.'",
    "COMMENT ON COLUMN core.organisation_relation.holder_id IS 'Holding organisation for `share` and `membership`, or predecessor organisation for `successor`.'",
    "COMMENT ON COLUMN core.organisation_relation.held_id IS 'Held organisation for `share` and `membership`, or successor organisation for `successor`.'",
    "COMMENT ON COLUMN core.organisation_relation.kind IS 'Kind of relation: `share` (equity/capital participation), `membership` (association or cooperative membership without share quota or alongside it), or `successor` (dissolution, merger or legal-form transformation leading from predecessor to successor).'",
    "COMMENT ON COLUMN core.organisation_relation.share_pct IS 'Holder''s share in percent (`0` to `100`, up to four decimal places); null where not applicable. Across overlapping `share` relations for the same held organisation, the sum never exceeds 100 %.'",
    "COMMENT ON COLUMN core.organisation_relation.capital_eur IS 'Holder''s share of nominal or subscribed capital in whole euros; null where not stated or not applicable.'",
    "COMMENT ON COLUMN core.organisation_relation.valid_from IS 'First day the relation holds; null when unknown or since ever.'",
    "COMMENT ON COLUMN core.organisation_relation.valid_to IS 'Last day the relation holds; null while active.'",
    "COMMENT ON COLUMN core.organisation_relation.document_id IS 'Archived source document proving this relation, where loaded.'",
    "COMMENT ON COLUMN core.organisation_relation.source_note IS 'Human-readable citation (document title, section and page) for the relation; used alongside or in place of `document_id`.'",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE core.organisation_relation TO malenter_loader",
    "GRANT USAGE, SELECT ON SEQUENCE core.organisation_relation_id_seq TO malenter_loader",
    # published.organisation
    """
    CREATE TABLE published.organisation (
        release_id integer NOT NULL REFERENCES core.release (id),
        key text NOT NULL,
        register_key text,
        kind text NOT NULL CONSTRAINT ck_published_organisation_kind CHECK (
            kind IN (
                'municipality',
                'municipal_enterprise',
                'public_institution',
                'company',
                'cooperative',
                'special_purpose_association',
                'special_fund'
            )
        ),
        kind_label_de text NOT NULL,
        kind_label_en text NOT NULL,
        name text NOT NULL,
        purpose_de text NOT NULL,
        purpose_en text NOT NULL,
        seat_area_key_scheme text,
        seat_area_key text,
        seat_area_name text,
        area_ars char(12),
        valid_from date,
        valid_to date,
        CONSTRAINT uq_published_organisation_key
            UNIQUE NULLS NOT DISTINCT (release_id, key, valid_from)
    )
    """,
    "COMMENT ON TABLE published.organisation IS 'Released counterpart of `core.organisation` for one dataset release, carrying the state-law labels of `kind` from `haushaltsrecht`''s `StateProfile` and natural area keys so `malenter_api` reads `published` and nothing else.'",
    "COMMENT ON COLUMN published.organisation.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.organisation.key IS 'Stable slug identifying the organisation within the instance.'",
    "COMMENT ON COLUMN published.organisation.register_key IS 'Official register court and number where known; null otherwise.'",
    "COMMENT ON COLUMN published.organisation.kind IS 'State-neutral organisation kind code.'",
    "COMMENT ON COLUMN published.organisation.kind_label_de IS 'German label used by the instance''s state law profile for `kind`.'",
    "COMMENT ON COLUMN published.organisation.kind_label_en IS 'English label used by the instance''s state law profile for `kind`.'",
    "COMMENT ON COLUMN published.organisation.name IS 'Official name of the organisation during this period of validity.'",
    "COMMENT ON COLUMN published.organisation.purpose_de IS 'Purpose or statutory remit of the organisation in German.'",
    "COMMENT ON COLUMN published.organisation.purpose_en IS 'Purpose or statutory remit of the organisation in English.'",
    "COMMENT ON COLUMN published.organisation.seat_area_key_scheme IS 'Key scheme of the seat area (`ars`, `local`, etc.), or null when unset.'",
    "COMMENT ON COLUMN published.organisation.seat_area_key IS 'Natural key of the seat area in `seat_area_key_scheme`, or null when unset.'",
    "COMMENT ON COLUMN published.organisation.seat_area_name IS 'Official name of the seat area, or null when unset.'",
    "COMMENT ON COLUMN published.organisation.area_ars IS '12-digit regional key of the municipality when `kind` is `municipality`; null otherwise.'",
    "COMMENT ON COLUMN published.organisation.valid_from IS 'First day this period of validity holds; null when unknown or since ever.'",
    "COMMENT ON COLUMN published.organisation.valid_to IS 'Last day this period of validity holds; null while active.'",
    # published.organisation_relation
    """
    CREATE TABLE published.organisation_relation (
        release_id integer NOT NULL REFERENCES core.release (id),
        holder_key text NOT NULL,
        held_key text NOT NULL,
        kind text NOT NULL CONSTRAINT ck_published_organisation_relation_kind CHECK (
            kind IN ('share', 'membership', 'successor')
        ),
        share_pct numeric(7,4) CONSTRAINT ck_published_organisation_relation_share_pct CHECK (
            share_pct IS NULL OR (share_pct >= 0 AND share_pct <= 100)
        ),
        capital_eur bigint,
        valid_from date,
        valid_to date,
        document_sha256 char(64),
        official_url text,
        source_note text,
        CONSTRAINT uq_published_organisation_relation_key
            UNIQUE NULLS NOT DISTINCT (release_id, holder_key, held_key, kind, valid_from),
        CONSTRAINT ck_published_organisation_relation_no_self CHECK (holder_key <> held_key)
    )
    """,
    "COMMENT ON TABLE published.organisation_relation IS 'Released counterpart of `core.organisation_relation` for one dataset release, using natural organisation keys (`holder_key`, `held_key`) and document provenance so `malenter_api` can serve relations from both sides without touching `core`.'",
    "COMMENT ON COLUMN published.organisation_relation.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.organisation_relation.holder_key IS 'Stable key of the holding organisation (`share`/`membership`) or predecessor organisation (`successor`).'",
    "COMMENT ON COLUMN published.organisation_relation.held_key IS 'Stable key of the held organisation (`share`/`membership`) or successor organisation (`successor`).'",
    "COMMENT ON COLUMN published.organisation_relation.kind IS 'Kind of relation (`share`, `membership` or `successor`).'",
    "COMMENT ON COLUMN published.organisation_relation.share_pct IS 'Holder''s share in percent (`0` to `100`), or null where not applicable.'",
    "COMMENT ON COLUMN published.organisation_relation.capital_eur IS 'Holder''s share of nominal capital in whole euros, or null where not stated.'",
    "COMMENT ON COLUMN published.organisation_relation.valid_from IS 'First day the relation holds; null when unknown or since ever.'",
    "COMMENT ON COLUMN published.organisation_relation.valid_to IS 'Last day the relation holds; null while active.'",
    "COMMENT ON COLUMN published.organisation_relation.document_sha256 IS 'SHA-256 of the archived source document proving this relation, when loaded.'",
    "COMMENT ON COLUMN published.organisation_relation.official_url IS 'Publisher''s own URL of the source document proving this relation, when loaded.'",
    "COMMENT ON COLUMN published.organisation_relation.source_note IS 'Human-readable citation for the relation.'",
    # beteiligungen.holding_fact
    """
    CREATE TABLE beteiligungen.holding_fact (
        id serial NOT NULL,
        area_id integer NOT NULL REFERENCES core.area (id),
        organisation_id integer NOT NULL REFERENCES core.organisation (id),
        holder_organisation_id integer REFERENCES core.organisation (id),
        fiscal_year integer NOT NULL,
        metric text NOT NULL CONSTRAINT ck_holding_fact_metric CHECK (
            metric IN (
                'capital',
                'holder_capital',
                'share_pct',
                'result',
                'holder_payment',
                'equity',
                'loans',
                'loans_opening',
                'loans_borrowing',
                'loans_repayment',
                'investments',
                'total_debt_core',
                'total_debt_cash',
                'total_debt_i',
                'total_debt_ii'
            )
        ),
        basis text NOT NULL CONSTRAINT ck_holding_fact_basis CHECK (
            basis IN ('actual', 'plan')
        ),
        value numeric(18,4) NOT NULL,
        unit text NOT NULL CONSTRAINT ck_holding_fact_unit CHECK (
            unit IN ('EUR', 'percent')
        ),
        precision_eur integer,
        overview text NOT NULL CONSTRAINT ck_holding_fact_overview CHECK (
            overview IN (
                'nr13_overview',
                'nr14_financial_position',
                'nr15_loans',
                'nr16_investments',
                'nr17_total_debt',
                'annex44_overview'
            )
        ),
        printed_name text NOT NULL,
        source_id text NOT NULL REFERENCES core.source (id),
        document_id integer NOT NULL REFERENCES core.document (id),
        document_year integer NOT NULL,
        document_kind text NOT NULL CONSTRAINT ck_holding_fact_document_kind CHECK (
            document_kind IN ('budget_plan', 'supplementary_budget', 'annual_accounts')
        ),
        page integer CONSTRAINT ck_holding_fact_page_positive CHECK (
            page IS NULL OR page >= 1
        ),
        source_line integer CONSTRAINT ck_holding_fact_source_line_positive CHECK (
            source_line IS NULL OR source_line >= 1
        ),
        loaded_at timestamptz NOT NULL DEFAULT now(),
        basis_inferred boolean NOT NULL DEFAULT false,
        PRIMARY KEY (id),
        CONSTRAINT uq_holding_fact_natural
            UNIQUE NULLS NOT DISTINCT (
                area_id,
                organisation_id,
                holder_organisation_id,
                fiscal_year,
                metric,
                basis,
                overview,
                document_id
            ),
        CONSTRAINT ck_holding_fact_evidence CHECK (
            (page IS NOT NULL) <> (source_line IS NOT NULL)
        )
    )
    """,
    "COMMENT ON TABLE beteiligungen.holding_fact IS 'One yearly fact about a municipal holding (or municipality-level holdings debt total) read from a statutory holdings overview in a budget plan, supplementary budget or annual accounts (such as GemHVO § 6 Abs. 1 Nr. 13 to 17 and annex 4.4 of the annual accounts). Actual and planned figures are kept apart; readings from different documents for the same fact stay side by side so discrepancies remain auditable.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.area_id IS 'Reporting municipality area in `core.area`.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.organisation_id IS 'Organisation in `core.organisation` the fact describes.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.holder_organisation_id IS 'Holding organisation in `core.organisation` when the metric is specific to a holder (`holder_capital`, `share_pct`, `holder_payment`); null for organisation-wide metrics.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.fiscal_year IS 'Fiscal year the fact is about (for stocks, the year-end balance unless the metric says opening).'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.metric IS 'Kind of yearly holding figure: `capital` (total share/nominal capital), `holder_capital` (holder''s capital share), `share_pct` (holder''s share percentage), `result` (annual surplus + / deficit -), `holder_payment` (profit transfer + / loss coverage or levy -), `equity` (year-end equity), `loans` (year-end credit liabilities), `loans_opening` (opening credit liabilities), `loans_borrowing` (new borrowing), `loans_repayment` (loan repayment), `investments` (investment disbursements), `total_debt_core`, `total_debt_cash`, `total_debt_i`, `total_debt_ii`.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.basis IS 'Whether the source labels the figure as an actual result (`actual`) or a plan/forecast (`plan`).'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.value IS 'Numeric value in `unit` (whole euros for `EUR`, exact percentage to four decimals for `percent`).'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.unit IS 'Unit of `value` (`EUR` or `percent`).'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.precision_eur IS 'Rounding step of the printed source in euros derived from table scale and printed decimals (`1`, `10`, `100`, `1000`, `10000`); null for `percent`.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.overview IS 'Statutory overview table from which this fact was read.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.printed_name IS 'Exact organisation name printed in the source table before matching to `core.organisation`.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.source_id IS 'Source declaration in `core.source` the document belongs to.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.document_id IS 'Archived source document in `core.document` the fact was read from.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.document_year IS 'Plan year or closing fiscal year of the source document.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.document_kind IS 'Document kind of the source (`budget_plan`, `supplementary_budget` or `annual_accounts`).'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.page IS '1-based PDF page where the fact stands; null for line-based files (mutually exclusive with `source_line`).'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.source_line IS '1-based file line where the fact stands; null for PDFs (mutually exclusive with `page`).'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.loaded_at IS 'UTC timestamp when the row was loaded.'",
    "COMMENT ON COLUMN beteiligungen.holding_fact.basis_inferred IS 'True when `basis` was inferred from the year lag of an unlabelled column rather than printed explicitly on the table or fixed by annual accounts.'",
    # beteiligungen.sum_check
    """
    CREATE TABLE beteiligungen.sum_check (
        id serial NOT NULL,
        area_id integer NOT NULL REFERENCES core.area (id),
        document_id integer NOT NULL REFERENCES core.document (id),
        overview text NOT NULL CONSTRAINT ck_sum_check_overview CHECK (
            overview IN (
                'nr13_overview',
                'nr14_financial_position',
                'nr15_loans',
                'nr16_investments',
                'nr17_total_debt',
                'annex44_overview'
            )
        ),
        check_kind text NOT NULL CONSTRAINT ck_sum_check_kind CHECK (
            check_kind IN ('total_debt_i', 'total_debt_ii', 'loan_rollforward', 'share_capital')
        ),
        subject text NOT NULL,
        fiscal_year integer,
        printed_value numeric(18,4) NOT NULL,
        computed_value numeric(18,4) NOT NULL,
        tolerance numeric(18,4) NOT NULL,
        status text NOT NULL CONSTRAINT ck_sum_check_status CHECK (
            status IN ('exact', 'rounding', 'failed')
        ),
        page integer CONSTRAINT ck_sum_check_page_positive CHECK (
            page IS NULL OR page >= 1
        ),
        source_line integer CONSTRAINT ck_sum_check_source_line_positive CHECK (
            source_line IS NULL OR source_line >= 1
        ),
        note text,
        PRIMARY KEY (id),
        CONSTRAINT uq_sum_check_natural
            UNIQUE (document_id, overview, check_kind, subject),
        CONSTRAINT ck_sum_check_evidence CHECK (
            (page IS NOT NULL) <> (source_line IS NOT NULL)
        )
    )
    """,
    "COMMENT ON TABLE beteiligungen.sum_check IS 'Recomputed arithmetic check on a printed sum or roll-forward inside a statutory holdings overview (for example Gesamt I / Gesamt II in GemHVO § 6 Abs. 1 Nr. 17, loan roll-forward in Nr. 15, or capital share ratio in Nr. 13 / annex 4.4), stored per loaded document. For Gesamt I and Gesamt II the reader recomputes the sum from all printed sub-category rows (which are not stored individually as facts) and the release compares printed_value against computed_value within tolerance; share_capital and loan_rollforward are recomputed from stored facts in the release.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.id IS 'Key of the row, written by the database.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.area_id IS 'Reporting municipality area in `core.area`.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.document_id IS 'Archived source document in `core.document` the check applies to.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.overview IS 'Statutory overview table checked.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.check_kind IS 'Which printed sum or relation was recomputed.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.subject IS 'Deterministic key naming the checked row or column (for example `2026` or `Musterbetrieb:2020`).'",
    "COMMENT ON COLUMN beteiligungen.sum_check.fiscal_year IS 'Fiscal year the checked row belongs to, where applicable.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.printed_value IS 'Total or closing value as printed in the source document.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.computed_value IS 'Value recomputed from the printed component terms.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.tolerance IS 'Rounding tolerance allowed for the table''s printed precision.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.status IS 'Outcome of the recomputed check (`exact`, `rounding` or `failed`).'",
    "COMMENT ON COLUMN beteiligungen.sum_check.page IS '1-based PDF page where the checked sum stands; null for line-based files.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.source_line IS '1-based file line where the checked sum stands; null for PDFs.'",
    "COMMENT ON COLUMN beteiligungen.sum_check.note IS 'Human-readable diagnostic note explaining any rounding or mismatch.'",
    # published.beteiligungen_fact
    """
    CREATE TABLE published.beteiligungen_fact (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        area_name text NOT NULL,
        organisation_key text NOT NULL,
        holder_key text,
        fiscal_year integer NOT NULL,
        metric text NOT NULL CONSTRAINT ck_published_beteiligungen_fact_metric CHECK (
            metric IN (
                'capital',
                'holder_capital',
                'share_pct',
                'result',
                'holder_payment',
                'equity',
                'loans',
                'loans_opening',
                'loans_borrowing',
                'loans_repayment',
                'investments',
                'total_debt_core',
                'total_debt_cash',
                'total_debt_i',
                'total_debt_ii'
            )
        ),
        basis text NOT NULL CONSTRAINT ck_published_beteiligungen_fact_basis CHECK (
            basis IN ('actual', 'plan')
        ),
        value numeric(18,4) NOT NULL,
        unit text NOT NULL CONSTRAINT ck_published_beteiligungen_fact_unit CHECK (
            unit IN ('EUR', 'percent')
        ),
        precision_eur integer,
        overview text NOT NULL CONSTRAINT ck_published_beteiligungen_fact_overview CHECK (
            overview IN (
                'nr13_overview',
                'nr14_financial_position',
                'nr15_loans',
                'nr16_investments',
                'nr17_total_debt',
                'annex44_overview'
            )
        ),
        printed_name text NOT NULL,
        document_year integer NOT NULL,
        document_kind text NOT NULL CONSTRAINT ck_published_beteiligungen_fact_document_kind CHECK (
            document_kind IN ('budget_plan', 'supplementary_budget', 'annual_accounts')
        ),
        document_title text NOT NULL,
        official_url text NOT NULL,
        document_sha256 char(64) NOT NULL,
        page integer CONSTRAINT ck_published_beteiligungen_fact_page_positive CHECK (
            page IS NULL OR page >= 1
        ),
        source_line integer CONSTRAINT ck_published_beteiligungen_fact_source_line_positive CHECK (
            source_line IS NULL OR source_line >= 1
        ),
        selected boolean NOT NULL,
        conflict_status text NOT NULL CONSTRAINT ck_published_beteiligungen_fact_conflict_status CHECK (
            conflict_status IN ('single', 'agrees', 'differs')
        ),
        basis_inferred boolean NOT NULL DEFAULT false,
        CONSTRAINT uq_published_beteiligungen_fact_key
            UNIQUE NULLS NOT DISTINCT (
                release_id,
                ars,
                organisation_key,
                holder_key,
                fiscal_year,
                metric,
                basis,
                overview,
                document_sha256
            ),
        CONSTRAINT ck_published_beteiligungen_fact_evidence CHECK (
            (page IS NOT NULL) <> (source_line IS NOT NULL)
        )
    )
    """,
    "COMMENT ON TABLE published.beteiligungen_fact IS 'Released yearly facts of municipal holdings for one release of the dataset `beteiligungen`. Every loaded document''s reading stays present and auditable; `selected` marks the single reading shown per `(organisation_key, holder_key, fiscal_year, metric, basis)` (the later actual or later plan wins) and `conflict_status` flags whether multiple documents agree or differ.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.ars IS '12-digit regional key of the reporting municipality.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.area_name IS 'Official name of the reporting municipality.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.organisation_key IS 'Stable key of the organisation in `published.organisation`.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.holder_key IS 'Stable key of the holding organisation when the metric is holder-specific; null otherwise.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.fiscal_year IS 'Fiscal year the fact is about.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.metric IS 'Yearly holding metric code.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.basis IS 'Actual (`actual`) or planned (`plan`) basis; never mixed.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.value IS 'Numeric value in `unit`.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.unit IS 'Unit of `value` (`EUR` or `percent`).'",
    "COMMENT ON COLUMN published.beteiligungen_fact.precision_eur IS 'Printed rounding step in euros (`1`, `10`, `100`, `1000`, `10000`); null for `percent`.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.overview IS 'Statutory overview table from which this reading was extracted.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.printed_name IS 'Exact organisation name printed in the source table.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.document_year IS 'Plan year or closing fiscal year of the source document.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.document_kind IS 'Kind of the source document.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.document_title IS 'Title of the source document, for citing.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.official_url IS 'Publisher''s own URL of the source document.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.document_sha256 IS 'SHA-256 of the archived source document.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.page IS '1-based PDF page where the fact stands; null for line-based files.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.source_line IS '1-based file line where the fact stands; null for PDFs.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.selected IS 'True for the single reading selected to be shown for `(organisation_key, holder_key, fiscal_year, metric, basis)` (a printed basis label beats an inferred one, then the later document wins); false for earlier or superseded readings kept for transparency.'",
    "COMMENT ON COLUMN published.beteiligungen_fact.conflict_status IS 'Cross-document agreement for `(organisation_key, holder_key, fiscal_year, metric, basis)`: `single` (one reading), `agrees` (multiple readings with identical value), or `differs` (multiple readings with differing values).'",
    "COMMENT ON COLUMN published.beteiligungen_fact.basis_inferred IS 'True when `basis` was inferred from the year lag of an unlabelled column rather than printed explicitly on the table or fixed by annual accounts.'",
    # published.beteiligungen_check
    """
    CREATE TABLE published.beteiligungen_check (
        release_id integer NOT NULL REFERENCES core.release (id),
        ars char(12) NOT NULL,
        check_group text NOT NULL CONSTRAINT ck_published_beteiligungen_check_group CHECK (
            check_group IN ('sum', 'conflict')
        ),
        overview text NOT NULL CONSTRAINT ck_published_beteiligungen_check_overview CHECK (
            overview IN (
                'nr13_overview',
                'nr14_financial_position',
                'nr15_loans',
                'nr16_investments',
                'nr17_total_debt',
                'annex44_overview',
                'cross_document'
            )
        ),
        check_kind text NOT NULL CONSTRAINT ck_published_beteiligungen_check_kind CHECK (
            check_kind IN (
                'total_debt_i',
                'total_debt_ii',
                'loan_rollforward',
                'share_capital',
                'multi_document_fact'
            )
        ),
        subject text NOT NULL,
        fiscal_year integer,
        printed_value numeric(18,4),
        computed_value numeric(18,4),
        tolerance numeric(18,4),
        status text NOT NULL CONSTRAINT ck_published_beteiligungen_check_status CHECK (
            status IN ('exact', 'rounding', 'agrees', 'differs', 'failed')
        ),
        document_sha256 char(64),
        page integer CONSTRAINT ck_published_beteiligungen_check_page_positive CHECK (
            page IS NULL OR page >= 1
        ),
        source_line integer CONSTRAINT ck_published_beteiligungen_check_source_line_positive CHECK (
            source_line IS NULL OR source_line >= 1
        ),
        note text,
        CONSTRAINT uq_published_beteiligungen_check_key
            UNIQUE NULLS NOT DISTINCT (
                release_id,
                ars,
                check_group,
                overview,
                check_kind,
                subject,
                document_sha256
            )
    )
    """,
    "COMMENT ON TABLE published.beteiligungen_check IS 'Release-time checks for the dataset `beteiligungen`: printed-sum checks verified from `beteiligungen.sum_check` (`share_capital` and `loan_rollforward` recomputed from stored facts in `release()`; `total_debt_i` and `total_debt_ii`, i.e. Gesamt I and Gesamt II, recomputed by the reader from the printed sub-category rows and compared against tolerance in `release()`) plus cross-document conflict checks recorded whenever multiple readings exist for the same yearly fact. Stored in a table of its own so the read API carries every check result directly from `published`.'",
    "COMMENT ON COLUMN published.beteiligungen_check.release_id IS 'The release the row belongs to.'",
    "COMMENT ON COLUMN published.beteiligungen_check.ars IS '12-digit regional key of the reporting municipality.'",
    "COMMENT ON COLUMN published.beteiligungen_check.check_group IS 'Category of release check (`sum` for recomputed printed sums, `conflict` for multi-document comparisons).'",
    "COMMENT ON COLUMN published.beteiligungen_check.overview IS 'Statutory overview table checked, or `cross_document` for multi-document comparisons.'",
    "COMMENT ON COLUMN published.beteiligungen_check.check_kind IS 'Kind of check performed.'",
    "COMMENT ON COLUMN published.beteiligungen_check.subject IS 'Deterministic identifier of the checked row, year or `(organisation, year, metric, basis)` key.'",
    "COMMENT ON COLUMN published.beteiligungen_check.fiscal_year IS 'Fiscal year the check applies to, where applicable.'",
    "COMMENT ON COLUMN published.beteiligungen_check.printed_value IS 'Printed total (for `sum`) or selected value (for `conflict`).'",
    "COMMENT ON COLUMN published.beteiligungen_check.computed_value IS 'Recomputed sum (for `sum`) or count of differing readings (for `conflict`).'",
    "COMMENT ON COLUMN published.beteiligungen_check.tolerance IS 'Rounding tolerance applied to a `sum` check; null for `conflict` checks.'",
    "COMMENT ON COLUMN published.beteiligungen_check.status IS 'Outcome of the check (`exact`, `rounding`, `agrees`, `differs` or `failed`).'",
    "COMMENT ON COLUMN published.beteiligungen_check.document_sha256 IS 'SHA-256 of the checked document for per-document `sum` checks; null for `cross_document` checks.'",
    "COMMENT ON COLUMN published.beteiligungen_check.page IS '1-based PDF page for per-document checks; null for line-based or cross-document checks.'",
    "COMMENT ON COLUMN published.beteiligungen_check.source_line IS '1-based file line for line-based per-document checks; null otherwise.'",
    "COMMENT ON COLUMN published.beteiligungen_check.note IS 'Human-readable explanation of the check outcome or differing documents.'",
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    "DROP TABLE IF EXISTS published.beteiligungen_check",
    "DROP TABLE IF EXISTS published.beteiligungen_fact",
    "DROP TABLE IF EXISTS beteiligungen.sum_check",
    "DROP TABLE IF EXISTS beteiligungen.holding_fact",
    "DROP TABLE IF EXISTS published.organisation_relation",
    "DROP TABLE IF EXISTS published.organisation",
    "REVOKE USAGE, SELECT ON SEQUENCE core.organisation_relation_id_seq FROM malenter_loader",
    "REVOKE INSERT, UPDATE, DELETE ON TABLE core.organisation_relation FROM malenter_loader",
    "DROP TABLE IF EXISTS core.organisation_relation",
    "REVOKE USAGE, SELECT ON SEQUENCE core.organisation_id_seq FROM malenter_loader",
    "REVOKE INSERT, UPDATE ON TABLE core.organisation FROM malenter_loader",
    "DROP TABLE IF EXISTS core.organisation",
    "RESET ROLE",
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA beteiligungen "
        "REVOKE SELECT ON TABLES FROM malenter_release"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA beteiligungen "
        "REVOKE USAGE, SELECT ON SEQUENCES FROM malenter_loader"
    ),
    (
        "ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner IN SCHEMA beteiligungen "
        "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM malenter_loader"
    ),
    "DROP SCHEMA IF EXISTS beteiligungen",
)


def upgrade() -> None:
    """Create core organisation tables, beteiligungen schema and published counterparts."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Drop beteiligungen and core organisation tables, revoking grants and schema."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
